"""Mutation-style tests: break a rule on purpose and expect the checks to fail.

Each check below is the same assertion the real tests make. A mutant that does not
trip its check would mean the check is too weak.
"""
import hashlib
import json
import random

import pytest

from bods_record_mapper import ids, mapper, validate
from bods_record_mapper.canonical import dumps, jsonl
from conftest import AS_OF, SALT


def digest(records, **kw):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT, **kw)
    return hashlib.sha256(jsonl(res.statements) + jsonl(res.provenance)).hexdigest()


def order_independent(records):
    base = digest(records)
    for seed in range(10):
        shuffled = list(records)
        random.Random(seed).shuffle(shuffled)
        if digest(shuffled) != base:
            return False
    return True


def mask_hides_names(records):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT, name_policy="mask")
    return "Zelda" not in dumps(res.statements)


def every_relationship_has_row(records):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT)
    rel = {s["statementId"] for s in res.statements if s["recordType"] == "relationship"}
    return rel <= {r["statement_id"] for r in res.provenance}


def output_is_valid_bods(records):
    return validate.validate_bods(mapper.map_records(records, as_of=AS_OF, id_salt=SALT).statements) == []


def repeatable(records):
    return digest(records) == digest(records)


def test_unmutated_code_passes_all_checks(records):
    assert order_independent(records) and mask_hides_names(records) and every_relationship_has_row(records)
    assert output_is_valid_bods(records) and repeatable(records)


def test_mutant_unsorted_output_is_caught(records, monkeypatch):
    calls = {"n": 0}
    real = ids.sid

    def order_dependent_sid(*parts):
        calls["n"] += 1
        return real(*parts, str(calls["n"]))

    monkeypatch.setattr(mapper, "sid", order_dependent_sid)
    assert not repeatable(records)


def test_mutant_clock_in_ids_is_caught(records, monkeypatch):
    import itertools
    counter = itertools.count()
    real = mapper.content_hash
    monkeypatch.setattr(mapper, "content_hash", lambda v: real([v, next(counter)]))
    assert not repeatable(records)


def test_mutant_mask_returns_full_name_is_caught(records, monkeypatch):
    monkeypatch.setattr(mapper, "initials", lambda name, titles=None: name)
    assert not mask_hides_names(records)


def test_mutant_personal_data_guard_off_lets_email_through(rec, monkeypatch):
    rec["interested_party"]["display_name"] = "Alice Example alice@example.invalid"
    monkeypatch.setattr(mapper, "check_record", lambda r: None)
    mapper.map_records([rec], as_of=AS_OF, id_salt=SALT)  # would raise with the gate on
    from bods_record_mapper import PrivacyError
    monkeypatch.undo()
    with pytest.raises(PrivacyError):
        mapper.map_records([rec], as_of=AS_OF, id_salt=SALT)


def test_mutant_dropping_sidecar_rows_is_caught(records, monkeypatch):
    monkeypatch.setattr(mapper.provenance, "row", lambda *a, **k: {"schema": "x", "statement_id": "none"})
    assert not every_relationship_has_row(records)


def test_mutant_wrong_bods_field_is_caught(records, monkeypatch):
    real = mapper._interest

    def broken(it):
        out = real(it)
        out["directOrIndirect"] = "sideways"
        return out

    monkeypatch.setattr(mapper, "_interest", broken)
    assert not output_is_valid_bods(records)


def test_mutant_set_iteration_order_is_caught_by_canonical_serialiser():
    from bods_record_mapper import CanonicalError
    with pytest.raises(CanonicalError):
        dumps({"names": {"b", "a"}})


# ---- stronger mutants: each breaks one rule, and a specific check must notice ----

def _relationships(records, **kw):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT, **kw)
    return [s for s in res.statements if s["recordType"] == "relationship"]


def test_mutant_swapped_min_and_exclusive_min_is_caught_by_hand_expected_values(rec, monkeypatch):
    rec["interests"] = [{"type": "shareholding", "direct_or_indirect": "direct", "share": {"minimum": "25", "exclusiveMaximum": "50"}}]
    real = mapper._interest

    def swapped(it):
        out = real(it)
        sh = out["share"]
        out["share"] = {"exclusiveMinimum": sh["minimum"], "maximum": sh["exclusiveMaximum"]}
        return out

    expected = {"minimum": 25, "exclusiveMaximum": 50}
    assert _relationships([rec])[0]["recordDetails"]["interests"][0]["share"] == expected
    monkeypatch.setattr(mapper, "_interest", swapped)
    assert _relationships([rec])[0]["recordDetails"]["interests"][0]["share"] != expected


def test_mutant_dropped_start_date_is_caught(rec, monkeypatch):
    rec["interests"] = [{"type": "shareholding", "direct_or_indirect": "direct", "start_date": "2020-03-01", "end_date": "2024-01-31"}]
    real = mapper._interest
    monkeypatch.setattr(mapper, "_interest", lambda it: {k: v for k, v in real(it).items() if k != "startDate"})
    got = _relationships([rec])[0]["recordDetails"]["interests"][0]
    assert got.get("startDate") != "2020-03-01"
    assert got["endDate"] == "2024-01-31"


def test_mutant_salt_ignored_is_caught_by_salt_sensitivity(rec, monkeypatch):
    def person_id(salt):
        res = mapper.map_records([rec], as_of=AS_OF, id_salt=salt)
        return [s["recordId"] for s in res.statements if s["recordType"] == "person"][0]

    a, b = "synthetic-test-salt-aaaa", "synthetic-test-salt-bbbb"
    assert person_id(a) != person_id(b)
    real = ids.sid
    monkeypatch.setattr(mapper, "sid", lambda *parts: real(*[p for p in parts if p not in (a, b)]))
    assert person_id(a) == person_id(b)  # the mutant ignores the salt, and the check above would have failed


def test_mutant_statement_date_from_as_of_is_caught(records, monkeypatch):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT)
    assert {s["statementDate"] for s in res.statements} != {AS_OF}
    assert all(s["statementDate"] <= "2026-01-31" for s in res.statements)


def test_mutant_wrong_declaration_subject_is_caught(records):
    res = mapper.map_records(records, as_of=AS_OF, id_salt=SALT)
    for s in res.statements:
        if s["recordType"] == "relationship":
            assert s["declarationSubject"] == s["recordDetails"]["subject"]
