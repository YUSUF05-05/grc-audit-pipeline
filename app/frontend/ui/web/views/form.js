import { byId, element, message } from "../shared/dom.js";
import { floatingDock, reveal, segment } from "../shared/motion.js";
import { restoreScroll } from "../shared/scroll.js";

const exposure = [
  ["internet", "Internet-facing"], ["partner_vpn", "Partner VPN"], ["internal", "Internal"], ["air_gapped", "Air-gapped"],
];
const assetTypes = [
  ["web_api", "Web application / API"], ["database", "Database"], ["iam", "Identity service"],
  ["cloud_storage", "Cloud storage"], ["workstation", "Workstation"], ["cicd", "CI/CD"],
  ["app_server", "Application server"], ["backup_storage", "Backup storage"], ["erp", "ERP"],
  ["network_gateway", "Network gateway"],
];
const families = [
  ["IAM_MFA", "Identity and MFA"], ["WAF_API", "Application and API protection"],
  ["BACKUP_IMMUTABLE", "Immutable backups"], ["ENCRYPTION", "Encryption"],
  ["LOGGING_SIEM", "Logging and SIEM"], ["SDLC_CI", "Secure development"],
  ["NETWORK_SEGMENTATION", "Network segmentation"], ["PATCH_VULN_MGMT", "Patch and vulnerability management"],
];
const scale = ["1", "2", "3", "4"].map(value => [value, value]);
const emptyFlow = () => ({ src: "", dst: "", srcExternal: "", dstExternal: "", protocol: "", auth: "", data_class: "" });
const data = {
  organization_context: { name: "", sector: "", compliance_targets: "", risk_appetite_threshold: 6 },
  business_processes: [],
  assets: [],
  data_flows: [],
  existing_controls: [],
};
let nextID = 0;
function recordId(prefix) {
  nextID += 1;
  return prefix + "-" + nextID;
}

function field(id, label, object, key, options = {}) {
  const { choices, type = "text", optional = false, hint, wide, ...constraints } = options;
  const attrs = { id, required: !optional, "aria-describedby": hint ? id + "-hint" : null, ...constraints };
  const control = choices
    ? element("select", attrs, ...choices.map(([value, text]) => element("option", { value }, text)))
    : element("input", { ...attrs, type });
  control.value = object[key] ?? "";
  control.addEventListener("input", () => {
    object[key] = control.value;
    control.removeAttribute("aria-invalid");
    notify();
  });
  return element("div", { class: wide ? "field wide" : "field" },
    element("label", { for: id }, label), control, ...(hint ? [element("small", { id: id + "-hint" }, hint)] : []),
  );
}

function organization() {
  const org = data.organization_context;
  const value = element("output", { for: "risk-appetite" }, String(org.risk_appetite_threshold));
  const slider = element("input", {
    id: "risk-appetite", type: "range", min: 1, max: 16, "aria-describedby": "appetite-hint",
  });
  slider.value = org.risk_appetite_threshold;
  slider.addEventListener("input", () => {
    org.risk_appetite_threshold = Number(slider.value);
    value.value = slider.value;
    notify();
  });
  return element("div", { class: "fields-grid" },
    field("organization", "Organization name", org, "name", { placeholder: "e.g. Northline Health" }),
    field("sector", "Industry or sector", org, "sector", { placeholder: "e.g. Healthcare" }),
    field("compliance", "Compliance targets", org, "compliance_targets", {
      wide: true, optional: true, placeholder: "e.g. ISO 27001, GDPR", hint: "Optional. Separate multiple targets with commas.",
    }),
    element("div", { class: "field wide" },
      element("label", { for: "risk-appetite" }, "Risk appetite threshold"),
      element("div", { class: "threshold" }, slider, value),
      element("small", { id: "appetite-hint" }, "Scores at or above this threshold require treatment. Scale: 1–16."),
    ),
  );
}

function processFields(process, key) {
  return [
    field(key + "-name", "Process name", process, "name", { placeholder: "e.g. Customer onboarding" }),
    field(key + "-criticality", "Criticality", process, "criticality", { choices: scale }),
    field(key + "-rto", "Recovery time objective (hours)", process, "rto_hours", {
      type: "number", min: 0, step: "any", placeholder: "e.g. 4",
    }),
  ];
}

function assetFields(asset, key) {
  return [
    field(key + "-name", "Asset name", asset, "name", { placeholder: "e.g. Customer portal" }),
    field(key + "-type", "Asset type", asset, "type", { choices: assetTypes }),
    field(key + "-exposure", "Exposure", asset, "exposure", { choices: exposure }),
    field(key + "-stack", "Technology stack", asset, "tech_stack", { placeholder: "e.g. FastAPI and PostgreSQL" }),
    field(key + "-zone", "Trust zone", asset, "trust_zone", { optional: true, wide: true, placeholder: "Optional" }),
    field(key + "-confidentiality", "Confidentiality", asset.cia_req, "C", { choices: scale }),
    field(key + "-integrity", "Integrity", asset.cia_req, "I", { choices: scale }),
    field(key + "-availability", "Availability", asset.cia_req, "A", { choices: scale }),
  ];
}

function assetChoices() {
  return data.assets.map(asset => [asset.id, asset.name.trim() || asset.id]);
}

function flowFields(flow, key) {
  const choices = [["", "Choose an endpoint"], ...assetChoices(), ["external", "External actor"]];
  const endpoints = ["src", "dst"].map((side, index) => {
    const name = index === 0 ? "Source" : "Destination";
    const dropdown = field(key + "-" + side, name, flow, side, { choices });
    const external = field(key + "-" + side + "-external", "External " + name.toLowerCase(), flow, side + "External", {
      optional: flow[side] !== "external", placeholder: "e.g. Customer",
    });
    const input = external.querySelector("input");
    function update() {
      external.hidden = flow[side] !== "external";
      input.required = !external.hidden;
    }
    dropdown.querySelector("select").addEventListener("change", update);
    update();
    return element("div", { class: "field" }, dropdown, external);
  });
  return [
    ...endpoints,
    field(key + "-protocol", "Protocol", flow, "protocol", { placeholder: "e.g. HTTPS" }),
    field(key + "-auth", "Authentication", flow, "auth", { placeholder: "e.g. OAuth2 or None" }),
    field(key + "-class", "Data classification", flow, "data_class", { placeholder: "e.g. Customer PII", wide: true }),
  ];
}

function controlFields(control, key) {
  const choices = assetChoices().map(([id, label], index) => {
    const box = element("input", { type: "checkbox", id: key + "-asset-" + index });
    box.checked = control.asset_ids.includes(id);
    box.addEventListener("change", () => {
      control.asset_ids = box.checked ? [...control.asset_ids, id] : control.asset_ids.filter(value => value !== id);
      notify();
    });
    return element("label", { for: box.id }, box, label);
  });
  return [
    field(key + "-family", "Control family", control, "control_family", { choices: families }),
    field(key + "-maturity", "Maturity", control, "maturity", {
      choices: [["0", "0 · None"], ["1", "1 · Initial"], ["2", "2 · Repeatable"], ["3", "3 · Defined"], ["4", "4 · Managed"]],
    }),
    field(key + "-description", "Description", control, "description", { optional: true, wide: true }),
    element("div", { class: "field wide" },
      element("span", { class: "field-label" }, "Asset scope"),
      element("div", { class: "choice-row" }, ...choices),
      element("small", {}, "Leave assets unselected to apply the control organization-wide."),
    ),
  ];
}

const sections = [
  { label: "Organization", title: "Organization details", detail: "Set the context and risk appetite for the assessment." },
  { label: "Processes", title: "Business processes", detail: "Identify critical processes and their recovery objectives.",
    key: "business_processes", noun: "process", fields: processFields,
    create: () => ({ id: recordId("PRC"), name: "", criticality: "3", rto_hours: "" }) },
  { label: "Assets", title: "Information assets", detail: "Add technology, exposure, and CIA requirements for each asset.",
    key: "assets", noun: "asset", fields: assetFields,
    create: () => ({ id: recordId("AST"), name: "", type: "web_api", exposure: "internet", tech_stack: "",
      trust_zone: "", cia_req: { C: "3", I: "3", A: "3" } }) },
  { label: "Data flows", title: "Data flows", detail: "Describe connections between assets and external actors. This step is optional.",
    key: "data_flows", noun: "data flow", fields: flowFields, create: emptyFlow },
  { label: "Controls", title: "Existing controls", detail: "Record the safeguards already in place. This step is optional.",
    key: "existing_controls", noun: "control", fields: controlFields,
    create: () => ({ control_family: "IAM_MFA", maturity: "0", description: "", asset_ids: [] }) },
];
const hasText = value => Boolean(value?.trim());
const endpoint = (flow, side) => flow[side] === "external" ? flow[side + "External"].trim() : flow[side];

function problem(index) {
  if (index === 0 && !["name", "sector"].every(key => hasText(data.organization_context[key]))) {
    return "Enter the organization name and sector.";
  }
  if (index === 1 && (!data.business_processes.length || data.business_processes.some(
    process => !hasText(process.name) || !(Number(process.rto_hours) > 0 && Number.isFinite(Number(process.rto_hours))),
  ))) return "Add at least one business process. Each process needs a name and a positive recovery time.";
  if (index === 2 && (!data.assets.length || data.assets.some(asset => !hasText(asset.name) || !hasText(asset.tech_stack)))) {
    return "Add at least one asset. Each asset needs a name and a technology stack.";
  }
  if (index === 3) {
    const ids = new Set(data.assets.map(asset => asset.id));
    if (data.data_flows.some(flow => {
      const src = endpoint(flow, "src");
      const dst = endpoint(flow, "dst");
      return !src || !dst || src === dst || (!ids.has(src) && !ids.has(dst))
        || !["protocol", "auth", "data_class"].every(key => hasText(flow[key]));
    })) return "Each flow needs distinct endpoints, at least one declared asset, a protocol, authentication, and a data classification.";
  }
  return "";
}

function canonicalPayload() {
  const org = data.organization_context;
  return {
    organization_context: {
      name: org.name.trim(), sector: org.sector.trim(),
      compliance_targets: org.compliance_targets.split(",").map(value => value.trim()).filter(Boolean),
      risk_appetite_threshold: org.risk_appetite_threshold,
    },
    business_processes: data.business_processes.map(process => ({
      ...process, name: process.name.trim(), criticality: Number(process.criticality), rto_hours: Number(process.rto_hours),
    })),
    assets: data.assets.map(asset => ({
      ...asset, name: asset.name.trim(), tech_stack: asset.tech_stack.trim(), trust_zone: asset.trust_zone.trim() || null,
      cia_req: { C: Number(asset.cia_req.C), I: Number(asset.cia_req.I), A: Number(asset.cia_req.A) },
    })),
    data_flows: data.data_flows.map(flow => ({
      src: endpoint(flow, "src"), dst: endpoint(flow, "dst"),
      protocol: flow.protocol.trim(), auth: flow.auth.trim(), data_class: flow.data_class.trim(),
    })),
    existing_controls: data.existing_controls.map(control => ({
      ...control, maturity: Number(control.maturity), description: control.description.trim(),
    })),
  };
}

const visited = new Set([0]);
let formError;
function notify() {
  byId("scope-organization").textContent = data.organization_context.name.trim() || "—";
  for (const [name, key] of [["processes", "business_processes"], ["assets", "assets"], ["flows", "data_flows"], ["controls", "existing_controls"]]) {
    byId("scope-" + name).textContent = data[key].length;
  }
  const complete = [...visited].filter(index => !problem(index)).length;
  byId("scope-progress").value = complete;
  byId("scope-progress-label").textContent = complete + " of " + sections.length + " sections complete";
  if (formError && !formError.hidden) message(formError);
}

function records(section, refresh) {
  const list = data[section.key];
  const newLabel = "Add " + section.noun;
  const add = element("button", { type: "button", class: "button secondary" }, "+ " + newLabel);
  add.addEventListener("click", () => {
    list.push(section.create());
    refresh();
    const groups = byId("fields").querySelectorAll("fieldset");
    groups[groups.length - 1]?.querySelector("input, select")?.focus();
    notify();
  });
  const content = element("div");
  if (!list.length) content.append(element("p", { class: "empty-state" }, "Add a " + section.noun + " to include it in the assessment."));
  list.forEach((row, index) => {
    const remove = element("button", {
      type: "button", class: "remove", "aria-label": "Remove " + section.noun + " " + (index + 1),
    }, "Remove");
    remove.addEventListener("click", () => {
      if (section.key === "assets" && (data.data_flows.some(flow => [flow.src, flow.dst].includes(row.id))
        || data.existing_controls.some(control => control.asset_ids.includes(row.id)))) {
        message(formError, "Remove this asset from data flows and control scopes before deleting it.");
        return;
      }
      list.splice(index, 1);
      refresh();
      byId("fields").querySelector(".record input, .record select, .button")?.focus({ preventScroll: true });
      notify();
    });
    content.append(element("fieldset", { class: "record" },
      element("legend", {}, (section.noun[0].toUpperCase() + section.noun.slice(1)) + " " + (index + 1)),
      element("div", { class: "fields-grid" }, ...section.fields(row, section.key + "-" + index)),
      element("div", { class: "record-actions" }, remove),
    ));
  });
  content.append(add);
  return content;
}

export function mountForm(submit) {
  let active = 0;
  const scroll = new Map();
  formError = byId("form-error");
  const view = byId("view-form");
  const form = byId("assessment-form");
  const rail = byId("steps");
  const dockSpace = rail.closest(".dock-space");
  const panel = byId("form-panel");
  const fields = byId("fields");
  const select = segment(rail, button => change(Number(button.dataset.index)));
  const tabs = sections.map(({ label }, index) => {
    const button = element("button", { type: "button", id: "step-" + index, role: "tab",
      "aria-controls": "form-panel", "data-index": index },
    element("span", { class: "tab-number", "aria-hidden": "true" }, String(index + 1)), label);
    rail.append(button);
    return button;
  });

  function refresh() {
    const section = sections[active];
    fields.replaceChildren(section.key ? records(section, refresh) : organization());
  }

  function change(index, focus = false) {
    if (index < 0 || index >= sections.length) return;
    const moved = index !== active;
    const previousScroll = window.scrollY;
    if (moved) scroll.set(active, previousScroll);
    active = index;
    visited.add(active);
    const section = sections[index];
    select(tabs[index]);
    panel.setAttribute("aria-labelledby", tabs[index].id);
    byId("step-number").textContent = "STEP " + (index + 1) + " OF " + sections.length;
    byId("step-title").textContent = section.title;
    byId("step-description").textContent = section.detail;
    byId("back").hidden = index === 0;
    byId("next-label").textContent = index === sections.length - 1 ? "Run assessment" : "Continue";
    refresh();
    notify();
    if (moved) {
      const dockTop = parseFloat(getComputedStyle(dockSpace).top) || 0;
      const formTop = Math.max(0, form.getBoundingClientRect().top + window.scrollY - dockSpace.offsetHeight - dockTop);
      const target = scroll.get(index) ?? Math.min(previousScroll, formTop);
      restoreScroll(view, target, Math.min(target, formTop));
      reveal(panel);
    }
    if (focus) byId("step-title").focus({ preventScroll: true });
  }

  function flag(text) {
    message(formError, text);
    const control = fields.querySelector("input:invalid, select:invalid");
    if (control) {
      control.setAttribute("aria-invalid", "true");
      control.focus();
    } else {
      formError.scrollIntoView({ block: "nearest" });
    }
  }

  byId("back").addEventListener("click", () => change(active - 1, true));
  form.addEventListener("submit", event => {
    event.preventDefault();
    const invalid = problem(active);
    if (invalid) {
      flag(invalid);
      return;
    }
    if (active < sections.length - 1) {
      change(active + 1, true);
      return;
    }
    const first = sections.findIndex((_, index) => problem(index));
    if (first >= 0) {
      change(first, true);
      flag(problem(first));
      return;
    }
    submit(canonicalPayload());
  });
  floatingDock(dockSpace, rail.closest(".dock"));
  change(0);
}
