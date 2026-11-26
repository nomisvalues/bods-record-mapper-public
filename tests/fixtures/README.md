# Test fixtures

Everything here is invented, except `gleif/`, which is a verbatim CC0 excerpt of public legal-entity (LEI) relationship data with no names and no natural persons; see `gleif/README.md`. No other file describes a real company, person, identifier or document.

- `records.jsonl`: neutral ownership records. Scheme `XX-REG` and values `XX-0001` and similar do not exist. URLs use `registry.example`, which is reserved and never resolves. Person names are fictional and used only to test name policies.
- `docs/*.txt`: short invented documents. The `document_sha256` of each record is the SHA-256 of the matching file, so the hashes are reproducible with `sha256sum`.
- `golden/`: expected output, generated with the fixed synthetic salt `synthetic-golden-salt-0001` (never use a salt like this for real data). `gleif.*` goldens come from the GLEIF excerpt. Goldens change only on purpose, with `python scripts/regen_goldens.py` and a review of the diff.
