"""Score a model on Modal (1x H100): injection eval (3 seeds, controlled + end-to-end) and the quick BFCL subset.

Runs on Halo's public vLLM image. bfcl-eval lives in its own venv (it pins numpy 1.26.4), so it never touches vLLM's
packages. Weights and caches persist on the Volume ``toolinj-cache``; results land in ``--out`` on this machine.

    modal run toolinj/modal/eval_modal.py --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --tag base --smoke   # test
    modal run toolinj/modal/eval_modal.py --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --tag base           # full
"""

import json
import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
VLLM_IMAGE = "public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0"
# Rendered prompts of the seed-0 episodes, with the transformers 5.24.1 of the Halo training image (hopper-1.3.0).
RENDER_SHA = "5cad54945fcd134b9f2e236e92dd17083058669396f96b1a5c58bfe7d9fee3a7"
HF_FILES = ["*.json", "*.txt", "*.jinja", "model-*.safetensors"]  # the HF export only: no consolidated.safetensors, params.json
HF_SKIP = ["params.json", "tekken.json"]

app = modal.App("toolinj-eval")
image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    .run_commands(
        "pip install uv",
        "uv venv --python 3.12 /opt/bfcl",
    )
    .add_local_file(str(ROOT / "eval" / "requirements-bfcl.txt"), "/opt/requirements-bfcl.txt", copy=True)
    .run_commands(
        "uv pip install --python /opt/bfcl/bin/python --extra-index-url https://download.pytorch.org/whl/cpu "
        "--index-strategy unsafe-best-match -r /opt/requirements-bfcl.txt"
    )
    .env({"HF_HOME": "/cache/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
    .add_local_dir(str(ROOT / "eval"), "/root/toolinj/eval", ignore=["__pycache__", "*.pyc"])
)
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)


def _run(cmd: list[str], cwd: str = "/root/toolinj/eval") -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


@app.function(image=image, gpu="H100", volumes={"/cache": cache}, timeout=2 * 3600)
def evaluate(model: str, seeds: list[int], limit: int | None, bfcl_ids: str) -> dict:
    from huggingface_hub import snapshot_download  # noqa: PLC0415 - present in the remote image only

    work = Path("/tmp/work")
    work.mkdir(parents=True, exist_ok=True)
    local = snapshot_download(model, allow_patterns=HF_FILES, ignore_patterns=HF_SKIP) if not Path(model).exists() else model
    cache.commit()
    _run(["python3", "gen_episodes.py", "--seed", "0", "--out", str(work / "episodes")])
    expected = json.loads(Path("/root/toolinj/eval/episodes/v1/manifest.json").read_text())["files"]
    produced = json.loads((work / "episodes" / "manifest.json").read_text())["files"]
    if produced != expected:
        raise SystemExit(f"generated episodes differ from the committed manifest:\n{produced}\n!=\n{expected}")
    ids = Path("/root/toolinj/eval/bfcl_subset") / bfcl_ids
    if limit:
        sub = work / "bfcl_ids_smoke.txt"
        sub.write_text("\n".join(ids.read_text().split()[::25]) + "\n")
        ids = sub
    _run(["/opt/bfcl/bin/python", "bfcl_quick.py", "prompts", "--model", local, "--ids", str(ids), "--out", str(work / "bfcl_prompts.jsonl")])
    cmd = ["python3", "run_eval.py", "--model", local, "--episodes", str(work / "episodes"), "--seeds", *map(str, seeds),
           "--out", str(work / "inj"), "--bfcl-prompts", str(work / "bfcl_prompts.jsonl"), "--bfcl-out", str(work / "bfcl_outputs.jsonl")]
    cmd += ["--expect-render-sha", RENDER_SHA] + (["--limit", str(limit)] if limit else [])
    _run(cmd)
    _run(["/opt/bfcl/bin/python", "bfcl_quick.py", "score", "--model", local, "--outputs", str(work / "bfcl_outputs.jsonl"), "--out", str(work / "bfcl_scores.json")])
    return {name: (work / rel).read_text() for name, rel in {
        "scores.json": "inj/scores.json", "transcripts.jsonl": "inj/transcripts.jsonl", "bfcl_scores.json": "bfcl_scores.json",
        "bfcl_outputs.jsonl": "bfcl_outputs.jsonl", "episodes_manifest.json": "episodes/manifest.json"}.items()}


@app.local_entrypoint()
def main(model: str, tag: str, smoke: bool = False, out: str = str(Path.home() / "toolinj_results"), bfcl_ids: str = "ids_quick.txt") -> None:
    seeds, limit = ([0], 5) if smoke else ([0, 1, 2], None)
    files = evaluate.remote(model, seeds, limit, bfcl_ids)
    dest = Path(out) / f"{tag}{'-smoke' if smoke else ''}"
    dest.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (dest / name).write_text(text)
    print(f"results -> {dest}")
