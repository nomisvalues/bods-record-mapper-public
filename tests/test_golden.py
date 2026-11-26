"""Golden files: byte equality. Goldens change only on purpose (scripts/regen_goldens.py)."""
import pytest

from bods_record_mapper.canonical import jsonl
from bods_record_mapper.personal_data import NAME_POLICIES
from conftest import map_records, SALT, AS_OF, FIX, PUBLISHER


@pytest.mark.parametrize("policy", NAME_POLICIES)
def test_statements_and_provenance_match_goldens(records, policy):
    res = map_records(records, as_of=AS_OF, publisher=PUBLISHER, name_policy=policy)
    assert jsonl(res.statements) == (FIX / "golden" / f"statements.{policy}.jsonl").read_bytes()
    assert jsonl(res.provenance) == (FIX / "golden" / f"provenance.{policy}.jsonl").read_bytes()


def test_goldens_end_with_single_newline_and_have_no_cr():
    for p in (FIX / "golden").glob("*.jsonl"):
        b = p.read_bytes()
        assert b.endswith(b"\n") and not b.endswith(b"\n\n") and b"\r" not in b


def test_cli_output_equals_golden(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_ID_SALT_VAR", SALT)
    from bods_record_mapper.cli import main
    rc = main(["map", str(FIX / "records.jsonl"), "--out", str(tmp_path), "--as-of", AS_OF,
               "--id-salt-env", "TEST_ID_SALT_VAR", "--publisher-name", PUBLISHER["name"], "--publisher-url", PUBLISHER["url"]])
    assert rc == 0
    assert (tmp_path / "statements.jsonl").read_bytes() == (FIX / "golden" / "statements.mask.jsonl").read_bytes()
    assert (tmp_path / "provenance.jsonl").read_bytes() == (FIX / "golden" / "provenance.mask.jsonl").read_bytes()
    assert main(["check", str(tmp_path / "statements.jsonl"), "--provenance", str(tmp_path / "provenance.jsonl")]) == 0
