"""The vendored BODS 0.4 schema is pinned to an upstream commit and to per-file SHA-256 values."""
import hashlib

import pytest

from conftest import ROOT

# The upstream project publishes this schema on a branch named "0.4.0" (a branch, not a tag), so the commit is the real pin.
UPSTREAM_REPOSITORY = "https://github.com/openownership/data-standard"
UPSTREAM_COMMIT = "acdc7fd13db478fb9ed17dbef3e6bf48768cd7ce"
VENDORED = {
    "components.json": "975cf36ffff34998081840f29c395c54a18b26323f6db4e46c5cecc3b3a34519",
    "entity-record.json": "f5afab229de99004097ce9b0245c98d9f6671fbadc6e0d37b8ab827f31435515",
    "person-record.json": "01e24344da4a4efaa57e90f013980ead109588e4cb833583322cbc1df3119d71",
    "relationship-record.json": "1a267d4931973a94ecfadb0cdd676f1d7d0478fc525d656b08a64b3839681053",
    "statement.json": "4ee214c96630857cc6332b6a01daf16d4fc52e538a458d61a5ffc4e52b395e73",
    "LICENSE.upstream": "74de3078c6220e693d16f2f69f0a355852ce26076b199533e35c7faa30f93f33",
}
DIR = ROOT / "src" / "bods_record_mapper" / "schema" / "bods-0.4"


@pytest.mark.parametrize("name", sorted(VENDORED))
def test_vendored_file_matches_pinned_hash(name):
    assert hashlib.sha256((DIR / name).read_bytes()).hexdigest() == VENDORED[name]


def test_no_unlisted_files_in_the_vendored_directory():
    assert {p.name for p in DIR.iterdir()} == set(VENDORED)


def test_notice_records_the_commit_and_the_branch_caveat():
    notice = (ROOT / "NOTICE").read_text()
    assert UPSTREAM_COMMIT in notice and UPSTREAM_REPOSITORY in notice
    assert "branch" in notice.lower()


def test_readme_records_the_commit():
    assert UPSTREAM_COMMIT[:7] in (ROOT / "README.md").read_text()
