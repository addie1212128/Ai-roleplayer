# Handoff — next session

LANTERN is live (https://playlantern.world): 32B `my-roleplayer` on RunPod via the
SSH tunnel, built-in hub banner shipped, Syncthing vault sync up, cache-busting fixed.

## Next: work the owner's roadmap — `docs/ROADMAP.md`
Five items set 2026-12-03 (bedtime): (1) donation page → PayPal, (2) user agreement,
(3) help page, (4) world-switcher UI — note the per-user separation is already built,
so this is mostly UI, (5) move the Obsidian vault onto the incoming UGREEN NAS when it
arrives (~next week).

## RAG — DONE (2026-12-04)
`nomic-embed-text` is now pulled on the RunPod pod — confirmed both models present and
`/api/embed` returns real vectors. In-chat long-memory recall is live; vault/world
recall activates automatically as the vault fills. No further action needed.
