import numpy as np
import pytest

from libs.plot.series_plot_data import downsample_samples


def test_small_series_are_unchanged():
    times, values = downsample_samples([0.0, 1.0], [10.0, 20.0], max_points=4)
    np.testing.assert_array_equal(times, [0.0, 1.0])
    np.testing.assert_array_equal(values, [10.0, 20.0])


def test_large_series_keep_original_endpoints_without_interpolation():
    times = list(range(100))
    values = [value * 2 for value in times]

    sampled_times, sampled_values = downsample_samples(times, values, max_points=10)

    assert len(sampled_times) == 10
    assert (sampled_times[0], sampled_times[-1]) == (0, 99)
    # Every rendered point is an original sample rather than an interpolated value.
    assert all(values[time] == value for time, value in zip(sampled_times, sampled_values))


def test_mismatched_series_are_rejected():
    with pytest.raises(ValueError):
        downsample_samples([0.0], [], max_points=1)
