"""Tests for the bottom-edge timeline band.

The overlay is driven only by the capture dates resolved in the checking stage, so these
tests feed plain datetimes and check the geometry, the label layout, and the compositing.
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from face_movie.generate_video.timeline import TimelineOverlay, hex_to_rgb
from face_movie.pydantic_models.pydantic_models import TimelineConfig


def test_hex_to_rgb_accepts_short_and_long_forms():
    assert hex_to_rgb("#101418") == (16.0, 20.0, 24.0)
    assert hex_to_rgb("#abc") == (170.0, 187.0, 204.0)


def test_positions_are_proportional_to_real_time_across_empty_years():
    """Two photos three years apart must sit three year-widths apart, not one step apart."""
    dates = [datetime(2000, 6, 1), datetime(2003, 6, 1)]
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, dates)

    assert overlay.axis_start == datetime(2000, 1, 1)
    assert overlay.span_years == 4
    assert overlay.span_end == datetime(2004, 1, 1)

    xs = overlay.positions()
    unit_w = overlay.axis_w / overlay.span_years
    assert xs[1] - xs[0] == pytest.approx(3 * unit_w, abs=1.0)
    # The axis ends at the end of 2003, so the last photo is not at the far right edge.
    assert xs[1] < overlay.axis_x1
    assert xs[0] > overlay.axis_x0


def test_year_boundaries_are_equidistant_even_without_photos():
    dates = [datetime(2005, 1, 1), datetime(2006, 1, 1), datetime(2010, 1, 1)]
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, dates)
    xs = overlay.positions()

    # 2005->2006 is one year, 2006->2010 is four; the ratio must be exact.
    assert xs[2] - xs[1] == pytest.approx(4 * (xs[1] - xs[0]), abs=1.0)


def test_single_calendar_year_span_switches_to_month_labels():
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, [datetime(2009, 2, 3), datetime(2009, 11, 4)])

    assert overlay.major_unit == "month"
    assert overlay.major_count == 12
    assert overlay._label_texts()[0] == "Jan"
    # Feb 3 and Nov 4 land on the month scale, spaced by real elapsed days.
    xs = overlay.positions()
    days = (datetime(2009, 11, 4) - datetime(2009, 2, 3)).days
    assert xs[1] - xs[0] == pytest.approx(days / 365.0 * overlay.axis_w, abs=1.0)


def test_photos_on_the_same_day_share_one_position():
    dates = [datetime(2011, 7, 15), datetime(2011, 7, 15), datetime(2011, 7, 15, 1, 0)]
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, dates)
    xs = overlay.positions()

    assert xs[0] == xs[1]
    assert xs[2] > xs[1]


def test_labels_never_overlap_or_get_clipped_on_a_narrow_frame():
    """49 years on 640x360 forces a coarse step; the printed labels must still fit."""
    overlay = TimelineOverlay(TimelineConfig(), 640, 360, [datetime(1978, 1, 1), datetime(2026, 12, 31)])

    assert overlay.label_step > 1
    placed = overlay.labels
    assert len(placed) >= 2

    for index, (x, text) in enumerate(placed):
        width = overlay._text_width(text)
        assert x >= overlay.axis_x0, f"'{text}' starts left of the axis"
        assert x + width <= overlay.axis_x1, f"'{text}' is cut off at the right edge"
        if index:
            prev_x, prev_text = placed[index - 1]
            prev_width = overlay._text_width(prev_text)
            assert x >= prev_x + prev_width, f"'{prev_text}' and '{text}' overlap"


def test_tick_mode_and_marker_toggles_change_the_static_layer():
    dates = [datetime(2005, 3, 1), datetime(2015, 12, 30)]

    minimal = TimelineOverlay(TimelineConfig(style="minimal"), 1280, 720, dates)
    assert minimal.tick_subdivisions == 0
    assert minimal.photo_tick_count == 0

    with_ticks = TimelineOverlay(TimelineConfig(style="minimal_ticks", show_marker=False), 1280, 720, dates)
    assert with_ticks.tick_subdivisions == 0
    assert with_ticks.photo_tick_count == len(dates)
    assert not np.array_equal(minimal.static_alpha, with_ticks.static_alpha)


def test_apply_paints_progress_and_marker_without_touching_the_rest_of_the_frame():
    frame = np.full((720, 1280, 3), 40, dtype=np.uint8)
    snapshot = frame.copy()
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, [datetime(2005, 3, 14), datetime(2015, 12, 31)])
    overlay.apply(frame, overlay.positions()[0])

    # Everything above the band is untouched.
    assert np.array_equal(frame[: overlay.band_y0], snapshot[: overlay.band_y0])

    # Frames in this pipeline are RGB, so the configured colour appears in RGB order.
    progress_rgb = tuple(int(round(c)) for c in hex_to_rgb("#ffffff"))
    marker_rgb = tuple(int(round(c)) for c in hex_to_rgb("#ffffff"))
    band = frame[overlay.band_y0: overlay.band_y0 + overlay.band_h, overlay.band_x0: overlay.band_x0 + overlay.band_w]
    assert np.any(np.all(band == np.array(progress_rgb), axis=2)), "expected the progress bar"
    assert np.any(np.all(band == np.array(marker_rgb), axis=2)), "expected the marker"

    # The progress bar only covers the axis up to the current photo, not the whole axis.
    axis_row = band[overlay.axis_top: overlay.axis_top + overlay.axis_t]
    progress_mask = np.all(axis_row == np.array(progress_rgb), axis=2)
    assert progress_mask.any()
    assert progress_mask[:, overlay.axis_x0: overlay.axis_x1].sum() < overlay.axis_w


def test_apply_does_not_corrupt_a_shared_frame_array():
    """'create_face_movie' reuses its cached frames, so the overlay must only touch the band ROI."""
    frame = np.full((720, 1280, 3), 200, dtype=np.uint8)
    overlay = TimelineOverlay(TimelineConfig(), 1280, 720, [datetime(2005, 3, 14), datetime(2015, 12, 31)])
    overlay.apply(frame, overlay.positions()[1])

    outside = np.concatenate([frame[: overlay.band_y0], frame[overlay.band_y0 + overlay.band_h:]])
    assert np.all(outside == 200)


def test_style_switch_adds_photo_density_ticks_only_in_minimal_ticks_mode():
    dates = [datetime(2005, 3, 14), datetime(2008, 7, 1), datetime(2012, 11, 20), datetime(2015, 12, 31)]

    minimal = TimelineOverlay(TimelineConfig(style="minimal"), 1280, 720, dates)
    with_ticks = TimelineOverlay(TimelineConfig(style="minimal_ticks"), 1280, 720, dates)

    assert minimal.photo_tick_count == 0
    assert with_ticks.photo_tick_count == len(dates)
    assert not np.array_equal(minimal.static_alpha, with_ticks.static_alpha)


def test_first_and_last_photo_years_are_always_labeled():
    overlay = TimelineOverlay(TimelineConfig(style="minimal"), 1280, 720, [datetime(1981, 4, 12), datetime(2026, 9, 3)])
    texts = [text for _, text in overlay.labels]

    assert texts[0] == "1981"
    assert texts[-1] == "2026"


def test_year_labels_are_evenly_distributed_between_first_and_last():
    """Printed years must start at the first photo year, end at the last, and have near-equal gaps."""
    dates = [datetime(1985, 4, 1), datetime(2026, 12, 4)]
    overlay = TimelineOverlay(TimelineConfig(style="minimal"), 1200, 1600, dates)
    years = [int(text) for _, text in overlay.labels]

    assert years[0] == 1985
    assert years[-1] == 2026
    assert len(years) >= 5
    gaps = [b - a for a, b in zip(years, years[1:])]
    assert max(gaps) - min(gaps) <= 1, f"expected evenly distributed gaps, got {gaps} for {years}"


def test_translucent_backdrop_rectangle_covers_band():
    overlay = TimelineOverlay(TimelineConfig(style="minimal"), 1280, 720, [datetime(2005, 3, 14), datetime(2015, 12, 31)])

    # Top and bottom center rows share the translucent light-grey backdrop opacity.
    assert overlay.static_alpha[0, overlay.band_w // 2] == pytest.approx(overlay.config.background_opacity, abs=1e-3)
    assert overlay.static_alpha[-1, overlay.band_w // 2] == pytest.approx(overlay.config.background_opacity, abs=1e-3)


def test_timeline_config_rejects_invalid_style():
    with pytest.raises(ValueError):
        TimelineConfig(style="retro")  # type: ignore[arg-type]


def test_timeline_config_rejects_invalid_hex_colors():
    with pytest.raises(ValueError):
        TimelineConfig(axis_color="grey")
    with pytest.raises(ValueError):
        TimelineConfig(progress_color="#12g45z")
    assert TimelineConfig(label_color="#FFF").label_color == "#ffffff"
