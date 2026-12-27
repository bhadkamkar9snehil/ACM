"""Cold-start replay of real, raw machine data through src/detector.py.

    uv run python -m evidence.real metropt3 PATH.csv|PATH.zip
    uv run python -m evidence.real metropt2 PATH.csv
    uv run python -m evidence.real aventa PATH.csv

ACM gets time stamps and numeric channels from the first row on. Events come
from the operator's reports or the machine's own alarm state; they are used
only for scoring. A count of hits means little by itself, because a method
that alarms often also hits often, so every count is given next to the count
that the same notices reach on average when shifted in time.

Sources, all CC BY 4.0: MetroPT-3 (UCI 791), MetroPT2 (Zenodo 7766691),
Aventa AV-7 (Zenodo 15700928).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import polars as pl

from bench.methods import RunningZ
from detector import (CHANGED, FAULT, FIRST_REFERENCE_H, HOURS_PER_YEAR, OPERATION,
                      Detector, Finding, Hours)

CHUNK_H = 512  # hours per step; the findings do not depend on it
GRACE_H = 24  # a notice up to a day after an event still belongs to it


@dataclass(frozen=True)
class Source:
    clock: str
    events: tuple[tuple[str, str, str], ...] = ()
    alarm: tuple[str, float] | None = None  # channel, value: the machine's own label
    leave_out: tuple[str, ...] = ()


SOURCES = {
    "metropt3": Source("timestamp", (
        ("2020-04-18T00:00", "2020-04-18T23:59", "air leak"),
        ("2020-05-29T23:30", "2020-05-30T06:00", "air leak"),
        ("2020-06-05T10:00", "2020-06-07T14:30", "air leak"),
        ("2020-07-15T14:30", "2020-07-15T19:00", "air leak")),
        leave_out=("",)),  # the row number
    "metropt2": Source("timestamp", (
        ("2022-06-04T10:19", "2022-06-04T14:23", "air leak"),
        ("2022-07-11T10:10", "2022-07-14T10:22", "oil leak"))),
    # State 13 is "Alarm - fault condition". The state and a running daily
    # maximum are the controller's own conclusions, not measurements.
    "aventa": Source("Datetime", alarm=("StatusAnlage", 13.0),
                     leave_out=("StatusAnlage", "MaxWindHeute")),
}


def load(path: Path, source: Source) -> tuple[np.ndarray, np.ndarray, list[str], np.ndarray | None]:
    """Seconds (UTC), channels, names, and the machine's alarm flag per row."""
    data = path
    if path.suffix == ".zip":
        with ZipFile(path) as z:
            data = z.read(next(n for n in z.namelist() if n.endswith(".csv")))
    f = pl.read_csv(data, infer_schema_length=10_000, ignore_errors=True)
    f = f.with_columns(pl.col(source.clock).str.to_datetime(strict=False, time_zone="UTC"))
    f = f.drop_nulls(source.clock).sort(source.clock)
    names = [c for c in f.columns if c != source.clock and c not in source.leave_out]
    alarm = None
    if source.alarm:
        alarm = (f[source.alarm[0]] == source.alarm[1]).fill_null(False).to_numpy()
    return (f[source.clock].dt.epoch("s").to_numpy(),
            f.select(pl.col(names).cast(pl.Float32)).to_numpy(), names, alarm)


def alarm_events(seconds: np.ndarray, alarm: np.ndarray, index: np.ndarray) -> np.ndarray:
    """(events, hours): runs of hours spent mostly in the alarm state. Hours
    without data do not end a run."""
    hour = seconds // 3600
    keep = np.isin(hour, index)
    at = np.searchsorted(index, hour[keep])
    n = len(index)
    on = 2 * np.bincount(at, alarm[keep], n) > np.bincount(at, minlength=n)
    edge = np.diff(np.concatenate([[0], on.astype(int), [0]]))
    out = np.zeros((int((edge == 1).sum()), n), dtype=bool)
    for row, a, b in zip(out, np.flatnonzero(edge == 1), np.flatnonzero(edge == -1)):
        row[a:b] = True
    return out


def reported_events(source: Source, index: np.ndarray) -> np.ndarray:
    hour = index.astype("datetime64[h]")
    return np.array([(hour + np.timedelta64(1, "h") > np.datetime64(a)) & (hour <= np.datetime64(b))
                     for a, b, _ in source.events])


def against_chance(at: np.ndarray, events: np.ndarray, grace: int = GRACE_H) -> dict:
    """Events with a notice, and notices inside an event, next to what the
    same notices reach when the whole sequence is shifted in time."""
    n = events.shape[1]
    wide = events.copy()
    for row in wide:
        last = np.flatnonzero(row)
        if last.size:
            row[last[-1]:last[-1] + 1 + grace] = True
    inside = wide.any(axis=0)
    out = {"notices": len(at), "events": len(events)}
    for name, count in (("events_found", lambda t: wide[:, t].any(axis=1).sum()),
                        ("notices_inside", lambda t: inside[t].sum())):
        got = int(count(at)) if len(at) else 0
        chance = np.array([count((at + s) % n) for s in range(n)]) if len(at) else np.zeros(1)
        out[name] = got
        out[name + "_by_chance"] = round(float(chance.mean()), 2)
        out[name + "_p"] = round(float((chance >= got).mean()), 4)
    return out


def replay(hours: Hours, rows: int, **constants) -> list[Finding]:
    d = Detector(rows, **constants)
    return [f for s in range(0, len(hours), CHUNK_H) for f in d.step(hours[s:s + CHUNK_H])]


def plain_alarm(hour: np.ndarray, x: np.ndarray, rows: int) -> tuple[np.ndarray, float]:
    """The bench's plain baseline on real rows: every channel against its own
    running mean and spread, with ACM's yearly budget; an alarm closes after a
    quiet day. Returns the hour of each alarm and the share of hours in alarm."""
    z = RunningZ(quiet_rows_to_close=24 * rows)
    z.rows_per_year = HOURS_PER_YEAR * rows
    z.start(tuple(map(str, range(x.shape[1]))), None)
    edge = np.append(np.flatnonzero(np.diff(hour, prepend=hour[0] - 1)), len(hour))
    out, opened = [], 0
    for a, b in zip(edge[:-1], edge[1:]):
        out += [hour[adv.row] for adv in z.step(int(a), None, x[a:b].astype(float))]
        opened += z.open
    return np.array(out, dtype=int), opened / (len(edge) - 1)


def other_units(hours: Hours, seed: int = 0) -> Hours:
    """The same asset recorded in other units with other zero points."""
    rng = np.random.default_rng(seed)
    d = hours.mean.shape[1]
    scale = 10 ** rng.uniform(-3, 3, d)
    spread = np.maximum(hours.mean.std(axis=0), 1e-6)
    return Hours(hours.index, (hours.mean + spread * rng.uniform(-9, 9, d)) * scale,
                 hours.cov * scale * scale[:, None])


def audit(hours: Hours, rows: int, events: np.ndarray) -> dict:
    """Is the result a property of the method, or of its numbers and of how
    this data set was recorded? Each constant halved and doubled."""
    out = {}
    for label, h, constants in (
            ("as shipped", hours, {}),
            ("other units", other_units(hours), {}),
            ("first reference halved", hours, {"first_reference_h": FIRST_REFERENCE_H // 2}),
            ("first reference doubled", hours, {"first_reference_h": FIRST_REFERENCE_H * 2}),
            ("memory halved", hours, {"memory_scale": 0.5}),
            ("memory doubled", hours, {"memory_scale": 2.0})):
        found = replay(h, rows, **constants)
        out[label] = {kind: against_chance(np.searchsorted(
            hours.index, [f.hour for f in found if kind in (f.kind, "any")]), events)
            for kind in (FAULT, "any")}
    return out


def run(name: str, path: Path, audited: bool = False) -> dict:
    source = SOURCES[name]
    seconds, x, names, alarm = load(path, source)
    hours, rows = Hours.of_times(seconds, x)
    found = replay(hours, rows)
    events = (alarm_events(seconds, alarm, hours.index) if alarm is not None
              else reported_events(source, hours.index))
    out = {"data": name, "channels": len(names), "hours": len(hours),
           "asset_years": round(len(hours) / 8766, 2),
           "notices": dict(Counter(f.kind for f in found))}
    for label, kinds in ((FAULT, (FAULT,)), (CHANGED, (CHANGED,)), (OPERATION, (OPERATION,)),
                         ("any", (FAULT, CHANGED, OPERATION))):
        at = np.searchsorted(hours.index, [f.hour for f in found if f.kind in kinds])
        out[label] = against_chance(at, events)
    out["findings"] = [
        {"from": str(np.datetime64(f.start, "h")), "claimed": str(np.datetime64(f.hour, "h")),
         "kind": f.kind, "channel": names[f.channel], "sign": f.sign} for f in found]
    for label, (at, share) in {
            "plain alarm, raw rows": plain_alarm(seconds // 3600, x, rows),
            "plain alarm, hourly means": plain_alarm(hours.index, hours.mean, 1)}.items():
        at = np.searchsorted(hours.index, at).clip(max=len(hours) - 1)
        out[label] = {**against_chance(at, events), "share_of_hours_in_alarm": round(share, 2)}
    if audited:
        out["audit"] = audit(hours, rows, events)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", choices=SOURCES)
    ap.add_argument("path", type=Path)
    ap.add_argument("--audit", action="store_true",
                    help="also replay with each constant halved and doubled, and in other units")
    a = ap.parse_args()
    print(json.dumps(run(a.name, a.path, a.audit), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
