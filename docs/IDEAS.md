# LANTERN — Ideas backlog

A running list of improvement ideas, grouped by theme and deduped. We add to this
as inspiration comes in, then triage and build the winners.

How to read it: each idea has a **what**, a **why**, and a rough **size**
(S = an afternoon, M = a few days, L = a real project). ⭐ = high-leverage, my pick.

---

## Batch 1 — "My Spicy Vanilla" component system (2026-12-05, ~88 screenshots)

Source: screenshots of myspicyvanilla.com's Components creation flow (Items,
Locations, Characters). The big takeaway: they treat **every story element as a
reusable, structured component** — define it once, and the AI keeps it consistent
and uses it everywhere. LANTERN already does this for Characters and Worlds; these
ideas make our components richer, add new types (Items, Locations), and link them
together.

**Progress (2026-12-05):**
- ✅ Theme 4 — **Hard Limits** per character (shipped: absolute-rules block,
  always-on, late injection).
- ✅ Theme 3 — **richer character fields** (shipped: Role, Pronouns, Character
  type, Aliases, Abilities/Weaknesses/Motives/Fears, Tone, random-name dice).
  *Still open in Theme 3:* structured Appearance dropdowns + visibility toggles,
  and Life Status.
- ✅ Theme 1 — **Items component** (shipped: own sidebar box + editor with the
  full categorized type taxonomy; keyword-triggered, world-filtered [ITEM] cards
  that keep an object consistent whenever it's mentioned).
- ✅ Theme 5 — **Relationships (v1)** (shipped: a character can link to other
  characters & items with a free-text relation; names resolve fresh; injected as
  "[How X is connected …]" when that character writes).
- ✅ Theme 5 — **Social Groups** (shipped: factions/families/guilds component with
  a type, description, world, and character members; injected as "[X's groups &
  allegiances …]" when a member writes). *Still open in Theme 5:* reciprocal/graph
  views of relationships.
- Next up: richer Locations (Theme 2), or remaining Theme 3 (Appearance dropdowns
  + visibility toggles, Life Status).

### Theme 1 — Items / Objects as a component ⭐ (NEW to LANTERN)
A recurring object, outfit, weapon, or companion you define once so it stays the
same every time it appears (same look, powers, quirks).

- **Item component type** — a new sidebar box ("Items") alongside Characters and
  Worlds, with its own create/edit flow. **Why:** swords, outfits, toys, a cursed
  locket — consistency across chapters. **Size:** L
- **Item fields** mirroring theirs: Basics (type, name, alternative names,
  description, appearance) → Properties & craft (Properties & Powers, Materials,
  Origin) → Story & meaning (History, Significance) → Living details → Relationships.
  **Why:** gives the AI rich, consistent detail to draw on. **Size:** M
- **Categorized item-type taxonomy** (full list in Appendix A). Grouped dropdown:
  Wardrobe & Outfits, Jewelry & Keepsakes, Toys & Props, Weapons & Armor, Artifacts
  & Magic, Pets & Companions, Creatures & Monsters, Vehicles, Tech & Devices, Plot
  Devices, Rituals & Intangibles. **Why:** fast, guided creation; the categories
  themselves prompt ideas. Note several are NSFW-aware (Toys & Props, Safeword).
  **Size:** S (data) + M (UI)

### Theme 2 — Richer Locations (enhance our Worlds box)
They separate **Locations** (a specific place) from world/society lore. Ours (Worlds
= setting/rules/npcs) is lighter; theirs is deeper and scale-aware.

- **Location fields**: Basics (type, name, alt names, description) → Atmosphere
  (Atmosphere, Notable Features) → Lore (Historical Events, Significant Events) →
  Society (Power & wealth: Political Climate / Social Hierarchy / Economy; Culture &
  daily life: Culture / Traditions & Customs / Common Activities; Technology &
  nature: Technology / Flora & Fauna). **Why:** vivid, grounded places. **Size:** M
- **Location-type taxonomy by scale** (full list in Appendix B): House & Rooms,
  House Structures, Business & Public Places, Fantasy/Adventure Spaces, Medium Scale,
  Large Scale. **Why:** covers a bedroom up to a whole galaxy. **Size:** S + M
- **Decide:** extend the current Worlds box, or add a separate "Locations" component
  under a World? (They have both world-society AND discrete locations.) **Size:** —

### Theme 3 — Richer Character creation (enhance what we have)
Our character editor is good; these are specific fields/controls they add.

- **Role field** — freeform, e.g. "Personal Assistant". **Why:** one line that
  frames the character's place in the story. **Size:** S
- **Nicknames / alternative names** + a **random-name dice button** ("Name
  suggestions for characters"). **Why:** quick starts, aliases the AI recognizes.
  **Size:** S
- **Character type** — Main / Supporting / Antagonist / Background. **Why:** tells
  the AI how much to feature them. **Size:** S
- **Pronouns** as its own field (separate from gender). **Why:** correct, consistent
  pronouns. **Size:** S
- **Life Status** — Alive / Deceased / Unknown, plus Uncertain Fate (Missing,
  Presumed Dead, Critically Injured) and Supernatural (Ghost/Spirit, Undead,
  Revived, Reincarnated, Immortal, Ascended, In Stasis/Frozen). **Why:** supports
  ghosts, revivals, etc. **Size:** S
- **Structured Appearance dropdowns** — Ethnicity, Skin Tone, Eye Color, Hair Style,
  Hair Color, Body Type, each with a **visibility ("eye") toggle** to show/hide that
  trait, plus a freeform Appearance Details box. **Why:** consistent looks; the
  toggle lets you leave a trait unfixed. **Size:** M
- **Strengths & flaws** block — Abilities, Weaknesses, Motives, Fears (alongside
  Personality + Background). **Why:** rounder characters, clearer motivation.
  **Size:** S
- **Speech & voice** — Speech Style + Tone dropdowns. **Why:** a recognizable voice.
  **Size:** S

### Theme 4 — Hard Limits & per-character safety ⭐⭐ (NEW, high value for an 18+ bot)
Their standout feature. Worth borrowing — our own LANTERN take on it.

- **Hard Limits** per character — a box the AI treats as *rules, not preferences*:
  "Nothing written here happens to this character, in any story." Example from their
  UI: *"Never called 'slut'. No choking, no marks that last. Nothing in public.
  Never shared with another partner."* Distinct from "Dislikes" (which a story may
  tease/push). **Why:** real per-character consent/boundaries — exactly the kind of
  control a hosted NSFW RP product should have, and a trust/safety win. **Size:** M
- **Likes / Dislikes** fields (Desires & boundaries), where dislikes *can* be
  teased but hard limits cannot. **Why:** steer tone without crossing lines.
  **Size:** S
- **Safeword** as a first-class concept (they list it under Rituals & Intangibles).
  **Why:** fits the boundaries model. **Size:** S

### Theme 5 — Relationships / entity linking ⭐ (NEW)
After you save a component, you can link it to other characters, locations, items,
and **social groups** — "The AI uses those connections when it writes."

- **Link components to each other** — a small relationship graph (character ↔
  character, character ↔ location, character ↔ item, …). **Why:** the AI knows who
  owns what, who's where, who knows whom → far more coherent stories. **Size:** L
- **Social Groups** as another component type (factions, families, households).
  **Why:** group dynamics, allegiances. **Size:** M
- Gate advanced linking behind "available after first save" like they do. **Size:** S

### Theme 6 — Component UX & plumbing
Patterns that make the whole thing pleasant.

- **Multi-step wizard** with left-nav tabs (Basics → … → Relationships) and
  "Next:" buttons, instead of one long form. **Why:** less overwhelming. **Size:** M
- **Create method chooser** — "Create manually" vs AI-assisted vs **Import from a
  saved file**. **Why:** meet people where they are. **Size:** M
- **Export / import components as files** — "Already have a file you exported
  earlier? Import it to fill in this form automatically." **Why:** portability,
  backup, sharing. (We already have world export/vault — extend to all components.)
  **Size:** M
- **Grouped-category dropdowns** (the taxonomies) as a reusable UI control.
  **Size:** S
- **Changelog / "what's new" banner** in-app. **Why:** tells testers what changed.
  **Size:** S
- **Two-factor auth** on accounts (seen in their profile). **Why:** account
  security, more relevant as we approach public. **Size:** M

---

## My recommendation (where I'd start)
Highest leverage for LANTERN, roughly in order:
1. **Hard Limits per character** (Theme 4) — small-ish, big safety/trust payoff,
   and it fits our 18+ positioning. Low risk, high value.
2. **Richer character fields** (Theme 3) — Role, pronouns, character type, nicknames,
   strengths/flaws, speech & voice. Mostly additive, incremental wins.
3. **Items component** (Theme 1) — the biggest *new* capability and the clearest
   gap vs. them. A real project, but very "LANTERN."
4. **Relationships linking** (Theme 5) — the thing that makes everything cohere, but
   it's an L and best done after Items exist to link to.
5. Locations depth + the UX plumbing (wizard, import/export) alongside.

---

## Appendix A — Item type taxonomy (verbatim from screenshots)
- **Wardrobe & Outfits:** Outfit, Jacket/Coat, Dress, Skirt, Lingerie, Corset,
  Stockings, Swimsuit, Bikini, Uniform, Costume, Suit, Robe, Cloak, Shoes, Heels,
  Boots, Gloves, Hat, Mask, Glasses, Scarf, Belt, Purse, Accessory
- **Jewelry & Keepsakes:** Ring, Wedding Ring, Necklace, Choker, Pendant, Locket,
  Bracelet, Anklet, Earring, Brooch, Watch, Cufflinks, Gift, Keepsake, Token, Crown,
  Tiara
- **Toys & Props:** Collar, Leash, Whip, Paddle, Furniture, Prop, Toy, Restraint,
  Handcuffs, Rope, Blindfold, Gag
- **Weapons & Armor:** Sword, Dagger, Bow, Spear, Axe, Staff, Wand, Gun, Shield,
  Armor, Helmet
- **Artifacts & Magic:** Lantern, Cursed Object, Artifact, Potion, Crystal, Orb,
  Mirror, Rune, Amulet, Talisman, Relic, Spellbook, Spell, Scroll
- **Pets & Companions:** Dog, Cat, Horse, Bird, Familiar, Dragon, Mount, Pet
- **Creatures & Monsters:** Monster, Beast, Demon, Spirit, Ghost
- **Vehicles:** Car, Limousine, Motorcycle, Bicycle, Truck, Van, Bus, Carriage,
  Chariot, Ship, Spaceship, Plane, Helicopter, Hot Air Balloon, Airship, Train,
  Boat, Yacht
- **Tech & Devices:** Laptop, Camera, Tablet, Phone
- **Plot Devices:** Map, Diary, Book, Document, Letter, Note, Newspaper, Ticket,
  Wallet, ID/Passport, Invitation, Contract, Will, Photograph, Portrait, Key
- **Rituals & Intangibles:** Secret, Safeword, Memory, Dream, Prophecy, Legend,
  Ceremony, Tradition, Song, Dance, Poem, Game, Ritual
- Plus an **Other** fallback.

## Appendix B — Location type taxonomy (verbatim, by scale)
- **House & Rooms:** Room, Garden, Bedroom, Bathroom, Restroom, Living Room, Guest
  Room, Laundry Room, Kitchen, Dining Room, Nursery, Basement, Attic, Hallway,
  Closet, Study Room, Office Room, Foyer, Sunroom, Game Room, Home Theater, Gym Room
- **House Structures:** House, Apartment, Mansion, Villa, Penthouse, Room, Backyard,
  Garage, Balcony, Shed, Porch, Swimming Pool
- **Business & Public Places:** Club, Gym, Cafe, Restaurant, Bar, Hotel, Motel,
  Office, Library, Clinic, Shop, Workshop, Classroom, Playground, Airport, Sauna,
  Massage Room, Ballroom, Bowling Alley, Arcade, Farm, Barn, Casino, Parking Lot,
  Skatepark, Factory, Beauty Salon
- **Fantasy / Adventure Spaces:** Airship, Tavern, Chamber, Cottage, Dungeon, Cave,
  Tower, Laboratory, Yacht, Ship, Cruise Ship, Spaceship
- **Medium Scale:** School, Temple, Monastery, University, Village, Town, City,
  District, Neighborhood, Street, Castle, Fortress, Palace, Forest, Desert,
  Mountain, Ruins, Cornfield, Facilities, Hospital, Church, Lake, Amusement Park,
  Resort, Train Station, Harbor, Concert Hall, Campgrounds, Island, Swamp, Shopping
  Mall, Beach, Stadium, Park, Underground, Sewer, State, Country, Kingdom
- **Large Scale:** Sea, Ocean, River, Volcano, Canyon, Cliff, Waterfall, Glacier,
  Jungle, Wetlands, Empire, Continent, Planet, Galaxy, Universe, Dimension
- Plus an **Other** fallback.

## Appendix C — Character fields & option sets (verbatim)
- **Basics:** Character name (+ nicknames, + random dice), Role (freeform), Age,
  Character type (Main / Supporting / Antagonist / Background), Gender (freeform),
  Pronouns (dropdown), Sexuality (dropdown), Life Status.
- **Life Status:** Alive / Deceased / Unknown · Uncertain Fate: Missing, Presumed
  Dead, Critically Injured · Supernatural: Ghost/Spirit, Undead, Revived/Resurrected,
  Reincarnated, Immortal, Ascended/Transcended, In Stasis/Frozen.
- **Appearance:** Ethnicity, Skin Tone, Eye Color, Hair Style, Hair Color, Body Type
  (each a dropdown with a per-field visibility toggle) + Appearance Details (free).
- **Personality:** Personality, Background, Strengths & flaws (Abilities, Weaknesses,
  Motives, Fears).
- **Desires & boundaries:** Likes, Dislikes, Hard Limits (treated as unbreakable
  rules).
- **Speech & voice:** Speech Style, Tone.
- **Relationships:** link to characters, locations, items, social groups (after save).
