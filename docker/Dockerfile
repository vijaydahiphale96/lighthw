# syntax=docker/dockerfile:1
# PRD-01 FR-2: one pinned image for every Paper C step. Build with `make image`.
# Adapted from paper-a/harness/docker/Dockerfile (see REUSED.md).
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG BASE_IMAGE
ARG TARGETARCH
ARG OSSCAD_DATE
ARG OSSCAD_SHA256
ARG NODE_VERSION
ARG NODE_SHA256_ARM64
ARG NANGATE_COMMIT
ARG NANGATE_LIB_SHA256
ARG NANGATE_LICENSE_SHA256
ARG IACRJ_SHA256
ARG IACRCC_SHA256
ARG GHDL_VERSION
ARG GHDL_SHA256
ARG GHDL_PLUGIN_COMMIT
ARG GHDL_PLUGIN_SHA256

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN test "$TARGETARCH" = "arm64" || { echo "PRD-01 FR-2: linux/arm64 only" >&2; exit 1; }

# APT from a dated snapshot (as Paper A): trust roots first from the base sources, then
# every package moves to its snapshot version, so the result depends only on the date.
COPY docker/apt-snapshot.txt /opt/paperc/apt-snapshot.txt
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean \
 && printf 'Acquire::Retries "20";\nAcquire::http::Timeout "60";\nAcquire::https::Timeout "60";\nBinary::apt::APT::Keep-Downloaded-Packages "true";\n' \
      > /etc/apt/apt.conf.d/80paperc \
 && apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends ca-certificates \
 && D="$(cat /opt/paperc/apt-snapshot.txt)" \
 && rm -f /etc/apt/sources.list /etc/apt/sources.list.d/* \
 && printf 'Types: deb\nURIs: https://snapshot.ubuntu.com/ubuntu/%s\nSuites: noble noble-updates noble-security\nComponents: main universe\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' "$D" \
      > /etc/apt/sources.list.d/snapshot.sources \
 && printf 'Package: *\nPin: origin snapshot.ubuntu.com\nPin-Priority: 1001\n' > /etc/apt/preferences.d/snapshot \
 && rm -rf /var/lib/apt/lists/* \
 && apt-get update -qq \
 && apt-get -y -qq --allow-downgrades dist-upgrade \
 && apt-get install -y -qq --no-install-recommends \
      make git curl jq xz-utils unzip libatomic1 \
      python3.12 python3.12-venv \
      poppler-utils \
 && rm -rf /var/lib/apt/lists/*

# FR-2, edit E7: TeX Live 2023 from the same snapshot (tectonic's bundle is too old for the
# IACR classes and can't run biber). fonts-extra is for ccicons (doclicense, \license{}).
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-pictures \
      texlive-bibtex-extra biber texlive-fonts-recommended texlive-fonts-extra \
      texlive-plain-generic latexmk lmodern cm-super \
 && rm -rf /var/lib/apt/lists/*

# Python venvs from hashed locks. cffconvert has its own (it pins jsonschema 3.2).
COPY docker/requirements.lock docker/cff-requirements.lock /opt/paperc/
RUN python3.12 -m venv /opt/paperc/venv \
 && /opt/paperc/venv/bin/pip install --no-cache-dir --require-hashes --no-deps -r /opt/paperc/requirements.lock \
 && /opt/paperc/venv/bin/pip check \
 && python3.12 -m venv /opt/paperc/cff-venv \
 && /opt/paperc/cff-venv/bin/pip install --no-cache-dir --require-hashes --no-deps -r /opt/paperc/cff-requirements.lock \
 && /opt/paperc/cff-venv/bin/pip check \
 && ln -s /opt/paperc/cff-venv/bin/cffconvert /usr/local/bin/cffconvert

# OSS CAD Suite (pinned dated release): iverilog, verilator, yosys, nextpnr, ghdl, ghdl plugin.
RUN curl -fsSL --retry 5 -o /tmp/osscad.tgz \
      "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/${OSSCAD_DATE}/oss-cad-suite-linux-arm64-${OSSCAD_DATE//-/}.tgz" \
 && echo "${OSSCAD_SHA256}  /tmp/osscad.tgz" | sha256sum -c - \
 && tar -xzf /tmp/osscad.tgz -C /opt && rm /tmp/osscad.tgz \
 && echo "${OSSCAD_DATE}" > /opt/oss-cad-suite/PAPERC_RELEASE

# FR-2: GHDL and the GHDL Yosys plugin from pinned source (the arm64 OSS CAD Suite has neither).
# GHDL 6.1.0 with the LLVM 18 backend (GNAT, LLVM and clang from the APT snapshot); the plugin
# is built against OSS CAD Suite's Yosys and installed where `yosys -m ghdl` finds it.
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends gnat g++ zlib1g-dev llvm-18-dev clang-18 \
 && rm -rf /var/lib/apt/lists/* \
 && cd /tmp && curl -fsSL --retry 5 -o ghdl.tgz \
      "https://github.com/ghdl/ghdl/archive/refs/tags/${GHDL_VERSION}.tar.gz" \
 && echo "${GHDL_SHA256}  ghdl.tgz" | sha256sum -c - \
 && tar -xzf ghdl.tgz && mkdir ghdl-build && cd ghdl-build \
 && ../ghdl-${GHDL_VERSION#v}/configure --prefix=/opt/ghdl --with-llvm-config=llvm-config-18 CXX=clang++-18 >/dev/null \
 && make -j"$(nproc)" >/dev/null && make install >/dev/null \
 && cd /tmp && curl -fsSL --retry 5 -o plugin.tgz \
      "https://github.com/ghdl/ghdl-yosys-plugin/archive/${GHDL_PLUGIN_COMMIT}.tar.gz" \
 && echo "${GHDL_PLUGIN_SHA256}  plugin.tgz" | sha256sum -c - \
 && tar -xzf plugin.tgz && cd ghdl-yosys-plugin-${GHDL_PLUGIN_COMMIT} \
 && make YOSYS_CONFIG=/opt/oss-cad-suite/bin/yosys-config GHDL=/opt/ghdl/bin/ghdl >/dev/null \
 && cp ghdl.so /opt/oss-cad-suite/share/yosys/plugins/ghdl.so \
 && echo "${GHDL_PLUGIN_COMMIT}" > /opt/ghdl/PLUGIN_COMMIT \
 && cd / && rm -rf /tmp/ghdl.tgz /tmp/ghdl-* /tmp/plugin.tgz /tmp/ghdl-yosys-plugin-*

# Node.js (pinned LTS), only for PRD-10's web page test.
RUN curl -fsSL --retry 5 -o /tmp/node.tar.xz \
      "https://nodejs.org/dist/${NODE_VERSION}/node-${NODE_VERSION}-linux-arm64.tar.xz" \
 && echo "${NODE_SHA256_ARM64}  /tmp/node.tar.xz" | sha256sum -c - \
 && mkdir -p /opt/node && tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1 && rm /tmp/node.tar.xz

# FR-2b: Nangate45 liberty (FreePDK45) with its licence, from OpenROAD-flow-scripts at a fixed commit.
RUN B="https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/${NANGATE_COMMIT}/flow/platforms/nangate45" \
 && mkdir -p /opt/paperc/lib/nangate45 && cd /opt/paperc/lib/nangate45 \
 && curl -fsSL --retry 5 -o NangateOpenCellLibrary_typical.lib "$B/lib/NangateOpenCellLibrary_typical.lib" \
 && curl -fsSL --retry 5 -o LICENSE "$B/LICENSE" \
 && printf '%s  NangateOpenCellLibrary_typical.lib\n%s  LICENSE\n' "$NANGATE_LIB_SHA256" "$NANGATE_LICENSE_SHA256" | sha256sum -c - \
 && echo "${NANGATE_COMMIT}" > COMMIT

# FR-2b, edit E5: IACR classes (iacrj for TCHES 2027/3 and later, iacrcc for CiC), pinned zips.
# The unzipped folders (with the official templates) stay in /opt/paperc/tex; the class and
# style files also go into TEXMFLOCAL so any document finds them.
RUN mkdir -p /opt/paperc/tex && cd /opt/paperc/tex \
 && curl -fsSL --retry 5 -o iacrj.zip https://publish.iacr.org/iacrj.zip \
 && curl -fsSL --retry 5 -o iacrcc.zip https://publish.iacr.org/iacrcc.zip \
 && printf '%s  iacrj.zip\n%s  iacrcc.zip\n' "$IACRJ_SHA256" "$IACRCC_SHA256" | sha256sum -c - \
 && unzip -q iacrj.zip && unzip -q iacrcc.zip && rm iacrj.zip iacrcc.zip \
 && mkdir -p /usr/local/share/texmf/tex/latex/iacrj /usr/local/share/texmf/tex/latex/iacrcc \
 && cp iacrj/iacrj.cls iacrj/metacapture.sty /usr/local/share/texmf/tex/latex/iacrj/ \
 && cp iacrcc/iacrcc.cls /usr/local/share/texmf/tex/latex/iacrcc/ \
 && mktexlsr /usr/local/share/texmf >/dev/null

# FR-2b/FR-7, edit E7: build each warm-up file once at build time, so a class that doesn't
# load fails the build early. check-env builds them again offline in tool mode.
COPY docker/latex-warm-*.tex /opt/paperc/warm/
RUN mkdir -p /tmp/warm && cd /tmp/warm && cp /opt/paperc/warm/*.tex . \
 && for f in latex-warm-*.tex; do latexmk -pdf -interaction=nonstopmode -halt-on-error "$f" >/dev/null \
      || { grep -E '^!' "${f%.tex}.log"; exit 1; }; done \
 && cd / && rm -rf /tmp/warm

# Non-root user for every run; the repo is mounted at /work.
RUN (userdel -r ubuntu 2>/dev/null || true) \
 && useradd -u 1000 -m -s /bin/bash paperc \
 && git config --system safe.directory '*'

ENV PATH=/opt/paperc/venv/bin:/opt/oss-cad-suite/bin:/opt/ghdl/bin:/opt/node/bin:$PATH \
    LD_LIBRARY_PATH=/opt/ghdl/lib \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/work/src \
    PAPERC_LIB_NANGATE45=/opt/paperc/lib/nangate45/NangateOpenCellLibrary_typical.lib \
    PAPERC_TEX=/opt/paperc/tex \
    MPLCONFIGDIR=/scratch/mpl HOME=/scratch/home TMPDIR=/scratch/tmp

# FR-3, edit E3: toolchain manifest with no date and no digest, so a rebuild diffs clean.
COPY docker/write_toolchain.py /opt/paperc/write_toolchain.py
RUN TMPDIR=/tmp HOME=/tmp BASE_IMAGE="$BASE_IMAGE" TARGETARCH="$TARGETARCH" \
    GHDL_VERSION="$GHDL_VERSION" GHDL_PLUGIN_COMMIT="$GHDL_PLUGIN_COMMIT" \
    OSSCAD_DATE="$OSSCAD_DATE" OSSCAD_SHA256="$OSSCAD_SHA256" NODE_VERSION="$NODE_VERSION" \
    NANGATE_COMMIT="$NANGATE_COMMIT" NANGATE_LIB_SHA256="$NANGATE_LIB_SHA256" \
    IACRJ_SHA256="$IACRJ_SHA256" IACRCC_SHA256="$IACRCC_SHA256" \
    /opt/paperc/venv/bin/python /opt/paperc/write_toolchain.py > /opt/paperc/toolchain.json \
 && /opt/paperc/venv/bin/python -c "import json;json.load(open('/opt/paperc/toolchain.json'))"

COPY docker/entrypoint.sh /opt/paperc/entrypoint.sh
ENTRYPOINT ["/opt/paperc/entrypoint.sh"]
USER paperc
WORKDIR /work
