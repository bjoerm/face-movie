from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, FilePath


class TaskCheckImages(BaseModel):
    persons_face_tag: str = Field(description="The string defines the name of the person whose face shall be used for the video generation.")
    minimum_face_resolution: tuple[int, int] = Field(description="The minimum resolution of the face.")
    requires_face_region_tag: bool = Field(description="Whether the face region tag is required.")
    requires_date_tag: bool = Field(description="Whether the date tag is required, if it is required, check in the EXIF or XMP metadata.")
    requires_frontal_face: bool = Field(description="Frontal face being defined as both eyes are visible.")  # TODO Or any other definition for frontal face.
    check_blurriness: bool = Field(description="Whether the blurriness of the face should be checked. Blurred images will be rejected.")


class TaskGenerateVideo(BaseModel):
    target_resolution: tuple[int, int] = Field(description="The target resolution of the video.")
    duration_per_image: float = Field(description="The duration of each image in the video.")
    morph_frames: int = Field(description="The number of frames to morph between images.")
    fps: int = Field(description="The frames per second of the video.")
    align_face_in_video: bool = Field(
        description="Whether the face of the person's face should be aligned in the video. If true, the face of all consecutive images will be roughly at the position of the face from the previous image. If false, the face will be at the same position in the video as it was in the image."
    )
    zoom_in_face: bool = Field(description="Whether the face should be zoomed in. If true, the face will fill most of the screen and other parts of the image will be outside the screen.")
    crossface_or_facemorph: Literal["crossface", "facemorph"] = Field(description="Whether the face should be crossfaded or morphed between images.")


class ImageRaw(BaseModel):
    path: FilePath = Field(description="The path to the image.")
    image: bytes = Field(description="The image.")


class ImageRefined(BaseModel):
    path: FilePath = Field(description="The path to the image.")
    image: bytes = Field(description="The image.")
    image_resolution: tuple[int, int] | None = Field(description="The resolution of the image.")
    face_region: tuple[int, int, int, int] | None = Field(description="The face region of the image from the set persons face tag. Read from EXIF or XMP metadata. x, y, width, height.")
    face_resolution: tuple[int, int] | None = Field(description="The resolution of the face.")
    creation_date: datetime | None = Field(description="The creation date of the image. Read from EXIF or XMP metadata.")
