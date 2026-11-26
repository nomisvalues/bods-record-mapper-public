# bods-record-mapper

Turn neutral, source-attributed ownership records into [BODS 0.4](https://standard.openownership.org/en/0.4.0/) entity, person and relationship statements, plus a provenance sidecar that records where each claim came from.

Status: pre-release (0.1.0.dev0). The interfaces and output details may change before a 1.0 release.

## What it does

- Maps one input record (one interested party, one subject entity, one source document) to BODS 0.4 statements.
- Gives entities and persons deterministic UUIDv5 record ids (person ids are salted, see below).
- Supports person, entity and unspecified interested parties (all seven BODS reasons), exact and banded shares, several interests per record, and start and end dates.
- Writes byte-stable output: sorted keys, no floats, NFC strings, one JSON object per line. The same records always give the same bytes, in any input order.
- Writes `provenance.jsonl` (schema `registry-provenance.v1`): statement id, source system, source URL, SHA-256 of the original document, retrieval time, extractor id and version, and an optional page or locator. BODS 0.4 `source` has no slot for the hash, extractor or location, so these live in the sidecar and in one annotation per relationship statement.
- Checks every input record against a built-in validator (the rules of `ownership-record.v1`, plus date, range and consistency checks) and raises `MappingError`, never a raw `KeyError`.
- Runs a personal-data guard over every input record before mapping. See "What the guard checks".
- Validates output against the vendored BODS 0.4 JSON Schema (optional, needs `jsonschema`).
- Includes an adapter for GLEIF Level 2 relationship records. See "GLEIF Level 2 adapter".

The library has no runtime dependencies and makes no network calls. It contains no parser for any registry; producing the input records is the caller's job.

## Install and use

```
pip install -e '.[test]'
```

```python
from bods_record_mapper import map_records

result = map_records(records, as_of="2026-02-01", publisher={"name": "Example Publisher"},
                     id_salt=salt_from_your_credential_store)   # omit for a random per-run salt (not reproducible)
result.statements   # list of BODS 0.4 statements, in canonical order
result.provenance   # list of sidecar rows
```

Command line:

```
bods-record-mapper map records.jsonl --out out/ --as-of 2026-02-01 --id-salt-env ID_SALT
bods-record-mapper check out/statements.jsonl --provenance out/provenance.jsonl
```

`check` needs `jsonschema` (`pip install '.[validate]'`) and also fails if a relationship statement has no provenance row.

## Input record

See `src/bods_record_mapper/schema/ownership-record.v1.json`. Numbers in `share` and `nominal` are integers or decimal strings, never floats. `source.type`, `system`, `document_sha256`, `url`, `retrieved_at` and `extractor` are required, because provenance is mandatory. `source.type` is one BODS source type or a list of distinct ones. An optional `source.description` (up to 300 characters) is prepended to the BODS source description.

`record_id` is optional. Without it, the relationship id comes from a content hash of the record. Two different records with the same `record_id` in one batch are an error.

The built-in validator rejects, among other things: unknown interest types, `direct_or_indirect` values other than `direct`, `indirect` and `unknown`, impossible calendar dates, a `retrieved_at` that is not a date or a UTC timestamp, a `document_sha256` that is not 64 lower-case hex characters, shares outside 0 to 100, a minimum above a maximum, an end date before a start date, `exact` combined with a bound, a person with an entity key, and non-`https` source URLs. Errors name the JSON path and never echo the value.

## Person-name policy and person ids

| Policy | Output |
|---|---|
| `mask` (default) | initials only, for example `Z. Q.`; text after the first comma and titles are dropped |
| `omit` | anonymous person statement, no name; the BODS reason is `unknown`, described as "Name withheld by the publisher under its privacy policy" |
| `full` | the name as given; explicit opt-in |

Person ids are salted by default, so an id cannot be used to re-derive or confirm a name:

- If no `id_salt` is passed, the library and the CLI generate a random per-run salt. The result is then not reproducible: person ids, and the statement ids that depend on them, differ on every run. The salt used is returned as `MappingResult.id_salt`; do not log it or store it next to the output, because anyone holding it can test guessed names. The CLI prints a note when it generates one.
- Output is deterministic only when the caller passes an explicit salt (`id_salt=` in Python, `--id-salt-env NAME` or `--id-salt` on the command line, at least 16 characters). Treat the salt like a credential and keep it out of logs: supply it at run time from a credential store, never commit it, and prefer the environment variable, because command-line arguments show up in process lists. Anyone holding the salt can test guessed names against published ids.
- The golden tests use a fixed, synthetic salt on purpose.
- The same name under two different subjects is two persons by design.

## Declaration scoping and holders

A BODS declaration is one subject entity with the statements that describe its ownership. Here, `declarationSubject` is always the `recordId` of the subject entity of the input record. Intermediate entities (entity interested parties) and persons are scoped to their subject: the holder entity id and the person id include the subject's id. The same holder under two subjects therefore appears as two entity statements, and this component does no cross-subject matching. The subject entity itself is one statement per `(scheme, value)`, whatever the number of records.

## Dates and sources on entity and person statements

- `statementDate` of a relationship statement is the record's `statement_date`.
- `statementDate` of an entity or person statement is the latest `statement_date` of the records that contributed to it. It is never `as_of`.
- The BODS `source` of an entity or person statement is the contributing document with the latest `retrieved_at` (ties are broken by the canonical form of the source facts, so the choice does not depend on input order). All contributing documents get a sidecar row.
- `as_of` is only the `publicationDate`, and only when a publisher is given.
- An entity statement has `entityType` `registeredEntity` only when an identifier carries a coded `scheme`; otherwise `legalEntity`.

## What the guard checks

The personal-data guard is a set of heuristics. It reduces the chance that personal data passes through; this is not a guarantee that none does. It refuses a record (`PrivacyError`) when it finds:

- a forbidden key anywhere in the record (birth date, place of birth, national or tax id, passport, residence or home address, street, postcode, e-mail, phone);
- an e-mail address or an international phone number (+ country code) in any string;
- in free-text fields (names, `details`, `document_type`, `system`, `location.locator`, `scheme_name`, extractor id): a national-format phone number, a date of birth (a full date next to a birth marker such as `geb.`, `born` or `DOB`, a birth marker next to a year, or any full date inside a person's name), a street or postal-box address in German, English, French, Italian or Spanish styles, an 11-digit number, a care-of marker;
- in `source.url`: credentials or an e-mail address in the authority, query or fragment keys that name a birth date or a contact detail, and full dates in the query or fragment.

It does not scan registered identifiers, hashes, dates and codes for the free-text patterns, because they legitimately hold long digit strings. It does not detect names, addresses or dates written in other styles, other languages or other scripts. Callers remain responsible for what they feed in.

Caveat: masked or omitted names can still be identifiable through other fields. Source URLs, document hashes, descriptions, the subject's identifiers and the interest details can point to a specific document or person, and `provenance.jsonl` carries all of them. Treat the provenance sidecar as sensitive and review it before publication.

## GLEIF Level 2 adapter

`bods-record-mapper gleif-l2` converts a GLEIF Level 2 relationship record file (Golden Copy, CSV format RR 2.1, plain or zipped) into input records for `map`:

```
bods-record-mapper gleif-l2 rr-golden-copy.csv.zip --out records.jsonl \
    --source-url https://goldencopy.gleif.org/... --retrieved-at 2026-11-26
bods-record-mapper map records.jsonl --out out/ --as-of 2026-11-26 --id-salt-env ID_SALT
```

- Subject: the child (StartNode); interested party: the parent (EndNode). Both are entities identified by LEI (scheme `XI-LEI`). The exception is `IS_FEEDER_TO`, which is inverted: the master fund (EndNode) is the subject and the feeder fund (StartNode) is the interested party.
- The LEI shape and the ISO 17442 check digits are verified.
- Interest type is `otherInfluenceOrControl` for all six relationship types, because Level 2 states accounting consolidation, fund management or branch relationships and no ownership percentage. No share is invented and `beneficialOwnershipOrControl` is not set. `details` names the relationship, for example "Accounting consolidation (GLEIF IS_DIRECTLY_CONSOLIDATED_BY); no ownership percentage is stated", and adds the accounting standard when the file gives one. The labels are: accounting consolidation (directly and ultimate parent), international branch, fund management and sub-fund relationship. For `IS_FEEDER_TO` the details read "Interested party is a feeder fund that invests (almost) exclusively in the subject (GLEIF IS_FEEDER_TO); no ownership percentage is stated".
- `direct_or_indirect` is `direct` for `IS_DIRECTLY_CONSOLIDATED_BY`, `IS_INTERNATIONAL_BRANCH_OF`, `IS_FUND-MANAGED_BY`, `IS_SUBFUND_OF` and `IS_FEEDER_TO`, and `unknown` for `IS_ULTIMATELY_CONSOLIDATED_BY`, because intermediate parents may exist.
- Dates: `start_date` and `end_date` come from the `RELATIONSHIP_PERIOD` entry only (accounting and filing periods are ignored). `statement_date` is the registration's last update date.
- Only `ACTIVE` rows are mapped by default. `--include-inactive` adds `INACTIVE` rows. Rows with status `NULL` are always skipped. Skipped rows are counted on stderr, never dropped silently.
- Rows with an invalid LEI (failed check digits), an unknown relationship type, a non-LEI node type or fewer fields than the header are skipped and counted by default, so one bad row in a large file does not stop the run. The real Golden Copy of 2026-11-26 has one such row. `--strict` fails the run on the first of these rows instead (error message names the csv record number, not the value). A file without the expected columns always fails. `--summary PATH` also writes the counts (rows read, records written, rows skipped by reason) as one JSON line.
- Reporting exceptions (the separate Level 2 exceptions file, where a parent is withheld or is a natural person) are out of scope.
- Source type is `["selfDeclaration", "verified"]`, with the description "GLEIF Level 2 relationship record, reported by the child entity and validated by the LEI issuer": the child entity reports its parent and the LEI issuer validates the report.
- `--document-sha256` defaults to the SHA-256 of the input file.

GLEIF publishes this data under CC0 1.0 ([GLEIF Open Data](https://www.gleif.org/en/about/open-data/), [LEI data terms of use](https://www.gleif.org/en/meta/lei-data-terms-of-use/)). The example URL above is a dated Golden Copy storage link (the test excerpt was retrieved on 2026-11-26) and stops working when GLEIF rotates its files; use the current file from GLEIF. The test excerpt and its origin are described in `tests/fixtures/gleif/README.md`.

## Throughput

Mapping is single-threaded and keeps all records and statements in memory. This project gives no throughput figure: measure on your own hardware and data before planning a large run.

## Scope limits

No entity resolution, no cross-source matching, no ultimate-owner inference and no scoring. Those are out of scope. One input record is one claim by one document.

## Tests

```
nice -n 19 python -m pytest -q
python scripts/regen_goldens.py   # only on purpose; review the diff
```

Tests cover input validation (valid and invalid corpora, built-in and JSON Schema), BODS 0.4 output validation, golden files (byte equality, with a fixed explicit salt), hand-written expected values for shares and unspecified parties, determinism (fresh processes with different hash seeds, shuffled input, duplicate input), salted ids, the personal-data guard (flagged and benign cases), declaration scoping, provenance coverage, the GLEIF adapter, mutation-style checks, the pinned vendored schema and generic repository checks. All fixtures are invented; see `tests/fixtures/README.md`.

## Licence

Apache-2.0. See `LICENSE`. Copyright 2026 Simon Baertschi. The BODS 0.4 schema files in `src/bods_record_mapper/schema/bods-0.4/` are Copyright Open Ownership, Apache-2.0, unmodified and pinned by hash. Upstream names 0.4.0 as a branch, not a tag, so the pin is the commit acdc7fd13db478fb9ed17dbef3e6bf48768cd7ce; see `NOTICE`.

The mapping logic was written from the BODS 0.4 specification and the published GLEIF file layout only. No code from other BODS pipelines was copied.

## AI use

This code, its tests and its documentation were written by AI agents under the direction of the copyright holder. Whether AI-generated code is protected by copyright is unsettled in some jurisdictions. The holder reviews and takes responsibility for what is published.
