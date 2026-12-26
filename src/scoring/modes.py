"""Recurring discrete operating levels from training data alone (#143)."""

import numpy as np
import polars as pl

from scoring.availability import GAP_FACTOR

from store.raw import TIMESTAMP_COL


class ModeMap:
    """Use only separated, revisited levels. Continuous tags can abstain."""

    def __init__(self, frame):
        self.rows = len(frame)
        self.levels = {}
        self.steps = {}
        self.gap = None
        if len(frame) > 1 and TIMESTAMP_COL in frame.columns:
            dt = np.diff(frame[TIMESTAMP_COL].dt.epoch("us").to_numpy())
            if (dt > 0).any():
                self.gap = GAP_FACTOR * np.median(dt[dt > 0])
        for name, dtype in frame.schema.items():
            if name == TIMESTAMP_COL or not dtype.is_numeric():
                continue
            x = frame[name].to_numpy().astype(float)
            if not np.isfinite(x).all() or len(x) < 4:
                continue
            step = float(np.max(np.abs(np.diff(x))))
            if step > 0:
                self.steps[name] = step
            unique = np.unique(x)
            if len(unique) < 2:
                continue
            if len(unique) == 2:
                gaps = np.array([0])
            else:
                # Difference noise has sqrt(2) times the sample deviation.
                # Allow the Gaussian maximum on both sides of a level gap.
                delta = np.diff(x)
                noise = 1.4826 * np.median(np.abs(delta - np.median(delta)))
                if not noise:
                    continue
                gaps = np.flatnonzero(np.diff(unique) > 2 * noise * np.sqrt(np.log(len(x))))
            if not len(gaps):
                continue
            cuts = (unique[gaps] + unique[gaps+1]) / 2
            labels = np.searchsorted(cuts, x)
            visits = labels[np.r_[True, np.diff(labels) != 0]]
            if np.bincount(visits, minlength=len(cuts)+1).min() < 2:
                continue
            self.levels[name] = cuts
        self.known = set(self.encode(frame)) - {None}

    def encode(self, frame):
        if not self.levels or not self.levels.keys() <= set(frame.columns):
            return [None] * len(frame)
        codes = []
        for name, cuts in self.levels.items():
            x = frame[name].to_numpy().astype(float)
            label = np.searchsorted(cuts, x)
            label[~np.isfinite(x)] = -1
            codes.append(label.tolist())
        return [None if -1 in row else row for row in zip(*codes)]

    def describe(self, frame, previous=None):
        if not len(frame):
            return {}
        info = {"reference_rows": self.rows} if self.steps else {}
        changes = []
        offset = int(previous is None)
        if previous is not None:
            frame = pl.concat([previous, frame])
        valid = True
        if self.gap is not None:
            dt = np.diff(frame[TIMESTAMP_COL].dt.epoch("us").to_numpy())
            valid = (dt > 0) & (dt <= self.gap)
        for name, step in self.steps.items():
            if name not in frame.columns:
                continue
            delta = np.abs(np.diff(frame[name].to_numpy().astype(float)))
            pos = np.flatnonzero(valid & np.isfinite(delta) & (delta > step))
            if pos.size:
                changes.append((int(pos[0])+offset, name, float(delta[pos[0]]/step)))
        if changes:
            row, name, ratio = min(changes)
            info["first_larger_step"] = dict(row=row, channel=name, ratio=ratio)
        state = self.encode(frame.tail(1))[0]
        if state is not None:
            info.update(levels=dict(zip(self.levels, state)), seen=state in self.known,
                        combinations=len(self.known))
        return info
