"""Jars: one fermenting batch per entity.

A jar accumulates every event it is fed. Age and event count grow its
maturity; neglect (ticks since the last stir) and the observed outlier
fraction grow its spoilage. Stirring is validation: it resets the neglect
clock and drops detected outliers. Because a jar remembers its whole
history, its estimate is very accurate when the truth is stable or
contaminated, but lags when the truth drifts fast — that freshness-vs-
maturity trade-off is the point of the simulation.
"""

from __future__ import annotations

import math
from typing import NamedTuple

from .culture import StarterCulture, _effective_k, _median_and_scale, refine
from .events import RawEvent

SPOIL_THRESHOLD = 0.8


class Estimate(NamedTuple):
    """A jar's current estimate. ``value`` is None only if it has no events."""

    value: float | None
    maturity: float
    spoilage: float
    n: int


class Jar:
    """A fermenting batch for one entity, fed by one starter culture."""

    def __init__(
        self, entity: str, culture: StarterCulture, born_tick: int = 0
    ) -> None:
        self.entity = entity
        self.culture = culture
        self.born_tick = born_tick
        self.last_stir_tick = born_tick
        self._events: list[RawEvent] = []

    def __len__(self) -> int:
        return len(self._events)

    def add(self, event: RawEvent) -> None:
        """Feed one event into the jar."""
        if event.entity != self.entity:
            raise ValueError(
                f"jar for {self.entity!r} cannot accept event for {event.entity!r}"
            )
        self._events.append(event)

    def stir(self, tick: int) -> int:
        """Validate the batch: reset the neglect clock and drop detected
        outliers (same maturity-tightened criterion as ``refine``).
        Returns the number of events dropped."""
        self.last_stir_tick = tick
        if not self._events:
            return 0
        values = [e.value for e in self._events]
        median, scale = _median_and_scale(values)
        k = _effective_k(self.culture, self.maturity(tick))
        if scale == 0.0:
            kept = [e for e in self._events if e.value == median]
        else:
            threshold = k * scale
            kept = [e for e in self._events if abs(e.value - median) <= threshold]
        dropped = len(self._events) - len(kept)
        self._events = kept
        return dropped

    def maturity(self, tick: int) -> float:
        """Maturity in [0, 1): grows with age * activity and event count,
        saturating exponentially. With the default culture and 3 events per
        tick it reaches ~0.45 by tick 20 and ~0.83 by tick 60."""
        age = max(0, tick - self.born_tick)
        exposure = (age * self.culture.activity + 0.05 * len(self._events)) / 10.0
        return min(1.0 - math.exp(-exposure), 1.0 - 1e-12)

    def _outlier_fraction(self) -> float:
        """Fraction of held events beyond outlier_k robust sigmas of the
        median. Near zero for clean Gaussian data; tracks contamination."""
        if not self._events:
            return 0.0
        values = [e.value for e in self._events]
        median, scale = _median_and_scale(values)
        if scale == 0.0:
            outliers = sum(1 for v in values if v != median)
        else:
            threshold = self.culture.outlier_k * scale
            outliers = sum(1 for v in values if abs(v - median) > threshold)
        return outliers / len(values)

    def spoilage(self, tick: int) -> float:
        """Spoilage in [0, 1]: grows with neglect (ticks since stir, time
        constant 20 ticks) and observed outlier fraction. A clean jar
        stirred every 10 ticks peaks near 0.39; a clean jar never stirred
        crosses 0.8 around tick 32 after birth; contamination accelerates
        spoilage but a stirred contaminated jar stays below 0.8."""
        neglect = max(0, tick - self.last_stir_tick)
        exponent = neglect / 20.0 + 2.0 * self._outlier_fraction()
        return 1.0 - math.exp(-exponent)

    def is_spoiled(self, tick: int) -> bool:
        """True when spoilage has reached 0.8."""
        return self.spoilage(tick) >= SPOIL_THRESHOLD

    def estimate(self, tick: int) -> Estimate:
        """Current refined estimate; ``value`` is None only with no events."""
        maturity = self.maturity(tick)
        spoilage = self.spoilage(tick)
        if not self._events:
            return Estimate(value=None, maturity=maturity, spoilage=spoilage, n=0)
        value = refine([e.value for e in self._events], self.culture, maturity)
        return Estimate(
            value=value, maturity=maturity, spoilage=spoilage, n=len(self._events)
        )
