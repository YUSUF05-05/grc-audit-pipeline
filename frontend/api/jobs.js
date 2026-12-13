const PROGRESS_STEPS = ["assess", "match", "score", "treat", "assemble"];

function formatApiError(body, fallback) {
  if (!body || body.detail === undefined) return fallback;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    return body.detail
      .map(err => {
        const loc = Array.isArray(err.loc) ? err.loc.join(".") : "";
        return loc ? `${loc}: ${err.msg}` : err.msg || String(err);
      })
      .join(" | ");
  }
  return fallback;
}

async function requestJson(url, options) {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(30000) });
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    throw new Error(formatApiError(body, `Request failed with status ${response.status}.`));
  }
  return body;
}

export async function runAssessment(payloadOrRaw, { isYaml = false, onStatus } = {}) {
  let stepIndex = 0;
  let timerId = null;

  if (onStatus) {
    onStatus({ step: PROGRESS_STEPS[0], phase: "processing" }, "POST /api/v1/assessments");
    timerId = setInterval(() => {
      if (stepIndex < PROGRESS_STEPS.length - 1) {
        stepIndex += 1;
        onStatus({ step: PROGRESS_STEPS[stepIndex], phase: "processing" }, "pipeline");
      }
    }, 120);
  }

  try {
    return await requestJson("/api/v1/assessments", {
      method: "POST",
      headers: {
        "Content-Type": isYaml ? "application/x-yaml" : "application/json",
      },
      body: isYaml ? String(payloadOrRaw) : JSON.stringify(payloadOrRaw),
    });
  } finally {
    if (timerId !== null) clearInterval(timerId);
  }
}

export async function listAssessments() {
  return requestJson("/api/v1/assessments");
}

export async function fetchAssessment(assessmentId) {
  return requestJson(`/api/v1/assessments/${encodeURIComponent(assessmentId)}`);
}

export async function downloadExport(assessmentId, format) {
  const safeId = encodeURIComponent(assessmentId);
  const response = await fetch(`/api/v1/assessments/${safeId}/export/${format}`, {
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) {
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new Error(formatApiError(body, `Could not export ${format.toUpperCase()}.`));
  }

  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const filename = match ? match[1] : `auditflow_${assessmentId}.${format}`;

  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
