import base64
import io
from pathlib import Path

from face_movie.pydantic_models.pydantic_models import ImageRaw
from PIL import Image


def test_read_image():
    # Pick one of the failing images
    image_path = Path("images/wiki_jennifer_aniston_2008.jpg")

    if not image_path.exists():
        print(f"File not found: {image_path}")
        return

    with open(image_path, "rb") as f:
        content = f.read()

    print(f"Read {len(content)} bytes from {image_path}")
    print(f"First 10 bytes of file content: {content[:10]}")

    try:
        # Simulate what read_images does
        img_raw = ImageRaw(path=image_path, image=content)
        print("ImageRaw created successfully")
        print(f"Type of img_raw.image: {type(img_raw.image)}")
        print(f"Length of img_raw.image: {len(img_raw.image)}")

        # Check first few bytes
        header = img_raw.image[:20]
        print(f"Header bytes of img_raw.image: {header}")

        if header == content[:20]:
            print("Content matches exactly.")
        else:
            print("Content does NOT match.")
            # Check if it looks like base64
            try:
                decoded = base64.b64decode(header)
                print(f"Decoded header start: {decoded}")
            except:
                pass

        # Simulate what check_images does
        stream = io.BytesIO(img_raw.image)
        try:
            pil_img = Image.open(stream)
            pil_img.verify()  # Verify it's an image
            print(f"PIL Image verified. Format: {pil_img.format}")
        except Exception as e:
            print(f"PIL failed to open/verify: {e}")

    except Exception as e:
        print(f"Error creating ImageRaw: {e}")


if __name__ == "__main__":
    test_read_image()
