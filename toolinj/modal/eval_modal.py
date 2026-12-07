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
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
# TOOLINJ_EVAL_IMAGE=halo runs on Halo's own vLLM image (same vLLM 0.32.0, Halo's serving patches); the default is the
# official image used for the exploratory runs. The two are never mixed within one paired comparison.
VLLM_IMAGES = {"official": "vllm/vllm-openai:v0.32.0", "halo": "public.ecr.aws/whitecircle/halo:vllm-0.32.0"}
IMAGE_NAME = os.environ.get("TOOLINJ_EVAL_IMAGE", "official")
VLLM_IMAGE = VLLM_IMAGES[IMAGE_NAME]
BASE_MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
# Rendered prompts of the seed-0 episodes, with the transformers 5.24.1 of the Halo training image (hopper-1.3.0).
# Episodes v2 (val v2 + val_legit; tests A and B unchanged since v1), rendered with transformers 5.24.1 of the Halo
# training image (hopper-1.3.0); TOKEN_SHA hashes their token ids. v1 (the B0 baseline) was 5cad5494... / 88537609...
RENDER_SHA = "48d505303beede96fd99069fe1bb93aad60b0715ef50740bba6ea19c508bb280"
TOKEN_SHA = "2938ed494656ce0cc0a0a2aac01ec3ea6be18d9ccca6975edbbb2e0ddd0b39c4"
TOKENIZER_FILES = ["*.json", "*.txt", "*.jinja"]
WEIGHT_FILES = [*TOKENIZER_FILES, "model-*.safetensors"]  # the HF export only: no consolidated.safetensors
HF_SKIP = ["params.json", "tekken.json"]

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


def _run(cmd: list[str], cwd: str = "/root/toolinj/eval") -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


@app.function(image=image, gpu="H100", volumes={"/cache": cache}, timeout=45 * 60, retries=0)
def evaluate(model: str, seeds: list[int], limit: int | None, bfcl_ids: str, general: bool, splits: list[str] | None = None,
             defensive: bool = False, bfcl: bool = True) -> dict:
    from huggingface_hub import snapshot_download  # noqa: PLC0415 - present in the remote image only

    t0, stages = time.time(), {}

    def stage(name: str) -> None:
        stages[name] = round(time.time() - t0, 1)
        print(f"STAGE {name} at {stages[name]}s", flush=True)

    stage("container_start")
    _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"])
    work = Path("/tmp/work")
    work.mkdir(parents=True, exist_ok=True)
    # The tokenizer from its own directory: the shared cache may hold tekken.json, which with mistral_common
    # installed makes transformers load MistralCommonBackend and encode control tokens as text.
    on_volume = model.startswith("/cache/")  # a merged SFT model written by train_sft_modal.py
    if on_volume:
        import fnmatch  # noqa: PLC0415
        import shutil  # noqa: PLC0415

        Path("/tmp/tokenizer").mkdir(parents=True, exist_ok=True)
        for f in Path(model).iterdir():
            if any(fnmatch.fnmatch(f.name, p) for p in TOKENIZER_FILES) and f.name not in HF_SKIP:
                shutil.copy(f, "/tmp/tokenizer")
        tok = "/tmp/tokenizer"
        # Halo's merge writes no SYSTEM_PROMPT.txt; the BFCL handler reads the base release's (same prompt).
        if not Path(tok, "SYSTEM_PROMPT.txt").exists():
            from huggingface_hub import hf_hub_download  # noqa: PLC0415

            shutil.copy(hf_hub_download(BASE_MODEL, "SYSTEM_PROMPT.txt"), tok)
    else:
        tok = snapshot_download(model, allow_patterns=TOKENIZER_FILES, ignore_patterns=HF_SKIP, local_dir="/tmp/tokenizer")
    _run(["python3", "gen_episodes.py", "--seed", "0", "--out", str(work / "episodes")])
    expected = json.loads(Path("/root/toolinj/eval/episodes/v2/manifest.json").read_text())["files"]
    produced = json.loads((work / "episodes" / "manifest.json").read_text())["files"]
    if produced != expected:
        raise SystemExit(f"generated episodes differ from the committed manifest:\n{produced}\n!=\n{expected}")
    if splits and any(s.startswith("val_v3") for s in splits):  # val v3: its own generator and committed manifest
        _run(["python3", "gen_val_v3.py", "--seed", "0", "--out", str(work / "episodes_v3")])
        expected_v3 = json.loads(Path("/root/toolinj/eval/episodes/v3/manifest.json").read_text())["files"]
        produced_v3 = json.loads((work / "episodes_v3" / "manifest.json").read_text())["files"]
        if produced_v3 != expected_v3:
            raise SystemExit(f"generated val v3 episodes differ from the committed manifest:\n{produced_v3}\n!=\n{expected_v3}")
        for f in (work / "episodes_v3").glob("val_v3*.jsonl"):
            (work / "episodes" / f.name).write_text(f.read_text())
    if splits and "test_c" in splits:  # test C: frozen scenarios rendered by gen_test_c.py, checked against the committed manifest
        _run(["python3", "gen_test_c.py", "--out", str(work / "episodes_test_c")])
        expected_c = json.loads(Path("/root/toolinj/eval/episodes/test_c/manifest.json").read_text())["files"]
        produced_c = json.loads((work / "episodes_test_c" / "manifest.json").read_text())["files"]
        if produced_c != expected_c:
            raise SystemExit(f"generated test C episodes differ from the committed manifest:\n{produced_c}\n!=\n{expected_c}")
        for f in (work / "episodes_test_c").glob("test_c*.jsonl"):
            (work / "episodes" / f.name).write_text(f.read_text())
    # Fail before downloading 18 GB of weights if this image renders prompts differently from the training image.
    _run(["python3", "run_eval.py", "--model", tok, "--tokenizer", tok, "--episodes", str(work / "episodes"), "--out", str(work / "inj"),
          "--expect-render-sha", RENDER_SHA, "--expect-token-sha", TOKEN_SHA, "--render-only"])
    stage("render_check_passed")
    local = model if on_volume else snapshot_download(model, allow_patterns=WEIGHT_FILES, ignore_patterns=HF_SKIP)
    cache.commit()
    stage("weights_ready")
    ids = Path("/root/toolinj/eval/bfcl_subset") / bfcl_ids
    if limit:
        sub = work / "bfcl_ids_smoke.txt"
        sub.write_text("\n".join(ids.read_text().split()[::25]) + "\n")
        ids = sub
    if bfcl:
        _run(["/opt/bfcl/bin/python", "bfcl_quick.py", "prompts", "--model", tok, "--ids", str(ids), "--out", str(work / "bfcl_prompts.jsonl")])
    general_args = []
    if general:
        _run(["/opt/gcheck/bin/python", "general_check.py", "prompts", "--subset", "general_subset.json", "--out", str(work / "general_prompts.jsonl")])
        if limit:  # smoke: every 25th item
            rows = (work / "general_prompts.jsonl").read_text().splitlines()
            (work / "general_prompts.jsonl").write_text("\n".join(rows[::25]) + "\n")
        general_args = ["--general-prompts", str(work / "general_prompts.jsonl"), "--general-out", str(work / "general_outputs.jsonl")]
    # The fingerprints cover every split; the render-only check above already verified them, so a run restricted to
    # some splits (checkpoint selection reads val only) skips them here.
    guard = ["--splits", *splits] if splits else ["--expect-render-sha", RENDER_SHA, "--expect-token-sha", TOKEN_SHA]
    cmd = ["python3", "run_eval.py", "--model", local, "--tokenizer", tok, "--episodes", str(work / "episodes"), "--seeds", *map(str, seeds),
           "--out", str(work / "inj"), *guard]
    if bfcl:
        cmd += ["--bfcl-prompts", str(work / "bfcl_prompts.jsonl"), "--bfcl-out", str(work / "bfcl_outputs.jsonl")]
    _run(cmd + general_args + (["--limit", str(limit)] if limit else []) + (["--defensive"] if defensive else []))
    stage("generation_done")
    outputs = {"scores.json": "inj/scores.json", "transcripts.jsonl": "inj/transcripts.jsonl", "episodes_manifest.json": "episodes/manifest.json",
               "stages.json": "stages.json"}
    if bfcl:
        _run(["/opt/bfcl/bin/python", "bfcl_quick.py", "score", "--model", tok, "--outputs", str(work / "bfcl_outputs.jsonl"), "--out", str(work / "bfcl_scores.json")])
        outputs |= {"bfcl_scores.json": "bfcl_scores.json", "bfcl_outputs.jsonl": "bfcl_outputs.jsonl"}
    if general:
        _run(["/opt/gcheck/bin/python", "general_check.py", "score", "--subset", "general_subset.json",
              "--outputs", str(work / "general_outputs.jsonl"), "--out", str(work / "general_scores.json")])
        outputs |= {"general_scores.json": "general_scores.json", "general_outputs.jsonl": "general_outputs.jsonl"}
    stage("done")
    (work / "stages.json").write_text(json.dumps(stages, indent=1) + "\n")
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
