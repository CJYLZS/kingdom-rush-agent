"""CLI tool for running Kingdom Rush strategy scripts at high speed and dumping map summaries.

Examples:
  # 1. Inspect a level's static map topology & kill zones before writing a strategy
  python scripts/run_strategy.py --dump-map --level 2

  # 2. Run a strategy script on Level 1 at 6x speed (auto-launches & closes game)
  python scripts/run_strategy.py strategies/example_general.py --level 1 --speed 6

  # 3. Run a general strategy across multiple levels in one game session
  python scripts/run_strategy.py strategies/example_general.py --levels 1,2 --diff 2 --speed 6

  # 4. Attach to an already-running Kingdom Rush instance (no restart overhead)
  python scripts/run_strategy.py strategies/example_general.py --level 2 --speed 6 --attach
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from kr_agent import (
    BaseStrategy,
    KRBridge,
    StaticMapAnalyzer,
    StrategyRunner,
    get_catalog,
    launch_game,
    level_mode_name,
    render_map_png,
    render_map_reading_guide,
)


def load_strategy(script_path: Path) -> Any:
    """Dynamically load a strategy instance from a Python file.

    Discovery order:
      1. Module-level factory function `create_strategy()`
      2. Class named `Strategy` (if defined in the module)
      3. First subclass of `BaseStrategy` defined in the module
      4. First class defined in the module that implements `step`
    """
    if not script_path.is_file():
        raise FileNotFoundError(f"Strategy file not found: {script_path}")

    mod_name = f"_kr_strategy_{script_path.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, str(script_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module spec from {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if callable(getattr(module, "create_strategy", None)):
        return module.create_strategy()

    if hasattr(module, "Strategy"):
        cls = getattr(module, "Strategy")
        if inspect.isclass(cls) and cls.__module__ == mod_name:
            return cls()

    for _, obj in inspect.getmembers(module, inspect.isclass):
        if obj.__module__ == mod_name and issubclass(obj, BaseStrategy) and obj is not BaseStrategy:
            return obj()

    for _, obj in inspect.getmembers(module, inspect.isclass):
        if obj.__module__ == mod_name and callable(getattr(obj, "step", None)):
            return obj()

    raise ValueError(
        f"No strategy class or create_strategy() factory found in {script_path}. "
        "Define a subclass of BaseStrategy (or a class with a step(static_map, snapshot, api) method)."
    )


def parse_levels(level_arg: int | None, levels_arg: str | None) -> list[int]:
    if levels_arg:
        return [int(x.strip()) for x in levels_arg.split(",") if x.strip()]
    if level_arg is not None:
        return [int(level_arg)]
    return [1]


def load_baseline_reports(out_root: Path, prefix: str) -> dict[tuple[int, int], dict]:
    """Load report.json files matching a timestamp prefix, keyed by (level_idx, level_mode)."""
    result: dict[tuple[int, int], dict] = {}
    if not out_root.is_dir():
        return result
    for d in sorted(out_root.iterdir()):
        if d.is_dir() and d.name.startswith(prefix):
            rfile = d / "report.json"
            if rfile.is_file():
                try:
                    data = json.loads(rfile.read_text(encoding="utf-8"))
                    lvl = int(data["level_idx"])
                    mode = int(data.get("level_mode", 1) or 1)
                    result[(lvl, mode)] = data
                except Exception:
                    pass
    return result


def _score_tuple(d: dict) -> tuple[int, int, int, int]:
    return (
        1 if d.get("victory") else 0,
        int(d.get("stars", 0)),
        int(d.get("lives_left", 0)),
        int(d.get("waves_reached", 0)),
    )


_MODE_SHORT = {1: "Camp", 2: "Heroic", 3: "Iron", 4: "Endless"}


def _mode_short(mode: Any) -> str:
    try:
        m = int(mode)
    except (TypeError, ValueError):
        m = 1
    return _MODE_SHORT.get(m, level_mode_name(m))


def _mode_result_tag(d: dict) -> str:
    """Mode-aware Result column label (Campaign keeps the legacy wording)."""
    if d.get("aborted_reason"):
        return "ABORTED"
    mode = int(d.get("level_mode", 1) or 1)
    if mode == 2:
        return "HEROIC WIN" if d.get("victory") else "HEROIC LOSS"
    if mode == 3:
        return "IRON WIN" if d.get("victory") else "IRON LOSS"
    return "VICTORY" if d.get("victory") else "DEFEAT"


def _baseline_tag(d: dict) -> str:
    """Mode-aware baseline comparison tag (never just a star count for Heroic/Iron)."""
    mode = int(d.get("level_mode", 1) or 1)
    if d.get("victory"):
        if mode == 2:
            return f"HEROIC WIN {d.get('lives_left', 0)}hp"
        if mode == 3:
            return f"IRON WIN {d.get('lives_left', 0)}hp"
        return f"WIN {d.get('stars', 0)}★/{d.get('lives_left', 0)}hp"
    label = {2: "HEROIC LOSS ", 3: "IRON LOSS "}.get(mode, "LOSS ")
    return f"{label}W{d.get('waves_reached', 0)}/{d.get('wave_total', 0)}"


def render_batch_summary(reports: list, baseline: dict[Any, dict] | None = None) -> str:
    lines = ["### Batch Summary"]
    pt_ids = {pid for r in reports for pid in (r.power_telemetry or {}).keys()}
    offense_id = "fire_rain" if ("fire_rain" in pt_ids or "lightning" not in pt_ids) else "lightning"
    offense_col = "FireRain" if offense_id == "fire_rain" else "Lightning"
    if baseline:
        lines.append(
            f"| Level | Mode | Result | Stars | Lives | Wave | GameTime | AvgGold | {offense_col} | Leaks | vs Baseline |"
        )
        lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |")
    else:
        lines.append(f"| Level | Mode | Result | Stars | Lives | Wave | GameTime | AvgGold | {offense_col} | Leaks |")
        lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")

    for r in reports:
        d = r.to_dict()
        mode_num = int(d.get("level_mode", 1) or 1)
        res_str = _mode_result_tag(d)
        off_stats = d.get("power_telemetry", {}).get(offense_id, {})
        fr_casts = off_stats.get("casts", 0)
        fr_idle = off_stats.get("idle_ready_pct", 0)
        leaks_cnt = len(d.get("leaks", []))
        stalled = [
            f"W{ws['wave']}({ws['duration_s']:.0f}s)"
            for ws in d.get("wave_snapshots", [])
            if (ws.get("duration_s") or 0) >= 150.0
        ]
        gt_str = f"{d['duration_game_s']:.0f}s" + (f" [STALL:{','.join(stalled)}]" if stalled else "")
        row = (
            f"| L{d['level_idx']:02d} | {_mode_short(mode_num)} | {res_str} | {d['stars']} | {d['lives_left']} | "
            f"{d['waves_reached']}/{d['wave_total']} | {gt_str} | {d['avg_gold']:.0f}g | "
            f"{fr_casts} ({fr_idle}% idle) | {leaks_cnt} |"
        )
        if baseline:
            prev = baseline.get((int(d["level_idx"]), mode_num))
            if prev is None:
                legacy = baseline.get(d["level_idx"])
                if legacy is not None and int(legacy.get("level_mode", 1) or 1) == mode_num:
                    prev = legacy
            if prev is None:
                diff_str = "N/A"
            else:
                cur_s, prev_s = _score_tuple(d), _score_tuple(prev)
                prev_tag = _baseline_tag(prev)
                if cur_s > prev_s:
                    diff_str = f"IMPROVED (was {prev_tag})"
                elif cur_s < prev_s:
                    diff_str = f"**REGRESSED** (was {prev_tag})"
                else:
                    diff_str = f"SAME ({prev_tag})"
            row += f" {diff_str} |"
        lines.append(row)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Kingdom Rush High-Speed Strategy Runner & Map Dumper")
    parser.add_argument("strategy", nargs="?", help="Path to Python strategy script (omit if using --dump-map)")
    parser.add_argument(
        "--game",
        choices=["kr1", "kr3"],
        default="kr1",
        help="Game version profile: kr1=Kingdom Rush (default), kr3=Kingdom Rush Origins",
    )
    parser.add_argument("--level", type=int, default=None, help="Single level index to run (e.g. 1, 2, ...)")
    parser.add_argument("--levels", type=str, default=None, help="Comma-separated list of levels (e.g. 1,2,3)")
    parser.add_argument("--mode", type=int, default=1, help="Game mode: 1=Campaign, 2=Heroic, 3=Iron, 4=Endless")
    parser.add_argument("--diff", type=int, default=2, help="Difficulty: 1=Easy, 2=Normal, 3=Veteran/Hard")
    parser.add_argument("--slot", type=int, default=1, help="Save slot index (default: 1)")
    parser.add_argument("--speed", type=int, default=6, help="Simulation time scale 1..16 (default: 6)")
    parser.add_argument("--poll", type=float, default=0.06, help="Poll interval in wall seconds (default: 0.06)")
    parser.add_argument("--max-wall", type=float, default=240.0, help="Max wall-clock seconds per level (default: 240)")
    parser.add_argument("--port", type=int, default=17777, help="Bridge TCP port (default: 17777)")
    parser.add_argument("--attach", action="store_true", help="Attach to an already-running game bridge")
    parser.add_argument("--keep-open", action="store_true", help="Do not quit the game process after finishing")
    parser.add_argument("--dump-map", action="store_true", help="Dump StaticMapSummary JSON for the target level(s) and exit")
    parser.add_argument("--dump-meta", action="store_true", help="Dump save-slot stars, upgrades, and unlocked heroes and exit")
    parser.add_argument("--print-catalog", action="store_true", help="Print the selected game's catalog reference and exit")
    parser.add_argument("--hero", type=str, default=None, help="In-memory hero override (e.g. hero_gerald, hero_alleria, or none)")
    parser.add_argument(
        "--upgrades",
        type=str,
        default=None,
        help="In-memory upgrade levels (e.g. rain=3,reinforcements=2 or all=5 or all=0)",
    )
    parser.add_argument(
        "--stage-budget",
        action="store_true",
        help="For direct level jumps: grant compliant stage progression budget (unlocked_level=N, stars=(N-1)*stars_per_level, memory-only)",
    )
    parser.add_argument(
        "--stars-per-level",
        type=int,
        default=3,
        help="Stars per preceding level when --stage-budget is enabled (default: 3)",
    )
    parser.add_argument(
        "--sandbox-loadout",
        action="store_true",
        help="Allow --upgrades/--hero to exceed progression limits (memory-only, never modifies save file)",
    )
    parser.add_argument("--out-dir", type=str, default=str(ROOT_DIR / "runs"), help="Directory to save run reports")
    parser.add_argument(
        "--compare",
        type=str,
        default=None,
        help="Timestamp prefix in --out-dir (e.g. 20261218_125424) to diff against and detect regressions",
    )
    args = parser.parse_args()

    catalog = get_catalog(args.game)
    if args.print_catalog:
        print(catalog.render_prompt_reference())
        return 0

    if not args.dump_map and not args.dump_meta and not args.strategy:
        parser.error("Provide a strategy script path, or use --dump-map / --dump-meta / --print-catalog.")

    cli_loadout: dict[str, Any] | None = None
    if args.hero is not None or args.upgrades is not None:
        cli_loadout = {}
        if args.hero is not None:
            cli_loadout["hero"] = args.hero.strip()
        if args.upgrades is not None:
            up_dict: dict[str, int] = {}
            all_tracks = list(catalog.get_upgrades().keys())
            for part in args.upgrades.split(","):
                part = part.strip()
                if not part:
                    continue
                if "=" not in part:
                    parser.error(f"Invalid --upgrades entry '{part}', expected key=level (e.g. rain=3 or all=5)")
                k, v = part.split("=", 1)
                k = k.strip()
                lv = int(v.strip())
                if k == "all":
                    for tr in all_tracks:
                        up_dict[tr] = lv
                else:
                    up_dict[k] = lv
            cli_loadout["upgrades"] = up_dict

    levels = parse_levels(args.level, args.levels)
    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    proc = None
    if not args.attach:
        proc = launch_game(game=args.game, port=args.port, windowed=True, width=960, height=540)

    exit_code = 0
    try:
        with KRBridge(port=args.port) as bridge:
            if args.dump_meta:
                stage_lvl = levels[0] if (args.stage_budget and levels) else None
                meta = bridge.get_meta_state(
                    slot_idx=args.slot,
                    stage_level=stage_lvl,
                    stars_per_level=args.stars_per_level,
                    level_mode=args.mode,
                )
                print(json.dumps(meta, indent=2, ensure_ascii=False), flush=True)
            elif args.dump_map:
                for lvl in levels:
                    meta = {}
                    try:
                        meta = bridge.get_meta_state(
                            slot_idx=args.slot,
                            stage_level=lvl if args.stage_budget else None,
                            stars_per_level=args.stars_per_level,
                            level_mode=args.mode,
                        )
                    except Exception:
                        meta = {}
                    bridge.start_level(
                        level_idx=lvl,
                        level_mode=args.mode,
                        level_difficulty=args.diff,
                        slot_idx=args.slot,
                    )
                    bridge.wait_for_scene("in_game", timeout=25.0)
                    bridge.pause()
                    raw_map = bridge.get_raw_static_map()
                    raw_state = bridge.get_raw_state()
                    analyzer = StaticMapAnalyzer(raw_map)
                    summary = analyzer.build_summary()
                    summary["initial_gold"] = raw_state["macro"]["gold"]
                    summary["initial_lives"] = raw_state["macro"]["lives"]
                    summary["wave_total"] = raw_state["macro"]["wave_total"]
                    summary["powers"] = [p["id"] for p in raw_state["powers"]]
                    summary["has_hero"] = raw_state.get("hero") is not None
                    if meta:
                        summary["meta_state"] = {
                            "slot_idx": meta.get("slot_idx", args.slot),
                            "total_stars": meta.get("total_stars", 0),
                            "budget_stars": meta.get("total_stars", 0),
                            "level_mode": meta.get("level_mode", args.mode),
                            "level_mode_name": level_mode_name(
                                meta.get("level_mode", args.mode)
                            ),
                            "unlocked_level": meta.get("unlocked_level", 0),
                            "unlocked_heroes": meta.get("unlocked_heroes", []),
                        }
                        for extra_key in (
                            "budget_mode",
                            "slot_total_stars",
                            "slot_unlocked_level",
                            "spent_stars",
                            "selected_hero",
                        ):
                            if extra_key in meta:
                                summary["meta_state"][extra_key] = meta[extra_key]

                    game_tag = "" if args.game == "kr1" else f"{args.game}_"
                    map_file = out_root / f"map_{game_tag}L{lvl:02d}_m{args.mode}_d{args.diff}.json"
                    png_file = out_root / f"map_{game_tag}L{lvl:02d}_m{args.mode}_d{args.diff}.png"
                    render_map_png(analyzer, png_file)
                    summary["map_image_path"] = str(png_file)
                    map_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
                    up = summary.get("upgrades", {})
                    up_tot = sum(int(v) for v in up.values()) if up else 0
                    mode_name = level_mode_name(args.mode)
                    meta_tag = ""
                    if meta:
                        meta_tag = (
                            f", slot_stars={meta.get('slot_total_stars', meta.get('total_stars', 0))}, "
                            f"budget_stars={meta.get('total_stars', 0)}, "
                            f"budget_mode={meta.get('budget_mode', 'slot')}, "
                            f"unlocked_lv={meta.get('unlocked_level', 0)}, "
                            f"unlocked_heroes={meta.get('unlocked_heroes', [])}, "
                            f"selected_hero={meta.get('selected_hero')}, "
                            f"spent_stars={meta.get('spent_stars', 0)}"
                        )
                    print(
                        f"=== Level {lvl} ({summary['level_name']}) | mode={mode_name} (mode={args.mode}), "
                        f"diff={args.diff} | gold={summary['initial_gold']}g, "
                        f"lives={summary['initial_lives']}, waves={summary['wave_total']}, "
                        f"powers={summary['powers']}, hero={summary['has_hero']}, "
                        f"upgrades={up}(total={up_tot}){meta_tag} ===",
                        flush=True,
                    )
                    pb_brief = [
                        f"s{pb.get('slot_id')}={pb.get('template_name')}(L{pb.get('level', 1)})"
                        for pb in summary.get("prebuilt_towers", [])
                    ]
                    print(
                        f"game={args.game}, mode={mode_name}, "
                        f"max_upgrade_level={summary.get('max_upgrade_level')}, "
                        f"locked_hero={summary.get('locked_hero')}, "
                        f"locked_towers={summary.get('locked_towers', [])}, "
                        f"prebuilt_towers={pb_brief}",
                        flush=True,
                    )
                    print("\n--- Visual Map & Reading Guide ---", flush=True)
                    print(render_map_reading_guide(summary, png_file), flush=True)
                    print(f"Full JSON saved to: {map_file}\n", flush=True)
            else:
                strategy_path = Path(args.strategy).resolve()
                runner = StrategyRunner(
                    bridge,
                    catalog=catalog,
                    time_scale=args.speed,
                    poll_interval_s=args.poll,
                    max_wall_seconds=args.max_wall,
                )
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                all_won = True
                batch_reports = []

                for lvl in levels:
                    strategy = load_strategy(strategy_path)
                    run_tag = "" if args.game == "kr1" else f"{args.game}_"
                    if args.mode == 1:
                        run_dir = out_root / f"{ts}_{run_tag}L{lvl:02d}_{strategy_path.stem}"
                    else:
                        run_dir = out_root / f"{ts}_{run_tag}L{lvl:02d}_m{args.mode}_{strategy_path.stem}"
                    run_dir.mkdir(parents=True, exist_ok=True)
                    report = runner.run_level(
                        strategy,
                        level_idx=lvl,
                        level_mode=args.mode,
                        level_difficulty=args.diff,
                        slot_idx=args.slot,
                        restart_if_same_level=True,
                        battle_map_path=run_dir / "battle_overlay.png",
                        loadout=cli_loadout,
                        sandbox_loadout=args.sandbox_loadout,
                        stage_budget=args.stage_budget,
                        stars_per_level=args.stars_per_level,
                    )
                    batch_reports.append(report)
                    (run_dir / "report.json").write_text(
                        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    (run_dir / "action_log.json").write_text(
                        json.dumps(report.action_log, indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )

                    print(report.to_prompt_summary(), flush=True)
                    print(f"- Full logs saved to: {run_dir}\n", flush=True)
                    if not report.victory:
                        all_won = False

                baseline = load_baseline_reports(out_root, args.compare) if args.compare else None
                print(render_batch_summary(batch_reports, baseline), flush=True)

                if not all_won:
                    exit_code = 2

            if not args.attach and not args.keep_open:
                bridge.quit_game()
    finally:
        if proc is not None and not args.keep_open:
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.terminate()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
