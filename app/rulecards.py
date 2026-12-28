"""Rule cards: small cards a player plays into a story to change how its world works
(Eternal Night, Magic Is Forbidden, The Dead Walk, ...). A card in play shapes every
reply until it's lifted. There's a built-in deck, players write their own, and they
share them in the Community like characters and worlds.

A played card is copied into the story (`rules_in_play`), so editing or deleting the
card later never changes a story that's already under it. Each play and lift is logged
in `rule_events` with the message it happened before, so the chat can show it there,
and the next reply is nudged to show the change arriving in the scene.
"""
from __future__ import annotations

import time
from typing import Optional

from . import cardstats, storage

MAX_IN_PLAY = 5          # cards in play in one story at once
MAX_EVENTS = 60          # plays and lifts kept per story (for the markers in the chat)
MAX_CARDS = 200          # a player's own deck
NAME_MAX, TEXT_MAX, ICON_MAX = 60, 600, 8
DEFAULT_ICON = "🃏"


def _b(slug: str, icon: str, name: str, text: str, tags: list) -> dict:
    return {"id": "b-" + slug, "icon": icon, "name": name, "text": text, "tags": tags, "nsfw": False}


# The built-in deck. {{char}} and {{user}} are filled in when a card reaches the model.
BUILTIN = [
    _b("eternal-night", "🌑", "Eternal Night",
       "The sun has not risen in weeks. It is always night: cold, dark and lit only by fire, lamps and "
       "the moon. People are tired, frightened and short-tempered, and the things that hunt in the dark "
       "grow bold.", ["dark", "horror"]),
    _b("magic-forbidden", "🚫", "Magic Is Forbidden",
       "Magic has been outlawed. Using it openly means arrest or worse, so anyone who can cast hides "
       "it: spells are whispered, rare and dangerous to be caught at, and informers are everywhere.",
       ["magic", "intrigue"]),
    _b("dead-walk", "🧟", "The Dead Walk",
       "The dead have begun to rise. Corpses stagger back to their feet hungry for the living, every "
       "death adds to their number, and nowhere is fully safe.", ["horror", "survival"]),
    _b("blood-moon", "🩸", "Blood Moon",
       "A red moon hangs in the sky. Tempers run hot, beasts and monsters turn savage, and old curses "
       "and wild magic stir for as long as it lasts.", ["dark", "magic"]),
    _b("wild-magic", "🔮", "Wild Magic",
       "Magic has gone unstable. Any spell or enchantment can misfire in strange, surprising ways, and "
       "odd magical effects flicker up on their own.", ["magic", "chaos"]),
    _b("truth-spell", "🗣️", "Truth Spell",
       "A spell lies over the land: no one can speak a lie. People can stay silent, dodge or choose "
       "their words carefully, but anything said aloud is true.", ["magic", "drama"]),
    _b("the-fog", "🌫️", "The Fog",
       "A thick, unnatural fog has rolled in. You can barely see a few paces ahead, sounds carry "
       "strangely, people get lost easily, and something seems to move inside it.", ["mystery", "horror"]),
    _b("endless-storm", "⛈️", "The Endless Storm",
       "A storm that won't end batters the land: driving rain, howling wind, lightning and flooded "
       "roads. Travel is dangerous and everyone looks for shelter.", ["weather", "survival"]),
    _b("endless-winter", "❄️", "Endless Winter",
       "Winter came and never left. Snow buries everything, food and firewood run short, and the cold "
       "itself has become an enemy.", ["weather", "survival"]),
    _b("plague", "🦠", "Plague",
       "A sickness is spreading. People cover their faces, avoid strangers and fear every cough; "
       "healers are overwhelmed and the sick are shut away.", ["dark", "survival"]),
    _b("war", "⚔️", "War Has Come",
       "War has broken out. Soldiers march the roads, food and supplies are seized for the army, "
       "borders close, and everyone is pushed to choose a side.", ["war", "drama"]),
    _b("curfew", "🕯️", "Curfew",
       "A strict curfew holds: no one may be out after dark. Guards patrol the streets, and anyone "
       "caught outside at night is arrested and questioned.", ["intrigue", "city"]),
    _b("masquerade", "🎭", "The Masquerade",
       "Everyone wears a mask in public, by law or by custom. Faces stay hidden, identities are "
       "uncertain, and anyone could be anyone.", ["intrigue", "romance"]),
    _b("wanted", "📜", "Wanted",
       "A large reward has been posted for {{user}}'s capture. Bounty hunters, guards and opportunists "
       "are all looking, and anyone who recognizes {{user}} might turn them in.", ["danger", "adventure"]),
    _b("blackout", "🔌", "Blackout",
       "All power and technology have failed: no lights, phones, engines or screens. The world has to "
       "make do with fire, daylight and muscle.", ["modern", "survival"]),
    _b("time-loop", "🌀", "Time Loop",
       "The day keeps repeating. When it ends (or if {{user}} dies), time snaps back to this morning "
       "and only {{user}} remembers what happened; {{char}} starts the day fresh unless {{user}} "
       "convinces them.", ["mystery", "sci-fi"]),
    _b("festival", "🎉", "Festival Night",
       "A great festival fills the streets: music, masks, food stalls, dancing and drink. The crowds "
       "are thick, the usual rules are looser, and anything can happen tonight.", ["cozy", "romance"]),
    _b("haunting", "👻", "The Haunting",
       "The dead don't rest here. Ghosts are seen and heard: cold spots, whispers, doors that move on "
       "their own, and spirits with unfinished business.", ["horror", "mystery"]),
    _b("famine", "🍂", "Famine",
       "Food has run out. People are hungry, prices are impossible, and desperation makes even good "
       "people steal, hoard and fight.", ["dark", "survival"]),
    _b("silent-gods", "🔇", "The Gods Are Silent",
       "Prayers go unanswered. Divine magic and miracles have stopped working, temples are in turmoil, "
       "and people wonder what happened to their gods.", ["magic", "mystery"]),
]
_BUILTIN_BY_ID = {c["id"]: c for c in BUILTIN}


def clean(data: dict) -> dict:
    """A rule card's own fields, tidied: name, icon, text, tags and the 18+ flag."""
    data = data if isinstance(data, dict) else {}
    return {
        "name": " ".join(str(data.get("name") or "").split())[:NAME_MAX],
        "icon": str(data.get("icon") or "").strip()[:ICON_MAX] or DEFAULT_ICON,
        "text": str(data.get("text") or "").strip()[:TEXT_MAX],
        "tags": cardstats.clean_tags(data.get("tags")),
        "nsfw": bool(data.get("nsfw")),
    }


def deck() -> list[dict]:
    """Every card the current player can play: the built-in deck, then their own."""
    return ([{**c, "builtin": True} for c in BUILTIN]
            + [{**c, "builtin": False} for c in storage.list_rulecards()])


def find(card_id: str) -> Optional[dict]:
    """A built-in card or one of the current player's own, or None."""
    card_id = str(card_id or "")
    if card_id in _BUILTIN_BY_ID:
        return {**_BUILTIN_BY_ID[card_id], "builtin": True}
    if not storage.is_safe_id(card_id):
        return None
    c = storage.get_rulecard(card_id)
    return {**c, "builtin": False} if c else None


def _answered_since(story: dict, at: int) -> bool:
    """Has a reply been written since message index `at`? (If the story was rewound to
    before that point, the moment has passed: count it as answered, so no nudge lingers.)"""
    msgs = story.get("messages") or []
    at = max(0, int(at or 0))
    if at > len(msgs):
        return True
    return any(isinstance(m, dict) and m.get("role") == "assistant" for m in msgs[at:])


def _log(story: dict, entry: dict, action: str) -> None:
    ev = {"play": entry.get("id"), "name": entry.get("name") or "", "icon": entry.get("icon") or DEFAULT_ICON,
          "action": action, "at_msg": len(story.get("messages") or []), "at": time.time()}
    story["rule_events"] = (list(story.get("rule_events") or []) + [ev])[-MAX_EVENTS:]


def play(story: dict, card: dict) -> dict:
    """Put a card into play in this story (a copy of it). Raises ValueError, with a
    reason the player can read, when it can't be played."""
    name, text = (card.get("name") or "").strip(), (card.get("text") or "").strip()
    if not name or not text:
        raise ValueError("That card has no rule written on it.")
    rules = list(story.get("rules_in_play") or [])
    if any(r.get("card_id") == card.get("id") for r in rules):
        raise ValueError(f"“{name}” is already in play.")
    if len(rules) >= MAX_IN_PLAY:
        raise ValueError(f"Up to {MAX_IN_PLAY} rule cards can be in play at once. Lift one first.")
    entry = {"id": storage.new_id(), "card_id": card.get("id"), "name": name,
             "icon": card.get("icon") or DEFAULT_ICON, "text": text,
             "at_msg": len(story.get("messages") or []), "at": time.time()}
    if card.get("from_card"):
        entry["from_card"] = card["from_card"]          # downloaded: plays count back to its card
    story["rules_in_play"] = rules + [entry]
    _log(story, entry, "played")
    return entry


def lift(story: dict, play_id: str) -> Optional[dict]:
    """Take a card out of play. Lifted before any reply since it was played, it leaves
    no trace (a misplay, not part of the story). Returns the card lifted, or None."""
    rules = list(story.get("rules_in_play") or [])
    hit = next((r for r in rules if r.get("id") == play_id), None)
    if not hit:
        return None
    story["rules_in_play"] = [r for r in rules if r.get("id") != play_id]
    if not _answered_since(story, hit.get("at_msg") or 0):
        evs = list(story.get("rule_events") or [])
        for i in range(len(evs) - 1, -1, -1):
            if evs[i].get("action") == "played" and evs[i].get("play") == hit.get("id"):
                del evs[i]
                break
        story["rule_events"] = evs
    else:
        _log(story, hit, "lifted")
    return hit


def _gist(text: str, cap: int = 90) -> str:
    first = text.strip().split(". ")[0].rstrip(".")
    return first if len(first) <= cap else first[:cap].rsplit(" ", 1)[0] + "…"


def prompt_block(story: dict) -> str:
    """The cards in play, for the system prompt (after the world's own setting and rules)."""
    rules = [r for r in (story.get("rules_in_play") or []) if (r.get("text") or "").strip()]
    if not rules:
        return ""
    lines = "\n".join(f"- {r.get('name') or 'Rule'}: {r['text'].strip()}" for r in rules)
    return ("\n\n[RULE CARDS IN PLAY: the player has changed how this world works. These hold until "
            "they're lifted, and win over the world's usual rules wherever they clash:]\n" + lines)


def reminder(story: dict) -> str:
    """A one-line reminder kept near the end of the context, so a long story doesn't drift."""
    rules = [r for r in (story.get("rules_in_play") or []) if (r.get("text") or "").strip()]
    if not rules:
        return ""
    return "[Still in play: " + "; ".join(f"{r.get('name')} ({_gist(r['text'])})" for r in rules) + ".]"


def nudge(story: dict) -> str:
    """For the next reply only: cards played or lifted since the last reply."""
    played, lifted = [], []
    for ev in story.get("rule_events") or []:
        if _answered_since(story, ev.get("at_msg") or 0):
            continue
        (played if ev.get("action") == "played" else lifted).append(ev.get("name") or "")
    parts = []
    if played:
        parts.append("Just now, the world changed (" + ", ".join(played) + "): show the change arriving "
                     "in this scene, through what the characters see, hear and feel")
    if lifted:
        parts.append("This no longer holds (" + ", ".join(lifted) + "): let the world settle back")
    if not parts:
        return ""
    return "[" + ". ".join(parts) + ". Don't mention cards or game rules; just tell the story.]"
