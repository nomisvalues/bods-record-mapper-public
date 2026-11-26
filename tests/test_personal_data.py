"""Name policy, salted person ids, and the personal-data guard.

The guard is a set of heuristics. These tests pin what it does catch and what it must not flag; they do not claim it
catches everything.
"""
import copy
import hashlib
import re
import uuid

import pytest

from bods_record_mapper import ids, mapper, MappingError, PrivacyError
from bods_record_mapper.canonical import content_hash, dumps
from bods_record_mapper.personal_data import NAME_POLICIES, initials, scan_record
from conftest import AS_OF, SALT, map_records


def _persons(res):
    return [s for s in res.statements if s["recordType"] == "person"]


# ---- salt: person ids must not let anyone re-derive a name ----

def test_default_policy_is_mask(rec):
    assert "Zelda" not in dumps(mapper.map_records([rec], as_of=AS_OF).statements)


def test_default_without_salt_is_random_per_run_and_reported(rec):
    a = mapper.map_records([rec], as_of=AS_OF)
    b = mapper.map_records([rec], as_of=AS_OF)
    assert a.id_salt != b.id_salt and len(a.id_salt) >= 16
    assert [p["recordId"] for p in _persons(a)] != [p["recordId"] for p in _persons(b)]


def test_explicit_salt_is_deterministic_and_changes_with_the_salt(rec):
    a = mapper.map_records([rec], as_of=AS_OF, id_salt=SALT)
    b = mapper.map_records([rec], as_of=AS_OF, id_salt=SALT)
    c = mapper.map_records([rec], as_of=AS_OF, id_salt="another-synthetic-salt-0002")
    assert dumps(a.statements) == dumps(b.statements)
    assert dumps(a.statements) != dumps(c.statements)
    assert a.id_salt == SALT


@pytest.mark.parametrize("bad", ["", "short", "x" * 15, 12345, b"x" * 20])
def test_weak_or_wrong_type_salt_is_rejected(rec, bad):
    with pytest.raises(MappingError):
        mapper.map_records([rec], as_of=AS_OF, id_salt=bad)


def test_default_ids_differ_from_an_unsalted_hash(rec):
    """A guessed name must not reproduce a person id, with or without a salt."""
    subject = ids.sid("record", "entity", rec["entity"]["scheme"], rec["entity"]["value"])
    guess = rec["interested_party"]["display_name"]  # an attacker guessing the exact name still misses
    unsalted = {
        ids.sid("record", "person", ids.fold_name(guess)),
        ids.sid("record", "person", "", subject, ids.fold_name(guess)),
        ids.sid("record", "person", subject, ids.fold_name(guess)),
        str(uuid.uuid5(ids.NAMESPACE, ids.fold_name(guess))),
        hashlib.sha256(ids.fold_name(guess).encode()).hexdigest(),
    }
    for res in (mapper.map_records([rec], as_of=AS_OF), mapper.map_records([rec], as_of=AS_OF, id_salt=SALT)):
        shown = {p["recordId"] for p in _persons(res)} | {s["recordDetails"]["interestedParty"] for s in res.statements
                                                           if s["recordType"] == "relationship"}
        assert shown and not (shown & unsalted)


def test_guessed_name_recompute_misses_every_person_id(records):
    """Recompute ids from the true names with an empty salt and with a wrong salt: no id may match."""
    res = map_records(records, as_of=AS_OF, name_policy="full")
    real = {p["recordId"] for p in _persons(res)}
    assert real
    subjects = {s["recordDetails"]["subject"] for s in res.statements if s["recordType"] == "relationship"}
    names = [p["recordDetails"]["names"][0]["fullName"] for p in _persons(res)]
    for salt in ("", "guess", "synthetic-golden-salt-0000"):
        for subject in subjects:
            for name in names:
                assert ids.sid("record", "person", salt, subject, ids.fold_name(name)) not in real
    # sanity check of the test itself: with the right salt, the recompute does hit
    hit = {ids.sid("record", "person", SALT, subject, ids.fold_name(name)) for subject in subjects for name in names}
    assert hit & real


def test_same_person_gets_different_ids_under_different_subjects(rec):
    other = copy.deepcopy(rec)
    other["entity"] = {"scheme": "XX-REG", "value": "XX-7777"}
    other["record_id"] = "syn-other-subject"
    res = map_records([rec, other], as_of=AS_OF, name_policy="full")
    persons = _persons(res)
    assert len(persons) == 2 and persons[0]["recordId"] != persons[1]["recordId"]
    assert persons[0]["recordDetails"]["names"] == persons[1]["recordDetails"]["names"]


def test_salt_is_not_written_to_output(records):
    res = map_records(records, as_of=AS_OF)
    assert SALT not in dumps(res.statements) and SALT not in dumps(res.provenance)


def test_cli_without_salt_warns_and_is_not_reproducible(tmp_path, capsys):
    from bods_record_mapper.cli import main
    from conftest import FIX
    outs = []
    for n in (1, 2):
        d = tmp_path / str(n)
        assert main(["map", str(FIX / "records.jsonl"), "--out", str(d), "--as-of", AS_OF]) == 0
        outs.append((d / "statements.jsonl").read_bytes())
    assert outs[0] != outs[1]
    assert "random per-run salt" in capsys.readouterr().err


def test_cli_explicit_salt_is_reproducible_and_short_salt_fails(tmp_path, monkeypatch):
    from bods_record_mapper.cli import main
    from conftest import FIX
    monkeypatch.setenv("TEST_ID_SALT_VAR", SALT)
    for n in (1, 2):
        assert main(["map", str(FIX / "records.jsonl"), "--out", str(tmp_path / str(n)), "--as-of", AS_OF, "--id-salt-env", "TEST_ID_SALT_VAR"]) == 0
    assert (tmp_path / "1" / "statements.jsonl").read_bytes() == (tmp_path / "2" / "statements.jsonl").read_bytes()
    assert main(["map", str(FIX / "records.jsonl"), "--out", str(tmp_path / "3"), "--as-of", AS_OF, "--id-salt", "short"]) != 0
    monkeypatch.delenv("TEST_ID_SALT_VAR")
    assert main(["map", str(FIX / "records.jsonl"), "--out", str(tmp_path / "4"), "--as-of", AS_OF, "--id-salt-env", "TEST_ID_SALT_VAR"]) != 0


# ---- name policies ----

def test_policy_names():
    assert NAME_POLICIES == ("mask", "omit", "full")


def test_mask_shows_initials_omit_shows_none_full_shows_name(rec):
    d = {}
    for policy in NAME_POLICIES:
        d[policy] = _persons(map_records([rec], as_of=AS_OF, name_policy=policy))[0]["recordDetails"]
    assert d["mask"]["names"] == [{"fullName": "Z. Q."}]
    assert d["full"]["names"] == [{"fullName": "Dr. Zelda Quillfeather"}]
    assert d["omit"]["personType"] == "anonymousPerson" and "names" not in d["omit"]
    assert d["omit"]["unspecifiedPersonDetails"] == {"reason": "unknown", "description": "Name withheld by the publisher under its privacy policy"}


@pytest.mark.parametrize("name,expected", [
    ("Dr. Zelda Quillfeather", "Z. Q."), ("Zelda Quillfeather, Exampletown", "Z. Q."),
    ("Anne-Marie Fox", "A. M. F."), ("Prof. Dr. Ada Lovelace-Byron", "A. L. B."), ("", "[unnamed]"), ("Dr.", "[unnamed]"),
])
def test_initials(name, expected):
    assert initials(name) == expected


# ---- guard: flagged ----

def _party_name(rec, text):
    rec = copy.deepcopy(rec)
    rec["interested_party"]["display_name"] = text
    return rec


def _interest_detail(rec, text):
    rec = copy.deepcopy(rec)
    rec["interests"][0]["details"] = text
    return rec


FLAGGED = {
    "dob_german_in_name": lambda r: _party_name(r, "Zelda Quillfeather geb. 12.03.1970"),
    "dob_iso_in_name": lambda r: _party_name(r, "Zelda Quillfeather 1970-03-12"),
    "dob_words_in_detail": lambda r: _interest_detail(r, "born 12 March 1970"),
    "dob_us_in_detail": lambda r: _interest_detail(r, "DOB March 12, 1970"),
    "dob_compact_in_detail": lambda r: _interest_detail(r, "dob 19700312"),
    "birth_year_in_detail": lambda r: _interest_detail(r, "born 1970"),
    "national_phone_in_name": lambda r: _party_name(r, "Zelda Quillfeather 0170 1234567"),
    "national_phone_parens_in_detail": lambda r: _interest_detail(r, "call (030) 123 456 78"),
    "intl_phone_in_detail": lambda r: _interest_detail(r, "reach +44 20 7946 0958"),
    "street_de_in_detail": lambda r: _interest_detail(r, "lives at Musterstrasse 12"),
    "street_de_abbrev_in_detail": lambda r: _interest_detail(r, "Beispielweg 3a, Exampletown"),
    "street_en_in_detail": lambda r: _interest_detail(r, "42 Wallaby Way"),
    "street_fr_in_detail": lambda r: _interest_detail(r, "12 rue de Exemple"),
    "po_box_in_detail": lambda r: _interest_detail(r, "PO Box 4711"),
    "email_in_detail": lambda r: _interest_detail(r, "contact someone@example.invalid"),
    "eleven_digits_in_detail": lambda r: _interest_detail(r, "id 12345678901"),
    "care_of_in_name": lambda r: _party_name(r, "c/o Zelda Quillfeather"),
    "dob_in_source_url_query": lambda r: _source_url(r, "https://registry.example/x?dob=1970-03-12"),
    "birth_param_in_source_url": lambda r: _source_url(r, "https://registry.example/x?birthdate=x"),
    "credentials_in_source_url": lambda r: _source_url(r, "https://user@registry.example/x"),
    "date_in_source_url_fragment": lambda r: _source_url(r, "https://registry.example/x#12.03.1970"),
    "dob_in_source_system": lambda r: _set(r, ["source", "system"], "Register geb. 12.03.1970"),
    "address_in_document_type": lambda r: _set(r, ["source", "document_type"], "extract for Musterstrasse 12"),
    "dob_in_location_locator": lambda r: _set(r, ["source", "location", "locator"], "born 12 March 1970"),
    "dob_in_entity_name": lambda r: _set(r, ["entity", "name"], "Alder geb. 12.03.1970"),
    "forbidden_key": lambda r: _set(r, ["interested_party", "birth_date"], "1970-03-12"),
    "forbidden_key_nested": lambda r: _set(r, ["interested_party", "extra", "address"], "x"),
}


def _source_url(rec, url):
    rec = copy.deepcopy(rec)
    rec["source"]["url"] = url
    return rec


def _set(rec, path, value):
    rec = copy.deepcopy(rec)
    node = rec
    for p in path[:-1]:
        node = node.setdefault(p, {})
    node[path[-1]] = value
    return rec


@pytest.mark.parametrize("name", sorted(FLAGGED))
def test_guard_flags(rec, name):
    bad = FLAGGED[name](rec)
    assert scan_record(bad), name
    with pytest.raises(PrivacyError):
        mapper.map_records([bad], as_of=AS_OF, id_salt=SALT)


def test_guard_messages_name_the_path_but_never_the_value(rec):
    bad = _party_name(rec, "Zelda Quillfeather geb. 12.03.1970 someone@example.invalid")
    msg = " ".join(scan_record(bad))
    assert "display_name" in msg
    assert "12.03.1970" not in msg and "someone@" not in msg and "Zelda" not in msg
    with pytest.raises(PrivacyError) as err:
        mapper.map_records([bad], as_of=AS_OF, id_salt=SALT)
    assert "12.03.1970" not in str(err.value) and "someone@" not in str(err.value)


# ---- guard: must not flag ----

BENIGN = [
    "Series A voting rights", "nominal 600 EUR", "held 2019-2021", "from 2019 to 2021", "since March 2020",
    "register extract v2.1", "see table 3, page 12", "50.01% of shares", "ISIN-like XX0000000001",
    "voting 25% plus one share", "share class B (2020-2023)", "Meadow Street Holdings Ltd", "appointed 3 times",
]


@pytest.mark.parametrize("text", BENIGN)
def test_guard_does_not_flag_benign_text(rec, text):
    assert scan_record(_interest_detail(rec, text)) == []


def test_fixture_records_pass_the_guard(records):
    for r in records:
        assert scan_record(r) == [], r.get("record_id")


def test_guard_is_documented_as_heuristic():
    import bods_record_mapper.personal_data as pd
    assert "heuristic" in pd.__doc__.lower()


# ---- ids derived from a hash must not let a guessed name be confirmed ----

def _without_record_id(records):
    out = []
    for r in records:
        r = copy.deepcopy(r)
        r.pop("record_id", None)
        out.append(r)
    return out


def _all_record_ids(res):
    return {s["recordId"] for s in res.statements}


def _unsalted_candidates(r):
    """Every id an attacker holding a guessed record could compute without the salt."""
    subject = ids.sid("record", "entity", r["entity"]["scheme"], r["entity"]["value"])
    name = r["interested_party"].get("display_name", "")
    return {
        ids.sid("record", "relationship", "hash", content_hash(r)),           # earlier fallback: hash of the whole record
        ids.sid("record", "relationship", "id", content_hash(r)),
        ids.sid("record", "holder-entity", subject, "name", ids.fold_name(name)),
        ids.sid("record", "person", subject, ids.fold_name(name)),
        ids.sid("record", "person", "", subject, ids.fold_name(name)),
    }


@pytest.mark.parametrize("policy", ["mask", "omit"])
@pytest.mark.parametrize("explicit_salt", [True, False])
def test_records_without_record_id_cannot_be_recomputed_from_a_guessed_name(records, policy, explicit_salt):
    stripped = _without_record_id(records)
    kwargs = {"as_of": AS_OF, "name_policy": policy}
    res = mapper.map_records(stripped, id_salt=SALT, **kwargs) if explicit_salt else mapper.map_records(stripped, **kwargs)
    out = _all_record_ids(res)
    for r in stripped:
        assert not (_unsalted_candidates(r) & out)
    assert "Zelda" not in dumps(res.statements) or policy == "full"


@pytest.mark.parametrize("policy", ["mask", "omit"])
def test_guessing_the_name_of_the_first_record_misses_every_output_id(records, policy):
    guessed = _without_record_id(records)[0]
    assert guessed["interested_party"]["display_name"] == "Dr. Zelda Quillfeather"
    res = mapper.map_records(_without_record_id(records), as_of=AS_OF, name_policy=policy, id_salt=SALT)
    out = _all_record_ids(res)
    assert not (_unsalted_candidates(guessed) & out)
    # control: the formula with the right salt does hit, so the miss above comes from the salt and not from a wrong formula
    assert ids.sid("record", "relationship", "salted-hash", SALT, content_hash(guessed)) in out


def test_relationship_id_without_record_id_changes_with_the_salt_and_is_stable_for_one_salt(records):
    stripped = _without_record_id(records)
    a = mapper.map_records(stripped, as_of=AS_OF, id_salt=SALT)
    b = mapper.map_records(stripped, as_of=AS_OF, id_salt=SALT)
    c = mapper.map_records(stripped, as_of=AS_OF, id_salt="another-synthetic-salt-0002")
    rel = lambda res: [s["recordId"] for s in res.statements if s["recordType"] == "relationship"]
    assert rel(a) == rel(b) and not (set(rel(a)) & set(rel(c)))


@pytest.mark.parametrize("policy", ["mask", "omit"])
def test_name_only_holder_entity_id_cannot_be_recomputed_from_a_guessed_name(rec, policy):
    rec.pop("record_id")
    rec["interested_party"] = {"party_type": "entity", "display_name": "Quillfeather Family Trust"}
    for it in rec["interests"]:
        it.pop("beneficial_ownership_or_control", None)   # an entity holder cannot carry the person-only flag
    res = mapper.map_records([rec], as_of=AS_OF, name_policy=policy, id_salt=SALT)
    subject = ids.sid("record", "entity", rec["entity"]["scheme"], rec["entity"]["value"])
    guess = ids.sid("record", "holder-entity", subject, "name", ids.fold_name("Quillfeather Family Trust"))
    assert guess not in _all_record_ids(res)
    assert ids.sid("record", "holder-entity", subject, "salted-name", SALT, ids.fold_name("Quillfeather Family Trust")) in _all_record_ids(res)
