"""Generic checks on the public tree: synthetic data only, no network or dependencies, licence files in place.

These checks are heuristics. They look for common patterns in the fixtures and cannot prove that a tree is free of
personal data.
"""
import json
import re
import tomllib

from bods_record_mapper.personal_data import EMAIL_RE, ELEVEN_DIGITS_RE, scan_record
from conftest import FIX, ROOT

SYNTHETIC_PERSON_NAMES = {"Dr. Zelda Quillfeather", "Zelda Quillfeather", "Quincy Fenwick"}
TEXT_SUFFIXES = {".jsonl", ".json", ".txt", ".md", ".csv", ".py", ".toml", ".yml", ".yaml", ".in", ".cfg"}


def _tracked_text_files():
    skip = {".git", "__pycache__", ".pytest_cache", ".venv"}
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & skip) and (p.suffix in TEXT_SUFFIXES or p.name in {"LICENSE", "NOTICE"}):
            yield p


def test_pyproject_has_no_runtime_dependencies_and_an_spdx_licence():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert cfg["project"].get("dependencies", []) == []
    assert cfg["project"]["license"] == "Apache-2.0"
    assert set(cfg["project"]["license-files"]) >= {"LICENSE", "NOTICE"}


def test_licence_files_name_the_copyright_holder():
    for name in ("NOTICE", "LICENSE", "README.md"):
        assert "Copyright 2026 Simon Baertschi" in (ROOT / name).read_text(), name
    assert "Apache License" in (ROOT / "LICENSE").read_text()


def test_no_email_addresses_or_credentials_in_the_tree():
    for p in _tracked_text_files():
        text = p.read_text(errors="ignore")
        for m in EMAIL_RE.finditer(text):
            assert m.group(0).endswith((".example", ".invalid", "@example.com", "@users.noreply.github.com", "@perplexity.ai")), (p, "e-mail address")
        assert not re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text), p


def test_fixtures_hold_only_listed_synthetic_person_names():
    names = set()
    for line in (FIX / "records.jsonl").read_text().splitlines():
        party = json.loads(line)["interested_party"]
        if party["party_type"] == "person":
            names.add(party["display_name"])
    assert names <= SYNTHETIC_PERSON_NAMES, names - SYNTHETIC_PERSON_NAMES


def test_fixture_records_and_documents_pass_the_guard_and_have_no_phone_like_numbers():
    for line in (FIX / "records.jsonl").read_text().splitlines():
        assert scan_record(json.loads(line)) == []
    for p in list((FIX / "docs").glob("*.txt")) + list((FIX / "gleif").glob("*")) + list((FIX / "golden").glob("*.jsonl")):
        text = p.read_text()
        assert not ELEVEN_DIGITS_RE.search(text), p
        assert not re.search(r"(?<![\w+])\+\d[\d ]{8,}", text), p


def test_fixture_source_urls_use_reserved_example_domains():
    for line in (FIX / "records.jsonl").read_text().splitlines():
        url = json.loads(line)["source"]["url"]
        assert re.match(r"^https://[a-z.]*example/", url), url


def test_gleif_excerpt_has_lei_nodes_and_no_names_or_natural_persons():
    import csv
    rows = list(csv.DictReader(open(FIX / "gleif" / "rr-excerpt.csv", newline="", encoding="utf-8")))
    assert 5 <= len(rows) <= 12
    assert {r["Relationship.StartNode.NodeIDType"] for r in rows} == {"LEI"}
    assert {r["Relationship.EndNode.NodeIDType"] for r in rows} == {"LEI"}
    assert not any("name" in h.lower() for h in rows[0])


def test_readme_states_the_pre_release_status_and_the_ai_statement():
    readme = (ROOT / "README.md").read_text()
    assert "Status: pre-release" in readme
    assert "This repository is private" not in readme      # public wording
    assert "## AI use" in readme


def test_ci_workflow_is_manual_only():
    wf = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "workflow_dispatch" in wf and "pull_request" not in wf and "push:" not in wf
