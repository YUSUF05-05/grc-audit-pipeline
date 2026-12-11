"""Pure supervisor/runner input and activity validation."""

from arch.backend.orchestrator import validation
from arch.models.message.delivery import Delivery
from arch.models.message.request import Request
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration
from arch.models.worker.computation import Computation


def registration(value):
    if not isinstance(value, Registration) or not isinstance(value.computation, Computation):
        raise ValueError("Registration requires a computation contract.")
    for field in ("worker_id", "module_id", "module_version", "input_schema", "input_version",
                  "output_schema", "output_version", "output_content_type"):
        validation.text(getattr(value.computation, field), field)
    for field in ("reply_worker_id", "rules_schema", "rules_version"):
        validation.text(getattr(value, field), field)


def binding(value, registered):
    if not isinstance(value, Binding) or not isinstance(value.request, Request):
        raise ValueError("Binding requires an actual Request header.")
    validation.text(value.request_id, "request_id")
    validation.text(value.action_id, "action_id")
    for field in ("message_id", "correlation_id", "operation", "sender_id", "target_id", "data_id"):
        validation.text(getattr(value.request, field), field)
    if value.request.parent_id is not None:
        validation.text(value.request.parent_id, "parent_id")
    if (value.request.target_id, value.request.operation) != (
        registered.computation.worker_id, registered.computation.module_id,
    ):
        raise ValueError("Binding target/module differs from registration.")
    validation.envelope(value.rules, "rules")
    if (value.rules.meta.schema, value.rules.meta.version) != (registered.rules_schema, registered.rules_version):
        raise ValueError("Binding rules do not match the registered schema/version.")


def delivery(value, registered, context=None):
    if not isinstance(value, Delivery) or not isinstance(value.request, Request):
        raise ValueError("Runner requires a Delivery with a Request.")
    request = value.request
    for field in ("message_id", "correlation_id", "operation", "sender_id", "target_id", "data_id"):
        validation.text(getattr(request, field), field)
    if request.parent_id is not None:
        validation.text(request.parent_id, "parent_id")
    validation.envelope(value.data, "input")
    validation.receipt(value.receipt)
    if any(getattr(request, field) != getattr(value.receipt, field) for field in (
        "message_id", "correlation_id", "sender_id", "target_id", "data_id",
    )) or value.receipt.status != "received" or request.data_id != value.data.meta.id:
        raise ValueError("Delivery request, payload and received receipt differ.")
    if (request.target_id, request.operation) != (registered.computation.worker_id, registered.computation.module_id):
        raise ValueError("Delivery target/module differs from registration.")
    if context is not None:
        binding(context, registered)
        if request != context.request:
            raise ValueError("Consumed delivery differs from its pinned request header.")


def attempt(value, worker_id, message_id, instance_id):
    if not isinstance(value, Attempt) or (value.worker_id, value.message_id, value.instance_id) != (worker_id, message_id, instance_id):
        raise ValueError("Runner returned activity for another worker/message/instance.")
    if type(value.quiescent) is not bool or value.state not in (
        "waiting", "running", "cancelling", "completed", "failed", "cancelled", "unknown",
    ):
        raise ValueError("Invalid attempt activity.")
    if value.quiescent != (value.state in ("completed", "failed", "cancelled")):
        raise ValueError("Quiescence requires a truthful terminal attempt state.")
    if value.error is not None:
        if isinstance(value.error, SupervisorError):
            validation.text(value.error.code, "error.code")
            if not isinstance(value.error.message, str) or type(value.error.retryable) is not bool:
                raise ValueError("Invalid supervisor error.")
            value.error.message.encode("utf-8")
        else:
            validation.error(value.error)
