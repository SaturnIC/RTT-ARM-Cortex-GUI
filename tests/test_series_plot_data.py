import numpy as np
import pytest

from libs.plot.series_plot_data import (
    downsample_samples,
    downsample_visible_samples,
)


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


def test_visible_interval_zooms_to_raw_detail():
    times = np.arange(200, dtype=float)
    values = times.copy()
    sampled_times, sampled_values = downsample_visible_samples(
        times, values, x_min=50, x_max=75, max_points=30,
    )
    np.testing.assert_array_equal(sampled_times, np.arange(50, 76, dtype=float))
    np.testing.assert_array_equal(sampled_values, np.arange(50, 76, dtype=float))


def test_zoomed_out_detail_preserves_extrema():
    times = np.arange(1_000, dtype=float)
    values = np.zeros(1_000)
    values[377] = 50.0
    values[378] = -50.0

    sampled_times, sampled_values = downsample_visible_samples(
        times, values, max_points=20,
    )

    assert len(sampled_times) <= 20
    assert 50.0 in sampled_values
    assert -50.0 in sampled_values
    # Rendered points are original samples, not interpolated synthetic values.
    assert all(values[int(time)] == value for time, value in zip(sampled_times, sampled_values))
