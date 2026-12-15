# Local AI Creative Studio 1.38.0

Workstation creativa AI **local-first**: libri, fumetti, voce, musica, video, animazione e videogiochi
partendo da una conversazione, con motori open source installati sul tuo PC. Nessun servizio a pagamento richiesto.

## Cosa fa, da un'idea al prodotto finito

- **Libro**: scaletta (personaggi, archi, capitoli con beat), capitoli scritti, copertina illustrata, DOCX, PDF di
  stampa, EPUB e audiolibro MP3 con voce narrante.
- **Fumetto**: sceneggiatura, tavole disegnate con personaggi coerenti, lettering, PDF, CBZ e PDF di stampa.
- **Film e storia animata**: sceneggiatura, inquadrature con narrazione, immagini animate con movimenti di camera
  (su qualsiasi PC, anche AMD o solo CPU) o video veri con una GPU NVIDIA, voce narrante, colonna sonora, sottotitoli
  italiani, MP4.
- **Regalo personalizzato**: libro illustrato o fumetto con protagonista una persona vera (nome, carattere, manie,
  occasione, dedica e foto per la somiglianza), pronto da stampare.
- Musica, audio e podcast, videogiochi (Godot), Regia unica a parole.

## Installazione (Windows 10/11, 64 bit)

1. Estrai lo zip in una cartella (anche dentro OneDrive: motori, modelli e dati vanno comunque in
   `%LOCALAPPDATA%\LocalAICreativeStudio`, fuori dalla sincronizzazione).
2. Esegui **INSTALLA.bat** e scegli i profili dal menu. Non servono Python, Git o privilegi di amministratore:
   l'installer scarica tutto dalle fonti ufficiali e verifica lo SHA-256 di ogni file.
3. Avvia dal collegamento **Local AI Creative Studio** sul Desktop o nel menu Start.

Lo Studio si apre come **applicazione desktop** con una finestra propria: nessun browser e nessun file .bat da
aprire a mano. All'avvio la finestra mostra i servizi che partono (Ollama, ComfyUI, backend, worker), poi passa da
sola allo Studio. L'icona nell'area di notifica offre: apri lo Studio, stato dei servizi, apri nel browser,
cartella dei log, riavvia i servizi non attivi, esci. Chiudendo la finestra tutti i servizi si arrestano in ordine
(oppure, se lo scegli, l'app resta nell'area di notifica).

- Se un servizio cade, il supervisore lo riavvia; se il backend non risponde la finestra mostra lo stato dei
  servizi e rientra da sola nello Studio appena torna disponibile.
- Dopo una chiusura anomala (crash, spegnimento) il successivo avvio arresta i processi rimasti attivi, controlla
  l'integrita del database e riprende i lavori interrotti.
- Serve **Microsoft Edge WebView2 Runtime** (gia presente in Windows 11 e quasi sempre in Windows 10): se manca,
  INSTALLA lo installa dal programma ufficiale Microsoft. Senza WebView2 lo Studio si apre nel browser.
- Il collegamento "modo diagnostica" nel menu Start avvia lo stesso Studio con la finestra di testo del supervisore.

| Profilo | Contenuto | Spazio indicativo |
| --- | --- | --- |
| CORE / BOOK | App, Ollama + LLM (Qwen3), embedding, FFmpeg | ~10 GB |
| COMIC | + ComfyUI, SDXL, IP-Adapter (identita personaggi) | +16 GB |
| AUDIO | + Piper e voci italiane, Chatterbox (voci espressive e clonazione con consenso), ComfyUI + Stable Audio 3 Small SFX (effetti, Foley, ambienze) | +16 GB |
| MUSIC | + ComfyUI, ACE-Step (brani completi), Demucs (stems) | +14 GB |
| VIDEO | + ComfyUI, Wan 2.1 T2V 1.3B, Wan 2.2 TI2V 5B (immagine → video), Wan 2.1 VACE 1.3B (riferimento), SDXL + IP-Adapter (storyboard) | +45 GB |
| ANIMATION | VIDEO + ControlNet OpenPose SDXL (model sheet e pose), Rhubarb Lip Sync, Blender opzionale (winget) | +4 GB |
| GAME | + Godot 4.7.2 | +0,2 GB |
| COMPLETE | Tutto | ~60 GB |

Opzioni utili:

```
INSTALLA.bat -Profili COMPLETE -Silenzioso
INSTALLA.bat -Profili CORE,COMIC -CartellaModelli D:\ModelliAI -Autore "Nome Cognome"
INSTALLA.bat -ProfiloHardware balanced
INSTALLA.bat -Profili APP -Silenzioso      solo l'applicazione, senza motori AI (prova o PC senza GPU)
```

## Aggiornamento

Come per la SV Suite: estrai la nuova release in una cartella nuova e lancia **AGGIORNA.bat** da li.
L'aggiornamento arresta lo Studio, crea un backup verificato (database + asset), aggiorna motori e modelli
cambiati nel manifest, applica le migrazioni del database in transazione ed esegue l'autotest.
Se l'autotest fallisce, la nuova versione non viene attivata.

```
AGGIORNA.bat                                       aggiorna cio che e installato
AGGIORNA.bat -Profili MUSIC,VIDEO                  aggiunge profili
AGGIORNA.bat -SpostaDati models -Destinazione E:\Modelli   sposta i modelli su un altro disco (verifica SHA-256)
AGGIORNA.bat -Rollback                             torna alla versione precedente
```

**DISINSTALLA.bat** distingue motori, modelli e progetti: i progetti non vengono mai cancellati senza
digitare esplicitamente `ELIMINA`. `DISINSTALLA.bat -Silenzioso` usa le scelte predefinite (rimuove motori e cache,
conserva modelli e progetti) senza domande; l'esito resta in `logs\uninstall.log` nella cartella dati.

### Release firmate

Ogni release ufficiale contiene `RELEASE_MANIFEST.json` (SHA-256 di ogni file) e `RELEASE_MANIFEST.sig` (firma
RSA-3072). INSTALLA e AGGIORNA verificano firma e file prima di toccare qualsiasi cosa: un file modificato, mancante
o aggiunto blocca l'operazione. AGGIORNA usa la chiave della versione gia installata, quindi un pacchetto alterato
non puo portarsi dietro una chiave falsa. Impronta della chiave ufficiale:

    119F:6819:8D71:A9F4:4072:4387:0992:EE8A

Una copia di sviluppo presa da GitHub non e firmata: si installa solo con `-ConsentiNonFirmata`.

## Requisiti minimi e consigliati

| | Minimo | Consigliato | Qualita |
| --- | --- | --- | --- |
| Profilo hardware | Basic | Balanced | Quality |
| Sistema | Windows 10/11 64 bit | Windows 11 | Windows 11 |
| RAM | 16 GB | 32 GB | 32-64 GB |
| GPU | nessuna (LLM e immagini su CPU, lenti) | NVIDIA 8 GB (es. RTX 4060/5070 Laptop) | NVIDIA 12-16 GB |
| Video, musica, animazione | non disponibili su CPU | si (video Wan 1.3B al limite) | si |
| Spazio disco | CORE 8 GB, BOOK 8 GB | COMIC 29 GB, VIDEO 48 GB | COMPLETE 75 GB |

AMD/Intel con DirectML: profilo Basic completo, immagini al limite; video e musica richiedono CUDA (o ROCm su Linux).
La matrice completa per classi di hardware e in `installer/compatibility.json` e nella pagina **Modelli e hardware**;
i valori sono stime finche il collaudo del profilo non li misura sulla tua macchina.

## Collaudo sui PC reali (fase P12)

La pagina **Collaudo** (barra in alto e dashboard) verifica lo Studio end-to-end su questo PC con i motori veri e
produce un rapporto da inviare. Si sceglie il banco di prova (portatile MSI con NVIDIA, desktop Ryzen con RX 6600,
PC terzo); la pagina propone quello adatto all'hardware rilevato.

- **Scenari automatici** (con lo Studio aperto): core e backup, hardware e modelli, libro, fumetto, voce e audio,
  musica, film, animazione, videogioco, dipendenze, regia. Ogni scenario crea un progetto "[Collaudo]", produce
  risultati veri e li verifica: PDF (pagine), EPUB, DOCX e CBZ (struttura), immagini (dimensioni, non vuote), audio
  (durata, loudness, true peak), video (tracce, durata, QC). Registra tempi e picco di VRAM (NVIDIA).
- **Il tuo giudizio**: per i risultati creativi apri i file e scegli APPROVA o DA RIFARE con una nota; senza giudizio
  lo scenario non conta come accettato.
- **Passi guidati** con controllo automatico: rete staccata (poi la verifica offline con le generazioni pesanti),
  SSD esterno spostato, scollegato e ricollegato, avvio da LACS.exe, riavvio automatico del worker, recovery dopo
  una chiusura forzata, installazione, aggiornamento e disinstallazione con reinstallazione.
- **Esiti**: superato, non superato, bloccato (manca un motore o un modello: va installato), limite dichiarato
  (l'hardware non e adatto e lo Studio lo dice: vale come superato), saltato (con il motivo).
- **Rapporto**: GENERA IL RAPPORTO crea uno zip con rapporto PDF e JSON (con SHA-256), campioni ridotti dei risultati
  (immagini a 768 px, 20 s di audio, 8 s di video) e diagnostica senza dati personali, in
  `exports\collaudo` dentro la cartella dati.
- **Matrice di accettazione**: importa i rapporti degli altri PC; per ogni fase P0-P11 mostra se il gradino E2E e
  superato su tutti i banchi. La P12 e completa con i tre banchi accettati.

Prima di iniziare la pagina controlla **motori e modelli**: per ogni scenario dice cosa manca su questo PC e quali
profili installare (`AGGIORNA.bat -Profili ...`), cosi il collaudo non si ferma a meta.

Il ciclo di installazione di un PC terzo (installazione pulita, collaudo automatico, aggiornamento, disinstallazione
conservando i dati, reinstallazione) gira anche a ogni modifica nella CI su una macchina Windows pulita.

In alternativa, con lo Studio aperto, `COLLAUDO.bat` esegue gli scenari automatici e salva lo zip del rapporto sul
Desktop (i passi guidati e i giudizi restano nella pagina).

## Regia: modifiche a parole su tutto il progetto

La pagina **Regia** (prima voce della barra degli studi, e pulsante in evidenza nella dashboard) e una chat in
italiano che coordina tutti gli studi. Scrivi per esempio "nel film allunga la scena del faro e fai la musica piu
triste": la regia prepara un **piano** con le azioni sugli studi (scena allungata, nuova versione del brano,
anteprima del film), gli elementi che diventeranno da aggiornare e i minuti GPU stimati. **Nulla cambia finche non
confermi**; puoi escludere singole azioni. Dopo la conferma il lavoro va in coda e vedi lo stato di ogni azione; il
montaggio mantiene rifilature e transizioni e l'anteprima del film si rifa da sola. Ogni piano applicato si puo
**annullare** (testi, inquadrature, personaggi, vignette e montaggio tornano com'erano; i file generati restano in
libreria). Il modello locale sceglie solo tra le azioni previste e solo su elementi che esistono nel progetto; se
Ollama non e avviato, un pianificatore a regole capisce le richieste piu comuni (allunga/accorcia una scena, musica
piu triste/allegra/cupa/tesa, aggiorna tutto).

## Dischi, offline e backup

Dalla pagina **Dischi e offline**:

- **Dischi**: dove stanno database, asset, export, backup, cache, modelli e motori, su quale unita e con quanto
  spazio. Ogni categoria (tranne database e log) si sposta su un altro disco: i file vengono copiati, verificati
  uno per uno con SHA-256 e solo allora si usa la nuova cartella; l'originale resta finche non lo elimini tu. Prima
  di spostare puoi provare la cartella: scrittura, latenza, velocita e blocchi di SQLite (utile per i NAS).
- **Disco scollegato**: la categoria risulta "scollegata", nulla viene scritto altrove e nulla viene cancellato; lo
  Studio si avvia lo stesso, i lavori che ne hanno bisogno aspettano e ripartono quando il disco torna. Se il disco
  torna con un'altra lettera (E: diventa F:) la pagina lo trova e propone RICOLLEGA, con conferma.
- **Verifica offline**: prova reale di Chat, RAG, Libro, Fumetto, Audio, Musica, Video, Animazione, Gioco, Export,
  Backup e Ripristino con la rete bloccata; ogni tentativo di connessione esterna viene segnalato. Le generazioni
  pesanti si eseguono solo se lo chiedi.
- **Modalita offline**: lo Studio non apre connessioni verso Internet (proxy compresi); i download dei modelli sono
  disattivati e i motori partono con Hugging Face in modalita offline.
- **Backup automatici**: un backup quando ci sono modifiche (ogni 24 ore per default) e una prova di ripristino
  settimanale in una cartella temporanea: integrita del database, chiavi esterne, conteggi e asset. Se i backup sono
  sullo stesso disco dei dati la pagina lo segnala. Con il disco degli asset scollegato il database si salva comunque.

## Hardware

Il programma rileva CPU, RAM, GPU, VRAM dedicata e backend disponibili (CUDA, DirectML, CPU) e sceglie i modelli:

| Profilo | Quando | LLM | Immagini | Video/Musica |
| --- | --- | --- | --- | --- |
| basic | senza GPU adatta | qwen3:8b | SDXL (lento) | sconsigliati |
| balanced | NVIDIA >= 8 GB (es. RTX 5070 Laptop) | qwen3:8b | SDXL | Wan 2.1 1.3B, ACE-Step |
| quality | NVIDIA >= 12 GB, 32 GB RAM | qwen3:8b | SDXL / FLUX | come sopra |

Modelli Ollama ammessi: `qwen3:8b` (scrittura, regia), `nomic-embed-text` (memoria semantica); `gpt-oss:20b` e
`qwen3-coder:30b` si possono scegliere da Sistema > Impostazioni. Se sul PC c'e gia un archivio Ollama lo Studio usa
quello e non riscarica i modelli presenti.

AMD/Intel su Windows usano DirectML: funziona ma e piu lento e va validato sul banco di prova (es. Ryzen + RX 6600).

Dalla pagina **Modelli e hardware** (barra in alto o dashboard):

- **Modelli**: per ogni modello nome, motore, stato, versione, dimensione, VRAM e RAM stimate, licenza, SHA-256,
  percorso, workflow e profili che lo usano. Installa, aggiorna, verifica (file corrotti o modificati) e rimuovi
  senza toccare cartelle: i pesi di Hugging Face si scaricano con lo SHA-256 pubblicato verificato, i modelli
  Ollama con `pull`. La rimozione di un modello usato da un workflow predefinito chiede conferma.
- **Hardware e profili**: macchina rilevata, profili Basic/Balanced/Quality con esito e motivi, e **collaudo**
  (CPU, disco, FFmpeg, token/s dell'LLM, tempo di un'immagine SDXL). Un profilo e "collaudato su questa macchina"
  solo dopo che le prove richieste sono passate su questo hardware (impronta di CPU, RAM, GPU e driver).
- **Compatibilita**: esito di ogni workflow e modello su questa macchina (compatibile, al limite, insufficiente,
  non supportato, con il ripiego su CPU) e matrice per classi di hardware (`installer/compatibility.json`).
- **Risorse**: prima di ogni generazione ComfyUI una verifica preventiva blocca con una spiegazione cio che non puo
  girare (o avvisa soltanto, se preferisci); i lavori GPU passano da una coda (uno alla volta per default) e la
  VRAM si libera con un clic o dopo ogni lavoro.

I requisiti dei modelli sono stime del manifest finche il collaudo non li conferma (sez. 38 e 44 del documento master).

## Cosa produce ogni vertical in questa release

| Vertical | Output reale | Motore |
| --- | --- | --- |
| Libro | Book Editor, Story Architect, scrittura per beat, versioni, revisione (continuita, struttura, stile, redazione, bozze), PDF di stampa impaginato con preflight, DOCX, EPUB, copertine ebook e stampa | Ollama + ComfyUI (illustrazione) |
| Fumetto | 8 formati editoriali (comic USA, BD, manga B6/A5, graphic novel...), 12 gabbie con tagli obliqui, splash a vivo, doppie pagine, lettura manga; lettering professionale (balloon, pensiero, urlo, sussurro, didascalie, SFX) con auto-lettering dalla sceneggiatura; QA visivo; PDF di stampa 300 dpi con abbondanza, crocini e TrimBox; PDF digitale e CBZ con ComicInfo; copertine | Ollama (+ Qwen2.5-VL per il QA identita) + ComfyUI/SDXL |
| Voce/Audio | Audio Studio: Voice Registry, casting con provini e proposta dell'LLM, clonazione della voce con consenso, coerenza tra take, dialoghi a piu voci dalle scene, effetti/Foley/ambienze generati o importati con cue sheet dalle scene, mixer multitraccia (gain, pan, fade, loop, mute/solo, ducking), mastering su preset (podcast, audiolibro ACX, EBU R128, streaming, film), stems, QC completo (loudness, true peak, clipping, silenzi, rumore di fondo), mix sotto il video | Piper + Chatterbox + Stable Audio 3 (ComfyUI) + FFmpeg |
| Musica | Music Create Studio: Simple/Custom con testo generato, varianti, libreria con preferiti; analisi (BPM, tonalita, struttura); timeline per sezioni modificabile; Replace di una sezione o di un intervallo e Extend prima/dopo con ACE-Step (repaint su maschera temporale, cucitura a dissolvenza); crop, fade, split, master; stems Demucs e mix (volume, pan, muto/solo) che ricompone il brano; versioni con lineage e confronto A/B a loudness pareggiata; export MP3/WAV/FLAC | ACE-Step (ComfyUI) + Demucs + FFmpeg |
| Film/Animazione | Film Studio: sceneggiatura in formato standard (editor, generazione dalla storia, import/export Fountain, PDF Courier 12 con stima pagine/minuti); shot list con grammatica cinematografica (campo, angolo, movimento, obiettivo, durata, transizione); storyboard SDXL con PDF; generazione testo → video, immagine → video dal fotogramma dello storyboard e video da riferimento del personaggio; timeline con proxy 360p e filmstrip, rifilature, divisione, spostamento, transizioni (dissolvenze, tendine, iris), cartelli di testo, montaggio grezzo dalla shot list; anteprima veloce; master su preset (web 1080p, 720p, verticale 9:16, quadrato, film -24 LKFS) con QC video (risoluzione, neri, fermi immagine, sincronia, silenzi, loudness) | Wan 2.1/2.2 + VACE + SDXL (ComfyUI) + FFmpeg |
| Animazione | Animation Studio: Character Model Sheet (fronte, tre quarti, profilo, retro) con ControlNet OpenPose e identita IP-Adapter, expression sheet, pose sheet, bocche Preston Blair; ritaglio trasparente automatico; style lock (descrizione e seme) e palette lock (estrazione, conformazione, aderenza); background bible dalla sceneggiatura con PDF; scene a livelli (sfondo, personaggi, testi) animate per chiavi con curve; lip sync con Rhubarb o dall'energia della voce; keyframe; in-betweening AI tra keyframe (Wan 2.1 VACE) o immagine → video; animatic con timecode e voci; render delle inquadrature, montaggio e master riusando il Film Studio; QC dell'animazione | SDXL + ControlNet + IP-Adapter, Wan 2.1 VACE / Wan 2.2 (ComfyUI) + Rhubarb + FFmpeg |
| Videogioco | Game Studio: GDD (anche proposto dall'LLM), NPC, oggetti, nemici, missioni, alberi di dialogo con scelte e azioni, editor di livelli a griglia con generatori procedurali, ritratti per i dialoghi; progetti Godot 4 giocabili per 6 template (visual novel, point & click, RPG top-down, platform 2D, puzzle a casse risolvibile per costruzione, adventure) con HUD, inventario, missioni, dialoghi e salvataggio; QA statico (collisioni, raggiungibilita, risolvibilita, dialoghi, missioni, comandi) e in Godot headless (comandi, dialoghi, salvataggio) | Ollama + ComfyUI + Godot |
| Dipendenze e QC | Dependency Engine con invalidazione per aspetto (visivo, testo, audio), motivi e storico, analisi d'impatto prima della modifica, rigenerazione solo degli elementi da aggiornare, export legati alle fonti; QC cross-media per mezzo con metriche e soglie (testo, fumetto, audio, video con fps/durata/clip mancanti, animazione, gioco, coerenza tra media), storico dei controlli e rapporto PDF | motore interno + FFmpeg + Godot |
| Modelli e hardware | Model Manager (installazione, aggiornamento, verifica SHA-256, rimozione con avviso), compatibilita di modelli, workflow e profili con l'hardware rilevato, matrice di riferimento, collaudo dei profili su questa macchina, verifica preventiva delle risorse, coda GPU e rilascio della VRAM; barra di navigazione comune a tutte le pagine | motore interno + Hugging Face + Ollama + ComfyUI |
| Applicazione desktop | App Tauri 2 (WebView2) con finestra propria, area di notifica, istanza unica, avanzamento dell'avvio, stato dei servizi con log e riavvio, rientro automatico dopo un guasto, chiusura ordinata; Process Supervisor Go in modo desktop con API di controllo locale protetta da token, recovery dei processi orfani e chiusura se l'app termina | Tauri 2 / Rust + Go |

Quando un motore non e installato o non risponde, l'app lo dice e blocca la fase: **nessuna generazione viene simulata**.
Non ancora disponibili (roadmap P12): collaudo E2E finale su MSI, Ryzen e un PC terzo; cloud opzionale dopo la prima release.

## Struttura

```
backend/app/        API FastAPI, Provider Layer (providers/), pipeline, writer, voice, music, video_gen, screenplay, storyboard, media, proxies, video_qc, animation, anim_art, anim_render, dependencies, quality, game_design, game_builder, game_qa, model_manager, compat, resources, backup, hardware
backend/godot_runtime/ runtime GDScript dei giochi (stato, dialoghi, HUD, livelli, QA)
backend/static/     interfaccia web (Progetti, Book Editor, Board, Audio Studio, Music Studio, Film Studio, Animation Studio, Game Studio, Dipendenze e QC, Studio Video, Sistema, Modelli e hardware, Batch, Chat, Avanzato)
database/migrations SQLite + FTS5, migrazioni transazionali
workflows/library/  workflow ComfyUI versionati (SDXL, IP-Adapter, Wan 2.1 T2V, Wan 2.2 I2V, Wan 2.1 VACE, model sheet OpenPose, in-betweening VACE, ACE-Step e ACE-Step repaint, Stable Audio 3 SFX)
installer/          INSTALLA/AGGIORNA/DISINSTALLA (PowerShell 5.1), manifest componenti con requisiti e matrice di compatibilita
tools/              firma delle release (release_sign.py)
launcher/           Process Supervisor in Go -> bin/StudioLauncher.exe (modo console e modo desktop con API di controllo)
desktop/            app desktop Tauri 2: core/ (client del supervisore) e app/ (finestra, area di notifica) -> bin/LACS.exe
tests/              pytest (cartelle temporanee, mai i dati reali)
assets/fonts/       EB Garamond, Montserrat, Comic Neue, Bangers, Courier Prime (OFL) per libri, fumetti e sceneggiature
```

## Sviluppo

```
pip install -r requirements-dev.txt
python -m pytest -q                      # tutti i test
python -m pytest -q -m "not engine"      # senza FFmpeg
cd launcher && go test ./...           # supervisore: API di controllo, riavvii, recovery, arresto
cd desktop && cargo test                 # app desktop (con LACS_TEST_LAUNCHER/PYTHON/APP_ROOT anche col backend vero)
desktop/build-windows.sh                 # bin/LACS.exe, bin/WebView2Loader.dll e bin/StudioLauncher.exe
```

I dati di sviluppo si separano con la variabile `LACS_HOME`. Licenze: vedi `LICENZE_COMPONENTI.md`.
