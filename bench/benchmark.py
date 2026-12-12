#!/usr/bin/env python3
"""Benchmark: fresh vs fermented vs neglected, measured against truth.

Simulation only. Four scenarios (stable, drifting, contaminated,
neglected) with fixed seeds; in each, the identical event stream feeds
a FreshProcessor, a tended FermentationPipeline (stir every 10 ticks),
and a neglected one (never stirred). Metrics over time: query RMSE vs
the world's hidden truth, spoilage rate, mean maturity, mean spoilage.

Writes bench/results.json (or --output PATH) and prints a table.
Reproducible: fixed seeds, no timestamps, so re-runs are byte-identical.

Exit codes: 0 success, 2 core `ferment` package missing, 1 other failure.
Never fabricates numbers: without the core it refuses to run.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from ferment import FermentationPipeline, FreshProcessor, World
except ImportError:  # core missing: main() exits 2, nothing is invented
    FermentationPipeline = FreshProcessor = World = None

SEEDS = (42, 43, 44)
TICKS = 80
N_ENTITIES = 8
PER_ENTITY = 3
NOISE = 1.0
STIR_INTERVAL = 10
FINAL_WINDOW = 30  # final RMSE is pooled over the last this many ticks
SAMPLE_EVERY = 10

SCENARIOS = {
    "stable": {
        "description": "No drift, no contamination: the maturity dividend.",
        "drift": 0.0,
        "contamination": 0.0,
    },
    "drifting": {
        "description": "Truth drifts 0.2/tick: a remembering jar lags.",
        "drift": 0.2,
        "contamination": 0.0,
    },
    "contaminated": {
        "description": "20% of events carry large offsets.",
        "drift": 0.0,
        "contamination": 0.2,
    },
    "neglected": {
        "description": "10% contamination; tended vs never-stirred jars.",
        "drift": 0.0,
        "contamination": 0.1,
    },
}

PROCESSORS = ("fresh", "fermented", "neglected")


def _rmse(squared_error: float, n: int) -> float:
    return math.sqrt(squared_error / n) if n else float("nan")


def run_scenario(name: str, params: dict, ticks: int = TICKS,
                 seeds: tuple = SEEDS) -> dict:
    """Run one scenario across all seeds; pooled RMSE, averaged jar stats."""
    sample_ticks = list(range(SAMPLE_EVERY - 1, ticks, SAMPLE_EVERY))
    if sample_ticks[-1] != ticks - 1:
        sample_ticks.append(ticks - 1)
    # Per sample tick: squared error + count per processor, jar stats sums.
    series_acc = {
        t: {"se": dict.fromkeys(PROCESSORS, 0.0), "n": 0,
            "fermented_maturity": 0.0, "fermented_spoilage": 0.0,
            "fermented_spoiled_rate": 0.0, "neglected_spoilage": 0.0,
            "neglected_spoiled_rate": 0.0}
        for t in sample_ticks
    }
    final_se = dict.fromkeys(PROCESSORS, 0.0)
    final_n = 0

    for seed in seeds:
        world = World(n_entities=N_ENTITIES, drift=params["drift"],
                      noise=NOISE, contamination=params["contamination"],
                      seed=seed)
        fresh = FreshProcessor()
        fermented = FermentationPipeline(stir_interval=STIR_INTERVAL)
        neglected = FermentationPipeline(stir_interval=None)
        for t in range(ticks):
            events = world.events(t, per_entity=PER_ENTITY)
            fresh.ingest(events, t)
            fermented.ingest(events, t)
            neglected.ingest(events, t)
            fermented.tick(t)
            neglected.tick(t)  # no-op by design; called for symmetry

            if t >= ticks - FINAL_WINDOW or t in series_acc:
                errors = dict.fromkeys(PROCESSORS, 0.0)
                for entity in world.entities:
                    truth = world.truth(entity, t)
                    errors["fresh"] += (fresh.query(entity, t) - truth) ** 2
                    errors["fermented"] += (
                        fermented.query(entity, t).value - truth) ** 2
                    errors["neglected"] += (
                        neglected.query(entity, t).value - truth) ** 2
                if t >= ticks - FINAL_WINDOW:
                    for proc in PROCESSORS:
                        final_se[proc] += errors[proc]
                    final_n += len(world.entities)
                if t in series_acc:
                    acc = series_acc[t]
                    for proc in PROCESSORS:
                        acc["se"][proc] += errors[proc]
                    acc["n"] += len(world.entities)
                    f_stats = fermented.stats(t)
                    n_stats = neglected.stats(t)
                    acc["fermented_maturity"] += f_stats["mean_maturity"]
                    acc["fermented_spoilage"] += f_stats["mean_spoilage"]
                    acc["fermented_spoiled_rate"] += (
                        f_stats["spoiled"] / f_stats["jars"])
                    acc["neglected_spoilage"] += n_stats["mean_spoilage"]
                    acc["neglected_spoiled_rate"] += (
                        n_stats["spoiled"] / n_stats["jars"])

    n_seeds = len(seeds)
    series = []
    for t in sample_ticks:
        acc = series_acc[t]
        series.append({
            "tick": t,
            "rmse": {p: round(_rmse(acc["se"][p], acc["n"]), 4)
                     for p in PROCESSORS},
            "fermented_mean_maturity": round(
                acc["fermented_maturity"] / n_seeds, 4),
            "fermented_mean_spoilage": round(
                acc["fermented_spoilage"] / n_seeds, 4),
            "fermented_spoiled_rate": round(
                acc["fermented_spoiled_rate"] / n_seeds, 4),
            "neglected_mean_spoilage": round(
                acc["neglected_spoilage"] / n_seeds, 4),
            "neglected_spoiled_rate": round(
                acc["neglected_spoiled_rate"] / n_seeds, 4),
        })
    last = series[-1]
    return {
        "description": params["description"],
        "world": {"drift": params["drift"], "noise": NOISE,
                  "contamination": params["contamination"]},
        "final_window_ticks": FINAL_WINDOW,
        "final_rmse": {p: round(_rmse(final_se[p], final_n), 4)
                       for p in PROCESSORS},
        "final": {
            "tick": last["tick"],
            "fermented_mean_maturity": last["fermented_mean_maturity"],
            "fermented_mean_spoilage": last["fermented_mean_spoilage"],
            "fermented_spoiled_rate": last["fermented_spoiled_rate"],
            "neglected_mean_spoilage": last["neglected_mean_spoilage"],
            "neglected_spoiled_rate": last["neglected_spoiled_rate"],
        },
        "series": series,
    }


def run_benchmark(ticks: int = TICKS, seeds: tuple = SEEDS) -> dict:
    """Run all scenarios. Raises RuntimeError if the core is missing."""
    if World is None:
        raise RuntimeError("core `ferment` package is missing")
    return {
        "simulation": True,
        "note": ("Synthetic simulation with known ground truth; numbers "
                 "are exact for these seeds/parameters, indicative only "
                 "beyond them. See SPEC.md section 11."),
        "config": {
            "seeds": list(seeds),
            "ticks": ticks,
            "n_entities": N_ENTITIES,
            "events_per_entity_per_tick": PER_ENTITY,
            "noise": NOISE,
            "stir_interval": STIR_INTERVAL,
            "processors": {
                "fresh": "FreshProcessor(window=5), mean of last 5 raw values",
                "fermented": "FermentationPipeline(stir_interval=10)",
                "neglected": "FermentationPipeline(stir_interval=None), never stirred",
            },
        },
        "scenarios": {
            name: run_scenario(name, params, ticks=ticks, seeds=seeds)
            for name, params in SCENARIOS.items()
        },
    }


def print_table(results: dict) -> None:
    cfg = results["config"]
    print("Fermentation Protocol benchmark (simulation, fixed seeds "
          f"{cfg['seeds']}, {cfg['ticks']} ticks, "
          f"{cfg['n_entities']} entities)")
    print(f"Final RMSE pooled over last {FINAL_WINDOW} ticks; "
          "spoilage/maturity at final tick.\n")
    header = (f"{'scenario':<14} {'fresh':>8} {'fermented':>10} "
              f"{'neglected':>10} {'maturity':>9} {'spoilage':>9} "
              f"{'spoiled':>8} {'negl.spoiled':>13}")
    print(header)
    print("-" * len(header))
    for name, sc in results["scenarios"].items():
        rmse, fin = sc["final_rmse"], sc["final"]
        print(f"{name:<14} {rmse['fresh']:>8.3f} {rmse['fermented']:>10.3f} "
              f"{rmse['neglected']:>10.3f} "
              f"{fin['fermented_mean_maturity']:>9.3f} "
              f"{fin['fermented_mean_spoilage']:>9.3f} "
              f"{fin['fermented_spoiled_rate']:>8.2f} "
              f"{fin['neglected_spoiled_rate']:>13.2f}")
    print("\nRMSE over time (fresh / fermented / neglected):")
    for name, sc in results["scenarios"].items():
        points = "  ".join(
            f"t{s['tick']}: {s['rmse']['fresh']:.2f}/"
            f"{s['rmse']['fermented']:.2f}/{s['rmse']['neglected']:.2f}"
            for s in sc["series"])
        print(f"  {name:<14} {points}")


def main(argv: list | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    output = REPO_ROOT / "bench" / "results.json"
    ticks = TICKS
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            print(__doc__.strip())
            print("\nUsage: benchmark.py [--output PATH] [--ticks N]")
            return 0
        if arg == "--output" and i + 1 < len(argv):
            output = Path(argv[i + 1])
            i += 2
        elif arg == "--ticks" and i + 1 < len(argv):
            try:
                ticks = int(argv[i + 1])
            except ValueError:
                print(f"error: --ticks needs an integer, got {argv[i+1]!r}",
                      file=sys.stderr)
                return 1
            if ticks < FINAL_WINDOW + 1:
                print(f"error: --ticks must be > {FINAL_WINDOW}",
                      file=sys.stderr)
                return 1
            i += 2
        else:
            print(f"error: unknown argument {arg!r}", file=sys.stderr)
            print("Usage: benchmark.py [--output PATH] [--ticks N]",
                  file=sys.stderr)
            return 1

    if World is None:
        print("error: core `ferment` package is missing; "
              "refusing to fabricate benchmark numbers", file=sys.stderr)
        return 2
    try:
        results = run_benchmark(ticks=ticks)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(results, indent=2) + "\n",
                          encoding="utf-8")
    except Exception as exc:  # real failure, reported as such
        print(f"error: benchmark failed: {exc}", file=sys.stderr)
        return 1
    print_table(results)
    print(f"\nWrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
