"""The range of a scale taken from the data. Same steps in the browser: web/sdk/src/style/domain.ts."""

from __future__ import annotations

import math
from collections.abc import Iterable

#: At least this many steps between the ends of a rounded range.
STEPS = 40


def robust_domain(
    lows: Iterable[float], highs: Iterable[float], factor: float, log: bool
) -> tuple[float, float] | None:
    """1st percentile of ``lows`` to 99th of ``highs``, rounded in the unit of the legend.

    A few wrong altitudes, such as 99,000 ft, then do not use up the scale. ``factor`` leads to that unit; the result
    is in the unit of the values. None if there are no values.
    """
    low, high = _percentile(lows, 0.01, log), _percentile(highs, 0.99, log)
    if low is None or high is None or low > high:
        return None
    low, high = low * factor, high * factor
    if low == high:
        high = low * 10 if log else low + 1
    if not log:
        if abs(low) <= 0.1 * high:
            low = 0.0
        step = _round_step((high - low) / STEPS)
        low, high = _round_half_up(low / step) * step, _round_half_up(high / step) * step
    return low / factor, high / factor


def scale_index(value: float, domain: tuple[float, float], log: bool) -> int:
    """Which of the 256 colours a value has. Values outside the domain get the colour of the nearest end."""
    low, high = domain
    if log and value <= 0:
        return 0
    share = math.log(value / low) / math.log(high / low) if log else (value - low) / (high - low)
    return _round_half_up(min(1.0, max(0.0, share)) * 255)


def _percentile(values: Iterable[float], share: float, positive: bool) -> float | None:
    usable = sorted(value for value in values if math.isfinite(value) and (value > 0 or not positive))
    if not usable:
        return None
    position = share * (len(usable) - 1)
    below = math.floor(position)
    start, end = usable[below], usable[min(below + 1, len(usable) - 1)]
    return start + (end - start) * (position - below)


def _round_step(size: float) -> float:
    """The largest of 1, 2, 5, 10, 20, 50 ... that is not above ``size``."""
    power = 10.0 ** math.floor(math.log10(size))
    digit = size / power
    return (10 if digit >= 10 else 5 if digit >= 5 else 2 if digit >= 2 else 1) * power


def _round_half_up(value: float) -> int:
    """As JavaScript does. Python would round 0.5 and 2.5 to the even neighbour."""
    return math.floor(value + 0.5)
