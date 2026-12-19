"""Version-agnostic High-Speed Strategy Runner & Post-Mortem Telemetry Recorder.

Runs Python Strategy scripts in real-time at high time scale (4x~8x, no pausing)
and outputs a structured RunReport suitable for LLM post-mortem refinement.
"""

from __future__ import annotations

import math
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .actions import ActionAPI
from .bridge import KRBridge
from .catalog.base import GameCatalog
from .observation import ObservationBuilder, StaticMapAnalyzer, level_mode_name
from .visualizer import render_battle_overlay_png, render_battle_reading_guide


class Strategy(Protocol):
    """Standard interface for both hand-written and LLM-generated rule scripts."""

    def on_start(self, static_map: dict[str, Any]) -> None: ...
    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None: ...


class BaseStrategy:
    """Optional convenience base class for Strategy implementations."""

    def get_loadout(self, meta_state: dict[str, Any]) -> dict[str, Any] | None:
        """Optional pre-level loadout request: {'hero': 'hero_gerald'|'none', 'upgrades': {...}}."""
        return None

    def on_start(self, static_map: dict[str, Any]) -> None:
        pass

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        raise NotImplementedError


def _victory_status(level_mode: int, stars: int, lives_left: int) -> str:
    """Mode-aware victory label used by RunReport.to_prompt_summary()."""
    if level_mode == 2:
        return f"HEROIC CLEARED ({lives_left} life left)"
    if level_mode == 3:
        return f"IRON CLEARED ({lives_left} life left)"
    return f"VICTORY ({stars} stars, {lives_left} lives left)"


def _within_range(
    px: float,
    py: float,
    cx: float,
    cy: float,
    radius: float,
    aspect: float,
) -> bool:
    """Same range ellipse as StaticMapAnalyzer.compute_coverage."""
    if radius <= 0:
        return False
    dx = (px - cx) / radius
    dy = (py - cy) / max(1e-6, radius * aspect)
    return (dx * dx + dy * dy) <= 1.0


def _pick_hp_sample_indices(points: list[dict[str, Any]], max_samples: int = 6) -> list[int]:
    """Choose 4-6 representative track indices, keeping blocked transitions."""
    n = len(points)
    if n <= max_samples:
        return list(range(n))
    must: set[int] = {0, n - 1}
    for i in range(1, n):
        if bool(points[i].get("blocked")) != bool(points[i - 1].get("blocked")):
            must.add(i)
    if len(must) >= max_samples:
        ordered = sorted(must)
        return sorted({ordered[int(round(k * (len(ordered) - 1) / (max_samples - 1)))] for k in range(max_samples)})
    chosen = set(must)
    # Fill remaining slots with evenly-spaced sample indices.
    for k in range(max_samples):
        if len(chosen) >= max_samples:
            break
        idx = int(round(k * (n - 1) / (max_samples - 1)))
        chosen.add(idx)
    return sorted(chosen)


@dataclass
class RunReport:
    level_idx: int
    level_mode: int
    level_difficulty: int
    victory: bool
    stars: int
    lives_left: int
    waves_reached: int
    wave_total: int
    duration_game_s: float
    duration_wall_s: float
    time_scale: int
    max_idle_gold: int
    avg_gold: float
    leaks: list[dict[str, Any]] = field(default_factory=list)
    leak_breakdown: dict[str, Any] = field(default_factory=dict)
    power_telemetry: dict[str, Any] = field(default_factory=dict)
    barrack_telemetry: dict[str, Any] = field(default_factory=dict)
    combat_stats: dict[str, Any] = field(default_factory=dict)
    gold_idle_streaks: list[dict[str, Any]] = field(default_factory=list)
    stall_events: list[dict[str, Any]] = field(default_factory=list)
    defense_coverage: dict[str, Any] = field(default_factory=dict)
    battle_map_path: str = ""
    final_towers: dict[str, dict[str, Any]] = field(default_factory=dict)
    upgrades: dict[str, int] = field(default_factory=dict)
    has_hero: bool = False
    hero_telemetry: dict[str, Any] = field(default_factory=dict)
    loadout_applied: dict[str, Any] | None = None
    fire_rain_casts: list[dict[str, Any]] = field(default_factory=list)
    reinforcement_casts: list[dict[str, Any]] = field(default_factory=list)
    leak_forensics: list[dict[str, Any]] = field(default_factory=list)
    economy_ledger: list[dict[str, Any]] = field(default_factory=list)
    wave_snapshots: list[dict[str, Any]] = field(default_factory=list)
    time_slice_snapshots: list[dict[str, Any]] = field(default_factory=list)
    locked_hero: bool = False
    max_upgrade_level: int = 5
    locked_towers: list[str] = field(default_factory=list)
    encountered_enemies: dict[str, dict[str, Any]] = field(default_factory=dict)
    build_timeline: list[dict[str, Any]] = field(default_factory=list)
    action_summary: dict[str, Any] = field(default_factory=dict)
    action_log: list[dict[str, Any]] = field(default_factory=list)
    runtime_errors: list[str] = field(default_factory=list)
    aborted_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "level_idx": self.level_idx,
            "level_mode": self.level_mode,
            "level_difficulty": self.level_difficulty,
            "victory": self.victory,
            "stars": self.stars,
            "lives_left": self.lives_left,
            "waves_reached": self.waves_reached,
            "wave_total": self.wave_total,
            "duration_game_s": round(self.duration_game_s, 1),
            "duration_wall_s": round(self.duration_wall_s, 2),
            "time_scale": self.time_scale,
            "max_idle_gold": self.max_idle_gold,
            "avg_gold": round(self.avg_gold, 1),
            "leaks": self.leaks,
            "leak_breakdown": self.leak_breakdown,
            "power_telemetry": self.power_telemetry,
            "barrack_telemetry": self.barrack_telemetry,
            "combat_stats": self.combat_stats,
            "gold_idle_streaks": self.gold_idle_streaks,
            "stall_events": self.stall_events,
            "defense_coverage": self.defense_coverage,
            "battle_map_path": self.battle_map_path,
            "final_towers": self.final_towers,
            "upgrades": self.upgrades,
            "has_hero": self.has_hero,
            "hero_telemetry": self.hero_telemetry,
            "loadout_applied": self.loadout_applied,
            "fire_rain_casts": self.fire_rain_casts,
            "reinforcement_casts": self.reinforcement_casts,
            "leak_forensics": self.leak_forensics,
            "economy_ledger": self.economy_ledger,
            "wave_snapshots": self.wave_snapshots,
            "time_slice_snapshots": self.time_slice_snapshots,
            "locked_hero": self.locked_hero,
            "max_upgrade_level": self.max_upgrade_level,
            "locked_towers": self.locked_towers,
            "encountered_enemies": self.encountered_enemies,
            "build_timeline": self.build_timeline,
            "action_summary": self.action_summary,
            "runtime_errors": self.runtime_errors,
            "aborted_reason": self.aborted_reason,
        }

    def _leak_forensics_markdown(self, limit: int | None = 5) -> list[str]:
        lines = ["## Leak Forensics"]
        records = self.leak_forensics or []
        if not records:
            lines.append("- (no leak forensic records)")
            return lines
        shown = records if limit is None else records[: max(0, int(limit))]
        for rec in shown:
            t_parts: list[str] = []
            for tower in rec.get("towers_traversed") or []:
                sid = tower.get("slot_id", "?")
                ttype = tower.get("tower_type", "?")
                lvl = tower.get("level", 1)
                if tower.get("duration_s") is not None:
                    detail = f"{float(tower.get('duration_s', 0.0) or 0.0):.1f}s"
                else:
                    detail = f"{int(tower.get('ticks_in_range', 0) or 0)}t"
                t_parts.append(f"s{sid}:{ttype} L{lvl}({detail})")
            towers_txt = ", ".join(t_parts) or "none"

            fr = rec.get("nearby_fire_rains") or []
            rnf = rec.get("nearby_reinforcements") or []

            def _min_dist(items: list[dict[str, Any]]) -> float | None:
                vals: list[float] = []
                for item in items:
                    try:
                        vals.append(float(item.get("min_distance_px")))
                    except (TypeError, ValueError):
                        pass
                return min(vals) if vals else None

            fr_min = _min_dist(fr)
            rnf_min = _min_dist(rnf)
            if fr_min is not None:
                fr_near = sum(1 for item in fr if item.get("within_85px"))
                fr_txt = f"{len(fr)} cast(s), min={fr_min:.0f}px, in85={fr_near}"
            else:
                fr_txt = f"{len(fr)} cast(s)"
            if rnf_min is not None:
                rnf_near = sum(1 for item in rnf if item.get("within_90px"))
                rnf_txt = f"{len(rnf)} cast(s), min={rnf_min:.0f}px, in90={rnf_near}"
            else:
                rnf_txt = f"{len(rnf)} cast(s)"

            hp_bits: list[str] = []
            for sample in (rec.get("hp_samples") or [])[:6]:
                try:
                    hp_bits.append(
                        f"{float(sample[0]):.0f}s/{float(sample[1]):.0f}%/{float(sample[2]):.0f}hp/"
                        f"{'B' if sample[3] else 'U'}"
                    )
                except (IndexError, TypeError, ValueError):
                    continue
            hp_txt = " ".join(hp_bits) or "n/a"

            try:
                leak_wave = int(rec.get("leak_wave", 0) or 0)
                leak_time = float(rec.get("leak_time", 0.0) or 0.0)
                progress = float(rec.get("progress", 0.0) or 0.0)
                hp_left = float(rec.get("hp_left", 0.0) or 0.0)
                hp_max = float(rec.get("hp_max", 0.0) or 0.0)
                unblocked = float(rec.get("unblocked_duration_s", 0.0) or 0.0)
                first_unblocked = float(rec.get("first_unblocked_t", 0.0) or 0.0)
            except (TypeError, ValueError):
                leak_wave, leak_time, progress = 0, 0.0, 0.0
                hp_left, hp_max, unblocked, first_unblocked = 0.0, 0.0, 0.0, 0.0
            lines.append(
                f"- W{leak_wave:02d}@{leak_time:.1f}s `{rec.get('name', '?')}` "
                f"id={rec.get('enemy_id', '?')} (spawn W{rec.get('spawn_wave', '?')}) "
                f"P{rec.get('path_idx', '?')}@{progress:.1f}% hp={hp_left:.0f}/{hp_max:.0f} | "
                f"unblocked={unblocked:.1f}s (since {first_unblocked:.1f}s) | "
                f"towers: {towers_txt} | FR: {fr_txt} | RNF: {rnf_txt} | hp: {hp_txt}"
            )
        if limit is not None and len(records) > max(0, int(limit)):
            lines.append(f"- (+{len(records) - int(limit)} more leak forensic record(s) in report.json)")
        return lines

    def _economy_ledger_markdown(self) -> list[str]:
        lines = ["## Economy & Wave-Call Ledger"]
        rows = self.economy_ledger or []
        if not rows:
            lines.append("- (no economy ledger)")
            return lines
        lines.append(
            "Call columns describe calling the NEXT wave during that row's wave "
            "(wave 0 = preparation phase)."
        )
        lines.append(
            "| Wave | start_gold | end_gold | spent_gold | earned_total | early_called | "
            "early_call_bonus_est | can_call_window_s | call_delay_s | rain_cd_saved_s |"
        )
        lines.append("| :-: | ---: | ---: | ---: | ---: | :-: | ---: | ---: | ---: | ---: |")
        for row in rows:
            delay = row.get("call_delay_s")
            delay_txt = "-" if delay is None else f"{float(delay):.1f}"
            try:
                wave = int(row.get("wave", 0) or 0)
            except (TypeError, ValueError):
                wave = 0
            lines.append(
                f"| W{wave:02d} | {int(row.get('start_gold', 0) or 0)} | "
                f"{int(row.get('end_gold', 0) or 0)} | {int(row.get('spent_gold', 0) or 0)} | "
                f"{int(row.get('earned_total', 0) or 0)} | "
                f"{'yes' if row.get('early_called') else '-'} | "
                f"{int(row.get('early_call_bonus_est', 0) or 0)} | "
                f"{float(row.get('can_call_window_s', 0.0) or 0.0):.1f} | {delay_txt} | "
                f"{float(row.get('rain_cd_saved_s', 0.0) or 0.0):.1f} |"
            )
        return lines

    def _power_telemetry_markdown(self, *, detailed: bool = False) -> list[str]:
        lines = ["## Power Telemetry"]
        fr = self.fire_rain_casts or []
        rnf = self.reinforcement_casts or []
        if not fr and not rnf and not self.power_telemetry:
            lines.append("- (no power telemetry)")
            return lines

        if fr:
            hp_total = sum(float(c.get("hp_removed", 0.0) or 0.0) for c in fr)
            kills_total = sum(int(c.get("kills", 0) or 0) for c in fr)
            hit_total = 0
            future_leak_casts = 0
            for cast in fr:
                hs = cast.get("hit_summary") or {}
                ids = cast.get("hit_enemy_ids") or []
                hit_total += int(hs.get("hit_count", len(ids)) or 0)
                if hs.get("contains_future_leak"):
                    future_leak_casts += 1
            lines.append(
                f"- fire_rain: casts={len(fr)}, hp_removed={hp_total:.0f}, kills={kills_total}, "
                f"hit_enemy_ids_total={hit_total}, casts_hitting_future_leak={future_leak_casts}"
            )
        elif "fire_rain" in self.power_telemetry:
            stats = self.power_telemetry["fire_rain"]
            parts = [f"casts={stats.get('casts', 0)}", f"idle_ready={stats.get('idle_ready_pct', 0.0)}%"]
            if "avg_hp_removed" in stats:
                parts.append(f"avg_dmg={stats['avg_hp_removed']:.0f}hp")
            if "avg_kills" in stats:
                parts.append(f"avg_kills={stats['avg_kills']:.1f}")
            lines.append("- fire_rain: " + ", ".join(parts) + " (legacy aggregate only)")

        if rnf:
            near_total = sum(int(c.get("nearby_enemies", 0) or 0) for c in rnf)
            with_enemies = sum(1 for c in rnf if int(c.get("nearby_enemies", 0) or 0) > 0)
            lines.append(
                f"- reinforcements: casts={len(rnf)}, "
                f"avg_nearby_enemies={near_total / len(rnf):.1f}, "
                f"casts_with_nearby_enemies={with_enemies}"
            )
        elif "reinforcements" in self.power_telemetry:
            stats = self.power_telemetry["reinforcements"]
            lines.append(
                f"- reinforcements: casts={stats.get('casts', 0)}, "
                f"idle_ready={stats.get('idle_ready_pct', 0.0)}% (legacy aggregate only)"
            )

        other_powers = [
            pid for pid in sorted(self.power_telemetry)
            if pid not in ("fire_rain", "reinforcements")
        ]
        if other_powers:
            bits = []
            for pid in other_powers:
                st = self.power_telemetry.get(pid) or {}
                bits.append(f"{pid}(casts={st.get('casts', 0)}, idle_ready={st.get('idle_ready_pct', 0)}%)")
            lines.append("- other_powers: " + ", ".join(bits))

        if fr:
            shown_fr = fr if detailed else fr[:10]
            lines.append("- Fire Rain casts:")
            for cast in shown_fr:
                hs = cast.get("hit_summary") or {}
                ids = cast.get("hit_enemy_ids") or []
                try:
                    hit_txt = ",".join(str(int(x)) for x in ids[:10])
                except (TypeError, ValueError):
                    hit_txt = ",".join(str(x) for x in ids[:10])
                if len(ids) > 10:
                    hit_txt += f",+{len(ids) - 10}"
                try:
                    cast_line_t = float(cast.get("tick_ts", 0.0) or 0.0)
                    hp_removed = float(cast.get("hp_removed", 0.0) or 0.0)
                    kill_n = int(cast.get("kills", 0) or 0)
                    path_id = cast.get("path_id", "?")
                    pct = float(cast.get("progress_pct", 0.0) or 0.0)
                    wave_n = int(cast.get("wave", 0) or 0)
                except (TypeError, ValueError):
                    cast_line_t, hp_removed, kill_n, path_id, pct, wave_n = 0.0, 0.0, 0, "?", 0.0, 0
                leak_flag = " leak_hit=yes" if hs.get("contains_future_leak") else ""
                lines.append(
                    f"  - W{wave_n:02d}@{cast_line_t:.1f}s P{path_id}@{pct:.1f}%: "
                    f"{hp_removed:.0f}hp/{kill_n}k hits={hs.get('hit_count', len(ids))} "
                    f"ids=[{hit_txt or '-'}]{leak_flag}"
                )
            if len(fr) > len(shown_fr):
                lines.append(f"  - (+{len(fr) - len(shown_fr)} more Fire Rain casts in report.json)")

        if rnf:
            shown_rnf = rnf if detailed else rnf[:10]
            lines.append("- Reinforcement casts:")
            for cast in shown_rnf:
                try:
                    cast_t = float(cast.get("t", 0.0) or 0.0)
                    wave_n = int(cast.get("wave", 0) or 0)
                    path_id = cast.get("path_idx", "?")
                    pct = float(cast.get("progress", 0.0) or 0.0)
                    x = float(cast.get("x", 0.0) or 0.0)
                    y = float(cast.get("y", 0.0) or 0.0)
                    near = int(cast.get("nearby_enemies", 0) or 0)
                except (TypeError, ValueError):
                    cast_t, wave_n, path_id, pct, x, y, near = 0.0, 0, "?", 0.0, 0.0, 0.0, 0
                lines.append(
                    f"  - W{wave_n:02d}@{cast_t:.1f}s P{path_id}@{pct:.1f}% "
                    f"({x:.0f},{y:.0f}) nearby_90px={near}"
                )
            if len(rnf) > len(shown_rnf):
                lines.append(f"  - (+{len(rnf) - len(shown_rnf)} more Reinforcement casts in report.json)")
        return lines

    def _combat_contributions_markdown(self) -> list[str]:
        """Render the compact P2 per-slot contribution table and bucket summary."""
        lines = ["## Combat Contributions"]
        stats = self.combat_stats if isinstance(self.combat_stats, dict) else {}
        if not stats:
            lines.append("- (no combat stats recorded)")
            return lines

        by_slot = stats.get("by_slot")
        if not isinstance(by_slot, dict):
            by_slot = {}
        buckets = stats.get("buckets")
        if not isinstance(buckets, dict):
            buckets = {}
        totals = stats.get("totals")
        if not isinstance(totals, dict):
            totals = {}

        def _num(value: Any) -> float:
            try:
                return float(value or 0.0)
            except (TypeError, ValueError):
                return 0.0

        def _int(value: Any) -> int:
            try:
                return int(round(float(value or 0.0)))
            except (TypeError, ValueError):
                return 0

        def _dmg(value: float) -> str:
            return f"{value:.0f}" if abs(value - round(value)) < 1e-6 else f"{value:.1f}"

        def _slot_key(slot_id: str) -> tuple[int, int, str]:
            text = str(slot_id)
            if text.isdigit():
                return (0, int(text), "")
            return (1, 0, text)

        rows: list[tuple[float, str, dict[str, Any]]] = []
        for sid, rec in by_slot.items():
            if not isinstance(rec, dict):
                rec = {}
            rows.append((_num(rec.get("damage")), str(rec.get("slot_id", sid)), rec))
        rows.sort(key=lambda item: (-item[0], _slot_key(item[1])))

        total_damage = _num(totals.get("total_damage"))
        if total_damage <= 0:
            total_damage = sum(row[0] for row in rows) + sum(
                _num(rec.get("damage")) for rec in buckets.values() if isinstance(rec, dict)
            )

        if stats.get("hook_active") is False:
            lines.append("- hook_active=false (combat hook was not active for this run)")
        lines.append("| slot | tower | damage | share% | kills | hits | block_s | sol_deaths |")
        lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
        if rows:
            for damage, slot_id, rec in rows:
                tower_type = str(rec.get("tower_type") or rec.get("tower") or "?")
                tower_label = f"{tower_type} L{_int(rec.get('level'))}"
                share = (100.0 * damage / total_damage) if total_damage > 0 else 0.0
                lines.append(
                    f"| {slot_id} | {tower_label} | {_dmg(damage)} | {share:.1f}% | "
                    f"{_int(rec.get('kills'))} | {_int(rec.get('hits'))} | "
                    f"{_num(rec.get('block_seconds')):.1f} | {_int(rec.get('soldier_deaths'))} |"
                )
        else:
            lines.append("| - | - | 0 | 0.0% | 0 | 0 | 0.0 | 0 |")

        bucket_names = ["hero", "offensive_power", "reinforcements", "unattributed"]
        extra_names = sorted(
            name for name in buckets if name not in bucket_names and isinstance(buckets.get(name), dict)
        )
        bucket_parts: list[str] = []
        for name in bucket_names + extra_names:
            rec = buckets.get(name)
            if not isinstance(rec, dict):
                rec = {}
            bd = _num(rec.get("damage"))
            bshare = (100.0 * bd / total_damage) if total_damage > 0 else 0.0
            bucket_parts.append(
                f"{name}={_dmg(bd)}dmg({bshare:.1f}%,{_int(rec.get('kills'))}k,{_int(rec.get('hits'))}h)"
            )
        lines.append("- Non-tower buckets: " + "; ".join(bucket_parts))
        unattributed_damage = _num(totals.get("unattributed_damage"))
        if "unattributed_damage" not in totals:
            unattr_rec = buckets.get("unattributed")
            unattributed_damage = _num(unattr_rec.get("damage")) if isinstance(unattr_rec, dict) else 0.0
        attributed_damage = totals.get("attributed_damage")
        attributed_value = _num(attributed_damage) if attributed_damage is not None else total_damage - unattributed_damage
        total_kills = totals.get("total_kills")
        if total_kills is None:
            total_kills = sum(_int(rec.get("kills")) for _d, _sid, rec in rows) + sum(
                _int(rec.get("kills")) for rec in buckets.values() if isinstance(rec, dict)
            )
        lines.append(
            f"- Totals: total_damage={_dmg(total_damage)}, "
            f"attributed_damage={_dmg(attributed_value)}, "
            f"unattributed_damage={_dmg(unattributed_damage)}, "
            f"total_kills={_int(total_kills)}"
        )
        return lines

    def to_markdown(self) -> str:
        """Return the complete Markdown post-mortem (alias of prompt summary)."""
        return self.to_prompt_summary()

    def to_prompt_summary(self) -> str:
        """Render a thorough, concise post-mortem report for LLM strategy refinement."""
        if self.aborted_reason:
            status = f"ABORTED ({self.aborted_reason}) on Wave {self.waves_reached}/{self.wave_total}"
        elif self.victory:
            status = _victory_status(self.level_mode, self.stars, self.lives_left)
        else:
            status = f"DEFEAT on Wave {self.waves_reached}/{self.wave_total}"
        mode_name = level_mode_name(self.level_mode)
        up_total = sum(int(v) for v in self.upgrades.values()) if self.upgrades else 0
        up_str = (
            f"upgrades={self.upgrades} (total_lv={up_total})"
            if self.upgrades
            else "upgrades=N/A"
        )
        hero_attempted = False
        if self.locked_hero:
            applied_hero = str((self.loadout_applied or {}).get("hero") or "").strip().lower()
            if applied_hero not in ("", "none", "null"):
                hero_attempted = True
            if self.has_hero or self.hero_telemetry:
                hero_attempted = True
            if not hero_attempted and any(
                "hero" in str(a.get("action", "")).lower() for a in self.action_log
            ):
                hero_attempted = True
        hero_label = (
            "LOCKED(mode)"
            if self.locked_hero and hero_attempted
            else (
                self.hero_telemetry.get("template", "True")
                if self.has_hero and self.hero_telemetry
                else str(self.has_hero)
            )
        )
        override_tag = ""
        if self.loadout_applied:
            bmode = self.loadout_applied.get("budget_mode")
            if self.loadout_applied.get("sandbox"):
                mode_tag = "sandbox"
            elif bmode == "stage_budget":
                avail = self.loadout_applied.get("available_stars", "?")
                mode_tag = f"stage_budget(L{self.level_idx},{avail}*)"
            else:
                mode_tag = "compliant"
            override_tag = f" [loadout={mode_tag}]"
        profile_parts = [
            up_str,
            f"max_up_lv={self.max_upgrade_level}",
            f"hero={hero_label}{override_tag}",
        ]
        if self.locked_hero:
            profile_parts.append("locked_hero=True")
        if self.locked_towers:
            profile_parts.append(f"locked_towers={self.locked_towers}")
        lines = [
            f"### Run Result: {status}",
            f"- Level {self.level_idx} ({mode_name}/mode={self.level_mode}, diff={self.level_difficulty}) | "
            f"Game time: {self.duration_game_s:.1f}s (wall {self.duration_wall_s:.1f}s @ {self.time_scale}x)",
            f"- Save Profile: {' | '.join(profile_parts)}",
            f"- Economy: max_idle_gold={self.max_idle_gold}g, avg_gold={self.avg_gold:.0f}g",
            f"- Actions: total={self.action_summary.get('total', 0)}, "
            f"ok={self.action_summary.get('ok', 0)}, "
            f"by_action={self.action_summary.get('by_action', {})}, "
            f"failed_by_code={self.action_summary.get('failed_by_code', {})}",
        ]
        failed_details = self.action_summary.get("failed_details", [])
        if failed_details:
            lines.append("- **Failed Actions (first 8)**:")
            for fd in failed_details[:8]:
                lines.append(
                    f"  - Wave {fd.get('wave', '?')} @ {fd.get('tick_ts', '?')}s: "
                    f"{fd['action']}({fd.get('args', {})}) -> {fd['code']}: {fd.get('msg', '')}"
                )
        if self.power_telemetry:
            p_parts = []
            for pid, stats in self.power_telemetry.items():
                extra = ""
                if "avg_hp_removed" in stats:
                    extra = f", avg_dmg={stats['avg_hp_removed']:.0f}hp, avg_kills={stats['avg_kills']:.1f}"
                p_parts.append(
                    f"{pid}(casts={stats['casts']}, idle_ready={stats['idle_ready_pct']}%{extra})"
                )
            lines.append(f"- Powers: {', '.join(p_parts)}")
        if self.fire_rain_casts:
            only_fire = all(
                str(c.get("power_id", "fire_rain")) == "fire_rain" for c in self.fire_rain_casts
            )
            label = "Fire Rain Log" if only_fire else "Power Cast Log"
            fr_brief = []
            for c in self.fire_rain_casts:
                pid_c = str(c.get("power_id", "fire_rain"))
                tag = "" if pid_c == "fire_rain" else f"{pid_c}:"
                fr_brief.append(
                    f"W{c['wave']:02d}@{c['tick_ts']:.0f}s({tag}P{c['path_id']}@{c['progress_pct']:.0f}%"
                    f"->{c['hp_removed']:.0f}hp/{c['kills']}k)"
                )
            lines.append(f"- {label}: {', '.join(fr_brief)}")
        if self.barrack_telemetry:
            b_parts = [
                f"s{sid}(alive={st['avg_alive_pct']}%, wiped={st['wiped_out_pct']}%)"
                for sid, st in sorted(self.barrack_telemetry.items())
            ]
            lines.append(f"- Barracks: {', '.join(b_parts)}")
        if self.hero_telemetry:
            ht = self.hero_telemetry
            lines.append(
                f"- Hero: {ht.get('template', '?')} "
                f"(role={ht.get('role', '?')}, end_lv={ht.get('end_level', 1)}, "
                f"deaths={ht.get('deaths', 0)}, dead={ht.get('dead_pct', 0.0)}%, "
                f"combat={ht.get('combat_pct', 0.0)}%, idle={ht.get('idle_pct', 0.0)}%)"
            )
        if self.gold_idle_streaks:
            s_parts = []
            for st in self.gold_idle_streaks[:5]:
                sav = f", saving_for={st['saving_for']}" if st.get("saving_for") else ""
                s_parts.append(
                    f"W{st['start_wave']}-W{st['end_wave']}({st['duration_s']:.0f}s, peak={st['peak_gold']}g{sav})"
                )
            lines.append(f"- **Gold Idle Streaks (>=120g for >=20s)**: {', '.join(s_parts)}")
        if self.defense_coverage:
            blinds = self.defense_coverage.get("blind_spots", {})
            fixable = self.defense_coverage.get("fixable_blind_spots")
            unbuildable = self.defense_coverage.get("unbuildable_blind_spots")
            cov_parts = [
                f"P{pid}:{buckets}" for pid, buckets in sorted(self.defense_coverage.get("buckets_10pct", {}).items())
            ]
            blind_note = ""
            if fixable is not None:
                if fixable:
                    blind_note += f" | FIXABLE_BLIND_SPOTS={fixable}"
                if unbuildable:
                    blind_note += f" | unbuildable_no_slot={unbuildable}"
            elif blinds:
                blind_note = f" | BLIND_SPOTS={blinds}"
            lines.append(f"- Final Coverage (10% buckets): {' | '.join(cov_parts)}{blind_note}")
        if self.encountered_enemies:
            e_parts = []
            for ename, info in sorted(
                self.encountered_enemies.items(),
                key=lambda kv: (int(kv[1].get("first_wave", 99)), -int(kv[1].get("hp_max", 0))),
            ):
                traits: list[str] = [f"{int(info.get('hp_max', 0))}hp"]
                arm = int(round(float(info.get("armor", 0.0)) * 100))
                mres = int(round(float(info.get("magic_armor", 0.0)) * 100))
                if arm > 0:
                    traits.append(f"arm={arm}%")
                if mres > 0:
                    traits.append(f"mres={mres}%")
                if info.get("flying"):
                    traits.append("FLY")
                if info.get("boss"):
                    traits.append("BOSS")
                e_parts.append(f"{ename}(W{info.get('first_wave', '?')}+,x{info.get('count', 1)},{','.join(traits)})")
            lines.append(f"- Encountered Enemies (this run): {'; '.join(e_parts)}")
        if self.build_timeline:
            bt_parts = [
                f"W{b['wave']}@{b['tick_ts']:.0f}s:s{b['slot_id']}->{b['target']}"
                for b in self.build_timeline[:24]
            ]
            more = f" (+{len(self.build_timeline) - 24} more)" if len(self.build_timeline) > 24 else ""
            lines.append(f"- Build/Upgrade Timeline ({len(self.build_timeline)}): {', '.join(bt_parts)}{more}")
        if self.stall_events:
            lines.append(f"- **Stall Events ({len(self.stall_events)})**:")
            for se in self.stall_events[:5]:
                stuck_brief = [
                    f"{e['type']}(P{e['path_id']}@{e['progress_pct']}%,hp={e['hp']},blk={e['blocked']},tags={e['tags']})"
                    for e in se.get("stuck_enemies", [])[:3]
                ]
                lines.append(
                    f"  - Wave {se['wave']} @ {se['tick_ts']}s (stalled {se['stalled_s']}s, ready={se['powers_ready']}): "
                    + ", ".join(stuck_brief)
                )
        if self.runtime_errors:
            lines.append("- **Runtime Errors in Strategy Script**:")
            for err in self.runtime_errors[:3]:
                lines.append(f"  ```\n  {err.strip()}\n  ```")
        if self.leaks:
            lb = self.leak_breakdown
            lines.append(
                f"- **Life Leaks ({len(self.leaks)} events, total_lost={lb.get('total_lives_lost', 0)})**: "
                f"by_path={lb.get('by_path', {})}, by_enemy={lb.get('by_enemy', {})}, "
                f"avg_gold_on_leak={lb.get('avg_gold_on_leak', 0)}g, "
                f"powers_ready_unused={lb.get('powers_ready_unused', {})}"
            )
            for lk in self.leaks[:5]:
                top_t = lk["threats"][0] if lk["threats"] else None
                sw_tag = ""
                if top_t and top_t.get("spawn_wave") is not None and int(top_t["spawn_wave"]) != int(lk["wave"]):
                    sw_tag = f" [spawned W{top_t['spawn_wave']}]"
                lines.append(
                    f"  - Wave {lk['wave']} @ {lk['tick_ts']}s: lost {lk['lives_lost']} life "
                    f"(left={lk['lives_after']}, gold={lk['gold']}g, ready={lk.get('powers_ready', [])}, "
                    f"barracks={lk.get('barracks', {})}) | top_threat={top_t}{sw_tag}"
                )
        if self.wave_total == 1 and self.time_slice_snapshots:
            lines.append("- **Time-Slice Battle Matrix (30s buckets for single-wave mode)**:")
            for ts in self.time_slice_snapshots:
                start_s = float(ts.get("start_s", 0.0))
                end_s = float(ts.get("end_s", 0.0))
                acts_ts = ts.get("build_upgrade_actions") or []
                act_ts_str = f" | built/up={acts_ts}" if acts_ts else ""
                enemies_ts = ts.get("enemies_seen") or {}
                enemy_ts_str = f" | enemies={enemies_ts}" if enemies_ts else ""
                leaks_ts = ts.get("leaks_summary") or {}
                leak_ts_str = f" | LEAK:{leaks_ts}" if leaks_ts else ""
                lost_ts = int(ts.get("lives_lost", 0) or 0)
                lost_ts_str = f" | lives_lost={lost_ts}" if lost_ts else ""
                lines.append(
                    f"  - {start_s:.0f}-{end_s:.0f}s (end_gold={ts.get('end_gold', 0)}g, "
                    f"end_lives={ts.get('end_lives', '?')}){act_ts_str}{enemy_ts_str}{leak_ts_str}{lost_ts_str}"
                )
        elif self.wave_snapshots:
            lines.append("- **Wave-by-Wave Battle Matrix (no truncation)**:")
            for ws in self.wave_snapshots:
                dur = ws.get("duration_s")
                dur_str = f"{dur:.0f}s" if dur is not None else "?"
                leaks_w = ws.get("leaks_summary")
                leak_str = f" | LEAK:{leaks_w}" if leaks_w else ""
                spawns_w = ws.get("enemies_seen")
                spawn_str = f" | enemies={spawns_w}" if spawns_w else ""
                acts_w = ws.get("build_upgrade_actions")
                act_str = f" | built/up={acts_w}" if acts_w else ""
                fr_w = ws.get("fire_rain_casts", 0)
                fr_str = f" | FR={fr_w}" if fr_w else ""
                pwr_w = ws.get("power_casts")
                pwr_str = (
                    " | PWR=" + ",".join(f"{k}:{v}" for k, v in sorted(pwr_w.items()))
                    if pwr_w
                    else ""
                )
                lines.append(
                    f"  - W{ws['wave']:02d} (dur={dur_str}, lives={ws['lives']}, gold={ws['gold']}g, "
                    f"empty={ws.get('empty_slots', '?')}){leak_str}{spawn_str}{act_str}{fr_str}{pwr_str}"
                )
        lines.append("")
        lines.extend(self._leak_forensics_markdown())
        lines.append("")
        lines.extend(self._economy_ledger_markdown())
        lines.append("")
        lines.extend(self._power_telemetry_markdown())
        lines.append("")
        lines.extend(self._combat_contributions_markdown())
        if self.battle_map_path:
            lines.append(
                render_battle_reading_guide(
                    self.battle_map_path,
                    defense_coverage=self.defense_coverage,
                    leak_breakdown=self.leak_breakdown,
                )
            )
        return "\n".join(lines)


class StrategyRunner:
    """Executes a Strategy end-to-end on a live Kingdom Rush instance at high speed."""

    def __init__(
        self,
        bridge: KRBridge,
        catalog: GameCatalog | None = None,
        *,
        time_scale: int = 4,
        poll_interval_s: float = 0.08,
        max_wall_seconds: float = 240.0,
        max_runtime_errors: int = 5,
    ) -> None:
        self.bridge = bridge
        self.catalog = catalog
        self.time_scale = time_scale
        self.poll_interval_s = poll_interval_s
        self.max_wall_seconds = max_wall_seconds
        self.max_runtime_errors = max_runtime_errors

    def run_level(
        self,
        strategy: Strategy,
        *,
        level_idx: int = 1,
        level_mode: int = 1,
        level_difficulty: int = 2,
        slot_idx: int = 1,
        restart_if_same_level: bool = False,
        battle_map_path: str | Path | None = None,
        loadout: dict[str, Any] | None = None,
        sandbox_loadout: bool = False,
        stage_budget: bool = False,
        stars_per_level: int = 3,
    ) -> RunReport:
        # Resolve optional pre-level loadout (CLI override > strategy.get_loadout > saved slot)
        loadout_applied: dict[str, Any] | None = None
        effective_loadout: dict[str, Any] | None = None
        stage_lvl_arg = level_idx if stage_budget else None
        try:
            meta_state = self.bridge.get_meta_state(
                slot_idx=slot_idx,
                stage_level=stage_lvl_arg,
                stars_per_level=stars_per_level,
                level_mode=level_mode,
            )
        except Exception:
            meta_state = {}
        strat_loadout = None
        if hasattr(strategy, "get_loadout"):
            try:
                strat_loadout = strategy.get_loadout(meta_state)
            except Exception:
                strat_loadout = None
        if strat_loadout or loadout:
            effective_loadout = {}
            if isinstance(strat_loadout, dict):
                effective_loadout.update(strat_loadout)
            if isinstance(loadout, dict):
                effective_loadout.update({k: v for k, v in loadout.items() if v is not None})
        if effective_loadout:
            # Never allow strategy code to self-enable sandbox mode; only explicit CLI/caller sandbox_loadout is trusted.
            requested_hero = effective_loadout.get("hero")
            hero_requested = requested_hero not in (None, "", "none", "null")
            res = self.bridge.set_loadout(
                upgrades=effective_loadout.get("upgrades"),
                hero=requested_hero,
                sandbox=bool(sandbox_loadout),
                slot_idx=slot_idx,
                stage_level=stage_lvl_arg,
                stars_per_level=stars_per_level,
                level_mode=level_mode,
            )
            hero_locked_attempt = False
            if not res.get("ok") and hero_requested and level_mode in (2, 3):
                # Heroic / Iron may lock the hero slot (KR1: locked_hero=True). A
                # strategy asking for a hero must not crash the run in those modes:
                # retry without the hero override, keep the rest of the loadout,
                # and let the report label it hero=LOCKED(mode).
                fallback_res = self.bridge.set_loadout(
                    upgrades=effective_loadout.get("upgrades"),
                    hero=None,
                    sandbox=bool(sandbox_loadout),
                    slot_idx=slot_idx,
                    stage_level=stage_lvl_arg,
                    stars_per_level=stars_per_level,
                    level_mode=level_mode,
                )
                if fallback_res.get("ok"):
                    res = fallback_res
                    hero_locked_attempt = True
                else:
                    raise ValueError(
                        f"set_loadout failed [{res.get('code', 'ERROR')}]: {res.get('message', '')} "
                        f"(hero fallback also failed: {fallback_res.get('code', 'ERROR')} "
                        f"{fallback_res.get('message', '')})"
                    )
            if not res.get("ok"):
                raise ValueError(
                    f"set_loadout failed [{res.get('code', 'ERROR')}]: {res.get('message', '')}"
                )
            loadout_applied = {
                "upgrades": res.get("upgrades"),
                "hero": requested_hero if hero_locked_attempt else res.get("hero"),
                "hero_locked_attempt": hero_locked_attempt,
                "sandbox": bool(res.get("sandbox", False)),
                "budget_mode": res.get("budget_mode", "slot"),
                "stars_cost": res.get("stars_cost"),
                "available_stars": res.get("available_stars"),
                "unlocked_level": res.get("unlocked_level"),
                "level_mode": res.get("level_mode", level_mode),
            }
            # Changing loadout requires a fresh start_level so sys.level:init re-patches templates
            restart_if_same_level = False
        else:
            try:
                self.bridge.set_loadout(
                    clear=True,
                    slot_idx=slot_idx,
                    stage_level=stage_lvl_arg,
                    stars_per_level=stars_per_level,
                    level_mode=level_mode,
                )
            except Exception:
                pass

        scene = self.bridge.get_scene_state()
        if (
            restart_if_same_level
            and scene.get("scene") in ("in_game", "victory", "defeat")
            and scene.get("level_idx") == level_idx
            and scene.get("level_mode") == level_mode
            and scene.get("level_difficulty") == level_difficulty
        ):
            self.bridge.restart_level()
        else:
            self.bridge.start_level(
                level_idx=level_idx,
                level_mode=level_mode,
                level_difficulty=level_difficulty,
                slot_idx=slot_idx,
            )

        self.bridge.wait_for_scene("in_game", timeout=25.0)
        self.bridge.resume()
        self.bridge.set_time_scale(self.time_scale)

        raw_map = self.bridge.get_raw_static_map()
        analyzer = StaticMapAnalyzer(raw_map)
        static_summary = analyzer.build_summary()
        obs_builder = ObservationBuilder(analyzer, self.catalog)
        api = ActionAPI(self.bridge, analyzer)

        runtime_errors: list[str] = []
        try:
            if hasattr(strategy, "on_start"):
                strategy.on_start(static_summary)
        except Exception:
            runtime_errors.append(traceback.format_exc())

        wall_start = time.monotonic()
        wave0_last_progress_wall = wall_start
        wave0_last_sig: tuple[int, int, int] | None = None
        leaks: list[dict[str, Any]] = []
        wave_snapshots: list[dict[str, Any]] = []
        last_lives: int | None = None
        last_wave: int = -1
        last_high_threats: list[dict[str, Any]] = []
        last_powers_ready: list[str] = []
        last_barracks: dict[str, str] = {}
        gold_samples: list[int] = []
        max_idle_gold = 0

        # Power telemetry (while enemies are active on field)
        power_ready_samples: dict[str, int] = {}
        power_seen_ids: set[str] = set()
        power_active_samples = 0

        # Barrack survival telemetry: sid -> [alive_sum, max_sum, wiped_cnt, samples]
        barrack_stats: dict[str, list[int]] = {}

        # Per-wave enemy spawns (unique enemy IDs), leaks, build/upgrade actions, fire rains
        seen_enemy_ids: set[int] = set()
        wave_enemies: dict[int, dict[str, int]] = {}
        wave_leaks: dict[int, dict[str, int]] = {}
        wave_actions: dict[int, list[str]] = {}
        wave_fr_casts: dict[int, int] = {}
        wave_power_casts: dict[int, dict[str, int]] = {}

        # 30s time-slice telemetry for single-wave modes (Iron etc.)
        slice_buckets: dict[int, dict[str, Any]] = {}
        time_slice_snapshots: list[dict[str, Any]] = []
        slice_seconds = 30.0

        def _slice_bucket(ts: float) -> dict[str, Any]:
            idx = max(0, int(float(ts) // slice_seconds))
            bucket = slice_buckets.get(idx)
            if bucket is None:
                bucket = {
                    "start_s": idx * slice_seconds,
                    "end_s": (idx + 1) * slice_seconds,
                    "end_gold": None,
                    "end_lives": None,
                    "build_upgrade_actions": [],
                    "enemies_seen": {},
                    "leaks_summary": {},
                    "lives_lost": 0,
                }
                slice_buckets[idx] = bucket
            return bucket

        # Gold idle streak detection (>=120g for >=20s without build/upgrade)
        gold_idle_streaks: list[dict[str, Any]] = []
        idle_streak: dict[str, Any] | None = None
        enemy_spawn_wave: dict[int, int] = {}
        encountered_enemies: dict[str, dict[str, Any]] = {}
        build_timeline: list[dict[str, Any]] = []

        # Stall detection (active_enemies unchanged for >=25s)
        stall_events: list[dict[str, Any]] = []
        stall_recorded_waves: set[int] = set()
        last_enemy_cnt = -1
        last_enemy_change_ts = 0.0

        # Fire rain effectiveness tracking: pending evaluations 3.5s after cast
        pending_fr: list[dict[str, Any]] = []
        cast_results: dict[str, list[tuple[float, int]]] = {}  # power_id -> [(hp_removed, kills)]
        fire_rain_casts: list[dict[str, Any]] = []
        offensive_casts_live: list[dict[str, Any]] = []
        reinforcement_casts: list[dict[str, Any]] = []
        has_hero = False

        # P1 Leak Forensics: ~25s per-enemy world-space trajectory window.
        # Each point: t, wave, path_idx, progress, x, y, hp, hp_max, blocked,
        # covering_towers (slot ids whose live range ellipse contains the enemy).
        enemy_tracks: dict[int, list[dict[str, Any]]] = {}
        enemy_meta: dict[int, dict[str, Any]] = {}
        prev_raw_enemy_map: dict[int, dict[str, Any]] = {}
        tower_seen_state: dict[str, dict[str, Any]] = {}
        leak_forensics: list[dict[str, Any]] = []
        leaked_enemy_ids: set[int] = set()

        # P1 Economy / early-call ledger (one row per observed wave).
        economy_by_wave: dict[int, dict[str, Any]] = {}
        econ_internal: dict[int, dict[str, Any]] = {}
        econ_prev_gold: int | None = None
        econ_prev_tick: float | None = None
        econ_prev_wave: int | None = None
        econ_prev_can_call = False
        pending_call_evals: list[dict[str, Any]] = []

        # Hero telemetry
        hero_template = ""
        hero_role = ""
        hero_end_level = 1
        hero_deaths = 0
        hero_prev_dead = False
        hero_active_samples = 0
        hero_dead_samples = 0
        hero_combat_samples = 0
        hero_final_pos: dict[str, Any] | None = None

        final_outcome: dict[str, Any] | None = None
        final_macro: dict[str, Any] = {}
        final_towers: dict[str, dict[str, Any]] = {}
        aborted_reason: str | None = None

        def _flush_idle_streak(end_wave: int, end_ts: float, resolved_by: str | None = None) -> None:
            nonlocal idle_streak
            if idle_streak is not None:
                dur = end_ts - float(idle_streak["start_ts"])
                if dur >= 20.0:
                    idle_streak["end_wave"] = end_wave
                    idle_streak["end_ts"] = round(end_ts, 1)
                    idle_streak["duration_s"] = round(dur, 1)
                    if resolved_by:
                        idle_streak["saving_for"] = resolved_by
                    gold_idle_streaks.append(idle_streak)
                idle_streak = None

        def _ensure_ledger(w_idx: int, start_gold: int) -> dict[str, Any]:
            row_l = economy_by_wave.get(w_idx)
            if row_l is None:
                row_l = {
                    "wave": int(w_idx),
                    "start_gold": int(start_gold),
                    "end_gold": int(start_gold),
                    "spent_gold": 0,
                    "earned_total": 0,
                    "early_called": False,
                    "early_call_bonus_est": 0,
                    "can_call_window_s": 0.0,
                    "call_delay_s": None,
                    "rain_cd_saved_s": 0.0,
                }
                economy_by_wave[w_idx] = row_l
                econ_internal[w_idx] = {"first_can_call_t": None}
            return row_l

        def _build_leak_forensic(
            eid: int, leak_time: float, leak_wave: int, raw_info: dict[str, Any]
        ) -> dict[str, Any]:
            track = list(enemy_tracks.get(eid) or [])
            window = [
                p for p in track
                if leak_time - 20.0 <= float(p["t"]) <= leak_time
            ]
            pts = window if window else track[-1:]
            last = pts[-1] if pts else {}
            meta = enemy_meta.get(eid) or {}
            raw_tmpl = str(
                meta.get("template_name")
                or raw_info.get("template_name")
                or "unknown"
            )
            short_name = str(meta.get("name") or raw_tmpl.replace("enemy_", ""))
            path_idx = int(last.get("path_idx", raw_info.get("path_id", 1)) or 1)
            if last:
                progress = float(last.get("progress", 0.0) or 0.0)
                hp_left = float(last.get("hp", 0.0) or 0.0)
                hp_max = float(last.get("hp_max", 0.0) or 0.0)
            else:
                progress = analyzer.node_to_progress(path_idx, int(raw_info.get("node_idx", 1) or 1))
                hp_left = float(raw_info.get("hp", 0.0) or 0.0)
                hp_max = float(raw_info.get("hp_max", hp_left) or hp_left)

            # Last time the enemy transitioned from blocked -> unblocked. If it
            # was never blocked inside the forensic window, use window entry.
            if pts:
                if not any(bool(p.get("blocked")) for p in pts):
                    first_unblocked_t = float(pts[0]["t"])
                else:
                    last_blocked_i = max(
                        i for i, p in enumerate(pts) if bool(p.get("blocked"))
                    )
                    after_pts = [p for p in pts[last_blocked_i + 1:] if not bool(p.get("blocked"))]
                    first_unblocked_t = float(after_pts[0]["t"]) if after_pts else float(leak_time)
                unblocked_duration_s = max(0.0, float(leak_time) - first_unblocked_t)
            else:
                first_unblocked_t = float(leak_time)
                unblocked_duration_s = 0.0

            hp_samples = []
            for idx in _pick_hp_sample_indices(pts):
                p = pts[idx]
                hp_samples.append([
                    round(float(p["t"]), 1),
                    round(float(p["progress"]), 1),
                    round(float(p["hp"]), 1),
                    bool(p.get("blocked")),
                ])

            tower_acc: dict[str, dict[str, Any]] = {}
            for p in pts:
                for raw_sid in p.get("covering_towers") or []:
                    sid_t = str(raw_sid)
                    acc = tower_acc.get(sid_t)
                    if acc is None:
                        info_t = tower_seen_state.get(sid_t) or {}
                        acc = {
                            "slot_id": sid_t,
                            "tower_type": str(info_t.get("tower_type") or "unknown"),
                            "level": int(info_t.get("level", 1) or 1),
                            "ticks_in_range": 0,
                            "_first_t": float(p["t"]),
                            "_last_t": float(p["t"]),
                        }
                        tower_acc[sid_t] = acc
                    acc["ticks_in_range"] = int(acc["ticks_in_range"]) + 1
                    acc["_last_t"] = max(float(acc["_last_t"]), float(p["t"]))
            towers_traversed: list[dict[str, Any]] = []
            for sid_t, acc in sorted(
                tower_acc.items(),
                key=lambda kv: (
                    float(kv[1]["_first_t"]),
                    (0, int(kv[0])) if str(kv[0]).isdigit() else (1, str(kv[0])),
                ),
            ):
                dur_t = max(0.0, float(acc["_last_t"]) - float(acc["_first_t"]))
                towers_traversed.append({
                    "slot_id": sid_t,
                    "tower_type": acc["tower_type"],
                    "level": int(acc["level"]),
                    "ticks_in_range": int(acc["ticks_in_range"]),
                    "duration_s": round(dur_t, 1),
                    "first_t": round(float(acc["_first_t"]), 1),
                    "last_t": round(float(acc["_last_t"]), 1),
                })

            def _min_dist_to_track(
                px: float, py: float, after_t: float, before_t: float
            ) -> float | None:
                candidates = [
                    p for p in track
                    if after_t - 1e-6 <= float(p["t"]) <= before_t + 1e-6
                ]
                if not candidates:
                    candidates = [p for p in track if float(p["t"]) <= before_t + 1e-6] or track
                if not candidates:
                    return None
                return min(
                    math.hypot(float(p["x"]) - px, float(p["y"]) - py)
                    for p in candidates
                )

            nearby_fire_rains: list[dict[str, Any]] = []
            for ev in offensive_casts_live:
                ev_t = float(ev.get("t", 0.0) or 0.0)
                if ev_t < leak_time - 20.0 - 1e-6 or ev_t > leak_time + 1e-6:
                    continue
                ev_x, ev_y = float(ev.get("x", 0.0) or 0.0), float(ev.get("y", 0.0) or 0.0)
                min_d = _min_dist_to_track(ev_x, ev_y, ev_t, leak_time)
                if min_d is None:
                    continue
                nearby_fire_rains.append({
                    "t": round(ev_t, 2),
                    "wave": int(ev.get("wave", 0) or 0),
                    "power_id": str(ev.get("power_id", "fire_rain")),
                    "path_id": int(ev.get("path_id", 1) or 1),
                    "progress_pct": round(float(ev.get("progress_pct", 0.0) or 0.0), 1),
                    "x": round(ev_x, 1),
                    "y": round(ev_y, 1),
                    "min_distance_px": round(min_d, 1),
                    "within_85px": bool(min_d <= 85.0),
                    "radius_px": 85.0,
                })

            nearby_reinforcements: list[dict[str, Any]] = []
            for cast in reinforcement_casts:
                cast_t = float(cast.get("t", 0.0) or 0.0)
                if cast_t < leak_time - 20.0 - 1e-6 or cast_t > leak_time + 1e-6:
                    continue
                cast_x, cast_y = float(cast.get("x", 0.0) or 0.0), float(cast.get("y", 0.0) or 0.0)
                min_d = _min_dist_to_track(cast_x, cast_y, cast_t, leak_time)
                at_cast_pts = [p for p in track if float(p["t"]) <= cast_t + 1e-6] or track[:1]
                at_cast_d = (
                    math.hypot(float(at_cast_pts[-1]["x"]) - cast_x, float(at_cast_pts[-1]["y"]) - cast_y)
                    if at_cast_pts else None
                )
                if min_d is None:
                    continue
                nearby_reinforcements.append({
                    "t": round(cast_t, 2),
                    "wave": int(cast.get("wave", 0) or 0),
                    "path_idx": int(cast.get("path_idx", 1) or 1),
                    "progress": round(float(cast.get("progress", 0.0) or 0.0), 1),
                    "x": round(cast_x, 1),
                    "y": round(cast_y, 1),
                    "nearby_enemies": int(cast.get("nearby_enemies", 0) or 0),
                    "distance_at_cast_px": None if at_cast_d is None else round(at_cast_d, 1),
                    "min_distance_px": round(min_d, 1),
                    "within_90px": bool(min_d <= 90.0),
                })

            record = {
                "enemy_id": int(eid),
                "name": short_name,
                "template_name": raw_tmpl,
                "spawn_wave": int(meta.get("spawn_wave", enemy_spawn_wave.get(eid, leak_wave)) or leak_wave),
                "leak_wave": int(leak_wave),
                "leak_time": round(float(leak_time), 2),
                "path_idx": path_idx,
                "progress": round(progress, 1),
                "hp_left": round(hp_left, 1),
                "hp_max": round(hp_max, 1),
                "first_unblocked_t": round(first_unblocked_t, 2),
                "unblocked_duration_s": round(unblocked_duration_s, 2),
                "hp_samples": hp_samples,
                "towers_traversed": towers_traversed,
                "nearby_fire_rains": nearby_fire_rains,
                "nearby_reinforcements": nearby_reinforcements,
            }
            leak_forensics.append(record)
            leaked_enemy_ids.add(int(eid))
            return record

        while True:
            if runtime_errors and len(runtime_errors) >= 1 and last_wave == -1:
                aborted_reason = "on_start_exception"
                break
            raw_state = self.bridge.get_raw_state()
            api.bind_raw_state(raw_state)
            snapshot = obs_builder.build_snapshot(raw_state)
            for p_seen in snapshot.get("powers", []):
                pid_seen = str(p_seen.get("id", ""))
                if pid_seen:
                    power_seen_ids.add(pid_seen)
            macro = snapshot["macro"]
            final_macro = macro
            final_towers = {t["slot_id"]: t for t in snapshot.get("towers", [])}

            gold = int(macro["gold"])
            lives = int(macro["lives"])
            wave = int(macro["wave"])
            tick_ts = float(macro["tick_ts"])
            active_enemies = int(macro.get("active_enemies", 0))
            can_call_now = bool(macro.get("can_call_next_wave", False))

            # P1 economy ledger: close the prior wave's call-delay window when
            # the next wave auto-spawns (explicit calls set it immediately).
            if econ_prev_wave is not None and wave != econ_prev_wave:
                prev_w = int(econ_prev_wave)
                prev_row = economy_by_wave.get(prev_w)
                prev_int = econ_internal.get(prev_w)
                if (
                    prev_row is not None
                    and prev_int is not None
                    and prev_row.get("call_delay_s") is None
                    and prev_int.get("first_can_call_t") is not None
                ):
                    prev_row["call_delay_s"] = round(
                        max(0.0, tick_ts - float(prev_int["first_can_call_t"])), 1
                    )
            econ_row = _ensure_ledger(wave, gold)
            if econ_prev_wave == wave and econ_prev_gold is not None:
                gold_delta = gold - int(econ_prev_gold)
                if gold_delta > 0:
                    econ_row["earned_total"] = int(econ_row["earned_total"]) + gold_delta
                elif gold_delta < 0:
                    econ_row["spent_gold"] = int(econ_row["spent_gold"]) + (-gold_delta)
                if econ_prev_can_call and econ_prev_tick is not None:
                    econ_row["can_call_window_s"] = round(
                        float(econ_row["can_call_window_s"])
                        + max(0.0, tick_ts - float(econ_prev_tick)),
                        2,
                    )
            econ_row["end_gold"] = int(gold)
            if can_call_now and econ_internal[wave].get("first_can_call_t") is None:
                econ_internal[wave]["first_can_call_t"] = tick_ts

            # Resolve call-bonus / fire-rain-cooldown deltas on the first
            # subsequent tick after an explicit call_next_wave action.
            if pending_call_evals:
                still_pending_calls: list[dict[str, Any]] = []
                for pc in pending_call_evals:
                    if tick_ts > float(pc["call_t"]) + 1e-6:
                        pc_row = economy_by_wave.get(int(pc["wave"]))
                        if pc_row is not None:
                            delta_call = gold - int(pc["gold_before"])
                            if delta_call > 0:
                                pc_row["early_call_bonus_est"] = (
                                    int(pc_row["early_call_bonus_est"]) + int(round(delta_call))
                                )
                            rain_after: float | None = None
                            for p_after in snapshot.get("powers", []):
                                if str(p_after.get("id")) == "fire_rain":
                                    rain_after = float(p_after.get("cooldown_remaining", 0.0) or 0.0)
                                    break
                            if pc.get("rain_before") is not None and rain_after is not None:
                                elapsed_call = max(0.0, tick_ts - float(pc["call_t"]))
                                saved_cd = max(
                                    0.0, float(pc["rain_before"]) - rain_after - elapsed_call
                                )
                                pc_row["rain_cd_saved_s"] = round(
                                    float(pc_row["rain_cd_saved_s"]) + saved_cd, 2
                                )
                    else:
                        still_pending_calls.append(pc)
                pending_call_evals = still_pending_calls
            econ_prev_gold = gold
            econ_prev_tick = tick_ts
            econ_prev_wave = wave
            econ_prev_can_call = can_call_now

            h_snap = snapshot.get("hero")
            if h_snap is not None:
                has_hero = True
                hero_template = str(h_snap.get("template") or hero_template)
                hero_role = str(h_snap.get("role") or hero_role)
                hero_end_level = max(hero_end_level, int(h_snap.get("level", 1)))
                cur_dead = bool(h_snap.get("dead", False))
                if cur_dead and not hero_prev_dead:
                    hero_deaths += 1
                hero_prev_dead = cur_dead
                if active_enemies > 0:
                    hero_active_samples += 1
                    if cur_dead:
                        hero_dead_samples += 1
                    elif bool(h_snap.get("in_combat", False)):
                        hero_combat_samples += 1
                hero_final_pos = {
                    "path_id": int(h_snap.get("path_id", 1)),
                    "progress_pct": float(h_snap.get("progress_pct", 50.0)),
                    "rally": h_snap.get("rally"),
                }
            gold_samples.append(gold)
            if gold > max_idle_gold:
                max_idle_gold = gold
            cur_slice = _slice_bucket(tick_ts)
            cur_slice["end_gold"] = gold
            cur_slice["end_lives"] = lives

            # Track unique enemies spawned per wave + current enemy HP map for Fire Rain eval
            cur_enemy_hp: dict[int, float] = {}
            cur_raw_enemy_map: dict[int, dict[str, Any]] = {}
            for e in raw_state.get("enemies", []):
                eid = int(e["id"])
                cur_enemy_hp[eid] = float(e.get("hp", 0.0))
                cur_raw_enemy_map[eid] = e
                if eid not in seen_enemy_ids:
                    seen_enemy_ids.add(eid)
                    enemy_spawn_wave[eid] = wave
                    short_name = str(e.get("template_name", "unknown")).replace("enemy_", "")
                    epath = int(e.get("path_id", 1))
                    key_ep = f"P{epath}:{short_name}"
                    w_map = wave_enemies.setdefault(wave, {})
                    w_map[key_ep] = w_map.get(key_ep, 0) + 1
                    b_enemies = cur_slice["enemies_seen"]
                    b_enemies[key_ep] = b_enemies.get(key_ep, 0) + 1
                    enc = encountered_enemies.get(short_name)
                    hp_m = int(round(float(e.get("hp_max", e.get("hp", 0)) or 0)))
                    if enc is None:
                        encountered_enemies[short_name] = {
                            "first_wave": wave,
                            "count": 1,
                            "hp_max": hp_m,
                            "armor": round(float(e.get("armor", 0.0) or 0.0), 2),
                            "magic_armor": round(float(e.get("magic_armor", 0.0) or 0.0), 2),
                            "flying": bool(e.get("flying", False)),
                            "boss": bool(e.get("is_boss", False) or "boss" in short_name),
                        }
                    else:
                        enc["count"] = int(enc["count"]) + 1
                        if hp_m > int(enc["hp_max"]):
                            enc["hp_max"] = hp_m

            # P1 trajectory window + live tower-coverage snapshot.
            tower_infos: list[dict[str, Any]] = []
            for t_s in snapshot.get("towers", []):
                sid_t = str(t_s["slot_id"])
                lvl_t = int(t_s.get("level", 1) or 1)
                fam_t = str(t_s.get("family") or "")
                tower_seen_state[sid_t] = {
                    "tower_type": str(t_s.get("type") or t_s.get("template") or fam_t or "unknown"),
                    "level": lvl_t,
                    "template": t_s.get("template"),
                }
                if t_s.get("is_building"):
                    continue
                raw_slot = analyzer.slots.get(sid_t)
                if not raw_slot:
                    continue
                # Standard 160px range; L2+ archers use their 180px long range.
                range_px = 180.0 if fam_t == "archer" and lvl_t >= 2 else 160.0
                rcx = float(raw_slot["x"]) + float(raw_slot.get("range_offset_x", 0.0))
                rcy = float(raw_slot["y"]) + float(raw_slot.get("range_offset_y", 12.0))
                tower_infos.append({
                    "slot_id": sid_t,
                    "cx": rcx,
                    "cy": rcy,
                    "range": range_px,
                })
            for e in raw_state.get("enemies", []):
                eid = int(e["id"])
                epath = int(e.get("path_id", 1) or 1)
                epct = analyzer.node_to_progress(epath, int(e.get("node_idx", 1) or 1))
                ex, ey = float(e.get("x", 0.0) or 0.0), float(e.get("y", 0.0) or 0.0)
                covering_ids = [
                    ti["slot_id"]
                    for ti in tower_infos
                    if _within_range(ex, ey, ti["cx"], ti["cy"], ti["range"], analyzer.range_aspect)
                ]
                point = {
                    "t": round(tick_ts, 2),
                    "wave": int(wave),
                    "path_idx": epath,
                    "progress": round(float(epct), 2),
                    "x": round(ex, 1),
                    "y": round(ey, 1),
                    "hp": round(float(e.get("hp", 0.0) or 0.0), 1),
                    "hp_max": round(float(e.get("hp_max", e.get("hp", 0.0)) or 0.0), 1),
                    "blocked": int(e.get("blocked_by", 0) or 0) > 0,
                    "covering_towers": covering_ids,
                }
                track = enemy_tracks.setdefault(eid, [])
                if track and abs(float(track[-1]["t"]) - tick_ts) < 1e-9:
                    track[-1] = point
                else:
                    track.append(point)
                if eid not in enemy_meta:
                    raw_tmpl = str(e.get("template_name", "unknown"))
                    enemy_meta[eid] = {
                        "name": raw_tmpl.replace("enemy_", ""),
                        "template_name": raw_tmpl,
                        "spawn_wave": int(enemy_spawn_wave.get(eid, wave)),
                        "hp_max": float(e.get("hp_max", e.get("hp", 0.0)) or 0.0),
                    }
            track_cutoff = tick_ts - 25.0
            for eid in list(enemy_tracks.keys()):
                track = enemy_tracks[eid]
                while track and float(track[0]["t"]) < track_cutoff:
                    track.pop(0)
                if not track:
                    enemy_tracks.pop(eid, None)

            # Evaluate pending Fire Rain casts once 3.5s game time has elapsed
            if pending_fr:
                still_pending: list[dict[str, Any]] = []
                for pfr in pending_fr:
                    if tick_ts >= pfr["eval_ts"]:
                        hp_removed = 0.0
                        kills = 0
                        hit_enemy_ids: list[int] = []
                        for eid, hp_before in pfr["targets"].items():
                            hp_after = cur_enemy_hp.get(eid)
                            if hp_after is None:
                                hp_removed += hp_before
                                kills += 1
                                hit_enemy_ids.append(int(eid))
                            elif hp_after < hp_before:
                                hp_removed += hp_before - hp_after
                                hit_enemy_ids.append(int(eid))
                        cast_pid = str(pfr.get("power_id", "fire_rain"))
                        cast_results.setdefault(cast_pid, []).append((hp_removed, kills))
                        fire_rain_casts.append({
                            "wave": pfr["wave"],
                            "tick_ts": round(pfr["cast_ts"], 1),
                            "path_id": pfr["path_id"],
                            "progress_pct": round(pfr["progress_pct"], 1),
                            "power_id": cast_pid,
                            "hp_removed": round(hp_removed, 0),
                            "kills": kills,
                            "hit_enemy_ids": sorted(hit_enemy_ids),
                            "hit_summary": {
                                "hit_count": len(hit_enemy_ids),
                                "kills": kills,
                                "hp_removed": round(hp_removed, 0),
                                "contains_future_leak": False,
                                "future_leak_ids": [],
                            },
                        })
                    else:
                        still_pending.append(pfr)
                pending_fr = still_pending

            # Barrack soldier survival telemetry
            cur_barracks: dict[str, str] = {}
            for t in snapshot.get("towers", []):
                if "soldiers" in t:
                    sid = t["slot_id"]
                    cur_barracks[f"s{sid}"] = str(t["soldiers"])
                    if active_enemies > 0:
                        try:
                            a_s, m_s = str(t["soldiers"]).split("/")
                            alive_i, max_i = int(a_s), max(1, int(m_s))
                            st = barrack_stats.setdefault(sid, [0, 0, 0, 0])
                            st[0] += alive_i
                            st[1] += max_i
                            if alive_i == 0:
                                st[2] += 1
                            st[3] += 1
                        except Exception:
                            pass

            powers_ready = [p["id"] for p in snapshot.get("powers", []) if p.get("ready")]
            if active_enemies > 0:
                power_active_samples += 1
                for pid in powers_ready:
                    power_ready_samples[pid] = power_ready_samples.get(pid, 0) + 1

            # Stall detection
            if active_enemies != last_enemy_cnt:
                last_enemy_cnt = active_enemies
                last_enemy_change_ts = tick_ts
            elif (
                active_enemies > 0
                and wave > 0
                and wave not in stall_recorded_waves
                and (tick_ts - last_enemy_change_ts) >= 25.0
            ):
                stall_recorded_waves.add(wave)
                stuck_list: list[dict[str, Any]] = []
                for e in raw_state.get("enemies", [])[:6]:
                    pid_e = int(e.get("path_id", 1))
                    pct_e = round(analyzer.node_to_progress(pid_e, int(e.get("node_idx", 1))), 1)
                    tags_e: list[str] = []
                    if float(e.get("armor", 0.0)) >= 0.3:
                        tags_e.append(f"ARMOR_{int(round(float(e['armor'])*100))}%")
                    if float(e.get("magic_armor", 0.0)) >= 0.3:
                        tags_e.append(f"MRES_{int(round(float(e['magic_armor'])*100))}%")
                    if e.get("flying"):
                        tags_e.append("FLYING")
                    stuck_list.append({
                        "type": str(e.get("template_name", "unknown")).replace("enemy_", ""),
                        "path_id": pid_e,
                        "progress_pct": pct_e,
                        "hp": f"{int(round(float(e.get('hp', 0))))}/{int(round(float(e.get('hp_max', 1))))}",
                        "blocked": int(e.get("blocked_by", 0)) > 0,
                        "tags": tags_e,
                    })
                stall_events.append({
                    "wave": wave,
                    "tick_ts": round(tick_ts, 1),
                    "stalled_s": round(tick_ts - last_enemy_change_ts, 1),
                    "powers_ready": list(powers_ready),
                    "stuck_enemies": stuck_list,
                })

            # Gold idle streak tracking (only after wave 0)
            if wave > 0 and gold >= 120:
                if idle_streak is None:
                    idle_streak = {
                        "start_wave": wave,
                        "start_ts": round(tick_ts, 1),
                        "peak_gold": gold,
                    }
                elif gold > idle_streak["peak_gold"]:
                    idle_streak["peak_gold"] = gold
            else:
                _flush_idle_streak(wave, tick_ts)

            # Detect life leaks
            if last_lives is not None and lives < last_lives:
                lost_now = last_lives - lives
                tagged_threats: list[dict[str, Any]] = []
                for th in last_high_threats[:5]:
                    th_copy = dict(th)
                    th_id = th_copy.get("id")
                    if th_id is not None and int(th_id) in enemy_spawn_wave:
                        th_copy["spawn_wave"] = enemy_spawn_wave[int(th_id)]
                    tagged_threats.append(th_copy)
                leaks.append({
                    "wave": wave,
                    "tick_ts": tick_ts,
                    "lives_lost": lost_now,
                    "lives_after": lives,
                    "gold": gold,
                    "powers_ready": list(last_powers_ready),
                    "barracks": dict(last_barracks),
                    "threats": tagged_threats,
                })
                top_th = tagged_threats[0] if tagged_threats else None
                if top_th:
                    sw = top_th.get("spawn_wave")
                    sw_suffix = f"(fromW{sw})" if (sw is not None and int(sw) != wave) else ""
                    key_str = f"P{top_th['path_id']}:{str(top_th['type']).replace('enemy_', '')}{sw_suffix}"
                else:
                    key_str = "unknown"
                wl = wave_leaks.setdefault(wave, {})
                wl[key_str] = wl.get(key_str, 0) + lost_now
                b_leaks = _slice_bucket(tick_ts)
                b_leaks["leaks_summary"][key_str] = b_leaks["leaks_summary"].get(key_str, 0) + lost_now
                b_leaks["lives_lost"] = int(b_leaks["lives_lost"]) + lost_now

                # P1 leak forensics: enemies that disappeared this poll (or the
                # previous high-threat fallback) get a structured last-20s record.
                prev_high_ids: set[int] = set()
                for th in last_high_threats:
                    try:
                        prev_high_ids.add(int(th.get("id")))
                    except (TypeError, ValueError):
                        pass
                missing_candidates: list[tuple[float, int]] = []
                for prev_eid, prev_e in prev_raw_enemy_map.items():
                    if prev_eid in cur_raw_enemy_map:
                        continue
                    track_e = enemy_tracks.get(prev_eid) or []
                    if track_e:
                        last_prog = float(track_e[-1].get("progress", 0.0) or 0.0)
                    else:
                        last_prog = analyzer.node_to_progress(
                            int(prev_e.get("path_id", 1) or 1),
                            int(prev_e.get("node_idx", 1) or 1),
                        )
                    if prev_eid in prev_high_ids or last_prog >= 75.0:
                        missing_candidates.append((last_prog, prev_eid))
                missing_candidates.sort(key=lambda x: (-x[0], x[1]))
                max_forensics = max(1, int(lost_now))
                forensics_here: list[int] = []
                for _, prev_eid in missing_candidates[:max_forensics]:
                    if prev_eid in leaked_enemy_ids:
                        continue
                    _build_leak_forensic(
                        prev_eid, tick_ts, wave, prev_raw_enemy_map.get(prev_eid) or {}
                    )
                    forensics_here.append(prev_eid)
                if not forensics_here:
                    for th in last_high_threats[:max_forensics]:
                        try:
                            tid = int(th.get("id"))
                        except (TypeError, ValueError):
                            continue
                        if tid in leaked_enemy_ids or tid not in enemy_tracks:
                            continue
                        _build_leak_forensic(
                            tid, tick_ts, wave, prev_raw_enemy_map.get(tid) or {}
                        )
                        forensics_here.append(tid)
                        if len(forensics_here) >= max_forensics:
                            break

            last_lives = lives
            last_high_threats = snapshot.get("high_threats", [])
            last_powers_ready = powers_ready
            last_barracks = cur_barracks
            prev_raw_enemy_map = cur_raw_enemy_map

            # Record wave start snapshots (and backfill previous wave duration)
            if wave != last_wave:
                if wave_snapshots:
                    wave_snapshots[-1]["duration_s"] = round(
                        tick_ts - float(wave_snapshots[-1]["tick_ts"]), 1
                    )
                last_wave = wave
                towers_brief = [
                    f"s{t['slot_id']}:{t['template']}(L{t['level']})"
                    for t in snapshot.get("towers", [])
                ]
                wave_snapshots.append({
                    "wave": wave,
                    "tick_ts": tick_ts,
                    "lives": lives,
                    "gold": gold,
                    "empty_slots": len(snapshot.get("empty_slots", [])),
                    "towers": towers_brief,
                })

            # Check win/loss outcome
            outcome = macro.get("outcome")
            if outcome is not None:
                final_outcome = outcome
                break

            # Wall-clock safety timeout
            now_wall = time.monotonic()
            if now_wall - wall_start >= self.max_wall_seconds:
                aborted_reason = f"timeout_{int(self.max_wall_seconds)}s"
                runtime_errors.append(f"Runner timed out after {self.max_wall_seconds}s wall time")
                break

            # Wave 0 fail-fast: abort quickly if strategy never starts Wave 1
            if wave == 0:
                ok_actions_so_far = sum(1 for a in api.action_log if a.get("ok"))
                cur_w0_sig = (gold, len(final_towers), ok_actions_so_far)
                if cur_w0_sig != wave0_last_sig:
                    wave0_last_sig = cur_w0_sig
                    wave0_last_progress_wall = now_wall
                else:
                    w0_idle = now_wall - wave0_last_progress_wall
                    w0_total = now_wall - wall_start
                    if w0_idle >= 10.0 or w0_total >= 25.0:
                        aborted_reason = "wave0_stuck_no_start"
                        runtime_errors.append(
                            f"Wave 0 fail-fast: stuck at wave=0 for {w0_idle:.1f}s idle / {w0_total:.1f}s total "
                            f"(gold={gold}g, towers={len(final_towers)}, can_call_next_wave={macro.get('can_call_next_wave')}). "
                            f"Check wave0_ready condition or locked tower/upgrade target!"
                        )
                        break

            # Invoke strategy step safely (fail-fast once max_runtime_errors reached)
            prev_log_len = len(api.action_log)
            try:
                strategy.step(static_summary, snapshot, api)
            except Exception:
                runtime_errors.append(traceback.format_exc())
                if len(runtime_errors) >= self.max_runtime_errors:
                    aborted_reason = f"runtime_errors({len(runtime_errors)})"
                    break

            # Tag newly appended action log entries + track build/upgrade & fire rain targets
            for entry in api.action_log[prev_log_len:]:
                entry.setdefault("wave", wave)
                entry.setdefault("tick_ts", tick_ts)
                if entry.get("ok"):
                    act_n = str(entry.get("action", ""))
                    args_e = entry.get("args", {})
                    if act_n in ("build_tower", "upgrade_tower", "sell_tower"):
                        tgt = (
                            "sell"
                            if act_n == "sell_tower"
                            else str(args_e.get("tower_type") or args_e.get("target") or "up")
                        )
                        label = f"s{args_e.get('slot_id')}->{tgt}"
                        if act_n in ("build_tower", "upgrade_tower"):
                            _flush_idle_streak(wave, tick_ts, resolved_by=label)
                            wave_actions.setdefault(wave, []).append(label)
                            _slice_bucket(tick_ts)["build_upgrade_actions"].append(label)
                        build_timeline.append({
                            "wave": wave,
                            "tick_ts": round(tick_ts, 1),
                            "action": act_n,
                            "slot_id": str(args_e.get("slot_id")),
                            "target": tgt,
                            "gold_before": gold,
                        })
                    elif act_n in ("cast_fire_rain", "cast_offensive_power", "cast_hero_spell"):
                        cast_pid = str(
                            args_e.get("power_id")
                            or ("hero_spell" if act_n == "cast_hero_spell" else "fire_rain")
                        )
                        if cast_pid == "fire_rain":
                            wave_fr_casts[wave] = wave_fr_casts.get(wave, 0) + 1
                        else:
                            pwc = wave_power_casts.setdefault(wave, {})
                            pwc[cast_pid] = pwc.get(cast_pid, 0) + 1
                        if act_n != "cast_hero_spell":
                            fr_pid = int(args_e.get("path_id", 1))
                            fr_pct = float(args_e.get("progress_pct", 50.0))
                            try:
                                fr_wx, fr_wy = analyzer.progress_to_world(fr_pid, fr_pct)
                            except (TypeError, ValueError):
                                fr_wx, fr_wy = 0.0, 0.0
                            offensive_casts_live.append({
                                "t": round(tick_ts, 2),
                                "wave": int(wave),
                                "power_id": cast_pid,
                                "path_id": fr_pid,
                                "progress_pct": round(fr_pct, 2),
                                "x": round(fr_wx, 1),
                                "y": round(fr_wy, 1),
                            })
                            targets: dict[int, float] = {}
                            for e in raw_state.get("enemies", []):
                                epath_e = int(e.get("path_id", 1) or 1)
                                same_lane_near = False
                                if epath_e == fr_pid:
                                    epct = analyzer.node_to_progress(fr_pid, int(e.get("node_idx", 1) or 1))
                                    same_lane_near = abs(epct - fr_pct) <= 14.0
                                try:
                                    world_near = math.hypot(
                                        float(e.get("x", 0.0) or 0.0) - fr_wx,
                                        float(e.get("y", 0.0) or 0.0) - fr_wy,
                                    ) <= 100.0
                                except (TypeError, ValueError):
                                    world_near = False
                                if same_lane_near or world_near:
                                    targets[int(e["id"])] = float(e.get("hp", 0.0) or 0.0)
                            pending_fr.append({
                                "wave": wave,
                                "cast_ts": tick_ts,
                                "power_id": cast_pid,
                                "path_id": fr_pid,
                                "progress_pct": fr_pct,
                                "eval_ts": tick_ts + 3.5,
                                "targets": targets,
                            })
                    elif act_n == "spawn_reinforcements":
                        r_path = int(args_e.get("path_id", 1) or 1)
                        r_pct = float(args_e.get("progress_pct", 50.0) or 50.0)
                        try:
                            r_wx, r_wy = analyzer.progress_to_world(r_path, r_pct)
                        except (TypeError, ValueError):
                            r_wx, r_wy = 0.0, 0.0
                        nearby_ids: list[int] = []
                        for e in raw_state.get("enemies", []):
                            try:
                                ex, ey = float(e.get("x", 0.0) or 0.0), float(e.get("y", 0.0) or 0.0)
                            except (TypeError, ValueError):
                                continue
                            if math.hypot(ex - r_wx, ey - r_wy) <= 90.0:
                                nearby_ids.append(int(e.get("id", 0)))
                        reinforcement_casts.append({
                            "t": round(tick_ts, 2),
                            "wave": int(wave),
                            "x": round(r_wx, 1),
                            "y": round(r_wy, 1),
                            "path_idx": r_path,
                            "progress": round(r_pct, 1),
                            "nearby_enemies": len(nearby_ids),
                            "nearby_enemy_ids": nearby_ids,
                        })
                    elif act_n == "call_next_wave":
                        call_row = economy_by_wave.get(wave) or _ensure_ledger(wave, gold)
                        call_row["early_called"] = True
                        if call_row.get("call_delay_s") is None:
                            first_callable = (econ_internal.get(wave) or {}).get("first_can_call_t")
                            if first_callable is not None:
                                call_row["call_delay_s"] = round(
                                    max(0.0, tick_ts - float(first_callable)), 2
                                )
                        rain_before: float | None = None
                        for p_now in snapshot.get("powers", []):
                            if str(p_now.get("id")) == "fire_rain":
                                rain_before = float(p_now.get("cooldown_remaining", 0.0) or 0.0)
                                break
                        pending_call_evals.append({
                            "wave": int(wave),
                            "call_t": tick_ts,
                            "gold_before": gold,
                            "rain_before": rain_before,
                        })

            time.sleep(self.poll_interval_s)

        # P2: pull the accumulated per-slot / per-bucket combat telemetry before
        # finalizing the report.  Older adapters (and some test doubles) do not
        # implement this RPC; failures are deliberately harmless.
        combat_stats: dict[str, Any] = {}
        try:
            combat_getter = getattr(self.bridge, "get_combat_stats", None)
            if callable(combat_getter):
                fetched_combat = combat_getter()
                if isinstance(fetched_combat, dict):
                    combat_stats = fetched_combat
        except Exception:
            combat_stats = {}

        final_ts = float(final_macro.get("tick_ts", 0.0))
        _flush_idle_streak(int(final_macro.get("wave", last_wave)), final_ts)

        # P1: enrich Fire Rain hit summaries with whether a hit enemy leaked
        # later (leak forensics are only known once the whole run is over).
        for cast in fire_rain_casts:
            hit_ids = [int(x) for x in (cast.get("hit_enemy_ids") or [])]
            future_leak_ids = sorted(set(hit_ids) & leaked_enemy_ids)
            hit_summary = cast.setdefault("hit_summary", {})
            hit_summary.setdefault("hit_count", len(hit_ids))
            hit_summary.setdefault("kills", int(cast.get("kills", 0) or 0))
            hit_summary.setdefault("hp_removed", cast.get("hp_removed", 0))
            hit_summary["contains_future_leak"] = bool(future_leak_ids)
            hit_summary["future_leak_ids"] = future_leak_ids

        economy_ledger: list[dict[str, Any]] = []
        for w_idx in sorted(economy_by_wave.keys()):
            row_e = dict(economy_by_wave[w_idx])
            row_e["wave"] = int(w_idx)
            row_e["start_gold"] = int(row_e.get("start_gold", 0) or 0)
            row_e["end_gold"] = int(row_e.get("end_gold", 0) or 0)
            row_e["spent_gold"] = int(row_e.get("spent_gold", 0) or 0)
            row_e["earned_total"] = int(row_e.get("earned_total", 0) or 0)
            row_e["early_called"] = bool(row_e.get("early_called", False))
            row_e["early_call_bonus_est"] = int(row_e.get("early_call_bonus_est", 0) or 0)
            row_e["can_call_window_s"] = round(float(row_e.get("can_call_window_s", 0.0) or 0.0), 1)
            row_e["rain_cd_saved_s"] = round(float(row_e.get("rain_cd_saved_s", 0.0) or 0.0), 1)
            if row_e.get("call_delay_s") is not None:
                row_e["call_delay_s"] = round(float(row_e["call_delay_s"]), 1)
            economy_ledger.append(row_e)

        if wave_snapshots and "duration_s" not in wave_snapshots[-1]:
            wave_snapshots[-1]["duration_s"] = round(
                final_ts - float(wave_snapshots[-1]["tick_ts"]), 1
            )

        # Backfill per-wave battle matrix summaries into wave_snapshots
        for ws in wave_snapshots:
            w_idx = int(ws["wave"])
            if w_idx in wave_enemies:
                ws["enemies_seen"] = wave_enemies[w_idx]
            if w_idx in wave_leaks:
                ws["leaks_summary"] = wave_leaks[w_idx]
            if w_idx in wave_actions:
                ws["build_upgrade_actions"] = wave_actions[w_idx]
            if w_idx in wave_fr_casts:
                ws["fire_rain_casts"] = wave_fr_casts[w_idx]
            if w_idx in wave_power_casts:
                ws["power_casts"] = wave_power_casts[w_idx]

        # Finalize contiguous 30s slices; only exposed for single-wave (Iron) runs.
        if int(final_macro.get("wave_total", 0) or 0) == 1 and slice_buckets:
            max_idx = max(slice_buckets.keys())
            prev_gold = 0
            prev_lives: int | None = None
            for idx in range(0, max_idx + 1):
                b = slice_buckets.get(idx)
                if b is None:
                    b = {
                        "start_s": idx * slice_seconds,
                        "end_s": (idx + 1) * slice_seconds,
                        "end_gold": prev_gold,
                        "end_lives": prev_lives,
                        "build_upgrade_actions": [],
                        "enemies_seen": {},
                        "leaks_summary": {},
                        "lives_lost": 0,
                    }
                if b.get("end_gold") is None:
                    b["end_gold"] = prev_gold
                if b.get("end_lives") is None:
                    b["end_lives"] = prev_lives
                b["start_s"] = round(float(b["start_s"]), 1)
                b["end_s"] = round(float(b["end_s"]), 1)
                b["end_gold"] = int(b.get("end_gold") or 0)
                b["lives_lost"] = int(b.get("lives_lost") or 0)
                prev_gold = b["end_gold"]
                if b.get("end_lives") is not None:
                    prev_lives = int(b["end_lives"])
                time_slice_snapshots.append(b)

        duration_wall = time.monotonic() - wall_start
        self.bridge.set_time_scale(1)

        # Summarize action log
        ok_count = 0
        by_action: dict[str, int] = {}
        failed_by_code: dict[str, int] = {}
        failed_details: list[dict[str, Any]] = []
        power_casts: dict[str, int] = {}
        for a in api.action_log:
            act_name = str(a.get("action", "unknown"))
            if a.get("ok"):
                ok_count += 1
                by_action[act_name] = by_action.get(act_name, 0) + 1
                if act_name == "cast_fire_rain":
                    power_casts["fire_rain"] = power_casts.get("fire_rain", 0) + 1
                elif act_name == "cast_offensive_power":
                    cast_pid = str((a.get("args") or {}).get("power_id") or "fire_rain")
                    power_casts[cast_pid] = power_casts.get(cast_pid, 0) + 1
                elif act_name == "cast_hero_spell":
                    power_casts["hero_spell"] = power_casts.get("hero_spell", 0) + 1
                elif act_name == "spawn_reinforcements":
                    power_casts["reinforcements"] = power_casts.get("reinforcements", 0) + 1
            else:
                code = str(a.get("code", "UNKNOWN"))
                failed_by_code[code] = failed_by_code.get(code, 0) + 1
                if len(failed_details) < 12:
                    failed_details.append({
                        "wave": a.get("wave"),
                        "tick_ts": a.get("tick_ts"),
                        "action": act_name,
                        "args": a.get("args", {}),
                        "code": code,
                        "msg": a.get("msg", ""),
                    })

        # Aggregate leak breakdown
        leak_by_path: dict[int, int] = {}
        leak_by_enemy: dict[str, int] = {}
        powers_ready_unused: dict[str, int] = {}
        total_lives_lost = 0
        leak_golds: list[int] = []
        for lk in leaks:
            lost = int(lk["lives_lost"])
            total_lives_lost += lost
            leak_golds.append(int(lk["gold"]))
            for pid in lk.get("powers_ready", []):
                powers_ready_unused[pid] = powers_ready_unused.get(pid, 0) + 1
            threats = lk.get("threats", [])
            if threats:
                top_th = threats[0]
                pid_key = int(top_th.get("path_id", 1))
                ename = str(top_th.get("type", "unknown"))
                leak_by_path[pid_key] = leak_by_path.get(pid_key, 0) + lost
                leak_by_enemy[ename] = leak_by_enemy.get(ename, 0) + lost

        leak_breakdown = {
            "total_lives_lost": total_lives_lost,
            "by_path": leak_by_path,
            "by_enemy": leak_by_enemy,
            "avg_gold_on_leak": round(sum(leak_golds) / len(leak_golds), 0) if leak_golds else 0,
            "powers_ready_unused": powers_ready_unused,
        }

        power_telemetry: dict[str, Any] = {}
        for pid in sorted(set(power_casts.keys()) | set(power_ready_samples.keys()) | power_seen_ids):
            idle_pct = (
                round(100.0 * power_ready_samples.get(pid, 0) / power_active_samples, 1)
                if power_active_samples > 0
                else 0.0
            )
            entry_p: dict[str, Any] = {
                "casts": power_casts.get(pid, 0),
                "idle_ready_pct": idle_pct,
            }
            results = cast_results.get(pid) or []
            if results:
                entry_p["avg_hp_removed"] = round(sum(x[0] for x in results) / len(results), 1)
                entry_p["avg_kills"] = round(sum(x[1] for x in results) / len(results), 2)
            power_telemetry[pid] = entry_p

        barrack_telemetry: dict[str, Any] = {}
        for sid, (a_sum, m_sum, wiped_cnt, samples) in barrack_stats.items():
            if samples > 0 and m_sum > 0:
                barrack_telemetry[sid] = {
                    "avg_alive_pct": round(100.0 * a_sum / m_sum, 1),
                    "wiped_out_pct": round(100.0 * wiped_cnt / samples, 1),
                }

        hero_telemetry: dict[str, Any] = {}
        if has_hero:
            dead_pct = round(100.0 * hero_dead_samples / hero_active_samples, 1) if hero_active_samples > 0 else 0.0
            combat_pct = round(100.0 * hero_combat_samples / hero_active_samples, 1) if hero_active_samples > 0 else 0.0
            idle_pct = round(max(0.0, 100.0 - dead_pct - combat_pct), 1)
            hero_telemetry = {
                "template": hero_template,
                "role": hero_role,
                "end_level": hero_end_level,
                "deaths": hero_deaths,
                "dead_pct": dead_pct,
                "combat_pct": combat_pct,
                "idle_pct": idle_pct,
                "final_pos": hero_final_pos,
            }

        defense_coverage = analyzer.compute_defense_coverage(final_towers)

        victory = bool(final_outcome and final_outcome.get("victory"))
        stars = int(final_outcome.get("stars", 0)) if final_outcome else 0

        saved_map_path = ""
        if battle_map_path is not None:
            status_tag = (
                "ABORTED"
                if aborted_reason
                else (
                    (
                        f"HEROIC CLEARED ({final_macro.get('lives', 0)}hp)"
                        if level_mode == 2
                        else (
                            f"IRON CLEARED ({final_macro.get('lives', 0)}hp)"
                            if level_mode == 3
                            else f"WIN {stars}-STAR ({final_macro.get('lives', 0)}hp)"
                        )
                    )
                    if victory
                    else f"DEFEAT W{final_macro.get('wave', 0)}/{final_macro.get('wave_total', 0)}"
                )
            )
            saved = render_battle_overlay_png(
                analyzer,
                battle_map_path,
                towers_by_slot=final_towers,
                defense_coverage=defense_coverage,
                leak_breakdown=leak_breakdown,
                barrack_telemetry=barrack_telemetry,
                hero_telemetry=hero_telemetry or None,
                title_extra=status_tag,
            )
            saved_map_path = str(saved)

        return RunReport(
            level_idx=level_idx,
            level_mode=level_mode,
            level_difficulty=level_difficulty,
            victory=victory,
            stars=stars,
            lives_left=int(final_macro.get("lives", 0)),
            waves_reached=int(final_macro.get("wave", 0)),
            wave_total=int(final_macro.get("wave_total", 0)),
            duration_game_s=final_ts,
            duration_wall_s=duration_wall,
            time_scale=self.time_scale,
            max_idle_gold=max_idle_gold,
            avg_gold=(sum(gold_samples) / len(gold_samples)) if gold_samples else 0.0,
            leaks=leaks,
            leak_breakdown=leak_breakdown,
            power_telemetry=power_telemetry,
            barrack_telemetry=barrack_telemetry,
            combat_stats=combat_stats,
            gold_idle_streaks=gold_idle_streaks,
            stall_events=stall_events,
            defense_coverage=defense_coverage,
            battle_map_path=saved_map_path,
            final_towers=final_towers,
            upgrades=dict(analyzer.upgrades),
            has_hero=has_hero,
            hero_telemetry=hero_telemetry,
            loadout_applied=loadout_applied,
            fire_rain_casts=fire_rain_casts,
            reinforcement_casts=reinforcement_casts,
            leak_forensics=sorted(
                leak_forensics,
                key=lambda r: (float(r.get("leak_time", 0.0) or 0.0), int(r.get("enemy_id", 0) or 0)),
            ),
            economy_ledger=economy_ledger,
            wave_snapshots=wave_snapshots,
            time_slice_snapshots=time_slice_snapshots,
            locked_hero=bool(static_summary.get("locked_hero", False)),
            max_upgrade_level=int(static_summary.get("max_upgrade_level", 5)),
            locked_towers=list(static_summary.get("locked_towers", [])),
            encountered_enemies=encountered_enemies,
            build_timeline=build_timeline,
            action_summary={
                "total": len(api.action_log),
                "ok": ok_count,
                "failed": len(api.action_log) - ok_count,
                "by_action": by_action,
                "failed_by_code": failed_by_code,
                "failed_details": failed_details,
            },
            action_log=api.action_log,
            runtime_errors=runtime_errors,
            aborted_reason=aborted_reason,
        )
