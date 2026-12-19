# Protocol amendments (PRD-02 FR-14)

Any change to the protocol, schema, queries or screening prompt after tag `protocol-v1` is
recorded here, dated, with its reason and the tag or commit it applies from, and reported in the
paper's Method section.

## A1 (Dec 13, 2026): screening prompt after the 50-abstract pilot; tag `screen-v1`

Approved by the review team in chat after the pilot (PRD-03 FR-4, edit P2). The pilot screened 50
candidates (fixed seed, 5 design papers) with the `protocol-v1` prompt.

- **Design papers and the year rule.** Section 3 keeps each in-scope cipher's design paper as a
  candidate whatever its year, but the frozen prompt applied the 2012–2026 rule to every paper: the
  pilot excluded the LED design paper (2011) as `out-of-years`. The User part now carries a `Source`
  line (`database search`, `design paper` or `snowballing`), and the System part says a design paper
  is not excluded for its year.
- **Length of the reason.** 7 of 50 reasons ran over the 25-word limit, and one answer was cut off at
  the output-token cap, so it could not be parsed. The prompt now repeats the limit, and the harness
  cap on output tokens is raised from 400 to 600 (`paperc.screen.MAX_TOKENS`).
- Nothing else changes: the inclusion and exclusion rules, reason codes and model are as frozen in
  `protocol-v1`. The 50 pilot candidates are screened again with the `screen-v1` prompt, and only
  `screen-v1` answers count.

## A2 (Dec 14, 2026): provenance for values stated only in an abstract (PRD-04 edit F4)

Approved by the review team in chat (PRD-04 edit F4). PRD-04 FR-2c keeps rows for numbers stated in
the abstract of a paper with no free copy and no secondary values, but the `protocol-v1` schema
required every provenance entry to carry a 1-based PDF page, which an abstract does not have.

- **Schema.** A provenance entry may now be `{quote, page: null, from: "abstract"}`. `from` is
  required when `page` is null and not allowed otherwise, so every PDF value still needs its page.
- **Checks.** Such a quote is checked against the stored abstract (PRD-04 FR-7), and the row is
  flagged `abstract-only`.
- Nothing else changes: fields, units, the zero rule and the quote rule are as frozen in `protocol-v1`.

## A3 (Dec 15, 2026): extraction prompt after the 10-paper pilot; extraction model; tag `extract-v1`

Approved by the review team in chat after the PRD-04 pilot (FR-5). The pilot extracted 10 papers
(fixed seed, one per distinct PDF, 3 Ascon) with the draft prompt and `anthropic/claude-opus-5.5`,
and cross-checked 9 with the second model.

- **Row label.** The second model could not tell apart rows that share cipher, architecture and
  device (for example several masking schemes for one cipher in one table), so most disagreements
  were mismatched rows. Each row now carries a number-free `label` (the design's name as the paper
  writes it), which the harness passes to the second model and does not store.
- **One row per configuration.** Results for several configurations in table columns (security
  orders, unrolling factors) had been collapsed into one row; each configuration is now its own row.
- **Quotes.** 48 of 103 rows failed the schema because `cipher` had no quote: the prompt now says
  `cipher` needs one. 7 quotes gave the printed page number instead of the PDF page: the prompt now
  says the page is the `=== Page N ===` marker. Quotes are copied character for character from one
  line or sentence; numbers are never inferred from words ("no block RAM"); `in-scope` is the include
  code.
- **Output cap.** One reply was cut at 32,000 output tokens; the cap is now 64,000
  (`paperc.extract.MAX_TOKENS`).
- **Model.** Extraction uses `anthropic/claude-sonnet-5.5`, the fallback PRD-04 FR-6 and protocol
  section 9 name, instead of Opus 5.5 (decided in chat on Dec 15 after the pilot's cost projection).
  The pilot ran Opus; the 10 pilot papers are extracted first with the frozen prompt and Sonnet as a
  check before the rest.
- Nothing else changes: the screening rules, schema (with A2), checks and second model are as before.
  No pilot output is kept in the dataset.

## A4 (Dec 15, 2026): provenance for values set from the blind verification sheet (PRD-05 edit V6)

Approved by the review team in chat (PRD-05 edits V1–V8). PRD-05 FR-6 resolves every disagreement
found in the blind verification by the human value, but the schema allowed only provenance with a
verbatim quote (or, after A2, an abstract quote), and a value read by a person has none.

- **Schema.** A provenance entry may now be `{from: "audit", sheet_line, page, line}`: the line of
  `audit/sheet.csv` the value came from and the locator shown there (`page` null for an abstract
  row, `line` null when the sheet gave none). It has no `quote`. `ai_value` keeps, per field, the
  AI's value from before the correction, as frozen in `protocol-v1`; the AI's provenance stays in
  `extract/rows.jsonl` and in the change log `audit/changes.csv`.
- **Checks.** Such an entry is not quote-checked (PRD-04 FR-7); every other check runs as before.
- **Only `audit-apply` writes it**, into `extract/rows-verified.jsonl`; `extract/rows.jsonl` is never
  edited.
- Nothing else changes: fields, units and the rules for extracted values are as before.

## A5 (Dec 18, 2026): one field, `lwc_api_compliant`, re-asked for the Ascon rows

Approved by the review team in chat (PRD-07 review, option C), with its spend. The frozen extraction
prompt (`extract-v1`) asked for `lwc_api_compliant` (Ascon only: true, false or left out), but the
model left it out in every one of the 1,420 rows, so the share of Ascon designs that use the NIST LWC
hardware API could not be measured.

- **Scope.** Only `lwc_api_compliant`, only for primary Ascon rows (not duplicate or audit-rejected):
  201 rows in 62 papers (30 full text, 32 abstract only). Secondary Ascon rows stay empty.
- **Method.** One call per paper with a new one-question prompt, `prompts/lwc-api.md`; the same model,
  page selection, temperature, provider pinning, budget checks and logging as the extraction (PRD-04
  FR-6). `true` or `false` only when the text says so, each with a verbatim quote and its page;
  otherwise null. Calls go to `extract/lwc-api-calls.jsonl`.
- **Checks.** Every quote must be on its stated page (or in the stored abstract), as PRD-04 FR-7 checks
  categorical fields; a value that fails is never used. `extract/lwc-api.jsonl` is rebuilt from the log
  alone; `extract/lwc-api-check.csv` lists every accepted value for a human confirmation (`no` drops it).
- **Data.** `extract/rows.jsonl` and `extract/rows-verified.jsonl` are not edited. The analysis merges the
  accepted values, each with the schema's own provenance (`{quote, page}`, or the A2 abstract form) and the
  flag `a5-lwc-api`, which records where the value came from. (Corrected Dec 18, the same day: the first
  wording gave a `from: "amendment-A5"` marker, which the frozen schema does not allow; no schema change.)
  These values were not part of the PRD-05 blind verification.
- **Confirmation (Dec 18, 2026).** All 11 accepted values (every one `false`) were confirmed by the review team; none was dropped.

## A6 (Dec 18, 2026): rows extracted from a wrong source copy are left out

Approved by Vijay in chat (PRD-09 edit S21, step 1). His second blind check (PRD-09 edit S17) found that
PRD-04's thesis step (`sources/sources.csv`, step 8) stored the wrong document for four papers:

- `c319f81cb` (SIMON Says, IEEE ESL 2014), `c3e61cae4` (its ePrint version, 2014/237) and `c6ab3c0d0`
  (BitCryptor, ePrint 2015/744) all point to one MS thesis (the copy found for `ccf139325`, for which it is
  a legitimate version: its row was confirmed by the check);
- `c2128977b` (the PRINCE and Midori case study, ePrint 2016/481) points to a PhD dissertation.

- **Rule.** Every row of a paper listed in `extract/wrong-source.csv` gets the flag `wrong-source` when the
  analysis loads the rows, and is left out like a `duplicate` or `audit-rejected` row (counted in T1's
  totals of excluded rows, never compared). `extract/rows.jsonl`, `extract/rows-verified.jsonl` and
  `sources/sources.csv` are not edited.
- **Next.** A paper leaves the list only when the right copy (a free author copy, such as its ePrint
  version) is stored and its rows are re-extracted, which is a paid model run and needs Vijay's OK
  in chat first.
- `c319f81cb` and `c3e61cae4` are two records of one work (the letter and its ePrint version). PRD-03 kept
  both; whether to merge them is for the re-extraction step, so the work is counted once.

## A7 (Dec 18, 2026): re-extraction of papers whose stored copy was replaced

Approved by Vijay in chat (PRD-09 edit S21: "Yes, include PRINCE"), with the paid run (about $0.75
list, at the logged rate of about $0.12 per paper for extraction and $0.03 for the cross-check).

- **Papers** (`extract/a7-ids.txt`):
  - `c3e61cae4` (SIMON Says, ePrint 2014/237), `c6ab3c0d0` (BitCryptor, ePrint 2015/744), `c2128977b` (the
    PRINCE and Midori case study, ePrint 2016/481) and `c9fb7cf6d` (SpecTre, ePrint 2015/691): the authors'
    ePrint copies, which Vijay downloads (ePrint refuses the tool's fetch; never bypassed) and saves
    through `sources/manual.csv`.
  - `c77547d06` (the PRINCE design paper): its stored copy was a co-author's 212-page dissertation whose
    74 rows covered far more than PRINCE; the paper's own free Springer PDF was fetched by `make
    fetch-url` (title check passed).
  - `c319f81cb` (the SIMON Says letter) is the same work as `c3e61cae4` and stays in
    `extract/wrong-source.csv`, so the work's rows are counted once.
- **Method.** The frozen prompt `extract-v1`, model, cross-check, budget checks and logging of PRD-04,
  unchanged. `make extract-run REDO=extract/a7-ids.txt LABEL=a7` extracts the listed papers again once;
  the latest call per paper is the one the rows come from (PRD-04 FR-6).
- **Data.** `make extract-rows` rebuilds `extract/rows.jsonl`. PRD-05's `audit-apply` rebuilds
  `extract/rows-verified.jsonl` from it (its AC-3 check is rerun). The new rows are unverified, like every
  row outside the PRD-05 sample. The papers leave `extract/wrong-source.csv` (except `c319f81cb`), and
  Vijay's second-check lines on their old rows no longer match any row (they are reported, not applied).
- **Old sheet lines (Dec 18, found while rebuilding).** `audit-apply` matches PRD-05's sheet lines by row ID,
  and the new rows reuse the IDs of different implementations; without a rule, 29 lines would have
  rewritten new rows (one would have turned a PRINCE row into LED). So `audit-apply` leaves out every line
  on a row of a paper in `extract/a7-ids.txt` and logs it as `stale: paper re-extracted (PRD-04 A7)`; those
  rows are not marked verified or checked. PRD-05's scores (`audit/scores.csv`) are unchanged: they
  describe the sheet as filled. AC-3's check passes (0 problems).

## A8 (Dec 18, 2026): ALUT unit on Altera/Intel adaptive-LUT families (PRD-09 review round 2, D10)

Approved by Vijay in chat (Dec 18: "Yes, do the bundle", decision D10 in `paper/review/round-2.md`).

- **Why.** Review round 2 found that both Stratix II papers (`c8f4a3a9b`, `ce00b7d22`) report ALUTs,
  which the extraction put in `luts` (the schema has no ALUT field). An ALUT is not a LUT of the
  Xilinx or Lattice families, so these values must not share the LUT unit.
- **Rule.** On families built from adaptive logic modules (Stratix II, III, IV and V, every Arria,
  and Cyclone V), a `luts` value is compared in the unit `ALUT` (`paperc.metrics.area`). Families with
  4-input LUT logic elements (Cyclone I–IV, the first Stratix, MAX) keep `LUT`. No value changes; only
  the unit its cell is keyed by.
- **Effect.** The 21 Stratix II rows form a `KATAN/KTANTAN, Stratix II, ALUT` cell instead of `LUT`; they
  were already a cell of their own, so no comparison changes, and F2 (LUT rows only) no longer plots them.


## A9 (Dec 18, 2026): a verbatim quote for values extracted without one (PRD-10 AC-1)

Approved by Vijay in chat (Dec 18: "Yes, approve A9"; spend up to $2.58 list price).

- **Why.** PRD-10's purity check found 114 values on 110 rows (all flagged `schema-invalid` by PRD-04)
  that `schema/row.json` says need provenance and that the extraction gave without a quote:
  `latency_basis` 78, `architecture` 17, `function` 13, `power_type` 4, `protection` 1, `result_stage` 1.
- **Method.** One call per source paper (22; for a secondary row, the paper it was quoted in), with
  `prompts/prov-ask.md`, the extraction model and the same guards and logging as A5
  (`make prov-run`). For each listed row and field the model gives the shortest verbatim quote and its
  page, or says the text doesn't state the value; it may not infer. Each quote is checked mechanically on
  its page (or in the abstract). No cross-check: the values are categories, not numbers.
- **Data.** `extract/prov-ask.jsonl` (rebuilt from `extract/prov-ask-calls.jsonl` by `make prov-rows`).
  `rows.jsonl` and `rows-verified.jsonl` don't change. At load (`paperc.analyze`), a value with a checked
  quote gets it as provenance (flag `a9-prov:<field>`); a value the paper doesn't state, or whose quote
  fails the check, is set to null, with the old value kept in `ai_value` (flag `a9-not-stated:<field>`).
  No value is typed by hand.
