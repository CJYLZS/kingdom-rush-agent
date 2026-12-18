"""Example version-agnostic general strategy for Kingdom Rush.

Uses only StaticMapSummary, BattleSnapshot, and ActionAPI (no hardcoded coords).
Run with:
  python scripts/run_strategy.py strategies/example_general.py --level 1 --speed 6
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy


_BUILD_LOCK_TEMPLATES: dict[str, tuple[str, ...]] = {
    "archer": ("tower_build_archer", "tower_archer_1"),
    "barrack": ("tower_build_barrack", "tower_barrack_1"),
    "mage": ("tower_build_mage", "tower_mage_1"),
    "artillery": (
        "tower_build_engineer",
        "tower_build_artillery",
        "tower_build_rock_thrower",
        "tower_engineer_1",
    ),
}


def _build_type_locked(static_map: dict[str, Any], tower_type: str) -> bool:
    """True when the level forbids building this tower family (e.g. Iron locks)."""
    locked = {str(x) for x in (static_map.get("locked_towers") or [])}
    return any(t in locked for t in _BUILD_LOCK_TEMPLATES.get(tower_type, ()))


class ExampleGeneralStrategy(BaseStrategy):
    def __init__(self) -> None:
        self.priority_slots: list[str] = []

    def on_start(self, static_map: dict[str, Any]) -> None:
        # Order slots by precomputed Kill Zone score (coverage + crossfire neighbors)
        top = [s["slot_id"] for s in static_map.get("top_kill_zone_slots", [])]
        rest = [s["slot_id"] for s in static_map.get("slots", []) if s["slot_id"] not in top]
        self.priority_slots = top + rest

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        macro = snapshot["macro"]
        gold = macro["gold"]
        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 1. Core kill-zone opening: barrack + archer + mage + artillery + archer
        opening = [
            ("barrack", 70),
            ("archer", 70),
            ("mage", 100),
            ("artillery", 125),
            ("archer", 70),
        ]
        for idx, (ttype, cost) in enumerate(opening):
            if idx >= len(self.priority_slots):
                break
            # Respect mode restrictions (e.g. Iron locks archer/mage builds):
            # never keep retrying a forbidden tower while waiting for gold.
            if _build_type_locked(static_map, ttype):
                continue
            sid = self.priority_slots[idx]
            if sid in empty:
                if gold >= cost:
                    if api.build_tower(sid, ttype).ok:
                        return
                break  # Save gold for next priority opening tower

        # 2. Upgrade existing towers in priority order whenever affordable
        for sid in self.priority_slots:
            t = towers.get(sid)
            if not t or t.get("is_building"):
                continue
            for u in t.get("upgrades", []):
                if u["action"] == "upgrade" and u["affordable"]:
                    if api.upgrade_tower(sid, u["target"]).ok:
                        return

        # 3. Active powers: reinforcements on front threat, fire rain on dense/urgent cluster
        powers = {p["id"]: p for p in snapshot["powers"]}
        clusters = snapshot["enemy_clusters"]
        if clusters:
            front = clusters[0]
            if powers.get("reinforcements", {}).get("ready"):
                api.spawn_reinforcements(front["path_id"], min(92.0, front["avg_progress_pct"] + 4.0))
            if powers.get("fire_rain", {}).get("ready") and (
                front["count"] >= 3 or front["avg_progress_pct"] >= 65.0
            ):
                api.cast_fire_rain_on_cluster(front, lead_pct=3.5)

        # 4. Hero micro: retreat if low HP, otherwise hold near the front threat
        hero = snapshot.get("hero")
        if hero and not hero.get("dead") and clusters:
            front = clusters[0]
            if hero["hp_pct"] < 30.0:
                api.move_hero(front["path_id"], max(5.0, front["avg_progress_pct"] - 15.0))
            elif abs(hero["progress_pct"] - front["avg_progress_pct"]) > 12.0:
                api.move_hero(front["path_id"], min(90.0, front["avg_progress_pct"] + 2.0))

        # 5. Wave pacing: start wave 1 once >= 2 towers are built; early-call when road is nearly clear
        if macro["can_call_next_wave"]:
            if macro["wave"] == 0 and len(towers) >= 2:
                api.call_next_wave()
            elif macro["wave"] > 0 and macro["active_enemies"] <= 1:
                api.call_next_wave()
