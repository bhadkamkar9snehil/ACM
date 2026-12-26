import numpy as np
import polars as pl
from evidence.external import _frame, _score
from monitor import _split_calibration


def test_external_score_counts_only_new_onsets():
    truth = np.array([1, 0, 0, 1, 1, 0, 1], dtype=bool)
    report = _score([0, 2, 3, 4], truth)
    assert report["hits"] == 2 and report["outside"] == 1
    assert report["first_in_window"] == [0, 3, None]


def test_external_time_and_separate_holdout():
    raw = pl.DataFrame({
        "datetime": [f"2020-02-01 10:00:{i:02}" for i in range(10)],
        "signal": list(range(10)), "anomaly": [1] * 10,
    })
    f = _frame(raw, "datetime", ["signal"])
    assert f.columns == ["timestamp", "signal"]
    fit, held = _split_calibration(f, ["2020-02-01T10:00:05+00:00"])
    assert fit["signal"].to_list() == [0, 1, 2, 5, 6, 7]
    assert held["signal"].to_list() == [3, 4, 8, 9]


def test_reanchor_refusal_does_not_close_or_reset(monkeypatch):
    from episodes import EpisodicMonitor
    from memory.ledger import EpisodeLedger
    from monitor import AssetMonitor
    from types import SimpleNamespace

    mon = AssetMonitor("pump")
    em = EpisodicMonitor(mon, EpisodeLedger())
    em.open_episode_start = "2020-02-01T00:00:00+00:00"
    em._episode_scores = [np.ones(100)]
    def refuse(candidate, store, ledger, **kwargs):
        assert candidate is not mon and len(ledger.episodes) == 1
        candidate.insufficient_reason = "refused"
        return False
    monkeypatch.setattr(AssetMonitor, "calibrate_from_lifetime", refuse)
    v = SimpleNamespace(state="change-not-fault", attribution=[], evidence=1)
    assert not em.reanchor(None, v)
    assert em.monitor is mon and em.open_episode_start and em._episode_scores
    assert em.reanchor_reason == "refused" and not em.ledger.episodes
