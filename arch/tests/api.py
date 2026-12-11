"""Contract checks only: no API implementation, endpoints or orchestrator runtime."""

from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError, fields
from datetime import datetime, timezone

import pytest

from arch.interfaces.api import APIInterface
from arch.models.api.acceptance import Acceptance
from arch.models.api.cancellation import Cancellation
from arch.models.api.error import APIError
from arch.models.api.event import Event
from arch.models.api.result import Result
from arch.models.api.state import ExecutionState
from arch.models.api.status import Status
from arch.models.api.submission import Submission
from arch.models.message.data import Data
from arch.models.message.metadata import Metadata


class ReadOnlyAPI:
    """Test-only external-port implementation, without internal queues/workers."""

    def __init__(self, records):
        self.records = tuple(records)

    async def submit(self, req, data):
        raise NotImplementedError

    async def status(self, requestId):
        raise NotImplementedError

    async def result(self, requestId):
        raise NotImplementedError

    async def cancel(self, requestId, reason=None):
        raise NotImplementedError

    async def events(self, requestId, *, after=0):
        for record in self.records:
            if record.request_id == requestId and record.sequence > after:
                yield record


def payload(kind="event", *, reference=None):
    return Data(
        meta=Metadata("DATA-1", kind, "Example", "1.0.0", "application/octet-stream"),
        content=b"\x00\xffopaque" if reference is None else None,
        reference=reference,
    )


def test_external_submission_has_no_worker_or_queue_routing_fields():
    names = {field.name for field in fields(Submission)}
    assert names == {"operation", "correlation_id", "idempotency_key"}
    submission = Submission("example.operation", "CORRELATION-1", "RETRY-KEY-1")
    with pytest.raises(FrozenInstanceError):
        submission.operation = "other"


@pytest.mark.parametrize("state", list(ExecutionState))
def test_status_and_result_share_the_execution_state_vocabulary(state):
    status = Status("REQUEST-1", "CORRELATION-1", state, datetime.now(timezone.utc))
    result = Result("REQUEST-1", state)
    assert status.state == result.state
    assert status.progress_percent is None
    assert result.outputs == ()


def test_results_and_events_reuse_opaque_data_without_decoding_or_duplication():
    binary = payload("result")
    reference = payload("document", reference="artifacts/report.bin")
    result = Result("REQUEST-1", ExecutionState.RUNNING, outputs=(binary, reference))
    event = Event("REQUEST-1", 1, datetime.now(timezone.utc), binary)
    assert result.outputs[0] is event.data
    assert result.outputs[1].reference == "artifacts/report.bin"
    assert binary.content == b"\x00\xffopaque"
    with pytest.raises(FrozenInstanceError):
        event.sequence = 2


def test_cancellation_receipt_does_not_imply_terminal_execution():
    now = datetime.now(timezone.utc)
    receipt = Cancellation("REQUEST-1", "CORRELATION-1", now, "User requested")
    status = Status("REQUEST-1", "CORRELATION-1", ExecutionState.RUNNING, now, cancellation_requested=True)
    assert receipt.request_id == status.request_id
    assert status.state is ExecutionState.RUNNING
    assert status.cancellation_requested


def test_acceptance_and_expected_errors_are_distinct_from_execution_completion():
    accepted = Acceptance("REQUEST-1", "CORRELATION-1", datetime.now(timezone.utc))
    rejected = APIError("operation.unknown", "Operation is not registered", correlation_id="CORRELATION-2")
    assert accepted.state == "accepted"
    assert rejected.request_id is None
    assert not rejected.retryable


def test_event_subscribers_have_independent_cursors_and_do_not_consume_history():
    async def run():
        now = datetime.now(timezone.utc)
        records = (
            Event("REQUEST-1", 1, now, payload()),
            Event("REQUEST-1", 2, now, payload()),
            Event("REQUEST-2", 1, now, payload()),
        )
        api = ReadOnlyAPI(records)
        assert isinstance(api, APIInterface)
        assert not isinstance(object(), APIInterface)
        first = [item async for item in api.events("REQUEST-1")]
        resumed = [item async for item in api.events("REQUEST-1", after=1)]
        second = [item async for item in api.events("REQUEST-1")]
        assert [item.sequence for item in first] == [1, 2]
        assert [item.sequence for item in resumed] == [2]
        assert first == second
        assert api.records == records
    asyncio.run(run())
