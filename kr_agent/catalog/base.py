"""Pluggable GameCatalog interface for game-version-specific tower/enemy reference data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class TowerSpec:
    template: str
    name: str
    category: str  # archer | barrack | mage | artillery
    level: int
    price: int
    damage_type: str  # physical | magic | explosion | melee
    can_hit_flying: bool
    range_px: int
    role: str
    skills: tuple[str, ...] = ()
    stats: str = ""  # concise numeric stats (e.g. dmg, cd, ~DPS or soldier HP/armor)


@dataclass(frozen=True)
class HeroSpec:
    template: str
    name: str
    role: str  # tank | melee_dps | ranged | mage | support
    can_hit_flying: bool
    is_ranged: bool
    damage_type: str  # physical | magic | mixed | true
    summary: str
    unlock_level: int = 1
    # Optional active-ability metadata (filled for KR3; KR1 leaves defaults).
    ultimate: str = ""
    ultimate_cooldown_s: float | tuple[float, ...] | None = None
    ultimate_pointer: str = ""


@dataclass(frozen=True)
class UpgradeTrackSpec:
    track: str
    name: str
    costs: tuple[int, ...]  # star cost per level (1..5)
    effects: tuple[str, ...]  # concise effect per level (1..5)


class GameCatalog(Protocol):
    """Static reference data provider for a specific Kingdom Rush version."""

    game_version: str

    def get_towers(self) -> dict[str, TowerSpec]: ...
    def get_heroes(self) -> dict[str, HeroSpec]: ...
    def get_upgrades(self) -> dict[str, UpgradeTrackSpec]: ...
    def calculate_upgrade_stars(self, levels: dict[str, int]) -> int: ...
    def render_prompt_reference(self) -> str: ...


# ---------------------------------------------------------------------------
# Canonical tower-family classification shared by observation / visualizer /
# strategy helpers.  ``category`` in TowerSpec and ``family`` in snapshots use
# these four canonical values.
# ---------------------------------------------------------------------------
TOWER_FAMILIES: tuple[str, ...] = ("archer", "barrack", "mage", "artillery")

_EXACT_TOWER_FAMILIES: dict[str, str] = {
    # --- KR1 ---
    "archer": "archer",
    "ranger": "archer",
    "musketeer": "archer",
    "barrack": "barrack",
    "barracks": "barrack",
    "paladin": "barrack",
    "barbarian": "barrack",
    "mage": "mage",
    "arcane_wizard": "mage",
    "sorcerer": "mage",
    "engineer": "artillery",
    "artillery": "artillery",
    "bfg": "artillery",
    "tesla": "artillery",
    # --- KR3 archer line ---
    "arcane": "archer",
    "silver": "archer",
    "drow": "archer",
    # --- KR3 barrack line ---
    "blade": "barrack",
    "forest": "barrack",
    "bastion": "barrack",
    "ewok": "barrack",
    # --- KR3 mage line (incl. dragon/pixie special towers) ---
    "wild_magus": "mage",
    "high_elven": "mage",
    "faerie_dragon": "mage",
    "baby_ashbite": "mage",
    "baby_black_dragon": "mage",
    "black_baby_dragon": "mage",
    "pixie": "mage",
    # --- KR3 rock-thrower / druid (artillery) line ---
    "rock_thrower": "artillery",
    "druid": "artillery",
    "entwood": "artillery",
}


def _classify_token(token: str) -> str:
    t = str(token or "").strip().lower()
    if not t:
        return ""
    if t in _EXACT_TOWER_FAMILIES:
        return _EXACT_TOWER_FAMILIES[t]
    # Substring fallback for template names (e.g. tower_rock_thrower_1).
    if any(k in t for k in ("barrack", "blade", "forest", "bastion", "ewok")):
        return "barrack"
    if any(
        k in t
        for k in (
            "mage", "magus", "high_elven", "wild_magus", "faerie", "dragon",
            "ashbite", "pixie", "wizard", "sorcerer",
        )
    ):
        return "mage"
    if any(
        k in t
        for k in ("engineer", "artillery", "bombard", "bfg", "tesla", "rock_thrower", "thrower", "druid", "entwood")
    ):
        return "artillery"
    if any(k in t for k in ("archer", "arcane", "silver", "drow")):
        return "archer"
    return ""


def tower_family(tower: dict[str, Any]) -> str:
    """Return canonical ``archer|barrack|mage|artillery`` for a tower dict.

    Accepts raw-state keys (``tower_type`` / ``template_name``) as well as
    snapshot keys (``type`` / ``template``).  ``type`` is preferred because
    KR3 ``tower.type`` already encodes the combat family
    (e.g. ``rock_thrower``, ``druid``, ``wild_magus``).
    """
    tokens: list[str] = []
    for key in ("type", "tower_type", "template", "template_name", "name"):
        val = tower.get(key)
        if val:
            tokens.append(str(val))
    for token in tokens:
        fam = _classify_token(token)
        if fam:
            return fam
    return "archer"
