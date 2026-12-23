"""The recall trace: which memories a reply actually drew on.

Every turn the prompt carries the character's remembered facts (as many as fit)
and a few semantically recalled earlier moments (RAG). Sending isn't the same as
using, so a fact or moment counts as *recalled* only when the reply shares
distinctive words with it — "the silver ring on a cord" shows up in a reply that
mentions the ring and the cord. Names, filler and words the user just typed don't
count, so an echo of the question isn't mistaken for memory.

The trace is stored on the reply ({"facts": [...], "moments": [...]}); the chat
marks those replies with a small spark, and the Memory page shows the latest one.
Pure functions, no I/O — cheap enough to run on every reply.
"""
from __future__ import annotations

import re

MAX_FACTS = 5
MAX_MOMENTS = 2
SNIPPET_CHARS = 160

_STOP = set("""
a about above after again against all almost also always am among an and another any
anyone anything are around as at away back be became because been before being below
between both but by can cannot could did do does doing done down during each either
else enough even ever every few for from further get gets getting go goes going gone
got had has have having he her here hers herself him himself his how however i if in
into is it its itself just least less let like made make many may me might mine more
most much must my myself near need never no nor not now of off often on once one only
onto or other our ours ourselves out over own perhaps quite rather really same shall
she should since so some something still such than that the their theirs them
themselves then there these they this those though through thus to too toward towards
under until up upon us very was we well were what whatever when where whether which
while who whom whose why will with within without would yes yet you your yours
yourself yourselves
""".split())

# Words that turn up in nearly every roleplay reply, so sharing them proves nothing.
_COMMON = set("""
eye eyes look looks looked looking smile smiles smiled smiling voice hand hands head
face moment thing things know knew think thought feel felt want wanted say says said
turn turned see saw seen come came take took little bit way time first last right left
side long soft softly quiet quietly slow slowly gentle gently small big good bad new
old day night tonight today yeah okay ok oh ah hmm just almost already enough maybe
sure word words breath breathe breathes lips mouth gaze glance step steps moves move
""".split())


def _stem(w: str) -> str:
    """A light, predictable stemmer: enough to match ring/rings, promise/promised,
    hate/hates/hated. One suffix comes off, then a trailing silent e."""
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 6 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 4 and w.endswith("es") and w[-3] in "sxz":
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    elif len(w) > 5 and w.endswith("ly"):
        w = w[:-2]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


_COMMON_STEMS = {_stem(w) for w in _COMMON}


def _name_words(names) -> set[str]:
    out: set[str] = set()
    for n in names or []:
        for w in re.findall(r"[a-z]+", str(n or "").lower()):
            out.add(_stem(w))
    return out


def content_words(text: str, names=()) -> set[str]:
    """Distinctive word stems: no stopwords, filler, names or very short words."""
    skip = _name_words(names)
    out: set[str] = set()
    for w in re.findall(r"[a-z][a-z'’]+", (text or "").lower()):
        w = w.replace("’", "'").split("'")[0]
        if len(w) < 3 or w in _STOP or w in _COMMON:
            continue
        st = _stem(w)
        if st and st not in skip and st not in _COMMON_STEMS:
            out.add(st)
    return out


def _snippet(chunk: str, shared: set[str], names=()) -> str:
    """The sentence of an earlier moment that best explains why it was recalled."""
    text = re.sub(r"^[^\n:]{1,40}:\s*", "", chunk.strip(), flags=re.M)   # drop "Name:" prefixes
    sentences = [x.strip() for x in re.split(r"(?<=[.!?…])\s+|\n+", text) if x.strip()]
    best = max(sentences or [text], key=lambda x: len(content_words(x, names) & shared))
    best = re.sub(r"\s+", " ", best).strip()
    return best if len(best) <= SNIPPET_CHARS else best[:SNIPPET_CHARS - 1].rstrip() + "…"


def trace(reply: str, memories: list[dict], moments: list[str], names=(),
          user_text: str = "") -> dict:
    """{"facts": [...], "moments": [...]} the reply drew on, or {} when none.

    A remembered fact counts when the reply shares two of its distinctive words
    (one is enough for a fact that only has one or two). An earlier moment is
    longer, so it needs three shared words the user didn't just type."""
    rw = content_words(reply, names)
    if not rw:
        return {}
    facts = []
    for m in memories or []:
        mw = content_words(m.get("text", ""), names)
        if not mw:
            continue
        shared = mw & rw
        if len(shared) >= 2 or (len(shared) == 1 and len(mw) <= 2):
            facts.append((len(shared) / len(mw), len(shared), m))
    facts.sort(key=lambda x: (-x[0], -x[1]))
    out_facts = [{"id": m.get("id"), "scope": m.get("scope"), "text": (m.get("text") or "")[:280],
                  **({"pinned": True} if m.get("pinned") else {})}
                 for _, _, m in facts[:MAX_FACTS]]

    uw = content_words(user_text, names)
    fresh = rw - uw
    out_moments = []
    for chunk in moments or []:
        shared = (content_words(chunk, names) - uw) & fresh
        if len(shared) >= 3:
            snip = _snippet(chunk, shared, names)
            if snip and snip not in out_moments:
                out_moments.append(snip)
        if len(out_moments) >= MAX_MOMENTS:
            break

    out = {}
    if out_facts:
        out["facts"] = out_facts
    if out_moments:
        out["moments"] = out_moments
    return out


def merge(a: dict, b: dict) -> dict:
    """Union of two traces (a reply that was continued keeps both halves' recall)."""
    if not a:
        return dict(b or {})
    if not b:
        return dict(a)
    facts, seen = [], set()
    for f in (a.get("facts") or []) + (b.get("facts") or []):
        k = f.get("id") or f.get("text")
        if k not in seen:
            seen.add(k)
            facts.append(f)
    moments = list(dict.fromkeys((a.get("moments") or []) + (b.get("moments") or [])))
    out = {}
    if facts:
        out["facts"] = facts[:MAX_FACTS]
    if moments:
        out["moments"] = moments[:MAX_MOMENTS]
    return out
