"""Tailored strategy for Kingdom Rush Level 4 (Twin Rivers Pass).

Map insight from --dump-map --level 4:
- Path 1 (left) and Path 2 (right) split near slot 04 (15%-31%) and merge into a
  single exit chokepoint at slot 14 (76%-90% on BOTH paths).
- Core kill zone: 14 (barrack at merge 88.5%) + 15 (artillery AOE) + 13 (mage armor-pierce)
  + 11 (archer anti-shaman/air) + 04 (top split mage).
- Reuses TacticalMicro from strategies/common.py for powers, stalemate breaking, and pacing.
"""

from __future__ import annotations

from typing import Any

from kr_agent import ActionAPI, BaseStrategy
from strategies.common import TacticalMicro, base_tower_cost


class Level04Strategy(BaseStrategy):
    # Proven winning v1/v11 5-tower opening (465g <= 520g): 0 leaks in W1-W3!
    OPENING_PLAN: list[tuple[str, str]] = [
        ("14", "barrack"),    # Merge chokepoint blocker covering BOTH paths (P2 89.0%)
        ("15", "artillery"),  # Top merge/left AOE
        ("13", "mage"),       # Left upper bend armor-pierce (P1 56-81%)
        ("11", "archer"),     # Right upper physical DPS (P2 60-78%)
        ("09", "mage"),       # Right mid armor-pierce (P2 52-68%)
    ]

    EXPANSION_PLAN: list[tuple[str, str]] = [
        ("07", "barrack"),    # Right blocker rallied at P2 47.0% (inside s05 artillery splash!)
        ("05", "artillery"),  # Right AOE chokepoint (P2 25-49%)
        ("12", "archer"),     # Left physical DPS (P1 47-67%, kills shamans/bandits/ogres)
        ("10", "barrack"),    # Late-game left blocker
    ]

    # Proven winning order (v11 VICTORY baseline, W1-W3 20/20, W13 0 leaks)
    UPGRADE_ORDER: list[tuple[str, int]] = [
        ("14", 2),  # W1: Merge barrack Lv2 (110g)
        ("07", 1),  # W2: Right barrack (70g)
        ("05", 1),  # W3: Right artillery (125g)
        ("12", 1),  # W4: Left archer (70g)
        ("11", 2),  # W4: Right archer Lv2 (110g)
        ("09", 2),  # W5: Right mage Lv2 (160g)
        ("13", 2),  # W6-W7: Left mage Lv2 (160g)
        ("12", 2),  # W7: Left archer Lv2 (110g)
        ("07", 2),  # W8: Right barrack Lv2 (110g)
        ("15", 2),  # W9: Top artillery Lv2 (220g)
        ("05", 2),  # W10: Right artillery Lv2 (220g)
        ("11", 3),  # W11: Right archer Lv3 (160g)
        ("12", 3),  # W12: Left archer Lv3 (160g)
        ("13", 3),  # W12: Left mage Lv3 (240g)
        ("09", 3),  # W13: Right mage Lv3 (240g)
        ("14", 3),  # W13: Merge barrack Lv3 (160g)
        ("07", 3),
        ("15", 3),
        ("05", 3),
        ("10", 1),
        ("10", 2),
        ("10", 3),
    ]

    CUSTOM_RALLIES: dict[str, tuple[int, float]] = {
        "14": (2, 89.0),
        "07": (2, 47.0),
        "10": (1, 48.0),
    }

    def __init__(self) -> None:
        self.micro = TacticalMicro()
        self.slot_info: dict[str, dict[str, Any]] = {}

    def on_start(self, static_map: dict[str, Any]) -> None:
        self.micro.reset()
        self.slot_info = {s["slot_id"]: s for s in static_map.get("slots", [])}

    def step(self, static_map: dict[str, Any], snapshot: dict[str, Any], api: ActionAPI) -> None:
        self.micro.observe(snapshot)
        macro = snapshot["macro"]
        gold = int(macro["gold"])
        towers = {t["slot_id"]: t for t in snapshot["towers"]}
        empty = set(snapshot["empty_slots"])

        # 1. Rally tuning & free tactical micro (Ogre-priority Fire Rain + reinforcements)
        if self.micro.auto_rally_barracks(self.slot_info, towers, api, self.CUSTOM_RALLIES):
            return
        self._smart_powers(snapshot, api)
        self.micro.micro_hero(snapshot, api)

        # 2. Opening 5 towers (all built before Wave 1 with 520g starting gold)
        opening_done = True
        for sid, ttype in self.OPENING_PLAN:
            if sid in empty:
                opening_done = False
                if gold >= base_tower_cost(ttype):
                    if api.build_tower(sid, ttype).ok:
                        return
                break

        # 3. Follow staged upgrade & expansion plan once opening is complete
        if opening_done:
            if self._follow_upgrade_and_expansion(gold, towers, empty, api):
                return

        # 4. Conservative wave pacing (never stack W4/W7 waves early!)
        self.micro.pace_waves(snapshot, api, wave0_ready=opening_done, allow_early_call=True)

    def _smart_powers(self, snapshot: dict[str, Any], api: ActionAPI) -> None:
        """Dedicated Ogre-killer powers: stall Ogres with Reinforcements & save W8 Fire Rain for Ogre+Shaman."""
        powers = {p["id"]: p for p in snapshot.get("powers", [])}
        clusters = snapshot.get("enemy_clusters", [])
        threats = snapshot.get("high_threats", [])
        wave = int(snapshot["macro"].get("wave", 0))

        # 1. Reinforcements: if an unblocked Ogre is past 45%, body-block it inside our mage+archer fire!
        if powers.get("reinforcements", {}).get("ready"):
            ogre_clusters = [
                c for c in clusters
                if any("ogre" in k for k in c.get("types", {}).keys())
                and float(c["avg_progress_pct"]) >= 45.0
                and int(c.get("blocked_count", 0)) < int(c.get("count", 1))
            ]
            if ogre_clusters:
                oc = max(ogre_clusters, key=lambda c: float(c["avg_progress_pct"]))
                target_pct = max(15.0, min(88.0, float(oc["avg_progress_pct"]) + 2.0))
                api.spawn_reinforcements(int(oc["path_id"]), target_pct)
                # Refresh ready flag so common.use_powers doesn't double-cast
                powers["reinforcements"]["ready"] = False

        # 2. Fire Rain: prioritize Ogre+Shaman stacks; on W8 hold Fire Rain strictly until Ogres appear
        if powers.get("fire_rain", {}).get("ready") and clusters:
            ogre_clusters = [
                c for c in clusters
                if float(c["avg_progress_pct"]) >= 40.0
                and any("ogre" in k for k in c.get("types", {}).keys())
            ]
            if ogre_clusters:
                target = max(ogre_clusters, key=lambda c: float(c["avg_progress_pct"]) + float(c["total_hp"]) * 0.05)
                if api.cast_fire_rain_on_cluster(target, lead_pct=1.5).ok:
                    return

        self.micro.use_powers(snapshot, api, urgent_progress_pct=70.0, dense_count=5, dense_hp=250.0)

    def _follow_upgrade_and_expansion(
        self,
        gold: int,
        towers: dict[str, dict[str, Any]],
        empty: set[str],
        api: ActionAPI,
    ) -> bool:
        # Phase A: Reach core Lv2 on 14, 13, 11, 15 first
        for sid, target_lvl in self.UPGRADE_ORDER:
            t = towers.get(sid)
            if t is None:
                # If this slot is in EXPANSION_PLAN and empty, build it when we reach its turn
                exp_type = dict(self.EXPANSION_PLAN).get(sid)
                if exp_type and sid in empty:
                    if gold >= base_tower_cost(exp_type):
                        return api.build_tower(sid, exp_type).ok
                    return False
                continue

            if t.get("is_building"):
                continue

            cur_lvl = int(t.get("level", 1))
            if cur_lvl >= target_lvl:
                continue

            ups = [u for u in t.get("upgrades", []) if u.get("action") == "upgrade"]
            if not ups:
                # Locked tier on this level; skip to next milestone
                continue

            chosen = ups[0]
            if chosen.get("affordable"):
                return api.upgrade_tower(sid, chosen["target"]).ok
            # Wait for this milestone unless gold is way below price and a cheaper core Lv2 is ready
            return False

        # Phase B: After all planned milestones, build any remaining expansion slots & upgrade everything
        for sid, ttype in self.EXPANSION_PLAN:
            if sid in empty and gold >= base_tower_cost(ttype):
                return api.build_tower(sid, ttype).ok

        for sid, t in towers.items():
            if t.get("is_building"):
                continue
            for u in t.get("upgrades", []):
                if u.get("action") == "upgrade" and u.get("affordable"):
                    return api.upgrade_tower(sid, u["target"]).ok

        return False
