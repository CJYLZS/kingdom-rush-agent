"""Kingdom Rush Origins (KR3) tower, hero and upgrade reference catalog.

Runtimes values (templates / tower.type / levels / gold prices / hero unlock
levels / ultimate keys & cooldowns / star costs) follow the live-extracted
metadata in ``docs/kr3_runtime_metadata.md`` (KR3 ``kr3-desktop-6.4.46``).

Ranges and role/trait classifications are descriptive planning aids; runtime
range values always come from the raw battle state (``snapshot`` / overlay).
"""

from __future__ import annotations

from .base import HeroSpec, TowerSpec, UpgradeTrackSpec


KR3_TOWERS: dict[str, TowerSpec] = {
    # --- Archers: fast physical single-target, hit flying (L4: Arcane / Golden) ---
    "tower_archer_1": TowerSpec(
        "tower_archer_1", "Archer Tower Lv1", "archer", 1, 70, "physical", True, 140,
        "Cheap physical DPS; hits flying.",
    ),
    "tower_archer_2": TowerSpec(
        "tower_archer_2", "Marksman Tower Lv2", "archer", 2, 110, "physical", True, 160,
        "Faster, longer-range arrows; strong vs unarmored & flying.",
    ),
    "tower_archer_3": TowerSpec(
        "tower_archer_3", "Sharpshooter Tower Lv3", "archer", 3, 160, "physical", True, 180,
        "High single-target physical DPS & range (locked on early levels).",
    ),
    "tower_arcane": TowerSpec(
        "tower_arcane", "Arcane Archers (Lv4)", "archer", 4, 230, "physical", True, 180,
        "Arcane Archers: enchanted arrows for high physical DPS & anti-air.",
    ),
    "tower_silver": TowerSpec(
        "tower_silver", "Golden Longbows (Lv4)", "archer", 4, 275, "physical", True, 190,
        "Golden Longbows: elite long-range sharpshooter branch.",
    ),
    # --- Barracks: block ground enemies, create kill zones ---
    "tower_barrack_1": TowerSpec(
        "tower_barrack_1", "Barracks Lv1", "barrack", 1, 90, "melee", False, 150,
        "Spawns soldiers to block ground enemies & create kill zones.",
    ),
    "tower_barrack_2": TowerSpec(
        "tower_barrack_2", "Barracks Lv2", "barrack", 2, 144, "melee", False, 150,
        "Veteran soldiers: more HP/damage for stronger stalling.",
    ),
    "tower_barrack_3": TowerSpec(
        "tower_barrack_3", "Barracks Lv3", "barrack", 3, 225, "melee", False, 150,
        "Elite soldiers; strongest standard blockers (locked on early levels).",
    ),
    "tower_blade": TowerSpec(
        "tower_blade", "Bladesinger Hall (Lv4)", "barrack", 4, 275, "melee", False, 150,
        "Bladesinger Hall: offensive elven melee branch.",
    ),
    "tower_forest": TowerSpec(
        "tower_forest", "Forest Keepers (Lv4)", "barrack", 4, 300, "melee", False, 150,
        "Forest Keepers: durable forest-defender branch.",
    ),
    # --- Mages: magic bolts ignore physical armor, hit flying ---
    "tower_mage_1": TowerSpec(
        "tower_mage_1", "Mage Tower Lv1", "mage", 1, 100, "magic", True, 140,
        "Magic bolts ignore physical armor; hits flying.",
    ),
    "tower_mage_2": TowerSpec(
        "tower_mage_2", "Adept Tower Lv2", "mage", 2, 160, "magic", True, 160,
        "Stronger magic DPS; counters armored ground & flying enemies.",
    ),
    "tower_mage_3": TowerSpec(
        "tower_mage_3", "Wizard Tower Lv3", "mage", 3, 250, "magic", True, 180,
        "High single-target magic burst (locked on early levels).",
    ),
    "tower_wild_magus": TowerSpec(
        "tower_wild_magus", "Wild Magus (Lv4)", "mage", 4, 300, "magic", True, 180,
        "Wild Magus: offensive nature-mage specialization.",
    ),
    "tower_high_elven": TowerSpec(
        "tower_high_elven", "High Elven Mage (Lv4)", "mage", 4, 300, "magic", True, 180,
        "High Elven Mage: elite arcane specialization.",
    ),
    # --- Rock throwers / Druids: ground AoE splash, cannot hit flying ---
    "tower_rock_thrower_1": TowerSpec(
        "tower_rock_thrower_1", "Rock Thrower Lv1", "artillery", 1, 125, "explosion", False, 160,
        "Ground AoE splash vs swarms; cannot hit flying.",
    ),
    "tower_rock_thrower_2": TowerSpec(
        "tower_rock_thrower_2", "Rock Thrower Lv2", "artillery", 2, 220, "explosion", False, 160,
        "Stronger rocks & splash damage.",
    ),
    "tower_rock_thrower_3": TowerSpec(
        "tower_rock_thrower_3", "Rock Thrower Lv3", "artillery", 3, 320, "explosion", False, 180,
        "Heavy AoE splash; ideal behind barracks chokepoints (locked early).",
    ),
    "tower_druid": TowerSpec(
        "tower_druid", "Arch-Druid Henge (Lv4)", "artillery", 4, 375, "explosion", False, 180,
        "Arch-Druid Henge: offensive druid branch (ground AoE).",
    ),
    "tower_entwood": TowerSpec(
        "tower_entwood", "Weirdwood (Lv4)", "artillery", 4, 400, "explosion", False, 180,
        "Weirdwood: heavy treant-artillery branch (ground AoE).",
    ),
    # --- Special / map towers (not standard L1-L4 trees) ---
    "tower_bastion": TowerSpec(
        "tower_bastion", "Broken Bastion", "barrack", 1, 250, "melee", False, 150,
        "Map-specific Broken Bastion (holder_bastion menu); sellable 250g.",
    ),
    "tower_ewok": TowerSpec(
        "tower_ewok", "Awok", "barrack", 1, 100, "melee", False, 150,
        "Map-specific Awok; can buy soldiers (tw_buy_soldier).",
        skills=("buy_soldier",),
    ),
    "tower_baby_ashbite": TowerSpec(
        "tower_baby_ashbite", "Red Dragon Egg (baby Ashbite)", "mage", 1, 250, "magic", True, 180,
        "Baby Ashbite / Red Dragon Egg; attacks upgraded via tw_buy_attack.",
        skills=("buy_attack",),
    ),
    "tower_black_baby_dragon": TowerSpec(
        "tower_black_baby_dragon", "Baby Black Dragon", "mage", 1, 0, "magic", True, 180,
        "Beresad/Conflagration-style baby dragon; tw_buy_attack upgrades.",
        skills=("buy_attack",),
    ),
    "tower_faerie_dragon": TowerSpec(
        "tower_faerie_dragon", "Faery Dragon", "mage", 1, 0, "magic", True, 180,
        "Free map-specific Faery Dragon special tower.",
    ),
    "tower_pixie": TowerSpec(
        "tower_pixie", "Pixie / Gnome Tower", "mage", 1, 0, "magic", True, 180,
        "Map-specific Pixie/Gnome special tower.",
    ),
    "tower_drow": TowerSpec(
        "tower_drow", "Drow / Dark Elf Tower", "archer", 1, 280, "physical", True, 180,
        "Map-specific Dark Elf/Renegade special tower; sellable 280g.",
    ),
}


KR3_HEROES: dict[str, HeroSpec] = {
    "hero_elves_archer": HeroSpec(
        "hero_elves_archer", "Eridan (Elven Archer)", "ranged", True, True, "physical",
        "Fast single-target elven archer; hits flying. Ultimate HAIL (area) rains arrows over an area.",
        unlock_level=0, ultimate="HAIL", ultimate_cooldown_s=40.0, ultimate_pointer="area",
    ),
    "hero_arivan": HeroSpec(
        "hero_arivan", "Arivan (Elementalist)", "mage", True, True, "magic",
        "Elementalist mage; ranged magic hits flying. Ultimate ELEMENTAL_STORM (area).",
        unlock_level=3, ultimate="ELEMENTAL_STORM", ultimate_cooldown_s=80.0, ultimate_pointer="area",
    ),
    "hero_catha": HeroSpec(
        "hero_catha", "Catha", "melee_dps", False, False, "physical",
        "Melee skirmisher. Ultimate DUST (area) with a short 25s cooldown.",
        unlock_level=6, ultimate="DUST", ultimate_cooldown_s=25.0, ultimate_pointer="area",
    ),
    "hero_regson": HeroSpec(
        "hero_regson", "Regson", "melee_dps", False, False, "physical",
        "Melee bruiser. Ultimate VINDICATOR (point); cooldown is a per-skill-level table 200/100/70/50s.",
        unlock_level=8, ultimate="VINDICATOR", ultimate_cooldown_s=(200.0, 100.0, 70.0, 50.0),
        ultimate_pointer="point",
    ),
    "hero_elves_denas": HeroSpec(
        "hero_elves_denas", "Prince Denas (Elven)", "tank", False, False, "physical",
        "Elven prince & frontline tank. Ultimate DEFENDER (point).",
        unlock_level=8, ultimate="DEFENDER", ultimate_cooldown_s=60.0, ultimate_pointer="point",
    ),
    "hero_rag": HeroSpec(
        "hero_rag", "Rag", "ranged", True, True, "physical",
        "Gnome tinkerer with ranged attacks. Ultimate ONE_GNOME_ARMY (area).",
        unlock_level=10, ultimate="ONE_GNOME_ARMY", ultimate_cooldown_s=60.0, ultimate_pointer="area",
    ),
    "hero_bravebark": HeroSpec(
        "hero_bravebark", "Bravebark", "tank", False, False, "physical",
        "Living treant tank. Ultimate NATURESWRAITH (area).",
        unlock_level=11, ultimate="NATURESWRAITH", ultimate_cooldown_s=40.0, ultimate_pointer="area",
    ),
    "hero_veznan": HeroSpec(
        "hero_veznan", "Vez'nan", "mage", True, True, "magic",
        "Dark archmage; ranged magic. Ultimate DARKPACT (point, 120s).",
        unlock_level=15, ultimate="DARKPACT", ultimate_cooldown_s=120.0, ultimate_pointer="point",
    ),
    "hero_xin": HeroSpec(
        "hero_xin", "Xin", "melee_dps", False, False, "physical",
        "Panda brawler. Ultimate PANDAMONIUM (area).",
        unlock_level=15, ultimate="PANDAMONIUM", ultimate_cooldown_s=30.0, ultimate_pointer="area",
    ),
    "hero_phoenix": HeroSpec(
        "hero_phoenix", "Phoenix", "mage", True, True, "magic",
        "Flying firebird; ranged magic. Ultimate EMBER (point, 18s).",
        unlock_level=15, ultimate="EMBER", ultimate_cooldown_s=18.0, ultimate_pointer="point",
    ),
    "hero_durax": HeroSpec(
        "hero_durax", "Durax", "tank", False, False, "physical",
        "Crystal golem tank. Ultimate CRYSTAL_PRISON (point).",
        unlock_level=15, ultimate="CRYSTAL_PRISON", ultimate_cooldown_s=45.0, ultimate_pointer="point",
    ),
    "hero_lynn": HeroSpec(
        "hero_lynn", "Lynn", "melee_dps", False, False, "physical",
        "Agile melee duelist. Ultimate FATE_SEALED (point).",
        unlock_level=15, ultimate="FATE_SEALED", ultimate_cooldown_s=30.0, ultimate_pointer="point",
    ),
    "hero_bruce": HeroSpec(
        "hero_bruce", "Bruce", "melee_dps", False, False, "physical",
        "Melee brawler. Ultimate GUARDIAN_LIONS (point).",
        unlock_level=15, ultimate="GUARDIAN_LIONS", ultimate_cooldown_s=45.0, ultimate_pointer="point",
    ),
    "hero_lilith": HeroSpec(
        "hero_lilith", "Lilith", "mage", True, True, "magic",
        "Demonic ranged caster. Ultimate HEAVENLY_CHAOS (area).",
        unlock_level=15, ultimate="HEAVENLY_CHAOS", ultimate_cooldown_s=50.0, ultimate_pointer="area",
    ),
    "hero_wilbur": HeroSpec(
        "hero_wilbur", "Wilbur", "ranged", True, True, "physical",
        "Goblin inventor with flying drones. Ultimate DRONES (point).",
        unlock_level=15, ultimate="DRONES", ultimate_cooldown_s=40.0, ultimate_pointer="point",
    ),
    "hero_faustus": HeroSpec(
        "hero_faustus", "Faustus", "mage", True, True, "magic",
        "Dark conjurer. Ultimate DRAGON_RAGE (area).",
        unlock_level=15, ultimate="DRAGON_RAGE", ultimate_cooldown_s=40.0, ultimate_pointer="area",
    ),
}


KR3_UPGRADES: dict[str, UpgradeTrackSpec] = {
    "archers": UpgradeTrackSpec(
        "archers", "Archers", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): Master Shooter (archer_el_master_shooter)",
            "Lv2(1*): Treesinged Bow (archer_el_treesinged_bow)",
            "Lv3(2*): Obsidian Heads (archer_el_obsidian_heads)",
            "Lv4(2*): Elven Training (archer_el_elven_training)",
            "Lv5(3*): Bloodletting Shoot (archer_el_bloodletting_shoot)",
        ),
    ),
    "barracks": UpgradeTrackSpec(
        "barracks", "Barracks", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): Elven Fencing (barrack_el_elven_fencing)",
            "Lv2(1*): Expert Tactician (barrack_el_expert_tactician)",
            "Lv3(2*): Enchanted Armor (barrack_el_enchanted_armor)",
            "Lv4(2*): Moon-Forged Blades (barrack_el_moon_forged_blades)",
            "Lv5(3*): Cheat Death (barrack_el_cheat_death)",
        ),
    ),
    "mages": UpgradeTrackSpec(
        "mages", "Mages", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): Crystal Focus (mage_el_crystal_focus)",
            "Lv2(1*): Bane Spell (mage_el_bane_spell)",
            "Lv3(2*): Crystal Gazing (mage_el_crystal_gazing)",
            "Lv4(2*): Empowerment (mage_el_empowerment)",
            "Lv5(3*): Alter Reality (mage_el_alter_reality)",
        ),
    ),
    "rocks": UpgradeTrackSpec(
        "rocks", "Rocks / Druids", (1, 1, 2, 3, 3),
        (
            "Lv1(1*): Hardened Boulders (stone_el_druid_hardened_boulders)",
            "Lv2(1*): Sharp Splinters (stone_el_druid_sharp_splinters)",
            "Lv3(2*): Earth Mastery (stone_el_druid_earth_mastery)",
            "Lv4(3*): Heavy Load (stone_el_druid_heavy_load)",
            "Lv5(3*): Shocking Impact (stone_el_druid_shocking_impact)",
        ),
    ),
    "thunder": UpgradeTrackSpec(
        "thunder", "Thunder (Lightning)", (2, 2, 3, 3, 3),
        (
            "Lv1(2*): thunder_level_1 — lightning cooldown reduced (70s → toward 60s)",
            "Lv2(2*): thunder_level_2",
            "Lv3(3*): thunder_level_3",
            "Lv4(3*): thunder_level_4",
            "Lv5(3*): thunder_level_5 — full lightning upgrade (60s cooldown)",
        ),
    ),
    "reinforcements": UpgradeTrackSpec(
        "reinforcements", "Reinforcements", (2, 3, 3, 3, 4),
        (
            "Lv1(2*): reinforcement_level_1",
            "Lv2(3*): reinforcement_level_2",
            "Lv3(3*): reinforcement_level_3",
            "Lv4(3*): reinforcement_level_4",
            "Lv5(4*): reinforcement_level_5 (15s → 10s cooldown)",
        ),
    ),
}


class KR3Catalog:
    """Static strategy reference table for Kingdom Rush Origins (KR3)."""

    game_version = "kr3"

    def get_towers(self) -> dict[str, TowerSpec]:
        return KR3_TOWERS

    def get_heroes(self) -> dict[str, HeroSpec]:
        return KR3_HEROES

    def get_upgrades(self) -> dict[str, UpgradeTrackSpec]:
        return KR3_UPGRADES

    def calculate_upgrade_stars(self, levels: dict[str, int]) -> int:
        total = 0
        for track, lv in levels.items():
            spec = KR3_UPGRADES.get(track)
            if not spec:
                continue
            clamped = max(0, min(len(spec.costs), int(lv)))
            total += sum(spec.costs[:clamped])
        return total

    @staticmethod
    def _cooldown_text(value: float | tuple[float, ...] | None) -> str:
        if isinstance(value, tuple):
            return "/".join(f"{int(v) if float(v).is_integer() else v}" for v in value) + "s by skill level"
        if value is None:
            return "?"
        return f"{int(value) if float(value).is_integer() else value}s"

    def render_prompt_reference(self) -> str:
        lines = [
            "## Kingdom Rush Origins (KR3) Tower, Upgrade & Hero Reference",
            "- **Damage/Resistance Rules**:",
            "  - Physical (Archers/Barracks): reduced by enemy `armor`; Archers hit FLYING.",
            "  - Magic (Mages): ignores physical `armor`, reduced by `magic_armor`; hits FLYING.",
            "  - Explosion (Rock Throwers / Druids): ground-only AoE splash; CANNOT hit FLYING.",
            "  - Build aliases accepted by ActionAPI.build_tower: `archer`, `barrack`, `mage`, `artillery`/`rock_thrower`/`druid`.",
            "- **Tower Costs & Roles**:",
        ]
        for spec in KR3_TOWERS.values():
            fly = "Air+Ground" if spec.can_hit_flying else "GroundOnly"
            st = f", {spec.stats}" if spec.stats else ""
            lines.append(
                f"  - `{spec.template}` ({spec.name}, {spec.price}g, {spec.damage_type}, {fly}, r={spec.range_px}{st}): {spec.role}"
            )
        lines.append("- **Upgrade Trees (Star Costs per Level 1..5)**:")
        for u in KR3_UPGRADES.values():
            cost_str = "/".join(str(c) for c in u.costs)
            lines.append(
                f"  - `{u.track}` ({u.name}, costs={cost_str}, total={sum(u.costs)}*, all tracks=65*): "
                + "; ".join(u.effects)
            )
        lines.append("- **Heroes (16 total; unlock_level = available_level, ultimate cooldown)**:")
        for h in KR3_HEROES.values():
            fly = "Air+Ground" if h.can_hit_flying else "GroundOnly"
            rng = "Ranged" if h.is_ranged else "Melee"
            cd = self._cooldown_text(h.ultimate_cooldown_s)
            ult = f"ult={h.ultimate} ({h.ultimate_pointer or 'point'}, {cd})" if h.ultimate else "ult=?"
            lines.append(
                f"  - `{h.template}` ({h.name}, unlock>=L{h.unlock_level}, {h.role}, {rng}, {fly}, {h.damage_type}, {ult}): {h.summary}"
            )
        lines.extend([
            "- **Global Powers (`snapshot['powers']` ids)**:",
            "  - `lightning`: KR3's offensive global spell (alias `fire_rain` accepted by the adapter); click a road/water target. CD 70s at thunder 0 → 60s at thunder Lv5.",
            "  - `reinforcements`: spawns 2 temporary blockers on road (CD 15s at tech 0 → 10s at Lv5).",
            "  - `hero_spell`: selected hero's active ultimate (`hero_spell` power, also `snapshot['hero']['active_skill']`); target style area/point and cooldown depend on the hero (see above).",
            "- **Special Map Towers**: `tower_bastion`, `tower_ewok`, `tower_baby_ashbite`, `tower_black_baby_dragon`, `tower_faerie_dragon`, `tower_pixie`, `tower_drow` are map-specific (no standard L1-L4 tw_upgrade tree).",
            "- **Early Wave Call**: Calling the next wave early awards bonus gold and reduces power cooldowns.",
        ])
        return "\n".join(lines)
