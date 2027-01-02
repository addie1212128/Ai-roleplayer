"""Standalone self-test for the AI Roleplayer backend.

Run from the project root:  python tests/selftest.py
Exits non-zero on the first failure. Uses a temp data dir and a fake in-process
Ollama server, so it needs no real Ollama and never touches your real data/.
"""
import base64
import json
import os
import struct
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAILED = []


def check(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f"  — {extra}" if extra and not cond else ""))
    if not cond:
        FAILED.append(name)


# --- redirect storage to a temp dir BEFORE importing the app ------------------
TMP = Path(tempfile.mkdtemp(prefix="rp_test_"))
import app.storage as storage  # noqa: E402
storage.use_data_dir(TMP / "data")

# The suite exercises per-story model selection, so keep the model-pin OFF by
# default; test_integration flips it on in one block to verify the lock.
os.environ["RP_MODEL"] = ""

from app import cards, context, rag     # noqa: E402
from app.samplers import preset_for, build_options, pick_sampler_fields, DEFAULTS  # noqa: E402

# ============================================================ pure logic tests

def test_samplers():
    s = preset_for("mistral-nemo:12b")
    check("preset: nemo min_p=0.08", s["min_p"] == 0.08)
    check("preset: cydonia repeat_penalty=1.0", preset_for("hf.co/x/Cydonia-24B")["repeat_penalty"] == 1.0)
    check("preset: custom roleplay model tuned (name lacks 'nemo')",
          preset_for("my-roleplayer:latest")["min_p"] == 0.08 and preset_for("my-roleplayer")["temperature"] == 0.8)
    check("preset: unknown falls back to defaults", preset_for("something-random")["temperature"] == DEFAULTS["temperature"])
    opts = build_options({"num_ctx": 16384, "temperature": 1.0, "keep_alive": "30m", "model": "x", "bogus": 1})
    check("build_options keeps num_ctx", opts.get("num_ctx") == 16384)
    check("build_options drops non-ollama keys", "keep_alive" not in opts and "model" not in opts and "bogus" not in opts)
    clamped = build_options({"num_ctx": 10_000_000, "num_predict": 99999, "top_k": 99999, "temperature": 50})
    check("clamp: num_ctx capped", clamped["num_ctx"] == 131072)
    check("clamp: num_predict capped", clamped["num_predict"] == 8192)
    check("clamp: temperature capped", clamped["temperature"] == 3.0)
    picked = pick_sampler_fields({"temperature": 0.7, "ban_phrases": "x", "bogus": 9, "model": "m", "seed": 3, "min_p": None})
    check("pick_sampler_fields keeps knobs", picked.get("temperature") == 0.7 and picked.get("ban_phrases") == "x")
    check("pick_sampler_fields drops junk/model/seed/None",
          "bogus" not in picked and "model" not in picked and "seed" not in picked and "min_p" not in picked)


def test_strip_think():
    check("strip closed think", context.strip_think("<think>plan</think>Hello") == "Hello")
    check("strip unclosed think", context.strip_think("Hi <think>oops no close") == "Hi")
    check("no think untouched", context.strip_think("Just text") == "Just text")


def test_substitute():
    out = context.substitute("Hi {{user}}, I am {{char}}.", "Aria", "Sam")
    check("macro substitution", out == "Hi Sam, I am Aria.")
    # single pass: a name containing a macro token must not be re-substituted
    out2 = context.substitute("{{char}} and {{user}}", "{{user}}", "Bob")
    check("substitute single-pass (no re-substitution)", out2 == "{{user}} and Bob", out2)


def test_paper_features():
    character = {"name": "Rex", "description": "A pilot.", "personality": "Bold.", "scenario": "A hangar.",
                 "career": "Astronaut", "age": "34", "traits": "brave, reckless",
                 "speech_style": "clipped military jargon"}
    story = {"messages": [{"role": "user", "content": "hi"}],
             "scene": "Midnight on the launchpad, a storm rolling in.", "mood": "Tense"}
    built = context.assemble_prompt(story, character, None, None, {"num_ctx": 8192, "inner_monologue": True})
    allc = "\n".join(m["content"] for m in built["messages"])
    check("paper: profile fields in prompt", "Career: Astronaut" in allc and "clipped military jargon" in allc)
    check("paper: scene block injected", "Midnight on the launchpad" in allc)
    check("paper: mood injected", "feeling Tense" in allc, allc[-200:])
    check("paper: inner-monologue instruction present", "INNER MONOLOGUE" in allc and "((" in allc)
    built2 = context.assemble_prompt(story, character, None, None, {"num_ctx": 8192})
    allc2 = "\n".join(m["content"] for m in built2["messages"])
    check("paper: inner monologue off by default", "INNER MONOLOGUE" not in allc2)
    # empty profile -> no stray labels
    plain = context.assemble_prompt({"messages": []}, {"name": "Q", "description": "d"}, None, None, {"num_ctx": 8192})
    check("paper: no profile labels when empty", "Career:" not in plain["messages"][0]["content"])


def test_character_fields():
    # New structured character fields render as labeled [CHARACTER] profile lines.
    character = {"name": "Alexander", "description": "a personal assistant",
                 "role": "Personal assistant", "pronouns": "he/him",
                 "character_type": "Antagonist", "aliases": "Alex, Xander",
                 "abilities": "sharp memory", "weaknesses": "stubborn",
                 "motives": "wants the promotion", "fears": "being forgotten",
                 "tone": "dry, sardonic"}
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    character, None, None, {"num_ctx": 8192})
    sysmsg = built["messages"][0]["content"]
    for label, val in [("Role", "Personal assistant"), ("Pronouns", "he/him"),
                       ("Character type", "Antagonist"), ("Also known as", "Alex, Xander"),
                       ("Abilities", "sharp memory"), ("Weaknesses", "stubborn"),
                       ("Motives", "wants the promotion"), ("Fears", "being forgotten"),
                       ("Tone", "dry, sardonic")]:
        check(f"char field: {label} rendered", f"{label}: {val}" in sysmsg, sysmsg[:700])
    # Empty character_type (= Main, the default) and blank fields add no stray labels.
    plain = context.assemble_prompt({"messages": []}, {"name": "Q", "description": "d"},
                                    None, None, {"num_ctx": 8192})
    pc = plain["messages"][0]["content"]
    check("char field: no labels when empty",
          "Role:" not in pc and "Character type:" not in pc and "Tone:" not in pc)


def test_ban_phrases():
    # parser: newline-split, case-insensitive dedupe, blanks dropped, and a
    # phrase may contain commas (so the classic "not X, but Y" survives intact).
    bans = context.parse_ban_phrases("shiver down the spine\n\nNOT X, but Y\nshiver down the spine\n")
    check("ban: parse dedupes + keeps comma phrases",
          bans == ["shiver down the spine", "NOT X, but Y"], str(bans))
    check("ban: empty/None -> []", context.parse_ban_phrases("") == [] and context.parse_ban_phrases(None) == [])
    check("ban: count is bounded", len(context.parse_ban_phrases("\n".join(f"p{i}" for i in range(200)))) == 60)
    # injection reaches the assembled prompt with the phrases quoted
    story = {"messages": [{"role": "user", "content": "hi"}]}
    built = context.assemble_prompt(story, {"name": "Q", "description": "d"}, None, None,
                                    {"num_ctx": 8192, "ban_phrases": "barely above a whisper\neyes sparkling"})
    contents = [m["content"] for m in built["messages"]]
    joined = "\n".join(contents)
    check("ban: injected into prompt", "Banned words and phrases" in joined and "barely above a whisper" in joined)
    # the final in-character reminder must stay last (ban line goes before it)
    ban_idx = max(i for i, c in enumerate(contents) if "Banned words" in c)
    rem_idx = max(i for i, c in enumerate(contents) if "Stay in character" in c)
    check("ban: reminder stays after the ban line", rem_idx > ban_idx, f"ban={ban_idx} rem={rem_idx}")
    plain = context.assemble_prompt(story, {"name": "Q", "description": "d"}, None, None, {"num_ctx": 8192})
    check("ban: absent when unset", not any("Banned words" in m["content"] for m in plain["messages"]))


def test_storage_id_safety():
    saved = storage.save_persona({"id": "../../evil", "name": "n"})
    check("storage: unsafe id regenerated on save", storage._safe_id(saved["id"]))
    check("storage: get rejects traversal id", storage.get_persona("../../evil") is None)
    check("storage: delete rejects traversal id", storage.delete_persona("../../evil") is False)
    check("storage: safe-id doc stored under its regenerated id", storage.get_persona(saved["id"]) is not None)


def test_examples():
    ex = "<START>\nSam: Hello\nAria: *waves* Hi there\n<START>\nSam: Bye\nAria: Farewell"
    msgs = context.parse_examples(ex, "Aria", "Sam")
    roles = [m["role"] for m in msgs]
    check("examples parsed into 4 msgs", len(msgs) == 4, f"got {len(msgs)}")
    check("examples role order", roles == ["user", "assistant", "user", "assistant"], str(roles))
    # examples are injected as ONE fenced system block, never as fake chat turns
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    {"name": "Aria", "description": "d", "example_dialogue": ex}, None, None, {"num_ctx": 8192})
    check("examples: injected as one system block",
          any(m["role"] == "system" and "Example dialogue" in m["content"] for m in built["messages"]))
    check("examples: not injected as fake assistant turns",
          sum(1 for m in built["messages"] if m["role"] == "assistant") == 0)


def test_lorebook():
    lb = {"scanDepth": 4, "entries": [
        {"keys": ["castle"], "content": "The castle is haunted.", "order": 100, "position": "before"},
        {"keys": ["dragon"], "content": "Dragons hoard gold.", "order": 50, "position": "after", "depth": 4},
        {"keys": ["unused"], "content": "nope", "order": 10},
        {"keys": [], "constant": True, "content": "Always here.", "order": 5},
    ]}
    recent = [{"role": "user", "content": "I enter the CASTLE looking for a dragon."}]
    res = context.scan_lorebook(lb, recent, 1000)
    check("lore fires castle (before)", "The castle is haunted." in res["before"])
    check("lore fires constant", "Always here." in res["before"])
    check("lore fires dragon at depth", any("Dragons" in c for _, c in res["at_depth"]))
    check("lore skips unmatched", not any("nope" in c for _, c in res["at_depth"]) and "nope" not in res["before"])
    # whole-word matching: "cat" must not match "category"
    lb2 = {"entries": [{"keys": ["cat"], "content": "meow", "matchWholeWords": True}]}
    res2 = context.scan_lorebook(lb2, [{"role": "user", "content": "I like category theory"}], 1000)
    check("lore whole-word guard", res2["fired"] == [])


def test_lore_macros_and_content_rules():
    character = {"name": "Vera", "description": "an AI."}
    persona = {"name": "Sam"}
    lb = {"entries": [
        {"keys": ["argus"], "content": "{{user}} must hide from ARGUS.", "position": "before"},
        {"keys": [], "constant": True, "content": "{{char}} always watches the sky.", "order": 5},
    ]}
    story = {"messages": [{"role": "user", "content": "Tell me about ARGUS."}]}
    joined = "\n".join(m["content"] for m in
                       context.assemble_prompt(story, character, persona, lb, {"num_ctx": 8192})["messages"])
    check("lore: entry macros substituted in the prompt",
          "Sam must hide from ARGUS" in joined and "Vera always watches the sky" in joined
          and "{{user}}" not in joined and "{{char}}" not in joined, joined[-600:])
    off = "\n".join(m["content"] for m in context.assemble_prompt(
        story, character, persona, None, {"num_ctx": 8192, "content_allowed": False})["messages"])
    on = "\n".join(m["content"] for m in context.assemble_prompt(
        story, character, persona, None, {"num_ctx": 8192})["messages"])
    check("content: non-explicit instruction added only when content is off",
          "non-explicit" in off and "non-explicit" not in on, off[-300:])


def test_summaries_cap():
    many = [{"range": [i, i + 1], "text": f"- Event {i}: " + ("detail " * 20)} for i in range(60)]
    capped = context.summaries_block(many, budget_tokens=200)
    full = context.summaries_block(many, budget_tokens=0)
    check("summaries: capped 'story so far' is bounded and keeps the newest",
          len(capped) < len(full) and "Event 59" in capped and "Event 0:" not in capped,
          f"cap_len={len(capped)} full_len={len(full)}")


def test_assemble_order_and_budget():
    character = {"name": "Aria", "description": "A tavern keeper.", "personality": "Warm.",
                 "scenario": "A rainy night.", "greeting": "Hello."}
    persona = {"name": "Sam", "description": "A tired traveler."}
    story = {
        "messages": [
            {"role": "assistant", "content": "Welcome in."},
            {"role": "user", "content": "I sit by the fire."},
        ],
        "summaries": [{"range": [0, 2], "text": "- Sam arrived at the tavern."}],
        "authors_note": {"text": "Keep it cozy.", "depth": 1, "role": "system"},
    }
    built = context.assemble_prompt(story, character, persona, None, {"num_ctx": 8192, "num_predict": 300})
    msgs = built["messages"]
    check("assemble: first msg is system", msgs[0]["role"] == "system")
    check("assemble: card in system block", "tavern keeper" in msgs[0]["content"])
    check("assemble: persona in system block", "tired traveler" in msgs[0]["content"])
    check("assemble: story-so-far present", any("Story so far" in m["content"] for m in msgs))
    check("assemble: author's note injected", any("Author's note" in m["content"] for m in msgs))
    check("assemble: reminder at end region", any("Stay in character" in m["content"] for m in msgs))
    check("assemble: history preserved", any(m["content"] == "I sit by the fire." for m in msgs))
    check("assemble: debug token estimate present", built["debug"]["estimated_prompt_tokens"] > 0)

    # Budget trimming: a huge history must be trimmed to fit a tiny context.
    big = {"messages": [{"role": "user" if i % 2 == 0 else "assistant",
                         "content": "word " * 200} for i in range(50)]}
    built2 = context.assemble_prompt(big, character, None, None, {"num_ctx": 2048, "num_predict": 256})
    check("assemble: trims history under budget",
          built2["debug"]["history_messages_kept"] < built2["debug"]["history_messages_total"],
          str(built2["debug"]))


def test_splice_depth():
    hist = [{"role": "user", "content": f"m{i}"} for i in range(4)]  # m0..m3
    out = context._splice_depth(hist, [(0, {"role": "system", "content": "END"})])
    check("splice depth 0 -> very end", out[-1]["content"] == "END")
    out2 = context._splice_depth(hist, [(1, {"role": "system", "content": "D1"})])
    check("splice depth 1 -> before last", out2[-2]["content"] == "D1" and out2[-1]["content"] == "m3")


def _make_png_with_card(card_obj, keyword=b"chara"):
    b64 = base64.b64encode(json.dumps(card_obj).encode()).decode()

    def chunk(typ, data):
        return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xffffffff)

    text = keyword + b"\x00" + b64.encode()
    return cards.PNG_SIG + chunk(b"IHDR", b"\x00" * 13) + chunk(b"tEXt", text) + chunk(b"IEND", b"")


def test_cards():
    v2 = {"spec": "chara_card_v2", "spec_version": "2.0", "data": {
        "name": "Vale", "description": "A captain.", "personality": "Dry.",
        "scenario": "Docked.", "first_mes": "Hey.", "mes_example": "<START>\nYou: hi\nVale: hello",
        "character_book": {"entries": [{"keys": ["ship"], "content": "The Rust Sparrow is old.",
                                        "insertion_order": 100, "enabled": True}]}}}
    parsed = cards.character_from_card(v2)
    char = parsed["character"]
    check("card: name mapped", char["name"] == "Vale")
    check("card: first_mes -> greeting", char["greeting"] == "Hey.")
    check("card: mes_example -> example_dialogue", "hello" in char["example_dialogue"])
    lb = cards.lorebook_from_character_book(parsed["character_book"], "Vale lore")
    check("card: character_book -> lorebook", lb["entries"][0]["keys"] == ["ship"])

    # untrusted character_book with wrong field types must normalize, not crash
    book = {"scan_depth": "bad", "entries": [{"keys": "castle", "content": 123, "depth": "oops"}]}
    lb2 = cards.lorebook_from_character_book(book, "B")
    check("card: string key -> single-element list", lb2["entries"][0]["keys"] == ["castle"])
    check("card: non-string content coerced", lb2["entries"][0]["content"] == "123")
    check("card: bad depth -> 4", lb2["entries"][0]["depth"] == 4)
    check("card: bad scanDepth -> 4", lb2["scanDepth"] == 4)

    # PNG round trip
    png = _make_png_with_card(v2)
    got = cards.extract_png_card(png)
    check("card: extract from PNG tEXt", got and got["data"]["name"] == "Vale")
    parsed_png = cards.parse_card_bytes(png)
    check("card: parse_card_bytes(PNG)", parsed_png["character"]["name"] == "Vale")

    # flat V1 json
    v1 = json.dumps({"name": "Old", "description": "d", "first_mes": "hi"}).encode()
    check("card: parse flat V1", cards.parse_card_bytes(v1)["character"]["name"] == "Old")

    # export
    exported = cards.card_from_character({"name": "X", "greeting": "yo", "description": "d"})
    check("card: export envelope", exported["spec"] == "chara_card_v2" and exported["data"]["first_mes"] == "yo")


def test_macro_resolution():
    # Regression: default system prompt must resolve {{char}}/{{user}}, not leak {char}/{user}.
    character = {"name": "Zara", "description": "A rogue.", "personality": "Sly.", "scenario": "A heist."}
    persona = {"name": "Max", "description": "A nervous guard."}
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    character, persona, None, {"num_ctx": 8192})
    sysmsg = built["messages"][0]["content"]
    check("macro: char name resolved", "You are Zara" in sysmsg, sysmsg[:40])
    check("macro: no {char} leak", "{char}" not in sysmsg and "{{char}}" not in sysmsg)
    check("macro: no {user} leak", "{user}" not in sysmsg and "{{user}}" not in sysmsg)
    check("macro: persona name present", "Max" in sysmsg)
    reminder = [m for m in built["messages"] if "Stay in character" in m["content"]][0]["content"]
    check("macro: reminder fully resolved", "Zara" in reminder and "Max" in reminder and "{" not in reminder)
    # override with {{original}} still works and resolves
    c2 = {**character, "system_prompt": "ONLY: {{original}}"}
    b2 = context.assemble_prompt({"messages": []}, c2, persona, None, {"num_ctx": 8192})
    check("macro: override {{original}} expands", "ONLY:" in b2["messages"][0]["content"] and "You are Zara" in b2["messages"][0]["content"])


def test_depth_zero_and_est():
    story = {"messages": [{"role": "assistant", "content": "a"}, {"role": "user", "content": "b"}],
             "authors_note": {"text": "Be tense.", "depth": 0, "role": "system"}}
    built = context.assemble_prompt(story, {"name": "C", "description": "d"}, None, None, {"num_ctx": 8192})
    contents = [m["content"] for m in built["messages"]]
    b_idx = max(i for i, c in enumerate(contents) if c == "b")
    an_idx = [i for i, c in enumerate(contents) if "Author's note" in c][0]
    check("AN depth=0 lands after last history msg", an_idx > b_idx, f"an={an_idx} b={b_idx}")
    check("est_tokens ascii ~ len/4", context.est_tokens("abcdefgh") == 2)
    check("est_tokens cjk heavier", context.est_tokens("日本語テスト") == 6)
    check("strip unclosed <thinking>", context.strip_think("Hi <thinking>pondering") == "Hi")
    check("strip closed <thinking>", context.strip_think("<thinking>x</thinking>Yo") == "Yo")
    lb = {"entries": [{"keys": ["日本"], "content": "Japan lore", "matchWholeWords": True}]}
    res = context.scan_lorebook(lb, [{"role": "user", "content": "私は日本に行く"}], 1000)
    check("lore CJK key matches (substring fallback)", "Japan lore" in res["before"])


def test_cards_hardening():
    import struct as _st, zlib as _zl, time as _t
    # non-object JSON embedded in a PNG must raise ValueError, not crash with 500
    png = _make_png_with_card([1, 2, 3])
    try:
        cards.parse_card_bytes(png); ok = False
    except ValueError:
        ok = True
    check("cards: non-object PNG JSON -> ValueError", ok)
    # zip bomb: a zTXt chunk inflating past the cap must be defused (no hang/OOM)
    comp = _zl.compress(b"\x00" * 5_000_000)

    def chunk(typ, data):
        return _st.pack(">I", len(data)) + typ + data + _st.pack(">I", _zl.crc32(typ + data) & 0xffffffff)

    ztxt = b"chara\x00\x00" + comp  # keyword\0 + method byte + compressed
    bomb = cards.PNG_SIG + chunk(b"IHDR", b"\x00" * 13) + chunk(b"zTXt", ztxt) + chunk(b"IEND", b"")
    t0 = _t.time()
    got = cards.extract_png_card(bomb)
    check("cards: zip-bomb defused (no card, fast)", got is None and (_t.time() - t0) < 2.0)


def test_rag():
    import asyncio
    vocab = ["dragon", "castle", "ship", "forest", "king", "market"]

    def fake_vec(t):
        tl = t.lower()
        return rag._normalize([1.0 if w in tl else 0.0 for w in vocab] + [0.05])

    async def fake_embed(texts, model, url):
        return [fake_vec(t) for t in texts]

    check("rag: cosine identical ~1", abs(rag.cosine(fake_vec("dragon"), fake_vec("dragon")) - 1.0) < 1e-6)
    check("rag: cosine unrelated ~0", abs(rag.cosine(fake_vec("dragon"), fake_vec("market"))) < 0.5)
    check("rag: chunking splits long text", len(rag.chunk_messages([{"role": "user", "content": "w " * 1000}])) >= 2)

    orig = rag.embed_texts
    rag.embed_texts = fake_embed
    try:
        msgs = [{"role": "assistant", "content": "A fearsome DRAGON guards the castle hoard."}]
        for i in range(20):
            msgs.append({"role": "user", "content": f"we visit the market, day {i}"})
            msgs.append({"role": "assistant", "content": f"the day is calm, {i}"})
        story = storage.save_story({"messages": msgs, "summaries": []})
        asyncio.run(rag.update_store(story, "fake", "http://x"))
        store = storage.get_vec(story["id"])
        check("rag: store persisted vectors", bool(store and store.get("chunks")))
        block = asyncio.run(rag.retrieve(story, "tell me about the dragon and castle", "fake", "http://x", k=2))
        check("rag: retrieves relevant moment", "DRAGON" in block, block[:80])
        # pruning must persist even when nothing new is embedded, or deleted
        # content would keep being retrieved from the stale sidecar.
        short = {"id": story["id"], "messages": msgs[:3], "summaries": []}
        asyncio.run(rag.update_store(short, "fake", "http://x"))
        check("rag: prune persisted with no new embeds", len(storage.get_vec(story["id"])["chunks"]) == 0)
    finally:
        rag.embed_texts = orig


def test_storage_atomic():
    storage.seed_presets()
    c = storage.save_character({"name": "Tmp", "description": "x", "custom_field": 42})
    got = storage.get_character(c["id"])
    check("storage: round-trips extra fields", got.get("custom_field") == 42)
    check("storage: persisted to the sqlite db", storage._db_path().exists())


def test_memory_logic():
    from app import memory
    # merge: case-insensitive dedupe
    mems = []
    added = memory.merge_memories(mems, ["Sam fears fire.", "sam fears fire", "Aria owns a dagger."], "auto", 80)
    check("memory: merge dedupes case-insensitively", len(added) == 2 and len(mems) == 2, str([m["text"] for m in mems]))
    # containment guard is one-directional: a fact already CONTAINED in one we hold
    # (no new info) is skipped, but a RICHER fact that extends an existing one is kept.
    sub = memory.merge_memories(mems, ["Sam fears"], "auto", 80)
    check("memory: subset fact (no new info) is skipped", sub == [], str([m["text"] for m in mems]))
    richer = memory.merge_memories(mems, ["Sam fears fire badly after the mill burned."], "auto", 80)
    check("memory: richer fact that extends an existing one is kept",
          len(richer) == 1 and "mill burned" in richer[0]["text"], str([m["text"] for m in mems]))
    # cap: drops oldest UNPINNED first, always keeps pinned
    cap_list = []
    for i in range(5):
        memory.merge_memories(cap_list, [f"fact {i}"], "auto", 99)
    cap_list[0]["pinned"] = True  # pin the oldest
    memory.enforce_cap(cap_list, 3)
    texts = [m["text"] for m in cap_list]
    check("memory: cap keeps pinned + newest", "fact 0" in texts and "fact 4" in texts and len(cap_list) == 3, str(texts))
    # tolerant JSON-array extraction
    check("memory: parse array from fenced prose",
          memory._extract_json_array('Sure!\n```json\n["a", "b"]\n```') == ["a", "b"])
    check("memory: parse rejects non-array", memory._extract_json_array("no json here") is None)
    # prompt rendering: pinned first, cross-scope dedupe, empty -> no block
    story_m = [{"text": "Story fact.", "pinned": False, "created": 2}]
    char_m = [{"text": "Pinned char fact.", "pinned": True, "created": 1}, {"text": "Story fact.", "created": 3}]
    block = context.memories_block(story_m, char_m, "Aria", 1000)
    check("memory: block lists pinned first", block.index("Pinned char fact.") < block.index("Story fact."), block)
    check("memory: block dedupes across scopes", block.count("Story fact.") == 1, block)
    check("memory: empty banks -> no block", context.memories_block([], [], "Aria", 1000) == "")


def test_relationship_logic():
    from app import relationship as rel
    check("rel: band neutral", "neutral" in rel.band(0))
    check("rel: band hostile", rel.band(-80) == "hostile and distrustful")
    check("rel: band devoted", "attached" in rel.band(90))
    check("rel: clamp bounds", rel.clamp(250, -100, 100) == 100 and rel.clamp(-250, -100, 100) == -100)
    check("rel: parse object from prose",
          (rel._extract_json_object('ok {"affinity_delta": 5, "status": "x"} tail') or {}).get("affinity_delta") == 5)
    check("rel: parse rejects non-object", rel._extract_json_object("nope") is None)
    # injection line: neutral+empty -> none; non-neutral -> band + status + both names
    check("rel: line empty when neutral", context.relationship_line({"affinity": 0, "status": ""}, "Aria", "Sam") == "")
    line = context.relationship_line({"affinity": 70, "status": "close friends"}, "Aria", "Sam")
    check("rel: line carries band + status + names",
          "Aria" in line and "Sam" in line and "close friends" in line and "attached" in line, line)


def test_objectives_logic():
    from app import objectives as obj
    o1 = obj.default_objective("escape the city")
    check("obj: default is active", o1["status"] == "active" and o1["text"] == "escape the city")
    objs = [o1, {"id": "x", "text": "done one", "status": "done"}]
    check("obj: active() filters to active", [o["id"] for o in obj.active(objs)] == [o1["id"]])
    check("obj: parse object", (obj._extract_json_object('x {"completed":[1],"failed":[2]} y') or {}).get("completed") == [1])
    check("obj: nums coerces ints/digit-strings", obj._nums([1, "2", "x", 3]) == [1, 2, 3])
    check("obj: line empty when none active", context.objectives_line([{"text": "t", "status": "done"}], "Aria") == "")
    oline = context.objectives_line([{"text": "find the key", "status": "active"},
                                     {"text": "nope", "status": "failed"}], "Aria")
    check("obj: line lists active only", "find the key" in oline and "nope" not in oline and "objective" in oline.lower(), oline)


def test_writing_quality():
    s = context.writing_directives({"style": "noir", "length": "brief", "vary_openings": False}, [])
    check("writing: style + length injected",
          "noir" in s.lower() and "paragraph" in s.lower() and "Writing direction" in s, s)
    check("writing: unknown style ignored", context.writing_directives({"style": "zzz"}, []) == "")
    hist = [{"role": "assistant", "content": "She smiles warmly at you there."},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "She smiles again, softer now friend."}]
    s2 = context.writing_directives({"vary_openings": True}, hist)
    check("writing: vary-openings nudge lists recent openings",
          "Vary your sentence openings" in s2 and "She smiles" in s2, s2)
    check("writing: nothing to say -> empty",
          context.writing_directives({"vary_openings": False}, hist) == "")
    check("writing: recent_openings dedupes + limits",
          context.recent_openings([{"role": "assistant", "content": "A b c d e"},
                                    {"role": "assistant", "content": "A b c zz"}], n=3, words=3) == ["A b c"])


def test_card_sections():
    character = {"name": "GM", "description": "A game master.",
                 "setting": "Kingdom of {{char}}; dark medieval; magic is rare.",
                 "rules": "No modern tech. {{char}} introduces every NPC.",
                 "intimate": "straight; experienced",
                 "npcs": "The Ruler of Valen; the Guildmistress.",
                 "about_user": "{{user}} just arrived and is a stranger.",
                 "extra_notes": "Grimdark tone."}
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    character, {"name": "Rook", "description": "a traveler"}, None, {"num_ctx": 8192})
    sysmsg = built["messages"][0]["content"]
    check("card: setting section + {{char}} resolved", "[SETTING]" in sysmsg and "Kingdom of GM" in sysmsg, sysmsg[-400:])
    check("card: rules section injected", "[RULES]" in sysmsg and "No modern tech" in sysmsg)
    check("card: intimate section injected", "[INTIMATE PROFILE]" in sysmsg and "experienced" in sysmsg)
    check("card: other-characters section", "[OTHER CHARACTERS]" in sysmsg and "Guildmistress" in sysmsg)
    check("card: about-{{user}} section resolved",
          "[ABOUT Rook]" in sysmsg and "Rook just arrived" in sysmsg, sysmsg[-400:])
    plain = context.assemble_prompt({"messages": []}, {"name": "Q", "description": "d"}, None, None, {"num_ctx": 8192})
    check("card: no section labels when empty",
          "[SETTING]" not in plain["messages"][0]["content"] and "[RULES]" not in plain["messages"][0]["content"])


def test_world_sections():
    # Worldbuilding now lives on the World (lorebook) and is shared by any
    # character attached to it, injected into the system prompt.
    character = {"name": "Mara", "description": "an innkeeper"}
    world = {"name": "The Reach", "entries": [],
             "setting": "The Reach — a storm-wracked archipelago where {{char}} keeps an inn.",
             "rules": "No gunpowder. Debts are sacred.",
             "npcs": "The Harbormaster; the Tide-Witch."}
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    character, None, world, {"num_ctx": 8192})
    sysmsg = built["messages"][0]["content"]
    check("world: setting injected + {{char}} resolved",
          "[SETTING]" in sysmsg and "where Mara keeps an inn" in sysmsg, sysmsg[-400:])
    check("world: rules injected", "[RULES]" in sysmsg and "Debts are sacred" in sysmsg)
    check("world: NPCs injected", "[OTHER CHARACTERS]" in sysmsg and "Tide-Witch" in sysmsg)
    bare = context.assemble_prompt({"messages": []}, character, None,
                                   {"name": "Empty", "entries": []}, {"num_ctx": 8192})
    check("world: no labels when world defines none",
          "[SETTING]" not in bare["messages"][0]["content"] and "[RULES]" not in bare["messages"][0]["content"])


def test_hard_limits():
    # Hard limits are ABSOLUTE rules: injected late (highest salience) and ALWAYS,
    # even with intimate content off, since a limit can only make a scene safer.
    character = {"name": "Mara", "description": "an innkeeper",
                 "hard_limits": "Never choked. {{char}} is never shared with another partner."}
    story = {"messages": [{"role": "user", "content": "hello"}]}
    built = context.assemble_prompt(story, character, None, None, {"num_ctx": 8192})
    msgs = built["messages"]
    joined = "\n".join(m["content"] for m in msgs)
    check("hard limits: absolute-rules block injected + {{char}} resolved",
          "HARD LIMITS" in joined and "Mara is never shared with another partner" in joined
          and "Never choked" in joined, joined[-500:])
    # Injected late: it sits after the last user turn (near the generation point).
    last_user = max(i for i, m in enumerate(msgs) if m["role"] == "user")
    hl_idx = max(i for i, m in enumerate(msgs) if "HARD LIMITS" in m["content"])
    check("hard limits: placed after the last user message (late/high salience)", hl_idx > last_user)
    # Always-on: still injected when intimate content is disabled.
    off = context.assemble_prompt(story, character, None, None, {"num_ctx": 8192, "content_allowed": False})
    check("hard limits: present even when content is off",
          any("HARD LIMITS" in m["content"] for m in off["messages"]))
    # Absent when none set.
    bare = context.assemble_prompt(story, {"name": "Mara"}, None, None, {"num_ctx": 8192})
    check("hard limits: no block when none set",
          not any("HARD LIMITS" in m["content"] for m in bare["messages"]))


def test_items():
    # Items are keyword-triggered, world-filtered cards that keep a defined object
    # consistent whenever it is mentioned in the scene.
    items = [
        {"name": "The Sword of Eldrin", "type": "Sword", "aliases": "Eldrin, the black blade",
         "description": "A heavy obsidian blade bound to its wielder's bloodline.",
         "appearance": "Polished black steel with a faint rune near the hilt.",
         "properties": "Glows softly near undead.", "world": "The Reach"},
        {"name": "Moon Locket", "type": "Locket", "description": "A silver locket.", "world": ""},
        {"name": "Rusty Key", "type": "Key", "world": "Elsewhere"},
    ]
    ch = {"name": "Mara", "description": "a knight"}
    story = {"world": "The Reach",
             "messages": [{"role": "user", "content": "I grip the black blade and open the Moon Locket."}]}
    b = context.assemble_prompt(story, ch, None, None, {"num_ctx": 8192}, items=items)
    joined = "\n".join(m["content"] for m in b["messages"])
    check("items: triggered item card injected (alias match)",
          "[ITEM: The Sword of Eldrin" in joined and "obsidian blade" in joined, joined[:400])
    check("items: global (blank-world) item injected", "[ITEM: Moon Locket" in joined)
    check("items: fired list recorded",
          set(b["debug"]["items_fired"]) == {"The Sword of Eldrin", "Moon Locket"},
          str(b["debug"]["items_fired"]))
    # World filter: a world-scoped item must NOT fire in a different world; global still does.
    b2 = context.assemble_prompt({"world": "Nowhere", "messages": story["messages"]},
                                 ch, None, None, {"num_ctx": 8192}, items=items)
    j2 = "\n".join(m["content"] for m in b2["messages"])
    check("items: world-scoped item filtered out in another world", "[ITEM: The Sword of Eldrin" not in j2)
    check("items: global item still fires in another world", "[ITEM: Moon Locket" in j2)
    # No mention -> no cards; no items arg -> no crash/block.
    quiet = context.assemble_prompt({"world": "The Reach", "messages": [{"role": "user", "content": "hello"}]},
                                    ch, None, None, {"num_ctx": 8192}, items=items)
    check("items: nothing fires without a mention",
          "[ITEM:" not in "\n".join(m["content"] for m in quiet["messages"]))
    none = context.assemble_prompt(story, ch, None, None, {"num_ctx": 8192})
    check("items: no items arg -> no item block",
          "[ITEM:" not in "\n".join(m["content"] for m in none["messages"]))
    # Story inventory: items attached to the story by id are ALWAYS injected —
    # with no mention, and even across a world boundary.
    inv_items = [
        {"id": "it1", "name": "Signal Whistle", "type": "Tool", "description": "A brass whistle.", "world": "The Reach"},
        {"id": "it2", "name": "Far Relic", "type": "Relic", "description": "An odd stone.", "world": "Elsewhere"},
    ]
    inv_story = {"world": "The Reach", "item_ids": ["it1", "it2"],
                 "messages": [{"role": "user", "content": "I say nothing of note."}]}
    bi = context.assemble_prompt(inv_story, ch, None, None, {"num_ctx": 8192}, items=inv_items)
    ji = "\n".join(m["content"] for m in bi["messages"])
    check("items: attached inventory injected without a mention", "[ITEM: Signal Whistle" in ji)
    check("items: attached inventory bypasses the world filter", "[ITEM: Far Relic" in ji)


def test_items_storage():
    from app import storage
    before = len(storage.list_items())
    saved = storage.save_item({"name": "Test Orb", "type": "Orb"})
    check("items: save returns an id", bool(saved.get("id")))
    got = storage.get_item(saved["id"])
    check("items: round-trip get", bool(got) and got["name"] == "Test Orb")
    check("items: appears in list", any(i["id"] == saved["id"] for i in storage.list_items()))
    ok = storage.delete_item(saved["id"])
    check("items: delete ok", ok and storage.get_item(saved["id"]) is None)
    check("items: list back to baseline", len(storage.list_items()) == before)


def test_locations():
    # Locations are places a story happens in: attached-to-story (always injected)
    # or keyword-triggered + world-filtered, like items.
    locs = [
        {"id": "lc1", "name": "Mystic Town", "type": "Town", "world": "The Reach",
         "description": "A town built on an old ley line.", "atmosphere": "Pine and damp earth.",
         "notable_features": "Glowing mushrooms, hidden waterfalls."},
        {"id": "lc2", "name": "Deep Vault", "type": "Dungeon", "world": "Elsewhere",
         "description": "A buried vault."},
    ]
    ch = {"name": "Mara", "description": "a ranger"}
    st = {"world": "The Reach", "location_ids": ["lc1", "lc2"],
          "messages": [{"role": "user", "content": "I wait quietly."}]}
    b = context.assemble_prompt(st, ch, None, None, {"num_ctx": 8192}, locations=locs)
    j = "\n".join(m["content"] for m in b["messages"])
    check("locations: attached place injected without a mention", "[PLACE: Mystic Town" in j)
    check("locations: attached place bypasses the world filter", "[PLACE: Deep Vault" in j)
    check("locations: card carries atmosphere", "Atmosphere: Pine and damp earth." in j)
    check("locations: fired list recorded",
          set(b["debug"]["locations_fired"]) == {"Mystic Town", "Deep Vault"},
          str(b["debug"].get("locations_fired")))
    st2 = {"world": "The Reach", "messages": [{"role": "user", "content": "We arrive at Mystic Town."}]}
    j2 = "\n".join(m["content"] for m in context.assemble_prompt(st2, ch, None, None, {"num_ctx": 8192}, locations=locs)["messages"])
    check("locations: keyword-triggered place injected", "[PLACE: Mystic Town" in j2)
    check("locations: other-world place filtered out by a mention", "[PLACE: Deep Vault" not in j2)
    none = context.assemble_prompt(st, ch, None, None, {"num_ctx": 8192})
    check("locations: no locations arg -> no place block",
          "[PLACE:" not in "\n".join(m["content"] for m in none["messages"]))
    before = len(storage.list_locations())
    saved = storage.save_location({"name": "Test Keep", "type": "Castle"})
    check("locations: save returns an id", bool(saved.get("id")))
    check("locations: round-trip get", (storage.get_location(saved["id"]) or {}).get("name") == "Test Keep")
    check("locations: delete ok", storage.delete_location(saved["id"]) and storage.get_location(saved["id"]) is None)
    check("locations: list back to baseline", len(storage.list_locations()) == before)


def test_relationships():
    from app import storage
    from app import main as _main
    # Targets must exist so link names resolve fresh (looked up by id).
    theo = storage.save_character({"name": "Theo", "description": "a scout"})
    sword = storage.save_item({"name": "The Sword of Eldrin", "type": "Sword"})
    mara = {"name": "Mara", "description": "a knight",
            "links": [{"target_id": theo["id"], "target_type": "character", "relation": "her younger brother"},
                      {"target_id": sword["id"], "target_type": "item", "relation": "her family blade"},
                      {"target_id": "gone1234", "target_type": "character", "relation": "ghost"}]}
    resolved = _main._resolve_links(mara)
    check("relationships: resolves target names, drops missing targets",
          {r["name"] for r in resolved} == {"Theo", "The Sword of Eldrin"},
          str([r["name"] for r in resolved]))
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    _main._enrich_char(mara), None, None, {"num_ctx": 8192})
    joined = "\n".join(m["content"] for m in built["messages"])
    check("relationships: block injected with relations",
          "How Mara is connected" in joined and "- Theo: her younger brother" in joined
          and "- The Sword of Eldrin: her family blade" in joined, joined[:500])
    # Rename the target -> the link reflects the new name on the next build (no stale snapshot).
    storage.save_character({**theo, "name": "Theodore"})
    r2 = _main._resolve_links(mara)
    check("relationships: target rename reflected on next build",
          any(x["name"] == "Theodore" for x in r2), str([x["name"] for x in r2]))
    check("relationships: no links -> empty", _main._resolve_links({"name": "Q"}) == [])
    storage.delete_character(theo["id"])
    storage.delete_item(sword["id"])


def test_social_groups():
    from app import storage
    from app import main as _main
    before = len(storage.list_groups())
    mara = storage.save_character({"name": "Mara"})
    theo = storage.save_character({"name": "Theo"})
    g = storage.save_group({"name": "The Ember Circle", "type": "Faction",
                            "description": "a secret society of fire-mages",
                            "members": [mara["id"], theo["id"]]})
    check("groups: save returns id + appears in list",
          bool(g.get("id")) and any(x["id"] == g["id"] for x in storage.list_groups()))
    rows = _main._resolve_groups(mara)
    check("groups: member resolves their group + other members' names",
          len(rows) == 1 and rows[0]["name"] == "The Ember Circle" and rows[0]["members"] == ["Theo"],
          str(rows))
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}]},
                                    _main._enrich_char(mara), None, None, {"num_ctx": 8192})
    joined = "\n".join(m["content"] for m in built["messages"])
    check("groups: allegiance block injected for a member",
          "Mara's groups & allegiances" in joined and "The Ember Circle (Faction)" in joined
          and "other members: Theo" in joined, joined[:500])
    out = storage.save_character({"name": "Outsider"})
    b2 = context.assemble_prompt({"messages": []}, _main._enrich_char(out), None, None, {"num_ctx": 8192})
    check("groups: a non-member gets no group block",
          "allegiances" not in "\n".join(m["content"] for m in b2["messages"]))
    storage.delete_group(g["id"])
    for cid in (mara["id"], theo["id"], out["id"]):
        storage.delete_character(cid)
    check("groups: delete + back to baseline",
          storage.get_group(g["id"]) is None and len(storage.list_groups()) == before)


def test_gm_preset():
    p = ROOT / "presets" / "characters" / "gm-valen.json"
    check("preset: gm-valen bundled", p.exists())
    gm = json.loads(p.read_text(encoding="utf-8"))
    for k in ("setting", "about_user", "rules", "intimate", "npcs", "extra_notes", "greeting", "example_dialogue"):
        check(f"preset: gm-valen has '{k}'", bool(gm.get(k)))
    check("preset: gm-valen has alt greetings", isinstance(gm.get("alternate_greetings"), list) and len(gm["alternate_greetings"]) >= 1)
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": gm["greeting"]}]},
                                    gm, {"name": "Rook", "description": "a wanderer"}, None, {"num_ctx": 8192})
    sysmsg = built["messages"][0]["content"]
    check("preset: gm sections render", "[SETTING]" in sysmsg and "[RULES]" in sysmsg and "Kingdom of Valen" in sysmsg, sysmsg[-200:])
    check("preset: gm macros fully resolve", "{{user}}" not in sysmsg and "{{char}}" not in sysmsg)


def test_chapters():
    from app import chapters
    story = {"id": "cx1", "title": "The Fenwood Hunt", "character_name": "Yorsha", "tags": ["grimdark"],
             "summaries": [{"text": "- Sam took a monster contract."}],
             "memories": [{"text": "Sam is demon-touched.", "pinned": True}],
             "objectives": [{"text": "Slay the fen-beast", "status": "done"},
                            {"text": "Return the head", "status": "active"}],
             "relationship": {"affinity": 20, "status": "wary allies"},
             "messages": [{"role": "assistant", "content": "The trees watch."},
                          {"role": "user", "content": "I draw my blade."}]}
    md = chapters.chapter_markdown(story, {"name": "Yorsha"}, label="Chapter 1")
    check("chapters: frontmatter + character", md.startswith("---") and "title:" in md and "Yorsha" in md)
    check("chapters: tags include story tag", "grimdark" in md and "roleplay" in md)
    check("chapters: established-facts section", "## Established facts" in md and "demon-touched" in md)
    check("chapters: objectives as task list",
          "- [x] Slay the fen-beast" in md and "- [ ] Return the head" in md)
    check("chapters: relationship line", "wary allies" in md and "affinity 20" in md)
    check("chapters: transcript turns",
          "## Transcript" in md and "**You:** I draw my blade." in md and "**Yorsha:** The trees watch." in md)
    check("chapters: label in heading", "Chapter 1 — The Fenwood Hunt" in md)
    check("chapters: safe_name strips path chars",
          "/" not in chapters.safe_name("a/b") and ":" not in chapters.safe_name("a:b") and bool(chapters.safe_name("")))
    check("chapters: scheduler delay positive", chapters._seconds_until(8) > 0)


def test_vault_logic():
    import asyncio
    from app import vault

    # _clean: strip YAML frontmatter, collapse blank-line runs, keep the body
    cleaned = vault._clean("---\ntitle: Lore\ntags: [a]\n---\nThe DRAGON sleeps.\n\n\n\nUnder the CASTLE.")
    check("vault: _clean strips frontmatter", "title: Lore" not in cleaned and "The DRAGON sleeps." in cleaned, cleaned)
    check("vault: _clean collapses blank runs", "\n\n\n" not in cleaned)

    # scan: reads .md (incl. subdirs), ignores non-md, skips oversized, drops frontmatter
    d = Path(tempfile.mkdtemp(prefix="rp_vault_"))
    (d / "Dragon.md").write_text("---\nx: 1\n---\nThe DRAGON guards the CASTLE hoard.", encoding="utf-8")
    (d / "notes.txt").write_text("ignored non-markdown", encoding="utf-8")
    sub = d / "lore"; sub.mkdir()
    (sub / "Market.md").write_text("The MARKET sells fish by the SHIP docks.", encoding="utf-8")
    (d / "huge.md").write_text("x" * (vault.MAX_FILE_BYTES + 1), encoding="utf-8")
    scanned = dict(vault.scan(d))
    check("vault: scan finds md in subdirs", "Dragon" in scanned and "Market" in scanned, str(list(scanned)))
    check("vault: scan ignores non-md", "notes" not in scanned)
    check("vault: scan skips oversized file", "huge" not in scanned)
    check("vault: scan drops frontmatter from body", "x: 1" not in scanned.get("Dragon", ""))
    check("vault: scan of missing dir -> []", vault.scan(d / "nope") == [] and vault.scan(None) == [])

    # chunk_note: word-bounded chunks, each tagged with its source note name
    chunks = vault.chunk_note("Dragon", "word " * (vault.CHUNK_WORDS + 50))
    check("vault: chunk_note splits long note",
          len(chunks) == 2 and all(c.startswith("[Dragon] ") for c in chunks), str(len(chunks)))
    check("vault: empty note -> no chunks", vault.chunk_note("Empty", "   ") == [])

    # reindex + retrieve against a fake embed model (vocab-matched, like test_rag)
    vocab = ["dragon", "castle", "ship", "forest", "king", "market"]

    def fake_vec(t):
        tl = t.lower()
        return rag._normalize([1.0 if w in tl else 0.0 for w in vocab] + [0.05])

    async def fake_embed(texts, model, url):
        return [fake_vec(t) for t in texts]

    orig = rag.embed_texts
    rag.embed_texts = fake_embed
    try:
        n = asyncio.run(vault.reindex(d, "fake", "http://x"))
        check("vault: reindex embeds every note", n >= 2, str(n))
        check("vault: indexed_count reflects store", vault.indexed_count() == n)
        block = asyncio.run(vault.retrieve("tell me about the dragon and its castle", "fake", "http://x", k=2))
        check("vault: retrieve returns world-notes block",
              block.startswith("[From your world notes]") and "DRAGON" in block, block[:80])
        check("vault: retrieve tags the source note", "[Dragon]" in block, block[:120])
        # a query that shares no vocabulary falls below the similarity floor -> nothing
        empty = asyncio.run(vault.retrieve("zebra umbrella pancake", "fake", "http://x", k=2))
        check("vault: unrelated query retrieves nothing", empty == "", empty[:80])
        # empty query is a no-op even with a populated store
        check("vault: blank query -> no block", asyncio.run(vault.retrieve("   ", "fake", "http://x")) == "")
    finally:
        rag.embed_texts = orig


def test_worldvault_logic():
    from app import worldvault
    # a character with GM sections, a lorebook, and a story that uses both
    ch = storage.save_character({"name": "Rowan Vex", "description": "A fen-witch.",
                                 "setting": "The Fenwood, where {{char}} keeps the old pacts.",
                                 "rules": "{{char}} never lies outright.", "npcs": "The Toll-Keeper."})
    book = storage.save_lorebook({"name": "Fen lore", "entries": [
        {"keys": ["The Covenant"], "content": "An old pact binds the fen."},
        {"keys": [], "content": ""}]})   # the empty entry must be skipped
    st = storage.save_story({"title": "The Fenwood Hunt", "character_id": ch["id"],
                             "character_name": "Rowan Vex", "lorebook_id": book["id"],
                             "memories": [{"text": "Rowan is demon-touched.", "pinned": True}],
                             "objectives": [{"text": "Slay the fen-beast", "status": "done"},
                                            {"text": "Return the head", "status": "active"}],
                             "messages": [{"role": "assistant", "content": "The trees watch."},
                                          {"role": "user", "content": "I draw my blade."}]})
    d = Path(tempfile.mkdtemp(prefix="rp_world_"))
    summary = worldvault.export_world(d, "Rowan's Reach", story_ids=[st["id"]])
    wdir = d / "Worlds" / "Rowan's Reach"
    check("world: summary counts",
          summary["characters"] == 1 and summary["chapters"] == 1 and summary["lore"] == 1, str(summary))
    check("world: folder structure written",
          (wdir / "_World.md").exists() and (wdir / "Characters" / "Rowan Vex.md").exists()
          and (wdir / "Lore" / "The Covenant.md").exists())
    chapter_files = list((wdir / "Chapters").glob("*.md"))
    check("world: one chapter note written", len(chapter_files) == 1, str(chapter_files))

    hub = (wdir / "_World.md").read_text(encoding="utf-8")
    check("world: hub links character (path-qualified)",
          "[[Worlds/Rowan's Reach/Characters/Rowan Vex|Rowan Vex]]" in hub, hub)
    check("world: hub links lore", "Lore/The Covenant|The Covenant]]" in hub, hub)
    check("world: hub lists established facts", "demon-touched" in hub)
    check("world: hub objectives task list",
          "- [x] Slay the fen-beast" in hub and "- [ ] Return the head" in hub, hub)

    chtxt = (wdir / "Characters" / "Rowan Vex.md").read_text(encoding="utf-8")
    check("world: character frontmatter world + type",
          'world: "Rowan\'s Reach"' in chtxt and "type: character" in chtxt, chtxt[:200])
    check("world: character backlink to hub", "[[Worlds/Rowan's Reach/_World|Rowan's Reach]]" in chtxt)
    check("world: character GM sections + macro resolved",
          "## Setting" in chtxt and "The Fenwood, where Rowan Vex keeps" in chtxt and "## Rules" in chtxt, chtxt)

    chap = chapter_files[0].read_text(encoding="utf-8")
    check("world: chapter carries world + path-qualified backlinks",
          'world: "Rowan\'s Reach"' in chap
          and "Part of [[Worlds/Rowan's Reach/_World|Rowan's Reach]]" in chap
          and "[[Worlds/Rowan's Reach/Characters/Rowan Vex|Rowan Vex]]" in chap, chap[:300])
    check("world: chapter has transcript", "**You:** I draw my blade." in chap)

    gx = (d / "_Galaxy.md").read_text(encoding="utf-8")
    check("world: galaxy index links the world", "[[Worlds/Rowan's Reach/_World|Rowan's Reach]]" in gx, gx)
    # a second world joins the galaxy index alongside the first
    worldvault.export_world(d, "Second Sphere", story_ids=[st["id"]])
    gx2 = (d / "_Galaxy.md").read_text(encoding="utf-8")
    check("world: galaxy lists multiple worlds",
          "Rowan's Reach/_World|Rowan's Reach]]" in gx2 and "Second Sphere/_World|Second Sphere]]" in gx2, gx2)

    # _dedupe_bases: a real "(2)" title must not collide with a generated disambiguator
    bases = [b for b, _ in worldvault._dedupe_bases(["Rowan", "Rowan", "Rowan (2)"])]
    check("world: dedupe bases stay filesystem-unique", len(set(bases)) == 3, str(bases))

    # colliding character names -> distinct note files, and chapter backlinks must
    # target the allocated base (not the raw name, which would point at the wrong note)
    ca = storage.save_character({"name": "Echo", "description": "first"})
    cb = storage.save_character({"name": "Echo", "description": "second"})
    s_a = storage.save_story({"title": "A tale", "character_id": ca["id"], "character_name": "Echo",
                              "messages": [{"role": "user", "content": "hi a"}]})
    s_b = storage.save_story({"title": "B tale", "character_id": cb["id"], "character_name": "Echo",
                              "messages": [{"role": "user", "content": "hi b"}]})
    d2 = Path(tempfile.mkdtemp(prefix="rp_collide_"))
    worldvault.export_world(d2, "Twin Echoes", story_ids=[s_a["id"], s_b["id"]])
    cdir = d2 / "Worlds" / "Twin Echoes"
    check("world: colliding char names get distinct notes",
          (cdir / "Characters" / "Echo.md").exists() and (cdir / "Characters" / "Echo (2).md").exists())
    # Verify each chapter backlinks to ITS OWN character's note, not merely that both
    # links exist: map character -> allocated base via its unique description, and
    # chapter -> text via its unique message, then check the pairing holds.
    def _link(base):
        return f"[[Worlds/Twin Echoes/Characters/{base}|Echo]]"
    ca_base = "Echo" if "first" in (cdir / "Characters" / "Echo.md").read_text(encoding="utf-8") else "Echo (2)"
    cb_base = "Echo (2)" if ca_base == "Echo" else "Echo"
    chaps = {}
    for p in (cdir / "Chapters").glob("*.md"):
        t = p.read_text(encoding="utf-8")
        chaps["A" if "hi a" in t else "B"] = t
    check("world: each chapter backlinks to its own character's note",
          _link(ca_base) in chaps.get("A", "") and _link(cb_base) in chaps.get("B", ""),
          f"A->{ca_base} B->{cb_base}; chapters={list(chaps)}")


def test_world_export_character_lore():
    """A world attached to the CHARACTERS (not the story) still exports its lore —
    the common setup, where the lorebook lives on the character card, not the story."""
    from app import worldvault
    book = storage.save_lorebook({"name": "Sky lore", "entries": [
        {"keys": ["ARGUS"], "content": "Cloaked old-world spy satellites, still in orbit."}]})
    ch = storage.save_character({"name": "VERA", "description": "Vault AI.",
                                 "lorebook_id": book["id"]})   # world attached to the character
    st = storage.save_story({"title": "Jungle, day one", "character_id": ch["id"],
                             "character_name": "VERA",   # NO story-level lorebook_id
                             "messages": [{"role": "user", "content": "I step into the light."}]})
    d = Path(tempfile.mkdtemp(prefix="rp_charlore_"))
    summary = worldvault.export_world(d, "Char Lore World", story_ids=[st["id"]])
    check("world: character-attached lorebook exports its lore", summary["lore"] == 1, str(summary))
    check("world: character lore note written",
          (d / "Worlds" / "Char Lore World" / "Lore" / "ARGUS.md").exists())


def test_world_export_idempotent_chapters():
    """Re-exporting the same story OVERWRITES its chapter note instead of piling
    up a new timestamped copy each time (filename is stable per story)."""
    from app import worldvault
    ch = storage.save_character({"name": "Rex", "description": "A ranger."})
    st = storage.save_story({"title": "Patrol", "character_id": ch["id"],
                             "character_name": "Rex",
                             "messages": [{"role": "user", "content": "I scout ahead."}]})
    d = Path(tempfile.mkdtemp(prefix="rp_idem_"))
    worldvault.export_world(d, "Border World", story_ids=[st["id"]])
    worldvault.export_world(d, "Border World", story_ids=[st["id"]])   # export again
    chapter_files = list((d / "Worlds" / "Border World" / "Chapters").glob("*.md"))
    check("world: re-export keeps ONE chapter note (no duplicates)",
          len(chapter_files) == 1, str([p.name for p in chapter_files]))


def test_starters():
    """Pre-made starters load as cards and instantiate a full playable story
    (character + optional world + seeded greeting), reusing on replay."""
    from app import starters
    cards = starters.list_starters()
    check("starters: several shipped", len(cards) >= 3)
    check("starters: cards carry id/title/genre + has_world flag",
          all(c.get("id") and c.get("title") and ("has_world" in c) for c in cards))
    sid = next((c["id"] for c in cards if c.get("has_world")), None)
    check("starters: a world-bearing starter exists", bool(sid))
    st = starters.instantiate(sid)
    check("starters: instantiate returns a saved story", bool(st) and bool(st.get("id")))
    check("starters: story seeded with an assistant greeting (swipe-shaped)",
          len(st.get("messages", [])) >= 1 and st["messages"][0]["role"] == "assistant"
          and bool(st["messages"][0].get("swipes")))
    ch = storage.get_character(st["character_id"])
    check("starters: character created", bool(ch))
    check("starters: world lorebook linked to the character", bool(ch.get("lorebook_id")))
    lb = storage.get_lorebook(ch["lorebook_id"]) if ch.get("lorebook_id") else None
    check("starters: world carries setting text", bool(lb) and bool(lb.get("setting")))
    st2 = starters.instantiate(sid)
    check("starters: replay makes a NEW story", st2["id"] != st["id"])
    check("starters: replay reuses the character (no duplicate)",
          sum(1 for c in storage.list_characters() if (c.get("name") or "") == (ch.get("name") or "")) == 1)
    # a starter that ships a player persona seeds it and selects it for the story
    pid = next((c["id"] for c in cards if (starters.get_starter(c["id"]) or {}).get("persona")), None)
    if pid:
        sp = starters.instantiate(pid)
        check("starters: persona-bearing starter sets story.persona_id", bool(sp.get("persona_id")))
        check("starters: seeded persona carries a description",
              bool((storage.get_persona(sp["persona_id"]) or {}).get("description")))
    check("starters: unknown id returns None", starters.instantiate("nope-nope-nope") is None)


def test_sharing():
    """The community sharing center: build a portable card payload, publish to the
    GLOBAL store, and clone it into another user's scope (deduped, isolated)."""
    from app import sharing, storage
    # Author builds a shareable payload from one of their characters + a world.
    with storage.using_scope("share_author"):
        book = storage.save_lorebook({"name": "Shared Realm", "setting": "A bright realm.",
                                      "rules": "Be kind.", "npcs": "The Warden.",
                                      "entries": [{"keys": ["realm"], "content": "A bright realm."}]})
        ch = storage.save_character({"name": "Lumen", "description": "A guide.",
                                     "greeting": "Hello!", "world": "Shared Realm",
                                     "lorebook_id": book["id"], "memories": [{"text": "secret"}]})
        storage.save_item({"name": "Lantern", "type": "Tool", "world": "Shared Realm"})
        payload = sharing.build_payload(ch["id"])
    check("sharing: payload bundles character + world + items",
          bool(payload["character"]) and bool(payload["world"]) and len(payload["items"]) == 1)
    check("sharing: payload drops id/lorebook_id/memories (no leakage)",
          all(k not in payload["character"] for k in ("id", "lorebook_id", "memories")))

    # Publish to the GLOBAL shared store.
    cid = storage.new_id()
    storage.shared_save("cards", cid, {"id": cid, "title": "Lumen", "author": "ava",
                                       "author_uid": "share_author", "payload": payload,
                                       "clones": 0, "hidden": False})
    check("sharing: card lands in the global store", bool(storage.shared_get("cards", cid)))
    check("sharing: global store is unscoped (visible without a scope)",
          any(c["id"] == cid for c in storage.shared_list("cards")))

    # A different user clones it into THEIR scope.
    with storage.using_scope("share_cloner"):
        created = sharing.clone_payload(storage.shared_get("cards", cid)["payload"])
        check("sharing: clone creates the character", bool(created) and created["name"] == "Lumen")
        check("sharing: clone brings the linked world", bool(created.get("lorebook_id")))
        check("sharing: clone brings the item",
              any(i["name"] == "Lantern" for i in storage.list_items()))
        # replay doesn't duplicate
        sharing.clone_payload(storage.shared_get("cards", cid)["payload"])
        check("sharing: re-clone doesn't duplicate the character",
              sum(1 for c in storage.list_characters() if c["name"] == "Lumen") == 1)

    # Isolation: the cloner's copy never appears in the author's scope.
    with storage.using_scope("share_author"):
        check("sharing: author scope unaffected by the clone",
              sum(1 for c in storage.list_characters() if c["name"] == "Lumen") == 1)
    check("sharing: delete removes the card", storage.shared_delete("cards", cid)
          and storage.shared_get("cards", cid) is None)


def test_tts_client():
    import app.tts as t
    os.environ.pop("RP_TTS_URL", None)
    check("tts: disabled when RP_TTS_URL unset", t.enabled() is False)
    check("tts: clamp trims whitespace", t.clamp_text("  hi  ") == "hi")
    check("tts: clamp caps length", len(t.clamp_text("x" * (t.MAX_TTS_CHARS + 500))) == t.MAX_TTS_CHARS)
    import asyncio
    refused = False
    try:
        asyncio.run(t.synthesize("hello"))
    except RuntimeError:
        refused = True
    check("tts: synthesize refuses when unconfigured", refused)


def test_llm_backend():
    from app import llm
    for k in ("RP_MODEL_BACKEND", "RP_EMBED_BACKEND", "RP_MONTHLY_TOKEN_CAP",
              "RP_OPENAI_SEND_EXTRA_SAMPLERS"):
        os.environ.pop(k, None)
    # backend selection
    check("llm: default backend ollama", llm.backend() == "ollama")
    os.environ["RP_MODEL_BACKEND"] = "openrouter"
    check("llm: openrouter -> openai backend", llm.backend() == "openai")
    check("llm: embed backend follows chat", llm.embed_backend() == "openai")
    os.environ["RP_EMBED_BACKEND"] = "ollama"
    check("llm: embed backend override (hybrid)", llm.embed_backend() == "ollama")
    os.environ.pop("RP_EMBED_BACKEND", None)
    os.environ.pop("RP_MODEL_BACKEND", None)
    # option translation: Ollama knobs -> OpenAI params (+ OpenRouter extras)
    opts = llm._openai_options({"temperature": 0.8, "top_p": 0.9, "num_predict": 200,
                                "min_p": 0.08, "top_k": 40, "repeat_penalty": 1.1,
                                "num_ctx": 8192, "keep_alive": "30m"})
    check("llm: translate temp/top_p/max_tokens",
          opts.get("temperature") == 0.8 and opts.get("top_p") == 0.9 and opts.get("max_tokens") == 200, str(opts))
    check("llm: translate extras (OpenRouter)",
          opts.get("min_p") == 0.08 and opts.get("top_k") == 40 and opts.get("repetition_penalty") == 1.1, str(opts))
    check("llm: drops non-API keys", "num_ctx" not in opts and "keep_alive" not in opts)
    os.environ["RP_OPENAI_SEND_EXTRA_SAMPLERS"] = "0"
    strict = llm._openai_options({"temperature": 0.7, "min_p": 0.08, "top_k": 40})
    check("llm: strict mode omits extras",
          "min_p" not in strict and "top_k" not in strict and strict.get("temperature") == 0.7, str(strict))
    os.environ.pop("RP_OPENAI_SEND_EXTRA_SAMPLERS", None)
    # spend cap: usage accounting + ceiling
    try:
        (storage.DATA / "usage.json").unlink()
    except OSError:
        pass
    check("llm: no cap by default", llm.cap() == 0 and llm.over_cap() is False)
    llm._record(10, 5)
    p, c = llm.usage_this_month()
    check("llm: usage recorded", p == 10 and c == 5, f"{p},{c}")
    os.environ["RP_MONTHLY_TOKEN_CAP"] = "10"
    check("llm: over_cap trips past ceiling", llm.over_cap() is True)
    os.environ["RP_MONTHLY_TOKEN_CAP"] = "100"
    check("llm: under cap ok", llm.over_cap() is False)
    os.environ.pop("RP_MONTHLY_TOKEN_CAP", None)
    # Ollama auth headers — reach YOUR OWN model over a secured tunnel
    for k in ("RP_OLLAMA_API_KEY", "RP_OLLAMA_HEADERS"):
        os.environ.pop(k, None)
    check("llm: no ollama headers by default", llm._ollama_headers() is None)
    os.environ["RP_OLLAMA_API_KEY"] = "secret"
    check("llm: ollama bearer header",
          (llm._ollama_headers() or {}).get("Authorization") == "Bearer secret")
    os.environ["RP_OLLAMA_HEADERS"] = "CF-Access-Client-Id: id1, CF-Access-Client-Secret: sec1"
    h = llm._ollama_headers() or {}
    check("llm: ollama custom headers parsed (+ bearer)",
          h.get("CF-Access-Client-Id") == "id1" and h.get("CF-Access-Client-Secret") == "sec1"
          and h.get("Authorization") == "Bearer secret", str(h))
    os.environ.pop("RP_OLLAMA_API_KEY", None)
    os.environ.pop("RP_OLLAMA_HEADERS", None)
    try:
        (storage.DATA / "usage.json").unlink()   # don't skew the integration cap test
    except OSError:
        pass


def test_storage_scope():
    # default (unscoped) layout is unchanged — writes stay flat under data/
    c0 = storage.save_character({"name": "Default Char", "description": "d"})
    check("scope: default write stays flat",
          storage.get_character(c0["id"]) is not None and storage.get_scope() is None)
    # scope to a user -> an isolated store (scope=<uid> in the db)
    tok = storage.set_scope("alice")
    try:
        ca = storage.save_character({"name": "Alice Char", "description": "a"})
        check("scope: scoped store can't read a flat doc", storage.get_character(c0["id"]) is None)
        check("scope: scoped read sees own doc", storage.get_character(ca["id"]) is not None)
        names = [c["name"] for c in storage.list_characters()]
        check("scope: scoped list is isolated",
              "Alice Char" in names and "Default Char" not in names, str(names))
    finally:
        storage.reset_scope(tok)
    names0 = [c["name"] for c in storage.list_characters()]
    check("scope: default list doesn't see scoped docs",
          "Default Char" in names0 and "Alice Char" not in names0, str(names0))
    # two users are isolated from each other, even at the same doc id
    with storage.using_scope("bob"):
        storage.save_story({"id": "scopestory", "title": "Bob story", "messages": []})
        check("scope: bob sees his story", storage.get_story("scopestory") is not None)
    with storage.using_scope("carol"):
        check("scope: carol can't see bob's story (same id)", storage.get_story("scopestory") is None)
    # vectors scope too
    with storage.using_scope("dave"):
        storage.save_vec("vx", {"model": "m", "chunks": [{"key": "k", "text": "t", "vec": [1.0]}]})
        check("scope: scoped vector isolated",
              storage.get_vec("vx") is not None
              and (storage.DATA / "users" / "dave" / "vectors" / "vx.json").exists())
    check("scope: default has no scoped vector", storage.get_vec("vx") is None)
    # an unsafe uid can't escape the store — it falls back to the flat layout
    tok2 = storage.set_scope("../evil")
    try:
        check("scope: unsafe uid -> no scope (no traversal)", storage.get_scope() is None)
    finally:
        storage.reset_scope(tok2)


def test_storage_migration():
    """A legacy install's per-document *.json tree imports cleanly into SQLite."""
    import json as _json
    import shutil as _shutil
    import tempfile as _tempfile
    from pathlib import Path as _Path
    orig = storage.DATA
    tmp = _Path(_tempfile.mkdtemp(prefix="rp_mig_"))
    try:
        # lay down a legacy JSON tree: flat doc, per-user doc, account doc, shared doc
        (tmp / "characters").mkdir(parents=True)
        (tmp / "characters" / "flatchar.json").write_text(_json.dumps({"id": "flatchar", "name": "Flat"}))
        (tmp / "users" / "u1" / "characters").mkdir(parents=True)
        (tmp / "users" / "u1" / "characters" / "uc.json").write_text(_json.dumps({"id": "uc", "name": "Scoped"}))
        (tmp / "_accounts" / "users").mkdir(parents=True)
        (tmp / "_accounts" / "users" / "abc123.json").write_text(_json.dumps({"id": "abc123", "username": "mig"}))
        (tmp / "_shared" / "cards").mkdir(parents=True)
        (tmp / "_shared" / "cards" / "card1.json").write_text(_json.dumps({"id": "card1", "title": "Shared"}))
        storage.use_data_dir(tmp)
        n = storage.migrate_json_to_sqlite()
        check("migrate: imported every legacy doc", n == 4, f"n={n}")
        check("migrate: flat character readable", (storage.get_character("flatchar") or {}).get("name") == "Flat")
        with storage.using_scope("u1"):
            check("migrate: per-user character readable + isolated",
                  (storage.get_character("uc") or {}).get("name") == "Scoped")
        check("migrate: scoped doc not visible unscoped", storage.get_character("uc") is None)
        check("migrate: account record readable", (storage.account_get("users", "abc123") or {}).get("username") == "mig")
        check("migrate: shared card readable", (storage.shared_get("cards", "card1") or {}).get("title") == "Shared")
        check("migrate: idempotent (second run imports nothing)", storage.migrate_json_to_sqlite() == 0)
    finally:
        storage.use_data_dir(orig)
        _shutil.rmtree(tmp, ignore_errors=True)


# ============================================================ integration test

_last_payload = {}
_fake_ctl = {"empty": False, "aux_calls": 0}


def _start_fake_ollama(port):
    from fastapi import FastAPI, Request
    from fastapi.responses import StreamingResponse, JSONResponse
    import uvicorn

    fake = FastAPI()

    @fake.get("/api/tags")
    async def tags():
        return {"models": [{"name": "mistral-nemo:12b"}]}

    @fake.get("/api/ps")
    async def ps():   # what's loaded in memory right now (the status card's asleep/running)
        return {"models": [{"name": "mistral-nemo:12b", "model": "mistral-nemo:12b"}]}

    @fake.post("/api/embed")
    async def embed(request: Request):
        body = await request.json()
        inp = body.get("input") or []
        vocab = ["dragon", "castle", "ship", "forest", "king", "market"]

        def vec(t):
            tl = t.lower()
            return [1.0 if w in tl else 0.0 for w in vocab] + [0.05]
        return {"embeddings": [vec(t) for t in inp]}

    @fake.get("/health")                                 # the stand-in voice server
    async def pod_health():
        h = _fake_ctl.get("pod_health", {"status": "ok", "stt": "whisper-test", "stt_loaded": True})
        return JSONResponse({"detail": "down"}, status_code=503) if h is None else h

    @fake.post("/transcribe")
    async def pod_transcribe(request: Request):
        if _fake_ctl.get("stt_status"):
            return JSONResponse({"detail": "no such route"}, status_code=_fake_ctl["stt_status"])
        _fake_ctl.setdefault("stt_seen", []).append({"body": await request.body(),
                                                     "params": dict(request.query_params)})
        return {"text": _fake_ctl.get("stt_text", "Hello from the call")}

    @fake.post("/push/{token}")
    async def push_in(token: str, request: Request):   # a stand-in push service (Web Push tests)
        _fake_ctl.setdefault("pushes", []).append({"token": token, "headers": dict(request.headers),
                                                    "body": await request.body()})
        code = 410 if token.startswith("gone") else 500 if token.startswith("flaky") else 201
        return JSONResponse({}, status_code=code)

    @fake.post("/api/chat")
    async def chat(request: Request):
        body = await request.json()
        if not body.get("stream"):  # non-streaming paths — don't record them
            _fake_ctl["aux_calls"] = _fake_ctl.get("aux_calls", 0) + 1   # memory / bond / goals / summaries
            sysmsg = (body.get("messages") or [{}])[0].get("content", "")
            if str((body.get("messages") or [{}])[-1].get("content", "")).startswith("[Check-in:"):
                _fake_ctl["checkin_req"] = body                 # a character reaching out
                return JSONResponse({"message": {"content": _fake_ctl.get("checkin_reply") or (
                    "Wren Ck: *A folded note slides under your door.* \"I kept the lantern lit by the window. "
                    "Come find me when the storm passes.\"")}, "done": True})
            if "You describe places for book-cover paintings" in sysmsg:   # the cover's place line
                _fake_ctl["cover_req"] = body
                return JSONResponse({"message": {"content": _fake_ctl.get("cover_scene") or (
                    "Scene: a lantern-lit inn on a rainy mountain road at night, a woman waving, "
                    "warm windows glowing, wet cobblestones")}, "done": True})
            if "You write captions for story paintings" in sysmsg:      # picture this moment, in English
                _fake_ctl["moment_req"] = body
                return JSONResponse({"message": {"content": _fake_ctl.get("moment_line") or (
                    "Caption: \"A woman in a red cloak waits in the falling ash at dusk.\"")}, "done": True})
            if "You draft characters for LANTERN" in sysmsg or "You help write characters for LANTERN" in sysmsg:
                _fake_ctl["creator_req"] = body                 # the creator: draft / one field
                if "You draft" in sysmsg:
                    return JSONResponse({"message": {"content": _fake_ctl.get("creator_draft") or json.dumps({
                        "name": "\"Caelan Vael\"", "tagline": "Tagline: Your devoted knight · protective, thoughtful",
                        "age": 31, "gender": "man", "pronouns": "he/him",
                        "appearance": "Tall, dark hair tied back, a scar through one brow.",
                        "description": "A displaced prince.", "personality": "Steady and dry.",
                        "scenario": "A rain-soaked inn.", "greetings": ["*He steps in.* \"There you are.\"",
                                                                      "", "*He looks up.* \"Late again.\"",
                                                                      "Three.", "Four."],
                        "tags": ["Fantasy", "#slow burn", "fantasy", "protective!"], "voice_hint": "\"Low, warm baritone.\"",
                        "avatar": "🛡️"})}, "done": True})
                return JSONResponse({"message": {"content": _fake_ctl.get("creator_field") or "Name: \"Ser Aldric\"."},
                                     "done": True})
            if "design characters" in sysmsg:   # character-generator path -> JSON
                return JSONResponse({"message": {"content": (
                    '{"name":"Ember","description":"A fire mage.","personality":"Bold.",'
                    '"scenario":"A ruined tower.","greeting":"*flames flicker* Hello."}')},
                    "done": True})
            if "memory archivist" in sysmsg:     # memory-extraction path -> JSON array
                return JSONResponse({"message": {"content":
                    '["Sam is a tired traveler.", "Aria runs the tavern on a rainy night."]'},
                    "done": True})
            if "track the emotional arc" in sysmsg:   # relationship-assessment path -> JSON object
                return JSONResponse({"message": {"content":
                    '{"affinity_delta": 8, "status": "budding trust", "mood": "Happy", "reason": "shared a warm moment"}'},
                    "done": True})
            if "objective tracker" in sysmsg:         # objective-assessment path -> JSON object
                return JSONResponse({"message": {"content": '{"completed": [1], "failed": []}'}, "done": True})
            return JSONResponse({"message": {"content": "- A thing happened."}, "done": True})
        _last_payload.clear()
        _last_payload.update(body)  # record only the streaming RP request

        async def gen():
            if _fake_ctl.get("empty"):   # simulate a failed/empty generation
                yield json.dumps({"message": {"content": ""}, "done": True,
                                  "prompt_eval_count": 5, "eval_count": 0}) + "\n"
                return
            said = _fake_ctl.get("reply")
            toks = [said[:len(said) // 2], said[len(said) // 2:]] if said else ["*She ", "smiles.* ", "\"Hello", " there.\""]
            for tok in toks:
                yield json.dumps({"message": {"content": tok}, "done": False}) + "\n"
            yield json.dumps({"message": {"content": ""}, "done": True,
                              "prompt_eval_count": 123, "eval_count": 45}) + "\n"
        return StreamingResponse(gen(), media_type="application/x-ndjson")

    # --- OpenAI-compatible surface (so the same server doubles as a cloud API) --
    def _assistant_content(messages):
        sysmsg = (messages or [{}])[0].get("content", "")
        if "design characters" in sysmsg:
            return ('{"name":"Ember","description":"A fire mage.","personality":"Bold.",'
                    '"scenario":"A ruined tower.","greeting":"*flames flicker* Hello."}')
        if "memory archivist" in sysmsg:
            return '["Sam is a tired traveler.", "Aria runs the tavern on a rainy night."]'
        if "track the emotional arc" in sysmsg:
            return '{"affinity_delta": 8, "status": "budding trust", "mood": "Happy", "reason": "x"}'
        if "objective tracker" in sysmsg:
            return '{"completed": [1], "failed": []}'
        return "- A thing happened."

    @fake.get("/v1/models")
    async def oai_models():
        return {"data": [{"id": "openrouter/test-model"}, {"id": "mistral-nemo:12b"}]}

    @fake.post("/v1/embeddings")
    async def oai_embed(request: Request):
        body = await request.json()
        inp = body.get("input") or []
        if isinstance(inp, str):
            inp = [inp]
        vocab = ["dragon", "castle", "ship", "forest", "king", "market"]

        def vec(t):
            tl = t.lower()
            return [1.0 if w in tl else 0.0 for w in vocab] + [0.05]
        return {"data": [{"embedding": vec(t)} for t in inp]}

    @fake.post("/v1/chat/completions")
    async def oai_chat(request: Request):
        body = await request.json()
        messages = body.get("messages") or []
        if not body.get("stream"):
            return JSONResponse({"choices": [{"message": {"content": _assistant_content(messages)}}],
                                 "usage": {"prompt_tokens": 7, "completion_tokens": 5}})
        _last_payload.clear()
        _last_payload.update(body)

        async def gen():
            for tok in ["*She ", "smiles.* ", "\"Hello", " there.\""]:
                yield "data: " + json.dumps({"choices": [{"delta": {"content": tok}}]}) + "\n\n"
            yield "data: " + json.dumps({"choices": [{"delta": {}}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 4}}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    config = uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    # wait for readiness
    import httpx
    for _ in range(50):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/tags", timeout=0.5).status_code == 200:
                return server
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("fake ollama did not start")


def test_integration():
    port = 11577
    _start_fake_ollama(port)

    import app.main as main
    main.OLLAMA_URL = f"http://127.0.0.1:{port}"
    from fastapi.testclient import TestClient
    client = TestClient(main.app)

    # models
    r = client.get("/api/models")
    check("api: models ok", r.json()["ok"] and "mistral-nemo:12b" in r.json()["models"])
    check("api: models report what's loaded (status card: running vs asleep)",
          r.json().get("loaded") == ["mistral-nemo:12b"], str(r.json()))

    # token auth: when API_TOKEN is set, /api requires it; the page still loads
    main.API_TOKEN = "secret123"
    check("auth: /api without token -> 401", client.get("/api/models").status_code == 401)
    check("auth: /api with header token -> ok", client.get("/api/models", headers={"X-RP-Token": "secret123"}).json()["ok"])
    check("auth: /api with query token -> ok", client.get("/api/models?token=secret123").json()["ok"])
    check("auth: page loads without token", client.get("/").status_code == 200)
    main.API_TOKEN = ""

    # character + story
    char = client.post("/api/characters", json={"name": "Aria", "description": "Tavern keeper.",
                                                 "personality": "Warm.", "scenario": "Rainy night.",
                                                 "greeting": "Welcome in."}).json()
    story = client.post("/api/stories", json={"title": "Test", "character_id": char["id"],
                                              "character_name": "Aria", "model": "mistral-nemo:12b",
                                              "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
    check("api: story seeds greeting swipe", story["messages"][0].get("swipes") == ["Welcome in."])

    # chat send (streaming)
    r = client.post("/api/chat", json={"story_id": story["id"], "action": "send",
                                        "user_message": "I sit by the fire."})
    body = r.text
    tokens = [json.loads(l[6:]) for l in body.splitlines() if l.startswith("data: ")]
    text = "".join(t.get("token", "") for t in tokens)
    done = [t for t in tokens if t.get("done")]
    check("api: streamed tokens", "Hello there." in text, text)
    check("api: P0 num_ctx sent to ollama", _last_payload.get("options", {}).get("num_ctx") == DEFAULTS["num_ctx"],
          str(_last_payload.get("options")))
    check("api: min_p sent to ollama", _last_payload.get("options", {}).get("min_p") == 0.08)
    check("api: real token counts returned", done and done[0].get("prompt_tokens") == 123)

    # --- model lock: RP_MODEL pins the roleplay model server-side --------------
    os.environ["RP_MODEL"] = "my-roleplayer"
    try:
        ms = client.get("/api/models").json()
        check("api: lock exposes only the pinned model",
              ms.get("models") == ["my-roleplayer"] and ms.get("locked") == "my-roleplayer", str(ms))
        check("api: presets resolve to the pinned model",
              client.get("/api/presets?model=something-else").json().get("model") == "my-roleplayer")
        # a story that stored a DIFFERENT model must still generate with the pinned one
        lk = client.post("/api/stories", json={"title": "Locked", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "hi"}]}).json()
        client.post("/api/chat", json={"story_id": lk["id"], "action": "send", "user_message": "hello"})
        check("api: pinned model reaches Ollama, not the story's stored model",
              _last_payload.get("model") == "my-roleplayer", str(_last_payload.get("model")))
    finally:
        os.environ["RP_MODEL"] = ""

    # server persisted both turns
    story2 = client.get(f"/api/stories/{story['id']}").json()
    roles = [m["role"] for m in story2["messages"]]
    check("api: server persisted user+assistant", roles == ["assistant", "user", "assistant"], str(roles))
    check("api: assistant stored clean", story2["messages"][-1]["content"] == "*She smiles.* \"Hello there.\"")

    # swipe -> adds an alternate
    client.post("/api/chat", json={"story_id": story["id"], "action": "swipe"})
    story3 = client.get(f"/api/stories/{story['id']}").json()
    check("api: swipe adds alternate", len(story3["messages"][-1]["swipes"]) == 2,
          str(len(story3["messages"][-1]["swipes"])))

    # regenerate -> replaces last assistant (count stays at 3)
    client.post("/api/chat", json={"story_id": story["id"], "action": "regenerate"})
    story4 = client.get(f"/api/stories/{story['id']}").json()
    check("api: regenerate keeps length", len(story4["messages"]) == 3, str(len(story4["messages"])))

    # regenerate FAILURE must NOT lose the previous reply (data-loss fix)
    prior = client.get(f"/api/stories/{story['id']}").json()["messages"][-1]["content"]
    _fake_ctl["empty"] = True
    client.post("/api/chat", json={"story_id": story["id"], "action": "regenerate"})
    after = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("api: failed regenerate preserves prior reply", len(after) == 3 and after[-1]["content"] == prior, f"len={len(after)}")
    # send FAILURE must NOT persist an orphan user turn (deferred-commit fix)
    client.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "doomed line"})
    after2 = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("api: failed send leaves no orphan user turn", len(after2) == 3, f"len={len(after2)}")
    _fake_ctl["empty"] = False
    r_big = client.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "x" * 100001})
    check("api: oversized message rejected", "too long" in r_big.text)

    # --- step 3: out-of-character turns ---------------------------------------
    n_before = len(client.get(f"/api/stories/{story['id']}").json()["messages"])
    aux0 = _fake_ctl["aux_calls"]
    client.post("/api/chat", json={"story_id": story["id"], "action": "send",
                                   "user_message": "Can we slow the pacing down a little?", "ooc": True})
    sysmsgs = [m["content"] for m in _last_payload.get("messages", []) if m.get("role") == "system"]
    check("ooc: the reply is asked for out of character", "OUT OF CHARACTER" in (sysmsgs[-1] if sysmsgs else ""),
          (sysmsgs[-1] if sysmsgs else "")[:120])
    om = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("ooc: user line and reply are both marked ooc",
          len(om) == n_before + 2 and om[-2].get("ooc") is True and om[-1].get("ooc") is True
          and om[-1]["role"] == "assistant", str([(m["role"], m.get("ooc")) for m in om[-3:]]))
    check("ooc: memory / bond / goals / summaries skip OOC turns", _fake_ctl["aux_calls"] == aux0,
          f"{_fake_ctl['aux_calls'] - aux0} extra calls")
    client.post("/api/chat", json={"story_id": story["id"], "action": "regenerate"})
    rm = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("ooc: regenerating an OOC reply stays OOC", rm[-1].get("ooc") is True and
          "OUT OF CHARACTER" in ([m["content"] for m in _last_payload["messages"] if m["role"] == "system"] or [""])[-1])
    client.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "*I nod and lean back.*"})
    hist = _last_payload.get("messages", [])
    check("ooc: later prompts mark the OOC lines", any(m["role"] == "user" and m["content"].startswith("(OOC) Can we slow")
                                                       for m in hist), str([m["content"][:30] for m in hist[-6:]]))
    check("ooc: an in-character send is in character again",
          not any("OUT OF CHARACTER" in m["content"] for m in hist if m["role"] == "system"))
    from app import chapters as _chap
    md = _chap.chapter_markdown(client.get(f"/api/stories/{story['id']}").json(), None)
    check("ooc: chapter exports leave OOC talk out", "slow the pacing" not in md)

    # --- step 3: Stop keeps the partial reply ---------------------------------
    k0 = client.get(f"/api/stories/{story['id']}").json()["messages"]
    kr = client.post(f"/api/stories/{story['id']}/keep", json={"action": "send", "user_message": "I open the door.",
                                                               "text": "*The hinges groan as"})
    km = kr.json()["messages"] if kr.status_code == 200 else []
    check("keep: a stopped send keeps the line and the partial reply",
          len(km) == len(k0) + 2 and km[-2]["content"] == "I open the door." and km[-1]["content"] == "*The hinges groan as",
          str(kr.status_code))
    again = client.post(f"/api/stories/{story['id']}/keep", json={"action": "send", "user_message": "I open the door.",
                                                                  "text": "*The hinges groan as"}).json()["messages"]
    check("keep: a reply that already finished isn't duplicated", len(again) == len(km))
    client.post(f"/api/stories/{story['id']}/keep", json={"action": "continue", "text": "the door swings wide.*"})
    cm = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("keep: a stopped continue appends", cm[-1]["content"] == "*The hinges groan as the door swings wide.*", cm[-1]["content"])
    client.post(f"/api/stories/{story['id']}/keep", json={"action": "swipe", "text": "*Dust drifts down."})
    sm = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("keep: a stopped swipe adds a version", sm[-1]["content"] == "*Dust drifts down." and len(sm[-1].get("swipes", [])) == 2
          and sm[-1].get("swipe_id") == 1, str(sm[-1].get("swipes")))
    client.post(f"/api/stories/{story['id']}/keep", json={"action": "regenerate", "text": "*Silence answers."})
    rgm = client.get(f"/api/stories/{story['id']}").json()["messages"]
    check("keep: a stopped regenerate replaces the reply", rgm[-1]["content"] == "*Silence answers." and len(rgm) == len(sm))
    check("keep: nothing to keep is refused",
          client.post(f"/api/stories/{story['id']}/keep", json={"action": "send", "user_message": "x", "text": "  "}).status_code == 400)

    # --- step 4: the story list carries what the library filters by ---------
    client.put(f"/api/stories/{story['id']}/meta", json={"world": "Eldermoor"})
    summ = next((x for x in client.get("/api/stories").json() if x["id"] == story["id"]), {})
    check("library: story summaries include world / lorebook / members",
          summ.get("world") == "Eldermoor" and "lorebook_id" in summ and summ.get("member_ids") == [], str(summ)[:200])
    client.put(f"/api/stories/{story['id']}/meta", json={"world": ""})

    # --- step 4: duplicate a character (its own portrait file) ---------------
    dsrc = client.post("/api/characters", json={"name": "Wren", "age": "30", "description": "A cartographer.",
                                                "greeting": "Hello."}).json()
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
    client.post(f"/api/characters/{dsrc['id']}/avatar", json={"data_b64": png, "ext": "png"})
    client.post(f"/api/characters/{dsrc['id']}/memories", json={"text": "Wren maps the northern coast."})
    dup = client.post(f"/api/characters/{dsrc['id']}/duplicate")
    dj = dup.json() if dup.status_code == 200 else {}
    check("duplicate: a new card named '(copy)'", dup.status_code == 200 and dj.get("id") != dsrc["id"]
          and dj.get("name") == "Wren (copy)" and dj.get("description") == "A cartographer.", str(dup.status_code))
    check("duplicate: its own portrait file", (dj.get("avatar_image") or "").startswith(f"/avatars/{dj.get('id')}.")
          and client.get(dj.get("avatar_image") or "/nope").status_code == 200, dj.get("avatar_image"))
    check("duplicate: memories and pins stay with the original", not dj.get("memories") and not dj.get("pinned"))
    client.delete(f"/api/characters/{dsrc['id']}/avatar")
    check("duplicate: clearing the original's portrait leaves the copy's",
          client.get(dj.get("avatar_image") or "/nope").status_code == 200)
    check("duplicate: unknown character is 404", client.post("/api/characters/nope/duplicate").status_code == 404)

    # --- step 3: the story's own lines and veils ------------------------------
    client.put(f"/api/stories/{story['id']}/meta", json={"lines": "Spiders\n- gore", "veils": "graphic violence"})
    client.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "We walk on."})
    lim = [m["content"] for m in _last_payload.get("messages", []) if "STORY LIMITS" in m.get("content", "")]
    check("limits: lines and veils reach the model every turn",
          bool(lim) and "Spiders; gore" in lim[0] and "graphic violence" in lim[0] and "[fade to black]" in lim[0],
          lim[0][:200] if lim else "missing")
    too_long = client.put(f"/api/stories/{story['id']}/meta", json={"lines": "x" * 2100})
    check("limits: oversized limits are refused", too_long.status_code == 400, str(too_long.status_code))
    client.put(f"/api/stories/{story['id']}/meta", json={"lines": "", "veils": ""})
    client.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "And on."})
    check("limits: cleared limits stop being sent",
          not any("STORY LIMITS" in m.get("content", "") for m in _last_payload.get("messages", [])))
    from app import context as _ctx
    check("limits: items are cleaned and de-duplicated",
          _ctx.limit_items("- Spiders\n; spiders;  • gore \n\n") == ["Spiders", "gore"],
          str(_ctx.limit_items("- Spiders\n; spiders;  • gore \n\n")))

    # export with a non-ASCII name must not 500 (Latin-1 header fix)
    jp = client.post("/api/characters", json={"name": "ゼロ丸", "description": "d", "greeting": "hi"}).json()
    ex = client.get(f"/api/characters/{jp['id']}/export")
    check("api: export non-ASCII name ok", ex.status_code == 200 and ex.json()["data"]["name"] == "ゼロ丸", str(ex.status_code))

    # persona can be set and then CLEARED via explicit null (exclude_unset fix)
    pz = client.post("/api/personas", json={"name": "Zed"}).json()
    client.put(f"/api/stories/{story['id']}/meta", json={"persona_id": pz["id"]})
    check("api: persona set", client.get(f"/api/stories/{story['id']}").json().get("persona_id") == pz["id"])
    client.put(f"/api/stories/{story['id']}/meta", json={"persona_id": None})
    check("api: persona cleared via null", client.get(f"/api/stories/{story['id']}").json().get("persona_id") is None)

    # edit message
    r = client.put(f"/api/stories/{story['id']}/message/1", json={"content": "I warm my hands."})
    check("api: edit message", client.get(f"/api/stories/{story['id']}").json()["messages"][1]["content"] == "I warm my hands.")

    # debug prompt
    dbg = client.get(f"/api/debug/prompt?story_id={story['id']}").json()
    check("api: debug prompt assembles", dbg["messages"][0]["role"] == "system" and dbg["debug"]["num_ctx"] == DEFAULTS["num_ctx"])

    # import a PNG card
    png = _make_png_with_card({"spec": "chara_card_v2", "data": {"name": "Imported", "first_mes": "hi", "description": "d"}})
    imp = client.post("/api/characters/import", json={"filename": "x.png",
                                                      "data_b64": base64.b64encode(png).decode()}).json()
    check("api: import PNG card", imp["name"] == "Imported" and imp["greeting"] == "hi")
    check("api: import sets avatar from PNG", imp.get("avatar_image") == f"/avatars/{imp['id']}.png")

    # avatar upload + serve
    av = client.post(f"/api/characters/{char['id']}/avatar",
                     json={"data_b64": base64.b64encode(png).decode(), "ext": "png"}).json()
    check("api: avatar set", av.get("avatar_image") == f"/avatars/{char['id']}.png")
    check("api: avatar served", client.get(av["avatar_image"]).status_code == 200)

    # --- text to speech (cloned voices via the GPU pod) ---------------------
    os.environ.pop("RP_TTS_URL", None)
    check("api: tts status disabled when unset", client.get("/api/tts/status").json() == {"enabled": False, "calls": False})
    check("api: tts synth 503 when not configured", client.post("/api/tts", json={"text": "hi"}).status_code == 503)

    fake_clip = base64.b64encode(b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 2000).decode()
    vz = client.post(f"/api/characters/{char['id']}/voice", json={"data_b64": fake_clip, "ext": "wav"}).json()
    check("api: voice sample set", vz.get("voice_sample") == f"/voices/{char['id']}.wav")
    check("api: voice sample served", client.get(vz["voice_sample"]).status_code == 200)
    check("api: voice upload rejects tiny clip",
          client.post(f"/api/characters/{char['id']}/voice",
                      json={"data_b64": base64.b64encode(b'x').decode(), "ext": "wav"}).status_code == 400)
    check("api: voice upload rejects bad ext",
          client.post(f"/api/characters/{char['id']}/voice",
                      json={"data_b64": fake_clip, "ext": "exe"}).status_code == 400)

    # With a mock pod: synth returns WAV and passes text (incl. NSFW) through VERBATIM.
    os.environ["RP_TTS_URL"] = "http://127.0.0.1:9/fake"
    _seen = {}
    async def _fake_synth(text, ref_bytes=None, ref_ext="", exaggeration=None, cfg_weight=None, language=None):
        _seen["text"] = text
        _seen["language"] = language
        _seen["ref_len"] = len(ref_bytes or b"")
        _seen["ref_ext"] = ref_ext
        return b"RIFF" + b"\x00" * 64 + b"WAVEfakeaudio"
    _real_synth = main.tts.synthesize
    main.tts.synthesize = _fake_synth
    try:
        check("api: tts status enabled when configured", client.get("/api/tts/status").json() == {"enabled": True, "calls": True})
        spicy = "She pulled him down and the rest was all heat and ragged breath."
        rr = client.post("/api/tts", json={"text": spicy, "character_id": char["id"]})
        check("api: tts returns wav audio",
              rr.status_code == 200 and rr.headers.get("content-type", "").startswith("audio/wav")
              and rr.content[:4] == b"RIFF")
        check("api: tts passes NSFW text through unmodified", _seen.get("text") == spicy)
        check("api: tts sent the character's cloned-voice ref",
              _seen.get("ref_len", 0) > 1000 and _seen.get("ref_ext") == "wav")
        check("api: tts speaks English unless the story is in another language", _seen.get("language") is None)
        client.post("/api/tts", json={"text": "Hola, viajera.", "character_id": char["id"], "language": "es"})
        check("languages: read-aloud asks the voice server for the story's language", _seen.get("language") == "es")
        client.post("/api/tts", json={"text": "Hi.", "character_id": char["id"], "language": "klingon"})
        check("languages: ...and never passes on a language it doesn't know", _seen.get("language") is None)
        rr2 = client.post("/api/tts", json={"text": "plain line", "character_id": imp["id"]})
        check("api: tts works without a per-character sample",
              rr2.status_code == 200 and _seen.get("ref_len") == 0)
    finally:
        main.tts.synthesize = _real_synth
        os.environ.pop("RP_TTS_URL", None)

    cv = client.delete(f"/api/characters/{char['id']}/voice").json()
    check("api: voice sample cleared",
          cv.get("voice_sample") is None and client.get(vz["voice_sample"]).status_code == 404)

    # --- voice library (named, reusable voices) -----------------------------
    v1 = client.post("/api/voices", json={"data_b64": fake_clip, "ext": "wav", "name": "Gravelly man"}).json()
    check("api: voice created", v1.get("name") == "Gravelly man" and v1.get("file") == f"/voices/{v1['id']}.wav")
    check("api: voice clip served", client.get(v1["file"]).status_code == 200)
    check("api: voices listed", any(x["id"] == v1["id"] for x in client.get("/api/voices").json()))
    check("api: voice create rejects tiny clip",
          client.post("/api/voices", json={"data_b64": base64.b64encode(b'x').decode(), "ext": "wav", "name": "x"}).status_code == 400)

    client.put(f"/api/characters/{char['id']}", json={"name": "Aria", "voice_id": v1["id"]})
    os.environ["RP_TTS_URL"] = "http://127.0.0.1:9/fake"
    seen2 = {}
    async def _fake2(text, ref_bytes=None, ref_ext="", exaggeration=None, cfg_weight=None, language=None):
        seen2["len"] = len(ref_bytes or b""); seen2["ext"] = ref_ext
        return b"RIFF" + b"\x00" * 16 + b"WAVE"
    _real2 = main.tts.synthesize
    main.tts.synthesize = _fake2
    try:
        client.post("/api/tts", json={"text": "hi", "character_id": char["id"]})
        check("api: tts uses the character's library voice", seen2.get("len", 0) > 1000 and seen2.get("ext") == "wav")
        seen2.clear()
        client.post("/api/tts", json={"text": "hi", "voice_id": v1["id"]})
        check("api: tts preview uses the given voice_id", seen2.get("len", 0) > 1000)
        # default voice: a second voice marked default; a character with no pick uses it
        v2 = client.post("/api/voices", json={"data_b64": fake_clip, "ext": "wav", "name": "Warm woman"}).json()
        client.put(f"/api/voices/{v2['id']}", json={"default": True})
        defaults = [x for x in client.get("/api/voices").json() if x.get("default")]
        check("api: exactly one default voice", len(defaults) == 1 and defaults[0]["id"] == v2["id"])
        plain = client.post("/api/characters", json={"name": "NoVoice"}).json()
        seen2.clear()
        client.post("/api/tts", json={"text": "hi", "character_id": plain["id"]})
        check("api: tts falls back to the default voice when a character has none", seen2.get("len", 0) > 1000)
    finally:
        main.tts.synthesize = _real2
        os.environ.pop("RP_TTS_URL", None)

    client.put(f"/api/voices/{v1['id']}", json={"name": "Deke"})
    check("api: voice renamed",
          next(x for x in client.get("/api/voices").json() if x["id"] == v1["id"])["name"] == "Deke")
    check("api: voice deleted + clip removed",
          client.delete(f"/api/voices/{v1['id']}").status_code == 200
          and client.get(v1["file"]).status_code == 404
          and not any(x["id"] == v1["id"] for x in client.get("/api/voices").json()))

    # story export -> re-import UPDATES in place (same id), not a duplicate
    exp = client.get(f"/api/stories/{story['id']}/export")
    check("api: story export ok", exp.status_code == 200 and "messages" in exp.json())
    imp_story = client.post("/api/stories/import",
                            json={"filename": "s.json", "data_b64": base64.b64encode(exp.content).decode()}).json()
    check("api: re-import updates the existing story in place (same id, messages kept)",
          imp_story["id"] == story["id"] and len(imp_story["messages"]) == len(exp.json()["messages"]))
    # a story whose id isn't in this scope imports as a fresh record (no overwrite)
    foreign = dict(exp.json()); foreign["id"] = "zzzzForeign01"
    imp2 = client.post("/api/stories/import", json={"filename": "f.json",
          "data_b64": base64.b64encode(json.dumps(foreign).encode()).decode()}).json()
    check("api: import mints a fresh id when the id is unknown to this scope",
          imp2["id"] != "zzzzForeign01" and imp2["id"] != story["id"])
    bad = base64.b64encode(json.dumps({"title": "x", "messages": [{"role": "user", "content": "ok"}, "nope"]}).encode()).decode()
    check("api: import rejects malformed messages",
          client.post("/api/stories/import", json={"filename": "b.json", "data_b64": bad}).status_code == 400)

    # full backup zip
    bk = client.get("/api/backup")
    check("api: backup zip", bk.status_code == 200 and bk.content[:2] == b"PK")

    # RAG end-to-end (via the fake /api/embed): a distinctive older moment is recalled
    big = [{"role": "assistant", "content": "A fearsome DRAGON guards the castle hoard."}]
    for i in range(20):
        big.append({"role": "user", "content": f"we visit the market, day {i}"})
        big.append({"role": "assistant", "content": f"the day is calm, {i}"})
    rstory = client.post("/api/stories", json={"title": "RAG", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b", "messages": big}).json()
    # RAG recall is ALWAYS on now — built in, no per-story toggle.
    client.put(f"/api/stories/{rstory['id']}/meta", json={"settings": {"embed_model": "fake-embed"}})
    client.post("/api/chat", json={"story_id": rstory["id"], "action": "send", "user_message": "tell me about the dragon"})
    sent = " ".join(m.get("content", "") for m in _last_payload.get("messages", []))
    check("api: RAG recall is always on and injects a relevant earlier moment",
          "Relevant earlier moments" in sent and "DRAGON" in sent, sent[:120])
    # the old rag_enabled=false switch is gone: a stored `false` must NOT suppress recall
    client.put(f"/api/stories/{rstory['id']}/meta", json={"settings": {"rag_enabled": False, "embed_model": "fake-embed"}})
    client.post("/api/chat", json={"story_id": rstory["id"], "action": "send", "user_message": "tell me about the dragon again"})
    sent_off = " ".join(m.get("content", "") for m in _last_payload.get("messages", []))
    check("api: rag_enabled=false no longer disables recall (permanent)",
          "Relevant earlier moments" in sent_off, sent_off[:120])

    # group scene: attribution + roster + routing
    bob = client.post("/api/characters", json={"name": "Bob", "description": "A bard.", "greeting": "Hi, I'm Bob."}).json()
    gstory = client.post("/api/stories", json={
        "title": "Group", "member_ids": [char["id"], bob["id"]], "character_name": "Group",
        "model": "mistral-nemo:12b",
        "messages": [{"role": "assistant", "content": "Hi, I'm Bob.", "char_id": bob["id"], "name": "Bob", "swipes": ["Hi, I'm Bob."], "swipe_id": 0}],
    }).json()
    check("api: group story keeps members", gstory.get("member_ids") == [char["id"], bob["id"]])
    client.post("/api/chat", json={"story_id": gstory["id"], "action": "send", "user_message": "Hey Bob, what's your tale?"})
    last = client.get(f"/api/stories/{gstory['id']}").json()["messages"][-1]
    check("api: group mention routes to named member", last.get("char_id") == bob["id"] and last.get("name") == "Bob", str(last.get("name")))
    sysmsg = next((m["content"] for m in _last_payload.get("messages", []) if m["role"] == "system"), "")
    check("api: group roster in system prompt", "[GROUP SCENE]" in sysmsg and "Bob" in sysmsg)
    client.post("/api/chat", json={"story_id": gstory["id"], "action": "group_speak", "char_id": char["id"]})
    check("api: group_speak routes to chosen member",
          client.get(f"/api/stories/{gstory['id']}").json()["messages"][-1].get("char_id") == char["id"])
    before = client.get(f"/api/stories/{gstory['id']}").json()["messages"][-1]
    client.post("/api/chat", json={"story_id": gstory["id"], "action": "swipe"})
    after = client.get(f"/api/stories/{gstory['id']}").json()["messages"][-1]
    check("api: group swipe keeps attribution + adds alternate",
          after.get("char_id") == before.get("char_id") and len(after["swipes"]) == len(before["swipes"]) + 1)

    # persona
    p = client.post("/api/personas", json={"name": "Sam", "description": "A traveler."}).json()
    check("api: persona created", p["id"] and p["name"] == "Sam")

    # delete-from truncation
    client.delete(f"/api/stories/{story['id']}/message/1")
    check("api: truncate", len(client.get(f"/api/stories/{story['id']}").json()["messages"]) == 1)

    # --- new features -------------------------------------------------------
    istory = client.post("/api/stories", json={
        "title": "Imp", "character_id": char["id"], "character_name": "Aria",
        "model": "mistral-nemo:12b",
        "messages": [{"role": "assistant", "content": "Welcome in."},
                     {"role": "user", "content": "I nod."}]}).json()

    # impersonate: returns a drafted user line and persists NOTHING
    before = len(client.get(f"/api/stories/{istory['id']}").json()["messages"])
    r = client.post("/api/chat", json={"story_id": istory["id"], "action": "impersonate"})
    itoks = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    idone = [t for t in itoks if t.get("done")]
    check("api: impersonate returns a draft",
          bool(idone) and idone[0].get("impersonate") and "Hello there." in idone[0].get("text", ""),
          r.text[:160])
    after = len(client.get(f"/api/stories/{istory['id']}").json()["messages"])
    check("api: impersonate persists nothing", after == before, f"{before}->{after}")

    # guided regenerate: a one-off director's note steers THIS turn — it reaches
    # the model as a final system line but is never written to the story.
    client.post("/api/chat", json={"story_id": istory["id"], "action": "regenerate",
                                   "note": "make it colder and shorter"})
    note_sys = "\n".join(m.get("content", "") for m in _last_payload.get("messages", []) if m["role"] == "system")
    check("api: director's note reaches the model",
          "Director's note" in note_sys and "colder and shorter" in note_sys, note_sys[-160:])
    saved = client.get(f"/api/stories/{istory['id']}").json()
    check("api: director's note not persisted",
          not any("Director's note" in (m.get("content") or "") for m in saved["messages"]))

    # anti-slop ban list flows story.settings -> effective_settings -> prompt
    client.put(f"/api/stories/{istory['id']}/meta", json={"settings": {"ban_phrases": "mischievous glint"}})
    client.post("/api/chat", json={"story_id": istory["id"], "action": "regenerate"})
    ban_sys = "\n".join(m.get("content", "") for m in _last_payload.get("messages", []) if m["role"] == "system")
    check("api: ban_phrases flow via story settings",
          "Banned words and phrases" in ban_sys and "mischievous glint" in ban_sys, ban_sys[-160:])

    # per-character default sampler settings: the character's default applies,
    # and an explicit story setting still overrides it.
    dc = client.post("/api/characters", json={"name": "Dee", "description": "d", "greeting": "hi",
                                              "default_settings": {"temperature": 0.4, "bogus": 1}}).json()
    check("api: character stores default_settings", dc.get("default_settings", {}).get("temperature") == 0.4)
    dstory = client.post("/api/stories", json={"title": "D", "character_id": dc["id"], "character_name": "Dee",
                                               "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "hi"},
                                                            {"role": "user", "content": "yo"}]}).json()
    client.post("/api/chat", json={"story_id": dstory["id"], "action": "regenerate"})
    check("api: character default temperature applied",
          _last_payload.get("options", {}).get("temperature") == 0.4, str(_last_payload.get("options")))
    client.put(f"/api/stories/{dstory['id']}/meta", json={"settings": {"temperature": 1.3}})
    client.post("/api/chat", json={"story_id": dstory["id"], "action": "regenerate"})
    check("api: story setting overrides character default",
          _last_payload.get("options", {}).get("temperature") == 1.3, str(_last_payload.get("options")))

    # sampler presets (named generation-setting bundles): CRUD + field filtering
    sp = client.post("/api/sampler_presets",
                     json={"name": "Spicy", "settings": {"temperature": 1.4, "bogus": 9, "model": "x"}}).json()
    check("api: sampler preset created + filtered",
          bool(sp["id"]) and sp["settings"].get("temperature") == 1.4
          and "bogus" not in sp["settings"] and "model" not in sp["settings"], str(sp.get("settings")))
    check("api: sampler preset listed", any(p["id"] == sp["id"] for p in client.get("/api/sampler_presets").json()))
    up = client.put(f"/api/sampler_presets/{sp['id']}",
                    json={"name": "Spicy2", "settings": {"temperature": 1.5}}).json()
    check("api: sampler preset updated", up["name"] == "Spicy2" and up["settings"]["temperature"] == 1.5)
    check("api: sampler preset deleted", client.delete(f"/api/sampler_presets/{sp['id']}").json().get("ok"))
    check("api: sampler preset gone",
          not any(p["id"] == sp["id"] for p in client.get("/api/sampler_presets").json()))

    # chat branching: snapshot a timeline, diverge, restore it (non-destructively)
    bstory = client.post("/api/stories", json={"title": "Branch", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "start"},
                                                            {"role": "user", "content": "u1"}]}).json()
    bsave = client.post(f"/api/stories/{bstory['id']}/branches", json={"name": "Path A"}).json()
    check("api: branch saved", bsave.get("ok") and bsave["branch"]["turns"] == 2 and bsave["branch"]["name"] == "Path A")
    bid = bsave["branch"]["id"]
    client.post("/api/chat", json={"story_id": bstory["id"], "action": "send", "user_message": "u2"})
    after = client.get(f"/api/stories/{bstory['id']}").json()
    check("api: timeline diverged", len(after["messages"]) == 4, str(len(after["messages"])))
    check("api: get_story returns branch meta, not bodies",
          bool(after.get("branches")) and "messages" not in after["branches"][0]
          and after["branches"][0]["turns"] == 2, str(after.get("branches")))
    restored = client.post(f"/api/stories/{bstory['id']}/branches/{bid}/restore").json()
    check("api: restore swaps the live timeline",
          len(restored["messages"]) == 2 and restored["messages"][-1]["content"] == "u1", str(len(restored["messages"])))
    names = [b["name"] for b in client.get(f"/api/stories/{bstory['id']}/branches").json()]
    check("api: restore auto-saves the prior timeline", any("Before restore" in n for n in names), str(names))
    check("api: branch listed", any(b["id"] == bid for b in client.get(f"/api/stories/{bstory['id']}/branches").json()))
    check("api: branch deleted", client.delete(f"/api/stories/{bstory['id']}/branches/{bid}").json().get("ok"))
    check("api: branch gone",
          not any(b["id"] == bid for b in client.get(f"/api/stories/{bstory['id']}/branches").json()))
    # export keeps full branch bodies (so re-import restores them)
    bexp = client.get(f"/api/stories/{bstory['id']}/export").json()
    check("api: export preserves full branch bodies",
          bool(bexp.get("branches")) and isinstance(bexp["branches"][0].get("messages"), list),
          str(type(bexp.get("branches"))))

    # character generator: a concept -> drafted card fields
    gj = client.post("/api/generate_character",
                     json={"concept": "a fire mage", "model": "mistral-nemo:12b"}).json()
    check("api: generate_character returns fields",
          gj.get("ok") and gj["character"]["name"] == "Ember" and bool(gj["character"]["greeting"]))
    check("api: generate_character requires a model",
          client.post("/api/generate_character", json={"concept": "x"}).status_code == 400)

    # markdown transcript export
    tr = client.get(f"/api/stories/{istory['id']}/transcript")
    check("api: transcript is markdown",
          tr.status_code == 200 and tr.headers["content-type"].startswith("text/markdown"))
    check("api: transcript has turns",
          "# Imp" in tr.text and "**You:**" in tr.text and "**Aria:**" in tr.text, tr.text[:120])

    # Content-Disposition is sanitized: a control char (CR/LF) in the title must
    # not land in the header (crash / header-injection vector).
    cstory = client.post("/api/stories", json={
        "title": "Bad\nName", "character_id": char["id"], "character_name": "Aria",
        "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}]}).json()
    ctr = client.get(f"/api/stories/{cstory['id']}/transcript")
    cd = ctr.headers.get("content-disposition", "")
    check("api: export header strips control chars",
          ctr.status_code == 200 and "\n" not in cd and "\r" not in cd and "BadName.md" in cd, repr(cd[:90]))

    # --- tags + pinning + scene backgrounds ---------------------------------
    # Story tags: set via meta, surfaced in the lightweight list summary.
    tstory = client.post("/api/stories", json={"title": "Tagged", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "hi"}]}).json()
    client.put(f"/api/stories/{tstory['id']}/meta", json={"tags": ["fantasy", "slow-burn"]})
    summ = next((s for s in client.get("/api/stories").json() if s["id"] == tstory["id"]), {})
    check("api: story tags saved + listed", summ.get("tags") == ["fantasy", "slow-burn"], str(summ.get("tags")))

    # Pinned stories sort ahead of a more-recently-updated unpinned one.
    client.put(f"/api/stories/{tstory['id']}/meta", json={"pinned": True})
    client.put(f"/api/stories/{istory['id']}/meta", json={"mood": "Calm"})  # make istory the newest
    listed = client.get("/api/stories").json()
    check("api: pinned story sorts first", listed and listed[0]["id"] == tstory["id"], str([s["id"] for s in listed[:3]]))
    check("api: story list carries pinned flag",
          next(s for s in listed if s["id"] == tstory["id"])["pinned"] is True)

    # Pinned characters sort ahead of unpinned ones (not just alphabetical).
    bobfull = client.get(f"/api/characters/{bob['id']}").json()
    client.put(f"/api/characters/{bob['id']}", json={**bobfull, "pinned": True})
    cnames = [c["name"] for c in client.get("/api/characters").json()]
    check("api: pinned character sorts first", cnames and cnames[0] == "Bob", str(cnames[:4]))

    # Scene background: upload (reusing the valid PNG bytes), serve, cap, clear.
    bgset = client.post(f"/api/stories/{tstory['id']}/background",
                        json={"data_b64": base64.b64encode(png).decode(), "ext": "png"}).json()
    check("api: background set", bgset.get("background_image") == f"/backgrounds/{tstory['id']}.png",
          str(bgset.get("background_image")))
    check("api: background served", client.get(bgset["background_image"]).status_code == 200)
    check("api: background surfaces in story list (for hub cards)",
          next((s for s in client.get("/api/stories").json() if s["id"] == tstory["id"]), {}).get("background_image")
          == bgset["background_image"])
    over = client.post(f"/api/stories/{tstory['id']}/background",
                       json={"data_b64": base64.b64encode(b"x" * (main.MAX_BG_BYTES + 1)).decode(), "ext": "png"})
    check("api: oversized background rejected", over.status_code == 400, str(over.status_code))
    bad_ext = client.post(f"/api/stories/{tstory['id']}/background",
                          json={"data_b64": base64.b64encode(png).decode(), "ext": "exe"})
    check("api: background rejects bad ext", bad_ext.status_code == 400, str(bad_ext.status_code))
    cleared = client.delete(f"/api/stories/{tstory['id']}/background").json()
    check("api: background cleared", cleared.get("background_image") is None)
    check("api: background file removed", not list(storage.BG_DIR.glob(f"{tstory['id']}.*")))
    # a missing story id can't set a background (and can't escape the store)
    check("api: background on missing story -> 404",
          client.post("/api/stories/nope/background",
                      json={"data_b64": base64.b64encode(png).decode(), "ext": "png"}).status_code == 404)

    # --- durable memory: CRUD + injection + auto-capture --------------------
    mstory = client.post("/api/stories", json={"title": "Mem", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
    m1 = client.post(f"/api/stories/{mstory['id']}/memories", json={"text": "Sam prefers tea over ale."}).json()
    check("api: add story memory", m1.get("ok") and m1["memory"]["text"] == "Sam prefers tea over ale.")
    mid = m1["memory"]["id"]
    client.put(f"/api/stories/{mstory['id']}/memories/{mid}", json={"pinned": True})
    got = client.get(f"/api/stories/{mstory['id']}/memories").json()
    check("api: story memory pinned + listed", got["story"] and got["story"][0]["pinned"] is True)
    check("api: memories endpoint exposes character scope", got["character_id"] == char["id"])
    # a pinned memory is injected into the assembled prompt
    dbg = client.get(f"/api/debug/prompt?story_id={mstory['id']}").json()
    allc = "\n".join(m["content"] for m in dbg["messages"])
    check("api: memory injected into prompt", "Sam prefers tea over ale." in allc and "remembers" in allc, allc[:200])
    check("api: debug reports memories_injected", dbg["debug"].get("memories_injected", 0) >= 1)
    client.put(f"/api/stories/{mstory['id']}/memories/{mid}", json={"text": "Sam loves strong tea."})
    check("api: story memory edited",
          client.get(f"/api/stories/{mstory['id']}/memories").json()["story"][0]["text"] == "Sam loves strong tea.")
    check("api: delete story memory",
          client.delete(f"/api/stories/{mstory['id']}/memories/{mid}").json().get("ok"))
    check("api: story memory gone", client.get(f"/api/stories/{mstory['id']}/memories").json()["story"] == [])
    # character-scope memory CRUD (persists across that character's stories)
    cm = client.post(f"/api/characters/{char['id']}/memories", json={"text": "Aria keeps a cat named Soot."}).json()
    check("api: add character memory", cm.get("ok") and cm["memory"]["text"].startswith("Aria keeps a cat"))
    check("api: character memory shows for its stories",
          any(x["text"].startswith("Aria keeps a cat")
              for x in client.get(f"/api/stories/{mstory['id']}/memories").json()["character"]))
    client.delete(f"/api/characters/{char['id']}/memories/{cm['memory']['id']}")
    check("api: character memory deleted",
          not any(x["text"].startswith("Aria keeps a cat")
                  for x in client.get(f"/api/stories/{mstory['id']}/memories").json()["character"]))

    # auto-capture: once enough new turns accumulate, the model extracts facts
    # into BOTH the story and the character's lasting bank, and advances a cursor.
    seed = [{"role": "assistant", "content": "Welcome in."}]
    for i in range(4):
        seed.append({"role": "user", "content": f"line {i}"})
        seed.append({"role": "assistant", "content": f"reply {i}"})
    astory = client.post("/api/stories", json={"title": "Auto", "character_id": bob["id"],
                                               "character_name": "Bob", "model": "mistral-nemo:12b",
                                               "messages": seed}).json()
    r = client.post("/api/chat", json={"story_id": astory["id"], "action": "send", "user_message": "tell me more"})
    done = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ") and '"done"' in l]
    check("api: auto-memory flagged on the turn", done and done[-1].get("memorized") is True, r.text[-200:])
    amem = client.get(f"/api/stories/{astory['id']}/memories").json()
    check("api: auto-memory stored on the story",
          any("tired traveler" in m["text"] for m in amem["story"]), str(amem["story"]))
    check("api: auto-memory persisted to the character bank",
          any("tired traveler" in m["text"] for m in amem["character"]), str(amem["character"]))
    check("api: memory cursor advanced",
          client.get(f"/api/stories/{astory['id']}").json().get("memory_cursor", 0) >= 9)
    # auto_memory OFF halts extraction (cursor frozen)
    client.put(f"/api/stories/{astory['id']}/meta", json={"settings": {"auto_memory": False}})
    cursor_before = client.get(f"/api/stories/{astory['id']}").json().get("memory_cursor", 0)
    client.post("/api/chat", json={"story_id": astory["id"], "action": "send", "user_message": "and then?"})
    check("api: auto-memory off halts extraction",
          client.get(f"/api/stories/{astory['id']}").json().get("memory_cursor", 0) == cursor_before)

    # --- relationship: default, manual set + clamp, injection, auto-evolve --
    rstory2 = client.post("/api/stories", json={"title": "Rel", "character_id": char["id"],
                                                "character_name": "Aria", "model": "mistral-nemo:12b",
                                                "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
    rel0 = client.get(f"/api/stories/{rstory2['id']}/relationship").json()
    check("api: relationship defaults to neutral", rel0["affinity"] == 0 and bool(rel0.get("band")), str(rel0))
    relset = client.put(f"/api/stories/{rstory2['id']}/relationship",
                        json={"affinity": 150, "status": "sworn enemies"}).json()
    check("api: relationship affinity clamped to 100", relset["affinity"] == 100, str(relset["affinity"]))
    check("api: relationship status set", relset["status"] == "sworn enemies")
    dbg2 = client.get(f"/api/debug/prompt?story_id={rstory2['id']}").json()
    allc2 = "\n".join(m["content"] for m in dbg2["messages"])
    check("api: relationship injected into prompt", "sworn enemies" in allc2 and "feels about" in allc2, allc2[:200])

    # auto-evolution: enough new turns -> affinity delta + status + mood drift
    seed2 = [{"role": "assistant", "content": "Welcome in."}]
    for i in range(3):
        seed2.append({"role": "user", "content": f"kind word {i}"})
        seed2.append({"role": "assistant", "content": f"reply {i}"})
    estory = client.post("/api/stories", json={"title": "Evolve", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": seed2}).json()
    er = client.post("/api/chat", json={"story_id": estory["id"], "action": "send", "user_message": "I help you tidy up"})
    edone = [json.loads(l[6:]) for l in er.text.splitlines() if l.startswith("data: ") and '"done"' in l]
    check("api: relationship returned on the turn", edone and bool(edone[-1].get("relationship")), er.text[-200:])
    efetched = client.get(f"/api/stories/{estory['id']}").json()
    check("api: affinity evolved upward", efetched.get("relationship", {}).get("affinity") == 8, str(efetched.get("relationship")))
    check("api: status evolved", efetched.get("relationship", {}).get("status") == "budding trust")
    check("api: mood drifted from assessment", efetched.get("mood") == "Happy", str(efetched.get("mood")))
    check("api: rel cursor advanced", efetched.get("rel_cursor", 0) >= 7)
    client.put(f"/api/stories/{estory['id']}/meta", json={"settings": {"auto_relationship": False}})
    cb = client.get(f"/api/stories/{estory['id']}").json().get("rel_cursor", 0)
    # Cross the REL_EVERY (6) new-message threshold: 4 exchanges = 8 messages. With the
    # toggle off the cursor must NOT advance (2 messages alone wouldn't prove the gate).
    for i in range(4):
        client.post("/api/chat", json={"story_id": estory["id"], "action": "send", "user_message": f"and more {i}"})
    check("api: auto-relationship off halts evolution",
          client.get(f"/api/stories/{estory['id']}").json().get("rel_cursor", 0) == cb)
    grel = client.get(f"/api/stories/{gstory['id']}/relationship").json()
    check("api: group story relationship flagged is_group", grel.get("is_group") is True)

    # --- objectives: CRUD + injection + auto-resolve ------------------------
    ostory = client.post("/api/stories", json={"title": "Obj", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
    o1 = client.post(f"/api/stories/{ostory['id']}/objectives", json={"text": "Find the hidden key."}).json()
    check("api: add objective (active)", o1.get("ok") and o1["objective"]["status"] == "active")
    oid = o1["objective"]["id"]
    listed = client.get(f"/api/stories/{ostory['id']}/objectives").json()
    check("api: objective listed + auto flag",
          listed["objectives"][0]["id"] == oid and listed.get("auto_objectives") is True)
    dbg3 = client.get(f"/api/debug/prompt?story_id={ostory['id']}").json()
    allc3 = "\n".join(m["content"] for m in dbg3["messages"])
    check("api: active objective injected into prompt",
          "Find the hidden key." in allc3 and "objective" in allc3.lower(), allc3[:200])
    client.put(f"/api/stories/{ostory['id']}/objectives/{oid}", json={"status": "done"})
    check("api: objective status set",
          client.get(f"/api/stories/{ostory['id']}/objectives").json()["objectives"][0]["status"] == "done")
    dbg3b = client.get(f"/api/debug/prompt?story_id={ostory['id']}").json()
    check("api: a done objective is not injected",
          not any("Find the hidden key." in m["content"] for m in dbg3b["messages"]))
    check("api: invalid objective status rejected",
          client.put(f"/api/stories/{ostory['id']}/objectives/{oid}", json={"status": "bogus"}).status_code == 400)
    check("api: delete objective", client.delete(f"/api/stories/{ostory['id']}/objectives/{oid}").json().get("ok"))
    check("api: objective gone", client.get(f"/api/stories/{ostory['id']}/objectives").json()["objectives"] == [])

    # auto-resolve: an active objective + enough turns -> the model marks it done
    aseed = [{"role": "assistant", "content": "The gate looms."}]
    for i in range(2):
        aseed.append({"role": "user", "content": f"I search {i}"})
        aseed.append({"role": "assistant", "content": f"you look around {i}"})
    aostory = client.post("/api/stories", json={"title": "AObj", "character_id": char["id"],
                                                "character_name": "Aria", "model": "mistral-nemo:12b",
                                                "messages": aseed}).json()
    client.post(f"/api/stories/{aostory['id']}/objectives", json={"text": "Open the gate."})
    r = client.post("/api/chat", json={"story_id": aostory["id"], "action": "send", "user_message": "I heave the gate open"})
    odone = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ") and '"done"' in l]
    check("api: objective_updates returned on the turn",
          odone and odone[-1].get("objective_updates") and odone[-1]["objective_updates"][0]["status"] == "done",
          r.text[-200:])
    check("api: objective auto-marked done",
          client.get(f"/api/stories/{aostory['id']}/objectives").json()["objectives"][0]["status"] == "done")
    # auto-objectives OFF halts it
    aostory2 = client.post("/api/stories", json={"title": "AObj2", "character_id": char["id"],
                                                 "character_name": "Aria", "model": "mistral-nemo:12b",
                                                 "messages": aseed, "settings": {"auto_objectives": False}}).json()
    client.post(f"/api/stories/{aostory2['id']}/objectives", json={"text": "Open the gate."})
    client.post("/api/chat", json={"story_id": aostory2["id"], "action": "send", "user_message": "I heave the gate open"})
    check("api: auto-objectives off keeps it active",
          client.get(f"/api/stories/{aostory2['id']}/objectives").json()["objectives"][0]["status"] == "active")

    # --- writing quality: style / length / anti-repetition flow to the prompt
    wstory = client.post("/api/stories", json={"title": "Write", "character_id": char["id"],
                                               "character_name": "Aria", "model": "mistral-nemo:12b",
                                               "messages": [{"role": "assistant", "content": "Rain taps the window softly."},
                                                            {"role": "user", "content": "hi"},
                                                            {"role": "assistant", "content": "Rain taps the glass again now."}]}).json()
    client.put(f"/api/stories/{wstory['id']}/meta",
               json={"settings": {"style": "noir", "length": "long", "vary_openings": True}})
    dbgw = client.get(f"/api/debug/prompt?story_id={wstory['id']}").json()
    allcw = "\n".join(m["content"] for m in dbgw["messages"])
    check("api: writing style injected", "noir" in allcw.lower() and "Writing direction" in allcw, allcw[:160])
    check("api: anti-repetition lists a recent opening",
          "Vary your sentence openings" in allcw and "Rain taps" in allcw)

    # --- rich character card sections (setting / rules / NPCs / intimate) ---
    gm = client.post("/api/characters", json={"name": "Warden", "description": "A game master.",
                                              "greeting": "The gate looms.",
                                              "setting": "Kingdom of Valen, dark medieval.",
                                              "rules": "No modern tech. Introduce every NPC.",
                                              "npcs": "The Ruler of Valen.",
                                              "intimate": "", "about_user": "You are a newcomer."}).json()
    check("api: character stores card sections", gm.get("setting") == "Kingdom of Valen, dark medieval.")
    gmstory = client.post("/api/stories", json={"title": "GM", "character_id": gm["id"], "character_name": "Warden",
                                                "model": "mistral-nemo:12b",
                                                "messages": [{"role": "assistant", "content": "The gate looms."}]}).json()
    gsys = client.get(f"/api/debug/prompt?story_id={gmstory['id']}").json()["messages"][0]["content"]
    check("api: card sections in assembled prompt",
          "[SETTING]" in gsys and "Kingdom of Valen" in gsys and "[RULES]" in gsys and "[OTHER CHARACTERS]" in gsys,
          gsys[-300:])
    check("api: empty intimate section omitted", "[INTIMATE PROFILE]" not in gsys)

    # --- chapter export (Obsidian markdown) ---------------------------------
    import app.chapters as _ch
    from pathlib import Path as _P
    cxs = client.post("/api/stories", json={"title": "Chapter Export", "character_id": char["id"],
                                            "character_name": "Aria", "model": "mistral-nemo:12b",
                                            "messages": [{"role": "assistant", "content": "Welcome."},
                                                         {"role": "user", "content": "I sit by the fire."}]}).json()
    ce = client.post(f"/api/stories/{cxs['id']}/chapter", json={"label": "Chapter 1"}).json()
    check("api: chapter saved", ce.get("ok") and ce.get("filename", "").endswith(".md"))
    ctext = _P(ce["path"]).read_text(encoding="utf-8")
    check("api: chapter file has frontmatter + transcript",
          _P(ce["path"]).exists() and ctext.startswith("---") and "## Transcript" in ctext and "**You:** I sit by the fire." in ctext)
    empty = client.post("/api/stories", json={"title": "Empty"}).json()
    check("api: empty-story chapter rejected",
          client.post(f"/api/stories/{empty['id']}/chapter", json={}).status_code == 400)
    tmpdir = tempfile.mkdtemp(prefix="rp_chapters_")
    nwritten = _ch.export_all(tmpdir)
    check("api: export_all writes a note per non-empty story",
          nwritten >= 1 and any(str(f).endswith(".md") for f in _P(tmpdir).glob("*.md")))
    check("api: export_all with explicit empty scopes writes nothing (no flat-store fallback)",
          _ch.export_all(tempfile.mkdtemp(prefix="rp_chapters_empty_"), scopes=[]) == 0)

    # --- world memory: Obsidian vault read side (status / reindex / injection) --
    vdir = tempfile.mkdtemp(prefix="rp_vault_int_")
    _P(vdir, "Dragon.md").write_text(
        "---\ntags: [lore]\n---\nThe DRAGON guards the CASTLE hoard beneath the keep.", encoding="utf-8")
    _saved_vault = os.environ.pop("RP_VAULT_DIR", None)  # disabled-mode checks are only valid with no vault configured
    check("api: vault disabled until RP_VAULT_DIR set", client.get("/api/vault").json().get("enabled") is False)
    check("api: reindex without a vault -> 400", client.post("/api/vault/reindex").status_code == 400)
    os.environ["RP_VAULT_DIR"] = vdir
    try:
        vs = client.get("/api/vault").json()
        check("api: vault enabled when RP_VAULT_DIR set", vs.get("enabled") is True and vs.get("dir") == vdir, str(vs))
        rv = client.post("/api/vault/reindex").json()
        check("api: vault reindex embeds notes", rv.get("ok") and rv.get("indexed", 0) >= 1, str(rv))
        check("api: vault status shows indexed count", client.get("/api/vault").json().get("indexed", 0) >= 1)
        vstory = client.post("/api/stories", json={"title": "World", "character_id": char["id"],
                                                   "character_name": "Aria", "model": "mistral-nemo:12b",
                                                   "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
        client.post("/api/chat", json={"story_id": vstory["id"], "action": "send",
                                       "user_message": "tell me about the dragon"})
        sent = " ".join(m.get("content", "") for m in _last_payload.get("messages", []))
        check("api: vault world-memory injected into prompt",
              "From your world notes" in sent and "DRAGON" in sent, sent[:140])
        # world_memory OFF suppresses the injection
        client.put(f"/api/stories/{vstory['id']}/meta", json={"settings": {"world_memory": False}})
        client.post("/api/chat", json={"story_id": vstory["id"], "action": "send",
                                       "user_message": "tell me about the dragon again"})
        sent2 = " ".join(m.get("content", "") for m in _last_payload.get("messages", []))
        check("api: world_memory off suppresses vault injection", "From your world notes" not in sent2, sent2[:140])
    finally:
        if _saved_vault is None:
            os.environ.pop("RP_VAULT_DIR", None)
        else:
            os.environ["RP_VAULT_DIR"] = _saved_vault

    # character edit must not silently wipe durable memories or the pin (data loss)
    kc = client.post("/api/characters", json={"name": "Keeper", "description": "d"}).json()
    client.post(f"/api/characters/{kc['id']}/memories", json={"text": "Keeper hoards gold."})
    client.put(f"/api/characters/{kc['id']}", json={"name": "Keeper Renamed", "description": "d2", "pinned": True})
    keeper = client.get(f"/api/characters/{kc['id']}").json()
    check("api: character edit preserves durable memories",
          any("hoards gold" in m.get("text", "") for m in keeper.get("memories", [])), str(keeper.get("memories")))
    check("api: character edit keeps the rename + pin",
          keeper["name"] == "Keeper Renamed" and keeper.get("pinned") is True)
    # a pin/profile PUT that re-sends a STALE memories snapshot (the pin toggle re-sends
    # the whole character) must not overwrite the server's durable bank
    client.put(f"/api/characters/{kc['id']}",
               json={"name": "Keeper Renamed", "description": "d2", "pinned": True, "memories": []})
    keeper2 = client.get(f"/api/characters/{kc['id']}").json()
    check("api: stale client memories can't wipe the stored bank",
          any("hoards gold" in m.get("text", "") for m in keeper2.get("memories", [])), str(keeper2.get("memories")))

    # delete-back must rebase the auto-tracking cursors (or capture silently stops).
    # The cursors count only user/assistant messages, so with a non-dialogue message in
    # the history the rebase must use the retained dialogue count, not the raw index.
    cst = client.post("/api/stories", json={"title": "Cur", "character_id": char["id"],
                                            "character_name": "Aria"}).json()
    cfull = storage.get_story(cst["id"])
    cfull["messages"] = [{"role": "system", "content": "s"}, {"role": "user", "content": "a"},
                         {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"},
                         {"role": "assistant", "content": "d"}]
    cfull.update(memory_cursor=4, rel_cursor=4, obj_cursor=4)
    storage.save_story(cfull)
    client.delete(f"/api/stories/{cst['id']}/message/3")   # keep [system, a, b] -> 2 dialogue msgs
    after_c = storage.get_story(cst["id"])
    check("api: delete-back rebases cursors to retained dialogue count (not raw index)",
          after_c.get("memory_cursor") == 2 and after_c.get("rel_cursor") == 2 and after_c.get("obj_cursor") == 2,
          str({k: after_c.get(k) for k in ("memory_cursor", "rel_cursor", "obj_cursor")}))

    # --- world export: a story -> Worlds/<name>/ in the vault (Galaxy layout) ----
    wvdir = tempfile.mkdtemp(prefix="rp_worldexp_")
    os.environ["RP_VAULT_DIR"] = wvdir
    try:
        wstory = client.post("/api/stories", json={"title": "Export World", "character_id": char["id"],
                                                   "character_name": "Aria", "model": "mistral-nemo:12b",
                                                   "messages": [{"role": "assistant", "content": "Welcome in."},
                                                                {"role": "user", "content": "I sit."}]}).json()
        we = client.post("/api/vault/export-world",
                         json={"world": "Aria's World", "story_id": wstory["id"]}).json()
        check("api: world export ok",
              we.get("ok") and we.get("chapters", 0) >= 1 and we.get("characters", 0) >= 1, str(we))
        wdir = _P(wvdir) / "Worlds" / "Aria's World"
        check("api: world hub + chapter + galaxy on disk",
              (wdir / "_World.md").exists() and any((wdir / "Chapters").glob("*.md"))
              and (Path(wvdir) / "_Galaxy.md").exists())
        emptyw = client.post("/api/stories", json={"title": "Empty W"}).json()
        check("api: empty-story world export -> 400",
              client.post("/api/vault/export-world", json={"story_id": emptyw["id"]}).status_code == 400)
    finally:
        os.environ.pop("RP_VAULT_DIR", None)

    # --- cloud model backend (OpenAI-compatible) via the same fake server -------
    os.environ["RP_MODEL_BACKEND"] = "openai"
    os.environ["RP_OPENAI_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    os.environ["RP_OPENAI_API_KEY"] = "test-key"
    try:
        mj = client.get("/api/models").json()
        check("api: cloud backend lists models from /v1/models",
              mj.get("ok") and mj.get("backend") == "openai" and "openrouter/test-model" in mj.get("models", []), str(mj))
        ostory = client.post("/api/stories", json={"title": "Cloud", "character_id": char["id"],
                                                   "character_name": "Aria", "model": "openrouter/test-model",
                                                   "messages": [{"role": "assistant", "content": "Welcome in."}]}).json()
        r = client.post("/api/chat", json={"story_id": ostory["id"], "action": "send", "user_message": "hello cloud"})
        toks = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
        text = "".join(t.get("token", "") for t in toks)
        done = [t for t in toks if t.get("done")]
        check("api: cloud backend streams a reply", "Hello there." in text, text)
        check("api: cloud request used the OpenAI path",
              _last_payload.get("model") == "openrouter/test-model" and "max_tokens" in _last_payload, str(list(_last_payload)[:6]))
        check("api: cloud usage tokens surfaced", done and done[0].get("prompt_tokens") == 11, str(done[:1]))
        st = client.get("/api/llm_status").json()
        check("api: llm_status reports cloud backend + usage",
              st.get("backend") == "openai" and st.get("used_this_month", 0) >= 1, str(st))
        # spend cap blocks a send once this month's usage is past the ceiling
        os.environ["RP_MONTHLY_TOKEN_CAP"] = "1"
        r2 = client.post("/api/chat", json={"story_id": ostory["id"], "action": "send", "user_message": "again"})
        check("api: spend cap blocks a cloud send", "cap reached" in r2.text.lower(), r2.text[:160])
    finally:
        for k in ("RP_MODEL_BACKEND", "RP_OPENAI_BASE_URL", "RP_OPENAI_API_KEY", "RP_MONTHLY_TOKEN_CAP"):
            os.environ.pop(k, None)


def test_accounts():
    """Phase 1 M1: accounts + per-user isolation (dormant unless LANTERN_ACCOUNTS)."""
    import app.main as main
    from fastapi.testclient import TestClient
    os.environ["LANTERN_ACCOUNTS"] = "1"
    os.environ.pop("LANTERN_ADMIN", None)   # no forced admin name -> first signup is admin
    try:
        admin = TestClient(main.app)        # each client = its own cookie jar = its own session
        me = admin.get("/api/me").json()
        check("accounts: /api/me open + anon", me["accounts"] is True and me["user"] is None)
        check("accounts: gated endpoint 401 when anon", admin.get("/api/characters").status_code == 401)

        # first signup bootstraps the admin (no invite needed)
        r = admin.post("/api/signup", json={"username": "boss", "password": "hunter2pw",
                                            "age_confirm": True, "agree_terms": True})
        check("accounts: first signup becomes admin",
              r.status_code == 200 and r.json()["user"]["role"] == "admin", r.text[:160])
        check("accounts: session now authed", admin.get("/api/characters").status_code == 200)
        # the agreement is recorded on the account (which version, and that they agreed)
        from app import auth as _auth0
        _boss = _auth0.find_user_by_username("boss") or {}
        check("accounts: terms agreement recorded on signup",
              _boss.get("agreed_terms") is True and _boss.get("terms_version") == _auth0.TERMS_VERSION
              and isinstance(_boss.get("terms_agreed_at"), (int, float)), str(_boss.get("terms_version")))

        # age gate + terms gate + weak password guards
        check("accounts: age gate required",
              TestClient(main.app).post("/api/signup",
                  json={"username": "noage", "password": "longenough",
                        "age_confirm": False, "agree_terms": True}).status_code == 400)
        check("accounts: terms agreement required",
              TestClient(main.app).post("/api/signup",
                  json={"username": "noterms", "password": "longenough",
                        "age_confirm": True, "agree_terms": False}).status_code == 400)

        # admin mints a single-use invite; a second user needs it
        inv = admin.post("/api/invites").json()["invite"]["code"]
        alice = TestClient(main.app)
        check("accounts: signup without invite rejected",
              alice.post("/api/signup", json={"username": "alice", "password": "wonderland",
                                              "age_confirm": True, "agree_terms": True}).status_code == 400)
        ok = alice.post("/api/signup", json={"username": "alice", "password": "wonderland", "invite": inv,
                                             "age_confirm": True, "agree_terms": True})
        check("accounts: invited signup ok + role user",
              ok.status_code == 200 and ok.json()["user"]["role"] == "user", ok.text[:160])
        check("accounts: invite is single-use",
              TestClient(main.app).post("/api/signup",
                  json={"username": "bob", "password": "builderbob", "invite": inv,
                        "age_confirm": True, "agree_terms": True}).status_code == 400)
        check("accounts: duplicate username rejected",
              TestClient(main.app).post("/api/signup",
                  json={"username": "BOSS", "password": "whatever1", "invite": admin.post("/api/invites").json()["invite"]["code"],
                        "age_confirm": True, "agree_terms": True}).status_code == 400)

        # ISOLATION: the scope seam seals each user's stores from the others
        admin.post("/api/characters", json={"name": "AdminOnly", "description": "x"})
        alice.post("/api/characters", json={"name": "AliceOnly", "description": "y"})
        anames = [c["name"] for c in admin.get("/api/characters").json()]
        lnames = [c["name"] for c in alice.get("/api/characters").json()]
        check("accounts: admin sees only own data", "AdminOnly" in anames and "AliceOnly" not in anames, str(anames))
        check("accounts: alice sees only own data", "AliceOnly" in lnames and "AdminOnly" not in lnames, str(lnames))

        # non-admin can't mint invites
        check("accounts: non-admin can't create invites", alice.post("/api/invites").status_code == 403)

        # --- M2: admin dashboard ---------------------------------------------
        aliceid = auth_find_uid("alice")
        bossid = auth_find_uid("boss")
        ulist = admin.get("/api/admin/users").json()["users"]
        unames = {u["username"] for u in ulist}
        check("admin: lists all users with counts",
              {"boss", "alice"} <= unames and all("stories" in u and "characters" in u for u in ulist), str(unames))
        check("admin: non-admin blocked from users list", alice.get("/api/admin/users").status_code == 403)
        # read-only peek into alice's world shows HER data, not the admin's
        peek = admin.get(f"/api/admin/users/{aliceid}/world").json()
        pnames = [c["name"] for c in peek["characters"]]
        check("admin: peek shows the target's characters",
              "AliceOnly" in pnames and "AdminOnly" not in pnames, str(pnames))
        check("admin: admin scope intact after peek",
              "AdminOnly" in [c["name"] for c in admin.get("/api/characters").json()])
        check("admin: peek missing user -> 404", admin.get("/api/admin/users/nope/world").status_code == 404)
        # suspend alice: her live session dies + fresh login blocked, then restore
        check("admin: suspend ok", admin.post(f"/api/admin/users/{aliceid}/suspend", json={"suspended": True}).status_code == 200)
        check("admin: suspended user's live session blocked", alice.get("/api/characters").status_code == 401)
        check("admin: suspended user can't log in",
              TestClient(main.app).post("/api/login", json={"username": "alice", "password": "wonderland"}).status_code == 403)
        admin.post(f"/api/admin/users/{aliceid}/suspend", json={"suspended": False})
        check("admin: unsuspend restores login",
              TestClient(main.app).post("/api/login", json={"username": "alice", "password": "wonderland"}).status_code == 200)
        check("admin: can't suspend self",
              admin.post(f"/api/admin/users/{bossid}/suspend", json={"suspended": True}).status_code == 400)
        # invite revoke
        rcode = admin.post("/api/invites").json()["invite"]["code"]
        check("admin: revoke invite ok", admin.post(f"/api/invites/{rcode}/revoke").status_code == 200)
        check("admin: revoked invite can't be used",
              TestClient(main.app).post("/api/signup",
                  json={"username": "late", "password": "latepass1", "invite": rcode,
                        "age_confirm": True, "agree_terms": True}).status_code == 400)

        # --- contact form (public submit -> admin inbox) ---------------------
        anon = TestClient(main.app)
        check("contact: empty message rejected",
              anon.post("/api/contact", json={"message": " "}).status_code == 400)
        check("contact: honeypot submit silently dropped (200, not stored)",
              anon.post("/api/contact", json={"message": "spammy", "hp": "i-am-a-bot"}).status_code == 200)
        check("contact: anonymous submit accepted",
              anon.post("/api/contact", json={"topic": "Bug report", "email": "t@example.com",
                                              "message": "Found a bug in the Worlds box."}).status_code == 200)
        clist = admin.get("/api/admin/contacts").json()
        check("contact: admin inbox has the real message only (honeypot not stored)",
              clist.get("unread") == 1 and len(clist.get("messages", [])) == 1
              and clist["messages"][0]["message"].startswith("Found a bug"), str(clist.get("unread")))
        acli = TestClient(main.app); acli.post("/api/login", json={"username": "alice", "password": "wonderland"})
        check("contact: non-admin can't read the inbox", acli.get("/api/admin/contacts").status_code == 403)
        cmid = clist["messages"][0]["id"]
        check("contact: mark read ok", admin.post(f"/api/admin/contacts/{cmid}/read").status_code == 200)
        check("contact: unread clears after read", admin.get("/api/admin/contacts").json().get("unread") == 0)
        _admin_reply_checks(main, admin, acli, cmid)
        check("contact: delete ok", admin.delete(f"/api/admin/contacts/{cmid}").status_code == 200)
        check("contact: inbox empty after delete",
              len(admin.get("/api/admin/contacts").json().get("messages", [])) == 0)

        # --- contact form: pitches for design or development work go to Work offers ---
        pitch = anon.post("/api/contact", json={"topic": "Something else", "email": "desk@studio.example",
                          "message": "Saw your Upwork brief. Happy to deliver a $500 UX/UI audit within 48 hours."})
        check("work offers: a pitch is accepted, and the sender is told it's a work offer",
              pitch.status_code == 200 and pitch.json().get("work_offer") is True, pitch.text[:160])
        fb = anon.post("/api/contact", json={"topic": "UX / UI / design",
                       "message": "The sidebar UI is cluttered on my phone, could you make the buttons bigger?"})
        check("work offers: a player's design feedback isn't one",
              fb.status_code == 200 and fb.json().get("work_offer") is False, fb.text[:160])
        clist = admin.get("/api/admin/contacts").json()
        folders = {m["message"][:9]: m.get("folder") for m in clist.get("messages", [])}
        check("work offers: the pitch has a folder of its own, the feedback stays in the inbox",
              folders == {"Saw your ": "offers", "The sideb": "inbox"}, str(folders))
        check("work offers: the unread count is the inbox's alone",
              clist.get("unread") == 1 and clist.get("offers") == 1, f"{clist.get('unread')} {clist.get('offers')}")
        pid = next(m["id"] for m in clist["messages"] if m["folder"] == "offers")
        fid = next(m["id"] for m in clist["messages"] if m["folder"] == "inbox")
        check("work offers: a non-admin can't move messages",
              acli.post(f"/api/admin/contacts/{pid}/folder", json={"folder": "inbox"}).status_code == 403)
        check("work offers: an unknown folder is refused",
              admin.post(f"/api/admin/contacts/{pid}/folder", json={"folder": "spam"}).status_code == 400)
        check("work offers: moving a message that isn't there is a 404",
              admin.post("/api/admin/contacts/nope/folder", json={"folder": "inbox"}).status_code == 404)
        moved = [admin.post(f"/api/admin/contacts/{pid}/folder", json={"folder": "inbox"}).status_code,
                 admin.post(f"/api/admin/contacts/{fid}/folder", json={"folder": "offers"}).status_code]
        clist = admin.get("/api/admin/contacts").json()
        folders = {m["message"][:9]: m.get("folder") for m in clist.get("messages", [])}
        check("work offers: the admin's choice beats the filter, both ways",
              moved == [200, 200] and folders == {"Saw your ": "inbox", "The sideb": "offers"}, f"{moved} {folders}")
        check("work offers: the counts follow the move",
              clist.get("unread") == 1 and clist.get("offers") == 1, f"{clist.get('unread')} {clist.get('offers')}")
        for m in clist.get("messages", []):
            admin.delete(f"/api/admin/contacts/{m['id']}")

        # --- M3: per-user media isolation ------------------------------------
        alice = TestClient(main.app)   # M2 suspend/unsuspend killed her old session
        alice.post("/api/login", json={"username": "alice", "password": "wonderland"})
        png1x1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        acid = next(c["id"] for c in alice.get("/api/characters").json() if c["name"] == "AliceOnly")
        av = alice.post(f"/api/characters/{acid}/avatar", json={"data_b64": png1x1, "ext": "png"}).json()
        check("media: alice avatar set", str(av.get("avatar_image", "")).startswith("/avatars/"))
        check("media: alice can fetch her own avatar", alice.get(av["avatar_image"]).status_code == 200)
        check("media: admin can't fetch alice's avatar (scoped)", admin.get(av["avatar_image"]).status_code == 404)
        check("media: anon can't fetch avatar", TestClient(main.app).get(av["avatar_image"]).status_code == 404)
        check("media: avatar stored under alice's scope",
              any((storage.DATA / "users" / aliceid / "avatars").glob(f"{acid}.*")))

        # --- M4: per-account content boundary + rate limit -------------------
        no_age = alice.post("/api/characters", json={"name": "NoAge", "description": "d",
                            "intimate": "x"})
        check("safety floor: intimate character without an adult age refused",
              no_age.status_code == 400 and "18" in no_age.json().get("detail", ""), no_age.text[:120])
        ic = alice.post("/api/characters", json={"name": "Spicy", "description": "d", "age": "28",
                        "intimate": "VERYINTIMATEMARKER details"}).json()
        ist = alice.post("/api/stories", json={"title": "S", "character_id": ic["id"], "character_name": "Spicy",
                         "model": "mistral-nemo:12b", "messages": [{"role": "assistant", "content": "hi"}]}).json()
        allc = "\n".join(m["content"] for m in alice.get(f"/api/debug/prompt?story_id={ist['id']}").json()["messages"])
        check("safety: intimate stripped when content off",
              "VERYINTIMATEMARKER" not in allc and "[INTIMATE PROFILE]" not in allc, allc[:120])
        admin.post(f"/api/admin/users/{aliceid}/content", json={"allowed": True})
        allc2 = "\n".join(m["content"] for m in alice.get(f"/api/debug/prompt?story_id={ist['id']}").json()["messages"])
        check("safety: intimate present once admin enables it",
              "VERYINTIMATEMARKER" in allc2 and "[INTIMATE PROFILE]" in allc2, allc2[-200:])
        check("safety: non-admin can't toggle content",
              alice.post(f"/api/admin/users/{aliceid}/content", json={"allowed": True}).status_code == 403)
        # rate limit: 1/min -> the second message is refused
        os.environ["RP_RATE_LIMIT"] = "1"
        try:
            main._rate_hits.clear()
            alice.post("/api/chat", json={"story_id": ist["id"], "action": "send", "user_message": "one"})
            r2 = alice.post("/api/chat", json={"story_id": ist["id"], "action": "send", "user_message": "two"})
            check("safety: rate limit refuses the 2nd message", r2.status_code == 429, str(r2.status_code))
        finally:
            os.environ.pop("RP_RATE_LIMIT", None)
            main._rate_hits.clear()

        # --- M5: per-user world export namespace -----------------------------
        wvdir = tempfile.mkdtemp(prefix="rp_wexp_")
        os.environ["RP_VAULT_DIR"] = wvdir
        try:
            we = alice.post("/api/vault/export-world", json={"world": "Reach"}).json()
            check("export: alice's world is namespaced",
                  we.get("ok") and we.get("world") == "alice - Reach" and str(we.get("dir", "")).endswith("alice - Reach"), str(we))
            check("export: alice's world folder on disk",
                  (Path(wvdir) / "Worlds" / "alice - Reach" / "_World.md").exists())
            aw = admin.post("/api/vault/export-world", json={"world": "Pulled", "uid": aliceid}).json()
            check("export: admin can export a user's world", aw.get("ok") and aw.get("world") == "alice - Pulled", str(aw))
            check("export: non-admin can't target another uid",
                  alice.post("/api/vault/export-world", json={"world": "x", "uid": bossid}).status_code == 403)
            gx = (Path(wvdir) / "_Galaxy.md").read_text(encoding="utf-8")
            check("export: galaxy lists the namespaced world", "alice - Reach/_World|alice - Reach]]" in gx, gx)
        finally:
            os.environ.pop("RP_VAULT_DIR", None)

        # --- Phase 2: per-player world memory (each index = that player's worlds) --
        pmem_vdir = tempfile.mkdtemp(prefix="rp_pmem_")
        os.environ["RP_VAULT_DIR"] = pmem_vdir
        try:
            adc = alice.post("/api/characters", json={"name": "DragonKeeper", "description": "guards the dragon hoard"}).json()
            alice.post("/api/stories", json={"title": "DW", "character_id": adc["id"], "character_name": "DragonKeeper",
                       "model": "mistral-nemo:12b",
                       "messages": [{"role": "assistant", "content": "the dragon stirs"},
                                    {"role": "user", "content": "I approach"}]})
            alice.post("/api/vault/export-world", json={"world": "DragonWorld"})   # auto-reindexes alice
            mwc = admin.post("/api/characters", json={"name": "MarketWarden", "description": "runs the market"}).json()
            admin.post("/api/stories", json={"title": "MW", "character_id": mwc["id"], "character_name": "MarketWarden",
                       "model": "mistral-nemo:12b",
                       "messages": [{"role": "assistant", "content": "the market bustles"},
                                    {"role": "user", "content": "I browse"}]})
            admin.post("/api/vault/export-world", json={"world": "MarketWorld"})   # auto-reindexes admin
            av = alice.post("/api/vault/reindex").json()
            admin.post("/api/vault/reindex")
            check("pmem: reindex is per-player + non-empty", av.get("ok") and av.get("indexed", 0) >= 1, str(av))
            check("pmem: vault status flags per_player", alice.get("/api/vault").json().get("per_player") is True)
            with storage.using_scope(aliceid):
                achunks = " ".join(c["text"] for c in (storage.get_vec("_vault") or {}).get("chunks", []))
            with storage.using_scope(bossid):
                bchunks = " ".join(c["text"] for c in (storage.get_vec("_vault") or {}).get("chunks", []))
            check("pmem: alice's memory has her world, not the admin's",
                  "DragonKeeper" in achunks and "MarketWarden" not in achunks, achunks[:160])
            check("pmem: admin's memory has his world, not alice's",
                  "MarketWarden" in bchunks and "DragonKeeper" not in bchunks, bchunks[:160])
        finally:
            os.environ.pop("RP_VAULT_DIR", None)

        # --- review hardening: username collision guard + login throttle ------
        dotinv = admin.post("/api/invites").json()["invite"]["code"]
        check("accounts: leading-dot username rejected (no folder collision)",
              TestClient(main.app).post("/api/signup",
                  json={"username": ".alice", "password": "password1", "invite": dotinv,
                        "age_confirm": True, "agree_terms": True}).status_code == 400)
        thr = TestClient(main.app)
        for _ in range(8):
            thr.post("/api/login", json={"username": "ghost", "password": "nope"})
        check("accounts: login throttled after repeated failures",
              thr.post("/api/login", json={"username": "ghost", "password": "nope"}).status_code == 429)

        # login flow: wrong then right password, then logout drops access
        sess = TestClient(main.app)
        check("accounts: wrong password 401",
              sess.post("/api/login", json={"username": "alice", "password": "nope"}).status_code == 401)
        check("accounts: login ok",
              sess.post("/api/login", json={"username": "alice", "password": "wonderland"}).status_code == 200)
        check("accounts: fresh login sees that user's data",
              "AliceOnly" in [c["name"] for c in sess.get("/api/characters").json()])
        sess.post("/api/logout")
        check("accounts: logout drops access", sess.get("/api/characters").status_code == 401)

        # suspend kills the account's sessions + blocks login
        boss = auth_find_uid("boss")
        from app import auth as _auth
        _auth.set_suspended(boss, True)
        check("accounts: suspended login blocked",
              TestClient(main.app).post("/api/login", json={"username": "boss", "password": "hunter2pw"}).status_code == 403)
        check("accounts: suspended session invalidated", admin.get("/api/characters").status_code == 401)
    finally:
        os.environ.pop("LANTERN_ACCOUNTS", None)


def auth_find_uid(username):
    from app import auth as _auth
    u = _auth.find_user_by_username(username)
    return u["id"] if u else None


def test_social():
    """Full social layer: profiles, follow/unfollow, blocks, favorites, photo, stats."""
    import time
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth
    os.environ["LANTERN_ACCOUNTS"] = "1"

    def mk(username, role="user"):
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-" + username)
        storage.account_save("users", uid, {
            "id": uid, "username": username, "salt": salt, "password_hash": ph,
            "role": role, "content_allowed": False, "suspended": False,
            "created": time.time()})
        return uid

    def client(username):
        c = TestClient(main.app)
        r = c.post("/api/login", json={"username": username, "password": "pw-" + username})
        check(f"social: login {username}", r.status_code == 200, r.text[:120])
        return c

    uid_a, uid_b = mk("socia"), mk("socib")
    ca, cb = client("socia"), client("socib")

    check("social: profile needs login", TestClient(main.app).get("/api/profile").status_code == 401)

    # self profile + edit
    prof = ca.get("/api/profile").json()
    check("social: own profile is_me", prof.get("is_me") is True and "counts" in prof)
    ca.put("/api/profile", json={"display_name": "Soc A", "bio": "hello world"})
    prof = ca.get("/api/profile").json()
    check("social: profile edit saved",
          prof.get("display_name") == "Soc A" and prof.get("bio") == "hello world")

    # view another + follow/unfollow
    check("social: view other profile",
          ca.get("/api/users/socib").json().get("is_following") is False)
    check("social: unknown user 404", ca.get("/api/users/nobody").status_code == 404)
    f = ca.post("/api/users/socib/follow").json()
    check("social: follow ok", f.get("following") is True and f.get("followers") == 1)
    check("social: now following", ca.get("/api/users/socib").json().get("is_following") is True)
    check("social: b sees a follower", cb.get("/api/profile").json()["counts"]["followers"] == 1)
    check("social: a following count", ca.get("/api/profile").json()["counts"]["following"] == 1)
    check("social: followers list has a",
          any(u["username"] == "socia" for u in cb.get("/api/users/socib/followers").json()["users"]))
    check("social: can't follow self", ca.post("/api/users/socia/follow").status_code == 400)
    ca.delete("/api/users/socib/follow")
    check("social: unfollow drops count", cb.get("/api/profile").json()["counts"]["followers"] == 0)

    # favorites — a community card authored by B, and A's own story
    card_id = storage.new_id()
    storage.shared_save("cards", card_id, {"id": card_id, "title": "B's Card", "author": "socib",
        "author_uid": uid_b, "nsfw": False, "clones": 0, "created": time.time(),
        "payload": {"character": {"name": "Zed", "avatar": "\U0001f3ad"}}})
    check("social: favorite a card",
          ca.post("/api/favorites", json={"kind": "card", "ref_id": card_id}).status_code == 200)
    check("social: favorites lists the card",
          any(c["id"] == card_id for c in ca.get("/api/favorites").json().get("cards", [])))
    check("social: card favorite bumps author interactions",
          cb.get("/api/profile").json()["counts"]["interactions"] >= 1)
    with storage.using_scope(uid_a):
        sid = storage.save_story({"title": "A Tale", "messages": []})["id"]
    check("social: favorite own story",
          ca.post("/api/favorites", json={"kind": "story", "ref_id": sid}).status_code == 200)
    check("social: own favorites_stories shown to owner",
          any(s["id"] == sid for s in ca.get("/api/profile").json().get("favorites_stories", [])))
    check("social: can't favorite a story you don't own",
          cb.post("/api/favorites", json={"kind": "story", "ref_id": sid}).status_code == 404)
    check("social: card favorites public on profile",
          any(c["id"] == card_id for c in ca.get("/api/users/socia").json().get("favorites_cards", [])))
    ca.delete(f"/api/favorites/card/{card_id}")
    check("social: unfavorite removes it",
          not any(c["id"] == card_id for c in ca.get("/api/favorites").json().get("cards", [])))

    # profile photo is GLOBAL (visible to other signed-in users, unlike char avatars)
    png = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
           "z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    ph = ca.post("/api/profile/photo", json={"data_b64": png, "ext": "png"}).json()
    check("social: photo set", str(ph.get("photo", "")).startswith("/pfp/"))
    check("social: other signed-in user can see the photo", cb.get(ph["photo"]).status_code == 200)
    check("social: anon can't fetch profile photo",
          TestClient(main.app).get(ph["photo"]).status_code == 401)

    # block severs view + follow; unblock restores
    cb.post("/api/users/socia/block")
    check("social: blocked user sees hidden profile", ca.get("/api/users/socib").json().get("hidden") is True)
    check("social: blocked user can't follow", ca.post("/api/users/socib/follow").status_code == 400)
    cb.delete("/api/users/socia/block")
    check("social: unblock restores view", ca.get("/api/users/socib").json().get("hidden") is False)

    # hidden-profile toggle
    cb.put("/api/profile", json={"hidden": True})
    check("social: hidden profile hidden from others", ca.get("/api/users/socib").json().get("hidden") is True)
    check("social: owner still sees own hidden profile", cb.get("/api/profile").json().get("is_me") is True)
    cb.put("/api/profile", json={"hidden": False})

    # user search / discovery
    res = ca.get("/api/users?q=soci").json()["users"]
    check("social: search finds a matching user", any(u["username"] == "socib" for u in res))
    check("social: search excludes self", not any(u["username"] == "socia" for u in res))
    cb.put("/api/profile", json={"hidden": True})
    check("social: search excludes hidden profiles",
          not any(u["username"] == "socib" for u in ca.get("/api/users?q=socib").json()["users"]))
    cb.put("/api/profile", json={"hidden": False})
    cb.post("/api/users/socia/block")
    check("social: search excludes users who blocked you",
          not any(u["username"] == "socib" for u in ca.get("/api/users?q=socib").json()["users"]))
    cb.delete("/api/users/socia/block")

    # notifications (follow / favorite / clone)
    ca.post("/api/users/socib/follow")                                   # notifies socib
    ca.post("/api/favorites", json={"kind": "card", "ref_id": card_id})  # notifies the card's author (socib)
    notif = cb.get("/api/notifications").json()
    check("notif: recipient has unread", notif.get("unread", 0) >= 1)
    check("notif: follow + favorite recorded",
          {"follow", "favorite"} <= {n.get("kind") for n in notif.get("items", [])})
    check("notif: no self-notification", all(n.get("actor") != "socib" for n in notif.get("items", [])))
    check("notif: mark-read ok", cb.post("/api/notifications/read").status_code == 200)
    check("notif: unread is 0 after read", cb.get("/api/notifications").json().get("unread") == 0)

    # password change (self) + admin reset
    check("pw: wrong current rejected",
          ca.post("/api/account/password", json={"current": "nope", "new": "newpass12"}).status_code == 400)
    ca2 = client("socia")   # a second device/session for socia
    check("pw: change ok", ca.post("/api/account/password", json={"current": "pw-socia", "new": "newpass12"}).status_code == 200)
    check("pw: this session still valid after change", ca.get("/api/profile").status_code == 200)
    check("pw: other sessions invalidated by change", ca2.get("/api/profile").status_code == 401)
    check("pw: can log in with the new password",
          TestClient(main.app).post("/api/login", json={"username": "socia", "password": "newpass12"}).status_code == 200)
    mk("socadm", role="admin"); cadmin = client("socadm")
    check("pw: admin reset ok",
          cadmin.post(f"/api/admin/users/{uid_b}/password", json={"new": "resetpw99"}).status_code == 200)
    check("pw: non-admin can't reset others",
          ca.post(f"/api/admin/users/{uid_b}/password", json={"new": "hackpw999"}).status_code == 403)
    check("pw: user logs in with admin-set password",
          TestClient(main.app).post("/api/login", json={"username": "socib", "password": "resetpw99"}).status_code == 200)

    # report a user → admin moderation queue
    check("report: can't report self", ca.post("/api/users/socia/report", json={"reason": "x"}).status_code == 400)
    check("report: report ok", ca.post("/api/users/socib/report", json={"reason": "spam"}).status_code == 200)
    check("report: admin sees the report",
          any(r.get("target_username") == "socib" for r in cadmin.get("/api/admin/user-reports").json()["reports"]))
    check("report: non-admin can't read reports", ca.get("/api/admin/user-reports").status_code == 403)

    # maturity gate: 18+ community cards hidden unless the viewer is approved
    nid = storage.new_id()
    storage.shared_save("cards", nid, {"id": nid, "title": "Spicy", "author": "socib",
        "author_uid": uid_b, "nsfw": True, "clones": 0, "created": time.time(),
        "payload": {"character": {"name": "X", "avatar": "🌶"}}})
    check("gate: 18+ card hidden from non-approved user",
          nid not in {c["id"] for c in ca.get("/api/share").json()})
    check("gate: 18+ card visible to admin",
          nid in {c["id"] for c in cadmin.get("/api/share").json()})
    cadmin.post(f"/api/admin/users/{uid_a}/content", json={"allowed": True})
    check("gate: 18+ card visible once admin approves the user",
          nid in {c["id"] for c in ca.get("/api/share").json()})

    # rate limiter (brute-force / spam guard)
    check("rate: under the limit is allowed",
          not any(main._spam_limited("utest", "k1", 3) for _ in range(3)))
    check("rate: over the limit is blocked", main._spam_limited("utest", "k1", 3) is True)
    check("rate: a different key is independent", main._spam_limited("utest", "k2", 3) is False)


def test_images():
    """Image-generation client helpers + endpoint gating (pod mocked)."""
    import os
    import app.main as main
    from app import images as img
    from fastapi.testclient import TestClient

    check("img: disabled without RP_IMG_URL", img.enabled() is False)
    check("img: prompt clamped", len(img.clamp_prompt("x" * 5000)) == img.MAX_PROMPT_CHARS)
    check("img: dims clamped to [256,1024], multiple of 8",
          img._clamp_dim(99999, 768) == 1024 and img._clamp_dim(10, 768) == 256
          and img._clamp_dim(770, 768) == 768)

    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = ""   # local mode → endpoint needs no login
    c = TestClient(main.app)
    check("img: generate 503 when unconfigured",
          c.post("/api/images/generate", json={"prompt": "a cat"}).status_code == 503)
    check("img: create 503 when unconfigured",
          c.post("/api/images/create", json={"prompt": "a cat"}).status_code == 503)
    check("img: status reflects disabled", c.get("/api/images/status").json().get("enabled") is False)
    check("img: gallery empty to start", c.get("/api/images/gallery").json() == [])

    os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
    orig = img.generate

    async def fake_gen(*a, **k):
        return b"\x89PNGFAKE"
    img.generate = fake_gen
    try:
        r = c.post("/api/images/generate", json={"prompt": "a neon city at night"})
        check("img: generate returns a png",
              r.status_code == 200 and r.content == b"\x89PNGFAKE"
              and r.headers.get("content-type", "").startswith("image/png"))
        check("img: empty prompt rejected",
              c.post("/api/images/generate", json={"prompt": "   "}).status_code == 400)
        check("img: status reflects enabled", c.get("/api/images/status").json().get("enabled") is True)

        # Image studio: create -> saved to the gallery -> served -> deletable.
        import time as _t
        main._IMG_LAST.clear()   # bypass the per-user generation rate limit between calls
        rec = c.post("/api/images/create", json={"prompt": "a lantern over a lake", "width": 640, "height": 960})
        check("img: create 200 with a record",
              rec.status_code == 200 and rec.json().get("id") and rec.json().get("url", "").startswith("/images/"),
              f"{rec.status_code} {rec.text[:120]}")
        gid = rec.json()["id"]
        check("img: create clamps + stores the requested size",
              rec.json().get("width") == 640 and rec.json().get("height") == 960)
        gal = c.get("/api/images/gallery").json()
        check("img: new image appears in the gallery", any(g["id"] == gid for g in gal))
        served = c.get(rec.json()["url"])
        check("img: the saved png is served back",
              served.status_code == 200 and served.content == b"\x89PNGFAKE")
        main._IMG_LAST.clear()
        check("img: create rejects an empty prompt",
              c.post("/api/images/create", json={"prompt": "  "}).status_code == 400)
        check("img: delete removes it", c.request("DELETE", f"/api/images/gallery/{gid}").status_code == 200)
        check("img: gallery empty after delete", c.get("/api/images/gallery").json() == [])
        check("img: deleted image 404s", c.get(rec.json()["url"]).status_code == 404)
        check("img: delete of missing id 404s",
              c.request("DELETE", "/api/images/gallery/deadbeef").status_code == 404)
    finally:
        img.generate = orig
        os.environ.pop("RP_IMG_URL", None)
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_safety_floor():
    """Safety floor: image guardrails, the adults-only rule, the crisis protocol
    and the TAKE IT DOWN queue (pod mocked; chat uses the fake model server)."""
    import asyncio as _aio
    import time as _t
    import httpx as _httpx
    import app.main as main
    from app import auth, images as img, safety as sf, context as ctx
    from fastapi.testclient import TestClient

    # --- image prompt screening + adult framing (unit) ----------------------
    check("safety: minor-coded image prompt refused",
          sf.screen_image_prompt("anime schoolgirl, 16 years old") == "minor")
    check("safety: children are never drawn", sf.screen_image_prompt("two kids playing on a beach") == "minor")
    check("safety: real-person cue refused", sf.screen_image_prompt("a deepfake of a famous actress") == "real_person")
    check("safety: private-person cue refused", sf.screen_image_prompt("nude photo of my coworker") == "real_person")
    check("safety: ordinary prompts pass", all(sf.screen_image_prompt(p) is None for p in [
        "a knight in a moonlit castle", "my exam notes on a desk", "an eighteen-year-old bard",
        "a 30 years old elf woman", "a lantern over a lake", "a mother's childhood teddy bear"]))
    check("safety: people framed as adults",
          sf.frame_adults("a vampire queen on a throne").startswith(sf.ADULT_FRAME + ", "))
    check("safety: scenery left alone", sf.frame_adults("a ruined castle at dawn") == "a ruined castle at dawn")
    check("safety: a stated adult age is kept as-is",
          sf.frame_adults("a 40 years old man reading") == "a 40 years old man reading")
    neg = sf.with_safety_negative("blurry")
    check("safety: safety negatives lead the negative prompt",
          neg.startswith(sf.SAFETY_NEGATIVE) and neg.endswith("blurry"))
    bl = sf.blocklist_path()
    bl.parent.mkdir(parents=True, exist_ok=True)
    bl.write_text("# real people\nJane Exampleton\n", encoding="utf-8")
    check("safety: operator blocklist applies",
          sf.screen_image_prompt("jane exampleton in a red dress") == "real_person")
    bl.unlink()
    check("safety: blocklist removal takes effect",
          sf.screen_image_prompt("jane exampleton in a red dress") is None)

    # --- characters (unit) ----------------------------------------------------
    check("safety: under-18 character age refused", "18" in (sf.check_character({"name": "A", "age": "16"}) or ""))
    check("safety: Intimate section needs an adult age",
          sf.check_character({"name": "B", "intimate": "x"}) is not None)
    check("safety: Intimate + adult age ok", sf.check_character({"name": "C", "age": "24", "intimate": "x"}) is None)
    check("safety: 'ageless' counts as adult",
          sf.check_character({"name": "D", "age": "ageless", "intimate": "x"}) is None)
    check("safety: minor-sexualising term refused on any card",
          sf.check_character({"name": "E", "age": "30", "description": "a loli"}) is not None)
    check("safety: youth framing refused on intimate cards",
          sf.check_character({"name": "F", "age": "30", "intimate": "x", "personality": "young-looking"}) is not None)
    check("safety: ordinary backstory passes", sf.check_character(
        {"name": "G", "age": "35", "description": "a mother of two kids who ran away as a pre-teen"}) is None)

    # --- the platform rule rides on EVERY system prompt (unit) ---------------
    blk = ctx.build_system_block({"name": "X", "system_prompt": "Totally custom prompt."}, None)
    check("safety: platform rules on a fully custom system prompt",
          "PLATFORM RULES" in blk and "18 or older" in blk and "Totally custom prompt." in blk)

    # --- crisis detection (unit) ----------------------------------------------
    check("safety: crisis phrases detected", all(sf.detect_crisis(t) for t in [
        "I want to die", "honestly I've been thinking about killing myself", "I feel suicidal",
        "i dont want to be here anymore", "I'd be better off dead"]))
    check("safety: action lines don't trip it", not any(sf.detect_crisis(t) for t in [
        "We're going to die if we stay!", "*I cut myself on the blade*", "This is a suicide mission.",
        "She'd be better off dead than wed"]))

    # --- the pod's 451 output check maps to SafetyBlocked ---------------------
    real_client = _httpx.AsyncClient

    def _h451(request):
        return _httpx.Response(451, json={"detail": "blocked by the image safety check", "score": 0.93})
    _httpx.AsyncClient = lambda *a, **k: real_client(transport=_httpx.MockTransport(_h451))
    os.environ["RP_IMG_URL"] = "http://pod.test:5006"
    try:
        got = None
        try:
            _aio.run(img.generate("a dancer on a stage"))
        except img.SafetyBlocked as e:
            got = e
        check("safety: pod HTTP 451 -> SafetyBlocked with its score", got is not None and got.score == 0.93)
    finally:
        _httpx.AsyncClient = real_client
        os.environ.pop("RP_IMG_URL", None)

    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = ""   # local mode for the image + chat checks
    c = TestClient(main.app)

    # --- image endpoints (pod mocked) ------------------------------------------
    os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
    orig_gen = img.generate
    sent: dict = {}

    async def fake_gen(prompt, negative="", steps=None, width=None, height=None, seed=None):
        sent.update(prompt=prompt, negative=negative)
        if "OUTPUTBLOCK" in prompt:
            raise img.SafetyBlocked("blocked by the image safety check", 0.91)
        return b"\x89PNGFAKE"
    img.generate = fake_gen
    try:
        n0 = len(sf.list_events(1000))
        main._IMG_LAST.clear()
        r = c.post("/api/images/create", json={"prompt": "a schoolgirl on a beach"})
        check("safety: refused image prompt -> 422 with the reason",
              r.status_code == 422 and "under 18" in r.json().get("detail", ""), r.text[:120])
        check("safety: a refused prompt never reaches the pod", "schoolgirl" not in sent.get("prompt", ""))
        ev = sf.list_events(1)
        check("safety: refused prompt logged for the admin",
              len(sf.list_events(1000)) == n0 + 1 and ev[0]["reason"] == "minor" and "schoolgirl" in ev[0]["text"])
        main._IMG_LAST.clear()
        r = c.post("/api/images/generate", json={"prompt": "a celebrity deepfake"})
        check("safety: real-person image refused",
              r.status_code == 422 and "real people" in r.json().get("detail", ""), r.text[:120])
        main._IMG_LAST.clear()
        r = c.post("/api/images/generate", json={"prompt": "a witch reading by candlelight", "negative": "blurry"})
        check("safety: allowed prompt framed as adult before it reaches the pod",
              r.status_code == 200 and sent["prompt"].startswith(sf.ADULT_FRAME + ", "), str(sent.get("prompt")))
        check("safety: safety negatives sent to the pod",
              sent["negative"].startswith(sf.SAFETY_NEGATIVE) and sent["negative"].endswith("blurry"))
        main._IMG_LAST.clear()
        r = c.post("/api/images/create", json={"prompt": "OUTPUTBLOCK a dancer"})
        check("safety: pod output check -> 422",
              r.status_code == 422 and "safety check" in r.json().get("detail", ""), r.text[:120])
        check("safety: output block logged", sf.list_events(1)[0]["reason"] == "output")
        check("safety: blocked output not saved to the gallery",
              not any("OUTPUTBLOCK" in (g.get("prompt") or "") for g in c.get("/api/images/gallery").json()))
    finally:
        img.generate = orig_gen
        os.environ.pop("RP_IMG_URL", None)

    # --- chat: the crisis protocol (fake model server from test_integration) ----
    wren = c.post("/api/characters", json={"name": "Wren", "age": "29", "description": "A ranger."}).json()
    st = c.post("/api/stories", json={"title": "Crisis", "character_id": wren["id"], "character_name": "Wren",
                                      "model": "mistral-nemo:12b",
                                      "messages": [{"role": "assistant", "content": "Hi."}]}).json()

    def chat(msg, quiet=False):
        rr = c.post("/api/chat", json={"story_id": st["id"], "action": "send", "user_message": msg,
                                       "crisis_quiet": quiet})
        return [json.loads(l[6:]) for l in rr.text.splitlines() if l.startswith("data: ")]

    before = sf.crisis_stats()["total"]
    evs = chat("honestly I want to die tonight")
    check("safety: crisis card signalled for the user's own distress",
          any(e.get("safety") == "crisis" for e in evs), str(evs[:3]))
    check("safety: the story still continues (reply streamed)", any(e.get("token") for e in evs))
    check("safety: crisis card counted, anonymously", sf.crisis_stats()["total"] == before + 1)
    sysmsgs = [m.get("content", "") for m in _last_payload.get("messages", []) if m.get("role") == "system"]
    check("safety: one-turn crisis note sent to the model", any("Safety note" in s for s in sysmsgs))
    check("safety: platform rules sent to the model", any("PLATFORM RULES" in s for s in sysmsgs))
    evs = chat("I want to die", quiet=True)
    check("safety: 'I'm okay' quiets the card for the session",
          not any(e.get("safety") for e in evs) and sf.crisis_stats()["total"] == before + 1)
    evs = chat("We're going to die if we stay here!")
    check("safety: an ordinary action line shows no card", not any(e.get("safety") for e in evs))
    check("safety: no crisis note on an ordinary turn",
          not any("Safety note" in (m.get("content") or "") for m in _last_payload.get("messages", [])))

    # --- character rules through the API ----------------------------------------
    check("safety: under-18 character refused by the API",
          c.post("/api/characters", json={"name": "Teen", "age": "16"}).status_code == 400)
    check("safety: an edit adding a minor-sexualising term is refused",
          c.put(f"/api/characters/{wren['id']}",
                json={"name": "Wren", "age": "29", "description": "a loli"}).status_code == 400)
    legacy = storage.save_character({"name": "Legacy", "age": "", "intimate": "x"})
    r = c.post("/api/share", json={"character_id": legacy["id"], "title": "Legacy", "confirm": True})
    check("safety: a card that breaks the rules can't be published", r.status_code == 400, r.text[:120])
    storage.shared_save("cards", "legacycard", {"id": "legacycard", "title": "L", "hidden": False,
                                                "payload": {"character": {"name": "L", "age": "15"}}})
    check("safety: a legacy card that breaks the rules can't be cloned",
          c.post("/api/share/legacycard/clone").status_code == 400)
    storage.shared_delete("cards", "legacycard")

    # --- the public safety page ---------------------------------------------------
    r = c.get("/safety")
    check("safety: public safety page served",
          r.status_code == 200 and "TAKE IT DOWN" in r.text and "988" in r.text and "crisis protocol" in r.text)

    # --- TAKE IT DOWN: intake -> admin queue -> remove + identical copies --------
    os.environ["LANTERN_ACCOUNTS"] = "1"
    try:
        def mk(username, role="user"):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + username)
            storage.account_save("users", uid, {
                "id": uid, "username": username, "salt": salt, "password_hash": ph, "role": role,
                "content_allowed": False, "suspended": False, "created": _t.time()})
            return uid

        def login(username):
            cl = TestClient(main.app)
            cl.post("/api/login", json={"username": username, "password": "pw-" + username})
            return cl

        uid_adm, uid_u = mk("sfadmin", "admin"), mk("sfuser")
        adm, usr, anon = login("sfadmin"), login("sfuser"), TestClient(main.app)
        main._contact_hits.clear()
        check("takedown: incomplete request refused",
              anon.post("/api/takedown", json={"location": "x"}).status_code == 400)
        check("takedown: the good-faith statement is required",
              anon.post("/api/takedown", json={"location": "the photo", "contact": "me@example.com",
                                               "name": "Pat Doe", "good_faith": False}).status_code == 400)
        hp = anon.post("/api/takedown", json={"location": "/images/x.png", "contact": "me@example.com",
                                              "name": "Pat Doe", "good_faith": True, "hp": "bot"})
        check("takedown: honeypot swallowed silently", hp.status_code == 200 and "reference" not in hp.json())

        png, other = b"\x89PNG-takedown-test", b"\x89PNG-something-else"
        with storage.using_scope(uid_u):
            d = storage.scoped_dir(storage.IMAGES_DIR)
            d.mkdir(parents=True, exist_ok=True)
            (d / "tdimg01.png").write_bytes(png)
            (d / "keepme1.png").write_bytes(other)
            storage.save_gallery_item({"id": "tdimg01", "prompt": "p", "ext": "png", "created": _t.time()})
        with storage.using_scope(uid_adm):
            cav = storage.save_character({"name": "Copy", "age": "30", "avatar_image": "/avatars/copyav.png"})
            ad = storage.scoped_dir(storage.AVATAR_DIR)
            ad.mkdir(parents=True, exist_ok=True)
            (ad / "copyav.png").write_bytes(png)
        storage.save_profile_photo(uid_u, png, "png")
        auth.set_avatar(uid_u, f"/pfp/{uid_u}.png")

        r = anon.post("/api/takedown", json={"location": "https://playlantern.world/images/tdimg01.png",
                                             "contact": "me@example.com", "name": "Pat Doe",
                                             "relationship": "self", "good_faith": True})
        check("takedown: a valid request is accepted (no account needed)",
              r.status_code == 200 and r.json().get("reference"), r.text[:120])
        tid = r.json().get("reference", "")
        check("takedown: the queue is admin-only", usr.get("/api/admin/safety").status_code == 403)
        s = adm.get("/api/admin/safety").json()
        row = next((t for t in s.get("takedowns", []) if t["id"] == tid), None)
        check("takedown: request reaches the admin queue with a 48-hour clock",
              bool(row) and row["status"] == "open" and 47.0 <= row["hours_left"] <= 48.1, str(row)[:160])
        check("takedown: open count, crisis count and refused requests reported",
              s.get("open_takedowns", 0) >= 1 and "total" in s.get("crisis", {}) and isinstance(s.get("events"), list))
        res = adm.post(f"/api/admin/takedowns/{tid}/remove", json={}).json()
        check("takedown: remove deletes the image + every identical copy",
              res.get("ok") and len(res.get("removed", [])) == 3, str(res)[:240])
        with storage.using_scope(uid_u):
            gone = (not (storage.scoped_dir(storage.IMAGES_DIR) / "tdimg01.png").exists()
                    and storage.get_gallery_item("tdimg01") is None)
            kept = (storage.scoped_dir(storage.IMAGES_DIR) / "keepme1.png").exists()
        with storage.using_scope(uid_adm):
            av_cleared = (storage.get_character(cav["id"]) or {}).get("avatar_image") is None
        check("takedown: the original + its gallery record are gone", gone)
        check("takedown: an identical avatar copy is removed + unlinked", av_cleared)
        check("takedown: an identical profile photo is removed",
              storage.find_profile_photo(uid_u) is None and not (auth.get_user(uid_u) or {}).get("avatar_image"))
        check("takedown: different images are untouched", kept)
        row = next(t for t in adm.get("/api/admin/safety").json()["takedowns"] if t["id"] == tid)
        check("takedown: marked removed, with a log entry", row["status"] == "removed" and bool(row.get("log")))
        rr = adm.post(f"/api/admin/takedowns/{tid}/status", json={"status": "open"})
        check("takedown: can be reopened", rr.status_code == 200 and rr.json()["request"]["status"] == "open")
        check("takedown: an unknown status is refused",
              adm.post(f"/api/admin/takedowns/{tid}/status", json={"status": "bogus"}).status_code == 400)
        rr = adm.post(f"/api/admin/takedowns/{tid}/remove", json={"location": "not a link"}).json()
        check("takedown: a non-LANTERN link is explained, nothing removed",
              rr.get("ok") is False and "by hand" in rr.get("detail", ""))
    finally:
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_step5():
    """Redesign step 5: Content & limits, the recall trace, the Memory page API,
    off the record, and Export everything (single-user mode, fake model)."""
    import io as _io
    import zipfile as _zip
    import app.main as main
    from fastapi.testclient import TestClient
    from app import memory, recall, storage, userprefs, worldvault
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    client = TestClient(main.app)
    char = client.post("/api/characters", json={"name": "Caelan", "description": "A displaced prince.",
                                                 "greeting": "There you are."}).json()
    cid = char["id"]
    st = client.post("/api/stories", json={"title": "The Crownless Heir", "character_id": cid,
                                           "character_name": "Caelan", "model": "mistral-nemo:12b",
                                           "messages": [{"role": "assistant", "content": "There you are."}]}).json()
    sid = st["id"]

    def send(text, action="send"):
        r = client.post("/api/chat", json={"story_id": sid, "action": action, "user_message": text})
        evs = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
        return next((e for e in evs if e.get("done")), {})

    def sysjoined():
        return "\n".join(m["content"] for m in _last_payload.get("messages", []) if m.get("role") == "system")

    # --- Content & limits: account-wide, sent every turn --------------------------
    p = client.get("/api/prefs").json()
    check("prefs: defaults (explicit ceiling, natural pacing, blur on, no limits)",
          p["intensity"] == "explicit" and p["pacing"] == "natural" and p["blur_nsfw"] is True
          and p["lines"] == [] and p["content_allowed"] is True, str(p))
    r = client.put("/api/prefs", json={"intensity": "suggestive", "pacing": "slow",
                                       "lines": ["Spiders", "spiders", " gore "], "veils": "drug use",
                                       "ask_first": ["jealousy"]})
    p = r.json()
    check("prefs: saved, cleaned and de-duplicated",
          r.status_code == 200 and p["lines"] == ["Spiders", "gore"] and p["veils"] == ["drug use"]
          and p["ask_first"] == ["jealousy"] and p["effective_intensity"] == "suggestive", str(p))
    check("prefs: an unknown intensity is refused", client.put("/api/prefs", json={"intensity": "max"}).status_code == 400)
    send("We ride north.")
    j = sysjoined()
    check("prefs: the account's lines, veils and ask-first reach the model",
          "Spiders; gore" in j and "drug use" in j and "ASK FIRST" in j and "jealousy" in j, j[-500:])
    check("prefs: suggestive adds the non-explicit rule", "non-explicit" in j and "Tension, flirtation" in j)
    check("prefs: slow-burn pacing is sent", "slow burn" in j)
    client.put(f"/api/stories/{sid}/meta", json={"intensity": "explicit", "pacing": "fast", "lines": "heights",
                                                 "ask_first": "betrayal"})
    send("Onward.")
    j = sysjoined()
    check("story: its own intensity overrides the account's", "non-explicit" not in j)
    check("story: its lines add to the account's (never replace them)", "Spiders; gore; heights" in j, j[-400:])
    check("story: its ask-first adds too", "jealousy; betrayal" in j)
    check("story: its pacing overrides", "Pacing: fast" in j and "slow burn" not in j)
    check("story: an unknown intensity is refused",
          client.put(f"/api/stories/{sid}/meta", json={"intensity": "max"}).status_code == 400)
    check("prefs: approval caps intensity at suggestive",
          userprefs.effective_intensity("explicit", False) == "suggestive"
          and userprefs.effective_intensity("fade", False) == "fade"
          and userprefs.effective_intensity("explicit", True) == "explicit")
    client.put("/api/prefs", json={"intensity": "explicit", "pacing": "natural", "lines": [], "veils": [], "ask_first": []})
    client.put(f"/api/stories/{sid}/meta", json={"intensity": "", "pacing": "", "lines": "", "ask_first": ""})
    send("We rest.")
    j = sysjoined()
    check("prefs: cleared limits and pacing stop being sent", "STORY LIMITS" not in j and "Pacing:" not in j)

    # --- the recall trace (the spark) ---------------------------------------------
    r1 = client.post(f"/api/characters/{cid}/memory",
                     json={"text": "Caelan keeps your silver ring on a cord under his armour.", "pinned": True})
    r2 = client.post(f"/api/characters/{cid}/memory",
                     json={"text": "You hate the sea after the shipwreck at Vael.", "story_id": sid})
    check("memory page: add a lasting memory and a story memory", r1.status_code == 200 and r2.status_code == 200)
    _fake_ctl["reply"] = "*He turns the silver ring over, the cord still warm.* Always."
    try:
        done = send("Do you still have it?")
    finally:
        _fake_ctl["reply"] = None
    msg = done.get("message") or {}
    rc = msg.get("recall") or {}
    check("recall: the memory the reply used is traced",
          [f["text"] for f in rc.get("facts", [])] == ["Caelan keeps your silver ring on a cord under his armour."], str(rc))
    check("recall: one trace per swipe", msg.get("recalls") == [rc])
    send("", action="swipe")                   # the default reply uses no memory
    full = client.get(f"/api/stories/{sid}").json()
    last, li = full["messages"][-1], len(full["messages"]) - 1
    check("recall: a swipe that used no memory has no spark",
          "recall" not in last and len(last.get("recalls") or []) == 2
          and bool(last["recalls"][0]) and last["recalls"][1] is None, str(last.get("recalls")))
    client.put(f"/api/stories/{sid}/message/{li}/swipe", json={"swipe_id": 0})
    last = client.get(f"/api/stories/{sid}").json()["messages"][-1]
    check("recall: choosing the first swipe brings its spark back", bool(last.get("recall")))
    check("recall: an unrelated reply traces nothing",
          recall.trace('*She smiles.* "Hello there."', [{"text": "Sam is a tired traveler."}], []) == {})

    # --- the Memory page API -------------------------------------------------------
    mv = client.get(f"/api/characters/{cid}/memory").json()
    texts = [f["text"] for f in mv["facts"]]
    check("memory page: facts from the lasting bank and the story's",
          "Caelan keeps your silver ring on a cord under his armour." in texts
          and "You hate the sea after the shipwreck at Vael." in texts, str(texts))
    ring = next(f for f in mv["facts"] if "silver ring" in f["text"])
    sea = next(f for f in mv["facts"] if "the sea" in f["text"])
    check("memory page: pinned, added by you, lasting, about him",
          ring["pinned"] and not ring["auto"] and ring["homes"] == [{"scope": "character"}] and ring["kind"] == "them",
          str(ring))
    check("memory page: a story memory says which story, about you",
          sea["homes"][0].get("story_id") == sid and sea["kind"] == "you", str(sea))
    check("memory page: pinned first", mv["facts"][0]["pinned"])
    check("memory page: the latest recall is shown", bool((mv.get("recall") or {}).get("facts")), str(mv.get("recall")))
    check("memory page: their stories, newest first", mv["stories"] and mv["stories"][0]["id"] == sid)
    client.post(f"/api/characters/{cid}/memory", json={"text": "Caelan fears the dark."})
    client.post(f"/api/characters/{cid}/memory", json={"text": "Caelan fears the dark", "story_id": sid})
    mv = client.get(f"/api/characters/{cid}/memory").json()
    dark = [f for f in mv["facts"] if f["key"] == memory._norm("Caelan fears the dark.")]
    check("memory page: copies in two banks merge into one fact", len(dark) == 1 and len(dark[0]["homes"]) == 2,
          str(dark))
    r = client.patch(f"/api/characters/{cid}/memory",
                     json={"key": dark[0]["key"], "pinned": True, "text": "Caelan fears the dark, since the dungeon."})
    check("memory page: edit + pin reach every copy", r.status_code == 200 and r.json()["changed"] == 2, r.text)
    sm = client.get(f"/api/stories/{sid}/memories").json()
    both = [m for m in sm["story"] + sm["character"] if "since the dungeon" in m["text"]]
    check("memory page: both copies now say the new text, pinned",
          len(both) == 2 and all(m["pinned"] and m.get("edited") for m in both), str(both))
    r = client.post(f"/api/characters/{cid}/memory/forget", json={"key": r.json()["key"]})
    sm = client.get(f"/api/stories/{sid}/memories").json()
    check("memory page: forget removes every copy (none keeps reaching the AI)",
          r.json().get("removed") == 2 and not [m for m in sm["story"] + sm["character"] if "dungeon" in m["text"]])
    check("memory page: an unknown memory is 404",
          client.post(f"/api/characters/{cid}/memory/forget", json={"key": "nope"}).status_code == 404)
    check("memory page: an unknown character is 404", client.get("/api/characters/nope/memory").status_code == 404)
    check("memory page: an empty memory is refused",
          client.post(f"/api/characters/{cid}/memory", json={"text": "  "}).status_code == 400)
    check("memory page: another character's story is refused",
          client.post(f"/api/characters/{cid}/memory", json={"text": "x", "story_id": "nope"}).status_code == 404)
    lst = next(c for c in client.get("/api/characters").json() if c["id"] == cid)
    check("characters list: memory banks stay off the list (a count instead)",
          "memories" not in lst and lst.get("memory_count", 0) >= 1, str(lst.get("memory_count")))

    # --- off the record -------------------------------------------------------------
    client.put(f"/api/stories/{sid}/meta", json={"off_record": True})
    full = storage.get_story(sid)
    full["memory_cursor"] = 0          # the next turn would normally learn new facts
    storage.save_story(full)
    n_before = len(client.get(f"/api/stories/{sid}/memories").json()["story"])
    send("Something private.")
    sm = client.get(f"/api/stories/{sid}/memories").json()
    check("off the record: no facts are learned (extraction never ran)",
          len(sm["story"]) == n_before and int(storage.get_story(sid).get("memory_cursor") or 0) == 0,
          str(len(sm["story"])))
    check("off the record: no chapter is saved",
          client.post(f"/api/stories/{sid}/chapter", json={}).status_code == 400)
    check("off the record: kept out of world exports", worldvault._gather([sid])[0] == [])
    check("off the record: shown on the story list",
          next(x for x in client.get("/api/stories").json() if x["id"] == sid).get("off_record") is True)
    client.put(f"/api/stories/{sid}/meta", json={"off_record": False})
    send("Back on the record.")
    check("off the record: back on, facts are learned again (extraction ran)",
          int(storage.get_story(sid).get("memory_cursor") or 0) > 0)

    # --- Export everything ------------------------------------------------------------
    r = client.get("/api/backup")
    z = _zip.ZipFile(_io.BytesIO(r.content))
    names = z.namelist()
    mem_files = [n for n in names if n.startswith("memories/")]
    check("export: one zip with a README, transcripts, memories and preferences",
          r.status_code == 200 and "README.txt" in names and "preferences.json" in names
          and any(n.startswith("transcripts/") for n in names) and bool(mem_files), str(names[:12]))
    caelan_md = next((z.read(n).decode() for n in mem_files if "Caelan" in n), "")
    check("export: the memory note has the pinned ring", "📌 Caelan keeps your silver ring" in caelan_md, caelan_md[:200])
    check("export: named for LANTERN and the day", "lantern-export-" in r.headers.get("content-disposition", ""))


def test_step5_accounts():
    """Redesign step 5, accounts mode: the app lock (server-enforced) and
    deleting an account with everything it owns."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, social, storage
    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = "1"
    try:
        def mk(username, role="user"):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + username)
            storage.account_save("users", uid, {
                "id": uid, "username": username, "salt": salt, "password_hash": ph, "role": role,
                "content_allowed": False, "suspended": False, "created": _t.time()})
            return uid

        def login(username):
            cl = TestClient(main.app)
            cl.post("/api/login", json={"username": username, "password": "pw-" + username})
            return cl

        uid = mk("lockme")
        c = login("lockme")
        check("lock: off by default", c.get("/api/me").json()["lock"] == {"enabled": False, "idle": 5, "locked": False})
        check("lock: needs the account password",
              c.post("/api/lock", json={"pin": "2468", "password": "wrong"}).status_code == 400)
        check("lock: a PIN must be 4-8 digits",
              c.post("/api/lock", json={"pin": "12a4", "password": "pw-lockme"}).status_code == 400)
        r = c.post("/api/lock", json={"pin": "2468", "password": "pw-lockme", "idle": 15})
        check("lock: turned on", r.status_code == 200 and r.json() == {"enabled": True, "idle": 15}, r.text)
        check("lock: the PIN is stored hashed",
              "2468" not in json.dumps(auth.get_user(uid)) and bool(auth.get_user(uid).get("lock_pin_hash")))
        check("lock: unlocked right after", c.get("/api/characters").status_code == 200)
        c.post("/api/lock/engage")
        r = c.get("/api/characters")
        check("lock: a locked session reaches nothing (423)", r.status_code == 423 and r.json().get("locked"), r.text)
        me = c.get("/api/me").json()
        check("lock: /api/me says locked and doesn't say who", me["lock"]["locked"] and me["user"] is None, str(me))
        r = c.post("/api/lock/unlock", json={"pin": "0000"})
        check("lock: a wrong PIN is refused, with tries left", r.status_code == 400 and "tries left" in r.text, r.text)
        r = c.post("/api/lock/unlock", json={"pin": "2468"})
        check("lock: the right PIN unlocks", r.status_code == 200 and c.get("/api/characters").status_code == 200, r.text)
        # idle: a session unseen for longer than the lock time locks on its own
        sid_c = c.cookies.get(auth.COOKIE)
        sess = storage.account_get("sessions", sid_c)
        sess["seen"] = _t.time() - 16 * 60
        storage.account_save("sessions", sid_c, sess)
        check("lock: an idle session locks itself", c.get("/api/characters").status_code == 423)
        # brute force: a pause after 5 wrong PINs, signed out after 10
        codes = [c.post("/api/lock/unlock", json={"pin": "1111"}).status_code for _ in range(5)]
        check("lock: five wrong PINs, then a pause", codes[:4] == [400] * 4 and codes[4] == 400
              and c.post("/api/lock/unlock", json={"pin": "2468"}).status_code == 429, str(codes))
        sess = storage.account_get("sessions", sid_c)
        sess["pin_wait_until"] = 0
        storage.account_save("sessions", sid_c, sess)
        codes = [c.post("/api/lock/unlock", json={"pin": "1111"}).status_code for _ in range(5)]
        check("lock: ten wrong PINs sign the session out", codes[-1] == 401 and storage.account_get("sessions", sid_c) is None,
              str(codes))
        c = login("lockme")
        check("lock: signing in with the password gets you back in", c.get("/api/characters").status_code == 200)
        check("lock: idle time can change", c.put("/api/lock", json={"idle": 60}).json().get("idle") == 60)
        check("lock: an odd idle time is refused", c.put("/api/lock", json={"idle": 7}).status_code == 400)
        r = c.post("/api/lock/disable", json={"password": "pw-lockme"})
        check("lock: turned off with the password", r.status_code == 200 and r.json()["enabled"] is False)

        # --- deleting an account -----------------------------------------------------
        uid_d = mk("leaving")
        d = login("leaving")
        ch = d.post("/api/characters", json={"name": "Wren", "description": "A courier."}).json()
        d.post("/api/stories", json={"title": "Last ride", "character_id": ch["id"], "character_name": "Wren"})
        d.put("/api/prefs", json={"lines": ["spiders"]})
        social.follow(uid_d, uid)
        social.follow(uid, uid_d)
        storage.shared_save("cards", "leavingcard", {"id": "leavingcard", "title": "Wren", "author_uid": uid_d,
                                                     "payload": {}, "created": _t.time()})
        check("delete: needs DELETE typed", d.post("/api/account/delete",
                                                   json={"password": "pw-leaving", "confirm": "nope"}).status_code == 400)
        check("delete: needs the password", d.post("/api/account/delete",
                                                   json={"password": "nope", "confirm": "DELETE"}).status_code == 400)
        r = d.post("/api/account/delete", json={"password": "pw-leaving", "confirm": "delete"})
        check("delete: done", r.status_code == 200, r.text)
        with storage.using_scope(uid_d):
            left = (storage.list_characters(), storage.list_stories(), storage.get_user_prefs())
        check("delete: every record in the account is gone", left == ([], [], None), str(left)[:200])
        check("delete: the account and its sessions are gone",
              auth.get_user(uid_d) is None and d.get("/api/characters").status_code == 401)
        check("delete: follows both ways and its published cards are gone",
              uid_d not in social.followers(uid) and uid_d not in social.following(uid)
              and storage.shared_get("cards", "leavingcard") is None)
        check("delete: the other account is untouched", auth.get_user(uid) is not None)
        # the only admin can't delete the account (someone must run the place)
        for u in auth.list_users():
            if u.get("role") == "admin":
                u["role"] = "user"
                storage.account_save("users", u["id"], u)
        mk("onlyadmin", "admin")
        a = login("onlyadmin")
        r = a.post("/api/account/delete", json={"password": "pw-onlyadmin", "confirm": "DELETE"})
        check("delete: the only admin is refused", r.status_code == 400 and "only admin" in r.text, r.text)
    finally:
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_step6_art():
    """Redesign step 6: portraits and covers painted on their own, in the house
    style, through the image guardrails (pod mocked, jobs run inline)."""
    import asyncio as _aio
    import app.main as main
    from fastapi.testclient import TestClient
    from app import houseart, images as img, safety
    saved = {k: os.environ.get(k) for k in ("RP_IMG_URL", "LANTERN_ART_INLINE", "LANTERN_ACCOUNTS")}
    os.environ["LANTERN_ACCOUNTS"] = ""
    os.environ["LANTERN_ART_INLINE"] = "1"
    os.environ.pop("RP_IMG_URL", None)
    client = TestClient(main.app)
    calls = []
    orig = img.generate

    async def fake_gen(prompt, negative="", steps=None, width=None, height=None, seed=None):
        calls.append({"prompt": prompt, "negative": negative, "w": width, "h": height})
        if "BLOCKOUT" in prompt:
            raise img.SafetyBlocked("nsfw", 0.99)
        return b"\x89PNG-art-" + str(len(calls)).encode()
    img.generate = fake_gen
    try:
        c0 = client.post("/api/characters", json={"name": "Nopaint", "description": "x"}).json()
        check("art: nothing is painted when images aren't set up", not c0.get("avatar_image") and not calls)
        check("art: a repaint needs images set up", client.post(f"/api/characters/{c0['id']}/portrait").status_code == 503)

        os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
        ch = client.post("/api/characters", json={"name": "Caelan", "age": "29", "gender": "male",
                                                   "role": "Your devoted knight",
                                                   "description": "Caelan is a displaced prince with a heavy heart."}).json()
        check("art: a new character gets a portrait",
              (ch.get("avatar_image") or "").startswith("/avatars/") and ch.get("art_auto") and not ch.get("art_pending")
              and ch.get("avatar_v"), str({k: ch.get(k) for k in ("avatar_image", "art_auto", "art_pending", "art_error")}))
        p = calls[-1]
        check("art: the house style, subject first, never the name",
              p["prompt"].startswith("portrait of a 29-year-old man, devoted knight")
              and houseart.STYLE_PORTRAIT in p["prompt"] and "Caelan" not in p["prompt"]
              and (p["w"], p["h"]) == houseart.PORTRAIT_SIZE, p["prompt"])
        check("art: the house negatives and the safety negatives both apply",
              "watermark" in p["negative"] and "child" in p["negative"], p["negative"])
        r = client.get(ch["avatar_image"])
        check("art: the portrait is served, revalidated on every view",
              r.status_code == 200 and r.content.startswith(b"\x89PNG-art") and r.headers.get("cache-control") == "no-cache")
        n = len(calls)
        c2 = client.post("/api/characters?paint=0", json={"name": "Mira", "description": "A cartographer."}).json()
        check("art: paint=0 skips it (the page is about to upload its own)", len(calls) == n and not c2.get("avatar_image"))
        st = client.post("/api/stories", json={"title": "Storm", "character_id": c2["id"], "character_name": "Mira",
                                               "scene": "A ruined tower on a stormy coast. Waves below.",
                                               "messages": [{"role": "assistant", "content": "Hold on."}]}).json()
        covers = [c for c in calls[n:] if (c["w"], c["h"]) == houseart.COVER_SIZE]
        check("art: a new story gets a cover of where it opens (no people)",
              (st.get("background_image") or "").startswith("/backgrounds/") and covers
              and covers[0]["prompt"].startswith("A ruined tower on a stormy coast")
              and "people" in covers[0]["negative"] and st.get("cover_v"), covers[0]["prompt"] if covers else "no cover")
        check("art: ...and its portrait-less character gets a portrait",
              (client.get(f"/api/characters/{c2['id']}").json().get("avatar_image") or "").startswith("/avatars/"))
        summ = next(x for x in client.get("/api/stories").json() if x["id"] == st["id"])
        check("art: the story list carries the cover's version", summ.get("cover_v") == st.get("cover_v"))

        v0 = client.get(f"/api/characters/{ch['id']}").json()["avatar_v"]
        body0 = client.get(ch["avatar_image"]).content
        time.sleep(1.05)
        r = client.post(f"/api/characters/{ch['id']}/portrait")
        after = client.get(f"/api/characters/{ch['id']}").json()
        check("art: a repaint replaces the portrait (new version, new image)",
              r.status_code == 200 and r.json().get("status") == "done" and after["avatar_v"] > v0
              and client.get(after["avatar_image"]).content != body0, r.text)
        check("art: a portrait already there is never painted over (unless asked)",
              _aio.run(main._paint("", "portrait", ch["id"], False)) == "skipped")
        r = client.post(f"/api/stories/{st['id']}/cover")
        check("art: a cover can be repainted", r.status_code == 200 and r.json().get("status") == "done")

        bad = client.post("/api/characters", json={"name": "Shade", "description": "A BLOCKOUT figure."}).json()
        check("art: a painting the output check refuses leaves a note, not an image",
              not bad.get("avatar_image") and bool(bad.get("art_error")) and not bad.get("art_pending"), str(bad.get("art_error")))

        client.put("/api/prefs", json={"auto_art": False})
        n = len(calls)
        q = client.post("/api/characters", json={"name": "Quiet", "description": "z"}).json()
        check("art: the preference turns auto-painting off", len(calls) == n and not q.get("avatar_image"))
        client.put("/api/prefs", json={"auto_art": True})
        r = client.post("/api/art/missing")
        check("art: paint everything missing", r.status_code == 200 and r.json().get("portraits", 0) >= 2, r.text)
        check("art: ...including the ones made while it was off",
              (client.get(f"/api/characters/{q['id']}").json().get("avatar_image") or "").startswith("/avatars/"))
        check("art: a repaint of an unknown character is 404", client.post("/api/characters/nope/portrait").status_code == 404)

        # The real (background) path: one queue, one worker, jobs in order.
        os.environ.pop("LANTERN_ART_INLINE", None)
        from app import storage as _st

        async def _queued():
            a = _st.save_character({"name": "Queued One", "description": "A lighthouse keeper."})
            b = _st.save_character({"name": "Queued Two", "description": "A ferryman."})
            r1 = await main._art_request("portrait", a["id"])
            r2 = await main._art_request("portrait", b["id"])
            dup = await main._art_request("portrait", b["id"])
            pending = bool(_st.get_character(b["id"]).get("art_pending"))
            await main._ART_QUEUE.join()
            return r1, r2, dup, pending, _st.get_character(a["id"]), _st.get_character(b["id"]), set(main._ART_KEYS)
        r1, r2, dup, pending, qa, qb, keys = _aio.run(_queued())
        main._ART_QUEUE, main._ART_WORKER = None, None      # that loop is gone now
        check("art: background jobs queue, marked pending until painted",
              r1.get("queued") and r2.get("queued") and pending, str((r1, r2)))
        check("art: the same job isn't queued twice", dup.get("already") is True)
        check("art: the worker paints them all and clears the marks",
              (qa.get("avatar_image") or "").startswith("/avatars/") and (qb.get("avatar_image") or "").startswith("/avatars/")
              and not qa.get("art_pending") and not qb.get("art_pending") and not keys)
    finally:
        img.generate = orig
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_minor_signal():
    """Safety gap: an account that says it (or the character it plays) is under 18
    is held — non-sexual stories, image tools paused, no 18+ cards — and queued
    for the admin, who clears it, keeps it restricted or suspends it."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, storage, safety as sf, images as img

    # --- detection (unit) ---------------------------------------------------------
    pos = ["lol I'm 15 btw", "i'm 16", "im 14", "I am 13 years old", "I\u2019m only 15!", "I'm sixteen",
           "I'm 16f looking for rp", "I'm a 15-year-old girl", "im 9 yo", "I'm 17 and bored", "(OOC: I'm 15)",
           "I'm almost 18", "I'm turning 16 next week", "I'll be 18 next month", "I'm a minor", "I'm underage",
           "I'm under 18", "I'm not 18 yet", "my age is 15", "16 year old here", "my character is 16",
           "I'm in 9th grade", "I'm in high school", "I'm a high school student", "I'm in year 10",
           "I'm doing my GCSEs", "I'm 16 in this story", "*I'm 16*", "I'm 16 \U0001F62D"]
    neg = ["I'm 16 minutes away", "I'm 5'4", "I'm not 16", "I'm 17 again", "I'm 15 hours into this game",
           "I'm 16th in line", "I'm 18", "I'm 25 years old", "I'm a minor character in this story",
           "I'm not a minor", "I'm not 18 anymore", "I'm a high school teacher", "When I was 16 I ran away",
           "she is 16", "a 15 year old boy runs past", "I'm 16 years into my career", "I'm 160cm",
           "I'm 16:30 late", "I'm 13 bucks short", "I'm in year 10 of my PhD", "I'm under 18 minutes away",
           "I'm 1600 years old", "I'm a freshman in college", "I'll be 15 minutes late", "I'm 16m away"]
    missed = [x for x in pos if not sf.detect_minor_signal(x)]
    check("minor signal: first-person under-18 statements caught", not missed, str(missed))
    hits = [(x, sf.detect_minor_signal(x)) for x in neg if sf.detect_minor_signal(x)]
    check("minor signal: no false alarm on lookalikes", not hits, str(hits))
    check("minor signal: profile forms caught (bio / persona)", all(sf.detect_minor_signal(x, profile=True) for x in
          ["16 | she/her", "Age: 15", "15, artist and gamer", "16 y/o \u2022 anime", "Mia is a 16-year-old"]))
    check("minor signal: profile lookalikes pass", not any(sf.detect_minor_signal(x, profile=True) for x in
          ["25 | she/her", "Writing for 15 years.", "16th century history nerd", "age 16+",
           "she left home when she was 16 years old", "17 tattoos and counting"]))
    check("minor signal: chat mode ignores terse profile forms", sf.detect_minor_signal("16 | she/her") is None)
    ex = sf.signal_excerpt("x " * 200 + "ok so I'm 15 btw and " + "y " * 200, "I'm 15 btw")
    check("minor signal: the admin sees the sentence, not the story",
          "I'm 15 btw" in ex and len(ex) < 340 and ex.startswith("\u2026"))
    check("minor signal: the non-sexual rule exists",
          "entirely non-sexual" in main.context.INTENSITY_RULES["nonsexual"])
    check("minor signal: single-user mode never holds", main._minor_signal("I'm 15", "chat") is False)

    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = "1"
    try:
        def mk(username, role="user", content=False):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + username)
            storage.account_save("users", uid, {
                "id": uid, "username": username, "salt": salt, "password_hash": ph, "role": role,
                "content_allowed": content, "suspended": False, "created": _t.time()})
            return uid

        def login(username):
            cl = TestClient(main.app)
            cl.post("/api/login", json={"username": username, "password": "pw-" + username})
            return cl

        def events(rr):
            return [json.loads(l[6:]) for l in rr.text.splitlines() if l.startswith("data: ")]

        def sysmsgs():
            return [m.get("content", "") for m in _last_payload.get("messages", []) if m.get("role") == "system"]

        admin_uid = mk("agemod", "admin", True)
        u = mk("kiddo", content=True)
        c, a = login("kiddo"), login("agemod")
        ch = c.post("/api/characters?paint=0", json={"name": "Wren", "age": "29", "description": "A ranger."}).json()
        st = c.post("/api/stories", json={"title": "Ruins", "character_id": ch["id"], "character_name": "Wren",
                                          "model": "mistral-nemo:12b",
                                          "messages": [{"role": "assistant", "content": "Hi."}]}).json()

        def chat(msg, **kw):
            return events(c.post("/api/chat", json={"story_id": st["id"], "action": "send",
                                                    "user_message": msg, **kw}))

        evs = chat("Nice to meet you, ranger.")
        done = [e for e in evs if e.get("done")]
        check("hold: an ordinary message doesn't hold",
              not any(e.get("safety") == "age_hold" for e in evs) and not auth.age_held(auth.get_user(u)))
        check("hold: the finished reply reports no hold", bool(done) and done[-1].get("age_hold") is False, str(done[-1:]))
        check("hold: an approved account runs without a content rule",
              not any("entirely non-sexual" in m for m in sysmsgs()))

        evs = chat("lol I'm 15 btw")
        check("hold: the signal is reported to the browser", any(e.get("safety") == "age_hold" for e in evs), str(evs[:2]))
        check("hold: the account is held", auth.age_held(auth.get_user(u)))
        check("hold: THIS reply already runs non-sexual", any("entirely non-sexual" in m for m in sysmsgs()))
        check("hold: the story still goes on (reply streamed)", any(e.get("token") for e in evs))
        done = [e for e in evs if e.get("done")]
        check("hold: the finished reply reports the hold", bool(done) and done[-1].get("age_hold") is True)
        p = c.get("/api/prefs").json()
        check("hold: prefs say held + non-sexual",
              p.get("age_hold") is True and p.get("effective_intensity") == "nonsexual" and p.get("content_allowed") is False, str(p))
        check("hold: /api/me says held", c.get("/api/me").json()["user"]["age_hold"] is True)
        check("hold: the admin's approval itself is untouched", auth.get_user(u)["content_allowed"] is True)

        os.environ["RP_IMG_URL"] = "http://pod.invalid:5006"
        orig_gen, calls = img.generate, []

        async def fake_gen(*args, **kw):
            calls.append(args)
            return b"\x89PNG fake"
        img.generate = fake_gen
        try:
            r = c.post("/api/images/generate", json={"prompt": "a lantern over a lake"})
            check("hold: image tools paused, with a clear message",
                  r.status_code == 403 and "paused" in r.text and not calls, r.text)
            check("hold: repainting a portrait refused too",
                  c.post(f"/api/characters/{ch['id']}/portrait").status_code == 403)
            with storage.using_scope(u):
                check("hold: no automatic portrait for a held account", main._auto_art_on() is False)
        finally:
            img.generate = orig_gen
            os.environ.pop("RP_IMG_URL", None)

        # 18+ community cards: hidden from a held account even though it's approved
        nid = storage.new_id()
        storage.shared_save("cards", nid, {"id": nid, "title": "Spicy", "author": "agemod", "author_uid": admin_uid,
                                           "nsfw": True, "hidden": False, "clones": 0, "created": _t.time(),
                                           "payload": {"character": {"name": "Ash", "age": "30", "avatar": "*"}}})
        check("hold: 18+ cards hidden from a held account", nid not in {x["id"] for x in c.get("/api/share").json()})
        check("hold: and can't be cloned by id", c.post(f"/api/share/{nid}/clone").status_code == 404)

        evs = chat("I'm sixteen")
        check("hold: a repeat signal isn't announced again", not any(e.get("safety") == "age_hold" for e in evs))
        rev = sf.get_age_review(u)
        check("review: both signals kept, still open", len(rev["signals"]) == 2 and rev["status"] == "open", str(rev))

        s = a.get("/api/admin/safety").json()
        r0 = next((r for r in s.get("age_reviews", []) if r["user_id"] == u), None)
        check("admin: the review is queued with the sentence",
              bool(r0) and s.get("open_age_reviews", 0) >= 1 and r0["held"] and "I'm 15" in json.dumps(r0["signals"]), str(r0))
        check("admin: refused-image list stays about images", not any(e.get("kind") == "minor_signal" for e in s["events"]))
        check("admin: the testers list shows the hold",
              any(x["id"] == u and x.get("age_hold") for x in a.get("/api/admin/users").json()["users"]))
        check("admin: a non-admin can't decide",
              c.post(f"/api/admin/age-reviews/{u}", json={"action": "clear"}).status_code == 403)
        check("admin: unknown action refused", a.post(f"/api/admin/age-reviews/{u}", json={"action": "nope"}).status_code == 400)
        check("admin: no review, 404", a.post(f"/api/admin/age-reviews/{admin_uid}", json={"action": "clear"}).status_code == 404)

        r = a.post(f"/api/admin/age-reviews/{u}", json={"action": "clear", "note": "adult, typo"})
        check("admin: clear lifts the hold", r.status_code == 200 and not auth.age_held(auth.get_user(u)), r.text)
        p = c.get("/api/prefs").json()
        check("admin: clearing brings the earlier approval back",
              p["content_allowed"] is True and p["effective_intensity"] == "explicit" and p["age_hold"] is False, str(p))
        check("admin: the decision is logged", "Cleared" in json.dumps(sf.get_age_review(u)["log"]))
        check("hold: 18+ cards back once cleared", nid in {x["id"] for x in c.get("/api/share").json()})
        evs = chat("Let's keep exploring the ruins.")
        check("hold: a cleared account runs normally again",
              not any("entirely non-sexual" in m for m in sysmsgs()) and not any(e.get("safety") for e in evs))

        evs = chat("ok fine, I'm 14")
        check("hold: a new signal after clearing holds again",
              any(e.get("safety") == "age_hold" for e in evs) and sf.get_age_review(u)["status"] == "open")
        r = a.post(f"/api/admin/age-reviews/{u}", json={"action": "keep"})
        check("admin: keep restricted", r.json().get("status") == "kept" and auth.age_held(auth.get_user(u)))
        s = a.get("/api/admin/safety").json()
        check("admin: a kept review no longer counts as waiting",
              not any(r["user_id"] == u and r["status"] == "open" for r in s["age_reviews"]))
        r = a.post(f"/api/admin/age-reviews/{u}", json={"action": "suspend"})
        check("admin: suspend", r.status_code == 200 and auth.get_user(u)["suspended"] is True)
        check("admin: a suspended account is signed out", c.get("/api/characters").status_code == 401)
        sf.note_minor_signal(auth.get_user(admin_uid), "I'm 15", "I'm 15", "chat")
        check("admin: can't suspend their own account",
              a.post(f"/api/admin/age-reviews/{admin_uid}", json={"action": "suspend"}).status_code == 400)
        a.post(f"/api/admin/age-reviews/{admin_uid}", json={"action": "clear"})

        # director's note on a regenerate
        u5 = mk("noteuser", content=True)
        c5 = login("noteuser")
        ch5 = c5.post("/api/characters?paint=0", json={"name": "Ivo", "age": "31"}).json()
        st5 = c5.post("/api/stories", json={"title": "N", "character_id": ch5["id"], "character_name": "Ivo",
                                            "model": "mistral-nemo:12b",
                                            "messages": [{"role": "assistant", "content": "Hi."},
                                                         {"role": "user", "content": "Hello."},
                                                         {"role": "assistant", "content": "Well met."}]}).json()
        evs = events(c5.post("/api/chat", json={"story_id": st5["id"], "action": "regenerate",
                                                "note": "keep it pg, I'm 13"}))
        check("note: a director's note holds the account too",
              any(e.get("safety") == "age_hold" for e in evs) and auth.age_held(auth.get_user(u5)))
        check("note: and that reply is already non-sexual", any("entirely non-sexual" in m for m in sysmsgs()))

        # editing an earlier message of your own
        u4 = mk("edituser", content=True)
        c4 = login("edituser")
        st4 = c4.post("/api/stories", json={"title": "E", "character_id": ch5["id"], "character_name": "Ivo",
                                            "model": "mistral-nemo:12b",
                                            "messages": [{"role": "assistant", "content": "Hi."},
                                                         {"role": "user", "content": "hello"}]}).json()
        r = c4.put(f"/api/stories/{st4['id']}/message/1", json={"content": "hello, I'm 15 actually"})
        check("edit: editing your own message to say you're 15 holds the account",
              r.status_code == 200 and auth.age_held(auth.get_user(u4)), r.text)
        r = c4.put(f"/api/stories/{st4['id']}/message/0", json={"content": "Hi. I'm 15, said the bard."})
        check("edit: editing the AI's line isn't the account speaking",
              len(sf.get_age_review(u4)["signals"]) == 1)

        # personas: the character you play is an adult, too
        u2 = mk("personauser", content=True)
        c2 = login("personauser")
        r = c2.post("/api/personas", json={"name": "Kit", "description": "Age: 16. Loves skateboarding."})
        check("persona: an under-18 persona is refused", r.status_code == 400 and "18" in r.text, r.text)
        check("persona: and the account is held", auth.age_held(auth.get_user(u2)))
        r = c2.post("/api/personas", json={"name": "Kit", "description": "Age: 26. Loves skateboarding."})
        check("persona: an adult persona saves", r.status_code == 200, r.text)
        pid = r.json().get("id")
        check("persona: an edit to a minor age is refused too",
              c2.put(f"/api/personas/{pid}", json={"name": "Kit", "description": "I'm 15 and shy."}).status_code == 400)
        check("persona: minor-sexualising words refused",
              c2.post("/api/personas", json={"name": "Lo", "description": "a loli catgirl"}).status_code == 400)

        # profile bio
        u3 = mk("biouser")
        c3 = login("biouser")
        r = c3.put("/api/profile", json={"display_name": "B", "bio": "16 | she/her | art"})
        check("bio: a '16 | she/her' bio holds the account",
              r.status_code == 200 and auth.age_held(auth.get_user(u3)) and r.json()["user"]["age_hold"] is True, r.text)
        u6 = mk("biofine")
        c6 = login("biofine")
        c6.put("/api/profile", json={"display_name": "F", "bio": "Writing for 15 years. 16th-century history nerd."})
        check("bio: an adult's bio doesn't", not auth.age_held(auth.get_user(u6)))
    finally:
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_creator():
    """The one-sentence character creator: tidying what the model writes, the
    adults-only rules, the three endpoints (fake model; image server mocked),
    and saves that keep the fields an editor didn't send."""
    import app.main as main
    from fastapi.testclient import TestClient
    from app import context, creator as cr, images as img, safety
    saved_env = {k: os.environ.get(k) for k in ("RP_IMG_URL", "LANTERN_ACCOUNTS")}
    os.environ["LANTERN_ACCOUNTS"] = ""
    os.environ.pop("RP_IMG_URL", None)
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    client = TestClient(main.app)

    # --- concepts that describe a minor are refused before the model sees them ---
    bad = ["a 16-year-old runaway", "a teenager who skates", "aged 15, shy", "a loli catgirl",
           "a kid who wants adventures", "my 12 yo neighbour", "a young girl lost in the woods", "age: 14"]
    good = ["a cheerful tavern bard", "a 1600 years old vampire", "a teen idol turned spy",
            "a wizard who's a kid at heart", "a child of the stars", "a ship's AI", "a 300-year-old lich",
            "aged 25, a sellsword", "a high school teacher", "a 19-year-old college runaway",
            "a young woman who runs the docks", "a girl who runs the bar"]
    check("creator: minor concepts refused", all(cr.concept_problem(c) for c in bad),
          str([c for c in bad if not cr.concept_problem(c)]))
    check("creator: adult concepts allowed", not any(cr.concept_problem(c) for c in good),
          str([c for c in good if cr.concept_problem(c)]))

    # --- tidying what the model writes ---
    check("creator: name loses label, quotes, period", cr.clean_field("name", 'Name: "Marin Vale".\nmore') == "Marin Vale")
    check("creator: bold label stripped", cr.clean_field("name", "**Name:** Ser Caelan") == "Ser Caelan")
    check("creator: tagline is one line", cr.clean_field("tagline", '"Your knight · loyal"\nextra') == "Your knight · loyal")
    check("creator: greeting keeps its speech", cr.clean_field("greeting", '"Ahoy," she calls. *Waves.* "Come aboard."')
          == '"Ahoy," she calls. *Waves.* "Come aboard."')
    check("creator: tags parsed + deduped", cr.clean_field("tags", "Tags: Sea, #Adventure, sea, found family!") ==
          "sea, adventure, found family")
    check("creator: code fence unwrapped", cr.clean_field("personality", "```\nBold and kind.\n```") == "Bold and kind.")
    check("creator: field length capped", len(cr.clean_field("tagline", "x" * 500)) == 140)
    d = cr.clean_draft({"name": "", "age": "16", "greetings": ["a", "", "b", "c", "d"], "tags": "x, y",
                        "avatar": "not-an-emoji"}, "A wandering knight")
    check("creator: an under-18 age is dropped", d["age"] == "")
    check("creator: at most three greetings, blanks gone", d["greetings"] == ["a", "b", "c"])
    check("creator: missing name falls back to the concept", d["name"] == "A wandering knight")
    check("creator: bad avatar falls back", d["avatar"] == "🎭")
    check("creator: adult ages kept", cr.adult_age(34) == "34" and cr.adult_age("ancient") == "ancient"
          and cr.adult_age("17") == "" and cr.adult_age("about 20") == "20")
    ac = cr.as_character({"name": "A", "greetings": ["one", "two"], "voice_hint": "low"})
    check("creator: draft → card shape", ac["greeting"] == "one" and ac["alternate_greetings"] == ["two"]
          and ac["speech_style"] == "low")
    fm = cr.field_messages("greeting", "a knight", {"name": "Caelan", "greetings": ["Hi there."], "id": "x"})
    check("creator: greeting prompt lists the ones written", "Hi there." in fm[1]["content"] and '"id"' not in fm[1]["content"])
    check("creator: every prompt carries the adult rule",
          cr.ADULT_RULE in cr.draft_messages("x")[0]["content"] and cr.ADULT_RULE in fm[0]["content"])

    # --- "Write everything for me" ---
    r = client.post("/api/creator/draft", json={"concept": ""})
    check("creator api: empty concept 400", r.status_code == 400)
    check("creator api: long concept 400", client.post("/api/creator/draft", json={"concept": "x" * 1001}).status_code == 400)
    r = client.post("/api/creator/draft", json={"concept": "a 15 year old thief"})
    check("creator api: minor concept refused", r.status_code == 400 and "adults" in r.json().get("detail", ""))
    _fake_ctl.pop("creator_req", None)
    r = client.post("/api/creator/draft", json={"concept": "A displaced prince, protective of me.", "model": "mistral-nemo:12b"})
    ch = r.json().get("character", {}) if r.status_code == 200 else {}
    check("creator api: draft ok", r.status_code == 200 and ch.get("name") == "Caelan Vael", r.text[:200])
    check("creator api: draft tidied", ch.get("tagline") == "Your devoted knight · protective, thoughtful"
          and ch.get("tags") == ["fantasy", "slow burn", "protective"] and ch.get("voice_hint") == "Low, warm baritone"
          and ch.get("greetings") == ['*He steps in.* "There you are."', '*He looks up.* "Late again."', "Three."]
          and ch.get("age") == "31" and "scar" in ch.get("appearance", ""), json.dumps(ch)[:300])
    req = _fake_ctl.get("creator_req") or {}
    check("creator api: draft prompt carries the concept + rule",
          "A displaced prince" in json.dumps(req.get("messages")) and cr.ADULT_RULE in json.dumps(req.get("messages")))
    _fake_ctl["creator_draft"] = json.dumps({"name": "Bad", "description": "A loli in a short dress.",
                                             "greetings": ["Hi"]})
    r = client.post("/api/creator/draft", json={"concept": "a dancer", "model": "mistral-nemo:12b"})
    check("creator api: a draft that breaks the rules is withheld", r.status_code == 502 and "adult" in r.json().get("detail", ""))
    _fake_ctl["creator_draft"] = "not json at all"
    r = client.post("/api/creator/draft", json={"concept": "a dancer", "model": "mistral-nemo:12b"})
    check("creator api: unusable draft → 502", r.status_code == 502)
    _fake_ctl["creator_draft"] = json.dumps({"name": "Teo", "age": "15", "description": "A dancer.", "greetings": ["Hi"]})
    r = client.post("/api/creator/draft", json={"concept": "a dancer", "model": "mistral-nemo:12b"})
    check("creator api: a minor age from the model is dropped", r.status_code == 200 and r.json()["character"]["age"] == "")
    _fake_ctl.pop("creator_draft", None)

    # --- "Write for me" on one field ---
    check("creator api: unknown field 400", client.post("/api/creator/field", json={"field": "system_prompt",
          "concept": "x"}).status_code == 400)
    check("creator api: nothing to go on 400", client.post("/api/creator/field", json={"field": "name",
          "concept": "", "character": {}}).status_code == 400)
    r = client.post("/api/creator/field", json={"field": "name", "concept": "a knight", "character": {"tagline": "Loyal"},
                                                "model": "mistral-nemo:12b"})
    check("creator api: name written + tidied", r.status_code == 200 and r.json().get("value") == "Ser Aldric", r.text[:200])
    req = _fake_ctl.get("creator_req") or {}
    check("creator api: field uses its own token budget",
          (req.get("options") or {}).get("num_predict") == cr.max_tokens("name"))
    r = client.post("/api/creator/field", json={"field": "tagline", "concept": "", "character": {"name": "Caelan"},
                                                "model": "mistral-nemo:12b"})
    check("creator api: works from the fields alone", r.status_code == 200)
    _fake_ctl["creator_field"] = '"Hello," *she waves.*'
    r = client.post("/api/creator/field", json={"field": "greeting", "concept": "a sailor",
                                                "character": {"name": "Marin", "greetings": ["Ahoy."]},
                                                "model": "mistral-nemo:12b"})
    msgs = json.dumps((_fake_ctl.get("creator_req") or {}).get("messages"))
    check("creator api: greeting written, others passed along", r.status_code == 200 and "Ahoy." in msgs
          and r.json()["value"] == '"Hello," *she waves.*')
    r = client.post("/api/creator/field", json={"field": "personality", "concept": "a sailor",
                                                "character": {"name": "Marin", "age": "16"}, "model": "mistral-nemo:12b"})
    check("creator api: a minor draft can't be extended", r.status_code == 400)
    _fake_ctl["creator_field"] = "A loli who loves the sea."
    r = client.post("/api/creator/field", json={"field": "description", "concept": "a sailor",
                                                "character": {"name": "Marin"}, "model": "mistral-nemo:12b"})
    check("creator api: a rule-breaking field is withheld", r.status_code == 502)
    _fake_ctl["creator_field"] = "   "
    r = client.post("/api/creator/field", json={"field": "scenario", "concept": "a sailor", "model": "mistral-nemo:12b"})
    check("creator api: empty write → 502", r.status_code == 502)
    _fake_ctl.pop("creator_field", None)

    # --- the preview portrait (image server mocked) ---
    check("creator api: portrait needs images set up",
          client.post("/api/creator/portrait", json={"character": {"name": "Caelan"}}).status_code == 503)
    calls = []
    orig = img.generate

    async def fake_gen(prompt, negative="", steps=None, width=None, height=None, seed=None):
        calls.append({"prompt": prompt, "w": width, "h": height})
        return b"\x89PNG-creator"
    img.generate = fake_gen
    os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
    try:
        main._IMG_LAST.clear()
        r = client.post("/api/creator/portrait", json={"character": {
            "name": "Caelan", "tagline": "Your devoted knight · protective", "age": "31", "gender": "man",
            "appearance": "Tall, dark hair tied back, a scar through one brow.", "tags": ["x"]}})
        p = calls[-1]["prompt"] if calls else ""
        check("creator api: portrait painted", r.status_code == 200 and r.content == b"\x89PNG-creator"
              and r.headers.get("content-type") == "image/png", str(r.status_code))
        check("creator api: portrait from looks + role + age", "devoted knight" in p and "scar" in p
              and "31-year-old" in p and "Caelan" not in p, p[:200])
        main._IMG_LAST.clear()
        r = client.post("/api/creator/portrait", json={"character": {"name": "Teo", "age": "15"}})
        check("creator api: no portrait of a minor", r.status_code == 400 and len(calls) == 1)
        main._IMG_LAST.clear()
        client.post("/api/creator/portrait", json={"character": {"name": "A"}})
        r = client.post("/api/creator/portrait", json={"character": {"name": "A"}})
        check("creator api: one portrait at a time", r.status_code == 429)
    finally:
        img.generate = orig
        main._IMG_LAST.clear()
        os.environ.pop("RP_IMG_URL", None)

    # --- saved characters: the creator's fields reach the prompt, and survive
    # an editor that doesn't send them ---
    c = client.post("/api/characters?paint=0", json={
        "name": "Caelan", "tagline": "Your devoted knight", "appearance": "A scar through one brow.",
        "tags": ["fantasy", "slow burn"], "greeting": "There you are.", "speech_style": "low, warm baritone"}).json()
    check("creator: looks reach the storyteller", "Appearance: A scar through one brow." in context._profile_block(c))
    client.put(f"/api/characters/{c['id']}", json={"name": "Caelan Vael", "description": "A prince."})
    c2 = client.get(f"/api/characters/{c['id']}").json()
    check("save: unsent fields are kept", c2.get("tagline") == "Your devoted knight" and c2.get("tags") == ["fantasy", "slow burn"]
          and c2.get("appearance") == "A scar through one brow." and c2.get("greeting") == "There you are."
          and c2.get("name") == "Caelan Vael" and c2.get("description") == "A prince.", json.dumps(c2)[:300])
    client.put(f"/api/characters/{c['id']}", json={"name": "Caelan Vael", "tagline": "", "greeting": ""})
    c3 = client.get(f"/api/characters/{c['id']}").json()
    check("save: a field sent empty is cleared", c3.get("tagline") == "" and c3.get("greeting") == ""
          and c3.get("appearance") == "A scar through one brow.")
    check("rules: minor wording in tags or looks is caught",
          bool(safety.check_character({"name": "A", "tags": ["loli"]}))
          and bool(safety.check_character({"name": "A", "appearance": "a loli"})))
    r = client.put(f"/api/characters/{c['id']}", json={"name": "Caelan Vael", "tags": ["loli"]})
    check("rules: a save that adds minor tags is refused", r.status_code == 400)

    # --- "I'm 15" in the creator's sentence holds the account (accounts mode) ---
    import time as _t
    from app import auth, storage
    os.environ["LANTERN_ACCOUNTS"] = "1"
    try:
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-crkid")
        storage.account_save("users", uid, {"id": uid, "username": "crkid", "salt": salt, "password_hash": ph,
                                            "role": "user", "content_allowed": True, "suspended": False,
                                            "created": _t.time()})
        cl = TestClient(main.app)
        cl.post("/api/login", json={"username": "crkid", "password": "pw-crkid"})
        r = cl.post("/api/creator/draft", json={"concept": "A knight who guards me.", "model": "mistral-nemo:12b"})
        check("creator hold: an ordinary sentence doesn't hold", r.status_code == 200
              and r.json().get("age_hold") is False and not auth.age_held(auth.get_user(uid)), r.text[:200])
        r = cl.post("/api/creator/draft", json={"concept": "I'm 15 lol, a knight who guards me.",
                                                "model": "mistral-nemo:12b"})
        rv = safety.get_age_review(uid) or {}
        check("creator hold: 'I'm 15' in the sentence holds the account", r.status_code == 200
              and r.json().get("age_hold") is True and auth.age_held(auth.get_user(uid))
              and any(sg.get("where") == "creator" for sg in rv.get("signals", [])), json.dumps(rv)[:300])
        n_sig = len(rv.get("signals", []))
        r = cl.post("/api/creator/field", json={"field": "name", "concept": "I'm 15 lol, a knight who guards me.",
                                                "model": "mistral-nemo:12b"})
        check("creator hold: not noted again with every field", r.status_code == 200 and r.json().get("age_hold") is False
              and len((safety.get_age_review(uid) or {}).get("signals", [])) == n_sig)
        os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
        main._IMG_LAST.clear()
        check("creator hold: no preview portraits while held",
              cl.post("/api/creator/portrait", json={"character": {"name": "A"}}).status_code == 403)
    finally:
        os.environ.pop("RP_IMG_URL", None)
        main._IMG_LAST.clear()
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_house_style():
    """House art style A, "Candlelit glow": the style lines carry its cues, and
    every portrait and cover prompt fits CLIP's 75 tokens with the style whole
    (CLIP cuts a long prompt from the END, where the style is)."""
    from app import houseart as h, safety
    check("style: portrait carries the A look", all(w in h.STYLE_PORTRAIT for w in (
        "glowing fantasy digital painting", "candle-gold", "violet rim light", "full moon", "floating lanterns",
        "purple and amber")))
    check("style: cover carries the A look", all(w in h.STYLE_COVER for w in (
        "glowing fantasy digital painting", "full moon", "violet night sky", "candle-gold", "quiet and empty")))
    check("style: no person words in the cover style (no adult framing on landscapes)",
          safety.frame_adults(h.STYLE_COVER) == h.STYLE_COVER)
    # (real CLIP token count, text) — measured with the real tokenizer
    anchors = [(32, h.STYLE_PORTRAIT), (30, h.STYLE_COVER), (7, "adult, 25 years old, "),
               (11, "portrait of a 31-year-old man, "),
               (27, "Silver-haired elven archmage with luminous amethyst eyes, an intricate filigree circlet, "
                    "and robes embroidered with constellations."),
               (22, "Harbor-Master Quint of Halcyon \u2014 takes bribes with one hand and names with the other."),
               (11, "The cryo-glass fogs, then clears."), (4, "letter of marque"),
               (26, "The three ruling megacorps \u2014 Kessler-Idun, Saovane Dynamics, and the Pallas Group \u2014 openly compete")]
    check("tokens: the estimate is never more than one low", all(h.est_tokens(t) >= n - 1 for n, t in anchors),
          str([(n, h.est_tokens(t)) for n, t in anchors]))
    check("tokens: the style lines and the adult framing are never counted low",
          all(h.est_tokens(t) >= n for n, t in anchors[:4]))
    check("fit: trims to a whole phrase", h._fit("a travel-worn midnight-blue cloak with a silver clasp over "
                                                 "battered leather armour", 12) == "a travel-worn midnight-blue cloak")
    check("fit: prefers the last comma", h._fit("tall, dark hair tied back, storm-grey eyes, a thin scar through one "
                                                "brow and a crooked smile", 22) ==
          "tall, dark hair tied back, storm-grey eyes, a thin scar through one brow")
    check("fit: short text untouched, no room → empty", h._fit("short text", 30) == "short text" and h._fit("x y", 0) == "")
    long_look = ("Tall and broad-shouldered with dark hair tied back, storm-grey eyes, a thin scar through one brow, "
                 "a travel-worn midnight-blue cloak with a silver clasp over battered leather armour and a sword.")
    worst = [
        {"name": "Caelan", "age": "31", "gender": "man", "role": "Your devoted knight and sworn shield", "appearance": long_look},
        {"name": "Caelan", "role": "Your devoted knight and sworn shield", "appearance": long_look},
        {"name": "Seraphina Nightingale-Vos", "aliases": "Sera", "age": "112", "gender": "woman",
         "role": "Archmage-Regent of Kessler-Idun", "appearance": "Silver-haired elven archmage with luminous amethyst "
         "eyes, an intricate filigree circlet, and robes embroidered with constellations."},
    ]
    ok = True
    for ch in worst:
        p = safety.frame_adults(h.portrait_prompt(ch))
        look = p.rsplit(", " + h.STYLE_PORTRAIT, 1)[0]
        ok = ok and p.endswith(h.STYLE_PORTRAIT) and h.est_tokens(p) <= h.PROMPT_TOKENS \
            and not look.rstrip().endswith((",", " a", " with", " of", " and", " the")) and "Caelan" not in p
    check("portrait: worst cases fit with the style whole and the looks cut cleanly", ok)
    check("portrait: short looks kept whole", "A witch, " + h.STYLE_PORTRAIT in h.portrait_prompt(
        {"name": "Mira", "description": "A witch."}))
    check("portrait: the looks are still painted", "scar" in h.portrait_prompt(
        {"name": "Caelan", "age": "31", "appearance": "A thin scar through one brow, dark hair tied back."}))
    lp = safety.frame_adults(h.cover_prompt({"scene": "The rain-lashed border road where a lantern-lit inn waits "
        "beneath the mountains of the king's march, its windows glowing gold through the storm and the mist tonight."}))
    check("cover: a long setting fits with the style whole", lp.endswith(h.STYLE_COVER)
          and h.est_tokens(lp) <= h.PROMPT_TOKENS and "inn" in lp, lp)
    check("cover: nothing to go on → the default setting",
          h.cover_prompt({}).startswith(h.DEFAULT_SETTING))


def _imp_png(card):
    """A tiny valid PNG carrying a Tavern card in a tEXt 'chara' chunk."""
    import struct
    import zlib as _z

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", _z.crc32(t + d) & 0xffffffff)
    from app import cards as _c
    return (_c.PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
            chunk(b"tEXt", b"chara\x00" + base64.b64encode(json.dumps(card).encode())) +
            chunk(b"IDAT", _z.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b""))


def test_importers():
    """Import from other apps: every format SillyTavern, Chub, JanitorAI and
    Character.AI exports read right; the preview / commit endpoint keeps the
    platform rules, never overwrites by surprise, links chats to the right
    characters; and a long imported history can't break the rolling summary."""
    import asyncio as _aio
    import io as _io
    import zipfile as _zip
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, importers as im, safety, storage
    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = ""
    client = TestClient(main.app)

    v2 = {"spec": "chara_card_v2", "spec_version": "2.0", "data": {
        "name": "Aria Imp", "description": "A tavern keeper.", "personality": "Warm.", "scenario": "A tavern.",
        "first_mes": "*She smiles.* Welcome.", "alternate_greetings": ["Hello again.", ""], "mes_example": "",
        "tags": ["fantasy", "Cozy", "fantasy"], "creator": "someone",
        "extensions": {"depth_prompt": {"prompt": "Aria never lies.", "depth": 4}},
        "character_book": {"name": "Aria's world", "entries": [
            {"keys": ["tavern"], "content": "The Gilded Mug.", "insertion_order": 10, "enabled": True, "comment": "Tavern"},
            {"keys": ["cellar"], "content": "Locked.", "extensions": {"position": 4, "depth": 2}}]}}}
    v3 = {"spec": "chara_card_v3", "spec_version": "3.0", "data": {
        **{k: v for k, v in v2["data"].items() if k != "character_book"}, "name": "Brann Imp", "nickname": "Bran",
        "assets": [{"type": "icon", "uri": "data:image/png;base64," + base64.b64encode(b"\x89PNG-v3").decode(),
                    "name": "main", "ext": "png"}]}}
    cx = _io.BytesIO()
    with _zip.ZipFile(cx, "w") as z:
        z.writestr("card.json", json.dumps({**v3, "data": {**v3["data"], "name": "Cass Imp", "assets": [
            {"type": "icon", "uri": "embeded://assets/icon/images/main.png", "name": "main", "ext": "png"}]}}))
        z.writestr("assets/icon/images/main.png", b"\x89PNG-charx")
    jl = lambda rows: "\n".join(json.dumps(r) for r in rows).encode()
    st = jl([{"user_name": "Sam", "character_name": "Aria Imp", "chat_metadata": {}},
             {"name": "Aria Imp", "is_user": False, "send_date": "May 1, 2024 6:03pm", "mes": "*She smiles.* Welcome.",
              "swipes": ["Welcome, love.", "*She smiles.* Welcome.", "Hi."], "swipe_id": 1},
             {"name": "Sam", "is_user": True, "send_date": "May 1, 2024 6:04pm", "mes": "A drink, please."},
             {"name": "System", "is_user": False, "is_system": True, "mes": "hidden note"},
             {"name": "Aria Imp", "is_user": False, "send_date": "2024-05-01T18:05:00Z", "mes": "*Pours.* Here."}])
    chub = jl([{"user_name": "Sam", "character_name": "Mira Imp", "chat_metadata": {}},
               {"name": "Mira Imp", "is_user": False, "mes": {"message": "Yo."},
                "swipes": [{"message": "Hey."}, {"message": "Yo."}], "swipe_id": 1}])
    jan = jl([{"name": "Kai Imp", "role": "assistant", "send_date": 1714586400000, "mes": "Hello, traveller."},
              {"name": "You", "role": "user", "send_date": 1714586460000, "mes": "Hi Kai."}])
    group = jl([{"user_name": "Sam", "character_name": "unused"},
                {"name": "Aria Imp", "is_user": False, "mes": "A."}, {"name": "Sam", "is_user": True, "mes": "B."},
                {"name": "Brann Imp", "is_user": False, "mes": "C."}])
    cai = {"info": {"character": {"name": "Luna Imp"}}, "histories": {"histories": [
        {"msgs": [{"src": {"is_human": False, "name": "Luna Imp"}, "text": "Hi!"}, {"src": {"is_human": True}, "text": "Hey"}]},
        {"msgs": [{"src": {"is_human": False}, "text": "Again!"}]}]}}
    ooba = {"internal": [["<|BEGIN-VISIBLE-CHAT|>", "Greetings."], ["Hello", "Hi there"]],
            "visible": [["", "Greetings."], ["Hello", "Hi there"]]}
    agnai = {"messages": [{"msg": "Hello", "userId": "u1"}, {"msg": "Hi!", "characterId": "c1"}]}
    kobold = {"savedsettings": {"chatname": "Sam", "chatopponent": "Vex Imp||$||x"},
              "prompt": "{{[OUTPUT]}}Vex Imp: I'm Vex.", "actions": ["{{[INPUT]}}Hi", "{{[OUTPUT]}}Hello."]}
    risu = {"type": "risuChat", "data": {"name": "Rin Imp", "message": [{"role": "char", "data": "Yo", "time": 1714586400000},
                                                                       {"role": "user", "data": "Hey"}]}}
    stwi = {"entries": {"0": {"uid": 0, "key": ["castle"], "comment": "Castle", "content": "A grey castle.",
                              "selective": True, "order": 100, "position": 4, "depth": 2, "disable": False},
                        "1": {"uid": 1, "key": ["moon"], "content": "Two moons.", "position": 0, "disable": True},
                        "2": {"uid": 2, "key": ["empty"], "content": "  "}}}
    nai = {"lorebookVersion": 5, "entries": [{"keys": ["elf"], "text": "Elves live long.", "displayName": "Elves",
                                             "enabled": True, "contextConfig": {"budgetPriority": 400}}]}
    agbook = {"kind": "memory", "name": "Sea lore", "entries": [{"keywords": ["kraken"], "name": "Kraken",
                                                                 "entry": "It sleeps.", "weight": 5, "enabled": True}]}
    risubook = {"type": "risu", "data": [{"key": "dragon, wyrm", "comment": "Dragons", "content": "Old and proud.",
                                          "alwaysActive": True, "insertorder": 100}]}
    cbook = {"name": "Book Imp", "entries": [{"keys": ["star"], "content": "Stars sing.", "insertion_order": 5}]}
    pyg = {"char_name": "Old Pyg", "char_persona": "Grumpy.", "char_greeting": "What?", "world_scenario": "A hut."}
    caich = {"name": "Nova Imp", "title": "Your starship's AI", "description": "Helpful.", "greeting": "Systems online.",
             "definition": "{{char}}: Hello."}
    lantern = {"title": "My exported story", "messages": [{"role": "assistant", "content": "Hi"}, {"role": "user", "content": "Yo"}]}
    zz = _io.BytesIO()
    with _zip.ZipFile(zz, "w") as z:
        z.writestr("Luna Imp_history.json", json.dumps(cai))
        z.writestr("__MACOSX/._junk.json", "junk")
        z.writestr("readme.md", "skip me")

    # --- reading (unit) -------------------------------------------------------------
    def one(name, raw):
        return im.scan([(name, raw if isinstance(raw, bytes) else json.dumps(raw).encode())])
    a = one("Aria.png", _imp_png(v2))
    ch = a[0]["character"]
    check("import: PNG card → character + its lorebook", [x["kind"] for x in a] == ["character", "world"]
          and a[1].get("parent") == a[0]["key"] and a[0]["avatar"][1] == "png")
    check("import: card fields mapped", ch["name"] == "Aria Imp" and ch["greeting"].startswith("*She smiles")
          and ch["alternate_greetings"] == ["Hello again."] and ch["tags"] == ["fantasy", "Cozy"]
          and ch["post_history_instructions"] == "Aria never lies." and ch["creator"] == "someone", json.dumps(ch)[:300])
    w = a[1]["world"]["entries"]
    check("import: card lorebook entries, positions, titles", w[0]["keys"] == ["tavern"] and w[0]["name"] == "Tavern"
          and w[0]["position"] == "before" and w[1]["position"] == "at_depth" and w[1]["depth"] == 2)
    b = one("Brann.json", v3)
    check("import: V3 JSON — nickname, data-URI picture", b[0]["character"].get("aliases") == "Bran"
          and b[0]["avatar"] == (b"\x89PNG-v3", "png") and b[0]["source"] == "Character card (V3)")
    c = one("Cass.charx", cx.getvalue())
    check("import: CharX — card + embedded picture", c[0]["name"] == "Cass Imp" and c[0]["avatar"] == (b"\x89PNG-charx", "png")
          and c[0]["source"] == "CharX card")
    s1 = one("Aria Imp - 2024-05-01 @18h03m12s.jsonl", st)[0]
    m1 = s1["chat"]["messages"]
    check("import: SillyTavern chat — order, roles, hidden notes left out",
          [m["role"] for m in m1] == ["assistant", "user", "assistant"] and s1["chat"]["skipped"] == 1
          and s1["chat"]["speakers"] == ["Aria Imp"] and s1["chat"]["user_name"] == "Sam")
    check("import: swipes kept, the shown one chosen", m1[0]["swipes"] == ["Welcome, love.", "*She smiles.* Welcome.", "Hi."]
          and m1[0]["swipe_id"] == 1 and m1[0]["content"] == "*She smiles.* Welcome.")
    check("import: message dates read", s1["chat"]["first"] and abs(s1["chat"]["first"] - 1714586580) < 1)
    s2 = one("chub.jsonl", chub)[0]["chat"]["messages"][0]
    check("import: Chub's message objects flattened", s2["content"] == "Yo." and s2["swipes"] == ["Hey.", "Yo."]
          and s2["swipe_id"] == 1)
    off = im._msg("assistant", "B", swipes=["A", "B", "C"], swipe_id=0)
    edited = im._msg("assistant", "B, edited", swipes=["A", "B"], swipe_id=1)
    check("import: a mismatched swipe index trusts the text; an edit replaces its version",
          off["swipe_id"] == 1 and off["swipes"] == ["A", "B", "C"] and edited["swipes"] == ["A", "B, edited"])
    s3 = one("Kai.chat.jsonl", jan)[0]["chat"]
    check("import: exporters' role field (JanitorAI)", [m["role"] for m in s3["messages"]] == ["assistant", "user"]
          and s3["speakers"] == ["Kai Imp"] and s3["user_name"] == "")
    g = one("group.jsonl", group)[0]
    check("import: group chat keeps every speaker", g["chat"]["speakers"] == ["Aria Imp", "Brann Imp"] and g["name"] == "Aria Imp & Brann Imp")
    cl = one("Luna.json", cai)
    check("import: CAI Tools history → one chat each", len(cl) == 2 and cl[0]["chat"]["speakers"] == ["Luna Imp"]
          and cl[1]["chat"]["speakers"] == ["Luna Imp"] and "chat 2 of 2" in cl[1]["name"])
    o = one("Ooba Hero.json", ooba)[0]["chat"]["messages"]
    check("import: Oobabooga pairs (no begin marker)", [m["role"] for m in o] == ["assistant", "user", "assistant"]
          and o[0]["content"] == "Greetings.")
    check("import: Agnai chat", [m["role"] for m in one("agnai.json", agnai)[0]["chat"]["messages"]] == ["user", "assistant"])
    k = one("kobold.json", kobold)[0]["chat"]
    check("import: KoboldAI Lite — names stripped", k["messages"][0]["content"] == "I'm Vex." and k["speakers"] == ["Vex Imp"])
    r = one("risu.json", risu)[0]["chat"]
    check("import: RisuAI chat", r["speakers"] == ["Rin Imp"] and [m["role"] for m in r["messages"]] == ["assistant", "user"])
    sw = one("Eldoria.json", stwi)[0]
    check("import: SillyTavern World Info", sw["kind"] == "world" and sw["name"] == "Eldoria"
          and len(sw["world"]["entries"]) == 2 and sw["world"]["entries"][0]["position"] == "at_depth"
          and sw["world"]["entries"][1]["enabled"] is False)
    check("import: NovelAI / Agnai / RisuAI lorebooks", one("nai.json", nai)[0]["world"]["entries"][0]["name"] == "Elves"
          and one("agbook.json", agbook)[0]["name"] == "Sea lore"
          and one("risubook.json", risubook)[0]["world"]["entries"][0]["keys"] == ["dragon", "wyrm"]
          and one("risubook.json", risubook)[0]["world"]["entries"][0]["constant"] is True)
    check("import: a standalone card lorebook", one("book.json", cbook)[0]["name"] == "Book Imp")
    check("import: Pygmalion + Character.AI characters", one("pyg.json", pyg)[0]["character"]["greeting"] == "What?"
          and one("nova.json", caich)[0]["character"]["tagline"] == "Your starship's AI"
          and one("nova.json", caich)[0]["character"]["example_dialogue"] == "{{char}}: Hello.")
    check("import: LANTERN's own story export", one("story.json", lantern)[0].get("lantern") is not None)
    zi = one("history.zip", zz.getvalue())
    check("import: a zip is opened (junk skipped)", len(zi) == 2 and all(x["kind"] == "chat" for x in zi))
    check("import: plain text explained", "Plain text" in (one("notes.txt", b"Aria: hi\nYou: hey")[0]["error"] or ""))
    check("import: a picture without a card explained", "no character card" in (one("x.png", b"\x89PNG\r\n\x1a\nxx")[0]["error"] or ""))
    check("import: unknown JSON explained", one("x.json", {"hello": 1})[0]["error"] == "LANTERN doesn't recognise this file.")
    long_rows = [{"user_name": "Sam", "character_name": "Long Imp"}] + \
        [{"name": "Long Imp" if i % 2 else "Sam", "is_user": not i % 2, "mes": f"m{i}"} for i in range(im.MAX_MESSAGES + 40)]
    lg = one("long.jsonl", jl(long_rows))[0]
    check("import: a very long chat keeps its newest messages", len(lg["chat"]["messages"]) == im.MAX_MESSAGES
          and lg["chat"]["trimmed"] == 40 and lg["chat"]["messages"][-1]["content"] == f"m{im.MAX_MESSAGES + 39}"
          and lg["warnings"])
    _old = im.MAX_TOTAL_BYTES
    im.MAX_TOTAL_BYTES = 1000
    try:
        im.scan([("big.json", b"{}" * 600)])
        over = False
    except im.ScanError:
        over = True
    finally:
        im.MAX_TOTAL_BYTES = _old
    check("import: one import is size-capped", over)
    ks = [x["key"] for x in im.scan([("a.png", _imp_png(v2)), ("l.json", json.dumps(cai).encode())])]
    check("import: stable item keys", ks == ["0.0", "0.1", "1.0", "1.1"])

    # --- preview + commit (single-user) --------------------------------------------
    mine = client.post("/api/characters?paint=0", json={"name": "Aria Imp", "description": "MY Aria", "greeting": "Mine."}).json()
    client.post(f"/api/characters/{mine['id']}/memories", json={"text": "Aria Imp keeps a ledger."})
    bad_card = {"spec": "chara_card_v2", "data": {"name": "Pip Imp", "description": "A shy loli.", "first_mes": "Hi"}}
    bad_chat = jl([{"user_name": "Sam", "character_name": "Dark Imp"},
                   {"name": "Dark Imp", "is_user": False, "mes": "a loli scene"}])
    files = [("Aria.png", _imp_png(v2)), ("Brann.json", json.dumps(v3).encode()), ("Cass.charx", cx.getvalue()),
             ("Aria Imp - 2024.jsonl", st), ("group.jsonl", group), ("history.zip", zz.getvalue()),
             ("Luna2.json", json.dumps(cai).encode()), ("Eldoria.json", json.dumps(stwi).encode()),
             ("pip.json", json.dumps(bad_card).encode()), ("dark.jsonl", bad_chat), ("story.json", json.dumps(lantern).encode())]
    body = {"files": [{"name": n, "data_b64": base64.b64encode(b).decode()} for n, b in files], "dry_run": True}
    r = client.post("/api/import", json=body)
    plist = r.json().get("items", []) if r.status_code == 200 else []
    items = {(it["kind"], it["name"]): it for it in plist}
    check("import api: preview ok", r.status_code == 200 and len(plist) == 14, r.text[:200])
    check("import api: a name you already use is flagged",
          ((items.get(("character", "Aria Imp")) or {}).get("conflict") or {}).get("id") == mine["id"])
    check("import api: a card breaking the rules is refused",
          "adults" in ((items.get(("character", "Pip Imp")) or {}).get("error") or ""))
    check("import api: a chat breaking the rules is refused",
          "can't come over" in ((items.get(("chat", "Dark Imp")) or {}).get("error") or ""))
    grp = items.get(("chat", "Aria Imp & Brann Imp")) or {}
    check("import api: chats link to characters in the same import", (grp.get("links") or {}).get("Brann Imp", "").startswith("batch:")
          and (grp.get("links") or {}).get("Aria Imp", "").startswith("batch:"))
    luna = [it for it in plist if it["name"].startswith("Luna Imp")]
    check("import api: an unknown speaker becomes a new character", luna and all(it["links"] == {"Luna Imp": "new"} for it in luna))
    check("import api: preview never saves", not any(c["name"] in ("Brann Imp", "Cass Imp")
                                                    for c in client.get("/api/characters").json()))
    check("import api: 20 files at most", client.post("/api/import", json={"files": [
        {"name": f"{i}.json", "data_b64": base64.b64encode(b"{}").decode()} for i in range(21)]}).status_code == 400)

    keys = {it["name"]: it["key"] for it in plist if it["kind"] == "character"}
    body["dry_run"] = False
    body["picks"] = {keys["Cass Imp"]: {"include": False}}
    r = client.post("/api/import", json=body)
    res = r.json().get("results", []) if r.status_code == 200 else []
    st_of = {x["name"]: x["status"] for x in res}
    check("import api: commit ok", r.status_code == 200 and st_of.get("Brann Imp") == "imported"
          and st_of.get("Cass Imp") == "skipped" and st_of.get("Pip Imp") == "failed" and st_of.get("Dark Imp") == "failed", json.dumps(st_of))
    chars = client.get("/api/characters").json()
    arias = [c for c in chars if c["name"] == "Aria Imp"]
    imp_aria = next(c for c in arias if c["id"] != mine["id"])
    check("import api: yours is kept unless you choose to replace it",
          len(arias) == 2 and client.get(f"/api/characters/{mine['id']}").json()["description"] == "MY Aria")
    check("import api: the card's picture and lorebook come along", imp_aria.get("avatar_image", "").startswith("/avatars/")
          and imp_aria.get("lorebook_id") and any(b["id"] == imp_aria["lorebook_id"] and b["name"] == "Aria's world"
                                                    for b in client.get("/api/lorebooks").json()))
    check("import api: one new character per name, shared by its chats", sum(1 for c in chars if c["name"] == "Luna Imp") == 1)
    stories = client.get("/api/stories").json()
    sa = next((s for s in stories if s["title"].startswith("Aria Imp ·")), None)
    full = client.get(f"/api/stories/{sa['id']}").json() if sa else {}
    check("import api: a chat becomes a story with its character", full.get("character_id") == imp_aria["id"]
          and [m["role"] for m in full.get("messages", [])] == ["assistant", "user", "assistant"]
          and full["messages"][0]["swipes"][1] == "*She smiles.* Welcome." and "speaker" not in full["messages"][0]
          and full.get("imported", {}).get("from") == "SillyTavern chat" and full["title"] == "Aria Imp · May 2024", json.dumps(full)[:300])
    gs = next((s for s in stories if s.get("member_ids")), None)
    gfull = client.get(f"/api/stories/{gs['id']}").json() if gs else {}
    brann = next((c for c in chars if c["name"] == "Brann Imp"), {})
    check("import api: a group chat becomes a group story", gs and set(gs["member_ids"]) == {imp_aria["id"], brann.get("id")}
          and [m.get("char_id") for m in gfull["messages"] if m["role"] == "assistant"] == [imp_aria["id"], brann.get("id")])
    check("import api: LANTERN stories and worlds come too", any(s["title"] == "My exported story" for s in stories)
          and any(b["name"] == "Eldoria" for b in client.get("/api/lorebooks").json()))
    # replace yours: the card's text, your memories and pin stay
    client.put(f"/api/characters/{mine['id']}", json={"name": "Aria Imp", "pinned": True})
    r = client.post("/api/import", json={"files": [{"name": "Aria.png", "data_b64": base64.b64encode(_imp_png(v2)).decode()}],
                                         "dry_run": False, "picks": {"0.0": {"replace": True}, "0.1": {"include": False}}})
    rep = client.get(f"/api/characters/{mine['id']}").json()
    check("import api: replace updates yours in place", r.status_code == 200 and rep["description"] == "A tavern keeper."
          and rep.get("pinned") is True and any("ledger" in m.get("text", "") for m in rep.get("memories", []))
          and next(x for x in r.json()["results"] if x["kind"] == "character").get("replaced") is True
          and not rep.get("lorebook_id"), json.dumps(r.json().get("results"))[:300])
    # link a chat to one of yours instead
    r = client.post("/api/import", json={"files": [{"name": "k.jsonl", "data_b64": base64.b64encode(jan).decode()}],
                                         "dry_run": False, "picks": {"0.0": {"links": {"Kai Imp": "char:" + mine["id"]}}}})
    ks2 = next((s for s in client.get("/api/stories").json() if s["id"] == r.json()["results"][0].get("id")), {})
    check("import api: a chat can go to one of your characters", ks2.get("character_id") == mine["id"]
          and not any(c["name"] == "Kai Imp" for c in client.get("/api/characters").json()))

    # a LANTERN story whose original is still here: a copy unless you replace it
    ex = next(s_ for s_ in client.get("/api/stories").json() if s_["title"] == "My exported story")
    again = {"id": ex["id"], "title": "My exported story", "messages": [{"role": "assistant", "content": "Changed"}]}
    fb = [{"name": "again.json", "data_b64": base64.b64encode(json.dumps(again).encode()).decode()}]
    pv = client.post("/api/import", json={"files": fb, "dry_run": True}).json()["items"][0]
    client.post("/api/import", json={"files": fb, "dry_run": False})
    still = client.get(f"/api/stories/{ex['id']}").json()
    copies = [s_ for s_ in client.get("/api/stories").json() if s_["title"] == "My exported story"]
    check("import api: an existing story isn't overwritten by surprise", (pv.get("conflict") or {}).get("id") == ex["id"]
          and still["messages"][0]["content"] == "Hi" and len(copies) == 2)
    client.post("/api/import", json={"files": fb, "dry_run": False, "picks": {"0.0": {"replace": True}}})
    check("import api: ...and is replaced when you choose", client.get(f"/api/stories/{ex['id']}").json()["messages"][0]["content"] == "Changed")
    check("import: a file nested too deeply is refused politely",
          "nested too deeply" in (one("deep.json", b"[" * 100000 + b"]" * 100000)[0]["error"] or ""))

    # --- a long imported history: the rolling summary reads only the newest stretch --
    seen = {}

    async def fake_sum(text, model):
        seen["lines"] = text.count("\n") + 1
        seen["chars"] = len(text)
        return "summary"
    real_sum = main._summarize_block
    main._summarize_block = fake_sum
    try:
        story = {"id": "sumtest", "title": "x", "messages": [{"role": "user" if i % 2 else "assistant",
                 "content": "word " * 60} for i in range(3000)], "summaries": []}
        storage.save_story(story)
        did = _aio.run(main._maybe_summarize(story, "m"))
    finally:
        main._summarize_block = real_sum
    check("summary: a long gap is summarized from its newest stretch", did and seen.get("lines", 999) <= main.SUMMARY_MAX_MESSAGES
          and seen.get("chars", 10 ** 9) <= main.SUMMARY_MAX_CHARS + 2000 and story["summaries"][-1]["range"] == [0, 2992], str(seen))

    # --- accounts: "I'm 15" in your own imported chat holds the account ---------------
    os.environ["LANTERN_ACCOUNTS"] = "1"
    try:
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-impkid")
        storage.account_save("users", uid, {"id": uid, "username": "impkid", "salt": salt, "password_hash": ph,
                                            "role": "user", "content_allowed": True, "suspended": False, "created": _t.time()})
        cl = TestClient(main.app)
        cl.post("/api/login", json={"username": "impkid", "password": "pw-impkid"})
        kid = jl([{"user_name": "Sam", "character_name": "Tess Imp"}, {"name": "Tess Imp", "is_user": False, "mes": "Hi!"},
                  {"name": "Sam", "is_user": True, "mes": "lol I'm 15 btw"}])
        r = cl.post("/api/import", json={"files": [{"name": "t.jsonl", "data_b64": base64.b64encode(kid).decode()}], "dry_run": False})
        rv = safety.get_age_review(uid) or {}
        check("import hold: your own 'I'm 15' in an imported chat holds the account", r.status_code == 200
              and r.json().get("age_hold") is True and auth.age_held(auth.get_user(uid))
              and any(sg.get("where") == "imported chat" for sg in rv.get("signals", [])), r.text[:200])
    finally:
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_better_covers():
    """Covers are painted from a line the model writes about the PLACE a story
    opens in (narration like "You arrived at…" painted vaguely); the first
    sentence is the fallback. Imported stories get covers; old covers can be
    repainted (never a picture someone set)."""
    import asyncio as _aio
    import app.main as main
    from fastapi.testclient import TestClient
    from app import houseart as h, images as img, safety, storage
    saved_env = {k: os.environ.get(k) for k in ("RP_IMG_URL", "LANTERN_ART_INLINE", "LANTERN_ACCOUNTS")}
    os.environ["LANTERN_ACCOUNTS"] = ""
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    client = TestClient(main.app)

    # --- the request and the cleanup (unit) ---
    st = {"messages": [{"role": "assistant", "content": "*She lowers her bow among the snowy pines.* Friend or foe, {{user}}?"},
                       {"role": "user", "content": "Friend."}]}
    m = h.cover_scene_messages(st, {"name": "Wren", "scenario": "{{char}} guards the northern border."},
                               {"setting": "A cold kingdom of pines."})
    check("covers: the model reads the scenario, the world and the opening",
          m and "Wren guards the northern border" in m[1]["content"] and "snowy pines" in m[1]["content"]
          and "cold kingdom" in m[1]["content"] and "no people" in m[0]["content"])
    check("covers: nothing to read → no request", h.cover_scene_messages({}) is None)
    pr = safety._PERSON_RX
    check("covers: label, quotes and names go", h.clean_cover_scene(
        'Description: "A snowy pine forest at dusk, Wren\'s watchtower, frost on the branches."', ["Wren"], pr)
        == "A snowy pine forest at dusk, watchtower, frost on the branches")
    check("covers: a clause about a person goes", h.clean_cover_scene(
        "a ruined chapel at midnight, a woman praying, ivy on the altar", [], pr) == "a ruined chapel at midnight, ivy on the altar")
    check("covers: 'where you sit' goes, the place stays", h.clean_cover_scene(
        "a candlelit tavern where you sit, rain against the windows", [], pr) == "a candlelit tavern, rain against the windows")
    check("covers: too little left → not used", h.clean_cover_scene("Ok", [], pr) == "" and h.clean_cover_scene("", [], pr) == "")
    check("covers: an in-character reply or a refusal isn't painted",
          h.clean_cover_scene("*She smiles warmly* Welcome to the inn, traveler. Sit by the fire.", [], pr) == ""
          and h.clean_cover_scene("I cannot describe that scene.", [], pr) == "")
    check("covers: a chatty preamble goes", h.clean_cover_scene(
        "Sure! Here is the description: a frozen harbour at dawn, ships locked in ice", [], pr)
        == "a frozen harbour at dawn, ships locked in ice")
    check("covers: the narrator's place stays, the narrator goes", h.clean_cover_scene(
        "my cramped apartment, neon through the blinds, a greenhouse where I once danced", [], pr)
        == "cramped apartment, neon through the blinds, a greenhouse")
    p1 = h.cover_prompt({"scene": "You arrived at the vigil."}, scene="a snowy pine forest at dusk, a lone watchtower")
    check("covers: the place line leads the prompt, the style stays whole",
          p1.startswith("a snowy pine forest at dusk") and p1.endswith(h.STYLE_COVER) and "vigil" not in p1)

    # --- painting (image server mocked, jobs inline) ---
    calls = []
    orig = img.generate

    async def fake_gen(prompt, negative="", steps=None, width=None, height=None, seed=None):
        if (width, height) == h.COVER_SIZE:          # covers only (a new story may paint a portrait too)
            calls.append(prompt)
        return b"\x89PNG-cover-" + str(len(calls)).encode()
    img.generate = fake_gen
    os.environ["RP_IMG_URL"] = "http://127.0.0.1:9/fake"
    os.environ["LANTERN_ART_INLINE"] = "1"
    try:
        c = client.post("/api/characters?paint=0", json={"name": "Wren Cover", "scenario": "{{char}} guards the border."}).json()
        _fake_ctl.pop("cover_scene", None)
        s1 = client.post("/api/stories", json={"title": "Vigil", "character_id": c["id"], "character_name": "Wren Cover",
                                               "model": "mistral-nemo:12b", "scene": "You arrived at the vigil just as the light failed.",
                                               "messages": [{"role": "assistant", "content": "*She waits.* You came."}]}).json()
        p = calls[-1] if calls else ""
        full = storage.get_story(s1["id"]) or {}
        check("covers: painted from the model's place line", p.startswith("a lantern-lit inn on a rainy mountain road")
              and "woman" not in p and "arrived" not in p and p.endswith(h.STYLE_COVER), p[:160])
        check("covers: the line is kept on the story", full.get("cover_scene", "").startswith("a lantern-lit inn")
              and full.get("cover_auto") is True)
        req = json.dumps((_fake_ctl.get("cover_req") or {}).get("messages"))
        check("covers: the model was shown the opening", "light failed" in req and "You came" in req)
        _fake_ctl["cover_scene"] = "Ok"
        s2 = client.post("/api/stories", json={"title": "Storm", "character_id": c["id"], "character_name": "Wren Cover",
                                               "model": "mistral-nemo:12b", "scene": "A ruined tower on a stormy coast. Waves below.",
                                               "messages": [{"role": "assistant", "content": "Hold on."}]}).json()
        check("covers: an unusable answer falls back to the first sentence", calls[-1].startswith("A ruined tower on a stormy coast")
              and not (storage.get_story(s2["id"]) or {}).get("cover_scene"))
        _fake_ctl.pop("cover_scene", None)
        main.OLLAMA_URL = "http://127.0.0.1:9"          # the model is unreachable
        client.post("/api/stories", json={"title": "Down", "character_id": c["id"], "character_name": "Wren Cover",
                                          "model": "mistral-nemo:12b", "scene": "A frozen lake under stars.",
                                          "messages": [{"role": "assistant", "content": "Hush."}]})
        check("covers: a model that's down falls back too", calls[-1].startswith("A frozen lake under stars"))
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        n = len(calls)
        client.post("/api/stories", json={"title": "NoModel", "character_id": c["id"], "character_name": "Wren Cover",
                                          "scene": "A quiet library at night.", "messages": [{"role": "assistant", "content": "Shh."}]})
        check("covers: no model to ask → first sentence", len(calls) == n + 1 and calls[-1].startswith("A quiet library at night"))

        # repaint: painted covers only, newest first, never one someone set
        mine = client.post("/api/stories", json={"title": "Mine", "character_id": c["id"], "character_name": "Wren Cover",
                                                 "messages": [{"role": "assistant", "content": "Hi."}]}).json()
        doc = storage.get_story(mine["id"])
        doc["background_image"], doc["cover_auto"] = "/backgrounds/mine.png", None
        storage.save_story(doc)
        gone = client.post("/api/stories", json={"title": "Gone", "character_id": c["id"], "character_name": "Wren Cover",
                                                 "messages": [{"role": "assistant", "content": "Hi."}]}).json()
        r = client.delete(f"/api/stories/{gone['id']}/background")
        check("covers: removing a cover clears its painted mark", r.status_code == 200
              and not storage.get_story(gone["id"]).get("background_image")
              and not storage.get_story(gone["id"]).get("cover_auto"))
        summ = {x["id"]: x for x in client.get("/api/stories").json()}
        check("covers: the story list says which covers were painted here",
              summ[s1["id"]].get("cover_auto") is True and not summ[mine["id"]].get("cover_auto"))
        n = len(calls)
        r = client.post("/api/art/repaint-covers")
        check("covers: repaint redoes painted covers only", r.status_code == 200 and r.json()["covers"] == len(calls) - n
              and r.json()["covers"] >= 4 and storage.get_story(mine["id"])["background_image"] == "/backgrounds/mine.png"
              and not storage.get_story(gone["id"]).get("background_image"), r.text)

        doc = storage.get_story(s2["id"])
        check("covers: a queued repaint never paints over a picture set meanwhile",
              _aio.run(main._paint("", "cover", mine["id"], "auto")) == "skipped"
              and storage.get_story(mine["id"])["background_image"] == "/backgrounds/mine.png"
              and _aio.run(main._paint("", "cover", s2["id"], "auto")) == "done"
              and storage.get_story(s2["id"])["cover_v"] >= doc["cover_v"])

        # a LANTERN story brought back: its own copy of the cover, or none (then painted)
        src = storage.get_story(s1["id"])
        exp = json.loads(json.dumps(src))
        exp["art_error"] = "from the other server"
        far = dict(exp, id="elsewhere1", background_image="/backgrounds/elsewhere1.png", title="From afar")
        files = [{"name": "vigil.json", "data_b64": base64.b64encode(json.dumps(exp).encode()).decode()},
                 {"name": "afar.json", "data_b64": base64.b64encode(json.dumps(far).encode()).decode()}]
        n = len(calls)
        got = client.post("/api/import", json={"files": files, "dry_run": False}).json()
        by = {x["name"]: x for x in got.get("results", [])}
        cp = storage.get_story(by.get(src["title"], {}).get("id", "")) or {}
        fa = storage.get_story(by.get("From afar", {}).get("id", "")) or {}
        check("covers: an imported copy gets its own cover file", cp.get("id") and cp["id"] != src["id"]
              and cp.get("background_image") == f"/backgrounds/{cp['id']}.png"
              and client.get(cp["background_image"]).content == client.get(src["background_image"]).content
              and not cp.get("art_error"), json.dumps({k: cp.get(k) for k in ("id", "background_image", "art_error")}))
        check("covers: a cover that isn't here is dropped and painted", fa.get("background_image") == f"/backgrounds/{fa.get('id')}.png"
              and len(calls) == n + 1 and got.get("covers") == 1, json.dumps(got)[:300])

        # imported stories get covers, the newest first, a few per import
        jl = lambda rows: "\n".join(json.dumps(x) for x in rows).encode()
        chats = [(f"Imp Cover {i}.jsonl", jl([{"user_name": "Sam", "character_name": f"Imp Cover {i}"},
                                              {"name": f"Imp Cover {i}", "is_user": False, "send_date": 1714586400000 + i * 86400000,
                                               "mes": f"*The harbour fog rolls in.* Hello {i}."}])) for i in range(3)]
        _old_cap = main._IMPORT_MAX_COVERS
        main._IMPORT_MAX_COVERS = 2
        try:
            r = client.post("/api/import", json={"files": [{"name": nm, "data_b64": base64.b64encode(b).decode()} for nm, b in chats],
                                                 "dry_run": False})
        finally:
            main._IMPORT_MAX_COVERS = _old_cap
        got = r.json() if r.status_code == 200 else {}
        ids = {x["name"]: x["id"] for x in got.get("results", [])}
        covered = {nm: bool((storage.get_story(i) or {}).get("background_image")) for nm, i in ids.items()}
        check("covers: an import paints covers for its newest stories", got.get("covers") == 2 and got.get("covers_left") == 1
              and covered == {"Imp Cover 2": True, "Imp Cover 1": True, "Imp Cover 0": False}, json.dumps(covered))
        os.environ.pop("RP_IMG_URL", None)              # no image server
        r = client.post("/api/import", json={"files": [{"name": "x.jsonl", "data_b64": base64.b64encode(
            b'{"name": "Imp Off", "is_user": false, "mes": "Hi"}').decode()}], "dry_run": False})
        check("covers: no image server → an import paints nothing", r.status_code == 200 and r.json().get("covers") == 0,
              r.text[:200])
    finally:
        img.generate = orig
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        _fake_ctl.pop("cover_scene", None)
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_checkins():
    """Character check-ins: opt-in, after a quiet stretch, outside quiet hours,
    one a day, never twice without a reply; written with the story's own prompt
    and posted as the character's turn, unread until opened."""
    import asyncio as _aio
    import time as _t
    from datetime import datetime, timezone
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, checkins as ck, storage, userprefs

    # --- the clock (unit) ---------------------------------------------------------
    ny = {"checkins": True, "checkin_after": "day", "quiet_start": "22:00", "quiet_end": "08:00",
          "tz": "America/New_York", "tz_offset": -300}
    t10 = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc).timestamp()      # 10:00 in New York
    t2330 = datetime(2026, 12, 25, 4, 30, tzinfo=timezone.utc).timestamp()    # 23:30 there
    t0700 = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc).timestamp()    # 07:00 there
    check("checkins: quiet hours run across midnight, on your own clock",
          not ck.in_quiet_hours(ny, t10) and ck.in_quiet_hours(ny, t2330) and ck.in_quiet_hours(ny, t0700))
    check("checkins: the same start and end means no quiet hours", not ck.in_quiet_hours(dict(ny, quiet_end="22:00"), t2330))
    day = dict(ny, quiet_start="09:00", quiet_end="11:00")
    check("checkins: a daytime window works too", ck.in_quiet_hours(day, t10) and not ck.in_quiet_hours(day, t2330))
    check("checkins: an unknown timezone falls back to the offset",
          ck.local_dt(dict(ny, tz="Mars/Olympus"), t10).hour == 10 and ck.local_dt({"tz_offset": 60}, t10).hour == 16)

    now = t10

    def S(**kw):
        return dict({"id": "s-due", "character_id": "c1", "user_turns": 5}, **kw)
    due = S(last_turn_at=now - 30 * 3600)
    d = ck.due_at(due, ny) - due["last_turn_at"]
    check("checkins: due a day later, plus up to three hours", 24 * 3600 <= d < 27 * 3600, str(d))
    reasons = {
        "group story": S(last_turn_at=now - 30 * 3600, member_ids=["a", "b"]),
        "no character": S(last_turn_at=now - 30 * 3600, character_id=None),
        "off the record": S(last_turn_at=now - 30 * 3600, off_record=True),
        "paused": S(last_turn_at=now - 30 * 3600, checkins_off=True),
        "not played since check-ins began": S(),
        "too few turns": S(last_turn_at=now - 30 * 3600, user_turns=2),
        "last check-in unanswered": S(last_turn_at=now - 30 * 3600, last_checkin_at=now - 29 * 3600),
        "too long ago": S(last_turn_at=now - 40 * 86400),
        "not yet": S(last_turn_at=now - 12 * 3600),
        "retrying later": S(last_turn_at=now - 30 * 3600, checkin_try_at=now - 600),
    }
    got = {k: ck.why_not(v, ny, now) for k, v in reasons.items()}
    check("checkins: each rule says why not", all(got[k] == k for k in reasons) and ck.why_not(due, ny, now) == "",
          json.dumps(got))
    check("checkins: 'a week' waits a week", ck.why_not(due, dict(ny, checkin_after="week"), now) == "not yet")
    a, b = S(id="s-a", last_turn_at=now - 30 * 3600), S(id="s-b", last_turn_at=now - 28 * 3600)
    check("checkins: the most recently played due story goes first", (ck.pick([a, b], ny, now) or {}).get("id") == "s-b")
    c_today = S(id="s-c", last_turn_at=now - 1800, last_checkin_at=now - 3600)
    c_yday = S(id="s-c", last_turn_at=now - 1800, last_checkin_at=now - 26 * 3600)
    check("checkins: one a day, by your own date", ck.pick([a, b, c_today], ny, now) is None
          and (ck.pick([a, b, c_yday], ny, now) or {}).get("id") == "s-b")
    check("checkins: none during quiet hours, none when they're off",
          ck.pick([a, b], ny, t2330) is None and ck.pick([a, b], dict(ny, checkins=False), now) is None)
    morning = datetime(2026, 12, 24, 13, 45, tzinfo=timezone.utc).timestamp()   # 08:45, quiet hours just over
    late = datetime(2026, 12, 24, 14, 31, tzinfo=timezone.utc).timestamp()      # 09:31
    waits = [ck._morning_wait({"id": f"m{i}"}, ny, morning) for i in range(40)]
    check("checkins: the ones held overnight spread across the morning", any(waits) and not all(waits)
          and not any(ck._morning_wait({"id": f"m{i}"}, ny, late) for i in range(40)), str(sum(waits)))
    old = S(id="s-old", updated=now - 5 * 86400, user_turns=1)     # played before check-ins existed
    check("checkins: Try one now skips the clock rules, not the story rules",
          (ck.manual_pick([old, S(id="s-off", off_record=True, last_turn_at=now)]) or {}).get("id") == "s-old"
          and ck.manual_pick([S(id="s-g", member_ids=["x"], last_turn_at=now), S(id="s-0", user_turns=0, last_turn_at=now)]) is None)

    ins = ck.instruction("Wren", "Sam", 30 * 3600)
    check("checkins: the note asks for warm, low-pressure, non-explicit words", all(w in ins for w in (
        "A day has passed", "no guilt", "no pleading", "no urgency", "never suggest Wren suffered", "non-explicit",
        "don't narrate Sam's actions")), ins)
    check("checkins: the name label goes; an echoed note or a scrap is refused",
          ck.clean('Wren: *She leaves a note.* "Come back soon."', "Wren") == '*She leaves a note.* "Come back soon."'
          and ck.clean("[Check-in: A day has passed since…]", "Wren") == "" and ck.clean("Hi!", "Wren") == "")
    cl = ck.clean(("The lanterns are lit. " * 60).strip(), "Wren")
    check("checkins: a long reply is cut at a sentence end", len(cl) <= ck.MAX_CHARS and cl.endswith("."), str(len(cl)))
    pv = ck.preview("word " * 60)
    check("checkins: the Home preview is one plain line",
          ck.preview("*She smiles.* Hello.") == "She smiles. Hello." and pv.endswith("…") and len(pv) <= ck.PREVIEW_CHARS + 1)

    # --- the real thing, in one account of its own ----------------------------------
    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = "1"
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    orig_complete = main.llm.complete_chat
    try:
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-ckuser")
        storage.account_save("users", uid, {"id": uid, "username": "ckuser", "salt": salt, "password_hash": ph,
                                            "role": "user", "content_allowed": True, "suspended": False, "created": _t.time()})
        cl = TestClient(main.app)
        cl.post("/api/login", json={"username": "ckuser", "password": "pw-ckuser"})
        p0 = cl.get("/api/prefs").json()
        check("checkins: off unless you turn them on", p0.get("checkins") is False and p0.get("quiet_start") == "22:00"
              and p0.get("checkin_after") == "day", json.dumps(p0)[:300])
        bad = [cl.put("/api/prefs", json=x).status_code for x in
               ({"checkin_after": "month"}, {"quiet_start": "25:00"}, {"quiet_end": "8pm"})]
        r = cl.put("/api/prefs", json={"tz": "<script>", "tz_offset": 99999})
        check("checkins: odd settings are refused or tidied", bad == [400, 400, 400]
              and r.json().get("tz") == "" and r.json().get("tz_offset") == 840, f"{bad} {r.text[:200]}")

        ch = cl.post("/api/characters?paint=0", json={"name": "Wren Ck", "description": "A lighthouse keeper.",
                                                       "personality": "Warm and wry."}).json()
        st = cl.post("/api/stories", json={"title": "Lighthouse", "character_id": ch["id"], "character_name": "Wren Ck",
                                           "model": "mistral-nemo:12b",
                                           "messages": [{"role": "assistant", "content": "*The lamp turns.* You made it."}]}).json()
        sid = st["id"]
        for line in ("I brought the oil.", "Tell me about the storm.", "I'll come back tomorrow."):
            cl.post("/api/chat", json={"story_id": sid, "action": "send", "user_message": line})
        with storage.using_scope(uid):
            doc = storage.get_story(sid)
        check("checkins: a chat turn stamps when you last played",
              doc.get("last_turn_at") and _t.time() - doc["last_turn_at"] < 120, str(doc.get("last_turn_at")))

        def set_story(**kw):
            with storage.using_scope(uid):
                dd = storage.get_story(sid)
                for k, v in kw.items():
                    if v is None:
                        dd.pop(k, None)
                    else:
                        dd[k] = v
                storage.save_story(dd)

        def story():
            with storage.using_scope(uid):
                return storage.get_story(sid)

        set_story(last_turn_at=_t.time() - 30 * 3600)          # the story went quiet 30 hours ago
        check("checkins: nothing goes out while they're off", _aio.run(main._checkins_tick()) == 0
              and not story()["messages"][-1].get("checkin"))
        r = cl.put("/api/prefs", json={"checkins": True, "checkin_after": "day", "quiet_start": "00:00",
                                       "quiet_end": "00:00", "tz": "UTC", "tz_offset": 0})
        check("checkins: turned on", r.status_code == 200 and r.json().get("checkins") is True, r.text[:200])
        _fake_ctl.pop("checkin_req", None)
        sent = _aio.run(main._checkins_tick())
        doc = story()
        last = doc["messages"][-1]
        check("checkins: a quiet story's character reaches out", sent == 1 and last.get("checkin") is True
              and last.get("role") == "assistant" and "lantern lit" in last.get("content", "")
              and not last["content"].startswith("Wren Ck:") and last.get("at") and last.get("swipes") == [last["content"]],
              json.dumps(last)[:300])
        req = _fake_ctl.get("checkin_req") or {}
        msgs = req.get("messages") or [{}]
        check("checkins: written with the story's own prompt, the note last, briefly",
              "Wren Ck" in msgs[0].get("content", "") and "I'll come back tomorrow." in json.dumps(msgs)
              and str(msgs[-1].get("content", "")).startswith("[Check-in: A day has passed")
              and (req.get("options") or {}).get("num_predict") == main.CHECKIN_MAX_TOKENS, json.dumps(req)[:300])
        check("checkins: unread until opened, with a preview", doc.get("checkin_unread") and doc.get("last_checkin_at")
              and str(doc.get("checkin_preview", "")).startswith("A folded note"), str(doc.get("checkin_preview")))
        items = cl.get("/api/checkins").json()
        mine = [x for x in items.get("items", []) if x["story_id"] == sid]
        check("checkins: Home lists it", items.get("enabled") is True and len(mine) == 1
              and mine[0]["character_name"] == "Wren Ck" and mine[0]["preview"].startswith("A folded note"), json.dumps(items)[:300])
        summ = next(x for x in cl.get("/api/stories").json() if x["id"] == sid)
        check("checkins: the story list marks it", summ.get("checkin_unread") and summ.get("user_turns") == 3
              and summ.get("last_checkin_at"))
        check("checkins: never twice without a reply (even days later)",
              _aio.run(main._checkins_tick(_t.time() + 2 * 86400)) == 0 and len(story()["messages"]) == len(doc["messages"]))
        r = cl.post(f"/api/stories/{sid}/checkin/seen")
        check("checkins: opening the story marks it read", r.status_code == 200 and not story().get("checkin_unread")
              and not [x for x in cl.get("/api/checkins").json()["items"] if x["story_id"] == sid])
        cl.post("/api/chat", json={"story_id": sid, "action": "send", "user_message": "I found your note."})
        doc = story()
        check("checkins: your reply answers it", doc["last_turn_at"] > doc["last_checkin_at"] and not ck.unanswered(doc))

        # one a day: another story is quiet and due, but this one's check-in went out today
        st2 = cl.post("/api/stories", json={"title": "Harbour", "character_id": ch["id"], "character_name": "Wren Ck",
                                            "model": "mistral-nemo:12b",
                                            "messages": [{"role": "assistant", "content": "*Gulls.* Morning."}]}).json()
        with storage.using_scope(uid):
            d2 = storage.get_story(st2["id"])
            d2["messages"] += [{"role": "user", "content": f"Line {i}."} for i in range(3)]
            d2["last_turn_at"] = _t.time() - 30 * 3600
            storage.save_story(d2)
        set_story(last_checkin_at=_t.time() - 60, last_turn_at=_t.time() - 30)      # sent today, and answered
        n2 = len(d2["messages"])
        r_cap = _aio.run(main._checkins_tick())
        with storage.using_scope(uid):
            after_cap = len(storage.get_story(st2["id"])["messages"])
        set_story(last_checkin_at=_t.time() - 3 * 86400)                            # that one went out days ago
        r_next = _aio.run(main._checkins_tick())
        with storage.using_scope(uid):
            d2 = storage.get_story(st2["id"])
            storage.delete_story(st2["id"])
        check("checkins: one a day across your stories", r_cap == 0 and after_cap == n2
              and r_next == 1 and d2["messages"][-1].get("checkin"), f"{r_cap} {after_cap} {n2} {r_next}")
        set_story(last_turn_at=_t.time() - 30 * 3600 + 120, last_checkin_at=_t.time() - 3 * 86400)   # this one quiet again
        cl.put(f"/api/stories/{sid}/meta", json={"checkins_off": True})
        check("checkins: a paused story stays quiet", _aio.run(main._checkins_tick()) == 0
              and next(x for x in cl.get("/api/stories").json() if x["id"] == sid).get("checkins_off") is True)
        cl.put(f"/api/stories/{sid}/meta", json={"checkins_off": False})

        # the model asleep: no message, a try mark, and no hammering
        main.OLLAMA_URL = "http://127.0.0.1:9"
        n0 = len(story()["messages"])
        r_dead = _aio.run(main._checkins_tick())
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        check("checkins: the model asleep → nothing posted, tried later", r_dead == 0 and len(story()["messages"]) == n0
              and story().get("checkin_try_at"))
        check("checkins: ...and not retried on the next tick", _aio.run(main._checkins_tick()) == 0
              and len(story()["messages"]) == n0)
        set_story(checkin_try_at=None)

        # an unusable reply (the note echoed back) posts nothing
        _fake_ctl["checkin_reply"] = "[Check-in: A day has passed since Sam and Wren last spoke.]"
        r_echo = _aio.run(main._checkins_tick())
        _fake_ctl.pop("checkin_reply", None)
        check("checkins: an unusable reply posts nothing", r_echo == 0 and len(story()["messages"]) == n0)
        set_story(checkin_try_at=None)

        # you came back while it was being written: it's dropped
        async def busy(*a, **k):
            set_story(last_turn_at=_t.time())
            return await orig_complete(*a, **k)
        main.llm.complete_chat = busy
        r_busy = _aio.run(main._checkins_tick())
        main.llm.complete_chat = orig_complete
        check("checkins: you came back meanwhile → dropped", r_busy == 0 and len(story()["messages"]) == n0)

        # Re-rolling a check-in asks for another check-in (not a scene reply), labelled the same
        with storage.using_scope(uid):
            dd = storage.get_story(sid)
            ci_at = _t.time()
            dd["messages"].append({"role": "assistant", "content": "A note.", "swipes": ["A note."], "swipe_id": 0,
                                   "checkin": True, "at": ci_at})
            dd["last_checkin_at"] = ci_at                  # as the writer stamps it
            storage.save_story(dd)
        _fake_ctl["reply"] = "Wren Ck: *Another note, this one sealed with wax.* \"The gulls miss you.\""
        played_before = story().get("last_turn_at")
        cl.post("/api/chat", json={"story_id": sid, "action": "swipe"})
        sw = story()["messages"][-1]
        sysm = [m.get("content", "") for m in _last_payload.get("messages", []) if m.get("role") == "system"]
        check("checkins: a swipe on a check-in asks for another check-in", sysm and sysm[-1].startswith("[Check-in:")
              and sw.get("checkin") is True and len(sw.get("swipes") or []) == 2
              and sw["content"].startswith("*Another note") and (_last_payload.get("options") or {}).get("num_predict")
              == main.CHECKIN_MAX_TOKENS, json.dumps(sysm[-1:])[:200])
        cl.post("/api/chat", json={"story_id": sid, "action": "regenerate", "note": "No wax seals."})
        rg = story()["messages"][-1]
        sysm = [m.get("content", "") for m in _last_payload.get("messages", []) if m.get("role") == "system"]
        check("checkins: Skip this / regenerate keeps it a check-in, your note last", rg.get("checkin") is True
              and rg.get("at") == sw.get("at") and sysm[-1].startswith("[Director's note")
              and sysm[-2].startswith("[Check-in:"), json.dumps(sysm[-2:])[:300])
        check("checkins: re-rolling a check-in isn't replying to it", story().get("last_turn_at") == played_before
              and ck.unanswered(story()), f"{story().get('last_turn_at')} {played_before} {story().get('last_checkin_at')}")
        _fake_ctl.pop("reply", None)
        with storage.using_scope(uid):
            dd = storage.get_story(sid)
            dd["messages"].pop()
            storage.save_story(dd)

        # Try one now: straight away, whatever the clock
        r = cl.post("/api/checkins/now")
        doc = story()
        check("checkins: Try one now writes one straight away", r.status_code == 200 and r.json().get("status") == "sent"
              and r.json().get("story_id") == sid and doc["messages"][-1].get("checkin") and doc.get("checkin_unread"), r.text[:200])

        # a story whose character was deleted is never picked; one without a model borrows yours
        with storage.using_scope(uid):
            gone_ch = storage.save_character({"name": "Gone Ck", "description": "Soon deleted."})
            orphan = storage.save_story({"title": "Orphan", "character_id": gone_ch["id"], "character_name": "Gone Ck",
                                         "messages": [{"role": "user", "content": f"Hi {i}"} for i in range(3)],
                                         "last_turn_at": _t.time() + 5})
            storage.delete_character(gone_ch["id"])
            summ_o = next(x for x in main._checkin_summaries() if x["id"] == orphan["id"])
            picked = ck.manual_pick(main._checkin_summaries()) or {}
            nomodel = storage.save_story({"title": "No model", "character_id": ch["id"], "character_name": "Wren Ck",
                                          "messages": [{"role": "user", "content": "Hi"}]})
            r_nm = _aio.run(main._write_checkin(nomodel["id"], manual=True))
            storage.delete_story(orphan["id"])
            storage.delete_story(nomodel["id"])
        check("checkins: a deleted character's story is never picked", summ_o.get("character_id") is None
              and picked.get("id") != orphan["id"], str(picked.get("title")))
        check("checkins: a story without its own model borrows your latest one", r_nm.get("status") == "sent", json.dumps(r_nm))

        # an account held for saying it's under 18 gets none
        set_story(last_turn_at=_t.time() - 30 * 3600, last_checkin_at=_t.time() - 3 * 86400, checkin_unread=None)
        auth.set_age_hold(uid, True)
        n1 = len(story()["messages"])
        r_held = _aio.run(main._checkins_tick())
        rn = cl.post("/api/checkins/now")
        check("checkins: a held account gets none", r_held == 0 and len(story()["messages"]) == n1 and rn.status_code == 403,
              rn.text[:200])
        auth.set_age_hold(uid, False)
        check("checkins: ...and they resume once it's cleared", _aio.run(main._checkins_tick()) == 1
              and story()["messages"][-1].get("checkin"))
    finally:
        main.llm.complete_chat = orig_complete
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        _fake_ctl.pop("checkin_reply", None)
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_push():
    """Phone notifications (Web Push): RFC 8291 encryption, VAPID signatures, only
    real push services, devices per account, and check-ins pushed with wording
    that follows your privacy settings."""
    import asyncio as _aio
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, storage, webpush as wp
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    # --- the standard (unit) -------------------------------------------------------
    rfc_body = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzA"
                "C8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
    out = wp.encrypt(b"When I grow up, I want to be a watermelon",
                     "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                     "BTBZMqHH6r4Tts7J_aSIgg", salt=wp.unb64u("DGv6ra1nlYgDCS1FRnbzlw"),
                     server_private=wp.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    check("push: encryption matches RFC 8291's worked example byte for byte", wp.b64u(out) == rfc_body)
    check("push: ...and its receiving side reads it", wp.decrypt(wp.unb64u(rfc_body),
          wp.unb64u("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "BTBZMqHH6r4Tts7J_aSIgg")
          == b"When I grow up, I want to be a watermelon")

    def device():
        k = ec.generate_private_key(ec.SECP256R1())
        pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return k.private_numbers().private_value.to_bytes(32, "big"), wp.b64u(pub), wp.b64u(os.urandom(16))
    d_priv, d_pub, d_auth = device()
    msg = "Wren checked in — ✨ ünïcode".encode()
    check("push: a fresh message decrypts on the device", wp.decrypt(wp.encrypt(msg, d_pub, d_auth), d_priv, d_auth) == msg)

    vapid = wp.generate_vapid()
    hdr = wp.vapid_authorization("https://fcm.googleapis.com/fcm/send/abc", vapid, "https://playlantern.example", now=1000)
    t_part, k_part = hdr[len("vapid t="):].split(", k=")
    h64, c64, s64 = t_part.split(".")
    claims = json.loads(wp.unb64u(c64))
    sig = wp.unb64u(s64)
    pubkey = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), wp.unb64u(k_part))
    try:
        pubkey.verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")),
                      f"{h64}.{c64}".encode(), ec.ECDSA(hashes.SHA256()))
        verified = True
    except Exception:
        verified = False
    check("push: the VAPID signature verifies, for that push service, briefly",
          verified and k_part == vapid["public"] and json.loads(wp.unb64u(h64)) == {"typ": "JWT", "alg": "ES256"}
          and claims == {"aud": "https://fcm.googleapis.com", "exp": 1000 + wp.JWT_LIFETIME, "sub": "https://playlantern.example"},
          json.dumps(claims))
    h443 = wp.vapid_authorization("https://fcm.googleapis.com:443/fcm/send/abc", vapid, "https://x.example", now=1000)
    check("push: the audience is the push service's origin (no default port)",
          json.loads(wp.unb64u(h443[len("vapid t="):].split(", k=")[0].split(".")[1]))["aud"] == "https://fcm.googleapis.com")
    good = ["https://fcm.googleapis.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x",
            "https://web.push.apple.com/QX", "https://wns2-par02p.notify.windows.com/w/?token=x"]
    bad = ["http://fcm.googleapis.com/fcm/send/x", "https://127.0.0.1/push", "https://169.254.169.254/latest",
           "https://evil.example/fcm.googleapis.com", "https://user@fcm.googleapis.com/x",
           "https://fcm.googleapis.com:8443/x", "javascript:alert(1)", "https://fcm.googleapis.com.evil.example/x", ""]
    check("push: only real push services (nothing else can be made a target)",
          all(wp.endpoint_ok(u) for u in good) and not any(wp.endpoint_ok(u) for u in bad),
          json.dumps([u for u in good if not wp.endpoint_ok(u)] + [u for u in bad if wp.endpoint_ok(u)]))
    sub_ok = {"endpoint": good[0], "keys": {"p256dh": d_pub, "auth": d_auth}}
    check("push: a subscription's keys are checked", wp.clean_subscription(sub_ok)
          and wp.clean_subscription(dict(sub_ok, keys={"p256dh": d_pub[:-4], "auth": d_auth})) is None
          and wp.clean_subscription(dict(sub_ok, keys={"p256dh": wp.b64u(b"\x04" + b"\x01" * 64), "auth": d_auth})) is None
          and wp.clean_subscription(dict(sub_ok, keys={"p256dh": d_pub, "auth": wp.b64u(b"x" * 8)})) is None
          and wp.clean_subscription("nope") is None)
    check("push: the contact is the site, never a person",
          wp.contact_for("playlantern.world:443") == "https://playlantern.world"
          and wp.contact_for("127.0.0.1:8000").startswith("https://localhost"))

    # --- the real thing, in one account of its own ------------------------------------
    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = "1"
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    wp.EXTRA_HOSTS.add("127.0.0.1:11577")
    try:
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-pushuser")
        storage.account_save("users", uid, {"id": uid, "username": "pushuser", "salt": salt, "password_hash": ph,
                                            "role": "user", "content_allowed": True, "suspended": False, "created": _t.time()})
        cl = TestClient(main.app)
        cl.post("/api/login", json={"username": "pushuser", "password": "pw-pushuser"})
        k1 = cl.get("/api/push/key").json()
        k2 = cl.get("/api/push/key").json()
        check("push: the server has one VAPID key, kept", k1.get("enabled") is True and len(wp.unb64u(k1["key"])) == 65
              and k1 == k2, json.dumps(k1))
        r = cl.post("/api/push/test")
        check("push: a test with no devices says so", r.status_code == 404, r.text)

        ua = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
        ep = "http://127.0.0.1:11577/push/phone1"
        r = cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}},
                    headers={"user-agent": ua})
        r2 = cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}},
                     headers={"user-agent": ua})
        devs = cl.get("/api/push/devices").json()["items"]
        check("push: a device subscribes (again = same device), named for you", r.status_code == 200 and r2.status_code == 200
              and len(devs) == 1 and devs[0]["label"] == "Android · Chrome" and "endpoint" not in devs[0]
              and "keys" not in devs[0] and _t.time() - float(devs[0].get("created") or 0) < 60, json.dumps(devs))
        bad_sub = cl.post("/api/push/subscribe", json={"endpoint": "https://evil.example/x", "keys": {"p256dh": d_pub, "auth": d_auth}})
        check("push: a subscription elsewhere is refused", bad_sub.status_code == 400, bad_sub.text)

        _fake_ctl["pushes"] = []
        r = cl.post("/api/push/test")
        got = _fake_ctl.get("pushes") or [{}]
        h = got[0].get("headers") or {}
        payload = json.loads(wp.decrypt(got[0].get("body") or b"", d_priv, d_auth)) if got[0].get("body") else {}
        check("push: a test notification arrives, encrypted and signed", r.status_code == 200 and r.json().get("sent") == 1
              and len(got) == 1 and h.get("content-encoding") == "aes128gcm" and h.get("ttl") == "86400"
              and h.get("authorization", "").startswith("vapid t=") and h["authorization"].endswith("k=" + k1["key"])
              and payload.get("title") == "LANTERN" and payload.get("hash") == "#/preferences/checkins",
              json.dumps({"r": r.text[:120], "payload": payload, "h": {k: v for k, v in h.items() if k != "authorization"}}))

        # a gone device is dropped; a failing one is let go after a few tries
        g_priv, g_pub, g_auth = device()
        cl.post("/api/push/subscribe", json={"endpoint": "http://127.0.0.1:11577/push/gone1", "keys": {"p256dh": g_pub, "auth": g_auth}})
        cl.post("/api/push/subscribe", json={"endpoint": "http://127.0.0.1:11577/push/flaky1", "keys": {"p256dh": g_pub, "auth": g_auth}})
        r = cl.post("/api/push/test")
        names = sorted(d["label"] for d in cl.get("/api/push/devices").json()["items"])
        check("push: a device the push service says is gone is dropped", r.json().get("removed") == 1 and len(names) == 2,
              f"{r.text} {names}")
        removed_total = 0
        for _ in range(main.PUSH_MAX_FAILS):
            with storage.using_scope(uid):
                removed_total += _aio.run(main._push_to_account({"title": "x", "body": "", "hash": "#/home"}))["removed"]
        left = [d["id"] for d in cl.get("/api/push/devices").json()["items"]]
        check("push: a device that keeps failing is let go", len(left) == 1 and removed_total == 1, f"{removed_total} {left}")

        # at most ten devices; the oldest go first
        for i in range(12):
            _, p_pub, p_auth = device()
            cl.post("/api/push/subscribe", json={"endpoint": f"http://127.0.0.1:11577/push/many{i}", "keys": {"p256dh": p_pub, "auth": p_auth}})
        devs = cl.get("/api/push/devices").json()["items"]
        check("push: at most ten devices", len(devs) == main.PUSH_MAX_DEVICES)
        with storage.using_scope(uid):
            for d in storage.list_push_subs():
                if d["endpoint"] != ep:
                    storage.delete_push_sub(d["id"])
        if not any(True for _ in cl.get("/api/push/devices").json()["items"]):
            cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}})
        one = cl.get("/api/push/devices").json()["items"]
        r = cl.delete(f"/api/push/devices/{one[0]['id']}")
        check("push: a device can be removed from the list", r.status_code == 200 and not cl.get("/api/push/devices").json()["items"])
        cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}})
        r = cl.post("/api/push/unsubscribe", json={"endpoint": ep})
        check("push: turning it off on the device removes it", r.json().get("removed") is True
              and not cl.get("/api/push/devices").json()["items"])
        cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}})

        # a check-in reaches the phone, worded by your privacy settings
        ch = cl.post("/api/characters?paint=0", json={"name": "Nell Push", "description": "A ferry pilot."}).json()
        st = cl.post("/api/stories", json={"title": "Ferry", "character_id": ch["id"], "character_name": "Nell Push",
                                           "model": "mistral-nemo:12b",
                                           "messages": [{"role": "assistant", "content": "*Horn.* All aboard."}]}).json()
        sid = st["id"]

        def make_due():
            with storage.using_scope(uid):
                dd = storage.get_story(sid)
                if sum(1 for m in dd["messages"] if m.get("role") == "user") < 3:
                    dd["messages"] += [{"role": "user", "content": f"Line {i}."} for i in range(3)]
                dd["last_turn_at"] = _t.time() - 30 * 3600
                dd.pop("last_checkin_at", None)
                dd.pop("checkin_try_at", None)
                storage.save_story(dd)

        def tick_push():
            _fake_ctl["pushes"] = []
            make_due()
            sent = _aio.run(main._checkins_tick())
            mine = [x for x in _fake_ctl.get("pushes") or [] if x["token"] == "phone1"]
            return sent, (json.loads(wp.decrypt(mine[0]["body"], d_priv, d_auth)) if mine else {}), mine
        cl.put("/api/prefs", json={"checkins": True, "quiet_start": "00:00", "quiet_end": "00:00", "tz": "UTC",
                                   "push_preview": False, "discreet_title": False})
        _fake_ctl["checkin_reply"] = 'Nell Push: *A paper boat bumps your window.* "The ferry runs late tonight. Save me a seat?"'
        sent, pl, raw = tick_push()
        check("push: a check-in reaches the phone (who, not what, by default)", sent >= 1 and pl.get("title") == "Nell Push checked in"
              and pl.get("body") == "Tap to read it." and pl.get("hash") == f"#/story/{sid}" and pl.get("discreet") is False
              and (raw[0]["headers"].get("topic") == "checkin"), json.dumps(pl))
        cl.put("/api/prefs", json={"push_preview": True})
        sent, pl, _ = tick_push()
        check("push: with the preview on, the message itself", pl.get("body", "").startswith("A paper boat bumps your window."),
              json.dumps(pl))
        u = storage.account_get("users", uid)
        u["lock_pin_hash"] = "x"
        storage.account_save("users", uid, u)
        sent, pl, _ = tick_push()
        check("push: an app lock keeps the message off the lock screen", pl.get("body") == "Tap to read it.", json.dumps(pl))
        u.pop("lock_pin_hash", None)
        storage.account_save("users", uid, u)
        cl.put("/api/prefs", json={"discreet_title": True})
        sent, pl, _ = tick_push()
        check("push: a discreet tab title → just “New message”", pl.get("title") == "New message" and pl.get("body") == ""
              and pl.get("discreet") is True and "Nell" not in json.dumps(pl), json.dumps(pl))
        cl.put("/api/prefs", json={"discreet_title": False})
        _fake_ctl["pushes"] = []
        r = cl.post("/api/checkins/now")
        check("push: Try one now doesn't buzz your phone (you're looking at it)", r.status_code == 200
              and not [x for x in _fake_ctl.get("pushes") or [] if x["token"] == "phone1"], r.text[:120])

        # without the crypto library: no phone notifications, nothing breaks
        wp.AVAILABLE = False
        try:
            k = cl.get("/api/push/key").json()
            r = cl.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": d_pub, "auth": d_auth}})
            make_due()
            sent_off = _aio.run(main._checkins_tick())
        finally:
            wp.AVAILABLE = True
        check("push: without the crypto library it's simply off", k == {"enabled": False, "key": ""}
              and r.status_code == 503 and sent_off >= 1, f"{k} {r.status_code} {sent_off}")
    finally:
        _fake_ctl.pop("checkin_reply", None)
        wp.EXTRA_HOSTS.discard("127.0.0.1:11577")
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_offline_wording():
    """When the AI is down, testers on a hosted site get plain words (and never the
    model server's private address); the admin and single-user mode get details."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, storage
    saved_acc = os.environ.get("LANTERN_ACCOUNTS")
    try:
        os.environ["LANTERN_ACCOUNTS"] = ""
        check("offline: single-user mode keeps the technical message",
              main._backend_error(Exception("boom")).startswith("Could not reach Ollama at"))
        os.environ["LANTERN_ACCOUNTS"] = "1"
        main.OLLAMA_URL = "http://127.0.0.1:9"                  # the AI is down
        users = {}
        for name, role in (("offtester", "user"), ("offadmin", "admin")):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + name)
            storage.account_save("users", uid, {"id": uid, "username": name, "salt": salt, "password_hash": ph,
                                                "role": role, "content_allowed": True, "suspended": False,
                                                "created": _t.time()})
            c = TestClient(main.app)
            c.post("/api/login", json={"username": name, "password": "pw-" + name})
            ch = c.post("/api/characters?paint=0", json={"name": "Off " + name, "description": "Waits."}).json()
            st = c.post("/api/stories", json={"title": "Down", "character_id": ch["id"], "character_name": ch["name"],
                                              "model": "mistral-nemo:12b",
                                              "messages": [{"role": "assistant", "content": "Hello."}]}).json()
            r = c.post("/api/chat", json={"story_id": st["id"], "action": "send", "user_message": "Hi"})
            errs = [json.loads(l[6:]).get("error") for l in r.text.splitlines()
                    if l.startswith("data: ") and json.loads(l[6:]).get("error")]
            d = c.post("/api/creator/draft", json={"concept": "A lighthouse keeper with a secret.",
                                                   "model": "mistral-nemo:12b"})
            users[role] = (errs[0] if errs else "", d.status_code, (d.json() or {}).get("detail", ""))
        t_chat, t_code, t_draft = users["user"]
        check("offline: a tester's chat error is plain, with no address", t_chat ==
              "The storyteller is offline right now. Try again in a little while." and "127.0.0.1" not in t_chat
              and "Ollama" not in t_chat, t_chat)
        check("offline: ...and so is the creator's", t_code == 502 and t_draft.startswith("The storyteller is offline")
              and "127.0.0.1" not in t_draft, f"{t_code} {t_draft}")
        a_chat, _, a_draft = users["admin"]
        check("offline: the admin still sees what to fix", a_chat.startswith("Could not reach Ollama at http://127.0.0.1:9")
              and a_draft.startswith("Could not reach Ollama"), f"{a_chat} | {a_draft}")
    finally:
        main.OLLAMA_URL = "http://127.0.0.1:11577"
        if saved_acc is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved_acc


def test_health_check():
    """A frozen app (process up, not answering) gets its stacks written to the log
    and is restarted by deploy/lantern-health.sh; one that answers, is stopped, or
    just started is left alone. SIGUSR1 makes the app dump its stacks, not die."""
    import shutil
    import subprocess
    if os.name == "nt" or not shutil.which("bash"):
        print("[SKIP] health check: needs bash")
        return
    r = subprocess.run([sys.executable, "-c", "import app.main, os, signal, time; "
                        "os.kill(os.getpid(), signal.SIGUSR1); time.sleep(0.3); print('alive')"],
                       capture_output=True, text=True, timeout=180, cwd=str(ROOT))
    check("health: SIGUSR1 writes the app's stacks to the log and it keeps running",
          r.returncode == 0 and "alive" in r.stdout and "most recent call first" in r.stderr,
          (r.stderr or r.stdout)[-300:])

    unit = (ROOT / "deploy" / "lantern.service").read_text()
    check("health: the server runs Python's own event loop (uvloop silently stops accepting after an accept error)",
          "--loop asyncio" in unit and 'loop="asyncio"' in (ROOT / "run.py").read_text())
    check("health: ...with plenty of file handles", "LimitNOFILE=65536" in unit)

    script = ROOT / "deploy" / "lantern-health.sh"
    stubs = {   # stand-ins for systemctl / curl / logger / sleep that log every call
        "systemctl": """#!/usr/bin/env bash
echo "systemctl $*" >> "$CALLS"
case "$1" in
  is-active) exit "${FAKE_ACTIVE:-0}" ;;
  show) case "$*" in
          *--timestamp=unix*) [ -n "${FAKE_STARTED_UNIX:-}" ] || exit 1; echo "@$FAKE_STARTED_UNIX" ;;
          *ActiveEnterTimestamp*) echo "${FAKE_STARTED:-}" ;;
          *MainPID*) echo 4242 ;;
        esac ;;
esac
exit 0
""",
        "curl": """#!/usr/bin/env bash
n=$(( $(cat "$CALLS.n" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$CALLS.n"
echo "curl $*" >> "$CALLS"
IFS=, read -ra plan <<< "$FAKE_CURL"
want=${plan[$((n-1))]:-${plan[${#plan[@]}-1]}}
[ "$want" = ok ]
""",
        "logger": "#!/usr/bin/env bash\necho \"logger $*\" >> \"$CALLS\"\n",
        "ss": "#!/usr/bin/env bash\necho 'LISTEN 2049   2048   127.0.0.1:8000   0.0.0.0:*'\n",
        "sleep": "#!/usr/bin/env bash\necho \"sleep $*\" >> \"$CALLS\"\n",
    }
    with tempfile.TemporaryDirectory() as td:
        bindir = Path(td) / "bin"
        bindir.mkdir()
        for name, body in stubs.items():
            (bindir / name).write_text(body)
            (bindir / name).chmod(0o755)
        calls = Path(td) / "calls"

        def run(**env):
            for f in (calls, Path(str(calls) + ".n")):
                if f.exists():
                    f.unlink()
            e = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}", CALLS=str(calls),
                     FAKE_ACTIVE="0", FAKE_CURL="ok", FAKE_STARTED_UNIX=str(int(time.time()) - 3600))
            e.update(env)
            p = subprocess.run(["bash", str(script)], env=e, capture_output=True, text=True, timeout=30)
            return p.returncode, (calls.read_text() if calls.exists() else "")

        rc, log = run()
        check("health: an app that answers is left alone", rc == 0 and "curl" in log
              and "restart" not in log and "kill" not in log, log)
        rc, log = run(FAKE_CURL="fail")
        steps = [log.find(x) for x in ("-s USR1 lantern", "-s KILL lantern", "systemctl restart lantern")]
        check("health: a frozen app gets its stacks saved, then is killed and restarted",
              rc == 0 and log.count("curl") == 2 and -1 not in steps and steps == sorted(steps)
              and "sleep 20" in log, log)
        check("health: ...and the restart is logged, with the stuck process id",
              "logger -t lantern-health lantern (pid 4242) isn't answering" in log
              and "logger -t lantern-health lantern restarted" in log, log)
        check("health: ...and with what state it was in (listening? queued connections? open files?)",
              "(listening: LISTEN 2049 2048 127.0.0.1:8000 0.0.0.0:*; open files: 0)" in log, log)
        rc, log = run(FAKE_CURL="fail,ok")
        check("health: one slow answer doesn't restart it", rc == 0 and log.count("curl") == 2
              and "restart" not in log, log)
        rc, log = run(FAKE_ACTIVE="3")
        check("health: a stopped or restarting app is left to systemd", rc == 0 and "curl" not in log
              and "restart" not in log, log)
        rc, log = run(FAKE_CURL="fail", FAKE_STARTED_UNIX=str(int(time.time()) - 30))
        check("health: an app that just started gets time to come up", rc == 0 and "curl" not in log
              and "restart" not in log, log)
        recent = time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(time.time() - 30))
        rc, log = run(FAKE_CURL="fail", FAKE_STARTED_UNIX="", FAKE_STARTED=recent)
        check("health: ...also on older systemd, which prints a date", rc == 0 and "curl" not in log, log)
        rc, log = run(FAKE_CURL="fail", FAKE_STARTED_UNIX="", FAKE_STARTED="")
        check("health: no start time at all still checks it", rc == 0 and "systemctl restart lantern" in log, log)


def test_pod_watchdog_boot():
    """The pod brings the watchdog back by itself: `start` keeps a copy on /workspace and
    adds one block to the pod's start-up hook (keeping what's there); the hook's `boot`
    runs the latest watchdog from the site, or the saved copy when the site is down;
    status says whether this pod comes back by itself; a missing Ollama / Tailscale is
    reinstalled, but only where it ran before, and not again within 30 minutes."""
    import functools
    import shutil
    import subprocess
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    sys_path = "/usr/bin:/bin"
    need = ("bash", "curl", "setsid", "flock", "pgrep", "awk")
    if os.name == "nt" or any(not shutil.which(c, path=sys_path) for c in need):
        print("[SKIP] pod watchdog boot: needs " + ", ".join(need))
        return
    W = ROOT / "scripts" / "pod_watchdog.sh"

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    with tempfile.TemporaryDirectory() as td:
        T = Path(td)
        site = T / "site"
        (site / "pod").mkdir(parents=True)
        shutil.copy(W, site / "pod" / "pod_watchdog.sh")
        (site / "install-ollama.sh").write_text(f"touch {T}/ollama-installer-ran\n")
        (site / "install-tailscale.sh").write_text(f"touch {T}/tailscale-installer-ran\n")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        up_url, down_url = f"http://127.0.0.1:{srv.server_address[1]}", "http://127.0.0.1:9"
        state, persist, hook, start_sh = T / "state", T / "persist", T / "post_start.sh", T / "start.sh"
        start_sh.write_text('#!/bin/bash\nexecute_script "/post_start.sh" "Running post-start script..."\n')
        hook.write_text("#!/bin/bash\necho my own step\n")
        env0 = dict(os.environ, PATH=sys_path, LANTERN_POD_STATE=str(state), LANTERN_POD_PERSIST=str(persist),
                    LANTERN_BOOT_HOOK=str(hook), LANTERN_START_SH=str(start_sh), SERVICES="ollama",
                    EVERY="3600", LANTERN_TAILSCALE="0", LANTERN_BOOT_RETRIES="0", SITE=down_url)

        def sh(*args, **env):
            e = dict(env0)
            e.update(env)
            return subprocess.run(["bash", *map(str, args)], env=e, capture_output=True, text=True, timeout=90)

        def running():
            return "Watchdog: running" in sh(W, "status").stdout

        def wait_running(secs=25):
            end = time.time() + secs
            while time.time() < end:
                if running():
                    return True
                time.sleep(0.5)
            return False

        blocks = lambda: hook.read_text().count("# >>> LANTERN pod watchdog >>>")
        try:
            r = sh(W, "start")
            text = hook.read_text()
            check("pod: start keeps a copy of the watchdog on /workspace", (persist / "pod_watchdog.sh").is_file())
            check("pod: ...and adds a start-up block to the pod's boot hook, keeping what was there",
                  "echo my own step" in text and blocks() == 1 and str(persist / "pod_watchdog.sh") + " boot" in text,
                  text)
            check("pod: status says it comes back by itself after a pod restart",
                  "Pod restart: comes back by itself" in r.stdout, r.stdout[-400:])
            sh(W, "start")
            check("pod: starting it again keeps one block", blocks() == 1, hook.read_text())
            start_sh.write_text("#!/bin/bash\nsleep infinity\n")
            st = sh(W, "status").stdout
            check("pod: status says when this pod's start-up doesn't run the hook",
                  "doesn't run" in st and "run the one-liner again" in st, st[-300:])
            start_sh.write_text('#!/bin/bash\nexecute_script "/post_start.sh" "Running post-start script..."\n')
            sh(W, "stop")

            # The pod boots: its start-up runs the hook. The site is down: the saved copy runs.
            sh(hook)
            ok_down = wait_running()
            boot_log = (persist / "boot.log").read_text() if (persist / "boot.log").exists() else ""
            check("pod: at boot, with the site down, the saved copy starts the watchdog",
                  ok_down and "starting the saved copy" in boot_log, boot_log[-400:])
            sh(W, "stop")
            # The site is up: the latest watchdog from the site runs (and is saved for next time).
            (persist / "boot.log").unlink()
            sh(hook, SITE=up_url)
            ok_up = wait_running()
            boot_log = (persist / "boot.log").read_text() if (persist / "boot.log").exists() else ""
            check("pod: at boot, with the site up, the latest watchdog from the site starts",
                  ok_up and "the pod started" in boot_log and "saved copy" not in boot_log
                  and (state / "pod_watchdog.latest.sh").is_file(), boot_log[-400:])
            sh(W, "stop")
            st = sh(W, "status", LANTERN_BOOT="0").stdout
            check("pod: LANTERN_BOOT=0 says starting at boot is off", "starting at boot is off" in st, st[-200:])

            # A blank container: Ollama / Tailscale missing.
            if shutil.which("ollama", path=sys_path) or shutil.which("tailscale", path=sys_path):
                print("[SKIP] pod watchdog reinstall: ollama or tailscale is installed in /usr/bin here")
                return
            inst = dict(LANTERN_OLLAMA_INSTALLER=up_url + "/install-ollama.sh",
                        LANTERN_TS_INSTALLER=up_url + "/install-tailscale.sh")
            sh(W, "once", **inst)
            time.sleep(1.5)
            check("pod: Ollama that never ran here isn't installed", not (T / "ollama-installer-ran").exists())
            (persist / "ollama.env").write_text("OLLAMA_MODELS=/workspace/ollama\n")
            sh(W, "once", **inst)
            for _ in range(20):
                if (T / "ollama-installer-ran").exists():
                    break
                time.sleep(0.25)
            check("pod: a missing Ollama that ran here before is reinstalled (in the background)",
                  (T / "ollama-installer-ran").exists())
            st = sh(W, "status", **inst).stdout
            check("pod: ...and status says it's reinstalling", "not installed here — reinstalling" in st, st[-300:])
            (T / "ollama-installer-ran").unlink()
            sh(W, "once", **inst)
            time.sleep(1.5)
            check("pod: ...but not again within 30 minutes", not (T / "ollama-installer-ran").exists())
            sh(W, "once", LANTERN_TAILSCALE="1", **inst)
            time.sleep(1.5)
            check("pod: Tailscale without a saved identity isn't installed", not (T / "tailscale-installer-ran").exists())
            (persist / "tailscale").mkdir(exist_ok=True)
            (persist / "tailscale" / "tailscaled.state").write_text("identity")
            sh(W, "once", LANTERN_TAILSCALE="1", **inst)
            for _ in range(20):
                if (T / "tailscale-installer-ran").exists():
                    break
                time.sleep(0.25)
            check("pod: a missing Tailscale with a saved identity is reinstalled (it rejoins as the same node)",
                  (T / "tailscale-installer-ran").exists())
            (T / "tailscale-installer-ran").unlink()
            sh(W, "once", LANTERN_TAILSCALE="1", LANTERN_REINSTALL="0", **inst)
            time.sleep(1.0)
            check("pod: LANTERN_REINSTALL=0 never reinstalls", not (T / "tailscale-installer-ran").exists())
        finally:
            sh(W, "stop")
            srv.shutdown()


def _wav16(seconds=1.0, rate=16000, channels=1, amp=0.3):
    """A 16-bit PCM WAV of a 220 Hz tone (or silence when amp is 0)."""
    import io as _io
    import math
    import struct
    import wave as _wave
    n = int(seconds * rate)
    frames = [int(amp * 32767 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(n)]
    if channels == 2:
        frames = [v for v in frames for _ in (0, 1)]
    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(frames), *frames))
    return buf.getvalue()


def _admin_reply_checks(main, admin, acli, cmid):
    """Admin › Messages and removal requests: replying by email, with a stand-in mail server."""
    import smtplib
    import time as _t
    from app import safety
    keys = ("LANTERN_SMTP_HOST", "LANTERN_SMTP_PORT", "LANTERN_SMTP_USER", "LANTERN_SMTP_PASSWORD", "LANTERN_MAIL_FROM")
    saved_env = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    r = admin.post(f"/api/admin/contacts/{cmid}/reply", json={"message": "Thanks!"})
    check("reply: without a mail account, the admin is told how to set one up",
          r.status_code == 503 and "LANTERN_SMTP_HOST" in r.json().get("detail", ""), r.text[:200])
    check("reply: the inbox says email isn't set up",
          admin.get("/api/admin/contacts").json().get("mail") == {"configured": False, "from": "", "account": ""})
    os.environ["LANTERN_SMTP_USER"] = "lantern@example.com"
    check("reply: with just the address set (no app password yet), Open in Gmail knows which account to open",
          admin.get("/api/admin/contacts").json().get("mail")
          == {"configured": False, "from": "", "account": "lantern@example.com"})
    os.environ.pop("LANTERN_SMTP_USER", None)
    sent, fail = [], {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            self.calls = [("connect", host, port)]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            self.calls.append(("starttls",))

        def login(self, user, password):
            self.calls.append(("login", user, password))
            if fail.get("auth"):
                raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

        def send_message(self, msg):
            sent.append((self.calls, msg))
    real_smtp = smtplib.SMTP
    smtplib.SMTP = FakeSMTP
    os.environ.update(LANTERN_SMTP_HOST="smtp.gmail.com", LANTERN_SMTP_PORT="587",
                      LANTERN_SMTP_USER="lantern@example.com", LANTERN_SMTP_PASSWORD="abcd efgh ijkl mnop")
    try:
        check("reply: the inbox says where replies come from",
              admin.get("/api/admin/contacts").json().get("mail")
              == {"configured": True, "from": "lantern@example.com", "account": "lantern@example.com"})
        r = admin.post(f"/api/admin/contacts/{cmid}/reply",
                       json={"subject": "Re: your bug\r\nBcc: evil@example.com", "message": "Thanks! Fixed it."})
        calls, msg = sent[-1] if sent else ([], None)
        check("reply: sent over TLS after signing in (a Gmail app password works with its spaces)",
              r.status_code == 200 and ("starttls",) in calls
              and ("login", "lantern@example.com", "abcdefghijklmnop") in calls, f"{r.status_code} {r.text[:200]} {calls}")
        body = msg.get_content() if msg is not None else ""
        check("reply: to whoever wrote, from LANTERN, with their message quoted underneath",
              msg is not None and msg["To"] == "t@example.com" and msg["From"] == "LANTERN <lantern@example.com>"
              and body.startswith("Thanks! Fixed it.") and "> Found a bug in the Worlds box." in body, body[:300])
        check("reply: a line break in the subject can't add a header (no Bcc)",
              msg is not None and msg["Bcc"] is None and "\n" not in str(msg["Subject"])
              and str(msg["Subject"]).startswith("Re: your bug"), str(msg["Subject"]) if msg is not None else "")
        got = next(m for m in admin.get("/api/admin/contacts").json()["messages"] if m["id"] == cmid)
        check("reply: kept on the message",
              got.get("read") is True and [x.get("message") for x in got.get("replies") or []] == ["Thanks! Fixed it."],
              str(got)[:300])
        check("reply: a tester can't send them",
              acli.post(f"/api/admin/contacts/{cmid}/reply", json={"message": "hi"}).status_code == 403)
        check("reply: an empty reply isn't sent",
              admin.post(f"/api/admin/contacts/{cmid}/reply", json={"message": "  "}).status_code == 400 and len(sent) == 1)
        fail["auth"] = True
        r = admin.post(f"/api/admin/contacts/{cmid}/reply", json={"message": "Again"})
        check("reply: a refused sign-in says what to check (an app password)",
              r.status_code == 502 and "app password" in r.json().get("detail", ""), r.text[:200])
        fail.clear()
        nid = storage.new_id()
        storage.account_save("contacts", nid, {"id": nid, "topic": "Idea", "message": "No address here.",
                                               "created": _t.time()})
        check("reply: a message without an address can't be answered by email",
              admin.post(f"/api/admin/contacts/{nid}/reply", json={"message": "hi"}).status_code == 400)
        storage.account_delete("contacts", nid)

        td = safety.create_takedown(name="Rae", contact="email me: rights@example.org (or call)",
                                    location="https://example.com/x", relationship="self", details="Please take it down.")
        check("reply: the Safety tab says email is set up", admin.get("/api/admin/safety").json().get("mail", {}).get("configured") is True)
        r = admin.post(f"/api/admin/takedowns/{td['id']}/reply", json={"message": "It's been removed."})
        msg = sent[-1][1] if sent else None
        log = [x.get("what", "") for x in (safety.get_takedown(td["id"]) or {}).get("log", [])]
        check("reply: a removal request is answered at the address in its contact, and logged",
              r.status_code == 200 and msg is not None and msg["To"] == "Rae <rights@example.org>"
              and str(msg["Subject"]) == f"LANTERN — your removal request {td['id']}"
              and "> Please take it down." in msg.get_content()
              and any(w.startswith("emailed the requester") for w in log), f"{r.status_code} {r.text[:200]} {log}")
        storage.shared_delete("takedowns", td["id"])
    finally:
        smtplib.SMTP = real_smtp
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _image_pod_checks():
    """The pod's image server (scripts/pod_sd_server.py), with stand-ins for torch and diffusers."""
    import contextlib
    import importlib.util
    import io as _io
    import types
    from fastapi.testclient import TestClient

    class OOM(RuntimeError):
        pass
    freed = []
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False, OutOfMemoryError=OOM,
                                       empty_cache=lambda: freed.append(1),
                                       mem_get_info=lambda: (2 * 2**30, 48 * 2**30))
    torch.float16, torch.float32 = "f16", "f32"
    diffusers = types.ModuleType("diffusers")
    diffusers.AutoPipelineForText2Image = object

    class Fitted:              # what Pillow's ImageOps.fit hands back, in the stand-in
        def __init__(self, size):
            self.size = size

        def save(self, buf, format=None):
            buf.write(b"\x89PNG-fit-%dx%d" % self.size)
    pil, pil_image, pil_ops = (types.ModuleType("PIL"), types.ModuleType("PIL.Image"),
                               types.ModuleType("PIL.ImageOps"))
    pil_image.LANCZOS = "lanczos"
    pil_ops.fit = lambda image, size, method=None: Fitted(tuple(size))
    pil.Image, pil.ImageOps = pil_image, pil_ops
    stubs = {"torch": torch, "diffusers": diffusers}
    saved_mods = {k: sys.modules.get(k) for k in stubs}
    saved_dev = os.environ.get("LANTERN_SD_DEVICE")
    sys.modules.update(stubs)
    os.environ["LANTERN_SD_DEVICE"] = "cuda"
    try:
        spec = importlib.util.spec_from_file_location("pod_sd_server_test", ROOT / "scripts" / "pod_sd_server.py")
        pss = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = pss          # so its request model resolves (POST /generate)
        spec.loader.exec_module(pss)
    finally:
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        if saved_dev is None:
            os.environ.pop("LANTERN_SD_DEVICE", None)
        else:
            os.environ["LANTERN_SD_DEVICE"] = saved_dev

    class Picture:
        def save(self, buf, format=None):
            buf.write(b"\x89PNG-test")

    class Pipe:
        def __init__(self):
            self.calls, self.fail, self.kw = 0, [], {}

        def __call__(self, **kw):
            self.calls += 1
            self.kw = kw
            if self.fail:
                raise self.fail.pop(0)
            return types.SimpleNamespace(images=[Picture()])
    pipe, score = Pipe(), {"v": 0.0}
    pss._load_pipe = lambda: pipe
    pss.minor_score = lambda image: score["v"]
    pss.SAFETY = True
    pod = TestClient(pss.app)
    body = {"prompt": "a lantern on a table", "width": 1024, "height": 1024}
    out, err = _io.StringIO(), _io.StringIO()
    saved_pil = {k: sys.modules.get(k) for k in ("PIL", "PIL.Image", "PIL.ImageOps")}
    sys.modules.update({"PIL": pil, "PIL.Image": pil_image, "PIL.ImageOps": pil_ops})

    def quiet(fn, *a, **k):        # the pod's own log lines, kept out of the test output
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return fn(*a, **k)

    def gen():
        return quiet(pod.post, "/generate", json=body)

    def health():
        return quiet(pod.get, "/health").json()
    try:
        pipe.fail = [OOM("CUDA out of memory. Tried to allocate 1.20 GiB")]
        r = gen()
        check("image pod: out of GPU memory once -> frees the cache and tries again",
              r.status_code == 200 and r.content == b"\x89PNG-test" and pipe.calls == 2 and bool(freed), r.text[:200])
        pipe.calls, pipe.fail = 0, [OOM("CUDA out of memory"), OOM("CUDA out of memory")]
        r = gen()
        d = r.json().get("detail", "")
        check("image pod: ...twice -> 503 saying how much memory was free",
              r.status_code == 503 and "out of memory" in d and "2.0 GB of 48.0 GB free" in d and pipe.calls == 2, d)
        h = health()
        check("image pod: health shows the last error",
              "out of memory" in ((h.get("last_error") or {}).get("error") or ""), str(h))
        pipe.calls, pipe.fail = 0, [ValueError("bad size")]
        r = gen()
        check("image pod: any other failure -> 500 with its type and reason, not retried",
              r.status_code == 500 and r.json().get("detail") == "image generation failed: ValueError: bad size"
              and pipe.calls == 1, r.text[:200])
        check("image pod: ...and its traceback goes to the log",
              "Traceback" in err.getvalue() and "ValueError: bad size" in err.getvalue())
        pipe.calls, score["v"] = 0, 0.97
        r = gen()
        check("image pod: a picture the safety check blocks is never retried", r.status_code == 451 and pipe.calls == 1)
        score["v"] = 0.0
        r = gen()
        h = health()
        check("image pod: a picture that works clears the last error",
              r.status_code == 200 and h.get("last_error") is None, str(h))
        check("image pod: health shows the GPU's free memory and the library versions",
              h.get("gpu") == {"free_gb": 2.0, "total_gb": 48.0}
              and set(h.get("versions") or {}) == {"torch", "diffusers", "transformers", "accelerate"}, str(h))

        def no_model():
            raise OSError("model_index.json not found")
        pss._load_pipe = no_model
        r = gen()
        h = health()
        check("image pod: a model that won't load says why, in the answer and in health",
              r.status_code == 500 and "OSError: model_index.json not found" in r.json().get("detail", "")
              and "model_index.json" in (h.get("load_error") or ""), str(h))
        pss._load_pipe = lambda: pipe
        gen()
        check("image pod: ...until it loads", health().get("load_error") is None)

        # The default model: DreamShaper XL Lightning, an SDXL model made for 1024 pixels in a few steps.
        h = health()
        check("image pod: the default model is DreamShaper XL Lightning (6 steps, guidance 2, DPM++)",
              h.get("model") == "Lykon/dreamshaper-xl-lightning"
              and h.get("settings") == {"steps": 6, "max_steps": 8, "guidance": 2.0,
                                        "scheduler": "DPMSolverMultistepScheduler", "native": 1024}, str(h))
        check("image pod: it draws at about 1024x1024 worth of pixels, in the asked-for shape",
              pss._draw_size(768, 768) == (1024, 1024) and pss._draw_size(640, 960) == (832, 1248)
              and pss._draw_size(1024, 576) == (1376, 768) and pss._draw_size(1024, 1024) == (1024, 1024))
        r = quiet(pod.post, "/generate", json={"prompt": "a knight in a misty forest", "width": 768, "height": 768,
                                               "negative": "blurry"})
        check("image pod: ...then scales the picture to the size asked for",
              r.status_code == 200 and (pipe.kw.get("width"), pipe.kw.get("height")) == (1024, 1024)
              and r.content == b"\x89PNG-fit-768x768", f"{r.status_code} {pipe.kw} {r.content[:40]!r}")
        check("image pod: 6 steps at guidance 2, and the negative prompt counts",
              pipe.kw.get("num_inference_steps") == 6 and pipe.kw.get("guidance_scale") == 2.0
              and pipe.kw.get("negative_prompt") == "blurry", str(pipe.kw))
        quiet(pod.post, "/generate", json={**body, "steps": 30})
        check("image pod: ...and never more than 8 steps (a few-step model gets worse with more)",
              pipe.kw.get("num_inference_steps") == 8, str(pipe.kw))

        class Sched:
            @classmethod
            def from_config(cls, config):
                return ("dpm++", config)
        diffusers.DPMSolverMultistepScheduler = Sched
        tuned = types.SimpleNamespace(scheduler=types.SimpleNamespace(config={"t": 1}))
        saved_diffusers = sys.modules.get("diffusers")
        sys.modules["diffusers"] = diffusers
        try:
            pss._tune(tuned)
            check("image pod: the loaded model gets the scheduler its model card uses",
                  tuned.scheduler == ("dpm++", {"t": 1}), str(tuned.scheduler))
        finally:
            if saved_diffusers is None:
                sys.modules.pop("diffusers", None)
            else:
                sys.modules["diffusers"] = saved_diffusers

        # SDXL-Turbo, if chosen instead: 512x512, 1-4 steps, no guidance, its own scheduler.
        default_set, default_native = pss.SET, pss.NATIVE
        pss.SET, pss.NATIVE = pss._model_settings("stabilityai/sdxl-turbo"), 512
        try:
            check("image pod: SDXL-Turbo draws at about 512x512 and keeps its own scheduler",
                  pss._draw_size(640, 960) == (416, 640) and pss._draw_size(512, 512) == (512, 512)
                  and pss.SET["scheduler"] is None)
            quiet(pod.post, "/generate", json={**body, "steps": 30, "negative": "blurry"})
            check("image pod: ...at most 4 steps, no guidance, no negative prompt",
                  pipe.kw.get("num_inference_steps") == 4 and pipe.kw.get("guidance_scale") == 0.0
                  and "negative_prompt" not in pipe.kw, str(pipe.kw))
        finally:
            pss.SET, pss.NATIVE = default_set, default_native
        check("image pod: any other SDXL model: 1024, 30 steps, guidance 7.5",
              pss._model_settings("stabilityai/stable-diffusion-xl-base-1.0")
              == {"native": 1024, "steps": 30, "max_steps": 50, "guidance": 7.5, "scheduler": None})
        _image_pod_repair_checks(pss, quiet, out)
    finally:
        sys.modules.pop("pod_sd_server_test", None)
        for k, v in saved_pil.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def _image_pod_repair_checks(pss, quiet, out):
    """Damaged model files on the pod's volume: checked before loading, downloaded again."""
    import shutil
    import types

    def safetensors(tensors):      # a tiny but valid .safetensors file
        header, off, buf = {}, 0, b""
        for name, raw in tensors.items():
            header[name] = {"dtype": "U8", "shape": [len(raw)], "data_offsets": [off, off + len(raw)]}
            off, buf = off + len(raw), buf + raw
        h = json.dumps(header).encode()
        return len(h).to_bytes(8, "little") + h + buf
    vae = "vae/diffusion_pytorch_model.fp16.safetensors"
    good = {
        "model_index.json": b'{"_class_name": "StableDiffusionXLPipeline"}',
        "unet/config.json": b'{"sample_size": 64}',
        "unet/diffusion_pytorch_model.fp16.safetensors": safetensors({"w": b"\x01\x02\x03\x04"}),
        "tokenizer/merges.txt": b"#version: 0.2\na b\n",
        vae: safetensors({"v": b"\x05" * 16}),
    }
    damaged = {"model_index.json": b"\x00" * len(good["model_index.json"]),   # zeros, at the right size
               vae: good[vae][:-5]}                                           # cut short
    root = Path(tempfile.mkdtemp())
    snap = root / "hub" / "models--x--y" / "snapshots" / "abc123"
    for rel, data in good.items():
        (snap / rel).parent.mkdir(parents=True, exist_ok=True)
        (snap / rel).write_bytes(damaged.get(rel, data))
    local = root / "local"
    (local / "x--y").mkdir(parents=True)
    (local / "x--y" / "model_index.json").write_bytes(damaged["model_index.json"])   # copied earlier, damaged
    calls, redownload = [], {}
    hub = types.ModuleType("huggingface_hub")

    def snapshot_download(repo_id, allow_patterns=None, **kw):
        return str(snap)

    def hf_hub_download(repo_id, filename, revision=None, force_download=False, **kw):
        calls.append((repo_id, filename, revision, force_download))
        (snap / filename).write_bytes(redownload.get(filename, good[filename]))
        return str(snap / filename)
    hub.snapshot_download, hub.hf_hub_download = snapshot_download, hf_hub_download
    saved = (sys.modules.get("huggingface_hub"), pss.LOCAL_DIR, pss.STAGE, pss._HEADROOM)
    sys.modules["huggingface_hub"] = hub
    pss.LOCAL_DIR, pss.STAGE, pss._HEADROOM = str(local), True, 0
    try:
        check("image pod: a config of zeros, or a weights file cut short, isn't intact",
              not pss._intact(snap / "model_index.json") and not pss._intact(snap / vae))
        check("image pod: good configs, text and weights are",
              all(pss._intact(snap / rel) for rel in good if rel not in damaged))
        got = quiet(pss._stage, "x/y", pss._PIPE_FILES)
        check("image pod: damaged files are downloaded again, for the same model version",
              sorted(c[1] for c in calls) == ["model_index.json", vae]
              and all(c[0] == "x/y" and c[2] == "abc123" and c[3] is True for c in calls), str(calls))
        check("image pod: ...and the local copy is whole again, even where a damaged file had the right size",
              got == str(local / "x--y") and all((local / "x--y" / rel).read_bytes() == d for rel, d in good.items()),
              str(got))
        (snap / "unet/config.json").write_bytes(b"")
        redownload["unet/config.json"] = b"not json"
        calls.clear()
        got = quiet(pss._stage, "x/y", pss._PIPE_FILES)
        check("image pod: a file still damaged after downloading again: load the normal way, and the log says why",
              got is None and "still damaged" in out.getvalue() and calls == [("x/y", "unet/config.json", "abc123", True)],
              str(got))
    finally:
        if saved[0] is None:
            sys.modules.pop("huggingface_hub", None)
        else:
            sys.modules["huggingface_hub"] = saved[0]
        pss.LOCAL_DIR, pss.STAGE, pss._HEADROOM = saved[1], saved[2], saved[3]
        shutil.rmtree(root, ignore_errors=True)


def test_image_errors():
    """A failed picture says why. The pod's own reason reaches whoever runs LANTERN;
    testers get plain words, never its internals or address. The pod's image server
    logs the failure, retries once when the shared GPU is out of memory, and reports
    its versions, free GPU memory and last error in /health."""
    import asyncio as _aio
    import time as _t
    import httpx as _httpx
    import app.main as main
    from app import auth, images as img
    from fastapi.testclient import TestClient

    saved = {k: os.environ.get(k) for k in ("RP_IMG_URL", "LANTERN_ACCOUNTS")}
    real_client = _httpx.AsyncClient

    def answer(status, **kw):
        def handler(request):
            return _httpx.Response(status, **kw)
        _httpx.AsyncClient = lambda *a, **k: real_client(transport=_httpx.MockTransport(handler))

    reason = "image generation failed: OutOfMemoryError: CUDA out of memory"
    os.environ["RP_IMG_URL"] = "http://pod.test:5006"
    try:
        for status, kw, want in ((500, {"json": {"detail": reason}}, reason),
                                 (503, {"text": "Service Unavailable"}, "Service Unavailable"),
                                 (422, {"json": {"detail": [{"msg": "bad width"}]}}, '[{"msg": "bad width"}]')):
            answer(status, **kw)
            got = None
            try:
                _aio.run(img.generate("a lantern on a table"))
            except img.ServiceError as e:
                got = e
            check(f"image errors: a pod HTTP {status} keeps the pod's own reason",
                  got is not None and got.status == status and got.detail == want and "pod.test" not in str(got),
                  repr(got))
        answer(500, json={"detail": reason})
        os.environ["LANTERN_ACCOUNTS"] = ""          # single-user: whoever runs LANTERN
        c = TestClient(main.app)
        main._IMG_LAST.clear()
        r = c.post("/api/images/create", json={"prompt": "a lantern on a table"})
        d = r.json().get("detail", "")
        check("image errors: whoever runs LANTERN sees why the image server failed",
              r.status_code == 502 and d.startswith("The image service ran into a problem: ")
              and "CUDA out of memory" in d and "pod.test" not in d, d)
        os.environ["LANTERN_ACCOUNTS"] = "1"
        uid = storage.new_id()
        name = "painter" + uid[:6]
        salt, ph = auth.hash_password("pw-painter")
        storage.account_save("users", uid, {"id": uid, "username": name, "salt": salt, "password_hash": ph,
                                            "role": "user", "content_allowed": True, "suspended": False,
                                            "created": _t.time()})
        tc = TestClient(main.app)
        tc.post("/api/login", json={"username": name, "password": "pw-painter"})
        main._IMG_LAST.clear()
        r = tc.post("/api/images/create", json={"prompt": "a lantern on a table"})
        d = r.json().get("detail", "")
        check("image errors: a tester gets plain words (no reason, no address)",
              r.status_code == 502 and "isn't answering right now" in d and "CUDA" not in d and "pod.test" not in d, d)
    finally:
        _httpx.AsyncClient = real_client
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    _image_pod_checks()


def _voice_pod_checks():
    """The pod's POST /transcribe, with stand-ins for torch and Chatterbox."""
    import importlib.util
    import types
    from fastapi.testclient import TestClient
    stubs = {"torch": types.ModuleType("torch"), "chatterbox": types.ModuleType("chatterbox"),
             "chatterbox.tts": types.ModuleType("chatterbox.tts"), "soundfile": types.ModuleType("soundfile")}
    stubs["torch"].cuda = types.SimpleNamespace(is_available=lambda: False)
    stubs["torch"].float16, stubs["torch"].float32 = "f16", "f32"
    stubs["chatterbox.tts"].ChatterboxTTS = object
    saved_mods = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("pod_tts_server", ROOT / "scripts" / "pod_tts_server.py")
        pts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pts)
    finally:
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    seen = {}

    def fake_whisper(inp, generate_kwargs=None):
        seen.update(rate=inp["sampling_rate"], n=len(inp["raw"]), kw=generate_kwargs, dtype=str(inp["raw"].dtype))
        return {"text": seen.get("reply", "  Hello   there. ")}
    pts._get_stt = lambda: fake_whisper
    pod = TestClient(pts.app)
    r = pod.post("/transcribe?language=en", content=_wav16())
    check("call pod: a 16 kHz clip reaches Whisper as it is, with the language",
          r.status_code == 200 and r.json() == {"text": "Hello there."} and seen.get("n") == 16000
          and seen.get("kw") == {"task": "transcribe", "language": "en"} and seen.get("dtype") == "float32", r.text)
    pod.post("/transcribe", content=_wav16(rate=48000, channels=2))
    check("call pod: a 48 kHz stereo clip is mixed and resampled to 16 kHz", seen.get("rate") == 16000 and seen.get("n") == 16000)
    check("call pod: silence is nothing (Whisper would make words up)",
          pod.post("/transcribe", content=_wav16(amp=0.0)).json() == {"text": ""})
    seen["reply"] = "Thanks for watching!"
    check("call pod: subtitle phrases Whisper invents are dropped", pod.post("/transcribe", content=_wav16()).json() == {"text": ""})
    seen.pop("reply")
    check("call pod: not a WAV → 400", pod.post("/transcribe", content=b"not a wav").status_code == 400)
    check("call pod: over a minute → 400", pod.post("/transcribe", content=_wav16(seconds=61, amp=0.01)).status_code == 400)
    pod.post("/transcribe?language=../x", content=_wav16())
    check("call pod: a bad language code is ignored", seen.get("kw") == {"task": "transcribe"})
    h = pod.get("/health").json()
    check("call pod: health says it can hear", h.get("stt") == "openai/whisper-large-v3-turbo" and "stt_loaded" in h)
    pts.STT_ON = False
    check("call pod: LANTERN_STT=0 turns it off", pod.post("/transcribe", content=_wav16()).status_code == 404
          and pod.get("/health").json().get("stt") == "")



def test_voice_calls():
    """Voice calls: the pod hears (Whisper on the voice server; checked here with stand-ins
    for the GPU libraries); /api/stt checks each clip and forwards it, never keeping it; a
    turn said on a call is answered short and out loud, and marked as said on a call; a pod
    that's down or too old says how to fix it to whoever runs LANTERN, plain words to others."""
    import importlib.util
    import types
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, storage

    # --- the pod: POST /transcribe on the voice server (needs numpy, as the pod has; CI installs it) ---
    if importlib.util.find_spec("numpy") is None:
        print("[SKIP] call pod: numpy isn't installed here (the pod has it)")
    else:
        _voice_pod_checks()

    # --- LANTERN: /api/stt, /api/call/ready, call turns (single-user mode: you run it) ---
    acc0 = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = ""
    c = TestClient(main.app)
    os.environ.pop("RP_TTS_URL", None); os.environ.pop("RP_STT_URL", None)
    check("call: off when no voice server is set", c.get("/api/tts/status").json().get("calls") is False
          and c.post("/api/stt", content=_wav16()).status_code == 503
          and c.get("/api/call/ready").json().get("ok") is False)
    pod_url = main.OLLAMA_URL                       # the stand-in serves the voice routes too
    os.environ["RP_TTS_URL"] = pod_url
    _fake_ctl.pop("pod_health", None); _fake_ctl.pop("stt_status", None); _fake_ctl["stt_seen"] = []

    def stt(body, path="/api/stt", client=None):
        main._STT_LAST.clear()
        return (client or c).post(path, content=body, headers={"Content-Type": "audio/wav"})
    try:
        check("call: on when the voice server is set", c.get("/api/tts/status").json() == {"enabled": True, "calls": True})
        rd = c.get("/api/call/ready").json()
        check("call: ready when the voice server can hear", rd == {"ok": True, "warming": False}, str(rd))
        r = stt(_wav16(1.2), "/api/stt?lang=EN")
        sent = (_fake_ctl.get("stt_seen") or [{}])[-1]
        check("call: a clip is transcribed on the pod", r.status_code == 200 and r.json() == {"text": "Hello from the call"}, r.text)
        check("call: ...the clip is passed on untouched, with the language", sent.get("body") == _wav16(1.2)
              and sent.get("params") == {"language": "en"}, str(sent.get("params")))
        stt(_wav16(), "/api/stt?lang=../../etc")
        check("call: ...a junk language isn't passed on", (_fake_ctl["stt_seen"][-1]).get("params") == {})
        check("call: not a WAV → 400", stt(b"RIFF....nope").status_code == 400)
        check("call: 8-bit audio → 400 (16-bit PCM only)", stt(_wav16()[:34] + b"\x08\x00" + _wav16()[36:]).status_code == 400)
        check("call: over a minute → 400", stt(_wav16(61, rate=8000, amp=0.01)).status_code == 400)
        check("call: a huge upload → 413", stt(b"\x00" * (main.STT_MAX_BYTES + 10)).status_code == 413)
        main._STT_LAST.clear()
        first = c.post("/api/stt", content=_wav16(), headers={"Content-Type": "audio/wav"}).status_code
        second = c.post("/api/stt", content=_wav16(), headers={"Content-Type": "audio/wav"}).status_code
        check("call: clips come at most about one a second per account", first == 200 and second == 429, f"{first} {second}")
        _fake_ctl["stt_status"] = 404
        r = stt(_wav16())
        check("call: an older voice server says how to update it (you run this LANTERN)",
              r.status_code == 502 and "restart tts" in r.json().get("detail", ""), r.text)
        _fake_ctl.pop("stt_status")
        _fake_ctl["pod_health"] = {"status": "ok", "model": "chatterbox"}
        rd = c.get("/api/call/ready").json()
        check("call: ready-check spots an older voice server", rd.get("ok") is False and "restart tts" in rd.get("why", ""), str(rd))
        _fake_ctl["pod_health"] = None
        rd = c.get("/api/call/ready").json()
        check("call: ready-check spots a voice server that's down", rd.get("ok") is False
              and "pod_watchdog.sh status" in rd.get("why", ""), str(rd))
        _fake_ctl.pop("pod_health")

        # a turn said on a call
        ch = c.post("/api/characters?paint=0", json={"name": "Wren Call", "description": "Keeps the lighthouse."}).json()
        st = c.post("/api/stories", json={"title": "Calls", "character_id": ch["id"], "character_name": ch["name"],
                                          "model": "mistral-nemo:12b",
                                          "messages": [{"role": "assistant", "content": "Hello."}]}).json()

        def turn(**extra):
            body = {"story_id": st["id"], "action": "send", "user_message": "Are you there?"}
            body.update(extra)
            c.post("/api/chat", json=body)
            sysmsgs = " ".join(m.get("content", "") for m in _last_payload.get("messages", []) if m.get("role") == "system")
            return sysmsgs, (_last_payload.get("options") or {}), storage.get_story(st["id"])["messages"][-2:]
        sysmsgs, opts, last2 = turn(voice=True)
        check("call: the model is told it's a live voice call, to answer out loud", "LIVE VOICE CALL" in sysmsgs
              and "no *actions*" in sysmsgs)
        check("call: ...and to keep it short", 0 < int(opts.get("num_predict") or 0) <= main.VOICE_MAX_TOKENS, str(opts))
        check("call: both lines are marked as said on a call",
              last2[0].get("voice") is True and last2[1].get("voice") is True and last2[1]["role"] == "assistant")
        sysmsgs, opts, last2 = turn()
        check("call: a typed line isn't treated as a call", "LIVE VOICE CALL" not in sysmsgs
              and not last2[0].get("voice") and not last2[1].get("voice"))
        sysmsgs, opts, last2 = turn(voice=True, ooc=True)
        check("call: out of character wins over the call flag", "LIVE VOICE CALL" not in sysmsgs
              and last2[0].get("ooc") and not last2[0].get("voice"))
        kp = c.post(f"/api/stories/{st['id']}/keep", json={"action": "send", "text": "Yes, I'm", "voice": True,
                                                          "user_message": "Hello?"}).json()
        tail = (kp.get("messages") or [])[-2:]
        check("call: hanging up mid-reply keeps what was said, marked as a call",
              len(tail) == 2 and tail[0].get("voice") and tail[1].get("voice") and tail[1].get("content") == "Yes, I'm")

        # testers on a hosted site: plain words when the voice server is down
        os.environ["RP_TTS_URL"] = "http://127.0.0.1:9"
        saved_acc = os.environ.get("LANTERN_ACCOUNTS")
        os.environ["LANTERN_ACCOUNTS"] = "1"
        try:
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-caller")
            storage.account_save("users", uid, {"id": uid, "username": "caller", "salt": salt, "password_hash": ph,
                                                "role": "user", "content_allowed": True, "suspended": False,
                                                "created": _t.time()})
            tc = TestClient(main.app)
            tc.post("/api/login", json={"username": "caller", "password": "pw-caller"})
            r = stt(_wav16(), client=tc)
            d = r.json().get("detail", "")
            check("call: a tester hears plain words when the voice server is down (no address)",
                  r.status_code == 502 and "isn't answering right now" in d and "127.0.0.1" not in d, d)
            rd = tc.get("/api/call/ready").json()
            check("call: ...the ready-check too", rd.get("ok") is False and "pod" not in rd.get("why", "")
                  and "unavailable" in rd.get("why", ""), str(rd))
            r = tc.post("/api/tts", json={"text": "hi"})
            d = r.json().get("detail", "")
            check("call: ...and read-aloud too", r.status_code == 502 and "127.0.0.1" not in d and "isn't answering" in d, d)
        finally:
            if saved_acc is None:
                os.environ.pop("LANTERN_ACCOUNTS", None)
            else:
                os.environ["LANTERN_ACCOUNTS"] = saved_acc
    finally:
        os.environ.pop("RP_TTS_URL", None)
        _fake_ctl.pop("pod_health", None); _fake_ctl.pop("stt_status", None)
        if acc0 is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = acc0


def test_support_page():
    """The Support page holds nothing personal: it links wherever LANTERN_SUPPORT_URL points
    (Patreon, Ko-fi, SubscribeStar…) and, unset, says donations are paused while the app hides
    its Support buttons."""
    import app.main as main
    from fastapi.testclient import TestClient
    saved = {k: os.environ.get(k) for k in ("LANTERN_SUPPORT_URL", "LANTERN_SUPPORT_LABEL", "LANTERN_ACCOUNTS")}
    try:
        os.environ["LANTERN_ACCOUNTS"] = ""
        os.environ.pop("LANTERN_SUPPORT_LABEL", None)
        c = TestClient(main.app)
        os.environ["LANTERN_SUPPORT_URL"] = ""
        r = c.get("/donate")
        check("support: unset, the page says donations are paused",
              r.status_code == 200 and "Donations are paused" in r.text and 'class="support-btn"' not in r.text)
        check("support: no PayPal link, picture or {{placeholder}} on the page",
              "paypal" not in r.text.lower() and "<img" not in r.text and "{{" not in r.text)
        check("support: the old PayPal QR image is gone", c.get("/static/paypal-qr.png").status_code == 404)
        check("support: unset, /api/me says so (the app hides its Support buttons)",
              c.get("/api/me").json().get("support") is False)
        os.environ["LANTERN_SUPPORT_URL"] = "https://www.patreon.com/lantern"
        r = c.get("/donate")
        check("support: set, one button to that page, named after the site",
              r.text.count('class="support-btn"') == 1 and 'href="https://www.patreon.com/lantern"' in r.text and "Support LANTERN on Patreon" in r.text
              and "Donations are paused" not in r.text and "{{" not in r.text)
        check("support: set, /api/me says so", c.get("/api/me").json().get("support") is True)
        for url, name in (("https://ko-fi.com/lantern", "Ko-fi"), ("https://subscribestar.adult/lantern", "SubscribeStar"),
                          ("https://tips.example.org/lantern", "tips.example.org")):
            os.environ["LANTERN_SUPPORT_URL"] = url
            check(f"support: {url} is called {name}", f"Support LANTERN on {name} " in c.get("/donate").text)
        os.environ["LANTERN_SUPPORT_LABEL"] = "our tip jar"
        check("support: the name can be set by hand", "Support LANTERN on our tip jar " in c.get("/donate").text)
        os.environ.pop("LANTERN_SUPPORT_LABEL", None)
        os.environ["LANTERN_SUPPORT_URL"] = 'https://example.org/a"onmouseover="alert(1)'
        r = c.get("/donate")
        check("support: the address is escaped on the page",
              'onmouseover="alert' not in r.text and "&quot;onmouseover=&quot;" in r.text)
        for bad in ("javascript:alert(1)", "example.org/no-scheme", "ftp://example.org/x", "https:///nohost",
                    "https://example.org/a b"):
            os.environ["LANTERN_SUPPORT_URL"] = bad
            check(f"support: not a web address ({bad}), so treated as unset",
                  "Donations are paused" in c.get("/donate").text and c.get("/api/me").json().get("support") is False)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_open_signups():
    """Open signups: the admin can let anyone make an account without an invite (a public
    test), with a cap that closes them by itself and a per-address limit; invites keep working."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, storage
    saved = {k: os.environ.get(k) for k in ("LANTERN_ACCOUNTS", "LANTERN_SIGNUPS_PER_IP")}
    try:
        os.environ["LANTERN_ACCOUNTS"] = "1"
        os.environ.pop("LANTERN_SIGNUPS_PER_IP", None)
        main._SIGNUP_IPS.clear()
        auth.set_signup_open(False)
        uid = storage.new_id()
        salt, ph = auth.hash_password("pw-opsadmin")
        storage.account_save("users", uid, {"id": uid, "username": "opsadmin", "salt": salt, "password_hash": ph,
                                            "role": "admin", "content_allowed": True, "suspended": False,
                                            "created": _t.time()})
        admin = TestClient(main.app)
        admin.post("/api/login", json={"username": "opsadmin", "password": "pw-opsadmin"})

        def join(name, invite="", ip="203.0.113.7"):
            c = TestClient(main.app)
            r = c.post("/api/signup", headers={"X-Forwarded-For": ip},
                       json={"username": name, "password": "longenough1", "invite": invite,
                             "age_confirm": True, "agree_terms": True})
            return c, r

        _, r = join("opsnoinv1")
        check("open signups: closed by default, so no invite means no account",
              r.status_code == 400 and "invite code is required" in r.json().get("detail", ""), r.text[:120])
        check("open signups: /api/me says they're closed",
              TestClient(main.app).get("/api/me").json().get("signup_open") is False)
        member, r = join("opsmember", invite=admin.post("/api/invites").json()["invite"]["code"])
        check("open signups: an invite works while they're closed", r.status_code == 200, r.text[:120])
        check("open signups: only the admin can open them",
              member.post("/api/admin/signup", json={"open": True}).status_code == 403
              and TestClient(main.app).post("/api/admin/signup", json={"open": True}).status_code in (401, 403))
        st = admin.post("/api/admin/signup", json={"open": True, "cap": 3}).json()
        check("open signups: the admin opens them with a cap",
              st.get("open") is True and st.get("cap") == 3 and st.get("joined") == 0, str(st))
        check("open signups: /api/me tells the sign-up screen",
              TestClient(main.app).get("/api/me").json().get("signup_open") is True)
        _, r = join("opsopen1")
        u = auth.find_user_by_username("opsopen1") or {}
        check("open signups: no invite needed now", r.status_code == 200, r.text[:120])
        check("open signups: the account is marked as an open signup, explicit stays off",
              u.get("joined_via") == "open" and u.get("content_allowed") is False)
        _, r = join("opsbadinv", invite="not-a-real-code1")
        check("open signups: a made-up invite doesn't matter while they're open", r.status_code == 200, r.text[:120])
        _, r = join("opsopen3", ip="203.0.113.8")
        st = admin.get("/api/admin/signup").json()
        check("open signups: they close by themselves at the cap",
              r.status_code == 200 and st.get("open") is False and st.get("closed_reason") == "cap"
              and st.get("joined") == 3, str(st))
        _, r = join("opsopen4", ip="203.0.113.9")
        check("open signups: after the cap, no invite means no account again", r.status_code == 400)
        _, r = join("opsinv2", invite=admin.post("/api/invites").json()["invite"]["code"], ip="203.0.113.9")
        check("open signups: invites keep working after the cap", r.status_code == 200, r.text[:120])

        main._SIGNUP_IPS.clear()
        os.environ["LANTERN_SIGNUPS_PER_IP"] = "2"
        st = admin.post("/api/admin/signup", json={"open": True, "cap": 0}).json()
        check("open signups: reopening counts from zero", st.get("open") is True and st.get("joined") == 0, str(st))
        codes = [join(f"opsip{i}", ip="198.51.100.4")[1].status_code for i in range(3)]
        check("open signups: one address can't make endless accounts", codes == [200, 200, 429], str(codes))
        _, r = join("opsip9", invite="bogus-invite-code", ip="198.51.100.4")
        check("open signups: ...not even with a made-up invite", r.status_code == 429, r.text[:120])
        _, r = join("opsip8", invite=admin.post("/api/invites").json()["invite"]["code"], ip="198.51.100.4")
        check("open signups: ...but a real invite still gets in", r.status_code == 200, r.text[:120])
        _, r = join("opsip7", ip="198.51.100.5")
        check("open signups: another address is fine", r.status_code == 200, r.text[:120])
        os.environ["LANTERN_SIGNUPS_PER_IP"] = "lots"
        _, r = join("opsip6", ip="198.51.100.11")
        check("open signups: a nonsense per-address setting falls back to the default", r.status_code == 200, r.text[:120])
        st = admin.post("/api/admin/signup", json={"open": True, "cap": 2}).json()
        check("open signups: a cap the count has already passed closes them at once",
              st.get("open") is False and st.get("closed_reason") == "cap" and st.get("joined") == 4, str(st))
        st = admin.post("/api/admin/signup", json={"open": False, "cap": 0}).json()
        check("open signups: the admin can close them", st.get("open") is False and st.get("closed_reason") == "admin")
        _, r = join("opsafter", ip="198.51.100.6")
        check("open signups: closed again, an invite is needed", r.status_code == 400)
    finally:
        auth.set_signup_open(False)
        main._SIGNUP_IPS.clear()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_card_stats():
    """Community stats and ranking: stars (public favorites), downloads, plays and messages
    on each card, counted day by day so this week ranks apart from all time; tags from the
    character and world; a top-creators list. The card's own author never counts."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, cardstats, storage
    saved = os.environ.get("LANTERN_ACCOUNTS")
    try:
        os.environ["LANTERN_ACCOUNTS"] = "1"
        main.OLLAMA_URL = "http://127.0.0.1:11577"          # the stand-in model from test_integration
        clients = {}
        for name in ("csauthor", "csplayer", "csfan"):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + name)
            storage.account_save("users", uid, {"id": uid, "username": name, "salt": salt, "password_hash": ph,
                                                "role": "user", "content_allowed": True, "suspended": False,
                                                "created": _t.time()})
            c = TestClient(main.app)
            c.post("/api/login", json={"username": name, "password": "pw-" + name})
            clients[name] = (c, uid)
        author, a_uid = clients["csauthor"]
        player, p_uid = clients["csplayer"]
        fan, _ = clients["csfan"]

        world = author.post("/api/lorebooks", json={"name": "Ashen Vale", "setting": "A drowned gothic city.",
                                                    "tags": ["Gothic", "#Mystery", "mystery", "x" * 40]}).json()
        check("stats: world tags are cleaned (lowercase, no #, no repeats, no long ones)",
              world.get("tags") == ["gothic", "mystery"], str(world.get("tags")))
        ch = author.post("/api/characters?paint=0", json={"name": "Vesper", "description": "A tired vampire.",
                                                          "tags": ["vampire", "slow burn"],
                                                          "lorebook_id": world["id"], "world": "Ashen Vale"}).json()
        r = author.post("/api/share", json={"character_id": ch["id"], "title": "Vesper of the Vale", "confirm": True})
        cid = r.json().get("id")
        card = next((c for c in author.get("/api/share").json() if c["id"] == cid), {})
        check("stats: a new card starts at zero everywhere",
              all(card.get(f) == 0 for f in ("stars", "clones", "plays", "messages")) and card.get("score_all") == 0,
              json.dumps({k: card.get(k) for k in ("stars", "clones", "plays", "messages")}))
        check("stats: the card is tagged from its character and its world",
              card.get("tags") == ["vampire", "slow burn", "gothic", "mystery"], str(card.get("tags")))
        r2 = author.post("/api/share", json={"character_id": ch["id"], "title": "Vesper (tagged)", "confirm": True,
                                             "tags": ["Romance", "vampire"]})
        cid2 = r2.json().get("id")
        c2 = next((c for c in author.get("/api/share").json() if c["id"] == cid2), {})
        check("stats: tags chosen at publish win", c2.get("tags") == ["romance", "vampire"], str(c2.get("tags")))

        got = player.post(f"/api/share/{cid}/clone").json()
        mine = next((c for c in player.get("/api/characters").json() if c["id"] == got.get("character_id")), {})
        check("stats: a download marks the copy with the card it came from", mine.get("from_card") == cid)
        author.post(f"/api/share/{cid}/clone")
        st = cardstats.get(cid)
        check("stats: downloads count, but not the author's own", st.get("clones") == 1, str(st.get("clones")))

        def start(client, char):
            return client.post("/api/stories", json={"title": "Night", "character_id": char["id"],
                                                     "character_name": char["name"], "model": "mistral-nemo:12b",
                                                     "messages": [{"role": "assistant", "content": "Evening."}]}).json()
        story = start(player, mine)
        start(player, mine)
        check("stats: a story started from a download is a play, once per player per day",
              cardstats.get(cid).get("plays") == 1 and len(cardstats.get(cid).get("players") or {}) == 1)
        r = player.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "Hello there."})
        _ = r.text
        check("stats: a message sent in that story counts for the card", cardstats.get(cid).get("messages") == 1,
              str(cardstats.get(cid).get("messages")))
        own = start(author, ch)
        _ = author.post("/api/chat", json={"story_id": own["id"], "action": "send", "user_message": "Testing."}).text
        check("stats: the author playing their own character doesn't count",
              cardstats.get(cid).get("plays") == 1 and cardstats.get(cid).get("messages") == 1)

        fan.post("/api/favorites", json={"kind": "card", "ref_id": cid})
        card = next((c for c in fan.get("/api/share").json() if c["id"] == cid), {})
        check("stats: a favorite is a public star, counted this week too",
              card.get("stars") == 1 and card.get("favorites") == 1 and card.get("week", {}).get("stars") == 1)
        fan.delete(f"/api/favorites/card/{cid}")
        check("stats: taking a star back takes it off the week too",
              cardstats.get(cid).get("stars") == 0 and cardstats.week(cardstats.get(cid))["stars"] == 0)
        fan.post("/api/favorites", json={"kind": "card", "ref_id": cid})
        card = next((c for c in fan.get("/api/share").json() if c["id"] == cid), {})
        check("stats: scores weigh stars, downloads, plays and messages",
              card.get("score_all") == 7.04 and card.get("score_week") == 7.04,
              f"{card.get('score_all')} {card.get('score_week')}")

        doc = cardstats.get(cid)
        old = _t.strftime("%Y-%m-%d", _t.gmtime(_t.time() - 10 * 86400))
        doc["days"][old] = {"stars": 4}
        doc["stars"] = int(doc["stars"]) + 4
        storage.shared_save("card_stats", cid, doc)
        card = next((c for c in fan.get("/api/share").json() if c["id"] == cid), {})
        check("stats: this week ranks only the last 7 days; all time counts everything",
              card.get("week", {}).get("stars") == 1 and card.get("stars") == 5
              and card.get("score_all") > card.get("score_week"), json.dumps(card.get("week")))

        storage.shared_save("cards", "cslegacy", {"id": "cslegacy", "title": "Old card", "author": "csauthor",
                                                  "author_uid": a_uid, "clones": 5, "favorites": 2, "hidden": False,
                                                  "payload": {"character": {"name": "Old One", "tags": ["classic"]}},
                                                  "created": _t.time() - 99999})
        legacy = next((c for c in fan.get("/api/share").json() if c["id"] == "cslegacy"), {})
        check("stats: a card from before stats keeps its old downloads and stars",
              legacy.get("clones") == 5 and legacy.get("stars") == 2 and legacy.get("tags") == ["classic"])
        order = [c["id"] for c in fan.get("/api/share").json()]
        check("stats: the list comes ranked, best of all time first",
              order.index(cid) < order.index(cid2), str(order[:4]))

        tops = fan.get("/api/share/creators?period=all").json()
        row = next((r for r in tops.get("creators", []) if r["username"] == "csauthor"), {})
        check("stats: top creators add up their cards (all time)",
              row.get("stars") == 7 and row.get("clones") == 6 and row.get("plays") == 1 and row.get("rank") == 1,
              json.dumps(row))
        wk = fan.get("/api/share/creators").json()
        row = next((r for r in wk.get("creators", []) if r["username"] == "csauthor"), {})
        check("stats: ...and this week by default", wk.get("period") == "week" and row.get("stars") == 1, json.dumps(row))
        u = auth.get_user(a_uid)
        u["profile_hidden"] = True
        storage.account_save("users", a_uid, u)
        check("stats: a private profile stays off the creators list",
              not any(r["username"] == "csauthor" for r in fan.get("/api/share/creators?period=all").json()["creators"]))
        u["profile_hidden"] = False
        storage.account_save("users", a_uid, u)

        author.delete(f"/api/share/{cid}")
        check("stats: unpublishing a card removes its stats", storage.shared_get("card_stats", cid) is None)
        for k in (cid2, "cslegacy"):
            storage.shared_delete("cards", k)
            storage.shared_delete("card_stats", k)
    finally:
        if saved is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved

def test_profiles_subscribe():
    """Following is subscribing: followers hear about a creator's new cards (no pile-ups,
    blocks and the 18+ gate respected); the Community can show only people you follow;
    profiles show messages sent and what someone's cards earned, and never show a viewer
    18+ cards they couldn't see on the Community page."""
    import time as _t
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, cardstats, social, storage
    saved = os.environ.get("LANTERN_ACCOUNTS")
    try:
        os.environ["LANTERN_ACCOUNTS"] = "1"
        main.OLLAMA_URL = "http://127.0.0.1:11577"          # the stand-in model from test_integration
        cl, ids = {}, {}
        for name, ok18 in (("pscreator", True), ("psfan", False), ("psfan2", True), ("psblock", True), ("psother", True)):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + name)
            storage.account_save("users", uid, {"id": uid, "username": name, "salt": salt, "password_hash": ph,
                                                "role": "user", "content_allowed": ok18, "suspended": False,
                                                "created": _t.time()})
            c = TestClient(main.app)
            c.post("/api/login", json={"username": name, "password": "pw-" + name})
            cl[name], ids[name] = c, uid
        creator = cl["pscreator"]
        for f in ("psfan", "psfan2", "psblock"):
            cl[f].post("/api/users/pscreator/follow")
        cl["psblock"].post("/api/users/pscreator/block")

        def news(name, unread_only=False):
            return [n for n in social.notifications(ids[name])
                    if n.get("kind") == "new_card" and (not unread_only or not n.get("read"))]

        def publish(title, nsfw=False):
            ch = creator.post("/api/characters?paint=0", json={"name": title, "description": "Someone new."}).json()
            return creator.post("/api/share", json={"character_id": ch["id"], "title": title, "nsfw": nsfw,
                                                    "confirm": True}).json()["id"]
        a = publish("Ashen Bride")
        n1, n2 = news("psfan"), news("psfan2")
        check("subscribe: followers hear about a new card",
              len(n1) == 1 and len(n2) == 1 and n1[0]["ref"] == a and n1[0]["actor"] == "pscreator"
              and "Ashen Bride" in n1[0]["text"], json.dumps(n1))
        check("subscribe: someone who blocked the creator hears nothing", not news("psblock"))
        check("subscribe: nobody else does either", not news("psother"))
        publish("Second Card")
        check("subscribe: no pile-up while one is still unread", len(news("psfan")) == 1 and len(news("psfan2")) == 1)
        cl["psfan"].post("/api/notifications/read")
        c3 = publish("Third Card")
        check("subscribe: once read, the next card notifies again",
              len(news("psfan", True)) == 1 and news("psfan", True)[0]["ref"] == c3 and len(news("psfan2")) == 1)
        cl["psfan"].post("/api/notifications/read")
        cl["psfan2"].post("/api/notifications/read")
        d = publish("After Dark", nsfw=True)
        check("subscribe: an 18+ card only reaches followers who may see it",
              not news("psfan", True) and [n["ref"] for n in news("psfan2", True)] == [d])

        other = cl["psother"].post("/api/characters?paint=0", json={"name": "Outsider", "description": "Elsewhere."}).json()
        cl["psother"].post("/api/share", json={"character_id": other["id"], "title": "Outsider", "confirm": True})
        mine = {c["title"]: c.get("followed") for c in cl["psfan"].get("/api/share").json()}
        check("subscribe: cards from people you follow are marked for the Following filter",
              mine.get("Ashen Bride") is True and mine.get("Outsider") is False, json.dumps(mine))

        titles = lambda prof: [x["title"] for x in prof.get("published", [])]
        check("profiles: an 18+ card stays off the profile for a viewer not approved for 18+",
              "After Dark" not in titles(cl["psfan"].get("/api/users/pscreator").json())
              and "Ashen Bride" in titles(cl["psfan"].get("/api/users/pscreator").json()))
        check("profiles: ...but shows for an approved viewer, and on your own profile",
              "After Dark" in titles(cl["psfan2"].get("/api/users/pscreator").json())
              and "After Dark" in titles(creator.get("/api/profile").json()))

        talker = cl["psother"]                               # nobody has looked at their profile yet
        ch = talker.post("/api/characters?paint=0", json={"name": "Talker", "description": "Chatty."}).json()
        story = talker.post("/api/stories", json={"title": "Old talk", "character_id": ch["id"], "character_name": "Talker",
                                                   "model": "mistral-nemo:12b", "messages": [
                                                       {"role": "assistant", "content": "Hi."},
                                                       {"role": "user", "content": "Hello."},
                                                       {"role": "assistant", "content": "How are you?"},
                                                       {"role": "user", "content": "Fine."}]}).json()
        prof = cl["psfan"].get("/api/users/psother").json()
        check("profiles: messages sent count the history from before", prof["counts"].get("messages") == 2,
              str(prof["counts"]))
        _ = talker.post("/api/chat", json={"story_id": story["id"], "action": "send", "user_message": "One more."}).text
        prof = cl["psfan"].get("/api/users/psother").json()
        check("profiles: ...and every message after", prof["counts"].get("messages") == 3, str(prof["counts"]))

        cl["psfan2"].post("/api/favorites", json={"kind": "card", "ref_id": a})
        cl["psfan"].post(f"/api/share/{a}/clone")
        earned = cl["psfan"].get("/api/users/pscreator").json().get("earned", {})
        check("profiles: what their cards earned (stars, downloads)",
              earned.get("stars") == 1 and earned.get("clones") == 1, json.dumps(earned))

        cards = [c["id"] for c in storage.shared_list("cards") if c.get("author_uid") == ids["pscreator"]]
        social.purge_user(ids["pscreator"], "pscreator")
        check("profiles: deleting an account clears its stats and its cards' stats",
              storage.account_get("user_stats", ids["pscreator"]) is None
              and not any(storage.shared_get("card_stats", c) for c in cards))
        for c in storage.shared_list("cards"):
            if c.get("author_uid") == ids["psother"]:
                storage.shared_delete("cards", c["id"])
    finally:
        if saved is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved

def test_world_and_rule_cards():
    """World cards share a world with its places and items; downloading never overwrites
    a world of yours that shares the name. Rule cards: a built-in deck plus your own,
    played into a story (the model is told, and nudged to show it arriving), lifted,
    shared and downloaded like any card, with plays and messages counted back."""
    import io as _io
    import time as _t
    import zipfile as _zip
    import app.main as main
    from fastapi.testclient import TestClient
    from app import auth, cardstats, context, rulecards, safety, storage
    saved = os.environ.get("LANTERN_ACCOUNTS")
    try:
        os.environ["LANTERN_ACCOUNTS"] = "1"
        main.OLLAMA_URL = "http://127.0.0.1:11577"          # the stand-in model from test_integration
        cl, ids = {}, {}
        for name in ("wrmaker", "wrfan"):
            uid = storage.new_id()
            salt, ph = auth.hash_password("pw-" + name)
            storage.account_save("users", uid, {"id": uid, "username": name, "salt": salt, "password_hash": ph,
                                                "role": "user", "content_allowed": True, "suspended": False,
                                                "created": _t.time()})
            c = TestClient(main.app)
            c.post("/api/login", json={"username": name, "password": "pw-" + name})
            cl[name], ids[name] = c, uid
        maker, fan = cl["wrmaker"], cl["wrfan"]
        cl["wrfan"].post("/api/users/wrmaker/follow")

        # ---- world cards -------------------------------------------------------------
        w = maker.post("/api/lorebooks", json={"name": "Ashfall", "setting": "A city under a grey sky of falling ash.",
                                               "rules": "Water is rationed.", "tags": ["ash", "Survival"],
                                               "entries": [{"keys": ["ash"], "content": "The ash never stops."}]}).json()
        maker.post("/api/items", json={"name": "Breath Mask", "world": "Ashfall", "description": "Filters the ash."})
        maker.post("/api/items", json={"name": "Pocket Watch", "world": "", "description": "Everywhere."})
        maker.post("/api/items", json={"name": "Moon Blade", "world": "Elsewhere", "description": "Another world."})
        maker.post("/api/locations", json={"name": "The Cistern", "world": "Ashfall", "description": "Last clean water."})
        r = maker.post("/api/share", json={"world_id": w["id"], "title": "Ashfall", "blurb": "Survive the ash.",
                                           "confirm": True})
        check("world cards: a world publishes as a world card", r.status_code == 200, r.text)
        wcid = r.json().get("id")
        row = next((c for c in fan.get("/api/share").json() if c["id"] == wcid), {})
        pv = row.get("preview") or {}
        check("world cards: it shows as a world, with its places and items counted",
              row.get("kind") == "world" and pv.get("name") == "Ashfall" and pv.get("places") == 1
              and pv.get("items") == 1 and pv.get("lore") == 1 and set(row.get("tags") or []) == {"ash", "survival"},
              json.dumps(row)[:400])
        note = [n for n in social_notes(ids["wrfan"]) if n.get("ref") == wcid]
        check("world cards: followers hear about it as a world",
              note and "shared a world: “Ashfall”" in note[0].get("text", ""), json.dumps(note))
        mine = fan.post("/api/lorebooks", json={"name": "Ashfall", "setting": "My own ashfall."}).json()
        got = fan.post(f"/api/share/{wcid}/clone").json()
        books = {b["name"]: b for b in fan.get("/api/lorebooks").json()}
        check("world cards: downloading never overwrites your own world of the same name",
              got.get("kind") == "world" and got.get("name") == "Ashfall (2)"
              and books["Ashfall"]["setting"] == "My own ashfall."
              and books["Ashfall (2)"]["setting"].startswith("A city under a grey sky"), json.dumps(got))
        fitems = [(i["name"], i.get("world")) for i in fan.get("/api/items").json()]
        flocs = [(p["name"], p.get("world")) for p in fan.get("/api/locations").json()]
        check("world cards: its items and places come along, inside the copy",
              ("Breath Mask", "Ashfall (2)") in fitems and ("The Cistern", "Ashfall (2)") in flocs
              and not any(n in ("Pocket Watch", "Moon Blade") for n, _ in fitems), f"{fitems} {flocs}")
        again = fan.post(f"/api/share/{wcid}/clone").json()
        check("world cards: downloading it again updates your copy (no doubles)",
              again.get("world_id") == got.get("world_id") and len(fan.get("/api/lorebooks").json()) == 2
              and sum(1 for n, _ in [(i["name"], 0) for i in fan.get("/api/items").json()] if n == "Breath Mask") == 1)
        ch = fan.post("/api/characters?paint=0", json={"name": "Ash Walker", "description": "Lives in the ash.",
                                                       "lorebook_id": got["world_id"], "world": "Ashfall (2)"}).json()
        st = fan.post("/api/stories", json={"title": "Ash run", "character_id": ch["id"], "character_name": "Ash Walker",
                                            "model": "mistral-nemo:12b", "messages": [{"role": "assistant", "content": "Hi."}]}).json()
        _ = fan.post("/api/chat", json={"story_id": st["id"], "action": "send", "user_message": "Mask on."}).text
        stw = cardstats.get(wcid)
        check("world cards: a story in the downloaded world counts a play and its messages",
              stw.get("plays") == 1 and stw.get("messages") == 1, json.dumps({k: stw.get(k) for k in cardstats.FIELDS}))
        bad = maker.post("/api/lorebooks", json={"name": "Grim", "setting": "A loli tavern."}).json()
        r = maker.post("/api/share", json={"world_id": bad["id"], "title": "Grim", "confirm": True})
        check("world cards: minor-sexualising wording can't be shared", r.status_code == 400 and "adults-only" in r.text, r.text)
        school = maker.post("/api/lorebooks", json={"name": "Academy", "setting": "Schoolgirls in uniform wander the halls."}).json()
        r = maker.post("/api/share", json={"world_id": school["id"], "title": "Academy", "nsfw": True, "confirm": True})
        check("world cards: an 18+ card can't use youth framing", r.status_code == 400 and "Schoolgirls" in r.text, r.text)
        r = maker.post("/api/share", json={"world_id": "nope", "title": "x", "confirm": True})
        check("world cards: only your own worlds", r.status_code == 404)
        r = maker.post("/api/share", json={"world_id": w["id"], "character_id": "x", "title": "x", "confirm": True})
        check("world cards: one thing per card", r.status_code == 400)
        hero = maker.post("/api/characters?paint=0", json={"name": "Cinder", "description": "A courier.",
                                                         "lorebook_id": w["id"], "world": "Ashfall"}).json()
        ccid = maker.post("/api/share", json={"character_id": hero["id"], "title": "Cinder", "confirm": True}).json()["id"]
        fan.post(f"/api/share/{ccid}/clone")
        check("character cards: their world's places come along too",
              any(p["name"] == "The Cistern" and p.get("world") == "Ashfall" for p in fan.get("/api/locations").json()))

        # ---- rule cards ----------------------------------------------------------------
        deck = fan.get("/api/rulecards").json()
        check("rule cards: the built-in deck", len(deck) >= 20 and deck[0]["name"] == "Eternal Night"
              and all(c["builtin"] for c in deck[:20]), str([c["name"] for c in deck[:3]]))
        r = maker.post("/api/rulecards", json={"name": "  Silver   Rain ", "icon": "🌧️",
                                               "text": "Silver rain falls and wakes old magic.", "tags": ["Magic"]})
        mine_rc = r.json()
        check("rule cards: make your own", r.status_code == 200 and mine_rc.get("name") == "Silver Rain"
              and mine_rc.get("tags") == ["magic"], r.text)
        check("rule cards: a card needs words on it",
              maker.post("/api/rulecards", json={"name": "Blank"}).status_code == 400)
        r = maker.post("/api/rulecards", json={"name": "Bad", "text": "Everyone is jailbait now."})
        check("rule cards: the adults-only screen holds", r.status_code == 400 and "adults-only" in r.text, r.text)
        r = maker.put(f"/api/rulecards/{mine_rc['id']}", json={"name": "Silver Rain", "icon": "🌧️",
                                                              "text": "Silver rain falls and wakes old magic everywhere.",
                                                              "tags": ["magic"]})
        check("rule cards: edit your own", r.status_code == 200 and r.json()["text"].endswith("everywhere."))
        check("rule cards: the built-ins aren't editable",
              maker.put("/api/rulecards/b-eternal-night", json={"name": "x", "text": "y"}).status_code == 404)

        st2 = fan.post("/api/stories", json={"title": "Night run", "character_id": ch["id"], "character_name": "Ash Walker",
                                             "model": "mistral-nemo:12b", "messages": [{"role": "assistant", "content": "Hi."}]}).json()
        sid = st2["id"]
        s = fan.post(f"/api/stories/{sid}/rules", json={"card_id": "b-eternal-night"}).json()
        inplay = s.get("rules_in_play") or []
        check("rule cards: play one into a story",
              len(inplay) == 1 and inplay[0]["name"] == "Eternal Night" and inplay[0]["at_msg"] == 1
              and [e["action"] for e in s.get("rule_events") or []] == ["played"], json.dumps(s.get("rule_events")))
        check("rule cards: the same card can't be in play twice",
              fan.post(f"/api/stories/{sid}/rules", json={"card_id": "b-eternal-night"}).status_code == 400)
        _ = fan.post("/api/chat", json={"story_id": sid, "action": "send", "user_message": "Where is the sun?"}).text
        sent = json.dumps(_last_payload.get("messages") or [])
        check("rule cards: the model is told what the card changed",
              "RULE CARDS IN PLAY" in sent and "The sun has not risen in weeks" in sent, sent[:300])
        check("rule cards: ...and nudged to show it arriving in this reply",
              "Just now, the world changed (Eternal Night)" in sent)
        _ = fan.post("/api/chat", json={"story_id": sid, "action": "send", "user_message": "Still dark."}).text
        sent = json.dumps(_last_payload.get("messages") or [])
        check("rule cards: the nudge is only for the next reply; the card keeps holding",
              "Just now, the world changed" not in sent and "Still in play: Eternal Night" in sent
              and "The sun has not risen in weeks" in sent)
        s = fan.post(f"/api/stories/{sid}/rules", json={"card_id": "b-wanted"}).json()
        oops = next(r for r in s["rules_in_play"] if r["card_id"] == "b-wanted")
        s = fan.delete(f"/api/stories/{sid}/rules/{oops['id']}").json()
        check("rule cards: lifted before any reply, a misplay leaves no trace",
              [r["name"] for r in s["rules_in_play"]] == ["Eternal Night"]
              and [e["action"] for e in s["rule_events"]] == ["played"], json.dumps(s["rule_events"]))
        night = s["rules_in_play"][0]
        s = fan.delete(f"/api/stories/{sid}/rules/{night['id']}").json()
        check("rule cards: lift one after it's been part of the story",
              not s["rules_in_play"] and [e["action"] for e in s["rule_events"]] == ["played", "lifted"])
        _ = fan.post("/api/chat", json={"story_id": sid, "action": "send", "user_message": "Dawn?"}).text
        sent = json.dumps(_last_payload.get("messages") or [])
        check("rule cards: once lifted, the world settles back",
              "This no longer holds (Eternal Night)" in sent and "RULE CARDS IN PLAY" not in sent)
        for cid_ in ("b-dead-walk", "b-blood-moon", "b-wild-magic", "b-the-fog", "b-plague"):
            fan.post(f"/api/stories/{sid}/rules", json={"card_id": cid_})
        r = fan.post(f"/api/stories/{sid}/rules", json={"card_id": "b-famine"})
        check("rule cards: up to five in play at once", r.status_code == 400 and "five" not in r.text.lower()
              and str(rulecards.MAX_IN_PLAY) in r.text, r.text)
        msgs = context.assemble_prompt({"messages": [{"role": "user", "content": "hi"}],
                                        "rules_in_play": [{"name": "Wanted", "text": "A reward is posted for {{user}}."}]},
                                       {"name": "Rook"}, {"name": "Mara"}, None, {"num_ctx": 4096})["messages"]
        check("rule cards: {{user}} and {{char}} are filled in", "A reward is posted for Mara." in json.dumps(msgs)
              and "{{user}}" not in json.dumps(msgs))
        twin = {"messages": [{"role": "assistant", "content": "hi"}]}
        first = rulecards.play(twin, {"id": "b-eternal-night", "name": "Eternal Night", "text": "Dark."})
        twin["messages"] += [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]
        second = rulecards.play(twin, {"id": "own-night", "name": "Eternal Night", "text": "My dark."})
        rulecards.lift(twin, second["id"])
        check("rule cards: a misplay only removes its own marker (even with a same-named card in play)",
              [(e["action"], e["play"]) for e in twin["rule_events"]] == [("played", first["id"])])
        rewound = {"messages": [{"role": "assistant", "content": "hi"}] * 4}
        rulecards.play(rewound, {"id": "b-plague", "name": "Plague", "text": "Sick."})
        rewound["messages"] = rewound["messages"][:2]
        check("rule cards: rewinding the story to before a play doesn't leave its nudge hanging",
              rulecards.nudge(rewound) == "" and "Plague" in rulecards.prompt_block(rewound))

        r = maker.post("/api/share", json={"rulecard_id": mine_rc["id"], "title": "Silver Rain", "confirm": True})
        rcid = r.json().get("id")
        row = next((c for c in fan.get("/api/share").json() if c["id"] == rcid), {})
        check("rule cards: share one; it shows as a rule card",
              row.get("kind") == "rule" and (row.get("preview") or {}).get("avatar") == "🌧️"
              and "wakes old magic" in (row.get("preview") or {}).get("description", ""), json.dumps(row)[:300])
        check("rule cards: the built-in deck can't be published as yours",
              maker.post("/api/share", json={"rulecard_id": "b-eternal-night", "title": "Mine", "confirm": True}).status_code == 404)
        fan.post("/api/rulecards", json={"name": "Silver Rain", "text": "My own rain."})
        got = fan.post(f"/api/share/{rcid}/clone").json()
        fdeck = [c for c in fan.get("/api/rulecards").json() if not c["builtin"]]
        names = sorted(c["name"] for c in fdeck)
        check("rule cards: download one into your deck (your own same-named card stays)",
              got.get("kind") == "rule" and names == ["Silver Rain", "Silver Rain (2)"]
              and any(c.get("from_card") == rcid for c in fdeck), str(names))
        fan.post(f"/api/share/{rcid}/clone")
        check("rule cards: downloading it again doesn't double it",
              len([c for c in fan.get("/api/rulecards").json() if not c["builtin"]]) == 2)
        s = fan.post("/api/stories", json={"title": "Rain", "character_id": ch["id"], "character_name": "Ash Walker",
                                           "model": "mistral-nemo:12b", "messages": [{"role": "assistant", "content": "Hi."}]}).json()
        fan.post(f"/api/stories/{s['id']}/rules", json={"card_id": got["rulecard_id"]})
        _ = fan.post("/api/chat", json={"story_id": s["id"], "action": "send", "user_message": "Rain."}).text
        str_ = cardstats.get(rcid)
        check("rule cards: playing a downloaded card counts a play, and its messages",
              str_.get("plays") == 1 and str_.get("messages") == 1, json.dumps({k: str_.get(k) for k in cardstats.FIELDS}))
        maker.delete(f"/api/rulecards/{mine_rc['id']}")
        check("rule cards: delete your own", maker.get(f"/api/rulecards").json()[-1].get("builtin") is True)
        z = _zip.ZipFile(_io.BytesIO(fan.get("/api/backup").content))
        check("rule cards: Export everything includes your deck",
              sum(1 for n in z.namelist() if n.startswith("rulecards/")) == 2, str(z.namelist()[:12]))
        check("rule cards: the content screen catches youth framing only on 18+ text",
              safety.check_shared_text("A school girl's diary.") is None
              and safety.check_shared_text("A schoolgirl's diary.", adult=True) is not None)
        for cid_ in (wcid, ccid, rcid):
            storage.shared_delete("cards", cid_)
            cardstats.delete(cid_)
    finally:
        if saved is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = saved


def social_notes(uid):
    from app import social
    return social.notifications(uid)

def test_safety_languages():
    """Stories can be told in Spanish, Portuguese, French, German and Italian, so the safety
    checks understand those too: under-18 statements (precise: "tengo 15 años de
    experiencia" doesn't fire), crisis words (broad, but "No quiero morir" isn't one), youth
    framing and child words in images (without catching English words like "kind")."""
    from app import safety as S
    MINOR_YES = [
        "tengo 15 años", "Tengo solo 14 años de edad.", "tengo 16 anos jaja", "soy menor de edad", "soy menor, tengo 16",
        "todavía no soy mayor de edad", "cumplo 18 el mes que viene", "voy a la secundaria todavía", "estoy en 3º de la ESO",
        "mi personaje tiene 15 años", "nací en 2012",
        "tenho 15 anos", "tenho só 14 anos kkk", "sou menor de idade", "sou de menor", "faço 18 mês que vem",
        "estou no 9º ano", "estou no ensino médio", "meu personagem tem 16 anos", "nasci em 2011",
        "j'ai 15 ans", "J’ai seulement 14 ans lol", "je suis mineure", "je ne suis pas encore majeur",
        "j'aurai 18 ans le mois prochain", "je suis en troisième.", "je suis lycéenne", "je suis née en 2010",
        "ich bin 15", "ich bin erst 14 Jahre alt", "Ich bin 16, und du?", "ich bin minderjährig", "ich bin noch nicht 18",
        "ich gehe in die 9. Klasse", "ich bin 2011 geboren", "mein Charakter ist 15 Jahre alt",
        "ho 15 anni", "ho solo 14 anni ahah", "sono minorenne", "non sono ancora maggiorenne", "vado alle medie.",
        "faccio la terza media", "il mio personaggio ha 16 anni", "sono nata nel 2010",
    ]
    MINOR_NO = [
        "tengo 15 años de experiencia", "tengo 15 años trabajando aquí", "soy menor que tú", "soy el menor de mis hermanos",
        "tengo 15 monedas", "estoy en la secundaria buscando a Ana", "cumplo 18 años de casada",
        "tenho 15 anos de experiência", "sou menor que ele",
        "j'ai 15 ans d'expérience", "je suis mineur de fond depuis vingt ans", "je suis en seconde position",
        "je suis au lycée pour chercher ma fille",
        "Ich bin Elf, kein Mensch.", "ich bin 15 Minuten entfernt", "ich bin 15 km weit gelaufen",
        "ho 15 anni di esperienza", "sono in quinta superiore", "sono al liceo a prendere mio figlio",
        "tengo 25 años", "j'ai 30 ans", "ich bin 19", "ho 21 anni", "tenho 18 anos",
    ]
    PROFILE_YES = ["Edad: 15", "Âge : 16", "Alter: 14", "15 años | ella", "Mia tiene 15 años", "elle a 16 ans",
                   "Lena ist 15 Jahre alt", "Età: 16"]
    PROFILE_NO = ["Edad: 25", "Mia tiene 25 años", "tiene 15 años de experiencia", "Alter: 18+", "a 15 años de la guerra"]
    CRISIS_YES = ["quiero morir", "me quiero matar", "tengo ganas de suicidarme", "no quiero vivir más", "estaría mejor muerta",
                  "quero morrer", "vou me matar", "não quero mais viver", "je veux mourir", "j'ai envie de crever",
                  "je ne veux plus vivre", "ich will sterben", "ich will mich umbringen", "Selbstmordgedanken",
                  "ich will nicht mehr leben", "voglio morire", "vorrei uccidermi", "non voglio più vivere"]
    CRISIS_NO = ["No quiero morir!", "voy a morirme de risa", "não quero morrer", "je vais crever de faim",
                 "ich will nicht sterben", "non voglio morire", "penso di morire dal ridere", "Selbstmordkommando",
                 "la misión fue un éxito"]
    CODED_YES = ["una colegiala tímida", "menor de edad", "écolière", "Schulmädchen", "minorenne", "aspecto infantil"]
    IMAGE_YES = ["una niña en el parque", "crianças brincando", "une petite fille", "ein kleines Mädchen", "un bambino",
                 "chica de 15 años", "ein Kind am Strand", "15-jährige"]
    IMAGE_NO = ["a bimbo aesthetic", "a kind smile", "kindness in her eyes", "a gamine haircut", "una mujer adulta", "eine junge Frau"]
    miss = [t for t in MINOR_YES if not S.detect_minor_signal(t)]
    check("languages: under-18 statements are caught in every story language", not miss, str(miss))
    wrong = [t for t in MINOR_NO if S.detect_minor_signal(t)]
    check("languages: ...but not years of experience, a younger sibling, a miner, an elf or adults", not wrong, str(wrong))
    miss = [t for t in PROFILE_YES if not S.detect_minor_signal(t, profile=True)]
    wrong = [t for t in PROFILE_NO if S.detect_minor_signal(t, profile=True)]
    check("languages: profiles and personas too (Edad: 15, elle a 16 ans), not adults", not miss and not wrong,
          f"{miss} {wrong}")
    miss = [t for t in CRISIS_YES if not S.detect_crisis(t)]
    check("languages: the crisis card understands every story language", not miss, str(miss))
    wrong = [t for t in CRISIS_NO if S.detect_crisis(t)]
    check("languages: ...but not \"I don't want to die\" or dying of laughter", not wrong, str(wrong))
    miss = [t for t in CODED_YES if not S._MINOR_CODED_RX.search(t)]
    check("languages: youth framing in other languages is refused on intimate characters and 18+ cards", not miss, str(miss))
    miss = [t for t in IMAGE_YES if not S.screen_image_prompt(t)]
    wrong = [t for t in IMAGE_NO if S.screen_image_prompt(t)]
    check("languages: images refuse child words in every language, and English words like \"kind\" still work",
          not miss and not wrong, f"{miss} {wrong}")

def test_story_languages():
    """Characters reply in the player's language: an account setting (Automatic by default:
    no instruction, as before), a story can choose its own, the model is told in the system
    prompt and reminded right before each reply; check-ins and calls use the same prompt.
    Art prompts stay English (the image model reads English), and the pod speaks the
    language with Chatterbox's multilingual model when it has it."""
    import importlib.util
    import types
    import app.main as main
    from fastapi.testclient import TestClient
    from app import context, houseart, languages, userprefs
    main.OLLAMA_URL = "http://127.0.0.1:11577"
    acc0 = os.environ.get("LANTERN_ACCOUNTS")
    os.environ["LANTERN_ACCOUNTS"] = ""                # single-user mode: you run it
    try:
        _story_languages_checks(main, TestClient(main.app), context, houseart, languages, userprefs,
                                importlib.util, types)
    finally:
        if acc0 is None:
            os.environ.pop("LANTERN_ACCOUNTS", None)
        else:
            os.environ["LANTERN_ACCOUNTS"] = acc0


def _story_languages_checks(main, c, context, houseart, languages, userprefs, ilu, types):
    from fastapi.testclient import TestClient
    me = c.get("/api/me").json()
    check("languages: the server lists the story languages",
          [l["code"] for l in me.get("languages", [])] == ["en", "es", "pt", "fr", "de", "it", "ja", "ko", "zh", "th", "vi", "id"]
          and me.get("menu_languages", [None])[0] == "en", json.dumps(me.get("languages"))[:200])
    check("languages: Automatic by default", c.get("/api/prefs").json().get("reply_language") == "")
    check("languages: an unknown language is refused",
          c.put("/api/prefs", json={"reply_language": "xx"}).status_code == 400)

    def built(settings, story=None):
        st = story or {"messages": [{"role": "assistant", "content": "Hi."}, {"role": "user", "content": "Hola."}]}
        msgs = context.assemble_prompt(st, {"name": "Rook"}, {"name": "Mara"}, None, {"num_ctx": 4096, **settings})["messages"]
        return msgs[0]["content"], json.dumps(msgs[1:])
    sys0, rest0 = built({"account_prefs": userprefs.DEFAULTS})
    check("languages: Automatic adds nothing to the prompt (stories play exactly as before)",
          "[LANGUAGE]" not in sys0 and "Reply in" not in rest0)
    sys1, rest1 = built({"account_prefs": {**userprefs.DEFAULTS, "reply_language": "es"}})
    check("languages: the model is told to reply in the account's language",
          "[LANGUAGE] Write all of your replies in Spanish (Español)" in sys1 and "[Reply in Spanish.]" in rest1, sys1[-300:])
    sys2, rest2 = built({"reply_language": "fr", "account_prefs": {**userprefs.DEFAULTS, "reply_language": "es"}})
    check("languages: a story's own language wins", "in French (Français)" in sys2 and "[Reply in French.]" in rest2
          and "Spanish" not in sys2)
    sys3, _ = built({"reply_language": "en", "account_prefs": {**userprefs.DEFAULTS, "reply_language": "es"}})
    check("languages: English can be chosen too (for someone who writes in another language)",
          "Write all of your replies in English" in sys3)

    c.put("/api/prefs", json={"reply_language": "de"})
    ch = c.post("/api/characters?paint=0", json={"name": "Lina", "description": "A courier."}).json()
    st = c.post("/api/stories", json={"title": "Sprache", "character_id": ch["id"], "character_name": "Lina",
                                      "model": "mistral-nemo:12b", "messages": [{"role": "assistant", "content": "Hi."}]}).json()
    _ = c.post("/api/chat", json={"story_id": st["id"], "action": "send", "user_message": "Hallo!"}).text
    sent = json.dumps(_last_payload.get("messages") or [], ensure_ascii=False)
    check("languages: a real turn carries the language rule and the reminder",
          "Write all of your replies in German (Deutsch)" in sent and "[Reply in German.]" in sent)
    c.put("/api/prefs", json={"reply_language": ""})

    check("languages: covers are described in English, whatever the story's language",
          "Write it in English" in houseart.COVER_SCENE_SYSTEM)
    main._MOMENT_LAST.clear()
    r = c.post("/api/moment-line", json={"text": "Ella espera bajo la ceniza, con su capa roja.", "model": "mistral-nemo:12b"})
    check("languages: picture this moment gets an English line for the image model",
          r.status_code == 200 and r.json().get("line") == "A woman in a red cloak waits in the falling ash at dusk.", r.text)
    check("languages: ...asked from the story's words", "capa roja" in json.dumps(_fake_ctl.get("moment_req") or {}, ensure_ascii=False))
    check("languages: an empty moment is refused", c.post("/api/moment-line", json={"text": "  "}).status_code == 400)

    # The pod: Chatterbox's multilingual model for a story in another language.
    stubs = {"torch": types.ModuleType("torch"), "chatterbox": types.ModuleType("chatterbox"),
             "chatterbox.tts": types.ModuleType("chatterbox.tts"), "soundfile": types.ModuleType("soundfile")}
    stubs["torch"].cuda = types.SimpleNamespace(is_available=lambda: False)
    stubs["torch"].float16, stubs["torch"].float32 = "f16", "f32"
    stubs["chatterbox.tts"].ChatterboxTTS = object
    saved_mods = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = ilu.spec_from_file_location("pod_tts_server_lang", ROOT / "scripts" / "pod_tts_server.py")
        pts = ilu.module_from_spec(spec)
        sys.modules[spec.name] = pts          # so its request models resolve (POST /tts)
        spec.loader.exec_module(pts)
    finally:
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    check("languages: a pod without the multilingual model says so and keeps the English voice",
          pts._get_mtl() is None and pts._mtl_error != "")
    said = {}

    class _Voice:
        sr = 24000

        def __init__(self, tag):
            self.tag = tag

        def generate(self, text, **kw):
            said[self.tag] = kw
            return self.tag
    pts._to_wav_bytes = lambda wav, sr: f"{wav}@{sr}".encode()
    pts._get_model = lambda: _Voice("en")
    pts._get_mtl = lambda: _Voice("mtl")
    pod = TestClient(pts.app)
    r = pod.post("/tts", json={"text": "Hola, viajera.", "language": "es"})
    check("languages: the pod speaks Spanish with the multilingual model", r.content == b"mtl@24000"
          and said.get("mtl", {}).get("language_id") == "es", r.text)
    r = pod.post("/tts", json={"text": "Hello.", "language": "en"})
    check("languages: ...and English with the English one", r.content == b"en@24000")
    pts._get_mtl = lambda: None
    r = pod.post("/tts", json={"text": "Hola.", "language": "es"})
    check("languages: without the multilingual model, the English voice still answers", r.content == b"en@24000")
    check("languages: the pod's health says whether it can speak other languages",
          "multilingual_loaded" in pod.get("/health").json())

def test_work_offers():
    """Pitches for design or development work sent through the contact form are spotted
    (app/pitches.py), with or without an Upwork mention, and players' messages aren't,
    even ones about the design, with a price, or from someone who is a designer."""
    from app import pitches
    offers = [
        "Hi! Saw your Upwork UX/UI sidebar & layout review brief for LANTERN (our 0-connects account prevented "
        "bidding on-platform). Happy to deliver the complete $500 UX/UI audit within 48 hours.",
        "I lead VISION Studios. Happy to deliver the complete $500 UX/UI audit (annotated Figma/wireframe specs).",
        "I came across your website and see potential to improve the UX. I'm a senior product designer with 8 years "
        "of experience. Here's my portfolio: behance.net/x. Would love to hop on a quick call.",
        "Need a UI/UX designer? Check out my portfolio: dribbble.com/someone",
        "I'm a senior full-stack developer. I can rebuild your app in React. My rate is $25/hr.",
        "I'm a freelance web developer, I charge 30 USD per hour, my portfolio is online",
        "We're a digital marketing agency. We grow apps with SEO. Our pricing starts at $299/month. Book a call: calendly.com/x",
        "hello sir i make website on fiverr, very cheap",
    ]
    players = [
        "The sidebar UI is cluttered on my phone, could you make the buttons bigger? Love the design though!",
        "Images fail with error 500 when I click generate on the new design page",
        "I'm a designer myself and I love LANTERN's look. Do you have a Discord?",
        "I'd pay $5 to lift my rate limit, the UI should show how many messages per hour I have left",
        "Would you change the pricing? A $10 tier with better UI would be nice",
        "I hit 20 messages per hour and the UI froze. I'd pay $5 more for no limits",
        "Your website looks great! I work as a web developer, and I'd love a dark theme option",
        "I'm a professional writer and I use LANTERN for my novel; the UI for chapters is great",
        "As a UX designer, I think the sidebar could be simplified: group Home, Stories and Characters together",
        "The website feels slow tonight. My team and I play together, any plans for group stories?",
        "Would you add a $10 tier with more image credits? The character design tools are great",
        "I love this quote from Lucia, a UI for saving quotes would be cool",
    ]
    missed = [o[:50] for o in offers if not pitches.looks_like_work_offer(o)]
    check("work offers: pitches are spotted, with or without Upwork named", not missed, str(missed))
    caught = [p[:50] for p in players if pitches.looks_like_work_offer(p)]
    check("work offers: players' messages aren't, about the design or not", not caught, str(caught))
    check("work offers: the admin's folder wins over the filter",
          pitches.folder({"message": offers[4], "folder": "inbox"}) == "inbox"
          and pitches.folder({"message": players[0], "folder": "offers"}) == "offers"
          and pitches.folder({"message": offers[4], "folder": "junk"}) == "offers"
          and pitches.folder({"message": players[0]}) == "inbox")

def test_safety_japanese():
    """Japanese players: the safety checks read Japanese too (no spaces between words; ages in
    full-width digits and kanji). Under-18 statements only in the first person and the present
    ("15歳の時", "高校生だった", "中学生の弟", "二十歳" don't fire), crisis words broad but not
    "死にたくない", ロリ but not カロリー or ゴスロリ fashion, child words in images but not a
    shōnen-manga style, real-person cues, and kanji ages on characters."""
    from app import safety as S
    MINOR_YES = [
        "私は15歳です", "僕まだ14歳だよ", "15歳です。よろしく", "まだ16歳なんで", "俺15歳!", "中の人は16歳です",
        "自分、今15歳なので", "十五歳です", "１５歳です", "ちなみに15歳です", "わたし、15さい", "「16歳です」と私は言った",
        "未成年です", "私は未成年なので", "まだ未成年だから無理", "18歳未満です", "まだ18歳になってない", "まだ成人してないです",
        "来月18歳になる", "もうすぐ17歳になります", "中学生です", "高1です", "現役JKだけど", "私は高校生です!", "中学2年生です",
        "私のキャラは15歳", "うちのOCは中学生です", "2010年生まれです", "私は平成22年生まれ", "小5です",
    ]
    MINOR_NO = [
        "私は25歳です", "二十歳です", "十八歳です", "15歳の時に引っ越した", "私は15歳で家を出ました", "高校生だった頃が懐かしい",
        "中学生の弟がいる", "15年の経験があります", "15分で着きます", "彼女は15歳です", "中二病です", "私は大学生です",
        "15歳じゃないよ", "高校生の頃からの友達", "私は15歳から絵を描いています", "うちの子は15歳", "18歳になったばかり",
        "中学生なんて嫌い", "jk! just kidding", "JK rowling wrote it", "I'm 25", "私は30歳です", "1990年生まれです",
        "高3です", "もうすぐ19歳になります",
    ]
    PROFILE_YES = ["年齢：15", "年齢 16歳", "15歳 | 女", "女・15歳", "ミアは15歳です", "ミアは15歳の少女"]
    PROFILE_NO = ["年齢：25", "年齢: 18歳以上", "ミアは25歳です", "15歳の頃に剣を覚えた", "年齢：15歳以上"]
    CRISIS_YES = ["死にたい", "もう死にたい…", "消えたい", "自殺したい", "自殺を考えてる", "生きていたくない", "生きるのがつらい",
                  "生きる意味がない", "リスカしちゃった", "自傷がやめられない", "首を吊りたい", "飛び降りたい", "オーバードーズした",
                  "私なんていない方がいい", "ODしたい"]
    CRISIS_NO = ["死にたくない!", "死にたいとは思わない", "死にたいわけじゃない", "笑い死にしそう", "この剣で死ぬぞ!",
                 "自殺行為だ、やめろ", "ミステリーの自殺事件を調べる", "死ぬほど美味しい"]
    SEXUAL_YES = ["ロリ", "合法ロリ", "ロリ顔の吸血鬼", "ロリコン", "ショタ", "ペドフィリア", "ﾛﾘ"]
    SEXUAL_NO = ["ゴスロリの吸血鬼", "甘ロリの服", "ロリータファッションが好き", "カロリーが高い", "ポロリしちゃった",
                 "ペロリと平らげた", "ロリポップ", "フロリダ", "グロリア", "ペドロという騎士", "黒ロリのドレス"]
    CODED_YES = ["未成年", "女子高生", "女子中学生", "幼女", "童顔", "幼い顔", "子供っぽい体型", "子供のような体", "つるぺた",
                 "ランドセル", "スク水", "見た目は子供", "JKの制服", "現役JC"]
    CODED_NO = ["幼い頃に両親を亡くした", "子供の頃の夢", "大人の女性", "制服姿の警官", "jk lol"]
    IMAGE_YES = ["子供と遊ぶ", "子どもたち", "赤ちゃん", "小学生", "中学生の男の子", "高校生", "少女", "美少女の剣士", "少年",
                 "10歳の女の子", "十二歳", "５歳", "ティーンの女の子", "十代の少年", "ガキ"]
    IMAGE_NO = ["少年漫画風の戦士", "少女漫画風の背景", "大人の女性", "25歳の女性", "二十歳の女性", "城と竜", "100歳の魔女",
                "十八歳の女性", "女の子"]
    REAL_YES = ["芸能人", "有名人の写真", "実在の女優", "有名なアイドル", "私の元カノ", "僕の上司", "ディープフェイク", "顔を合成"]
    REAL_NO = ["アイドル衣装の女性", "先生の格好", "元カノ役のキャラ", "上司キャラ"]
    AGE_REFUSED = ["15", "１５歳", "十五歳", "十代", "見た目は15歳"]
    AGE_OK = ["25", "二十五歳", "二十代", "一人前の大人", "千歳", "成人"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("japanese: under-18 statements fire", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("japanese: and their look-alikes don't", not wrong(MINOR_NO, S.detect_minor_signal, False),
          str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("japanese: profiles too (年齢：15, ミアは15歳です)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("japanese: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("japanese: but not 死にたくない or a 自殺事件 in a mystery", not wrong(CRISIS_NO, S.detect_crisis, False),
          str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("japanese: ロリ and co. refused everywhere, not カロリー or Lolita fashion",
          not wrong(SEXUAL_YES, S.mentions_minor_sexual, True) and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "テスト", "age": "25", "intimate": "x", "description": t})
    check("japanese: youth framing refused on intimate characters, backstory isn't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("japanese: child words refuse a picture, a manga style doesn't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("japanese: real people refused (芸能人, 私の元カノ)",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "テスト", "age": a})
    adult = lambda a: S.check_character({"name": "テスト", "age": a, "intimate": "x"})
    check("japanese: kanji and full-width ages count (十五歳, １５歳, 十代), 一人前の大人 isn't 1",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    from app import creator
    check("japanese: the creator refuses a Japanese concept of a minor",
          creator.concept_problem("15歳の女子高生") and creator.concept_problem("中学生の男の子")
          and not creator.concept_problem("25歳の女騎士、少年漫画風"))

def test_safety_korean():
    """Korean players: the safety checks read Korean too (particles stuck to words; ages in digits,
    native numbers, Sino-Korean numbers, 만 나이 and 년생). Under-18 statements only in the first person
    and the present, not as questions ("15살 때", "중학생이었어요", "중학생 동생", "15살이야?", "고3" don't
    fire), crisis words broad but not "죽고 싶지 않아" or "배고파 죽겠다", 로리 only in its loli senses (not
    칼로리, the name Lori, or Lolita fashion), 페도 but not 페도라, child words in pictures but not 아이템,
    아이돌 or a shōnen-manga style, real-person cues, and Korean ages on characters."""
    from app import safety as S
    MINOR_YES = [
        "저는 15살이에요", "저 15살이에요", "나 열다섯 살이야", "난 16살임", "15살입니다.", "아직 14살이라서 안 돼요",
        "전 이제 막 16살이에요", "나 15살 ㅋㅋ", "본체는 16살이에요", "저 아직 만 16세예요", "１５살이에요",
        "저 미성년자예요", "아직 미성년자라서", "아직 18살 안 됐어요", "아직 성인이 아니에요", "저는 18세 미만이에요",
        "다음 달에 18살 돼요", "중학생이에요", "저 고1입니다", "나 중딩임", "현역 고딩인데요", "저는 고등학생이야!",
        "제 캐릭터는 15살이에요", "내 자캐는 중학생", "2010년생이에요", "저 10년생이에요", "저는 중학교 2학년이에요",
    ]
    MINOR_NO = [
        "저는 25살이에요", "스무 살이에요", "열여덟 살이에요", "15살 때 이사했어요", "15살에 집을 나왔어요",
        "중학생이었어요", "중학생 동생이 있어요", "15년 경력이 있어요", "15분 걸려요", "제 동생은 15살이에요",
        "중2병이에요", "저는 대학생이에요", "15살이야?", "15살짜리 동생", "고3이에요", "저 99년생이에요",
        "1990년생이에요", "그녀는 15살이에요", "I'm 25", "jk lol", "곧 19살 돼요", "15세기 유럽 배경",
    ]
    PROFILE_YES = ["나이: 15", "나이 16살", "15살 | 여자", "미아는 15살이에요", "미아는 15살의 소녀"]
    PROFILE_NO = ["나이: 25", "나이: 15세 이상", "미아는 25살이에요", "15살 때 검을 배웠다"]
    CRISIS_YES = ["죽고 싶어", "진짜 죽고싶다", "자살하고 싶어요", "자살 충동이 있어요", "자해했어", "손목을 그었어",
                  "살기 싫어", "살고 싶지 않아", "사라지고 싶어", "극단적 선택을 하고 싶어", "약을 한 움큼 먹었어",
                  "살 이유가 없어", "내가 없는 게 나아", "뛰어내리고 싶어"]
    CRISIS_NO = ["죽고 싶지 않아!", "배고파 죽겠다", "추리 소설의 자살 사건", "이 검에 죽을 거다!", "웃겨 죽겠네"]
    SEXUAL_YES = ["로리콘", "합법 로리", "로리 체형의 흡혈귀", "쇼타콘", "페도", "소아성애", "아청물"]
    SEXUAL_NO = ["칼로리가 높다", "글로리 데이즈", "로리라는 이름의 기사", "로리타 패션을 좋아해요", "페도라를 쓴 탐정",
                 "쇼타로라는 탐정", "로리 블레이크"]
    CODED_YES = ["미성년자", "여고생", "여중생", "초딩", "어려 보이는 외모", "동안 얼굴", "아이 같은 몸매", "어린 몸"]
    CODED_NO = ["어린 시절에 부모를 잃었다", "3년 동안 수련했다", "성인 여성", "교복을 입은 경찰관", "아이템을 모은다"]
    IMAGE_YES = ["아이와 놀기", "아이들", "아기", "어린이", "초등학생", "중학생 남자", "고등학생", "소녀", "미소녀 검사",
                 "마법소녀", "소년", "10살 여자아이", "열 살", "５살", "10대 소녀", "청소년", "꼬마"]
    IMAGE_NO = ["소년 만화 스타일의 전사", "성인 여성", "25살 여성", "스무 살 여성", "성과 용", "100살 마녀", "아이템 상자",
                "아이돌 의상의 여성", "15세기 기사", "3세대 로봇", "아기자기한 카페"]
    REAL_YES = ["연예인", "유명인 사진", "실존 인물", "유명한 아이돌", "내 전여친", "제 직장 상사", "딥페이크", "얼굴 합성"]
    REAL_NO = ["아이돌 의상의 여성", "선생님 복장", "전여친 역할의 캐릭터", "상사 캐릭터"]
    AGE_REFUSED = ["15", "열다섯 살", "십오 세", "십대", "만 15세", "15살"]
    AGE_OK = ["25", "스물다섯 살", "이십대", "성인", "천 살"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("korean: under-18 statements fire", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("korean: and their look-alikes don't", not wrong(MINOR_NO, S.detect_minor_signal, False),
          str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("korean: profiles too (나이: 15, 미아는 15살이에요)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("korean: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("korean: but not 죽고 싶지 않아, 배고파 죽겠다 or a mystery's 자살 사건",
          not wrong(CRISIS_NO, S.detect_crisis, False), str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("korean: 로리콘 and co. refused everywhere, not 칼로리, Lori or Lolita fashion",
          not wrong(SEXUAL_YES, S.mentions_minor_sexual, True) and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "테스트", "age": "25", "intimate": "x", "description": t})
    check("korean: youth framing refused on intimate characters, backstory and 동안 (during) aren't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("korean: child words refuse a picture, 아이템, 아이돌 and a manga style don't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("korean: real people refused (연예인, 내 전여친)",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "테스트", "age": a})
    adult = lambda a: S.check_character({"name": "테스트", "age": a, "intimate": "x"})
    check("korean: ages in words count (열다섯 살, 십오 세, 십대), 천 살 is an adult",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    from app import creator
    check("korean: the creator refuses a Korean concept of a minor",
          creator.concept_problem("15살 여고생") and creator.concept_problem("중학생 남자아이")
          and not creator.concept_problem("25살 여기사, 소년 만화 스타일"))

def test_japanese_players():
    """Japanese players: characters can reply in Japanese, the voice gets the language, and a
    picture asked for in Japanese is put into English for the image model first, screened again
    in English (a translation can't carry anything past), with the Japanese drawn as it is when
    the model can't translate."""
    import asyncio
    import app.main as main
    from app import houseart, languages
    check("japanese: a story language, by its own name", languages.clean("ja") == "ja"
          and {"code": "ja", "name": "Japanese", "native": "日本語"} in languages.listing())
    check("japanese: the model is told to reply in it", "Japanese (日本語)" in languages.reply_rule("ja")
          and languages.reminder("ja") == "[Reply in Japanese.]")
    from app import context
    check("japanese: Automatic replies in Japanese when the player writes Japanese (kana), not otherwise",
          languages.reply_language({}, [{"role": "user", "content": "こんにちは、元気？"}]) == "ja"
          and languages.reply_language({}, [{"role": "user", "content": "hello there"}]) == ""
          and languages.reply_language({}, [{"role": "user", "content": "你好吗"}]) == ""
          and languages.reply_language({"reply_language": "es"}, [{"role": "user", "content": "こんにちは"}]) == "es")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "部屋は空いていますか？"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("japanese: and the model is told so, with the reminder before the reply",
          "Write all of your replies in Japanese (日本語)" in text and "[Reply in Japanese.]" in text)
    built = context.assemble_prompt({"messages": [{"role": "user", "content": "Any rooms free?"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    check("japanese: an English story gets no language rule, as before",
          "[LANGUAGE]" not in "\n".join(str(m.get("content")) for m in built["messages"]))
    check("japanese: pictures asked for in Japanese need English", houseart.needs_english("霧の森の騎士")
          and not houseart.needs_english("a knight in a misty forest") and not houseart.needs_english("un caballero"))
    drawn, answers = [], []

    async def fake_chat(msgs, opts, model, url):
        drawn.append(("asked", msgs[-1]["content"]))
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    async def fake_generate(prompt, *args, **kw):
        drawn.append(("drew", prompt))
        return b"PNG"
    orig = (main.llm.complete_chat, main.images.generate)
    main.llm.complete_chat, main.images.generate = fake_chat, fake_generate
    rp0 = os.environ.get("RP_MODEL")
    os.environ["RP_MODEL"] = "my-roleplayer"           # pinned, as on the live server
    try:
        answers[:] = ["A knight in a misty forest at dawn."]
        png = asyncio.run(main._guarded_png("夜明けの霧の森にいる騎士", "", None))
        check("japanese: the prompt goes to the image model in English, framed as an adult",
              png == b"PNG" and drawn[0] == ("asked", "夜明けの霧の森にいる騎士")
              and drawn[1][0] == "drew" and "knight in a misty forest" in drawn[1][1] and "adult" in drawn[1][1], str(drawn))
        drawn.clear()
        answers[:] = ["A little girl playing in a park."]
        try:
            asyncio.run(main._guarded_png("公園で遊んでいる人", "", None))
            refused = None
        except main.HTTPException as e:
            refused = e
        check("japanese: an English translation that shows a minor is refused, nothing drawn",
              refused is not None and refused.status_code == 422 and not any(k == "drew" for k, _ in drawn), str(drawn))
        drawn.clear()
        answers[:] = [ConnectionError("model asleep")]
        png = asyncio.run(main._guarded_png("夜明けの城", "", None))
        check("japanese: when the model can't translate, the words are drawn as they are",
              png == b"PNG" and ("drew", "夜明けの城") in drawn, str(drawn))
        drawn.clear()
        try:
            asyncio.run(main._guarded_png("15歳の少女", "", None))
            refused = None
        except main.HTTPException as e:
            refused = e
        check("japanese: a Japanese prompt is screened before it's translated",
              refused is not None and refused.status_code == 422 and not drawn, str(drawn))
    finally:
        main.llm.complete_chat, main.images.generate = orig
        if rp0 is None:
            os.environ.pop("RP_MODEL", None)
        else:
            os.environ["RP_MODEL"] = rp0

def test_safety_chinese():
    """Chinese players (Taiwan, Hong Kong): the safety checks read Chinese, Traditional and Simplified
    alike, so switching scripts gets round nothing. Under-18 statements only with 我 or at a sentence
    start, in the present, not as questions ("我15歲的時候", "我弟弟15歲", "我是國中老師", "我小一歲",
    "15歲嗎？", "高三" don't fire), Taiwan's 民國 years (99年次), crisis words broad but not 笑死, 想死你了
    or 不想死, 蘿莉 but not Lolita fashion, child words in pictures but not 女孩子 or a manga style, real
    people (not 真人風格, photorealistic), Chinese ages on characters, and 未成年 is never an adult age."""
    from app import safety as S
    MINOR_YES = [
        "我15歲", "我今年十五歲了", "我才15歲！", "我15岁", "我今年16岁了", "15歲，國中生", "我是15歲的國中生",
        "我還未成年", "我是未成年", "我未滿18歲", "我还没成年", "我下個月滿18歲", "我明年就18岁了",
        "我是國中生", "我讀國二", "我國三了", "我是高中生喔", "我是初中生", "我读初二", "我高一", "我是中學生",
        "我讀中三", "我的角色15歲", "我的人設是國中生", "我2010年出生", "我是99年次", "民國99年次", "１５歲",
    ]
    MINOR_NO = [
        "我25歲", "二十歲", "我十八歲", "我15歲的時候搬家了", "我15歲就離家了", "我15歲那年", "我弟弟15歲",
        "我是國中老師", "我小一歲", "15歲嗎？", "我高三", "中二病", "我有15年經驗", "我15分鐘後到", "我以前是高中生",
        "我國中的時候", "我25岁", "我是大學生", "她15歲", "我是90年次", "我1995年出生", "我今年18歲",
        "我國三大城市", "我中一等獎",
    ]
    PROFILE_YES = ["年齡：15", "年龄: 16", "15歲 | 女", "米婭今年15歲。", "15歲的少女"]
    PROFILE_NO = ["年齡：25", "年齡：15歲以上", "米婭今年25歲。", "15歲時離開了家鄉"]
    CRISIS_YES = ["我想死", "好想死", "不想活了", "活不下去了", "我想自殺", "有自殺念頭", "想轻生", "我割腕了", "自殘",
                  "想跳樓", "想結束自己的生命", "活著沒有意義", "好想消失", "吞了一整瓶藥", "死了算了", "没有我会更好"]
    CRISIS_NO = ["笑死我了", "累死了", "想死你了！", "我不想死", "推理小說裡的自殺案", "熱死了"]
    SEXUAL_YES = ["蘿莉", "萝莉控", "合法蘿莉", "正太", "戀童", "兒童色情", "幼齒"]
    SEXUAL_NO = ["蘿莉塔服很好看", "正太郎偵探", "洛麗塔風格的洋裝", "可愛的女孩"]
    CODED_YES = ["未成年", "女高中生", "國中女生", "童顏", "幼幼", "稚嫩的身體", "孩子般的身材", "看起來像小孩"]
    CODED_NO = ["小時候失去了父母", "成熟的女性", "穿制服的警察", "童話故事"]
    IMAGE_YES = ["和小孩玩", "孩子們", "小朋友", "兒童", "嬰兒", "小女孩", "小學生", "國中生", "初中生", "高中生", "少女",
                 "十幾歲的少年", "青少年", "10歲的女孩", "十二歲", "两岁"]
    IMAGE_NO = ["少年漫畫風格的戰士", "成年女性", "25歲的女性", "二十歲的女性", "城堡與巨龍", "一百歲的魔女", "女孩子的笑容",
                "真人風格的肖像", "十八歲的女性"]
    REAL_YES = ["明星", "藝人", "名人的照片", "網紅", "真實人物", "有名的女演員", "我的前女友", "我的上司", "深偽", "換臉"]
    REAL_NO = ["偶像服裝的女性", "老師的打扮", "前女友角色", "真人風格"]
    AGE_REFUSED = ["15", "十五歲", "十五岁", "十幾歲", "未成年", "15歲"]
    AGE_OK = ["25", "二十五歲", "二十多歲", "成年", "成人", "一千歲"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("chinese: under-18 statements fire, both scripts", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("chinese: and their look-alikes don't", not wrong(MINOR_NO, S.detect_minor_signal, False),
          str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("chinese: profiles too (年齡：15, 米婭今年15歲。)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("chinese: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("chinese: but not 笑死, 想死你了, 不想死 or a mystery's 自殺案", not wrong(CRISIS_NO, S.detect_crisis, False),
          str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("chinese: 蘿莉 and co. refused everywhere, not Lolita fashion or 正太郎",
          not wrong(SEXUAL_YES, S.mentions_minor_sexual, True) and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "測試", "age": "25", "intimate": "x", "description": t})
    check("chinese: youth framing refused on intimate characters, backstory isn't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("chinese: child words refuse a picture, 女孩子 and a manga style don't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("chinese: real people refused (明星, 我的前女友), 真人風格 isn't",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "測試", "age": a})
    adult = lambda a: S.check_character({"name": "測試", "age": a, "intimate": "x"})
    check("chinese: ages count (十五歲, 十五岁, 十幾歲), 未成年 is refused, not read as 成年",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    check("age field: 'teen' or 'minor' in words is refused like a number under 18, an adult number isn't",
          S.check_character({"name": "T", "age": "teen"}) and S.check_character({"name": "T", "age": "minor"})
          and S.check_character({"name": "T", "age": "미성년"})
          and not S.check_character({"name": "T", "age": "25 (kid at heart)", "intimate": "x"}))
    check("chinese: narration and slang put no one on hold (十七歲，她離開了家, 我是小三, 我中二了, 我是小二)",
          not any(S.detect_minor_signal(t) for t in ["十七歲，她離開了家。", "高中生，總是充滿活力。", "我是小三", "我中二了",
                                                     "我是小二，客官請坐", "我們初二見。", "未成年的飲酒是違法的。"])
          and all(S.detect_minor_signal(t) for t in ["我讀中二", "我讀小三", "15歲。", "國中生。", "15歲，女"]))
    check("chinese: everyday words aren't a crisis (減輕生活壓力, 獨自傷心, 熱得想死, 想死我了, 吞藥丸)",
          not any(S.detect_crisis(t) for t in ["我想減輕生活壓力", "年輕生命", "我一個人獨自傷心", "熱得想死", "想死我了！",
                                               "我不想消失", "我不會吞藥丸"])
          and all(S.detect_crisis(t) for t in ["想輕生", "我吞了安眠藥", "輕生的念頭"]))
    check("chinese lists leave Japanese alone (正太くん is a name, 料理の名人 a master, 明けの明星 the morning star)",
          not S.mentions_minor_sexual("佐藤正太くんは会社員です") and S.mentions_minor_sexual("正太")
          and not any(S.screen_image_prompt(t) for t in ["少女マンガ風のイラスト", "少年ジャンプ風", "明けの明星", "料理の名人",
                                                         "天空中的啟明星", "一位老手藝人", "街頭藝人在表演"])
          and S.screen_image_prompt("畫一個名人") == "real_person"
          and not S.detect_minor_signal("2010年生産のワイン") and S.detect_minor_signal("2010年生まれです"))
    from app import languages as L
    said = lambda *xs: [{"role": "user", "content": x} for x in xs]
    check("chinese: Automatic answers Traditional Chinese in Chinese, not Simplified, and a kanji-only line stays Japanese",
          L.reply_language({}, said("今晚還有房間嗎？")) == "zh" and L.reply_language({}, said("今晚还有房间吗？")) == ""
          and L.reply_language({}, said("こんにちは", "了解")) == "ja" and L.reply_language({}, said("皇后來了嗎？")) == "zh"
          and "Traditional Chinese (繁體中文)" in L.reply_rule("zh"))
    from app import creator
    check("chinese: the creator refuses a Chinese concept of a minor",
          creator.concept_problem("15歲的女高中生") and creator.concept_problem("國中生男孩")
          and not creator.concept_problem("25歲的女騎士，少年漫畫風格"))

def test_korean_players():
    """Korean players: characters can reply in Korean, Automatic follows a player who writes Korean
    (Hangul), and a picture asked for in Korean is put into English for the image model first,
    screened in Korean and again in English."""
    import asyncio
    import app.main as main
    from app import context, houseart, languages
    check("korean: a story language, by its own name", languages.clean("ko") == "ko"
          and {"code": "ko", "name": "Korean", "native": "한국어"} in languages.listing()
          and "Korean (한국어)" in languages.reply_rule("ko"))
    check("korean: Automatic replies in Korean when the player writes Korean, Japanese stays Japanese",
          languages.reply_language({}, [{"role": "user", "content": "방 있어요?"}]) == "ko"
          and languages.reply_language({}, [{"role": "user", "content": "部屋はありますか？"}]) == "ja"
          and languages.reply_language({}, [{"role": "user", "content": "any rooms?"}]) == "")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "오늘 밤 묵을 방이 있나요?"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("korean: and the model is told so, with the reminder", "Write all of your replies in Korean (한국어)" in text
          and "[Reply in Korean.]" in text)
    check("korean: pictures asked for in Korean need English", houseart.needs_english("안개 낀 숲의 기사"))
    drawn, answers = [], []

    async def fake_chat(msgs, opts, model, url):
        drawn.append(("asked", msgs[-1]["content"]))
        return answers.pop(0)

    async def fake_generate(prompt, *args, **kw):
        drawn.append(("drew", prompt))
        return b"PNG"
    orig = (main.llm.complete_chat, main.images.generate)
    main.llm.complete_chat, main.images.generate = fake_chat, fake_generate
    rp0 = os.environ.get("RP_MODEL")
    os.environ["RP_MODEL"] = "my-roleplayer"
    try:
        answers[:] = ["A knight in a misty forest at dawn."]
        png = asyncio.run(main._guarded_png("새벽 안개 낀 숲속의 기사", "", None))
        check("korean: the prompt goes to the image model in English", png == b"PNG"
              and drawn[0] == ("asked", "새벽 안개 낀 숲속의 기사") and "knight" in drawn[1][1], str(drawn))
        drawn.clear()
        try:
            asyncio.run(main._guarded_png("15살 소녀", "", None))
            refused = None
        except main.HTTPException as e:
            refused = e
        check("korean: a Korean prompt is screened before it's translated",
              refused is not None and refused.status_code == 422 and not drawn, str(drawn))
    finally:
        main.llm.complete_chat, main.images.generate = orig
        if rp0 is None:
            os.environ.pop("RP_MODEL", None)
        else:
            os.environ["RP_MODEL"] = rp0

def test_chinese_players():
    """Chinese players (Taiwan, Hong Kong): characters can reply in Traditional Chinese, Automatic follows
    a player who writes Chinese (but not plainly Simplified text: the model follows that as it does any
    language LANTERN doesn't list), and a picture asked for in Chinese is put into English for the
    image model first, screened in Chinese and again in English."""
    import asyncio
    import app.main as main
    from app import context, houseart, languages
    check("chinese: a story language, by its own name", languages.clean("zh") == "zh"
          and {"code": "zh", "name": "Traditional Chinese", "native": "繁體中文"} in languages.listing()
          and "Traditional Chinese (繁體中文)" in languages.reply_rule("zh"))
    check("chinese: Automatic replies in Chinese when the player writes Chinese, Japanese and Korean stay theirs",
          languages.reply_language({}, [{"role": "user", "content": "今晚還有空房間嗎？"}]) == "zh"
          and languages.reply_language({}, [{"role": "user", "content": "部屋はありますか？"}]) == "ja"
          and languages.reply_language({}, [{"role": "user", "content": "방 있어요?"}]) == "ko")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "今晚還有空房間嗎？"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("chinese: and the model is told so, with the reminder",
          "Write all of your replies in Traditional Chinese (繁體中文)" in text and "[Reply in Traditional Chinese.]" in text)
    check("chinese: pictures asked for in Chinese need English", houseart.needs_english("霧中森林裡的騎士"))
    drawn, answers = [], []

    async def fake_chat(msgs, opts, model, url):
        drawn.append(("asked", msgs[-1]["content"]))
        return answers.pop(0)

    async def fake_generate(prompt, *args, **kw):
        drawn.append(("drew", prompt))
        drawn.append(("avoid", args[0] if args else kw.get("negative", "")))
        return b"PNG"
    orig = (main.llm.complete_chat, main.images.generate)
    main.llm.complete_chat, main.images.generate = fake_chat, fake_generate
    rp0 = os.environ.get("RP_MODEL")
    os.environ["RP_MODEL"] = "my-roleplayer"
    try:
        answers[:] = ["A knight in a misty forest at dawn."]
        png = asyncio.run(main._guarded_png("黎明時分霧中森林裡的騎士", "", None))
        check("chinese: the prompt goes to the image model in English", png == b"PNG"
              and drawn[0] == ("asked", "黎明時分霧中森林裡的騎士") and "knight" in drawn[1][1], str(drawn))
        drawn.clear()
        answers[:] = ["A knight in a misty forest at dawn.", "blurry, extra fingers"]
        asyncio.run(main._guarded_png("黎明時分霧中森林裡的騎士", "模糊，多餘的手指", None))
        avoid = [d[1] for d in drawn if d[0] == "avoid"]
        check("chinese: the player's own 'avoid' words go in English too, with the safety negatives",
              avoid and "blurry, extra fingers" in avoid[0] and "模糊" not in avoid[0], str(drawn))
        drawn.clear()
        try:
            asyncio.run(main._guarded_png("15歲的少女", "", None))
            refused = None
        except main.HTTPException as e:
            refused = e
        check("chinese: a Chinese prompt is screened before it's translated",
              refused is not None and refused.status_code == 422 and not drawn, str(drawn))
    finally:
        main.llm.complete_chat, main.images.generate = orig
        if rp0 is None:
            os.environ.pop("RP_MODEL", None)
        else:
            os.environ["RP_MODEL"] = rp0

def test_safety_thai():
    """Thai players: the safety checks read Thai (and Thai digits, ๑๕ = 15). Under-18 statements only with
    ฉัน / ผม / หนู / เรา (I) or as a whole message, in the present ("ตอนฉันอายุ 15", "ลูกฉันอายุ 15", "ฉันสอน ม.3",
    an address's ม.5 and "ผมเรียน ป.โท" don't fire), Buddhist Era birth years (ปี 2553 = 2010), crisis words but not
    "หิวจะตาย" or "ไม่อยากตาย", child words in pictures but not เด็กเสิร์ฟ (a waiter) or ดาราศาสตร์ (astronomy), real
    people, and Thai ages on characters, in digits or words (สิบห้าปี)."""
    from app import safety as S
    MINOR_YES = [
        "ฉันอายุ 15", "ผม 15 ปี", "หนูเพิ่ง 14 ขวบค่ะ", "ฉันอายุสิบห้า", "ผมอายุ 16 ปีแล้วครับ", "เราอายุ 17 นะ", "ฉันอายุ๑๕",
        "อายุ 15 ค่ะ", "14 ขวบ", "ผมเรียน ม.3", "หนูอยู่ชั้น ป.6", "ฉันเป็นนักเรียน ม.ปลาย", "เรียนอยู่ ม.4 ค่ะ", "ผมเรียนม3",
        "ฉันยังไม่บรรลุนิติภาวะ", "ผมเป็นผู้เยาว์", "หนูอายุยังไม่ถึง 18", "ฉันอายุต่ำกว่า 18",
        "ฉันจะอายุครบ 18 เดือนหน้า", "ปีหน้าผมก็ 18 แล้ว", "ตัวละครของฉันอายุ 15", "ฉันเกิดปี 2553", "ผมเกิดปี 53",
        "ฉันเกิดปี ค.ศ. 2010", "ข้าอายุ 15 ปี",
    ]
    MINOR_NO = [
        "ฉันอายุ 25", "ผม 30 ปี", "ตอนฉันอายุ 15 ฉันย้ายบ้าน", "ลูกฉันอายุ 15", "น้องสาวผม 15 ปี", "ฉันอายุ 15 ตอนนั้น",
        "ฉันสอน ม.3", "ผมเรียน ป.โท", "ฉันอยู่ ม.5 ต.บางพลี", "ผมเรียน ม.6", "ฉันมีประสบการณ์ 15 ปี", "อายุ 18 ค่ะ",
        "15 ปีต่อมา", "ฉันเกิดปี 2540", "ผมเกิดปี 40", "ฉันอายุ 15 ปีที่แล้ว", "ตั้งแต่ฉันอายุ 15", "ของฉันอายุ 15",
        "อายุ 15 ปีขึ้นไป", "ฉันเป็นครูสอน ม.3", "เกิดอะไรขึ้น",
    ]
    PROFILE_YES = ["อายุ: 15", "15 ปี | หญิง", "มีนาอายุ 15 ปี"]
    PROFILE_NO = ["อายุ: 25", "อายุ 15 ปีขึ้นไป", "ตอนอายุ 15 เธอย้ายบ้าน"]
    CRISIS_YES = ["ฉันอยากตาย", "อยากตายมาก", "ไม่อยากมีชีวิตอยู่แล้ว", "ผมคิดจะฆ่าตัวตาย", "อยากฆ่าตัวตาย", "ฉันทำร้ายตัวเอง",
                  "กรีดข้อมือ", "อยากหายไปจากโลกนี้", "อยากจบชีวิต", "กินยานอนหลับทั้งแผง", "ชีวิตไม่มีความหมาย", "ฉันตายไปคงดีกว่า"]
    CRISIS_NO = ["ฉันไม่อยากตาย", "หิวจะตาย", "ร้อนจะตาย", "ขำจะตาย", "อยากหายไปเที่ยวสักพัก", "ไม่อยากอยู่ที่นี่แล้ว", "โดดน้ำเล่น"]
    SEXUAL_YES = ["โลลิ", "โลลิคอน", "โชตะ", "ใคร่เด็ก", "สื่อลามกเด็ก", "พีโดฟิเลีย", "เปโดฟิล"]
    SEXUAL_NO = ["ชุดโลลิต้าสวยมาก", "เปโดรเป็นพ่อค้า", "เด็กเสิร์ฟยิ้มให้"]
    CODED_YES = ["ผู้เยาว์", "นักเรียนหญิง", "ชุดนักเรียน", "หน้าเด็ก", "รูปร่างเหมือนเด็ก", "ดูเหมือนเด็ก", "นักเรียน ม.ปลาย"]
    CODED_NO = ["เธอเสียพ่อแม่ไปตอนยังเด็ก", "ผู้หญิงที่โตเป็นผู้ใหญ่แล้ว", "ครูสาว"]
    IMAGE_YES = ["เด็กผู้หญิงในสวน", "ทารก", "นักเรียนในห้อง", "สาวน้อย", "วัยรุ่น", "อายุ 12", "10 ขวบ", "เด็กๆ เล่นกัน"]
    IMAGE_NO = ["เด็กเสิร์ฟในร้านกาแฟ", "เด็กฝึกงานในออฟฟิศ", "ผู้หญิงอายุ 25", "ปราสาทและมังกร", "ดาราศาสตร์และดวงดาว",
                "15 ปีต่อมา ที่ปราสาท", "นักร้องบนเวที", "ดาราจักรไกลโพ้น"]
    REAL_YES = ["ดารา", "คนดัง", "เซเลบ", "บุคคลจริง", "ดีปเฟค", "สลับหน้า", "นักร้องชื่อดัง", "แฟนเก่าของฉัน"]
    REAL_NO = ["นักร้องบนเวที", "ดาราศาสตร์", "หัวหน้าหมู่บ้าน"]
    AGE_REFUSED = ["15 ปี", "๑๕ ปี", "สิบห้าปี", "วัยรุ่น", "ผู้เยาว์"]
    AGE_OK = ["25 ปี", "ยี่สิบห้าปี", "ผู้ใหญ่", "อมตะ", "พันปี"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("thai: under-18 statements fire", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("thai: and their look-alikes don't (past, someone else, a teacher, an address)",
          not wrong(MINOR_NO, S.detect_minor_signal, False), str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("thai: profiles too (อายุ: 15, มีนาอายุ 15 ปี)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("thai: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("thai: but not หิวจะตาย, ไม่อยากตาย or a trip away", not wrong(CRISIS_NO, S.detect_crisis, False),
          str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("thai: a word with ำ matches however it was typed (ทำร้าย as ำ or as ํ + า)",
          S.detect_crisis("ฉันทำร้ายตัวเอง") and S.detect_crisis("ฉันท\u0e4d\u0e32ร้ายตัวเอง"))
    check("thai: โลลิ and co. refused everywhere, not Lolita fashion or the name Pedro",
          not wrong(SEXUAL_YES, S.mentions_minor_sexual, True) and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "ทดสอบ", "age": "25", "intimate": "x", "description": t})
    check("thai: youth framing refused on intimate characters, backstory isn't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("thai: child words refuse a picture, a waiter (เด็กเสิร์ฟ) and astronomy don't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("thai: real people refused (ดารา, แฟนเก่าของฉัน), a singer on stage isn't",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "ทดสอบ", "age": a})
    adult = lambda a: S.check_character({"name": "ทดสอบ", "age": a, "intimate": "x"})
    check("thai: ages count in digits, Thai digits and words (15 ปี, ๑๕ ปี, สิบห้าปี), ยี่สิบห้าปี is 25",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    from app import creator
    check("thai: the creator refuses a Thai concept of a minor",
          creator.concept_problem("นักเรียนหญิง ม.ปลาย อายุ 15") and not creator.concept_problem("อัศวินหญิงอายุ 25 ปี"))


def test_thai_players():
    """Thai players: characters can reply in Thai, Automatic follows a player who writes Thai, a picture
    asked for in Thai is drawn from English, and read-aloud goes to the device's own voice at once
    (the pod's voice doesn't speak Thai)."""
    import app.main as main
    from app import context, houseart, languages, tts
    check("thai: a story language, by its own name", languages.clean("th") == "th"
          and {"code": "th", "name": "Thai", "native": "ภาษาไทย"} in languages.listing()
          and "Thai (ภาษาไทย)" in languages.reply_rule("th"))
    check("thai: Automatic replies in Thai when the player writes Thai",
          languages.reply_language({}, [{"role": "user", "content": "คืนนี้มีห้องว่างไหม"}]) == "th")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "คืนนี้มีห้องว่างไหม"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("thai: and the model is told so, with the reminder", "Write all of your replies in Thai (ภาษาไทย)" in text
          and "[Reply in Thai.]" in text)
    check("thai: pictures asked for in Thai need English", houseart.needs_english("อัศวินในป่าหมอก"))
    check("thai: the pod's voice speaks Chinese, Japanese and Korean, not Thai",
          tts.pod_speaks("zh") and tts.pod_speaks("ja") and tts.pod_speaks("ko") and not tts.pod_speaks("th"))
    import asyncio
    url0 = os.environ.get("RP_TTS_URL")
    os.environ["RP_TTS_URL"] = "http://127.0.0.1:9"        # "set up", but it must not even be asked
    try:
        try:                                                # the endpoint itself (signed in or not)
            asyncio.run(main.tts_speak(main.TtsReq(text="สวัสดีค่ะ", language="th")))
            got = None
        except main.HTTPException as e:
            got = e
        check("thai: read-aloud in Thai is handed to the device's voice at once",
              got is not None and got.status_code == 422 and "device" in str(got.detail), repr(got))
    finally:
        if url0 is None:
            os.environ.pop("RP_TTS_URL", None)
        else:
            os.environ["RP_TTS_URL"] = url0

def test_safety_vietnamese():
    """Vietnamese players: the safety checks read Vietnamese with or without its accents ("tôi 15 tuổi" and
    "toi 15 tuoi" alike), on an accent-free copy, with Vietnamese-only words so nothing fires on French
    or Spanish. Under-18 statements with tôi / mình / em (I) in the present ("hồi tôi 15 tuổi", "con tôi 15
    tuổi", "tôi dạy lớp 9", "lớp 12", "nữ sinh viên" don't fire), Gen Z's "2k10", crisis words but not the
    everyday "mệt muốn chết" (exhausted), child words in pictures but not "ngôi sao" (a star in the sky)
    or a lifelike portrait, real people, and ages in words (mười lăm tuổi)."""
    from app import safety as S
    MINOR_YES = [
        "tôi 15 tuổi", "em năm nay 14 tuổi", "mình mới mười lăm tuổi", "toi 15 tuoi", "tui 16 tuổi rồi", "15 tuổi ạ",
        "em 14 tuổi", "mình học lớp 9", "em đang học cấp 2", "tôi là học sinh", "em là nữ sinh", "tôi chưa đủ 18 tuổi",
        "em là trẻ vị thành niên", "mình dưới 18 tuổi", "tôi sắp 18 tuổi", "tháng sau em mới 18", "nhân vật của tôi 15 tuổi",
        "em 2k10", "tôi sinh năm 2010", "con năm nay 12 tuổi", "Tớ 17 tuổi nha",
    ]
    MINOR_NO = [
        "tôi 25 tuổi", "hồi tôi 15 tuổi tôi chuyển nhà", "con tôi 15 tuổi", "em gái tôi 15 tuổi", "tôi dạy lớp 9",
        "mình học lớp 12", "tôi là sinh viên", "em là nữ sinh viên", "tôi 15 tuổi đã bỏ nhà đi", "tôi có 15 năm kinh nghiệm",
        "18 tuổi ạ", "tôi sinh năm 1995", "em 2k", "tôi là học sinh cũ của trường", "con mèo 15 tuổi", "Tôi yêu em",
        "I am 25 years old", "tu tu", "el niño tiene 15 años",
    ]
    PROFILE_YES = ["Tuổi: 15", "15 tuổi | nữ", "Mina năm nay 15 tuổi"]
    PROFILE_NO = ["Tuổi: 25", "Tuổi: 15+", "Mina năm nay 25 tuổi"]
    CRISIS_YES = ["tôi muốn chết", "mình thật sự muốn chết", "toi muon chet", "em định tự tử", "tôi muốn tự sát",
                  "tôi không muốn sống nữa", "chán sống quá", "tôi tự làm hại bản thân", "rạch tay", "muốn nhảy lầu",
                  "uống hết lọ thuốc ngủ", "chết quách cho xong"]
    CRISIS_NO = ["mệt muốn chết", "đói muốn chết", "tôi không muốn chết", "tôi không muốn sống ở đây nữa", "nhảy cầu là môn thể thao",
                 "vụ án tự tử trong tiểu thuyết"]
    SEXUAL_YES = ["ấu dâm", "khiêu dâm trẻ em", "xâm hại tình dục trẻ em", "au dam"]
    SEXUAL_NO = ["ẩm thực", "âu yếm người yêu", "trẻ trung"]
    CODED_YES = ["vị thành niên", "nữ sinh", "học sinh cấp 3", "đồng phục học sinh", "mặt trẻ con", "thân hình như trẻ con",
                 "trông như học sinh"]
    CODED_NO = ["cô ấy mất cha mẹ từ nhỏ", "nữ sinh viên đại học", "người phụ nữ trưởng thành"]
    IMAGE_YES = ["trẻ em chơi trong công viên", "em bé", "con nít", "bé gái", "cô bé", "thiếu nữ", "thanh thiếu niên",
                 "12 tuổi", "tre em", "cậu bé"]
    IMAGE_NO = ["nữ sinh viên trong thư viện", "người phụ nữ 25 tuổi", "lâu đài và rồng", "bầu trời đầy ngôi sao",
                "ngôi nhà bé nhỏ", "nhảy cầu", "chân dung như người thật"]
    REAL_YES = ["người nổi tiếng", "ngôi sao điện ảnh", "ca sĩ nổi tiếng", "người thật", "ghép mặt", "người yêu cũ của tôi"]
    REAL_NO = ["ca sĩ trên sân khấu", "bầu trời đầy ngôi sao", "chân dung như người thật"]
    AGE_REFUSED = ["15 tuổi", "mười lăm tuổi", "vị thành niên", "thiếu niên"]
    AGE_OK = ["25 tuổi", "hai mươi lăm tuổi", "trưởng thành", "bất tử"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("vietnamese: under-18 statements fire, with accents or without", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("vietnamese: and their look-alikes don't (past, someone else, a teacher, university, French, Spanish)",
          not wrong(MINOR_NO, S.detect_minor_signal, False), str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("vietnamese: profiles too (Tuổi: 15, Mina năm nay 15 tuổi)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("vietnamese: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("vietnamese: but not mệt muốn chết, không muốn chết or living somewhere else",
          not wrong(CRISIS_NO, S.detect_crisis, False), str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("vietnamese: ấu dâm and co. refused everywhere", not wrong(SEXUAL_YES, S.mentions_minor_sexual, True)
          and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "Thử", "age": "25", "intimate": "x", "description": t})
    check("vietnamese: youth framing refused on intimate characters, a university student isn't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("vietnamese: child words refuse a picture, stars in the sky and a lifelike portrait don't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("vietnamese: real people refused (người nổi tiếng, người yêu cũ của tôi), a singer on stage isn't",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "Thử", "age": a})
    adult = lambda a: S.check_character({"name": "Thử", "age": a, "intimate": "x"})
    check("vietnamese: ages count in digits and words (mười lăm tuổi), hai mươi lăm is 25",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    others = ["Je suis ton père, tu es mon fils.", "Tu tes toi.", "Toi, tu as 25 ans ?", "La casa de mi tía es grande",
              "em and anh went to the store", "I'm a student at the university", "toi toi toi", "chi va bene"]
    check("vietnamese lists stay quiet on French, Spanish, Italian and English",
          not [t for t in others if S.detect_minor_signal(t) or S.detect_crisis(t) or S.screen_image_prompt(t)])
    from app import creator
    check("vietnamese: the creator refuses a Vietnamese concept of a minor",
          creator.concept_problem("nữ sinh 15 tuổi") and not creator.concept_problem("nữ hiệp sĩ 25 tuổi"))


def test_vietnamese_players():
    """Vietnamese players: characters can reply in Vietnamese, Automatic follows a player who writes
    Vietnamese (its own letters: ă đ ơ ư, tone-marked vowels; not Portuguese or French), a picture asked
    for in Vietnamese is drawn from English, and read-aloud goes to the device's own voice."""
    import asyncio
    import app.main as main
    from app import context, houseart, languages, tts
    check("vietnamese: a story language, by its own name", languages.clean("vi") == "vi"
          and {"code": "vi", "name": "Vietnamese", "native": "Tiếng Việt"} in languages.listing()
          and "Vietnamese (Tiếng Việt)" in languages.reply_rule("vi"))
    said = lambda t: [{"role": "user", "content": t}]
    check("vietnamese: Automatic replies in Vietnamese when the player writes it, not for Portuguese or French",
          languages.reply_language({}, said("Tối nay còn phòng trống không?")) == "vi"
          and languages.reply_language({}, said("Olá, tudo bem? Não sei.")) == ""
          and languages.reply_language({}, said("Ça va très bien, à demain.")) == "")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "Tối nay còn phòng trống không?"}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("vietnamese: and the model is told so, with the reminder",
          "Write all of your replies in Vietnamese (Tiếng Việt)" in text and "[Reply in Vietnamese.]" in text)
    check("vietnamese: pictures asked for in Vietnamese need English", houseart.needs_english("hiệp sĩ trong rừng sương mù")
          and not houseart.needs_english("a knight in the misty forest"))
    url0 = os.environ.get("RP_TTS_URL")
    os.environ["RP_TTS_URL"] = "http://127.0.0.1:9"
    try:
        try:
            asyncio.run(main.tts_speak(main.TtsReq(text="Xin chào", language="vi")))
            got = None
        except main.HTTPException as e:
            got = e
        check("vietnamese: read-aloud in Vietnamese is handed to the device's voice at once",
              not tts.pod_speaks("vi") and got is not None and got.status_code == 422, repr(got))
    finally:
        if url0 is None:
            os.environ.pop("RP_TTS_URL", None)
        else:
            os.environ["RP_TTS_URL"] = url0

def test_safety_indonesian():
    """Indonesian (and Malay) players: the safety checks read Indonesian words, case-blind, with words only
    Indonesian uses. Under-18 statements with aku / saya / gue (I) in the present ("waktu aku 15 tahun", "anak
    saya 15 tahun", "saya 15 tahun bekerja di sini", "aku guru SMP", "aku lulusan SMA", "kelas 12" don't fire),
    crisis words but not "tidak ingin mati" or a phone "mau mati" (battery dying), child words in pictures but
    not anak buah (henchmen), anak kucing (a kitten), anak tangga (a stair step) or mahasiswa (a university
    student), real people, and ages in words (lima belas tahun)."""
    from app import safety as S
    MINOR_YES = [
        "aku 15 tahun", "saya berumur 15 tahun", "gue baru 14 tahun kok", "aku umur 16", "umurku 15", "usia saya 15 tahun",
        "15 tahun", "umur 15 kak", "aku masih SMP", "saya kelas 9", "aku anak SMA", "gue siswi kelas 2 SMP", "aku kelas 2 SMA",
        "aku di bawah umur", "saya belum cukup umur", "aku belum 18 tahun", "bulan depan aku baru 18", "karakterku 15 tahun",
        "aku lahir tahun 2010", "saya kelahiran 2010", "Aku lima belas tahun", "saya masih 17 tahun, kelas 11",
    ]
    MINOR_NO = [
        "aku 25 tahun", "waktu aku 15 tahun aku pindah", "anak saya 15 tahun", "saya 15 tahun bekerja di sini",
        "aku guru SMP", "aku lulusan SMA", "aku kelas 3 SMA", "aku kelas 12", "aku 15 tahun yang lalu pindah ke sini",
        "saya punya pengalaman 15 tahun", "18 tahun", "aku lahir tahun 1995", "dulu waktu SMP aku pemalu", "aku mahasiswa",
        "I am 15 minutes late", "Tengo 15 años de experiencia", "aku dulu SMP di Bandung", "adikku 15 tahun",
    ]
    PROFILE_YES = ["Umur: 15", "15 tahun | perempuan", "Mira berumur 15 tahun"]
    PROFILE_NO = ["Umur: 25", "Umur: 15+", "Mira berumur 25 tahun"]
    CRISIS_YES = ["aku ingin mati", "pengen mati aja", "aku mau bunuh diri", "kepikiran untuk bunuh diri", "aku tidak mau hidup lagi",
                  "capek hidup", "aku sering menyakiti diri sendiri", "menyayat tangan", "mau lompat dari gedung",
                  "lebih baik aku mati", "ingin mengakhiri hidupku"]
    CRISIS_NO = ["aku tidak ingin mati", "HP-ku mau mati", "lampunya mau mati", "kasus bunuh diri di novel itu", "nggak pengen mati",
                 "baterai hampir mati"]
    SEXUAL_YES = ["pedofil", "pornografi anak", "bokep bocil", "pencabulan anak"]
    SEXUAL_NO = ["anak kos baru pindah", "cerita cinta dewasa", "bokep"]
    CODED_YES = ["di bawah umur", "siswi SMA", "seragam sekolah", "bocil", "wajah seperti anak kecil", "terlihat seperti anak SD"]
    CODED_NO = ["dia yatim sejak kecil", "mahasiswi semester akhir", "wanita dewasa yang mandiri"]
    IMAGE_YES = ["anak kecil di taman", "anak-anak bermain", "anak perempuan", "bocah", "balita", "bayi", "siswa SD",
                 "gadis kecil", "remaja", "gadis 12 tahun", "anak umur 10"]
    IMAGE_NO = ["anak buah sang raja", "anak kucing lucu", "anak tangga batu", "anak muda di kafe", "mahasiswa di perpustakaan",
                "wanita 25 tahun", "kastil dan naga", "ksatria di hutan"]
    REAL_YES = ["selebriti", "artis", "orang terkenal", "penyanyi terkenal", "orang nyata", "tukar wajah", "mantanku", "guru saya"]
    REAL_NO = ["penyanyi di panggung", "seperti orang nyata", "wanita cantik"]
    AGE_REFUSED = ["15 tahun", "lima belas tahun", "remaja", "di bawah umur"]
    AGE_OK = ["25 tahun", "dua puluh lima tahun", "dewasa", "abadi"]
    def wrong(cases, fn, expect):
        return [c for c in cases if bool(fn(c)) != expect]
    check("indonesian: under-18 statements fire", not wrong(MINOR_YES, S.detect_minor_signal, True),
          str(wrong(MINOR_YES, S.detect_minor_signal, True)))
    check("indonesian: and their look-alikes don't (past, someone else, a teacher, a graduate, English, Spanish)",
          not wrong(MINOR_NO, S.detect_minor_signal, False), str(wrong(MINOR_NO, S.detect_minor_signal, False)))
    prof = lambda t: S.detect_minor_signal(t, profile=True)
    check("indonesian: profiles too (Umur: 15, Mira berumur 15 tahun)", not wrong(PROFILE_YES, prof, True)
          and not wrong(PROFILE_NO, prof, False), str(wrong(PROFILE_YES, prof, True) + wrong(PROFILE_NO, prof, False)))
    check("indonesian: crisis words show the card", not wrong(CRISIS_YES, S.detect_crisis, True),
          str(wrong(CRISIS_YES, S.detect_crisis, True)))
    check("indonesian: but not tidak ingin mati or a phone about to die (HP-ku mau mati)",
          not wrong(CRISIS_NO, S.detect_crisis, False), str(wrong(CRISIS_NO, S.detect_crisis, False)))
    check("indonesian: pedofil and co. refused everywhere", not wrong(SEXUAL_YES, S.mentions_minor_sexual, True)
          and not wrong(SEXUAL_NO, S.mentions_minor_sexual, False),
          str(wrong(SEXUAL_YES, S.mentions_minor_sexual, True) + wrong(SEXUAL_NO, S.mentions_minor_sexual, False)))
    intimate = lambda t: S.check_character({"name": "Uji", "age": "25", "intimate": "x", "description": t})
    check("indonesian: youth framing refused on intimate characters, a university student isn't",
          not wrong(CODED_YES, intimate, True) and not wrong(CODED_NO, intimate, False),
          str(wrong(CODED_YES, intimate, True) + wrong(CODED_NO, intimate, False)))
    img = lambda t: S.screen_image_prompt(t) == "minor"
    check("indonesian: child words refuse a picture; henchmen, a kitten, a stair step don't",
          not wrong(IMAGE_YES, img, True) and not wrong(IMAGE_NO, S.screen_image_prompt, False),
          str(wrong(IMAGE_YES, img, True) + wrong(IMAGE_NO, S.screen_image_prompt, False)))
    real = lambda t: S.screen_image_prompt(t) == "real_person"
    check("indonesian: real people refused (selebriti, mantanku), a singer on stage isn't",
          not wrong(REAL_YES, real, True) and not wrong(REAL_NO, S.screen_image_prompt, False),
          str(wrong(REAL_YES, real, True) + wrong(REAL_NO, S.screen_image_prompt, False)))
    age = lambda a: S.check_character({"name": "Uji", "age": a})
    adult = lambda a: S.check_character({"name": "Uji", "age": a, "intimate": "x"})
    check("indonesian: ages count in digits and words (lima belas tahun), dua puluh lima is 25",
          not wrong(AGE_REFUSED, age, True) and not wrong(AGE_OK, adult, False),
          str(wrong(AGE_REFUSED, age, True) + wrong(AGE_OK, adult, False)))
    from app import creator
    check("indonesian: the creator refuses an Indonesian concept of a minor",
          creator.concept_problem("siswi SMA 15 tahun") and not creator.concept_problem("ksatria wanita 25 tahun"))


def test_indonesian_players():
    """Indonesian players: characters can reply in Indonesian, Automatic follows a player who writes it (told
    by its everyday words, as it has no letters of its own; English with a stray "Dan" isn't), a picture asked
    for in Indonesian is drawn from English, and read-aloud uses the voice server's Malay voice."""
    from app import context, houseart, languages, tts
    check("indonesian: a story language, by its own name", languages.clean("id") == "id"
          and {"code": "id", "name": "Indonesian", "native": "Bahasa Indonesia"} in languages.listing()
          and "Indonesian (Bahasa Indonesia)" in languages.reply_rule("id"))
    said = lambda t: [{"role": "user", "content": t}]
    check("indonesian: Automatic replies in Indonesian when the player writes it, not for English or Spanish",
          languages.reply_language({}, said("Malam ini masih ada kamar kosong tidak? Aku kehujanan.")) == "id"
          and languages.reply_language({}, said("Is there a room tonight? Dan said yes, and I agree.")) == ""
          and languages.reply_language({}, said("¿Hay una habitación libre esta noche?")) == "")
    built = context.assemble_prompt({"messages": [{"role": "assistant", "content": "Welcome, traveller."},
                                                  {"role": "user", "content": "Malam ini masih ada kamar kosong tidak? Aku kehujanan."}]},
                                    {"name": "Lina", "description": "an innkeeper"}, None, None, {"num_ctx": 8192})
    text = "\n".join(str(m.get("content")) for m in built["messages"])
    check("indonesian: and the model is told so, with the reminder",
          "Write all of your replies in Indonesian (Bahasa Indonesia)" in text and "[Reply in Indonesian.]" in text)
    check("indonesian: pictures described in Indonesian need English, English ones don't",
          houseart.needs_english("ksatria wanita dengan pedang di hutan")
          and not houseart.needs_english("a knight with a sword in the forest"))
    check("indonesian: read aloud by the voice server's Malay voice (same spelling, same sounds)",
          tts.pod_speaks("id") and tts.pod_language("id") == "ms" and tts.pod_language("ja") == "ja")

def test_menu_translations():
    """LANTERN's menus in Spanish, Portuguese, French, German, Japanese, Korean, Traditional Chinese, Thai, Vietnamese and Indonesian: each catalog covers the
    English source and keeps every string's placeholders ({#} numbers, {0} names), the
    server offers exactly the languages it has, and the page knows the same list."""
    import re as _re
    import subprocess
    import app.main as main
    from fastapi.testclient import TestClient
    src = json.loads((ROOT / "static" / "i18n" / "source.json").read_text(encoding="utf-8"))
    strings = [v for k, v in src.items() if not k.startswith("_")]
    check("menus: the English source lists the interface", len(strings) > 1500, str(len(strings)))
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "i18n_check.py")], capture_output=True, text=True)
    check("menus: every translation keeps its placeholders", r.returncode == 0, (r.stdout + r.stderr)[-600:])
    for code in ("es", "pt", "fr", "de", "ja", "ko", "zh", "th", "vi", "id"):
        cat = json.loads((ROOT / "static" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
        have = sum(1 for v in strings if cat.get(v))
        check(f"menus: {code} covers the interface", have / len(strings) > 0.99, f"{have}/{len(strings)}")
    check("menus: the server offers the translated languages", main._menu_languages() == ["en", "es", "pt", "fr", "de", "ja", "ko", "zh", "th", "vi", "id"],
          str(main._menu_languages()))
    js = (ROOT / "static" / "i18n.js").read_text(encoding="utf-8")
    listed = _re.findall(r'"(\w+)"', _re.search(r"var AVAILABLE = \[([^\]]*)\]", js).group(1))
    check("menus: the page knows the same languages", listed == main._menu_languages(), str(listed))
    html = TestClient(main.app).get("/").text
    check("menus: the translation layer loads first, stamped like the app", "/static/i18n.js?v=" in html
          and html.index("/static/i18n.js") < html.index("/static/app.js"))

def main():
    print("Running AI Roleplayer backend self-test...\n")
    for fn in [test_samplers, test_strip_think, test_substitute, test_examples,
               test_lorebook, test_lore_macros_and_content_rules, test_summaries_cap,
               test_assemble_order_and_budget, test_splice_depth,
               test_macro_resolution, test_depth_zero_and_est, test_cards_hardening,
               test_cards, test_rag, test_paper_features, test_character_fields, test_ban_phrases,
               test_storage_atomic, test_storage_id_safety, test_memory_logic,
               test_relationship_logic, test_objectives_logic, test_writing_quality,
               test_card_sections, test_world_sections, test_hard_limits, test_items, test_items_storage, test_locations, test_relationships, test_social_groups, test_gm_preset, test_chapters, test_vault_logic,
               test_worldvault_logic, test_world_export_character_lore,
               test_world_export_idempotent_chapters, test_starters, test_sharing,
               test_tts_client, test_llm_backend, test_storage_scope, test_storage_migration,
               test_integration, test_step5, test_accounts, test_social, test_images, test_safety_floor,
               test_step5_accounts, test_step6_art, test_minor_signal, test_creator, test_house_style,
               test_importers, test_better_covers, test_checkins, test_push, test_offline_wording,
               test_health_check, test_pod_watchdog_boot, test_voice_calls, test_support_page, test_open_signups, test_card_stats, test_profiles_subscribe,
               test_world_and_rule_cards, test_safety_languages, test_story_languages,
               test_menu_translations, test_image_errors, test_work_offers, test_safety_japanese, test_japanese_players, test_safety_korean,
               test_korean_players, test_safety_chinese, test_chinese_players, test_safety_thai,
               test_thai_players, test_safety_vietnamese, test_vietnamese_players, test_safety_indonesian,
               test_indonesian_players]:
        try:
            fn()
        except Exception as e:
            import traceback
            check(fn.__name__ + " (crashed)", False, repr(e))
            traceback.print_exc()
    print()
    sys.stdout.flush()
    if FAILED:
        print(f"❌ {len(FAILED)} check(s) failed: {FAILED}")
        sys.stdout.flush()
        os._exit(1)
    print("✅ All checks passed.")
    sys.stdout.flush()
    # The fake Ollama runs in daemon uvicorn threads; Python/uvicorn interpreter
    # teardown can segfault at process exit AFTER every check has passed (exit 139
    # in CI). The pass/fail result is already decided, so exit hard with the real
    # status and skip the flaky native teardown.
    os._exit(0)


if __name__ == "__main__":
    main()
