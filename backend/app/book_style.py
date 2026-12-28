"""Stile da romanzo commerciale scorrevole: regole per il modello, controllo misurabile della prosa e pulizia.

Il riferimento sono i romanzi che si leggono d'un fiato (thriller, avventura, fantasy d'azione): capitoli brevi,
scene che entrano nel vivo, dialoghi che fanno avanzare la storia, dettagli concreti, un gancio alla fine di ogni
capitolo. Non si imita nessun autore: si applicano le tecniche del mestiere.

Il controllo (check) non usa il modello: conta frasi fatte, spiegoni, frasi e paragrafi troppo lunghi, ripetizioni,
assenza di dialogo. Serve a decidere se una scena va ripassata e a dire al modello che cosa correggere.
"""

from __future__ import annotations

import re

RULES = """REGOLE DI STILE (romanzo commerciale che si legge d'un fiato):
- Entra nella scena nel momento in cui succede qualcosa: niente preamboli, niente descrizioni del tempo atmosferico in apertura.
- Mostra, non spiegare: emozioni attraverso gesti, azioni, battute e dettagli fisici; mai frasi come "si sentiva triste".
- Dialoghi frequenti, brevi e naturali, ognuno con un sottotesto o un'informazione nuova; niente dialoghi di cortesia.
  Se il personaggio e solo, fallo interagire con qualcuno (telefono, messaggio, una persona che arriva) appena la
  scena lo permette.
- Non ripetere frasi, immagini o gesti gia usati (lo stesso gesto due volte in una pagina stanca il lettore).
- Frasi di lunghezza varia, in media 12-20 parole: frasi distese che scorrono, con qualche frase breve solo per un
  colpo d'effetto; paragrafi di 2-5 frasi. Mai una serie di frasi da poche parole ("Si alzo. Un passo. Due. Tre.").
- Dettagli concreti e precisi (oggetti, luoghi, rumori, odori, procedure), mai generici: ancora ogni scena a un luogo
  preciso con almeno due sensi oltre la vista.
- Ogni personaggio parla con la sua voce (lessico, ritmo, modi di dire): si capisce chi parla anche senza il nome.
- Alterna azione, dialogo e brevi momenti interiori che mostrano che cosa rischia il personaggio: la posta in gioco
  personale rende ricca la storia, non le descrizioni lunghe.
- Ogni scena cambia qualcosa: una scoperta, una scelta, un pericolo che cresce. Il lettore deve voler sapere che cosa succede dopo.
- Dosa le informazioni: rivela meno di quanto il lettore vorrebbe, semina indizi, lascia domande aperte.
- Niente riassunti di eventi che si possono mostrare, niente morale finale, niente frasi solenni o poetiche fuori luogo.
- Evita le frasi fatte (brivido lungo la schiena, cuore che batte all'impazzata, silenzio assordante, il tempo si fermo).
- Niente catene di frasi da una o due parole ("Un documento. Un segreto. Una verita.") e la formula "non era X, ma Y"
  al massimo una volta per scena.
- Lessico ricco ma semplice: la lettura deve scorrere senza inciampi."""

HOOK_RULE = (
    "Chiudi il capitolo con un gancio che costringa a girare pagina: una rivelazione, una minaccia, una domanda senza "
    "risposta o una decisione rischiosa. Non risolvere la tensione e non riassumere."
)

ARCH_RULES = (
    "Costruisci una trama da romanzo commerciale che non si riesce a posare: una domanda centrale forte posta subito, "
    "una posta in gioco chiara e personale, una scadenza o un pericolo che si avvicina, capitoli brevi che alternano i "
    "punti di vista, un colpo di scena a meta libro che cambia il senso di quanto letto, una crisi prima del finale e un "
    "finale che risolve la domanda centrale in modo sorprendente ma inevitabile. Ogni capitolo ha un gancio finale e "
    "rivela qualcosa di nuovo. Semina indizi che tornano piu avanti. Niente capitoli di sola transizione. "
    "Il mistero centrale si risolve solo nel finale."
)

# 1.44: in prova vera qwen3:8b ripeteva la stessa frase in descrizione, motivazione, stato iniziale e arco e la
# scaletta di 3 capitoli superava i 5.000 token. Campi brevi = scaletta in minuti invece che in mezz'ora.
CONCISE = (
    "SCRIVI CONCISO: ogni campo e una sola frase breve e precisa (massimo 25 parole), senza ripetere in un campo "
    "quello che hai gia scritto in un altro; da 3 a 5 personaggi principali, da 2 a 4 sottotrame, ogni beat una frase."
)

CLICHES = (
    "brivido lungo la schiena",
    "brivido le percorse",
    "brivido gli percorse",
    "all'impazzata",
    "silenzio assordante",
    "il tempo si fosse fermato",
    "il tempo sembrava fermarsi",
    "il tempo si fermo",
    "trattenne il respiro",
    "tratteneva il respiro",
    "un misto di",
    "non poteva fare a meno di",
    "niente sarebbe stato piu come prima",
    "nulla sarebbe stato piu come prima",
    "era solo l'inizio",
    "era appena cominciata",
    "era appena iniziata",
    "occhi pieni di determinazione",
    "sguardo determinato",
    "sorriso enigmatico",
    "nell'aria si respirava",
    "si poteva tagliare con un coltello",
    "come un fulmine a ciel sereno",
    "il destino aveva",
    "un nodo alla gola",
    "il sangue gli si gelo",
    "il sangue le si gelo",
    "gelo nelle vene",
    "con il cuore in gola",
    "in un batter d'occhio",
)

TELLING = re.compile(
    r"\b(si sentiva|si sentì|si senti|provava una|provò una|provo una|sentiva una profonda|sentì una profonda|"
    r"una sensazione di|un senso di|era (molto )?(triste|felice|arrabbiat[oa]|spaventat[oa]|preoccupat[oa]|nervos[oa]))\b",
    re.I,
)

META_LINE = re.compile(
    r"^\s*(\*\*|#+|scena\s+\d+|capitolo\s+\d+|fine( del capitolo| della scena)?\.?$|ecco (la|il) |certo[,!]|nota:|---+$|\*\s*\*\s*\*\s*$)",
    re.I,
)

STOP = set(
    "che non per una con del della dei delle gli le lo la il un uno di da in su tra fra era aveva sono come piu ma "
    "anche poi gia ancora suo sua suoi sue lui lei loro questo questa quello quella cosa solo quando dove mentre "
    "verso dopo prima sotto sopra dentro fuori cosi molto tutto tutti nel nella nei negli sul sulla alla allo al ai "
    "agli dal dalla col sui mai sempre ogni stato stata essere fare detto disse occhi mano mani voce".split()
)


def _norm(s: str) -> str:
    return (
        s.lower()
        .replace("à", "a")
        .replace("è", "e")
        .replace("é", "e")
        .replace("ì", "i")
        .replace("ò", "o")
        .replace("ù", "u")
        .replace("’", "'")
    )


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?…])\s+", re.sub(r"\s+", " ", text or "")) if len(s.split()) > 1]


def clean(text: str, previous: str = "") -> str:
    """Toglie quello che un modello aggiunge alla prosa: titoli, "Ecco la scena", separatori, paragrafi ripetuti.
    Con 'previous' (le scene gia scritte) toglie anche le frasi ricopiate: in prova vera qwen3:8b ripeteva in una
    scena una frase intera della scena prima ("Il cuore le batteva forte, ma non per la paura.")."""
    # 1.45: soglia a 4 parole e controllo anche dentro la stessa scena: nella prova vera del 27 dicembre "Non aveva
    # tempo per parlare. Solo per muoversi." tornava tre volte nello stesso capitolo
    old = {_norm(x).strip() for x in sentences(previous) if len(x.split()) >= 4}
    prev_s = sentences(previous)
    pairs = {_norm(a + " " + b).strip() for a, b in zip(prev_s, prev_s[1:]) if len(b.split()) < 4}
    out, seen = [], set()
    for p in paragraphs(text):
        lines = [ln for ln in p.splitlines() if not META_LINE.match(ln)]
        p = " ".join(ln.strip() for ln in lines).strip()
        p = re.sub(r"\*\*(.+?)\*\*", r"\1", p)
        p = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", p)
        kept = []
        for x in re.split(r"(?<=[.!?…»])\s+", p):
            k = _norm(x).strip()
            if len(x.split()) >= 4:
                if k in old:
                    continue
                old.add(k)
            elif kept:  # frasi brevi: si toglie la coppia gia vista ("Era sempre li. Un passo." ripetuto)
                pair = _norm(kept[-1] + " " + x).strip()
                if len(pair.split()) >= 4 and pair in pairs:
                    continue
                pairs.add(pair)
            kept.append(x)
        p = " ".join(kept).strip()
        if not p:
            continue
        key = _norm(p)
        if key in seen:  # il modello a volte riscrive lo stesso paragrafo due volte
            continue
        seen.add(key)
        out.append(p)
    return "\n\n".join(out)


def check(text: str) -> dict:
    """Misure della prosa e problemi da correggere (in italiano, da passare al modello)."""
    t = _norm(text)
    paras = paragraphs(text)
    sents = sentences(text)
    nwords = max(1, len(text.split()))
    cliches = sorted({c for c in CLICHES if _norm(c) in t})
    telling = sorted({m.group(0).lower() for m in TELLING.finditer(text)})
    avg_sentence = round(sum(len(s.split()) for s in sents) / max(1, len(sents)), 1)
    long_paras = sum(1 for p in paras if len(p.split()) > 130)
    dialogue = sum(1 for p in paras if re.search(r"[«»“”\"]|^\s*[—–-]\s", p))
    dialogue_ratio = round(dialogue / max(1, len(paras)), 2)
    # parole di contenuto ripetute troppo spesso (oltre 5 volte ogni 1000 parole, minimo 4 in una scena breve;
    # in prova vera "si inginocchio" tornava 6 volte in 500 parole)
    counts: dict[str, int] = {}
    for w in re.findall(r"[a-zà-ù']{5,}", t):
        if w not in STOP:
            counts[w] = counts.get(w, 0) + 1
    limit = max(4, int(5 * nwords / 1000))
    repeated = sorted((w for w, n in counts.items() if n > limit), key=lambda w: -counts[w])[:5]
    starts = [s.split()[0].lower() for s in sents]
    same_start = sum(1 for i in range(2, len(starts)) if starts[i] == starts[i - 1] == starts[i - 2])
    # 1.45: in prova vera qwen3:8b scriveva "Un documento. Un segreto. Una verita." e "Non era X, ma Y" di continuo:
    # un tic che rende la prosa a singhiozzo, non scorrevole
    fragments = sum(1 for i in range(2, len(sents)) if all(len(sents[j].split()) <= 3 for j in (i - 2, i - 1, i)))
    not_but = len(re.findall(r"\bnon (?:era|e|erano|aveva|fu)\b[^.!?]{1,60}?,\s*ma\b", t))
    problems = []
    if cliches:
        problems.append("togli le frasi fatte: " + "; ".join(cliches[:6]))
    if len(telling) >= 2:
        problems.append("mostra le emozioni con gesti e battute invece di nominarle: " + "; ".join(telling[:5]))
    # le battute di dialogo sono brevi per natura: si misura la narrazione, su scene di una certa lunghezza
    narr = [x for p in paras if not re.search(r"[«»“”\"]|^\s*[—–-]\s", p) for x in sentences(p)]
    narr_avg = round(sum(len(x.split()) for x in narr) / max(1, len(narr)), 1)
    choppy = nwords > 150 and len(narr) >= 6 and narr_avg < 9
    if choppy:
        problems.append(f"frasi troppo corte e spezzate (in media {narr_avg} parole): uniscile in frasi complete di "
                        "12-20 parole, con subordinate e congiunzioni, perche la lettura scorra")
    if avg_sentence > 24:
        problems.append(f"frasi troppo lunghe (in media {avg_sentence} parole): spezzale")
    if long_paras:
        problems.append(f"{long_paras} paragrafi troppo lunghi: dividili")
    if nwords > 400 and dialogue_ratio < 0.12:
        problems.append("quasi nessun dialogo: fai parlare i personaggi")
    if repeated:
        problems.append("parole ripetute troppe volte: " + ", ".join(repeated))
    if same_start >= 2:
        problems.append("troppe frasi di fila che iniziano allo stesso modo")
    if fragments >= 3:
        problems.append("troppe frasi di una-tre parole di fila: uniscile in frasi complete e scorrevoli")
    if not_but >= 3:
        problems.append(f"la formula 'non era..., ma...' torna {not_but} volte: usala al massimo una volta")
    score = max(0, 100 - 12 * len(cliches) - 4 * len(telling) - 8 * long_paras - 6 * len(repeated) - 5 * same_start
                - 4 * max(0, fragments - 2) - 5 * max(0, not_but - 2)
                - (15 if nwords > 400 and dialogue_ratio < 0.12 else 0) - max(0, int((avg_sentence - 20) * 2)) - (max(0, int((9 - narr_avg) * 5)) if choppy else 0))
    return {
        "score": score,
        "problems": problems,
        "cliches": cliches,
        "telling": telling,
        "avg_sentence_words": avg_sentence,
        "long_paragraphs": long_paras,
        "dialogue_ratio": dialogue_ratio,
        "repeated_words": repeated,
        "words": nwords,
    }


def needs_revision(report: dict) -> bool:
    return bool(report["cliches"]) or len(report["problems"]) >= 2


def scenes(beats: list[str], target: int) -> list[tuple[str, int]]:
    """Un beat = una scena; la lunghezza del capitolo si divide fra le scene (almeno 350 parole l'una)."""
    beats = [b for b in (beats or []) if str(b).strip()]
    if not beats:
        return []
    if len(beats) > 1 and target / len(beats) < 350:
        k = max(1, target // 350)
        size = -(-len(beats) // k)  # beat vicini nella stessa scena, nell'ordine della scaletta
        groups = [beats[i : i + size] for i in range(0, len(beats), size)]
        beats = ["; ".join(g) for g in groups if g]
    per = max(350, int(target / len(beats)))
    return [(b, per) for b in beats]
