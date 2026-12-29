"""Client for the local image-generation service (Stable Diffusion on the GPU pod).

Mirrors app/tts.py: LANTERN's web app runs on the GPU-less VPS, so image
generation runs on the RunPod A6000 beside the LLM and Chatterbox, reached over
the private Tailscale network. This module is the thin client — it POSTs a prompt
and gets back PNG bytes. Nothing leaves the operator's own machines.

Dormant until RP_IMG_URL is set. With no URL, enabled() is False and the UI hides
the "generate image" controls.
"""
from __future__ import annotations

import json
import os
from typing import Optional

import httpx

MAX_PROMPT_CHARS = 1500
# Clamp requested size to sane bounds so a client can't ask the GPU for a mural.
_MIN_DIM, _MAX_DIM = 256, 1024
_MAX_STEPS = 50


class SafetyBlocked(Exception):
    """The pod's output check refused the finished image (HTTP 451)."""

    def __init__(self, detail: str = "", score: Optional[float] = None):
        super().__init__(detail or "blocked by the image safety check")
        self.detail = detail
        self.score = score


class ServiceError(Exception):
    """The image server answered, but with an error (anything but the 451 above).
    `detail` is its own reason, e.g. "image generation failed: CUDA out of memory":
    for the operator, never for testers (it can name the server's internals)."""

    def __init__(self, status: int, detail: str = ""):
        self.status = status
        self.detail = " ".join((detail or "").split())[:500] or f"HTTP {status}"
        super().__init__(f"HTTP {status}: {self.detail}")


def _reason(r: httpx.Response) -> str:
    """The error text of a failed answer: FastAPI's {"detail": ...}, else the body."""
    try:
        body = r.json()
    except ValueError:
        return (r.text or "").strip()
    detail = body.get("detail") if isinstance(body, dict) else body
    if detail is None:
        return ""
    return detail if isinstance(detail, str) else json.dumps(detail)


def base_url() -> str:
    return os.environ.get("RP_IMG_URL", "").strip().rstrip("/")


def enabled() -> bool:
    return bool(base_url())


def _timeout() -> float:
    try:
        return float(os.environ.get("RP_IMG_TIMEOUT", "180") or 180)
    except ValueError:
        return 180.0


def clamp_prompt(text: str) -> str:
    text = (text or "").strip()
    return text[:MAX_PROMPT_CHARS] if len(text) > MAX_PROMPT_CHARS else text


def _clamp_dim(v, default: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    n = max(_MIN_DIM, min(_MAX_DIM, n))
    return n - (n % 8)   # SD needs multiples of 8


async def generate(prompt: str, negative: str = "", steps: Optional[int] = None,
                   width: Optional[int] = None, height: Optional[int] = None,
                   seed: Optional[int] = None) -> bytes:
    """Return PNG bytes for `prompt`. Raises RuntimeError when unconfigured, httpx
    errors when the pod can't be reached, SafetyBlocked when its output check
    refuses the image, and ServiceError (with the pod's reason) for any other
    failed answer, so callers can report it."""
    url = base_url()
    if not url:
        raise RuntimeError("Image generation is not configured (RP_IMG_URL is unset).")
    prompt = clamp_prompt(prompt)
    if not prompt:
        raise ValueError("No prompt given.")
    payload: dict = {
        "prompt": prompt,
        "negative": clamp_prompt(negative),
        "width": _clamp_dim(width, 768),
        "height": _clamp_dim(height, 768),
    }
    if steps is not None:
        try:
            payload["steps"] = max(1, min(_MAX_STEPS, int(steps)))
        except (TypeError, ValueError):
            pass
    if seed is not None:
        try:
            payload["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        r = await client.post(f"{url}/generate", json=payload)
        if r.status_code == 451:   # the pod's output safety check refused the image
            score = None
            detail = ""
            try:
                body = r.json()
                detail = str(body.get("detail") or "")
                score = body.get("score")
            except Exception:
                pass
            raise SafetyBlocked(detail, score)
        if not r.is_success:
            raise ServiceError(r.status_code, _reason(r))
        return r.content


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
