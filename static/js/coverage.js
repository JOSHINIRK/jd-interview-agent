// Coverage panel: which JD requirements got at least one question. Informational only (not one of the 6 checks).
// All text goes through h()/textContent. Numbers come straight from the server's coverage object.
import { h, icon } from "./render.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const PRIORITY = { must_have: "Must-have", nice_to_have: "Nice-to-have", unclear: "Priority unclear" };

function ring(percent) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("class", "cov-ring");
  svg.setAttribute("aria-hidden", "true");
  const r = 42, c = 2 * Math.PI * r;
  const mk = (attrs) => {
    const el = document.createElementNS(SVG_NS, "circle");
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return el;
  };
  svg.append(mk({ cx: 50, cy: 50, r, fill: "none", "stroke-width": 10, class: "donut-track" }));
  svg.append(mk({ cx: 50, cy: 50, r, fill: "none", "stroke-width": 10, class: "cov-arc", "stroke-linecap": "round",
    "stroke-dasharray": `${(percent / 100) * c} ${c}`, transform: "rotate(-90 50 50)" }));
  const t = document.createElementNS(SVG_NS, "text");
  Object.entries({ x: 50, y: 57, "text-anchor": "middle", class: "donut-num" }).forEach(([k, v]) => t.setAttribute(k, v));
  t.textContent = `${percent}%`;
  svg.append(t);
  return svg;
}

/**
 * Returns {el, highlight(reqIds)}. onReq(req) is called when a chip is clicked (null when it is toggled off).
 */
export function coveragePanel(result, { onReq } = {}) {
  const cov = result.coverage;
  const title = h("h2", { class: "section-title", id: "cov-title" }, icon("link"), "Coverage map");
  const note = h("p", { class: "muted small" }, "Informational: coverage is not one of the 6 checks and does not change PASS/FAIL.");

  if (!cov || !cov.available) {
    return { el: h("section", { class: "card pad", "aria-labelledby": "cov-title" }, title,
      h("div", { class: "notice warn", role: "note" }, icon("warn"), cov?.error || "Coverage is not available for this run."), note),
    highlight() {} };
  }

  const reqs = result.requirements || [];
  const chips = new Map();
  let active = null;
  const grid = h("div", { class: "req-grid", role: "list" }, reqs.map((r) => {
    const covered = r.covered_by.length > 0;
    const mustMissed = !covered && r.priority === "must_have";
    const chip = h("button", {
      class: `req-chip ${covered ? "covered" : "missed"}${mustMissed ? " must-missed" : ""}`, type: "button", role: "listitem",
      "aria-pressed": "false", "data-req": r.id,
      "aria-label": `${r.id}: ${r.text}. ${covered ? `Covered by question ${r.covered_by.join(", ")}` : "Not covered"}. ${PRIORITY[r.priority]}.`,
      onclick: () => {
        active = active === r.id ? null : r.id;
        chips.forEach((c, id) => c.setAttribute("aria-pressed", String(id === active)));
        onReq?.(active ? r : null);
      },
    },
    h("span", { class: "req-top" },
      icon(covered ? "check" : mustMissed ? "warn" : "cross"),
      h("span", { class: "req-id" }, r.id),
      r.priority !== "unclear" ? h("span", { class: `prio ${r.priority}` }, PRIORITY[r.priority]) : null,
      h("span", { class: "req-cat" }, r.category)),
    h("span", { class: "req-text" }, r.text),
    h("span", { class: "req-by" }, covered ? `Covered by Q${r.covered_by.join(", Q")}` : mustMissed ? "Missed: must-have" : "Missed"));
    chips.set(r.id, chip);
    return chip;
  }));

  const n = cov.covered.length;
  const el = h("section", { class: "card pad coverage", "aria-labelledby": "cov-title" },
    h("div", { class: "cov-head" },
      ring(cov.percent),
      h("div", {}, title,
        h("p", { class: "cov-big" }, `${n} of ${cov.total} requirements covered (${cov.percent}%)`),
        h("div", { class: "cov-bar", "aria-hidden": "true" }, h("div", { class: "cov-fill", "data-pct": cov.percent })),
        note)),
    cov.must_have_missed.length
      ? h("div", { class: "notice warn", role: "note" }, icon("warn"),
        `Must-have requirement${cov.must_have_missed.length > 1 ? "s" : ""} with no question: ${cov.must_have_missed.join(", ")}. ` +
        "Consider regenerating a question to cover it.")
      : null,
    h("p", { class: "muted small" }, "Click a requirement to highlight it in the JD and the questions that cover it. Priority comes from the JD's own words (must / required → Must-have; preferred / plus → Nice-to-have)."),
    grid,
    result.requirements_rejected?.length
      ? h("details", { class: "small rejected" },
        h("summary", {}, `${result.requirements_rejected.length} extracted phrase(s) rejected: not found in the JD`),
        h("ul", { class: "issues" }, result.requirements_rejected.map((x) => h("li", {}, `“${x.text}”: ${x.reason}`))))
      : null);

  // Bar width set via CSSOM (allowed by the CSP, unlike inline style attributes).
  const fill = el.querySelector(".cov-fill");
  fill.style.width = `${cov.percent}%`;

  return {
    el,
    /** Highlight the chips for these requirement ids (from a question card). */
    highlight(ids) {
      chips.forEach((c, id) => c.classList.toggle("hl", (ids || []).includes(id)));
    },
  };
}
