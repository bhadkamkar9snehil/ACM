"""Offline replay on SKAB and MetroPT-3. See docs/testing-and-datasets.md."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import polars as pl

from bench.methods import Paired
from episodes import EpisodicMonitor
from memory.ledger import EpisodeLedger
from monitor import AssetMonitor
from online import OnlineMonitor

# UCI 791 operator report times. Preserve source clock for evaluation only.
LEAKS = [
    ("04-18 00:00", "04-18 23:59"), ("05-29 23:30", "05-30 06:00"),
    ("06-05 10:00", "06-07 14:30"), ("07-15 14:30", "07-15 19:00"),
]


def _frame(raw, clock, sensors):
    # Attach a common UTC axis without shifting the source wall clock.
    return raw.select(
        pl.col(clock).str.to_datetime(time_zone="UTC").alias("timestamp"),
        *[pl.col(c).cast(pl.Float64) for c in sensors],
    )


def _windows(mask):
    edges = np.diff(np.r_[0, np.asarray(mask, dtype=int), 0])
    return list(zip(np.flatnonzero(edges == 1).tolist(),
                    np.flatnonzero(edges == -1).tolist()))


def _score(rows, truth):
    windows = _windows(truth)
    return dict(windows=len(windows), hits=sum(
        any(a <= i < b for i in rows) for a, b in windows),
        outside=sum(not truth[i] for i in rows), starts=rows,
        first_in_window=[next((i for i in rows if a <= i < b), None)
                         for a, b in windows])


def _evaluate(name, fitted, frame, truth, cadence):
    cols = frame.columns[1:]
    x = frame.select(cols).to_numpy()
    mon = EpisodicMonitor(deepcopy(fitted), EpisodeLedger())
    online = OnlineMonitor(cols, cadence)
    active = False
    starts, changes, faults, kinds = [], [], [], Counter()
    states = Counter()
    by_channel = Counter()
    for i in range(0, len(frame), 60):
        batch = frame.slice(i, 60)
        if fitted.bank is not None:
            state = mon.process(batch).state
            states[state] += len(batch)
            alarm = state in ("alarm", "escalating")
            if alarm and not active:
                starts.append(i + len(batch) - 1)
            active = alarm
        for event in online.step(x[i:i+60]):
            kinds[event.kind] += 1
            if event.kind in ("machine", "sensor", "data"):
                by_channel.update(event.channels)
                faults.append(event.row)
            if event.kind == "machine":
                changes.append(event.row)
    return dict(name=name, rows=len(frame), channels=len(cols),
                event_ranges=_windows(truth), states=states,
                refusal=fitted.insufficient_reason,
                production=_score(starts, truth) if states else None,
                online=_score(faults, truth), machine=_score(changes, truth),
                notices=kinds, fault_channels=by_channel)


def skab(root):
    data = root / "data"
    ref = pl.read_csv(data / "anomaly-free/anomaly-free.csv", separator=";")
    sensors = ref.columns[1:]
    base = AssetMonitor("skab")
    base.calibrate(_frame(ref, "datetime", sensors))
    for p in sorted(data.glob("*/*.csv")):
        if p.parent.name == "anomaly-free":
            continue
        raw = pl.read_csv(p, separator=";")
        yield _evaluate(p.relative_to(data).as_posix(), base,
                        _frame(raw, "datetime", sensors),
                        raw["anomaly"].to_numpy() == 1, 1)


def metro_frames(path):
    with ZipFile(path) as z:
        raw = pl.read_csv(z.read("MetroPT3(AirCompressor).csv"))
    frame = _frame(raw, "timestamp", raw.columns[2:]).sort("timestamp")
    # Score completed minutes at their final observation. Never fill gaps.
    # Infer two-level controls from the reference alone. Averaging a
    # switch creates fictitious intermediate readings and defeats typing.
    history = frame.filter(pl.col("timestamp").dt.month() == 2)
    binary = [c for c in raw.columns[2:] if history[c].drop_nulls().n_unique() == 2]
    data = frame.group_by_dynamic("timestamp", every="1m", label="datapoint").agg(
        pl.col("timestamp").last().alias("end"), *[pl.col(c).last() if c in binary else pl.col(c).mean() for c in raw.columns[2:]]
    ).drop("timestamp").rename({"end": "timestamp"})
    train = data.filter(pl.col("timestamp").dt.month() == 2)
    test = data.slice(len(train))
    times = test["timestamp"].to_numpy().astype("datetime64[s]")
    truth = np.zeros(len(test), dtype=bool)
    for start, end in LEAKS:
        truth |= ((times >= np.datetime64("2020-" + start))
                  & (times < np.datetime64("2020-" + end) + np.timedelta64(1, "m")))
    return data, train, test, truth, times, binary, len(raw)


def metro(path):
    data, train, test, truth, times, binary, raw_rows = metro_frames(path)
    base = AssetMonitor("metro")
    base.calibrate(train)
    result = _evaluate("MetroPT-3", base, test, truth, 60)
    result.update(binary=binary, raw_rows=raw_rows, fit_minutes=len(train),
                  gap_count=int((np.diff(times).astype(int) > 60).sum()))
    paired = Paired()
    paired.start(data.columns[1:], None)
    x = data.drop("timestamp").to_numpy()
    minutes = data["timestamp"].to_numpy().astype("datetime64[m]").astype(int)
    alerts, armed = [], 0
    for i in range(len(train) % 60, len(data)-59, 60):
        if (np.diff(minutes[max(0, i-1):i+60]) != 1).any():
            paired.start(paired.columns, None)
            continue
        found = paired.step(i, None, x[i:i+60])
        if i >= len(train):
            armed += int(paired.model is not None and not paired.model.latched)
            alerts.extend(a.row-len(train) for a in found)
    result["paired"] = _score(alerts, truth)
    result["paired_unlatched_hours_after_update"] = armed
    for key in ("production", "online", "machine", "paired"):
        if result[key]:
            result[key]["timestamps"] = [str(times[i]) for i in result[key]["starts"]]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--skab", type=Path)
    parser.add_argument("--metro", type=Path)
    args = parser.parse_args()
    if not (args.skab or args.metro):
        parser.error("supply --skab or --metro")
    if args.skab:
        for record in skab(args.skab):
            print(json.dumps(record), flush=True)
    if args.metro:
        print(json.dumps(metro(args.metro)))
