# Architecture contracts and workers

This component is built independently in `arch/`. It does not modify or invoke
the existing pipeline, domain modules, orchestrator or dataset provider.

See [migration differences and fixed status](../docs/migration.md) for what has
been completed, why the architecture changed and what still blocks application
cutover. This reference describes the target components, not a finished migration.

```text
arch/
  backend/worker/generic.py     Async send, recv and transfer behavior + validation
  backend/worker/computation.py Reusable input/process/output lifecycle
  backend/orchestrator/core.py  Workflow, retry, timeout and confirmed stop decisions
  backend/orchestrator/coordinator.py Async load/decide/commit and feedback application
  backend/orchestrator/dispatcher.py Leased effect execution and acknowledgement recovery
  backend/orchestrator/supervisor.py Local lazy consumers and per-delivery stopping
  backend/orchestrator/runner.py Attempt-scoped computation adapter and hook tracking
  backend/orchestrator/units.py  Registration/binding/delivery/activity validation
  backend/orchestrator/effects.py Pure context/evidence checks and stable feedback IDs
  backend/orchestrator/validation.py Pure workflow/envelope/feedback validation
  backend/storage/sqlite.py     File-backed atomic state/action storage and leases
  backend/storage/codec.py      Versioned JSON for explicit architecture model types
  backend/storage/validation.py Persistence write/feedback/ownership validation
  interfaces/worker.py          Shared send/recv/transfer communication contract
  interfaces/api.py             Generic submission/query/cancellation/event contract
  interfaces/core.py            Synchronous state/command-to-decision contract
  interfaces/coordinator.py     Runtime command, completion and uncertain-write port
  interfaces/dispatcher.py      Claim one action and recover pending execution
  interfaces/effect.py          Execute explicit effects or reconcile uncertainty
  interfaces/supervisor.py      Lazy registration, startup, binding and attempt stopping
  interfaces/runner.py          Per-delivery computation lifecycle/cancellation adapter
  interfaces/storage.py         Atomic state/outbox commits and fenced action leases
  interfaces/queue.py           Request/data queue ports for injected adapters
  interfaces/computation.py     Unit-supplied processing hook
  interfaces/codec.py           Unit-supplied decoding and encoding hooks
  models/
    api/
      submission.py            Operation, correlation and optional idempotency key
      acceptance.py            Receipt for a recorded submission
      state.py                 Execution state vocabulary
      status.py                Current state, optional progress and cancellation intent
      result.py                Available opaque output envelopes
      cancellation.py          Receipt for recorded cancellation intent
      error.py                 Structured API rejection data
      event.py                 Observed event with a request-scoped history cursor
    worker/generic.py           Worker identity + its assigned stream
    worker/computation.py       Module identity and expected input/output contracts
    stream/generic.py           Stream ID + request/data queue bindings
    message/
      request.py               Delivery operation, IDs and correlation context
      metadata.py              Data description, schema/version, format and hash
      data.py                  Metadata + bytes OR an external storage reference
      delivery.py              Received request, payload and communication receipt
      receipt.py               Queued/received status, never processing completion
      state.py                 Per-request computation lifecycle event fields
    orchestrator/
      source.py                Submission or upstream-phase input selector
      policy.py                Attempt limits, retry delay and timeout values
      phase.py                 Unit configuration, rules, input and dependencies
      workflow.py              Versioned phase graph and selected output phases
      progress.py              Phase task state vocabulary
      error.py                 Internal structured error data
      task.py                  Phase attempt, receipts, results, stop identity/errors
      state.py                 Execution, cancellation intent/reason and revision
      observation.py           Delivery with an optionally decoded state event
      start.py                 Start command with selected workflow and input
      observe.py               Result/state observation command
      cancel.py                Cancellation intent command
      retry.py                 Explicit phase retry command
      tick.py                  Deadline/retry evaluation command
      outcome.py               Runtime dispatch/cancellation/failure feedback
      dispatch.py              Explicit send action
      transfer.py              Explicit forwarding action
      stop.py                  Stop one execution attempt
      finish.py                Terminal execution outcome
      decision.py              Proposed state replacement and pending actions
    storage/
      transaction.py           Replayable decision + optional effect completion
      completion.py            Action lease + confirmed phase feedback
      commit.py                Durable transaction receipt
      conflict.py              Expected/actual execution revision mismatch
      error.py                 Structured storage rejection/failure
      status.py                Pending, claimed and completed action states
      record.py                Ordered durable action and confirmed outcome
      lease.py                 Owner, token, generation, expiry and recovery mode
    runtime/
      result.py                Committed/unchanged/rejected/pending coordination
      error.py                 Runtime coordination/configuration rejection data
    dispatcher/
      configuration.py         Executor owner ID and lease duration
      evidence.py              Effect confirmation/absence/uncertainty by claim
      result.py                One action's completion/release/recovery result
      error.py                 Dispatcher rejection data
    supervisor/
      registration.py          Computation, reply destination and rule contract
      binding.py               Actual delivery header + pinned rules/action identity
      state.py                 Registered/starting/idle/busy/failed/stopped vocabulary
      status.py                Instance-scoped worker lifecycle snapshot
      attempt.py               Delivery activity and explicit quiescence
      error.py                 Supervisor/runner rejection data
  tests/worker.py               Focused behavior tests, run explicitly
  tests/computation.py          Computation lifecycle and integration tests
  tests/api.py                  API data/interface contract checks and examples
  tests/core.py                 Core contracts, feedback and dependency decisions
  tests/recovery.py             Failure, delayed retry and attempt isolation checks
  tests/cancellation.py         Cancellation confirmation, races and failure cleanup
  tests/timeouts.py             Deadlines, timeout stops and safe retry eligibility
  tests/storage.py              Persistence model/interface contract checks
  tests/sqlite.py               SQLite atomicity, concurrency and restart recovery
  tests/coordinator.py          Conflict/replay races and core/storage/worker integration
  tests/dispatcher.py           Dispatcher/effect contract and model checks
  tests/execution.py            Dispatcher leases, recovery and real-worker pipeline
  tests/supervisor.py           Supervisor/runner model and interface checks
  tests/lifecycle.py            Startup, rule isolation, real thread stopping and pipeline
```

Data models are frozen, field-only dataclasses; state enums declare only
state constants. There are no functions, explicit methods, validators or queue /
storage operations in `models/`. Runtime validation is performed by backend
implementations. Domain decoding belongs to the receiving unit.

## Generic API contract

`APIInterface` is an external application port, independent of HTTP, AuditFlow,
worker implementation and orchestration policy. No API backend or endpoint is
implemented in this step. A future API worker/adapter will validate commands,
record them and communicate with the orchestrator through the shared worker port.

| Operation | Contract |
| --- | --- |
| `await submit(req, data)` | `Submission` + existing `Data` -> `Acceptance` or `APIError` |
| `await status(requestId)` | Recorded `Status` or `APIError` |
| `await result(requestId)` | `Result` with available output envelopes, or `APIError` |
| `await cancel(requestId, reason)` | `Cancellation` receipt or `APIError` |
| `events(requestId, after=0)` | Async iterator of `Event` items, or one terminal `APIError` |

Submissions identify an operation and correlation context. They contain no
worker, stream or queue routing fields; those are determined by the orchestrator.
The payload reuses the existing `Data` model with bytes or a storage reference.
Different operations and units can use different content schemas.

Acceptance means the operation and payload were recorded for execution, not that
a phase was run or a transport message was consumed. Request IDs identify API
executions; internal worker message IDs identify individual deliveries. An optional
idempotency key lets a caller retry submission without creating another execution:
equivalent reuse returns the original acceptance; conflicting reuse returns an
error. Persistence and idempotency enforcement are requirements for the future
implementation, not behavior of these field-only models.

Execution states are accepted, queued, running, completed, failed and cancelled.
These describe the submitted operation, not whether a worker is sleeping or awake.
Progress is optional (0-100 when known); it must not be fabricated. Result outputs
may be empty or partial before the enclosing request reaches a terminal state.
Cancelling returns a receipt for recorded intent; status may remain running with
`cancellation_requested=True` until the orchestrator confirms cancellation.

Events are read-only observations of recorded history. Their positive sequence
is ordered per API request and is distinct from a computation's local state-event
sequence. Each subscriber supplies its own nonnegative exclusive `after` cursor.
Multiple subscribers must not remove messages from the control worker's stream
or interfere with each other's cursors. `events` is declared as returning an
async iterator so an implementation can use an async generator directly:

```python
async for item in api.events(request_id, after=last_sequence):
    ...
```

Expected rejections use the field-only `APIError` model, without HTTP status codes
or exception methods. A rejected subscription yields one error and ends. Unexpected
implementation errors and cancellation may propagate. Implementations must enforce
nonempty identifiers, timezone-aware dates, state/value consistency, cursor ranges,
data validity, operation registration and supported contract versions. Dataclasses
and runtime protocol checks do not perform these validations.

## Orchestrator core contract

`CoreInterface` declares one synchronous, side-effect-free decision operation:

```text
decide(current_state, command, now=runtime_clock)
    -> Decision(expected_revision, replacement_state, actions, optional_error)
```

The core has no queue client, database, worker instance, supervisor, sleep or HTTP
dependency. It does not call send/recv/transfer or run a unit. Runtime supplies a
timezone-aware clock value; reapplying identical state/command/clock inputs must
produce the same decision and action IDs. Start, dispatch feedback, lifecycle
observations, result matching, dependency advancement, bounded retries,
cancellation and execution timeout decisions are implemented. The coordinator
below applies these decisions to storage. The dispatcher executes committed
actions through an injected effect provider; concrete effect/supervisor integration
remains a subsequent component.

### Implemented start decisions

`arch.backend.orchestrator.core.OrchestratorCore(sender_id)` implements
`CoreInterface`. The sender ID is runtime-supplied communication identity data,
not a reference to a worker object.

```python
from arch.backend.orchestrator.core import OrchestratorCore

core = OrchestratorCore(sender_id="control-worker")
decision = core.decide(None, start_command, now=runtime_clock)
# Runtime must commit the replacement state and pending actions before delivery.
```

On a valid Start with absent state, the implementation:

1. Validates command IDs and the supplied aware clock.
2. Validates the workflow, payload envelopes and execution policies.
3. Creates deterministic logical task IDs, ordered by phase ID.
4. Leaves dependent phases blocked and selects dependency-free phases as ready.
5. Returns a Dispatch for each ready phase, with stable action/message IDs,
   explicit sender/target and the original data/rules envelopes.
6. Proposes revision 1 with those tasks marked DISPATCHING (attempt 1) and
   overall request state QUEUED. This means scheduling intent, not proof that
   anything reached a worker. Dispatch receipts are not yet available.

The graph validation rejects unknown/self/duplicate dependencies and cycles,
unknown/duplicate outputs, conflicting configurations for the same worker ID,
and incompatible schema/version connections. A phase input taken from another
phase must declare that source as a direct dependency. Submission sources may
also wait on dependencies while consuming the original input. Graph traversal
is iterative so deep graphs do not require recursive calls.

Policies require positive integer attempt limits, finite nonnegative retry delays,
and positive finite timeouts when supplied. Input/rule envelope shape, metadata,
inline byte count and supplied checksum are validated. Referenced content is never
opened here, and payloads are not decoded into domain objects. Reused data IDs
must describe the same envelope. Workflow/dependency collections must be tuples.

Repeated Start for the same request/correlation and exact workflow/input returns
the existing state with no new actions or revision. Conflicting starts and invalid
definitions return structured errors and no effects. Commands other than Start
return `state.missing` when absent. Failed starts never initialize state.

### Implemented feedback and dependency decisions

`Outcome(outcome="dispatched")` records the actual communication receipt and moves
the task from DISPATCHING to QUEUED. The receipt must match the action, input,
correlation and chosen worker. Dispatch preserves its proposed message ID;
transfer returns a new message ID, which becomes the next active attempt identity.
Replayed receipts do not dispatch or advance work again.

`Observe` accepts a received result or a decoded running/completed/failed state event.
The delivery receipt must match its request. The envelope parent and sender must
match the active dispatch; lifecycle worker/module/version and correlation must
also match. Result metadata must satisfy the declared output contract. Opaque
content/references are never decoded or opened by the core. Runtime must validate
that the decoded lifecycle value corresponds to the supplied event envelope.

Results and completion may arrive in either order. A task becomes COMPLETED only
when the completion's result data ID and result message ID match its received
result. Until then, dependent phases remain BLOCKED. Once all dependencies are
completed, the core returns Transfer for an upstream result source or Dispatch
for a submission source. It preserves the source envelope and the phase's rules.
When every phase is completed, one Finish action contains outputs in the workflow's
configured output order. Declaring selected outputs does not skip other phases.

Applied command/message IDs and lifecycle sequences prevent duplicate effects.
Unknown old attempts and late events for completed tasks leave state unchanged;
late running events cannot overwrite a recorded completion. Feedback received
before its dispatch receipt returns `dispatch.pending` without marking it seen:
runtime must buffer it, record the receipt and retry the observation. Invalid
feedback returns a structured error without changing state or generating actions.
Every accepted state change increments revision and returns the old revision for
the runtime's compare-and-swap commit.

### Implemented failure and retry decisions

`Outcome(outcome="failed")` describes a definitive dispatch failure before a
successful receipt was recorded. It requires a valid `CoreError` and no receipt.
Only errors with `retryable=True` may retry. Once delivery has been acknowledged,
the attempt reports computation failure through a correlated lifecycle event;
a transport error cannot retroactively turn that delivered attempt into a new one.
Adapters with uncertain publication outcomes must reconcile delivery themselves
before reporting a definitive failure.

Computation failure events preserve their error type/message and follow the phase
owner's configured retry policy. This generic layer does not classify domain
exceptions. Retrying computations is opt-in through `max_attempts > 1`; its default
of 1 includes the initial attempt. Unit owners must make repeated processing safe
before enabling retries. No domain algorithm or colleague-owned function is added.

An eligible failure records RETRY_WAIT, its error, event sequence and `retry_at`.
The retry clock begins at the core's supplied `now`, using elapsed seconds in UTC.
Partial result/completion fields are cleared; dependencies stay blocked. Duplicate
failure feedback does not extend the delay. `Retry(phase_id)` schedules one eligible
attempt after that delay; an early request returns `retry.pending`, and an
ineligible one returns `retry.ineligible`. `Tick` schedules all due retries in one
decision. An early/empty tick leaves state/revision unchanged. Even a zero-delay
retry requires a subsequent Retry or Tick; the core never sleeps or starts a loop.

Each retry increments the attempt number and creates a new action identity. It
returns Dispatch for the original submission or Transfer for the same upstream
result, retaining the rules snapshot. Attempt-local receipt, result, completion,
sequence, error and timer fields reset. Previous dispatch message IDs are retained
in `Task.retired_dispatch_ids`; old replies are ignored even before the new receipt
arrives. A transfer receipt may not reuse a retired attempt identity. Runtime must
still record the new actual receipt before applying its observations.

A nonretryable or exhausted failure sets the task and workflow to FAILED and
returns one failed Finish with the original error and no successful outputs.
It also returns Stop actions for other delivered attempts and cancels unstarted
phases/retry waits. A failed workflow continues accepting cleanup feedback and
late dispatch receipts so those attempts can be stopped. Its FAILED outcome stays
unchanged and Finish is not repeated. Terminal workflows cannot be retried in place.
Pending outbox effects must respect terminal execution state.

### Implemented cancellation decisions

`Cancel` records `cancellation_requested` and the first optional reason. It prevents
new dispatches, transfers and retries. BLOCKED/READY phases and RETRY_WAIT attempts
have no active computation and become CANCELLED immediately. Completed or failed
attempts retain their truthful task states. Repeated intent does not duplicate
pending Stop actions or replace the first reason.

QUEUED/RUNNING attempts become CANCELLING and return one Stop per delivery, using
the actual dispatch receipt's message ID. Two attempts sharing a worker have
different Stop identities: a stop must not terminate the entire worker loop.
`Task.stop_action_id` correlates confirmation; `stop_error` records a failed stop
without claiming that computation ended. Runtime must await actual quiescence,
including any synchronous processor thread, before confirming cancellation.

A DISPATCHING phase remains pending until runtime resolves publication. If it can
authoritatively prevent an unpublished send/transfer, it reports
`Outcome(outcome="cancelled", action_id=dispatch_action_id)` without receipt/error.
If publication already happened, it reports the actual dispatched receipt and the
core returns Stop for that message ID. A publication failure settles the attempt
without a retry. A guessed transfer message ID or a queued cancellation request
is insufficient proof. Observations still require their dispatch receipt first.

For a delivered attempt, `Outcome(outcome="cancelled", action_id=stop_action_id)`
confirms quiescence and carries no dispatch receipt/error. Dispatch acceptance is
not stop confirmation. Stop failure requires `CoreError`, leaves the task CANCELLING
and does not change computation retry budgets. A fresh Cancel command explicitly
retries only failed stop effects, with new action IDs for the same delivery;
pending stops are not repeated. This manual stop retry may also recover cleanup
of a FAILED workflow. Stale feedback for an earlier stop action is ignored.

While Stop is in flight, validated running/result/completion events remain scoped
to that attempt. A matching result/completion pair may settle it as COMPLETED;
a failure event may settle it as FAILED, without retrying. Neither case unlocks
dependents. Cancellation becomes terminal only when every accepted attempt is
settled. Then one CANCELLED Finish has no successful outputs. Cancelling an already
COMPLETED/CANCELLED workflow is a no-op. A previously FAILED workflow remains
FAILED during cleanup. A cancellation intent committed before a later computation
failure remains the request outcome once all attempts settle.

### Implemented execution timeout decisions

`Policy.timeout_seconds=None` disables a timeout. A positive timeout arms the
attempt's `deadline` from the actual dispatch receipt's `occurred_at`, using
elapsed seconds in UTC. The limit includes queue wait, processing and delivery of
the matching result/completion pair. It does not time an unresolved DISPATCHING
effect, whose actual publication is still unknown. Runtime must separately resolve
stalled/uncertain publication. A late receipt does not restart elapsed time;
running notifications, partial results and replayed receipts do not extend it.

`Tick` handles due retry waits and expired QUEUED/RUNNING attempts in one decision.
At `now >= deadline`, an expired attempt enters TIMING_OUT, records
`CoreError(code="computation.timeout", retryable=True)` and returns Stop for its
actual message ID. The request remains active, dependencies remain blocked and the
attempt count stays unchanged. Repeated ticks do not repeat the Stop. Its expired
deadline remains recorded until the attempt settles; it is not a second timer.

Stop confirmation uses the existing `Outcome(outcome="cancelled")` contract with
the stop action ID. For TIMING_OUT, this confirms quiescence and applies the timeout
failure policy; it does not mean the API request was cancelled. Only then does the
task enter RETRY_WAIT, or FAILED with a failed Finish when its attempt budget is
exhausted. The retry delay starts at the supplied confirmation clock, so a long
stop cannot cause a second attempt to overlap the first. Each new attempt starts
without a deadline and arms a fresh one from its own receipt.

While timing out, validated running events keep TIMING_OUT. A failure event or a
matching result/completion pair may prove that the attempt finished naturally;
the recorded timeout still determines recovery, and its result never unlocks a
dependent phase. Partial success is discarded on settlement. Success committed
before the timeout Tick remains successful. These races follow committed command
order, so runtime must deliver timely Tick commands; the core has no timer loop and
does not implicitly expire work when processing an observation.

A failed timeout Stop records `stop_error` and leaves TIMING_OUT, including when
no computation retries remain. `Retry(phase_id)` returns `retry.stopping` while a
stop is pending. After a stop failure, a fresh Retry explicitly reissues only that
Stop with a new action ID and the same target delivery; it does not increment the
computation attempt count. There is no automatic polling/retry loop for failed
stops. Old stop confirmations are ignored after an explicit replacement.

User cancellation can supersede pending timeout recovery. It reuses an in-flight
Stop, suppresses retries and waits for settlement as usual. A different phase's
permanent failure similarly keeps the stop while preserving the workflow's FAILED
outcome. Runtime must confirm actual quiescence, including any synchronous thread;
cancelling an asyncio waiter alone is insufficient proof that its thread exited.

API/control worker loops, durable effect execution, supervision and timer delivery
are still required for a complete orchestration runtime. SQLite persistence and
the core/storage coordinator are implemented below.

### Workflow and execution data

`Start` receives the workflow snapshot selected internally for the accepted API
operation. The client does not supply phase routes. `Workflow` contains versioned
phase definitions and output phase IDs. Each `Phase` declares a computation unit
configuration, an opaque rules envelope, an input `Source`, dependencies and
execution `Policy`. No domain rules or unit algorithms are supplied by this layer.

This initial source contract selects one envelope: either the submission or a
named upstream phase result. Dependencies determine readiness; they are not an
instruction to merge payloads. If different schemas or combined inputs are needed,
the workflow/unit owner must provide explicit preparation/conversion that produces
the declared input contract. The core must not silently relabel or rewrite bytes.
Versioned rule references/hashes are retained with the workflow snapshot; runtime
resolves and validates those rules before invoking the unit's computation worker.

`State` describes one API request, its frozen workflow/input, phase tasks, current
request state, cancellation intent/reason and revision. It reuses the existing
execution-state vocabulary.
`Task` separately tracks a phase's logical ID, current attempt number, dispatch
action/receipt, retired dispatch identities, result, completion notification,
event sequence, deadline, retry time, error and stop action/error. Worker awake/idle
status is not a phase or request state.

### Commands entering the core

All commands carry command ID, API request ID and correlation ID:

| Command | Meaning |
| --- | --- |
| `Start` | Initialize an absent request state from a selected workflow and input |
| `Observe` | Apply a result or state notification received through a worker |
| `Cancel` | Record cancellation intent |
| `Retry` | Request retry of one phase, subject to policy |
| `Tick` | Evaluate deadlines and delayed retries with the injected clock |
| `Outcome` | Apply runtime feedback for a particular phase action |

`Observation` retains the complete delivery identity. A state notification also
contains its validated decoded `ComputationState`; result content remains opaque.
Runtime validates/decode-checks the known event contract before invoking the core.
The core must correlate the envelope parent ID, sender, module/version, correlation
and state-event request ID against the active task dispatch. Late events from old
attempts and duplicate commands/messages must not advance or downgrade state.

### Actions leaving the core

| Action | Runtime responsibility |
| --- | --- |
| `Dispatch` | Ensure the chosen worker is started and send its explicit input |
| `Transfer` | Forward the selected input to the chosen worker through transfer |
| `Stop` | Cancel one identified delivery attempt, without stopping unrelated work |
| `Finish` | Persist/project the terminal request outcome and available outputs |

Dispatch/transfer carry an action ID, phase, target worker, request context, data
and rule envelope. Worker startup is an idempotent supervisor operation; the core
does not issue repeated wake-ups. Runtime injects the typed rules and chooses no
new workflow destination. Stop identifies a dispatch message/attempt, not a whole
worker process. A queued cancellation command is not confirmation of cancellation.

`Outcome` distinguishes dispatched, cancelled and failed action outcomes. A
dispatched outcome requires its actual communication receipt; cancellation means
confirmed cancellation of the identified attempt; failure carries `CoreError`.
In particular, generic transfer creates a new message ID: the core must record
the returned receipt rather than treating the source request ID as the new attempt.
Runtime must record/process dispatch outcomes before corresponding observations,
or buffer those observations until their dispatch is known.

Results and completion notifications are tracked separately, allowing their
arrival order to differ. A completion event alone must not unlock dependencies:
the referenced result ID/message must also be present, validated and matched to
the active attempt. Only then may the core mark the task completed and schedule
dependent phases. Result contents remain the computation unit's responsibility.

### Persistence and validation obligations

Runtime commits a decision's replacement state and pending action IDs together
using `expected_revision` (None for absent state). Effects execute after commit.
Conflicting revisions require reloading state and deciding again. Stable action
IDs and recorded outcomes support delivery deduplication. The persistence port
below specifies the state/outbox transaction boundary; no database or exactly-once
effect execution is implemented by these contracts.

The core implementation validates initial identities, graph, input/rule envelopes,
policies, clock, request/correlation consistency, dispatch receipts/errors,
result/completion transitions, delayed retries, cancellation confirmation and
execution timeout transitions. Finish permits terminal
execution states only. Cancellation does not become terminal merely because Stop
was emitted. Failed/rejected commands
return a structured decision error without executing effects. API adapters map
internal errors and state into the public API models.

These are contract obligations, not behavior enforced by field-only dataclasses.
Start, feedback/dependency, failure, retry, cancellation and timeout decisions are implemented. API/control
worker loops, production effect providers and durable delivery integration remain subsequent
components. Tests include a test-only effect runner connecting the core with real
generic/computation workers, including failure/retry, transfer, final output matching
and cancellation/timeout settlement after an asynchronous processor actually exits.

## Runtime coordinator

`arch.backend.orchestrator.coordinator.Coordinator` implements `CoordinatorInterface`
using injected core/storage ports and a synchronous aware clock provider. It has
no concrete SQLite/worker dependency and keeps no mutable current-request state.
Concurrent calls rely on storage revision checks rather than a local request lock.

```python
from datetime import datetime, timezone
from arch.backend.orchestrator.coordinator import Coordinator
from arch.backend.orchestrator.core import OrchestratorCore

runtime = Coordinator(
    OrchestratorCore("control"), store,
    clock=lambda: datetime.now(timezone.utc), conflict_limit=3,
)
result = await runtime.handle(start_command)
```

| Operation | Behavior |
| --- | --- |
| `handle(command)` | Load state, ask the core and atomically commit a changed decision |
| `complete(completion)` | Apply phase Outcome + acknowledge its claimed record atomically; Finish needs no Outcome |
| `resume(transaction)` | Replay one exact uncertain write without reloading/redeciding its body |

`handle` accepts Start, Observe, Cancel, Retry and Tick. Phase Outcomes enter through
`complete` so feedback cannot accidentally leave its outbox record unacknowledged.
Rejected core decisions never write. Ordinary unchanged decisions skip storage
commits. A known revision Conflict reloads state and recomputes using a fresh clock
and a new transaction ID. `conflict_limit` bounds consecutive conflicts; exhausting
it returns retryable `revision.contended` instead of looping indefinitely.

`complete` checks the stored action, current lease and matching feedback identity.
It refreshes time for lease preflight, core decisions and commit, so a lease that
expires while applying feedback cannot be acknowledged using an old decision clock.
After a conflict it rechecks ownership/state before deciding again. A matching
generation and exact Outcome already stored on a COMPLETED record returns
unchanged, even after its old lease expires. Different evidence or stale ownership
is rejected. Finish confirmation commits completion alone without invoking the core.
The actual effect must already have been confirmed by its executor; this component
does not publish work, run a processor, project Finish or stop/wake workers.

`Coordination` is a frozen field-only result under `models/runtime/`:

| Status | Meaning |
| --- | --- |
| `committed` | A matching storage Commit confirms the proposed write |
| `unchanged` | A core no-op or matching durable completion requires no write |
| `rejected` | Core/storage/coordination rejection; no execution permission |
| `pending` | Commit response is uncertain; `transaction` retains the exact write to resolve |

Known storage rejections (`transaction.invalid`, `transaction.reused`,
`action.conflict`, `lease.lost`) are returned without retrying. Other storage write
errors, unexpected commit exceptions or an unrecognized commit reply produce
pending. They never trigger a fresh decision or an external effect. Read errors
return without a commit; unexpected core/load failures and caller cancellation may
propagate. Asynchronous clock providers are rejected: the clock is a timestamp
source, not a timer service.

Resume retains the original transaction ID, decision, completion and lease snapshot;
only its commit time is refreshed. Storage journal replay may confirm success after
state/ownership advances. Its receipt/decision describe that original write, not
necessarily the latest state. A known resume conflict requires resubmitting the
original command/completion explicitly. Proposed actions on pending/rejected
results must not be executed: a separate executor claims committed outbox records.

The coordinator does not add a durable incoming command queue or retain results
across its own process loss. Its caller must retain command/completion identities
and any returned pending transaction. After an interrupted response, load state /
stored action evidence or resume the exact transaction; never assume cancellation
rolled back an in-flight SQLite thread or repeat an effect to find out. Tests cover
concurrent commands, cancellation during dispatch feedback, lost responses,
expired leases, restart recognition and a real-worker pipeline with SQLite.

## Dispatcher and effect contracts

`DispatcherInterface` specifies an executor that uses storage, coordinator, effect
provider, aware clock and `DispatcherConfig(owner_id, lease_seconds)`. `step()`
claims at most one committed outbox action; `recover(execution)` resolves retained
uncertainty. The Dispatcher backend below implements this port with injected
effects. The local supervisor/runner backend is implemented below; a production
effect provider and durable delivery/binding integration remain separate work.
Contract checks alone do not prove external delivery, fencing or quiescence.

Before executing, the dispatcher must check its current lease and latest workflow
state. A new execute-mode claim may use the effect provider's `execute(record,
state)`; an expired recovery claim may use only `reconcile(record, state)`. Neither
port selects a new workflow route. The core's target, input, rules and operation
remain explicit. Long operations require lease renewal; a claimed record is not
permission to execute indefinitely after ownership changes.

`Evidence` identifies request, action and current claim generation:

| Evidence kind | Meaning and feedback |
| --- | --- |
| `dispatched` | Actual Dispatch/Transfer receipt → dispatched Outcome |
| `stopped` | One Stop target is quiescent → cancelled Outcome for that Stop |
| `projected` | Finish projection confirmed → Completion without Outcome |
| `failed` | Definite CoreError; publication failure must prove fenced non-publication |
| `absent` | No effect and earlier publishers fenced; may authorize release/withdrawal |
| `uncertain` | Outcome remains unknown; reconcile rather than resend or report failure |

Receipts are immutable evidence, including transfer's actual new message ID.
Stopped evidence covers the identified delivery and any running processor thread,
not the whole worker/backlog. An absent Stop request does not prove its processor
stopped. Failed Stop feedback records a stop error while computation may continue.
Finish failure never invents a phase ID/Outcome or reports successful projection;
only proven-absent/fenced projection can be released for retry.

The dispatcher builds one stable Outcome command from confirmed phase evidence,
independent of lease generation or acknowledgement retries. It uses coordinator
`complete` to commit that feedback atomically. Ordinary delivery acknowledgement
is not computation completion: an `Execution(status="completed")` means the outbox
action was durably acknowledged, even when its phase is still QUEUED/RUNNING.
Computation lifecycle/result observations still go through the core separately.

`Execution` retains record, evidence, completion, coordination result and optional
error. Its statuses are idle, completed, released, pending and rejected. Idle means
no claim; completed requires committed/matching durable acknowledgement; released
requires successful storage release; pending retains the exact unresolved context.
Rejected does not authorize another external effect.

Two uncertainty cases remain distinct. If the effect is confirmed but its commit
response is uncertain, preserve Completion/Outcome and replay the exact transaction
through coordinator `resume` before checking older ownership: it may already be
committed. If the effect itself is uncertain, invoke reconciliation rather than
execute. A new claim generation cannot relabel old proof without provider recovery.
Still-uncertain work is never released as executable. A cancellation racing after
preflight can still result in delivery; its real receipt must reach the core so
Stop targets the actual message. Authoritative unpublished shutdown may instead
acknowledge withdrawal, without publishing merely to cancel it.

`EffectInterface` delegates lazy startup/attempt stopping to the supervisor.
Concrete providers must bind the selected rules to the delivery before computation
becomes eligible and retain durable delivery identity/evidence. Bare GenericWorker
currently supplies neither durable reconciliation evidence nor per-delivery rules
registration. Providers must supply those guarantees or return uncertainty.
PDF/Excel generation and other colleague-owned calculations remain unit algorithms.

These calls add no scheduling/polling loop or durable incoming queue. The outer
runtime must schedule work/ticks and retain pending identities/results. After a
restart, expired storage claims enter reconciliation even when the old in-memory
Execution was lost. Protocol presence checks and data models enforce none of these
provider guarantees by themselves. Dispatcher behavior tests use explicit test
providers; concrete production provider guarantees remain required.

### Dispatcher backend

```python
from datetime import datetime, timezone
from arch.backend.orchestrator.dispatcher import Dispatcher
from arch.models.dispatcher.configuration import DispatcherConfig

dispatcher = Dispatcher(
    DispatcherConfig(owner_id="executor-A", lease_seconds=30),
    store, runtime, effect_provider,
    clock=lambda: datetime.now(timezone.utc),
)
result = await dispatcher.step()
# A pending result retains the exact recovery context:
# result = await dispatcher.recover(result)
```

Storage and coordinator must share the same consistency boundary and clock basis.
The backend claims one action at a time, verifies current ownership, loads latest
state and checks the action's current task context. An already-settled action
returns its durable acknowledgement. Shutdown, stale contexts and expired claims
use reconciliation rather than sending new work. Neither action routes nor domain
payload/rule schemas are changed by the dispatcher.

It renews ownership before an effect and before acknowledgement. While a provider
call is in flight, a heartbeat renews the lease every third of its configured
duration; this stops with the call. There is no idle polling or outer worker loop.
Lease renewal snapshots are refreshed before completion. Lost/uncertain renewal
cancels the provider waiter but does not assert that its underlying operation or
thread stopped. Such work stays pending; caller cancellation propagates while
ownership remains subject to reconciliation, never automatic release.

Returned evidence is checked against action type, request/action IDs, claim
generation, correlation, worker/data identity, receipt and error combinations.
Transfer must supply its actual new delivery ID. Exceptions and malformed evidence
remain pending and never become definite computation failures. Definitive fenced
publication failure can report a failed Outcome; computation retries remain the
core's decision. Stop/projection confirmation still depends on the provider's
actual quiescence/projection guarantees, not a field-only claim.

Feedback command IDs are hashes of action/effect evidence, excluding lease
generation and acknowledgement retry time. Confirmed evidence survives read or
acknowledgement failures without resending. `recover` first resumes a retained
uncertain transaction, even after its old lease expired; a known revision conflict
can apply the same immutable Completion again with verified current ownership.
Renewal may refresh only that ownership snapshot. A replaced claim cannot reuse
old evidence as a newly confirmed generation without provider reconciliation.

Fenced absence can withdraw unpublished Dispatch/Transfer during shutdown, or
release still-required work for a later execute-mode claim. Failed Finish releases
only with fenced absence, without creating a phase Outcome. An uncertain release
response is resolved from a matching pending record rather than repeating the
effect. Obsolete context that cannot be resolved safely stays pending for
reconciliation. No computation budget is spent by lease claims or releases.

Completion is reported only after a matching commit receipt or durable completed
record is confirmed. The tests cover real SQLite, competing/expired ownership,
heartbeat renewal, lost responses, cancellation races, invalid evidence and an
actual generic/computation-worker send/transfer/Finish pipeline. That pipeline's
provider and unit lifecycle driver are test harnesses: production startup, rule
registration, transport fencing/reconciliation and projection adapters remain
supervisor/provider integration work.

## Supervisor and runner contracts

`SupervisorInterface` defines lazy worker lifecycle outside the core/dispatcher.
`RunnerInterface` defines the adapter around an individual computation unit.
`models/supervisor/` contains frozen, field-only data. `Supervisor` and
`ComputationRunner` below implement local lifecycle behavior. The existing SQLite
adapter stores workflow state/actions; it does not automatically persist these
registrations, bindings or cancellation tombstones. A durable/distributed registry
is not implemented by the local backend.

| Operation | Contract |
| --- | --- |
| `register(registration, communication, factory)` | Register an idle definition; do not invoke its factory or consume input |
| `bind(binding)` | Pin rules to an actual outgoing delivery before processing becomes eligible |
| `ensure(workerId)` | Share one lazy start; return an existing starting/idle/busy instance |
| `stop(workerId, messageId)` | Stop one known attempt and report its actual activity |
| `status(workerId)` | Observe lifecycle without starting the worker |
| `attempt(workerId, messageId)` | Observe one delivery without consuming tracking |

`Registration` contains the existing Computation contract, an explicit
`reply_worker_id` and expected rules schema/version. Communication and a sync/async
runner factory are separate function parameters, never functions embedded in data
models. The returned runner must match its registration. Identical registration
replay is idempotent; conflicting unit, stream, factory or contract replacement is
rejected. Registering/binding does not start work. Failed startup cannot create a
second instance while an earlier instance's underlying work might still be alive.

`Binding` identifies API request/action, the actual Request header and the exact
opaque rules envelope. Its key is target worker plus actual message ID, not data
or correlation ID alone. Transfer uses its newly generated outgoing message ID,
not its source ID. Header/module/schema validation occurs before computation;
rule decoding remains the unit adapter's job. Binding replay is idempotent and
conflicting delivery-ID reuse is rejected. No global/last-used rules can leak into
another request.

One existing consumer drains available inputs and awaits recv when empty, with no
polling or extra wake-up task per message. IDLE is the same initialized instance
waiting for input; BUSY identifies its active message. Lifecycle REGISTERED /
STARTING / IDLE / BUSY / FAILED / STOPPED is distinct from core phase/request state.
`WorkerStatus.instance_id` scopes observations to the actual consumer instance.

Missing bindings must gate or durably stage incoming work. Production must bind
before destructive receive or stage the delivery durably until its binding is
available. Bare GenericWorker transfer/recv does not supply atomic binding +
publication or durable staging. The publication provider/queue integration must
establish that boundary; an in-memory wait does not prove restart recoverability.

The runner receives an already-consumed Delivery and matching Binding through
`run(delivery, binding)`. Current ComputationWorker.run performs recv itself and
needs typed rules up front. Its adapter must bridge this handoff exactly once,
for example with attempt-scoped communication, without taking a second queued
message or requeueing the first. It preserves input/process/output behavior and
the registration's explicit reply route. Colleagues continue to own their process
algorithms, codecs and typed rules.

`Attempt` reports worker/message, activity, instance and explicit `quiescent`.
States include waiting, running, cancelling, completed, failed, cancelled and
unknown. A stopped waiter, missing task or empty queue is not proof of quiescence.
Unknown means quiescent=False. Cancellation must retain/join actual computation
and gate further sends; an outstanding synchronous thread keeps the attempt
cancelling/quiescent=False. Already-completed/failed work retains its truthful
terminal state. Quiescent reports may support stopped effect evidence, but the
orchestration core still chooses cancellation, timeout failure or retry outcomes.

Stopping queued/waiting work needs a gate/tombstone preventing late input from
starting that delivery. It must not wake an unused unit, stop a shared worker loop,
cancel other backlog or delete referenced artifacts. Repeated stop is idempotent.
Local registry state cannot prove another process/old instance ended; distributed
ownership, durable contexts/tombstones and transport fencing remain infrastructure
requirements. The local backend's behavior and limits are described below.

### Supervisor and computation runner backend

```python
from arch.backend.orchestrator.supervisor import Supervisor
from arch.backend.orchestrator.runner import ComputationRunner
from arch.models.supervisor.registration import Registration

supervisor = Supervisor()
registration = Registration(unit.configuration, "control", "Rules", "1.0.0")
await supervisor.register(
    registration, unit.communication,
    lambda: ComputationRunner(registration, unit),
)
# Bind the actual delivery header/rules before admitting work, then:
status = await supervisor.ensure(unit.configuration.worker_id)
# Application shutdown, distinct from per-delivery stop:
# await supervisor.close()
```

Registration and binding never invoke the factory. Concurrent ensure calls share
one shielded startup task; cancelling a caller does not cancel that shared start.
The factory may return a runner or an awaitable runner. Its registration and unique
`instance_id` are checked before one consumer starts. Failed startup/consumer
instances are not automatically replaced. Conflicting worker, dependency, stream
or delivery context registration is rejected.

The consumer processes one delivery at a time, drains queued work and awaits recv
when empty. Attempt failure is recorded without killing the worker/backlog. An
unbound input is held in memory with backpressure until bind/stop; it is not run,
discarded or requeued. This wait is **not durable staging**. Production must prebind
before destructive receive or provide persistent staging/publication coordination,
especially for an already-awake worker receiving a transfer's newly generated ID.
Bindings, completed attempt reports and cancellation tombstones are retained only
in this supervisor instance; process-loss recovery and retention are later work.

`ComputationRunner` passes an already-consumed Delivery through a one-use local
communication facade. It never recv's a second shared input. It clones the generic
computation lifecycle with guarded communication and tracked hooks, leaving the
injected unit's processor/codec and original communication object unchanged. Rules
are decoded per Binding using the unit's rules type/codec; rule decode failure
reports input-phase failure and does not run the algorithm. Duplicate same-context
run returns its existing report; conflicting delivery reuse is rejected.

Top-level synchronous hooks run in owned shielded tasks and are joined before a
quiescent report. Async hook cancellation awaits its cleanup. Async hooks must own
and clean up their nested work: arbitrary detached threads/tasks hidden by a unit
cannot be tracked or proven stopped by this adapter. Cancelling a run's consumer
waiter leaves actual attempt tracking alive. Stop blocks future sends and requests
cooperative async cancellation, while a still-running sync hook remains
cancelling/quiescent=False until its real call returns. Sends already in flight
may finish before quiescence; later output is gated.

Known queued/waiting delivery stop installs a local tombstone without starting an
unused worker. A never-started cancelled binding can have instance_id=None; the
tombstone prevents this local supervisor from later launching that message. Stop
of an unknown delivery reports unknown/quiescent=False, not absence. Other messages
and the consumer remain alive, and completed/failed work keeps its truthful state.

`Supervisor.close()` is an additional application lifecycle helper: gate queued
work, request active cancellation, join known work and close consumers. It may
wait for synchronous hooks and must not be replaced with cancelling all asyncio
tasks. Successful close reports STOPPED and rejects later startup/registration.
The tests verify concurrent startup, actual queue draining, per-message rules,
late bindings, tombstones, async cleanup, synchronous thread joining, surviving
backlog and a supervisor-driven two-unit pipeline through dispatcher and SQLite.
Its effect provider is a test harness, not production durable transport integration.

## Storage contracts

`StorageInterface` is an asynchronous persistence port outside the backend.
`arch/models/storage/` contains frozen, field-only data. `SQLiteStorage` below is
the first concrete adapter. Concrete transport effects, persistent communication queues and
artifact storage remain separate components. Interface/model checks describe the
contract; SQLite behavior is exercised separately with temporary database files.

| Operation | Contract |
| --- | --- |
| `load(requestId)` | Read the execution snapshot, `None` if absent, or `StorageError` |
| `action(requestId, actionId)` | Read an action record/evidence without consuming it |
| `commit(transaction, now=...)` | Atomically save a decision, new actions and optional old-action completion |
| `claim(ownerId, now=..., lease_seconds=..., limit=1)` | Acquire pending actions or expired ownership for reconciliation |
| `renew(lease, now=..., lease_seconds=...)` | Extend exact current ownership without shortening its expiry |
| `release(lease, now=...)` | Return proven-unexecuted work to pending after fencing any prior publisher |

`Transaction.id` is a runtime-supplied, request-scoped save identity, separate from
the core command ID. Its optional `Decision` carries `expected_revision`, the
replacement state and new actions. Its optional `Completion` carries an earlier
action's current lease and confirmed `Outcome`. At least one must be supplied.

An adapter must save state, ordered action records, old-action completion and the
transaction receipt in one consistency boundary. `expected_revision=None` means
create only when absent, starting at revision 1. Existing state uses exact revision
comparison; a change advances one revision. An equal-state core no-op has no new
actions and may acknowledge stale feedback without inventing a new state revision.
Changed snapshots preserve request/correlation, workflow and original input.

A mismatched revision returns `Conflict` with the actual revision, saving nothing.
The runtime reloads and asks the core again. The same transaction ID with identical
content returns its original `Commit`, even after state/leases have advanced; a
different body returns `transaction.reused`. Replay lookup precedes revision and
lease checks. New action IDs cannot overwrite existing records. Error/conflict
responses for rejected writes do not reserve the transaction ID. A successful
receipt identifies its revision, new action IDs and optional completed action.

For Dispatch/Transfer/Stop, completion includes the actual Outcome and the core's
matching Decision. Their command, action, request, correlation and phase identities
must agree. In particular, Transfer preserves its actual returned message receipt,
not the upstream source message ID. The old action becomes COMPLETED atomically
with any next state/actions. COMPLETED means feedback handled, including a reported
failure; it does not assert successful computation. Finish is different: after its
effect/projection is confirmed, completion has no Outcome or Decision. A failed or
uncertain Finish effect is not marked completed.

`Record` retains the original action, creating revision, zero-based decision
position, timestamp, status, claim count, current lease and confirmed evidence.
Completed records remain readable. `Lease.owner_id` identifies a runtime executor,
not a computation worker or route. Claim generations/tokens fence storage writes;
they do not increment a phase's computation attempt count. Renew/release/completion
require the exact current, unexpired lease; stale ownership returns `lease.lost`.
Renew returns the updated lease, which must be used for later writes.

Pending claims use `mode="execute"`. Expired claims use a fresh generation/token
and `mode="reconcile"`; they must not be blindly resent. A process might have
published work before losing its lease or crashing. Reconciliation must determine
the effect's actual outcome and fence an older publisher before returning proven
unexecuted work to pending. Storage leases alone cannot fence external queues or
threads. If the outcome stays uncertain, the runtime must keep reconciling rather
than release it as executable. This is especially important for transfer's newly
generated message ID. Durable delivery identity/evidence remains a runtime and
transport responsibility, not a guarantee supplied by GenericWorker.

Every method uses caller-supplied aware clocks. Domain payloads and references
remain opaque; snapshots must round-trip typed models, tuples, enums, bytes and
aware times. This port does not open/delete files behind references or consume a
worker's request/data queue. The executor must inspect the latest workflow state
before executing claimed work: cancellation/failure may require withdrawing
publication instead. State must already be committed before effects execute.

An interrupted storage response can be ambiguous. Retry the identical transaction
or query its action/state evidence before proceeding; do not repeat an external
effect to test whether its commit succeeded. Persistence contracts and protocol
presence checks alone supply no database or exactly-once side-effect guarantee.

### SQLite adapter

```python
from arch.backend.storage.sqlite import SQLiteStorage
from arch.models.storage.transaction import Transaction

store = SQLiteStorage("architecture.db")  # Explicit dedicated file, parent exists.
await store.initialize()
receipt = await store.commit(
    Transaction(transaction_id, decision.state.request_id, decision), now=runtime_clock,
)
# Only Commit authorizes proceeding; Conflict requires reload/redecision.
```

The adapter implements the storage port without importing the old application
storage or changing its database. Initialization marks a dedicated SQLite file
with its application identity and schema version 1; unrelated files and unknown
versions are rejected. Repeated initialization verifies the existing schema.
`:memory:`/URI databases and implicit migrations are not supported. Reads before
initialization return a storage error without creating the missing file.

Each asynchronous operation uses `asyncio.to_thread` and its own connection. There
is no persistent connection to close or connection shared between threads. The
database uses WAL, full synchronous writes, foreign keys and `BEGIN IMMEDIATE` for
write transactions. Revision checks, replay lookup, state writes, ordered outbox
inserts, action completion and the receipt journal share that transaction. Failures
roll it back together. Competing writers/claimants are serialized by SQLite; lock
timeouts return a retryable `storage.unavailable` error.

Serialization is JSON format 1 with an explicit allowlist of model/enum classes.
It preserves opaque binary content, tuples, aware timestamps and named timezone
folds. It neither imports type names from stored data nor evaluates/pickles
objects. Unsupported formats/types and malformed stored documents fail explicitly.
Model/schema changes require an explicit future format/migration decision.
References are persisted as metadata only; their files are never opened/deleted.

Completed action evidence and transaction receipts remain queryable after
reopening. Renewal preserves tokens/generations and never shortens expiry; use the
returned lease after an extension. Expired ownership is reclaimed only in
reconciliation mode, and stale ownership cannot finish or release an action.
Cancellation of an awaiting Python task cannot stop an already-running SQLite
thread: its transaction may still commit. Replay the same transaction identity to
resolve that response instead of assuming rollback or repeating the effect.

Tests cover independent connections/processes, competing writes/claims, lease
expiry, stale acknowledgements, actual transfer receipt persistence, timeout/retry
recovery and a forced late failure after state/new-action/completion writes. They
verify database transaction/reopen behavior, not arbitrary hardware power-loss
guarantees or exactly-once external delivery. The runtime must still handle action
execution, timely ticks and uncertain transport effects.

## Generic communication worker

`WorkerInterface` defines the worker identity/configuration and asynchronous
send/recv/transfer operations outside the backend. `GenericWorker` implements it
structurally; explicit inheritance is not required. Other implementations can
use the same interface. Runtime protocol checks verify member presence only;
they do not validate signatures, queue behavior or message contents.

The orchestrator supplies each worker's own stream and a map of explicitly
permitted destination IDs to their streams. Calling `send(workerId, ...)` or
`transfer(workerId, ...)` uses that supplied binding; the worker never chooses
the destination, discovers workers or schedules another phase. `recv(workerId)`
only reads the current worker's stream.

Each stream bundles a request queue and a keyed data queue. Payload entries are
indexed by message ID; request.data_id must also match data.meta.id. Concurrent
requests cannot pick payloads by FIFO position. Events (including state changes)
are ordinary data envelopes whose metadata.kind is `event`.

`send` validates and stores the data before publishing its request. It returns a
queued receipt. If publishing fails/cancels, it removes the new payload entry.
The queue adapter must guarantee a failed/cancelled put did not publish an item;
adapters with ambiguous network outcomes need their own durable publication logic.

`recv` retrieves the request, reads its matching payload, validates the complete
delivery and then deletes that payload's queue entry before returning. A successful
receive therefore consumes both request and data entries. Reading the payload
before validation is non-destructive. A read, validation or deletion failure
restores the request and reports the exception; payload deletion must be atomic
and leave the entry intact if it fails or is cancelled. Referenced persistent
files are not deleted. Malformed deliveries require an orchestrator/adapter
decision; the worker does not select a retry or dead-letter policy. Receiving
hands the data to the unit; it does not indicate processing completion.

`transfer` preserves correlation and operation, creates a new message ID, records
the previous message ID as parent_id, and sends through the explicit destination
binding. It can carry new result data or the original payload. Original models
remain unchanged.

Inline content is bytes. The worker verifies or fills its byte count and SHA-256
checksum, without decoding it. Referenced content stays an opaque reference;
fetching it and checking the referenced bytes belongs to the storage adapter/unit.

Concrete queues, persistent payload storage, leases, processing acknowledgements,
retention, durable retries and unit-specific handlers are subsequent components.
The worker currently provides communication operations through injected queue
ports, not crash recovery or exactly-once processing guarantees.

## Reusable computation worker

`ComputationWorker` accepts a `WorkerInterface` communication port, a unit's
`Processor`, a unit's `Codec`, and a field-only `Computation` configuration.
`GenericWorker` is the current communication implementation. The computation
component does not import its concrete class. It does not import domain
classes, choose destinations, call transfer, load rules or implement algorithms.
The caller supplies the local worker ID, the destination ID and the already
resolved/pinned rules object. The generic worker must have that destination's
stream binding configured by the orchestrator.

- `input(localWorkerId)` receives a delivery, checks its schema name/version,
  invokes the injected decoder with the expected concrete input type, validates
  the returned object's type and returns `(delivery, input)`.
- `process(input, rules)` checks input/rule types, invokes the injected handler,
  and checks its output type.
- `output(targetWorkerId, req, data)` delegates to generic `send`.
- `run(localWorkerId, targetWorkerId, rules)` performs one complete lifecycle.

Each processor supplies `process(input, rules)`. Each codec supplies
`decode(data, expected_type)` and `encode(value, metadata)`. Synchronous hooks
run in an executor thread so they do not block asynchronous communication.
Hooks may also return awaitables, which are awaited on the event loop. A codec
may resolve storage references; neither worker guesses a domain type or format.

The lifecycle publishes `running`, then result data, then `completed`. The
completion event references the result's data ID and message ID, which are
available before completion is announced. Input/processing/encoding/result-send
errors report `failed` with their phase and propagate to the caller. If failure
reporting also fails, the original error is preserved with a note. Failure
sending completion after a result was published propagates without generating
a contradictory calculation-failed event.

Lifecycle events are ordinary Data envelopes (`kind=event`,
`schema=ComputationState@1.0.0`, JSON/UTF-8). Every emitted message has a new
message ID, the incoming message ID as its parent, and the original correlation
ID. State sequences are per incoming request: running=1, completed/failed=2;
input rejection emits failed=1. State payloads identify the module and request,
not a global busy/idle status for the whole worker. No third queue is introduced.

Successful generic recv consumes the incoming queue entries before domain
decoding/processing. Later failures are reported, not automatically requeued.
Run context is local to each invocation; handler/codec thread safety is the
unit owner's responsibility. Cancellation propagates and does not announce
completion or schedule retries. Cancelling an executor call cannot forcibly
stop synchronous code already running in its thread; its eventual result is
not published by the cancelled run. Durable recovery remains a later layer.

Run the worker tests from the repository root:

```bash
python -m pytest -q arch/tests/core.py arch/tests/recovery.py arch/tests/cancellation.py arch/tests/timeouts.py arch/tests/storage.py arch/tests/sqlite.py arch/tests/coordinator.py arch/tests/dispatcher.py arch/tests/execution.py arch/tests/supervisor.py arch/tests/lifecycle.py arch/tests/api.py arch/tests/worker.py arch/tests/computation.py
```

Run these together with the existing regression suite:

```bash
python -m pytest -q tests arch/tests/core.py arch/tests/recovery.py arch/tests/cancellation.py arch/tests/timeouts.py arch/tests/storage.py arch/tests/sqlite.py arch/tests/coordinator.py arch/tests/dispatcher.py arch/tests/execution.py arch/tests/supervisor.py arch/tests/lifecycle.py arch/tests/api.py arch/tests/worker.py arch/tests/computation.py
```
