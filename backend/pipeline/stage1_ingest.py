"""Stage 1: Canonical IS input parsing, validation, and system-graph builder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from backend.contracts.domain.graph.models.graph import CanonicalSystemGraph
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.domain.graph.models.edge import GraphEdge
from backend.contracts.domain.graph.models.node import GraphNode
from backend.contracts.domain.system.models.input import InformationSystemInput

DEFAULT_TRUST_ZONE: dict[ExposureLevel, str] = {
    ExposureLevel.INTERNET: "dmz",
    ExposureLevel.PARTNER_VPN: "partner",
    ExposureLevel.INTERNAL: "internal",
    ExposureLevel.AIR_GAPPED: "restricted",
}

_CANONICAL_ZONE_ORDER: tuple[str, ...] = (
    "external",
    "dmz",
    "partner",
    "internal",
    "restricted",
)


class IngestionError(ValueError):
    """Raised when raw JSON/YAML input cannot be parsed as a valid mapping."""


def parse_raw_input(
    raw_content: str | bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    """Parse raw JSON or YAML text/bytes into a top-level dictionary."""
    if isinstance(raw_content, bytes):
        try:
            text = raw_content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IngestionError("Input payload must be valid UTF-8.") from exc
    else:
        text = raw_content

    if not text or not text.strip():
        raise IngestionError("Input payload is empty.")

    ct = (content_type or "").lower()
    parsed: Any
    if "json" in ct:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise IngestionError(f"Invalid JSON payload: {exc.msg}") from exc
    else:
        try:
            parsed = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise IngestionError(f"Invalid YAML/JSON payload: {exc}") from exc

    if not isinstance(parsed, dict):
        raise IngestionError(
            "Top-level input must be a JSON object or YAML mapping."
        )
    return parsed


def validate_is_input(
    payload: dict[str, Any] | InformationSystemInput,
) -> InformationSystemInput:
    """Validate raw mapping data against the canonical InformationSystemInput contract."""
    if isinstance(payload, InformationSystemInput):
        return payload
    return InformationSystemInput.model_validate(payload)


def _resolve_asset_zone(trust_zone: str | None, exposure: ExposureLevel) -> str:
    """Normalize explicit trust_zone or fall back to the exposure default."""
    if trust_zone and trust_zone.strip():
        return trust_zone.strip().lower()
    return DEFAULT_TRUST_ZONE[exposure]


def build_system_graph(is_input: InformationSystemInput) -> CanonicalSystemGraph:
    """Construct a deterministic CanonicalSystemGraph from a validated IS input."""
    asset_ids = {asset.id for asset in is_input.assets}

    external_actor_ids: list[str] = []
    seen_external: set[str] = set()
    for flow in is_input.data_flows:
        for endpoint in (flow.src, flow.dst):
            if endpoint not in asset_ids and endpoint not in seen_external:
                seen_external.add(endpoint)
                external_actor_ids.append(endpoint)

    nodes: list[GraphNode] = []
    node_zone: dict[str, str] = {}
    zone_members: dict[str, list[str]] = {}

    for actor_id in external_actor_ids:
        zone = "external"
        nodes.append(
            GraphNode(
                id=actor_id,
                label=actor_id.replace("_", " "),
                kind="external_actor",
                asset_type=None,
                trust_zone=zone,
                exposure=None,
                cia_max=None,
            )
        )
        node_zone[actor_id] = zone
        zone_members.setdefault(zone, []).append(actor_id)

    for asset in is_input.assets:
        zone = _resolve_asset_zone(asset.trust_zone, asset.exposure)
        nodes.append(
            GraphNode(
                id=asset.id,
                label=asset.name.strip() if asset.name and asset.name.strip() else asset.id,
                kind="asset",
                asset_type=asset.type,
                trust_zone=zone,
                exposure=asset.exposure,
                cia_max=asset.cia_req.max_impact,
            )
        )
        node_zone[asset.id] = zone
        zone_members.setdefault(zone, []).append(asset.id)

    edges = [
        GraphEdge(
            src=flow.src,
            dst=flow.dst,
            protocol=flow.protocol,
            auth=flow.auth,
            data_class=flow.data_class,
            crosses_trust_boundary=(node_zone[flow.src] != node_zone[flow.dst]),
        )
        for flow in is_input.data_flows
    ]

    ordered_zones: dict[str, list[str]] = {}
    for zone in _CANONICAL_ZONE_ORDER:
        if zone in zone_members:
            ordered_zones[zone] = zone_members[zone]
    for zone, members in zone_members.items():
        if zone not in ordered_zones:
            ordered_zones[zone] = members

    return CanonicalSystemGraph(
        nodes=nodes,
        edges=edges,
        trust_zones=ordered_zones,
    )


def ingest(
    source: dict[str, Any] | str | bytes | Path | InformationSystemInput,
    content_type: str | None = None,
) -> tuple[InformationSystemInput, CanonicalSystemGraph]:
    """Parse, validate, and normalize any IS input source into (input, system_graph)."""
    if isinstance(source, InformationSystemInput):
        validated = source
    elif isinstance(source, Path):
        if not source.exists():
            raise IngestionError(f"Input file not found: {source}")
        raw_text = source.read_text(encoding="utf-8")
        validated = validate_is_input(parse_raw_input(raw_text, content_type=content_type))
    elif isinstance(source, (str, bytes)):
        validated = validate_is_input(parse_raw_input(source, content_type=content_type))
    elif isinstance(source, dict):
        validated = validate_is_input(source)
    else:
        raise IngestionError(f"Unsupported input source type: {type(source).__name__}")

    return validated, build_system_graph(validated)
