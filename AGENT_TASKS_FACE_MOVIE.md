# Face-Movie – Aufgabenliste für Code-Agenten

> **Produktziel:** Aus einer Fotosammlung wird ein Video erzeugt, in dem das Gesicht einer ausgewählten Person über alle verwendeten Fotos hinweg möglichst konstant positioniert, groß und ausgerichtet ist. Die Auswahl der Person erfolgt anhand der von digiKam in den Fotos gespeicherten Face-Tags und Face-Regions.
>
> **Arbeitsweise:** Zuerst Repository und bestehenden Code prüfen. Bestehende Architektur und funktionierende Funktionen erhalten; keine komplette Neuentwicklung ohne vorherige Begründung. Die folgenden Aufgaben sind nach MVP-Priorität geordnet.

## 1. Bestätigte Anforderungen

- Repository: `https://github.com/bjoerm/face-movie`
- Im Repository existiert ein Ordner `images/` mit Beispielbildern von Personen, die bereits digiKam-Face-Tags enthalten. Diese Dateien sind die erste Testgrundlage.
- Eingabeformat: überwiegend JPEG (`.jpg` / `.jpeg`).
- Personenmarkierungen werden mit **digiKam** gepflegt.
- Die Zielperson wird über ihren Namen in der TOML-Konfiguration ausgewählt.
- Nur Fotos mit einer passenden digiKam-Face-Region dieser Person dürfen verwendet werden. Andere Gesichter im selben Bild sind zu ignorieren.
- Bilder werden chronologisch anhand des Aufnahmedatums sortiert.
- Standard-Videoauflösung: **1920 × 1080**; Breite und Höhe müssen in TOML überschreibbar sein.
- Standard-Bildgestaltung: **möglichst viel vom Originalfoto erhalten**. Das Foto soll nicht standardmäßig eng auf das Gesicht zugeschnitten werden. Wenn das Bild die 16:9-Leinwand nicht vollständig füllt, soll die freie Fläche standardmäßig mit einer vergrößerten, weichgezeichneten Version desselben Fotos gefüllt werden.
- Alternative Bildgestaltung: ein enger, auf das Gesicht zentrierter Ausschnitt. Die Auswahl zwischen beiden Gestaltungsarten erfolgt über TOML.
- Die geometrische Ausrichtung und möglichst konstante Größe des Zielgesichts haben Vorrang. Beim Erhalt des Originalfotos darf das Vordergrundbild deshalb nicht nachträglich beliebig verkleinert werden, nur damit ausnahmslos jeder Bildrand sichtbar bleibt. Falls erforderlich, dürfen Bildränder in geringem Umfang an der 16:9-Leinwand abgeschnitten werden; der Hintergrund füllt die verbleibenden Flächen.
- MVP: Gesichter ausrichten und die resultierenden Einzelbilder mit einer einfachen weichen Überblendung (Crossfade) verbinden. **Kein echtes Morphing im MVP.**
- Echtes Face-Morphing wie bei einem klassischen Face-Movie ist eine spätere Ausbaustufe.
- Standard-Timing: **1,0 Sekunde Anzeigedauer pro Foto**, **30 FPS**, **0,3 Sekunden Crossfade**. Die Werte müssen in TOML änderbar sein. `seconds_per_photo` soll die Zeit bezeichnen, in der das Foto vollständig angezeigt wird; die Überblendung kommt zwischen den Fotos zusätzlich hinzu.
- Es gibt eine Qualitätsprüfung für die Quellauflösung des Gesichts. Zusätzlich soll die Prüfung, ob das Gesicht ausreichend gut sichtbar ist, über TOML ein- und ausschaltbar sein.

> **Stand (16.12.2026):** Phasen 0–6 (gesamtes MVP inkl. Tests & Dokumentation) umgesetzt und mit `pytest` (13/13) sowie `face-movie` verifiziert. Offen: Abschnitt 9 (spätere Ausbaustufen, ausdrücklich nicht MVP).

## 2. Phase 0 – Repository, vorhandene Implementierung und Testdaten prüfen

- [x] *(16.12.2026)* Repository, Branch, Commit und Projektstruktur dokumentieren.
- [x] *(16.12.2026)* Zuerst den tatsächlich geklonten Stand von `bjoerm/face-movie` untersuchen. Nicht versehentlich einen gleichnamigen Fork oder ein anderes Repository als Grundlage verwenden.
- [x] *(16.12.2026)* Einstiegspunkte, aktuelle CLI/Bedienung, Abhängigkeiten, Tests und vorhandene Pipeline untersuchen.
- [x] *(16.12.2026)* Bestehende Gesichtsdetektion, Alignment-, Video- und Konfigurationslogik identifizieren.
- [x] *(16.12.2026)* Vorhandene Funktionen möglichst weiterverwenden und nur gezielt erweitern.
- [x] *(16.12.2026)* Alle geeigneten Beispiele unter `images/` inventarisieren: Dateiformat, Bildabmessungen, EXIF-Orientierung, Aufnahmezeit und digiKam-Personen-Tags/Face-Regions.
- [x] *(16.12.2026)* Für die Beispiele unter `images/` ermitteln, welche Personen vorkommen und welche davon mehrfach über verschiedene Bilder hinweg getaggt sind. Diese Beispiele für reproduzierbare Tests verwenden.
- [x] *(16.12.2026)* An mindestens einer, besser mehreren getaggten Beispiel-JPEG-Dateien feststellen, wie Personennamen und Face-Region-Koordinaten tatsächlich gespeichert sind.
- [x] *(16.12.2026)* Eingebettete XMP-Metadaten und – sofern vorhanden – XMP-Sidecar-Dateien berücksichtigen.
- [x] *(16.12.2026)* Das von den konkreten digiKam-Beispielen verwendete XMP-/Face-Region-Schema identifizieren. MWG-RS ist als möglicher Standard zu prüfen; nicht ungeprüft annehmen, dass jede Bibliothek oder digiKam-Konfiguration exakt dieselbe Struktur verwendet.
- [x] *(16.12.2026)* Koordinatensystem, Einheiten, Normalisierung und Bezug auf Bildabmessungen dokumentieren.
- [x] *(16.12.2026)* Falls Metadaten in `images/` fehlen oder nicht lesbar sind, das konkret dokumentieren und eine Diagnoseausgabe erzeugen. Nicht stillschweigend mit geratenen Koordinaten weiterarbeiten.
- [x] *(16.12.2026)* Originaldateien und ihre Metadaten niemals verändern.

**Abnahmekriterium:** Der Agent kann anhand der tatsächlich im Repository enthaltenen Beispielbilder erklären, aus welchen Metadatenfeldern Personennamen und Gesichtsrechtecke gelesen werden, welche Personen für Tests geeignet sind und wie die Regionskoordinaten auf die dekodierten Bildpixel abgebildet werden.

## 3. Phase 1 – Fotos und digiKam-Face-Tags einlesen

- [x] *(16.12.2026)* Eingabeordner über TOML konfigurierbar machen.
- [x] *(16.12.2026)* JPEG (`.jpg`, `.jpeg`) zuverlässig unterstützen; weitere Formate nur ergänzen, wenn die bestehende Architektur dies sinnvoll zulässt.
- [x] *(16.12.2026)* Rekursives Durchsuchen von Unterordnern über eine TOML-Option steuerbar machen.
- [x] *(16.12.2026)* EXIF-Orientierung vor der Regionsverarbeitung korrekt anwenden bzw. Regionskoordinaten konsistent transformieren.
- [x] *(16.12.2026)* Face-Tags und Face-Regions aus den von digiKam geschriebenen Metadaten einlesen.
- [x] *(16.12.2026)* Die Zielperson über einen in TOML eingetragenen Namen auswählen, z. B. `name = "Max Mustermann"`.
- [x] *(16.12.2026)* Namen standardmäßig eindeutig und ohne unscharfe Ähnlichkeitssuche abgleichen. Groß-/Kleinschreibung und Leerraum robust normalisieren; ähnlich benannte Personen dürfen nicht versehentlich verwechselt werden.
- [x] *(16.12.2026)* In einem Bild mit mehreren Personen ausschließlich das Rechteck der Zielperson verwenden.
- [x] *(16.12.2026)* Bilder ohne passende Zielperson überspringen. Keine automatische Gesichtserkennung als stillen Ersatz verwenden, da dadurch versehentlich eine andere Person ausgewählt werden könnte.
- [x] *(16.12.2026)* Mehrdeutige Zuordnungen (z. B. mehrere passende Regions derselben Person im selben Bild) protokollieren und standardmäßig nicht automatisch entscheiden.
- [x] *(16.12.2026)* Ungültige, fehlende oder außerhalb des Bildes liegende Regionen sicher behandeln und protokollieren.
- [x] *(16.12.2026)* Einen Diagnose-/Dry-Run-Modus bereitstellen, der erkannte Dateien, Personennamen und Regionskoordinaten ausgibt, ohne Video zu rendern.

**Abnahmekriterien:**

- In einem Foto mit mehreren getaggten Gesichtern wird ausschließlich die Region der in TOML ausgewählten Person verwendet.
- Ein Foto ohne passenden Tag wird übersprungen; andere Gesichter werden nicht ersatzweise verwendet.
- Eingebettete Metadaten und vorhandene Sidecars werden gemäß dokumentierter Priorität verarbeitet.
- EXIF-Rotation führt nicht dazu, dass die Face-Region an der falschen Position ausgeschnitten wird.
- Der Dry-Run zeigt anhand der vorhandenen `images/`-Beispiele nachvollziehbar, welche Bilder verwendet und welche ausgeschlossen würden.

## 4. Phase 2 – Gesichter geometrisch angleichen und Bildgestaltung

- [x] *(16.12.2026)* Die digiKam-Region als zuverlässige Eingrenzung für das Zielgesicht verwenden.
- [x] *(16.12.2026)* Innerhalb dieser Region Gesichts-Landmarks bestimmen; eine Landmark-Erkennung darf nicht versehentlich auf ein anderes Gesicht im Bild springen.
- [x] *(16.12.2026)* Eine robuste, für alle Fotos gleiche Referenzgeometrie festlegen.
- [x] *(16.12.2026)* Gesichter anhand stabiler Landmark-Punkte ausrichten, mindestens Augenpositionen und – sofern zuverlässig erkannt – Nasenspitze und Mundpunkte.
- [x] *(16.12.2026)* Rotation, Skalierung und Translation korrigieren, sodass Gesichtsgröße und Landmark-Positionen über die Serie möglichst konstant bleiben.
- [x] *(16.12.2026)* Das Ziel nicht nur anhand der Mitte des digiKam-Rechtecks ausrichten: Das Rechteck dient der Identifikation/Begrenzung; die tatsächliche Gesichtsgeometrie soll das Alignment bestimmen.
- [x] *(16.12.2026)* Einen konfigurierbaren Rand um das Gesicht vorsehen, damit Stirn, Kinn und seitliche Gesichtskonturen nicht abgeschnitten werden.
- [x] *(16.12.2026)* **Standardmodus `preserve`:** Das geometrisch ausgerichtete Originalfoto möglichst vollständig als Vordergrund erhalten und auf der 16:9-Leinwand darstellen. Freie Flächen standardmäßig durch eine vergrößerte, weichgezeichnete Kopie desselben Fotos als Hintergrund füllen.
- [x] *(16.12.2026)* **Alternativmodus `face_crop`:** Einen engeren 16:9-Ausschnitt erzeugen, der auf das ausgerichtete Zielgesicht zentriert ist.
- [x] *(16.12.2026)* Bildgestaltungsmodus über TOML auswählen können; ungültige Werte mit verständlicher Fehlermeldung ablehnen.
- [x] *(16.12.2026)* In beiden Modi die Zielgesichtsposition und -größe möglichst konstant halten. Der Wechsel des Hintergrunds oder der Bildgestaltung darf nicht das Face-Alignment zurücksetzen.
- [x] *(16.12.2026)* Verhalten bei Transformationsrändern, fehlenden Bildbereichen und stark unterschiedlichen Seitenverhältnissen definieren und dokumentieren.
- [x] *(16.12.2026)* Optional ausgerichtete Zwischenbilder und eine Visualisierung von Face-Region/Landmarks als Debug-Ausgabe speichern.

**Abnahmekriterien:** Augenlinie und Gesichtsgröße liegen über eine Serie hinweg an weitgehend derselben Stelle. Nase und weitere stabile Landmark-Punkte zeigen möglichst geringe Positionsabweichungen. Der Standardmodus erhält die Bildumgebung soweit möglich und füllt freie Leinwandbereiche mit dem weichgezeichneten Bildhintergrund. `face_crop` erzeugt alternativ den engeren Gesichtsausschnitt. Bilder werden nicht unnatürlich verzerrt.

## 5. Phase 3 – Qualitätsprüfung (QA)

- [x] *(16.12.2026)* QA nach Personenauswahl und vor dem Video-Rendering ausführen.
- [x] *(16.12.2026)* Prüfen, ob der relevante Gesichtsbereich genügend echte Quellpixel für die konfigurierte Ausgabegröße enthält.
- [x] *(16.12.2026)* Eine Mindestgröße des Gesichts in Quellpixeln und/oder einen maximal zulässigen Hochskalierungsfaktor in TOML konfigurierbar machen.
- [x] *(16.12.2026)* Bei Unterschreiten der Schwelle das Foto überspringen und den Grund protokollieren, statt das Gesicht stark sichtbar zu verpixeln.
- [x] *(16.12.2026)* Separaten TOML-Schalter für die Prüfung der Gesichtssichtbarkeit vorsehen (z. B. `check_visibility = true/false`).
- [x] *(16.12.2026)* Bei aktivierter Sichtbarkeitsprüfung geeignete Kriterien prüfen, etwa Plausibilität der Landmark-Erkennung, starke Verdeckung und extreme Kopfpose. Die konkreten Prüfungen und Schwellenwerte dokumentieren.
- [x] *(16.12.2026)* Sichtbarkeitsprüfung unabhängig von der Mindestauflösungsprüfung ein- und ausschaltbar halten.
- [x] *(16.12.2026)* Optional Unschärfe-/Schärfeprüfung ergänzen; standardmäßig nicht ohne explizite Konfiguration Fotos aussortieren.
- [x] *(16.12.2026)* Für jedes übersprungene Foto einen maschinenlesbaren und verständlichen Ausschlussgrund erfassen.
- [x] *(16.12.2026)* Am Ende eine Zusammenfassung ausgeben: gefunden, Zielperson zugeordnet, verwendet und nach Grund ausgeschlossen.

**Abnahmekriterien:** Die Auflösungsprüfung verhindert übermäßiges Hochskalieren. Die Sichtbarkeitsprüfung lässt sich per TOML schalten. Jeder Ausschluss ist nachvollziehbar.

## 6. Phase 4 – Video im MVP erzeugen

- [x] *(16.12.2026)* Nur akzeptierte und ausgerichtete Bilder rendern.
- [x] *(16.12.2026)* Chronologisch nach Aufnahmedatum sortieren. Primär EXIF `DateTimeOriginal` verwenden; weitere vorhandene Aufnahmezeit-Metadaten als dokumentierte Fallbacks prüfen.
- [x] *(16.12.2026)* Bei fehlendem Aufnahmedatum einen reproduzierbaren Fallback verwenden (z. B. Dateiname) und den Fall im Report kennzeichnen. Dateisystem-Änderungsdatum nicht stillschweigend als Aufnahmezeit behandeln.
- [x] *(16.12.2026)* Standardauflösung **1920 × 1080**; Breite und Höhe in TOML überschreibbar machen.
- [x] *(16.12.2026)* Standardbildrate **30 FPS**; in TOML überschreibbar machen.
- [x] *(16.12.2026)* Standard-Anzeigedauer **1,0 Sekunde pro Foto**; in TOML überschreibbar machen.
- [x] *(16.12.2026)* Standardübergang **Crossfade mit 0,3 Sekunden Dauer**; Übergangstyp und Dauer in TOML konfigurierbar machen.
- [x] *(16.12.2026)* Sicherstellen, dass `seconds_per_photo` die vollständig sichtbare Standzeit des jeweiligen Fotos beschreibt und die Crossfade-Dauer zusätzlich zwischen den Fotos anfällt. Gesamtlänge des Videos entsprechend dokumentieren und testen.
- [x] *(16.12.2026)* Im MVP nur einfache Überblendungen zwischen ausgerichteten Bildern implementieren. Kein geometrisches Morphing implementieren.
- [x] *(16.12.2026)* MP4/H.264 als Standard-Ausgabe prüfen und Encoder-/FFmpeg-Fehler verständlich melden.
- [x] *(16.12.2026)* Konstante Ausgabegröße und Bildrate sicherstellen.
- [x] *(16.12.2026)* Fälle mit null oder nur einem geeigneten Foto kontrolliert behandeln.
- [x] *(16.12.2026)* Optional die ausgerichteten Einzelbilder und einen Verarbeitungsreport speichern.
- [x] *(16.12.2026)* Fortschritt und aussagekräftige Fehlermeldungen ausgeben.

**Abnahmekriterien:** Aus mehreren geeigneten Fotos entsteht ein abspielbares MP4-Video in der konfigurierten Auflösung. Die Gesichter bleiben stabil ausgerichtet. Sortierung und Übergänge sind reproduzierbar.

## 7. Phase 5 – TOML-Konfiguration und Dokumentation

- [x] *(16.12.2026)* Zentrale TOML-Konfiguration einführen bzw. bestehende Konfiguration erweitern.
- [x] *(16.12.2026)* Mindestens folgende Einstellungen anbieten (Namensgebung an bestehende Projektkonventionen anpassen):

```toml
[paths]
input_dir = "./images"
output_video = "./output/face_movie.mp4"
recursive = true

[person]
name = "Max Mustermann"

[video]
width = 1920
height = 1080
fps = 30
seconds_per_photo = 1.0
transition = "crossfade"
transition_seconds = 0.3
format = "mp4"
codec = "libx264"

[framing]
# "preserve": Originalfoto soweit wie möglich erhalten, free canvas areas filled by the stacked previous photos.
# "face_crop": enger, auf das Zielgesicht zentrierter 16:9-Ausschnitt.
mode = "preserve"
background = "black"
stack_previous_photos = true
background_dim = 0.75
photo_border_width = 10

[alignment]
face_margin = 0.25
save_aligned_images = false

[quality]
min_face_size_px = 180
max_upscale_factor = 1.25
check_visibility = true
check_blur = false

[performance]
cpu_workers = "auto" # Worker processes for the "Checking images" stage. "auto" uses all CPU cores but one (minimum 1); set a number like 4 to limit it, 1 runs single-threaded.

[metadata]
read_embedded_xmp = true
read_xmp_sidecars = true
```

> Die Beispielwerte sind Startvorschläge, keine unveränderlichen technischen Vorgaben. Der Agent soll prüfen, ob sie zur vorhandenen Implementierung passen, sinnvolle Werte begründen und alle Optionen validieren. Die bestätigten Standardwerte (1920×1080, 30 FPS, 1,0 Sekunde pro Foto, 0,3 Sekunden Crossfade und `framing.mode = "preserve"`) dürfen nicht ohne Begründung geändert werden.

- [x] *(16.12.2026)* Ungültige oder fehlende Konfiguration beim Start mit konkreten Hinweisen melden.
- [x] *(16.12.2026)* Bei Bedarf einzelne TOML-Werte über CLI-Argumente überschreibbar machen; TOML bleibt die zentrale Konfiguration.
- [x] *(16.12.2026)* README um Installation, Beispielkonfiguration, digiKam-Metadatenvoraussetzungen, Aufruf, QA-Report und typische Fehler ergänzen.
- [x] *(16.12.2026)* Dokumentieren, welche Metadaten digiKam schreiben muss und wie Nutzer Sidecar-/eingebettete Metadaten prüfen können.
- [x] *(16.12.2026)* Dokumentieren, wie der Bildgestaltungsmodus `preserve` und die Alternative `face_crop` aussehen und wie sich die Video-Gesamtlänge aus Stand- und Überblendungszeiten ergibt.

## 8. Phase 6 – Tests und Robustheit

- [x] *(16.12.2026)* Unit-Tests für digiKam-/XMP-Metadaten-Parsing, Regionskoordinaten und Personenabgleich ergänzen.
- [x] *(16.12.2026)* Tests für eingebettete XMP-Daten und Sidecar-Dateien hinzufügen.
- [x] *(16.12.2026)* Tests für fehlende Tags, unbekannte Person, ähnlich benannte Personen, doppelte passende Regionen und ungültige Koordinaten ergänzen.
- [x] *(16.12.2026)* Tests für EXIF-Rotation, Landmark-Erkennung, Alignment und QA ergänzen.
- [x] *(16.12.2026)* Tests für `preserve` und `face_crop` ergänzen, inklusive unterschiedlicher Seitenverhältnisse und freier Hintergrundbereiche.
- [x] *(16.12.2026)* Tests für die chronologische Sortierung, fehlende Aufnahmedaten, Standzeiten, Crossfade und resultierende Videolänge ergänzen.
- [x] *(16.12.2026)* Vorhandene Beispielbilder aus `images/` in Tests verwenden, sofern Lizenz und Repository-Kontext dies erlauben. Keine zusätzlichen privaten Fotos einchecken.
- [x] *(16.12.2026)* Falls Beispielbilder nicht für automatisierte Tests geeignet sind, synthetische Testbilder und anonymisierte Metadaten ergänzen.
- [x] *(16.12.2026)* Ende-zu-Ende-Test vom Eingabeordner bis zum erzeugten Video einrichten, soweit die CI-Umgebung Video-Encoding unterstützt.
- [x] *(16.12.2026)* Quelldateien und deren Metadaten niemals verändern.
- [x] *(16.12.2026)* Fotos und Gesichtsdaten lokal verarbeiten; keine Übertragung an externe Dienste.
- [x] *(16.12.2026)* Defekte Bilder und fehlende externe Programme kontrolliert behandeln.

## 9. Spätere Ausbaustufen – ausdrücklich nicht MVP

- [ ] *(offen)* Echtes Face-Morphing zwischen zwei aufeinanderfolgenden, bereits ausgerichteten Bildern (z. B. Landmark-/Mesh-basiertes Warping und Überblendung).
- [ ] *(offen)* Konfigurierbare Morphing-Dauer und zusätzliche Zwischenframes.
- [ ] *(offen)* Erweiterte Gesichtsqualitätsanalyse (Pose, Verdeckung, Schärfe, Belichtung) mit nachvollziehbaren Schwellenwerten.
- [ ] *(offen)* Optional Audio/Musikspur und weitere Videoformate.

## 10. Empfohlene Umsetzungsreihenfolge

1. Repository-Ist-Zustand feststellen und die Beispielbilder aus `images/` sowie deren echte digiKam-Metadaten untersuchen.
2. XMP-/Sidecar-Parsing, Personenauswahl und Dry-Run implementieren.
3. Gesichts-Landmarks und geometrisches Alignment integrieren.
4. Bildgestaltung `preserve` als Standard und `face_crop` als TOML-Alternative ergänzen.
5. QA-Prüfungen und Ausschlussreport ergänzen.
6. MVP-Video mit konfigurierbarer Auflösung, chronologischer Sortierung und Crossfade erzeugen.
7. Tests, TOML-Beispiel und README vervollständigen.
8. Echtes Morphing getrennt als spätere Ausbaustufe planen.

Jede Phase soll überprüfbar umgesetzt werden. Größere Architekturänderungen zuerst kurz begründen und vorschlagen. Keine komplette Neuschreibung ohne Zustimmung.

## Referenzen

- digiKam-Handbuch – Metadata Settings: https://docs.digikam.org/en/setup_application/metadata_settings.html
- Repository: https://github.com/bjoerm/face-movie
