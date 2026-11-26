"""Regenerate golden files. Run only on purpose, then review the diff.

    python scripts/regen_goldens.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bods_record_mapper import __version__, gleif_l2  # noqa: E402
from bods_record_mapper import io as rio  # noqa: E402
from bods_record_mapper.mapper import map_records  # noqa: E402
from bods_record_mapper.personal_data import NAME_POLICIES  # noqa: E402

AS_OF = "2026-02-01"
SALT = "synthetic-golden-salt-0001"
PUBLISHER = {"name": "Synthetic Publisher", "url": "https://publisher.example/"}
FIX = ROOT / "tests" / "fixtures"


def main() -> None:
    records = list(rio.read_jsonl(FIX / "records.jsonl"))
    gold = FIX / "golden"
    gold.mkdir(exist_ok=True)
    for policy in NAME_POLICIES:
        res = map_records(records, as_of=AS_OF, publisher=PUBLISHER, name_policy=policy, id_salt=SALT)
        rio.write_jsonl(gold / ("statements.%s.jsonl" % policy), res.statements)
        rio.write_jsonl(gold / ("provenance.%s.jsonl" % policy), res.provenance)
    meta = json.loads((FIX / "gleif" / "meta.json").read_text())
    l2 = gleif_l2.l2_records(
        gleif_l2.read_rows(FIX / "gleif" / "rr-excerpt.csv"), document_sha256=meta["original_file_sha256"],
        source_url=meta["source_url"], retrieved_at=meta["retrieved_at"], extractor_version=__version__)
    rio.write_jsonl(gold / "gleif.records.jsonl", l2.records)
    res = map_records(l2.records, as_of=AS_OF, publisher=PUBLISHER, id_salt=SALT)
    rio.write_jsonl(gold / "gleif.statements.jsonl", res.statements)
    rio.write_jsonl(gold / "gleif.provenance.jsonl", res.provenance)
    print("goldens written to", gold)


if __name__ == "__main__":
    main()
