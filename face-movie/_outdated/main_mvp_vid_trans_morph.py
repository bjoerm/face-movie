import datetime
from pathlib import Path

import numpy as np
from moviepy import ImageClip, concatenate_videoclips
from PIL import ExifTags, Image
from pydantic_models.pydantic_models import ImagePath, Task


class FaceMovieImage:
    def __init__(self, path: Path, target_resolution: tuple[int, int]) -> None:
        validated = ImagePath(path=path)
        self.path: Path = validated.path
        self.target_resolution = target_resolution

        with Image.open(path) as img:
            self.resolution: tuple[int, int] = img.size

            self.exif_creation_date: datetime.datetime | None = None
            exif = img.getexif()
            if exif:
                exif_data = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                date_str = exif_data.get("DateTimeOriginal") or exif_data.get("DateTime")
                if date_str:
                    try:
                        self.exif_creation_date = datetime.datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                    except ValueError:
                        pass

            # Store resized image as NumPy array
            self.resized_image: np.ndarray = np.array(img.resize(target_resolution))


def generate_morph_video(
    images: list[FaceMovieImage],
    output_path: Path,
    duration_per_image: float = 2,
    morph_frames: int = 10,
    fps: int = 24,
):
    if not images:
        raise ValueError("No images provided for video generation.")

    all_clips = []

    for i in range(len(images) - 1):
        img_a = images[i].resized_image.astype(np.float32)
        img_b = images[i + 1].resized_image.astype(np.float32)

        # Generate intermediate morph frames
        for t in range(morph_frames):
            alpha = t / morph_frames
            blended = ((1 - alpha) * img_a + alpha * img_b).astype(np.uint8)
            clip = ImageClip(blended, duration=duration_per_image / morph_frames)
            all_clips.append(clip)

    # Add last image
    last_clip = ImageClip(images[-1].resized_image, duration=duration_per_image)
    all_clips.append(last_clip)

    # Concatenate everything
    final_clip = concatenate_videoclips(all_clips, method="compose")
    final_clip.write_videofile(str(output_path), fps=fps)


if __name__ == "__main__":
    task = Task(target_resolution=(1024, 768))
    image_folder = Path("face-movie/images")
    image_paths = sorted(image_folder.glob("*.jpg"))

    images = [FaceMovieImage(path=p, target_resolution=task.target_resolution) for p in image_paths]

    output_video_path = Path("face-movie/output_video_trans.mp4")
    generate_morph_video(
        images,
        output_video_path,
        duration_per_image=2,
        morph_frames=15,  # more frames = smoother morph
        fps=24,
    )
