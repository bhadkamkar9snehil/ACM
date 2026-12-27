"""The two-witness detector: the law it must keep, and what it may claim."""

from __future__ import annotations

import numpy as np
import pytest

from bench.cases import DEV_SEEDS, HOUR, make_case, suite
from bench.methods import TwoWitness
from bench.score import replay, summarize
from detector import CHANGED, FAULT, Detector, Hours, Reference, t_quantile

ROWS = 20


def plant(hours: int, seed: int = 0) -> np.ndarray:
    """Two drivers seen by five channels, every operating point revisited."""
    rng = np.random.default_rng(seed)
    n = hours * ROWS
    a = np.sin(np.arange(n) / ROWS * 2 * np.pi / 7)
    b = np.sin(np.arange(n) / ROWS * 2 * np.pi / 11)
    clean = np.column_stack([a, b, a + b, a - b, 2 * a + b])
    return 50 + 10 * clean + rng.normal(0, 0.3, (n, 5))


def run(x: np.ndarray, hours_per_step: int = 10**6) -> list:
    h, d, out = Hours.of_rows(x, ROWS), Detector(ROWS), []
    for i in range(0, len(h), hours_per_step):
        out += d.step(h[i:i + hours_per_step])
    return out


def shifted(hours: int, at: int, channel: int, size: float, until: int | None = None):
    x = plant(hours)
    x[at * ROWS:(until or hours) * ROWS, channel] += size
    return x


def test_t_quantile_matches_reference_values():
    # Student t tables, and scipy.special.stdtrit for the deep tail.
    got = t_quantile([0.025, 0.025, 0.005, 1e-7, 1e-7], [1, 10, 30, 5, 100])
    np.testing.assert_allclose(got, [12.7062, 2.22814, 2.75, 39.3418, 5.5869], rtol=1e-3)
    assert np.isinf(t_quantile(1e-6, 0.5))


def test_findings_never_depend_on_the_future():
    x = shifted(150, 100, 2, 4.0)
    full = run(x)
    assert full
    h = full[0].hour
    changed = x.copy()
    changed[(h + 1) * ROWS:] = np.random.default_rng(1).normal(0, 1e3, (len(x) - (h + 1) * ROWS, 5))
    assert run(changed)[0] == full[0]
    assert run(x[:h * ROWS]) == []


def test_grouping_of_hours_does_not_matter():
    """Restart or batch size cannot change a verdict."""
    x = shifted(150, 100, 2, 4.0)
    assert run(x, 1) == run(x, 17) == run(x)


def test_units_and_column_order_do_not_matter():
    x = shifted(150, 100, 2, 4.0)
    order = np.array([3, 2, 4, 0, 1])
    scale, offset = np.array([1e-3, 1, 1e4, 7, 0.2]), np.array([5, 0, -1e3, 2, 0])
    base, moved = run(x)[0], run((x * scale + offset)[:, order])[0]
    assert (moved.hour, moved.sign, order[moved.channel]) == (base.hour, base.sign, base.channel)


def test_a_channel_never_predicts_itself():
    ref = Reference(Hours.of_rows(plant(48), ROWS), ROWS)
    x = plant(4, seed=9)
    y = x.copy()
    y[:, 3] += 100.0
    for w in ref.witnesses:
        delta = w.residual(Hours.of_rows(y, ROWS)) - w.residual(Hours.of_rows(x, ROWS))
        np.testing.assert_allclose(delta[:, 3], 100.0 / w.sd[3])


def test_a_channel_cannot_make_its_own_fault_unfamiliar():
    ref = Reference(Hours.of_rows(plant(96), ROWS), ROWS)
    x = plant(200)[96 * ROWS:]
    y = x.copy()
    y[:, 1] += 40.0
    known = ref.places.familiar(Hours.of_rows(x, ROWS))
    after = ref.places.familiar(Hours.of_rows(y, ROWS))
    np.testing.assert_array_equal(known[:, 1], after[:, 1])
    assert not after[:, 0].any()


def test_lasting_change_is_a_fault_on_the_right_channel():
    faults = [f for f in run(shifted(150, 100, 2, 4.0)) if f.kind == FAULT]
    assert [(f.channel, f.sign) for f in faults] == [(2, 1)]
    assert 100 <= faults[0].hour < 110


def test_passing_disturbances_are_not_a_fault():
    """Two spikes with normal life between them. This is what raised the pump
    false advisories of 2026-12-26: a fault persists."""
    x = plant(190)
    for at in (110, 160):
        x[at * ROWS:(at + 1) * ROWS, 2] += 4.0
    assert run(x) == []


def test_change_in_an_unknown_place_is_not_called_a_fault():
    """All channels move together, far from anywhere the asset has been, and
    not in proportion, so the relations look broken as well."""
    x = plant(150)
    x[100 * ROWS:] += np.array([200, 300, 480, -100, 720.0])
    assert {f.kind for f in run(x)} == {CHANGED}


def test_missing_hours_dead_and_duplicate_channels():
    x = shifted(150, 100, 2, 4.0)
    x = np.column_stack([x, x[:, 0], np.full(len(x), 3.0)])
    x[70 * ROWS + 3, 4] = np.nan
    h = Hours.of_rows(x, ROWS)
    assert 70 not in h.index and len(h) == 149
    faults = [f for f in Detector(ROWS).step(h) if f.kind == FAULT]
    assert [f.channel for f in faults] == [2] and faults[0].hour >= 100


def test_smallest_visible_change_shrinks_with_life_and_is_honest():
    x = plant(400)
    limit = [Reference(Hours.of_rows(x[:n * ROWS], ROWS), ROWS).smallest_visible()[2]
             for n in (24, 96, 384)]
    assert max(limit[:2]) > limit[2]
    at = 100
    assert any(f.kind == FAULT for f in run(shifted(190, at, 2, 1.5 * limit[1])))


@pytest.mark.statistical
def test_budget_and_power_on_every_asset_type(tmp_path):
    """A small fixed slice of the bench. The gate itself is run with
    bench.run on unseen seeds (docs/testing-and-datasets.md)."""
    types = ("pump", "motor", "batch", "compressor", "exchanger")
    specs = suite("all", types=types, stages=("weeks", "months"), seeds=DEV_SEEDS[:1],
                  scenarios=(("machine", "step"),), control_seeds=range(4))
    s = summarize([replay(TwoWitness(), make_case(**k), tmp_path) for k in specs])
    assert s["healthy_asset_years"] > 3
    assert s["false_per_asset_year"] <= 1
    assert sum(d["detected"] for d in s["detection"]) >= len(types)
    assert TwoWitness.rows_per_hour == HOUR
