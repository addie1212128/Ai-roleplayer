#!/usr/bin/env python3
"""Screenshots for docs/HOW_LANTERN_WORKS.md (saved to docs/img/guide-*.jpg).

Runs a throwaway copy of LANTERN against the browser test's stand-in model, seeds a
short sample story, and photographs the main screens. Needs Playwright + Chromium,
like tests/browser_test.py. Then rebuild the PDF with scripts/build_guide_pdf.py.

    python scripts/guide_screenshots.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img"
sys.path.insert(0, str(ROOT))
sys.argv = [sys.argv[0]]

spec = importlib.util.spec_from_file_location("bt", ROOT / "tests" / "browser_test.py")
bt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bt)          # a temp data folder + the stand-in model server

TAVERN = [
    {"role": "assistant", "content": "*Aria sets a mug down in front of you while rain drums on the tavern's thick "
     "windows.* \"You look like the storm chewed you up and spat you out. First drink's on the house. The second "
     "one, you tell me why you're here.\""},
    {"role": "user", "content": "I wipe the rain from my face and slide a folded map across the bar. \"I'm looking "
     "for the old lighthouse on Gull Point. They say you know the road.\""},
    {"role": "assistant", "content": "*She doesn't touch the map. Her eyes flick to the door, then back to you.* "
     "\"Everybody who asks about Gull Point wants the same thing, and nobody comes back with it.\" *She leans "
     "closer.* \"So what are you willing to pay for a road that doesn't want to be found?\""},
    {"role": "user", "content": "\"Whatever it costs. My brother went out there three weeks ago.\""},
    {"role": "assistant", "content": "*Something in her face softens, just for a breath.* \"Three weeks.\" *She "
     "unfolds the map at last and taps the place where the coastline breaks.* \"Then we leave at first light. "
     "And you're buying the second drink.\""},
]
DRIFT = [
    {"role": "assistant", "content": "*Captain Vale doesn't look up from the nav console.* \"You're the stowaway. "
     "Sit. Touch nothing.\""},
    {"role": "user", "content": "\"Technically I'm a paying passenger. I just paid the wrong person.\""},
]


def main():
    import httpx
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    oport, aport = 11641, 8651
    # The stand-in model server also plays the pod's voice server (so the phone button shows
    # and a call can be photographed); its spoken clips last 4 s, long enough to catch.
    _wav = bt._wav_bytes
    bt._wav_bytes = lambda seconds, rate=24000, frames=None: _wav(4.0 if frames is None else seconds, rate, frames)
    bt.CALL_POD.update(stt=True, say="Are you still at the tavern? I can hear the rain where you are.")
    os.environ["RP_TTS_URL"] = f"http://127.0.0.1:{oport}"
    bt.start_fake_ollama(oport); bt.wait_up(f"http://127.0.0.1:{oport}/api/tags")
    bt.start_app(aport, oport); bt.wait_up(f"http://127.0.0.1:{aport}/")
    base = f"http://127.0.0.1:{aport}"
    chars = {c["name"]: c for c in httpx.get(base + "/api/characters").json()}
    aria = next(c for n, c in chars.items() if n.startswith("Aria"))
    vale = next(c for n, c in chars.items() if n.startswith("Captain"))
    httpx.post(base + "/api/stories", json={"title": "The Long Drift", "character_id": vale["id"],
                                           "character_name": vale["name"], "model": "mistral-nemo:12b",
                                           "messages": DRIFT})
    tavern = httpx.post(base + "/api/stories", json={"title": "Rain at the Gilded Stag", "character_id": aria["id"],
                                                    "character_name": aria["name"], "model": "mistral-nemo:12b",
                                                    "messages": TAVERN}).json()
    mic = bt.TMP / "fake-mic.wav"
    bt._fake_mic_file(mic)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=bt.CHROME or None, args=[
            "--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={mic}%noloop"])

        def shot(pg, name, **kw):          # one image pixel per CSS pixel keeps the files small
            time.sleep(0.8)
            pg.screenshot(path=str(OUT / f"guide-{name}.jpg"), type="jpeg", quality=82, scale="css", **kw)

        # Drawn at 2x, so the close-up of the story panel stays sharp.
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="dark")
        pg = ctx.new_page()
        pg.goto(base + "/#/home")
        try:
            pg.wait_for_selector("#welcome-modal:not(.hidden)", timeout=3000); pg.click("#welcome-close")
        except Exception:
            pass
        pg.wait_for_selector("#page-home .cover-card", timeout=8000)
        shot(pg, "home")
        pg.goto(base + "/#/story/" + tavern["id"])
        pg.wait_for_function("document.querySelectorAll('#messages .msg').length >= 5", timeout=8000)
        shot(pg, "story")
        pg.click("#context-btn")
        time.sleep(0.8)
        pg.screenshot(path=str(OUT / "guide-story-panel.jpg"), type="jpeg", quality=82,
                      clip={"x": 1100, "y": 0, "width": 340, "height": 390})
        pg.keyboard.press("Escape")
        pg.evaluate("navigate('#/create')")
        pg.wait_for_function("document.body.dataset.page === 'create'", timeout=5000)
        pg.fill("#cr-concept", "A displaced prince, protective of me, fond of old poetry.")
        pg.click("#cr-draft")
        pg.wait_for_function("document.querySelector('#cr-name').value === 'Caelan Vael'", timeout=8000)
        shot(pg, "creator")
        pg.evaluate("navigate('#/preferences/content')")
        pg.wait_for_function("document.body.dataset.page === 'preferences'", timeout=5000)
        shot(pg, "limits")
        ctx.close()

        ctx = b.new_context(**p.devices["iPhone 13"], color_scheme="dark")
        pg = ctx.new_page()
        pg.goto(base + "/#/story/" + tavern["id"])
        try:
            pg.wait_for_selector("#welcome-modal:not(.hidden)", timeout=3000); pg.click("#welcome-close")
        except Exception:
            pass
        pg.wait_for_function("document.querySelectorAll('#messages .msg').length >= 5", timeout=8000)
        shot(pg, "phone")
        pg.wait_for_selector("#call-btn:not(.hidden)", timeout=8000)      # last: the call adds two lines
        pg.click("#call-btn")
        pg.wait_for_function("document.querySelector('#call').dataset.phase === 'speaking'", timeout=20000)
        pg.evaluate("document.querySelector('#toast').classList.add('hidden')")   # a passing note
        shot(pg, "call")
        pg.click("#call-end")
        ctx.close()
        b.close()
    print("saved:", ", ".join(sorted(x.name for x in OUT.glob("guide-*.jpg"))))


if __name__ == "__main__":
    main()
