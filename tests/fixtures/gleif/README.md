# GLEIF Level 2 excerpt

`rr-excerpt.csv` holds nine rows copied verbatim, with the original header, from the GLEIF Level 2 relationship record Golden Copy (format RR 2.1, CSV). One row per relationship type, plus inactive and null-status rows to exercise the skip paths.

- Licence: GLEIF states that its data is "provided under a Creative Commons (CC0) license" ([GLEIF Open Data](https://www.gleif.org/en/about/open-data/)) and that data available through its access service "are provided under the CC0 licence" ([LEI Data Terms of Use](https://www.gleif.org/en/meta/lei-data-terms-of-use/)). Both pages were read on 2026-11-26.
- Original file: `20261126-0000-gleif-goldencopy-rr-golden-copy.csv.zip`, retrieved on 2026-11-26 from <https://goldencopy.gleif.org/storage/golden-copy-files/2026/11/26/1305692/20261126-0000-gleif-goldencopy-rr-golden-copy.csv.zip> (the same URL is in `meta.json`). The link is dated and may stop working; GLEIF lists the current files on its Golden Copy page.
- SHA-256 of the original zip: `adf77c9748c27d019871ab5603b7f6fe84515ce0f6b195bc71e65888c26a6736` (24,558,848 bytes). The tests use this hash as `document_sha256`, because the claim comes from that file. The SHA-256 of the excerpt itself is in `meta.json` and is checked by a test.
- Original CSV record numbers of the excerpt rows (record 1 is the header): 2, 3, 11, 12, 233, 2408, 78735, 128119, 216233. The adapter's `location.locator` reports the record number of the file it was given, so for the excerpt it reports 2 to 10, not these.
- Content: LEI pairs and relationship metadata only.
- Reproduce a row: `unzip -p <original zip> | sed -n '<record number>p'`.
