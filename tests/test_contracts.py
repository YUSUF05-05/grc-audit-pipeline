"""Model architecture, transport validation and module boundary integration."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from backend.contracts.common.models.error import ContractError
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.datasets.models.reference import DatasetReference
from backend.contracts.datasets.models.resource import DatasetResource
from backend.contracts.datasets.models.snapshot import DatasetSnapshot
from backend.contracts.events.models.cancelled import TaskCancelled
from backend.contracts.events.models.completed import TaskCompleted
from backend.contracts.events.types import TaskEvent
from backend.contracts.events.models.failed import TaskFailed
from backend.contracts.events.models.progress import TaskProgress
from backend.contracts.events.models.queued import TaskQueued
from backend.contracts.events.models.started import TaskStarted
from backend.contracts.modules.enrichment.models.narrative import CardNarrative
from backend.contracts.modules.enrichment.models.mode import EnrichmentMode
from backend.contracts.modules.enrichment.models.output import EnrichmentOutput
from backend.contracts.modules.export.models.format import ExportFormat
from backend.contracts.modules.export.models.input import ExportInput
from backend.contracts.modules.export.models.output import ExportOutput
from backend.contracts.modules.export.models.artifact import RenderedArtifact
from backend.contracts.modules.models.descriptor import ModuleDescriptor
from backend.contracts.modules.interface import ProcessingModule
from backend.contracts.modules.matching.models.input import MatchingInput
from backend.contracts.modules.matching.models.output import MatchingOutput
from backend.contracts.modules.matching.models.rules import MatchingRules
from backend.contracts.modules.matching.models.scenario import MatchedThreatScenario
from backend.contracts.modules.scoring.models.input import ScoringInput
from backend.contracts.modules.scoring.models.output import ScoringOutput
from backend.contracts.modules.scoring.models.rules import ScoringRules
from backend.contracts.modules.treatment.models.control import ControlDefinition
from backend.contracts.modules.treatment.models.input import TreatmentInput
from backend.contracts.modules.treatment.models.output import TreatmentOutput
from backend.contracts.modules.treatment.models.policy import TreatmentPolicy
from backend.fixtures.mock import load_mock_assessment
from backend.contracts.tasks.models.envelope import TaskEnvelope
from backend.pipeline.stage1_ingest import ingest
from backend.pipeline import (
    stage2_threats,
    stage4_rtp,
)
from backend.pipeline.stage3_risk import score_matched_scenarios

ROOT = Path(__file__).resolve().parents[1]
EVENT_ADAPTER = TypeAdapter(TaskEvent)


def payload_ref() -> PayloadReference:
    return PayloadReference(
        ref="results/ASM-1/TASK-1.json",
        contract=ContractReference(name="ScoringOutput", version="1.0.0"),
        sha256="a" * 64,
    )


def event_fields() -> dict:
    return {
        "event_id": "EVT-1",
        "assessment_id": "ASM-1",
        "task_id": "TASK-1",
        "attempt_id": "ATTEMPT-1",
        "module_id": "custom.scoring",
        "sequence": 1,
        "occurred_at": datetime.now(timezone.utc),
    }


def scoring_rules() -> ScoringRules:
    return ScoringRules(
        exposure_likelihood={"internet": 4, "partner_vpn": 3, "internal": 2, "air_gapped": 1},
        maturity_reduction={0: 0, 1: 0, 2: 1, 3: 1, 4: 2},
        severity_bands=(
            {"rating": "LOW", "max_score": 3},
            {"rating": "MEDIUM", "max_score": 6},
            {"rating": "HIGH", "max_score": 9},
            {"rating": "CRITICAL", "max_score": 16},
        ),
    )


def test_data_models_have_one_class_per_file_in_their_own_models_package() -> None:
    interfaces = {"ProcessingModule", "DatasetProvider"}
    paths = list((ROOT / "backend/contracts").rglob("*.py"))
    paths += list((ROOT / "backend/datasets/models").rglob("*.py"))
    for path in paths:
        classes = [n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef)]
        data_classes = [n for n in classes if n.name not in interfaces]
        if data_classes:
            assert "models" in path.relative_to(ROOT / "backend").parts, path
            assert len(data_classes) == 1, path
            assert "_" not in path.stem, path
    assert not (ROOT / "backend/models/schemas.py").exists()


def test_contracts_have_no_implementation_or_infrastructure_dependencies() -> None:
    """A future reverse dependency would reintroduce the coupling being removed."""
    forbidden = ("backend.pipeline", "backend.models", "backend.fixtures", "backend.main", "backend.storage", "backend.exporters")
    for path in (ROOT / "backend/contracts").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            imports = []
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"Inspect relative import in {path}"
                imports = [node.module or ""]
            elif isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            assert not any(name.startswith(forbidden) for name in imports), path


def test_task_envelope_round_trip_preserves_pin_and_attempt_identity() -> None:
    task = TaskEnvelope(
        assessment_id="ASM-1", task_id="TASK-1", attempt_id="ATTEMPT-2", attempt_number=2,
        module_id="custom.scoring", module_version="2.0.0",
        input_ref=payload_ref(), output_contract=payload_ref().contract,
        dataset=DatasetReference(dataset_id="grc", version="2026.12", sha256="b" * 64),
        idempotency_key="ASM-1:scoring", submitted_at=datetime.now(timezone.utc),
    )
    assert TaskEnvelope.model_validate_json(task.model_dump_json()) == task
    for changes in [
        {"attempt_number": 0}, {"attempt_number": True}, {"task_id": " "},
        {"submitted_at": "2026-12-10T12:00:00"}, {"queue_client": "forbidden"},
    ]:
        with pytest.raises(ValidationError):
            TaskEnvelope.model_validate(task.model_dump() | changes)


@pytest.mark.parametrize("event_class,extra", [
    (TaskQueued, {}), (TaskStarted, {}),
    (TaskProgress, {"progress_percent": 50, "message": "Scoring assets"}),
    (TaskCompleted, {"output_ref": payload_ref()}),
    (TaskFailed, {"error": ContractError(code="rules.invalid", message="Invalid package")}),
    (TaskCancelled, {"reason": "Requested by user"}),
])
def test_events_round_trip_as_the_correct_discriminated_type(event_class, extra) -> None:
    event = event_class(**event_fields(), **extra)
    parsed = EVENT_ADAPTER.validate_json(event.model_dump_json())
    assert type(parsed) is event_class
    assert parsed == event


@pytest.mark.parametrize("bad_percent", [-1, 101, 0.5, True])
def test_progress_rejects_invalid_values(bad_percent) -> None:
    with pytest.raises(ValidationError):
        TaskProgress(**event_fields(), progress_percent=bad_percent)


@pytest.mark.parametrize("changes", [
    {"event_type": "task.unknown"},
    {"event_type": "task.completed"},  # Missing result reference.
    {"event_type": "task.failed"},     # Missing structured error.
    {"event_type": "task.cancelled"},  # Missing cancellation reason.
    {"event_type": "task.started", "output_ref": payload_ref()},
    {"event_type": "task.started", "sequence": 0},
])
def test_events_reject_ambiguous_or_incomplete_outcomes(changes) -> None:
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(event_fields() | changes)


def test_dataset_snapshot_rejects_duplicate_resources_and_invalid_hashes() -> None:
    pin = DatasetReference(dataset_id="grc", version="1.0.0", sha256="a" * 64)
    resource = DatasetResource(resource_id="matching.rules", payload=payload_ref())
    snapshot = DatasetSnapshot(dataset=pin, resources=(resource,))
    assert DatasetSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    with pytest.raises(ValidationError, match="Duplicate dataset_resource"):
        DatasetSnapshot(dataset=pin, resources=(resource, resource))
    with pytest.raises(ValidationError):
        DatasetReference(dataset_id="grc", version="1.0.0", sha256="not-a-hash")


def test_matching_rule_view_rejects_mismatched_keys_and_dangling_rules() -> None:
    threats = stage2_threats.load_threats()
    rules = stage2_threats.load_mapping_rules(threats=threats)
    MatchingRules(threats=threats, rules=rules)
    with pytest.raises(ValidationError, match="unknown threat"):
        MatchingRules(threats={}, rules=rules)
    first = next(iter(threats.values()))
    with pytest.raises(ValidationError, match="does not match"):
        MatchingRules(threats={"wrong-key": first}, rules=[])
    with pytest.raises(ValidationError, match="Duplicate mapping_rule"):
        MatchingRules(threats=threats, rules=[rules[0], rules[0]])


def test_scoring_policy_round_trip_and_coverage_validation() -> None:
    policy = scoring_rules()
    assert ScoringRules.model_validate_json(policy.model_dump_json()) == policy
    for changes in [
        {"exposure_likelihood": {"internet": 4}},
        {"maturity_reduction": {0: 0}},
        {"severity_bands": list(reversed(policy.severity_bands))},
        {"severity_bands": [{"rating": "LOW", "max_score": 3}] * 4},
    ]:
        with pytest.raises(ValidationError):
            ScoringRules.model_validate(policy.model_dump() | changes)


def test_treatment_policy_accepts_readable_horizons_and_checks_coverage() -> None:
    policy = TreatmentPolicy(
        priority_by_rating={"LOW": "NONE", "MEDIUM": "P2", "HIGH": "P1", "CRITICAL": "P0"},
        horizon_by_priority={"NONE": "Quarterly review", "P0": "0-14 days", "P1": "30 days", "P2": "60 days"},
        signoff_score_threshold=4,
    )
    assert TreatmentPolicy.model_validate_json(policy.model_dump_json()) == policy
    with pytest.raises(ValidationError, match="every priority"):
        TreatmentPolicy.model_validate(policy.model_dump() | {"horizon_by_priority": {}})


@pytest.mark.parametrize("field,value", [("score", 1), ("decision", "Accept"), ("iso_27001_controls", [])])
def test_ai_output_cannot_replace_deterministic_fields(field, value) -> None:
    with pytest.raises(ValidationError):
        CardNarrative.model_validate({
            "card_id": "CARD-1", "implementation_guidance": "Configure the API middleware.", field: value,
        })
    fallback = EnrichmentOutput(
        mode=EnrichmentMode.TEMPLATE,
        narratives=[CardNarrative(card_id="CARD-1", implementation_guidance="Use the standard playbook.")],
        fallback_reason=ContractError(code="ai.unavailable", message="Offline mode"),
    )
    assert EnrichmentOutput.model_validate_json(fallback.model_dump_json()) == fallback


def test_export_metadata_is_serializable_and_content_is_separate() -> None:
    request = ExportInput(assessment=load_mock_assessment(), format=ExportFormat.PDF)
    assert ExportInput.model_validate_json(request.model_dump_json()) == request
    rendered = RenderedArtifact(format="pdf", filename="audit.pdf", content=b"%PDF-example")
    output = ExportOutput(
        format=rendered.format, filename=rendered.filename, content_type="application/pdf",
        size_bytes=len(rendered.content), artifact=payload_ref(),
    )
    assert ExportOutput.model_validate_json(output.model_dump_json()) == output
    assert "content" not in output.model_dump()
    with pytest.raises(ValidationError):
        RenderedArtifact(format="pdf", filename="audit.pdf", content=b"")


def test_concrete_payload_contracts_accept_live_pipeline_results() -> None:
    # The hospital and FinTech example files are still empty team-owned placeholders.
    system, graph = ingest(ROOT / "examples/is_webapp_cloud.yaml")
    matching_input = MatchingInput(system=system, system_graph=graph)
    matching_output = MatchingOutput(scenarios=stage2_threats.match_threats(matching_input.system, graph))
    scoring_input = ScoringInput(system=system, scenarios=matching_output.scenarios)
    risks, heatmap, summary = score_matched_scenarios(scoring_input.system, scoring_input.scenarios)
    scoring_output = ScoringOutput(risk_evaluation=risks, heatmap=heatmap, summary=summary)
    treatment_input = TreatmentInput(organization_context=system.organization_context, risk_evaluation=risks)
    rtp, cards = stage4_rtp.build_rtp_and_audit_cards(treatment_input.risk_evaluation, treatment_input.organization_context)
    treatment_output = TreatmentOutput(rtp=rtp, audit_cards=cards)
    for payload in [matching_input, matching_output, scoring_input, scoring_output, treatment_input, treatment_output]:
        assert type(payload).model_validate_json(payload.model_dump_json()) == payload


def test_module_descriptor_supports_independent_implementations() -> None:
    class ScoringModule:
        def descriptor(self) -> ModuleDescriptor:
            return ModuleDescriptor(
                module_id="risk.scoring", module_version="1.0.0",
                input_contract=ContractReference(name="ScoringInput", version="1.0.0"),
                rules_contract=ContractReference(name="ScoringRules", version="1.0.0"),
                output_contract=ContractReference(name="ScoringOutput", version="1.0.0"),
                dataset_resources=("scoring.policy",),
            )

        def process(self, input: ScoringInput, rules: ScoringRules) -> ScoringOutput:
            raise NotImplementedError("Implemented by the scoring owner")

    module = ScoringModule()
    assert isinstance(module, ProcessingModule)
    descriptor = module.descriptor()
    assert ModuleDescriptor.model_validate_json(descriptor.model_dump_json()) == descriptor
    assert not isinstance(object(), ProcessingModule)
