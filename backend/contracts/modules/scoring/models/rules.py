"""modules / scoring / models / rules: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.modules.scoring.models.band import SeverityBand
from backend.contracts.modules.scoring.types import Maturity
from backend.contracts.modules.scoring.types import Reduction
from backend.contracts.modules.scoring.types import Scale
from pydantic import Field
from pydantic import model_validator


class ScoringRules(ContractModel):
    """Policy data, not executable formula text. Domain owner implements its use.

    Existing RiskItem severity validation remains unchanged in this migration;
    changing severity semantics also requires a coordinated domain version change.
    """

    exposure_likelihood: dict[ExposureLevel, Scale]
    maturity_reduction: dict[Maturity, Reduction]
    severity_bands: tuple[SeverityBand, ...] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def validate_policy_coverage(self) -> ScoringRules:
        if set(self.exposure_likelihood) != set(ExposureLevel):
            raise ValueError("Scoring rules must cover every exposure level.")
        if set(self.maturity_reduction) != set(range(5)):
            raise ValueError("Scoring rules must cover maturity levels 0 through 4.")
        limits = [band.max_score for band in self.severity_bands]
        if limits != sorted(set(limits)) or limits[-1] != 16:
            raise ValueError("Severity bands must increase strictly and cover scores through 16.")
        if [band.rating for band in self.severity_bands] != list(RiskRating):
            raise ValueError("Severity bands must be LOW, MEDIUM, HIGH, CRITICAL in that order.")
        return self
