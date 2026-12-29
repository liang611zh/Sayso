"""Screenshot sizing and coordinate mapping.

The computer-use toolset rejects images over the model's limits instead of
downscaling them, so every screenshot is sized here and the scale is kept to
map the model's coordinates back to the real screen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ImageBudget:
    max_edge: int
    max_tokens: int


# Smaller images mean fewer input tokens and faster turns. The default.
FAST = ImageBudget(max_edge=1568, max_tokens=1568)
# The largest image current models accept; use when small text matters.
DETAILED = ImageBudget(max_edge=2576, max_tokens=4784)

BUDGETS = {"fast": FAST, "detailed": DETAILED}


def _fits(w: int, h: int, budget: ImageBudget) -> bool:
    tw, th = math.ceil(w / 28), math.ceil(h / 28)
    return tw * 28 <= budget.max_edge and th * 28 <= budget.max_edge and tw * th <= budget.max_tokens


def resized_size(width: int, height: int, budget: ImageBudget = FAST) -> tuple[int, int]:
    """The largest aspect-preserving size that fits the budget.

    Python's round() sends exact halves to the even neighbour, as the API does.
    """
    if width <= 0 or height <= 0:
        return max(width, 1), max(height, 1)
    if _fits(width, height, budget):
        return width, height
    if height > width:
        h, w = resized_size(height, width, budget)
        return w, h
    aspect = width / height
    lo, hi = 1, width  # lo always fits; hi never fits
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if _fits(mid, max(round(mid / aspect), 1), budget):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


@dataclass(frozen=True)
class Mapping:
    """Maps screenshot pixels (what the model sees) to screen coordinates (what the OS uses)."""

    left: float
    top: float
    width: float
    height: float
    shot_width: int
    shot_height: int

    def contains(self, x: float, y: float) -> bool:
        return 0 <= x <= self.shot_width and 0 <= y <= self.shot_height

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        sx = self.left + x * self.width / self.shot_width
        sy = self.top + y * self.height / self.shot_height
        # Keep the point strictly inside the display.
        sx = min(max(sx, self.left), self.left + self.width - 1)
        sy = min(max(sy, self.top), self.top + self.height - 1)
        return round(sx), round(sy)

    def to_shot(self, sx: float, sy: float) -> tuple[int, int]:
        return (
            round((sx - self.left) * self.shot_width / self.width),
            round((sy - self.top) * self.shot_height / self.height),
        )
