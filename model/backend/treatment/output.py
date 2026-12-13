"""Worker output data."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from model.backend.treatment.card import ControlAuditCard
from model.backend.treatment.item import RTPItem


class TreatmentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]
