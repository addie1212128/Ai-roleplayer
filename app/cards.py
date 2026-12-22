"""Tavern / SillyTavern character-card import & export (V1, V2, V3).

Lets the bot read the de-facto community card standard so thousands of existing
characters (chub.ai / characterhub, etc.) can be imported for free. Cards embed
JSON either as a plain .json file or inside a PNG's tEXt chunk keyed 'chara'
(V2, base64) or 'ccv3' (V3, base64, preferred when present).

Everything here treats card content as UNTRUSTED DATA: we only JSON-parse it and
map text fields. We never execute anything. (Downloaded cards can still carry
prompt-injection text in their description — that's a behavioral surface, not a
code-exec one, and is surfaced to the user in the editor before use.)
"""
from __future__ import annotations

import base64
import binascii
import json
import struct
import zlib
from typing import Optional

PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_DECOMPRESS = 4_000_000   # hard cap on any single decompressed chunk
MAX_PNG_EXPANDED_BYTES = 2 * MAX_DECOMPRESS  # allow one full-size V2 and V3 chunk
MAX_PNG_CHUNKS = 16_384
MAX_CARD_BYTES = 32_000_000  # reject uploads larger than 32 MB outright


def _bounded_inflate(data: memoryview, limit: int) -> Optional[bytes]:
    """Return a complete zlib stream within the output cap, or None."""
    try:
        d = zlib.decompressobj()
        # max_length=0 means unlimited; the extra byte detects overflow.
        out = d.decompress(data, limit + 1)
        return out if len(out) <= limit and d.eof else None
    except zlib.error:
        return None


def _as_int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _str_list(v):
    """Coerce an untrusted keys value into a list of trimmed strings.
    A bare string becomes a one-element list (not split into characters)."""
    if isinstance(v, str):
        items = [v]
    elif isinstance(v, list):
        items = v
    else:
        return []
    return [str(x).strip() for x in items if str(x).strip()]


# ---------------------------------------------------------------------------
# PNG text-chunk extraction
# ---------------------------------------------------------------------------

def extract_png_card(data: bytes) -> Optional[dict]:
    """Pull the card JSON out of a PNG. Prefers V3 ('ccv3') over V2 ('chara')."""
    if not data.startswith(PNG_SIG) or len(data) > MAX_CARD_BYTES:
        return None

    found = {}
    remaining = MAX_PNG_EXPANDED_BYTES
    view = memoryview(data)
    i = len(PNG_SIG)
    for _ in range(MAX_PNG_CHUNKS):
        if i + 12 > len(data):
            break
        (length,) = struct.unpack_from(">I", data, i)
        ctype = data[i + 4:i + 8]
        start = i + 8
        end = start + length
        i = end + 4  # skip the CRC
        if i > len(data) or ctype == b"IEND":
            break
        if ctype not in (b"tEXt", b"zTXt", b"iTXt"):
            continue

        # Both card keywords are at most five bytes. Skip other metadata
        # without copying, decompressing or decoding its text.
        sep = data.find(b"\x00", start, min(start + 6, end))
        if sep < 0:
            continue
        key = data[start:sep].lower().decode("latin-1")
        if key not in ("chara", "ccv3"):
            continue

        start = sep + 1
        compressed = ctype == b"zTXt"
        if ctype == b"zTXt":
            if start >= end or data[start] != 0:
                continue
            start += 1  # compression method
        elif ctype == b"iTXt":
            if start + 2 > end or data[start] not in (0, 1):
                continue
            compressed = data[start] == 1
            if compressed and data[start + 1] != 0:
                continue
            # Skip the flag, method, language tag and translated keyword.
            language_end = data.find(b"\x00", start + 2, end)
            if language_end < 0:
                continue
            translated_end = data.find(b"\x00", language_end + 1, end)
            if translated_end < 0:
                continue
            start = translated_end + 1

        if compressed:
            raw = _bounded_inflate(view[start:end], min(remaining, MAX_DECOMPRESS))
            if raw is None:
                # A failed stream may already have produced output. Stop
                # rather than letting later chunks reuse its allowance.
                return None
            remaining -= len(raw)
        else:
            raw = data[start:end]
        encoding = "utf-8" if ctype == b"iTXt" else "latin-1"
        found[key] = raw.decode(encoding, "ignore")
    else:
        if i < len(data):
            return None

    for key in ("ccv3", "chara"):
        if key in found:
            try:
                decoded = base64.b64decode(found[key])
                return json.loads(decoded.decode("utf-8", "ignore"))
            except (binascii.Error, json.JSONDecodeError, ValueError):
                continue
    return None


# ---------------------------------------------------------------------------
# card <-> our character mapping
# ---------------------------------------------------------------------------

def _card_data(obj: dict) -> dict:
    """Unwrap the V2/V3 {spec, data:{...}} envelope, or accept a flat V1 card."""
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict) and \
            str(obj.get("spec", "")).startswith("chara_card"):
        return obj["data"]
    return obj  # flat V1


def character_from_card(obj: dict) -> dict:
    """Map a Tavern card (any version) onto our character dict."""
    d = _card_data(obj)
    greeting = d.get("first_mes") or d.get("greeting") or ""
    char = {
        "name": (d.get("name") or "Imported Character").strip(),
        "avatar": "🎭",
        "description": d.get("description", "") or "",
        "personality": d.get("personality", "") or "",
        "scenario": d.get("scenario", "") or "",
        "greeting": greeting,
        "example_dialogue": d.get("mes_example", "") or "",
        "system_prompt": d.get("system_prompt", "") or "",
        "post_history_instructions": d.get("post_history_instructions", "") or "",
        "alternate_greetings": d.get("alternate_greetings", []) or [],
        "tags": d.get("tags", []) or [],
        "creator_notes": d.get("creator_notes", "") or "",
        "pov": "",
    }
    # Embedded lorebook (character_book) is returned separately for the caller
    # to save as a lorebook and link.
    book = d.get("character_book")
    return {"character": char, "character_book": book}


def card_from_character(char: dict) -> dict:
    """Export our character as a chara_card_v2 envelope (widely compatible)."""
    return {
        "spec": "chara_card_v2",
        "spec_version": "2.0",
        "data": {
            "name": char.get("name", ""),
            "description": char.get("description", ""),
            "personality": char.get("personality", ""),
            "scenario": char.get("scenario", ""),
            "first_mes": char.get("greeting", ""),
            "mes_example": char.get("example_dialogue", ""),
            "system_prompt": char.get("system_prompt", ""),
            "post_history_instructions": char.get("post_history_instructions", ""),
            "alternate_greetings": char.get("alternate_greetings", []),
            "tags": char.get("tags", []),
            "creator": char.get("creator", ""),
            "character_version": char.get("character_version", ""),
            "creator_notes": char.get("creator_notes", ""),
            "extensions": {},
        },
    }


def lorebook_from_character_book(book: dict, name: str) -> Optional[dict]:
    """Convert a V2 character_book into our lorebook shape."""
    if not book or not isinstance(book, dict):
        return None
    entries_in = book.get("entries", [])
    # V2 entries can be a list or a dict keyed by index.
    if isinstance(entries_in, dict):
        entries_in = list(entries_in.values())
    entries = []
    for e in entries_in:
        if not isinstance(e, dict):
            continue
        entries.append({
            "keys": _str_list(e.get("keys") or e.get("key")),
            "keysecondary": _str_list(e.get("secondary_keys") or e.get("keysecondary")),
            "content": str(e.get("content") or ""),
            "constant": bool(e.get("constant", False)),
            "selective": bool(e.get("selective", False)),
            "selectiveLogic": "AND_ANY",
            "order": _as_int(e.get("insertion_order", e.get("order", 100)), 100),
            "position": "before" if (e.get("position") in (None, "before_char", 0, "before")) else "after",
            "depth": _as_int(e.get("depth", 4), 4),
            "matchWholeWords": True,
            "enabled": bool(e.get("enabled", True)),
        })
    return {
        "name": name or book.get("name") or "Imported Lorebook",
        "scanDepth": _as_int(book.get("scan_depth", 4), 4) or 4,
        "tokenBudget": _as_int(book.get("token_budget"), None),
        "entries": entries,
    }


def parse_card_bytes(data: bytes) -> dict:
    """Detect .json vs PNG and return the mapped character (+ optional book).

    Raises ValueError if no card can be found.
    """
    if len(data) > MAX_CARD_BYTES:
        raise ValueError("Card file is too large.")
    if data[:8] == PNG_SIG:
        obj = extract_png_card(data)
        if obj is None:
            raise ValueError("No character card found embedded in this PNG.")
        if not isinstance(obj, dict):
            raise ValueError("Embedded card is not a JSON object.")
        return character_from_card(obj)
    # Try JSON.
    try:
        obj = json.loads(data.decode("utf-8", "ignore"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Not a valid card file (expected PNG or JSON): {e}")
    if not isinstance(obj, dict):
        raise ValueError("Card JSON must be an object.")
    return character_from_card(obj)
