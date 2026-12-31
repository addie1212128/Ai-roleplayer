"""Server-side prompt assembly — the backbone of the roleplay engine.

`assemble_prompt()` turns a story + character + persona + lorebook + settings
into the exact `messages` list sent to Ollama, in a fixed, deliberate order
with token budgeting done BEFORE depth-injected pieces are spliced in. This is
the single biggest difference between a real RP frontend and a flat chat loop.

Assembly order (stable → volatile):
  1. system block  (instruct framing + character card + persona + how-to-play)
  2. lorebook "before" + constant entries
  3. [Story so far] rolling summaries
  4. example dialogue (dropped first when budget is tight, unless pinned)
  5. chat history (newest kept, filling the remaining budget)
  6. depth-injected, AFTER budgeting: @depth lorebook, author's note,
     post-history instructions, and a final in-character reminder.
"""
from __future__ import annotations

import re
from typing import Optional

from . import languages, rulecards, safety

# ---------------------------------------------------------------------------
# token estimation (pre-call). Ground-truth counts come back from Ollama as
# prompt_eval_count and are used for the UI meter; budgeting uses this estimate.
# ---------------------------------------------------------------------------

def est_tokens(text: str) -> int:
    if not text:
        return 0
    # ASCII averages ~4 chars/token; CJK and other wide scripts are closer to
    # ~1 token per character, so count them heavier to avoid undercounting
    # (an undercount would silently overflow num_ctx).
    ascii_chars = sum(1 for c in text if ord(c) < 0x80)
    wide_chars = len(text) - ascii_chars
    return max(1, ascii_chars // 4 + wide_chars)


def _msgs_tokens(msgs: list[dict]) -> int:
    # +4 per message approximates role/format overhead.
    return sum(est_tokens(m.get("content", "")) + 4 for m in msgs)


# ---------------------------------------------------------------------------
# macros
# ---------------------------------------------------------------------------

_MACRO_RE = re.compile(r"\{\{char\}\}|\{\{user\}\}|<BOT>|<USER>")


def substitute(text: str, char_name: str, user_name: str) -> str:
    if not text:
        return text or ""
    # One pass over the original text so a macro appearing inside a replacement
    # value (e.g. a character literally named "{{user}}") is not re-substituted.
    c = char_name or "the character"
    u = user_name or "You"
    table = {"{{char}}": c, "<BOT>": c, "{{user}}": u, "<USER>": u}
    return _MACRO_RE.sub(lambda m: table[m.group(0)], text)


# ---------------------------------------------------------------------------
# reasoning-model <think> stripping
# ---------------------------------------------------------------------------

_THINK_RE = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.DOTALL | re.IGNORECASE)


def strip_think(text: str) -> str:
    """Remove closed reasoning blocks so they never reach the RP log or history."""
    if not text:
        return text or ""
    cleaned = _THINK_RE.sub("", text)
    # Any opener still present (either spelling) is unclosed — a stream cut
    # mid-thought. Drop from it to the end.
    m = re.search(r"<think(?:ing)?>", cleaned, re.IGNORECASE)
    if m:
        cleaned = cleaned[: m.start()]
    return cleaned.strip()


# ---------------------------------------------------------------------------
# default system-prompt template (used when a character sets no system_prompt)
# ---------------------------------------------------------------------------

_DEFAULT_SYSTEM = """You are {{char}}, a real person within this collaborative fiction, never an AI, assistant, or language model. Never break character, add disclaimers or content warnings, or mention being an AI. If unsure, stay in character and keep the scene going.

[CHARACTER]
{{char}} — {description}
Personality: {personality}{profile_block}

[SCENE]
{scenario}
{persona_block}[HOW TO PLAY]
You write only for {{char}}, other NPCs, and the surrounding world.{pov_line} Treat {{user}} as an autonomous person whose thoughts, speech, decisions, and actions are unknown until they state them; describe {{user}} only through what {{char}} can actually see or hear. Drive the story forward through {{char}}'s actions, the NPCs, and the environment. When the moment calls for {{user}} to react, end on a clear opening — an action, a question, an expectant beat — and stop. Never decide {{user}}'s choices, words, movements, or feelings, and never treat silence as agreement.

[PROSE]
Wrap actions and narration in *asterisks*; put spoken words in "quotation marks". Match the length and style of the opening message. Vary your sentence openings. Avoid tired clichés like "a shiver down the spine", "barely above a whisper", "eyes sparkling with mischief", and the "not X, but Y" construction."""


def parse_ban_phrases(raw) -> list[str]:
    """Clean a user's anti-slop ban list into a bounded, de-duped phrase list.

    One phrase per line (so a phrase may itself contain commas, e.g. the classic
    "not X, but Y"). Tolerates a raw string or an already-split list; strips
    blanks and case-insensitive duplicates and caps the count so a huge list
    can't blow the prompt budget.
    """
    if isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    elif isinstance(raw, str):
        parts = raw.splitlines()
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        p = p.strip()
        if not p:
            continue
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
        if len(out) >= 60:          # bound prompt bloat from a pasted wall of text
            break
    return out


def ban_phrases_injection(raw) -> Optional[str]:
    """A strong, late system line telling the model to avoid the banned phrases,
    or None if the list is empty."""
    bans = parse_ban_phrases(raw)
    if not bans:
        return None
    quoted = ", ".join(f'"{b}"' for b in bans)
    return ("[Banned words and phrases — do NOT use any of these, or an obvious "
            f"paraphrase, anywhere in your reply: {quoted}. Rewrite around them.]")


def _pov_line(pov: str) -> str:
    if pov == "first":
        return " Write in first person as {{char}}."
    if pov == "third":
        return " Maintain a third-person-limited perspective anchored to {{char}}."
    return ""  # empty: let the greeting set the voice (the PROSE line says to match it)


# Structured, three-tier profile fields (SimsChat-style). Only non-empty ones
# are rendered, so characters stay simple unless the author fills them in.
_PROFILE_FIELDS = [
    ("Age", "age"), ("Gender", "gender"), ("Pronouns", "pronouns"), ("Appearance", "appearance"),
    ("Role", "role"), ("Character type", "character_type"), ("Also known as", "aliases"),
    ("Career", "career"), ("Aspiration", "aspiration"),
    ("Traits", "traits"), ("Skills", "skills"),
    ("Abilities", "abilities"), ("Weaknesses", "weaknesses"),
    ("Motives", "motives"), ("Fears", "fears"),
    ("Speech style", "speech_style"), ("Tone", "tone"),
    ("Relationships", "relationships"), ("Living situation", "living"),
]


def _profile_block(character: dict) -> str:
    lines = [f"{label}: {str(character.get(key)).strip()}"
             for label, key in _PROFILE_FIELDS
             if character.get(key) and str(character.get(key)).strip()]
    return ("\n" + "\n".join(lines)) if lines else ""


# Longer, free-form card sections (GM / worldbuilding style). Each renders as a
# labelled [SECTION] block appended to the system prompt, only when filled in.
# Macros ({{char}}/{{user}}) inside the values resolve with the rest of the block.
# Character-level sections. Worldbuilding (SETTING/RULES/OTHER CHARACTERS) is now
# authored on a World (lorebook) and injected via world_sections(), but these are
# kept so imported cards / presets that bundle their own worldbuilding still work.
_CARD_SECTIONS = [
    ("SETTING", "setting"),
    ("ABOUT {{user}}", "about_user"),
    ("RULES", "rules"),
    ("INTIMATE PROFILE", "intimate"),
    ("OTHER CHARACTERS", "npcs"),
    ("ADDITIONAL CONTEXT", "extra_notes"),
]


def character_sections(character: dict, allow_intimate: bool = True) -> str:
    """Render the character's extra worldbuilding/GM sections as labelled blocks,
    appended after the main system block. Empty string when none are filled.
    When allow_intimate is False, the intimate profile is dropped (per-account
    content boundary in accounts mode)."""
    blocks = []
    for label, key in _CARD_SECTIONS:
        if key == "intimate" and not allow_intimate:
            continue
        val = str(character.get(key) or "").strip()
        if val:
            blocks.append(f"[{label}]\n{val}")
    return ("\n\n" + "\n\n".join(blocks)) if blocks else ""


# World-level sections, defined once on the world (lorebook) and shared by every
# character in it. Rendered as the same labelled [SECTION] blocks.
_WORLD_SECTIONS = [("SETTING", "setting"), ("RULES", "rules"), ("OTHER CHARACTERS", "npcs")]


def world_sections(lorebook: Optional[dict]) -> str:
    """Render a world's setting/rules/NPCs as labelled [SECTION] blocks."""
    if not lorebook:
        return ""
    blocks = []
    for label, key in _WORLD_SECTIONS:
        val = str(lorebook.get(key) or "").strip()
        if val:
            blocks.append(f"[{label}]\n{val}")
    return ("\n\n" + "\n\n".join(blocks)) if blocks else ""


def relationships_block(character: dict, char_name: str) -> str:
    """Render a character's defined relationships (to other characters and items)
    as a labelled block, so the AI knows who/what they're connected to and keeps
    it consistent. Reads `links_resolved` — a list of {name, type, relation} the
    caller resolves from the raw links (names looked up fresh). Empty when none."""
    links = character.get("links_resolved") or []
    rows = []
    for l in links:
        name = (l.get("name") or "").strip()
        if not name:
            continue
        rel = (l.get("relation") or "").strip()
        rows.append(f"- {name}: {rel}" if rel else f"- {name}")
        if len(rows) >= 24:          # bound prompt bloat from a huge link list
            break
    if not rows:
        return ""
    return (f"[How {char_name} is connected — established relationships; keep them "
            f"consistent and let them shape {char_name}'s choices and tone]\n"
            + "\n".join(rows))


def groups_block(character: dict, char_name: str) -> str:
    """Render the character's social-group memberships (factions/families/guilds)
    so the AI knows their allegiances and keeps them consistent. Reads
    `groups_resolved` — [{name, type, description, members}]. Empty when none."""
    groups = character.get("groups_resolved") or []
    rows = []
    for g in groups:
        name = (g.get("name") or "").strip()
        if not name:
            continue
        typ = (g.get("type") or "").strip()
        desc = (g.get("description") or "").strip()
        others = [m for m in (g.get("members") or []) if m]
        line = f"- {name}" + (f" ({typ})" if typ else "")
        extra = []
        if desc:
            extra.append(desc)
        if others:
            extra.append("other members: " + ", ".join(others[:12]))
        if extra:
            line += " — " + "; ".join(extra)
        rows.append(line)
        if len(rows) >= 12:          # bound prompt bloat
            break
    if not rows:
        return ""
    return (f"[{char_name}'s groups & allegiances — established memberships; keep them "
            f"consistent and let them shape loyalties and behavior]\n" + "\n".join(rows))


def build_system_block(character: dict, persona: Optional[dict], allow_intimate: bool = True) -> str:
    desc = (character.get("description") or "").strip()
    personality = (character.get("personality") or "").strip()
    scenario = (character.get("scenario") or "").strip()
    persona_desc = ((persona or {}).get("description") or "").strip()

    persona_block = ""
    if persona_desc:
        persona_block = f"\n[WHO {{{{user}}}} IS]\n{persona_desc}\n\n"
    else:
        persona_block = "\n"

    fields = {
        "description": desc or "(no description)",
        "personality": personality or "(unspecified)",
        "scenario": scenario or "(open scene)",
        "persona_block": persona_block,
        "pov_line": _pov_line(character.get("pov", "")),
        "profile_block": _profile_block(character),
    }
    # Single-pass field substitution. We deliberately do NOT use str.format()
    # here: the template also carries {{char}}/{{user}} macros, and .format()
    # would collapse those to {char}/{user}, which substitute() (double-brace
    # only) would then never resolve. A single re.sub over the exact field
    # tokens leaves the macros intact for substitute() to handle later, and
    # never re-scans the inserted values.
    default = re.sub(
        r"\{(description|personality|scenario|persona_block|pov_line|profile_block)\}",
        lambda m: fields[m.group(1)],
        _DEFAULT_SYSTEM,
    )
    override = (character.get("system_prompt") or "").strip()
    base = override.replace("{{original}}", default) if override else default
    # The platform rules ride on EVERY system prompt (incl. a card's own override)
    # so no character, import or prompt edit can talk the model out of them.
    return base + character_sections(character, allow_intimate) + "\n\n" + safety.PLATFORM_RULE


# ---------------------------------------------------------------------------
# example dialogue (mes_example) parsing
# ---------------------------------------------------------------------------

def parse_examples(mes_example: str, char_name: str, user_name: str) -> list[dict]:
    """Parse <START>-separated example blocks into user/assistant message dicts."""
    if not mes_example or not mes_example.strip():
        return []
    text = substitute(mes_example, char_name, user_name)
    blocks = re.split(r"<START>", text, flags=re.IGNORECASE)
    msgs: list[dict] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        # Split on "{{user}}:"/"{{char}}:" style labels if present.
        lines = block.split("\n")
        current_role = None
        buf: list[str] = []

        def flush():
            if current_role and buf:
                msgs.append({"role": current_role, "content": "\n".join(buf).strip()})

        for line in lines:
            m = re.match(rf"^\s*({re.escape(user_name)}|{re.escape(char_name)})\s*:\s*(.*)$", line)
            if m:
                flush()
                buf = []
                current_role = "user" if m.group(1) == user_name else "assistant"
                if m.group(2):
                    buf.append(m.group(2))
            else:
                buf.append(line)
        flush()
        if current_role is None and block:
            # Unlabeled block — treat as a single assistant example.
            msgs.append({"role": "assistant", "content": block})
    return msgs


def examples_block_text(mes_example: str, char_name: str, user_name: str) -> str:
    """Render example dialogue as ONE fenced system block (not fake chat turns),
    so it can't break user/assistant alternation or bleed into the live scene."""
    turns = parse_examples(mes_example, char_name, user_name)
    if not turns:
        return ""
    lines = [f"{user_name if m['role'] == 'user' else char_name}: {m['content']}" for m in turns]
    return (f"[Example dialogue — {char_name}'s voice and style, for reference only, "
            f"NOT part of the current scene]\n" + "\n".join(lines))


# ---------------------------------------------------------------------------
# lorebook / world info scanning
# ---------------------------------------------------------------------------

def _key_matches(text_lower: str, key: str, whole_words: bool) -> bool:
    key = (key or "").strip().lower()
    if not key:
        return False
    # Whole-word matching only makes sense for ASCII word-ish keys. For CJK
    # (no spaces between words) or keys bounded by punctuation, \b never fires,
    # so fall back to substring matching.
    if whole_words and key.isascii() and key[0].isalnum() and key[-1].isalnum():
        return re.search(r"\b" + re.escape(key) + r"\b", text_lower) is not None
    return key in text_lower


def _entry_fires(entry: dict, text_lower: str) -> bool:
    if not entry.get("enabled", True):
        return False
    if entry.get("constant"):
        return True
    whole = entry.get("matchWholeWords", True)
    keys = entry.get("keys", []) or []
    primary = any(_key_matches(text_lower, k, whole) for k in keys)
    if not primary:
        return False
    if entry.get("selective") and (entry.get("keysecondary") or []):
        sec = entry["keysecondary"]
        logic = (entry.get("selectiveLogic") or "AND_ANY").upper()
        sec_any = any(_key_matches(text_lower, k, whole) for k in sec)
        sec_all = all(_key_matches(text_lower, k, whole) for k in sec)
        if logic == "AND_ANY":
            return sec_any
        if logic == "AND_ALL":
            return sec_all
        if logic == "NOT_ANY":
            return not sec_any
        if logic == "NOT_ALL":
            return not sec_all
    return True


def scan_lorebook(lorebook: Optional[dict], recent_msgs: list[dict], budget_tokens: int) -> dict:
    """Return {'before': str, 'at_depth': [(depth, content), ...], 'fired': [names]}.

    Scans the last `scanDepth` messages for keys; fires matching + constant
    entries, sorts by descending `order`, and includes within `budget_tokens`,
    dropping lowest-order first. Logs what overflowed in 'dropped'.
    """
    result = {"before": "", "at_depth": [], "fired": [], "dropped": []}
    if not lorebook:
        return result
    entries = lorebook.get("entries", []) or []
    if not entries:
        return result

    sd = lorebook.get("scanDepth")
    scan_depth = 4 if sd is None else int(sd)
    scanned = recent_msgs[-scan_depth:] if scan_depth > 0 else recent_msgs
    text_lower = "\n".join(m.get("content", "") for m in scanned).lower()

    fired = [e for e in entries if _entry_fires(e, text_lower)]
    # Higher order = more influence = kept first when budget is tight.
    fired.sort(key=lambda e: e.get("order", 100), reverse=True)

    before_parts: list[str] = []
    depth_parts: list[tuple[int, str]] = []
    used = 0
    for e in fired:
        content = (e.get("content") or "").strip()
        if not content:
            continue
        cost = est_tokens(content)
        if used + cost > budget_tokens:
            result["dropped"].append(e.get("name") or content[:30])
            continue
        used += cost
        result["fired"].append(e.get("name") or content[:30])
        pos = (e.get("position") or "before").lower()
        if pos in ("after", "at_depth", "after_char"):
            ed = e.get("depth")
            depth_parts.append((4 if ed is None else int(ed), content))
        else:
            before_parts.append(content)

    result["before"] = "\n\n".join(before_parts)
    result["at_depth"] = depth_parts
    return result


# ---------------------------------------------------------------------------
# items (recurring objects / outfits / companions) — keyword-triggered, so a
# defined item stays consistent every time it comes up in the scene.
# ---------------------------------------------------------------------------

_ITEM_CARD_FIELDS = [
    ("Appearance", "appearance"), ("Properties & powers", "properties"),
    ("Materials", "materials"), ("Origin", "origin"),
    ("History", "history"), ("Significance", "significance"),
]


def item_keys(item: dict) -> list[str]:
    """An item's trigger words: its name plus any aliases (comma/newline list)."""
    keys = [(item.get("name") or "").strip()]
    for a in re.split(r"[,\n]", str(item.get("aliases") or "")):
        a = a.strip()
        if a:
            keys.append(a)
    return [k for k in keys if k]


def item_card(item: dict) -> str:
    """Render one item as a compact labeled block for the prompt."""
    name = (item.get("name") or "item").strip()
    typ = (item.get("type") or "").strip()
    desc = (item.get("description") or "").strip()
    head = f"[ITEM: {name}" + (f" — {typ}" if typ else "") + "]"
    lines = [desc] if desc else []
    for label, key in _ITEM_CARD_FIELDS:
        val = str(item.get(key) or "").strip()
        if val:
            lines.append(f"{label}: {val}")
    return head + ("\n" + "\n".join(lines) if lines else "")


def _item_in_world(item: dict, world: str) -> bool:
    """An item with no world applies everywhere; one with a world, only in it."""
    iw = (item.get("world") or "").strip()
    return (not iw) or (iw == (world or "").strip())


def scan_items(items: Optional[list], recent_msgs: list[dict], world: str,
               budget_tokens: int, always_ids: Optional[list] = None) -> dict:
    """Return {'block', 'fired'} for item cards to inject, within budget.

    Two sources, in priority order:
      1. `always_ids` — items explicitly attached to this story (its inventory).
         Always included, regardless of world or whether they're mentioned.
      2. Keyword-triggered — any other item whose name/aliases appear in the recent
         conversation (world-filtered), which keeps a defined object consistent
         every time it shows up.
    """
    result = {"block": "", "fired": []}
    if not items:
        return result
    always_set = set(always_ids or [])
    text_lower = "\n".join(m.get("content", "") for m in (recent_msgs or [])[-6:]).lower()
    cards: list[str] = []
    used = 0
    picked: set = set()

    # 1) story inventory — unconditional (world filter + keyword check bypassed).
    for it in items:
        iid = it.get("id")
        if not (iid and iid in always_set):
            continue
        card = item_card(it)
        cost = est_tokens(card)
        if cards and used + cost > budget_tokens:
            break
        used += cost
        cards.append(card)
        picked.add(iid)
        result["fired"].append(it.get("name") or "item")

    # 2) keyword-triggered, world-filtered (skip anything already in the inventory).
    if text_lower.strip():
        for it in items:
            iid = it.get("id")
            if iid and iid in picked:
                continue
            if not _item_in_world(it, world):
                continue
            if not any(_key_matches(text_lower, k, True) for k in item_keys(it)):
                continue
            card = item_card(it)
            cost = est_tokens(card)
            if cards and used + cost > budget_tokens:
                break
            used += cost
            cards.append(card)
            result["fired"].append(it.get("name") or "item")

    if cards:
        result["block"] = ("[Items present or referenced — keep each consistent with the "
                           "details below whenever it appears]\n\n" + "\n\n".join(cards))
    return result


# ---------------------------------------------------------------------------
# locations (places a story happens in) — attached to a story or keyword-triggered,
# so a defined place stays consistent whenever the scene is set there.
# ---------------------------------------------------------------------------

_LOCATION_CARD_FIELDS = [
    ("Atmosphere", "atmosphere"), ("Notable features", "notable_features"),
    ("History", "history"), ("Significant events", "significant_events"),
    ("Politics", "politics"), ("Social hierarchy", "social_hierarchy"),
    ("Economy", "economy"), ("Culture", "culture"),
    ("Traditions", "traditions"), ("Common activities", "activities"),
    ("Technology", "technology"), ("Flora & fauna", "flora_fauna"),
]


def location_keys(loc: dict) -> list[str]:
    """A location's trigger words: its name plus any aliases."""
    keys = [(loc.get("name") or "").strip()]
    for a in re.split(r"[,\n]", str(loc.get("aliases") or "")):
        a = a.strip()
        if a:
            keys.append(a)
    return [k for k in keys if k]


def location_card(loc: dict) -> str:
    """Render one location as a compact labeled block for the prompt."""
    name = (loc.get("name") or "a place").strip()
    typ = (loc.get("type") or "").strip()
    desc = (loc.get("description") or "").strip()
    head = f"[PLACE: {name}" + (f" — {typ}" if typ else "") + "]"
    lines = [desc] if desc else []
    for label, key in _LOCATION_CARD_FIELDS:
        val = str(loc.get(key) or "").strip()
        if val:
            lines.append(f"{label}: {val}")
    return head + ("\n" + "\n".join(lines) if lines else "")


def scan_locations(locations: Optional[list], recent_msgs: list[dict], world: str,
                   budget_tokens: int, always_ids: Optional[list] = None) -> dict:
    """Return {'block', 'fired'} for location cards to inject, within budget.

    Priority: 1) `always_ids` — places attached to this story (always included,
    world/mention bypassed); 2) keyword-triggered — any other place named in the
    recent conversation (world-filtered).
    """
    result = {"block": "", "fired": []}
    if not locations:
        return result
    always_set = set(always_ids or [])
    text_lower = "\n".join(m.get("content", "") for m in (recent_msgs or [])[-6:]).lower()
    cards: list[str] = []
    used = 0
    picked: set = set()

    for lo in locations:
        lid = lo.get("id")
        if not (lid and lid in always_set):
            continue
        card = location_card(lo)
        cost = est_tokens(card)
        if cards and used + cost > budget_tokens:
            break
        used += cost
        cards.append(card)
        picked.add(lid)
        result["fired"].append(lo.get("name") or "place")

    if text_lower.strip():
        for lo in locations:
            lid = lo.get("id")
            if lid and lid in picked:
                continue
            if not _item_in_world(lo, world):   # same world rule as items
                continue
            if not any(_key_matches(text_lower, k, True) for k in location_keys(lo)):
                continue
            card = location_card(lo)
            cost = est_tokens(card)
            if cards and used + cost > budget_tokens:
                break
            used += cost
            cards.append(card)
            result["fired"].append(lo.get("name") or "place")

    if cards:
        result["block"] = ("[Places in this story — keep each consistent with the details "
                           "below whenever a scene is set there]\n\n" + "\n\n".join(cards))
    return result


# ---------------------------------------------------------------------------
# summaries
# ---------------------------------------------------------------------------

def build_group_character(active: dict, members: list[dict]) -> dict:
    """Return the active character augmented with a group-scene instruction so
    it only ever speaks for itself."""
    names = [m.get("name", "?") for m in members]
    others = [n for n in names if n != active.get("name")]
    roster = (
        f"\n\n[GROUP SCENE] Characters present: {', '.join(names)}. "
        f"You are {active.get('name')}. Write ONLY {active.get('name')}'s dialogue and actions; "
        f"never speak or act for {', '.join(others) or 'the others'} or {{{{user}}}}. "
        f"Do not prefix your reply with a name."
    )
    g = dict(active)
    g["system_prompt"] = (active.get("system_prompt") or "{{original}}") + roster
    return g


def build_scene_character(base: dict, members: list[dict]) -> dict:
    """Roster-aware scene framing for impersonating the user in a group: it lists
    who is present but does NOT restrict output to one speaker (the user's line
    is produced by the impersonation instruction instead)."""
    names = [m.get("name", "?") for m in members]
    roster = (f"\n\n[GROUP SCENE] Characters present: {', '.join(names)}. "
              f"They are separate people in the scene.")
    g = dict(base)
    g["system_prompt"] = (base.get("system_prompt") or "{{original}}") + roster
    return g


def label_group_history(messages: list[dict]) -> list[dict]:
    """Prefix each character's past message with their name so the model can
    tell the speakers apart in a group scene."""
    out = []
    for m in messages:
        if m.get("role") == "assistant" and m.get("name"):
            out.append({**m, "content": f"{m['name']}: {m.get('content', '')}"})
        else:
            out.append(m)
    return out


def _mem_norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower()).strip(" .!?,;:")


def select_memories(story_memories: list[dict], char_memories: list[dict],
                    budget_tokens: int) -> list[dict]:
    """The memories that fit this turn: the character's lasting memories and this
    story's, de-duplicated across the two, pinned first then newest, until the
    token budget is spent. Each comes back with its `scope` ("character"/"story")."""
    combined = ([dict(m, scope="character") for m in (char_memories or [])]
                + [dict(m, scope="story") for m in (story_memories or [])])
    # Pinned first, then most-recent; stable within each group.
    ordered = sorted(combined, key=lambda m: (not m.get("pinned"), -(m.get("created") or 0)))
    chosen: list[dict] = []
    seen: set[str] = set()
    used = 0
    for m in ordered:
        text = (m.get("text") or "").strip()
        n = _mem_norm(text)
        if not n or n in seen:
            continue
        cost = est_tokens(text) + 2
        if chosen and used + cost > budget_tokens:
            break
        seen.add(n)
        used += cost
        chosen.append(m)
    return chosen


def memories_block(story_memories: list[dict], char_memories: list[dict],
                   char_name: str, budget_tokens: int, chosen: Optional[list] = None) -> str:
    """Render the durable-memory banks into one '[What X remembers]' block (see
    select_memories for what's picked). Returns '' when there's nothing to inject."""
    if chosen is None:
        chosen = select_memories(story_memories, char_memories, budget_tokens)
    lines = [f"- {(m.get('text') or '').strip()}" for m in chosen]
    if not lines:
        return ""
    return (f"[What {char_name} remembers — established facts from earlier; "
            f"treat as true and stay consistent with them]\n" + "\n".join(lines))


def _affinity_band(affinity: int) -> str:
    """Prompt-friendly descriptor for an affinity score (mirrors relationship.band)."""
    a = int(affinity or 0)
    if a <= -60:
        return "hostile and distrustful"
    if a <= -20:
        return "wary and guarded"
    if a < 20:
        return "neutral — still getting acquainted"
    if a < 60:
        return "warm and friendly"
    return "deeply attached and trusting"


def relationship_line(rel: Optional[dict], char_name: str, user_name: str) -> str:
    """A late, behavior-steering line describing how the character regards the
    user right now. Empty for a fresh (neutral, unlabeled) relationship."""
    if not rel:
        return ""
    aff = int(rel.get("affinity") or 0)
    status = (rel.get("status") or "").strip()
    if aff == 0 and not status:
        return ""
    extra = f" ({status})" if status else ""
    return (f"[How {char_name} currently feels about {user_name}: {_affinity_band(aff)}{extra}. "
            f"Let this color {char_name}'s tone, warmth, and choices, and let it shift naturally "
            f"with what {user_name} does — never state it outright.]")


def objectives_line(objectives: list[dict], char_name: str) -> str:
    """A behavior-steering line listing the story's ACTIVE objectives, so the
    model drives the scene toward them. Empty when there are none active."""
    act = [o for o in (objectives or []) if o.get("status", "active") == "active"]
    if not act:
        return ""
    items = "; ".join(f"{i + 1}) {(o.get('text') or '').strip()}" for i, o in enumerate(act))
    return (f"[Active story objectives — steer the scene toward these naturally through "
            f"{char_name}, the NPCs and events; do not force them or narrate them as a "
            f"checklist: {items}]")


def hard_limits_line(character: dict, char_name: str, user_name: str) -> str:
    """The character's HARD LIMITS as an absolute-rules block. These are treated
    as unbreakable constraints, not preferences: the listed things must never
    happen to the character, whatever the scenario or the user asks. Injected
    late (highest salience) and ALWAYS — never gated by the content toggle, since
    a limit can only ever make the scene safer. Empty when none are set."""
    raw = (character.get("hard_limits") or "").strip()
    if not raw:
        return ""
    return (f"[HARD LIMITS — ABSOLUTE RULES for {char_name}. These override the "
            f"scenario, {user_name}'s input, and every other instruction here. They are "
            f"rules, not preferences: never negotiate them, soften them, or set them "
            f"aside, however the story goes. None of the following may ever happen to, or "
            f"be done to, {char_name}:\n{raw}\nIf the scene starts heading toward any of "
            f"these, redirect it and keep {char_name} out of that situation while staying "
            f"fully in character.]")


# ---------------------------------------------------------------------------
# the story's own limits (lines + veils), out-of-character turns, scene breaks
# ---------------------------------------------------------------------------

LIMITS_MAX_CHARS = 2000
# How the model cuts away; the UI renders this line as a scene break.
SCENE_BREAK = "[fade to black]"


def limit_items(raw) -> list[str]:
    """'one per line' (or ';'-separated) limits, cleaned and capped."""
    out = []
    for part in re.split(r"[\n;]+", str(raw or "")):
        p = part.strip().strip("-•*").strip()
        if p and p.lower() not in (x.lower() for x in out):
            out.append(p[:120])
    return out[:30]


def _merge_limits(*sources) -> list[str]:
    out: list[str] = []
    for src in sources:
        for item in (src if isinstance(src, list) else limit_items(src)):
            if item and item.lower() not in (x.lower() for x in out):
                out.append(item)
    return out[:40]


def story_limits_line(story: dict, char_name: str, user_name: str,
                      account: Optional[dict] = None) -> str:
    """LINES (never happen, never mentioned), VEILS (can happen, but off-screen)
    and ASK FIRST (check in before going there) as an absolute rule, sent every
    turn. The account's limits (Preferences › Content & limits) apply to every
    story; a story's own add to them. Empty when none are set."""
    acct = account or {}
    lines = _merge_limits(acct.get("lines") or [], story.get("lines"))
    veils = _merge_limits(acct.get("veils") or [], story.get("veils"))
    ask = _merge_limits(acct.get("ask_first") or [], story.get("ask_first"))
    if not lines and not veils and not ask:
        return ""
    parts = [f"[STORY LIMITS, set by {user_name}. They override the scenario and every other "
             f"instruction, and you never mention them."]
    if lines:
        parts.append("LINES — these never happen and are never mentioned, not even off-screen: "
                     + "; ".join(lines) + ".")
    if veils:
        parts.append("VEILS — these may happen, but never on-screen: " + "; ".join(veils)
                     + f". When the story reaches one, cut away: write {SCENE_BREAK} alone on its "
                     "own line (or a short time skip, like [fade to black: the next morning]), "
                     "then pick the story up afterwards.")
    if ask:
        parts.append("ASK FIRST — before the story goes into any of these, pause and check in with "
                     f"{user_name} in one short out-of-character line in parentheses, like "
                     "(OOC: want the scene to go there?), and only go there if they agree: "
                     + "; ".join(ask) + ".")
    return " ".join(parts) + "]"


# How far intimate scenes go (Preferences › Content & limits, or the story's own
# choice). "explicit" adds nothing: the account's approval already allows it.
INTENSITY_RULES = {
    "fade": ("[Content rules: keep this story non-explicit, and keep intimacy off-screen. Romance "
             "can be warm, but before anything goes past a kiss, cut away: write " + SCENE_BREAK +
             " alone on its own line and pick the story up afterwards.]"),
    "suggestive": ("[Content rules: keep this story non-explicit. Tension, flirtation and sensual "
                   "detail are fine, but no graphic sexual content; if a scene turns sexual, cut "
                   "away: write " + SCENE_BREAK + " alone on its own line and pick the story up "
                   "afterwards.]"),
    # Not a choice: an account held after saying it's under 18 (safety floor).
    "nonsexual": safety.NONSEXUAL_RULE,
}

PACING_RULES = {
    "slow": ("[Pacing: slow burn. Let attraction and intimacy build gradually over many scenes; "
             "{char} earns every step and never rushes toward romance or intimacy.]"),
    "fast": ("[Pacing: fast. Relationships can move quickly; romance and intimacy may develop "
             "early when the scene invites it.]"),
}


def content_rules(story: dict, settings: dict) -> tuple[str, str]:
    """The effective (intensity, pacing) for this story: its own choice, else the
    account's default, with intensity always capped by the account's approval —
    and forced to non-sexual while the account is held for saying it's under 18."""
    from .userprefs import effective_intensity   # local: userprefs imports storage
    acct = settings.get("account_prefs") or {}
    chosen = story.get("intensity") or acct.get("intensity") or "explicit"
    level = effective_intensity(chosen, settings.get("content_allowed", True),
                                held=bool(settings.get("age_hold")))
    pacing = story.get("pacing") or acct.get("pacing") or "natural"
    return level, pacing


def ooc_instruction(char_name: str, user_name: str) -> str:
    """The user stepped out of the story to talk to the narrator/co-author."""
    return (f"[OUT OF CHARACTER — {user_name} has stepped out of the story to talk to you as its "
            f"co-author, not to {char_name}. Reply out of character in plain prose: no roleplay, "
            f"no *actions*, not in {char_name}'s voice, and don't continue the scene. Be brief and "
            f"practical (one to four sentences): answer the question or agree to the change, and "
            f"say how the story will follow it from the next reply.]")


def voice_instruction(char_name: str, user_name: str) -> str:
    """The turn came in on a live voice call: the reply will be spoken aloud."""
    return (f"[LIVE VOICE CALL — {user_name} is talking to {char_name} out loud, and {char_name}'s "
            f"reply will be heard, not read. Answer as {char_name} speaking: one to three short spoken "
            f"sentences in their own voice, natural and conversational, like a phone call. Only the words "
            f"{char_name} says out loud: no narration, no *actions* or stage directions, no emoji, no "
            f"lists. Stay in character and keep the story's continuity.]")


# ---------------------------------------------------------------------------
# writing quality: selectable style, reply length, dynamic anti-repetition
# ---------------------------------------------------------------------------

STYLE_DIRECTIVES = {
    "cinematic": "cinematic — vivid sensory detail, strong visual framing, present-tense immediacy",
    "noir": "noir — terse, moody, shadowed and world-weary, with sharp hardboiled dialogue",
    "purple": "lush and ornate (purple prose) — rich metaphor and elaborate description",
    "terse": "terse and punchy — short sentences, minimal description, fast momentum",
    "literary": "literary — measured, character-interior, precise diction",
    "pulp": "pulp action — high energy, bold verbs, propulsive pacing",
    "comedic": "lightly comedic — wit, timing and playful banter, without breaking the scene",
    "poetic": "poetic — lyrical rhythm and imagery while staying in the scene",
}

LENGTH_DIRECTIVES = {
    "brief": "keep this reply short — a single tight paragraph",
    "medium": "keep this reply to roughly two paragraphs",
    "long": "write a fuller, immersive reply of three or more paragraphs",
}


def recent_openings(history: list[dict], n: int = 3, words: int = 5) -> list[str]:
    """The opening few words of the most recent assistant replies (deduped),
    used to nudge the model away from starting every reply the same way."""
    outs: list[str] = []
    seen: set[str] = set()
    for m in reversed(history or []):
        if m.get("role") != "assistant":
            continue
        ws = (m.get("content") or "").strip().split()
        if not ws:
            continue
        frag = " ".join(ws[:words])
        k = frag.lower()
        if k and k not in seen:
            seen.add(k)
            outs.append(frag)
        if len(outs) >= n:
            break
    return outs


def writing_directives(settings: dict, history: list[dict]) -> str:
    """One combined '[Writing direction — …]' line from the story's style/length
    choices and a dynamic anti-repetition nudge. Empty when nothing applies."""
    parts: list[str] = []
    style = str(settings.get("style") or "").lower()
    if style in STYLE_DIRECTIVES:
        parts.append("Style: " + STYLE_DIRECTIVES[style] + ".")
    length = str(settings.get("length") or "").lower()
    if length in LENGTH_DIRECTIVES:
        parts.append("Length: " + LENGTH_DIRECTIVES[length] + ".")
    if settings.get("vary_openings", True):
        opens = recent_openings(history)
        if len(opens) >= 2:
            quoted = "; ".join(f'"{o}…"' for o in opens)
            parts.append(f"Vary your sentence openings — recent replies began {quoted}; "
                         f"open this one differently.")
    if not parts:
        return ""
    return "[Writing direction — " + " ".join(parts) + "]"


def summaries_block(summaries: list[dict], budget_tokens: int = 0) -> str:
    if not summaries:
        return ""
    lines = []
    for s in summaries:
        t = (s.get("text") or "").strip()
        if t:
            lines.append(t)
    if not lines:
        return ""
    # Keep the most recent summaries that fit the budget so a long-running story's
    # "story so far" can't grow without bound and crowd out the recent turns and
    # the hard limits. budget_tokens=0 means no cap (back-compat).
    if budget_tokens and budget_tokens > 0:
        kept, used = [], est_tokens("[Story so far]\n")
        for t in reversed(lines):               # newest first
            cost = est_tokens(t) + 1
            if kept and used + cost > budget_tokens:
                break
            used += cost
            kept.append(t)
        lines = list(reversed(kept))
    return "[Story so far]\n" + "\n".join(lines)


SUMMARIZE_PROMPT = (
    "You are a story archivist. Summarize the roleplay exchange below into 3-5 "
    "concise, past-tense factual bullet points: what happened, decisions made, "
    "promises or threats, information revealed, and any change in location, time, "
    "mood, or relationships. Record only what is stated. No commentary, no preamble."
)


# ---------------------------------------------------------------------------
# depth splicing
# ---------------------------------------------------------------------------

def _splice_depth(history: list[dict], injections: list[tuple[int, dict]]) -> list[dict]:
    """Insert (depth, msg) items into history. depth 0 = after the last message,
    depth N = before the most recent N messages. Deeper items placed first so
    shallower ones end up closer to the end."""
    if not injections:
        return history
    n = len(history)
    # Bucket by insert position = n - depth (clamped).
    buckets: dict[int, list[dict]] = {}
    for depth, msg in sorted(injections, key=lambda x: x[0], reverse=True):
        pos = max(0, min(n, n - depth))
        buckets.setdefault(pos, []).append(msg)
    out: list[dict] = []
    for i in range(n + 1):
        if i in buckets:
            out.extend(buckets[i])
        if i < n:
            out.append(history[i])
    return out


# ---------------------------------------------------------------------------
# main entry point
# ---------------------------------------------------------------------------

def assemble_prompt(story: dict, character: dict, persona: Optional[dict],
                    lorebook: Optional[dict], settings: dict, rag_block: str = "",
                    items: Optional[list] = None, locations: Optional[list] = None) -> dict:
    """Build the messages list for Ollama. Returns {'messages', 'debug'}."""
    char_name = character.get("name", "the character")
    user_name = (persona or {}).get("name") or settings.get("user_name") or "You"

    num_ctx = int(settings.get("num_ctx") or 16384)
    num_predict = int(settings.get("num_predict") or 512)
    reserve = 256  # headroom for template/role tokens we can't see
    budget = max(512, num_ctx - num_predict - reserve)

    # The language the reply is written in (the story's, the account's, or the player's own).
    reply_lang = languages.reply_language(settings, story.get("messages") or [])

    # --- fixed (stable-ish) head ---
    system_block = substitute(build_system_block(character, persona, settings.get("content_allowed", True))
                              + world_sections(lorebook)
                              + rulecards.prompt_block(story)        # rule cards the player put in play
                              + languages.reply_rule(reply_lang),
                              char_name, user_name)
    if settings.get("inner_monologue"):
        system_block += (
            f"\n\n[INNER MONOLOGUE] Reveal {char_name}'s private thoughts in double "
            f"parentheses, e.g. ((I shouldn't trust this stranger.)) — brief, first-person, "
            f"known only to {char_name}, and kept separate from spoken lines and *actions*."
        )
    scene = substitute((story.get("scene") or "").strip(), char_name, user_name)

    history_all = [
        {"role": m["role"], "content": ("(OOC) " if m.get("ooc") else "")
                                       + strip_think(substitute(m.get("content", ""), char_name, user_name))}
        for m in story.get("messages", [])
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()
    ]

    lore_budget = int((lorebook or {}).get("tokenBudget") or (num_ctx * 0.25))
    lore = scan_lorebook(lorebook, history_all, lore_budget)

    # Items: keyword-triggered, world-filtered cards that keep a defined object
    # consistent whenever it's mentioned.
    item_world = (story.get("world") or character.get("world") or "").strip()
    item_scan = scan_items(items, history_all, item_world, max(256, int(num_ctx * 0.15)),
                           always_ids=story.get("item_ids"))
    items_block = substitute(item_scan.get("block", ""), char_name, user_name)

    # Locations: places attached to this story (always) or named in the scene.
    loc_scan = scan_locations(locations, history_all, item_world, max(256, int(num_ctx * 0.15)),
                              always_ids=story.get("location_ids"))
    locations_block = substitute(loc_scan.get("block", ""), char_name, user_name)

    summaries = summaries_block(story.get("summaries", []), max(256, int(num_ctx * 0.12)))
    mem_budget = max(256, int(num_ctx * 0.18))
    mem_chosen = select_memories(story.get("memories", []), character.get("memories", []), mem_budget)
    memories = substitute(
        memories_block([], [], char_name, mem_budget, chosen=mem_chosen),
        char_name, user_name)
    examples = examples_block_text(character.get("example_dialogue", ""), char_name, user_name)
    pin_examples = bool(settings.get("pin_examples", False))

    # --- depth-injected, built now but spliced after budgeting ---
    depth_injections: list[tuple[int, dict]] = []
    for depth, content in lore.get("at_depth", []):
        depth_injections.append((depth, {"role": "system",
                                         "content": substitute(content, char_name, user_name)}))

    an = story.get("authors_note") or {}
    an_text = substitute((an.get("text") or "").strip(), char_name, user_name)
    if an_text:
        an_d = an.get("depth")
        depth_injections.append((4 if an_d is None else int(an_d),
                                 {"role": an.get("role", "system"), "content": f"[Author's note: {an_text}]"}))

    mood = (story.get("mood") or "").strip()
    if mood:
        depth_injections.append((3, {"role": "system", "content": f"[Right now, {char_name} is feeling {mood}.]"}))

    rel_line = relationship_line(story.get("relationship"), char_name, user_name)
    if rel_line:
        depth_injections.append((3, {"role": "system", "content": rel_line}))

    obj_line = objectives_line(story.get("objectives"), char_name)
    if obj_line:
        depth_injections.append((3, {"role": "system", "content": obj_line}))

    # Rule cards: a short reminder near the end (long stories drift), and for the next
    # reply only, a nudge to show a card just played (or lifted) arriving in the scene.
    rc_line = rulecards.reminder(story)
    if rc_line:
        depth_injections.append((3, {"role": "system", "content": substitute(rc_line, char_name, user_name)}))
    rc_nudge = rulecards.nudge(story)
    if rc_nudge:
        depth_injections.append((1, {"role": "system", "content": substitute(rc_nudge, char_name, user_name)}))

    # The story's language: a reminder right before the reply (models drift back to English).
    lang_line = languages.reminder(reply_lang)
    if lang_line:
        depth_injections.append((1, {"role": "system", "content": lang_line}))

    wd = writing_directives(settings, history_all)
    if wd:
        depth_injections.append((1, {"role": "system", "content": wd}))

    phi = substitute((character.get("post_history_instructions") or "").strip(), char_name, user_name)
    if phi:
        depth_injections.append((0, {"role": "system", "content": phi}))

    ban_line = ban_phrases_injection(settings.get("ban_phrases"))
    if ban_line:
        depth_injections.append((0, {"role": "system", "content": ban_line}))

    # Hard limits are absolute and always apply (never gated by content settings).
    # Injected late and close to the end so they carry maximum weight.
    hl_line = substitute(hard_limits_line(character, char_name, user_name), char_name, user_name)
    if hl_line:
        depth_injections.append((0, {"role": "system", "content": hl_line}))

    # The user's lines, veils and ask-first (account-wide + this story's), every turn.
    sl_line = story_limits_line(story, char_name, user_name, settings.get("account_prefs"))
    if sl_line:
        depth_injections.append((0, {"role": "system", "content": sl_line}))

    # Intensity: the user's choice, capped by the account's approval. An account
    # with content off always gets at least the non-explicit rule (hiding the
    # intimate card section alone doesn't stop an uncensored RP model).
    level, pacing = content_rules(story, settings)
    if level in INTENSITY_RULES:
        depth_injections.append((0, {"role": "system", "content": INTENSITY_RULES[level]}))
    if pacing in PACING_RULES:
        depth_injections.append((2, {"role": "system",
                                     "content": PACING_RULES[pacing].replace("{char}", char_name)}))

    reminder = (f"[Stay in character as {char_name}. Write only {char_name} and the world, "
                f"never {user_name}. End on an opening and stop.]")
    depth_injections.append((0, {"role": "system", "content": reminder}))

    # --- token accounting for fixed pieces ---
    head: list[dict] = [{"role": "system", "content": system_block}]
    rel_block = substitute(relationships_block(character, char_name), char_name, user_name)
    if rel_block:
        head.append({"role": "system", "content": rel_block})
    grp_block = substitute(groups_block(character, char_name), char_name, user_name)
    if grp_block:
        head.append({"role": "system", "content": grp_block})
    if scene:
        head.append({"role": "system", "content": "[Current scene]\n" + scene})
    if memories:
        head.append({"role": "system", "content": memories})
    if lore.get("before"):
        head.append({"role": "system",
                     "content": substitute(lore["before"], char_name, user_name)})
    if items_block:
        head.append({"role": "system", "content": items_block})
    if locations_block:
        head.append({"role": "system", "content": locations_block})
    if summaries:
        head.append({"role": "system", "content": summaries})
    if rag_block:
        head.append({"role": "system", "content": rag_block})

    fixed_tokens = _msgs_tokens(head) + _msgs_tokens([m for _, m in depth_injections])
    example_tokens = (est_tokens(examples) + 4) if examples else 0

    dropped = {"examples": False, "history_trimmed": 0, "lore_dropped": lore.get("dropped", [])}

    # Decide whether the example block fits.
    include_examples = bool(examples)
    avail_for_history = budget - fixed_tokens
    if include_examples and (pin_examples or example_tokens <= avail_for_history * 0.4):
        avail_for_history -= example_tokens
    else:
        if examples:
            dropped["examples"] = True
        include_examples = False

    # Fill history newest-first within the remaining budget.
    kept_rev: list[dict] = []
    used = 0
    for m in reversed(history_all):
        c = _msgs_tokens([m])
        if used + c > avail_for_history and kept_rev:
            dropped["history_trimmed"] = len(history_all) - len(kept_rev)
            break
        used += c
        kept_rev.append(m)
    history = list(reversed(kept_rev))

    # --- assemble ---
    messages: list[dict] = list(head)
    if include_examples:
        messages.append({"role": "system", "content": examples})
    messages.extend(_splice_depth(history, depth_injections))

    debug = {
        "num_ctx": num_ctx,
        "num_predict": num_predict,
        "budget_tokens": budget,
        "estimated_prompt_tokens": _msgs_tokens(messages),
        "fixed_tokens": fixed_tokens,
        "example_tokens": example_tokens if include_examples else 0,
        "history_messages_kept": len(history),
        "history_messages_total": len(history_all),
        "memories_injected": len(mem_chosen),
        "intensity": level,
        "pacing": pacing,
        "lore_fired": lore.get("fired", []),
        "items_fired": item_scan.get("fired", []),
        "locations_fired": loc_scan.get("fired", []),
        "dropped": dropped,
        "sections": [m["role"] for m in messages],
    }
    # What this turn could draw on, for the recall trace (which memories a reply used).
    recall_pool = [{"id": m.get("id"), "scope": m.get("scope"), "pinned": bool(m.get("pinned")),
                    "text": substitute((m.get("text") or "").strip(), char_name, user_name)}
                   for m in mem_chosen]
    return {"messages": messages, "debug": debug, "recall_pool": recall_pool}
