"""The real-data replay: scoring must not flatter, labels must not leak."""

import numpy as np

from evidence.real import SOURCES, against_chance, alarm_events, plain_alarm, run


def test_a_method_that_always_alarms_gets_no_credit():
    events = np.zeros((2, 500), dtype=bool)
    events[0, 100:110] = events[1, 300:310] = True
    noisy = against_chance(np.arange(500), events)
    assert noisy["events_found"] == 2 and noisy["events_found_p"] == 1.0
    exact = against_chance(np.array([102, 303]), events, grace=0)
    assert exact["events_found"] == 2 and exact["events_found_p"] < 0.05
    assert against_chance(np.array([], dtype=int), events)["events_found"] == 0


def test_alarm_runs_are_events():
    seconds = np.arange(0, 6 * 3600, 60)
    alarm = (seconds >= 2 * 3600) & (seconds < 4 * 3600)
    assert alarm_events(seconds, alarm, np.arange(6)).tolist() == [[False, False, True, True, False, False]]


def test_the_alarm_state_never_reaches_the_detector(tmp_path):
    rng = np.random.default_rng(0)
    n = 60 * 60
    rows = ["Datetime,A,B,StatusAnlage,MaxWindHeute"]
    for k in range(n):
        v = rng.standard_normal()
        stamp = np.datetime64("2022-01-01T00:00") + np.timedelta64(k, "m")
        rows.append(f"{str(stamp).replace('T', ' ')}:00.0,{v:.3f},{2 * v:.3f},"
                    f"{13 if k > n // 2 else 9},{k}")
    path = tmp_path / "a.csv"
    path.write_text("\n".join(rows), encoding="utf-8")
    out = run("aventa", path)
    assert out["channels"] == 2 and out["any"]["events"] == 1 and out["findings"] == []
    assert set(SOURCES["aventa"].leave_out) == {"StatusAnlage", "MaxWindHeute"}


def test_plain_alarm_fires_on_a_step_and_not_before():
    x = np.random.default_rng(1).uniform(-1, 1, (600, 2))
    hour = np.arange(600)
    assert plain_alarm(hour, x, 1)[0].size == 0
    x[400:, 1] += 20
    assert plain_alarm(hour, x, 1)[0].tolist() == [400]
