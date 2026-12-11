"""Versioned JSON for an explicit set of architecture data types; no pickle/imports."""

from __future__ import annotations

import base64
import json
import math
import types
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from functools import lru_cache
from typing import Literal, Union, get_args, get_origin, get_type_hints
from zoneinfo import ZoneInfo

from arch.models.api.state import ExecutionState
from arch.models.message.data import Data
from arch.models.message.metadata import Metadata
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.message.state import ComputationState
from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.phase import Phase
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.source import Source
from arch.models.orchestrator.state import State
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.task import Task
from arch.models.orchestrator.transfer import Transfer
from arch.models.orchestrator.workflow import Workflow
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction
from arch.models.worker.computation import Computation


_TYPES = {
    f"{kind.__module__}.{kind.__name__}": kind for kind in (
        ExecutionState, Data, Metadata, Receipt, Request, ComputationState, Decision,
        Dispatch, CoreError, Finish, Outcome, Phase, Policy, TaskState, Source, State,
        Stop, Task, Transfer, Workflow, Commit, Completion, Conflict, StorageError,
        Lease, Record, ActionState, Transaction, Computation,
    )
}


@lru_cache(maxsize=None)
def _hints(kind):
    return get_type_hints(kind)


def _matches(value, hint):
    origin, arguments = get_origin(hint), get_args(hint)
    if origin in (Union, types.UnionType):
        return any(_matches(value, item) for item in arguments)
    if origin is Literal:
        return any(type(value) is type(item) and value == item for item in arguments)
    if origin is tuple:
        return type(value) is tuple and (
            all(_matches(item, arguments[0]) for item in value) if arguments[-1:] == (Ellipsis,)
            else len(value) == len(arguments) and all(_matches(item, kind) for item, kind in zip(value, arguments))
        )
    if hint is float:
        try:
            return type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            return False
    return type(value) is hint


def _encode(value):
    kind = type(value)
    if isinstance(value, Enum):
        name = f"{kind.__module__}.{kind.__name__}"
        if name not in _TYPES:
            raise ValueError("Unsupported enum type.")
        return {"enum": name, "value": value.value}
    if value is None or kind in (str, bool, int):
        return value
    if kind is float and math.isfinite(value):
        return value
    if kind is bytes:
        return {"bytes": base64.b64encode(value).decode("ascii")}
    if kind is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Stored datetimes must be timezone-aware.")
        return {"datetime": value.isoformat(), "fold": value.fold,
                "zone": value.tzinfo.key if isinstance(value.tzinfo, ZoneInfo) else None}
    if kind is tuple:
        return {"tuple": [_encode(item) for item in value]}
    if is_dataclass(value) and not isinstance(value, type):
        name = f"{kind.__module__}.{kind.__name__}"
        if _TYPES.get(name) is not kind:
            raise ValueError("Unsupported model type.")
        hints = _hints(kind)
        result = {}
        for field in fields(value):
            item = getattr(value, field.name)
            if not _matches(item, hints[field.name]):
                raise ValueError(f"Invalid type for {kind.__name__}.{field.name}.")
            result[field.name] = _encode(item)
        return {"model": name, "fields": result}
    raise ValueError("Unsupported storage value.")


def _decode(value):
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if type(value) is not dict:
        raise ValueError("Invalid encoded storage value.")
    keys = set(value)
    if keys == {"bytes"} and type(value["bytes"]) is str:
        return base64.b64decode(value["bytes"], validate=True)
    if keys == {"tuple"} and type(value["tuple"]) is list:
        return tuple(_decode(item) for item in value["tuple"])
    if keys == {"datetime", "fold", "zone"}:
        if type(value["datetime"]) is not str or type(value["fold"]) is not int or value["fold"] not in (0, 1):
            raise ValueError("Invalid encoded datetime.")
        result = datetime.fromisoformat(value["datetime"])
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("Stored datetimes must be timezone-aware.")
        if value["zone"] is not None:
            if type(value["zone"]) is not str:
                raise ValueError("Invalid timezone key.")
            zoned = result.replace(tzinfo=ZoneInfo(value["zone"]), fold=value["fold"])
            if zoned.isoformat() != result.isoformat():
                raise ValueError("Timezone does not match stored datetime.")
            result = zoned
        return result.replace(fold=value["fold"])
    if keys == {"enum", "value"}:
        kind = _TYPES.get(value["enum"]) if type(value["enum"]) is str else None
        if kind is None or not issubclass(kind, Enum):
            raise ValueError("Unknown stored enum type.")
        return kind(value["value"])
    if keys == {"model", "fields"}:
        kind = _TYPES.get(value["model"]) if type(value["model"]) is str else None
        if kind is None or not is_dataclass(kind) or type(value["fields"]) is not dict:
            raise ValueError("Unknown stored model type.")
        if set(value["fields"]) != {field.name for field in fields(kind)}:
            raise ValueError("Stored model fields do not match the format version.")
        result = kind(**{name: _decode(item) for name, item in value["fields"].items()})
        for name, hint in _hints(kind).items():
            if not _matches(getattr(result, name), hint):
                raise ValueError(f"Invalid stored type for {kind.__name__}.{name}.")
        return result
    raise ValueError("Unknown encoded storage value.")


def dumps(value) -> str:
    return json.dumps({"format": 1, "value": _encode(value)}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def loads(content: str):
    document = json.loads(content, object_pairs_hook=_object)
    if type(document) is not dict or set(document) != {"format", "value"} or type(document["format"]) is not int or document["format"] != 1:
        raise ValueError("Unsupported storage format.")
    return _decode(document["value"])
