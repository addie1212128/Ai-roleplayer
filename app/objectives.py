"""Story objectives — the goals a scene is driving toward.

Memory tracks *facts* and the relationship system tracks *feelings*; this tracks
*direction*: a per-story list of objectives (quests / goals) with a status
(active / done / failed). Active ones are injected into the prompt so the model
steers the scene toward them, and — every few turns, only when there are active
objectives to watch — the model is asked which were just achieved or made
impossible, and their status flips on its own. The user owns creating and
editing objectives; auto-tracking never invents new ones, it only resolves the
ones that exist. Safe no-op if the model/network is down.
"""
from __future__ import annotations

import json
import re
import time
from typing import Optional

import httpx

from . import storage

OBJ_EVERY = 4            # reassess once this many new messages accumulate
OBJ_LOOKBACK = 20
OBJ_CAP = 40
MAX_OBJ_LEN = 240
STATUSES = ("active", "done", "failed")


def default_objective(text: str) -> dict:
    return {"id": storage.new_id(), "text": text[:MAX_OBJ_LEN].strip(),
            "status": "active", "created": time.time(), "updated": time.time()}


def find(objs: list[dict], oid: str) -> Optional[dict]:
    return next((o for o in objs if o.get("id") == oid), None)


def active(objs: list[dict]) -> list[dict]:
    return [o for o in (objs or []) if o.get("status", "active") == "active"]


OBJECTIVE_PROMPT = (
    "You are an objective tracker for a roleplay. Below are the story's ACTIVE "
    "objectives (numbered) and the recent exchange. Decide which objectives — if "
    "any — were just ACHIEVED, or made IMPOSSIBLE (failed), by what happened. Be "
    "strict: only count an objective that the scene clearly resolved, not one merely "
    "discussed or approached. Respond with ONLY a JSON object:\n"
    '{"completed": [<numbers achieved>], "failed": [<numbers made impossible>]}\n'
    "Use empty lists if nothing changed."
)


def _extract_json_object(text: str) -> Optional[dict]:
    if not text:
        return None
    i = text.find("{")
    if i == -1:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[i:])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _nums(val) -> list[int]:
    """Coerce a model's list (ints or digit-strings) into a list of ints."""
    out = []
    if isinstance(val, list):
        for x in val:
            try:
                out.append(int(x))
            except (TypeError, ValueError):
                continue
    return out


def _render_transcript(msgs: list[dict], char_name: str, user_name: str) -> str:
    lines = []
    for m in msgs:
        who = user_name if m.get("role") == "user" else (m.get("name") or char_name)
        content = (m.get("content") or "").strip()
        if content:
            lines.append(f"{who}: {content}")
    return "\n".join(lines)


async def assess(transcript: str, active_objs: list[dict], model: str, ollama_url: str) -> Optional[dict]:
    """Ask the model which active objectives completed/failed. Returns
    {'completed': [ids], 'failed': [ids]} or None on a hard failure."""
    if not transcript.strip() or not active_objs or not model:
        return None
    listing = "\n".join(f"{i + 1}. {o.get('text', '')}" for i, o in enumerate(active_objs))
    user = f"ACTIVE objectives:\n{listing}\n\nRecent exchange:\n{transcript}"
    payload = {
        "model": model, "stream": False, "keep_alive": "30m",
        "messages": [{"role": "system", "content": OBJECTIVE_PROMPT}, {"role": "user", "content": user}],
        "options": {"temperature": 0.0, "num_predict": 120, "num_ctx": 8192},
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(f"{ollama_url}/api/chat", json=payload)
            r.raise_for_status()
            out = r.json().get("message", {}).get("content", "")
    except Exception:
        return None
    out = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", out, flags=re.DOTALL | re.IGNORECASE)
    obj = _extract_json_object(out)
    if obj is None:
        return None

    def ids_for(nums):
        ids = []
        for n in nums:
            if 1 <= n <= len(active_objs):
                ids.append(active_objs[n - 1]["id"])
        return ids

    return {"completed": ids_for(_nums(obj.get("completed"))),
            "failed": ids_for(_nums(obj.get("failed")))}


async def auto_update(story: dict, character: Optional[dict], model: str,
                      ollama_url: str, user_name: str) -> Optional[list[dict]]:
    """Resolve any active objectives the latest exchange completed/failed.
    Advances story['obj_cursor'] and persists. Returns the list of objectives
    whose status changed (each with its new status), else None. No model call
    is made when there are no active objectives to watch."""
    objs = story.get("objectives") or []
    act = active(objs)
    if not act:
        return None
    msgs = [m for m in story.get("messages", []) if m.get("role") in ("user", "assistant")]
    cursor = int(story.get("obj_cursor") or 0)
    if len(msgs) - cursor < OBJ_EVERY:
        return None

    char_name = (character or {}).get("name") or story.get("character_name") or "the character"
    block = msgs[max(cursor, len(msgs) - OBJ_LOOKBACK):]
    transcript = _render_transcript(block, char_name, user_name)

    res = await assess(transcript, act, model, ollama_url)
    if res is None:
        return None  # hard failure: leave cursor so a later turn retries

    changed = []
    for oid in res.get("completed", []):
        o = find(objs, oid)
        if o and o.get("status") == "active":
            o["status"] = "done"; o["updated"] = time.time(); changed.append(o)
    for oid in res.get("failed", []):
        o = find(objs, oid)
        if o and o.get("status") == "active":
            o["status"] = "failed"; o["updated"] = time.time(); changed.append(o)

    story["obj_cursor"] = len(msgs)
    storage.save_story(story)
    return changed or []
