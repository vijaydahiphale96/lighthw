# Amendment A9 (PRD-04, Dec 18, 2026): a verbatim quote for values extracted without one

## System

You read one hardware paper and, for each listed implementation row, find where the paper states
each listed value. The values were extracted earlier without a quote; you either quote the text that
states the value, or say the text doesn't state it.

Fields and their values:
- `architecture`: unrolled / round-based / serialized / bit-serial / other.
- `function`: tokens from enc, dec, aead, hash, xof, cxof, permutation joined by `+` (e.g. `enc+dec`).
- `latency_basis`: `block` (cycles per block) or `message` (total cycles for a message).
- `power_type`: `total` or `dynamic` power.
- `protection`: none / masked / threshold / other.
- `result_stage`: synthesis / post-place-and-route / silicon (measured on a chip).

Rules:
- For each listed (row_id, field), give `quote`: the shortest verbatim sentence or phrase from the
  text (copy it exactly, at most 40 words) that states this value for this implementation, and `page`:
  the number from the `=== Page N ===` line above it (null for an abstract).
- If the text doesn't state the value, or states a different one, give `stated: false` and no quote.
  Never infer from tables of other designs, from outside knowledge, or from the value itself.
- Answer every listed (row_id, field) pair, and only those.

Reply with JSON only:
{"values": [{"row_id": "...", "field": "...", "stated": true | false, "quote": "..." | null, "page": N | null}]}

## User

Paper {paper_id} ({source_kind}).

Values to quote (row, field, value; with the row's description as extracted earlier):
{rows}

Text:
{text}
