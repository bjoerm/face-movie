"""Timeline band rendered along the bottom edge of the video.

The overlay is driven exclusively by the capture dates already resolved in the checking stage
(`ImageRefined.creation_date`), so no EXIF parsing and no database query happens here.
"""

from __future__ import annotations

import calendar
import math
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from face_movie.pydantic_models.pydantic_models import TimelineConfig

# Label steps are snapped to these ladders so the printed values land on round numbers
# (2000, 2005, 2010, ... for years; Jan, Apr, Jul, Oct for months).
_YEAR_LABEL_STEPS: tuple[int, ...] = (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000)
_MONTH_LABEL_STEPS: tuple[int, ...] = (1, 2, 3, 4, 6, 12)

# Preferred modern sans-serif fonts across Windows, macOS, and Linux.
_FONT_CANDIDATES: tuple[str, ...] = (
    "segoeui.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/calibri.ttf",
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

# Subtle opacities for the modern minimal style.
_TRACK_OPACITY = 0.30
_PHOTO_TICK_STEP_OPACITY = 0.42
_PHOTO_TICK_MAX_OPACITY = 0.80
_LABEL_OPACITY = 0.94
_LABEL_SHADOW_OPACITY = 0.35
_GLOW_PEAK_OPACITY = 0.28


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    """Convert an HTML hex colour ('#aabbcc' or '#abc') into an RGB float triple in 0..255."""
    body = value.lstrip("#")
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    return tuple(float(int(body[i : i + 2], 16)) for i in (0, 2, 4))


def _load_label_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont | None:
    """Load the first available crisp TrueType sans-serif font, or fall back cleanly."""
    for candidate in _FONT_CANDIDATES:
        try:
            if Path(candidate).is_absolute() and not Path(candidate).exists():
                continue
            return ImageFont.truetype(candidate, size=size_px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size_px)
    except TypeError:
        try:
            return ImageFont.load_default()
        except Exception:
            return None


def _draw_rounded_bar_mask(
    width: int,
    height: int,
    x0: float,
    x1: float,
    y_center: float,
    thickness: int,
) -> np.ndarray:
    """Render an anti-aliased rounded-cap horizontal bar into a float32 alpha mask in 0..1."""
    mask = np.zeros((height, width), dtype=np.uint8)
    r = max(0, thickness // 2)
    cy = int(round(y_center))
    left = int(round(x0))
    right = int(round(x1))
    if right < left:
        left, right = right, left

    if right - left <= thickness:
        cx = int(round((left + right) / 2.0))
        cv2.circle(mask, (cx, cy), max(1, r), 255, -1, lineType=cv2.LINE_AA)
    else:
        cv2.line(
            mask,
            (left + r, cy),
            (right - r, cy),
            255,
            max(1, thickness),
            lineType=cv2.LINE_AA,
        )
    return mask.astype(np.float32) / 255.0


def _alpha_over(
    dst_rgb: np.ndarray,
    dst_alpha: np.ndarray,
    src_color: np.ndarray,
    src_alpha: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Composite a single-colour layer over an existing RGBA float32 buffer using straight alpha."""
    out_alpha = src_alpha + dst_alpha * (1.0 - src_alpha)
    safe_alpha = np.where(out_alpha > 1e-6, out_alpha, 1.0)[..., None]
    numer = (
        src_color * src_alpha[..., None]
        + dst_rgb * (dst_alpha * (1.0 - src_alpha))[..., None]
    )
    out_rgb = np.where(out_alpha[..., None] > 1e-6, numer / safe_alpha, dst_rgb)
    return out_rgb, out_alpha


class TimelineOverlay:
    """
    Pre-renders the static timeline band once per video and composites it onto every frame.

    The axis always spans whole calendar years, from 1 January of the oldest photo's year to
    1 January after the youngest photo's year, so empty years cost exactly the same width as
    filled ones and the photo positions are pure date arithmetic.

    Supports two visual styles:
    - ``"minimal"``: translucent light grey rounded rectangle, larger sans-serif labels,
      rounded track and progress bar, refined playhead dot with subtle halo, and no ticks.
    - ``"minimal_ticks"``: same clean base, plus a single set of subtle vertical photo-density
      tick marks rendered once along the track at each photo's capture position.
    """

    def __init__(self, config: TimelineConfig, frame_width: int, frame_height: int, capture_dates: list[datetime]) -> None:
        if not capture_dates:
            raise ValueError("TimelineOverlay needs at least one capture date.")

        self.config = config
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.dates = [dt.replace(tzinfo=None) for dt in capture_dates]

        first_year = min(dt.year for dt in self.dates)
        last_year = max(dt.year for dt in self.dates)
        self.axis_start = datetime(first_year, 1, 1)
        self.span_years = last_year - first_year + 1
        self.span_end = datetime(first_year + self.span_years, 1, 1)
        self.span_seconds = (self.span_end - self.axis_start).total_seconds()

        self._compute_geometry(frame_width, frame_height)
        self._label_font = _load_label_font(self.font)
        self._build_static_layer()

    # ---------------------------------------------------------------- geometry

    def _compute_geometry(self, frame_width: int, frame_height: int) -> None:
        """Derive band, axis, tick, and font geometry from the config and the video resolution."""
        cfg = self.config

        self.font = cfg.font_size_px or max(15, int(round(frame_height * 0.028)))
        self.pad = cfg.inner_padding_px or max(6, int(round(self.font * 0.48)))
        self.axis_t = cfg.axis_thickness_px or max(4, int(round(self.font * 0.28)))
        self.tick_len = cfg.tick_length_px or max(4, int(round(self.font * 0.32)))
        self.marker_r = cfg.marker_size_px or max(5, int(round(self.font * 0.30)))
        self.gap = max(4, int(round(self.pad * 0.42)))
        self.tick_thick = max(1, int(round(self.axis_t * 0.25)))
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

        # Vertical layout inside the band: labels, ticks above the axis, axis track.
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
        if self._label_font is not None:
            bbox = self._label_font.getbbox(text)
            if bbox is not None:
                return max(1, int(math.ceil(bbox[2] - bbox[0])))
        return cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, self.font_scale, self.font_thick)[0][0]

    def _label_step_and_placements(self, texts: list[str]) -> tuple[int, list[tuple[int, str]]]:
        """
        Choose the highest number of evenly distributed labels that fit without overlapping.

        The first and last labels (oldest and youngest photo years) are always pinned, and
        all consecutive gaps differ by at most 1 interval so the spacing looks uniform.
        """
        if len(texts) <= 1:
            return 1, [self._place_single_label(0, texts[0])] if texts else []

        widest = max(self._text_width(text) for text in texts)
        min_gap = max(6, int(round(self.font * 0.65)))
        max_labels = max(2, min(len(texts), int(self.axis_w // max(1, widest + min_gap))))
        last_idx = len(texts) - 1

        for count in range(max_labels, 1, -1):
            indices = [int(round(j * last_idx / (count - 1))) for j in range(count)]
            # Deduplicate while preserving order in case rounding merges adjacent indices.
            unique_indices = list(dict.fromkeys(indices))
            placements = [self._place_single_label(i, texts[i]) for i in unique_indices]
            if not self._labels_conflict(placements, min_gap):
                step = max(1, int(round(last_idx / max(1, len(unique_indices) - 1))))
                return step, placements

        return last_idx, [self._place_single_label(0, texts[0])]

    def _labels_conflict(self, placements: list[tuple[int, str]], min_gap: int) -> bool:
        for (x1, t1), (x2, _) in zip(placements, placements[1:]):
            if x2 - (x1 + self._text_width(t1)) < min_gap:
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

    def _place_single_label(self, index: int, text: str) -> tuple[int, str]:
        """Centre a single label in its interval, clamped so nothing is cut off at the axis ends."""
        width = self._text_width(text)
        center = self.axis_x0 + (index + 0.5) * self.unit_w
        center = min(max(center, self.axis_x0 + width / 2.0), self.axis_x1 - width / 2.0)
        return (int(round(center - width / 2.0)), text)

    def _label_placements(self, texts: list[str], step: int, min_gap: int = 0) -> list[tuple[int, str]]:
        """
        Always include the first and last labels, plus non-conflicting round-number interior labels.

        For years, interior labels land on exact multiples of ``step`` (e.g. 1990, 1995, 2000, ...)
        regardless of which years have photos or what year the axis starts on.
        """
        if not texts:
            return []
        first_item = self._place_single_label(0, texts[0])
        if len(texts) == 1:
            return [first_item]

        last_idx = len(texts) - 1
        last_item = self._place_single_label(last_idx, texts[last_idx])
        first_right = first_item[0] + self._text_width(first_item[1])
        last_left = last_item[0]

        if last_left - first_right < min_gap * 0.5:
            return [first_item]

        placements: list[tuple[int, str]] = [first_item]
        prev_right = first_right
        for i in range(1, last_idx):
            is_on_step = ((self.axis_start.year + i) % step == 0) if self.major_unit == "year" else (i % step == 0)
            if not is_on_step:
                continue
            cand = self._place_single_label(i, texts[i])
            cand_right = cand[0] + self._text_width(cand[1])
            if cand[0] - prev_right >= min_gap and last_left - cand_right >= min_gap:
                placements.append(cand)
                prev_right = cand_right
        placements.append(last_item)
        return placements

    def _render_label_mask(self, width: int, height: int, baseline: int) -> np.ndarray:
        """Render the placed labels into a float32 anti-aliased alpha mask in 0..1."""
        if self._label_font is not None:
            canvas = Image.new("L", (width, height), 0)
            draw = ImageDraw.Draw(canvas)
            for x, text in self.labels:
                draw.text((x, baseline), text, fill=255, font=self._label_font, anchor="ls")
            return np.asarray(canvas, dtype=np.float32) / 255.0

        label_mask = np.zeros((height, width), dtype=np.uint8)
        for x, text in self.labels:
            cv2.putText(label_mask, text, (x, baseline), cv2.FONT_HERSHEY_SIMPLEX, self.font_scale, 255, self.font_thick, lineType=cv2.LINE_AA)
        return label_mask.astype(np.float32) / 255.0

    # ---------------------------------------------------------------- static layer

    def _build_static_layer(self) -> None:
        """Render the translucent rectangle backdrop, rounded track, optional photo marks, and labels once."""
        cfg = self.config
        w, h = self.band_w, self.band_h

        bg_rgb = np.array(hex_to_rgb(cfg.background_color), dtype=np.float32)
        axis_rgb = np.array(hex_to_rgb(cfg.axis_color), dtype=np.float32)
        label_rgb = np.array(hex_to_rgb(cfg.label_color), dtype=np.float32)

        # Translucent rounded rectangle backdrop with frosted glass blur underneath.
        bg_mask = np.zeros((h, w), dtype=np.uint8)
        corner_r = min(max(4, self.pad // 2), w // 2, h // 2)
        cv2.rectangle(bg_mask, (corner_r, 0), (w - 1 - corner_r, h - 1), 255, -1)
        cv2.rectangle(bg_mask, (0, corner_r), (w - 1, h - 1 - corner_r), 255, -1)
        for cx, cy in (
            (corner_r, corner_r),
            (w - 1 - corner_r, corner_r),
            (corner_r, h - 1 - corner_r),
            (w - 1 - corner_r, h - 1 - corner_r),
        ):
            cv2.circle(bg_mask, (cx, cy), corner_r, 255, -1, lineType=cv2.LINE_AA)
        self._bg_mask = (bg_mask.astype(np.float32) / 255.0)[..., None]
        alpha = self._bg_mask[..., 0] * cfg.background_opacity
        rgb = np.broadcast_to(bg_rgb, (h, w, 3)).copy()

        # Rounded translucent track.
        track_mask = _draw_rounded_bar_mask(w, h, self.axis_x0, self.axis_x1, self.axis_center, self.axis_t)
        rgb, alpha = _alpha_over(rgb, alpha, axis_rgb, track_mask * _TRACK_OPACITY)

        texts = self._label_texts()
        self.label_step, self.labels = self._label_step_and_placements(texts)
        self.tick_subdivisions = 0
        self.photo_tick_count = 0

        # Draw only a single set of subtle photo-density tick marks in "minimal_ticks" mode;
        # "minimal" renders no ticks at all.
        if cfg.style == "minimal_ticks":
            photo_alpha = np.zeros((h, w), dtype=np.float32)
            tick_top = max(self.tick_top, self.axis_top - self.tick_len)
            tick_bottom = min(h - 1, self.axis_top - 1)
            for pos in self.positions():
                px = int(round(min(max(pos, self.axis_x0), self.axis_x1)))
                photo_alpha[tick_top : tick_bottom + 1, px] = np.minimum(
                    photo_alpha[tick_top : tick_bottom + 1, px] + _PHOTO_TICK_STEP_OPACITY,
                    _PHOTO_TICK_MAX_OPACITY,
                )
                self.photo_tick_count += 1
            rgb, alpha = _alpha_over(rgb, alpha, label_rgb, photo_alpha)

        # Crisp modern labels with an adaptive subtle shadow (light highlight under dark text,
        # soft dark shadow under light text).
        baseline = self.label_top + self.font
        label_mask = self._render_label_mask(w, h, baseline)
        if h > 1:
            shadow_mask = np.zeros_like(label_mask)
            shadow_mask[1:, :] = label_mask[:-1, :]
            label_luma = float(0.299 * label_rgb[0] + 0.587 * label_rgb[1] + 0.114 * label_rgb[2])
            shadow_color = np.full(3, 255.0 if label_luma < 128.0 else 0.0, dtype=np.float32)
            rgb, alpha = _alpha_over(rgb, alpha, shadow_color, shadow_mask * _LABEL_SHADOW_OPACITY)
        rgb, alpha = _alpha_over(rgb, alpha, label_rgb, label_mask * _LABEL_OPACITY)

        self.static_rgb = np.clip(rgb, 0, 255).astype(np.float32)
        self.static_alpha = np.clip(alpha, 0.0, 1.0).astype(np.float32)

        # Precompute playhead dot and soft radial halo masks once.
        marker_d = 2 * self.marker_r + 1
        marker_mask = np.zeros((marker_d, marker_d), dtype=np.uint8)
        cv2.circle(marker_mask, (self.marker_r, self.marker_r), self.marker_r, 255, -1, lineType=cv2.LINE_AA)
        self.marker_mask = (marker_mask.astype(np.float32) / 255.0)[..., None]

        glow_r = max(self.marker_r + 3, int(round(self.marker_r * 2.2)))
        yy, xx = np.ogrid[-glow_r : glow_r + 1, -glow_r : glow_r + 1]
        dist = np.sqrt(xx * xx + yy * yy).astype(np.float32) / float(glow_r)
        glow = np.clip(1.0 - dist, 0.0, 1.0) ** 2.0 * _GLOW_PEAK_OPACITY
        self.glow_r = glow_r
        self.glow_mask = glow[..., None]

        # Precompute RGB arrays for per-frame compositing.
        self._progress_rgb = np.array(hex_to_rgb(cfg.progress_color), dtype=np.float32)
        self._marker_rgb = np.array(hex_to_rgb(cfg.marker_color), dtype=np.float32)

    # ---------------------------------------------------------------- per-frame compositing

    def _blend_patch(
        self,
        out: np.ndarray,
        cx: int,
        cy: int,
        radius: int,
        mask: np.ndarray,
        color: np.ndarray,
    ) -> None:
        h, w = out.shape[:2]
        y_slice = slice(max(0, cy - radius), min(h, cy + radius + 1))
        x_slice = slice(max(0, cx - radius), min(w, cx + radius + 1))
        if y_slice.start >= y_slice.stop or x_slice.start >= x_slice.stop:
            return
        m = mask[
            y_slice.start - (cy - radius) : y_slice.stop - (cy - radius),
            x_slice.start - (cx - radius) : x_slice.stop - (cx - radius),
        ]
        region = out[y_slice, x_slice]
        out[y_slice, x_slice] = color * m + region * (1.0 - m)

    def _blur_backdrop(self, roi: np.ndarray) -> np.ndarray:
        """Fast frosted-glass blur via downscale -> GaussianBlur -> upscale."""
        h, w = roi.shape[:2]
        small_w = max(4, w // 4)
        small_h = max(4, h // 4)
        small = cv2.resize(roi, (small_w, small_h), interpolation=cv2.INTER_AREA)
        sigma = max(2.5, self.font * 0.14)
        blurred = cv2.GaussianBlur(small, (0, 0), sigmaX=sigma, sigmaY=sigma)
        return cv2.resize(blurred, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    def apply(self, frame: np.ndarray, position: float) -> None:
        """
        Composite the cached band plus the live progress bar and marker onto an RGB frame in place.

        'position' is a band-local x coordinate as returned by 'positions()'.
        """
        x0, y0, w, h = self.band_x0, self.band_y0, self.band_w, self.band_h
        raw_roi = frame[y0 : y0 + h, x0 : x0 + w]
        blurred_roi = self._blur_backdrop(raw_roi)
        alpha = self.static_alpha[..., None]
        out = self.static_rgb * alpha + blurred_roi * (1.0 - alpha)

        px = int(round(min(max(position, self.axis_x0), self.axis_x1)))

        # Rounded-cap progress bar blended only over the thin axis strip for speed.
        strip_pad = max(2, self.axis_t)
        strip_y0 = max(0, self.axis_top - strip_pad)
        strip_y1 = min(h, self.axis_top + self.axis_t + strip_pad)
        prog_mask = _draw_rounded_bar_mask(
            w,
            strip_y1 - strip_y0,
            self.axis_x0,
            px,
            self.axis_center - strip_y0,
            self.axis_t,
        )[..., None]
        strip = out[strip_y0:strip_y1, :]
        out[strip_y0:strip_y1, :] = self._progress_rgb * prog_mask + strip * (1.0 - prog_mask)

        if self.config.show_marker:
            cy = int(round(self.axis_center))
            self._blend_patch(out, px, cy, self.glow_r, self.glow_mask, self._marker_rgb)
            self._blend_patch(out, px, cy, self.marker_r, self.marker_mask, self._marker_rgb)

        # Keep corners crisp against the unblurred underlying video frame.
        composited = out * self._bg_mask + raw_roi.astype(np.float32) * (1.0 - self._bg_mask)
        frame[y0 : y0 + h, x0 : x0 + w] = np.clip(composited, 0, 255).astype(np.uint8)
