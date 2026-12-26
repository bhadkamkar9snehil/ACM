"""UCI 447 cold-start replay (#91). Run python -m evidence.hydraulic ZIP."""

import json
import sys
from collections import Counter
from zipfile import ZipFile

import numpy as np

from online import DATA, MACHINE, SENSOR, OnlineMonitor


def contrast(x, profile):
    """Compare phase-aligned changes against a cycle-mean control.

    Score from cycle three. Normalize each sensor by its previous
    root mean square change only. Labels never enter the score.
    """
    out = {}
    transitions = np.diff(profile[:, :4], axis=0)[1:]
    changed = (transitions != 0).any(axis=1)
    worse = (transitions * [-1, -1, 1, -1] > 0).any(axis=1)
    for name, signal in (("mean", x.mean(axis=1, keepdims=True)), ("aligned", x)):
        power = np.square(np.diff(signal, axis=0)).mean(axis=1)
        past = power[:-1].cumsum(axis=0) / np.arange(1, len(power))[:, None]
        ratio = np.divide(power[1:], past, out=np.zeros_like(past), where=past > 0)
        ratio[(past == 0) & (power[1:] > 0)] = np.inf
        score = ratio.max(axis=1)
        # AUC with half credit for ties. Recoveries count against
        # deterioration specificity, even if the signal changes sharply.
        for kind, label in (("change", changed), ("worse", worse)):
            a, b = score[label], score[~label]
            if len(a) and len(b):
                out[name + "_" + kind] = float(
                    (np.greater.outer(a, b).mean() + 0.5 * np.equal.outer(a, b).mean()))
        out[name + "_top"] = [int(i+2) for i in np.argsort(-score, kind="stable")[:1]]
    return out


def leakage_probe(x, profile):
    """Labelled diagnostic only. Hold out each cooler setting in turn."""
    result = {}
    for setting in np.unique(profile[:, 0]):
        test = profile[:, 0] == setting
        leak = profile[:, 2] > 0
        fold = {"leaks": int(leak[test].sum()), "normal": int((~leak[test]).sum())}
        centered = x - x.mean(axis=1, keepdims=True)
        for name, signal in (("mean", x.mean(axis=1)), ("aligned", x.reshape(len(x), -1)),
                             ("centered", centered.reshape(len(x), -1))):
            train = signal[~test]
            varied = train.std(axis=0) > 0
            z = signal[:, varied] / train[:, varied].std(axis=0)
            if len(np.unique(leak[~test])) != 2 or not varied.any():
                continue
            centers = [z[~test & (leak == v)].mean(axis=0) for v in (False, True)]
            predicted = (z[test] - np.mean(centers, axis=0)) @ (centers[1] - centers[0]) > 0
            fold[name] = dict(tp=int((predicted & leak[test]).sum()),
                              fp=int((predicted & ~leak[test]).sum()))
        result[str(int(setting))] = fold
    return result


def replay(path):
    sensors = [f"{tag}{i+1}" for tag, count in (
        ("PS", 6), ("EPS", 1), ("FS", 2), ("TS", 4), ("VS", 1)
    ) for i in range(count)]
    columns = []
    with ZipFile(path) as z:
        for sensor in sensors:
            # Each row is a complete 60-second cycle. Pool only within seconds.
            with z.open(sensor + ".txt") as f:
                values = np.loadtxt(f)
            columns.append(values.reshape(len(values), 60, -1).mean(axis=2))
        with z.open("profile.txt") as f:
            profile = np.loadtxt(f)
    x = np.stack(columns, axis=-1)
    if len(profile) != len(x) or not np.isfinite(x).all():
        raise ValueError("invalid cycle alignment or nonfinite sensor value")

    monitor = OnlineMonitor(sensors, 1.0)
    notices = Counter()
    machine, quality = set(), set()
    for i, cycle in enumerate(x):
        for event in monitor.step(cycle):
            notices[event.kind] += 1
            if event.kind == MACHINE:
                machine.add(i)
            if event.kind in (SENSOR, DATA):
                quality.add(i)

    # Labels enter only after scoring. The initial condition is unknown.
    direction = np.array([-1, -1, 1, -1])
    worse = (np.diff(profile[:, :4], axis=0) * direction > 0).any(axis=1)
    onset = set((np.flatnonzero(worse) + 1).tolist())
    normal = set(np.flatnonzero((profile[:, :4] == [100, 100, 0, 130]).all(axis=1)).tolist())
    return dict(contrast=contrast(x, profile), leakage=leakage_probe(x, profile),
                cycles=len(x), seconds=len(x)*60, notices=notices,
                deteriorations=len(onset), onset_hits=len(machine & onset),
                machine_cycles=sorted(machine), nominal_cycles=len(normal),
                nominal_machine=len(machine & normal), quality_cycles=len(quality),
                nominal_quality=len(quality & normal))


if __name__ == "__main__":
    print(json.dumps(replay(sys.argv[1])))
