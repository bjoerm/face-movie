from pathlib import Path
from typing import List

import cv2
import moviepy.video.fx as vfx
import numpy as np

# MoviePy v2 compatibility
from moviepy import CompositeVideoClip, ImageClip, concatenate_videoclips
from pydantic_models.pydantic_models import ImageRefined, TaskGenerateVideo


def align_and_crop_image(img_refined: ImageRefined, target_resolution: tuple[int, int], align: bool, zoom: bool) -> np.ndarray:
    """
    Aligns and crops the image based on face region.
    """
    # Decode image to numpy (BGR)
    nparr = np.frombuffer(img_refined.image, np.uint8)
    img_bgr = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img_bgr is None:
        # Fallback to black frame / skip?
        return np.zeros((target_resolution[1], target_resolution[0], 3), dtype=np.uint8)

    img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

    # Face Region: x, y, w, h
    # If no face region, use center of image
    ih, iw = img_rgb.shape[:2]
    if img_refined.face_region:
        fx, fy, fw, fh = img_refined.face_region
        cx = fx + fw // 2
        cy = fy + fh // 2
    else:
        cx, cy = iw // 2, ih // 2
        fw, fh = iw // 4, ih // 4  # Mock size

    tw, th = target_resolution

    if zoom:
        # ZOOM MODE: Make face fill ~60% of height
        desired_face_height_ratio = 0.6
        # Calculate scale needed
        scale = (th * desired_face_height_ratio) / max(fh, 1)

        # Resize image first? No, calc crop directly.
        # Required window size in source pixels
        # view_w = int(tw / scale)
        # view_h = int(th / scale)

        # Top-left of crop window, centered on face (cx, cy)
        # x1 = cx - view_w // 2
        # y1 = cy - view_h // 2
        # x2 = x1 + view_w
        # y2 = y1 + view_h

        # Pad image if crop is out of bounds
        # Simple approach: warpAffine with translation
        # Mat = [ [ scale, 0, tx ], [ 0, scale, ty ] ]
        # tx: we want (cx, cy) to map to (tw/2, th/2)
        # x_new = scale * (x_old) + tx
        # tw/2 = scale * cx + tx  => tx = tw/2 - scale * cx

        tx = tw / 2 - scale * cx
        ty = th / 2 - scale * cy

        M = np.float32([[scale, 0, tx], [0, scale, ty]])

        # Use warpAffine to get strict target resolution, handling out-of-bounds with border (black)
        aligned = cv2.warpAffine(img_rgb, M, (tw, th))
        return aligned

    elif align:
        # ALIGN MODE (No Zoom):
        # We want to center the face, but keep image scale "reasonable".
        # What is reasonable? Matching target resolution height?
        # Let's scale image so image_height matches target_height (fit height).
        scale = th / ih

        # Center face at video center
        # tw/2 = scale * cx + tx
        tx = tw / 2 - scale * cx
        ty = th / 2 - scale * cy  # effectively th/2 - (th/ih)*cy = th/2 - th*(cy/ih).
        # If cy is at ih/2, ty = th/2 - th/2 = 0.

        M = np.float32([[scale, 0, tx], [0, scale, ty]])
        aligned = cv2.warpAffine(img_rgb, M, (tw, th))
        return aligned

    else:
        # NO ALIGN, NO ZOOM
        # Just resize to fit/fill?
        # Standard: resize to cover (aspect ratio?)
        # Let's just resize to exact target for simplicity as per original logic
        return cv2.resize(img_rgb, target_resolution)


def create_face_movie(images: List[ImageRefined], task: TaskGenerateVideo, output_path: Path):
    """
    Generates the video from images.
    """
    if not images:
        print("No images to generate video.")
        return

    # 1. Sort by Date
    sorted_images = sorted(images, key=lambda x: x.creation_date if x.creation_date else x.path)

    # clips = [] # Unused

    duration = task.duration_per_image
    morph_frames = task.morph_frames  # This is frames... task says "frames".
    # Convert frames to seconds for moviepy
    fps = task.fps
    fade_duration = morph_frames / fps

    # 2. Process Initial Images
    aligned_frames = []
    for img in sorted_images:
        processed_frame = align_and_crop_image(img, task.target_resolution, task.align_face_in_video, task.zoom_in_face)
        aligned_frames.append(processed_frame)

    # 3. Create Clips
    # If crossfade is requested
    if task.crossface_or_facemorph == "crossface" and fade_duration > 0:
        # Create clips with overlap for crossfade
        # Technique: Create clip of duration + padding, then Composite?
        # Simpler: concatenate with padding and set_audio(None)

        # Logic:
        # Clip 1: [Image 1] (duration)
        # Clip 2: [Image 2] (duration)
        # We want to overlap them by fade_duration.

        video_clips = []
        for frame in aligned_frames:
            # Create ImageClip
            clip = ImageClip(frame).with_duration(duration + fade_duration)  # Add fade time to duration so we can crossfade
            video_clips.append(clip)

        # Compose using composite or simple crossfade
        # MoviePy's `concatenate_videoclips` with padding=-fade_duration works for simple blending?
        # Actually `concatenate_videoclips([c1, c2], padding=-1, method='compose')` creates a transition.
        # But `method='compose'` is complex.
        # Better: Manually offset starts.

        final_clips = []
        start_time = 0
        for i, clip in enumerate(video_clips):
            # Set start time
            c = clip.with_start(start_time)

            # Apply fade in/out if not first/last?
            # Actually, just crossfadein with the previous?
            if i > 0:
                c = c.with_effects([vfx.CrossFadeIn(fade_duration)])

            final_clips.append(c)
            # Advance start time by (duration) only, so the extra 'fade_duration' overlaps with next
            start_time += duration

        final_video = CompositeVideoClip(final_clips)
        # Total duration is start_time + fade_duration (of last clip) ?
        # Last clip starts at N*duration. Length is duration+fade.
        # So total length is correct.
    else:
        # Simple concatenation (cuts)
        video_clips = [ImageClip(f).with_duration(duration) for f in aligned_frames]
        final_video = concatenate_videoclips(video_clips, method="compose")

    # 4. Write Output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    final_video.write_videofile(
        str(output_path),
        fps=fps,
        codec="libx264",
        audio=False,
        preset="medium",
        ffmpeg_params=["-pix_fmt", "yuv420p"],  # Ensure compatibility
    )
    print(f"Video saved to {output_path}")
