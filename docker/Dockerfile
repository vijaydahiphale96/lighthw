# syntax=docker/dockerfile:1
# PRD-01 FR-2: one pinned image for every Paper C step. Build with `make image`.
# Adapted from paper-a/harness/docker/Dockerfile (see REUSED.md).
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG BASE_IMAGE
ARG TARGETARCH
ARG TECTONIC_VERSION
ARG TECTONIC_SHA256_ARM64
ARG OSSCAD_DATE
ARG OSSCAD_SHA256
ARG NODE_VERSION
ARG NODE_SHA256_ARM64
ARG NANGATE_COMMIT
ARG NANGATE_LIB_SHA256
ARG NANGATE_LICENSE_SHA256
ARG IACRJ_SHA256
ARG IACRCC_SHA256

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
      make git curl jq xz-utils unzip \
      python3.12 python3.12-venv \
      poppler-utils \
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
RUN mkdir -p /opt/paperc/tex && cd /opt/paperc/tex \
 && curl -fsSL --retry 5 -o iacrj.zip https://publish.iacr.org/iacrj.zip \
 && curl -fsSL --retry 5 -o iacrcc.zip https://publish.iacr.org/iacrcc.zip \
 && printf '%s  iacrj.zip\n%s  iacrcc.zip\n' "$IACRJ_SHA256" "$IACRCC_SHA256" | sha256sum -c - \
 && unzip -q iacrj.zip && unzip -q iacrcc.zip && rm iacrj.zip iacrcc.zip

# tectonic (pinned binary); the cache is warmed with both classes plus booktabs so tool mode
# builds offline (Paper A PRD-01 edit E2 lesson). Classes are found with -Z search-path.
ENV TECTONIC_CACHE_DIR=/opt/paperc/tectonic-cache
COPY docker/tectonic-warm-*.tex /opt/paperc/warm/
RUN curl -fsSL --retry 5 -o /tmp/t.tgz \
      "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-aarch64-unknown-linux-musl.tar.gz" \
 && echo "${TECTONIC_SHA256_ARM64}  /tmp/t.tgz" | sha256sum -c - \
 && tar -xzf /tmp/t.tgz -C /usr/local/bin tectonic && rm /tmp/t.tgz \
 && mkdir -p /tmp/warm && cd /tmp/warm && cp /opt/paperc/warm/*.tex . \
 && for f in tectonic-warm-*.tex; do \
      tectonic -X compile -Z search-path=/opt/paperc/tex/iacrj -Z search-path=/opt/paperc/tex/iacrcc "$f" || exit 1; done \
 && cd / && rm -rf /tmp/warm && chmod -R a+rX /opt/paperc/tectonic-cache

# Non-root user for every run; the repo is mounted at /work.
RUN (userdel -r ubuntu 2>/dev/null || true) \
 && useradd -u 1000 -m -s /bin/bash paperc \
 && git config --system safe.directory '*'

ENV PATH=/opt/paperc/venv/bin:/opt/oss-cad-suite/bin:/opt/node/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/work/src \
    PAPERC_LIB_NANGATE45=/opt/paperc/lib/nangate45/NangateOpenCellLibrary_typical.lib \
    PAPERC_TEX=/opt/paperc/tex \
    MPLCONFIGDIR=/scratch/mpl HOME=/scratch/home TMPDIR=/scratch/tmp

# FR-3, edit E3: toolchain manifest with no date and no digest, so a rebuild diffs clean.
COPY docker/write_toolchain.py /opt/paperc/write_toolchain.py
RUN BASE_IMAGE="$BASE_IMAGE" TARGETARCH="$TARGETARCH" TECTONIC_VERSION="$TECTONIC_VERSION" \
    OSSCAD_DATE="$OSSCAD_DATE" OSSCAD_SHA256="$OSSCAD_SHA256" NODE_VERSION="$NODE_VERSION" \
    NANGATE_COMMIT="$NANGATE_COMMIT" NANGATE_LIB_SHA256="$NANGATE_LIB_SHA256" \
    IACRJ_SHA256="$IACRJ_SHA256" IACRCC_SHA256="$IACRCC_SHA256" \
    /opt/paperc/venv/bin/python /opt/paperc/write_toolchain.py > /opt/paperc/toolchain.json \
 && /opt/paperc/venv/bin/python -c "import json;json.load(open('/opt/paperc/toolchain.json'))"

COPY docker/entrypoint.sh /opt/paperc/entrypoint.sh
ENTRYPOINT ["/opt/paperc/entrypoint.sh"]
USER paperc
WORKDIR /work
