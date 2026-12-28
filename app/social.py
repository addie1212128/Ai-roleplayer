"""Social layer for the account/profile page: follows, blocks, favorites, stats.

All of this is cross-user, so (like users/invites and shared cards) it lives in
the GLOBAL account store — never inside anyone's per-user sandbox:

  follows   — one doc per edge, id "<follower>_<followee>"
  blocks    — one doc per edge, id "<blocker>_<blocked>"
  favorites — one doc per favorite, id "<uid>_<kind>_<ref>"  (kind: story | card)

Profile fields themselves (display_name, bio, avatar_image, profile_hidden) live
on the user record and are managed in app/auth.py. A favorite of a published
community card also bumps a running `favorites` count on that card, which (with
clone count) feeds the author's "interactions" stat.
"""
from __future__ import annotations

import time
from typing import Optional

from . import cardstats, storage

FAV_KINDS = ("story", "card")


def _edge(a: str, b: str) -> Optional[str]:
    if storage.is_safe_id(a) and storage.is_safe_id(b):
        eid = f"{a}_{b}"
        if storage.is_safe_id(eid):
            return eid
    return None


# --- follows ------------------------------------------------------------------

def is_following(follower: str, followee: str) -> bool:
    eid = _edge(follower, followee)
    return bool(eid and storage.account_get("follows", eid))


def follow(follower: str, followee: str) -> bool:
    """Follow, unless it's yourself or either side has blocked the other."""
    if not follower or not followee or follower == followee:
        return False
    if blocked_between(follower, followee):
        return False
    eid = _edge(follower, followee)
    if not eid:
        return False
    if storage.account_get("follows", eid):
        return True
    storage.account_save("follows", eid, {
        "id": eid, "follower": follower, "followee": followee, "created": time.time()})
    return True


def unfollow(follower: str, followee: str) -> bool:
    eid = _edge(follower, followee)
    return bool(eid and storage.account_delete("follows", eid))


def followers(uid: str) -> list[str]:
    return [e.get("follower") for e in storage.account_list("follows")
            if e.get("followee") == uid and e.get("follower")]


def following(uid: str) -> list[str]:
    return [e.get("followee") for e in storage.account_list("follows")
            if e.get("follower") == uid and e.get("followee")]


# --- blocks -------------------------------------------------------------------

def is_blocked(blocker: str, blocked: str) -> bool:
    """True if `blocker` has blocked `blocked`."""
    eid = _edge(blocker, blocked)
    return bool(eid and storage.account_get("blocks", eid))


def blocked_between(a: str, b: str) -> bool:
    return is_blocked(a, b) or is_blocked(b, a)


def block(blocker: str, blocked: str) -> bool:
    if not blocker or not blocked or blocker == blocked:
        return False
    eid = _edge(blocker, blocked)
    if not eid:
        return False
    storage.account_save("blocks", eid, {
        "id": eid, "blocker": blocker, "blocked": blocked, "created": time.time()})
    # A block severs any follow edge in either direction.
    unfollow(blocker, blocked)
    unfollow(blocked, blocker)
    return True


def unblock(blocker: str, blocked: str) -> bool:
    eid = _edge(blocker, blocked)
    return bool(eid and storage.account_delete("blocks", eid))


# --- favorites (both your own stories and community cards) ---------------------

def _fav_id(uid: str, kind: str, ref: str) -> Optional[str]:
    if kind not in FAV_KINDS or not storage.is_safe_id(uid) or not storage.is_safe_id(ref):
        return None
    fid = f"{uid}_{kind}_{ref}"
    return fid if storage.is_safe_id(fid) else None


def is_favorite(uid: str, kind: str, ref: str) -> bool:
    fid = _fav_id(uid, kind, ref)
    return bool(fid and storage.account_get("favorites", fid))


def add_favorite(uid: str, kind: str, ref: str) -> bool:
    fid = _fav_id(uid, kind, ref)
    if not fid:
        return False
    if storage.account_get("favorites", fid):
        return True
    storage.account_save("favorites", fid, {
        "id": fid, "uid": uid, "kind": kind, "ref_id": ref, "created": time.time()})
    if kind == "card":
        cardstats.bump(ref, "stars", 1, uid=uid)          # a favorite is a public ⭐
    return True


def remove_favorite(uid: str, kind: str, ref: str) -> bool:
    fid = _fav_id(uid, kind, ref)
    if not fid:
        return False
    fav = storage.account_get("favorites", fid) or {}
    existed = storage.account_delete("favorites", fid)
    if existed and kind == "card":                      # taken back from the day it was given
        cardstats.bump(ref, "stars", -1, uid=uid, ts=fav.get("created"))
    return existed


def list_favorites(uid: str) -> list[dict]:
    """This user's favorite docs, newest first."""
    out = [f for f in storage.account_list("favorites") if f.get("uid") == uid]
    out.sort(key=lambda f: f.get("created", 0), reverse=True)
    return out


def favorite_refs(uid: str, kind: str) -> list[str]:
    return [f.get("ref_id") for f in list_favorites(uid)
            if f.get("kind") == kind and f.get("ref_id")]


# --- stats --------------------------------------------------------------------

def published_cards(uid: str) -> list[dict]:
    """Non-hidden community cards authored by this user (newest first)."""
    out = [c for c in storage.shared_list("cards")
           if c.get("author_uid") == uid and not c.get("hidden")]
    out.sort(key=lambda c: c.get("created", 0), reverse=True)
    return out


def interactions_received(uid: str) -> int:
    """Total engagement the user's published cards have earned: downloads + stars.
    This is the headline 'interactions' number on the profile."""
    total = 0
    for c in storage.shared_list("cards"):
        if c.get("author_uid") == uid:
            st = cardstats.get(c.get("id") or "", c)
            total += int(st.get("clones") or 0) + int(st.get("stars") or 0)
    return total


def card_totals(uid: str) -> dict:
    """What this creator's published cards have earned: stars, downloads, plays, messages."""
    out = {f: 0 for f in cardstats.FIELDS}
    for c in published_cards(uid):
        st = cardstats.get(c.get("id") or "", c)
        for f in cardstats.FIELDS:
            out[f] += int(st.get(f) or 0)
    return out


def _count_history(uid: str) -> dict:
    with storage.using_scope(uid):
        n = storage.count_user_messages()
    doc = {"id": uid, "messages": n, "since": time.time()}
    storage.account_save("user_stats", uid, doc)
    return doc


def messages_sent(uid: str) -> int:
    """Messages this player has written in their stories. The first look counts their
    whole history once; after that a running count is kept."""
    if not storage.is_safe_id(uid):
        return 0
    doc = storage.account_get("user_stats", uid) or _count_history(uid)
    return int(doc.get("messages") or 0)


def note_message_sent(uid: str) -> None:
    """One more message written. Called once the reply is saved, so the message is already
    in its story: with no running count yet, counting the history includes it."""
    if not uid or not storage.is_safe_id(uid):
        return
    doc = storage.account_get("user_stats", uid)
    if doc is None:
        _count_history(uid)
        return
    doc["messages"] = int(doc.get("messages") or 0) + 1
    storage.account_save("user_stats", uid, doc)


# --- notifications ------------------------------------------------------------
# One doc per notification in the global account store: {uid (recipient), kind
# (follow|favorite|clone), actor (username, for click-through), text, ref, read}.

def notify(uid: str, kind: str, actor: str, text: str, ref: Optional[str] = None) -> None:
    if not uid or not actor:
        return
    nid = storage.new_id()
    storage.account_save("notifications", nid, {
        "id": nid, "uid": uid, "kind": kind, "actor": actor, "text": text,
        "ref": ref, "read": False, "created": time.time()})


def notifications(uid: str) -> list[dict]:
    out = [n for n in storage.account_list("notifications") if n.get("uid") == uid]
    out.sort(key=lambda n: n.get("created", 0), reverse=True)
    return out


def unread_count(uid: str) -> int:
    return sum(1 for n in storage.account_list("notifications")
               if n.get("uid") == uid and not n.get("read"))


def mark_all_read(uid: str) -> int:
    n = 0
    for note in storage.account_list("notifications"):
        if note.get("uid") == uid and not note.get("read"):
            note["read"] = True
            storage.account_save("notifications", note["id"], note)
            n += 1
    return n


# --- deleting an account ------------------------------------------------------

def purge_user(uid: str, username: str = "") -> dict:
    """Remove a deleted account from the social graph: its follows and blocks
    (both directions), its favorites, its notifications (and the ones naming it
    as the actor), and the community cards it published (plus anyone's favorites
    of them). Moderation reports are kept: they're safety records."""
    if not uid:
        return {}
    gone = {"follows": 0, "blocks": 0, "favorites": 0, "notifications": 0, "cards": 0}
    for e in storage.account_list("follows"):
        if uid in (e.get("follower"), e.get("followee")) and storage.account_delete("follows", e.get("id", "")):
            gone["follows"] += 1
    for e in storage.account_list("blocks"):
        if uid in (e.get("blocker"), e.get("blocked")) and storage.account_delete("blocks", e.get("id", "")):
            gone["blocks"] += 1
    card_ids = {c.get("id") for c in storage.shared_list("cards") if c.get("author_uid") == uid}
    for f in storage.account_list("favorites"):
        if (f.get("uid") == uid or f.get("ref_id") in card_ids) and storage.account_delete("favorites", f.get("id", "")):
            gone["favorites"] += 1
    uname = (username or "").strip().lower()
    for n in storage.account_list("notifications"):
        mine = n.get("uid") == uid or (uname and (n.get("actor") or "").strip().lower() == uname)
        if mine and storage.account_delete("notifications", n.get("id", "")):
            gone["notifications"] += 1
    for cid in card_ids:
        if cid and storage.shared_delete("cards", cid):
            gone["cards"] += 1
        cardstats.delete(cid or "")
    storage.account_delete("user_stats", uid)
    return gone
