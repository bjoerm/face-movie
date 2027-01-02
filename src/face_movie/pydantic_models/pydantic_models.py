"""Pydantic configuration and data models for face-movie."""

from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PathsConfig(BaseModel):
    """Input and output path settings."""

    model_config = ConfigDict(extra="forbid")

    input_source: Literal["folder", "digikam_db"] = Field(default="folder", description="Source mode: 'folder' reads input_dir; 'digikam_db' queries digikam4.db.")
    input_dir: Path = Field(default=Path("./input"), description="Directory containing input photos.")
    digikam_db_path: Path | None = Field(default=None, description="Path to digiKam SQLite database (e.g. C:/digikam/digikam4.db), or None.")
    digikam_album_root: Path | None = Field(default=None, description="Optional override for the digiKam album root directory.")
    output_dir: Path = Field(default=Path("./output"), description="Directory the rendered MP4 is written to.")
    recursive: bool = Field(default=True, description="Whether to scan input_dir recursively.")

    @field_validator("digikam_db_path", "digikam_album_root", mode="before")
    @classmethod
    def validate_optional_path(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, str) and v.strip().lower() in {"none", "null", ""}:
            return None
        return v


class PersonConfig(BaseModel):
    """Target person selection and persons that must not share a photo with it."""

    model_config = ConfigDict(extra="forbid")

    name: str | list[str] = Field(description="Exact person name (or list of names) as stored in digiKam face tags.")
    exclude: list[str] | None = Field(
        default=None,
        description="Names of persons that must not appear in the same photo as person.name. None or an empty list disables the check.",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | list[str]) -> str | list[str]:
        if isinstance(v, str):
            cleaned = " ".join(v.split())
            if not cleaned:
                raise ValueError("person.name must not be empty.")
            return cleaned
        if not v:
            raise ValueError("person.name list must not be empty.")
        cleaned_list: list[str] = []
        seen: set[str] = set()
        for raw in v:
            item = " ".join(raw.split())
            if not item:
                raise ValueError("person.name must not contain empty names.")
            if item.casefold() in seen:
                continue
            seen.add(item.casefold())
            cleaned_list.append(item)
        return cleaned_list

    def target_names(self) -> list[str]:
        """Return target person names as a list whether name was configured as str or list[str]."""
        return [self.name] if isinstance(self.name, str) else list(self.name)

    @field_validator("exclude")
    @classmethod
    def validate_exclude(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in v:
            item = " ".join(raw.split())
            if not item:
                raise ValueError("person.exclude must not contain empty names.")
            if item.casefold() in seen:
                continue
            seen.add(item.casefold())
            cleaned.append(item)
        return cleaned or None

    @model_validator(mode="after")
    def exclude_must_not_contain_name(self) -> "PersonConfig":
        if self.exclude:
            target_fold = {n.casefold() for n in self.target_names()}
            for item in self.exclude:
                if item.casefold() in target_fold:
                    raise ValueError(f"person.exclude must not contain person.name ('{item}').")
        return self


class VideoConfig(BaseModel):
    """Output video encoding and timing configuration."""

    model_config = ConfigDict(extra="forbid")

    width: int = Field(default=1920, gt=0, description="Output video width in pixels.")
    height: int = Field(default=1080, gt=0, description="Output video height in pixels.")
    fps: int = Field(default=30, gt=0, description="Output frames per second.")
    seconds_per_photo: float = Field(default=1.0, gt=0.0, description="Full display duration per photo (excluding crossfade).")
    transition: Literal["crossfade", "none"] = Field(default="crossfade", description="Transition type between photos.")
    transition_seconds: float = Field(default=0.3, ge=0.0, description="Crossfade duration between consecutive photos.")
    format: Literal["mp4"] = Field(default="mp4", description="Output container format.")
    codec: str = Field(default="libx264", description="FFmpeg video codec.")
    encode_preset: Literal["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"] = Field(
        default="medium",
        description="libx264 speed preset. Faster presets encode quicker at the cost of a larger file; 'medium' is the libx264 default.",
    )


class FramingConfig(BaseModel):
    """Canvas framing, background stacking, and photo border configuration."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["preserve", "face_crop"] = Field(default="preserve", description="Framing mode: 'preserve' keeps original photo; 'face_crop' zooms to 16:9 face crop.")
    background: Literal["blurred", "black"] = Field(default="black", description="Canvas fill behind the first photo (also the fill for every photo when stack_previous_photos is false).")
    stack_previous_photos: bool = Field(default=True, description="Keep already rendered photos on the canvas instead of clearing it for each photo.")
    background_dim: float = Field(default=0.75, ge=0.0, le=1.0, description="Brightness factor applied to accumulated background photos in each rendered frame.")
    surround_saturation: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Color saturation kept outside the detected face oval (1.0 disables the effect; 0.0 turns surroundings grayscale while keeping the face in normal color).",
    )
    photo_border_width: int = Field(default=10, ge=0, description="White frame drawn outside each photo, in output pixels (0 disables it).")


class AlignmentConfig(BaseModel):
    """Geometric alignment and debug output settings."""

    model_config = ConfigDict(extra="forbid")

    focus_on_face: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="Controls how tightly the video zooms in on the face (0.0 shows more of the photo, 1.0 zooms closest to the face).",
    )
    save_aligned_images: bool = Field(default=False, description="Save aligned intermediate frames to disk.")
    save_debug_images: bool = Field(default=False, description="Save region/landmark debug visualizations.")
    aligned_images_dir: Path = Field(default=Path("./output/aligned"), description="Directory for aligned/debug images.")
    landmark_model_path: Path = Field(default=Path("./models/face_landmarker.task"), description="Path to MediaPipe FaceLandmarker .task model.")


class QualityConfig(BaseModel):
    """Quality assurance thresholds and switches."""

    model_config = ConfigDict(extra="forbid")

    min_face_size_px: int = Field(default=180, ge=1, description="Minimum face bounding box size (min(w, h)) in source pixels.")
    max_upscale_factor: float = Field(default=1.25, gt=0.0, description="Maximum allowed upscaling factor from source face to target face size.")
    check_visibility: bool = Field(default=True, description="Enable landmark plausibility, occlusion, and head pose checks.")
    check_blur: bool = Field(default=False, description="Enable Laplacian blurriness check (disabled by default).")
    blur_threshold: float = Field(default=80.0, gt=0.0, description="Minimum Laplacian variance on face crop when check_blur is true.")
    blur_check_after: date | None = Field(
        default=None,
        description="Optional YYYY-MM-DD start date for check_blur. Photos taken before this date skip the blur check so older cameras/scans are kept.",
    )
    max_yaw_ratio: float = Field(default=0.45, gt=0.0, le=1.0, description="Maximum allowed horizontal nose-to-eye-center asymmetry ratio.")
    max_roll_deg: float = Field(default=35.0, gt=0.0, le=90.0, description="Maximum allowed head roll angle in degrees.")
    skip_similar_images: bool = Field(default=True, description="Skip near-duplicate images taken within 24 hours of an already accepted image.")
    similarity_threshold: float = Field(default=0.95, ge=0.0, le=1.0, description="Minimum normalized 32x32 grayscale correlation to treat two images within 24h as duplicates.")
    pick_high_rated_images: bool = Field(default=True, description="Prefer digiKam star ratings 4/5 when sampling the photos to check in 'digikam_db' mode; the rest of the quota is filled with random unrated/low-rated photos.")
    sampling_seed: int | None = Field(
        default=None,
        description="Optional integer seed for reproducible quarter sampling. None/'random' uses fresh randomness on each run.",
    )
    max_images_per_same_quarter: int | None = Field(default=100, ge=1, description="Maximum number of accepted images per capture quarter (calendar quarter of the year), or None for unlimited. In 'digikam_db' mode this also limits how many photos per quarter are read and checked at all.")

    @field_validator("blur_check_after", mode="before")
    @classmethod
    def validate_blur_check_after(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, str):
            cleaned = v.strip()
            if cleaned.lower() in {"none", "null", ""}:
                return None
            return date.fromisoformat(cleaned)
        return v

    @field_validator("sampling_seed", mode="before")
    @classmethod
    def validate_sampling_seed(cls, v: Any) -> int | None:
        if v is None:
            return None
        if isinstance(v, str) and v.strip().lower() in {"random", "none", "null", ""}:
            return None
        return v

    @field_validator("max_images_per_same_quarter", mode="before")
    @classmethod
    def validate_max_images_per_same_quarter(cls, v: Any) -> int | None:
        if v is None:
            return None
        if isinstance(v, str) and v.strip().lower() in {"none", "null", ""}:
            return None
        return v


class PerformanceConfig(BaseModel):
    """CPU parallelization settings for the parallel stages (image checking and photo layer preparation)."""

    model_config = ConfigDict(extra="forbid")

    cpu_workers: int | None = Field(
        default=None,
        ge=1,
        description="Worker processes for the parallel stages ('Checking images' and 'Preparing photo layers'). None/'auto' means all CPU cores but one (minimum 1); 1 runs single-threaded.",
    )

    @field_validator("cpu_workers", mode="before")
    @classmethod
    def validate_cpu_workers(cls, v: Any) -> int | None:
        if v is None:
            return None
        if isinstance(v, str) and v.strip().lower() in {"auto", "none", "null", ""}:
            return None
        return v


class MetadataConfig(BaseModel):
    """Metadata reading and reporting settings."""

    model_config = ConfigDict(extra="forbid")

    read_embedded_xmp: bool = Field(default=True, description="Read embedded XMP metadata from image files.")
    read_xmp_sidecars: bool = Field(default=True, description="Read XMP sidecar files (.jpg.xmp / .xmp).")
    save_report: bool = Field(default=True, description="Write a JSON processing report.")
    report_path: Path = Field(default=Path("./output/report.json"), description="Path for the JSON processing report.")


class TimelineConfig(BaseModel):
    """Timeline band drawn along the bottom edge of the video.

    Every length is given in output pixels; a value of 0 means "derive it from the video size",
    which is what makes the default look right across resolutions and aspect ratios.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=True, description="Draw the timeline band at the bottom edge of the video.")
    style: Literal["minimal", "minimal_ticks"] = Field(
        default="minimal",
        description="Visual style: 'minimal' draws a clean timeline with no ticks; 'minimal_ticks' adds subtle photo-density tick marks along the track.",
    )
    background_color: str = Field(default="#4b5563", description="HTML hex colour of the frosted translucent grey background rectangle.")
    background_opacity: float = Field(default=0.42, ge=0.0, le=1.0, description="Tint opacity of the frosted grey background rectangle (0.0 pure blur, 1.0 opaque).")
    axis_color: str = Field(default="#f1f5f9", description="HTML hex colour of the translucent time axis track.")
    progress_color: str = Field(default="#ffffff", description="HTML hex colour of the progress bar filling the axis up to the current photo.")
    marker_color: str = Field(default="#ffffff", description="HTML hex colour of the marker highlighting the current position.")
    label_color: str = Field(default="#f8fafc", description="HTML hex colour of the year/month labels.")
    font_size_px: int = Field(default=0, ge=0, description="Label font size in output pixels (0 derives it from the video height).")
    height_px: int = Field(default=0, ge=0, description="Total height of the timeline band in output pixels (0 derives it from the font size).")
    bottom_margin_px: int = Field(default=0, ge=0, description="Gap between the band and the bottom edge of the video.")
    side_margin_px: int = Field(default=0, ge=0, description="Gap between the band and the left/right video edges (0 derives it from the video size).")
    inner_padding_px: int = Field(default=0, ge=0, description="Padding inside the band around axis and labels (0 derives it from the font size).")
    axis_thickness_px: int = Field(default=0, ge=0, description="Thickness of the time axis line in output pixels (0 derives it from the font size).")
    tick_length_px: int = Field(default=0, ge=0, description="Length of the tick marks in output pixels (0 derives it from the font size).")
    show_marker: bool = Field(default=True, description="Highlight the current position with a playhead marker on the axis.")
    marker_size_px: int = Field(default=0, ge=0, description="Radius of the marker dot in output pixels (0 derives it from the font size).")

    @field_validator("background_color", "axis_color", "progress_color", "marker_color", "label_color")
    @classmethod
    def validate_hex_color(cls, v: str) -> str:
        body = v.strip().lstrip("#")
        if len(body) == 3:
            body = "".join(ch * 2 for ch in body)
        if len(body) != 6 or any(ch not in "0123456789abcdef" for ch in body.lower()):
            raise ValueError(f"'{v}' is not an HTML hex colour; use a form like '#101418'.")
        return f"#{body.lower()}"


class FaceMovieConfig(BaseModel):
    """Root TOML configuration model."""

    model_config = ConfigDict(extra="forbid")

    paths: PathsConfig = Field(default_factory=PathsConfig)
    person: PersonConfig
    video: VideoConfig = Field(default_factory=VideoConfig)
    framing: FramingConfig = Field(default_factory=FramingConfig)
    alignment: AlignmentConfig = Field(default_factory=AlignmentConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    metadata: MetadataConfig = Field(default_factory=MetadataConfig)
    timeline: TimelineConfig = Field(default_factory=TimelineConfig)


class ImageRaw(BaseModel):
    """Raw image file reference.

    The source stages only resolve file paths; 'image' stays None and the bytes are read
    by 'load_bytes()' inside the checking stage, so every photo file is read exactly once.
    """

    path: Path
    image: bytes | None = None
    db_face_region: tuple[int, int, int, int] | None = None
    db_ambiguous_region: bool = False
    db_creation_date: datetime | None = None
    db_rating: int | None = None

    def load_bytes(self) -> bytes:
        """Return the already loaded bytes, or read the file once if they are missing."""
        if self.image is not None:
            return self.image
        return self.path.read_bytes()


class ImageRefined(BaseModel):
    """Validated and metadata-enriched image ready for alignment and rendering.

    The QA filters (near-duplicate detection, yearly limit) only need the path and the
    metadata, so 'image' stays None until the record survives all filters. The bytes are
    read once for the finally kept images, which keeps the discarded candidates off both
    the clock and the memory.
    """

    path: Path
    image: bytes | None = None
    image_resolution: tuple[int, int]
    face_region: tuple[int, int, int, int]  # (x, y, width, height) in upright pixels
    face_resolution: tuple[int, int]
    person_name: str
    region_source: str
    creation_date: datetime | None = None
    date_source: str = "filename_fallback"
    exif_orientation: int = 1
    landmarks: dict[str, tuple[float, float]] | None = None
    face_oval: list[tuple[float, float]] | None = None
    qa_details: dict[str, Any] = Field(default_factory=dict)

    def load_bytes(self) -> bytes:
        """Return the already loaded bytes, or read the file once if they are missing."""
        if self.image is not None:
            return self.image
        return self.path.read_bytes()


class ExcludedImage(BaseModel):
    """Record of an excluded image with machine-readable reason."""

    path: Path
    reason_code: str
    reason_message: str
    details: dict[str, Any] = Field(default_factory=dict)
