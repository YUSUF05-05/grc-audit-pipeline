"""Build the canonical system graph from validated form data."""

from app.src.common import max_impact
from model.backend.graph import CanonicalSystemGraph, GraphEdge, GraphNode
from model.backend.system import InformationSystemInput
from model.dataset import ExposureLevel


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
                cia_max=max_impact(asset.cia_req),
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
