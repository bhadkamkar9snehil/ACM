"""Operating context during cold start (#143, #146)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import polars as pl

from runtime import Runtime
from scoring.modes import ModeMap
from scoring.surprise import ConditionalSurpriseScorer
from store.raw import RawStore
from verdict import STATE_INSUFFICIENT


def samples(x, start=0):
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return pl.DataFrame(dict(timestamp=[origin + timedelta(minutes=start+i)
                                        for i in range(len(x))], x=x))


def test_cold_boundary_is_visible_without_arming_or_learning_the_jump(tmp_path, monkeypatch):
    raw = RawStore(tmp_path / "raw")
    rt = Runtime(raw, tmp_path, scorer_cls_override=ConditionalSurpriseScorer)
    monkeypatch.setattr(rt, "_stagger", lambda *args, **kw: 0)
    raw.append("fresh", samples([0., 1.] * 10))
    assert not rt.onboard("fresh")
    assert rt.tick("fresh").state == STATE_INSUFFICIENT
    raw.append("fresh", samples([10.], 20))
    v = rt.tick("fresh")
    assert v.state == STATE_INSUFFICIENT and v.evidence == 0
    preview = v.evidence_trail["provisional"]
    assert preview["reference_rows"] == 20
    assert preview["first_larger_step"] == dict(channel="x", ratio=9, row=0)
    assert rt.tick("fresh") is None
    rt.state.close()


def test_no_jump_over_gap_or_missing():
    m = ModeMap(samples([0., 1.] * 10))
    assert "first_larger_step" not in m.describe(samples([12.], 100), samples([0.]))
    assert "first_larger_step" not in m.describe(samples([1., None, 12.]))


def test_recurrence_required_and_new_combination_visible():
    f = samples([0., 1.] * 10).with_columns(pl.col("x").alias("y"))
    m = ModeMap(f)
    assert m.describe(f)["seen"]
    assert not m.describe(f.with_columns((1-pl.col("x")).alias("y")))["seen"]
    assert not ModeMap(samples([0., 0., 1., 1.])).levels


def test_continuous_noise_and_separated_levels():
    rng = np.random.default_rng(27)
    x = rng.normal(size=600)
    f = samples(x).with_columns(pl.Series("load", x+np.repeat([0., 30.]*3, 100)))
    m = ModeMap(f)
    assert list(m.levels) == ["load"]
    assert len(m.known) == 2
