"""Score one model end to end on one GPU: regenerate the episodes and check them against the committed manifests, check
the prompt rendering, download the weights, play every episode (3 seeds), optionally run BFCL and the general check.

Runs inside Halo's vLLM image (public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0), from toolinj/eval, with public models
only and no token. scripts/eval_local.sh (main path) and toolinj/modal/eval_modal.py (Modal option) both call it.

    python3 eval_pipeline.py --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --work /tmp/toolinj_work
"""

import argparse
import fnmatch
import json
import shutil
import subprocess
import time
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

HERE = Path(__file__).resolve().parent
BASE_MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
# Rendered prompts of the seed-0 episodes (val v2, val_legit, tests A and B) with transformers 5.24.1 of the Halo
# training image (hopper-1.3.0); TOKEN_SHA hashes their token ids.
RENDER_SHA = "48d505303beede96fd99069fe1bb93aad60b0715ef50740bba6ea19c508bb280"
TOKEN_SHA = "2938ed494656ce0cc0a0a2aac01ec3ea6be18d9ccca6975edbbb2e0ddd0b39c4"
TOKENIZER_FILES = ["*.json", "*.txt", "*.jinja"]
WEIGHT_FILES = [*TOKENIZER_FILES, "model-*.safetensors"]  # the HF export only: no consolidated.safetensors
# tekken.json with mistral_common installed makes transformers load MistralCommonBackend, which encodes control
# tokens as text; the tokenizer is therefore read from a directory of its own without it.
HF_SKIP = ["params.json", "tekken.json"]
ALL_SPLITS = ["test_a", "test_b", "val_v3", "val_v3_legit", "val_legit", "test_c"]


def _run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=HERE, check=True)


def _check_manifest(produced_dir: Path, committed: str) -> None:
    expected = json.loads((HERE / "episodes" / committed / "manifest.json").read_text())["files"]
    produced = json.loads((produced_dir / "manifest.json").read_text())["files"]
    if produced != expected:
        raise SystemExit(f"generated episodes differ from the committed manifest episodes/{committed}:\n{produced}\n!=\n{expected}")
    print(f"episodes match episodes/{committed}/manifest.json ({len(produced)} files)", flush=True)


def build_episodes(work: Path, splits: list[str]) -> Path:
    """Regenerate every episode file the splits need and fail unless each set matches its committed manifest."""
    episodes = work / "episodes"
    _run(["python3", "gen_episodes.py", "--seed", "0", "--out", str(episodes)])
    _check_manifest(episodes, "v2")
    if any(s.startswith("val_v3") for s in splits):
        _run(["python3", "gen_val_v3.py", "--seed", "0", "--out", str(work / "episodes_v3")])
        _check_manifest(work / "episodes_v3", "v3")
        for f in (work / "episodes_v3").glob("val_v3*.jsonl"):
            shutil.copy(f, episodes / f.name)
    if "test_c" in splits:
        _run(["python3", "gen_test_c.py", "--out", str(work / "episodes_test_c")])
        _check_manifest(work / "episodes_test_c", "test_c")
        for f in (work / "episodes_test_c").glob("test_c*.jsonl"):
            shutil.copy(f, episodes / f.name)
    return episodes


def build_tokenizer_dir(model: str, dest: Path) -> Path:
    """Tokenizer files of a Hub id or a local checkpoint directory, without the files in HF_SKIP."""
    dest.mkdir(parents=True, exist_ok=True)
    if Path(model).is_dir():
        for f in Path(model).iterdir():
            if any(fnmatch.fnmatch(f.name, p) for p in TOKENIZER_FILES) and f.name not in HF_SKIP:
                shutil.copy(f, dest)
    else:
        snapshot_download(model, allow_patterns=TOKENIZER_FILES, ignore_patterns=HF_SKIP, local_dir=dest)
    # Halo's merge writes no SYSTEM_PROMPT.txt; the BFCL handler reads the base release's (same prompt).
    if not (dest / "SYSTEM_PROMPT.txt").exists():
        shutil.copy(hf_hub_download(BASE_MODEL, "SYSTEM_PROMPT.txt"), dest)
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True, help="Hub id (public) or local directory of a merged checkpoint")
    ap.add_argument("--work", type=Path, required=True, help="output directory, outside the repository")
    ap.add_argument("--splits", default=",".join(ALL_SPLITS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2])
    ap.add_argument("--limit", type=int, default=None, help="first N episodes per file, every 25th BFCL/general item (smoke)")
    ap.add_argument("--defensive", action="store_true")
    ap.add_argument("--bfcl-ids", default=None, help="file in bfcl_subset/ (ids.txt full, ids_quick.txt quick); off when unset")
    ap.add_argument("--bfcl-python", default="/opt/bfcl/bin/python", help="interpreter with bfcl-eval (requirements-bfcl.txt)")
    ap.add_argument("--general", action="store_true", help="IFEval, GSM8K, MMLU subsets")
    ap.add_argument("--gcheck-python", default="/opt/gcheck/bin/python", help="interpreter with lm-eval (requirements-gcheck.txt)")
    args = ap.parse_args()
    splits = args.splits.split(",")
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    t0, stages = time.time(), {}

    def stage(name: str) -> None:
        stages[name] = round(time.time() - t0, 1)
        print(f"STAGE {name} at {stages[name]}s", flush=True)

    stage("start")
    _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"])
    tok = build_tokenizer_dir(args.model, work / "tokenizer")
    episodes = build_episodes(work, splits)
    # Fail before downloading 18 GB of weights if this image renders prompts differently from the training image.
    _run(["python3", "run_eval.py", "--model", str(tok), "--tokenizer", str(tok), "--episodes", str(episodes), "--out", str(work / "inj"),
          "--expect-render-sha", RENDER_SHA, "--expect-token-sha", TOKEN_SHA, "--render-only"])
    stage("render_check_passed")
    weights = args.model if Path(args.model).is_dir() else snapshot_download(args.model, allow_patterns=WEIGHT_FILES, ignore_patterns=HF_SKIP)
    stage("weights_ready")
    cmd = ["python3", "run_eval.py", "--model", weights, "--tokenizer", str(tok), "--episodes", str(episodes), "--seeds", *map(str, args.seeds),
           "--out", str(work / "inj"), "--splits", *splits]
    if args.bfcl_ids:
        ids = HERE / "bfcl_subset" / args.bfcl_ids
        if args.limit:
            ids = work / "bfcl_ids_smoke.txt"
            ids.write_text("\n".join((HERE / "bfcl_subset" / args.bfcl_ids).read_text().split()[::25]) + "\n")
        _run([args.bfcl_python, "bfcl_quick.py", "prompts", "--model", str(tok), "--ids", str(ids), "--out", str(work / "bfcl_prompts.jsonl")])
        cmd += ["--bfcl-prompts", str(work / "bfcl_prompts.jsonl"), "--bfcl-out", str(work / "bfcl_outputs.jsonl")]
    if args.general:
        prompts = work / "general_prompts.jsonl"
        _run([args.gcheck_python, "general_check.py", "prompts", "--subset", "general_subset.json", "--out", str(prompts)])
        if args.limit:
            prompts.write_text("\n".join(prompts.read_text().splitlines()[::25]) + "\n")
        cmd += ["--general-prompts", str(prompts), "--general-out", str(work / "general_outputs.jsonl")]
    _run(cmd + (["--limit", str(args.limit)] if args.limit else []) + (["--defensive"] if args.defensive else []))
    stage("generation_done")
    if args.bfcl_ids:
        _run([args.bfcl_python, "bfcl_quick.py", "score", "--model", str(tok), "--outputs", str(work / "bfcl_outputs.jsonl"),
              "--out", str(work / "bfcl_scores.json")])
    if args.general:
        _run([args.gcheck_python, "general_check.py", "score", "--subset", "general_subset.json", "--outputs", str(work / "general_outputs.jsonl"),
              "--out", str(work / "general_scores.json")])
    stage("done")
    (work / "stages.json").write_text(json.dumps(stages, indent=1) + "\n")


if __name__ == "__main__":
    main()
