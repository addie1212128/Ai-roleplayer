"""Client for the local cloned-voice TTS service (Chatterbox on the GPU pod).

LANTERN's web app runs on the always-on VPS, which has no GPU. The expressive,
voice-cloning TTS model (Chatterbox) runs on the RunPod pod beside the LLM and
is reached over the private Tailscale network — exactly like Ollama. This module
is the thin client: it POSTs text (plus an optional reference clip to clone) to
that service and hands back WAV audio. Nothing ever leaves the operator's own
machines, and the model applies no content filter — it reads what it's given.

Dormant until RP_TTS_URL is set. With no URL, enabled() is False and the web UI
falls back to the browser's built-in speech synthesis.
"""
from __future__ import annotations

import base64
import os
from typing import Optional

import httpx

# Hard cap so one runaway reply can't tie the GPU up for minutes. The browser
# also trims, but never trust the client.
MAX_TTS_CHARS = 4000


def base_url() -> str:
    return os.environ.get("RP_TTS_URL", "").strip().rstrip("/")


def enabled() -> bool:
    return bool(base_url())


def _timeout() -> float:
    try:
        return float(os.environ.get("RP_TTS_TIMEOUT", "120") or 120)
    except ValueError:
        return 120.0


# The languages the pod's multilingual voice (Chatterbox) speaks. Others (Thai, Vietnamese) are read by
# the player's own device voice: the app asks, gets told no at once, and falls back.
POD_LANGUAGES = frozenset({"ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl",
                           "no", "pl", "pt", "ru", "sv", "sw", "tr", "zh"})


# Indonesian is read by the Malay voice: the two share their spelling and their sounds.
POD_ALIASES = {"id": "ms"}


def pod_language(language: Optional[str]) -> Optional[str]:
    return POD_ALIASES.get(language or "", language) or None


def pod_speaks(language: Optional[str]) -> bool:
    return not language or pod_language(language) in POD_LANGUAGES


def clamp_text(text: str) -> str:
    text = (text or "").strip()
    return text[:MAX_TTS_CHARS] if len(text) > MAX_TTS_CHARS else text


async def synthesize(text: str, ref_bytes: Optional[bytes] = None, ref_ext: str = "",
                     exaggeration: Optional[float] = None,
                     cfg_weight: Optional[float] = None, language: Optional[str] = None) -> bytes:
    """Return WAV audio bytes for `text`, cloning `ref_bytes` when given.

    Raises RuntimeError when TTS isn't configured and httpx errors when the pod
    service is unreachable or returns non-2xx, so the caller can fall back.
    """
    url = base_url()
    if not url:
        raise RuntimeError("TTS is not configured (RP_TTS_URL is unset).")
    text = clamp_text(text)
    if not text:
        raise ValueError("No text to speak.")
    payload: dict = {"text": text}
    if ref_bytes:
        payload["ref_audio_b64"] = base64.b64encode(ref_bytes).decode("ascii")
        if ref_ext:
            payload["ref_ext"] = ref_ext.lstrip(".").lower()
    if exaggeration is not None:
        payload["exaggeration"] = exaggeration
    if cfg_weight is not None:
        payload["cfg_weight"] = cfg_weight
    if language and language != "en":       # the pod's multilingual voice (English is the default model)
        payload["language"] = language
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        r = await client.post(f"{url}/tts", json=payload)
        r.raise_for_status()
        return r.content


# --- speech-to-text (voice calls) ---------------------------------------------
# Whisper runs on the same pod service (POST /transcribe), so callers' voices stay
# on the operator's own machines too. RP_STT_URL can point somewhere else.

def stt_url() -> str:
    return (os.environ.get("RP_STT_URL", "").strip() or base_url()).rstrip("/")


def stt_enabled() -> bool:
    return bool(stt_url())


def _stt_timeout() -> float:
    try:
        return float(os.environ.get("RP_STT_TIMEOUT", "60") or 60)
    except ValueError:
        return 60.0


async def transcribe(wav: bytes, language: Optional[str] = None) -> str:
    """The words in one short WAV clip. Raises like synthesize() so the caller can say why."""
    url = stt_url()
    if not url:
        raise RuntimeError("Speech-to-text is not configured (RP_TTS_URL / RP_STT_URL unset).")
    params = {"language": language} if language else None
    async with httpx.AsyncClient(timeout=_stt_timeout()) as client:
        r = await client.post(f"{url}/transcribe", content=wav, params=params,
                              headers={"Content-Type": "audio/wav"})
        r.raise_for_status()
        return str((r.json() or {}).get("text") or "").strip()


async def stt_health() -> dict:
    """The speech-to-text service's /health ({} when it doesn't answer)."""
    url = stt_url()
    if not url:
        return {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{url}/health")
            r.raise_for_status()
            return r.json()
    except Exception:
        return {}


async def health() -> dict:
    """Best-effort liveness probe of the pod service; {} on any failure."""
    url = base_url()
    if not url:
        return {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{url}/health")
            r.raise_for_status()
            return r.json()
    except Exception:
        return {}
