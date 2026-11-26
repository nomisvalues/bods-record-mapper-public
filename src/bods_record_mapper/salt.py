"""Per-run salt for person identifiers.

This is the only module that reads randomness. ``map_records`` calls it only when the caller supplies no
``id_salt``. Passing an explicit salt keeps the mapper a pure function.
"""
from __future__ import annotations

import secrets

MIN_SALT_LENGTH = 16


def new_salt() -> str:
    """128 random bits as hex."""
    return secrets.token_hex(16)
