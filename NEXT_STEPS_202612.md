# Digikam DB Variante parallelisieren
Wenn [paths] input_source = "digikam_db" in der config.toml gesetzt ist, wird in der digikam Datenbank nachgeschaut. Das funktioniert korrekt, wie es soll. Es ist jedoch recht langsam, weil du in der Datenbank vorsichtig sein sollst, weil digikam selbst die Datenbank vielleicht in dem Moment benutzt. Um das zu lösen, hier ein Auftrag für dich:

* Idee: 
    1. Kopiere die Digikam Datenbank in einen temporären Ordner (e.g. /digikam_db_temp/). (Vor dem Kopieren sicherstellen, dass der Ordner leer ist. Error, wenn keine neue Kopie erzeugt werden kann.)
    1. Prüfe heute einmalig, ob die kopierte (sqllite) Datenbank LESE-Parallelität der grob 10-30 CPU worker zulässt. Es wird nichts in die kopierte Datenbank geschrieben. Notiere mir das Ergebnis, ob das geht, in eine eigene RESULTS_SQLLITE_READ_CHECK.md Datei.
        * Wenn nein, dann wäre ich überrascht. Aber für den Fall: Wandle die Datenbank in 
    1. Anschließend: Nutze nun die kopierte, temporäre Datenbank beim reading digikam db images sowie bei checking images mit gesetzten CPU workers parallel. Also analog zu dem Fall, wie es schon ist, wenn [paths] auf input_source = "folder" in der config.toml gesetzt wird.
    1. Lösche anschließend die temporäre Datenbank unter e.g. /digikam_db_temp/.
    1. Erstelle Checks, die bei input_source = "digikam_db" checken, ob die Datenbank am in der config definierten Ursprungsort ("digikam_db_path") zu finden ist und zusätzlich, ob die erwarteten Tabellen und Tabellenstrukturen vorhanden sind. Nutze für diese Validierung, etwaige SQL-Queries für die Ansprache der sqllite Datenbank und anderen SQL-Dingen aus dem Weg mit "input_source" = "digikam_db" sehr gerne das Python package SQLModel (https://sqlmodel.tiangolo.com/). Dieses ist ähnlich wie Pydantic, auch von den gleichen Herstellern und passt daher gut zu diesem Projekt.
    1. Create fitting unit and integration tests, if those don't yet exist.

Please refer to the AGENTS.md and pay attension to the new DECISIONS.md file.



# Is checking images parallized? (Added via Qwen 3.8 Flash Next Code on 2026-12-17)
Der Teil "Checking images" dauert aktuell recht lange. Schaue bitte, ob das schon mehrere CPU-Kerne nutzt. Wenn nicht, dann bitte einbauen. Default alle bis auf einen CPU-Kern nutzen. Wenn nur ein CPU-Kern verfügbar ist, dann halt nur einen.

=> Done: The stage now runs in worker processes (`[performance] cpu_workers`, default `auto` = all cores but one, `--cpu-workers` override). On the 2199-image input folder it dropped from 204 s to 39 s with identical results.

# Import from digikam (Added via Qwen 3.8 Flash Next Code on 2026-12-18)
Kannst du die ZUSÄTZLICHE Möglichkeit einbauen, dass man die Digikam Datenbank nimmt und in dieser nach dem in der config.toml angegebenen Personentag sucht? Und die entsprechenden Pfade zu den einzelnen Bildern übernimmt als Quelle für das Programm? Dann würde man sich das Kopieren in den input Ordner ersparen und dieses Programm direkt die Fotos vom in der Datenbank gespeicherten Ort des jeweiligen Bildes lesen. 

Mein Pfad lautet: C:\digikam\digikam4.db (dies als Config-Option, None ist auch okay. Uns insgesamt einen Schalter in den Optionen, ob man input Ordner nimmt oder direkt aus der Datenbank).
es ist eine SQLite Datenbank. Und alle Zugriffe auf die Datenbank müssten so geschehen, dass es keine Locks von Tables gibt, da die Datenbank ggf. von einem zeitgleich geöffneten digiKam genutzt werden könnte.

Damit du dir das Schema der Datenbank anschauen kannst, habe ich sie dir einmal in den Ordner /temp/ als digikam4.db kopiert. dort werde ich sie morgen aber wieder löschen. sie ist nur jetzt für dich zur Verfügung.

Dies aber nicht für raw-Dateien nutzen (wie .arw oder andere). Hierzu einen Hinweis in die config.toml.

Stelle Fragen, wenn etwas unklar ist.

Wenn du dir die lokale /temp/digikam4.db anschaust. Schaue auch gerne, ob du auch etwas zu Ratings der einzelnen Bilder oder dort gespeicherte Face Regions je Bild sehen kannst. Diese Fünde dann bitte in einer Markdown-Datei für mögliche künftige Weiterentwicklungen dokumentieren.

=> Done

# Tidying up
* Das Projekt soll uv nutzen. Können dev_requirements.txt und requirements.txt gelöscht werden?
* Welche weiteren Dateien gibt es, die nicht mehr benötigt werden? 
    * Werden diese z.B. noch gebraucht: inspect_metadata.py, omitted_images.log, reproduction.py, check_moviepy_fx.py, check_moviepy.py
* Gibt es Codeteile, die nicht mehr benötigt werden?

# Englisch
Bitte ändere die deutschen Stellen in der config.toml und anderen Stellen im Code auf Englisch. Ändere von den .md-Dateien nur die README.md. Lasse die anderen Markdowndateien in Ruhe.

# input_source = "digikam_db Check images
* Default value for mag_images_per_same_quarter sollte 10 sein (also alle) und nicht 100.
* Double check that a rating of 4 or 5 is a high rating in DigiKam, so it means 4 out of 5 stars or 5 out of 5.

# Misc
* Erkläre in der pyproject.toml besser, was der Parameter face_margin macht.
* Mache die Erstellung der report.json opional als eine Debug-Option, die per default ausgeschaltet ist.
* Die Output-Datei heißt aktuell face_movie.mp4. Ändere dies in "YYYYMMDD - [vorname der person] (xsec) Face Movie.mp4" um. Wobei xsec die Anzahl der Sekunden ist, die das Video lang ist (z.B. 75 Sekunden = 75sec). => Done: `paths.output_video` became `paths.output_dir` (default `./output`, `--output-dir`), and the file name is generated as `<YYYYMMDD> - <given name> (<x>sec) Face Movie.mp4` (see `DECISIONS.md` Id 7).
* Es gibt für max_images_per_same_quarter_rule equal and random. Diese Option braucht es mittlerweile nicht mehr, da einfach je Quartal immer random genommen werden sollte. Entferne nicht mehr benötigte Code-Teile.