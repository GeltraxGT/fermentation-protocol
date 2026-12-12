# Fermentation Protocol Specification

```text
Title:      Fermentation Protocol
Status:     Experimental — simulation only
Category:   Informational (project specification)
Date:       2026-12-12
Version:    0.1
```

> **This is an RFC-style project specification. It is explicitly not an
> IETF document, not an RFC, and has no standing with the IETF or any
> standards body.** The layout (abstract, terminology, numbered sections,
> considerations) is borrowed because it is a clear way to write a
> protocol down, nothing more.

## Abstract

The Fermentation Protocol is a simulation of one idea: data can improve
with age. Raw events are placed in per-entity *jars*, where a *starter
culture* — a small set of seed rules — refines them into an estimate that
gets more robust as the batch *matures*. The same memory that creates
that robustness creates two failure modes: a jar that is *neglected*
(not stirred/validated) or *contaminated* (fed large outliers) *spoils*,
and a jar that remembers everything lags when the underlying truth
drifts. This specification defines the model, the exact arithmetic of
the reference implementation in the `ferment` package, the query
semantics, the failure modes, and the limits of what the simulation
claims. A benchmark (`bench/benchmark.py`, results in
`bench/results.json`) measures the freshness-vs-maturity trade-off
against a fresh-only baseline.

Everything here is a simulation with synthetic data and a known ground
truth. It is not a production data pipeline and its numbers do not
transfer to real sensor, telemetry, or event systems without separate
validation.

## 1. Terminology

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** are used in
their ordinary English sense to distinguish contract requirements of
this project from recommendations and options. They carry no standards
authority.

- **Entity** — a thing being estimated (e.g. `entity-0`). One jar per
  entity per pipeline.
- **Raw event** — one noisy observation of an entity at a tick.
- **Tick** — a discrete time step. Ticks are integers; the model has no
  wall-clock notion.
- **Jar** — the fermenting batch for one entity: every event fed to it,
  plus its birth tick and last-stir tick.
- **Starter culture** — the seed rules (parameters) governing refinement
  and maturation.
- **Maturity** — a value in `[0, 1)` expressing how seasoned a jar is.
- **Spoilage** — a value in `[0, 1]` expressing how untrustworthy a jar
  has become through neglect and contamination.
- **Stirring** — validation of a jar: reset its neglect clock and drop
  detected outliers.
- **Fresh processor** — the baseline: mean of the last few raw values,
  no memory, no validation.
- **Truth** — the simulation's hidden ground-truth value, used only to
  score estimates in tests and the benchmark.

## 2. Model overview

```text
                 ┌────────────────────┐
 raw events ───► │ FermentationPipeline│ ──► query(entity, tick)
 (per tick)      │  jar per entity     │     Estimate(value, maturity,
                 │  auto-stir / spoil  │              spoilage, n)
                 └────────────────────┘
                 ┌────────────────────┐
 same events ──► │ FreshProcessor      │ ──► query(entity, tick)
                 │  last-window mean   │     float | None
                 └────────────────────┘
```

Both processors consume the identical event stream. The fermented
pipeline remembers (robustly); the fresh processor forgets (quickly).
Neither is universally better — Section 9 states the trade-off and the
benchmark measures it.

## 3. Events and the simulated world

### 3.1 Raw events

A raw event is an immutable record:

```text
RawEvent(entity: str, value: float, tick: int, source: str = "sensor")
```

`source` is a label only; no rule in this version treats sources
differently.

### 3.2 World (simulation harness, not part of the protocol proper)

`World(n_entities=8, drift=0.0, noise=1.0, contamination=0.0, seed=42)`
generates the synthetic stream:

- Entities are named `entity-0` … `entity-(n-1)`, each with a base value
  drawn uniformly from `[0, 100)` from a private RNG seeded from `seed`.
- Truth is linear: `truth(entity, tick) = base + drift * tick`.
- `events(tick, per_entity=3)` emits, per entity, `per_entity`
  observations of `truth + Gaussian(0, noise)`.
- With probability `contamination`, an observation additionally receives
  a large offset: a random sign times a uniform draw from `[8, 20]`
  scaled by `max(noise, 1.0)`.
- All randomness comes from private `random.Random` instances. The
  world MUST NOT touch global RNG state, and MUST be deterministic
  given its seed and call sequence. Invalid parameters
  (`n_entities < 0`, `noise < 0`, `contamination` outside `[0, 1]`,
  `per_entity < 0`) MUST raise `ValueError`.

The world exists so estimates can be scored against a known truth. A
real deployment would have no `truth()`; that asymmetry is exactly why
benchmark numbers are simulation results, not field results.

## 4. Starter cultures

A starter culture is the seed rule set:

```text
StarterCulture(name="house", prior_weight=2.0, outlier_k=2.5, activity=0.15)
```

| Parameter      | Meaning                                                        |
| -------------- | -------------------------------------------------------------- |
| `name`         | Label only.                                                    |
| `prior_weight` | Pseudo-count of the median when shrinking the survivor mean toward it. `0` disables shrinkage. MUST be `>= 0`. |
| `outlier_k`    | Base outlier-rejection width, in robust (MAD-derived) sigmas, before the maturity adjustment. MUST be `> 0`. |
| `activity`     | How fast jars fed by this culture mature with age. MUST be `>= 0`. |

### 4.1 Refinement: `refine(values, culture, maturity)`

Refinement is robust aggregation, in three steps:

1. **Centre and scale.** Compute the median `m` of the values and a
   robust sigma estimate `s = 1.4826 * MAD`, where MAD is the median
   absolute deviation from `m`.
2. **Outlier rejection, tightening with maturity.** The effective
   rejection width is

   ```text
   k_eff = outlier_k * (1.5 - clamp(maturity, 0, 1))
   ```

   i.e. 1.5× `outlier_k` for a newborn jar, tightening linearly to
   0.5× at full maturity: a young batch is lenient, a mature one is
   picky. Values with `|v - m| > k_eff * s` are rejected. If `s = 0`
   (at least half the values identical), only values equal to the
   median survive. The median itself always survives, so the survivor
   set is never empty for non-empty input.
3. **Shrinkage.** The estimate is the survivor mean shrunk toward the
   median by `prior_weight` pseudo-observations at the median:

   ```text
   estimate = (sum(survivors) + prior_weight * m)
              / (len(survivors) + prior_weight)
   ```

Empty input MUST raise `ValueError`. Refinement is a pure function of
its inputs; it keeps no state between calls.

## 5. Jars

`Jar(entity, culture, born_tick=0)` holds one entity's batch.

- `add(event)` appends an event. An event whose `entity` differs from
  the jar's MUST raise `ValueError` — cross-contamination between jars
  is a programming error, not data.
- A jar retains **every** event it is fed until a stir drops outliers
  (Section 7). There is no window and no decay in this version; that
  unbounded memory is deliberate, and its cost under drift is measured,
  not hidden (Sections 9–10).

### 5.1 Maturity

```text
age      = max(0, tick - born_tick)
exposure = (age * activity + 0.05 * n_events) / 10
maturity = min(1 - exp(-exposure), 1 - 1e-12)
```

Maturity is in `[0, 1)`, grows with age (scaled by culture activity)
and with event count, and saturates exponentially: early ticks season a
jar quickly, later ticks barely move it. Maturity is a function of age
and volume only — it says nothing about whether the data was *good*.
A jar fed pure contamination matures just as fast; spoilage (below) is
the counterweight.

### 5.2 Spoilage

```text
neglect        = max(0, tick - last_stir_tick)
outlier_frac   = fraction of held events beyond outlier_k robust sigmas
                 of the median (0 for an empty jar; values != median
                 when the MAD scale is 0)
spoilage       = 1 - exp(-(neglect / 20 + 2 * outlier_frac))
```

Spoilage is in `[0, 1]` and grows with two independent causes:

- **Neglect** — ticks since the last stir, with a 20-tick time
  constant. A clean jar stirred every 10 ticks peaks near 0.39; a clean
  jar never stirred crosses 0.8 roughly 32 ticks after birth.
- **Observed contamination** — the outlier fraction currently in the
  jar. Contamination accelerates spoilage, but a regularly stirred
  contaminated jar stays below the spoil threshold because stirring
  physically removes the outliers (Section 7).

A jar with `spoilage >= 0.8` is **spoiled**: `is_spoiled(tick)` MUST
report it, and consumers SHOULD treat its estimate as untrustworthy
even though a numeric value is still returned (Section 8).

### 5.3 Estimates

```text
estimate(tick) -> Estimate(value, maturity, spoilage, n)
```

`value` is `refine(all held values, culture, maturity(tick))`, or
`None` if and only if the jar holds no events. `n` is the number of
events currently held (after any stir-drops). Maturity and spoilage are
always reported, including for an empty jar, so a caller can distinguish
"no data yet" from "data, but spoiled".

## 6. The fermented pipeline

```text
FermentationPipeline(culture=None, stir_interval=10, spoil_threshold=0.8)
```

- `culture=None` selects the default house culture.
- `stir_interval` is the auto-stir period in ticks. It MUST be positive
  or `None`; `None` means *never stir* — the neglected configuration.
- `spoil_threshold` MUST be in `[0, 1]`; it governs `discard_spoiled`
  and the spoiled count in `stats`. (A jar's own `is_spoiled` uses the
  fixed 0.8 threshold of Section 5.2.)

Operations:

- `ingest(events, tick)` feeds each event to its entity's jar, creating
  the jar (born at `tick`) on first sight of the entity.
- `tick(tick)` advances time: every jar whose last stir was at least
  `stir_interval` ticks ago is stirred. With `stir_interval=None` it is
  a no-op — neglect is a configuration, not an accident. Callers SHOULD
  call `tick(t)` once per tick after ingesting that tick's events.
- `query(entity, tick)` returns the jar's `Estimate`, or `None` if the
  entity has no jar. Note the two distinct "no value" cases: unknown
  entity → `None`; known jar with no events → an `Estimate` whose
  `value` is `None`.
- `discard_spoiled(tick)` removes every jar at or above
  `spoil_threshold` and returns how many were removed. Discarding is
  destructive and explicit: the pipeline MUST NOT silently discard
  spoiled jars on ingest, tick, or query. A discarded entity that
  reappears starts a brand-new jar — maturity resets to zero. That
  reset is the price of spoilage, and it is meant to be visible.
- `stats(tick)` returns `{jars, spoiled, mean_maturity, mean_spoilage}`;
  the means are `0.0` when there are no jars.

## 7. Stirring (validation)

`stir(tick)` is the only maintenance operation:

1. It resets the jar's neglect clock (`last_stir_tick = tick`), whether
   or not the jar holds events.
2. It drops detected outliers: events beyond `k_eff` robust sigmas of
   the median, using the same maturity-tightened criterion as
   refinement (Section 4.1), and returns the number dropped.

Stirring does not change the culture, the birth tick, or the surviving
events' values. Because rejection tightens with maturity, stirring a
mature jar is stricter than stirring a young one. Stirring is also the
only way spoilage goes *down*: it zeroes the neglect term and shrinks
the outlier fraction by removing the outliers themselves.

## 8. Query semantics

A query answer is a tuple, not a bare number, by design:

- `value` — the refined estimate (or `None`, Section 5.3).
- `maturity` — how much history backs the value.
- `spoilage` — how much the batch should be distrusted.
- `n` — how many events the value summarises.

Consumers MUST NOT treat `value` as trustworthy merely because it is
present: a spoiled jar still returns a number, flagged by its spoilage.
The intended reading is: *value, seasoned to `maturity`, spoiled to
`spoilage`, from `n` events.* Any presentation layer SHOULD surface
spoilage alongside the value rather than hiding it.

Queries are read-only: querying MUST NOT stir, discard, or otherwise
mutate a jar. Maturity and spoilage are computed at the queried tick,
so the same jar queried later reports higher maturity and (absent a
stir) higher spoilage.

## 9. Freshness vs maturity

The fresh baseline, `FreshProcessor(window=5)`, answers with the mean of
the last `window` raw values per entity (`None` if never seen). It has
no outlier defence and no memory beyond the window.

The trade-off the protocol embodies:

- **Stable truth.** The fermented estimate averages a growing history
  with outlier rejection, so its error shrinks as the jar matures; the
  fresh mean's error is floored by `noise / sqrt(window)` forever.
  Fermented wins, increasingly.
- **Contaminated stream.** Large offsets land directly in the fresh
  window mean. In a jar they are rejected by the median/MAD rule and
  physically removed at stir time. Fermented wins by a wide margin —
  provided the jar is stirred; see neglect below.
- **Drifting truth.** The jar's history is a record of where the truth
  *was*. With no window or decay, the estimate lags a moving truth by
  roughly half the jar's lifetime of drift, and the lag grows the
  longer the jar lives. The fresh mean tracks within its window.
  Fresh wins, and the fermented error can be several times larger.
  Maturity is a liability here, not an asset.
- **Neglect.** An unstirred jar's spoilage crosses 0.8 within a few
  dozen ticks even on clean data, and faster under contamination. Its
  numeric estimate may still look reasonable — refinement keeps
  rejecting outliers at query time — but the protocol's contract is
  that it MUST be flagged spoiled and SHOULD be discarded, after which
  the entity restarts from zero maturity. Neglect converts accumulated
  maturity into a total loss.

There is no configuration in this version that wins everywhere. Choosing
fermentation is choosing robustness-to-noise-and-contamination over
responsiveness-to-drift, plus an operational obligation to stir.

## 10. Failure modes

1. **Contamination.** Outliers inflate fresh estimates immediately and
   raise jar spoilage until stirred out. If contamination were so heavy
   that outliers approached half the jar, the median itself would move
   and rejection would fail; the benchmark's 20% rate is well inside
   the robust regime and results MUST NOT be extrapolated past ~50%.
2. **Neglect.** No stirring → spoilage → forced discard → maturity
   reset. A pipeline with `stir_interval=None` is a demonstration of
   this mode, not a viable configuration.
3. **Drift lag.** Fast-moving truth makes a mature jar confidently
   wrong: high maturity, low spoilage, large error. Spoilage does not
   detect drift; nothing in this version does. Consumers in drifting
   regimes SHOULD prefer fresh estimates or short-lived jars.
4. **Cold start.** A newborn jar has maturity near 0, lenient rejection
   (1.5× `outlier_k`), and few events; its estimate is little better
   than fresh. The fermented advantage is earned over ticks.
5. **Consensus collapse.** If at least half a jar's values are identical
   (MAD scale 0), everything not equal to the median is treated as
   contamination. Correct for a stuck-at sensor consensus; wrong if the
   identical values are the fault and the varied ones are real.
6. **Silent spoilage consumption.** Reading `value` while ignoring
   `spoilage` defeats the protocol's main safety signal (Section 8).

## 11. Benchmark methodology

`bench/benchmark.py` measures the trade-off; `bench/results.json` holds
its output from a real run. The benchmark MUST exit with code 2 if the
core `ferment` package is missing, and MUST NOT fabricate numbers.

Scenarios (fixed seeds 42, 43, 44; 8 entities; 3 events/entity/tick;
80 ticks; noise 1.0):

| Scenario      | World                        | What it probes                    |
| ------------- | ---------------------------- | --------------------------------- |
| `stable`      | drift 0, contamination 0     | maturity dividend on clean data   |
| `drifting`    | drift 0.2/tick               | drift lag of a remembering jar    |
| `contaminated`| contamination 0.2            | outlier rejection vs raw mean     |
| `neglected`   | contamination 0.1            | tended vs never-stirred jars       |

In every scenario the identical event stream feeds three processors:
fresh (`FreshProcessor`), fermented (`stir_interval=10`), and neglected
(`stir_interval=None`). Reported per scenario: RMSE of query value vs
truth over time (sampled every 10 ticks, pooled over entities and
seeds), final-30-tick RMSE, spoilage rate (fraction of jars spoiled),
mean maturity, and mean spoilage. Output is a printed table plus JSON.
Fixed seeds make a run byte-for-byte reproducible; changing seeds,
ticks, or scenario parameters changes the numbers and MUST be done by
re-running, never by editing `results.json` by hand.

## 12. Command-line interface

`bin/ferment` (executable, Python 3 stdlib only):

```text
ferment demo    run a short deterministic simulation and print
                truth vs fresh vs fermented per entity, with
                maturity/spoilage
ferment bench   run bench/benchmark.py (table + bench/results.json)
```

Exit codes: `0` success; `2` core `ferment` package (or benchmark)
missing; `1` usage error or any other failure. The demo is labelled as
a simulation in its output, as is every other surface of this project.

## 13. Security and privacy considerations

This is an offline simulation over synthetic data. It opens no sockets,
reads no credentials, and stores nothing beyond `bench/results.json`.
The only inputs are its own seeded RNGs. If the model were ever adapted
to real data, the spoilage signal and the discard path would need the
same care as any data-retention/deletion mechanism, and entity
identifiers would need treating as potentially personal data. None of
that is claimed or implemented here.

## 14. Honest limits

- **Simulation only.** Linear drift, Gaussian noise, and uniform large
  offsets are a toy world. Real streams have correlated noise, regime
  changes, missing data, clock skew, and adversarial sources; none are
  modelled.
- **No decay, no window, no forgetting** (except stir-drops and discard).
  This is the simplest form of the idea and it is exactly what makes
  drift hurt. A production analogue would need recency weighting, at
  which point it becomes a robust streaming estimator with extra
  vocabulary.
- **Unbounded jar growth.** A jar keeps every surviving event; memory
  and per-query refinement cost grow linearly with age. Fine for 80
  ticks, not a design for unbounded streams.
- **Spoilage is a heuristic score**, with hand-set constants (20-tick
  neglect constant, 2× outlier weight, 0.8 threshold). It is calibrated
  to behave sensibly in this simulation, not derived from data.
- **Maturity measures exposure, not correctness.** Section 10.3 is the
  standing warning.
- **Single culture, single value per entity.** No per-source trust, no
  multivariate entities, no culture evolution or cross-jar inoculation
  in this version.
- Benchmark numbers are exact for their seeds and parameters and
  indicative only beyond them.

## 15. References

- `CONTRACT.md` — the binding project contract this spec implements.
- `ferment/` — reference implementation (Slice A): `events.py`,
  `culture.py`, `jar.py`, `pipeline.py`.
- `bench/benchmark.py`, `bench/results.json` — measurement and results.
- `bin/ferment` — command-line demo/benchmark entry point.
- `tests/` — unittest suite (core, CLI, benchmark smoke).

MIT licensed. Simulation only; not a production data pipeline.
