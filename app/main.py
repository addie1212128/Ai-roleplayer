"""AI Roleplayer — a local roleplay/story bot that runs entirely on your machine.

The AI "brain" is a model served locally by Ollama (http://localhost:11434).
This FastAPI app serves the web UI, assembles the prompt SERVER-SIDE (character
card + persona + lorebook + summaries + budgeted history + depth injections),
streams the reply from Ollama, and OWNS story persistence (atomic, per-story
locked) so client and server never clobber each other.

Nothing is sent anywhere except your own local Ollama instance.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import copy
import faulthandler
import hashlib
import html as _html
import io
import json
import os
import re
import signal
import time
import wave
import zipfile
from collections import Counter
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from . import auth, cardstats, cards, chapters, checkins, context, creator, houseart, images, importers, languages, llm, mailer, memory, objectives, pitches, rag, recall, relationship, rulecards, safety, sharing, social, starters, storage, tts, userprefs, vault, webpush, worldvault
from .samplers import DEFAULTS, build_options, pick_sampler_fields, preset_for

# If the server ever freezes, `kill -USR1 <pid>` writes every thread's stack to the
# log (the journal on a VPS), showing where it is stuck. deploy/lantern-health.sh
# does this before it restarts an app that stopped answering. Crashes dump too.
try:
    faulthandler.enable()
    if hasattr(signal, "SIGUSR1"):
        faulthandler.register(signal.SIGUSR1, all_threads=True)
except (AttributeError, OSError, RuntimeError, ValueError):   # no usable stderr (e.g. pythonw)
    pass

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
# When set (run.py sets it automatically if bound beyond loopback), every /api/
# request must carry this token — so a non-loopback bind can't expose all data.
API_TOKEN = os.environ.get("RP_TOKEN", "").strip()
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

# Chapter export (Obsidian-friendly markdown). Output dir defaults to
# data/chapters/ but RP_CHAPTERS_DIR can point it straight at a vault.
AUTO_CHAPTERS = os.environ.get("RP_AUTO_CHAPTERS", "").strip().lower() in ("1", "true", "yes", "on")
try:
    CHAPTERS_HOUR = int(os.environ.get("RP_CHAPTERS_HOUR", "8"))
except ValueError:
    CHAPTERS_HOUR = 8


def _chapters_dir() -> Path:
    env = os.environ.get("RP_CHAPTERS_DIR", "").strip()
    return Path(env) if env else (storage.DATA / "chapters")


# Obsidian vault read as shared "world memory". Dormant until RP_VAULT_DIR is set.
def _vault_dir() -> Optional[Path]:
    env = os.environ.get("RP_VAULT_DIR", "").strip()
    return Path(env) if env else None


def _is_operator() -> bool:
    """Whoever runs this LANTERN: everyone in single-user mode, the admin in accounts
    mode. They get the technical details; testers get plain words (and never the
    model server's private address)."""
    if not auth.accounts_enabled():
        return True
    u = _current_user()
    return bool(u and u.get("role") == "admin")


def _pod_error(what: str, e) -> str:
    """A pod service (the voice or image server) failed: what went wrong for the
    operator, plain words for everyone else (never the pod's private address)."""
    if not _is_operator():
        return f"The {what} isn't answering right now. Try again in a little while."
    if isinstance(e, images.ServiceError):     # it answered: pass on its own reason
        return f"The {what} ran into a problem: {e.detail}"
    return f"The {what} didn't respond ({e})."


def _backend_error(e) -> str:
    """A generation-failure message for whichever backend is live: what to fix for
    the operator, plain words for everyone else."""
    if not _is_operator():
        return "The storyteller is offline right now. Try again in a little while."
    if llm.backend() == "openai":
        return ("The model backend didn't respond — check RP_OPENAI_BASE_URL / "
                f"RP_OPENAI_API_KEY (or your monthly token cap). ({e})")
    return f"Could not reach Ollama at {OLLAMA_URL}. Is it running? ({e})"

app = FastAPI(title="AI Roleplayer")
storage.seed_presets()


# Endpoints reachable without a session (they establish or report one). Everything
# else under /api/ requires a logged-in user when accounts mode is on.
_OPEN_API = {"/api/me", "/api/signup", "/api/login", "/api/logout", "/api/contact", "/api/takedown"}
# Reachable while the app lock is on (everything else answers 423 until the PIN).
_LOCK_OPEN = {"/api/lock/unlock", "/api/lock/engage"}


@app.middleware("http")
async def _gate(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)

    if auth.accounts_enabled():
        # Multi-tenant: resolve the session, isolate the request to that user.
        if path in _OPEN_API:
            return await call_next(request)
        user = auth.user_for_request(request)
        if not user:
            return JSONResponse({"detail": "Login required."}, status_code=401)
        # App lock: a locked session reaches nothing but the unlock screen.
        if path not in _LOCK_OPEN and auth.session_locked(request.cookies.get(auth.COOKIE), user):
            return JSONResponse({"detail": "LANTERN is locked. Enter your PIN.", "locked": True},
                                status_code=423)
        token = storage.set_scope(user["id"])   # Phase 0c seam: isolate every store
        try:
            return await call_next(request)
        finally:
            storage.reset_scope(token)

    # Single-user: the original optional shared-token gate, unchanged.
    if API_TOKEN:
        tok = request.headers.get("x-rp-token") or request.query_params.get("token")
        if tok != API_TOKEN:
            return JSONResponse({"detail": "Unauthorized — access token required."}, status_code=401)
    return await call_next(request)


def _set_session_cookie(response: Response, sid: str) -> None:
    response.set_cookie(auth.COOKIE, sid, max_age=auth.SESSION_TTL, httponly=True,
                        samesite="lax", secure=auth.secure_cookies(), path="/")

# One lock per story serializes read-modify-write (incl. the whole generation),
# so two turns on the same story can't interleave. Different stories run free.
_story_locks: dict[str, asyncio.Lock] = {}


def _lock(sid: str) -> asyncio.Lock:
    # Key by (scope, story id): ids are only unique within a user's scope, so two
    # users whose ids happen to collide must not share one lock (which would
    # needlessly serialize their unrelated turns against each other).
    key = f"{storage.get_scope() or ''}:{sid}"
    lock = _story_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _story_locks[key] = lock
    return lock


# --- schemas (extra='allow' so forward-compatible fields survive) -------------

class Character(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str
    avatar: str = "🎭"
    description: str = ""
    personality: str = ""
    scenario: str = ""
    greeting: str = ""
    example_dialogue: str = ""
    system_prompt: str = ""
    post_history_instructions: str = ""
    lorebook_id: Optional[str] = None
    pov: str = ""
    alternate_greetings: Optional[List[str]] = None
    avatar_image: Optional[str] = None
    voice_sample: Optional[str] = None   # legacy: a reference clip uploaded to this character
    voice_id: Optional[str] = None       # chosen voice from the reusable library
    # Optional structured profile (SimsChat three-tier: pre-defined / personal / social)
    age: str = ""
    gender: str = ""
    pronouns: str = ""
    role: str = ""              # role in the story (e.g. bartender, rival, mentor)
    character_type: str = ""    # Main (default/blank) / Supporting / Antagonist / Background
    aliases: str = ""           # also-known-as / nicknames the AI should recognize
    career: str = ""
    aspiration: str = ""
    traits: str = ""
    skills: str = ""
    abilities: str = ""         # strengths & flaws
    weaknesses: str = ""
    motives: str = ""
    fears: str = ""
    speech_style: str = ""
    tone: str = ""
    relationships: str = ""
    living: str = ""
    # Longer, free-form card sections (GM / worldbuilding style)
    setting: str = ""
    about_user: str = ""
    rules: str = ""
    intimate: str = ""
    npcs: str = ""
    extra_notes: str = ""
    world: str = ""          # optional "world" label for the light world-switcher
    hard_limits: str = ""    # absolute, non-negotiable rules the AI must never break
    # Relationships: links to other characters / items — [{target_id, target_type, relation}]
    links: List[dict] = []


class StoryCreate(BaseModel):
    model_config = ConfigDict(extra="allow")
    title: str = "Untitled"
    character_id: Optional[str] = None
    character_name: Optional[str] = None
    model: Optional[str] = None
    persona_id: Optional[str] = None
    messages: List[dict] = []
    settings: dict = {}


class StoryMeta(BaseModel):
    model_config = ConfigDict(extra="allow")
    title: Optional[str] = None
    model: Optional[str] = None
    persona_id: Optional[str] = None
    lorebook_id: Optional[str] = None
    authors_note: Optional[dict] = None
    settings: Optional[dict] = None
    mood: Optional[str] = None
    scene: Optional[str] = None
    tags: Optional[List[str]] = None
    pinned: Optional[bool] = None
    world: Optional[str] = None   # "world" label for the light world-switcher
    # The story's own limits, sent to the AI every turn (one per line):
    lines: Optional[str] = None   # never happen, never mentioned
    veils: Optional[str] = None   # may happen, but off-screen (a scene break)
    ask_first: Optional[str] = None   # the story checks in before going there
    intensity: Optional[str] = None   # "" = the account default; fade / suggestive / explicit
    pacing: Optional[str] = None      # "" = the account default; slow / natural / fast
    off_record: Optional[bool] = None  # kept out of long-term memory and chapter exports
    checkins_off: Optional[bool] = None  # this story's character never checks in


class ChapterReq(BaseModel):
    label: str = ""


class WorldExportReq(BaseModel):
    world: str = ""                       # world/solar-system name (defaults below)
    story_id: Optional[str] = None        # export just this story as a world
    uid: Optional[str] = None             # admin only: export this user's world
    # story_id omitted -> export every story into one world


class SignupReq(BaseModel):
    username: str = ""
    password: str = ""
    invite: str = ""
    age_confirm: bool = False
    agree_terms: bool = False


class SignupGateReq(BaseModel):
    open: bool = False
    cap: int = 0                      # close by itself after this many new accounts (0 = no limit)


class ContactReq(BaseModel):
    name: str = ""          # optional — who's writing
    email: str = ""         # optional — so the operator can reply
    topic: str = ""         # optional — bug / idea / help / other
    message: str = ""       # required
    hp: str = ""            # honeypot: real people leave this blank; bots fill it


class AdminReplyReq(BaseModel):
    subject: str = ""
    message: str = ""


class TakedownReq(BaseModel):
    """A TAKE IT DOWN Act removal request (public — no account needed)."""
    location: str = ""      # where the image is (link / name / description)
    relationship: str = "self"   # self | authorized
    details: str = ""       # optional — anything that helps find/confirm it
    contact: str = ""       # email or phone, so the operator can follow up
    name: str = ""          # full name, typed as an electronic signature
    good_faith: bool = False   # the Act's required good-faith statement
    hp: str = ""            # honeypot


class TakedownStatusReq(BaseModel):
    status: str
    note: str = ""


class TakedownRemoveReq(BaseModel):
    location: str = ""      # optional override: a LANTERN image link the admin found


class LoginReq(BaseModel):
    username: str = ""
    password: str = ""


class SuspendReq(BaseModel):
    suspended: bool = True


class ContentReq(BaseModel):
    allowed: bool = False


class ChatReq(BaseModel):
    model_config = ConfigDict(extra="allow")
    story_id: str
    action: str = "send"           # send | regenerate | swipe | continue | group_speak
    user_message: Optional[str] = None
    char_id: Optional[str] = None  # group_speak: which member should reply
    note: Optional[str] = None     # one-off steering for THIS turn (not persisted)
    settings: dict = {}
    crisis_quiet: bool = False     # the user chose "I'm okay" this session: don't re-show the card
    ooc: bool = False              # send: the user is talking to the narrator, out of character
    voice: bool = False            # send: spoken on a voice call; the reply is spoken back, so keep it short


class KeepPartialReq(BaseModel):
    """What had streamed when the user pressed Stop (Stop keeps the partial reply)."""
    action: str = "send"           # the action that was stopped
    text: str = ""
    user_message: Optional[str] = None
    char_id: Optional[str] = None
    ooc: bool = False
    voice: bool = False            # the stopped turn was said on a voice call


class MessageEdit(BaseModel):
    content: str
    swipe_id: Optional[int] = None


class SwipeSelect(BaseModel):
    swipe_id: int


class BranchCreate(BaseModel):
    name: Optional[str] = None


class Lorebook(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str = "Lorebook"
    scanDepth: int = 4
    tokenBudget: Optional[int] = None
    entries: List[dict] = []
    # World-level setting, shared by every character/story attached to this world.
    setting: str = ""
    rules: str = ""
    npcs: str = ""


class Item(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str = "Item"
    type: str = ""              # categorized item type (e.g. Sword, Outfit, Potion)
    aliases: str = ""           # also-known-as (comma/newline) — extra trigger words
    description: str = ""
    appearance: str = ""
    properties: str = ""        # properties & powers
    materials: str = ""
    origin: str = ""
    history: str = ""
    significance: str = ""
    world: str = ""             # optional world scope (blank = applies everywhere)


class SocialGroup(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str = "Group"
    type: str = ""              # Faction, Family, Guild, Household, Order, Crew, etc.
    description: str = ""
    members: List[str] = []     # character ids
    world: str = ""             # optional world scope (blank = applies everywhere)


class Location(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str = "Location"
    type: str = ""              # categorized place type (Town, Tavern, Forest, Spaceship…)
    aliases: str = ""           # also-known-as (comma/newline) — extra trigger words
    description: str = ""
    # Atmosphere
    atmosphere: str = ""        # how it looks & feels to stand in
    notable_features: str = ""
    # Lore / history
    history: str = ""
    significant_events: str = ""
    # Society (optional worldbuilding for larger places)
    politics: str = ""
    social_hierarchy: str = ""
    economy: str = ""
    culture: str = ""
    traditions: str = ""
    activities: str = ""        # common activities
    technology: str = ""
    flora_fauna: str = ""
    world: str = ""             # optional world scope (blank = applies everywhere)
    folder: str = ""            # optional sidebar collection


class Persona(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str
    description: str = ""


class SamplerPreset(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = None
    name: str
    settings: dict = {}


class ImportReq(BaseModel):
    filename: str = "card"
    data_b64: str


class ShareReq(BaseModel):
    character_id: str = ""     # share one of: a character (+ its world, places, items) …
    world_id: str = ""         # … a world (+ its places and items) …
    rulecard_id: str = ""      # … or one of your rule cards
    title: str = ""
    blurb: str = ""
    genre: str = ""
    tags: Optional[List[str]] = None   # None: the character's and world's own tags
    nsfw: bool = False
    confirm: bool = False     # the publisher confirmed the content rules


class RuleCardReq(BaseModel):
    name: str = ""
    icon: str = ""
    text: str = ""                     # what the card changes about the world
    tags: Optional[List[str]] = None
    nsfw: bool = False


class PlayRuleReq(BaseModel):
    card_id: str


class ReportReq(BaseModel):
    reason: str = ""


class ProfileEditReq(BaseModel):
    display_name: Optional[str] = None
    bio: Optional[str] = None
    hidden: Optional[bool] = None


class ChangePwReq(BaseModel):
    current: str = ""
    new: str = ""


class AdminPwReq(BaseModel):
    new: str = ""


class ImgGenReq(BaseModel):
    prompt: str = ""
    negative: str = ""
    steps: Optional[int] = None
    width: Optional[int] = None
    height: Optional[int] = None
    seed: Optional[int] = None


class FavoriteReq(BaseModel):
    kind: str = ""
    ref_id: str = ""


class AvatarReq(BaseModel):
    data_b64: str
    ext: str = "png"


class VoiceSampleReq(BaseModel):
    data_b64: str
    ext: str = "wav"


class TtsReq(BaseModel):
    text: str
    character_id: Optional[str] = None
    voice_id: Optional[str] = None       # explicit library voice (e.g. preview); wins over the character's
    exaggeration: Optional[float] = None
    cfg_weight: Optional[float] = None
    language: Optional[str] = None       # the story's language (a non-English one uses the pod's multilingual voice)


class MomentReq(BaseModel):
    text: str = ""
    model: str = ""


class VoiceCreate(BaseModel):
    name: str
    data_b64: str
    ext: str = "wav"
    world: str = ""


class VoiceEdit(BaseModel):
    name: Optional[str] = None
    world: Optional[str] = None
    default: Optional[bool] = None


class MemoryCreate(BaseModel):
    text: str


class MemoryEdit(BaseModel):
    text: Optional[str] = None
    pinned: Optional[bool] = None


class RelationshipEdit(BaseModel):
    affinity: Optional[int] = None
    status: Optional[str] = None


class ObjectiveCreate(BaseModel):
    text: str


class ObjectiveEdit(BaseModel):
    text: Optional[str] = None
    status: Optional[str] = None


class GenCharReq(BaseModel):
    concept: str = ""
    model: str = ""


_IMG_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}
MAX_AVATAR_BYTES = 8_000_000
MAX_BG_BYTES = 12_000_000          # scene backgrounds can be a bit larger
_AUDIO_EXTS = {"wav", "mp3", "m4a", "ogg", "flac", "webm"}
MAX_VOICE_BYTES = 10_000_000       # a ~10-30s reference clip for cloned TTS


def _save_avatar(cid: str, raw: bytes, ext: str) -> str:
    """Write a character's avatar image; returns the servable path. Scoped per
    user in accounts mode (the serve route resolves the same scope)."""
    d = storage.scoped_dir(storage.AVATAR_DIR)
    d.mkdir(parents=True, exist_ok=True)
    for p in d.glob(f"{cid}.*"):  # drop any previous ext
        try:
            p.unlink()
        except OSError:
            pass
    (d / f"{cid}.{ext}").write_bytes(raw)
    return f"/avatars/{cid}.{ext}"


def _save_background(sid: str, raw: bytes, ext: str) -> str:
    """Write a story's scene-background image; returns the servable path."""
    d = storage.scoped_dir(storage.BG_DIR)
    d.mkdir(parents=True, exist_ok=True)
    for p in d.glob(f"{sid}.*"):      # drop any previous ext
        try:
            p.unlink()
        except OSError:
            pass
    (d / f"{sid}.{ext}").write_bytes(raw)
    return f"/backgrounds/{sid}.{ext}"


def _save_voice(cid: str, raw: bytes, ext: str) -> str:
    """Write a character's reference voice clip; returns the servable path.
    Scoped per user, exactly like the avatar."""
    d = storage.scoped_dir(storage.VOICES_DIR)
    d.mkdir(parents=True, exist_ok=True)
    for p in d.glob(f"{cid}.*"):      # drop any previous clip (ext may differ)
        try:
            p.unlink()
        except OSError:
            pass
    (d / f"{cid}.{ext}").write_bytes(raw)
    return f"/voices/{cid}.{ext}"


def _voice_bytes(path) -> Optional[bytes]:
    """Read a stored clip by its servable path (/voices/<name>), scoped to the
    active user. Safe against traversal."""
    name = os.path.basename(path or "")
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    p = storage.scoped_dir(storage.VOICES_DIR) / name
    try:
        return p.read_bytes() if p.is_file() else None
    except OSError:
        return None


def _voice_ext(path) -> str:
    return os.path.splitext(path or "")[1].lstrip(".")


def _default_voice() -> Optional[dict]:
    for v in storage.list_voices():
        if v.get("default"):
            return v
    return None


def _resolve_voice(char, voice_id: str = ""):
    """Pick the reference clip for a synth call, in priority order: an explicit
    voice_id (preview), the character's chosen library voice, its legacy own clip,
    then the library default. Returns (bytes|None, ext)."""
    if voice_id:
        v = storage.get_voice(voice_id)
        if v and v.get("file"):
            return _voice_bytes(v["file"]), _voice_ext(v["file"])
    char = char or {}
    vid = char.get("voice_id")
    if vid:
        v = storage.get_voice(vid)
        if v and v.get("file"):
            return _voice_bytes(v["file"]), _voice_ext(v["file"])
    vs = char.get("voice_sample")
    if vs:
        return _voice_bytes(vs), _voice_ext(vs)
    dv = _default_voice()
    if dv and dv.get("file"):
        return _voice_bytes(dv["file"]), _voice_ext(dv["file"])
    return None, ""


# --- helpers ------------------------------------------------------------------

def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj)}\n\n"


def _attachment_ascii(fname: str, fallback: str = "download") -> str:
    """ASCII + PRINTABLE download name for a Content-Disposition filename=.

    Control chars (CR/LF/NUL) are ASCII, so an unfiltered title would land a
    newline in the header — a crash under a strict ASGI server and an HTTP
    header-injection vector under a lax one. The full/original name is still
    conveyed via the RFC 5987 filename* (percent-encoded), so nothing is lost.
    """
    out = "".join(c for c in (fname or "") if c.isascii() and c.isprintable() and c not in '"\\')
    return out or fallback


def _extract_json(text: str) -> Optional[dict]:
    """Pull the first JSON object out of a model reply (tolerates code fences /
    surrounding prose)."""
    if not text:
        return None
    t = text.strip()
    i = t.find("{")
    if i == -1:
        return None
    try:
        # raw_decode parses the FIRST complete object and ignores any trailing
        # text (e.g. a note the model appended), which slicing to the last '}'
        # would wrongly fold in and invalidate.
        obj, _ = json.JSONDecoder().raw_decode(t[i:])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _content_allowed() -> bool:
    """Whether intimate content is allowed for the current request's user. Always
    true in single-user mode; per-account in accounts mode (default off), and
    never while the account is held for saying it's under 18."""
    if not auth.accounts_enabled():
        return True
    u = _current_user()
    return bool(u and u.get("content_allowed") and not auth.age_held(u))


def _current_user() -> Optional[dict]:
    """The logged-in account behind this request (accounts mode), else None."""
    if not auth.accounts_enabled():
        return None
    uid = storage.get_scope()
    return auth.get_user(uid) if uid else None


def _age_held() -> bool:
    return auth.age_held(_current_user())


def _minor_signal(text: str, where: str, story_id: Optional[str] = None,
                  user: Optional[dict] = None) -> bool:
    """Safety floor: if this account's own words say it (or the character it
    plays) is under 18, hold it — non-sexual stories, image tools paused — and
    queue it for the admin. Returns True when this signal STARTED a hold.
    Single-user mode has no accounts to hold, so it's a no-op there."""
    if not auth.accounts_enabled():
        return False
    user = user or _current_user()
    if not user:
        return False
    match = safety.detect_minor_signal(text, profile=where in ("bio", "persona"))
    if not match:
        return False
    fresh = auth.get_user(user["id"]) or user
    was_held = auth.age_held(fresh)
    safety.note_minor_signal(fresh, text, match, where, story_id, reopen=not was_held)
    if not was_held:
        auth.set_age_hold(fresh["id"], True)
    return not was_held


_rate_hits: dict = {}


def _rate_limited(uid: Optional[str]) -> bool:
    """Per-user sliding-window limiter for chat (accounts mode). RP_RATE_LIMIT =
    max messages/minute per user, 0 = off. In-memory (per process)."""
    try:
        limit = int(os.environ.get("RP_RATE_LIMIT", "0") or 0)
    except ValueError:
        limit = 0
    if limit <= 0 or not uid:
        return False
    now = time.time()
    hits = [t for t in _rate_hits.get(uid, []) if t > now - 60.0]
    if len(hits) >= limit:
        _rate_hits[uid] = hits
        return True
    hits.append(now)
    _rate_hits[uid] = hits
    return False


# Separate, always-on sliding-window limiter for the public contact form so an
# anonymous visitor (or a bot) can't flood it. Keyed by client IP; map is capped.
_contact_hits: dict = {}
_CONTACT_MAX = 5           # submissions allowed per window, per IP
_CONTACT_WINDOW = 600.0    # 10 minutes
_CONTACT_MAXKEYS = 4096


def _client_ip(request: Request) -> str:
    """Best-effort client IP, trusting the reverse proxy's X-Forwarded-For."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return (request.client.host if request.client else "") or "?"


def _contact_rate_limited(ip: str) -> bool:
    now = time.time()
    if len(_contact_hits) > _CONTACT_MAXKEYS:
        # Evict keys with no live hits instead of wiping everyone's limit (a blunt
        # clear() would let anyone with varied IPs reset the whole table). If still
        # over the cap after that, drop the oldest.
        for k in [k for k, v in _contact_hits.items()
                  if not any(t > now - _CONTACT_WINDOW for t in v)]:
            _contact_hits.pop(k, None)
        if len(_contact_hits) > _CONTACT_MAXKEYS:
            for k in sorted(_contact_hits, key=lambda k: max(_contact_hits[k]))[
                    :len(_contact_hits) - _CONTACT_MAXKEYS]:
                _contact_hits.pop(k, None)
    hits = [t for t in _contact_hits.get(ip, []) if t > now - _CONTACT_WINDOW]
    if len(hits) >= _CONTACT_MAX:
        _contact_hits[ip] = hits
        return True
    hits.append(now)
    _contact_hits[ip] = hits
    return False


def locked_model() -> str:
    """The roleplay model this bot is pinned to. Set by `RP_MODEL` (default
    `my-roleplayer`, the fine-tune from TRAINING.md). When non-empty it is
    server-authoritative: every generation uses it and testers can't switch away.
    Set `RP_MODEL=` (empty) to unlock and let each story pick an installed model."""
    return os.environ.get("RP_MODEL", "my-roleplayer").strip()


def effective_settings(story: dict, override: dict, char_defaults: Optional[dict] = None) -> dict:
    """preset(model)  <-  character defaults  <-  story.settings  <-  per-call override.

    A character's `default_settings` sit just above the model preset, so a story
    or an explicit override always wins. They can carry sampler knobs and the RP
    toggles but never the model (that is fixed from the story/override below).
    When `RP_MODEL` pins a model (the default), it overrides every per-story choice."""
    model = locked_model() or (override or {}).get("model") or story.get("model") or ""
    s = preset_for(model)
    if char_defaults:
        s.update(pick_sampler_fields(char_defaults))
    s.update(story.get("settings") or {})
    s.update(override or {})
    s["model"] = model
    s["content_allowed"] = _content_allowed()   # per-account content boundary
    s["age_hold"] = _age_held()                 # said it's under 18: non-sexual only
    s["account_prefs"] = userprefs.get()         # Content & limits, applied to every story
    return s


def _is_group(story: dict) -> bool:
    return bool(story.get("member_ids"))


def _member_chars(story: dict) -> list:
    out = []
    for cid in story.get("member_ids", []):
        c = storage.get_character(cid)
        if c:
            out.append(c)
    return out


def _group_active(story: dict, req: "ChatReq", members: list):
    """Pick which group member speaks for this turn."""
    if not members:
        return None
    by_id = {c["id"]: c for c in members}
    ids = [c["id"] for c in members]
    if req.action == "group_speak":
        return by_id.get(req.char_id) or members[0]
    if req.action in ("regenerate", "swipe", "continue"):
        for m in reversed(story.get("messages", [])):
            if m.get("role") == "assistant":
                return by_id.get(m.get("char_id")) or members[0]
        return members[0]
    # send: a named member replies; otherwise round-robin after the last speaker.
    text = (req.user_message or "").lower()
    for c in members:
        if re.search(r"\b" + re.escape((c.get("name") or "").lower()) + r"\b", text):
            return c
    last = next((m.get("char_id") for m in reversed(story.get("messages", []))
                 if m.get("role") == "assistant"), None)
    if last in ids:
        return members[(ids.index(last) + 1) % len(members)]
    return members[0]


def _resolve_actors(story: dict):
    character = storage.get_character(story.get("character_id")) or {
        "name": story.get("character_name") or "Narrator"}
    persona = storage.get_persona(story["persona_id"]) if story.get("persona_id") else None
    lb_id = character.get("lorebook_id") or story.get("lorebook_id")
    lorebook = storage.get_lorebook(lb_id) if lb_id else None
    return character, persona, lorebook


def _resolve_links(character: dict) -> list[dict]:
    """Turn a character's raw relationship links into display rows
    [{name, type, relation}], looking up each target's CURRENT name so renames
    don't go stale. Missing targets fall back to a stored name snapshot, else drop."""
    out = []
    for l in (character.get("links") or []):
        if not isinstance(l, dict):
            continue
        tid = l.get("target_id")
        ttype = (l.get("target_type") or "character").strip() or "character"
        target = storage.get_item(tid) if ttype == "item" else storage.get_character(tid)
        name = (target or {}).get("name") or l.get("name") or ""
        if name:
            out.append({"name": name, "type": ttype, "relation": (l.get("relation") or "").strip()})
    return out


def _resolve_groups(character: dict) -> list[dict]:
    """The social groups this character belongs to, as display rows
    {name, type, description, members}. members = the OTHER members' current names,
    looked up fresh. Based on each group's `members` (character-id) list."""
    cid = character.get("id")
    if not cid:
        return []
    out = []
    for g in storage.list_groups():
        mids = g.get("members") or []
        if cid not in mids:
            continue
        others = []
        for mid in mids:
            if mid == cid:
                continue
            m = storage.get_character(mid)
            if m and m.get("name"):
                others.append(m["name"])
        out.append({"name": g.get("name") or "a group", "type": (g.get("type") or "").strip(),
                    "description": (g.get("description") or "").strip(), "members": others})
    return out


def _enrich_char(character: dict) -> dict:
    """A copy of the character carrying resolved relationships + group memberships
    for the prompt (names looked up fresh)."""
    c = dict(character)
    c["links_resolved"] = _resolve_links(character)
    c["groups_resolved"] = _resolve_groups(character)
    return c


async def _summarize_block(text: str, model: str) -> Optional[str]:
    messages = [
        {"role": "system", "content": context.SUMMARIZE_PROMPT},
        {"role": "user", "content": text},
    ]
    options = {"temperature": 0.0, "num_predict": 256, "num_ctx": 8192}
    try:
        out = await llm.complete_chat(messages, options, model, OLLAMA_URL)
        return context.strip_think(out).strip() or None
    except Exception:
        return None


SUMMARY_MAX_MESSAGES = 60
SUMMARY_MAX_CHARS = 24_000     # ~6k tokens: fits the summarizer's 8k context with room to answer


async def _maybe_summarize(story: dict, model: str) -> bool:
    """Summarize older message ranges once enough raw turns have accumulated."""
    msgs = story.get("messages", [])
    summaries = story.setdefault("summaries", [])
    last = max((s["range"][1] for s in summaries if s.get("range")), default=0)
    KEEP_RAW, TRIGGER = 8, 24
    if len(msgs) - last < TRIGGER:
        return False
    end = len(msgs) - KEEP_RAW
    block = msgs[last:end]
    if len(block) < 12:
        return False
    # A long gap (an imported history, or summaries dropped after an early edit)
    # is summarized from its newest stretch: one call the model can read whole.
    # Older moments stay reachable through recall and memories.
    lines, size = [], 0
    for m in reversed(block):
        who = "User" if m.get("role") == "user" else (m.get("name") or story.get("character_name") or "Character")
        line = f"{who}: {m.get('content', '')}"
        if lines and (len(lines) >= SUMMARY_MAX_MESSAGES or size + len(line) > SUMMARY_MAX_CHARS):
            break
        lines.append(line[:SUMMARY_MAX_CHARS])
        size += len(line)
    lines.reverse()
    summary = await _summarize_block("\n".join(lines), model)
    if summary:
        summaries.append({"range": [last, end], "text": summary})
        storage.save_story(story)
        return True
    return False


def _invalidate_summaries(story: dict, from_index: int) -> None:
    story["summaries"] = [s for s in story.get("summaries", [])
                          if s.get("range", [0, 0])[1] <= from_index]


MAX_BRANCHES = 50


def _branch_meta(b: dict) -> dict:
    """Lightweight view of a saved branch (no message bodies)."""
    return {"id": b.get("id"), "name": b.get("name", "Timeline"),
            "created": b.get("created"), "auto": bool(b.get("auto")),
            "turns": len(b.get("messages", []))}


def _story_response(story: dict) -> dict:
    """Story as sent to the UI: branches reduced to metadata so opening a story
    (and the post-turn re-sync) never ships every branch's full message history.
    The on-disk story and the JSON export keep the full branch bodies."""
    if not story.get("branches"):
        return story
    out = dict(story)
    out["branches"] = [_branch_meta(b) for b in story["branches"]]
    return out


def _snapshot(story: dict, name: str, auto: bool = False) -> dict:
    return {"id": storage.new_id(), "name": name[:120], "created": time.time(),
            "auto": auto, "messages": copy.deepcopy(story.get("messages", [])),
            "summaries": copy.deepcopy(story.get("summaries", []))}


# --- Ollama / models ----------------------------------------------------------

@app.get("/api/models")
async def list_models():
    res = await llm.list_models(OLLAMA_URL)
    pinned = locked_model()
    if pinned:
        # This bot is pinned to one roleplay model: expose only it, so the picker
        # shows (and can send) nothing else. The reachability/`ok` flag is kept.
        res["models"] = [pinned]
        res["locked"] = pinned
    return res


@app.get("/api/llm_status")
async def llm_status():
    """Which model backend is live + this month's token usage against the cap."""
    return llm.status()


# --- accounts (multi-tenant; dormant unless LANTERN_ACCOUNTS is set) -----------

def _menu_languages() -> list:
    """English, plus every language with a menu translation in static/i18n/."""
    have = {p.stem for p in (STATIC / "i18n").glob("*.json")} if (STATIC / "i18n").is_dir() else set()
    return ["en"] + [c for c in languages.LANGUAGES if c != "en" and c in have]


@app.get("/api/me")
async def api_me(request: Request):
    """Whether accounts are on, and who (if anyone) is logged in. Always open."""
    user = auth.user_for_request(request)
    lock = auth.lock_info(user) if user else {"enabled": False, "idle": auth.LOCK_IDLE_DEFAULT}
    locked = bool(user) and auth.session_locked(request.cookies.get(auth.COOKIE), user, touch=False)
    return {"accounts": auth.accounts_enabled(),
            "needs_admin": bool(os.environ.get("LANTERN_ADMIN", "").strip()),
            "support": bool(support_link()[0]),       # a "Support LANTERN" page is set up
            "signup_open": auth.accounts_enabled() and auth.signup_status()["open"],   # no invite needed
            "languages": languages.listing(),          # what stories can be told in
            "menu_languages": _menu_languages(),       # what the menus are translated into
            # A locked session learns only that it's locked — not whose it is.
            "user": None if locked else auth.public_user(user),
            "lock": dict(lock, locked=locked)}


# Open signups (no invite): at most this many new accounts per address per hour, so one
# person or script can't fill the place up. Invite signups aren't counted.
SIGNUPS_PER_IP = 5
SIGNUP_IP_WINDOW = 3600.0
_SIGNUP_IPS: dict = {}


def _signups_per_ip() -> int:
    try:
        return max(1, int(os.environ.get("LANTERN_SIGNUPS_PER_IP", "") or SIGNUPS_PER_IP))
    except ValueError:
        return SIGNUPS_PER_IP


def _open_signups_from(ip: str) -> int:
    now = time.time()
    if len(_SIGNUP_IPS) > 8192:
        for k in [k for k, v in _SIGNUP_IPS.items() if not any(t > now - SIGNUP_IP_WINDOW for t in v)]:
            _SIGNUP_IPS.pop(k, None)
    hits = [t for t in _SIGNUP_IPS.get(ip, []) if t > now - SIGNUP_IP_WINDOW]
    _SIGNUP_IPS[ip] = hits
    return len(hits)


@app.post("/api/signup")
async def api_signup(req: SignupReq, request: Request, response: Response):
    if not auth.accounts_enabled():
        raise HTTPException(404, "Accounts are not enabled.")
    ip = _client_ip(request)
    if auth.signup_status()["open"] and not auth.invite_usable(req.invite) and _open_signups_from(ip) >= _signups_per_ip():
        raise HTTPException(429, "Too many new accounts from here — try again in an hour.")
    user, err = auth.signup(req.username, req.password, req.invite,
                            req.age_confirm, req.agree_terms)
    if err:
        raise HTTPException(400, err)
    if user.get("joined_via") == "open":
        _SIGNUP_IPS.setdefault(ip, []).append(time.time())
    _set_session_cookie(response, auth.create_session(user["id"]))
    return {"ok": True, "user": auth.public_user(user)}


@app.post("/api/login")
async def api_login(req: LoginReq, response: Response):
    if not auth.accounts_enabled():
        raise HTTPException(404, "Accounts are not enabled.")
    if auth.login_blocked(req.username):
        raise HTTPException(429, "Too many login attempts — wait a few minutes and try again.")
    user = auth.authenticate(req.username, req.password)
    if not user:
        auth.note_login_failure(req.username)
        raise HTTPException(401, "Wrong username or password.")
    if user.get("suspended"):
        raise HTTPException(403, "This account is suspended.")
    auth.note_login_success(req.username)
    _set_session_cookie(response, auth.create_session(user["id"]))
    return {"ok": True, "user": auth.public_user(user)}


@app.post("/api/logout")
async def api_logout(request: Request, response: Response):
    auth.destroy_session(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.post("/api/contact")
async def api_contact(req: ContactReq, request: Request):
    """Public contact form — open to anyone (even logged out), rate-limited per
    IP, with a honeypot. Messages land in the global store for the operator to
    read in the admin dashboard. A pitch for design or development work (app/pitches.py)
    is kept in the inbox's Work offers folder, and the sender is told to apply through
    Upwork (work_offer)."""
    # Honeypot: bots fill the hidden field. Pretend success so they don't retry.
    if (req.hp or "").strip():
        return {"ok": True}
    message = (req.message or "").strip()
    if len(message) < 2:
        raise HTTPException(400, "Please write a message.")
    if len(message) > 5000:
        raise HTTPException(400, "Message is too long (max 5000 characters).")
    if _contact_rate_limited(_client_ip(request)):
        raise HTTPException(429, "You've sent a few messages already — please try again later.")
    user = auth.user_for_request(request)
    mid = storage.new_id()
    storage.account_save("contacts", mid, {
        "id": mid,
        "name": (req.name or "").strip()[:120],
        "email": (req.email or "").strip()[:200],
        "topic": (req.topic or "").strip()[:60],
        "message": message,
        "from_user": user.get("username") if user else None,
        "created": time.time(),
        "read": False,
    })
    return {"ok": True, "work_offer": pitches.looks_like_work_offer(message)}


@app.post("/api/takedown")
async def api_takedown(req: TakedownReq, request: Request):
    """TAKE IT DOWN Act notice-and-removal intake. Public (the person in the
    image usually has no account), rate-limited per IP, with a honeypot. Valid
    requests land in the admin Safety queue with a 48-hour deadline."""
    if (req.hp or "").strip():
        return {"ok": True}
    location = (req.location or "").strip()
    contact = (req.contact or "").strip()
    name = (req.name or "").strip()
    if len(location) < 3:
        raise HTTPException(400, "Tell us where the image is so we can find it.")
    if len(contact) < 3:
        raise HTTPException(400, "Add an email or phone number so we can follow up.")
    if len(name) < 2:
        raise HTTPException(400, "Type your full name as your signature.")
    if not req.good_faith:
        raise HTTPException(400, "Please confirm the good-faith statement.")
    if _contact_rate_limited("td:" + _client_ip(request)):
        raise HTTPException(429, "You've sent a few requests already — please try again later.")
    doc = safety.create_takedown(name=name, contact=contact, location=location,
                                 relationship=req.relationship, details=req.details)
    return {"ok": True, "reference": doc["id"], "deadline": doc["deadline"]}


# Generic in-memory, per-key sliding-window limiter (brute-force / spam guard).
_RATE: dict = {}


def _spam_limited(bucket: str, key: str, limit: int, window: float = 300.0) -> bool:
    now = time.time()
    k = f"{bucket}:{key}"
    hits = [t for t in _RATE.get(k, []) if t > now - window]
    if len(hits) >= limit:
        _RATE[k] = hits
        return True
    hits.append(now)
    _RATE[k] = hits
    if len(_RATE) > 8192:   # bound the map: drop fully-expired keys
        for kk in [kk for kk, v in _RATE.items() if not any(t > now - window for t in v)]:
            _RATE.pop(kk, None)
    return False


def _require_user(request: Request) -> dict:
    user = auth.user_for_request(request)
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user


def _require_admin(request: Request) -> dict:
    user = auth.user_for_request(request)
    if not user or user.get("role") != "admin":
        raise HTTPException(403, "Admins only.")
    return user


@app.post("/api/invites")
async def api_create_invite(request: Request):
    """Admin mints a single-use invite code for a new tester."""
    user = _require_admin(request)
    return {"ok": True, "invite": auth.create_invite(user["id"])}


@app.get("/api/invites")
async def api_list_invites(request: Request):
    _require_admin(request)
    return {"invites": auth.list_invites()}


@app.get("/api/admin/signup")
async def api_admin_signup_status(request: Request):
    """Whether signups are open to anyone (no invite), and how many have joined since."""
    _require_admin(request)
    return auth.signup_status()


@app.post("/api/admin/signup")
async def api_admin_signup_set(req: SignupGateReq, request: Request):
    user = _require_admin(request)
    return auth.set_signup_open(req.open, req.cap, user["id"])


@app.post("/api/invites/{code}/revoke")
async def api_revoke_invite(code: str, request: Request):
    _require_admin(request)
    if not auth.revoke_invite(code):
        raise HTTPException(404, "Invite not found.")
    return {"ok": True}


# --- admin dashboard (M2) -----------------------------------------------------

@app.get("/api/admin/users")
async def api_admin_users(request: Request):
    """Every account, with per-user story/character counts (admin only)."""
    _require_admin(request)
    out = []
    for u in sorted(auth.list_users(), key=lambda x: x.get("created", 0)):
        with storage.using_scope(u["id"]):
            stories, chars = len(storage.list_stories()), len(storage.list_characters())
        pu = auth.public_user(u)
        pu.update(created=u.get("created"), stories=stories, characters=chars)
        out.append(pu)
    return {"users": out}


@app.post("/api/admin/users/{uid}/suspend")
async def api_admin_suspend(uid: str, req: SuspendReq, request: Request):
    admin = _require_admin(request)
    if uid == admin["id"]:
        raise HTTPException(400, "You can't suspend your own admin account.")
    user = auth.set_suspended(uid, req.suspended)
    if not user:
        raise HTTPException(404, "User not found.")
    return {"ok": True, "user": auth.public_user(user)}


@app.post("/api/admin/users/{uid}/password")
async def api_admin_set_password(uid: str, req: AdminPwReq, request: Request):
    """Admin reset of a locked-out user's password (signs them out everywhere)."""
    _require_admin(request)
    ok, err = auth.admin_set_password(uid, req.new)
    if not ok:
        raise HTTPException(400, err)
    return {"ok": True}


@app.post("/api/admin/users/{uid}/content")
async def api_admin_content(uid: str, req: ContentReq, request: Request):
    """Turn intimate content on/off for a tester (admin only)."""
    _require_admin(request)
    user = auth.set_content_allowed(uid, req.allowed)
    if not user:
        raise HTTPException(404, "User not found.")
    return {"ok": True, "user": auth.public_user(user)}


@app.get("/api/admin/users/{uid}/world")
async def api_admin_peek(uid: str, request: Request):
    """Read-only peek into a tester's world (admin only)."""
    _require_admin(request)
    if not auth.get_user(uid):
        raise HTTPException(404, "User not found.")
    with storage.using_scope(uid):
        stories = storage.list_stories()
        characters = [{"id": c.get("id"), "name": c.get("name")} for c in storage.list_characters()]
    return {"uid": uid, "stories": stories, "characters": characters}


@app.get("/api/admin/contacts")
async def api_admin_contacts(request: Request):
    """Contact-form messages, newest first, each with its folder (inbox, or offers for a
    pitch for design or development work), the unread count of the inbox and the number
    of work offers (admin only)."""
    _require_admin(request)
    msgs = sorted(storage.account_list("contacts"),
                  key=lambda m: m.get("created", 0), reverse=True)
    for m in msgs:
        m["folder"] = pitches.folder(m)
    inbox = [m for m in msgs if m["folder"] == pitches.INBOX]
    return {"messages": msgs, "unread": sum(1 for m in inbox if not m.get("read")),
            "offers": len(msgs) - len(inbox), "mail": mailer.status()}


class ContactFolderReq(BaseModel):
    folder: str


@app.post("/api/admin/contacts/{mid}/folder")
async def api_admin_contact_folder(mid: str, req: ContactFolderReq, request: Request):
    """Move a message between the inbox and Work offers. The admin's choice sticks: the
    filter doesn't sort that message again."""
    _require_admin(request)
    if req.folder not in pitches.FOLDERS:
        raise HTTPException(400, "Unknown folder.")
    m = storage.account_get("contacts", mid)
    if not m:
        raise HTTPException(404, "Message not found.")
    m["folder"] = req.folder
    storage.account_save("contacts", mid, m)
    return {"ok": True, "folder": req.folder}


@app.post("/api/admin/contacts/{mid}/read")
async def api_admin_contact_read(mid: str, request: Request):
    _require_admin(request)
    m = storage.account_get("contacts", mid)
    if not m:
        raise HTTPException(404, "Message not found.")
    m["read"] = True
    storage.account_save("contacts", mid, m)
    return {"ok": True}


@app.delete("/api/admin/contacts/{mid}")
async def api_admin_contact_delete(mid: str, request: Request):
    _require_admin(request)
    if not storage.account_delete("contacts", mid):
        raise HTTPException(404, "Message not found.")
    return {"ok": True}


async def _email_reply(admin: dict, to: str, to_name: str, subject: str, message: str,
                       original: str, original_who: str, original_when) -> dict:
    """Send the admin's reply (to the address on the record being answered, never one
    typed in) and say what was sent. Raises HTTPException with the reason."""
    if not mailer.valid_address(to):
        raise HTTPException(400, "There's no email address to reply to.")
    if not mailer.configured():
        raise HTTPException(503, mailer.SETUP_HINT)
    try:
        msg = mailer.build(to, to_name, subject, message, original=original,
                           original_who=original_who, original_when=original_when)
    except mailer.MailError as e:
        raise HTTPException(400, str(e))
    try:
        await asyncio.to_thread(mailer.send, msg)
    except mailer.MailError as e:
        raise HTTPException(502, str(e))
    return {"at": time.time(), "by": admin.get("username") or "admin", "to": to,
            "subject": str(msg["Subject"]), "message": (message or "").strip()}


@app.post("/api/admin/contacts/{mid}/reply")
async def api_admin_contact_reply(mid: str, req: AdminReplyReq, request: Request):
    """Email a reply to whoever sent this contact message, with their message quoted,
    and keep a copy on the message (admin only)."""
    admin = _require_admin(request)
    m = storage.account_get("contacts", mid)
    if not m:
        raise HTTPException(404, "Message not found.")
    reply = await _email_reply(admin, (m.get("email") or "").strip(), m.get("name") or "",
                               req.subject or f"Re: LANTERN — {m.get('topic') or 'your message'}",
                               req.message, m.get("message") or "", m.get("name") or "", m.get("created"))
    fresh = storage.account_get("contacts", mid)     # re-read: sending takes a moment
    if fresh:
        fresh.setdefault("replies", []).append(reply)
        fresh["read"] = True
        storage.account_save("contacts", mid, fresh)
    return {"ok": True, "reply": reply}


# --- safety floor: the admin Safety queue --------------------------------------

@app.get("/api/admin/safety")
async def api_admin_safety(request: Request):
    """Takedown requests (48-hour clock), refused image requests, the anonymous
    crisis-card count, and whether the pod's image output check is running."""
    _require_admin(request)
    pod = await images.health() if images.enabled() else {}
    now = time.time()
    tds = []
    for d in safety.list_takedowns():
        d = dict(d)
        d["hours_left"] = round(((d.get("deadline") or now) - now) / 3600, 1)
        tds.append(d)
    reviews = []
    for d in safety.list_age_reviews():
        u = auth.get_user(d.get("user_id") or "")
        sigs = d.get("signals") or []
        since = d.get("decided_at") or 0
        reviews.append({
            **{k: d.get(k) for k in ("user_id", "username", "status", "opened", "last",
                                     "decided_at", "decided_by")},
            "signals": sigs[-5:][::-1],                       # newest first
            "signal_count": len(sigs),
            "new_since_decision": sum(1 for s in sigs if (s.get("at") or 0) > since) if since else 0,
            "log": (d.get("log") or [])[-8:],
            "held": auth.age_held(u), "suspended": bool((u or {}).get("suspended")),
            "deleted": u is None,
        })
    return {
        "age_reviews": reviews,
        "open_age_reviews": sum(1 for r in reviews if r["status"] == "open"),
        "takedowns": tds,
        "open_takedowns": sum(1 for d in tds if d.get("status") == "open"),
        "events": [e for e in safety.list_events(100) if e.get("kind") != "minor_signal"],
        "crisis": safety.crisis_stats(),
        "image_check": {
            "enabled": images.enabled(),
            "reachable": bool(pod),
            "output_check": bool(pod.get("safety")),
            "model": pod.get("safety_model"),
            "threshold": pod.get("minor_threshold"),
            "gpu": pod.get("gpu"),
            # Why images fail right now (the model didn't load, or the latest one failed).
            "problem": pod.get("load_error") or (pod.get("last_error") or {}).get("error"),
            "problem_at": None if pod.get("load_error") else (pod.get("last_error") or {}).get("at"),
        },
        "blocklist": safety.blocklist_path().exists(),
        "mail": mailer.status(),
    }


class AgeReviewReq(BaseModel):
    action: str            # clear | keep | suspend | reopen
    note: str = ""


@app.post("/api/admin/age-reviews/{uid}")
async def api_admin_age_review(uid: str, req: AgeReviewReq, request: Request):
    """Decide a minor-signal review: clear (an adult — lift the hold), keep the
    account restricted, suspend it, or reopen the review."""
    admin = _require_admin(request)
    if not safety.get_age_review(uid):
        raise HTTPException(404, "No review for that account.")
    user = auth.get_user(uid)
    if req.action == "clear":
        if user:
            auth.set_age_hold(uid, False)
        status = "cleared"
    elif req.action == "keep":
        if user:
            auth.set_age_hold(uid, True)
        status = "kept"
    elif req.action == "suspend":
        if uid == admin["id"]:
            raise HTTPException(400, "You can't suspend your own admin account.")
        if user:
            auth.set_age_hold(uid, True)
            auth.set_suspended(uid, True)
        status = "suspended"
    elif req.action == "reopen":
        if user:
            auth.set_age_hold(uid, True)
        status = "open"
    else:
        raise HTTPException(400, "Unknown action.")
    doc = safety.decide_age_review(uid, status, admin.get("username", "admin"), req.note)
    return {"ok": True, "status": doc.get("status") if doc else status,
            "held": auth.age_held(auth.get_user(uid))}


@app.post("/api/admin/takedowns/{tid}/remove")
async def api_admin_takedown_remove(tid: str, req: TakedownRemoveReq, request: Request):
    """Remove the image a request points at (or a LANTERN link the admin pastes)
    plus every byte-identical copy, and log what happened on the request."""
    admin = _require_admin(request)
    doc = safety.get_takedown(tid)
    if not doc:
        raise HTTPException(404, "Request not found.")
    loc = (req.location or "").strip() or doc.get("location", "")
    res = safety.remove_media(loc)
    what = res["detail"] + (" — " + "; ".join(res["removed"]) if res["removed"] else "")
    safety.add_takedown_log(doc, admin.get("username", "admin"), what)
    if res["ok"]:
        doc["status"] = "removed"
        doc["resolved_at"] = time.time()
    safety.save_takedown(doc)
    return {**res, "request": doc}


@app.post("/api/admin/takedowns/{tid}/status")
async def api_admin_takedown_status(tid: str, req: TakedownStatusReq, request: Request):
    """Mark a request removed / resolved / rejected (or reopen it), with a note."""
    admin = _require_admin(request)
    if req.status not in safety.TAKEDOWN_STATUSES:
        raise HTTPException(400, "Unknown status.")
    doc = safety.get_takedown(tid)
    if not doc:
        raise HTTPException(404, "Request not found.")
    doc["status"] = req.status
    if req.status == "open":
        doc.pop("resolved_at", None)
    else:
        doc["resolved_at"] = time.time()
    note = (req.note or "").strip()[:400]
    safety.add_takedown_log(doc, admin.get("username", "admin"),
                            f"marked {req.status}" + (f": {note}" if note else ""))
    safety.save_takedown(doc)
    return {"ok": True, "request": doc}


@app.post("/api/admin/takedowns/{tid}/reply")
async def api_admin_takedown_reply(tid: str, req: AdminReplyReq, request: Request):
    """Email the person who sent a removal request (the address in its contact field),
    with their request quoted, and log it on the request (admin only)."""
    admin = _require_admin(request)
    doc = safety.get_takedown(tid)
    if not doc:
        raise HTTPException(404, "Request not found.")
    asked = "\n".join(x for x in (doc.get("location") or "", doc.get("details") or "") if x.strip())
    reply = await _email_reply(admin, mailer.find_address(doc.get("contact") or ""), doc.get("name") or "",
                               req.subject or f"LANTERN — your removal request {tid}",
                               req.message, asked, doc.get("name") or "", doc.get("created"))
    fresh = safety.get_takedown(tid) or doc
    fresh.setdefault("replies", []).append(reply)
    safety.add_takedown_log(fresh, reply["by"], f"emailed the requester: {reply['subject']}")
    safety.save_takedown(fresh)
    return {"ok": True, "reply": reply, "request": fresh}


@app.get("/api/presets")
async def presets(model: str = ""):
    model = locked_model() or model
    return {"defaults": DEFAULTS, "model": model, "settings": preset_for(model)}


@app.post("/api/generate_character")
async def generate_character(req: GenCharReq):
    """Draft a character card from a one-line concept using the local model."""
    concept = (req.concept or "").strip()
    if not concept:
        raise HTTPException(400, "Describe the character you want in a sentence or two.")
    if len(concept) > 2000:
        raise HTTPException(400, "Concept is too long.")
    model = locked_model() or (req.model or "").strip()
    if not model:
        raise HTTPException(400, "No model selected. Pick one first.")
    sys_prompt = (
        "You design characters for collaborative roleplay. Given a concept, respond with "
        "ONLY a JSON object (no prose, no markdown fence) with these string fields: "
        '"name", "description", "personality", "scenario", "greeting". '
        "The greeting is the character's immersive in-character opening message to the user "
        "(2-4 sentences, with *actions* in asterisks and \"speech\" in quotes). "
        "Make description and personality vivid but concise. Output valid JSON only."
    )
    messages = [{"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"Concept: {concept}"}]
    options = {"temperature": 0.9, "num_predict": 900, "num_ctx": 8192}
    try:
        out = await llm.complete_chat(messages, options, model, OLLAMA_URL)
    except Exception as e:
        raise HTTPException(502, _backend_error(e))
    data = _extract_json(context.strip_think(out))
    if not data:
        raise HTTPException(502, "The model didn't return usable character JSON — try again.")
    fields = {k: str(data.get(k, "") or "").strip()
              for k in ("name", "description", "personality", "scenario", "greeting")}
    if not fields["name"]:
        fields["name"] = concept[:40]
    return {"ok": True, "character": fields}



# --- the one-sentence character creator (Describe › Review › Polish) ------------

class CreatorDraftReq(BaseModel):
    concept: str
    model: str = ""


class CreatorFieldReq(BaseModel):
    field: str
    concept: str = ""
    character: dict = {}
    model: str = ""


class CreatorPortraitReq(BaseModel):
    character: dict = {}


_CREATOR_RULES = ("That draft didn't follow LANTERN's rules (every character is an adult) — "
                  "try again, or describe them differently.")


def _creator_signal(concept: str) -> bool:
    """The creator's sentence is the user's own words: an "I'm 15" there holds the
    account just as it would in a chat. Once: not again with every field written."""
    return bool(concept) and not _age_held() and _minor_signal(concept[:2000], "creator")


def _creator_model(req_model: str) -> str:
    model = locked_model() or (req_model or "").strip()
    if not model:
        raise HTTPException(400, "No model selected. Pick one first.")
    return model


@app.post("/api/creator/draft")
async def creator_draft(req: CreatorDraftReq):
    """'Write everything for me': a whole character from one sentence."""
    if _rate_limited(storage.get_scope()):
        raise HTTPException(429, "One moment — give it a few seconds.")
    concept = (req.concept or "").strip()
    if not concept:
        raise HTTPException(400, "Describe them in a sentence first.")
    if len(concept) > 1000:
        raise HTTPException(400, "Keep it to a sentence or two (1,000 characters at most).")
    held = _creator_signal(concept)
    why = creator.concept_problem(concept)
    if why:
        raise HTTPException(400, why)
    model = _creator_model(req.model)
    options = {"temperature": 0.9, "num_predict": 1500, "num_ctx": 8192}
    try:
        out = await llm.complete_chat(creator.draft_messages(concept), options, model, OLLAMA_URL)
    except Exception as e:
        raise HTTPException(502, _backend_error(e))
    data = _extract_json(context.strip_think(out))
    if not data:
        raise HTTPException(502, "The model didn't return a usable character — try again.")
    draft = creator.clean_draft(data, concept)
    if safety.check_character(creator.as_character(draft)):
        raise HTTPException(502, _CREATOR_RULES)
    return {"ok": True, "character": draft, "age_hold": held}


@app.post("/api/creator/field")
async def creator_field(req: CreatorFieldReq):
    """'Write for me' on one field, consistent with the rest of the draft."""
    if _rate_limited(storage.get_scope()):
        raise HTTPException(429, "One moment — give it a few seconds.")
    field = (req.field or "").strip()
    if field not in creator.FIELDS:
        raise HTTPException(400, "That field can't be written for you.")
    concept = (req.concept or "").strip()[:1000]
    char = req.character if isinstance(req.character, dict) else {}
    held = _creator_signal(concept)
    why = creator.concept_problem(concept) or safety.check_character(
        creator.as_character({**char, "greetings": char.get("greetings") or []}))
    if why:
        raise HTTPException(400, why)
    if not concept and not any(str(v or "").strip() for v in char.values() if not isinstance(v, list)):
        raise HTTPException(400, "Describe them in a sentence first, or fill in a field or two.")
    model = _creator_model(req.model)
    options = {"temperature": 0.9, "num_predict": creator.max_tokens(field), "num_ctx": 8192}
    try:
        out = await llm.complete_chat(creator.field_messages(field, concept, char), options, model, OLLAMA_URL)
    except Exception as e:
        raise HTTPException(502, _backend_error(e))
    value = creator.clean_field(field, context.strip_think(out))
    if not value:
        raise HTTPException(502, "The model came back empty — try again.")
    probe = {"greetings": [value]} if field == "greeting" else {field: value}
    if safety.check_character(creator.as_character(probe)):
        raise HTTPException(502, _CREATOR_RULES)
    return {"ok": True, "field": field, "value": value, "age_hold": held}


@app.post("/api/creator/portrait")
async def creator_portrait(req: CreatorPortraitReq, request: Request):
    """A house-style portrait for a character that isn't saved yet (the creator's
    live preview). The page uploads it as the avatar when the character is saved."""
    _need_images()
    uid, user = _image_user(request)
    ch = {k: v for k, v in (req.character or {}).items() if isinstance(v, (str, int, float))}
    if safety.check_character(creator.as_character({**ch, "greetings": []})):
        raise HTTPException(400, creator.MINOR_CONCEPT)
    if not ch.get("role") and ch.get("tagline"):
        ch["role"] = str(ch["tagline"]).split("·")[0].strip()       # "Your devoted knight" → the subject
    if _img_rate_limited(uid):
        raise HTTPException(429, "One image at a time — give it a few seconds.")
    w, h = houseart.PORTRAIT_SIZE
    png = await _guarded_png(houseart.portrait_prompt(ch), houseart.NEGATIVE, user, w, h, kind="creator portrait")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

# --- chat ---------------------------------------------------------------------

def _push_swipe_recall(m: dict, trace: Optional[dict], cap: int = 10) -> None:
    """A swipe was just appended to m['swipes']: keep m['recalls'] aligned with
    it (one trace per alternate), bound both to the newest `cap`, and expose the
    current one as m['recall']."""
    n = len(m.get("swipes") or [])
    recs = (list(m.get("recalls") or []) + [None] * n)[:max(0, n - 1)] + [trace or None]
    if n > cap:
        m["swipes"] = m["swipes"][-cap:]
        recs = recs[-cap:]
    m["recalls"] = recs
    if trace:
        m["recall"] = trace
    else:
        m.pop("recall", None)


def _merge_swipe_recall(m: dict, trace: Optional[dict]) -> None:
    """A reply was continued: its current alternate's trace gains the new part's."""
    if not trace:
        return
    i = int(m.get("swipe_id") or 0)
    n = max(len(m.get("swipes") or []), i + 1)
    recs = (list(m.get("recalls") or []) + [None] * n)[:n]
    recs[i] = recall.merge(recs[i] or m.get("recall") or {}, trace)
    m["recalls"] = recs
    m["recall"] = recs[i]


@app.post("/api/chat")
async def chat(req: ChatReq):
    if _rate_limited(storage.get_scope()):
        raise HTTPException(429, "You're sending messages too fast — give it a moment.")
    if not storage.get_story(req.story_id):
        raise HTTPException(404, "Story not found")

    async def generate():
        async with _lock(req.story_id):
            story = storage.get_story(req.story_id)
            if story is None:
                yield _sse({"error": "Story vanished."})
                return
            msgs = story.setdefault("messages", [])
            character, persona, lorebook = _resolve_actors(story)
            settings = effective_settings(story, req.settings, character.get("default_settings"))
            model = settings.get("model")
            if not model:
                yield _sse({"error": "No model available. Build 'my-roleplayer' "
                                     "(ollama create my-roleplayer -f training/roleplay.Modelfile) "
                                     "or set RP_MODEL to a model you have."})
                return

            action = req.action
            crisis_turn = False   # the user's own words read like real distress (safety floor)
            # Choose the context to send WITHOUT persisting any destructive
            # mutation first. Nothing is written to disk until a clean reply
            # exists, so a failed, empty, or aborted generation never loses the
            # previous reply (regenerate) or leaves an orphaned user turn (send).
            if action == "send":
                if not (req.user_message or "").strip():
                    yield _sse({"error": "Empty message."})
                    return
                if len(req.user_message) > 100_000:
                    yield _sse({"error": "Message is too long (max 100k characters)."})
                    return
                umsg = {"role": "user", "content": req.user_message.strip()}
                if req.ooc:
                    umsg["ooc"] = True   # talking to the narrator, not to the character
                elif req.voice:
                    umsg["voice"] = True # said out loud on a voice call
                msgs.append(umsg)
                ctx_msgs = msgs
                # Minor signal (safety floor): the account says it — or the character
                # it plays — is under 18. Held from THIS reply on: non-sexual only.
                if _minor_signal(req.user_message, "chat", story.get("id")):
                    yield _sse({"safety": "age_hold"})
                if auth.age_held(_current_user()):
                    settings["content_allowed"], settings["age_hold"] = False, True
                # Crisis protocol (NY GBL Art. 47 / CA SB 243): surface support
                # resources when the user's OWN message suggests real distress.
                # The story isn't stopped; only an anonymous monthly count is kept.
                if safety.detect_crisis(req.user_message):
                    crisis_turn = True
                    if not req.crisis_quiet:
                        safety.count_crisis_card()
                        yield _sse({"safety": "crisis"})
            elif action == "regenerate":
                # Replace a trailing assistant reply, or generate one for a
                # dangling user turn. The pop happens only on success, below.
                ctx_msgs = msgs[:-1] if (msgs and msgs[-1].get("role") == "assistant") else msgs
            elif action == "swipe":
                if not (msgs and msgs[-1].get("role") == "assistant"):
                    yield _sse({"error": "Nothing to swipe yet."})
                    return
                ctx_msgs = msgs[:-1]       # identical context to the original reply
            elif action == "continue":
                if not (msgs and msgs[-1].get("role") == "assistant"):
                    yield _sse({"error": "Nothing to continue yet."})
                    return
                ctx_msgs = msgs
            elif action == "group_speak":
                if not _is_group(story):
                    yield _sse({"error": "Not a group story."})
                    return
                ctx_msgs = msgs
            elif action == "impersonate":
                # Draft {{user}}'s next line in their voice. Read-only: nothing
                # is ever written to the story (the suggestion only fills the box).
                ctx_msgs = msgs
            else:
                yield _sse({"error": f"Unknown action: {action}"})
                return

            # A director's note is the account's own words too (minor signal).
            if (req.note or "").strip() and _minor_signal(req.note[:2000], "director's note", story.get("id")):
                yield _sse({"safety": "age_hold"})
                settings["content_allowed"], settings["age_hold"] = False, True

            # Out of character: the turn being answered is the user talking to the
            # narrator (an OOC send, or a regenerate / swipe / continue of one).
            ooc_turn = (action in ("send", "regenerate", "swipe", "continue")
                        and bool(ctx_msgs and ctx_msgs[-1].get("ooc")))
            # Re-rolling a check-in (swipe, regenerate, Skip this) asks for another
            # check-in, not a reply to the scene, and keeps it non-explicit.
            checkin_turn = (action in ("swipe", "regenerate") and bool(msgs)
                            and msgs[-1].get("role") == "assistant" and bool(msgs[-1].get("checkin")))
            checkin_at = msgs[-1].get("at") if checkin_turn else None
            if checkin_turn:
                settings["content_allowed"] = False
                settings["num_predict"] = CHECKIN_MAX_TOKENS
            # A line said on a voice call is answered out loud: short, spoken, no actions.
            voice_turn = action == "send" and bool(req.voice) and not ooc_turn
            if voice_turn:
                settings["num_predict"] = min(int(settings.get("num_predict") or VOICE_MAX_TOKENS), VOICE_MAX_TOKENS)

            # Group scenes: one member speaks per turn. Pick the active speaker
            # and swap in their card; label past turns so speakers are distinct.
            user_name = (persona or {}).get("name") or settings.get("user_name") or "You"
            members = _member_chars(story) if _is_group(story) else []
            # Impersonation writes the USER's line, so don't select a group speaker
            # — but still keep the roster + labeled history so the draft fits the
            # scene and doesn't blur the members together.
            grp_imp = action == "impersonate" and bool(members)
            active = _group_active(story, req, members) if (members and action != "impersonate") else None
            if active:
                character = active
                lb_id = active.get("lorebook_id") or story.get("lorebook_id")
                lorebook = storage.get_lorebook(lb_id) if lb_id else None
                # Re-layer with the active speaker's own defaults (model stays fixed).
                settings = effective_settings(story, req.settings, active.get("default_settings"))

            ctx_story = dict(story)
            ctx_story["messages"] = (context.label_group_history(ctx_msgs)
                                     if (active or grp_imp) else ctx_msgs)

            # Semantic recall of older scenes — ALWAYS on, built in (not a toggle).
            # Degrades to "" if the embed model isn't installed, so it's always safe.
            rag_block = ""
            rag_chunks: list = []
            embed_model = settings.get("embed_model") or rag.DEFAULT_EMBED_MODEL
            last_user = next((m.get("content", "") for m in reversed(ctx_msgs)
                              if m.get("role") == "user"), "")
            try:
                await rag.update_store(ctx_story, embed_model, OLLAMA_URL)
                rag_chunks = await rag.retrieve_chunks(ctx_story, last_user, embed_model, OLLAMA_URL)
                rag_block = rag.format_block(rag_chunks)
            except Exception:
                rag_block, rag_chunks = "", []

            # Shared "world memory" read from an Obsidian vault (RP_VAULT_DIR).
            if _vault_dir() and settings.get("world_memory", True):
                try:
                    # Query with the SAME model the index was built with (_embed_model),
                    # not the per-story RAG model, or the vectors won't line up.
                    last_user = next((m.get("content", "") for m in reversed(ctx_msgs)
                                      if m.get("role") == "user"), "")
                    vb = await vault.retrieve(last_user, _embed_model(), OLLAMA_URL)
                    if vb:
                        rag_block = "\n\n".join(x for x in (rag_block, vb) if x)
                except Exception:
                    pass

            if active:
                assemble_char = context.build_group_character(active, members)
            elif grp_imp:
                assemble_char = context.build_scene_character(character, members)
            else:
                assemble_char = character
            built = context.assemble_prompt(ctx_story, _enrich_char(assemble_char), persona, lorebook,
                                            settings, rag_block=rag_block,
                                            items=storage.list_items(),
                                            locations=storage.list_locations())
            messages = built["messages"]
            if action == "continue":
                messages.append({"role": "system", "content": (
                    f"[Continue {character.get('name', 'the character')}'s previous reply "
                    f"from exactly where it left off. Do not repeat earlier text.]")})
            if action == "impersonate":
                messages.append({"role": "system", "content": (
                    f"[For this turn only, write {user_name}'s next message, in first person "
                    f"as {user_name} — 1 to 3 sentences in their established voice. Output ONLY "
                    f"{user_name}'s own words and actions; do not write for "
                    f"{character.get('name', 'the character')} or narrate other characters.]")})
            # One-off steering for this turn only (guided regenerate / swipe). Goes
            # last so it's the strongest instruction, and is never persisted.
            note = (req.note or "").strip()[:2000]
            if note:
                messages.append({"role": "system", "content": (
                    f"[Director's note — apply this to the reply you are about to write; "
                    f"do not mention or quote this note: {note}]")})
            if checkin_turn:
                quiet = float(checkin_at or time.time()) - float(story.get("last_turn_at") or checkin_at or time.time())
                messages.insert(len(messages) - (1 if note else 0), {"role": "system", "content": checkins.instruction(
                    character.get("name"), user_name, quiet)})
            if ooc_turn:
                messages.append({"role": "system", "content": context.ooc_instruction(
                    character.get("name", "the character"), user_name)})
            if voice_turn:    # before a director's note, so the note still wins
                messages.insert(len(messages) - (1 if note else 0), {"role": "system", "content":
                                context.voice_instruction(character.get("name", "the character"), user_name)})
            if crisis_turn:   # last, so it outranks any steering for this one reply
                messages.append({"role": "system", "content": safety.crisis_note(user_name)})

            full = ""
            prompt_tokens = eval_tokens = None
            # The backend abstraction (app/llm.py) streams from Ollama or an
            # OpenAI-compatible API; a stalled read raises (surfacing an error +
            # releasing the per-story lock) instead of hanging forever.
            try:
                async for ev in llm.stream_chat(messages, build_options(settings), model,
                                                 OLLAMA_URL, keep_alive=settings.get("keep_alive", "30m")):
                    tok = ev.get("token")
                    if tok:
                        full += tok
                        yield _sse({"token": tok})
                    if ev.get("done"):
                        prompt_tokens = ev.get("prompt_tokens")
                        eval_tokens = ev.get("eval_tokens")
            except Exception as e:
                yield _sse({"error": _backend_error(e)})
                return

            clean = context.strip_think(full)
            if active and clean.startswith(active["name"] + ":"):
                clean = clean[len(active["name"]) + 1:].lstrip()  # model echoed the name
            if checkin_turn:
                clean = checkins.clean(clean, character.get("name")) or clean
            if not clean.strip():
                yield _sse({"error": "The model returned an empty reply. Try again, "
                                     "lower the temperature, or pick another model."})
                return

            # Impersonation is read-only: return the drafted line, persist nothing.
            if action == "impersonate":
                yield _sse({"done": True, "impersonate": True, "text": clean,
                            "prompt_tokens": prompt_tokens, "eval_tokens": eval_tokens,
                            "num_ctx": settings.get("num_ctx")})
                return

            def _attach(msg):
                if active:
                    msg["char_id"] = active["id"]
                    msg["name"] = active["name"]
                if ooc_turn:
                    msg["ooc"] = True        # an out-of-character answer from the narrator
                if checkin_turn:             # still the message they sent on their own
                    msg["checkin"] = True
                    msg["at"] = checkin_at or time.time()
                if voice_turn:
                    msg["voice"] = True      # said out loud on a voice call
                return msg

            # Which remembered facts / earlier moments this reply drew on (the spark).
            trace = {}
            if not ooc_turn:
                try:
                    trace = recall.trace(clean, built.get("recall_pool") or [], rag_chunks,
                                         names=[character.get("name"), user_name],
                                         user_text=last_user if action != "continue" else "")
                except Exception:
                    trace = {}

            def _fresh(msg):                  # a brand-new reply: its first swipe's trace
                msg["recalls"] = [trace or None]
                if trace:
                    msg["recall"] = trace
                return msg

            # Commit the result to the right place (first write to disk).
            if action in ("send", "group_speak"):
                msgs.append(_fresh(_attach({"role": "assistant", "content": clean,
                                            "swipes": [clean], "swipe_id": 0})))
                idx = len(msgs) - 1
            elif action == "regenerate":
                if msgs and msgs[-1].get("role") == "assistant":
                    msgs.pop()               # drop old reply only now that we have a new one
                msgs.append(_fresh(_attach({"role": "assistant", "content": clean,
                                            "swipes": [clean], "swipe_id": 0})))
                idx = len(msgs) - 1
            elif action == "swipe":
                last = msgs[-1]
                last.setdefault("swipes", [last.get("content", "")])
                last["swipes"].append(clean)
                _push_swipe_recall(last, trace)     # also bounds stored alternates to 10
                last["swipe_id"] = len(last["swipes"]) - 1
                last["content"] = clean
                _attach(last)   # keep attribution matching the card actually used
                idx = len(msgs) - 1
            else:  # continue
                last = msgs[-1]
                sep = "" if last.get("content", "").endswith((" ", "\n")) else " "
                last["content"] = last.get("content", "") + sep + clean
                if last.get("swipes"):
                    last["swipes"][last.get("swipe_id", 0)] = last["content"]
                _merge_swipe_recall(last, trace)
                _attach(last)
                idx = len(msgs) - 1

            if not msgs[-1].get("checkin"):          # re-rolling a check-in isn't replying to it
                story["last_turn_at"] = time.time()  # when you last played (check-ins wait on it)
            story.pop("checkin_unread", None)        # you're here: any check-in has been seen
            storage.save_story(story)
            if action == "send":                     # stats: a message for its card(s), and for you
                try:
                    for cid in cardstats.card_ids_for([character] + list(members or []) + [lorebook or {}]
                                                      + list(story.get("rules_in_play") or [])):
                        cardstats.bump(cid, "messages", 1, uid=storage.get_scope() or None)
                    if auth.accounts_enabled() and storage.get_scope():
                        social.note_message_sent(storage.get_scope())
                except Exception:
                    pass                             # stats must never break a turn
            summarized = False
            memorized = False
            rel = None
            obj_changed = None
            # OOC talk is about the story, not part of it: it doesn't feed memory,
            # the relationship, objectives or summaries.
            if action in ("send", "regenerate", "group_speak") and not ooc_turn and not checkin_turn:
                summarized = await _maybe_summarize(story, model)
                if settings.get("auto_memory", True) and not story.get("off_record"):
                    try:
                        memorized = await memory.auto_extract(story, character, model, OLLAMA_URL, user_name)
                    except Exception:
                        memorized = False  # memory capture must never break a turn
                # Relationship + mood drift (single-character scenes only).
                if settings.get("auto_relationship", True) and not _is_group(story):
                    try:
                        rel = await relationship.auto_update(story, character, model, OLLAMA_URL, user_name)
                    except Exception:
                        rel = None
                # Objective tracking: resolve goals the scene just completed/failed.
                if settings.get("auto_objectives", True):
                    try:
                        obj_changed = await objectives.auto_update(story, character, model, OLLAMA_URL, user_name)
                    except Exception:
                        obj_changed = None

            yield _sse({
                "done": True,
                "index": idx,
                "message": msgs[idx],
                "prompt_tokens": prompt_tokens,
                "eval_tokens": eval_tokens,
                "num_ctx": settings.get("num_ctx"),
                "summarized": summarized,
                "memorized": memorized,
                "relationship": rel,
                "objective_updates": obj_changed or None,
                "age_hold": _age_held(),
                "debug": built["debug"],
            })

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/debug/prompt")
async def debug_prompt(story_id: str):
    story = storage.get_story(story_id)
    if not story:
        raise HTTPException(404, "Story not found")
    character, persona, lorebook = _resolve_actors(story)
    settings = effective_settings(story, {}, character.get("default_settings"))
    return context.assemble_prompt(story, _enrich_char(character), persona, lorebook, settings,
                                   items=storage.list_items(), locations=storage.list_locations())


# --- characters ---------------------------------------------------------------

@app.get("/api/characters")
async def get_characters():
    # However much a character remembers, the list stays light: memory banks are
    # read through /api/characters/{cid}/memory and the story's memory panel.
    out = []
    for c in storage.list_characters():
        c = dict(c)
        c["memory_count"] = len(c.pop("memories", None) or [])
        out.append(c)
    return out


@app.get("/api/characters/{cid}")
async def get_character(cid: str):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    return char


def _enforce_character_rules(char: dict) -> None:
    """Platform rules for every saved/imported/shared character (adults only)."""
    why = safety.check_character(char or {})
    if why:
        raise HTTPException(400, why)


@app.post("/api/characters")
async def create_character(char: Character, paint: int = 1):
    data = char.model_dump()
    _enforce_character_rules(data)
    saved = storage.save_character(data)
    # A portrait in the house style (paint=0 when the page is about to upload its own).
    if paint and not saved.get("avatar_image") and _auto_art_on():
        await _art_request("portrait", saved["id"])
        saved = storage.get_character(saved["id"]) or saved
    return saved


@app.put("/api/characters/{cid}")
async def update_character(cid: str, char: Character):
    data = char.model_dump()
    data["id"] = cid
    # Preserve fields the profile form doesn't manage, so a profile/pin save can't
    # silently wipe the character's durable memories, pin, or avatar.
    existing = storage.get_character(cid) or {}
    # A field this save didn't send at all keeps its stored value: an editor that
    # doesn't know a field (the tagline, tags or looks the creator wrote, portrait
    # and art bookkeeping) must not erase it. Sending a field empty still clears it.
    sent = set(char.model_fields_set) | set((char.model_extra or {}).keys())
    for k, v in existing.items():
        if k not in sent and k not in ("id", "memories"):
            data[k] = v
    # Memories are server-authoritative (owned by the memory endpoints + auto-capture).
    # The pin toggle re-sends the whole character it has loaded (extra="allow" keeps the
    # field), so a stale snapshot must never ride back over the stored bank.
    if existing.get("memories") is not None:
        data["memories"] = existing["memories"]
    else:
        data.pop("memories", None)
    if "pinned" not in data and "pinned" in existing:
        data["pinned"] = existing["pinned"]
    if data.get("avatar_image") is None and existing.get("avatar_image"):
        data["avatar_image"] = existing["avatar_image"]
    # Voice sample (cloned-TTS reference clip) is managed by its own upload
    # endpoint, like the avatar — never let a profile save wipe it.
    if data.get("voice_sample") is None and existing.get("voice_sample"):
        data["voice_sample"] = existing["voice_sample"]
    _enforce_character_rules(data)
    return storage.save_character(data)


@app.post("/api/characters/{cid}/duplicate")
async def duplicate_character(cid: str):
    """A copy of a character card to make a variant from: a fresh id and its own
    copy of the portrait file (clearing or replacing one portrait must never
    touch the other). Memories, pins and a legacy voice clip don't come along;
    a voice from the shared library does."""
    src = storage.get_character(cid)
    if not src:
        raise HTTPException(404, "Character not found")
    skip = ("id", "created", "updated", "memories", "pinned", "avatar_image", "voice_sample")
    copy_ = {k: v for k, v in src.items() if k not in skip}
    copy_["name"] = ((src.get("name") or "Character").strip() + " (copy)")[:120]
    _enforce_character_rules(copy_)
    saved = storage.save_character(copy_)
    m = re.match(r"^/avatars/([A-Za-z0-9_-]{1,64})\.([A-Za-z0-9]{2,5})$", src.get("avatar_image") or "")
    if m:
        f = storage.scoped_dir(storage.AVATAR_DIR) / f"{m.group(1)}.{m.group(2)}"
        if f.is_file():
            saved["avatar_image"] = _save_avatar(saved["id"], f.read_bytes(), m.group(2).lower())
            saved = storage.save_character(saved)
    return saved


@app.delete("/api/characters/{cid}")
async def remove_character(cid: str):
    if not storage.delete_character(cid):
        raise HTTPException(404, "Character not found")
    return {"ok": True}


@app.post("/api/characters/import")
async def import_character(req: ImportReq):
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not decode the uploaded file.")
    try:
        parsed = cards.parse_card_bytes(raw)
    except ValueError as e:
        raise HTTPException(400, str(e))
    char = parsed["character"]
    _enforce_character_rules(char)
    book = parsed.get("character_book")
    if book:
        lb = cards.lorebook_from_character_book(book, f"{char['name']} — lorebook")
        if lb and lb.get("entries"):
            saved_book = storage.save_lorebook(lb)
            char["lorebook_id"] = saved_book["id"]
    # Re-importing a card updates the existing character of the same name instead of
    # piling up duplicates (card formats carry no stable LANTERN id to match on).
    _nm = (char.get("name") or "").strip().lower()
    if _nm:
        _existing = next((c for c in storage.list_characters()
                          if (c.get("name") or "").strip().lower() == _nm), None)
        if _existing:
            char["id"] = _existing["id"]
    saved = storage.save_character(char)
    # The card PNG itself is the character art — use it as the avatar.
    if raw[:8] == cards.PNG_SIG:
        saved["avatar_image"] = _save_avatar(saved["id"], raw, "png")
        saved = storage.save_character(saved)
    return saved


@app.post("/api/characters/{cid}/avatar")
async def set_avatar(cid: str, req: AvatarReq):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    ext = (req.ext or "png").lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _IMG_EXTS:
        raise HTTPException(400, "Unsupported image type")
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not decode the image.")
    if len(raw) > MAX_AVATAR_BYTES:
        raise HTTPException(400, "Image too large (max 8 MB).")
    char["avatar_image"] = _save_avatar(cid, raw, ext)
    char["avatar_v"] = int(time.time())          # pages show the new image, not a cached one
    char.pop("art_auto", None)
    return storage.save_character(char)


@app.delete("/api/characters/{cid}/avatar")
async def clear_avatar(cid: str):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    for p in storage.scoped_dir(storage.AVATAR_DIR).glob(f"{cid}.*"):
        try:
            p.unlink()
        except OSError:
            pass
    char["avatar_image"] = None
    return storage.save_character(char)


@app.post("/api/characters/{cid}/voice")
async def set_voice(cid: str, req: VoiceSampleReq):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    ext = (req.ext or "wav").lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _AUDIO_EXTS:
        raise HTTPException(400, "Unsupported audio type (use wav, mp3, m4a, ogg, flac or webm).")
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not decode the audio.")
    if len(raw) < 1000:
        raise HTTPException(400, "That clip is empty or far too short — aim for ~10 seconds.")
    if len(raw) > MAX_VOICE_BYTES:
        raise HTTPException(400, "Audio too large (max 10 MB — a short clip is plenty).")
    char["voice_sample"] = _save_voice(cid, raw, ext)
    return storage.save_character(char)


@app.delete("/api/characters/{cid}/voice")
async def clear_voice(cid: str):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    for p in storage.scoped_dir(storage.VOICES_DIR).glob(f"{cid}.*"):
        try:
            p.unlink()
        except OSError:
            pass
    char["voice_sample"] = None
    return storage.save_character(char)


@app.get("/api/tts/status")
async def tts_status():
    """Whether server-side cloned voices (and voice calls) are configured. Cheap (no
    pod probe); the browser falls back to built-in speech if a synth call later fails."""
    return {"enabled": tts.enabled(), "calls": tts.enabled() and tts.stt_enabled()}


# --- voice calls: the caller's speech → text (Whisper on the pod) -------------
STT_MAX_BYTES = 2_200_000        # ~65 s of 16 kHz mono 16-bit WAV
STT_MIN_SECONDS, STT_MAX_SECONDS = 0.2, 60.0
STT_MIN_INTERVAL = 0.8           # seconds between clips per account (one shared GPU)
VOICE_MAX_TOKENS = 220           # a spoken reply is a few sentences; this only stops a ramble
_STT_LAST: dict = {}


async def _read_body_capped(request: Request, cap: int) -> bytes:
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > cap:
        raise HTTPException(413, "That recording is too long.")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > cap:
            raise HTTPException(413, "That recording is too long.")
    return bytes(buf)


def _wav_seconds(raw: bytes) -> float:
    try:
        with wave.open(io.BytesIO(raw)) as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    except (wave.Error, EOFError):
        raise HTTPException(400, "That isn't a WAV recording.")
    if ch not in (1, 2) or width != 2 or not 8000 <= rate <= 48000:
        raise HTTPException(400, "Send 16-bit PCM WAV audio (8–48 kHz, mono or stereo).")
    secs = n / float(rate)
    if not STT_MIN_SECONDS <= secs <= STT_MAX_SECONDS:
        raise HTTPException(400, f"Each clip must be under {int(STT_MAX_SECONDS)} seconds.")
    return secs


@app.get("/api/call/ready")
async def call_ready():
    """Whether a voice call can start: the voice server answers and can hear."""
    if not (tts.enabled() and tts.stt_enabled()):
        return {"ok": False, "why": "Voice calls aren't set up on this server."}
    h = await tts.stt_health()
    op = _is_operator()
    if not h:
        return {"ok": False, "why": "The voice server on the pod isn't answering. On the pod: "
                                    "bash /root/lantern-pod/pod_watchdog.sh status" if op
                else "Voice calls are unavailable right now. Try again in a little while."}
    if not h.get("stt"):
        return {"ok": False, "why": "The voice server on the pod is an older version that can't hear yet. "
                                    "Restart it to update it: bash /root/lantern-pod/pod_watchdog.sh restart tts" if op
                else "Voice calls are unavailable right now. Try again in a little while."}
    return {"ok": True, "warming": not h.get("stt_loaded")}


@app.post("/api/stt")
async def stt_transcribe(request: Request, lang: str = ""):
    """A caller's words: one short WAV clip in, {"text"} out. The audio goes only to
    LANTERN's own pod and is never stored or logged."""
    if not tts.stt_enabled():
        raise HTTPException(503, "Voice calls aren't set up on this server.")
    key = (_current_user() or {}).get("id") or "_local"
    now = time.time()
    if now - _STT_LAST.get(key, 0.0) < STT_MIN_INTERVAL:
        raise HTTPException(429, "One moment, still listening to the last thing you said.")
    _STT_LAST[key] = now
    raw = await _read_body_capped(request, STT_MAX_BYTES)
    _wav_seconds(raw)
    lang = (lang or "").strip().lower()
    language = lang if re.fullmatch(r"[a-z]{2,3}", lang) else None
    try:
        text = await tts.transcribe(raw, language)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404 and _is_operator():
            raise HTTPException(502, "The voice server on the pod can't hear yet (older version). Restart it: "
                                     "bash /root/lantern-pod/pod_watchdog.sh restart tts")
        raise HTTPException(502, _pod_error("voice service", e))
    except Exception as e:
        raise HTTPException(502, _pod_error("voice service", e))
    return {"text": text[:2000]}


@app.post("/api/tts")
async def tts_speak(req: TtsReq):
    if not tts.enabled():
        raise HTTPException(503, "Server voices aren't set up — using the browser voice.")
    text = tts.clamp_text(req.text)
    if not text:
        raise HTTPException(400, "No text to speak.")
    lang = languages.clean(req.language) or None
    if not tts.pod_speaks(lang):        # e.g. Thai: the device's own voice reads it, no wait for the pod
        raise HTTPException(422, "The voice server doesn't speak this language — using this device's voice.")
    char = storage.get_character(req.character_id) if req.character_id else None
    ref, ref_ext = _resolve_voice(char, req.voice_id or "")
    exag = None if req.exaggeration is None else max(0.0, min(2.0, req.exaggeration))
    cfg = None if req.cfg_weight is None else max(0.0, min(1.0, req.cfg_weight))
    try:
        audio = await tts.synthesize(text, ref_bytes=ref, ref_ext=ref_ext,
                                     exaggeration=exag, cfg_weight=cfg, language=tts.pod_language(lang))
    except Exception as e:
        # Pod asleep / unreachable / model error — let the client fall back.
        raise HTTPException(502, _pod_error("voice service", e))
    if not audio:
        raise HTTPException(502, "The voice service returned no audio.")
    return Response(content=audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# "Picture this moment" in a story told in another language: the image model only reads
# English, so the model first says what the moment looks like, in English.
_MOMENT_LAST: dict = {}
MOMENT_MIN_INTERVAL = 3.0
MOMENT_TIMEOUT = 30


@app.post("/api/moment-line")
async def api_moment_line(req: MomentReq):
    """{"line": one English line describing the moment}, or {"line": ""} when the model
    can't say (the picture then uses the words as they are)."""
    msgs = houseart.moment_messages(req.text)
    if not msgs:
        raise HTTPException(400, "Nothing to picture yet.")
    key = (_current_user() or {}).get("id") or "_local"
    now = time.time()
    if now - _MOMENT_LAST.get(key, 0.0) < MOMENT_MIN_INTERVAL:
        raise HTTPException(429, "One moment — give it a few seconds.")
    _MOMENT_LAST[key] = now
    model = locked_model() or (req.model or "").strip()
    if not model:
        return {"line": ""}
    try:
        out = await asyncio.wait_for(
            llm.complete_chat(msgs, {"temperature": 0.4, "num_predict": 80, "num_ctx": 4096}, model, OLLAMA_URL),
            MOMENT_TIMEOUT)
    except Exception:
        return {"line": ""}
    return {"line": houseart.clean_moment_line(context.strip_think(out))}


# --- image generation (Stable Diffusion on the GPU pod) -----------------------
_IMG_LAST: dict = {}
_IMG_MIN_INTERVAL = 8.0   # seconds between generations per user (shared GPU)


def _img_rate_limited(uid: str) -> bool:
    now = time.time()
    if now - _IMG_LAST.get(uid, 0) < _IMG_MIN_INTERVAL:
        return True
    _IMG_LAST[uid] = now
    return False


@app.get("/api/images/status")
async def images_status():
    """Whether server-side image generation is configured (RP_IMG_URL)."""
    return {"enabled": images.enabled()}


def _image_user(request: Request) -> tuple[str, Optional[dict]]:
    """(rate-limit key, user) for an image request."""
    if auth.accounts_enabled():
        u = _require_user(request)
        return u["id"], u
    return "_local", None


async def _generate_safe_image(req: ImgGenReq, uid: str, user: Optional[dict],
                               width=None, height=None) -> bytes:
    """Every generated image goes through here: the prompt is screened against
    the platform rules (refused + logged), people are framed as adults, the
    safety negatives are added, and the pod's output check gets the last word."""
    if not (req.prompt or "").strip():
        raise HTTPException(400, "Enter a prompt.")
    why = safety.screen_image_prompt(req.prompt)
    if why:
        safety.log_event("image_prompt_blocked", why, req.prompt, user)
        raise HTTPException(422, safety.REFUSALS[why])
    if _img_rate_limited(uid):
        raise HTTPException(429, "One image at a time — give it a few seconds.")
    return await _guarded_png(req.prompt, req.negative, user, width, height, req.steps, req.seed)


async def _english_prompt(prompt: str) -> str:
    """The prompt in English for the image model, or "" when the model can't say."""
    model = locked_model() or _recent_model()
    if not model:
        return ""
    try:
        out = await asyncio.wait_for(
            llm.complete_chat(houseart.prompt_en_messages(prompt),
                              {"temperature": 0.2, "num_predict": 160, "num_ctx": 4096}, model, OLLAMA_URL),
            MOMENT_TIMEOUT)
    except Exception:
        return ""
    english = houseart.clean_moment_line(context.strip_think(out))
    return "" if houseart.needs_english(english) else english


async def _guarded_png(prompt: str, negative: str, user: Optional[dict], width=None, height=None,
                       steps=None, seed=None, kind: str = "image") -> bytes:
    """The guardrails every generated image passes (user-made or painted on its own):
    the prompt screen (refused + logged), adult framing, the safety negatives,
    and the pod's output check. Raises HTTPException with a friendly message."""
    if user and auth.accounts_enabled() and auth.age_held(auth.get_user(user.get("id") or "")):
        raise HTTPException(403, safety.AGE_HOLD_IMAGES)   # said it's under 18: paused
    why = safety.screen_image_prompt(prompt)
    if why:
        safety.log_event("image_prompt_blocked", why if kind == "image" else f"{why} ({kind})", prompt, user)
        raise HTTPException(422, safety.REFUSALS[why])
    draw = prompt
    if houseart.needs_english(prompt):         # Japanese, Korean or Chinese: the image model reads English
        english = await _english_prompt(prompt)
        why = safety.screen_image_prompt(english) if english else None
        if why:
            safety.log_event("image_prompt_blocked", f"{why} (in English)", f"{prompt} → {english}", user)
            raise HTTPException(422, safety.REFUSALS[why])
        draw = english or prompt
    if negative and houseart.needs_english(negative):     # the player's own "avoid" words, likewise
        negative = await _english_prompt(negative) or negative
    try:
        png = await images.generate(safety.frame_adults(draw),
                                    safety.with_safety_negative(negative),
                                    steps, width, height, seed)
    except images.SafetyBlocked:
        safety.log_event("image_output_blocked", "output" if kind == "image" else f"output ({kind})", prompt, user)
        raise HTTPException(422, safety.REFUSALS["output"])
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, _pod_error("image service", e))
    if not png:
        raise HTTPException(502, "The image service returned nothing.")
    return png


@app.post("/api/images/generate")
async def images_generate(req: ImgGenReq, request: Request):
    if not images.enabled():
        raise HTTPException(503, "Image generation isn't enabled on this server.")
    uid, user = _image_user(request)
    png = await _generate_safe_image(req, uid, user, req.width, req.height)
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


# The image studio: free-prompt generation saved to a per-user gallery.
_GALLERY_MAX = 100   # keep the newest N per user so the GPU box's disk can't fill


def _gallery_public(item: dict) -> dict:
    ext = item.get("ext", "png")
    return {**item, "url": f"/images/{item['id']}.{ext}"}


def _gallery_images_dir():
    d = storage.scoped_dir(storage.IMAGES_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _gallery_trim():
    """Drop the oldest generations past the cap (files + metadata)."""
    items = storage.list_gallery()        # newest first
    d = _gallery_images_dir()
    for old in items[_GALLERY_MAX:]:
        for p in d.glob(f"{old['id']}.*"):
            try:
                p.unlink()
            except OSError:
                pass
        storage.delete_gallery_item(old["id"])


@app.get("/api/images/gallery")
async def images_gallery(request: Request):
    """The signed-in user's saved generations, newest first."""
    if auth.accounts_enabled():
        _require_user(request)
    return [_gallery_public(it) for it in storage.list_gallery()]


@app.post("/api/images/create")
async def images_create(req: ImgGenReq, request: Request):
    """Generate an image from a free-text prompt and save it to the gallery."""
    if not images.enabled():
        raise HTTPException(503, "Image generation isn't enabled on this server.")
    uid, user = _image_user(request)
    w = images._clamp_dim(req.width, 768)
    h = images._clamp_dim(req.height, 768)
    png = await _generate_safe_image(req, uid, user, w, h)
    item = {
        "id": storage.new_id(),
        "prompt": images.clamp_prompt(req.prompt),
        "negative": images.clamp_prompt(req.negative or ""),
        "width": w, "height": h,
        "seed": req.seed if isinstance(req.seed, int) else None,
        "ext": "png",
        "created": time.time(),
    }
    (_gallery_images_dir() / f"{item['id']}.png").write_bytes(png)
    storage.save_gallery_item(item)
    _gallery_trim()
    return _gallery_public(item)


@app.delete("/api/images/gallery/{gid}")
async def images_gallery_delete(gid: str, request: Request):
    if auth.accounts_enabled():
        _require_user(request)
    item = storage.get_gallery_item(gid)
    if not item:
        raise HTTPException(404, "Not found")
    for p in _gallery_images_dir().glob(f"{gid}.*"):
        try:
            p.unlink()
        except OSError:
            pass
    storage.delete_gallery_item(gid)
    return {"ok": True}


# --- voice library (named, reusable cloned-TTS voices) ------------------------

@app.get("/api/voices")
async def get_voices():
    return storage.list_voices()


@app.post("/api/voices")
async def create_voice(req: VoiceCreate):
    name = (req.name or "").strip() or "Voice"
    ext = (req.ext or "wav").lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _AUDIO_EXTS:
        raise HTTPException(400, "Unsupported audio type (use wav, mp3, m4a, ogg, flac or webm).")
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not decode the audio.")
    if len(raw) < 1000:
        raise HTTPException(400, "That clip is empty or far too short — aim for ~10 seconds.")
    if len(raw) > MAX_VOICE_BYTES:
        raise HTTPException(400, "Audio too large (max 10 MB — a short clip is plenty).")
    vid = storage.new_id()
    path = _save_voice(vid, raw, ext)   # clip stored under VOICES_DIR as <vid>.<ext>
    return storage.save_voice({"id": vid, "name": name[:80],
                               "world": (req.world or "").strip(), "file": path})


@app.put("/api/voices/{vid}")
async def edit_voice(vid: str, req: VoiceEdit):
    v = storage.get_voice(vid)
    if not v:
        raise HTTPException(404, "Voice not found")
    if req.name is not None:
        v["name"] = (req.name or "").strip()[:80] or v.get("name", "Voice")
    if req.world is not None:
        v["world"] = (req.world or "").strip()
    if req.default is not None:
        if req.default:
            for other in storage.list_voices():   # single default across the library
                if other.get("id") != vid and other.get("default"):
                    other["default"] = False
                    storage.save_voice(other)
            v["default"] = True
        else:
            v["default"] = False
    return storage.save_voice(v)


@app.delete("/api/voices/{vid}")
async def remove_voice(vid: str):
    v = storage.get_voice(vid)
    if not v:
        raise HTTPException(404, "Voice not found")
    for p in storage.scoped_dir(storage.VOICES_DIR).glob(f"{vid}.*"):
        try:
            p.unlink()
        except OSError:
            pass
    storage.delete_voice(vid)
    return {"ok": True}


@app.get("/api/characters/{cid}/export")
async def export_character(cid: str):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    card = cards.card_from_character(char)
    fname = (char.get("name") or "character").replace(" ", "_")
    # HTTP headers are Latin-1; a non-ASCII or emoji name (common on imported
    # cards) would raise. Send an ASCII fallback + an RFC 5987 UTF-8 filename*.
    ascii_name = _attachment_ascii(fname, "character")
    return JSONResponse(card, headers={
        "Content-Disposition":
            f"attachment; filename=\"{ascii_name}.json\"; filename*=UTF-8''{quote(fname)}.json"})


# --- stories ------------------------------------------------------------------

@app.get("/api/stories")
async def get_stories():
    return storage.list_stories()


@app.get("/api/stories/{sid}")
async def get_story(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    return _story_response(story)


@app.get("/api/stories/{sid}/export")
async def export_story(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    fname = (story.get("title") or "story").replace(" ", "_")
    ascii_name = _attachment_ascii(fname, "story")
    return JSONResponse(story, headers={
        "Content-Disposition":
            f"attachment; filename=\"{ascii_name}.json\"; filename*=UTF-8''{quote(fname)}.json"})


def _transcript_md(story: dict) -> str:
    char = story.get("character_name") or "Character"
    out = [f"# {story.get('title', 'Untitled')}", "", f"*Character: {char}*", ""]
    for m in story.get("messages", []):
        role = m.get("role")
        if role == "user":
            who = "You"
        elif role == "assistant":
            who = m.get("name") or char
        else:
            continue
        content = (m.get("content") or "").strip()
        if content:
            out.append(f"**{who}:** {content}")
            out.append("")
    return "\n".join(out)


@app.get("/api/stories/{sid}/transcript")
async def export_transcript(sid: str):
    """Export a story as a readable Markdown transcript (human-friendly, unlike
    the JSON export which is for re-import)."""
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    md = _transcript_md(story)
    fname = (story.get("title") or "story").replace(" ", "_")
    ascii_name = _attachment_ascii(fname, "story")
    return Response(content=md, media_type="text/markdown", headers={
        "Content-Disposition":
            f"attachment; filename=\"{ascii_name}.md\"; filename*=UTF-8''{quote(fname)}.md"})


@app.post("/api/stories/{sid}/chapter")
async def save_chapter(sid: str, req: ChapterReq):
    """Save the session as an Obsidian-friendly Markdown chapter note on disk
    (under RP_CHAPTERS_DIR, default data/chapters/)."""
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    if not [m for m in story.get("messages", []) if m.get("role") in ("user", "assistant")]:
        raise HTTPException(400, "Nothing to save yet — play a turn first.")
    if story.get("off_record"):
        raise HTTPException(400, "This story is off the record, so it isn't saved as a chapter. "
                                 "Turn that off in its settings first.")
    try:
        path = chapters.write_chapter(story, _chapters_dir(), label=(req.label or "")[:60].strip())
    except OSError as e:
        raise HTTPException(500, f"Couldn't write the chapter file ({e}).")
    return {"ok": True, "filename": path.name, "dir": str(path.parent), "path": str(path)}


@app.post("/api/vault/export-world")
async def export_world(req: WorldExportReq, request: Request):
    """Export a *world* into the vault as a Galaxy-ready solar system:
    Worlds/<name>/ with a _World hub, Characters/, Lore/ and Chapters/, plus a
    refreshed _Galaxy index. Writes into RP_VAULT_DIR (falls back to
    RP_CHAPTERS_DIR, then data/chapters). In accounts mode the world is namespaced
    by the tester's username so many testers never collide in the one vault; an
    admin may export another tester's world with `uid`."""
    dest = _vault_dir() or _chapters_dir()
    namespace, tok = None, None
    if auth.accounts_enabled():
        if req.uid:                              # admin exporting someone else's world
            _require_admin(request)
            target = auth.get_user(req.uid)
            if not target:
                raise HTTPException(404, "User not found.")
            namespace = target.get("username")
            tok = storage.set_scope(req.uid)     # read that user's stories
        else:
            me = auth.get_user(storage.get_scope())
            namespace = me.get("username") if me else None
    try:
        if req.story_id:
            story = storage.get_story(req.story_id)
            if not story:
                raise HTTPException(404, "Story not found")
            if not [m for m in story.get("messages", []) if m.get("role") in ("user", "assistant")]:
                raise HTTPException(400, "Nothing to export yet — play a turn first.")
            world = (req.world or story.get("title") or "My World").strip()[:60]
            story_ids = [req.story_id]
        else:
            world = (req.world or "My World").strip()[:60]
            story_ids = None
        try:
            summary = worldvault.export_world(dest, world, story_ids=story_ids, namespace=namespace)
        except OSError as e:
            raise HTTPException(500, f"Couldn't write the world files ({e}).")
        # Multi-tenant: refresh this player's world memory so their next story
        # draws from what they just exported (best-effort; never fails the export).
        if namespace and _vault_dir():
            try:
                await vault.reindex(_vault_dir(), _embed_model(), OLLAMA_URL, world_prefix=f"{namespace} - ")
            except Exception:
                pass
    finally:
        if tok is not None:
            storage.reset_scope(tok)
    return {"ok": True, **summary}


@app.post("/api/stories/import")
async def import_story(req: ImportReq):
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not read the story file.")
    if len(raw) > 25_000_000:
        raise HTTPException(400, "Story file is too large.")
    try:
        obj = json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        raise HTTPException(400, "Could not read the story file.")
    if not isinstance(obj, dict) or not isinstance(obj.get("messages"), list):
        raise HTTPException(400, "Not a valid story export.")
    return _save_imported_story(obj)


def _save_imported_story(obj: dict) -> dict:
    """A story exported from LANTERN, saved back (in place when it still exists)."""
    msgs = obj["messages"]
    if len(msgs) > 20000:
        raise HTTPException(400, "Story file has too many messages.")
    if not all(isinstance(m, dict) and m.get("role") in ("user", "assistant", "system")
               and isinstance(m.get("content", ""), str) for m in msgs):
        raise HTTPException(400, "Story file has malformed messages.")
    for m in msgs:  # normalize assistant turns into swipe shape, like create_story
        if m.get("role") == "assistant" and "swipes" not in m:
            m["swipes"] = [m.get("content", "")]
            m["swipe_id"] = 0
    # Re-importing a story you exported updates it in place instead of duplicating:
    # keep the id when it already exists in your scope, else mint a fresh one.
    sid = obj.get("id")
    keep_id = False
    if isinstance(sid, str) and sid:
        try:
            keep_id = bool(storage.get_story(sid))
        except Exception:
            keep_id = False
    if not keep_id:
        obj.pop("id", None)
    obj.setdefault("summaries", [])
    obj.setdefault("authors_note", {"text": "", "depth": 4, "role": "system"})
    obj["title"] = str(obj.get("title") or "Imported story")
    return storage.save_story(obj)



def _adopt_imported_cover(st: dict) -> dict:
    """A LANTERN story just imported: its cover path came from the export. Copy the
    file to the story's own name when it's in this account; otherwise drop the path
    (an export from elsewhere), so the story shows no broken image and gets painted.
    The exporter's art-queue marks don't apply here either."""
    changed = bool(st.pop("art_pending", None)) | bool(st.pop("art_error", None))
    bg = str(st.get("background_image") or "")
    if bg.startswith("/backgrounds/"):
        d = storage.scoped_dir(storage.BG_DIR)
        name = bg.split("?")[0].rsplit("/", 1)[-1]
        src = d / name
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if "/" in name or ".." in name or ext not in _IMG_EXTS or not src.is_file():
            for k in ("background_image", "cover_auto", "cover_v", "cover_scene"):
                st.pop(k, None)
            changed = True
        elif src.stem != st["id"]:
            st["background_image"] = _save_background(st["id"], src.read_bytes(), ext)
            changed = True
    return storage.save_story(st) if changed else st


# --- import from other apps (SillyTavern, Chub, JanitorAI, Character.AI) --------
# One page takes whatever people export elsewhere: character cards, lorebooks,
# chat histories, zips of them. A dry run shows what's inside (and what can't
# come over, and why); the real run re-reads the same files and imports the
# items the person kept. app/importers.py does the reading.

class ImportFile(BaseModel):
    name: str = "file"
    data_b64: str


class ImportBatchReq(BaseModel):
    files: List[ImportFile]
    dry_run: bool = True
    picks: dict = {}


_IMPORT_MAX_FILES = 20
_IMPORT_MAX_PAINT = 8          # portraits painted for imported characters with no picture
_IMPORT_MAX_COVERS = 6         # covers painted for imported stories (the newest first)
_IMPORT_REFUSED = ("This has content LANTERN doesn't allow (sexual content involving minors), "
                   "so it can't come over.")


def _import_text_problem(texts) -> Optional[str]:
    joined = "\n".join(t for t in texts if isinstance(t, str) and t)
    return _IMPORT_REFUSED if joined and safety.mentions_minor_sexual(joined) else None


def _chat_texts(it: dict):
    msgs = (it.get("lantern") or {}).get("messages") if it.get("lantern") else it["chat"]["messages"]
    for m in msgs or []:
        if isinstance(m, dict):
            yield m.get("content")
            yield from (x for x in (m.get("swipes") or []) if isinstance(x, str))


def _import_plan(items: list) -> None:
    """The platform rules for each item, and where it lands: a character that
    shares a name with one of yours, and who each chat is with."""
    by_name, same = {}, Counter()
    for c in storage.list_characters():       # same name twice: the one you updated last
        nm = (c.get("name") or "").strip().lower()
        same[nm] += 1
        if nm not in by_name or (c.get("updated") or 0) > (by_name[nm].get("updated") or 0):
            by_name[nm] = c
    batch = {}
    for it in items:
        if it["kind"] != "character" or it.get("error"):
            continue
        why = safety.check_character(it["character"])
        if why:
            it["error"] = why
            continue
        nm = it["character"]["name"].strip().lower()
        batch.setdefault(nm, it["key"])
        for a in str(it["character"].get("aliases") or "").split(","):
            if a.strip():
                batch.setdefault(a.strip().lower(), it["key"])
        hit = by_name.get(nm)
        it["conflict"] = {"id": hit["id"], "name": hit.get("name") or "", "count": same[nm]} if hit else None
    keyed = {it["key"]: it for it in items}
    for it in items:
        if it.get("error"):
            continue
        if it["kind"] == "world":
            parent = keyed.get(it.get("parent") or "")
            it["error"] = ("It comes with a character that can't be imported." if parent and parent.get("error")
                           else _import_text_problem(e.get("content") for e in it["world"]["entries"]))
        elif it["kind"] == "chat":
            it["error"] = _import_text_problem(_chat_texts(it))
            sid = (it.get("lantern") or {}).get("id")
            old = storage.get_story(sid) if isinstance(sid, str) and sid else None
            if old:          # a LANTERN story whose original is still here
                it["conflict"] = {"id": sid, "name": old.get("title") or "this story", "count": 1}
            links = {}
            for sp in it["chat"]["speakers"]:
                low = sp.strip().lower()
                links[sp] = ("batch:" + batch[low]) if low in batch else \
                    ("char:" + by_name[low]["id"]) if low in by_name else "new"
            it["links"] = links


def _import_title(names: list, last: Optional[float]) -> str:
    base = " & ".join(names[:3]) + (" and more" if len(names) > 3 else "")
    when = time.strftime("%b %Y", time.gmtime(last)) if last else ""
    return (f"{base} · {when}" if when else f"{base} (imported)")[:120]


async def _import_commit(items: list, picks: dict) -> dict:
    picks = picks if isinstance(picks, dict) else {}

    def pick(it):
        p = picks.get(it["key"])
        return p if isinstance(p, dict) else {}

    def wanted(it):
        return not it.get("error") and pick(it).get("include", True) is not False

    results, char_ids, painted, held = [], {}, 0, False
    stubs = {}           # speaker name -> the one character made for them in this import
    new_stories = []     # (last message time, story id): the newest get covers

    def res(it, status, **kw):
        results.append({"key": it["key"], "kind": it["kind"], "name": it.get("name"), "status": status, **kw})

    def skip(it):
        res(it, "failed" if it.get("error") else "skipped", error=it.get("error"))

    async def paint(cid):
        nonlocal painted
        if painted < _IMPORT_MAX_PAINT and _auto_art_on():
            painted += 1
            await _art_request("portrait", cid)

    # 1. characters, each with the lorebook from its card (saved first, to link it)
    for it in [i for i in items if i["kind"] == "character"]:
        child = next((w for w in items if w["kind"] == "world" and w.get("parent") == it["key"]), None)
        if not wanted(it):
            skip(it)
            if child:
                skip(child)
            continue
        ch = Character(**copy.deepcopy(it["character"])).model_dump()
        if child and wanted(child):
            book = storage.save_lorebook(copy.deepcopy(child["world"]))
            ch["lorebook_id"] = book["id"]
            res(child, "imported", id=book["id"], link="#/worlds")
        elif child:
            skip(child)
        conflict = it.get("conflict")
        replace = bool(conflict and pick(it).get("replace"))
        old = storage.get_character(conflict["id"]) if replace else None
        if old:          # replace yours in place: its memories, pin, voice and picture stay
            keep = {k: old[k] for k in ("id", "memories", "pinned", "created", "voice_id", "voice_sample") if old.get(k)}
            if not it.get("avatar"):
                keep.update({k: old[k] for k in ("avatar_image", "avatar_v") if old.get(k)})
            ch.update(keep)
        try:
            _enforce_character_rules(ch)
        except HTTPException as e:
            res(it, "failed", error=e.detail)
            continue
        saved = storage.save_character(ch)
        if it.get("avatar") and len(it["avatar"][0]) > MAX_AVATAR_BYTES:
            it["avatar"] = None          # a picture over the avatar limit: paint one instead
        if it.get("avatar"):
            data, ext = it["avatar"]
            saved["avatar_image"] = _save_avatar(saved["id"], data, ext)
            saved["avatar_v"] = int(time.time())
            saved.pop("art_auto", None)
            saved = storage.save_character(saved)
        elif not saved.get("avatar_image"):
            await paint(saved["id"])
        char_ids[it["key"]] = saved["id"]
        res(it, "imported", id=saved["id"], link=f"#/character/{saved['id']}", replaced=bool(old))

    # 2. worlds on their own
    for it in [i for i in items if i["kind"] == "world" and not i.get("parent")]:
        if not wanted(it):
            skip(it)
            continue
        book = storage.save_lorebook(copy.deepcopy(it["world"]))
        res(it, "imported", id=book["id"], link="#/worlds")

    # 3. chats, each with the character(s) it's with
    for it in [i for i in items if i["kind"] == "chat"]:
        if not wanted(it):
            skip(it)
            continue
        if it.get("lantern"):
            obj = copy.deepcopy(it["lantern"])
            if it.get("conflict") and not pick(it).get("replace"):
                obj.pop("id", None)              # keep both: the import becomes a copy
            try:
                saved = _adopt_imported_cover(_save_imported_story(obj))
            except HTTPException as e:
                res(it, "failed", error=e.detail)
                continue
            res(it, "imported", id=saved["id"], link=f"#/story/{saved['id']}")
            if not saved.get("background_image"):
                new_stories.append((float(saved.get("updated") or 0), saved["id"]))
            continue
        chat = it["chat"]
        links = {**(it.get("links") or {}), **{k: v for k, v in (pick(it).get("links") or {}).items()
                                               if isinstance(v, str)}}
        member, made = {}, []
        for sp in chat["speakers"]:
            to, cid = str(links.get(sp) or "new"), None
            if to.startswith("batch:"):
                cid = char_ids.get(to[6:])
            elif to.startswith("char:"):
                c = storage.get_character(to[5:])
                cid = c["id"] if c else None
            if not cid and sp.strip().lower() in stubs:
                cid = stubs[sp.strip().lower()]          # several chats with the same new character
            if not cid:      # "new", or the character it pointed at didn't come over
                first = next((m["content"] for m in chat["messages"]
                              if m["role"] == "assistant" and m.get("speaker") == sp), "")
                stub = Character(name=sp[:120] or "Imported character", greeting=first[:4000]).model_dump()
                stub["tags"] = ["imported"]
                if safety.check_character(stub):
                    stub = Character(name=sp[:120] or "Imported character").model_dump()
                c = storage.save_character(stub)
                await paint(c["id"])
                cid = stubs[sp.strip().lower()] = c["id"]
                made.append(c["name"])
            member[sp] = storage.get_character(cid)
        if not held:     # the person's own words in their old chats, as in a chat here
            mine = "\n".join(m["content"] for m in chat["messages"] if m["role"] == "user")[:200_000]
            held = bool(mine) and not _age_held() and _minor_signal(mine, "imported chat")
        msgs = copy.deepcopy(chat["messages"])
        chars = []
        for sp in chat["speakers"]:
            if member[sp]["id"] not in [c["id"] for c in chars]:
                chars.append(member[sp])
        group = len(chars) > 1
        for m in msgs:
            sp = m.pop("speaker", None)
            if group and m["role"] == "assistant" and sp in member:
                m["char_id"], m["name"] = member[sp]["id"], member[sp]["name"]
        names = [c["name"] for c in chars]
        story = {"title": _import_title(names, chat.get("last")), "model": locked_model() or "",
                 "messages": msgs, "summaries": [], "authors_note": {"text": "", "depth": 4, "role": "system"},
                 "world": chars[0].get("world") or "",
                 "imported": {"from": it["source"], "file": str(it.get("file") or "")[:200],
                              "at": time.time(), "messages": len(msgs)}}
        if group:
            story.update(member_ids=[c["id"] for c in chars], character_name=" & ".join(names[:3]))
        else:
            story.update(character_id=chars[0]["id"], character_name=chars[0]["name"])
        saved = storage.save_story(story)
        res(it, "imported", id=saved["id"], link=f"#/story/{saved['id']}", new_characters=made)
        new_stories.append((float(chat.get("last") or 0), saved["id"]))
    covers = 0
    if new_stories and _auto_art_on():
        for _, sid in sorted(new_stories, reverse=True)[:_IMPORT_MAX_COVERS]:
            await _art_request("cover", sid)
            covers += 1
    return {"ok": True, "results": results, "age_hold": held, "covers": covers,
            "covers_left": max(0, len(new_stories) - covers) if covers else 0}


@app.post("/api/import")
async def import_batch(req: ImportBatchReq):
    """Read files exported from other apps. dry_run: what's inside them;
    otherwise import what the person kept (picks: {key: {include, replace, links}})."""
    if not req.files:
        raise HTTPException(400, "Choose a file to import.")
    if len(req.files) > _IMPORT_MAX_FILES:
        raise HTTPException(400, f"Import up to {_IMPORT_MAX_FILES} files at a time (a zip counts as one).")
    files = []
    for f in req.files:
        try:
            raw = base64.b64decode(f.data_b64 or "", validate=False)
        except (binascii.Error, ValueError):
            raise HTTPException(400, f"Couldn't read {f.name[:80]}.")
        files.append((str(f.name or "file")[:200], raw))
    try:
        items = importers.scan(files)
    except importers.ScanError as e:
        raise HTTPException(400, str(e))
    _import_plan(items)
    if req.dry_run:
        out = []
        for it in items:
            p = importers.preview(it)
            p["conflict"] = it.get("conflict")
            p["links"] = it.get("links")
            out.append(p)
        return {"items": out}
    return await _import_commit(items, req.picks or {})

# --- pre-made roleplay starters ----------------------------------------------

@app.get("/api/starters")
async def get_starters():
    """Curated one-click scenarios shipped with the app (lightweight cards)."""
    return starters.list_starters()


@app.post("/api/starters/{sid}/start")
async def start_starter(sid: str):
    """Copy a starter into the signed-in user's data and open a fresh story."""
    story = starters.instantiate(sid)
    if not story:
        raise HTTPException(404, "Unknown starter.")
    await _art_for_new_story(story)
    return _story_response(storage.get_story(story["id"]) or story)


# --- community sharing center -------------------------------------------------
# Users publish a character (+ its world + items) as a shareable "card" others
# can browse and clone. Cards live in the GLOBAL shared store; cloning copies the
# bundle into the cloning user's own scope. Author handle is the public username —
# never the email. Safety: publishing requires a content-rules confirmation, every
# card can be reported, and admins can hide or remove any card.

MAX_SHARE_TITLE = 100
MAX_SHARE_BLURB = 400


CARD_KINDS = ("character", "world", "rule")


def _card_kind(card: dict) -> str:
    """character (the default, and every card from before kinds), world or rule."""
    kind = card.get("kind")
    return kind if kind in CARD_KINDS else "character"


def _card_preview(card: dict) -> dict:
    """The light preview a card shows in the Community (no full payload)."""
    payload = card.get("payload") or {}
    kind = _card_kind(card)
    if kind == "world":
        w = payload.get("world") or {}
        return {"name": w.get("name") or "", "avatar": "🏰",
                "description": (w.get("description") or w.get("setting") or "")[:300],
                "places": len(payload.get("locations") or []), "items": len(payload.get("items") or []),
                "lore": len(w.get("entries") or [])}
    if kind == "rule":
        r = payload.get("rule") or {}
        return {"name": r.get("name") or "", "avatar": r.get("icon") or rulecards.DEFAULT_ICON,
                "description": (r.get("text") or "")[:rulecards.TEXT_MAX]}
    ch = payload.get("character") or {}
    return {"name": ch.get("name") or "", "avatar": ch.get("avatar") or "🎭",
            "description": (ch.get("description") or "")[:300]}


def _all_text(value) -> str:
    """Every piece of text in a card payload, for the content screen."""
    out: list = []

    def walk(v):
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(value)
    return "\n".join(out)


def _enforce_card_rules(kind: str, payload: dict, nsfw: bool) -> None:
    """Platform rules for a card being shared or downloaded: a character card's
    character passes the character rules, and every word in any card passes the
    adults-only screen (stricter on a card marked 18+)."""
    if kind == "character":
        _enforce_character_rules(payload.get("character") or {})
    why = safety.check_shared_text(_all_text(payload), adult=nsfw)
    if why:
        raise HTTPException(400, why)


def _share_card_public(card: dict, uid: Optional[str]) -> dict:
    """Browse-list view of a published card (no author_uid; light preview only), with
    its stats: stars, downloads, plays and messages, in total and this week."""
    pv = _card_preview(card)
    st = cardstats.public(cardstats.get(card.get("id") or "", card))
    return {
        "id": card.get("id"),
        "kind": _card_kind(card),
        "title": card.get("title") or pv.get("name") or "Untitled",
        "blurb": card.get("blurb") or "",
        "genre": card.get("genre") or "",
        "tags": cardstats.card_tags(card),
        "author": card.get("author") or "anonymous",
        "nsfw": bool(card.get("nsfw")),
        **st,
        "favorites": st["stars"],          # older name for the star count
        "has_world": bool((card.get("payload") or {}).get("world")),
        "preview": pv,
        "created": card.get("created"),
        "mine": bool(uid) and card.get("author_uid") == uid,
    }


def _may_see_nsfw(user: Optional[dict]) -> bool:
    """Maturity gate: only an admin-approved (content_allowed) account — or the admin —
    ever receives 18+ cards; everyone else can't surface them at all, regardless of the
    client's "show 18+" toggle. An account held for saying it's under 18 gets none,
    whatever its approval says."""
    return bool(user and ((user.get("content_allowed") and not auth.age_held(user))
                          or user.get("role") == "admin"))


def _visible_cards(user: Optional[dict]) -> list[dict]:
    """Published, non-hidden cards this viewer may see (see _may_see_nsfw)."""
    may_see_nsfw = _may_see_nsfw(user)
    return [c for c in storage.shared_list("cards")
            if not c.get("hidden") and (may_see_nsfw or not c.get("nsfw"))]


def _notify_followers_new_card(author: Optional[dict], card: dict) -> int:
    """Following is subscribing: tell each follower about this creator's new card. Not
    while one about this creator is still unread (no pile-ups), not across a block, not
    to suspended accounts, and an 18+ card only reaches followers who may see it."""
    if not author or not author.get("id"):
        return 0
    aid, name = author["id"], author.get("username") or ""
    fans = social.followers(aid)
    if not fans or not name:
        return 0
    unread = {n.get("uid") for n in storage.account_list("notifications")
              if n.get("kind") == "new_card" and n.get("actor") == name and not n.get("read")}
    sent = 0
    for fid in fans:
        if fid in unread or social.blocked_between(fid, aid):
            continue
        fan = auth.get_user(fid)
        if not fan or fan.get("suspended") or (card.get("nsfw") and not _may_see_nsfw(fan)):
            continue
        what = {"world": "a world: ", "rule": "a rule card: "}.get(_card_kind(card), "")
        social.notify(fid, "new_card", name, f"@{name} shared {what}“{card.get('title') or 'a new card'}”",
                      card.get("id"))
        sent += 1
    return sent


@app.get("/api/share")
async def api_share_list(request: Request):
    """Every published card this viewer may see, top of all time first."""
    user = auth.user_for_request(request)
    uid = user.get("id") if user else None
    following = set(social.following(uid)) if uid else set()
    out = [{**_share_card_public(c, uid), "followed": c.get("author_uid") in following}
           for c in _visible_cards(user)]
    out.sort(key=lambda c: (c["score_all"], c.get("created") or 0), reverse=True)
    return out


@app.get("/api/share/creators")
async def api_share_creators(request: Request, period: str = "week"):
    """Top creators by what their cards earned (this week, or all time): stars,
    downloads, plays and messages, scored like the cards. Private profiles and anyone
    on either side of a block are left out."""
    user = auth.user_for_request(request)
    vid = user.get("id") if user else None
    week = period != "all"
    tally: dict = {}
    for c in _visible_cards(user):
        tid = c.get("author_uid")
        if not tid or not c.get("author"):
            continue
        st = cardstats.get(c.get("id") or "", c)
        counts = cardstats.week(st) if week else {f: int(st.get(f) or 0) for f in cardstats.FIELDS}
        row = tally.setdefault(tid, {"username": c.get("author"), "cards": 0,
                                     **{f: 0 for f in cardstats.FIELDS}})
        row["cards"] += 1
        for f in cardstats.FIELDS:
            row[f] += int(counts.get(f) or 0)
    rows = []
    for tid, row in tally.items():
        row["score"] = cardstats.score(row)
        if row["score"] <= 0:
            continue
        target = auth.get_user(tid) if auth.accounts_enabled() else None
        if target and (target.get("profile_hidden") or (vid and social.blocked_between(vid, tid))):
            continue
        row["photo"] = (target or {}).get("avatar_image") or None
        rows.append(row)
    rows.sort(key=lambda r: (r["score"], r["stars"]), reverse=True)
    for i, row in enumerate(rows[:10], 1):
        row["rank"] = i
    return {"period": "week" if week else "all", "creators": rows[:10]}


def _share_source(req: ShareReq) -> tuple:
    """(kind, payload) for what's being shared; 404 when it isn't one of yours."""
    picked = [k for k, v in (("character", req.character_id), ("world", req.world_id),
                             ("rule", req.rulecard_id)) if (v or "").strip()]
    if len(picked) != 1:
        raise HTTPException(400, "Pick one character, world or rule card to share.")
    kind = picked[0]
    if kind == "character":
        payload = sharing.build_payload(req.character_id)
        if not payload:
            raise HTTPException(404, "Character not found.")
    elif kind == "world":
        payload = sharing.build_world_payload(req.world_id)
        if not payload:
            raise HTTPException(404, "World not found.")
    else:
        rc = rulecards.find(req.rulecard_id)
        if not rc or rc.get("builtin"):            # the built-in deck is everyone's already
            raise HTTPException(404, "Rule card not found.")
        payload = sharing.build_rule_payload(rc)
    return kind, payload


@app.post("/api/share")
async def api_share_publish(req: ShareReq, request: Request):
    """Publish one of your characters (+ world + places + items), worlds (+ places +
    items) or rule cards as a community card."""
    if not req.confirm:
        raise HTTPException(400, "Please confirm the content rules before publishing.")
    title = (req.title or "").strip()[:MAX_SHARE_TITLE]
    if not title:
        raise HTTPException(400, "Give your card a title.")
    kind, payload = _share_source(req)
    _enforce_card_rules(kind, payload, bool(req.nsfw))
    # Cap the published blob so nobody can share a giant card that bloats every
    # cloner's storage. A normal character + world + items is a few KB.
    if len(json.dumps(payload)) > 300_000:
        raise HTTPException(413, "This is too large to share (max ~300 KB).")
    user = auth.user_for_request(request)
    cid = storage.new_id()
    now = time.time()
    tags = (cardstats.clean_tags(req.tags) if req.tags is not None
            else cardstats.card_tags({"payload": payload}))
    storage.shared_save("cards", cid, {
        "id": cid,
        "kind": kind,
        "title": title,
        "blurb": (req.blurb or "").strip()[:MAX_SHARE_BLURB],
        "genre": (req.genre or "").strip()[:40],
        "tags": tags,
        "nsfw": bool(req.nsfw),
        "author": (user.get("username") if user else "") or "anonymous",
        "author_uid": user.get("id") if user else None,
        "payload": payload,
        "clones": 0,
        "reports": 0,
        "hidden": False,
        "created": now,
        "updated": now,
    })
    try:
        _notify_followers_new_card(user, storage.shared_get("cards", cid) or {})
    except Exception:
        pass                                  # a notification must never block publishing
    return {"ok": True, "id": cid}


@app.post("/api/share/{cid}/clone")
async def api_share_clone(cid: str, request: Request):
    """Copy a published card into your own account."""
    card = storage.shared_get("cards", cid)
    if not card or card.get("hidden"):
        raise HTTPException(404, "Card not found.")
    if card.get("nsfw") and auth.accounts_enabled():
        # Same maturity gate as the list: an 18+ card is invisible to an account
        # that isn't approved (or is held for saying it's under 18).
        me = auth.user_for_request(request)
        if not (me and ((me.get("content_allowed") and not auth.age_held(me)) or me.get("role") == "admin")):
            raise HTTPException(404, "Card not found.")
    kind, payload = _card_kind(card), card.get("payload") or {}
    _enforce_card_rules(kind, payload, bool(card.get("nsfw")))
    if kind == "world":
        created = sharing.clone_world(payload, from_card=cid)
        if not created:
            raise HTTPException(400, "This card has no usable world.")
        out = {"ok": True, "kind": "world", "world_id": created["id"], "name": created.get("name", "")}
    elif kind == "rule":
        deck = storage.list_rulecards()
        if len(deck) >= rulecards.MAX_CARDS and not any(c.get("from_card") == cid for c in deck):
            raise HTTPException(400, f"Your deck is full ({rulecards.MAX_CARDS} cards). Delete one first.")
        created = sharing.clone_rule(payload, from_card=cid, nsfw=bool(card.get("nsfw")))
        if not created:
            raise HTTPException(400, "This card has no rule on it.")
        out = {"ok": True, "kind": "rule", "rulecard_id": created["id"], "name": created.get("name", "")}
    else:
        created = sharing.clone_payload(payload, from_card=cid)
        if not created:
            raise HTTPException(400, "This card has no usable character.")
        out = {"ok": True, "kind": "character", "character_id": created["id"], "name": created.get("name", "")}
    user = auth.user_for_request(request)
    cardstats.bump(cid, "clones", 1, uid=(user or {}).get("id") or storage.get_scope() or None)
    author = card.get("author_uid")
    if user and author and author != user["id"]:
        verb = {"world": "downloaded your world", "rule": "added your rule card"}.get(kind, "cloned your")
        social.notify(author, "clone", user["username"],
                      f"@{user['username']} {verb} “{card.get('title') or 'card'}”", cid)
    return out


@app.delete("/api/share/{cid}")
async def api_share_unpublish(cid: str, request: Request):
    """Remove a card — allowed for its author or an admin."""
    card = storage.shared_get("cards", cid)
    if not card:
        raise HTTPException(404, "Card not found.")
    user = auth.user_for_request(request)
    is_admin = bool(user and user.get("role") == "admin")
    is_author = bool(user and card.get("author_uid") and card.get("author_uid") == user.get("id"))
    if not (is_admin or is_author):
        raise HTTPException(403, "You can only unpublish your own cards.")
    storage.shared_delete("cards", cid)
    cardstats.delete(cid)
    return {"ok": True}


@app.post("/api/share/{cid}/report")
async def api_share_report(cid: str, req: ReportReq, request: Request):
    """Flag a card for the operator to review."""
    card = storage.shared_get("cards", cid)
    if not card:
        raise HTTPException(404, "Card not found.")
    user = auth.user_for_request(request)
    if _spam_limited("report", (user.get("id") if user else _client_ip(request)), 15):
        raise HTTPException(429, "You've sent a lot of reports — try again later.")
    rid = storage.new_id()
    storage.shared_save("reports", rid, {
        "id": rid, "card_id": cid, "card_title": card.get("title"),
        "reason": (req.reason or "").strip()[:1000],
        "by": (user.get("username") if user else None),
        "created": time.time(),
    })
    card["reports"] = int(card.get("reports") or 0) + 1
    storage.shared_save("cards", cid, card)
    return {"ok": True}


# --- Rule cards: a deck of cards that change how a world works, played into stories ---

def _rulecard_from(req: RuleCardReq) -> dict:
    card = rulecards.clean(req.model_dump())
    if not card["name"]:
        raise HTTPException(400, "Give the card a name.")
    if not card["text"]:
        raise HTTPException(400, "Write what the card changes about the world.")
    why = safety.check_shared_text("\n".join([card["name"], card["text"], *card["tags"]]), adult=card["nsfw"])
    if why:
        raise HTTPException(400, why)
    return card


@app.get("/api/rulecards")
async def api_rulecards():
    """The deck: the built-in cards, then your own (made or downloaded)."""
    return rulecards.deck()


@app.post("/api/rulecards")
async def api_rulecard_create(req: RuleCardReq):
    if len(storage.list_rulecards()) >= rulecards.MAX_CARDS:
        raise HTTPException(400, f"Your deck is full ({rulecards.MAX_CARDS} cards). Delete one first.")
    return storage.save_rulecard(_rulecard_from(req))


@app.put("/api/rulecards/{rid}")
async def api_rulecard_update(rid: str, req: RuleCardReq):
    have = storage.get_rulecard(rid) if storage.is_safe_id(rid) else None
    if not have:
        raise HTTPException(404, "Rule card not found.")
    return storage.save_rulecard({**have, **_rulecard_from(req), "id": rid})


@app.delete("/api/rulecards/{rid}")
async def api_rulecard_delete(rid: str):
    if not (storage.is_safe_id(rid) and storage.delete_rulecard(rid)):
        raise HTTPException(404, "Rule card not found.")
    return {"ok": True}


@app.post("/api/stories/{sid}/rules")
async def api_story_play_rule(sid: str, req: PlayRuleReq):
    """Play a rule card into a story: it shapes every reply until it's lifted."""
    card = rulecards.find(req.card_id)
    if not card:
        raise HTTPException(404, "Rule card not found.")
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        try:
            entry = rulecards.play(story, card)
        except ValueError as e:
            raise HTTPException(400, str(e))
        storage.save_story(story)
    if entry.get("from_card"):                    # a downloaded card: a play for it
        try:
            cardstats.note_play(entry["from_card"], storage.get_scope() or None)
        except Exception:
            pass
    return _story_response(story)


@app.delete("/api/stories/{sid}/rules/{play_id}")
async def api_story_lift_rule(sid: str, play_id: str):
    """Lift a rule card: the world goes back to its usual rules."""
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        if not rulecards.lift(story, play_id):
            raise HTTPException(404, "That card isn't in play.")
        storage.save_story(story)
    return _story_response(story)


@app.get("/api/admin/share")
async def api_admin_share(request: Request):
    """Every card incl. hidden ones, worst-reported first, plus the report log."""
    _require_admin(request)
    cards_ = sorted(storage.shared_list("cards"),
                    key=lambda c: (int(c.get("reports") or 0), c.get("created") or 0), reverse=True)
    out = []
    for c in cards_:
        ch = {"name": _card_preview(c).get("name") or ""}
        out.append({"id": c.get("id"), "kind": _card_kind(c), "title": c.get("title"), "author": c.get("author"),
                    "nsfw": bool(c.get("nsfw")), "hidden": bool(c.get("hidden")),
                    "clones": int(cardstats.get(c.get("id") or "", c).get("clones") or 0),
                    "reports": int(c.get("reports") or 0),
                    "char_name": ch.get("name", ""), "created": c.get("created")})
    return {"cards": out, "reports": storage.shared_list("reports")}


@app.post("/api/admin/share/{cid}/hide")
async def api_admin_share_hide(cid: str, request: Request):
    """Toggle a card's hidden flag (hidden cards vanish from browse + clone)."""
    _require_admin(request)
    card = storage.shared_get("cards", cid)
    if not card:
        raise HTTPException(404, "Card not found.")
    card["hidden"] = not bool(card.get("hidden"))
    storage.shared_save("cards", cid, card)
    return {"ok": True, "hidden": card["hidden"]}


# --- profiles & social (the account / profile page) ---------------------------
# Full social layer: a public (signed-in-only) profile per user with photo, bio,
# follower/following graph, favorites (own stories + community cards), and the
# "interactions" engagement stat. Safety baseline: a hidden-profile toggle and a
# per-user block that severs follows and hides the profile from the blocked user.

def _mini_user(u: dict, viewer_uid: Optional[str]) -> dict:
    """Compact user card for follower/following lists."""
    return {
        "username": u.get("username"),
        "display_name": u.get("display_name") or u.get("username"),
        "photo": u.get("avatar_image"),
        "is_me": viewer_uid == u.get("id"),
        "is_following": bool(viewer_uid and viewer_uid != u.get("id")
                             and social.is_following(viewer_uid, u.get("id"))),
    }


def _profile_view(target: dict, viewer: dict) -> dict:
    """The profile payload for `viewer` looking at `target` (may be themselves)."""
    tid, vid = target.get("id"), viewer.get("id")
    is_me = (tid == vid)
    # Privacy gate: a hidden profile (not your own) or a block either way → a
    # minimal view, so the UI can show "this profile is private/unavailable".
    if not is_me and (target.get("profile_hidden") or social.blocked_between(vid, tid)):
        return {"username": target.get("username"),
                "display_name": target.get("display_name") or target.get("username"),
                "hidden": True, "is_me": False,
                "blocked_by_me": social.is_blocked(vid, tid)}

    with storage.using_scope(tid):
        n_stories = len(storage.list_stories())
        n_chars = len(storage.list_characters())
    # The same 18+ gate as the Community page: a profile mustn't show the viewer cards
    # they couldn't see there (your own are always yours to see).
    nsfw_ok = is_me or _may_see_nsfw(viewer)
    pub = [c for c in social.published_cards(tid) if nsfw_ok or not c.get("nsfw")]
    fav_cards = []
    for ref in social.favorite_refs(tid, "card"):
        c = storage.shared_get("cards", ref)
        if c and not c.get("hidden") and (nsfw_ok or not c.get("nsfw")):
            fav_cards.append(_share_card_public(c, vid))

    view = {
        "username": target.get("username"),
        "display_name": target.get("display_name") or target.get("username"),
        "bio": target.get("bio", ""),
        "photo": target.get("avatar_image"),
        "role": target.get("role", "user"),
        "created": target.get("created"),
        "hidden": False,
        "is_me": is_me,
        "profile_hidden": bool(target.get("profile_hidden")),
        "is_following": (not is_me) and social.is_following(vid, tid),
        "follows_me": (not is_me) and social.is_following(tid, vid),
        "blocked_by_me": (not is_me) and social.is_blocked(vid, tid),
        "counts": {
            "followers": len(social.followers(tid)),
            "following": len(social.following(tid)),
            "interactions": social.interactions_received(tid),
            "stories": n_stories,
            "messages": social.messages_sent(tid),
            "characters": n_chars,
            "published": len(pub),
        },
        "earned": social.card_totals(tid),       # what their cards earned: stars, downloads, plays
        "published": [_share_card_public(c, vid) for c in pub],
        "favorites_cards": fav_cards,
    }
    # Favorited OWN stories are private — shown only to the owner (scope is theirs).
    if is_me:
        favs = []
        for ref in social.favorite_refs(tid, "story"):
            s = storage.get_story(ref)
            if s:
                favs.append({"id": s.get("id"), "title": s.get("title", "Untitled")})
        view["favorites_stories"] = favs
    return view


def _follow_list(username: str, request: Request, which: str) -> dict:
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    tid = target["id"]
    if tid != me["id"] and (target.get("profile_hidden") or social.blocked_between(me["id"], tid)):
        raise HTTPException(404, "User not found.")
    ids = social.followers(tid) if which == "followers" else social.following(tid)
    out = []
    for uid in ids:
        u = auth.get_user(uid)
        if u and not social.blocked_between(me["id"], uid):
            out.append(_mini_user(u, me["id"]))
    return {"users": out}


@app.get("/api/profile")
async def api_my_profile(request: Request):
    me = _require_user(request)
    return _profile_view(me, me)


@app.put("/api/profile")
async def api_edit_profile(req: ProfileEditReq, request: Request):
    me = _require_user(request)
    auth.set_profile(me["id"], display_name=req.display_name, bio=req.bio, hidden=req.hidden)
    if req.bio:
        _minor_signal(req.bio, "bio", user=me)   # "16 | she/her" — safety floor
    return {"ok": True, "user": auth.public_user(auth.get_user(me["id"]))}


@app.post("/api/account/password")
async def api_change_password(req: ChangePwReq, request: Request, response: Response):
    me = _require_user(request)
    ok, err = auth.change_password(me["id"], req.current, req.new)
    if not ok:
        raise HTTPException(400, err)
    # Changing the password signs out every session, then re-issues one for THIS
    # device so the person stays logged in here but is logged out elsewhere.
    auth.destroy_user_sessions(me["id"])
    _set_session_cookie(response, auth.create_session(me["id"]))
    return {"ok": True}


class PrefsReq(BaseModel):
    model_config = ConfigDict(extra="allow")


@app.get("/api/prefs")
async def api_get_prefs(request: Request):
    """Content & limits and discretion settings, plus what the account's approval
    allows (an unapproved account stays non-explicit whatever it picks)."""
    allowed, held = _content_allowed(), _age_held()
    p = userprefs.get()
    return dict(p, content_allowed=allowed, age_hold=held,
                effective_intensity=userprefs.effective_intensity(p["intensity"], allowed, held))


@app.put("/api/prefs")
async def api_put_prefs(req: PrefsReq):
    patch = req.model_dump()
    for k in userprefs.LIST_KEYS:
        v = patch.get(k)
        if v is not None and len(json.dumps(v)) > context.LIMITS_MAX_CHARS * 2:
            raise HTTPException(400, "That list is too long.")
    try:
        p = userprefs.update(patch)
    except ValueError as e:
        raise HTTPException(400, str(e))
    allowed, held = _content_allowed(), _age_held()
    return dict(p, content_allowed=allowed, age_hold=held,
                effective_intensity=userprefs.effective_intensity(p["intensity"], allowed, held))


class LockSetReq(BaseModel):
    pin: str
    password: str
    idle: Optional[int] = None


class LockIdleReq(BaseModel):
    idle: int


class LockPinReq(BaseModel):
    pin: str


class PasswordOnlyReq(BaseModel):
    password: str


def _lock_user(request: Request) -> dict:
    if not auth.accounts_enabled():
        raise HTTPException(400, "The app lock needs accounts.")
    return _require_user(request)


@app.get("/api/lock")
async def api_lock_get(request: Request):
    return auth.lock_info(_lock_user(request))


@app.post("/api/lock")
async def api_lock_set(req: LockSetReq, request: Request):
    """Turn the app lock on (or change the PIN). Needs the account password."""
    me = _lock_user(request)
    ok, err = auth.set_lock(me["id"], req.pin, req.password, req.idle)
    if not ok:
        raise HTTPException(400, err)
    return auth.lock_info(auth.get_user(me["id"]))


@app.put("/api/lock")
async def api_lock_idle(req: LockIdleReq, request: Request):
    me = _lock_user(request)
    ok, err = auth.set_lock_idle(me["id"], req.idle)
    if not ok:
        raise HTTPException(400, err)
    return auth.lock_info(auth.get_user(me["id"]))


@app.post("/api/lock/disable")
async def api_lock_disable(req: PasswordOnlyReq, request: Request):
    me = _lock_user(request)
    ok, err = auth.clear_lock(me["id"], req.password)
    if not ok:
        raise HTTPException(400, err)
    return auth.lock_info(auth.get_user(me["id"]))


@app.post("/api/lock/engage")
async def api_lock_engage(request: Request):
    """Lock this session now (idle timer, panic key, or the lock button)."""
    me = _lock_user(request)
    if not auth.lock_info(me)["enabled"]:
        return {"ok": True, "locked": False}
    auth.lock_session(request.cookies.get(auth.COOKIE))
    return {"ok": True, "locked": True}


@app.post("/api/lock/unlock")
async def api_lock_unlock(req: LockPinReq, request: Request):
    me = _lock_user(request)
    sid = request.cookies.get(auth.COOKIE)
    ok, err, status = auth.unlock_session(sid, me, req.pin)
    if not ok:
        if status == 401:              # too many wrong PINs: this session is gone
            out = JSONResponse({"detail": err, "signed_out": True}, status_code=401)
            out.delete_cookie(auth.COOKIE, path="/")
            return out
        raise HTTPException(status, err)
    return {"ok": True, "user": auth.public_user(me)}


class DeleteAccountReq(BaseModel):
    password: str
    confirm: str = ""


@app.post("/api/account/delete")
async def api_delete_account(req: DeleteAccountReq, request: Request, response: Response):
    """Delete this account and everything it owns, for good: stories, characters,
    worlds, memories, images, voices, settings, published cards, follows and
    favorites. Safety records (moderation reports, refused image requests) stay."""
    if not auth.accounts_enabled():
        raise HTTPException(400, "Accounts aren't on, so there's no account to delete.")
    me = _require_user(request)
    if (req.confirm or "").strip().upper() != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm.")
    if not auth.verify_password(req.password or "", me.get("salt", ""), me.get("password_hash", "")):
        raise HTTPException(400, "That password isn't right.")
    if me.get("role") == "admin" and not any(
            u.get("role") == "admin" and u.get("id") != me["id"] and not u.get("suspended")
            for u in auth.list_users()):
        raise HTTPException(400, "You're the only admin, so this account can't be deleted. "
                                 "Make another account an admin first.")
    uid = me["id"]
    social.purge_user(uid, me.get("username", ""))
    storage.purge_scope(uid)
    storage.delete_profile_photo(uid)
    auth.delete_user(uid)
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.post("/api/profile/photo")
async def api_profile_photo(req: AvatarReq, request: Request):
    me = _require_user(request)
    ext = (req.ext or "png").lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in _IMG_EXTS:
        raise HTTPException(400, "Unsupported image type")
    try:
        raw = base64.b64decode(req.data_b64)
    except Exception:
        raise HTTPException(400, "Could not decode the image.")
    if len(raw) > MAX_AVATAR_BYTES:
        raise HTTPException(400, "Image is too large.")
    name = storage.save_profile_photo(me["id"], raw, ext)
    if not name:
        raise HTTPException(400, "Could not save the photo.")
    auth.set_avatar(me["id"], f"/pfp/{name}")
    return {"ok": True, "photo": f"/pfp/{name}", "user": auth.public_user(auth.get_user(me["id"]))}


@app.delete("/api/profile/photo")
async def api_profile_photo_clear(request: Request):
    me = _require_user(request)
    storage.delete_profile_photo(me["id"])
    auth.set_avatar(me["id"], None)
    return {"ok": True, "user": auth.public_user(auth.get_user(me["id"]))}


@app.get("/api/users")
async def api_search_users(request: Request, q: str = ""):
    """Find people to follow. Empty q → suggestions (most-followed). Matches
    username or display name. Skips yourself, hidden profiles, and blocks."""
    me = _require_user(request)
    vid = me["id"]
    query = (q or "").strip().lower()
    out = []
    for u in auth.list_users():
        uid = u.get("id")
        if not uid or uid == vid or u.get("profile_hidden") or u.get("suspended"):
            continue
        if social.blocked_between(vid, uid):
            continue
        if query and query not in (u.get("username") or "").lower() \
                and query not in (u.get("display_name") or "").lower():
            continue
        row = _mini_user(u, vid)
        row["followers"] = len(social.followers(uid))
        out.append(row)
    if query:
        out.sort(key=lambda x: (x.get("username") or "").lower())
    else:  # browsing with no query → surface the most-followed first
        out.sort(key=lambda x: x.get("followers", 0), reverse=True)
    return {"users": out[:30]}


@app.get("/api/users/{username}")
async def api_user_profile(username: str, request: Request):
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    return _profile_view(target, me)


@app.get("/api/users/{username}/followers")
async def api_user_followers(username: str, request: Request):
    return _follow_list(username, request, "followers")


@app.get("/api/users/{username}/following")
async def api_user_following(username: str, request: Request):
    return _follow_list(username, request, "following")


@app.post("/api/users/{username}/follow")
async def api_follow(username: str, request: Request):
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    if target["id"] == me["id"]:
        raise HTTPException(400, "You can't follow yourself.")
    if _spam_limited("follow", me["id"], 40):
        raise HTTPException(429, "You're following very fast — give it a minute.")
    already = social.is_following(me["id"], target["id"])
    if not social.follow(me["id"], target["id"]):
        raise HTTPException(400, "Can't follow this user.")
    if not already:
        social.notify(target["id"], "follow", me["username"], f"@{me['username']} followed you")
    return {"ok": True, "following": True, "followers": len(social.followers(target["id"]))}


@app.delete("/api/users/{username}/follow")
async def api_unfollow(username: str, request: Request):
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    social.unfollow(me["id"], target["id"])
    return {"ok": True, "following": False, "followers": len(social.followers(target["id"]))}


@app.post("/api/users/{username}/block")
async def api_block(username: str, request: Request):
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    if target["id"] == me["id"]:
        raise HTTPException(400, "You can't block yourself.")
    social.block(me["id"], target["id"])
    return {"ok": True, "blocked": True}


@app.delete("/api/users/{username}/block")
async def api_unblock(username: str, request: Request):
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    social.unblock(me["id"], target["id"])
    return {"ok": True, "blocked": False}


@app.post("/api/users/{username}/report")
async def api_report_user(username: str, req: ReportReq, request: Request):
    """Flag a user/profile for the operator to review."""
    me = _require_user(request)
    target = auth.find_user_by_username(username)
    if not target:
        raise HTTPException(404, "User not found.")
    if target["id"] == me["id"]:
        raise HTTPException(400, "You can't report yourself.")
    if _spam_limited("report", me["id"], 15):
        raise HTTPException(429, "You've sent a lot of reports — try again later.")
    rid = storage.new_id()
    storage.shared_save("user_reports", rid, {
        "id": rid, "target_uid": target["id"], "target_username": target.get("username"),
        "reason": (req.reason or "").strip()[:1000], "by": me.get("username"),
        "created": time.time()})
    return {"ok": True}


@app.get("/api/admin/user-reports")
async def api_admin_user_reports(request: Request):
    _require_admin(request)
    reps = sorted(storage.shared_list("user_reports"), key=lambda r: r.get("created", 0), reverse=True)
    return {"reports": reps}


@app.get("/api/favorites")
async def api_favorites(request: Request):
    me = _require_user(request)
    cards_, stories_, refs = [], [], []
    for f in social.list_favorites(me["id"]):
        kind, ref = f.get("kind"), f.get("ref_id")
        refs.append(f"{kind}:{ref}")
        if kind == "card":
            c = storage.shared_get("cards", ref)
            if c and not c.get("hidden"):
                cards_.append(_share_card_public(c, me["id"]))
        elif kind == "story":
            s = storage.get_story(ref)
            if s:
                stories_.append({"id": s.get("id"), "title": s.get("title", "Untitled")})
    return {"cards": cards_, "stories": stories_, "refs": refs}


@app.post("/api/favorites")
async def api_favorite_add(req: FavoriteReq, request: Request):
    me = _require_user(request)
    kind = (req.kind or "").strip()
    ref = (req.ref_id or "").strip()
    if kind not in social.FAV_KINDS:
        raise HTTPException(400, "Unknown favorite type.")
    if kind == "card":
        c = storage.shared_get("cards", ref)
        if not c or c.get("hidden"):
            raise HTTPException(404, "Card not found.")
    else:  # a story must be your own (stories are per-user scoped)
        if not storage.get_story(ref):
            raise HTTPException(404, "Story not found.")
    was = social.is_favorite(me["id"], kind, ref)
    if not social.add_favorite(me["id"], kind, ref):
        raise HTTPException(400, "Could not add favorite.")
    if not was and kind == "card":
        author = c.get("author_uid")
        if author and author != me["id"]:
            social.notify(author, "favorite", me["username"],
                          f"@{me['username']} favorited your “{c.get('title') or 'card'}”", ref)
    return {"ok": True, "faved": True}


@app.delete("/api/favorites/{kind}/{ref_id}")
async def api_favorite_remove(kind: str, ref_id: str, request: Request):
    me = _require_user(request)
    social.remove_favorite(me["id"], kind, ref_id)
    return {"ok": True, "faved": False}


@app.get("/api/notifications")
async def api_notifications(request: Request):
    me = _require_user(request)
    return {"items": social.notifications(me["id"])[:50], "unread": social.unread_count(me["id"])}


@app.post("/api/notifications/read")
async def api_notifications_read(request: Request):
    me = _require_user(request)
    social.mark_all_read(me["id"])
    return {"ok": True}


_EXPORT_README = """LANTERN — everything you've made, in one download.

transcripts/   every story as a readable transcript (Markdown)
memories/      what each character remembers, by story (Markdown)
stories/       every story in full, as JSON (messages, memories, bond, goals, limits)
characters/    your characters (JSON), with their lasting memories
lorebooks/ personas/ items/ groups/ locations/   your worlds and the rest (JSON)
gallery/ + images/       images you generated, with their prompts
avatars/ backgrounds/    portraits and scene art
voices/ + voicelib/      cloned voice samples and your voice library
vectors/                 the long-term recall index (a cache LANTERN can rebuild)
preferences.json         your Content & limits and discretion settings
account.json             your profile (never your password or PIN)
"""


def _safe_file(name: str, fallback: str) -> str:
    out = re.sub(r"[^\w\- .]+", "", str(name or "")).strip()[:60].strip(" .")
    return out or fallback


def _memories_md(char: dict, stories: list) -> str:
    name = char.get("name") or "Character"
    out = [f"# What {name} remembers", ""]
    lasting = char.get("memories") or []
    if lasting:
        out += ["## In every story", ""]
        out += [f"- {'📌 ' if m.get('pinned') else ''}{(m.get('text') or '').strip()}" for m in lasting]
        out.append("")
    for st in stories:
        mems = st.get("memories") or []
        if mems:
            out += [f"## {st.get('title') or 'Untitled'}", ""]
            out += [f"- {'📌 ' if m.get('pinned') else ''}{(m.get('text') or '').strip()}" for m in mems]
            out.append("")
    if len(out) == 2:
        out.append("_Nothing yet._")
    return "\n".join(out)


@app.get("/api/backup")
async def backup(request: Request):
    """Export everything: one zip of every record you own (stories, characters,
    worlds, memories, settings) plus your media (portraits, images, voices), with
    readable transcripts and memory notes — so nothing is locked in, and a lost
    container never loses saves. Always scoped to the signed-in account."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", _EXPORT_README)
        # Documents (SQLite) — one JSON per record, grouped by store.
        for base in (storage.CHAR_DIR, storage.STORY_DIR, storage.LORE_DIR,
                     storage.PERSONA_DIR, storage.ITEM_DIR, storage.GROUP_DIR,
                     storage.LOCATION_DIR, storage.SAMPLER_DIR, storage.VOICELIB_DIR,
                     storage.GALLERY_DIR, storage.RULECARD_DIR):
            for doc in storage.all_docs(base):   # scoped to the signed-in user
                oid = doc.get("id")
                if oid:
                    z.writestr(f"{base.name}/{oid}.json",
                               json.dumps(doc, ensure_ascii=False, indent=2))
        # Readable copies: transcripts, and each character's memories by story.
        stories = [st for st in storage.all_docs(storage.STORY_DIR) if st.get("id")]
        used = set()
        for st in stories:
            fn = _safe_file(st.get("title"), "story")
            if fn.lower() in used:
                fn = f"{fn} ({st['id'][:6]})"
            used.add(fn.lower())
            z.writestr(f"transcripts/{fn}.md", _transcript_md(st))
        used = set()
        for ch in storage.all_docs(storage.CHAR_DIR):
            cid = ch.get("id")
            if not cid:
                continue
            mine = [st for st in stories
                    if st.get("character_id") == cid or cid in (st.get("member_ids") or [])]
            fn = _safe_file(ch.get("name"), "character")
            if fn.lower() in used:
                fn = f"{fn} ({cid[:6]})"
            used.add(fn.lower())
            z.writestr(f"memories/{fn}.md", _memories_md(ch, mine))
        z.writestr("preferences.json", json.dumps(userprefs.get(), ensure_ascii=False, indent=2))
        user = auth.user_for_request(request) if auth.accounts_enabled() else None
        if user:
            prof = auth.public_user(user) or {}
            prof.update({k: user.get(k) for k in ("created", "terms_version", "terms_agreed_at") if user.get(k)})
            z.writestr("account.json", json.dumps(prof, ensure_ascii=False, indent=2))
        # Media + vector caches still live on disk.
        for base in (storage.AVATAR_DIR, storage.BG_DIR, storage.VOICES_DIR,
                     storage.IMAGES_DIR, storage.VEC_DIR):
            d = storage.scoped_dir(base)   # the signed-in user's data in accounts mode
            if not d.exists():
                continue
            for f in d.rglob("*"):
                if f.is_file():
                    z.write(f, arcname=f"{base.name}/{f.relative_to(d)}")
    stamp = time.strftime("%Y-%m-%d")
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="lantern-export-{stamp}.zip"'})


def _story_characters(story: dict) -> list[dict]:
    ids = [story.get("character_id")] + list(story.get("member_ids") or [])
    return [c for c in (storage.get_character(i) for i in ids if i) if c]


def _count_card_play(story: dict) -> None:
    """A story started with a character or in a world someone downloaded from the Community."""
    try:
        uid = storage.get_scope() or None
        book = _resolve_actors(story)[2]
        for cid in cardstats.card_ids_for(_story_characters(story) + [book or {}]):
            cardstats.note_play(cid, uid)
    except Exception:
        pass                                 # stats must never break starting a story


@app.post("/api/stories")
async def create_story(story: StoryCreate):
    data = story.model_dump()
    # Normalize the seeded greeting into the swipe-aware message shape.
    for m in data.get("messages", []):
        if m.get("role") == "assistant" and "swipes" not in m:
            m["swipes"] = [m.get("content", "")]
            m["swipe_id"] = 0
    data.setdefault("summaries", [])
    data.setdefault("authors_note", {"text": "", "depth": 4, "role": "system"})
    saved = storage.save_story(data)
    _count_card_play(saved)                  # community stats: a play for its card(s)
    await _art_for_new_story(saved)          # a cover in the house style
    return _story_response(storage.get_story(saved["id"]) or saved)


@app.delete("/api/stories/{sid}")
async def remove_story(sid: str):
    if not storage.delete_story(sid):
        raise HTTPException(404, "Story not found")
    _story_locks.pop(sid, None)  # don't leak the per-story lock
    return {"ok": True}


@app.put("/api/stories/{sid}/meta")
async def update_story_meta(sid: str, meta: StoryMeta):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        # exclude_unset so a client can explicitly clear persona_id/lorebook_id
        # (sent as null) while omitted fields stay untouched.
        patch = meta.model_dump(exclude_unset=True)
        for k in ("lines", "veils", "ask_first"):
            if k in patch:
                patch[k] = (patch[k] or "").strip()
                if len(patch[k]) > context.LIMITS_MAX_CHARS:
                    label = "ask-first list" if k == "ask_first" else k
                    raise HTTPException(400, f"Keep the story's {label} under {context.LIMITS_MAX_CHARS} characters.")
        if "intensity" in patch:
            patch["intensity"] = (patch["intensity"] or "").strip()
            if patch["intensity"] and patch["intensity"] not in userprefs.INTENSITIES:
                raise HTTPException(400, "Intensity must be fade, suggestive or explicit.")
        if "pacing" in patch:
            patch["pacing"] = (patch["pacing"] or "").strip()
            if patch["pacing"] and patch["pacing"] not in userprefs.PACINGS:
                raise HTTPException(400, "Pacing must be slow, natural or fast.")
        if "off_record" in patch:
            patch["off_record"] = bool(patch["off_record"])
        if "checkins_off" in patch:
            patch["checkins_off"] = bool(patch["checkins_off"])
        story.update(patch)
        return _story_response(storage.save_story(story))


@app.post("/api/stories/{sid}/keep")
async def keep_partial(sid: str, req: KeepPartialReq):
    """Stop keeps the partial reply. A stopped stream saves nothing on the server
    (a failed generation must never cost the user a reply), so the page hands back
    what had streamed and it's saved here as if that reply had finished. Safe to
    call after a reply that did finish: an already-saved reply isn't duplicated."""
    clean = context.strip_think(req.text or "").strip()
    if not clean:
        raise HTTPException(400, "Nothing to keep.")
    if len(clean) > 100_000 or len(req.user_message or "") > 100_000:
        raise HTTPException(400, "That's too long to keep.")
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        msgs = story.setdefault("messages", [])
        last = msgs[-1] if msgs else None
        reply = {"role": "assistant", "content": clean, "swipes": [clean], "swipe_id": 0}
        if req.char_id and _is_group(story):
            member = next((c for c in _member_chars(story) if c.get("id") == req.char_id), None)
            if member:
                reply["char_id"], reply["name"] = member["id"], member["name"]
        already = bool(last and last.get("role") == "assistant"
                       and (last.get("content") or "").startswith(clean[:200]))
        if req.action in ("send", "group_speak"):
            um = (req.user_message or "").strip()
            if req.action == "send" and not um:
                raise HTTPException(400, "Missing the message that was sent.")
            prev = msgs[-2] if len(msgs) >= 2 else None
            if already and (req.action == "group_speak" or (prev and prev.get("role") == "user"
                                                             and prev.get("content") == um)):
                return _story_response(story)          # the reply finished after all
            if req.action == "send":
                user = {"role": "user", "content": um}
                if req.ooc:
                    user["ooc"] = reply["ooc"] = True
                elif req.voice:
                    user["voice"] = reply["voice"] = True
                msgs.append(user)
            msgs.append(reply)
        elif req.action == "regenerate":
            if already:
                return _story_response(story)
            if last and last.get("role") == "assistant":
                msgs.pop()
            if msgs and msgs[-1].get("ooc"):
                reply["ooc"] = True
            msgs.append(reply)
        elif req.action in ("swipe", "continue"):
            if not (last and last.get("role") == "assistant"):
                raise HTTPException(400, "There's no reply to add this to.")
            if req.action == "swipe":
                swipes = last.setdefault("swipes", [last.get("content", "")])
                if swipes and swipes[-1].startswith(clean[:200]):
                    return _story_response(story)
                swipes.append(clean)
                last["swipes"] = swipes
                _push_swipe_recall(last, None)      # a stopped reply has no trace
                last["swipe_id"] = len(last["swipes"]) - 1
                last["content"] = clean
            else:
                if (last.get("content") or "").rstrip().endswith(clean[-200:]):
                    return _story_response(story)
                sep = "" if last.get("content", "").endswith((" ", "\n")) else " "
                last["content"] = last.get("content", "") + sep + clean
                if last.get("swipes"):
                    last["swipes"][last.get("swipe_id", 0)] = last["content"]
        else:
            raise HTTPException(400, "That can't be kept.")
        return _story_response(storage.save_story(story))


@app.put("/api/stories/{sid}/message/{idx}")
async def edit_message(sid: str, idx: int, edit: MessageEdit):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        msgs = story.get("messages", [])
        if idx < 0 or idx >= len(msgs):
            raise HTTPException(404, "Message index out of range")
        m = msgs[idx]
        m["content"] = edit.content
        if m.get("role") == "user":
            _minor_signal(edit.content or "", "edited message", sid)   # safety floor
        if m.get("swipes"):
            sid_i = edit.swipe_id if edit.swipe_id is not None else m.get("swipe_id", 0)
            if 0 <= sid_i < len(m["swipes"]):
                m["swipes"][sid_i] = edit.content
                m["swipe_id"] = sid_i
        _invalidate_summaries(story, idx)
        storage.save_story(story)
        return m


@app.put("/api/stories/{sid}/message/{idx}/swipe")
async def select_swipe(sid: str, idx: int, sel: SwipeSelect):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        msgs = story.get("messages", [])
        if idx < 0 or idx >= len(msgs):
            raise HTTPException(404, "Message index out of range")
        m = msgs[idx]
        swipes = m.get("swipes") or [m.get("content", "")]
        if not (0 <= sel.swipe_id < len(swipes)):
            raise HTTPException(400, "Swipe index out of range")
        m["swipes"] = swipes
        m["swipe_id"] = sel.swipe_id
        m["content"] = swipes[sel.swipe_id]
        recs = m.get("recalls") or []
        trace = recs[sel.swipe_id] if sel.swipe_id < len(recs) else None
        if trace:
            m["recall"] = trace          # the spark follows the alternate shown
        else:
            m.pop("recall", None)
        storage.save_story(story)
        return m


@app.delete("/api/stories/{sid}/message/{idx}")
async def delete_from(sid: str, idx: int):
    """Truncate the story to messages before `idx` (inclusive delete of idx…end)."""
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        msgs = story.get("messages", [])
        if idx < 0 or idx > len(msgs):
            raise HTTPException(404, "Message index out of range")
        story["messages"] = msgs[:idx]
        _invalidate_summaries(story, idx)
        # Rebase the auto-tracking cursors after a delete-back. They count only
        # user/assistant messages (see memory/relationship/objectives), so clamp each
        # to the number of those retained — not the raw index — or capture can
        # silently stall when the history holds any non-dialogue message.
        retained = sum(1 for m in story["messages"] if m.get("role") in ("user", "assistant"))
        for ck in ("memory_cursor", "rel_cursor", "obj_cursor"):
            if isinstance(story.get(ck), int) and story[ck] > retained:
                story[ck] = retained
        storage.save_story(story)
        return {"ok": True, "length": len(story["messages"])}


# --- scene background image ---------------------------------------------------

@app.post("/api/stories/{sid}/background")
async def set_background(sid: str, req: AvatarReq):
    async with _lock(sid):
        story = storage.get_story(sid)       # validates id (safe charset) + existence
        if not story:
            raise HTTPException(404, "Story not found")
        ext = (req.ext or "png").lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        if ext not in _IMG_EXTS:
            raise HTTPException(400, "Unsupported image type")
        try:
            raw = base64.b64decode(req.data_b64)
        except Exception:
            raise HTTPException(400, "Could not decode the image.")
        if len(raw) > MAX_BG_BYTES:
            raise HTTPException(400, "Image too large (max 12 MB).")
        story["background_image"] = _save_background(sid, raw, ext)
        story["cover_v"] = int(time.time())
        story.pop("cover_auto", None)
        story.pop("cover_scene", None)
        return _story_response(storage.save_story(story))


@app.delete("/api/stories/{sid}/background")
async def clear_background(sid: str):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        for p in storage.scoped_dir(storage.BG_DIR).glob(f"{sid}.*"):
            try:
                p.unlink()
            except OSError:
                pass
        story["background_image"] = None
        story.pop("cover_auto", None)
        story.pop("cover_scene", None)
        return _story_response(storage.save_story(story))


# --- hub hero/banner image ----------------------------------------------------
# The hub banner is a fixed asset shipped with the app (static/banner.jpg) and
# rendered by the frontend. There is no per-user upload, so nothing to serve here.


# --- media serving (scope-aware; replaces the old static mounts) --------------

def _media_file(base_dir, name: str, request: Request):
    """Resolve an avatar/background file to serve, scoped to the signed-in user
    in accounts mode so one tester can't fetch another's images. None -> 404."""
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    if auth.accounts_enabled():
        user = auth.user_for_request(request)
        if not user:
            return None
        with storage.using_scope(user["id"]):
            p = storage.scoped_dir(base_dir) / name
    else:
        p = base_dir / name
    return p if p.is_file() else None


@app.get("/avatars/{name}")
async def serve_avatar(name: str, request: Request):
    p = _media_file(storage.AVATAR_DIR, name, request)
    if not p:
        raise HTTPException(404, "Not found")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


@app.get("/backgrounds/{name}")
async def serve_background(name: str, request: Request):
    p = _media_file(storage.BG_DIR, name, request)
    if not p:
        raise HTTPException(404, "Not found")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


@app.get("/images/{name}")
async def serve_gallery_image(name: str, request: Request):
    """Serve a studio-generated image, scoped to the signed-in user."""
    p = _media_file(storage.IMAGES_DIR, name, request)
    if not p:
        raise HTTPException(404, "Not found")
    return FileResponse(str(p))


@app.get("/voices/{name}")
async def serve_voice(name: str, request: Request):
    p = _media_file(storage.VOICES_DIR, name, request)
    if not p:
        raise HTTPException(404, "Not found")
    return FileResponse(str(p))


@app.get("/pfp/{name}")
async def serve_profile_photo(name: str, request: Request):
    """Serve a user's profile photo. These are GLOBAL (shown on cross-user
    profiles), so they bypass the per-user media scope — but only to signed-in
    users. The <img> sends the session cookie, so this gate works for images."""
    _require_user(request)
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(404, "Not found")
    stem, _, ext = name.partition(".")
    if not storage.is_safe_id(stem) or ext.lower() not in _IMG_EXTS:
        raise HTTPException(404, "Not found")
    p = storage.profile_photo_dir() / name
    if not p.exists() or not p.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(str(p))


@app.get("/pod/{name}")
async def pod_script(name: str):
    """Serve the GPU-pod TTS helper scripts (non-secret) so the pod can grab
    them with a plain curl, e.g. `curl -s https://<domain>/pod/pod_tts_setup.sh`.
    Whitelisted filenames only — never an arbitrary path."""
    if name not in ("pod_tts_server.py", "pod_tts_setup.sh",
                    "pod_sd_server.py", "pod_sd_setup.sh", "pod_watchdog.sh"):
        raise HTTPException(404, "Not found")
    p = ROOT / "scripts" / name
    if not p.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(str(p), media_type="text/plain")


# --- PWA: installable app shell (service worker must be served at the root so it
# can control the whole site; the manifest needs the right content-type). --------
@app.get("/sw.js")
async def service_worker():
    return FileResponse(str(STATIC / "sw.js"), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
async def web_manifest():
    return FileResponse(str(STATIC / "manifest.webmanifest"), media_type="application/manifest+json")


# --- world memory (read an Obsidian vault) ------------------------------------

def _embed_model() -> str:
    return os.environ.get("RP_EMBED_MODEL", "").strip() or rag.DEFAULT_EMBED_MODEL


def _vault_namespace() -> Optional[str]:
    """In accounts mode, the signed-in player's world-folder prefix ("<username> - ")
    so their world memory is built only from their own worlds. None = whole vault."""
    if not auth.accounts_enabled():
        return None
    u = auth.get_user(storage.get_scope() or "")
    return f"{u['username']} - " if u else None


@app.get("/api/vault")
async def vault_status():
    d = _vault_dir()
    return {"enabled": d is not None, "dir": str(d) if d else None,
            "indexed": vault.indexed_count(), "embed_model": _embed_model(),
            "per_player": _vault_namespace() is not None}


@app.post("/api/vault/reindex")
async def vault_reindex():
    d = _vault_dir()
    if not d:
        raise HTTPException(400, "No vault configured — set RP_VAULT_DIR and restart the app.")
    try:
        n = await vault.reindex(d, _embed_model(), OLLAMA_URL, world_prefix=_vault_namespace())
    except Exception as e:
        raise HTTPException(502, f"Couldn't index the vault ({e}).")
    return {"ok": True, "indexed": n, "dir": str(d)}


# --- durable memories (per-story + per-character) -----------------------------

@app.get("/api/stories/{sid}/memories")
async def get_memories(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    cid = story.get("character_id")
    char = storage.get_character(cid) if cid else None
    return {
        "story": story.get("memories", []),
        "character": (char or {}).get("memories", []),
        "character_id": cid if char else None,
        "character_name": (char or {}).get("name") or story.get("character_name"),
        "auto_memory": (story.get("settings") or {}).get("auto_memory", True),
    }


@app.post("/api/stories/{sid}/memories")
async def add_story_memory(sid: str, req: MemoryCreate):
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(400, "Memory text is empty.")
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        mems = story.setdefault("memories", [])
        mem = memory.new_memory(text, "manual")
        mems.append(mem)
        memory.enforce_cap(mems, memory.STORY_CAP)
        storage.save_story(story)
        return {"ok": True, "memory": mem}


@app.put("/api/stories/{sid}/memories/{mid}")
async def edit_story_memory(sid: str, mid: str, edit: MemoryEdit):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        mem = memory.find(story.get("memories", []), mid)
        if not mem:
            raise HTTPException(404, "Memory not found")
        if edit.text is not None:
            t = edit.text.strip()
            if not t:
                raise HTTPException(400, "Memory text is empty.")
            mem["text"] = t[:memory.MAX_MEMORY_LEN]
        if edit.pinned is not None:
            mem["pinned"] = bool(edit.pinned)
        storage.save_story(story)
        return mem


@app.delete("/api/stories/{sid}/memories/{mid}")
async def delete_story_memory(sid: str, mid: str):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        mems = story.get("memories", [])
        kept = [m for m in mems if m.get("id") != mid]
        if len(kept) == len(mems):
            raise HTTPException(404, "Memory not found")
        story["memories"] = kept
        storage.save_story(story)
        return {"ok": True}


@app.post("/api/characters/{cid}/memories")
async def add_char_memory(cid: str, req: MemoryCreate):
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(400, "Memory text is empty.")
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    mems = char.setdefault("memories", [])
    mem = memory.new_memory(text, "manual")
    mems.append(mem)
    memory.enforce_cap(mems, memory.CHARACTER_CAP)
    storage.save_character(char)
    return {"ok": True, "memory": mem}


@app.put("/api/characters/{cid}/memories/{mid}")
async def edit_char_memory(cid: str, mid: str, edit: MemoryEdit):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    mem = memory.find(char.get("memories", []), mid)
    if not mem:
        raise HTTPException(404, "Memory not found")
    if edit.text is not None:
        t = edit.text.strip()
        if not t:
            raise HTTPException(400, "Memory text is empty.")
        mem["text"] = t[:memory.MAX_MEMORY_LEN]
    if edit.pinned is not None:
        mem["pinned"] = bool(edit.pinned)
    storage.save_character(char)
    return mem


@app.delete("/api/characters/{cid}/memories/{mid}")
async def delete_char_memory(cid: str, mid: str):
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    mems = char.get("memories", [])
    kept = [m for m in mems if m.get("id") != mid]
    if len(kept) == len(mems):
        raise HTTPException(404, "Memory not found")
    char["memories"] = kept
    storage.save_character(char)
    return {"ok": True}


# --- the Memory page: one character, across every story ------------------------
# Auto-capture saves each new fact twice (the story's bank and the character's
# lasting one), so the page merges copies by their normalized text and every
# edit / pin / forget applies to all of them — a forgotten fact must not survive
# in a second bank and keep reaching the AI.

def _stories_with(cid: str) -> list[dict]:
    out = []
    for summ in storage.list_stories():
        if summ.get("character_id") == cid or cid in (summ.get("member_ids") or []):
            st = storage.get_story(summ.get("id"))
            if st:
                out.append(st)
    out.sort(key=lambda st: -(st.get("updated") or 0))
    return out


def _user_names(stories: list[dict], request: Optional[Request] = None) -> list[str]:
    names: list[str] = []
    personas = {p.get("id"): p.get("name") for p in storage.list_personas()}
    for st in stories:
        for n in (personas.get(st.get("persona_id")), (st.get("settings") or {}).get("user_name")):
            if n and n not in names:
                names.append(n)
    user = auth.user_for_request(request) if (request is not None and auth.accounts_enabled()) else None
    for n in ((user or {}).get("display_name"), (user or {}).get("username")):
        if n and n not in names:
            names.append(n)
    return names


def _week_delta(rel: dict) -> Optional[int]:
    hist = [h for h in (rel.get("history") or []) if isinstance(h, dict)]
    if not hist:
        return None
    since = time.time() - 7 * 86400
    before = [h for h in hist if (h.get("t") or 0) <= since]
    base = int(before[-1].get("affinity") or 0) if before else 0
    return int(rel.get("affinity") or 0) - base


def _memory_view(cid: str, request: Optional[Request] = None) -> dict:
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    stories = _stories_with(cid)
    users = _user_names(stories, request)
    facts: dict[str, dict] = {}

    def add(m: dict, home: dict) -> None:
        text = (m.get("text") or "").strip()
        key = memory._norm(text)
        if not key:
            return
        f = facts.get(key)
        if f is None:
            f = facts[key] = {"key": key, "text": text, "pinned": False, "auto": True,
                              "edited": False, "created": m.get("created") or 0, "homes": []}
        f["pinned"] = f["pinned"] or bool(m.get("pinned"))
        if m.get("source") != "auto":
            f["auto"] = False                       # you added it
        f["edited"] = f["edited"] or bool(m.get("edited"))
        c = m.get("created") or 0
        if c and (not f["created"] or c < f["created"]):
            f["created"] = c
        f["homes"].append(home)
        if home["scope"] == "character":
            f["text"] = text                        # the lasting copy's wording wins

    for m in char.get("memories") or []:
        add(m, {"scope": "character"})
    for st in stories:
        for m in st.get("memories") or []:
            add(m, {"scope": "story", "story_id": st.get("id"), "title": st.get("title") or "Untitled"})
    out_facts = sorted(facts.values(), key=lambda f: (not f["pinned"], -(f["created"] or 0)))
    for f in out_facts:
        f["kind"] = memory.classify(f["text"], char.get("name", ""), users)

    st_info, recent = [], None
    for st in stories:
        rel = st.get("relationship") or None
        info = {"id": st.get("id"), "title": st.get("title") or "Untitled", "updated": st.get("updated") or 0,
                "turns": len(st.get("messages") or []), "off_record": bool(st.get("off_record")),
                "group": bool(st.get("member_ids")), "memory_count": len(st.get("memories") or []),
                "objectives": [{"id": o.get("id"), "text": o.get("text"), "status": o.get("status", "active"),
                                "updated": o.get("updated")} for o in (st.get("objectives") or [])]}
        if rel and not st.get("member_ids"):
            aff = int(rel.get("affinity") or 0)
            info["relationship"] = {"affinity": aff, "status": rel.get("status") or "",
                                    "band": relationship.band(aff), "updated": rel.get("updated"),
                                    "week_delta": _week_delta(rel),
                                    "history": [{"t": h.get("t"), "affinity": h.get("affinity")}
                                                for h in (rel.get("history") or [])[-30:] if isinstance(h, dict)]}
        st_info.append(info)
        if recent is None:                          # newest story first: its latest recall
            replies = [m for m in (st.get("messages") or []) if m.get("role") == "assistant"]
            for back, m in enumerate(reversed(replies[-20:])):
                if m.get("recall"):
                    recent = {"story_id": st.get("id"), "title": st.get("title") or "Untitled",
                              "last": back == 0, **m["recall"]}
                    break
            if recent is None and replies:
                recent = {"story_id": st.get("id"), "title": st.get("title") or "Untitled", "last": True}

    updated = max([f["created"] or 0 for f in out_facts] + [st.get("updated") or 0 for st in stories] + [0])
    return {
        "character": {"id": char.get("id"), "name": char.get("name"), "avatar": char.get("avatar"),
                      "avatar_image": char.get("avatar_image")},
        "facts": out_facts,
        "stories": st_info,
        "recall": recent,
        "counts": {"total": len(out_facts), "pinned": sum(1 for f in out_facts if f["pinned"]),
                   "auto": sum(1 for f in out_facts if f["auto"])},
        "updated": updated,
        "user_names": users,
    }


class CharMemoryAdd(BaseModel):
    text: str
    story_id: Optional[str] = None     # None = lasting (every story with them)
    pinned: bool = False


class CharMemoryEdit(BaseModel):
    key: str
    text: Optional[str] = None
    pinned: Optional[bool] = None


class CharMemoryKey(BaseModel):
    key: str


@app.get("/api/characters/{cid}/memory")
async def character_memory(cid: str, request: Request):
    return _memory_view(cid, request)


@app.post("/api/characters/{cid}/memory")
async def character_memory_add(cid: str, req: CharMemoryAdd):
    text = (req.text or "").strip()[:memory.MAX_MEMORY_LEN]
    if not text:
        raise HTTPException(400, "Write the memory first.")
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    mem = memory.new_memory(text, "manual")
    mem["pinned"] = bool(req.pinned)
    if req.story_id:
        if req.story_id not in {st.get("id") for st in _stories_with(cid)}:
            raise HTTPException(404, "That story isn't one of theirs.")
        async with _lock(req.story_id):
            st = storage.get_story(req.story_id)
            if not st:
                raise HTTPException(404, "Story not found")
            st.setdefault("memories", []).append(mem)
            memory.enforce_cap(st["memories"], memory.STORY_CAP)
            storage.save_story(st)
    else:
        char.setdefault("memories", []).append(mem)
        memory.enforce_cap(char["memories"], memory.CHARACTER_CAP)
        storage.save_character(char)
    return {"ok": True, "key": memory._norm(text)}


async def _each_copy(cid: str, key: str, fn) -> int:
    """Apply fn(memories_list) -> changed count to the character's lasting bank
    and to every story bank of theirs; saves what changed. Returns the total."""
    total = 0
    char = storage.get_character(cid)
    if not char:
        raise HTTPException(404, "Character not found")
    n = fn(char.setdefault("memories", []))
    if n:
        storage.save_character(char)
        total += n
    for summ in _stories_with(cid):
        sid = summ.get("id")
        async with _lock(sid):
            st = storage.get_story(sid)
            if not st:
                continue
            n = fn(st.setdefault("memories", []))
            if n:
                storage.save_story(st)
                total += n
    return total


@app.patch("/api/characters/{cid}/memory")
async def character_memory_edit(cid: str, req: CharMemoryEdit):
    new_text = None
    if req.text is not None:
        new_text = req.text.strip()[:memory.MAX_MEMORY_LEN]
        if not new_text:
            raise HTTPException(400, "A memory can't be empty — use Forget instead.")

    def apply(mems: list) -> int:
        n = 0
        for m in mems:
            if memory._norm(m.get("text", "")) == req.key:
                if new_text is not None and m.get("text") != new_text:
                    m["text"] = new_text
                    m["edited"] = True
                if req.pinned is not None:
                    m["pinned"] = bool(req.pinned)
                n += 1
        return n

    changed = await _each_copy(cid, req.key, apply)
    if not changed:
        raise HTTPException(404, "Memory not found")
    return {"ok": True, "changed": changed, "key": memory._norm(new_text) if new_text else req.key}


@app.post("/api/characters/{cid}/memory/forget")
async def character_memory_forget(cid: str, req: CharMemoryKey):
    def apply(mems: list) -> int:
        before = len(mems)
        mems[:] = [m for m in mems if memory._norm(m.get("text", "")) != req.key]
        return before - len(mems)

    removed = await _each_copy(cid, req.key, apply)
    if not removed:
        raise HTTPException(404, "Memory not found")
    return {"ok": True, "removed": removed}


# --- relationship (per-story character↔user standing) -------------------------

@app.get("/api/stories/{sid}/relationship")
async def get_relationship(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    rel = story.get("relationship") or relationship.default_relationship()
    return {**rel, "band": relationship.band(rel.get("affinity", 0)),
            "auto_relationship": (story.get("settings") or {}).get("auto_relationship", True),
            "is_group": _is_group(story)}


@app.put("/api/stories/{sid}/relationship")
async def set_relationship(sid: str, edit: RelationshipEdit):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        rel = story.get("relationship") or relationship.default_relationship()
        if edit.affinity is not None:
            rel["affinity"] = relationship.clamp(int(edit.affinity), -100, 100)
        if edit.status is not None:
            rel["status"] = edit.status.strip()[:60]
        rel["updated"] = time.time()
        story["relationship"] = rel
        storage.save_story(story)
        return {**rel, "band": relationship.band(rel.get("affinity", 0))}


# --- story objectives (quests / goals) ----------------------------------------

@app.get("/api/stories/{sid}/objectives")
async def get_objectives(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    return {"objectives": story.get("objectives", []),
            "auto_objectives": (story.get("settings") or {}).get("auto_objectives", True)}


@app.post("/api/stories/{sid}/objectives")
async def add_objective(sid: str, req: ObjectiveCreate):
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(400, "Objective text is empty.")
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        objs = story.setdefault("objectives", [])
        obj = objectives.default_objective(text)
        objs.append(obj)
        if len(objs) > objectives.OBJ_CAP:
            del objs[:len(objs) - objectives.OBJ_CAP]  # bound growth; drop oldest
        storage.save_story(story)
        return {"ok": True, "objective": obj}


@app.put("/api/stories/{sid}/objectives/{oid}")
async def edit_objective(sid: str, oid: str, edit: ObjectiveEdit):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        obj = objectives.find(story.get("objectives", []), oid)
        if not obj:
            raise HTTPException(404, "Objective not found")
        if edit.text is not None:
            t = edit.text.strip()
            if not t:
                raise HTTPException(400, "Objective text is empty.")
            obj["text"] = t[:objectives.MAX_OBJ_LEN]
        if edit.status is not None:
            if edit.status not in objectives.STATUSES:
                raise HTTPException(400, "Invalid status.")
            obj["status"] = edit.status
        obj["updated"] = time.time()
        storage.save_story(story)
        return obj


@app.delete("/api/stories/{sid}/objectives/{oid}")
async def delete_objective(sid: str, oid: str):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        objs = story.get("objectives", [])
        kept = [o for o in objs if o.get("id") != oid]
        if len(kept) == len(objs):
            raise HTTPException(404, "Objective not found")
        story["objectives"] = kept
        storage.save_story(story)
        return {"ok": True}


# --- branches (saved alternate timelines) -------------------------------------

@app.get("/api/stories/{sid}/branches")
async def list_branches(sid: str):
    story = storage.get_story(sid)
    if not story:
        raise HTTPException(404, "Story not found")
    return [_branch_meta(b) for b in story.get("branches", [])]


@app.post("/api/stories/{sid}/branches")
async def create_branch(sid: str, req: BranchCreate):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        branches = story.setdefault("branches", [])
        name = (req.name or "").strip() or f"Timeline {len(branches) + 1}"
        branch = _snapshot(story, name)
        branches.append(branch)
        if len(branches) > MAX_BRANCHES:        # bound file growth; drop oldest
            del branches[0:len(branches) - MAX_BRANCHES]
        storage.save_story(story)
        return {"ok": True, "branch": _branch_meta(branch), "count": len(branches)}


@app.post("/api/stories/{sid}/branches/{bid}/restore")
async def restore_branch(sid: str, bid: str):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        branches = story.setdefault("branches", [])
        target = next((b for b in branches if b.get("id") == bid), None)
        if not target:
            raise HTTPException(404, "Branch not found")
        # Never destroy the live timeline: keep ONE rolling auto-snapshot of it
        # so an accidental restore is always reversible.
        branches[:] = [b for b in branches if not b.get("auto")]
        branches.append(_snapshot(story, "⏱ Before restore (auto)", auto=True))
        story["messages"] = copy.deepcopy(target.get("messages", []))
        story["summaries"] = copy.deepcopy(target.get("summaries", []))
        return _story_response(storage.save_story(story))


@app.delete("/api/stories/{sid}/branches/{bid}")
async def delete_branch(sid: str, bid: str):
    async with _lock(sid):
        story = storage.get_story(sid)
        if not story:
            raise HTTPException(404, "Story not found")
        branches = story.get("branches", [])
        kept = [b for b in branches if b.get("id") != bid]
        if len(kept) == len(branches):
            raise HTTPException(404, "Branch not found")
        story["branches"] = kept
        storage.save_story(story)
        return {"ok": True}


# --- lorebooks ----------------------------------------------------------------

@app.get("/api/lorebooks")
async def get_lorebooks():
    return storage.list_lorebooks()


@app.get("/api/lorebooks/{bid}")
async def get_lorebook(bid: str):
    book = storage.get_lorebook(bid)
    if not book:
        raise HTTPException(404, "Lorebook not found")
    return book


def _clean_world(data: dict) -> dict:
    if "tags" in data:                       # tags on a world: short, lowercase, deduplicated
        data["tags"] = cardstats.clean_tags(data.get("tags"))
    return data


@app.post("/api/lorebooks")
async def create_lorebook(book: Lorebook):
    return storage.save_lorebook(_clean_world(book.model_dump()))


@app.put("/api/lorebooks/{bid}")
async def update_lorebook(bid: str, book: Lorebook):
    data = _clean_world(book.model_dump())
    data["id"] = bid
    return storage.save_lorebook(data)


@app.delete("/api/lorebooks/{bid}")
async def remove_lorebook(bid: str):
    if not storage.delete_lorebook(bid):
        raise HTTPException(404, "Lorebook not found")
    return {"ok": True}


# --- items (recurring objects / outfits / companions) -------------------------

@app.get("/api/items")
async def get_items():
    return storage.list_items()


@app.get("/api/items/{iid}")
async def get_item(iid: str):
    item = storage.get_item(iid)
    if not item:
        raise HTTPException(404, "Item not found")
    return item


@app.post("/api/items")
async def create_item(item: Item):
    return storage.save_item(item.model_dump())


@app.put("/api/items/{iid}")
async def update_item(iid: str, item: Item):
    data = item.model_dump()
    data["id"] = iid
    return storage.save_item(data)


@app.delete("/api/items/{iid}")
async def remove_item(iid: str):
    if not storage.delete_item(iid):
        raise HTTPException(404, "Item not found")
    return {"ok": True}


# --- locations (places a story happens in) -----------------------------------

@app.get("/api/locations")
async def get_locations():
    return storage.list_locations()


@app.get("/api/locations/{lid}")
async def get_location(lid: str):
    loc = storage.get_location(lid)
    if not loc:
        raise HTTPException(404, "Location not found")
    return loc


@app.post("/api/locations")
async def create_location(loc: Location):
    return storage.save_location(loc.model_dump())


@app.put("/api/locations/{lid}")
async def update_location(lid: str, loc: Location):
    data = loc.model_dump()
    data["id"] = lid
    return storage.save_location(data)


@app.delete("/api/locations/{lid}")
async def remove_location(lid: str):
    if not storage.delete_location(lid):
        raise HTTPException(404, "Location not found")
    return {"ok": True}


# --- social groups (factions / families / guilds) -----------------------------

@app.get("/api/groups")
async def get_groups():
    return storage.list_groups()


@app.get("/api/groups/{gid}")
async def get_group(gid: str):
    group = storage.get_group(gid)
    if not group:
        raise HTTPException(404, "Group not found")
    return group


@app.post("/api/groups")
async def create_group(group: SocialGroup):
    return storage.save_group(group.model_dump())


@app.put("/api/groups/{gid}")
async def update_group(gid: str, group: SocialGroup):
    data = group.model_dump()
    data["id"] = gid
    return storage.save_group(data)


@app.delete("/api/groups/{gid}")
async def remove_group(gid: str):
    if not storage.delete_group(gid):
        raise HTTPException(404, "Group not found")
    return {"ok": True}


# --- personas -----------------------------------------------------------------

@app.get("/api/personas")
async def get_personas():
    return storage.list_personas()


_PERSONA_MINOR = ("Your persona is the character you play, and every LANTERN character is 18 "
                  "or older — give them an adult age.")


def _enforce_persona_rules(data: dict) -> None:
    """A persona is the character the user plays: adults only, like every character.
    Saying it's under 18 is refused — and, in accounts mode, holds the account."""
    text = "\n".join(str(data.get(k) or "") for k in ("name", "description"))
    if safety.detect_minor_signal(text, profile=True):
        _minor_signal(text, "persona")
        raise HTTPException(400, _PERSONA_MINOR)
    why = safety.check_character({"name": data.get("name"), "description": data.get("description")})
    if why:
        raise HTTPException(400, why)


@app.post("/api/personas")
async def create_persona(persona: Persona):
    data = persona.model_dump()
    _enforce_persona_rules(data)
    return storage.save_persona(data)


@app.put("/api/personas/{pid}")
async def update_persona(pid: str, persona: Persona):
    data = persona.model_dump()
    _enforce_persona_rules(data)
    data["id"] = pid
    return storage.save_persona(data)


@app.delete("/api/personas/{pid}")
async def remove_persona(pid: str):
    if not storage.delete_persona(pid):
        raise HTTPException(404, "Persona not found")
    return {"ok": True}


# --- sampler presets (named generation-setting bundles) -----------------------

@app.get("/api/sampler_presets")
async def get_sampler_presets():
    return storage.list_sampler_presets()


@app.post("/api/sampler_presets")
async def create_sampler_preset(preset: SamplerPreset):
    data = preset.model_dump()
    data["settings"] = pick_sampler_fields(data.get("settings") or {})
    return storage.save_sampler_preset(data)


@app.put("/api/sampler_presets/{pid}")
async def update_sampler_preset(pid: str, preset: SamplerPreset):
    data = preset.model_dump()
    data["id"] = pid
    data["settings"] = pick_sampler_fields(data.get("settings") or {})
    return storage.save_sampler_preset(data)


@app.delete("/api/sampler_presets/{pid}")
async def remove_sampler_preset(pid: str):
    if not storage.delete_sampler_preset(pid):
        raise HTTPException(404, "Preset not found")
    return {"ok": True}


# --- background task lifecycle -----------------------------------------------
# Hold strong references to long-lived background tasks: asyncio keeps only a weak
# reference to a bare create_task(), so without this a loop can be garbage-collected
# mid-run (ruff RUF006).
_BG_TASKS: set = set()


def _spawn_bg(coro):
    t = asyncio.create_task(coro)
    _BG_TASKS.add(t)
    t.add_done_callback(_BG_TASKS.discard)
    return t


# --- house art: portraits and covers painted on their own ----------------------
# A portrait when a character is made, a cover when a story starts (Preferences ›
# Appearance › "Paint portraits and covers", on by default). One GPU, so one
# queue: jobs run one after another in the background, each through the same
# guardrails as every other image. A doc carries `art_pending` (a timestamp) while
# its painting is queued or running and `art_error` if it couldn't be painted;
# a painting never replaces an image someone set meanwhile (unless it's a repaint).

_ART_QUEUE: Optional[asyncio.Queue] = None
_ART_WORKER = None
_ART_KEYS: set = set()          # (uid, kind, id) queued or running
ART_PENDING_STALE = 15 * 60     # a mark older than this is stale (e.g. a restart mid-job)


def _art_inline() -> bool:
    """Tests run paintings inline (a test client's event loop ends with each request)."""
    return os.environ.get("LANTERN_ART_INLINE", "").strip() == "1"


def _auto_art_on() -> bool:
    return images.enabled() and userprefs.get().get("auto_art", True) and not _age_held()


def _lorebook_for(story: Optional[dict], ch: Optional[dict]) -> Optional[dict]:
    lb_id = (story or {}).get("lorebook_id") or (ch or {}).get("lorebook_id")
    return storage.get_lorebook(lb_id) if lb_id else None


COVER_SCENE_TIMEOUT = 45       # seconds; a cover never waits longer on the model


async def _cover_scene(st: dict, ch: Optional[dict], book: Optional[dict]) -> str:
    """One painterly line about the place the story opens in, written by the
    model from its opening; "" when it can't say (the first sentence is used)."""
    msgs = houseart.cover_scene_messages(st, ch, book)
    model = locked_model() or str(st.get("model") or "").strip()
    if not msgs or not model:
        return ""
    try:
        out = await asyncio.wait_for(
            llm.complete_chat(msgs, {"temperature": 0.7, "num_predict": 70, "num_ctx": 8192}, model, OLLAMA_URL),
            COVER_SCENE_TIMEOUT)
    except Exception:
        return ""
    names = [(ch or {}).get("name"), *str((ch or {}).get("aliases") or "").split(","), st.get("character_name"),
             (book or {}).get("name"), st.get("world")]
    for mid in st.get("member_ids") or []:
        m = storage.get_character(mid)
        if m:
            names.append(m.get("name"))
    return houseart.clean_cover_scene(context.strip_think(out), names, safety._PERSON_RX)


def _cover_open(st: dict, force) -> bool:
    """May a painting go on this story? Always when it has no cover; force=True
    replaces any picture (the story's own Repaint button); force="auto" replaces
    only a cover painted here, so a picture set meanwhile is never painted over."""
    if not st.get("background_image"):
        return True
    return force is True or (force == "auto" and bool(st.get("cover_auto")))


async def _paint(uid: str, kind: str, oid: str, force=False) -> str:
    """Paint one portrait ("portrait", a character id) or cover ("cover", a story
    id) in the house style. Returns done | skipped | refused | failed."""
    with storage.using_scope(uid or None):
        user = auth.get_user(uid) if (uid and auth.accounts_enabled()) else None
        png, err, status, scene = None, None, "skipped", ""
        if kind == "portrait":
            ch = storage.get_character(oid)
            if ch and (force or not ch.get("avatar_image")):
                prompt, (w, h), neg = houseart.portrait_prompt(ch), houseart.PORTRAIT_SIZE, houseart.NEGATIVE
            else:
                prompt = None
        else:
            st = storage.get_story(oid)
            if st and _cover_open(st, force):
                ch = storage.get_character(st.get("character_id")) if st.get("character_id") else None
                book = _lorebook_for(st, ch)
                scene = await _cover_scene(st, ch, book)
                prompt = houseart.cover_prompt(st, ch, book, scene=scene)
                (w, h), neg = houseart.COVER_SIZE, houseart.COVER_NEGATIVE
            else:
                prompt = None
        if prompt:
            try:
                png = await _guarded_png(prompt, neg, user, w, h, kind=f"auto {kind}")
                status = "done"
            except HTTPException as e:
                err, status = str(e.detail)[:200], ("refused" if e.status_code == 422 else "failed")
            except Exception as e:     # the pod is asleep / unreachable
                err, status = _pod_error("image server", e)[:200], "failed"
        # Write back to the latest doc, never over an image set meanwhile.
        if kind == "portrait":
            ch = storage.get_character(oid)
            if ch:
                ch.pop("art_pending", None)
                if png and (force or not ch.get("avatar_image")):
                    ch["avatar_image"] = _save_avatar(oid, png, "png")
                    ch["avatar_v"] = int(time.time())      # a new image at the same path
                    ch["art_auto"] = True
                    ch.pop("art_error", None)
                elif err:
                    ch["art_error"] = err
                storage.save_character(ch)
        else:
            async with _lock(oid):    # a chat turn saves the story too
                st = storage.get_story(oid)
                if st:
                    st.pop("art_pending", None)
                    if png and _cover_open(st, force):
                        st["background_image"] = _save_background(oid, png, "png")
                        st["cover_v"] = int(time.time())
                        st["cover_auto"] = True
                        st.pop("art_error", None)
                        if scene:
                            st["cover_scene"] = scene      # what this cover was painted from
                        else:
                            st.pop("cover_scene", None)
                    elif err:
                        st["art_error"] = err
                    storage.save_story(st)
        return status


async def _art_worker():
    while True:
        uid, kind, oid, force = await _ART_QUEUE.get()
        try:
            await _paint(uid, kind, oid, force)
        except Exception:
            pass      # one bad job must never stop the queue
        finally:
            _ART_KEYS.discard((uid, kind, oid))
            _ART_QUEUE.task_done()


async def _art_request(kind: str, oid: str, force=False) -> dict:
    """Queue one painting (marking its doc pending), or run it now in inline mode."""
    global _ART_QUEUE, _ART_WORKER
    uid = storage.get_scope() or ""
    key = (uid, kind, oid)
    if key in _ART_KEYS:
        return {"queued": True, "already": True}
    now = time.time()
    if kind == "portrait":
        ch = storage.get_character(oid)
        if not ch:
            raise HTTPException(404, "Character not found")
        ch["art_pending"] = now
        ch.pop("art_error", None)
        storage.save_character(ch)
    else:
        async with _lock(oid):
            st = storage.get_story(oid)
            if not st:
                raise HTTPException(404, "Story not found")
            st["art_pending"] = now
            st.pop("art_error", None)
            storage.save_story(st)
    if _art_inline():
        return {"queued": False, "status": await _paint(uid, kind, oid, force)}
    _ART_KEYS.add(key)
    if _ART_QUEUE is None:
        _ART_QUEUE = asyncio.Queue()
    if _ART_WORKER is None or _ART_WORKER.done():
        _ART_WORKER = _spawn_bg(_art_worker())
    _ART_QUEUE.put_nowait((uid, kind, oid, force))
    return {"queued": True}


async def _art_for_new_story(story: dict) -> None:
    """A story just started: paint its cover, and its character's portrait if they
    still have none (characters made before auto-art fill in as they're played)."""
    if not _auto_art_on():
        return
    if not story.get("background_image"):
        await _art_request("cover", story["id"])
    cid = story.get("character_id")
    ch = storage.get_character(cid) if cid else None
    if ch and not ch.get("avatar_image") and not _art_fresh(ch):
        await _art_request("portrait", cid)


def _art_fresh(doc: dict) -> bool:
    t = doc.get("art_pending")
    return bool(t) and time.time() - float(t) < ART_PENDING_STALE


def _need_images():
    if not images.enabled():
        raise HTTPException(503, "Image generation isn't set up on this server.")
    if _age_held():
        raise HTTPException(403, safety.AGE_HOLD_IMAGES)


@app.post("/api/characters/{cid}/portrait")
async def paint_portrait(cid: str):
    """Paint a new portrait in the house style (replaces the current one)."""
    _need_images()
    return await _art_request("portrait", cid, force=True)


@app.post("/api/stories/{sid}/cover")
async def paint_cover(sid: str):
    """Paint a new cover in the house style (replaces the story's scene image)."""
    _need_images()
    return await _art_request("cover", sid, force=True)


@app.post("/api/art/missing")
async def paint_missing():
    """Paint every character that has no portrait yet, then covers for recent
    stories with none — capped, since each one is GPU time."""
    _need_images()
    portraits = covers = 0
    for ch in storage.list_characters():
        if portraits >= 24:
            break
        if not ch.get("avatar_image") and not _art_fresh(ch):
            await _art_request("portrait", ch["id"])
            portraits += 1
    for summ in storage.list_stories():
        if covers >= 12:
            break
        if not summ.get("background_image") and not summ.get("art_pending"):
            await _art_request("cover", summ["id"])
            covers += 1
    return {"ok": True, "portraits": portraits, "covers": covers}


@app.post("/api/art/repaint-covers")
async def repaint_covers():
    """New covers for recent stories whose cover was painted here (never a picture
    someone set themselves), each from a fresh description of where it opens.
    Capped, since each one is GPU time."""
    _need_images()
    covers = 0
    for summ in storage.list_stories():           # pinned, then most recent
        if covers >= 12:
            break
        if summ.get("cover_auto") and summ.get("background_image") and not _art_fresh(summ):
            await _art_request("cover", summ["id"], force="auto")
            covers += 1
    return {"ok": True, "covers": covers}


# --- check-ins: a character reaches out after a quiet stretch --------------------
# Opt-in (Preferences › Check-ins). app/checkins.py holds the rules: when, which
# story, quiet hours, one a day, never twice without a reply. Here the message is
# written with the story's own prompt (memory, summaries, lorebook, your limits,
# the adults-only rule) plus a note asking for a short, warm, low-pressure,
# non-explicit message, and posted as the character's turn: flagged `checkin`,
# unread until you open the story.

CHECKIN_TICK = 600             # seconds between looks at the clock
CHECKIN_TIMEOUT = 180          # a check-in never waits longer on the model
CHECKIN_MAX_TOKENS = 220


def _recent_model() -> str:
    """The model of your most recently updated story that names one ("" if none)."""
    for s in sorted(storage.list_stories(), key=lambda x: -float(x.get("updated") or 0)):
        if s.get("model"):
            return s["model"]
    return ""


def _checkin_summaries() -> list:
    """Your story list for the check-in rules. A story whose character was deleted
    has no one to write: it reads as having no character (and still counts toward
    today's one check-in)."""
    have = {c.get("id") for c in storage.list_characters()}
    return [s if s.get("character_id") in have else dict(s, character_id=None) for s in storage.list_stories()]


async def _write_checkin(sid: str, manual: bool = False) -> dict:
    """Write one check-in into a story (current scope). Returns {status: sent |
    skipped | failed, ...}; never raises."""
    story = storage.get_story(sid)
    if not story:
        return {"status": "skipped", "why": "story not found"}
    character, persona, lorebook = _resolve_actors(story)
    if not character.get("id") or _is_group(story):
        return {"status": "skipped", "why": "no single character"}
    # With the model unpinned, the chat page names the model each turn; a story that
    # never saved one uses the model of your most recent story that did.
    override = {} if (locked_model() or story.get("model")) else {"model": _recent_model()}
    settings = effective_settings(story, override, character.get("default_settings"))
    settings["content_allowed"] = False            # it arrives unasked: never explicit
    model = settings.get("model")
    if not model:
        return {"status": "failed", "error": "No model available."}
    user_name = (persona or {}).get("name") or settings.get("user_name") or "You"
    seen_turn = story.get("last_turn_at")
    quiet = time.time() - float(seen_turn or story.get("updated") or time.time())
    text, err = "", ""
    try:
        built = context.assemble_prompt(dict(story), _enrich_char(character), persona, lorebook, settings,
                                        items=storage.list_items(), locations=storage.list_locations())
        messages = built["messages"] + [{"role": "system", "content": checkins.instruction(
            character.get("name"), user_name, quiet)}]
        opts = build_options(settings)
        opts["num_predict"] = CHECKIN_MAX_TOKENS
        out = await asyncio.wait_for(
            llm.complete_chat(messages, opts, model, OLLAMA_URL, keep_alive=settings.get("keep_alive", "30m")),
            CHECKIN_TIMEOUT)
        text = checkins.clean(context.strip_think(out), character.get("name"))
        if not text:
            err = "The model's reply couldn't be used. Try again in a moment."
    except Exception as e:             # the model asleep, slow or unreachable
        err = _backend_error(e)
    async with _lock(sid):             # a chat turn saves the story too
        st = storage.get_story(sid)
        if not st:
            return {"status": "skipped", "why": "story not found"}
        if err:
            if not manual:
                st["checkin_try_at"] = time.time()      # try later, not every tick
                storage.save_story(st)
            return {"status": "failed", "error": err}
        if st.get("last_turn_at") != seen_turn:
            return {"status": "skipped", "why": "you came back meanwhile"}
        if not manual and checkins.unanswered(st):
            return {"status": "skipped", "why": "last check-in unanswered"}
        now = time.time()
        st.setdefault("messages", []).append({"role": "assistant", "content": text, "swipes": [text],
                                              "swipe_id": 0, "checkin": True, "at": now})
        st.update(checkin_unread=now, last_checkin_at=now, checkin_preview=checkins.preview(text))
        st.pop("checkin_try_at", None)
        storage.save_story(st)
    if not manual:                      # "Try one now" is on your screen already
        try:
            await _push_to_account(_checkin_push(st, character), topic="checkin")
        except Exception:
            pass                        # a notification never undoes the check-in
    return {"status": "sent", "story_id": sid, "title": story.get("title"),
            "character_name": character.get("name"), "preview": checkins.preview(text)}


async def _checkins_tick(now: Optional[float] = None) -> int:
    """One look at the clock for every account that turned check-ins on: at most
    one message each. Returns how many went out."""
    now = time.time() if now is None else now
    if auth.accounts_enabled():
        scopes = [u.get("id") for u in auth.list_users() if u.get("id") and not u.get("suspended")]
    else:
        scopes = [None]
    sent = 0
    for uid in scopes:
        try:
            with storage.using_scope(uid):
                if uid and auth.age_held(auth.get_user(uid)):
                    continue
                prefs = userprefs.get()
                if not prefs.get("checkins"):
                    continue
                s = checkins.pick(_checkin_summaries(), prefs, now)
                if s and (await _write_checkin(s["id"])).get("status") == "sent":
                    sent += 1
        except Exception:
            continue                   # one account's trouble never stops the others
    return sent


async def _checkin_loop():
    await asyncio.sleep(90)            # let a restart settle first
    while True:
        try:
            await _checkins_tick()
        except Exception:
            pass
        await asyncio.sleep(CHECKIN_TICK)


@app.on_event("startup")
async def _start_checkins():
    """Check-ins are per account and off by default; RP_CHECKINS=0 stops the clock."""
    if os.environ.get("RP_CHECKINS", "1").strip() != "0":
        _spawn_bg(_checkin_loop())


@app.get("/api/checkins")
async def get_checkins():
    """Unread check-ins, newest first (Home and the badges)."""
    items = []
    for s in storage.list_stories():
        if not s.get("checkin_unread"):
            continue
        ch = storage.get_character(s.get("character_id")) if s.get("character_id") else None
        items.append({"story_id": s["id"], "title": s.get("title"), "character_id": s.get("character_id"),
                      "character_name": (ch or {}).get("name") or s.get("character_name") or "",
                      "avatar_image": (ch or {}).get("avatar_image"), "avatar_v": (ch or {}).get("avatar_v"),
                      "avatar": (ch or {}).get("avatar"), "preview": s.get("checkin_preview") or "",
                      "at": s.get("checkin_unread")})
    items.sort(key=lambda x: float(x.get("at") or 0), reverse=True)
    return {"enabled": bool(userprefs.get().get("checkins")), "items": items}


@app.post("/api/stories/{sid}/checkin/seen")
async def checkin_seen(sid: str):
    async with _lock(sid):
        st = storage.get_story(sid)
        if not st:
            raise HTTPException(404, "Story not found")
        if st.pop("checkin_unread", None):
            storage.save_story(st)
    return {"ok": True}


@app.post("/api/checkins/now")
async def checkin_now():
    """"Try one now": a check-in from the story you played most recently, straight
    away. The clock rules don't apply when you ask; the story rules do."""
    if _rate_limited(storage.get_scope()):
        raise HTTPException(429, "Give it a moment before trying again.")
    if _age_held():
        raise HTTPException(403, "Check-ins are paused while your account is being reviewed.")
    s = checkins.manual_pick(_checkin_summaries())
    if not s:
        raise HTTPException(404, "No story can take a check-in yet. Play a few turns with one character "
                                 "(group and off-the-record stories don't get check-ins).")
    r = await _write_checkin(s["id"], manual=True)
    if r.get("status") != "sent":
        raise HTTPException(503, r.get("error") or r.get("why") or "The check-in couldn't be written.")
    return r


# --- phone notifications (Web Push) ------------------------------------------------
# A device turns notifications on in Preferences › Check-ins: the browser hands
# over a subscription, kept per account (storage.*_push_sub). When a check-in goes
# out on its own, every device gets an end-to-end encrypted push (app/webpush.py),
# and the service worker shows it. What it says follows your privacy settings:
# a discreet tab title → just "New message"; otherwise who checked in, and the
# message itself only if you chose that and no app lock is set.

PUSH_MAX_DEVICES = 10
PUSH_MAX_FAILS = 5          # a device that keeps failing is let go


def _vapid() -> Optional[dict]:
    """This server's VAPID key pair, made on first use and kept in the account
    store (LANTERN_VAPID_PRIVATE/PUBLIC override it). None without `cryptography`."""
    if not webpush.AVAILABLE:
        return None
    priv, pub = os.environ.get("LANTERN_VAPID_PRIVATE", "").strip(), os.environ.get("LANTERN_VAPID_PUBLIC", "").strip()
    if priv and pub:
        return {"private": priv, "public": pub}
    doc = storage.account_get("push", "vapid")
    if not (doc and doc.get("private") and doc.get("public")):
        doc = dict(webpush.generate_vapid(), created=time.time())
        storage.account_save("push", "vapid", doc)
    return {"private": doc["private"], "public": doc["public"]}


def _device_label(ua: str) -> str:
    ua = ua or ""
    device = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                  ("Macintosh", "Mac"), ("Windows", "Windows"), ("CrOS", "Chromebook"),
                                  ("Linux", "Linux")) if k in ua), "A device")
    browser = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                   ("Firefox/", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"),
                                   ("Safari/", "Safari")) if k in ua), "")
    return f"{device} · {browser}" if browser else device


def _checkin_push(st: dict, character: dict) -> dict:
    prefs = userprefs.get()
    user = _current_user()
    discreet = bool(prefs.get("discreet_title"))
    show_text = bool(prefs.get("push_preview")) and not discreet and not (user and user.get("lock_pin_hash"))
    name = character.get("name") or "A character"
    if discreet:
        title, body = "New message", ""
    elif show_text:
        title, body = f"{name} checked in", (st.get("checkin_preview") or "")[:300]
    else:
        title, body = f"{name} checked in", "Tap to read it."
    return {"title": title, "body": body, "hash": "#/story/" + st["id"], "tag": "lantern-checkin",
            "discreet": discreet}


async def _push_to_account(payload: dict, topic: str = "") -> dict:
    """Send one notification to every device of the current account. Gone devices
    (404/410) are dropped; ones that keep failing are dropped after a few tries."""
    vapid = _vapid()
    subs = storage.list_push_subs()
    out = {"sent": 0, "failed": 0, "removed": 0}
    if not vapid or not subs:
        return out
    async with httpx.AsyncClient() as client:
        for sub in subs:
            status = await webpush.send(client, sub, payload, vapid, sub.get("contact") or webpush.contact_for(""),
                                        topic=topic)
            if status in (200, 201, 202):
                sub.update(last_ok=time.time(), fails=0)
                storage.save_push_sub(sub)
                out["sent"] += 1
            elif status in (404, 410):
                storage.delete_push_sub(sub["id"])
                out["removed"] += 1
            else:
                sub["fails"] = int(sub.get("fails") or 0) + 1
                if sub["fails"] >= PUSH_MAX_FAILS:
                    storage.delete_push_sub(sub["id"])
                    out["removed"] += 1
                else:
                    storage.save_push_sub(sub)
                out["failed"] += 1
    return out


def _push_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()[:32]


@app.get("/api/push/key")
async def push_key():
    """Whether this server can send phone notifications, and the key browsers subscribe with."""
    v = _vapid()
    return {"enabled": bool(v), "key": (v or {}).get("public", "")}


class PushSubReq(BaseModel):
    model_config = ConfigDict(extra="allow")
    endpoint: str = ""
    keys: dict = {}


@app.post("/api/push/subscribe")
async def push_subscribe(req: PushSubReq, request: Request):
    """This device wants notifications (idempotent: the same device just refreshes)."""
    if not _vapid():
        raise HTTPException(503, "Phone notifications aren't set up on this server.")
    sub = webpush.clean_subscription(req.model_dump())
    if not sub:
        raise HTTPException(400, "That isn't a notification subscription this server can use.")
    pid = _push_id(sub["endpoint"])
    doc = storage.get_push_sub(pid) or {"id": pid, "created": time.time()}
    doc.update(sub, contact=webpush.contact_for(request.headers.get("host", "")),
               label=_device_label(request.headers.get("user-agent", "")), fails=0)
    storage.save_push_sub(doc)
    devices = sorted(storage.list_push_subs(), key=lambda d: -float(d.get("updated") or 0))
    for old in devices[PUSH_MAX_DEVICES:]:            # the oldest go first
        storage.delete_push_sub(old["id"])
    return {"ok": True, "id": pid, "devices": min(len(devices), PUSH_MAX_DEVICES)}


class PushEndpointReq(BaseModel):
    endpoint: str = ""


@app.post("/api/push/unsubscribe")
async def push_unsubscribe(req: PushEndpointReq):
    return {"ok": True, "removed": storage.delete_push_sub(_push_id(req.endpoint or ""))}


@app.get("/api/push/devices")
async def push_devices():
    """The devices that get your notifications (no addresses or keys)."""
    out = [{"id": d["id"], "label": d.get("label") or "A device", "created": d.get("created"),
            "last_ok": d.get("last_ok")} for d in storage.list_push_subs()]
    return {"items": sorted(out, key=lambda d: -float(d.get("created") or 0))}


@app.delete("/api/push/devices/{pid}")
async def push_device_remove(pid: str):
    if not storage.delete_push_sub(pid):
        raise HTTPException(404, "That device isn't on the list.")
    return {"ok": True}


@app.post("/api/push/test")
async def push_test():
    """A test notification to every device of yours."""
    if _rate_limited(storage.get_scope()):
        raise HTTPException(429, "Give it a moment before trying again.")
    if not _vapid():
        raise HTTPException(503, "Phone notifications aren't set up on this server.")
    if not storage.list_push_subs():
        raise HTTPException(404, "No device has notifications on yet.")
    discreet = bool(userprefs.get().get("discreet_title"))
    r = await _push_to_account({"title": "New message" if discreet else "LANTERN",
                                "body": "" if discreet else "Notifications are on. Check-ins will arrive here.",
                                "hash": "#/preferences/checkins", "tag": "lantern-test", "discreet": discreet})
    if not r["sent"]:
        raise HTTPException(502, "The notification couldn't be delivered. Turn notifications off and on again on that device.")
    return dict(r, ok=True)


# --- auto chapter export ("morning save") ------------------------------------

@app.on_event("startup")
async def _start_auto_chapters():
    """Opt-in daily export of every story to the chapters dir (RP_AUTO_CHAPTERS=1).
    In accounts mode it iterates every user's scope so hosted stories aren't missed."""
    if AUTO_CHAPTERS:
        scopes_fn = (lambda: [u["id"] for u in auth.list_users()]) if auth.accounts_enabled() else None
        _spawn_bg(chapters.auto_loop(_chapters_dir, CHAPTERS_HOUR, scopes_fn=scopes_fn))


@app.on_event("startup")
async def _start_vault_index():
    """Index the Obsidian vault once at startup so world memory is ready. In
    accounts mode this is skipped — each player's world memory is per-player and
    builds on demand (their Reindex button / automatically after they export)."""
    d = _vault_dir()
    if d and not auth.accounts_enabled():
        async def _bg():
            try:
                await vault.reindex(d, _embed_model(), OLLAMA_URL)
            except Exception:
                pass
        _spawn_bg(_bg())


# --- static UI ----------------------------------------------------------------

app.mount("/static", StaticFiles(directory=STATIC), name="static")
# /avatars and /backgrounds are served by scope-aware routes above (per-user in
# accounts mode), not static mounts, so one tester can't read another's media.


@app.get("/")
async def index():
    # Serve index.html with a cache-buster stamped onto the app's JS/CSS, so a
    # browser never runs a stale cached script against a freshly deployed page
    # (a mismatch crashes the app). The stamp changes whenever either file does.
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    try:
        files = [STATIC / n for n in ("app.js", "style.css", "i18n.js")] + sorted((STATIC / "i18n").glob("*.json"))
        ver = max(int(p.stat().st_mtime) for p in files if p.exists())
    except (OSError, ValueError):
        ver = 0
    html = (html.replace("/static/app.js", f"/static/app.js?v={ver}")
                .replace("/static/style.css", f"/static/style.css?v={ver}")
                .replace("/static/i18n.js", f"/static/i18n.js?v={ver}"))   # its catalogs use the same stamp
    return Response(html, media_type="text/html; charset=utf-8")


@app.get("/help")
async def help_page():
    # Standalone, self-contained guide for testers (how to set up & play).
    return FileResponse(STATIC / "help.html")


# Where "Support LANTERN" sends people: a Patreon / Ko-fi / SubscribeStar… page, set by the
# operator as LANTERN_SUPPORT_URL in /etc/lantern.env (optional LANTERN_SUPPORT_LABEL names it).
# Unset, the page says donations are paused and the app hides its Support buttons. Nothing
# personal lives in the code.
_SUPPORT_NAMES = (("patreon.com", "Patreon"), ("ko-fi.com", "Ko-fi"), ("subscribestar", "SubscribeStar"),
                  ("buymeacoffee.com", "Buy Me a Coffee"), ("liberapay.com", "Liberapay"),
                  ("opencollective.com", "Open Collective"), ("github.com/sponsors", "GitHub Sponsors"),
                  ("paypal.", "PayPal"))


def support_link() -> tuple[str, str]:
    """(url, label) for the support page, or ("", "") when none is set or it isn't a web address."""
    url = os.environ.get("LANTERN_SUPPORT_URL", "").strip()
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return "", ""
    if u.scheme not in ("https", "http") or not host or any(ch.isspace() for ch in url):
        return "", ""
    label = " ".join(os.environ.get("LANTERN_SUPPORT_LABEL", "").split())[:40]
    if not label:
        where = host + u.path.lower()
        label = next((name for key, name in _SUPPORT_NAMES if key in where), host.removeprefix("www."))
    return url, label


@app.get("/donate")
async def donate_page():
    # Standalone "Support LANTERN" page: one button to the configured page, or a "paused" note.
    page = (STATIC / "donate.html").read_text(encoding="utf-8")
    url, label = support_link()
    drop = "off" if url else "on"
    page = re.sub(rf"<!--support-{drop}-->.*?<!--/support-{drop}-->", "", page, flags=re.S)
    page = (page.replace("{{SUPPORT_URL}}", _html.escape(url, quote=True))
                .replace("{{SUPPORT_LABEL}}", _html.escape(label)))
    return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/terms")
async def terms_page():
    # Standalone user agreement, linked from the signup checkbox.
    return FileResponse(STATIC / "terms.html")


@app.get("/contact")
async def contact_page():
    # Standalone contact form; posts to /api/contact.
    return FileResponse(STATIC / "contact.html")


@app.get("/safety")
async def safety_page():
    # Public safety page: the AI notice, crisis resources, the published crisis
    # protocol (CA SB 243), the hard lines, and the TAKE IT DOWN removal form.
    return FileResponse(STATIC / "safety.html")


@app.get("/content-policy")
async def content_policy_page():
    # Public content policy: what's allowed, what's banned, how it's enforced.
    return FileResponse(STATIC / "content-policy.html")


@app.get("/inbox")
async def inbox_page():
    # Operator-only triage inbox for contact messages (pitches for design or
    # development work go to their own Work offers folder). The page shell is public; its data comes from
    # /api/admin/contacts, which is admin-session gated, so non-admins see nothing.
    return FileResponse(STATIC / "inbox.html")
