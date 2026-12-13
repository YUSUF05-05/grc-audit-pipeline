"""Addressed payload stored in the shared data pool."""

from dataclasses import dataclass
from typing import Union


JSONValue = Union[None, bool, int, float, str, list["JSONValue"], dict[str, "JSONValue"]]


@dataclass(frozen=True)
class Data:
    data_id: str
    src: str
    dest: str
    payload: JSONValue
