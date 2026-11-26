from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bods_record_mapper import io as rio  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
AS_OF = "2026-02-01"
SALT = "synthetic-golden-salt-0001"  # fixed on purpose: goldens and determinism tests need an explicit salt
PUBLISHER = {"name": "Synthetic Publisher", "url": "https://publisher.example/"}
GLEIF_META = json.loads((FIX / "gleif" / "meta.json").read_text())


def map_records(*args, **kwargs):
    """The real map_records with the fixed test salt unless a test passes its own."""
    from bods_record_mapper.mapper import map_records as real
    kwargs.setdefault("id_salt", SALT)
    return real(*args, **kwargs)


def gleif_records(**kw):
    from bods_record_mapper import __version__, gleif_l2
    args = dict(document_sha256=GLEIF_META["original_file_sha256"], source_url=GLEIF_META["source_url"],
                retrieved_at=GLEIF_META["retrieved_at"], extractor_version=__version__)
    args.update(kw)
    return gleif_l2.l2_records(gleif_l2.read_rows(FIX / "gleif" / "rr-excerpt.csv"), **args)


@pytest.fixture(scope="session")
def records():
    return list(rio.read_jsonl(FIX / "records.jsonl"))


@pytest.fixture
def rec(records):
    """A fresh deep copy of the first record, safe to mutate."""
    return copy.deepcopy(records[0])
