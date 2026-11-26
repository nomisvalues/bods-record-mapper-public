import ast
import hashlib
import random
import subprocess
import sys

import pytest

from bods_record_mapper.canonical import jsonl
from conftest import map_records, AS_OF, FIX, PUBLISHER, ROOT, SALT

REPLAY = """
import sys, hashlib
sys.path.insert(0, %r)
from bods_record_mapper import io
from bods_record_mapper.canonical import jsonl
from bods_record_mapper.mapper import map_records
r = list(io.read_jsonl(%r))
res = map_records(r, as_of=%r, publisher=%r, id_salt=%r)
sys.stdout.write(hashlib.sha256(jsonl(res.statements) + jsonl(res.provenance)).hexdigest())
"""


def _digest(res):
    return hashlib.sha256(jsonl(res.statements) + jsonl(res.provenance)).hexdigest()


def test_three_fresh_process_replays_are_equal():
    code = REPLAY % (str(ROOT / "src"), str(FIX / "records.jsonl"), AS_OF, PUBLISHER, SALT)
    outs = set()
    for seed in ("0", "1", "random"):  # different hash seeds catch set-ordering leaks
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env={"PYTHONHASHSEED": seed})
        outs.add(p.stdout)
    assert len(outs) == 1


def test_shuffled_input_gives_identical_output(records):
    base = _digest(map_records(records, as_of=AS_OF, publisher=PUBLISHER))
    for seed in range(20):
        shuffled = list(records)
        random.Random(seed).shuffle(shuffled)
        assert _digest(map_records(shuffled, as_of=AS_OF, publisher=PUBLISHER)) == base


def test_duplicate_input_is_idempotent(records):
    once = map_records(records, as_of=AS_OF)
    twice = map_records(list(records) + list(records), as_of=AS_OF)
    assert jsonl(once.statements) == jsonl(twice.statements)
    assert jsonl(once.provenance) == jsonl(twice.provenance)


def test_same_record_same_ids_across_batches(records):
    a = map_records(records[:3], as_of=AS_OF)
    b = map_records(records, as_of=AS_OF)
    ra = {s["recordId"] for s in a.statements if s["recordType"] == "relationship"}
    rb = {s["recordId"] for s in b.statements if s["recordType"] == "relationship"}
    assert ra <= rb


FORBIDDEN_IMPORTS = {"time", "datetime", "random", "os", "sec" + "rets", "socket", "urllib", "http", "requests", "subprocess", "platform"}
FORBIDDEN_CALLS = {"uuid4", "uuid1", "now", "today", "utcnow", "getenv", "environ", "random", "time"}


@pytest.mark.parametrize("module", ["mapper", "ids", "canonical", "personal_data", "provenance", "record_check", "gleif_l2"])
def test_pure_modules_read_no_clock_random_environment_or_network(module):
    tree = ast.parse((ROOT / "src" / "bods_record_mapper" / f"{module}.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not {a.name.split(".")[0] for a in node.names} & FORBIDDEN_IMPORTS, module
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            assert node.module.split(".")[0] not in FORBIDDEN_IMPORTS, module
        if isinstance(node, ast.Attribute):
            assert node.attr not in FORBIDDEN_CALLS, (module, node.attr)
        if isinstance(node, ast.Name):
            assert node.id not in {"uuid4", "uuid1"}, module


def test_library_has_no_network_modules_anywhere():
    for p in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(p.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module.split(".")[0]]
            assert not set(names) & {"socket", "urllib", "http", "requests", "ssl"}, p


def test_canonical_serialisation_rules():
    from decimal import Decimal
    from bods_record_mapper.canonical import dumps
    from bods_record_mapper import CanonicalError
    assert dumps({"b": 1, "a": [Decimal("33.30"), Decimal("100"), Decimal("0.0")]}) == '{"a":[33.3,100,0],"b":1}'
    assert dumps({"k": "e\u0301"}) == dumps({"k": "\u00e9"})
    for bad in (1.5, {1, 2}, float("nan"), {1: "x"}):
        with pytest.raises(CanonicalError):
            dumps(bad)


def test_uuid_namespace_is_pinned():
    from bods_record_mapper.ids import NAMESPACE, sid
    assert str(NAMESPACE) == "b3d7a1c4-0e5f-4b8a-9c21-7d4e6f8a1b35"
    assert sid("record", "XX-REG", "XX-0001") == sid("record", "XX-REG", "XX-0001")
    assert sid("a", "bc") != sid("ab", "c")
