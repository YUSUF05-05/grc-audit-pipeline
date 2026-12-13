import {
  downloadExport,
  fetchAssessment,
  listAssessments,
  runAssessment,
} from "./api/jobs.js";
import { byId, element, message } from "./shared/dom.js";
import { reveal } from "./shared/motion.js";
import { mountSidebar } from "./shared/sidebar.js";
import { mountForm } from "./views/form.js";
import { mountProgress } from "./views/progress.js";
import { mountResults } from "./views/results.js";

mountSidebar();

const viewButtons = [...document.querySelectorAll("[data-view]")];
const exportButtons = [...document.querySelectorAll("[data-export]")];
const scroll = new Map();
const showResults = mountResults();
const progress = mountProgress();
let view = "form";
let running = false;
let assessment;
let jobState = "Draft";

function setStatus() {
  byId("top-status").textContent = view === "form" ? "Draft" : jobState;
}

function show(name) {
  if (name === view) return;
  scroll.set(view, window.scrollY);
  view = name;
  for (const button of viewButtons) {
    const active = button.dataset.view === name;
    byId("view-" + button.dataset.view).hidden = !active;
    if (active) {
      button.setAttribute("aria-current", "page");
      byId("breadcrumb").textContent = button.textContent.trim().replace(/^[▤◷▥]\s*/, "");
    } else {
      button.removeAttribute("aria-current");
    }
  }
  const destination = byId("view-" + name);
  setStatus();
  window.scrollTo(0, scroll.get(name) || 0);
  destination.querySelector("h1").focus({ preventScroll: true });
  reveal(destination);
}

viewButtons.forEach(button => button.addEventListener("click", () => show(button.dataset.view)));
byId("edit").addEventListener("click", () => show("form"));
byId("view-result").addEventListener("click", () => show("results"));

function openLoadedAssessment(result) {
  assessment = result;
  jobState = "Complete";
  setStatus();
  viewButtons[2].disabled = false;
  message(byId("export-status"));
  show("results");
  showResults(assessment);
}

async function refreshHistory() {
  const container = byId("history-list");
  if (!container) return;
  try {
    const items = await listAssessments();
    if (!items.length) {
      container.replaceChildren(element("p", { class: "history-empty" }, "No saved assessments yet."));
      return;
    }
    const buttons = items.slice(0, 12).map(item => {
      const btn = element(
        "button",
        { type: "button", class: "history-item", "data-assessment-id": item.assessment_id },
        element("span", { class: "history-org" }, item.organization_name || "Target Organization"),
        element("small", { class: "history-meta" }, `${item.assessment_id} · ${item.total_risks} risks`),
      );
      if (assessment && assessment.assessment_id === item.assessment_id) {
        btn.setAttribute("aria-current", "true");
      }
      btn.addEventListener("click", async () => {
        if (running) return;
        try {
          const loaded = await fetchAssessment(item.assessment_id);
          openLoadedAssessment(loaded);
          refreshHistory();
        } catch (error) {
          message(byId("export-status"), error.message);
        }
      });
      return btn;
    });
    container.replaceChildren(...buttons);
  } catch {
    container.replaceChildren(element("p", { class: "history-empty" }, "History unavailable."));
  }
}

async function executeAssessment(payloadOrRaw, { isYaml = false } = {}) {
  if (running) return;
  running = true;
  assessment = null;
  progress.reset();
  byId("next").disabled = true;
  const uploadBtn = byId("yaml-upload-btn");
  if (uploadBtn) uploadBtn.disabled = true;
  byId("edit").hidden = true;
  byId("view-result").hidden = true;
  jobState = "Processing";
  viewButtons[1].disabled = false;
  viewButtons[2].disabled = true;
  show("progress");
  setStatus();
  try {
    assessment = await runAssessment(payloadOrRaw, { isYaml, onStatus: progress.update });
    progress.complete();
    jobState = "Complete";
    setStatus();
    viewButtons[2].disabled = false;
    byId("view-result").hidden = false;
    message(byId("export-status"));
    if (view === "progress") show("results");
    showResults(assessment);
    await refreshHistory();
  } catch (error) {
    progress.fail(error.message);
    jobState = "Failed";
    setStatus();
    byId("edit").hidden = false;
  } finally {
    running = false;
    byId("next").disabled = false;
    if (uploadBtn) uploadBtn.disabled = false;
  }
}

mountForm(payload => executeAssessment(payload, { isYaml: false }));

const yamlInput = byId("yaml-upload");
const yamlButton = byId("yaml-upload-btn");
if (yamlInput && yamlButton) {
  yamlButton.addEventListener("click", () => {
    if (!running) yamlInput.click();
  });
  yamlInput.addEventListener("change", async () => {
    const file = yamlInput.files && yamlInput.files[0];
    yamlInput.value = "";
    if (!file) return;

    const hint = byId("yaml-upload-hint");
    const isJson = file.name.toLowerCase().endsWith(".json");
    try {
      const text = await file.text();
      if (hint) hint.textContent = `Loaded ${file.name}`;
      await executeAssessment(isJson ? JSON.parse(text) : text, { isYaml: !isJson });
    } catch (error) {
      if (hint) hint.textContent = `Error in ${file.name}: ${error.message}`;
    }
  });
}

exportButtons.forEach(button => button.addEventListener("click", async () => {
  if (!assessment) return;
  const format = button.dataset.export;
  const label = format === "pdf" ? "PDF" : "Excel";
  button.disabled = true;
  message(byId("export-status"), "Preparing " + label + "…");
  try {
    await downloadExport(assessment.assessment_id, format);
    message(byId("export-status"), label + " downloaded.");
  } catch (error) {
    message(byId("export-status"), error.message);
  } finally {
    button.disabled = false;
  }
}));

refreshHistory();
