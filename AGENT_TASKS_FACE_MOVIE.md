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

## 2. Phase 0 – Repository, vorhandene Implementierung und Testdaten prüfen

- [ ] Repository, Branch, Commit und Projektstruktur dokumentieren.
- [ ] Zuerst den tatsächlich geklonten Stand von `bjoerm/face-movie` untersuchen. Nicht versehentlich einen gleichnamigen Fork oder ein anderes Repository als Grundlage verwenden.
- [ ] Einstiegspunkte, aktuelle CLI/Bedienung, Abhängigkeiten, Tests und vorhandene Pipeline untersuchen.
- [ ] Bestehende Gesichtsdetektion, Alignment-, Video- und Konfigurationslogik identifizieren.
- [ ] Vorhandene Funktionen möglichst weiterverwenden und nur gezielt erweitern.
- [ ] Alle geeigneten Beispiele unter `images/` inventarisieren: Dateiformat, Bildabmessungen, EXIF-Orientierung, Aufnahmezeit und digiKam-Personen-Tags/Face-Regions.
- [ ] Für die Beispiele unter `images/` ermitteln, welche Personen vorkommen und welche davon mehrfach über verschiedene Bilder hinweg getaggt sind. Diese Beispiele für reproduzierbare Tests verwenden.
- [ ] An mindestens einer, besser mehreren getaggten Beispiel-JPEG-Dateien feststellen, wie Personennamen und Face-Region-Koordinaten tatsächlich gespeichert sind.
- [ ] Eingebettete XMP-Metadaten und – sofern vorhanden – XMP-Sidecar-Dateien berücksichtigen.
- [ ] Das von den konkreten digiKam-Beispielen verwendete XMP-/Face-Region-Schema identifizieren. MWG-RS ist als möglicher Standard zu prüfen; nicht ungeprüft annehmen, dass jede Bibliothek oder digiKam-Konfiguration exakt dieselbe Struktur verwendet.
- [ ] Koordinatensystem, Einheiten, Normalisierung und Bezug auf Bildabmessungen dokumentieren.
- [ ] Falls Metadaten in `images/` fehlen oder nicht lesbar sind, das konkret dokumentieren und eine Diagnoseausgabe erzeugen. Nicht stillschweigend mit geratenen Koordinaten weiterarbeiten.
- [ ] Originaldateien und ihre Metadaten niemals verändern.

**Abnahmekriterium:** Der Agent kann anhand der tatsächlich im Repository enthaltenen Beispielbilder erklären, aus welchen Metadatenfeldern Personennamen und Gesichtsrechtecke gelesen werden, welche Personen für Tests geeignet sind und wie die Regionskoordinaten auf die dekodierten Bildpixel abgebildet werden.

## 3. Phase 1 – Fotos und digiKam-Face-Tags einlesen

- [ ] Eingabeordner über TOML konfigurierbar machen.
- [ ] JPEG (`.jpg`, `.jpeg`) zuverlässig unterstützen; weitere Formate nur ergänzen, wenn die bestehende Architektur dies sinnvoll zulässt.
- [ ] Rekursives Durchsuchen von Unterordnern über eine TOML-Option steuerbar machen.
- [ ] EXIF-Orientierung vor der Regionsverarbeitung korrekt anwenden bzw. Regionskoordinaten konsistent transformieren.
- [ ] Face-Tags und Face-Regions aus den von digiKam geschriebenen Metadaten einlesen.
- [ ] Die Zielperson über einen in TOML eingetragenen Namen auswählen, z. B. `name = "Max Mustermann"`.
- [ ] Namen standardmäßig eindeutig und ohne unscharfe Ähnlichkeitssuche abgleichen. Groß-/Kleinschreibung und Leerraum robust normalisieren; ähnlich benannte Personen dürfen nicht versehentlich verwechselt werden.
- [ ] In einem Bild mit mehreren Personen ausschließlich das Rechteck der Zielperson verwenden.
- [ ] Bilder ohne passende Zielperson überspringen. Keine automatische Gesichtserkennung als stillen Ersatz verwenden, da dadurch versehentlich eine andere Person ausgewählt werden könnte.
- [ ] Mehrdeutige Zuordnungen (z. B. mehrere passende Regions derselben Person im selben Bild) protokollieren und standardmäßig nicht automatisch entscheiden.
- [ ] Ungültige, fehlende oder außerhalb des Bildes liegende Regionen sicher behandeln und protokollieren.
- [ ] Einen Diagnose-/Dry-Run-Modus bereitstellen, der erkannte Dateien, Personennamen und Regionskoordinaten ausgibt, ohne Video zu rendern.

**Abnahmekriterien:**

- In einem Foto mit mehreren getaggten Gesichtern wird ausschließlich die Region der in TOML ausgewählten Person verwendet.
- Ein Foto ohne passenden Tag wird übersprungen; andere Gesichter werden nicht ersatzweise verwendet.
- Eingebettete Metadaten und vorhandene Sidecars werden gemäß dokumentierter Priorität verarbeitet.
- EXIF-Rotation führt nicht dazu, dass die Face-Region an der falschen Position ausgeschnitten wird.
- Der Dry-Run zeigt anhand der vorhandenen `images/`-Beispiele nachvollziehbar, welche Bilder verwendet und welche ausgeschlossen würden.

## 4. Phase 2 – Gesichter geometrisch angleichen und Bildgestaltung

- [ ] Die digiKam-Region als zuverlässige Eingrenzung für das Zielgesicht verwenden.
- [ ] Innerhalb dieser Region Gesichts-Landmarks bestimmen; eine Landmark-Erkennung darf nicht versehentlich auf ein anderes Gesicht im Bild springen.
- [ ] Eine robuste, für alle Fotos gleiche Referenzgeometrie festlegen.
- [ ] Gesichter anhand stabiler Landmark-Punkte ausrichten, mindestens Augenpositionen und – sofern zuverlässig erkannt – Nasenspitze und Mundpunkte.
- [ ] Rotation, Skalierung und Translation korrigieren, sodass Gesichtsgröße und Landmark-Positionen über die Serie möglichst konstant bleiben.
- [ ] Das Ziel nicht nur anhand der Mitte des digiKam-Rechtecks ausrichten: Das Rechteck dient der Identifikation/Begrenzung; die tatsächliche Gesichtsgeometrie soll das Alignment bestimmen.
- [ ] Einen konfigurierbaren Rand um das Gesicht vorsehen, damit Stirn, Kinn und seitliche Gesichtskonturen nicht abgeschnitten werden.
- [ ] **Standardmodus `preserve`:** Das geometrisch ausgerichtete Originalfoto möglichst vollständig als Vordergrund erhalten und auf der 16:9-Leinwand darstellen. Freie Flächen standardmäßig durch eine vergrößerte, weichgezeichnete Kopie desselben Fotos als Hintergrund füllen.
- [ ] **Alternativmodus `face_crop`:** Einen engeren 16:9-Ausschnitt erzeugen, der auf das ausgerichtete Zielgesicht zentriert ist.
- [ ] Bildgestaltungsmodus über TOML auswählen können; ungültige Werte mit verständlicher Fehlermeldung ablehnen.
- [ ] In beiden Modi die Zielgesichtsposition und -größe möglichst konstant halten. Der Wechsel des Hintergrunds oder der Bildgestaltung darf nicht das Face-Alignment zurücksetzen.
- [ ] Verhalten bei Transformationsrändern, fehlenden Bildbereichen und stark unterschiedlichen Seitenverhältnissen definieren und dokumentieren.
- [ ] Optional ausgerichtete Zwischenbilder und eine Visualisierung von Face-Region/Landmarks als Debug-Ausgabe speichern.

**Abnahmekriterien:** Augenlinie und Gesichtsgröße liegen über eine Serie hinweg an weitgehend derselben Stelle. Nase und weitere stabile Landmark-Punkte zeigen möglichst geringe Positionsabweichungen. Der Standardmodus erhält die Bildumgebung soweit möglich und füllt freie Leinwandbereiche mit dem weichgezeichneten Bildhintergrund. `face_crop` erzeugt alternativ den engeren Gesichtsausschnitt. Bilder werden nicht unnatürlich verzerrt.

## 5. Phase 3 – Qualitätsprüfung (QA)

- [ ] QA nach Personenauswahl und vor dem Video-Rendering ausführen.
- [ ] Prüfen, ob der relevante Gesichtsbereich genügend echte Quellpixel für die konfigurierte Ausgabegröße enthält.
- [ ] Eine Mindestgröße des Gesichts in Quellpixeln und/oder einen maximal zulässigen Hochskalierungsfaktor in TOML konfigurierbar machen.
- [ ] Bei Unterschreiten der Schwelle das Foto überspringen und den Grund protokollieren, statt das Gesicht stark sichtbar zu verpixeln.
- [ ] Separaten TOML-Schalter für die Prüfung der Gesichtssichtbarkeit vorsehen (z. B. `check_visibility = true/false`).
- [ ] Bei aktivierter Sichtbarkeitsprüfung geeignete Kriterien prüfen, etwa Plausibilität der Landmark-Erkennung, starke Verdeckung und extreme Kopfpose. Die konkreten Prüfungen und Schwellenwerte dokumentieren.
- [ ] Sichtbarkeitsprüfung unabhängig von der Mindestauflösungsprüfung ein- und ausschaltbar halten.
- [ ] Optional Unschärfe-/Schärfeprüfung ergänzen; standardmäßig nicht ohne explizite Konfiguration Fotos aussortieren.
- [ ] Für jedes übersprungene Foto einen maschinenlesbaren und verständlichen Ausschlussgrund erfassen.
- [ ] Am Ende eine Zusammenfassung ausgeben: gefunden, Zielperson zugeordnet, verwendet und nach Grund ausgeschlossen.

**Abnahmekriterien:** Die Auflösungsprüfung verhindert übermäßiges Hochskalieren. Die Sichtbarkeitsprüfung lässt sich per TOML schalten. Jeder Ausschluss ist nachvollziehbar.

## 6. Phase 4 – Video im MVP erzeugen

- [ ] Nur akzeptierte und ausgerichtete Bilder rendern.
- [ ] Chronologisch nach Aufnahmedatum sortieren. Primär EXIF `DateTimeOriginal` verwenden; weitere vorhandene Aufnahmezeit-Metadaten als dokumentierte Fallbacks prüfen.
- [ ] Bei fehlendem Aufnahmedatum einen reproduzierbaren Fallback verwenden (z. B. Dateiname) und den Fall im Report kennzeichnen. Dateisystem-Änderungsdatum nicht stillschweigend als Aufnahmezeit behandeln.
- [ ] Standardauflösung **1920 × 1080**; Breite und Höhe in TOML überschreibbar machen.
- [ ] Standardbildrate **30 FPS**; in TOML überschreibbar machen.
- [ ] Standard-Anzeigedauer **1,0 Sekunde pro Foto**; in TOML überschreibbar machen.
- [ ] Standardübergang **Crossfade mit 0,3 Sekunden Dauer**; Übergangstyp und Dauer in TOML konfigurierbar machen.
- [ ] Sicherstellen, dass `seconds_per_photo` die vollständig sichtbare Standzeit des jeweiligen Fotos beschreibt und die Crossfade-Dauer zusätzlich zwischen den Fotos anfällt. Gesamtlänge des Videos entsprechend dokumentieren und testen.
- [ ] Im MVP nur einfache Überblendungen zwischen ausgerichteten Bildern implementieren. Kein geometrisches Morphing implementieren.
- [ ] MP4/H.264 als Standard-Ausgabe prüfen und Encoder-/FFmpeg-Fehler verständlich melden.
- [ ] Konstante Ausgabegröße und Bildrate sicherstellen.
- [ ] Fälle mit null oder nur einem geeigneten Foto kontrolliert behandeln.
- [ ] Optional die ausgerichteten Einzelbilder und einen Verarbeitungsreport speichern.
- [ ] Fortschritt und aussagekräftige Fehlermeldungen ausgeben.

**Abnahmekriterien:** Aus mehreren geeigneten Fotos entsteht ein abspielbares MP4-Video in der konfigurierten Auflösung. Die Gesichter bleiben stabil ausgerichtet. Sortierung und Übergänge sind reproduzierbar.

## 7. Phase 5 – TOML-Konfiguration und Dokumentation

- [ ] Zentrale TOML-Konfiguration einführen bzw. bestehende Konfiguration erweitern.
- [ ] Mindestens folgende Einstellungen anbieten (Namensgebung an bestehende Projektkonventionen anpassen):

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
# "preserve": Originalfoto soweit wie möglich erhalten, freie Flächen unscharf auffüllen.
# "face_crop": enger, auf das Zielgesicht zentrierter 16:9-Ausschnitt.
mode = "preserve"
background = "blurred"

[alignment]
face_margin = 0.25
save_aligned_images = false

[quality]
min_face_size_px = 180
max_upscale_factor = 1.25
check_visibility = true
check_blur = false

[metadata]
read_embedded_xmp = true
read_xmp_sidecars = true
```

> Die Beispielwerte sind Startvorschläge, keine unveränderlichen technischen Vorgaben. Der Agent soll prüfen, ob sie zur vorhandenen Implementierung passen, sinnvolle Werte begründen und alle Optionen validieren. Die bestätigten Standardwerte (1920×1080, 30 FPS, 1,0 Sekunde pro Foto, 0,3 Sekunden Crossfade und `framing.mode = "preserve"`) dürfen nicht ohne Begründung geändert werden.

- [ ] Ungültige oder fehlende Konfiguration beim Start mit konkreten Hinweisen melden.
- [ ] Bei Bedarf einzelne TOML-Werte über CLI-Argumente überschreibbar machen; TOML bleibt die zentrale Konfiguration.
- [ ] README um Installation, Beispielkonfiguration, digiKam-Metadatenvoraussetzungen, Aufruf, QA-Report und typische Fehler ergänzen.
- [ ] Dokumentieren, welche Metadaten digiKam schreiben muss und wie Nutzer Sidecar-/eingebettete Metadaten prüfen können.
- [ ] Dokumentieren, wie der Bildgestaltungsmodus `preserve` und die Alternative `face_crop` aussehen und wie sich die Video-Gesamtlänge aus Stand- und Überblendungszeiten ergibt.

## 8. Phase 6 – Tests und Robustheit

- [ ] Unit-Tests für digiKam-/XMP-Metadaten-Parsing, Regionskoordinaten und Personenabgleich ergänzen.
- [ ] Tests für eingebettete XMP-Daten und Sidecar-Dateien hinzufügen.
- [ ] Tests für fehlende Tags, unbekannte Person, ähnlich benannte Personen, doppelte passende Regionen und ungültige Koordinaten ergänzen.
- [ ] Tests für EXIF-Rotation, Landmark-Erkennung, Alignment und QA ergänzen.
- [ ] Tests für `preserve` und `face_crop` ergänzen, inklusive unterschiedlicher Seitenverhältnisse und freier Hintergrundbereiche.
- [ ] Tests für die chronologische Sortierung, fehlende Aufnahmedaten, Standzeiten, Crossfade und resultierende Videolänge ergänzen.
- [ ] Vorhandene Beispielbilder aus `images/` in Tests verwenden, sofern Lizenz und Repository-Kontext dies erlauben. Keine zusätzlichen privaten Fotos einchecken.
- [ ] Falls Beispielbilder nicht für automatisierte Tests geeignet sind, synthetische Testbilder und anonymisierte Metadaten ergänzen.
- [ ] Ende-zu-Ende-Test vom Eingabeordner bis zum erzeugten Video einrichten, soweit die CI-Umgebung Video-Encoding unterstützt.
- [ ] Quelldateien und deren Metadaten niemals verändern.
- [ ] Fotos und Gesichtsdaten lokal verarbeiten; keine Übertragung an externe Dienste.
- [ ] Defekte Bilder und fehlende externe Programme kontrolliert behandeln.

## 9. Spätere Ausbaustufen – ausdrücklich nicht MVP

- [ ] Echtes Face-Morphing zwischen zwei aufeinanderfolgenden, bereits ausgerichteten Bildern (z. B. Landmark-/Mesh-basiertes Warping und Überblendung).
- [ ] Konfigurierbare Morphing-Dauer und zusätzliche Zwischenframes.
- [ ] Erweiterte Gesichtsqualitätsanalyse (Pose, Verdeckung, Schärfe, Belichtung) mit nachvollziehbaren Schwellenwerten.
- [ ] Optional Audio/Musikspur und weitere Videoformate.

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
