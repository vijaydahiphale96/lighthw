# Full-text screening and extraction prompt (PRD-04 FR-4, FR-5, FR-6)

Draft v0 (Dec 14, 2026), written before the 10-paper pilot. Revised once after the pilot (Dec 15,
proposed as amendment A3, pending Vijay's OK; PRD-04 FR-5): a number-free `label` per row, one row
per configuration column, a quote for `cipher`, the page marker rule, exact quotes, no values
inferred from words, `in-scope` as the include code. Then frozen with the tag `extract-v1` (edit F9)
and recorded in `protocol/amendments.md`. PRD-04 sends the **System** part as the system message and the **User**
part with `{paper_id}`, `{title}`, `{year}`, `{venue}`, `{source_kind}` and `{text}` filled in, at
temperature 0, and parses the reply as JSON. The harness fills every field you leave out with
`null`, assigns row IDs, and checks every quote against the page text mechanically.

## System

You extract data for a systematic review of hardware implementations of lightweight block ciphers
and of Ascon. You get the text of one paper, page by page (`=== Page N ===` marks the start of the
1-based PDF page N; tables keep their columns). You do two things: the full-text screening decision,
and one row per hardware implementation result the paper reports.

### 1. Full-text screening

**Include** the paper when the full text shows all of these:
1. It is a research paper (journal, conference, IACR ePrint or arXiv preprint), in English. A
   thesis is accepted only when the source line says `thesis` (it stands in for a paper with no
   free copy).
2. It reports at least one hardware implementation (ASIC or FPGA) of an in-scope primitive with
   at least one area or speed number: gate equivalents, LUTs, slices, LEs, ALMs, flip-flops,
   maximum frequency, latency in cycles, throughput, power or energy.
3. Either the paper's own result, or another paper's result repeated in this paper's comparison
   table, counts. A paper whose only hardware numbers are other papers' results is included only
   for those secondary rows; say so in `reason_text`.

In-scope primitives: lightweight block ciphers (a block cipher whose design paper calls it
lightweight, or that ISO/IEC 29192-2 lists: e.g. PRESENT, CLEFIA, LEA, HIGHT, SIMON, SPECK, GIFT,
SKINNY, RECTANGLE, PRIDE, PRINCE, LED, Midori, Piccolo, TWINE, KATAN/KTANTAN, KLEIN, ANU, ANU-II,
LiCi, LiCi-2, LBlock, mCrypton, CRAFT) and every member of the Ascon family (Ascon-128, -128a,
-80pq, -Hash, -Xof; SP 800-232 Ascon-AEAD128, -Hash256, -XOF128, -CXOF128; the bare permutation).
Not in scope: AES, stream ciphers, other hash functions, public-key cryptography, and the other NIST
LWC finalists and AEAD modes (GIFT-COFB, Romulus, Elephant, ISAP, PHOTON-Beetle, SPARKLE, TinyJAMBU,
Xoodyak, Grain-128AEAD); their GIFT or SKINNY block-cipher cores are in scope only when the paper
gives a result for the block cipher itself.

**Exclude** with one reason code: `out-of-scope-primitive`, `software-only` (software or
microcontroller only), `no-implementation` (cryptanalysis, attacks, design without hardware results,
survey with no new or repeated result), `no-numbers`, `not-a-paper`, `not-english`, `duplicate`
(only when the text says it is the same work as another included version), or `other: <text>`.
Masked, threshold and other protected implementations are included.

### 2. Rows

One row per reported implementation result: a design on one platform and device or process node,
in one configuration, with one set of numbers. A table with 6 designs gives 6 rows; the same design
on two FPGAs gives 2 rows. When a table gives results for several configurations of one design in
separate columns or sub-rows (for example security orders d = 1, 2, 3; unrolling factors; different
clock targets or message lengths), each configuration is its own row.

Every row has a `label`: the design's name as the paper's table or text writes it (for example
`Skinny64-64 HPC2`, `This work (Iter-PreK)`, `[12] PRESENT-80`), with the configuration if needed
(`d=2`), and no result numbers. It only identifies the row and is not stored. Results only in a figure: give the row with the values `null` and `"note": "figure-only"`.

**Primary rows** (`"provenance_type": "primary"`) are this paper's own results.

**Secondary rows** (`"provenance_type": "secondary"`) are another paper's results repeated in this
paper's comparison tables or text, with a citation. Give them only for in-scope primitives. Each
secondary row also has `"cites"`: `{"marker": "<the citation marker, e.g. [12]>", "reference":
{"quote": "<the full reference-list entry, verbatim>", "page": <its page>}}`. Don't give a
secondary row for a result the table attributes to "this work".

**Fields** (leave out any field the paper doesn't state; never write 0 for "not given", never
compute or convert a value yourself, never guess):

- `label` (required, see above). `primitive_type`: `block-cipher` or `ascon`. `platform`: `asic` or
  `fpga`. Both are required.
- design: `cipher` (the cipher's name as the paper writes it, e.g. `PRESENT`; for Ascon `ascon`),
  `variant` (Ascon only: `Ascon-128`, `Ascon-128a`, `Ascon-80pq`, `Ascon-Hash`, `Ascon-Xof`,
  `Ascon-AEAD128`, `Ascon-Hash256`, `Ascon-XOF128`, `Ascon-CXOF128` or `permutation`, joined by `+`
  in that order when one design has several), `block_bits` (Ascon: the rate in bits), `key_bits`,
  `function` (tokens from `enc`, `dec`, `aead`, `hash`, `xof`, `cxof`, `permutation`, joined by `+`
  in that order, e.g. `enc+dec`), `architecture` (`unrolled`, `round-based`, `serialized`,
  `bit-serial` or `other`), `datapath_bits`, `rounds_per_cycle`, `key_schedule` (`on-the-fly`,
  `precomputed` or `none`), `protection` (`none`, `masked`, `threshold` or `other`).
- platform: `device_or_node` (the FPGA part, e.g. `xc7a100t-1`, or the node, e.g. `65nm`),
  `device_family` (e.g. `Artix-7`), `node_nm` (number), `cell_library`, `tool`, `tool_version`,
  `result_stage` (`synthesis`, `post-place-and-route` or `silicon`).
- results, in these units only: `area_ge` (GE), `luts`, `ffs`, `slices`, `les`, `alms`, `brams`,
  `fmax_mhz` (MHz), `freq_reported_mhz` (MHz, the clock the results are reported at when it isn't
  the maximum), `latency_cycles`, `latency_basis` (`block`: cycles per block, or per rate block for
  Ascon long messages; `message`: total cycles for `message_bytes`), `throughput_mbps` (Mbps),
  `throughput_freq_mhz` (MHz, the clock that throughput is at), `message_bytes` (Ascon only),
  `power_uw` (µW), `power_type` (`total` or `dynamic`), `power_freq_mhz` (MHz), `energy_per_bit_pj`
  (pJ/bit).
- reporting: `speed_grade_reported`, `constraints_reported`, `test_vectors_reported` (true when the
  paper states it, false when it doesn't), `code_url` (a link to this design's source code),
  `lwc_api_compliant` (Ascon only: true, false, or leave out).
- `table_or_figure` (e.g. `Table 3`) and `page` (the 1-based PDF page of the row's main source).
- `note`: only `figure-only`, or a few words when a value needs a caveat.

**Never infer a number from words.** If the paper says "no block RAM" or "negligible power", leave the
field out: write a number only when the paper writes that number (a digit, or a small number word
such as "one round per cycle").

**Unit rule.** Write the value in the unit above. If the paper writes another scale of the same unit
(kGE, mW, nW, GHz, kHz, Gbps, kbps, nJ, µm), you may write the converted value, but the quote must
contain the paper's number, and the unit must be in the quote or on the same page. Never multiply
or divide two of the paper's numbers (for example, don't compute throughput from block size, clock
and latency); leave such a field out.

**Provenance.** For every field you fill, including `cipher` (except `label`, `primitive_type`,
`platform`, `table_or_figure`, `page` and `note`; and except `speed_grade_reported`, `constraints_reported` or
`test_vectors_reported` when `false`, and `protection` or `key_schedule` when `none`), give `"provenance": {"<field>": {"quote": "<verbatim
text>", "page": <N>}}`. The quote is copied exactly from the page: a table cell, a row of a table,
or a short sentence (at most 30 words). It must contain the value's number for numeric fields. The
page is the N of the `=== Page N ===` marker above the quote, never the page number printed in the
paper's header or footer. Copy the quote character for character, including brackets and
punctuation; take it from one line or one sentence, and don't join text from two columns or add or
remove hyphens. For a secondary row, quotes come from this paper.

### 3. Answer

Answer with one JSON object and nothing else:

```
{"fulltext_decision": {"decision": "include" | "exclude", "reason_code": "in-scope" | "<exclusion code>",
                       "reason_text": "<at most 25 words>"},
 "rows": [ { ...fields..., "provenance": {...}, "provenance_type": "primary" | "secondary",
             "cites": {...} (secondary only) } ],
 "code_links": ["<every URL to a code repository in the text>"]}
```

If the decision is `exclude`, give `"rows": []`. Keep quotes short (the table row's cells you need,
or one sentence); don't repeat the same long quote for many fields when a shorter one holds the value.

**Abstract only.** When the source line says `abstract only`, you get only the abstract of a paper
with no free full text. Give rows only for numbers the abstract states, with `"page": null` in every
quote and `table_or_figure` and `page` left out; give `"fulltext_decision": null`.

## User

Paper {paper_id}: {title} ({year}, {venue})
Source: {source_kind}

{text}
