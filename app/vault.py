"""Read an Obsidian vault as the bot's shared 'world memory'.

The chapter export writes play INTO a vault; this reads it back OUT. It ingests
the Markdown notes under RP_VAULT_DIR, embeds them with the local embedding model
(the same one RAG uses), and at generation time retrieves the passages most
relevant to what's happening and injects them as "[From your world notes]". So
the world you build in Obsidian — lore, characters, places, past chapters —
feeds back into every scene.

It is entirely opt-in: with no RP_VAULT_DIR set it does nothing, so the plumbing
can live here before the vault exists. Everything degrades to "" if the embed
model is unavailable.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path
from typing import Optional

from . import rag, storage

MAX_FILES = 1000
MAX_FILE_BYTES = 400_000
MAX_CHUNKS = 4000
CHUNK_WORDS = 350
VAULT_KEY = "_vault"        # vector sidecar id (safe charset; never a story id)
WORLDS_SUBDIR = "Worlds"    # export layout: Worlds/<world>/… (worldvault.WORLDS_DIR)
_FRONTMATTER = re.compile(r"^﻿?---\n.*?\n---\n", re.DOTALL)


def _clean(text: str) -> str:
    """Drop YAML frontmatter and collapse whitespace so notes embed cleanly."""
    text = _FRONTMATTER.sub("", text or "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def scan(vault_dir, world_prefix: Optional[str] = None) -> list[tuple[str, str]]:
    """Return (note-name, text) for readable .md files under the vault.

    With world_prefix set (multi-tenant: a player's "username - " prefix), only
    notes inside Worlds/<prefix>…/ are read — so each player's world memory is
    built from their own worlds and never another tester's.
    """
    d = Path(vault_dir) if vault_dir else None
    if not d or not d.exists():
        return []
    out: list[tuple[str, str]] = []
    for p in sorted(d.rglob("*.md")):
        if world_prefix is not None:
            try:
                parts = p.relative_to(d).parts
            except ValueError:
                continue
            if not (len(parts) >= 2 and parts[0] == WORLDS_SUBDIR and parts[1].startswith(world_prefix)):
                continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            body = _clean(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if body:
            out.append((p.stem, body))
        if len(out) >= MAX_FILES:
            break
    return out


def chunk_note(name: str, text: str) -> list[str]:
    """Split a note into word-bounded chunks, each tagged with its note name so
    retrieved passages carry their source."""
    words = text.split()
    chunks = []
    for i in range(0, len(words), CHUNK_WORDS):
        body = " ".join(words[i:i + CHUNK_WORDS]).strip()
        if body:
            chunks.append(f"[{name}] {body}")
    return chunks


def _index_texts(vault_dir, world_prefix: Optional[str]) -> list[str]:
    texts: list[str] = []
    for name, body in scan(vault_dir, world_prefix):
        texts.extend(chunk_note(name, body))
        if len(texts) >= MAX_CHUNKS:
            break
    return texts[:MAX_CHUNKS]


async def reindex(vault_dir, model: str, ollama_url: str, world_prefix: Optional[str] = None) -> int:
    """Embed the vault notes into the (scope-aware) store. Returns chunks indexed.
    world_prefix limits the index to one player's worlds (multi-tenant)."""
    texts = await asyncio.to_thread(_index_texts, vault_dir, world_prefix)
    store = {"model": model, "chunks": []}
    if texts:
        vecs = await rag.embed_texts(["search_document: " + t for t in texts], model, ollama_url)
        for t, v in zip(texts, vecs):
            if v:
                store["chunks"].append({"key": hashlib.sha1(t.encode("utf-8", "ignore")).hexdigest()[:16],
                                        "text": t, "vec": v})
    storage.save_vec(VAULT_KEY, store)
    return len(store["chunks"])


def indexed_count() -> int:
    store = storage.get_vec(VAULT_KEY)
    return len(store.get("chunks", [])) if store else 0


async def retrieve(query_text: str, model: str, ollama_url: str, k: int = 3) -> str:
    """Return a '[From your world notes]' block of the most relevant vault
    passages, or '' if nothing is indexed / relevant."""
    store = storage.get_vec(VAULT_KEY)
    if not store or not store.get("chunks") or not (query_text or "").strip():
        return ""
    qv = await rag.embed_texts(["search_query: " + query_text], model, ollama_url)
    if not qv or not qv[0]:
        return ""
    q = qv[0]
    ranked = sorted(store["chunks"], key=lambda c: rag.cosine(q, c.get("vec")), reverse=True)
    picked = [c["text"] for c in ranked[:k] if rag.cosine(q, c.get("vec")) > 0.2]
    if not picked:
        return ""
    return "[From your world notes]\n" + "\n---\n".join(picked)
