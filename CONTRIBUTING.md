# Adding results to the dataset

The dataset grows with new papers. If you have published (or found) an FPGA or ASIC result for a
lightweight block cipher or an Ascon variant that is missing, you can add it with a pull request.
Every value needs the DOI of its paper, a verbatim quote and the page the quote is on: that is what
makes each number in the dataset checkable.

## Steps

1. Make a folder `contrib/<slug>/`, where `<slug>` is 3–64 lowercase letters, digits or hyphens,
   for example `smith-2025-ascon-artix7`.
2. Add `paper.json`:
   ```json
   {"doi": "10.xxxx/yyyy", "title": "Paper title", "year": 2025, "venue": "Journal or conference"}
   ```
3. Add `rows.jsonl`, one implementation per line, in the form `schema/row.json` describes (every
   field present, `null` when the paper doesn't say). The fixture in
   `tests/fixtures/contrib/good/` is a complete example. For each row:
   - `paper_id` is the folder name, `row_id` is `<slug>-r01`, `<slug>-r02`, ...;
   - `source` is `contributed` and `provenance_type` is `primary`;
   - every value you fill has `provenance.<field> = {"quote": "...", "page": N}`: the quote is copied
     verbatim from the paper and contains the number;
   - units are the schema's: `area_ge` in GE (write 1650, not 1.65 kGE; the quote may say kGE),
     `fmax_mhz` in MHz, `throughput_mbps` in Mbps, `power_uw` in µW, `energy_per_bit_pj` in pJ/bit,
     `node_nm` in nm.
4. Run the check (CI runs exactly this on every pull request):
   ```bash
   PYTHONPATH=src python -m paperc.contrib check
   ```
   It needs only Python 3.12, `jsonschema` and `PyYAML` (`pip install --require-hashes --no-deps -r .github/ci-requirements.txt`).
5. Open the pull request and fill in its template.

## What happens next

A maintainer reads each quote against the paper. Rows that pass are merged into the next minor
version of the dataset with `source: contributed`, so users can tell them from the reviewed rows; the
dataset is refreshed once a year. If review can't keep up, contributed rows may be merged on the CI
check alone and marked unverified.

Please contribute results from papers only, not your own unpublished measurements, and never upload
a PDF or other text from a paper beyond the short quotes.

## Code changes

Bug reports and fixes to the code are welcome too. Please run `make test` (it runs in the pinned
Docker image; see `README.md`).
