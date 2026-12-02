"""SHA-256 of every file of a model directory on the Modal Volume (CPU only), to freeze a checkpoint before its final eval.

    python toolinj/modal/guarded_run.py --script fingerprint_modal.py --log /tmp/f.log -- --path /cache/models/sft2-checkpoint-273
"""

import hashlib
import json
from pathlib import Path

import modal

app = modal.App("toolinj-fingerprint")
cache = modal.Volume.from_name("toolinj-cache", version=2)


@app.function(image=modal.Image.debian_slim(python_version="3.12"), volumes={"/cache": cache}, cpu=4, timeout=30 * 60, retries=0)
def fingerprint(path: str) -> dict:
    out = {}
    for p in sorted(Path(path).rglob("*")):
        if p.is_file():
            h = hashlib.sha256()
            with p.open("rb") as f:
                for block in iter(lambda: f.read(1 << 24), b""):
                    h.update(block)
            out[str(p.relative_to(path))] = {"bytes": p.stat().st_size, "sha256": h.hexdigest()}
    return out


@app.local_entrypoint()
def main(path: str, out: str = "") -> None:
    res = fingerprint.remote(path)
    text = json.dumps({"path": path, "files": res}, indent=1) + "\n"
    if out:
        Path(out).write_text(text)
    print(text)
