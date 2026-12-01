"""Serve llama-server with the app's Q3 GGUF and mmproj on one Modal L4 (eval only, DECISIONS D21 and D24).

The app never imports this. NOT RUN AGAINST MODAL YET: the image build and the endpoint are untested.

From the repo root:
    backend\\venv\\Scripts\\python backend\\scripts\\cloud\\modal_llama.py --dry-run    # what would be deployed and sent; no network
    modal deploy backend\\scripts\\cloud\\modal_llama.py                              # prints the endpoint URL; add /v1
    modal app stop maneframe-llama                                                  # after the runs
Setup (docs/MANUAL_CHECKS.md, MC-13): `pip install -r backend/requirements-cloud.txt`, a Modal token, the two model
files in the Volume, and a Modal secret holding LLAMA_API_KEY (llama-server then refuses requests without it).
The eval run: eval_commentary.py --backend modal --arm <name> --gpu-usd-per-second <L4 price>.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

try:
    import modal
except ImportError:  # only --dry-run and the tests work without the SDK
    modal = None

APP_NAME = "maneframe-llama"
VOLUME_NAME = "maneframe-models"
SECRET_NAME = "maneframe-llama-key"  # holds LLAMA_API_KEY
GPU = "L4"
PORT = 8080
MODELS_DIR = "/models"
MODEL_FILE = "Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf"  # the file the local arm serves
MMPROJ_FILE = "mmproj-Qwen3.6-35B-F16.gguf"
LLAMA_TAG = "b10679"  # the llama.cpp build used on the PC (docs/BENCHMARKS.md)
BASE_IMAGE = "nvidia/cuda:12.4.0-devel-ubuntu22.04"
PYTHON_VERSION = "3.12"
CUDA_ARCH = "89"  # build the CUDA kernels for the L4 (sm_89) only
APT_PACKAGES = ["git", "build-essential", "cmake", "libcurl4-openssl-dev", "libssl-dev"]
BUILD_COMMANDS = [
    f"git clone --depth 1 --branch {LLAMA_TAG} https://github.com/ggml-org/llama.cpp /llama.cpp",
    "cmake -S /llama.cpp -B /llama.cpp/build -DGGML_CUDA=ON -DGGML_NATIVE=OFF -DCMAKE_BUILD_TYPE=Release "
    f"-DCMAKE_CUDA_ARCHITECTURES={CUDA_ARCH}",
    "cmake --build /llama.cpp/build --config Release --target llama-server -j 8",
]
SERVER_BIN = "/llama.cpp/build/bin/llama-server"
CTX = 8192  # as in the local runs
SCALEDOWN_SECONDS = 120  # how long an idle container stays up (billed) before it stops
STARTUP_TIMEOUT_SECONDS = 900
FUNCTION_TIMEOUT_SECONDS = 3600


def server_command() -> list:
    return [
        SERVER_BIN, "-m", f"{MODELS_DIR}/{MODEL_FILE}", "--mmproj", f"{MODELS_DIR}/{MMPROJ_FILE}",
        "-c", str(CTX), "-np", "1", "-ngl", "99", "--jinja", "--host", "0.0.0.0", "--port", str(PORT),
    ]


def start_server() -> "subprocess.Popen":
    """Start llama-server in the container. Refuses to serve without an API key or without both model files."""
    if not os.environ.get("LLAMA_API_KEY"):
        raise RuntimeError(f"LLAMA_API_KEY is not set: the Modal secret {SECRET_NAME} must define it")
    for name in (MODEL_FILE, MMPROJ_FILE):
        if not os.path.exists(f"{MODELS_DIR}/{name}"):
            raise RuntimeError(f"{name} is not in the Volume {VOLUME_NAME}")
    return subprocess.Popen(server_command())


def deploy_spec() -> dict:
    return {
        "app": APP_NAME, "gpu": GPU, "max_containers": 1, "port": PORT,
        "image": {"base": BASE_IMAGE, "add_python": PYTHON_VERSION, "apt": APT_PACKAGES, "build": BUILD_COMMANDS},
        "volume": {"name": VOLUME_NAME, "mounted_at": MODELS_DIR, "files": [MODEL_FILE, MMPROJ_FILE]},
        "secret": SECRET_NAME, "server_command": server_command(),
        "scaledown_window_s": SCALEDOWN_SECONDS, "startup_timeout_s": STARTUP_TIMEOUT_SECONDS,
        "function_timeout_s": FUNCTION_TIMEOUT_SECONDS,
    }


if modal is not None:
    image = (
        modal.Image.from_registry(BASE_IMAGE, add_python=PYTHON_VERSION)
        .apt_install(*APT_PACKAGES)
        .run_commands(*BUILD_COMMANDS)
        .entrypoint([])
    )
    app = modal.App(APP_NAME, image=image)

    @app.function(
        gpu=GPU,
        volumes={MODELS_DIR: modal.Volume.from_name(VOLUME_NAME)},
        secrets=[modal.Secret.from_name(SECRET_NAME)],
        timeout=FUNCTION_TIMEOUT_SECONDS,
        scaledown_window=SCALEDOWN_SECONDS,
        max_containers=1,
    )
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
        print("Nothing was deployed. Use --dry-run to see the plan, or: modal deploy backend/scripts/cloud/modal_llama.py")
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
    spec = eval_backends.resolve_backend("modal", dry_run=True)
    print("WOULD SEND (nothing is sent by this command)")
    print(eval_backends.format_plan(eval_backends.request_plan(spec, clips, prepared, "hype", args.runs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
