"""Common processing protocol; implementations own their internal algorithms."""

from __future__ import annotations

from typing import Protocol, TypeVar, runtime_checkable

from backend.contracts.modules.models.descriptor import ModuleDescriptor

InputT = TypeVar("InputT", contravariant=True)
RulesT = TypeVar("RulesT", contravariant=True)
OutputT = TypeVar("OutputT", covariant=True)


@runtime_checkable
class ProcessingModule(Protocol[InputT, RulesT, OutputT]):
    """Teammates implement these methods; infrastructure wraps the invocation.

    Runtime protocol checks establish method presence only. Workers must also
    validate the descriptor and concrete payloads before accepting a result.
    """

    def descriptor(self) -> ModuleDescriptor: ...

    def process(self, input: InputT, rules: RulesT) -> OutputT: ...
