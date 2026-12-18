"""Reusable tactical primitives shared across per-level Kingdom Rush strategies.

Each level should have its own tailored strategy file (e.g. strategies/level04.py)
that defines level-specific tower blueprints, chokepoints, and upgrade priorities,
while reusing these common micro-management & helper utilities.
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI


def tower_family(tower: dict[str, Any]) -> str:
    """Normalize a tower dict's type/template into archer|barrack|mage|artillery."""
    tt = str(tower.get("type") or tower.get("template") or "")
    if tt in ("engineer", "artillery", "bfg", "tesla") or "engineer" in tt:
        return "artillery"
    if tt in ("mage", "arcane", "sorcerer") or "mage" in tt:
        return "mage"
    if tt in ("barrack", "paladin", "barbarian") or "barrack" in tt:
        return "barrack"
    return "archer"


def base_tower_cost(ttype: str) -> int:
    return {"archer": 70, "barrack": 70, "mage": 100, "artillery": 125}.get(ttype, 100)


class TacticalMicro:
    """Stateful micro-management helper (powers, hero, stalemate detection, wave pacing)."""

    def __init__(self) -> None:
        self.last_enemy_cnt: int = -1
        self.last_enemy_change_ts: float = 0.0
        self.rallied_barracks: set[str] = set()
        self.last_hero_move_ts: float = -10.0
        self.last_hero_target: tuple[int, float] | None = None
        self.hero_retreating: bool = False

    def reset(self) -> None:
        self.last_enemy_cnt = -1
        self.last_enemy_change_ts = 0.0
        self.rallied_barracks.clear()
        self.last_hero_move_ts = -10.0
        self.last_hero_target = None
        self.hero_retreating = False

    def observe(self, snapshot: dict[str, Any]) -> None:
        """Call once per step to track enemy-count stagnation (e.g. self-healing shamans)."""
        macro = snapshot["macro"]
        active = int(macro.get("active_enemies", 0))
        tick_ts = float(macro.get("tick_ts", 0.0))
        if active != self.last_enemy_cnt:
            self.last_enemy_cnt = active
            self.last_enemy_change_ts = tick_ts

    def is_stalled(self, snapshot: dict[str, Any], threshold_s: float = 22.0) -> bool:
        macro = snapshot["macro"]
        if int(macro.get("active_enemies", 0)) <= 0:
            return False
        return (float(macro.get("tick_ts", 0.0)) - self.last_enemy_change_ts) >= threshold_s

    def auto_rally_barracks(
        self,
        slot_info: dict[str, dict[str, Any]],
        towers: dict[str, dict[str, Any]],
        api: ActionAPI,
        custom_rallies: dict[str, tuple[int, float]] | None = None,
    ) -> bool:
        """Set initial rally points for newly built barracks (custom override or coverage sweet spot)."""
        for sid, t in towers.items():
            if tower_family(t) != "barrack" or t.get("is_building") or sid in self.rallied_barracks:
                continue
            self.rallied_barracks.add(sid)
            if custom_rallies and sid in custom_rallies:
                pid, pct = custom_rallies[sid]
                if api.set_rally_point(sid, pid, pct).ok:
                    return True
                continue
            meta = slot_info.get(sid)
            cov = meta.get("coverage_std", []) if meta else []
            if not cov:
                continue
            best_p = max(cov, key=lambda p: float(p["end_pct"]) - float(p["start_pct"]))
            lo, hi = float(best_p["start_pct"]), float(best_p["end_pct"])
            target_pct = max(10.0, min(88.0, lo + (hi - lo) * 0.6))
            if api.set_rally_point(sid, int(best_p["path_id"]), target_pct).ok:
                return True
        return False

    def use_powers(
        self,
        snapshot: dict[str, Any],
        api: ActionAPI,
        *,
        urgent_progress_pct: float = 72.0,
        dense_count: int = 4,
        dense_hp: float = 260.0,
        stall_s: float = 22.0,
    ) -> None:
        """Smart Reinforcements (intercept unblocked ground threats) + Fire Rain (urgent/dense/stall)."""
        powers = {p["id"]: p for p in snapshot.get("powers", [])}
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])

        # 1. Reinforcements: prioritize foremost unblocked ground threat
        if powers.get("reinforcements", {}).get("ready"):
            target_path = None
            target_pct = None
            for th in threats:
                if not th.get("blocked") and "FLYING" not in th.get("tags", []):
                    target_path = int(th["path_id"])
                    target_pct = max(10.0, min(88.0, float(th["progress_pct"]) + 3.0))
                    break
            if target_path is None and clusters:
                front = clusters[0]
                target_path = int(front["path_id"])
                target_pct = max(10.0, min(88.0, float(front["avg_progress_pct"]) + 3.0))
            if target_path is not None and target_pct is not None:
                api.spawn_reinforcements(target_path, target_pct)

        # 2. Fire Rain: high-value clusters, urgent leaks, or stalemate breaker
        if powers.get("fire_rain", {}).get("ready") and clusters:
            stalled = self.is_stalled(snapshot, threshold_s=stall_s)
            best_cluster = None
            best_score = 0.0
            for c in clusters:
                prog = float(c["avg_progress_pct"])
                count = int(c["count"])
                total_hp = float(c["total_hp"])
                tags = set(c.get("tags", []))

                urgent = prog >= urgent_progress_pct and (total_hp >= 80.0 or count >= 2)
                dense = prog >= 20.0 and (count >= dense_count or total_hp >= dense_hp or "BOSS" in tags)
                if not (urgent or dense or stalled):
                    continue

                val = (
                    total_hp
                    + count * 40.0
                    + (250.0 if urgent else 0.0)
                    + (300.0 if "BOSS" in tags else 0.0)
                )
                if val > best_score:
                    best_score = val
                    best_cluster = c

            if best_cluster is not None:
                api.cast_fire_rain_on_cluster(best_cluster, lead_pct=3.0)

    def micro_hero(
        self,
        snapshot: dict[str, Any],
        api: ActionAPI,
        *,
        anchor: tuple[int, float] | None = None,
    ) -> None:
        """Role-aware hero micro: anti-air / unblocked interception, kiting, and low-HP retreat."""
        hero = snapshot.get("hero")
        if not hero or hero.get("dead"):
            self.hero_retreating = False
            return

        tick_ts = float(snapshot["macro"].get("tick_ts", 0.0))
        if tick_ts - self.last_hero_move_ts < 1.2:
            return

        hp_pct = float(hero.get("hp_pct", 100.0))
        is_ranged = bool(hero.get("is_ranged", False))
        can_hit_flying = bool(hero.get("can_hit_flying", False))
        retreat_enter = 45.0 if is_ranged else 28.0
        retreat_exit = 80.0 if is_ranged else 68.0

        if hp_pct <= retreat_enter:
            self.hero_retreating = True
        elif hp_pct >= retreat_exit:
            self.hero_retreating = False

        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])

        target_path: int | None = None
        target_pct: float | None = None

        # 1. Anti-air heroes prioritize foremost flying threats
        if can_hit_flying:
            for th in threats:
                if "FLYING" in th.get("tags", []):
                    target_path = int(th["path_id"])
                    target_pct = float(th["progress_pct"])
                    break

        # 2. Unblocked ground high threats
        if target_path is None:
            for th in threats:
                if "FLYING" not in th.get("tags", []) and not th.get("blocked"):
                    target_path = int(th["path_id"])
                    target_pct = float(th["progress_pct"])
                    break

        # 3. Any ground high threat -> foremost cluster -> optional anchor
        if target_path is None:
            for th in threats:
                if "FLYING" not in th.get("tags", []):
                    target_path = int(th["path_id"])
                    target_pct = float(th["progress_pct"])
                    break
        if target_path is None and clusters:
            for cl in clusters:
                if can_hit_flying or "FLYING" not in cl.get("tags", []):
                    target_path = int(cl["path_id"])
                    target_pct = float(cl["avg_progress_pct"])
                    break
        if target_path is None:
            if anchor is not None:
                target_path, target_pct = int(anchor[0]), float(anchor[1])
            else:
                return

        if self.hero_retreating:
            # Pull back safely toward exit/behind front line to regenerate HP out of combat
            dest_pct = max(8.0, min(88.0, target_pct + 18.0))
            if dest_pct > 86.0:
                dest_pct = max(8.0, target_pct - 20.0)
        elif is_ranged:
            # Stay slightly behind the front line to shoot without taking melee hits
            dest_pct = max(10.0, min(88.0, target_pct + 8.0))
        else:
            # Melee tank/bruiser engages slightly ahead of target to intercept
            dest_pct = max(10.0, min(88.0, target_pct + 1.5))

        cur_path = int(hero.get("path_id", target_path))
        cur_pct = float(hero.get("progress_pct", dest_pct))
        last_t = self.last_hero_target
        if (
            not self.hero_retreating
            and cur_path == target_path
            and abs(cur_pct - dest_pct) < 8.5
            and (last_t is not None and last_t[0] == target_path and abs(last_t[1] - dest_pct) < 7.0)
        ):
            return

        res = api.move_hero(target_path, dest_pct)
        if res.ok:
            self.last_hero_move_ts = tick_ts
            self.last_hero_target = (target_path, dest_pct)

    def pace_waves(
        self,
        snapshot: dict[str, Any],
        api: ActionAPI,
        *,
        wave0_ready: bool,
        allow_early_call: bool = True,
    ) -> None:
        macro = snapshot["macro"]
        if not macro.get("can_call_next_wave"):
            return
        if int(macro["wave"]) == 0:
            if wave0_ready:
                api.call_next_wave()
        elif int(macro["active_enemies"]) == 0:
            api.call_next_wave()
        elif allow_early_call and int(macro["active_enemies"]) <= 1 and int(macro["lives"]) >= 18:
            threats = snapshot.get("high_threats", [])
            if not threats or float(threats[0]["progress_pct"]) < 50.0:
                api.call_next_wave()
