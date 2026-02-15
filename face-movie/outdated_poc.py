import datetime
from io import BytesIO
from pathlib import Path

from PIL import ExifTags, Image
from pydantic_models.pydantic_models import ImagePath, Task


class FaceMovieImage:
    def __init__(self, path: Path, target_resolution: tuple[int, int]) -> None:
        validated = ImagePath(path=path)
        self.path: Path = validated.path

        with Image.open(path) as img:
            self.resolution: tuple[int, int] = img.size

            # Convert the opened PIL.Image object into raw bytes (self.image) to store it in memory without reopening the file.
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
                        self.exif_creation_date = datetime.datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")  # TODO Pydantic validation for this part?
                    except ValueError:
                        pass

        self.target_resolution = target_resolution
        self.face_region: tuple[int, int] | None = None

        # TODO:
        ## Create MVP process of video generation of all provided images (e.g. from a folder). Respect provided target_resolution.
        ## Find face region. Are those written with name into tags? Or just DigiKam DB? Deal with multiple faces. Think about if face region should be an input to the class, so it can already be provide together with the image path.
        ## Resize face so it matches the size with initial picture. What to do if image is too small? Enlarge? Limit this by a factor? Cut parts that don't match.
        ## Think about where to place initial face region in the video. Should be always in the same rough area.
        ## Create unit tests.


if __name__ == "__main__":
    task = Task(target_resolution=(1024, 768))

    img1 = FaceMovieImage(path=Path("face-movie/images/wiki_jennifer_aniston_2008.jpg"), target_resolution=task.target_resolution)
    img2 = FaceMovieImage(path=Path("face-movie/images/wiki_jennifer_aniston_2009.jpg"), target_resolution=task.target_resolution)
    img3 = FaceMovieImage(path=Path("face-movie/images/wiki_jennifer_aniston_2010.jpg"), target_resolution=task.target_resolution)
    img4 = FaceMovieImage(path=Path("face-movie/images/wiki_jennifer_aniston_2011.jpg"), target_resolution=task.target_resolution)
    img5 = FaceMovieImage(path=Path("face-movie/images/wiki_jennifer_aniston_2012.jpg"), target_resolution=task.target_resolution)
