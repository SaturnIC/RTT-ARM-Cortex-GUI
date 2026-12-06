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


def downsample_visible_samples(times, values, x_min=None, x_max=None,
                               max_points=2_000):
    """Render a visible interval with at most one min/max pair per bucket.

    When zoomed in, every raw sample in the interval is returned. When zoomed
    out, neighboring samples are represented by their actual minimum and
    maximum points so brief spikes remain visible.
    """
    if len(times) != len(values):
        raise ValueError('times and values must have the same length')
    if max_points < 2:
        raise ValueError('max_points must be at least 2')

    times_array = np.asarray(times)
    values_array = np.asarray(values)
    if len(times_array) == 0:
        return times_array, values_array

    if x_min is not None and x_max is not None:
        visible = (times_array >= x_min) & (times_array <= x_max)
        times_array = times_array[visible]
        values_array = values_array[visible]
    if len(times_array) <= max_points:
        return times_array, values_array

    bucket_count = max_points // 2
    boundaries = np.linspace(0, len(times_array), bucket_count + 1, dtype=int)
    selected_indices = []
    for start, stop in zip(boundaries[:-1], boundaries[1:]):
        if start >= stop:
            continue
        bucket_values = values_array[start:stop]
        minimum_index = start + int(np.argmin(bucket_values))
        maximum_index = start + int(np.argmax(bucket_values))
        if minimum_index == maximum_index:
            selected_indices.append(minimum_index)
        else:
            selected_indices.extend(sorted((minimum_index, maximum_index)))

    indices = np.asarray(selected_indices, dtype=int)
    return times_array[indices], values_array[indices]
