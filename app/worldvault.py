"""Export a *world* into an Obsidian vault as a Galaxy-ready "solar system".

Chapter export (``app/chapters.py``) writes one flat note per session. This
writes a whole **world**: a namespaced ``Worlds/<name>/`` folder containing

    Worlds/<World>/
      _World.md        ← the "star": hub note that links to everything below
      Characters/*.md  ← the "planets": one note per character (with GM sections)
      Lore/*.md        ← lore entries (from the stories' lorebooks)
      Chapters/*.md    ← the session transcripts (reuses chapters.chapter_markdown)

Every note carries consistent frontmatter and ``[[wikilinks]]`` back to the hub,
so an Obsidian galaxy/graph plugin clusters each world into its own solar system,
and a top-level ``_Galaxy.md`` links every world's star together. The links from
the hub are path-qualified, so two worlds can share a character name without the
graph crossing its wires.

It writes into the same vault the read side (``app/vault.py``) indexes, so the
loop closes: play you export becomes world-memory you read back. Nothing here
touches the network or a model — it's pure file generation.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import chapters, storage

WORLDS_DIR = "Worlds"
HUB_NOTE = "_World"          # basename (no .md) of a world's hub note
GALAXY_NOTE = "_Galaxy.md"   # vault-root index of all worlds

# Character fields worth carrying into the vault, in render order.
_CHAR_SECTIONS = [
    ("description", "Description"), ("personality", "Personality"),
    ("scenario", "Scenario"), ("setting", "Setting"), ("rules", "Rules"),
    ("npcs", "Other characters & NPCs"), ("about_user", "About the player"),
    ("intimate", "Intimate profile"), ("extra_notes", "Notes"),
]


def safe_name(name: str, maxlen: int = 60) -> str:
    """Filesystem- and Obsidian-safe note/folder name."""
    return chapters.safe_name(name, maxlen)


def _yaml(s: str) -> str:
    return (s or "").replace("\n", " ").replace('"', "'").strip()


def _resolve(text: str, char: str) -> str:
    """Make a card field readable in the vault: expand the common macros."""
    if not text:
        return ""
    return (text.replace("{{char}}", char).replace("{{user}}", "the player")
                .replace("{char}", char).replace("{user}", "the player"))


def _wl(path: str, display: str) -> str:
    """A vault-root-relative wikilink, e.g. [[Worlds/W/Characters/Rowan|Rowan]]."""
    return f"[[{path}|{display}]]"


# ---- note builders ----------------------------------------------------------

def character_markdown(character: dict, world: str) -> str:
    name = character.get("name") or "Character"
    tags = ["lantern", "character"] + [str(t) for t in (character.get("tags") or [])]
    fm = ["---", f'title: "{_yaml(name)}"', f'world: "{_yaml(world)}"',
          "type: character",
          "tags: [" + ", ".join(f'"{_yaml(t)}"' for t in tags) + "]", "---", ""]
    body = [f"# {name}", "",
            f"> Part of [[{WORLDS_DIR}/{safe_name(world)}/{HUB_NOTE}|{_yaml(world)}]]", ""]
    for key, heading in _CHAR_SECTIONS:
        val = _resolve((character.get(key) or "").strip(), name)
        if val:
            body += [f"## {heading}", "", val, ""]
    return "\n".join(fm + body)


def lore_markdown(title: str, content: str, keys: list, world: str) -> str:
    tags = ["lantern", "lore"]
    fm = ["---", f'title: "{_yaml(title)}"', f'world: "{_yaml(world)}"', "type: lore"]
    if keys:
        fm.append("aliases: [" + ", ".join(f'"{_yaml(str(k))}"' for k in keys) + "]")
    fm += ["tags: [" + ", ".join(tags) + "]", "---", ""]
    body = [f"# {title}", "",
            f"> Part of [[{WORLDS_DIR}/{safe_name(world)}/{HUB_NOTE}|{_yaml(world)}]]", "",
            (content or "").strip(), ""]
    return "\n".join(fm + body)


def _dedupe_bases(names: list) -> list:
    """(note-base, display) per name, with filesystem-unique bases so two names
    that sanitize to the same string (e.g. 'Rowan' and 'Rowan!') don't overwrite
    one another's note. The base is also what the hub links to, so they stay in sync."""
    used, out = set(), []
    for name in names:
        b = safe_name(name)
        cand, n = b, 1
        while cand in used:        # test each candidate against every base already
            n += 1                 # emitted, so a real "Rowan (2)" can't collide with
            cand = f"{b} ({n})"    # one we generated to disambiguate a duplicate "Rowan"
        used.add(cand)
        out.append((cand, name))
    return out


def hub_markdown(world: str, characters: list, lore: list,
                 chapter_bases: list, facts: list, objectives: list) -> str:
    # characters / lore: lists of (note-base, display-name)
    base = f"{WORLDS_DIR}/{safe_name(world)}"
    fm = ["---", f'title: "{_yaml(world)}"', "type: world",
          f"date: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
          "tags: [lantern, world]", "---", ""]
    body = [f"# {world}", "", f"*A world built from roleplay — {len(chapter_bases)} "
            f"chapter(s), {len(characters)} character(s).*", ""]

    if characters:
        body += ["## Characters", ""]
        body += [f"- {_wl(f'{base}/Characters/{cb}', disp)}" for cb, disp in characters] + [""]
    if lore:
        body += ["## Lore", ""]
        body += [f"- {_wl(f'{base}/Lore/{lb}', disp)}" for lb, disp in lore] + [""]
    if facts:
        body += ["## Established facts", ""] + [f"- {f}" for f in facts] + [""]
    if objectives:
        mark = {"done": "- [x]", "failed": "- [-]", "active": "- [ ]"}
        body += ["## Objectives", ""]
        body += [f"{mark.get(o.get('status'), '- [ ]')} {(o.get('text') or '').strip()}"
                 for o in objectives if (o.get('text') or '').strip()] + [""]
    if chapter_bases:
        body += ["## Chapters", ""]
        body += [f"- {_wl(f'{base}/Chapters/{b}', b)}" for b in chapter_bases] + [""]
    return "\n".join(fm + body)


# ---- export -----------------------------------------------------------------

def _gather(story_ids, world=None):
    """Collect (stories, characters, lore_entries) for the export.

    With explicit story_ids, only those. Otherwise, when a `world` name is given,
    scope to stories tagged with that world so each world exports as its own clean
    solar system instead of absorbing every story in scope; if no story carries
    that world tag, fall back to all stories so a legacy/untagged vault still
    exports something."""
    summaries = storage.list_stories()
    if story_ids is not None:
        want = set(story_ids)
        summaries = [s for s in summaries if s.get("id") in want]
    elif world:
        scoped = [s for s in summaries if (s.get("world") or "").strip() == world]
        if scoped:
            summaries = scoped
    stories = [storage.get_story(s.get("id")) for s in summaries]
    stories = [s for s in stories if s and not s.get("off_record")]   # off the record stays out

    char_ids, characters = [], []
    for s in stories:
        for cid in [s.get("character_id")] + list(s.get("member_ids") or []):
            if cid and cid not in char_ids:
                char_ids.append(cid)
    for cid in char_ids:
        c = storage.get_character(cid)
        if c:
            characters.append(c)

    # Lorebooks attach to a story directly OR (more commonly) to its characters —
    # mirror the chat-time resolution so a world attached to the characters still
    # exports its lore, not only story-level lorebooks.
    lore_entries, seen_books = [], set()
    lore_ids = [s.get("lorebook_id") for s in stories]
    lore_ids += [c.get("lorebook_id") for c in characters]
    for lid in lore_ids:
        if not lid or lid in seen_books:
            continue
        seen_books.add(lid)
        book = storage.get_lorebook(lid)
        for i, e in enumerate((book or {}).get("entries", []), 1):
            content = (e.get("content") or "").strip()
            if not content:
                continue
            keys = [str(k) for k in (e.get("keys") or []) if str(k).strip()]
            title = keys[0] if keys else f"Lore {i}"
            lore_entries.append({"title": title, "content": content, "keys": keys})
    return stories, characters, lore_entries


def export_world(vault_dir, world: str, story_ids: Optional[list] = None,
                 namespace: Optional[str] = None) -> dict:
    """Write a whole world into <vault>/Worlds/<world>/. Returns a summary dict.

    story_ids=None exports every story; pass a list to scope the world to some.
    namespace (a tester's username in multi-tenant mode) is prefixed to the world
    name — Worlds/<namespace> - <world>/ — so many testers never collide in the
    one shared vault, and each stays its own solar system in the galaxy.
    """
    # Gather on the plain world name (stories tag themselves with it) BEFORE the
    # namespace is prefixed onto the folder/display name below.
    stories, characters, lore_entries = _gather(story_ids, world=world)
    if namespace:
        world = f"{namespace} - {world}"
    root = Path(vault_dir)
    wdir = root / WORLDS_DIR / safe_name(world)
    for sub in ("Characters", "Lore", "Chapters"):
        (wdir / sub).mkdir(parents=True, exist_ok=True)

    # Deterministic order so the "(2)" disambiguator for same-name characters stays
    # stable across exports (list_stories order changes every turn played, which could
    # otherwise swap the suffix and leave stale duplicate notes behind).
    characters.sort(key=lambda c: ((c.get("name") or "").lower(), c.get("id") or ""))
    char_entries = _dedupe_bases([c.get("name") or "Character" for c in characters])
    base_by_cid = {}
    for c, (cbase, _) in zip(characters, char_entries, strict=True):
        (wdir / "Characters" / f"{cbase}.md").write_text(
            character_markdown(c, world), encoding="utf-8")
        if c.get("id"):
            base_by_cid[c["id"]] = cbase   # so chapter backlinks target the right note

    lore_bases = _dedupe_bases([e["title"] for e in lore_entries])
    for e, (lbase, _) in zip(lore_entries, lore_bases, strict=True):
        (wdir / "Lore" / f"{lbase}.md").write_text(
            lore_markdown(e["title"], e["content"], e["keys"], world), encoding="utf-8")

    chapter_bases, all_facts, all_objs = [], [], []
    seen_facts = set()
    for s in stories:
        msgs = [m for m in s.get("messages", []) if m.get("role") in ("user", "assistant")]
        if not msgs:
            continue
        cid = s.get("character_id")
        character = storage.get_character(cid) if cid else None
        # Filename is stable per story (title + story id) so re-exporting the
        # same story OVERWRITES its note instead of writing a fresh dated copy
        # every time. The story id keeps distinct stories from colliding even
        # when long or shared titles truncate to the same prefix.
        title = (safe_name(s.get("title") or "story")[:40]).rstrip() or "story"
        sid = str(s.get("id") or "")
        base = f"{title} - {sid}" if sid else title
        (wdir / "Chapters" / f"{base}.md").write_text(
            chapters.chapter_markdown(s, character, world=world,
                                      char_link=base_by_cid.get(cid),
                                      world_dir=safe_name(world)), encoding="utf-8")
        chapter_bases.append(base)
        for m in s.get("memories", []):
            f = (m.get("text") or "").strip()
            if f and f.lower() not in seen_facts:
                seen_facts.add(f.lower())
                all_facts.append(f)
        all_objs += [o for o in (s.get("objectives") or []) if (o.get("text") or "").strip()]

    (wdir / f"{HUB_NOTE}.md").write_text(
        hub_markdown(world, char_entries, lore_bases, chapter_bases, all_facts, all_objs),
        encoding="utf-8")

    update_galaxy_index(root)
    return {"world": world, "dir": str(wdir), "characters": len(characters),
            "lore": len(lore_bases), "chapters": len(chapter_bases)}


def update_galaxy_index(vault_dir) -> int:
    """(Re)write <vault>/_Galaxy.md linking every world's star. Returns world count."""
    root = Path(vault_dir)
    worlds_root = root / WORLDS_DIR
    worlds = []
    if worlds_root.exists():
        for d in sorted(p for p in worlds_root.iterdir() if p.is_dir()):
            if (d / f"{HUB_NOTE}.md").exists():
                worlds.append(d.name)
    lines = ["---", "title: Galaxy", "type: galaxy", "tags: [lantern, galaxy]", "---", "",
             "# 🌌 Galaxy", "", f"*{len(worlds)} world(s) in this vault.*", ""]
    for w in worlds:
        lines.append(f"- {_wl(f'{WORLDS_DIR}/{w}/{HUB_NOTE}', w)}")
    lines.append("")
    root.mkdir(parents=True, exist_ok=True)
    (root / GALAXY_NOTE).write_text("\n".join(lines), encoding="utf-8")
    return len(worlds)
