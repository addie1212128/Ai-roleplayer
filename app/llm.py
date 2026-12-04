"""Pluggable model backend — talk to Ollama (local) or any OpenAI-compatible API.

LANTERN started life assuming the Ollama running on your PC. For a hosted site a
cheap web host has no GPU, so generation has to come from somewhere else. This
module is the seam: every model call in the app goes through here, and a single
env var chooses where it lands.

    RP_MODEL_BACKEND = ollama (default) | openai

With `openai` it calls any OpenAI-compatible Chat Completions endpoint — the plan
targets OpenRouter (uncensored/RP models, pay-per-use), but vanilla OpenAI or a
self-hosted vLLM works too:

    RP_OPENAI_BASE_URL   (default https://openrouter.ai/api/v1)
    RP_OPENAI_API_KEY
    RP_EMBED_BACKEND     (default: follow the chat backend; set 'ollama' to keep
                          embeddings local while chat is in the cloud — the hybrid)
    RP_MONTHLY_TOKEN_CAP (0 = unlimited; an approximate monthly cutoff so a hosted
                          test round can't run up a surprise bill)

The Ollama path reproduces the app's original wire behaviour byte-for-byte, so
the default experience is unchanged. Everything normalises to the same small
shape (token deltas + a usage tally) so callers don't care which backend ran.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import AsyncIterator, Optional

import httpx

from . import storage
from .samplers import DEFAULTS


class LLMError(Exception):
    """A backend call failed in a way worth surfacing (bad status, cap hit)."""


# ---- configuration (read live so env / tests take effect immediately) --------

def backend() -> str:
    b = os.environ.get("RP_MODEL_BACKEND", "ollama").strip().lower()
    return "openai" if b in ("openai", "openrouter", "cloud") else "ollama"


def embed_backend() -> str:
    b = os.environ.get("RP_EMBED_BACKEND", "").strip().lower()
    if b in ("openai", "openrouter", "cloud"):
        return "openai"
    if b == "ollama":
        return "ollama"
    return backend()   # default: follow the chat backend


def _openai_base() -> str:
    return os.environ.get("RP_OPENAI_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")


def _embed_base() -> str:
    return (os.environ.get("RP_EMBED_BASE_URL", "").strip().rstrip("/") or _openai_base())


def _openai_headers() -> dict:
    key = os.environ.get("RP_OPENAI_API_KEY", "").strip()
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    # OpenRouter asks for these; harmless elsewhere. Deliberately generic — no
    # user/project identity leaks to the provider.
    h["HTTP-Referer"] = "https://localhost/lantern"
    h["X-Title"] = "LANTERN"
    return h


def _send_extra_samplers() -> bool:
    return os.environ.get("RP_OPENAI_SEND_EXTRA_SAMPLERS", "1").strip().lower() not in ("0", "false", "no", "off")


# ---- spend cap / usage accounting -------------------------------------------

def _usage_path():
    return storage.DATA / "usage.json"


def _load_usage() -> dict:
    try:
        return json.loads(_usage_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _record(prompt_tokens, completion_tokens, *, month=None) -> bool:
    p, c = int(prompt_tokens or 0), int(completion_tokens or 0)
    if p == 0 and c == 0:
        return True
    try:
        data = _load_usage()
        mk = month or _month_key()
        m = data.get(mk) or {"prompt": 0, "completion": 0}
        m["prompt"] = int(m.get("prompt", 0)) + p
        m["completion"] = int(m.get("completion", 0)) + c
        data[mk] = m
        storage.DATA.mkdir(parents=True, exist_ok=True)
        tmp = _usage_path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, _usage_path())
        return True
    except Exception:
        return False  # usage accounting must never break a generation


def usage_this_month() -> tuple[int, int]:
    m = _load_usage().get(_month_key()) or {}
    return int(m.get("prompt", 0)), int(m.get("completion", 0))


def cap() -> int:
    try:
        return max(0, int(os.environ.get("RP_MONTHLY_TOKEN_CAP", "0") or 0))
    except ValueError:
        return 0


def over_cap() -> bool:
    c = cap()
    if c <= 0:
        return False
    p, comp = usage_this_month()
    return (p + comp) >= c


def _check_cap() -> None:
    if over_cap():
        raise LLMError("Monthly token cap reached — raise RP_MONTHLY_TOKEN_CAP or wait for next month.")


def status() -> dict:
    p, c = usage_this_month()
    return {"backend": backend(), "embed_backend": embed_backend(),
            "monthly_cap": cap(), "used_this_month": p + c,
            "prompt_tokens": p, "completion_tokens": c,
            "base_url": _openai_base() if backend() == "openai" else None}


# ---- vector helpers ----------------------------------------------------------

def _normalize(vec):
    if not vec:
        return None
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return None
    return [x / norm for x in vec]


# ---- OpenAI-compatible option translation -----------------------------------

def _openai_options(options: dict) -> dict:
    o = {}
    for k in ("temperature", "top_p", "seed"):
        if options.get(k) is not None:
            o[k] = options[k]
    if options.get("num_predict"):
        o["max_tokens"] = options["num_predict"]
    if options.get("stop"):
        o["stop"] = options["stop"]
    if _send_extra_samplers():   # OpenRouter accepts these; strict OpenAI may not
        if options.get("top_k") is not None:
            o["top_k"] = options["top_k"]
        if options.get("min_p") is not None:
            o["min_p"] = options["min_p"]
        if options.get("repeat_penalty") is not None:
            o["repetition_penalty"] = options["repeat_penalty"]
    return o


_STREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=None)


# ---- Ollama backend ----------------------------------------------------------

def _ollama_headers():
    """Optional auth for reaching YOUR OWN model when it isn't on localhost —
    e.g. your Ollama exposed through a secured tunnel for a hosted site. Empty by
    default (a local Ollama needs nothing), so the plain-local path is unchanged.

        RP_OLLAMA_API_KEY   -> sent as `Authorization: Bearer <key>`
        RP_OLLAMA_HEADERS   -> extra `Name: Value` pairs (newline- or comma-
                               separated), e.g. Cloudflare Access service tokens
    """
    h = {}
    key = os.environ.get("RP_OLLAMA_API_KEY", "").strip()
    if key:
        h["Authorization"] = f"Bearer {key}"
    raw = os.environ.get("RP_OLLAMA_HEADERS", "").strip()
    if raw:
        for part in raw.replace("\n", ",").split(","):
            if ":" in part:
                name, _, val = part.partition(":")
                name, val = name.strip(), val.strip()
                if name and val:
                    h[name] = val
    return h or None


async def _ollama_stream(messages, options, model, base_url, keep_alive) -> AsyncIterator[dict]:
    payload = {"model": model, "messages": messages, "stream": True,
               "keep_alive": keep_alive, "options": options}
    async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
        async with client.stream("POST", f"{base_url}/api/chat", json=payload,
                                 headers=_ollama_headers()) as r:
            if r.status_code != 200:
                body = await r.aread()
                raise LLMError(f"Ollama returned {r.status_code}: {body.decode('utf-8', 'ignore')[:300]}")
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                tok = obj.get("message", {}).get("content")
                if tok:
                    yield {"token": tok}
                if obj.get("done"):
                    pt, et = obj.get("prompt_eval_count"), obj.get("eval_count")
                    _record(pt, et)
                    yield {"done": True, "prompt_tokens": pt, "eval_tokens": et}


async def _ollama_complete(messages, options, model, base_url, keep_alive) -> str:
    payload = {"model": model, "messages": messages, "stream": False,
               "keep_alive": keep_alive, "options": options}
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(f"{base_url}/api/chat", json=payload, headers=_ollama_headers())
        r.raise_for_status()
        j = r.json()
    _record(j.get("prompt_eval_count"), j.get("eval_count"))
    return j.get("message", {}).get("content", "") or ""


async def _ollama_embed(texts, model, base_url):
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(f"{base_url}/api/embed", json={"model": model, "input": texts},
                              headers=_ollama_headers())
        r.raise_for_status()
        embs = r.json().get("embeddings") or []
    out = [_normalize(e) for e in embs]
    return out + [None] * (len(texts) - len(out))


# ---- OpenAI-compatible backend ----------------------------------------------

async def _openai_stream(messages, options, model, keep_alive) -> AsyncIterator[dict]:
    _check_cap()
    body = {"model": model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True}, **_openai_options(options)}
    # A dropped stream may never report usage. Persist an estimate before the
    # first await so disconnects (including while sending a token downstream)
    # cannot skip the charge. UTF-8 size is a conservative prompt estimate
    # for arbitrary text, not an exact count for every provider's chat template.
    body.setdefault("max_tokens", DEFAULTS["num_predict"])
    prompt_allowance = len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
    completion_allowance = body["max_tokens"]
    month = _month_key()
    reserved = _record(prompt_allowance, completion_allowance, month=month)
    pt = et = None
    rejected = False
    try:
        async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
            async with client.stream("POST", f"{_openai_base()}/chat/completions",
                                     json=body, headers=_openai_headers()) as r:
                if r.status_code != 200:
                    # These validation, auth, credit, and rate-limit responses
                    # reject the request before generation. A timeout or upstream
                    # error is ambiguous, so leave its provisional charge intact.
                    rejected = r.status_code in (400, 401, 402, 403, 404, 422, 429)
                    b = await r.aread()
                    raise LLMError(f"Model API returned {r.status_code}: {b.decode('utf-8', 'ignore')[:300]}")
                async for line in r.aiter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = obj.get("usage")
                    if isinstance(usage, dict):
                        p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
                        if type(p) is int and type(c) is int and p >= 0 and c >= 0 and p + c > 0:
                            pt, et = p, c
                    choices = obj.get("choices") or []
                    if choices:
                        tok = (choices[0].get("delta") or {}).get("content")
                        if tok:
                            yield {"token": tok}
    finally:
        if rejected and reserved:
            _record(-prompt_allowance, -completion_allowance, month=month)
        elif pt is not None:
            # Settle in the month of the reservation, even across UTC rollover.
            _record(pt - (prompt_allowance if reserved else 0),
                    et - (completion_allowance if reserved else 0), month=month)
    yield {"done": True, "prompt_tokens": pt, "eval_tokens": et}


async def _openai_complete(messages, options, model) -> str:
    _check_cap()
    body = {"model": model, "messages": messages, "stream": False, **_openai_options(options)}
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(f"{_openai_base()}/chat/completions", json=body, headers=_openai_headers())
        r.raise_for_status()
        j = r.json()
    u = j.get("usage") or {}
    _record(u.get("prompt_tokens"), u.get("completion_tokens"))
    choices = j.get("choices") or [{}]
    return choices[0].get("message", {}).get("content", "") or ""


async def _openai_embed(texts, model):
    _check_cap()   # don't keep spending on embeddings once the monthly cap is hit
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(f"{_embed_base()}/embeddings",
                              json={"model": model, "input": texts}, headers=_openai_headers())
        r.raise_for_status()
        j = r.json()
    u = j.get("usage") or {}
    _record(u.get("total_tokens") or u.get("prompt_tokens"), 0)   # count embedding spend
    data = j.get("data") or []
    vecs = [d.get("embedding") for d in data]
    out = [_normalize(v) for v in vecs]
    return out + [None] * (len(texts) - len(out))


# ---- public API (dispatch) ---------------------------------------------------

def stream_chat(messages, options, model, base_url, keep_alive: str = "30m") -> AsyncIterator[dict]:
    """Stream a chat completion. Yields {"token": str} deltas and a final
    {"done": True, "prompt_tokens", "eval_tokens"}. Raises LLMError on failure."""
    if backend() == "openai":
        return _openai_stream(messages, options, model, keep_alive)
    return _ollama_stream(messages, options, model, base_url, keep_alive)


async def complete_chat(messages, options, model, base_url, keep_alive: str = "30m") -> str:
    """Non-streaming completion — returns the raw content (caller strips think)."""
    if backend() == "openai":
        return await _openai_complete(messages, options, model)
    return await _ollama_complete(messages, options, model, base_url, keep_alive)


async def embed(texts, model, base_url):
    """Return an L2-normalized vector per text (None on failure)."""
    if not texts:
        return []
    try:
        if embed_backend() == "openai":
            return await _openai_embed(texts, model)
        return await _ollama_embed(texts, model, base_url)
    except Exception:
        return [None] * len(texts)


async def list_models(base_url) -> dict:
    """{"ok", "models": [names], "backend", "error"?}."""
    try:
        if backend() == "openai":
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(f"{_openai_base()}/models", headers=_openai_headers())
                r.raise_for_status()
                data = r.json().get("data") or []
            return {"ok": True, "models": [m.get("id") for m in data if m.get("id")], "backend": "openai"}
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{base_url}/api/tags", headers=_ollama_headers())
            r.raise_for_status()
            data = r.json()
        return {"ok": True, "models": [m["name"] for m in data.get("models", [])], "backend": "ollama"}
    except Exception as e:
        return {"ok": False, "models": [], "error": str(e), "backend": backend()}
