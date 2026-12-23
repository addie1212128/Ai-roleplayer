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

# House style A, "Candlelit glow" (chosen 2026-12-23; reference images and the
# options it was picked from are in docs/art-style/). It is the look of the
# landing video and the banner: a lush, glowing fantasy digital painting, a
# violet night with a full moon and floating lanterns, warm candle-gold light
# and a violet rim, purple and amber. Most important cues first: if a prompt
# ever ran long, CLIP would drop the end.
STYLE_PORTRAIT = ("head and shoulders, glowing fantasy digital painting, candle-gold light, violet rim light, "
                  "full moon, floating lanterns, violet night bokeh, purple and amber")
STYLE_COVER = ("wide establishing shot, quiet and empty, glowing fantasy digital painting, full moon, "
               "violet night sky, candle-gold lights, mist, purple and amber")
NEGATIVE = "text, letters, words, watermark, signature, logo, frame, border, blurry, deformed"
COVER_NEGATIVE = NEGATIVE + ", people, person, figure, crowd, face"
PORTRAIT_SIZE = (768, 768)
COVER_SIZE = (1024, 576)
DEFAULT_SETTING = "an old castle above a misty valley"

_MAX_DETAIL_WORDS = 22

# SD's CLIP text encoders read 77 tokens, two of them start/end markers, and cut
# the rest silently, so a long prompt loses its END: the house style. The looks
# (or the setting) get whatever room the subject and the style leave.
PROMPT_TOKENS = 74          # one under the real 75: the estimate can be one low
ADULT_FRAME_TOKENS = 8      # "adult, 25 years old, " — main.py puts it in front of
                            # a prompt with a person and no stated adult age

_PRETOKEN = re.compile(r"'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|[^\s\w]+")
_HALF_PHRASE = re.compile(r"\s(?:with|of|in|on|at|from|over|under|beneath|and|or)(?:\s+\S+){0,2}$", re.I)
_TRAILING = re.compile(r"(?:[\s,;:.]+|\b(?:a|an|the|and|or|with|of|in|on|at|to|for|from|by|"
                       r"his|her|their|its)\b)+$", re.I)


def est_tokens(text) -> int:
    """A cautious count of CLIP tokens. Calibrated against the real tokenizer on
    LANTERN's preset characters and stories (553 sentences): it counts low on 2,
    by one token, and high by about four on average. Long words and names split
    into several tokens; so do characters outside ASCII."""
    n = 0
    for t in _PRETOKEN.findall(str(text or "")):
        if t[0].isalpha():
            n += 1 + max(0, len(t) - 4) // 3 + (1 if t[0].isupper() and len(t) > 1 else 0)
        elif t[0].isdigit():
            n += 1
        else:
            n += sum(2 if ord(c) > 127 else 1 for c in t)
    return n


def _fit(text: str, budget: int) -> str:
    """`text` trimmed from the end to fit `budget` tokens. A trimmed text ends on
    a whole phrase where one is close (the last comma), never on "with a"."""
    words = (text or "").split()
    if est_tokens(" ".join(words)) <= budget:
        return " ".join(words)
    while words and est_tokens(" ".join(words)) > budget:
        words.pop()
    out = " ".join(words)
    cut = out.rfind(",")
    if cut > len(out) * 0.6:
        out = out[:cut]
    else:                                   # "...cloak with a silver" -> "...cloak"
        m = _HALF_PHRASE.search(out)
        if m and m.start() > len(out) * 0.5:
            out = out[:m.start()]
    return _TRAILING.sub("", out).strip()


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
    # The looks get the room the head and the style leave (and the adult framing,
    # which goes in front when no adult age is stated), so the style stays whole.
    room = PROMPT_TOKENS - est_tokens(f"{head}, , {STYLE_PORTRAIT}") - (0 if _age(ch) else ADULT_FRAME_TOKENS)
    look = _fit(look, room)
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
    # Room for the adult framing too: a setting can name a person ("the king's hall").
    setting = _fit(setting, PROMPT_TOKENS - est_tokens(f", {STYLE_COVER}") - ADULT_FRAME_TOKENS) or DEFAULT_SETTING
    return ", ".join((setting, STYLE_COVER))
