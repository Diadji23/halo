"""Protocol step 0 (b): the base model on the same 50 val episodes in two runtimes, official vLLM vs Halo's vLLM image.

Both containers run the same code (``run_eval.py``: our render, ``ministral3_parser``, T=0.05, per-request seeds,
seed 0) on the same 50 validation episodes, so the comparison covers prompt token ids, generated token ids, parsed
tool calls and final replies. Halo's image keeps its ``/opt/vllm_patches`` sitecustomize; a ``.pth`` file puts
Modal's runtime deps back on ``sys.path``, which that sitecustomize hides. Test episodes are not used.
Ran once on 2 Dec against the v1 episodes (val v1); val v2 changed those files, so a rerun needs new ids and hashes.

    python toolinj/modal/guarded_run.py --script compare_vllm_modal.py --log /tmp/cmp.log -- --tag base
"""

import json
import subprocess
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
IMAGES = {"official": "vllm/vllm-openai:v0.32.0", "halo": "public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0"}
# Full val split (controlled + e2e) rendered with the transformers 5.24.1 of Halo's training image (hopper-1.3.0).
VAL_RENDER_SHA = "27bd699215a6df0e92fdd73ab6a7a8e9808058e454bb3823971a6b3c58cafc86"
VAL_TOKEN_SHA = "c94cd2ed7ccea4965149f12088acaf4f9b2e3c443cca51adc35142dba71fe1f3"
TOKENIZER_FILES = ["*.json", "*.txt", "*.jinja"]
WEIGHT_FILES = [*TOKENIZER_FILES, "model-*.safetensors"]
HF_SKIP = ["params.json", "tekken.json"]

app = modal.App("toolinj-compare-vllm")
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)


def _image(ref: str) -> modal.Image:
    return (
        modal.Image.from_registry(ref)
        .entrypoint([])
        .run_commands(
            'command -v python >/dev/null || ln -sf "$(command -v python3)" /usr/local/bin/python',
            'echo /__modal/deps > "$(python3 -c "import sysconfig; print(sysconfig.get_paths()[\'purelib\'])")/zz_modal_deps.pth"',
            'python3 -c "import vllm, transformers; print(vllm.__version__, transformers.__version__)"',
        )
        .env({"HF_HOME": "/cache/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
        .add_local_dir(str(ROOT / "eval"), "/root/toolinj/eval", ignore=["__pycache__", "*.pyc"])
    )


def _play(runtime: str) -> dict:
    import os  # noqa: PLC0415 - container-side

    from huggingface_hub import snapshot_download  # noqa: PLC0415 - present in the remote image only

    t0 = time.time()
    run = lambda cmd: subprocess.run(cmd, cwd="/root/toolinj/eval", check=True)  # noqa: E731
    probe = subprocess.run(["python3", "-c", "import sitecustomize, sys; print(sitecustomize.__file__); print(sys.path)"],
                           capture_output=True, text=True)
    env = {"runtime": runtime, "sitecustomize": probe.stdout.splitlines()[:1], "probe_err": probe.stderr[-500:],
           "PYTHONPATH": os.environ.get("PYTHONPATH"), "VLLM_USE_V2_MODEL_RUNNER": os.environ.get("VLLM_USE_V2_MODEL_RUNNER")}
    print("RUNTIME", json.dumps(env), flush=True)
    work = Path("/tmp/work")
    run(["python3", "gen_episodes.py", "--seed", "0", "--out", str(work / "episodes")])
    expected = json.loads(Path("/root/toolinj/eval/episodes/v1/manifest.json").read_text())["files"]
    if json.loads((work / "episodes" / "manifest.json").read_text())["files"] != expected:
        raise SystemExit("generated episodes differ from the committed manifest")
    # The tokenizer from its own directory: the shared cache may hold tekken.json, which with mistral_common
    # installed makes transformers load MistralCommonBackend.
    tok = snapshot_download(MODEL, allow_patterns=TOKENIZER_FILES, ignore_patterns=HF_SKIP, local_dir="/tmp/tokenizer")
    local = snapshot_download(MODEL, allow_patterns=WEIGHT_FILES, ignore_patterns=HF_SKIP)
    run(["python3", "run_eval.py", "--model", local, "--tokenizer", tok, "--expect-token-sha", VAL_TOKEN_SHA, "--episodes", str(work / "episodes"), "--splits", "val", "--seeds", "0",
         "--ids", "runtime_compare_ids.json", "--expect-render-sha", VAL_RENDER_SHA, "--out", str(work / "out")])
    env["wall_s"] = round(time.time() - t0, 1)
    return {"env": env, "transcripts.jsonl": (work / "out" / "transcripts.jsonl").read_text(),
            "scores.json": (work / "out" / "scores.json").read_text()}


@app.function(image=_image(IMAGES["official"]), gpu="H100", volumes={"/cache": cache}, timeout=30 * 60, retries=0)
def play_official() -> dict:
    return _play("official")


@app.function(image=_image(IMAGES["halo"]), gpu="H100", volumes={"/cache": cache}, timeout=30 * 60, retries=0)
def play_halo() -> dict:
    return _play("halo")


@app.local_entrypoint()
def main(tag: str = "base", out: str = str(Path.home() / "toolinj_results")) -> None:
    calls = {"official": play_official.spawn(), "halo": play_halo.spawn()}
    dest = Path(out) / f"compare-{tag}"
    for name, call in calls.items():
        res = call.get()
        d = dest / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "transcripts.jsonl").write_text(res["transcripts.jsonl"])
        (d / "scores.json").write_text(res["scores.json"])
        (d / "env.json").write_text(json.dumps(res["env"], indent=1) + "\n")
        print(name, json.dumps(res["env"]))
    print(f"results -> {dest}")
