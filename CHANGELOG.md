# Changelog

## 1.51.0 - 1 gennaio 2027 - Fumetto regalo: una storia vera, niente facce sul corpo, eta che si vede

Stefano (1 gennaio, PDF "Erik e Il Portiere Samurai"): "il protagonista non gli somiglia, la storia fa schifo e ci sono
ancora facce che si sovrappongono o che compaiono a caso sul corpo o i vestiti".

- **Niente facce su petto, vestiti e sfondo.** Con un solo personaggio il riferimento del volto (IP-Adapter, ancora
  di piu il modello dei volti) agiva su tutta la vignetta: il modello disegnava facce in piu o sovrapposte (tav. 6).
  Ora agisce solo nella fascia del protagonista, dall'alto fino a poco sotto il mento (tutta la vignetta solo nei primi
  piani).
- **La storia ha una scaletta.** Prima di scrivere le tavole si scrive la scaletta (tre atti, un fatto nuovo per
  tavola, luoghi che cambiano, i dettagli veri della persona nella trama; gpt-oss:20b se installato). Ogni tavola
  riceve il suo fatto e quello della tavola dopo. Prima 15 tavole su 24 ripetevano "Erik si prepara a giocare, il
  samurai lo osserva con fiducia". Le didascalie gia lette non si ripetono. RIFAI scrive una scaletta nuova.
- **L'eta si vede di piu:** "(9 year old boy:1.3), (young child:1.2)" e negativo "(teenager:1.3), adolescent, 14/16
  years old" nelle vignette e nel ritratto (Erik usciva ragazzino di 13-14 anni).
- **Eta modificabile anche dopo**: campo Eta nella finestra FOTO della pagina Regalo.
- Test nuovi in `tests/test_148.py` (scaletta e didascalie, maschera del volto, eta).

## 1.50.0 - 31 dicembre 2026 - Piu foto della persona, con il viso segnato

Stefano (31 dicembre, con 8 foto di Erik): "non e uguale ad Erik ... mi devi permettere di caricare piu foto e non solo
una".

- **Fino a 12 foto per la persona del regalo**, alla creazione (pagina Regalo) e dopo (pulsante **FOTO** accanto a
  ogni regalo in "I tuoi regali": aggiungi, togli, correggi).
- **Il viso si segna a mano su ogni foto** trascinando un quadrato (o con un clic). Prima lo Studio prendeva la parte
  alta al centro della foto: in una foto a figura intera o allo stadio il volto era una minima parte del riferimento.
  Le foto senza quadrato (costumi, viso coperto, di spalle) non contano per il volto; il quadrato dice anche chi e il
  protagonista quando nella foto ci sono altre persone.
- **Il ritratto e le vignette usano tutti i volti segnati** (IP-Adapter con piu immagini, embedding mediati): il
  ritratto disegnato da tutte le foto, le vignette dal ritratto piu fino a 3 volti veri.
- Le foto restano sul PC, tra i file del progetto.
- Test: `tests/test_148.py::test_gift_with_many_photos_and_marked_faces` (API, ritratto con 3 volti, vignetta con
  ritratto + 3 volti) e prova nel browser della pagina Regalo (caricamento di 2 foto, quadrato trascinato e cliccato,
  riquadri salvati e mostrati in FOTO).

## 1.49.1 - 31 dicembre 2026 - RIPARA sistema tutti i testi e i volti, RIFAI rifa il ritratto dalla foto

Stefano (31 dicembre): dopo RIPARA VIGNETTE la consegna di "Erik e Il Samurai Calciatore" restava ferma su "testi che
non entrano nel balloon: tav. 7".

- Le **onomatopee** (SFX) con il testo che non entra ora vengono allargate anche loro (prima la riparazione le
  saltava).
- Un riquadro gia largo non viene piu rimpicciolito mentre si cerca di farci entrare il testo; i testi lunghi in
  riquadri stretti si allargano in larghezza fino quasi alla pagina, e il corpo minimo scende fino a 4 pt.
- Se un testo e troppo lungo anche cosi, RIPARA VIGNETTE dice in quale tavola accorciarlo.
- **Volti ancora sul corpo** (Stefano, 31 dic): RIPARA VIGNETTE ora rimette il disegno originale in tutte le vignette
  ritoccate con le versioni fino alla 1.48 (prima solo se la differenza tra le immagini lo mostrava). Un busto nudo
  sotto la testa non e piu scambiato per una testa; uno sfondo dai toni caldi unito alle figure non conta come testa.
  Il ritocco automatico dei volti e spento di serie (Impostazioni: comic > face_fix = on per riaccenderlo).
- **Somiglianza dopo RIFAI** (Stefano, 31 dic): RIFAI STORIA E VIGNETTE rifa anche il ritratto disegnato dalla foto,
  con il modello dei volti e l'eta (prima restava il ritratto vecchio e le vignette nuove ne copiavano il volto).
  L'eta si legge anche dalla descrizione del regalo ("Erik, 9 anni").
- Test: `tests/test_148.py::test_repair_fits_sfx_and_wide_captions` (con la 1.49.0 sistemava 1 testo su 2).

## 1.49.0 - 30 dicembre 2026 - Fumetto: balloon fuori dai personaggi, volti al posto giusto, somiglianza alla foto

Stefano (30 dicembre, PDF "Erik e Il Samurai Calciatore"): "alcuni testi si sovrappongono ai personaggi, in altre ci
sono immagini del volto a caso sul corpo e soprattutto il personaggio somiglia poco alla foto". La consegna restava
ferma su "6 vignette con difetti" anche con RIPARA VIGNETTE.

### Fumetti
- **Lo Studio guarda il disegno.** Nuovo `subject_map`: trova nella vignetta disegnata dove sono pelle e teste
  (prima balloon e ritocco dei volti usavano solo la posizione *prevista* dalla regia, che spesso non era quella
  disegnata).
- **Balloon fuori dai personaggi.** Se il balloon coprirebbe un viso o un corpo, si sposta nel posto libero piu
  vicino (in alto di preferenza, senza coprire gli altri balloon); la coda punta alla testa vera di chi parla.
- **Niente volti incollati sul corpo.** Il ritocco dei volti tocca solo un viso che c'e davvero vicino a quello
  previsto e si centra su di esso; altrimenti non tocca nulla.
- **L'eta si vede.** Se l'aspetto, la descrizione o la pagina Regalo dicono "9 anni", il disegno chiede un bambino di
  9 anni e blocca adulti, ragazzi, barba, muscoli e torso nudo (Erik usciva ragazzo o adulto).
- **Somiglia alla foto.** Con la foto di una persona vera (Regalo o foto caricata come riferimento) si usa
  IP-Adapter Plus Face SDXL, addestrato sui volti: somiglianza maggiore senza ricopiare posa e vestiti della foto.
  Si scarica da solo (848 MB) la prima volta; e nei profili Fumetto e Video.
- **RIPARA VIGNETTE sistema anche i fumetti gia fatti:** rimette il disegno originale dove un volto era stato
  incollato fuori posto, sposta i balloon che coprono i personaggi, allarga i balloon il cui testo non entra (o
  abbassa di poco il corpo). La stessa riparazione gira da sola prima della consegna.
- **Il messaggio del controllo qualita dice cosa e dove** (es. "testi che non entrano nel balloon: tav. 3, tav. 7")
  invece di "6 vignette con difetti".

### Collaudo
- Test nuovi in `tests/test_148.py` (visi trovati, ritocco solo su un viso vero, eta, balloon che evitano il viso,
  testi che entrano, riparazione di vignette vecchie, modello dei volti nel Regalo).
- CI `modelli-veri / regalo`: ora con un bambino di 9 anni e il modello dei volti vero.

## 1.48.0 - 30 dicembre 2026 - Fumetti consegnati senza blocchi, RIFAI anche dal progetto

Stefano (29-30 dicembre): nella pagina del progetto "Erik e Il Samurai Calciatore" non c'e RIFAI STORIA E VIGNETTE;
la consegna e bloccata dal controllo qualita ("6 vignette con difetti: aprile in EDITOR TAVOLE e rigenerale"). Chiede
prodotti di qualita professionale.

### Fumetti
- **RIFAI STORIA E VIGNETTE nella pagina del progetto**, per ogni fumetto (prima solo nella pagina Regalo e solo per
  i regali): riscrive la storia e ridisegna tutte le vignette; quelle di prima restano nell'archivio del progetto.
- **Vignette riparate da sole prima della consegna.** Le vignette troppo piccole per la stampa vengono ingrandite
  (Lanczos e nitidezza) invece di fermare la consegna. Nuovo pulsante **RIPARA VIGNETTE**: ingrandisce le piccole,
  ridisegna quelle vuote o piatte e rifa il controllo qualita.
- L'ingranditore Real-ESRGAN delle vignette (18 MB) si scarica da solo se manca, cosi le vignette nuove escono gia
  della misura giusta per la stampa.

## 1.47.0 - 29 dicembre 2026 - Regalo fumetto che racconta una storia, non una foto ripetuta

Stefano (28 dicembre sera): il Regalo fumetto ha preso la foto e l'ha messa uguale in tutte le vignette. Deve partire
dalla foto e creare vignette diverse che raccontano una storia, in posizioni, abiti e situazioni diverse.

### Regalo fumetto
- **Causa.** La foto intera era il riferimento IP-Adapter di ogni vignetta (forza 0,65): il modello ne ricopiava posa,
  vestiti e sfondo. In piu la regola di continuita diceva "stessi abiti in ogni immagine", i "vestiti preferiti" della
  pagina Regalo finivano nell'aspetto fisso ripetuto in ogni vignetta, e la sceneggiatura non chiedeva mai di cambiare.
- **Dalla foto il ritratto.** Prima delle vignette lo Studio disegna una volta il ritratto del protagonista dalla foto,
  nello stile del volume (testa e spalle, sfondo neutro). Le vignette prendono dal ritratto solo il volto (ritaglio del
  viso, forza 0,5, dopo che la scena e impostata): posa, abiti e luogo li decide la storia. Lo stesso per il libro
  illustrato e per le copertine. Il ritratto parte dal solo viso ritagliato dalla foto a forza 0,6, dopo i primi passi (nelle
  prime prove vere il ritratto usciva fotografico, mentre le vignette erano gia disegnate).
- **Il costumista.** Per ogni tavola di un regalo un secondo passaggio decide, vignetta per vignetta, inquadratura, abito,
  azione e luogo, in inglese. Se il luogo cambia e l'abito no, il codice lo cambia con uno adatto al luogo (mongolfiera:
  giubbotto da aviatore; deserto: camicia di lino e cappello; neve: piumino). Il viso resta sempre scoperto. Prova vera
  con qwen3:8b: prima "felpa blu" in campo, aula, albergo e aeroporto, ora maglione in salotto, grembiule in cucina,
  giacca in giardino, camicia nel campo.
- **Aspetto senza divisa.** Nella pagina Regalo l'aspetto e per i tratti fissi (capelli, occhi, barba, occhiali); gli
  abiti scritti li si tiene come abiti preferiti per una scena a casa, non in ogni vignetta.
- **RIFAI STORIA E VIGNETTE.** La pagina Regalo elenca i regali gia fatti; per un fumetto, il pulsante riscrive la
  storia e ridisegna tutte le vignette con le regole nuove.

### Tutti i fumetti, film e video
- Il numero di persone in scena va anche al disegnatore ("solo, one person", "two people" e negativo "extra person"):
  meno personaggi in piu nelle vignette.
- Le descrizioni per immagini e video scritte in italiano dal modello di testo vengono tradotte in inglese prima del
  disegno (fumetti, inquadrature del film, libro illustrato, video musicale).

## 1.46.0 - 28 dicembre 2026 - Personaggi con il sesso e la razza giusti, scene ripassate meglio

Stefano (28 dicembre): Enialys e un uomo, mezzo drow e mezzo elfo, non una donna.

### Fumetti
- **Sesso dei personaggi fermo in ogni vignetta.** Nel fumetto "La Nascita di un Eroe" Enialys era uomo quasi ovunque,
  ma una vignetta lo mostrava come una donna drow e un'altra con un viso ambiguo: i prompt dicevano solo "he/his", che
  il modello di disegno segue poco. Ora, se i personaggi della vignetta sono tutti uomini, il prompt dice "male
  character" e il negativo esclude volto femminile e seno (e il contrario per le donne).
- **Personaggi creati come dice l'idea.** Quando lo Studio crea i personaggi o il loro aspetto deve rispettare alla
  lettera sesso, razza ed eta scritti nell'idea ("nato", "lui", "figlio" = maschio) e, per le razze fantasy, i tratti
  visibili (mezzo drow e mezzo elfo: pelle grigio cenere, capelli bianco argento, orecchie a punta).
- Nelle prove automatiche Enialys e ora un uomo mezzo drow e mezzo elfo (prima una guerriera con la treccia rossa).

### Libri
- Fino a due ripassi per scena (impostazione book.revisions) finche lo stile ha ancora problemi; ci si ferma appena un
  ripasso non migliora.

## 1.45.0 - 28 dicembre 2026 - Corto animato davvero, scheda AMD di nuovo al lavoro, romanzi piu ricchi

Stefano (27 dicembre sera): il cortometraggio usa immagini statiche e non animazioni, e poi da errore. Migliorare
ancora animazioni, fumetti e la completezza e ricchezza di libri e storie.

### Cortometraggio
- **Errore alla consegna corretto.** Il controllo finale del master confrontava sempre il video con 1920x1080, mentre
  film e animazioni escono a 1280x720: ogni esportazione si fermava con "Risoluzione 1280x720 diversa dal preset
  1920x1080" (sul PC di Stefano il 18 e il 27 dicembre). Ora il controllo usa la risoluzione davvero prodotta.
- **I modelli dell'animazione si scaricano da soli.** Sul PC di Stefano LTX-Video e Depth Anything non erano mai stati
  installati (AGGIORNA.bat non rilanciato dopo la 1.43): il corto ripiegava sulle immagini ferme. Ora, alla prima
  ripresa, lo Studio scarica il modello della profondita (circa 100 MB) e LTX-Video (circa 11 GB, una volta sola),
  con l'avanzamento nella fase.
- **Personaggi che si muovono anche senza scheda video.** LTX-Video ora si usa anche quando ComfyUI e sulla CPU
  (limite 40 minuti per inquadratura, poi il PC impara e ripiega). I campi lunghi senza battute usano la camera in
  profondita, cosi il tempo di LTX va alle inquadrature in cui i personaggi recitano. Impostazione video > ltx:
  on (predefinita), gpu (solo con la scheda video), always, off.
- **Riprese lunghe miste.** Se l'inquadratura e molto piu lunga del pezzo animato da LTX, il resto continua dall'ultimo
  fotogramma con la camera in profondita invece di rallentare il movimento.
- Inquadrature "fisse" con un leggero avvicinamento in profondita (prima quasi immobili).

### Scheda video AMD (RX 6600)
- **PyTorch per la RX 6600 di nuovo installato.** Dopo una riparazione "CPU" restava torch 2.15.0+cpu: l'installer
  chiedeva la versione ROCm ma uv la considerava gia soddisfatta e non installava nulla, cosi la prova della GPU
  falliva e ComfyUI restava sulla CPU (5-13 minuti per vignetta). Ora torch e torchvision vengono sostituiti.
- **Decodifica finale sulla CPU per le RX 6000.** Sul PC di Stefano i passi del disegno sulla scheda andavano (circa
  1 minuto e mezzo per 30 passi) e il blocco hipErrorLaunchFailure arrivava sempre alla decodifica VAE: ora sulle
  gfx103x la decodifica si fa sulla CPU (--cpu-vae), pochi secondi in piu.
- Tornare alla GPU dopo un ripiego non lascia piu l'opzione --cpu negli argomenti di avvio.
- **PyTorch di ComfyUI fermo alla serie 2.15.** Con torch 2.16, uscito a dicembre, ComfyUI 0.47 non carica i nodi
  latent, post_processing e morphology ("torch.jit has no attribute script"), e senza limite l'installer sceglieva
  torch 2.16 da PyPI, senza ROCm, al posto di 2.15.0+rocm10.2.0 di AMD.
- **Pausa e riparazioni rispettate.** Durante RIPARA COMFYUI lo Studio non riavvia piu ComfyUI da solo, e una
  vignetta interrotta torna in coda senza far scendere la GPU alla CPU; un fumetto in pausa resta in pausa anche se
  la vignetta in corso finisce.

### Fumetti
- **Vignette disegnate, non fotografie.** Sul PC di Stefano le vignette uscivano nitide ma con l'aspetto di una foto:
  DreamShaper XL tende al fotorealismo e parole come "realistico" o "cinematografico" nello stile del progetto lo
  spingevano ancora di piu. Ora nel fumetto quelle parole si tolgono (anche dal prompt della vignetta), lo stile da
  fumetto ha peso maggiore e la fotografia e esclusa nel negativo. Il film resta fotografico.
- Con la RX 6600 di nuovo attiva una vignetta richiede circa 8 minuti invece di 19 in media sulla CPU (a risoluzione
  piu alta).

### Libri e storie
- **Personaggi con una voce e un segreto.** La bibbia del romanzo da a ogni personaggio un modo di parlare (lessico,
  ritmo, un modo di dire) e un segreto che pesa sulla trama; entrano nel canone e ogni scena li usa.
- **Luoghi con i sensi.** La bibbia descrive i luoghi principali con dettagli per vista, suoni e odori; ogni capitolo
  ha il suo luogo e un indizio da seminare, e la scena sa quali sottotrame deve far avanzare.
- Nuove regole di stile: ogni scena ancorata a un luogo con almeno due sensi, ogni personaggio riconoscibile dalla
  voce, momenti interiori brevi che mostrano la posta in gioco.
- La scaletta tiene esattamente i capitoli chiesti (gpt-oss:20b in prova ne consegnava il doppio).
- Frasi ripetute tolte anche dentro la stessa scena (da 4 parole in su): nella prova vera del 27 dicembre "Non aveva
  tempo per parlare. Solo per muoversi." tornava tre volte nello stesso capitolo.
- Prosa piu scorrevole: il controllo dello stile riconosce le catene di frasi da una-tre parole ("Un documento. Un
  segreto. Una verita.") e la formula "non era X, ma Y" ripetuta, due tic della prova vera, e la scena viene
  ripassata con l'indicazione precisa.
- **Niente prosa a singhiozzo.** Nella prova vera del 28 dicembre la narrazione aveva frasi di 4 parole in media
  ("Si alzo. Era piu vicina. Un passo. Due. Tre."): la regola chiedeva frasi "per lo piu brevi" e il modello
  esagerava. Ora la regola chiede frasi di 12-20 parole in media, con frasi brevi solo per un colpo d'effetto; il
  controllo misura la narrazione (non le battute, brevi per natura) e fa ripassare la scena se e spezzata. Le coppie di
  frasi brevi ripetute ("Era sempre li. Un passo.") si tolgono.

### Installazione
- Dopo una prova della GPU non riuscita i pacchetti ROCm rimasti (diversi GB) si tolgono dall'ambiente di ComfyUI.

## 1.44.0 - 27 dicembre 2026 - Romanzi che si leggono d'un fiato, vignette senza personaggi in piu

Stefano (27 dicembre): animazioni professionali, fumetti come quelli in libreria, libri completi con trame intriganti,
lunghe e dettagliate ma scorrevoli, come i romanzi commerciali di successo.

### Libri
- **Capitoli scritti scena per scena.** Prima il modello locale scriveva un capitolo intero in una volta e si fermava
  molto prima della lunghezza chiesta, riassumendo. Ora ogni beat della scaletta e una scena di 350-900 parole scritta
  con il seguito del testo gia scritto: il capitolo arriva alla lunghezza prevista ed e pieno di azione e dialoghi.
- **Trama da romanzo commerciale.** La scaletta ha una domanda centrale, per ogni capitolo la rivelazione e il gancio
  finale, colpo di scena a meta libro, crisi prima del finale, indizi seminati; capitoli piu brevi e incalzanti (circa
  2.500 parole: 24 capitoli per 60.000 parole).
- **Romanzi lunghi progettati a pezzi.** Prima la bibbia del romanzo (personaggi, sottotrame, trama per atti), poi la
  scaletta 6 capitoli alla volta, ognuna con i capitoli gia progettati davanti. In una sola risposta il modello locale
  doveva scrivere 15-20 mila token: con la prova vera sulla CPU la scaletta ha superato i 30 minuti e si e fermata.
- **Scaletta concisa.** In prova vera qwen3:8b ripeteva la stessa frase in descrizione, motivazione, stato iniziale
  e arco del personaggio: ora ogni campo e una frase breve, con limiti al numero di personaggi, sottotrame e beat.
  Il mistero centrale si risolve solo nel finale (in prova si chiudeva gia al capitolo 2).
- **La trama la progetta gpt-oss:20b**, se e installato (e tra i modelli ammessi): costruisce misteri e colpi di
  scena meglio di qwen3:8b, che resta per la prosa. Se il modello grande non entra in memoria o non risponde, la
  scaletta la fa da solo qwen3:8b. Si puo scegliere in impostazioni (modello "plan"). Dopo ogni pezzo di scaletta
  gpt-oss si scarica dalla memoria (in CI, con i due modelli caricati insieme, la macchina si e spenta).
- **Capitoli mancanti completati.** In CI gpt-oss:20b ha consegnato 1 capitolo invece di 3 (con tutte le 7.500
  parole): ora i capitoli che mancano si progettano a parte, in coda a quelli gia fatti.
- **Regole di stile e controllo misurabile** (nuovo `book_style.py`): apertura nel vivo, mostrare invece di spiegare,
  dialoghi frequenti, frasi e paragrafi brevi, dettagli concreti. Ogni scena viene misurata (frasi fatte, emozioni
  nominate, frasi e paragrafi troppo lunghi, parole ripetute, assenza di dialogo) e, se serve, ripassata una volta
  con l'elenco preciso dei problemi; il ripasso si tiene solo se migliora. Tolte le frasi di servizio del modello
  ("Ecco la scena", titoli, paragrafi doppi) e le frasi ricopiate dalla scena prima (in prova vera qwen3:8b ripeteva
  "Il cuore le batteva forte, ma non per la paura" in due scene e lo stesso gesto sei volte in una pagina).

### Fumetti
- Nelle vignette con piu personaggi il modello sa quanti ne deve disegnare ("exactly two people", e nel negativo
  "extra person, crowd"): con due volti fissi in CI il 26 dicembre compariva un terzo uomo. Le scene di folla
  (mercato, battaglia) restano libere.
- **Volto fisso solo per il protagonista nelle vignette con piu personaggi** (come nella 1.42). Con i modelli veri,
  in tre prove, i due riferimenti IP-Adapter nella stessa vignetta hanno dato tre difetti diversi: personaggio
  gigante, un uomo in piu, un volto enorme sullo sfondo. I comprimari restano riconoscibili dalla descrizione fissa
  e dal ritocco dei volti; la doppia scheda si riaccende in impostazioni (comic.secondary_faces).

### Animazione
- Per i film d'animazione la descrizione del movimento chiede i principi dell'animazione da lungometraggio
  (anticipazione, follow-through, espressioni leggibili, movimento fluido) invece del realismo fotografico.

### Prove
- Nuovo lavoro CI `libro-vero`: scaletta di un thriller e primo capitolo con qwen3:8b vero (CPU), stampati nel log.

## 1.43.1 - 26 dicembre 2026 - Prove con i modelli veri: LTX-Video e volti fissi

Seguito della 1.43.0, con le prove che mancavano fatte con i modelli veri (GitHub, Windows, CPU).

### Visto dal vero
- **LTX-Video 2B fa muovere i personaggi.** Dallo stesso fotogramma e con lo stesso seme: con le parole chiave di
  prima si muoveva quasi solo la camera; con la descrizione del movimento della 1.43 lei si gira verso di lui e lui
  alza la mano. Sulla CPU servono circa 15 minuti per 2,7 secondi: li si usa con la GPU (RX 6600, RTX 5070); sulla
  CPU resta la camera in profondita.
- **Schede dei personaggi** di protagonista e comprimario disegnate bene (IP-Adapter Plus SDXL con DreamShaper XL
  Turbo). La prima vignetta con i due riferimenti pero era sbagliata: la scheda a figura intera imponeva la sua posa,
  con un personaggio gigante in mezzo e lo sfondo sparito. Corretto qui sotto.

### Corretto
- Volti fissi senza rovinare la scena: come riferimento si usa la parte alta della scheda (testa e spalle) e il
  riferimento entra dopo i primi passi del disegno, quando la scena e gia impostata; con piu personaggi ha meno forza.
- Con il solo DreamShaper XL Turbo (senza SDXL base) la scheda del personaggio veniva saltata: i volti non restavano
  uguali tra le vignette. Ora basta una delle due varianti IP-Adapter.
- La descrizione del movimento senza modello locale ora contiene anche l'azione della scena (chi si gira, chi alza
  la mano): LTX-Video la recita.

## 1.43.0 - 26 dicembre 2026 - Animazioni realistiche, volti fissi dei comprimari, niente pagine appese

Stefano (26 dicembre): "animazioni realistiche, fumetti di qualita elevata e che tutte le funzioni non si bloccano e
non danno errore".

### Nuovo
- **Animazione con la camera che si muove nella profondita (PC AMD e senza CUDA).** Prima, senza LTX-Video/Wan, ogni
  inquadratura era fatta di fotogrammi img2img sfumati tra loro: le figure si deformavano invece di muoversi. Ora lo
  Studio calcola la mappa di profondita del fotogramma (Depth Anything V2 Small, 100 MB, Apache-2.0) e muove una
  camera virtuale dentro la scena: carrello avanti/indietro, panoramica, carrellata laterale, orbita, gru, macchina a
  mano. Primo piano e sfondo scorrono a velocita diverse (parallasse), con partenza e frenata dolci. Nessun fotogramma
  in piu da disegnare: e anche molto piu veloce. Si installa con AGGIORNA.bat (profili VIDEO, ANIMATION, MUSIC);
  senza, si usa il metodo di prima. Si spegne con l'impostazione video > parallax = off.
- **LTX-Video e Wan ricevono la descrizione del movimento.** Per ogni inquadratura il modello locale scrive un
  paragrafo in inglese, in ordine cronologico (azione, gesti, capelli e vestiti, ambiente, camera), come chiedono
  questi modelli; prima ricevevano un elenco di parole chiave e il movimento era vago o innaturale. Si scrive una
  volta e si riscrive solo se l'inquadratura cambia. Negativo nuovo contro deformazioni, sfarfallio e "diapositive".
- **Volto fisso anche per i comprimari.** Oltre al protagonista, i due personaggi principali successivi hanno la
  loro scheda; nelle vignette con piu personaggi ognuno ha il suo riferimento IP-Adapter solo nella sua area.
- **Ritocco dei volti nelle vignette.** Dopo il disegno, la testa di ogni personaggio in scena (dalla regia della
  vignetta) viene ridisegnata piu grande con poca forza e rimessa al suo posto con i bordi sfumati: occhi e bocca
  netti anche nelle vignette a mezza figura e a figura intera (in CI un viso era uscito impastato). Si spegne con
  l'impostazione comic > face_fix = off.
- **Niente piu vignette "doppie".** Se il modello disegna due vignette in un'immagine (un taglio dritto che la
  attraversa), lo Studio se ne accorge e la ridisegna una volta da solo con un altro seme.
- **Video musicale nel lavoratore.** CREA IL VIDEO MUSICALE non tiene piu la pagina appesa per decine di minuti: il
  lavoro va in coda, la pagina mostra l'avanzamento e il video quando e pronto (nuovo /api/jobs/{id}).

### Corretto (collaudo nel browser di tutti gli studi, 230 pulsanti)
- Due export del fumetto lanciati insieme (pulsante e produzione) fallivano con "image file is truncated": tavole,
  PDF e CBZ ora si scrivono a parte e si sostituiscono in un colpo solo.
- Il fumetto mostrava ogni tavola tre volte tra le consegne: un file riesportato aggiorna la sua consegna.
- Media > AGGIUNGI AUDIO non funzionava mai (mandava durata 0).
- Invio a vuoto in Chat e AGGIUNGI INQUADRATURA senza testo: messaggio chiaro invece di un errore tecnico.

### Collaudo
- Test nuovi in tests/test_143.py (parallasse su clip vera, ripiego, descrizione del movimento, catena IP-Adapter dei
  comprimari, video musicale in coda). In CI (Windows, CPU) la profondita e l'animazione si calcolano con il modello
  vero su una vignetta vera, con anteprime nel log.

## 1.42.0 - 20 dicembre 2026 - Balloon verso chi parla, testi e grafica migliori, video musicali

Stefano (20 dicembre): "se a parlare sono i personaggi le vignette devono puntare a loro e non a caso"; testi e
grafica da migliorare; animazioni e film professionali; nella parte audio i video musicali.

### Nuovo
- **Regia dei personaggi nella vignetta.** La sceneggiatura dice chi e in scena e dove (sinistra, centro, destra, o
  fuori campo). Chi parla per primo sta dal lato da cui si comincia a leggere (a destra nei manga). Il disegno mette
  davvero ogni personaggio nel suo posto (condizionamento per area di ComfyUI) e lascia spazio in alto per i balloon;
  il riferimento del protagonista vale solo nella sua area, cosi gli altri non prendono la sua faccia.
- **Balloon sopra chi parla, coda verso la sua testa.** Ogni balloon sta nella colonna di chi parla, nell'ordine di
  lettura, senza sovrapporsi a didascalie o altri balloon; la coda (affusolata e curva) punta alla testa e si ferma
  prima del viso. Chi parla fuori campo ha la coda verso il bordo. La regia si corregge anche a mano.
- **Lettering piu curato.** Testo in grassetto e piu grande, contorno piu deciso, didascalie in grassetto.
- **Testi da fumetto professionale.** Dialoghi asciutti con la voce di ogni personaggio, didascalie che aggiungono
  invece di descrivere, e una passata del redattore su ogni tavola (stessi parlanti, stesse vignette).
- **Immagini nitide in stampa.** Real-ESRGAN anime (18 MB, BSD-3) ingrandisce vignette e immagini dei video musicali;
  si installa con AGGIORNA.bat (profili COMIC, VIDEO, MUSIC). Senza, tutto funziona come prima.
- **Film e animazioni.** Stile bloccato per tutto il film (fotografia cinematografica per i film, look da
  lungometraggio animato per l'animazione); prima il prompt chiedeva un "storyboard frame" e uscivano bozzetti.
  Prima delle inquadrature lo Studio fissa l'aspetto dei personaggi e disegna la scheda del protagonista: stessi
  volti in tutte le inquadrature (IP-Adapter).
- **Video musicale del brano.** Nel Music Studio (CREA IL VIDEO MUSICALE) e nella pipeline dei progetti musica: un
  mondo visivo unico, una scena per parte del brano (il ritornello torna con le sue immagini), tagli a tempo di musica
  ogni due battute con movimenti di camera, titolo in apertura e testo in karaoke parola per parola. Senza motore
  immagini esce lo stesso con un visualizzatore audio. Il profilo MUSIC ora include DreamShaper XL Turbo.

## 1.41.0 - 18 dicembre 2026 - Fumetti di qualita professionale

Il fumetto di Stefano (12 dicembre) aveva belle immagini ma non era un fumetto: nessun balloon, il protagonista
cambiava faccia in ogni vignetta, colore e bianco e nero mescolati, sempre la stessa griglia 2x2, niente copertina.

### Nuovo
- **Nuovo modello di disegno: DreamShaper XL Turbo v2.1.** Disegno da fumetto e illustrazione molto migliore di
  SDXL base, in 8 passi invece di 30 (circa 4 volte piu veloce, anche sul fisso AMD). Si installa con AGGIORNA.bat
  (profilo COMIC o VIDEO, 6,6 GB); finche manca lo Studio usa SDXL base come prima. Lo usano vignette, storyboard
  dei film, copertine e illustrazioni dei libri.
- **Personaggi sempre uguali.** Prima delle vignette lo Studio crea i personaggi principali (se il progetto non li ha)
  con un aspetto fisso, ripetuto identico in ogni vignetta, e disegna la scheda del protagonista: tutte le vignette
  partono da quel volto (IP-Adapter).
- **Stile unico per tutto il volume.** Colore pieno, oppure bianco e nero se lo stile lo chiede (noir, manga,
  inchiostro): niente piu vignette a colori accanto a vignette in grigio.
- **Lettering automatico.** Didascalie e balloon dalla sceneggiatura su ogni tavola, con la coda verso chi parla;
  le vignette con dialoghi lasciano spazio in alto per i balloon. Quelli sistemati a mano restano.
- **Regia di tavola.** Layout diversi tavola per tavola (vignetta grande in apertura, strisce panoramiche, dialogo,
  manga, tagli obliqui) e inquadrature varie (campo lungo, campo medio, primo piano); ogni vignetta e disegnata
  nella forma della sua cornice, larga o alta.
- **Copertina** illustrata davanti al PDF e al CBZ.
- Sceneggiatura delle tavole piu professionale: azione e reazione da una vignetta all'altra, gancio a fine tavola,
  battute brevi con chi parla.

### Corretto
- **INSTALLA e AGGIORNA non scaricavano piu FFmpeg**: la build fissata era stata cancellata dal sito. Ora si usa
  una build recente e, se una release fissata sparisce, l'ultima pubblicata.
- Se la GPU si blocca mentre disegna la scheda del personaggio o la copertina, ComfyUI riparte in modalita sicura
  come per le vignette.
- L'autotest dell'installazione esclude le prove lunghe di intere pipeline (restano nei controlli di GitHub): non
  supera piu i 40 minuti.

## 1.40.0 - 17 dicembre 2026 - Film piu curati e motore video che impara dal PC

### Nuovo
- **Titoli di testa e di coda.** Ogni film e animazione si apre con il titolo sul primo fotogramma del film
  (scurito, lento movimento di camera, dissolvenza) e si chiude con i titoli di coda: personaggi, voce narrante,
  musica. La narrazione e i sottotitoli partono dopo il titolo; la colonna sonora copre anche titoli e coda. Si
  possono togliere dal Film Studio (Shot list, "Titoli di testa e di coda").
- **La musica si abbassa da sola quando parla la voce** (ducking): nelle pause torna piena, sotto la narrazione
  resta in sottofondo. Per questo il volume della musica e un poco piu alto di prima.
- **Il motore video impara dal PC.** LTX-Video si ricorda quanto impiega per ogni inquadratura e se si e bloccato:
  se e troppo lento (oltre 30 minuti in media) o si ferma due volte di fila, lo Studio passa da solo ai fotogrammi
  chiave animati senza perdere tempo a riprovarlo a ogni inquadratura; con una nuova versione si riprova da capo.
  Su ComfyUI in modalita CPU LTX-Video non si usa (salvo impostazione "always").
- **Film Studio, Shot list:** ogni ripresa mostra con quale motore e stata fatta (Video AI Wan, Video AI LTX,
  Fotogrammi chiave), la riga in alto dice quale motore usa questo PC e perche, con RIPROVA LTX-VIDEO.
- **RIFAI una singola inquadratura** usa lo stesso motore della pipeline su questo PC (prima provava sempre Wan,
  che sul fisso AMD non puo funzionare).
- **Pannello Produzione:** per film e animazioni la riga "Riprese" dice quante inquadrature sono state fatte con
  ciascun motore e il tempo medio di LTX-Video.

## 1.39.1 - 16 dicembre 2026 - Durata esatta delle inquadrature

### Corretto
- Le inquadrature fatte con LTX-Video o con i fotogrammi chiave potevano uscire qualche fotogramma piu corte della
  narrazione con l'FFmpeg di Windows (la voce restava indietro rispetto alle immagini): ora l'ultimo fotogramma si
  ripete fino alla durata esatta.

## 1.39.0 - 16 dicembre 2026 - Film che si vedono, con audio e animazione vera anche su AMD

### Corretto
- **Il master del film si vedeva tutto nero** (file di Stefano del 16 dicembre). Le immagini c'erano, ma il file MP4
  era stato scritto da due processi nello stesso momento: indice ripetuto e dati spostati, quindi il lettore
  decodificava dati sbagliati. Ora ogni video e audio prodotto da FFmpeg si scrive in un file temporaneo con nome
  unico e sostituisce il file finale solo se il controllo di integrita (un solo indice MP4, fotogrammi chiave
  leggibili dall'inizio alla fine) lo trova sano. Un solo worker alla volta lavora sui dati dello Studio (anche con
  due versioni aperte insieme). Il controllo qualita blocca i file rovinati.
- **Il film era muto.** Le inquadrature senza testo da leggere prendono le frasi della loro scena; se Piper non e
  installato o non parte si usa la voce italiana di Windows; se il motore musicale manca o fallisce si usa un tappeto
  musicale strumentale calcolato dallo Studio. Il controllo qualita non consegna piu un film senza audio.
- All'avvio i master rovinati gia consegnati si rifanno da soli; le clip delle inquadrature rovinate si rifanno dal
  loro fotogramma.

### Nuovo
- **Video AI vero anche sul fisso AMD: LTX-Video 2B** (Lightricks, versione 0.9.8 distillata, 8 passi) in ComfyUI.
  Ogni inquadratura parte dal fotogramma dello storyboard e LTX-Video genera il movimento (personaggi, ambiente,
  camera) per 3-4 secondi; le inquadrature lunghe proseguono dall'ultimo fotogramma e si portano alla durata della
  narrazione con l'interpolazione del movimento. Con la GPU 768x512, sulla CPU 640x384 (lento). Modelli nel profilo
  VIDEO (circa 11,5 GB: AGGIORNA.bat li scarica). Si spegne in Impostazioni (video > ltx = off).
- **Fotogrammi chiave animati** come ripiego quando LTX-Video non c'e, si blocca o e troppo lento (oltre 30 minuti
  per inquadratura): 2-3 fotogrammi della stessa scena (il primo disegnato, gli altri in img2img dal primo) uniti
  dall'interpolazione del movimento, piu il movimento di camera. Prima era solo un movimento di camera su
  un'immagine ferma. Sul portatile NVIDIA restano i video Wan.

## 1.38.0 - 16 dicembre 2026 - Avanzamento, FERMA, avvisi, locandina e trailer

### Nuovo
- **Avanzamento dentro le fasi lunghe.** La coda lavori mostra a che punto e la fase in corso ("inquadratura 5 di
  24", "capitolo 3 di 12", "voce narrante 8 di 24", "illustrazione 2 di 6"...), una barra e il tempo stimato alla fine.
  Anche la barra laterale (worker) dice cosa sta facendo lo Studio.
- **FERMA PIPELINE.** Ferma la produzione di un progetto: le fasi in coda si annullano, quella in corso si ferma alla
  fine del passo attuale, il batch delle vignette va in pausa. Il lavoro gia fatto resta: AVVIA PIPELINE riprende da li.
- **Avviso a fine produzione.** Quando un film, libro, fumetto o brano e pronto (o si ferma) compare un riquadro con
  APRI e una notifica di Windows, anche se si sta guardando un altro progetto.
- **Locandina e trailer** per film e animazioni: locandina JPG 1080x1600 con il titolo sul fotogramma piu
  rappresentativo e trailer MP4 di circa 30 s (8 momenti del film sulla colonna sonora e cartello del titolo).
  Si vedono e si scaricano nella pagina del progetto insieme al film.

### Migliorato
- Le clip delle inquadrature fatte con la 1.37.0/1.37.1 (formato che Windows e l'app non riproducono) vengono
  convertite quando il film si rimonta: le anteprime del Film Studio tornano a funzionare.
- Coda lavori piu pulita: di ogni fase si vede solo il lavoro piu recente (niente fasi annullate di pipeline vecchie).
- Caselle di spunta allineate al loro testo in tutte le pagine.

### Corretto
- Una pipeline fermata o sostituita non torna "in esecuzione" quando finisce una sua fase gia avviata.

## 1.37.2 - 15 dicembre 2026 - Video che si aprono in Windows

### Corretto
- **Il master del cortometraggio non si apriva** con il Lettore multimediale di Windows ("impostazioni di codifica
  non supportate", 0x80004005). Partendo dai fotogrammi SDXL (immagini RGB) FFmpeg sceglieva H.264 4:4:4 (yuv444p,
  profilo High 4:4:4), che Windows, i telefoni e molti browser non decodificano. Ora ogni video H.264 dello Studio
  (master, inquadrature, anteprime, animazioni) esce in yuv420p profilo High con audio AAC e faststart.
- Il controllo qualita del video blocca la consegna se il formato non e riproducibile o se il video e quasi tutto
  nero (prima il formato era solo un avviso e un video tutto nero dall'inizio alla fine non veniva segnalato).
- I master gia prodotti con la 1.37.0/1.37.1 vengono rifatti da soli all'avvio (fase Consegna in coda).

## 1.37.1 - 15 dicembre 2026 - Cortometraggio sbloccato e collaudo completo di tutti gli studi

### Corretto
- **Cortometraggio fermo "in coda".** Il motore dei lavori dava sempre la precedenza alle vignette dei fumetti in
  batch: con un fumetto lungo in corso (sulla CPU anche ore) le fasi del film, del libro o di altri progetti non
  partivano mai. Ora vignette e fasi delle pipeline si alternano, e un errore del batch non blocca piu gli altri lavori.
- Le pipeline create da una versione precedente con fasi diverse (il film della 1.36 senza la fase voce e musica)
  si aggiornano da sole all'avvio: le fasi gia completate restano, le altre vengono rimesse in coda nell'ordine giusto.
- AVVIA PIPELINE su una pipeline rimasta ferma (nessuna fase in lavorazione da almeno 2 minuti) la sostituisce invece di rispondere
  "Una pipeline e gia in esecuzione".
- Chiudere lo Studio a meta di un lavoro lungo non lo fa piu fallire dopo 3 riaperture: riprende (fino a 10 volte).

- Collaudo completo dall'app di tutti gli studi sul profilo del fisso AMD (RX 6600, ROCm, niente CUDA): libro, fumetto,
  film, animazione, musica, audio, videogioco, regalo personalizzato, Regia ed ELIMINA PROGETTO. Corretto quello che
  il collaudo ha trovato:
  - l'impaginazione del fumetto aspetta la fine di tutte le vignette (prima, con i lavori alternati, partiva dopo la
    prima vignetta e si fermava con "15 vignette su 16 non sono state disegnate");
  - il prodotto finito compare nella pagina del progetto: lettore video per film e animazioni, lettore audio per
    musica, audio e audiolibri, link Scarica (prima la sezione appariva solo dopo qualche secondo e in fondo);
  - lo stesso file consegnato piu volte (fine batch, consegna, GENERA DELIVERABLE) compare una volta sola;
  - la musica dura quanto chiesto nel progetto ("2 minuti" = 120 s; prima sempre 60 s);
  - la pagina GENERA FUMETTO BATCH apre da sola il batch del progetto (prima "Nessun batch selezionato");
  - film e animazioni: la pipeline scrive anche la sceneggiatura del Film Studio (prima vuota) e crea i personaggi
    principali nella Story Bible (prima l'Animation Studio diceva "Nessun personaggio"); lo stesso per l'audio;
  - nella shot list si legge e si ascolta la voce narrante di ogni inquadratura;
  - coda lavori e struttura in italiano (Testi, Inquadrature, Consegna...; scena "scritta" invece di "draft").

### Nuovo
- Il motore dei lavori scrive il suo stato (logs/worker_status.json). La coda del progetto mostra cosa sta facendo lo
  Studio in quel momento e da quanto, e perche i lavori di un progetto aspettano; nella barra laterale compare
  "worker". Se il motore non risponde da 2 minuti con lavori in coda, lo Studio lo riavvia da solo (API
  /api/system/worker).

## 1.37.0 - 13 dicembre 2026 - Dall'idea al prodotto finito: storia animata, libro completo, regalo personalizzato

### Nuovo
- **Film e storia animata su ogni PC.** Sulle GPU AMD (niente CUDA) e sulla CPU le inquadrature sono fotogrammi SDXL
  animati con FFmpeg (carrello, zoom, panoramica, tilt, gru, camera a mano secondo la grammatica dell'inquadratura);
  con una GPU NVIDIA restano video veri (Wan) e se una ripresa fallisce si usa il fotogramma animato. Prima su AMD la
  fase video si fermava ("serve CUDA").
- Narrazione in italiano per ogni inquadratura, letta dalla voce narrante (Piper, sulla CPU); la clip dura quanto la
  sua narrazione. Colonna sonora strumentale con ACE-Step lunga quanto il film (ora anche sulla CPU, lenta).
  Sottotitoli italiani: file SRT tra le consegne e traccia nel file MP4. Montaggio automatico con dissolvenze, voce
  sopra la musica, master MP4 720p con QC.
- Pipeline film/animazione: testo -> voce e musica -> inquadrature -> montaggio -> QC -> consegna. Per le storie
  animate le immagini hanno lo stile di un film d'animazione.
- **Libro completo.** Il libro nuovo parte dallo Story Architect (logline, personaggi, scaletta con beat) e dalla
  lunghezza indicata ("200 pagine", "30000 parole"); poi capitoli, copertina illustrata generata con ComfyUI e
  audiolibro MP3 con la voce narrante, oltre a DOCX, PDF di stampa ed EPUB. Se un motore manca il libro esce lo stesso
  (copertina tipografica, senza audiolibro) e il risultato lo dice.
- **Regalo personalizzato** (pulsante nella barra laterale): libro illustrato o fumetto con protagonista una persona
  vera. Nome, eta, aspetto, carattere, manie, passioni, tema, occasione, dedica e una foto: la foto diventa il
  riferimento di somiglianza (IP-Adapter) per tutti i disegni e la copertina. Il libro illustrato ha un'immagine per
  capitolo anche nel PDF, nell'EPUB e nel DOCX. La foto resta sul PC.
- Nuovo progetto: "Produci tutto in automatico" avvia subito la pipeline completa.
- Il fumetto usa il numero di tavole indicato nella lunghezza ("24 tavole"), non piu sempre 8.

## 1.36.8 - 12 dicembre 2026 - Blocco all'avvio di ComfyUI, versione vecchia aperta dal collegamento

### Corretto
- ComfyUI che si blocca gia all'avvio sulla GPU (hipErrorLaunchFailure, CUDA error, memoria esaurita): un controllo
  del worker ogni minuto lo riconosce dal log dell'ultimo avvio e passa da solo a GPU in modalita sicura e poi a CPU,
  senza aspettare un disegno e senza pulsanti. Anche prima di disegnare si scende subito invece di riavviare uguale.
- "Estrai tutto" crea una cartella nuova per ogni zip e il collegamento sul desktop apriva ancora la versione vecchia.
  Ora il launcher cerca la versione piu recente (cartelle vicine e sottocartelle, fino a due livelli) e fa puntare li
  install.json e i collegamenti di Desktop e menu Start; l'app mostra un avviso se si sta usando una versione vecchia.
- AVVIA PIPELINE annulla i lavori rimasti in coda o bloccati delle pipeline precedenti dello stesso progetto: la coda
  non mostra piu ogni fase due volte.
- Riparazione di ComfyUI: il controllo dei pacchetti (torch-directml) non scrive piu un traceback rosso nel registro.

## 1.36.7 - 12 dicembre 2026 - Ripiego automatico quando la GPU si blocca

### Corretto
- RX 6600 con PyTorch ROCm: la prova di installazione passava ma SDXL si bloccava ("CUDA error: unspecified launch
  failure / hipErrorLaunchFailure"), poi ComfyUI restava appeso (timeout di 900 s) e si fermava. Ora lo Studio
  riconosce il blocco della GPU (anche timeout e ComfyUI che non risponde), scende da solo di un livello e riavvia
  ComfyUI riprendendo la stessa vignetta: GPU -> GPU in modalita sicura (--use-split-cross-attention, --lowvram,
  --fp32-vae, --disable-smart-memory) -> CPU. Vale per AMD (ROCm) e NVIDIA (CUDA).
- Prima di ogni lavoro di ComfyUI lo Studio scarica dalla VRAM i modelli di Ollama: qwen3:8b occupa circa 6 GB e
  su una scheda da 8 GB SDXL non ci stava insieme.
- Tempo massimo per vignetta secondo la modalita: 900 s GPU, 1800 s GPU sicura, 3600 s CPU (con 640x832, 18 passi).
- AVVIA PIPELINE riprende il batch rimasto in pausa invece di crearne un altro; se ComfyUI e spento prova prima a
  riavviarlo (anche in modalita sicura o CPU) e si ferma solo se non riparte.

### Nuovo
- Sistema > Motori > ComfyUI mostra la modalita in uso e perche ci si e arrivati; RIPROVA LA GPU torna alle
  impostazioni dell'installazione (per esempio dopo un aggiornamento del driver).

### Verifiche
- Test del fumetto completo con 1 e 2 blocchi della GPU simulati: modalita sicura o CPU, vignette tutte disegnate,
  PDF e CBZ, pipeline completata; RIPROVA LA GPU ripristina gli argomenti originali.
- CI su Windows: lo Studio (supervisore desktop) riavvia ComfyUI con gli argomenti della modalita sicura e ComfyUI
  riparte con quelli.

## 1.36.6 - 12 dicembre 2026 - Fumetto completo sulle GPU AMD

### Corretto
- GENERA INTERO FUMETTO proponeva come primo workflow "video_wan22_ti2v_5b_i2v" (video, richiede CUDA): sulla
  RX 6600 tutte le vignette fallivano con "Risorse insufficienti ... richiede CUDA". Ora la pagina del batch mostra
  solo i workflow che disegnano vignette, con il predefinito per primo; batch e singole vignette usano sempre un
  workflow per immagini (un workflow video scelto per sbaglio viene sostituito); i batch rimasti con un workflow
  non adatto vengono annullati all'avvio, con il motivo.
- Vignette adatte all'hardware: con ComfyUI sulla CPU 640x832 a 18 passi e tempo massimo di un'ora per vignetta
  (896x1152 a 30 passi richiederebbe oltre mezz'ora); con PyTorch ROCm la GPU AMD conta come backend ROCm nelle
  verifiche di compatibilita (musica ACE-Step compresa).
- Film e animazione su GPU non NVIDIA: la pipeline dice subito che i video richiedono CUDA invece di fallire
  ripresa per ripresa.

### Verifiche
- Nuovo test del fumetto completo sui due PC del collaudo: fisso Ryzen + RX 6600 (ComfyUI ROCm e CPU) e portatile
  MSI RTX 5070 8 GB (CUDA): testi, vignette, impaginazione, controllo qualita, PDF e CBZ, pipeline completata;
  sul portatile NVIDIA anche la pipeline del film genera le riprese.
- CI su Windows: ComfyUI vero disegna una vignetta SDXL su CPU tramite lo Studio (circa 17 minuti su 4 core) e la
  pagina viene impaginata.
- CI: l'installer usa il token del job per l'API di GitHub (il limite anonimo dava 403 nel controllo delle fonti).

## 1.36.5 - 12 dicembre 2026 - Il fumetto non arriva alla consegna senza disegni

### Corretto
- Con ComfyUI attivo ma vignette che fallivano, la pipeline impaginava pagine vuote e si fermava solo alla consegna
  ("32 vignette non ancora disegnate"). Ora il batch si mette in pausa se le prime 3 vignette falliscono
  (errore di ComfyUI o dei modelli, non della singola vignetta) e conserva l'errore; impaginazione, controllo e
  consegna si fermano con "N vignette su M non sono state disegnate. Errore di ComfyUI: ...".
- Il messaggio del controllo qualita riporta l'errore di ComfyUI; la pagina del batch mostra il motivo della pausa.

## 1.36.4 - 11 dicembre 2026 - Diagnosi e riparazione di ComfyUI dall'app

### Nuovo
- Sistema > Motori: riquadro ComfyUI con causa del mancato avvio (riconosce DirectML, errori PyTorch ROCm/CUDA,
  pacchetti mancanti, porta occupata, blocchi dell'antivirus), cosa fare, PyTorch e argomenti in uso, stato nel
  launcher e log dell'ultimo avvio e della riparazione.
- Pulsanti RIAVVIA COMFYUI, RIPARA COMFYUI e RIPARA COMFYUI (CPU): la riparazione si apre in una finestra separata
  e al termine ComfyUI riparte da solo con i nuovi argomenti; COPIA DIAGNOSI copia tutto da incollare in chat.
- Nella barra laterale "comfyui: NON ATTIVO" porta a questa diagnosi ("perche?").
- Launcher: arresto di un singolo servizio (/v1/services/{nome}/stop); il riavvio di ComfyUI rilegge
  l'installazione e lo aggiunge se non era tra i servizi avviati.

## 1.36.3 - 11 dicembre 2026 - Pipeline del fumetto e messaggi del controllo qualita

### Corretto
- AVVIA PIPELINE su un fumetto con ComfyUI spento arrivava fino alla consegna e poi si fermava con
  "Quality gate bloccante non superato", senza dire perche. Ora la pipeline si ferma al passo dei disegni con
  "ComfyUI non e attivo: le vignette non possono essere disegnate" e cosa fare; i passi successivi restano in
  attesa di quella fase.
- Il blocco del controllo qualita elenca cosa blocca la consegna e come risolverlo (per esempio "32 vignette non
  ancora disegnate: ComfyUI non e attivo, avvialo da Sistema > Motori e poi premi GENERA FUMETTO BATCH").

## 1.36.2 - 10 dicembre 2026 - Riparazione di ComfyUI anche dal collegamento del desktop, logo SV

### Corretto
- Avviando dal collegamento del desktop ComfyUI restava NON ATTIVO ("--directml"): la riparazione partiva solo da
  AVVIA.bat. Ora e il launcher stesso ad accorgersene: apre una finestra con la riparazione (PyTorch ROCm per la GPU
  AMD, oppure CPU) e al termine avvia ComfyUI senza dover riaprire lo Studio.
- Dopo la riparazione il collegamento del desktop e install.json puntano alla versione dell'app appena estratta.
- CI: la prova su Windows parte dal launcher, come il collegamento del desktop, e controlla anche il secondo avvio.

### Nuovo
- Logo SV di Stefano Viappiani nell'icona dell'app (collegamento, finestra, barra delle applicazioni), nella barra
  laterale e come icona delle pagine.

## 1.36.1 - 9 dicembre 2026 - ComfyUI riparato sui PC aggiornati dalla 1.35

### Corretto
- Sui PC con ComfyUI installato dalla 1.35 (GPU AMD, DirectML) ComfyUI restava NON ATTIVO con
  "unrecognized arguments: --directml": l'ambiente non era stato rifatto. Ora AVVIA.bat se ne accorge e lo ripara
  da solo una volta (PyTorch ROCm per la GPU AMD, oppure CPU); c'e anche RIPARA_COMFYUI.bat.
- L'installazione di ComfyUI prova davvero ad avviarlo (--quick-test-for-ci) con gli stessi argomenti del launcher:
  se con la GPU non parte ripiega sulla CPU, e un ComfyUI che non parte non viene piu registrato come installato.
- Il launcher scarta --directml; Sistema > Motori mostra solo l'errore dell'ultimo avvio di ComfyUI, o dice di
  lanciare RIPARA_COMFYUI.bat se ComfyUI e ancora quello con DirectML.
- CI: nuova prova su Windows che parte da un ComfyUI della 1.35, lo ripara e lo vede attivo tramite il launcher.

## 1.36.0 - 9 dicembre 2026 - ComfyUI sulle GPU AMD, eliminazione dei progetti

### Corretto
- ComfyUI non partiva sulle GPU AMD/Intel: torch-directml esiste solo per PyTorch 2.4.1, con cui ComfyUI 0.47
  si chiude all'avvio (comfy_kitchen). Ora sulle AMD l'installer usa PyTorch ROCm per Windows di AMD (TheRock,
  indice stabile, torch 2.15 + ROCm 10.2; RX 6600 = gfx1032), verifica con un calcolo di prova che la GPU risponda
  e, se non risponde, installa PyTorch per CPU e avvia ComfyUI con --cpu. Sulle RX 6000 ComfyUI parte con
  --force-fp16. Verificato in CI che i pacchetti per gfx1030/1032/1100/1201 si risolvono su Windows con ComfyUI.
- La Regia accettava al massimo 2000 caratteri: ora 100.000; il contesto del modello cresce con la lunghezza.
- Sezione Produzione: diceva solo "GateDeliverable" quando la produzione non era avviata.

### Nuovo
- ELIMINA PROGETTO (con conferma del titolo e backup completo prima di eliminare).
- Descrizione del progetto visibile nella pagina, con COPIA e NUOVO PROGETTO CON QUESTA DESCRIZIONE.
- Avviso nella pagina del progetto quando ComfyUI non e attivo e serve (fumetto, film, animazione, musica, gioco),
  con il prossimo passo da fare; in Sistema > Motori il motivo letto dal log di ComfyUI.
- In Sistema > Motori, Ollama mostra solo i modelli ammessi.

## 1.35.4 - 9 dicembre 2026 - Autotest isolato dai motori gia avviati

### Corretto
- L'autotest di INSTALLA/AGGIORNA restava appeso (e alcuni test fallivano) sui PC con Ollama o ComfyUI gia avviati:
  i test parlavano con i motori veri sulle porte 11434/8188. Ora usano porte chiuse e non li toccano mai
  (riprodotto con servizi che accettano la connessione e non rispondono: prima il test restava fermo, ora passa).
- L'autotest ha un limite di 40 minuti, stampa dove e fermo un test che dura oltre 5 minuti e, alla fine, l'elenco
  dei test falliti con il motivo.

## 1.35.3 - 9 dicembre 2026 - Defender che blocca i programmi dello Studio

### Nuovo
- INSTALLA e AGGIORNA riconoscono la regola ASR di Defender "blocca i file eseguibili poco diffusi" (che compare
  come "Azione rischiosa bloccata" e impedisce di avviare StudioLauncher.exe, LACS.exe e il Python dell'app) e
  spiegano come escludere le sole cartelle dello Studio. Con `-EsclusioneDefender` lo fanno loro, dopo la conferma
  di amministratore.
- AVVIA.bat avvisa invece di non fare nulla quando Windows non lascia partire lo Studio.

### Corretto
- L'output dei comandi Python dell'installer (migrazioni, autotest) finisce ora anche in install.log: prima un
  autotest fallito lasciava nel log solo "Comando fallito".

## 1.35.2 - 8 dicembre 2026 - Modelli Hugging Face e controllo in anticipo dei passi di COMPLETE

### Corretto
- INSTALLA si fermava su ACE-Step con "Hugging Face non ha restituito lo SHA-256": i repository passati allo
  storage Xet non mandano piu l'header X-Linked-Etag. Ora l'impronta si legge dall'API di Hugging Face (paths-info,
  poi elenco della cartella, poi header), con tre tentativi; il download resta annullato se non c'e un'impronta.
- Demucs si installa nell'ambiente di ComfyUI con i vincoli di PyTorch gia installati: non puo sostituire il
  PyTorch DirectML/CUDA di ComfyUI.

### Verificato
- Nuovo controllo in CI su Windows di tutte le fonti dei 30 componenti di COMPLETE senza scaricare i modelli:
  release GitHub e asset, archivi git, impronte SHA-256 di tutti i 15 file Hugging Face (tutte trovate), e
  risoluzione dei pacchetti di ComfyUI + Demucs con torch-directml.

## 1.35.1 - 8 dicembre 2026 - ComfyUI su AMD (DirectML)

### Corretto
- INSTALLA si fermava al passo di ComfyUI sulle GPU AMD/Intel (DirectML) con "no version of torch==2.4.1+cpu":
  il vincolo per i requisiti di ComfyUI veniva da `torch.__version__`, che sulle ruote Windows di PyPI vale
  "2.4.1+cpu" mentre il pacchetto installato e "2.4.1". Ora i vincoli (torch, torchvision, torchaudio) vengono dai
  metadati dei pacchetti installati, anche per l'ambiente delle voci. Verificato che i requisiti di ComfyUI 0.47.2
  si risolvono su Windows con torch-directml e torch 2.4.1.

## 1.35.0 - 8 dicembre 2026 - Installazione con Windows che blocca Python, solo i modelli Ollama ammessi

### Corretto
- INSTALLA si fermava al passo 3 con "Failed to query Python interpreter ... Accesso negato (os error 5)" quando
  Windows (Smart App Control, regole di Defender o un antivirus) impedisce di avviare il `python.exe` di un ambiente
  virtuale appena creato. Ora ogni ambiente viene provato subito (con tre tentativi, per l'antivirus che analizza il
  file); se resta bloccato l'installer mostra la diagnosi (stato di Smart App Control, regole Defender, eventi Code
  Integrity, rilevamenti recenti) e usa una copia completa dell'interprete Python che Windows ha gia lasciato
  avviare, nello stesso percorso: app, launcher, COLLAUDO e VERIFICA_AMBIENTE non cambiano. Un ambiente rimasto
  bloccato da un'installazione precedente viene sostituito alla ripresa.

### Cambiato
- Modelli Ollama: la suite usa solo `qwen3:8b`, `gpt-oss:20b`, `qwen3-coder:30b` e `nomic-embed-text`. Tolti
  `qwen3:4b`, `qwen3:14b` e `qwen2.5vl:7b`; tutti i profili hardware usano `qwen3:8b`. Le impostazioni salvate con
  altri nomi tornano ai modelli ammessi (`qwen3:latest` vale come `qwen3:8b`).
- Il controllo d'identita dei personaggi del fumetto (che richiedeva un modello vision) viene saltato con il
  motivo, finche non si configura un modello vision.
- Se sul PC c'e gia un Ollama avviato o un archivio di modelli (`OLLAMA_MODELS` o `%USERPROFILE%\.ollama\models`),
  installer e launcher usano quelli: i modelli gia presenti non vengono riscaricati.

## 1.34.2 - 7 dicembre 2026 - Verifica delle release piu robusta

### Corretto
- La verifica delle release ignora i file che Esplora risorse crea nelle cartelle sfogliate (Thumbs.db,
  desktop.ini): prima facevano risultare "file non previsto" la copia installata (collaudo Core) e potevano
  bloccare AGGIORNA.
- Un collaudo ripreso dopo un riavvio del worker non rifa gli scenari gia conclusi.

### Verificato
- La CI installa ora una release firmata (chiave di prova) senza -ConsentiNonFirmata: installazione, autotest,
  collaudo Core con la firma della copia installata verificata, aggiornamento con la chiave della versione installata,
  disinstallazione e reinstallazione.

## 1.34.1 - 7 dicembre 2026 - Collaudo: prontezza e ciclo dell'installer

### Nuovo
- **Motori e modelli** nella pagina Collaudo: prima di iniziare, per ogni scenario, cosa manca su questo PC e quali
  profili installare (con il comando AGGIORNA da usare).
- Profilo **APP** dell'installer: solo l'applicazione, senza motori AI (prova dell'installazione o PC senza GPU).
  Il profilo CORE ora lo include.
- `DISINSTALLA.bat -Silenzioso` (scelte predefinite, nessuna domanda, progetti sempre conservati) e log
  `uninstall.log`, usato dal collaudo per verificare disinstallazione e reinstallazione.
- `COLLAUDO.bat --strict` per i controlli automatici; `tools/acceptance_summary.py` riassume i rapporti ricevuti
  (esiti, tempi, VRAM, giudizi, matrice, cosa correggere).
- CI: ciclo completo di un PC terzo su Windows pulito a ogni modifica (installazione vera con download e verifica
  SHA-256, autotest, collaudo automatico, aggiornamento, disinstallazione conservando i dati, reinstallazione).

### Corretto
- Le schede video virtuali (Hyper-V, VMware, desktop remoto...) non risultano piu GPU dedicate.
- Il menu dell'installer indica il numero giusto per COMPLETE.

## 1.34.0 - 6 dicembre 2026 - Fase P12 Collaudo di accettazione

### Nuovo
- **Collaudo** (pagina nuova, barra in alto e dashboard): prove end-to-end sui PC reali per i tre banchi della
  sez. 44.1 (portatile MSI, desktop Ryzen/RX 6600, PC terzo), con il banco consigliato in base all'hardware.
  - 11 scenari automatici con i motori reali (core e backup, hardware e modelli, libro, fumetto, voce e audio,
    musica, film, animazione, videogioco, dipendenze, regia) che producono risultati veri e li verificano con
    controlli oggettivi su PDF, EPUB, DOCX, CBZ, immagini, audio e video; tempi e picco di VRAM registrati.
  - Giudizio dell'utente sui risultati creativi (approvato / da rifare con nota), richiesto per l'accettazione.
  - 4 scenari guidati con controlli automatici: funzionamento offline con la rete davvero staccata, SSD esterno
    (spostamento, scollegamento, ricollegamento), app desktop (avvio da LACS.exe, riavvio del worker, recovery dopo
    una chiusura forzata), installazione, aggiornamento e disinstallazione con i progetti conservati.
  - Limiti dichiarati: se la compatibilita dice che l'hardware non regge un workflow, lo scenario risulta "limite
    dichiarato" e vale come superato; se manca un motore o un modello risulta "bloccato" con cosa installare.
  - Rapporto da inviare: zip con PDF, JSON con impronta SHA-256, campioni ridotti e diagnostica senza dati personali.
  - Importazione dei rapporti degli altri PC (controllo dello SHA-256) e matrice di accettazione per fase e banco:
    gradino E2E per P0-P11 e stato della P12.
  - `COLLAUDO.bat` e `cli acceptance`: scenari automatici e rapporto dalla riga di comando.
- Il supervisore indica ai servizi l'avvio dall'app desktop (verificato dal collaudo).
- Migrazione 0026.

## 1.33.0 - 6 dicembre 2026 - Regia unica

### Nuovo
- **Regia**: chat in italiano che trasforma una richiesta in un piano di modifiche su tutti gli studi, con anteprima,
  conferma, esecuzione in coda e annullamento.
  - Azioni disponibili: riscrittura di un capitolo, modifica di un personaggio (con gli elementi collegati segnati da
    aggiornare), scena del film allungata o accorciata (inquadrature di continuazione quando servono piu di 10 s),
    inquadratura modificata, nuova versione di un brano con un altro stile, sezione rifatta, brano allungato,
    vignetta modificata e rigenerata, elemento di gioco modificato, rigenerazione di tutto cio che e da aggiornare,
    anteprima del film.
  - Il piano mostra per ogni azione cosa cambiera, quanti elementi diventano da aggiornare e i minuti GPU stimati;
    le singole azioni si possono escludere.
  - Il montaggio si aggiorna senza perdere rifilature, transizioni e cartelli; il brano nuovo prende il posto del
    vecchio nella traccia musicale; dopo modifiche a film o musica l'anteprima del film si rifa da sola.
  - Annullamento dell'intero piano (dal piu recente): testi, campi, clip e preferiti tornano com'erano.
  - Il modello locale lavora su riferimenti brevi (S1, M2, P3...) tradotti negli id reali; azioni o bersagli
    inesistenti vengono scartati con una nota; richiesta ambigua -> domanda di chiarimento.
  - Senza Ollama, pianificatore a regole per le richieste piu comuni.
- API `/api/projects/{pid}/director` (piano, conferma, scarto, annullamento); migrazione 0025.

## 1.32.0 - 6 dicembre 2026 - Fase P11 Installer, Storage Manager e modalita offline

### Nuovo
- **Dischi e offline**: nuova pagina (barra in alto, dashboard, Sistema) con tre schede.
  - **Dischi**: categorie di dati con percorso, unita, tipo (interno, rimovibile, rete), spazio e stato; unita
    rilevate; prova di una cartella (scrittura, latenza, velocita, blocchi di SQLite) con l'esito per ogni
    categoria; spostamento guidato con verifica SHA-256 di ogni file e originale conservato; il database resta su un
    disco interno (no rete, no rimovibile).
  - **Dischi scollegati**: ogni cartella su un altro disco porta un marcatore. Se il disco manca la categoria risulta
    scollegata: nessun file viene creato al suo posto (anche quando resta un punto di montaggio vuoto), nulla viene
    cancellato, lo Studio si avvia comunque, l'API risponde "disco_scollegato" con un messaggio chiaro, i lavori che
    ne hanno bisogno aspettano senza consumare tentativi e ripartono da soli quando il disco torna.
  - **Ricollegamento**: se il disco torna con un'altra lettera (o un altro punto di montaggio) la pagina trova la
    cartella con il marcatore di questa installazione e propone RICOLLEGA, con conferma; i riferimenti nel database
    sono gia portabili. Le cartelle scelte all'installazione ricevono il marcatore al primo avvio.
  - **Verifica offline**: prova reale di Chat, RAG, Libro, Fumetto, Audio, Musica, Video, Animazione, Gioco, Export,
    Backup e Ripristino con la rete bloccata, su un progetto temporaneo poi eliminato; esiti "funziona offline",
    "pronto", "non disponibile", "errore", con gli host contattati se una funzione prova a uscire. Le generazioni
    pesanti solo su richiesta.
  - **Modalita offline**: il backend e il worker non aprono connessioni verso Internet (proxy compresi), i download
    dei modelli sono disattivati, i motori partono con Hugging Face e Transformers offline.
  - **Backup automatici**: backup quando ci sono modifiche (24 ore per default), prova di ripristino settimanale in
    una cartella temporanea (hash, integrita, chiavi esterne, conteggi, asset leggibili), storico delle prove,
    avviso se i backup sono sullo stesso disco dei dati; con il disco degli asset scollegato il database si salva
    comunque.
- **Release firmate**: manifest SHA-256 di ogni file e firma RSA-3072 (`tools/release_sign.py`, Python puro);
  INSTALLA e AGGIORNA verificano firma e file prima di procedere (file modificati, mancanti o aggiunti bloccano
  l'operazione); AGGIORNA usa la chiave della versione installata. Copie di sviluppo solo con -ConsentiNonFirmata.
- README: requisiti minimi e consigliati, dischi, offline e backup, impronta della chiave di firma.

### Corretto (fasi precedenti)
- Mancavano i backup automatici (sez. 27): ora il worker li crea e prova periodicamente il ripristino.
- Cambiare un percorso dei dati da Sistema spostava la cartella senza copiare i file (lo Studio ripartiva vuoto):
  ora si passa sempre dallo spostamento verificato.
- Con un disco esterno scollegato le cartelle venivano ricreate vuote sul disco di sistema e il backend non partiva.
- FastAPI: eventi di avvio e arresto sostituiti con lifespan (deprecati); import inutilizzati rimossi; annullare un
  batch inesistente ora risponde "non trovato".
- Controlli automatici: azioni GitHub aggiornate (Node 24), verifica delle firme con Windows PowerShell 5.1 e
  PowerShell 7.


## 1.31.0 - 6 dicembre 2026 - Fase P10 Applicazione desktop e Process Supervisor

### Nuovo
- **Applicazione desktop** (`bin/LACS.exe`, Tauri 2 con WebView2): lo Studio si apre in una finestra propria,
  senza browser e senza file .bat da aprire a mano. I collegamenti sul Desktop e nel menu Start puntano all'app.
  - Pagina di avvio con l'avanzamento dei servizi (Ollama, ComfyUI, backend, worker), poi passaggio automatico
    allo Studio.
  - Icona nell'area di notifica: apri lo Studio, stato dei servizi, apri nel browser, cartella dei log, riavvia i
    servizi non attivi, esci. Istanza unica: un secondo avvio porta in primo piano la finestra gia aperta.
  - Stato dei servizi con log consultabili nell'app, riavvio del singolo servizio e "Riprova".
  - Se il backend smette di rispondere la finestra mostra lo stato dei servizi e rientra da sola nello Studio
    appena il supervisore lo ha riavviato.
  - Chiusura ordinata: chiudendo la finestra (o con "Esci") il backend chiude la sessione e tutti i servizi si
    arrestano; in alternativa l'app puo restare nell'area di notifica. Dimensione e posizione della finestra
    vengono ricordate.
  - I link esterni e quelli che aprono una nuova finestra (PDF, export) vanno nel browser di sistema; le pagine
    servite dal backend non possono chiamare i comandi dell'app.
  - Senza WebView2 l'app avvia il launcher in modo console e lo Studio si apre nel browser.
- **Process Supervisor in modo desktop** (`StudioLauncher -desktop`): nessuna finestra, API di controllo locale
  (stato dei servizi, eventi, log, riavvio, riprova, arresto) protetta da token e accessibile solo da
  127.0.0.1; si arresta da solo se l'app desktop termina, anche in modo brusco.
- **Recovery**: dopo una chiusura anomala il supervisore arresta i processi rimasti attivi della sessione
  precedente (solo quelli dello Studio), il backend segnala la chiusura anomala, controlla l'integrita del database
  e indica i lavori ripresi e l'ultimo backup utilizzabile (`/api/system/recovery`).
- Controllo di salute leggero `/api/system/health` (il supervisore non scansiona piu il database ogni pochi
  secondi); i servizi riavviati automaticamente tornano "attivi" appena rispondono; all'arresto i processi che
  non si chiudono entro 8 secondi vengono terminati.
- **Installer**: verifica e, se manca, installa il WebView2 Runtime dal programma ufficiale Microsoft con firma
  digitale verificata; collegamento "modo diagnostica" nel menu Start; AVVIA.bat apre l'app desktop; la
  disinstallazione rimuove anche la cache dell'app desktop; l'arresto dello Studio passa dal supervisore.

### Corretto
- La scritta ANTEPRIMA del montaggio veloce e ora un'immagine sovrapposta: l'anteprima funziona anche con build di
  FFmpeg senza il filtro drawtext (prima falliva con "Filter not found").
- **Installer**: una stringa in `common.ps1` ("SHA-256 di $f: ...") era un errore di sintassi di PowerShell che
  impediva il caricamento degli script di INSTALLA e AGGIORNA (presente dalla 1.21.0). Corretta, con un test
  che controlla tutti gli script.
- Gli errori di FFmpeg riportano nel messaggio le ultime righe significative; l'audio del montaggio viene
  consegnato all'encoder AAC in un formato esplicito (stereo, 48 kHz, frame da 1024 campioni) e dopo ogni unione
  di clip si ripristina la frequenza dei fotogrammi: con FFmpeg 7 il montaggio con una dissolvenza dopo un taglio
  netto falliva ("The inputs needs to be a constant frame rate").
- Analisi della voce: un suono stazionario (vocale tenuta, tono puro) non restituiva l'intonazione, perche tutti i
  frame avevano la stessa energia e venivano scartati. Emergeva su Windows con FFmpeg 7 nei test di casting e take.
- Test resi stabili su Windows (controlli automatici GitHub): voce sintetica di prova senza FFmpeg, attese della
  coda GPU e dei download in background.
- Controlli automatici: nuovo job che compila l'app desktop su Windows (MSVC) e prova il supervisore vero con il
  backend vero su Windows; test del supervisore Go con il rilevatore di race.

### Test
- 13 nuovi test Python (189 in totale) e 7 test Go del supervisore (anche con il rilevatore di race), piu 6 test
  Rust (uno usa il supervisore e il backend veri). Il supervisore e stato provato col backend vero: avvio, riavvio, arresto ordinato senza processi residui,
  crash del launcher con recovery degli orfani, chiusura dell'app padre.
- L'app desktop e stata provata in una finestra reale (Linux, WebKitGTK sotto Xvfb): avvio, passaggio allo Studio,
  tre crash di fila del backend con rientro automatico, chiusura ordinata con codice 0 e nessun processo rimasto.
  L'eseguibile Windows e compilato ma non ancora eseguito su Windows.

## 1.30.0 - 6 dicembre 2026 - Fase P9 Model Manager e Hardware Compatibility Manager

### Nuovo
- **Modelli e hardware**: nuova pagina con quattro schede (Modelli, Hardware e profili, Compatibilita, Risorse),
  raggiungibile dalla dashboard, da Sistema e dalla nuova barra di navigazione.
- **Model Manager** (sez. 23 e 42): elenco dei modelli con motore, stato (installato, non installato, da aggiornare,
  corrotto, in corso), versione, dimensione, VRAM e RAM stimate, licenza, SHA-256, percorso, workflow e profili che
  lo usano. Installazione e aggiornamento dall'app con avanzamento: i pesi di Hugging Face si scaricano in un file
  temporaneo, si confrontano con lo SHA-256 pubblicato e solo allora sostituiscono il file; i modelli Ollama con
  `pull`. Verifica dei file installati (rileva file corrotti o modificati; registra il riferimento per i file messi a
  mano), rimozione con avviso se un workflow predefinito li usa (Ollama: `DELETE /api/delete`). Le operazioni sono
  registrate e il lock file resta nel formato dell'installer.
- **Requisiti nel manifest** (`components.json`, schema 2): motore, VRAM minima e consigliata, RAM, precisione,
  backend supportati e ripiego su CPU per ogni modello e motore; per l'LLM i valori dipendono dal modello del profilo.
- **Hardware Compatibility Manager** (sez. 38 e 44): ogni modello, workflow e profilo viene valutato sull'hardware
  rilevato (compatibile, al limite, insufficiente, non supportato) con i motivi; i workflow sommano gli add-on
  (encoder, adapter, VAE) al modello principale. Matrice di riferimento per 8 classi di hardware in
  `installer/compatibility.json`, generata dagli stessi requisiti.
- **Collaudo dei profili**: prove reali di CPU, disco, FFmpeg (720p H.264), LLM (token/s misurati da Ollama) e
  immagine SDXL, registrate con l'impronta hardware; un profilo diventa "collaudato su questa macchina" solo quando
  le sue prove sono passate su quell'hardware.
- **Gestione delle risorse GPU**: verifica preventiva prima di ogni workflow ComfyUI, che blocca con una spiegazione
  (errore 507 "risorse insufficienti") cio che non puo girare o, a scelta, avvisa soltanto e annota l'avviso
  nell'asset; coda dei lavori GPU (1 alla volta per default, fino a 4) con attesa massima; rilascio della VRAM
  (ComfyUI `/free`, Ollama `keep_alive 0`) a richiesta o dopo ogni lavoro.
- **Barra di navigazione comune** a tutte le pagine: progetti, studi del progetto aperto, sistema, modelli e
  hardware, con lo stato della coda GPU.

### Test
- 11 nuovi test (176 in totale, tutti superati anche con Godot reale): requisiti e matrice allineati, livelli di
  compatibilita, collaudo e impronta, installazione con SHA-256 corretto e sbagliato, verifica di file manomessi,
  aggiornamento, rimozione con avviso, installazione in background, modelli Ollama, verifica preventiva che blocca
  il video su una macchina senza CUDA, coda GPU, API e pagina.

## 1.29.0 - 6 dicembre 2026 - Fase P7 Videogioco e chiusura della P8

### Nuovo
- **Game Studio** (pulsante nella dashboard): GDD, NPC/oggetti/nemici, dialoghi, missioni, livelli, build e QA.
- **GDD** con template, pitch, pilastri, core loop, comandi, stile, pubblico, condizioni di vittoria e sconfitta,
  scope; proposta dall'LLM locale a partire dalla storia.
- **NPC** dai personaggi della Story Bible, **oggetti** (chiave, consumabile, equipaggiamento, collezionabile,
  strumento, oggetto di missione), **nemici** (punti vita, danno, velocita, comportamento, esperienza, bottino),
  **missioni** con obiettivi (parla, raccogli, raggiungi, sconfiggi) e ricompense; oggetti, nemici e missioni
  proposti dall'LLM e collegati per nome agli elementi del progetto.
- **Alberi di dialogo** con scelte condizionate (oggetto o flag richiesto), azioni (flag, dai/togli oggetto, avvia
  o completa missione, fine), espressione del ritratto per battuta, grafo del dialogo; generazione con l'LLM con
  verifica dei collegamenti.
- **Editor di livelli** a griglia (tile e entita: giocatore, NPC, oggetti, nemici, porte con oggetto richiesto,
  uscite, traguardi, cartelli, punti interattivi del point & click) e **generatori procedurali**: mappe top-down
  tutte percorribili, livelli platform con salti sempre possibili, puzzle a casse generati all'indietro dalla
  soluzione e quindi sempre risolvibili (con il numero minimo di spinte), stanze point & click.
- **Ritratti per i dialoghi** con l'identita del personaggio (vista frontale approvata), fondo trasparente e palette;
  sfondi dei livelli e icone degli oggetti generati.
- **Progetti Godot 4 giocabili** per 6 template con un runtime comune: stato di gioco, inventario, missioni con
  avanzamento, dialoghi con ritratti, HUD, vittoria/sconfitta, salvataggio e caricamento (F5/F9), comandi da
  tastiera configurati nel progetto. RPG e adventure top-down con collisioni, NPC, porte e combattimento (RPG);
  platform con salto, piattaforme attraversabili, spuntoni, nemici che pattugliano e salto sulla testa; puzzle a
  casse con annulla e ricomincia; point & click con punti interattivi, oggetti da usare sulla scena, porte chiuse.
- **QA dei giochi** (sez. 22): collisioni (entita dentro i muri, partenza mancante, bordi aperti), raggiungibilita
  di uscite, oggetti e NPC (anche saltando, nei platform), **risolvibilita dei puzzle** con ricerca esaustiva,
  dialoghi (collegamenti rotti, battute irraggiungibili, cicli senza fine), missioni completabili (l'oggetto esiste
  da qualche parte, il nemico e in un livello), comandi (mancanti o in conflitto); in Godot headless uno script di
  QA carica ogni livello, prova i comandi, percorre tutti i dialoghi e verifica salvataggio e caricamento.
  I sei template sono stati eseguiti con Godot 4.7.2 durante lo sviluppo.

### Chiusura della P8
- I **ritratti di gioco** sono nel Dependency Engine: cambiare l'aspetto di un personaggio li rende da rifare (e con
  loro il progetto Godot esportato), la rigenerazione mirata li ridisegna.
- QA dei giochi completo: collisioni, input e navigazione si aggiungono a risorse, scene, runtime e salvataggio.

## 1.28.0 - 5 dicembre 2026 - Fase P8 Dependency Engine e QC cross-media

### Nuovo
- **Pagina Dipendenze e QC** (pulsante nella dashboard): elementi da aggiornare, analisi d'impatto, grafo e storico,
  QC cross-media.
- **Invalidazione per aspetto**: ogni legame dice se dipende dall'aspetto visivo, dal testo o dall'audio. Cambiare il
  carattere di un personaggio rende da rivedere i capitoli in cui compare ma non le sue vignette; cambiarne l'aspetto
  tocca vignette, storyboard, riprese e disegni del model sheet, non i capitoli. Lo stesso per i luoghi (sfondi
  dell'animazione), le voci (solo se cambia il suono: motore, modello, velocita, campione...), le pronunce (solo le
  take che contengono il termine) e i dati del libro (la copertina solo se cambiano autore o sottotitolo).
- **Motivi e storico**: ogni elemento da aggiornare dice cosa e cambiato e quando; lo storico delle invalidazioni
  mostra ogni modifica con i suoi effetti per tipo.
- **Analisi d'impatto prima di salvare**: cosa diventerebbe da aggiornare (diretto o a catena) e quanti elementi non
  verrebbero toccati; disponibile anche per la modifica di un personaggio prima del salvataggio.
- **Rigenerazione mirata**: rigenera solo gli elementi marcati (vignette, fotogrammi di storyboard, riprese, take,
  disegni e sfondi dell'animazione, keyframe), nell'ordine delle dipendenze, fermandosi se manca il motore; testi,
  identita visive, copertine ed export si rivedono e si confermano tornando allo stato precedente.
- Nuovi elementi seguiti: fotogrammi di storyboard, identita visive (Character Bible), copertine, scene della
  sceneggiatura, ritratti di gioco (pronto per la P7). **Ogni export** registra le fonti da cui e fatto (capitoli,
  vignette, riprese della timeline, scene, take approvate...): se una fonte cambia o viene rigenerata l'export
  diventa da rifare.
- **QC cross-media** organizzato per mezzo con metrica, valore e soglia: video con fotogrammi al secondo, durata
  rispetto alla timeline e clip mancanti; giochi con risorse mancanti, caricamento delle scene, navigazione della
  storia (collegamenti e scene irraggiungibili), salvataggio/caricamento e runtime (script di QA in Godot headless
  che percorre tutte le scene e prova il salvataggio); coerenza tra media (personaggi della sceneggiatura assenti
  dalla Story Bible, personaggi parlanti senza voce, personaggi disegnati senza identita approvata, durata delle
  inquadrature rispetto alla stima della sceneggiatura, elementi da aggiornare).
- **Storico dei controlli** con l'esito per mezzo nel tempo e **rapporto QC in PDF**.
- Visual novel Godot con salvataggio e caricamento (user://).

## 1.27.0 - 5 dicembre 2026 - Fase P6 Animazione

### Nuovo
- **Animation Studio** (pagina dedicata, pulsante nella dashboard e nel Film Studio): personaggi, stile e palette,
  sfondi, scene animate, animatic e render.
- **Character Model Sheet**: viste fronte, tre quarti, profilo e retro guidate da scheletri OpenPose (ControlNet
  SDXL di xinsir, Apache-2.0); la vista frontale approvata diventa il riferimento d'identita (IP-Adapter) per tutte
  le altre. **Expression sheet** (8 espressioni), **pose sheet** (9 pose: cammina, corre, seduto, indica, saluta,
  salta, pensa...), **bocche** nel set di Preston Blair (A-H e X) disegnate come vettori nei colori del personaggio.
  Ogni disegno viene scontornato in automatico (fondo trasparente) e il punto della bocca si regola con un clic.
  Model sheet del personaggio in PDF.
- **Style lock e palette lock**: descrizione dello stile e seme fissi per tutti i disegni; palette estratta dai disegni
  approvati, conformazione dei colori dei nuovi disegni e misura dell'aderenza. Cambiare stile o palette (dopo averli
  sbloccati) segna come da rigenerare tutto cio che era stato disegnato prima.
- **Background bible**: un ambiente per ogni luogo/momento della sceneggiatura e per i luoghi della Story Bible,
  sfondi generati senza personaggi con la luce del momento, approvazione e PDF con i colori di ogni ambiente.
- **Scene animate a livelli**: sfondo (con zoom e panoramica), personaggi, immagini e testi animati per chiavi
  (posizione, scala, rotazione, opacita, cambio di disegno) con curve lineari, morbide o a scatto; composizione
  automatica dal luogo della scena e dai personaggi citati; anteprima in qualsiasi istante.
- **Lip sync**: forme di bocca dalla voce con Rhubarb Lip Sync (MIT, riconoscitore fonetico adatto all'italiano) o,
  senza Rhubarb, dall'energia e dal timbro della voce; la battuta entra nel render al suo posto e l'inquadratura si
  allunga se serve.
- **Keyframe e movimento**: keyframe iniziale e finale dalla composizione; render deterministico a livelli; oppure
  **in-betweening AI** tra i due keyframe con Wan 2.1 VACE (nuovo workflow con video di controllo mascherato) o
  immagine → video dal keyframe con Wan 2.2.
- **Animatic** con timecode, numero e durata delle inquadrature, battute e voci.
- **QC dell'animazione** nel quality gate: model sheet approvati e aggiornati, stile e palette bloccati, aderenza alla
  palette di keyframe e sfondi, sfondi approvati, battute senza lip sync, animatic.
- Installer: profilo ANIMATION con ControlNet OpenPose SDXL e Rhubarb Lip Sync 1.14.0.

## 1.26.0 - 5 dicembre 2026 - Fase P5 Film e video

### Nuovo
- **Film Studio** (pagina dedicata, pulsante nella dashboard): sceneggiatura, shot list, storyboard, timeline, consegna.
- **Sceneggiatura in formato standard**: scene con intestazione (INT./EST., luogo, momento), elementi azione,
  personaggio, indicazione, battuta, transizione e inquadratura con i rientri del formato; generazione dalle scene
  scritte con l'LLM locale; import ed export Fountain; PDF A4 in Courier Prime 12 con frontespizio, numeri di scena,
  (CONTINUA)/(CONT.) a cavallo di pagina e stima pagine/minuti (una pagina circa un minuto).
- **Shot list con grammatica cinematografica**: campo (da campo lunghissimo a dettaglio, OTS, soggettiva, inserto),
  angolo, movimento di macchina, obiettivo, durata, descrizione, dialogo, transizione in uscita; pianificazione
  automatica dalla sceneggiatura; riordino; modificare un campo sostanziale segna la ripresa da rigenerare.
- **Tre modalita di generazione video**: testo → video (Wan 2.1 1.3B), immagine → video dal fotogramma dello
  storyboard (Wan 2.2 TI2V 5B, 1280x704 a 24 fps) e video da riferimento del personaggio (Wan 2.1 VACE 1.3B) per
  mantenere l'aspetto tra le inquadrature; "Genera tutte".
- **Storyboard**: un fotogramma per inquadratura con SDXL e i controlli d'identita dei personaggi, 16:9/2.39:1/altri
  formati, "usa come keyframe" per l'immagine → video, PDF A4 orizzontale a 6 riquadri.
- **Timeline**: proxy a 360p e filmstrip per ogni ripresa, rifilatura (entrata, durata, fade), divisione, spostamento,
  transizioni (stacco, dissolvenza incrociata, al nero, al bianco, tendine, scorrimento, iris), cartelli di testo,
  montaggio grezzo dalla shot list con le transizioni decise nel decoupage, anteprima veloce a bassa risoluzione.
- **Consegna**: master su preset (Web 1080p, HD 720p, verticale 9:16, quadrato 1:1, film 1080p a -24 LKFS) con il mix
  dell'Audio Studio o le tracce della timeline, e **QC video** automatico: risoluzione e formato pixel, tratti neri,
  fermi immagine, sincronia audio/video, silenzi lunghi, loudness e true peak. Il quality gate dei progetti film e
  animazione ora considera il QC del master e le inquadrature da generare.
- Installer: profilo VIDEO esteso con Wan 2.2 TI2V 5B e VAE, Wan 2.1 VACE 1.3B, CLIP Vision H, SDXL e IP-Adapter.
- Font Courier Prime (OFL) incluso per la sceneggiatura.

### Correzioni
- Le transizioni tra clip con origini diverse (immagine fissa e video) non falliscono piu per timebase diversi.
- La modifica parziale di una clip della timeline non azzera i campi non inviati.

## 1.25.0 - 5 dicembre 2026 - Fase P4 Music Create Studio

### Nuovo
- **Music Create Studio** (pagina dedicata): creazione Simple/Custom, libreria con ricerca e preferiti, editor del brano.
- **Analisi del brano**: tempo (BPM con affidabilita), tonalita (profili di Krumhansl-Schmuckler) e struttura stimata
  dalla matrice di auto-somiglianza di timbro e armonia; le sezioni prendono il nome dai tag del testo ([verse],
  [chorus], [bridge]...).
- **Timeline per sezioni**: forma d'onda con le sezioni colorate per tipo, bordi trascinabili, dividi/unisci, testo e note
  di stile per sezione, ascolto della singola sezione, selezione di un intervallo con Maiusc + trascina.
- **Replace**: rigenera una sezione (anche con testo nuovo) o un intervallo qualsiasi lasciando identico il resto:
  ACE-Step lavora sul brano codificato con una maschera temporale sul latente (nuovo workflow repaint), poi la parte
  nuova viene cucita con dissolvenze incrociate. Intensita regolabile (0,3 variazione leggera, 1 parte nuova), varianti.
- **Extend**: continua il brano o aggiunge un'apertura (5-120 s, durata totale fino a 240 s), con tipo di sezione, testo
  e stile per la parte nuova; la timeline si aggiorna di conseguenza.
- **Stems e mix**: dopo la separazione con Demucs, ogni stem diventa una traccia del mixer (volume, pan, muto/solo);
  il brano si ricompone come nuova versione masterizzata a -14 LUFS (es. versione strumentale o voce piu presente).
- **Versioni e A/B**: lineage di ogni brano (da cosa deriva, cosa ne deriva) e confronto A/B sincronizzato allo stesso
  volume percepito.
- API: analisi, sezioni, replace, extend, lineage, preferiti, confronto, mix degli stems.

### Correzioni
- Le operazioni Extend e Replace non rispondono piu "non implementato".

## 1.24.0 - 5 dicembre 2026 - Fase P3 Voce e audio

### Nuovo
- **Audio Studio** (pagina dedicata): voci e take, casting, dialoghi, effetti e ambienze, mixer, QC e consegna.
- **Secondo motore vocale: Chatterbox Multilingual** (MIT, 23 lingue, italiano incluso): voci espressive
  (espressivita, temperatura, seme) e clonazione zero-shot da un campione di 10-30 secondi. La clonazione richiede la
  dichiarazione di consenso della persona registrata, salvata con la voce; il campione viene controllato (durata,
  clipping, rumore). Gira in un ambiente Python dedicato (3.14) con PyTorch CUDA 12.8 o CPU.
- **Casting**: provini della stessa battuta con piu candidati, ascolto affiancato con le misure (intonazione,
  variabilita, velocita, timbro), proposta dei candidati dall'LLM locale in base al personaggio, scelta che crea la
  voce del personaggio nel registro.
- **Coerenza della voce**: ogni take e analizzata; il profilo della voce nasce dalle take approvate e le take che se
  ne discostano (intonazione, velocita, timbro, livello) vengono segnalate con il motivo.
- **Dialoghi a piu voci**: le scene vengono divise in battute (formato "NOME: battuta", trattino lungo all'italiana,
  virgolette basse) e lette dalla voce di ciascun personaggio, con il narratore per il resto.
- **Effetti, Foley e ambienze** generati in locale con **Stable Audio 3 Small SFX** via ComfyUI (varianti, fino a 2
  minuti), ambienze rese loop senza stacco, importazione di suoni propri con licenza obbligatoria, libreria con ricerca.
- **Cue sheet dalle scene**: l'LLM propone un'ambienza per scena ed effetti/Foley ancorati alle frasi del testo; i
  suoni si generano in blocco.
- **Mixer multitraccia**: tracce voce/musica/effetti/Foley/ambienze, clip con inizio, offset, durata, guadagno, fade e
  loop; gain e pan per traccia, mute, solo, ducking della musica e delle ambienze sotto la voce; montaggio automatico
  dal progetto (voce in ordine narrativo, ambienze per scena, effetti ai punti del cue sheet, tappeto musicale);
  forme d'onda e trascinamento delle clip nell'interfaccia.
- **Mastering e consegna**: rendering in un unico grafo FFmpeg, mastering a due passaggi sul preset (podcast -16 LUFS,
  audiolibro ACX, broadcast EBU R128, streaming -14, film -24), master WAV 24 bit + MP3, stems per traccia.
- **QC audio completo** (sez. 22): loudness integrata, true peak, clipping digitale, silenzi iniziali/finali/interni,
  rumore di fondo, DC offset; esito per preset; integrato nel quality gate del progetto.
- **Mix sotto il video**: il render del video puo usare una sessione del mixer come colonna sonora.
- Programma parlato esportabile su qualsiasi preset con esito del QC.

### Installazione
- Profilo AUDIO esteso: Chatterbox, ComfyUI, Stable Audio 3 Small SFX, encoder T5Gemma.
- L'installer crea ambienti Python dedicati con PyTorch adatto alla GPU per i motori con dipendenze incompatibili.
- Nuova dipendenza dell'app: numpy (analisi audio).

## 1.23.0 - 5 dicembre 2026 - Fase P2 Fumetto

### Nuovo
- **Formati editoriali**: comic book USA, bande dessinee, A4, 17x24, graphic novel 6x9 in, manga B6 e A5, quadrato;
  abbondanza, area di sicurezza, canalino, spessore del bordo e dpi di stampa per progetto; lettura occidentale o manga
  (destra verso sinistra, gabbie specchiate).
- **Gabbie professionali**: 12 layout (griglie, tre righe classiche, vignetta grande sopra/sotto, panoramiche, azione con
  tagli obliqui, manga dinamico, dialogo, splash a vivo, splash con riquadro), vignette poligonali, doppie pagine; i layout
  della v1.20 vengono convertiti al volo; cambiare gabbia non cancella vignette gia lavorate.
- **Lettering**: balloon ovali con coda, urlo (esplosione), sussurro (tratteggiato), pensiero (nuvola con bollicine),
  didascalie, narrazione, onomatopee ruotate e contornate; corpo adattato tra minimo e massimo in punti tipografici,
  maiuscolo opzionale, segnalazione del testo che non entra; font OFL Comic Neue e Bangers inclusi.
- **Auto-lettering** dalla sceneggiatura (didascalie e battute) dentro l'area utile di ogni vignetta, anche manga.
- **Composizione di stampa**: tavole a 300 dpi con abbondanza, vignette a vivo estese fino al taglio, doppie pagine da una
  sola illustrazione, numeri di pagina, scala di grigi; versione schermo per CBZ ed ebook.
- **PDF di stampa** con TrimBox/BleedBox, crocini di taglio, RGB/CMYK/scala di grigi e preflight dedicato (immagini
  mancanti o ingrandite, testo che non entra o fuori dall'area di sicurezza, abbondanza, segnature).
- **PDF digitale e CBZ** con copertina in testa, ComicInfo.xml con formato, doppie pagine e lettura manga.
- **Copertine del fumetto** ebook e stampa (dorso su carta patinata) nel formato del fumetto.
- **QA visivo**: risoluzione effettiva, ritaglio, immagini vuote, vignette quasi duplicate, testo che non entra, balloon
  sovrapposti; controllo d'identita dei personaggi con un modello vision locale (Qwen2.5-VL 7B via Ollama, profilo COMIC),
  mai bloccante se il modello non c'e. Integrato nel quality gate del progetto.
- **Board editor rinnovato**: gabbie in SVG con illustrazioni ritagliate, guide di rifilo e sicurezza, selettore di formato e
  gabbia con anteprime, elementi per tipo e variante, posizionamento della coda, inspector di stile, auto-lettering,
  anteprima del render con esito, QA, export di stampa e digitale, copertina.
- API: formati, impostazioni di stampa, gabbie, auto-lettering, render con esito, QA, export di stampa/digitale, copertina.

### Correzioni
- La filigrana di anteprima non finisce piu nei file finali (solo sulle anteprime).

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
