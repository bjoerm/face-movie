# Tidying up
* Welche weiteren Dateien gibt es, die nicht mehr benötigt werden? 
    * Werden diese z.B. noch gebraucht: inspect_metadata.py, omitted_images.log, reproduction.py, check_moviepy_fx.py, check_moviepy.py
* Gibt es Codeteile, die nicht mehr benötigt werden?

# Englisch
Bitte ändere die deutschen Stellen in der config.toml und anderen Stellen im Code auf Englisch. Ändere von den .md-Dateien nur die README.md. Lasse die anderen Markdowndateien in Ruhe.

# Misc
* Es gibt für max_images_per_same_quarter_rule equal and random. Diese Option braucht es mittlerweile nicht mehr, da einfach je Quartal immer random genommen werden sollte. Entferne nicht mehr benötigte Code-Teile.
* config.toml (and in the code): rename face_margin to focus_on_face. Und erkläre besser im Kommentar, was der Parameter macht, aber nur in einem oder zwei Sätzen.
* Gebe im Outputnamen der Datei, nach den xsec, auch an, wie viele Bilder benutzt wurden ("pics") und einen Bindestrich vor Face Movie. Also zum Beispiel: "20261224 Jennifer (50sec, 354pics) - Face Movie.mp4"
* Bitte insgesamt am Ende noch eine Performanceübersicht im Terminaloutput, welcher Schritt des gesamten Codes, wie lange gedauert hat. Beispiele für mögliche Schritte und Darstellung:
    * Start up (5 sec)
    * Reading and checking images (78 sec)
    * Pre-processing of the images (43 sec)
    * Rendering face movie (54 sec)
    * === Total: 3min, 34 sec ===