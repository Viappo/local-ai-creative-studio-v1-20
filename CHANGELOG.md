# Changelog

## 1.22.0 - 4 dicembre 2026 - Fase P1 Libro

### Nuovo
- **Book Editor** (pagina dedicata): struttura per parti e capitoli con avanzamento, editor del capitolo con POV,
  obiettivo, conflitto, esito, beat; aggiunta, archiviazione, divisione, unione e riordino dei capitoli.
- **Story Architect**: dall'idea genera logline, personaggi con arco, sottotrame con capitolo di risoluzione e la scaletta
  completa (POV, beat, momenti d'arco, collocazione temporale). Protegge i capitoli gia scritti (conferma + backup).
- **Scrittura per beat**: ogni capitolo segue beat, POV, tempo verbale e archi; riassunto e fatti canonici estratti e
  salvati nel canone a ogni capitolo (continuita tra capitoli).
- **Versioni dei capitoli** con confronto parola per parola e ripristino.
- **Revisione editoriale**: continuity check (note per gravita), revisione strutturale del libro, editing di stile,
  redazione (copy edit) e correzione bozze come proposte con diff da accettare o rifiutare; controlli automatici
  da correttore di bozze (spazi, punteggiatura, ripetizioni, po').
- **Metadati editoriali**: struttura narrativa, punto di vista, tempo, pubblico, autore, editore, ISBN (validato), edizione,
  copyright, dedica, sinossi, formato, corpo, carta.
- **Impaginazione per la stampa**: 8 formati (15x21, A5, 6x9 in...), margini speculari con rilegatura proporzionale allo
  spessore, occhiello, frontespizio, colophon, dedica, indice con numeri di pagina, capitoli sempre su pagina dispari,
  testatine, numeri di pagina esterni, pagine finali per arrivare a un multiplo di 4, font EB Garamond incorporati.
- **Preflight PDF**: formato, font incorporati, numero di pagine.
- **Cover Designer**: copertina ebook 1600x2560 e copertina di stampa (retro, dorso calcolato da pagine e carta, fronte,
  abbondanza 3 mm, area codice a barre, sinossi), illustrazione generabile con ComfyUI, controllo dei dpi effettivi.
- **Export**: DOCX in formato editoriale (margini speculari, sezioni su pagina dispari, indice), PDF di stampa, EPUB 3 con
  copertina, frontespizio, colophon e dedica, copertine.
- Controlli di qualita del libro: POV dichiarato, lunghezza dei capitoli e del libro, sottotrame irrisolte, incongruenze
  gravi aperte, ISBN.

### Correzioni
- Titoli predefiniti della struttura in italiano (prima "Chapter 1", "Scene 1"...).
- Inserimento di un capitolo "dopo" un altro ora resta nella stessa parte.
- Launcher: versione letta dal file VERSION.

## 1.21.0 - 4 dicembre 2026

Prima release dopo l'audit della Beta v1.20 (P0 esteso + integrazione dei motori open source).

### Installazione e distribuzione
- Nuovi INSTALLA.bat, AGGIORNA.bat, DISINSTALLA.bat, AVVIA.bat: installazione da zero senza Python
  preinstallato (uv), profili CORE/BOOK/COMIC/AUDIO/MUSIC/VIDEO/ANIMATION/GAME/COMPLETE.
- Manifest componenti con versioni fissate, licenze e dimensioni; verifica SHA-256 di ogni download
  (digest GitHub, SHA-256 LFS Hugging Face, hash PyPI in requirements.lock, digest registry Ollama).
- PyTorch scelto in base alla GPU (CUDA cu128 per NVIDIA incluse RTX 50, DirectML per AMD/Intel, CPU).
- Aggiornamento con backup pre-update, migrazioni, autotest e rollback; spostamento dati tra dischi con verifica.
- StudioLauncher.exe (Go): avvia e sorveglia Ollama, ComfyUI, backend e worker; riavvio automatico; nessun processo orfano.

### Core (P0)
- Dati fuori dalla cartella dell'app, percorsi configurabili per categoria; import automatico dei dati v1.20.
- Migrazioni transazionali con backup automatico; recupero dei database v1.20 rimasti bloccati.
- Backup ZIP con manifest SHA-256, verifica, ripristino con backup di sicurezza (prima assente).
- Errori leggibili in italiano (404/422/503 con suggerimento) al posto dei 500 generici.
- Job riprendibili dopo un crash; fasi senza motore marcate "bloccato" invece di "completato".
- Test isolati: non scrivono piu nel database dell'utente.
- Escape dell'HTML nell'interfaccia (39 punti), stringhe SQL conformi, autore non piu fisso nel codice.

### Motori e vertical
- Provider Layer (sez. 41) con registro di ogni esecuzione (modello, seed, tempi, licenza).
- Libro: scrittura dei capitoli con contesto di continuita; DOCX, PDF A5 impaginato, EPUB 3.
- Fumetto: sceneggiatura automatica delle tavole; workflow SDXL e IP-Adapter versionati.
- Voce: Voice Registry, take, pronunce, QC loudness, master.
- Musica: Create Simple/Custom con ACE-Step, varianti, editor FFmpeg, stems con Demucs.
- Video: shot list, Wan 2.1 T2V, timeline con tracce audio, master MP4.
- Videogioco: visual novel Godot giocabile.
- Dependency Engine: una modifica a un personaggio invalida solo le vignette che lo coinvolgono.
- Hardware Compatibility Manager e pagina Sistema (hardware, componenti, motori, impostazioni, backup, diagnostica).

### Correzioni di difetti della v1.20
- INSERT in visual_generations con 15 segnaposto per 14 colonne (la generazione reale falliva).
- Funzione di escape del board editor che falliva sui numeri.
- Ricerca full-text troppo restrittiva (AND implicito) e vulnerabile a caratteri speciali.
- Cartella log non creata su installazione pulita.
- Dipendenza opentelemetry-api 1.46.0 incompatibile con FastAPI 0.165.1 (bloccata a 1.45.3).
