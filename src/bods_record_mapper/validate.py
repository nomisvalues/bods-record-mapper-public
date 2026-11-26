"""Schema validation helpers. Requires the optional ``jsonschema`` dependency."""
from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Any, Iterable, Mapping

from .errors import MapperError

_BODS_FILES = ("components", "statement", "entity-record", "person-record", "relationship-record")


def _load(*parts: str) -> Any:
    ref = resources.files("bods_record_mapper").joinpath("schema", *parts)
    return json.loads(ref.read_text(encoding="utf-8"))


def _need_jsonschema():
    try:
        import jsonschema  # noqa: F401
        import referencing  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise MapperError("validation needs the optional dependency: pip install 'bods-record-mapper[validate]'") from exc


@lru_cache(maxsize=None)
def _bods_validator():
    _need_jsonschema()
    import jsonschema
    from referencing import Registry, Resource
    registry = Registry()
    for name in _BODS_FILES:
        doc = _load("bods-0.4", name + ".json")
        registry = registry.with_resource(doc["$id"], Resource.from_contents(doc))
    return jsonschema.Draft202012Validator(
        _load("bods-0.4", "statement.json"), registry=registry, format_checker=jsonschema.FormatChecker())


@lru_cache(maxsize=None)
def _own_validator(name: str):
    _need_jsonschema()
    import jsonschema
    return jsonschema.Draft202012Validator(_load(name), format_checker=jsonschema.FormatChecker())


def _errors(validator, instance: Any) -> list[str]:
    errs = sorted(validator.iter_errors(instance), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    # Messages can quote instance values; keep only the path and the validator keyword.
    return ["/%s: fails %r" % ("/".join(map(str, e.absolute_path)), e.validator) for e in errs]


def validate_record(record: Mapping[str, Any]) -> list[str]:
    return _errors(_own_validator("ownership-record.v1.json"), record)


def validate_provenance_row(row: Mapping[str, Any]) -> list[str]:
    return _errors(_own_validator("registry-provenance.v1.json"), row)


def _plain(value: Any) -> Any:
    """Convert Decimal to int or float for the validator only. Output files are never written from this."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def validate_bods(statements: Iterable[Mapping[str, Any]]) -> list[str]:
    """Validate statements against the vendored BODS 0.4.0 schema. Returns error strings; empty means valid."""
    return _errors(_bods_validator(), [_plain(s) for s in statements])
