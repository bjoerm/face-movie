# Tidying up
* Welche weiteren Dateien gibt es, die nicht mehr benötigt werden? 
    * Werden diese z.B. noch gebraucht: inspect_metadata.py, omitted_images.log, reproduction.py, check_moviepy_fx.py, check_moviepy.py
* Gibt es Codeteile, die nicht mehr benötigt werden?

# Zeitstrahl im Video
Erweitere den bestehenden Python-Code, der aus Fotos ein Video erstellt, um einen fortlaufenden Zeitstrahl im unteren Bereich des Videos.

## 1. Funktion und Verhalten

- Zeige am unteren Rand des Videos einen horizontalen Zeitstrahl.
- Der Zeitstrahl beginnt mit dem Kalenderjahr des ältesten Fotos und endet mit dem Kalenderjahr des jüngsten Fotos.
- Während des Videos wird ein farbiger Fortschrittsbalken angezeigt, dessen Position dem Aufnahmezeitpunkt des aktuell gezeigten Fotos entspricht.
- Die Position muss anhand des tatsächlichen Datums berechnet werden, nicht anhand des Fotoindexes oder der Anzahl der Fotos.
- Die zeitlichen Abstände müssen proportional zur tatsächlichen Zeit sein. Auch Jahre ohne Fotos müssen vollständig berücksichtigt werden.
- Der Fortschrittsbalken soll sich beim Wechsel zwischen Fotos möglichst fließend zur nächsten Position bewegen.

## 2. Zeitachse und Beschriftung

- Zeige die Jahreszahlen entlang der Zeitachse.
- Die Abstände zwischen den Jahreszahlen müssen immer gleich groß sein, auch wenn in einzelnen Jahren keine Fotos existieren.
- Zwischen den Jahreszahlen können Monats- oder Quartalsmarkierungen (Ticks) angezeigt werden.
- Die Auswahl der zusätzlichen Markierungen soll abhängig vom verfügbaren Platz und dem dargestellten Zeitraum erfolgen.
- Beschriftungen dürfen sich nicht überschneiden oder abgeschnitten werden.
- Bei Zeiträumen unter einem Jahr soll eine geeignete Skalierung verwendet werden, beispielsweise mit Monatsbeschriftungen.

## 3. Optische Gestaltung

- Der Zeitstrahl befindet sich am unteren Rand und soll die Fotos möglichst wenig verdecken.
- Hintergrund, Grundlinie und Fortschrittsbalken sollen optisch klar unterscheidbar sein.
- Die aktuelle Position kann zusätzlich durch einen Marker hervorgehoben werden.
- Jahreszahlen und Markierungen müssen gut lesbar sein.
- Alle Farben müssen über HTML-Farbcodes (Hex) in der Config einstellbar sein.
- Auch Schriftgröße, Balkenhöhe, Position, Abstände und Transparenz sollen konfigurierbar sein.

## 4. Datumsinformationen

Die Datumsinformationen wurden bereits im vorherigen Programmschritt (Checking of Images) ermittelt.

Ihre Quelle hängt von der Config ab:
- Standardmäßig stammen sie aus den EXIF-Daten der Fotos.
- Bei `[paths] input_source = "digikam_db"` stammen sie aus der digiKam-Datenbank.

Wichtige Vorgaben:
- Verwende ausschließlich die bereits ermittelten Datumsinformationen aus dem Image-Checking-Schritt.
- Lies EXIF-Daten nicht erneut aus und führe keine erneute Datenbankabfrage durch.
- Analysiere zunächst den bestehenden Code und identifiziere die vorhandenen Variablen und Datenstrukturen.
- Stelle sicher, dass jedes Datum eindeutig dem zugehörigen Foto zugeordnet bleibt.
- Alle Fotos besitzen gültige Datumsinformationen. Eine zusätzliche Fallback-Logik ist nicht erforderlich.

## 5. Technische Umsetzung

- Integriere die Funktion in den bestehenden Code und verwende möglichst vorhandene Bibliotheken und Datenstrukturen.
- Berücksichtige unterschiedliche Videoauflösungen und Seitenverhältnisse.
- Vermeide unnötige Berechnungen pro Frame. Nutze Caching für statische Elemente, wo sinnvoll.
- Die Darstellung muss unabhängig von Fotoanzahl, Videolänge und Zeitraum funktionieren.
- Erhalte sämtliche bisherigen Funktionen und Verhaltensweisen.
- Ändere nur die notwendigen Codebereiche.

## 6. Config

Alle Einstellungen sollen zentral in der bestehenden Config-Datei verfügbar sein.

Mindestens folgende Parameter:
- Zeitstrahl aktivieren/deaktivieren.
- Hintergrundfarbe und Transparenz.
- Farbe der Grundlinie.
- Farbe des Fortschrittsbalkens.
- Farbe des Positionsmarkers.
- Farbe der Beschriftungen.
- Schriftgröße.
- Höhe und vertikale Position des Zeitstrahls.
- Horizontale Abstände und Innenabstände.
- Dicke der Zeitachse.
- Darstellung von Monats-/Quartalsmarkierungen.
- Darstellung des Positionsmarkers.

Verwende sinnvolle Standardwerte, sodass der Zeitstrahl ohne individuelle Anpassungen gut aussieht.

## 7. Qualitätssicherung

Prüfe insbesondere:
- Fotos aus mehreren Kalenderjahren.
- Fehlende Kalenderjahre zwischen dem ersten und letzten Foto.
- Mehrere Fotos am selben Tag.
- Sehr kurze und sehr lange Zeiträume.
- Videos mit wenigen und vielen Fotos.
- Unterschiedliche Videoauflösungen.

Achte auf korrekte zeitliche Synchronisierung, eine saubere Darstellung und das Vermeiden abgeschnittener Elemente.

## 8. Vorgehensweise

1. Analysiere zunächst den bestehenden Code und die vorhandenen Datenstrukturen.
2. Ermittle, wo die bereits ausgelesenen Fotodatumsinformationen verfügbar sind.
3. Entwickle eine Lösung, die sich möglichst nahtlos in die bestehende Architektur integriert.
4. Implementiere die Funktion vollständig und nicht nur als Beispiel oder Pseudocode.
5. Gib abschließend eine kurze Übersicht der Änderungen und der neuen Config-Parameter aus.

**Wichtig:** Keine unnötigen Refactorings, keine redundante Datenauslesung und keine Änderungen an der bisherigen Funktionsweise des Programms.



# Englisch
Bitte ändere die deutschen Stellen in der config.toml und anderen Stellen im Code auf Englisch. Ändere von den .md-Dateien nur die README.md. Lasse die anderen Markdowndateien in Ruhe.

# Misc
* Es gibt für max_images_per_same_quarter_rule equal and random. Diese Option braucht es mittlerweile nicht mehr, da einfach je Quartal immer random genommen werden sollte. Entferne nicht mehr benötigte Code-Teile.
* config.toml (and in the code): rename face_margin to focus_on_face. Und erkläre besser im Kommentar, was der Parameter macht, aber nur in einem oder zwei Sätzen.
* Gebe im Outputnamen der Datei, nach den xsec, auch an, wie viele Bilder benutzt wurden ("pics") und einen Bindestrich vor Face Movie. Also zum Beispiel: "20261224 Jennifer (50sec, 354pics) - Face Movie.mp4"
* Der Schritt "Rendering 936 images -> C:\Git\face-movie\output\20261223 - Jennifer (70sec) Face Movie.mp4 (70.18s @ 30 fps)..." oder die Schritte danach dauern sehr lange. Beinhaltet der auch ein pre-processing der Bilder? Rotieren, schneiden, etc.? 
    * Wenn ja, dann printe bitte etwas genauer, an welchem Schritt du gerade bist. Gerne auch mit tqdm Fortschrittsbalken. 
    * Kann man in dem ganzen Schritt Dinge beschleunigen oder parallelisieren und auf mehrere CPU Kerne verteilen?
* Bitte insgesamt am Ende noch eine Performanceübersicht im Terminaloutput, welcher Schritt, wie lange gedauert hat. Beispiele für mögliche Schritte und Darstellung:
    * Start up (5 sec)
    * Reading and checking images (78 sec)
    * Pre-processing of the images (43 sec)
    * Rendering face movie (54 sec)
    * === Total: 3min, 34 sec ===