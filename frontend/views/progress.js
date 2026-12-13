import { byId, element, message } from "../shared/dom.js";

const stages = [
  ["assess", "Validate input and build system graph"],
  ["match", "Match threat scenarios"],
  ["score", "Score risks and build heatmap"],
  ["treat", "Plan treatment and audit checks"],
  ["assemble", "Assemble assessment"],
];

export function mountProgress() {
  const list = byId("progress-stages");
  const caption = byId("progress-caption");
  const error = byId("job-error");
  const rows = stages.map(([, label], index) => {
    const mark = element("span", { class: "stage-mark", "aria-hidden": "true" }, String(index + 1));
    const status = element("span", { class: "stage-status" }, "Waiting");
    const row = element("li", {}, mark, element("strong", {}, label), status);
    list.append(row);
    return { row, mark, status };
  });
  let stage = -1;

  function render(phase, done = false, failed = false) {
    rows.forEach(({ row, mark, status }, index) => {
      const state = index < stage || done ? "done" : index === stage ? (failed ? "error" : "active") : "waiting";
      if (row.dataset.state !== state) {
        row.dataset.state = state;
        mark.textContent = state === "done" ? "✓" : String(index + 1);
      }
      const label = { waiting: "Waiting", done: "Complete", error: "Failed", active: phase || "Processing" }[state];
      if (status.textContent !== label) status.textContent = label;
    });
  }

  return {
    reset() {
      stage = -1;
      message(error);
      caption.textContent = "Submitting assessment…";
      render();
    },
    update(status, id) {
      const index = stages.findIndex(([name]) => name === status?.step);
      if (index >= stage) stage = index;
      const phase = { accepting: "Accepting", processing: "Processing", submitting: "Submitting" }[status?.phase];
      render(phase);
      const text = index >= 0 ? stages[index][1] + " · " + (phase || "Processing") : "Assessment queued · " + id;
      if (caption.textContent !== text) caption.textContent = text;
    },
    complete() {
      render(undefined, true);
      caption.textContent = "Assessment complete.";
    },
    fail(reason) {
      render(undefined, false, true);
      message(error, reason);
      caption.textContent = "The assessment could not finish.";
    },
  };
}
