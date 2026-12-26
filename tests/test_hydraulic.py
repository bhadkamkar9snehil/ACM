"""A phase change can leave a cycle mean unchanged (#91)."""

import numpy as np

from evidence.hydraulic import contrast


def test_cycle_contrast_counts_recovery_as_change_only():
    x = np.tile([1.0, -1.0], (8, 1))[:, :, None]
    x[3:5] *= -1
    profile = np.zeros((8, 5))
    profile[3:5, 2] = 1
    result = contrast(x, profile)
    assert result["mean_change"] == result["mean_worse"] == 0.5
    assert result["aligned_change"] == 1
    assert result["aligned_worse"] == 1
    assert result["aligned_top"] == [3]
    # A future change cannot reduce the earlier transition's score.
    assert contrast(x[:5], profile[:5])["aligned_top"] == [3]


def test_leakage_probe_holds_out_entire_setting():
    from evidence.hydraulic import leakage_probe

    profile = np.zeros((6, 5))
    profile[:, 0] = [3, 3, 20, 20, 100, 100]
    profile[:, 2] = [0, 1, 0, 1, 0, 1]
    x = np.array([0, 1, 0, 1, 1, 0], dtype=float)[:, None, None]
    fold = leakage_probe(x, profile)["100"]
    assert fold["aligned"] == fold["mean"] == {"tp": 0, "fp": 1}
