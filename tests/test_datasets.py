"""Dataset loading, reproducibility, isolation and schema extension behavior."""

from __future__ import annotations

import hashlib
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import pytest
import yaml

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.datasets.models.controls import ControlCatalog
from backend.contracts.datasets.models.mappings import MappingCatalog
from backend.contracts.datasets.models.threats import ThreatCatalog
from backend.contracts.datasets.provider import DatasetProvider
from backend.contracts.datasets.models.snapshot import DatasetSnapshot
from backend.contracts.modules.enrichment.models.rules import EnrichmentRules
from backend.contracts.modules.export.models.rules import ExportRules
from backend.contracts.modules.matching.models.rules import MatchingRules
from backend.contracts.modules.scoring.models.rules import ScoringRules
from backend.contracts.modules.treatment.models.rules import TreatmentRules
from backend.datasets import (
    DatasetIntegrityError,
    DatasetValidationError,
    FileDatasetProvider,
    MissingDatasetResource,
    UnsupportedDatasetContract,
)
from backend.datasets.models.schema import ResourceSchema
from backend.datasets.models.view import RulesView
from backend.pipeline.stage2_threats import (
    load_mapping_rules,
    load_threats,
)
from backend.pipeline.stage4_rtp import load_controls

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def provider(tmp_path: Path) -> FileDatasetProvider:
    source = tmp_path / "knowledge_base"
    shutil.copytree(ROOT / "knowledge_base", source)
    return FileDatasetProvider(source, tmp_path / "snapshots")


def rewrite(path: Path, change) -> None:
    document = yaml.safe_load(path.read_text())
    change(document)
    path.write_text(yaml.safe_dump(document, sort_keys=False))


def test_existing_catalogs_match_legacy_loaders(provider: FileDatasetProvider) -> None:
    typed_provider: DatasetProvider = provider
    snapshot = provider.capture()
    rules = typed_provider.get_rules(snapshot, ("threats", "mapping_rules"), MatchingRules)
    assert rules.threats == load_threats()
    assert rules.rules == load_mapping_rules()
    controls = provider.get_resource(snapshot, "controls", ControlCatalog)
    assert {item.control_family: item for item in controls.controls} == load_controls()
    assert DatasetSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    assert len(snapshot.resources) == 3
    for resource in snapshot.resources:
        source = provider.dataset_dir / f"{resource.resource_id}.yaml"
        assert resource.payload.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()


def test_pin_survives_source_edits_and_process_restart(provider: FileDatasetProvider) -> None:
    old = provider.capture()
    original = provider.get_rules(old, ("threats", "mapping_rules"), MatchingRules)
    rewrite(provider.dataset_dir / "threats.yaml", lambda doc: doc["threats"][0].update(title="Changed by owner"))
    new = provider.capture()
    assert new.dataset.sha256 != old.dataset.sha256
    assert new.dataset.version == old.dataset.version
    # Reopening the provider does not require the original source directory.
    provider.dataset_dir.rename(provider.dataset_dir.with_name("moved-source"))
    reopened = FileDatasetProvider(provider.dataset_dir, provider.snapshot_dir)
    assert reopened.resolve(old.dataset) == old
    assert reopened.get_rules(old, ("mapping_rules", "threats"), MatchingRules) == original
    assert reopened.get_rules(new, ("threats", "mapping_rules"), MatchingRules).threats["THR-01"].title == "Changed by owner"


def test_capture_is_repeatable_and_concurrent(provider: FileDatasetProvider) -> None:
    with ThreadPoolExecutor(max_workers=3) as pool:
        snapshots = list(pool.map(lambda _: provider.capture(), range(3)))
    assert snapshots[0] == snapshots[1] == snapshots[2]
    # Resource declaration order has no semantic effect on the content pin.
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"].reverse())
    assert provider.capture() == snapshots[0]
    assert len(list(provider.snapshot_dir.iterdir())) == 1


def test_consumers_receive_independent_rule_objects(provider: FileDatasetProvider) -> None:
    snapshot = provider.capture()
    first = provider.get_rules(snapshot, ("threats", "mapping_rules"), MatchingRules)
    title = first.threats["THR-01"].title
    first.threats["THR-01"].title = "consumer mutation"
    first.rules.clear()
    second = provider.get_rules(snapshot, ("threats", "mapping_rules"), MatchingRules)
    assert second.threats["THR-01"].title == title
    assert len(second.rules) > 0


@pytest.mark.parametrize("rules_type,resource_ids", [
    (ScoringRules, ("scoring_policy",)),
    (TreatmentRules, ("controls", "treatment_policy")),
    (EnrichmentRules, ("enrichment_policy",)),
    (ExportRules, ("export_policy",)),
])
def test_missing_owner_policies_are_explicit_not_invented(provider, rules_type, resource_ids) -> None:
    with pytest.raises(MissingDatasetResource, match="owner must supply"):
        provider.get_rules(provider.capture(), resource_ids, rules_type)


def test_added_policy_resource_uses_its_registered_typed_view(provider: FileDatasetProvider) -> None:
    # Fixture data only; production scoring-policy content remains the owner's job.
    document = {
        "schema_version": "1.0.0",
        "data": {
            "exposure_likelihood": {"internet": 4, "partner_vpn": 3, "internal": 2, "air_gapped": 1},
            "maturity_reduction": {0: 0, 1: 0, 2: 1, 3: 1, 4: 2},
            "severity_bands": [
                {"rating": "LOW", "max_score": 3}, {"rating": "MEDIUM", "max_score": 6},
                {"rating": "HIGH", "max_score": 9}, {"rating": "CRITICAL", "max_score": 16},
            ],
        },
    }
    (provider.dataset_dir / "scoring_policy.yaml").write_text(yaml.safe_dump(document))
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"].append({
        "resource_id": "scoring_policy", "path": "scoring_policy.yaml",
        "contract": {"name": "ScoringRules", "version": "1.0.0"},
    }))
    snapshot = provider.capture()
    assert provider.get_rules(snapshot, ("scoring_policy",), ScoringRules) == ScoringRules.model_validate(document["data"])
    assert provider.get_resource(snapshot, "scoring_policy", ScoringRules).maturity_reduction[4] == 2


@pytest.mark.parametrize("target,change,match", [
    ("threats.yaml", lambda doc: doc["threats"].append(doc["threats"][0]), "Duplicate threat"),
    ("mapping_rules.yaml", lambda doc: doc["rules"][0].update(threat_id="missing"), "unknown threat"),
    ("mapping_rules.yaml", lambda doc: doc["rules"].append(doc["rules"][0]), "Duplicate mapping_rule"),
    ("controls.yaml", lambda doc: doc["controls"].append(doc["controls"][0]), "Duplicate control"),
    ("controls.yaml", lambda doc: doc["controls"][1].update(control_family="WAF_API"), "Duplicate control_family"),
    ("threats.yaml", lambda doc: doc["threats"][0].update(control_family="UNDEFINED"), "unknown control family"),
    ("controls.yaml", lambda doc: doc["controls"][0].update(target_maturity=5), "target_maturity"),
    ("manifest.yaml", lambda doc: doc["resources"].append(doc["resources"][0]), "Duplicate dataset_resource"),
    ("manifest.yaml", lambda doc: doc.update(schema_version="99.0"), "schema_version"),
])
def test_invalid_packages_fail_before_archiving(provider, target, change, match) -> None:
    rewrite(provider.dataset_dir / target, change)
    with pytest.raises(DatasetValidationError, match=match):
        provider.capture()
    assert not provider.snapshot_dir.exists()


@pytest.mark.parametrize("content", [b"", b"- list\n- instead\n", b"schema_version: [", b"schema_version: 1\nschema_version: 2", b"!!python/object:builtins.object {}"])
def test_malformed_or_ambiguous_yaml_is_rejected(provider, content) -> None:
    (provider.dataset_dir / "threats.yaml").write_bytes(content)
    with pytest.raises(DatasetValidationError):
        provider.capture()


def test_missing_files_and_unsupported_contracts(provider: FileDatasetProvider) -> None:
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"][0].update(path="missing.yaml"))
    with pytest.raises(MissingDatasetResource, match="missing.yaml"):
        provider.capture()
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"][0].update(path="threats.yaml", contract={"name": "ThreatCatalog", "version": "99.0"}))
    with pytest.raises(UnsupportedDatasetContract, match="ThreatCatalog@99.0"):
        provider.capture()


@pytest.mark.parametrize("path", ["../outside.yaml", "/outside.yaml", "C:\\outside.yaml", "folder/../../outside.yaml"])
def test_resource_paths_must_stay_in_the_package(provider, path) -> None:
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"][0].update(path=path))
    with pytest.raises(DatasetValidationError, match="relative"):
        provider.capture()


def test_source_symlink_cannot_escape_the_package(provider: FileDatasetProvider, tmp_path: Path) -> None:
    outside = tmp_path / "outside.yaml"
    outside.write_bytes((provider.dataset_dir / "threats.yaml").read_bytes())
    link = provider.dataset_dir / "linked.yaml"
    link.symlink_to(outside)
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"][0].update(path="linked.yaml"))
    with pytest.raises(DatasetValidationError, match="escapes"):
        provider.capture()


def test_tampered_snapshot_is_never_silently_rebuilt(provider: FileDatasetProvider) -> None:
    snapshot = provider.capture()
    archive_file = next((provider.snapshot_dir / snapshot.dataset.sha256 / "resources").iterdir())
    archive_file.write_bytes(archive_file.read_bytes() + b"\n# changed archived bytes\n")
    with pytest.raises(DatasetIntegrityError, match="does not match"):
        provider.resolve(snapshot.dataset)
    with pytest.raises(DatasetIntegrityError):
        provider.capture()


def test_forged_snapshot_references_and_wrong_requests_are_rejected(provider: FileDatasetProvider) -> None:
    snapshot = provider.capture()
    forged = snapshot.model_copy(deep=True)
    forged.resources[0].payload.ref = "different/location"
    with pytest.raises(DatasetIntegrityError, match="references"):
        provider.get_rules(forged, ("threats", "mapping_rules"), MatchingRules)
    for resource_ids in [("threats",), ("threats", "mapping_rules", "controls"), ("threats", "threats")]:
        with pytest.raises(DatasetValidationError, match="exactly"):
            provider.get_rules(snapshot, resource_ids, MatchingRules)
    with pytest.raises(DatasetValidationError, match="not a"):
        provider.get_resource(snapshot, "threats", ControlCatalog)
    with pytest.raises(MissingDatasetResource):
        provider.get_resource(snapshot, "absent", ThreatCatalog)


def test_registration_supports_a_new_module_without_editing_provider(provider: FileDatasetProvider) -> None:
    class CustomRules(ContractModel):
        label: str

    class CustomDocument(ContractModel):
        schema_version: Literal["1.0.0"]
        label: str

    (provider.dataset_dir / "custom.yaml").write_text('schema_version: "1.0.0"\nlabel: custom-data\n')
    rewrite(provider.dataset_dir / "manifest.yaml", lambda doc: doc["resources"].append({
        "resource_id": "custom", "path": "custom.yaml",
        "contract": {"name": "CustomDocument", "version": "1.0.0"},
    }))
    extended = FileDatasetProvider(
        provider.dataset_dir, provider.snapshot_dir,
        schemas={("CustomDocument", "1.0.0"): ResourceSchema(CustomDocument)},
        views={CustomRules: RulesView(
            {"custom": ContractReference(name="CustomDocument", version="1.0.0")},
            lambda resources: {"label": resources["custom"].label},
        )},
    )
    snapshot = extended.capture()
    assert extended.get_rules(snapshot, ("custom",), CustomRules) == CustomRules(label="custom-data")
    with pytest.raises(UnsupportedDatasetContract, match="CustomDocument"):
        provider.resolve(snapshot.dataset)
