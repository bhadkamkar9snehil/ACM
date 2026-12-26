"""Regression coverage for #146 and #91."""

import json
from datetime import datetime, timedelta, timezone

import numpy as np
import polars as pl

from evidence.regimes import auc
from monitor import AssetMonitor
from scoring.context import ContextScorer
from scoring.dwell import Dwell


def frame(x, start=0):
    origin = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return pl.DataFrame({"timestamp": [origin + timedelta(seconds=start+i)
                                        for i in range(len(x))], "switch": x})


def test_dwell_is_chunk_invariant_and_ignores_censored_training_runs():
    train = frame([1]*20 + [0, 1, 0, 1, 0] + [1]*20)
    d = Dwell(train)
    assert d.reference["switch"][1] == (2, 1000000)
    test = frame([1]*5 + [0, 1, 1, 1, 1], 100)
    records = d.update(test)
    assert [e["row"] for e in records] == [2]
    before = Dwell(train)
    assert not before.update(test.head(2))
    after = Dwell(train)
    after.restore(json.loads(json.dumps(before.snapshot())))
    assert after.update(test.slice(2)) == [dict(records[0], row=0)]
    assert after.current == d.current


def test_gap_missing_and_unknown_break_duration():
    d = Dwell(frame([0, 1]*10))
    assert not d.update(frame([1, 1], 40))
    assert not d.update(frame([1, 1, None, 1, 1, 3, 1, 1], 100))
    assert not d.update(frame([1], 108).drop("switch"))
    assert not d.update(frame([1, 1], 109))


def test_context_keeps_target_out_and_preserves_missing_handling():
    rng = np.random.default_rng(19)
    load = rng.normal(size=4000)
    f = pl.DataFrame({"load": load, "response": load + load**2, "noise": rng.normal(size=len(load))})
    m = ContextScorer().fit(f)
    j = m.channels.index("response")
    assert j in m.profiles
    a = f.head(100)
    b = a.with_columns(pl.col("response") + 5)
    delta = m._residual_z(b)[:, j] - m._residual_z(a)[:, j]
    assert (delta > 0).all()
    np.testing.assert_allclose(delta, m._residual_z(b.with_columns(pl.col("response") + 5))[:, j]
                               - m._residual_z(b)[:, j])
    assert np.isfinite(m.pit(a.drop("load"))).all()
    assert auc(np.array([0, 1, 1]), np.array([False, False, True])) == 0.75


def test_runtime_record_survives_restart_without_changing_alarm():
    rng = np.random.default_rng(7)
    train = frame([0, 1]*3000).with_columns(
        *[pl.Series(k, rng.normal(size=6000)) for k in "abcd"])
    a, b = AssetMonitor("test"), AssetMonitor("test")
    assert a.calibrate(train) and b.calibrate(train)
    live = frame([1]*6, 7000).with_columns(*[pl.Series(k, rng.normal(size=6)) for k in "abcd"])
    a.process(live.head(2))
    assert "bank" in b.load_runtime_state(json.loads(json.dumps(a.runtime_state())))
    left = b.process(live.slice(2))
    a.dwell = None
    right = a.process(live.slice(2))
    assert left.evidence_trail["dwell_records"][0]["row"] == 0
    assert (left.state, left.evidence) == (right.state, right.evidence)
