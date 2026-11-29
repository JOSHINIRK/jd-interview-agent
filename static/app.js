// Front-end logic: talks to the Flask API and renders the results.
// /api/config, /api/generate/stream (live progress), /api/evaluate (re-check edits), /api/review, /api/extract, /api/word
(() => {
  "use strict";
  const $ = (s, root = document) => root.querySelector(s);
  const CAT = { role: "Role skill", beh: "Behavioural", sit: "Situational", other: "Unlabelled" };
  const CAT_KEYS = ["role", "beh", "sit"];
  let CONFIG = null;
  let state = null;        // { result, jd }  the result on screen
  let filter = "all";      // question filter
  let editing = null;      // index of the question being edited
  let aborter = null;      // AbortController for a running generate

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage blocked: fine */ } },
  };

  function el(tag, attrs = {}, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, "");
      else e.setAttribute(k, v);
    }
    for (const k of kids.flat(Infinity)) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  }

  const icon = (d) => {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", "15"); s.setAttribute("height", "15"); s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor");
    p.setAttribute("stroke-width", "2"); p.setAttribute("stroke-linecap", "round"); p.setAttribute("stroke-linejoin", "round");
    s.append(p); return s;
  };
  const ICONS = {
    word: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13l1.5 5L12 14l1.5 4L15 13",
    copy: "M9 9h10v10H9zM5 15V5h10",
    print: "M7 9V3h10v6M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2M7 14h10v7H7z",
    spark: "M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6",
    edit: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4",
    find: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
  };

  function setStatus(msg, cls = "") { const s = $("#gen-status"); s.className = "status " + cls; s.replaceChildren(...[].concat(msg)); }

  let toastTimer = null;
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 2600);
  }

  async function api(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `Request failed (${r.status}).`);
    return data;
  }

  // ---------- setup ----------
  async function init() {
    initTheme();
    try {
      CONFIG = await (await fetch("/api/config")).json();
    } catch {
      setStatus("Couldn't reach the app server. Start it with python app.py, then reload this page.", "bad");
      return;
    }
    $("#model-note").textContent = `Model: ${CONFIG.model} · English only · Indian hiring context · public job descriptions only.`
      + (CONFIG.key_set ? "" : " No OpenAI API key found: add OPENAI_API_KEY to .env and restart.");
    $("#empty-checks").replaceChildren(...CONFIG.checks.map((c) => el("li", { text: c.label })));

    const pick = $("#jd-pick");
    CONFIG.samples.forEach((j) => pick.append(el("option", { value: j.id, text: `Sample: ${j.title} · ${j.vague ? "vague on purpose" : j.kind}` })));
    pick.addEventListener("change", () => {
      const j = CONFIG.samples.find((x) => x.id === pick.value);
      if (j) setJD(j.text, `Source: ${j.org}`);
    });
    const jd = $("#jd");
    jd.addEventListener("input", () => { pick.value = ""; $("#jd-src").textContent = ""; count(); store.set("jdia-draft", jd.value); });
    jd.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); generate(); } });

    const draft = store.get("jdia-draft");
    const lastPick = store.get("jdia-pick");
    if (lastPick && CONFIG.samples.some((j) => j.id === lastPick)) { pick.value = lastPick; pick.dispatchEvent(new Event("change")); }
    else if (draft && draft.trim()) { jd.value = draft; count(); }
    else { pick.value = CONFIG.samples[0].id; pick.dispatchEvent(new Event("change")); }
    pick.addEventListener("change", () => store.set("jdia-pick", pick.value));

    const ver = store.get("jdia-ver");
    if (ver) { const r = document.querySelector(`input[name="ver"][value="${ver}"]`); if (r) r.checked = true; }
    document.querySelectorAll('input[name="ver"]').forEach((r) => r.addEventListener("change", () => store.set("jdia-ver", r.value)));
    const ai = $("#ai-review");
    ai.checked = store.get("jdia-ai") === "1";
    ai.addEventListener("change", () => store.set("jdia-ai", ai.checked ? "1" : "0"));

    $("#gen-btn").addEventListener("click", generate);
    $("#cancel-btn").addEventListener("click", () => aborter && aborter.abort());
    $("#clear-btn").addEventListener("click", () => { pick.value = ""; store.set("jdia-pick", ""); setJD("", ""); jd.focus(); });
    initUpload();
    renderLog(); renderChecklist();
    window.addEventListener("hashchange", route); route();
  }

  function setJD(text, src) {
    $("#jd").value = text; $("#jd-src").textContent = src || ""; count(); store.set("jdia-draft", text);
  }

  function count() {
    const n = $("#jd").value.trim().split(/\s+/).filter(Boolean).length;
    $("#jd-count").textContent = `${n} words` + (n && n < 25 ? " · add more detail (25+ words)" : "");
  }

  function route() {
    const v = ["generate", "prompt-log", "checklist"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "generate";
    document.querySelectorAll(".view").forEach((s) => (s.hidden = s.id !== "view-" + v));
    document.querySelectorAll(".tabs a").forEach((a) => a.setAttribute("aria-current", a.dataset.view === v ? "page" : "false"));
  }

  // ---------- theme ----------
  function initTheme() {
    const btn = $("#theme-btn"), label = $("#theme-label");
    const order = ["auto", "light", "dark"];
    const show = () => { const t = document.documentElement.dataset.theme || "auto"; label.textContent = t[0].toUpperCase() + t.slice(1); btn.title = `Theme: ${t} (click to change)`; };
    btn.addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme || "auto";
      const next = order[(order.indexOf(cur) + 1) % order.length];
      if (next === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next;
      store.set("jdia-theme", next); show();
    });
    show();
  }

  // ---------- upload ----------
  function initUpload() {
    const input = $("#file-input"), drop = $("#drop");
    $("#upload-btn").addEventListener("click", () => input.click());
    input.addEventListener("change", () => { if (input.files[0]) readFile(input.files[0]); input.value = ""; });
    ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); drop.classList.add("over"); } }));
    ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
    drop.addEventListener("drop", (e) => { if (e.dataTransfer.files[0]) { e.preventDefault(); readFile(e.dataTransfer.files[0]); } });
  }

  async function readFile(file) {
    const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
    if (!CONFIG.upload.types.includes(ext)) { setStatus(`Unsupported file type. Upload ${CONFIG.upload.types.join(", ")}.`, "bad"); return; }
    if (file.size > CONFIG.upload.max_mb * 1024 * 1024) { setStatus(`That file is too large. The limit is ${CONFIG.upload.max_mb} MB.`, "bad"); return; }
    setStatus([el("span", { class: "spinner" }), `Reading ${file.name}…`]);
    try {
      const fd = new FormData(); fd.append("file", file);
      const r = await fetch("/api/extract", { method: "POST", body: fd });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || "Couldn't read that file.");
      $("#jd-pick").value = ""; store.set("jdia-pick", "");
      setJD(data.text, `From ${data.filename}`);
      setStatus(`Read ${data.words} words from ${data.filename}. Check the text, then select Generate.`, "ok");
    } catch (e) { setStatus(e.message, "bad"); }
  }

  // ---------- generate (streams live progress) ----------
  function progressStart(key, label) {
    const box = $("#progress");
    box.querySelectorAll("li.active").forEach((li) => li.classList.replace("active", "done"));
    let li = box.querySelector(`[data-key="${key}"]`);
    if (!li) { li = el("li", { "data-key": key }); box.append(li); }
    li.className = "active";
    li.replaceChildren(el("span", { class: "dot" }), el("span", { class: "pl" }, el("b", { text: label }), el("small", { text: "working…" })));
  }
  function progressDone(key, ok, detail) {
    const li = $(`#progress [data-key="${key}"]`); if (!li) return;
    li.className = ok ? "ok" : "fail";
    $("small", li).textContent = detail;
  }

  async function generate() {
    if (aborter) return;
    const jd = $("#jd").value.trim();
    const version = (document.querySelector('input[name="ver"]:checked') || {}).value || "v3";
    const ai_review = $("#ai-review").checked;
    const btn = $("#gen-btn"), cancel = $("#cancel-btn"), prog = $("#progress");
    btn.disabled = true; cancel.hidden = false;
    prog.replaceChildren(); prog.hidden = false;
    aborter = new AbortController();
    const t0 = Date.now();
    const tick = () => setStatus([el("span", { class: "spinner" }), `Agent working… ${Math.round((Date.now() - t0) / 1000)}s`]);
    tick(); const timer = setInterval(tick, 1000);
    try {
      const r = await fetch("/api/generate/stream", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jd, version, ai_review }), signal: aborter.signal });
      if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || `Request failed (${r.status}).`); }
      const reader = r.body.getReader(), dec = new TextDecoder();
      let buf = "", result = null;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
          if (!line) continue;
          const msg = JSON.parse(line);
          if (msg.type === "progress") msg.event === "start" ? progressStart(msg.key, msg.label) : progressDone(msg.key, msg.ok, msg.detail);
          else if (msg.type === "error") throw new Error(msg.error);
          else if (msg.type === "result") result = msg.result;
        }
      }
      if (!result) throw new Error("The server stopped before sending a result. Check the terminal running python app.py.");
      state = { result, jd }; filter = "all"; editing = null;
      renderResult();
      setStatus(`Done in ${result.seconds}s.`, "ok");
      if (window.matchMedia("(max-width: 900px)").matches) $("#result").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      if (e.name === "AbortError") { setStatus("Cancelled.", ""); prog.hidden = true; }
      else setStatus(e.message || "Couldn't reach the app server.", "bad");
    } finally { clearInterval(timer); aborter = null; btn.disabled = false; cancel.hidden = true; }
  }

  // ---------- actions on a result ----------
  async function downloadWord() {
    if (!state) return;
    try {
      const r = await fetch("/api/word", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(state) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "Export failed.");
      const blob = await r.blob();
      const name = (r.headers.get("Content-Disposition") || "").match(/filename="?([^";]+)"?/)?.[1] || "interview-questions.docx";
      const a = el("a", { href: URL.createObjectURL(blob), download: name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      toast("Word file downloaded");
    } catch (e) { toast(e.message); }
  }

  function asText() {
    const { kit } = state.result;
    const out = [`Interview questions: ${kit.role_title || "Role"}`, ""];
    kit.questions.forEach((q, i) => {
      out.push(`${i + 1}. ${q.question}`, `   Type: ${q.category} | Linked to JD: "${q.linked_to}"`, `   What a good answer looks like: ${q.good_answer}`, "");
    });
    const uc = kit.unclear_requirements || [];
    if (uc.length) { out.push("Unclear requirements to check with the hiring manager:"); uc.forEach((u) => out.push(`- "${u.text}" ${u.issue} Ask: ${u.ask}`)); }
    return out.join("\n");
  }

  async function copyAll() {
    try { await navigator.clipboard.writeText(asText()); toast("Copied all 10 questions"); }
    catch { toast("Couldn't copy. Your browser blocked clipboard access."); }
  }

  async function runReview(btn) {
    if (!state) return;
    btn.disabled = true; const old = btn.lastChild.textContent; btn.lastChild.textContent = " Reviewing…";
    try {
      state.result.ai_review = await api("/api/review", { kit: state.result.kit, jd: state.jd });
      state.result.review_stale = false;
      renderResult(); toast(state.result.ai_review.ok ? "AI review: no extra problems found" : "AI review finished");
    } catch (e) { toast(e.message); btn.disabled = false; btn.lastChild.textContent = old; }
  }

  function showInJD(phrase) {
    const ta = $("#jd"), text = ta.value, needle = String(phrase || "").trim();
    if (!needle) return;
    let i = text.toLowerCase().indexOf(needle.toLowerCase());
    if (i < 0) {   // fall back to the longest word of the phrase
      const w = needle.split(/\s+/).sort((a, b) => b.length - a.length)[0] || "";
      i = w.length > 3 ? text.toLowerCase().indexOf(w.toLowerCase()) : -1;
      if (i < 0) { toast("That phrase isn't in the job description box."); return; }
      ta.focus(); ta.setSelectionRange(i, i + w.length);
    } else { ta.focus(); ta.setSelectionRange(i, i + needle.length); }
    const lh = parseFloat(getComputedStyle(ta).lineHeight) || 22;
    const before = text.slice(0, i), cols = Math.max(20, Math.floor(ta.clientWidth / 8));
    const lines = before.split("\n").reduce((n, ln) => n + Math.max(1, Math.ceil(ln.length / cols)), 0);
    ta.scrollTop = Math.max(0, (lines - 3) * lh);
    ta.closest(".field").scrollIntoView({ behavior: "smooth", block: "center" });
    ta.classList.add("flash"); setTimeout(() => ta.classList.remove("flash"), 1200);
  }

  async function saveEdit(i, form) {
    const q = {
      question: form.elements.question.value.trim(), category: form.elements.category.value,
      linked_to: form.elements.linked_to.value.trim(), good_answer: form.elements.good_answer.value.trim(),
    };
    if (!q.question) { toast("The question can't be empty."); return; }
    const kit = { ...state.result.kit, questions: state.result.kit.questions.map((x, j) => (j === i ? q : x)) };
    try {
      const ev = await api("/api/evaluate", { kit, jd: state.jd });
      state.result.kit = kit; state.result.evaluation = ev; state.result.edited = true;
      if (state.result.ai_review) state.result.review_stale = true;
      editing = null; renderResult();
      toast(ev.per[i] && ev.per[i].link_ok && ev.per[i].specific && !ev.per[i].banned.length ? `Q${i + 1} saved and re-checked` : `Q${i + 1} saved, but it still has a problem`);
    } catch (e) { toast(e.message); }
  }

  // ---------- rendering ----------
  function problemsFor(i) {
    const ev = state.result.evaluation, pq = ev.per[i] || {}, rv = state.result.ai_review || {};
    const flags = [];
    if (!pq.link_ok) flags.push({ t: "Link not found in JD" });
    if (!pq.specific) flags.push({ t: "Note may be too generic" });
    if (pq.dup_of && pq.dup_of.length) flags.push({ t: "Similar to " + pq.dup_of.map((d) => "Q" + d).join(", ") });
    if (pq.banned && pq.banned.length) flags.push({ t: `Personal topic in ${pq.banned_in.join(" and ")}: ${pq.banned.join(", ")}` });
    if (pq.cat === "other") flags.push({ t: "Category not recognised" });
    if (!rv.error && !state.result.review_stale) {
      (rv.weak || []).filter((w) => w.number === i + 1).forEach((w) => flags.push({ t: "AI review: " + w.comment, ai: true }));
      (rv.duplicates || []).filter((d) => d.first === i + 1 || d.second === i + 1)
        .forEach((d) => flags.push({ t: `AI review: same idea as Q${d.first === i + 1 ? d.second : d.first}`, ai: true }));
    }
    return flags;
  }

  function renderResult() {
    const box = $("#result"); box.replaceChildren();
    const res = state.result, kit = res.kit, ev = res.evaluation, p = CONFIG.prompts[res.version];
    const failed = ev.checks.filter((c) => !c.pass).length;

    box.append(el("div", { class: "panel stack" },
      el("div", { class: "res-head" },
        el("div", {}, el("span", { class: "eyebrow", text: `Prompt ${p.short}${p.final ? " (final)" : ""} · ${res.model}` }),
          el("h2", { text: kit.role_title || "Interview questions" }),
          el("span", { class: "meta", text: `${ev.n} questions · ${res.seconds}s · ${ev.checks.length - failed} of ${ev.checks.length} checks pass` })),
        el("span", { class: "verdict " + (ev.pass ? "pass" : "fail"), text: ev.pass ? "PASS" : "FAIL" })),
      res.edited ? el("p", { class: "edited-note", text: "You edited these questions. The checks below were re-run on your edits." }) : null,
      el("div", { class: "trace" }, el("span", { class: "label", text: "Agent steps:" }),
        res.steps.map((s, i) => [i ? el("span", { class: "sep", text: "→" }) : null,
          el("span", { class: "stepchip " + (s.pass ? "pass" : "fail"),
            text: `${s.step}${s.rewrote && s.rewrote.length ? ` (rewrote ${s.rewrote.map((n) => "Q" + n).join(", ")})` : ""}: ${s.pass ? "all checks pass" : "failed " + s.failed.join(", ")}` })])),
      el("div", { class: "checks" }, ev.checks.map((c) => el("div", { class: "check " + (c.pass ? "pass" : "fail") },
        el("span", { class: "ic", text: c.pass ? "✓" : "✗" }), el("div", {}, el("b", { text: c.label }), el("small", { text: c.detail }))))),
      el("div", { class: "mix" }, CAT_KEYS.map((k) => {
        const min = CONFIG.mix_min[k], ok = ev.mix[k] >= min;
        return el("div", { class: `mixcell ${k}${ok ? "" : " short"}` }, el("div", { class: "n", text: ev.mix[k] }), el("div", { class: "t", text: `${CAT[k]} · need ${min}+` }));
      })),
      el("div", { class: "row toolbar" },
        el("button", { class: "btn", type: "button", onclick: downloadWord }, icon(ICONS.word), " Download as Word"),
        el("button", { class: "btn-ghost", type: "button", onclick: copyAll }, icon(ICONS.copy), " Copy all"),
        el("button", { class: "btn-ghost", type: "button", onclick: () => window.print() }, icon(ICONS.print), " Print"),
        el("button", { class: "btn-ghost", type: "button", onclick: (e) => runReview(e.currentTarget) }, icon(ICONS.spark),
          res.ai_review && !res.ai_review.error ? " Re-run AI review" : " Run AI review"))));

    // AI review summary
    const rv = res.ai_review;
    if (rv) {
      const body = rv.error ? el("p", { text: rv.error })
        : res.review_stale ? el("p", { text: "You edited the questions after the review. Select Re-run AI review to check them again." })
        : rv.ok ? el("p", { text: "No extra problems found: every question tests its requirement and none ask the same thing." })
        : el("ul", {}, (rv.weak || []).map((w) => el("li", {}, el("b", { text: `Q${w.number}: ` }), w.comment)),
            (rv.duplicates || []).map((d) => el("li", {}, el("b", { text: `Q${d.first} and Q${d.second}: ` }), d.comment)));
      box.append(el("div", { class: "ai-box" + (rv.ok && !res.review_stale ? " ok" : "") },
        el("h3", {}, icon(ICONS.spark), " AI review ", el("span", { class: "hint", text: "advisory, doesn't change PASS/FAIL" })), body));
    }

    // Unclear requirements
    const uc = kit.unclear_requirements || [];
    box.append(uc.length
      ? el("div", { class: "unclear" }, el("h3", { text: `Unclear requirements to check with the hiring manager (${uc.length})` }),
          el("ul", {}, uc.map((u, i) => {
            const found = (ev.unclear_per[i] || {}).found;
            return el("li", {}, u.text ? el("q", { text: u.text }) : null,
              el("span", { class: "qmark " + (found ? "ok" : "no"), text: found ? " ✓ quoted from JD" : " ✗ not found in JD" }),
              u.issue ? el("div", { text: u.issue }) : null, u.ask ? el("div", { class: "hint", text: "Ask: " + u.ask }) : null);
          })))
      : el("p", { class: "hint", text: "No unclear requirements were flagged for this JD." }));

    // Filters + questions
    const counts = { all: kit.questions.length, attention: kit.questions.filter((_, i) => problemsFor(i).length).length };
    ev.per.forEach((pq) => (counts[pq.cat] = (counts[pq.cat] || 0) + 1));
    const filters = [["all", "All"], ["role", CAT.role], ["beh", CAT.beh], ["sit", CAT.sit], ["attention", "Needs attention"]];
    box.append(el("div", { class: "filters", role: "group", "aria-label": "Filter questions" },
      filters.filter(([k]) => k === "all" || counts[k]).map(([k, label]) => el("button", {
        type: "button", class: `fchip ${k}`, "aria-pressed": String(filter === k),
        onclick: () => { filter = k; renderResult(); },
      }, label, el("span", { class: "count", text: counts[k] || 0 })))));

    const list = el("div", { class: "qs" });
    kit.questions.forEach((q, i) => {
      const pq = ev.per[i] || {}, flags = problemsFor(i);
      if (filter === "attention" ? !flags.length : filter !== "all" && pq.cat !== filter) return;
      list.append(editing === i ? editCard(q, i, pq) : questionCard(q, i, pq, flags));
    });
    if (!list.children.length) list.append(el("p", { class: "hint", text: "No questions match this filter." }));
    box.append(list);
  }

  function questionCard(q, i, pq, flags) {
    return el("article", { class: "q " + pq.cat },
      el("div", { class: "q-head" },
        el("span", { class: "qn", text: "Q" + String(i + 1).padStart(2, "0") }),
        el("span", { class: "chip " + pq.cat, text: q.category || CAT.other }),
        el("button", { class: "icon-btn", type: "button", title: "Edit this question", "aria-label": `Edit question ${i + 1}`,
          onclick: () => { editing = i; renderResult(); $(`#edit-${i} textarea`)?.focus(); } }, icon(ICONS.edit), " Edit")),
      el("p", { class: "q-text", text: q.question }),
      el("div", { class: "linkrow" },
        el("span", { class: "linkq " + (pq.link_ok ? "ok" : "no"), text: q.linked_to ? `Linked to: “${q.linked_to}”` : "Linked to: (none given)" }),
        q.linked_to ? el("button", { class: "link-btn", type: "button", onclick: () => showInJD(q.linked_to) }, icon(ICONS.find), " Show in JD") : null),
      el("div", { class: "q-note" }, el("span", { class: "lbl", text: "What a good answer looks like" }), noteBody(q.good_answer)),
      flags.length ? el("div", { class: "flags" }, flags.map((f) => el("span", { class: "flag" + (f.ai ? " ai" : ""), text: f.t }))) : null);
  }

  function noteBody(note) {
    const s = String(note || "(no note given)"), k = s.search(/red flag:/i);
    if (k < 0) return el("p", { text: s });
    return el("p", {}, s.slice(0, k).trim() + " ", el("span", { class: "redflag", text: s.slice(k).trim() }));
  }

  function editCard(q, i, pq) {
    const form = el("form", { class: "q editing " + pq.cat, id: `edit-${i}`, onsubmit: (e) => { e.preventDefault(); saveEdit(i, form); } },
      el("div", { class: "q-head" }, el("span", { class: "qn", text: "Q" + String(i + 1).padStart(2, "0") }), el("b", { text: "Editing" })),
      el("label", { class: "field" }, "Question", el("textarea", { name: "question", rows: "2" }, q.question)),
      el("div", { class: "edit-row" },
        el("label", { class: "field" }, "Type",
          el("select", { name: "category" }, ["Role skill", "Behavioural", "Situational"].map((c) => el("option", { value: c, selected: c === q.category }, c)))),
        el("label", { class: "field grow" }, "Linked to (copy words from the JD)", el("input", { name: "linked_to", type: "text", value: q.linked_to || "" }))),
      el("label", { class: "field" }, "What a good answer looks like", el("textarea", { name: "good_answer", rows: "4" }, q.good_answer)),
      el("div", { class: "row" },
        el("button", { class: "btn", type: "submit" }, "Save and re-check"),
        el("button", { class: "btn-ghost", type: "button", onclick: () => { editing = null; renderResult(); } }, "Cancel")));
    form.addEventListener("keydown", (e) => { if (e.key === "Escape") { editing = null; renderResult(); } });
    return form;
  }

  function renderLog() {
    const box = $("#log");
    Object.values(CONFIG.prompts).forEach((p) => box.append(el("div", { class: "ver" + (p.final ? " final" : "") },
      el("div", { class: "ver-badge", text: p.short }),
      el("div", { class: "panel stack" },
        el("h3", { text: p.name }),
        el("div", {}, el("span", { class: "label", text: "What changed" }), el("ul", {}, p.changed.map((c) => el("li", { text: c })))),
        el("div", {}, el("span", { class: "label", text: "Why" }), el("p", { style: "margin:4px 0 0", text: p.why })),
        el("p", { class: "hint", style: "margin:0", text: `Agent review rounds: ${p.review_rounds}` }),
        el("details", {}, el("summary", { text: "Show the full prompt" }), el("pre", { class: "prompt", text: p.instructions }))))));
  }

  function renderChecklist() {
    $("#checks-lede").textContent = `An output passes only when all ${CONFIG.checks.length} checks pass. The checks are automatic and approximate, `
      + "so a person should still read every output. The optional AI review adds a second opinion but never changes PASS or FAIL.";
    const ul = $("#rules");
    CONFIG.checks.forEach((c) => ul.append(el("li", {}, el("b", { text: c.label + ": " }), CONFIG.rules[c.key])));
    const cards = $("#jd-cards");
    CONFIG.samples.forEach((j) => cards.append(el("div", { class: "jd-card" },
      el("span", { class: "tag" + (j.vague ? " vague" : "") + (j.kind.includes("should pass") ? " good" : ""), text: j.vague ? "Vague on purpose" : j.kind }),
      el("h3", { text: j.title }),
      el("span", { class: "src" }, j.org, j.url ? [" · ", el("a", { href: j.url, target: "_blank", rel: "noopener", text: "source" })] : null),
      el("button", { class: "btn-ghost sm", type: "button", onclick: () => {
        const pick = $("#jd-pick"); pick.value = j.id; pick.dispatchEvent(new Event("change")); location.hash = "#generate";
      } }, "Use this JD"))));
  }

  init();
})();
