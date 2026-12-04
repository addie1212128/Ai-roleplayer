# 🏮 LANTERN — AI Roleplay Companion

*Stories that remember you.*

A roleplay / story bot that runs **entirely on your own computer**. The AI
"brain" is a local model served by [Ollama](https://ollama.com) — nothing you
type ever leaves your machine. You play through characters in a candlelit,
purple-dark web app (a home **hub**, then an immersive chat), with a real prompt
engine behind it: lorebooks, long-term memory, personas, swipes, and Tavern
character-card import.

![local](https://img.shields.io/badge/runs-100%25%20locally-8b6cff) ![no api key](https://img.shields.io/badge/no%20API%20key-needed-6c8bff)

---

## What it does

- 🏠 **Home hub** — a dashboard landing screen with your stats, **Continue your
  story** cards to resume where you left off, and character tiles to launch from.
  The 🏠 button returns you here any time.
- 🎭 **Characters** — name, personality, scenario, greeting, plus advanced
  fields (example dialogue, system-prompt override, post-history instructions,
  narrative voice, alternate greetings). Ships with three examples; create or
  import your own. Give them **avatar images** (or emoji).
- 👥 **Group scenes** — put two or more characters in one story. A character
  replies automatically on your turn (mention a name to direct it), or tap a
  character to make them speak. Each reply is labelled with who's talking.
- 🧠 **Real memory** — a durable **memory bank** the bot keeps and reuses (per
  story *and* per character, so a character remembers you across scenes),
  **auto-captured** as you play or curated by hand; plus a keyword **lorebook**,
  **rolling summarization** of older events, a floating **author's note**, and
  automatic **semantic recall (RAG)** via local embeddings — long stories stay
  coherent instead of goldfish-ing.
- 💬 **Immersive streaming** — in-character replies that type out live, actions
  in *italics*, with a scope-controlled prompt that stops the model speaking for
  you or breaking character. Optional **text-to-speech** reads replies aloud.
- ✍️ **Writing-quality controls** — pick a **writing style** (cinematic, noir,
  purple prose, terse, literary, pulp, comedic, poetic), a **reply length**, and
  a dynamic **anti-repetition** nudge that keeps the AI from opening every reply
  the same way — all per story.
- 🔄 **Full control of each reply** — **swipe** for alternates, **regenerate**,
  **guided regenerate** (redo a reply with a one-off note like "shorter, angrier"),
  **continue**, **edit** any message, **copy** it, or **delete from** a point.
- 🌿 **Branches** — save the current story as a named timeline, keep playing, then
  restore any branch to explore a different path. Restoring auto-saves your live
  timeline first, so it's always reversible.
- 💗 **Living relationships** — the character's regard for you (an **affinity**
  meter and a status label that grows from "wary allies" toward "old friends")
  and their **mood** drift on their own with how scenes play out, feed back into
  how they treat you, and are yours to nudge by hand from a badge above the composer.
- 🎯 **Objectives** — give a story goals ("escape the city before dawn"); active
  ones steer the scene, and the bot **marks them done or failed on its own** as
  they resolve (or set the status yourself). The plot layer alongside memory & mood.
- 🗂️ **Organize your library** — **tag** stories and filter the sidebar by tag,
  **pin** favorite stories and characters to the top, and **search** by name.
- 🖼️ **Scene backgrounds** — set a per-story backdrop image that sits behind the
  chat (with an automatic readability scrim) for extra atmosphere.
- 🪄 **AI assists** — **impersonate** (let the model draft *your* next line when
  you're stuck), **✨ generate a character** from a one-line concept, a
  **light/dark theme**, **story search**, and **keyboard shortcuts** (press `?`).
- 🧑 **Personas** — tell the AI who *you* are for better, more personal replies.
- 🧩 **Deep character cards** — beyond the basics, give a character structured
  **worldbuilding / GM sections** (setting, rules, other characters & NPCs, an
  intimate profile, how they see you) that drop into the prompt as labelled
  blocks — ideal for a game-master or sandbox-RPG character.
- 📥 **Import community characters** — load Tavern / SillyTavern **V2 & V3 cards**
  (`.json` or `.png`), so thousands of existing characters just work. Export too.
- 💾 **Export & backup** — download any story (JSON to re-import, or a readable
  **Markdown transcript** to keep/share), or grab a one-click zip of *all* your
  data so a lost machine never loses your saves.
- 📓 **Save chapters → Obsidian** — snapshot a session to an **Obsidian-friendly
  Markdown note** (YAML frontmatter + established facts + objectives + the full
  transcript) with the 📓 button, or auto-export every story each morning. Point
  the output straight at your vault with `RP_CHAPTERS_DIR` to build a world from
  your play. See [Saving chapters](#saving-chapters-for-obsidian).
- 🔮 **World memory (read your Obsidian vault back in)** — point `RP_VAULT_DIR` at
  a vault of lore, characters, places and past chapters, and the bot **semantically
  retrieves the notes most relevant to the current scene** and weaves them in as
  `[From your world notes]`. The loop closes: chapters you *write out* become
  memory you *read back*. Re-index any time from **Settings → World memory**, or
  toggle it per story. Dormant until `RP_VAULT_DIR` is set.
- 🖼️ **Hub banner image** — give the home hub a personal **hero/banner image**
  (the 🖼 button on the hub) to set the mood of your world.
- 🎚️ **Per-model tuned settings** — sensible sampler presets per model, a
  creativity slider, context size, reply length, and an advanced panel. **Save
  your own named sampler presets**, give each **character its own default
  creativity/length**, and ban clichés with a per-story **anti-slop phrase list**.
- 📊 **Live context meter** — see exactly how much of the model's memory you're
  using, so you know when to start a fresh scene.

Everything is stored as plain JSON under `data/`, fully local and private.

---

## Setup (one time)

### 1. Install Ollama — the AI engine
Download from **<https://ollama.com/download>** and install. It runs in the
background and uses your GPU automatically.

### 2. Get your model
The app runs **one model: `my-roleplayer`** — your own fine-tune (build it in
[TRAINING.md](TRAINING.md)). Pick the **base** you'll fine-tune it from by your VRAM:

| Your GPU VRAM | Base model | Command |
|---|---|---|
| 8 GB | Dolphin-Mistral 7B | `ollama pull dolphin-mistral` |
| **12 GB** | **Mistral-Nemo 12B** *(the recommended base)* | `ollama pull mistral-nemo` |
| 12–16 GB | Mag-Mell 12B *(RP-tuned)* | `ollama run hf.co/mradermacher/MN-12B-Mag-Mell-R1-GGUF:Q4_K_M` |
| 16 GB | Gemma 3 12B | `ollama pull gemma3:12b-it-qat` |
| 24 GB | Cydonia 24B *(companion-grade)* | `ollama pull hf.co/bartowski/TheDrummer_Cydonia-24B-v4.3-GGUF:Q5_K_M` |

> **Not fine-tuning yet?** Point the app at a stock model instead — name a copy
> `my-roleplayer` (`ollama cp mistral-nemo my-roleplayer`) or set `RP_MODEL=<name>`.
> Bigger = more coherent, needs more VRAM; the app auto-applies a good sampler preset per model.

> 🧠 **Want your *own* model?** You can fine-tune an open base model into a
> custom roleplay (and optionally teaching) brain that plugs right back into
> this app via Ollama. See **[TRAINING.md](TRAINING.md)** for the full,
> honest build plan — base models, datasets, cost, and the GGUF export steps.

### 3. Install Python
If you don't have it: **<https://www.python.org/downloads/>** (3.10+). On
Windows, tick **"Add Python to PATH"** during install.

---

## Run it

**Windows:** double-click **`start.bat`**
**macOS / Linux:** `./start.sh`
**Manual (any OS):** `pip install -r requirements.txt && python run.py`

Your browser opens at **<http://localhost:8000>**. Pick a character and play.

> **Playing from another device (phone, couch)?** By default the app binds to
> `127.0.0.1` (this machine only). If you set `HOST=0.0.0.0` to reach it over
> your Wi-Fi, the API would otherwise be open to everyone on the network with
> **no login** — so `run.py` automatically generates a one-time access **token**
> and prints a URL with it. Open that exact URL; keep the token private. (If you
> launch `uvicorn` directly instead of `run.py`, set `RP_TOKEN=<something>`
> yourself before binding beyond loopback.)

### Model backend — your own model (default), local or hosted
LANTERN runs **your own model via Ollama** — that's the default, nothing to
configure. `OLLAMA_URL` (default `http://localhost:11434`) is the one lever: point
it at wherever your model lives. The bot is also **pinned to one model** via
`RP_MODEL` (default `my-roleplayer`): every story uses it and the picker can't switch
away — exactly what you want when testers share your single model. Set `RP_MODEL=`
(empty) to unlock and let each story pick any installed model.

**Hosting with your own model (the hybrid).** A cheap web host has no GPU, so the
hosted site forwards generation to *your* Ollama — reached over a **secured tunnel**
(Tailscale or a Cloudflare Tunnel), never exposed open to the internet. Point
`OLLAMA_URL` at the tunnel and add an auth header so only your site can call it:

| Variable | Default | What it does |
|---|---|---|
| `OLLAMA_URL` | `http://localhost:11434` | Where your Ollama (your model) lives — local, a Tailscale IP, or a tunnel URL. |
| `RP_MODEL` | `my-roleplayer` | The one model the bot is pinned to (server-authoritative — testers can't switch). Empty = let each story pick any installed model. |
| `RP_OLLAMA_API_KEY` | — | Sent as `Authorization: Bearer <key>` — for a tunnel that checks a token. |
| `RP_OLLAMA_HEADERS` | — | Extra `Name: Value` headers (comma/newline-separated), e.g. Cloudflare Access service tokens. |

```powershell
# hosted site -> your own model over a secured tunnel
$env:OLLAMA_URL = "https://my-ollama.example.com"
$env:RP_OLLAMA_API_KEY = "a-long-random-token"   # your tunnel checks this
python run.py
```

**Alternative — a cloud API** (only if you'd rather *not* run your own model):
set `RP_MODEL_BACKEND=openai` and point `RP_OPENAI_BASE_URL` / `RP_OPENAI_API_KEY`
at any OpenAI-compatible endpoint ([OpenRouter](https://openrouter.ai), vanilla
OpenAI, or your own vLLM). `RP_EMBED_BACKEND=ollama` keeps embeddings on your model
while chat is elsewhere; `RP_MONTHLY_TOKEN_CAP` is an **approximate** monthly cutoff
— once this month's *recorded* usage reaches it, new chat **and** embedding requests
are refused (a call admitted below the cutoff can still take usage past it).
Streaming chat records an estimated prompt allowance and the requested output
limit up front, then replaces them with the provider's final counts. If the provider
does not report usage, the estimate stays charged unless the provider clearly
rejected the request. `RP_OPENAI_SEND_EXTRA_SAMPLERS=0` drops `top_k`/`min_p` for strict OpenAI.

`GET /api/llm_status` shows the live backend and this month's token usage. When a
cloud backend is used, what leaves your server is the **prompt** (and, if the embed
backend is also cloud, your **vault note text** for indexing) — i.e. your own
story/world content, which may contain whatever personal detail you wrote into it,
so treat it as data shared with that provider. The only metadata LANTERN *adds* is a
generic `X-Title: LANTERN` header; it attaches no account identity of its own — no
username, email, or project name.

### Accounts & isolation (multi-user, for hosting)
By default LANTERN is single-user (optionally gated by one shared `RP_TOKEN`). Set
**`LANTERN_ACCOUNTS=1`** to turn it into a **multi-tenant** app: everyone signs in,
and each person's characters, stories, memories and worlds are **fully isolated**
under `data/users/<id>/`.

| Variable | Default | What it does |
|---|---|---|
| `LANTERN_ACCOUNTS` | off | `1` enables accounts (login required for the API). |
| `LANTERN_ADMIN` | — | If set, the first signup **must** use this username to become admin; otherwise the first account is admin automatically. |
| `LANTERN_SECURE_COOKIES` | off | Set `1` in production (behind HTTPS) so the session cookie is `Secure`. |
| `RP_RATE_LIMIT` | `0` (off) | Max chat messages per minute **per account**, so one tester can't hammer your model. |

- **Bootstrap:** the first account is the **admin**; everyone after needs a
  single-use **invite code** (admin mints them with the 🎟️ button / `POST /api/invites`).
- **Sign-up** asks for a username, password (8+ chars), invite code, and an 18+
  confirmation. Passwords are pbkdf2-hashed; sessions are server-side, httpOnly cookies.
- The admin gets a 🛠️ **dashboard** (sidebar) to see every tester with their story
  counts, **suspend/unsuspend** accounts (killing their sessions), **peek read-only**
  into any tester's world, and mint/revoke invite codes. Intimate content is **off
  per account** by default.

This is the foundation for the hosted platform — see
[`docs/PHASE_1_PLAN.md`](docs/PHASE_1_PLAN.md) for the full multi-tenant rollout
and **[`deploy/README.md`](deploy/README.md)** for the copy-paste deploy guide
(VPS + Tailscale to your own model, Caddy HTTPS, Syncthing vault sync).

---

## How to play

1. **Pick a character** on the left to start a story (**✎** edits, **+** creates,
   **⬇** imports a card).
2. **Type an action or dialogue** and press **Enter**. Write in-character, e.g.
   *"I sit by the fire and order an ale."*
3. Hover any reply for controls: **‹ 1/2 ›** swipe to a different version (the
   **›** at the end generates a new one), **↻** regenerate, **🎬** guided
   regenerate (give a note), **↳** continue, **📋** copy, **✎** edit, **🗑**
   delete from here.
4. **⚙ Settings** (per story): model, persona, **tags** (to group & filter),
   a **scene background** image, creativity, context size, reply length, advanced
   samplers, saveable **sampler presets**, and a **banned words & phrases** list
   to kill clichés. Click a story's **☆** (or a character's) to **pin** it to the top.
5. The **author's note** bar above the composer is a private nudge to steer tone
   or what happens next — it's injected near the end of the prompt for max effect.
   The **💗 relationship badge** in that bar shows how the character feels about you
   right now; it drifts as you play (toggle in Settings) and you can click it to set
   the affinity and status by hand.
6. **🧠 Memories** (header) shows what the bot remembers — add/edit/pin facts for
   this story, or lasting ones the character carries into every story. With
   auto-memory on (Settings, default), it fills this in for you as you play.
   **🎯 Objectives** (header) tracks the story's goals; the bot marks them done or
   failed as it resolves them, or click a goal's circle to set its status yourself.
7. **🌿 Branches** (header) save and restore alternate timelines; **⌨️** (or `?`)
   lists keyboard shortcuts (`←/→` swap versions, `R` regenerate, `G` guided,
   `C` composer, `M` memories, `O` objectives, `B` branches, `,` settings,
   `Esc` close a dialog).

### Tips for a smart, immersive bot
- **The context size matters most.** The app defaults to 16K; raise it (Settings)
  for longer memory if your GPU has the VRAM, lower it if replies are slow.
- **Write a rich greeting.** The model copies its length, tone, and formatting —
  a short dry greeting yields short dry replies.
- **Add example dialogue** (advanced character field) to lock in a voice.
- **Use a lorebook** for world facts: they only enter the prompt when a keyword
  appears, so the bot "knows" a huge world without wasting memory every turn.
- **Group scenes** (👥 in the sidebar) shine with 2–3 characters; mention a name
  to pick who answers, or tap a character to make them speak.
- **Long-term memory (RAG)** is **always on** — it recalls the relevant earlier
  moments of a long story so the bot doesn't goldfish. Just pull the embedding model
  once (`ollama pull nomic-embed-text`) and it works; until then it quietly no-ops.

---

## How it works

```
Browser UI  ⇄  Python/FastAPI (localhost:8000)  ⇄  Ollama (localhost:11434)  ⇄  your GPU
```

The server assembles the prompt from typed components in a deliberate order
(system + character + persona → lorebook → summaries → budgeted history → author's
note & reminders near the end), streams the reply from Ollama, and owns story
persistence. See the exact prompt for any story at
`GET /api/debug/prompt?story_id=<id>`.

### Where your data lives
- `data/characters/`, `data/stories/`, `data/lorebooks/`, `data/personas/` — all
  local JSON, git-ignored.

### Saving chapters (for Obsidian)
Hit the **📓** button in the chat header to save the current session as a Markdown
note — YAML frontmatter (title, character, date, tags), your **established facts**,
**objectives** (as a task list), the **relationship**, and the full **transcript**.
It drops into `data/chapters/` by default. Environment variables (set before
`python run.py`):

| Variable | Default | What it does |
|---|---|---|
| `RP_CHAPTERS_DIR` | `data/chapters` | Where notes are written — **point it at your Obsidian vault** (e.g. `C:\Users\you\Vault\Roleplay`). |
| `RP_AUTO_CHAPTERS` | off | Set to `1` to auto-export **every** story once a day. |
| `RP_CHAPTERS_HOUR` | `8` | Hour (0–23, local time) the daily "morning save" runs. |

PowerShell example — write chapters straight into a vault and auto-save each morning:
```powershell
$env:RP_CHAPTERS_DIR = "$HOME\Documents\MyVault\Roleplay"
$env:RP_AUTO_CHAPTERS = "1"
python run.py
```
(The auto-save only runs while the app is running.)

### World memory — read your vault back in
Chapters you save *out* can be read *back* in as living memory. Point `RP_VAULT_DIR`
at a vault (or just at your `RP_CHAPTERS_DIR`) and the app indexes every `.md` note
with a local embedding model, then retrieves the passages most relevant to the
current scene and injects them as `[From your world notes]`.

| Variable | Default | What it does |
|---|---|---|
| `RP_VAULT_DIR` | *(unset → off)* | Folder of Markdown notes to read as shared **world memory**. |
| `RP_EMBED_MODEL` | `nomic-embed-text` | Local Ollama embedding model used to index the vault. Run `ollama pull nomic-embed-text` once. |

```powershell
$env:RP_VAULT_DIR = "$HOME\Documents\role-player-story-vault"   # your worldbuilding vault
python run.py
```
The vault indexes once at startup; press **Re-index** under **Settings → World memory**
after you edit notes, and toggle **Use world memory** per story. Reading is read-only —
LANTERN never changes notes it didn't create.

**Multi-tenant (accounts mode):** world memory is **per player** — each person's story
only draws from *their own* worlds (`Worlds/<username> - …/`), never another tester's.
A player's memory rebuilds automatically when they export a world (or hit Re-index), and
as admin you can seed a player's knowledge just by editing notes in their world folder.

### Export a world → your vault (Galaxy layout)
**Settings → World memory → 🌌 Export world** (or `POST /api/vault/export-world`)
writes your characters, lore and chapters into the vault as a self-contained
**"solar system"**:

```
role-player-story-vault/
  _Galaxy.md                 ← index of every world (the galaxy)
  Worlds/
    My World/
      _World.md              ← the "star": hub note linking everything below
      Characters/*.md        ← one note per character (with GM sections)
      Lore/*.md              ← lore entries from the story's lorebook
      Chapters/*.md          ← the session transcripts
```

Every note carries frontmatter + `[[wikilinks]]` back to its world hub, so
Obsidian's **graph** (built-in, or a galaxy plugin) clusters each world into its own
solar system, and `_Galaxy.md` links them all — ready to curate isolated worlds into
a larger game world. Pass `{"story_id": "…"}` to export just one story as its own
world, or omit it to gather every story into one world. **Obsidian setup walkthrough:
[`docs/OBSIDIAN_SETUP.md`](docs/OBSIDIAN_SETUP.md).**

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Red **"Can't reach Ollama"** banner | Install Ollama and make sure it's running (`ollama serve`). Click **retry**. |
| Model picker empty / "model not found" | Build your model — `ollama create my-roleplayer -f training/roleplay.Modelfile` ([TRAINING.md](TRAINING.md)) — or set `RP_MODEL` to a model you already have. |
| Replies are slow | Lower the context size (Settings), use a smaller model, or confirm Ollama is using your GPU. |
| Bot forgets / loses the plot | Raise context size, and lean on a **lorebook** + let summaries build. |
| Replies repeat themselves | In Settings, nudge `repeat_penalty` to ~1.08 (but keep it ≤1.1; some 24B models want 1.0). |
| Model "thinks" out loud in replies | Reasoning blocks (`<think>…</think>`) are stripped automatically. |
| `python` not found (Windows) | Reinstall Python with **"Add to PATH"**, or use `py`. |
| Port 8000 in use | `PORT=8080 python run.py`. |

> ⚠️ Imported community cards can contain instructions in their text that try to
> steer the model. Skim a card's description before playing — it's just text, not
> code, but it does shape behavior.

---

## Developing / testing

```bash
pip install -r requirements.txt
python tests/selftest.py      # backend logic + fake-Ollama integration (no real Ollama needed)
python tests/browser_test.py  # headless-browser UI test (needs: pip install playwright)
```

## Tech
- **Backend:** Python, FastAPI, httpx · **Frontend:** vanilla HTML/CSS/JS (no build)
- **Model runtime:** Ollama (local) · **Card format:** Tavern Character Card V2/V3
