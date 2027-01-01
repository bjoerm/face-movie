# Queue
* Allow in the config.toml that `[person]` `name` can be a list. If multiple names are provided, run the script consecutively for each of the names.

# Filename
* If an output file of the same filename already exists, add an incrementally increasing integer behind the filename ("-1" or "-2").

# Focus on face
* Option einbauen, dass das Gesicht normal angezeigt wird, aber der Rest des Bildes dann etwas weniger Farbe enthält, also damit das Gesicht stärker im Fokus steht. Es werden im Code schon Landmarks eines Gesichts genutzt und überprüft. Kann man diese Daten verwenden, um den Fokus auf das Gesicht zu legen? Das ganze nur einbauen, wenn es wirklich einigermaßen passend das Gesicht fokussiert wird. Ein Rechteck (z.B. die Face Region) ist mir zu unpräzise. Wenn das nicht geht, ist das ok. Aber dann bitte hier in dieser Datei unter diesem Punkt vermerken.

# Similarity check of images in video
* I sometimes have the same or more often the almost same images twice in my video. Check whether the existing similarity check does what it should. If you need examples of similar images, let me know in this file under this point.
* Possible reason: The the same image slightly rotated and bit different colors due to some images being scanned.

# Check randomness
* If I create two videos of the same person, I expect there to be different pictures being chosen. However, it seems that (always?) the same images are chosen when I run the script two consecutive times.
    * Exception 1: This is fine for images which are rated high in the digikam database as those are preferred.
    * Exception 2: This is fine if there are simply no other images in that quarter for that person (in the desired quality).
* So please check, whether everything works as intended and only those exceptions lead to the same images in the same video. Save the results from the check also quickly here in this file.

# Blurry images in video
* Currently, the blurriness check would drop old scanned images.
* Images that should not be in the video: 
    * E.g. when person is in the background of the images and out of focus. Those shouldn't be in the movie.
* Images that should be in the video:
    * Old photos before e.g. 2005 that are blurry due to old cameras - or scan's of printed pictures. Those shall still be in the movie, as I would otherwise loose old images.
* Maybe add an additional option in the config that allows for an YYYY-MM-DD string input and only checks for blurriness after that date.
