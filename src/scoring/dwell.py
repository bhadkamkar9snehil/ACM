"""Duration of recurring two-level states. Diagnostic only (#146)."""

import numpy as np

from scoring.availability import GAP_FACTOR
from store.raw import TIMESTAMP_COL


class Dwell:
    def __init__(self, frame):
        self.reference = {}
        self.current = {}
        self.records = {}
        times = frame[TIMESTAMP_COL].dt.epoch("us").to_numpy()
        delta = np.diff(times)
        self.gap = int(GAP_FACTOR * np.median(delta[delta > 0])) if (delta > 0).any() else 0
        for name, dtype in frame.schema.items():
            if name == TIMESTAMP_COL or not dtype.is_numeric():
                continue
            x = frame[name].to_numpy()
            levels = np.unique(x[np.isfinite(x)])
            if len(levels) != 2:
                continue
            runs = {float(v): [] for v in levels}
            # A complete dwell has a witnessed entry and exit. Neither a
            # sampling gap nor the edge of a history is a transition.
            edges = np.flatnonzero((x[1:] != x[:-1]) | (delta <= 0) | (delta > self.gap)) + 1
            valid = ((delta > 0) & (delta <= self.gap) & np.isfinite(x[:-1])
                     & np.isfinite(x[1:]) & (x[1:] != x[:-1]))
            for a, b in zip(edges, edges[1:]):
                if valid[a-1] and valid[b-1]:
                    runs[float(x[a])].append(int(times[b] - times[a]))
            for level, durations in runs.items():
                if len(durations) >= 2:  # at least one recurrence
                    self.reference.setdefault(name, {})[level] = (len(durations), max(durations))

    def snapshot(self):
        return dict(signature=repr((self.gap, self.reference)), current=self.current.copy(),
                    records=[(k, v, t) for (k, v), t in self.records.items()])

    def restore(self, snap):
        if snap.get('signature') != repr((self.gap, self.reference)):
            return
        self.current = {k: tuple(v) if v else None for k, v in snap["current"].items()}
        self.records = {(k, v): t for k, v, t in snap["records"]}

    def update(self, frame):
        if not self.reference or frame.is_empty():
            return []
        t = frame[TIMESTAMP_COL].dt.epoch("us").to_list()
        events = []
        for name, levels in self.reference.items():
            if name not in frame.columns:
                self.current.pop(name, None)
                continue
            prior = self.current.get(name)
            for i, value in enumerate(frame[name].to_list()):
                ref = levels.get(value)
                if ref is None or t[i] is None:
                    prior = None
                    continue
                n, longest = ref
                if not prior or prior[0] != value or not 0 < t[i] - prior[2] <= self.gap:
                    prior = (value, t[i], t[i], self.records.get((name, value), longest))
                    continue
                _, start, last, record = prior
                # Only one record crossing per run. Observations can
                # extend the record but never change the fitted reference.
                elapsed = t[i] - start
                if last - start <= record < elapsed:
                    events.append(dict(channel=name, level=value, row=i,
                                       observed_s=(t[i]-start)/1e6, longest_s=longest/1e6,
                                       prior_record_s=record/1e6, completed_runs=n))
                if elapsed > record:
                    self.records[name, value] = elapsed
                prior = (value, start, t[i], record)
            self.current[name] = prior
        return sorted(events, key=lambda e: e["row"])
