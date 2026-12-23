# Tidying up
* Welche weiteren Dateien gibt es, die nicht mehr benötigt werden? 
    * Werden diese z.B. noch gebraucht: inspect_metadata.py, omitted_images.log, reproduction.py, check_moviepy_fx.py, check_moviepy.py
* Gibt es Codeteile, die nicht mehr benötigt werden?

# Englisch
Bitte ändere die deutschen Stellen in der config.toml und anderen Stellen im Code auf Englisch. Ändere von den .md-Dateien nur die README.md. Lasse die anderen Markdowndateien in Ruhe.

# Misc
* Erkläre in der pyproject.toml besser, was der Parameter face_margin macht.
* Es gibt für max_images_per_same_quarter_rule equal and random. Diese Option braucht es mittlerweile nicht mehr, da einfach je Quartal immer random genommen werden sollte. Entferne nicht mehr benötigte Code-Teile.