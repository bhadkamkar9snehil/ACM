"""Compare scorers with the same reference and unchanged production banks (#91)."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import polars as pl

from episodes import EpisodicMonitor
from evidence.external import _frame, _score, metro_frames
from memory.ledger import EpisodeLedger
from monitor import AssetMonitor
from scoring.context import ContextScorer
from scoring.surprise import ConditionalSurpriseScorer


def auc(score, label):
    neg = np.sort(score[~label])
    pos = score[label]
    if not len(neg) or not len(pos) or not np.isfinite(score).all():
        raise ValueError("AUC requires finite scores and both classes")
    return float((np.searchsorted(neg, pos, "left") +
                  np.searchsorted(neg, pos, "right")).mean() / (2 * len(neg)))


def replay(cls, ref, test, truth):
    mon = AssetMonitor("replay", scorer_cls=cls)
    if not mon.calibrate(ref):
        return dict(refusal=mon.insufficient_reason)
    em = EpisodicMonitor(mon, EpisodeLedger())
    states, starts, records = Counter(), [], []
    active = False
    for i in range(0, len(test), 60):
        batch = test.slice(i, 60)
        v = em.process(batch)
        states[v.state] += len(batch)
        alarm = v.state in ("alarm", "escalating")
        if alarm and not active:
            starts.append(i + len(batch) - 1)
        active = alarm
        records.extend(i + r["row"] for r in v.evidence_trail.get("dwell_records", []))
    result = dict(states=states, alarms=_score(starts, truth),
                  dwell=_score(sorted(set(records)), truth), channel_records=len(records))
    for key in ("alarms", "dwell"):
        del result[key]["starts"]
    return result


def compare(root, metro):
    data = root / "data"
    normal = pl.read_csv(data / "anomaly-free/anomaly-free.csv", separator=";")
    cols = normal.columns[1:]
    ref = _frame(normal, "datetime", cols)
    tests = [pl.read_csv(p, separator=";") for p in sorted(data.glob("*/*.csv"))
             if p.parent.name != "anomaly-free"]
    _, train, test, truth, *_ = metro_frames(metro)
    for cls in (ConditionalSurpriseScorer, ContextScorer):
        model = cls().fit(ref)
        scores = [auc(model.score(_frame(f, "datetime", cols)), f["anomaly"].to_numpy() == 1)
                  for f in tests]
        half = len(ref) // 2
        clean = cls().fit(ref.head(half)).score(ref.slice(half))
        check = AssetMonitor("skab", scorer_cls=cls)
        check.calibrate(ref)
        print(json.dumps(dict(model=cls.__name__, skab_auc=scores,
                              mean=float(np.mean(scores)), lag1=float(np.corrcoef(
                                  clean[:-1], clean[1:])[0, 1]),
                              refusal=check.insufficient_reason,
                              metro=replay(cls, train, test, truth))), flush=True)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(sys.argv[2]))
