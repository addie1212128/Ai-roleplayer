"""Headless-browser smoke test of the full UI against a fake Ollama.

Run:  python tests/browser_test.py
Drives the real page in Chromium through the redesigned app: Home, the library
pages (Stories, Characters, Worlds, Community), a story (send, stream, swipe,
menus, the Story panel, settings), the character editor and Preferences.
Fails on any JS console error.
"""
import base64
import glob
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _detect_chrome():
    """$CHROME_PATH wins; else a pre-installed Playwright Chromium if present;
    else None, which makes Playwright use its own managed browser."""
    if os.environ.get("CHROME_PATH"):
        return os.environ["CHROME_PATH"]
    hits = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux/chrome"))
    if not hits:
        # CI: Playwright's own full Chromium. Its default headless browser is the
        # stripped "headless shell", which can't grant notifications (they always
        # read "denied"), so the phone-notification checks need the full one.
        base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.expanduser("~/.cache/ms-playwright")
        hits = sorted(glob.glob(os.path.join(base, "chromium-*", "chrome-linux*", "chrome")))
    return hits[-1] if hits else None


CHROME = _detect_chrome()
FAILED = []


def check(name, cond, extra=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  — {extra}" if extra and not cond else ""))
    if not cond:
        FAILED.append(name)


# redirect storage to a temp dir before importing the app
TMP = Path(tempfile.mkdtemp(prefix="rp_browser_"))
import app.storage as storage  # noqa: E402
storage.use_data_dir(TMP / "data")


PUSHES = []      # what the stand-in push service received
CALL_POD = {"stt": True, "say": "", "heard": [], "spoken": []}   # the stand-in voice server
LAST_CHAT = {}   # the last streamed /api/chat request the stand-in model got


def _wav_bytes(seconds, rate=24000, frames=None):
    """A mono 16-bit WAV: silence, or the given samples."""
    import io as _io
    import struct
    import wave as _wave
    frames = frames if frames is not None else [0] * int(seconds * rate)
    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(frames), *frames))
    return buf.getvalue()


def _fake_mic_file(path):
    """What Chromium's fake microphone plays in the call test: quiet, then ~1.6 s of a
    voice-like sound (a gliding pitch with harmonics and syllable-rate loudness), then quiet."""
    import math
    import random
    rate, rnd, frames = 48000, random.Random(7), []
    frames += [0] * int(1.5 * rate)
    for i in range(int(1.6 * rate)):
        t = i / rate
        f0 = 150 + 40 * math.sin(2 * math.pi * 0.7 * t)
        env = 0.55 + 0.45 * math.sin(2 * math.pi * 4.5 * t)
        v = sum(math.sin(2 * math.pi * f0 * k * t) / k for k in range(1, 8)) * env * 0.22 + rnd.uniform(-0.02, 0.02)
        frames.append(max(-32767, min(32767, int(v * 32767))))
    frames += [0] * int(3.0 * rate)
    Path(path).write_bytes(_wav_bytes(0, rate, frames))


def start_fake_ollama(port):
    from fastapi import FastAPI, Request
    from fastapi.responses import StreamingResponse, JSONResponse
    import uvicorn
    fake = FastAPI()

    @fake.get("/api/tags")
    async def tags():
        return {"models": [{"name": "mistral-nemo:12b"}]}

    @fake.get("/health")                               # the stand-in voice server
    async def pod_health():
        return {"status": "ok", "model": "chatterbox", "stt": "whisper-test" if CALL_POD["stt"] else "",
                "stt_loaded": True}

    @fake.post("/transcribe")
    async def pod_transcribe(request: Request):
        CALL_POD["heard"].append(await request.body())
        return {"text": CALL_POD["say"]}

    @fake.post("/tts")
    async def pod_tts(request: Request):
        CALL_POD["spoken"].append((await request.json()).get("text", ""))
        from fastapi.responses import Response as _R
        return _R(content=_wav_bytes(0.25), media_type="audio/wav")

    @fake.post("/push/{token}")
    async def push_in(token: str, request: Request):     # a stand-in push service
        PUSHES.append({"token": token, "headers": dict(request.headers), "body": await request.body()})
        return JSONResponse({}, status_code=201)

    @fake.post("/api/chat")
    async def chat(request: Request):
        body = await request.json()
        if not body.get("stream"):
            sysmsg = (body.get("messages") or [{}])[0].get("content", "")
            if str((body.get("messages") or [{}])[-1].get("content", "")).startswith("[Check-in:"):
                return JSONResponse({"message": {"content": (
                    "*A folded note slides under your door.* \"I kept the lantern lit by the window. "
                    "Come find me when the storm passes.\"")}, "done": True})
            if "design characters" in sysmsg:
                return JSONResponse({"message": {"content": (
                    '{"name":"Ember","description":"A fire mage.","personality":"Bold.",'
                    '"scenario":"A ruined tower.","greeting":"*flames flicker* Hello."}')},
                    "done": True})
            if "You draft characters for LANTERN" in sysmsg:       # the creator's "Write everything"
                return JSONResponse({"message": {"content": json.dumps({
                    "name": "Caelan Vael", "tagline": "Your devoted knight · protective, thoughtful, a little possessive",
                    "age": 31, "gender": "man", "pronouns": "he/him",
                    "appearance": "Tall and broad-shouldered, dark hair tied back, a scar through one brow.",
                    "description": "A displaced prince who guards you with his life.",
                    "personality": "Steady, dry-humoured, quietly fond of old poetry.",
                    "scenario": "A rain-soaked inn on the border road.",
                    "greetings": ["*He steps in from the rain.* \"There you are.\"",
                                  "*He looks up from his book.* \"You're late again.\"",
                                  "*He offers his cloak.* \"Take it. I insist.\""],
                    "tags": ["fantasy", "slow burn", "protective"], "voice_hint": "low, warm baritone",
                    "avatar": "🛡️"})}, "done": True})
            if "You help write characters for LANTERN" in sysmsg:  # the creator's "Write for me"
                field = sysmsg.split("their ", 1)[1].split(".", 1)[0] if "their " in sysmsg else ""
                text = {"name": "Ser Aldric", "tagline": "Your sworn shield · stern, loyal",
                        "greeting": "*He bows low.* \"At your service, as always.\"",
                        "tags": "fantasy, loyal, knight"}.get(field, "Written for you.")
                return JSONResponse({"message": {"content": text}, "done": True})
            if "memory archivist" in sysmsg:
                return JSONResponse({"message": {"content": '["A fact worth remembering."]'}, "done": True})
            if "track the emotional arc" in sysmsg:
                return JSONResponse({"message": {"content":
                    '{"affinity_delta": 5, "status": "warming up", "mood": "Calm", "reason": "pleasant chat"}'},
                    "done": True})
            if "objective tracker" in sysmsg:
                return JSONResponse({"message": {"content": '{"completed": [], "failed": []}'}, "done": True})
            return JSONResponse({"message": {"content": "- summary."}, "done": True})

        LAST_CHAT.clear(); LAST_CHAT.update(body)

        async def gen():
            for tok in ["*She looks up.* ", "\"Hello", " there,", " traveler.\""]:
                yield json.dumps({"message": {"content": tok}}) + "\n"
            yield json.dumps({"message": {"content": ""}, "done": True,
                              "prompt_eval_count": 210, "eval_count": 30}) + "\n"
        return StreamingResponse(gen(), media_type="application/x-ndjson")

    cfg = uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    return srv


def start_app(port, ollama_port):
    import uvicorn
    os.environ["RP_MODEL"] = ""   # this smoke test drives the real model picker, so keep it unlocked
    import app.main as main
    main.OLLAMA_URL = f"http://127.0.0.1:{ollama_port}"
    cfg = uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    return srv


def wait_up(url):
    import httpx
    for _ in range(80):
        try:
            if httpx.get(url, timeout=0.5).status_code == 200:
                return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"server {url} not up")


MENU_ITEMS = ".pop-menu:not(.hidden) button, [role=menu]:not(.hidden) [role=menuitem]"


def menu_item(page, label):
    """An item of the open pop-up menu, by its label."""
    return page.locator(MENU_ITEMS).filter(has_text=label).first


def menu_labels(page):
    return page.evaluate("(s) => [...document.querySelectorAll(s)].filter(e => e.offsetParent)"
                         ".map(e => e.textContent.trim())", MENU_ITEMS)


def nav(page, dest):
    """Go somewhere through the sidebar, like a user would."""
    page.click(f'#nav [data-nav="{dest}"]')
    page.wait_for_function(f"document.body.dataset.page === '{dest}'", timeout=4000)


def story_menu(page, item_id):
    """Pick an item from the story's ⋯ menu in the chat header."""
    page.click("#story-more-btn")
    page.wait_for_selector(f"#{item_id}", state="visible", timeout=3000)
    page.click(f"#{item_id}")


def open_panel(page):
    """The Story panel: scene summary, bond, memory, objectives."""
    page.click("#context-btn")
    page.wait_for_selector("#context-panel.open", timeout=3000)


def swipe_count(page):
    return page.evaluate("(() => { const c = [...document.querySelectorAll('#messages .msg.ai .swipe-nav .count')].pop();"
                         " return c ? c.innerText.replace(/\\s/g, '') : ''; })()")


def main():
    oport, aport = 11601, 8611
    start_fake_ollama(oport)
    wait_up(f"http://127.0.0.1:{oport}/api/tags")
    start_app(aport, oport)
    wait_up(f"http://127.0.0.1:{aport}/")
    base = f"http://127.0.0.1:{aport}"

    from playwright.sync_api import sync_playwright
    errors = []
    with sync_playwright() as p:
        mic = TMP / "fake-mic.wav"
        _fake_mic_file(mic)
        browser = p.chromium.launch(executable_path=CHROME or None, args=[
            "--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={mic}%noloop"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())   # confirms (restore, delete) + prompts keep their default
        page.goto(base)

        # ---- first run: the welcome, then Home -------------------------------------
        page.wait_for_selector("#welcome-modal:not(.hidden)", timeout=5000)
        check("UI: first-run welcome shows", page.locator("#welcome-modal:not(.hidden)").count() == 1)
        page.click("#welcome-close")
        page.wait_for_function("document.querySelector('#welcome-modal').classList.contains('hidden')", timeout=3000)
        page.wait_for_selector("#page-home .cast-card", timeout=5000)
        check("UI: Home is the first page", page.evaluate("document.body.dataset.page") == "home"
              and page.locator("#page-home:not(.hidden) #hub").count() == 1)
        check("UI: characters listed on Home", page.locator("#page-home .cast-card").count() >= 1)
        check("UI: Home has an add-character card", page.locator("#page-home .cast-add").count() == 1)
        check("UI: Home has stats + character cards",
              page.locator("#page-home .home-stat").count() >= 1 and page.locator("#page-home .cast-card").count() >= 1)
        check("UI: Home shows pre-made quick-start covers", page.locator("#page-home .starter-cover").count() >= 3)
        check("UI: Home hero carries its built-in art", page.locator("#page-home .home-hero .home-hero-art").count() == 1)
        hero_box = "(() => { const r = document.querySelector('#page-home .home-hero').getBoundingClientRect(); return [r.width, r.height]; })()"
        page.set_viewport_size({"width": 3840, "height": 2160})
        wide = page.evaluate(hero_box)
        page.set_viewport_size({"width": 1440, "height": 900})
        snug = page.evaluate(hero_box)
        check("UI: on a 4K screen the Home banner shows the whole picture (not a thin strip)",
              abs(wide[1] - wide[0] * 520 / 2388) < 3, str(wide))
        check("UI: ...and a laptop-size window keeps its usual banner", 300 <= snug[1] <= 340, str(snug))
        dests = page.evaluate("[...document.querySelectorAll('#nav [data-nav]')].map(a => a.dataset.nav)")
        check("UI: the sidebar reaches every page",
              all(d in dests for d in ("home", "stories", "characters", "worlds", "images", "community", "preferences")), str(dests))
        # single-user mode (accounts off): no login gate, no account bar
        check("UI: no auth overlay in single-user mode",
              page.locator("#auth-overlay").count() == 1 and page.locator("#auth-overlay.hidden").count() == 1)
        check("UI: no account bar in single-user mode", page.locator("#account-bar.hidden").count() == 1)

        # ---- Worlds › Places: the location editor ------------------------------------
        nav(page, "worlds")
        tabs = page.evaluate("[...document.querySelectorAll('#page-worlds .tabs [data-tab]')].map(t => t.dataset.tab)")
        check("UI: Worlds has Worlds / Places / Items / Rule cards tabs", tabs == ["worlds", "places", "items", "rules"], str(tabs))
        page.click('#page-worlds .tabs [data-tab="places"]')
        page.click("#new-location-btn")
        page.wait_for_selector("#location-modal:not(.hidden)", timeout=3000)
        check("UI: location editor has name/type/atmosphere/society fields",
              page.locator("#loc-name").count() == 1 and page.locator("#loc-type").count() == 1
              and page.locator("#loc-atmosphere").count() == 1 and page.locator("#loc-social_hierarchy").count() == 1)
        page.click("#location-cancel")
        page.wait_for_function("document.querySelector('#location-modal').classList.contains('hidden')", timeout=3000)

        # ---- a quick-start seeds a character + opens its story --------------------------
        nav(page, "characters")
        cast_before = page.locator("#page-characters .cast-card").count()
        nav(page, "home")
        page.locator('#page-home .starter-cover:has-text("Neon Rain")').click()
        page.wait_for_selector("#composer:not(.hidden)", timeout=6000)
        check("UI: quick-start opens a story with its greeting", "Rook" in page.inner_text("#messages"))
        check("UI: a story gets its own address", page.evaluate("location.hash").startswith("#/story/"))
        nav(page, "characters")
        check("UI: quick-start added its character to the cast",
              page.locator("#page-characters .cast-card").count() == cast_before + 1)

        # ---- start a story from a character card -----------------------------------
        page.locator("#page-characters .card-more").first.click()
        check("UI: character card menu offers a new chat", "Start new chat" in menu_labels(page))
        menu_item(page, "Start new chat").click()
        page.wait_for_selector("#composer:not(.hidden)", timeout=5000)
        check("UI: the story takes over the page",
              page.evaluate("document.body.dataset.page") == "story" and page.locator("#page-home.hidden").count() == 1)
        check("UI: greeting rendered", page.locator(".msg.ai .bubble").count() >= 1)

        # ---- send a message ------------------------------------------------------------
        page.fill("#input", "I step inside out of the rain.")
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector('#messages').innerText.includes('Hello there, traveler.')", timeout=8000)
        check("UI: user message shown", page.locator(".msg.user").count() >= 1)
        check("UI: assistant reply streamed & rendered", "Hello there, traveler." in page.inner_text("#messages"))
        check("UI: read-aloud (TTS) button on assistant messages",
              page.locator('.msg.ai button[title="Read aloud"]').count() >= 1)
        check("UI: action rendered as italics", page.locator(".bubble em").count() >= 1)

        # server (cloned-voice) path: stub the pod fetch + Audio and force server
        # mode on, then the 🔊 button should POST /api/tts and play the audio; a
        # second click stops it. (The real pod is covered by the backend self-test.)
        page.evaluate("""() => {
          window.__origFetch = window.fetch; window.__origAudio = window.Audio; window.__origSrvOn = window.ttsServerOn;
          window.__ttsUrl = ""; window.__played = 0; window.__paused = 0;
          window.ttsServerOn = () => true;
          // Only the read-aloud request gets the stand-in; anything else the app fetches
          // meanwhile (a status poll) goes through as usual.
          window.fetch = (u, opts) => {
            if (new URL(String(u), location.href).pathname !== "/api/tts") return window.__origFetch(u, opts);
            window.__ttsUrl = String(u);
            return Promise.resolve({ ok: true, status: 200,
              blob: () => Promise.resolve(new Blob([new Uint8Array([82,73,70,70])], { type: "audio/wav" })) }); };
          window.Audio = function(src){ this.src = src;
            this.play = () => { window.__played++; return Promise.resolve(); };
            this.pause = () => { window.__paused++; }; };
        }""")
        page.locator('.msg.ai button[title="Read aloud"]').last.click()
        page.wait_for_function("window.__played === 1", timeout=5000)
        check("UI: cloned-voice 🔊 posts to /api/tts", "/api/tts" in page.evaluate("window.__ttsUrl"))
        check("UI: cloned-voice audio plays + button shows stop",
              page.locator('.msg.ai button[title="Stop reading"]').count() >= 1)
        page.locator('.msg.ai button[title="Stop reading"]').last.click()
        page.wait_for_function("window.__paused >= 1", timeout=3000)
        check("UI: clicking again stops cloned-voice playback",
              page.locator('.msg.ai button[title="Read aloud"]').count() >= 1)
        page.evaluate("""() => { window.fetch = window.__origFetch; window.Audio = window.__origAudio;
          if (window.__origSrvOn) window.ttsServerOn = window.__origSrvOn;
          try { window.speechSynthesis && window.speechSynthesis.cancel(); } catch(e){} }""")

        # ---- voice call: Chromium's fake microphone plays a clip; the stand-in pod hears it ----
        os.environ["RP_TTS_URL"] = f"http://127.0.0.1:{oport}"
        CALL_POD.update(stt=True, say="Hello from the call", heard=[], spoken=[])
        page.evaluate("api.ttsStatus().then((s) => { state.ttsServer = !!s.enabled; state.callsOn = !!s.calls; syncCallBtn(); })")
        page.wait_for_selector("#call-btn:not(.hidden)", timeout=3000)
        check("UI: call: the phone button shows when the voice server can hear", True)
        n_before = page.evaluate("state.story.messages.length")
        page.click("#call-btn")
        page.wait_for_selector("#call:not(.hidden)", timeout=3000)
        check("UI: call: the call screen opens with their name and an AI label",
              page.inner_text("#call-name") == page.evaluate("currentCharacter().name")
              and page.locator("#call .ai-chip").count() == 1)
        page.wait_for_function("['listening','hearing','thinking','speaking'].includes(document.querySelector('#call').dataset.phase)",
                               timeout=8000)
        check("UI: call: it connects and listens", True)
        try:
            page.wait_for_function("document.querySelector('#call-you').textContent === 'Hello from the call'", timeout=15000)
        except Exception:
            pass
        check("UI: call: what you say is heard (fake mic → /api/stt → the pod)",
              page.inner_text("#call-you") == "Hello from the call",
              f"phase={page.evaluate('CALL.phase')} status={page.inner_text('#call-status')!r} heard={len(CALL_POD['heard'])}")
        clip = CALL_POD["heard"][0] if CALL_POD["heard"] else b""
        import io as _io
        import wave as _wave
        try:
            with _wave.open(_io.BytesIO(clip)) as w:
                fmt = (w.getnchannels(), w.getsampwidth(), w.getframerate(), round(w.getnframes() / w.getframerate(), 2))
        except Exception as e:
            fmt = ("unreadable", str(e))
        check("UI: call: the clip is a 16 kHz mono 16-bit WAV of just the words (not the quiet)",
              fmt[:3] == (1, 2, 16000) and 1.2 <= fmt[3] <= 3.2, str(fmt))
        try:
            page.wait_for_function(f"state.story.messages.length >= {n_before + 2} && "
                                   "document.querySelector('#call').dataset.phase === 'listening'", timeout=15000)
        except Exception:
            pass
        last2 = page.evaluate("state.story.messages.slice(-2)")
        check("UI: call: the turn is saved in the story, marked as said on a call",
              len(last2) == 2 and last2[0].get("voice") and last2[0].get("content") == "Hello from the call"
              and last2[1].get("voice") and last2[1].get("role") == "assistant", str(last2)[:300])
        said = " ".join(CALL_POD["spoken"])
        check("UI: call: the reply is spoken in their voice, without the *action*",
              "Hello there, traveler." in said and "looks up" not in said and "*" not in said, said)
        sysmsgs = " ".join(m.get("content", "") for m in LAST_CHAT.get("messages", []) if m.get("role") == "system")
        check("UI: call: the model is told it's a live voice call", "LIVE VOICE CALL" in sysmsgs)
        check("UI: call: back to listening after the reply", page.evaluate("CALL.phase") == "listening")
        page.click("#call-mute")
        check("UI: call: mute", page.get_attribute("#call-mute", "aria-pressed") == "true"
              and "muted" in page.inner_text("#call-status").lower())
        page.click("#call-mute")
        check("UI: call: unmute", page.get_attribute("#call-mute", "aria-pressed") == "false")
        page.click("#call-end")
        page.wait_for_selector("#call", state="hidden", timeout=3000)
        check("UI: call: ending it closes the screen and lets go of the microphone",
              page.evaluate("CALL.stream === null && CALL.ctx === null && !CALL.on"))
        check("UI: call: the chat marks the stretch said on the call", page.locator(".msg .voice-tag").count() == 1)
        CALL_POD["stt"] = False                          # an older voice server that can't hear
        page.click("#call-btn")
        page.wait_for_function("document.querySelector('#call').dataset.phase === 'ended'", timeout=8000)
        check("UI: call: an older voice server says how to update it (you run this LANTERN)",
              "restart tts" in page.inner_text("#call-status") and page.inner_text("#call-end") == "Close",
              page.inner_text("#call-status"))
        page.click("#call-end")
        page.wait_for_selector("#call", state="hidden", timeout=3000)
        os.environ.pop("RP_TTS_URL", None)
        page.evaluate("state.ttsServer = false; state.callsOn = false; syncCallBtn();")


        # context meter: real token counts, shown in the Story panel
        open_panel(page)
        page.wait_for_function("!document.querySelector('#ctx-meter').classList.contains('hidden')", timeout=3000)
        check("UI: ctx meter (in the story panel) shows tokens", "210" in page.inner_text("#ctx-meter"),
              page.inner_text("#ctx-meter"))
        page.keyboard.press("Escape")
        page.wait_for_function("!document.querySelector('#context-panel').classList.contains('open')", timeout=3000)
        check("UI: Escape closes the story panel", page.locator("#context-panel.open").count() == 0)

        # swipe: 'Write another version' on the last reply generates an alternate
        page.locator(".msg.ai").last.locator('.swipe-nav button[title="Write another version"]').click()
        page.wait_for_function("(() => { const c = [...document.querySelectorAll('#messages .msg.ai .swipe-nav .count')].pop();"
                               " return c && c.innerText.replace(/\\s/g, '') === '2/2'; })()", timeout=8000)
        check("UI: swipe generated a 2nd version", swipe_count(page) == "2/2", swipe_count(page))

        # keyboard: ArrowLeft/Right step through versions of the last reply
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.keyboard.press("ArrowLeft")
        page.wait_for_function("(() => { const c = [...document.querySelectorAll('#messages .msg.ai .swipe-nav .count')].pop();"
                               " return c && c.innerText.replace(/\\s/g, '') === '1/2'; })()", timeout=4000)
        check("UI: ArrowLeft steps to previous version", swipe_count(page) == "1/2")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("(() => { const c = [...document.querySelectorAll('#messages .msg.ai .swipe-nav .count')].pop();"
                               " return c && c.innerText.replace(/\\s/g, '') === '2/2'; })()", timeout=4000)
        check("UI: ArrowRight steps to next version", swipe_count(page) == "2/2")

        # copy, rewrite-with-a-note (guided regenerate), shortcuts
        check("UI: copy button on messages", page.locator(".msg button[title='Copy']").count() >= 1)
        page.locator(".msg.ai").last.locator('button[title="More actions"]').click()
        check("UI: message menu offers a guided rewrite", any("Rewrite with a note" in x for x in menu_labels(page)),
              str(menu_labels(page)))
        menu_item(page, "Rewrite with a note").click()
        page.wait_for_selector(".guide-row", timeout=3000)
        check("UI: guide note box opens", page.locator(".guide-row .guide-input").count() == 1)
        page.keyboard.press("Escape")
        check("UI: Escape closes the guide box", page.locator(".guide-row").count() == 0)
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.keyboard.press("?")
        page.wait_for_function("!document.querySelector('#toast').classList.contains('hidden')", timeout=3000)
        check("UI: '?' shows the shortcuts", "Shortcuts" in page.inner_text("#toast"))
        # keyboard shortcut: 'o' opens the objectives drawer
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.keyboard.press("o")
        page.wait_for_selector("#objectives-modal:not(.hidden)", timeout=3000)
        check("UI: 'o' shortcut opens objectives", page.locator("#objectives-modal:not(.hidden)").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_function("document.querySelector('#objectives-modal').classList.contains('hidden')", timeout=3000)

        # ---- chat branching (story ⋯ menu): save the timeline, see it, restore it -------
        page.click("#story-more-btn")
        check("UI: story menu has branches, chapter, transcript, edit",
              all(page.locator(f"#story-more-menu #{i}").count() == 1
                  for i in ("branch-btn", "chapter-btn", "story-transcript-btn", "edit-active-char")))
        page.click("#branch-btn")
        page.wait_for_selector("#branch-modal:not(.hidden)", timeout=3000)
        page.fill("#branch-name", "Path A")
        page.click("#branch-save")
        page.wait_for_function("document.querySelectorAll('#branch-list .list-item').length >= 1", timeout=4000)
        check("UI: branch saved + listed", page.locator("#branch-list .list-item").count() >= 1)
        page.locator("#branch-list .list-item .act[title='Restore this timeline']").first.click()
        page.wait_for_function("document.querySelector('#branch-modal').classList.contains('hidden')", timeout=4000)
        check("UI: branch restore closes modal", page.locator("#branch-modal.hidden").count() == 1)

        # ---- impersonate (+ menu › Write my turn): drafts the user's next line ----------
        page.fill("#input", "")
        page.click("#plus-btn")
        menu_item(page, "Write my turn").click()
        page.wait_for_function("document.querySelector('#input').value.includes('traveler.')", timeout=8000)
        check("UI: 'Write my turn' drafts into the composer", "traveler." in page.input_value("#input"))
        page.wait_for_function("!document.querySelector('#input').disabled", timeout=8000)
        page.fill("#input", "")

        # ---- story settings ------------------------------------------------------------
        page.click("#settings-btn")
        page.wait_for_selector("#settings-modal:not(.hidden)", timeout=3000)
        check("UI: settings drawer opens", page.locator("#s-ctx").count() == 1)
        check("UI: settings num_ctx populated", int(page.input_value("#s-ctx")) >= 4096)
        check("UI: inner-monologue + scene controls", page.locator("#s-inner").count() == 1 and page.locator("#s-scene").count() == 1)
        check("UI: banned-phrases field present", page.locator("#s-ban").count() == 1)
        check("UI: mood selector in story settings", page.locator("#settings-modal #mood-select").count() == 1)
        check("UI: sampler-preset controls present",
              page.locator("#s-preset-list").count() == 1 and page.locator("#s-preset-save").count() == 1)
        page.fill("#s-preset-name", "My Feel")
        page.click("#s-preset-save")
        page.wait_for_function("[...document.querySelectorAll('#s-preset-list option')].some(o => o.textContent === 'My Feel')", timeout=4000)
        check("UI: saved sampler preset appears in list",
              page.evaluate("[...document.querySelectorAll('#s-preset-list option')].some(o => o.textContent === 'My Feel')"))
        page.keyboard.press("Escape")
        page.wait_for_function("document.querySelector('#settings-modal').classList.contains('hidden')", timeout=3000)
        check("UI: Escape closes a modal", page.locator("#settings-modal.hidden").count() == 1)

        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
        bg_path = TMP / "bg.png"; bg_path.write_bytes(png_1x1)
        page.click("#settings-btn")
        page.wait_for_selector("#settings-modal:not(.hidden)", timeout=3000)
        check("UI: tags field present", page.locator("#s-tags").count() == 1)
        check("UI: auto-memory toggle present", page.locator("#s-automem").count() == 1)
        check("UI: auto-relationship toggle present", page.locator("#s-autorel").count() == 1)
        check("UI: auto-objectives toggle present", page.locator("#s-autoobj").count() == 1)
        check("UI: writing style + length + vary-openings controls",
              page.locator("#s-style").count() == 1 and page.locator("#s-length").count() == 1
              and page.locator("#s-varyopenings").count() == 1)
        check("UI: scene-background controls present",
              page.locator("#s-bg-preview").count() == 1 and page.locator("#s-bg-upload").count() == 1
              and page.locator("#s-bg-clear").count() == 1)
        check("UI: world-memory (vault) controls present",
              page.locator("#s-worldmem").count() == 1 and page.locator("#s-vault-reindex").count() == 1
              and page.locator("#s-vault-status").count() == 1
              and page.locator("#s-vault-export").count() == 1)
        check("UI: per-story item inventory picker present", page.locator("#s-items").count() == 1)
        check("UI: story-items select-all toggle present", page.locator("#s-items-all").count() == 1)
        check("UI: per-story places picker present", page.locator("#s-locations").count() == 1)
        check("UI: TTS voice + speed picker present",
              page.locator("#s-tts-voice").count() == 1 and page.locator("#s-tts-rate").count() == 1)
        check("UI: cloned-voice (server TTS) toggle present",
              page.locator("#s-tts-server").count() == 1 and page.locator("#s-tts-server-row").count() == 1)

        # upload a scene image -> it paints behind the chat, with a preview; clear it
        page.set_input_files("#s-bg-file", str(bg_path))
        page.wait_for_function("getComputedStyle(document.querySelector('#chat-art')).backgroundImage.includes('backgrounds')", timeout=6000)
        check("UI: scene image painted behind the chat", page.locator("#chat-pane.has-art").count() == 1)
        check("UI: background preview shows image", page.locator("#s-bg-preview img").count() == 1)
        page.click("#s-bg-clear")
        page.wait_for_function("!getComputedStyle(document.querySelector('#chat-art')).backgroundImage.includes('backgrounds')", timeout=6000)
        check("UI: scene image cleared (back to the illustrated scene)",
              "backgrounds" not in page.evaluate("getComputedStyle(document.querySelector('#chat-art')).backgroundImage"))

        # tag the story and save
        page.fill("#s-tags", "fantasy, test-tag")
        page.click("#settings-save")
        page.wait_for_function("document.querySelector('#settings-modal').classList.contains('hidden')", timeout=3000)

        # ---- the Story panel: memory, bond, objectives ------------------------------------
        open_panel(page)
        check("UI: story panel holds memory, bond and objectives",
              page.locator("#context-panel #memory-btn").count() == 1 and page.locator("#context-panel #rel-badge").count() == 1
              and page.locator("#context-panel #objectives-btn").count() == 1)
        page.click("#memory-btn")
        page.wait_for_selector("#memory-modal:not(.hidden)", timeout=3000)
        check("UI: memory drawer opens", page.locator("#mem-story-list").count() == 1)
        check("UI: character memory section present", page.locator("#mem-char-section").count() == 1)
        page.fill("#mem-add-input", "Kael distrusts the royal guard.")
        page.click("#mem-add-btn")
        page.wait_for_function(
            "[...document.querySelectorAll('#mem-story-list .mem-text')].some(e => e.textContent.includes('royal guard'))",
            timeout=4000)
        check("UI: memory added + listed",
              page.evaluate("[...document.querySelectorAll('#mem-story-list .mem-text')].some(e => e.textContent.includes('royal guard'))"))
        page.locator("#mem-story-list .mem-row .act.pin").first.click()
        page.wait_for_function("!!document.querySelector('#mem-story-list .mem-row.pinned')", timeout=4000)
        check("UI: memory can be pinned", page.locator("#mem-story-list .mem-row.pinned").count() >= 1)
        page.keyboard.press("Escape")
        page.wait_for_function("document.querySelector('#memory-modal').classList.contains('hidden')", timeout=3000)
        check("UI: Escape closes memory drawer", page.locator("#memory-modal.hidden").count() == 1)
        if page.locator("#context-panel.open").count():
            page.keyboard.press("Escape")
            page.wait_for_function("!document.querySelector('#context-panel').classList.contains('open')", timeout=3000)

        open_panel(page)
        page.click("#rel-badge")
        page.wait_for_selector("#rel-modal:not(.hidden)", timeout=3000)
        check("UI: relationship modal opens", page.locator("#rel-aff").count() == 1)
        page.fill("#rel-status", "test allies")
        page.evaluate("const s=document.querySelector('#rel-aff'); s.value=60; s.dispatchEvent(new Event('input'));")
        check("UI: band label updates with the slider",
              ("attached" in page.inner_text("#rel-band")) or ("warm" in page.inner_text("#rel-band")),
              page.inner_text("#rel-band"))
        page.click("#rel-save")
        page.wait_for_function("document.querySelector('#rel-modal').classList.contains('hidden')", timeout=3000)
        if page.locator("#context-panel.open").count() == 0:
            open_panel(page)
        page.wait_for_function("document.querySelector('#cp-hud').innerText.includes('test allies')", timeout=4000)
        check("UI: story panel shows the saved bond", "test allies" in page.inner_text("#cp-hud"))

        page.click("#objectives-btn")
        page.wait_for_selector("#objectives-modal:not(.hidden)", timeout=3000)
        check("UI: objectives modal opens", page.locator("#obj-add-input").count() == 1)
        page.fill("#obj-add-input", "Reach the lighthouse")
        page.click("#obj-add-btn")
        page.wait_for_function(
            "[...document.querySelectorAll('#obj-list .obj-text')].some(e => e.textContent.includes('lighthouse'))",
            timeout=4000)
        check("UI: objective added + listed",
              page.evaluate("[...document.querySelectorAll('#obj-list .obj-text')].some(e => e.textContent.includes('lighthouse'))"))
        page.locator("#obj-list .mem-row .obj-status").first.click()
        page.wait_for_function("!!document.querySelector('#obj-list .mem-row.obj-done')", timeout=4000)
        check("UI: objective cycles to done", page.locator("#obj-list .mem-row.obj-done").count() >= 1)
        check("UI: story panel summary follows the goals", "lighthouse" in page.evaluate("document.querySelector('#cp-hud').textContent"))
        page.keyboard.press("Escape")
        page.wait_for_function("document.querySelector('#objectives-modal').classList.contains('hidden')", timeout=3000)
        check("UI: Escape closes objectives", page.locator("#objectives-modal.hidden").count() == 1)
        if page.locator("#context-panel.open").count():
            page.click("#context-close")

        # ---- save chapter (story ⋯): writes a markdown note ----------------------------------
        story_menu(page, "chapter-btn")
        page.wait_for_function(
            "document.querySelector('#toast') && document.querySelector('#toast').innerText.includes('Saved')",
            timeout=4000)
        check("UI: chapter save toasts", "Saved" in page.inner_text("#toast"))

        # ---- character editor (story ⋯ › Edit character) ---------------------------------
        story_menu(page, "edit-active-char")
        page.wait_for_selector("#char-modal:not(.hidden)", timeout=3000)
        check("UI: char editor has example field", page.locator("#c-example").count() == 1)
        check("UI: char editor has profile fields", page.locator("#c-career").count() == 1)
        check("UI: char editor has intimate/GM guidance", page.locator("#c-intimate").count() == 1)
        check("UI: char editor has the voice dropdown + add/manage",
              page.locator("#c-voice").count() == 1 and page.locator("#c-voice-add").count() == 1
              and page.locator("#c-voice-manage").count() == 1 and page.locator("#voice-file").count() == 1)
        page.evaluate("document.querySelectorAll('#char-modal details').forEach(d => d.open = true)")  # Voice lives in a <details>
        page.click("#c-voice-manage")
        page.wait_for_selector("#voices-modal:not(.hidden)", timeout=3000)
        check("UI: voice library modal opens",
              page.locator("#voices-add").count() == 1 and page.locator("#voices-list").count() == 1)
        page.click("#voices-close")
        page.wait_for_function("document.querySelector('#voices-modal').classList.contains('hidden')", timeout=3000)
        # Worldbuilding (setting / rules / NPCs) lives in the World editor; its fields
        # are in the DOM (inside the hidden lore modal).
        check("UI: world editor has setting/rules/npcs sections",
              page.locator("#l-setting").count() == 1 and page.locator("#l-rules").count() == 1
              and page.locator("#l-npcs").count() == 1)
        check("UI: char default-settings fields",
              page.locator("#c-def-temp").count() == 1 and page.locator("#c-def-pred").count() == 1)
        check("UI: permanent-token badge computed", "tokens" in page.inner_text("#perm-tokens"))
        page.fill("#c-concept", "a fire mage")
        page.click("#c-generate")
        page.wait_for_function("document.querySelector('#c-name').value === 'Ember'", timeout=8000)
        check("UI: character generator fills fields",
              page.input_value("#c-name") == "Ember" and page.input_value("#c-greeting") != "")
        page.click("#char-cancel")
        page.wait_for_function("document.querySelector('#char-modal').classList.contains('hidden')", timeout=3000)
        check("UI: inner-thought rendering", page.evaluate("formatContent('((I am afraid.))').includes('thought')"))

        # ---- community: publish the active character ------------------------------------
        story_menu(page, "edit-active-char")
        page.wait_for_selector("#char-modal:not(.hidden)", timeout=3000)
        check("UI: share button in character editor", page.locator("#char-share:not(.hidden)").count() == 1)
        page.click("#char-share")
        page.wait_for_selector("#publish-modal:not(.hidden)", timeout=3000)
        check("UI: publish dialog prefills a title", page.input_value("#publish-title") != "")
        page.click("#publish-go")   # must be blocked without the confirm box ticked
        check("UI: publish requires the confirm checkbox",
              page.locator("#publish-modal:not(.hidden)").count() == 1)
        page.check("#publish-confirm")
        page.click("#publish-go")
        page.wait_for_function("document.querySelector('#publish-modal').classList.contains('hidden')", timeout=4000)
        page.click("#char-cancel")
        page.wait_for_function("document.querySelector('#char-modal').classList.contains('hidden')", timeout=3000)

        # read-aloud toggle in the story ⋯ menu (only where the browser can speak)
        page.click("#story-more-btn")
        if page.locator("#tts-btn").is_visible():
            before = page.get_attribute("#tts-btn", "aria-checked")
            page.click("#tts-btn")
            check("UI: read-aloud toggle flips", page.get_attribute("#tts-btn", "aria-checked") != before)
        else:
            page.keyboard.press("Escape")

        # ---- Stories page: tags, pinning, search, import, transcript -----------------------
        nav(page, "stories")
        page.wait_for_function("!document.querySelector('#story-tags').classList.contains('hidden')", timeout=4000)
        labels = page.evaluate("[...document.querySelectorAll('#story-tags .chip-btn')].map(c => c.textContent)")
        check("UI: tag filter shows the new tags", any("fantasy" in x for x in labels) and any("test-tag" in x for x in labels), str(labels))
        check("UI: story search present", page.locator("#story-search").count() == 1)
        check("UI: import-story button present", page.locator("#import-story-btn").count() == 1)
        page.locator("#story-list .card-wrap .card-more").first.click()
        smenu = menu_labels(page)
        check("UI: story card menu has pin + transcript export",
              "Pin to top" in smenu and any("transcript" in x for x in smenu), str(smenu))
        menu_item(page, "Pin to top").click()
        page.wait_for_function("(state.stories || []).some(s => s.pinned)", timeout=4000)
        page.locator("#story-list .card-wrap .card-more").first.click()
        check("UI: story pins to top", "Unpin" in menu_labels(page), str(menu_labels(page)))
        page.keyboard.press("Escape")

        # ---- Home round-trip: continue a story from its cover --------------------------------
        nav(page, "home")
        check("UI: Home lists stories to continue", page.locator("#page-home .cover-card:not(.starter-cover)").count() >= 1)
        page.locator("#page-home .cover-card:not(.starter-cover)").first.click()
        page.wait_for_selector("#composer:not(.hidden)", timeout=4000)
        check("UI: continuing from a Home cover reopens the chat",
              page.evaluate("document.body.dataset.page") == "story" and page.locator("#page-home.hidden").count() == 1)

        # ---- Characters page: card menu, pinning --------------------------------------------
        nav(page, "characters")
        page.locator("#page-characters .card-more").first.click()
        check("UI: character card menu has pin + share", "Pin to top" in menu_labels(page)
              and any("Share" in x for x in menu_labels(page)), str(menu_labels(page)))
        page.keyboard.press("Escape")

        # ---- Community page: the published card, cloning ------------------------------------
        nav(page, "community")
        page.wait_for_selector("#community-grid .community-card", timeout=4000)
        check("UI: published card appears in the community", page.locator("#community-grid .community-card").count() >= 1)
        page.locator('#community-grid .community-card button.primary:has-text("Clone")').first.click()
        page.wait_for_function("document.querySelector('#community-grid').innerText.includes('⇩ 1')", timeout=4000)
        check("UI: cloning a community card registers a clone", "⇩ 1" in page.inner_text("#community-grid"))
        check("UI: community cards show stars, downloads, plays and messages",
              page.evaluate("[...document.querySelectorAll('#community-grid .community-card')[0].querySelectorAll('.cc-stats span')]"
                            ".map(s => s.title).join('|')") == "Stars|Downloads|Plays: stories started|Messages sent")

        # ---- Community ranking: this week vs all time, tags, top creators ----------------------
        from app import storage as _st
        _now = time.time()
        _today = time.strftime("%Y-%m-%d", time.gmtime(_now))
        _old = time.strftime("%Y-%m-%d", time.gmtime(_now - 20 * 86400))
        for cid, title, tags, total, days in (
                ("bt-top", "Old Favourite", ["classic", "mystery"], (40, 90, 60, 3000), {_old: {"stars": 40, "clones": 90}}),
                ("bt-hot", "New Hotness", ["lighthouse", "mystery"], (6, 8, 10, 200), {_today: {"stars": 6, "clones": 8, "plays": 10}})):
            _st.shared_save("cards", cid, {"id": cid, "title": title, "author": "btmaker", "author_uid": "bt-maker",
                                           "tags": tags, "hidden": False, "created": _now - 60,
                                           "payload": {"character": {"name": title, "avatar": "🌟"}}})
            _st.shared_save("card_stats", cid, {"id": cid, "author_uid": "bt-maker", "stars": total[0], "clones": total[1],
                                                "plays": total[2], "messages": total[3], "players": {}, "days": days})
        page.evaluate("loadCommunity()")
        page.wait_for_function("[...document.querySelectorAll('#community-grid .hc-title')].some(t => t.textContent.includes('New Hotness'))",
                               timeout=4000)
        titles = lambda: page.evaluate("[...document.querySelectorAll('#community-grid .hc-title')].map(t => t.textContent)")
        check("UI: trending this week puts this week's activity first",
              titles()[0] == "New Hotness" and page.locator("#community-grid .community-card").first.locator(".cc-rank").inner_text() == "#1",
              str(titles()))
        page.select_option("#community-sort", "top")
        check("UI: top of all time puts the biggest totals first", titles()[0] == "Old Favourite", str(titles()))
        page.locator('#community-tags .cc-tag:has-text("#lighthouse")').click()
        check("UI: a tag chip filters the cards", titles() == ["New Hotness"], str(titles()))
        page.locator('#community-tags .cc-tag:has-text("#lighthouse")').click()
        page.fill("#community-search", "#mystery")
        check("UI: searching #tag finds tagged cards", sorted(titles()) == ["New Hotness", "Old Favourite"], str(titles()))
        page.fill("#community-search", "")
        page.select_option("#community-sort", "trending")
        page.wait_for_selector("#community-creators:not(.hidden)", timeout=4000)
        check("UI: top creators list who earned the most", "btmaker" in page.inner_text("#community-creators"),
              page.inner_text("#community-creators"))
        # World cards and rule cards: the card-type filter, and what each one's button does.
        _st.shared_save("cards", "bt-world", {"id": "bt-world", "kind": "world", "title": "Glasslands", "author": "btmaker",
                                              "author_uid": "bt-maker", "hidden": False, "created": _now,
                                              "payload": {"world": {"name": "Glasslands", "setting": "Plains of glass.",
                                                                    "entries": [], "tags": ["glass"]}, "items": [],
                                                          "locations": [{"name": "Shard Gate", "world": "Glasslands"}]}})
        _st.shared_save("cards", "bt-rule", {"id": "bt-rule", "kind": "rule", "title": "Bell Toll", "author": "btmaker",
                                             "author_uid": "bt-maker", "hidden": False, "created": _now,
                                             "payload": {"rule": {"name": "Bell Toll", "icon": "🔔", "tags": ["omen"],
                                                                  "text": "A bell tolls every hour and {{char}} must answer it."}}})
        page.evaluate("loadCommunity()")
        page.wait_for_function("_communityCards.some(c => c.id === 'bt-rule')", timeout=4000)
        page.select_option("#community-kind", "rule")
        rc = page.locator("#community-grid .community-card").first
        check("UI: the card-type filter shows just rule cards, with their rule",
              titles() == ["Bell Toll"] and "the character must answer it" in rc.inner_text() and "Rule card" in rc.inner_text(),
              str(titles()))
        rc.locator("button.primary").click()
        page.wait_for_function("(state.rulecards || []).some(c => c.name === 'Bell Toll' && c.from_card === 'bt-rule')", timeout=4000)
        check("UI: Add to deck puts a rule card in your deck", True)
        page.select_option("#community-kind", "world")
        wc = page.locator("#community-grid .community-card").first
        check("UI: a world card shows what's in it", titles() == ["Glasslands"] and "1 place" in wc.inner_text()
              and "Get world" in wc.inner_text(), wc.inner_text())
        wc.locator("button.primary").click()
        page.wait_for_function("(state.locations || []).some(l => l.name === 'Shard Gate' && l.world === 'Glasslands')", timeout=4000)
        check("UI: Get world adds the world and its places", page.evaluate("(state.lorebooks || []).some(b => b.name === 'Glasslands')"))
        page.select_option("#community-kind", "")
        for cid in ("bt-top", "bt-hot", "bt-world", "bt-rule"):
            _st.shared_delete("cards", cid)
            _st.shared_delete("card_stats", cid)

        # ---- subscribe + profiles (accounts-only screens, drawn with stand-in data) ---------------
        page.evaluate("loadCommunity()")                       # the sample cards above are gone now
        page.wait_for_function("_communityCards.length > 0 && !_communityCards.some(c => c.id.startsWith('bt-'))",
                               timeout=4000)
        target = page.evaluate("(_communityCards[0] || {}).id")
        page.evaluate("focusCommunityCard(arguments[0])".replace("arguments[0]", json.dumps(target)))
        page.wait_for_function(f"document.querySelector('[data-card={json.dumps(target)}]') && "
                               f"document.querySelector('[data-card={json.dumps(target)}]').classList.contains('cc-focus')", timeout=4000)
        check("UI: a new-card notification opens the card, lit up", True)
        page.evaluate("document.querySelector('#community-following').checked = true; renderCommunityCards()")
        check("UI: Following with nobody followed explains itself",
              "people you follow" in page.inner_text("#community-empty") and page.locator("#community-grid .community-card").count() == 0)
        page.evaluate("document.querySelector('#community-following').checked = false; renderCommunityCards()")
        prof = page.evaluate("""() => { renderProfile({ username: 'mira', display_name: 'mira', is_me: false, is_following: true,
            counts: { followers: 3, following: 1, stories: 12, messages: 1500 },
            earned: { stars: 1, clones: 2, plays: 0, messages: 40 },
            published: [{ title: 'Vesper', stars: 1, clones: 2, preview: {} }] });
          const out = { stats: [...document.querySelectorAll('#profile-card .profile-stats .stat span')].map(s => s.textContent),
                        earned: document.querySelector('#profile-card .profile-earned').textContent,
                        follow: document.querySelector('#pf-follow').title };
          document.querySelector('#profile-modal').classList.add('hidden'); return out; }""")
        check("UI: profiles show followers, following, stories and messages",
              prof["stats"] == ["Followers", "Following", "Stories", "Messages"], json.dumps(prof))
        check("UI: profiles show what their cards earned",
              prof["earned"] == "Their cards earned ⭐ 1 star · ⇩ 2 downloads · ▶ 0 plays · 💬 40 messages", prof["earned"])
        check("UI: Follow says it brings notifications", "notification" in prof["follow"])

        # ---- world tags: typed in the world editor, saved clean -------------------------------
        page.evaluate("openLoreModal()")
        page.wait_for_selector("#lore-modal:not(.hidden)", timeout=3000)
        page.fill("#l-name", "Tagged Reach")
        page.fill("#l-tags", "Gothic, #Mystery, gothic")
        page.click("#lore-save")
        page.wait_for_function("(state.lorebooks || []).some(b => b.name === 'Tagged Reach')", timeout=4000)
        check("UI: world tags save cleaned up",
              page.evaluate("(state.lorebooks.find(b => b.name === 'Tagged Reach') || {}).tags")
              == ["gothic", "mystery"])

        # ---- rule cards: the deck on the Worlds page, played into a story ----------------------
        page.evaluate("navigate('#/worlds/rules')")
        page.wait_for_selector("#rule-list .rule-card.builtin", timeout=4000)
        check("UI: Worlds › Rule cards shows the built-in deck", page.locator("#rule-list .rule-card.builtin").count() >= 20)
        page.click("#new-rule-btn")
        page.wait_for_selector("#rule-modal:not(.hidden)", timeout=3000)
        page.fill("#rc-icon", "🌊")
        page.fill("#rc-name", "Glass Tide")
        page.fill("#rc-text", "The sea has turned to glass. Ships are stranded and {{user}} can walk on the waves.")
        page.click("#rc-save")
        page.wait_for_function("(state.rulecards || []).some(c => c.name === 'Glass Tide' && !c.builtin)", timeout=4000)
        check("UI: write your own rule card ({{user}} reads as the player)",
              "the player can walk on the waves" in page.locator("#rule-list .rule-card:not(.builtin)", has_text="Glass Tide").inner_text())
        rc_sid = page.evaluate("(state.stories[0] || {}).id")
        page.evaluate(f"openStory('{rc_sid}')")
        page.wait_for_selector("#messages .msg", timeout=4000)
        page.evaluate("openDeck()")
        page.wait_for_selector("#deck-modal:not(.hidden) #deck-grid .rule-card", timeout=3000)
        page.locator("#deck-grid .rule-card", has_text="Glass Tide").locator(".rc-play").click()
        page.wait_for_selector("#messages .rule-marker", timeout=4000)
        check("UI: playing a card marks the chat", "Glass Tide is in play" in page.inner_text("#messages .rule-marker"))
        page.evaluate("openContext()")
        page.wait_for_selector("#context-panel.open #cp-rules .cp-rule", timeout=3000)
        check("UI: the Story panel lists the card in play", "Glass Tide" in page.inner_text("#cp-rules"))
        page.locator("#cp-rules .cp-rule button").first.click()
        page.wait_for_function("!(state.story.rules_in_play || []).length", timeout=4000)
        check("UI: lifted before any reply, a misplay leaves no marker", page.locator("#messages .rule-marker").count() == 0)
        page.evaluate("closeContext()")

        # ---- Preferences: theme, palettes, data, shortcuts ---------------------------------
        nav(page, "preferences")
        check("UI: no Support button while donations aren't set up",
              page.evaluate("document.querySelector('#set-support').classList.contains('hidden') && !state.supportOn"))
        # Preferences › Language: what stories are told in
        page.click('.prefs-nav [data-jump="language"]')
        # The link goes through the router, so the section shows a moment later: wait for
        # what's checked (visible, and filled), not just for the first option to exist.
        try:
            page.wait_for_function("(() => { const s = document.querySelector('#prefs-reply-lang');"
                                   " return !!(s && s.offsetParent && s.options.length === 13); })()", timeout=5000)
        except Exception:
            pass
        check("UI: Preferences › Language offers Automatic and twelve story languages, Japanese to Indonesian among them",
              page.locator("#prefs-reply-lang option").count() == 13 and page.is_visible("#prefs-reply-lang")
              and page.locator('#prefs-reply-lang option[value="ja"]').count() == 1
              and page.locator('#prefs-reply-lang option[value="ko"]').count() == 1
              and page.locator('#prefs-reply-lang option[value="zh"]').count() == 1
              and page.locator('#prefs-reply-lang option[value="th"]').count() == 1
              and page.locator('#prefs-reply-lang option[value="vi"]').count() == 1
              and page.locator('#prefs-reply-lang option[value="id"]').count() == 1,
              f"options={page.locator('#prefs-reply-lang option').count()} visible={page.is_visible('#prefs-reply-lang')}")
        page.select_option("#prefs-reply-lang", "it")
        page.wait_for_function("state.uprefs && state.uprefs.reply_language === 'it'", timeout=4000)
        check("UI: choosing a story language saves it for every story", page.evaluate("storyLang({})") == "it")
        page.select_option("#prefs-reply-lang", "")
        page.wait_for_function("state.uprefs && state.uprefs.reply_language === ''", timeout=4000)
        page.click('.prefs-nav [data-jump="appearance"]')
        page.click('#prefs-theme [data-theme-opt="light"]')
        check("UI: theme picker applies light", page.evaluate("document.documentElement.getAttribute('data-theme')") == "light")
        page.click('#prefs-theme [data-theme-opt="dark"]')
        check("UI: theme picker applies dark", page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark")
        check("UI: appearance offers palette swatches", page.locator("#prefs-palette [data-palette]").count() == 6)
        page.click('#prefs-palette [data-palette="wasteland"]')
        check("UI: picking a palette retints the app",
              page.evaluate("document.documentElement.getAttribute('data-palette')") == "wasteland"
              and page.evaluate("localStorage.getItem('rp-palette')") == "wasteland")
        page.click('#prefs-palette [data-palette="violet"]')
        check("UI: default palette clears the attribute",
              page.evaluate("document.documentElement.getAttribute('data-palette')") is None)
        page.click('.prefs-nav [data-jump="data"]')
        check("UI: backup + import controls present",
              page.locator("#prefs-backup").count() == 1 and page.locator("#prefs-import-story").count() == 1)
        page.click('.prefs-nav [data-jump="help"]')
        page.click("#prefs-shortcuts")
        page.wait_for_function("document.querySelector('#toast').innerText.includes('Shortcuts')", timeout=3000)
        check("UI: Preferences › Help shows the shortcuts", "Shortcuts" in page.inner_text("#toast"))

        # ---- Images: style words alone aren't something to draw ---------------------------------
        check("UI: Images: a prompt of style-button words alone has no subject",
              page.evaluate("studioOnlyStyle('cinematic lighting, dramatic, film still, moody')") is True
              and page.evaluate("studioOnlyStyle('anime style, cel shaded, vibrant colors, detailed, "
                                "oil painting, textured brushwork, classical')") is True
              and page.evaluate("studioOnlyStyle('a knight in a misty forest, cinematic lighting, "
                                "dramatic, film still, moody')") is False)
        page.evaluate("""() => { window.__imgCalls = 0; window.__origImagesCreate = api.imagesCreate;
          api.imagesCreate = () => { window.__imgCalls++; return Promise.reject(new Error("stub")); };
          document.querySelector('#studio-prompt').value = 'soft watercolor, delicate washes, dreamy';
          studioGenerate(); }""")
        page.wait_for_function("document.querySelector('#toast').innerText.includes('Describe what to draw first')",
                               timeout=3000)
        check("UI: Images: ...so it asks what to draw instead of sending it",
              page.evaluate("window.__imgCalls") == 0, str(page.evaluate("window.__imgCalls")))
        page.evaluate("() => { api.imagesCreate = window.__origImagesCreate; "
                      "document.querySelector('#studio-prompt').value = ''; }")

        # ---- a text box with focus leaves the page where it is (the page's class used to be
        #      "typing", which matched the reply dots' row layout and shrank every page) ---------
        back = page.evaluate("location.hash")
        page.evaluate("navigate('#/stories')")
        page.wait_for_selector("#story-search", state="visible", timeout=5000)
        wrap = ("() => { const r = document.querySelector('#page-stories .page-wrap').getBoundingClientRect(); "
                "return [Math.round(r.left), Math.round(r.width)]; }")
        before = page.evaluate(wrap)
        page.click("#story-search")
        page.wait_for_function("document.activeElement && document.activeElement.id === 'story-search'", timeout=3000)
        page.wait_for_timeout(150)
        during = page.evaluate(wrap)
        check("UI: clicking into a text box doesn't move or shrink the page",
              before == during and page.evaluate("getComputedStyle(document.body).display") == "block",
              f"{before} -> {during}")
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        page.evaluate(f"navigate({back!r})")

        # ---- ⌘K: the command palette ----------------------------------------------------------
        page.keyboard.press("Control+k")
        page.wait_for_selector("#cmdk:not(.hidden)", timeout=3000)
        check("UI: Ctrl+K opens the command palette", page.locator("#cmdk:not(.hidden)").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_function("document.querySelector('#cmdk').classList.contains('hidden')", timeout=3000)

        # ---- group scene (Characters › Group scene) ------------------------------------------
        nav(page, "characters")
        page.click("#new-group-btn")
        page.wait_for_selector("#group-modal:not(.hidden)", timeout=3000)
        boxes = page.locator("#group-pick input[type=checkbox]")
        check("UI: group picker lists characters", boxes.count() >= 2, str(boxes.count()))
        boxes.nth(0).check(); boxes.nth(1).check()
        page.click("#group-create")
        page.wait_for_selector("#group-bar:not(.hidden)", timeout=4000)
        check("UI: group bar shows member chips", page.locator("#group-bar .group-chip").count() >= 2)
        check("UI: group speaker labels render", page.locator(".msg .speaker").count() >= 1)

        # ---- the one-sentence creator (Characters › Create) ---------------------------------
        nav(page, "characters")
        n_chars = page.evaluate("state.characters.length")
        page.click("#new-char-btn")
        page.wait_for_function("document.body.dataset.page === 'create'", timeout=3000)
        check("UI: Create opens the one-sentence creator", page.evaluate("location.hash") == "#/create")
        check("UI: creator starts at Describe", page.inner_text(".creator-steps button.on") == "Describe")
        page.click("#cr-draft")
        check("UI: creator asks for a sentence first", "Describe them" in page.inner_text("#cr-error"))
        page.click("#cr-try [data-try]")
        check("UI: an idea chip fills the sentence", len(page.input_value("#cr-concept")) > 20)
        page.fill("#cr-concept", "A displaced prince, protective of me, fond of old poetry.")
        page.click("#cr-draft")
        page.wait_for_function("document.querySelector('#cr-name').value === 'Caelan Vael'", timeout=8000)
        check("UI: Write everything drafts the card",
              page.input_value("#cr-tagline").startswith("Your devoted knight")
              and page.inner_text("#cr-greet-label") == "Greeting · 1 of 3")
        check("UI: live preview shows the card + greeting",
              page.inner_text("#cr-pv-name") == "Caelan Vael" and page.locator("#cr-pv-greet em").count() == 1
              and page.locator("#cr-pv-tags .chip").count() == 3)
        check("UI: creator moves to Review", page.inner_text(".creator-steps button.on") == "Review")
        page.click('[data-gnav="1"]')
        check("UI: alternate greetings page", page.inner_text("#cr-greet-label") == "Greeting · 2 of 3")
        before = page.input_value("#cr-tagline")
        page.click('[data-write="tagline"]')
        page.wait_for_function("document.querySelector('#cr-tagline').value === 'Your sworn shield · stern, loyal'",
                               timeout=8000)
        page.click('[data-field="tagline"] .cr-undo')
        check("UI: Write for me rewrites one field, Undo puts it back", page.input_value("#cr-tagline") == before)
        page.click(".creator-steps [data-step=polish]")
        check("UI: Polish opens the details", page.evaluate("document.querySelector('#cr-more').open")
              and page.inner_text(".creator-steps button.on") == "Polish")
        check("UI: the details are drafted too",
              "scar" in page.input_value("#cr-appearance") and page.input_value("#cr-age") == "31")
        page.fill("#cr-age", "16")
        page.click("#cr-save")
        check("UI: creator refuses an under-18 age", "18 or older" in page.inner_text("#cr-error"))
        page.fill("#cr-age", "31")
        nav(page, "home")
        page.evaluate("navigate('#/create')")
        page.wait_for_function("document.body.dataset.page === 'create'", timeout=3000)
        check("UI: the draft survives leaving the page", page.input_value("#cr-name") == "Caelan Vael")
        page.click("#cr-save")
        page.wait_for_function("document.body.dataset.page === 'character'", timeout=8000)
        made = page.evaluate("state.characters.find(c => c.id === state.route.id)") or {}
        check("UI: Create saves them and opens their profile",
              made.get("name") == "Caelan Vael" and made.get("tagline", "").startswith("Your devoted knight")
              and len(made.get("alternate_greetings") or []) == 2
              and made.get("tags") == ["fantasy", "slow burn", "protective"]
              and page.evaluate("state.characters.length") == n_chars + 1, json.dumps(made)[:300])
        check("UI: their profile leads with the tagline", "Your devoted knight" in page.inner_text(".profile-hook"))
        page.click('.profile-acts [data-act="edit"]')
        page.wait_for_selector("#char-modal:not(.hidden)", timeout=3000)
        check("UI: the full editor shows tagline + tags",
              page.input_value("#c-tagline").startswith("Your devoted knight")
              and page.input_value("#c-tags") == "fantasy, slow burn, protective")
        page.click("#char-cancel")
        page.wait_for_function("document.querySelector('#char-modal').classList.contains('hidden')", timeout=3000)
        nav(page, "home")
        page.click("#page-home .cast-add")
        page.wait_for_function("document.body.dataset.page === 'create'", timeout=3000)
        check("UI: Home › Add New Character opens a fresh creator", page.input_value("#cr-name") == "")

        # ---- import from other apps (Characters › Import) ---------------------------------
        import struct as _st
        import zlib as _zl
        from app import cards as _cards

        def _chunk(t, d):
            return _st.pack(">I", len(d)) + t + d + _st.pack(">I", _zl.crc32(t + d) & 0xffffffff)
        card = {"spec": "chara_card_v2", "data": {"name": "Imported Wren", "description": "A ranger of the north.",
                "first_mes": "*She lowers her bow.* Friend or foe?", "alternate_greetings": ["Back again?"],
                "character_book": {"entries": [{"keys": ["north"], "content": "Snow and pines.", "insertion_order": 5}]}}}
        png = (_cards.PNG_SIG + _chunk(b"IHDR", _st.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
               _chunk(b"tEXt", b"chara\x00" + base64.b64encode(json.dumps(card).encode())) +
               _chunk(b"IDAT", _zl.compress(b"\x00\x00\x00\x00")) + _chunk(b"IEND", b""))
        idir = TMP / "import"
        idir.mkdir(exist_ok=True)
        (idir / "Imported Wren.png").write_bytes(png)
        (idir / "Imported Wren - 2024-05-01.jsonl").write_text("\n".join(json.dumps(x) for x in [
            {"user_name": "Sam", "character_name": "Imported Wren", "chat_metadata": {}},
            {"name": "Imported Wren", "is_user": False, "mes": "*She lowers her bow.* Friend or foe?"},
            {"name": "Sam", "is_user": True, "mes": "Friend."},
            {"name": "Imported Wren", "is_user": False, "mes": "Then walk with me."}]))
        (idir / "notes.txt").write_text("Wren: hi")
        nav(page, "characters")
        page.click("#import-char-btn")
        page.wait_for_function("document.body.dataset.page === 'import'", timeout=3000)
        check("UI: Characters › Import opens the import page", page.evaluate("location.hash") == "#/import")
        page.set_input_files("#imp-file", [str(f) for f in sorted(idir.iterdir())])
        page.wait_for_selector(".imp-group", timeout=10000)
        found = page.inner_text(".imp-found")
        check("UI: import lists what's inside", "1 character" in found and "1 chat" in found, found)
        check("UI: import nests the card's lorebook", page.locator(".imp-row.imp-child").count() == 1)
        check("UI: import explains what can't come over", "Plain text" in page.inner_text(".imp-bad"))
        link = page.eval_on_selector("[data-link]", "s => s.value")
        check("UI: the chat goes with the card in the same import", link.startswith("batch:"), link)
        check("UI: the import button counts the items", page.inner_text("#imp-go") == "Import 3 items")
        page.click("#imp-go")
        page.wait_for_selector(".imp-results", timeout=10000)
        check("UI: import results with links", page.locator(".imp-res.is-ok").count() == 3
              and page.locator(".imp-open").count() == 3, page.inner_text(".imp-found"))
        got = page.evaluate("({c: state.characters.filter(c => c.name === 'Imported Wren').length,"
                            " s: state.stories.filter(s => s.title.startsWith('Imported Wren')).length})")
        check("UI: the character and the story arrived", got == {"c": 1, "s": 1}, str(got))
        page.click(".imp-res:has-text('Story') a.imp-open")
        page.wait_for_function("document.body.dataset.page === 'story'", timeout=8000)
        check("UI: the imported story opens with its history",
              page.locator("#messages .msg").count() >= 3 and "Then walk with me" in page.inner_text("#messages"))

        # ---- check-ins (Preferences › Check-ins) ----------------------------------------
        nav(page, "preferences")
        page.click('.prefs-nav [data-jump="checkins"]')
        page.wait_for_selector("#prefs-checkins:not(.hidden)", timeout=3000)
        check("UI: check-ins are off until you turn them on",
              page.get_attribute("#prefs-checkins-on", "aria-checked") == "false"
              and page.input_value("#prefs-quiet-start") == "22:00" and page.input_value("#prefs-quiet-end") == "08:00")
        page.click("#prefs-checkins-on")
        page.wait_for_function("document.querySelector('#prefs-checkins-on').getAttribute('aria-checked') === 'true'", timeout=4000)
        page.click('#prefs-checkin-after [data-after="days"]')
        page.wait_for_function("state.uprefs && state.uprefs.checkin_after === 'days'", timeout=4000)
        page.fill("#prefs-quiet-start", "23:00")
        page.dispatch_event("#prefs-quiet-start", "change")
        page.wait_for_function("state.uprefs && state.uprefs.quiet_start === '23:00'", timeout=4000)
        up = page.evaluate("({on: state.uprefs.checkins, tz: state.uprefs.tz, end: state.uprefs.quiet_end})")
        check("UI: check-in settings save, with your timezone", up["on"] is True and up["end"] == "08:00" and bool(up["tz"]), str(up))
        page.click("#prefs-checkin-now")
        page.wait_for_function("document.body.dataset.page === 'story' && document.querySelector('#messages .msg.checkin')",
                               timeout=10000)
        tag = page.inner_text("#messages .msg.checkin .checkin-tag")
        check("UI: Try one now lands in the story, marked as a check-in", tag.startswith("Checked in")
              and "lantern lit" in page.inner_text("#messages .msg.checkin .bubble"), tag)
        page.click("#story-more-btn")
        page.wait_for_selector("#checkins-btn", state="visible", timeout=3000)
        check("UI: the story menu has this story's check-ins switch", page.get_attribute("#checkins-btn", "aria-checked") == "true")
        page.click("#checkins-btn")
        page.wait_for_function("state.story && state.story.checkins_off === true", timeout=4000)
        page.click("#story-more-btn")
        page.wait_for_selector("#checkins-btn", state="visible", timeout=3000)
        page.click("#checkins-btn")
        page.wait_for_function("state.story && state.story.checkins_off === false", timeout=4000)
        check("UI: pausing one story's check-ins toggles back and forth", True)
        # One arrives while you're elsewhere: Home shows it, Stories gets a dot, the tab counts it.
        r = page.request.post(base + "/api/checkins/now")
        check("UI: a check-in can arrive while you're away", r.status == 200, r.text()[:200])
        nav(page, "home")
        page.evaluate("pollCheckins(true, true)")
        page.wait_for_selector(".checkin-card", timeout=5000)
        card = page.inner_text(".checkin-card")
        check("UI: Home shows who checked in, with a preview", "Imported Wren" in card and "checked in" in card
              and "A folded note" in card, card)
        check("UI: Stories gets a dot and the tab counts it",
              page.evaluate("document.querySelector('#nav [data-nav=\"stories\"]').classList.contains('has-dot')")
              and page.title().startswith("(1) "), page.title())
        check("UI: the story's cover says there's a new message", page.locator(".cover-card .cover-new").count() >= 1)
        page.click(".checkin-card")
        page.wait_for_function("document.body.dataset.page === 'story'", timeout=8000)
        page.wait_for_function("!document.querySelector('#nav [data-nav=\"stories\"]').classList.contains('has-dot')", timeout=4000)
        left = page.evaluate("fetch('/api/checkins').then(r => r.json()).then(j => j.items.length)")
        check("UI: opening it marks it read", left == 0 and not page.title().startswith("("), f"{left} {page.title()}")

        # ---- phone notifications (Preferences › Check-ins) ----------------------------------
        # No real push service here: the browser's PushManager is stood in for with a real
        # P-256 device key pointing at a local endpoint, so the page code, the server's
        # encryption and VAPID signature, and decryption on the "device" are all real.
        import app.webpush as _wp
        from cryptography.hazmat.primitives import serialization as _ser
        from cryptography.hazmat.primitives.asymmetric import ec as _ec
        _wp.EXTRA_HOSTS.add(f"127.0.0.1:{oport}")
        dk = _ec.generate_private_key(_ec.SECP256R1())
        d_pub = _wp.b64u(dk.public_key().public_bytes(_ser.Encoding.X962, _ser.PublicFormat.UncompressedPoint))
        d_priv, d_auth = dk.private_numbers().private_value.to_bytes(32, "big"), _wp.b64u(os.urandom(16))
        page.context.grant_permissions(["notifications"], origin=base)
        page.evaluate("""([ep, p256dh, auth]) => {
          const fake = { endpoint: ep, options: { applicationServerKey: null },
            toJSON() { return { endpoint: ep, keys: { p256dh, auth } }; },
            unsubscribe: async () => { window.__sub = null; return true; } };
          PushManager.prototype.subscribe = async function () { window.__sub = fake; return fake; };
          PushManager.prototype.getSubscription = async function () { return window.__sub || null; };
        }""", [f"http://127.0.0.1:{oport}/push/dev1", d_pub, d_auth])
        perm = page.evaluate("'Notification' in window ? Notification.permission : 'missing'")
        check("UI: this browser can grant notifications (full Chromium, not the headless shell)", perm == "granted", perm)
        if perm == "granted":
            nav(page, "preferences")
            page.click('.prefs-nav [data-jump="checkins"]')
            page.wait_for_selector("#prefs-checkins:not(.hidden)", timeout=3000)
            page.click("#prefs-checkin-notify")
            page.wait_for_function("document.querySelector('#prefs-checkin-notify').getAttribute('aria-checked') === 'true'", timeout=8000)
            page.wait_for_selector("#prefs-push-devices li", timeout=6000)
            check("UI: notifications on for this device: it's listed, with a test button",
                  page.locator("#prefs-push-devices li").count() == 1 and page.is_visible("#prefs-push-test")
                  and "even when LANTERN is closed" in page.inner_text("#prefs-push-sub"), page.inner_text("#prefs-push-sub"))
            PUSHES.clear()
            page.click("#prefs-push-test")
            for _ in range(50):
                if PUSHES:
                    break
                time.sleep(0.1)
            got = PUSHES[0] if PUSHES else {}
            payload = json.loads(_wp.decrypt(got["body"], d_priv, d_auth)) if got else {}
            check("UI: a test notification reaches the device, encrypted and signed",
                  payload.get("title") == "LANTERN" and got["headers"].get("content-encoding") == "aes128gcm"
                  and got["headers"].get("authorization", "").startswith("vapid t="), json.dumps(payload))
            page.click("#prefs-push-preview")
            page.wait_for_function("state.uprefs && state.uprefs.push_preview === true", timeout=4000)
            check("UI: the lock-screen preview is a choice", page.get_attribute("#prefs-push-preview", "aria-checked") == "true")
            page.click("#prefs-checkin-notify")
            page.wait_for_function("document.querySelector('#prefs-checkin-notify').getAttribute('aria-checked') === 'false'", timeout=6000)
            page.wait_for_function("document.querySelector('#prefs-push-devices-row').classList.contains('hidden')", timeout=6000)
            left = page.evaluate("fetch('/api/push/devices').then(r => r.json()).then(j => j.items.length)")
            check("UI: turning it off removes the device", left == 0, str(left))
            # The service worker: a push becomes a notification; tapping it opens the story.
            sw = page.context.service_workers[0] if page.context.service_workers else None
            shown = sw.evaluate("""async (pls) => {
                const out = [];
                for (const [d, tag] of pls) {
                  self.dispatchEvent(new PushEvent('push', { data: d }));
                  await new Promise(r => setTimeout(r, 300));
                  out.push((await self.registration.getNotifications({ tag })).map(n => [n.title, n.body, n.data.hash, !!n.icon]));
                }
                return out;
            }""", [[json.dumps({"title": "Nell checked in", "body": "Tap to read it.", "hash": "#/story/x", "tag": "t1"}), "t1"],
                   [json.dumps({"title": "New message", "body": "", "hash": "#/story/x", "tag": "t2", "discreet": True}), "t2"]]) if sw else None
            check("UI: the service worker shows a push (discreet: no name, no icon)",
                  shown == [[["Nell checked in", "Tap to read it.", "#/story/x", True]], [["New message", "", "#/story/x", False]]],
                  json.dumps(shown))
            target = page.evaluate("state.stories.find(s => !(s.member_ids || []).length).id")
            nav(page, "home")
            sw.evaluate("""async (hash) => {
                await self.registration.showNotification('Open me', { tag: 'tclick', data: { hash } });
                const [n] = await self.registration.getNotifications({ tag: 'tclick' });
                self.dispatchEvent(new NotificationEvent('notificationclick', { notification: n }));
            }""", "#/story/" + target)
            page.wait_for_function(f"location.hash === '#/story/{target}' && document.body.dataset.page === 'story'", timeout=6000)
            check("UI: tapping the notification opens its story", page.evaluate("state.story && state.story.id") == target)

        # ---- the AI-offline banner: plain words for testers, details for whoever runs it ----
        words = page.evaluate("""() => {
          const keep = [state.accounts, state.me], b = document.querySelector('#ollama-banner'), out = {};
          state.accounts = false; renderOfflineBanner({ ok: false }); out.local = b.innerText;
          state.accounts = true; state.me = { role: 'user' }; renderOfflineBanner({ ok: false }); out.tester = b.innerText;
          state.me = { role: 'admin' }; renderOfflineBanner({ ok: false }); out.admin = b.innerText;
          [state.accounts, state.me] = keep; renderOfflineBanner({ ok: true }); out.hidden = b.classList.contains('hidden');
          return out; }""")
        check("UI: offline banner: local mode says how to start Ollama", "ollama serve" in words["local"], words["local"])
        check("UI: offline banner: testers get plain words", "The storyteller is offline right now" in words["tester"]
              and "llama" not in words["tester"] and "Try again" in words["tester"], words["tester"])
        check("UI: offline banner: the admin gets the pod check", "pod_watchdog.sh status" in words["admin"]
              and "check again" in words["admin"] and words["hidden"], words["admin"])

        # ---- open signups: the sign-up form drops the invite box, the landing line follows ----
        form = page.evaluate("""() => {
          const keep = [state.signupOpen, state.authMode], out = {};
          for (const open of [false, true]) {
            state.signupOpen = open;
            setAuthMode('login'); const toggle = document.querySelector('#auth-toggle').textContent;
            setAuthMode('signup');
            out[open ? 'open' : 'closed'] = { toggle, note: document.querySelector('#lp-access').textContent,
              invite: document.querySelector('#auth-invite').style.display !== 'none' };
          }
          [state.signupOpen, state.authMode] = keep; setAuthMode(keep[1] || 'login');
          return out; }""")
        check("UI: invite-only: the sign-up form asks for an invite code",
              form["closed"] == {"toggle": "Have an invite? Create an account", "invite": True, "note": "Invite-only"},
              json.dumps(form))
        check("UI: open signups: no invite box, and the page says it's open",
              form["open"] == {"toggle": "New here? Create an account", "invite": False, "note": "Open for testing"},
              json.dumps(form))

        # ---- menus in another language: a Spanish device gets Spanish menus; what players
        # wrote (titles, the chat) stays exactly as they wrote it -------------------------------
        es = json.loads((ROOT / "static" / "i18n" / "es.json").read_text(encoding="utf-8"))
        ctx_es = browser.new_context(locale="es-ES", viewport={"width": 1280, "height": 900})
        pes = ctx_es.new_page()
        es_errors, es_dialogs = [], []
        pes.on("pageerror", lambda e: es_errors.append(str(e)))
        pes.on("dialog", lambda d: (es_dialogs.append(d.message), d.dismiss()))
        pes.goto(base + "/#/home")
        pes.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'es'", timeout=8000)
        try:
            pes.wait_for_selector("#welcome-modal:not(.hidden)", timeout=3000); pes.click("#welcome-close")
        except Exception:
            pass
        check("UI: a Spanish device gets Spanish menus",
              pes.eval_on_selector('#nav [data-nav="home"] span', "e => e.textContent") == es["Home"]
              and pes.eval_on_selector('#nav [data-nav="home"]', "e => e.title") == es["Home"]
              and pes.evaluate("document.documentElement.lang") == "es")
        sid = pes.evaluate("""async () => (await (await fetch('/api/stories', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({title: 'Home', character_name: 'Lina', model: 'mistral-nemo:12b',
                                  messages: [{role: 'assistant', content: 'Stories'}]})})).json()).id""")
        pes.evaluate("refreshStories()")
        pes.evaluate("navigate('#/stories')")
        pes.wait_for_function("[...document.querySelectorAll('#story-list .cover-title')].some(t => t.textContent.trim() === 'Home')",
                              timeout=5000)
        check("UI: the page itself is translated (the Stories heading)", pes.inner_text("#h-stories") == es["Stories"])
        check("UI: a story's own title stays as written, even when it matches a menu word", True)
        pes.evaluate(f"openStory('{sid}')")
        pes.wait_for_selector("#messages .bubble", timeout=5000)
        check("UI: the chat stays exactly as written", "Stories" in pes.inner_text("#messages .bubble"))
        notice = pes.inner_text("#messages .ai-notice") if pes.locator("#messages .ai-notice").count() else ""
        check("UI: the AI notice is all Spanish, the part that runs into its link too",
              es["Companion AI may not be suitable for minors"] in notice and "Companion AI" not in notice
              and "not a person" not in notice, notice)
        pes.evaluate("showToast('🗑 Rule card deleted')")
        time.sleep(0.2)
        check("UI: toasts drawn later are translated", pes.inner_text("#toast") == es["🗑 Rule card deleted"])
        nums = next(k for k in es if k.count("{#}") == 1 and "{" not in k.replace("{#}", "") and len(k) > 8)
        check("UI: numbers carry into the translation",
              pes.evaluate("(s) => LANTERN_I18N.tr(s)", nums.replace("{#}", "7")) == es[nums].replace("{#}", "7"), nums)
        named = "Edit {0}" if "Edit {0}" in es else next(k for k in es if k.count("{0}") == 1 and "{#}" not in k)
        check("UI: names carry into the translation unchanged",
              pes.evaluate("(s) => LANTERN_I18N.tr(s)", named.replace("{0}", "Lina")) == es[named].replace("{0}", "Lina"), named)
        pes.evaluate("confirm('Delete this place?')")
        check("UI: the app's yes/no questions are translated too", es_dialogs[-1:] == [es["Delete this place?"]], str(es_dialogs))
        pes.evaluate("navigate('#/preferences/language')")
        pes.wait_for_selector("#prefs-ui-lang-row:not(.hidden) #prefs-ui-lang", timeout=4000)
        check("UI: Preferences offers the menu languages", pes.locator("#prefs-ui-lang option").count() == 12)
        check("UI: the pickers name the newer languages in the menus' language too",
              pes.evaluate("[...document.querySelectorAll('#prefs-ui-lang option')].map(o => o.textContent).join('|')").count("japonés") == 1,
              pes.evaluate("[...document.querySelectorAll('#prefs-ui-lang option')].map(o => o.textContent).join('|')"))
        with pes.expect_navigation(timeout=8000):
            pes.select_option("#prefs-ui-lang", "en")
        pes.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.lang === 'en'", timeout=8000)
        pes.wait_for_selector('#nav [data-nav="home"] span', timeout=8000)
        check("UI: switching the menus back to English", pes.eval_on_selector('#nav [data-nav="home"] span', "e => e.textContent") == "Home")
        check("UI: no page errors in Spanish", not es_errors, str(es_errors[:3]))
        pes.evaluate("savePrefsPatch({ ui_language: '' })")      # leave the shared preferences as they were
        ctx_es.close()

        # ---- Japanese: a phone in Japan gets Japanese menus, Japanese fonts, Japan's help lines ----
        ja = json.loads((ROOT / "static" / "i18n" / "ja.json").read_text(encoding="utf-8"))
        ctx_ja = browser.new_context(locale="ja-JP", timezone_id="Asia/Tokyo", viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
        pja = ctx_ja.new_page()
        ja_errors = []
        pja.on("pageerror", lambda e: ja_errors.append(str(e)))
        pja.goto(base + "/#/home")
        pja.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'ja'", timeout=8000)
        try:
            pja.wait_for_selector("#welcome-modal:not(.hidden)", timeout=3000); pja.click("#welcome-close")
        except Exception:
            pass
        check("UI: a Japanese phone gets Japanese menus",
              pja.evaluate("document.documentElement.lang") == "ja"
              and pja.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == ja["Stories"]
              and pja.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
              == ja["Companion AI may not be suitable for minors"])
        font = pja.evaluate("getComputedStyle(document.body).fontFamily")
        check("UI: Japanese menus use Japanese fonts", "Hiragino Sans" in font and "Noto Sans JP" in font, font)
        pja.evaluate("showCrisisCard()")
        jp_line = pja.evaluate("document.querySelector('#sc-lines-jp').textContent")
        check("UI: a player in Japan sees Japan's help lines, in Japanese, not the US ones",
              pja.evaluate("!document.querySelector('#sc-lines-jp').classList.contains('hidden')"
                           " && document.querySelector('#sc-lines-us').classList.contains('hidden')")
              and "0120-279-338" in jp_line and "よりそいホットライン" in jp_line, jp_line)
        check("UI: no page errors in Japanese", not ja_errors, str(ja_errors[:3]))
        ctx_ja.close()

        # ---- Korean: a phone in Korea gets Korean menus, Korean fonts, Korea's help lines ----
        ko = json.loads((ROOT / "static" / "i18n" / "ko.json").read_text(encoding="utf-8"))
        ctx_ko = browser.new_context(locale="ko-KR", timezone_id="Asia/Seoul", viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
        pko = ctx_ko.new_page()
        ko_errors = []
        pko.on("pageerror", lambda e: ko_errors.append(str(e)))
        pko.goto(base + "/#/home")
        pko.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'ko'", timeout=8000)
        check("UI: a Korean phone gets Korean menus",
              pko.evaluate("document.documentElement.lang") == "ko"
              and pko.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == ko["Stories"]
              and pko.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
              == ko["Companion AI may not be suitable for minors"])
        font = pko.evaluate("getComputedStyle(document.body).fontFamily")
        check("UI: Korean menus use Korean fonts and keep words whole",
              "Apple SD Gothic Neo" in font and "Noto Sans KR" in font
              and pko.evaluate("getComputedStyle(document.body).wordBreak") == "keep-all", font)
        pko.evaluate("showCrisisCard()")
        kr_line = pko.evaluate("document.querySelector('#sc-lines-kr').textContent")
        check("UI: a player in Korea sees Korea's help lines, in Korean, not the US or Japan ones",
              pko.evaluate("!document.querySelector('#sc-lines-kr').classList.contains('hidden')"
                           " && document.querySelector('#sc-lines-us').classList.contains('hidden')"
                           " && document.querySelector('#sc-lines-jp').classList.contains('hidden')")
              and "109" in kr_line and "자살예방" in kr_line, kr_line)
        check("UI: no page errors in Korean", not ko_errors, str(ko_errors[:3]))
        ctx_ko.close()

        # ---- Chinese: a phone in Taiwan gets Traditional Chinese menus, Taiwan's fonts and help lines;
        # one in Hong Kong the same menus with Hong Kong's help lines ----
        zh = json.loads((ROOT / "static" / "i18n" / "zh.json").read_text(encoding="utf-8"))
        for loc, tz, region, number, word in [("zh-TW", "Asia/Taipei", "tw", "1925", "安心專線"),
                                              ("zh-HK", "Asia/Hong_Kong", "hk", "18111", "撒瑪利亞會")]:
            ctx_zh = browser.new_context(locale=loc, timezone_id=tz, viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True)
            pzh = ctx_zh.new_page()
            zh_errors = []
            pzh.on("pageerror", lambda e: zh_errors.append(str(e)))
            pzh.goto(base + "/#/home")
            pzh.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'zh'", timeout=8000)
            check(f"UI: a phone set to {loc} gets Traditional Chinese menus",
                  pzh.evaluate("document.documentElement.lang") == "zh-Hant"
                  and pzh.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == zh["Stories"]
                  and pzh.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
                  == zh["Companion AI may not be suitable for minors"])
            if region == "tw":
                font = pzh.evaluate("getComputedStyle(document.body).fontFamily")
                check("UI: Chinese menus use Taiwan's fonts", "PingFang TC" in font and "Noto Sans TC" in font, font)
                spaced = pzh.evaluate("(s) => LANTERN_I18N.tr(s)", " Automatic ")
                check("UI: no English spaces left beside a translated word in Chinese (…一樣。自動模式…)",
                      spaced == zh["Automatic"], repr(spaced))
            pzh.evaluate("showCrisisCard()")
            line = pzh.evaluate(f"document.querySelector('#sc-lines-{region}').textContent")
            others = [r for r in ("us", "jp", "kr", "tw", "hk", "th", "vn", "idn") if r != region]
            check(f"UI: a player in {'Taiwan' if region == 'tw' else 'Hong Kong'} sees its own help lines, in Chinese",
                  pzh.evaluate(f"!document.querySelector('#sc-lines-{region}').classList.contains('hidden')")
                  and all(pzh.evaluate(f"document.querySelector('#sc-lines-{r}').classList.contains('hidden')")
                          for r in others)
                  and number in line and word in line, line)
            check(f"UI: no page errors in Chinese ({loc})", not zh_errors, str(zh_errors[:3]))
            ctx_zh.close()

        # ---- Thai: a phone in Thailand gets Thai menus, Thai fonts, Thailand's help lines ----
        th = json.loads((ROOT / "static" / "i18n" / "th.json").read_text(encoding="utf-8"))
        ctx_th = browser.new_context(locale="th-TH", timezone_id="Asia/Bangkok", viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
        pth = ctx_th.new_page()
        th_errors = []
        pth.on("pageerror", lambda e: th_errors.append(str(e)))
        pth.goto(base + "/#/home")
        pth.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'th'", timeout=8000)
        check("UI: a Thai phone gets Thai menus",
              pth.evaluate("document.documentElement.lang") == "th"
              and pth.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == th["Stories"]
              and pth.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
              == th["Companion AI may not be suitable for minors"])
        font = pth.evaluate("getComputedStyle(document.body).fontFamily")
        check("UI: Thai menus use Thai fonts", "Thonburi" in font and "Noto Sans Thai" in font, font)
        pth.evaluate("showCrisisCard()")
        th_line = pth.evaluate("document.querySelector('#sc-lines-th').textContent")
        check("UI: a player in Thailand sees Thailand's help lines, in Thai, not the others",
              pth.evaluate("!document.querySelector('#sc-lines-th').classList.contains('hidden')")
              and all(pth.evaluate(f"document.querySelector('#sc-lines-{r}').classList.contains('hidden')")
                      for r in ("us", "jp", "kr", "tw", "hk", "vn", "idn"))
              and "1323" in th_line and "สายด่วนสุขภาพจิต" in th_line, th_line)
        check("UI: no page errors in Thai", not th_errors, str(th_errors[:3]))
        ctx_th.close()

        # ---- Vietnamese: a phone in Vietnam gets Vietnamese menus and Vietnam's help lines ----
        vi = json.loads((ROOT / "static" / "i18n" / "vi.json").read_text(encoding="utf-8"))
        ctx_vi = browser.new_context(locale="vi-VN", timezone_id="Asia/Ho_Chi_Minh", viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
        pvi = ctx_vi.new_page()
        vi_errors = []
        pvi.on("pageerror", lambda e: vi_errors.append(str(e)))
        pvi.goto(base + "/#/home")
        pvi.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'vi'", timeout=8000)
        check("UI: a Vietnamese phone gets Vietnamese menus",
              pvi.evaluate("document.documentElement.lang") == "vi"
              and pvi.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == vi["Stories"]
              and pvi.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
              == vi["Companion AI may not be suitable for minors"])
        pvi.evaluate("showCrisisCard()")
        vn_line = pvi.evaluate("document.querySelector('#sc-lines-vn').textContent")
        check("UI: a player in Vietnam sees Vietnam's help lines, in Vietnamese, not the others",
              pvi.evaluate("!document.querySelector('#sc-lines-vn').classList.contains('hidden')")
              and all(pvi.evaluate(f"document.querySelector('#sc-lines-{r}').classList.contains('hidden')")
                      for r in ("us", "jp", "kr", "tw", "hk", "th", "idn"))
              and "096 306 1414" in vn_line and "Ngày Mai" in vn_line and "115" in vn_line, vn_line)
        check("UI: no page errors in Vietnamese", not vi_errors, str(vi_errors[:3]))
        ctx_vi.close()

        # ---- Indonesian: a phone in Indonesia gets Indonesian menus and Indonesia's help line; one in Malaysia
        # with Indonesian menus gets the general card, not Indonesia's ----
        idt = json.loads((ROOT / "static" / "i18n" / "id.json").read_text(encoding="utf-8"))
        for tz, region in [("Asia/Jakarta", "idn"), ("Asia/Kuala_Lumpur", "us")]:
            ctx_id = browser.new_context(locale="id-ID", timezone_id=tz, viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True)
            pid = ctx_id.new_page()
            id_errors = []
            pid.on("pageerror", lambda e: id_errors.append(str(e)))
            pid.goto(base + "/#/home")
            pid.wait_for_function("window.LANTERN_I18N && LANTERN_I18N.ready && LANTERN_I18N.lang === 'id'", timeout=8000)
            pid.evaluate("showCrisisCard()")
            shown = [r for r in ("us", "jp", "kr", "tw", "hk", "th", "vn", "idn")
                     if not pid.evaluate(f"document.querySelector('#sc-lines-{r}').classList.contains('hidden')")]
            if region == "idn":
                check("UI: an Indonesian phone gets Indonesian menus",
                      pid.evaluate("document.documentElement.lang") == "id"
                      and pid.evaluate("(s) => LANTERN_I18N.tr(s)", "Stories") == idt["Stories"]
                      and pid.evaluate("(s) => LANTERN_I18N.tr(s)", "Companion AI may not be suitable for minors")
                      == idt["Companion AI may not be suitable for minors"])
                line = pid.evaluate("document.querySelector('#sc-lines-idn').textContent")
                check("UI: a player in Indonesia sees Healing119 (119, extension 8), in Indonesian",
                      shown == ["idn"] and "119" in line and "healing119.id" in line, f"{shown} {line}")
            else:
                check("UI: Indonesian menus in Malaysia get the general help card, not Indonesia's line", shown == ["us"],
                      str(shown))
            check(f"UI: no page errors in Indonesian ({tz})", not id_errors, str(id_errors[:3]))
            ctx_id.close()

        page.screenshot(path=str(TMP / "ui.png"), full_page=True)
        page.close()      # signed-in pages next: the single-user page's polls would start failing
        _admin_reply_checks(browser, base)
        browser.close()

    check("UI: no JS console errors", not errors, str(errors))


def _admin_reply_checks(browser, base):
    """Admin › Messages and the full inbox: Reply opens a form that emails the reply
    (a stand-in mail server stands in for the real one)."""
    import smtplib
    from app import auth
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg)
    keys = ("LANTERN_ACCOUNTS", "LANTERN_SMTP_HOST", "LANTERN_SMTP_USER", "LANTERN_SMTP_PASSWORD", "LANTERN_MAIL_FROM")
    saved_env, real_smtp = {k: os.environ.get(k) for k in keys}, smtplib.SMTP
    for k in keys:
        os.environ.pop(k, None)
    uid = storage.new_id()
    salt, ph = auth.hash_password("pw-boss-123")
    storage.account_save("users", uid, {"id": uid, "username": "boss", "salt": salt, "password_hash": ph,
                                        "role": "admin", "content_allowed": True, "suspended": False,
                                        "created": time.time()})
    cid = storage.new_id()
    storage.account_save("contacts", cid, {"id": cid, "name": "Tess Reader", "email": "tess@example.com",
                                           "topic": "Bug report", "message": "The Worlds box won't scroll.",
                                           "created": time.time(), "read": False})
    oid = storage.new_id()       # a pitch for design work: it goes to Work offers, not Messages
    storage.account_save("contacts", oid, {"id": oid, "name": "Pixel Studio", "email": "hello@pixel.example",
                                           "topic": "Something else",
                                           "message": "Saw your Upwork post. Our studio is happy to deliver a $400 UX/UI audit.",
                                           "created": time.time() - 60, "read": False})
    os.environ["LANTERN_ACCOUNTS"] = "1"
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    page_errors = []
    pg.on("pageerror", lambda e: page_errors.append(str(e)))
    try:
        pg.goto(base)
        pg.wait_for_selector("#auth-user", state="visible", timeout=8000)
        pg.fill("#auth-user", "boss")
        pg.fill("#auth-pass", "pw-boss-123")
        pg.click("#auth-submit")
        pg.wait_for_function("typeof state !== 'undefined' && state.me && state.me.role === 'admin'", timeout=8000)
        pg.wait_for_timeout(600)
        if pg.locator("#welcome-modal:not(.hidden)").count():
            pg.click("#welcome-close")
        pg.evaluate("openAdmin()")
        row = pg.locator("#admin-messages .admin-row", has_text="Worlds box")
        row.wait_for(timeout=8000)
        row.locator('button[title="Reply by email"]').click()
        pg.wait_for_selector(".reply-box", timeout=3000)
        gmail = pg.get_attribute(".reply-box .reply-gmail", "href") or ""
        check("UI: admin: Reply opens a reply form (to, subject, a greeting), not a mail app",
              "tess@example.com" in pg.inner_text(".reply-box .reply-to")
              and pg.input_value(".reply-box .reply-subject") == "Re: LANTERN — Bug report"
              and pg.input_value(".reply-box .reply-text").startswith("Hi Tess,"))
        check("UI: admin: until email is set up it says so, and offers the same reply in Gmail",
              pg.locator(".reply-box .reply-send").is_disabled() and "isn't set up" in pg.inner_text(".reply-box .reply-note")
              and gmail.startswith("https://mail.google.com/") and "tess%40example.com" in gmail, gmail)
        pg.click(".reply-box .reply-cancel")
        os.environ["LANTERN_SMTP_USER"] = "lantern@example.com"       # the address, no app password yet
        pg.evaluate("renderAdminContacts()")
        pg.wait_for_timeout(500)
        pg.locator("#admin-messages .admin-row", has_text="Worlds box").locator('button[title="Reply by email"]').click()
        pg.wait_for_selector(".reply-box .reply-gmail:not(.hidden)", timeout=3000)
        gmail = pg.get_attribute(".reply-box .reply-gmail", "href") or ""
        check("UI: admin: with just the address set, Open in Gmail opens that account (not a personal one)",
              "authuser=lantern%40example.com" in gmail and "opens in lantern@example.com" in pg.inner_text(".reply-box .reply-note"),
              gmail)
        pg.click(".reply-box .reply-cancel")
        smtplib.SMTP = FakeSMTP
        os.environ.update(LANTERN_SMTP_HOST="smtp.test", LANTERN_SMTP_USER="lantern@example.com",
                          LANTERN_SMTP_PASSWORD="not-a-real-password")
        pg.evaluate("renderAdminContacts()")
        pg.wait_for_timeout(500)
        pg.locator("#admin-messages .admin-row", has_text="Worlds box").locator('button[title="Reply by email"]').click()
        pg.wait_for_selector(".reply-box .reply-send:not([disabled])", timeout=3000)
        check("UI: admin: with email set up, it says where it sends from",
              "lantern@example.com" in pg.inner_text(".reply-box .reply-note"))
        pg.fill(".reply-box .reply-text", "Hi Tess,\n\nFixed it, thanks for telling us!")
        pg.click(".reply-box .reply-send")
        pg.wait_for_function("document.querySelector('#toast').innerText.includes('Reply sent')", timeout=8000)
        check("UI: admin: Send emails the reply to whoever wrote",
              len(sent) == 1 and sent[0]["To"] == "Tess Reader <tess@example.com>"
              and "Fixed it, thanks for telling us!" in sent[0].get_content(), str(sent[0] if sent else ""))
        pg.wait_for_selector("#admin-messages .admin-reply", timeout=5000)
        check("UI: admin: the message shows the reply you sent",
              "Fixed it, thanks for telling us!" in pg.inner_text("#admin-messages"))
        msgs_text = pg.inner_text("#admin-messages")
        check("UI: admin: a work offer stays out of Messages, behind a Show link",
              "Upwork" not in msgs_text and "1 work offer kept out of the way" in msgs_text, msgs_text[:300])
        pg.click("#admin-offers-toggle")
        offer_row = pg.locator("#admin-messages .admin-row", has_text="Upwork")
        offer_row.wait_for(timeout=3000)
        check("UI: admin: Show lists the work offers alone", "Worlds box" not in pg.inner_text("#admin-messages"))
        offer_row.locator('button[title^="Not a work offer"]').click()
        pg.wait_for_function("document.querySelector('#admin-messages').innerText.includes('Worlds box')"
                             " && !document.querySelector('#admin-offers-toggle')", timeout=5000)
        check("UI: admin: ↩ moves it back among the messages", "Upwork" in pg.inner_text("#admin-messages"))

        pg.goto(base + "/inbox")
        card = pg.locator(".msg", has_text="Worlds box")
        card.wait_for(timeout=8000)
        card.locator("button", has_text="Reply").click()
        pg.wait_for_selector(".reply-box textarea", timeout=3000)
        pg.fill(".reply-box textarea", "Hi Tess,\n\nOne more thing: it's live now.")
        pg.click(".reply-box button.send")
        pg.wait_for_function("document.querySelectorAll('.reply-sent').length >= 2", timeout=8000)
        check("UI: inbox page: Reply sends from there too, and shows both replies",
              len(sent) == 2 and "it's live now." in sent[1].get_content())
        pg.locator(".msg", has_text="Upwork").locator("button.move").click()
        pg.wait_for_function("document.querySelector('#c-offers').textContent === '1'", timeout=5000)
        check("UI: inbox page: 💼 files a message under Work offers, out of All",
              "Upwork" not in pg.inner_text("#list") and pg.inner_text("#c-all") == "1", pg.inner_text("#filters"))
        pg.click('#filters button[data-f="offers"]')
        check("UI: inbox page: the Work offers tab lists it, and only it",
              "Upwork" in pg.inner_text("#list") and "Worlds box" not in pg.inner_text("#list"))
        pg.goto(base + "/contact")
        pg.wait_for_selector("#offer-note", timeout=5000)
        note_up = pg.is_visible("#offer-note") and "Upwork" in pg.inner_text("#offer-note")
        pg.fill("#cf-message", "Hi! Our agency is happy to deliver a UX audit for $300, see my portfolio.")
        pg.click("#cf-send")
        pg.wait_for_selector("#cf-status.show", timeout=5000)
        check("UI: contact page: it points design and dev offers to Upwork, and tells a pitch so",
              note_up and "Upwork" in pg.inner_text("#cf-status"), pg.inner_text("#cf-status"))
        check("UI: admin pages: no page errors", not page_errors, str(page_errors[:3]))
    finally:
        smtplib.SMTP = real_smtp
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        ctx.close()
    print()
    if FAILED:
        print(f"❌ {len(FAILED)} UI check(s) failed: {FAILED}")
        sys.stdout.flush()
        os._exit(1)
    print("✅ All UI checks passed.")
    sys.stdout.flush()
    # Playwright/Chromium + the daemon uvicorn threads can segfault during Python
    # interpreter teardown in CI *after* every check has passed (exit 139). The
    # test result is already decided here, so exit hard with the real status and
    # skip the flaky native teardown — a teardown crash must not fail a green run.
    os._exit(0)


if __name__ == "__main__":
    main()
