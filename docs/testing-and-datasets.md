# Testing ACM and feeding it datasets

ACM uses three validation layers, in increasing order of realism and cost:

```mermaid
flowchart LR
    A[Local suite] --> B[Evidence lane]
    B --> C[Operational soak]
```

## Local suite

```bash
uv run pytest tests/ -q
uv run pytest tests/ -q -m "not statistical"
```

The suite covers the e-process guarantee, surprise models, episode lifecycle,
lifetime memory, immune/rehearsal behavior, runtime/service continuity, raw
storage, Tier-2 scorer parity, CARE replay machinery and repository hygiene.

Tests marked `statistical` run repeated-trial acceptance checks. Fixed seeds make
them reproducible; torch-dependent tests skip when torch is unavailable.

## Input contract

An ACM asset is a stream of rows with:

- one timezone-aware UTC timestamp column;
- at least two numeric sensor channels;
- no labels, status flags or fault annotations in the raw store.

Adapters may use labels for evaluation, but labels never enter model input.
Naive timestamps are rejected at the storage boundary; an adapter that knows a
dataset's documented timezone must declare it explicitly.

Cadence is not configured. ACM measures cadence, decorrelation and evidence
block sizes from the data itself. Assets stay `insufficient-history` until the
history can support the declared statistical guarantee.

### Programmatic seeding

```python
import polars as pl
from store.raw import RawStore, TIMESTAMP_COL

store = RawStore("acm_data/raw")
frame = pl.DataFrame({
    TIMESTAMP_COL: pl.Series(timestamps, dtype=pl.Datetime("us", "UTC")),
    "temp": temp_values,
    "vib": vibration_values,
})
store.append("plant/asset-01", frame)
```

Start the service against the same data root and it discovers, onboards and
bootstraps the asset.

### Other ingestion paths

The same normalization/store boundary is used by:

- CSV/parquet files;
- configured SQLite tables;
- JSON HTTP sources;
- live SQLite `(ts, payload_json)` buffers;
- manual/API ingestion;
- the `<data_root>/incoming/` drop folder.

## CARE evidence lane

Download selected farms/events without downloading the full ZIP first:

```bash
uv run python -m evidence.download_care --dest care_data --farms A
# optional partial farm:
uv run python -m evidence.download_care --dest care_data --farms A --count 5
```

The downloader creates:

```text
care_data/
  Wind Farm A/
    event_info.csv
    datasets/
      <event_id>.csv
```

Replay labeled events through the production runtime:

```bash
uv run python -m evidence.care_replay \
    --farm-dir "care_data/Wind Farm A" \
    --out results/care_A \
    --scorer tier0
```

A subset can be selected with `--events 40 68`. Scorer choices are `tier0`,
`worldmodel`, `masked` and `auto`.

Each event uses the real store -> onboard -> first-contact bootstrap -> chunked
tick path. Labels are held outside ACM and are used only to classify the replay
result. A hit requires a new alarm from event start through event end.
A latched earlier alarm must clear and reopen. An unarmed event counts
as insufficient and stays in the denominator. Results are regression evidence, never
parameter-tuning targets.

### Live CARE demo

To watch those same event histories through a running fleet instead of an
isolated evaluation replay:

```bash
uv run python -m evidence.seed_demo \
    --farm-dir "care_data/Wind Farm A" --root acm_data
uv run python -m service --root acm_data --port 8899
```

`seed_demo` stores the full event chronologically as one asset. It deliberately
does not use CARE's train/prediction split because a live machine simply has a
continuous lifetime history.

## Adapting another labeled dataset

A fair degradation benchmark needs:

1. enough healthy history to arm ACM;
2. continuous multivariate telemetry;
3. fault onset timestamps;
4. faults that evolve on the industrial condition-monitoring timescale.

Convert the dataset into the CARE-shaped layout above. `tests/test_care_replay.py`
builds a minimal synthetic example and is the executable reference.

Do not interpret short security-attack bursts or snapshot classification sets as
condition-monitoring failures: they test a different problem and evidence
runway.

## Reading evidence honestly

- Normal events matter as much as anomalies because they exercise the
  false-alarm promise.
- Detection-lag resolution is bounded by replay chunk size.
- A pre-onset alarm is recorded separately; on a normal event it is a false
  alarm.
- `insufficient-history` is an outcome with an explicit reason, not a hidden
  failure.

## Judging harness

`src/bench/` is design step 1 (`acm-design.md` section 11). It replays
raw-rate cases from the first sample, so it tests cold start, data
faults and sensor isolation, which the pre-aggregated CARE data cannot.

- `bench/cases.py`: synthetic assets with exact truth. Each case is one
  life, healthy or with one event: a machine fault (wear acting through
  the asset's physics on several channels), a sensor fault (offset,
  drift, stuck), a data fault (missing block, spikes, all channels
  frozen) or a legitimate new operating level. Events start at four
  ages: 6 hours, 3 days, 14 days, 45 days.
- Development types (pump, motor, batch furnace) and judging types
  (compressor, heat exchanger) use different generators and seeds.
  Judging types are run only at a gate. All five are written by the
  same hand as the methods, so they are weaker evidence than real
  labelled raw data, which the harness does not have yet.
- Held-out types (controlled fan, chiller, gearbox) are the newest. Once a
  method has been changed because of one, treat it as a development type.
- `bench/methods.py`: the plain baseline, the current build through
  its runtime, the online monitor, `paired`, and `witness`
  (`src/detector.py`, the method of `acm-solution-design.md`).
- Cases are built and replayed on one process per core. The gate run is

  ```bash
  uv run python -m bench.run --methods witness --split all --types pump motor batch compressor exchanger --seeds 14000 14001 14002 14003 --controls 14100 100 --changes-only --quiet
  uv run python -m bench.run --methods witness --split held-out --seeds 16000 16001 16002 16003 --controls 16100 100 --changes-only --quiet
  ```

  900 cases take about 26 seconds on 4 cores. Use new seeds for a new claim.
- `bench/score.py` measures false advisories per asset-year only on
  dedicated healthy lives, deduplicated by case name. It reports stray
  advisories on event cases separately. Those cases share healthy prefixes.
  Unresolved residual changes are diagnostic records. They count as
  neither fault detections nor new operating states. The adaptive learner
  continues to update on them. A permanent freeze stalled three healthy
  development assets at 180 learned rows out of 11,520.
- Synthetic detection counts any fault advisory in the annotated window
  plus one day of grace. Check reported kind, sensor attribution and
  false advisories alongside the detection count.

## Paired replay

This experimental method runs offline. It compares two chronological
halves of history. Each fit predicts a channel from the other channels
and their squares. The opposite half supplies its reference range.
Both fits must agree on the channel and direction of a sustained departure.
The method also checks operating familiarity and discounts serially
correlated hours. The discount is an estimate. It cannot establish that
the hours are exchangeable.

The method needs complete hours. A missing value resets training.
It refreshes after history doubles and retains at most 1,024 hours.
It reports at most one unclassified change per epoch. Later changes can
therefore go unreported. It does not identify a physical cause or handle
data faults. The service never uses this method for alarms or learning.

### Replay results on 2026-12-26

On the three development types at seed 0 and two judging types at seed
1000, using 30-day controls and onsets at six hours, three days and
14 days, paired found 4/30 machine changes and 6/30 sensor shifts.
It raised zero fault advisories on the five healthy controls. Running Z
found 3/30 and 3/30, with five false advisories on those controls and
121 stray advisories in event cases. The revised online method on the
development types found 1/18 machine faults, 0/18 sensor shifts, 27/27
stuck, missing or frozen inputs and 0/9 spike cases. It also raised 12
unresolved notices on healthy controls and identified 0/9 new levels.

An initial paired version treated hours as independent. On seeds 2000
through 2004 it flagged 138/200 machine changes, 91/200 sensor shifts
and 13/100 legitimate changes. It raised 61 false advisories in 32.85
synthetic asset-years at seeds 3000 through 3039. This exceeded the budget.
The retained version estimates dependence from both reference halves.

The table covers fresh seeds 4000 through 4004 on five synthetic types.
Each age has 50 machine and 50 sensor cases. The 100 matched clean
counterparts raised no alerts in the corresponding five-day windows.

| Age at onset | Machine change flagged | Sensor shift flagged | Correct sensor named |
|---|---:|---:|---:|
| 6 hours | 0 | 0 | 0 |
| 3 days | 0 | 3 | 2 |
| 14 days | 19 | 10 | 10 |
| 45 days | 37 | 26 | 22 |
| Total | 56 | 39 | 34 |

The retained version flagged 0/100 legitimate changes as faults. Five
stray advisories occurred outside event windows. Separate controls at
seeds 5000 through 5039 gave zero false advisories over 200 healthy
60-day lives (32.85 asset-years). Neither version met the full detection
gate. The runs use different seeds and do not isolate a causal effect.

Run both splits separately with the same seed list. For the larger
control experiment call `bench.cases.make_case` without an event for
each type and seed and pass the result to `bench.score.replay`.

```bash
uv run python -m bench.run --methods paired --split dev --seeds 4000 4001 4002 4003 4004
uv run python -m bench.run --methods paired --split judge --seeds 4000 4001 4002 4003 4004
```

The commands also include data-quality scenarios. The paired study above
covers machine steps and ramps, sensor offsets and drifts, legitimate
changes and controls only. These seeds are now historical evidence.

## Windows pilot checks on 2026-12-26

The CPU service served the UI and accepted HTTP ticks on loopback.
A synthetic six-channel asset went from healthy to change-not-fault,
then healthy and escalating. Vibration ranked first during the injected
fault. Repeating each tick with no fresh input processed zero new rows.
This is a short functional check. It does not establish long-run stability.

The initial Farm A CPU replay used the staged calibration repair and the
original scorer. The original summary counted 5/12 anomalies. Applying
the stricter event rule to the stored tick trace removed event 42. The
remaining hits were 0, 10, 40 and 45. Normal event 69 raised an alarm
(1/10 normal events). The replay used 288-row ticks, which limits timing
resolution. For event 68, fitting the same 60 percent training prefix
took 2.31 seconds with separate solves and 0.47 seconds with a joint
solve. Maximum absolute score difference on the prediction rows was
below 8e-12. This timing is a single observation on one machine.

## Operational soak

The soak drives the real service through compressed healthy, legitimate-change
and fault phases and reads its final episode state from the same SQLite store as
production:

```bash
uv run python -m evidence.soak --root results/soak --minutes 90
```

The target root must be empty. This prevents a previous run's state from making
a release check pass for the wrong reason.

Use the soak as the release-level lifecycle check after the local suite and
evidence lane. It validates unattended orchestration, durable state and state
transitions; it is not a parameter-tuning tool.

## Independent pump and rail replays

Run the detectors with unchanged thresholds. Use a fresh checkout of
[SKAB](https://github.com/waico/SKAB) at b2c0d46c2971dcbfe71e26087b6d231998bb91c2
and the unmodified [MetroPT-3 ZIP](https://archive.ics.uci.edu/static/public/791/metropt+3+dataset.zip)
from [UCI](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset).
The ZIP SHA-256 is
`aab991a970e58210de853bb8078ce0e63abb4d9412fdc5c79792dae3d8e1721a`.

```bash
uv run python -m evidence.external --skab ../skab --metro ../metro.zip > external.jsonl
```

The CLI emits one JSON record per experiment. It runs the production
scorer and episode logic directly, without scheduled service rebuilds.
A null production result means calibration was refused. Count only new
entries into alarm or escalating within a labelled interval. A continuous
alarm cannot claim credit for later events. Online notices other than
machine, sensor and data are diagnostic only. The machine field isolates
machine advisories. Input times retain the source clock on a common UTC
axis. Row intervals include the start and exclude the end.

SKAB supplies a separate normal recording. Exclude anomaly and changepoint
columns. Replay each experiment independently at the original sample rate
in 60-row chunks. The production calibration refused the normal reference
(residual correlation 0.52 at block size 62). The cold-start monitor
flagged 0/34 events in 37,401 rows. It emitted 23 unresolved notices
and one new-state notice. On a separate chronological half-split of the
normal recording, production entered alarm three times on 4,703 held-out
rows. The online monitor emitted two unresolved notices and no alarms.

MetroPT-3 supplies 15 sensor channels. Exclude the row index and use the
four operator reports only for scoring. Aggregate by observed minute,
with no gap filling. Calibrate production on February 2020. Start the
online monitor from scratch in March. The paired method sees February
and resets on missing minutes. Production verdict resolution is 60
observed minutes. An alarm outside a reported interval is unmatched.
The maintenance log cannot establish that every other minute was healthy.

The MetroPT-3 replay read 1,516,948 rows. February supplied 35,525
observed minutes. The remaining 217,195 minutes covered all four leaks.
The online monitor produced 184 sensor notices and one data notice.
It produced no machine alerts. Twelve notices fell in reported windows
and 173 fell outside. A separate intake trace at the first notice of each
leak found the same three binary signals holding their values (COMP,
DV_eletric and MPG). The trace matched these four timestamps but did
not reproduce every notice outside those timestamps.

The paired challenger raised no alerts. The production episode replay
alternated between alarm and change-not-fault throughout. It entered alarm
643 times, including 642 entries outside the reported windows. The only
in-window entry was in June. These are state transitions in a direct
episode replay without re-anchoring. They do not represent independent
faults or an operating service's annual false alarm rate.

Keep these runs as regression evidence. Do not adjust the alarm budget
or parameters to match these examples. Future acceptance needs unseen
assets and separate scoring of digital state duration, missing telemetry
and physical degradation.

### Switch states and baseline protection (#146, #144)

The results above use e8682db and minute means for all channels.
The revised adapter keeps the last sample of each two-level channel
identified from February alone. It averages all other signals. This
preserves switch positions but can miss a pulse within a minute.

The online monitor requires three distinct finite readings before it
treats repetition as a possible freeze. Missing data still count.
Availability excludes one-level and two-level reference channels.
A sensor frozen from startup cannot be distinguished from a constant
input by repetition alone. Neither rule detects a switch stuck in a
valid position. Both rules apply independently of the channel name.

On MetroPT-3, six signals had two levels in February. These runs
separate the input change from the detector change. Outside counts
include machine, data and sensor alerts. None of these experiments
detected a reported leak with a machine alert.

| Online variant | Sampling | Outside | Inside | Machine total |
| --- | --- | ---: | ---: | ---: |
| e8682db | All means | 173 | 12 | 0 |
| Discard early repeat counts | All means | 346 | 18 | 2 |
| Discard early repeat counts | Preserve switches | 158 | 2 | 1 |
| Retain repeat counts | All means | 173 | 12 | 0 |
| Retain repeat counts | Preserve switches | 100 | 0 | 0 |

The intermediate rule counted exposure but ignored repeats before
the third distinct value. This made familiar holds look rare. Keep
repeat history from the first reading and gate only the alert.
With the original averaging, the corrected method matches the old
totals. The reduction depends on preserving switch states in the
adapter. Do not extrapolate it to historian averages.

The final online replay produced 91 sensor and nine data notices.
The paired model stayed silent. Production entered alarm 617 times,
with one entry during June's leak. It assigned 84,595 minutes to alarm
and 132,600 to change-not-fault. SKAB still had zero online detections
in 34 experiments. These replays do not establish service performance.

The runtime now counts only consecutive change verdicts toward
automatic acceptance. After an intervening alarm it masks the earlier
interval through the last fault frame. It commits both intervals in
one transaction. This rule is conservative. A long sampling gap can
still contribute elapsed time between verdicts. The direct benchmark
does not exercise automatic acceptance.

### Hydraulic test rig (#91)

Use the [UCI 447 archive](https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip)
from Helwig, Pignanelli and Schuetze, [DOI 10.24432/C5CW21](https://doi.org/10.24432/C5CW21),
CC BY 4.0. Its SHA-256 is
`24128aad2ee45eea7e6b63ebbd9992cdf25d0483a2cebefbfc13bc69079af1f2`.

Run `uv run python -m evidence.hydraulic ../hydraulic.zip`.
Use all 14 physical sensors in file order. Average within each second
of each 60-second cycle. Exclude the three virtual channels and all
labels from online training. Count each transition where any component gets
worse once, including mixed transitions. Score machine notices in that
cycle only. Count nominal cycles by all four component settings,
regardless of the stability flag. These are rig settings, not a field
failure log. The replay assumes consecutive cycles without downtime.

The separate diagnostic compares consecutive cycle means and aligned
one-second waveforms. For each sensor it divides mean squared change
by the historical average of that quantity through the previous cycle.
The largest ratio scores the cycle. Compare scores from cycle three
onward by ROC AUC. A tie earns half credit. Report any setting change
and worsening separately. A recovery counts against worsening.
The diagnostic requires known cycle boundaries and does not raise alarms.

Across 2,205 cycles (132,300 seconds), the online monitor emitted
three sensor notices, four unresolved notices, four new states and
no machine alerts. It missed all 57 worsening cycles. The 21 nominal
cycles had no sensor or machine notices. Discarding early repeat
counts produced 125 sensor notices, four unresolved notices, three
new states and zero machine alerts. This small nominal sample
cannot establish a false alarm rate.

| Diagnostic | Any change AUC | Worsening AUC |
| --- | ---: | ---: |
| Cycle means | 0.489 | 0.602 |
| Aligned waveforms | 0.511 | 0.655 |
| Waveforms with alternate cycles rotated one second | 0.497 | 0.548 |

The rotation was a separate sensitivity check. Timing matters.
A new record high after the first score occurred twice for each
unperturbed method. Neither record coincided with a setting change.

A separate supervised test uses nearest class means for pump leakage
(weak or severe). Train on the other two cooler settings. Divide each
feature by its training standard deviation and omit constant features.
The table shows true positives / false positives. Each held-out group
has 328 leak cycles. Other components can be faulty in both classes.

| Held-out cooler | No leak cycles | Cycle means | Waveforms | Centered waveforms |
| --- | ---: | ---: | ---: | ---: |
| 3% | 404 | 328 / 15 | 327 / 15 | 114 / 333 |
| 20% | 404 | 0 / 0 | 0 / 0 | 0 / 0 |
| 100% | 413 | 328 / 222 | 328 / 209 | 0 / 1 |

Centering subtracts each sensor's own cycle mean. This was a follow-up
after seeing the first two results. It failed to improve transfer.
These folds share a rig and can use later training cycles. They measure
transfer between settings, not prospective performance. None of these
diagnostics changes the production detector.

## Regime recovery (#143, #146)

The default monitor reports new duration records for recurring
two-level signals. The conditional alternative remains experimental.
It improved one compressor replay but lost ground on SKAB.

### Historical decisions

- V11.4 (763f50c4) removed detector output from the regime basis.
  Keep this separation. A channel cannot set its own expectation.
- V11 (fa602c24, 27b2c009) used confidence-aware normalization and
  novelty. Recover the fallback to global estimates. Do not force the
  largest cluster to be the healthy state. Production may have several
  legitimate operating states.
- The OMR repair (33f260f) highlighted optimistic training residuals.
  Keep the final alarm calibration separate from model selection.
  The subsequent 66cbcc7 replay found additional false alerts.
- The earlier code moved under lab in 8e3e7fd and left in f045bc0.
  The operating map (ee9540f) remains a research comparator. The
  online monitor already uses shared coordinates for familiarity.
  Its default expectation remains linear with memory.

### Live diagnostic

The monitor learns a separate maximum duration per channel and level
from complete runs with observed entry and exit. Two completed runs
are the minimum evidence of recurrence. A missing value, a missing
column, an unknown level or a gap beyond the availability limit
breaks continuity. The first observed sample starts a lower bound.

Read evidence_trail.dwell_records on the verdict. Each entry gives
the channel, level, zero-based row within the batch, observed seconds,
longest reference duration, previous record and reference count.
One run can cross the prior record only once. The running record
changes independently of the fitted baseline. A long fault can
therefore hide a shorter recurrence from this diagnostic. A duration
record alone cannot classify a fault or consume an alarm budget.
Recovery requires matching bank and duration references.

### Replay

Run `uv run python -m evidence.regimes ../skab ../metro.zip` using
the archives above. ContextScorer uses the peer prediction as a
continuous operating coordinate. Equal-population bins estimate
local median error and robust spread. The bin count follows the
cube-root histogram rule. Interpolate between supported centers.
Outside that support use the original prediction and scale. Compare
forward Laplace loss on the second half of the fit partition per
channel. Refit accepted corrections on that partition's full history.
The production bank then uses the separate calibration partition.
Use Runtime(scorer_cls_override=ContextScorer) for an isolated pilot.

| Measurement | Default ridge | ContextScorer |
| --- | ---: | ---: |
| SKAB mean row ROC AUC, 34 runs | 0.760 | 0.752 |
| SKAB normal score lag-one correlation | 0.768 | 0.754 |
| MetroPT-3 reported leak windows with alarm entry | 1/4 | 2/4 |
| MetroPT-3 alarm entries outside reports | 616 | 217 |
| MetroPT-3 observed minutes classified as alarm | 84,595 | 36,120 |
| MetroPT-3 observed minutes classified as change | 132,600 | 180,775 |

For SKAB, fit on the normal recording and score each experiment
separately. Measure lag on the second half of normal data after
fitting the first half. Neither model passed bank calibration on
the full normal recording. ContextScorer won 11 of 34 comparisons.
In a separate check OperatingMap residuals averaged 0.649 AUC.
Score ranking is not alarm recall.

For MetroPT-3, count transitions at the end of each 60-row batch.
The two ContextScorer entries were in May and June. The monitor
spent almost the entire replay in alarm or change. Most of the
difference is reclassification. This is not evidence of recovery.
No scheduled rebuilds or automatic re-anchors ran in this replay.

Before record tracking, crossing the fixed reference maximum alone
gave 1,466 unmatched channel observations and overlaps in three
reports. With tracking both models produced 48 channel records at
25 distinct timestamps. April and June each contained one timestamp
with three related channels. The other 23 timestamps were outside
the reports. Neither count is an independent machine alarm.

### Additional score comparisons

Generate matched healthy and changed signals with bench.cases.make_case.
Use both seeds, all five asset types and all four onset ages. Give
the healthy control the same length. Check equality before onset.
Fit only on that prefix and compare event rows with their healthy
counterparts. Average per-case ROC AUC over 120 development pairs
and 80 judging pairs, separately by intervention.

| Intervention | Dev ridge | Dev context | Judge ridge | Judge context |
| --- | ---: | ---: | ---: | ---: |
| Machine step | 0.874 | 0.870 | 0.916 | 0.914 |
| Machine ramp | 0.820 | 0.822 | 0.876 | 0.876 |
| Sensor offset | 0.793 | 0.830 | 0.854 | 0.861 |
| Sensor drift | 0.742 | 0.775 | 0.791 | 0.796 |
| Legitimate new level | 0.844 | 0.799 | 0.917 | 0.919 |

The last row measures how different a new operating point looks.
A high score there can cause an unwanted alarm.

### Online nonlinear check

A separate experiment appended each raw channel squared to the
online feature vector. The precision matrix excluded the entire
target group, including its square. The extra block also participated
in the shared-coordinate projection. This was a disposable experiment.
The shipped online monitor is unchanged.

For each of the five bench asset types and its two seeds, replay
eight days at one-minute cadence in 60-row batches. Compare healthy
operation, step and ramp wear, and sensor offset and drift. Faults
start after three days. Both methods missed all 40 events across
these 50 paired cases. Neither raised a fault on the ten healthy
controls or before onset. This exposure cannot establish the annual
false advisory rate.

On healthy controls, take the median level-zero independence weight
over sensors at the end of each run, then the median across runs.
The weight increased from 0.0224 to 0.0230 on development assets
and from 0.0465 to 0.0556 on judging assets. More weight did not
translate into earlier detection. Issue #146 remains open.

## Cold-start and transition review (#143, #146)

Keep alarm calibration separate from early observations. Accelerating
the first calibration produced many more alarm hours on healthy assets.
The shipped change adds provisional information without changing any
alarm threshold, training schedule or alpha allocation.

### Runtime behavior

After the first batch, a monitor without a bank can report
`evidence_trail.provisional`. It fits the ledger-masked prefix before
the new batch and refreshes when observed history doubles. The first
batch has no independent predecessor. A restart rebuilds this preview
from the store. It does not resume a frozen preview at its former age.

Calibrated monitors use `evidence_trail.operating_context` with a
reference fixed at calibration. Both paths report reference rows.
A larger step means the first absolute channel change in the batch
above that channel's largest reference step. The row is zero-based.
The runtime includes the previous reading across batch boundaries.
Missing pairs and gaps beyond the availability gap limit cannot
produce a step. The comparison uses raw changes, not rates. It is
sensitive to cadence and outliers. Constant or incomplete training
channels do not participate.

The map uses two-level signals or numerical levels separated by gaps
larger than two Gaussian noise envelopes. Estimate noise from the
median absolute deviation of first differences. Each level must
have at least two visits. The last row gives a tuple of level indices.
`seen` reports whether that tuple occurred before. It does not test
whether a value is beyond the training range. Level indices can
change after a refit. Neither a new combination nor a large step is
a fault verdict. A correlated group of tags can describe one control.

### Replays

Run `uv run python -m evidence.mode_replay ../metro.zip`. The synthetic
tests use both seeds. Count exact transition rows over the same five
days after day three. The compressor input excludes the unloader.
Batch labels come from the simulator commands. The primary heater
is excluded but other command signals remain available.

| Training history | Compressor matches / 123 | Batch matches / 72 |
| --- | ---: | ---: |
| Six hours | 123 | 0 |
| One day | 123 | 54 |
| Three days | 123 | 72 |

There were no extra transitions in these synthetic cases. The six-hour
batch model abstained. On MetroPT-3, exclude all February two-level
channels and compare with COMP as a proxy for load transitions.
Only H1 qualified. Its five levels matched 15,775 transitions, missed
4,505 and added 11,013. COMP is a switch, not full regime truth.
This result does not support automatic reclassification.

For each asset type, seed and onset age, compare the first 60 minutes
with a healthy twin. Fit exactly the pre-event prefix and check the
first change in the batch using that prefix's last reading.

| Scenario | Step recorded / 40 | First row / 40 |
| --- | ---: | ---: |
| Healthy | 6 | 0 |
| Abrupt machine wear | 32 | 29 |
| Gradual machine wear | 6 | 0 |
| Sensor offset | 22 | 21 |
| Sensor drift | 6 | 0 |
| New operating level | 17 | 9 |

Two abrupt wear records and one sensor offset record occurred at
the same row as on the healthy twin. All ramp and drift records
matched their controls. These are change observations, not alarm
recall. Production can see a different prefix and batch boundary.
A separate SKAB replay with the normal recording as reference found
such steps within 14 of 34 events and 19 outside. Count only the
first record in each 60-row batch. No labels enter the map.

### Rejected changes

Replay seven days in hourly batches of 60 rows through Runtime with
the conditional ridge scorer. Use both standard seeds for each bench
asset and two independent five-channel Gaussian controls. Onboard
after the first batch. Retain normal staggering and scheduled checks.
The preview supplied reference information at hour two on all 12.
The original and final services first scored a calibrated batch in
hours 29 to 159 on ten streams. Both batch streams stayed unarmed.
The aggregate counts matched across builds.

| Version | Calibrated hours | Alarm or escalation hours | Change hours |
| --- | ---: | ---: | ---: |
| Original and final, each | 762 | 247 | 97 |
| Retry on history doubling | 1,734 | 1,070 | 304 |

All streams were healthy. These hours include latched alarms and
cannot estimate independent false alarm arrivals. The rejected path
first scored both independent controls at hour three, versus hours
99 and 29. A mixed-version worker test failed during that experiment
when its workers used a different monitor cache key. Verify the
stable revision separately.

A second rejected experiment scored differences of adjacent means
over dyadic widths. It used inverse covariance to condition on peers
and a Gaussian tail allowance split across widths, channels and rows.
It registered changes on 34 of 40 healthy synthetic controls, with
945 starts. On SKAB it hit 18 events with 107 outside starts and
41 starts in a separate normal half-split. MetroPT-3 had two matching
windows and 6,832 outside starts. This is not a valid deployment rule.

The online research monitor has a separate speed limit. With a full
512-entry reference it uses 64 neighbours. Even a record residual
has rank at least 1/65. For ten channels at one-minute cadence the
level-zero threshold is 85,731,480. Starting at zero, iterating
R = (R + 1) * bet(1/65)^weight takes 15 rows at weight one,
251 at 0.05 and 1,125 at 0.01. These are idealized constant-weight
examples for one scale. They exclude classification, other scales,
warm-up and downtime. The runtime uses a separate alarm bank.

### Healthy alarm attribution

For the ten streams that armed, fit AssetMonitor on the prefix before
the first calibrated batch and process the rest through EpisodicMonitor.
This independent replay reproduced the 247 alarm or escalation hours.
Six streams entered alarm, escalation or change. In each case the
main magnitude bank was alarmed at the first such verdict. Four
entered by the second scored batch. Domain priority can hide concurrent
triggers. The first affected hour and the total time in alarm answer
different questions because the bank latches.

With the same cut points, ContextScorer reduced the number of affected
streams to five but raised alarm or escalation time to 257 hours.
It is still an experimental option. A good fit to the first operating
state does not show coverage of later states.

## Episode decisions (#146)

The alarm bank remembers the peak. The episode now also reports
whether recent prediction errors still support that peak. This
decision applies in EpisodicMonitor, including Runtime. It does
not change AssetMonitor bank thresholds or the online experiment.

Read `evidence_trail.course` on a magnitude alarm. A label describes
the evidence, not the physical cause. The narrative explains it.

- Observing keeps the first alarm visible.
- Persistent deviation means two or more successive elevated batches.
  Elevation requires a batch peak above the calibration maximum or a
  mean above the largest calibration block mean.
- Unfamiliar means the latest combination of learned levels was absent
  from the reference. This does not identify all new operating points.
- Incomplete means a missing input, a timing gap, invalid scores or
  absent cadence. Neither incomplete nor unfamiliar evidence can
  authorize an automatic baseline change.
- Other evidence means an additional bank holds an alarm. The
  magnitude recovery rule cannot downgrade it to watch.
- Confirming return requires at least two consecutive blocks at the
  longest calibrated scale after the initial alarm. The batch and
  both blocks must be inside the upper reference bounds. At least
  one block mean must be at or below the calibration median of block
  means. A second qualifying batch moves the episode to watch.
- Returned to range keeps watch while errors stay within those upper
  bounds. It does not require crossing the median repeatedly. Renewed
  evidence releases this override. The existing episode logic then
  determines the verdict.

The two checks operate on trailing blocks and can overlap across
batches. Confirmation delay depends on batch size. Missing observations
and unknown combinations break recovery. The original peak and open
episode remain visible. Watch never certifies a repair or resets a
bank. Re-anchoring clears the course. A failed tick restores it.
A restart restores matching bank evidence and requires fresh recovery
confirmation. A prior watch can therefore reopen as alarm.

### Paired replay

Run `uv run python -m evidence.course_replay`. Each arm uses the same
fitted monitor and innovations. Disable only the course decision for
the control. Ten seeds each supply 6,000 reference rows and 20 hourly
batches of 60 minute readings. Change one of four coupled sensors by
four units. The pulse lasts two hours. Relapse adds the same offset
from hour eleven. The ramp grows linearly over the full test.

| Scenario | Alarm hours before | After | Alarm entries before | After |
| --- | ---: | ---: | ---: | ---: |
| Clean | 0 | 0 | 0 | 0 |
| Two-hour pulse | 200 | 69 | 10 | 14 |
| Sustained | 200 | 200 | 10 | 10 |
| Ramp | 174 | 174 | 10 | 10 |
| Relapse | 200 | 159 | 10 | 19 |

The same ten seeds informed development. Count alarm and escalation
as active. A re-entry after watch counts again. All ten relapse
cases were active in the first relapse batch. One stayed active
throughout. Attributing every re-entry to a new fault would
overstate detection.

Earlier attempts on the pulse cases gave 80 hours and 44 entries
when every recovery check required a median crossing. Retaining
watch inside the upper bounds gave 37 hours and 17 entries. That
version also downgraded one batch during each of two simulated
compressor faults. The final version requires confirmation.

### Checks outside the development cases

Repeat the five cases with seeds 100 through 104, offsets of one
and two units and batches of 15, 60 and 120 minutes. Scale the ramp
endpoint with the offset. Count active batches times batch duration.
In 150 paired comparisons, first entry times matched the control.
No active control batch during an injected deviation moved out of
alarm or escalation. For the pulses, active time fell from 557 to
234 hours and entries rose from 36 to 57. The same five reference
streams recur across settings. These are sensitivity checks.

At the healthy replay cut points above, ten of twelve streams armed.
Alarm or escalation time fell from 247 to 222 hours. This replay
uses the episode layer without scheduled service rebuilds. On the
three-day training and five-day simulation replay, only 20 of 50
cases armed. Compared with 3832211, active time and entry counts
matched for each type. The four armed legitimate level changes
still caused 348 alarm hours and eight entries.

Repeat the regimes command above. The earlier MetroPT-3 results
are the baseline. The new episode rules increase the alarm burden.

| MetroPT-3 | Default | Experimental ContextScorer |
| --- | ---: | ---: |
| Reported windows with an alarm entry | 1/4 | 2/4 |
| Outside entries before | 616 | 217 |
| Outside entries after | 628 | 312 |
| Observed alarm minutes before | 84,595 | 36,120 |
| Observed alarm minutes after | 88,855 | 46,980 |

Reports may omit events. Outside entries measure operator workload.
Both scorers still refuse calibration on the SKAB normal reference.
The episode rule cannot fix a poor reference or identify a safe
new regime. These results do not support unattended operation.
