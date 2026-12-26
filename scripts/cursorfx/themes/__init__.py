"""The 72-effect catalog. Importing this package registers every theme's 18 effects in core.CATALOG."""

from . import gale, rubber, solar, storm  # noqa: F401  (registration side effect)
from ..core import CATALOG, ORDER, ROWS


def manifest():
    """Every effect as a plain dict, ordered by theme then row."""
    specs = sorted(CATALOG.values(), key=lambda s: (ORDER.index(s.theme), s.row))
    return [s.manifest() for s in specs]


def complete():
    """True when every theme has all 18 rows."""
    return all(any(s.theme == t and s.row == r for s in CATALOG.values()) for t in ORDER for r in ROWS)
