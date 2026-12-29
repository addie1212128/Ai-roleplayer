# LANTERN's house art style

Every portrait and story cover LANTERN paints on its own uses one house style,
so the library looks like one world. This folder records the style that was
chosen and what it was chosen from.

## The style: A, "Candlelit glow" (chosen 2026-12-23)

| Portrait | Cover |
| --- | --- |
| ![Portrait reference](a-portrait.png) | ![Cover reference](a-cover.png) |

This is the look of the landing video (`static/media/landing.mp4`, poster
`static/media/landing-poster.jpg`) and the banner (`static/banner.jpg`): a lush,
glowing fantasy digital painting with a violet night, a full moon and floating
lanterns. Faces are lit by warm candle-gold light with a violet rim, and the
palette is purple and amber.

`options.jpg` is the comparison sheet it was picked from. The other two options
were B, an old-master oil painting, and C, ink and watercolor. The reference
images above are Canva generations, kept small; they show the direction and are
not used by the code.

## Where it lives

The style is two lines in `app/houseart.py`: `STYLE_PORTRAIT` and
`STYLE_COVER`. `portrait_prompt()` and `cover_prompt()` put the subject first
(the character's age, role and looks, or the story's setting) and the style last.
Every prompt then goes through the image guardrails in `app/main.py`
(`_guarded_png`).

A cover's setting comes from the storyteller model: before painting, it reads the
story's scene and opening lines and describes the place in one line
(`cover_scene_messages()`). `clean_cover_scene()` keeps only the place: it drops
names, and any clause about you, the narrator or someone else. When the model is
unreachable, slow (over 45 seconds) or gives an unusable answer, the first sentence
of the scene, scenario or world is used instead. The line a cover was painted from
is kept on the story as `cover_scene`.

The image server's model (DreamShaper XL Lightning: 6 steps, guidance 2; it
replaced SDXL-Turbo, which had no guidance) shapes the prompts:

- **Say it positively too.** Negative prompts now count (covers send "people,
  person, figure, crowd, face", and every picture the safety negatives), but the
  prompts still say what they want: covers ask for a scene that is "quiet and
  empty". That also keeps them working on a model without guidance.
- **The text encoder reads only 75 tokens** and silently cuts the rest from
  the end, where the style is. `est_tokens()` estimates a prompt's token count
  conservatively (calibrated against the real CLIP tokenizer), and `_fit()`
  trims the looks or setting to fit what the style leaves, ending on a whole
  phrase. With the style lines as written, the longest prompts come to about 63
  real tokens, so the style always arrives whole.
  `tests/selftest.py::test_house_style` checks this.

## Changing it

- Edit the two style lines. Keep the most important cues first, keep each line
  around 30 tokens, and rerun `test_house_style`.
- New art follows the style straight away (after a restart). Existing portraits
  and covers stay as they are until someone repaints them: card or profile ⋯ ›
  *Paint a new portrait* / *Paint a new cover*, or Preferences › *Repaint covers*
  for the 12 most recent painted covers (pictures someone set themselves are never
  touched).
- For a tighter match than text alone, the image server could use reference
  images directly as a style guide (IP-Adapter, style-only layers). That costs an
  extra model download of about 3 GB on the pod, and it risks every face drifting
  toward the reference face. It hasn't been needed so far.
