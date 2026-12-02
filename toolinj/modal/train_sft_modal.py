"""LoRA SFT on Modal (1x H100) from a versioned config, then the merged model on the Volume for ``eval_modal.py``.

Same image and recipe as ``train_smoke_modal.py`` (Halo ``hopper-1.3.0``, ``whitehalo==1.3.0``, this checkout's
``halo/`` and ``scripts/`` at ``base_commit``). Steps, in one container:
1. build the explicit train/test ``DatasetDict`` from the filtered SFT rows (``toolinj/train/sft_data.py build``, which
   refuses a leak between train and validation);
2. ``wh.sft`` with every key of the YAML config (``--max-steps`` overrides it for the short test run);
3. merge every saved adapter (one per epoch) into the base with Halo's ``scripts/after_training/merge_peft_adapters.py``,
   each to ``/cache/models/<tag>-checkpoint-<step>``; return the adapter, the trainer's log history and the merged model's file list.

    python toolinj/modal/guarded_run.py --script train_sft_modal.py --log /tmp/t.log -- \\
        --train-rows sft_rows.train.jsonl --val-rows sft_rows.val.jsonl --config toolinj/configs/sft_lora_v1.yaml --tag sft1-test --max-steps 20
"""

import json
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]  # toolinj/
REPO = ROOT.parent
HALO_IMAGE = "public.ecr.aws/whitecircle/halo:hopper-1.3.0"

app = modal.App("toolinj-sft")
image = (
    modal.Image.from_registry(HALO_IMAGE)
    .entrypoint([])
    .run_commands("pip install --upgrade 'typing_extensions>=4.14' 'aiohttp>=3.12' 'whitehalo==1.3.0'")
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
    .add_local_dir(ROOT / "train", "/root/toolinj/train", ignore=["__pycache__", "*.pyc"])
    .add_local_dir(ROOT / "eval", "/root/toolinj/eval", ignore=["__pycache__", "*.pyc"])
)
cache = modal.Volume.from_name("toolinj-cache", create_if_missing=True, version=2)
FIXED = ("model_name_or_path", "output_dir", "dataset")  # set below, not taken from the YAML


@app.function(image=image, gpu="H100", volumes={"/cache": cache}, timeout=3 * 60 * 60, retries=0)
def train(tag: str, config_text: str, train_rows: str, val_rows: str, max_steps: int | None) -> dict:
    import os  # noqa: PLC0415 - the container's own modules
    import subprocess  # noqa: PLC0415
    import time  # noqa: PLC0415

    import whitehalo as wh  # noqa: PLC0415 - only in the Halo image
    import yaml  # noqa: PLC0415

    t0 = time.time()
    for sub in ("hf/datasets", "halo/tmp", "halo/data", "halo/checkpoints", "models"):
        Path("/cache", sub).mkdir(parents=True, exist_ok=True)
    work = Path(f"/cache/halo/data/{tag}")
    work.mkdir(parents=True, exist_ok=True)
    (work / "train.jsonl").write_text(train_rows)
    (work / "val.jsonl").write_text(val_rows)
    data_dir = work / "dataset"
    subprocess.run(["python", "sft_data.py", "build", "--train", str(work / "train.jsonl"), "--val", str(work / "val.jsonl"), "--out", str(data_dir)],
                   cwd="/root/toolinj/train", check=True)
    cfg_yaml = yaml.safe_load(config_text)
    if max_steps:
        cfg_yaml.update({"max_steps": max_steps, "eval_steps": max_steps, "save_strategy": "steps", "save_steps": max_steps})
    out = Path(f"/cache/halo/checkpoints/{tag}")
    os.chdir("/workspace")
    cfg = wh.InlineConfig(
        model_name_or_path=cfg_yaml["model_name_or_path"], output_dir=out, dataset=(str(data_dir),),
        extra=tuple(wh.ConfigEntry(key=k, value=v) for k, v in cfg_yaml.items() if k not in FIXED),
    )
    result = wh.sft(cfg)
    cache.commit()
    stages = {"train_done": round(time.time() - t0, 1), "returncode": result.returncode}
    print("STAGE", json.dumps(stages), flush=True)
    if result.returncode != 0:
        return {"stages": stages}
    ckpts = sorted(out.glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[1]))
    last = ckpts[-1]
    state = json.loads((last / "trainer_state.json").read_text()) if (last / "trainer_state.json").exists() else {}
    merged_all = {}
    for ck in ckpts:  # every saved checkpoint (one per epoch) is merged, so each can be evaluated
        dest = Path(f"/cache/models/{tag}-{ck.name}")
        subprocess.run(["python", "scripts/after_training/merge_peft_adapters.py", "--adapter_dir", str(ck), "--output_dir", str(dest)],
                       cwd="/workspace", check=True)
        merged_all[ck.name] = str(dest)
        cache.commit()
    merged = Path(merged_all[last.name])
    stages["merged"] = round(time.time() - t0, 1)
    print("STAGE", json.dumps(stages), flush=True)
    return {"stages": stages, "checkpoint": str(last), "merged": str(merged), "merged_all": merged_all,
            "merged_files": {p.name: p.stat().st_size for p in merged.iterdir() if p.is_file()},
            "log_history": state.get("log_history", []),
            "adapter_config.json": (last / "adapter_config.json").read_text(),
            "adapter_model.safetensors": (last / "adapter_model.safetensors").read_bytes()}


@app.local_entrypoint()
def main(train_rows: str, val_rows: str, config: str, tag: str, max_steps: int = 0,
         out: str = str(Path.home() / "toolinj_results")) -> None:
    res = train.remote(tag, Path(config).read_text(), Path(train_rows).read_text(), Path(val_rows).read_text(), max_steps or None)
    dest = Path(out) / f"train-{tag}"
    dest.mkdir(parents=True, exist_ok=True)
    if "adapter_model.safetensors" in res:
        (dest / "adapter_model.safetensors").write_bytes(res.pop("adapter_model.safetensors"))
        (dest / "adapter_config.json").write_text(res.pop("adapter_config.json"))
    (dest / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "log_history"}, indent=1))
    for row in res.get("log_history", []):
        if "eval_loss" in row or "loss" in row:
            print({k: row[k] for k in ("step", "loss", "eval_loss") if k in row})
    print(f"results -> {dest}")
    if res["stages"].get("returncode", 1) != 0:
        raise SystemExit(1)
