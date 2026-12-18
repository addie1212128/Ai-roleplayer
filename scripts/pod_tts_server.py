#!/usr/bin/env python3
"""LANTERN cloned-voice TTS service — runs on the GPU pod, beside Ollama.

Serves Chatterbox (Resemble AI, MIT licence) zero-shot voice cloning over HTTP
on the private Tailscale network. LANTERN's web app on the VPS POSTs text (plus
a short reference clip to clone) here and gets back WAV audio. Everything stays
on your own machines, and the model applies no content filter — it reads
exactly what it is given.

Run on the pod:
    pip install chatterbox-tts fastapi "uvicorn[standard]" soundfile
    python pod_tts_server.py                 # listens on 0.0.0.0:5005

Then on the VPS set  RP_TTS_URL=http://<pod-tailscale-host>:5005  and restart
LANTERN. (scripts/pod_tts_setup.sh does the install + run for you.)

Env:
    LANTERN_TTS_HOST    bind host   (default 0.0.0.0)
    LANTERN_TTS_PORT    bind port   (default 5005)
    LANTERN_TTS_DEVICE  cuda | cpu  (default: cuda if available else cpu)
    LANTERN_TTS_CACHE   dir for cached reference clips (default: system temp)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import os
import tempfile
from pathlib import Path
from typing import Optional

import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

DEVICE = (os.environ.get("LANTERN_TTS_DEVICE", "").strip()
          or ("cuda" if torch.cuda.is_available() else "cpu"))
CACHE_DIR = Path(os.environ.get("LANTERN_TTS_CACHE") or tempfile.gettempdir()) / "lantern_tts_refs"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="LANTERN TTS (Chatterbox)")
_model = None
_gpu_lock = asyncio.Lock()   # one GPU → serialize generations


def _get_model():
    global _model
    if _model is None:
        _model = ChatterboxTTS.from_pretrained(device=DEVICE)
    return _model


class TtsReq(BaseModel):
    text: str
    ref_audio_b64: Optional[str] = None
    ref_ext: str = "wav"
    exaggeration: Optional[float] = None
    cfg_weight: Optional[float] = None


def _cache_ref(raw: bytes, ext: str) -> str:
    """Write a reference clip once, keyed by content hash; reuse on repeat."""
    ext = (ext or "wav").lstrip(".").lower()
    if not ext.isalnum():
        ext = "wav"
    p = CACHE_DIR / f"{hashlib.sha256(raw).hexdigest()[:24]}.{ext}"
    if not p.exists():
        p.write_bytes(raw)
    return str(p)


def _to_wav_bytes(wav, sr: int) -> bytes:
    arr = wav.detach().to("cpu").squeeze().numpy()
    if arr.ndim > 1:                 # [channels, frames] → [frames, channels]
        arr = arr.T
    buf = io.BytesIO()
    sf.write(buf, arr, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _generate(text: str, ref_path: Optional[str],
              exaggeration: Optional[float], cfg_weight: Optional[float]) -> bytes:
    model = _get_model()
    kw: dict = {}
    if ref_path:
        kw["audio_prompt_path"] = ref_path
    if exaggeration is not None:
        kw["exaggeration"] = exaggeration
    if cfg_weight is not None:
        kw["cfg_weight"] = cfg_weight
    wav = model.generate(text, **kw)
    return _to_wav_bytes(wav, model.sr)


@app.get("/health")
async def health():
    return {"status": "ok", "model": "chatterbox", "device": DEVICE,
            "loaded": _model is not None}


@app.post("/tts")
async def tts(req: TtsReq):
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(400, "No text.")
    ref_path = None
    if req.ref_audio_b64:
        try:
            raw = base64.b64decode(req.ref_audio_b64)
        except Exception:
            raise HTTPException(400, "Bad ref_audio_b64.")
        ref_path = _cache_ref(raw, req.ref_ext)
    try:
        async with _gpu_lock:   # single GPU: one synth at a time, off the event loop
            loop = asyncio.get_running_loop()
            audio = await loop.run_in_executor(
                None, _generate, text, ref_path, req.exaggeration, req.cfg_weight)
    except Exception as e:
        raise HTTPException(500, f"synthesis failed: {e}")
    return Response(content=audio, media_type="audio/wav")


if __name__ == "__main__":
    import uvicorn
    try:
        _get_model()
        print(f"[lantern-tts] Chatterbox loaded on {DEVICE}")
    except Exception as e:  # pragma: no cover - loads on first request instead
        print(f"[lantern-tts] WARNING: preload failed ({e}); will load on first request")
    uvicorn.run(app, host=os.environ.get("LANTERN_TTS_HOST", "0.0.0.0"),
                port=int(os.environ.get("LANTERN_TTS_PORT", "5005")))
