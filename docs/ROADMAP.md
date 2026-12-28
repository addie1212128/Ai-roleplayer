# LANTERN — Roadmap / TODO

Owner's working list. Most recent on top.

## Before going public (set 2026-12-28)

The owner decided to hold the public test until these are in. (Open signups is built and stays OFF.)

| Idea | Already there | Still to build |
|---|---|---|
| Ranking | **DONE 2026-12-28:** trending this week, top of all time, most stars / played / downloaded, newest; #1–#3 badges; top creators | — |
| Favorite / subscribe notifications | **DONE 2026-12-28:** following = subscribing: a ✨ notification when someone you follow shares a card (opens it, lit up); a Following filter | — |
| Profile system | **DONE:** profiles show stories made, messages sent, and what their cards earned (stars, downloads, plays, messages) | — |
| Search bar | Community search (title, author, blurb, character, **tags**; `#tag` filters); ⌘K for your own things | — |
| Like / star | **DONE:** favorites are public ⭐ stars with a count on every card | — |
| Tags on worlds | **DONE:** tags on worlds (world editor) and cards (from the character + world, editable at publish), clickable to filter, popular-tags row | — |
| Downloads and runs | **DONE:** ⇩ downloads and ▶ plays (stories started from a download, once per player per day) | — |
| Messages sent, stories made | **DONE:** on cards (💬) and on profiles (stories, messages) | — |
| World cards that change how the world works | **DONE 2026-12-28 (owner chose both):** world cards share a world with its places, items and lore; rule cards (20 built in + your own) are played into a story to change how its world works, and shared like any card | — |
| Languages | **DONE 2026-12-28 (both):** characters reply in English, Spanish, Portuguese, French, German or Italian (Preferences › Language, or per story); voice and pictures follow; safety checks understand all six. Menus in Spanish, Portuguese, French and German (a Spanish phone gets Spanish menus by itself) | Italian menus; the separate help/policy pages stay English |

Suggested order: (1) community stats & ranking (stars, tags, runs / messages / stories counts, top this
week, creators leaderboard, tag search); (2) profiles & subscribe; (3) world cards; (4) languages (translating
every menu is the biggest single item).

## Up next (set 2026-12-03, bedtime brain-dump)

1. **Donation page.** A simple "Support LANTERN" page/button, surfaced from Preferences, ⌘K and
   the page footers. (Done; since 2026-12-27 it links wherever `LANTERN_SUPPORT_URL` points
   — no personal PayPal — and says donations are paused when that isn't set.)

2. **User agreement.** A Terms / User Agreement for LANTERN shown to testers — e.g. an
   "I agree" checkbox at signup plus a readable `/terms` page.

3. **Help page.** A detailed guide: how to set up and use the bot (sign in with an
   invite, create a character/world, start a story, how memory/RAG works, etc.).

4. **Switch between the worlds a user creates.**
   - Owner's idea: a unique ID per user that links to their worlds file in Obsidian.
   - NOTE — good news, the hard part already exists: LANTERN is already multi-tenant
     with a unique user id per account, storage isolated per user
     (`data/users/<uid>/`), worlds exported to the vault under per-user folders
     (`Worlds/<username> - <World>/`), and per-player RAG memory scoped to that user's
     worlds. So the *separation* the idea describes is largely built. Tomorrow's real
     work is mostly the **world-switcher UI** (let one user pick among their own
     worlds/stories) + confirming the per-user vault split end-to-end.

5. **NAS as the Obsidian vault (hardware incoming ~next week).**
   - UGREEN NASync DXP2800 (2-bay) + 14 TB drive on the way.
   - Plan: once it arrives, host the Obsidian vault on the NAS (always-on, roomy) and
     point Syncthing / `RP_VAULT_DIR` at it. Future infra swap, not urgent.

## Also pending (from 2026-12-03 session)

- **RAG embedder not yet on the pod.** RAG needs `nomic-embed-text` on the RunPod
  Ollama; the pod currently has only `my-roleplayer`. Until it's pulled, long-term
  recall (in-chat + vault) silently returns nothing — it fails gracefully, so chats
  still work. Fix, from the VPS shell:
  `curl -s http://127.0.0.1:11434/api/pull -d '{"name":"nomic-embed-text"}'`

## Done (recent)

- Live at https://playlantern.world (Caddy HTTPS on the VPS).
- 32B Qwen2.5 fine-tune (`my-roleplayer`) served on RunPod, tunneled to the VPS.
- Built-in hub banner (`static/banner.jpg`); per-user banner upload removed.
- Cache-busting on `app.js`/`style.css` so deploys never serve stale JS.
- Obsidian vault sync (Syncthing) VPS ↔ PC.
