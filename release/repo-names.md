# Repository name (PRD-10 FR-1, edit L8)

**Chosen: LightHW, repository and Hugging Face ID `lighthw` (Vijay, in chat, Dec 18, edit L15; it first chose `lwc-hw-dataset`). The search words go in the repository description and topics.**

**GitHub topics (Vijay, in chat, Dec 21; `eda` and `hardware-security` added, 20 of 20):** `lightweight-cryptography`,
`cryptography`, `ascon`, `present`, `block-cipher`, `fpga`, `asic`, `hardware`, `verilog`, `yosys`, `benchmark`,
`dataset`, `reproducibility`, `sok`, `nist-lwc`, `open-source-eda`, `lighthw`, `lightrep`, `eda`, `hardware-security`.
The Zenodo and `CITATION.cff` keywords are `KEYWORDS` in `src/paperc/release.py`; the Hugging Face tags are in
`src/paperc/datacard.py`; the paper's keywords are in its three top files.

Proposals for the public repository and the Hugging Face dataset. Vijay picks one; it then goes into
`config/release.yaml` (`repo_name`, `repo_url`) and from there into `CITATION.cff`, the data card, the
page and the archive name. Checked Dec 18, 2026 (session log): an ordinary web search for the name,
the GitHub repository search API (`in:name`) and the Hugging Face dataset search API. Google Scholar
sits behind a bot check, which is never bypassed, so Vijay checks Scholar himself.

| Name | What it says | Web search | GitHub repos named so | HF datasets | Scholar |
|---|---|---|---|---|---|
| `lwc-hw-dataset` | lightweight cryptography + hardware + dataset, the search words; the archive uses it as placeholder | no match | 0 | 0 | Vijay |
| `lighthw` (chosen) | short, pairs with the LIGHTREP checklist | no match | 0 | 0 | Vijay |
| `lwc-hardware-db` | spelled out | no match | 0 | 0 | Vijay |

Closest existing names seen in the results: GMU's LWC hardware API development package (`GMUCERG/LWC`)
and NIST's LWC software benchmarking repository; neither is named like the proposals.
