"""Pluggable GameCatalog interface for game-version-specific tower/enemy reference data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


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
