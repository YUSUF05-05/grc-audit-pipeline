"""Control catalog data."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ControlDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    control_id: str = Field(min_length=1)
    control_family: str = Field(min_length=1)
    title: str = Field(min_length=1)
    owner_role: str = Field(min_length=1)
    target_maturity: int = Field(ge=1, le=4)
    iso_27001_controls: list[str] = Field(min_length=1)
    cis_v8_controls: list[str] = Field(min_length=1)
    implementation_actions: str = Field(min_length=1)
    engineering_steps: list[str] = Field(min_length=1)
    verification_checklist: list[str] = Field(min_length=1)
    kpis_kris: list[str] = Field(min_length=1)


class ControlCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    standard_references: list[str] = Field(default_factory=list)
    controls: list[ControlDefinition] = Field(min_length=1)
