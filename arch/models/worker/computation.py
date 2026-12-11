"""Identity and payload contracts of a reusable computation worker."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Computation:
    worker_id: str
    module_id: str
    module_version: str
    input_schema: str
    input_version: str
    output_schema: str
    output_version: str
    output_content_type: str = "application/json"
