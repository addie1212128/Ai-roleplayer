"""Pre-made roleplay starters — curated, one-click scenarios shipped with the app.

A starter bundles a ready-made character, an optional world (a lorebook carrying
setting/rules/NPCs + keyword entries), and optional items. Starting one copies
those into the signed-in user's own data (reusing anything they already have of
the same name, so replaying a starter never piles up duplicates) and opens a
fresh story seeded with the character's greeting.

Starter definitions live as JSON in presets/starters/. They are shipped content,
not user data, so they are read-only here; everything a user starts becomes their
own editable copy.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from . import storage

STARTERS_DIR = Path(__file__).resolve().parent.parent / "presets" / "starters"

# Fields surfaced to the picker (the heavy character/world stay server-side until
# the user actually starts the scenario).
_CARD_KEYS = ("id", "title", "blurb", "genre", "emoji")


def _load_all() -> list[dict]:
    """Every valid starter definition, sorted by title. Bad files are skipped."""
    out: list[dict] = []
    if not STARTERS_DIR.exists():
        return out
    for f in sorted(STARTERS_DIR.glob("*.json")):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict):
            continue
        # id falls back to the filename stem; a character with a name is required.
        obj.setdefault("id", f.stem)
        char = obj.get("character")
        if not (isinstance(char, dict) and (char.get("name") or "").strip()):
            continue
        out.append(obj)
    out.sort(key=lambda s: (s.get("title") or s.get("id") or "").lower())
    return out


def list_starters() -> list[dict]:
    """Lightweight cards for the picker."""
    cards = []
    for s in _load_all():
        card = {k: s.get(k, "") for k in _CARD_KEYS}
        card["has_world"] = bool(s.get("world"))
        cards.append(card)
    return cards


def get_starter(sid: str) -> Optional[dict]:
    for s in _load_all():
        if s.get("id") == sid:
            return s
    return None


def _find_by_name(items: list[dict], name: str) -> Optional[dict]:
    nm = (name or "").strip().lower()
    if not nm:
        return None
    return next((x for x in items if (x.get("name") or "").strip().lower() == nm), None)


def instantiate(sid: str) -> Optional[dict]:
    """Copy a starter into the current scope and return a freshly created story.

    Reuses an existing character / world / item of the same name instead of
    duplicating it, but always creates a new story so replaying is clean.
    Returns None if the starter id is unknown.
    """
    starter = get_starter(sid)
    if not starter:
        return None

    world_label = ""
    lorebook_id = None

    # --- world (optional): a lorebook carrying setting/rules/NPCs + entries ----
    world = starter.get("world")
    if isinstance(world, dict) and (world.get("name") or "").strip():
        world_label = world["name"].strip()
        existing = _find_by_name(storage.list_lorebooks(), world_label)
        book = {
            "name": world_label,
            "setting": world.get("setting", "") or "",
            "rules": world.get("rules", "") or "",
            "npcs": world.get("npcs", "") or "",
            "entries": world.get("entries", []) or [],
        }
        if existing:
            book["id"] = existing["id"]
        lorebook_id = storage.save_lorebook(book)["id"]

    # --- character ------------------------------------------------------------
    src = starter["character"]
    char = dict(src)
    char.pop("id", None)   # let storage mint/reuse the id, never trust the file's
    if world_label:
        char["world"] = world_label
    if lorebook_id:
        char["lorebook_id"] = lorebook_id
    existing_char = _find_by_name(storage.list_characters(), char.get("name", ""))
    if existing_char:
        char["id"] = existing_char["id"]
    saved_char = storage.save_character(char)

    # --- player persona (optional) --------------------------------------------
    # A starter can ship a ready-made persona (who the player is). It's seeded as
    # the user's own editable persona and selected for this story; they can swap
    # or rewrite it any time.
    persona_id = None
    pers = starter.get("persona")
    if isinstance(pers, dict) and (pers.get("name") or "").strip():
        p = {k: v for k, v in pers.items() if k != "id"}
        p["name"] = pers["name"].strip()
        existing_p = _find_by_name(storage.list_personas(), p["name"])
        if existing_p:
            p["id"] = existing_p["id"]
        persona_id = storage.save_persona(p)["id"]

    # --- items (optional) -----------------------------------------------------
    for it in (starter.get("items") or []):
        if not isinstance(it, dict) or not (it.get("name") or "").strip():
            continue
        item = dict(it)
        item.pop("id", None)
        if world_label and not (item.get("world") or "").strip():
            item["world"] = world_label
        dup = next((x for x in storage.list_items()
                    if (x.get("name") or "").strip().lower() == item["name"].strip().lower()
                    and (x.get("world") or "") == (item.get("world") or "")), None)
        if dup:
            item["id"] = dup["id"]
        storage.save_item(item)

    # --- story (always fresh) -------------------------------------------------
    greeting = saved_char.get("greeting") or ""
    messages = []
    if greeting:
        messages.append({"role": "assistant", "content": greeting,
                         "swipes": [greeting], "swipe_id": 0})
    story = {
        "title": starter.get("title") or saved_char.get("name") or "New story",
        "character_id": saved_char["id"],
        "character_name": saved_char.get("name", ""),
        "messages": messages,
        "world": world_label,
        "summaries": [],
        "authors_note": {"text": "", "depth": 4, "role": "system"},
    }
    if persona_id:
        story["persona_id"] = persona_id
    return storage.save_story(story)
