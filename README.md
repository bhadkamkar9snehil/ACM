# ACM - Asset Condition Monitor

ACM monitors industrial assets from unlabeled sensor history. It learns each
asset's reference behaviour and reports departures from that reference.
The alarm budget depends on representative history and the assumptions of
the statistical test. Use ACM in a monitored pilot. It cannot certify that
a machine is safe or that an unfamiliar operating state is harmless.

The product has one operator dial:

```text
ALPHA_PER_ASSET_YEAR = 1.0
```

Everything else is derived from the asset's data or is a structural constant
with its rationale recorded in `src/constants.py`.

The owner's goal and constraints are in [docs/acm-goals-and-routes.md](docs/acm-goals-and-routes.md).
The proposed replacement design and its unpassed gates are in
[docs/acm-design.md](docs/acm-design.md); these describe future work, not
capabilities already delivered by this build. The operating-map prototype
(`src/opmap.py`) is not wired into the monitor. Historical material is in
[docs/archive/](docs/archive/README.md).

## Install and run

```bash
./install.sh                         # Linux/macOS
# or: .\install.ps1                 # Windows

uv run python -m service --root acm_data --port 8899 --tick-seconds 300
```

Open `http://127.0.0.1:8899`.

The default install is self-contained and air-gap friendly: the UI is a single
HTML file with vendored browser libraries and no frontend build step.

## Put data into ACM

An asset is simply:

- one timezone-aware UTC timestamp column;
- at least two numeric sensor channels;
- no labels or fault annotations in the raw store.

You can feed data through the Control UI/API, a live SQLite buffer, a configured
file/SQLite/HTTP source, or by copying CSV/parquet files into
`<data_root>/incoming/`.

For a real-data demo using the public CARE-to-Compare wind-farm dataset:

```bash
uv run python -m evidence.download_care --dest care_data --farms A
uv run python -m evidence.seed_demo --farm-dir "care_data/Wind Farm A" --root acm_data
uv run python -m service --root acm_data --port 8899
```

## What happens on a tick

```mermaid
flowchart LR
    RAW[(Raw lifetime store)] --> SCORE[Per-row surprise]
    SCORE --> BANKS[Evidence banks]
    BANKS --> EP[Episode lifecycle]
    EP --> V[Verdict]
    EP --> LEDGER[(Episode ledger)]
    LEDGER --> BASE[Lifetime baseline]
    BASE --> SCORE
    IMM[Immune self-test] -. checks .-> SCORE
    IMM -. checks .-> BANKS
```

Each asset is independent: its own scorer, evidence banks, episode state,
lifetime baseline, memory and self-test. A fleet is N independent monitors.

The evidence domains cover different failure geometries: magnitude,
channel-local deviation, availability, horizon gap, predictability band,
transient response and dynamics drift. Their alpha shares sum to 1.0, preserving
the fleet contract through a union bound.

Verdicts are deliberately small and explicit:

- `insufficient-history` - the statistical promise cannot yet be armed;
- `healthy` / `watch` - evidence is below the alarm boundary;
- `alarm` / `escalating` - evidence crossed the anytime-valid boundary;
- `change-not-fault` - a persistent legitimate regime change that may be
  absorbed under the governed re-anchor rule.

For the mathematics, lifetime-memory rules, episode semantics, prognosis,
anatomy and immune system, read [`docs/how-acm-works.md`](docs/how-acm-works.md).

## Test

```bash
uv run pytest tests -q
uv run pytest tests -q -m "not statistical"
```

CI has two active lanes:

- fast tests on Linux and Windows;
- statistical acceptance on Linux.

Real labeled datasets are a separate evidence lane, never a tuning target:

```bash
uv run python -m evidence.download_care --dest care_data --farms A
uv run python -m evidence.care_replay \
    --farm-dir "care_data/Wind Farm A" \
    --out results/care_A \
    --scorer tier0

uv run python -m evidence.soak --root results/soak --minutes 90
```

The soak root must be empty so previous state cannot make a release check pass
for the wrong reason.

### Judging harness

The harness replays an asset's life from its first sample through a
method and scores it: false advisories per asset-year on healthy data,
detection and delay for machine, sensor and data faults, the kind each
advisory reported, results per age at fault onset, and cost per row.

```bash
uv run python -m bench.run --methods running-z online --split dev --out results/bench
uv run python -m bench.run --methods online --split dev --sensitivity
```

Methods: `running-z` (plain baseline), `current-tier0` (the build's
runtime path), `online` (`src/online.py`), `paired`, and `witness`
(`src/detector.py`, the design being built). Cases run on one process per
core (`--workers`). `--controls FIRST COUNT` sets the seeds of the healthy
lives, `--changes-only` leaves out the data-fault cases, and `--quiet`
prints the summary only.
`--split judge` runs asset types that are never looked at while a
method is developed; use it only at a gate. `--sensitivity` reruns a
method with each structural constant halved and doubled. Options:
`--types`, `--seeds`, `--stages`, `--healthy-days`.

## Hardware tiers

Verdict semantics do not change with hardware.

| Tier | Scorer |
|---|---|
| T0 | conditional ridge reconstruction |
| T2 / T2-S | neural quantile world model |

The runtime probes available hardware and sizes its calibration/bootstrap worker
pool accordingly. Per-tick scoring remains deliberately simple and sequential.

## Repository layout

```text
src/             product code
  decision/      anytime-valid evidence process
  scoring/       surprise/evidence-domain models
  memory/        lifetime baseline and episode ledger
  immune/        self-test and counterfactual rehearsal
  ingest/        normalized ingestion sources
  store/         raw history + relational runtime state
  evidence/      CARE replay, downloader, live demo and soak
  service.py     FastAPI service and guarded tick loop
  runtime.py     fleet orchestration
  ui.html        zero-build operator/control UI

tests/           unit, statistical, runtime and evidence tests
docs/            active architecture and testing documentation
install.sh|ps1   uv-based installers
```

Previous generations remain available in Git history; they are not part of the
active source tree or CI surface.

## Documentation

| Document | Purpose |
|---|---|
| [`docs/how-acm-works.md`](docs/how-acm-works.md) | architecture and statistical design from first principles |
| [`docs/src-file-guide.md`](docs/src-file-guide.md) | current `src/` file map |
| [`docs/testing-and-datasets.md`](docs/testing-and-datasets.md) | test lanes, input contract and external evidence datasets |

## Current evidence

The service uses the calibrated production monitor. The online, paired and
witness methods run only in the replay harness. The paired method flags sustained
changes without assigning a physical cause. Compare the methods with

```bash
uv run python -m bench.run --methods running-z paired online --split dev --seeds 0 --stages hours days weeks --healthy-days 30
```

See [test results and limitations](docs/testing-and-datasets.md#paired-replay).
Use a separate data root for each service trial. Keep plant alarms and
protective functions independent of ACM.

Replay raw data from real machines through the new detector with
`uv run python -m evidence.real {metropt3,metropt2,aventa} FILE [--audit]`
([results](docs/acm-solution-design.md#12-real-raw-data-2026-12-27-148)).

Run the [SKAB and MetroPT-3 replays](docs/testing-and-datasets.md#independent-pump-and-rail-replays) with `uv run python -m evidence.external --skab ../skab --metro ../metro.zip`.
