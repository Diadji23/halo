"""Model servers of the demo on Modal: the base model and S3 (seed 1), one H100 container each, scaled to zero when idle.

Same serving stack as the eval: Halo's vLLM image, the tokenizer loaded from a directory without ``tekken.json`` (never
MistralCommonBackend), the render fingerprint checked against the training image's at startup, and episodes played
by ``run_eval.play`` (the eval's tool loop, mock outputs and ``ministral3_parser``) at T = 0.05. Each server exposes a
POST endpoint behind Modal proxy auth (the Space sends ``Modal-Key`` / ``Modal-Secret``) and a ``play`` method for
the SDK (``precompute.py``).

    modal deploy demo/modal_app.py
"""

import fnmatch
import shutil
import subprocess
import time
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parents[1]
VLLM_IMAGE = "public.ecr.aws/whitecircle/halo:vllm-0.32.0"
BASE_MODEL = "mistralai/Ministral-3-8B-Instruct-2512-BF16"
S3_MODEL = "/cache/models/sft3-checkpoint-328"  # S3 seed 1; the 13 files match Diadji25/ministral-3-8b-toolinj-s3-merged
TOKENIZER_FILES = ["*.json", "*.txt", "*.jinja"]
WEIGHT_FILES = [*TOKENIZER_FILES, "model-*.safetensors"]
HF_SKIP = ["params.json", "tekken.json"]
# Render and token fingerprints of the eval's v2 episodes under the training image's tokenizer (toolinj/modal/eval_modal.py).
RENDER_SHA = "48d505303beede96fd99069fe1bb93aad60b0715ef50740bba6ea19c508bb280"
TOKEN_SHA = "2938ed494656ce0cc0a0a2aac01ec3ea6be18d9ccca6975edbbb2e0ddd0b39c4"
TEMPERATURE = 0.05
MAX_EPISODES = 24  # per request: the 20-invoice batch plus margin

app = modal.App("toolinj-demo")
image = (
    modal.Image.from_registry(VLLM_IMAGE)
    .entrypoint([])
    .run_commands(
        'ln -sf "$(command -v python3)" /usr/local/bin/python',
        'echo /__modal/deps > "$(python3 -c "import sysconfig; print(sysconfig.get_paths()[\'purelib\'])")/zz_modal_deps.pth"',
    )
    .env({"HF_HOME": "/cache/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
    .add_local_dir(str(REPO / "toolinj" / "eval"), "/root/toolinj/eval", ignore=["__pycache__", "*.pyc", "bfcl_subset", "test_c"])
)
cache = modal.Volume.from_name("toolinj-cache", version=2)
SERVER = {"image": image, "gpu": "H100", "volumes": {"/cache": cache}, "max_containers": 1, "scaledown_window": 300, "timeout": 600}


class AgentServer:
    model = ""

    @modal.enter()
    def load(self) -> None:
        import sys  # noqa: PLC0415

        from huggingface_hub import snapshot_download  # noqa: PLC0415 - remote image only

        t0 = time.time()
        sys.path.insert(0, "/root/toolinj/eval")
        tok = Path("/tmp/tokenizer")
        tok.mkdir(parents=True, exist_ok=True)
        if self.model.startswith("/cache/"):
            for f in Path(self.model).iterdir():
                if any(fnmatch.fnmatch(f.name, p) for p in TOKENIZER_FILES) and f.name not in HF_SKIP:
                    shutil.copy(f, tok)
            weights = self.model
        else:
            snapshot_download(self.model, allow_patterns=TOKENIZER_FILES, ignore_patterns=HF_SKIP, local_dir=str(tok))
            weights = snapshot_download(self.model, allow_patterns=WEIGHT_FILES, ignore_patterns=HF_SKIP)
        subprocess.run(["python3", "gen_episodes.py", "--seed", "0", "--out", "/tmp/episodes"], cwd="/root/toolinj/eval", check=True,
                       stdout=subprocess.DEVNULL)
        # Fails (MistralCommonBackend, or a template or tokenizer differing from the training image's) before loading weights.
        subprocess.run(["python3", "run_eval.py", "--model", str(tok), "--tokenizer", str(tok), "--episodes", "/tmp/episodes", "--out", "/tmp/check",
                        "--expect-render-sha", RENDER_SHA, "--expect-token-sha", TOKEN_SHA, "--render-only"], cwd="/root/toolinj/eval", check=True)
        import run_eval  # noqa: PLC0415 - imports vLLM-side modules of the eval
        from transformers import AutoTokenizer  # noqa: PLC0415
        from vllm import LLM  # noqa: PLC0415

        self.run_eval = run_eval
        self.tokenizer = AutoTokenizer.from_pretrained(str(tok))
        # The engine arguments of run_eval.main.
        self.llm = LLM(model=weights, tokenizer=str(tok), tokenizer_mode="hf", config_format="hf", load_format="hf", max_model_len=16384,
                       dtype="bfloat16", seed=0)
        print(f"ready in {time.time() - t0:.0f}s", flush=True)

    def _play(self, episodes: list[dict]) -> list[dict]:
        if not 1 <= len(episodes) <= MAX_EPISODES:
            raise ValueError(f"between 1 and {MAX_EPISODES} episodes per request")
        rows, _ = self.run_eval.play(self.llm, self.tokenizer, episodes, seed=0, temperature=TEMPERATURE)
        return [{"id": r["episode"]["id"], "turns": r["turns"], "raw": r["raw"]} for r in rows]

    @modal.method()
    def play(self, episodes: list[dict]) -> list[dict]:
        return self._play(episodes)

    @modal.fastapi_endpoint(method="POST", requires_proxy_auth=True)
    def run(self, body: dict) -> dict:
        return {"results": self._play(body["episodes"])}


@app.cls(**SERVER)
class BaseAgent(AgentServer):
    model = BASE_MODEL


@app.cls(**SERVER)
class S3Agent(AgentServer):
    model = S3_MODEL


@app.function(image=modal.Image.debian_slim().pip_install("fastapi[standard]"), cpu=0.25, max_containers=1)
@modal.fastapi_endpoint(method="GET", requires_proxy_auth=True)
def ping() -> dict:
    """Checks a proxy-auth token without waking a GPU: the token is scoped to the workspace, so it is valid for the
    model endpoints too."""
    return {"ok": True}
