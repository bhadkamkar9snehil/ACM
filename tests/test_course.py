"""Current evidence must be separate from the lifetime latch (#146)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import polars as pl

import verdict as V
from decision.course import Course


def assess(course, start, scores, *, other=False, known=True, missing=False):
    def bank(on):
        return SimpleNamespace(state=lambda: SimpleNamespace(alarmed=on),
                               block_sizes=(1, 2), calibration_scores=np.arange(1., 7.))
    mon = SimpleNamespace(bank=bank(True), aux=bank(other), _WEALTH_BANKS=("bank", "aux"),
                          modes=SimpleNamespace(gap=6000000), scorer=SimpleNamespace(channels=["x"]))
    ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
    frame = pl.DataFrame({"timestamp": [ts+timedelta(seconds=start+i) for i in range(len(scores))],
                          "x": [np.nan if missing else 1.] * len(scores)})
    v = V.Verdict("asset", str(ts), V.STATE_ALARM, 1., 2.,
                  {"operating_context": {"seen": known}})
    return course.assess(mon, frame, np.asarray(scores), v)


def test_recovery_and_relapse_keep_latch():
    c, v = assess(Course(), 0, [12]*4)
    assert v.state == V.STATE_ALARM
    c, v = assess(c, 4, [1, 1])
    assert v.state == V.STATE_ALARM
    c, v = assess(c, 6, [1, 1])
    assert v.state == V.STATE_ALARM and c.confirming
    assert assess(c, 8, [12, 12])[1].state == V.STATE_ALARM
    c, v = assess(c, 8, [1]*4)
    assert v.state == V.STATE_WATCH and v.evidence == 2
    from narrative import build_narrative_sections
    assert any("Repair is unconfirmed" in part["text"] for part in build_narrative_sections(v))
    c, v = assess(c, 12, [5]*4)
    assert v.state == V.STATE_WATCH
    c, v = assess(c, 16, [12, 12])
    assert v.state == V.STATE_ALARM
    c, v = assess(c, 18, [12, 12])
    assert v.evidence_trail["course"]["status"] == "persistent-deviation"


def test_incomplete_unknown_or_corroborated_cannot_clear():
    c, _ = assess(Course(), 0, [10]*4)
    for start, kw in [(40, {}), (4, {"missing": True}), (4, {"known": False}),
                      (4, {"other": True})]:
        after, v = assess(c, start, [1]*4, **kw)
        assert v.state == V.STATE_ALARM and not after.recent
    assert assess(c, 4, [5]*4)[1].state == V.STATE_ALARM
    assert assess(Course(), 0, [1]*4)[1].state == V.STATE_ALARM
