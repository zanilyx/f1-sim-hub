"""
Color utilities for F1 Race Viewer.

Provides helpers for mapping team colors and tyre compounds to RGBA
values that work well in Matplotlib and Qt.
"""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np

RGBA = Tuple[float, float, float, float]


def normalize_color(rgb: Tuple[int, int, int], alpha: float = 1.0) -> RGBA:
    """Convert 0-255 RGB to 0-1 RGBA.

    Parameters
    ----------
    rgb:
        Tuple of integer RGB components in the 0-255 range.
    alpha:
        Alpha value between 0 and 1.
    """
    r, g, b = rgb
    return (r / 255.0, g / 255.0, b / 255.0, alpha)


def team_color(team_name: str, fallback: RGBA = (0.8, 0.8, 0.8, 1.0)) -> RGBA:
    """Return an approximate team color.

    Uses FastF1's team color mapping if available, otherwise falls
    back to a small local lookup table.
    """
    try:
        from fastf1.plotting import team_color as ff1_team_color  # type: ignore

        hex_color = ff1_team_color(team_name)
        # Convert hex like "#00FF00" to normalized RGBA
        hex_color = hex_color.lstrip("#")
        if len(hex_color) == 6:
            r = int(hex_color[0:2], 16)
            g = int(hex_color[2:4], 16)
            b = int(hex_color[4:6], 16)
            return normalize_color((r, g, b))
    except Exception:
        # Fall back to local mapping below
        pass

    local: Dict[str, RGBA] = {
        "Red Bull Racing": normalize_color((6, 0, 239)),
        "Ferrari": normalize_color((220, 0, 0)),
        "Mercedes": normalize_color((0, 210, 190)),
        "McLaren": normalize_color((255, 135, 0)),
        "Aston Martin": normalize_color((0, 111, 98)),
        "Alpine": normalize_color((35, 0, 212)),
    }

    return local.get(team_name, fallback)


def tyre_compound_color(compound: str) -> RGBA:
    """Return a color for a tyre compound name.

    Parameters
    ----------
    compound:
        Compound string such as "SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET".
    """
    compound_upper = compound.upper()
    mapping: Dict[str, RGBA] = {
        "SOFT": normalize_color((220, 50, 50)),
        "C5": normalize_color((220, 50, 50)),
        "C4": normalize_color((220, 50, 50)),
        "C3": normalize_color((220, 50, 50)),
        "MEDIUM": normalize_color((240, 210, 0)),
        "C2": normalize_color((240, 210, 0)),
        "HARD": normalize_color((230, 230, 230)),
        "C1": normalize_color((230, 230, 230)),
        "INTERMEDIATE": normalize_color((50, 190, 50)),
        "WET": normalize_color((40, 80, 200)),
    }
    return mapping.get(compound_upper, normalize_color((150, 150, 150)))


def to_qcolor(rgba: RGBA):
    """Convert an RGBA tuple to a `QColor` without importing Qt at module import.

    This avoids importing PySide6 during unit tests or in environments
    where Qt is not available.
    """
    from PySide6.QtGui import QColor  # type: ignore

    r, g, b, a = rgba
    return QColor(int(r * 255), int(g * 255), int(b * 255), int(a * 255))


def rgba_to_mpl(rgba: RGBA) -> Tuple[float, float, float, float]:
    """Return the RGBA tuple for Matplotlib (already normalized)."""
    return rgba


def faded(rgba: RGBA, factor: float = 0.3) -> RGBA:
    """Return a faded/transparent version of a color."""
    r, g, b, a = rgba
    return (r, g, b, a * factor)


def random_color(seed: int | None = None) -> RGBA:
    """Generate a pseudo-random but stable color for generic items."""
    rng = np.random.default_rng(seed)
    r, g, b = rng.random(3)
    return (float(r), float(g), float(b), 1.0)


