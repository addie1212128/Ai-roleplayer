#!/usr/bin/env python3
"""LANTERN cloned-voice TTS service — runs on the GPU pod, beside Ollama.

Serves Chatterbox (Resemble AI, MIT licence) zero-shot voice cloning over HTTP
on the private Tailscale network. LANTERN's web app on the VPS POSTs text (plus
a short reference clip to clone) here and gets back WAV audio. Everything stays
on your own machines, and the model applies no content filter — it reads
exactly what it is given.

It also hears: POST /transcribe takes a short WAV clip (a caller's words in a
voice call) and returns the text, with Whisper (OpenAI, MIT licence) running
here on the pod, so callers' voices never go to an outside service. Whisper
loads in the background at start-up; nothing is stored.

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
    LANTERN_STT         0 turns speech-to-text off (default on)
    LANTERN_STT_MODEL   Whisper model (default openai/whisper-large-v3-turbo)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import os
import re
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

DEVICE = (os.environ.get("LANTERN_TTS_DEVICE", "").strip()
          or ("cuda" if torch.cuda.is_available() else "cpu"))
CACHE_DIR = Path(os.environ.get("LANTERN_TTS_CACHE") or tempfile.gettempdir()) / "lantern_tts_refs"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="LANTERN TTS (Chatterbox)")
_model = None
_gpu_lock = asyncio.Lock()   # one GPU → serialize generations
# Stories in other languages (Spanish, French, …): Chatterbox's multilingual model,
# loaded the first time a non-English line comes in. If this chatterbox-tts doesn't
# have it (older install), lines are spoken by the English model as before.
_mtl_model = None
_mtl_error = ""
_mtl_init = threading.Lock()

STT_ON = os.environ.get("LANTERN_STT", "1").strip() != "0"
STT_MODEL = os.environ.get("LANTERN_STT_MODEL", "").strip() or "openai/whisper-large-v3-turbo"
STT_RATE = 16000              # what Whisper hears
STT_MAX_SECONDS = 60
STT_MAX_BYTES = 8_000_000
STT_MIN_RMS = 0.003           # quieter than this is silence: Whisper "hears" words in silence
_stt = None
_stt_error = ""
_stt_init = threading.Lock()  # one load, even if a call arrives while it's loading
_stt_lock = asyncio.Lock()    # one transcription at a time (separate from speech, so neither waits)
# Phrases Whisper makes up from noise (it learned them from video subtitles); never
# what a caller in a roleplay said.
_STT_HALLUCINATIONS = re.compile(
    r"(thanks? (you )?for watching|please subscribe|like and subscribe|subtitles? by|"
    r"captions? by|amara\.org|transcribed by)", re.I)


def _get_model():
    global _model
    if _model is None:
        _model = ChatterboxTTS.from_pretrained(device=DEVICE)
    return _model


def _get_mtl():
    """The multilingual model, or None when it can't load here (the English one speaks)."""
    global _mtl_model, _mtl_error
    with _mtl_init:
        if _mtl_model is None and not _mtl_error:
            try:
                from chatterbox.mtl_tts import ChatterboxMultilingualTTS
                _mtl_model = ChatterboxMultilingualTTS.from_pretrained(device=DEVICE)
                print(f"[lantern-tts] multilingual voice loaded on {DEVICE}", flush=True)
            except Exception as e:   # older chatterbox-tts, or the download failed
                _mtl_error = f"{type(e).__name__}: {e}"[:300]
                print(f"[lantern-tts] multilingual voice unavailable ({_mtl_error}); "
                      "speaking with the English model", flush=True)
    return _mtl_model


class TtsReq(BaseModel):
    text: str
    ref_audio_b64: Optional[str] = None
    ref_ext: str = "wav"
    exaggeration: Optional[float] = None
    cfg_weight: Optional[float] = None
    language: Optional[str] = None   # e.g. "es": the multilingual model, when it's here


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
              exaggeration: Optional[float], cfg_weight: Optional[float],
              language: Optional[str] = None) -> bytes:
    lang = (language or "").strip().lower()
    model = _get_mtl() if re.fullmatch(r"[a-z]{2}", lang) and lang != "en" else None
    kw: dict = {}
    if model is not None:
        kw["language_id"] = lang
    else:
        model = _get_model()
    if ref_path:
        kw["audio_prompt_path"] = ref_path
    if exaggeration is not None:
        kw["exaggeration"] = exaggeration
    if cfg_weight is not None:
        kw["cfg_weight"] = cfg_weight
    wav = model.generate(text, **kw)
    return _to_wav_bytes(wav, model.sr)


def _get_stt():
    global _stt, _stt_error
    with _stt_init:
        if _stt is None:
            try:
                from transformers import pipeline
                dtype = torch.float16 if str(DEVICE).startswith("cuda") else torch.float32
                _stt = pipeline("automatic-speech-recognition", model=STT_MODEL,
                                torch_dtype=dtype, device=DEVICE)
                _stt_error = ""
            except Exception as e:
                _stt_error = str(e)[:300]
                raise
    return _stt


def _read_wav(raw: bytes) -> np.ndarray:
    """16 kHz mono float32 from a PCM WAV (8/16/24/32-bit, any rate, 1-2 channels)."""
    try:
        with wave.open(io.BytesIO(raw)) as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            frames = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise ValueError(f"not a PCM WAV clip ({e})")
    if ch not in (1, 2) or not 8000 <= rate <= 48000 or width not in (1, 2, 3, 4):
        raise ValueError("unsupported WAV format")
    if n == 0 or n > rate * STT_MAX_SECONDS:
        raise ValueError(f"clip must be between 0 and {STT_MAX_SECONDS} seconds")
    if width == 1:
        audio = (np.frombuffer(frames, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        audio = np.frombuffer(frames, "<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(frames, np.uint8).reshape(-1, 3)
        audio = ((b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8)
                  | (b[:, 2].astype(np.int32) << 16)) << 8 >> 8).astype(np.float32) / 8388608.0
    else:
        audio = np.frombuffer(frames, "<i4").astype(np.float32) / 2147483648.0
    if ch == 2:
        audio = audio.reshape(-1, 2).mean(axis=1)
    if rate != STT_RATE:     # linear resample (the app already sends 16 kHz)
        dur = len(audio) / rate
        t_new = np.linspace(0.0, dur, int(round(dur * STT_RATE)), endpoint=False)
        audio = np.interp(t_new, np.arange(len(audio)) / rate, audio).astype(np.float32)
    return audio


def _transcribe(raw: bytes, language: Optional[str]) -> str:
    audio = _read_wav(raw)
    if audio.size == 0 or float(np.sqrt(np.mean(audio ** 2))) < STT_MIN_RMS:
        return ""
    kw: dict = {"task": "transcribe"}
    if language:
        kw["language"] = language
    out = _get_stt()({"raw": audio, "sampling_rate": STT_RATE}, generate_kwargs=kw)
    text = re.sub(r"\s+", " ", (out or {}).get("text") or "").strip()
    return "" if _STT_HALLUCINATIONS.search(text) else text[:2000]


@app.get("/health")
async def health():
    return {"status": "ok", "model": "chatterbox", "device": DEVICE,
            "loaded": _model is not None,
            "stt": STT_MODEL if STT_ON else "", "stt_loaded": _stt is not None,
            "stt_error": _stt_error,
            "multilingual_loaded": _mtl_model is not None, "multilingual_error": _mtl_error}


@app.post("/transcribe")
async def transcribe(request: Request, language: Optional[str] = None):
    """A caller's words: a short PCM WAV clip in, {"text": ...} out. Nothing is kept."""
    if not STT_ON:
        raise HTTPException(404, "Speech-to-text is off on this pod (LANTERN_STT=0).")
    raw = await request.body()
    if not raw or len(raw) > STT_MAX_BYTES:
        raise HTTPException(400, "Send one short WAV clip.")
    language = (language or "").strip().lower()
    if not re.fullmatch(r"[a-z]{2,3}", language):
        language = None
    try:
        async with _stt_lock:
            loop = asyncio.get_running_loop()
            text = await loop.run_in_executor(None, _transcribe, raw, language)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"transcription failed: {e}")
    return {"text": text}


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
                None, _generate, text, ref_path, req.exaggeration, req.cfg_weight, req.language)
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
    if STT_ON:   # Whisper loads in the background, so the first call doesn't wait for it
        def _preload_stt():
            try:
                _get_stt()
                print(f"[lantern-tts] speech-to-text ready ({STT_MODEL})")
            except Exception as e:  # pragma: no cover - retried on the first call
                print(f"[lantern-tts] WARNING: speech-to-text didn't load ({e}); will retry on the first call")
        threading.Thread(target=_preload_stt, daemon=True).start()
    uvicorn.run(app, host=os.environ.get("LANTERN_TTS_HOST", "0.0.0.0"),
                port=int(os.environ.get("LANTERN_TTS_PORT", "5005")))
