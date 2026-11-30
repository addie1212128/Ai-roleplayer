# Setting up Obsidian (your galaxy of worlds)

Obsidian is **your** window into everything your testers build. LANTERN exports each
world into the vault as its own "solar system"; Obsidian's graph renders the whole
set as a galaxy you browse and curate into your game. This is all on *your* machine —
nothing testers do touches it except through the synced vault folder.

## 1. Install + open the vault
1. Install Obsidian (free) from <https://obsidian.md> and open it.
2. **Open folder as vault** → pick your `role-player-story-vault` folder.
   - Running hosted? That folder is the one **Syncthing mirrors from the VPS**
     (`RP_VAULT_DIR`) — see [`deploy/README.md`](../deploy/README.md) step 5. Local-only?
     It's whatever you set `RP_VAULT_DIR` / `RP_CHAPTERS_DIR` to.
3. Trust the vault when prompted (needed to enable community plugins later).

## 2. What's inside (what the export makes)
```
role-player-story-vault/
  _Galaxy.md                 ← index of every world (the galaxy hub)
  Worlds/
    <world>/                 ← one tester's world = one solar system
      _World.md              ← the "star": links to everything below
      Characters/*.md        ← with setting / rules / NPCs sections
      Lore/*.md
      Chapters/*.md          ← session transcripts
```
In multi-tenant mode each tester's world is prefixed, e.g. `Worlds/alice - Reach/`.
Every note has YAML frontmatter (`world:`, `type:`) and `[[wikilinks]]` back to its
`_World` hub — that's what makes the graph cluster each world together.

## 3. See the galaxy

### The reliable way — built-in Graph (no plugin)
1. Left ribbon → **Open graph view** (or `Ctrl/Cmd+G`).
2. In graph settings:
   - **Groups** → add a group with the search `path:Worlds/` and a colour; add one
     group per world (e.g. `path:"Worlds/alice - Reach"`) to tint each solar system.
   - Under **Forces**, raise **Link force** (pulls each world's linked notes together)
     and **Repel force** (pushes the separate worlds apart) so each solar system tightens
     into its own blob; shortening **Link distance** packs each cluster tighter still.
   - Open `_Galaxy.md` and use **Local graph** to orbit out from the galaxy hub.

Because each world's notes all link to their `_World` hub (and cross-world links are
rare), the built-in graph already separates them into distinct clusters — a working
galaxy on day one, nothing to install.

### The fancier way — a galaxy plugin (optional)
Settings → **Community plugins** → Browse, then install one and enable it. Options I
found (evaluate each — several are new with small download counts and may break on an
Obsidian update, so check the repo first):
- **Grape Clusters** — keeps the built-in graph but groups it **by folder**, so every
  `Worlds/<name>/` becomes its own cluster. Closest match to this layout.
- **Stellar Graph** / **Galaxy View** / **Knowledge Atlas** — cinematic 3D "stars and
  nebulae / planets and moons" looks, if you want the literal galaxy aesthetic.

Start with the built-in graph; add a plugin only if you want the visuals.

## 4. Keep it in sync (hosted)
Syncthing mirrors the VPS's `RP_VAULT_DIR` into this vault folder over your tailnet, so
testers' new chapters/worlds appear here automatically. Setup is in
[`deploy/README.md`](../deploy/README.md) step 5. Local-only play writes straight into
the folder, so nothing to sync.

> Tip: let LANTERN own the `Worlds/` and `_Galaxy.md` files (it rewrites them on export).
> Do your own curation in *separate* notes/folders so a re-export never clobbers your work.

## 5. Curate into your game
This is the payoff — pull the best tester ideas into your main world:
- Browse the galaxy, open a world's `_World.md`, follow its links.
- Found a character/place/lore you want? **Link it** from your own game notes
  (`[[alice - Reach/Characters/Rowan Vex|Rowan]]`) — the graph draws the "wormhole"
  between their world and yours — or copy it into your game's folder to adopt it.
- Use the **search** and **tags** (`#lantern`, `type: character`) to sweep across all
  worlds for a theme.

That's it — testers build isolated worlds on your model, they flow into this vault, and
you weave the best bits into the larger game. 🏮
