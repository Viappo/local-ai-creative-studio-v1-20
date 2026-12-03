# Local AI Creative Studio - Beta
Author: Stefano Viappiani

Beta integrata e incrementale. Include Core Platform, SQLite WAL/migrations, Project Manager, Asset Manager, Story Bible, Character/Location canon, FTS5 memory, change-set, job queue + worker persistente, review gates, quality checks, backup SQLite, audit, health dashboard, Ollama structured planning, ComfyUI local adapter, FFmpeg adapter, Godot scaffold/check, pipeline registry e deliverable.

## Installazione Windows
1. Estrarre lo ZIP in una cartella nuova.
2. Eseguire INSTALLA_BETA.bat.
3. Eseguire AVVIA_STUDIO.bat.
4. Per funzioni AI installare/avviare Ollama e un modello compatibile configurato. Per workflow visuali avviare ComfyUI locale su 127.0.0.1:8188 con workflow/modelli compatibili. FFmpeg e Godot vengono rilevati dalla dashboard.

## Pipeline beta
- Libro: struttura, memoria, Story Bible, jobs, quality gate, DOCX e PDF.
- Fumetto: struttura, asset immagini, review gates, comic preview HTML; l'inferenza immagini richiede un workflow ComfyUI API reale e modelli locali compatibili.
- Film/Animazione: struttura, code testo/immagine/video/audio/render, manifest di produzione; rendering generativo dipende dai workflow locali installati.
- Musica/Audio: coda audio e manifest; generazione dipende dal motore locale configurato.
- Videogioco: struttura, code, progetto Godot minimale esportabile come sorgente ZIP e validazione headless quando Godot e disponibile.

La beta non dichiara che un modello locale produce automaticamente contenuti commercial-ready senza revisione. Implementa invece il flusso applicativo, gli adapter e gli artefatti necessari per produzione incrementale e verificabile.

## Personalizzazione stile prodotto regalo
La beta include ora un profilo di personalizzazione con nome protagonista, tratti, peculiarita, occasione, note, titolo/sottotitolo copertina, foto/asset di riferimento tramite Asset Manager e Visual Identity. Il modulo fumetto crea pagine/pannelli strutturati e compone tavole da asset generati o caricati. Per la vera generazione AI delle immagini, il workflow deve essere un workflow ComfyUI API reale compatibile con i modelli locali installati.

## Generatore visuale fumetti
Il generatore usa ComfyUI self-hosted: registra workflow API, applica binding dinamici per prompt/negative/seed/dimensioni, carica una foto di riferimento quando il workflow espone reference_image, invia /prompt, monitora /history/{prompt_id}, recupera l'immagine con /view, registra hash e provenienza nell'Asset Manager e collega l'asset alla vignetta. Nessun workflow o modello commerciale viene simulato o redistribuito.
