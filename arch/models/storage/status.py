"""Durable action status; expiration requires reconciliation, not blind resend."""

from enum import Enum


class ActionState(str, Enum):
    PENDING = "pending"
    CLAIMED = "claimed"
    COMPLETED = "completed"
