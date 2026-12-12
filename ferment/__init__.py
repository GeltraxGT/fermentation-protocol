"""Fermentation Protocol: data improves with age (simulation).

Raw events ferment in per-entity jars under a starter culture's seed rules;
neglected or contaminated batches spoil. See CONTRACT.md.
"""

from .culture import StarterCulture, refine
from .events import RawEvent, World
from .jar import Estimate, Jar
from .pipeline import FermentationPipeline, FreshProcessor

__all__ = [
    "RawEvent",
    "World",
    "StarterCulture",
    "refine",
    "Jar",
    "Estimate",
    "FermentationPipeline",
    "FreshProcessor",
]
