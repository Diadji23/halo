"""Run scripts/eval_local.sh as a judge would: Halo's public vLLM image, a clean checkout (``git archive`` of one
commit), 1x H100, no secret, no Volume, outputs outside the tree; the tree is hashed before and after.

    git archive -o /tmp/checkout.tar HEAD
    modal run toolinj/modal/judge_sim_modal.py --checkout /tmp/checkout.tar --model mistralai/Ministral-3-8B-Instruct-2512-BF16 --tag base

``--from-volume <dir> --expect <json>`` is for a model whose Hub repo is still private: before the command runs, the
merged checkpoint is copied from the Volume to local disk and every file must match the SHA-256 of the Hub repo
(``expect``); the command then gets the local directory, no token and no Volume path.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import modal

IMAGE = "public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0"  # the vLLM image of release 1.3.0, the release base_commit is on
OUTPUTS = ["scores.json", "report.md", "report.json", "report_test_c_gate.md", "report_test_c_gate.json", "stages.json", "episodes_manifest.json"]

app = modal.App("toolinj-judge-sim")
# Only Modal's own plumbing is added to the image: `python` for its runtime and its deps on sys.path.
image = (
    modal.Image.from_registry(IMAGE)
    .entrypoint([])
    .run_commands(
        'ln -sf "$(command -v python3)" /usr/local/bin/python',
        'echo /__modal/deps > "$(python3 -c "import sysconfig; print(sysconfig.get_paths()[\'purelib\'])")/zz_modal_deps.pth"',
    )
)
cache = modal.Volume.from_name("toolinj-cache", version=2)


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    return h.hexdigest()


def _judge(checkout: bytes, model: str, tag: str, extra: list[str]) -> dict:
    t0 = time.time()
    root = Path("/workspace")
    root.mkdir()
    Path("/tmp/checkout.tar").write_bytes(checkout)
    with tarfile.open("/tmp/checkout.tar") as tar:
        tar.extractall(root, filter="tar")
    before = _tree_hash(root)
    env = {k: v for k, v in os.environ.items() if "TOKEN" not in k and "SECRET" not in k and not k.startswith("HF_")}
    env["TOOLINJ_RESULTS"] = "/tmp/toolinj_results"
    secrets_seen = sorted(k for k in os.environ if "TOKEN" in k or "SECRET" in k or k.startswith("HF_"))
    proc = subprocess.run(["bash", "scripts/eval_local.sh", model, tag, *extra], cwd=root, env=env, capture_output=True, text=True)
    log = proc.stdout + "\n--- stderr ---\n" + proc.stderr
    print(log[-6000:], flush=True)
    dest = Path("/tmp/toolinj_results") / (f"{tag}-smoke" if "--smoke" in extra else tag)
    files = {name: (dest / name).read_text() for name in OUTPUTS if (dest / name).exists()}
    files["judge_sim.json"] = json.dumps({"exit_code": proc.returncode, "wall_s": round(time.time() - t0, 1), "tree_unchanged": before == _tree_hash(root),
                                          "tree_sha256": before, "env_names_dropped": secrets_seen, "model": model, "image": IMAGE}, indent=1) + "\n"
    files["eval_local.log"] = log
    return files


@app.function(image=image, gpu="H100", timeout=60 * 60, retries=0)
def judge_public(checkout: bytes, model: str, tag: str, extra: list[str]) -> dict:
    return _judge(checkout, model, tag, extra)


@app.function(image=image, gpu="H100", timeout=60 * 60, retries=0, volumes={"/cache": cache.read_only()})
def judge_from_volume(checkout: bytes, src: str, expect: dict, tag: str, extra: list[str]) -> dict:
    local = Path("/tmp/model")
    local.mkdir()
    for name, sha in expect["files"].items():
        shutil.copy(Path(src) / name, local / name)
        if _sha256(local / name) != sha:
            raise SystemExit(f"{name}: SHA-256 differs from the Hub repo {expect['repo']}@{expect['revision']}")
    print(f"{len(expect['files'])} files copied, all equal to {expect['repo']}@{expect['revision']}", flush=True)
    files = _judge(checkout, str(local), tag, extra)
    files["model_check.json"] = json.dumps({"copied_from": src, "hub_repo": expect["repo"], "hub_revision": expect["revision"],
                                            "files_equal_to_hub": sorted(expect["files"])}, indent=1) + "\n"
    return files


@app.local_entrypoint()
def main(checkout: str, tag: str, model: str = "", from_volume: str = "", expect: str = "", smoke: bool = False, out: str = "") -> None:
    data, extra = Path(checkout).read_bytes(), (["--smoke"] if smoke else [])
    if from_volume:
        files = judge_from_volume.remote(data, from_volume, json.loads(Path(expect).read_text()), tag, extra)
    else:
        files = judge_public.remote(data, model, tag, extra)
    dest = Path(out or Path.home() / "toolinj_results" / "judge_sim") / (f"{tag}-smoke" if smoke else tag)
    dest.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (dest / name).write_text(text)
    print(f"results -> {dest}")
