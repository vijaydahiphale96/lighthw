#!/usr/bin/env bash
# PRD-10 FR-2, AC-2, edit L12: from a fresh clone, rebuild every table and figure (and the macros,
# the claims file and the dataset files) from the released data, with no network and no keys, and
# check that they are byte for byte the committed ones.
#
#   scripts/reproduce.sh            needs Docker and the image `paperc:dev` (`make image`, network once)
#
# The analysis runs in the image in tool mode (--network none, the repo read-only). Its outputs go
# to a new folder under build/; nothing in the repository is changed or deleted.
set -euo pipefail
cd "$(dirname "$0")/.."
IMAGE="${IMAGE:-paperc:dev}"

command -v docker >/dev/null || { echo "reproduce: Docker is needed" >&2; exit 2; }
docker image inspect "$IMAGE" >/dev/null 2>&1 || {
  echo "reproduce: image $IMAGE not found; build it once with: make image (needs the network)" >&2; exit 2; }

mkdir -p build
OUT="$(mktemp -d build/reproduce.XXXXXX)"
echo "reproduce: outputs in $OUT"
docker run --rm --platform linux/arm64 --network none --read-only --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /scratch:rw,exec,size=4g,mode=1777 \
  -e HOME=/scratch/home -e MPLCONFIGDIR=/scratch/mpl -e TMPDIR=/scratch/tmp -e PAPERC_MODE=tool \
  -v "$PWD":/work:ro -v "$PWD/$OUT":/out "$IMAGE" bash -c '
    set -e; mkdir -p "$TMPDIR"
    spec=/work/release/paper/claims/spec.yaml
    python -m paperc.analyze --out /out/results $( [ -f "$spec" ] && echo --spec "$spec" )
    python -m paperc.release dataset --out /out/data'

status=0
for d in results data; do
  if diff -rq "$d" "$OUT/$d"; then
    echo "reproduce: $d/ IDENTICAL ($(find "$d" -type f | wc -l | tr -d " ") files)"
  else
    echo "reproduce: $d/ DIFFERS (see above)"; status=1
  fi
done
exit $status
