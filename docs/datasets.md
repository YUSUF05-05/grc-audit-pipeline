# Dataset access layer

**Scope:** this is the earlier backend-side provider, not automatic integration
with the independent `arch/` runtime. See [migration status](migration.md) for
remaining module/resource wiring and the current implementation checklist.

`backend.datasets.FileDatasetProvider` implements the shared `DatasetProvider`
interface. It reads existing rule resources, validates them, archives an exact
package snapshot and supplies typed rule views. Processing modules do not need
filesystem paths or YAML parsers when they adopt this provider.

## Structure

```text
knowledge_base/
  manifest.yaml                   Resource IDs, paths and supported schemas
  threats.yaml                    Existing threat catalogue, unchanged
  mapping_rules.yaml              Existing selectors, unchanged
  controls.yaml                   Existing control catalogue, unchanged

backend/contracts/
  datasets/
    models/
      definition.py               Source resource path and contract
      manifest.py                 Package identity and resource definitions
      reference.py                Version and content hash pin
      resource.py                 Captured resource reference
      snapshot.py                 Pinned package resource index
      threats.py                  Threat catalogue document
      mappings.py                 Mapping catalogue document
      controls.py                 Control catalogue document
      policy.py                   Generic versioned policy document
    provider.py                   Provider protocol

backend/datasets/
  models/
    schema.py                     ResourceSchema decoder configuration
    view.py                       RulesView resource assembly configuration
    __init__.py                   Public model imports
  provider.py                     Read, capture, resolve and typed access
  registry.py                     Schema registrations and rule-view assembly
  validation.py                   YAML parsing and cross-resource checks
  errors.py                       Explicit validation / availability / integrity errors

.dataset_snapshots/                Generated local archive; excluded from Git
  <package-sha256>/
    manifest.json
    resources/<resource-id-hash>.yaml
```

## Capture once, reuse the assessment pin

```python
from backend.contracts.modules.matching.models.rules import MatchingRules
from backend.datasets import FileDatasetProvider

provider = FileDatasetProvider()
snapshot = provider.capture()

# The orchestrator will persist this reference with its assessment/tasks.
pin = snapshot.dataset

# The worker supplies this value to the matching module's process(input, rules).
rules = provider.get_rules(snapshot, ("threats", "mapping_rules"), MatchingRules)

# A new provider/process can reopen the archived package using the same pin.
reopened = FileDatasetProvider().resolve(pin)
```

Construction/import performs no writes. `capture()` reads and validates all
resources declared in `manifest.yaml`, then publishes an archive directory by
atomic rename. Concurrent captures of identical resources converge on the same
snapshot. Validation failures do not publish a partial snapshot.

The package SHA-256 includes the normalized manifest identity/schema metadata and
the hash of every declared resource's exact bytes. Resource declaration order
does not affect identity. Editing resource bytes produces a new pin, even if an
owner has not yet updated the human-readable package version.

`resolve(pin)` and all reads use archived bytes, independently of the original
source directory. Reads verify package/resource metadata and return fresh models;
mutating one module's rule object cannot change a later caller's view. Callers
cannot substitute different resource references into a valid snapshot.

The archive must be retained alongside assessment references. Copy the relevant
snapshot directory when moving jobs to another machine; a hash alone cannot
reconstruct deleted bytes. This is dataset persistence, not yet the assessment /
task persistence layer.

## Currently available resources

| ID | Resource contract | Supplied by |
| --- | --- | --- |
| `threats` | `ThreatCatalog@1.0.0` | Loukili |
| `mapping_rules` | `MappingCatalog@1.0.0` | Loukili |
| `controls` | `ControlCatalog@1.0.0` | Youssef |

Individual typed resources are available as well:

```python
from backend.contracts.datasets.models.controls import ControlCatalog

controls = provider.get_resource(snapshot, "controls", ControlCatalog)
```

Catalogue validation rejects duplicate threat/rule/control IDs, duplicate control
families, mappings pointing to unknown threats, and threats pointing to unknown
control families when controls are present. Files also undergo their existing
Pydantic field validation. Duplicate YAML keys, malformed files, missing files,
unknown schemas/versions and paths outside the source package are rejected.

## Module-specific views and missing owner resources

| Requested type | Exact required resource IDs | Current availability |
| --- | --- | --- |
| `MatchingRules` | `threats`, `mapping_rules` | Ready |
| `ScoringRules` | `scoring_policy` | Owner must supply policy file |
| `TreatmentRules` | `controls`, `treatment_policy` | Owner must supply policy file |
| `EnrichmentRules` | `enrichment_policy` | Owner must supply prompt/fallback resource |
| `ExportRules` | `export_policy` | Owner must supply template identity resource |

`get_rules` checks the resource set against its view definition. Missing policies
raise `MissingDatasetResource`; the provider does not synthesize them from Python
constants, invent defaults or enable unavailable modules.

To supply a scoring policy, Youssef creates a file with this outer shape and
fills `data` according to `ScoringRules`:

```text
schema_version: "1.0.0"
data:
  <fields defined by the owner's policy contract>
```

Register that file in the source manifest:

```yaml
- resource_id: "scoring_policy"
  path: "scoring_policy.yaml"
  contract:
    name: "ScoringRules"
    version: "1.0.0"
```

The other built-in policy resources use the same `schema_version`/`data` wrapper
with `TreatmentPolicy`, `EnrichmentRules` or `ExportRules` as their declared
contract. `TreatmentRules` assembles controls with the treatment policy;
`MatchingRules` indexes threats and sorts selectors by `(priority, rule_id)`.
These operations prepare data; they do not match threats or calculate risks.

## Extending the registry

Each provider gets a fresh registry. Additional module types can register their
own resource schema decoder and `RulesView` without changing provider code:

```python
from backend.datasets.models import ResourceSchema, RulesView
```

- `schemas={(contract_name, version): ResourceSchema(document_model)}`
- `views={rules_model: RulesView(required_resource_contracts, assembly_function)}`

A schema extractor can unwrap a versioned document into its rule model. The
assembly function receives only the requested, validated resources; its result
is validated with the requested rules model. Additional providers/processes must
register the same custom decoders before reopening snapshots that use them.

## Errors and scope

- `DatasetValidationError`: invalid manifest/resource, mismatched rule view or references.
- `UnsupportedDatasetContract`: no decoder registered for the declared schema/version.
- `MissingDatasetResource`: absent owner resource, unreadable source file or missing archive.
- `DatasetIntegrityError`: archived bytes or snapshot references disagree with the pin.

An existing corrupted archive is rejected rather than silently replaced from
today's source. Recovery means restoring the exact archived package.

The existing stage loaders, calculations, exporters and API behavior are unchanged.
Their owners will connect their module adapters to the provider. There is no
assessment/task queue or worker integration in this layer yet.

Run `python -m pytest -q tests/test_datasets.py tests/test_contracts.py` for focused
checks, or `python -m pytest -q` for the full regression suite.
