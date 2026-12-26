"""Peer-conditioned residuals (#146). No target participates in its own context."""

import numpy as np

from scoring.surprise import ConditionalSurpriseScorer, PIT_GRID_K


def _profile(pred, error):
    # Cube-root histogram order for a one-dimensional conditional estimate.
    # Equal-population bins spend resolution where operation recurs.
    bins = round(np.cbrt(len(pred)))
    order = np.argsort(pred, kind="stable")
    cuts = np.unique(pred[order[np.arange(1, bins) * len(pred) // bins]])
    pieces = np.split(order, np.searchsorted(pred[order], cuts))
    knots = []
    for rows in pieces:
        if not len(rows):
            continue
        center = np.median(error[rows])
        scale = 1.4826 * np.median(np.abs(error[rows] - center))
        if scale > 0:
            knots.append((np.median(pred[rows]), center, scale))
    if len(knots) < 2:
        return None
    return np.array(knots).T


def _adjust(pred, profile):
    x, center, scale = profile
    # Global expectation outside observed support. Never extrapolate a correction.
    return (np.interp(pred, x, center, left=0, right=0),
            np.interp(pred, x, scale, left=1, right=1))


class ContextScorer(ConditionalSurpriseScorer):
    """Use a local bias and spread only where they improve forward log loss."""

    def fit(self, frame):
        super().fit(frame)
        self.profiles = {}
        # Select on the fit partition only. The bank's calibration stays untouched.
        split = len(frame) // 2
        try:
            pilot = ConditionalSurpriseScorer().fit(frame.head(split))
        except ValueError:
            return self
        if pilot.channels != self.channels:
            return self
        p, e = self._coordinates(pilot, frame)
        pred, error = self._coordinates(self, frame)
        for j in range(len(self.channels)):
            trial = _profile(p[:split, j], e[:split, j])
            if trial is None:
                continue
            c, s = _adjust(p[split:, j], trial)
            raw = e[split:, j]
            # Laplace log loss in units of the robust standard deviation.
            cost = np.log(s) + np.sqrt(2) * np.abs((raw - c) / s)
            if cost.mean() < np.sqrt(2) * np.abs(raw).mean():
                profile = _profile(pred[:, j], error[:, j])
                if profile is not None:
                    self.profiles[j] = profile
        if self.profiles:
            corrected = self._residual_z(frame) * self.resid_scales
            self.resid_grids = np.quantile(corrected, np.linspace(0, 1, PIT_GRID_K), axis=0).T
        return self

    @staticmethod
    def _coordinates(model, frame):
        z = np.nan_to_num(model._standardize(model._aligned_matrix(frame)), nan=0.0)
        pred = z @ model.betas.T
        return pred, (z - pred) / model.resid_scales

    def _residual_z(self, frame):
        pred, error = self._coordinates(self, frame)
        for j, profile in self.profiles.items():
            c, s = _adjust(pred[:, j], profile)
            error[:, j] = (error[:, j] - c) / s
        return error

    def pit(self, frame):
        return self._pit_from_residuals(self._residual_z(frame) * self.resid_scales)
