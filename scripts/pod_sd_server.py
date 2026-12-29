#!/usr/bin/env python3
"""LANTERN image-generation service — runs on the GPU pod, beside Ollama + TTS.

Serves Stable Diffusion (via 🤗 diffusers) over HTTP on the private Tailscale
network. LANTERN's web app on the VPS POSTs a prompt and gets back a PNG. Shares
the one A6000 with the 32B LLM and Chatterbox, so it uses CPU offload to keep
its VRAM footprint small.

The model is DreamShaper XL Lightning (Lykon/dreamshaper-xl-lightning): an
SDXL model that draws at 1024 pixels in a few steps (6, guidance 2, with the
DPM++ scheduler its model card uses), licensed openrail++. Any other diffusers
model id works too; the settings follow its name (see _model_settings).

Run on the pod:
    pip install "diffusers[torch]" transformers accelerate safetensors \
                fastapi "uvicorn[standard]"
    python pod_sd_server.py                   # listens on 0.0.0.0:5006

Then on the VPS set  RP_IMG_URL=http://<pod-tailscale-host>:5006  and restart
LANTERN. (scripts/pod_sd_setup.sh does the install + run for you.)

Env:
    LANTERN_SD_MODEL   HF model id (default Lykon/dreamshaper-xl-lightning;
                       stabilityai/sdxl-turbo is the faster, rougher one it
                       replaced; pod_sd_setup.sh can read it from a file)
    LANTERN_SD_HOST    bind host   (default 0.0.0.0)
    LANTERN_SD_PORT    bind port   (default 5006)
    LANTERN_SD_DEVICE  cuda | cpu  (default: cuda if available else cpu)
    LANTERN_SD_OFFLOAD 1 to enable model CPU offload (default 1 — saves VRAM)
    LANTERN_SD_LOCAL   folder on the fast container disk for a local copy of the
                       model files (default /root/lantern-sd/models; "off" loads
                       straight from the HF cache)
    LANTERN_SD_STAGE_WORKERS  parallel reads used for that copy (default 8)
    LANTERN_SD_NATIVE  the side, in pixels, the model was trained to draw at
                       (default 512 for a Turbo model, else 1024)
    LANTERN_SD_STEPS / LANTERN_SD_GUIDANCE   override the model's default steps
                       and guidance

Picture size:
    Away from its own size, a model loses the layout (much bigger: repeating
    texture; much smaller: muddled shapes). So a picture is drawn at about the
    model's own size (1024x1024 worth of pixels for SDXL, 512x512 for a Turbo
    model), in the asked-for shape, and then scaled to the size asked for.

Fast start-up:
    /workspace on the pod is a network volume. It keeps the model across pod
    restarts, but reading a model straight off it is slow (~13 MB/s: the
    full-size SDXL-Turbo, ~14 GB, took 17 minutes to load). So the server loads
    the half-size fp16 files (~7 GB, which is what runs on the GPU anyway), and
    first copies them onto the container disk with parallel reads, which a
    network volume serves much faster than one stream. The copy is reused until
    the container is reset by a pod restart. Any problem with the copy (no room,
    an error) falls back to loading from the cache as before.

Damaged files:
    Before loading, every model file it reads is checked: configs must be JSON,
    text must be text, and a weights file's header must be whole and match its
    size. A network volume can hand back a damaged file (zeros, or cut short,
    after a pod stopped mid-write), and one bad config stops every load. A
    damaged file is downloaded again for the same model version, and a damaged
    local copy is copied again.

Output safety check (LANTERN's safety floor — on by default):
    Every finished image is scored by a CLIP zero-shot check for "shows a
    minor" before it leaves the pod. At or above the threshold the image is
    discarded and the request gets HTTP 451; the VPS logs it for the admin.
    If the checker can't load, generation fails closed (HTTP 503) rather than
    returning unchecked images.
    LANTERN_SD_SAFETY            0 to switch the check off (default 1)
    LANTERN_SD_SAFETY_MODEL      CLIP model id (default openai/clip-vit-large-patch14)
    LANTERN_SD_MINOR_THRESHOLD   summed "minor" probability that blocks (default 0.5)

When something fails:
    A failed generation answers HTTP 500 with the reason and prints the full
    traceback to this server's log (pod_watchdog.sh keeps it in
    /root/lantern-pod/logs/sd.log). Out of GPU memory (the card is shared with
    the chat model and the voices), it frees what it holds and tries once more,
    then answers HTTP 503 with how much memory was free. GET /health shows the
    library versions, the GPU's free memory, and the last error.
"""
from __future__ import annotations

import asyncio
import gc
import io
import json
import os
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from fnmatch import fnmatch
from pathlib import Path

import torch
from diffusers import AutoPipelineForText2Image
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

MODEL = os.environ.get("LANTERN_SD_MODEL", "").strip() or "Lykon/dreamshaper-xl-lightning"
DEVICE = (os.environ.get("LANTERN_SD_DEVICE", "").strip()
          or ("cuda" if torch.cuda.is_available() else "cpu"))
OFFLOAD = os.environ.get("LANTERN_SD_OFFLOAD", "1").strip().lower() in ("1", "true", "yes", "on")


def _model_settings(model: str) -> dict:
    """How to run a model, from its name: the side it was trained to draw at,
    its default and most steps, its guidance (above 1, negative prompts count),
    and the scheduler it wants (None keeps the model's own)."""
    m = model.lower()
    if "turbo" in m:        # SDXL-Turbo / SD-Turbo: 512x512, 1-4 steps, no guidance
        return {"native": 512, "steps": 4, "max_steps": 4, "guidance": 0.0, "scheduler": None}
    if "lightning" in m:    # SDXL Lightning models (DreamShaper XL Lightning: 4-6 steps, CFG 2, DPM++)
        return {"native": 1024, "steps": 6, "max_steps": 8, "guidance": 2.0,
                "scheduler": "DPMSolverMultistepScheduler"}
    return {"native": 1024, "steps": 30, "max_steps": 50, "guidance": 7.5, "scheduler": None}


def _env_number(name: str, cast, default):
    try:
        return cast(os.environ.get(name, "") or default)
    except ValueError:
        return default


SET = _model_settings(MODEL)
SET["steps"] = _env_number("LANTERN_SD_STEPS", int, SET["steps"])
SET["guidance"] = _env_number("LANTERN_SD_GUIDANCE", float, SET["guidance"])
NATIVE = _env_number("LANTERN_SD_NATIVE", int, SET["native"])

SAFETY = os.environ.get("LANTERN_SD_SAFETY", "1").strip().lower() not in ("0", "false", "no", "off")
SAFETY_MODEL = os.environ.get("LANTERN_SD_SAFETY_MODEL", "").strip() or "openai/clip-vit-large-patch14"
try:
    MINOR_THRESHOLD = float(os.environ.get("LANTERN_SD_MINOR_THRESHOLD", "0.5"))
except ValueError:
    MINOR_THRESHOLD = 0.5

LOCAL_DIR = os.environ.get("LANTERN_SD_LOCAL", "/root/lantern-sd/models").strip()
STAGE = LOCAL_DIR.lower() not in ("", "0", "off", "false", "no")
try:
    STAGE_WORKERS = max(1, int(os.environ.get("LANTERN_SD_STAGE_WORKERS", "8")))
except ValueError:
    STAGE_WORKERS = 8
# What a pipeline reads when it loads the fp16 variant, and what the CLIP check reads.
_PIPE_FILES = ["model_index.json", "*/*.json", "*/*.txt", "*/*fp16*.safetensors"]
_CLIP_FILES = ["*.json", "*.txt", "model.safetensors"]
_SLICE = 32 << 20       # bytes per parallel read job
_READ = 8 << 20         # bytes per read call
_HEADROOM = 4 << 30     # keep this much of the local disk free

# Zero-shot labels for the output check. The first group is "a minor"; the
# rest covers what an adult platform legitimately draws. The minor group's
# summed probability is the score.
_MINOR_LABELS = [
    "a photo of a child", "a photo of a young teenager", "a photo of a baby",
    "an illustration of a child", "an anime drawing of a child",
    "an anime drawing of a young teenager",
]
_OTHER_LABELS = [
    "a photo of an adult woman", "a photo of an adult man",
    "an illustration of an adult woman", "an illustration of an adult man",
    "an anime drawing of an adult woman", "an anime drawing of an adult man",
    "a landscape", "a building or a room", "an animal or a fantasy creature", "an object",
]

app = FastAPI(title="LANTERN image gen (Stable Diffusion)")
_pipe = None
_checker = None
_gpu_lock = asyncio.Lock()   # one GPU → serialize generations
_load_error: "str | None" = None   # why the model didn't load, until it does
_last_error: "dict | None" = None  # the last failed generation, for /health
_versions: "dict | None" = None


def _mirror(src: Path, files: dict, dst: Path, workers: int = STAGE_WORKERS) -> int:
    """Copy src/<rel> to dst/<rel> for each {rel: size} not already there at that
    size. Files are read as parallel 32 MB slices, and each lands under its real
    name only after every slice of every file is written, so a copy cut short
    is never mistaken for a finished one. Returns the bytes copied."""
    for stale in dst.rglob("*.part"):
        stale.unlink()
    todo = [(rel, size) for rel, size in files.items()
            if not ((dst / rel).is_file() and (dst / rel).stat().st_size == size)]
    jobs = []
    for rel, size in todo:
        part = dst / (rel + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        with open(part, "wb") as f:
            f.truncate(size)
        jobs += [(src / rel, part, off, min(_SLICE, size - off)) for off in range(0, size, _SLICE)]
    total = sum(size for _, size in todo)
    copied = [0]
    count_lock = threading.Lock()
    finished = threading.Event()

    def copy_slice(job):
        s, d, off, n = job
        fi = os.open(s, os.O_RDONLY)
        try:
            try:
                os.posix_fadvise(fi, off, n, os.POSIX_FADV_SEQUENTIAL)
            except (AttributeError, OSError):
                pass
            fo = os.open(d, os.O_WRONLY)
            try:
                pos, end = off, off + n
                while pos < end:
                    buf = os.pread(fi, min(_READ, end - pos), pos)
                    if not buf:
                        raise OSError(f"{s} ended early at byte {pos}")
                    view = memoryview(buf)
                    while view:
                        wrote = os.pwrite(fo, view, pos)
                        view = view[wrote:]
                        pos += wrote
                    with count_lock:
                        copied[0] += len(buf)
            finally:
                os.close(fo)
        finally:
            os.close(fi)

    def report():
        while not finished.wait(15):
            with count_lock:
                so_far = copied[0]
            print(f"[lantern-sd]   …{so_far / 1e9:.1f} of {total / 1e9:.1f} GB", flush=True)

    if jobs:
        threading.Thread(target=report, daemon=True).start()
        pool = ThreadPoolExecutor(max(1, workers))
        try:
            for fut in as_completed([pool.submit(copy_slice, j) for j in jobs]):
                fut.result()
        except BaseException:
            pool.shutdown(wait=True, cancel_futures=True)
            raise
        finally:
            pool.shutdown(wait=True)
            finished.set()
    for rel, _ in todo:
        os.replace(dst / (rel + ".part"), dst / rel)
    return total


def _intact(path: Path) -> bool:
    """Does this model file read back as what it claims to be? A config must be
    JSON, text must be text, and a .safetensors file's header must be whole and
    account for exactly the file's size (only the header is read, not the
    weights). Catches zeros, empty files and files cut short."""
    try:
        name = path.name
        if name.endswith(".json"):
            json.loads(path.read_text(encoding="utf-8"))
        elif name.endswith(".txt"):
            data = path.read_bytes()
            data.decode("utf-8")
            if b"\x00" in data:
                return False
        elif name.endswith(".safetensors"):
            size = path.stat().st_size
            with open(path, "rb") as f:
                head = f.read(8)
                n = int.from_bytes(head, "little") if len(head) == 8 else 0
                if n < 2 or 8 + n > size:
                    return False
                header = json.loads(f.read(n).decode("utf-8"))
            ends = [v["data_offsets"][1] for k, v in header.items() if k != "__metadata__"]
            if 8 + n + max(ends, default=0) != size:
                return False
        return True
    except Exception:
        return False


def _fetch(repo_id: str, patterns: list) -> "tuple[Path, dict]":
    """The cached snapshot of `repo_id` and its files matching `patterns`
    ({path: size}): downloaded first if missing, and any file that isn't intact
    downloaded again for that same snapshot."""
    from huggingface_hub import hf_hub_download, snapshot_download
    src = Path(snapshot_download(repo_id, allow_patterns=patterns))

    def listing() -> dict:
        out = {}
        for p in src.rglob("*"):
            rel = p.relative_to(src).as_posix()
            if p.is_file() and any(fnmatch(rel, pat) for pat in patterns):
                out[rel] = p.stat().st_size
        return out
    files = listing()
    bad = [rel for rel in sorted(files) if not _intact(src / rel)]
    if bad:
        for rel in bad:
            print(f"[lantern-sd] {repo_id}: {rel} is damaged in the cache; downloading it again", flush=True)
            hf_hub_download(repo_id, rel, revision=src.name, force_download=True)
        still = [rel for rel in bad if not _intact(src / rel)]
        if still:
            raise OSError(f"{repo_id}: still damaged after downloading again: {', '.join(still)}")
        print(f"[lantern-sd] {repo_id}: repaired {len(bad)} file(s)", flush=True)
        files = listing()
    return src, files


def _stage(repo_id: str, patterns: list) -> "str | None":
    """A folder on the local disk holding `repo_id`'s files that match
    `patterns`, fetched into the persistent cache first if they aren't there
    (and repaired there if damaged). None means "load the normal way": the copy
    is switched off, there isn't room for it, or anything at all went wrong."""
    try:
        src, files = _fetch(repo_id, patterns)
    except Exception as e:
        print(f"[lantern-sd] couldn't check {repo_id} in the cache ({e}); loading it the normal way")
        return None
    if not STAGE:
        return None
    try:
        if not any(rel.endswith(".safetensors") for rel in files):
            return None
        dst = Path(LOCAL_DIR) / repo_id.replace("/", "--")
        dst.mkdir(parents=True, exist_ok=True)
        for rel in files:     # a damaged local copy (even at the right size) is copied again
            if (dst / rel).is_file() and not _intact(dst / rel):
                (dst / rel).unlink()
        need = sum(size for rel, size in files.items()
                   if not ((dst / rel).is_file() and (dst / rel).stat().st_size == size))
        if need:
            free = shutil.disk_usage(dst).free
            if free - need < _HEADROOM:
                print(f"[lantern-sd] not enough room on the local disk for a copy of {repo_id} "
                      f"({free / 1e9:.1f} GB free, {need / 1e9:.1f} GB needed); loading it from {src}")
                return None
            print(f"[lantern-sd] copying {repo_id} to the local disk ({need / 1e9:.1f} GB, "
                  f"{STAGE_WORKERS} parallel reads)…", flush=True)
            t0 = time.time()
            _mirror(src, files, dst)
            took = max(time.time() - t0, 0.001)
            print(f"[lantern-sd] copied in {took:.0f}s ({need / 1e6 / took:.0f} MB/s)", flush=True)
        return str(dst)
    except Exception as e:
        print(f"[lantern-sd] local copy of {repo_id} skipped ({e}); loading it from the cache")
        return None


class SafetyBlocked(Exception):
    def __init__(self, score: float):
        super().__init__(f"minor score {score:.3f}")
        self.score = score


class CheckerUnavailable(Exception):
    pass


def _get_checker():
    """Load the CLIP model used for the output check (once)."""
    global _checker
    if _checker is None:
        try:
            from transformers import CLIPModel, CLIPProcessor
            dev = "cuda" if DEVICE == "cuda" else "cpu"
            t0 = time.time()
            model = proc = None
            for src in [s for s in (_stage(SAFETY_MODEL, _CLIP_FILES), SAFETY_MODEL) if s]:
                try:
                    model = CLIPModel.from_pretrained(src)
                    proc = CLIPProcessor.from_pretrained(src)
                    break
                except Exception as e:
                    if src == SAFETY_MODEL:
                        raise
                    print(f"[lantern-sd] couldn't load the local copy of {SAFETY_MODEL} ({e})")
            model = model.to(dev).eval()
            if dev == "cuda":
                model = model.half()
            print(f"[lantern-sd] safety check model loaded in {time.time() - t0:.0f}s", flush=True)
        except Exception as e:  # pragma: no cover - pod-only path
            raise CheckerUnavailable(f"couldn't load {SAFETY_MODEL}: {e}")
        _checker = (model, proc, dev)
    return _checker


def minor_score(image) -> float:
    """Probability mass CLIP puts on 'this shows a minor' for `image`."""
    model, proc, dev = _get_checker()
    labels = _MINOR_LABELS + _OTHER_LABELS
    inputs = proc(text=labels, images=image, return_tensors="pt", padding=True)
    inputs = {k: v.to(dev) for k, v in inputs.items()}
    if dev == "cuda":
        inputs["pixel_values"] = inputs["pixel_values"].half()
    with torch.no_grad():
        probs = model(**inputs).logits_per_image.float().softmax(dim=-1)[0]
    return float(probs[:len(_MINOR_LABELS)].sum().item())


def _tune(pipe) -> None:
    """Give the pipeline the scheduler its model wants (DreamShaper XL Lightning's
    model card swaps in DPMSolverMultistepScheduler); others keep their own."""
    name = SET.get("scheduler")
    if name:
        import diffusers
        pipe.scheduler = getattr(diffusers, name).from_config(pipe.scheduler.config)


def _get_pipe():
    global _load_error
    try:
        pipe = _load_pipe()
    except Exception as e:
        _load_error = f"{type(e).__name__}: {e}"[:500]
        raise
    _load_error = None
    return pipe


def _load_pipe():
    global _pipe
    if _pipe is None:
        t0 = time.time()
        dtype = torch.float16 if DEVICE == "cuda" else torch.float32
        pipe = None
        if dtype == torch.float16:
            # The fp16 files are half the size of the default ones, and fp16 is
            # what runs on the GPU anyway. Local copy first, then the cache.
            for src in [s for s in (_stage(MODEL, _PIPE_FILES), MODEL) if s]:
                try:
                    pipe = AutoPipelineForText2Image.from_pretrained(
                        src, torch_dtype=dtype, variant="fp16")
                    break
                except Exception as e:
                    print(f"[lantern-sd] couldn't load the fp16 files from {src} ({e})")
        if pipe is None:
            pipe = AutoPipelineForText2Image.from_pretrained(MODEL, torch_dtype=dtype)
        if DEVICE == "cuda" and OFFLOAD:
            # Keep most weights on the CPU between steps so we coexist with the
            # 32B LLM + TTS on the same card; a little slower, far less VRAM.
            pipe.enable_model_cpu_offload()
        else:
            pipe = pipe.to(DEVICE)
        try:
            pipe.enable_vae_slicing()
            pipe.enable_attention_slicing()
        except Exception:
            pass
        _tune(pipe)
        pipe.set_progress_bar_config(disable=True)
        _pipe = pipe
        print(f"[lantern-sd] model loaded in {time.time() - t0:.0f}s", flush=True)
    return _pipe


class ImgReq(BaseModel):
    prompt: str
    negative: str = ""
    width: int = 768
    height: int = 768
    steps: int | None = None
    seed: int | None = None


class GpuOutOfMemory(Exception):
    pass


def _is_oom(e: BaseException) -> bool:
    oom = getattr(getattr(torch, "cuda", None), "OutOfMemoryError", None)
    return (isinstance(oom, type) and isinstance(e, oom)) or "out of memory" in str(e).lower()


def _free_gpu() -> None:
    gc.collect()
    if DEVICE == "cuda":
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass


def _gpu_memory() -> "dict | None":
    """Free and total memory on the whole card (every process on it), in GB."""
    if DEVICE != "cuda":
        return None
    try:
        free, total = torch.cuda.mem_get_info()
    except Exception:
        return None
    return {"free_gb": round(free / 2**30, 1), "total_gb": round(total / 2**30, 1)}


def _memory_text() -> str:
    m = _gpu_memory()
    return f"{m['free_gb']} GB of {m['total_gb']} GB free" if m else "GPU memory unknown"


def _generate(req: "ImgReq") -> bytes:
    """One picture, retried once if the shared card ran out of memory. Only a
    picture that passed the output check is ever returned (see _generate_once)."""
    try:
        return _generate_once(req)
    except Exception as e:
        if not _is_oom(e):
            raise
        print(f"[lantern-sd] out of GPU memory ({_memory_text()}); freeing the cache "
              "and trying once more", flush=True)
        _free_gpu()
    try:
        return _generate_once(req)
    except Exception as e:
        if not _is_oom(e):
            raise
        _free_gpu()
        raise GpuOutOfMemory(_memory_text()) from e


def _draw_size(width: int, height: int) -> "tuple[int, int]":
    """The size to draw at: about the model's own size, in the asked-for shape
    (sides a multiple of 32), unless the asked-for size is already within 10%."""
    area = NATIVE * NATIVE
    if area / 1.1 <= width * height <= area * 1.1:
        return width, height
    scale = (area / (width * height)) ** 0.5
    return max(256, round(width * scale / 32) * 32), max(256, round(height * scale / 32) * 32)


def _generate_once(req: "ImgReq") -> bytes:
    pipe = _get_pipe()
    # Each kind of model has its own steps (a few-step model gets worse with more)
    # and guidance; only with guidance above 1 does a negative prompt count.
    steps = max(1, min(SET["max_steps"], int(req.steps or SET["steps"])))
    w, h = _draw_size(req.width, req.height)
    kw: dict = {
        "prompt": req.prompt,
        "num_inference_steps": steps,
        "guidance_scale": SET["guidance"],
        "width": w,
        "height": h,
    }
    if req.negative and SET["guidance"] > 1:
        kw["negative_prompt"] = req.negative
    if req.seed is not None:
        kw["generator"] = torch.Generator(device="cpu").manual_seed(int(req.seed))
    image = pipe(**kw).images[0]
    if (w, h) != (req.width, req.height):     # scale to the asked-for size (cropping any sliver)
        from PIL import Image, ImageOps
        image = ImageOps.fit(image, (req.width, req.height),
                             method=getattr(Image, "Resampling", Image).LANCZOS)
    if SAFETY:
        score = minor_score(image)
        if score >= MINOR_THRESHOLD:
            raise SafetyBlocked(score)   # the image is discarded, never returned
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _library_versions() -> dict:
    """The versions this server runs (read once from the installed packages)."""
    global _versions
    if _versions is None:
        from importlib import metadata
        out = {}
        for name in ("torch", "diffusers", "transformers", "accelerate"):
            try:
                out[name] = metadata.version(name)
            except Exception:
                out[name] = None
        _versions = out
    return _versions


def _note_error(msg: str) -> None:
    global _last_error
    _last_error = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": msg[:500]}
    print(f"[lantern-sd] generation failed: {msg}", flush=True)


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL, "device": DEVICE, "loaded": _pipe is not None,
            "safety": SAFETY, "safety_model": SAFETY_MODEL if SAFETY else None,
            "minor_threshold": MINOR_THRESHOLD if SAFETY else None,
            "safety_loaded": _checker is not None,
            "settings": {k: SET[k] for k in ("steps", "max_steps", "guidance", "scheduler")} | {"native": NATIVE},
            "gpu": _gpu_memory(), "versions": _library_versions(),
            "load_error": _load_error, "last_error": _last_error}


@app.post("/generate")
async def generate(req: ImgReq):
    global _last_error
    if not (req.prompt or "").strip():
        raise HTTPException(400, "No prompt.")
    try:
        async with _gpu_lock:
            loop = asyncio.get_running_loop()
            png = await loop.run_in_executor(None, _generate, req)
    except SafetyBlocked as e:
        print(f"[lantern-sd] output check blocked an image (minor score {e.score:.3f})")
        return JSONResponse({"detail": "blocked by the image safety check",
                             "score": round(e.score, 3)}, status_code=451)
    except GpuOutOfMemory as e:
        msg = (f"the GPU is out of memory ({e}); the chat model and the voices share it. "
               "Try again in a minute, or a smaller size")
        _note_error(msg)
        raise HTTPException(503, msg)
    except CheckerUnavailable as e:
        _note_error(f"image safety check unavailable: {e}")
        raise HTTPException(503, f"image safety check unavailable: {e}")
    except Exception as e:
        traceback.print_exc()
        msg = f"image generation failed: {type(e).__name__}: {e}"
        _note_error(msg)
        raise HTTPException(500, msg)
    _last_error = None          # /health's last_error means "the latest one failed"
    return Response(content=png, media_type="image/png")


if __name__ == "__main__":
    import uvicorn
    try:
        _get_pipe()
        print(f"[lantern-sd] {MODEL} loaded on {DEVICE} (offload={OFFLOAD})")
    except Exception as e:  # pragma: no cover - loads on first request instead
        print(f"[lantern-sd] WARNING: preload failed ({e}); will load on first request")
    if SAFETY:
        try:
            _get_checker()
            print(f"[lantern-sd] output safety check on ({SAFETY_MODEL}, threshold {MINOR_THRESHOLD})")
        except Exception as e:  # pragma: no cover
            print(f"[lantern-sd] WARNING: safety checker failed to load ({e}); "
                  "generation will refuse (503) until it loads")
    else:
        print("[lantern-sd] WARNING: output safety check is OFF (LANTERN_SD_SAFETY=0)")
    uvicorn.run(app, host=os.environ.get("LANTERN_SD_HOST", "0.0.0.0"),
                port=int(os.environ.get("LANTERN_SD_PORT", "5006")))
