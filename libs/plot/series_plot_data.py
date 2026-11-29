"""Pure plotting-data preparation shared by GUI and tests."""

import numpy as np


def downsample_samples(times, values, max_points=2_000):
    """Limit plot points without generating artificial values."""
    if len(times) != len(values):
        raise ValueError('times and values must have the same length')
    if len(times) <= max_points:
        return np.asarray(times), np.asarray(values)

    indices = np.linspace(0, len(times) - 1, max_points, dtype=int)
    return np.asarray(times)[indices], np.asarray(values)[indices]
