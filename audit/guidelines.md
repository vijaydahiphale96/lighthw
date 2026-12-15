# Blind verification: guidelines for filling `audit/sheet.csv` (PRD-05 FR-4)

Written Dec 15, 2026, before the sheet was drawn. Only Vijay fills the sheet (gate C3). The sheet
shows no value the AI extracted; the AI's answers are in `audit/key.json`, which nobody opens before
C3. Please don't look at `extract/rows.jsonl` or `audit/key.json` while filling the sheet.

## 1. What to open

- The paper: `sources/pdf/<paper_id>.pdf`. The page text the AI read is in
  `sources/text/<paper_id>/<page>.txt` (and `<page>.plain.txt`, the same page without table layout).
- `page` is the PDF page (the 1-based page in the PDF file, not the number printed on the page).
- `text_line` points to the row: `line N` is line N of `<page>.txt`, `plain line N` is line N of
  `<page>.plain.txt`, and `abstract, sentence N` is sentence N of the stored abstract
  (`search/abstracts/<paper_id>.txt`). Find that implementation in the paper and read its values
  from the paper itself.
- Lines with the same `item` (`R0001`, ...) are about one implementation. `item` `P` is a question
  about the whole paper.
- Some papers have only one or a few lines: those ask about a single value of an implementation.
- A paper whose comparison table repeats another paper's result is the paper to open: check the
  value as that table gives it.

## 2. The three columns you fill

- `my_value`: the value as the paper reports it (rules below). Every line needs something.
- `minutes`: the minutes you spent on the paper, **once per paper**, on its first line (edit V7).
- `note`: anything worth recording (optional).

## 3. Values

- **Numbers with units.** Write the number and the unit the paper uses: `1,570 GE` or `1.57 kGE`,
  `250 MHz`, `1.2 Gbps`, `3.4 mW`, `12 pJ/bit`, `65 nm`. Use a dot for decimals. Known units:
  frequency Hz, kHz, MHz, GHz; throughput bps, kbps, Mbps, Gbps (or b/s); power nW, µW (or uW),
  mW, W; energy fJ, pJ, nJ (per bit); node nm, µm. A plain number means the unit in the question.
- **Area** (`area` line): every area figure the paper gives for this implementation, separated
  by `;`, each as `value unit` with unit GE, kGE, LUT, FF, slice, LE, ALM or BRAM. Example:
  `613 LUT; 153 FF`.
- **Cipher** (`cipher` line): `cipher | variant`. The variant is only for Ascon (`Ascon-128a`,
  `Ascon-AEAD128`, `permutation`, ...); for a block cipher write just the cipher (`PRESENT`), and
  put key and block sizes nowhere on this line.
- **Device or node** (`device` line): the FPGA part or family as written (`Spartan-6 XC6SLX16`),
  or the ASIC process and library (`UMC 130 nm`).
- **Categories:** architecture `unrolled`, `round-based`, `serialized`, `bit-serial` or `other`;
  platform `asic` or `fpga`; protection `none`, `masked`, `threshold` or `other` (unprotected means
  `none`); result stage `synthesis`, `post-place-and-route` or `silicon` (several: separate with `;`).
- **Yes/no questions** (speed grade, constraints, test vectors): `yes` or `no`. Not reported is `no`.
- **Tool, tool version, code link:** as written (several: separate with `;`); `NR` if none.
- **How many implementations** (`implementations` line): a whole number: how many in-scope
  hardware implementations (a cipher on a platform, each configuration counted once) the paper
  reports as its own results. Rows it only repeats from other papers don't count. `0` if none.

## 4. Special cases

- **Table and text both give a value:** the table wins.
- **Not reported:** `NR`. Use it whenever the paper doesn't state the value for this
  implementation.
- **A range** (`1,500–1,700 GE`) or **a value only readable from a figure:** `NR`, and say which in
  `note` (`range 1500-1700`, `figure only`).
- **Several values for one implementation** (for example two clock frequencies): the one the paper
  gives as its main result; note the other.
- **A value that needs arithmetic** (the paper gives power at one clock and you would need to scale
  it): `NR`, with a note. Only what the paper states counts.
- **The pointer doesn't single out one implementation** (the line holds several, or nothing that
  matches): `ambiguous`. The line is counted but not scored.
- **Not a real implementation** (the pointed-at row is not a hardware implementation the paper
  reports, or is out of scope): `NOT-A-ROW`, on the `cipher` line (or on the `row` question where
  that is the only line). The row is kept in the dataset with a flag and left out of the analysis.
- **Unsure:** give your best reading and say why in `note`.

## 5. When you are done

Every line has a `my_value`. Tick C3 in the README gate checklist and tell the chat. `make audit-score`
and `make audit-apply` refuse to run before that.
