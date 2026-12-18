"""Example general strategy for Kingdom Rush Origins (KR3).

Demonstrates the multi-version strategy surface using only semantic
``static_map`` / ``snapshot`` data and the :class:`ActionAPI` (no pixel
coordinates, no engine internals):

  python -u scripts/run_strategy.py strategies/kr3_example.py --game kr3 \
      --level 2 --diff 2 --speed 8 --stage-budget

Shows: ``get_loadout(meta_state)``, ``build_tower`` (incl. the KR3
``artillery`` alias), ``upgrade_tower``, ``auto_rally_barracks``,
``micro_hero``, ``cast_offensive_power_on_cluster`` (auto-picks KR3
``lightning``), ``spawn_reinforcements`` and ``cast_hero_spell_on_cluster``.
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy
from strategies.common import TacticalMicro

# KR3 level-1 construction costs from docs/kr3_runtime_metadata.md.
_KR3_BUILD_COST: dict[str, int] = {
    "archer": 70,
    "barrack": 90,
    "mage": 100,
    "artillery": 125,
    "rock_thrower": 125,
    "druid": 125,
}


class KR3ExampleStrategy(BaseStrategy):
    def __init__(self) -> None:
        self.micro = TacticalMicro()
        self.slot_info: dict[str, dict[str, Any]] = {}
        self.priority_slots: list[str] = []
        self.upgrade_order: list[str] = []
        self.custom_rallies: dict[str, tuple[int, float]] = {}
        self.opening: list[tuple[str, str]] = []
        self._last_offense_ts = -10.0
        self._last_hero_spell_ts = -10.0
        self._last_reinforce_ts = -10.0

    # ------------------------------------------------------------------
    # Pre-level loadout: stays inside the stars/unlocked_heroes budget.
    # ------------------------------------------------------------------
    def get_loadout(self, meta_state: dict[str, Any]) -> dict[str, Any] | None:
        stars = int(meta_state.get("total_stars", 0) or 0)
        unlocked = set(meta_state.get("unlocked_heroes") or [])
        # Cheapest broadly-useful tracks first: thunder L1 (2*) then archers L1 (1*).
        plan = [
            ("thunder", 1, 2),
            ("archers", 1, 1),
            ("mages", 1, 1),
            ("rocks", 1, 1),
            ("barracks", 1, 1),
        ]
        upgrades: dict[str, int] = {}
        remaining = stars
        for track, level, cost in plan:
            if remaining >= cost:
                upgrades[track] = level
                remaining -= cost
        loadout: dict[str, Any] = {}
        if upgrades:
            loadout["upgrades"] = upgrades
        for hero in ("hero_arivan", "hero_elves_archer"):
            if hero in unlocked:
                loadout["hero"] = hero
                break
        return loadout or None

    # ------------------------------------------------------------------
    # Static map reconnaissance
    # ------------------------------------------------------------------
    def on_start(self, static_map: dict[str, Any]) -> None:
        self.micro.reset()
        self._last_offense_ts = -10.0
        self._last_hero_spell_ts = -10.0
        self._last_reinforce_ts = -10.0
        slots = list(static_map.get("slots", []))
        self.slot_info = {s["slot_id"]: s for s in slots}
        top = [str(k["slot_id"]) for k in static_map.get("top_kill_zone_slots", [])]
        all_ids = [str(s["slot_id"]) for s in slots]

        # Buildable slots: skip pre-built special towers and blocked holders.
        buildable: list[str] = []
        for sid in top + all_ids:
            if sid in buildable:
                continue
            info = self.slot_info.get(sid) or {}
            if info.get("prebuilt") or info.get("blocked"):
                continue
            buildable.append(sid)
        self.priority_slots = buildable

        # Upgrade order includes pre-built towers (e.g. the starting barrack).
        upgrade_order: list[str] = []
        for sid in top + all_ids:
            if sid in upgrade_order:
                continue
            info = self.slot_info.get(sid) or {}
            if info.get("blocked"):
                continue
            upgrade_order.append(sid)
        self.upgrade_order = upgrade_order

        # Opening blueprint: infantry core -> anti-air -> magic -> splash -> more.
        opening_types = ["barrack", "archer", "mage", "artillery", "archer", "mage"]
        self.opening = list(zip(self.priority_slots, opening_types))

        # Barrack rally target: stay inside coverage_rally (smaller than std range).
        self.custom_rallies = {}
        for s in slots:
            cov = s.get("coverage_rally") or []
            if not cov:
                continue
            best = max(cov, key=lambda p: float(p["end_pct"]) - float(p["start_pct"]))
            lo, hi = float(best["start_pct"]), float(best["end_pct"])
            pct = max(10.0, min(88.0, lo + (hi - lo) * 0.6))
            self.custom_rallies[str(s["slot_id"])] = (int(best["path_id"]), pct)

    # ------------------------------------------------------------------
    # Per-tick policy
    # ------------------------------------------------------------------
    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        self.micro.observe(snapshot)
        macro = snapshot["macro"]
        gold = int(macro.get("gold", 0))
        towers = {str(t["slot_id"]): t for t in snapshot.get("towers", [])}
        empty = set(snapshot.get("empty_slots", []))

        # 1) Build the opening blueprint on the highest-value empty slots.
        for sid, ttype in self.opening:
            if sid not in empty:
                continue
            cost = _KR3_BUILD_COST.get(ttype, 100)
            if gold >= cost and api.build_tower(sid, ttype).ok:
                return
            break  # save for this slot instead of skipping ahead

        # 2) Upgrade existing towers (cheapest affordable first; includes prebuilt).
        candidates: list[tuple[int, int, str, dict[str, Any]]] = []
        for order_idx, sid in enumerate(self.upgrade_order):
            t = towers.get(sid)
            if not t or t.get("is_building"):
                continue
            for u in t.get("upgrades", []):
                if u.get("action") in ("upgrade", "upgrade_power") and u.get("affordable"):
                    candidates.append((int(u.get("price", 0)), order_idx, sid, u))
        if candidates:
            candidates.sort(key=lambda c: (c[0], c[1]))
            _, _, sid, u = candidates[0]
            if api.upgrade_tower(sid, u.get("target")).ok:
                return

        # 3) Spend spare gold on extra kill-zone towers once the opening is built.
        opening_slots = {sid for sid, _ in self.opening}
        opened_all = all(sid in towers for sid, _ in self.opening)
        if opened_all:
            extra_types = ["archer", "artillery", "mage"]
            for idx, sid in enumerate(self.priority_slots):
                if sid in opening_slots or sid not in empty:
                    continue
                ttype = extra_types[idx % len(extra_types)]
                cost = _KR3_BUILD_COST[ttype]
                if gold >= cost and api.build_tower(sid, ttype).ok:
                    return
                break

        # 4) Micro: barrack rally points + role-aware hero movement.
        self.micro.auto_rally_barracks(
            self.slot_info, towers, api, custom_rallies=self.custom_rallies
        )
        self.micro.micro_hero(snapshot, api)

        # 5) Powers: reinforcements, offensive spell, hero ultimate.
        self._use_reinforcements(snapshot, api)
        self._use_offensive_power(snapshot, api)
        self._use_hero_spell(snapshot, api)

        # 6) Wave pacing. Reaching here means no economy action was
        #    affordable this tick, so starting/advancing is safe.
        self.micro.pace_waves(snapshot, api, wave0_ready=True)

    # ------------------------------------------------------------------
    # Power helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _powers(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {str(p["id"]): p for p in snapshot.get("powers", [])}

    @staticmethod
    def _pick_cluster(snapshot: dict[str, Any]) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        best_score = 0.0
        for c in snapshot.get("enemy_clusters", []):
            count = int(c.get("count", 0))
            hp = float(c.get("total_hp", 0.0))
            prog = float(c.get("avg_progress_pct", 0.0))
            tags = set(c.get("tags") or [])
            urgent = prog >= 68.0 and (hp >= 60.0 or count >= 2)
            dense = prog >= 18.0 and (count >= 4 or hp >= 280.0 or "BOSS" in tags)
            if not (urgent or dense):
                continue
            score = (
                hp
                + 45.0 * count
                + (250.0 if urgent else 0.0)
                + (400.0 if "BOSS" in tags else 0.0)
                + prog
            )
            if score > best_score:
                best_score, best = score, c
        return best

    def _use_reinforcements(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        powers = self._powers(snapshot)
        if not powers.get("reinforcements", {}).get("ready"):
            return
        tick_ts = float(snapshot["macro"].get("tick_ts", 0.0))
        if tick_ts - self._last_reinforce_ts < 1.0:
            return
        target: tuple[int, float] | None = None
        # First intercept a foremost unblocked ground threat.
        for th in snapshot.get("high_threats", []):
            if not th.get("blocked") and "FLYING" not in (th.get("tags") or []):
                target = (
                    int(th["path_id"]),
                    max(10.0, min(88.0, float(th["progress_pct"]) + 3.0)),
                )
                break
        # Otherwise block the front-most ground cluster slightly ahead of it.
        if target is None:
            for c in snapshot.get("enemy_clusters", []):
                if "FLYING" in (c.get("tags") or []):
                    continue
                target = (
                    int(c["path_id"]),
                    max(10.0, min(88.0, float(c["avg_progress_pct"]) + 3.0)),
                )
                break
        if target is None:
            return
        self._last_reinforce_ts = tick_ts
        api.spawn_reinforcements(target[0], target[1])

    def _use_offensive_power(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        powers = self._powers(snapshot)
        ready_id = next(
            (pid for pid in ("lightning", "fire_rain") if powers.get(pid, {}).get("ready")),
            None,
        )
        if ready_id is None:
            return
        best = self._pick_cluster(snapshot)
        if best is None:
            return
        tick_ts = float(snapshot["macro"].get("tick_ts", 0.0))
        if tick_ts - self._last_offense_ts < 2.0:
            return
        self._last_offense_ts = tick_ts
        api.cast_offensive_power_on_cluster(best, lead_pct=3.0)

    def _use_hero_spell(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        hero = snapshot.get("hero")
        skill = (hero or {}).get("active_skill") or {}
        powers = self._powers(snapshot)
        hero_power = powers.get("hero_spell") or {}
        if not hero or not skill.get("ready", hero_power.get("ready", False)):
            return
        best = self._pick_cluster(snapshot)
        if best is None:
            return
        tick_ts = float(snapshot["macro"].get("tick_ts", 0.0))
        if tick_ts - self._last_hero_spell_ts < 2.0:
            return
        self._last_hero_spell_ts = tick_ts
        api.cast_hero_spell_on_cluster(best, lead_pct=2.0)
