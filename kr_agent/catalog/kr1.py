"""Kingdom Rush 1 (Original) tower & enemy reference catalog for LLM context."""

from __future__ import annotations

from .base import HeroSpec, TowerSpec, UpgradeTrackSpec

KR1_TOWERS: dict[str, TowerSpec] = {
    # --- Archers (fast physical DPS, anti-air, long range) ---
    "tower_archer_1": TowerSpec(
        "tower_archer_1", "Archer Tower Lv1", "archer", 1, 70, "physical", True, 140,
        "Cheap single-target physical DPS; hits flying.",
        stats="4-6 dmg / 0.8s (~6.3 DPS)",
    ),
    "tower_archer_2": TowerSpec(
        "tower_archer_2", "Marksman Tower Lv2", "archer", 2, 110, "physical", True, 160,
        "Higher fire rate & range; strong vs unarmored & flying.",
        stats="7-11 dmg / 0.6s (~15.0 DPS)",
    ),
    "tower_archer_3": TowerSpec(
        "tower_archer_3", "Sharpshooter Tower Lv3", "archer", 3, 160, "physical", True, 180,
        "High single-target physical DPS & long range.",
        stats="10-16 dmg / 0.5s (~26.0 DPS)",
    ),
    "tower_ranger": TowerSpec(
        "tower_ranger", "Rangers Hideout (Lv4)", "archer", 4, 230, "physical", True, 180,
        "Very fast fire rate; Poison Arrows (true DoT ignores armor) & Wrath of the Forest (AoE root/stall).",
        skills=("poison", "thorn"),
        stats="13-18 dmg / 0.4s (~38.8 DPS)",
    ),
    "tower_musketeer": TowerSpec(
        "tower_musketeer", "Musketeer Garrison (Lv4)", "archer", 4, 230, "physical", True, 210,
        "Extreme range; Sniper Shot (instakill/high burst) & Shrapnel Shot (short-range AoE).",
        skills=("sniper", "shrapnel"),
        stats="35-65 dmg / 1.5s (~33.3 DPS)",
    ),
    # --- Barracks (blocking/stalling chokepoints) ---
    "tower_barrack_1": TowerSpec(
        "tower_barrack_1", "Militia Barracks Lv1", "barrack", 1, 70, "melee", False, 150,
        "Spawns 3 soldiers to block ground enemies & create kill zones.",
        stats="3x 50HP, 0% armor, 1-3 dmg, 10s respawn",
    ),
    "tower_barrack_2": TowerSpec(
        "tower_barrack_2", "Footmen Barracks Lv2", "barrack", 2, 110, "melee", False, 150,
        "Tougher soldiers with light armor for stalling.",
        stats="3x 100HP, 15% armor, 3-4 dmg, 10s respawn",
    ),
    "tower_barrack_3": TowerSpec(
        "tower_barrack_3", "Knights Barracks Lv3", "barrack", 3, 160, "melee", False, 150,
        "Medium-armored knights; strong chokepoint blockers.",
        stats="3x 150HP, 30% armor, 6-10 dmg, 10s respawn",
    ),
    "tower_paladin": TowerSpec(
        "tower_paladin", "Holy Order Paladins (Lv4)", "barrack", 4, 230, "melee", False, 150,
        "Tankiest blockers (high armor + Healing Light + Holy Strike AoE + Shield of Valor).",
        skills=("healing", "shield", "holystrike"),
        stats="3x 200HP, 50% armor, 12-18 dmg, 14s respawn",
    ),
    "tower_barbarian": TowerSpec(
        "tower_barbarian", "Barbarian Mead Hall (Lv4)", "barrack", 4, 230, "melee", True, 150,
        "High-DPS melee; Throwing Axes can hit flying enemies; Whirlwind AoE.",
        skills=("throwing", "twister", "dual"),
        stats="3x 250HP, 0% armor, 16-24 dmg, 10s respawn",
    ),
    # --- Mages (ignores physical armor, counters heavy armor) ---
    "tower_mage_1": TowerSpec(
        "tower_mage_1", "Mage Tower Lv1", "mage", 1, 100, "magic", True, 140,
        "Magic bolts ignore physical armor; hits flying.",
        stats="9-17 dmg / 1.5s (~8.7 DPS)",
    ),
    "tower_mage_2": TowerSpec(
        "tower_mage_2", "Adept Tower Lv2", "mage", 2, 160, "magic", True, 160,
        "Stronger magic DPS vs armored enemies (Orcs, Dark Knights).",
        stats="23-43 dmg / 1.5s (~22.0 DPS)",
    ),
    "tower_mage_3": TowerSpec(
        "tower_mage_3", "Wizard Tower Lv3", "mage", 3, 240, "magic", True, 180,
        "High single-target magic burst.",
        stats="40-74 dmg / 1.5s (~38.0 DPS)",
    ),
    "tower_arcane_wizard": TowerSpec(
        "tower_arcane_wizard", "Arcane Wizard (Lv4)", "mage", 4, 300, "magic", True, 180,
        "Massive magic burst; Death Ray (instakill tough enemies) & Teleport (sends enemies back along path).",
        skills=("disintegrate", "teleport"),
        stats="76-140 dmg / 2.0s (~54.0 DPS)",
    ),
    "tower_sorcerer": TowerSpec(
        "tower_sorcerer", "Sorcerer Mage (Lv4)", "mage", 4, 300, "magic", True, 180,
        "Curses enemies (halves physical armor + DoT); Summon Elemental (tanky blocker) & Polymorph (sheep).",
        skills=("polymorph", "elemental"),
        stats="42-78 dmg / 1.5s (~40.0 DPS + armor curse)",
    ),
    # --- Artillery (ground AoE splash, counters swarms) ---
    "tower_engineer_1": TowerSpec(
        "tower_engineer_1", "Dwarven Bombard Lv1", "artillery", 1, 125, "explosion", False, 160,
        "Splash AoE vs ground swarms; ignores half of physical armor; cannot hit flying.",
        stats="8-15 AoE dmg / 3.0s (~3.8 DPS/target)",
    ),
    "tower_engineer_2": TowerSpec(
        "tower_engineer_2", "Dwarven Artillery Lv2", "artillery", 2, 220, "explosion", False, 160,
        "Stronger AoE splash damage.",
        stats="20-40 AoE dmg / 3.0s (~10.0 DPS/target)",
    ),
    "tower_engineer_3": TowerSpec(
        "tower_engineer_3", "Dwarven Howitzer Lv3", "artillery", 3, 320, "explosion", False, 180,
        "Heavy AoE splash; great at chokepoints with barracks.",
        stats="30-60 AoE dmg / 3.0s (~15.0 DPS/target)",
    ),
    "tower_bfg": TowerSpec(
        "tower_bfg", "500mm Big Bertha (Lv4)", "artillery", 4, 400, "explosion", False, 180,
        "Huge AoE; Dragonbreath Launcher (global homing missile, hits flying!) & Cluster Bomb.",
        skills=("missile", "cluster"),
        stats="50-100 AoE dmg / 3.5s (~21.4 DPS/target)",
    ),
    "tower_tesla": TowerSpec(
        "tower_tesla", "Tesla x104 (Lv4)", "artillery", 4, 375, "explosion", True, 165,
        "Chain lightning HITS FLYING & ground swarms! Overcharge (AoE aura around tower) & Supercharged Bolt.",
        skills=("supercharge", "overcharge"),
        stats="60-110 chain(3-5) / 2.2s (~38.6 DPS/target)",
    ),
}


KR1_HEROES: dict[str, HeroSpec] = {
    "hero_gerald": HeroSpec(
        "hero_gerald", "Sir Gerald Lightseeker", "tank", False, False, "physical",
        "High-armor melee tank; reflects damage (Shield of Retribution) and buffs nearby soldiers/reinforcements (Courage).",
        unlock_level=4,
    ),
    "hero_alleria": HeroSpec(
        "hero_alleria", "Alleria Swiftwind", "ranged", True, True, "physical",
        "Fast ranged archer; Multishot AoE arrows, summons Wildcat blocker; strong early anti-air.",
        unlock_level=6,
    ),
    "hero_malik": HeroSpec(
        "hero_malik", "Malik Hammerfury", "tank", False, False, "physical",
        "Heavy melee brawler; Hammer Smash & Earthquake AoE stuns; high HP, no armor.",
        unlock_level=8,
    ),
    "hero_bolin": HeroSpec(
        "hero_bolin", "Bolin Farslayer", "ranged", True, True, "physical",
        "Ranged shotgunner; plants explosive mines & Tar Bomb AoE slow; slow movement speed.",
        unlock_level=8,
    ),
    "hero_magnus": HeroSpec(
        "hero_magnus", "Magnus Spellbane", "mage", True, True, "magic",
        "Teleporting mage; Arcane Storm AoE magic rain & Mirage clones; shreds armored enemies and hits flying.",
        unlock_level=9,
    ),
    "hero_ignus": HeroSpec(
        "hero_ignus", "Ignus", "melee_dps", False, False, "true",
        "Ultra-fast melee bruiser; Surge of Flame dash & Flaming Frenzy AoE true damage; heals on fire abilities.",
        unlock_level=11,
    ),
    "hero_denas": HeroSpec(
        "hero_denas", "King Denas", "support", True, True, "physical",
        "Ranged support; Royal Decree buffs nearby towers' fire rate/range; Catapult Barrage AoE.",
        unlock_level=12,
    ),
    "hero_elora": HeroSpec(
        "hero_elora", "Elora Wintersong", "mage", True, True, "magic",
        "Fast ranged frost mage; Permafrost slow + Ice Storm AoE magic spikes; elite anti-air & crowd control.",
        unlock_level=12,
    ),
    "hero_ingvar": HeroSpec(
        "hero_ingvar", "Ingvar Bearclaw", "tank", False, False, "physical",
        "Summoner tank; Ancestor Call spawns 3 tanky Vikings & Bear Form grants huge HP/AoE cleave.",
        unlock_level=12,
    ),
    "hero_hacksaw": HeroSpec(
        "hero_hacksaw", "Hacksaw", "tank", False, False, "physical",
        "Armored mech tank; Flying Sawblade bounce & Timber instakill on big non-boss enemies (Ogres/Trolls).",
        unlock_level=12,
    ),
    "hero_oni": HeroSpec(
        "hero_oni", "Oni", "melee_dps", False, False, "true",
        "High-armor demon samurai; Death Strike (true damage/instakill) & Sword Torment AoE true damage.",
        unlock_level=12,
    ),
    "hero_thor": HeroSpec(
        "hero_thor", "Thor", "melee_dps", True, False, "true",
        "Thunder bruiser; Chain Lightning (hits flying) & Thunderclap AoE stun/true damage.",
        unlock_level=12,
    ),
    "hero_10yr": HeroSpec(
        "hero_10yr", "Ten'Shi", "mage", True, True, "mixed",
        "Teleporting hybrid; switches between ranged magic bolts and giant AoE melee form; strong global presence.",
        unlock_level=12,
    ),
}

KR1_UPGRADES: dict[str, UpgradeTrackSpec] = {
    "archers": UpgradeTrackSpec(
        "archers", "Archers", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): 90% sell refund",
            "Lv2(1*): +10% range",
            "Lv3(2*): attacks pierce 10% armor",
            "Lv4(2*): +10% range",
            "Lv5(3*): double-damage crit chance",
        ),
    ),
    "barracks": UpgradeTrackSpec(
        "barracks", "Barracks", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): +10% soldier HP",
            "Lv2(1*): +10% armor",
            "Lv3(2*): +20% rally range & -20% respawn time",
            "Lv4(2*): +10% soldier HP",
            "Lv5(3*): spiked armor reflects melee damage",
        ),
    ),
    "mages": UpgradeTrackSpec(
        "mages", "Mages", (1, 1, 2, 2, 3),
        (
            "Lv1(1*): +10% range",
            "Lv2(1*): magic bolts reduce enemy armor",
            "Lv3(2*): +10% attack damage",
            "Lv4(2*): +10% range",
            "Lv5(3*): attacks slow enemies briefly",
        ),
    ),
    "engineers": UpgradeTrackSpec(
        "engineers", "Artillery", (1, 1, 2, 3, 3),
        (
            "Lv1(1*): +10% damage",
            "Lv2(1*): +10% range",
            "Lv3(2*): -10% build & upgrade cost",
            "Lv4(3*): full splash damage (no falloff)",
            "Lv5(3*): chance to stun/slow on hit",
        ),
    ),
    "rain": UpgradeTrackSpec(
        "rain", "Rain of Fire", (2, 2, 3, 3, 3),
        (
            "Lv1(2*): +2 meteors & larger blast",
            "Lv2(2*): scorched earth DoT after impact",
            "Lv3(3*): +damage & -10s cooldown",
            "Lv4(3*): double scorched earth duration & -10s CD",
            "Lv5(3*): global random meteors across map",
        ),
    ),
    "reinforcements": UpgradeTrackSpec(
        "reinforcements", "Reinforcements", (2, 3, 3, 3, 4),
        (
            "Lv1(2*): Farmers -> Well-Fed Militia (more HP/dmg)",
            "Lv2(3*): Conscripts (more HP/armor)",
            "Lv3(3*): Warriors (high HP/dmg)",
            "Lv4(3*): Legionnaires (spear throw — HITS FLYING!)",
            "Lv5(4*): Legionnaires throw faster & hit harder",
        ),
    ),
}


class KR1Catalog:
    """Static strategy reference table for Kingdom Rush 1."""

    game_version = "kr1"

    def get_towers(self) -> dict[str, TowerSpec]:
        return KR1_TOWERS

    def get_heroes(self) -> dict[str, HeroSpec]:
        return KR1_HEROES

    def get_upgrades(self) -> dict[str, UpgradeTrackSpec]:
        return KR1_UPGRADES

    def calculate_upgrade_stars(self, levels: dict[str, int]) -> int:
        total = 0
        for track, lv in levels.items():
            spec = KR1_UPGRADES.get(track)
            if not spec:
                continue
            clamped = max(0, min(len(spec.costs), int(lv)))
            total += sum(spec.costs[:clamped])
        return total

    def render_prompt_reference(self) -> str:
        lines = [
            "## Kingdom Rush (KR1) Tower, Upgrade & Hero Reference",
            "- **Damage/Resistance Rules**:",
            "  - Physical (Archers/Barracks): reduced by enemy `armor`; Archers hit FLYING.",
            "  - Magic (Mages): ignores physical `armor`, reduced by `magic_armor`; hits FLYING.",
            "  - Explosion (Artillery): AoE splash, ignores 50% physical armor; CANNOT hit FLYING (except Tesla x104 & Big Bertha missiles).",
            "  - Kill Zone Synergy: Place Barracks (or Hero/Reinforcements) inside Artillery + Mage + Archer overlap to stall swarms.",
            "- **Tower Costs & Roles**:",
        ]
        for spec in KR1_TOWERS.values():
            fly = "Air+Ground" if spec.can_hit_flying else "GroundOnly"
            st = f", {spec.stats}" if spec.stats else ""
            lines.append(
                f"  - `{spec.template}` ({spec.name}, {spec.price}g, {spec.damage_type}, {fly}, r={spec.range_px}{st}): {spec.role}"
            )
        lines.append("- **Upgrade Trees (Star Costs per Level 1..5)**:")
        for u in KR1_UPGRADES.values():
            cost_str = "/".join(str(c) for c in u.costs)
            lines.append(f"  - `{u.track}` ({u.name}, costs={cost_str}, total={sum(u.costs)}*): " + "; ".join(u.effects))
        lines.append("- **Heroes**:")
        for h in KR1_HEROES.values():
            fly = "Air+Ground" if h.can_hit_flying else "GroundOnly"
            rng = "Ranged" if h.is_ranged else "Melee"
            lines.append(
                f"  - `{h.template}` ({h.name}, unlock>=L{h.unlock_level}, {h.role}, {rng}, {fly}, {h.damage_type}): {h.summary}"
            )
        lines.extend([
            "- **Special Map Towers (level-specific pre-built / blocked slots; CANNOT follow normal Lv1->Lv4 tree)**:",
            "  - `tower_elf` / Sylvan Elf Hall (e.g. Level 5): Pre-built special tower that trains ranged/melee Sylvan Elves (check its `upgrades` list in `--dump-map` or `snapshot['towers']`; NOT a standard Lv3 archer and cannot upgrade to Ranger/Musketeer!).",
            "  - `tower_sunray` / Sunray Tower (e.g. Level 9+): Special tower that charges a high-damage laser beam across the map.",
            "  - `tower_sasquash` / Sasquatch Cave (e.g. Level 8): Blocked special slot that frees a tanky Yeti blocker when unblocked.",
            "- **Player Powers (base -> upgraded)**:",
            "  - `fire_rain`: 3 meteors x 30-60 AoE dmg, 80s CD at Lv0; Lv1(+2 meteors=5); Lv2(+scorched earth 10-20/s DoT for 5s); Lv3(60-120/meteor, 70s CD); Lv4(10s scorched earth, 60s CD); Lv5(+global meteors). Save for dense clumps, armored elites, or leaks.",
            "  - `reinforcements`: Spawns 2 blockers on road (10s CD, 20s lifetime): Lv0 Farmers 40HP(1-2dmg) -> Lv1 60HP(2-4dmg) -> Lv2 80HP/10%armor(3-6dmg) -> Lv3 100HP/20%armor(6-10dmg) -> Lv4 110HP/30%armor + spear(hits flying!).",
            "- **Early Wave Call**: Calling next wave early awards bonus gold and reduces power cooldowns.",
        ])
        return "\n".join(lines)
