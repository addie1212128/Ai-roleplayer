# How LANTERN works — a tour for the UX/UI reviewer

A plain-English walkthrough of the product, how a user moves through it, and the
things worth knowing before judging the layout. No code required to follow this.

---

## 1. What LANTERN is

**LANTERN is a hosted, 18+ AI roleplay & interactive-story platform.** You create
characters and the worlds they live in, then have an open-ended, text-based
roleplay with them — like a choose-your-own-adventure that writes itself around
what you say. The AI plays the character (and narrates the world); you play
yourself, or a persona you've made.

The whole thing runs on a **privately-hosted AI model** (a 32-billion-parameter
model on a dedicated GPU server), so conversations aren't sent off to a big
commercial API — they stay on the platform's own hardware. That's a core selling
point: privacy, no content-policing of a third party, and a voice/model tuned for
roleplay.

Everything is a **single-page web app** — no installs, works in a browser on
desktop or phone.

---

## 2. The core loop (what a user actually does)

1. **Sign up** (invite-only) and land on the **Hub**.
2. **Get some characters & worlds** — either make your own, run a one-click
   **Quick start**, or **clone** one from the Community.
3. **Start a story** with a character.
4. **Chat / roleplay.** You type what you do or say; the AI responds in character
   and moves the scene. You can regenerate a reply you don't like, edit any
   message, branch the story, and keep going as long as you want.
5. The AI **remembers** — earlier scenes, facts about the world, the state of your
   relationship — so long stories stay consistent.

That's it. The depth is in everything that supports that loop.

---

## 3. The layout (the part your review is really about)

### The Hub (landing screen)
The dashboard a user sees first — a branded hero banner, quick entry points
(continue a recent story, browse starters, create something), and the overall
"home base." First impression of the whole product.

### The left sidebar (the spine of the app)
A vertical list of collapsible sections. Each is a library of one kind of thing.
Top to bottom:

| Section | What it holds |
|---|---|
| **Your Stories** | Every saved conversation/roleplay you've started. Click to resume. |
| **Characters** | The AI personalities you can roleplay with (yours + any you've made/cloned). |
| **Personas** | Who *you* are in a story — a reusable description of your own character. |
| **Worlds** | The settings/lore (called "lorebooks"): the rules, places, history, and NPCs of a universe. Keyword "entries" get fed to the AI automatically when they come up. |
| **Items** | Objects that exist in a world or story (a weapon, a gadget, a keepsake). Can be grouped into collections. |
| **Groups** | Social groups / factions / parties — sets of characters that belong together. |
| **Places** | Locations the AI keeps geographically and atmospherically consistent. |
| **Local AI** | A live status readout of the connection to the AI model (connected / connecting / offline). |

There's also a **🌐 Community** button (browse & clone story cards other players
have shared) and a **Quick starts** picker (one-click ready-made scenarios).

> **A note on density:** because a user accumulates content across *eight* library
> sections, the sidebar fills up fast. The test account is deliberately loaded up so
> you can see it in its "lived-in," cluttered state — that's a key thing to critique.

### The chat / story screen
The main stage. It shows the conversation as a stream of messages. Per reply the
user can:

- **Regenerate** ("swipe") to get an alternative take, and page between takes.
- **Edit** any message (theirs or the AI's).
- **Branch** the story to explore a different path without losing the original.
- Open side panels for **items in this story** (the scene's inventory) and
  **places in this story** (locations the AI should keep consistent).
- Set an **Author's Note** — a steering instruction injected near the end of the
  context ("keep the tone tense," "it's raining").

### Settings
Theme/appearance, background image, whether to use the server's cloned voices, and
other per-user preferences.

---

## 4. The building blocks, defined

- **Character** — name, description, personality, scenario, a greeting (the opening
  message), example dialogue, and optional avatar + voice. This is the "cartridge"
  you load into a story.
- **World / Lorebook** — the setting. Has freeform setting/rules/NPC text *plus*
  keyword **entries**: little facts that are injected into the AI's context only
  when a relevant keyword shows up, so the world stays consistent without wasting
  the AI's attention.
- **Persona** — a saved description of the player's own character, so you don't
  re-explain who you are every story.
- **Items / Groups / Places** — reusable world-building objects that can be
  attached to a story so the AI treats them as real and keeps them consistent.
- **Quick start (Starter)** — a curated, one-click scenario that instantly creates a
  character + world + items + persona + a fresh story. The fastest way to go from
  empty to playing. (There are 11, spanning romance, mystery, sci-fi, fantasy,
  horror, cyberpunk, superhero, and more.)
- **Community card** — a character (+ its world + items) a user has published for
  others to **clone** into their own account.

---

## 5. The clever bits under the hood (they shape the UX)

- **Objectives.** The AI can track in-story goals ("find the diamond," "earn the
  captain's trust") and knows when they're met.
- **Relationship tracking.** The evolving state between the player and a character
  is kept and fed back in, so rapport (or hostility) carries forward.
- **Cloned voices (text-to-speech).** Any reply can be read aloud in a *cloned*
  voice. Users upload a short reference clip once, name it, and reuse it from a
  **voice library** — pick a voice per character, or set a default. Runs on the same
  private GPU as the AI.
- **Appearance / backgrounds.** Theming and per-story background images.
- **Backup.** A user can download everything they own (characters, stories, worlds,
  personas, media) as a single zip.

---

## 6. Memory & your world knowledge base (the part that makes it feel alive)

LANTERN's answer to "the AI just forgets everything" is a four-layer memory system.
It's background plumbing — not something to redesign — but it explains several things
you'll see in the UI (the **Worlds** section, the **World memory** settings, and the
**Re-index** and **🌌 Export world** buttons), so here's the shape of it.

**Layer 1 — the live window.** The most recent messages are always sent to the AI
verbatim, as in any chat.

**Layer 2 — persistent memory (the facts it keeps).** This is the one you asked
about: LANTERN keeps a curated bank of short, durable facts — names, appearance,
preferences, relationships, promises, secrets, big decisions. There are two kinds:
**story memories** (tied to the current story) and **character memories, which travel
with a character across *every* story you play with them — so a character genuinely
remembers you from one chat to the next**, not just within a single session. They're
built two ways: the user can add, edit and **pin** facts by hand (pinned ones are
never dropped), and the AI **auto-captures** new durable facts on its own every few
turns. Unlike the recall systems below (which fetch old text on demand), these facts
are short and *always* kept in context — the character's standing knowledge of you
and the world. They live inside the story/character itself, so they ride along in
exports and backups.

**Layer 3 — semantic recall within a story (RAG).** Older messages and running
summaries are turned into mathematical "fingerprints" (embeddings) by a local model
and saved next to the story. Each turn, the app finds the handful of *past moments
most relevant to what's happening right now* — even if they were worded completely
differently — and slips them back into context as "[Relevant earlier moments]." So a
500-message story can still call back to something from message 12. It's automatic
and always on; there's nothing for the user to manage.

**Layer 4 — your Obsidian world, read in as memory.** This is the distinctive one.
The layers above are tied to a story or a character; this one is a whole *world
knowledge base* the AI draws from:

- **Play flows OUT into an Obsidian vault.** A session can be saved as a clean
  Markdown "chapter," and an entire world can be exported as a self-contained "solar
  system" of notes — characters, lore, places, chapters — with a `_Galaxy.md` index
  linking every world. In Obsidian's graph view each world clusters into its own
  little galaxy you can browse and curate.
- **The vault is read BACK IN as live memory.** The same local embedder indexes every
  note in the vault, and during play the AI pulls in the most relevant passages as
  "[From your world notes]." Edit a character's note in Obsidian and the AI "knows"
  the change the next scene.
- So it's **bidirectional**: the server writes worlds out, you curate them in
  Obsidian, and your edits feed straight back in as memory.

**Where the NAS fits.** In the hosted setup the Obsidian vault lives on a **NAS** —
always-on storage that holds the durable, canonical copy of the whole knowledge base.
**Syncthing** keeps the NAS copy and the live server's copy mirrored over the private
**Tailscale** network, which means:

- You can open the vault in Obsidian from any device, edit the world, and the change
  syncs to the server and re-indexes into memory.
- Everything the server generates (chapters, world exports) syncs back to the NAS, so
  it's stored safely off the ephemeral server and kept in one place.
- In multi-tenant mode each player's worlds live in their own prefixed folder, so one
  tester's world memory never bleeds into another's.

**It all stays private.** The embeddings are produced by a local model on the same
hardware as the main AI — world notes and story history aren't sent to any
third-party service.

---

## 7. Accounts & safety

- **Invite-only signup.** No open registration; you need an invite code. Each user's
  data is fully **isolated** from everyone else's.
- **Mature-content gate.** LANTERN is an 18+ platform, but mature content is gated:
  it's filtered out for an account **unless an admin has enabled it** for that
  account. (So this reviewer account is SFW by default — good, it keeps the review
  about the interface, not the content.)
- **Rate limiting.** Per-user message limits protect the single shared GPU.
- **Admin dashboard.** The owner can manage users, invites, the content gate,
  contact messages, and shared community cards.
- **Absolute line:** sexual content involving minors is categorically forbidden and
  designed out at every level. Not negotiable, not a setting.

---

## 8. Under the hood, briefly (for context)

- **Backend:** Python (FastAPI). **Frontend:** a hand-written vanilla-JavaScript
  single-page app (no React/framework). **Storage:** per-user JSON files.
- **AI model:** a self-hosted 32B roleplay model on a dedicated GPU server, reached
  privately over a VPN — not a third-party cloud API.
- **Voice:** a local voice-cloning model on the same GPU.
- **Memory & sync:** a local embedding model turns stories and vault notes into
  vectors (saved as lightweight sidecar files); curated persistent memories live
  right inside each story and character file; the Obsidian vault is mirrored between
  a NAS and the live server with Syncthing over the private network (§6).

The hand-rolled frontend matters for your review: there's no component library
imposing structure, so the information architecture, spacing, and interaction
patterns are all bespoke and open to redesign.

---

## 9. What I'd love your eyes on

The branding/logo is **not** up for change — this is about **layout, structure, and
UX**. Specifically:

1. **The sidebar.** Eight stacked library sections get dense fast. Is this the right
   information architecture? Should some be merged, nested, tabbed, searchable, or
   demoted? How should it behave on mobile?
2. **First-run / empty states.** What does a brand-new user (empty libraries) see,
   and does the Hub guide them to a first story quickly enough?
3. **The chat screen.** Discoverability of regenerate / edit / branch / author's
   note / item & place panels — are they findable, or buried?
4. **Navigation & hierarchy.** Moving between the Hub, a library, and an active
   story — is it obvious where you are and how to get back?
5. **Density & focus.** Where is the screen doing too much at once, and what should
   recede?
6. **Mobile.** The whole thing needs to feel native-good on a phone.

Concrete redlines, wireframes, or a prioritized "fix these first" list are more
useful here than a full visual restyle.
