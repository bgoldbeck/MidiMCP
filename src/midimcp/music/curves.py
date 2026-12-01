"""Curve shapes for automation: one call draws a sweep, a swell or an LFO."""

from __future__ import annotations

import math
from typing import Final, Literal

Shape = Literal["linear", "exponential", "sine", "triangle", "square", "steps"]
SHAPES: Final = ("linear", "exponential", "sine", "triangle", "square", "steps")


def shape_value(shape: str, x: float, low: float, high: float, cycles: float, steps: int) -> float:
    """The value at ``x`` (0..1 across the range) going from ``low`` toward ``high``."""
    if shape == "linear":
        return low + (high - low) * x
    if shape == "exponential":
        if low > 0 and high > 0:
            return low * (high / low) ** x  # even steps in ratio: right for Hz and gain
        return low + (high - low) * x * x
    phase = (x * cycles) % 1.0
    if shape == "sine":
        return low + (high - low) * (1 - math.cos(2 * math.pi * x * cycles)) / 2
    if shape == "triangle":
        return low + (high - low) * (1 - abs(1 - 2 * phase))
    if shape == "square":
        return low if phase < 0.5 else high
    if shape == "steps":
        index = min(steps - 1, int(x * steps))
        return low + (high - low) * index / max(steps - 1, 1)
    raise ValueError(f"shape must be one of {', '.join(SHAPES)}")


def curve_points(
    start: int,
    end: int,
    shape: str,
    low: float,
    high: float,
    *,
    cycles: float = 1.0,
    steps: int = 4,
    resolution: int = 120,
) -> list[tuple[int, float]]:
    """Points every ``resolution`` ticks over ``[start, end)``, the last at ``end - 1``."""
    if shape not in SHAPES:
        raise ValueError(f"shape must be one of {', '.join(SHAPES)}")
    if end - start < 2:
        raise ValueError("the range must be at least 2 ticks long")
    ticks = [*range(start, end - 1, resolution), end - 1]
    span = end - 1 - start
    return [
        (tick, shape_value(shape, (tick - start) / span, low, high, cycles, steps))
        for tick in ticks
    ]
