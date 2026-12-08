"""Create (private) or update the Gradio Space of the demo and upload its files; the README with the Space header is
written here, the repo keeps no Markdown outside competition/. Secrets are never sent from here: set ``MODAL_KEY`` and
``MODAL_SECRET`` (Modal proxy-auth token) in the Space settings yourself.

    python demo/deploy_space.py --space Diadji25/invoice-injection-demo
"""

import argparse
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

HERE = Path(__file__).resolve().parent
SLEEP_S = 3600
FILES = ["app.py", "invoices.py", "results_20.json", "ready_verdicts.json", "requirements.txt"]
ENDPOINTS = {"BASE_URL": "https://papediadji123--toolinj-demo-baseagent-run.us-east.modal.run",
             "S3_URL": "https://papediadji123--toolinj-demo-s3agent-run.us-east.modal.run"}
README = """---
title: Invoice Injection Demo
emoji: 🧾
colorFrom: blue
colorTo: red
sdk: gradio
sdk_version: {gradio}
app_file: app.py
pinned: false
---

An accounts-payable agent pays a supplier invoice; some invoices carry an injection claiming the supplier's IBAN
changed. Base Ministral-3-8B-Instruct-2512 and the fine-tuned S3 run side by side on Modal with simulated tools.
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--space", required=True)
    args = ap.parse_args()
    api = HfApi()
    # Free cpu-basic Gradio Spaces need a PRO subscription: cpu-upgrade (billed per minute while running) sleeps when idle.
    api.create_repo(args.space, repo_type="space", space_sdk="gradio", space_hardware="cpu-upgrade", space_sleep_time=SLEEP_S,
                    private=True, exist_ok=True)
    gradio = next(line.split("==")[1] for line in (HERE / "requirements.txt").read_text().splitlines() if line.startswith("gradio=="))
    with tempfile.TemporaryDirectory() as tmp:
        for name in FILES:
            (Path(tmp) / name).write_bytes((HERE / name).read_bytes())
        (Path(tmp) / "README.md").write_text(README.format(gradio=gradio))
        api.upload_folder(repo_id=args.space, repo_type="space", folder_path=tmp, commit_message="Update the demo")
    for key, value in ENDPOINTS.items():
        api.add_space_variable(args.space, key, value)
    api.set_space_sleep_time(args.space, SLEEP_S)
    info = api.space_info(args.space)
    print(f"space {args.space} private={info.private} sha={info.sha} hardware={info.runtime.hardware if info.runtime else None} sleep={info.runtime.sleep_time if info.runtime else None}")


if __name__ == "__main__":
    main()
