# Draft reporting checklist (PRD-02 FR-12)

This is a first draft. PRD-07 FR-5 turns it into the named checklist of about 10 items, with the
share of papers that already report each item (RQ3), and drops items no analysis needed.

Each item is tied to the schema fields (`schema/row.json`) that RQ3 measures. It covers block
ciphers and Ascon; items 13 and 14 apply to Ascon only.

| # | Report … | Why | Schema fields (RQ3) |
|---|---|---|---|
| 1 | The primitive and its parameters: block and key size, or the Ascon variant; the function (encryption, decryption, AEAD, hash, XOF) | Rows are only comparable for the same parameters and function | `cipher`, `variant`, `block_bits`, `key_bits`, `function` |
| 2 | The architecture, datapath width and rounds per cycle | Explains the area/latency trade-off | `architecture`, `datapath_bits`, `rounds_per_cycle` |
| 3 | Key schedule: on the fly, or precomputed and stored (and whether key storage is counted in the area) | Precomputed keys move area out of the core | `key_schedule` |
| 4 | **FPGA:** the full part number with speed grade. **ASIC:** the process node and the cell library | Results are only comparable within a family or node (normalization.md) | `device_or_node`, `device_family`, `node_nm`, `cell_library`, `speed_grade_reported` |
| 5 | The tool and its version, with the synthesis and implementation options that change results | Tool versions and options shift area and fmax | `tool`, `tool_version` |
| 6 | The result stage: synthesis, post-place-and-route, or silicon | Post-synthesis numbers are optimistic | `result_stage` |
| 7 | The timing constraints used (target clock), and whether they were met | fmax depends on the constraint | `constraints_reported` |
| 8 | Area in native units: LUTs, FFs, slices and BRAMs (FPGA), or GE with the NAND2 reference (ASIC); say whether I/O and key storage are included | GE and slices hide what is counted | `area_ge`, `luts`, `ffs`, `slices`, `les`, `alms`, `brams` |
| 9 | The maximum frequency, and the frequency each throughput and power value is reported at | Throughput at 100 kHz and at fmax differ by orders of magnitude | `fmax_mhz`, `throughput_freq_mhz`, `power_freq_mhz` |
| 10 | Latency in cycles per block, and the throughput formula used | Lets readers recompute throughput (normalization.md section 2) | `latency_cycles`, `latency_basis`, `throughput_mbps` |
| 11 | Power: total or dynamic; the clock, voltage, corner or board, and how it was measured or estimated; and energy per bit | Energy is only comparable for the same power type and conditions | `power_uw`, `power_type`, `power_freq_mhz`, `energy_per_bit_pj` |
| 12 | Functional verification against official test vectors (name the source), and a link to the code | Makes the result checkable and reusable | `test_vectors_reported`, `code_url` |
| 13 | Ascon only: the message (and associated-data) length each throughput is reported for, or long-message throughput | Ascon throughput depends on message length | `message_bytes` |
| 14 | Ascon only: whether the design uses the NIST LWC hardware API | The API adds interface area and fixes how throughput is counted | `lwc_api_compliant` |
| 15 | Side-channel protection, if any: the scheme and its order (masked rows are never compared with unprotected ones) | Protected and unprotected designs aren't comparable | `protection` |
