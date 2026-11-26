import json

from conftest import map_records, AS_OF


def test_every_relationship_has_a_sidecar_row_and_every_row_points_to_a_statement(records):
    res = map_records(records, as_of=AS_OF)
    ids = {s["statementId"] for s in res.statements}
    rel_ids = {s["statementId"] for s in res.statements if s["recordType"] == "relationship"}
    rows = {r["statement_id"] for r in res.provenance}
    assert rel_ids <= rows
    assert rows <= ids


def test_sidecar_rows_carry_hash_extractor_and_location(records):
    res = map_records(records, as_of=AS_OF)
    first = [r for r in res.provenance if "location" in r and r["location"].get("page") == 2]
    assert first and first[0]["location"]["locator"] == "table 1"
    for r in res.provenance:
        assert len(r["document_sha256"]) == 64
        assert r["extractor"]["id"] and r["extractor"]["version"]
        assert r["source_url"].startswith("https://")


def test_sidecar_hashes_match_fixture_documents(records):
    import hashlib
    from conftest import FIX
    res = map_records(records, as_of=AS_OF)
    actual = {hashlib.sha256(p.read_bytes()).hexdigest() for p in (FIX / "docs").glob("*.txt")}
    assert {r["document_sha256"] for r in res.provenance} <= actual


def test_relationship_statement_has_bods_source_and_provenance_annotation(records):
    res = map_records(records, as_of=AS_OF, publisher={"name": "Synthetic Publisher"})
    for s in res.statements:
        if s["recordType"] != "relationship":
            continue
        assert s["source"]["type"] and s["source"]["url"] and s["source"]["retrievedAt"]
        assert s["source"]["assertedBy"] == [{"name": "Synthetic Publisher"}]
        anns = [a for a in s["annotations"] if a["description"].startswith("provenance:")]
        assert len(anns) == 1
        row = [r for r in res.provenance if r["statement_id"] == s["statementId"]][0]
        assert row["document_sha256"] in anns[0]["description"]


def test_entity_with_several_documents_gets_several_rows(records):
    res = map_records(records, as_of=AS_OF)
    by_stmt = {}
    for r in res.provenance:
        by_stmt.setdefault(r["statement_id"], []).append(r)
    multi = [s for s in res.statements if s["recordType"] == "entity" and len(by_stmt.get(s["statementId"], [])) >= 2]
    assert multi, "fixtures should contain a subject entity backed by two documents"
    for s in multi:
        rows = by_stmt[s["statementId"]]
        assert len({json.dumps(r, sort_keys=True) for r in rows}) == len(rows)
