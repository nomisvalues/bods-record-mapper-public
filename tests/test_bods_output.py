import copy

import pytest

from bods_record_mapper import validate
from bods_record_mapper.personal_data import NAME_POLICIES
from conftest import map_records, AS_OF, PUBLISHER

REASONS = ["noBeneficialOwners", "subjectUnableToConfirmOrIdentifyBeneficialOwner", "interestedPartyHasNotProvidedInformation",
           "subjectExemptFromDisclosure", "interestedPartyExemptFromDisclosure", "unknown", "informationUnknownToPublisher"]


@pytest.mark.parametrize("policy", NAME_POLICIES)
@pytest.mark.parametrize("publisher", [None, PUBLISHER])
def test_all_fixtures_validate_against_bods_04(records, policy, publisher):
    res = map_records(records, as_of=AS_OF, publisher=publisher, name_policy=policy)
    assert validate.validate_bods(res.statements) == []


@pytest.mark.parametrize("reason", REASONS)
def test_every_unspecified_reason_maps(rec, reason):
    rec["interested_party"] = {"party_type": "unspecified", "unspecified_reason": reason}
    rec["interests"] = [{"type": "unknownInterest", "direct_or_indirect": "unknown"}]
    res = map_records([rec], as_of=AS_OF)
    assert validate.validate_bods(res.statements) == []
    rel = [s for s in res.statements if s["recordType"] == "relationship"][0]
    assert rel["recordDetails"]["interestedParty"] == {"reason": reason}
    assert not [s for s in res.statements if s["recordType"] == "person"]


def test_banded_and_exact_shares(records):
    res = map_records(records, as_of=AS_OF)
    shares = [i["share"] for s in res.statements if s["recordType"] == "relationship" for i in s["recordDetails"]["interests"] if "share" in i]
    keys = {frozenset(sh) for sh in shares}
    assert frozenset({"exclusiveMinimum", "maximum"}) in keys
    assert frozenset({"minimum", "exclusiveMaximum"}) in keys
    assert frozenset({"exact"}) in keys


def test_multiple_interests_and_dates_survive(records):
    res = map_records(records, as_of=AS_OF)
    multi = [s for s in res.statements if s["recordType"] == "relationship" and len(s["recordDetails"]["interests"]) == 2]
    assert len(multi) == 2
    interests = [i for s in multi for i in s["recordDetails"]["interests"]]
    assert {i["endDate"] for i in interests if "endDate" in i} == {"2025-12-31"}
    assert {i["startDate"] for i in interests if "startDate" in i} == {"2020-03-01"}


def test_nominal_goes_into_details(rec):
    res = map_records([rec], as_of=AS_OF)
    rel = [s for s in res.statements if s["recordType"] == "relationship"][0]
    assert "nominal 600 EUR" in rel["recordDetails"]["interests"][1]["details"]


def test_statement_ids_are_unique_and_long_enough(records):
    res = map_records(records, as_of=AS_OF)
    ids = [s["statementId"] for s in res.statements]
    assert len(ids) == len(set(ids))
    assert all(32 <= len(i) <= 64 for i in ids)


def test_conflicting_records_with_same_record_id_are_rejected(rec):
    other = copy.deepcopy(rec)
    other["interests"][0]["share"] = {"exact": "61"}
    from bods_record_mapper import MappingError
    with pytest.raises(MappingError):
        map_records([rec, other], as_of=AS_OF)


@pytest.mark.parametrize("bad", [
    lambda r: r.update(extra="x"),
    lambda r: r.pop("source"),
    lambda r: r["source"].pop("extractor"),
    lambda r: r.update(bods_version="0.3"),
    lambda r: r["interests"][0].update(share={"exact": 1.5}),
])
def test_mapper_rejects_malformed_records_itself(rec, bad):
    from bods_record_mapper import MapperError
    bad(rec)
    with pytest.raises(MapperError):
        map_records([rec], as_of=AS_OF)


def test_bad_policy_and_date(records):
    from bods_record_mapper import MappingError
    with pytest.raises(MappingError):
        map_records(records, as_of=AS_OF, name_policy="everything")
    with pytest.raises(MappingError):
        map_records(records, as_of="2026/02/01")
