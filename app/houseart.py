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


# --- the place a cover shows, described by the storyteller --------------------
# A story's first lines are usually narration ("You arrived at the vigil just as
# the light failed…"), which paints vaguely. Before a cover is painted, the model
# reads the opening and writes one painterly line about the PLACE, and that line
# becomes the cover's subject. When the model can't (asleep, slow, an odd answer),
# the first sentence is used as before.

COVER_SCENE_SYSTEM = (
    "You describe places for book-cover paintings. Read the opening of a story and describe the "
    "place where it begins in one line of 8 to 20 words, the way a painter would see it: the "
    "setting, the time of day or night, the weather and light, and two or three concrete details. "
    "Describe only the place: no people, no characters, no names, no dialogue. "
    "Write it in English, whatever language the story is in. Reply with the description only."
)

# "Picture this moment" in a story told in another language: the image model reads
# English, so the model first says what the moment looks like, in English.
MOMENT_SYSTEM = (
    "You write captions for story paintings. Read the passage and describe what a painter would "
    "show in one line of 10 to 30 words, in English: who is there, what they are doing, the place "
    "and the light. No dialogue and no names. Reply with the description only."
)
MOMENT_MAX_CHARS = 1200


# Pictures from a prompt in Japanese or Korean: the image model reads English, so the prompt is
# put into English first (and screened again in English before anything is drawn).
_NEEDS_ENGLISH = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\u0e01-\u0e5băđơưĂĐƠƯ\u1ea0-\u1ef9]")
PROMPT_EN_SYSTEM = (
    "You translate picture descriptions for an image generator. Put the description into English: "
    "keep every detail (who, what, the place, the light, the style), add nothing and leave nothing "
    "out. Reply with the English description only."
)


def needs_english(prompt: str) -> bool:
    """A prompt the image model can't read as it is (written in Japanese or Korean)."""
    from .languages import looks_indonesian          # Indonesian is plain Latin letters: told by its words
    return bool(_NEEDS_ENGLISH.search(prompt or "")) or looks_indonesian(prompt or "", picture=True)


def prompt_en_messages(prompt: str) -> list:
    return [{"role": "system", "content": PROMPT_EN_SYSTEM},
            {"role": "user", "content": re.sub(r"\s+", " ", str(prompt or "")).strip()[:MOMENT_MAX_CHARS]}]


def moment_messages(text: str) -> Optional[list]:
    """The request for an English line about a story moment, or None if there's no text."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()[:MOMENT_MAX_CHARS]
    if not text:
        return None
    return [{"role": "system", "content": MOMENT_SYSTEM}, {"role": "user", "content": text}]


def clean_moment_line(raw: str) -> str:
    """The model's answer as one plain line: no label, quotes or second paragraph."""
    line = next((x.strip() for x in str(raw or "").splitlines() if x.strip()), "")
    m = _PREAMBLE.match(line)
    if m and len(m.group(1).split()) <= 6:
        line = m.group(2)
    line = _SCENE_LABEL.sub("", line).strip().strip('"\'“”*').strip()
    return line[:300]


_SCENE_SOURCE_CHARS = 2400
# Words that put someone in the picture: the viewer or narrator (you, I, we) or a
# third person (he, she). A cover is an empty place, so clauses with them go.
_NOT_PLACE = re.compile(r"\b(?:you|yours?|yourself|i|me|my|mine|myself|we|us|ours?|ourselves|"
                        r"he|she|him|her|hers|his|himself|herself)\b", re.I)
_WHERE_YOU = re.compile(r"\s*\b(?:where|as|while|when|in which|that)\b[^,;]*\b(?:you|your|i|me|my|we|our)\b.*$", re.I)
_POSSESSIVE = re.compile(r"\b(?:my|your|our)\s+", re.I)       # "your quiet bedroom" -> "quiet bedroom"
_PREAMBLE = re.compile(r"^([^:]{0,80}):\s*(.+)$")                # "Sure! Here it is: …", "Scene: …"
_SCENE_LABEL = re.compile(r"^(?:\*\*)?(?:description|place|scene|setting|location)\s*:\s*(?:\*\*)?", re.I)


def _plain(text, char_name: str = "") -> str:
    """Story text for the model to read: macros made readable, emphasis marks
    dropped (an *action* often says where we are, so its words stay)."""
    t = re.sub(r"\{\{\s*user\s*\}\}", "you", str(text or ""), flags=re.I)
    t = re.sub(r"\{\{\s*char\s*\}\}", char_name or "the character", t, flags=re.I)
    return re.sub(r"\s+", " ", t.replace("*", "")).strip()


def cover_scene_messages(story: dict, ch: Optional[dict] = None, book: Optional[dict] = None) -> Optional[list]:
    """The request for the cover's place line, or None when there's nothing to read."""
    ch, book = ch or {}, book or {}
    who = str(ch.get("name") or story.get("character_name") or "")
    parts = []
    for label, src in (("Scene", story.get("scene")), ("Scenario", ch.get("scenario")),
                       ("World", book.get("setting") or book.get("description"))):
        t = _plain(src, who)
        if t:
            parts.append(f"{label}: {t[:800]}")
    opening = [m for m in (story.get("messages") or [])
               if isinstance(m, dict) and m.get("role") in ("assistant", "user") and str(m.get("content") or "").strip()][:3]
    if opening:
        parts.append("Opening: " + " / ".join(_plain(m.get("content"), who)[:700] for m in opening))
    if not parts:
        return None
    return [{"role": "system", "content": COVER_SCENE_SYSTEM},
            {"role": "user", "content": "\n".join(parts)[:_SCENE_SOURCE_CHARS]}]


def clean_cover_scene(text: str, names=None, person_rx=None) -> str:
    """The model's line made safe to paint: one line, no label or quotes, no names,
    and no clause about a person (a cover is an empty place). "" = not usable."""
    t = re.sub(r"^```\w*|```$", "", (text or "").strip()).strip()
    line = next((ln.strip() for ln in t.splitlines() if ln.strip()), "").replace("*", " ")
    m = _PREAMBLE.match(line)
    if m and len(m.group(1).split()) <= 8:
        line = m.group(2)
    line = _SCENE_LABEL.sub("", line).strip().strip(" \"'“”‘’-•").strip()
    line = re.sub(r"[\"“”\[\]{}|#>`_]+", " ", line)
    # One sentence: a second one is usually the model slipping into the story.
    line = next((x for x in re.split(r"(?<=[.!?])\s+", line) if len(x.split()) >= 3), "")
    line = _drop_names(line, names or [])
    keep = []
    for c in (x.strip() for x in re.split(r"[,;]", line)):
        c = _POSSESSIVE.sub("", _WHERE_YOU.sub("", c)).strip()     # "a tavern where you sit" -> "a tavern"
        if c and not _NOT_PLACE.search(c) and not (person_rx and person_rx.search(c)):
            keep.append(c)
    out = re.sub(r"\s+", " ", ", ".join(keep)).strip(" .,;:")
    words = out.split()
    return " ".join(words[:30]) if len(words) >= 3 else ""


def cover_prompt(story: dict, ch: Optional[dict] = None, book: Optional[dict] = None, scene: str = "") -> str:
    """A story cover: the place it opens in (no people), in the house style.
    `scene` is the model's line about that place (see clean_cover_scene); without
    one, the first sentence of the scene / scenario / world is used."""
    ch = ch or {}
    names = [ch.get("name"), story.get("character_name"), (book or {}).get("name"), story.get("world"), ch.get("world")]
    setting = _drop_names(scene, names) if scene else ""
    for src in (() if setting else (story.get("scene"), ch.get("scenario"), (book or {}).get("setting"),
                                    (book or {}).get("description"))):
        setting = _drop_names(_first_sentence(src), names)
        if setting:
            break
    if not setting:
        world = _clean(story.get("world") or ch.get("world") or "")
        setting = DEFAULT_SETTING if not world else f"the land of {world}"
    # Room for the adult framing too: a setting can name a person ("the king's hall").
    setting = _fit(setting, PROMPT_TOKENS - est_tokens(f", {STYLE_COVER}") - ADULT_FRAME_TOKENS) or DEFAULT_SETTING
    return ", ".join((setting, STYLE_COVER))
