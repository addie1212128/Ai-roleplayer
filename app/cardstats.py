"""Community card stats: stars, downloads, plays and messages, kept day by day so the
Community page can rank what's popular this week as well as of all time.

Each card's numbers live in a small doc of their own (shared "card_stats"), not in
the card: a card carries its whole character and world, and rewriting that on every
chat message would be wasteful. A card published before stats existed gets its old
clone and favorite counts carried over the first time it's touched.

  stars     favorites, shown publicly as ⭐
  clones    downloads into someone's account
  plays     stories started from a downloaded copy (once per player per day)
  messages  messages sent in those stories
The card's own author doesn't count toward any of them.
"""
from __future__ import annotations

import re
import time
from typing import Optional

from . import storage

KIND = "card_stats"
FIELDS = ("stars", "clones", "plays", "messages")
WEIGHTS = {"stars": 3.0, "clones": 2.0, "plays": 2.0, "messages": 0.04}   # 25 messages ≈ 1 point
WEEK_DAYS = 7
KEEP_DAYS = 35            # day-by-day record kept per card (only the last week is ranked)
MAX_TAGS = 10


def _day(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() if ts is None else ts))


def clean_tags(value, cap: int = MAX_TAGS) -> list:
    """Short lowercase tags from a list or comma-separated text, deduplicated."""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,\n;]+", str(value or ""))
    out = []
    for x in items:
        t = re.sub(r"[^\w\s\-']", "", str(x or "")).strip().lstrip("#").lower()
        t = re.sub(r"\s+", " ", t)
        if t and len(t) <= 24 and t not in out:
            out.append(t)
    return out[:cap]


def card_tags(card: dict) -> list:
    """A card's tags: the ones it was published with, else its character's and world's."""
    if card.get("tags"):
        return clean_tags(card["tags"])
    payload = card.get("payload") or {}
    char, world, rule = payload.get("character") or {}, payload.get("world") or {}, payload.get("rule") or {}
    return clean_tags(list(clean_tags(char.get("tags"))) + list(clean_tags(world.get("tags")))
                      + list(clean_tags(rule.get("tags"))))


def get(cid: str, card: Optional[dict] = None) -> dict:
    """A card's stats doc, or a fresh one (seeded from the card's old counters). {} if
    there's no such card."""
    doc = storage.shared_get(KIND, cid) if storage.is_safe_id(cid) else None
    if doc:
        return doc
    card = card if card is not None else storage.shared_get("cards", cid)
    if not card:
        return {}
    return {"id": cid, "author_uid": card.get("author_uid"),
            "stars": int(card.get("favorites") or 0), "clones": int(card.get("clones") or 0),
            "plays": 0, "messages": 0, "players": {}, "days": {}}


def _bump(doc: dict, field: str, n: int = 1, ts: Optional[float] = None) -> None:
    doc[field] = max(0, int(doc.get(field) or 0) + n)
    days = doc.setdefault("days", {})
    key = _day(ts)
    if n < 0 and key not in days:          # taking back something from a day no longer kept
        return
    d = days.setdefault(key, {})
    d[field] = max(0, int(d.get(field) or 0) + n)
    if len(days) > KEEP_DAYS:
        for k in sorted(days)[:-KEEP_DAYS]:
            days.pop(k, None)


def _is_author(doc: dict, uid: Optional[str]) -> bool:
    return bool(uid) and uid == doc.get("author_uid")


def bump(cid: str, field: str, n: int = 1, uid: Optional[str] = None, ts: Optional[float] = None) -> bool:
    """Count one star / download / message for a card (not from its own author)."""
    doc = get(cid)
    if not doc or field not in FIELDS or _is_author(doc, uid):
        return False
    _bump(doc, field, n, ts)
    storage.shared_save(KIND, cid, doc)
    return True


def note_play(cid: str, uid: Optional[str]) -> bool:
    """A story started from this card: counted once per player per day."""
    doc = get(cid)
    if not doc or _is_author(doc, uid):
        return False
    players = doc.setdefault("players", {})
    who, today = uid or "local", _day()
    if players.get(who) == today:
        return False
    players[who] = today
    _bump(doc, "plays")
    storage.shared_save(KIND, cid, doc)
    return True


def delete(cid: str) -> None:
    if storage.is_safe_id(cid):
        storage.shared_delete(KIND, cid)


def week(doc: dict) -> dict:
    cutoff = _day(time.time() - (WEEK_DAYS - 1) * 86400)
    out = {f: 0 for f in FIELDS}
    for day, d in (doc.get("days") or {}).items():
        if day >= cutoff:
            for f in FIELDS:
                out[f] += int((d or {}).get(f) or 0)
    return out


def score(counts: dict) -> float:
    return round(sum(WEIGHTS[f] * int(counts.get(f) or 0) for f in FIELDS), 2)


def public(doc: dict) -> dict:
    """What the Community page shows: totals, this week, and both ranking scores."""
    total = {f: int(doc.get(f) or 0) for f in FIELDS}
    w = week(doc)
    return {**total, "players": len(doc.get("players") or {}), "week": w,
            "score_week": score(w), "score_all": score(total)}


def card_ids_for(characters) -> list:
    """The community cards these characters were downloaded from (deduplicated)."""
    out = []
    for c in characters or []:
        cid = (c or {}).get("from_card")
        if cid and storage.is_safe_id(cid) and cid not in out:
            out.append(cid)
    return out
