"""Offline verification for P2 combat contribution telemetry.

No game binary, Lua code, or save files are touched.  Covers:
  1. RunReport serialization default / round-trip for `combat_stats`;
  2. Markdown rendering: damage-sorted slot table, share%, barrack columns,
     non-tower bucket summary and totals;
  3. StrategyRunner pulls `combat_stats` through a bridge getter and still
     works when an old bridge/test double has no such method;
  4. analyze_run.py --combat --brief on a new report and legacy report files.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kr_agent.bridge import KRBridge
from kr_agent.runner import RunReport, StrategyRunner


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_combat_stats() -> dict[str, Any]:
    return {
        "hook_active": True,
        "by_slot": {
            # Intentionally unsorted by damage: rendering must sort desc.
            "5": {
                "slot_id": "5",
                "tower_type": "barrack",
                "level": 3,
                "damage": 120.0,
                "kills": 1,
                "hits": 5,
                "block_seconds": 42.5,
                "soldier_damage_taken": 310.0,
                "soldier_deaths": 2,
            },
            "4": {
                "slot_id": "4",
                "tower_type": "archer",
                "level": 2,
                "damage": 800.0,
                "kills": 6,
                "hits": 18,
                "block_seconds": 0.0,
                "soldier_damage_taken": 0.0,
                "soldier_deaths": 0,
            },
            "7": {
                "slot_id": "7",
                "tower_type": "mage",
                "level": 1,
                "damage": 300.0,
                "kills": 1,
                "hits": 9,
                "block_seconds": 0.0,
                "soldier_damage_taken": 0.0,
                "soldier_deaths": 0,
            },
        },
        "buckets": {
            "hero": {"damage": 100.0, "kills": 1, "hits": 4},
            "offensive_power": {"damage": 50.0, "kills": 0, "hits": 2},
            "reinforcements": {"damage": 20.0, "kills": 0, "hits": 1},
            "unattributed": {"damage": 10.0, "kills": 0, "hits": 1},
        },
        "totals": {
            "total_damage": 1400.0,
            "attributed_damage": 1390.0,
            "unattributed_damage": 10.0,
            "total_kills": 9,
        },
    }


def _make_report(combat_stats: dict[str, Any]) -> RunReport:
    return RunReport(
        level_idx=1,
        level_mode=1,
        level_difficulty=2,
        victory=True,
        stars=3,
        lives_left=20,
        waves_reached=7,
        wave_total=7,
        duration_game_s=180.0,
        duration_wall_s=12.5,
        time_scale=8,
        max_idle_gold=20,
        avg_gold=35.0,
        has_hero=False,
        combat_stats=combat_stats,
    )


def _verify_serialization_and_markdown() -> None:
    sample = _sample_combat_stats()
    report = _make_report(sample)
    as_dict = report.to_dict()
    assert as_dict["combat_stats"] == sample
    round_tripped = json.loads(json.dumps(as_dict, ensure_ascii=False))
    assert round_tripped["combat_stats"] == sample

    # Legacy reports / minimally constructed reports default to an empty dict.
    assert RunReport(
        level_idx=1,
        level_mode=1,
        level_difficulty=2,
        victory=False,
        stars=0,
        lives_left=0,
        waves_reached=0,
        wave_total=0,
        duration_game_s=0.0,
        duration_wall_s=0.0,
        time_scale=1,
        max_idle_gold=0,
        avg_gold=0.0,
    ).combat_stats == {}

    md = report.to_markdown()
    assert "## Combat Contributions" in md
    header = "| slot | tower | damage | share% | kills | hits | block_s | sol_deaths |"
    assert header in md
    row4 = "| 4 | archer L2 | 800 | 57.1% | 6 | 18 | 0.0 | 0 |"
    row7 = "| 7 | mage L1 | 300 | 21.4% | 1 | 9 | 0.0 | 0 |"
    row5 = "| 5 | barrack L3 | 120 | 8.6% | 1 | 5 | 42.5 | 2 |"
    assert row4 in md and row7 in md and row5 in md
    # Damage-sorted slot order: s4 > s7 > s5 (independent of dict insertion).
    assert md.index(row4) < md.index(row7) < md.index(row5)
    assert "hero=100dmg(7.1%,1k,4h)" in md
    assert "offensive_power=50dmg(3.6%,0k,2h)" in md
    assert "reinforcements=20dmg(1.4%,0k,1h)" in md
    assert "unattributed=10dmg(0.7%,0k,1h)" in md
    assert "Totals: total_damage=1400, attributed_damage=1390, unattributed_damage=10, total_kills=9" in md

    empty_md = _make_report({}).to_markdown()
    assert "## Combat Contributions" in empty_md
    assert "(no combat stats recorded)" in empty_md
    print("[1/4] RunReport serialization + Combat Contributions Markdown OK")


def _verify_runner_integration() -> None:
    p1 = _load_module("_verify_p1_for_p2", ROOT / "scripts" / "verify_p1_telemetry.py")
    sample = _sample_combat_stats()

    class _CombatFakeBridge(p1._FakeBridge):
        def __init__(self, raw_map: dict[str, Any], states: list[dict[str, Any]]) -> None:
            super().__init__(raw_map, states)
            self.combat_calls = 0

        def get_combat_stats(self) -> dict[str, Any]:
            self.combat_calls += 1
            return copy.deepcopy(sample)

    bridge = _CombatFakeBridge(p1._raw_map_for_runner(), p1._leak_states())
    runner = StrategyRunner(bridge, time_scale=8, poll_interval_s=0.0, max_wall_seconds=10.0)
    report = runner.run_level(p1._LeakStrategy(), level_idx=1, level_mode=1)
    assert not report.runtime_errors, report.runtime_errors
    assert bridge.combat_calls == 1, bridge.combat_calls
    assert report.combat_stats == sample
    assert report.to_dict()["combat_stats"] == sample

    # Old bridge / old adapter test double without get_combat_stats must still run.
    legacy_bridge = p1._FakeBridge(p1._raw_map_for_runner(), p1._leak_states())
    legacy_report = StrategyRunner(
        legacy_bridge, time_scale=8, poll_interval_s=0.0, max_wall_seconds=10.0
    ).run_level(p1._LeakStrategy(), level_idx=1, level_mode=1)
    assert not legacy_report.runtime_errors, legacy_report.runtime_errors
    assert legacy_report.combat_stats == {}

    # Failed / non-dict RPC responses collapse to {} without raising.
    class _FailingBridge:
        def call(self, _cmd: str, _args: Any = None) -> Any:
            raise RuntimeError("boom")

    class _NonDictBridge:
        def call(self, _cmd: str, _args: Any = None) -> Any:
            return ["not", "a", "dict"]

    assert KRBridge().get_combat_stats() == {}
    failing = KRBridge()
    failing.call = _FailingBridge().call  # type: ignore[method-assign]
    assert failing.get_combat_stats() == {}
    non_dict = KRBridge()
    non_dict.call = _NonDictBridge().call  # type: ignore[method-assign]
    assert non_dict.get_combat_stats() == {}
    print("[2/4] runner pulls combat_stats + legacy bridge fallback OK")


def _run_analyzer(run_dir: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "scripts" / "analyze_run.py"
    return subprocess.run(
        [sys.executable, "-B", str(script), str(run_dir), *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def _verify_cli() -> None:
    analyze = _load_module("_verify_analyze_p2", ROOT / "scripts" / "analyze_run.py")
    sample_report = _make_report(_sample_combat_stats())
    new_dict = sample_report.to_dict()

    legacy_dict = sample_report.to_dict()
    legacy_dict.pop("combat_stats", None)  # simulate a pre-P2 report.json

    # This Windows sandbox can create files in the workspace root but denies
    # mkdir inside freshly created temp directories (WinError 5).  analyze_run
    # accepts a direct report.json path, so use two root-level fixture files.
    tag = f"{os.getpid()}"
    new_dir = ROOT / f"_verify_p2_new_report_{tag}.json"
    old_dir = ROOT / f"_verify_p2_old_report_{tag}.json"
    try:
        new_dir.write_text(json.dumps(new_dict, ensure_ascii=False), encoding="utf-8")
        old_dir.write_text(json.dumps(legacy_dict, ensure_ascii=False), encoding="utf-8")

        # Library-level legacy load inserts safe empty containers.
        loaded_old = analyze.load_report(str(old_dir))
        assert loaded_old["combat_stats"] == {}
        old_report = analyze._build_report(loaded_old)
        assert old_report.combat_stats == {}
        assert old_report.to_dict()["combat_stats"] == {}

        proc = _run_analyzer(new_dir, "--combat", "--brief")
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out[-3000:]
        assert "## Combat Contributions" in out, out[-2000:]
        assert "| slot | tower | damage | share% | kills | hits | block_s | sol_deaths |" in out
        assert "| 4 | archer L2 | 800 | 57.1% | 6 | 18 | 0.0 | 0 |" in out
        assert "Combat Top 3 Towers: s4:archer L2 800dmg (57.1%, 6k), s7:mage L1 300dmg (21.4%, 1k), s5:barrack L3 120dmg (8.6%, 1k)" in out, out[-2000:]
        assert "Barracks Blocking: s5:block=42.5s,taken=310,deaths=2" in out
        assert "Non-tower buckets:" in out and "unattributed=10dmg" in out

        # --brief only also gets the Top 3 + blocking summary.
        proc_brief = _run_analyzer(new_dir, "--brief")
        brief_out = proc_brief.stdout + proc_brief.stderr
        assert proc_brief.returncode == 0, brief_out[-3000:]
        assert "Combat Top 3 Towers:" in brief_out and "Barracks Blocking:" in brief_out

        # Full post-mortem (no flags) includes the new section as well.
        proc_full = _run_analyzer(new_dir)
        full_out = proc_full.stdout + proc_full.stderr
        assert proc_full.returncode == 0, full_out[-3000:]
        assert "## Combat Contributions" in full_out

        # Legacy report: all CLI modes stay compatible and do not invent stats.
        for extra in (("--brief",), ("--combat",), ("--combat", "--brief")):
            proc_old = _run_analyzer(old_dir, *extra)
            old_out = proc_old.stdout + proc_old.stderr
            assert proc_old.returncode == 0, old_out[-3000:]
            assert "Traceback" not in old_out
            if "--combat" in extra:
                assert "## Combat Contributions" in old_out
                assert "(no combat stats recorded)" in old_out
            if "--brief" in extra:
                assert "Combat Top 3 Towers" not in old_out
                assert "Barracks Blocking" not in old_out
        print("[3/4] analyze_run CLI --combat / --brief (new + legacy report) OK")
    finally:
        for path in (new_dir, old_dir):
            try:
                path.unlink()
            except OSError:
                pass


def _verify_bridge_api() -> None:
    assert callable(getattr(KRBridge, "get_combat_stats", None))
    print("[4/4] KRBridge.get_combat_stats API present OK")


def main() -> None:
    _verify_serialization_and_markdown()
    _verify_runner_integration()
    _verify_cli()
    _verify_bridge_api()
    print("ALL OFFLINE P2 COMBAT STATS CHECKS PASSED")


if __name__ == "__main__":
    main()
