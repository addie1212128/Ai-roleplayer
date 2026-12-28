"""The languages LANTERN speaks.

Stories: characters can reply in any of these (Preferences › Language, or one story's
settings). Menus: the interface is translated into the ones that have a catalog in
static/i18n/. A language joins this list only once the safety checks understand it
too (under-18 signals, crisis words, youth framing; see safety.py), so nobody can
slip past them by writing in another language.
"""
from __future__ import annotations

# code: (English name, its own name)
LANGUAGES = {
    "en": ("English", "English"),
    "es": ("Spanish", "Español"),
    "pt": ("Portuguese", "Português"),
    "fr": ("French", "Français"),
    "de": ("German", "Deutsch"),
    "it": ("Italian", "Italiano"),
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
