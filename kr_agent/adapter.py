"""Version-agnostic GameAdapter protocol.

Any Kingdom Rush version (KR1, Frontiers, Origins, Vengeance, Alliance) can plug
into the Observation, Action, and Agent layers simply by implementing this
minimal raw-data + control contract.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class GameAdapter(Protocol):
    """Low-level game bridge contract decoupled from high-level abstractions."""

    def get_scene_state(self) -> dict[str, Any]: ...
    def pause(self) -> dict[str, Any]: ...
    def resume(self) -> dict[str, Any]: ...
    def step(self, ticks: int = 1) -> dict[str, Any]: ...
    def set_time_scale(self, scale: int) -> dict[str, Any]: ...

    # Meta-progression & pre-level loadout endpoints (memory-only override)
    def get_meta_state(
        self,
        slot_idx: int = 1,
        stage_level: int | None = None,
        stars_per_level: int = 3,
    ) -> dict[str, Any]: ...
    def set_loadout(
        self,
        upgrades: dict[str, int] | None = None,
        hero: str | None = None,
        sandbox: bool = False,
        clear: bool = False,
        slot_idx: int = 1,
        stage_level: int | None = None,
        stars_per_level: int = 3,
    ) -> dict[str, Any]: ...

    # Raw observation endpoints (game-engine coordinates & entity tables)
    def get_raw_static_map(self) -> dict[str, Any]: ...
    def get_raw_state(self) -> dict[str, Any]: ...

    # Low-level atomic action endpoints (world coordinates & uniform result codes)
    def act_build_or_upgrade(self, slot_id: str, target: str) -> dict[str, Any]: ...
    def act_sell_tower(self, slot_id: str) -> dict[str, Any]: ...
    def act_set_rally_point(self, slot_id: str, x: float, y: float) -> dict[str, Any]: ...
    def act_cast_power(self, power_id: str, x: float, y: float) -> dict[str, Any]: ...
    def act_move_hero(self, x: float, y: float) -> dict[str, Any]: ...
    def act_call_next_wave(self) -> dict[str, Any]: ...
