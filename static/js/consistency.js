// Consistency test view: run the same JD N times, show live progress, then a heatmap, per-check bars, stats and
// the weakest check. Every number comes from the server's summary of REAL runs; nothing is computed or invented here.
import * as api from "./api.js";
import { consistencyCSV, consistencyMarkdown, download, slug } from "./export.js";
import { errorCard, h, icon, toast } from "./render.js";

const pct = (x) => (x == null ? "n/a" : `${x}%`);

function bar(percent, cls = "") {
  const fill = h("div", { class: `cbar-fill ${cls}` });
  fill.style.width = `${percent ?? 0}%`;          // CSSOM, allowed by the CSP
  return h("div", { class: "cbar", "aria-hidden": "true" }, fill);
}

function miniRow(r) {
  if (!r.ok) return h("li", { class: "mini bad" }, icon("warn"), `Run ${r.run}: error: ${r.error}`);
  return h("li", { class: `mini ${r.pass ? "ok" : "bad"}` }, icon(r.pass ? "check" : "cross"),
    `Run ${r.run}: ${r.pass ? "PASS" : "FAIL"} ${r.score}/${r.total}`,
    h("span", { class: "muted" }, ` · ${r.repaired ? "auto-repaired" : "1st attempt"} · coverage ${pct(r.coverage)} · ${r.seconds}s`));
}

/** Progress card. Returns {el, onEvent}. */
function progressCard(runs, label, onStop) {
  const status = h("p", { class: "small", "aria-live": "polite" }, `Starting run 1 of ${runs}…`);
  const fill = h("div");
  const prog = h("div", { class: "progress", role: "progressbar", "aria-label": "Consistency test progress",
    "aria-valuemin": "0", "aria-valuemax": String(runs), "aria-valuenow": "0" }, fill);
  const list = h("ul", { class: "mini-list" });
  const el = h("section", { class: "card pad cons-progress" },
    h("div", { class: "loading-head" }, h("h2", { class: "section-title" }, icon("beaker"), `Consistency test · ${label}`),
      h("button", { class: "btn small", type: "button", onclick: onStop }, "Stop after this run")),
    status, prog, list);
  let finished = 0;
  return {
    el,
    onEvent(e) {
      if (e.type === "run_start") status.textContent = `Run ${e.run} of ${e.total}…`;
      else if (e.type === "progress" && e.step && e.state === "start") {
        const names = { generate: "writing questions", checks: "running checks", judge: "Judge reviewing", repair: "auto-repairing", coverage: "mapping coverage" };
        if (names[e.step]) status.textContent = `Run ${e.run} of ${runs}: ${names[e.step]}…`;
      } else if (e.type === "run_done") {
        finished++;
        fill.style.width = `${Math.round((finished / runs) * 100)}%`;
        prog.setAttribute("aria-valuenow", String(finished));
        list.append(miniRow(e.record));
      }
    },
    records: () => list,
  };
}

/** Heatmap: rows = runs, columns = the 6 checks. Red cells explain why when hovered, focused or clicked. */
function heatmap(data, checks) {
  const why = h("p", { class: "heat-why small", "aria-live": "polite" }, "Hover, focus or tap a red cell to see why it failed.");
  const head = h("div", { class: "heat-row heat-head", role: "row" }, h("span", { role: "columnheader" }, "Run"),
    checks.map((c) => h("span", { role: "columnheader", title: c.label }, c.short)), h("span", { role: "columnheader" }, "Overall"));
  const rows = data.records.map((r) => {
    if (!r.ok) {
      return h("div", { class: "heat-row", role: "row" }, h("span", { role: "rowheader" }, `#${r.run}`),
        h("span", { class: "heat-cell err", role: "cell" }, icon("warn"), `Error: ${r.error}`));
    }
    const cells = checks.map((c) => {
      const pass = r.checks[c.key];
      const reason = r.reasons?.[c.key] || "";
      const show = () => { why.textContent = pass ? `Run ${r.run} · ${c.label}: passed` : `Run ${r.run} · ${c.label}: ${reason || "failed"}`; };
      return h("button", { class: `heat-cell ${pass ? "pass" : "fail"}`, type: "button", role: "cell", title: pass ? "Pass" : reason,
        "aria-label": `Run ${r.run}, ${c.label}: ${pass ? "pass" : `fail. ${reason}`}`, onmouseenter: show, onfocus: show, onclick: show },
      icon(pass ? "check" : "cross"), h("span", { class: "sr-only" }, pass ? "pass" : "fail"));
    });
    return h("div", { class: "heat-row", role: "row" }, h("span", { role: "rowheader" }, `#${r.run}`), cells,
      h("span", { class: `heat-cell ${r.pass ? "pass" : "fail"} overall-cell`, role: "cell" }, icon(r.pass ? "check" : "cross"),
        `${r.score}/${r.total}${r.repaired ? " ↻" : ""}`));
  });
  return h("div", {}, h("div", { class: "heatmap", role: "table", "aria-label": "Check results per run" }, head, rows), why,
    h("p", { class: "muted small" }, "↻ = needed the automatic repair (attempt 2)."));
}

function statCard(title, big, sub) {
  return h("div", { class: "stat" }, h("p", { class: "stat-title" }, title), h("p", { class: "stat-big" }, big), sub ? h("p", { class: "muted small" }, sub) : null);
}

export function resultsView(data, meta, checks, onAgain) {
  const s = data.summary;
  const pr = s.pass_rate;
  const exportsBar = h("div", { class: "toolbar no-print" },
    h("button", { class: "btn small", type: "button", onclick: () => { download(`consistency-${slug(meta.title)}-${meta.version}.csv`, consistencyCSV(data, meta), "text/csv"); toast("CSV downloaded"); } }, icon("csv"), "CSV"),
    h("button", { class: "btn small", type: "button", onclick: () => { download(`consistency-${slug(meta.title)}-${meta.version}.md`, consistencyMarkdown(data, meta), "text/markdown"); toast("Markdown downloaded"); } }, icon("md"), "Markdown"),
    onAgain ? h("button", { class: "btn small", type: "button", onclick: onAgain }, icon("refresh"), "Run again") : null);
  const good = pr.percent != null && pr.percent >= 80;
  return h("div", { class: "cons-results" },
    h("section", { class: "card pad result-head" },
      h("div", {},
        h("h2", { class: `cons-headline ${good ? "ok" : "bad"}` }, icon(good ? "check" : "warn"),
          `Passed ${pr.passed} out of ${pr.total} runs (${pct(pr.percent)})`),
        h("p", { class: "muted" }, `${meta.label} · ${meta.title} · ${s.completed} completed${s.errors ? `, ${s.errors} error(s)` : ""}` +
          ` · first-attempt passes: ${s.first_try_pass_rate.passed}/${s.first_try_pass_rate.total}` +
          (data.cancelled ? " · stopped early" : ""))),
      exportsBar),
    s.weakest ? h("div", { class: "notice warn", role: "note" }, icon("warn"),
      h("div", {}, h("strong", {}, `Most failures come from: ${s.weakest.label}`), ` (${s.weakest.fails} of ${s.weakest.completed} runs).`,
        s.weakest.most_common_reason ? h("div", { class: "small" }, `Most common reason: ${s.weakest.most_common_reason}`) : null))
      : h("div", { class: "notice ok" }, icon("check"), "No check failed in any completed run."),
    h("div", { class: "stats" },
      statCard("Repair rate", pct(s.repair_rate.percent), `${s.repair_rate.repaired} of ${s.repair_rate.total} runs needed attempt 2`),
      statCard("Average coverage", pct(s.coverage.avg), s.coverage.runs ? `range ${pct(s.coverage.min)}–${pct(s.coverage.max)}` : "coverage unavailable"),
      statCard("Question stability", s.stability ? `${s.stability.avg_repeats} / ${s.stability.out_of}` : "n/a",
        s.stability ? `on average ${s.stability.avg_repeats} of ${s.stability.out_of} questions repeat between runs` : "needs 2+ completed runs"),
      statCard("Average time", s.avg_seconds != null ? `${s.avg_seconds}s` : "n/a", s.tokens.avg ? `~${s.tokens.avg.toLocaleString()} tokens per run` : null)),
    h("section", { class: "card pad", "aria-labelledby": "heat-title" }, h("h3", { class: "section-title", id: "heat-title" }, "Run × check heatmap"), heatmap(data, checks)),
    h("section", { class: "card pad", "aria-labelledby": "rate-title" }, h("h3", { class: "section-title", id: "rate-title" }, "Pass rate per check"),
      h("ul", { class: "rate-list" }, s.per_check.map((c) => h("li", {},
        h("span", { class: "rate-label" }, c.label), bar(c.percent, c.percent === 100 ? "ok" : c.percent >= 60 ? "mid" : "low"),
        h("span", { class: "rate-num" }, `${c.passed}/${c.completed}`))))));
}

/**
 * Run a consistency test into `container`. Never throws: errors become an error card with a retry button.
 * opts: {jd, version, label, title, model, runs, checks, onBusy(bool)}
 */
export async function startConsistency(container, opts) {
  const ctl = new AbortController();
  const prog = progressCard(opts.runs, opts.label, () => { ctl.abort(); toast("Stopping after the current run…"); });
  container.replaceChildren(prog.el);
  opts.onBusy?.(true, ctl);
  const again = () => startConsistency(container, opts);
  try {
    const data = await api.consistencyStream({ jd: opts.jd, promptVersion: opts.version, runs: opts.runs }, { signal: ctl.signal, onEvent: prog.onEvent });
    container.replaceChildren(resultsView(data, { label: opts.label, title: opts.title, model: opts.model, version: opts.version }, opts.checks, again));
    toast(`Consistency: passed ${data.summary.pass_rate.passed}/${data.summary.pass_rate.total} runs`);
    return data;
  } catch (e) {
    if (e.code === "CANCELLED") {
      container.replaceChildren(h("section", { class: "card pad" },
        h("h2", { class: "section-title" }, icon("warn"), "Consistency test stopped"),
        h("p", { class: "muted" }, "The summary needs the server's final report, so it is shown only for complete tests. Finished runs so far:"),
        prog.records(), h("button", { class: "btn", type: "button", onclick: again }, icon("refresh"), "Start again")));
    } else {
      container.replaceChildren(errorCard(e, again));
      toast(e.message, "bad");
    }
    return null;
  } finally {
    opts.onBusy?.(false, null);
  }
}
