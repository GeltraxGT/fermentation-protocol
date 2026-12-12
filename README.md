# Fermentation Protocol

**Live demo:** https://geltraxgt.github.io/fermentation-protocol/ ·
**Spec:** [SPEC.md](SPEC.md)

Data improves with age — raw events ferment into refined knowledge via starter
cultures (seed rules), and spoil when neglected or contaminated. Fresh data is
immediate but defenceless; mature data rejects outliers but lags when the
world moves. This is a simulation of that freshness-vs-maturity trade-off,
labelled as simulation everywhere. Not a production data pipeline.

![Demo](docs/screenshots/demo.png)
![Jars fermenting](docs/screenshots/ferment.gif)

## How it works

- **Jars** hold one entity's event history. **Starter cultures** are the seed
  rules: prior weight, outlier strictness, activity.
- **Maturity** grows with age and event count; outlier rejection tightens as
  a jar matures (median/MAD robust aggregation, shrunk toward the median).
- **Spoilage** grows with neglect (ticks since last stir) and observed
  outlier fraction. **Stirring** is validation: it resets the neglect clock
  and drops detected outliers. Spoiled jars (spoilage ≥ 0.8) are flagged for
  discard.
- **Fresh baseline:** mean of the last 5 raw values — no memory, no defence.

## Benchmark (real run, `bench/results.json`)

80 ticks, 8 entities, seeds 42/43/44; identical stream feeds fresh,
fermented (stirred every 10 ticks) and neglected (never stirred). Final
RMSE pooled over the last 30 ticks:

| scenario | fresh | fermented | neglected |
|---|---:|---:|---:|
| stable | 0.426 | **0.099** | 0.078 |
| drifting (truth +0.2/tick) | **0.439** | 6.536 | 6.508 |
| contaminated (20% bad events) | 2.978 | **0.108** | 0.081 |
| neglected (10% contamination) | 2.076 | **0.107** | 0.087 |

Honest reading:

- **Contamination is where fermentation earns its keep** — ~28× lower error
  than fresh, because mature jars reject the bad events fresh averages
  swallow.
- **Drift is where it loses, badly.** A jar's whole history anchors it to
  where the truth *was*; fresh data tracks where it *is*. Fermented error
  grows roughly linearly with drift rate × memory length. Any real system
  needs forgetting/decay, which this model deliberately lacks.
- **Neglected jars estimate fine and are still flagged spoiled** (spoilage
  rate 1.00 vs 0.00 tended). The number looks healthy; the process doesn't.
  Spoilage is a trust signal, not an accuracy signal — stated, not hidden.

Reproduce: `./bin/ferment bench` (byte-identical `results.json`), or
`./bin/ferment demo` for the tended-vs-neglected summary.

## Run

```sh
git clone https://github.com/GeltraxGT/fermentation-protocol.git
cd fermentation-protocol
./bin/ferment demo
./bin/ferment bench
python3 -m unittest discover -s tests
```

Python stdlib only. 54 tests.

## Honest limits

Simulated events (Gaussian noise, large-offset contamination, linear drift);
one scalar per entity; no decay/forgetting, so drift lag is unbounded;
spoilage/maturity formulas are chosen, not fitted; stirring assumes
validation can identify outliers, which is the hard part in real pipelines.
The demo is a labelled in-browser simulation mirroring the core rules, not
byte-identical to the Python core.

MIT.
