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

## Courses & teachers shortlist (researched Dec 2026 — prices move, verify before buying)
**Free start:**
- **Blender Guru "Donut"** (YouTube, free) — interface + fundamentals; the standard first step.
- **Grant Abbitt** (YouTube, free) — beginner-friendly character content (browse the channel).
- **VRM pipeline, free 2026 videos:** "VRoid → VRM → VSeeFace/Warudo" rig guide, and
  "VRoid Studio → Blender 5.0.1 VRM import workflow" (covers rig + shape keys).

**Paid, structured (teacher-like), most on-point first:**
- **GameDev.tv — Blender Anime Character Creator** — purpose-built for anime characters; best
  fit for our look. (~$10s on sale, ~$195 list.)
- **GameDev.tv — Blender Character Creator (Blender 5)** — full beginner→advanced pipeline
  (model → sculpt → retopo → texture → rig), ~17h; often ~$10–50 on sale.
- **CGBoost — Master 3D Characters in Blender** — ~$99, step-by-step, beginner + intermediate.
- **Udemy** — many character courses, cheapest on sale (~$12–20); pick high-rated + recent,
  never pay list price.
- (Skip for now: learn-blender.org "Blender 3D Character Creation" ~$198, enrollment closed.)

**VRM tools:** VRoid Studio (free) to create; the **VRM add-on** for Blender to import/export `.vrm`.

**1:1 teacher (optional; many give a free first lesson):**
- **Wyzant** — ~$50–80/hr typical for Blender (range ~$34–175), pay per hour.
- **Superprof** — ~$49/hr (US), cheaper in the UK; ~91% offer a free first lesson.
- **Fiverr** — freelance Blender tutoring ~$50–65/hr.

**Suggested order:** Donut → one structured course (GameDev.tv anime or CGBoost) → the
VRoid + VRM pipeline videos — while making avatars in VRoid in parallel (don't wait).

## Hiring an avatar artist — search terms + spec
**Where the talent is:** VTuber/anime 3D artists concentrate on **VGen** (the VTuber-commission
hub — and it allows NSFW, marked) and **Fiverr**; **Upwork** is good for game-ready/rigging
pros; **ArtStation** to browse portfolios and DM; **CGTrader / Sketchfab** to *buy* pre-made
modular assets instead of commissioning. NOTE: **Upwork & Fiverr restrict explicit adult
content** per their ToS — for NSFW models use VGen or contact artists directly.

**Search terms:** `VTuber 3D model`, `VRM model artist`, `VRoid commission`, `anime 3D
character artist`, `game-ready character artist Blender`, `character rigging blendshapes VRM`,
`stylized character modeler`, `modular 3D character clothing`. (Optional dev help, though
Claude covers the code: `Three.js developer`, `react-three-fiber`, `WebGL avatar developer`.)

**Upwork filters / skills:** 3D Modeling, Character Design, 3D Rigging, Blender, Unity, VTuber, VRoid.

**Put these words in the brief (gets the right bids):** VRM 1.0; **game-ready / real-time**
(not film-res); humanoid rig; **blendshapes for expressions + visemes (lip-sync) + blink**;
spring bones (hair/cloth); mobile poly budget; deliver **.vrm + source (.blend / .vroid)**;
**full commercial license / work-for-hire** for use in a hosted multi-user app; "18+/mature" if applicable.

**Portfolio check:** real VRM/VTuber deliverables, rigged with blendshapes, game-ready (not just
pretty render stills), Unity/VSeeFace experience.

**Rough budget (varies a lot):** VRoid-based custom model ~$100–400; a bespoke rigged VTuber VRM
with expressions ~$300–1500+; modular outfit sets extra; realistic = much more.
