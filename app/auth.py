"""Accounts, invite codes, and sessions for multi-tenant (hosted) LANTERN.

Dormant unless **LANTERN_ACCOUNTS** is enabled — with it off (the default, and all
a local single-user setup needs) the app keeps its original behaviour exactly. With
it on, each person signs up with an invite code, logs in, and every request runs
under ``storage.set_scope(their id)`` so their world is fully isolated (Phase 0c).

Design notes:
  • Users, invites and sessions live in the GLOBAL accounts store
    (``storage.account_*``), never inside anyone's per-user sandbox.
  • Passwords are pbkdf2-hashed with a per-user salt (stdlib — no new deps).
  • Sessions are opaque, high-entropy, server-side tokens; the browser only holds
    the token in an httpOnly cookie, and logout/suspend delete it server-side.
  • Bootstrap: the FIRST account becomes the admin (optionally it must match the
    LANTERN_ADMIN username); everyone after needs a valid, unused invite code.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Optional

from . import storage

COOKIE = "lantern_session"
SESSION_TTL = 60 * 60 * 24 * 30          # 30 days
# Which version of the user agreement (static/terms.html) a new account agreed to.
# Bump this whenever the Terms change materially so the record stays meaningful.
TERMS_VERSION = "2026-12-04"
_PBKDF2_ROUNDS = 200_000
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
_INVITE_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
MAX_BIO = 500              # profile bio cap
MAX_DISPLAY_NAME = 40      # profile display-name cap


def accounts_enabled() -> bool:
    return os.environ.get("LANTERN_ACCOUNTS", "").strip().lower() in ("1", "true", "yes", "on")


def secure_cookies() -> bool:
    # Set LANTERN_SECURE_COOKIES=1 in production (behind HTTPS). Off locally so the
    # cookie is sent over plain http during dev/tests.
    return os.environ.get("LANTERN_SECURE_COOKIES", "").strip().lower() in ("1", "true", "yes", "on")


# ---- passwords ---------------------------------------------------------------

def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"),
                             bytes.fromhex(salt), _PBKDF2_ROUNDS)
    return salt, dk.hex()


def verify_password(password: str, salt: str, expected_hex: str) -> bool:
    try:
        _, got = hash_password(password, salt)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected_hex or "")


# ---- users -------------------------------------------------------------------

def get_user(uid: str) -> Optional[dict]:
    return storage.account_get("users", uid)


def list_users() -> list[dict]:
    return storage.account_list("users")


def find_user_by_username(username: str) -> Optional[dict]:
    u = (username or "").strip().lower()
    if not u:
        return None
    for rec in storage.account_list("users"):
        if rec.get("username", "").lower() == u:
            return rec
    return None


def public_user(user: Optional[dict]) -> Optional[dict]:
    """The safe view sent to the browser — never the hash/salt."""
    if not user:
        return None
    return {"id": user.get("id"), "username": user.get("username"),
            "role": user.get("role", "user"), "content_allowed": bool(user.get("content_allowed")),
            "suspended": bool(user.get("suspended")),
            "age_hold": age_held(user),
            "display_name": (user.get("display_name") or user.get("username")),
            "avatar_image": user.get("avatar_image"),
            "bio": user.get("bio", ""),
            "profile_hidden": bool(user.get("profile_hidden"))}


def _valid_username(name: str) -> bool:
    # Reject leading/trailing dots: the vault export runs the name through
    # safe_name(), which strips those, so ".alice" and "alice" would otherwise
    # share a Worlds/alice - …/ folder and cross-read each other's world memory.
    name = name or ""
    return bool(_USERNAME_RE.match(name)) and not name.startswith(".") and not name.endswith(".")


def signup(username, password, invite, age_confirmed, agreed_terms=False) -> tuple[Optional[dict], Optional[str]]:
    """Create an account. Returns (user, None) or (None, error-message).

    An account can't be created without confirming 18+ AND agreeing to the
    Terms — both are enforced here, not just in the browser, and the agreement
    (which version, and when) is recorded on the user.
    """
    username = (username or "").strip()
    if not _valid_username(username):
        return None, "Username must be 3–32 characters: letters, numbers, . _ -"
    if len(password or "") < 8:
        return None, "Password must be at least 8 characters."
    if not age_confirmed:
        return None, "You must confirm you are 18 or older."
    if not agreed_terms:
        return None, "You must read and agree to the Terms to create an account."
    if find_user_by_username(username):
        return None, "That username is already taken."

    is_first = len(storage.account_list("users")) == 0
    role, inv, via = "user", None, "invite"
    if is_first:
        admin_name = os.environ.get("LANTERN_ADMIN", "").strip()
        if admin_name and username.lower() != admin_name.lower():
            # Don't echo the configured admin name — that would let a stranger
            # learn it from this error and then register it first.
            return None, "The first account must be the designated administrator."
        role = "admin"
    else:
        # A good invite always works. Without one, signups must be open (a public test).
        invite = (invite or "").strip()
        if invite_usable(invite):
            inv = storage.account_get("invites", invite)
        elif signup_status()["open"]:
            inv, via = None, "open"
        elif not _INVITE_RE.match(invite):
            return None, "A valid invite code is required."
        else:
            return None, "That invite code is invalid or already used."

    salt, phash = hash_password(password)
    uid = storage.new_id()
    now = time.time()
    user = {"id": uid, "username": username, "salt": salt, "password_hash": phash,
            "role": role, "age_confirmed": True,
            "agreed_terms": True, "terms_version": TERMS_VERSION, "terms_agreed_at": now,
            "content_allowed": False, "suspended": False, "created": now}
    if not is_first:
        user["joined_via"] = via
    storage.account_save("users", uid, user)
    if inv is not None:
        inv["used_by"] = uid
        inv["used_at"] = time.time()
        storage.account_save("invites", inv["code"], inv)
    if via == "open" and not is_first:
        _note_open_signup()
    return user, None


# ---- login throttle (brute-force guard; in-memory, per process) -------------
_LOGIN_FAILS: dict = {}
_LOGIN_MAX = 8            # failed attempts allowed per window
_LOGIN_WINDOW = 300.0     # 5 minutes
_LOGIN_MAXKEYS = 4096     # cap the map so a spray of unique usernames can't grow it unbounded


def login_blocked(username: str) -> bool:
    key = (username or "").strip().lower()
    hits = [t for t in _LOGIN_FAILS.get(key, []) if t > time.time() - _LOGIN_WINDOW]
    if hits:
        _LOGIN_FAILS[key] = hits
    else:
        _LOGIN_FAILS.pop(key, None)   # drop a fully-expired key instead of keeping an empty list
    return len(hits) >= _LOGIN_MAX


def note_login_failure(username: str) -> None:
    key = (username or "").strip().lower()
    now = time.time()
    _LOGIN_FAILS.setdefault(key, []).append(now)
    if len(_LOGIN_FAILS) > _LOGIN_MAXKEYS:
        # Sweep out keys whose attempts have all aged out, so a flood of distinct
        # usernames can't grow the map without bound.
        cutoff = now - _LOGIN_WINDOW
        for k in [k for k, v in _LOGIN_FAILS.items() if not any(t > cutoff for t in v)]:
            _LOGIN_FAILS.pop(k, None)


def note_login_success(username: str) -> None:
    _LOGIN_FAILS.pop((username or "").strip().lower(), None)


def authenticate(username, password) -> Optional[dict]:
    user = find_user_by_username(username)
    if not user:
        return None
    if not verify_password(password or "", user.get("salt", ""), user.get("password_hash", "")):
        return None
    return user


def set_suspended(uid: str, suspended: bool) -> Optional[dict]:
    user = get_user(uid)
    if not user:
        return None
    user["suspended"] = bool(suspended)
    storage.account_save("users", uid, user)
    if suspended:
        destroy_user_sessions(uid)
    return user


def set_content_allowed(uid: str, allowed: bool) -> Optional[dict]:
    user = get_user(uid)
    if not user:
        return None
    user["content_allowed"] = bool(allowed)
    storage.account_save("users", uid, user)
    return user


def age_held(user: Optional[dict]) -> bool:
    """True while the account is held after saying it's under 18: non-sexual
    stories only, image tools paused, until an admin clears it. Separate from
    `content_allowed`, so clearing the hold restores whatever was approved."""
    return bool((user or {}).get("age_hold"))


def set_age_hold(uid: str, on: bool) -> Optional[dict]:
    user = get_user(uid)
    if not user:
        return None
    if on:
        user.setdefault("age_hold", {"since": time.time()})
    else:
        user.pop("age_hold", None)
    storage.account_save("users", uid, user)
    return user


# ---- profile (bio / display name / photo / privacy) --------------------------

def set_profile(uid: str, *, display_name=None, bio=None, hidden=None) -> Optional[dict]:
    """Update a user's editable profile fields. Only the args that are passed
    (not None) are changed; strings are trimmed and capped. Returns the user."""
    user = get_user(uid)
    if not user:
        return None
    if display_name is not None:
        user["display_name"] = (display_name or "").strip()[:MAX_DISPLAY_NAME]
    if bio is not None:
        user["bio"] = (bio or "").strip()[:MAX_BIO]
    if hidden is not None:
        user["profile_hidden"] = bool(hidden)
    storage.account_save("users", uid, user)
    return user


def change_password(uid: str, current: str, new: str) -> tuple[bool, Optional[str]]:
    """Self-serve password change: verify the current password first."""
    user = get_user(uid)
    if not user:
        return False, "Account not found."
    if not verify_password(current or "", user.get("salt", ""), user.get("password_hash", "")):
        return False, "Current password is incorrect."
    if len(new or "") < 8:
        return False, "New password must be at least 8 characters."
    user["salt"], user["password_hash"] = hash_password(new)
    storage.account_save("users", uid, user)
    return True, None


def admin_set_password(uid: str, new: str) -> tuple[bool, Optional[str]]:
    """Admin reset: set a user's password without the old one, and sign them out
    of every session so they must log in again with the new password."""
    user = get_user(uid)
    if not user:
        return False, "Account not found."
    if len(new or "") < 8:
        return False, "Password must be at least 8 characters."
    user["salt"], user["password_hash"] = hash_password(new)
    storage.account_save("users", uid, user)
    destroy_user_sessions(uid)
    return True, None


def set_avatar(uid: str, path: Optional[str]) -> Optional[dict]:
    """Set (or clear, with path=None) a user's profile-photo servable path."""
    user = get_user(uid)
    if not user:
        return None
    if path:
        user["avatar_image"] = path
    else:
        user.pop("avatar_image", None)
    storage.account_save("users", uid, user)
    return user


# ---- open signups ------------------------------------------------------------
# The admin can open signups so anyone can make an account without an invite (a public
# test), optionally closing again by themselves after `cap` new accounts. Invite codes keep
# working either way. Kept with the account data, as settings/"signup".

SIGNUP_CAP_MAX = 100000


def _signup_doc() -> dict:
    return storage.account_get("settings", "signup") or {}


def signup_status() -> dict:
    """Whether anyone can sign up right now, and how many have since signups opened."""
    d = _signup_doc()
    return {"open": bool(d.get("open")), "cap": int(d.get("cap") or 0),
            "joined": int(d.get("joined") or 0), "closed_reason": d.get("closed_reason") or ""}


def set_signup_open(open_: bool, cap: int = 0, by: str = "") -> dict:
    """Open or close signups. Opening from closed counts new accounts from zero; changing
    the cap while open keeps the count (and closes at once if it's already reached)."""
    d = _signup_doc()
    try:
        cap = max(0, min(SIGNUP_CAP_MAX, int(cap or 0)))
    except (TypeError, ValueError):
        cap = 0
    if open_ and not d.get("open"):
        d.update(joined=0, opened_at=time.time(), opened_by=by)
    d.update(open=bool(open_), cap=cap, closed_reason="" if open_ else "admin")
    if open_ and cap and int(d.get("joined") or 0) >= cap:
        d.update(open=False, closed_reason="cap")
    storage.account_save("settings", "signup", d)
    return signup_status()


def _note_open_signup() -> None:
    d = _signup_doc()
    d["joined"] = int(d.get("joined") or 0) + 1
    if d.get("cap") and d["joined"] >= int(d["cap"]):
        d.update(open=False, closed_reason="cap", closed_at=time.time())
    storage.account_save("settings", "signup", d)


# ---- invites -----------------------------------------------------------------

def create_invite(created_by: str) -> dict:
    code = secrets.token_urlsafe(9)          # ~12 chars, url-safe (matches _INVITE_RE)
    inv = {"code": code, "created": time.time(), "created_by": created_by,
           "used_by": None, "used_at": None, "revoked": False}
    storage.account_save("invites", code, inv)
    return inv


def invite_usable(code: str) -> bool:
    """A real invite code that hasn't been used or revoked."""
    code = (code or "").strip()
    inv = storage.account_get("invites", code) if _INVITE_RE.match(code) else None
    return bool(inv) and not inv.get("used_by") and not inv.get("revoked")


def list_invites() -> list[dict]:
    return sorted(storage.account_list("invites"), key=lambda i: i.get("created", 0), reverse=True)


def revoke_invite(code: str) -> bool:
    inv = storage.account_get("invites", code)
    if not inv:
        return False
    inv["revoked"] = True
    storage.account_save("invites", code, inv)
    return True


# ---- sessions ----------------------------------------------------------------

def create_session(uid: str) -> str:
    sid = secrets.token_urlsafe(32)
    storage.account_save("sessions", sid, {"sid": sid, "uid": uid, "created": time.time()})
    return sid


def session_user(sid: Optional[str]) -> Optional[dict]:
    if not sid:
        return None
    s = storage.account_get("sessions", sid)
    if not s:
        return None
    if time.time() - float(s.get("created", 0)) > SESSION_TTL:
        storage.account_delete("sessions", sid)
        return None
    user = get_user(s.get("uid"))
    if not user or user.get("suspended"):
        return None
    return user


def destroy_session(sid: Optional[str]) -> None:
    if sid:
        storage.account_delete("sessions", sid)


def destroy_user_sessions(uid: str) -> int:
    n = 0
    for s in storage.account_list("sessions"):
        if s.get("uid") == uid and s.get("sid") and storage.account_delete("sessions", s["sid"]):
            n += 1
    return n


def user_for_request(request) -> Optional[dict]:
    """Resolve the logged-in user from the request's session cookie, or None."""
    return session_user(request.cookies.get(COOKIE))


# ---- app lock (a PIN in front of an already signed-in session) ---------------
# Discretion, not sign-in: someone who picks up your unlocked phone or laptop
# meets a PIN screen. Enforced on the server, so the lock can't be dismissed from
# the browser: while a session is locked every data endpoint answers 423 until
# the PIN is entered. A session locks when the page says so (idle timer, panic
# key, the lock button) and on its own once it has seen no request for the idle
# time — so reopening the site later starts locked.

LOCK_IDLE_CHOICES = (1, 5, 15, 60)       # minutes
LOCK_IDLE_DEFAULT = 5
LOCK_COOLDOWN_AFTER = 5                  # wrong PINs in a row, then a pause
LOCK_COOLDOWN_SECONDS = 30
LOCK_SIGNOUT_AFTER = 10                  # wrong PINs in a row, then signed out
_PIN_RE = re.compile(r"^\d{4,8}$")
_SEEN_WRITE_EVERY = 20                   # seconds; don't write the session on every request


def lock_info(user: Optional[dict]) -> dict:
    user = user or {}
    idle = int(user.get("lock_idle") or LOCK_IDLE_DEFAULT)
    return {"enabled": bool(user.get("lock_pin_hash")),
            "idle": idle if idle in LOCK_IDLE_CHOICES else LOCK_IDLE_DEFAULT}


def set_lock(uid: str, pin: str, password: str, idle: Optional[int] = None) -> tuple[bool, Optional[str]]:
    """Turn the lock on, or change the PIN. Needs the account password, so a
    passer-by with the open app can't set or change it."""
    user = get_user(uid)
    if not user:
        return False, "Account not found."
    if not verify_password(password or "", user.get("salt", ""), user.get("password_hash", "")):
        return False, "That password isn't right."
    if not _PIN_RE.match(str(pin or "")):
        return False, "Use a PIN of 4 to 8 digits."
    user["lock_pin_salt"], user["lock_pin_hash"] = hash_password(str(pin))
    if idle is not None:
        user["lock_idle"] = idle if idle in LOCK_IDLE_CHOICES else LOCK_IDLE_DEFAULT
    else:
        user.setdefault("lock_idle", LOCK_IDLE_DEFAULT)
    storage.account_save("users", uid, user)
    return True, None


def set_lock_idle(uid: str, idle: int) -> tuple[bool, Optional[str]]:
    user = get_user(uid)
    if not user:
        return False, "Account not found."
    if idle not in LOCK_IDLE_CHOICES:
        return False, "Pick 1, 5, 15 or 60 minutes."
    user["lock_idle"] = idle
    storage.account_save("users", uid, user)
    return True, None


def clear_lock(uid: str, password: str) -> tuple[bool, Optional[str]]:
    user = get_user(uid)
    if not user:
        return False, "Account not found."
    if not verify_password(password or "", user.get("salt", ""), user.get("password_hash", "")):
        return False, "That password isn't right."
    for k in ("lock_pin_hash", "lock_pin_salt"):
        user.pop(k, None)
    storage.account_save("users", uid, user)
    for sess in storage.account_list("sessions"):   # nothing stays locked behind it
        if sess.get("uid") == uid and sess.get("locked"):
            sess["locked"] = False
            storage.account_save("sessions", sess["sid"], sess)
    return True, None


def session_locked(sid: Optional[str], user: Optional[dict], touch: bool = True) -> bool:
    """Whether this session is locked right now. Locks it if it has been idle
    longer than the user's lock time; otherwise (touch) records the activity."""
    if not sid or not lock_info(user)["enabled"]:
        return False
    sess = storage.account_get("sessions", sid)
    if not sess:
        return False
    if sess.get("locked"):
        return True
    now = time.time()
    seen = float(sess.get("seen") or sess.get("created") or now)
    if now - seen > lock_info(user)["idle"] * 60:
        sess["locked"] = True
        storage.account_save("sessions", sid, sess)
        return True
    if touch and now - seen > _SEEN_WRITE_EVERY:
        sess["seen"] = now
        storage.account_save("sessions", sid, sess)
    return False


def lock_session(sid: Optional[str]) -> bool:
    sess = storage.account_get("sessions", sid) if sid else None
    if not sess:
        return False
    sess["locked"] = True
    storage.account_save("sessions", sid, sess)
    return True


def unlock_session(sid: Optional[str], user: dict, pin: str) -> tuple[bool, Optional[str], int]:
    """Check the PIN for this session. Returns (ok, error, status): status is 200,
    400 (wrong PIN), 429 (pausing after several wrong PINs) or 401 (too many —
    this session was signed out and needs the password again)."""
    sess = storage.account_get("sessions", sid) if sid else None
    if not sess or not lock_info(user)["enabled"]:
        return True, None, 200
    now = time.time()
    if float(sess.get("pin_wait_until") or 0) > now:
        wait = int(float(sess["pin_wait_until"]) - now) + 1
        return False, f"Too many tries. Wait {wait} seconds.", 429
    if verify_password(str(pin or ""), user.get("lock_pin_salt", ""), user.get("lock_pin_hash", "")):
        sess.update({"locked": False, "seen": now, "pin_fails": 0, "pin_wait_until": 0})
        storage.account_save("sessions", sid, sess)
        return True, None, 200
    fails = int(sess.get("pin_fails") or 0) + 1
    if fails >= LOCK_SIGNOUT_AFTER:
        destroy_session(sid)
        return False, "Too many wrong PINs. Sign in again with your password.", 401
    sess["pin_fails"] = fails
    if fails % LOCK_COOLDOWN_AFTER == 0:
        sess["pin_wait_until"] = now + LOCK_COOLDOWN_SECONDS
    storage.account_save("sessions", sid, sess)
    left = LOCK_SIGNOUT_AFTER - fails
    return False, f"That PIN isn't right. {left} {'try' if left == 1 else 'tries'} left before you're signed out.", 400


# ---- deleting an account -----------------------------------------------------

def delete_user(uid: str) -> bool:
    """Remove the account record and every session. (Its data is purged by the
    caller: storage.purge_scope, social.purge_user, the profile photo.)"""
    if not uid or not get_user(uid):
        return False
    destroy_user_sessions(uid)
    storage.account_delete("users", uid)
    return True
