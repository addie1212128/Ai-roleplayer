"""JSON-file storage for characters, stories, lorebooks, and personas.

Everything lives under ./data/ (git-ignored) so the user's own content stays
local. Bundled example characters in ./presets/characters/ are copied in on
first run. Writes are atomic (temp file + os.replace) so a crash or a second
writer can't leave a half-written / corrupt file.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

# IDs become filenames, so restrict them to a safe charset. This blocks path
# traversal (e.g. a client-supplied id of "../../tmp/x") on every store.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _safe_id(oid) -> bool:
    return isinstance(oid, str) and _ID_RE.match(oid) is not None

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CHAR_DIR = DATA / "characters"
STORY_DIR = DATA / "stories"
LORE_DIR = DATA / "lorebooks"
PERSONA_DIR = DATA / "personas"
ITEM_DIR = DATA / "items"
GROUP_DIR = DATA / "groups"
LOCATION_DIR = DATA / "locations"
AVATAR_DIR = DATA / "avatars"
VEC_DIR = DATA / "vectors"
SAMPLER_DIR = DATA / "sampler_presets"
BG_DIR = DATA / "backgrounds"
VOICES_DIR = DATA / "voices"        # reference clips for cloned TTS (per-character + library)
VOICELIB_DIR = DATA / "voicelib"    # named, reusable voice records (the voice library)
PRESET_DIR = ROOT / "presets" / "characters"

_DIRS = (CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR, LOCATION_DIR, AVATAR_DIR, VEC_DIR, SAMPLER_DIR, BG_DIR, VOICES_DIR, VOICELIB_DIR)


def use_data_dir(path) -> None:
    """Point every store at a new data root (used by tests)."""
    global DATA, CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR, LOCATION_DIR, AVATAR_DIR, VEC_DIR, SAMPLER_DIR, BG_DIR, VOICES_DIR, VOICELIB_DIR, _DIRS
    DATA = Path(path)
    CHAR_DIR = DATA / "characters"
    STORY_DIR = DATA / "stories"
    LORE_DIR = DATA / "lorebooks"
    PERSONA_DIR = DATA / "personas"
    ITEM_DIR = DATA / "items"
    GROUP_DIR = DATA / "groups"
    LOCATION_DIR = DATA / "locations"
    AVATAR_DIR = DATA / "avatars"
    VEC_DIR = DATA / "vectors"
    SAMPLER_DIR = DATA / "sampler_presets"
    BG_DIR = DATA / "backgrounds"
    VOICES_DIR = DATA / "voices"
    VOICELIB_DIR = DATA / "voicelib"
    _DIRS = (CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR, LOCATION_DIR, AVATAR_DIR, VEC_DIR, SAMPLER_DIR, BG_DIR, VOICES_DIR, VOICELIB_DIR)


# --- optional per-user scope (multi-tenant prep) -----------------------------
# A hosted LANTERN will serve many people, each with a fully isolated world. The
# seam lives here, dormant: with no scope set (the default — and all the app does
# today) every store uses the flat data/ layout above, byte-for-byte unchanged.
# Set a scope for the current async context (e.g. per web request) and that user's
# documents live under data/users/<uid>/… instead, read and written in complete
# isolation. Media (avatars/backgrounds) stay global for now — scoping served
# static files is a separate step.
_scope: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("rp_scope", default=None)


def set_scope(uid: Optional[str]):
    """Scope every document store to data/users/<uid>/ for this async context.
    Returns a token for reset_scope(); an unsafe/empty uid clears the scope."""
    return _scope.set(uid if _safe_id(uid) else None)


def reset_scope(token) -> None:
    try:
        _scope.reset(token)
    except (ValueError, LookupError):
        pass


def get_scope() -> Optional[str]:
    return _scope.get()


@contextlib.contextmanager
def using_scope(uid: Optional[str]):
    """`with storage.using_scope(uid): ...` — scope reads/writes to one user."""
    tok = set_scope(uid)
    try:
        yield
    finally:
        reset_scope(tok)


def _dir(base: Path) -> Path:
    """Map a base store dir to the active scope's copy, or itself when unscoped."""
    uid = _scope.get()
    if uid and _safe_id(uid):
        return DATA / "users" / uid / base.name
    return base


def scoped_dir(base: Path) -> Path:
    """Public: the active scope's copy of a base dir (for media served/stored
    per user). Returns `base` unchanged when no scope is set."""
    return _dir(base)


def _ensure_dirs() -> None:
    for d in _DIRS:
        _dir(d).mkdir(parents=True, exist_ok=True)


def seed_presets() -> None:
    _ensure_dirs()
    if any(CHAR_DIR.glob("*.json")):
        return
    if PRESET_DIR.exists():
        for f in PRESET_DIR.glob("*.json"):
            shutil.copy(f, CHAR_DIR / f.name)


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def _read(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write(path: Path, obj: dict, compact: bool = False) -> None:
    """Atomic write: serialize to a temp file in the same dir, then os.replace.
    `compact` drops pretty-printing for hot/large files (stories, vectors)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = (json.dumps(obj, ensure_ascii=False) if compact
            else json.dumps(obj, indent=2, ensure_ascii=False))
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # atomic on POSIX and Windows


def _list(dir_: Path) -> list[dict]:
    _ensure_dirs()
    dir_ = _dir(dir_)
    return [o for f in sorted(dir_.glob("*.json")) if (o := _read(f))]


# Generic, id-validated document CRUD shared by every store.

def _doc_get(dir_: Path, oid) -> Optional[dict]:
    if not _safe_id(oid):
        return None
    return _read(_dir(dir_) / f"{oid}.json")


def _doc_save(dir_: Path, doc: dict, compact: bool = False) -> dict:
    # A missing OR unsafe id is replaced with a fresh one, so a client can
    # never steer the write path outside its store.
    if not _safe_id(doc.get("id")):
        doc["id"] = new_id()
        doc["created"] = time.time()
    doc["updated"] = time.time()
    _write(_dir(dir_) / f"{doc['id']}.json", doc, compact=compact)
    return doc


def _doc_delete(dir_: Path, oid) -> bool:
    if not _safe_id(oid):
        return False
    f = _dir(dir_) / f"{oid}.json"
    if f.exists():
        f.unlink()
        return True
    return False


# ----- characters -------------------------------------------------------------

def list_characters() -> list[dict]:
    chars = _list(CHAR_DIR)
    # Pinned first, then alphabetical.
    chars.sort(key=lambda c: (not bool(c.get("pinned")), c.get("name", "").lower()))
    return chars


def get_character(cid: str) -> Optional[dict]:
    return _doc_get(CHAR_DIR, cid)


def save_character(char: dict) -> dict:
    return _doc_save(CHAR_DIR, char)


def delete_character(cid: str) -> bool:
    return _doc_delete(CHAR_DIR, cid)


# ----- stories ----------------------------------------------------------------

def list_stories() -> list[dict]:
    out = []
    for s in _list(STORY_DIR):
        out.append({
            "id": s.get("id"),
            "title": s.get("title", "Untitled"),
            "character_id": s.get("character_id"),
            "character_name": s.get("character_name"),
            "model": s.get("model"),
            "updated": s.get("updated", 0),
            "turns": len(s.get("messages", [])),
            "tags": s.get("tags") or [],
            "pinned": bool(s.get("pinned")),
            "background_image": s.get("background_image"),
        })
    # Pinned first, then most-recently-updated.
    out.sort(key=lambda s: (not s["pinned"], -s.get("updated", 0)))
    return out


def get_story(sid: str) -> Optional[dict]:
    return _doc_get(STORY_DIR, sid)


def save_story(story: dict) -> dict:
    return _doc_save(STORY_DIR, story, compact=True)  # hot path, can be large


def delete_story(sid: str) -> bool:
    ok = _doc_delete(STORY_DIR, sid)
    if ok and _safe_id(sid):  # drop the vector sidecar too
        vf = _dir(VEC_DIR) / f"{sid}.json"
        if vf.exists():
            try:
                vf.unlink()
            except OSError:
                pass
    return ok


# ----- vector stores (RAG, optional) -----------------------------------------

def get_vec(sid: str) -> Optional[dict]:
    return _doc_get(VEC_DIR, sid) if _safe_id(sid) else None


def save_vec(sid: str, data: dict) -> None:
    if _safe_id(sid):
        _write(_dir(VEC_DIR) / f"{sid}.json", data, compact=True)  # vectors are large


# ----- lorebooks --------------------------------------------------------------

def list_lorebooks() -> list[dict]:
    books = _list(LORE_DIR)
    books.sort(key=lambda b: b.get("name", "").lower())
    return books


def get_lorebook(bid: str) -> Optional[dict]:
    return _doc_get(LORE_DIR, bid)


def save_lorebook(book: dict) -> dict:
    return _doc_save(LORE_DIR, book)


def delete_lorebook(bid: str) -> bool:
    return _doc_delete(LORE_DIR, bid)


# ----- personas ---------------------------------------------------------------

def list_personas() -> list[dict]:
    return _list(PERSONA_DIR)


def get_persona(pid: str) -> Optional[dict]:
    return _doc_get(PERSONA_DIR, pid)


def save_persona(persona: dict) -> dict:
    return _doc_save(PERSONA_DIR, persona)


def delete_persona(pid: str) -> bool:
    return _doc_delete(PERSONA_DIR, pid)


# ----- items (recurring objects / outfits / companions) -----------------------

def list_items() -> list[dict]:
    items = _list(ITEM_DIR)
    items.sort(key=lambda it: it.get("name", "").lower())
    return items


def get_item(iid: str) -> Optional[dict]:
    return _doc_get(ITEM_DIR, iid)


def save_item(item: dict) -> dict:
    return _doc_save(ITEM_DIR, item)


def delete_item(iid: str) -> bool:
    return _doc_delete(ITEM_DIR, iid)


# ----- social groups (factions / families / guilds) ---------------------------

def list_groups() -> list[dict]:
    groups = _list(GROUP_DIR)
    groups.sort(key=lambda g: g.get("name", "").lower())
    return groups


def get_group(gid: str) -> Optional[dict]:
    return _doc_get(GROUP_DIR, gid)


def save_group(group: dict) -> dict:
    return _doc_save(GROUP_DIR, group)


def delete_group(gid: str) -> bool:
    return _doc_delete(GROUP_DIR, gid)


# ----- locations (places a story happens in) ----------------------------------

def list_locations() -> list[dict]:
    locs = _list(LOCATION_DIR)
    locs.sort(key=lambda l: l.get("name", "").lower())
    return locs


def get_location(lid: str) -> Optional[dict]:
    return _doc_get(LOCATION_DIR, lid)


def save_location(loc: dict) -> dict:
    return _doc_save(LOCATION_DIR, loc)


def delete_location(lid: str) -> bool:
    return _doc_delete(LOCATION_DIR, lid)


# ----- voice library (named, reusable cloned-TTS voices) ----------------------

def list_voices() -> list[dict]:
    voices = _list(VOICELIB_DIR)
    voices.sort(key=lambda v: v.get("name", "").lower())
    return voices


def get_voice(vid: str) -> Optional[dict]:
    return _doc_get(VOICELIB_DIR, vid)


def save_voice(voice: dict) -> dict:
    return _doc_save(VOICELIB_DIR, voice)


def delete_voice(vid: str) -> bool:
    return _doc_delete(VOICELIB_DIR, vid)


# ----- sampler presets (named generation-setting bundles) ---------------------

def list_sampler_presets() -> list[dict]:
    items = _list(SAMPLER_DIR)
    items.sort(key=lambda p: p.get("name", "").lower())
    return items


def get_sampler_preset(pid: str) -> Optional[dict]:
    return _doc_get(SAMPLER_DIR, pid)


def save_sampler_preset(preset: dict) -> dict:
    return _doc_save(SAMPLER_DIR, preset)


def delete_sampler_preset(pid: str) -> bool:
    return _doc_delete(SAMPLER_DIR, pid)


# ----- accounts (GLOBAL — users / invites / sessions; NEVER per-user scoped) ---
# Multi-tenant auth data lives outside every user's sandbox, so it is stored
# directly under data/_accounts/<kind>/ and bypasses the _dir() scope entirely.

def is_safe_id(oid) -> bool:
    return _safe_id(oid)


def _accounts_root() -> Path:
    return DATA / "_accounts"


def account_get(kind: str, key: str) -> Optional[dict]:
    if not _safe_id(key):
        return None
    return _read(_accounts_root() / kind / f"{key}.json")


def account_save(kind: str, key: str, doc: dict) -> None:
    if _safe_id(key):
        _write(_accounts_root() / kind / f"{key}.json", doc)


def account_list(kind: str) -> list[dict]:
    d = _accounts_root() / kind
    if not d.exists():
        return []
    return [o for f in sorted(d.glob("*.json")) if (o := _read(f))]


def account_delete(kind: str, key: str) -> bool:
    if not _safe_id(key):
        return False
    f = _accounts_root() / kind / f"{key}.json"
    if f.exists():
        f.unlink()
        return True
    return False


# ----- shared cards (GLOBAL — the community sharing center) --------------------
# Published cards are visible to every user, so they live outside the per-user
# sandbox, directly under data/_shared/<kind>/ (bypassing the _dir() scope).
# kinds: "cards" (published cards), "reports" (abuse reports).

def _shared_root() -> Path:
    return DATA / "_shared"


def shared_get(kind: str, key: str) -> Optional[dict]:
    if not _safe_id(key):
        return None
    return _read(_shared_root() / kind / f"{key}.json")


def shared_save(kind: str, key: str, doc: dict) -> None:
    if _safe_id(key):
        _write(_shared_root() / kind / f"{key}.json", doc)


def shared_list(kind: str) -> list[dict]:
    d = _shared_root() / kind
    if not d.exists():
        return []
    return [o for f in sorted(d.glob("*.json")) if (o := _read(f))]


def shared_delete(kind: str, key: str) -> bool:
    if not _safe_id(key):
        return False
    f = _shared_root() / kind / f"{key}.json"
    if f.exists():
        f.unlink()
        return True
    return False


# ----- profile photos (GLOBAL — a user's public avatar, keyed by uid) ----------
# Profile photos are shown to OTHER users (social profiles), so unlike per-user
# character avatars they must live outside anyone's scope. They sit under the
# global accounts root and are served (to signed-in users) via /pfp/<uid>.<ext>.

def profile_photo_dir() -> Path:
    return _accounts_root() / "profile_photos"


def save_profile_photo(uid: str, raw: bytes, ext: str) -> Optional[str]:
    """Write a user's profile photo; returns the servable filename (<uid>.<ext>)."""
    if not _safe_id(uid):
        return None
    d = profile_photo_dir()
    d.mkdir(parents=True, exist_ok=True)
    for p in d.glob(f"{uid}.*"):   # drop any previous photo (ext may differ)
        try:
            p.unlink()
        except OSError:
            pass
    (d / f"{uid}.{ext}").write_bytes(raw)
    return f"{uid}.{ext}"


def find_profile_photo(uid: str) -> Optional[Path]:
    if not _safe_id(uid):
        return None
    d = profile_photo_dir()
    hits = sorted(d.glob(f"{uid}.*")) if d.exists() else []
    return hits[0] if hits else None


def delete_profile_photo(uid: str) -> bool:
    if not _safe_id(uid):
        return False
    d = profile_photo_dir()
    gone = False
    for p in (d.glob(f"{uid}.*") if d.exists() else []):
        try:
            p.unlink()
            gone = True
        except OSError:
            pass
    return gone
