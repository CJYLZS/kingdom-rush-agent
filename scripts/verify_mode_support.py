"""Offline checks for Campaign / Heroic / Iron multi-mode support.

Runs *without* launching the game or touching any save file. Covers:
  - level_mode_name mapping + StaticMapAnalyzer summary fields (locked_hero, level_mode_name)
  - visualizer reading guide header + static/overlay title rendering
  - RunReport serialization / prompt summary semantics for mode=1/2/3
  - Iron 30s Time-Slice Battle Matrix formatting
  - Batch Summary Mode column + per-(level, mode) baseline isolation
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kr_agent import StaticMapAnalyzer, level_mode_name, render_battle_overlay_png, render_map_png
from kr_agent.runner import RunReport
from kr_agent.visualizer import render_map_reading_guide


def _load_run_strategy_module():
    path = ROOT / "scripts" / "run_strategy.py"
    spec = importlib.util.spec_from_file_location("_verify_run_strategy", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _raw_map(level_mode: int, locked_hero: bool) -> dict:
    return {
        "game_version": "kr1",
        "level_idx": 1,
        "level_name": "Test Keep",
        "level_mode": level_mode,
        "level_difficulty": 2,
        "barrack_rally_range": 145,
        "max_upgrade_level": 3,
        "locked_towers": ["tower_mage_2", "tower_archer_2"],
        "locked_hero": locked_hero,
        "prebuilt_towers": [
            {
                "slot_id": "1",
                "template_name": "tower_archer_1",
                "tower_type": "archer",
                "level": 1,
                "can_be_sold": False,
                "upgrade_options": [],
            }
        ],
        "upgrades": {"rain": 0},
        "paths": [
            {
                "id": 1,
                "active": True,
                "start_node": 1,
                "end_node": 3,
                "connected_to": None,
                "nodes": [[0, 0], [100, 0], [200, 0]],
            }
        ],
        "slots": [
            {
                "slot_id": "1",
                "x": 100,
                "y": 30,
                "blocked": False,
                "unblock_price": 0,
                "default_rally_pos": [100, 0],
            }
        ],
    }


def _make_report(**overrides) -> RunReport:
    base = dict(
        level_idx=1,
        level_mode=1,
        level_difficulty=2,
        victory=True,
        stars=3,
        lives_left=20,
        waves_reached=7,
        wave_total=7,
        duration_game_s=209.4,
        duration_wall_s=20.0,
        time_scale=12,
        max_idle_gold=50,
        avg_gold=49.8,
    )
    base.update(overrides)
    return RunReport(**base)


def main() -> None:
    # 1. mode names
    assert level_mode_name(1) == "Campaign"
    assert level_mode_name(2) == "Heroic"
    assert level_mode_name(3) == "Iron"
    assert level_mode_name(4) == "Endless"
    print("[1/6] level_mode_name mapping OK")

    # 2. Analyzer exposes locked_hero + level_mode_name
    heroic_raw = _raw_map(2, True)
    analyzer = StaticMapAnalyzer(heroic_raw)
    summary = analyzer.build_summary()
    assert summary["level_mode"] == 2 and summary["level_mode_name"] == "Heroic"
    assert summary["locked_hero"] is True
    assert summary["max_upgrade_level"] == 3
    assert summary["locked_towers"] == ["tower_mage_2", "tower_archer_2"]
    assert StaticMapAnalyzer(_raw_map(1, False)).build_summary()["locked_hero"] is False
    print("[2/6] StaticMapAnalyzer summary fields OK")

    # 3. Reading guide header + PNG rendering titles (Heroic/Iron/Campaign)
    tmp = Path(tempfile.mkdtemp(prefix="_verify_mode_support_", dir=str(ROOT / "runs")))
    try:
        for mode, expect in ((2, "Heroic"), (3, "Iron"), (1, "Campaign")):
            a = StaticMapAnalyzer(_raw_map(mode, True))
            s = a.build_summary()
            s["initial_lives"] = 1
            s["wave_total"] = 6 if mode == 2 else (1 if mode == 3 else 7)
            png = tmp / f"map_L01_m{mode}.png"
            render_map_png(a, png)
            assert png.is_file() and png.stat().st_size > 0
            guide = render_map_reading_guide(s, png)
            head = guide.splitlines()[1]
            assert f"MODE & RULES: {expect}" in head, head
            assert "initial_lives=1" in head, head
            assert "max_upgrade_level=3" in head, head
            assert "locked_hero=True" in head, head
            assert f"wave_total={s['wave_total']}" in head, head
            if mode != 1:
                assert "locked_towers: ['tower_mage_2', 'tower_archer_2']" in guide
                assert "prebuilt_towers: s1=tower_archer_1(L1)" in guide
            overlay = tmp / f"battle_overlay_m{mode}.png"
            render_battle_overlay_png(
                a,
                overlay,
                towers_by_slot={"1": {"level": 1, "template": "tower_archer_1", "type": "archer"}},
                defense_coverage=a.compute_defense_coverage({"1": {"level": 1}}),
                title_extra="TEST",
            )
            assert overlay.is_file() and overlay.stat().st_size > 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("[3/6] visualizer guide header + PNG titles OK")

    # 4. RunReport serialization + prompt summary semantics for modes 1/2/3
    camp = _make_report()
    camp_str = camp.to_prompt_summary()
    assert "VICTORY (3 stars, 20 lives left)" in camp_str, camp_str
    assert "Level 1 (Campaign/mode=1, diff=2)" in camp_str
    assert "max_up_lv=5" in camp_str
    assert "locked_hero=True" not in camp_str
    camp_d = camp.to_dict()
    assert camp_d["locked_hero"] is False and camp_d["max_upgrade_level"] == 5
    assert camp_d["locked_towers"] == [] and camp_d["time_slice_snapshots"] == []

    heroic = _make_report(
        level_mode=2,
        stars=1,
        lives_left=1,
        waves_reached=6,
        wave_total=6,
        locked_hero=True,
        max_upgrade_level=3,
        locked_towers=["tower_mage_2"],
        loadout_applied={"hero": "hero_gerald", "budget_mode": "stage_budget"},
    )
    h_str = heroic.to_prompt_summary()
    assert "HEROIC CLEARED (1 life left)" in h_str, h_str
    assert "Level 1 (Heroic/mode=2, diff=2)" in h_str
    assert "max_up_lv=3" in h_str
    assert "locked_hero=True" in h_str
    assert "locked_towers=['tower_mage_2']" in h_str
    assert "hero=LOCKED(mode)" in h_str, h_str
    h_d = heroic.to_dict()
    assert "VICTORY (" not in h_str
    assert h_d["locked_hero"] is True and h_d["max_upgrade_level"] == 3
    assert h_d["locked_towers"] == ["tower_mage_2"]

    iron = _make_report(
        level_mode=3,
        stars=0,
        lives_left=1,
        waves_reached=1,
        wave_total=1,
        locked_hero=True,
        max_upgrade_level=3,
        locked_towers=["tower_mage_2"],
        time_slice_snapshots=[
            {
                "start_s": 0.0,
                "end_s": 30.0,
                "end_gold": 120,
                "end_lives": 1,
                "build_upgrade_actions": ["s1->archer", "s1->up"],
                "enemies_seen": {"P1:orc": 4},
                "leaks_summary": {},
                "lives_lost": 0,
            },
            {
                "start_s": 30.0,
                "end_s": 60.0,
                "end_gold": 40,
                "end_lives": 1,
                "build_upgrade_actions": [],
                "enemies_seen": {"P1:ogre": 1},
                "leaks_summary": {"P1:orc": 1},
                "lives_lost": 1,
            },
        ],
    )
    i_str = iron.to_prompt_summary()
    assert "IRON CLEARED (1 life left)" in i_str, i_str
    assert "Level 1 (Iron/mode=3, diff=2)" in i_str
    assert "Time-Slice Battle Matrix (30s buckets for single-wave mode)" in i_str
    assert "0-30s (end_gold=120g, end_lives=1) | built/up=['s1->archer', 's1->up'] | enemies={'P1:orc': 4}" in i_str
    assert "30-60s (end_gold=40g, end_lives=1) | enemies={'P1:ogre': 1} | LEAK:{'P1:orc': 1} | lives_lost=1" in i_str
    assert "Wave-by-Wave Battle Matrix" not in i_str
    i_d = iron.to_dict()
    assert len(i_d["time_slice_snapshots"]) == 2
    json.dumps(h_d, ensure_ascii=False)
    json.dumps(i_d, ensure_ascii=False)
    print("[4/6] RunReport serialization + Heroic/Iron prompt semantics OK")

    # 5. Single-wave fallback when no slices present still emits Wave-by-Wave
    fallback = _make_report(level_mode=3, wave_total=1, waves_reached=1, victory=False, stars=0)
    fallback.wave_snapshots = [
        {"wave": 1, "tick_ts": 0.0, "lives": 20, "gold": 100, "empty_slots": 2, "duration_s": 10.0}
    ]
    assert "Wave-by-Wave Battle Matrix" in fallback.to_prompt_summary()
    print("[5/6] Wave-by-Wave fallback OK")

    # 6. Batch Summary Mode column + per-(level, mode) baseline isolation
    rs = _load_run_strategy_module()
    d_dir = Path(tempfile.mkdtemp(prefix="_verify_mode_baseline_", dir=str(ROOT / "runs")))
    old = d_dir / "20260101_000000_L01_old"
    new = d_dir / "20260102_000000_L01_m2_old"
    new3 = d_dir / "20260103_000000_L01_m3_old"
    (old).mkdir()
    (new).mkdir()
    new3.mkdir()
    camp_dict = camp.to_dict()
    camp_dict.pop("level_mode", None)  # legacy report with no mode field
    (old / "report.json").write_text(json.dumps(camp_dict), encoding="utf-8")
    (new / "report.json").write_text(json.dumps(heroic.to_dict()), encoding="utf-8")
    (new3 / "report.json").write_text(json.dumps(iron.to_dict()), encoding="utf-8")
    loaded = rs.load_baseline_reports(d_dir, "2026010")
    assert (1, 1) in loaded and (1, 2) in loaded and (1, 3) in loaded, loaded.keys()
    assert loaded[(1, 2)]["level_mode"] == 2
    assert loaded[(1, 2)]["victory"] is True
    assert loaded[(1, 3)]["level_mode"] == 3
    # Same level in all three modes must not overwrite each other.
    iron_b = dict(i_d)
    report_objs = [camp, heroic, iron]
    table = rs.render_batch_summary(report_objs, loaded)
    assert "| Level | Mode | Result |" in table, table
    assert "| L01 | Camp | VICTORY |" in table, table
    assert "| L01 | Heroic | HEROIC WIN |" in table, table
    assert "| L01 | Iron | IRON WIN |" in table, table
    assert "HEROIC WIN" in table and "IRON WIN" in table
    # verify baseline row for level 1 mode 2 is compared against mode-2 baseline, not campaign
    lines = table.splitlines()
    hrow = next(l for l in lines if "| Heroic |" in l)
    irow = next(l for l in lines if "| Iron |" in l)
    crow = next(l for l in lines if "| Camp |" in l)
    assert "SAME (HEROIC WIN 1hp)" in hrow, hrow
    assert "SAME (IRON WIN 1hp)" in irow, irow
    assert "SAME (WIN 3★/20hp)" in crow, crow
    shutil.rmtree(d_dir, ignore_errors=True)
    print("[6/6] Batch Summary Mode column + baseline isolation OK")

    print("ALL OFFLINE MODE-SUPPORT CHECKS PASSED")


if __name__ == "__main__":
    main()
