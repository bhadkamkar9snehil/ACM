# Experiments behind docs/acm-solution-design.md (2026-12-26)

Throwaway research scripts, kept so the numbers can be reproduced. They
are not product code, are not tested, and must not be imported by `src/`.
They need scipy (not a project dependency) and contain the absolute paths
of the machine they ran on.

| Script | Question |
|---|---|
| `oracle.py` | Does a near-perfect expectation fix `src/online.py`? |
| `mech.py` | What happens to its evidence weight during a fault? |
| `sep.py` | Is the fault visible in plain residuals? |
| `nov.py` | Where do regimes and faults fall on novelty x inconsistency? |
| `ville.py` | Does the production e-process keep its promise, and how slow is it? |
| `anchor.py`, `gate.py` | First magnitude-aware candidate; shared runner |
| `mde.py` | Can minimum detectable change rank models without labels? |
| `v2.py` | Combined prototype with model selection (failed) |
| `v3.py` | Which repair works: scale per window, agreement, clean selection |
| `v3j.py` | Frozen agreement candidate against `paired`, seeds 9000/9100 |
| `pd.py` | Diagnosis of its pump false alarms |
| `v4.py` | Recurrence rule, seeds 10000/10100 |
| `skab.py` | Real rig data (needs a clone of waico/SKAB) |

`results.txt` holds the tallies of the two large runs.
