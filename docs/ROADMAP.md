# LANTERN — Roadmap / TODO

Owner's working list. Most recent on top.

## Before going public (set 2026-12-28)

The owner decided to hold the public test until these are in. (Open signups is built and stays OFF.)

| Idea | Already there | Still to build |
|---|---|---|
| Ranking | **DONE 2026-12-28:** trending this week, top of all time, most stars / played / downloaded, newest; #1–#3 badges; top creators | — |
| Favorite / subscribe notifications | Favorites; following creators; creators are notified of favorites, clones and follows | "New from someone you follow" notifications |
| Profile system | Public profiles: photo, followers / following, published cards, block / report | Stats on profiles (stories made, messages sent, stars received) |
| Search bar | Community search (title, author, blurb, character, **tags**; `#tag` filters); ⌘K for your own things | — |
| Like / star | **DONE:** favorites are public ⭐ stars with a count on every card | — |
| Tags on worlds | **DONE:** tags on worlds (world editor) and cards (from the character + world, editable at publish), clickable to filter, popular-tags row | — |
| Downloads and runs | **DONE:** ⇩ downloads and ▶ plays (stories started from a download, once per player per day) | — |
| Messages sent, stories made | **Cards DONE:** 💬 messages sent; profiles already show stories made | Messages sent on profiles (with the profile batch) |
| World cards that change how the world works | Worlds only travel bundled with a character card | Open question: shareable world cards, "rule cards" that twist a world, or both |
| Languages | — | **Owner chose BOTH:** translated menus and characters replying in the player's language |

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
