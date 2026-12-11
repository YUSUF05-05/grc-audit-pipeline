"""domain / system / validation: shared types with no infrastructure access."""

from __future__ import annotations

import re


_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")


_UPPER_SNAKE_CASE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
