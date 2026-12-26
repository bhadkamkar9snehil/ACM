"""Cross-fitted change detector, offline only."""
import numpy as np

from bench.methods import Paired
from bench.paired import PairedReference, _span


def test_both_fits_exclude_target_and_its_square():
    rng = np.random.default_rng(3)
    model = PairedReference(rng.normal(size=(32, 60, 4)))
    x = rng.normal(size=(60, 4))
    y = x.copy()
    y[:, 2] += 8
    for m in (model.first, model.second):
        delta = m.residual(y) - m.residual(x)
        np.testing.assert_allclose(delta[:, 2], 8 / m.sd[2])


def test_correlated_hours_carry_less_evidence():
    blocks = np.column_stack([np.arange(64), np.tile([0, 1], 32)])
    span = _span(blocks)
    assert span[0] > span[1] == 1


def test_corroboration_and_latch():
    rng = np.random.default_rng(97)
    ref = PairedReference(rng.normal(size=(128, 60, 3)))
    # Isolate direction agreement from the operating support calculation.
    ref.projection[:] = 0
    ref.seen[:] = 0
    block = np.zeros((60, 3))
    block[:, 1] = 30
    hi = ref.second.high.copy()
    ref.second.high[:] = np.inf
    assert all(ref.update(block) is None for _ in range(128))
    assert not ref.run.any()
    ref.second.high = hi
    hits = [ref.update(block) for _ in range(128)]
    assert [j for j in hits if j is not None] == [1]


def test_gap_restarts_complete_hour_history():
    m = Paired()
    m.start(("a", "b"), None)
    rng = np.random.default_rng(31)
    for i in range(5):
        m.step(i * 60, None, rng.normal(size=(60, 2)))
    assert m.model is not None
    assert m.step(300, None, np.full((60, 2), np.nan)) == []
    assert m.model is None and not m.history
