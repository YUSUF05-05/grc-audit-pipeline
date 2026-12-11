# Shared contracts and model ownership

**Scope:** this documents the earlier `backend/contracts/` extraction used by the
existing application. The independent target architecture uses central,
field-only `arch/models/`; see [migration status](migration.md) and
[target reference](../arch/README.md). The two layouts are not interchangeable.

Each area owns a `models/` package. Each model class has its own single-word
filename. Interfaces, type aliases, validators and processing implementations
are separate from data model definitions.

Imports point directly to the owning model. The former `backend/models/schemas.py`
and flat contract modules have been removed; there are no compatibility wrappers.

## Structure

```text
backend/contracts/
  common/
    models/
      base.py                ContractModel
      reference.py           ContractReference
      payload.py             PayloadReference
      error.py               ContractError
      exposure.py            ExposureLevel
      asset.py               AssetType
      family.py              ControlFamily
      rating.py              RiskRating
      decision.py            TreatmentDecision
      priority.py            PriorityLevel
    types.py                 Identifier, NonEmptyText, Sha256
    version.py               Domain and execution contract versions
    rating.py                Existing score-to-rating validation helper
    validation.py            Shared ID validation

  domain/
    system/models/           cia, organization, process, asset, flow, control, input
    graph/models/            node, edge, graph
    risk/models/             risk, cell, heatmap, summary
    treatment/models/        item, card
    assessment/models/       response

  modules/
    models/descriptor.py     ModuleDescriptor
    interface.py             ProcessingModule protocol
    matching/models/         threat, conditions, rule, scenario, input, rules, output
    scoring/models/          band, rules, input, output
    treatment/models/        control, policy, rules, input, output
    enrichment/models/       mode, input, rules, narrative, output
    export/models/           format, input, rules, artifact, output

  datasets/
    models/                  definition, manifest, reference, resource, snapshot,
                             threats, mappings, controls, policy
    provider.py              DatasetProvider protocol
    types.py                 Generic policy type parameter

  tasks/models/              state, envelope
  events/
    models/                  base, queued, started, progress, completed, failed, cancelled
    types.py                 Discriminated TaskEvent union

backend/datasets/
  models/schema.py           ResourceSchema configuration
  models/view.py             RulesView configuration
  registry.py                Resource registrations and view assembly
  provider.py                File loading and persistent snapshots
  validation.py              YAML and cross-resource validation
  errors.py                  Dataset exceptions

backend/fixtures/mock.py      Sample-assessment loader, separate from models
```

Each `models/__init__.py` exposes only that area's model classes. Module-specific
scalar aliases live in `types.py`, such as matching's CIA dimensions and scoring's
bounded scales. No calculation, storage or transport implementation lives in a
model file. Protocols describe behavior and therefore sit outside `models/`.

## Direct imports

```python
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.modules.scoring.models.input import ScoringInput
from backend.contracts.modules.scoring.models.rules import ScoringRules
from backend.contracts.modules.scoring.models.output import ScoringOutput
from backend.contracts.modules.interface import ProcessingModule
from backend.datasets.models import ResourceSchema, RulesView

scorer: ProcessingModule[ScoringInput, ScoringRules, ScoringOutput]
```

Model fields and existing validation/scoring semantics remain unchanged by the
file reorganization. `SCHEMA_VERSION` in `common/version.py` versions the public
domain payload. `CONTRACT_VERSION` versions the task/event envelope. Descriptors
also declare module and input/rules/output contract versions.

## Module boundary

A processing module implements `descriptor()` and `process(input, rules) -> output`.
Its owner supplies the algorithm and adapts existing functions to these typed
inputs and outputs. Inheritance from `ProcessingModule` is optional: it is a
structural protocol. Runtime checks only establish method presence, so the
worker must validate the descriptor and actual payloads too.

The worker owns queue delivery, dataset access, storage, cancellation checks and
progress reporting. It injects rules into the module instead of asking computation
code to read files. Registry configuration models contain Python decoder/assembly
references; these internal objects are distinct from serialized exchange models.

## Dataset boundary

Dataset models describe package identity, exact content hash, resource definitions
and captured resource references. [datasets.md](datasets.md) documents the
file-backed provider, rule views, snapshots and missing owner policy resources.
The same dataset pin must be reused across all stages of an assessment.

Existing pipeline algorithms/loaders are not automatically switched to new rule
views. The module owners connect their adapters. Changing policy semantics also
requires coordinating the corresponding domain validators and contract versions.

## Execution boundary

`TaskEnvelope` identifies the assessment, task, attempt, module/version, typed
input/output references, pinned dataset and idempotency key. Retry keeps the task
identity but creates a new attempt. Submission/event timestamps are timezone-aware.
Lifecycle vocabulary is queued, running, succeeded, failed and cancelled.

```python
from pydantic import TypeAdapter
from backend.contracts.events.types import TaskEvent
from backend.contracts.tasks.models.envelope import TaskEnvelope

event = TypeAdapter(TaskEvent).validate_json(message_body)
```

Completed events require output references; failed events require structured errors;
cancelled events require a reason. Progress is an integer from 0 to 100. The
runtime allocates assessment-wide event sequences, checks supported versions,
correlates task attempts, validates transitions and deduplicates delivery. Model
validation alone does not implement scheduling or version negotiation.

## AI and artifact boundary

Enrichment produces separate card narratives with an explicit llm/template mode.
Its output has no fields for replacing scores, control IDs, decisions or priorities.
The adapter checks narrative card IDs and appends prose without changing the
calculated data. Walid owns the enrichment and offline fallback implementation.

A renderer returns `RenderedArtifact` with in-process bytes. The worker persists
those bytes and publishes `ExportOutput` metadata and an artifact reference. It
checks the MIME type, format and hashes before publication. Ait Ssi owns rendering.
Raw file bytes do not travel in task/event queue messages.

Run `python -m pytest -q` from the repository root. Architecture checks enforce
one data class per file under its area's `models/` package and prevent contract
imports from depending on processing, fixtures or infrastructure implementations.
