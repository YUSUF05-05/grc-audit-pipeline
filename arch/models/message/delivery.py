"""Request and its correlated payload returned by receive."""

from dataclasses import dataclass

from arch.models.message.data import Data
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request


@dataclass(frozen=True, slots=True)
class Delivery:
    request: Request
    data: Data
    receipt: Receipt
