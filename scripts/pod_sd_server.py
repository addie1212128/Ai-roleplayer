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
"""
from __future__ import annotations

import asyncio
import io
import os

import torch
from diffusers import AutoPipelineForText2Image
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

MODEL = os.environ.get("LANTERN_SD_MODEL", "").strip() or "stabilityai/sdxl-turbo"
DEVICE = (os.environ.get("LANTERN_SD_DEVICE", "").strip()
          or ("cuda" if torch.cuda.is_available() else "cpu"))
OFFLOAD = os.environ.get("LANTERN_SD_OFFLOAD", "1").strip().lower() in ("1", "true", "yes", "on")
_IS_TURBO = "turbo" in MODEL.lower()

app = FastAPI(title="LANTERN image gen (Stable Diffusion)")
_pipe = None
_gpu_lock = asyncio.Lock()   # one GPU → serialize generations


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
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL, "device": DEVICE, "loaded": _pipe is not None}


@app.post("/generate")
async def generate(req: ImgReq):
    if not (req.prompt or "").strip():
        raise HTTPException(400, "No prompt.")
    try:
        async with _gpu_lock:
            loop = asyncio.get_running_loop()
            png = await loop.run_in_executor(None, _generate, req)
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
    uvicorn.run(app, host=os.environ.get("LANTERN_SD_HOST", "0.0.0.0"),
                port=int(os.environ.get("LANTERN_SD_PORT", "5006")))
