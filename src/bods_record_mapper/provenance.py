"""Provenance sidecar: one row per source document behind a BODS statement.

BODS 0.4 ``source`` has no field for the original-document hash, the extractor
or the location inside the document, so these travel in ``provenance.jsonl``
(schema ``registry-provenance.v1``) and, for relationship statements, in one
annotation on the statement.
"""
from __future__ import annotations

from typing import Any, Mapping

SCHEMA_ID = "registry-provenance.v1"


def source_facts(record: Mapping[str, Any]) -> dict[str, Any]:
    """The provenance-relevant facts of one input record, in sidecar field names."""
    src = record["source"]
    facts: dict[str, Any] = {
        "source_system": src["system"],
        "source_url": src["url"],
        "document_sha256": src["document_sha256"],
        "retrieved_at": src["retrieved_at"],
        "extractor": {"id": src["extractor"]["id"], "version": src["extractor"]["version"]},
    }
    if src.get("location"):
        facts["location"] = dict(src["location"])
    return facts


def row(statement_id: str, record_id: str, facts: Mapping[str, Any]) -> dict[str, Any]:
    out = {"schema": SCHEMA_ID, "statement_id": statement_id, "record_id": record_id}
    out.update(facts)
    return out


def annotation_text(facts: Mapping[str, Any]) -> str:
    text = "provenance: document sha256 %s; extractor %s %s; retrieved %s" % (
        facts["document_sha256"], facts["extractor"]["id"], facts["extractor"]["version"], facts["retrieved_at"])
    loc = facts.get("location")
    if loc:
        bits = []
        if "page" in loc:
            bits.append("page %d" % loc["page"])
        if "locator" in loc:
            bits.append(loc["locator"])
        text += "; location " + ", ".join(bits)
    return text
