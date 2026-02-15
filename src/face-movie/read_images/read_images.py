from pathlib import Path
from typing import List

from pydantic_models.pydantic_models import ImageRaw


def read_images_from_folder(images_folder: Path) -> List[ImageRaw]:
    """
    Reads all images from the specified folder and returns a list of ImageRaw objects.

    Args:
        images_folder (Path): The path to the folder containing the images.

    Returns:
        List[ImageRaw]: A list of ImageRaw objects containing the image path and base64 encoded content.
    """
    image_extensions = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp"}
    images = []

    if not images_folder.exists():
        raise FileNotFoundError(f"Images folder not found: {images_folder}")

    for file_path in images_folder.iterdir():
        if file_path.is_file() and file_path.suffix.lower() in image_extensions:
            try:
                with open(file_path, "rb") as image_file:
                    image_bytes = image_file.read()
                    # Pydantic Base64Bytes expects bytes, it will handle validation
                    image_raw = ImageRaw(path=file_path, image=image_bytes)
                    images.append(image_raw)
            except Exception as e:
                print(f"Error reading image {file_path}: {e}")
                # We might want to log this in the future, but for now just skip bad files
                continue

    return images
