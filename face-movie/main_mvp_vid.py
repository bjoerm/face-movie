import datetime
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import ExifTags, Image
from pydantic_models.pydantic_models import ImagePath, Task


class FaceMovieImage:
    def __init__(self, path: Path, target_resolution: tuple[int, int]) -> None:
        validated = ImagePath(path=path)
        self.path: Path = validated.path
        self.target_resolution = target_resolution

        with Image.open(path) as img:
            self.resolution: tuple[int, int] = img.size

            # Convert to bytes
            img_byte_arr = BytesIO()
            img.save(img_byte_arr, format=img.format)
            self.image: bytes = img_byte_arr.getvalue()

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

            # Store resized version for video
            self.resized_image: np.ndarray = np.array(img.resize(target_resolution))


def generate_video(images: list[FaceMovieImage], output_path: Path, fps: int = 1):
    if not images:
        raise ValueError("No images provided for video generation.")

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    video_writer = cv2.VideoWriter(str(output_path), fourcc, fps, images[0].target_resolution)

    for img in images:
        # Ensure image is in BGR for OpenCV
        bgr_image = cv2.cvtColor(img.resized_image, cv2.COLOR_RGB2BGR)
        video_writer.write(bgr_image)

    video_writer.release()
    print(f"Video saved to {output_path}")


if __name__ == "__main__":
    task = Task(target_resolution=(1024, 768))
    image_folder = Path("face-movie/images")
    image_paths = sorted(image_folder.glob("*.jpg"))

    images = [FaceMovieImage(path=p, target_resolution=task.target_resolution) for p in image_paths]

    output_video_path = Path("face-movie/output_video.mp4")
    generate_video(images, output_video_path, fps=1)  # 1 fps for MVP
