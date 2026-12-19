"""Offline verification for P1 pure-Python telemetry and map reconnaissance.

No game binary, Lua code, or save files are touched.  The script synthesizes:
  1. a StrategyRunner leak scenario with trajectory / tower / power events;
  2. a wave-call + economy + reinforcement scenario;
  3. a static map with shared paths, dense slot crossfire and rally probes;
  4. CLI compatibility checks against an existing legacy run report.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kr_agent.observation import StaticMapAnalyzer
from kr_agent.runner import StrategyRunner
from kr_agent.visualizer import render_map_reading_guide


def _load_analyze_module():
    path = ROOT / "scripts" / "analyze_run.py"
    spec = importlib.util.spec_from_file_location("_verify_analyze_run", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _straight_nodes() -> list[list[float]]:
    return [[float(i * 20), 0.0] for i in range(21)]


def _raw_map_for_runner() -> dict[str, Any]:
    return {
        "game_version": "kr1",
        "level_idx": 1,
        "level_name": "Synthetic P1",
        "level_mode": 1,
        "level_difficulty": 2,
        "barrack_rally_range": 145.0,
        "range_aspect": 1.0,
        "max_upgrade_level": 5,
        "locked_towers": [],
        "locked_hero": False,
        "prebuilt_towers": [],
        "upgrades": {"rain": 0},
        "paths": [
            {
                "id": 1,
                "active": True,
                "start_node": 1,
                "end_node": 21,
                "connected_to": None,
                "nodes": _straight_nodes(),
            }
        ],
        "slots": [
            {
                "slot_id": "4",
                "x": 120.0,
                "y": 20.0,
                "blocked": False,
                "unblock_price": 0,
                "range_offset_x": 0.0,
                "range_offset_y": 0.0,
                "default_rally_pos": [120.0, 0.0],
            },
            {
                "slot_id": "12",
                "x": 300.0,
                "y": 20.0,
                "blocked": False,
                "unblock_price": 0,
                "range_offset_x": 0.0,
                "range_offset_y": 0.0,
                "default_rally_pos": [300.0, 0.0],
            },
            {
                "slot_id": "5",
                "x": 200.0,
                "y": 20.0,
                "blocked": False,
                "unblock_price": 0,
                "range_offset_x": 0.0,
                "range_offset_y": 0.0,
            },
        ],
    }


def _power_list(fire_cd: float = 0.0, fire_ready: bool = True) -> list[dict[str, Any]]:
    return [
        {
            "id": "fire_rain",
            "ready": bool(fire_ready),
            "mode": "ready" if fire_ready else "cooldown",
            "cooldown_remaining": float(fire_cd),
            "cooldown_total": 30.0,
        },
        {
            "id": "reinforcements",
            "ready": True,
            "mode": "ready",
            "cooldown_remaining": 0.0,
            "cooldown_total": 20.0,
        },
    ]


def _raw_tower(slot_id: str, template: str, tower_type: str, level: int) -> dict[str, Any]:
    return {
        "slot_id": slot_id,
        "template_name": template,
        "tower_type": tower_type,
        "level": level,
        "is_empty": False,
        "is_building": False,
        "blocked": False,
        "spent": 70,
        "can_be_sold": True,
        "soldiers_alive": 0,
        "soldiers_max": 0,
        "upgrade_options": [],
    }


def _raw_enemy(
    eid: int,
    name: str,
    node_idx: int,
    x: float,
    hp: float,
    hp_max: float,
    *,
    blocked: bool = False,
) -> dict[str, Any]:
    return {
        "id": eid,
        "template_name": name,
        "path_id": 1,
        "node_idx": node_idx,
        "x": x,
        "y": 0.0,
        "hp": hp,
        "hp_max": hp_max,
        "armor": 0.0,
        "magic_armor": 0.0,
        "speed": 30.0,
        "flying": False,
        "boss": False,
        "lives_cost": 1,
        "blocked_by": 1 if blocked else 0,
    }


def _raw_state(
    *,
    t: float,
    wave: int,
    gold: int,
    lives: int,
    can_call: bool,
    enemies: list[dict[str, Any]] | None = None,
    towers: list[dict[str, Any]] | None = None,
    powers: list[dict[str, Any]] | None = None,
    outcome: dict[str, Any] | None = None,
    wave_total: int = 3,
) -> dict[str, Any]:
    return {
        "game_version": "kr1",
        "macro": {
            "gold": gold,
            "lives": lives,
            "tick": int(round(t * 10)),
            "tick_ts": float(t),
            "paused": False,
            "time_scale": 1,
            "wave": wave,
            "wave_total": wave_total,
            "waves_finished": outcome is not None,
            "can_call_next_wave": can_call,
            "next_wave_countdown_s": None if can_call else 5.0,
            "outcome": outcome,
        },
        "enemies": enemies or [],
        "towers": towers or [],
        "powers": powers if powers is not None else _power_list(),
        "hero": None,
        "next_wave": None,
    }


class _FakeBridge:
    """Minimal GameAdapter/bridge stub consumed by StrategyRunner."""

    def __init__(self, raw_map: dict[str, Any], states: list[dict[str, Any]]) -> None:
        self.raw_map = raw_map
        self.states = list(states)
        self.state_i = 0
        self.configured_scale = 1
        self.adapter_calls: list[tuple[Any, ...]] = []

    def get_meta_state(self, **_kwargs: Any) -> dict[str, Any]:
        return {}

    def set_loadout(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    def get_scene_state(self) -> dict[str, Any]:
        return {"scene": "menu"}

    def start_level(self, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    def wait_for_scene(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    def resume(self) -> None:
        pass

    def set_time_scale(self, scale: int) -> None:
        self.configured_scale = int(scale)

    def get_raw_static_map(self) -> dict[str, Any]:
        return self.raw_map

    def get_raw_state(self) -> dict[str, Any]:
        if self.state_i < len(self.states):
            state = self.states[self.state_i]
            self.state_i += 1
            return state
        return dict(self.states[-1])

    def act_build_or_upgrade(self, slot_id: str, target: str) -> dict[str, Any]:
        self.adapter_calls.append(("build_or_upgrade", slot_id, target))
        return {"ok": True, "code": "OK", "message": "scheduled"}

    def act_cast_power(self, power_id: str, x: float, y: float) -> dict[str, Any]:
        self.adapter_calls.append(("cast_power", power_id, x, y))
        return {"ok": True, "code": "OK", "message": "cast"}

    def act_call_next_wave(self) -> dict[str, Any]:
        self.adapter_calls.append(("call_next_wave",))
        return {"ok": True, "code": "OK", "message": "called"}

    def act_sell_tower(self, slot_id: str) -> dict[str, Any]:
        return {"ok": True, "code": "OK", "message": "sold"}

    def act_set_rally_point(self, slot_id: str, x: float, y: float) -> dict[str, Any]:
        return {"ok": True, "code": "OK", "message": "rally"}

    def act_move_hero(self, x: float, y: float) -> dict[str, Any]:
        return {"ok": True, "code": "OK", "message": "moved"}


def _leak_states() -> list[dict[str, Any]]:
    s4 = _raw_tower("4", "tower_archer_1", "archer", 1)
    s12 = _raw_tower("12", "tower_archer_2", "archer", 2)
    states: list[dict[str, Any]] = []
    for t in range(0, 20, 2):
        node_idx = 1 + t  # 21 nodes, 0% -> 90% over t=0..18
        enemy = _raw_enemy(
            101,
            "enemy_ogre",
            node_idx,
            float(t * 20),
            800.0 - 8.0 * t,
            800.0,
            blocked=(t <= 8),
        )
        states.append(
            _raw_state(
                t=float(t),
                wave=1,
                gold=100,
                lives=20,
                can_call=False,
                enemies=[enemy],
                towers=[s4, s12],
                powers=_power_list(fire_cd=0.0, fire_ready=True),
            )
        )
    # t=20: the enemy has vanished and a life is lost -> leak event + forensics.
    states.append(
        _raw_state(
            t=20.0,
            wave=1,
            gold=100,
            lives=19,
            can_call=False,
            enemies=[],
            towers=[s4, s12],
            powers=_power_list(),
            outcome={"victory": False, "stars": 0},
        )
    )
    return states


class _LeakStrategy:
    def on_start(self, _static_map: dict[str, Any]) -> None:
        pass

    def step(self, _static_map: dict[str, Any], snapshot: dict[str, Any], api: Any) -> None:
        t = float(snapshot["macro"]["tick_ts"])
        if abs(t - 12.0) < 1e-6:
            api.cast_fire_rain(1, 60.0)
        elif abs(t - 14.0) < 1e-6:
            api.spawn_reinforcements(1, 70.0)


def _economy_states() -> list[dict[str, Any]]:
    s4 = _raw_tower("4", "tower_archer_1", "archer", 1)
    s5 = _raw_tower("5", "tower_archer_1", "archer", 1)
    enemy_201 = _raw_enemy(201, "enemy_orc", 11, 200.0, 100.0, 200.0)
    specs: list[tuple[float, int, int, bool, list[dict[str, Any]], bool, float, bool, dict[str, Any] | None]] = [
        # t, wave, gold, can_call, towers, has_enemy, fire_cd, fire_ready, outcome
        (0.0, 0, 100, False, [], False, 20.0, False, None),
        (1.0, 0, 30, True, [s4], False, 19.0, False, None),
        (3.0, 0, 30, True, [s4], False, 17.0, False, None),
        (4.0, 0, 30, True, [s4], False, 16.0, False, None),
        (4.5, 1, 55, False, [s4], False, 9.5, False, None),
        (6.0, 1, 55, True, [s4], False, 11.0, False, None),
        (8.0, 1, 75, True, [s4], True, 9.0, False, None),
        (10.0, 1, 50, True, [s4, s5], True, 7.0, False, None),
        (12.0, 1, 50, True, [s4, s5], False, 10.0, False, None),
        (14.0, 1, 50, True, [s4, s5], False, 8.0, False, None),
        (14.5, 2, 70, False, [s4, s5], False, 1.5, False, None),
        (16.0, 2, 70, True, [s4, s5], False, 0.0, True, None),
        (18.0, 2, 90, True, [s4, s5], False, 0.0, True, {"victory": True, "stars": 3}),
    ]
    states: list[dict[str, Any]] = []
    for t, wave, gold, can_call, towers, has_enemy, fire_cd, fire_ready, outcome in specs:
        states.append(
            _raw_state(
                t=t,
                wave=wave,
                gold=gold,
                lives=20 if outcome is None else 20,
                can_call=can_call,
                enemies=[enemy_201] if has_enemy else [],
                towers=towers,
                powers=_power_list(fire_cd=fire_cd, fire_ready=fire_ready),
                outcome=outcome,
                wave_total=3,
            )
        )
    return states


class _EconomyStrategy:
    def on_start(self, _static_map: dict[str, Any]) -> None:
        pass

    def step(self, _static_map: dict[str, Any], snapshot: dict[str, Any], api: Any) -> None:
        t = float(snapshot["macro"]["tick_ts"])
        if abs(t - 0.0) < 1e-6:
            api.build_tower("4", "archer")
        elif abs(t - 4.0) < 1e-6:
            api.call_next_wave()
        elif abs(t - 8.0) < 1e-6:
            api.spawn_reinforcements(1, 50.0)
            api.build_tower("5", "archer")
        elif abs(t - 14.0) < 1e-6:
            api.call_next_wave()


def _verify_leak_forensics() -> None:
    bridge = _FakeBridge(_raw_map_for_runner(), _leak_states())
    runner = StrategyRunner(bridge, time_scale=8, poll_interval_s=0.0, max_wall_seconds=10.0)
    report = runner.run_level(_LeakStrategy(), level_idx=1, level_mode=1)
    assert not report.runtime_errors, report.runtime_errors
    assert not report.aborted_reason, report.aborted_reason
    assert report.leaks, "synthetic life drop should create a legacy leak event"
    assert len(report.leak_forensics) == 1, report.leak_forensics
    rec = report.leak_forensics[0]

    for key in (
        "enemy_id",
        "name",
        "spawn_wave",
        "leak_wave",
        "leak_time",
        "path_idx",
        "progress",
        "hp_left",
        "hp_max",
        "first_unblocked_t",
        "unblocked_duration_s",
        "hp_samples",
        "towers_traversed",
        "nearby_fire_rains",
        "nearby_reinforcements",
    ):
        assert key in rec, f"missing leak forensic key {key}: {rec}"

    assert rec["enemy_id"] == 101
    assert rec["name"] == "ogre"
    assert rec["spawn_wave"] == 1 and rec["leak_wave"] == 1
    assert rec["path_idx"] == 1
    assert abs(float(rec["leak_time"]) - 20.0) < 0.01
    assert abs(float(rec["progress"]) - 90.0) < 0.1
    assert abs(float(rec["hp_left"]) - 656.0) < 0.1
    assert abs(float(rec["hp_max"]) - 800.0) < 0.1
    assert abs(float(rec["first_unblocked_t"]) - 10.0) < 0.1, rec["first_unblocked_t"]
    assert abs(float(rec["unblocked_duration_s"]) - 10.0) < 0.1, rec["unblocked_duration_s"]

    hp_samples = rec["hp_samples"]
    assert 4 <= len(hp_samples) <= 6, hp_samples
    for sample in hp_samples:
        assert len(sample) == 4 and isinstance(sample[3], bool), sample
    assert any(bool(s[3]) for s in hp_samples), "blocked samples should be represented"
    assert any(not bool(s[3]) for s in hp_samples), "unblocked samples should be represented"

    towers = {t["slot_id"]: t for t in rec["towers_traversed"]}
    assert set(towers) == {"4", "12"}, towers
    assert towers["4"]["tower_type"] == "archer" and towers["4"]["level"] == 1
    assert towers["12"]["tower_type"] == "archer" and towers["12"]["level"] == 2
    assert towers["4"]["ticks_in_range"] >= 3 and towers["4"]["duration_s"] > 0
    assert towers["12"]["ticks_in_range"] >= 3 and towers["12"]["duration_s"] > 0

    assert len(rec["nearby_fire_rains"]) == 1, rec["nearby_fire_rains"]
    fr = rec["nearby_fire_rains"][0]
    assert fr["within_85px"] is True and fr["min_distance_px"] <= 1.0
    assert len(rec["nearby_reinforcements"]) == 1, rec["nearby_reinforcements"]
    rnf = rec["nearby_reinforcements"][0]
    assert rnf["within_90px"] is True and rnf["min_distance_px"] <= 1.0
    assert rnf["nearby_enemies"] == 1

    assert len(report.reinforcement_casts) == 1, report.reinforcement_casts
    cast = report.reinforcement_casts[0]
    for key in ("t", "wave", "x", "y", "path_idx", "progress", "nearby_enemies"):
        assert key in cast, (key, cast)
    assert abs(float(cast["t"]) - 14.0) < 0.01
    assert abs(float(cast["x"]) - 280.0) < 0.1 and abs(float(cast["y"])) < 0.1
    assert abs(float(cast["progress"]) - 70.0) < 0.1
    assert cast["nearby_enemies"] == 1

    assert len(report.fire_rain_casts) == 1, report.fire_rain_casts
    fr_cast = report.fire_rain_casts[0]
    assert "hit_enemy_ids" in fr_cast and "hit_summary" in fr_cast
    assert fr_cast["hit_enemy_ids"] == [101], fr_cast
    assert fr_cast["hit_summary"]["hit_count"] == 1
    assert fr_cast["hit_summary"]["contains_future_leak"] is True
    assert fr_cast["hit_summary"]["future_leak_ids"] == [101]
    assert float(fr_cast["hp_removed"]) > 0

    md = report.to_markdown()
    assert "## Leak Forensics" in md
    assert "## Economy & Wave-Call Ledger" in md
    assert "## Power Telemetry" in md
    assert "unblocked=10.0s" in md
    assert "s4:archer L1" in md and "s12:archer L2" in md
    # Old/new serialization keys
    as_dict = report.to_dict()
    for key in ("leak_forensics", "economy_ledger", "reinforcement_casts"):
        assert isinstance(as_dict[key], list), (key, as_dict.get(key))
    json.dumps(as_dict, ensure_ascii=False)

    # --brief enrichment: each leak line gets unblocked time + tower summary.
    analyze_mod = _load_analyze_module()
    brief_buf = io.StringIO()
    with contextlib.redirect_stdout(brief_buf):
        analyze_mod.show_brief(as_dict)
    brief_out = brief_buf.getvalue()
    assert "forensic: unblocked=10.0s towers=[" in brief_out, brief_out
    assert "s4:archer L1(" in brief_out and "s12:archer L2(" in brief_out, brief_out
    print("[1/4] Leak Forensics + hit_summary + reinforcement casts OK")


def _verify_economy() -> None:
    bridge = _FakeBridge(_raw_map_for_runner(), _economy_states())
    runner = StrategyRunner(bridge, time_scale=8, poll_interval_s=0.0, max_wall_seconds=10.0)
    report = runner.run_level(_EconomyStrategy(), level_idx=1, level_mode=1)
    assert not report.runtime_errors, report.runtime_errors
    assert not report.aborted_reason, report.aborted_reason
    assert report.victory

    rows = {int(r["wave"]): r for r in report.economy_ledger}
    assert set(rows) == {0, 1, 2}, rows
    required_keys = {
        "wave",
        "start_gold",
        "end_gold",
        "spent_gold",
        "earned_total",
        "early_called",
        "early_call_bonus_est",
        "can_call_window_s",
        "call_delay_s",
        "rain_cd_saved_s",
    }
    for row in rows.values():
        assert required_keys <= set(row), row

    w0, w1, w2 = rows[0], rows[1], rows[2]
    # Wave 0: opening spend 100->30, 3s callable window, explicit call at 4s.
    assert w0["start_gold"] == 100 and w0["end_gold"] == 30
    assert w0["spent_gold"] == 70 and w0["earned_total"] == 0
    assert w0["early_called"] is True
    assert w0["early_call_bonus_est"] == 25, w0
    assert abs(float(w0["can_call_window_s"]) - 3.0) < 0.01, w0
    assert abs(float(w0["call_delay_s"]) - 3.0) < 0.01, w0
    assert abs(float(w0["rain_cd_saved_s"]) - 6.0) < 0.01, w0

    # Wave 1: earn 20, spend 25, 8s window, call at 14s, +20 bonus, 6s CD saved.
    assert w1["start_gold"] == 55 and w1["end_gold"] == 50
    assert w1["earned_total"] == 20 and w1["spent_gold"] == 25
    assert w1["early_called"] is True
    assert w1["early_call_bonus_est"] == 20, w1
    assert abs(float(w1["can_call_window_s"]) - 8.0) < 0.01, w1
    assert abs(float(w1["call_delay_s"]) - 8.0) < 0.01, w1
    assert abs(float(w1["rain_cd_saved_s"]) - 6.0) < 0.01, w1

    # Wave 2: income accrues, 2s window, no outbound call.
    assert w2["start_gold"] == 70 and w2["end_gold"] == 90
    assert w2["earned_total"] == 20 and w2["spent_gold"] == 0
    assert w2["early_called"] is False
    assert w2["early_call_bonus_est"] == 0
    assert abs(float(w2["can_call_window_s"]) - 2.0) < 0.01, w2
    assert w2["call_delay_s"] is None
    assert abs(float(w2["rain_cd_saved_s"])) < 0.01

    assert len(report.reinforcement_casts) == 1, report.reinforcement_casts
    rc = report.reinforcement_casts[0]
    assert abs(float(rc["t"]) - 8.0) < 0.01 and rc["wave"] == 1
    assert rc["path_idx"] == 1 and abs(float(rc["progress"]) - 50.0) < 0.01
    assert rc["nearby_enemies"] == 1
    assert abs(float(rc["x"]) - 200.0) < 0.1 and abs(float(rc["y"])) < 0.1

    md = report.to_markdown()
    assert "## Economy & Wave-Call Ledger" in md
    assert "| Wave | start_gold | end_gold | spent_gold | earned_total |" in md
    assert "| W00 | 100 | 30 | 70 | 0 | yes | 25 | 3.0 | 3.0 | 6.0 |" in md, md
    assert "## Power Telemetry" in md
    assert "Reinforcement casts:" in md
    assert "nearby_90px=1" in md
    print("[2/4] Economy Ledger + wave-call bonus/CD saving + reinforcement casts OK")


def _geometry_raw_map() -> dict[str, Any]:
    nodes1 = [[float(i * 20), 0.0] for i in range(21)]
    nodes2 = [[float(i * 20), 20.0] for i in range(11)]
    nodes2 += [[250.0, 70.0], [300.0, 120.0], [350.0, 170.0], [400.0, 220.0]]
    slots: list[dict[str, Any]] = []
    positions = {
        "1": (50.0, 60.0, [50.0, 0.0]),
        "2": (150.0, 60.0, [150.0, 0.0]),
        "3": (250.0, 60.0, [250.0, 0.0]),
        "4": (350.0, 60.0, [350.0, 0.0]),
        "5": (500.0, 500.0, None),
        "6": (200.0, 60.0, [200.0, 0.0]),
    }
    for sid in sorted(positions):
        x, y, rally = positions[sid]
        slot: dict[str, Any] = {
            "slot_id": sid,
            "x": x,
            "y": y,
            "blocked": False,
            "unblock_price": 0,
            "range_offset_x": 0.0,
            "range_offset_y": 0.0,
        }
        if rally is not None:
            slot["default_rally_pos"] = rally
        slots.append(slot)
    return {
        "game_version": "kr1",
        "level_idx": 99,
        "level_name": "Synthetic Geometry",
        "level_mode": 1,
        "level_difficulty": 2,
        "barrack_rally_range": 145.0,
        "range_aspect": 1.0,
        "max_upgrade_level": 5,
        "locked_towers": [],
        "locked_hero": False,
        "prebuilt_towers": [],
        "upgrades": {},
        "paths": [
            {
                "id": 1,
                "active": True,
                "start_node": 1,
                "end_node": len(nodes1),
                "connected_to": None,
                "nodes": nodes1,
            },
            {
                "id": 2,
                "active": True,
                "start_node": 1,
                "end_node": len(nodes2),
                "connected_to": None,
                "nodes": nodes2,
            },
        ],
        "slots": slots,
    }


def _verify_geometry() -> None:
    analyzer = StaticMapAnalyzer(_geometry_raw_map())
    summary = analyzer.build_summary()
    for old_key in ("paths", "slots", "shared_segments", "top_kill_zone_slots", "flow_summary"):
        assert old_key in summary, old_key
    for new_key in ("shared_path_equivalences", "slot_coverage_matrix", "segment_slot_density"):
        assert new_key in summary and summary[new_key], new_key

    equivalences = summary["shared_path_equivalences"]
    pair = [
        eq for eq in equivalences
        if {int(eq["path_a"]), int(eq["path_b"])} == {1, 2}
    ]
    assert pair, equivalences
    eq = pair[0]
    assert eq["range_a"][0] <= 2.0 and eq["range_b"][0] <= 2.0, eq
    assert len(eq["samples"]) >= 2
    for sample in eq["samples"]:
        assert float(sample["distance_px"]) <= 25.01, sample
        assert "a_progress" in sample and "b_progress" in sample
    assert "P1@" in eq["label"] and "P2@" in eq["label"] and "≈" in eq["label"]
    assert float(eq["max_distance_px"]) <= 25.01

    matrix = {row["slot_id"]: row for row in summary["slot_coverage_matrix"]}
    assert set(matrix) == {"1", "2", "3", "4", "5", "6"}
    row2 = matrix["2"]
    center_std = row2["center"]["covered_std_160"]
    center_long = row2["center"]["covered_long_180"]
    center_std_ids = {item["slot_id"] for item in center_std}
    assert {"1", "2", "3", "6"} <= center_std_ids, center_std_ids
    assert all("distance_px" in item for item in center_std + center_long)
    assert [item["distance_px"] for item in center_std] == sorted(
        item["distance_px"] for item in center_std
    )
    assert len(center_long) >= len(center_std)
    assert center_long[0]["slot_id"] == "2" and float(center_long[0]["distance_px"]) < 0.01

    rally2 = row2["rally"]
    assert rally2["source"] == "default_rally_pos"
    assert int(rally2["path_id"]) == 1
    assert abs(float(rally2["progress_pct"]) - 37.5) < 1.0, rally2
    assert abs(float(rally2["xy"][0]) - 150.0) < 0.1
    rally2_ids = {item["slot_id"] for item in rally2["covered_std_160"]}
    assert {"1", "2", "3", "6"} <= rally2_ids, rally2_ids
    assert {item["slot_id"] for item in rally2["covered_long_180"]} >= rally2_ids

    # Slot 5 has no default_rally_pos -> nearest path point projection.
    rally5 = matrix["5"]["rally"]
    assert rally5["source"] == "nearest_path_point"
    assert int(rally5["path_id"]) == 2
    assert abs(float(rally5["progress_pct"]) - 100.0) < 0.5, rally5

    density = summary["segment_slot_density"]
    p1_rows = sorted(
        [row for row in density if int(row["path_id"]) == 1],
        key=lambda row: float(row["start_pct"]),
    )
    assert len(p1_rows) == 10
    assert all(int(row["path_id"]) == 2 for row in density if row["path_id"] == 2)
    for row in density:
        assert row["slot_count"] == len(row["slot_ids"]), row
        assert row["long_slot_count"] == len(row["long_slot_ids"]), row
        assert row["long_slot_count"] >= row["slot_count"], row
    hot = next(row for row in p1_rows if abs(float(row["start_pct"]) - 30.0) < 0.01)
    assert hot["slot_count"] == 4, hot
    assert set(hot["slot_ids"]) == {"1", "2", "3", "6"}, hot
    assert hot["density"] == "HIGH" and hot["high_overlap"] is True
    assert any(row["density"] == "HIGH" for row in p1_rows)

    guide = render_map_reading_guide(summary, ROOT / "runs" / "_unused_geometry_map.png")
    for heading in (
        "Shared Path Equivalences",
        "Slot Coverage Matrix",
        "Segment Slot Density",
    ):
        assert heading in guide, heading
    assert eq["label"] in guide
    assert "s2 C160:[" in guide and "s2@" in guide
    assert "+180:" in guide and "P1: 0-10:" in guide
    assert "30-40:4*[" in guide
    assert len(guide.splitlines()) < 80, len(guide.splitlines())
    assert len(guide) < 16000, len(guide)
    print("[3/4] map geometry fields + compact reading guide rendering OK")


def _verify_legacy_cli() -> None:
    analyze_mod = _load_analyze_module()
    old_run = ROOT / "runs" / "20261219_103957_L03_m2_level03_heroic_v2"
    assert old_run.is_dir(), f"missing legacy run directory: {old_run}"
    legacy_data = analyze_mod.load_report(str(old_run))
    assert isinstance(legacy_data.get("leak_forensics"), list)
    assert isinstance(legacy_data.get("economy_ledger"), list)
    assert isinstance(legacy_data.get("reinforcement_casts"), list)
    report = analyze_mod._build_report(legacy_data)
    assert report.leak_forensics == [] and report.economy_ledger == []
    assert report.reinforcement_casts == []
    md = report.to_markdown()
    assert "## Leak Forensics" in md
    assert "## Economy & Wave-Call Ledger" in md
    assert "## Power Telemetry" in md
    json.dumps(report.to_dict(), ensure_ascii=False)

    script = ROOT / "scripts" / "analyze_run.py"
    flag_sets = [
        ["--brief"],
        ["--timeline"],
        ["--leaks"],
        ["--economy"],
        ["--brief", "--timeline", "--leaks", "--economy"],
    ]
    for extra in flag_sets:
        proc = subprocess.run(
            [sys.executable, "-B", str(script), str(old_run), *extra],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        combined = (proc.stdout or "") + (proc.stderr or "")
        assert proc.returncode == 0, (
            f"legacy analyze_run {' '.join(extra)} exited {proc.returncode}:\n{combined[-2000:]}"
        )
        assert "Traceback" not in combined, combined[-2000:]
        if "--brief" in extra:
            assert "### Brief:" in proc.stdout
        if "--timeline" in extra:
            assert "Action & Battle Timeline" in proc.stdout
        if "--leaks" in extra:
            assert "## Leak Forensics" in proc.stdout
        if "--economy" in extra:
            assert "## Economy & Wave-Call Ledger" in proc.stdout
            assert "## Power Telemetry" in proc.stdout
            assert "Fire Rain casts:" in proc.stdout
            # The legacy report only has aggregate reinforcement telemetry,
            # so no per-cast section is expected (but the summary must exist).
            assert "reinforcements:" in proc.stdout
    print("[4/4] legacy report load + analyze_run --brief/--timeline/--leaks/--economy OK")


def main() -> None:
    _verify_leak_forensics()
    _verify_economy()
    _verify_geometry()
    _verify_legacy_cli()
    print("ALL OFFLINE P1 TELEMETRY CHECKS PASSED")


if __name__ == "__main__":
    main()
