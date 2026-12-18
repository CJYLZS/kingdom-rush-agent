"""Tailored strategy for Kingdom Rush Level 5 - compliant 12-star round 2.

Recon findings from --dump-map --stage-budget:
- 12 progression stars, Gerald unlocked, two available powers.  All standard L4
  specialisations are locked, and the free s4 tower_archer_3 is a special
  pre-built tower with no upgrades.  Never target tower_ranger or another L4.
- Three lanes merge at s12/s4; s12 rallied on P3 77.5% blocks all three lanes
  inside the free s4 archer and s6 artillery kill zone.

Round-1 result: VICTORY, 2 stars, 12/20 lives (runs/20261218_162749_L05_level05).
- No leaks in W1-W6 or W10-W12.  All five wolf leaks were on P1 (W7: 1 small,
  W9: 2 normal, W13: 2 normal); the remaining three lives were P3 tiny spiders
  in W14.  s1 stayed L1 all game and no P1-specific archer was built.
- 23 failed INVALID_POS hero moves came from TacticalMicro chasing P3 below
  ~16%; the mobile tank was also frequently re-tasked away from the choke.
- Fire Rain W8 hit a 171-HP remnant for zero kills, putting it on cooldown for
  the much heavier W9 wolf wave.  W14's decisive P3 leak happened before the
  late-prioritized s6 L3 upgrade came online.

Round-2 changes, targeted at those findings:
- Keep the same compliant loadout: rain 3 + engineers 3 + mages 1 = 12 stars,
  with hero_gerald.  Only supported L1-L3 tower upgrades are targeted.
- Replace the mobile hero chase with a fixed Gerald anchor at the s12 choke,
  with a low-HP emergency retreat; this also removes all invalid P3 orders.
- Reinforcements now default to the triple-merge pocket inside all towers, so
  the two blockers plus Gerald/Knights stop fast wolves instead of running
  ahead of tower coverage.
- Reallocate the old late filler budget to P1 physical wolf defense:
  s1->L3 early, s2 Archer early and later L3, plus cheap s5 Archer support.
  Get s6->L3 much earlier for the W14 P3 swarm.
- Hold Fire Rain on the light W8 wave unless genuinely urgent; raise early-wave
  value thresholds and prefer valid fast-wolf clusters.  Reserve it for W9 and
  the W14/W15 heavies rather than zero-kill remnants.
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy
from strategies.common import TacticalMicro, base_tower_cost


class Level05Strategy(BaseStrategy):
    # Opening construction (six real towers, 590g list price):
    # s12 barrack -> s6/s9 artillery -> s7/s3 mage -> s1 archer.
    OPENING_BUILDS: list[tuple[str, str]] = [
        ("12", "barrack"),    # 70   final triple-lane blocker, rally P3 77.5%
        ("6", "artillery"),   # 125  merged-exit AoE (covers all lanes)
        ("9", "artillery"),   # 125  P2/P3 approach AoE
        ("7", "mage"),        # 100  P2 mid-lane armor-piercing DPS
        ("3", "mage"),        # 100  P1/P2 mid-lane armor-piercing DPS
        ("1", "archer"),      # 70   P1/P2 early shared physical DPS
    ]

    # Strict-priority plan: (slot_id, kind, value).
    #   kind "build" -> base tower type; kind "level" -> next tower level.
    # Only normal L1-L3 milestones are listed.  L4 towers are locked; s4 is a
    # special pre-built tower with no upgrades and is deliberately absent.
    PLAN: list[tuple[str, str, Any]] = [
        # --- Opening before Wave 1 ---
        ("12", "build", "barrack"),
        ("6", "build", "artillery"),
        ("9", "build", "artillery"),
        ("7", "build", "mage"),
        ("3", "build", "mage"),
        ("12", "level", 2),        # 110  sturdier triple-lane blocker before W1
        ("1", "build", "archer"),
        # --- Round-1 proven anti-spider opening ---
        ("13", "build", "archer"), # 70   P3 54-73% / P2 65-72%
        ("13", "level", 2),        # 110
        ("13", "level", 3),        # 160  long-range P3/P2 sharpshooters
        # --- Round 2: invest early in P1 physical anti-wolf DPS ---
        ("1", "level", 2),         # 110  P1 26-49% archer, stronger + longer range
        ("3", "level", 2),         # 160  early magic L2 for W6 armored brigands
        ("1", "level", 3),         # 160  high physical DPS before W7 wolves
        ("6", "level", 2),         # 198* buffed: exit artillery online for W9
        ("2", "build", "archer"),  # 70   P1 50-61% dedicated physical DPS
        ("12", "level", 3),        # 160  knights hold the triple choke
        ("9", "level", 2),         # 198* buffed: P3/P2 approach AoE for W10+
        ("2", "level", 2),         # 110  P1 physical before W13 wolves
        # --- Round 2: s6 L3 is now early enough to stop W14 tiny spiders ---
        ("6", "level", 3),         # 288* buffed: full-strength exit howitzers
        ("7", "level", 2),         # 160  P2 mage L2 for W14/W15
        ("2", "level", 3),         # 160  sustained P1 physical fire before W15
        ("3", "level", 3),         # 240  P1/P2 magic L3 for W15 armor
        ("5", "build", "archer"),  # 70   P1 55-68% extra physical DPS
        ("5", "level", 2),         # 110  cheap P1 upgrade, replaces late filler
        ("10", "build", "archer"), # 70   optional W15 P3 40-53% filler
    ]

    # s12 coverage_rally: P1 80.9-84.5%, P2 65.0-81.4%, P3 61.2-81.6%.
    # P3 77.5% is just past the triple merge and inside s4 + s6 coverage.
    CUSTOM_RALLIES: dict[str, tuple[int, float]] = {
        "12": (3, 77.5),
    }
    HERO_ANCHOR: tuple[int, float] = (3, 77.5)
    HERO_RETREAT: tuple[int, float] = (3, 85.0)
    P3_SAFE_MIN_PCT: float = 17.0
    REINFORCE_ANCHOR: tuple[int, float] = (3, 77.5)

    def __init__(self) -> None:
        self.micro = TacticalMicro()
        self.slot_info: dict[str, dict[str, Any]] = {}
        self._opening_slots: set[str] = {sid for sid, _ in self.OPENING_BUILDS}
        self.rain_lvl: int = 0
        self._last_hero_order_ts: float = -10.0
        self._hero_retreating: bool = False

    # ---- Compliant in-memory loadout (never exceeds the slot's real stars) ----
    def get_loadout(self, meta_state: dict[str, Any]) -> dict[str, Any] | None:
        try:
            total_stars = int(meta_state.get("total_stars", 0) or 0)
        except Exception:
            total_stars = 0
        try:
            unlocked = set(meta_state.get("unlocked_heroes") or [])
        except Exception:
            unlocked = set()

        loadout: dict[str, Any] = {}
        if total_stars >= 12:
            # rain 2+2+3=7*, engineers 1+1+2=4*, mages Lv1=1*: total 12*.
            loadout["upgrades"] = {"rain": 3, "engineers": 3, "mages": 1}
        elif total_stars >= 7:
            loadout["upgrades"] = {"rain": 3}
        elif total_stars >= 4:
            loadout["upgrades"] = {"rain": 2}
        elif total_stars >= 3:
            loadout["upgrades"] = {"rain": 1, "engineers": 1}
        elif total_stars >= 2:
            loadout["upgrades"] = {"rain": 1}
        elif total_stars >= 1:
            loadout["upgrades"] = {"engineers": 1}

        if "hero_gerald" in unlocked:
            loadout["hero"] = "hero_gerald"
        return loadout or None

    def on_start(self, static_map: dict[str, Any]) -> None:
        self.micro.reset()
        self.slot_info = {s["slot_id"]: s for s in static_map.get("slots", [])}
        ups = static_map.get("upgrades", {}) or {}
        self.rain_lvl = int(ups.get("rain", 0) or 0)
        self._last_hero_order_ts = -10.0
        self._hero_retreating = False

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        self.micro.observe(snapshot)
        macro = snapshot["macro"]
        gold = int(macro["gold"])
        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 1. Rally tuning, tactical powers, and Gerald fixed at the s12 choke.
        if self.micro.auto_rally_barracks(self.slot_info, towers, api, self.CUSTOM_RALLIES):
            return
        self._smart_powers(snapshot, api)
        self._anchor_hero(snapshot, api)

        # 2. Strict-priority, fully supported L1-L3 build/upgrade plan.
        opening_done = self._opening_done(towers, empty)
        if self._run_plan(gold, towers, empty, api):
            return

        # 3. Conservative wave pacing: never stack a live wave with a new one.
        self._pace_waves(snapshot, api, opening_done)

    def _opening_done(self, towers: dict[str, dict[str, Any]], empty: set[str]) -> bool:
        for sid in self._opening_slots:
            if sid in empty or sid not in towers:
                return False
        return True

    def _pace_waves(self, snapshot: dict[str, Any], api: ActionAPI, opening_done: bool) -> None:
        macro = snapshot["macro"]
        if not macro.get("can_call_next_wave"):
            return
        wave = int(macro.get("wave", 0))
        active = int(macro.get("active_enemies", 0))
        if wave == 0:
            if opening_done:
                api.call_next_wave()
            return
        if active == 0:
            api.call_next_wave()
            return
        if active <= 1 and float(macro.get("max_enemy_progress_pct", 100.0)) < 40.0:
            # One straggler still far from the exit: safe early call for bonus gold/CDR.
            api.call_next_wave()

    def _anchor_hero(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        """Keep Gerald tanking with the s12 troops rather than chasing every lane.

        The old common micro_hero retargeted constantly (37% combat) and issued
        invalid P3 <17% orders.  A fixed triple-merge anchor places Gerald with
        the Knights inside s4/s6 fire and behind the s12 rally.  If badly hurt,
        he steps back to P3 85% (still inside exit artillery) to survive.
        """
        hero = snapshot.get("hero")
        if not hero or hero.get("dead"):
            self._hero_retreating = False
            return
        tick_ts = float(snapshot["macro"].get("tick_ts", 0.0))
        if tick_ts - self._last_hero_order_ts < 1.5:
            return

        hp_pct = float(hero.get("hp_pct", 100.0))
        if hp_pct <= 22.0:
            self._hero_retreating = True
        elif hp_pct >= 55.0:
            self._hero_retreating = False

        target_path, target_pct = (
            self.HERO_RETREAT if self._hero_retreating else self.HERO_ANCHOR
        )
        cur_path = int(hero.get("path_id", target_path))
        cur_pct = float(hero.get("progress_pct", target_pct))
        if cur_path == target_path and abs(cur_pct - target_pct) < 2.0:
            return

        res = api.move_hero(target_path, target_pct)
        if res.ok:
            self._last_hero_order_ts = tick_ts

    def _smart_powers(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        """Reinforce the triple choke; reserve upgraded Fire Rain for real packs."""
        powers = {p["id"]: p for p in snapshot.get("powers", [])}
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])
        wave = int(snapshot["macro"].get("wave", 0))

        # --- Reinforcements: default to the s12/s4/s6 triple-merge pocket. ---
        if powers.get("reinforcements", {}).get("ready"):
            ground = [c for c in clusters if "FLYING" not in c.get("tags", [])]
            target: tuple[int, float] | None = None
            if ground:
                approaching = [
                    c for c in ground
                    if float(c.get("avg_progress_pct", 100.0)) <= 75.0
                ]
                if approaching:
                    # Interpose the two militia ahead of the pack, inside all
                    # three tower families' coverage and alongside Gerald.
                    target = self.REINFORCE_ANCHOR
                else:
                    # Only stragglers already past the choke: try same-lane lead.
                    candidates = [
                        th for th in threats
                        if not th.get("blocked")
                        and "FLYING" not in th.get("tags", [])
                        and float(th.get("progress_pct", 100.0)) <= 86.0
                    ]
                    if candidates:
                        pick = max(candidates, key=lambda th: float(th.get("progress_pct", 0.0)))
                        target = (int(pick["path_id"]), float(pick["progress_pct"]) + 3.5)
                    else:
                        late = [
                            c for c in ground
                            if int(c.get("blocked_count", 0)) < int(c.get("count", 0))
                            and float(c.get("avg_progress_pct", 100.0)) <= 86.0
                        ]
                        if late:
                            pick_c = max(late, key=lambda c: float(c.get("avg_progress_pct", 0.0)))
                            target = (int(pick_c["path_id"]), float(pick_c["avg_progress_pct"]) + 3.5)

            if target is not None:
                tp, tpct = target
                tpct = max(10.0, min(88.0, tpct))
                if tp == 3:
                    tpct = max(self.P3_SAFE_MIN_PCT, tpct)
                api.spawn_reinforcements(tp, tpct)

        # --- Fire Rain: avoid low-value remnants and save W8's cooldown for W9. ---
        if powers.get("fire_rain", {}).get("ready") and clusters:
            stalled = self.micro.is_stalled(snapshot, threshold_s=22.0)
            best: dict[str, Any] | None = None
            best_score = 0.0
            for c in clusters:
                prog = float(c["avg_progress_pct"])
                cnt = int(c["count"])
                hp = float(c["total_hp"])
                blocked = int(c.get("blocked_count", 0))
                tags = set(c.get("tags", []))
                if prog < 16.0:
                    continue
                is_boss = "BOSS" in tags

                if not (stalled or is_boss):
                    # W8 is only six regular wolves: unless they are actually
                    # about to leak, keep Fire Rain ready for W9's larger pack.
                    if wave == 8 and not (prog >= 72.0 and hp >= 160.0):
                        continue

                    if self.rain_lvl >= 2:
                        # Late waves must let the spider/wolf pack bunch up at
                        # the choke (45%+): this avoids W13's marginal 207-HP cast.
                        early_prog = 45.0 if wave >= 12 else 25.0
                        valid = (
                            (blocked >= 1 and prog >= 40.0 and (cnt >= 3 or hp >= 180.0))
                            or (prog >= early_prog and (hp >= 250.0 or (cnt >= 6 and hp >= 230.0)))
                            or (prog >= 68.0 and hp >= 150.0)
                            or (prog >= 80.0 and hp >= 100.0)
                        )
                    elif self.rain_lvl >= 1:
                        valid = (
                            (blocked >= 1 and prog >= 45.0 and hp >= 110.0)
                            or (prog >= 28.0 and (hp >= 210.0 or (cnt >= 5 and hp >= 140.0)))
                            or (prog >= 68.0 and hp >= 110.0)
                        )
                    else:
                        # Rain Lv0 = 3 meteors (~135 true damage): demand a real target.
                        if blocked == 0 and prog < 30.0:
                            continue
                        valid = (
                            (blocked >= 1 and prog >= 50.0 and hp >= 120.0)
                            or (prog >= 32.0 and (hp >= 260.0 or (cnt >= 6 and hp >= 150.0)))
                            or (prog >= 68.0 and hp >= 140.0)
                        )
                    if not valid:
                        continue

                score = hp + cnt * 26.0 + blocked * 55.0
                types = c.get("types", {}) or {}
                if any("wolf" in str(k) for k in types):
                    score *= 1.15  # fast P1/P2 leaks were the main round-1 bottleneck
                if prog >= 62.0:
                    score *= 1.25
                if prog >= 78.0:
                    score *= 1.25
                if is_boss:
                    score += 1500.0
                if score > best_score:
                    best_score = score
                    best = c

            if best is not None:
                # 4.5% lead; cast_fire_rain_on_cluster auto-reduces it when blocked.
                api.cast_fire_rain_on_cluster(best, lead_pct=4.5)

    def _run_plan(
        self,
        gold: int,
        towers: dict[str, dict[str, Any]],
        empty: set[str],
        api: ActionAPI,
    ) -> bool:
        """Execute or save for the first incomplete supported milestone in PLAN."""
        for sid, kind, value in self.PLAN:
            if kind == "build":
                if sid not in empty:
                    continue  # already standing (including the special s4 tower)
                ttype = str(value)
                cost = base_tower_cost(ttype)
                if gold >= cost:
                    return api.build_tower(sid, ttype).ok
                return False  # save for this build

            t = towers.get(sid)
            if t is None:
                if sid in empty:
                    return False  # wait for its build milestone
                continue
            if t.get("is_building"):
                return False  # wait for construction, do not skip ahead

            if kind == "level":
                target_lvl = int(value)
                if int(t.get("level", 1)) >= target_lvl:
                    continue
                ups = [u for u in t.get("upgrades", []) if u.get("action") == "upgrade"]
                if not ups:
                    continue  # unsupported/locked tier (e.g. special s4): skip
                chosen = ups[0]
                price = int(chosen.get("price", 0))
                if gold >= price:
                    return api.upgrade_tower(sid, chosen["target"]).ok
                return False  # save for this upgrade

        return False
