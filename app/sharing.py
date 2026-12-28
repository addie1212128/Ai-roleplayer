"""Community sharing center — publish a character as a shareable "card" and clone
one back into your own account.

A published card bundles a character, its linked world (lorebook: setting/rules/
NPCs + entries), and any items scoped to that world. Cards live in the GLOBAL
shared store (data/_shared/cards) so every user can browse them; cloning copies
the bundle into the cloning user's own per-user scope, reusing anything of the
same name so it never piles up duplicates.

Everything shared is treated as untrusted user content. We copy only plain text
fields — never ids, media paths, play history (memories), or cross-user
references (relationship links) that wouldn't resolve for someone else.
"""
from __future__ import annotations

from typing import Optional

from . import storage

# Character fields that must NOT travel in a shared card: identifiers, per-user
# media, play history, and references that only make sense in the author's scope.
_CHAR_DROP = {"id", "created", "updated", "lorebook_id", "avatar_image",
              "pinned", "memories", "links", "world", "from_card"}


def _find_by_name(items: list[dict], name: str) -> Optional[dict]:
    nm = (name or "").strip().lower()
    if not nm:
        return None
    return next((x for x in items if (x.get("name") or "").strip().lower() == nm), None)


def build_payload(character_id: str) -> Optional[dict]:
    """Bundle one of the current user's characters (+ its world + items) into a
    portable card payload. Returns None if the character doesn't exist."""
    ch = storage.get_character(character_id)
    if not ch:
        return None
    char = {k: v for k, v in ch.items() if k not in _CHAR_DROP}

    world = None
    lb = storage.get_lorebook(ch["lorebook_id"]) if ch.get("lorebook_id") else None
    if lb:
        world = {
            "name": lb.get("name", "") or "",
            "setting": lb.get("setting", "") or "",
            "rules": lb.get("rules", "") or "",
            "npcs": lb.get("npcs", "") or "",
            "entries": lb.get("entries", []) or [],
            "tags": list(lb.get("tags") or []),
        }

    world_label = (ch.get("world") or (world or {}).get("name") or "").strip()
    items = []
    if world_label:
        for it in storage.list_items():
            if (it.get("world") or "").strip() == world_label:
                items.append({k: v for k, v in it.items()
                              if k not in ("id", "created", "updated")})

    return {"character": char, "world": world, "items": items}


def clone_payload(payload: dict, from_card: Optional[str] = None) -> Optional[dict]:
    """Create a character (+ world + items) from a card payload into the CURRENT
    storage scope, reusing same-named docs. Returns the created character, or None
    if the payload has no usable character. `from_card` marks the copy with the card
    it came from, so plays and messages can be counted back to that card."""
    if not isinstance(payload, dict):
        return None
    src = payload.get("character")
    if not (isinstance(src, dict) and (src.get("name") or "").strip()):
        return None

    world_label = ""
    lorebook_id = None
    world = payload.get("world")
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
        if isinstance(world.get("tags"), list) and world["tags"]:
            book["tags"] = [str(t)[:24] for t in world["tags"][:10]]
        if existing:
            book["id"] = existing["id"]
        lorebook_id = storage.save_lorebook(book)["id"]

    char = {k: v for k, v in src.items() if k not in _CHAR_DROP}
    if from_card:
        char["from_card"] = from_card
    if world_label:
        char["world"] = world_label
    if lorebook_id:
        char["lorebook_id"] = lorebook_id
    existing_char = _find_by_name(storage.list_characters(), char.get("name", ""))
    if existing_char:
        char["id"] = existing_char["id"]
    saved = storage.save_character(char)

    for it in (payload.get("items") or []):
        if not isinstance(it, dict) or not (it.get("name") or "").strip():
            continue
        item = {k: v for k, v in it.items() if k not in ("id", "created", "updated")}
        if world_label and not (item.get("world") or "").strip():
            item["world"] = world_label
        dup = next((x for x in storage.list_items()
                    if (x.get("name") or "").strip().lower() == item["name"].strip().lower()
                    and (x.get("world") or "") == (item.get("world") or "")), None)
        if dup:
            item["id"] = dup["id"]
        storage.save_item(item)

    return saved
