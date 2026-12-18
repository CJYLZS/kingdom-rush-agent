"""End-to-end Phase 2 verification script: StaticMapSummary + BattleSnapshot on Level 1."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kr_agent import (
    GameAdapter,
    KR1Catalog,
    KRBridge,
    ObservationBuilder,
    StaticMapAnalyzer,
    launch_game,
)


def main() -> None:
    port = 17777
    print("[1/4] Launching Kingdom Rush into Level 1 (Southport)...")
    proc = launch_game(port=port, windowed=True, width=960, height=540)

    try:
        with KRBridge(port=port) as bridge:
            assert isinstance(bridge, GameAdapter), "KRBridge must satisfy GameAdapter protocol!"
            bridge.start_level(level_idx=1, level_mode=1, level_difficulty=2)
            bridge.wait_for_scene("in_game", timeout=25.0)
            bridge.pause()

            # 1. Static map summary
            raw_map = bridge.get_raw_static_map()
            analyzer = StaticMapAnalyzer(raw_map)
            static_summary = analyzer.build_summary()
            print(
                f"[2/4] StaticMapSummary OK: level={static_summary['level_idx']} "
                f"paths={len(static_summary['paths'])} slots={len(static_summary['slots'])}"
            )
            assert len(static_summary["paths"]) >= 1
            assert len(static_summary["slots"]) >= 6
            assert len(static_summary["top_kill_zone_slots"]) >= 1

            # Verify progress_to_world <-> world_to_nearest_progress roundtrip
            wx, wy = analyzer.progress_to_world(1, 50.0)
            rpid, rpct, rdist = analyzer.world_to_nearest_progress(wx, wy)
            assert rpid == 1 and abs(rpct - 50.0) <= 2.5 and rdist <= 10.0, (
                f"Path roundtrip mismatch: got ({rpid}, {rpct}%, dist={rdist})"
            )

            print("      Top kill-zone slots:", static_summary["top_kill_zone_slots"][:3])
            print("      Sample slot[0]:", json.dumps(static_summary["slots"][0], ensure_ascii=False))

            # 2. Dynamic battle snapshot
            catalog = KR1Catalog()
            obs_builder = ObservationBuilder(analyzer, catalog)
            raw_state = bridge.get_raw_state()
            snapshot = obs_builder.build_snapshot(raw_state)

            print(
                f"[3/4] BattleSnapshot OK: gold={snapshot['macro']['gold']} "
                f"lives={snapshot['macro']['lives']} empty_slots={len(snapshot['empty_slots'])} "
                f"powers={[p['id'] for p in snapshot['powers']]} "
                f"next_wave={snapshot['next_wave']}"
            )
            assert snapshot["macro"]["gold"] > 0
            assert len(snapshot["empty_slots"]) == len(static_summary["slots"])
            assert snapshot["next_wave"] is not None
            assert len(snapshot["next_wave"]["entrances"]) >= 1

            # 3. Catalog reference check
            ref_text = catalog.render_prompt_reference()
            print(f"[4/4] KR1Catalog prompt reference generated ({len(ref_text)} chars)")
            assert "tower_archer_1" in ref_text and "tower_tesla" in ref_text

            bridge.quit_game()
            print("ALL PHASE 2 OBSERVATION CHECKS PASSED!")
    finally:
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.terminate()


if __name__ == "__main__":
    main()
