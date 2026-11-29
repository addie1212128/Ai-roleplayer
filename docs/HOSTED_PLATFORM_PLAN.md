# LANTERN — Hosted Platform Plan

_A plan for turning LANTERN from a local app into a paid website where other
people build **isolated worlds** that feed your Obsidian vault and, eventually,
the larger world for the game you're building._

Status: **planning — nothing here is built yet.** Written so you can decide what
to pay for before any code or hosting is committed.

---

## 1. The vision (what we're actually building)

```
   Testers                 LANTERN (hosted site)              Your Obsidian vault
 ┌──────────┐   roleplay   ┌───────────────────────┐  export  ┌─────────────────────┐
 │ Tester A │ ───────────▶ │  isolated world  A    │ ───────▶ │ Worlds/A/  (system) │
 │ Tester B │ ───────────▶ │  isolated world  B    │ ───────▶ │ Worlds/B/  (system) │ ──▶ Galaxy view
 │ Tester C │ ───────────▶ │  isolated world  C    │ ───────▶ │ Worlds/C/  (system) │     (solar systems)
 └──────────┘              └───────────────────────┘          └─────────────────────┘
                                     ▲  you = admin: see every world          │
                                     └────────────────────────────────────────┘
                                          pull the best ideas into your game
```

- Each tester gets their **own isolated world** — they never see each other's stuff.
- Each world exports to your vault as **its own namespaced folder** (a "solar system").
- You're **admin**: you can see/browse every world and suspend any tester.
- End goal: curate those worlds, via the Obsidian **Galaxy plugin**, into the
  larger world system for your game.

Hard rule carried over from day one: **no grounding in / pulling from the Orbismo
world.** This platform is its own thing.

---

## 2. The one decision that drives cost: where the AI model runs

Hosting the *website* is cheap and easy (~$5–20/mo). The website is just Python +
a browser UI + some files. The expensive, architecture-defining part is **the AI
model**, because LANTERN today assumes the **Ollama running on your PC**, and a
cheap web host has **no GPU** — it physically cannot run your 12B model.

So "a website I pay for" splits into two bills: **host the app** (cheap) and
**run the model** (the real question). Three realistic ways to run the model:

**Decided: the model is YOUR OWN model** (`my-roleplayer`), not a cloud API. So the
real choice is just *where your model runs and how the hosted site reaches it*:

| Path | How it works | Rough monthly cost | Your exact tuned model? | Runs with your PC off? |
|---|---|---|---|---|
| **B. Hybrid** (your PC) | Paid site hosts the UI + all worlds; it **forwards generation to your Ollama** over a **secured tunnel** (Tailscale / Cloudflare Tunnel). | just the host: **~$5–20/mo** | ✅ Yes, exactly | ❌ No — your PC must be on when people play; one machine serves everyone |
| **C. Your model on a rented GPU** | Your GGUF runs on a GPU box *you* control (Ollama/vLLM); the site points at it. | **~$150–600+/mo** always-on (serverless GPU is cheaper but cold-starts) | ✅ Yes | ✅ Yes |
| ~~A. Cloud model API~~ | (A third-party hosted model — **not what you want**, left here only as the fallback if you ever change your mind.) | pay-per-message | No | ✅ Yes |

> 💡 **Recommendation given your own model:** start with **B (Hybrid)** — cheapest,
> it's literally your `my-roleplayer`, and the app already supports it (`OLLAMA_URL`
> + the `RP_OLLAMA_API_KEY` auth header, both shipped). Your PC has to be on while
> testers play, and one machine serves everyone, so when that bottlenecks, move the
> *same* model onto a GPU box you control (**C**) — the site config barely changes.
> **The rest of the system below is identical either way** — only where your Ollama
> lives changes.

The one open sub-decision is the **tunnel**: Tailscale (private mesh — testers never
touch your PC, you point `OLLAMA_URL` at a tailnet IP) vs a Cloudflare Tunnel (a
public HTTPS URL for your Ollama, locked behind `RP_OLLAMA_API_KEY` / Access). Both
work with what's shipped; pick when you set up hosting. **Never expose Ollama to the
internet without that auth header.**

---

## 3. System architecture

```
                         ┌─────────────────────────── Hosted box (cheap VPS / Render / Fly) ──────────────────────────┐
  Browser (tester)  ───▶ │  HTTPS  ─▶  LANTERN (FastAPI)                                                               │
                         │               ├─ Accounts & sessions (login, invite codes, admin role)                     │
                         │               ├─ Per-account isolated store  data/users/<uid>/ …                            │
                         │               ├─ Model backend (pluggable)  ──▶  A) Cloud API   B) your PC   C) cloud GPU   │
                         │               ├─ RAG + world memory (per world)                                             │
                         │               └─ Vault export pipeline  ──▶  mounted disk: /vault/Worlds/<world>/ …         │
                         └──────────────────────────────────────────────────────────────────────────────────────────┘
                                                                              │ (you sync this folder to your PC)
                                                                              ▼
                                                                   Your Obsidian vault + Galaxy plugin
```

New pieces vs. today (today = single shared token, one shared JSON store, local Ollama):

1. **Accounts & auth** — real per-person identity instead of one shared password.
2. **Per-account isolation** — every tester's data namespaced and sealed off.
3. **Pluggable model backend** — Ollama *or* a cloud API *or* your-PC-over-tunnel.
4. **Per-world vault export** — each world writes to its own Galaxy-ready folder.
5. **Admin tools** — see every world, suspend a tester, pull ideas out.
6. **Safety** — age gate, content boundary, abuse controls.

---

## 4. Accounts & data isolation

**Identity.** Simplest that's still safe for a test round: **invite codes**. You
generate a code per tester; they set a username + password on first use. No email
server to run, you control exactly who's in, and you can revoke one code without
locking everyone else out. (We can upgrade to email/OAuth later.)

**Isolation (fully separate, per your choice).** Each account gets its own
namespace. The current store already keys everything by id under `data/…`; the
migration is to scope it per user:

```
data/
  users/
    <uid>/
      characters/   stories/   personas/   lorebooks/
      vectors/      backgrounds/  memories…        ← exactly today's layout, per user
  _admin/           ← your global view
```

- A tester can only ever read/write under their own `<uid>/`. Enforced in the
  storage layer, not the UI, so it can't be bypassed by poking the API.
- **You (admin)** get a dashboard that can open any user's world read-only.
- The per-story lock and all existing features keep working unchanged inside a
  namespace.

**Effort:** this is the biggest single piece — every storage call grows a "whose
data is this" scope, and the UI gains login. Very doable; it's the core of
multi-tenancy.

---

## 5. Worlds → your Obsidian vault (the Galaxy layout)

This is the payoff. Each account = one **world** = one **solar system** in your vault.

**Folder layout** (one folder per world, admin-side vault):

```
Vault/
  Worlds/
    Aria-s-Reach/                 ← one tester's world (a "solar system")
      _World.md                   ← the "star": hub note, world summary, index/MOC
      Characters/  Rowan.md  Mire.md …     ← "planets"
      Places/      The-Fen.md …
      Lore/        The-Covenant.md …
      Chapters/    2026-11-29 — The Fenwood Hunt.md   ← play sessions (already built)
    Another-World/
      _World.md …
  _Galaxy.md                      ← top-level map note linking every world's star
```

**What makes the Galaxy plugin light up:** every note gets consistent YAML
frontmatter + `[[wikilinks]]`:

- `_World.md` is the central **star** — it links to every note in its system, so
  the plugin clusters them into one solar system.
- Characters/places/lore link back to `_World.md` and to each other → planets &
  moons orbiting the star.
- A top-level `_Galaxy.md` links each world's star → the galaxy of solar systems.
- **Cross-world "wormholes":** when you want to pull an idea from a tester's world
  into your game's main world, you link it (or move it) — the plugin draws the
  connection. Nothing is auto-merged; **you** curate.

**How play becomes notes.** You already have the write side half-built:
`app/chapters.py` turns a session into an Obsidian-friendly Markdown note
(frontmatter + established facts + objectives + transcript). The extension is to:
- write per **world** into `Worlds/<world>/` instead of one flat folder,
- also emit `_World.md`, `Characters/*`, `Places/*`, `Lore/*` from the world's
  characters / memories / lorebook (not just transcripts),
- stamp the frontmatter + wikilinks the Galaxy plugin reads.

And `app/vault.py` (today: **read** the vault back as world memory) already closes
the loop in the other direction — within a world, the bot remembers that world's
own notes.

**Getting the folder onto your PC:** the host writes to a `/vault` disk; you keep
your real Obsidian vault in sync with it (Syncthing / a git remote / rclone —
all free). Testers never touch your machine.

---

## 6. Safety & moderation (because it's public)

Inviting strangers to a server you pay for means a few guardrails are just part of
the build, not optional polish:

- **Age gate** on sign-up (the bot supports intimate content; you decide if that's
  even enabled for testers, and per-world).
- **Content boundary setting** you control globally + per account (e.g. hard-off
  switch for intimate content for a given tester/world).
- **Admin visibility + suspend** — you can read any world and disable an account
  instantly (invite-code revoke + session kill).
- **Rate limits / spend cap** — per-account message caps so one tester can't run up
  your model bill, plus the global cap from §2.
- **Clear terms** — a short "what this is / what's not allowed / your world may be
  used in my game" notice testers accept. Worth having in writing since their
  creations feed your game.

None of this is heavy; it's mostly a few flags and an admin page. Flagging it now
so it's designed in, not bolted on.

---

## 7. Deployment options (the cheap part)

| Host | Feel | Rough cost | Notes |
|---|---|---|---|
| **Render / Railway** | Easiest; push-to-deploy | ~$7/mo + a few $ for a persistent disk | Great for a first public test. Managed HTTPS. |
| **Fly.io** | Easy, global, volumes | ~$5–15/mo | Good persistent-volume story for the vault/data. |
| **Small VPS** (Hetzner / DigitalOcean) | Most control | ~$5–12/mo | You manage updates; cheapest raw power; pair with Caddy for auto-HTTPS. |

All three run the current FastAPI app essentially as-is. The data + vault live on
a **persistent disk/volume** (not the ephemeral container) so nothing is lost on
redeploy. Model backend A or B keeps the GPU off this box entirely.

---

## 8. Build roadmap (phased, so you spend only when ready)

**Phase 0 — Prep (free, no hosting, no account needed, useful even locally). ✅ DONE.**
Shipped on the `claude/roleplay-story-bot-v6twol` branch, fully tested:
- ✅ Per-world **vault export** (`app/worldvault.py`): writes `Worlds/<name>/` with a
  `_World` hub + Characters/Lore/Chapters + a `_Galaxy` index, Galaxy-plugin-ready.
  Settings → World memory → 🌌 Export world.
- ✅ Pluggable **model backend** (`app/llm.py`): `RP_MODEL_BACKEND=ollama|openai`
  streams from local Ollama or any OpenAI-compatible API (OpenRouter by default),
  with monthly token-usage accounting + a hard spend cap (`RP_MONTHLY_TOKEN_CAP`),
  and an embed-backend override for the hybrid. `GET /api/llm_status` shows it.
- ✅ Storage **scope seam** (`storage.using_scope(uid)` / `set_scope`): a per-async-
  context `contextvars` scope routes each user's docs to `data/users/<uid>/…` in
  full isolation — dormant by default (no scope set ⇒ today's flat layout, byte-for-
  byte), so Phase 1 multi-tenancy drops straight in. (Media stays global for now.)

**Phase 1 — Accounts & isolation.** Invite-code login, per-account namespacing,
admin role + read-only "view any world."

**Phase 2 — Deploy.** Pick host + model backend; persistent disk; HTTPS; secrets;
spend cap live.

**Phase 3 — Safety.** Age gate, content-boundary flags, admin suspend, rate limits.

**Phase 4 — Vault pipeline polish.** Per-world → Galaxy schema, sync to your PC,
admin "pull idea into main world" helper.

> I'd suggest I just **start on Phase 0 now** — it's free, self-contained, fully
> tested, costs you nothing, and whichever hosting path you eventually choose, this
> work is needed. You can watch it come together and decide on money later.

---

## 9. Decisions still open (for when you're ready)

1. **Where your model runs** — ✅ decided: **your own model** (B hybrid, your PC,
   to start; move to C — your model on a GPU box — when it bottlenecks).
2. **Tunnel** — Tailscale (private) vs Cloudflare Tunnel (public URL + auth). Both
   work with what's shipped; pick at hosting time.
3. **Host** (for the UI + worlds) — Render / Fly / VPS. (Easy to change; not urgent.)
4. **Sign-in** — invite codes (recommended) vs email accounts.
5. **Intimate content for testers** — on, off, or per-world admin switch.
6. **Vault sync** — Syncthing / git / rclone from host → your PC.

---

## 10. TL;DR

- The website is cheap (~$5–20/mo). You run **your own model** (`my-roleplayer`),
  not a cloud API.
- Start **hybrid**: the hosted site forwards to your Ollama over a **secured tunnel**
  (already supported — `OLLAMA_URL` + `RP_OLLAMA_API_KEY`). Move the same model to a
  GPU box you control when your PC bottlenecks. Design is identical either way.
- **Fully isolated worlds** per tester; **you** see all of them; each exports to a
  **Galaxy-ready folder** in your vault to curate into your game.
- **Phase 0 is done.** Phase 1 (accounts + deploy) is next, when you pick a tunnel + host.
