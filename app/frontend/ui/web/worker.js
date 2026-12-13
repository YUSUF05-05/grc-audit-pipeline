import { download, runJob } from "./api/jobs.js";
import { byId, message } from "./shared/dom.js";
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

mountForm(async payload => {
  if (running) return;
  running = true;
  assessment = null;
  progress.reset();
  byId("next").disabled = true;
  byId("edit").hidden = true;
  byId("view-result").hidden = true;
  jobState = "Processing";
  viewButtons[1].disabled = false;
  viewButtons[2].disabled = true;
  show("progress");
  setStatus();
  try {
    assessment = await runJob("assess", payload, progress.update);
    progress.complete();
    jobState = "Complete";
    setStatus();
    viewButtons[2].disabled = false;
    byId("view-result").hidden = false;
    message(byId("export-status"));
    if (view === "progress") show("results");
    showResults(assessment);
  } catch (error) {
    progress.fail(error.message);
    jobState = "Failed";
    setStatus();
    byId("edit").hidden = false;
  } finally {
    running = false;
    byId("next").disabled = false;
  }
});

exportButtons.forEach(button => button.addEventListener("click", async () => {
  if (!assessment) return;
  const format = button.dataset.export;
  const label = format === "pdf" ? "PDF" : "Excel";
  button.disabled = true;
  message(byId("export-status"), "Preparing " + label + "…");
  try {
    const file = await runJob("export_" + format, { assessment, format });
    download(file);
    message(byId("export-status"), label + " downloaded.");
  } catch (error) {
    message(byId("export-status"), error.message);
  } finally {
    button.disabled = false;
  }
}));
