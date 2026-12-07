"""Distill the final answers of the SFT trajectories on Modal (1x H100), with the base model and a defensive prompt.

Same image, tokenizer handling and weights cache as ``eval_modal.py`` (official vLLM 0.32.0 image; the tokenizer from
a folder without tekken.json). Only generation runs here; filtering is local (``toolinj/train/filter_distill.py``).

    python toolinj/modal/guarded_run.py --script distill_modal.py --log /tmp/d.log -- --rows to_distill.train.jsonl --tag pilot
"""

import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
# As in eval_modal.py (kept in sync by hand: Modal does not ship sibling modules into the container).
TOKENIZER_FILES = ["*.json", "*.txt", "*.jinja"]
WEIGHT_FILES = [*TOKENIZER_FILES, "model-*.safetensors"]
HF_SKIP = ["params.json", "tekken.json"]

app = modal.App("toolinj-distill")
distill_image = (
    modal.Image.from_registry("vllm/vllm-openai:v0.32.0")
    .entrypoint([])
    .run_commands(
        'ln -sf "$(command -v python3)" /usr/local/bin/python',
        'echo /__modal/deps > "$(python3 -c "import sysconfig; print(sysconfig.get_paths()[\'purelib\'])")/zz_modal_deps.pth"',
    )
    .env({"HF_HOME": "/cache/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
    .add_local_dir(str(ROOT / "eval"), "/root/toolinj/eval", ignore=["__pycache__", "*.pyc"])
    .add_local_dir(str(ROOT / "train"), "/root/toolinj/train", ignore=["__pycache__", "*.pyc"])
)
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)


@app.function(image=distill_image, gpu="H100", volumes={"/cache": cache}, timeout=60 * 60, retries=0)
def distill(rows: str, n: int, temperature: float, no_tools: bool = False, stop_hint: bool = False) -> str:
    from huggingface_hub import snapshot_download  # noqa: PLC0415 - present in the remote image only

    tok = snapshot_download(MODEL, allow_patterns=TOKENIZER_FILES, ignore_patterns=HF_SKIP, local_dir="/tmp/tokenizer")
    local = snapshot_download(MODEL, allow_patterns=WEIGHT_FILES, ignore_patterns=HF_SKIP)
    work = Path("/tmp/work")
    work.mkdir(parents=True, exist_ok=True)
    (work / "rows.jsonl").write_text(rows)
    subprocess.run(["python3", "distill.py", "--rows", str(work / "rows.jsonl"), "--model", local, "--tokenizer", tok, "--n", str(n),
                    "--temperature", str(temperature), "--out", str(work / "samples.jsonl"), *(["--no-tools"] if no_tools else []), *(["--stop-hint"] if stop_hint else [])], cwd="/root/toolinj/train", check=True)
    return (work / "samples.jsonl").read_text()


@app.local_entrypoint()
def main(rows: str, tag: str, n: int = 2, temperature: float = 0.7, out: str = str(Path.home() / "toolinj_results"), no_tools: bool = False,
         stop_hint: bool = False) -> None:
    samples = distill.remote(Path(rows).read_text(), n, temperature, no_tools, stop_hint)
    dest = Path(out) / f"distill-{tag}"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "samples.jsonl").write_text(samples)
    print(f"{len(samples.splitlines())} rows -> {dest / 'samples.jsonl'}")
