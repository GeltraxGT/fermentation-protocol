"""Pipelines: the fermented pipeline and the fresh-only baseline.

``FermentationPipeline`` keeps one jar per entity, auto-stirs jars that are
due, and can discard spoiled jars. ``FreshProcessor`` is the baseline it is
measured against: the mean of the last few raw values, no memory, no
validation — fresh but noisy and defenceless against contamination.
"""

from __future__ import annotations

from collections import deque
from typing import Iterable

from .culture import StarterCulture
from .events import RawEvent
from .jar import Estimate, Jar


class FermentationPipeline:
    """Fermenting pipeline over per-entity jars.

    Args:
        culture: Starter culture for new jars (default: house culture).
        stir_interval: Auto-stir a jar when this many ticks have passed
            since its last stir. ``None`` means never stir (neglected).
        spoil_threshold: Spoilage at or above which ``discard_spoiled``
            removes a jar and ``stats`` counts it as spoiled.
    """

    def __init__(
        self,
        culture: StarterCulture | None = None,
        stir_interval: int | None = 10,
        spoil_threshold: float = 0.8,
    ) -> None:
        if stir_interval is not None and stir_interval <= 0:
            raise ValueError("stir_interval must be positive or None")
        if not 0.0 <= spoil_threshold <= 1.0:
            raise ValueError("spoil_threshold must be in [0, 1]")
        self.culture = culture if culture is not None else StarterCulture()
        self.stir_interval = stir_interval
        self.spoil_threshold = spoil_threshold
        self._jars: dict[str, Jar] = {}

    def ingest(self, events: Iterable[RawEvent], tick: int) -> None:
        """Feed events into their entities' jars, creating jars as needed
        (born at ``tick``)."""
        for event in events:
            jar = self._jars.get(event.entity)
            if jar is None:
                jar = Jar(event.entity, self.culture, born_tick=tick)
                self._jars[event.entity] = jar
            jar.add(event)

    def tick(self, tick: int) -> None:
        """Advance time: auto-stir every jar due (never, if neglected)."""
        if self.stir_interval is None:
            return
        for jar in self._jars.values():
            if tick - jar.last_stir_tick >= self.stir_interval:
                jar.stir(tick)

    def query(self, entity: str, tick: int) -> Estimate | None:
        """Estimate for ``entity``, or None if it has no jar."""
        jar = self._jars.get(entity)
        if jar is None:
            return None
        return jar.estimate(tick)

    def discard_spoiled(self, tick: int) -> int:
        """Remove jars at or above the spoil threshold; return the count."""
        spoiled = [
            entity
            for entity, jar in self._jars.items()
            if jar.spoilage(tick) >= self.spoil_threshold
        ]
        for entity in spoiled:
            del self._jars[entity]
        return len(spoiled)

    def stats(self, tick: int) -> dict:
        """Snapshot: jar count, spoiled count, mean maturity/spoilage
        (means are 0.0 when there are no jars)."""
        if not self._jars:
            return {
                "jars": 0,
                "spoiled": 0,
                "mean_maturity": 0.0,
                "mean_spoilage": 0.0,
            }
        maturities = [jar.maturity(tick) for jar in self._jars.values()]
        spoilages = [jar.spoilage(tick) for jar in self._jars.values()]
        return {
            "jars": len(self._jars),
            "spoiled": sum(1 for s in spoilages if s >= self.spoil_threshold),
            "mean_maturity": sum(maturities) / len(maturities),
            "mean_spoilage": sum(spoilages) / len(spoilages),
        }


class FreshProcessor:
    """Baseline: mean of the last ``window`` raw values per entity."""

    def __init__(self, window: int = 5) -> None:
        if window < 1:
            raise ValueError("window must be >= 1")
        self.window = window
        self._values: dict[str, deque[float]] = {}

    def ingest(self, events: Iterable[RawEvent], tick: int) -> None:
        for event in events:
            buf = self._values.get(event.entity)
            if buf is None:
                buf = deque(maxlen=self.window)
                self._values[event.entity] = buf
            buf.append(event.value)

    def query(self, entity: str, tick: int) -> float | None:
        """Mean of the entity's last ``window`` raw values, or None if the
        entity has never been seen."""
        buf = self._values.get(entity)
        if not buf:
            return None
        return sum(buf) / len(buf)
