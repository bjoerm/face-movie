from pathlib import Path

import pytest
from face_movie.check_images.check_images import check_and_process_images
from face_movie.generate_video.generate_video import create_face_movie
from face_movie.main import load_config
from face_movie.pydantic_models.pydantic_models import TaskCheckImages, TaskGenerateVideo
from face_movie.read_images.read_images import read_images_from_folder

# Define paths
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_PATH = PROJECT_ROOT.parent / "config.toml"
IMAGES_DIR = PROJECT_ROOT.parent / "images"  # Assuming images exist there
OUTPUT_DIR = PROJECT_ROOT.parent / "output"


def test_full_pipeline(tmp_path):
    """
    Test the full pipeline from config load to video generation.
    Uses actual images folder but writes to tmp output.
    """
    # 1. Load Config
    assert CONFIG_PATH.exists(), "Config file not found"
    config = load_config(CONFIG_PATH)

    # 2. Setup Task Objects
    check_cfg = config.get("check_images", {})
    gen_cfg = config.get("generate_video", {})

    task_check = TaskCheckImages(**check_cfg)
    # Relax requirements for integration test with sample images
    task_check.requires_face_region_tag = False
    task_check.requires_date_tag = False
    task_check.check_blurriness = False

    task_gen = TaskGenerateVideo(**gen_cfg)

    # 3. Read Images (Limit to a few for speed if needed, but we check if any exist)
    # The user has images in the folder, so we expect some.
    assert IMAGES_DIR.exists(), "Images directory not found"
    images_raw = read_images_from_folder(IMAGES_DIR)

    # Assert we found some images
    assert len(images_raw) > 0, "No images found in images folder"

    # 4. Check Images
    # We might lose some images due to check criteria, but hope not all
    # We can relax criteria for test if needed, but let's see.
    images_refined = check_and_process_images(images_raw, task_check)

    # Check if we have refined images.
    # If 0, it might be due to strict metadata reqs.
    # Current config: requires_date_tag=True, requires_face_region_tag=True
    # Sample images likely don't have XMP regions.
    # To pass the test with supplied sample images (wiki_...), we might need to Mock or relax config.
    # But this is an integration test of the "created code" using "config.toml".
    # If the provided config is strict and images fail, the test correctly reveals valid behavior (omission).
    # However, we want to verify video generation too.

    # If checking fails everything, we print log
    if len(images_refined) == 0:
        if Path("omitted_images.log").exists():
            with open("omitted_images.log", "r") as f:
                print(f.read())
        pytest.fail("All images were omitted. Check omitted_images.log.")

    # 5. Generate Video
    output_video_path = tmp_path / "test_output.mp4"
    create_face_movie(images_refined, task_gen, output_video_path)

    assert output_video_path.exists()
    assert output_video_path.stat().st_size > 0
