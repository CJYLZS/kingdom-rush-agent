"""Tailored strategy for Kingdom Rush Level 5 (campaign, 3 lanes / 15 waves) - v4.

Post-mortem of v3 (runs/20261218_154929, DEFEAT W14, 0 lives, 596s):
- All 98 actions OK (no INVALID_POS); W1-W3, W5, W7-W8, W10-W12 leak-free.
- W4 lost 1 P3 spider_small; W6 lost 3 (P1 bandit 2hp + 2 brigands) before the s6 L2
  artillery and Ranger came online (the 230g Ranger was delayed to W5 by strict saving
  while gold sat idle 67s).
- W9 lost 8 lives in 4s: W8's 3 dodging wolves per lane were still alive when W9's fast
  wolf_small pack arrived; Fire Rain was wasted at W8 on a 6hp hit (lead 2% too short for
  60px/s wolves, and it fired on thin early clusters in W1/W5/W12 for 0 kills).
- W13 lost 1 P1 wolf; W14 lost 7 in its last seconds (P3 big spiders reached the exit with
  58-79/250hp, P1/P2 brigands+wolf low HP) - Fire Rain was on cooldown (last cast 529s,
  wasted W12 cast at 453s on a 17%-progress cluster with 0 kills).

v4 changes:
- Wait for and buy the free s4 Lv3 archer -> Ranger (230g) FIRST (up to 10s grace while
  its upgrade option is hidden during the level intro), so Ranger is online from W2.
- Fire Rain: proper 4.5% movement lead (auto-reduced when blocked) and strictly valuable
  targets only: stalled packs, blocked clumps at the choke, dense/fat packs at >=32%
  progress (hp>=260 or count>=6 & hp>=150), or urgent hp>=140 at >=68%. Skips the early
  thin/zero-kill casts so the power is ready for W8/W9 wolves and the W13/W14 hordes.
- Reinforcements never target P3 below 17% (no INVALID_POS).
- Wave pacing: W1 once the opening stands; call next early when clear, or with one
  straggler still below 40% progress.
- Loadout resolved from the live meta_state: 3* -> rain Lv1 + engineers Lv1; 2* -> rain
  Lv1; 1* -> engineers Lv1; 0* -> no override (`llv1` saw total_stars=3, the slot now
  reports 0, so recent runs are fully upgrade-free and compliant).
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy
from strategies.common import TacticalMicro, base_tower_cost


class Level05Strategy(BaseStrategy):
    # Opening construction that must stand before Wave 1 is called (460g).
    OPENING_BUILDS: list[tuple[str, str]] = [
        ("12", "barrack"),    # 70   final choke blocker for ALL lanes (rally P3 77.5%)
        ("6", "artillery"),   # 125  merged exit AoE (P1 68-90%, P2 75-88%, P3 76-88%)
        ("9", "artillery"),   # 125  P2/P3 shared approach AoE
        ("7", "archer"),      # 70   P2 mid-lane physical DPS
        ("3", "archer"),      # 70   P1/P2 mid-lane physical DPS
    ]

    # Strict-priority plan. Each entry: (slot_id, kind, value)
    #   kind "build":  value = tower type (archer/barrack/mage/artillery)
    #   kind "level":  value = target tower level (2/3)
    #   kind "target": value = exact result template (e.g. tower_ranger)
    # The first INCOMPLETE entry is either executed (if affordable) or saved up for.
    PLAN: list[tuple[str, str, Any]] = [
        # --- Opening 460g ---
        ("12", "build", "barrack"),
        ("6", "build", "artillery"),
        ("9", "build", "artillery"),
        ("7", "build", "archer"),
        ("3", "build", "archer"),
        # --- Core priority (saved up for, never starved by cheap fillers) ---
        ("4", "target", "tower_ranger"),  # 230  free Lv3 archer -> Ranger (all 3 lanes)
        ("12", "level", 2),               # 110  footmen: sturdier 3-lane blocker
        ("13", "build", "archer"),        # 70   P3/P2 late approach
        ("3", "level", 2),                # 110  P1/P2 mid archer Lv2
        ("1", "build", "archer"),         # 70   P1/P2 shared-start exit
        ("6", "level", 2),                # 220  merged-exit artillery Lv2 (W6 killer)
        ("7", "level", 2),                # 110  P2 mid archer Lv2
        ("12", "level", 3),               # 160  knights for big spiders / brigands
        ("9", "level", 2),                # 220  P3/P2 artillery Lv2 (spider swarms)
        ("13", "level", 2),               # 110
        ("3", "level", 3),                # 160
        ("7", "level", 3),                # 160
        ("13", "level", 3),               # 160
        ("6", "level", 3),                # 320  merged-exit artillery Lv3
        ("1", "level", 2),                # 110
        ("9", "level", 3),                # 320  P3/P2 artillery Lv3
        ("1", "level", 3),                # 160
        # --- Late lane fillers only after the whole core is complete ---
        ("10", "build", "archer"),        # 70   P3 early lane
        ("10", "level", 2),
        ("10", "level", 3),
        ("8", "build", "archer"),         # 70   shared-start early lane
        ("8", "level", 2),
        ("8", "level", 3),
        ("2", "build", "archer"),         # 70   P1 exclusive mid
        ("2", "level", 2),
        ("5", "build", "archer"),         # 70   P1 exclusive mid
        ("5", "level", 2),
    ]

    # Barrack rally strictly inside coverage_rally: s12 P3 63.1-80.3% (P2 65.6-79.4%).
    # P3 77.5% is just past the triple merge (P3 77.0%): blocks P1+P2+P3 together and
    # sits inside s4 (to P3 77.7%) and s6 (from P3 75.8%) crossfire.
    CUSTOM_RALLIES: dict[str, tuple[int, float]] = {
        "12": (3, 77.5),
    }

    # Reinforcements on path 3 below this progress returned INVALID_POS in v1/v2.
    P3_SAFE_MIN_PCT: float = 17.0
    # Wait at most this long (game seconds) for a hidden "target" upgrade option
    # (e.g. the free s4 tower during the intro) before skipping it.
    TARGET_WAIT_GRACE_S: float = 10.0

    def __init__(self) -> None:
        self.micro = TacticalMicro()
        self.slot_info: dict[str, dict[str, Any]] = {}
        self._opening_slots: set[str] = {sid for sid, _ in self.OPENING_BUILDS}
        self.rain_lvl: int = 0
        self._target_wait_since: dict[str, float] = {}
        self._skip_targets: set[str] = set()

    # ---- Compliant in-memory loadout (never exceeds the slot's real stars) ----
    def get_loadout(self, meta_state: dict[str, Any]) -> dict[str, Any] | None:
        try:
            total_stars = int(meta_state.get("total_stars", 0) or 0)
        except Exception:
            total_stars = 0
        if total_stars >= 3:
            return {"upgrades": {"rain": 1, "engineers": 1}}
        if total_stars >= 2:
            return {"upgrades": {"rain": 1}}
        if total_stars >= 1:
            return {"upgrades": {"engineers": 1}}
        return None

    def on_start(self, static_map: dict[str, Any]) -> None:
        self.micro.reset()
        self.slot_info = {s["slot_id"]: s for s in static_map.get("slots", [])}
        ups = static_map.get("upgrades", {}) or {}
        self.rain_lvl = int(ups.get("rain", 0) or 0)
        self._target_wait_since.clear()
        self._skip_targets.clear()

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        self.micro.observe(snapshot)
        macro = snapshot["macro"]
        gold = int(macro["gold"])
        tick_ts = float(macro.get("tick_ts", 0.0))
        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 1. Rally tuning + powers (no hero is unlocked on this slot).
        if self.micro.auto_rally_barracks(self.slot_info, towers, api, self.CUSTOM_RALLIES):
            return
        self._smart_powers(snapshot, api)
        self.micro.micro_hero(snapshot, api)

        # 2. Strict-priority plan: execute/save for the first incomplete milestone.
        opening_done = self._opening_done(towers, empty)
        if self._run_plan(gold, tick_ts, towers, empty, api):
            return

        # 3. Wave pacing.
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
            # Single straggler still far from the exit: safe early call (bonus gold + CDR).
            api.call_next_wave()

    def _smart_powers(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        """Valid-position Reinforcements + high-value, properly-led Fire Rain."""
        powers = {p["id"]: p for p in snapshot.get("powers", [])}
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])

        # --- Reinforcements: stall unblocked ground threats / front-most pack. ---
        if powers.get("reinforcements", {}).get("ready"):
            tp: int | None = None
            tpct: float | None = None
            for th in threats:
                if th.get("blocked") or "FLYING" in th.get("tags", []):
                    continue
                tp = int(th["path_id"])
                tpct = float(th["progress_pct"]) + 3.0
                break
            if tp is None:
                for c in clusters:
                    if "FLYING" in c.get("tags", []):
                        continue
                    tp = int(c["path_id"])
                    tpct = float(c["avg_progress_pct"]) + 2.5
                    break
            if tp is not None and tpct is not None:
                tpct = max(10.0, min(88.0, tpct))
                if tp == 3:
                    tpct = max(self.P3_SAFE_MIN_PCT, tpct)
                api.spawn_reinforcements(tp, tpct)

        # --- Fire Rain: only high-value clusters, with movement lead. ---
        if powers.get("fire_rain", {}).get("ready") and clusters:
            stalled = self.micro.is_stalled(snapshot, threshold_s=22.0)
            best: dict[str, Any] | None = None
            best_score = 0.0
            strong_rain = self.rain_lvl >= 1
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
                    if strong_rain:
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
                # 4.5% lead; cast_fire_rain_on_cluster auto-reduces it when most are blocked.
                api.cast_fire_rain_on_cluster(best, lead_pct=4.5)

    def _run_plan(
        self,
        gold: int,
        tick_ts: float,
        towers: dict[str, dict[str, Any]],
        empty: set[str],
        api: ActionAPI,
    ) -> bool:
        """Strict priority: execute/save for the first INCOMPLETE milestone in PLAN."""
        for sid, kind, value in self.PLAN:
            if kind == "build":
                if sid not in empty:
                    continue  # already standing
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

            if kind == "target":
                want = str(value)
                if str(t.get("template", "")) == want:
                    continue
                if want in self._skip_targets:
                    continue
                matched = None
                for u in t.get("upgrades", []):
                    if u.get("action") != "upgrade":
                        continue
                    if str(u.get("target", "")) == want or str(u.get("result", "")) == want:
                        matched = u
                        break
                if matched is None:
                    # Option hidden in this snapshot (e.g. free tower during intro).
                    # Save for it; only give up after the grace period so we never deadlock.
                    if gold >= 230 and int(t.get("level", 0)) >= 3:
                        since = self._target_wait_since.get(want)
                        if since is None:
                            self._target_wait_since[want] = tick_ts
                            return False
                        if tick_ts - since < self.TARGET_WAIT_GRACE_S:
                            return False
                        self._skip_targets.add(want)
                        continue
                    return False
                price = int(matched.get("price", 0))
                if gold >= price:
                    return api.upgrade_tower(sid, matched["target"]).ok
                return False

            if kind == "level":
                target_lvl = int(value)
                if int(t.get("level", 1)) >= target_lvl:
                    continue
                ups = [u for u in t.get("upgrades", []) if u.get("action") == "upgrade"]
                if not ups:
                    continue
                chosen = ups[0]
                price = int(chosen.get("price", 0))
                if gold >= price:
                    return api.upgrade_tower(sid, chosen["target"]).ok
                return False  # save for this upgrade

        return False
