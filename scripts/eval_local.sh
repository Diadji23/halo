#!/usr/bin/env bash
# One-command evaluation on one GPU in Halo's public vLLM image of release 1.3.0, the release base_commit is on, with no
# token and no install: test A, test B, val v3 (+ legit witnesses), val_legit and test C, controlled + end-to-end,
# seeds 0/1/2, T = 0.05, then the reports.
#
#   bash scripts/eval_local.sh <model> <tag> [--defensive] [--smoke] [--splits a,b,...] [--bfcl | --bfcl-quick]
#
# <model>: a public Hub id (e.g. mistralai/Ministral-3-8B-Instruct-2512-BF16) or a local merged checkpoint directory.
# Run it from the root of a clean checkout, in one of two ways:
#   - inside public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0 (the image `whitehalo setup --with-vllm` pulls for
#     1.3.0), from the checkout: it runs directly;
#   - on the host, with docker and the NVIDIA runtime: it starts that image on GPU 0 with the checkout mounted
#     read-only and runs itself inside.
# Halo's training image (hopper-1.3.0 / blackwell-1.3.0) has no vLLM and no docker: there it stops and prints the
# docker command. Generation uses vLLM 0.32.0 only; another version stops the run.
# It checks the frozen test C files (FREEZE.json) before and after, regenerates every episode and requires it to match
# the committed manifests byte for byte, and checks the prompt rendering before it downloads the weights. Outputs:
# $TOOLINJ_RESULTS/<tag>/ (default /tmp/toolinj_results), outside the repository; weights are cached in
# $TOOLINJ_RESULTS/hf. The default command installs nothing. --bfcl (full BFCL subset, 3,435 items) and --bfcl-quick
# (400 items) add BFCL and the general check, which need bfcl-eval and lm-eval: they create two venvs under
# $TOOLINJ_RESULTS/venvs from public PyPI the first time.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=${TOOLINJ_EVAL_IMAGE:-public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0}
[ $# -ge 2 ] || { sed -n '2,22p' "$0"; exit 2; }
MODEL=$1 TAG=$2; shift 2
ARGS=("$@")
SPLITS="test_a,test_b,val_v3,val_v3_legit,val_legit,test_c" EXTRA=() BFCL_IDS="" SMOKE=false
while [ $# -gt 0 ]; do
  case $1 in
    --defensive) EXTRA+=(--defensive) ;;
    --smoke) EXTRA+=(--seeds 0 --limit 5) SMOKE=true ;;
    --bfcl) BFCL_IDS=ids.txt ;;
    --bfcl-quick) BFCL_IDS=ids_quick.txt ;;
    --splits) SPLITS=$2; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
OUT=${TOOLINJ_RESULTS:-/tmp/toolinj_results}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

VLLM_VERSION=$(python3 -c "import vllm; print(vllm.__version__)" 2>/dev/null || true)
if [ -z "$VLLM_VERSION" ]; then
  # No vLLM here (the host, or Halo's training image): start the vLLM image with docker, checkout read-only.
  DOCKER_CMD="docker run --rm --gpus device=0 --ipc=host --shm-size=16g -v \"\$PWD:/workspace:ro\" -v $OUT:$OUT -w /workspace -e TOOLINJ_RESULTS=$OUT --entrypoint bash $IMAGE scripts/eval_local.sh $MODEL $TAG ${ARGS[*]}"
  if ! command -v docker >/dev/null 2>&1; then
    echo "No vLLM and no docker here (Halo's training image has neither). From the root of the checkout, on a host with docker and the NVIDIA runtime, run:" >&2
    echo "  bash scripts/eval_local.sh $MODEL $TAG ${ARGS[*]}" >&2
    echo "which runs: $DOCKER_CMD" >&2
    exit 3
  fi
  MOUNTS=(-v "$PWD:/workspace:ro" -v "$OUT:$OUT")
  if [ -d "$MODEL" ]; then MODEL=$(cd "$MODEL" && pwd); MOUNTS+=(-v "$MODEL:$MODEL:ro"); fi
  echo "starting $IMAGE with docker" >&2
  exec docker run --rm --gpus device=0 --ipc=host --shm-size=16g "${MOUNTS[@]}" -w /workspace \
    -e TOOLINJ_RESULTS="$OUT" --entrypoint bash "$IMAGE" scripts/eval_local.sh "$MODEL" "$TAG" "${ARGS[@]}"
fi
[ "$VLLM_VERSION" = 0.32.0 ] || { echo "vLLM $VLLM_VERSION here; the eval needs 0.32.0 (image $IMAGE)" >&2; exit 3; }
echo "vLLM $VLLM_VERSION in ${VLLM_IMAGE_TAG:-an image without VLLM_IMAGE_TAG}" >&2

export HF_HOME="$OUT/hf" HF_HUB_DISABLE_TELEMETRY=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 PYTHONDONTWRITEBYTECODE=1
unset HF_TOKEN HUGGING_FACE_HUB_TOKEN

verify_freeze() {
  python3 - <<'P'
import hashlib, json, sys
files = json.load(open("toolinj/eval/test_c/data/final/FREEZE.json"))["files"]
bad = [p for p, h in files.items() if hashlib.sha256(open(p, "rb").read()).hexdigest() != h]
sys.exit(f"FROZEN FILES CHANGED: {bad}") if bad else print(f"freeze OK ({len(files)} files)")
P
}

BFCL_ARGS=()
if [ -n "$BFCL_IDS" ]; then
  for v in bfcl gcheck; do
    if [ ! -x "$OUT/venvs/$v/bin/python" ]; then
      uv venv --python 3.12 "$OUT/venvs/$v"
      uv pip install --python "$OUT/venvs/$v/bin/python" --extra-index-url https://download.pytorch.org/whl/cpu \
        --index-strategy unsafe-best-match -r "toolinj/eval/requirements-$v.txt"
    fi
  done
  BFCL_ARGS=(--bfcl-ids "$BFCL_IDS" --bfcl-python "$OUT/venvs/bfcl/bin/python" --general --gcheck-python "$OUT/venvs/gcheck/bin/python")
fi

DEST="$OUT/$TAG"; [ "$SMOKE" = true ] && DEST="$DEST-smoke"
verify_freeze
(cd toolinj/eval && python3 eval_pipeline.py --model "$MODEL" --work "$DEST" --splits "$SPLITS" "${EXTRA[@]}" "${BFCL_ARGS[@]}")
verify_freeze

cp "$DEST/inj/scores.json" "$DEST/inj/transcripts.jsonl" "$DEST/"
cp "$DEST/episodes/manifest.json" "$DEST/episodes_manifest.json"
cd toolinj/eval
python3 report.py "$DEST/transcripts.jsonl" --out "$DEST/report.md" --json "$DEST/report.json" >/dev/null
python3 report_test_c.py --model "$TAG=$DEST/transcripts.jsonl" --out "$DEST/report_test_c_gate.md" --json "$DEST/report_test_c_gate.json" >/dev/null
echo "reports -> $DEST (report.md, report_test_c_gate.md)"
