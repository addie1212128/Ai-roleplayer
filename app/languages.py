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
    "zh": ("Traditional Chinese", "繁體中文"),       # as written in Taiwan and Hong Kong
    "th": ("Thai", "ภาษาไทย"),
    "vi": ("Vietnamese", "Tiếng Việt"),
    "id": ("Indonesian", "Bahasa Indonesia"),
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
_THAI = re.compile(r"[\u0e01-\u0e5b]")                       # Thai letters: only Thai uses them
# Letters only Vietnamese uses: ă đ ơ ư and the tone-marked vowels (ạ ả ấ ầ ẩ … ỹ). Portuguese's ã õ â ê ô aren't.
_VIETNAMESE = re.compile(r"[ăđơưĂĐƠƯ\u1ea0-\u1ef9]")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")           # Chinese characters (Japanese uses them too)
# Common characters written one way in Simplified and another in Traditional Chinese (not 后: it's also
# Traditional, as in 皇后).
_SIMPLIFIED = set("们这说个来时为对国学没过会还让样么点见现开关问头体边长爱电话车东书门钱听觉应发经实种动机当从网号线给认识讲读写吗记刚别两难轻气乐欢员办该")
_TRADITIONAL = set("們這說個來時為對國學沒過會還讓樣麼點見現開關問頭體邊長愛電話車東書門錢聽覺應發經實種動機當從網號線給認識講讀寫嗎記剛別兩難輕氣樂歡員辦該")


def written_language(text: str) -> str:
    """The language a message is plainly written in, where that's certain: Japanese (kana), Korean
    (Hangul) or Traditional Chinese (Chinese characters, unless it's plainly Simplified: then the
    model follows the words, as it does for any language LANTERN doesn't list). "" otherwise."""
    text = text or ""
    if _KANA.search(text):
        return "ja"
    if _HANGUL.search(text):
        return "ko"
    if _THAI.search(text):
        return "th"
    if _VIETNAMESE.search(text):
        return "vi"
    if _HAN.search(text):
        simp = sum(1 for ch in text if ch in _SIMPLIFIED)
        trad = sum(1 for ch in text if ch in _TRADITIONAL)
        return "" if simp > trad else "zh"
    return "id" if looks_indonesian(text) else ""


# Indonesian has no letters of its own, so it's told by its everyday words (and Malay, nearly the same,
# counts too). Only when they make up a good share of the message, so English with a stray "dan" never does.
_ID_WORDS = frozenset((
    "yang dan tidak tak enggak nggak gak aku saya kamu anda ini itu dengan untuk ada sudah udah belum bisa ingin "
    "pengen apa kenapa mengapa bagaimana gimana siapa sekarang juga karena tapi tetapi kalau kalo saja aja banget "
    "sangat lagi kita kami mereka dia akan sedang terima kasih tolong maaf boleh punya seperti kayak lebih masih "
    "jadi kok sih dong deh nih mohon silakan selamat").split())
# In a picture prompt: the words people use to describe one.
_ID_PICTURE_WORDS = _ID_WORDS | frozenset((
    "seorang wanita pria perempuan laki gadis rambut gaun baju hutan kota hujan cahaya langit laut pantai gunung "
    "kastil istana naga ksatria penyihir berdiri duduk memakai mengenakan panjang pendek merah hitam putih biru hijau "
    "kuning emas perak cantik tampan gelap terang indah besar bulan matahari bintang pedang jubah topi tersenyum "
    "menatap lukisan bergaya di atas bawah dalam").split())


def looks_indonesian(text: str, picture: bool = False) -> bool:
    words = re.findall(r"[a-z]+", (text or "").lower())
    vocab = _ID_PICTURE_WORDS if picture else _ID_WORDS
    hits = [w for w in words if w in vocab]
    return len(set(hits)) >= (2 if picture else 3) and len(hits) >= (0.25 if picture else 0.3) * len(words)


def reply_language(settings: dict, messages: list) -> str:
    """The language the next reply is written in: the story's or the account's choice; else
    (Automatic, "the language you write in") Japanese, Korean or Traditional Chinese when the player's
    latest message is in one, since a model tuned on English stories can drift back to English; else ""."""
    code = story_language(settings)
    if code:
        return code
    said = [str(m.get("content") or "") for m in (messages or [])
            if m.get("role") == "user" and str(m.get("content") or "").strip()]
    if not said:
        return ""
    code = written_language(said[-1])
    if code == "zh" and any(_KANA.search(t) for t in said[-8:-1]):
        return "ja"        # a kanji-only line ("了解", "草") in a Japanese conversation is still Japanese
    return code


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
