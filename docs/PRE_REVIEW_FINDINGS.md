# Pre-review findings — a head start for the UX review

A short list of concrete issues turned up in an initial once-over of LANTERN's
**public pages** (no account needed), each **verified against the code** with
file/line pointers. Treat these as a starting point or ignore them entirely — the
review should go wherever your own walkthrough leads. Scope is **layout / UX /
mobile**, not branding.

All line references are on branch `claude/roleplay-story-bot-v6twol`.

---

## 1. The chat header's button row doesn't wrap on a phone → the page overflows sideways

**Symptom:** at ~390 px width, the header's action buttons stay on a single ~670 px
row, so controls run off the right edge and the whole page becomes wider than the
screen. With no story open that's already several buttons (Help, Support, ⌨️
shortcuts, 🔈 read-aloud, settings…); opening a story adds more.

**Cause:** `.header-actions` has `flex: none` (`static/style.css:266`). The header
itself is set to wrap (`#chat-header { flex-wrap: wrap }`, `static/style.css:342`)
and `.header-actions` is also `flex-wrap: wrap` — but because the actions block
can't shrink (`flex: none`), it keeps its full content width and its internal wrap
never triggers.

**Direction:** let `.header-actions` shrink to the available width (drop
`flex: none`; e.g. `flex: 1 1 auto; min-width: 0;`) so its buttons wrap onto a
second row; consider letting `#active-name` / `#chat-title` truncate with ellipsis.

## 2. On mobile the sidebar is pinned to 42% of the screen with no way to collapse it

**Symptom:** on a phone the sidebar stacks above the chat and takes up to 42% of the
viewport height before the chat even begins; its contents overflow and scroll inside
that box from the first visit, and there's no control to hide or minimize the whole
panel.

**Cause:** `@media (max-width: 820px)` stacks the sidebar at `max-height: 42vh`
(`static/style.css:437–441`). The per-section collapse exists, but there is no
hide-the-whole-sidebar toggle (the code comment there literally reads "no toggle
needed").

**Direction:** a collapse/hide control for the whole sidebar on small screens, or a
drawer / bottom-nav pattern, so the chat can use the full height on a phone.

## 3. Sidebar controls are tiny, icon-only, and one pair is contradictory

**Symptom:** the small action buttons in the sidebar read as bare glyphs on a touch
screen (🎟️ 💾 ⬆ ⬇ 👥 + ⎋ 🛠️) — their names live only in hover tooltips, which
don't exist on touch. They're also small targets.

**Cause:** `button.mini { padding: 2px 9px; font-size: 15px; line-height: 1; }`
(`static/style.css:254`) → roughly 21 px tall, well under the ~44 px touch-target
guideline, and labelled only via the `title=` attribute. The two imports point
opposite ways: ⬆ imports a **story** (`#import-story-btn`, `static/index.html:76`)
while ⬇ imports a **character card** (`#import-char-btn`, `static/index.html:88`) —
an inconsistent metaphor for two similar actions.

**Direction:** larger touch targets (~40 px), visible or `aria-label` text rather
than hover-only tooltips, and a single consistent "import" affordance.

> Nuance worth knowing: the **per-message** controls (regenerate / swipe / edit /
> delete / copy / read-aloud) *do* already stay visible on touch
> (`@media (hover: none) { .msg-controls { opacity: 1 } }`, `static/style.css:324`).
> It's specifically the **sidebar** mini-buttons that still rely on hover tooltips.

---

## What already works well (please don't "fix" these)

- **Sidebar sections collapse and remember** their open/closed state between visits.
- **Theme + palette are applied before first paint** — no flash of the wrong colors
  when the page loads.

---

For the bigger picture — the product tour and the specific questions I'd love your
eyes on (sidebar information architecture, empty/first-run states, chat-screen
discoverability, navigation, mobile) — see **`HOW_LANTERN_WORKS.pdf`**.
