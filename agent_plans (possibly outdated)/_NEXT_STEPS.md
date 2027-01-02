# Feature: Average Face Morphing Video

Ziel

Erweitere das bestehende Repository um eine zweite Methode zur Erstellung von Face-Movies: Average Face Morphing.

Bisher werden ausgewählte Fotos einer Person chronologisch zu einem Face-Movie verarbeitet. Neu soll alternativ ein Video erstellt werden können, das die Entwicklung des persönlichen Durchschnittsgesichts über die Zeit zeigt.

Das Ergebnis soll ein flüssiges Morphing-Video sein, bei dem sich das Durchschnittsgesicht von Quartal zu Quartal verändert.

Wichtig: Es geht ausdrücklich nicht um Eigenfaces oder PCA, sondern um geometrisch ausgerichtete Durchschnittsgesichter (Average Faces) und deren fließende Interpolation.

1. Zunächst bestehende Architektur analysieren

Untersuche das gesamte Repository, bevor du Änderungen vornimmst.

Folgende Funktionalitäten existieren bereits und sollen nach Möglichkeit wiederverwendet werden:

- Auslesen der Digikam-Datenbank.
- Auslesen der Face Regions.
- Zuordnung von Gesichtern zu den in "config.toml" definierten Personen.
- Qualitätsprüfung der Bilder und Gesichter.
- Auswahl von X Bildern pro Quartal und Person.
- Konfigurierbare Bildanzahl X in "config.toml".
- Bestehende Face-Morphing-Funktionalität.
- Bestehende Videoerstellung und Videoexport.

Vermeide redundante Implementierungen. Verwende bestehende Module, Klassen, Funktionen und Datenstrukturen. Nutze Parallelisierung, wo es sinnvoll ist. Es werden hunderte Bilder verarbeitet.

Ermittle zunächst den aktuellen Datenfluss von der Digikam-Datenbank bis zum fertigen Video.

2. Neue Betriebsart

Es soll zwischen zwei Modi umgeschaltet werden können:

- "face_movie": bisheriges Verhalten unverändert.
- "average_face": neue Funktionalität.

Die Auswahl erfolgt über einen neuen Eintrag in "config.toml", beispielsweise:

[video]
mode = "average_face"  # face_movie oder average_face

Passe die Konfigurationsstruktur an die bereits vorhandenen Konventionen des Repositories an.

Der bisherige Modus muss weiterhin vollständig funktionieren. Bestehende Konfigurationen sollen möglichst ohne Anpassungen kompatibel bleiben.

3. Erstellung der Durchschnittsgesichter

Die bereits vorhandene Auswahl von X Bildern pro Quartal und Person wird unverändert weiterverwendet.

Für das Checken der Qualität gibt es bereits sehr gute Checks und "exclusion reasons". Diese am besten auch hier nutzen.

Diese ausgewählten und bereits qualitätsgeprüften Gesichter/Bilder je Quartal fließen in ein Durchschnittsgesicht. Der Zeitrahmen für das Durchschnittsgesicht wird in der Config gesetzt und kann "quarter year" "half year" oder "full year" sein. Richte dich hier nach dem Datum der Fotos, insbesondere der ersten und letzten Fotos. So wird vermieden, dass ein "Jahr" z.B. erst im Oktober beginnt und nur wenige Fotos hat. Besser wäre, in dem Oktober-Fall, dass das Jahr dann einfach von Oktober beginnt und im folgenden September endet. Das muss nicht ganz strikt so umgesetzt werden - aber einfach eine Lösung haben, dass manche Bilder aus nur sehr wenigen Fotos berechnet werden.

Es kann Szenarien geben, dass es zeitlich Gaps in den verfügbaren Zeiträumen der Fotos gibt. Also Quartale oder gar Jahre ohne Fotos. Das ist ok. Hier dann schauen, ob trotzdem genug Fotos vorhanden sind, für ein Durchschnittsgesicht.


Geometrische Ausrichtung

Vor der Mittelwertbildung müssen die Gesichter geometrisch ausgerichtet werden.

Dazu:
- Gesichtserkennung bzw. vorhandene Face Regions verwenden.
- Gesichtslandmarks bestimmen oder bereits vorhandene Landmark-Daten wiederverwenden.
- Gesichter auf ein gemeinsames Koordinatensystem ausrichten.
- Augen, Nase, Mund und Kieferlinie berücksichtigen.
- Unterschiedliche Skalierungen und Positionen normalisieren.

Verwende eine geeignete geometrische Transformation, beispielsweise Similarity Alignment und Delaunay-Triangulation mit Piecewise Affine Warping.

Berechnung des Durchschnittsgesichts

Für jedes "quarter year"/"half year"/"full year":

1. Ausgewählte Gesichter geometrisch ausrichten (checken, ob es hierfür nicht schon Code gibt).
2. Gemeinsame Landmark-Geometrie bestimmen (checken, ob es hierfür nicht schon Code gibt).
3. Alle Gesichter auf diese Geometrie warpen (checken, ob es hierfür nicht schon Code gibt).
4. Pixelwerte der ausgerichteten Gesichter mitteln.
5. Ein hochauflösendes Durchschnittsgesicht erzeugen.

Berücksichtige dabei:

- Robuste Behandlung unterschiedlicher Beleuchtung.
- Vermeidung von Geisterbildern und Doppelkonturen.
- Einheitliche Ausgabeauflösung.
- Sinnvolle Behandlung fehlender oder fehlerhafter Gesichter.
- Personen können Brillen tragen auf den Fotos.

Das Durchschnittsgesicht soll möglichst scharf und natürlich aussehen.

Vermeide unnötige Glättung und künstliche Verschönerung.

4. Morphing zwischen den "quarter year"/"half year"/"full year"

Die erzeugten Durchschnittsgesichter werden chronologisch sortiert.

Zwischen zwei aufeinanderfolgenden Durchschnittsgesichtern ("quarter year"/"half year"/"full year") wird ein fließender Morphing-Übergang erzeugt.

Wichtig:
- Nicht nur Crossfading verwenden.
- Gesichtslandmarks zwischen den beiden Gesichtern interpolieren.
- Die Gesichtsgeometrie kontinuierlich verformen.
- Die Bildinhalte entsprechend warpen.
- Anschließend die beiden gewarpten Bilder mit einem interpolierten Gewicht überblenden.

Verwende möglichst die bereits vorhandene Morphing-Implementierung des Repositories.

Ziel ist ein natürlicher Übergang, bei dem sich die Gesichtszüge kontinuierlich verändern.

Die Anzahl der Zwischenframes, Framerate und Übergangsdauer sollen sich an den bereits vorhandenen Videoeinstellungen orientieren. Siehe auch config.toml.

5. Videoerstellung

Die bestehende Video-Pipeline soll wiederverwendet werden.

Das Ergebnis soll ein normales Video sein, das:

- Mit dem ersten Quartalsdurchschnittsgesicht beginnt.
- Alle weiteren Quartalsgesichter chronologisch durchläuft.
- Zwischen den Quartalen flüssige Morphing-Übergänge zeigt.
- Das letzte Durchschnittsgesicht ausreichend lange zeigt.
- Die bestehende Videoauflösung und Framerate berücksichtigt.

Wenn bereits Funktionen für Titel, Jahreszahlen, Audio oder Encoding existieren, sollen diese nach Möglichkeit weiterverwendet werden.

Optional können Jahres- und Quartalsangaben eingeblendet werden.

6. Fehlerbehandlung und Sonderfälle

Berücksichtige insbesondere:

- Quartale ohne ausreichend viele geeignete Bilder. (Siehe Anmerkungen unter 3. Erstellung der Durchschnittsgesichter oben)
- Fehlende Quartale zwischen zwei vorhandenen Zeiträumen. (Siehe Anmerkungen unter 3. Erstellung der Durchschnittsgesichter oben)
- Fehlende Gesichtslandmarks.
- Unterschiedliche Gesichtsausrichtungen.
- Stark abweichende Perspektiven.
- Einzelne fehlerhafte Bilddateien.

Quartale ohne brauchbare Gesichter dürfen den gesamten Prozess nicht abbrechen lassen.

Für die Anzahl an Gesichtern pro Quartal gibt es bereits eine Option in der Config.toml.

Bei fehlenden Quartalen sollen nur tatsächlich vorhandene Durchschnittsgesichter verarbeitet werden.

7. Konfiguration

Nutze bestehende Einstellungen, wo möglich.

Neue Einstellungen nur dort einführen, wo sie tatsächlich notwendig sind.

Mögliche zusätzliche Optionen:

[video]
mode = "average_face"

Keine unnötigen Duplikate bestehender Parameter für Auflösung, Framerate oder Bildanzahl einführen.

8. Tests

Ergänze Tests für:

- Berechnung eines Durchschnittsgesichts.
- Geometrische Ausrichtung.
- Morphing zwischen zwei Durchschnittsgesichtern.
- Quartale mit fehlenden oder unzureichenden Bildern.
- Umschaltung zwischen "face_movie" und "average_face".
- Rückwärtskompatibilität des bisherigen Modus.

Im Ordner tests\sample_images gibt es eine kleine Zahl an Testbildern, die du verwenden kannst.

9. Implementierungsprinzipien

- Bestehende Architektur respektieren.
- Bestehende Funktionalität wiederverwenden.
- Keine unnötigen neuen Dependencies.
- Keine parallele Implementierung bereits vorhandener Funktionen.
- Saubere Trennung zwischen Durchschnittsgesicht-Berechnung und Videoerstellung.
- Gut nachvollziehbare Logs. (Sehr gerne das benutzen, was es schon gibt oder sehr eng dran)
- Typisierung und Code-Stil des bestehenden Repositories beachten.
- Keine Änderungen am bisherigen "face_movie"-Verhalten.
- Es werden hunderte Bilder verarbeitet werden. Es stehen 10-20 CPU Kerne zur Verfügung. Parallelisiere, wo es Sinn ergibt. (Das wird im bestehenden Code auch schon gemacht.)
- Berücksichtige AGENTS.md.

10. Abschluss

Implementiere das Feature vollständig.

Führe die vorhandenen Tests sowie die neuen Tests aus.

Dokumentiere unter /agent_plans (possibly outdated)/ in einer eigenen PLAN-Datei (siehe AGENTS.md):

- Welche Dateien geändert wurden.
- Welche neuen Module oder Funktionen entstanden sind.
- Welche Konfigurationsparameter neu sind.
- Wie der neue Modus aktiviert wird.
- Welche Einschränkungen oder Qualitätsprobleme noch bestehen.

Gib außerdem eine kurze Einschätzung, ob die erzeugten Durchschnittsgesichter für ein hochwertiges, natürlich wirkendes Morphing-Video geeignet sind.