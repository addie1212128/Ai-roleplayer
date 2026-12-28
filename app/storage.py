"""Storage for characters, stories, lorebooks, personas and the rest.

Documents live in a single SQLite database (./data/lantern.db, git-ignored) —
one `docs` table keyed by (collection, scope, id) with the JSON payload in a
column. SQLite gives us atomic, durable writes and crash-safety for free, and
one file instead of tens of thousands of little JSONs.

Binary/large sidecars stay on the filesystem under ./data/: media (avatars,
backgrounds, voice clips, profile photos) and the optional RAG vector caches —
they're served straight from disk or regenerable, so there's no reason to pull
them into the DB.

Legacy installs that still have per-document *.json files are imported into
SQLite automatically on first run (see migrate_json_to_sqlite), once.

The public API (list_*/get_*/save_*/delete_*, account_*, shared_*, the scope
helpers, media helpers) is unchanged, so nothing else in the app had to move.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

# IDs are used as primary keys (and, for media, filenames), so restrict them to
# a safe charset. This blocks path traversal (e.g. a client-supplied id of
# "../../tmp/x") on every store.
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
IMAGES_DIR = DATA / "images"        # generated images (the image studio gallery)
GALLERY_DIR = DATA / "gallery"      # gallery metadata docs (prompt, size, seed, …)
RULECARD_DIR = DATA / "rulecards"   # the player's own rule cards (played into stories)
PRESET_DIR = ROOT / "presets" / "characters"

# Document collections (stored in SQLite). Their *_DIR constants double as the
# collection name (via .name) and, historically, the on-disk dir we migrate from.
_DOC_BASES = (CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR,
              LOCATION_DIR, SAMPLER_DIR, VOICELIB_DIR, GALLERY_DIR, RULECARD_DIR)
# Filesystem stores (media + regenerable vector caches) — these stay as files.
_FILE_DIRS = (AVATAR_DIR, VEC_DIR, BG_DIR, VOICES_DIR, IMAGES_DIR)
_DIRS = _DOC_BASES + _FILE_DIRS


def _rebind_dirs() -> None:
    global CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR
    global LOCATION_DIR, AVATAR_DIR, VEC_DIR, SAMPLER_DIR, BG_DIR, VOICES_DIR
    global VOICELIB_DIR, IMAGES_DIR, GALLERY_DIR, RULECARD_DIR, _DOC_BASES, _FILE_DIRS, _DIRS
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
    IMAGES_DIR = DATA / "images"
    GALLERY_DIR = DATA / "gallery"
    RULECARD_DIR = DATA / "rulecards"
    _DOC_BASES = (CHAR_DIR, STORY_DIR, LORE_DIR, PERSONA_DIR, ITEM_DIR, GROUP_DIR,
                  LOCATION_DIR, SAMPLER_DIR, VOICELIB_DIR, GALLERY_DIR, RULECARD_DIR)
    _FILE_DIRS = (AVATAR_DIR, VEC_DIR, BG_DIR, VOICES_DIR, IMAGES_DIR)
    _DIRS = _DOC_BASES + _FILE_DIRS


def use_data_dir(path) -> None:
    """Point every store at a new data root (used by tests)."""
    global DATA
    DATA = Path(path)
    _rebind_dirs()
    _init_db()


# --- SQLite document backend --------------------------------------------------
# One table holds every document store. `collection` is the store name
# (characters, stories, …, or "_acct_<kind>"/"_shared_<kind>" for the global
# stores); `scope` is the per-user uid, or "" for the flat/unscoped and global
# stores. A per-op connection keeps things thread-simple (each connection is
# created and used in one thread); a module lock serializes writes.
_db_lock = threading.Lock()
_inited: "set[str]" = set()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    collection TEXT NOT NULL,
    scope      TEXT NOT NULL,
    id         TEXT NOT NULL,
    data       TEXT NOT NULL,
    updated    REAL,
    PRIMARY KEY (collection, scope, id)
);
CREATE INDEX IF NOT EXISTS idx_docs_cs ON docs (collection, scope);
"""


def _db_path() -> Path:
    return DATA / "lantern.db"


def _conn() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    p = _db_path()
    c = sqlite3.connect(p, timeout=30.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    if str(p) not in _inited:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(_SCHEMA)
        c.commit()
        _inited.add(str(p))
    return c


def _init_db() -> None:
    with _conn():
        pass


def _db_get(collection: str, scope: str, oid: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute(
            "SELECT data FROM docs WHERE collection=? AND scope=? AND id=?",
            (collection, scope, oid)).fetchone()
    return json.loads(row["data"]) if row else None


def _db_put(collection: str, scope: str, oid: str, doc: dict, updated: float) -> None:
    data = json.dumps(doc, ensure_ascii=False)
    with _db_lock, _conn() as c:
        c.execute(
            "INSERT INTO docs (collection, scope, id, data, updated) VALUES (?,?,?,?,?) "
            "ON CONFLICT(collection, scope, id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
            (collection, scope, oid, data, updated))


def _db_delete(collection: str, scope: str, oid: str) -> bool:
    with _db_lock, _conn() as c:
        cur = c.execute(
            "DELETE FROM docs WHERE collection=? AND scope=? AND id=?",
            (collection, scope, oid))
        return cur.rowcount > 0


def _db_list(collection: str, scope: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT data FROM docs WHERE collection=? AND scope=? ORDER BY id",
            (collection, scope)).fetchall()
    return [json.loads(r["data"]) for r in rows]


# --- optional per-user scope (multi-tenant) ----------------------------------
# A hosted LANTERN serves many people, each with a fully isolated world. With no
# scope set (local single-user mode) every store uses scope "" — the flat
# layout. Set a scope for the current async context (per web request) and that
# user's documents live under scope=<uid>, read and written in complete
# isolation. Media (avatars/backgrounds/voices) still scope by directory.
_scope: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("rp_scope", default=None)


def set_scope(uid: Optional[str]):
    """Scope every document store to user <uid> for this async context.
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


def _scope_key() -> str:
    """The active scope's DB key: the uid, or "" when unscoped."""
    uid = _scope.get()
    return uid if (uid and _safe_id(uid)) else ""


def _dir(base: Path) -> Path:
    """Map a base store dir to the active scope's copy, or itself when unscoped.
    Used for filesystem stores (media + vectors)."""
    uid = _scope.get()
    if uid and _safe_id(uid):
        return DATA / "users" / uid / base.name
    return base


def scoped_dir(base: Path) -> Path:
    """Public: the active scope's copy of a base dir (for media served/stored
    per user). Returns `base` unchanged when no scope is set."""
    return _dir(base)


def _ensure_dirs() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    for d in _FILE_DIRS:
        _dir(d).mkdir(parents=True, exist_ok=True)


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def _read(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write(path: Path, obj: dict, compact: bool = False) -> None:
    """Atomic write (filesystem stores only: vectors). Serialize to a temp file
    in the same dir, then os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = (json.dumps(obj, ensure_ascii=False) if compact
            else json.dumps(obj, indent=2, ensure_ascii=False))
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # atomic on POSIX and Windows


# Generic, id-validated document CRUD shared by every store (SQLite-backed).

def _doc_get(dir_: Path, oid) -> Optional[dict]:
    if not _safe_id(oid):
        return None
    return _db_get(dir_.name, _scope_key(), oid)


def _doc_save(dir_: Path, doc: dict, compact: bool = False) -> dict:
    # A missing OR unsafe id is replaced with a fresh one, so a client can
    # never steer the write key outside its store. (compact is accepted for
    # call-site compatibility; SQLite always stores compact JSON.)
    if not _safe_id(doc.get("id")):
        doc["id"] = new_id()
        doc["created"] = time.time()
    doc["updated"] = time.time()
    _db_put(dir_.name, _scope_key(), doc["id"], doc, doc["updated"])
    return doc


def _doc_delete(dir_: Path, oid) -> bool:
    if not _safe_id(oid):
        return False
    return _db_delete(dir_.name, _scope_key(), oid)


def _list(dir_: Path) -> list[dict]:
    return _db_list(dir_.name, _scope_key())


def all_docs(base: Path) -> list[dict]:
    """Every full document in a store for the active scope (used by backup)."""
    return _db_list(base.name, _scope_key())


# ----- one-time legacy JSON -> SQLite migration -------------------------------

def migrate_json_to_sqlite() -> int:
    """Import any legacy per-document *.json files into SQLite. Idempotent:
    a sentinel row records that it ran, and inserts never overwrite existing
    rows, so re-running is safe. Returns the number of documents imported."""
    with _conn() as c:
        done = c.execute(
            "SELECT 1 FROM docs WHERE collection='_meta' AND scope='' AND id='migrated'"
        ).fetchone()
    if done:
        return 0

    rows: "list[tuple]" = []

    def _collect(collection: str, scope: str, directory: Path) -> None:
        if not directory.exists():
            return
        for f in sorted(directory.glob("*.json")):
            if not _safe_id(f.stem):   # the filename stem has always been the key
                continue
            obj = _read(f)
            if isinstance(obj, dict):
                upd = obj.get("updated") or obj.get("created") or time.time()
                rows.append((collection, scope, f.stem,
                             json.dumps(obj, ensure_ascii=False), upd))

    # flat (unscoped) document stores
    for base in _DOC_BASES:
        _collect(base.name, "", base)
    # per-user document stores under data/users/<uid>/<store>/
    users = DATA / "users"
    if users.exists():
        for ud in sorted(users.iterdir()):
            if ud.is_dir() and _safe_id(ud.name):
                for base in _DOC_BASES:
                    _collect(base.name, ud.name, ud / base.name)
    # global account stores (data/_accounts/<kind>/), excluding media dirs
    acc = _accounts_root()
    if acc.exists():
        for kd in sorted(acc.iterdir()):
            if kd.is_dir() and kd.name != "profile_photos":
                _collect(f"_acct_{kd.name}", "", kd)
    # global shared stores (data/_shared/<kind>/)
    sh = _shared_root()
    if sh.exists():
        for kd in sorted(sh.iterdir()):
            if kd.is_dir():
                _collect(f"_shared_{kd.name}", "", kd)

    with _db_lock, _conn() as c:
        if rows:
            c.executemany(
                "INSERT OR IGNORE INTO docs (collection, scope, id, data, updated) "
                "VALUES (?,?,?,?,?)", rows)
        c.execute(
            "INSERT OR IGNORE INTO docs (collection, scope, id, data, updated) "
            "VALUES ('_meta','','migrated',?,?)",
            (json.dumps({"at": time.time(), "count": len(rows)}), time.time()))
    return len(rows)


def seed_presets() -> None:
    _init_db()
    migrate_json_to_sqlite()        # pull in any legacy install's JSON first
    _ensure_dirs()
    # Seed the bundled example characters into the flat store on a fresh install.
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) FROM docs WHERE collection=? AND scope=''",
                      (CHAR_DIR.name,)).fetchone()[0]
    if n == 0 and PRESET_DIR.exists():
        rows = []
        for f in sorted(PRESET_DIR.glob("*.json")):
            if not _safe_id(f.stem):
                continue
            obj = _read(f)
            if isinstance(obj, dict):
                obj["id"] = f.stem
                obj.setdefault("created", time.time())
                rows.append((CHAR_DIR.name, "", f.stem,
                             json.dumps(obj, ensure_ascii=False), time.time()))
        if rows:
            with _db_lock, _conn() as c:
                c.executemany(
                    "INSERT OR IGNORE INTO docs (collection, scope, id, data, updated) "
                    "VALUES (?,?,?,?,?)", rows)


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

def count_user_messages() -> int:
    """Messages the player has written across their stories (the current scope)."""
    return sum(1 for s in _list(STORY_DIR) for m in (s.get("messages") or [])
               if isinstance(m, dict) and m.get("role") == "user")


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
            # What the library pages filter and count by:
            "world": s.get("world") or "",
            "lorebook_id": s.get("lorebook_id"),
            "member_ids": s.get("member_ids") or [],
            "off_record": bool(s.get("off_record")),   # kept out of memory + exports
            "cover_v": s.get("cover_v"),               # bumps when the cover is replaced
            "art_pending": s.get("art_pending"),       # a cover is being painted
            "cover_auto": s.get("cover_auto"),         # the cover was painted here (repaintable)
            "art_error": s.get("art_error"),
            # Check-ins (app/checkins.py): when you last played, and the last message
            # a character sent on its own (unread until you open the story).
            "last_turn_at": s.get("last_turn_at"),
            "user_turns": sum(1 for m in s.get("messages", []) if m.get("role") == "user"),
            "last_checkin_at": s.get("last_checkin_at"),
            "checkin_unread": s.get("checkin_unread"),
            "checkin_preview": s.get("checkin_preview"),
            "checkin_try_at": s.get("checkin_try_at"),
            "checkins_off": bool(s.get("checkins_off")),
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
    if ok and _safe_id(sid):  # drop the vector sidecar too (filesystem store)
        vf = _dir(VEC_DIR) / f"{sid}.json"
        if vf.exists():
            try:
                vf.unlink()
            except OSError:
                pass
    return ok


# ----- vector stores (RAG, optional; filesystem — large & regenerable) --------

def get_vec(sid: str) -> Optional[dict]:
    if not _safe_id(sid):
        return None
    return _read(_dir(VEC_DIR) / f"{sid}.json")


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


# --- rule cards: the player's own cards that change how a world works ---
def list_rulecards() -> list[dict]:
    cards = _list(RULECARD_DIR)
    cards.sort(key=lambda r: (r.get("name") or "").lower())
    return cards


def get_rulecard(rid: str) -> Optional[dict]:
    return _doc_get(RULECARD_DIR, rid)


def save_rulecard(card: dict) -> dict:
    return _doc_save(RULECARD_DIR, card)


def delete_rulecard(rid: str) -> bool:
    return _doc_delete(RULECARD_DIR, rid)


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


# ----- image gallery (free-prompt generated images; the image studio) ---------

def list_gallery() -> list[dict]:
    items = _list(GALLERY_DIR)
    items.sort(key=lambda g: g.get("created", 0), reverse=True)   # newest first
    return items


def get_gallery_item(gid: str) -> Optional[dict]:
    return _doc_get(GALLERY_DIR, gid)


def save_gallery_item(item: dict) -> dict:
    return _doc_save(GALLERY_DIR, item)


def delete_gallery_item(gid: str) -> bool:
    return _doc_delete(GALLERY_DIR, gid)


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
# Multi-tenant auth data lives outside every user's sandbox: stored in SQLite
# under collection "_acct_<kind>" with scope "". The _accounts_root() path is
# kept for the profile-photo media dir and for legacy migration.

def is_safe_id(oid) -> bool:
    return _safe_id(oid)


def _accounts_root() -> Path:
    return DATA / "_accounts"


def account_get(kind: str, key: str) -> Optional[dict]:
    if not _safe_id(key):
        return None
    return _db_get(f"_acct_{kind}", "", key)


def account_save(kind: str, key: str, doc: dict) -> None:
    if _safe_id(key):
        _db_put(f"_acct_{kind}", "", key, doc, time.time())


def account_list(kind: str) -> list[dict]:
    return _db_list(f"_acct_{kind}", "")


def account_delete(kind: str, key: str) -> bool:
    if not _safe_id(key):
        return False
    return _db_delete(f"_acct_{kind}", "", key)


# ----- shared cards (GLOBAL — the community sharing center) --------------------
# Published cards are visible to every user: SQLite collection "_shared_<kind>"
# with scope "". kinds: "cards", "reports", "user_reports".

def _shared_root() -> Path:
    return DATA / "_shared"


def shared_get(kind: str, key: str) -> Optional[dict]:
    if not _safe_id(key):
        return None
    return _db_get(f"_shared_{kind}", "", key)


def shared_save(kind: str, key: str, doc: dict) -> None:
    if _safe_id(key):
        _db_put(f"_shared_{kind}", "", key, doc, time.time())


def shared_list(kind: str) -> list[dict]:
    return _db_list(f"_shared_{kind}", "")


def shared_delete(kind: str, key: str) -> bool:
    if not _safe_id(key):
        return False
    return _db_delete(f"_shared_{kind}", "", key)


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


# ----- per-account preferences (SCOPED — Content & limits, discretion) ---------

# --- phone notifications: one Web Push subscription per device -------------------
# Scoped to the account (so deleting the account removes them) and kept out of
# the data export (device addresses, not anything you wrote).
PUSH_COLLECTION = Path("push_subs")


def list_push_subs() -> list[dict]:
    return _list(PUSH_COLLECTION)


def get_push_sub(pid: str) -> Optional[dict]:
    return _doc_get(PUSH_COLLECTION, pid)


def save_push_sub(doc: dict) -> dict:
    return _doc_save(PUSH_COLLECTION, doc)


def delete_push_sub(pid: str) -> bool:
    return _doc_delete(PUSH_COLLECTION, pid)


def get_user_prefs() -> Optional[dict]:
    """The signed-in user's preferences doc (the flat store in single-user mode)."""
    return _db_get("user_prefs", _scope_key(), "prefs")


def save_user_prefs(doc: dict) -> None:
    _db_put("user_prefs", _scope_key(), "prefs", doc, time.time())


def purge_scope(uid: str) -> int:
    """Delete EVERYTHING one account owns: every document in its scope (stories,
    characters, worlds, memories, preferences, gallery, …) and its media folder
    (portraits, images, voices, vectors). Returns how many documents went.
    Refuses an empty/unsafe id, so it can never touch the shared or flat store."""
    if not uid or not _safe_id(uid):
        return 0
    with _db_lock, _conn() as c:
        n = c.execute("DELETE FROM docs WHERE scope=?", (uid,)).rowcount
    import shutil
    shutil.rmtree(DATA / "users" / uid, ignore_errors=True)
    return n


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
