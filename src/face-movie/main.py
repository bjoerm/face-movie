from pathlib import Path

import tomllib
from check_images.check_images import check_and_process_images
from generate_video.generate_video import create_face_movie
from pydantic_models.pydantic_models import TaskCheckImages, TaskGenerateVideo
from read_images.read_images import read_images_from_folder


def load_config(config_path: Path):
    with open(config_path, "rb") as f:
        data = tomllib.load(f)
    return data


def main():
    # 1. Config
    # Resolve config path relative to this script's location or CWD
    script_dir = Path(__file__).parent
    # Check parent dir (project root)
    config_path = script_dir.parent / "config.toml"

    if not config_path.exists():
        # Check current dir
        config_path = Path("config.toml")
        if not config_path.exists():
            raise FileNotFoundError(f"config.toml not found at {script_dir.parent} or current directory.")

    print(f"Loading config from {config_path.absolute()}")
    config_data = load_config(config_path)

    # Paths
    paths_cfg = config_data.get("paths", {})
    images_dir = Path(paths_cfg.get("images_folder", "images"))
    output_dir = Path(paths_cfg.get("output_folder", "output"))

    # Resolve relative paths relative to config file location
    if not images_dir.is_absolute():
        images_dir = config_path.parent / images_dir
    if not output_dir.is_absolute():
        output_dir = config_path.parent / output_dir

    # Tasks
    check_cfg = config_data.get("check_images", {})
    gen_cfg = config_data.get("generate_video", {})

    task_check = TaskCheckImages(**check_cfg)

    # Handle renaming of 'center_face_in_video' if still present in loaded dict?
    # Pydantic handles initialization.
    # config.toml was updated, but verify keys.
    # If using **gen_cfg, keys must match.
    task_gen = TaskGenerateVideo(**gen_cfg)

    # 2. Read Images
    print(f"Reading images from {images_dir}...")
    images_raw = read_images_from_folder(images_dir)
    print(f"Found {len(images_raw)} images.")

    # 3. Check Images
    print("Checking and processing images...")
    images_refined = check_and_process_images(images_raw, task_check)
    print(f"Accepted {len(images_refined)} images after validation.")

    # 4. Generate Video
    print("Generating video...")
    output_file = output_dir / "output_video.mp4"
    create_face_movie(images_refined, task_gen, output_file)
    print("Done!")


if __name__ == "__main__":
    main()
