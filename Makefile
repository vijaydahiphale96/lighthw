# Paper C harness. Every target runs inside the pinned image (PRD-01 FR-2);
# the host only needs make, git and Docker. Adapted from paper-a/harness/Makefile.
SHELL := /bin/bash
.DEFAULT_GOAL := help

PLATFORM ?= linux/arm64
IMAGE    ?= paperc:dev
RUN_USER ?= 1000:1000
PAPER    ?= ../paper

include docker/pins.env
PIN_ARGS := BASE_IMAGE OSSCAD_DATE OSSCAD_SHA256 \
  NODE_VERSION NODE_SHA256_ARM64 NANGATE_COMMIT NANGATE_LIB_SHA256 NANGATE_LICENSE_SHA256 \
  IACRJ_SHA256 IACRCC_SHA256 GHDL_VERSION GHDL_SHA256 GHDL_PLUGIN_COMMIT GHDL_PLUGIN_SHA256
export $(PIN_ARGS)

# Placeholder mounted over /work/.env so the key file is unreadable outside model targets.
EMPTY_ENV := build/.empty-env

# Flags shared by every mode: read-only root, non-root user, no capabilities, scratch tmpfs.
HARDEN = --init --read-only --user $(RUN_USER) --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 512 \
  --tmpfs /scratch:rw,exec,nosuid,size=4g,mode=1777 \
  -e HOME=/scratch/home -e MPLCONFIGDIR=/scratch/mpl -e TMPDIR=/scratch/tmp \
  -e PAPERC_IMAGE_ID=$$(docker image inspect -f '{{.Id}}' $(IMAGE))

MASK_ENV = $(if $(wildcard .env),-v "$(CURDIR)/$(EMPTY_ENV)":/work/.env:ro)

# FR-4 tool mode: no network, repo read-only, writes only to build/ and runs/.
TOOL_FLAGS = --platform $(PLATFORM) --network none $(HARDEN) \
  --label paperc.mode=tool -e PAPERC_MODE=tool \
  -v "$(CURDIR)":/work:ro -v "$(CURDIR)/build":/work/build -v "$(CURDIR)/runs":/work/runs \
  $(MASK_ENV)
TOOL_RUN = docker run --rm $(TOOL_FLAGS) $(IMAGE)

# FR-4 net mode: network on, never the key (.env masked). Searches, downloads, code-link
# checks, venue pages, designs and test vectors. Each target adds its own writable folders.
NET_FLAGS = --platform $(PLATFORM) $(HARDEN) \
  --label paperc.mode=net -e PAPERC_MODE=net \
  -v "$(CURDIR)":/work:ro -v "$(CURDIR)/build":/work/build -v "$(CURDIR)/runs":/work/runs \
  $(MASK_ENV)

# FR-4/FR-6 net mode with the key: only for model-calling targets (PRD-03 screening,
# PRD-04 extraction), as AGENTS.md section 1 says. The key reaches the container as
# environment, never as a file in the mount, and is never printed. Every such target runs
# `python -m paperc.budget check` first. Used as `docker run --rm $(MODEL_FLAGS) ...`.
MODEL_FLAGS = --platform $(PLATFORM) $(HARDEN) \
  --label paperc.mode=net --label paperc.key=yes -e PAPERC_MODE=net -e PAPERC_KEYED=1 --env-file .env \
  -v "$(CURDIR)":/work:ro -v "$(CURDIR)/build":/work/build -v "$(CURDIR)/runs":/work/runs \
  $(MASK_ENV)

.PHONY: help dirs image lock ensure-image toolchain check-env test shell check-reproducible venue venue-check check-secrets schema queries search-count search-count-retry cipher-sources design-papers design-seed resynth-candidates search candidates search-rerun screen-model-check screen-key-check screen-pilot-sample screen-run screen-decisions screen-sheet screen-import included snowball prisma budget-baseline budget-status \
  fetch-oa fetch-url sources needs-copy coverage pagetext source-hosts fetch-env-check \
  extract-model-check extract-pilot-sample extract-estimate extract-run extract-cross extract-resolve extract-rows \
  code-links secondary-candidates secondary-screen secondary-sheet secondary-import \
  resynth resynth-all resynth-rank flow-test flow-fetch \
  audit-sheet audit-check audit-score audit-apply audit-apply-check \
  sync-bib analyze compare tables-check human-sheets human-score human-range-sheet human-round4-sheets analyze-test lwc-estimate lwc-run lwc-rows

help:
	@echo "make image               build the pinned image ($(PLATFORM))"
	@echo "make check-env           PRD-01 FR-7 environment checks (PASS/FAIL), tool mode"
	@echo "make test                pytest in tool mode"
	@echo "make shell               interactive tool-mode shell"
	@echo "make toolchain           copy the image's toolchain.json to ./toolchain.json"
	@echo "make check-reproducible  PRD-01 AC-2: rebuild with --no-cache, diff toolchain.json"
	@echo "make lock                regenerate docker/*.lock (needs network)"
	@echo "make venue               PRD-01 FR-9/FR-10: snapshot the venue pages into ../paper/venue (net mode, no key)"
	@echo "make venue-check         PRD-01 AC-5: check paper/venue.yaml against the snapshots (tool mode)"
	@echo "make check-secrets       PRD-01 AC-4: .env ignored and untracked, no key in either repo's history"
	@echo "make schema              PRD-02 FR-7: regenerate schema/row.json from paperc.schema (tool mode)"
	@echo "make queries             PRD-02 FR-5: write protocol/queries-rendered.yaml (tool mode)"
	@echo "make search-count        PRD-02 AC-3: hit count per query and source (net mode, no key)"
	@echo "make design-seed         PRD-02 FR-13: GitHub search for open Verilog/VHDL designs (net mode, no key)"
	@echo "make cipher-sources      PRD-02 FR-2: fetch each cipher's design-paper metadata (net mode, no key)"
	@echo "make search              PRD-03 FR-1-FR-3: logged search, design papers, Crossref abstracts, candidates (net, no key)"
	@echo "make search-rerun        PRD-03 AC-1: same-day rerun into build/ and compare candidates"
	@echo "make screen-model-check  PRD-03: pinned slug and list price from the public catalog (no key)"
	@echo "make screen-key-check    PRD-03: .env has the key (not printed); both budgets from /key (no model call)"
	@echo "make screen-pilot-sample PRD-03 P2: the 50 pilot candidates"
	@echo "make screen-run IDS= LABEL=  PRD-03 FR-4: PAID screening calls; only with Vijay's OK in chat"
	@echo "make snowball            PRD-03 FR-7: one round of snowballing (P6)"
	@echo "make screen-sheet / screen-import / included   PRD-03 FR-6, FR-9"
	@echo "make prisma              PRD-03 FR-8, AC-4: counts, check and flow diagram"
	@echo "make fetch-oa            PRD-04 FR-1: free copies from every legal source, every attempt logged (net, no OpenRouter key)"
	@echo "make fetch-url PAPER= URL= WHY=  PRD-04 edit F2: one URL the title web search accepted"
	@echo "make sources / needs-copy / coverage / pagetext / source-hosts   PRD-04 FR-1, FR-2b, FR-2d, FR-3, AC-3"
	@echo "make extract-model-check / extract-pilot-sample / extract-estimate IDS=   PRD-04 FR-5, FR-6 (no key)"
	@echo "make extract-run IDS= LABEL= / extract-cross IDS= LABEL=   PRD-04 FR-6, FR-6b: PAID; only with Vijay's OK in chat"
	@echo "make extract-resolve / extract-rows / code-links   PRD-04 FR-2, FR-10 (AC-4), FR-9"
	@echo "make audit-sheet / audit-check                     PRD-05 FR-1, FR-2, AC-1 (blind sheet; key never shown)"
	@echo "make audit-score / audit-apply / audit-apply-check  PRD-05 FR-5, FR-6, AC-3 (refuse before C3)"
	@echo "make flow-fetch           PRD-06 FR-4, FR-7: third-party designs at their pinned commits, vector sources (net, no key)"
	@echo "make flow-test            PRD-06: flow tests (AC-1, AC-2, AC-4), tool mode"
	@echo "make resynth DESIGN=<id>  PRD-06 FR-1: simulate and synthesize one design into resynth/<id>/report.json"
	@echo "make resynth-all          PRD-06 FR-1, FR-9, FR-10: every design, then results.csv and rank.json"
	@echo "make sync-bib             PRD-07 FR-7 (N11): copy ../paper/refs/included.bib and included-keys.csv into refs/"
	@echo "make analyze              PRD-07 FR-1 - FR-6: tables, figures, checklist, macros.tex, claims.yaml into results/"
	@echo "make compare ARGS='...'   PRD-07 FR-7: comparison table (LaTeX, Markdown, CSV) and compare.bib into build/compare/"
	@echo "make tables-check         PRD-07 AC-4: every results/tables/*.tex fits the iacrj and iacrcc text width"

dirs:
	@mkdir -p build runs search screen budget
	@: > $(EMPTY_ENV)

image: dirs
	docker buildx build --platform $(PLATFORM) --load -t $(IMAGE) -f docker/Dockerfile \
	  $(foreach a,$(PIN_ARGS),--build-arg $(a)) $(BUILD_FLAGS) .

# --upgrade: resolve fresh instead of preferring the versions in the old lock.
lock:
	docker run --rm -v "$(CURDIR)/docker":/d -w /d python:3.12-slim bash -c \
	  'pip install -q uv && for f in requirements cff-requirements; do \
	   uv pip compile -q --upgrade --universal --generate-hashes --python-version 3.12 \
	   --no-header --emit-index-url $$f.in -o $$f.lock; done'

ensure-image:
	@docker image inspect $(IMAGE) >/dev/null 2>&1 || $(MAKE) image

toolchain: dirs ensure-image
	@docker run --rm --platform $(PLATFORM) --network none $(IMAGE) cat /opt/paperc/toolchain.json > toolchain.json
	@echo "toolchain.json written"

check-env: dirs ensure-image
	@$(TOOL_RUN) python -m paperc.checkenv

test: dirs ensure-image
	@$(TOOL_RUN) python -m pytest -q -rs -p no:cacheprovider $(PYTEST_ARGS) tests

shell: dirs ensure-image
	docker run --rm -it $(TOOL_FLAGS) $(IMAGE) bash

# AC-2: build a second image with no cache and compare its toolchain.json byte for byte.
check-reproducible: dirs ensure-image
	docker run --rm --platform $(PLATFORM) --network none $(IMAGE) cat /opt/paperc/toolchain.json > build/toolchain-a.json
	$(MAKE) image IMAGE=paperc:repro BUILD_FLAGS=--no-cache
	docker run --rm --platform $(PLATFORM) --network none paperc:repro cat /opt/paperc/toolchain.json > build/toolchain-b.json
	cmp build/toolchain-a.json build/toolchain-b.json && echo "AC-2 PASS: toolchain.json is byte-identical"

# FR-9/FR-10: venue pages (net mode, no key). Writes only to ../paper/venue/.
venue: dirs ensure-image
	@mkdir -p $(PAPER)/venue
	docker run --rm $(NET_FLAGS) -v "$(abspath $(PAPER))/venue":/paper/venue $(IMAGE) \
	  python -m paperc.venue fetch --out /paper/venue

# AC-5: every venue.yaml field is sourced from a saved snapshot (quote checked) or `unclear`.
venue-check: dirs ensure-image
	@docker run --rm $(TOOL_FLAGS) -v "$(abspath $(PAPER))":/paper:ro $(IMAGE) \
	  python -m paperc.venue check /paper/venue.yaml

# AC-4: .env ignored and untracked, no key pattern in either repo's history (tool mode).
check-secrets: dirs ensure-image
	@docker run --rm $(TOOL_FLAGS) -v "$(abspath $(PAPER))":/paper:ro $(IMAGE) bash scripts/check-secrets.sh /work /paper

# PRD-02 FR-7: schema/row.json is generated from paperc.schema (tool mode writes build/, then copied).
schema: dirs ensure-image
	@$(TOOL_RUN) python -m paperc.schema write --out build/row.json
	@mkdir -p schema && cp build/row.json schema/row.json && echo "schema/row.json updated"

# PRD-02 FR-5: every query written out in full per source.
queries: dirs ensure-image
	@$(TOOL_RUN) sh -c 'python -m paperc.search render > build/queries-rendered.yaml'
	@{ echo "# Generated by \`make queries\` from queries.yaml (paperc.search). Do not edit."; cat build/queries-rendered.yaml; } > protocol/queries-rendered.yaml
	@echo "protocol/queries-rendered.yaml updated"

# PRD-02 AC-3: one hit count per query and source (net mode, no key). Raw responses stay in build/.
search-count: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(IMAGE) python -m paperc.search count \
	  --out build/query-counts.json --raw build/search-count
	@cp build/query-counts.json protocol/query-counts.json && echo "protocol/query-counts.json updated"

# Rerun only the counts that failed (e.g. OpenAlex 503), keeping the earlier errors on record.
search-count-retry: dirs ensure-image
	@cp protocol/query-counts.json build/query-counts-prev.json
	docker run --rm $(NET_FLAGS) $(IMAGE) python -m paperc.search count \
	  --retry-failed build/query-counts-prev.json --out build/query-counts.json --raw build/search-count
	@cp build/query-counts.json protocol/query-counts.json && echo "protocol/query-counts.json updated"

# PRD-02 FR-2: design-paper metadata and the "lightweight" check per cipher (net mode, no key).
cipher-sources: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(IMAGE) python -m paperc.ciphers fetch --out build/cipher-sources.json \
	  --eprint build/search-count/eprint-oai/records.json
	@cp build/cipher-sources.json protocol/cipher-sources.json && echo "protocol/cipher-sources.json updated"
	@$(MAKE) --no-print-directory design-papers

# PRD-02 FR-3c (decision D3): the design-paper list, from the fetched cipher sources (tool mode).
design-papers: dirs ensure-image
	@$(TOOL_RUN) python -m paperc.ciphers design-papers protocol/cipher-sources.json --out build/design-papers.csv
	@cp build/design-papers.csv protocol/design-papers.csv && echo "protocol/design-papers.csv updated"

# PRD-02 FR-13 (edit E6): seed list of open designs for PRD-06, from GitHub's keyless API (net mode).
design-seed: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(IMAGE) python -m paperc.designs seed --out build/resynth-seed.json
	@cp build/resynth-seed.json protocol/resynth-seed.json && echo "protocol/resynth-seed.json updated"

resynth-candidates: dirs ensure-image
	@$(TOOL_RUN) python -m paperc.designs report protocol/resynth-seed.json --out build/resynth-candidates.md
	@cp build/resynth-candidates.md protocol/resynth-candidates.md && echo "protocol/resynth-candidates.md updated"

# ---------------------------------------------------------------------------- PRD-03
# The search and screening folders are mounted writable only for the targets that write them.
SEARCH_RW = -v "$(CURDIR)/search":/work/search
# OpenAlex key (Vijay, in chat, Dec 13): only this one variable from .env, only for search targets.
OPENALEX_ENV = --env-file <(grep -E '^OPENALEX_API_KEY=' .env 2>/dev/null || true)
SCREEN_RW = -v "$(CURDIR)/screen":/work/screen -v "$(CURDIR)/budget":/work/budget

# FR-1: every query, every hit, raw responses cached in search/raw/ (git-ignored), log appended
# (net mode with only OPENALEX_API_KEY, never the OpenRouter key); then the design papers (edit P3) and Crossref abstracts (P4); then FR-2/FR-3.
search: dirs ensure-image
	@mkdir -p search/raw
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(SEARCH_RW) $(IMAGE) python -m paperc.search fetch --raw search/raw --log search/search-log.jsonl
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(SEARCH_RW) $(IMAGE) python -m paperc.candidates fetch-extra --raw search/raw
	@$(MAKE) --no-print-directory candidates

# FR-2, FR-3, FR-9 (P10): parse the cache, deduplicate, abstracts, primitive type (tool mode).
candidates: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(IMAGE) python -m paperc.candidates build --raw search/raw --out search

# AC-1: rerun the whole search into build/search-rerun the same day and compare the candidates.
search-rerun: dirs ensure-image
	@rm -rf build/search-rerun && mkdir -p build/search-rerun/raw && cp -R search/raw/crossref build/search-rerun/raw/ 2>/dev/null || true
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(IMAGE) python -m paperc.search fetch --raw build/search-rerun/raw --log build/search-rerun/search-log.jsonl
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(IMAGE) python -m paperc.candidates fetch-extra --raw build/search-rerun/raw
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.candidates build --raw build/search-rerun/raw --out build/search-rerun
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(IMAGE) python -m paperc.candidates compare search/candidates.csv build/search-rerun/candidates.csv --out search/rerun-check.json

# FR-4, edit P11: the pinned slug and its Anthropic list price, from OpenRouter's public catalog (no key).
screen-model-check: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen model-check

# Checks that .env holds the key without printing it, and shows both budgets (/key; no model call).
screen-key-check: dirs ensure-image
	@docker run --rm $(MODEL_FLAGS) $(IMAGE) python -c 'import os,sys; ok=bool(os.environ.get("OPENROUTER_API_KEY","").strip()); print("OPENROUTER_API_KEY is set" if ok else "OPENROUTER_API_KEY is MISSING"); sys.exit(0 if ok else 1)'
	@docker run --rm $(MODEL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.budget status

# Edit P2: the 50 pilot candidates (fixed seed; about 5 design papers).
screen-pilot-sample: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen pilot-sample

# Paid: model calls through Vijay's own key. IDS is a file of cand_ids (or `all`), LABEL names the run.
# Never run without Vijay's OK in chat for this batch (PRD-03 FR-4, edit P11).
screen-run: dirs ensure-image
	@test -n "$(IDS)" -a -n "$(LABEL)" || { echo "usage: make screen-run IDS=screen/pilot-ids.txt LABEL=pilot"; exit 2; }
	docker run --rm $(MODEL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen run --ids $(IDS) --label $(LABEL) --summary screen/run-$(LABEL).json
	@$(MAKE) --no-print-directory screen-decisions

screen-decisions: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen decisions

# FR-6, edit P7: the check sheet for Vijay (git-ignored), and the import of his filled-in sheet.
screen-sheet: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen sheet

screen-import: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen import

# FR-9: screen/included.csv, stage1.csv and agreement.json (after screen-import).
included: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.screen included

# FR-7, edit P6: one round of snowballing from the AI's include + maybe seeds (net for the fetch,
# tool for the rest), then the candidates are rebuilt with the snowball records that pass.
snowball: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(SCREEN_RW) $(IMAGE) python -m paperc.snowball seeds --out screen/snowball-seeds.txt
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(SEARCH_RW) $(IMAGE) python -m paperc.snowball fetch --seeds screen/snowball-seeds.txt --raw search/raw
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(IMAGE) python -m paperc.snowball select --raw search/raw --out search
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(SEARCH_RW) $(IMAGE) python -m paperc.candidates fetch-crossref --raw search/raw
	@$(MAKE) --no-print-directory candidates

# FR-8, AC-4, edit P9: PRISMA counts (and their check) and the flow diagram.
prisma: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(SCREEN_RW) $(IMAGE) python -m paperc.prisma build
	docker run --rm $(TOOL_FLAGS) $(SEARCH_RW) $(SCREEN_RW) $(IMAGE) python -m paperc.prisma figure

# Edit P12 (Vijay, in chat, Dec 13): record /key's usage figures once as the spend baseline (no model call).
budget-baseline: dirs ensure-image
	@docker run --rm $(MODEL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.budget baseline

# Both budgets now, from /key and the ledger (no model call; PRD-04 AC-5).
budget-status: dirs ensure-image
	@docker run --rm $(MODEL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.budget status

# Checks that .env holds OPENALEX_API_KEY, without printing it (search targets need it).
openalex-key-check: dirs ensure-image
	@docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(IMAGE) python -c 'import os,sys; ok=bool(os.environ.get("OPENALEX_API_KEY","").strip()); print("OPENALEX_API_KEY is set" if ok else "OPENALEX_API_KEY is MISSING"); sys.exit(0 if ok else 1)'

# ---------------------------------------------------------------------------- PRD-04
SOURCES_RW = -v "$(CURDIR)/sources":/work/sources
# FR-1: only UNPAYWALL_EMAIL, CORE_API_KEY and OPENALEX_API_KEY from .env, never the OpenRouter key.
FETCH_ENV = --env-file <(grep -E '^(UNPAYWALL_EMAIL|CORE_API_KEY|OPENALEX_API_KEY)=' .env 2>/dev/null || true)

# Says whether the fetch variables are set, without printing them.
fetch-env-check: dirs ensure-image
	@docker run --rm $(NET_FLAGS) $(FETCH_ENV) $(IMAGE) python -c 'import os; [print(k, "is", "set" if os.environ.get(k,"").strip() else "MISSING") for k in ("UNPAYWALL_EMAIL","CORE_API_KEY","OPENALEX_API_KEY")]'

# FR-1 (edits F1, F3): the free-copy search for every included paper (resumes; papers done are skipped).
fetch-oa: dirs ensure-image
	@mkdir -p sources
	docker run --rm $(NET_FLAGS) $(FETCH_ENV) $(SOURCES_RW) $(IMAGE) python -m paperc.sources fetch-oa $(if $(IDS),--ids $(IDS)) $(if $(LIST),--list $(LIST))
	@$(MAKE) --no-print-directory sources

# Edit F2: one URL accepted by the chat's title web search (logged in sources/web-search.jsonl too).
fetch-url: dirs ensure-image
	@test -n "$(PAPER)" -a -n "$(URL)" -a -n "$(WHY)" || { echo 'usage: make fetch-url PAPER=c... URL=https://... WHY="author page"'; exit 2; }
	docker run --rm $(NET_FLAGS) $(FETCH_ENV) $(SOURCES_RW) $(IMAGE) python -m paperc.sources fetch-url --paper "$(PAPER)" --url "$(URL)" --why "$(WHY)"

# FR-1, edit F11: sources/sources.csv from the attempts, sources/manual.csv and the PDFs on disk (tool mode).
sources: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources build

needs-copy: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources needs-copy

coverage: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources coverage $(if $(FINAL),--final)

# FR-3: pdftotext -layout per page into sources/text/<paper_id>/<page>.txt (git-ignored).
pagetext: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources text

# AC-3: the host of every kept PDF, for Vijay to scan.
source-hosts: dirs ensure-image
	@docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.sources hosts

EXTRACT_RW = -v "$(CURDIR)/extract":/work/extract -v "$(CURDIR)/budget":/work/budget
FINAL_RW = $(EXTRACT_RW) $(SOURCES_RW) -v "$(CURDIR)/screen":/work/screen -v "$(CURDIR)/search":/work/search

# FR-6, FR-6b: both pinned slugs, their providers and list prices, from the public catalog (no key).
extract-model-check: dirs ensure-image
	@mkdir -p extract
	docker run --rm $(NET_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.extract model-check

# Edit F9: the 10 pilot papers (fixed seed; at least 2 Ascon and 2 with a comparison table).
extract-pilot-sample: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(EXTRACT_RW) $(SOURCES_RW) $(IMAGE) python -m paperc.extract pilot-sample

extract-estimate: dirs ensure-image
	@test -n "$(IDS)" || { echo "usage: make extract-estimate IDS=extract/pilot-ids.txt"; exit 2; }
	@docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.extract estimate --ids $(IDS) $(if $(REDO),--redo $(REDO) --label $(LABEL))

# PAID. Never run without Vijay's OK in chat for this batch (PRD-04 FR-5, execution guide).
extract-run: dirs ensure-image
	@test -n "$(IDS)" -a -n "$(LABEL)" || { echo "usage: make extract-run IDS=extract/pilot-ids.txt LABEL=pilot"; exit 2; }
	docker run --rm $(MODEL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.extract run --ids $(IDS) --label $(LABEL) $(if $(REDO),--redo $(REDO)) $(if $(ANTHROPIC_CAP),--anthropic-cap $(ANTHROPIC_CAP))

# PAID (OpenRouter credit, the $30 cap). Never run without Vijay's OK in chat.
extract-cross: dirs ensure-image
	@test -n "$(IDS)" -a -n "$(LABEL)" || { echo "usage: make extract-cross IDS=extract/pilot-ids.txt LABEL=pilot"; exit 2; }
	docker run --rm $(MODEL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.extract cross --ids $(IDS) --label $(LABEL) $(if $(REDO),--redo $(REDO))

# FR-2, edit F5: match secondary rows' references (OpenAlex search, OPENALEX_API_KEY only).
extract-resolve: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(EXTRACT_RW) $(IMAGE) python -m paperc.extract resolve

# FR-4, FR-10, AC-4: rows, final list, exclusions, PRISMA full-text stage, sources.csv, coverage (tool mode).
extract-rows: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(FINAL_RW) $(IMAGE) python -m paperc.extract rows
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources coverage --final

# FR-9: collect every code link (tool), then check each once (net, keyless GitHub/GitLab APIs).
code-links: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.codelinks collect
	docker run --rm $(NET_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.codelinks check

# FR-2, edit F5: new papers cited in comparison tables (net: OpenAlex only), then the paid screen (Vijay's OK),
# Vijay's sheet (git-ignored) and its import. Their free copies: `make fetch-oa LIST=screen/secondary-decisions.csv`.
secondary-candidates: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(OPENALEX_ENV) $(FINAL_RW) $(IMAGE) python -m paperc.secondary candidates

secondary-screen: dirs ensure-image
	docker run --rm $(MODEL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.secondary screen

secondary-sheet: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.secondary sheet

secondary-import: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SCREEN_RW) $(IMAGE) python -m paperc.secondary import

# Dec 14: the thesis rule was tightened mid-run; recheck the theses kept so far (tool mode, no network).
recheck-theses: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(SOURCES_RW) $(IMAGE) python -m paperc.sources recheck-theses
	@$(MAKE) --no-print-directory sources

# Edit F2: log the chat's title-search records and download the accepted URLs (net, no OpenRouter key).
web-ingest: dirs ensure-image
	@test -n "$(FILES)" || { echo "usage: make web-ingest FILES='build/web/result-01.jsonl ...'"; exit 2; }
	docker run --rm $(NET_FLAGS) $(FETCH_ENV) $(SOURCES_RW) $(IMAGE) python -m paperc.sources web-ingest $(FILES)
	@$(MAKE) --no-print-directory sources

# PRD-05: blind verification (tool mode, no network). The sheet, plan and key go to audit/; the key
# (AI values) is git-ignored and never printed. Scoring and apply read the README gate checklist
# (mounted read-only) and refuse until C3 is ticked (FR-3).
AUDIT_RW = -v "$(CURDIR)/audit":/work/audit
README_RO = -v "$(CURDIR)/../README.md":/paperc/README.md:ro -e PAPERC_README=/paperc/README.md

audit-sheet: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT_RW) $(IMAGE) python -m paperc.audit sheet

audit-check: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.audit check

audit-score: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT_RW) $(README_RO) $(IMAGE) python -m paperc.audit score

audit-apply: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT_RW) $(EXTRACT_RW) $(README_RO) $(IMAGE) python -m paperc.audit apply

audit-apply-check: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(README_RO) $(IMAGE) python -m paperc.audit apply --check

# PRD-06: re-synthesis flow. Everything Paper B reuses is in flow/ (FR-0). Tool mode writes only
# to resynth/; net mode (flow-fetch) writes only to designs/ and build/flow-fetch/ (edit R1).
RESYNTH_RW = -v "$(CURDIR)/resynth":/work/resynth
DESIGNS_RW = -v "$(CURDIR)/designs":/work/designs
DESIGN_IDS = $(sort $(patsubst designs/%/design.yaml,%,$(wildcard designs/*/design.yaml)))

flow-fetch: dirs ensure-image
	docker run --rm $(NET_FLAGS) $(DESIGNS_RW) $(IMAGE) python flow/fetch.py designs

flow-test: dirs ensure-image
	@mkdir -p resynth
	@docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m pytest -q -p no:cacheprovider --basetemp=/scratch/pt flow/tests tests/test_resynth_rank.py'

resynth: dirs ensure-image
	@test -n "$(DESIGN)" || { echo "usage: make resynth DESIGN=<id>"; exit 2; }
	@mkdir -p resynth
	docker run --rm $(TOOL_FLAGS) $(RESYNTH_RW) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python flow/resynth.py run designs/$(DESIGN) --out resynth/$(DESIGN)'

# Designs run in parallel (JOBS at a time); each run is single-threaded with fixed seeds, so the
# results do not depend on JOBS (AC-3).
JOBS ?= 4
resynth-all: dirs ensure-image
	@mkdir -p resynth
	@$(MAKE) --no-print-directory -j$(JOBS) $(addprefix resynth-one-,$(DESIGN_IDS))
	@$(MAKE) --no-print-directory resynth-rank

resynth-one-%:
	@$(MAKE) --no-print-directory resynth DESIGN=$* > build/resynth-$*.log 2>&1 || { tail -5 build/resynth-$*.log; exit 1; }
	@tail -1 build/resynth-$*.log

resynth-rank: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(RESYNTH_RW) $(IMAGE) python -m paperc.resynth_rank

# PRD-04 amendment A5 (Dec 18): lwc_api_compliant for the Ascon rows (one question per paper).
lwc-estimate: dirs ensure-image
	@docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.lwcapi estimate

# PAID (Vijay's own Anthropic key, both budgets checked per batch). Never run without Vijay's OK in chat.
lwc-run: dirs ensure-image
	@test -n "$(LABEL)" || { echo "usage: make lwc-run LABEL=full"; exit 2; }
	docker run --rm $(MODEL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.lwcapi run --label $(LABEL)

lwc-rows: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.lwcapi rows

# PRD-07: analysis (tool mode, no network). The paper repo is mounted read-only only where named.
REFS_RW = -v "$(CURDIR)/refs":/work/refs
RESULTS_RW = -v "$(CURDIR)/results":/work/results
PAPER_RO = -v "$(abspath $(PAPER))":/paper:ro

# FR-7, edit N11: included.bib and the key map from PRD-08, with their SHA-256 in refs/SYNC.json.
sync-bib: dirs ensure-image
	@mkdir -p refs
	docker run --rm $(TOOL_FLAGS) $(REFS_RW) $(PAPER_RO) \
	  -e PAPER_COMMIT="$$(git -C $(PAPER) rev-parse HEAD)$$(git -C $(PAPER) diff --quiet HEAD -- refs || echo -dirty)" \
	  $(IMAGE) python -m paperc.syncbib

# FR-1 - FR-6: every table, figure, the checklist, macros.tex and claims.yaml into results/.
# paper/ is read-only (only paper/claims/spec.yaml is read, when PRD-09 has written it).
analyze: dirs ensure-image
	@mkdir -p results
	docker run --rm $(TOOL_FLAGS) $(RESULTS_RW) $(PAPER_RO) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m paperc.analyze'

# FR-7: comparison table for the filters in ARGS (e.g. ARGS='--cipher PRESENT --where Artix-7').
compare: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.compare $(ARGS)

# PRD-09 edit S17: blind sheets for Vijay (best values, checklist coding); key.json is not opened before he fills them.
AUDIT2_RW = -v "$(CURDIR)/audit":/work/audit
human-sheets: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT2_RW) $(IMAGE) python -m paperc.humancheck sheets
# ... and, once Vijay has filled both sheets, their scores and changes.csv (merged by make analyze).
human-score: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT2_RW) $(IMAGE) python -m paperc.humancheck score $(if $(ROUND),--round $(ROUND))
# Round 3 (Dec 18): the PRINCE paper's held-out unrolled PRESENT/LED areas; score with make human-score ROUND=round3.
# Round 4 (PRD-09 S23): D3 re-read line and D5b keyword-filter sample; Vijay fills both sheets.
human-round4-sheets: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT2_RW) $(IMAGE) python -m paperc.humancheck round4-sheets
human-range-sheet: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(AUDIT2_RW) $(IMAGE) python -m paperc.humancheck range-sheet

# AC-4: every results/tables/*.tex fits the iacrj and iacrcc text width (probes first).
tables-check: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m paperc.tablescheck'

# ----------------------------------------------------------------------------- PRD-10 release
# Edits L1-L14 (Vijay, Dec 18). Nothing here pushes, publishes, mints or uploads: making the repo
# public, GitHub Pages, the Zenodo DOI, the Hugging Face upload and the ePrint preprint are Vijay's.
.PHONY: release-data release-purity release-history release-archive release-hf release-hf-check
DATA_RW = -v "$(CURDIR)/data":/work/data
# FR-3, FR-4 (edit L3): data/ (implementations, papers, resynth; the data card) from paperc.analyze.load.
release-data: dirs ensure-image
	@mkdir -p data
	docker run --rm $(TOOL_FLAGS) $(DATA_RW) $(IMAGE) python -m paperc.release dataset
# FR-7, AC-1: HEAD's tracked tree, a fresh make analyze and a fresh data/ from it (in the container's
# scratch space), then the exclusions, provenance and fresh-output checks.
release-purity: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m paperc.release check --repo /work'
# Edit L2, AC-1b: every commit's tree, by path.
release-history: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.release history --repo /work
# FR-8, edit L6: build/release/<name>-<version>.tar.gz and its SHA-256 (tracked files of HEAD only).
release-archive: dirs ensure-image
	@test -z "$$(git status --porcelain --untracked-files=no)" || { echo "release-archive: commit first (it archives HEAD)" >&2; exit 2; }
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.release archive --repo /work --out /work/build/release
# FR-8, AC-4: the Hugging Face folder and its offline load_dataset test.
release-hf: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.release hf --out /work/build/release/hf
release-hf-check: release-hf
	docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m paperc.release hf-check /work/build/release/hf'
# FR-7, edit L12: a fresh clone has no paper/ repo, so make analyze reads the claims spec and the evidence
# entries it needs (PRD-09 FR-6) from release/paper/, copied here from the paper's last commit, same layout.
release-spec:
	@mkdir -p release/paper/claims release/paper/refs
	@git -C $(PAPER) diff --quiet HEAD -- claims/spec.yaml refs/evidence.yaml || echo "release-spec: note: ../paper has uncommitted changes there; copying its HEAD" >&2
	{ echo "# Copied by make release-spec from paper commit $$(git -C $(PAPER) rev-parse --short HEAD) (PRD-10 FR-7, edit L12); edit the paper's copy, never this one."; \
	  git -C $(PAPER) show HEAD:claims/spec.yaml; } > release/paper/claims/spec.yaml
	{ echo "# Copied by make release-spec from paper commit $$(git -C $(PAPER) rev-parse --short HEAD) (PRD-10 FR-7, edit L12); edit the paper's copy, never this one."; \
	  git -C $(PAPER) show HEAD:refs/evidence.yaml; } > release/paper/refs/evidence.yaml

# FR-8d, edit L7, AC-8: the anonymized review mirror in release/anon/ (git-ignored): HEAD's tracked files,
# rewritten by config/mirror.yaml and .identity.yaml, one commit by "Anonymous" (UTC date). Then, on the
# mirror: anoncheck --review-copy (tree and history), the residue scan, its own tests and a fresh
# make analyze against its results/. It never deletes: move an old export away first.
MIRROR_DAY = $$(date -u +%Y-%m-%dT00:00:00+0000)
MIRROR_RUN = docker run --rm --platform $(PLATFORM) --network none $(HARDEN) -e PAPERC_MODE=tool \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*'
.PHONY: release-spec review-mirror review-mirror-check
review-mirror: dirs ensure-image
	@test -z "$$(git status --porcelain --untracked-files=no)" || { echo "review-mirror: commit first (it exports HEAD)" >&2; exit 2; }
	@test -f .identity.yaml || { echo "review-mirror: .identity.yaml missing (anoncheck needs it)" >&2; exit 2; }
	@mkdir -p release/anon
	$(MIRROR_RUN) -v "$(CURDIR)":/work:ro -v "$(CURDIR)/release/anon":/anon -v "$(CURDIR)/.identity.yaml":/identity.yaml:ro \
	  $(IMAGE) python -m paperc.release mirror --repo /work --out /anon --identity /identity.yaml --day "$(MIRROR_DAY)"
	$(MAKE) review-mirror-check
review-mirror-check: dirs ensure-image
	$(MIRROR_RUN) -v "$(CURDIR)/release/anon":/anon:ro -v "$(CURDIR)/src":/src:ro -e PYTHONPATH=/src \
	  -v "$(CURDIR)/.identity.yaml":/identity.yaml:ro $(IMAGE) python -m paperc.anoncheck --review-copy \
	  --identity /identity.yaml --source /anon --names-allowed 'refs/*.bib' --names-allowed 'docs/data/*.bib' --git /anon \
	  | tee build/review-mirror-anoncheck.txt; test $${PIPESTATUS[0]} -eq 0
	$(MIRROR_RUN) -v "$(CURDIR)/release/anon":/anon:ro -v "$(CURDIR)/src":/src:ro -e PYTHONPATH=/src \
	  -v "$(CURDIR)/config":/cfg:ro $(IMAGE) python -m paperc.release mirror-residue /anon --rules /cfg/mirror.yaml
	$(MIRROR_RUN) -v "$(CURDIR)/release/anon":/work:ro $(IMAGE) bash -c 'mkdir -p $$TMPDIR && cd /work && \
	  python -m pytest -q -p no:cacheprovider tests flow/tests && python -m paperc.release check --repo /work'
	@echo "review-mirror: release/anon/, $$(git -C release/anon ls-files | wc -l | tr -d ' ') files in one commit by Anonymous; Vijay pushes it (edit L14)"

# FR-6b, FR-6c, edit L4: docs/spec.json, docs/data/ and checklist/ from data/, compare.py and results/.
WEB_RW = -v "$(CURDIR)/docs":/work/docs -v "$(CURDIR)/checklist":/work/checklist
.PHONY: web web-test
web: dirs ensure-image
	@mkdir -p docs checklist
	docker run --rm $(TOOL_FLAGS) $(WEB_RW) $(IMAGE) python -m paperc.webpage
# AC-6: docs/compare.js under Node.js against compare.py (fixture filters and the three fixed sets).
web-test: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'mkdir -p $$TMPDIR && python -m pytest -q tests/test_webpage.py'

# FR-5, edit L5, AC-3: the check CI runs on every pull request (contrib/<slug>/ folders).
.PHONY: contrib-check
contrib-check: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.contrib check

# FR-6, FR-8, AC-7: CITATION.cff and .zenodo.json from config/release.yaml; cffconvert --validate.
.PHONY: citation cff-check
CITE_RW = -v "$(CURDIR)/CITATION.cff":/work/CITATION.cff -v "$(CURDIR)/.zenodo.json":/work/.zenodo.json
citation: dirs ensure-image
	@touch CITATION.cff .zenodo.json
	docker run --rm $(TOOL_FLAGS) $(CITE_RW) $(IMAGE) python -m paperc.release citation
cff-check: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(IMAGE) bash -c 'cd /work && cffconvert --validate -i CITATION.cff'

# FR-9: release/outreach.md from the paper's fetched BibTeX, the designs and the re-synthesis results.
.PHONY: outreach
outreach: dirs ensure-image
	@mkdir -p release && touch release/outreach.md
	docker run --rm $(TOOL_FLAGS) $(PAPER_RO) -v "$(CURDIR)/release/outreach.md":/work/release/outreach.md $(IMAGE) python -m paperc.release outreach

# PRD-04 amendment A9 (Dec 18; Vijay's OK in chat, up to $2.58): quotes for values extracted without one.
.PHONY: prov-estimate prov-run prov-rows
prov-estimate: dirs ensure-image
	@docker run --rm $(TOOL_FLAGS) $(IMAGE) python -m paperc.provask estimate
# PAID (Vijay's own Anthropic key, both budgets checked per batch). Never run without Vijay's OK in chat.
prov-run: dirs ensure-image
	@test -n "$(LABEL)" || { echo "usage: make prov-run LABEL=full"; exit 2; }
	docker run --rm $(MODEL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.provask run --label $(LABEL)
prov-rows: dirs ensure-image
	docker run --rm $(TOOL_FLAGS) $(EXTRACT_RW) $(IMAGE) python -m paperc.provask rows
