# LANTERN — 3D Avatars (planning)

> **STATUS: planning only — no feature code written yet (owner's call).**
> This captures the vision + decisions so it isn't lost in chat and a future
> session can pick it up.

## Vision
Interactive, fully customizable 3D avatars in LANTERN — a "3D girlfriend / boyfriend"
you talk to and interact with in a visible 3D space, driven by the existing roleplay
loop. The avatar is the **visual layer** on top of what LANTERN already has: the LLM
(brain), cloned TTS (voice), and the Mood/relationship systems (emotion signals).

## Tech direction
- **Render in-browser with Three.js + VRM** (`@pixiv/three-vrm`). VRM = the standard
  "VTuber" humanoid format: ships with expression + viseme (mouth) blendshapes, a humanoid
  rig, and spring bones. It runs on the **viewer's device GPU — zero extra load on the
  RunPod A6000** (that stays for the LLM + TTS).
- **Reference blueprint: pixiv's open-source `ChatVRM`** — load a VRM, chat with an LLM,
  TTS speaks it, the avatar lip-syncs + emotes. Almost exactly this loop; adapt, don't reinvent.
- Lip-sync v1 = mouth-open from audio amplitude; emotion v1 = map Mood/relationship →
  VRM expression. Later: phoneme visemes, gestures, look-at-camera, hair/cloth physics.

## Goal: a full custom character creator
Owner wants a full in-app creator (body/face/outfit). Honest reality: a from-scratch,
infinite creator is studio-scale and **~80% an art-asset problem, not code**. The realistic
shape is a **modular kit** — 1–2 authored base bodies + blendshape sliders + a swappable
parts library (hair / outfits / accessories) + colour tints, saved as a per-character
**"look recipe" (JSON)** which also plugs into the community sharing center.

## Asset strategy: MAKE OUR OWN (own what we make = clean licensing)
Three complementary tracks on a timeline, not competing options:
1. **VRoid Studio (anime) — owner authors, near-term.** Free, beginner-friendly creator;
   exports VRM; NSFW-capable; owner owns their creations (check VRoid's terms for any reused
   preset parts). The workhorse for characters while Blender skills grow.
2. **Claude (me) — all app code + mechanical/procedural.** Every bit of LANTERN code (render,
   lip-sync, expressions, the library/tweaks/creator UI) plus Blender-scripted chores
   (animation retargeting, spring bones, format cleanup) and procedural **environments/props**.
   NOT the hero character art — AI/scripting can't make quality rigged, customizable people yet.
3. **Blender from scratch — owner learning.** Owner is taking Blender classes / a teacher to
   author bespoke or realistic characters + custom clothing beyond VRoid, over time. Long
   runway (months of skill); VRoid covers the gap meanwhile.

## Build order (bottom-up; value at each step)
1. **Foundation** — render a rigged VRM in a simple scene, idle + blink, lip-sync to the
   existing TTS, shown with the chat. (Also ship "upload your VRM" so custom avatars land fast.)
2. **Colour / material** customization (skin / hair / eye / outfit tints) — code only.
3. **Blendshape sliders** (body / face morphs on the base).
4. **Modular parts** (swap hair / outfit / accessories from a library).
5. **Save / share looks** (recipe JSON per character; shareable via the community center).
6. **NSFW options + environments + Mood-driven expressions.**

## Licensing & safety (design in from day one)
- Making our own keeps licensing clean. Any reused third-party VRM parts must be vetted for
  **commercial + in-service** use — a lot are "personal use only."
- Hosted, 18+, multi-tenant: the creator MUST hard-block child-like results in sexual contexts
  — the same hard line LANTERN already holds. Build in age/proportion constraints + policy.

## Reuses what LANTERN already has
Cloned-voice pipeline (audio to lip-sync to), Mood + relationship (expressions), per-character
media storage (avatar image / voice clip → add a 3D model + look recipe the same way), the
reply loop, and the community sharing center (share looks).

## Owner's Blender learning path (aimed at characters / VRM)
A tailored order — skip generic Blender tracks that don't serve this:
1. **Interface + basics:** Blender Guru "Donut" tutorial (free, YouTube) — the standard start.
2. **Beginner game characters:** Grant Abbitt (YouTube) — approachable modeling → rig → paint.
3. **Structured depth (like a teacher):** CG Cookie / CGBoost courses.
4. **Character-specific skills:** sculpting (e.g. YanSculpts), retopology, UVs, weight painting,
   and **shape keys** (= blendshapes — the sliders a creator is built from).
5. **VRM pipeline:** the **VRM add-on** for Blender (import/export VRM) + "VRoid → Blender" tutorials.
6. **1:1 teacher:** Superprof / Wyzant / Fiverr; feedback communities: Blender Artists forum,
   the official Blender Discord, VRoid/VTuber Discords.

Realistic expectation: good original characters = months of practice. VRoid is the near-term path;
Blender is the long game.

## Open decisions / next
- Confirm **anime/VRM** as the primary art direction (realistic is much heavier on assets + phones).
- When ready to BUILD, start at **Foundation** above (not started).
- Optional: a curated, current shortlist of Blender-for-characters courses + teachers.
