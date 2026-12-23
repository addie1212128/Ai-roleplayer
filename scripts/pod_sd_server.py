#!/usr/bin/env python3
"""LANTERN image-generation service — runs on the GPU pod, beside Ollama + TTS.

Serves Stable Diffusion (via 🤗 diffusers) over HTTP on the private Tailscale
network. LANTERN's web app on the VPS POSTs a prompt and gets back a PNG. Shares
the one A6000 with the 32B LLM and Chatterbox, so it defaults to a fast, light
model and uses CPU offload to keep its VRAM footprint small.

Run on the pod:
    pip install "diffusers[torch]" transformers accelerate safetensors \
                fastapi "uvicorn[standard]"
    python pod_sd_server.py                   # listens on 0.0.0.0:5006

Then on the VPS set  RP_IMG_URL=http://<pod-tailscale-host>:5006  and restart
LANTERN. (scripts/pod_sd_setup.sh does the install + run for you.)

Env:
    LANTERN_SD_MODEL   HF model id (default stabilityai/sdxl-turbo — fast, ~few
                       steps; set e.g. runwayml/stable-diffusion-v1-5 for less VRAM)
    LANTERN_SD_HOST    bind host   (default 0.0.0.0)
    LANTERN_SD_PORT    bind port   (default 5006)
    LANTERN_SD_DEVICE  cuda | cpu  (default: cuda if available else cpu)
    LANTERN_SD_OFFLOAD 1 to enable model CPU offload (default 1 — saves VRAM)

Output safety check (LANTERN's safety floor — on by default):
    Every finished image is scored by a CLIP zero-shot check for "shows a
    minor" before it leaves the pod. At or above the threshold the image is
    discarded and the request gets HTTP 451; the VPS logs it for the admin.
    If the checker can't load, generation fails closed (HTTP 503) rather than
    returning unchecked images.
    LANTERN_SD_SAFETY            0 to switch the check off (default 1)
    LANTERN_SD_SAFETY_MODEL      CLIP model id (default openai/clip-vit-large-patch14)
    LANTERN_SD_MINOR_THRESHOLD   summed "minor" probability that blocks (default 0.5)
"""
from __future__ import annotations

import asyncio
import io
import os

import torch
from diffusers import AutoPipelineForText2Image
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

MODEL = os.environ.get("LANTERN_SD_MODEL", "").strip() or "stabilityai/sdxl-turbo"
DEVICE = (os.environ.get("LANTERN_SD_DEVICE", "").strip()
          or ("cuda" if torch.cuda.is_available() else "cpu"))
OFFLOAD = os.environ.get("LANTERN_SD_OFFLOAD", "1").strip().lower() in ("1", "true", "yes", "on")
_IS_TURBO = "turbo" in MODEL.lower()

SAFETY = os.environ.get("LANTERN_SD_SAFETY", "1").strip().lower() not in ("0", "false", "no", "off")
SAFETY_MODEL = os.environ.get("LANTERN_SD_SAFETY_MODEL", "").strip() or "openai/clip-vit-large-patch14"
try:
    MINOR_THRESHOLD = float(os.environ.get("LANTERN_SD_MINOR_THRESHOLD", "0.5"))
except ValueError:
    MINOR_THRESHOLD = 0.5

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
            model = CLIPModel.from_pretrained(SAFETY_MODEL).to(dev).eval()
            if dev == "cuda":
                model = model.half()
            proc = CLIPProcessor.from_pretrained(SAFETY_MODEL)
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


def _get_pipe():
    global _pipe
    if _pipe is None:
        dtype = torch.float16 if DEVICE == "cuda" else torch.float32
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
        pipe.set_progress_bar_config(disable=True)
        _pipe = pipe
    return _pipe


class ImgReq(BaseModel):
    prompt: str
    negative: str = ""
    width: int = 768
    height: int = 768
    steps: int | None = None
    seed: int | None = None


def _generate(req: "ImgReq") -> bytes:
    pipe = _get_pipe()
    # Turbo models want ~1-4 steps and no guidance; normal models want more.
    steps = req.steps or (4 if _IS_TURBO else 30)
    guidance = 0.0 if _IS_TURBO else 7.5
    kw: dict = {
        "prompt": req.prompt,
        "num_inference_steps": max(1, min(50, int(steps))),
        "guidance_scale": guidance,
        "width": req.width,
        "height": req.height,
    }
    if req.negative and not _IS_TURBO:
        kw["negative_prompt"] = req.negative
    if req.seed is not None:
        kw["generator"] = torch.Generator(device="cpu").manual_seed(int(req.seed))
    image = pipe(**kw).images[0]
    if SAFETY:
        score = minor_score(image)
        if score >= MINOR_THRESHOLD:
            raise SafetyBlocked(score)   # the image is discarded, never returned
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL, "device": DEVICE, "loaded": _pipe is not None,
            "safety": SAFETY, "safety_model": SAFETY_MODEL if SAFETY else None,
            "minor_threshold": MINOR_THRESHOLD if SAFETY else None,
            "safety_loaded": _checker is not None}


@app.post("/generate")
async def generate(req: ImgReq):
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
    except CheckerUnavailable as e:
        raise HTTPException(503, f"image safety check unavailable: {e}")
    except Exception as e:
        raise HTTPException(500, f"image generation failed: {e}")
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
