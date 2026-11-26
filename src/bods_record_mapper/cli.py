"""Command line: map, check, regen."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import io as rio
from .errors import MapperError
from .mapper import map_records
from .personal_data import NAME_POLICIES


def _map(args) -> int:
    records = list(rio.read_jsonl(args.input))
    publisher = {"name": args.publisher_name} if args.publisher_name else None
    if publisher and args.publisher_url:
        publisher["url"] = args.publisher_url
    salt = args.id_salt
    if args.id_salt_env:
        salt = os.environ.get(args.id_salt_env)
        if not salt:
            raise MapperError("environment variable %s is not set or empty" % args.id_salt_env)
    res = map_records(records, as_of=args.as_of, publisher=publisher, name_policy=args.name_policy, id_salt=salt)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rio.write_jsonl(out / "statements.jsonl", res.statements)
    rio.write_jsonl(out / "provenance.jsonl", res.provenance)
    print("%d records -> %d statements, %d provenance rows" % (len(records), len(res.statements), len(res.provenance)))
    if salt is None:
        print("note: random per-run salt used for person ids; person ids will differ on the next run. "
              "Pass --id-salt-env NAME for reproducible ids.", file=sys.stderr)
    return 0


def _gleif(args) -> int:
    import hashlib
    from . import __version__, gleif_l2
    from .canonical import jsonl
    sha = args.document_sha256
    if not sha:
        h = hashlib.sha256()
        with open(args.input, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
    rows = gleif_l2.read_rows(args.input)
    if args.limit:
        import itertools
        rows = itertools.islice(rows, args.limit)
    res = gleif_l2.l2_records(rows, document_sha256=sha, source_url=args.source_url, retrieved_at=args.retrieved_at,
                              extractor_version=__version__, include_inactive=args.include_inactive, strict=args.strict)
    Path(args.out).write_bytes(jsonl(res.records))
    summary = res.summary()
    if args.summary:
        Path(args.summary).write_bytes(jsonl([summary]))
    print("%d of %d rows written as records" % (summary["records_written"], summary["rows_read"]))
    for reason in sorted(res.skipped):
        print("skipped %d rows: %s" % (res.skipped[reason], reason), file=sys.stderr)
    if res.skipped:
        print("summary: %d rows read, %d records written, %d rows skipped" % (
            summary["rows_read"], summary["records_written"], summary["rows_skipped"]), file=sys.stderr)
    return 0


def _check(args) -> int:
    from . import validate as v
    import json
    bad = 0
    stmts = [json.loads(l) for l in Path(args.statements).read_text(encoding="utf-8").splitlines() if l.strip()]
    for e in v.validate_bods(stmts):
        print("statements: " + e)
        bad += 1
    ids = {s["statementId"] for s in stmts}
    rel_ids = {s["statementId"] for s in stmts if s["recordType"] == "relationship"}
    seen = set()
    if args.provenance:
        for n, line in enumerate(Path(args.provenance).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            for e in v.validate_provenance_row(row):
                print("provenance line %d: %s" % (n, e))
                bad += 1
            if row.get("statement_id") not in ids:
                print("provenance line %d: statement_id not found in statements" % n)
                bad += 1
            seen.add(row.get("statement_id"))
        for missing in sorted(rel_ids - seen):
            print("relationship statement without provenance row: " + missing)
            bad += 1
    print("OK" if not bad else "%d problem(s)" % bad)
    return 1 if bad else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bods-record-mapper")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map", help="map ownership records (JSONL) to BODS 0.4 statements")
    m.add_argument("input")
    m.add_argument("--out", required=True)
    m.add_argument("--as-of", required=True, help="YYYY-MM-DD")
    m.add_argument("--name-policy", choices=NAME_POLICIES, default="mask")
    m.add_argument("--publisher-name")
    m.add_argument("--publisher-url")
    m.add_argument("--id-salt", default=None, help="salt for person ids (visible in the process list; prefer --id-salt-env)")
    m.add_argument("--id-salt-env", help="name of an environment variable holding the salt for person ids")
    m.set_defaults(fn=_map)
    g = sub.add_parser("gleif-l2", help="convert a GLEIF Level 2 relationship Golden Copy CSV (or zip) to ownership records")
    g.add_argument("input")
    g.add_argument("--out", required=True, help="output records.jsonl")
    g.add_argument("--source-url", required=True, help="https URL the file was downloaded from")
    g.add_argument("--retrieved-at", required=True, help="YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
    g.add_argument("--document-sha256", help="SHA-256 of the downloaded file; computed from INPUT if omitted")
    g.add_argument("--include-inactive", action="store_true")
    g.add_argument("--strict", action="store_true", help="fail on the first row with an invalid LEI, unknown relationship type or non-LEI node instead of skipping and counting it")
    g.add_argument("--summary", help="also write the counts (rows read, records written, skipped by reason) to this JSON file")
    g.add_argument("--limit", type=int, help="only the first N rows")
    g.set_defaults(fn=_gleif)
    c = sub.add_parser("check", help="validate statements (and optionally the provenance sidecar)")
    c.add_argument("statements")
    c.add_argument("--provenance")
    c.set_defaults(fn=_check)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except MapperError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
