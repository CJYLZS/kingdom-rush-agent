"""Offline post-mortem analyzer for saved Kingdom Rush run reports.

Usage:
  # Inspect a single run (full summary + wave matrix + optional wave leak filter)
  python scripts/analyze_run.py runs/20261218_130755_L04_level04
  python scripts/analyze_run.py runs/20261218_130755_L04_level04 --waves 8-13

  # Wave-by-wave diff between two runs of the same level
  python scripts/analyze_run.py --diff runs/<baseline_dir> runs/<candidate_dir>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from kr_agent.runner import RunReport


def _load_report(path_str: str) -> dict[str, Any]:
    p = Path(path_str)
    if p.is_dir():
        p = p / "report.json"
    if not p.is_file():
        raise FileNotFoundError(f"report.json not found at {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_wave_range(spec: str | None) -> tuple[int, int] | None:
    if not spec:
        return None
    if "-" in spec:
        a, b = spec.split("-", 1)
        return int(a), int(b)
    v = int(spec)
    return v, v


def show_single(data: dict[str, Any], wave_range: tuple[int, int] | None) -> None:
    report = RunReport(
        level_idx=int(data.get("level_idx", 0)),
        level_mode=int(data.get("level_mode", 1)),
        level_difficulty=int(data.get("level_difficulty", 2)),
        victory=bool(data.get("victory", False)),
        stars=int(data.get("stars", 0)),
        lives_left=int(data.get("lives_left", 0)),
        waves_reached=int(data.get("waves_reached", 0)),
        wave_total=int(data.get("wave_total", 0)),
        duration_game_s=float(data.get("duration_game_s", 0.0)),
        duration_wall_s=float(data.get("duration_wall_s", 0.0)),
        time_scale=int(data.get("time_scale", 1)),
        max_idle_gold=int(data.get("max_idle_gold", 0)),
        avg_gold=float(data.get("avg_gold", 0.0)),
        leaks=data.get("leaks", []),
        leak_breakdown=data.get("leak_breakdown", {}),
        power_telemetry=data.get("power_telemetry", {}),
        barrack_telemetry=data.get("barrack_telemetry", {}),
        gold_idle_streaks=data.get("gold_idle_streaks", []),
        stall_events=data.get("stall_events", []),
        defense_coverage=data.get("defense_coverage", {}),
        battle_map_path=str(data.get("battle_map_path", "")),
        final_towers=data.get("final_towers", {}),
        upgrades=data.get("upgrades", {}),
        has_hero=bool(data.get("has_hero", False)),
        hero_telemetry=data.get("hero_telemetry", {}),
        loadout_applied=data.get("loadout_applied"),
        fire_rain_casts=data.get("fire_rain_casts", []),
        wave_snapshots=data.get("wave_snapshots", []),
        action_summary=data.get("action_summary", {}),
        runtime_errors=data.get("runtime_errors", []),
        aborted_reason=data.get("aborted_reason"),
    )
    print(report.to_prompt_summary())

    if wave_range:
        w0, w1 = wave_range
        print(f"\n### Detailed Leaks for Waves {w0}-{w1}")
        matched = [lk for lk in report.leaks if w0 <= int(lk.get("wave", 0)) <= w1]
        if not matched:
            print("  (no leaks in this wave range)")
        for lk in matched:
            print(
                f"  - W{lk['wave']:02d} @ {lk['tick_ts']}s: -{lk['lives_lost']}hp "
                f"(left={lk['lives_after']}, gold={lk['gold']}g, ready={lk.get('powers_ready', [])}, "
                f"barracks={lk.get('barracks', {})})"
            )
            for th in lk.get("threats", []):
                print(
                    f"      {th['type']} P{th['path_id']}@{th['progress_pct']}% "
                    f"hp={th['hp']} blk={th['blocked']} tags={th['tags']}"
                )


def show_diff(base_path: str, cand_path: str) -> None:
    base = _load_report(base_path)
    cand = _load_report(cand_path)

    print(f"### Run Diff: Level {cand['level_idx']}")
    print(
        f"- Baseline : {'WIN' if base['victory'] else 'LOSS'} {base['stars']}★ "
        f"lives={base['lives_left']} W{base['waves_reached']}/{base['wave_total']} "
        f"avg_gold={base['avg_gold']}g dur={base['duration_game_s']}s"
    )
    print(
        f"- Candidate: {'WIN' if cand['victory'] else 'LOSS'} {cand['stars']}★ "
        f"lives={cand['lives_left']} W{cand['waves_reached']}/{cand['wave_total']} "
        f"avg_gold={cand['avg_gold']}g dur={cand['duration_game_s']}s"
    )
    print("\n| Wave | Base Lives | Cand Lives | Delta | Base Gold | Cand Gold | Cand Leaks |")
    print("| :---: | :---: | :---: | :---: | :---: | :---: | :--- |")

    b_map = {int(w["wave"]): w for w in base.get("wave_snapshots", [])}
    c_map = {int(w["wave"]): w for w in cand.get("wave_snapshots", [])}
    for w in sorted(set(b_map.keys()) | set(c_map.keys())):
        bw, cw = b_map.get(w), c_map.get(w)
        bl = bw["lives"] if bw else "-"
        cl = cw["lives"] if cw else "-"
        delta = (
            f"{cw['lives'] - bw['lives']:+d}"
            if (bw is not None and cw is not None)
            else "-"
        )
        bg = f"{bw['gold']}g" if bw else "-"
        cg = f"{cw['gold']}g" if cw else "-"
        cleak = str(cw.get("leaks_summary", "")) if cw else ""
        print(f"| W{w:02d} | {bl} | {cl} | {delta} | {bg} | {cg} | {cleak} |")


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline post-mortem analyzer for Kingdom Rush runs")
    parser.add_argument("run_path", nargs="?", help="Path to run directory or report.json")
    parser.add_argument("--waves", type=str, default=None, help="Filter detailed leaks by wave or range (e.g. 9-13)")
    parser.add_argument("--diff", nargs=2, metavar=("BASE", "CAND"), help="Compare two run directories/reports")
    args = parser.parse_args()

    if args.diff:
        show_diff(args.diff[0], args.diff[1])
        return 0
    if not args.run_path:
        parser.error("Provide a run directory/report.json or use --diff BASE CAND")
    show_single(_load_report(args.run_path), _parse_wave_range(args.waves))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
