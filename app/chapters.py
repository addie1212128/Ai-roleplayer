"""Chapter export — save a session as an Obsidian-friendly Markdown note.

Turns a story into a self-contained Markdown file with YAML frontmatter and
worldbuilding-ready sections (story-so-far summaries, established facts from the
memory bank, objectives, the current relationship, and the full transcript), so
it drops straight into an Obsidian vault for building a world out of your play.

Two ways to save:
  • manual  — POST /api/stories/{id}/chapter (the 📓 button) writes a timestamped note
  • automatic — a daily "morning" loop exports every story once a day (opt-in)

The output directory defaults to data/chapters/ but can be pointed anywhere
(e.g. straight at a vault folder) via RP_CHAPTERS_DIR.
"""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from . import storage

_OBJ_MARK = {"done": "- [x]", "failed": "- [-]", "active": "- [ ]"}


def safe_name(title: str, maxlen: int = 60) -> str:
    """A filesystem- and Obsidian-safe base filename from a story title."""
    out = re.sub(r"[^\w .,'()-]", "", (title or "").strip())
    out = re.sub(r"\s+", " ", out).strip(" .") or "story"
    return out[:maxlen].strip()


def _yaml_escape(s: str) -> str:
    return (s or "").replace("\n", " ").replace('"', "'").strip()


def chapter_markdown(story: dict, character: Optional[dict] = None, label: str = "",
                     world: Optional[str] = None, char_link: Optional[str] = None,
                     world_dir: Optional[str] = None) -> str:
    """Render a story into an Obsidian chapter note (frontmatter + sections).

    When ``world`` is given, the note joins that world's "solar system": it gains
    a ``world`` frontmatter key and a backlink to the world hub + character, so an
    Obsidian galaxy/graph plugin clusters it with the rest of the world.
    """
    title = story.get("title") or "Untitled"
    char = (character or {}).get("name") or story.get("character_name") or "Character"
    msgs = [m for m in story.get("messages", []) if m.get("role") in ("user", "assistant") and not m.get("ooc")]
    tags = ["roleplay"] + [str(t) for t in (story.get("tags") or [])]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")

    fm = [
        "---",
        f'title: "{_yaml_escape((label + " — " if label else "") + title)}"',
        f'character: "{_yaml_escape(char)}"',
        f"date: {stamp}",
        f"turns: {len(msgs)}",
    ]
    if world:
        fm += [f'world: "{_yaml_escape(world)}"', "type: chapter"]
    fm += [
        "tags: [" + ", ".join(f'"{_yaml_escape(t)}"' for t in tags) + "]",
        "---",
        "",
    ]

    body = [f"# {(label + ' — ' if label else '') + title}", ""]
    if world:
        # Path-qualify the backlinks (Worlds/<folder>/…) so a vault with more than
        # one world never resolves an ambiguous [[_World]]/[[Name]] to the wrong
        # world's hub or character. "Worlds"/"_World"/"Characters" mirror
        # worldvault's layout; world_dir is that export's folder name.
        wd = world_dir or safe_name(world)
        cbase = char_link or char   # the character's note base (e.g. "Echo (2)")
        hub = f"[[Worlds/{wd}/_World|{_yaml_escape(world)}]]"
        link = f"[[Worlds/{wd}/Characters/{cbase}|{char}]]"
        body += [f"> Part of {hub} · with {link}", ""]
    else:
        body += [f"*A roleplay with **{char}**.*", ""]

    summaries = [s.get("text", "").strip() for s in story.get("summaries", []) if s.get("text", "").strip()]
    if summaries:
        body += ["## Story so far", ""] + summaries + [""]

    facts = [m.get("text", "").strip() for m in story.get("memories", []) if m.get("text", "").strip()]
    if facts:
        body += ["## Established facts", ""] + [f"- {f}" for f in facts] + [""]

    objs = story.get("objectives") or []
    if objs:
        body += ["## Objectives", ""]
        body += [f"{_OBJ_MARK.get(o.get('status'), '- [ ]')} {(o.get('text') or '').strip()}" for o in objs]
        body += [""]

    rel = story.get("relationship") or {}
    if rel.get("affinity") or rel.get("status"):
        status = (rel.get("status") or "").strip()
        body += [f"**Relationship:** {status + ' ' if status else ''}(affinity {int(rel.get('affinity') or 0)})", ""]

    body += ["## Transcript", ""]
    for m in msgs:
        who = "You" if m.get("role") == "user" else (m.get("name") or char)
        content = (m.get("content") or "").strip()
        if content:
            body += [f"**{who}:** {content}", ""]

    return "\n".join(fm + body)


def write_chapter(story: dict, out_dir, stamp: Optional[str] = None, label: str = "") -> Path:
    """Write a story's chapter note into out_dir. Returns the file path."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cid = story.get("character_id")
    character = storage.get_character(cid) if cid else None
    md = chapter_markdown(story, character, label=label)
    # Filename is stable per story (title + story id) so re-exporting the SAME story
    # overwrites its note instead of writing a fresh dated copy each time. The story
    # id keeps distinct stories (even same-titled ones, or two accounts') from
    # colliding. `stamp` is kept as a param for callers but no longer in the name.
    sid = story.get("id") or ""
    base = safe_name((label + " " if label else "") + (story.get("title") or "story"))[:40].rstrip() or "story"
    path = out / (f"{base} - {sid}.md" if sid else f"{base}.md")
    path.write_text(md, encoding="utf-8")
    return path


def export_all(out_dir, stamp: Optional[str] = None, scopes=None) -> int:
    """Write every non-empty story's chapter note. Returns how many were written.
    In accounts mode, pass `scopes` (a list of user ids) so each user's stories are
    read under their own scope; default [None] uses the flat (single-user) store."""
    n = 0
    for scope in ([None] if scopes is None else scopes):
        with storage.using_scope(scope):
            for s in storage.list_stories():
                full = storage.get_story(s.get("id"))
                if full and full.get("off_record"):
                    continue          # off the record: never written to the vault
                if full and [m for m in full.get("messages", []) if m.get("role") in ("user", "assistant")]:
                    write_chapter(full, out_dir, stamp=stamp)
                    n += 1
    return n


def _seconds_until(hour: int, now: Optional[datetime] = None) -> float:
    """Seconds from now until the next occurrence of `hour`:00 local time."""
    now = now or datetime.now()
    target = now.replace(hour=max(0, min(23, hour)), minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return max(1.0, (target - now).total_seconds())


async def auto_loop(dir_fn: Callable[[], object], hour: int,
                    scopes_fn: Optional[Callable[[], list]] = None) -> None:
    """Export every story once a day at `hour`:00 local time, forever. `dir_fn`
    is called each run so a changed RP_CHAPTERS_DIR is picked up. `scopes_fn`, when
    given, yields the per-user scopes to export (accounts mode)."""
    while True:
        await asyncio.sleep(_seconds_until(hour))
        try:
            export_all(dir_fn(), stamp=date.today().isoformat(),
                       scopes=(scopes_fn() if scopes_fn else None))
        except Exception:
            pass  # a bad export must never kill the loop
