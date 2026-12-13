const wait = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));

async function json(url, options, awaitingResult = false) {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(12000) });
  if (awaitingResult && response.status === 404) return null;
  const body = await response.json();
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "The server could not process this request.";
    throw new Error(detail);
  }
  return body;
}

export async function runJob(operation, payload, onStatus = undefined) {
  const { job_id: id } = await json("/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ operation, payload }),
  });
  const url = "/jobs/" + encodeURIComponent(id);
  if (onStatus) onStatus(null, id);
  const deadline = performance.now() + 300000;
  while (performance.now() < deadline) {
    const result = await json(url + "/result", undefined, true);
    if (result?.kind === "error") throw new Error(result.message || "The job could not complete.");
    if (result?.kind === "result") return result.payload;
    if (onStatus) onStatus(await json(url + "/status"), id);
    await wait(400);
  }
  throw new Error("The job is still running. Its ID is " + id + ".");
}

export function download(file) {
  const bytes = Uint8Array.from(atob(file.content_base64), character => character.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: file.content_type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = file.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
