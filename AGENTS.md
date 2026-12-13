# AuditFlow GRC agent guide

Read [README.md](README.md) for the architecture and current workflow. The local resume keyword is `AUDITFLOW-RESUME`. Use the teammate’s assignment to pick the relevant row below and work within that scope.

## Team ownership

| Owner | Work and starting point |
| --- | --- |
| **Marouane** | Owns the guided assessment UI, progress, results, and export interactions. Work in `app/frontend/ui/` and use the HTTP boundary in `app/frontend/handler/`. The Handler worker and its `start()` already exist. See [the assessment workflow](README.md#assessment-and-ui). |
| **Ouail (Wa2il)** | Owns orchestration and integration, including worker registrations and workflow routing. The original Stage 1 ingestion, pipeline assembly, and assessment storage are in `backend/pipeline/stage1_ingest.py`, `backend/main.py`, and `backend/storage.py` on `dev`. Use `app/backend/orchestrator/` for current routing and `model/backend/system/` and `model/backend/graph/` for canonical models. |
| **Loukili** | Owns threat matching and its YAML mapping. The [matching worker](app/backend/matching/) returns scenarios using `dataset/threats.yaml` and `dataset/mapping.yaml`. The Stage 2 reference tests are in `tests/test_stage2_threats.py` on `dev`. |
| **Youssef** | Owns deterministic risk scoring, severity, heatmap, and pre-treatment summary. The [scoring worker](app/backend/scoring/) implements `score`. It needs both the system input and matched scenarios. The original rules are in `docs/scoring_rules.md` on `dev`. |
| **Walid** | Owns the Risk Treatment Plan, Control Audit Cards, and post-treatment summary. The [treatment worker](app/backend/treatment/) reads `dataset/controls.yaml` and returns the plan and cards together. The reference tests are in `tests/test_stage4_rtp.py` on `dev`. |
| **Ait Ssi** | Owns the [PDF](app/backend/conv/pdf/) and [Excel](app/backend/conv/excel/) workers. The existing renderers consume a completed assessment. The workers return the rendered bytes as Base64 in the job result. |

## Worker integration

1. Start from the owner’s existing input and output models. Shared fields live in `model/`, explicit checks in `contracts/`, interfaces in `interface/`, and worker behavior in `app/`. Dataset files stay in the root `dataset/` folder.
2. Implement `input(request, payload)`, `process(prepared_input, rules=None)`, and `output(result)` in the worker package. `input()` validates and prepares the domain data and any required local rules. `process()` uses the owner’s existing algorithm. `output()` produces the JSON-compatible result used by the next step. The generic runner invokes `process(prepared_input)`, so the worker prepares or owns its rules.
3. Expose the module’s `start()` from its `__init__.py` and delegate to `app.src.worker.start()` with its worker name and operation map. Follow the existing matching and treatment launchers. Keep new Python filenames descriptive and single-word where practical. Package public imports through `__init__.py`.
4. Register the worker with Supervisor using its `Registration`, supported operation names, and launcher. Orchestrator Control owns the route and Core decides the next step. Workers communicate through their inbox and the shared main queue. Publish addressed data before any request that references it.
5. Keep progress (`accepting`, `processing`, `submitting`) separate from the final outcome (`result` or `error`). The generic controller emits these messages. The SQLite worker handles database operations. The browser uses the HTTP routes for job submission, status, and results.

Use `python -m app` to launch the browser UI and backend. The original implementations, tests, and fixtures are in Git at `dev` (`13bc349`). Use those to compare outputs for the assigned module. An empty legacy Stage 5 file represents a placeholder, so the current scope has no AI enrichment.

Before working on a teammate branch, inspect the current branch and Git status. Read another branch through its refs or an isolated checkout when you need to compare code. The active working tree may contain architecture changes beyond the last pushed commit.
