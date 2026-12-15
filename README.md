# Maybaum Custom Nodes

ComfyUI-Nodes für Text-, Bild- und Videogenerierung über OpenRouter und fal, dazu Upscaling, Inpainting und Frame-Interpolation über fal.

Die Nodes nutzen kostenpflichtige Cloud-Dienste. Es braucht ein eigenes Konto mit API-Key bei OpenRouter, fal oder beiden.

## Installation

Im ComfyUI-Manager nach «Maybaum Nodes» suchen und installieren, oder:

```bash
comfy node install maybaum-nodes
```

Oder manuell:

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/maybaum-ag/maybaum-nodes.git
```

ComfyUI neu starten. Die Nodes erscheinen in der Kategorie «Maybaum». Getestet mit ComfyUI v0.45.5.

## API-Keys

1. Key erstellen bei [OpenRouter](https://openrouter.ai/settings/keys) oder [fal](https://fal.ai/dashboard/keys).
2. Node «OpenRouter API Key» oder «fal API Key» einfügen, «Manage keys» klicken.
3. Alias wählen (z. B. `projekt-a`), Key einfügen, «Verify and save».
4. Ausgang «API Key» an die Nodes desselben Anbieters anschliessen.

Keys bleiben nur im Arbeitsspeicher und müssen nach jedem Neustart neu eingefügt werden. Im Workflow steht nur der Alias. Keys nie in ein Textfeld einer Node schreiben.

## Nodes

Alle Nodes laden ihre Modellliste live vom Anbieter. Jede Node zeigt nur die Optionen, die das gewählte Modell unterstützt, «auto» bedeutet: Standard des Modells. Eingänge, die das Modell nicht nutzt, heissen «(not used)», nötige «(required)». Passt ein verbundener Eingang nicht zum Modell, bricht ComfyUI vor dem Start ab, bevor Kosten entstehen.

Oben rechts auf der Node stehen die geschätzten Kosten für die aktuellen Einstellungen und nach einem Run dessen Kosten («last run»). Bei OpenRouter sind das die abgerechneten Kosten, bei fal Einheitspreis mal Menge, da fal keine Kosten pro Run meldet. fal-Preise erscheinen erst, wenn ein fal-Key geladen ist. Der Ausgang `info` enthält Alias, Modell, Dauer und Kosten des Runs.

Manche Modelle laufen bei OpenRouter nur mit einem eigenen Key des Modellanbieters (BYOK). Die OpenRouter-Nodes melden das beim Run.

### OpenRouter API Key, fal API Key

Wählen den Alias eines geladenen Keys. «Manage keys» fügt Keys hinzu, prüft sie beim Anbieter und entfernt sie. Der Ausgang passt nur an Nodes desselben Anbieters.

### OpenRouter LLM

Textgenerierung mit den Sprachmodellen von OpenRouter, z. B. Claude, GPT, Gemini.

- **Eingänge:** Prompt, System-Prompt, Bilder (beliebig viele, jedes auch als Batch), Video.
- **Optionen je nach Modell:** Reasoning-Aufwand, Temperatur, maximale Tokens, Seed, JSON-Ausgabe.
- **Ausgänge:** Text, `info` mit Tokens.

Die Kosten oben rechts sind der Preis pro Million Tokens für Eingabe und Antwort.

### OpenRouter Image

Bildgenerierung über die Bild-Modelle von OpenRouter.

- **Eingänge:** Prompt, Referenzbilder (beliebig viele, jedes auch als Batch).
- **Optionen je nach Modell:** Seitenverhältnis, Auflösung, Qualität, Ausgabeformat, Seed, transparenter Hintergrund, Anzahl Bilder.
- **Ausgänge:** Bild, `info`, Maske der Transparenz.

### OpenRouter Video

Videogenerierung über die Video-Modelle von OpenRouter.

- **Eingänge:** Prompt, Start- und Endbild, Referenzbilder.
- **Referenzvideo geht nicht:** OpenRouter nimmt Referenzvideos nur als öffentliche HTTPS-URL an. Ist eines angeschlossen, bricht der Node vor dem Lauf ab. Für Seedance mit Referenzvideo den Node fal Video verwenden.
- **Optionen je nach Modell:** Dauer, Auflösung, Seitenverhältnis, Audio, Seed.
- **Ausgänge:** Video, `info`.

### fal Image

Bildgenerierung und -bearbeitung über fal: Text-to-Image- und Edit-Modelle, z. B. Flux, Nano Banana, Seedream, Kontext.

- **Eingänge:** Prompt, Referenzbilder für Edit-Modelle.
- **Optionen je nach Modell:** Negativ-Prompt, Seitenverhältnis, Bildgrösse, Auflösung, Anzahl Bilder, Seed.
- **Ausgänge:** Bild, `info`, Maske der Transparenz.

### fal Video

Videogenerierung über fal: Text-to-Video-, Image-to-Video- und Reference-to-Video-Modelle, z. B. Seedance, Kling, Veo, MiniMax, Wan.

- **Eingänge:** Prompt, Start- und Endbild, Referenzbilder, Referenzvideos, Referenzaudio. Im Prompt als @Image1, @Video1, @Audio1 ansprechbar, je nach Modell.
- **Optionen je nach Modell:** Negativ-Prompt, Dauer, Seitenverhältnis, Auflösung, Audio, Seed.
- **Ausgänge:** Video, `info`.

### fal Image Upscale

Vergrössert Bilder. Jedes Bild eines Batches läuft einzeln.

- **Optionen je nach Modell:** Faktor, Modellvariante, Zielauflösung, Kreativität, Prompt.
- **Ausgänge:** Bild, `info`, Maske der Transparenz.

### fal Image Inpaint

Malt den maskierten Bereich neu. Maske im Masken-Editor von «Load Image» malen, weiss = neu malen. Jedes Bild eines Batches läuft einzeln.

- **Eingänge:** Bild, Maske, optional ein Referenzbild für Modelle wie Flux Kontext Inpaint.
- **Optionen je nach Modell:** Prompt, Negativ-Prompt, Stärke, Seed. `keep_unmasked` setzt das Ergebnis nur im maskierten Bereich ein, der Rest bleibt pixelgenau.
- **Ausgänge:** Bild, `info`.

### fal Video Upscale

Vergrössert Videos.

- **Optionen je nach Modell:** Faktor, Modellvariante, Zielauflösung, Kreativität, Prompt, Ziel-Bildrate.
- **Ausgänge:** Video, `info`.

### fal Video Interpolate

Erzeugt Zwischenbilder für eine höhere Bildrate oder Slow-Motion.

- **Optionen je nach Modell:** Modellvariante, Ziel-Bildrate, Zwischenbilder pro Bildpaar, Verlangsamung.
- **Ausgänge:** Video, `info`.

## Parallel ausführen

Einstellungen › Maybaum › «Run API nodes in parallel», standardmässig an.

- **An:** Alle OpenRouter- und fal-Nodes eines Workflows, die nicht aufeinander warten, laufen gleichzeitig. Mehrere Generierungen in einem Workflow nebeneinander aufbauen, statt sie einzeln in die Warteschlange zu stellen.
- **Aus:** Die Nodes laufen nacheinander, der Workflow wartet bei jeder Node, bis sie fertig ist.
- Einträge in der Warteschlange laufen in ComfyUI immer nacheinander, unabhängig von der Einstellung.
- Gleichzeitig laufen höchstens so viele Nodes, wie Python Threads zulässt: Anzahl CPU-Kerne plus 4, maximal 32. Weitere warten.
- Schlägt eine Node fehl oder wird der Lauf abgebrochen, brechen die übrigen beim nächsten Statusabruf ab. fal-Jobs werden dabei bei fal storniert. Laufende Uploads, Downloads und Text- oder Bild-Anfragen an OpenRouter laufen noch zu Ende. Bereits gestartete Jobs können Kosten verursachen.
- Wie viele Jobs ein Anbieter pro Key gleichzeitig annimmt, legt der Anbieter fest. Lehnt er ab, meldet die Node seinen Fehler.
- Die Einstellung ist kein Widget auf der Node, damit Umschalten keine bereits generierten Ergebnisse verwirft.

## Hintergrund-Jobs: Submit und Fetch

Für lange Videos, ohne die Warteschlange zu blockieren. Ein Lauf mit einer Submit-Node übergibt den Job an den Server und ist nach wenigen Sekunden fertig. Danach kann sofort der nächste Lauf starten.

- **Submit-Nodes:** fal Video (Submit), fal Video Upscale (Submit), fal Video Interpolate (Submit), OpenRouter Video (Submit). Gleiche Eingänge, Optionen und Prüfungen wie die normalen Nodes, Ausgang ist der Job.
- **Seitenleiste «Maybaum Jobs»:** Alle Jobs mit Status, Laufzeit, Kosten und Fehlern. Abbrechen, Vorschau, «Add Fetch node», Entfernen aus der Liste. Fertige und fehlgeschlagene Jobs melden sich zusätzlich mit einer Benachrichtigung.
- **Maybaum Fetch Video:** Lädt das Ergebnis eines fertigen Jobs für die Weiterverarbeitung. Die Liste zeigt fertige Jobs, neueste zuerst. Ist der Job noch nicht fertig, bricht ComfyUI vor dem Start mit einer Meldung ab.
- **Ergebnisse:** Der Server lädt jedes Ergebnis sofort nach `output/maybaum/<job>.mp4` herunter, auch wenn es nie geholt wird. Die Dateien werden nicht automatisch gelöscht. «Entfernen» nimmt einen Job nur aus der Liste, die Datei bleibt.
- **Einstellung:** Einstellungen › Maybaum › «Max parallel jobs», Standard 4, maximal 16. Weitere Jobs warten in der Liste.
- **Kosten:** Jeder Submit kostet sofort. Ein zweiter Run mit identischen Eingaben schickt keinen neuen Job ab, ComfyUI nimmt das Ergebnis aus dem Cache. Für eine neue Variante den Seed ändern oder auf «randomize» stellen. Dann schickt aber jeder Run des Workflows einen neuen Job ab, auch wenn er nur für die Fetch-Node gestartet wurde. Fetch darum in einem eigenen Workflow-Tab verwenden, oder die Submit-Node vorher stummschalten (Bypass).
- **Abbrechen:** fal-Jobs werden bei fal storniert. OpenRouter bietet kein Abbrechen, der Job kann dort weiterlaufen und Kosten verursachen. «Cancel current run» von ComfyUI betrifft die Hintergrund-Jobs nicht.
- **Neustart:** Die Job-Liste liegt in `user/maybaum_jobs.json`, ohne API-Keys. Jobs, die beim Anbieter schon angekommen sind, warten nach einem Neustart auf ihren Key. Sobald der Key für den Alias über «Manage keys» wieder geladen ist, laufen sie weiter. Jobs, die noch nicht beim Anbieter waren, werden als «Aborted» markiert.

## Datenschutz

Eingaben gehen an OpenRouter, fal und die jeweiligen Modellanbieter. Vertrauliche oder personenbezogene Inhalte nur verarbeiten, wenn das zulässig ist.

## Lizenz

GPL-3.0, wie ComfyUI. Siehe [LICENSE](LICENSE).
