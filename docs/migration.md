# Architecture migration: differences, decisions and fixed status

Snapshot: **2026-12-11** · Branch: **`feat/marouane-unified-framework`**

**The migration is not finished.** The existing application still runs through
`backend/main.py`. The independent `arch/` framework has implemented and tested
runtime components, but it is not yet the application's production execution path.
The last full validation is **531 passing tests**; the command is listed below.

This report records what exists, why it changed and what remains. Keep the milestone
IDs below fixed: update their status instead of regrouping unfinished work into a
new count each time. “Implemented” means that component exists with behavior tests;
it does not mean the entire product has migrated.

## What we are migrating, and why

The original application executes a fixed audit pipeline directly from its API.
We are moving toward a reusable execution framework in which the orchestrator
chooses work, workers communicate through streams, unit owners supply calculations,
and versioned resources supply the rules. The interface should submit work and
observe progress without knowing internal worker or queue routes.

The objective is independent development and execution of matching, scoring,
treatment/audit planning and export units, including multiple queued generations.
It is an architecture change, not permission to implement or replace colleagues'
missing algorithms. Existing calculation semantics are retained in the earlier
backend refactor; the new generic runtime does not import those algorithms.

| Responsibility | Original application | Target framework / migration destination |
| --- | --- | --- |
| API entry and pipeline control | `backend/main.py`, direct `run_pipeline` calls | Generic API/control adapters feeding coordinator and workflow core |
| Information-system input and domain schemas | Previously `backend/models/schemas.py`; now split under `backend/contracts/` | Module codecs/adapters and centrally categorized `arch/models/`; domain wiring remains pending |
| Threat matching | `backend/pipeline/stage2_threats.py` | Owner-provided processing adapter, invoked through a computation runner |
| Risk scoring | `backend/pipeline/stage3_risk.py` | Owner-provided processing adapter with explicit pinned rules |
| Treatment and audit planning | `backend/pipeline/stage4_rtp.py` | Owner-provided processing adapter with explicit policy inputs |
| PDF / Excel rendering | `backend/exporters/` | Export unit returns artifact data/reference; runtime handles publication/storage boundaries |
| Rule resources | Stage loaders and Python constants; YAML catalogues in `knowledge_base/` | Versioned resource views, pinned snapshots and per-delivery rules bindings |
| Persistence | `backend/storage.py` stores assessments/input for the existing API | Separate `arch/backend/storage/sqlite.py` stores execution state, action records and transaction receipts |
| Frontend | `frontend/` currently contains only a placeholder | Marouane's interface connected to the generic API and progress/result flow |

### Three distinct parts currently coexist

1. **Original application path — still active.** It already has live Stages 1–4,
   input validation, deterministic scoring, treatment/audit cards, PDF/Excel
   exporters and SQLite assessment persistence. It was not an empty project.
2. **Earlier backend contract/dataset refactor — implemented in this branch.**
   Shared models were extracted to `backend/contracts/`, imports/tests updated,
   mock loading moved to `backend/fixtures/`, and `backend/datasets/` plus a manifest
   and content-addressed snapshots were added. This retains Pydantic domain
   validation. The removed `backend/models/` imports have no compatibility shims.
3. **Independent target architecture — `arch/`.** It uses one central
   `arch/models/` tree categorized by meaning, with field-only frozen data and
   separate behavior/interfaces. It intentionally does not import the old
   `backend.*` runtime. The earlier per-area `models/` layout is not the final
   layout for this architecture.

The dataset provider is available on the earlier backend side. Neither the old
pipeline nor the new runners are automatically converted into owner-specific
resource-backed modules just because those contracts/provider exist.

## What the first architecture did not address

These are gaps in a common reusable execution architecture, not claims that the
existing stage functions or exporters did not work.

| Gap in the original path | Why it matters | What the new architecture provides / still needs |
| --- | --- | --- |
| API directly assembles a fixed stage sequence | Execution and business-stage integration are tightly connected | Pure workflow core and async coordinator implemented; API/control wiring pending |
| No common send/receive/transfer boundary for all units | Each unit otherwise needs its own communication conventions | Generic worker, request/data envelopes and injected queue ports implemented |
| No uniform unit input/process/output adapter | Team members cannot plug in modules through one execution pattern | Computation worker and runner adapter implemented; actual GRC module adapters pending |
| A large shared schema module and models declared beside stage behavior | Ownership and dependency boundaries were unclear | Earlier model extraction implemented; target `arch/models/` is central and field-only |
| Rules partly loaded by stages or encoded in Python constants | Reproducing a calculation requires knowing its exact policy inputs | Earlier dataset snapshots/provider implemented; resource completion and target wiring pending |
| Assessment storage did not represent pending runtime effects | Saving a result does not recover an interrupted dispatch | Atomic execution-state/outbox/receipt storage implemented separately |
| No shared attempt correlation, retry or deadline state machine | Late messages and retries can update the wrong attempt | Core result/completion matching, deduplication, retry limits/delays and timeout decisions implemented |
| No common lazy-start and per-message stop lifecycle | Duplicate workers or cancellation of an entire backlog becomes possible | Local supervisor and runner implemented; distributed/durable ownership is not provided |
| No durable delivery reconciliation contract | A crash after send but before acknowledgement can cause a duplicate send | Dispatcher/effect contracts and recovery backend implemented; production transport evidence/fencing still pending |
| No common generic progress/result API implementation | UI would have to understand execution internals | API models/protocol exist; backend adapters, history and UI integration pending |

The original application **already used SQLite**. The change is the persistence
boundary and stored execution information, not the introduction of a database.
Likewise, existing YAML catalogues and live stages are retained rather than
described as missing functionality.

## Target responsibilities and current implementation

| Area | Responsibility | Present implementation / boundary |
| --- | --- | --- |
| Orchestration | Select phases, destinations, retries, deadlines and cancellation decisions | `arch/backend/orchestrator/core.py`; pure decisions, no worker/DB calls |
| Runtime coordination | Load state, apply a command and commit with revision checks | `coordinator.py`; bounded conflicts and exact uncertain-transaction replay |
| Queuing / streams | Keep each worker's requests paired with keyed payloads | Generic worker + queue interfaces; production persistent queue adapters remain pending |
| Computation | Decode input/rules, call the owner's processor, encode output and emit lifecycle data | Generic computation worker + attempt-scoped runner; no GRC algorithms added |
| Dispatch | Claim committed actions and invoke explicit effects | `dispatcher.py`; lease renewal, evidence validation and acknowledgement recovery |
| Supervision | Lazy startup, one consumer per local worker, backlog processing and per-delivery stop | `supervisor.py`, `runner.py`; local in-memory lifecycle/context registry |
| Dataset/resources | Declare and pin each module's rules/policies | Earlier file provider and manifest exist; target resource resolver and missing policies remain pending |
| Persistent execution storage | Commit state, action records, completion evidence and receipts atomically | Dedicated SQLite adapter; it does not persist communication streams or supervisor bindings |
| Interface / API | Submit input, observe progress, cancel and obtain artifacts | Contracts exist; application-facing runtime adapters and frontend cutover remain pending |

State notifications are ordinary data envelopes. A stream is the request queue
plus its keyed data queue, not an additional dedicated state queue. Workers use
explicit destinations; the orchestration core decides routes. Computational units
use receive/process/send and do not choose the next workflow phase or transfer it.

## Fixed migration checklist

Do not rename, merge or renumber these milestones to hide completed progress.
Future implementation can add subchecks under the same milestone ID.

| ID | Deliverable | Status at this snapshot | Evidence / completion condition |
| --- | --- | --- | --- |
| M01 | Central target models and generic interfaces | **Implemented** | `arch/models/`, `arch/interfaces/`; field-only model checks |
| M02 | Generic communication worker and stream behavior | **Implemented** | Correlated request/data send, consuming receive, explicit transfer and rollback tests |
| M03 | Generic computation lifecycle | **Implemented** | Injected processor/codec, rules input, result and lifecycle output; no owner algorithms added |
| M04 | Pure workflow orchestration core | **Implemented** | Graph validation, dependency advancement, actual receipts, retries, cancellation and timeout decisions |
| M05 | Execution persistence contract and SQLite adapter | **Implemented** | Atomic state/action/completion/journal commits, revision conflicts, leases and restart tests |
| M06 | Runtime coordinator | **Implemented** | Command handling, atomic action feedback and uncertain-write resume |
| M07 | Dispatcher backend | **Implemented** | Claimed action execution through an injected provider, heartbeat, proof checks and recovery |
| M08 | Local supervisor and computation runner | **Implemented** | Lazy single startup, per-message rules, queue draining, scoped stopping and actual thread joining |
| M09 | Production effect provider | **Pending** | Connect transport/supervisor/projection; retain real publication identity/evidence and fence older publishers |
| M10 | API/control workers and runtime scheduling | **Pending** | Receive commands/observations, buffer early feedback, deliver Tick commands and expose generic API/history |
| M11 | Durable streams and supervisor delivery contexts | **Pending** | Persistent ingress, rules bindings, cancellation tombstones and crash-safe handoff/staging |
| M12 | Resource and owner-module integration | **Partial** | Earlier dataset provider ready; actual unit adapters, remaining policy resources and artifact storage wiring needed |
| M13 | Frontend and application cutover | **Pending** | Interface uses new API; actual GRC workflows/units registered; entrypoint switched deliberately |
| M14 | Production-path acceptance and recovery verification | **Pending** | Real team modules, multiple jobs, restart/reconciliation and cancellation across the integrated application |

M07 and M08 were completed after the first progress discussion. The old repeated
“four areas left” descriptions grouped partially finished work too broadly; this
checklist replaces that changing count. M09 is the next implementation target.

## What we discovered while building the new architecture

| Finding | Decision / consequence |
| --- | --- |
| Queued is not processed, and an acknowledged action is not a finished audit | Keep communication receipts, attempt activity and core execution states separate |
| A result and its completion event can arrive in either order | Require both matching data ID and result-message ID before advancing dependencies |
| Transfer creates a new actual message ID | Store its returned receipt; bind rules and Stop to that actual ID, not the source message |
| The same data/correlation may appear in several deliveries | Pair queues and bind rules by delivery identity; never use last-used/global rules |
| Successful receive removes queue entries | A future durable handoff must cover consumed input; reading/deleting a queue entry does not delete an artifact file |
| Separate queues have failure/rollback contracts, not automatic crash atomicity | Do not advertise persistent/exactly-once delivery from the in-memory queue examples |
| A decision can be saved while its external effect has not happened yet | Save state and pending actions atomically, then claim/execute effects |
| A send response and a database response can each be lost independently | Reconcile an uncertain effect; replay the exact transaction for an uncertain commit; do not blindly send again |
| An expired lease does not prove no publication occurred | Reclaimed actions enter reconciliation; tokens/generations fence storage writes only |
| Cancelling an asyncio waiter does not stop a synchronous thread | Track/join the actual hook work and block future sends before declaring quiescence |
| Unit-owned async hooks may hide detached work | Their owners must await/clean up nested work; an outer runner cannot prove arbitrary detached activity ended |
| The generic computation worker receives input inside `run` | A runner must hand over the consumed delivery exactly once instead of consuming a second queued input |
| A sleeping consumer and a new worker are different things | Keep one initialized consumer awaiting input; do not spawn another for every message |
| Late bindings can race destructive receive, especially for transfer | Prebind/coordinate publication or stage durably; the local in-memory wait is not a restart guarantee |
| Local cancellation reports cannot prove another process ended | Keep instance-scoped tracking; add durable ownership/fencing before production claims |
| A structural Protocol check only verifies members exist | Test behavior separately; interfaces and field-only DTOs alone do not enforce guarantees |

## What remains intentionally outside the completed framework work

- **Team algorithms.** Matching, scoring, treatment/audit decisions and PDF/Excel
  rendering remain owned by their respective colleagues. The framework standardizes
  invocation, communication, rules and state; it does not fill their missing logic.
- **Policy completion.** Available earlier resources are threats, mapping rules
  and controls. Dedicated scoring, treatment, enrichment and export policy
  resources are still owner-supplied; the provider does not invent them.
- **Optional AI.** The original `stage5_llm.py` is empty. This work has not added an
  AI engine or made scores LLM-generated. The existing deterministic scoring rule
  remains; any future narrative enrichment is a separate owner-provided unit.
- **Production providers.** Integration tests use explicit test effect providers.
  They demonstrate component interoperability, not a deployed production transport,
  durable binding registry, distributed supervisor or artifact service.

| Team member | Retained responsibility |
| --- | --- |
| Marouane | Interface and agreed shared architecture work on this feature branch |
| Wa2il | Orchestrator/runtime integration using the shared framework |
| Oukili | Threat matching logic and its module/rules adapter |
| Yusef | Threat scoring logic and scoring policy/adapter |
| Walid | Treatment plan and audit plan logic/policies; optional enrichment if adopted |
| Aitssi | PDF/Excel renderer logic and export adapter |

These describe ownership from our discussion, not reassignment of teammates' tasks.

## Validation and limits

Run from the repository root:

```bash
python -m pytest -q tests arch/tests/core.py arch/tests/recovery.py arch/tests/cancellation.py arch/tests/timeouts.py arch/tests/storage.py arch/tests/sqlite.py arch/tests/coordinator.py arch/tests/dispatcher.py arch/tests/execution.py arch/tests/supervisor.py arch/tests/lifecycle.py arch/tests/api.py arch/tests/worker.py arch/tests/computation.py
```

The current full run has **531 passed**, including the earlier application's
regressions and architecture contract/behavior checks. It covers queue consumption,
typed lifecycle output, graph dependencies, late/duplicate messages, retries and
timeouts, SQLite rollback/CAS/leases/reopen, lost responses, dispatcher recovery,
lazy startup, message-specific rules, real synchronous-thread cancellation and an
integrated two-unit pipeline.

The integrated calculations are test examples, not the team's migrated GRC units.
Tests use temporary architecture databases; no new production architecture database
is configured by this document. Passing component tests does not complete M09–M14.
The current suite also reports an existing FastAPI/Starlette/httpx deprecation warning.

Detailed reference: [target architecture](../arch/README.md),
[earlier backend contract refactor](contracts.md),
[earlier dataset provider](datasets.md).
