"""Pure orchestration validation; no payload decoding, storage or worker access."""

from __future__ import annotations

import hashlib
import math
from collections import deque
from datetime import datetime, timedelta, timezone

from arch.models.message.data import Data
from arch.models.message.metadata import Metadata
from arch.models.message.delivery import Delivery
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.message.state import ComputationState
from arch.models.orchestrator.phase import Phase
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.source import Source
from arch.models.orchestrator.workflow import Workflow
from arch.models.worker.computation import Computation


def text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{name} must be valid Unicode.") from exc


def clock(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime.")


def delayed(now: datetime, seconds: float) -> datetime:
    """Use elapsed seconds in UTC, including across local clock changes."""
    try:
        return now.astimezone(timezone.utc) + timedelta(seconds=seconds)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Duration exceeds the supported datetime range.") from exc


def error(value: CoreError) -> None:
    if not isinstance(value, CoreError):
        raise ValueError("Failed dispatch requires a CoreError.")
    text(value.code, "error.code")
    if not isinstance(value.message, str) or type(value.retryable) is not bool:
        raise ValueError("CoreError requires a message string and a boolean retryable flag.")
    try:
        value.message.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("CoreError message must be valid Unicode.") from exc


def identifiers(values: tuple[str, ...], name: str) -> None:
    if not isinstance(values, tuple):
        raise ValueError(f"{name} must be an immutable tuple.")
    for value in values:
        text(value, name)
    if len(set(values)) != len(values):
        raise ValueError(f"{name} contains duplicate identifiers.")


def envelope(value: Data, name: str) -> None:
    if not isinstance(value, Data) or not isinstance(value.meta, Metadata):
        raise ValueError(f"{name} must be a Data envelope with Metadata.")
    for field in ("id", "kind", "schema", "version", "content_type"):
        text(getattr(value.meta, field), f"{name}.metadata.{field}")
    for field in ("encoding", "filename"):
        item = getattr(value.meta, field)
        if item is not None:
            text(item, f"{name}.metadata.{field}")
    if (value.content is None) == (value.reference is None):
        raise ValueError(f"{name} must contain exactly one of bytes or a reference.")
    size, checksum = value.meta.size, value.meta.checksum
    if size is not None and (type(size) is not int or size < 0):
        raise ValueError(f"{name}.metadata.size must be a nonnegative integer.")
    if checksum is not None and (
        not isinstance(checksum, str) or len(checksum) != 64
        or any(char not in "0123456789abcdef" for char in checksum)
    ):
        raise ValueError(f"{name}.metadata.checksum must be a lowercase SHA-256 digest.")
    if value.reference is not None:
        text(value.reference, f"{name}.reference")
        return
    if not isinstance(value.content, bytes):
        raise ValueError(f"{name}.content must be bytes.")
    if size is not None and size != len(value.content):
        raise ValueError(f"{name} byte count does not match its metadata.")
    if checksum is not None and checksum != hashlib.sha256(value.content).hexdigest():
        raise ValueError(f"{name} checksum does not match its bytes.")


def receipt(value: Receipt) -> None:
    if not isinstance(value, Receipt):
        raise ValueError("Dispatch/delivery requires a Receipt.")
    for field in ("message_id", "correlation_id", "stream_id", "sender_id", "target_id", "data_id"):
        text(getattr(value, field), f"receipt.{field}")
    clock(value.occurred_at)
    if value.status not in ("queued", "received"):
        raise ValueError("Receipt status must be queued or received.")


def delivery(value: Delivery, target: str, correlation: str) -> None:
    if not isinstance(value, Delivery) or not isinstance(value.request, Request):
        raise ValueError("Observation requires a Delivery with a Request.")
    request = value.request
    for field in ("message_id", "correlation_id", "operation", "sender_id", "target_id", "data_id", "parent_id"):
        text(getattr(request, field), f"request.{field}")
    envelope(value.data, "observation")
    receipt(value.receipt)
    for field in ("message_id", "correlation_id", "sender_id", "target_id", "data_id"):
        if getattr(request, field) != getattr(value.receipt, field):
            raise ValueError(f"Delivery receipt does not match request.{field}.")
    if value.receipt.status != "received":
        raise ValueError("Observation requires a received delivery.")
    if (request.target_id, request.correlation_id, request.data_id) != (target, correlation, value.data.meta.id):
        raise ValueError("Observation target, correlation or data ID does not match.")


def lifecycle(value: ComputationState, request: Request, unit: Computation) -> None:
    if not isinstance(value, ComputationState):
        raise ValueError("Lifecycle notification requires a decoded ComputationState.")
    if (value.request_id, value.correlation_id, value.worker_id, value.module_id, value.module_version) != (
        request.parent_id, request.correlation_id, unit.worker_id, unit.module_id, unit.module_version,
    ):
        raise ValueError("Lifecycle identity does not match the active computation attempt.")
    clock(value.occurred_at)
    if type(value.sequence) is not int or value.sequence < 1:
        raise ValueError("Lifecycle sequence must be a positive integer.")
    if value.state not in ("running", "completed", "failed") or value.phase not in ("input", "process", "output"):
        raise ValueError("Invalid lifecycle state or phase.")
    if value.state == "completed":
        if value.phase != "output" or value.error_type is not None or value.error_message is not None:
            raise ValueError("Completion requires output phase without an error.")
        text(value.result_id, "completion.result_id")
        text(value.result_message_id, "completion.result_message_id")
    else:
        if value.result_id is not None or value.result_message_id is not None:
            raise ValueError("Only completion may reference a result.")
        if value.state == "running" and (value.error_type is not None or value.error_message is not None):
            raise ValueError("Running notification cannot carry an error.")
        if value.state == "failed":
            text(value.error_type, "failure.error_type")
            # Exception messages may legitimately be empty strings.
            if not isinstance(value.error_message, str):
                raise ValueError("Failure requires an error message string.")
            error(CoreError(value.error_type, value.error_message, True))


def policy(value: Policy, phase_id: str) -> None:
    if not isinstance(value, Policy):
        raise ValueError(f"Phase '{phase_id}' requires a Policy.")
    if type(value.max_attempts) is not int or value.max_attempts < 1:
        raise ValueError(f"Phase '{phase_id}' max_attempts must be a positive integer.")
    for field in ("retry_delay_seconds", "timeout_seconds"):
        number = getattr(value, field)
        if field == "timeout_seconds" and number is None:
            continue
        try:
            finite = type(number) in (int, float) and math.isfinite(number)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"Phase '{phase_id}' {field} must be a finite number.")
        if number < 0 or (field == "timeout_seconds" and number == 0):
            raise ValueError(f"Phase '{phase_id}' {field} is outside its allowed range.")
        try:
            timedelta(seconds=number)
        except OverflowError as exc:
            raise ValueError(f"Phase '{phase_id}' {field} exceeds the supported duration range.") from exc


def workflow(value: Workflow, submission: Data) -> None:
    if not isinstance(value, Workflow):
        raise ValueError("Start requires a Workflow definition.")
    for field in ("id", "version", "operation"):
        text(getattr(value, field), f"workflow.{field}")
    if not isinstance(value.phases, tuple) or not value.phases:
        raise ValueError("Workflow phases must be a nonempty immutable tuple.")
    identifiers(value.outputs, "workflow.outputs")
    phases = {}
    workers = {}
    data_ids = {submission.meta.id: submission}
    for phase in value.phases:
        if not isinstance(phase, Phase):
            raise ValueError("Every workflow phase must be a Phase.")
        text(phase.id, "phase.id")
        if phase.id in phases:
            raise ValueError(f"Duplicate phase ID: '{phase.id}'.")
        phases[phase.id] = phase
        if not isinstance(phase.unit, Computation):
            raise ValueError(f"Phase '{phase.id}' requires a computation configuration.")
        for field in (
            "worker_id", "module_id", "module_version", "input_schema", "input_version",
            "output_schema", "output_version", "output_content_type",
        ):
            text(getattr(phase.unit, field), f"phase '{phase.id}'.unit.{field}")
        previous = workers.setdefault(phase.unit.worker_id, phase.unit)
        if previous != phase.unit:
            raise ValueError(f"Worker '{phase.unit.worker_id}' has conflicting unit configurations.")
        policy(phase.policy, phase.id)
        identifiers(phase.dependencies, f"phase '{phase.id}' dependencies")
        if not isinstance(phase.source, Source):
            raise ValueError(f"Phase '{phase.id}' requires an input Source.")
        envelope(phase.rules, f"phase '{phase.id}' rules")
        previous_data = data_ids.setdefault(phase.rules.meta.id, phase.rules)
        if previous_data != phase.rules:
            raise ValueError(f"Data ID '{phase.rules.meta.id}' describes conflicting payloads.")

    for output in value.outputs:
        if output not in phases:
            raise ValueError(f"Unknown workflow output phase: '{output}'.")

    incoming = {}
    followers = {phase_id: [] for phase_id in phases}
    for phase in value.phases:
        for dependency in phase.dependencies:
            if dependency not in phases:
                raise ValueError(f"Phase '{phase.id}' has unknown dependency '{dependency}'.")
            if dependency == phase.id:
                raise ValueError(f"Phase '{phase.id}' cannot depend on itself.")
            followers[dependency].append(phase.id)
        incoming[phase.id] = len(phase.dependencies)
        source = phase.source
        if source.origin == "submission":
            if source.phase_id is not None:
                raise ValueError("Submission sources cannot specify a phase ID.")
            schema, version = submission.meta.schema, submission.meta.version
        elif source.origin == "phase":
            text(source.phase_id, "source.phase_id")
            if source.phase_id not in phases:
                raise ValueError(f"Phase '{phase.id}' has unknown source phase '{source.phase_id}'.")
            if source.phase_id not in phase.dependencies:
                raise ValueError(f"Phase '{phase.id}' must declare its source phase as a dependency.")
            producer = phases[source.phase_id].unit
            schema, version = producer.output_schema, producer.output_version
        else:
            raise ValueError(f"Unknown input source origin: '{source.origin}'.")
        if (schema, version) != (phase.unit.input_schema, phase.unit.input_version):
            raise ValueError(f"Phase '{phase.id}' input schema/version is incompatible with its source.")

    # Iterative traversal also supports deep graphs without recursion limits.
    ready = deque(sorted(phase_id for phase_id, count in incoming.items() if count == 0))
    visited = 0
    while ready:
        phase_id = ready.popleft()
        visited += 1
        for child in followers[phase_id]:
            incoming[child] -= 1
            if incoming[child] == 0:
                ready.append(child)
    if visited != len(phases):
        raise ValueError("Workflow dependencies contain a cycle.")
