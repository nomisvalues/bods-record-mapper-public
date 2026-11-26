"""Read newline-delimited JSON records and write byte-stable output."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from .canonical import jsonl
from .errors import MapperError


def read_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    # parse_float=Decimal keeps numbers exact; binary floats never enter the pipeline
    with open(path, "r", encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                yield json.loads(line, parse_float=Decimal)
            except json.JSONDecodeError:
                raise MapperError("%s line %d: invalid JSON" % (path, n)) from None


def write_jsonl(path: str | Path, rows: list[dict[str, Any]]) -> None:
    Path(path).write_bytes(jsonl(rows))
