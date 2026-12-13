"""Operations supplied by the owner of a computation unit."""

from typing import Protocol, TypeVar

from model.src.stream import JSONValue, Request


Prepared = TypeVar("Prepared")
Result = TypeVar("Result")
Rules = TypeVar("Rules", contravariant=True)


class Computation(Protocol[Prepared, Result, Rules]):
    def input(self, request: Request, payload: JSONValue) -> Prepared:
        """Prepare the payload using the unit's own input contract."""
        ...

    def process(self, prepared_input: Prepared, rules: Rules | None = None) -> Result:
        """Run the operation with rules if it needs them."""
        ...

    def output(self, result: Result) -> JSONValue:
        """Prepare the result payload for transport."""
        ...
