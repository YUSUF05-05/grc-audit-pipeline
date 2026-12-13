# AuditFlow GRC

AuditFlow turns a description of an information system into a risk assessment, a Risk Treatment Plan, and Control Audit Cards. An analyst describes the system in a guided form, follows the assessment’s progress, reviews the risk register and heatmap, then exports the assessment as PDF or Excel.

## Run AuditFlow

From the repository root, run AuditFlow with the project's virtual environment.

```sh
.venv/bin/python -m app
```

On a fresh checkout, create the environment with `python -m venv .venv` and install the dependencies with `.venv/bin/python -m pip install -r requirements.txt`.

Open [AuditFlow on localhost](http://127.0.0.1:8000). Startup launches the orchestrator first and then the frontend server. SQLite uses `~/.local/share/auditflow/audit.sqlite3` by default. Set a different address or database with `--host`, `--port`, or `--database`. Press Ctrl+C to stop the server and drain accepted backend jobs.

## Process architecture

![AuditFlow process architecture showing the frontend, shared queues and data pool, orchestrator threads, independent workers, dataset, and SQLite](docs/architecture.png)

The browser UI is served by the frontend process. Its HTTP routes pass requests to the Handler thread, which exchanges messages with the orchestrator. Startup and the shared resources live in `app/main.py`.

| Component | Responsibility |
| --- | --- |
| **HTTP and Handler** | The HTTP routes accept jobs and query progress or results. The Handler runs `input()`, `process()`, and `output()` on its own thread. Its inbox carries local submissions and replies from the orchestrator. |
| **Orchestrator Control** | Reads the main request queue, admits jobs, owns routing, and correlates worker messages by job and request ID. It sends replies to the original caller. |
| **Orchestrator threads** | API interprets status and result queries. Core decides the next workflow step. Event prepares database writes. Transmit stores payloads and publishes messages. Supervisor registers workers, creates their inboxes, starts them on demand, and joins them at shutdown. |
| **Computation workers** | Each worker process owns a controller and a computation thread. Matching, treatment, and SQLite use the same generic worker runtime. |
| **Shared data pool and SQLite** | The in-memory pool carries addressed JSON payloads between processes. The SQLite worker persists job progress and final outcomes. |

Control starts API, Core, Event, Transmit, and Supervisor before reading the first request. Those threads wait idle until Control calls them. Control waits for each short component call to return. While computation runs in a worker process, Control can continue handling messages on its main queue.

## How a worker handles a request

![Worker sequence showing the orchestrator, worker controller, computation thread, and shared data pool exchanging work, progress, and results](docs/worker.png)

1. Transmit stores the payload first and then publishes a `Request` containing its `data_id`. The `Data` entry records its source and destination. The recipient checks those fields when it reads the payload.
2. Control sends the request to the target worker’s inbox. Supervisor starts that worker when needed and reuses its running process. Its controller consumes each request and wakes the computation thread.
3. The computation thread runs the unit’s `input()`, `process()`, and `output()` methods. The controller publishes `accepting`, `processing`, and `submitting` progress and sends a separate result or error.
4. Control forwards work to the next step or returns the final reply. Event turns progress and final outcomes into writes for the database worker. Graceful shutdown drains accepted jobs and outstanding database writes before Supervisor joins the workers.

## Assessment and UI

The assessment workflow is **input validation and system graph → threat matching → risk scoring → treatment and audit cards → completed assessment**. PDF and Excel consume a completed assessment.

| Area | Current state |
| --- | --- |
| Matching | `match` loads `threats.yaml` and `mapping.yaml` and returns matched scenarios. |
| Treatment | `treat` loads `controls.yaml` and returns the treatment plan and audit cards. The existing post-treatment summary helper is available. |
| SQLite | `save_progress`, `save_result`, `get_status`, and `get_result` are available through the database worker. |
| Scoring | `score` accepts the system and matched scenarios. It returns evaluated risks, a 4×4 heatmap, and the pre-treatment summary. |
| PDF and Excel | `export_pdf` and `export_xlsx` take a completed assessment and the requested format. Results include the filename, MIME type, byte count, and Base64-encoded file content for JSON transport. |
| Assessment routing | `assess` accepts the canonical system JSON. Core passes the relevant outputs to each worker, and the audit worker assembles the completed assessment. |
| Browser UI | The guided form collects organization, business processes, assets, data flows, controls, and risk appetite. The UI builds JSON from those fields. The backend validates it before processing. |

The browser uses `POST /jobs`, `GET /jobs/{job_id}/status`, and `GET /jobs/{job_id}/result`. The flow is **New assessment → Progress → Results → Export**.

## Repository map

| Location | Contents |
| --- | --- |
| [`app/backend/`](app/backend/) | Orchestrator and business workers |
| [`app/frontend/`](app/frontend/) | HTTP routes, Handler, and the place for the browser UI |
| [`app/src/`](app/src/) | Generic worker runtime, queue and pool implementations, and shared code |
| [`interface/`](interface/) and [`model/`](model/) | Shared interfaces and categorized data models |
| [`contracts/`](contracts/) and [`dataset/`](dataset/) | Validation checks and the original YAML resources |

To resume the design conversation with your local notes, use **`AUDITFLOW-RESUME`**. For team ownership and worker integration, read [AGENTS.md](AGENTS.md).
