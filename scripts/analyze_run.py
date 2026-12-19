"""Offline post-mortem analyzer for saved Kingdom Rush run reports.

Usage:
  # Inspect a single run (full summary + wave matrix + optional wave leak filter)
  python scripts/analyze_run.py runs/20261218_130755_L04_level04
  python scripts/analyze_run.py runs/20261218_130755_L04_level04 --brief
  python scripts/analyze_run.py runs/20261218_130755_L04_level04 --timeline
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


def load_report(path_str: str) -> dict[str, Any]:
    """Load a saved report dict, filling defaults for legacy report.json files."""
    p = Path(path_str)
    if p.is_dir():
        p = p / "report.json"
    if not p.is_file():
        raise FileNotFoundError(f"report.json not found at {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"report.json is not a JSON object: {p}")
    # P1 fields were added after older runs were saved; always expose safe
    # empty containers so downstream rendering never depends on key presence.
    for field_name in ("leak_forensics", "economy_ledger", "reinforcement_casts"):
        if not isinstance(data.get(field_name), list):
            data[field_name] = []
    for field_name in (
        "leaks",
        "fire_rain_casts",
        "wave_snapshots",
        "time_slice_snapshots",
        "build_timeline",
        "runtime_errors",
        "locked_towers",
    ):
        if not isinstance(data.get(field_name), list):
            data[field_name] = []
    for field_name in (
        "leak_breakdown",
        "power_telemetry",
        "barrack_telemetry",
        "combat_stats",
        "defense_coverage",
        "final_towers",
        "upgrades",
        "hero_telemetry",
        "encountered_enemies",
        "action_summary",
    ):
        if not isinstance(data.get(field_name), dict):
            data[field_name] = {}
    return data


# Backwards-compatible private alias used by older scripts.
_load_report = load_report


def _parse_wave_range(spec: str | None) -> tuple[int, int] | None:
    if not spec:
        return None
    if "-" in spec:
        a, b = spec.split("-", 1)
        return int(a), int(b)
    v = int(spec)
    return v, v


def _load_action_log(path_str: str) -> list[dict[str, Any]]:
    p = Path(path_str)
    log_p = (p / "action_log.json") if p.is_dir() else (p.parent / "action_log.json")
    if not log_p.is_file():
        return []
    try:
        return json.loads(log_p.read_text(encoding="utf-8"))
    except Exception:
        return []


def _build_report(data: dict[str, Any]) -> RunReport:
    return RunReport(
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
        combat_stats=data.get("combat_stats", {}) if isinstance(data.get("combat_stats"), dict) else {},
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
        reinforcement_casts=data.get("reinforcement_casts", []),
        leak_forensics=data.get("leak_forensics", []),
        economy_ledger=data.get("economy_ledger", []),
        wave_snapshots=data.get("wave_snapshots", []),
        time_slice_snapshots=data.get("time_slice_snapshots", []),
        locked_hero=bool(data.get("locked_hero", False)),
        max_upgrade_level=int(data.get("max_upgrade_level", 5)),
        locked_towers=data.get("locked_towers", []),
        encountered_enemies=data.get("encountered_enemies", {}),
        build_timeline=data.get("build_timeline", []),
        action_summary=data.get("action_summary", {}),
        runtime_errors=data.get("runtime_errors", []),
        aborted_reason=data.get("aborted_reason"),
    )


def show_brief(data: dict[str, Any]) -> None:
    report = _build_report(data)
    res = "ABORTED" if report.aborted_reason else ("VICTORY" if report.victory else "DEFEAT")
    print(
        f"### Brief: L{report.level_idx:02d} mode={report.level_mode} diff={report.level_difficulty} | "
        f"{res} W{report.waves_reached}/{report.wave_total} lives={report.lives_left} dur={report.duration_game_s:.1f}s"
    )
    towers = [
        f"s{sid}:{t.get('template', t.get('type', '?'))}(L{t.get('level', 1)})"
        for sid, t in sorted(report.final_towers.items(), key=lambda kv: (0, int(kv[0])) if kv[0].isdigit() else (1, kv[0]))
    ]
    print(f"- Final Towers ({len(towers)}): {', '.join(towers) or 'none'}")
    combat = report.combat_stats if isinstance(report.combat_stats, dict) else {}
    if combat:
        by_slot = combat.get("by_slot") if isinstance(combat.get("by_slot"), dict) else {}
        totals_c = combat.get("totals") if isinstance(combat.get("totals"), dict) else {}

        def _cnum(value: Any) -> float:
            try:
                return float(value or 0.0)
            except (TypeError, ValueError):
                return 0.0

        def _cint(value: Any) -> int:
            try:
                return int(round(float(value or 0.0)))
            except (TypeError, ValueError):
                return 0

        def _cslot_key(item: tuple[str, Any]) -> tuple[int, int, str]:
            text = str(item[0])
            return (0, int(text), "") if text.isdigit() else (1, 0, text)

        slot_rows: list[tuple[float, str, dict[str, Any]]] = []
        for sid, rec in by_slot.items():
            if isinstance(rec, dict):
                slot_rows.append((_cnum(rec.get("damage")), str(rec.get("slot_id", sid)), rec))
        slot_rows.sort(key=lambda item: (-item[0], _cslot_key((item[1], None))))
        total_c = _cnum(totals_c.get("total_damage"))
        if total_c <= 0:
            buckets_c = combat.get("buckets") if isinstance(combat.get("buckets"), dict) else {}
            total_c = sum(row[0] for row in slot_rows) + sum(
                _cnum(rec.get("damage")) for rec in buckets_c.values() if isinstance(rec, dict)
            )
        top_parts: list[str] = []
        for damage, sid, rec in slot_rows[:3]:
            share = (100.0 * damage / total_c) if total_c > 0 else 0.0
            ttype = str(rec.get("tower_type") or rec.get("tower") or "?")
            top_parts.append(
                f"s{sid}:{ttype} L{_cint(rec.get('level'))} {damage:.0f}dmg ({share:.1f}%, {_cint(rec.get('kills'))}k)"
            )
        print(f"- Combat Top 3 Towers: {', '.join(top_parts) or 'none'}")
        block_parts: list[str] = []
        for _damage, sid, rec in sorted(
            (row for row in slot_rows if _cnum(row[2].get("block_seconds")) > 0
             or _cnum(row[2].get("soldier_damage_taken")) > 0 or _cint(row[2].get("soldier_deaths")) > 0),
            key=lambda row: (-_cnum(row[2].get("block_seconds")), row[0], _cslot_key((row[1], None))),
        ):
            block_parts.append(
                f"s{sid}:block={_cnum(rec.get('block_seconds')):.1f}s,"
                f"taken={_cnum(rec.get('soldier_damage_taken')):.0f},"
                f"deaths={_cint(rec.get('soldier_deaths'))}"
            )
        print(f"- Barracks Blocking: {', '.join(block_parts) or 'none'}")
    cov = report.defense_coverage or {}
    if "fixable_blind_spots" in cov:
        print(
            f"- Blind Spots: fixable={cov.get('fixable_blind_spots', {})}, "
            f"unbuildable_no_slot={cov.get('unbuildable_blind_spots', {})}"
        )
    elif cov.get("blind_spots"):
        print(f"- Blind Spots: {cov.get('blind_spots')}")
    if report.encountered_enemies:
        e_brief = [
            f"{k}(W{v.get('first_wave', '?')}+,{v.get('hp_max', '?')}hp,"
            f"arm={int(round(float(v.get('armor', 0))*100))}%,mres={int(round(float(v.get('magic_armor', 0))*100))}%)"
            for k, v in sorted(report.encountered_enemies.items(), key=lambda kv: int(kv[1].get("first_wave", 99)))
        ]
        print(f"- Encountered Enemies: {'; '.join(e_brief)}")
    if report.leaks:
        print(f"- Leaks ({len(report.leaks)} events):")
        forensics = report.leak_forensics or []

        def _matching_forensics(lk: dict[str, Any], top_threat: dict[str, Any]) -> list[dict[str, Any]]:
            matches: list[dict[str, Any]] = []
            try:
                lk_wave = int(lk.get("wave", 0) or 0)
                lk_t = float(lk.get("tick_ts", 0.0) or 0.0)
            except (TypeError, ValueError):
                lk_wave, lk_t = 0, 0.0
            for rec in forensics:
                if int(rec.get("leak_wave", 0) or 0) != lk_wave:
                    continue
                try:
                    rec_t = float(rec.get("leak_time", 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                if abs(rec_t - lk_t) <= 0.11:
                    matches.append(rec)
            if not matches and top_threat.get("id") is not None:
                try:
                    top_id = int(top_threat["id"])
                    matches = [rec for rec in forensics if int(rec.get("enemy_id", -1)) == top_id]
                except (TypeError, ValueError):
                    matches = []
            return matches

        def _forensic_brief(rec: dict[str, Any]) -> str:
            try:
                unblocked = float(rec.get("unblocked_duration_s", 0.0) or 0.0)
            except (TypeError, ValueError):
                unblocked = 0.0
            towers = rec.get("towers_traversed") or []
            t_parts: list[str] = []
            for t in towers[:4]:
                if t.get("duration_s") is not None:
                    detail = f"{float(t.get('duration_s', 0.0) or 0.0):.1f}s"
                else:
                    detail = f"{int(t.get('ticks_in_range', 0) or 0)}t"
                t_parts.append(
                    f"s{t.get('slot_id', '?')}:{t.get('tower_type', '?')} "
                    f"L{t.get('level', 1)}({detail})"
                )
            if len(towers) > 4:
                t_parts.append(f"+{len(towers) - 4}")
            towers_txt = ", ".join(t_parts) or "none"
            return f"unblocked={unblocked:.1f}s towers=[{towers_txt}]"

        for lk in report.leaks[:8]:
            th = lk["threats"][0] if lk.get("threats") else {}
            sw = f" spawned=W{th['spawn_wave']}" if th.get("spawn_wave") is not None else ""
            recs = _matching_forensics(lk, th)
            forensic_suffix = ""
            if recs:
                forensic_suffix = " | forensic: " + " ; ".join(
                    _forensic_brief(rec) for rec in recs[:2]
                )
                if len(recs) > 2:
                    forensic_suffix += f" ; (+{len(recs) - 2} more)"
            print(
                f"  - W{lk['wave']:02d}@{lk['tick_ts']}s -{lk['lives_lost']}hp (left={lk['lives_after']}, gold={lk['gold']}g): "
                f"{th.get('type', '?')} P{th.get('path_id', '?')}@{th.get('progress_pct', '?')}% hp={th.get('hp', '?')} "
                f"tags={th.get('tags', [])}{sw}{forensic_suffix}"
            )


def show_timeline(data: dict[str, Any], action_log: list[dict[str, Any]]) -> None:
    events: list[tuple[float, str]] = []
    bt = data.get("build_timeline") or []
    if bt:
        for b in bt:
            ts = float(b.get("tick_ts", 0.0))
            events.append((
                ts,
                f"W{int(b.get('wave', 0)):02d}@{ts:5.1f}s | {b.get('action')} s{b.get('slot_id')}->{b.get('target')} "
                f"(gold_before={b.get('gold_before', '?')}g)",
            ))
    elif action_log:
        for a in action_log:
            if a.get("ok") and a.get("action") in ("build_tower", "upgrade_tower", "sell_tower", "call_next_wave"):
                ts = float(a.get("tick_ts", 0.0))
                args_a = a.get("args") or {}
                detail = (
                    f"s{args_a.get('slot_id')}->{args_a.get('tower_type') or args_a.get('target') or a.get('action')}"
                    if "slot_id" in args_a
                    else str(a.get("action"))
                )
                events.append((ts, f"W{int(a.get('wave', 0)):02d}@{ts:5.1f}s | {a.get('action')} {detail}"))
    for c in data.get("fire_rain_casts") or []:
        ts = float(c.get("tick_ts", 0.0))
        pid = c.get("power_id", "fire_rain")
        events.append((
            ts,
            f"W{int(c.get('wave', 0)):02d}@{ts:5.1f}s | POWER {pid} P{c.get('path_id')}@{c.get('progress_pct')}% "
            f"-> {c.get('hp_removed', 0):.0f}hp/{c.get('kills', 0)}k",
        ))
    for lk in data.get("leaks") or []:
        ts = float(lk.get("tick_ts", 0.0))
        th = lk["threats"][0] if lk.get("threats") else {}
        sw = f" [from W{th['spawn_wave']}]" if th.get("spawn_wave") is not None else ""
        events.append((
            ts,
            f"W{int(lk.get('wave', 0)):02d}@{ts:5.1f}s | LEAK -{lk.get('lives_lost', 1)}hp "
            f"{th.get('type', '?')} P{th.get('path_id', '?')}@{th.get('progress_pct', '?')}%{sw} (gold={lk.get('gold', '?')}g)",
        ))
    events.sort(key=lambda x: x[0])
    print(f"### Action & Battle Timeline ({len(events)} events)")
    for _, line in events:
        print(f"  {line}")


def show_leak_forensics(data: dict[str, Any], limit: int | None = None) -> None:
    report = _build_report(data)
    print("\n".join(report._leak_forensics_markdown(limit=limit)))


def show_economy(data: dict[str, Any]) -> None:
    report = _build_report(data)
    print("\n".join(report._economy_ledger_markdown()))
    print()
    print("\n".join(report._power_telemetry_markdown(detailed=True)))


def show_combat(data: dict[str, Any]) -> None:
    report = _build_report(data)
    print("\n".join(report._combat_contributions_markdown()))


def show_single(data: dict[str, Any], wave_range: tuple[int, int] | None) -> None:
    report = _build_report(data)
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
                sw = f" spawned=W{th['spawn_wave']}" if th.get("spawn_wave") is not None else ""
                print(
                    f"      {th['type']} P{th['path_id']}@{th['progress_pct']}% "
                    f"hp={th['hp']} blk={th['blocked']} tags={th['tags']}{sw}"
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
    parser.add_argument("--brief", action="store_true", help="Print a concise 1-screen brief (towers, blind spots, enemies, leaks)")
    parser.add_argument("--timeline", action="store_true", help="Print chronological build/upgrade, power cast, and leak timeline")
    parser.add_argument("--leaks", action="store_true", help="Print the P1 Leak Forensics section from leak_forensics")
    parser.add_argument("--economy", action="store_true", help="Print Economy & Wave-Call Ledger plus Fire Rain / Reinforcement cast details")
    parser.add_argument("--combat", action="store_true", help="Print the P2 Combat Contributions table (per-slot damage / kills / blocking)")
    parser.add_argument("--waves", type=str, default=None, help="Filter detailed leaks by wave or range (e.g. 9-13)")
    parser.add_argument("--diff", nargs=2, metavar=("BASE", "CAND"), help="Compare two run directories/reports")
    args = parser.parse_args()

    if args.diff:
        show_diff(args.diff[0], args.diff[1])
        return 0
    if not args.run_path:
        parser.error("Provide a run directory/report.json or use --diff BASE CAND")
    data = _load_report(args.run_path)
    if args.brief or args.timeline or args.leaks or args.economy or args.combat:
        printed = False
        if args.brief:
            show_brief(data)
            printed = True
        if args.combat:
            if printed:
                print()
            show_combat(data)
            printed = True
        if args.timeline:
            if printed:
                print()
            show_timeline(data, _load_action_log(args.run_path))
            printed = True
        if args.leaks:
            if printed:
                print()
            show_leak_forensics(data)
            printed = True
        if args.economy:
            if printed:
                print()
            show_economy(data)
    else:
        show_single(data, _parse_wave_range(args.waves))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
