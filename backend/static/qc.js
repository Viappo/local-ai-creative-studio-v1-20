// Dipendenze e QC (P8): elementi da aggiornare con il motivo, rigenerazione mirata, analisi d'impatto,
// grafo e storico delle invalidazioni, QC cross-media per mezzo con metriche, storico e rapporto PDF.
const qs = new URLSearchParams(location.search),
  pid = qs.get("project"),
  q = (s) => document.querySelector(s);
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
const P = (u) => `/api/projects/${pid}${u}`;
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const post = (u, body) => api(P(u), body === undefined ? { method: "POST" } : json("POST", body));
const say = (el, html) => q(el) && (q(el).innerHTML = html);
const busy = (el, m) => say(el, `<p class="muted">${esc(m)}</p>`);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const ST = { passed: ["ok-pill", "ok"], warning: ["warn-pill", "da vedere"], failed: ["bad-pill", "bloccante"], missing: ["", "non eseguito"] };
const pill = (s) => `<span class="pill ${(ST[s] || ["", s])[0]}">${esc((ST[s] || ["", s])[1])}</span>`;
const MEDIA = { testo: "Testo", fumetto: "Fumetto", audio: "Audio", musica: "Musica", video: "Video", animazione: "Animazione", gioco: "Gioco", libro: "Libro", export: "Export", "cross-media": "Cross-media", progetto: "Progetto" };
const ASP = { visual: "visivo", text: "testo", audio: "audio", any: "tutto" };
let S = { stale: [], story: null, voices: [] };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?project=${encodeURIComponent(pid)}&tab=${t}`);
  ({ stale: loadStale, impact: loadImpact, graph: loadGraph, qc: loadQC })[t]?.();
}
async function init() {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Dipendenze e QC · " + p.project.title;
  tab(qs.get("tab") || "stale");
}

// ================================================================== da aggiornare
const loadStale = guard(async () => {
  S.stale = await api(P("/stale"));
  let regen = S.stale.filter((i) => i.regenerable).length;
  say("#scount", `${S.stale.length} elementi · ${regen} rigenerabili · ${S.stale.length - regen} da rivedere`);
  let groups = {};
  S.stale.forEach((i) => (groups[i.type_label] = groups[i.type_label] || []).push(i));
  q("#slist").innerHTML =
    Object.entries(groups)
      .map(([label, items]) => `<div class="card"><div class="ehead"><h3>${esc(label)}</h3><span class="pill">${esc(MEDIA[items[0].medium] || items[0].medium)}</span>
        <span class="muted">${items.length}</span><span class="grow"></span><label class="chk"><input type="checkbox" onchange="selAll(this,'${esc(items[0].type)}')" /> tutti</label></div>
        <table class="t">${items
          .map((i) => `<tr><td class="cb"><input type="checkbox" class="sel" data-type="${esc(i.type)}" data-id="${esc(i.id)}" data-regen="${i.regenerable ? 1 : 0}" /></td>
            <td><b>${esc(i.label)}</b></td>
            <td class="muted">${i.reasons.length ? esc(i.reasons[0].reason) + ` <small>(${esc(i.reasons[0].at.slice(0, 16).replace("T", " "))})</small>` + (i.reasons.length > 1 ? ` <small>+${i.reasons.length - 1}</small>` : "") : "—"}</td>
            <td>${i.regenerable ? '<span class="pill">si rigenera</span>' : '<span class="pill warn-pill">da rivedere</span>'}</td></tr>`)
          .join("")}</table></div>`)
      .join("") || "<div class='card'><p class='ok'>Tutto aggiornato: nessun elemento dipende da modifiche non ancora recepite.</p></div>";
}, "#sout");
function selAll(cb, type) {
  document.querySelectorAll(`.sel[data-type="${CSS.escape(type)}"]`).forEach((x) => (x.checked = cb.checked));
}
const selected = () => [...document.querySelectorAll(".sel:checked")].map((x) => ({ type: x.dataset.type, id: x.dataset.id, regen: x.dataset.regen === "1" }));
const regen = guard(async (onlySel) => {
  let body = { limit: 50 };
  if (onlySel) {
    let s = selected().filter((x) => x.regen);
    if (!s.length) throw Error("Seleziona almeno un elemento rigenerabile");
    body.ids = s.map((x) => x.id);
  }
  busy("#sout", "Rigenerazione in corso, nell'ordine delle dipendenze...");
  let r = await post("/regenerate-stale", body);
  say("#sout", `<p class="ok">Rigenerati: ${esc(r.regenerated.length)} · ancora da fare: ${esc(r.remaining)}</p>` + (r.errors.length ? `<p class="bad">${r.errors.map((e) => esc(e.label + ": " + e.error)).join("<br>")}</p>` : ""));
  await loadStale();
}, "#sout");
const resolveSel = guard(async () => {
  let s = selected();
  if (!s.length) throw Error("Seleziona gli elementi rivisti");
  for (let x of s) await post(`/stale/${encodeURIComponent(x.type)}/${encodeURIComponent(x.id)}/resolve`);
  say("#sout", `<p class="ok">${s.length} elementi confermati.</p>`);
  await loadStale();
}, "#sout");

// ================================================================== impatto
const loadImpact = guard(async () => {
  [S.story, S.voices] = await Promise.all([api(P("/story-bible")), api(P("/voices")).catch(() => [])]);
  fillSources();
}, "#iout");
function fillSources() {
  let t = q("#itype").value,
    list = t === "character" ? S.story.characters : t === "location" ? S.story.locations : S.voices;
  q("#isrc").innerHTML = (list || []).map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("") || "<option value=''>nessuno</option>";
}
const analyze = guard(async () => {
  let id = q("#isrc").value;
  if (!id) throw Error("Niente da analizzare");
  let aspects = [...document.querySelectorAll(".aspects input:checked")].map((x) => x.value);
  let r = await post("/impact", { source_type: q("#itype").value, source_ids: [id], aspects: aspects.length ? aspects : null });
  q("#iout").innerHTML = `<p><b>${esc(r.items.length)}</b> elementi diventerebbero da aggiornare · <b>${esc(r.untouched)}</b> elementi derivati non verrebbero toccati.</p>
    <div class="mgrid">${r.by_type.map((b) => `<div class="mcard"><b>${esc(b.count)}</b><span>${esc(b.label)}</span><small class="muted">${esc(b.regenerate)} da rigenerare</small></div>`).join("")}</div>
    <table class="t">${r.items.map((i) => `<tr><td>${esc(i.type_label)}</td><td><b>${esc(i.label)}</b></td><td class="muted">${i.depth > 1 ? "tramite " + esc(i.via.label) : "diretto"}</td><td><span class="pill">${esc(ASP[i.aspect] || i.aspect)}</span></td></tr>`).join("")}</table>`;
}, "#iout");

// ================================================================== grafo e storico
const loadGraph = guard(async () => {
  let s = await api(P("/dependencies/summary"));
  drawGraph(s);
  q("#gtable").innerHTML = s.edges.length
    ? `<table class="t"><tr><th>Da</th><th>A</th><th>Aspetto</th><th>Regola</th><th>Legami</th></tr>${s.edges
        .map((e) => `<tr><td>${esc(lbl(s, e.source_type))}</td><td>${esc(lbl(s, e.target_type))}</td><td>${esc(ASP[e.aspect] || e.aspect)}</td><td>${e.rule === "review" ? "da rivedere" : "rigenera"}</td><td>${esc(e.n)}</td></tr>`)
        .join("")}</table>`
    : "<p class='muted'>Nessuna dipendenza registrata: si creano generando vignette, riprese, take ed export.</p>";
  q("#events").innerHTML =
    s.events.map((e) => `<div class="ev"><small class="muted">${esc(e.created_at.slice(0, 16).replace("T", " "))}</small> <b>${esc(e.reason || e.source_label)}</b>
      <span class="muted">(${e.aspects.map((a) => esc(ASP[a] || a)).join(", ")})</span> → ${Object.entries(e.summary).map(([k, v]) => `${esc(v)} ${esc(lbl(s, k))}`).join(", ") || "nessun effetto"}</div>`).join("") || "<p class='muted'>Nessuna invalidazione finora.</p>";
}, "#gtable");
const lbl = (s, t) => (s.nodes.find((n) => n.type === t) || { label: t }).label;
function drawGraph(s) {
  if (!s.edges.length) return say("#gsvg", "");
  let src = [...new Set(s.edges.map((e) => e.source_type))],
    dst = [...new Set(s.edges.map((e) => e.target_type))],
    H = Math.max(src.length, dst.length) * 46 + 30,
    y = (arr, t) => 30 + arr.indexOf(t) * 46,
    col = { visual: "#38d9ff", text: "#f7c531", audio: "#9b8cff", any: "#7d8fa6" },
    agg = {};
  s.edges.forEach((e) => {
    let k = e.source_type + ">" + e.target_type + ">" + e.aspect;
    agg[k] = (agg[k] || 0) + e.n;
  });
  let lines = Object.entries(agg)
    .map(([k, n]) => {
      let [a, b, asp] = k.split(">");
      return `<path d="M200 ${y(src, a)} C 380 ${y(src, a)}, 420 ${y(dst, b)}, 600 ${y(dst, b)}" stroke="${col[asp]}" stroke-width="${Math.min(10, 1.5 + Math.log2(1 + n))}" fill="none" opacity="0.75"><title>${esc(lbl(s, a))} → ${esc(lbl(s, b))}: ${n} (${esc(ASP[asp])})</title></path>`;
    })
    .join("");
  let boxes = (arr, x, anchor) => arr.map((t) => `<text x="${x}" y="${y(arr, t) + 4}" text-anchor="${anchor}" fill="#dce6f3" font-size="13">${esc(lbl(s, t))}</text>`).join("");
  q("#gsvg").innerHTML = `<svg viewBox="0 0 800 ${H}" class="graph" role="img" aria-label="Grafo delle dipendenze">${lines}${boxes(src, 190, "end")}${boxes(dst, 610, "start")}</svg>
    <p class="legend">${Object.entries(col).map(([k, c]) => `<span><i style="background:${c}"></i>${esc(ASP[k])}</span>`).join("")}</p>`;
}

// ================================================================== QC cross-media
const loadQC = guard(async () => {
  let [last, hist] = await Promise.all([api(P("/quality/last")), api(P("/quality/history"))]);
  if (last) drawQC(last);
  else say("#qchecks", "<div class='card'><p class='muted'>Nessun controllo ancora: esegui i controlli.</p></div>");
  q("#qhist").innerHTML = hist.length
    ? `<table class="t"><tr><th>Quando</th><th>Esito</th>${Object.keys(MEDIA).map((m) => `<th>${esc(MEDIA[m])}</th>`).join("")}</tr>${hist
        .map((h) => `<tr><td>${esc(h.created_at.slice(0, 16).replace("T", " "))}</td><td>${pill(h.passed ? "passed" : "failed")}</td>${Object.keys(MEDIA)
          .map((m) => {
            let x = h.by_medium.find((b) => b.medium === m);
            return `<td>${x ? `<span class="okc">${x.passed}</span>/<span class="wc">${x.warning}</span>/<span class="fc">${x.failed}</span>` : ""}</td>`;
          })
          .join("")}</tr>`)
        .join("")}</table><p class="muted small">ok / da vedere / bloccanti per mezzo</p>`
    : "<p class='muted'>Nessuno storico.</p>";
}, "#qout");
function drawQC(r) {
  q("#media").innerHTML = r.by_medium
    .map((m) => `<div class="mcard ${m.failed ? "f" : m.warning ? "w" : "p"}"><span>${esc(MEDIA[m.medium] || m.medium)}</span><b>${m.failed ? m.failed + " bloccanti" : m.warning ? m.warning + " da vedere" : "ok"}</b><small class="muted">${m.passed} superati</small></div>`)
    .join("");
  let groups = {};
  r.checks.forEach((c) => (groups[c.medium] = groups[c.medium] || []).push(c));
  q("#qchecks").innerHTML = Object.entries(groups)
    .map(([m, cs]) => `<div class="card"><h3>${esc(MEDIA[m] || m)}</h3><table class="t">${cs
      .map((c) => {
        let d = c.details || {},
          meas = "metric" in d ? `${esc(d.metric)}: <b>${esc(d.value ?? "—")}</b> <small class="muted">(soglia ${esc(d.threshold)})</small>` : details(d);
        return `<tr><td>${esc(c.label)}</td><td>${pill(c.status)}</td><td>${meas}${extra(d)}</td></tr>`;
      })
      .join("")}</table></div>`)
    .join("");
}
const KEYS = { present: "presente", nodes: "nodi", written: "scritti", total: "totali", stale: "da rivedere", shots: "riprese", failed: "fallite", takes: "take", clipping: "clipping", tracks: "brani", clipping_risk: "rischio clipping", panels: "vignette", without_image: "senza immagine", words: "parole", target: "obiettivo", preset: "preset", takes_out_of_profile: "take fuori profilo", captions_over_160_chars: "didascalie oltre 160 caratteri" };
function details(d) {
  return Object.entries(d)
    .filter(([, v]) => !(Array.isArray(v) && !v.length) && typeof v !== "object")
    .slice(0, 5)
    .map(([k, v]) => `${esc(KEYS[k] || k.replace(/_/g, " "))}: <b>${esc(typeof v === "boolean" ? (v ? "sì" : "no") : v)}</b>`)
    .join(" · ");
}
function extra(d) {
  let lists = Object.entries(d).filter(([k, v]) => Array.isArray(v) && v.length && !["metric"].includes(k));
  return lists.length ? `<div class="small muted">${lists.map(([k, v]) => `${esc(k.replace(/_/g, " "))}: ${v.slice(0, 8).map((x) => esc(typeof x === "object" ? Object.values(x).join(" ") : x)).join(", ")}`).join("<br>")}</div>` : "";
}
const runQC = guard(async () => {
  busy("#qout", "Controlli in corso su testi, immagini, audio, video, animazione e gioco...");
  let r = await post("/quality");
  say("#qout", r.passed ? "<p class='ok'>Nessun controllo bloccante.</p>" : "<p class='bad'>Ci sono controlli bloccanti.</p>");
  await loadQC();
}, "#qout");
const report = guard(async () => {
  let d = await post("/quality/report");
  say("#qout", `<p class="ok"><a href="/api/deliverables/${encodeURIComponent(d.id)}/download" target="_blank">Scarica il rapporto QC</a></p>`);
}, "#qout");

init().catch((e) => showError(e.message));
