import { byId, element } from "../shared/dom.js";
import { disclosure, reveal, segment } from "../shared/motion.js";
import { restoreScroll } from "../shared/scroll.js";

function table(headers, rows) {
  const heading = element("tr", {}, ...headers.map(label => element("th", { scope: "col" }, label)));
  return element("div", { class: "table-scroll" },
    element("table", {}, element("thead", {}, heading), element("tbody", {}, ...rows)),
  );
}

function riskRegister(assessment) {
  const rows = assessment.risk_evaluation.map(risk => element("tr", {},
    element("td", {}, risk.risk_id),
    element("td", {}, element("strong", {}, risk.threat_title)),
    element("td", {}, risk.target_asset_label),
    element("td", {}, String(risk.likelihood)),
    element("td", {}, String(risk.impact)),
    element("td", {}, String(risk.score)),
    element("td", { class: "risk-rating", "data-rating": risk.rating }, risk.rating),
  ));
  return rows.length
    ? table(["Risk", "Threat", "Asset", "Likelihood", "Impact", "Score", "Rating"], rows)
    : element("p", { class: "empty-state" }, "No risks matched the submitted information system.");
}

function heatmap(assessment) {
  const cells = new Map(assessment.heatmap.cells.map(cell => [cell.likelihood + "/" + cell.impact, cell]));
  const impacts = [1, 2, 3, 4];
  const headings = element("tr", {},
    element("th", { scope: "col" }, "Likelihood"),
    ...impacts.map(impact => element("th", { scope: "col" }, "Impact " + impact)),
  );
  const rows = [4, 3, 2, 1].map(likelihood => element("tr", {},
    element("th", { scope: "row" }, String(likelihood)),
    ...impacts.map(impact => {
      const cell = cells.get(likelihood + "/" + impact);
      const description = cell.count + " risks, score " + cell.score + ", " + cell.rating.toLowerCase();
      return element("td", { "aria-label": description, "data-rating": cell.rating, title: description }, String(cell.count));
    }),
  ));
  return element("div", { class: "table-scroll" }, element("table", { class: "heatmap" },
    element("caption", {}, "Number of risks by likelihood and impact"),
    element("thead", {}, headings), element("tbody", {}, ...rows),
  ));
}

function treatment(assessment) {
  const rows = assessment.rtp.map(item => element("tr", {},
    ...[item.risk_id, item.decision, item.priority, item.owner_role, item.horizon, item.residual_score, item.implementation_actions]
      .map(value => element("td", {}, String(value))),
  ));
  return rows.length ? table(["Risk", "Decision", "Priority", "Owner", "Horizon", "Residual score", "Actions"], rows)
    : element("p", { class: "empty-state" }, "This assessment has no treatment actions.");
}

function auditCards(assessment) {
  if (!assessment.audit_cards.length) {
    return element("p", { class: "empty-state" }, "No Control Audit Cards were generated.");
  }
  return element("div", {}, ...assessment.audit_cards.map(card => disclosure(element("details", { class: "audit-card" },
    element("summary", {}, card.title + " · " + card.risk_id),
    ...[
      ["Target assets", card.target_assets],
      ["Engineering steps", card.engineering_steps],
      ["Verification checklist", card.verification_checklist],
      ["KPIs and KRIs", card.kpis_kris],
    ].flatMap(([heading, entries]) => [
      element("h3", {}, heading), element("ul", {}, ...entries.map(entry => element("li", {}, entry))),
    ]),
  ))));
}

const sections = [
  ["Risk register", riskRegister], ["Heatmap", heatmap], ["Treatment plan", treatment], ["Audit cards", auditCards],
];

export function mountResults() {
  const view = byId("view-results");
  const root = byId("result-tabs");
  const panel = byId("result-panel");
  let assessment;
  let active = 0;
  const contents = new Map();
  const select = segment(root, button => {
    const next = Number(button.dataset.index);
    if (next === active) return;
    const position = window.scrollY;
    active = next;
    render();
    restoreScroll(view, position);
    reveal(panel);
  });
  const tabs = sections.map(([label], index) => {
    const button = element("button", { type: "button", id: "result-tab-" + index, role: "tab",
      "aria-controls": "result-panel", "data-index": index }, label);
    root.append(button);
    return button;
  });

  function render() {
    select(tabs[active]);
    panel.setAttribute("aria-labelledby", tabs[active].id);
    if (!contents.has(active)) contents.set(active, sections[active][1](assessment));
    panel.replaceChildren(contents.get(active));
  }

  return result => {
    assessment = result;
    active = 0;
    view.style.minHeight = "";
    contents.clear();
    const summary = result.summary;
    byId("result-title").textContent = "Assessment results";
    byId("result-caption").textContent = result.organization_context.name + " · " + result.assessment_id;
    byId("metrics").replaceChildren(...[
      ["Evaluated risks", summary.total_risks],
      ["Critical risks", summary.critical_count],
      ["Above appetite", summary.above_appetite_count],
      ["Above appetite after treatment", summary.post_treatment_above_appetite_count],
    ].map(([label, count]) => element("div", { class: "card metric" },
      element("strong", {}, String(count)), element("span", {}, label),
    )));
    render();
  };
}
