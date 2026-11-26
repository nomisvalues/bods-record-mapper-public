import copy
import json
from pathlib import Path

import pytest

from bods_record_mapper import validate
from conftest import map_records, AS_OF, ROOT

SCHEMA_DIR = ROOT / "src" / "bods_record_mapper" / "schema"


def test_every_fixture_record_is_valid(records):
    for r in records:
        assert validate.validate_record(r) == [], r.get("record_id")


def _bad(rec, fn):
    r = copy.deepcopy(rec)
    fn(r)
    return r


INVALID = {
    "extra_party_block": lambda r: r["interested_party"].update(extra_block={"flag": True, "birth_date": "1970-01-01"}),
    "birth_date_key": lambda r: r["interested_party"].update(birth_date="1970-01-01"),
    "top_level_email": lambda r: r.update(email="someone@example.invalid"),
    "phone_key": lambda r: r["interested_party"].update(phone="+10000000000"),
    "no_source_hash": lambda r: r["source"].pop("document_sha256"),
    "bad_hash": lambda r: r["source"].update(document_sha256="ABC"),
    "no_extractor": lambda r: r["source"].pop("extractor"),
    "http_url": lambda r: r["source"].update(url="http://registry.example/x"),
    "wrong_version": lambda r: r.update(bods_version="0.3"),
    "no_interests": lambda r: r.update(interests=[]),
    "float_share": lambda r: r["interests"][0].update(share={"exact": 60.5}),
    "share_over_100": lambda r: r["interests"][0].update(share={"exact": "100.5"}),
    "exact_and_minimum": lambda r: r["interests"][0].update(share={"exact": "5", "minimum": "1"}),
    "person_with_entity": lambda r: r["interested_party"].update(entity={"scheme": "XX-REG", "value": "XX-9"}),
    "unspecified_with_name": lambda r: r["interested_party"].update(party_type="unspecified", unspecified_reason="unknown"),
    "unspecified_no_reason": lambda r: r["interested_party"].update(party_type="unspecified", display_name=None) or r["interested_party"].pop("display_name"),
    "entity_bo_true": lambda r: (r["interested_party"].clear(), r["interested_party"].update(party_type="entity", display_name="Invented Ltd")),
    "bad_date": lambda r: r.update(statement_date="01/02/2026"),
    "bad_scheme": lambda r: r["entity"].update(scheme="xx_reg"),
}


@pytest.mark.parametrize("name", sorted(INVALID))
def test_invalid_records_are_rejected(rec, name):
    assert validate.validate_record(_bad(rec, INVALID[name])) != []


def test_provenance_rows_are_valid(records):
    res = map_records(records, as_of=AS_OF)
    for row in res.provenance:
        assert validate.validate_provenance_row(row) == []


def test_provenance_row_requires_hash(records):
    row = dict(map_records(records, as_of=AS_OF).provenance[0])
    row.pop("document_sha256")
    assert validate.validate_provenance_row(row) != []


def test_validation_errors_never_echo_values(rec):
    r = copy.deepcopy(rec)
    r["interested_party"]["display_name"] = "x" * 600
    r["source"]["url"] = "http://leaky-value.example"
    for e in validate.validate_record(r):
        assert "leaky-value" not in e
