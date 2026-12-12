"""Raw events and the simulated world that produces them.

Simulation only. A ``World`` holds a hidden ground truth per entity
(``base + drift * tick``) and emits noisy observations of it. A configurable
fraction of observations are contaminated with large offsets. Everything is
deterministic given the seed and uses private ``random.Random`` instances,
never the global RNG.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass


@dataclass(frozen=True)
class RawEvent:
    """One raw observation of an entity at a tick."""

    entity: str
    value: float
    tick: int
    source: str = "sensor"


class World:
    """Deterministic simulated ground truth plus noisy event generation.

    Args:
        n_entities: Number of entities, named ``entity-0`` .. ``entity-(n-1)``.
        drift: Per-tick change applied to every entity's truth.
        noise: Standard deviation of Gaussian observation noise.
        contamination: Probability in [0, 1] that an event is contaminated
            with a large offset (8-20 noise scales, random sign).
        seed: Seed for the world's private RNGs.
    """

    def __init__(
        self,
        n_entities: int = 8,
        drift: float = 0.0,
        noise: float = 1.0,
        contamination: float = 0.0,
        seed: int = 42,
    ) -> None:
        if n_entities < 0:
            raise ValueError("n_entities must be >= 0")
        if noise < 0:
            raise ValueError("noise must be >= 0")
        if not 0.0 <= contamination <= 1.0:
            raise ValueError("contamination must be in [0, 1]")
        self.n_entities = n_entities
        self.drift = drift
        self.noise = noise
        self.contamination = contamination
        self.seed = seed
        self._entities = [f"entity-{i}" for i in range(n_entities)]
        # Separate RNG for bases so event noise is not correlated with them.
        base_rng = random.Random(seed ^ 0x5EED)
        self._bases = {e: base_rng.uniform(0.0, 100.0) for e in self._entities}
        self._rng = random.Random(seed)

    @property
    def entities(self) -> list[str]:
        """Entity names, in generation order."""
        return list(self._entities)

    def _base(self, entity: str) -> float:
        base = self._bases.get(entity)
        if base is not None:
            return base
        # Unknown entity: derive a stable base from seed + name (hashlib,
        # not the salted builtin hash, so it is reproducible across runs).
        digest = hashlib.sha256(f"{self.seed}:{entity}".encode()).digest()
        return int.from_bytes(digest[:8], "big") / 2**64 * 100.0

    def truth(self, entity: str, tick: int) -> float:
        """Ground-truth value of ``entity`` at ``tick``: base + drift*tick."""
        return self._base(entity) + self.drift * tick

    def events(self, tick: int, per_entity: int = 3) -> list[RawEvent]:
        """Observed events at ``tick``: truth + Gaussian noise, plus large
        offsets on a ``contamination`` fraction of events."""
        if per_entity < 0:
            raise ValueError("per_entity must be >= 0")
        offset_scale = max(self.noise, 1.0)
        out: list[RawEvent] = []
        for entity in self._entities:
            truth = self.truth(entity, tick)
            for _ in range(per_entity):
                value = truth + self._rng.gauss(0.0, self.noise)
                if self._rng.random() < self.contamination:
                    sign = 1.0 if self._rng.random() < 0.5 else -1.0
                    value += sign * self._rng.uniform(8.0, 20.0) * offset_scale
                out.append(RawEvent(entity=entity, value=value, tick=tick))
        return out
