"""File-backed dataset provider with durable, content-addressed package snapshots."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TypeVar, cast

from pydantic import BaseModel, ValidationError

from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.datasets.models.manifest import DatasetManifest
from backend.contracts.datasets.models.reference import DatasetReference
from backend.contracts.datasets.models.resource import DatasetResource
from backend.contracts.datasets.models.snapshot import DatasetSnapshot
from backend.datasets.errors import (
    DatasetIntegrityError,
    DatasetValidationError,
    MissingDatasetResource,
    UnsupportedDatasetContract,
)
from backend.datasets.models.schema import ResourceSchema
from backend.datasets.models.view import RulesView
from backend.datasets.registry import (
    default_schemas,
    default_views,
)
from backend.datasets.validation import (
    parse_document,
    validate_catalog_links,
)

RulesT = TypeVar("RulesT")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _resource_filename(resource_id: str) -> str:
    return hashlib.sha256(resource_id.encode("utf-8")).hexdigest() + ".yaml"


def _package_reference(manifest: DatasetManifest, files: Mapping[str, bytes]) -> DatasetReference:
    metadata = manifest.model_dump(mode="json")
    metadata["resources"] = sorted(metadata["resources"], key=lambda resource: resource["resource_id"])
    digest = hashlib.sha256(_json_bytes({
        "manifest": metadata,
        "resources": {key: hashlib.sha256(value).hexdigest() for key, value in files.items()},
    })).hexdigest()
    return DatasetReference(dataset_id=manifest.dataset_id, version=manifest.version, sha256=digest)


class FileDatasetProvider:
    """Importing or constructing a provider performs no writes.

    capture() validates current source files and atomically archives their bytes.
    resolve()/get_rules() only read archived bytes, never today's source files.
    Every read rechecks the pin; each caller receives fresh model instances.
    """

    def __init__(
        self,
        dataset_dir: Path | str = REPO_ROOT / "knowledge_base",
        snapshot_dir: Path | str = REPO_ROOT / ".dataset_snapshots",
        *,
        schemas: Mapping[tuple[str, str], ResourceSchema] | None = None,
        views: Mapping[type[BaseModel], RulesView] | None = None,
    ) -> None:
        self.dataset_dir = Path(dataset_dir).resolve()
        self.snapshot_dir = Path(snapshot_dir).resolve()
        self.schemas = default_schemas() | dict(schemas or {})
        self.views = default_views() | dict(views or {})

    @staticmethod
    def _read(path: Path, root: Path) -> bytes:
        if not path.resolve().is_relative_to(root):
            raise DatasetValidationError(f"Resource path escapes its package: {path.name}.")
        try:
            return path.read_bytes()
        except OSError as exc:
            raise MissingDatasetResource(f"Cannot read dataset resource '{path}': {exc.strerror}.") from exc

    @staticmethod
    def _manifest(content: bytes) -> DatasetManifest:
        try:
            return DatasetManifest.model_validate(parse_document(content, "manifest"))
        except ValidationError as exc:
            raise DatasetValidationError(f"Invalid dataset manifest: {exc}") from exc

    def _decode(self, manifest: DatasetManifest, files: Mapping[str, bytes]) -> dict[str, BaseModel]:
        values = {}
        for resource in manifest.resources:
            key = (resource.contract.name, resource.contract.version)
            decoder = self.schemas.get(key)
            if decoder is None:
                raise UnsupportedDatasetContract(f"Unsupported resource contract: {key[0]}@{key[1]}.")
            try:
                document = decoder.document_type.model_validate(parse_document(files[resource.resource_id], resource.resource_id))
                values[resource.resource_id] = decoder.extract(document)
            except ValidationError as exc:
                raise DatasetValidationError(f"Invalid resource '{resource.resource_id}': {exc}") from exc
        validate_catalog_links(values)
        return values

    @staticmethod
    def _snapshot(manifest: DatasetManifest, reference: DatasetReference, files: Mapping[str, bytes]) -> DatasetSnapshot:
        return DatasetSnapshot(dataset=reference, resources=tuple(
            DatasetResource(
                resource_id=resource.resource_id,
                payload=PayloadReference(
                    ref=f"datasets/{reference.sha256}/{resource.resource_id}",
                    contract=resource.contract,
                    sha256=hashlib.sha256(files[resource.resource_id]).hexdigest(),
                ),
            ) for resource in sorted(manifest.resources, key=lambda resource: resource.resource_id)
        ))

    def capture(self) -> DatasetSnapshot:
        manifest = self._manifest(self._read(self.dataset_dir / "manifest.yaml", self.dataset_dir))
        files = {
            resource.resource_id: self._read(self.dataset_dir / resource.path, self.dataset_dir)
            for resource in manifest.resources
        }
        self._decode(manifest, files)
        reference = _package_reference(manifest, files)
        destination = self.snapshot_dir / reference.sha256
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with tempfile.TemporaryDirectory(prefix=".capture-", dir=self.snapshot_dir) as temporary:
                staged = Path(temporary)
                (staged / "resources").mkdir()
                (staged / "manifest.json").write_bytes(_json_bytes(manifest.model_dump(mode="json")))
                for resource_id, content in files.items():
                    (staged / "resources" / _resource_filename(resource_id)).write_bytes(content)
                try:
                    staged.rename(destination)
                except OSError:
                    # Another capture may have published the same package first.
                    if not destination.exists():
                        raise
        return self.resolve(reference)

    def _load(self, reference: DatasetReference) -> tuple[DatasetSnapshot, dict[str, BaseModel]]:
        # Revalidate models even if a caller used model_copy/model_construct.
        reference = DatasetReference.model_validate(reference.model_dump())
        directory = self.snapshot_dir / reference.sha256
        if not directory.is_dir():
            raise MissingDatasetResource(f"Dataset snapshot '{reference.sha256}' is not available; capture it first.")
        try:
            manifest = self._manifest(self._read(directory / "manifest.json", directory))
            files = {
                resource.resource_id: self._read(directory / "resources" / _resource_filename(resource.resource_id), directory)
                for resource in manifest.resources
            }
            if _package_reference(manifest, files) != reference:
                raise DatasetIntegrityError(f"Snapshot '{reference.sha256}' does not match its dataset pin.")
            values = self._decode(manifest, files)
        except UnsupportedDatasetContract:
            # The package may be intact but require a decoder not installed here.
            raise
        except (MissingDatasetResource, DatasetValidationError) as exc:
            raise DatasetIntegrityError(f"Invalid archived snapshot '{reference.sha256}': {exc}") from exc
        return self._snapshot(manifest, reference, files), values

    def resolve(self, dataset: DatasetReference) -> DatasetSnapshot:
        snapshot, _ = self._load(dataset)
        return snapshot

    def _resources(self, snapshot: DatasetSnapshot) -> dict[str, BaseModel]:
        verified, resources = self._load(snapshot.dataset)
        if snapshot != verified:
            raise DatasetIntegrityError("Snapshot resource references do not match the archived package.")
        return resources

    def get_resource(self, snapshot: DatasetSnapshot, resource_id: str, resource_type: type[RulesT]) -> RulesT:
        resources = self._resources(snapshot)
        if resource_id not in resources:
            raise MissingDatasetResource(f"Dataset has no '{resource_id}' resource; its owner must supply and register it.")
        value = resources[resource_id]
        if not isinstance(value, resource_type):
            raise DatasetValidationError(f"Resource '{resource_id}' is not a {resource_type.__name__}.")
        return cast(RulesT, value)

    def get_rules(self, snapshot: DatasetSnapshot, resource_ids: tuple[str, ...], rules_type: type[RulesT]) -> RulesT:
        view = self.views.get(rules_type)
        if view is None:
            raise DatasetValidationError(f"No rule view is registered for {rules_type.__name__}.")
        if len(resource_ids) != len(set(resource_ids)) or set(resource_ids) != set(view.resources):
            required = ", ".join(sorted(view.resources))
            raise DatasetValidationError(f"{rules_type.__name__} requires exactly these resources: {required}.")
        resources = self._resources(snapshot)
        metadata = {resource.resource_id: resource.payload.contract for resource in snapshot.resources}
        for resource_id, contract in view.resources.items():
            if resource_id not in resources:
                raise MissingDatasetResource(f"{rules_type.__name__} requires missing '{resource_id}'; its owner must supply and register it.")
            if metadata[resource_id] != contract:
                raise DatasetValidationError(f"Resource '{resource_id}' does not match the rule view's declared contract.")
        selected = {resource_id: resources[resource_id] for resource_id in resource_ids}
        model = cast(type[BaseModel], rules_type)
        try:
            return cast(RulesT, model.model_validate(view.build(selected)))
        except (ValidationError, ValueError, KeyError, TypeError) as exc:
            raise DatasetValidationError(f"Cannot assemble {rules_type.__name__}: {exc}") from exc
