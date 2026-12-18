"""Improved version-agnostic general strategy (v2) for Kingdom Rush.

Refined from Level 2-4 post-mortem RunReports:
- Eliminates idle gold hoarding when tower tiers are locked by expanding to new slots.
- Builds a chokepoint kill-zone (barrack + mage + artillery + archer) covering all paths.
- Prioritizes DPS tower upgrades (mage/artillery/archer) over over-investing in barracks.
- Uses smart Fire Rain targeting (high-value/urgent clusters only) and unblocked-enemy
  Reinforcements interception, clamping path progress to [10%, 88%] to avoid INVALID_POS.
- Spends starting gold before calling Wave 1.
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy


class GeneralV2Strategy(BaseStrategy):
    def __init__(self) -> None:
        self.slot_info: dict[str, dict[str, Any]] = {}
        self.core_plan: list[tuple[str, str]] = []  # [(slot_id, tower_type), ...]
        self.expand_slots: list[str] = []
        self.rallied_barracks: set[str] = set()
        self.locked_types: set[str] = set()
        self.wave0_idle_steps: int = 0
        self.path_count: int = 1
        self.last_wave_idx: int = -1
        self.wave_start_ts: float = 0.0
        self.last_enemy_cnt: int = -1
        self.last_enemy_change_ts: float = 0.0

    # ------------------------------------------------------------------
    # Static map planning (runs once before Wave 1)
    # ------------------------------------------------------------------
    def on_start(self, static_map: dict[str, Any]) -> None:
        slots = static_map.get("slots", [])
        self.slot_info = {s["slot_id"]: s for s in slots}
        self.path_count = max(1, len(static_map.get("paths", [])))
        self.rallied_barracks.clear()
        self.locked_types.clear()
        self.wave0_idle_steps = 0
        self.last_wave_idx = -1
        self.wave_start_ts = 0.0
        self.last_enemy_cnt = -1
        self.last_enemy_change_ts = 0.0

        if not slots:
            return

        # Helper metrics per slot (using exact StaticMapSummary field: coverage_std)
        def covered_paths(s: dict[str, Any]) -> set[int]:
            return {int(p["path_id"]) for p in s.get("coverage_std", [])}

        def mid_back_score(s: dict[str, Any]) -> float:
            """Score favoring chokepoints covering multiple paths in the 45%-88% band."""
            p_list = s.get("coverage_std", [])
            if not p_list:
                return 0.0
            n_paths = len({int(p["path_id"]) for p in p_list})
            in_band = 0.0
            for p in p_list:
                lo = max(45.0, float(p["start_pct"]))
                hi = min(88.0, float(p["end_pct"]))
                if hi > lo:
                    in_band += hi - lo
            neighbors = len(s.get("neighbors", []))
            return n_paths * 45.0 + in_band * 1.4 + neighbors * 10.0 + float(s.get("total_coverage_pct", 0.0)) * 0.4

        def dps_score(s: dict[str, Any]) -> float:
            n_paths = len({int(p["path_id"]) for p in s.get("coverage_std", [])})
            return (
                n_paths * 30.0
                + float(s.get("total_coverage_pct", 0.0)) * 1.0
                + len(s.get("neighbors", [])) * 8.0
            )

        # 1. Pick primary chokepoint barrack slot
        ranked_choke = sorted(slots, key=mid_back_score, reverse=True)
        primary_barrack = ranked_choke[0]["slot_id"]
        chosen: list[tuple[str, str]] = [(primary_barrack, "barrack")]
        used = {primary_barrack}
        covered_by_barrack = set(covered_paths(ranked_choke[0]))

        # 2. Pick DPS kill-zone around primary barrack (mage + artillery + archer)
        primary_neighbors = [
            self.slot_info[nid]
            for nid in ranked_choke[0].get("neighbors", [])
            if nid in self.slot_info and nid not in used
        ]
        other_dps = [s for s in slots if s["slot_id"] not in used and s not in primary_neighbors]
        dps_candidates = sorted(primary_neighbors, key=dps_score, reverse=True) + sorted(
            other_dps, key=dps_score, reverse=True
        )

        # Core kill-zone roles: archer (cheap early DPS) -> mage (armor pierce) -> artillery (AOE) -> archer
        core_roles = ["archer", "mage", "artillery", "archer"]
        for role in core_roles:
            cand = next((s for s in dps_candidates if s["slot_id"] not in used), None)
            if cand is None:
                break
            chosen.append((cand["slot_id"], role))
            used.add(cand["slot_id"])

        # 3. If multi-path map has paths not covered by primary barrack, add a secondary barrack
        all_path_ids = {p["path_id"] for p in static_map.get("paths", [])}
        uncovered = all_path_ids - covered_by_barrack
        if uncovered:
            sec_candidates = [
                s for s in ranked_choke if s["slot_id"] not in used and (covered_paths(s) & uncovered)
            ]
            if sec_candidates:
                sec_id = sec_candidates[0]["slot_id"]
                # Insert secondary barrack early (after archer+mage) so second lane isn't naked
                chosen.insert(min(3, len(chosen)), (sec_id, "barrack"))
                used.add(sec_id)

        self.core_plan = chosen

        # Remaining slots ordered by DPS score for mid/late-game expansion
        remaining = [s for s in slots if s["slot_id"] not in used]
        remaining.sort(key=dps_score, reverse=True)
        self.expand_slots = [s["slot_id"] for s in remaining]

    # ------------------------------------------------------------------
    # Per-tick decision loop
    # ------------------------------------------------------------------
    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        macro = snapshot["macro"]
        gold = macro["gold"]
        wave = int(macro["wave"])
        tick_ts = float(macro["tick_ts"])
        active_enemies = int(macro.get("active_enemies", 0))
        if wave != self.last_wave_idx:
            self.last_wave_idx = wave
            self.wave_start_ts = tick_ts
        if active_enemies != self.last_enemy_cnt:
            self.last_enemy_cnt = active_enemies
            self.last_enemy_change_ts = tick_ts

        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 0. One-time rally tuning for newly built barracks (place rally in sweet spot of coverage)
        if self._tune_barrack_rallies(towers, api):
            return

        # 1. Tactical powers & hero micro (free actions, run every step before spending check)
        self._use_powers(snapshot, api)
        self._micro_hero(snapshot, api)

        # 2. Build core kill-zone towers first
        core_state = self._build_core(gold, empty, api)
        if core_state == "ACTED":
            self.wave0_idle_steps = 0
            return

        # 3. Upgrade & expand only after core kill-zone is complete
        if core_state == "DONE":
            can_upgrade_any_later = self._try_upgrade(gold, towers, snapshot, api)
            if can_upgrade_any_later == "ACTED":
                self.wave0_idle_steps = 0
                return

            # 4. Expand into remaining empty slots so gold never idles (especially when upgrades are locked)
            if empty and (can_upgrade_any_later == "NONE" or gold >= 165):
                if self._expand_tower(gold, towers, empty, snapshot, api):
                    self.wave0_idle_steps = 0
                    return

        # 5. Wave pacing
        if macro["can_call_next_wave"]:
            if macro["wave"] == 0:
                self.wave0_idle_steps += 1
                next_core_cost = self._next_core_cost(empty)
                if (
                    next_core_cost is None
                    or gold < next_core_cost
                    or self.wave0_idle_steps >= 2
                ):
                    api.call_next_wave()
            elif macro["active_enemies"] == 0:
                api.call_next_wave()
            elif macro["active_enemies"] <= 1 and macro["lives"] >= 18:
                # Safe early call for bonus gold only when no threat is near exit
                threats = snapshot.get("high_threats", [])
                if not threats or threats[0]["progress_pct"] < 50.0:
                    api.call_next_wave()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _base_cost(ttype: str) -> int:
        return {"archer": 70, "barrack": 70, "mage": 100, "artillery": 125}.get(ttype, 100)

    def _next_core_cost(self, empty: set[str]) -> int | None:
        for sid, ttype in self.core_plan:
            if sid in empty:
                eff = "archer" if ttype in self.locked_types else ttype
                return self._base_cost(eff)
        return None

    def _build_core(self, gold: int, empty: set[str], api: ActionAPI) -> str:
        for sid, ttype in self.core_plan:
            if sid not in empty:
                continue
            eff = "archer" if ttype in self.locked_types else ttype
            cost = self._base_cost(eff)
            if gold >= cost:
                res = api.build_tower(sid, eff)
                if res.ok:
                    return "ACTED"
                if res.code in ("LOCKED", "INVALID_TARGET"):
                    self.locked_types.add(eff)
                    if eff != "archer" and gold >= 70:
                        if api.build_tower(sid, "archer").ok:
                            return "ACTED"
            # Save gold for the next missing core tower (don't skip ahead to random slots)
            return "WAIT"
        return "DONE"

    @staticmethod
    def _tower_family(t: dict[str, Any]) -> str:
        tt = str(t.get("type") or t.get("template") or "")
        if tt in ("engineer", "artillery", "bfg", "tesla") or "engineer" in tt:
            return "artillery"
        if tt in ("mage", "arcane", "sorcerer") or "mage" in tt:
            return "mage"
        if tt in ("barrack", "paladin", "barbarian") or "barrack" in tt:
            return "barrack"
        return "archer"

    def _try_upgrade(
        self,
        gold: int,
        towers: dict[str, dict[str, Any]],
        snapshot: dict[str, Any],
        api: ActionAPI,
    ) -> str:
        """Try upgrading an existing tower. Returns 'ACTED', 'WAIT', or 'NONE'."""
        # Inspect enemy/next-wave tags to weight mage vs artillery vs archer
        need_magic, need_aoe, need_air, need_phys = self._analyze_threat_profile(snapshot)

        candidates: list[tuple[float, str, dict[str, Any]]] = []
        any_upgrade_exists = False

        for sid, t in towers.items():
            if t.get("is_building"):
                continue
            ups = [u for u in t.get("upgrades", []) if u.get("action") == "upgrade"]
            if not ups:
                continue
            any_upgrade_exists = True

            role = self._tower_family(t)
            lvl = int(t.get("level", 1))

            # Pick best branch if Lv3 -> Lv4 specialization
            chosen_u = self._pick_upgrade_branch(role, ups, need_magic, need_aoe)

            # Priority score: lower level DPS towers first, barracks Lv2 early if under pressure
            score = 100.0 - lvl * 18.0
            if role == "artillery":
                score += 24.0 + (15.0 if need_aoe else 0.0) + (10.0 if need_phys else 0.0)
            elif role == "mage":
                score += 20.0 + (18.0 if need_magic else 0.0) - (12.0 if need_phys else 0.0)
            elif role == "archer":
                score += 20.0 + (20.0 if need_air else 0.0) + (16.0 if need_phys else 0.0)
            elif role == "barrack":
                score += 12.0 if lvl == 1 else (-22.0 if lvl == 2 else -40.0)

            # Slight preference for towers on high-coverage core slots
            slot_meta = self.slot_info.get(sid, {})
            score += float(slot_meta.get("total_coverage_pct", 0.0)) * 0.15

            candidates.append((score, sid, chosen_u))

        if not any_upgrade_exists:
            return "NONE"

        candidates.sort(key=lambda x: x[0], reverse=True)

        # Upgrade the highest-priority affordable tower; don't hoard >45g waiting for an expensive upgrade
        top_score, top_sid, top_u = candidates[0]
        if top_u.get("affordable"):
            if api.upgrade_tower(top_sid, top_u["target"]).ok:
                return "ACTED"

        if int(top_u.get("price", 9999)) > gold + 45:
            for score, sid, u in candidates[1:]:
                if u.get("affordable") and score >= top_score - 28.0:
                    if api.upgrade_tower(sid, u["target"]).ok:
                        return "ACTED"

        return "WAIT"

    @staticmethod
    def _pick_upgrade_branch(
        role: str,
        ups: list[dict[str, Any]],
        need_magic: bool,
        need_aoe: bool,
    ) -> dict[str, Any]:
        if len(ups) == 1:
            return ups[0]
        # Prefer Tesla (AOE + anti-air), Rangers (fast DPS + poison), Sorcerer (armor shred + elemental), Paladin (tank)
        preferred_order = [
            "tower_tesla",
            "tower_ranger",
            "tower_sorcerer",
            "tower_paladin",
            "tower_bfg",
            "tower_arcane",
            "tower_musketeer",
            "tower_barbarian",
        ]
        if need_magic and role == "mage":
            preferred_order = ["tower_arcane", "tower_sorcerer"] + preferred_order
        if need_aoe and role == "artillery":
            preferred_order = ["tower_tesla", "tower_bfg"] + preferred_order
        for pref in preferred_order:
            for u in ups:
                if u.get("target") == pref:
                    return u
        return ups[0]

    def _expand_tower(
        self,
        gold: int,
        towers: dict[str, dict[str, Any]],
        empty: set[str],
        snapshot: dict[str, Any],
        api: ActionAPI,
    ) -> bool:
        need_magic, need_aoe, need_air, need_phys = self._analyze_threat_profile(snapshot)
        counts = {"archer": 0, "mage": 0, "artillery": 0, "barrack": 0}
        for t in towers.values():
            r = self._tower_family(t)
            if r in counts:
                counts[r] += 1

        # Decide which tower role we need most next
        if (need_air or need_phys) and counts["archer"] <= counts["mage"] + 1:
            desired = "archer"
        elif need_magic and not need_phys and counts["mage"] < counts["archer"]:
            desired = "mage"
        elif need_aoe and counts["artillery"] < max(2, len(towers) // 3):
            desired = "artillery"
        elif counts["barrack"] < min(2, self.path_count + 1):
            desired = "barrack"
        else:
            # Balanced mix: archer / artillery / mage
            order = sorted(["archer", "artillery", "mage"], key=lambda r: counts[r])
            desired = order[0]

        if desired in self.locked_types:
            desired = "archer"
        cost = self._base_cost(desired)
        if gold < cost:
            # Fallback to archer if affordable and we have plenty of empty slots
            if gold >= 70 and desired != "archer":
                desired = "archer"
            else:
                return False

        for sid in self.expand_slots:
            if sid in empty:
                res = api.build_tower(sid, desired)
                if not res.ok and res.code in ("LOCKED", "INVALID_TARGET"):
                    self.locked_types.add(desired)
                return res.ok
        return False

    def _tune_barrack_rallies(self, towers: dict[str, dict[str, Any]], api: ActionAPI) -> bool:
        for sid, t in towers.items():
            if self._tower_family(t) != "barrack" or t.get("is_building") or sid in self.rallied_barracks:
                continue
            self.rallied_barracks.add(sid)
            slot_meta = self.slot_info.get(sid)
            cov = slot_meta.get("coverage_std", []) if slot_meta else []
            if not cov:
                continue
            # Pick the path segment with the widest coverage and place rally inside its sweet spot
            best_p = max(cov, key=lambda p: float(p["end_pct"]) - float(p["start_pct"]))
            lo = float(best_p["start_pct"])
            hi = float(best_p["end_pct"])
            target_pct = max(10.0, min(88.0, lo + (hi - lo) * 0.6))
            res = api.set_rally_point(sid, int(best_p["path_id"]), target_pct)
            if res.ok:
                return True
        return False

    def _use_powers(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        powers = {p["id"]: p for p in snapshot.get("powers", [])}
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])

        # 1. Reinforcements: intercept foremost unblocked ground enemy, else densest cluster
        if powers.get("reinforcements", {}).get("ready"):
            target_path = None
            target_pct = None

            # First check high_threats for unblocked ground units
            for th in threats:
                tags = th.get("tags", [])
                if not th.get("blocked") and "FLYING" not in tags:
                    target_path = int(th["path_id"])
                    target_pct = max(10.0, min(88.0, float(th["progress_pct"]) + 3.0))
                    break

            # Otherwise fall back to foremost cluster
            if target_path is None and clusters:
                front = clusters[0]
                target_path = int(front["path_id"])
                target_pct = max(10.0, min(88.0, float(front["avg_progress_pct"]) + 3.0))

            if target_path is not None and target_pct is not None:
                api.spawn_reinforcements(target_path, target_pct)

        # 2. Fire Rain: high-value clusters, urgent leaks, OR stalemate-breaking (e.g. self-healing shaman)
        if powers.get("fire_rain", {}).get("ready") and clusters:
            tick_ts = float(snapshot["macro"]["tick_ts"])
            stalled = (
                (tick_ts - self.last_enemy_change_ts) >= 22.0
                and int(snapshot["macro"].get("active_enemies", 0)) > 0
            )
            best_cluster = None
            best_score = 0.0
            for c in clusters:
                prog = float(c["avg_progress_pct"])
                count = int(c["count"])
                total_hp = float(c["total_hp"])
                tags = set(c.get("tags", []))

                urgent = prog >= 72.0 and (total_hp >= 90.0 or count >= 2)
                dense = prog >= 22.0 and (count >= 4 or total_hp >= 280.0 or "BOSS" in tags)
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

    def _micro_hero(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        hero = snapshot.get("hero")
        if not hero or hero.get("dead"):
            return
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])

        target_path = None
        target_pct = None
        for th in threats:
            if "FLYING" not in th.get("tags", []):
                target_path = int(th["path_id"])
                target_pct = float(th["progress_pct"])
                break
        if target_path is None and clusters:
            target_path = int(clusters[0]["path_id"])
            target_pct = float(clusters[0]["avg_progress_pct"])
        if target_path is None or target_pct is None:
            return

        if float(hero["hp_pct"]) < 35.0:
            retreat_pct = max(8.0, min(88.0, target_pct - 18.0))
            api.move_hero(target_path, retreat_pct)
        elif abs(float(hero["progress_pct"]) - target_pct) > 10.0:
            engage_pct = max(10.0, min(88.0, target_pct + 2.0))
            api.move_hero(target_path, engage_pct)

    @staticmethod
    def _analyze_threat_profile(snapshot: dict[str, Any]) -> tuple[bool, bool, bool, bool]:
        need_magic = False
        need_aoe = False
        need_air = False
        need_phys = False
        total_enemies = 0

        for c in snapshot.get("enemy_clusters", []):
            total_enemies += int(c.get("count", 0))
            for tag in c.get("tags", []):
                if tag.startswith("ARMOR_") or tag == "HIGH_ARMOR":
                    need_magic = True
                if tag.startswith("MAGIC_RES_") or tag == "HIGH_MAGIC_RES":
                    need_phys = True
                if tag == "FLYING":
                    need_air = True

        nw = snapshot.get("next_wave") or {}
        if isinstance(nw, dict):
            for ent in nw.get("entrances", []):
                for enemy in ent.get("enemies", []):
                    if int(enemy.get("count", 0)) >= 8:
                        need_aoe = True
                    for tag in enemy.get("tags", []):
                        if tag.startswith("ARMOR_") or tag == "HIGH_ARMOR":
                            need_magic = True
                        if tag.startswith("MAGIC_RES_") or tag == "HIGH_MAGIC_RES":
                            need_phys = True
                        if tag == "FLYING":
                            need_air = True

        if total_enemies >= 8:
            need_aoe = True
        return need_magic, need_aoe, need_air, need_phys
