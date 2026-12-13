"""Choose the next workflow operation when a matching result arrives."""

from collections.abc import Callable, Mapping

from model.backend.orchestrator.core import Decision, State
from model.src.stream import JSONValue, Request


class Core:
    def __init__(
        self,
        next_steps: Mapping[str, Decision],
        *,
        operation: str | None = None,
        inputs: Mapping[str, Callable[[dict[str, JSONValue]], JSONValue]] | None = None,
    ) -> None:
        self._next_steps = dict(next_steps)
        self._operation = operation
        self._inputs = {} if inputs is None else dict(inputs)

    def decide(self, state: State, event: Request) -> Decision:
        """Advance only on the successful result the job is waiting for."""
        if (
            event.kind != "result"
            or event.job_id != state.job_id
            or state.waiting_for is None
            or event.request_id != state.waiting_for
            or (self._operation is not None and state.operation != self._operation)
        ):
            return Decision()

        return self._next_steps.get(state.step, Decision())

    def prepare(self, state: State, results: dict[str, JSONValue]) -> JSONValue:
        build = self._inputs.get(state.step)
        return results[state.step] if build is None else build(results)
