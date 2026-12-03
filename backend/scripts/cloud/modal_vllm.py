"""Serve Qwen/Qwen3.6-35B-A3B at bf16 (full precision) with vLLM on one Modal H200 (eval only, DECISIONS D21 and D26).

The app never imports this.

From the repo root:
    backend\\venv\\Scripts\\python backend\\scripts\\cloud\\modal_vllm.py --dry-run   # what would be deployed and sent; no network
    modal run backend\\scripts\\cloud\\modal_vllm.py::download                       # once, on CPU: weights into a Volume
    modal deploy backend\\scripts\\cloud\\modal_vllm.py                              # prints the endpoint URL; add /v1
    modal app stop maneframe-vllm                                                   # after the runs
It needs the Modal secret that holds LLAMA_API_KEY (docs/MANUAL_CHECKS.md, MC-13); the server refuses every request
without that key, except /health. The eval run: eval_commentary.py --backend modal_vllm --arm <name> --base-url <url>/v1
--gpu-usd-per-second <H200 price>.
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

try:
    import modal
except ImportError:  # only --dry-run and the tests work without the SDK
    modal = None

APP_NAME = "maneframe-vllm"
VOLUME_NAME = "maneframe-vllm-weights"
SECRET_NAME = "maneframe-llama-key"  # holds LLAMA_API_KEY; the same key as the llama-server deployment
GPU = "H200"
PORT = 8000
MODEL_ID = "Qwen/Qwen3.6-35B-A3B"
REVISION = "345d467b117d1fd5eda9b879a5988de9ae5f47a7"  # main on 2026-12-01; as in eval_backends.py
WEIGHTS_DIR = "/weights"
MODEL_PATH = f"{WEIGHTS_DIR}/Qwen3.6-35B-A3B/{REVISION}"  # the eval checks that the server loads this revision
MARKER = "download_complete.json"
VLLM_VERSION = "0.34.0"
HF_HUB_VERSION = "2.5.0"  # for the download image
BASE_IMAGE = "nvidia/cuda:12.9.0-devel-ubuntu22.04"
PYTHON_VERSION = "3.12"
MAX_MODEL_LEN = 8192  # as the llama-server arms
MAX_IMAGES = 6  # FRAMES_PER_WINDOW
MIDDLEWARE = "modal_vllm.RequireKey"  # this file, as the container imports it
CONTAINER_SOURCE = "/root"  # where Modal puts this file
OPEN_PATHS = ("/health",)
MAX_CONCURRENT_INPUTS = 8  # requests Modal passes to the one container at once (its default is 1); teacher_data.py sends 4
SCALEDOWN_SECONDS = 120  # how long an idle container stays up (billed) before it stops
STARTUP_TIMEOUT_SECONDS = 1800
FUNCTION_TIMEOUT_SECONDS = 3600
DOWNLOAD_TIMEOUT_SECONDS = 3600
DOWNLOAD_CPU = 8
DOWNLOAD_MEMORY_MIB = 16384


class RequireKey:
    """ASGI middleware: every path except /health needs the bearer key. vLLM's own --api-key check (0.34.0) guards only
    some path prefixes and leaves, for example, /invocations open."""

    def __init__(self, app, key=None):
        self.app = app
        self.key = key if key is not None else os.environ.get("VLLM_API_KEY", "")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope["type"] == "http" and scope.get("path") in OPEN_PATHS):
            return await self.app(scope, receive, send)
        given = dict(scope.get("headers") or []).get(b"authorization", b"")
        if self.key and secrets.compare_digest(given, f"Bearer {self.key}".encode("utf-8")):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b'{"error": "Unauthorized"}'})


def server_command() -> list:
    return [
        "vllm", "serve", MODEL_PATH, "--served-model-name", MODEL_ID, "--dtype", "bfloat16",
        "--max-model-len", str(MAX_MODEL_LEN), "--limit-mm-per-prompt", json.dumps({"image": MAX_IMAGES, "video": 0}),
        "--middleware", MIDDLEWARE, "--host", "0.0.0.0", "--port", str(PORT),
    ]


def server_env(base) -> dict:
    """The server's environment. The key goes in a variable, never on the command line (vLLM logs its arguments)."""
    key = base.get("LLAMA_API_KEY")
    if not key:
        raise RuntimeError(f"LLAMA_API_KEY is not set: the Modal secret {SECRET_NAME} must define it")
    old = base.get("PYTHONPATH")
    return {**base, "VLLM_API_KEY": key, "HF_HUB_OFFLINE": "1",
            "PYTHONPATH": CONTAINER_SOURCE + (":" + old if old else "")}


def start_server() -> "subprocess.Popen":
    """Start vLLM in the container. Refuses to serve without an API key or without a finished download."""
    env = server_env(dict(os.environ))
    if not os.path.exists(f"{MODEL_PATH}/{MARKER}"):
        raise RuntimeError(f"The weights are not in the Volume {VOLUME_NAME}: run modal_vllm.py::download first")
    return subprocess.Popen(server_command(), env=env)


def fetch_weights(snapshot_download, folder: str = MODEL_PATH, clock=time.monotonic) -> dict:
    """Download the pinned revision into `folder`, check that every weight shard is there, and note it in a marker file."""
    root = Path(folder)
    marker = root / MARKER
    if marker.exists():
        return {**json.loads(marker.read_text(encoding="utf-8")), "already_present": True}
    began = clock()
    snapshot_download(repo_id=MODEL_ID, revision=REVISION, local_dir=str(root))
    index = json.loads((root / "model.safetensors.index.json").read_text(encoding="utf-8"))
    shards = sorted(set(index["weight_map"].values()))
    missing = [name for name in shards if not (root / name).is_file()]
    if missing:
        raise RuntimeError(f"The download is incomplete; missing: {', '.join(missing)}")
    info = {
        "model": MODEL_ID, "revision": REVISION, "shards": len(shards),
        "shard_bytes": sum((root / name).stat().st_size for name in shards), "seconds": round(clock() - began, 1),
    }
    marker.write_text(json.dumps(info), encoding="utf-8")
    return info


def deploy_spec() -> dict:
    return {
        "app": APP_NAME, "gpu": GPU, "max_containers": 1, "max_concurrent_inputs": MAX_CONCURRENT_INPUTS, "port": PORT,
        "model": MODEL_ID, "revision": REVISION, "dtype": "bfloat16", "max_model_len": MAX_MODEL_LEN,
        "image": {"base": BASE_IMAGE, "add_python": PYTHON_VERSION, "pip": [f"vllm=={VLLM_VERSION}"]},
        "volume": {"name": VOLUME_NAME, "mounted_at": WEIGHTS_DIR, "model_path": MODEL_PATH},
        "download": {"gpu": None, "cpu": DOWNLOAD_CPU, "memory_mib": DOWNLOAD_MEMORY_MIB,
                     "pip": [f"huggingface_hub=={HF_HUB_VERSION}"]},
        "secret": SECRET_NAME, "server_command": server_command(),
        "scaledown_window_s": SCALEDOWN_SECONDS, "startup_timeout_s": STARTUP_TIMEOUT_SECONDS,
        "function_timeout_s": FUNCTION_TIMEOUT_SECONDS,
    }


if modal is not None:
    app = modal.App(APP_NAME)
    weights = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    download_image = (
        modal.Image.debian_slim(python_version=PYTHON_VERSION)
        .uv_pip_install(f"huggingface_hub=={HF_HUB_VERSION}")
        .env({"HF_XET_HIGH_PERFORMANCE": "1"})
    )
    vllm_image = (
        modal.Image.from_registry(BASE_IMAGE, add_python=PYTHON_VERSION)
        .entrypoint([])
        .uv_pip_install(f"vllm=={VLLM_VERSION}")
    )

    @app.function(
        image=download_image,
        volumes={WEIGHTS_DIR: weights},
        cpu=DOWNLOAD_CPU,
        memory=DOWNLOAD_MEMORY_MIB,
        timeout=DOWNLOAD_TIMEOUT_SECONDS,
        max_containers=1,
    )
    def download() -> None:
        from huggingface_hub import snapshot_download

        info = fetch_weights(snapshot_download)
        weights.commit()
        print("DOWNLOAD " + json.dumps(info))

    @app.function(
        image=vllm_image,
        gpu=GPU,
        volumes={WEIGHTS_DIR: weights},
        secrets=[modal.Secret.from_name(SECRET_NAME)],
        timeout=FUNCTION_TIMEOUT_SECONDS,
        scaledown_window=SCALEDOWN_SECONDS,
        max_containers=1,
    )
    @modal.concurrent(max_inputs=MAX_CONCURRENT_INPUTS)
    @modal.web_server(PORT, startup_timeout=STARTUP_TIMEOUT_SECONDS)
    def serve() -> None:
        start_server()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be deployed and what the eval would send; no network")
    parser.add_argument("--clips", type=Path, help="clip list for the 'sent' part (default: eval/clips.txt)")
    parser.add_argument("--prepared-dir", type=Path, help="folder with the prepared clip copies (default: <clip folder>/prepared)")
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    if not args.dry_run:
        print("Nothing was deployed. Use --dry-run to see the plan, or: modal deploy backend/scripts/cloud/modal_vllm.py")
        return 2

    scripts = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(scripts))
    sys.path.insert(0, str(scripts.parent))
    import eval_backends
    import eval_commentary as ev

    print("WOULD DEPLOY (nothing is deployed by this command)")
    print(json.dumps(deploy_spec(), indent=2))
    clips_file = args.clips or ev.CLIPS_FILE
    clips = ev.parse_clip_list(clips_file.read_text(encoding="utf-8")) if clips_file.exists() else []
    if not clips:
        print(f"No clips listed in {clips_file}, so there is nothing to send")
        return 2
    prepared = args.prepared_dir or Path(clips[0]).parent / "prepared"
    spec = eval_backends.resolve_backend("modal_vllm", dry_run=True)
    print("WOULD SEND (nothing is sent by this command)")
    print(eval_backends.format_plan(eval_backends.request_plan(spec, clips, prepared, "hype", args.runs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
