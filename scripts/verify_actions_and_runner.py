"""End-to-end Phase 3 verification:
1. Unit-verify every semantic action on Level 1 (Southport)
2. Run a simple rule-based BaselineStrategy end-to-end at 6x speed via StrategyRunner
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kr_agent import (
    ActionAPI,
    BaseStrategy,
    KR1Catalog,
    KRBridge,
    ObservationBuilder,
    StaticMapAnalyzer,
    StrategyRunner,
    launch_game,
)


class BaselineSouthportStrategy(BaseStrategy):
    """Minimal version-agnostic rule strategy to verify StrategyRunner end-to-end."""

    def __init__(self) -> None:
        self.top_slots: list[str] = []

    def on_start(self, static_map: dict[str, Any]) -> None:
        # Pick top kill-zone slots dynamically from static_map (no hardcoded map coords!)
        self.top_slots = [s["slot_id"] for s in static_map["top_kill_zone_slots"]]
        for s in static_map["slots"]:
            if s["slot_id"] not in self.top_slots:
                self.top_slots.append(s["slot_id"])

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        macro = snapshot["macro"]
        gold = macro["gold"]
        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 1. Build core defense on top kill-zone slots: barrack + mage + artillery + archers
        plan = [
            (self.top_slots[0], "barrack"),
            (self.top_slots[1], "archer"),
            (self.top_slots[2], "mage"),
            (self.top_slots[3], "artillery"),
            (self.top_slots[4], "archer"),
        ]
        for sid, ttype in plan:
            if sid in empty:
                min_cost = {"archer": 70, "barrack": 70, "mage": 100, "artillery": 125}[ttype]
                if gold >= min_cost:
                    res = api.build_tower(sid, ttype)
                    if res.ok:
                        return

        # 2. Upgrade existing towers when affordable
        for sid in self.top_slots:
            t = towers.get(sid)
            if not t or t.get("is_building"):
                continue
            for u in t.get("upgrades", []):
                if u["action"] == "upgrade" and u["affordable"]:
                    res = api.upgrade_tower(sid, u["target"])
                    if res.ok:
                        return

        # 3. Use powers when ready and enemies are present
        powers = {p["id"]: p for p in snapshot["powers"]}
        clusters = snapshot["enemy_clusters"]
        if clusters:
            front = clusters[0]
            if powers.get("reinforcements", {}).get("ready"):
                api.spawn_reinforcements(front["path_id"], min(92.0, front["avg_progress_pct"] + 4.0))
            if powers.get("fire_rain", {}).get("ready") and (
                front["count"] >= 3 or front["avg_progress_pct"] >= 60.0
            ):
                api.cast_fire_rain_on_cluster(front, lead_pct=3.5)

        # 4. Call Wave 1 immediately once opening defense is placed, and early-call waves when clear
        if macro["can_call_next_wave"]:
            if macro["wave"] == 0 and len(towers) >= 2:
                api.call_next_wave()
            elif macro["wave"] > 0 and macro["active_enemies"] <= 1:
                api.call_next_wave()


def verify_individual_actions(bridge: KRBridge) -> None:
    print("[Part 1] Verifying individual semantic actions on Level 1...")
    bridge.start_level(level_idx=1, level_mode=1, level_difficulty=2)
    bridge.wait_for_scene("in_game", timeout=25.0)
    bridge.pause()

    raw_map = bridge.get_raw_static_map()
    analyzer = StaticMapAnalyzer(raw_map)
    static_summary = analyzer.build_summary()
    api = ActionAPI(bridge, analyzer)

    raw_state = bridge.get_raw_state()
    api.bind_raw_state(raw_state)
    start_gold = raw_state["macro"]["gold"]
    slot_a = static_summary["top_kill_zone_slots"][0]["slot_id"]
    slot_b = static_summary["top_kill_zone_slots"][1]["slot_id"]

    # 1. Build barrack on slot_a
    r1 = api.build_tower(slot_a, "barrack")
    print(f"  build_tower({slot_a}, 'barrack'): {r1}")
    assert r1.ok and r1.code == "OK"

    # Advance 60 ticks (~2.0s) so build_animation completes into tower_barrack_1
    bridge.step(60)
    raw_state = bridge.get_raw_state()
    api.bind_raw_state(raw_state)
    t_a = next(t for t in raw_state["towers"] if t["slot_id"] == slot_a)
    assert t_a["template_name"] == "tower_barrack_1", f"Expected tower_barrack_1, got {t_a['template_name']}"
    assert raw_state["macro"]["gold"] == start_gold - 70

    # 2. Set barrack rally point using default_rally progress
    slot_a_info = next(s for s in static_summary["slots"] if s["slot_id"] == slot_a)
    rally_pct = slot_a_info["default_rally"]["progress_pct"]
    r2 = api.set_rally_point(slot_a, 1, rally_pct)
    print(f"  set_rally_point({slot_a}, 1, {rally_pct}%): {r2}")
    assert r2.ok and r2.code == "OK"

    # 3. Verify upgrade guard on Level 1 (Southport locks Lv2 towers in campaign tutorial!)
    r3 = api.upgrade_tower(slot_a)
    print(f"  upgrade_tower({slot_a}) [Level 1 locks Lv2]: {r3}")
    assert (not r3.ok) and r3.code == "INVALID_TARGET"

    # 4. Verify INSUFFICIENT_GOLD guard (build 2 more cheap towers so gold < 125g, then try artillery)
    assert api.build_tower(slot_b, "archer").ok
    raw_state = bridge.get_raw_state()
    api.bind_raw_state(raw_state)
    slot_c = static_summary["top_kill_zone_slots"][2]["slot_id"]
    assert api.build_tower(slot_c, "mage").ok
    raw_state = bridge.get_raw_state()
    api.bind_raw_state(raw_state)
    slot_d = static_summary["top_kill_zone_slots"][3]["slot_id"]
    r_poor = api.build_tower(slot_d, "artillery")
    print(f"  build_tower({slot_d}, 'artillery') [expect INSUFFICIENT_GOLD]: {r_poor}")
    assert (not r_poor.ok) and r_poor.code == "INSUFFICIENT_GOLD"

    # 5. Sell tower (before Wave 1 -> 100% refund of barrack's 70g!)
    gold_before_sell = raw_state["macro"]["gold"]
    r4 = api.sell_tower(slot_a)
    print(f"  sell_tower({slot_a}): {r4}")
    assert r4.ok and r4.code == "OK"
    raw_state = bridge.get_raw_state()
    assert raw_state["macro"]["gold"] == gold_before_sell + 70, (
        f"Expected full refund {gold_before_sell + 70}, got {raw_state['macro']['gold']}"
    )

    # 6. Call Wave 1
    r5 = api.call_next_wave()
    print(f"  call_next_wave(): {r5}")
    assert r5.ok and r5.code == "OK"
    bridge.step(10)
    raw_state = bridge.get_raw_state()
    assert raw_state["macro"]["wave"] == 1

    # 7. Move hero (if present)
    r6 = api.move_hero(1, 50.0)
    print(f"  move_hero(1, 50.0): {r6}")
    assert r6.code in ("OK", "NOT_FOUND")

    print("[Part 1] ALL INDIVIDUAL ACTION CHECKS PASSED!\n")


def main() -> None:
    port = 17777
    proc = launch_game(port=port, windowed=True, width=960, height=540)
    try:
        with KRBridge(port=port) as bridge:
            verify_individual_actions(bridge)

            print("[Part 2] Running BaselineSouthportStrategy via StrategyRunner @ 6x speed...")
            runner = StrategyRunner(bridge, catalog=KR1Catalog(), time_scale=6, poll_interval_s=0.06)
            report = runner.run_level(
                BaselineSouthportStrategy(),
                level_idx=1,
                level_mode=1,
                level_difficulty=2,
                restart_if_same_level=True,
            )
            print(report.to_prompt_summary())
            assert not report.runtime_errors, f"Unexpected runtime errors: {report.runtime_errors}"
            assert report.victory, "Expected BaselineSouthportStrategy to win Level 1!"

            bridge.quit_game()
            print("\nALL PHASE 3 ACTION & RUNNER CHECKS PASSED!")
    finally:
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.terminate()


if __name__ == "__main__":
    main()
