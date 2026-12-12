"""Core tests for the ferment package (Slice A, per CONTRACT.md)."""

import math
import random
import unittest

from ferment import (
    Estimate,
    FermentationPipeline,
    FreshProcessor,
    Jar,
    RawEvent,
    StarterCulture,
    World,
    refine,
)


def rmse_pair(world_kwargs, ticks=80, stir_interval=10):
    """Run fermented vs fresh side by side; RMSE over the last 30 ticks."""
    world = World(**world_kwargs)
    fermented = FermentationPipeline(stir_interval=stir_interval)
    fresh = FreshProcessor()
    se_fermented = se_fresh = 0.0
    n = 0
    for t in range(ticks):
        events = world.events(t)
        fermented.ingest(events, t)
        fresh.ingest(events, t)
        fermented.tick(t)
        if t >= ticks - 30:
            for entity in world.entities:
                se_fermented += (fermented.query(entity, t).value - world.truth(entity, t)) ** 2
                se_fresh += (fresh.query(entity, t) - world.truth(entity, t)) ** 2
                n += 1
    return math.sqrt(se_fermented / n), math.sqrt(se_fresh / n)


class WorldTest(unittest.TestCase):
    def test_deterministic_given_seed(self):
        a, b = World(seed=7), World(seed=7)
        for t in range(5):
            self.assertEqual(a.events(t), b.events(t))
        self.assertEqual(a.truth("entity-3", 10), b.truth("entity-3", 10))

    def test_different_seed_differs(self):
        self.assertNotEqual(World(seed=1).events(0), World(seed=2).events(0))

    def test_no_global_rng_state(self):
        random.seed(1234)
        before = random.getstate()
        World(seed=9).events(0)
        self.assertEqual(random.getstate(), before)

    def test_truth_is_base_plus_drift(self):
        world = World(drift=0.25, seed=3)
        for entity in world.entities:
            self.assertAlmostEqual(
                world.truth(entity, 40) - world.truth(entity, 0), 10.0
            )
            self.assertAlmostEqual(
                world.truth(entity, 1) - world.truth(entity, 0), 0.25
            )

    def test_truth_stable_for_unknown_entity(self):
        self.assertEqual(
            World(seed=5).truth("mystery", 3), World(seed=5).truth("mystery", 3)
        )

    def test_events_shape_and_defaults(self):
        events = World(n_entities=4, seed=1).events(2, per_entity=2)
        self.assertEqual(len(events), 8)
        self.assertTrue(all(e.tick == 2 and e.source == "sensor" for e in events))
        self.assertEqual(
            [e.entity for e in events],
            ["entity-0"] * 2 + ["entity-1"] * 2 + ["entity-2"] * 2 + ["entity-3"] * 2,
        )

    def test_no_noise_no_contamination_equals_truth(self):
        world = World(noise=0.0, contamination=0.0, drift=0.1, seed=1)
        for event in world.events(5):
            self.assertEqual(event.value, world.truth(event.entity, 5))

    def test_contamination_gives_large_offsets(self):
        world = World(noise=0.0, contamination=1.0, seed=1)
        for event in world.events(0):
            offset = abs(event.value - world.truth(event.entity, 0))
            self.assertGreaterEqual(offset, 8.0)
            self.assertLessEqual(offset, 20.0)

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            World(contamination=1.5)
        with self.assertRaises(ValueError):
            World(noise=-1.0)
        with self.assertRaises(ValueError):
            World(n_entities=-1)
        with self.assertRaises(ValueError):
            World().events(0, per_entity=-1)

    def test_raw_event_frozen(self):
        event = RawEvent("entity-0", 1.0, 0)
        with self.assertRaises(Exception):
            event.value = 2.0


class RefineTest(unittest.TestCase):
    def setUp(self):
        self.culture = StarterCulture()

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            refine([], self.culture, 0.5)

    def test_single_value(self):
        self.assertEqual(refine([4.0], self.culture, 0.0), 4.0)

    def test_outlier_rejected(self):
        values = [9.8, 10.1, 10.0, 9.9, 10.2, 10.0, 90.0]
        result = refine(values, self.culture, 0.5)
        self.assertAlmostEqual(result, 10.0, delta=0.2)
        self.assertLess(result, sum(values) / len(values) - 5)

    def test_strictness_grows_with_maturity(self):
        # Spread ~1 sigma around 0 plus one borderline value at 4: kept by a
        # young jar, rejected by a mature one.
        values = [-2, -1, 0, 1, 2] * 4 + [4.0]
        young = refine(values, self.culture, 0.0)
        mature = refine(values, self.culture, 1.0)
        self.assertGreater(young, 0.1)
        self.assertAlmostEqual(mature, 0.0, delta=0.05)

    def test_shrinks_toward_median(self):
        # Survivors 0..3 (mean 1.5), median 2, outlier 100 rejected:
        # result sits between survivor mean and median.
        result = refine([0, 1, 2, 3, 100], self.culture, 0.0)
        self.assertGreater(result, 1.5)
        self.assertLess(result, 2.0)
        no_prior = refine(
            [0, 1, 2, 3, 100], StarterCulture(prior_weight=0.0), 0.0
        )
        self.assertAlmostEqual(no_prior, 1.5)

    def test_zero_mad_consensus(self):
        self.assertEqual(refine([5, 5, 5, 5, 500], self.culture, 0.5), 5.0)

    def test_culture_validation(self):
        with self.assertRaises(ValueError):
            StarterCulture(outlier_k=0)
        with self.assertRaises(ValueError):
            StarterCulture(prior_weight=-1)
        with self.assertRaises(ValueError):
            StarterCulture(activity=-0.1)


class JarTest(unittest.TestCase):
    def setUp(self):
        self.culture = StarterCulture()

    def make_jar(self, values, born_tick=0):
        jar = Jar("entity-0", self.culture, born_tick=born_tick)
        for i, v in enumerate(values):
            jar.add(RawEvent("entity-0", v, born_tick + i))
        return jar

    def test_empty_estimate_value_none(self):
        estimate = Jar("entity-0", self.culture).estimate(0)
        self.assertIsInstance(estimate, Estimate)
        self.assertIsNone(estimate.value)
        self.assertEqual(estimate.n, 0)
        self.assertEqual(estimate.maturity, 0.0)

    def test_estimate_fields(self):
        jar = self.make_jar([10.0, 10.2, 9.8, 10.1])
        estimate = jar.estimate(1)
        self.assertAlmostEqual(estimate.value, 10.0, delta=0.2)
        self.assertEqual(estimate.n, 4)
        self.assertGreater(estimate.maturity, 0.0)
        self.assertGreaterEqual(estimate.spoilage, 0.0)

    def test_entity_mismatch_raises(self):
        jar = Jar("entity-0", self.culture)
        with self.assertRaises(ValueError):
            jar.add(RawEvent("entity-1", 1.0, 0))

    def test_maturity_bounds_and_growth(self):
        jar = self.make_jar([1.0] * 30)
        maturities = [jar.maturity(t) for t in (0, 5, 20, 60, 500, 100000)]
        self.assertTrue(all(0.0 <= m < 1.0 for m in maturities))
        self.assertEqual(maturities, sorted(maturities))
        self.assertGreater(maturities[3], maturities[1])
        # More events at the same tick means more maturity.
        small = self.make_jar([1.0] * 3)
        self.assertGreater(jar.maturity(10), small.maturity(10))
        # Before birth, age clamps at zero.
        self.assertGreaterEqual(jar.maturity(-100), 0.0)

    def test_spoilage_bounds_and_neglect_growth(self):
        jar = self.make_jar([10.0, 10.1, 9.9] * 10)
        spoilages = [jar.spoilage(t) for t in (0, 10, 30, 60, 1000)]
        self.assertTrue(all(0.0 <= s <= 1.0 for s in spoilages))
        self.assertEqual(spoilages, sorted(spoilages))
        self.assertFalse(jar.is_spoiled(10))
        self.assertTrue(jar.is_spoiled(60))

    def test_spoilage_grows_with_outlier_fraction(self):
        clean = self.make_jar([10.0, 10.1, 9.9, 10.2, 9.8] * 6)
        dirty = self.make_jar([10.0, 10.1, 9.9, 10.2, 9.8, 80.0] * 5)
        self.assertGreater(dirty.spoilage(5), clean.spoilage(5))

    def test_stir_resets_neglect_and_drops_outliers(self):
        jar = self.make_jar([10.0, 10.1, 9.9, 10.2, 9.8] * 4 + [90.0, -70.0])
        before = jar.spoilage(30)
        dropped = jar.stir(30)
        self.assertEqual(dropped, 2)
        self.assertEqual(len(jar), 20)
        self.assertLess(jar.spoilage(30), before)
        self.assertFalse(jar.is_spoiled(30))
        self.assertEqual(jar.last_stir_tick, 30)

    def test_stir_empty_jar(self):
        jar = Jar("entity-0", self.culture)
        self.assertEqual(jar.stir(10), 0)
        self.assertEqual(jar.last_stir_tick, 10)


class PipelineTest(unittest.TestCase):
    def test_query_unknown_entity_none(self):
        self.assertIsNone(FermentationPipeline().query("nope", 0))
        self.assertIsNone(FreshProcessor().query("nope", 0))

    def test_ingest_and_query(self):
        pipeline = FermentationPipeline()
        pipeline.ingest([RawEvent("entity-0", 10.0, 0), RawEvent("entity-0", 10.4, 0)], 0)
        estimate = pipeline.query("entity-0", 0)
        self.assertAlmostEqual(estimate.value, 10.2, delta=0.2)
        self.assertEqual(estimate.n, 2)

    def test_stats_empty_and_populated(self):
        pipeline = FermentationPipeline()
        self.assertEqual(
            pipeline.stats(0),
            {"jars": 0, "spoiled": 0, "mean_maturity": 0.0, "mean_spoilage": 0.0},
        )
        world = World(seed=1)
        for t in range(20):
            pipeline.ingest(world.events(t), t)
            pipeline.tick(t)
        stats = pipeline.stats(19)
        self.assertEqual(stats["jars"], 8)
        self.assertEqual(stats["spoiled"], 0)
        self.assertGreater(stats["mean_maturity"], 0.0)
        self.assertLess(stats["mean_spoilage"], 0.8)

    def test_auto_stir_keeps_jars_fresh_neglect_spoils(self):
        world = World(seed=2)
        tended = FermentationPipeline(stir_interval=10)
        neglected = FermentationPipeline(stir_interval=None)
        for t in range(80):
            events = world.events(t)
            tended.ingest(events, t)
            neglected.ingest(events, t)
            tended.tick(t)
            neglected.tick(t)
        self.assertEqual(tended.stats(79)["spoiled"], 0)
        self.assertEqual(neglected.stats(79)["spoiled"], 8)
        self.assertGreater(
            neglected.stats(79)["mean_spoilage"], tended.stats(79)["mean_spoilage"]
        )

    def test_discard_spoiled(self):
        world = World(seed=2)
        pipeline = FermentationPipeline(stir_interval=None)
        for t in range(80):
            pipeline.ingest(world.events(t), t)
        self.assertEqual(pipeline.discard_spoiled(79), 8)
        self.assertEqual(pipeline.stats(79)["jars"], 0)
        self.assertIsNone(pipeline.query("entity-0", 79))
        self.assertEqual(pipeline.discard_spoiled(79), 0)

    def test_pipeline_validation(self):
        with self.assertRaises(ValueError):
            FermentationPipeline(stir_interval=0)
        with self.assertRaises(ValueError):
            FermentationPipeline(spoil_threshold=1.5)
        with self.assertRaises(ValueError):
            FreshProcessor(window=0)


class FreshProcessorTest(unittest.TestCase):
    def test_window_mean_and_eviction(self):
        fresh = FreshProcessor(window=3)
        for i, v in enumerate([1.0, 2.0, 3.0, 4.0, 5.0]):
            fresh.ingest([RawEvent("entity-0", v, i)], i)
        self.assertEqual(fresh.query("entity-0", 4), 4.0)  # mean of 3,4,5

    def test_per_entity_isolation(self):
        fresh = FreshProcessor()
        fresh.ingest([RawEvent("a", 10.0, 0), RawEvent("b", 20.0, 0)], 0)
        self.assertEqual(fresh.query("a", 0), 10.0)
        self.assertEqual(fresh.query("b", 0), 20.0)


class TradeOffTest(unittest.TestCase):
    """The measured freshness-vs-maturity trade-off the design is tuned for."""

    def test_fermented_beats_fresh_when_stable(self):
        fermented, fresh = rmse_pair({"seed": 42})
        self.assertLess(fermented, fresh)

    def test_fermented_beats_fresh_when_contaminated(self):
        fermented, fresh = rmse_pair({"seed": 42, "contamination": 0.2})
        self.assertLess(fermented, fresh / 3)

    def test_fermented_lags_under_fast_drift(self):
        fermented, fresh = rmse_pair({"seed": 42, "drift": 0.2})
        self.assertGreater(fermented, fresh * 3)


if __name__ == "__main__":
    unittest.main()
