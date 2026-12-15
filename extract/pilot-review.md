# PRD-04 pilot review (10 papers, prompt v0)

Generated from `extract/calls.jsonl` (pilot calls, prompt v0) and checked with `paperc.checks`. Pilot rows are not kept in the dataset (FR-5): the pilot papers are extracted again with the frozen prompt.

Status: `ok` passed every check; `quote-fail` a quote is not on its page or the value is not in its quote; `flagged` a check flag (here mostly `schema-invalid`: the cipher had no quote, and `model-disagreement`). Secondary rows citing a paper not on the included list are pending screening (F5) and not shown.

## c0a12f64c: Uniform Sharing in Multiple Stages: NullFresh for Arbitrary Functions (2026)

Copy: published (tches.iacr.org). Decision: **include** (Masked ASIC synthesis of Prince, Midori-64 and Skinny-64-64 with GE and latency, plus comparison rows; the Keccak and AES results are out of scope.). Tokens in/out: 48560/14095; $0.476. Rows: 9, plus 11 secondary rows pending screening.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | Prince  | round-based | asic | 45nm | 24900 |  |  |  | 72 |  |  | flagged | model-disagreement, schema-invalid |
| r02 | own | Midori-64  | round-based | asic | 45nm | 21500 |  |  |  | 96 |  |  | flagged | model-disagreement, schema-invalid |
| r03 | own | Skinny-64-64  | round-based | asic | 45nm | 18700 |  |  |  | 192 |  |  | flagged | model-disagreement, schema-invalid |
| r04 | sec→c2128977b | Prince  |  | asic |  | 9290 |  |  |  | 40 |  |  | flagged | model-disagreement, schema-invalid, secondary |
| r06 | sec→c7fcf2090 | Prince  |  | asic |  | 11460 |  |  |  | 24 |  |  | flagged | model-disagreement, schema-invalid, secondary |
| r07 | sec→c5138341d | Prince  |  | asic |  | 13690 |  |  |  | 12 |  |  | quote-fail | model-disagreement, qf:area_ge:value-not-in-quote, schema-invalid, secondary |
| r08 | sec→c2128977b | Midori-64  |  | asic |  | 7300 |  |  |  | 32 |  |  | flagged | model-disagreement, schema-invalid, secondary |
| r09 | sec→c7fcf2090 | Midori-64  |  | asic |  | 7560 |  |  |  | 32 |  |  | flagged | model-disagreement, schema-invalid, secondary |
| r14 | sec→cc3b7d3c5 | Skinny-64-64  | serialized | asic |  | 2000 |  |  |  | 704 |  |  | quote-fail | model-disagreement, qf:latency_cycles:value-not-in-quote, schema-invalid, secondary |

## c10ca6250: Custom TTA Operations for Accelerating the Ascon Encryption Algorithm (2024)

Copy: published (dergipark.org.tr). Decision: **include** (Ascon-AEAD128 accelerated with custom TTA operations; ASIP synthesized on an xc7a100t FPGA with LUT, FF, fmax and cycle counts.). Tokens in/out: 15725/3016; $0.123. Rows: 2.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | ascon Ascon-AEAD128 | other | fpga | xc7a100t |  | 3845 |  | 103 | 5722 |  |  | flagged | model-disagreement |
| r02 | own | ascon Ascon-AEAD128 | other | fpga | xc7a100t |  | 5336 |  | 101 | 3035 |  |  | flagged | model-disagreement |

## c1af09d22: Light-Weight Present Block Cipher Model for IoT Security on FPGA (2022)

Copy: published (www.techscience.com). Decision: **include** (Own FPGA implementations of PRESENT-80/128/256 (enc+dec) on Artix-7, Spartan-3, Spartan-6, Virtex-4/5 with LUTs, slices, Fmax, power and throughput.). Tokens in/out: 20540/30076; $0.684. Rows: 32, plus 5 secondary rows pending screening.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | PRESENT  |  | fpga | Artix-7 |  | 435 |  | 410.79 |  | 1644 | 186000 | flagged | model-disagreement, schema-invalid |
| r02 | own | PRESENT  |  | fpga | Artix-7 |  | 437 |  | 410.7 |  | 822 | 187000 | flagged | model-disagreement, schema-invalid |
| r03 | own | PRESENT  |  | fpga | Artix-7 |  | 437 |  | 412.4 |  | 413 | 188000 | flagged | model-disagreement, schema-invalid |
| r04 | own | PRESENT  |  | fpga | Artix-7 |  | 487 |  | 410.79 |  | 1644 | 188000 | flagged | model-disagreement, schema-invalid |
| r05 | own | PRESENT  |  | fpga | Artix-7 |  | 489 |  | 410.79 |  | 822 | 189000 | flagged | model-disagreement, schema-invalid |
| r06 | own | PRESENT  |  | fpga | Artix-7 |  | 489 |  | 412.49 |  | 413 | 190000 | flagged | model-disagreement, schema-invalid |
| r07 | own | PRESENT  |  | fpga | Artix-7 |  | 615 |  | 410.79 |  | 1644 | 190000 | flagged | model-disagreement, schema-invalid |
| r08 | own | PRESENT  |  | fpga | Artix-7 |  | 617 |  | 410.79 |  | 822 | 191000 | flagged | model-disagreement, schema-invalid |
| r09 | own | PRESENT  |  | fpga | Artix-7 |  | 617 |  | 412.4 |  | 413 | 192000 | flagged | model-disagreement, schema-invalid |
| r10 | own | PRESENT  |  | fpga | XC3S50 |  |  | 181 |  |  | 391.54 |  | flagged | schema-invalid |
| r11 | own | PRESENT  |  | fpga | XC3S50 |  |  | 231 |  |  | 391.54 |  | flagged | schema-invalid |
| r12 | own | PRESENT  |  | fpga | XC3S50 |  |  | 284 |  |  | 391.54 |  | flagged | schema-invalid |
| r13 | own | PRESENT  |  | fpga | XC6slx16-3csg324 |  | 266 | 178 | 264.24 | 32 | 528.48 |  | flagged | schema-invalid |
| r14 | own | PRESENT  |  | fpga | XC6slx16-3csg324 |  | 318 | 226 | 264.24 | 32 | 528.48 |  | flagged | schema-invalid |
| r15 | own | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 272 | 183 | 455.76 | 32 | 911.53 |  | flagged | schema-invalid |
| r16 | own | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 324 | 231 | 455.76 | 32 | 911.53 |  | flagged | schema-invalid |
| r17 | own | PRESENT  |  | fpga | xc4vlx25-12ff668 |  | 292 | 179 | 389.98 | 32 | 779.97 |  | flagged | schema-invalid |
| r18 | own | PRESENT  |  | fpga | xc4vlx25-12ff668 |  | 344 | 209 | 389.98 | 32 | 779.97 |  | flagged | schema-invalid |
| r19 | own | PRESENT  |  | fpga | xc5vlx110t-1ff1136 |  | 272 | 183 | 455.76 | 32 | 911.53 |  | flagged | schema-invalid |
| r20 | own | PRESENT  |  | fpga | xc5vlx110t-1ff1136 |  | 324 | 231 | 455.76 | 32 | 911.53 |  | flagged | schema-invalid |
| r21 | own | PRESENT  |  | fpga | xc7a100-1csg324 |  | 266 | 178 | 410.79 | 32 | 821.58 |  | flagged | schema-invalid |
| r22 | sec→cd9648ec0 | LED  |  | fpga | XC3S5000 |  |  | 315 |  |  | 105.34 |  | flagged | schema-invalid, secondary |
| r23 | sec→c3c077e31 | SPECK  |  | fpga | XC3S50 |  |  | 34 |  |  | 2.8 |  | flagged | schema-invalid, secondary |
| r26 | sec→c46ee7a6b | PRESENT  |  | fpga | XC6slx16-3csg324 |  | 229 | 74 | 221.63 | 33 | 429.83 |  | flagged | schema-invalid, secondary |
| r27 | sec→cd9c97840 | PRESENT  |  | fpga | XC6slx16-3csg324 |  | 220 | 61 | 210.66 | 136 | 99.13 |  | flagged | schema-invalid, secondary |
| r28 | sec→cd9c97840 | PRESENT  |  | fpga | XC6slx16-3csg324 |  | 170 | 48 | 257.4 | 133 | 123.86 |  | flagged | schema-invalid, secondary |
| r29 | sec→cd9c97840 | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 190 | 67 | 542.3 | 133 | 260.96 |  | flagged | schema-invalid, secondary |
| r30 | sec→cd9c97840 | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 239 | 73 | 431.78 | 136 | 203.19 |  | flagged | schema-invalid, secondary |
| r31 | sec→c821326c9 | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 216 | 54 | 545.05 | 51 | 683.98 |  | flagged | schema-invalid, secondary |
| r32 | sec→c821326c9 | PRESENT  |  | fpga | xc5vlx50t-3ff1136 |  | 267 | 72 | 433.78 | 63 | 440.66 |  | flagged | schema-invalid, secondary |
| r33 | sec→cd9c97840 | PRESENT  |  | fpga | xc4vlx25-12ff668 |  | 215 | 124 | 375.66 | 133 | 180.77 |  | flagged | schema-invalid, secondary |
| r34 | sec→cd9c97840 | PRESENT  |  | fpga | xc4vlx25-12ff668 |  | 265 | 152 | 364.56 | 136 | 176 |  | flagged | schema-invalid, secondary |

## c1bdc841d: First-Order and Composable Masking with Only 1-Bit of Reusable Fresh Randomness (2026)

Copy: published (cic.iacr.org). Decision: **include** (Masking-scheme paper reporting its own 45nm ASIC synthesis area and latency for masked Skinny64-64, CRAFT, LED-64, Midori-64 and PRESENT.). Tokens in/out: 33250/23890; $0.611. Rows: 25.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | Skinny64-64  | round-based | asic | 45nm | 10309 |  |  |  | 160 |  |  | flagged | model-disagreement |
| r02 | own | Skinny64-64  | round-based | asic | 45nm | 10293 |  |  |  | 96 |  |  | flagged | model-disagreement |
| r03 | own | Skinny64-64  | round-based | asic | 45nm | 8722 |  |  |  | 64 |  |  | flagged | model-disagreement |
| r04 | own | Skinny64-64  | round-based | asic | 45nm | 44294 |  |  |  | 736 |  |  | flagged | model-disagreement |
| r05 | own | Skinny64-64  | round-based | asic | 45nm | 32967 |  |  |  | 1440 |  |  | flagged | model-disagreement |
| r06 | own | CRAFT  | round-based | asic | 45nm | 25361 |  |  |  | 279 |  |  | flagged | model-disagreement |
| r07 | own | CRAFT  | round-based | asic | 45nm | 24980 |  |  |  | 93 |  |  | flagged | model-disagreement |
| r08 | own | CRAFT  | round-based | asic | 45nm | 20642 |  |  |  | 62 |  |  | flagged | model-disagreement |
| r09 | own | CRAFT  | round-based | asic | 45nm | 39821 |  |  |  | 465 |  |  | flagged | model-disagreement |
| r10 | own | CRAFT  | round-based | asic | 45nm | 26196 |  |  |  | 899 |  |  | flagged | model-disagreement |
| r11 | own | LED-64  | round-based | asic | 45nm | 11373 |  |  |  | 160 |  |  | flagged | model-disagreement |
| r12 | own | LED-64  | round-based | asic | 45nm | 11202 |  |  |  | 96 |  |  | flagged | model-disagreement |
| r13 | own | LED-64  | round-based | asic | 45nm | 9631 |  |  |  | 64 |  |  | flagged | model-disagreement |
| r14 | own | LED-64  | round-based | asic | 45nm | 52935 |  |  |  | 1376 |  |  | flagged | model-disagreement |
| r15 | own | LED-64  | round-based | asic | 45nm | 36576 |  |  |  | 2112 |  |  | flagged | model-disagreement |
| r16 | own | Midori-64  | round-based | asic | 45nm | 27734 |  |  |  | 144 |  |  | flagged | model-disagreement |
| r17 | own | Midori-64  | round-based | asic | 45nm | 24738 |  |  |  | 48 |  |  | flagged | model-disagreement |
| r18 | own | Midori-64  | round-based | asic | 45nm | 21312 |  |  |  | 32 |  |  | flagged | model-disagreement |
| r19 | own | Midori-64  | round-based | asic | 45nm | 58293 |  |  |  | 272 |  |  | flagged | model-disagreement |
| r20 | own | Midori-64  | round-based | asic | 45nm | 54505 |  |  |  | 464 |  |  | flagged | model-disagreement |
| r21 | own | PRESENT  | round-based | asic | 45nm | 4473 |  |  |  | 155 |  |  | flagged | model-disagreement |
| r22 | own | PRESENT  | round-based | asic | 45nm | 4464 |  |  |  | 155 |  |  | flagged | model-disagreement |
| r23 | own | PRESENT  | round-based | asic | 45nm | 4354 |  |  |  | 93 |  |  | flagged | model-disagreement |
| r24 | own | PRESENT  | round-based | asic | 45nm | 6368 |  |  |  | 527 |  |  | flagged | model-disagreement |
| r25 | own | PRESENT  | round-based | asic | 45nm | 5922 |  |  |  | 837 |  |  | flagged | model-disagreement |

## c38033a56: Orthros: A Low-Latency PRF (2021)

Copy: published (tosc.iacr.org). Decision: **none: reply cut at the 32k output cap** (). Tokens in/out: 60461/32000; $0.882. Rows: 0.

## c38f3fbd5: Secure Edge-AI Sensing on an FPGA SoC: Lightweight ASCON Authentication of Model Updates and Interface-Bound Inference for Bearing-Fault Detection (2026)

Copy: published (mdpi-res.com). Decision: **include** (Reports an own FPGA (Zynq UltraScale+ XCK26) ASCON-AEAD128 round-based core with LUT, FF and cycle-latency results.). Tokens in/out: 39180/4237; $0.241. Rows: 2.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | ascon Ascon-AEAD128 | round-based | fpga | XCK26 |  | 1413 |  |  | 632 |  |  | quote-fail | model-disagreement, qf:brams:value-not-in-quote |
| r02 | own | ascon Ascon-AEAD128 | round-based | fpga | XCK26 |  | 1556 |  |  |  |  |  | flagged | model-disagreement |

## c5b8814db: Benchmarking Design Trade-offs in FPGA Implementations of SIMON 64/128 Cipher (2025)

Copy: preprint (assets-eu.researchsquare.com). Decision: **include** (Three FPGA implementations of SIMON 64/128 on Artix-7 with slices, LUTs, FFs, Fmax, latency, throughput and power; also repeats prior SIMON FPGA results.). Tokens in/out: 19349/9684; $0.271. Rows: 9.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | SIMON  | round-based | fpga | xc7a35t-1cpg236c |  | 2075 | 909 | 660.1 | 88 | 480.1 | 118000 | quote-fail | model-disagreement, qf:architecture:quote-not-in-text, qf:latency_basis:wrong-page, qf:rounds_per_cycle:value-not-in-quote, qf:throughput_freq_mhz:wrong-page |
| r02 | own | SIMON  | round-based | fpga | xc7a35t-1cpg236c |  | 217 | 76 | 186.6 | 46 | 259.6 | 75000 | quote-fail | model-disagreement, qf:latency_basis:wrong-page, qf:power_type:quote-not-in-text, qf:rounds_per_cycle:value-not-in-quote, qf:throughput_freq_mhz:wrong-page |
| r03 | own | SIMON  | unrolled | fpga | xc7a35t-1cpg236c |  | 2614 | 974 | 533 | 66 | 516.8 | 120000 | quote-fail | model-disagreement, qf:key_schedule:wrong-page, qf:latency_basis:wrong-page, qf:throughput_freq_mhz:wrong-page |
| r04 | sec→c7833409f | SIMON  | round-based | fpga |  |  |  | 148 |  |  | 242.303 |  | flagged | model-disagreement, secondary |
| r05 | sec→c7833409f | SIMON  | unrolled | fpga |  |  |  | 2952 |  |  | 479.3 |  | flagged | model-disagreement, secondary |
| r06 | sec→c65c2f540 | SIMON  |  | fpga |  |  |  | 206 | 224.46 | 44 | 326.49 |  | quote-fail | model-disagreement, qf:reference:quote-not-in-text, secondary |
| r07 | sec→c8d4724f7 | SIMON  | round-based | fpga |  |  |  |  | 248.7 |  |  | 72000 | flagged | model-disagreement, secondary |
| r08 | sec→cb6c6da88 | SIMON  | round-based | fpga |  |  |  |  | 183.55 |  | 245 | 239000 | flagged | model-disagreement, secondary |
| r09 | sec→cb6c6da88 | SIMON  | round-based | fpga |  |  |  |  | 226.5 |  | 302 | 248000 | flagged | model-disagreement, secondary |

## c7553113d: CMOS/STT-MRAM Based Ascon LWC: a Power Efficient Hardware Implementation (2022)

Copy: preprint (hal.science). Decision: **include** (ASIC (28nm FD-SOI) round-based Ascon implementations, CMOS and CMOS/STT-MRAM hybrid, with GE area and power numbers.). Tokens in/out: 12309/3158; $0.112. Rows: 2.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | ascon Ascon-128 | round-based | asic | 28nm | 10152.9 |  |  |  |  |  | 714.8 | flagged | model-disagreement, schema-invalid |
| r02 | own | ascon Ascon-128 | round-based | asic | 28nm | 10715.5 |  |  |  |  |  | 745.9 | flagged | model-disagreement, schema-invalid |

## c8e70fc8f: Secured authentication of radio-frequency identification system using PRESENT block cipher (2023)

Copy: published (ijece.iaescore.com). Decision: **include** (FPGA implementations of PRESENT-80/128/256 with slices, LUTs, Fmax, throughput and power, plus comparison tables of other PRESENT, SIMON, SPECK and LED results.). Tokens in/out: 22064/16812; $0.424. Rows: 17, plus 2 secondary rows pending screening.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | PRESENT  |  | fpga |  |  | 437 |  | 410.7 | 32 | 822 | 187000 | flagged | model-disagreement |
| r02 | own | PRESENT  |  | fpga |  |  | 489 |  | 410.7 | 32 | 822 | 189000 | flagged | model-disagreement |
| r03 | own | PRESENT  |  | fpga |  |  | 617 |  | 410.7 | 32 | 822 | 191000 | flagged | model-disagreement |
| r04 | own | PRESENT  |  | fpga |  |  | 272 | 183 | 455.76 | 32 | 911.53 |  | ok |  |
| r05 | own | PRESENT  |  | fpga |  |  | 324 | 231 | 455.76 | 32 | 911.53 |  | ok |  |
| r06 | own | PRESENT  |  | fpga |  |  |  | 181 |  |  | 391.54 |  | flagged | model-disagreement |
| r07 | own | PRESENT  |  | fpga |  |  |  | 231 |  |  | 391.54 |  | flagged | model-disagreement |
| r08 | own | PRESENT  |  | fpga |  |  |  | 284 |  |  | 391.54 |  | flagged | model-disagreement |
| r09 | sec→cd9c97840 | PRESENT  |  | fpga |  |  | 190 | 67 | 542.3 | 133 | 260.96 |  | ok | secondary |
| r10 | sec→cd9c97840 | PRESENT  |  | fpga |  |  | 239 | 73 | 431.78 | 136 | 203.19 |  | ok | secondary |
| r11 | sec→c0e2570c5 | PRESENT  |  | fpga |  |  | 348 | 126 | 215.42 | 33 | 417.79 |  | ok | secondary |
| r12 | sec→c0e2570c5 | PRESENT  |  | fpga |  |  | 396 | 150 | 212.13 | 33 | 411.41 |  | ok | secondary |
| r13 | sec→c821326c9 | PRESENT  |  | fpga |  |  | 216 | 54 | 545.05 | 51 | 683.98 |  | ok | secondary |
| r14 | sec→c821326c9 | PRESENT  |  | fpga |  |  | 267 | 72 | 433.78 | 63 | 440.66 |  | ok | secondary |
| r15 | sec→cfaab2eea | PRESENT  |  | fpga |  |  | 426 | 213 | 368 | 32 | 736 |  | ok | secondary |
| r18 | sec→cd9648ec0 | LED  |  | fpga |  |  |  | 315 |  |  | 105.34 |  | ok | secondary |
| r19 | sec→c74aef6aa | LED  |  | fpga |  |  |  | 404 |  |  | 478 |  | ok | secondary |

## cd73942e4: Static Leakage in Dual-Rail Precharge Logics (2024)

Copy: published (tches.iacr.org). Decision: **include** (Taped-out 65 nm ASIC with protected nibble-serial PRESENT cores (iMDPL, SRiMDPL, TI combinations); post-layout area, fmax, power, latency reported.). Tokens in/out: 47444/5788; $0.306. Rows: 5.

| row | type | cipher | arch | platform | device/node | GE | LUTs | slices | fmax MHz | latency | Mbps | µW | status | flags |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| r01 | own | PRESENT  | serialized | asic | 65nm | 28278 |  |  | 70.79 | 547 |  | 830.7 | flagged | model-disagreement, schema-invalid |
| r02 | own | PRESENT  | serialized | asic | 65nm | 29298 |  |  | 70.35 | 547 |  | 860.8 | flagged | model-disagreement, schema-invalid |
| r03 | own | PRESENT  | serialized | asic | 65nm | 104059 |  |  | 72.81 | 547 |  | 3073.3 | flagged | model-disagreement, schema-invalid |
| r04 | own | PRESENT  | serialized | asic | 65nm | 108277 |  |  | 72.11 | 547 |  | 3226.6 | flagged | model-disagreement, schema-invalid |
| r05 | own | PRESENT  | serialized | asic | 65nm | 2247 |  |  |  |  |  |  | flagged | model-disagreement, schema-invalid |

