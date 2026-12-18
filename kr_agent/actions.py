"""Version-agnostic Semantic Action Layer (ActionAPI).

Translates high-level strategy calls (slot_id, tower categories, path_id +
progress_pct) into low-level GameAdapter calls, with uniform ActionResult codes
and automatic telemetry recording for post-mortem RunReports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .adapter import GameAdapter
from .observation import StaticMapAnalyzer

# Generic tower category aliases -> candidate substrings for matching slot upgrades
_CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "archer": ("archer", "tower_build_archer"),
    "barrack": ("barrack", "barracks", "tower_build_barrack"),
    "barracks": ("barrack", "barracks", "tower_build_barrack"),
    "mage": ("mage", "tower_build_mage"),
    # KR1: engineer/artillery/bfg/tesla; KR3: rock_thrower / druid / entwood.
    "artillery": (
        "engineer", "artillery", "bombard", "tower_build_engineer",
        "rock_thrower", "druid", "entwood", "tower_build_rock_thrower",
    ),
    "engineer": (
        "engineer", "artillery", "bombard", "tower_build_engineer",
        "rock_thrower", "druid", "entwood", "tower_build_rock_thrower",
    ),
    "rock_thrower": (
        "rock_thrower", "tower_build_rock_thrower", "druid", "artillery", "engineer",
    ),
    "druid": (
        "rock_thrower", "tower_build_rock_thrower", "druid", "artillery", "engineer",
    ),
    "artillery_rock": ("rock_thrower", "tower_build_rock_thrower", "druid"),
}

# Offensive global spells exposed by adapters across versions.
_OFFENSIVE_POWER_IDS: tuple[str, ...] = ("fire_rain", "lightning")


@dataclass
class ActionResult:
    ok: bool
    code: str
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> ActionResult:
        ok = bool(raw.get("ok", False))
        code = str(raw.get("code", "OK" if ok else "ERROR"))
        msg = str(raw.get("message", ""))
        extra = {k: v for k, v in raw.items() if k not in ("ok", "code", "message")}
        return cls(ok=ok, code=code, message=msg, data=extra)


class ActionAPI:
    """High-level semantic action facade exposed to Strategy scripts."""

    def __init__(self, adapter: GameAdapter, static_map: StaticMapAnalyzer) -> None:
        self._adapter = adapter
        self._static_map = static_map
        self._latest_raw_state: dict[str, Any] | None = None
        self.action_log: list[dict[str, Any]] = []

    def bind_raw_state(self, raw_state: dict[str, Any]) -> None:
        """Called by Runner each step so category/auto-upgrade resolution uses fresh data."""
        self._latest_raw_state = raw_state

    def _record(self, action: str, args: dict[str, Any], res: ActionResult) -> ActionResult:
        macro = (self._latest_raw_state or {}).get("macro", {})
        self.action_log.append({
            "tick_ts": macro.get("tick_ts", 0.0),
            "wave": macro.get("wave", 0),
            "action": action,
            "args": args,
            "ok": res.ok,
            "code": res.code,
            "message": res.message,
        })
        return res

    @staticmethod
    def _cluster_lead(cluster: dict[str, Any], lead_pct: float) -> float:
        """Reduce the movement lead when most targets are blocked by soldiers."""
        blocked_ratio = float(cluster.get("blocked_count", 0)) / max(1, int(cluster.get("count", 1)))
        return float(lead_pct) * (1.0 - 0.8 * blocked_ratio)

    def _select_offensive_power(self) -> str:
        """Pick the offensive global spell present in the latest raw state.

        KR1 exposes ``fire_rain``; KR3 exposes ``lightning`` (with
        ``fire_rain`` kept as an adapter alias).  When both are present, a
        ready one wins; otherwise canonical order is preserved.
        """
        powers = list((self._latest_raw_state or {}).get("powers", []) or [])
        present = {
            str(p.get("id", "")): p
            for p in powers
            if str(p.get("id", "")) in _OFFENSIVE_POWER_IDS
        }
        if not present:
            return "fire_rain"
        for pid in _OFFENSIVE_POWER_IDS:
            if pid in present and bool(present[pid].get("ready")):
                return pid
        for pid in _OFFENSIVE_POWER_IDS:
            if pid in present:
                return pid
        return "fire_rain"

    def _find_slot_upgrades(self, slot_id: str) -> list[dict[str, Any]]:
        if not self._latest_raw_state:
            self._latest_raw_state = self._adapter.get_raw_state()
        sid = str(slot_id)
        for t in self._latest_raw_state.get("towers", []):
            if str(t.get("slot_id")) == sid:
                return list(t.get("upgrade_options", []))
        return []

    def _resolve_target(self, slot_id: str, target: str | None) -> str | None:
        options = self._find_slot_upgrades(slot_id)
        if not options:
            return target

        # If target is omitted, auto-pick when there is a single linear tower upgrade
        if target is None:
            tower_ups = [o for o in options if o.get("action") in ("upgrade", "unblock")]
            if len(tower_ups) == 1:
                return str(tower_ups[0]["action_arg"])
            return None

        t_lower = str(target).strip().lower()

        # 1. Exact match on action_arg or result_template
        for o in options:
            if str(o.get("action_arg", "")).lower() == t_lower or str(o.get("result_template", "")).lower() == t_lower:
                return str(o["action_arg"])

        # 2. Category alias match (archer / barrack / mage / artillery)
        aliases = _CATEGORY_ALIASES.get(t_lower, (t_lower,))
        for alias in aliases:
            for o in options:
                arg_l = str(o.get("action_arg", "")).lower()
                res_l = str(o.get("result_template", "")).lower()
                if alias in arg_l or alias in res_l:
                    return str(o["action_arg"])

        return str(target)

    # ---- High-Level Semantic Actions ----

    def build_tower(self, slot_id: str | int, tower_type: str) -> ActionResult:
        """Build a base tower on an empty slot (e.g. 'archer', 'barrack', 'mage', 'artillery')."""
        sid = str(slot_id)
        resolved = self._resolve_target(sid, tower_type)
        if not resolved:
            return self._record(
                "build_tower",
                {"slot_id": sid, "tower_type": tower_type},
                ActionResult(False, "INVALID_TARGET", f"Could not resolve tower_type '{tower_type}' on slot {sid}"),
            )
        raw = self._adapter.act_build_or_upgrade(sid, resolved)
        return self._record("build_tower", {"slot_id": sid, "tower_type": tower_type, "resolved": resolved}, ActionResult.from_raw(raw))

    def upgrade_tower(self, slot_id: str | int, target: str | None = None) -> ActionResult:
        """Upgrade a tower (auto-picks Lv1->Lv2->Lv3 if target is None, or specify specialization/skill)."""
        sid = str(slot_id)
        resolved = self._resolve_target(sid, target)
        if not resolved:
            return self._record(
                "upgrade_tower",
                {"slot_id": sid, "target": target},
                ActionResult(False, "INVALID_TARGET", f"Ambiguous or unavailable upgrade on slot {sid} (target={target})"),
            )
        raw = self._adapter.act_build_or_upgrade(sid, resolved)
        return self._record("upgrade_tower", {"slot_id": sid, "target": target, "resolved": resolved}, ActionResult.from_raw(raw))

    def sell_tower(self, slot_id: str | int) -> ActionResult:
        sid = str(slot_id)
        raw = self._adapter.act_sell_tower(sid)
        return self._record("sell_tower", {"slot_id": sid}, ActionResult.from_raw(raw))

    def set_rally_point(self, slot_id: str | int, path_id: int, progress_pct: float) -> ActionResult:
        sid = str(slot_id)
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), float(progress_pct))
        except ValueError as exc:
            return self._record(
                "set_rally_point",
                {"slot_id": sid, "path_id": path_id, "progress_pct": progress_pct},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_set_rally_point(sid, wx, wy)
        return self._record(
            "set_rally_point",
            {"slot_id": sid, "path_id": path_id, "progress_pct": round(float(progress_pct), 1)},
            ActionResult.from_raw(raw),
        )

    def cast_fire_rain(self, path_id: int, progress_pct: float, lead_pct: float = 0.0) -> ActionResult:
        target_pct = max(5.0, min(89.5, float(progress_pct) + float(lead_pct)))
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), target_pct)
        except ValueError as exc:
            return self._record(
                "cast_fire_rain",
                {"path_id": path_id, "progress_pct": progress_pct, "lead_pct": lead_pct},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_cast_power("fire_rain", wx, wy)
        return self._record(
            "cast_fire_rain",
            {"path_id": path_id, "progress_pct": round(target_pct, 1)},
            ActionResult.from_raw(raw),
        )

    def cast_fire_rain_on_cluster(self, cluster: dict[str, Any], lead_pct: float = 3.5) -> ActionResult:
        """Convenience helper: target an enemy cluster with automatic movement lead offset."""
        # Reduce lead offset if most enemies in the cluster are stalled by soldiers
        effective_lead = self._cluster_lead(cluster, lead_pct)
        return self.cast_fire_rain(
            int(cluster["path_id"]),
            float(cluster["avg_progress_pct"]),
            lead_pct=effective_lead,
        )

    def cast_offensive_power(
        self, path_id: int, progress_pct: float, lead_pct: float = 0.0
    ) -> ActionResult:
        """Cast the current game's offensive global spell (KR1 fire_rain / KR3 lightning).

        The spell id is resolved from the latest snapshot's ``powers`` list so
        strategies do not have to hardcode the game version.
        """
        target_pct = max(5.0, min(89.5, float(progress_pct) + float(lead_pct)))
        power_id = self._select_offensive_power()
        args = {
            "path_id": path_id,
            "progress_pct": round(target_pct, 1),
            "power_id": power_id,
        }
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), target_pct)
        except ValueError as exc:
            return self._record(
                "cast_offensive_power",
                {"path_id": path_id, "progress_pct": progress_pct, "lead_pct": lead_pct, "power_id": power_id},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_cast_power(power_id, wx, wy)
        return self._record("cast_offensive_power", args, ActionResult.from_raw(raw))

    def cast_offensive_power_on_cluster(
        self, cluster: dict[str, Any], lead_pct: float = 3.5
    ) -> ActionResult:
        """Cast the offensive global spell on a snapshot enemy cluster."""
        return self.cast_offensive_power(
            int(cluster["path_id"]),
            float(cluster["avg_progress_pct"]),
            lead_pct=self._cluster_lead(cluster, lead_pct),
        )

    def cast_hero_spell(self, path_id: int, progress_pct: float, lead_pct: float = 0.0) -> ActionResult:
        """Cast the selected hero's ultimate via the generic ``hero_spell`` power (KR3)."""
        target_pct = max(5.0, min(89.5, float(progress_pct) + float(lead_pct)))
        args = {
            "path_id": path_id,
            "progress_pct": round(target_pct, 1),
            "power_id": "hero_spell",
        }
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), target_pct)
        except ValueError as exc:
            return self._record(
                "cast_hero_spell",
                {"path_id": path_id, "progress_pct": progress_pct, "lead_pct": lead_pct, "power_id": "hero_spell"},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_cast_power("hero_spell", wx, wy)
        return self._record("cast_hero_spell", args, ActionResult.from_raw(raw))

    def cast_hero_spell_on_cluster(
        self, cluster: dict[str, Any], lead_pct: float = 3.5
    ) -> ActionResult:
        """Cast the hero's ultimate on a snapshot enemy cluster."""
        return self.cast_hero_spell(
            int(cluster["path_id"]),
            float(cluster["avg_progress_pct"]),
            lead_pct=self._cluster_lead(cluster, lead_pct),
        )

    def spawn_reinforcements(self, path_id: int, progress_pct: float) -> ActionResult:
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), float(progress_pct))
        except ValueError as exc:
            return self._record(
                "spawn_reinforcements",
                {"path_id": path_id, "progress_pct": progress_pct},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_cast_power("reinforcements", wx, wy)
        return self._record(
            "spawn_reinforcements",
            {"path_id": path_id, "progress_pct": round(float(progress_pct), 1)},
            ActionResult.from_raw(raw),
        )

    def move_hero(self, path_id: int, progress_pct: float) -> ActionResult:
        try:
            wx, wy = self._static_map.progress_to_world(int(path_id), float(progress_pct))
        except ValueError as exc:
            return self._record(
                "move_hero",
                {"path_id": path_id, "progress_pct": progress_pct},
                ActionResult(False, "INVALID_POS", str(exc)),
            )
        raw = self._adapter.act_move_hero(wx, wy)
        return self._record(
            "move_hero",
            {"path_id": path_id, "progress_pct": round(float(progress_pct), 1)},
            ActionResult.from_raw(raw),
        )

    def call_next_wave(self) -> ActionResult:
        raw = self._adapter.act_call_next_wave()
        return self._record("call_next_wave", {}, ActionResult.from_raw(raw))
