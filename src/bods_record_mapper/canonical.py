"""Canonical, byte-stable serialisation.

Rules: UTF-8, NFC-normalised strings, sorted keys, no insignificant whitespace,
no binary floats, no NaN or Infinity, one record per line. The same logical value
always yields the same bytes and the same hash.

BODS requires JSON numbers for percentage shares. Binary floats are forbidden here
because they are not byte-stable across producers, so numbers are carried as
``decimal.Decimal`` and written as plain decimal literals (``33.3``, ``100``).
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from decimal import Decimal
from typing import Any

from .errors import CanonicalError


def normalise(value: Any, path: str = "$") -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CanonicalError(f"{path}: NaN and Infinity are not allowed")
        return value
    if isinstance(value, float):
        raise CanonicalError(f"{path}: floats are not allowed; use an integer or a decimal string")
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, (list, tuple)):
        return [normalise(v, f"{path}[{i}]") for i, v in enumerate(value)]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalError(f"{path}: object keys must be strings")
            out[unicodedata.normalize("NFC", k)] = normalise(v, f"{path}.{k}")
        return out
    raise CanonicalError(f"{path}: unsupported type {type(value).__name__}; sets and other unordered types are forbidden")


def _decimal_literal(d: Decimal) -> str:
    text = format(d.normalize(), "f")
    return "0" if text in ("-0", "") else text


def _write(value: Any, parts: list[str]) -> None:
    if value is None:
        parts.append("null")
    elif value is True:
        parts.append("true")
    elif value is False:
        parts.append("false")
    elif isinstance(value, int):
        parts.append(str(value))
    elif isinstance(value, Decimal):
        parts.append(_decimal_literal(value))
    elif isinstance(value, str):
        parts.append(json.dumps(value, ensure_ascii=False))
    elif isinstance(value, list):
        parts.append("[")
        for i, v in enumerate(value):
            if i:
                parts.append(",")
            _write(v, parts)
        parts.append("]")
    else:  # dict, guaranteed by normalise()
        parts.append("{")
        for i, k in enumerate(sorted(value)):
            if i:
                parts.append(",")
            parts.append(json.dumps(k, ensure_ascii=False))
            parts.append(":")
            _write(value[k], parts)
        parts.append("}")


def dumps(value: Any) -> str:
    parts: list[str] = []
    _write(normalise(value), parts)
    return "".join(parts)


def dumps_bytes(value: Any) -> bytes:
    return dumps(value).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(value: Any) -> str:
    return sha256_hex(dumps_bytes(value))


def jsonl(records: list[dict]) -> bytes:
    return b"".join(dumps_bytes(r) + b"\n" for r in records)
