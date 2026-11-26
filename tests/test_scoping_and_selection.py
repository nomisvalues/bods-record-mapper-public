"""Declaration scoping, statementDate and source selection, entity type, and hand-written expected values."""
import copy
from decimal import Decimal

import pytest

from bods_record_mapper import ids, validate
from conftest import AS_OF, PUBLISHER, SALT, map_records


def _by_type(res, kind):
    return [s for s in res.statements if s["recordType"] == kind]


def _record(subject_value, party, interests, statement_date="2026-01-10", retrieved_at="2026-01-15T10:00:00Z",
            sha="a" * 64, record_id=None, url="https://registry.example/docs/x"):
    r = {
        "bods_version": "0.4",
        "entity": {"scheme": "XX-REG", "value": subject_value, "name": "Subject " + subject_value},
        "interested_party": party,
        "interests": interests,
        "statement_date": statement_date,
        "source": {"type": "officialRegister", "system": "Synthetic Register XX", "document_sha256": sha, "url": url,
                   "retrieved_at": retrieved_at, "extractor": {"id": "synthetic-extractor", "version": "1.0.0"}},
    }
    if record_id:
        r["record_id"] = record_id
    return r


HOLDER = {"party_type": "entity", "display_name": "Shared Holder Ltd", "entity": {"scheme": "XX-REG", "value": "XX-0500"}}
DIRECT = [{"type": "shareholding", "direct_or_indirect": "direct", "share": {"exact": "10"}}]


# ---- declaration scoping ----

def test_declaration_subject_is_always_the_subjects_record_id(records):
    res = map_records(records, as_of=AS_OF)
    subject_ids = {s["recordDetails"]["subject"] for s in _by_type(res, "relationship")}
    assert subject_ids <= {s["recordId"] for s in res.statements}
    for s in _by_type(res, "relationship"):
        assert s["declarationSubject"] == s["recordDetails"]["subject"]
    for s in _by_type(res, "entity") + _by_type(res, "person"):
        assert s["declarationSubject"] in subject_ids
    for s in res.statements:
        if s["recordId"] in subject_ids:
            assert s["declarationSubject"] == s["recordId"]


def test_intermediate_entity_and_person_are_scoped_to_their_subject():
    a = _record("XX-0001", HOLDER, DIRECT, record_id="a")
    b = _record("XX-0002", HOLDER, DIRECT, record_id="b")
    res = map_records([a, b], as_of=AS_OF)
    subjects = {ids.sid("record", "entity", "XX-REG", v) for v in ("XX-0001", "XX-0002")}
    holders = [s for s in _by_type(res, "entity") if s["recordId"] not in subjects]
    assert len(holders) == 2                       # one holder statement per subject, never merged across subjects
    assert {h["declarationSubject"] for h in holders} == subjects
    assert holders[0]["recordId"] != holders[1]["recordId"]
    assert {i["id"] for i in holders[0]["recordDetails"]["identifiers"]} == {"XX-0500"}


def test_holder_that_is_also_a_subject_stays_a_separate_record():
    holder_as_subject = _record("XX-0500", {"party_type": "unspecified", "unspecified_reason": "unknown"},
                                [{"type": "unknownInterest", "direct_or_indirect": "unknown"}], record_id="c")
    a = _record("XX-0001", HOLDER, DIRECT, record_id="a")
    res = map_records([a, holder_as_subject], as_of=AS_OF)
    entities = _by_type(res, "entity")
    with_id = [e for e in entities if any(i["id"] == "XX-0500" for i in e["recordDetails"].get("identifiers", []))]
    assert len(with_id) == 2
    assert len({e["declarationSubject"] for e in with_id}) == 2


def test_two_records_for_one_subject_share_the_holder_and_the_person():
    p = {"party_type": "person", "display_name": "Quincy Fenwick"}
    a = _record("XX-0001", p, DIRECT, record_id="a")
    b = _record("XX-0001", p, [{"type": "votingRights", "direct_or_indirect": "direct"}], record_id="b", sha="b" * 64)
    res = map_records([a, b], as_of=AS_OF)
    assert len(_by_type(res, "person")) == 1 and len(_by_type(res, "relationship")) == 2
    assert len(_by_type(res, "entity")) == 1


# ---- statementDate ----

def test_statement_date_is_the_latest_contributing_source_date_not_as_of():
    p = {"party_type": "person", "display_name": "Quincy Fenwick"}
    a = _record("XX-0001", p, DIRECT, statement_date="2025-05-01", record_id="a")
    b = _record("XX-0001", p, DIRECT, statement_date="2025-09-30", record_id="b", sha="b" * 64)
    c = _record("XX-0001", p, DIRECT, statement_date="2024-12-31", record_id="c", sha="c" * 64)
    res = map_records([a, b, c], as_of="2026-02-01")
    for kind in ("entity", "person"):
        assert [s["statementDate"] for s in _by_type(res, kind)] == ["2025-09-30"]
    assert sorted(s["statementDate"] for s in _by_type(res, "relationship")) == ["2024-12-31", "2025-05-01", "2025-09-30"]


# ---- source selection ----

def test_statement_source_is_the_latest_retrieved_not_the_smallest_hash():
    p = {"party_type": "person", "display_name": "Quincy Fenwick"}
    old = _record("XX-0001", p, DIRECT, record_id="a", sha="0" * 64, retrieved_at="2026-01-01T00:00:00Z",
                  url="https://registry.example/docs/old")
    new = _record("XX-0001", p, DIRECT, record_id="b", sha="f" * 64, retrieved_at="2026-01-20T08:00:00Z",
                  url="https://registry.example/docs/new")
    res = map_records([old, new], as_of=AS_OF)
    for kind in ("entity", "person"):
        s = _by_type(res, kind)[0]
        assert s["source"]["url"] == "https://registry.example/docs/new"
        assert s["source"]["retrievedAt"] == "2026-01-20T08:00:00Z"
        assert "f" * 64 in s["source"]["description"]
    # input order does not change the selection
    res2 = map_records([new, old], as_of=AS_OF)
    assert [s["source"] for s in res.statements] == [s["source"] for s in res2.statements]


def test_date_only_and_timestamp_retrieved_at_compare_sensibly():
    p = {"party_type": "person", "display_name": "Quincy Fenwick"}
    day = _record("XX-0001", p, DIRECT, record_id="a", sha="0" * 64, retrieved_at="2026-01-20", url="https://registry.example/day")
    stamp = _record("XX-0001", p, DIRECT, record_id="b", sha="1" * 64, retrieved_at="2026-01-20T00:00:01Z", url="https://registry.example/stamp")
    assert _by_type(map_records([day, stamp], as_of=AS_OF), "person")[0]["source"]["url"] == "https://registry.example/stamp"


# ---- entity type ----

def test_registered_entity_only_with_a_coded_scheme():
    coded = _record("XX-0001", HOLDER, DIRECT, record_id="a")
    uncoded_party = {"party_type": "entity", "display_name": "Unregistered Partners",
                     "identifiers": [{"id": "LOCAL-77", "scheme_name": "Synthetic local number"}]}
    uncoded = _record("XX-0002", uncoded_party, DIRECT, record_id="b")
    nameonly = _record("XX-0003", {"party_type": "entity", "display_name": "Plain Name Ltd"}, DIRECT, record_id="c")
    res = map_records([coded, uncoded, nameonly], as_of=AS_OF)
    kinds = {e["recordDetails"].get("name"): e["recordDetails"]["entityType"]["type"] for e in _by_type(res, "entity")}
    assert kinds["Shared Holder Ltd"] == "registeredEntity"
    assert kinds["Subject XX-0001"] == "registeredEntity"
    assert kinds["Unregistered Partners"] == "legalEntity"
    assert kinds["Plain Name Ltd"] == "legalEntity"
    assert validate.validate_bods(res.statements) == []


# ---- hand-written expected values: nothing below is derived from a golden file ----

def _interests(*interests, party=None):
    res = map_records([_record("XX-0001", party or HOLDER, list(interests), record_id="a")], as_of=AS_OF)
    return _by_type(res, "relationship")[0]["recordDetails"]["interests"]


def test_exact_share_is_a_json_number_without_trailing_zeros():
    got = _interests({"type": "shareholding", "direct_or_indirect": "direct", "share": {"exact": "33.30"}})
    assert got == [{"type": "shareholding", "directOrIndirect": "direct", "share": {"exact": Decimal("33.3")}}]
    from bods_record_mapper.canonical import dumps
    assert dumps(got[0]["share"]) == '{"exact":33.3}'


@pytest.mark.parametrize("given,expected", [
    ({"exact": "100"}, {"exact": 100}),
    ({"exact": "0"}, {"exact": 0}),
    ({"exact": 60}, {"exact": 60}),
    ({"minimum": "25", "maximum": "50"}, {"minimum": 25, "maximum": 50}),
    ({"exclusiveMinimum": "25", "maximum": "50"}, {"exclusiveMinimum": 25, "maximum": 50}),
    ({"minimum": "25", "exclusiveMaximum": "50"}, {"minimum": 25, "exclusiveMaximum": 50}),
    ({"exclusiveMinimum": "50", "exclusiveMaximum": "75"}, {"exclusiveMinimum": 50, "exclusiveMaximum": 75}),
    ({"minimum": "75"}, {"minimum": 75}),
    ({"exclusiveMaximum": "25"}, {"exclusiveMaximum": 25}),
])
def test_share_shapes_map_key_for_key(given, expected):
    got = _interests({"type": "shareholding", "direct_or_indirect": "indirect", "share": given})[0]["share"]
    assert got == expected and set(got) == set(expected)


def test_interest_fields_map_exactly():
    got = _interests({
        "type": "votingRights", "direct_or_indirect": "indirect", "beneficial_ownership_or_control": False,
        "details": "Class B", "nominal": {"amount": "1000", "currency": "CHF"}, "share": {"minimum": "25", "maximum": "50"},
        "start_date": "2020-01-31", "end_date": "2023-06-30",
    })
    assert got == [{
        "type": "votingRights", "directOrIndirect": "indirect", "beneficialOwnershipOrControl": False,
        "details": "Class B; nominal 1000 CHF", "share": {"minimum": 25, "maximum": 50},
        "startDate": "2020-01-31", "endDate": "2023-06-30",
    }]


def test_beneficial_ownership_flag_is_never_invented():
    got = _interests({"type": "shareholding", "direct_or_indirect": "direct", "share": {"exact": "51"}})
    assert "beneficialOwnershipOrControl" not in got[0]


@pytest.mark.parametrize("reason", ["noBeneficialOwners", "subjectUnableToConfirmOrIdentifyBeneficialOwner",
                                    "interestedPartyHasNotProvidedInformation", "subjectExemptFromDisclosure",
                                    "interestedPartyExemptFromDisclosure", "unknown", "informationUnknownToPublisher"])
def test_unspecified_party_maps_to_the_reason_and_creates_no_party_statement(reason):
    rec = _record("XX-0001", {"party_type": "unspecified", "unspecified_reason": reason},
                  [{"type": "unknownInterest", "direct_or_indirect": "unknown"}], record_id="a")
    res = map_records([rec], as_of=AS_OF)
    rel = _by_type(res, "relationship")[0]
    assert rel["recordDetails"]["interestedParty"] == {"reason": reason}
    assert rel["recordDetails"]["interests"] == [{"type": "unknownInterest", "directOrIndirect": "unknown"}]
    assert len(res.statements) == 2 and not _by_type(res, "person")


def test_unspecified_party_with_explicit_zero_interest_details():
    rec = _record("XX-0001", {"party_type": "unspecified", "unspecified_reason": "noBeneficialOwners"},
                  [{"type": "unknownInterest", "direct_or_indirect": "unknown", "details": "Register states no owner above 25%"}],
                  record_id="a")
    res = map_records([rec], as_of=AS_OF)
    assert _by_type(res, "relationship")[0]["recordDetails"]["interests"][0]["details"] == "Register states no owner above 25%"
