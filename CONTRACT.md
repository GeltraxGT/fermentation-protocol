# Fermentation Protocol — binding contract

Data improves with age: raw events ferment into refined knowledge via starter
cultures (seed rules); neglected or contaminated batches spoil. Freshness vs
maturity trade-off, measured. Python stdlib only. Simulation, labelled as
simulation everywhere. GeltraxGT only, MIT, no fabricated numbers.

## Core API (package `ferment`, Slice A owns)
- `ferment/events.py`: `RawEvent(entity: str, value: float, tick: int,
  source: str = "sensor")` frozen dataclass. `World(n_entities=8, drift=0.0,
  noise=1.0, contamination=0.0, seed=42)`: `truth(entity, tick) -> float`
  (base + drift*tick, deterministic per entity), `events(tick, per_entity=3)
  -> list[RawEvent]` observed = truth + gaussian noise; contaminated events
  (prob. `contamination`) get large offsets. Deterministic given seed; no
  global RNG state (own `random.Random`).
- `ferment/culture.py`: `StarterCulture(name="house", prior_weight=2.0,
  outlier_k=2.5, activity=0.15)` — seed rules. `refine(values, culture,
  maturity) -> float`: robust aggregation — median-centred outlier rejection
  whose strictness grows with maturity, then mean of survivors shrunk toward
  the median by prior_weight. Empty input raises ValueError.
- `ferment/jar.py`: `Jar(entity, culture, born_tick=0)`: `add(event)`,
  `stir(tick)` (validation: resets neglect clock, drops detected outliers),
  `maturity(tick) -> float` in [0,1) growing with age*activity and event
  count, `spoilage(tick) -> float` in [0,1] growing with neglect (ticks since
  stir) and observed outlier fraction, `estimate(tick) -> Estimate` namedtuple
  `(value, maturity, spoilage, n)`; estimate is None-valued only if no events
  (value=None). Spoiled jars (spoilage >= 0.8) must be flagged via
  `is_spoiled(tick)`.
- `ferment/pipeline.py`: `FermentationPipeline(culture=None, stir_interval=10,
  spoil_threshold=0.8)`: `ingest(events, tick)`, `tick(tick)` auto-stirs jars
  due (every stir_interval; stir_interval=None means never = neglected),
  `query(entity, tick) -> Estimate | None`, `discard_spoiled(tick) -> int`,
  `stats(tick) -> dict` (jars, spoiled, mean_maturity, mean_spoilage).
  `FreshProcessor(window=5)`: baseline, `ingest(events, tick)`,
  `query(entity, tick) -> float | None` = mean of last `window` raw values.

## Slice B owns
- `SPEC.md` RFC-style (explicitly not IETF): jars, starter cultures, maturity,
  spoilage, stirring/validation, query semantics, freshness-vs-maturity,
  contamination/neglect failure modes, honest limits.
- `bench/benchmark.py` + `bench/results.json` from real runs against the core
  (exit 2 if core missing; never fabricate). Scenarios: stable, drifting,
  contaminated, neglected. Metrics over time: query RMSE vs truth for fresh
  vs fermented (and neglected where relevant), spoilage rate, maturity.
  Fixed seeds, reproducible, JSON + printed table.
- `bin/ferment` CLI: `demo|bench`, exit 0/2/1, executable bit set.

## Slice C owns
- `web/` self-contained demo (zero external resources): jars fermenting
  (bubbles/colour by maturity, spoilage visible), contamination + stir
  controls, fresh-vs-fermented quality readout in words, loading state,
  reduced-motion + keyboard support, honest simulation label.
  `index.html` at repo root redirects to `web/`.

## Rules
- Tests: `tests/` unittest, Python 3.10+3.12 CI green before merge.
- No fabricated numbers; benchmark only from real runs.
- Real PRs/issues, no backdating, never credentials.
