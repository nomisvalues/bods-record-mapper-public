"""Adapter: GLEIF Level 2 relationship records (Golden Copy, CSV format RR 2.1) to neutral ownership records.

Level 2 data answers "who is the parent of this legal entity" for accounting consolidation, fund management and
branches. It is not an ownership percentage. Each row becomes one record with the child as the subject entity and the
parent as an entity interested party, both identified by LEI (scheme ``XI-LEI``).

Written from the published file format only. GLEIF publishes this data under the CC0 1.0 licence.

Mapped:
  IS_DIRECTLY_CONSOLIDATED_BY, IS_ULTIMATELY_CONSOLIDATED_BY, IS_INTERNATIONAL_BRANCH_OF, IS_FUND-MANAGED_BY,
  IS_SUBFUND_OF, IS_FEEDER_TO. All become interest type ``otherInfluenceOrControl``; the GLEIF relationship type is kept
  in ``details`` and no share is invented. ``direct`` only for the directly-consolidated, branch, fund-manager, sub-fund and
  feeder types; the ultimate-parent type is ``unknown`` because intermediate parents may exist.
IS_FEEDER_TO is inverted: the master fund (the file's end node) is the subject and the feeder fund the interested party.
Not mapped: reporting exceptions (a separate GLEIF file), rows with status NULL, and INACTIVE rows unless
``include_inactive`` is set. Rows with a node type other than LEI, an invalid LEI, an unknown relationship type or fewer
fields than the header are skipped and counted by default; with ``strict=True`` they raise ``MappingError`` instead.
Skipped rows are counted, never silent.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .errors import MappingError
from .record_check import is_date, is_retrieved_at

SCHEME = "XI-LEI"
EXTRACTOR_ID = "bods-record-mapper.gleif-l2"
SYSTEM = "GLEIF Level 2 relationship records (Golden Copy)"
_LEI_RE = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")
_QUALIFIER_RE = re.compile(r"^[A-Z0-9_]{1,50}$")

REQUIRED_COLUMNS = (
    "Relationship.StartNode.NodeID", "Relationship.StartNode.NodeIDType", "Relationship.EndNode.NodeID",
    "Relationship.EndNode.NodeIDType", "Relationship.RelationshipType", "Relationship.RelationshipStatus",
    "Registration.LastUpdateDate",
)

# type -> (direct_or_indirect, invert, label used in the interest details)
# invert: the file lists the child first. For a feeder fund the master fund is the subject, so the direction is reversed.
RELATIONSHIP_TYPES = {
    "IS_DIRECTLY_CONSOLIDATED_BY": ("direct", False, "Accounting consolidation"),
    "IS_ULTIMATELY_CONSOLIDATED_BY": ("unknown", False, "Accounting consolidation, ultimate parent"),
    "IS_INTERNATIONAL_BRANCH_OF": ("direct", False, "International branch"),
    "IS_FUND-MANAGED_BY": ("direct", False, "Fund management"),
    "IS_SUBFUND_OF": ("direct", False, "Sub-fund relationship"),
    "IS_FEEDER_TO": ("direct", True, "Interested party is a feeder fund that invests (almost) exclusively in the subject"),
}
SOURCE_TYPES = ["selfDeclaration", "verified"]  # the child entity reports its parent and the LEI issuer validates it
SOURCE_DESCRIPTION = "GLEIF Level 2 relationship record, reported by the child entity and validated by the LEI issuer"


def lei_checksum_ok(lei: str) -> bool:
    """ISO 17442: format and ISO 7064 MOD 97-10 check digits."""
    if not _LEI_RE.match(lei):
        return False
    return int("".join(str(int(c, 36)) for c in lei)) % 97 == 1


@dataclass
class AdapterResult:
    records: list[dict[str, Any]]
    skipped: dict[str, int] = field(default_factory=dict)
    rows_read: int = 0

    def summary(self) -> dict[str, Any]:
        return {"rows_read": self.rows_read, "records_written": len(self.records), "rows_skipped": sum(self.skipped.values()),
                "skipped_by_reason": dict(sorted(self.skipped.items()))}


def _first_relationship_period(row: Mapping[str, str]) -> tuple[str, str]:
    for i in range(1, 6):
        if row.get("Relationship.Period.%d.periodType" % i) == "RELATIONSHIP_PERIOD":
            return (row.get("Relationship.Period.%d.startDate" % i, "")[:10],
                    row.get("Relationship.Period.%d.endDate" % i, "")[:10])
    return "", ""


def _accounting_standard(row: Mapping[str, str]) -> str:
    for i in range(1, 6):
        if row.get("Relationship.Qualifiers.%d.QualifierDimension" % i) == "ACCOUNTING_STANDARD":
            cat = row.get("Relationship.Qualifiers.%d.QualifierCategory" % i, "")
            return cat if _QUALIFIER_RE.match(cat) else ""
    return ""


def l2_records(
    rows: Iterable[Mapping[str, str]],
    *,
    document_sha256: str,
    source_url: str,
    retrieved_at: str,
    extractor_version: str,
    include_inactive: bool = False,
    strict: bool = False,
) -> AdapterResult:
    """Convert rows (as ``csv.DictReader`` yields them) to neutral records, in file order.

    document_sha256 / source_url / retrieved_at describe the downloaded file, not the row.
    """
    if not is_retrieved_at(retrieved_at):
        raise MappingError("retrieved_at must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
    records: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    rows_read = 0

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    def bad(n: int, reason: str, detail: str) -> None:
        """A row problem: fail closed in strict mode, otherwise skip the row and count it."""
        if strict:
            raise MappingError("csv record %d: %s" % (n, detail))
        skip(reason)

    for n, row in enumerate(rows, start=2):  # csv record 1 is the header
        rows_read += 1
        if n == 2:
            missing = [c for c in REQUIRED_COLUMNS if c not in row]
            if missing:
                raise MappingError("input is not a GLEIF RR 2.1 CSV: missing columns %s" % ", ".join(missing))
        if any(row.get(c) is None for c in REQUIRED_COLUMNS):
            bad(n, "malformed row", "row has fewer fields than the header")
            continue
        if row["Relationship.StartNode.NodeIDType"] != "LEI" or row["Relationship.EndNode.NodeIDType"] != "LEI":
            bad(n, "non-LEI node type", "node type is not LEI; this adapter maps legal-entity relationships only")
            continue
        child, parent = row["Relationship.StartNode.NodeID"], row["Relationship.EndNode.NodeID"]
        if not (lei_checksum_ok(child) and lei_checksum_ok(parent)):
            bad(n, "invalid LEI", "not a valid LEI")
            continue
        rtype = row["Relationship.RelationshipType"]
        if rtype not in RELATIONSHIP_TYPES:
            bad(n, "unknown relationship type", "unknown relationship type")
            continue
        status = row["Relationship.RelationshipStatus"]
        if status == "INACTIVE" and not include_inactive:
            skip("status INACTIVE")
            continue
        if status not in ("ACTIVE", "INACTIVE"):
            skip("status " + (status or "empty"))
            continue
        start, end = _first_relationship_period(row)
        if (start and not is_date(start)) or (end and not is_date(end)) or (start and end and end < start):
            skip("invalid relationship period")
            continue
        stamp = row.get("Registration.LastUpdateDate", "")[:10] or row.get("Registration.InitialRegistrationDate", "")[:10]
        statement_date = stamp if is_date(stamp) else retrieved_at[:10]
        directness, invert, text = RELATIONSHIP_TYPES[rtype]
        subject, holder = (parent, child) if invert else (child, parent)
        details = "%s (GLEIF %s); no ownership percentage is stated" % (text, rtype)
        standard = _accounting_standard(row)
        if standard:
            details += "; accounting standard %s" % standard
        interest: dict[str, Any] = {"type": "otherInfluenceOrControl", "direct_or_indirect": directness, "details": details}
        if start:
            interest["start_date"] = start
        if end:
            interest["end_date"] = end
        records.append({
            "bods_version": "0.4",
            "record_id": "gleif-l2:%s>%s:%s" % (child, parent, rtype),
            "entity": {"scheme": SCHEME, "value": subject},
            "interested_party": {"party_type": "entity", "entity": {"scheme": SCHEME, "value": holder}},
            "interests": [interest],
            "statement_date": statement_date,
            "source": {
                "type": list(SOURCE_TYPES), "description": SOURCE_DESCRIPTION, "system": SYSTEM, "document_sha256": document_sha256, "url": source_url,
                "document_type": "Golden Copy RR 2.1 CSV", "retrieved_at": retrieved_at,
                "extractor": {"id": EXTRACTOR_ID, "version": extractor_version},
                "location": {"locator": "csv record %d (record 1 is the header)" % n},
            },
        })
    return AdapterResult(records, skipped, rows_read)


def read_rows(path: str | Path) -> Iterator[dict[str, str]]:
    """Read a Golden Copy RR CSV, or a zip holding exactly one CSV, row by row."""
    p = Path(path)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise MappingError("zip must contain exactly one .csv file")
            with z.open(names[0]) as raw:
                yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
    else:
        with open(p, "r", encoding="utf-8", newline="") as fh:
            yield from csv.DictReader(fh)
