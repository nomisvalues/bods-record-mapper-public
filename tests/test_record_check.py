"""Built-in input validation: the mapper rejects bad records itself, with MappingError and never a raw KeyError."""
import copy

import pytest

from bods_record_mapper import MappingError, mapper, validate
from bods_record_mapper.record_check import check_record
from conftest import AS_OF, SALT


def _m(rec, fn):
    r = copy.deepcopy(rec)
    fn(r)
    return r


def _drop(path):
    def go(r):
        node = r
        for p in path[:-1]:
            node = node[p]
        del node[path[-1]]
    return go


def _set(path, value):
    def go(r):
        node = r
        for p in path[:-1]:
            node = node[p]
        node[path[-1]] = value
    return go


def _first(**kw):
    return lambda r: r["interests"][0].update(kw)


# name -> (mutator, can the JSON Schema express this rule?)
INVALID = {
    "bogus_interest_type": (_first(type="bogusType"), True),
    "missing_interest_type": (lambda r: r["interests"][0].pop("type"), True),
    "directness_sideways": (_first(direct_or_indirect="sideways"), True),
    "missing_directness": (lambda r: r["interests"][0].pop("direct_or_indirect"), True),
    "bad_start_date": (_first(start_date="2020-13-01"), True),
    "impossible_calendar_date": (_first(start_date="2021-02-30"), False),
    "start_date_not_iso": (_first(start_date="01.02.2020"), True),
    "retrieved_at_words": (_set(["source", "retrieved_at"], "yesterday"), True),
    "retrieved_at_bad_time": (_set(["source", "retrieved_at"], "2026-01-15T25:00:00Z"), True),
    "sha_not_hex": (_set(["source", "document_sha256"], "zz"), True),
    "sha_uppercase": (lambda r: r["source"].update(document_sha256=r["source"]["document_sha256"].upper()), True),
    "min_greater_than_max": (_first(share={"minimum": "60", "maximum": "40"}), False),
    "exclusive_bounds_equal": (_first(share={"exclusiveMinimum": "40", "exclusiveMaximum": "40"}), False),
    "end_before_start": (_first(start_date="2021-05-01", end_date="2021-04-30"), False),
    "exact_and_minimum": (_first(share={"exact": "50", "minimum": "10"}), True),
    "exact_and_exclusive_max": (_first(share={"exact": "50", "exclusiveMaximum": "60"}), True),
    "empty_share": (_first(share={}), True),
    "unknown_share_key": (_first(share={"approx": "50"}), True),
    "share_over_100": (_first(share={"exact": "100.5"}), True),
    "negative_share": (_first(share={"exact": "-1"}), True),
    "float_share": (_first(share={"exact": 60.5}), True),
    "share_not_a_number": (_first(share={"exact": "abc"}), True),
    "as_of_like_statement_date": (_set(["statement_date"], "2026-13-45"), True),
    "statement_date_slashes": (_set(["statement_date"], "2026/01/10"), True),
    "person_with_entity_key": (lambda r: r["interested_party"].update(entity={"scheme": "XX-REG", "value": "XX-9"}), True),
    "person_without_name": (_drop(["interested_party", "display_name"]), True),
    "entity_party_without_name_or_id": (lambda r: (r["interested_party"].clear(), r["interested_party"].update(party_type="entity")), False),
    "unspecified_with_name": (lambda r: r["interested_party"].update(party_type="unspecified", unspecified_reason="unknown"), True),
    "unspecified_without_reason": (lambda r: (r["interested_party"].clear(), r["interested_party"].update(party_type="unspecified")), True),
    "unspecified_bad_reason": (lambda r: (r["interested_party"].clear(), r["interested_party"].update(party_type="unspecified", unspecified_reason="whatever")), True),
    "party_type_unknown": (_set(["interested_party", "party_type"], "robot"), True),
    "no_interests": (_set(["interests"], []), True),
    "interests_not_a_list": (_set(["interests"], {"type": "shareholding"}), True),
    "interest_not_an_object": (_set(["interests"], ["shareholding"]), True),
    "bad_scheme_lowercase": (_set(["entity", "scheme"], "xx_reg"), True),
    "empty_entity_value": (_set(["entity", "value"], ""), True),
    "missing_source": (_drop(["source"]), True),
    "missing_extractor": (_drop(["source", "extractor"]), True),
    "missing_document_hash": (_drop(["source", "document_sha256"]), True),
    "http_source_url": (_set(["source", "url"], "http://registry.example/x"), True),
    "source_url_with_spaces": (_set(["source", "url"], "https://registry.example/a b"), True),
    "source_type_list_empty": (_set(["source", "type"], []), True),
    "source_type_list_duplicates": (_set(["source", "type"], ["verified", "verified"]), True),
    "source_type_list_unknown_member": (_set(["source", "type"], ["verified", "rumour"]), True),
    "source_type_list_not_strings": (_set(["source", "type"], [1]), True),
    "source_description_empty": (_set(["source", "description"], ""), True),
    "source_description_too_long": (_set(["source", "description"], "x" * 301), True),
    "source_type_unknown": (_set(["source", "type"], "rumour"), True),
    "wrong_bods_version": (_set(["bods_version"], "0.3"), True),
    "extra_top_level_key": (lambda r: r.update(extra="x"), True),
    "extra_interest_key": (_first(extra="x"), True),
    "nominal_bad_currency": (_first(nominal={"amount": "10", "currency": "euro"}), True),
    "nominal_zero_amount": (_first(nominal={"amount": "0", "currency": "EUR"}), True),
    "jurisdiction_not_iso": (lambda r: (r["interested_party"].clear(), r["interested_party"].update(party_type="entity", display_name="X Ltd", jurisdiction="Germany")), True),
}


@pytest.mark.parametrize("name", sorted(INVALID))
def test_builtin_check_rejects(rec, name):
    bad = _m(rec, INVALID[name][0])
    problems = check_record(bad)
    assert problems, name
    assert all(isinstance(p, str) for p in problems)


@pytest.mark.parametrize("name", sorted(INVALID))
def test_mapper_raises_mapping_error_never_keyerror(rec, name):
    bad = _m(rec, INVALID[name][0])
    with pytest.raises(MappingError) as err:
        mapper.map_records([bad], as_of=AS_OF, id_salt=SALT)
    assert not isinstance(err.value, KeyError)
    assert "record 0" in str(err.value)


@pytest.mark.parametrize("name", sorted(n for n, (_, expressible) in INVALID.items() if expressible))
def test_builtin_check_agrees_with_the_json_schema(rec, name):
    bad = _m(rec, INVALID[name][0])
    assert validate.validate_record(bad) != [], name


def test_all_fixture_records_pass_builtin_and_schema(records):
    for r in records:
        assert check_record(r) == []
        assert validate.validate_record(r) == []


@pytest.mark.parametrize("bad", [None, 5, "text", [], [1]])
def test_non_object_records_are_mapping_errors(bad):
    with pytest.raises(MappingError):
        mapper.map_records([bad], as_of=AS_OF, id_salt=SALT)


@pytest.mark.parametrize("as_of", ["2026-13-45", "2026-02-30", "2026/02/01", "yesterday", "", None, 20260201])
def test_bad_as_of_is_a_mapping_error(records, as_of):
    with pytest.raises(MappingError):
        mapper.map_records(records, as_of=as_of, id_salt=SALT)


def test_error_text_never_echoes_input_values(rec):
    bad = _m(rec, lambda r: (r["interests"][0].update(type="leaky-value-type"), r["source"].update(url="http://leaky-value.example")))
    with pytest.raises(MappingError) as err:
        mapper.map_records([bad], as_of=AS_OF, id_salt=SALT)
    assert "leaky-value" not in str(err.value)


def test_index_of_the_bad_record_is_reported(records):
    bad = _m(records[2], _first(type="bogusType"))
    with pytest.raises(MappingError, match="record 1"):
        mapper.map_records([records[0], bad], as_of=AS_OF, id_salt=SALT)


@pytest.mark.parametrize("share", [{"exact": "0"}, {"exact": "100"}, {"exact": 100}, {"exact": "33.333333"},
                                   {"minimum": "25", "maximum": "25"}, {"exclusiveMinimum": "25", "exclusiveMaximum": "50"}])
def test_valid_edge_shares_are_accepted(rec, share):
    assert check_record(_m(rec, _first(share=share))) == []


@pytest.mark.parametrize("types", ["verified", ["verified"], ["selfDeclaration", "verified"], ["officialRegister", "verified", "thirdParty"]])
def test_valid_source_types_are_accepted_by_both_validators(rec, types):
    good = _m(rec, _set(["source", "type"], types))
    assert check_record(good) == [] and validate.validate_record(good) == []


def test_source_types_and_description_reach_bods_source_for_all_statement_kinds(rec):
    r = _m(rec, lambda x: x["source"].update(type=["selfDeclaration", "verified"], description="Reported by the child and validated"))
    res = mapper.map_records([r], as_of=AS_OF, id_salt=SALT)
    assert validate.validate_bods(res.statements) == []
    for s in res.statements:
        assert s["source"]["type"] == ["selfDeclaration", "verified"]
        assert s["source"]["description"].startswith("Reported by the child and validated; ")
