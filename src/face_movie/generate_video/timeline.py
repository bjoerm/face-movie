"""Timeline band rendered along the bottom edge of the video.

The overlay is driven exclusively by the capture dates already resolved in the checking stage
(`ImageRefined.creation_date`), so no EXIF parsing and no database query happens here.
"""

from __future__ import annotations

import calendar
import math
from datetime import datetime

import cv2
import numpy as np

from face_movie.pydantic_models.pydantic_models import TimelineConfig

# Label steps are snapped to these ladders so the printed values land on round numbers
# (2000, 2005, 2010, ... for years; Jan, Apr, Jul, Oct for months).
_YEAR_LABEL_STEPS: tuple[int, ...] = (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000)
_MONTH_LABEL_STEPS: tuple[int, ...] = (1, 2, 3, 4, 6, 12)


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    """Convert an HTML hex colour ('#aabbcc' or '#abc') into an RGB float triple in 0..255."""
    body = value.lstrip("#")
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    return tuple(int(body[i : i + 2], 16) for i in (0, 2, 4))


class TimelineOverlay:
    """
    Pre-renders the static timeline band once per video and composites it onto every frame.

    The axis always spans whole calendar years, from 1 January of the oldest photo's year to
    1 January after the youngest photo's year, so empty years cost exactly the same width as
    filled ones and the photo positions are pure date arithmetic.
    """

    def __init__(self, config: TimelineConfig, frame_width: int, frame_height: int, capture_dates: list[datetime]) -> None:
        if not capture_dates:
            raise ValueError("TimelineOverlay needs at least one capture date.")

        self.config = config
        self.dates = [dt.replace(tzinfo=None) for dt in capture_dates]

        first_year = min(dt.year for dt in self.dates)
        last_year = max(dt.year for dt in self.dates)
        self.axis_start = datetime(first_year, 1, 1)
        self.span_years = last_year - first_year + 1
        self.span_end = datetime(first_year + self.span_years, 1, 1)
        self.span_seconds = (self.span_end - self.axis_start).total_seconds()

        self._compute_geometry(frame_width, frame_height)
        self._build_static_layer()

    # ---------------------------------------------------------------- geometry

    def _compute_geometry(self, frame_width: int, frame_height: int) -> None:
        """Derive band, axis, tick, and font geometry from the config and the video resolution."""
        cfg = self.config

        self.font = cfg.font_size_px or max(12, int(round(frame_height * 0.022)))
        self.pad = cfg.inner_padding_px or max(6, int(round(self.font * 0.55)))
        self.axis_t = cfg.axis_thickness_px or max(2, int(round(self.font * 0.22)))
        self.tick_len = cfg.tick_length_px or max(3, int(round(self.font * 0.34)))
        self.marker_r = cfg.marker_size_px or max(4, int(round(self.font * 0.32)))
        self.gap = max(2, int(round(self.pad * 0.4)))
        self.tick_thick = max(1, int(round(self.axis_t * 0.5)))
        self.font_scale = self.font / 20.0
        self.font_thick = max(1, int(round(self.font * 0.06)))

        side = cfg.side_margin_px or max(8, int(round(min(frame_width, frame_height) * 0.03)))
        side = min(side, frame_width // 4)
        bottom = min(cfg.bottom_margin_px, max(0, frame_height - 1))

        self.band_w = max(1, frame_width - 2 * side)
        self.band_h = max(cfg.height_px, self.pad + self.font + self.gap + self.tick_len + self.axis_t + self.pad)
        self.band_h = min(self.band_h, frame_height)
        self.band_x0 = side
        self.band_y0 = frame_height - bottom - self.band_h

        # Vertical layout inside the band: labels, ticks hanging above the axis, axis line.
        content_h = self.font + self.gap + self.tick_len + self.axis_t
        top_pad = self.pad + max(0, self.band_h - content_h - 2 * self.pad) // 2
        self.label_top = top_pad
        self.tick_top = top_pad + self.font + self.gap
        self.axis_top = self.tick_top + self.tick_len
        self.axis_center = self.axis_top + self.axis_t / 2.0

        axis_pad = min(self.pad, max(0, (self.band_w - 1) // 4))
        self.axis_x0 = axis_pad
        self.axis_x1 = max(self.axis_x0 + 1, self.band_w - axis_pad)
        self.axis_w = self.axis_x1 - self.axis_x0

        # A span of a single calendar year is too coarse to label, so the axis switches to months.
        if self.span_years >= 2:
            self.major_unit = "year"
            self.major_count = self.span_years
        else:
            self.major_unit = "month"
            self.major_count = 12
        self.unit_w = self.axis_w / self.major_count

    def positions(self) -> list[float]:
        """Band-local x coordinate of every capture date, proportional to real elapsed time."""
        return [
            self.axis_x0 + (dt - self.axis_start).total_seconds() / self.span_seconds * self.axis_w
            for dt in self.dates
        ]

    # ---------------------------------------------------------------- labels and ticks

    def _label_texts(self) -> list[str]:
        if self.major_unit == "year":
            return [str(self.axis_start.year + i) for i in range(self.major_count)]
        return [calendar.month_abbr[i + 1] for i in range(self.major_count)]

    def _text_width(self, text: str) -> int:
        return cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, self.font_scale, self.font_thick)[0][0]

    def _label_step_and_placements(self, texts: list[str]) -> tuple[int, list[tuple[int, str]]]:
        """
        Grow the label step until the printed labels neither overlap each other nor touch the band edges.

        The step is snapped to a nice-number ladder, so labels always land on round values
        (2000, 2005, ... / Jan, Apr, ...).
        """
        widest = max(self._text_width(text) for text in texts)
        min_gap = max(4, int(round(self.font * 0.5)))
        max_labels = max(1, int(self.axis_w // max(1, widest + min_gap)))
        needed = math.ceil(self.major_count / max_labels)
        ladder = _YEAR_LABEL_STEPS if self.major_unit == "year" else _MONTH_LABEL_STEPS
        first = next((i for i, step in enumerate(ladder) if step >= needed), len(ladder) - 1)
        for step in ladder[first:]:
            placements = self._label_placements(texts, step)
            if not self._labels_conflict(placements, min_gap):
                return step, placements
        return ladder[-1], self._label_placements(texts, ladder[-1])

    def _labels_conflict(self, placements: list[tuple[int, str]], min_gap: int) -> bool:
        for (x1, t1), (x2, _) in zip(placements, placements[1:]):
            if x2 - (x1 + self._text_width(t1)) < min_gap * 0.5:
                return True
        return False

    def _tick_subdivisions(self) -> int:
        """How many minor ticks fit between two major ticks for the configured tick mode."""
        cfg = self.config
        if cfg.tick_mode == "none":
            return 0
        if cfg.tick_mode == "month":
            return 12 if self.major_unit == "year" else 1
        if cfg.tick_mode == "quarter":
            return 4

        min_spacing = max(3.0, self.font * 0.18)
        if self.major_unit == "year":
            if self.unit_w / 12.0 >= min_spacing:
                return 12
            return 4 if self.unit_w / 4.0 >= min_spacing else 0
        return 4 if self.unit_w / 4.0 >= min_spacing else 0

    def _major_tick_xs(self) -> list[int]:
        return [int(round(self.axis_x0 + i * self.unit_w)) for i in range(self.major_count + 1)]

    def _minor_tick_xs(self, subdivisions: int) -> list[int]:
        if subdivisions <= 1:
            return []
        xs: list[int] = []
        for i in range(self.major_count):
            for j in range(1, subdivisions):
                xs.append(int(round(self.axis_x0 + (i + j / subdivisions) * self.unit_w)))
        return xs

    def _label_placements(self, texts: list[str], step: int) -> list[tuple[int, str]]:
        """Centre each label in its interval, then clamp it so nothing is cut off at the axis ends."""
        placements: list[tuple[int, str]] = []
        for i, text in enumerate(texts):
            if i % step:
                continue
            width = self._text_width(text)
            center = self.axis_x0 + (i + 0.5) * self.unit_w
            center = min(max(center, self.axis_x0 + width / 2.0), self.axis_x1 - width / 2.0)
            placements.append((int(round(center - width / 2.0)), text))
        return placements

    # ---------------------------------------------------------------- static layer

    def _build_static_layer(self) -> None:
        """Render background, axis, ticks, and labels once into a cached RGB + alpha band."""
        cfg = self.config
        w, h = self.band_w, self.band_h

        rgb = np.full((h, w, 3), hex_to_rgb(cfg.background_color), dtype=np.float32)
        alpha = np.full((h, w), cfg.background_opacity, dtype=np.float32)

        axis_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.rectangle(axis_mask, (self.axis_x0, self.axis_top), (self.axis_x1, self.axis_top + self.axis_t - 1), 255, -1)
        for x in self._major_tick_xs():
            cv2.line(axis_mask, (x, self.tick_top), (x, self.axis_top - 1), 255, self.tick_thick, lineType=cv2.LINE_AA)
        minor_len = max(2, int(round(self.tick_len * 0.55)))
        for x in self._minor_tick_xs(self._tick_subdivisions()):
            cv2.line(axis_mask, (x, self.axis_top - minor_len), (x, self.axis_top - 1), 255, self.tick_thick, lineType=cv2.LINE_AA)

        texts = self._label_texts()
        self.label_step, self.labels = self._label_step_and_placements(texts)
        self.tick_subdivisions = self._tick_subdivisions()

        label_mask = np.zeros((h, w), dtype=np.uint8)
        baseline = self.label_top + self.font
        for x, text in self.labels:
            cv2.putText(label_mask, text, (x, baseline), cv2.FONT_HERSHEY_SIMPLEX, self.font_scale, 255, self.font_thick, lineType=cv2.LINE_AA)

        for mask, color in ((axis_mask, cfg.axis_color), (label_mask, cfg.label_color)):
            mask_alpha = (mask.astype(np.float32) / 255.0)[..., None]
            rgb = rgb * (1.0 - mask_alpha) + np.array(hex_to_rgb(color), dtype=np.float32) * mask_alpha
            alpha = np.maximum(alpha, mask_alpha[..., 0])

        self.static_rgb = np.clip(rgb, 0, 255).astype(np.float32)
        self.static_alpha = alpha

        marker_d = 2 * self.marker_r + 1
        marker_mask = np.zeros((marker_d, marker_d), dtype=np.uint8)
        cv2.circle(marker_mask, (self.marker_r, self.marker_r), self.marker_r, 255, -1, lineType=cv2.LINE_AA)
        self.marker_mask = (marker_mask.astype(np.float32) / 255.0)[..., None]

    # ---------------------------------------------------------------- per-frame compositing

    def apply(self, frame: np.ndarray, position: float) -> None:
        """
        Composite the cached band plus the live progress bar and marker onto an RGB frame in place.

        'position' is a band-local x coordinate as returned by 'positions()'.
        """
        x0, y0, w, h = self.band_x0, self.band_y0, self.band_w, self.band_h
        out = self.static_rgb * self.static_alpha[..., None] + frame[y0 : y0 + h, x0 : x0 + w].astype(np.float32) * (1.0 - self.static_alpha[..., None])

        px = int(round(min(max(position, self.axis_x0), self.axis_x1)))
        progress = np.array(hex_to_rgb(self.config.progress_color), dtype=np.float32)
        out[self.axis_top : self.axis_top + self.axis_t, self.axis_x0 : px + 1] = progress

        if self.config.show_marker:
            marker = np.array(hex_to_rgb(self.config.marker_color), dtype=np.float32)
            line_w = max(1, self.axis_t // 3)
            # The playhead line stops below the label row so it never cuts a printed value.
            out[self.tick_top - 2 : self.axis_top + self.axis_t, max(0, px - line_w) : px + line_w + 1] = marker

            r = self.marker_r
            cy = int(round(self.axis_center))
            y_slice = slice(max(0, cy - r), min(h, cy + r + 1))
            x_slice = slice(max(0, px - r), min(w, px + r + 1))
            mask = self.marker_mask[y_slice.start - (cy - r) : y_slice.stop - (cy - r), x_slice.start - (px - r) : x_slice.stop - (px - r)]
            region = out[y_slice, x_slice]
            out[y_slice, x_slice] = marker * mask + region * (1.0 - mask)

        frame[y0 : y0 + h, x0 : x0 + w] = np.clip(out, 0, 255).astype(np.uint8)
