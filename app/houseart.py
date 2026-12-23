"""LANTERN's house art style, for the portraits and covers it paints on its own.

When a character is made it gets a portrait, and when a story starts it gets a
cover — painted on the pod, in one style that matches the landing video and the
banner: painterly dark fantasy, violet night, candle-gold light. These builders
only write the prompt; every image still goes through the image guardrails in
main.py (screening, adult framing, safety negatives, the pod's output check).

Stable Diffusion's text encoder reads only ~77 tokens and the adult framing is
put first, so prompts here are short and lead with the subject. Character names
are left out on purpose: a name can come back as lettering in the picture, and a
celebrity's name is refused by the real-person screen anyway.
"""
from __future__ import annotations

import re
from typing import Optional

STYLE_PORTRAIT = ("painterly dark fantasy portrait, head and shoulders, violet night, "
                  "candle-gold rim light, soft glow, detailed")
STYLE_COVER = ("painterly dark fantasy landscape, wide establishing shot, violet night sky, "
               "candle-gold lights, cinematic, atmospheric")
NEGATIVE = "text, letters, words, watermark, signature, logo, frame, border, blurry, deformed"
COVER_NEGATIVE = NEGATIVE + ", people, person, figure, crowd, face"
PORTRAIT_SIZE = (768, 768)
COVER_SIZE = (1024, 576)
DEFAULT_SETTING = "an old castle above a misty valley"

_MAX_DETAIL_WORDS = 22


def _clean(text) -> str:
    """Plain words: no roleplay asterisks, macros, quotes, markup or line breaks."""
    t = str(text or "")
    t = re.sub(r"\*[^*\n]*\*", " ", t)                 # *roleplay actions* aren't looks
    t = re.sub(r"\{\{[^}]*\}\}(?:['’]s)?", " ", t)       # {{user}}, {{char}}'s
    t = re.sub(r"[*_#>`\"“”\[\]{}|]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _first_sentence(text, max_words: int = _MAX_DETAIL_WORDS) -> str:
    t = _clean(text)
    if not t:
        return ""
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    s = (m.group(1) if m else t).rstrip(".!?").strip()
    words = s.split()
    return " ".join(words[:max_words])


def _drop_names(text: str, names) -> str:
    """Take character / user names out of a phrase ("Caelan is a prince" ->
    "a prince"), so they can't be painted as lettering."""
    t = text
    for n in names or []:
        for part in str(n or "").split():
            if len(part) >= 2:
                t = re.sub(r"\b" + re.escape(part) + r"('s)?\b", " ", t, flags=re.I)
    t = re.sub(r"^\s*(is|was|are|has|had)\b\s*", "", re.sub(r"\s+", " ", t).strip(), flags=re.I)
    return re.sub(r"\s+([,.;:])", r"\1", t).strip(" ,;:")


def _age(ch: dict) -> str:
    m = re.search(r"\d{2,3}", str(ch.get("age") or ""))
    if not m:
        return ""
    n = int(m.group(0))
    return f"{n}-year-old" if 18 <= n <= 120 else ""


def _gender(ch: dict) -> str:
    g = str(ch.get("gender") or "").strip().lower()
    if re.search(r"\b(female|woman|she)\b", g):
        return "woman"
    if re.search(r"\b(male|man|he)\b", g):
        return "man"
    return ""


def portrait_prompt(ch: dict) -> str:
    """A head-and-shoulders portrait of the character, in the house style."""
    names = [ch.get("name"), *(str(ch.get("aliases") or "").split(","))]
    who = " ".join(x for x in (_age(ch), _gender(ch)) if x)
    role = _drop_names(_clean(ch.get("role") or ch.get("career") or ""), names)
    role = re.sub(r"^(your|my|the user's|our)\s+", "", role, flags=re.I)   # "Your devoted knight"
    role = " ".join(role.split()[:5])
    subject = ", ".join(x for x in (who, role) if x)
    look = _drop_names(_first_sentence(ch.get("appearance") or ch.get("description") or ""), names)
    head = f"portrait of a {subject}" if subject else "portrait"
    return ", ".join(x for x in (head, look, STYLE_PORTRAIT) if x)


def cover_prompt(story: dict, ch: Optional[dict] = None, book: Optional[dict] = None) -> str:
    """A story cover: the place it opens in (no people), in the house style."""
    ch = ch or {}
    names = [ch.get("name"), story.get("character_name"), (book or {}).get("name"), story.get("world"), ch.get("world")]
    setting = ""
    for src in (story.get("scene"), ch.get("scenario"), (book or {}).get("setting"), (book or {}).get("description")):
        setting = _drop_names(_first_sentence(src), names)
        if setting:
            break
    if not setting:
        world = _clean(story.get("world") or ch.get("world") or "")
        setting = DEFAULT_SETTING if not world else f"the land of {world}"
    return ", ".join((setting, STYLE_COVER))
