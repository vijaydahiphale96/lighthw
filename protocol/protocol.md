# Review protocol: lightweight block-cipher and Ascon hardware (PRD-02)

Paper C, written Dec 13, 2026. This protocol is frozen with the git tag `protocol-v1` before any
search for candidates (PRD-03). Any later change is a dated amendment in
[`amendments.md`](amendments.md), and the paper's Method section reports it. The protocol consists
of this file and the following:

| File | What it holds |
|---|---|
| [`ciphers.yaml`](ciphers.yaml) | The in-scope primitives |
| [`cipher-sources.json`](cipher-sources.json) | The fetched source for each primitive |
| [`design-papers.csv`](design-papers.csv) | The design papers added whatever their year (FR-3c) |
| [`queries.yaml`](queries.yaml) | The search queries |
| [`queries-rendered.yaml`](queries-rendered.yaml) | The queries written out in full per source |
| [`query-counts.json`](query-counts.json) | The AC-3 hit counts |
| [`../prompts/screen.md`](../prompts/screen.md) | The screening prompt |
| [`../schema/row.json`](../schema/row.json) | The extraction schema |
| [`normalization.md`](normalization.md) | Comparison groups, derived metrics and the outlier rule |
| [`checklist-draft.md`](checklist-draft.md) | The draft reporting checklist |
| [`resynth-candidates.md`](resynth-candidates.md) | The re-synthesis candidates |

## 1. Research questions (FR-1)

- **RQ1 (landscape):** Which lightweight block ciphers and Ascon variants, architectures and
  datapath widths have been implemented in hardware from 2012 to 2026, and on which platforms? How
  has the field shifted towards Ascon since NIST selected it (2023) and standardized it
  (SP 800-232, 2025)?
- **RQ2 (normalized comparison):** After normalization, how do the primitives and architectures
  compare in throughput per area and in energy per bit, within each device family or process node?
  Ascon is compared with Ascon only.
- **RQ3 (reproducibility):** What share of papers report what is needed to reproduce a result?
  That means the tool and its version, the device and speed grade, the constraints, whether the
  result is post-synthesis or post-place-and-route, the test vectors and the code.
- **RQ4 (re-synthesis):** When open designs are re-synthesized in one flow, how much do their
  rankings change compared with the published numbers?

## 2. Primitives (FR-2)

**Lightweight block ciphers** are in scope when either of these holds:
- the cipher's design paper calls it lightweight;
- ISO/IEC 29192-2 lists it.

The list is in [`ciphers.yaml`](ciphers.yaml), and [`cipher-sources.json`](cipher-sources.json)
gives the fetched source for each inclusion. Screening also includes any other block cipher that
meets the rule; such a cipher is added to the list by amendment.

**AES is out.** It is not lightweight under the rule (it is in ISO/IEC 18033-3), even when a paper
compares with it.

**Ascon is in, every variant:**
- the CAESAR and NIST LWC round versions: Ascon-128, Ascon-128a, Ascon-80pq, Ascon-Hash,
  Ascon-Hasha, Ascon-Xof and Ascon-Xofa;
- the NIST SP 800-232 versions: Ascon-AEAD128, Ascon-Hash256, Ascon-XOF128 and Ascon-CXOF128;
- the bare Ascon permutation.

The variant goes in `variant`. Ascon is compared with Ascon only.

**Out of scope:**
- the other NIST LWC finalists and AEAD modes: GIFT-COFB, Romulus, Elephant, ISAP, PHOTON-Beetle,
  SPARKLE, TinyJAMBU, Xoodyak and Grain-128AEAD. Their block-cipher components (GIFT, SKINNY) are
  in. The paper cites the finalists through the ACM CSUR 2025 review and the NIST LWC hardware
  benchmarking reports;
- stream ciphers;
- hash functions other than Ascon;
- public-key cryptography.

Every cipher on the list is included under the same rule. The review makes no security claim
about any cipher.

## 3. Eligibility (FR-3, FR-3b, FR-4)

**Included:** a paper that meets all of these:
- it is peer-reviewed, or an IACR ePrint or arXiv preprint;
- it was published from 2012 to 2026, in English;
- it reports at least one ASIC or FPGA implementation of an in-scope primitive, with at least one
  area or speed number.

The NIST LWC hardware benchmarking reports count as papers if they meet this rule. Their Ascon
rows are included like any other.

**Protected implementations (FR-3b):** masked, threshold and other protected implementations are
included. They form a separate, flagged category and are never compared with unprotected ones.

**Excluded:**
- software-only and microcontroller results;
- fault-attack and side-channel-attack papers with no new implementation result;
- duplicate versions of the same work: the most complete is kept, and the others are recorded;
- the confidential copy of a manuscript that a member of the review team reviewed for a journal:
  the reviewer's files, emails and review-system pages. A public version (published, or posted as a
  preprint) is a paper like any other, found only through the logged searches.

**Design papers (FR-3c):** the design paper of each in-scope block cipher is a candidate whatever its
year, as the baseline result, if it otherwise meets the inclusion rule. This covers the pre-2012
papers that introduced PRESENT, CLEFIA, HIGHT, KATAN/KTANTAN, LED, Piccolo, LBlock and mCrypton.
- The list, [`design-papers.csv`](design-papers.csv), comes from fetched metadata.
- These papers are added as candidates with `source: design-paper`, and PRISMA counts them as
  "other sources".
- A design paper the fetch didn't find is looked up again in PRD-03, and reported if it is still
  not found.

## 4. Search (FR-5)

Sources: OpenAlex, arXiv and IACR ePrint. Crossref is used for metadata only.
- Semantic Scholar and DBLP are not used; they refused keyless requests during Paper A.
- The searches cover titles and abstracts, for publication years 2012–2026.

Each query is an AND of OR-groups of terms ([`queries.yaml`](queries.yaml)). There are three kinds:
- **Cipher queries.** One per cipher: (name) AND (cipher OR encryption OR cryptography OR
  cryptographic) AND (FPGA OR ASIC OR hardware OR VLSI OR "gate equivalent"). The middle group is
  needed because cipher names are often ordinary words (PRIDE, GIFT, SIMON).
- **PRESENT and LED as phrases.** These names flood the results even with the middle group
  (PRESENT gave 6,188 OpenAlex hits), so they are searched as phrases: ("PRESENT cipher" OR "PRESENT
  block cipher" OR PRESENT-80 OR PRESENT-128 OR "lightweight PRESENT"), and ("LED cipher" OR "LED
  block cipher" OR LED-64 OR LED-128), each AND the hardware terms.
- **Two generic queries:** "lightweight block cipher", and "lightweight cryptography", each AND the
  hardware terms.
- **The Ascon query:** Ascon AND (FPGA OR ASIC OR hardware OR VLSI OR "gate equivalent" OR
  "hardware API").

How each source runs the queries:
- **OpenAlex:** the boolean query as a `title_and_abstract.search` filter.
- **arXiv:** `ti:` and `abs:` terms with a `submittedDate` range.
- **IACR ePrint:** it has no boolean search. All ePrint metadata is harvested through its OAI-PMH
  endpoint, and the query is applied locally to title and abstract.
- **Crossref** is not searched. It has no boolean search either, and when its relevance-ranked
  results were filtered locally on title and abstract (Dec 13), they gave 13 matches over all 28
  queries. Its ranking returned noise such as "block copolymer".

The local match ignores case and allows a final plural "s"; it treats spaces and hyphens as the
same. Every query and its count are logged; a query that returns 0 is reported as 0.

## 5. Screening (FR-6, FR-6b, FR-6c)

There are two stages: titles and abstracts (PRD-03), then full texts (PRD-04). Each decision is
`include`, `exclude` or `maybe`, and has a reason code:

| Decision | Reason codes |
|---|---|
| include | `in-scope` |
| exclude | `out-of-scope-primitive`, `software-only`, `no-numbers`, `no-implementation`, `not-a-paper`, `out-of-years`, `not-english`, `duplicate`, `other: <text>` |
| maybe | `no-abstract`, `unclear` |

The title-and-abstract prompt is [`../prompts/screen.md`](../prompts/screen.md), and it is part of
this freeze. PRD-03's 50-abstract pilot may revise it once, as a dated amendment. Every `maybe`,
every `include` and a random 10% of `exclude` go to a human reviewer's check (PRD-03 FR-6).

## 6. Extraction schema (FR-7, FR-8)

There is one row per reported implementation, defined by [`../schema/row.json`](../schema/row.json)
(generated from `paperc.schema`).
- Missing values are `null`, never 0 or a guess.
- A value given only in a figure is `null` with `note: figure-only`.
- Every filled value carries a verbatim quote and its 1-based PDF page in `provenance`.
- Secondary rows (a result repeated in another paper's comparison table, PRD-04 FR-2) name the
  original paper (`secondary_of`) and the paper quoted (`quoted_in`).

## 7. Normalization and outliers (FR-9 – FR-11)

These rules are in [`normalization.md`](normalization.md):
- Comparison groups by process-node bucket or FPGA family, with block ciphers and Ascon kept apart
  and protected designs kept apart.
- Throughput per area at fmax, plus bits per cycle per area and energy per bit.
- The outlier rule: log10 throughput per area more than 3 IQRs from the group median (in groups of
  8 or more rows), or a recomputed throughput more than 10% from the reported one. Every outlier
  goes to the PRD-05 audit.

## 8. Reporting checklist and re-synthesis (FR-12, FR-13)

[`checklist-draft.md`](checklist-draft.md) is the first draft of the reporting checklist; PRD-07
finalizes it. [`resynth-candidates.md`](resynth-candidates.md) gives the selection rule and the
seed designs for PRD-06.

## 9. Models

- **Screening (PRD-03):** `anthropic/claude-sonnet-5.5` through OpenRouter, pinned to the Anthropic
  provider, at temperature 0.
- **Extraction (PRD-04):** `anthropic/claude-opus-5.5`, or Sonnet 5.5 if the PRD-04 pilot's cost
  projection doesn't fit the budget.
- **Numeric cross-check (PRD-04):** `deepseek/deepseek-v4-pro`, a model from a different provider.

Every call is logged with the model slug, provider, date, token counts and response.

## 10. Freeze (FR-14)

The protocol, schema, queries and screening prompt are committed and tagged `protocol-v1` after
the review team approves the summary. There is no public registration (OSF would be a public step under
C0); the dated git tag is the record.
