"""Distinguish a latched event from current evidence (#146)."""

from dataclasses import dataclass, replace

import numpy as np

import verdict as V
from store.raw import TIMESTAMP_COL


@dataclass(frozen=True)
class Course:
    last_us: int | None = None
    recent: tuple = ()
    active: int = 0
    watching: bool = False
    confirming: bool = False

    def assess(self, monitor, frame, scores, verdict):
        bank = monitor.bank
        if bank is None or not len(scores) or not bank.state().alarmed:
            return Course(), verdict
        trail = dict(verdict.evidence_trail)
        context = trail.get("operating_context", {})
        unknown = context.get("seen") is False
        width = max(bank.block_sizes)
        reference = bank.calibration_scores
        blocks = reference[:len(reference)//width*width].reshape(-1, width)
        means = blocks.mean(axis=1)
        upper = float(means.max())
        peak = float(reference.max())
        times = frame[TIMESTAMP_COL].dt.epoch("us").to_numpy()
        end = int(times[-1])
        gap = getattr(monitor.modes, "gap", None)
        delta = np.diff(times if self.last_us is None else np.r_[self.last_us, times])
        missing = any(c not in frame.columns or not np.isfinite(frame[c].to_numpy()).all()
                      for c in monitor.scorer.channels)
        interrupted = (missing or not np.isfinite(scores).all() or gap is None
                       or (delta <= 0).any() or (delta > gap).any())
        other = [name for name in monitor._WEALTH_BANKS if name != "bank"
                 and (aux := getattr(monitor, name, None)) is not None and aux.state().alarmed]
        # Require two consecutive stretches of observation at the longest
        # calibrated scale. Only observations AFTER the first alert count.
        recent = np.r_[self.recent, scores[-2*width:]][-2*width:]
        elevated = scores.mean() > upper or scores.max() > peak
        normal = False
        if len(recent) == 2 * width and not elevated:
            pair = recent.reshape(2, width).mean(axis=1)
            # An uninterrupted positive bias can remain inside the
            # historical extremes. Require a return to the center too.
            normal = (recent.max() <= peak and pair.max() <= upper
                      and (self.watching or pair.min() <= np.median(means)))
        run = self.active + 1 if elevated and not interrupted and not unknown else 0

        if interrupted:
            status = "incomplete"
        elif other:
            status = "other-evidence"
        elif unknown:
            status = "unfamiliar"
        elif normal and self.last_us is not None and not (self.watching or self.confirming):
            status = "confirming-return"
        elif normal and self.last_us is not None:
            status = "returned-to-range"
            verdict = replace(verdict, state=V.STATE_WATCH,
                              falsifiable_by="Renewed deviation restores the alarm. "
                              "The original event remains open until re-anchor.")
        elif run >= 2:
            status = "persistent-deviation"
        else:
            status = "observing"
        # Do not absorb an incompletely observed interval as normal.
        if (interrupted or unknown) and verdict.state == V.STATE_CHANGE:
            verdict = replace(verdict, state=V.STATE_ALARM,
                              falsifiable_by="Reassess after continuous readings in a familiar operating state.")
        trail["course"] = dict(status=status, block_rows=int(width),
                               other_banks=other, unfamiliar=unknown,
                               consecutive_elevated_batches=run, latched=True)
        keep = not (interrupted or other or unknown or self.last_us is None)
        next_state = Course(end, tuple(recent) if keep else (), run,
                            status == "returned-to-range", status == "confirming-return")
        return next_state, replace(verdict, evidence_trail=trail)
