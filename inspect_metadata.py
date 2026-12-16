from pathlib import Path

from PIL import Image
from PIL.ExifTags import TAGS


def get_exif_data(image_path):
    try:
        img = Image.open(image_path)
        exif_data = img._getexif()
        if not exif_data:
            return None

        decoded_exif = {}
        for tag_id, value in exif_data.items():
            tag_name = TAGS.get(tag_id, tag_id)
            if isinstance(value, bytes):
                try:
                    value = value.decode()
                except:
                    value = f"<bytes {len(value)}>"
            decoded_exif[tag_name] = value
        return decoded_exif
    except Exception as e:
        return f"Error reading EXIF: {e}"


def extract_xmp(image_path):
    try:
        with open(image_path, "rb") as f:
            data = f.read()
            # Simple search for XMP packet
            xmp_start = data.find(b"<x:xmpmeta")
            xmp_end = data.find(b"</x:xmpmeta>")

            if xmp_start != -1 and xmp_end != -1:
                xmp_data = data[xmp_start : xmp_end + 12].decode("utf-8", errors="ignore")
                return xmp_data
    except Exception as e:
        return f"Error reading XMP: {e}"
    return None


def inspect_images():
    images_dir = Path("images")
    if not images_dir.exists():
        print(f"Directory {images_dir} does not exist.")
        return

    print(f"Inspecting images in {images_dir.absolute()}...\n")

    for image_path in images_dir.iterdir():
        if image_path.is_file() and image_path.suffix.lower() in [".jpg", ".jpeg", ".png"]:
            print(f"--- {image_path.name} ---")

            # EXIF
            exif = get_exif_data(image_path)
            if isinstance(exif, dict):
                # Print only relevant keys if possible, or just keys if too many
                interesting_keys = ["DateTime", "DateTimeOriginal", "ImageDescription", "XPKeywords", "XPSubject", "XPTitle", "XPAuthor", "XPComment"]
                found_interesting = {k: v for k, v in exif.items() if k in interesting_keys or "Date" in str(k) or "UserComment" in str(k)}

                if found_interesting:
                    print("EXIF (Selected):")
                    for k, v in found_interesting.items():
                        print(f"  {k}: {v}")
                else:
                    print("EXIF: No common interesting tags found.")
            else:
                print(f"EXIF: {exif}")

            # XMP
            xmp = extract_xmp(image_path)
            if xmp:
                print("XMP found.")
                # Try to find person names or regions in XMP raw string
                # Microsoft Photo regions often use MP:PersonDisplayName, MP:RegionInfo
                if "PersonDisplayName" in xmp:
                    print("  -> Found 'PersonDisplayName' in XMP!")
                    # Extract lines context
                    lines = xmp.split("\n")
                    for line in lines:
                        if "PersonDisplayName" in line:
                            print(f"    Line: {line.strip()}")

                if "mwg-rs:Name" in xmp:  # MWG regions
                    print("  -> Found 'mwg-rs:Name' in XMP!")
                    lines = xmp.split("\n")
                    for line in lines:
                        if "mwg-rs:Name" in line:
                            print(f"    Line: {line.strip()}")

                if "Jennifer" in xmp:
                    print("  -> Literal 'Jennifer' found in XMP blob.")

            else:
                print("XMP: Not found.")

            print("\n")


if __name__ == "__main__":
    inspect_images()
