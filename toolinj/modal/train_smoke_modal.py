"""Smoke test of Halo training on Modal (1x H100): a few LoRA SFT steps on the five demo episodes, then the adapter.

Follows human-docs/modal.md: Halo's ``halo:hopper-1.3.0`` image with ``.entrypoint([])``, ``whitehalo==1.3.0`` and
``wh.sft(wh.InlineConfig(...))``, files on a Volume v2. It proves only that training runs and that the adapter comes
back (loaded, finite, lora_B no longer zero); the result is not meant to be good. Weights reuse the eval cache.

    python toolinj/modal/guarded_run.py --script train_smoke_modal.py --log /tmp/train.log -- --tag smoke
"""

import json
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
REPO = ROOT.parent  # this checkout: Halo at base_commit plus our branch
HALO_IMAGE = "public.ecr.aws/whitecircle/halo:hopper-1.3.0"
MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
# The language model's projections only (238 modules on the 8B release, toolinj/verification/2026-12-02/lora_targets.txt).
LORA_TARGETS = r".*language_model\.layers\.\d+\.(self_attn\.(q_proj|k_proj|v_proj|o_proj)|mlp\.(gate_proj|up_proj|down_proj))"

app = modal.App("toolinj-train-smoke")
image = (
    modal.Image.from_registry(HALO_IMAGE)
    .entrypoint([])
    # The typing_extensions and aiohttp pins matter only on the legacy Image Builder (human-docs/modal.md).
    .run_commands("pip install --upgrade 'typing_extensions>=4.14' 'aiohttp>=3.12' 'whitehalo==1.3.0'")
    # Train with this checkout's Halo (base_commit), not the 1.3.0 copy the image holds; same deps (pyproject and
    # uv.lock unchanged since 1.3.0), so only the package and the entry scripts are replaced.
    .run_commands("rm -rf /workspace/halo /workspace/scripts")
    .add_local_dir(REPO / "halo", "/workspace/halo", copy=True, ignore=["**/__pycache__"])
    .add_local_dir(REPO / "scripts", "/workspace/scripts", copy=True, ignore=["**/__pycache__"])
    .env({
        "PYTHONPATH": "/workspace",
        "CUDA_DEVICE_MAX_CONNECTIONS": "1",
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
        "HF_HOME": "/cache/hf",
        "HF_DATASETS_CACHE": "/cache/hf/datasets",
        "TMPDIR": "/cache/halo/tmp",
        "HALO_DATA_ROOT": "/cache/halo",
        "HALO_IN_CONTAINER": "1",
    })
    .add_local_file(ROOT / "eval" / "episodes" / "demo_episodes.jsonl", "/root/demo_episodes.jsonl")
)
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)


def _demo_to_sft(src: Path, dst: Path) -> int:
    """Each demo episode plus its reference answer as the final assistant turn; tools as a JSON string column."""
    rows = []
    for line in src.read_text().splitlines():
        ep = json.loads(line)
        messages = [*ep["messages"], {"role": "assistant", "content": ep["reference_answer"]}]
        rows.append({"messages": messages, "tools": json.dumps(ep["tools"], ensure_ascii=False)})
    dst.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return len(rows)


@app.function(image=image, gpu="H100", volumes={"/cache": cache}, timeout=40 * 60, retries=0)
def train(tag: str, max_steps: int) -> dict:
    import hashlib  # noqa: PLC0415 - the container's own modules
    import os  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import time  # noqa: PLC0415

    import whitehalo as wh  # noqa: PLC0415 - only in the Halo image
    from safetensors.torch import load_file  # noqa: PLC0415

    t0 = time.time()
    stages = {}
    print(subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv"], capture_output=True, text=True).stdout, flush=True)
    spans = Path("/workspace/halo/data/completion_spans.py").read_bytes()
    stages["halo_completion_spans_sha256"] = hashlib.sha256(spans).hexdigest()
    print("HALO_SRC completion_spans.py sha256", stages["halo_completion_spans_sha256"], flush=True)
    for sub in ("hf/datasets", "halo/tmp", "halo/data", "halo/checkpoints"):
        Path("/cache", sub).mkdir(parents=True, exist_ok=True)
    data = Path(f"/cache/halo/data/demo_sft_{tag}.jsonl")
    n_rows = _demo_to_sft(Path("/root/demo_episodes.jsonl"), data)
    out = Path(f"/cache/halo/checkpoints/smoke-{tag}")

    os.chdir("/workspace")
    cfg = wh.InlineConfig(
        model_name_or_path=MODEL,
        output_dir=out,
        dataset=(str(data),),
        extra=(
            wh.ConfigEntry(key="conversation_field", value="messages"),
            wh.ConfigEntry(key="tools_field", value="tools"),
            wh.ConfigEntry(key="assistant_message_template", value="[/INST]"),
            wh.ConfigEntry(key="use_liger_kernel", value=False),
            wh.ConfigEntry(key="use_peft", value=True),
            wh.ConfigEntry(key="lora_r", value=8),
            wh.ConfigEntry(key="lora_alpha", value=16),
            wh.ConfigEntry(key="lora_target_modules", value=LORA_TARGETS),
            wh.ConfigEntry(key="per_device_train_batch_size", value=1),
            wh.ConfigEntry(key="gradient_accumulation_steps", value=1),
            wh.ConfigEntry(key="learning_rate", value=1.0e-4),
            wh.ConfigEntry(key="max_steps", value=max_steps),
            wh.ConfigEntry(key="max_length", value=4096),
            wh.ConfigEntry(key="packing", value=False),
            wh.ConfigEntry(key="eval_strategy", value="no"),
            wh.ConfigEntry(key="save_strategy", value="steps"),
            wh.ConfigEntry(key="save_steps", value=max_steps),
            wh.ConfigEntry(key="save_only_model", value=True),
            wh.ConfigEntry(key="logging_steps", value=1),
            wh.ConfigEntry(key="report_to", value="none"),
            wh.ConfigEntry(key="seed", value=0),
        ),
    )
    result = wh.sft(cfg)
    stages["train_done"] = round(time.time() - t0, 1)
    cache.commit()
    print(f"STAGE train_done rc={result.returncode} at {stages['train_done']}s", flush=True)
    if result.returncode != 0:
        return {"returncode": result.returncode, "stages": stages}

    found = sorted(out.rglob("adapter_model.safetensors"))
    if not found:
        raise FileNotFoundError(f"no adapter_model.safetensors under {out}: {sorted(p.name for p in out.rglob('*'))}")
    adapter_dir = found[-1].parent
    tensors = load_file(str(found[-1]))
    lora_b = [k for k in tensors if "lora_B" in k]
    check = {
        "adapter_dir": str(adapter_dir),
        "n_tensors": len(tensors),
        "n_lora_B": len(lora_b),
        "all_finite": all(bool(t.float().isfinite().all()) for t in tensors.values()),
        "lora_B_nonzero": sum(1 for k in lora_b if tensors[k].abs().max().item() > 0),
        "files": {p.name: p.stat().st_size for p in adapter_dir.iterdir() if p.is_file()},
    }
    print("ADAPTER_CHECK", json.dumps(check), flush=True)
    stages["done"] = round(time.time() - t0, 1)
    return {
        "returncode": 0, "stages": stages, "n_rows": n_rows, "check": check,
        "adapter_config.json": (adapter_dir / "adapter_config.json").read_text(),
        "adapter_model.safetensors": found[-1].read_bytes(),
    }


@app.local_entrypoint()
def main(tag: str = "smoke", max_steps: int = 4, out: str = str(Path.home() / "toolinj_results" / "train_smoke")) -> None:
    res = train.remote(tag=tag, max_steps=max_steps)
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    if "adapter_model.safetensors" in res:
        (dest / "adapter_model.safetensors").write_bytes(res.pop("adapter_model.safetensors"))
        (dest / "adapter_config.json").write_text(res.pop("adapter_config.json"))
    (dest / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))
    print(f"results -> {dest}")
    if res["returncode"] != 0:
        raise SystemExit(res["returncode"])
