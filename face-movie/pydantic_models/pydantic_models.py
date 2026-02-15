from pydantic import Base64Bytes, BaseModel, Field, FilePath


class TaskCheckImages(BaseModel):
    persons_face_tag: str = Field(description="The string defines the name of the person whose face shall be used for the video generation.")
    minimum_face_resolution: tuple[int, int] = Field(description="The minimum resolution of the face.")
    requires_face_region_tag: bool = Field(description="Whether the face region tag is required.")
    requires_date_tag: bool = Field(description="Whether the date tag is required.")
    requires_frontal_face: bool = Field(description="Frontal face being defined as both eyes are visible.")  # TODO Or any other definition for frontal face.


class TaskGenerateVideo(BaseModel):
    target_resolution: tuple[int, int] = Field(description="The target resolution of the video.")
    duration_per_image: float = Field(description="The duration of each image in the video.")
    morph_frames: int = Field(description="The number of frames to morph between images.")
    fps: int = Field(description="The frames per second of the video.")
    center_face_in_video: bool = Field(description="Whether the face of the person should be centered in the video.")


class ImageRaw(BaseModel):
    path: FilePath
    image: Base64Bytes


class ImageRefined(BaseModel):
    image: Base64Bytes
    resolution: tuple[int, int] | None
    face_region: tuple[int, int] | None
