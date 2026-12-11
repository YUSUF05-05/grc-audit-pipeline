"""Run explicitly: python -m pytest -q arch/tests/worker.py."""

from __future__ import annotations

import ast
import asyncio
import hashlib
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from arch.backend.worker.generic import GenericWorker
from arch.interfaces.worker import WorkerInterface
from arch.models.message.data import Data
from arch.models.message.metadata import Metadata
from arch.models.message.request import Request
from arch.models.stream.generic import Stream
from arch.models.worker.generic import Worker


class Payloads:
    """Test-only keyed data queue; production infrastructure is injected later."""

    def __init__(self):
        self.items = {}

    async def put(self, message_id, data):
        if message_id in self.items:
            raise ValueError("Duplicate message ID")
        self.items[message_id] = data

    async def get(self, message_id):
        return self.items[message_id]

    async def delete(self, message_id):
        self.items.pop(message_id, None)


def stream(name):
    return Stream(id=name, requests=asyncio.Queue(), data=Payloads())


def data(content=b'{"state":"running"}', kind="event", identifier="DATA-1"):
    return Data(
        meta=Metadata(id=identifier, kind=kind, schema="Example", version="1.0.0", content_type="application/json"),
        content=content,
    )


def request(message="MSG-1", data_id="DATA-1", sender="A", target="B"):
    return Request(
        message_id=message, correlation_id="ASSESSMENT-1", operation="unit.request",
        sender_id=sender, target_id=target, data_id=data_id,
    )


def pair():
    source, destination = stream("stream-A"), stream("stream-B")
    return (
        GenericWorker(Worker("A", source), {"B": destination}),
        GenericWorker(Worker("B", destination), {}),
    )


def test_models_have_only_fields_and_single_word_filenames():
    for path in (Path(__file__).resolve().parents[1] / "models").rglob("*.py"):
        tree = ast.parse(path.read_text())
        assert not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) for node in ast.walk(tree)), path
        if path.name != "__init__.py":
            assert "_" not in path.stem
            assert len([node for node in tree.body if isinstance(node, ast.ClassDef)]) == 1


def test_generic_worker_satisfies_the_shared_interface_without_inheritance():
    sender, receiver = pair()
    assert isinstance(sender, WorkerInterface)
    assert isinstance(receiver, WorkerInterface)
    assert not isinstance(object(), WorkerInterface)


def test_worker_has_no_domain_pipeline_or_orchestrator_dependencies():
    for path in (Path(__file__).resolve().parents[1]).rglob("*.py"):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("backend."), path


@pytest.mark.parametrize("content,kind", [
    (b'{"state":"running"}', "event"),
    (b"%PDF-1.7\x00\xff", "document"),
    (b"not decoded or interpreted by the worker", "input"),
    (b"", "result"),
])
def test_send_and_receive_opaque_bytes(content, kind):
    async def run():
        sender, receiver = pair()
        payload = data(content, kind)
        receipt = await sender.send("B", request(), payload)
        assert receipt.status == "queued"
        delivery = await receiver.recv("B")
        assert delivery.request == request()
        assert delivery.data.content == content
        assert delivery.data.meta.kind == kind
        assert delivery.data.meta.size == len(content)
        assert delivery.data.meta.checksum == hashlib.sha256(content).hexdigest()
        assert delivery.receipt.status == "received"
        assert delivery.receipt.occurred_at.tzinfo is not None
        assert receiver.worker.stream.requests.empty()
        assert not receiver.worker.stream.data.items
        assert payload.meta.checksum is None  # Input model was not mutated.
        with pytest.raises(FrozenInstanceError):
            payload.content = b"changed"
    asyncio.run(run())


def test_reference_payload_is_transferred_without_fetching_it():
    async def run():
        sender, receiver = pair()
        payload = replace(data(), content=None, reference="artifacts/report.pdf")
        await sender.send("B", request(), payload)
        assert (await receiver.recv("B")).data == payload
        assert receiver.worker.stream.requests.empty()
        assert not receiver.worker.stream.data.items
    asyncio.run(run())


def test_concurrent_messages_are_correlated_by_identity_not_fifo_payload_position():
    async def run():
        sender, receiver = pair()
        requests = [request(f"MSG-{index}", f"DATA-{index}") for index in range(40)]
        payloads = [data(str(index).encode(), identifier=req.data_id) for index, req in enumerate(requests)]
        # Prepopulate data in reverse order to prove reads are keyed.
        for req, payload in reversed(list(zip(requests, payloads))):
            await receiver.worker.stream.data.put(req.message_id, payload)
        await asyncio.gather(*(receiver.worker.stream.requests.put(req) for req in requests))
        deliveries = await asyncio.gather(*(receiver.recv("B") for _ in requests))
        actual = {delivery.request.message_id: delivery.data.content for delivery in deliveries}
        assert actual == {req.message_id: payload.content for req, payload in zip(requests, payloads)}
        assert receiver.worker.stream.requests.empty()
        assert not receiver.worker.stream.data.items
        # The same data ID can also be delivered under different message IDs.
        await asyncio.gather(sender.send("B", request("SHARED-1"), data()), sender.send("B", request("SHARED-2"), data()))
        first, second = await asyncio.gather(receiver.recv("B"), receiver.recv("B"))
        assert first.request.message_id != second.request.message_id
        assert first.data == second.data
    asyncio.run(run())


def test_transfer_preserves_context_and_creates_a_new_delivery_for_the_explicit_target():
    async def run():
        first, middle, last = stream("stream-A"), stream("stream-B"), stream("stream-C")
        sender = GenericWorker(Worker("A", first), {"B": middle})
        bridge = GenericWorker(Worker("B", middle), {"C": last})
        receiver = GenericWorker(Worker("C", last), {})
        original = request()
        await sender.send("B", original, data())
        delivery = await bridge.recv("B")
        result = data(b"processed", "result", "RESULT-1")
        receipt = await bridge.transfer("C", delivery.request, result)
        forwarded = await receiver.recv("C")
        assert receipt.message_id == forwarded.request.message_id
        assert forwarded.request.message_id != original.message_id
        assert forwarded.request.parent_id == original.message_id
        assert forwarded.request.correlation_id == original.correlation_id
        assert forwarded.request.operation == original.operation
        assert forwarded.request.sender_id == "B"
        assert forwarded.request.target_id == "C"
        assert forwarded.request.data_id == "RESULT-1"
        assert forwarded.data.content == b"processed"
        assert original.target_id == "B"
    asyncio.run(run())


def test_missing_bindings_and_other_workers_receive_streams_are_rejected():
    async def run():
        sender, receiver = pair()
        with pytest.raises(ValueError, match="orchestrator-supplied binding"):
            await sender.send("C", request(target="C"), data())
        with pytest.raises(ValueError, match="orchestrator-supplied binding"):
            await receiver.transfer("C", request(), data())
        with pytest.raises(ValueError, match="assigned stream"):
            await sender.recv("B")
        assert receiver.worker.stream.requests.empty()
        assert receiver.worker.stream.data.items == {}
    asyncio.run(run())


@pytest.mark.parametrize("changes", [{"sender_id": "C"}, {"target_id": "C"}, {"data_id": "wrong"}])
def test_request_context_is_checked_before_publication(changes):
    async def run():
        sender, receiver = pair()
        with pytest.raises(ValueError):
            await sender.send("B", replace(request(), **changes), data())
        assert receiver.worker.stream.requests.empty()
        assert not receiver.worker.stream.data.items
    asyncio.run(run())


@pytest.mark.parametrize("variant", ["neither", "both", "text", "size", "hash", "metadata"])
def test_invalid_payloads_are_rejected_by_backend_validation(variant):
    async def run():
        sender, receiver = pair()
        payload = data()
        if variant == "neither":
            payload = replace(payload, content=None)
        elif variant == "both":
            payload = replace(payload, reference="somewhere")
        elif variant == "text":
            payload = replace(payload, content="serialize this in the unit")
        elif variant == "size":
            payload = replace(payload, meta=replace(payload.meta, size=999))
        elif variant == "hash":
            payload = replace(payload, meta=replace(payload.meta, checksum="0" * 64))
        else:
            payload = replace(payload, meta="not metadata")
        with pytest.raises((ValueError, TypeError)):
            await sender.send("B", request(), payload)
        assert receiver.worker.stream.requests.empty()
        assert not receiver.worker.stream.data.items
    asyncio.run(run())


def test_failed_request_publication_cleans_up_only_its_new_payload():
    class FailingQueue:
        async def put(self, req):
            raise RuntimeError("request queue unavailable")

    async def run():
        source, destination = stream("source"), stream("destination")
        destination = replace(destination, requests=FailingQueue())
        sender = GenericWorker(Worker("A", source), {"B": destination})
        await destination.data.put("unrelated", data())
        with pytest.raises(RuntimeError, match="unavailable"):
            await sender.send("B", request(), data())
        assert set(destination.data.items) == {"unrelated"}
    asyncio.run(run())


def test_duplicate_message_does_not_overwrite_or_delete_existing_data():
    async def run():
        sender, receiver = pair()
        await sender.send("B", request(), data())
        with pytest.raises(ValueError, match="Duplicate"):
            await sender.send("B", request(), data(b"different"))
        assert (await receiver.recv("B")).data.content == data().content
    asyncio.run(run())


def test_cancelled_send_rolls_back_payload_when_the_request_queue_is_full():
    async def run():
        source = stream("source")
        destination = Stream("destination", asyncio.Queue(maxsize=1), Payloads())
        sender = GenericWorker(Worker("A", source), {"B": destination})
        await sender.send("B", request("FIRST"), data())
        blocked = asyncio.create_task(sender.send("B", request("SECOND"), data()))
        await asyncio.sleep(0)
        assert "SECOND" in destination.data.items
        blocked.cancel()
        with pytest.raises(asyncio.CancelledError):
            await blocked
        assert set(destination.data.items) == {"FIRST"}
        assert destination.requests.qsize() == 1
    asyncio.run(run())


def test_failed_receive_restores_request_instead_of_losing_it():
    async def run():
        _, receiver = pair()
        await receiver.worker.stream.requests.put(request())
        with pytest.raises(KeyError):
            await receiver.recv("B")
        assert receiver.worker.stream.requests.qsize() == 1
        await receiver.worker.stream.data.put("MSG-1", data())
        assert (await receiver.recv("B")).request.message_id == "MSG-1"
    asyncio.run(run())


def test_cancelled_receive_restores_a_claimed_request():
    class WaitingPayloads(Payloads):
        async def get(self, message_id):
            await asyncio.Event().wait()

    async def run():
        assigned = Stream("assigned", asyncio.Queue(), WaitingPayloads())
        receiver = GenericWorker(Worker("B", assigned), {})
        await assigned.requests.put(request())
        receiving = asyncio.create_task(receiver.recv("B"))
        await asyncio.sleep(0)
        assert assigned.requests.empty()
        receiving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await receiving
        assert assigned.requests.qsize() == 1
    asyncio.run(run())


def test_validation_failure_keeps_request_and_matching_payload_available():
    async def run():
        _, receiver = pair()
        assigned = receiver.worker.stream
        invalid = data(identifier="different-data")
        await assigned.requests.put(request())
        await assigned.data.put("MSG-1", invalid)
        with pytest.raises(ValueError, match="identities do not match"):
            await receiver.recv("B")
        assert assigned.requests.qsize() == 1
        assert assigned.data.items["MSG-1"] == invalid
    asyncio.run(run())


def test_failed_payload_deletion_restores_request_and_preserves_data():
    class FailingDeletion(Payloads):
        async def delete(self, message_id):
            raise RuntimeError("deletion unavailable")

    async def run():
        assigned = Stream("assigned", asyncio.Queue(), FailingDeletion())
        receiver = GenericWorker(Worker("B", assigned), {})
        payload = data()
        await assigned.requests.put(request())
        await assigned.data.put("MSG-1", payload)
        with pytest.raises(RuntimeError, match="deletion unavailable"):
            await receiver.recv("B")
        assert assigned.requests.qsize() == 1
        assert assigned.data.items["MSG-1"] == payload
    asyncio.run(run())


def test_cancelled_payload_deletion_restores_request_and_preserves_data():
    class WaitingDeletion(Payloads):
        async def delete(self, message_id):
            await asyncio.Event().wait()

    async def run():
        assigned = Stream("assigned", asyncio.Queue(), WaitingDeletion())
        receiver = GenericWorker(Worker("B", assigned), {})
        payload = data()
        await assigned.requests.put(request())
        await assigned.data.put("MSG-1", payload)
        receiving = asyncio.create_task(receiver.recv("B"))
        await asyncio.sleep(0)
        assert assigned.requests.empty()
        receiving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await receiving
        assert assigned.requests.qsize() == 1
        assert assigned.data.items["MSG-1"] == payload
    asyncio.run(run())
