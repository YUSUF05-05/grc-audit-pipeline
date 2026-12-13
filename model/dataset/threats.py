"""Threat catalog data."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ThreatDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    threat_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    layer: str = Field(min_length=1)
    scenario_description: str = Field(min_length=1)
    taxonomy_refs: list[str] = Field(min_length=1)
    affected_cia: list[Literal["C", "I", "A"]] = Field(min_length=1)
    control_family: str = Field(min_length=1)


class ThreatCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    taxonomy_standards: list[str] = Field(default_factory=list)
    threats: list[ThreatDefinition] = Field(min_length=1)
