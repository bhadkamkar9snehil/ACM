"""Change detector: two independent witnesses, familiar places, recurring evidence.

The one law: nothing used to judge an hour may be computed from that hour,
from anything after it, or from an hour still under suspicion. The first two parts hold by
construction: a `Reference` is frozen when built, and `judge` is a pure
function of a Reference and the hours that came after it. The third is not
built yet: when life doubles, the next Reference also learns hours that were
part of a finding (step 5 of the plan). Until then this is a bench method.

An asset is reduced to hourly statistics (mean and within-hour covariance).
Everything here is linear in the channels, so nothing is lost by that, and
cost and memory do not depend on the sampling rate.

Design and measurements: docs/acm-solution-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import lgamma, pi, sqrt

import numpy as np

from constants import ALPHA_PER_ASSET_YEAR

HOURS_PER_YEAR = 365.25 * 24
FIRST_REFERENCE_H = 24
"""A day: the shortest life in which a daily cycle can be seen once."""
REFERENCE_CAP_H = 1024
"""Hours one reference covers. A memory limit; it also bounds how old the
definition of normal can be (about 43 days)."""
RIDGE_GRID = 10.0 ** np.arange(-7, 2)

FAULT, CHANGED = "fault", "changed"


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

    def __len__(self) -> int:
        return len(self.index)

    def __getitem__(self, at) -> Hours:
        return Hours(self.index[at], self.mean[at], self.cov[at])

    def __add__(self, other: Hours) -> Hours:
        return Hours(*(np.concatenate([getattr(self, f), getattr(other, f)])
                       for f in ("index", "mean", "cov")))


@dataclass(frozen=True)
class Finding:
    hour: int
    channel: int
    kind: str
    sign: int
    window: int  # hours averaged in each exceedance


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
    v, target = np.where(ok, nu, 1.0), np.log(p)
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
        self.sd = np.where(sd > 0, sd, 1.0)
        gram = gram / self.sd / self.sd[:, None]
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

        r = self.residual(check)
        self.span = correlation_span(r)
        self.centre = r.mean(axis=0)
        s = r.std(axis=0, ddof=1)
        self.live = s > 1e-9
        self.scale = np.where(self.live, s, np.inf)
        kurtosis = np.maximum(3, (((r - self.centre) / self.scale) ** 4).mean(axis=0))
        self.neff = len(r) / self.span
        # Serial dependence and heavy tails both cost degrees of freedom.
        self.dof = 2 * self.neff / (kurtosis - 1) - 1
        self.low, self.high = r.min(axis=0), r.max(axis=0)

    def residual(self, h: Hours) -> np.ndarray:
        return (h.mean - self.mean) / self.sd @ self.weights

    def leverage(self, h: Hours) -> np.ndarray:
        z = (h.mean - self.mean) / self.sd
        out = np.einsum("hk,jkl,hl->hj", z, self.reach, z, optimize=True)
        return out + np.einsum("hkl,jkl->hj", h.cov / self.sd / self.sd[:, None],
                               self.reach, optimize=True)

    def limits(self, windows: np.ndarray, cost: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Lowest and highest window mean that healthy life explains, when a
        two-sided test may be wrong with probability 1/cost. Each is
        (windows, channels)."""
        k = np.maximum(windows[:, None] / self.span, 1)
        t = t_quantile(0.5 / cost[:, None], self.dof)
        reach = np.where(self.live, t, np.inf) * np.where(self.live, self.scale, 1.0) \
            * np.sqrt(1 / k + 1 / self.neff)
        return (np.minimum(self.low, self.centre - reach),
                np.maximum(self.high, self.centre + reach))


class Places:
    """Where the asset has operated. Channel j's place is computed without
    channel j, so a channel cannot make its own fault look unfamiliar."""

    def __init__(self, learn: Hours, check: Hours, w: Witness, rows: int) -> None:
        self.w = w
        d = len(w.sd)
        z = (learn.mean - w.mean) / w.sd
        gram = learn.cov.mean(axis=0) / w.sd / w.sd[:, None] + z.T @ z / len(z)
        value, axis = np.linalg.eigh(gram)
        # Directions several channels share, above the noise edge.
        axis = axis[:, value > (1 + sqrt(d / (len(learn) * rows))) ** 2]
        self.axes = [np.where(np.arange(d)[:, None] == j, 0, axis) for j in range(d)]
        self.seen = [z @ a for a in self.axes]
        self.radius = self._distance(check).max(axis=0)
        self.lever = w.leverage(check).max(axis=0)

    def _distance(self, h: Hours) -> np.ndarray:
        z = (h.mean - self.w.mean) / self.w.sd
        out = np.empty(z.shape)
        for j, (a, seen) in enumerate(zip(self.axes, self.seen)):
            c = z @ a
            sq = (c * c).sum(1)[:, None] + (seen * seen).sum(1) - 2 * c @ seen.T
            out[:, j] = np.sqrt(np.clip(sq.min(axis=1), 0, None))
        return out

    def familiar(self, h: Hours) -> np.ndarray:
        return (self._distance(h) <= self.radius) & (self.w.leverage(h) <= self.lever)


class Reference:
    """One frozen definition of normal, from an even number of clean hours."""

    def __init__(self, life: Hours, rows: int) -> None:
        n = self.n = len(life) // 2
        a, b = life[:n], life[n:2 * n]
        self.witnesses = (Witness(a, b, rows), Witness(b, a, rows))
        self.places = Places(a, b, self.witnesses[0], rows)
        d = life.mean.shape[1]
        self.gap = np.maximum(self.witnesses[0].span, self.witnesses[1].span)
        self.windows = 2 ** np.arange(int(np.log2(max(1, n // 2))) + 1)
        # One year of the budget covers every hour, channel and window length;
        # 1/(i(i+1)) over window lengths sums to one.
        i = np.arange(1, len(self.windows) + 1)
        cost = HOURS_PER_YEAR * d * i * (i + 1) / ALPHA_PER_ASSET_YEAR
        # Per witness: (lowest, highest), each (windows, channels).
        self.limits = [m.limits(self.windows, cost) for m in self.witnesses]

    def smallest_visible(self) -> np.ndarray:
        """Smallest lasting change per channel, in its own units, that both
        witnesses can claim. Uses healthy data only."""
        return np.max([np.maximum(hi - m.centre, m.centre - lo).min(axis=0) * m.sd
                       for m, (lo, hi) in zip(self.witnesses, self.limits)], axis=0)


def judge(ref: Reference, live: Hours, familiar: np.ndarray, kind: str) -> Finding | None:
    """First finding in `live`, using only the hours marked familiar.

    Both witnesses must put the same channel outside its limits on the same
    side; it must happen again a full correlation span later; and the average
    over everything from the first time to the second must be outside too.
    Normal hours in between are evidence against a fault: a fault persists, a
    passing disturbance does not. Causal: a finding at hour h does not depend
    on anything after h."""
    if not len(live):
        return None
    r = [m.residual(live) for m in ref.witnesses]
    best = None
    for j in range(len(ref.gap)):
        at = np.flatnonzero(familiar[:, j])
        sums = [np.concatenate([[0.0], np.cumsum(q[at, j])]) for q in r]

        def excess(start, stop, i, sign):
            """Interval mean over its limit; above 1 is outside. The more
            doubtful of the two witnesses decides."""
            return np.minimum(*(
                ((s[stop] - s[start]) / (stop - start) - m.centre[j])
                / (lim[(1 + sign) // 2][i, j] - m.centre[j])
                for s, m, lim in zip(sums, ref.witnesses, ref.limits)))

        for i, w in enumerate(ref.windows):
            if len(at) < w:
                break
            end = np.arange(w, len(at) + 1)
            for sign in (1, -1):
                hit = end[excess(end - w, end, i, sign) > 1]
                if not hit.size:
                    continue
                again = hit[hit >= hit[0] + w + ref.gap[j] - 1]
                take = 1
                while again.size:  # causal order, in growing groups
                    stop, again = again[:take, None], again[take:]
                    start = hit[None, :] - w
                    apart = start <= stop - 2 * w - ref.gap[j] + 1
                    length = np.where(apart, stop - start, 1)
                    # Limits narrow with length; use the longest not above it.
                    size = np.minimum(np.log2(length).astype(int), len(ref.windows) - 1)
                    size = np.where(apart, excess(stop - length, stop, size, sign), 0).max(axis=1)
                    if (size > 1).any():
                        k = int(np.argmax(size > 1))
                        # Several channels can break at once: name the strongest.
                        claim = (int(at[stop[k, 0] - 1]), -size[k], j, sign, int(w))
                        best = claim if best is None else min(best, claim)
                        break
                    take *= 4
    if best is None:
        return None
    h, _, j, sign, w = best
    return Finding(int(live.index[h]), j, kind, sign, w)


class Detector:
    """One asset. Feed hours in order, in any grouping."""

    def __init__(self, rows_per_hour: int, first_reference_h: int = FIRST_REFERENCE_H,
                 reference_cap_h: int = REFERENCE_CAP_H) -> None:
        self.rows, self.cap = rows_per_hour, reference_cap_h
        self.life: Hours | None = None  # clean hours the next reference may use
        self.live: Hours | None = None  # hours since the current one was frozen
        self.ref: Reference | None = None
        self.next_at = first_reference_h
        self.said: set[str] = set()

    def step(self, new: Hours) -> list[Finding]:
        found: list[Finding] = []
        self.life = new[:0] if self.life is None else self.life
        self.live = new[:0] if self.live is None else self.live
        while len(new):
            room = self.next_at - len(self.life) - len(self.live)
            part, new = new[:room], new[room:]
            self.live = self.live + part
            if self.ref is not None:
                found += self._judge()
            if len(self.life) + len(self.live) >= self.next_at:
                self._freeze()
        return sorted(found, key=lambda f: f.hour)

    def _judge(self) -> list[Finding]:
        out = []
        known = self.ref.places.familiar(self.live)
        for kind, use in ((FAULT, known), (CHANGED, np.ones_like(known))):
            if kind not in self.said:
                f = judge(self.ref, self.live, use, kind)
                if f:
                    self.said.add(kind)
                    out.append(f)
        return out

    def _freeze(self) -> None:
        self.life = (self.life + self.live)[-self.cap:]
        self.live = self.life[:0]
        self.ref = Reference(self.life, self.rows)
        self.next_at = 2 * len(self.life)
        self.said = set()
