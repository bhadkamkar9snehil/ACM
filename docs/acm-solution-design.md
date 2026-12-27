# ACM solution design and plan

Written 2026-12-26, updated 2026-12-27. Steps 1 to 3 of the plan are done:
the method is one tested module, `src/detector.py`, and passes gate G on
five known and three held-out simulated asset types. **Section 10 has the
current results and replaces the numbers in sections 1 and 5.** It runs in
the bench only; the service does not use it yet. Where it conflicts with `acm-design.md`
parts 4, 7, 8 and "Next change to the design", this document is the newer
view. The goal and constraints in `acm-goals-and-routes.md` are unchanged.

## 1. The answer

**What has been wrong.** Since the first version, ACM has repeatedly
judged data with something that same data helped to define: the baseline,
the scale, the regime, the fusion weight, the model choice or the evidence
weight. A fault then hides itself. Each era fixed one instance and
introduced another.

**What to do.** Build ACM around one law and make every part obey it:

> No quantity used to judge a row may be computed from that row, from
> anything after it, or from any other row still under suspicion.

**The method.** Predict each channel from the others with two models that
learned from separate stretches of life. Claim a fault only when all of
these hold:

1. both models see the same channel off in the same direction;
2. the size of the error is beyond what healthy life supports at the
   advisory budget;
3. the asset is in an operating place it already knows, where "place" is
   defined without the judged channel;
4. the error is seen again at least one correlation time later, and the
   average over everything in between is outside the limits too.

If the relations change in a place ACM does not know, it says "changed,
not familiar" and claims no fault.

**How far this is proven.** It is the best detector ACM has had on the
synthetic bench at young ages, and it is not finished. On fresh seeds it
flags 72 of 160 machine faults. The best earlier method, `paired`,
flagged 45 of 160 on a separate set of seeds. It finds faults from day 3,
where `paired` finds almost none. It holds the false-advisory budget on
four of five asset types and **fails it on the pump** (18 in 6.6
asset-years, about 2.7 a year against a budget of 1). On real rig data
(SKAB) it correctly stays silent in unfamiliar conditions, and so finds
nothing. ACM is therefore not solved. Section 7 gives the ordered steps
and the gates that would show it is.

## 2. Verdict on the external analysis

The analysis ("Separating operating regimes from equipment degradation")
is sound engineering on its main point: operating condition and health are
separate variables, and health is a change in relations at a given
condition. ACM reached the same view in the July rethink plan. Its
diagnosis of ACM is wrong in one decisive way. It says to improve the
residuals and keep the evidence layer. The measurements say the reverse
(section 5, checks 1 to 3).

| Recommendation | ACM record | Decision |
|---|---|---|
| Health given condition, not one normality score | Already the design | Keep |
| Regimes as continuous geometry, not clusters | Clusters failed repeatedly (section 3) | Keep; no clusters, no HMM |
| Detectability: how much of a fault lies outside normal variation | Design part 8, never built | **Adopt**, as minimum detectable change (section 4) |
| Novelty x inconsistency table | Partly in design part 5 | **Adopt the two axes, correct the table.** Real changes of level were mostly novel *and* inconsistent (42%); the "novel but consistent" cell held only 11% |
| Residuals first, evidence later | Contradicted by checks 1 to 3 | Reverse the order |
| Relations chosen for invariance across regimes | Not tried before | Reject for now. Measured: no better at telling a fault from a new level (AUC 0.77/0.88/0.67 against 0.80/0.91/0.70 plain). Published results also report it failing outside narrow linear settings |
| Mode-specific subspaces, switching state space | Discrete-state methods are ACM's most repeated failure | Reject |
| Forward and inverse performance models | Needs to know which tag is setpoint or effort | Reject the labels. Predicting every channel from the others already contains both directions |
| Hierarchical fleet learning | Needs similar assets to be marked; breaks asset independence | Reject (owner constraint) |
| CUSUM with chosen k and h, loss weights lambda and gamma | Tuned numbers | Reject the constants, keep restarting evidence |
| Protected reference | Masking and capped recency exist | Keep, strengthen (section 6.6) |
| Reference maturity by independent cycles, not days | Block counting exists | Adopt: effective sample size decides maturity |
| CARE as final independent judge | CARE is development data and pre-aggregated | Reject |

Factual cautions. The 0.768 and 0.754 figures it treats as residual
quality are lag-one correlations of the SKAB normal *score* for two
scorers. Its claim that ACM already has substantial ability to detect
change does not match the record (online monitor: 2 of 30 machine faults).
One cited 2026 paper could not be found.

## 3. What the history shows

| Era | What was used | What happened |
|---|---|---|
| Nov 2025, first import | AR1, PCA, Mahalanobis, isolation forest, GMM and OMR detectors, weighted fusion, CUSUM episodes, regime clusters | Rich signals collapsed into one score |
| Nov to Dec | Forecasting, remaining life, dashboards | Built on unreliable detection; disabled twice |
| Dec to Mar 2026 | Regime versions, lifecycle, confidence | Clusters flapped or called everything novel. Health features inside the clustering hid faults; removed in v11.4 |
| v11.15 to v11.17 | Accuracy audit, cold-start detector | Baselines contaminated by the faults they judged: 0% detection for months on one unit |
| June | Wind-farm (CARE) work | One farm to F1 0.92 by rules that did not transfer: farm C recall rose 0.59 to 0.78 while false alarms went 3 to 11 |
| July | Rewrite: e-process, evidence domains, episodes, service | Sound plumbing and a real false-alarm guarantee; weak and slow detection |
| Nov to Dec | Goal reset, bench, online monitor, `paired` | First honest measurement. Budget held, detection failed |

Recurring causes, in order of damage:

1. **Self-reference.** Health features in regime clusters, contaminated
   baselines, fusion weights tuned on the run being judged, per-batch
   scaling, thresholds from the judged window, in-sample residuals, and
   now the online monitor learning its evidence weight from the fault.
2. **Size thrown away.** Scores clipped at 10, and ranks. A rank among n
   healthy blocks can never be rarer than 1/(n+1), so a 70-sigma error
   and a 3-sigma error look the same to a young asset.
3. **Hard states**, which flip at boundaries and absorb faults.
4. **One fused number**, which averages away a single bad channel.
5. **Rules shaped by one dataset.**
6. **Features built on top of detection that did not work.**

What worked and stays: asset independence, the append-only UTC store,
restart continuity, held-out calibration in serial chunks, masking of
fault episodes, the stuck/missing/frozen checks (27 of 27 found), and the
bench itself.

## 4. What the mathematics allows

These limits hold for any method. They set what ACM may promise.

1. **Delay has a floor.** With one false advisory a year allowed, the
   delay to confirm a change is at least about log(ARL) / KL, where ARL is
   the allowed mean time between false alarms and KL is the information
   per independent block. Rank evidence is capped at log(n+1) per block,
   so ranks alone make a young asset slow whatever the fault size.
2. **There is no free certainty for a given condition.** Exact
   distribution-free guarantees conditional on the operating point are
   impossible in general (Barber and others, 2021). Speed on a young asset
   needs an assumption about tails. ACM should state the assumption and
   audit it, not hide it.
3. **The assumption proposed.** An hourly median residual, compared with
   healthy blocks, follows a Student-t predictive tail. With N independent
   blocks, N = blocks / correlation span, and kurtosis k:

   ```
   z   = (window mean - centre) / (s * sqrt(1/K + 1/N))
   dof = 2 N / (k - 1) - 1        K = independent blocks in the window
   ```

   Heavy tails and serial dependence reduce the degrees of freedom, so
   ACM becomes more cautious by itself.
4. **Minimum detectable change (MDC)** = t quantile at the budget x s x
   sqrt(1 + 1/N). It uses healthy data only. It is the learning stage, the
   published limit and the maturity test in one number.
5. **Some cases cannot be told apart from data alone:**
   - a fault that moves the channels exactly as normal operation does;
   - an asset that was already faulty and stable at t=0;
   - a permanent stable change after which the asset never returns to a
     familiar place;
   - a deliberate retune with the same signature as a fault.

   For these ACM can only say "changed" or "cannot see". That is the
   correct output, not a gap to be tuned away.
6. **The usable difference between a fault and a regime.** A fault follows
   the machine back to places it already knew. A regime does not. This is
   why evidence counts only in familiar places.

Sources: [limits of conditional inference](https://arxiv.org/abs/1903.04684),
[e-detectors](https://arxiv.org/abs/2203.03532),
[conformal CUSUM](https://arxiv.org/pdf/2412.03464),
[conformal test martingales](https://arxiv.org/pdf/2102.10439),
[risks of invariant risk minimization](https://arxiv.org/pdf/2010.05761).

## 5. What was measured

Synthetic data comes from `src/bench`. It was written by the same hand as
the methods and its faults are large. These numbers compare methods; they
do not predict field performance.

**Check 1. Near-perfect expectation.** The online monitor was fed each
case minus its healthy twin plus fresh noise. It found 1 of 40 faults,
against 5 of 40 on the real channels. A better expectation cannot rescue
that evidence layer.

**Check 2. Why.** The weight given to evidence was 0.36 before a step
fault and about 0.001 at the first refresh, 8 hours into it. In
`src/online.py`, `_commit()` adds live scores to the dependence sums at
once and `_refresh()` uses them, so an undeclared fault is read as serial
dependence and mutes itself.

**Check 3. The signal is there.** With a plain linear prediction, 99% of
hours after a machine step at day 14 lie beyond the healthy maximum
(median 69 sd). So do 53% of hours after a legitimate new level, which is
why condition 3 exists.

These contradict the November conclusion that "the expectation model is
the weak part, not the test". The ablations run through that monitor
(quadratic features, local error correction, learning delay) measured the
muting, not the ideas. Treat them as not done.

**Check 4. Production e-process.** Its false-alarm promise holds. But its
wealth has no floor: with 30 calibration blocks a 50-sigma fault takes 4
blocks to detect on a fresh asset and 648 after 2,000 healthy blocks. The
weekly rebuild hides this by resetting, which also discards evidence that
is still building.

**Check 5. Failed prototypes.** Magnitude evidence without agreement gave 2 to 16
false advisories in 1.0 asset-year across variants. Two explanations were tested and
refuted: measuring the spread at the window's own length changed nothing
(3 against 3), and choosing the model on a separate slice did not stop
richer models raising false advisories (10). Agreement of two models did
(0). Choosing models by MDC ranks them sensibly but is not yet safe.

**Check 6. Frozen runs.** 40 machine and 40 sensor cases per age, 20
legitimate new levels per age, 200 healthy 60-day lives. Ages at onset:
6 hours / 3 days / 14 days / 45 days.

| Method | Seeds | False in 32.9 asset-years | Of which pump (6.6 y) | Machine found | Sensor found | New level called a fault |
|---|---|---|---|---|---|---|
| `paired` (ranks) | 9000 | 2 | 2 | 0/1/16/28 | 1/5/12/20 | 0 of 80 |
| Two models + size + place | 9000 | 39 | 34 | 0/22/28/30 | 0/16/18/25 | 8 of 80 |
| Same, repeated | 10000 | 41 | 31 | 0/21/20/33 | 0/16/14/24 | 12 of 80 |
| **Same + recurrence** | 10000 | **19** | **18** | 0/18/20/34 | 0/13/13/24 | 6 of 80 |
| Same + recurrence, no place gate | 10000 | 134 | 58 | 18/26/19/36 | 16/21/11/23 | 27 of 80 |

What this shows:

- Size evidence brings useful detection forward from weeks to days.
- The place gate is essential. It is also why nothing is found at 6 hours.
- Before recurrence, all 34 pump advisories of the 9000 run came from
  single hours, 28 of them after day 32. The likely cause, not yet
  confirmed, is hours spent passing between speeds: "place" uses the
  hourly mean and does not know that the asset is moving. Recurrence
  removed 22 of 41 at a cost of 2 of 74 machine detections.
- Recurrence was added after seeing the pump result. The generators have
  now been seen, so they are development data from here on. "Found" counts
  any advisory after onset, including a few that chance would give.

**Check 7. Real rig data (SKAB, seen before, so development only).** With
the normal recording as reference and no place gate, 25 of 34 records
alarm before the fault starts: the normal recording comes from different
conditions. With the gate, no record alarms at all. Using only the minutes
before each fault as reference, 6 of 33 are found, median 3 minutes. The
lesson for the product: the reference must be the asset's own recent life
in the same places, and ACM must say when it has none.

Not run: MetroPT-3 and CARE (their hosts are blocked from this machine),
halve-and-double tests of the candidate, cost per row, and the repository
test suite (no product code changed).

## 6. Architecture

```
rows -> 1 intake -> 2 expectation (A, B) -> 3 place -> 4 evidence
                                                         |
     store <- 6 generations (what may be learned) <- 5 episodes -> 7 advisory
```

One asset is one independent world. All state fits in a bounded record per
asset and is saved with the existing SQLite continuity.

### 6.1 Intake (exists in `online.py`; extend)

Per value: present, moving, plausible. Missing, stuck and frozen are
advisories of their own and never reach learning. Add timestamp checks
and typing of mode channels (few values, visited repeatedly). Mode
channels are context and are not judged.

### 6.2 Expectation

- For every channel, a ridge regression on all other channels. Its own
  history is never an input, so it cannot track its own fault.
- Two copies: A learns from the first half of the reference life and is
  scored on the second; B the reverse. Neither is ever scored on what it
  learned.
- Ridge strength comes from generalized cross-validation inside the
  learning half.
- Start linear. Memory inputs (smoothed copies, for heat and lag), then
  nonlinear ones, are later rungs. A rung replaces the one below for a
  channel only if it lowers MDC on both halves *and* passes the healthy
  gate. Measured today, richer rungs fail that gate.

### 6.3 Place

- Directions in which several channels move together, kept when they rise
  above the noise edge for that amount of data.
- For channel j, place is computed without j. Familiar means no farther
  from learned life than the held-out healthy half was, with a leverage
  check on the predicting channels.
- To add: whether the asset is moving. Place then includes the smoothed
  copies, so "passing through 80% speed" and "sitting at 80%" differ.
- Unfamiliar hours are neither fault evidence nor learned as normal until
  the asset has returned or stayed without trending.

### 6.4 Evidence

- Unit: the mean residual of one hour. Windows of 1, 2, 4, ... hours up
  to half the reference.
- Tail probability from section 4, multiplied by hours per year,
  channels, and i(i+1) for the i-th window length. This spends the budget
  of one false advisory per asset-year across every look.
- A and B must agree in sign, and the *less* convinced of the two counts.
- Recurrence and persistence: a second exceedance of the same channel and
  sign, at least one correlation span later, with the average over the
  whole interval also outside. Normal hours in between count against a fault.
- Rank evidence (`paired`) runs beside it as the conservative check.
- Nothing accumulates negative credit, so long health does not delay
  detection.

### 6.5 Episodes and kinds

| Data | Relations | Place | Kind |
|---|---|---|---|
| bad | - | - | data fault |
| good | one channel off; replacing it restores the rest | familiar | sensor suspect |
| good | several channels off | familiar | machine |
| good | off | not familiar | changed, not familiar (a notice) |
| good | hold | not familiar | new operating state (a notice) |

Notices have their own reported rate and never count as fault claims.
Without the place gate the bench gave about four a year per asset, so they
must be grouped before an operator sees them.

An episode closes when readings return and stay. A stable change that
never returns is reported as "changed and stable" and learned as a new
generation. It is never silently absorbed. Anything still trending is
never learned.

### 6.6 Generations: what may be learned

This is where the law is enforced.

- A generation is a frozen set: A, B, scales, spans, places. It is never
  updated in place.
- A new generation is built each time life doubles, then every 1,024
  hours. That cap is a structural constant inherited from `paired` and
  still needs its halve-and-double test.
- It may use only rows that were judged by the previous generation and
  belong to no open episode or unresolved exceedance.
- The previous generation keeps judging until the new one, scored on the
  same later healthy rows, has shown it is no less reliable.
- Old generations are kept (bounded, at doubling ages). Comparing the
  coefficients and centres of today's generation with old ones, in places
  both know, is the test for slow wear. Without this a fault slower than
  one generation is learned. The candidate measured above has that hole.

### 6.7 Advisory and honesty

One advisory per episode: kind, channel, since when, actual against
expected, growing or stable, and the MDC. Per channel ACM always
publishes its stage as "smallest change I can see now", the share of the
last week it could judge, and "cannot see" when effective blocks are too
few.

### 6.8 Self-audit

Each generation counts how often healthy hours pass milder levels, where
exceedances are common enough to count (for example those expected ten
times per generation). Many more than expected means the tail assumption
is false for that channel: ACM falls back to rank evidence there and
lowers the stage. This would have exposed the pump problem without labels.

### 6.9 Cost

Two linear predictions per channel per row, and a refit only when life
doubles. The research script replayed cases of up to 60 days at one-minute
data in roughly a core-second each. Production cost per row must be
measured at step 2 (today's online monitor takes about 0.5 ms).

## 7. Plan

Rules for every step: freeze the method, then run unseen seeds once;
report failures; a failed gate changes the design, not the gate.

**Standing gate G.** For *each* asset type separately: the one-sided 95%
upper limit on false fault advisories is below one per asset-year (at
least 3 healthy asset-years with none, or about 13 with up to 7). Machine
and sensor detection is no worse than `paired` at every age. Every
legitimate change called a fault counts as a false advisory and is
reported.

| Step | Work | Done when |
|---|---|---|
| 1. Make it real code (**done**) | Port the candidate to `src/bench` as one method with tests: the law (changing any later or suspect row cannot change a verdict), restart equality, NaN handling | Reproduces the last frozen table; law test passes |
| 2. Fix the pump (**done**) | Test the motion explanation first: are the false hours the transition hours? If yes, add motion to place. If no, find the cause before changing anything | Gate G on all five types with new seeds; cost per row recorded |
| 3. Unseen synthetic types (**done**) | At least three generators written before the method is run on them: closed-loop controlled, slow seasonal, few-channel (3 or fewer) | Gate G, method unchanged |
| 4. Real data | MetroPT-3 and SKAB as development. Then one raw labelled set not opened until the method is frozen | False rate within budget on healthy periods; some reported failures found; every miss explained |
| 5. Generations and slow wear | Section 6.6, old-against-new comparison, self-audit | Slow ramps over 60 to 180 days found; no fault learned as normal; budget still held |
| 6. Episodes and advisories | Section 6.5 and 6.7 with grouped notices | Sensor and machine told apart; episodes close unaided; notices under one a week per asset |
| 7. Shadow in the service | Runs beside today's monitor through `Runtime`, saved in SQLite, UI shows both | Soak and full test suite pass; restart gives identical results |
| 8. Switch and delete | New path decides; remove the old scorers, evidence banks and `online.py` detector | Nothing left that two parts of the code both decide |
| 9. Richer expectations | Memory, nonlinear and world models as rungs | Only where they lower MDC and pass gate G |

Deliberately not done: tuning the current online detector (replaced;
only its data checks are kept), patching the production e-process before
step 8, forecasting, remaining life, new dashboards, more detectors.

**Stop rule.** If step 2 cannot bring the pump inside the budget with an
explanation that holds on step 3's unseen types, the tail assumption of
section 4 is wrong. ACM then keeps rank evidence for fault claims,
accepts detection after weeks, and uses size evidence for notices only.

## 8. Decisions for the owner

1. **Budget meaning.** Replace "probability per anchor" with "mean time
   between false advisories". This changes a listed invariant. Needed at
   step 7. Recommended: yes.
2. **Stated tail assumption.** Accept an audited assumption in return for
   detection in days instead of weeks. Recommended: yes, with the audit.
3. **Verdict contract.** Add sensor suspect, changed-not-familiar, stage
   and MDC to the frozen v1 fields, as a v2. Needed at step 6.
   Recommended: yes.

Steps 1 to 5 need none of these.

## 9. Risks

- The bench and the method share an author. Step 4 matters more than any
  synthetic result.
- Assets that rarely repeat a place will mostly get notices. ACM will say
  so, but it will find little there.
- With three or fewer channels there may be too little redundancy to
  predict one from the rest. Step 3 tests this.
- A young asset with a fault from t=0 looks normal to itself. Nothing in
  this design fixes that.

## 10. Results of steps 1 to 3 (2026-12-27)

All runs used seeds not used before for that method version. "Upper limit"
is the one-sided 95% Poisson limit on false fault advisories per asset-year;
the budget is 1.

| Asset types | Healthy asset-years per type | False advisories | Worst type, upper limit | Machine found, by age | Sensor found, by age | Normal change called a fault |
|---|---|---|---|---|---|---|
| Five known types | 16.4 | 6 (pump 5, motor 1) | pump, 0.64 | 2/17/21/35 of 40 | 0/7/15/18 of 40 | 5 of 80 |
| `paired`, same event cases | 3.3 | 3 (pump 2, exchanger 1) | not established | 0/2/19/31 | 0/3/12/18 | 0 of 80 |
| Three held-out types | 16.4 | 6 (gearbox 5, fan 1) | gearbox, 0.64 | 0/1/10/22 of 24 | 0/5/8/14 of 24 | 0 of 48 |
| `paired`, same event cases | 3.3 | 0 | not established | 0/2/4/13 | 0/4/2/11 | 0 of 48 |

Ages at onset are 6 hours, 3 days, 14 days and 45 days. The held-out types
are a fan under flow control, a chiller with weather and a long trend, and a
three-channel gearbox with an unmeasured load. They were written before the
method was run on them, and nothing was changed afterwards.

**What fixed the pump.** Hours in which the speed was changing were 4% of
pump life and 67% of the exceedances. The rest was a slow bearing warming up
after a start. Both are brief, with normal hours between them, and the
recurrence rule ignored those normal hours. Requiring the change to persist
across the interval took the pump from 6 to 2 in a development run while
machine detections went from 38 to 37 of 80. These were tried and rejected:

| Idea | Result (development seeds) |
|---|---|
| Separate limits for settled and unsettled hours | pump 14 to 5, but motor 0 to 7 |
| Local correction from similar past hours | pump 6 to 6, batch 0 to 4 |
| Error scale that widens with unfamiliarity | pump 6 to 12 |
| Smoothed past values as inputs | 14 false against 6, fewer detections |

**Constants.** Halving and doubling the first reference (24 h) and the
reference cap (1,024 h) left false advisories at 3 in 32.9 asset-years and
machine detections at 35 to 37 of 80. The grid of ridge strengths and the
two-half split were not varied.

**Cost.** About 1 microsecond per row, against about 500 for the online
monitor and 6 to 9 for `paired`, because everything is computed from hourly
means and covariances. Memory does not grow with the sampling rate.

**Still wrong or missing.**

- A finding does not stop the next reference from learning the hours it
  covers. The third part of the law waits for step 5. Until then the method
  must not run unattended.
- Nothing useful is found in the first day, and little in the first week on
  the held-out types. The fan needs weeks, because its dampers are not
  measured.
- Ten of the 12 false advisories fall in an asset's first week. The budget
  holds as a yearly average, but a new asset is more likely to raise one.
  Their individual causes were not examined; in earlier runs they were the
  first warm-ups of a slow bearing.
- About three "changed, not familiar" notices a year per asset on the known
  types. They need grouping before an operator sees them (step 6).
- Notices do not name the channel reliably, because a broken channel also
  disturbs the predictions of its neighbours.
- An hour with any missing value is skipped whole. Intake must drop a dead
  channel instead (step 6).
- No real labelled data has been judged. This is step 4 and it is next. It
  needs the UCI (MetroPT-3) and Zenodo (CARE) hosts.

## 11. Design choices made while building, and the alternatives

| Choice | Alternatives considered | Reason |
|---|---|---|
| Hourly means and covariances | raw rows with hourly medians; numba or GPU | Same detection, far less work in bench and product |
| Persistence across the interval | CUSUM with chosen k and h; settled-hours limits; local correction; memory inputs | The only one that fixed the pump without new false alarms or a tuned number |
| Name the strongest channel | first channel; list all | First channel depended on column order |
| Own t quantile | add scipy | Fifteen lines, checked against scipy, no new product dependency |
| `pytest-xdist` by default | skip or shrink slow tests | No test weakened |
| Bench builds cases in workers | cache cases on disk | Saves about a second; a stale cache would cost far more |
| New held-out types | reuse compressor and exchanger | Those have been seen many times |
| Keep `paired` and `online.py` for now | delete at once | `paired` is the baseline; `online.py` holds the data-fault checks step 6 needs |

Scripts and tallies: `archive/experiments-2026-12-26/`.

## 12. Real raw data (2026-12-27, #148)

Cold start from the first row, one fixed method, no labels as input. Run with
`python -m evidence.real`. "Chance" is what the same notices reach on average
when the whole sequence is shifted in time. A notice up to a day after an event
counts for it.

| Data | Role | Events | Result |
|---|---|---|---|
| MetroPT2, train compressor, 1 Hz, 3 months | first contact | 2 reported failures | 2 of 2 found (chance 0.12, p 0.015); 3 notices, all inside |
| Aventa wind turbine, 1 Hz, 1.25 years of data | first contact | 112 spells of the controller's alarm state | 13 fault claims, 12 inside (chance 4.5, p 0.0025); 12 of 112 spells claimed |
| MetroPT-3, train compressor, 0.1 Hz, 7 months | development | 4 reported leaks | 3 of 4 found (chance 0.79); 21 notices, 3 inside |

What this does and does not show:

- The 13th turbine claim is a wind sensor that read exactly 0 for 16 hours while
  the rotor turned. A real fault, not in the alarm state.
- 100 of 112 alarm spells got no fault claim. Many are short, and a repeat of
  what a reference already saw is not new to it. This is the largest open gap.
- On the turbine ACM sees the stop that the alarm causes (blades feathered with
  wind available). That is recognition of a fault state, not early warning.
- The compressor failures are reported as "operation" or "changed", never as a
  fault: the leak keeps every relation and only makes the machine run longer.
- MetroPT2 is the same kind of machine as MetroPT-3, on which the third claim
  was developed. It is a new recording, not a new kind of asset.

**CARE is not raw data.** Farm A has 81 columns for 47 signals: 27 are maximum,
minimum or standard deviation of others and 8 are energy totals. Rows are
10-minute averages, most temperatures are rounded to a degree and power is
rescaled. On four turbines (about a year each) all 81 columns gave 76 fault
claims and the 46 averages gave 26, against a budget of about 4, and none of the
4 documented faults was claimed in its window. Many of the claims in the
81-column run came in weather colder than anything learned: the model
extrapolates while the place is judged familiar. Open.

**Sealed for the final test, not opened:** water-supply pumps (Zenodo 13808085,
one year, separate raw sensors, recorded faults) and PreDist (Zenodo 19496480).
The UCI hydraulic rig is not used here: 37 hours with faults from the start.

### 12.1 Is ACM fitted to these data? (audit of 2026-12-27, #149)

Run with `python -m evidence.real NAME FILE --audit`.

- **A dependence on units was found and removed.** A flat channel was recognised
  by an absolute size, so MetroPT-3 gave 26 or 20 notices depending on units.
  The size is now relative to the channel's own numeric resolution. Notices are
  identical under any units, zero point or column order; a test pins it. The 3
  MetroPT-3 fault claims, all outside reported leaks, went away with it.
- **The changes prompted by MetroPT-3 also helped where they were not made.**
  Version before them against version after: MetroPT2 1 of 2 failures to 2 of 2;
  turbine fault claims inside alarms 4 of 5 to 12 of 13. Simulated machines:
  false advisories unchanged.
- **First reference, 24 h:** halving or doubling it leaves the three results
  essentially unchanged.
- **Reference cap, 1024 h: not safe yet.** On the turbine, 512, 1024 and 2048 h
  give 5, 13 and 10 fault claims, of which 4, 12 and 9 are inside alarms. Claims
  stay about 2.5 times better than chance, but how much is found depends on the
  number, and the shipped value happens to look best. By rule 2 of the rules of
  evidence it must be replaced by something derived. It was set before any of
  these data were replayed and has not been moved.
- **A channel left out by hand.** The turbine's running daily maximum was
  excluded. With it: 11 fault claims, all inside alarms, 24 operation notices
  instead of 15. The conclusion holds; plug and play has to cope with it.
- **Development data from now on:** MetroPT2 and Aventa too, because their
  results are known. Only the sealed sets can judge.
- **Missing:** a plain baseline has not been run on the raw data (rule 5).

### 12.2 Memory derived, baseline run (2026-12-27, #150)

This replaces the Aventa and MetroPT-3 numbers of 12 and 12.1, and the
1024-hour reference cap wherever this document still mentions it.

**The rule.** With nu degrees of freedom an alarm limit is wider than with
endless life by the share (z^2 + 1) / (4 nu), and the limit itself is known only
to within 1 / sqrt(2 nu). Where the two meet, nu = (z^2 + 1)^2 / 8, more life
buys nothing. z comes from the false-advisory budget; the channel's correlation
span and tail weight turn nu into hours. A reference keeps what its median
channel needs. The neediest channel is not used: a rare switch asks for decades.
It gives about 200 hours for the simulated batch process and 4000 or more for
the heat exchanger. The constant is gone.

Chosen on simulated machines a year old, 16 cases per kind (seeds 20000-20001),
confirmed on 24 new ones per kind (seeds 20002-20004). "Swap" is a sensor
replaced on day 120; every life has an event on day 365.

| New seeds | Machine fault found | Sensor fault found | False faults, no swap | False faults after swap | Change notices, swap lives |
|---|---|---|---|---|---|
| 1024 h | 23 of 24 | 13 of 24 | 0 | 9 | 47 |
| Derived | 23 of 24 | 12 of 24 | 0 | 2 | 18 |

On the choosing seeds the derived memory was not better everywhere: machine
faults 14 against 16 of 16, sensor faults 9 against 10, false faults 5 against
3. Halving or doubling it changed detection by at most one case and false faults
not at all. Cost rises from 0.7 to 1.6 seconds per asset-year.

Tried and not taken: remember everything (same detection, 126 change notices
against 47 after a swap); drop older life that recent life contradicts (no better
than remembering everything); relearn as soon as an unfamiliar place is reported
(learns the fault: 5 of 8 fault claims instead of 8); relearn when it is left
(no gain).

**Raw data.** The plain alarm is each channel against its own running mean and
spread with the same yearly budget, closing after a quiet day.

| Data | Method | Notices | Inside an event (chance) | Events found (chance) |
|---|---|---|---|---|
| MetroPT2 | ACM | 3 | 3 (0.18) | 2 of 2 (0.12) |
| | plain, raw rows | 1, never closed | 0 (0.06) | 0 of 2 |
| | plain, hourly means | 12 | 0 (0.70) | 0 of 2 |
| MetroPT-3 | ACM | 23 | 4 (0.99) | 3 of 4 (0.79) |
| | plain, raw rows | 1, never closed | 0 (0.04) | 0 of 4 |
| | plain, hourly means | 34 | 0 (1.46) | 0 of 4 |
| Aventa | ACM, all notices | 14 | 12 (4.83), p 0.09 | 6 of 112 (3.3) |
| | ACM, faults only | 3 | 3 (1.03), p 0.23 | 2 of 112 (0.8) |
| | plain, both forms | 1, never closed | 1 (0.34) | 1 of 112 |

- **The turbine is no longer evidence for ACM.** The 12 of 13 fault claims
  reported in section 12 depended on the 1024-hour cap. With the derived memory
  there are 3, and nothing on the turbine beats chance at the 5 % level. The
  cap is not brought back: that would fit ACM to the turbine.
- On all three machines the derived memory exceeds the clean life on record, so
  ACM remembers everything there. Halving or doubling it changes nothing on
  these data because it never binds; only the simulated lives test the rule.
- The plain alarm is simple and weak: on raw rows it opens within the first days
  and never closes. Beating it on two compressors of one kind is a low bar. The
  production build (`current-tier0`) has not been run on these data.

A numeric defect was fixed on the way: with several thousand independent hours
the limit became not-a-number and ACM would have gone silent.

### 12.3 Persistent relationship faults (#151)

Duration cannot establish that a broken relationship is healthy. This
overrides the stable-change rule in section 6.5 for faults in familiar
conditions. Levels still adapt independently. A previously unseen operating
state without a fault can still enter the relationship reference.

At the point where outside evidence equals the reference length, freeze
relationship learning for the asset. Keep the original claims in
`Detector.persistent_faults`. Check successive blocks the size of that
reference, so recovery uses the same amount of history that triggered
protection. Discard these blocks. For each affected channel require a block
without a fault, enough familiar samples for two original windows separated
by the correlation span, and a mean inside both witnesses' limits. Resume
learning with subsequent hours only after all held channels clear.

A repair can take nearly two blocks to confirm. A permanent equipment
change that breaks an old relation may leave the hold in place indefinitely.
During a hold the relationship detector reports new fault channels but
suppresses change notices and repeats on held channels. Fault evidence for
additional channels can be split across block boundaries. A leak that looks
exactly like load is still an operation notice. This detector is used by
the witness benchmark and raw replay. It does not replace the service.

Synthetic check against 0ba6ea3: tests/test_detector.py plant, 1500 hours,
seeds 0 through 19. Change channel 2 from hour 150 through 899 by +10 or a
linear ramp from 0 to +20. Inspect the relationship reference at hour 900,
then replay 600 repaired hours. For the regime control apply the permanent
five-channel shift in test_new_operating_regime_still_learns at hour 150.

| Outcome | Before | After |
|---|---|---|
| Offset runs with suspect hours in reference | 20/20 | 0/20 |
| Offset runs with a fault after repair | 20/20 | 0/20 |
| Ramp runs with suspect hours in reference | 3/20 | 0/20 |
| Ramp runs with a fault after repair | 0/20 | 0/20 |
| Regime changes learned without fault | 20/20 | 20/20 |

The first ramp implementation waited for all channels to permit a refresh.
A weaker second fault left 804 hours pending. Protection now starts on the
first channel to reach parity. The largest pending ramp block at hour 900
was 68 hours in these runs.

The 222 development cases gave the same summary except timing. The 592
all-split cases gave 0 false fault advisories in 2.63 healthy asset-years,
8 unresolved control notices, 56/128 machine and 73/192 sensor detections.
These are simulation results. The raw results above predate this change.
