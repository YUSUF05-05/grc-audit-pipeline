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
  if (!assessment.risk_evaluation.length) {
    return element("p", { class: "empty-state" }, "No risks matched the submitted information system.");
  }

  let selectedRating = "ALL";
  let query = "";

  const searchInput = element("input", {
    type: "search",
    class: "risk-search",
    placeholder: "Filter by risk ID, threat, or asset...",
    "aria-label": "Filter evaluated risks",
  });

  const ratings = ["ALL", "CRITICAL", "HIGH", "MEDIUM", "LOW"];
  const ratingButtons = ratings.map(rating => {
    const label = rating === "ALL" ? `All (${assessment.risk_evaluation.length})` : rating;
    const btn = element("button", {
      type: "button",
      class: "filter-pill" + (rating === "ALL" ? " is-active" : ""),
      "data-filter-rating": rating,
    }, label);
    btn.addEventListener("click", () => {
      selectedRating = rating;
      ratingButtons.forEach(b => b.classList.toggle("is-active", b === btn));
      renderTable();
    });
    return btn;
  });

  const tableHost = element("div", {});

  function renderTable() {
    const q = query.trim().toLowerCase();
    const filtered = assessment.risk_evaluation.filter(risk => {
      if (selectedRating !== "ALL" && risk.rating !== selectedRating) return false;
      if (!q) return true;
      const haystack = `${risk.risk_id} ${risk.threat_title} ${risk.target_asset_label} ${risk.layer}`.toLowerCase();
      return haystack.includes(q);
    });

    if (!filtered.length) {
      tableHost.replaceChildren(
        element("p", { class: "empty-state" }, "No risks match the active filter."),
      );
      return;
    }

    const rows = filtered.map(risk => element("tr", {},
      element("td", {}, risk.risk_id),
      element("td", {}, element("strong", {}, risk.threat_title)),
      element("td", {}, risk.target_asset_label),
      element("td", {}, String(risk.likelihood)),
      element("td", {}, String(risk.impact)),
      element("td", {}, String(risk.score)),
      element("td", { class: "risk-rating", "data-rating": risk.rating }, risk.rating),
    ));
    tableHost.replaceChildren(
      table(["Risk", "Threat", "Asset", "Likelihood", "Impact", "Score", "Rating"], rows),
    );
  }

  searchInput.addEventListener("input", () => {
    query = searchInput.value;
    renderTable();
  });

  const toolbar = element("div", { class: "risk-filters" },
    element("div", { class: "filter-pills", role: "group", "aria-label": "Filter by severity" }, ...ratingButtons),
    searchInput,
  );

  renderTable();
  return element("div", {}, toolbar, tableHost);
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

function sanitizeMermaidId(rawId) {
  return String(rawId).replace(/[^a-zA-Z0-9_]/g, "_");
}

function buildMermaidSource(graph) {
  const lines = ["flowchart LR"];
  const nodeMap = new Map((graph.nodes || []).map(node => [node.id, node]));
  const zones = Object.entries(graph.trust_zones || {});

  for (const [zoneName, nodeIds] of zones) {
    lines.push(`  subgraph ${sanitizeMermaidId("zone_" + zoneName)}["${zoneName.toUpperCase()} ZONE"]`);
    for (const nid of nodeIds) {
      const node = nodeMap.get(nid);
      if (!node) continue;
      const safeLabel = String(node.label || node.id).replace(/"/g, "'");
      const meta = node.kind === "external_actor" ? "External" : `${node.asset_type || "asset"} · CIA ${node.cia_max || "-"}`;
      lines.push(`    ${sanitizeMermaidId(node.id)}["${safeLabel}<br/>(${meta})"]`);
    }
    lines.push("  end");
  }

  for (const edge of graph.edges || []) {
    const arrow = edge.crosses_trust_boundary ? "==>" : "-->";
    const edgeText = `${edge.protocol} / ${edge.auth}`.replace(/"/g, "'");
    lines.push(`  ${sanitizeMermaidId(edge.src)} ${arrow}|"${edgeText}"| ${sanitizeMermaidId(edge.dst)}`);
  }
  return lines.join("\n");
}

function renderSystemGraphSvg(graph) {
  const NS = "http://www.w3.org/2000/svg";
  const svgEl = (tag, attrs = {}, text = null) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
    if (text !== null) n.textContent = text;
    return n;
  };

  const nodes = graph.nodes || [];
  const edges = graph.edges || [];
  const zoneEntries = Object.entries(graph.trust_zones || {});
  const nodeMap = new Map(nodes.map(n => [n.id, n]));

  const colW = 216;
  const colGap = 32;
  const padX = 20;
  const nodeH = 56;
  const nodeGap = 18;
  const headerH = 52;
  const maxRows = Math.max(1, ...zoneEntries.map(([, ids]) => ids.length));

  const svgW = Math.max(760, padX * 2 + zoneEntries.length * colW + Math.max(0, zoneEntries.length - 1) * colGap);
  const svgH = Math.max(250, headerH + maxRows * (nodeH + nodeGap) + 34);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${svgW} ${svgH}`,
    class: "arch-svg",
    role: "img",
    "aria-label": "System trust-zone architecture diagram",
  });

  const defs = svgEl("defs");
  const addMarker = (id, color) => {
    const marker = svgEl("marker", {
      id, viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse",
    });
    marker.appendChild(svgEl("path", { d: "M 0 1.5 L 9 5 L 0 8.5 z", fill: color }));
    defs.appendChild(marker);
  };
  addMarker("arch-arrow-normal", "#546074");
  addMarker("arch-arrow-boundary", "#b54322");
  svg.appendChild(defs);

  const zonePalette = {
    external: { fill: "#fcece5", stroke: "#b54322", text: "#943217" },
    dmz: { fill: "#fff0cb", stroke: "#c78519", text: "#6c480f" },
    partner: { fill: "#e8eef9", stroke: "#3b65b0", text: "#224078" },
    internal: { fill: "#e4f2eb", stroke: "#1b7353", text: "#186047" },
    restricted: { fill: "#f0ecf8", stroke: "#6d48a8", text: "#4f3280" },
  };

  const positions = new Map();
  zoneEntries.forEach(([zoneName, ids], colIdx) => {
    const x = padX + colIdx * (colW + colGap);
    const palette = zonePalette[zoneName] || { fill: "#f3f5f8", stroke: "#9aa5b5", text: "#161e2c" };
    svg.appendChild(svgEl("rect", {
      x, y: 14, width: colW, height: svgH - 28, rx: 12,
      fill: palette.fill, "fill-opacity": 0.45,
      stroke: palette.stroke, "stroke-opacity": 0.45, "stroke-width": 1.2,
    }));
    svg.appendChild(svgEl("text", {
      x: x + colW / 2, y: 34, "text-anchor": "middle",
      fill: palette.text, "font-size": 12, "font-weight": 700,
    }, `${zoneName.toUpperCase()} ZONE`));

    ids.forEach((nid, rowIdx) => {
      const node = nodeMap.get(nid);
      if (!node) return;
      const nx = x + 14;
      const ny = headerH + rowIdx * (nodeH + nodeGap);
      const nw = colW - 28;
      positions.set(nid, { x: nx, y: ny, w: nw, h: nodeH, cx: nx + nw / 2, cy: ny + nodeH / 2 });
    });
  });

  edges.forEach((edge, idx) => {
    const src = positions.get(edge.src);
    const dst = positions.get(edge.dst);
    if (!src || !dst) return;

    const isBoundary = Boolean(edge.crosses_trust_boundary);
    const color = isBoundary ? "#b54322" : "#546074";
    const marker = isBoundary ? "arch-arrow-boundary" : "arch-arrow-normal";

    const sameColumn = Math.abs(src.cx - dst.cx) < 10;
    let d;
    let lx;
    let ly;
    if (sameColumn) {
      const startY = src.cy < dst.cy ? src.y + src.h : src.y;
      const endY = src.cy < dst.cy ? dst.y : dst.y + dst.h;
      const offset = (idx % 2 === 0 ? 1 : -1) * 28;
      d = `M ${src.cx} ${startY} C ${src.cx + offset} ${(startY + endY) / 2}, ${dst.cx + offset} ${(startY + endY) / 2}, ${dst.cx} ${endY}`;
      lx = src.cx + offset;
      ly = (startY + endY) / 2;
    } else {
      const forward = src.cx < dst.cx;
      const x1 = forward ? src.x + src.w : src.x;
      const x2 = forward ? dst.x : dst.x + dst.w;
      const dx = (x2 - x1) * 0.45;
      const arcShift = (idx % 2 === 0 ? -10 : 10);
      d = `M ${x1} ${src.cy} C ${x1 + dx} ${src.cy + arcShift}, ${x2 - dx} ${dst.cy + arcShift}, ${x2} ${dst.cy}`;
      lx = (x1 + x2) / 2;
      ly = (src.cy + dst.cy) / 2 + arcShift - 6;
    }

    const attrs = {
      d, fill: "none", stroke: color,
      "stroke-width": isBoundary ? 2.1 : 1.5,
      "marker-end": `url(#${marker})`,
    };
    if (isBoundary) attrs["stroke-dasharray"] = "5 3";
    svg.appendChild(svgEl("path", attrs));

    svg.appendChild(svgEl("text", {
      x: lx, y: ly, "text-anchor": "middle",
      fill: color, "font-size": 11, "font-weight": isBoundary ? 700 : 500,
    }, `${edge.protocol}`));
  });

  for (const node of nodes) {
    const pos = positions.get(node.id);
    if (!pos) continue;
    const isExt = node.kind === "external_actor";
    svg.appendChild(svgEl("rect", {
      x: pos.x, y: pos.y, width: pos.w, height: pos.h, rx: 9,
      fill: "#ffffff", stroke: isExt ? "#b54322" : "#d0d7e2",
      "stroke-width": isExt ? 1.8 : 1.2,
    }));

    const title = String(node.label || node.id);
    const shortTitle = title.length > 23 ? title.slice(0, 22) + "…" : title;
    svg.appendChild(svgEl("text", {
      x: pos.x + 12, y: pos.y + 23,
      fill: "#161e2c", "font-size": 12, "font-weight": 700,
    }, shortTitle));

    const meta = isExt
      ? `${node.id} · external`
      : `${node.id} · ${node.asset_type || "asset"} · CIA ${node.cia_max || "-"}`;
    svg.appendChild(svgEl("text", {
      x: pos.x + 12, y: pos.y + 42,
      fill: "#546074", "font-size": 11, "font-weight": 500,
    }, meta.length > 27 ? meta.slice(0, 26) + "…" : meta));
  }

  return svg;
}

function architectureGraph(assessment) {
  const graph = assessment.system_graph;
  if (!graph || !graph.nodes || !graph.nodes.length) {
    return element("p", { class: "empty-state" }, "No system architecture graph available.");
  }

  const legend = element("div", { class: "graph-legend" },
    element("span", { class: "legend-item" },
      element("span", { class: "legend-swatch is-boundary" }),
      "Crosses trust boundary",
    ),
    element("span", { class: "legend-item" },
      element("span", { class: "legend-swatch is-internal" }),
      "Same-zone data flow",
    ),
  );

  const svgWrap = element("div", { class: "table-scroll arch-graph-wrap" }, renderSystemGraphSvg(graph));
  const mermaidText = buildMermaidSource(graph);
  const copyBtn = element("button", { type: "button", class: "button secondary copy-mermaid-btn" }, "Copy Mermaid");
  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(mermaidText);
      copyBtn.textContent = "Copied!";
      setTimeout(() => { copyBtn.textContent = "Copy Mermaid"; }, 1800);
    } catch {
      copyBtn.textContent = "Copy failed";
    }
  });

  const mermaidDetails = disclosure(element("details", { class: "audit-card mermaid-details" },
    element("summary", {}, "Mermaid diagram source (flowchart LR)"),
    element("div", { class: "mermaid-actions" }, copyBtn),
    element("pre", { class: "mermaid-code" }, element("code", {}, mermaidText)),
  ));

  return element("div", { class: "arch-tab" }, legend, svgWrap, mermaidDetails);
}

const sections = [
  ["Risk register", riskRegister],
  ["Heatmap", heatmap],
  ["Treatment plan", treatment],
  ["Audit cards", auditCards],
  ["Architecture graph", architectureGraph],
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
