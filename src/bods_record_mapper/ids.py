"""Deterministic identifiers (UUIDv5)."""
from __future__ import annotations

import unicodedata
import uuid

# Namespace of this package. Changing it changes every generated id; it is part of the output contract.
NAMESPACE = uuid.UUID("b3d7a1c4-0e5f-4b8a-9c21-7d4e6f8a1b35")

_SEP = "\x1f"


def sid(*parts: str) -> str:
    """UUIDv5 over NFC-normalised parts joined with an ASCII unit separator."""
    for p in parts:
        if _SEP in p:
            raise ValueError("identifier part contains the reserved separator")
    name = _SEP.join(unicodedata.normalize("NFC", p) for p in parts)
    return str(uuid.uuid5(NAMESPACE, name))


def fold_name(name: str) -> str:
    """Case- and whitespace-insensitive form of a name, used only inside identifier keys."""
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())
