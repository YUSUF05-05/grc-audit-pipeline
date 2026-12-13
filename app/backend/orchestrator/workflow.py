"""Describe how existing workers exchange data during an assessment."""

from model.backend.orchestrator.core import Decision
from model.src.stream import JSONValue

from .core import Core


def _fields(value: JSONValue) -> dict[str, JSONValue]:
    if not isinstance(value, dict):
        raise ValueError("An assessment step must return a JSON object.")
    return value


def _scoring_input(results: dict[str, JSONValue]) -> JSONValue:
    return {"system": _fields(results["assess"])["system"], "scenarios": _fields(results["match"])["scenarios"]}


def _organization(results: dict[str, JSONValue]) -> JSONValue:
    return _fields(_fields(results["assess"])["system"])["organization_context"]


def _treatment_input(results: dict[str, JSONValue]) -> JSONValue:
    return {"organization_context": _organization(results), "risk_evaluation": _fields(results["score"])["risk_evaluation"]}


def _assessment_input(results: dict[str, JSONValue]) -> JSONValue:
    return {
        "organization_context": _organization(results),
        "system_graph": _fields(results["assess"])["system_graph"],
        **_fields(results["score"]),
        **_fields(results["treat"]),
    }


def assessment_core() -> Core:
    return Core(
        {"assess": Decision("match", "matching"), "match": Decision("score", "scoring"),
         "score": Decision("treat", "treatment"), "treat": Decision("assemble", "audit")},
        operation="assess",
        inputs={"match": _scoring_input, "score": _treatment_input, "treat": _assessment_input},
    )
