"""Replay operating transitions and first-hour changes (#143, #146)."""

import json
import sys
from pathlib import Path

import numpy as np
import polars as pl

from bench.cases import (DAY, DEV_SEEDS, GENERATORS, HOUR, JUDGE_SEEDS,
                         ONSET_AGES, POST_ROWS, make_case)
from evidence.external import metro_frames
from scoring.modes import ModeMap


def frame(case):
    return pl.DataFrame(case.x, schema=list(case.columns), orient="row")


def transitions(train, test, labels):
    model = ModeMap(train)
    codes = model.encode(test)
    found = {i for i in range(1, len(codes)) if codes[i] != codes[i-1]
             and codes[i] is not None and codes[i-1] is not None}
    actual = set(np.flatnonzero(labels[1:] != labels[:-1]) + 1)
    return dict(rows=len(train), channels=list(model.levels), states=len(model.known),
                matched=len(found & actual), extra=len(found - actual), missed=len(actual - found))


def synthetic():
    for name, (_, split) in GENERATORS.items():
        for seed in DEV_SEEDS if split == "dev" else JUDGE_SEEDS:
            if name in ("compressor", "batch"):
                f = frame(make_case(name, seed, healthy_rows=8*DAY))
                if name == "compressor":
                    labels = f["unloader"].to_numpy()
                    f = f.drop("unloader")
                else:
                    # Decode the simulator's distinct command levels for evaluation.
                    labels = np.select([f["charge_feed"].to_numpy() > 10,
                                        f["discharge_rate"].to_numpy() > 17.5,
                                        f["heater_a_kw"].to_numpy() > 10.5], [1, 3, 2], 0)
                    f = f.drop("heater_a_kw")
                for n in (6*HOUR, DAY, 3*DAY):
                    yield dict(asset=name, seed=seed, **transitions(
                        f.head(n), f.slice(3*DAY), labels[3*DAY:]))
            for stage, n in ONSET_AGES.items():
                control = frame(make_case(name, seed, healthy_rows=n + POST_ROWS))
                model = ModeMap(control.head(n))
                previous = control.slice(n-1, 1)
                rows = {}
                for kind, shape in ((None, "healthy"), ("machine", "step"), ("machine", "ramp"),
                                    ("sensor", "offset"), ("sensor", "drift"), ("new_state", "level")):
                    f = frame(make_case(name, seed, kind, shape, stage, healthy_rows=n + POST_ROWS))
                    if not f.head(n).equals(control.head(n)):
                        raise ValueError("pre-event history differs")
                    info = model.describe(f.slice(n, HOUR), previous)
                    rows[shape] = info.get("first_larger_step", {}).get("row")
                yield dict(asset=name, seed=seed, stage=stage, first_rows=rows)


if __name__ == "__main__":
    for record in synthetic():
        print(json.dumps(record), flush=True)
    if len(sys.argv) > 1:
        _, ref, live, *_ = metro_frames(Path(sys.argv[1]))
        analogue = [k for k in ref.columns if ref[k].n_unique() > 2]
        print(json.dumps(transitions(ref.select(analogue), live.select(analogue),
                                     live["COMP"].to_numpy())))
