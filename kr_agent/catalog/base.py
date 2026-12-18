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


class GameCatalog(Protocol):
    """Static reference data provider for a specific Kingdom Rush version."""

    game_version: str

    def get_towers(self) -> dict[str, TowerSpec]: ...
    def render_prompt_reference(self) -> str: ...
