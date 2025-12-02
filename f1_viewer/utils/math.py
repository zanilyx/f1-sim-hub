"""
Small math helpers for F1 Race Viewer.
"""

from __future__ import annotations

from typing import Iterable, Tuple

import numpy as np


def normalize_xy(x: Iterable[float], y: Iterable[float]) -> Tuple[np.ndarray, np.ndarray]:
    """Normalize X/Y coordinates into a 0-1 square preserving aspect ratio.

    This is useful for displaying the track map consistently in the view.
    """
    x_arr = np.asarray(list(x), dtype=float)
    y_arr = np.asarray(list(y), dtype=float)

    if x_arr.size == 0 or y_arr.size == 0:
        return x_arr, y_arr

    min_x, max_x = float(np.min(x_arr)), float(np.max(x_arr))
    min_y, max_y = float(np.min(y_arr)), float(np.max(y_arr))

    width = max_x - min_x or 1.0
    height = max_y - min_y or 1.0

    x_norm = (x_arr - min_x) / width
    y_norm = (y_arr - min_y) / height

    # Preserve aspect ratio by scaling the shorter dimension
    if width > height:
        scale = height / width
        y_norm = (y_norm - 0.5) * scale + 0.5
    else:
        scale = width / height
        x_norm = (x_norm - 0.5) * scale + 0.5

    return x_norm, y_norm


def lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation between a and b with parameter t in [0, 1]."""
    return (1.0 - t) * a + t * b


def lerp_array(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    """Vectorized linear interpolation between arrays."""
    return (1.0 - t) * a + t * b


