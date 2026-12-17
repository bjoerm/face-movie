"""Image discovery and loading from disk."""

from pathlib import Path
from typing import List

from tqdm import tqdm

from face_movie.pydantic_models.pydantic_models import ImageRaw

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp"}


def read_images_from_folder(images_folder: Path, recursive: bool = True, show_progress: bool = True) -> List[ImageRaw]:
    """
    Read supported image files from the specified folder without modifying them.
    """
    if not images_folder.exists():
        raise FileNotFoundError(f"Images folder not found: {images_folder}")
    if not images_folder.is_dir():
        raise NotADirectoryError(f"Input path is not a directory: {images_folder}")

    iterator = images_folder.rglob("*") if recursive else images_folder.iterdir()
    file_paths = sorted(
        (p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS),
        key=lambda p: str(p).lower(),
    )

    images: List[ImageRaw] = []
    for file_path in tqdm(file_paths, desc="Reading images", unit="img", disable=not show_progress):
        try:
            image_bytes = file_path.read_bytes()
            images.append(ImageRaw(path=file_path, image=image_bytes))
        except OSError as exc:
            tqdm.write(f"Error reading image {file_path}: {exc}")
            continue

    return images
