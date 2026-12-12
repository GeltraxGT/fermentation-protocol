"""Starter cultures: the seed rules that refine raw values into knowledge.

A culture is a small set of parameters. ``refine`` applies them as robust
aggregation: median-centred outlier rejection (MAD-scaled), then the mean of
the survivors shrunk toward the median. Rejection strictness grows with the
jar's maturity — a young batch is lenient about what it accepts, a mature
one is picky.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class StarterCulture:
    """Seed rules for fermentation.

    Args:
        name: Label for the culture.
        prior_weight: Pseudo-count of the median when shrinking the survivor
            mean toward it. 0 disables shrinkage.
        outlier_k: Base rejection width, in robust (MAD-derived) sigmas,
            before the maturity adjustment.
        activity: How fast jars fed by this culture mature with age.
    """

    name: str = "house"
    prior_weight: float = 2.0
    outlier_k: float = 2.5
    activity: float = 0.15

    def __post_init__(self) -> None:
        if self.prior_weight < 0:
            raise ValueError("prior_weight must be >= 0")
        if self.outlier_k <= 0:
            raise ValueError("outlier_k must be > 0")
        if self.activity < 0:
            raise ValueError("activity must be >= 0")


def _median_and_scale(values: list[float]) -> tuple[float, float]:
    """Median and MAD-derived robust sigma estimate (1.4826 * MAD)."""
    median = statistics.median(values)
    mad = statistics.median([abs(v - median) for v in values])
    return median, 1.4826 * mad


def _survivors(values: list[float], k: float) -> list[float]:
    """Values within ``k`` robust sigmas of the median.

    With zero MAD (at least half the values identical), only values equal to
    the median survive — the batch has a clear consensus and anything else
    is treated as contamination. The median itself always survives, so the
    result is never empty for non-empty input.
    """
    median, scale = _median_and_scale(values)
    if scale == 0.0:
        return [v for v in values if v == median]
    threshold = k * scale
    return [v for v in values if abs(v - median) <= threshold]


def _effective_k(culture: StarterCulture, maturity: float) -> float:
    """Rejection width at a given maturity: 1.5x outlier_k when newborn,
    tightening linearly to 0.5x outlier_k at full maturity."""
    m = min(1.0, max(0.0, maturity))
    return culture.outlier_k * (1.5 - m)


def refine(values: Iterable[float], culture: StarterCulture, maturity: float) -> float:
    """Robustly aggregate ``values`` under ``culture`` at ``maturity``.

    Median-centred outlier rejection whose strictness grows with maturity,
    then the mean of survivors shrunk toward the median by ``prior_weight``
    pseudo-observations at the median.

    Raises:
        ValueError: If ``values`` is empty.
    """
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("refine() requires at least one value")
    median, _ = _median_and_scale(vals)
    survivors = _survivors(vals, _effective_k(culture, maturity))
    return (sum(survivors) + culture.prior_weight * median) / (
        len(survivors) + culture.prior_weight
    )
