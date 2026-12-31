"""Spot work offers sent through the contact form.

Freelancers and agencies find LANTERN's job post on Upwork (or just the site) and
pitch design, UX/UI or development work through the contact form instead of
applying there. Those messages go to the inbox's Work offers folder, away from
players' messages and the unread count, and the sender is told to apply through
Upwork.

It's a heuristic, tuned to catch pitches rather than feedback: "the sidebar UI is
cluttered on my phone" stays in the inbox; "I'm a senior UX designer, here's my
portfolio, happy to deliver for $500" doesn't. Nothing is thrown away: the admin can
move a message between the folders, and that choice sticks. Messages the admin
hasn't moved are sorted when they're read, so a better filter sorts old ones too.
"""
from __future__ import annotations

import re

INBOX = "inbox"
OFFERS = "offers"
FOLDERS = (INBOX, OFFERS)

# Naming a freelance marketplace is enough on its own: players don't.
_MARKETPLACE = re.compile(
    r"\b(?:upwork|fiverr|toptal|peopleperhour|freelancer\.com|guru\.com|99designs|contra\.com)\b", re.I)

# The work on offer: design, UX/UI, development, marketing.
_WORK = re.compile(
    r"\b(?:ux|ui|design(?:er|ers|ing)?|re-?design|figma|wireframes?|mock-?ups?|prototypes?|"
    r"landing pages?|web ?sites?|front-?end|back-?end|full-?stack|developers?|development|"
    r"seo|marketing|branding|logo|audit)\b", re.I)

# Selling it. Each kind counts once; a pitch has at least two.
_SELLING = (
    # a price: $500, 500 USD, ₹40,000
    re.compile(r"(?:[$€£₹]|\b(?:usd|eur|gbp|inr)\b)\s?\d"
               r"|\d[\d,.]*\s?(?:[$€£₹]|\b(?:usd|eur|gbp|inr|dollars)\b)", re.I),
    # how it's charged
    re.compile(r"\b(?:hourly rate|fixed[- ]price|retainer|invoice|free quote|get a quote|pricing starts)\b"
               r"|\b(?:my|our) (?:rates?|pricing)\b(?!\s*limit)"
               r"|\d\s?(?:usd\s?)?(?:per|an|/)\s?(?:hour|hr)\b", re.I),
    # who's selling
    re.compile(r"\b(?:my|our) (?:portfolio|agency|studio|services|company|clients|case stud(?:y|ies)|work samples?)\b"
               r"|\bhire (?:me|us)\b"
               r"|\bi(?:'|’)?m an? (?:freelance|professional|senior|expert|experienced|ui|ux|web|product|graphic)\b"
               r"|\bwe(?: are|'re|’re) an? (?:\w+ )?(?:agency|studio)\b"
               r"|\b\d+\+? years? of experience\b", re.I),
    # how a pitch closes
    re.compile(r"\b(?:book|schedule|hop on|jump on) a (?:quick |short )?(?:call|meeting|zoom)\b"
               r"|calendly\.com|wa\.me/"
               r"|\b(?:happy|glad|available|ready) to (?:deliver|start|take this on|work with you|help you)\b"
               r"|\bdeliverables?\b|\bfree (?:audit|mock-?up|consultation|redesign|sample)\b"
               r"|\b(?:need|looking for) an? (?:[\w/]+ )?(?:designer|developer)\?", re.I),
    # a portfolio site
    re.compile(r"\b(?:dribbble\.com|behance\.net|clutch\.co)\b", re.I),
)


def looks_like_work_offer(message: str) -> bool:
    """True when a contact message reads as a pitch for design or development work."""
    text = message or ""
    if _MARKETPLACE.search(text):
        return True
    if not _WORK.search(text):
        return False
    return sum(1 for p in _SELLING if p.search(text)) >= 2


def folder(msg: dict) -> str:
    """The folder a stored contact message is in: the admin's choice, else the filter's."""
    chosen = msg.get("folder")
    if chosen in FOLDERS:
        return chosen
    return OFFERS if looks_like_work_offer(msg.get("message") or "") else INBOX
