"""Quality Control cross-media (sez. 22): controlli misurabili, non solo presenza di campi."""

from __future__ import annotations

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
                    {**s_, "problemi": worst},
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
    for typ, status, detail in checks:
        add(pid, "project", pid, typ, status, detail)
    return {
        "passed": all(s != FAILED for _, s, _ in checks),
        "checks": [{"type": a, "status": b, "details": c} for a, b, c in checks],
    }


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
