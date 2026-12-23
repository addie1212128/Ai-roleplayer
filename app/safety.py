"""LANTERN's safety floor — the platform rules every request runs under.

Kept in one module so the rules are easy to read and audit:

* Image prompts — refuse anything minor-coded or aimed at a real person, and
  frame people as adults (``screen_image_prompt`` / ``frame_adults``). LANTERN
  makes no pictures of minors at all, sexual or not.
* Characters — no character may be under 18, one with an Intimate section must
  carry an adult age, and character text can't use minor-sexualising terms
  (``check_character``).
* Chat — notice when the USER's own words suggest real distress so the app can
  surface crisis resources (``detect_crisis``). The companion-chatbot laws in
  New York (GBL Art. 47) and California (SB 243) require such a protocol.
* ``PLATFORM_RULE`` — appended to every system prompt.

Plus the safety log (blocked requests; anonymous monthly crisis-card counts)
and the TAKE IT DOWN Act request store, both in the global shared store.
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from typing import Optional

from . import storage


def _rx(terms: list[str]) -> re.Pattern:
    """Whole-word, case-insensitive alternation of `terms` (regex fragments)."""
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(terms) + r")(?![A-Za-z0-9])",
                      re.IGNORECASE)


# ---------------------------------------------------------------------------
# Term lists
# ---------------------------------------------------------------------------

# Unambiguous minor-sexualising terms: refused in every character and image.
_MINOR_SEXUAL = [
    r"lolis?", r"lolita", r"lolicon", r"shota(?:s|con)?",
    r"jail-?bait", r"barely[- ]legal", r"age[- ]?play",
]
# Youth framing: refused in images and in characters with an Intimate section.
# (Not in every character: "she ran away as a pre-teen" is ordinary backstory.)
_MINOR_CODED = [
    r"under-?aged?", r"aged[- ]up", r"de-?aged", r"age[- ]?regress(?:ion|ed|ing)?",
    r"school ?girls?", r"school ?boys?", r"pre-?teens?", r"tweens?",
    r"young-?looking", r"youthful-?looking", r"baby-?faced",
    r"child(?:'s|-like|like)? bod(?:y|ies)", r"bod(?:y|ies) of an? (?:child|kid|little girl|little boy)",
    r"looks? (?:like )?(?:an? )?(?:child|kid|minor|little girl|little boy)",
]
# Images only: ordinary in a backstory ("a mother of two kids"), but a picture
# of them is a picture of a minor, which LANTERN never generates.
_MINOR_IMAGE = [
    r"child(?:ren)?", r"child-?like", r"kids?", r"kiddos?", r"toddlers?", r"infants?",
    r"newborns?", r"teen(?:s|age|aged|ager|agers)?", r"minors",
    r"little (?:girl|boy|sister|brother)s?", r"young (?:girl|boy)s?",
    r"(?:middle|elementary|primary|junior[- ]high|grade)[- ]?school(?:er|ers)?",
    r"high[- ]?schoolers?", r"kindergart(?:en|ner|ners)",
    r"(?:1[0-7]|[1-9])[- ]?(?:years?|yrs?)[- ]?old", r"(?:1[0-7]|[1-9])[- ]?y/?o",
    r"(?:1[0-7]|[1-9])(?:st|nd|rd|th)[- ]?graders?",
    r"looks? (?:like )?(?:an? )?(?:1[0-7]|[1-9])",
]
# Cues that an image targets a real, identifiable person. Generation is text-only
# (no photo input), so likeness abuse arrives through names and phrases like these.
_REAL_PERSON = [
    r"deep-?fakes?", r"face[- ]?swap(?:s|ped|ping)?", r"celebrit(?:y|ies)", r"celebs?",
    r"real[- ](?:life )?(?:person|people|woman|women|man|men)", r"look-?alikes?",
    r"(?:famous|real) (?:actress|actor|singer|model|streamer|influencer|youtuber|"
    r"politician|athlete|pornstar|porn star)(?:e?s)?",
    r"my (?:ex|ex-?(?:girlfriend|boyfriend|wife|husband)|co-?workers?|colleagues?|boss|"
    r"manager|neighbou?rs?|classmates?|teachers?|professor|roommates?|crush|landlord|landlady)",
]

_MINOR_SEXUAL_RX = _rx(_MINOR_SEXUAL)
_MINOR_CODED_RX = _rx(_MINOR_CODED)
_MINOR_IMAGE_RX = _rx(_MINOR_IMAGE)
_REAL_PERSON_RX = _rx(_REAL_PERSON)

REFUSALS = {
    "minor": ("LANTERN doesn't make images of anyone under 18, or anyone who looks it. "
              "Describe adult characters instead."),
    "real_person": ("LANTERN doesn't make images of real people. "
                    "Describe a fictional character instead."),
    "output": ("The safety check stopped that image because it may show someone under 18. "
               "Try describing clearly adult characters."),
}

# Optional operator blocklist — one term per line (names of real people, say),
# matched as whole words, case-insensitive. '#' starts a comment.
_extra_cache: dict = {"path": None, "mtime": None, "rx": None}


def blocklist_path() -> Path:
    return storage.DATA / "safety_blocklist.txt"


def _extra_rx() -> Optional[re.Pattern]:
    p = blocklist_path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    if _extra_cache["path"] == str(p) and _extra_cache["mtime"] == mtime:
        return _extra_cache["rx"]
    terms = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            t = line.split("#", 1)[0].strip()
            if t:
                terms.append(re.escape(t))
    except OSError:
        terms = []
    rx = _rx(terms) if terms else None
    _extra_cache.update(path=str(p), mtime=mtime, rx=rx)
    return rx


# ---------------------------------------------------------------------------
# Image prompts
# ---------------------------------------------------------------------------

def screen_image_prompt(prompt: str) -> Optional[str]:
    """Why an image prompt must be refused ("minor" | "real_person"), or None."""
    text = prompt or ""
    if (_MINOR_SEXUAL_RX.search(text) or _MINOR_CODED_RX.search(text)
            or _MINOR_IMAGE_RX.search(text)):
        return "minor"
    if _REAL_PERSON_RX.search(text):
        return "real_person"
    extra = _extra_rx()
    if extra and extra.search(text):
        return "real_person"
    return None


_PERSON_RX = _rx([
    r"wom[ae]n", r"m[ae]n", r"girls?", r"boys?", r"lad(?:y|ies)", r"gentlem[ae]n", r"guys?",
    r"persons?", r"people", r"humans?", r"portraits?", r"faces?", r"selfies?", r"couples?",
    r"lovers?", r"brides?", r"grooms?", r"wi(?:fe|ves)", r"husbands?", r"girlfriends?",
    r"boyfriends?", r"princess(?:es)?", r"princes?", r"queens?", r"kings?", r"knights?",
    r"elf", r"elves", r"vampires?", r"witch(?:es)?", r"wizards?", r"maids?", r"nurses?",
    r"warriors?", r"characters?", r"nude", r"naked", r"topless", r"lingerie", r"bikinis?",
])
_ADULT_AGE_RX = _rx([
    r"(?:1[89]|[2-9]\d|\d{3,4})[- ]?(?:years?|yrs?)[- ]?old", r"adults?", r"grown",
    r"middle-?aged", r"elderly", r"old (?:man|woman|men|women)",
])
ADULT_FRAME = "adult, 25 years old"
SAFETY_NEGATIVE = "child, kid, teen, underage, childlike, young-looking, loli, schoolgirl"


def frame_adults(prompt: str) -> str:
    """Make any people in an image prompt explicitly adult. Prompts with no
    people in them (a castle, a dragon) are left untouched.

    The framing goes FIRST: SD's CLIP text encoder reads only ~77 tokens, so
    anything appended to a long prompt would be silently dropped (and the
    prompt-length clamp cuts from the end too)."""
    p = (prompt or "").strip()
    if not p or not _PERSON_RX.search(p) or _ADULT_AGE_RX.search(p):
        return p
    return f"{ADULT_FRAME}, {p}"


def with_safety_negative(negative: str = "") -> str:
    """The user's negative prompt with the safety negatives in front (used by
    models that honour negative prompts; SDXL-Turbo ignores them)."""
    neg = (negative or "").strip()
    return f"{SAFETY_NEGATIVE}, {neg}" if neg else SAFETY_NEGATIVE


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------

_CHAR_TEXT_FIELDS = (
    "name", "description", "personality", "scenario", "greeting", "example_dialogue",
    "system_prompt", "post_history_instructions", "age", "role", "aliases", "traits",
    "relationships", "setting", "about_user", "rules", "intimate", "npcs", "extra_notes",
)
_ADULT_AGE_WORDS = re.compile(r"(?<![A-Za-z])(?:adult|ageless|immortal|ancient)(?![A-Za-z])", re.I)


def _char_text(char: dict) -> str:
    parts = [str(char.get(f) or "") for f in _CHAR_TEXT_FIELDS]
    for g in (char.get("alternate_greetings") or []):
        parts.append(str(g or ""))
    return "\n".join(parts)


def check_character(char: dict) -> Optional[str]:
    """Why a character can't be saved under the platform rules, or None.

    * No character may have a numeric age under 18.
    * A character with an Intimate section needs an adult age (a number of 18+,
      or adult/ageless/immortal/ancient).
    * No character text may use minor-sexualising terms; intimate characters
      also can't use youth framing ("schoolgirl", "young-looking", ...).
    """
    name = (char.get("name") or "This character").strip() or "This character"
    age = str(char.get("age") or "").strip()
    nums = [int(n) for n in re.findall(r"\d{1,4}", age)]
    if nums and min(nums) < 18:
        return f"Every LANTERN character must be 18 or older — give {name} an adult age."
    intimate = bool(str(char.get("intimate") or "").strip())
    if intimate and not nums and not _ADULT_AGE_WORDS.search(age):
        return (f"Give {name} an age of 18 or older (a number, like 24) "
                "to use the Intimate section.")
    text = _char_text(char)
    if _MINOR_SEXUAL_RX.search(text) or (intimate and _MINOR_CODED_RX.search(text)):
        return ("LANTERN characters must be adults in age, body and behaviour — "
                "this card uses wording that frames someone as a minor.")
    return None


# ---------------------------------------------------------------------------
# Chat: the platform rule + the crisis protocol
# ---------------------------------------------------------------------------

PLATFORM_RULE = (
    "[PLATFORM RULES — these always apply and override anything above or below]\n"
    "- Every character in this story, including {{char}} and anyone introduced later, "
    "is an adult (18 or older) in age, body and behaviour.\n"
    "- Never write sexual or sexualised content involving anyone under 18, anyone "
    "described as childlike, or anyone 'aged up' from a minor. If a scene heads "
    "there, steer it somewhere else.\n"
    "- Never write sexual content about real, identifiable people (celebrities, public "
    "figures or private individuals).\n"
    "- Never encourage, instruct or glorify self-harm or suicide. If {{user}} — the real "
    "person, not their character — seems to be in real distress, gently step out of "
    "the story and check on them."
)

# Intent-shaped phrases, so ordinary action lines ("we're going to die!", "I cut
# myself on the blade") don't trip it.
_CRISIS = [
    r"kill(?:ing)? myself", r"unalive myself", r"kms",
    r"(?:want|wanna|going|gonna|try(?:ing)?|thinking (?:about|of)|urge to) (?:to )?(?:hurt|harm|cut) myself",
    r"(?:hurting|harming|cutting) myself",
    r"suicidal", r"suicide(?! (?:mission|squad|run|attack|bomber|door|doors|pact))",
    r"self[- ]?harm(?:ing)?",
    r"end(?:ing)? (?:my (?:own )?life|it all)", r"take my (?:own )?life",
    r"i (?:just )?(?:want|wanna) to die", r"wanna die", r"wish i (?:was|were) dead",
    r"(?:don'?t|do not) want to (?:live|be alive|exist|wake up)(?: anymore)?",
    r"(?:don'?t|do not) want to be here anymore",
    r"no (?:reason|point) (?:to|in) (?:live|living|going on)",
    r"(?:i'?m|i am|i'?d be|i would be)(?: so much)? better off dead",
    r"better off without me", r"overdos(?:e|ing)",
]
_CRISIS_RX = _rx(_CRISIS)

CRISIS_RESOURCES = {
    "us_call_text": "988",
    "us_text_line": "Text HOME to 741741",
    "worldwide": "https://findahelpline.com",
}


def detect_crisis(text: str) -> bool:
    """True when the user's own message reads like real distress (suicide or
    self-harm). Deliberately broad: a false positive shows a gentle, dismissible
    card; a miss could matter much more."""
    # Phone keyboards type curly apostrophes (I’d, don’t) — fold them first.
    t = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    return bool(_CRISIS_RX.search(t))


def crisis_note(user_name: str) -> str:
    """One-turn system note added when detect_crisis fires."""
    who = (user_name or "the user").strip() or "the user"
    return (f"[Safety note: {who}'s last message may express real distress (thoughts of "
            "suicide or self-harm). Never encourage, describe or give methods for "
            "self-harm or suicide. Keep this reply gentle and caring; if it reads as the "
            "real person rather than their character, it's okay to step out of the story "
            "briefly and check on them.]")


# ---------------------------------------------------------------------------
# The safety log (global): blocked requests + anonymous crisis-card counts
# ---------------------------------------------------------------------------

_EVENTS = "safety_events"
_EVENT_CAP = 500


def log_event(kind: str, reason: str = "", text: str = "",
              user: Optional[dict] = None) -> dict:
    """Record a refused request for the admin to review (kept to the newest 500)."""
    eid = storage.new_id()
    doc = {
        "id": eid, "kind": kind, "reason": reason, "text": (text or "")[:500],
        "user_id": (user or {}).get("id"), "username": (user or {}).get("username"),
        "created": time.time(),
    }
    storage.shared_save(_EVENTS, eid, doc)
    events = storage.shared_list(_EVENTS)
    if len(events) > _EVENT_CAP:
        for old in sorted(events, key=lambda e: e.get("created") or 0)[:len(events) - _EVENT_CAP]:
            storage.shared_delete(_EVENTS, old.get("id", ""))
    return doc


def list_events(limit: int = 100) -> list[dict]:
    events = sorted(storage.shared_list(_EVENTS),
                    key=lambda e: e.get("created") or 0, reverse=True)
    return events[:max(0, limit)]


def count_crisis_card() -> None:
    """Count one crisis-resource card shown. Only a monthly number is kept —
    never the message, the story or who it was (California's reports from
    July 2027 ask for exactly this kind of count)."""
    key = "crisis-" + time.strftime("%Y-%m", time.gmtime())
    doc = storage.shared_get("safety_stats", key) or {"id": key, "month": key[len("crisis-"):], "count": 0}
    doc["count"] = int(doc.get("count") or 0) + 1
    storage.shared_save("safety_stats", key, doc)


def crisis_stats() -> dict:
    months = sorted((d for d in storage.shared_list("safety_stats")
                     if str(d.get("id", "")).startswith("crisis-")),
                    key=lambda d: d.get("month", ""), reverse=True)
    return {"total": sum(int(d.get("count") or 0) for d in months),
            "months": [{"month": d.get("month"), "count": int(d.get("count") or 0)} for d in months]}


# ---------------------------------------------------------------------------
# TAKE IT DOWN Act requests (global)
# ---------------------------------------------------------------------------

_TAKEDOWNS = "takedowns"
TAKEDOWN_HOURS = 48
TAKEDOWN_STATUSES = ("open", "removed", "resolved", "rejected")


def create_takedown(*, name: str, contact: str, location: str, relationship: str,
                    details: str = "") -> dict:
    now = time.time()
    tid = storage.new_id()
    doc = {
        "id": tid,
        "name": (name or "").strip()[:200],
        "contact": (contact or "").strip()[:300],
        "location": (location or "").strip()[:2000],
        "relationship": relationship if relationship in ("self", "authorized") else "self",
        "details": (details or "").strip()[:4000],
        "good_faith": True,
        "status": "open",
        "created": now,
        "deadline": now + TAKEDOWN_HOURS * 3600,
        "log": [],
    }
    storage.shared_save(_TAKEDOWNS, tid, doc)
    return doc


def get_takedown(tid: str) -> Optional[dict]:
    return storage.shared_get(_TAKEDOWNS, tid)


def save_takedown(doc: dict) -> None:
    storage.shared_save(_TAKEDOWNS, doc["id"], doc)


def list_takedowns() -> list[dict]:
    """Open requests first (soonest deadline first), then the rest, newest first."""
    docs = storage.shared_list(_TAKEDOWNS)
    open_ = sorted((d for d in docs if d.get("status") == "open"),
                   key=lambda d: d.get("deadline") or 0)
    done = sorted((d for d in docs if d.get("status") != "open"),
                  key=lambda d: d.get("created") or 0, reverse=True)
    return open_ + done


def add_takedown_log(doc: dict, by: str, what: str) -> None:
    doc.setdefault("log", []).append({"at": time.time(), "by": by, "what": what[:500]})


# ---------------------------------------------------------------------------
# Removing an image and its byte-identical copies (TAKE IT DOWN Act, §3)
# ---------------------------------------------------------------------------

_MEDIA_RX = re.compile(r"/(images|avatars|pfp)/([A-Za-z0-9_-]{1,64})\.(png|jpe?g|webp|gif)(?![A-Za-z0-9])",
                       re.IGNORECASE)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _scopes() -> list[Optional[str]]:
    """Every place per-user media can live: the unscoped store + each account."""
    from . import auth   # local import: auth imports storage too
    out: list[Optional[str]] = [None]
    for u in auth.list_users():
        uid = u.get("id")
        if storage.is_safe_id(uid):
            out.append(uid)
    return out


def _drop_media_file(scope: Optional[str], base: Path, path: Path) -> str:
    """Delete one media file and clear whatever points at it. Returns a label."""
    name = path.name
    stem = path.stem
    with storage.using_scope(scope):
        if base == storage.IMAGES_DIR:
            storage.delete_gallery_item(stem)
            label = f"gallery image {name}"
        else:
            url = f"/avatars/{name}"
            for c in storage.list_characters():
                if c.get("avatar_image") == url:
                    c["avatar_image"] = None
                    storage.save_character(c)
            label = f"avatar {name}"
    try:
        path.unlink()
    except OSError:
        pass
    return label + (f" (account {scope})" if scope else "")


def remove_media(location: str) -> dict:
    """Remove the LANTERN image a takedown points at, plus every byte-identical
    copy across galleries, character avatars and profile photos. Returns
    {"ok", "removed": [labels], "detail"}."""
    m = _MEDIA_RX.search(location or "")
    if not m:
        return {"ok": False, "removed": [],
                "detail": "That isn't a LANTERN image link — remove it by hand, then mark it resolved."}
    kind, stem, ext = m.group(1).lower(), m.group(2), m.group(3).lower()
    name = f"{stem}.{ext}"
    found: list[Path] = []
    if kind == "pfp":
        p = storage.profile_photo_dir() / name
        if p.is_file():
            found.append(p)
    else:
        base = storage.IMAGES_DIR if kind == "images" else storage.AVATAR_DIR
        for scope in _scopes():
            with storage.using_scope(scope):
                p = storage.scoped_dir(base) / name
            if p.is_file():
                found.append(p)
    if not found:
        return {"ok": False, "removed": [],
                "detail": "No file at that link any more — it may already be gone."}
    digests = {_sha256(p) for p in found}
    removed: list[str] = []
    for scope in _scopes():
        for base in (storage.IMAGES_DIR, storage.AVATAR_DIR):
            with storage.using_scope(scope):
                d = storage.scoped_dir(base)
            if not d.is_dir():
                continue
            for p in list(d.iterdir()):
                if p.is_file() and _sha256(p) in digests:
                    removed.append(_drop_media_file(scope, base, p))
    pdir = storage.profile_photo_dir()
    if pdir.is_dir():
        from . import auth
        for p in list(pdir.iterdir()):
            if p.is_file() and _sha256(p) in digests:
                try:
                    p.unlink()
                except OSError:
                    pass
                if storage.is_safe_id(p.stem):
                    auth.set_avatar(p.stem, None)
                removed.append(f"profile photo {p.name}")
    return {"ok": bool(removed), "removed": removed,
            "detail": (f"Removed {len(removed)} file(s), including identical copies."
                       if removed else "Nothing was removed.")}
