"""GLEIF Level 2 adapter. Expected values below are derived by hand from the verbatim rows in rr-excerpt.csv."""
import csv
import io
import json
import zipfile

import pytest

from bods_record_mapper import MappingError, validate
from bods_record_mapper import gleif_l2
from bods_record_mapper.canonical import jsonl
from bods_record_mapper.cli import main
from bods_record_mapper.gleif_l2 import lei_checksum_ok
from conftest import AS_OF, FIX, GLEIF_META, PUBLISHER, SALT, gleif_records, map_records

EXCERPT = FIX / "gleif" / "rr-excerpt.csv"


def _rows():
    return list(gleif_l2.read_rows(EXCERPT))


def _by_key(res):
    return {r["record_id"]: r for r in res.records}


# ---- hand-derived expectations (csv record number in the excerpt: file row, header is record 1) ----
# record 2:  001GPB6A9XPE8XJICC14 IS_FUND-MANAGED_BY 5493001Z012YSB2A0K51, ACTIVE, relationship period from 2012-11-29, updated 2025-04-19
# record 3:  001GPB6A9XPE8XJICC14 IS_SUBFUND_OF C7J4FOV6ELAVE39B7M82, ACTIVE, from 2012-11-29, updated 2025-04-19
# record 4:  010PWNH4K3BLIC3I7R03 IS_DIRECTLY_CONSOLIDATED_BY 549300COKYB5EGSU1838, ACTIVE, from 2017-12-06, updated 2024-10-07
# record 5:  010PWNH4K3BLIC3I7R03 IS_ULTIMATELY_CONSOLIDATED_BY 549300B2Q47IR0CR5B54, ACTIVE, from 2017-12-06, standard IFRS
# record 6:  097900BHFR0000075034 IS_INTERNATIONAL_BRANCH_OF 31570010000000043842, ACTIVE, from 2005-11-23, updated 2026-05-07
# record 7:  2138001O58LK96K8IT10 IS_FEEDER_TO 213800GOZXIM63WT7K19, ACTIVE, from 2022-04-21, updated 2026-04-16
# record 8:  254900EIXJ4NHQFFRO95 IS_FUND-MANAGED_BY 549300H0UOR2MEDO5268, INACTIVE, 2021-05-21 to 2022-03-14
# record 9:  3358004PAMANVCIWEI21 IS_SUBFUND_OF 549300ON71F6PVXRBF54, status NULL
# record 10: 549300066M81XS8R6R21 IS_DIRECTLY_CONSOLIDATED_BY Z2VZBHUMB7PWWJ63I008, INACTIVE, no relationship period

def test_active_rows_map_to_six_records_in_file_order_and_skips_are_counted():
    res = gleif_records()
    assert [r["entity"]["value"] for r in res.records] == [
        "001GPB6A9XPE8XJICC14", "001GPB6A9XPE8XJICC14", "010PWNH4K3BLIC3I7R03", "010PWNH4K3BLIC3I7R03", "097900BHFR0000075034", "213800GOZXIM63WT7K19"]
    assert res.skipped == {"status INACTIVE": 2, "status NULL": 1}


@pytest.mark.parametrize("child,parent,rtype,label,directness,start,stamp,locator", [
    ("001GPB6A9XPE8XJICC14", "5493001Z012YSB2A0K51", "IS_FUND-MANAGED_BY", "Fund management", "direct", "2012-11-29", "2025-04-19", 2),
    ("001GPB6A9XPE8XJICC14", "C7J4FOV6ELAVE39B7M82", "IS_SUBFUND_OF", "Sub-fund relationship", "direct", "2012-11-29", "2025-04-19", 3),
    ("010PWNH4K3BLIC3I7R03", "549300COKYB5EGSU1838", "IS_DIRECTLY_CONSOLIDATED_BY", "Accounting consolidation", "direct", "2017-12-06", "2024-10-07", 4),
    ("010PWNH4K3BLIC3I7R03", "549300B2Q47IR0CR5B54", "IS_ULTIMATELY_CONSOLIDATED_BY", "Accounting consolidation, ultimate parent", "unknown", "2017-12-06", "2024-10-07", 5),
    ("097900BHFR0000075034", "31570010000000043842", "IS_INTERNATIONAL_BRANCH_OF", "International branch", "direct", "2005-11-23", "2026-05-07", 6),
    ("2138001O58LK96K8IT10", "213800GOZXIM63WT7K19", "IS_FEEDER_TO", "Interested party is a feeder fund that invests (almost) exclusively in the subject", "direct", "2022-04-21", "2026-04-16", 7),
])
def test_each_relationship_type_maps_by_hand_derived_values(child, parent, rtype, label, directness, start, stamp, locator):
    rec = _by_key(gleif_records())["gleif-l2:%s>%s:%s" % (child, parent, rtype)]
    subject, holder = (parent, child) if rtype == "IS_FEEDER_TO" else (child, parent)   # feeder: the master fund is the subject
    assert rec["entity"] == {"scheme": "XI-LEI", "value": subject}
    assert rec["interested_party"] == {"party_type": "entity", "entity": {"scheme": "XI-LEI", "value": holder}}
    (interest,) = rec["interests"]
    assert interest["type"] == "otherInfluenceOrControl"
    assert interest["direct_or_indirect"] == directness
    assert interest["start_date"] == start and "end_date" not in interest
    assert "beneficial_ownership_or_control" not in interest and "share" not in interest
    assert interest["details"].startswith("%s (GLEIF %s); no ownership percentage is stated" % (label, rtype))
    assert rec["statement_date"] == stamp
    assert rec["source"]["type"] == ["selfDeclaration", "verified"]
    assert rec["source"]["description"] == "GLEIF Level 2 relationship record, reported by the child entity and validated by the LEI issuer"
    assert rec["source"]["document_sha256"] == GLEIF_META["original_file_sha256"]
    assert rec["source"]["url"] == GLEIF_META["source_url"] and rec["source"]["retrieved_at"] == "2026-11-26"
    assert rec["source"]["extractor"]["id"] == "bods-record-mapper.gleif-l2"
    assert rec["source"]["location"]["locator"].startswith("csv record %d " % locator)


def test_feeder_relationship_is_inverted_with_the_exact_details_text():
    rec = _by_key(gleif_records())["gleif-l2:2138001O58LK96K8IT10>213800GOZXIM63WT7K19:IS_FEEDER_TO"]
    assert rec["entity"]["value"] == "213800GOZXIM63WT7K19"                                  # master fund: subject
    assert rec["interested_party"]["entity"]["value"] == "2138001O58LK96K8IT10"              # feeder fund: interested party
    assert rec["interests"][0]["details"] == ("Interested party is a feeder fund that invests (almost) exclusively in the subject (GLEIF IS_FEEDER_TO); "
                                             "no ownership percentage is stated")
    out = map_records([rec], as_of=AS_OF, publisher=PUBLISHER).statements
    subject_rid = {s["recordId"]: s for s in out if s["recordType"] == "entity"}
    (rel,) = [s for s in out if s["recordType"] == "relationship"]
    sub, party = subject_rid[rel["recordDetails"]["subject"]], subject_rid[rel["recordDetails"]["interestedParty"]]
    assert sub["recordDetails"]["identifiers"][0]["id"] == "213800GOZXIM63WT7K19"
    assert party["recordDetails"]["identifiers"][0]["id"] == "2138001O58LK96K8IT10"


def test_accounting_standard_qualifier_is_kept_in_details_only_when_present():
    standards = {}
    for r in gleif_records().records:
        d = r["interests"][0]["details"]
        standards[r["record_id"].split(":")[-1] + "@" + r["entity"]["value"]] = d.split("accounting standard ")[1] if "accounting standard " in d else None
    assert standards == {
        "IS_FUND-MANAGED_BY@001GPB6A9XPE8XJICC14": None,
        "IS_SUBFUND_OF@001GPB6A9XPE8XJICC14": None,
        "IS_DIRECTLY_CONSOLIDATED_BY@010PWNH4K3BLIC3I7R03": None,          # qualifier present but empty in the file
        "IS_ULTIMATELY_CONSOLIDATED_BY@010PWNH4K3BLIC3I7R03": "IFRS",
        "IS_INTERNATIONAL_BRANCH_OF@097900BHFR0000075034": "OTHER_ACCOUNTING_STANDARD",
        "IS_FEEDER_TO@213800GOZXIM63WT7K19": None,
    }


def test_accounting_period_is_not_mistaken_for_the_relationship_period():
    direct = [r for r in gleif_records().records if "IS_DIRECTLY" in r["record_id"]][0]
    assert direct["interests"][0]["start_date"] == "2017-12-06"   # the row's accounting period starts 2021-01-01


def test_include_inactive_adds_two_rows_and_the_end_date():
    res = gleif_records(include_inactive=True)
    assert len(res.records) == 8 and res.skipped == {"status NULL": 1}
    ended = [r for r in res.records if r["entity"]["value"] == "254900EIXJ4NHQFFRO95"][0]
    assert ended["interests"][0]["start_date"] == "2021-05-21" and ended["interests"][0]["end_date"] == "2022-03-14"
    noperiod = [r for r in res.records if r["entity"]["value"] == "549300066M81XS8R6R21"][0]
    assert "start_date" not in noperiod["interests"][0] and "end_date" not in noperiod["interests"][0]


def test_record_ids_are_unique_and_output_is_deterministic():
    a, b = gleif_records(), gleif_records()
    assert jsonl(a.records) == jsonl(b.records)
    assert len({r["record_id"] for r in a.records}) == len(a.records)


# ---- LEI validation and fail-closed behaviour ----

@pytest.mark.parametrize("lei", ["001GPB6A9XPE8XJICC14", "5493001Z012YSB2A0K51", "2138001O58LK96K8IT10", "097900BHFR0000075034"])
def test_real_leis_pass_the_checksum(lei):
    assert lei_checksum_ok(lei)


@pytest.mark.parametrize("lei", ["001GPB6A9XPE8XJICC15", "001GPB6A9XPE8XJICC1", "001gpb6a9xpe8xjicc14", "", "001GPB6A9XPE8XJICC1Z", "0" * 20, " 001GPB6A9XPE8XJICC14"])
def test_bad_leis_fail_the_checksum(lei):
    assert not lei_checksum_ok(lei)


def _with(rows_fn, **kw):
    rows = _rows()
    rows_fn(rows)
    return gleif_l2.l2_records(rows, document_sha256="a" * 64, source_url="https://example.org/x", retrieved_at="2026-11-26", extractor_version="0", **kw)


BAD_ROWS = {
    "invalid LEI": [
        lambda rows: rows[0].update({"Relationship.StartNode.NodeID": "4469000001BG7ASKSB18"}),   # checksum fails (found in the real file)
        lambda rows: rows[0].update({"Relationship.EndNode.NodeID": "not-a-lei"}),
    ],
    "non-LEI node type": [
        lambda rows: rows[0].update({"Relationship.StartNode.NodeIDType": "NATIONAL_ID"}),
        lambda rows: rows[0].update({"Relationship.EndNode.NodeIDType": "EXCEPTION"}),
    ],
    "unknown relationship type": [
        lambda rows: rows[0].update({"Relationship.RelationshipType": "IS_OWNED_BY"}),
    ],
    "malformed row": [
        lambda rows: rows[0].update({"Relationship.RelationshipStatus": None}),   # a short row: DictReader fills None
        lambda rows: rows[0].update({"Relationship.EndNode.NodeID": None}),
    ],
}
BAD_CASES = [(reason, m) for reason, ms in BAD_ROWS.items() for m in ms]


@pytest.mark.parametrize("reason,mutate", BAD_CASES)
def test_default_mode_skips_and_counts_a_bad_row(reason, mutate):
    res = _with(mutate)
    assert res.skipped == {reason: 1, "status INACTIVE": 2, "status NULL": 1}
    assert len(res.records) == 5 and res.rows_read == 9


@pytest.mark.parametrize("reason,mutate", BAD_CASES)
def test_strict_mode_raises_on_a_bad_row_without_echoing_the_value(reason, mutate):
    with pytest.raises(MappingError) as err:
        _with(mutate, strict=True)
    assert "csv record 2" in str(err.value)
    assert "4469000001BG7ASKSB18" not in str(err.value) and "not-a-lei" not in str(err.value)


def test_summary_counts_rows_read_written_and_skipped_by_reason():
    def two_bad(rows):
        rows[0]["Relationship.StartNode.NodeID"] = "4469000001BG7ASKSB18"
        rows[1]["Relationship.RelationshipType"] = "IS_OWNED_BY"
    res = _with(two_bad)
    assert res.summary() == {"rows_read": 9, "records_written": 4, "rows_skipped": 5,
                             "skipped_by_reason": {"invalid LEI": 1, "status INACTIVE": 2, "status NULL": 1, "unknown relationship type": 1}}


def test_missing_required_columns_stay_fatal_in_default_mode():
    with pytest.raises(MappingError, match="missing columns"):
        _with(lambda rows: [r.pop("Relationship.RelationshipType") for r in rows])


def test_not_an_rr_file_is_rejected():
    with pytest.raises(MappingError, match="missing columns"):
        gleif_l2.l2_records([{"a": "b"}], document_sha256="a" * 64, source_url="https://example.org/x", retrieved_at="2026-11-26", extractor_version="0")


def test_bad_retrieved_at_is_rejected():
    with pytest.raises(MappingError):
        gleif_l2.l2_records(_rows(), document_sha256="a" * 64, source_url="https://example.org/x", retrieved_at="today", extractor_version="0")


def test_invalid_relationship_period_is_skipped_and_counted():
    def bad(rows):
        for i in range(1, 6):
            if rows[0].get("Relationship.Period.%d.periodType" % i) == "RELATIONSHIP_PERIOD":
                rows[0]["Relationship.Period.%d.endDate" % i] = "2001-01-01T00:00:00Z"
    res = _with(bad)
    assert res.skipped.get("invalid relationship period") == 1 and len(res.records) == 5


# ---- end to end through the mapper ----

def test_adapter_output_maps_to_valid_bods_with_provenance():
    res = map_records(gleif_records().records, as_of=AS_OF, publisher=PUBLISHER)
    assert validate.validate_bods(res.statements) == []
    for row in res.provenance:
        assert validate.validate_provenance_row(row) == []
    kinds = [s["recordType"] for s in res.statements]
    assert kinds.count("relationship") == 6 and "person" not in kinds
    assert all(s["recordDetails"]["entityType"]["type"] == "registeredEntity" for s in res.statements if s["recordType"] == "entity")
    for s in res.statements:
        if s["recordType"] == "relationship":
            assert s["source"]["type"] == ["selfDeclaration", "verified"]
            assert s["source"]["description"].startswith("GLEIF Level 2 relationship record, reported by the child entity and validated by the LEI issuer; ")
            assert s["declarationSubject"] == s["recordDetails"]["subject"]


def test_adapter_records_pass_the_input_schema_and_the_personal_data_guard():
    from bods_record_mapper.personal_data import scan_record
    for r in gleif_records(include_inactive=True).records:
        assert validate.validate_record(r) == []
        assert scan_record(r) == []


def test_adapter_and_mapper_match_goldens():
    l2 = gleif_records()
    assert jsonl(l2.records) == (FIX / "golden" / "gleif.records.jsonl").read_bytes()
    res = map_records(l2.records, as_of=AS_OF, publisher=PUBLISHER)
    assert jsonl(res.statements) == (FIX / "golden" / "gleif.statements.jsonl").read_bytes()
    assert jsonl(res.provenance) == (FIX / "golden" / "gleif.provenance.jsonl").read_bytes()


def test_excerpt_file_is_the_pinned_one():
    import hashlib
    assert hashlib.sha256(EXCERPT.read_bytes()).hexdigest() == GLEIF_META["excerpt_sha256"]
    assert len(_rows()) == len(GLEIF_META["excerpt_csv_records"])


# ---- input handling and CLI ----

def test_zip_input_is_read_like_plain_csv(tmp_path):
    z = tmp_path / "rr.csv.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(EXCERPT, "rr.csv")
    assert list(gleif_l2.read_rows(z)) == _rows()


def test_zip_with_two_csv_files_is_rejected(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(EXCERPT, "a.csv")
        zf.write(EXCERPT, "b.csv")
    with pytest.raises(MappingError):
        list(gleif_l2.read_rows(z))


def test_cli_gleif_l2_then_map(tmp_path, capsys, monkeypatch):
    out = tmp_path / "records.jsonl"
    args = ["gleif-l2", str(EXCERPT), "--out", str(out), "--source-url", GLEIF_META["source_url"], "--retrieved-at", "2026-11-26"]
    assert main(args + ["--document-sha256", GLEIF_META["original_file_sha256"]]) == 0
    assert out.read_bytes() == (FIX / "golden" / "gleif.records.jsonl").read_bytes()
    assert "skipped 2 rows: status INACTIVE" in capsys.readouterr().err
    assert main(args + ["--limit", "3"]) == 0
    lines = out.read_text().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[0])["source"]["document_sha256"] == GLEIF_META["excerpt_sha256"]  # default: hash of the input file
    monkeypatch.setenv("TEST_ID_SALT_VAR", SALT)
    assert main(["map", str(out), "--out", str(tmp_path / "o"), "--as-of", AS_OF, "--id-salt-env", "TEST_ID_SALT_VAR"]) == 0
    assert main(["check", str(tmp_path / "o" / "statements.jsonl"), "--provenance", str(tmp_path / "o" / "provenance.jsonl")]) == 0


def test_cli_rejects_bad_input_with_nonzero_exit(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    assert main(["gleif-l2", str(bad), "--out", str(tmp_path / "o.jsonl"), "--source-url", "https://example.org/x", "--retrieved-at", "2026-11-26"]) != 0


def test_cli_default_skips_a_bad_row_and_strict_fails(tmp_path, capsys):
    rows = EXCERPT.read_text().splitlines(keepends=True)
    bad = tmp_path / "bad.csv"
    bad.write_text("".join(rows[:1] + [rows[1].replace("001GPB6A9XPE8XJICC14", "4469000001BG7ASKSB18", 1)] + rows[2:]))
    out, summary = tmp_path / "o.jsonl", tmp_path / "summary.jsonl"
    args = ["gleif-l2", str(bad), "--out", str(out), "--source-url", "https://example.org/x", "--retrieved-at", "2026-11-26"]
    assert main(args + ["--summary", str(summary)]) == 0
    err = capsys.readouterr().err
    assert "skipped 1 rows: invalid LEI" in err and "summary: 9 rows read, 5 records written, 4 rows skipped" in err
    assert json.loads(summary.read_text()) == {"records_written": 5, "rows_read": 9, "rows_skipped": 4,
                                               "skipped_by_reason": {"invalid LEI": 1, "status INACTIVE": 2, "status NULL": 1}}
    assert len(out.read_text().splitlines()) == 5
    out.unlink()
    assert main(args + ["--strict"]) == 2
    err = capsys.readouterr().err
    assert "csv record 2" in err and "4469000001BG7ASKSB18" not in err and not out.exists()
