"""The languages LANTERN speaks.

Stories: characters can reply in any of these (Preferences › Language, or one story's
settings). Menus: the interface is translated into the ones that have a catalog in
static/i18n/. A language joins this list only once the safety checks understand it
too (under-18 signals, crisis words, youth framing; see safety.py), so nobody can
slip past them by writing in another language.
"""
from __future__ import annotations

import re

# code: (English name, its own name)
LANGUAGES = {
    "en": ("English", "English"),
    "es": ("Spanish", "Español"),
    "pt": ("Portuguese", "Português"),
    "fr": ("French", "Français"),
    "de": ("German", "Deutsch"),
    "it": ("Italian", "Italiano"),
    "ja": ("Japanese", "日本語"),
    "ko": ("Korean", "한국어"),
}


def clean(code) -> str:
    """A known language code, or "" (automatic: the language you write in)."""
    code = str(code or "").strip().lower()[:8]
    return code if code in LANGUAGES else ""


def name(code: str) -> str:
    return LANGUAGES.get(code, ("", ""))[0]


def listing() -> list[dict]:
    """For the pickers: [{code, name, native}]."""
    return [{"code": c, "name": en, "native": own} for c, (en, own) in LANGUAGES.items()]


def story_language(settings: dict) -> str:
    """The language a story replies in: its own setting, else the account's, else ""."""
    settings = settings or {}
    return clean(settings.get("reply_language")) or clean((settings.get("account_prefs") or {}).get("reply_language"))


_KANA = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")      # hiragana, katakana: only Japanese uses them
_HANGUL = re.compile(r"[\uac00-\ud7a3]")                    # Hangul syllables: only Korean uses them


def written_language(text: str) -> str:
    """The language a message is plainly written in, where that's certain: Japanese (kana) or
    Korean (Hangul). "" otherwise, and the model follows the words as before."""
    text = text or ""
    if _KANA.search(text):
        return "ja"
    return "ko" if _HANGUL.search(text) else ""


def reply_language(settings: dict, messages: list) -> str:
    """The language the next reply is written in: the story's or the account's choice; else
    (Automatic, "the language you write in") Japanese or Korean when the player's latest message is
    in one, since a model tuned on English stories can drift back to English; else ""."""
    code = story_language(settings)
    if code:
        return code
    for m in reversed(messages or []):
        if m.get("role") == "user" and str(m.get("content") or "").strip():
            return written_language(m.get("content"))
    return ""


def reply_rule(code: str) -> str:
    """For the system prompt: every reply in this language."""
    code = clean(code)
    if not code:
        return ""
    en, own = LANGUAGES[code]
    label = en if en == own else f"{en} ({own})"
    return (f"\n\n[LANGUAGE] Write all of your replies in {label}: narration, dialogue, thoughts and "
            "out-of-character notes alike, even where the character, the world or earlier messages are "
            "written in another language. Keep names as they are.")


def reminder(code: str) -> str:
    """A short reminder near the end of the context (models drift back to English)."""
    code = clean(code)
    return f"[Reply in {LANGUAGES[code][0]}.]" if code else ""
