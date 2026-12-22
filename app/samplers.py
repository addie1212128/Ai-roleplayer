"""Per-model sampler presets for roleplay.

Recommended starting points differ by model family (researched from
r/LocalLLaMA / r/SillyTavernAI and model cards). A single global temperature
can't express this, so we key presets by a substring of the Ollama model tag
and merge over sensible defaults. Users can still override per story.

Notes baked in from research:
- `min_p` is the primary truncation sampler for RP and MUST be set explicitly
  (Ollama's default is 0.0 = off). It + temperature are the backbone.
- High `repeat_penalty` (>~1.15) paradoxically causes looping and corrupts
  structured output. Some models (Cydonia/Magnum 24B) want 1.0.
- Ollama's options object has NO dry_* / xtc_* keys — those samplers are not
  available; we lean on min_p + an in-prompt anti-cliché list instead.
"""
from __future__ import annotations

# Safe, universal defaults (work on every model and code path).
DEFAULTS = {
    "temperature": 1.0,
    "min_p": 0.05,
    "top_p": 0.95,
    "top_k": 40,
    "repeat_penalty": 1.08,
    "repeat_last_n": 256,
    "num_predict": 512,
    "num_ctx": 16384,
}

# (substrings, overrides). First match wins. Keep substrings lowercase.
_PRESETS = [
    # The custom fine-tune (built from Mistral-Nemo via training/roleplay.Modelfile).
    # Its Ollama name ("my-roleplayer") matches neither "nemo" nor "mistral-nemo",
    # so it needs its own entry to inherit the Nemo-tuned min_p; temperature 0.8
    # mirrors the Modelfile's own default.
    (["my-roleplayer", "roleplayer", "roleplay"],
        {"temperature": 0.8, "min_p": 0.08, "repeat_penalty": 1.08}),
    (["cydonia", "magnum", "mag-mell", "magmell"],
        {"temperature": 1.0, "min_p": 0.05, "repeat_penalty": 1.0}),
    (["personalityengine", "personality-engine"],
        {"temperature": 1.0, "min_p": 0.05, "repeat_penalty": 1.0}),
    (["qwen3", "qwq"],
        {"temperature": 0.7, "min_p": 0.05, "top_k": 20, "repeat_penalty": 1.05}),
    (["gemma3", "gemma-3", "gemma2", "gemma-2"],
        {"temperature": 1.0, "min_p": 0.05}),  # Go runner may ignore penalties
    (["mistral-nemo", "nemo"],
        {"temperature": 1.0, "min_p": 0.08, "repeat_penalty": 1.08}),
    (["stheno", "llama3", "llama-3", "llama3.1", "llama-3.1"],
        {"temperature": 1.0, "min_p": 0.05, "repeat_penalty": 1.05}),
    (["dolphin"],
        {"temperature": 1.0, "min_p": 0.05, "repeat_penalty": 1.08}),
]


def preset_for(model: str) -> dict:
    """Return a full settings dict (DEFAULTS merged with any family preset)."""
    out = dict(DEFAULTS)
    name = (model or "").lower()
    for subs, override in _PRESETS:
        if any(s in name for s in subs):
            out.update(override)
            break
    return out


# Optional keys we forward to Ollama. The output limit is always sent.
OLLAMA_OPTION_KEYS = [
    "temperature", "min_p", "top_p", "top_k",
    "repeat_penalty", "repeat_last_n",
    "num_ctx", "seed",
]

# The tunable knobs a saved sampler preset or a per-character default may carry.
# A superset of the Ollama options (minus seed) plus the in-prompt RP toggles, so
# a preset can capture a whole "feel" (creativity + anti-slop + inner monologue).
SAMPLER_PRESET_FIELDS = [
    "temperature", "min_p", "top_p", "top_k",
    "repeat_penalty", "repeat_last_n", "num_ctx", "num_predict",
    "inner_monologue", "ban_phrases",
]


def pick_sampler_fields(settings: dict) -> dict:
    """Keep only known sampler-preset keys, dropping Nones/junk, so a stored
    preset or character default can never smuggle in arbitrary fields."""
    out = {}
    for k in SAMPLER_PRESET_FIELDS:
        if settings.get(k) is not None:
            out[k] = settings[k]
    return out


# Hard ceilings so a hand-crafted /api/chat body can't ask Ollama for a
# giant KV cache (num_ctx) or runaway decode and OOM/hang the machine.
_CLAMPS = {
    "num_ctx": (256, 131072),
    "num_predict": (16, 8192),
    "top_k": (0, 1000),
    "repeat_last_n": (0, 8192),
    "temperature": (0.0, 3.0),
    "top_p": (0.0, 1.0),
    "min_p": (0.0, 1.0),
    "repeat_penalty": (0.0, 2.0),
}


def normalize_num_predict(value: object) -> int:
    """Return the bounded output limit shared by budgeting and generation."""
    lo, hi = _CLAMPS["num_predict"]
    try:
        limit = int(value)
    except (TypeError, ValueError, OverflowError):
        limit = DEFAULTS["num_predict"]
    return max(lo, min(hi, limit))


def build_options(settings: dict) -> dict:
    """Always send a bounded output limit; filter and clamp optional keys."""
    opts = {"num_predict": normalize_num_predict(settings.get("num_predict"))}
    for k in OLLAMA_OPTION_KEYS:
        v = settings.get(k)
        if v is None:
            continue
        if k in _CLAMPS:
            lo, hi = _CLAMPS[k]
            try:
                v = max(lo, min(hi, type(lo)(v) if isinstance(lo, int) else float(v)))
            except (TypeError, ValueError):
                continue
        opts[k] = v
    return opts
