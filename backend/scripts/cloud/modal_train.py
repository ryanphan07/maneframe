"""Student training and conversion on Modal (distillation, DECISIONS D27 to D29): LoRA on the 9B with Unsloth on one A100
80 GB, merge, convert to Q4_K_M with llama.cpp b10679, and check the result on this PC.

The app never imports this. Only frames and the JSONL leave this PC, never video (D21, D28). Nothing model- or
footage-derived is written in the repo: everything goes to the Volume and to Downloads\\maneframe_distill\\student.

    python backend/scripts/cloud/modal_train.py --dry-run        # the deployment and the plan; no network
    python backend/scripts/cloud/modal_train.py upload           # dataset.jsonl and the frames it names, once
    python backend/scripts/cloud/modal_train.py base             # the 9B base weights into the Volume (CPU)
    python backend/scripts/cloud/modal_train.py env              # versions in the training image (CPU; builds the image)
    python backend/scripts/cloud/modal_train.py prepare          # counts every example, checks the rendering (CPU)
    python backend/scripts/cloud/modal_train.py smoke            # 20 steps: tokens/s, s/step and the projection
    python backend/scripts/cloud/modal_train.py train            # the full run, if the projection allows it
    python backend/scripts/cloud/modal_train.py convert          # merge, GGUF, Q4_K_M, both arms (CPU)
    python backend/scripts/cloud/modal_train.py fetch            # the two GGUFs to this PC, sha256 checked
    python backend/scripts/cloud/modal_train.py check            # local: llama-server plus the app's request, 4 windows
    python backend/scripts/cloud/modal_train.py report           # GPU seconds and costs so far
Every Modal step ends by stopping the app (modal app stop maneframe-train --yes). Spend stops at $10 a session.
"""
import argparse
import base64
import datetime
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import modal
except ImportError:  # only --dry-run and the tests work without the SDK
    modal = None

APP_NAME = "maneframe-train"
VOLUME_NAME = "maneframe-train"
MOUNT = "/train"
GPU = "A100-80GB"
BASE_MODEL = "Qwen/Qwen3.5-9B"
BASE_REVISION = "c202236235762e1c871ad0ccb60c8ee5ba337b9a"  # main on 2026-12-03; last modified 2026-03-02
BASE_PATH = f"{MOUNT}/base/Qwen3.5-9B/{BASE_REVISION}"
DATASET_PATH = f"{MOUNT}/dataset"
PREPARED = f"{MOUNT}/prepared/lengths.json"
RUNS_PATH = f"{MOUNT}/runs"
GGUF_PATH = f"{MOUNT}/gguf"
MERGED_PATH = f"{MOUNT}/merged-tuned"
MARKER = "download_complete.json"
UPLOAD_MARKER = "upload_complete.json"

PYTHON_VERSION = "3.12"
TRAIN_PINS = [
    "unsloth==2026.11.13", "unsloth_zoo==2026.11.13", "torch==2.14.1", "torchvision==0.29.2", "transformers==5.17.0",
    "peft==0.22.0", "trl==1.15.0", "accelerate==1.16.0", "datasets==4.8.5", "bitsandbytes==0.50.2", "xformers==0.0.36",
    "triton==3.8.0", "tokenizers==0.23.3", "safetensors==0.8.0", "huggingface-hub==1.33.0", "pillow==13.0.0",
    "numpy==2.5.5", "einops==0.8.2",
]
HF_HUB_VERSION = "1.33.0"
LLAMA_TAG = "b10679"  # the app's llama.cpp build
LLAMA_COMMIT = "50f068ffffc3e0e4c9c2e4139281c6075224f429"
CONVERT_APT = ["git", "build-essential", "cmake"]
CONVERT_BUILD = [
    f"git clone --depth 1 --branch {LLAMA_TAG} https://github.com/ggml-org/llama.cpp /llama.cpp",
    f"test \"$(git -C /llama.cpp rev-parse HEAD)\" = \"{LLAMA_COMMIT}\"",
    "cmake -S /llama.cpp -B /llama.cpp/build -DGGML_NATIVE=OFF -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF "
    "-DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF",
    "cmake --build /llama.cpp/build --config Release --target llama-quantize -j 8",
]
CONVERT_REQUIREMENTS = "/llama.cpp/requirements/requirements-convert_hf_to_gguf.txt"
QUANTIZE = "/llama.cpp/build/bin/llama-quantize"
CONVERT_SCRIPT = "/llama.cpp/convert_hf_to_gguf.py"
QUANT = "Q4_K_M"
TUNED_GGUF = "student-9b-tuned-Q4_K_M.gguf"
BASE_GGUF = "student-9b-base-Q4_K_M.gguf"
GGUF_NAMES = {"tuned": TUNED_GGUF, "base": BASE_GGUF}

TRAIN_TIMEOUT_SECONDS = 3 * 3600  # D28: a training attempt stops at 3 GPU hours
SOFT_STOP_SECONDS = 2.8 * 3600  # save and stop before the timeout kills the container
CPU_TIMEOUT_SECONDS = 3 * 3600
TRAIN_CPU, TRAIN_MEMORY_MIB = 8, 49152
CONVERT_CPU, CONVERT_MEMORY_MIB = 16, 65536
PREPARE_WORKERS = 8

RANK, ALPHA, LEARNING_RATE, EPOCHS, SEED = 16, 16, 2e-4, 2, 67
EFFECTIVE_BATCH = 16
WARMUP_SHARE = 0.05
WEIGHT_DECAY = 0.001  # Unsloth's documented Qwen3.5 recipe
GRAD_CLIP = 1.0
EVAL_EVERY, CHECKPOINT_EVERY, SMOKE_STEPS = 25, 50, 20
LENGTH_MARGIN = 32  # tokens above the longest example
END_OF_TURN = "<|im_end|>"
IGNORE_INDEX = -100

PRICES = (0.000694, 0.000747)  # USD per A100 80 GB second: the brief's two prices
SPEND_LIMIT = 10.0
MAX_PROJECTED_HOURS = 2.5  # above this, two epochs are cut to one
CPU_ALLOWANCE_USD = 1.0  # for CPU, memory and egress in the $10 rule

DOWNLOADS = Path(r"C:\Users\ryanp\Downloads")
DATA_DIR = DOWNLOADS / "maneframe_distill"
STUDENT_DIR = DATA_DIR / "student"
FRAMES_PATTERN = re.compile(r"frames/[0-9a-f]+_\d+/w\d+_f\d+\.jpg")
MMPROJ_FILE = "mmproj-F16.gguf"  # the mmproj the app ships for this model (packaging/models.json), unchanged
SERVER_CTX = 8192
MIN_FREE_GB = 8.0


# ---------------------------------------------------------------------------------------------- dataset and rendering

class DatasetError(ValueError):
    """A row that cannot be trained on as it stands."""


class RenderError(ValueError):
    """The chat template did not render prompt + answer + end of turn."""


def read_dataset(path: Path) -> List[Dict[str, Any]]:
    """Every row of dataset.jsonl, checked: 3 messages as the app sent them, relative image paths, a known split."""
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        check_row(row, number)
        rows.append(row)
    if not rows:
        raise DatasetError("the dataset is empty")
    return rows


def check_row(row: Dict[str, Any], number: int) -> None:
    where = f"line {number}"
    roles = [m["role"] for m in row["messages"]]
    if roles != ["system", "user", "assistant"]:
        raise DatasetError(f"{where}: roles are {roles}")
    system, user, assistant = row["messages"]
    if not isinstance(system["content"], str) or not isinstance(assistant["content"], str) or not assistant["content"]:
        raise DatasetError(f"{where}: the system or assistant message is not a non-empty string")
    if row["metadata"].get("split") not in ("train", "validation"):
        raise DatasetError(f"{where}: split is {row['metadata'].get('split')!r}")
    for path in image_paths(row):
        if not FRAMES_PATTERN.fullmatch(path):
            raise DatasetError(f"{where}: image path {path!r} is not a relative frame path")
    if not image_paths(row):
        raise DatasetError(f"{where}: no images")


def image_paths(row: Dict[str, Any]) -> List[str]:
    return [p["image_url"]["url"] for p in row["messages"][1]["content"] if p["type"] == "image_url"]


def split_rows(rows: Sequence[Dict[str, Any]], split: str) -> List[int]:
    return [i for i, row in enumerate(rows) if row["metadata"]["split"] == split]


def template_messages(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The row's messages as the chat template takes them: images as placeholders, text as it is."""
    content: List[Dict[str, Any]] = []
    for part in row["messages"][1]["content"]:
        content.append({"type": "image"} if part["type"] == "image_url" else {"type": "text", "text": part["text"]})
    return [
        {"role": "system", "content": row["messages"][0]["content"]},
        {"role": "user", "content": content},
        {"role": "assistant", "content": row["messages"][2]["content"]},
    ]


def render(tokenizer: Any, row: Dict[str, Any]) -> Tuple[str, str]:
    """(prompt, target): the inference prompt with thinking off, and the raw answer with the end-of-turn token. Raises
    RenderError unless the template renders the whole conversation as prompt + target (plus the template's final newline)."""
    messages = template_messages(row)
    prompt = tokenizer.apply_chat_template(messages[:2], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    full = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False, enable_thinking=False)
    target = row["messages"][2]["content"] + END_OF_TURN
    if full not in (prompt + target, prompt + target + "\n"):
        raise RenderError("the rendered training text is not the inference prompt followed by the answer and end of turn")
    return prompt, target


def token_ids(tokenizer: Any, text: str) -> List[int]:
    return [int(t) for t in tokenizer(text, add_special_tokens=False)["input_ids"]]


def boundary_holds(tokenizer: Any, prompt: str, target: str) -> bool:
    """Whether tokenizing the whole text gives prompt tokens followed by target tokens (no token spans the join)."""
    return token_ids(tokenizer, prompt + target) == token_ids(tokenizer, prompt) + token_ids(tokenizer, target)


def encode_example(processor: Any, row: Dict[str, Any], images: Sequence[Any], max_len: int) -> Dict[str, Any]:
    """The processor's inputs for prompt + answer, and the labels: everything before the answer is masked. Nothing is
    truncated: a longer example raises."""
    prompt, target = render(processor.tokenizer, row)
    inputs = dict(processor(text=[prompt + target], images=list(images), return_tensors="pt"))
    ids = [int(t) for t in inputs["input_ids"][0]]
    answer = token_ids(processor.tokenizer, target)
    if not answer or ids[-len(answer):] != answer:
        raise RenderError("the last tokens of the encoded example are not the answer's tokens")
    if len(ids) > max_len:
        raise DatasetError(f"{len(ids)} tokens is over the maximum length of {max_len}: nothing is truncated")
    labels = [IGNORE_INDEX] * (len(ids) - len(answer)) + answer
    return {"inputs": inputs, "labels": labels, "answer_tokens": len(answer), "tokens": len(ids)}


def max_length(totals: Iterable[int], margin: int = LENGTH_MARGIN) -> int:
    return max(totals) + margin


def check_lengths(totals: Sequence[int], max_len: int) -> None:
    over = [i for i, n in enumerate(totals) if n > max_len]
    if over:
        raise DatasetError(f"{len(over)} examples are over the maximum length of {max_len}: nothing is truncated")


# ------------------------------------------------------------------------------------------------- training schedule

def training_batches(n: int, epochs: int, batch: int, seed: int) -> List[List[int]]:
    """The row positions of each step: each epoch is its own shuffle, in groups of `batch`."""
    steps: List[List[int]] = []
    for epoch in range(epochs):
        order = list(range(n))
        random.Random(seed * 1000 + epoch).shuffle(order)
        steps += [order[i:i + batch] for i in range(0, n, batch)]
    return steps


def warmup_steps(total: int, share: float = WARMUP_SHARE) -> int:
    return max(1, math.ceil(total * share))


def learning_rate(step: int, total: int, peak: float = LEARNING_RATE, share: float = WARMUP_SHARE) -> float:
    """Linear warmup to `peak`, then a cosine to zero; `step` counts from 0."""
    warm = warmup_steps(total, share)
    if step < warm:
        return peak * (step + 1) / warm
    return peak * 0.5 * (1 + math.cos(math.pi * (step - warm) / max(1, total - warm)))


def eval_steps(total: int, every: int = EVAL_EVERY) -> List[int]:
    """Optimizer steps after which validation loss is measured; 0 is before training."""
    return sorted({0, total} | set(range(every, total, every)))


# ------------------------------------------------------------------------------------------------ projection and spend

def gpu_cost(seconds: float, prices: Sequence[float] = PRICES) -> Dict[str, float]:
    return {f"at_{price}": round(seconds * price, 4) for price in prices}


def project_seconds(smoke: Dict[str, Any], rows: int, epochs: int, batch: int = EFFECTIVE_BATCH) -> Dict[str, Any]:
    """Wall seconds of a full run from the smoke run's load time, seconds per step and seconds per validation pass."""
    steps = math.ceil(rows / batch) * epochs
    evals = len(eval_steps(steps))
    seconds = smoke["load_seconds"] + steps * smoke["seconds_per_step"] + evals * smoke["eval_seconds"]
    return {"epochs": epochs, "steps": steps, "evals": evals, "seconds": round(seconds, 1), "hours": round(seconds / 3600, 3)}


def choose_epochs(projections: Dict[int, Dict[str, Any]], limit_hours: float = MAX_PROJECTED_HOURS) -> int:
    """2 epochs if that projects inside the limit, else 1 if that does, else 0 (stop and report)."""
    for epochs in (EPOCHS, 1):
        if projections[epochs]["hours"] <= limit_hours:
            return epochs
    return 0


class SpendLimit(RuntimeError):
    pass


def check_spend(spent_gpu_seconds: float, projected_gpu_seconds: float, limit: float = SPEND_LIMIT,
                allowance: float = CPU_ALLOWANCE_USD, price: float = max(PRICES)) -> Dict[str, float]:
    """Raises SpendLimit when the session's GPU spend so far plus the projected run (at the higher price) plus an allowance
    for CPU, memory and egress passes the limit."""
    spent = spent_gpu_seconds * price
    projected = projected_gpu_seconds * price
    total = spent + projected + allowance
    if total > limit:
        raise SpendLimit(f"projected session spend ${total:.2f} (GPU ${spent:.2f} so far, ${projected:.2f} planned, "
                         f"${allowance:.2f} allowance) is over ${limit:.2f}")
    return {"spent_gpu_usd": round(spent, 4), "projected_usd": round(projected, 4), "total_usd": round(total, 4)}


# --------------------------------------------------------------------------------------------- LoRA merge (key mapping)

class MergeError(RuntimeError):
    pass


def lora_pairs(adapter_names: Iterable[str]) -> Dict[str, Dict[str, str]]:
    """Base tensor name -> its two adapter tensors. Raises for anything that is not a plain LoRA pair on the language
    model (the vision encoder and projector are frozen, so the shipped mmproj stays valid)."""
    pairs: Dict[str, Dict[str, str]] = {}
    for name in adapter_names:
        match = re.fullmatch(r"base_model\.model\.(.+)\.lora_([AB])(?:\.default)?\.weight", name)
        if not match:
            raise MergeError(f"unexpected tensor in the adapter: {name}")
        module, side = match.groups()
        if "visual" in module or not module.startswith("model.language_model."):
            raise MergeError(f"the adapter touches a module outside the language model: {module}")
        pairs.setdefault(module + ".weight", {})[side] = name
    unpaired = [k for k, v in pairs.items() if set(v) != {"A", "B"}]
    if unpaired:
        raise MergeError(f"unpaired LoRA tensors: {', '.join(unpaired[:5])}")
    return pairs


def check_pairs_in_base(pairs: Dict[str, Dict[str, str]], base_names: Iterable[str]) -> None:
    missing = sorted(set(pairs) - set(base_names))
    if missing:
        raise MergeError(f"{len(missing)} adapted tensors are not in the base model, e.g. {missing[0]}")


# ------------------------------------------------------------------------------------------------------- deploy spec

def deploy_spec() -> Dict[str, Any]:
    return {
        "app": APP_NAME, "volume": {"name": VOLUME_NAME, "mounted_at": MOUNT},
        "base": {"model": BASE_MODEL, "revision": BASE_REVISION},
        "train": {"gpu": GPU, "gpus": 1, "timeout_s": TRAIN_TIMEOUT_SECONDS, "soft_stop_s": SOFT_STOP_SECONDS,
                  "cpu": TRAIN_CPU, "memory_mib": TRAIN_MEMORY_MIB, "max_containers": 1, "pip": TRAIN_PINS},
        "lora": {"rank": RANK, "alpha": ALPHA, "learning_rate": LEARNING_RATE, "epochs": EPOCHS, "seed": SEED,
                 "effective_batch": EFFECTIVE_BATCH, "vision_layers": False, "language_layers": True, "bf16": True},
        "convert": {"gpu": None, "cpu": CONVERT_CPU, "memory_mib": CONVERT_MEMORY_MIB, "llama_cpp": LLAMA_TAG,
                    "llama_cpp_commit": LLAMA_COMMIT, "quantization": QUANT, "build": CONVERT_BUILD,
                    "outputs": [TUNED_GGUF, BASE_GGUF], "mmproj": MMPROJ_FILE},
        "prices_usd_per_gpu_second": list(PRICES), "session_spend_limit_usd": SPEND_LIMIT,
    }


# ----------------------------------------------------------------------------------------------- container functions

if modal is not None:
    app = modal.App(APP_NAME)
    volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    train_image = modal.Image.debian_slim(python_version=PYTHON_VERSION).uv_pip_install(*TRAIN_PINS).env(
        {"HF_XET_HIGH_PERFORMANCE": "1", "UNSLOTH_RETURN_LOGITS": "1", "TOKENIZERS_PARALLELISM": "false"})
    download_image = modal.Image.debian_slim(python_version=PYTHON_VERSION).uv_pip_install(f"huggingface-hub=={HF_HUB_VERSION}").env(
        {"HF_XET_HIGH_PERFORMANCE": "1"})
    convert_image = (
        modal.Image.debian_slim(python_version=PYTHON_VERSION)
        .apt_install(*CONVERT_APT)
        .run_commands(*CONVERT_BUILD)
        .run_commands(f"pip install -r {CONVERT_REQUIREMENTS}")  # the tag's own pinned converter dependencies
    )

    @app.function(image=download_image, volumes={MOUNT: volume}, cpu=8, memory=16384, timeout=CPU_TIMEOUT_SECONDS, max_containers=1)
    def base() -> None:
        """The base weights into the Volume."""
        from huggingface_hub import snapshot_download

        root = Path(BASE_PATH)
        if (root / MARKER).exists():
            print("BASE already present")
            return
        began = time.monotonic()
        snapshot_download(repo_id=BASE_MODEL, revision=BASE_REVISION, local_dir=BASE_PATH)
        names = set(json.loads((root / "model.safetensors.index.json").read_text())["weight_map"].values())
        missing = [n for n in names if not (root / n).is_file()]
        if missing:
            raise RuntimeError(f"incomplete download: {missing}")
        info = {"model": BASE_MODEL, "revision": BASE_REVISION, "shards": len(names), "bytes": sum((root / n).stat().st_size for n in names), "seconds": round(time.monotonic() - began, 1)}
        (root / MARKER).write_text(json.dumps(info))
        volume.commit()
        print("RESULT " + json.dumps(info))

    @app.function(image=train_image, cpu=4, memory=16384, timeout=1800, max_containers=1)
    def env() -> None:
        """Versions in the training image and the vision/LoRA-relevant signatures; no GPU."""
        import importlib.metadata as md
        import inspect

        names = [p.split("==")[0] for p in TRAIN_PINS] + ["flash-linear-attention", "causal-conv1d"]
        versions = {}
        for n in names:
            try:
                versions[n] = md.version(n)
            except md.PackageNotFoundError:
                versions[n] = None
        import torch
        import transformers

        info = {"versions": versions, "torch_cuda": torch.version.cuda}
        try:
            from transformers.models.qwen3_5 import modeling_qwen3_5 as m

            cls = m.Qwen3_5ForConditionalGeneration
            info["forward_params"] = list(inspect.signature(cls.forward).parameters)
            info["processor_classes"] = [n for n in dir(transformers) if n.startswith("Qwen3") and "rocessor" in n]
        except Exception as exc:
            info["model_error"] = repr(exc)
        print("RESULT " + json.dumps(info))

    @app.function(image=train_image, volumes={MOUNT: volume}, cpu=PREPARE_WORKERS, memory=32768, timeout=CPU_TIMEOUT_SECONDS, max_containers=1)
    def prepare() -> None:
        """Render check on every row and token counts of every example, with the real processor."""
        from concurrent.futures import ProcessPoolExecutor

        volume.reload()
        rows = read_dataset(Path(DATASET_PATH) / "dataset.jsonl")
        began = time.monotonic()
        with ProcessPoolExecutor(PREPARE_WORKERS, initializer=_prepare_worker) as pool:
            records = list(pool.map(_count_row, rows, chunksize=16))
        problems = [r["problem"] for r in records if r.get("problem")]
        totals = [r["total"] for r in records]
        answer_tokens = [r["answer"] for r in records]
        image_tokens = Counter()
        for r in records:
            image_tokens.update(r["image_tokens"])
        longest = max(range(len(rows)), key=lambda i: totals[i])
        info = {
            "rows": len(rows), "train": len(split_rows(rows, "train")), "validation": len(split_rows(rows, "validation")),
            "render_problems": problems[:20], "problem_count": len(problems), "max_total": max(totals),
            "max_len": max_length(totals), "longest_row": longest, "answer_tokens_max": max(answer_tokens),
            "answer_tokens_min": min(answer_tokens), "image_tokens_per_frame": dict(sorted(image_tokens.items(), key=lambda kv: -kv[1])),
            "seconds": round(time.monotonic() - began, 1),
        }
        if not problems:
            check_lengths(totals, info["max_len"])
        Path(PREPARED).parent.mkdir(parents=True, exist_ok=True)
        Path(PREPARED).write_text(json.dumps({"info": info, "rows": records}))
        volume.commit()
        print("RESULT " + json.dumps(info))
        if problems:
            raise RuntimeError(f"{len(problems)} rows do not render as expected")

    @app.function(image=train_image, gpu=GPU, volumes={MOUNT: volume}, cpu=TRAIN_CPU, memory=TRAIN_MEMORY_MIB,
                  timeout=TRAIN_TIMEOUT_SECONDS, max_containers=1)
    def train(mode: str = "smoke", epochs: int = EPOCHS) -> None:
        _run_training(mode, epochs)

    @app.function(image=convert_image, volumes={MOUNT: volume}, cpu=CONVERT_CPU, memory=CONVERT_MEMORY_MIB,
                  timeout=CPU_TIMEOUT_SECONDS, max_containers=1)
    def convert() -> None:
        _run_conversion()


def _prepare_worker() -> None:
    global _PROCESSOR
    from transformers import AutoProcessor

    _PROCESSOR = AutoProcessor.from_pretrained(BASE_PATH)


def _count_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Token counts of one row: total, answer, per-frame image tokens, and whether it renders and joins as expected."""
    from PIL import Image

    images = [Image.open(Path(DATASET_PATH) / p).convert("RGB") for p in image_paths(row)]
    record: Dict[str, Any] = {"total": 0, "answer": 0, "image_tokens": [], "frames": len(images)}
    try:
        prompt, target = render(_PROCESSOR.tokenizer, row)
        if not boundary_holds(_PROCESSOR.tokenizer, prompt, target):
            raise RenderError("a token spans the join of prompt and answer")
        encoded = encode_example(_PROCESSOR, row, images, 10 ** 9)
    except Exception as exc:  # reported per row
        return {**record, "problem": f"{type(exc).__name__}: {str(exc)[:200]}"}
    grid = encoded["inputs"]["image_grid_thw"]
    merge = _PROCESSOR.image_processor.merge_size ** 2
    record.update(total=encoded["tokens"], answer=encoded["answer_tokens"],
                  image_tokens=[int(t * h * w // merge) for t, h, w in grid.tolist()])
    return record


# ---------------------------------------------------------------------------------------------------- training (GPU)

def _run_training(mode: str, epochs: int) -> None:
    if mode not in ("smoke", "full"):
        raise ValueError(mode)
    entered = time.monotonic()
    volume.reload()
    prepared = json.loads(Path(PREPARED).read_text())
    max_len, records = prepared["info"]["max_len"], prepared["rows"]
    rows = read_dataset(Path(DATASET_PATH) / "dataset.jsonl")
    check_lengths([r["total"] for r in records], max_len)
    train_index, val_index = split_rows(rows, "train"), split_rows(rows, "validation")

    import unsloth  # first, so its patches are in place
    import torch
    import torch.nn.functional as F
    from PIL import Image
    from torch.utils.data import DataLoader, Dataset
    from transformers import AutoProcessor
    from unsloth import FastVisionModel

    processor = AutoProcessor.from_pretrained(BASE_PATH)
    load_started = time.monotonic()
    model, _ = FastVisionModel.from_pretrained(
        BASE_PATH, max_seq_length=max_len, dtype=torch.bfloat16, load_in_4bit=False, use_gradient_checkpointing="unsloth")
    model = FastVisionModel.get_peft_model(
        model, finetune_vision_layers=False, finetune_language_layers=True, finetune_attention_modules=True,
        finetune_mlp_modules=True, r=RANK, lora_alpha=ALPHA, lora_dropout=0, bias="none", random_state=SEED,
        use_rslora=False, loftq_config=None)
    load_seconds = time.monotonic() - load_started
    trainable = {n: p for n, p in model.named_parameters() if p.requires_grad}
    bad = [n for n in trainable if "lora_" not in n or "visual" in n or "language_model" not in n]
    if bad or not trainable:
        raise RuntimeError(f"trainable parameters outside the language model's LoRA: {bad[:5] or 'none at all'}")
    for p in trainable.values():
        p.data = p.data.float()
    trainable_count = sum(p.numel() for p in trainable.values())
    lora_modules = sorted({n.split(".lora_")[0] for n in trainable})
    import inspect

    forward_params = list(inspect.signature(model.get_base_model().forward).parameters)
    keep_supported = "logits_to_keep" in forward_params
    print(f"load {load_seconds:.1f} s, {len(lora_modules)} LoRA modules, {trainable_count} trainable parameters, "
          f"logits_to_keep {keep_supported}, unsloth {unsloth.__version__}", flush=True)
    FastVisionModel.for_training(model)

    class Examples(Dataset):
        def __init__(self, indexes: List[int]):
            self.indexes = indexes
            self.processor = None

        def __len__(self):
            return len(self.indexes)

        def __getitem__(self, i):
            if self.processor is None:
                self.processor = AutoProcessor.from_pretrained(BASE_PATH)
            row = rows[self.indexes[i]]
            images = [Image.open(Path(DATASET_PATH) / p).convert("RGB") for p in image_paths(row)]
            return encode_example(self.processor, row, images, max_len)

    if mode == "smoke":  # the assertion on the real tokenizer, on a handful of rows in addition to prepare's all-rows check
        for i in list(train_index[:3]) + list(val_index[:3]):
            prompt, target = render(processor.tokenizer, rows[i])
            if not boundary_holds(processor.tokenizer, prompt, target):
                raise RenderError("a token spans the join of prompt and answer")

    steps = training_batches(len(train_index), epochs, EFFECTIVE_BATCH, SEED)
    planned_steps = len(steps)
    run_steps = min(SMOKE_STEPS, planned_steps) if mode == "smoke" else planned_steps
    flat = [train_index[p] for step in steps[:run_steps] for p in step]
    loader = DataLoader(Examples(flat), batch_size=1, num_workers=6, prefetch_factor=8, collate_fn=lambda b: b[0])
    val_loader_factory = lambda: DataLoader(Examples(val_index), batch_size=1, num_workers=6, prefetch_factor=8, collate_fn=lambda b: b[0])  # noqa: E731
    run_dir = Path(RUNS_PATH) / mode
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "log.jsonl"
    log_path.write_text("")

    def log(entry: Dict[str, Any]) -> None:
        with log_path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
        print(json.dumps(entry), flush=True)

    def forward_loss(example: Dict[str, Any]) -> Tuple[Any, int]:
        inputs = {k: v.to("cuda", non_blocking=True) for k, v in example["inputs"].items()}
        n = example["answer_tokens"]
        kwargs = {"logits_to_keep": n + 1} if keep_supported else {}
        with torch.autocast("cuda", dtype=torch.bfloat16):
            out = model(**inputs, use_cache=False, **kwargs)
        logits = out.logits
        if logits is None or logits.dim() != 3 or logits.shape[1] < n + 1:
            raise RuntimeError("the model returned no usable logits")
        logits = logits[:, -(n + 1):-1].float()
        target = torch.tensor([example["labels"][-n:]], device="cuda")
        if bool((target == IGNORE_INDEX).any()):
            raise RuntimeError("a masked label is inside the answer")
        return F.cross_entropy(logits.reshape(-1, logits.shape[-1]), target.reshape(-1), reduction="sum"), n

    def validate() -> Dict[str, float]:
        model.eval()
        began = time.monotonic()
        total_loss, total_tokens = 0.0, 0
        with torch.no_grad():
            for example in val_loader_factory():
                loss, n = forward_loss(example)
                total_loss += float(loss)
                total_tokens += n
        model.train()
        torch.cuda.synchronize()
        return {"loss": total_loss / total_tokens, "tokens": total_tokens, "seconds": time.monotonic() - began}

    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY, fused=True)
    model.train()
    torch.manual_seed(SEED)
    first_val = validate()
    log({"event": "validation", "step": 0, **first_val})
    iterator = iter(loader)
    step_log: List[Dict[str, Any]] = []
    stopped_early = False
    train_started = time.monotonic()
    for step in range(run_steps):
        torch.cuda.synchronize()
        began = time.monotonic()
        batch_positions = steps[step]
        denom = sum(records[train_index[p]]["answer"] for p in batch_positions)
        for group in optimizer.param_groups:
            group["lr"] = learning_rate(step, planned_steps)
        optimizer.zero_grad(set_to_none=True)
        loss_sum, tokens, answer_tokens = 0.0, 0, 0
        for _ in batch_positions:
            example = next(iterator)
            loss, n = forward_loss(example)
            (loss / denom).backward()
            loss_sum += float(loss.detach())
            tokens += example["tokens"]
            answer_tokens += n
        if answer_tokens != denom:
            raise RuntimeError("the answer token count of the batch is not what prepare counted")
        norm = torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], GRAD_CLIP)
        optimizer.step()
        torch.cuda.synchronize()
        elapsed = time.monotonic() - began
        entry = {"event": "step", "step": step + 1, "loss": loss_sum / answer_tokens, "lr": optimizer.param_groups[0]["lr"], "tokens": tokens, "answer_tokens": answer_tokens, "seconds": round(elapsed, 3), "grad_norm": float(norm)}
        step_log.append(entry)
        log(entry)
        done = step + 1
        if mode == "full" and done % CHECKPOINT_EVERY == 0 and done != run_steps:
            model.save_pretrained(str(run_dir / f"ckpt-{done}"))
            volume.commit()
        if mode == "full" and done in eval_steps(planned_steps) and done != run_steps:
            log({"event": "validation", "step": done, **validate()})
        if time.monotonic() - entered > SOFT_STOP_SECONDS:
            stopped_early = True
            break
    del iterator
    final_dir = run_dir / "adapter"
    model.save_pretrained(str(final_dir))
    volume.commit()
    last_val = validate()
    log({"event": "validation", "step": len(step_log), **last_val})
    check = _delta_check(model, lora_modules)
    try:
        from safetensors.torch import save_file

        save_file(check, str(final_dir / "delta_check.safetensors"))
    except Exception as exc:
        print(f"delta check not saved: {exc!r}", flush=True)

    steady = [e for e in step_log[2:]] or step_log
    stats = {
        "mode": mode, "epochs": epochs, "base": BASE_MODEL, "revision": BASE_REVISION, "max_len": max_len, "run_steps": len(step_log),
        "planned_steps": planned_steps, "stopped_early": stopped_early, "trainable_parameters": trainable_count,
        "lora_modules": len(lora_modules), "lora_module_names": lora_modules, "load_seconds": round(load_seconds, 1),
        "seconds_per_step": sum(e["seconds"] for e in steady) / len(steady),
        "tokens_per_second": sum(e["tokens"] for e in steady) / sum(e["seconds"] for e in steady),
        "seconds_per_step_all": sum(e["seconds"] for e in step_log) / len(step_log),
        "eval_seconds": first_val["seconds"], "first_validation_loss": first_val["loss"], "last_validation_loss": last_val["loss"],
        "validation_tokens": first_val["tokens"], "train_wall_seconds": round(time.monotonic() - train_started, 1),
        "in_function_seconds": round(time.monotonic() - entered, 1), "peak_gpu_gb": torch.cuda.max_memory_allocated() / 1e9,
        "gpu_name": torch.cuda.get_device_name(0), "versions": {"unsloth": unsloth.__version__, "torch": torch.__version__},
    }
    stats["projection"] = {
        str(e): project_seconds({"load_seconds": load_seconds, "seconds_per_step": stats["seconds_per_step"], "eval_seconds": first_val["seconds"]}, len(train_index), e)
        for e in (1, EPOCHS)
    }
    (run_dir / "stats.json").write_text(json.dumps(stats, indent=1))
    volume.commit()
    print("RESULT " + json.dumps({k: v for k, v in stats.items() if k != "lora_module_names"}), flush=True)


def _delta_check(model: Any, modules: List[str], count: int = 3) -> Dict[str, Any]:
    """The weight change the trained adapter makes, for a few modules: the merge compares its own with these."""
    import torch

    chosen = sorted(modules)[::max(1, len(modules) // count)][:count]
    out = {}
    with torch.no_grad():
        for name, module in model.named_modules():
            if name in chosen and hasattr(module, "get_delta_weight"):
                base_name = re.sub(r"^base_model\.model\.", "", name) + ".weight"
                out[base_name] = module.get_delta_weight("default").detach().float().cpu().contiguous()
    return out


# -------------------------------------------------------------------------------------------------- merge and convert

def _merge(base_dir: Path, adapter_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """base + LoRA in bf16, shard by shard, so the tensor names and files stay those of the base model."""
    import torch
    from safetensors.torch import load_file, save_file

    config = json.loads((adapter_dir / "adapter_config.json").read_text())
    for key, want in (("use_rslora", False), ("use_dora", False), ("bias", "none")):
        if config.get(key) not in (want, None):
            raise MergeError(f"unsupported adapter setting {key}={config.get(key)}")
    if config.get("r") != RANK or config.get("lora_alpha") != ALPHA:
        raise MergeError(f"unexpected rank/alpha {config.get('r')}/{config.get('lora_alpha')}")
    scale = ALPHA / RANK
    adapter = load_file(str(adapter_dir / "adapter_model.safetensors"))
    pairs = lora_pairs(adapter)
    index = json.loads((base_dir / "model.safetensors.index.json").read_text())
    check_pairs_in_base(pairs, index["weight_map"])
    check = load_file(str(adapter_dir / "delta_check.safetensors")) if (adapter_dir / "delta_check.safetensors").exists() else {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for src in base_dir.iterdir():
        if src.is_file() and not src.name.startswith("model-") and src.name != MARKER:
            shutil.copy2(src, out_dir / src.name)
    applied, vision_seen, checked, worst = set(), 0, 0, 0.0
    for shard in sorted(set(index["weight_map"].values())):
        tensors = load_file(str(base_dir / shard))
        for name in list(tensors):
            if "visual" in name:
                vision_seen += 1
            pair = pairs.get(name)
            if pair is None:
                continue
            a, b = adapter[pair["A"]].float(), adapter[pair["B"]].float()
            delta = scale * (b @ a)
            if name in check:
                diff = (delta - check[name]).abs().max().item() / max(check[name].abs().max().item(), 1e-12)
                worst = max(worst, diff)
                checked += 1
            tensors[name] = (tensors[name].float() + delta).to(tensors[name].dtype).contiguous()
            applied.add(name)
        save_file(tensors, str(out_dir / shard), metadata={"format": "pt"})
    if applied != set(pairs):
        raise MergeError(f"{len(set(pairs) - applied)} adapted tensors were not found in the shards")
    if worst > 1e-3:
        raise MergeError(f"the merge differs from the trained delta by {worst:.3g} (relative)")
    return {"adapted_tensors": len(applied), "vision_tensors_untouched": vision_seen, "delta_checked": checked,
            "delta_worst_relative_difference": worst}


def _convert_dir(source: Path, name: str, work: Path) -> Dict[str, Any]:
    bf16 = work / name.replace(f"-{QUANT}.gguf", "-bf16.gguf")
    final = Path(GGUF_PATH) / name
    final.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, CONVERT_SCRIPT, str(source), "--outtype", "bf16", "--outfile", str(bf16), "--no-mtp"], check=True)
    subprocess.run([QUANTIZE, str(bf16), str(final), QUANT, str(CONVERT_CPU)], check=True)
    digest = hashlib.sha256()
    with final.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            digest.update(chunk)
    bf16_bytes = bf16.stat().st_size
    bf16.unlink()
    return {"file": name, "bytes": final.stat().st_size, "sha256": digest.hexdigest(), "bf16_gguf_bytes": bf16_bytes}


def _run_conversion() -> None:
    volume.reload()
    began = time.monotonic()
    results: Dict[str, Any] = {"llama_cpp": LLAMA_TAG, "quantization": QUANT}
    work = Path("/tmp/gguf")
    work.mkdir(parents=True, exist_ok=True)
    adapter_dir = Path(RUNS_PATH) / "full" / "adapter"
    results["merge"] = _merge(Path(BASE_PATH), adapter_dir, Path(MERGED_PATH))
    volume.commit()
    results["tuned"] = _convert_dir(Path(MERGED_PATH), TUNED_GGUF, work)
    results["base"] = _convert_dir(Path(BASE_PATH), BASE_GGUF, work)
    results["seconds"] = round(time.monotonic() - began, 1)
    (Path(GGUF_PATH) / "conversion.json").write_text(json.dumps(results, indent=1))
    volume.commit()
    print("RESULT " + json.dumps(results), flush=True)


# ------------------------------------------------------------------------------------------------------ local driver

def sessions_file(out: Path) -> Path:
    return out / "sessions.jsonl"


def append_session(out: Path, record: Dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with sessions_file(out).open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def gpu_seconds(sessions: Iterable[Dict[str, Any]]) -> float:
    return round(sum(s["seconds"] for s in sessions if s.get("gpu")), 1)


def read_sessions(out: Path) -> List[Dict[str, Any]]:
    path = sessions_file(out)
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line] if path.exists() else []


def modal_command(step: str, args: Sequence[str] = (), detach: bool = False) -> List[str]:
    script = str(Path(__file__).resolve())
    return [sys.executable, "-m", "modal", "run", *(["--detach"] if detach else []), f"{script}::{step}", *args]


def running_app_ids(listing: str) -> List[str]:
    """App ids of this app that are not stopped, from `modal app list --json` (an ephemeral app cannot be stopped by name)."""
    return [a["app_id"] for a in json.loads(listing) if a.get("description") == APP_NAME and a.get("state") != "stopped"]


def stop_app(run: Callable[..., Any] = subprocess.run) -> List[str]:
    """Stop every running app of this name. Returns the ids it stopped."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    listed = run([sys.executable, "-m", "modal", "app", "list", "--json"], check=False, capture_output=True, text=True,
                 encoding="utf-8", env=env)
    ids = running_app_ids(listed.stdout or "[]")
    for app_id in ids:
        run([sys.executable, "-m", "modal", "app", "stop", app_id, "--yes"], check=False, env=env)
    return ids


def launch(step: str, out: Path, args: Sequence[str] = (), gpu: bool = False, detach: bool = False,
           run: Callable[..., Any] = subprocess.run, clock: Callable[[], float] = time.time) -> int:
    """Run one Modal function, always stop the app, and append one line to sessions.jsonl. The seconds run from the launch
    of the command to the end of `modal app stop` (first request to app stop)."""
    began, started = clock(), datetime.datetime.now().isoformat(timespec="seconds")
    code = -1
    try:
        done = run(modal_command(step, args, detach), check=False, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        code = done.returncode
    finally:
        stopped = stop_app(run)
        record = {"step": step, "args": list(args), "gpu": gpu, "returncode": code, "started": started,
                  "seconds": round(clock() - began, 1), "stopped_apps": stopped}
        append_session(out, record)
    return code


def upload_plan(rows: Sequence[Dict[str, Any]], folder: Path) -> List[Tuple[Path, str]]:
    """(local file, remote path): the JSONL and the frames it names, nothing else. Raises if a frame is missing."""
    items = [(folder / "dataset.jsonl", "dataset/dataset.jsonl")]
    seen = set()
    for row in rows:
        for path in image_paths(row):
            if path not in seen:
                seen.add(path)
                local = folder / path
                if not local.is_file():
                    raise DatasetError(f"frame is missing: {path}")
                items.append((local, f"dataset/{path}"))
    return items


def upload(folder: Path, volume_factory: Callable[[], Any]) -> int:
    rows = read_dataset(folder / "dataset.jsonl")
    items = upload_plan(rows, folder)
    volume = volume_factory()
    try:
        marker = b"".join(volume.read_file(f"dataset/{UPLOAD_MARKER}"))
    except Exception:
        marker = None
    if marker is not None:
        print("already uploaded: " + marker.decode("utf-8"))
        return 0
    digest = hashlib.sha256((folder / "dataset.jsonl").read_bytes()).hexdigest()
    info = {"files": len(items), "dataset_sha256": digest}
    began = time.time()
    with volume.batch_upload(force=True) as batch:
        for local, remote in items:
            batch.put_file(str(local), "/" + remote)
    with volume.batch_upload(force=True) as batch:
        import io

        batch.put_file(io.BytesIO(json.dumps(info).encode()), f"/dataset/{UPLOAD_MARKER}")
    print(json.dumps({**info, "seconds": round(time.time() - began, 1)}))
    return 0


def read_remote_json(volume: Any, path: str) -> Any:
    return json.loads(b"".join(volume.read_file(path)))


def train_plan(stats: Dict[str, Any], sessions: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Epochs and the spend check for the full run, from the smoke run's statistics. Raises SpendLimit when it would
    pass $10."""
    projection = {int(k): v for k, v in stats["projection"].items()}
    epochs = choose_epochs(projection)
    spent = gpu_seconds(sessions)
    chosen = projection[epochs] if epochs else projection[1]
    return {"epochs": epochs, "projection": projection, "gpu_seconds_so_far": spent, "chosen": chosen,
            "spend": check_spend(spent, chosen["seconds"])}


def free_memory_gb() -> float:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                                     "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]

    status = Status(dwLength=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullAvailPhys / 2 ** 30


# --------------------------------------------------------------------------------------------- local schema check

def pick_windows(rows: Sequence[Dict[str, Any]], segments: int = 2, windows: int = 2) -> List[Dict[str, Any]]:
    """The first `windows` validation windows of the first `segments` validation segments that have that many."""
    by_segment: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        if row["metadata"]["split"] == "validation":
            by_segment.setdefault(row["metadata"]["segment"], []).append(row)
    picked: List[Dict[str, Any]] = []
    for segment in sorted(by_segment):
        rows_of = sorted(by_segment[segment], key=lambda r: r["metadata"]["window"])
        if len(rows_of) >= windows and segments:
            picked += rows_of[:windows]
            segments -= 1
        if segments == 0:
            break
    return picked


def request_messages(row: Dict[str, Any], folder: Path) -> List[Dict[str, Any]]:
    """The row's messages as the app sends them: images as base64 data URLs."""
    content = []
    for part in row["messages"][1]["content"]:
        if part["type"] == "image_url":
            data = base64.b64encode((folder / part["image_url"]["url"]).read_bytes()).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
        else:
            content.append(part)
    return [row["messages"][0], {"role": "user", "content": content}]


def server_command(exe: str, model: Path, mmproj: Path, port: int) -> List[str]:
    """As start.ps1 starts it."""
    return [exe, "-m", str(model), "--mmproj", str(mmproj), "-c", str(SERVER_CTX), "-np", "1", "-ngl", "99",
            "--host", "127.0.0.1", "--port", str(port), "--jinja"]


def schema_valid(reply: str) -> bool:
    """Whether a reply is the prompt's JSON: {"seen": str, "quips": [at most 3 of {"t": number, "text": non-empty str}]}."""
    from app.config import settings

    try:
        data = json.loads(reply)
    except (TypeError, ValueError):
        return False
    quips = data.get("quips") if isinstance(data, dict) else None
    return (isinstance(data, dict) and isinstance(data.get("seen"), str) and isinstance(quips, list)
            and 1 <= len(quips) <= settings.MAX_QUIPS_PER_WINDOW
            and all(isinstance(q, dict) and isinstance(q.get("t"), (int, float)) and not isinstance(q.get("t"), bool)
                    and isinstance(q.get("text"), str) and q["text"].strip() for q in quips))


def check_model(name: str, gguf: Path, mmproj: Path, exe: str, folder: Path, out: Path, port: int) -> Dict[str, Any]:
    """Serve one GGUF with llama-server as the app does, send the app's request for 4 windows, and record what came back."""
    import asyncio

    import httpx
    from openai import AsyncOpenAI

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    import eval_backends
    from app.config import settings
    from app.services import llm

    rows = pick_windows(read_dataset(folder / "dataset.jsonl"))
    log = out / f"llama-server-{name}.log"
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as stream:
        process = subprocess.Popen(server_command(exe, gguf, mmproj, port), stdout=stream, stderr=subprocess.STDOUT)
    result: Dict[str, Any] = {"model": name, "gguf": str(gguf), "windows": []}
    try:
        ready = None
        while time.monotonic() - started < 600:
            if process.poll() is not None:
                raise RuntimeError(f"llama-server exited with {process.returncode} (see {log})")
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=3).status_code == 200:
                    ready = time.monotonic() - started
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        if ready is None:
            raise RuntimeError("llama-server did not become ready in 600 s")
        result["load_seconds"] = round(ready, 1)
        client = AsyncOpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key="local-key", timeout=settings.LLM_TIMEOUT, max_retries=0)
        calls: List[Dict[str, Any]] = []
        spec = eval_backends.BackendSpec("local", f"http://127.0.0.1:{port}/v1")
        llm.llm_client = eval_backends.RecordingClient(client, spec, calls)

        async def send(row: Dict[str, Any]) -> str:
            messages = request_messages(row, folder)
            frames = [p for p in messages[1]["content"] if p["type"] == "image_url"]
            return await llm._call(messages, len(frames), name)

        async def run() -> None:
            for row in rows:
                before = len(calls)
                error = None
                try:
                    reply = await send(row)
                except Exception as exc:
                    reply, error = "", f"{type(exc).__name__}: {str(exc)[:300]}"
                quips: List[Any] = []
                seen = None
                try:
                    objects = llm.parse_model_objects(reply)
                    quips = llm.extract_quips(objects)
                    seen = next((o.get("seen") for o in objects if "seen" in o), None)
                except Exception as exc:
                    error = error or f"{type(exc).__name__}: {exc}"
                call = calls[before] if len(calls) > before else {}
                usage = call.get("usage") or {}
                result["windows"].append({
                    "segment": row["metadata"]["segment"], "window": row["metadata"]["window"], "schema_valid": schema_valid(reply),
                    "seconds": call.get("latency_s"), "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                    "error": error, "seen": seen, "quips": [{"t": q["timestamp"], "text": q["text"]} for q in quips], "raw": reply[:2000],
                })

        asyncio.run(run())
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    seconds = [w["seconds"] for w in result["windows"] if w["seconds"] is not None]
    result["summary"] = {
        "schema_valid": sum(w["schema_valid"] for w in result["windows"]), "windows": len(result["windows"]),
        "seconds_per_window": round(sum(seconds) / len(seconds), 1) if seconds else None,
        "prompt_tokens": [w["prompt_tokens"] for w in result["windows"]],
    }
    return result


# ---------------------------------------------------------------------------------------------------------- commands

def dry_run() -> int:
    print("WOULD DEPLOY (nothing is deployed by this command)")
    print(json.dumps(deploy_spec(), indent=2))
    path = DATA_DIR / "dataset.jsonl"
    if path.exists():
        rows = read_dataset(path)
        items = upload_plan(rows, DATA_DIR)
        train_rows = split_rows(rows, "train")
        steps = math.ceil(len(train_rows) / EFFECTIVE_BATCH)
        print("WOULD SEND (nothing is sent by this command)")
        print(json.dumps({"to_volume": VOLUME_NAME, "files": len(items), "bytes": sum(p.stat().st_size for p, _ in items),
                          "train_rows": len(train_rows), "validation_rows": len(split_rows(rows, "validation")),
                          "steps_per_epoch": steps, "epochs": EPOCHS, "warmup_steps": warmup_steps(steps * EPOCHS),
                          "validation_after_steps": eval_steps(steps * EPOCHS)}, indent=2))
    else:
        print(f"No dataset at {path}")
    return 0


def volume_handle() -> Any:
    if modal is None:
        raise SystemExit("The modal package is not installed (requirements-cloud.txt)")
    return modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)


def fetch(out: Path, volume: Any, run: Callable[..., Any] = subprocess.run) -> int:
    info = read_remote_json(volume, "gguf/conversion.json")
    for arm, name in GGUF_NAMES.items():
        dest = out / name
        run([sys.executable, "-m", "modal", "volume", "get", VOLUME_NAME, f"gguf/{name}", str(dest), "--force"],
            check=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        digest = hashlib.sha256()
        with dest.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 24), b""):
                digest.update(chunk)
        if digest.hexdigest() != info[arm]["sha256"] or dest.stat().st_size != info[arm]["bytes"]:
            raise SystemExit(f"{name}: the downloaded file does not match the recorded size and sha256")
        print(f"{name}: {dest.stat().st_size} bytes, sha256 {digest.hexdigest()} (matches)")
    write = out / "conversion.json"
    write.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return 0


def run_check(args: argparse.Namespace) -> int:
    free = free_memory_gb()
    print(f"free memory: {free:.2f} GB")
    if free < MIN_FREE_GB and not args.force:
        print(f"Under {MIN_FREE_GB:.0f} GB: close Edge (or other programs) first, then run again")
        return 2
    target = args.out / "schema_check.json"
    results = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    for arm in args.arms:  # one arm at a time also works: each result is added to the file
        results[arm] = check_model(arm, args.out / GGUF_NAMES[arm], args.mmproj, args.server_exe, DATA_DIR, args.out, args.port)
        results[arm]["free_memory_gb_at_start"] = round(free, 2)
        target.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(results[arm]["summary"]), flush=True)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the deployment and the plan; no network")
    parser.add_argument("step", nargs="?", choices=["upload", "base", "env", "prepare", "smoke", "train", "convert", "fetch", "check", "report"])
    parser.add_argument("--out", type=Path, default=STUDENT_DIR)
    parser.add_argument("--arms", nargs="+", choices=["tuned", "base"], default=["tuned", "base"])
    parser.add_argument("--server-exe", default=r"C:\AI\models\llama-b10679-bin-win-vulkan-x64\llama-server.exe")
    parser.add_argument("--mmproj", type=Path, default=Path(r"C:\AI\models\mmproj-Qwen3.5-9B-F16.gguf"))
    parser.add_argument("--port", type=int, default=8077)
    parser.add_argument("--force", action="store_true", help="check: do not refuse when free memory is low")
    args = parser.parse_args(argv)
    if args.dry_run:
        return dry_run()
    if args.step is None:
        parser.print_usage()
        return 2
    out = args.out
    if args.step == "upload":
        return upload(DATA_DIR, volume_handle)
    if args.step in ("base", "env", "prepare"):
        return launch(args.step, out)
    if args.step == "convert":  # detached: a local kill must not lose the conversion
        return launch(args.step, out, detach=True)
    if args.step == "smoke":
        return launch("train", out, ["--mode", "smoke", "--epochs", str(EPOCHS)], gpu=True)
    if args.step == "train":
        stats = read_remote_json(volume_handle(), "runs/smoke/stats.json")
        plan = train_plan(stats, read_sessions(out))
        print(json.dumps(plan, indent=2))
        if plan["epochs"] == 0:
            print(f"Even 1 epoch projects over {MAX_PROJECTED_HOURS} h: stopping, nothing was started")
            return 2
        return launch("train", out, ["--mode", "full", "--epochs", str(plan["epochs"])], gpu=True, detach=True)
    if args.step == "fetch":
        return fetch(out, volume_handle())
    if args.step == "check":
        return run_check(args)
    sessions = read_sessions(out)
    seconds = gpu_seconds(sessions)
    print(json.dumps({"gpu_seconds": seconds, "cost": gpu_cost(seconds), "sessions": sessions}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
