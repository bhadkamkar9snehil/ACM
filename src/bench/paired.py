"""Research detector for sustained signed changes in complete hourly blocks.

Train on one half, calibrate on the other, then swap. Both predictors must
see the same channel leave the reference range in the same direction.
Each model excludes the target and its square. A change is unclassified.
Block exchangeability is a hypothesis, not a guarantee on plant data.
"""
from math import comb

import numpy as np

from constants import ALPHA_PER_ASSET_YEAR


def _scale(x):
    sd = x.std(axis=0)
    return x.mean(axis=0), np.where(sd > 0, sd, 1.0)


def _basis(z):
    return np.stack((z, z * z), axis=2).reshape(len(z), -1)


def _span(blocks):
    """Initial positive autocorrelation pairs, in hours, per channel."""
    z = blocks - blocks.mean(axis=0)
    # Zero padding prevents wraparound from the end to the beginning.
    spectrum = np.fft.rfft(z, 2 * len(z), axis=0)
    ac = np.fft.irfft(abs(spectrum)**2, axis=0)[:len(z)]
    pairs = ac[:len(ac) - 1:2] + ac[1::2]
    total = np.where(np.logical_and.accumulate(pairs > 0, axis=0), pairs, 0).sum(0)
    span = np.divide(2 * total, ac[0], out=np.ones_like(total), where=ac[0] > 0) - 1
    return np.maximum(1, np.ceil(span)).astype(int)


class _Relation:
    def __init__(self, fit, reference, n):
        self.mean, self.sd = _scale(fit)
        y = _basis((fit - self.mean) / self.sd)
        self.center = y.mean(axis=0)
        y -= self.center
        # One pseudo-observation per direction regularizes duplicate channels.
        p = np.linalg.inv(y.T @ y + np.eye(y.shape[1]))
        groups = np.arange(y.shape[1]).reshape(-1, 2)
        diagonal = p[groups[:, :, None], groups[:, None, :]]
        w = p[:, groups].transpose(1, 0, 2) @ np.linalg.inv(diagonal)
        self.weights = w[:, :, 0].T
        self.weights[groups, np.arange(len(groups))[:, None]] = (1., 0.)
        residual = self.residual(reference)
        self.span = _span(np.median(residual.reshape(n, -1, fit.shape[1]), axis=1))
        self.low, self.high = residual.min(0), residual.max(0)

    def residual(self, x):
        return (_basis((x - self.mean) / self.sd) - self.center) @ self.weights

    def direction(self, block):
        middle = np.median(self.residual(block), axis=0)
        return (middle > self.high).astype(int) - (middle < self.low).astype(int)


class PairedReference:
    """A fixed comparison for one epoch. Input shape is hours x rows x channels."""

    def __init__(self, history):
        n, rows, d = history.shape
        if n < 2 or n % 2 or not np.isfinite(history).all():
            raise ValueError("need two equal, finite reference halves")
        self.n = n // 2
        a, b = history.reshape(2, self.n * rows, d)
        self.first = _Relation(a, b, self.n)
        self.second = _Relation(b, a, self.n)
        self.span = np.maximum(self.first.span, self.second.span)
        # Shared directions above the noise edge, as in online.py.
        self.mean, sd = _scale(a)
        z = (a - self.mean) / sd
        values, axes = np.linalg.eigh(z.T @ z / len(a))
        self.projection = axes[:, values > (1 + np.sqrt(d / len(a)))**2] / sd[:, None]
        coords = (history.mean(1) - self.mean) @ self.projection
        self.seen = coords[:self.n]
        self.radius = max(self._distance(c) for c in coords[self.n:])
        self.run = np.zeros(d, dtype=int)
        self.latched = False

    def _distance(self, coord):
        return np.linalg.norm(self.seen - coord, axis=1).min()

    def update(self, block):
        """Use effective counts as a discount, never as proof of independence."""
        if self.latched:
            return None
        coord = (block.mean(0) - self.mean) @ self.projection
        if not np.isfinite(block).all() or self._distance(coord) > self.radius:
            self.run.fill(0)
            return None
        sign = self.first.direction(block)
        sign[sign != self.second.direction(block)] = 0
        self.run = np.where(sign == np.sign(self.run), self.run + sign, sign)
        j = int(np.argmax(abs(self.run) // self.span))
        k = abs(int(self.run[j])) // int(self.span[j])
        # Under exchangeability, all k block medians exceeding all n reference
        # medians in one direction has probability <= 1 / choose(n+k,k).
        # Spending 1/(k*(k+1)) over k sums to one. No independence assumed
        # between the two fits. Charge each direction, channel and hour.
        cost = 365.25 * 24 * 2 * len(sign) * k * (k + 1)
        if k and comb(self.n // int(self.span[j]) + k, k) * ALPHA_PER_ASSET_YEAR >= cost:
            self.latched = True
            return j
        return None
