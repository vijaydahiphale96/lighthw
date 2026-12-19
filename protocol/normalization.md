# Normalization and outlier rules (PRD-02 FR-9 – FR-11)

Part of the Paper C review protocol, frozen with tag `protocol-v1`. Any later change is a dated
amendment in `amendments.md`. The code is `paperc.metrics`; its tests (`tests/test_metrics.py`) check
every formula below against hand-computed values. Units: MHz, Mbps, µW, pJ/bit, GE.

## 1. Comparison groups (FR-9)

Rows are compared only inside a group. A group is the combination of:

1. **Primitive type.** Block ciphers and Ascon are never ranked together. Ascon rows form their own
   groups, with the same node buckets and device families.
2. **Platform.** ASIC or FPGA.
3. **Where:**
   - ASIC: the process-node bucket.
   - FPGA: the device family.
4. **Protection.** Masked, threshold and other protected rows are never compared with unprotected ones (FR-3b).
5. **Area unit.**
   - ASIC: kGE.
   - FPGA: LUTs if reported, else slices, LEs or ALMs. A slice count is never compared with a LUT count.

### ASIC process-node buckets

| Bucket | Nodes (nm) |
|---|---|
| ≥130 | 130 and above (130, 180, 250, 350 …) |
| 90 | 80–129 (90, 110) |
| 65 | 55–79 (55, 65) |
| 45/40 | 32–54 (32, 40, 45) |
| ≤28 | below 32 (28, 22, 16 …) |

Area is never scaled across nodes. Gate equivalents (GE, area divided by the area of the library's
2-input NAND gate) are compared as reported within a bucket, with the cell library recorded. GE
counts depend on the library, but no correction factor is applied, because none is reported
consistently enough to apply. PRD-07 states this limitation.

### FPGA device families

The family comes from the part number when it is given, otherwise from the family name the paper
uses. Families as the vendors name them:

| Family | Part-number prefix |
|---|---|
| Spartan-3 / -3E / -3A | `xc3s…`, `xc3s…e`, `xc3s…a` |
| Spartan-6 | `xc6slx` |
| Spartan-7 | `xc7s` |
| Artix-7 | `xc7a`; also **Zynq-7000 Z-7007S, Z-7010, Z-7012S, Z-7014S, Z-7015, Z-7020** (Artix-7 programmable logic) |
| Kintex-7 | `xc7k`; also **Zynq-7000 Z-7030, Z-7035, Z-7045, Z-7100** (Kintex-7 programmable logic) |
| Virtex-II / -II Pro / -4 / -5 / -6 / -7 | `xc2v`, `xc2vp`, `xc4v`, `xc5v`, `xc6v`, `xc7v` |
| UltraScale | `xcku…`, `xcvu…` (no `p`) |
| UltraScale+ | `xcku…p`, `xcvu…p`, `xczu`, `xcau` |
| iCE40 | `ice40`, `ice5` |
| ECP5 | `lfe5` |
| MachXO2 / MachXO3 | `lcmxo2`, `lcmxo3` |
| Cyclone II / III / IV / V | `ep2c`, `ep3c`, `ep4c`, `5c` |
| Stratix IV / V | `ep4s`, `5s` |
| MAX 10 | `10m` |

Any other family keeps the paper's name, and PRD-07 reports it as its own group.

**Amendment A8 (Dec 18):** on Altera/Intel families built from adaptive logic modules (Stratix II–V, Arria, Cyclone V), a `luts` value is an ALUT count and is compared in the unit `ALUT`, never with LUTs.

## 2. Derived metrics (FR-10)

**Recomputed throughput:** `block_bits × f / latency_cycles` (Mbps, with f in MHz).
- `f` is `throughput_freq_mhz`, or `fmax_mhz` when that is missing; the row records which.
- It is computed only when `latency_basis` is `block` and `block_bits` is set.
- For Ascon, `block_bits` is the rate and `latency_cycles` is the cycles per rate block in the
  long-message steady state, as the NIST LWC hardware benchmarking defines throughput.
- A bare permutation (`block_bits: null`) and per-message latencies are not recomputed.
- The recomputed value is compared with the reported one (section 3).

**Main throughput per area: at fmax.** Many ASIC papers quote throughput at 100 kHz, so throughputs
are put on one clock before they are compared:
- `throughput_at_fmax` is the reported throughput scaled linearly from its clock to `fmax_mhz`;
  without a reported throughput, it is the recomputed throughput at `fmax_mhz`.
- It is divided by the group's area unit: Mbps per kGE, LUT, slice, LE or ALM.
- A row with no `fmax_mhz` has no main throughput per area.

**Bits per cycle per area:** `block_bits / latency_cycles / area`. It doesn't depend on the clock,
and it is computed only for block latencies.

**Energy per bit (pJ/bit):** `power_uw / throughput at power_freq_mhz` (Mbps, scaled linearly from
the reported throughput's clock). It is compared only between rows with the same `power_type`
(total or dynamic). A reported `energy_per_bit_pj` is kept as reported, next to the derived value.

## 3. Outlier rule (FR-11)

A row is an outlier, and goes to the PRD-05 audit, if either test flags it:

1. **Throughput per area.** The row's log10 main throughput per area is more than 3 IQRs from its
   group's median. Quartiles are computed by linear interpolation (numpy's default). The test uses
   a log scale because these values span orders of magnitude; on a raw scale it would flag most fast
   designs.
   - Groups with fewer than 8 such rows skip this test.
   - PRD-05 and the paper report those groups and their row counts.
2. **Recomputed throughput.** The recomputed throughput differs from the reported one by more than
   10%. This test applies to every row, in any group.

Rows that have no group or no main throughput per area can only be flagged by test 2. They are
listed so the paper can report how many there are.
