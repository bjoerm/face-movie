# face-movie

Erzeugt aus einer Fotosammlung ein MP4-Video, in dem das Gesicht einer ausgewählten Person über alle verwendeten Fotos hinweg möglichst konstant positioniert, gleich groß und ausgerichtet bleibt. Die Personenauswahl basiert auf **digiKam-Face-Tags und -Face-Regions** (MWG-RS / Microsoft Photo XMP, eingebettet oder als Sidecar).

Inspiriert von Google Picasas Face-Movie-Funktion und [andrewdcampbell/face-movie](https://github.com/andrewdcampbell/face-movie).

## Installation

Voraussetzungen: Python >= 3.11, [uv](https://docs.astral.sh/uv/) und das lokale MediaPipe-Landmark-Modell `models/face_landmarker.task`.

```bash
uv sync --all-extras
```

Falls `models/face_landmarker.task` noch nicht vorhanden ist, lade das offizielle MediaPipe-Modell herunter:

```bash
mkdir -p models
curl -L -o models/face_landmarker.task https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
```

Alle Fotos und Gesichtsdaten werden ausschließlich lokal verarbeitet. Originaldateien und ihre Metadaten werden niemals verändert.

## digiKam-Metadatenvoraussetzungen

1. In digiKam müssen **Gesichtsregionen (Face Tags / Face Regions)** in die Metadaten geschrieben werden (entweder direkt in die JPEG-Datei als eingebettetes XMP oder als XMP-Sidecar `foto.jpg.xmp` / `foto.xmp`).
2. Unterstützte Schemata:
   - **MWG-RS** (`mwg-rs:Regions` mit `mwg-rs:Name` und `mwg-rs:Area` inkl. `AppliedToDimensions`) — Priorität 1
   - **Microsoft Photo 1.2** (`MP:RegionInfo` mit `MPReg:PersonDisplayName` und `MPReg:Rectangle`) — Fallback
   - Bei aktiviertem `read_xmp_sidecars` und `read_embedded_xmp` hat ein vorhandener XMP-Sidecar mit Regionen Vorrang vor eingebettetem XMP.
3. In `config.toml` unter `[person]` wird der exakte **Personenname ohne `People/`-Präfix** eingetragen (z. B. `name = "Jennifer Aniston"`). Groß-/Kleinschreibung und mehrfache Leerzeichen werden normalisiert; es findet keine unscharfe Ähnlichkeitssuche statt.
4. Metadaten lassen sich mit `inspect_metadata.py` oder dem integrierten Dry-Run prüfen.

## Konfiguration (`config.toml`)

```toml
[paths]
input_dir = "./images"
output_video = "./output/face_movie.mp4"
recursive = true

[person]
name = "Jennifer Aniston"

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
save_debug_images = false

[quality]
min_face_size_px = 180
max_upscale_factor = 1.25
check_visibility = true
check_blur = false

[metadata]
read_embedded_xmp = true
read_xmp_sidecars = true
```

## Aufruf

Dry-Run (prüft Metadaten, Personenabgleich, Landmarks und QA ohne Video-Rendering):

```bash
uv run face-movie --dry-run
```

Video erzeugen:

```bash
uv run face-movie
```

Wichtige CLI-Optionen zum Überschreiben einzelner TOML-Werte:
- `--config <pfad>` (Standard: `config.toml`)
- `--person "Max Mustermann"`
- `--input-dir <ordner>`
- `--output-video <datei.mp4>`
- `--mode preserve|face_crop`
- `--min-face-size <px>`
- `--check-visibility` / `--no-check-visibility`

## Bildgestaltung & Video-Timing

- **`preserve` (Standard):** Das gesamte Foto wird per Ähnlichkeitstransformation (Rotation, einheitliche Skalierung, Translation — keine Verzerrung) so auf der 16:9-Leinwand ausgerichtet, dass Augenlinie und Gesichtsgröße über alle Fotos konstant bleiben. Freie Leinwandflächen werden standardmäßig mit einer vergrößerten, weichgezeichneten Kopie desselben Fotos gefüllt.
- **`face_crop`:** Erzeugt einen engeren, auf das ausgerichtete Zielgesicht zentrierten 16:9-Ausschnitt mit konfigurierbarem Rand (`alignment.face_margin`).
- **Gesamtlänge des Videos:** `seconds_per_photo` bezeichnet die vollständig sichtbare Standzeit pro Foto; die Überblendung (`transition_seconds`) kommt zwischen je zwei Fotos zusätzlich hinzu:
  $$\text{Dauer} = N \cdot \text{seconds\_per\_photo} + (N - 1) \cdot \text{transition\_seconds}$$
  Bei 1 Foto entfällt die Überblendung ($\text{Dauer} = \text{seconds\_per\_photo}$).

## QA-Report & typische Fehler

Nach jedem Lauf wird (sofern `metadata.save_report = true`) ein JSON-Report unter `output/report.json` gespeichert, der alle verwendeten Fotos inkl. Sortierdatum sowie jedes ausgeschlossene Foto mit maschinenlesbarem Grund (`person_not_found`, `ambiguous_person_region`, `invalid_region`, `face_too_small`, `landmarks_not_found`, `upscale_exceeded`, `visibility_failed`, `blur_failed`, `decode_error`) aufführt.

Typische Ursachen bei 0 akzeptierten Bildern:
- **`person_not_found`:** Name in `[person].name` stimmt nicht exakt mit `mwg-rs:Name` / `MPReg:PersonDisplayName` überein (z. B. `People/`-Präfix mit angegeben) oder digiKam hat keine Regionen geschrieben.
- **`face_too_small` / `upscale_exceeded`:** Ausgangsfotos sind zu niedrig aufgelöst für `1920×1080` bei `max_upscale_factor = 1.25`. Für kleinere Testbilder können `min_face_size_px` gesenkt oder `max_upscale_factor` erhöht werden.
- **`Model error`:** `models/face_landmarker.task` fehlt (siehe Installation).

## Tests

```bash
uv run pytest
```
