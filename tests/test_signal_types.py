"""Regression tests for switch holds (#146) and change absorption (#144)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import polars as pl

import verdict as V
from episodes import EpisodicMonitor
from memory.ledger import EpisodeLedger
from monitor import AssetMonitor
from online import OnlineMonitor
from runtime import Runtime
from scoring.availability import AvailabilityScorer


def test_hold_freeze_and_missing_across_batches():
    m = OnlineMonitor(("switch", "pressure"), 60.0)
    history = np.arange(500, dtype=float)
    x = np.column_stack((5 + 2 * (history % 2), history))
    m._intake(x)
    valid, flags = m._intake(np.repeat(x[-1:], 100, axis=0))
    assert flags[0].tolist() == [False, True]
    assert valid[:, 0].all()
    assert not valid[-1, 1]
    _, flags = m._intake(np.column_stack((np.full(100, np.nan), history[:100])))
    assert flags[1].tolist() == [True, False]
    assert m.multilevel.tolist() == [False, True]
    _, flags = m._intake(np.column_stack((np.full(100, 9.0), history[:100])))
    assert not flags.any()  # matches the earlier switch hold
    _, flags = m._intake(np.column_stack((np.full(100, 9.0), history[100:200])))
    assert flags[0].tolist() == [True, False]


def test_balanced_switch_does_not_count_as_parked():
    x = np.arange(100)
    frame = pl.DataFrame({"timestamp": x, "switch": x % 2, "pressure": x})
    scorer = AvailabilityScorer().fit(frame.with_columns(pl.col("pressure").alias("switch")))
    scorer.fit(frame)
    assert set(scorer.scales) == {"pressure"}
    assert scorer.score(frame.with_columns(pl.lit(1).alias("switch")))[-1] == 0


def test_fault_time_cannot_qualify_a_change_for_absorption(monkeypatch):
    mon = AssetMonitor("asset")
    em = EpisodicMonitor(mon, EpisodeLedger())
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    em.open_episode_start = start.isoformat()
    em._episode_scores.append(np.array([]))
    states = iter([V.STATE_CHANGE, V.STATE_ALARM, V.STATE_CHANGE, V.STATE_CHANGE])
    monkeypatch.setattr(mon, "process", lambda frame: SimpleNamespace(state=V.STATE_ALARM))
    monkeypatch.setattr(em, "_enrich_alarm", lambda v, frame: SimpleNamespace(
        state=next(states), at=str(frame["timestamp"][-1])))
    for day, expected in [(1, False), (40, False), (41, False), (101, True)]:
        verdict = em.process(pl.DataFrame({"timestamp": [start + timedelta(days=day)]}))
        assert Runtime._change_ripe_for_absorption(em, verdict) == expected


def test_mixed_episode_masks_only_fault_and_commits_atomically(tmp_path, monkeypatch):
    import pytest
    from memory.ledger import FAULT_STATES
    from store.state import SqliteStateStore

    store = SqliteStateStore(tmp_path / "test.db")
    ledger = EpisodeLedger(store=store)
    em = EpisodicMonitor(AssetMonitor("asset"), ledger)
    times = [datetime(2025, 1, i, tzinfo=timezone.utc) for i in range(1, 5)]
    frame = pl.DataFrame({"timestamp": times})
    em.open_episode_start, em.fault_end, em.change_since, em.monitor.last_ts = map(str, times)
    v = SimpleNamespace(state=V.STATE_CHANGE, attribution={}, evidence=1.0)

    def calibrate(self, raw, ledger, **kwargs):
        assert ledger.mask("asset", frame, FAULT_STATES)["timestamp"].to_list() == times[2:]
        return True

    monkeypatch.setattr(AssetMonitor, "calibrate_from_lifetime", calibrate)
    save = store.add_episode

    def fail_second(ep):
        if ep["state"] == "change-not-fault":
            raise RuntimeError("storage failure")
        save(ep)

    with monkeypatch.context() as patch:
        patch.setattr(store, "add_episode", fail_second)
        with pytest.raises(RuntimeError, match="storage failure"):
            em.reanchor(None, v)
    assert not ledger.episodes and not store.list_episodes()
    assert em.change_since and em.fault_end
    assert em.reanchor(None, v)
    assert not em.change_since and not em.fault_end
    assert [e.state for e in EpisodeLedger(store=store).episodes] == ["alarm", "change-not-fault"]
    store.close()


def test_third_level_preserves_familiar_hold_lengths():
    m = OnlineMonitor(("switch", "pressure"), 60.0)
    x = np.repeat(np.arange(10) % 2, 50)
    m._intake(np.column_stack((x, np.arange(len(x)))))
    _, flags = m._intake(np.column_stack((np.full(50, 0.5), np.arange(50))))
    assert m.multilevel.all()
    assert not flags.any()
