"""End-to-end Phase 1 verification script for the Kingdom Rush Lua <-> Python Bridge."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kr_agent import KRBridge, launch_game


def main() -> None:
    port = 17777
    print("[1/6] Launching Kingdom Rush with -custom_script kr_bridge...")
    proc = launch_game(port=port, windowed=True, width=960, height=540)

    try:
        with KRBridge(port=port) as bridge:
            ping = bridge.ping()
            print(f"[2/6] Ping OK: {ping}")
            assert ping["pong"] is True

            initial = bridge.get_scene_state()
            print(f"      Initial scene: {initial}")
            bridge.start_level(level_idx=1, level_mode=1, level_difficulty=2)

            state = bridge.wait_for_scene("in_game", timeout=25.0)
            print(
                f"[3/6] Entered in_game: level={state['level_idx']} "
                f"gold={state['gold']} lives={state['lives']} "
                f"wave={state['wave']}/{state['wave_total']} tick={state['tick']}"
            )
            assert state["level_idx"] == 1
            assert state["gold"] > 0

            # Test pause
            p1 = bridge.pause()
            tick_paused = p1["tick"]
            time.sleep(0.5)
            s_after_wait = bridge.get_scene_state()
            print(f"[4/6] Pause check: tick_before={tick_paused}, tick_after_0.5s={s_after_wait['tick']}")
            assert s_after_wait["paused"] is True
            assert s_after_wait["tick"] == tick_paused, "Tick should not advance while paused!"

            # Test deterministic step while paused
            st = bridge.step(5)
            print(f"[5/6] Step(5) while paused: tick={st['tick']} (expected {tick_paused + 5})")
            assert st["tick"] == tick_paused + 5

            # Test resume + time scale comparison
            bridge.resume()
            bridge.set_time_scale(1)
            t0 = bridge.get_scene_state()["tick"]
            time.sleep(0.5)
            t1 = bridge.get_scene_state()["tick"]
            dt_1x = t1 - t0

            bridge.set_time_scale(4)
            t2 = bridge.get_scene_state()["tick"]
            time.sleep(0.5)
            t3 = bridge.get_scene_state()["tick"]
            dt_4x = t3 - t2
            bridge.set_time_scale(1)

            print(f"[6/6] Time scale check: 1x={dt_1x} ticks/0.5s, 4x={dt_4x} ticks/0.5s")
            assert dt_1x > 0, "Game ticks did not advance after resume!"
            assert dt_4x > dt_1x * 2, f"Expected 4x speed to be significantly faster than 1x ({dt_4x} vs {dt_1x})"

            bridge.quit_game()
            print("ALL PHASE 1 BRIDGE CHECKS PASSED!")
    finally:
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.terminate()


if __name__ == "__main__":
    main()
