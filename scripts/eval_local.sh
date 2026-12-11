#!/usr/bin/env bash
# One-command evaluation on one local GPU, in Halo's public vLLM image, with no token: test A, test B, val v3 (+ legit
# witnesses), val_legit and test C, controlled + end-to-end, seeds 0/1/2, T = 0.05, then the reports.
#
#   bash scripts/eval_local.sh <model> <tag> [--defensive] [--smoke] [--splits a,b,...] [--bfcl | --bfcl-quick]
#
# <model>: a public Hub id (e.g. mistralai/Ministral-3-8B-Instruct-2512-BF16) or a local merged checkpoint directory.
# Run it on the host from the root of a clean checkout: it starts public.ecr.aws/whitecircle/halo:vllm-0.32.0 with
# docker (1 GPU) and runs itself inside; inside that image it runs directly. It checks the frozen test C files
# (FREEZE.json) before and after, regenerates every episode and requires it to match the committed manifests byte for
# byte, and checks the prompt rendering before it downloads the weights. Outputs: $TOOLINJ_RESULTS/<tag>/ (default
# /tmp/toolinj_results), outside the repository; weights are cached in $TOOLINJ_RESULTS/hf.
# The default command installs nothing. --bfcl (full BFCL subset, 3,435 items) and --bfcl-quick (400 items) add BFCL
# and the general check, which need bfcl-eval and lm-eval: they create two venvs under $TOOLINJ_RESULTS/venvs from
# public PyPI the first time.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=public.ecr.aws/whitecircle/halo:vllm-0.32.0
[ $# -ge 2 ] || { sed -n '2,16p' "$0"; exit 2; }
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

if ! python3 -c "import vllm" 2>/dev/null; then
  # On the host: run this script again inside Halo's vLLM image, with the checkout read-only and no host environment.
  MOUNTS=(-v "$PWD:/workspace:ro" -v "$OUT:$OUT")
  if [ -d "$MODEL" ]; then MODEL=$(cd "$MODEL" && pwd); MOUNTS+=(-v "$MODEL:$MODEL:ro"); fi
  exec docker run --rm --gpus '"device=0"' --ipc=host --shm-size=16g "${MOUNTS[@]}" -w /workspace \
    -e TOOLINJ_RESULTS="$OUT" --entrypoint bash "$IMAGE" scripts/eval_local.sh "$MODEL" "$TAG" "${ARGS[@]}"
fi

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
