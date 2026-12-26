"""Compare episode verdicts with the same detector and signals (#146).

Run python -m evidence.course_replay. The control uses the same episode
logic without the course decision. Neither arm performs re-anchoring.
"""

from copy import deepcopy
from datetime import datetime, timezone
import json

import numpy as np
import polars as pl

import verdict as V
from episodes import EpisodicMonitor
from memory.ledger import EpisodeLedger
from monitor import AssetMonitor


class Control:
    def assess(self, monitor, frame, scores, verdict):
        return self, verdict


def replay(monitor, test, control):
    em = EpisodicMonitor(deepcopy(monitor), EpisodeLedger())
    if control:
        em.course = Control()
    alarms = []
    watch = []
    for start in range(0, len(test), 60):
        verdict = em.process(test.slice(start, 60))
        alarms.append(verdict.state in (V.STATE_ALARM, V.STATE_ESCALATING))
        watch.append(verdict.state == V.STATE_WATCH)
    return dict(alarm_hours=sum(alarms), watch_hours=sum(watch),
                starts=[i for i, active in enumerate(alarms)
                        if active and (i == 0 or not alarms[i-1])],
                active=alarms)


def cases(seed):
    # Four sensors, with the second coupled to the first. Use the same
    # innovations in every arm and change only the second sensor.
    x = np.random.default_rng(seed).normal(size=(7200, 4))
    x[:, 1] = .8 * x[:, 0] + .3 * x[:, 1]
    ts = pl.datetime_range(datetime(2026, 1, 1, tzinfo=timezone.utc),
                           datetime(2026, 1, 6, tzinfo=timezone.utc),
                           interval="1m", closed="left", eager=True)

    def frame(values):
        return pl.DataFrame(values, orient="row").with_columns(ts.alias("timestamp"))

    monitor = AssetMonitor("course")
    if not monitor.calibrate(frame(x).head(6000)):
        yield dict(seed=seed, refusal=monitor.insufficient_reason)
        return
    for case in ("clean", "pulse", "sustained", "ramp", "relapse"):
        y = x.copy()
        if case in ("pulse", "relapse"):
            y[6000:6120, 1] += 4
        if case == "relapse":
            y[6600:, 1] += 4
        if case == "sustained":
            y[6000:, 1] += 4
        if case == "ramp":
            y[6000:, 1] += np.linspace(0, 4, 1200)
        test = frame(y).slice(6000)
        yield dict(seed=seed, case=case, control=replay(monitor, test, True),
                   candidate=replay(monitor, test, False))


if __name__ == "__main__":
    for seed in range(10):
        for record in cases(seed):
            print(json.dumps(record), flush=True)
