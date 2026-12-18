from .base import GameCatalog, HeroSpec, TowerSpec, UpgradeTrackSpec
from .kr1 import KR1Catalog
from .kr3 import KR3Catalog

__all__ = [
    "GameCatalog",
    "HeroSpec",
    "TowerSpec",
    "UpgradeTrackSpec",
    "KR1Catalog",
    "KR3Catalog",
    "get_catalog",
]


def get_catalog(game: str) -> GameCatalog:
    """Return the catalog for a Kingdom Rush game version key.

    Supported values: ``"kr1"`` (Kingdom Rush) and ``"kr3"`` (Kingdom Rush Origins).
    """
    key = str(game or "").strip().lower()
    if key == "kr1":
        return KR1Catalog()
    if key == "kr3":
        return KR3Catalog()
    raise ValueError(
        f"Unknown Kingdom Rush game {game!r}: expected one of 'kr1' or 'kr3'"
    )
