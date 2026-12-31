"""The one-sentence character creator (Describe › Review › Polish).

* ``draft_messages(concept)`` — the prompt that drafts a whole character from a
  sentence: name, tagline, age, profile, personality, scenario, three greetings,
  tags, a voice suggestion and an emoji, as one JSON object.
* ``field_messages(field, concept, character)`` — "Write for me" for one field,
  consistent with everything already filled in.
* ``clean_draft`` / ``clean_field`` — tidy what the model wrote (labels, quotes,
  lengths, tag lists) and keep every character an adult: an age under 18 is
  dropped, and ``concept_problem`` refuses concepts that describe a minor.

The endpoints live in main.py; everything is saved through the normal
character API, so the platform rules (``safety.check_character``) apply there.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from . import safety

ADULT_RULE = ("Every LANTERN character is an adult, 18 or older in age, body and behaviour. "
              "Never write them as a child or a teenager, or as younger-seeming.")

# field: (label, instruction, max characters kept, max tokens to generate)
FIELDS: dict[str, tuple[str, str, int, int]] = {
    "name": ("name", "A name that fits who they are: a first name, or a first and last name. "
             "Reply with the name only.", 60, 24),
    "tagline": ("tagline", "A one-line hook for their card, under 90 characters: who they are to "
                "{{user}}, then two or three traits, like \"Your devoted knight · protective, "
                "thoughtful, a little possessive\".", 140, 60),
    "greeting": ("greeting", "Their opening message in a new story: 2 to 5 sentences in character, "
                 "*actions* in asterisks and \"speech\" in quotes, speaking to {{user}} and ending on "
                 "something {{user}} can answer. Make it a different moment from any greeting they "
                 "already have.", 1500, 320),
    "appearance": ("looks", "What they look like, in one sentence a painter could work from: build, "
                   "hair, eyes, clothes, one striking detail. Describe an adult.", 400, 90),
    "description": ("profile", "Their profile pitch: 2 to 4 sentences on who they are and what makes "
                    "them worth talking to.", 1200, 260),
    "personality": ("personality", "Their personality: 3 to 5 sentences on temperament, habits, "
                    "quirks, and how they treat {{user}}.", 1200, 260),
    "scenario": ("scenario", "Where a story with them opens: 1 or 2 sentences about the situation "
                 "and the place.", 600, 140),
    "example_dialogue": ("example dialogue", "Two short example exchanges that show how they talk, "
                         "in exactly this format:\n{{user}}: ...\n{{char}}: ...", 1500, 360),
    "tags": ("tags", "3 to 5 short lowercase tags for genre and mood, comma-separated, like: "
             "fantasy, slow burn, protective.", 120, 40),
    "voice_hint": ("voice", "How they sound when they speak, in 4 to 10 words, like: low, warm "
                   "baritone with a slight rasp.", 80, 30),
    "extra_notes": ("private notes", "2 or 3 short private notes for the storyteller: a secret, a "
                    "boundary, something to remember about them.", 800, 200),
}

DRAFT_SYSTEM = (
    "You draft characters for LANTERN, a roleplay app for adults. " + ADULT_RULE + " "
    "Given a one-sentence concept, respond with ONLY a JSON object (no prose, no markdown fence) "
    "with these fields: "
    '"name"; "tagline" (a one-line card hook under 90 characters: who they are to {{user}}, then '
    'two or three traits, separated by " · "); "age" (a number, 18 or older); "gender"; '
    '"pronouns"; "appearance" (one sentence a painter could work from: build, hair, eyes, clothes, '
    'one striking detail); "description" (a 2-4 sentence profile pitch); "personality" (3-5 sentences); '
    '"scenario" (1-2 sentences: where a story with them opens); "greetings" (an array of 3 '
    "different opening messages, each 2-5 sentences in character, *actions* in asterisks and "
    '\\"speech\\" in quotes, speaking to {{user}}); "tags" (an array of 3-5 short lowercase genre '
    'and mood tags); "voice_hint" (how they sound, 4-10 words); "avatar" (one emoji). '
    "Write {{user}} for the person they talk to. Output valid JSON only."
)

FIELD_SYSTEM = (
    "You help write characters for LANTERN, a roleplay app for adults. " + ADULT_RULE + " "
    "Write ONE field of a character: their {label}. {instruction} "
    "Reply with that text only: no label, no quotes around it, no notes."
)

# Concepts that make the character a minor are refused before the model sees them.
_MINOR_AGE = re.compile(r"\b(?:[1-9]|1[0-7])\s*[- ]?(?:years?\s*old|year[- ]old|yrs?\s*old|y/?o)\b"
                        r"|\bage[ds]?\s*:?\s*(?:[1-9]|1[0-7])\b", re.I)
_MINOR_NOUN = re.compile(r"\b(?:a|an)\s+(?:young\s+|little\s+)?(?:child|kid|(?:little|young)\s+(?:girl|boy|lad|lass)|"
                         r"school\s?girl|school\s?boy|teenager|teen|minor|pre-?teen|tween|"
                         r"middle[- ]schooler|high[- ]schooler|toddler|baby)\b"
                         r"(?!\s+(?:idol|star|drama|movie|show|heartthrob|years|at\s+heart|of\b))", re.I)
MINOR_CONCEPT = ("LANTERN characters are adults. Describe someone 18 or older, and keep them "
                 "adult in body and behaviour.")

_LABEL = re.compile(r"^\s*(?:\*\*)?(?:name|tagline|greeting|profile|description|personality|scenario|"
                    r"example dialogue|tags|voice|private notes|looks|appearance)\s*(?:\*\*)?\s*:\s*(?:\*\*)?\s*", re.I)


def concept_problem(text: str) -> Optional[str]:
    """Why a concept can't be drafted (it describes a minor), or None."""
    t = text or ""
    if (safety.mentions_minor_sexual(t) or _MINOR_AGE.search(t) or _MINOR_NOUN.search(t)
            or safety.describes_minor_cjk(t)):
        return MINOR_CONCEPT
    return None


def _known(character: Optional[dict], skip: str) -> dict:
    """The filled-in fields, for context (never the one being written)."""
    out = {}
    for k, v in (character or {}).items():
        if k == skip or k in ("avatar_image", "id"):
            continue
        if isinstance(v, list):
            v = [str(x).strip() for x in v if str(x or "").strip()][:5]
            if v:
                out[k] = v
        elif isinstance(v, (str, int, float)) and str(v).strip():
            out[k] = str(v).strip()[:800]
    return out


def draft_messages(concept: str) -> list:
    return [{"role": "system", "content": DRAFT_SYSTEM},
            {"role": "user", "content": f"Concept: {concept.strip()}"}]


def field_messages(field: str, concept: str, character: Optional[dict]) -> list:
    label, instruction, _, _ = FIELDS[field]
    known = _known(character, "greetings" if field == "greeting" else field)
    if field == "greeting":
        known["greetings already written"] = [g for g in (character or {}).get("greetings", []) if str(g).strip()][:5]
    parts = [f"Concept: {concept.strip()}" if (concept or "").strip() else "Concept: (none — use what we have)"]
    if known:
        parts.append("What we have so far:\n" + json.dumps(known, ensure_ascii=False, indent=1))
    return [{"role": "system", "content": FIELD_SYSTEM.format(label=label, instruction=instruction)},
            {"role": "user", "content": "\n\n".join(parts)}]


def max_tokens(field: str) -> int:
    return FIELDS[field][3]


def _unwrap(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"^```[a-z]*\s*|\s*```$", "", t, flags=re.I).strip()
    t = _LABEL.sub("", t, count=1).strip()
    return t


def _unquote(t: str) -> str:
    """Drop one pair of quotes wrapping the whole thing (never inner speech)."""
    if len(t) >= 2 and t[0] in "\"'“‘" and t[-1] in "\"'”’" and sum(t.count(c) for c in "\"“”") <= 2:
        return t[1:-1].strip()
    return t


def parse_tags(value) -> list:
    items = value if isinstance(value, list) else re.split(r"[,\n;]+", str(value or ""))
    out = []
    for x in items:
        t = re.sub(r"[^\w\s\-']", "", str(x or "")).strip().lstrip("#").lower()
        t = re.sub(r"\s+", " ", t)
        if t and len(t) <= 24 and t not in out:
            out.append(t)
    return out[:6]


def adult_age(value) -> str:
    """An age to keep: a number 18+ (as text), or an ageless word; anything else is dropped."""
    s = str(value or "").strip()
    m = re.search(r"\d{1,5}", s)
    if m:
        return m.group(0) if int(m.group(0)) >= 18 else ""
    return s[:20] if re.fullmatch(r"(?i)(adult|ageless|immortal|ancient|timeless)", s) else ""


def clean_field(field: str, text: str) -> str:
    """Tidy one model-written field. Empty means 'try again'."""
    _, _, limit, _ = FIELDS[field]
    t = _unwrap(text)
    if field in ("name", "tagline", "voice_hint"):
        t = t.split("\n")[0].strip()
        if field in ("name", "voice_hint"):
            t = t.rstrip(".").strip()
        t = _unquote(t).strip()
        if field in ("name", "voice_hint"):
            t = t.rstrip(".").strip()
    elif field == "tags":
        return ", ".join(parse_tags(t))
    elif field not in ("greeting", "example_dialogue"):
        t = _unquote(t)
    return t[:limit].strip()


def clean_draft(data: dict, concept: str = "") -> dict:
    """The drafted character, tidied: every field a string except greetings and
    tags (lists); an under-18 age is dropped; at most three greetings."""
    data = data if isinstance(data, dict) else {}
    out = {}
    for f in ("name", "tagline", "appearance", "description", "personality", "scenario", "voice_hint"):
        out[f] = clean_field(f, str(data.get(f) or ""))
    out["gender"] = str(data.get("gender") or "").strip()[:30]
    out["pronouns"] = str(data.get("pronouns") or "").strip()[:30]
    out["age"] = adult_age(data.get("age"))
    greets = data.get("greetings")
    if not isinstance(greets, list):
        greets = [data.get("greeting")] + list(data.get("alternate_greetings") or [])
    out["greetings"] = [clean_field("greeting", str(g)) for g in greets if str(g or "").strip()][:3]
    out["tags"] = parse_tags(data.get("tags"))
    av = str(data.get("avatar") or "").strip()
    out["avatar"] = av if 0 < len(av) <= 4 else "🎭"
    if not out["name"]:
        out["name"] = (concept or "New character").strip()[:40]
    return out


def as_character(draft: dict) -> dict:
    """A draft in the shape safety.check_character reads."""
    greets = list(draft.get("greetings") or [])
    return {"name": draft.get("name", ""), "age": draft.get("age", ""), "tagline": draft.get("tagline", ""),
            "appearance": draft.get("appearance", ""), "tags": list(draft.get("tags") or []),
            "speech_style": draft.get("voice_hint", ""),
            "description": draft.get("description", ""), "personality": draft.get("personality", ""),
            "scenario": draft.get("scenario", ""), "greeting": greets[0] if greets else "",
            "alternate_greetings": greets[1:], "extra_notes": draft.get("extra_notes", ""),
            "example_dialogue": draft.get("example_dialogue", "")}
