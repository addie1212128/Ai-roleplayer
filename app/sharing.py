"""Community sharing center — publish a character, a world or a rule card as a
shareable "card" and clone one back into your own account.

A character card bundles a character, its linked world (lorebook: setting/rules/
NPCs + entries), and the items and places scoped to that world. A world card is a
world with its items and places; a rule card is one card for the rule deck (see
rulecards.py). Cards live in the GLOBAL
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


# Never copied out of anyone's account: ids, stamps, card marks, links to their own
# docs, and media paths (portraits, covers, pictures) that only resolve for them.
_DOC_DROP = {"id", "created", "updated", "from_card", "lorebook_id", "image", "images"}


def _portable(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in _DOC_DROP and not str(k).endswith("_image")}


def _world_doc(lb: dict) -> dict:
    """The shareable part of a world (lorebook)."""
    out = {
        "name": lb.get("name", "") or "",
        "setting": lb.get("setting", "") or "",
        "rules": lb.get("rules", "") or "",
        "npcs": lb.get("npcs", "") or "",
        "entries": lb.get("entries", []) or [],
        "tags": list(lb.get("tags") or []),
    }
    if (lb.get("description") or "").strip():
        out["description"] = lb["description"]
    return out


def _in_world(docs: list[dict], world_label: str) -> list[dict]:
    """Items or places scoped to this world, ready to share."""
    return [_portable(d) for d in docs if world_label and (d.get("world") or "").strip() == world_label]


def _unique_name(name: str, taken) -> str:
    """`name`, or "name (2)", "name (3)" … when one of yours already has it."""
    taken = {str(t or "").strip().lower() for t in taken}
    if name.strip().lower() not in taken:
        return name
    n = 2
    while f"{name} ({n})".lower() in taken:
        n += 1
    return f"{name} ({n})"


def _save_in_world(docs, world_label: str, lister, saver) -> int:
    """Items or places from a card into the current scope, inside `world_label`. One of
    yours with the same name in that world is updated, never doubled."""
    have, n = lister(), 0
    for d in docs or []:
        if not isinstance(d, dict) or not (d.get("name") or "").strip():
            continue
        doc = _portable(d)
        if world_label:
            doc["world"] = world_label
        dup = next((x for x in have if (x.get("name") or "").strip().lower() == doc["name"].strip().lower()
                    and (x.get("world") or "") == (doc.get("world") or "")), None)
        if dup:
            doc["id"] = dup["id"]
        saver(doc)
        n += 1
    return n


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
        world = _world_doc(lb)

    world_label = (ch.get("world") or (world or {}).get("name") or "").strip()
    items = []
    if world_label:
        for it in storage.list_items():
            if (it.get("world") or "").strip() == world_label:
                items.append({k: v for k, v in it.items()
                              if k not in ("id", "created", "updated")})

    return {"character": char, "world": world, "items": items,
            "locations": _in_world(storage.list_locations(), world_label)}


def build_world_payload(lorebook_id: str) -> Optional[dict]:
    """One of the current user's worlds, with the items and places in it, as a world
    card payload. None if there's no such world."""
    lb = storage.get_lorebook(lorebook_id) if lorebook_id and storage.is_safe_id(lorebook_id) else None
    if not lb or not (lb.get("name") or "").strip():
        return None
    label = lb["name"].strip()
    return {"world": _world_doc(lb), "items": _in_world(storage.list_items(), label),
            "locations": _in_world(storage.list_locations(), label)}


def build_rule_payload(card: dict) -> dict:
    """One of the current user's rule cards as a rule card payload."""
    return {"rule": {"name": card.get("name") or "", "icon": card.get("icon") or "",
                     "text": card.get("text") or "", "tags": list(card.get("tags") or [])}}


def clone_world(payload: dict, from_card: Optional[str] = None) -> Optional[dict]:
    """A world card's world (+ items + places) into the CURRENT scope. Downloading the
    same card again updates your copy; a world of yours that just shares the name is
    never touched (the copy becomes "Name (2)"). Returns the world, or None."""
    world = (payload or {}).get("world") if isinstance(payload, dict) else None
    if not (isinstance(world, dict) and (world.get("name") or "").strip()):
        return None
    from . import cardstats
    books = storage.list_lorebooks()
    mine = next((b for b in books if from_card and b.get("from_card") == from_card), None)
    name = " ".join(str(world["name"]).split())[:100]
    label = mine["name"] if mine else _unique_name(name, [b.get("name") for b in books])
    book = {**(mine or {}), **_world_doc({**world, "tags": cardstats.clean_tags(world.get("tags"))}),
            "name": label}
    if from_card:
        book["from_card"] = from_card
    saved = storage.save_lorebook(book)
    _save_in_world(payload.get("items"), label, storage.list_items, storage.save_item)
    _save_in_world(payload.get("locations"), label, storage.list_locations, storage.save_location)
    return saved


def clone_rule(payload: dict, from_card: Optional[str] = None, nsfw: bool = False) -> Optional[dict]:
    """A rule card into the current player's deck. Downloading the same card again
    updates your copy; one of yours that just shares the name gets "Name (2)"."""
    from . import rulecards
    src = (payload or {}).get("rule") if isinstance(payload, dict) else None
    card = rulecards.clean({**(src if isinstance(src, dict) else {}), "nsfw": nsfw})
    if not card["name"] or not card["text"]:
        return None
    have = storage.list_rulecards()
    mine = next((c for c in have if from_card and c.get("from_card") == from_card), None)
    if mine:
        card = {**mine, **card, "name": mine.get("name") or card["name"]}
    else:
        card["name"] = _unique_name(card["name"], [c.get("name") for c in have])
    if from_card:
        card["from_card"] = from_card
    return storage.save_rulecard(card)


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
    _save_in_world(payload.get("locations"), world_label, storage.list_locations, storage.save_location)

    return saved
