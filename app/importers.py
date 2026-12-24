"""Bring characters, worlds and chats from other roleplay apps into LANTERN.

`scan(files)` reads what people export from SillyTavern, Chub, JanitorAI and
Character.AI (and the formats their export tools write) and returns import
ITEMS of three kinds:

* character: Tavern cards V1/V2/V3 (PNG or JSON), CharX (.charx zip),
  Pygmalion JSON, and Character.AI-style JSON (name/title/greeting/definition)
* world: SillyTavern World Info, the lorebook inside a card
  (character_book), NovelAI lorebooks, Agnai memory books, RisuAI lorebooks
* chat: SillyTavern JSONL, which is also what Chub, the JanitorAI exporters
  and CAI Tools (Character.AI) write; CAI Tools history JSON, Oobabooga,
  Agnai, KoboldAI Lite, RisuAI, and LANTERN's own story export

A zip is opened and the files inside are scanned (a CAI Tools history
download, a JanitorAI "all chats" zip). Every file is untrusted data: JSON is
parsed and text mapped, nothing is run, and everything is size-capped. The
platform rules are applied in main.py (`/api/import`), which turns items into
characters, worlds and stories.
"""
from __future__ import annotations

import base64
import binascii
import html
import io
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Optional

from . import cards

MAX_FILE_BYTES = 25_000_000     # one file
MAX_TOTAL_BYTES = 60_000_000    # one import, zip contents included
MAX_ZIP_ENTRIES = 300
MAX_MESSAGES = 5000             # a longer chat keeps its newest 5,000
MAX_TEXT = 60_000               # one message, field or lore entry
MAX_ENTRIES = 2000              # lore entries in one world
MAX_SWIPES = 10                 # LANTERN keeps ten versions of a reply
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif"}
_JUNK = re.compile(r"(^|/)(__MACOSX/|\.)")      # macOS zip clutter, dotfiles
_PLACEHOLDER_NAMES = {"", "unused", "user", "you", "character", "char", "bot", "assistant", "ai"}


class ScanError(ValueError):
    """A whole import can't be read (too big, too many files)."""


# --- small helpers ------------------------------------------------------------

def _txt(v, limit: int = MAX_TEXT) -> str:
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, (int, float)):
        v = str(v)
    if not isinstance(v, str):
        return ""
    return v.replace("\r\n", "\n").replace("\x00", "").strip()[:limit]


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _stem(file: str) -> str:
    """'Aria - 2024-05-01 @18h03m imported.jsonl' -> 'Aria'."""
    s = PurePosixPath(str(file or "").replace("\\", "/")).name
    s = re.sub(r"\.(card|chat|lorebook|ooba|jai)?\.?(json|jsonl|png|charx|txt)$", "", s, flags=re.I)
    s = re.sub(r"\s+-\s+\d{4}-\d{1,2}-\d{1,2}.*$", "", s)        # SillyTavern chat file names
    s = re.sub(r"[_\s-]*(history|chat|histories|export|backup)$", "", s, flags=re.I)
    s = re.sub(r"[_]+", " ", s).strip(" .-_")
    return s[:120]


def _tags(v) -> list:
    items = v if isinstance(v, list) else re.split(r"[,;]+", v) if isinstance(v, str) else []
    out, seen = [], set()
    for t in items:
        t = _txt(t, 40).lstrip("#").strip()
        if t and len(t) <= 32 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:12]


def _ts(v) -> Optional[float]:
    """A message date as seconds since 1970, from the many ways apps write it."""
    if isinstance(v, bool) or v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        n = float(v)
        return n / 1000.0 if n > 1e11 else n if n > 1e8 else None
    s = str(v).strip()
    if re.fullmatch(r"\d{9,14}", s):
        return _ts(int(s))
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        pass
    for fmt in ("%B %d, %Y %I:%M%p", "%B %d, %Y %I:%M %p", "%B %d, %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return None


def _item(kind: str, source: str, file: str, name: str, **kw) -> dict:
    d = {"kind": kind, "source": source, "file": file, "name": _txt(name, 120) or "Untitled",
         "error": None, "warnings": []}
    d.update(kw)
    return d


def _bad(file: str, why: str, source: str = "") -> dict:
    return _item("unknown", source or "Not recognised", file, _stem(file) or file, error=why)


# --- characters -----------------------------------------------------------------

_CHAR_TEXT = ("name", "description", "personality", "scenario", "greeting", "example_dialogue",
              "system_prompt", "post_history_instructions", "creator_notes", "tagline", "aliases")


def _clean_character(ch: dict) -> dict:
    out = {"avatar": "🎭", "pov": ""}
    for k in _CHAR_TEXT:
        out[k] = _txt(ch.get(k), 120 if k in ("name", "aliases") else 140 if k == "tagline" else MAX_TEXT)
    out["name"] = out["name"] or "Imported character"
    out["alternate_greetings"] = [g for g in (_txt(x) for x in (ch.get("alternate_greetings") or [])
                                              if isinstance(x, str)) if g][:20] or None
    out["tags"] = _tags(ch.get("tags"))
    if ch.get("creator"):
        out["creator"] = _txt(ch.get("creator"), 200)
    return {k: v for k, v in out.items() if v not in (None, "") or k in ("name", "greeting")}


def _data_image(uri: str) -> Optional[tuple]:
    """('data:image/png;base64,...') -> (bytes, ext). URLs are never fetched."""
    m = re.match(r"data:image/(png|jpe?g|webp|gif);base64,(.+)$", str(uri or ""), re.S)
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except (binascii.Error, ValueError):
        return None
    ext = m.group(1).replace("jpeg", "jpg")
    return (raw, ext) if 0 < len(raw) <= 8_000_000 else None


def _icon_from_assets(assets) -> Optional[tuple]:
    for a in _icons(assets):
        img = _data_image(a.get("uri"))
        if img:
            return img
    return None


def _icons(assets) -> list:
    icons = [a for a in (assets if isinstance(assets, list) else []) if isinstance(a, dict) and a.get("type") == "icon"]
    return sorted(icons, key=lambda a: 0 if str(a.get("name") or "").lower() == "main" else 1)


def _characters_from_card(obj: dict, file: str, avatar: Optional[tuple] = None, source: str = "") -> list:
    """A Tavern card (V1, V2 or V3), plus the lorebook inside it as its own world."""
    mapped = cards.character_from_card(obj)
    d = cards._card_data(obj)
    ch = dict(mapped["character"])
    ext = d.get("extensions") if isinstance(d.get("extensions"), dict) else {}
    depth = ext.get("depth_prompt") if isinstance(ext.get("depth_prompt"), dict) else {}
    if depth.get("prompt") and not ch.get("post_history_instructions"):
        ch["post_history_instructions"] = depth.get("prompt")      # SillyTavern's "character note"
    nick = _txt(d.get("nickname"), 120)
    if nick and nick.lower() != str(ch.get("name") or "").lower():
        ch["aliases"] = nick
    ch["creator"] = d.get("creator")
    ch = _clean_character(ch)
    if avatar is None:
        avatar = _icon_from_assets(d.get("assets"))
    spec = str(obj.get("spec") or "")
    label = source or ("Character card (V3)" if spec == "chara_card_v3" else
                       "Character card (V2)" if spec == "chara_card_v2" else "Character card")
    items = [_item("character", label, file, ch["name"], character=ch, avatar=avatar)]
    book = mapped.get("character_book")
    if isinstance(book, dict) and book.get("entries"):
        world = _world_from_character_book(book, f"{ch['name']} — lorebook")
        if world["entries"]:
            items.append(_item("world", "Lorebook inside the card", file, world["name"], world=world, parent_offset=-1))
    return items


def _character_from_pygmalion(obj: dict, file: str) -> dict:
    ch = _clean_character({"name": obj.get("char_name"), "description": obj.get("char_persona"),
                           "greeting": obj.get("char_greeting"), "example_dialogue": obj.get("example_dialogue"),
                           "scenario": obj.get("world_scenario")})
    return _item("character", "Pygmalion character", file, ch["name"], character=ch, avatar=None)


def _is_cai_character(d: dict) -> bool:
    return isinstance(d, dict) and bool(d.get("name")) and "first_mes" not in d and \
        "greeting" in d and any(k in d for k in ("definition", "title", "visibility", "external_id"))


def _character_from_cai(d: dict, file: str) -> dict:
    """Character.AI's own field names: title is the tagline, definition holds
    example dialogue and details."""
    ch = _clean_character({"name": d.get("name") or d.get("participant__name"), "tagline": d.get("title"),
                           "description": d.get("description"), "greeting": d.get("greeting"),
                           "example_dialogue": d.get("definition")})
    avatar = _data_image(d.get("avatar")) if isinstance(d.get("avatar"), str) else None
    return _item("character", "Character.AI character", file, ch["name"], character=ch, avatar=avatar)


# --- worlds ---------------------------------------------------------------------

def _entry(keys, content, *, secondary=None, title="", constant=False, selective=False, order=100,
           position="before", depth=4, enabled=True) -> Optional[dict]:
    text = _txt(content)
    if not text:
        return None
    title = _txt(title, 120)
    return {"keys": cards._str_list(keys)[:50], "keysecondary": cards._str_list(secondary)[:50],
            "content": text, "constant": bool(constant), "selective": bool(selective),
            "selectiveLogic": "AND_ANY", "order": _int(order, 100), "position": position,
            "depth": max(0, min(_int(depth, 4), 50)), "matchWholeWords": True, "enabled": bool(enabled),
            "name": title, "comment": title}


def _world(name: str, entries: list, **extra) -> dict:
    entries = [e for e in entries if e][:MAX_ENTRIES]
    w = {"name": _txt(name, 120) or "Imported world", "scanDepth": 4, "tokenBudget": None, "entries": entries}
    for k in ("description", "setting"):
        if extra.get(k):
            w[k] = _txt(extra[k])
    return w


def _st_position(pos, depth) -> tuple:
    """SillyTavern's numeric positions: 0/1 in the character block, 2/3 around
    the author's note, 4 at a depth in the chat, 5/6 around examples."""
    if pos in (4, "4", "at_depth"):
        return "at_depth", _int(depth, 4)
    if pos in (3, "3"):
        return "at_depth", 4
    return "before", 4


def _world_from_st(obj: dict, file: str) -> dict:
    ents = obj.get("entries")
    vals = list(ents.values()) if isinstance(ents, dict) else ents if isinstance(ents, list) else []
    out = []
    for e in vals:
        if not isinstance(e, dict):
            continue
        position, depth = _st_position(e.get("position"), e.get("depth"))
        out.append(_entry(e.get("key") if "key" in e else e.get("keys"), e.get("content"),
                          secondary=e.get("keysecondary") or e.get("secondary_keys"),
                          title=e.get("comment") or e.get("name"), constant=e.get("constant"),
                          selective=e.get("selective"), order=e.get("order", e.get("insertion_order", 100)),
                          position=position, depth=depth,
                          enabled=not e.get("disable") if "disable" in e else e.get("enabled", True)))
    return _world(_txt(obj.get("name"), 120) or _stem(file), out, description=obj.get("description"))


def _world_from_character_book(book: dict, name: str) -> dict:
    ents = book.get("entries")
    vals = list(ents.values()) if isinstance(ents, dict) else ents if isinstance(ents, list) else []
    out = []
    for e in vals:
        if not isinstance(e, dict):
            continue
        ext = e.get("extensions") if isinstance(e.get("extensions"), dict) else {}
        position, depth = _st_position(ext.get("position"), ext.get("depth", e.get("depth")))
        out.append(_entry(e.get("keys") or e.get("key"), e.get("content"), secondary=e.get("secondary_keys"),
                          title=e.get("comment") or e.get("name"), constant=e.get("constant"),
                          selective=e.get("selective"), order=e.get("insertion_order", e.get("order", 100)),
                          position=position, depth=depth, enabled=e.get("enabled", True)))
    return _world(_txt(book.get("name"), 120) or name, out, description=book.get("description"))


def _world_from_novelai(obj: dict, file: str) -> dict:
    out = [_entry(e.get("keys"), e.get("text"), title=e.get("displayName"), enabled=e.get("enabled", True),
                  order=((e.get("contextConfig") or {}).get("budgetPriority") or 100) if isinstance(e.get("contextConfig"), dict) else 100)
           for e in (obj.get("entries") or []) if isinstance(e, dict)]
    return _world(_stem(file), out)


def _world_from_agnai(obj: dict, file: str) -> dict:
    out = [_entry(e.get("keywords"), e.get("entry"), title=e.get("name"), order=e.get("weight", 100),
                  enabled=e.get("enabled", True))
           for e in (obj.get("entries") or []) if isinstance(e, dict)]
    return _world(_txt(obj.get("name"), 120) or _stem(file), out, description=obj.get("description"))


def _world_from_risu(obj: dict, file: str) -> dict:
    out = []
    for e in (obj.get("data") or []):
        if not isinstance(e, dict):
            continue
        out.append(_entry([k.strip() for k in str(e.get("key") or "").split(",")], e.get("content"),
                          secondary=[k.strip() for k in str(e.get("secondkey") or "").split(",")],
                          title=e.get("comment"), constant=e.get("alwaysActive"), selective=e.get("selective"),
                          order=e.get("insertorder", 100)))
    return _world(_stem(file), out)


# --- chats ----------------------------------------------------------------------

def _msg(role: str, content, *, swipes=None, swipe_id: int = 0, speaker: str = "") -> Optional[dict]:
    text = _txt(content)
    if role == "user":
        return {"role": "user", "content": text} if text else None
    versions = [s for s in (_txt(x) for x in (swipes or []) if isinstance(x, str)) if s]
    if not versions:
        versions = [text] if text else []
    if not versions:
        return None
    sid = swipe_id if 0 <= swipe_id < len(versions) else 0
    if text and versions[sid] != text:
        if text in versions:                       # the chosen index was off: trust the text shown
            sid = versions.index(text)
        else:                                      # edited on screen: what was shown wins
            versions[sid] = text
    if len(versions) > MAX_SWIPES:
        chosen = versions[sid]
        versions = [chosen] + [v for v in versions if v != chosen][:MAX_SWIPES - 1]
        sid = 0
    return {"role": "assistant", "content": versions[sid], "swipes": versions, "swipe_id": sid,
            "speaker": _txt(speaker, 120)}


def _chat_item(source: str, file: str, msgs: list, *, char_name: str = "", user_name: str = "",
               dates: Optional[list] = None, skipped: int = 0, label: str = "") -> dict:
    msgs = [m for m in msgs if m]
    trimmed = max(0, len(msgs) - MAX_MESSAGES)
    if trimmed:
        msgs = msgs[-MAX_MESSAGES:]
    fallback = char_name if char_name.strip().lower() not in _PLACEHOLDER_NAMES else ""
    fallback = fallback or _stem(file) or "Imported character"
    counts = Counter()
    for m in msgs:
        if m["role"] == "assistant":
            if not m.get("speaker") or m["speaker"].strip().lower() in _PLACEHOLDER_NAMES:
                m["speaker"] = fallback
            counts[m["speaker"]] += 1
    speakers = [s for s, _ in counts.most_common()]
    dates = sorted(d for d in (dates or []) if d)
    name = label or (" & ".join(speakers[:3]) + (" and more" if len(speakers) > 3 else "") if speakers else fallback)
    it = _item("chat", source, file, name,
               chat={"messages": msgs, "speakers": speakers, "user_name": _txt(user_name, 120),
                     "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
                     "trimmed": trimmed, "skipped": skipped})
    if not msgs:
        it["error"] = "This chat has no messages."
    elif not speakers:
        it["error"] = "This chat has only your messages: there's no character to bring over."
    if trimmed:
        it["warnings"].append(f"Long chat: only the newest {MAX_MESSAGES:,} messages come over.")
    return it


def _st_role(o: dict, user_name: str) -> Optional[str]:
    if "is_user" in o:
        return "user" if o.get("is_user") else "assistant"
    r = str(o.get("role") or "").strip().lower()
    if r in ("user", "human", "you", "me"):
        return "user"
    if r in ("assistant", "char", "character", "bot", "model", "ai"):
        return "assistant"
    if r in ("system", "narrator"):
        return None
    if user_name and str(o.get("name") or "").strip() == user_name:
        return "user"
    return "assistant" if o.get("name") else None


def _chat_from_st(rows: list, file: str, source: str = "SillyTavern chat") -> dict:
    """SillyTavern's JSONL: an optional header line, then one message a line.
    Also reads Chub's variant ({message: ...} objects) and exporters that
    write a `role` instead of `is_user`."""
    header = {}
    if rows and isinstance(rows[0], dict) and "mes" not in rows[0] and \
            any(k in rows[0] for k in ("user_name", "character_name", "chat_metadata", "create_date")):
        header, rows = rows[0], rows[1:]
    user_name = _txt(header.get("user_name"), 120)
    user_name = "" if user_name.lower() in _PLACEHOLDER_NAMES else user_name
    msgs, dates, skipped = [], [], 0
    for o in rows:
        if not isinstance(o, dict):
            continue
        if o.get("is_system"):
            skipped += 1                    # hidden notes, never shown to the AI in SillyTavern
            continue
        mes = o.get("mes")
        if isinstance(mes, dict):
            mes = mes.get("message")
        swipes = o.get("swipes")
        if isinstance(swipes, list):
            swipes = [s.get("message") if isinstance(s, dict) else s for s in swipes]
        role = _st_role(o, user_name)
        if role is None:
            skipped += 1
            continue
        m = _msg(role, mes, swipes=swipes, swipe_id=_int(o.get("swipe_id"), 0), speaker=_txt(o.get("name"), 120))
        if m:
            msgs.append(m)
            dates.append(_ts(o.get("send_date") or o.get("created_at") or o.get("timestamp")))
        if not user_name and role == "user" and _txt(o.get("name"), 120).lower() not in _PLACEHOLDER_NAMES:
            user_name = _txt(o.get("name"), 120)
    return _chat_item(source, file, msgs, char_name=_txt(header.get("character_name"), 120),
                      user_name=user_name, dates=dates, skipped=skipped)


def _chats_from_cai(obj: dict, file: str) -> list:
    """CAI Tools' history download: every chat with one Character.AI character."""
    h = obj.get("histories")
    hs = h.get("histories") if isinstance(h, dict) else h if isinstance(h, list) else []
    info = obj.get("info") if isinstance(obj.get("info"), dict) else {}
    char = info.get("character") if isinstance(info.get("character"), dict) else {}
    char_name = _txt(char.get("name") or char.get("participant__name"), 120)
    out = []
    hs = [x for x in (hs or []) if isinstance(x, dict)]
    for i, hist in enumerate(hs):
        msgs = []
        for msg in hist.get("msgs") or []:
            if not isinstance(msg, dict):
                continue
            src = msg.get("src") if isinstance(msg.get("src"), dict) else {}
            if src.get("is_human"):
                msgs.append(_msg("user", msg.get("text")))
            else:
                msgs.append(_msg("assistant", msg.get("text"), speaker=_txt(src.get("name"), 120) or char_name))
        label = ""
        if len(hs) > 1:
            label = f"{char_name or _stem(file) or 'Chat'} — chat {i + 1} of {len(hs)}"
        out.append(_chat_item("Character.AI chat (CAI Tools)", file, msgs, char_name=char_name, label=label))
    return out or [_bad(file, "This Character.AI history has no chats in it.", "Character.AI chat (CAI Tools)")]


def _chat_from_ooba(obj: dict, file: str) -> dict:
    pairs, escaped = [], False
    for key, esc in (("internal", False), ("data", False), ("visible", True), ("data_visible", True)):
        if isinstance(obj.get(key), list) and obj[key]:
            pairs, escaped = obj[key], esc
            break
    msgs = []
    for p in pairs:
        if not isinstance(p, list) or len(p) < 2:
            continue
        u, a = (html.unescape(str(x or "")) if escaped else x for x in p[:2])
        if isinstance(u, str) and u.strip() and u.strip() != "<|BEGIN-VISIBLE-CHAT|>":
            msgs.append(_msg("user", u))
        msgs.append(_msg("assistant", a))
    return _chat_item("Oobabooga chat", file, msgs)


def _chat_from_agnai(obj: dict, file: str) -> dict:
    msgs = []
    for m in obj.get("messages") or []:
        if isinstance(m, dict):
            msgs.append(_msg("user" if m.get("userId") else "assistant", m.get("msg"),
                             speaker=_txt(m.get("name"), 120)))
    return _chat_item("Agnai chat", file, msgs, char_name=_txt(obj.get("characterName"), 120))


def _chat_from_kobold(obj: dict, file: str) -> dict:
    s = obj.get("savedsettings") if isinstance(obj.get("savedsettings"), dict) else {}
    user_name = _txt(s.get("chatname"), 120)
    char_name = _txt(str(s.get("chatopponent") or "").split("||$||")[0], 120)
    raw = ([obj["prompt"]] if isinstance(obj.get("prompt"), str) and obj["prompt"].strip() else []) + \
        [a for a in (obj.get("actions") or []) if isinstance(a, str)]
    msgs = []
    for t in raw:
        is_user = "{{[INPUT]}}" in t
        clean = t.replace("{{[INPUT]}}", "").replace("{{[OUTPUT]}}", "").strip()
        who = user_name if is_user else char_name           # Kobold writes "Vex: ..." on each line
        if who and clean.lower().startswith(who.lower() + ":"):
            clean = clean[len(who) + 1:].strip()
        msgs.append(_msg("user" if is_user else "assistant", clean))
    return _chat_item("KoboldAI Lite chat", file, msgs, char_name=char_name, user_name=user_name)


def _chat_from_risu(obj: dict, file: str) -> dict:
    data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    msgs, dates = [], []
    for m in data.get("message") or []:
        if isinstance(m, dict):
            msgs.append(_msg("user" if m.get("role") == "user" else "assistant", m.get("data"),
                             speaker=_txt(m.get("name"), 120)))
            dates.append(_ts(m.get("time")))
    return _chat_item("RisuAI chat", file, msgs, char_name=_txt(data.get("name"), 120), dates=dates)


def _chat_from_lantern(obj: dict, file: str) -> dict:
    msgs = obj.get("messages") or []
    ok = all(isinstance(m, dict) and m.get("role") in ("user", "assistant", "system")
             and isinstance(m.get("content", ""), str) for m in msgs)
    it = _item("chat", "LANTERN story", file, _txt(obj.get("title"), 120) or "Imported story",
               lantern=obj if ok else None,
               chat={"messages": [], "speakers": [], "user_name": "", "first": None, "last": None,
                     "trimmed": 0, "skipped": 0, "count": len(msgs)})
    if not ok:
        it["error"] = "This story file has malformed messages."
    elif len(msgs) > 20000:
        it["error"] = "This story file has too many messages."
    return it


# --- detection ------------------------------------------------------------------

def _scan_json(obj, file: str) -> list:
    if isinstance(obj, list):
        if obj and all(isinstance(o, dict) for o in obj[:20]) and any("mes" in o for o in obj[:20]):
            return [_chat_from_st(obj, file)]
        return [_bad(file, "LANTERN doesn't recognise this file.")]
    if not isinstance(obj, dict):
        return [_bad(file, "LANTERN doesn't recognise this file.")]
    if str(obj.get("spec") or "").startswith("chara_card") or \
            (isinstance(obj.get("data"), dict) and "first_mes" in obj["data"]):
        return _characters_from_card(obj, file)
    if "lorebookVersion" in obj:
        return [_item("world", "NovelAI lorebook", file, _stem(file), world=_world_from_novelai(obj, file))]
    if obj.get("kind") == "memory" and isinstance(obj.get("entries"), list):
        w = _world_from_agnai(obj, file)
        return [_item("world", "Agnai memory book", file, w["name"], world=w)]
    if obj.get("type") == "risu" and isinstance(obj.get("data"), list):
        return [_item("world", "RisuAI lorebook", file, _stem(file), world=_world_from_risu(obj, file))]
    if obj.get("type") == "risuChat":
        return [_chat_from_risu(obj, file)]
    if "savedsettings" in obj:
        return [_chat_from_kobold(obj, file)]
    if "histories" in obj:
        return _chats_from_cai(obj, file)
    if any(isinstance(obj.get(k), list) for k in ("data_visible", "internal")) and \
            ("visible" in obj or "data_visible" in obj or "internal" in obj):
        return [_chat_from_ooba(obj, file)]
    if isinstance(obj.get("messages"), list):
        first = next((m for m in obj["messages"] if isinstance(m, dict)), {})
        if "msg" in first:
            return [_chat_from_agnai(obj, file)]
        if "role" in first and "content" in first:
            return [_chat_from_lantern(obj, file)]
        if "mes" in first:
            return [_chat_from_st(obj["messages"], file)]
    if "entries" in obj and isinstance(obj["entries"], (dict, list)):
        vals = list(obj["entries"].values()) if isinstance(obj["entries"], dict) else obj["entries"]
        first = next((e for e in vals if isinstance(e, dict)), {})
        if "insertion_order" in first or ("keys" in first and "key" not in first and "uid" not in first):
            w = _world_from_character_book(obj, _stem(file))
            return [_item("world", "Lorebook", file, w["name"], world=w)]
        w = _world_from_st(obj, file)
        return [_item("world", "SillyTavern World Info", file, w["name"], world=w)]
    if "char_name" in obj:
        return [_character_from_pygmalion(obj, file)]
    if isinstance(obj.get("character"), dict) and _is_cai_character(obj["character"]):
        return [_character_from_cai(obj["character"], file)]
    if _is_cai_character(obj):
        return [_character_from_cai(obj, file)]
    if obj.get("name") and any(k in obj for k in ("first_mes", "mes_example", "personality", "description")):
        return _characters_from_card(obj, file, source="Character card (V1)")
    if "mes" in obj or any(k in obj for k in ("user_name", "character_name", "chat_metadata")):
        return [_chat_from_st([obj], file)]
    return [_bad(file, "LANTERN doesn't recognise this file.")]


def _scan_text(text: str, file: str) -> list:
    t = text.lstrip("\ufeff").strip()
    if not t:
        return [_bad(file, "This file is empty.")]
    try:
        return _scan_json(json.loads(t), file)
    except RecursionError:
        return [_bad(file, "This file is nested too deeply to read.")]
    except json.JSONDecodeError:
        pass
    rows, bad = [], 0
    for ln in t.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            o = json.loads(ln)
        except (json.JSONDecodeError, RecursionError):
            bad += 1
            continue
        if isinstance(o, dict):
            rows.append(o)
    if rows and bad <= max(2, len(rows) // 20):
        it = _chat_from_st(rows, file)
        if bad:
            it["warnings"].append(f"{bad} damaged line{'s' if bad != 1 else ''} skipped.")
        return [it]
    if file.lower().endswith(".txt") or not t.startswith(("{", "[")):
        return [_bad(file, "Plain text can't be imported. Export the chat as a SillyTavern (.jsonl) file instead.")]
    return [_bad(file, "This file isn't valid JSON.")]


def _zip_read(z: zipfile.ZipFile, name: str, limit: int) -> Optional[bytes]:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > limit:
        return None
    with z.open(info) as f:
        data = f.read(limit + 1)          # the size in the header can lie
    return data if len(data) <= limit else None


def _scan_charx(z: zipfile.ZipFile, file: str) -> list:
    raw = _zip_read(z, "card.json", 4_000_000)
    try:
        card = json.loads((raw or b"").decode("utf-8", "ignore"))
    except json.JSONDecodeError:
        card = None
    if not isinstance(card, dict):
        return [_bad(file, "This CharX file has no readable card.json.", "CharX card")]
    avatar = None
    for a in _icons((card.get("data") or {}).get("assets")):
        uri = str(a.get("uri") or "")
        for p in ("embeded://", "embedded://", "__asset:"):          # 'embeded' is RisuAI's spelling
            if uri.startswith(p):
                path = uri[len(p):].lstrip("/")
                ext = (str(a.get("ext") or "") or PurePosixPath(path).suffix.lstrip(".")).lower()
                data = _zip_read(z, path, 8_000_000)
                if data and ext in IMAGE_EXTS:
                    avatar = (data, "jpg" if ext == "jpeg" else ext)
        avatar = avatar or _data_image(uri)
        if avatar:
            break
    return _characters_from_card(card, file, avatar=avatar, source="CharX card")


class _Budget:
    def __init__(self):
        self.left = MAX_TOTAL_BYTES

    def take(self, n: int):
        self.left -= n
        if self.left < 0:
            raise ScanError("That's too much to import at once (60 MB at most). Try fewer files.")


def _scan_bytes(file: str, raw: bytes, budget: _Budget, depth: int = 0) -> list:
    if len(raw) > MAX_FILE_BYTES:
        return [_bad(file, "This file is too large (25 MB at most).")]
    if raw[:8] == cards.PNG_SIG:
        obj = cards.extract_png_card(raw)
        if not isinstance(obj, dict):
            return [_bad(file, "This picture has no character card inside it.")]
        return _characters_from_card(obj, file, avatar=(raw, "png"))
    if raw[:4] == b"PK\x03\x04":
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            return [_bad(file, "This zip file is damaged.")]
        names = z.namelist()
        if "card.json" in names:
            return _scan_charx(z, file)
        if "manifest.json" in names and any(n.startswith("character/") for n in names):
            return [_bad(file, "Backyard AI files aren't supported yet.")]
        if depth > 0:
            return [_bad(file, "Zips inside zips aren't opened.")]
        out = []
        files = [i for i in z.infolist() if not i.is_dir() and not _JUNK.search(i.filename)]
        if len(files) > MAX_ZIP_ENTRIES:
            return [_bad(file, f"This zip holds more than {MAX_ZIP_ENTRIES} files.")]
        for info in files:
            ext = PurePosixPath(info.filename).suffix.lower().lstrip(".")
            if ext not in ("json", "jsonl", "png", "charx", "txt"):
                continue
            data = _zip_read(z, info.filename, MAX_FILE_BYTES)
            if data is None:
                out.append(_bad(info.filename, "This file is too large (25 MB at most)."))
                continue
            budget.take(len(data))
            out.extend(_scan_bytes(info.filename, data, budget, depth + 1))
        return out or [_bad(file, "This zip has nothing LANTERN can import.")]
    if raw[:3] in (b"\xff\xd8\xff",) or raw[:4] in (b"GIF8", b"RIFF"):
        return [_bad(file, "This picture has no character card inside it.")]
    return _scan_text(raw.decode("utf-8", "ignore"), file)


def scan(files: list) -> list:
    """[(filename, bytes)] -> import items, each with a stable `key`
    ("<file>.<n>"): scanning the same files again gives the same keys."""
    budget = _Budget()
    items = []
    for fi, (name, raw) in enumerate(files):
        budget.take(len(raw))
        found = _scan_bytes(str(name or "file")[:200], raw, budget)
        for j, it in enumerate(found):
            it["key"] = f"{fi}.{j}"
        for j, it in enumerate(found):
            off = it.pop("parent_offset", None)
            if off is not None and 0 <= j + off < len(found):
                it["parent"] = found[j + off]["key"]
        items.extend(found)
    return items


# --- what the page shows before anything is imported -----------------------------

def _first_line(text: str, n: int = 140) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"[*_#>`]", "", text or "")).strip()
    m = re.match(r"(.{12,}?[.!?])(\s|$)", t)
    t = m.group(1) if m else t
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def preview(it: dict) -> dict:
    """An item as the import page shows it (no big payloads)."""
    out = {k: it.get(k) for k in ("key", "kind", "source", "file", "name", "error", "warnings", "parent")}
    if it["kind"] == "character":
        ch = it["character"]
        greets = 1 + len(ch.get("alternate_greetings") or []) if ch.get("greeting") else 0
        out["tagline"] = ch.get("tagline") or _first_line(ch.get("description") or ch.get("personality") or "")
        out["details"] = [x for x in (f"{greets} greeting{'s' if greets != 1 else ''}" if greets else "no greeting",
                                      "picture included" if it.get("avatar") else "",
                                      ", ".join(ch.get("tags") or [])[:80]) if x]
        out["has_avatar"] = bool(it.get("avatar"))
    elif it["kind"] == "world":
        n = len(it["world"]["entries"])
        out["details"] = [f"{n} entr{'ies' if n != 1 else 'y'}"]
    elif it["kind"] == "chat":
        c = it["chat"]
        n = c.get("count") if it.get("lantern") else len(c["messages"])
        out["messages"] = n or 0
        out["speakers"] = c["speakers"]
        out["first"], out["last"] = c["first"], c["last"]
        out["details"] = [f"{n or 0:,} message{'s' if n != 1 else ''}"] + \
            ([f"with {', '.join(c['speakers'][:4])}{' and more' if len(c['speakers']) > 4 else ''}"] if c["speakers"] else []) + \
            ([f"{c['skipped']} hidden note{'s' if c['skipped'] != 1 else ''} left out"] if c.get("skipped") else [])
    else:
        out["details"] = []
    return out
