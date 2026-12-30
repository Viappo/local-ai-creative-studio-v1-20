"""Quality Control cross-media (sez. 22): controlli misurabili, non solo presenza di campi."""

from __future__ import annotations

import contextvars
import hashlib
import json
import re
from collections import Counter

from . import core, story

PASSED, WARNING, FAILED = "passed", "warning", "failed"


def add(pid, subject_type, subject_id, typ, status, details):
    i = core.uid()
    core.exec(
        "INSERT INTO quality_checks VALUES(?,?,?,?,?,?,?,?)",
        (i, pid, subject_type, subject_id, typ, status, json.dumps(details, ensure_ascii=False), core.now()),
    )
    return i


def _asset_integrity(pid, deep_limit=200 * 1024 * 1024):
    missing, corrupted = [], []
    for a in core.rows("SELECT * FROM assets WHERE project_id=? AND status='active'", (pid,)):
        try:
            f = core.resolve(a["path"])
        except Exception:  # noqa: BLE001
            missing.append(a["name"])
            continue
        if not f.exists():
            missing.append(a["name"])
            continue
        if a["size"] <= deep_limit:
            h = hashlib.sha256(f.read_bytes()).hexdigest()
            if h != a["sha256"]:
                corrupted.append(a["name"])
    status = FAILED if missing or corrupted else PASSED
    return status, {"missing": missing[:20], "corrupted": corrupted[:20]}


def _text_units(nodes, leaf):
    out = []
    for n in nodes:
        if n["type"] == leaf and n["status"] not in ("stale", "archived"):
            c = json.loads(n["content_json"] or "{}")
            out.append((n, c.get("text") or ""))
    return out


def _repetitions(texts):
    paras = Counter()
    for t in texts:
        for p in re.split(r"\n\s*\n", t):
            p = p.strip()
            if len(p) > 80:
                paras[p] += 1
    return [p[:80] + "..." for p, n in paras.items() if n > 1]


def run(pid):
    p = core.require_project(pid)
    nodes = core.nodes(pid)
    s = story.get(pid)
    checks = [
        ("project_fields", PASSED if all(p.get(k) for k in ["title", "concept"]) else FAILED, {}),
        ("story_bible", PASSED if s["bible"] else WARNING, {"present": bool(s["bible"])}),
        ("narrative_structure", PASSED if nodes else FAILED, {"nodes": len(nodes)}),
    ]
    st, det = _asset_integrity(pid)
    checks.append(("asset_integrity", st, det))
    kind = p["kind"]
    leaf = {"book": "chapter", "film": "scene", "animation": "scene", "videogame": "quest", "audio": "scene"}.get(kind)
    if leaf:
        units = _text_units(nodes, leaf)
        written = [t for _, t in units if t]
        st = PASSED if units and len(written) == len(units) else (WARNING if written else WARNING)
        checks.append(("text_completeness", st, {"written": len(written), "total": len(units)}))
        reps = _repetitions(written)
        checks.append(("text_repetition", WARNING if reps else PASSED, {"repeated_paragraphs": reps[:5]}))
        stale = sum(1 for n in nodes if n["status"] == "stale")
        checks.append(("continuity_stale_items", WARNING if stale else PASSED, {"stale": stale}))
    if kind == "book":
        from . import book

        chs = book.chapters(pid)
        m = book.meta(pid)
        no_pov = [c["number"] for c in chs if not c["pov"]]
        checks.append(
            (
                "pov_declared",
                WARNING if no_pov and m["pov_mode"] in ("multiple", "third_limited") else PASSED,
                {"chapters_without_pov": no_pov[:30]},
            )
        )
        off = [
            {"chapter": c["number"], "words": c["words"], "target": c["target_words"]}
            for c in chs
            if c["words"] and c["target_words"] and not 0.6 <= c["words"] / c["target_words"] <= 1.5
        ]
        checks.append(("chapter_length", WARNING if off else PASSED, {"out_of_range": off[:30]}))
        total = sum(c["words"] for c in chs)
        checks.append(
            (
                "book_length",
                PASSED if total >= 0.8 * (m["target_words"] or 0) else WARNING,
                {"words": total, "target": m["target_words"]},
            )
        )
        open_sub = [s["name"] for s in book.subplots(pid) if s["status"] == "open" and not s["resolution_node_id"]]
        checks.append(("unresolved_subplots", WARNING if open_sub else PASSED, {"subplots": open_sub}))
        cont = core.one(
            "SELECT COUNT(*) n FROM review_notes WHERE project_id=? AND status='open' AND category='continuita' AND priority<=10",
            (pid,),
        )["n"]
        checks.append(("continuity_high_issues", WARNING if cont else PASSED, {"open_high_severity": cont}))
        if m["isbn"] and not book.valid_isbn(m["isbn"]):
            checks.append(("isbn", FAILED, {"isbn": m["isbn"]}))
    if kind == "comic":
        panels = core.rows(
            "SELECT p.* FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=?", (pid,)
        )
        no_img = [x for x in panels if not x["asset_id"]]
        long_txt = [x for x in panels if len(x["caption"] or "") > 160]
        stale = [x for x in panels if x["status"] == "stale"]
        checks.append(
            (
                "comic_panels_images",
                PASSED if panels and not no_img else WARNING,
                {"panels": len(panels), "without_image": len(no_img)},
            )
        )
        checks.append(
            ("lettering_overflow", WARNING if long_txt else PASSED, {"captions_over_160_chars": len(long_txt)})
        )
        checks.append(("identity_stale_panels", WARNING if stale else PASSED, {"stale": len(stale)}))
        if panels:
            from . import visual_qa

            vq = visual_qa.run(pid)
            s_ = vq["summary"]
            worst = [r for r in vq["results"] if r["status"] in ("failed", "warning")][:12]
            checks.append(
                (
                    "visual_qa",
                    FAILED if s_["failed"] else WARNING if s_["warning"] else PASSED,
                    {**s_, "problemi": worst, "difetti": _failed_by_check(vq["results"])},
                )
            )
    if kind in ("film", "animation"):
        shots = core.rows("SELECT status FROM video_shots WHERE project_id=?", (pid,))
        failed = sum(1 for x in shots if x["status"] == "failed")
        checks.append(
            ("video_shots", PASSED if shots and not failed else WARNING, {"shots": len(shots), "failed": failed})
        )
    if kind == "audio" or core.one("SELECT id FROM voice_takes WHERE project_id=? LIMIT 1", (pid,)):
        tk = core.rows("SELECT qc_json,status FROM voice_takes WHERE project_id=? AND status!='stale'", (pid,))
        qcs = [json.loads(t["qc_json"] or "{}") for t in tk]
        clip = sum(1 for q in qcs if q.get("clipped_runs") or q.get("clipping_risk"))
        incoh = sum(1 for q in qcs if (q.get("consistency") or {}).get("status") == "warning")
        checks.append(("voice_takes", PASSED if tk and not clip else WARNING, {"takes": len(tk), "clipping": clip}))
        checks.append(("voice_consistency", WARNING if incoh else PASSED, {"takes_out_of_profile": incoh}))
        last = core.one(
            "SELECT * FROM audio_qc WHERE project_id=? AND subject_type='mix_session' ORDER BY created_at DESC LIMIT 1",
            (pid,),
        )
        if last:
            d = json.loads(last["details_json"] or "{}")
            checks.append(
                (
                    "audio_master_qc",
                    {"passed": PASSED, "warning": WARNING}.get(last["status"], FAILED),
                    {
                        "preset": last["preset"],
                        "problems": d.get("problems", []),
                        "warnings": d.get("warnings", []),
                        "integrated_lufs": d.get("integrated_lufs"),
                        "true_peak_dbtp": d.get("true_peak_dbtp"),
                    },
                )
            )
        elif kind == "audio":
            checks.append(("audio_master_qc", WARNING, {"motivo": "nessun mix renderizzato"}))
    if kind in ("film", "animation"):
        from . import video_qc

        last = video_qc.latest(pid)
        if last:
            d = last["details"]
            checks.append(
                (
                    "video_master_qc",
                    {"passed": PASSED, "warning": WARNING}.get(last["status"], FAILED),
                    {"preset": last["preset"], "problems": d.get("problems", []), "warnings": d.get("warnings", [])},
                )
            )
        else:
            checks.append(("video_master_qc", WARNING, {"motivo": "nessun master renderizzato"}))
        missing = core.one("SELECT COUNT(*) n FROM video_shots WHERE project_id=? AND status!='generated'", (pid,))["n"]
        if missing:
            checks.append(("video_shots_pending", WARNING, {"inquadrature_da_generare": missing}))
    if kind == "animation":
        checks.extend(animation_checks(pid))
    if kind == "music":
        tr = core.rows("SELECT qc_json FROM music_tracks WHERE project_id=? AND status='ready'", (pid,))
        clip = sum(1 for t in tr if json.loads(t["qc_json"] or "{}").get("clipping_risk"))
        checks.append(("music_tracks", PASSED if tr else WARNING, {"tracks": len(tr), "clipping_risk": clip}))
    if kind in ("film", "animation"):
        checks.extend(video_media_checks(pid))
    if kind == "videogame":
        from . import game_qa

        g = game_qa.run(pid)
        checks.extend(g["checks"] or [("game_project", WARNING, {"motivo": "progetto Godot non ancora esportato"})])
    checks.extend(cross_media_checks(pid, kind))
    for typ, status, detail in checks:
        add(pid, "project", pid, typ, status, detail)
    out = [{"type": a, "status": b, "details": c, "medium": medium(a), "label": LABELS.get(a, a)} for a, b, c in checks]
    passed = all(s != FAILED for _, s, _ in checks)
    by = {}
    for c in out:
        m = by.setdefault(c["medium"], {"medium": c["medium"], "passed": 0, "warning": 0, "failed": 0})
        m[c["status"]] = m.get(c["status"], 0) + 1
    rid = core.uid()
    core.exec(
        "INSERT INTO quality_runs VALUES(?,?,?,?,?,?)",
        (
            rid,
            pid,
            int(passed),
            json.dumps(list(by.values())),
            json.dumps(out, ensure_ascii=False, default=str),
            core.now(),
        ),
    )
    return {"passed": passed, "checks": out, "by_medium": list(by.values()), "run_id": rid, "project_id": pid}


def animation_checks(pid) -> list:
    """QC dell'animazione (sez. 19/22): model sheet approvati, stile/palette bloccati e rispettati, sfondi, lip sync."""
    from . import animation

    out = []
    chars = animation.characters(pid)
    used = {
        r["character_id"]
        for r in core.rows(
            "SELECT DISTINCT character_id FROM anim_layers WHERE project_id=? AND character_id IS NOT NULL", (pid,)
        )
    }
    no_front = [c["name"] for c in chars if c["id"] in used and not c["front_approved"]]
    stale = [f"{c['name']}: {s['kind']}/{s['item']}" for c in chars for s in c["sheets"] if s["status"] == "stale"]
    out.append(
        (
            "anim_model_sheets",
            WARNING if (no_front or stale or not chars) else PASSED,
            {"personaggi": len(chars), "senza_vista_frontale_approvata": no_front, "da_rigenerare": stale[:20]},
        )
    )
    st = animation.style(pid)
    out.append(
        (
            "anim_style_lock",
            PASSED if st["style_locked"] and st["palette_locked"] else WARNING,
            {
                "stile_bloccato": bool(st["style_locked"]),
                "palette_bloccata": bool(st["palette_locked"]),
                "colori": len(st["palette"]),
            },
        )
    )
    low = []
    if st["palette"]:
        for k in core.rows(
            "SELECT k.meta_json,s.ordinal FROM anim_keyframes k JOIN video_shots s ON s.id=k.shot_id "
            "WHERE k.project_id=?",
            (pid,),
        ):
            sc = (json.loads(k["meta_json"] or "{}").get("palette") or {}).get("score")
            if sc is not None and sc < 0.6:
                low.append({"inquadratura": k["ordinal"], "aderenza": sc})
        for b in animation.backgrounds(pid):
            sc = (b["meta"].get("palette") or {}).get("score")
            if sc is not None and sc < 0.6:
                low.append({"sfondo": b["name"], "aderenza": sc})
    out.append(("anim_palette", WARNING if low else PASSED, {"sotto_soglia": low[:20], "soglia": 0.6}))
    bgs = animation.backgrounds(pid)
    out.append(
        (
            "anim_backgrounds",
            PASSED if bgs and all(b["approved"] for b in bgs) else WARNING,
            {"sfondi": len(bgs), "approvati": sum(1 for b in bgs if b["approved"])},
        )
    )
    dialog = core.rows("SELECT id,ordinal FROM video_shots WHERE project_id=? AND dialogue!='' AND mode='anim'", (pid,))
    synced = {
        r["shot_id"]
        for r in core.rows(
            "SELECT DISTINCT shot_id FROM anim_layers WHERE project_id=? AND lipsync_json LIKE '%cues%'", (pid,)
        )
    }
    miss = [d["ordinal"] for d in dialog if d["id"] not in synced]
    out.append(("anim_lipsync", WARNING if miss else PASSED, {"battute_senza_lip_sync": miss}))
    has_animatic = core.one("SELECT id FROM deliverables WHERE project_id=? AND type='animatic'", (pid,))
    out.append(("anim_animatic", PASSED if has_animatic else WARNING, {"animatic": bool(has_animatic)}))
    return out


# ------------------------------------------------------------------------------------------- cross-media (P8)
MEDIA = [
    ("game_", "gioco"),
    ("anim_", "animazione"),
    ("video_", "video"),
    ("audio_", "audio"),
    ("voice_", "audio"),
    ("music_", "musica"),
    ("comic_", "fumetto"),
    ("lettering", "fumetto"),
    ("identity_", "fumetto"),
    ("visual_qa", "fumetto"),
    ("cross_", "cross-media"),
    ("asset_", "progetto"),
    ("project_", "progetto"),
    ("story_", "testo"),
    ("narrative_", "testo"),
    ("text_", "testo"),
    ("continuity", "testo"),
    ("pov", "testo"),
    ("chapter", "testo"),
    ("book_", "testo"),
    ("unresolved", "testo"),
    ("isbn", "testo"),
]
q_pid: contextvars.ContextVar = contextvars.ContextVar("q_pid", default=None)


def _comfy_down() -> bool:
    try:
        from . import providers

        return not providers.comfyui().health().get("ok")
    except Exception:  # noqa: BLE001
        return True


DEFECT_IT = {
    "resolution": "vignette troppo piccole per la stampa",
    "flat_image": "vignette vuote o tutte di un colore",
    "lettering_overflow": "testi che non entrano nel balloon",
}


def _failed_by_check(results) -> dict:
    out: dict[str, list] = {}
    for r in results:
        if r["status"] != "failed":
            continue
        dt = r.get("details") or {}
        where = f"tav. {dt.get('tavola')}" + (f" vign. {dt['vignetta']}" if dt.get("vignetta") else "")
        if where not in out.setdefault(r["check"], []):
            out[r["check"]].append(where)
    return out


def _explain(c: dict, checks: list) -> str:
    d = c.get("details") or {}
    t = c["type"]
    if t == "visual_qa":
        no_img = next((x["details"].get("without_image", 0) for x in checks if x["type"] == "comic_panels_images"), 0)
        parts = []
        if no_img:
            parts.append(f"{no_img} vignette non ancora disegnate")
            if _comfy_down():
                parts.append("ComfyUI non e attivo: avvialo (Sistema > Motori), poi premi GENERA FUMETTO BATCH")
            else:
                from . import comic_batch

                prob = comic_batch.drawing_problem(q_pid.get()) if q_pid.get() else None
                if prob and prob["error"]:
                    parts.append(f"ComfyUI ha dato errore: {prob['error'][:200]} (dettagli in GENERA FUMETTO BATCH)")
                else:
                    parts.append("premi GENERA FUMETTO BATCH per disegnarle")
        by = {k: v for k, v in (d.get("difetti") or {}).items() if k != "missing_art"}
        if by:  # 1.49: quali difetti e dove, invece di "6 vignette con difetti"
            parts.append("; ".join(f"{DEFECT_IT.get(k, k)}: {', '.join(v[:6])}{'...' if len(v) > 6 else ''}"
                                   for k, v in by.items())
                         + ". Premi RIPARA VIGNETTE: ingrandisce le vignette piccole, ridisegna quelle vuote e "
                         "allarga i balloon; quello che resta si corregge in EDITOR TAVOLE")
        else:
            other = (d.get("failed") or 0) - no_img
            if other > 0:
                parts.append(f"{other} vignette con difetti: premi RIPARA VIGNETTE (le ingrandisce o le ridisegna) "
                             "oppure aprile in EDITOR TAVOLE")
        return "; ".join(parts) or "vignette con difetti: dettagli in QUALITY CHECK"
    if t == "asset_integrity":
        out = []
        if d.get("missing"):
            out.append("file mancanti (" + ", ".join(d["missing"][:3]) + "): ricollega il disco o rigenerali")
        if d.get("corrupted"):
            out.append("file alterati (" + ", ".join(d["corrupted"][:3]) + "): rigenerali o ripristina un backup")
        return "; ".join(out)
    if t == "narrative_structure":
        return "il progetto non ha ancora capitoli o tavole: premi PIANIFICA PRODUZIONE o SCRIVI CON IA LOCALE"
    if t == "project_fields":
        return "mancano il titolo o la descrizione del progetto"
    if t == "isbn":
        return f"l'ISBN {d.get('isbn')} non e valido"
    probs = d.get("problems") or d.get("motivo")
    if probs:
        return probs if isinstance(probs, str) else "; ".join(str(x) for x in probs[:3])
    return "dettagli in QUALITY CHECK"


def blocking_message(q: dict) -> str:
    """Messaggio per chi usa lo Studio: cosa blocca la consegna e come risolverlo."""
    q_pid.set(q.get("project_id"))
    bad = [c for c in q["checks"] if c["status"] == FAILED]
    lines = ["La consegna e bloccata dal controllo qualita. Da sistemare:"]
    lines += [f"- {c['label']}: {_explain(c, q['checks'])}" for c in bad]
    return "\n".join(lines)


LABELS = {
    "project_fields": "Dati del progetto",
    "story_bible": "Story Bible",
    "narrative_structure": "Struttura narrativa",
    "asset_integrity": "Integrita dei file (SHA-256)",
    "text_completeness": "Testi scritti",
    "text_repetition": "Ripetizioni",
    "continuity_stale_items": "Testi da rivedere",
    "pov_declared": "Punto di vista",
    "chapter_length": "Lunghezza dei capitoli",
    "book_length": "Lunghezza del libro",
    "unresolved_subplots": "Sottotrame irrisolte",
    "continuity_high_issues": "Continuita (problemi gravi)",
    "isbn": "ISBN",
    "comic_panels_images": "Vignette disegnate",
    "lettering_overflow": "Testo fuori dai balloon",
    "identity_stale_panels": "Vignette con identita da aggiornare",
    "visual_qa": "QA visivo del fumetto",
    "video_shots": "Riprese",
    "video_master_qc": "QC del master video",
    "video_shots_pending": "Inquadrature da generare",
    "video_missing_clips": "Clip mancanti in timeline",
    "voice_takes": "Take vocali",
    "voice_consistency": "Coerenza delle voci",
    "audio_master_qc": "QC del master audio",
    "music_tracks": "Brani",
    "anim_model_sheets": "Model sheet",
    "anim_style_lock": "Stile e palette bloccati",
    "anim_palette": "Aderenza alla palette",
    "anim_backgrounds": "Sfondi",
    "anim_lipsync": "Lip sync delle battute",
    "anim_animatic": "Animatic",
    "game_project": "Progetto Godot",
    "game_missing_resources": "Risorse mancanti",
    "game_scene_load": "Caricamento scene",
    "game_navigation": "Navigazione della storia",
    "game_save_load": "Salvataggio e caricamento",
    "game_runtime": "Errori a runtime",
    "game_runtime_input": "Prova in Godot: comandi, dialoghi, salvataggio",
    "game_collision": "Collisioni (entita nei muri, partenza)",
    "game_level_navigation": "Raggiungibilita dei livelli e risolvibilita dei puzzle",
    "game_dialogues": "Alberi di dialogo",
    "game_quests": "Missioni completabili",
    "game_input": "Comandi",
    "cross_dependencies": "Elementi da aggiornare (dipendenze)",
    "cross_characters_screenplay": "Personaggi della sceneggiatura nella Story Bible",
    "cross_voice_casting": "Personaggi parlanti con voce assegnata",
    "cross_visual_identity": "Personaggi in immagini con identita approvata",
    "cross_duration": "Durata: sceneggiatura e inquadrature",
}


def medium(check_type: str) -> str:
    for prefix, m in MEDIA:
        if check_type.startswith(prefix):
            return m
    return "progetto"


def video_media_checks(pid) -> list:
    """Clip mancanti (sez. 22): clip in timeline senza file e riprese generate il cui file non esiste piu."""
    missing = []
    for c in core.rows(
        "SELECT c.id,c.track,c.ordinal,a.path,a.status,a.name FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "LEFT JOIN assets a ON a.id=c.asset_id WHERE t.project_id=?",
        (pid,),
    ):
        ok = c["path"] and c["status"] == "active"
        if ok:
            try:
                ok = core.resolve(c["path"]).exists()
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            missing.append(f"{c['track']} #{c['ordinal']} {c['name'] or '(asset eliminato)'}")
    for s in core.rows(
        "SELECT s.ordinal,a.path FROM video_shots s LEFT JOIN assets a ON a.id=s.asset_id WHERE "
        "s.project_id=? AND s.status='generated'",
        (pid,),
    ):
        if not s["path"] or not core.resolve(s["path"]).exists():
            missing.append(f"inquadratura {s['ordinal']}")
    return [
        (
            "video_missing_clips",
            FAILED if missing else PASSED,
            {"metric": "clip mancanti", "value": len(missing), "threshold": 0, "clip": missing[:20]},
        )
    ]


def _screenplay_cues(pid) -> set:
    names = set()
    for s in core.rows("SELECT elements_json FROM screenplay_scenes WHERE project_id=?", (pid,)):
        for e in json.loads(s["elements_json"] or "[]"):
            if e.get("type") == "character":
                n = re.sub(r"\(.*?\)", "", e.get("text", "")).strip().upper()
                if n:
                    names.add(n)
    return names


def cross_media_checks(pid, kind) -> list:
    from . import dependencies

    out = []
    stale = dependencies.stale_items(pid)
    by = Counter(i["medium"] for i in stale)
    regen = sum(1 for i in stale if i["regenerable"])
    out.append(
        (
            "cross_dependencies",
            WARNING if stale else PASSED,
            {
                "metric": "elementi da aggiornare",
                "value": len(stale),
                "threshold": 0,
                "per_mezzo": dict(by),
                "rigenerabili": regen,
                "da_rivedere": len(stale) - regen,
            },
        )
    )
    chars = core.rows("SELECT id,name FROM story_characters WHERE project_id=?", (pid,))
    known = {c["name"].upper() for c in chars}
    cues = _screenplay_cues(pid)
    if cues:
        unknown = sorted(c for c in cues if c not in known and not any(c.startswith(k) for k in known))
        out.append(
            (
                "cross_characters_screenplay",
                WARNING if unknown else PASSED,
                {
                    "metric": "personaggi non in Story Bible",
                    "value": len(unknown),
                    "threshold": 0,
                    "personaggi": unknown[:20],
                },
            )
        )
    voiced = {
        r["character_id"]
        for r in core.rows("SELECT character_id FROM voices WHERE project_id=? AND character_id IS NOT NULL", (pid,))
    }
    if kind in ("audio", "film", "animation") and cues and (voiced or kind == "audio"):
        speaking = [c for c in chars if c["name"].upper() in cues]
        mute = [c["name"] for c in speaking if c["id"] not in voiced]
        out.append(
            (
                "cross_voice_casting",
                WARNING if mute else PASSED,
                {"metric": "personaggi parlanti senza voce", "value": len(mute), "threshold": 0, "personaggi": mute},
            )
        )
    pictured = {
        r["source_id"]
        for r in core.rows(
            "SELECT DISTINCT source_id FROM dependencies WHERE project_id=? AND source_type='character' AND target_type IN "
            "('comic_panel','video_shot','storyboard_frame','anim_sheet')",
            (pid,),
        )
    }
    if pictured:
        approved = {
            r["character_id"]
            for r in core.rows(
                "SELECT character_id FROM visual_identities WHERE project_id=? AND approved=1 AND character_id IS NOT NULL",
                (pid,),
            )
        }
        approved |= {
            r["character_id"]
            for r in core.rows(
                "SELECT character_id FROM anim_sheets WHERE project_id=? AND kind='view' AND item='front' AND approved=1",
                (pid,),
            )
        }
        no_id = [c["name"] for c in chars if c["id"] in pictured and c["id"] not in approved]
        out.append(
            (
                "cross_visual_identity",
                WARNING if no_id else PASSED,
                {
                    "metric": "personaggi disegnati senza identita approvata",
                    "value": len(no_id),
                    "threshold": 0,
                    "personaggi": no_id,
                },
            )
        )
    if kind in ("film", "animation"):
        from . import screenplay

        est = (
            screenplay.page_estimate(pid)
            if core.one("SELECT 1 FROM screenplay_scenes WHERE project_id=?", (pid,))
            else None
        )
        shots = core.one("SELECT COALESCE(SUM(duration_s),0) d, COUNT(*) n FROM video_shots WHERE project_id=?", (pid,))
        if est and est["minutes"] and shots["n"]:
            ratio = shots["d"] / 60 / est["minutes"]
            out.append(
                (
                    "cross_duration",
                    PASSED if 0.5 <= ratio <= 2 else WARNING,
                    {
                        "metric": "rapporto durata inquadrature / stima sceneggiatura",
                        "value": round(ratio, 2),
                        "threshold": "0,5 - 2",
                        "minuti_sceneggiatura": est["minutes"],
                        "minuti_inquadrature": round(shots["d"] / 60, 2),
                    },
                )
            )
    return out


def history(pid, limit=30) -> list[dict]:
    out = core.rows(
        "SELECT id,passed,summary_json,created_at FROM quality_runs WHERE project_id=? ORDER BY created_at DESC "
        "LIMIT ?",
        (pid, limit),
    )
    for r in out:
        r["by_medium"] = json.loads(r.pop("summary_json") or "[]")
        r["passed"] = bool(r["passed"])
    return out


def last_run(pid) -> dict | None:
    r = core.one("SELECT * FROM quality_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,))
    if r:
        r["checks"] = json.loads(r.pop("checks_json") or "[]")
        r["by_medium"] = json.loads(r.pop("summary_json") or "[]")
        r["passed"] = bool(r["passed"])
    return r


def report_pdf(pid) -> dict:
    """Rapporto QC in PDF: esito per mezzo, ogni controllo con metrica e soglia, elementi da aggiornare."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from . import dependencies, exporters, typeset

    r = last_run(pid) or {**run(pid), "created_at": core.now()}
    p = core.project(pid)
    typeset.register_fonts()
    out = exporters._out(pid) / f"{exporters.safe(p['title'])}_rapporto_QC.pdf"
    st = ParagraphStyle("b", fontName="Montserrat", fontSize=8.5, leading=11)
    h = ParagraphStyle("h", fontName="Montserrat-Bold", fontSize=15, leading=19, spaceAfter=4)
    h2 = ParagraphStyle("h2", fontName="Montserrat-Bold", fontSize=11, leading=14, spaceBefore=8, spaceAfter=3)
    col = {
        "passed": colors.HexColor("#1e7a46"),
        "warning": colors.HexColor("#a6740a"),
        "failed": colors.HexColor("#b3261e"),
    }
    lab = {"passed": "OK", "warning": "DA VEDERE", "failed": "BLOCCANTE"}
    story_ = [
        Paragraph(f"Rapporto di controllo qualita - {_x(p['title'])}", h),
        Paragraph(
            f"{r['created_at'][:16].replace('T', ' ')} - esito: "
            f"{'superato' if r['passed'] else 'non superato (ci sono controlli bloccanti)'}",
            st,
        ),
    ]
    groups = {}
    for c in r["checks"]:
        groups.setdefault(c["medium"], []).append(c)
    for m, cs in groups.items():
        story_.append(Paragraph(m.capitalize(), h2))
        rows = [[Paragraph("<b>Controllo</b>", st), Paragraph("<b>Esito</b>", st), Paragraph("<b>Misura</b>", st)]]
        styles = []
        for i, c in enumerate(cs, 1):
            d = c["details"] or {}
            meas = (
                f"{d.get('metric')}: {d.get('value')} (soglia {d.get('threshold')})"
                if "metric" in d
                else "; ".join(f"{k}: {v}" for k, v in d.items() if not isinstance(v, (list, dict)))[:160]
            )
            rows.append(
                [
                    Paragraph(_x(c["label"]), st),
                    Paragraph(lab.get(c["status"], c["status"]), st),
                    Paragraph(_x(meas), st),
                ]
            )
            styles.append(("TEXTCOLOR", (1, i), (1, i), col.get(c["status"], colors.black)))
        t = Table(rows, colWidths=[62 * mm, 24 * mm, 94 * mm], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#c9ced6")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f5")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    *styles,
                ]
            )
        )
        story_.append(t)
    stale = dependencies.stale_items(pid)
    if stale:
        story_.append(Paragraph(f"Elementi da aggiornare ({len(stale)})", h2))
        for it in stale[:80]:
            why = it["reasons"][0]["reason"] if it["reasons"] else ""
            story_.append(
                Paragraph(f"- {_x(it['type_label'])}: {_x(it['label'])}" + (f" - {_x(why)}" if why else ""), st)
            )
    story_.append(Spacer(1, 6))
    SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Rapporto QC",
    ).build(story_)
    return exporters.register(
        pid,
        "qc_report",
        "Rapporto di controllo qualita",
        out,
        {"run_id": r.get("id") or r.get("run_id"), "passed": r["passed"]},
        sources=[],
    )


def _x(s):
    import html

    return html.escape(str(s or ""))
