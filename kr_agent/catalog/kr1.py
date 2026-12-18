"""Kingdom Rush 1 (Original) tower & enemy reference catalog for LLM context."""

from __future__ import annotations

from .base import TowerSpec

KR1_TOWERS: dict[str, TowerSpec] = {
    # --- Archers (fast physical DPS, anti-air, long range) ---
    "tower_archer_1": TowerSpec(
        "tower_archer_1", "Archer Tower Lv1", "archer", 1, 70, "physical", True, 140,
        "Cheap single-target physical DPS; hits flying.",
    ),
    "tower_archer_2": TowerSpec(
        "tower_archer_2", "Marksman Tower Lv2", "archer", 2, 110, "physical", True, 160,
        "Higher fire rate & range; strong vs unarmored & flying.",
    ),
    "tower_archer_3": TowerSpec(
        "tower_archer_3", "Sharpshooter Tower Lv3", "archer", 3, 160, "physical", True, 180,
        "High single-target physical DPS & long range.",
    ),
    "tower_ranger": TowerSpec(
        "tower_ranger", "Rangers Hideout (Lv4)", "archer", 4, 230, "physical", True, 180,
        "Very fast fire rate; Poison Arrows (true DoT ignores armor) & Wrath of the Forest (AoE root/stall).",
        skills=("poison", "thorn"),
    ),
    "tower_musketeer": TowerSpec(
        "tower_musketeer", "Musketeer Garrison (Lv4)", "archer", 4, 230, "physical", True, 210,
        "Extreme range; Sniper Shot (instakill/high burst) & Shrapnel Shot (short-range AoE).",
        skills=("sniper", "shrapnel"),
    ),
    # --- Barracks (blocking/stalling chokepoints) ---
    "tower_barrack_1": TowerSpec(
        "tower_barrack_1", "Militia Barracks Lv1", "barrack", 1, 70, "melee", False, 150,
        "Spawns 3 soldiers to block ground enemies & create kill zones.",
    ),
    "tower_barrack_2": TowerSpec(
        "tower_barrack_2", "Footmen Barracks Lv2", "barrack", 2, 110, "melee", False, 150,
        "Tougher soldiers with light armor for stalling.",
    ),
    "tower_barrack_3": TowerSpec(
        "tower_barrack_3", "Knights Barracks Lv3", "barrack", 3, 160, "melee", False, 150,
        "Medium-armored knights; strong chokepoint blockers.",
    ),
    "tower_paladin": TowerSpec(
        "tower_paladin", "Holy Order Paladins (Lv4)", "barrack", 4, 230, "melee", False, 150,
        "Tankiest blockers (high armor + Healing Light + Holy Strike AoE + Shield of Valor).",
        skills=("healing", "shield", "holystrike"),
    ),
    "tower_barbarian": TowerSpec(
        "tower_barbarian", "Barbarian Mead Hall (Lv4)", "barrack", 4, 230, "melee", True, 150,
        "High-DPS melee; Throwing Axes can hit flying enemies; Whirlwind AoE.",
        skills=("throwing", "twister", "dual"),
    ),
    # --- Mages (ignores physical armor, counters heavy armor) ---
    "tower_mage_1": TowerSpec(
        "tower_mage_1", "Mage Tower Lv1", "mage", 1, 100, "magic", True, 140,
        "Magic bolts ignore physical armor; hits flying.",
    ),
    "tower_mage_2": TowerSpec(
        "tower_mage_2", "Adept Tower Lv2", "mage", 2, 160, "magic", True, 160,
        "Stronger magic DPS vs armored enemies (Orcs, Dark Knights).",
    ),
    "tower_mage_3": TowerSpec(
        "tower_mage_3", "Wizard Tower Lv3", "mage", 3, 240, "magic", True, 180,
        "High single-target magic burst.",
    ),
    "tower_arcane_wizard": TowerSpec(
        "tower_arcane_wizard", "Arcane Wizard (Lv4)", "mage", 4, 300, "magic", True, 180,
        "Massive magic burst; Death Ray (instakill tough enemies) & Teleport (sends enemies back along path).",
        skills=("disintegrate", "teleport"),
    ),
    "tower_sorcerer": TowerSpec(
        "tower_sorcerer", "Sorcerer Mage (Lv4)", "mage", 4, 300, "magic", True, 180,
        "Curses enemies (halves physical armor + DoT); Summon Elemental (tanky blocker) & Polymorph (sheep).",
        skills=("polymorph", "elemental"),
    ),
    # --- Artillery (ground AoE splash, counters swarms) ---
    "tower_engineer_1": TowerSpec(
        "tower_engineer_1", "Dwarven Bombard Lv1", "artillery", 1, 125, "explosion", False, 160,
        "Splash AoE vs ground swarms; ignores half of physical armor; cannot hit flying.",
    ),
    "tower_engineer_2": TowerSpec(
        "tower_engineer_2", "Dwarven Artillery Lv2", "artillery", 2, 220, "explosion", False, 160,
        "Stronger AoE splash damage.",
    ),
    "tower_engineer_3": TowerSpec(
        "tower_engineer_3", "Dwarven Howitzer Lv3", "artillery", 3, 320, "explosion", False, 180,
        "Heavy AoE splash; great at chokepoints with barracks.",
    ),
    "tower_bfg": TowerSpec(
        "tower_bfg", "500mm Big Bertha (Lv4)", "artillery", 4, 400, "explosion", False, 180,
        "Huge AoE; Dragonbreath Launcher (global homing missile, hits flying!) & Cluster Bomb.",
        skills=("missile", "cluster"),
    ),
    "tower_tesla": TowerSpec(
        "tower_tesla", "Tesla x104 (Lv4)", "artillery", 4, 375, "explosion", True, 165,
        "Chain lightning HITS FLYING & ground swarms! Overcharge (AoE aura around tower) & Supercharged Bolt.",
        skills=("supercharge", "overcharge"),
    ),
}


class KR1Catalog:
    """Static strategy reference table for Kingdom Rush 1."""

    game_version = "kr1"

    def get_towers(self) -> dict[str, TowerSpec]:
        return KR1_TOWERS

    def render_prompt_reference(self) -> str:
        lines = [
            "## Kingdom Rush (KR1) Tower & Counter Reference",
            "- **Damage/Resistance Rules**:",
            "  - Physical (Archers/Barracks): reduced by enemy `armor`; Archers hit FLYING.",
            "  - Magic (Mages): ignores physical `armor`, reduced by `magic_armor`; hits FLYING.",
            "  - Explosion (Artillery): AoE splash, ignores 50% physical armor; CANNOT hit FLYING (except Tesla x104 & Big Bertha missiles).",
            "  - Kill Zone Synergy: Place Barracks (or Hero/Reinforcements) inside Artillery + Mage + Archer overlap to stall swarms.",
            "- **Tower Costs & Roles**:",
        ]
        for spec in KR1_TOWERS.values():
            fly = "Air+Ground" if spec.can_hit_flying else "GroundOnly"
            lines.append(
                f"  - `{spec.template}` ({spec.name}, {spec.price}g, {spec.damage_type}, {fly}, r={spec.range_px}): {spec.role}"
            )
        lines.extend([
            "- **Player Powers**:",
            "  - `fire_rain`: High-damage AoE meteor strike (long CD ~60-80s). Save for dense clumps or leaks.",
            "  - `reinforcements`: Spawns 2 temporary blockers anywhere on road (short CD ~10s). Use frequently to stall leaks or reinforce chokepoints.",
            "- **Early Wave Call**: Calling next wave early awards bonus gold and reduces power cooldowns.",
        ])
        return "\n".join(lines)
