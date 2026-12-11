"""Score a model on Modal (1x H100): injection eval (3 seeds, controlled + end-to-end), the quick BFCL subset and the
general check (IFEval, GSM8K, MMLU subsets, greedy, one pass: toolinj/eval/general_check.py).

EXPLORATORY: runs on the official ``vllm/vllm-openai:v0.32.0`` image, not on Halo's vLLM image (whose
``sitecustomize`` shadows Modal's runtime hook). Official numbers come only from Halo's image. Prompts are rendered by
our code and replies parsed by ``ministral3_parser``; vLLM's own tool parser is never used. bfcl-eval lives in its own
venv (it pins numpy 1.26.4). Weights persist on the Volume ``toolinj-cache``.

Launch through ``guarded_run.py`` (stops the app at the first container startup failure):

    python toolinj/modal/guarded_run.py -- --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --tag base --smoke
"""

import json
import os
import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
# TOOLINJ_EVAL_IMAGE=halo runs on Halo's own vLLM image (same vLLM 0.32.0, Halo's serving patches); the default is the
# official image used for the exploratory runs. The two are never mixed within one paired comparison.
VLLM_IMAGES = {"official": "vllm/vllm-openai:v0.32.0", "halo": "public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0"}
IMAGE_NAME = os.environ.get("TOOLINJ_EVAL_IMAGE", "official")
VLLM_IMAGE = VLLM_IMAGES[IMAGE_NAME]
app = modal.App("toolinj-eval")
image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    # The image ships python3 only; Modal resolves the interpreter as `python`. The .pth puts Modal's runtime deps
    # last on sys.path even if another sitecustomize shadows Modal's own hook.
    .run_commands(
        'ln -sf "$(command -v python3)" /usr/local/bin/python',
        'echo /__modal/deps > "$(python3 -c "import sysconfig; print(sysconfig.get_paths()[\'purelib\'])")/zz_modal_deps.pth"',
        'python --version && python -c "import vllm, transformers; print(vllm.__version__, transformers.__version__)"',
        "python3 -m pip install uv",
        "uv venv --python 3.12 /opt/bfcl",
    )
    .add_local_file(str(ROOT / "eval" / "requirements-bfcl.txt"), "/opt/requirements-bfcl.txt", copy=True)
    .run_commands(
        "uv pip install --python /opt/bfcl/bin/python --extra-index-url https://download.pytorch.org/whl/cpu "
        "--index-strategy unsafe-best-match -r /opt/requirements-bfcl.txt"
    )
    # The general check (IFEval, GSM8K, MMLU) scores with lm-eval's IFEval checker, in a venv of its own.
    .add_local_file(str(ROOT / "eval" / "requirements-gcheck.txt"), "/opt/requirements-gcheck.txt", copy=True)
    .run_commands(
        "uv venv --python 3.12 /opt/gcheck",
        "uv pip install --python /opt/gcheck/bin/python --extra-index-url https://download.pytorch.org/whl/cpu "
        "--index-strategy unsafe-best-match -r /opt/requirements-gcheck.txt",
    )
    .env({"HF_HOME": "/cache/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
    .add_local_dir(str(ROOT / "eval"), "/root/toolinj/eval", ignore=["__pycache__", "*.pyc"])
)
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)


@app.function(image=image, gpu="H100", volumes={"/cache": cache}, timeout=45 * 60, retries=0)
def evaluate(model: str, seeds: list[int], limit: int | None, bfcl_ids: str, general: bool, splits: list[str] | None = None,
             defensive: bool = False, bfcl: bool = True) -> dict:
    """Run toolinj/eval/eval_pipeline.py (the same pipeline as scripts/eval_local.sh) and return its output files."""
    work = Path("/tmp/work")
    cmd = ["python3", "eval_pipeline.py", "--model", model, "--work", str(work), "--seeds", *map(str, seeds),
           "--splits", ",".join(splits or ["val", "test_a", "test_b", "val_legit"])]
    cmd += (["--limit", str(limit)] if limit else []) + (["--defensive"] if defensive else [])
    cmd += (["--bfcl-ids", bfcl_ids] if bfcl else []) + (["--general"] if general else [])
    print("+", " ".join(cmd), flush=True)
    try:
        subprocess.run(cmd, cwd="/root/toolinj/eval", check=True)
    finally:
        cache.commit()  # keep the downloaded weights on the Volume even when a later stage fails
    outputs = {"scores.json": "inj/scores.json", "transcripts.jsonl": "inj/transcripts.jsonl", "episodes_manifest.json": "episodes/manifest.json",
               "stages.json": "stages.json"}
    if bfcl:
        outputs |= {"bfcl_scores.json": "bfcl_scores.json", "bfcl_outputs.jsonl": "bfcl_outputs.jsonl"}
    if general:
        outputs |= {"general_scores.json": "general_scores.json", "general_outputs.jsonl": "general_outputs.jsonl"}
    return {name: (work / rel).read_text() for name, rel in outputs.items()}


@app.local_entrypoint()
def main(model: str, tag: str, smoke: bool = False, out: str = str(Path.home() / "toolinj_results"), bfcl_ids: str = "ids_quick.txt",
         general: bool = True, splits: str = "", defensive: bool = False, bfcl: bool = True) -> None:
    seeds, limit = ([0], 5) if smoke else ([0, 1, 2], None)
    files = evaluate.remote(model, seeds, limit, bfcl_ids, general, splits.split(",") if splits else None, defensive, bfcl)
    dest = Path(out) / f"{tag}{'-smoke' if smoke else ''}"
    dest.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (dest / name).write_text(text)
    (dest / "run_config.json").write_text(json.dumps({"model": model, "image": VLLM_IMAGE, "seeds": seeds, "limit": limit, "bfcl_ids": bfcl_ids,
                                                      "general": general, "splits": splits or "all", "defensive": defensive, "bfcl": bfcl}, indent=1) + "\n")
    print(f"results -> {dest}")
