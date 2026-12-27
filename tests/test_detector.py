"""The two-witness detector: the law it must keep, and what it may claim."""

from __future__ import annotations

import numpy as np
import pytest

from bench.cases import DEV_SEEDS, HOUR, make_case, suite
from bench.methods import TwoWitness
from bench.score import replay, summarize
from detector import CHANGED, FAULT, OPERATION, Detector, Hours, Levels, Relations, t_quantile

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
    ref = Relations(Hours.of_rows(plant(48), ROWS), ROWS)
    x = plant(4, seed=9)
    y = x.copy()
    y[:, 3] += 100.0
    for w in ref.witnesses:
        delta = w.residual(Hours.of_rows(y, ROWS)) - w.residual(Hours.of_rows(x, ROWS))
        np.testing.assert_allclose(delta[:, 3], 100.0 / w.sd[3])


def test_a_channel_cannot_make_its_own_fault_unfamiliar():
    ref = Relations(Hours.of_rows(plant(96), ROWS), ROWS)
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
    assert {f.kind for f in run(x)} == {CHANGED, OPERATION}


def duty(hours: int, *spells: tuple[int, int]) -> np.ndarray:
    """A compressor's day: channels follow the load, and in a spell the load
    stays high. The relations hold throughout, as with a leak downstream."""
    rng = np.random.default_rng(5)
    load = np.repeat(0.1 + 0.02 * rng.standard_normal(hours), ROWS)
    for a, b in spells:
        load[a * ROWS:b * ROWS] = 1.0
    x = load[:, None] * np.array([1.0, 5.0, -8.0])
    return x + 0.01 * rng.standard_normal(x.shape)


def test_a_leak_that_looks_like_demand_is_reported_as_operation():
    found = run(duty(200, (150, 170)))
    assert not [f for f in found if f.kind == FAULT]
    assert [150 <= f.hour < 156 for f in found if f.kind == OPERATION] == [True]


def test_an_unexplained_spell_is_not_learned():
    """MetroPT-3, 2026-12-27: one 12-hour spell learned as normal hid every
    later leak. The second spell must be reported as promptly as the first,
    although references were renewed in between."""
    found = [f.hour for f in run(duty(500, (150, 170), (400, 420))) if f.kind == OPERATION]
    assert len(found) == 2 and 400 <= found[1] < 406


def test_a_lasting_new_level_becomes_normal():
    """Nobody confirms anything, so ACM must adapt by itself: reported once,
    then learned, after which a change beyond it is reported again."""
    x = duty(1000, (150, 1000))
    x[900 * ROWS:] *= 3
    hours = [f.hour for f in run(x) if f.kind == OPERATION]
    assert len(hours) == 2 and hours[0] < 156 and 900 <= hours[1] < 950


def test_clock_hours_skip_gaps_and_thin_hours():
    t = np.arange(0, 6 * 3600, 60.0)
    keep = (t < 3600) | (t >= 2 * 3600)  # hour 1 absent
    keep &= ~((t >= 3 * 3600) & (t < 3 * 3600 + 2400))  # hour 3 a third full
    x = np.column_stack([t, np.ones(len(t))])
    x[4 * 60, 1] = np.nan  # one bad row leaves hour 4 usable
    h, rows = Hours.of_times(t[keep], x[keep])
    assert rows == 60 and h.index.tolist() == [0, 2, 4, 5]
    assert h.mean[1, 0] == t[(t >= 7200) & (t < 10800)].mean()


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
    limit = [Relations(Hours.of_rows(x[:n * ROWS], ROWS), ROWS).smallest_visible()[2]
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


def test_findings_do_not_depend_on_units_offset_or_column_order():
    """How a site records its data must not change what ACM says. Until
    2026-12-27 a flat channel was recognised by an absolute size, and
    MetroPT-3 gave 26 or 20 notices depending on the units."""
    x = shifted(400, 300, 2, 4.0)
    flat = np.full(len(x), 0.1)  # its mean is not exact in binary
    late = np.full(len(x), 0.3)
    late[200 * ROWS:] += 0.05 * np.random.default_rng(3).standard_normal(len(x) - 200 * ROWS)
    x = np.column_stack([x, x[:, 0], flat, late])
    d = x.shape[1]
    want = {(f.kind, f.hour, f.channel) for f in run(x)}
    assert any(hour >= 300 for _, hour, _ in want)
    for seed in range(3):
        rng = np.random.default_rng(seed)
        order = rng.permutation(d)
        y = x[:, order] * 10 ** rng.uniform(-4, 4, d)
        y = y + y.std(axis=0) * rng.uniform(-50, 50, d)
        assert {(f.kind, f.hour, int(order[f.channel])) for f in run(y)} == want


def test_limits_stay_finite_with_a_long_life():
    """A year of hours once underflowed to not-a-number, which no comparison
    exceeds: ACM would have gone blind without a sign."""
    t = t_quantile(1e-7, np.array([500.0, 5000.0, 1e6]))
    assert np.isfinite(t).all() and np.all(np.diff(t) <= 0) and abs(t[-1] / 5.2 - 1) < 0.02


def test_memory_follows_the_rhythm_of_the_asset():
    """Four times slower is worth about four times the life, and changing the
    units is worth nothing."""
    rng = np.random.default_rng(0)
    fast = rng.standard_normal((3000, 3))
    for k in range(1, len(fast)):
        fast[k] += 0.6 * fast[k - 1]
    hours = lambda m: Hours(np.arange(len(m)), m, np.zeros((len(m), 3, 3)))
    quick = Levels(hours(fast), ROWS).memory
    slow = Levels(hours(np.repeat(fast, 4, axis=0)), ROWS).memory
    assert 2.5 < slow / quick < 6
    assert Levels(hours(1e4 * fast + 7), ROWS).memory == quick
    life = Detector(ROWS)
    life.step(hours(fast))
    assert len(life.watches[1].life) <= 2 * quick


def test_persistent_fault_repair_and_recurrence():
    x = shifted(1200, 150, 2, 10, 600)
    x[1000 * ROWS:, 2] += 10
    h = Hours.of_rows(x, ROWS)
    d = Detector(ROWS)
    first = d.step(h[:600])
    assert [f for f in first if f.kind == FAULT] == list(d.persistent_faults)
    assert d.persistent_faults[0].channel == 2
    assert d.watches[0].life.index.max() < 150
    assert len(d.watches[0].live) < len(d.watches[0].life)
    repair = d.step(h[600:1000])
    assert not d.persistent_faults
    assert not [f for f in repair if f.kind == FAULT]
    again = d.step(h[1000:])
    assert [(f.channel, f.sign) for f in again if f.kind == FAULT] == [(2, 1)]
    assert first + repair + again == run(x) == run(x, 37)


def test_unfamiliar_hours_cannot_clear_a_persistent_fault():
    x = shifted(900, 150, 2, 10, 450)
    x[450 * ROWS:] += np.array([200, 300, 480, -100, 720.0])
    d = Detector(ROWS)
    d.step(Hours.of_rows(x, ROWS))
    assert d.persistent_faults[0].channel == 2
    assert d.watches[0].life.index.max() < 150


def test_gradual_degradation_does_not_train_the_reference():
    x = plant(1200)
    x[150 * ROWS:, 2] += np.linspace(0, 20, 1050 * ROWS)
    h = Hours.of_rows(x, ROWS)
    d = Detector(ROWS)
    findings = d.step(h)
    assert any(f.channel == 2 for f in d.persistent_faults)
    assert d.watches[0].life.index.max() < 150
    assert len(d.watches[0].live) < len(d.watches[0].life)
    assert findings == run(x, 43)


def test_new_operating_regime_still_learns():
    x = plant(1200)
    x[150 * ROWS:] += np.array([200, 300, 480, -100, 720.0])
    d = Detector(ROWS)
    assert {f.kind for f in d.step(Hours.of_rows(x, ROWS))} == {CHANGED, OPERATION}
    assert not d.persistent_faults
    assert all(w.life.index.max() > 150 for w in d.watches)
