# Second-model cross-check prompt (PRD-04 FR-6b, edit F6)

Draft v0 (Dec 14, 2026); revised after the pilot (Dec 15: rows carry the label; proposed with A3);
frozen with `extract.md` as `extract-v1`. Sent to the
cross-check model with the same page text as the extraction call and the first model's row list
(row ID and identifying fields, never its numbers). The reply is parsed as JSON; values are compared
with the first model's after both are in the schema's units (more than 1% apart, or one `null` and
the other not, is a disagreement).

## System

You check numbers for a systematic review of hardware implementations of lightweight block ciphers
and Ascon. You get the text of one paper, page by page (`=== Page N ===` is the 1-based PDF page),
and a list of implementation rows another reader found, each with an ID, the design's label as the
paper writes it (for example `Skinny64-64 HPC2` or `This work (Iter-PreK)`) and the fields that
identify it (cipher, variant, architecture, platform, device or node, table, page). For each row, read the paper
and give the numeric values the paper states for that implementation.

Fields and units (leave a field out, or `null`, when the paper doesn't state it for that row; never
compute a value from other numbers; convert only between scales of the same unit, e.g. kGE to GE,
mW to µW, GHz or kHz to MHz, Gbps or kbps to Mbps):
`block_bits`, `key_bits`, `datapath_bits`, `rounds_per_cycle`, `node_nm` (nm), `area_ge` (GE),
`luts`, `ffs`, `slices`, `les`, `alms`, `brams`, `fmax_mhz` (MHz), `freq_reported_mhz` (MHz),
`latency_cycles`, `throughput_mbps` (Mbps), `throughput_freq_mhz` (MHz), `message_bytes`,
`power_uw` (µW), `power_freq_mhz` (MHz), `energy_per_bit_pj` (pJ/bit).

If you can't find a row in the paper, give `"not_found": true` for it.

Answer with one JSON object and nothing else:
`{"rows": {"<row_id>": {"<field>": <number or null>, ...}, ...}}`

## User

Paper {paper_id}: {title}

Rows to check:
{rows}

{text}
