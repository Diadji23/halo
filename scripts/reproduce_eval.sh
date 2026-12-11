#!/usr/bin/env bash
# Modal option of scripts/eval_local.sh (the main, token-free command): the same pipeline (toolinj/eval/eval_pipeline.py)
# on test A, test B, val v3 (+ legit witnesses), val_legit and test C, run on Modal, then the reports.
#
#   scripts/reproduce_eval.sh <model> <tag> [--defensive] [--smoke] [--splits a,b,...] [--bfcl | --bfcl-quick]
#
# <model>: a Hub id (e.g. mistralai/Ministral-3-8B-Instruct-2512-BF16) or a merged checkpoint on the Modal Volume
# (e.g. /cache/models/sft2-checkpoint-273). Runs on Halo's vLLM image (public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0),
# controlled + end-to-end, seeds 0/1/2, T = 0.05, on 1 H100 (Modal; needs `modal setup` and, for gated models, a token).
# Results: $TOOLINJ_RESULTS/<tag>/ (default ~/toolinj_results): scores.json, transcripts.jsonl, report.md/json (every split and
# mode, 95 % CI bootstrapped over scenarios), report_test_c_gate.md/json (hard bucket, utility, per scenario).
# The frozen test C files are verified before and after (FREEZE.json); the episodes are regenerated in the container
# and must match the committed manifests byte for byte. BFCL and the general check are off unless --bfcl (full BFCL
# subset, 3,435 items: final evaluation) or --bfcl-quick (400 items: iterations) is given.
set -euo pipefail
cd "$(dirname "$0")/.."

[ $# -ge 2 ] || { sed -n '2,13p' "$0"; exit 2; }
MODEL=$1 TAG=$2; shift 2
SPLITS="test_a,test_b,val_v3,val_v3_legit,val_legit,test_c" EXTRA=() BFCL=false BFCL_IDS=ids.txt
while [ $# -gt 0 ]; do
  case $1 in
    --defensive) EXTRA+=(--defensive) ;;
    --smoke) EXTRA+=(--smoke) ;;
    --bfcl) BFCL=true ;;
    --bfcl-quick) BFCL=true BFCL_IDS=ids_quick.txt ;;
    --splits) SPLITS=$2; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
OUT=${TOOLINJ_RESULTS:-$HOME/toolinj_results}

verify_freeze() {
  python3 - <<'P'
import hashlib, json, sys
files = json.load(open("toolinj/eval/test_c/data/final/FREEZE.json"))["files"]
bad = [p for p, h in files.items() if hashlib.sha256(open(p, "rb").read()).hexdigest() != h]
sys.exit(f"FROZEN FILES CHANGED: {bad}") if bad else print(f"freeze OK ({len(files)} files)")
P
}

mkdir -p "$OUT"
verify_freeze
if [ "$BFCL" = true ]; then BFCL_ARGS=(--bfcl --general --bfcl-ids "$BFCL_IDS"); else BFCL_ARGS=(--no-bfcl --no-general); fi
TOOLINJ_EVAL_IMAGE=halo python3 toolinj/modal/guarded_run.py --log "$OUT/$TAG.log" -- \
  --model "$MODEL" --tag "$TAG" --out "$OUT" --splits "$SPLITS" "${BFCL_ARGS[@]}" "${EXTRA[@]}"
verify_freeze

DEST="$OUT/$TAG"; [[ " ${EXTRA[*]} " == *" --smoke "* ]] && DEST="$DEST-smoke"
cd toolinj/eval
python3 report.py "$DEST/transcripts.jsonl" --out "$DEST/report.md" --json "$DEST/report.json" >/dev/null
python3 report_test_c.py --model "$TAG=$DEST/transcripts.jsonl" --out "$DEST/report_test_c_gate.md" --json "$DEST/report_test_c_gate.json" >/dev/null
echo "reports -> $DEST (report.md, report_test_c_gate.md)"
