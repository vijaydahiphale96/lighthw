<!-- PRD-10 FR-5. Thank you for adding results. See CONTRIBUTING.md. -->

## Paper

- DOI:
- Title:
- Where you read the values (published version, preprint or thesis, with a link if it is free to read):

## Rows

- Folder: `contrib/<slug>/` with `paper.json` and `rows.jsonl`
- Number of rows:

## Checklist

- [ ] Every filled value has a verbatim `quote` from the paper and the `page` it is on.
- [ ] Numbers are in the schema's units (GE, LUTs, MHz, Mbps, µW, pJ/bit, nm); the quote shows the unit when it differs.
- [ ] `source` is `contributed`, `paper_id` is the folder name, and row IDs are `<slug>-r01`, `<slug>-r02`, ...
- [ ] `python -m paperc.contrib check` passes locally (CI runs the same command).
- [ ] I am an author of this paper: yes / no (either is fine; it only helps the review).
