# Background overlay (Added via Qwen 3.8 Flash Next Code on 2026-12-17)
* Aktuell wird eine blurry Variante des originalen Bildes genommen, um den Hintergrund auf die Videogröße aufzufüllen, wenn der Kopfausschnitt nur klein ist. Sprich man sieht immer nur das aktuelle Bild.
* Verändere dies dahin, dass beim ersten Foto mit einem schwarzen Hintergrund gestartet wird. Anschließend werden die Fotos einfach gestapelt im Video. Sprich, man sieht im Hintergrund vielleicht noch Teile eines oder mehrerer vorheriger Fotos.
* Jedes Foto bekommt außen einen kleinen weißen Rahmen. Vielleicht so 10 Pixel. Das aber auch als option in der option.toml in den Einstellungen setzen mit der Möglichkeit hier 0 Pixel zu wählen.

=> Done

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

# Tidying up
* Das Projekt soll uv nutzen. Können dev_requirements.txt und requirements.txt gelöscht werden?
* Welche weiteren Dateien gibt es, die nicht mehr benötigt werden? 
    * Werden diese z.B. noch gebraucht: inspect_metadata.py, omitted_images.log, reproduction.py, check_moviepy_fx.py, check_moviepy.py
* Gibt es Codeteile, die nicht mehr benötigt werden?

# Englisch
Bitte ändere die deutschen Stellen in der config.toml und anderen Stellen im Code auf Englisch. Ändere von den .md-Dateien nur die README.md. Lasse die anderen Markdowndateien in Ruhe.

# Misc
* Erkläre in der pyproject.toml besser, was der Parameter face_margin macht.