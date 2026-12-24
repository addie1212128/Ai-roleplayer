"""Character check-ins: after a quiet stretch, a character you've been playing
with lately sends you one short message, in character, into your story.

Opt-in (Preferences › Check-ins, off by default). Every rule lives here, as
plain functions, so it can be tested without a model:

- Only single-character stories played since check-ins shipped (a story
  carries `last_turn_at` from its first chat turn on), not off the record, not
  paused, with a few of your own turns, last played within 30 days.
- Due after the quiet stretch you chose (a day, a few days, a week), plus up to
  three hours of jitter so messages don't land on the hour.
- Never during your quiet hours (on your own clock), never a second message in
  a story before you've replied to the first, and at most one a day overall.

app/main.py writes the message (`_write_checkin`) and runs the clock
(`_checkins_tick`, every ten minutes).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

AFTER_HOURS = {"day": 24, "days": 72, "week": 168}
MAX_QUIET_DAYS = 30          # a story untouched for longer is left alone
MIN_USER_TURNS = 3           # your own turns before a character reaches out
JITTER_MAX = 3 * 3600        # a due check-in lands up to 3 hours later
MORNING_SPREAD = 90          # minutes: spread the ones held overnight across the morning
RETRY_AFTER = 2 * 3600       # a failed try (the model asleep) waits this long
MAX_CHARS = 700
PREVIEW_CHARS = 120


# --- your clock ---------------------------------------------------------------

def tzinfo(prefs: dict):
    """Your timezone: the IANA name the browser reported, else its UTC offset."""
    name = str(prefs.get("tz") or "")
    if name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name)
        except Exception:      # unknown name, or no timezone data on this server
            pass
    try:
        off = int(prefs.get("tz_offset") or 0)
    except (TypeError, ValueError):
        off = 0
    return timezone(timedelta(minutes=max(-840, min(840, off))))


def local_dt(prefs: dict, ts: float) -> datetime:
    return datetime.fromtimestamp(float(ts), tzinfo(prefs))


def _minutes(hhmm) -> Optional[int]:
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(hhmm or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def in_quiet_hours(prefs: dict, ts: float) -> bool:
    """Inside your quiet hours (e.g. 22:00 to 08:00, across midnight)."""
    start, end = _minutes(prefs.get("quiet_start")), _minutes(prefs.get("quiet_end"))
    if start is None or end is None or start == end:
        return False
    d = local_dt(prefs, ts)
    now = d.hour * 60 + d.minute
    return start <= now < end if start < end else (now >= start or now < end)


def _hash(*parts) -> int:
    return int(hashlib.sha1(":".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def _morning_wait(s: dict, prefs: dict, ts: float) -> bool:
    """Just after quiet hours end, each story waits its own few minutes, so the
    ones held overnight don't all arrive at the stroke of the hour."""
    end = _minutes(prefs.get("quiet_end"))
    start = _minutes(prefs.get("quiet_start"))
    if end is None or start is None or start == end:
        return False
    d = local_dt(prefs, ts)
    since_end = (d.hour * 60 + d.minute - end) % (24 * 60)
    return since_end < _hash(s.get("id"), d.date().isoformat()) % MORNING_SPREAD


# --- which story, and when ------------------------------------------------------

def last_turn(s: dict) -> float:
    try:
        return float(s.get("last_turn_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def unanswered(s: dict) -> bool:
    """The story's last check-in hasn't been answered yet (no turn since)."""
    try:
        lc = float(s.get("last_checkin_at") or 0)
    except (TypeError, ValueError):
        lc = 0.0
    return bool(lc) and lc >= last_turn(s)


def due_at(s: dict, prefs: dict) -> float:
    hours = AFTER_HOURS.get(prefs.get("checkin_after"), AFTER_HOURS["day"])
    last = last_turn(s)
    return last + hours * 3600 + _hash(s.get("id"), int(last)) % JITTER_MAX


def _shape_problem(s: dict) -> str:
    """Rules about the story itself, whatever the clock says."""
    if s.get("member_ids"):
        return "group story"
    if not s.get("character_id"):
        return "no character"
    if s.get("off_record"):
        return "off the record"
    if s.get("checkins_off"):
        return "paused"
    return ""


def why_not(s: dict, prefs: dict, now: float) -> str:
    """Why this story gets no check-in right now ("" = it's due)."""
    problem = _shape_problem(s)
    if problem:
        return problem
    last = last_turn(s)
    if not last:
        return "not played since check-ins began"
    if int(s.get("user_turns") or 0) < MIN_USER_TURNS:
        return "too few turns"
    if unanswered(s):
        return "last check-in unanswered"
    if now - last > MAX_QUIET_DAYS * 86400:
        return "too long ago"
    if now < due_at(s, prefs):
        return "not yet"
    try:
        tried = float(s.get("checkin_try_at") or 0)
    except (TypeError, ValueError):
        tried = 0.0
    if now - tried < RETRY_AFTER:
        return "retrying later"
    return ""


def sent_today(summaries: list, prefs: dict, now: float) -> bool:
    today = local_dt(prefs, now).date()
    for s in summaries:
        lc = s.get("last_checkin_at")
        if lc and local_dt(prefs, lc).date() == today:
            return True
    return False


def pick(summaries: list, prefs: dict, now: float) -> Optional[dict]:
    """The one story to check in on now, or None: the most recently played of
    the stories that are due, outside quiet hours, if none went out today."""
    if not prefs.get("checkins") or in_quiet_hours(prefs, now) or sent_today(summaries, prefs, now):
        return None
    due = [s for s in summaries if not why_not(s, prefs, now) and not _morning_wait(s, prefs, now)]
    return max(due, key=last_turn) if due else None


def manual_pick(summaries: list) -> Optional[dict]:
    """"Try one now": the story you played most recently that can take a
    check-in at all (the clock rules don't apply when you ask)."""
    ok = [s for s in summaries if not _shape_problem(s) and int(s.get("user_turns") or 0) >= 1]
    return max(ok, key=lambda s: last_turn(s) or float(s.get("updated") or 0)) if ok else None


# --- the message ------------------------------------------------------------------

def elapsed_phrase(seconds: float) -> str:
    hours = max(0.0, float(seconds)) / 3600
    if hours < 20:
        return "A little while has passed"
    if hours < 36:
        return "A day has passed"
    days = round(hours / 24)
    if days < 6:
        return f"{days} days have passed"
    if days < 13:
        return "About a week has passed"
    return "A few weeks have passed"


def instruction(char_name: str, user_name: str, quiet_seconds: float) -> str:
    """The note that goes last in the prompt, after the whole story so far."""
    c, u = (char_name or "the character"), (user_name or "them")
    return (f"[Check-in: {elapsed_phrase(quiet_seconds)} since {u} and {c} last spoke. Write the short message "
            f"{c} sends to reach out to {u} now, in a way that fits your story's world (a note, a letter, a "
            f"message, a word passed along). 1 to 3 sentences in {c}'s own voice, picking up something real "
            f"from your story: a promise, an open question, a shared moment. Keep it warm and low-pressure: "
            f"no guilt, no pleading, no urgency, and never suggest {c} suffered or was waiting because {u} "
            f"was away. Keep it non-explicit. Write only {c}'s message: don't narrate {u}'s actions or start "
            f"a new scene.]")


def clean(text: str, char_name: str = "") -> str:
    """The model's reply made ready to post: no name label or echoed note,
    tidy spacing, cut at a sentence end if it ran long. "" = unusable."""
    t = (text or "").strip()
    if char_name:
        t = re.sub(rf"^\s*\**{re.escape(char_name)}\**\s*:\s*", "", t, flags=re.I)
    if t.startswith("[") and "check-in" in t[:40].lower():
        return ""                      # the model repeated the instruction
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if len(t) > MAX_CHARS:
        cut = max(t.rfind(p, 0, MAX_CHARS) for p in (". ", "! ", "? ", ".\"", "!\"", "?\"", ".*", "\n"))
        t = (t[:cut + 1] if cut > MAX_CHARS // 3 else t[:MAX_CHARS]).rstrip()
    return t if len(re.sub(r"\W", "", t)) >= 8 else ""


def preview(text: str, n: int = PREVIEW_CHARS) -> str:
    """One plain line for the Home card: no emphasis marks, cut at a word."""
    t = re.sub(r"\s+", " ", re.sub(r"[*_~`#>]+", "", text or "")).strip()
    if len(t) <= n:
        return t
    cut = t.rfind(" ", 0, n)
    return t[:cut if cut > n // 2 else n].rstrip(" ,;:") + "…"
