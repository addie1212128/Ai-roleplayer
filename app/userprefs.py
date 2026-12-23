"""Per-account preferences that shape every story.

Content & limits:
  • intensity — how far intimate scenes go: fade / suggestive / explicit. Always
    capped by the account's approval: an account the admin hasn't approved stays
    non-explicit whatever it picks.
  • lines / veils / ask-first — the tabletop safety kit, sent to the AI every
    turn on top of any story's own (a story can add more, never remove these).
  • pacing — how fast relationships move: slow burn / natural / fast.

Discretion:
  • blur_nsfw — 18+ art (community cards marked 18+) blurred until tapped.
  • discreet_title — a neutral browser-tab title.
  • privacy_cover — the screen blanks when you switch away, plus a panic key.

One small document per account (SQLite collection "user_prefs", the signed-in
user's scope; the flat store in single-user mode). Every field has a default, so
an account that never opened Preferences behaves sensibly.
"""
from __future__ import annotations

import re

from . import storage

INTENSITIES = ("fade", "suggestive", "explicit")
PACINGS = ("slow", "natural", "fast")
LIST_KEYS = ("lines", "veils", "ask_first")
LIST_MAX_ITEMS = 30
ITEM_MAX_CHARS = 120
BOOL_KEYS = ("blur_nsfw", "discreet_title", "privacy_cover", "auto_art")

DEFAULTS = {
    "intensity": "explicit",    # the ceiling the user chooses; approval caps it further
    "pacing": "natural",
    "lines": [],
    "veils": [],
    "ask_first": [],
    "blur_nsfw": True,          # on for new accounts (spec)
    "discreet_title": False,
    "privacy_cover": False,
    "auto_art": True,           # paint a portrait for each new character, a cover for each new story
}


def clean_list(raw) -> list[str]:
    """A list of short limits from a list or 'one per line' / ';'-separated text:
    trimmed, bullet marks dropped, de-duplicated (case-insensitive), capped."""
    parts = raw if isinstance(raw, (list, tuple)) else re.split(r"[\n;]+", str(raw or ""))
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        t = str(p or "").strip().strip("-•*").strip()[:ITEM_MAX_CHARS].strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
        if len(out) >= LIST_MAX_ITEMS:
            break
    return out


def _normalize(doc: dict) -> dict:
    out = dict(DEFAULTS)
    if doc.get("intensity") in INTENSITIES:
        out["intensity"] = doc["intensity"]
    if doc.get("pacing") in PACINGS:
        out["pacing"] = doc["pacing"]
    for k in LIST_KEYS:
        if k in doc:
            out[k] = clean_list(doc.get(k))
    for k in BOOL_KEYS:
        if k in doc:
            out[k] = bool(doc.get(k))
    return out


def get() -> dict:
    """The signed-in account's preferences, with defaults filled in."""
    return _normalize(storage.get_user_prefs() or {})


def update(patch: dict) -> dict:
    """Validate and merge a partial update. Raises ValueError on a bad value."""
    cur = get()
    for k, v in (patch or {}).items():
        if k == "intensity":
            if v not in INTENSITIES:
                raise ValueError("Intensity must be fade, suggestive or explicit.")
            cur[k] = v
        elif k == "pacing":
            if v not in PACINGS:
                raise ValueError("Pacing must be slow, natural or fast.")
            cur[k] = v
        elif k in LIST_KEYS:
            cur[k] = clean_list(v)
        elif k in BOOL_KEYS:
            cur[k] = bool(v)
        # unknown keys are ignored (forward-compatible clients)
    storage.save_user_prefs(cur)
    return cur


def effective_intensity(chosen, content_allowed: bool, held: bool = False) -> str:
    """What actually applies: the chosen level, capped at 'suggestive' for an
    account that isn't approved for intimate content, and 'nonsexual' (not a
    choice anyone can pick) while the account is held for saying it's under 18."""
    if held:
        return "nonsexual"
    level = chosen if chosen in INTENSITIES else DEFAULTS["intensity"]
    if not content_allowed and level == "explicit":
        return "suggestive"
    return level
