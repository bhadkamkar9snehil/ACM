"""One asset's monitor: two witnesses, familiar places, lasting evidence.

The one law: nothing used to judge an hour may be computed from that hour,
from anything after it, or from an hour already under suspicion.
- A reference (`Relations`, `Levels`) is frozen when built.
- `episodes` is a pure function of a reference and the hours after it.
- A sustained fault freezes relationship learning until the old relation
  holds again in familiar conditions. Duration alone cannot prove health.
- Levels can still adapt when an unusual load outlasts the old reference.

The one exception: hours in an unfamiliar place are learned. Until they are,
the place stays unfamiliar and nothing can be said about it.

It makes three separate claims:
- FAULT: relations between channels broke in a familiar operating place;
- CHANGED: they broke in an unfamiliar one, so the cause is open;
- OPERATION: a channel stays at a level its own history does not explain. A
  leak that makes a compressor run all day looks like demand; the data cannot
  tell them apart, so ACM reports the fact only.

The yearly budget holds for residuals, which healthy life leaves steady. Levels
follow the load, so OPERATION runs above it, mostly in an asset's first week.

An asset is reduced to hourly statistics (mean and within-hour covariance).
Everything here is linear in the channels, so nothing is lost by that, and
cost and memory do not depend on the sampling rate.

Design and measurements: docs/acm-solution-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import lgamma, pi, sqrt
from statistics import NormalDist

import numpy as np

from constants import ALPHA_PER_ASSET_YEAR

HOURS_PER_YEAR = 365.25 * 24
FIRST_REFERENCE_H = 24
"""A day: the shortest life in which a daily cycle can be seen once."""
RIDGE_GRID = 10.0 ** np.arange(-7, 2)
RESOLUTION = float(np.finfo(np.float32).eps)
"""Relative size below which a movement may be rounding: historians commonly
store single precision. Relative, so results do not depend on units."""

FAULT, CHANGED, OPERATION = "fault", "changed", "operation"


@dataclass(frozen=True)
class Hours:
    """Hourly statistics of one asset. Hours with a missing value are absent."""

    index: np.ndarray  # (h,) position of each hour in the asset's life
    mean: np.ndarray  # (h, d)
    cov: np.ndarray  # (h, d, d) within-hour covariance

    @classmethod
    def of_rows(cls, x: np.ndarray, rows: int, first: int = 0) -> Hours:
        h = len(x) // rows
        b = x[:h * rows].reshape(h, rows, -1)
        ok = np.isfinite(b).all(axis=(1, 2))
        b = b[ok]
        mean = b.mean(axis=1)
        c = b - mean[:, None]
        return cls(first + np.flatnonzero(ok), mean, c.transpose(0, 2, 1) @ c / rows)

    @classmethod
    def of_times(cls, seconds: np.ndarray, x: np.ndarray, first: int = 0) -> tuple[Hours, int]:
        """Clock hours from sorted time stamps, and the usual rows per hour.
        Rows with a missing value are left out. An hour with under half the
        usual rows is absent: its mean would speak for the wrong hour."""
        ok = np.isfinite(x).all(axis=1)
        x, hour = x[ok], (seconds[ok] // 3600).astype(int) - first
        index, start, count = np.unique(hour, return_index=True, return_counts=True)
        rows = int(np.median(count)) if len(count) else 0
        full = np.flatnonzero(2 * count >= rows)
        d = x.shape[1]
        mean, cov = np.empty((len(full), d)), np.empty((len(full), d, d))
        for k, h in enumerate(full):
            b = x[start[h]:start[h] + count[h]]
            mean[k] = b.mean(axis=0)
            c = b - mean[k]
            cov[k] = c.T @ c / len(b)
        return cls(index[full], mean, cov), rows

    def __len__(self) -> int:
        return len(self.index)

    def __getitem__(self, at) -> Hours:
        return Hours(self.index[at], self.mean[at], self.cov[at])

    def __add__(self, other: Hours) -> Hours:
        return Hours(*(np.concatenate([getattr(self, f), getattr(other, f)])
                       for f in ("index", "mean", "cov")))


@dataclass(frozen=True)
class Finding:
    kind: str
    channel: int
    sign: int
    start: int  # hour the change is first seen in the evidence
    hour: int  # hour the claim is made
    window: int  # hours averaged in each exceedance


@dataclass(frozen=True)
class Episode:
    finding: Finding
    claimed: int  # positions in the hours given to `episodes`
    released: int | None  # None while it lasts
    start: int
    outside: np.ndarray  # ends of the exceedances, from the claim on
    size: float  # evidence at the claim, in units of its limit


# --------------------------------------------------------------- statistics
_NODE, _WEIGHT = np.polynomial.legendre.leggauss(32)
_NODE, _WEIGHT = (_NODE + 1) / 2, _WEIGHT / 2


def log_t_tail(t: np.ndarray, nu: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """log P(T > t) for t >= 0, and its slope in log t. With
    t = sqrt(nu)/tan(phi) the tail is c * integral of sin^(nu-1) over
    [0, phi]; s = phi * v^(1/nu) makes the integrand smooth, so a fixed
    quadrature is accurate far into the tail."""
    phi = np.arctan2(np.sqrt(nu), t)
    s = phi[..., None] * _NODE ** (1 / nu[..., None])
    area = np.exp((nu[..., None] - 1) * np.log(np.sin(s) / s)) @ _WEIGHT
    log_area = nu * np.log(phi) - np.log(nu) + np.log(area)
    log_c = np.array([lgamma((v + 1) / 2) - lgamma(v / 2) for v in nu.flat])
    slope = -np.exp(nu * np.log(np.sin(phi)) + np.log(np.cos(phi)) - log_area)
    return log_c.reshape(nu.shape) - 0.5 * np.log(pi) + log_area, slope


def t_quantile(p: np.ndarray, nu: np.ndarray) -> np.ndarray:
    """The t with P(T > t) = p; infinite where nu < 1 (too little evidence)."""
    p, nu = np.broadcast_arrays(np.asarray(p, float), np.asarray(nu, float))
    ok = nu >= 1
    # Above 1000 the t is a normal within 1 %, and the quadrature underflows.
    v, target = np.where(ok, np.minimum(nu, 1000.0), 1.0), np.log(p)
    # Newton on log t: the log tail is concave and nearly straight in it.
    u = np.ones(p.shape)
    for _ in range(50):
        value, slope = log_t_tail(np.exp(u), v)
        step = np.clip((target - value) / slope, -2, 2)
        u = u + step
        if np.abs(step).max() < 1e-7:  # the next step would be its square
            break
    return np.where(ok, np.exp(u), np.inf)


def correlation_span(r: np.ndarray) -> np.ndarray:
    """Hours per independent hour, per channel (initial positive pairs)."""
    z = r - r.mean(axis=0)
    ac = np.fft.irfft(abs(np.fft.rfft(z, 2 * len(z), axis=0)) ** 2, axis=0)[:len(z)]
    pairs = ac[:len(ac) - 1:2] + ac[1::2]
    total = np.where(np.logical_and.accumulate(pairs > 0, axis=0), pairs, 0).sum(0)
    span = np.divide(2 * total, ac[0], out=np.ones_like(total), where=ac[0] > 0) - 1
    return np.maximum(1, np.ceil(span)).astype(int)


class Normal:
    """How a residual behaves in healthy life, from hours that did not help
    to define it, and what it may do before healthy life cannot explain it."""

    def __init__(self, r: np.ndarray, floor: np.ndarray) -> None:
        self.span = correlation_span(r)
        self.centre = r.mean(axis=0)
        s = r.std(axis=0, ddof=1)
        self.live = s > floor
        self.scale = np.where(self.live, s, np.inf)
        kurtosis = np.maximum(3, (((r - self.centre) / self.scale) ** 4).mean(axis=0))
        self.neff = len(r) / self.span
        # Serial dependence and heavy tails both cost degrees of freedom.
        self.dof = 2 * self.neff / (kurtosis - 1) - 1
        # How much life is worth remembering. With nu degrees of freedom the
        # limit is wider than it would be with endless life by a share
        # (z^2 + 1) / (4 nu), while the limit itself is only known to within
        # 1 / sqrt(2 nu). Where the two meet, more life buys nothing.
        z = -NormalDist().inv_cdf(ALPHA_PER_ASSET_YEAR / (4 * HOURS_PER_YEAR * r.shape[1]))
        nu = (z * z + 1) ** 2 / 8
        self.worth = np.where(self.live, (nu + 1) * (kurtosis - 1) / 2 * self.span, np.nan)
        self.low, self.high = r.min(axis=0), r.max(axis=0)
        self.windows = 2 ** np.arange(int(np.log2(max(1, len(r) // 2))) + 1)
        # One year of the budget covers every hour, channel and window length;
        # 1/(i(i+1)) over window lengths sums to one.
        i = np.arange(1, len(self.windows) + 1)
        cost = HOURS_PER_YEAR * r.shape[1] * i * (i + 1) / ALPHA_PER_ASSET_YEAR
        t = t_quantile(0.5 / cost[:, None], self.dof)
        k = np.maximum(self.windows[:, None] / self.span, 1)
        reach = np.where(self.live, t, np.inf) * np.where(self.live, self.scale, 1.0) \
            * np.sqrt(1 / k + 1 / self.neff)
        # Lowest and highest window mean that healthy life explains,
        # as distances from the centre: (windows, channels).
        self.below = np.minimum(self.low - self.centre, -reach)
        self.above = np.maximum(self.high - self.centre, reach)


# ----------------------------------------------------------------- witnesses
class Witness:
    """Predicts every channel from the others. Learns from one stretch of
    life; its error scale comes from a stretch it did not learn from."""

    def __init__(self, learn: Hours, check: Hours, rows: int) -> None:
        d = learn.mean.shape[1]
        self.mean = learn.mean.mean(axis=0)
        c = learn.mean - self.mean
        gram = learn.cov.mean(axis=0) + c.T @ c / len(c)
        sd = np.sqrt(np.diag(gram))
        floor = RESOLUTION * np.abs(learn.mean).max(axis=0)
        self.dead = sd <= floor  # never moved: nothing can be learned from it
        self.sd = np.where(self.dead, 1.0, sd)
        self.unit = np.where(self.dead, 0.0, 1 / self.sd)
        self.floor = floor
        gram = gram * self.unit * self.unit[:, None]
        n = len(learn) * rows
        others = np.array([[k for k in range(d) if k != j] for j in range(d)])
        g = gram[others[:, :, None], others[:, None, :]]
        b = gram[others, np.arange(d)[:, None]]
        w, u = np.linalg.eigh(g)
        w = np.clip(w, 0, None)
        q = np.einsum("jki,jk->ji", u, b)
        # Ridge strength by generalized cross-validation, per channel.
        shrink = w[:, None] + RIDGE_GRID[None, :, None]
        a = q[:, None] / shrink
        error = np.diag(gram)[:, None] - 2 * (a * q[:, None]).sum(2) + (a * a * w[:, None]).sum(2)
        dof = (w[:, None] / shrink).sum(2)
        best = np.argmin(error / (1 - np.minimum(dof / n, 0.99)) ** 2, axis=1)
        j = np.arange(d)
        self.weights = np.eye(d)  # residual = z @ weights
        coef = np.einsum("jki,ji->jk", u, a[j, best])
        self.weights[others, j[:, None]] = -coef
        # Leverage: how far a row lies from the learned directions, per channel.
        self.reach = np.zeros((d, d, d))
        inv = np.einsum("jki,ji,jli->jkl", u, 1 / shrink[j, best], u)
        self.reach[j[:, None, None], others[:, :, None], others[:, None, :]] = inv

        self.normal = Normal(self.residual(check), floor * self.unit @ np.abs(self.weights))

    def residual(self, h: Hours) -> np.ndarray:
        return (h.mean - self.mean) * self.unit @ self.weights

    def woken(self, h: Hours) -> np.ndarray:
        """Hours and channels in which a channel moves that never did."""
        return self.dead & (np.abs(h.mean - self.mean) > self.floor)

    def leverage(self, h: Hours) -> np.ndarray:
        z = (h.mean - self.mean) * self.unit
        out = np.einsum("hk,jkl,hl->hj", z, self.reach, z, optimize=True)
        return out + np.einsum("hkl,jkl->hj", h.cov * self.unit * self.unit[:, None],
                               self.reach, optimize=True)


class Places:
    """Where the asset has operated. Channel j's place is computed without
    channel j, so a channel cannot make its own fault look unfamiliar."""

    def __init__(self, learn: Hours, check: Hours, w: Witness, rows: int) -> None:
        self.w = w
        d = len(w.sd)
        z = (learn.mean - w.mean) * w.unit
        gram = learn.cov.mean(axis=0) * w.unit * w.unit[:, None] + z.T @ z / len(z)
        value, axis = np.linalg.eigh(gram)
        # Directions several channels share, above the noise edge.
        axis = axis[:, value > (1 + sqrt(d / (len(learn) * rows))) ** 2]
        self.axes = [np.where(np.arange(d)[:, None] == j, 0, axis) for j in range(d)]
        self.seen = [z @ a for a in self.axes]
        self.radius = self._distance(check).max(axis=0)
        self.lever = w.leverage(check).max(axis=0)
        self.asleep = ~w.woken(check).any(axis=0)

    def _distance(self, h: Hours) -> np.ndarray:
        z = (h.mean - self.w.mean) * self.w.unit
        out = np.empty(z.shape)
        for j, (a, seen) in enumerate(zip(self.axes, self.seen)):
            c = z @ a
            sq = (c * c).sum(1)[:, None] + (seen * seen).sum(1) - 2 * c @ seen.T
            out[:, j] = np.sqrt(np.clip(sq.min(axis=1), 0, None))
        return out

    def familiar(self, h: Hours) -> np.ndarray:
        woken = self.w.woken(h) & self.asleep
        others = woken.sum(axis=1, keepdims=True) - woken  # not the judged channel
        return ((self._distance(h) <= self.radius) & (self.w.leverage(h) <= self.lever)
                & (others == 0))


def memory(halves: tuple[Normal, Normal]) -> int:
    """Hours of life worth remembering, for a typical channel. Not for the
    neediest one: a switch that moves twice a year would ask for decades."""
    need = np.array([h.worth for h in halves])
    need = need[:, np.isfinite(need).any(axis=0)]
    return 2 * int(np.ceil(np.median(np.nanmax(need, axis=0)))) if need.size else 0


class Relations:
    """One frozen definition of how the channels go together, from an even
    number of clean hours."""

    def __init__(self, life: Hours, rows: int) -> None:
        n = self.n = len(life) // 2
        a, b = life[:n], life[n:2 * n]
        self.witnesses = (Witness(a, b, rows), Witness(b, a, rows))
        self.places = Places(a, b, self.witnesses[0], rows)
        self.memory = memory(tuple(w.normal for w in self.witnesses))

    def tracks(self, live: Hours) -> list[Track]:
        normals = [w.normal for w in self.witnesses]
        residuals = [w.residual(live) for w in self.witnesses]
        known = self.places.familiar(live)
        return [Track(FAULT, normals, residuals, known),
                Track(CHANGED, normals, residuals, np.ones_like(known))]

    def smallest_visible(self) -> np.ndarray:
        """Smallest lasting change per channel, in its own units, that both
        witnesses can claim. Uses healthy data only."""
        return np.max([np.maximum(w.normal.above, -w.normal.below).min(axis=0) * w.sd
                       for w in self.witnesses], axis=0)


class Levels:
    """One frozen definition of where each channel usually is."""

    def __init__(self, life: Hours, rows: int) -> None:
        n = self.n = len(life) // 2
        self.normals = tuple(
            Normal(part, RESOLUTION * np.abs(part).max(axis=0))
            for part in (life.mean[:n], life.mean[n:2 * n]))
        self.memory = memory(self.normals)

    def tracks(self, live: Hours) -> list[Track]:
        return [Track(OPERATION, self.normals, [live.mean] * 2,
                      np.ones(live.mean.shape, dtype=bool))]


# ------------------------------------------------------------------ evidence
class Track:
    """The evidence for one kind of claim: two independent residuals of the
    same hours, and the hours in which they count."""

    def __init__(self, kind, normals, residuals, counts) -> None:
        self.kind, self.normals = kind, normals
        self.gap = np.maximum(normals[0].span, normals[1].span)
        self.windows = normals[0].windows
        d = len(self.gap)
        self.at = [np.flatnonzero(counts[:, j]) for j in range(d)]
        self.sums = [[np.concatenate([[0.0], np.cumsum(r[at, j] - m.centre[j])])
                      for r, m in zip(residuals, normals)]
                     for j, at in enumerate(self.at)]

    def excess(self, j, start, stop, i, sign):
        """Interval mean over its limit; above 1 is outside. The more
        doubtful of the two witnesses decides."""
        return np.minimum(*(
            (s[stop] - s[start]) / (stop - start)
            / (m.above if sign > 0 else m.below)[i, j]
            for s, m in zip(self.sums[j], self.normals)))

    def size(self, length):
        """Limits narrow with length; use the longest not above it."""
        return np.minimum(np.log2(length).astype(int), len(self.windows) - 1)

    def strange(self, n: int) -> np.ndarray:
        """Hours that are outside the limits by themselves."""
        out = np.zeros((n, len(self.at)), dtype=bool)
        for j, at in enumerate(self.at):
            end = np.arange(1, len(at) + 1)
            for sign in (1, -1):
                out[at[self.excess(j, end - 1, end, 0, sign) > 1], j] = True
        return out

    def claim(self, j: int, begin: int) -> tuple | None:
        """First claim on channel j using hours from position `begin` on.

        Both witnesses must put the channel outside its limits on the same
        side; it must happen again a full correlation span later; and
        the average over everything from the first time to the second must be
        outside too. Normal hours in between are evidence against a fault: a
        fault persists, a passing disturbance does not. Causal."""
        best = None
        at = self.at[j]
        first = int(np.searchsorted(at, begin))
        for i, w in enumerate(self.windows):
            end = np.arange(first + w, len(at) + 1)
            if not end.size:
                break
            for sign in (1, -1):
                hit = end[self.excess(j, end - w, end, i, sign) > 1]
                if not hit.size:
                    continue
                again = hit[hit >= hit[0] + w + self.gap[j] - 1]
                take = 1
                while again.size:  # causal order, in growing groups
                    stop, again = again[:take, None], again[take:]
                    start = hit[None, :] - w
                    apart = start <= stop - 2 * w - self.gap[j] + 1
                    length = np.where(apart, stop - start, 1)
                    size = np.where(apart, self.excess(
                        j, stop - length, stop, self.size(length), sign), 0)
                    if (size > 1).any():
                        k = int(np.argmax((size > 1).any(axis=1)))
                        onset = int(at[hit[np.argmax(size[k] > 1)] - w])
                        new = (int(at[stop[k, 0] - 1]), -size[k].max(), sign, int(w), onset)
                        best = new if best is None else min(best, new)
                        break
                    take *= 4
        return best

    def follow(self, onset: int, claimed: int, j: int, sign: int, w: int):
        """Exceedances from the claim on, and the position at which the
        channel has been quiet for as long as it was disturbed."""
        at = self.at[j]
        end = np.arange(max(w, int(np.searchsorted(at, claimed)) + 1), len(at) + 1)
        i = int(np.log2(w))
        out = end[self.excess(j, end - w, end, i, sign) > 1]
        quiet = np.maximum(out - np.searchsorted(at, onset), w + self.gap[j])
        until = np.append(out[1:], len(at) + 1)
        done = np.flatnonzero(out + quiet < until)
        if done.size:
            k = done[0]
            return at[out[:k + 1] - 1], int(at[out[k] + quiet[k] - 1])
        return at[out - 1], None


def episodes(ref: Relations | Levels, live: Hours) -> tuple[list[Episode], np.ndarray]:
    """Every episode of every channel after a reference was frozen, and the
    hours per channel that healthy life cannot explain, whether or not they
    lasted long enough to be claimed."""
    out, strange = [], np.zeros(live.mean.shape, dtype=bool)
    for track in ref.tracks(live):
        if track.kind == OPERATION:  # one odd hour is enough to spoil a scale
            strange |= track.strange(len(live))
        for j in range(live.mean.shape[1]):
            begin: int | None = 0
            while begin is not None and (c := track.claim(j, begin)):
                claimed, size, sign, w, onset = c
                outside, released = track.follow(onset, claimed, j, sign, w)
                finding = Finding(track.kind, j, sign, int(live.index[onset]),
                                  int(live.index[claimed]), w)
                out.append(Episode(finding, claimed, released, onset, outside, -size))
                begin = None if released is None else released + 1
    # Several channels can break at once: the strongest comes first.
    return sorted(out, key=lambda e: (e.claimed, e.finding.kind == CHANGED, -e.size)), strange


def report(seen: list[Episode]) -> list[Episode]:
    """One finding per event. A channel whose change was already under way
    when another channel of the same kind was claimed belongs to that claim,
    and a fault already says that something changed."""
    out: list[Episode] = []
    for e in seen:
        covers = {e.finding.kind, FAULT} if e.finding.kind == CHANGED else {e.finding.kind}
        if not any(g.finding.kind in covers and e.start <= g.claimed for g in out):
            out.append(e)
    return out


class Detector:
    """One asset. Feed hours in order, in any grouping.

    Relations and levels learn separately: an hour at an unusual load is
    suspect as a level, yet it is just what the relations have to learn."""

    def __init__(self, rows_per_hour: int, first_reference_h: int = FIRST_REFERENCE_H,
                 memory_scale: float = 1.0) -> None:
        """memory_scale is for sensitivity audits only."""
        self.watches = [Watch(kind, rows_per_hour, first_reference_h, memory_scale)
                        for kind in (Relations, Levels)]

    @property
    def persistent_faults(self) -> tuple[Finding, ...]:
        """Original claims still blocking a relationship reference change."""
        return tuple(self.watches[0].held.values())

    def step(self, new: Hours) -> list[Finding]:
        return sorted((f for w in self.watches for f in w.step(new)), key=lambda f: f.hour)


class Watch:
    """Judges one definition of normal, and renews it from clean hours."""

    def __init__(self, define: type[Relations] | type[Levels], rows_per_hour: int,
                 first_reference_h: int, memory_scale: float) -> None:
        self.define, self.rows, self.scale = define, rows_per_hour, memory_scale
        self.first = first_reference_h
        self.life: Hours | None = None  # clean hours the next reference may use
        self.live: Hours | None = None  # hours since the current one was frozen
        self.ref: Relations | Levels | None = None
        self.next_at = first_reference_h
        self.held: dict[int, Finding] = {}
        self.told = 0  # positions in `live` already reported on

    def step(self, new: Hours) -> list[Finding]:
        self.life = new[:0] if self.life is None else self.life
        self.live = new if self.live is None else self.live + new
        out: list[Finding] = []
        while True:
            if self.held:
                out.extend(self._check_return())
                if self.told or not len(self.live):
                    return out
                continue
            seen, strange = (episodes(self.ref, self.live) if self.ref and len(self.live)
                             else ([], np.zeros(self.live.mean.shape, dtype=bool)))
            stop, learn, moved = self._refresh_at(seen, strange)
            end = len(self.live) if stop is None else stop + 1
            out += [e.finding for e in report(seen) if self.told <= e.claimed < end]
            self.told = end
            if stop is None:
                return out
            if moved and self.define is Relations:
                # The old rule would train on these faults. Keep the original
                # witnesses and discard the suspect rows, including this hour.
                for e in seen:
                    if e.claimed < end and e.finding.kind == FAULT and (
                            e.released is None or e.released >= stop):
                        self.held.setdefault(e.finding.channel, e.finding)
                self.live = self.live[end:]
                self.told = 0
                continue
            clean = self.live[:end][learn]
            self.life = clean if moved else self.life + clean
            self.live = self.live[end:]
            self.told = 0
            self.ref = self._define()
            self.next_at = 2 * len(self.life)

    def _check_return(self) -> list[Finding]:
        """Check one reference-length block without learning any of it.

        A return needs at least as much familiar evidence as the original
        claim. Both witnesses must accept the mean. Silence in an unknown
        place cannot clear a fault. Never retain a growing fault history.
        """
        length = len(self.life)
        block = self.live[:length]
        seen, _ = episodes(self.ref, block)
        faults = [e for e in seen if e.finding.kind == FAULT]
        fresh = [e for e in faults if e.finding.channel not in self.held]
        out = [e.finding for e in report(fresh) if e.claimed >= self.told]
        self.told = len(block)
        if len(block) < length:
            return out

        active = {e.finding.channel for e in faults}
        track = self.ref.tracks(block)[0]
        for j, f in list(self.held.items()):
            n = len(track.at[j])
            if j in active or n < 2 * f.window + track.gap[j] - 1:
                continue
            i = track.size(n)
            if all(m.below[i, j] <= s[-1] / n <= m.above[i, j]
                   for m, s in zip(track.normals, track.sums[j])):
                del self.held[j]
        for e in faults:
            self.held.setdefault(e.finding.channel, e.finding)
        self.live = self.live[length:]
        self.told = 0
        return out

    def _define(self) -> Relations | Levels:
        """A new reference from as much recent life as is worth remembering."""
        self.life = self.life[len(self.life) % 2:]
        ref = self.define(self.life, self.rows)
        keep = max(self.first, int(self.scale * ref.memory / 2) * 2)
        if keep >= len(self.life):
            return ref
        self.life = self.life[-keep:]
        return self.define(self.life, self.rows)

    def _refresh_at(self, seen: list[Episode],
                    strange: np.ndarray) -> tuple[int | None, np.ndarray, bool]:
        """Position after which to build the next reference, which live hours
        it may learn, and whether normal has moved, so that the life before
        them no longer counts. Only what was known at that moment counts."""
        n, d = strange.shape
        at = np.arange(n)
        if not n:
            return None, at, False
        # When each hour is first known to be suspect, per channel.
        known = np.where(strange, at[:, None], n)
        busy = np.zeros((n, d), dtype=bool)
        # Hours outside the limits, by themselves or as part of a window. Quiet
        # hours inside an episode are suspect, but they do not argue for a new normal.
        outside = np.zeros((n, d), dtype=int)
        for e in seen:
            if e.finding.kind == CHANGED:
                continue  # an unknown place stays unknown until it is learned
            j = e.finding.channel
            busy[e.claimed:n if e.released is None else e.released + 1, j] = True
            # An hour is suspect once an exceedance follows it.
            span = at[e.start:e.outside[-1] + 1]
            known[span, j] = np.minimum(
                known[span, j], e.outside[np.searchsorted(e.outside, span)])
            outside[e.outside, j] += np.minimum(
                e.finding.window, np.diff(e.outside, prepend=e.start - 1))
        outside = np.maximum(outside.cumsum(0), strange.cumsum(0))
        # At parity, levels restart and relationships enter a hold.
        life = 2 * self.ref.n if self.ref else n + 1
        normal = outside >= life
        since = np.where(normal.any(axis=0), normal.argmax(axis=0), n)
        # The set of accepted channels changes at most d times.
        edges = np.unique(np.append(since[since < n], [0, n]))
        for lo, hi in zip(edges[:-1], edges[1:]):
            moved = since <= lo
            if self.define is Relations and moved.any():
                # A second, weaker fault must not postpone protection of
                # the first. Neither channel can enter the reference.
                return int(lo), at[:0], True
            first = np.min(known[:, ~moved], axis=1, initial=n)
            clean = at + 1 - np.bincount(first, minlength=n + 1)[:n].cumsum()
            idle = ~busy[:, ~moved].any(axis=1)
            begin = 0
            enough = len(self.life) + clean >= self.next_at
            if moved.any():  # old and new life together would excuse anything between
                begin = int(np.argmax((known[:, moved] < n).any(axis=1)))
                enough = clean - (at[begin] - np.count_nonzero(first[:begin] < n)) >= life
            ready = np.flatnonzero((idle & enough)[lo:hi])
            if ready.size:
                stop = int(lo + ready[0])
                learn = np.flatnonzero(first[:stop + 1] > stop)
                return stop, learn[learn >= begin], bool(moved.any())
        return None, at, False
