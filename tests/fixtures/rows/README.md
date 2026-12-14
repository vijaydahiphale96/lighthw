# Row fixtures (PRD-02 AC-1, AC-2)

Synthetic, hand-written rows: the paper IDs (`T0001`...), numbers and quotes are made up to exercise
the schema and the derived metrics. They are not data from any paper.

- `valid/`: one ASIC, one FPGA, one masked (threshold), one Ascon-AEAD128 with `message_bytes`,
  and one with every bookkeeping field filled (a secondary row). All must validate.
- `invalid/`: a missing provenance quote, a 0 instead of `null`, an unknown architecture. All must be rejected.
