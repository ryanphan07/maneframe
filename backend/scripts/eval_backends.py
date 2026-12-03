"""Backend choice for scripts/eval_commentary.py (eval only, DECISIONS D21, D24 to D26): local (default), modal
(llama-server on an L4), modal_vllm (full precision on an H200, scripts/cloud/modal_vllm.py), openrouter.

Nothing in backend/app imports this. An arm run (`eval_commentary.py --arm NAME`) wraps the LLM client of the eval
process in RecordingClient, which applies the backend's overrides (base URL, model id, API key env var, extra request
body) to each request and records what came back. Without --arm the eval script never touches the client.

Cloud backends send frames of the clips off this PC: only clips the owner has cleared for sharing (D21).
"""
import asyncio
import datetime
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
ENV_FILE = BACKEND_DIR / ".env"

BACKENDS = ("local", "modal", "modal_vllm", "openrouter")
MODAL_BACKENDS = ("modal", "modal_vllm")  # billed per GPU second
ARM_FIELDS = ["arm", "backend", "model_id", "provider", "quantization", "commit"]
LLAMA_GGUF = "Qwen3.6-35B-A3B-UD-Q3_K_XL"  # what both llama-server arms must serve (local: unless --expect-gguf)
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = "qwen/qwen3.6-35b-a3b"
OPENROUTER_ROUTING = {  # D25
    "quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": True,
}
VLLM_MODEL = "Qwen/Qwen3.6-35B-A3B"  # the Hugging Face id the vLLM server (D26) must report
VLLM_REVISION = "345d467b117d1fd5eda9b879a5988de9ae5f47a7"  # main on 2026-12-01; as in cloud/modal_vllm.py
VLLM_CTX = 8192  # as the llama-server arms
VLLM_READY_TIMEOUT = 1800.0  # seconds: about 72 GB of weights are loaded on a cold start
LLAMA_READY_TIMEOUT = 900.0
OPENROUTER_KEY_ENV = "OPENROUTER_API_KEY"
MODAL_KEY_ENV = "MODAL_LLAMA_API_KEY"
MODAL_URL_ENV = "MODAL_LLAMA_BASE_URL"
LOCAL_PROVIDERS = {
    "local": "llama-server, this PC", "modal": "Modal L4, llama-server", "modal_vllm": "Modal H200, vLLM",
}
FATAL_STATUSES = (401, 402, 403, 404)  # bad key, no credit, refused, no such model or endpoint: retrying cannot help
COST_NOTE = (
    "GPU seconds are measured by this script: cold start (first health request to ready) plus the time from ready to "
    "the last reply. Not included: the idle time before Modal scales the container down, and CPU and memory charges."
)


@dataclass
class BackendSpec:
    name: str
    base_url: str
    model: Optional[str] = None  # None: send what the app sends (LLM_MODEL)
    api_key_env: Optional[str] = None  # None: the app's LLM_API_KEY
    extra_body: Dict[str, Any] = field(default_factory=dict)  # merged over the app's extra_body, key by key
    drop_body_keys: Tuple[str, ...] = ()  # keys of the app's extra_body that are not sent
    own_client: bool = False  # False: wrap the app's client as it is
    require_schema: bool = False  # True: a request without the app's JSON schema is not sent

    def merged_extra_body(self, app_body: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        body = {k: v for k, v in (app_body or {}).items() if k not in self.drop_body_keys}
        body.update(self.extra_body)
        return body


def read_env(name: str, env_file: Path = ENV_FILE) -> Optional[str]:
    """A real environment variable, else the value in backend/.env, else None. The value is never printed."""
    value = os.environ.get(name)
    if value:
        return value
    if env_file.exists():
        from dotenv import dotenv_values

        return dotenv_values(env_file, encoding="utf-8").get(name) or None
    return None


def resolve_backend(
    name: str,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    api_key_env: Optional[str] = None,
    extra_body: Optional[Dict[str, Any]] = None,
    env: Callable[[str], Optional[str]] = read_env,
    dry_run: bool = False,
) -> BackendSpec:
    """The backend's defaults with the given overrides. Raises ValueError for a setup that cannot or must not run."""
    from app.config import settings

    if name not in BACKENDS:
        raise ValueError(f"Unknown backend {name!r}. Choose from: {', '.join(BACKENDS)}")
    if extra_body is not None and not isinstance(extra_body, dict):
        raise ValueError("The extra request body must be a JSON object")
    if name == "local":
        spec = BackendSpec(name, base_url or settings.LLM_BASE_URL, model, api_key_env, dict(extra_body or {}),
                           own_client=bool(base_url or api_key_env))
    elif name in MODAL_BACKENDS:
        if name == "modal":
            url = base_url or env(MODAL_URL_ENV) or ("<" + MODAL_URL_ENV + ">/v1" if dry_run else None)
            hint = f" (or {MODAL_URL_ENV} in backend/.env)"
        else:  # its own deployment: the llama-server URL in .env is never used for it
            url = base_url or ("<vLLM endpoint>/v1" if dry_run else None)
            hint = ""
            model = model or VLLM_MODEL  # vLLM answers only to the name it serves
        if not url:
            raise ValueError(f"The {name} backend needs --base-url{hint}, ending in /v1")
        if not url.rstrip("/").endswith("/v1"):
            raise ValueError("The modal base URL must end in /v1")
        spec = BackendSpec(name, url.rstrip("/"), model, api_key_env or MODAL_KEY_ENV, dict(extra_body or {}),
                           own_client=True, require_schema=name == "modal_vllm")
    else:
        body: Dict[str, Any] = {
            "provider": dict(OPENROUTER_ROUTING),
            "reasoning": {"enabled": False},  # thinking off, as the app asks of llama-server
            "usage": {"include": True},  # ask for the cost of each call
        }
        body.update(extra_body or {})
        routing = body.get("provider")
        if not isinstance(routing, dict) or not routing.get("quantizations") \
                or routing.get("allow_fallbacks") is not False or routing.get("data_collection") != "deny" \
                or routing.get("require_parameters") is not True:
            raise ValueError(
                "OpenRouter provider routing must pin quantizations, set allow_fallbacks false, data_collection "
                "\"deny\" and require_parameters true (DECISIONS D24 and D25)"
            )
        spec = BackendSpec(name, (base_url or OPENROUTER_BASE_URL).rstrip("/"), model or OPENROUTER_MODEL,
                           api_key_env or OPENROUTER_KEY_ENV, body, ("chat_template_kwargs",), own_client=True)
    return spec


def quantization_of(model_id: str) -> str:
    """The quantization in a GGUF file name ("...-UD-Q3_K_XL.gguf" gives "UD-Q3_K_XL"), else "unknown"."""
    m = re.search(r"((?:UD-)?(?:IQ\d\w*|Q\d\w*|BF16|F16|F32))(?:\.gguf)?$", model_id, re.IGNORECASE)
    return m[1] if m else "unknown"


def gguf_stem(name: str) -> str:
    """A GGUF file name without its extension, in lower case."""
    return re.sub(r"\.gguf$", "", name.strip().lower())


def git_commit(repo: Path = REPO_DIR) -> str:
    """Short hash of HEAD, with "+dirty" when tracked files differ from it."""
    def run(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

    commit = run("rev-parse", "--short=10", "HEAD")
    return commit + ("+dirty" if run("status", "--porcelain", "--untracked-files=no") else "")


def call_record(response: Any, latency: float, request: Dict[str, Any]) -> Dict[str, Any]:
    """What one reply says about itself: provider, model, latency, and the usage and cost fields as returned."""
    data = response.model_dump() if hasattr(response, "model_dump") else dict(vars(response))
    usage = data.get("usage")
    if usage is not None and not isinstance(usage, dict):
        usage = usage.model_dump() if hasattr(usage, "model_dump") else dict(vars(usage))
    choices = data.get("choices") or []
    first = choices[0] if choices else None
    finish = first.get("finish_reason") if isinstance(first, dict) else getattr(first, "finish_reason", None)
    return {
        "ok": bool(choices),
        "provider": data.get("provider"),
        "model": data.get("model"),
        "request_model": request.get("model"),
        "id": data.get("id"),
        "latency_s": round(latency, 3),
        "finish_reason": finish,
        "schema_sent": "response_format" in request,
        "usage": usage,
        "cost": (usage or {}).get("cost"),
        "cost_details": (usage or {}).get("cost_details"),
        **({"error": data["error"]} if data.get("error") else {}),
    }


class SchemaRequired(Exception):
    """The app's retry without the JSON schema, refused for a backend that must not be loosened."""


class RecordingClient:
    """Stands in for llm.llm_client: applies a BackendSpec to each chat request and appends one record per call."""

    def __init__(self, inner: Any, spec: BackendSpec, log: List[Dict[str, Any]], clock: Callable[[], float] = time.monotonic):
        self.inner, self.spec, self.log, self.clock = inner, spec, log, clock
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        if self.spec.model:
            kwargs["model"] = self.spec.model
        if self.spec.extra_body or self.spec.drop_body_keys:
            kwargs["extra_body"] = self.spec.merged_extra_body(kwargs.get("extra_body"))
        if self.spec.require_schema and "response_format" not in kwargs:
            error = "not sent: this arm does not send a request without the JSON schema"
            self.log.append({"ok": False, "request_model": kwargs.get("model"), "latency_s": 0.0, "schema_sent": False,
                             "status": None, "error": error})
            raise SchemaRequired(error)
        began = self.clock()
        try:
            response = await self.inner.chat.completions.create(**kwargs)
        except Exception as exc:
            self.log.append({
                "ok": False, "request_model": kwargs.get("model"), "latency_s": round(self.clock() - began, 3),
                "schema_sent": "response_format" in kwargs, "status": getattr(exc, "status_code", None),
                "error": f"{type(exc).__name__}: {str(exc)[:500]}",
            })
            raise
        self.log.append(call_record(response, self.clock() - began, kwargs))
        return response


def _server_root(base_url: str) -> str:
    return re.sub(r"/v1/?$", "", base_url)


def _auth(api_key: Optional[str]) -> Dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def wait_ready(
    base_url: str, api_key: Optional[str], http: Any, timeout: float = 900.0, poll: float = 2.0,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Poll llama-server's /health until it answers 200; seconds from the first request (the cold start)."""
    url = _server_root(base_url) + "/health"
    began = clock()
    while True:
        try:
            status: Any = http.get(url, headers=_auth(api_key)).status_code
        except Exception as exc:  # the container is still starting
            status = type(exc).__name__
        elapsed = clock() - began
        if status == 200:
            return elapsed
        if status in FATAL_STATUSES or elapsed >= timeout:
            raise SystemExit(f"The server did not become ready after {elapsed:.0f} s (last answer: {status})")
        sleep(poll)


def server_model_id(base_url: str, api_key: Optional[str], http: Any) -> str:
    """The file name of the model the server's /v1/models lists first (llama-server reports the GGUF path)."""
    try:
        response = http.get(base_url.rstrip("/") + "/models", headers=_auth(api_key))
        response.raise_for_status()
        model = response.json()["data"][0]["id"]
    except Exception as exc:
        raise SystemExit(f"No model list from the server ({type(exc).__name__}): is llama-server answering?")
    return re.split(r"[\\/]", model)[-1]


def vllm_server_info(base_url: str, api_key: Optional[str], http: Any) -> Dict[str, Any]:
    """What the vLLM server says it serves: /v1/models (stops unless it is the pinned model, revision and length) and
    /version."""
    try:
        response = http.get(base_url.rstrip("/") + "/models", headers=_auth(api_key))
        response.raise_for_status()
        entry = response.json()["data"][0]
        model = entry["id"]
    except Exception as exc:
        raise SystemExit(f"No model list from the server ({type(exc).__name__}): is vLLM answering?")
    root, length = str(entry.get("root") or ""), entry.get("max_model_len")
    if model != VLLM_MODEL:
        raise SystemExit(f"The server serves {model}, not {VLLM_MODEL}; this arm needs that model")
    if VLLM_REVISION not in root:
        raise SystemExit(f"The server loads {root or 'an unnamed path'}, not revision {VLLM_REVISION}")
    if length != VLLM_CTX:
        raise SystemExit(f"The server's maximum length is {length}, not {VLLM_CTX}")
    try:
        version = http.get(_server_root(base_url) + "/version", headers=_auth(api_key)).json().get("version")
    except Exception:  # informative only
        version = None
    return {"model": model, "root": root, "max_model_len": length, "server_version": version}


def modal_cost(rate: float, cold_start: float, run: float, window_seconds: List[float]) -> Dict[str, Any]:
    """GPU cost of one run: measured seconds times the GPU's price per second."""
    total = sum(window_seconds)
    n = len(window_seconds)
    return {
        "usd_per_gpu_second": rate,
        "cold_start_seconds": round(cold_start, 1),
        "run_seconds": round(run, 1),
        "gpu_seconds": round(cold_start + run, 1),
        "window_seconds_total": round(total, 1),
        "windows": n,
        "cold_start_usd": round(cold_start * rate, 6),
        "run_usd": round(run * rate, 6),
        "total_usd": round((cold_start + run) * rate, 6),
        "usd_per_window": round(total * rate / n, 6) if n else None,  # inference only, without the cold start
        "note": COST_NOTE,
    }


def api_cost(calls: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Cost as the API returned it, summed. Calls without a cost field are counted, not guessed."""
    answered = [c for c in calls if c.get("ok")]
    costs = [c["cost"] for c in answered if c.get("cost") is not None]
    return {
        "total_usd": round(sum(costs), 6) if costs else None,
        "calls_with_cost": len(costs),
        "calls_without_cost": len(answered) - len(costs),
        "failed_calls": len(calls) - len(answered),
    }


class ArmRun:
    """One arm run: installs the recording client, checks the server, and describes the run for the CSV and stats file."""

    def __init__(
        self, arm: str, spec: BackendSpec, commit: str, usd_per_second: Optional[float] = None,
        rate_date: Optional[str] = None, http: Any = None, clock: Callable[[], float] = time.monotonic,
        expect_gguf: Optional[str] = None,
    ):
        if expect_gguf is not None and (spec.name != "local" or not gguf_stem(expect_gguf)):
            raise ValueError("--expect-gguf needs a GGUF name and the local backend")
        if spec.name in MODAL_BACKENDS and (usd_per_second is None or not usd_per_second > 0):
            raise ValueError(
                f"The {spec.name} backend needs --gpu-usd-per-second (older name: --l4-usd-per-second), the GPU's price "
                "on Modal's pricing page on the day of the run")
        self.arm, self.spec, self.commit, self.clock, self.http = arm, spec, commit, clock, http
        self.usd_per_second = usd_per_second
        self.expect_gguf = expect_gguf
        self.rate_date = rate_date or datetime.date.today().isoformat()
        self.calls: List[Dict[str, Any]] = []
        self.failed_windows: List[Dict[str, Any]] = []
        self.api_key: Optional[str] = None
        self.model_id = spec.model or ""
        self.quantization = ""
        self.cold_start: Optional[float] = None
        self.ready_at: Optional[float] = None
        self.server: Dict[str, Any] = {}  # what a vLLM server reported

    def install(self) -> None:
        """Point the eval process's LLM client at this backend."""
        from app.config import settings
        from app.services import llm

        if self.spec.api_key_env:
            self.api_key = read_env(self.spec.api_key_env)
            if not self.api_key:
                raise SystemExit(f"{self.spec.api_key_env} is not set (backend/.env or the environment)")
        else:
            self.api_key = settings.LLM_API_KEY
        inner = llm.llm_client
        if self.spec.own_client:
            inner = llm.AsyncOpenAI(base_url=self.spec.base_url, api_key=self.api_key, timeout=settings.LLM_TIMEOUT, max_retries=0)
        llm.llm_client = RecordingClient(inner, self.spec, self.calls, self.clock)

    def start(self) -> None:
        """Before the first window: wake a Modal server (timed apart), and check which model the server serves."""
        if self.spec.name == "openrouter":
            self.quantization = ",".join(self.spec.extra_body["provider"]["quantizations"])
        else:
            http = self.http
            if http is None:
                import httpx

                http = httpx.Client(timeout=600.0, follow_redirects=True)
            if self.spec.name in MODAL_BACKENDS:
                print("  waiting for the Modal server", flush=True)
                timeout = VLLM_READY_TIMEOUT if self.spec.name == "modal_vllm" else LLAMA_READY_TIMEOUT
                self.cold_start = wait_ready(self.spec.base_url, self.api_key, http, timeout=timeout, clock=self.clock)
                print(f"  ready after {self.cold_start:.1f} s", flush=True)
            if self.spec.name == "modal_vllm":
                self.server = vllm_server_info(self.spec.base_url, self.api_key, http)
                self.model_id = self.server["model"]
                self.quantization = f"bf16@{VLLM_REVISION[:10]}"  # the dtype is set by the deployment, not reported
            else:
                self.model_id = server_model_id(self.spec.base_url, self.api_key, http)
                if self.expect_gguf is not None:
                    served = gguf_stem(self.model_id) == gguf_stem(self.expect_gguf)
                else:
                    served = LLAMA_GGUF.lower() in self.model_id.lower()
                if not served:
                    raise SystemExit(f"The server serves {self.model_id}, not {self.expect_gguf or LLAMA_GGUF}; this arm needs that model")
                self.quantization = quantization_of(self.model_id)
        self.ready_at = self.clock()

    def is_fatal(self, exc: BaseException) -> bool:
        return getattr(exc, "status_code", None) in FATAL_STATUSES

    def row_fields(self, since: int) -> Dict[str, str]:
        """The arm columns for the lines of one window: from its last answered call (calls[since:])."""
        answered = [c for c in self.calls[since:] if c.get("ok")]
        last = answered[-1] if answered else {}
        if self.spec.name == "openrouter":
            model_id, provider = last.get("model") or self.model_id, last.get("provider") or "unknown"
        else:
            model_id, provider = self.model_id, LOCAL_PROVIDERS[self.spec.name]
        return {
            "arm": self.arm, "backend": self.spec.name, "model_id": model_id, "provider": provider,
            "quantization": self.quantization, "commit": self.commit,
        }

    def summary(self, window_seconds: List[float], complete: bool) -> Dict[str, Any]:
        """The "arm" block of the run's stats file."""
        out: Dict[str, Any] = {
            "arm": self.arm, "backend": self.spec.name, "base_url": self.spec.base_url, "model_id": self.model_id,
            "quantization": self.quantization, "commit": self.commit, "date": datetime.date.today().isoformat(),
            "extra_body": self.spec.extra_body, "complete": complete, "failed_windows": self.failed_windows,
            "calls_without_schema": sum(1 for c in self.calls if c.get("ok") and not c.get("schema_sent")),
            "window_seconds_mean": round(sum(window_seconds) / len(window_seconds), 1) if window_seconds else None,
            "window_seconds_min": min(window_seconds) if window_seconds else None,
            "window_seconds_max": max(window_seconds) if window_seconds else None,
            "providers": sorted({c["provider"] for c in self.calls if c.get("provider")}),
            "calls": self.calls,
        }
        if self.spec.name == "modal_vllm":
            out.update({"revision": VLLM_REVISION, "server": self.server})
        if self.spec.name in MODAL_BACKENDS:
            run = self.clock() - self.ready_at if self.ready_at is not None else 0.0
            out["cost"] = {**modal_cost(self.usd_per_second, self.cold_start or 0.0, run, window_seconds), "rate_date": self.rate_date}
        elif self.spec.name == "openrouter":
            out["cost"] = api_cost(self.calls)
        return out


class _Capture:
    """A client that keeps the request instead of sending it (dry run)."""

    def __init__(self) -> None:
        self.request: Dict[str, Any] = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        self.request = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=""), finish_reason=None)], usage=None)


def preview_request(spec: BackendSpec, frames: List[Dict[str, Any]], start: float, end: float, style: str, sizes: str) -> Dict[str, Any]:
    """The request the app's own code would send for these frames through this backend, with the long parts summarized.
    Nothing is sent: the client is replaced by one that keeps the request."""
    from app.services import llm

    capture = _Capture()
    original = llm.llm_client
    llm.llm_client = RecordingClient(capture, spec, [])
    try:
        asyncio.run(llm._call(llm.build_messages(frames, start, end, [], style=style), len(frames), "dry run"))
    finally:
        llm.llm_client = original
    request = dict(capture.request)
    system, user = request["messages"]
    content = []
    for part in user["content"]:
        if part["type"] == "image_url":
            kb = len(part["image_url"]["url"]) * 3 / 4 / 1024
            content.append({"type": "image_url", "image_url": {"url": f"<base64 JPEG, {sizes}, about {kb:.0f} KB>"}})
        else:
            content.append(part)
    request["messages"] = [
        {"role": "system", "content": f"<system prompt: {len(system['content'])} characters, prompt_hash {llm.prompt_hash(style)}>"},
        {"role": "user", "content": content},
    ]
    return request


def request_plan(spec: BackendSpec, clips: List[str], prepared_dir: Optional[Path], style: str = "hype", runs: int = 2) -> Dict[str, Any]:
    """What an arm would send, from the local clips: per clip the windows, frames and frame size, and one sample request.
    Reads the videos on this PC only; sends and converts nothing."""
    import base64

    import cv2
    import numpy as np

    from app.config import settings
    from app.services import video_processor as vp

    rows: List[Dict[str, Any]] = []
    sample: Optional[Dict[str, Any]] = None
    for clip in clips:
        path = Path(clip)
        prepared = prepared_dir / path.name if prepared_dir else None
        used = prepared if prepared is not None and prepared.exists() else path
        if not used.exists():
            rows.append({"clip": path.name, "error": "not found"})
            continue
        duration = vp.get_video_duration(str(used))
        box = vp.compute_crop_box(str(used), duration)
        windows = vp.plan_windows(duration, settings.WINDOW_SECONDS)
        frames = vp.sample_window_frames(str(used), *windows[0], settings.FRAMES_PER_WINDOW, settings.FRAME_WIDTH, box)
        image = cv2.imdecode(np.frombuffer(base64.b64decode(frames[0]["image_data"]), np.uint8), cv2.IMREAD_COLOR)
        size = f"{image.shape[1]}x{image.shape[0]}"
        per_run = sum(vp.frame_count_for_window(s, e, settings.FRAMES_PER_WINDOW) for s, e in windows)
        rows.append({
            "clip": path.name, "prepared_copy": used == prepared, "seconds": round(duration, 1), "windows": len(windows),
            "frames_per_run": per_run, "frame_size": size, "frames_all_runs": per_run * runs,
        })
        if sample is None:
            sample = preview_request(spec, frames, *windows[0], style, size)
    found = [r for r in rows if "error" not in r]
    return {
        "backend": spec.name, "send_to": spec.base_url + "/chat/completions", "api_key_env": spec.api_key_env,
        "style": style, "runs": runs, "clips": rows,
        "total_requests_without_retries": sum(r["windows"] for r in found) * runs,
        "total_frames_without_retries": sum(r["frames_all_runs"] for r in found),
        "sample_request": sample,
    }


def format_plan(plan: Dict[str, Any]) -> str:
    return json.dumps(plan, indent=2, ensure_ascii=False)
