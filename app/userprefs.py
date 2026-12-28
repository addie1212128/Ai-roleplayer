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

from . import languages, storage

INTENSITIES = ("fade", "suggestive", "explicit")
PACINGS = ("slow", "natural", "fast")
LIST_KEYS = ("lines", "veils", "ask_first")
LIST_MAX_ITEMS = 30
ITEM_MAX_CHARS = 120
BOOL_KEYS = ("blur_nsfw", "discreet_title", "privacy_cover", "auto_art", "checkins", "push_preview")
CHECKIN_AFTERS = ("day", "days", "week")        # see app/checkins.py AFTER_HOURS
_HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_TZ_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+){0,2}")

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
    # Check-ins (app/checkins.py): opt-in messages from characters after a quiet stretch.
    "checkins": False,
    "checkin_after": "day",     # day / days / week
    "quiet_start": "22:00",     # no check-ins from…
    "quiet_end": "08:00",       # …until (your own clock)
    "tz": "",                   # your timezone, as the browser reports it
    "tz_offset": 0,             # minutes east of UTC (used when the name isn't known here)
    "push_preview": False,      # phone notifications show the message itself (off: just who)
    # Languages (app/languages.py): "" = automatic.
    "reply_language": "",       # characters reply in this ("": the language you write in)
    "ui_language": "",          # the menus ("": this device's language, when there's a translation)
}


def _tz_name(v) -> str:
    v = str(v or "").strip()
    return v if len(v) <= 64 and _TZ_NAME.fullmatch(v) else ""


def _tz_offset(v) -> int:
    try:
        return max(-840, min(840, int(v)))
    except (TypeError, ValueError):
        return 0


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
    if doc.get("checkin_after") in CHECKIN_AFTERS:
        out["checkin_after"] = doc["checkin_after"]
    for k in ("quiet_start", "quiet_end"):
        if _HHMM.fullmatch(str(doc.get(k) or "")):
            out[k] = doc[k]
    if "tz" in doc:
        out["tz"] = _tz_name(doc.get("tz"))
    if "tz_offset" in doc:
        out["tz_offset"] = _tz_offset(doc.get("tz_offset"))
    for k in ("reply_language", "ui_language"):
        if k in doc:
            out[k] = languages.clean(doc.get(k))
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
        elif k == "checkin_after":
            if v not in CHECKIN_AFTERS:
                raise ValueError("Check-ins come after a day, a few days or a week.")
            cur[k] = v
        elif k in ("quiet_start", "quiet_end"):
            if not _HHMM.fullmatch(str(v or "")):
                raise ValueError("Quiet hours look like 22:00.")
            cur[k] = v
        elif k == "tz":
            cur[k] = _tz_name(v)        # an odd value just falls back to the offset
        elif k == "tz_offset":
            cur[k] = _tz_offset(v)
        elif k in ("reply_language", "ui_language"):
            if v and not languages.clean(v):
                raise ValueError("That language isn't available yet.")
            cur[k] = languages.clean(v)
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
