"""Launch the AI Roleplayer web app locally.

Run with:  python run.py
Then open: http://127.0.0.1:8000

The HTTP listener is local only. For remote access, use an HTTPS proxy
or an encrypted tunnel to the loopback listener.
"""
import os
import webbrowser
from threading import Timer
from urllib.parse import urlencode

import uvicorn


def _open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    if host == "localhost":
        host = "127.0.0.1"
    if host not in {"127.0.0.1", "::1"}:
        raise SystemExit(
            "HOST must be a loopback address (127.0.0.1, localhost, or ::1). "
            "For remote access, use an HTTPS proxy or encrypted tunnel; see README.md."
        )

    port = int(os.environ.get("PORT", "8000"))
    url_host = "[::1]" if host == "::1" else host
    url = f"http://{url_host}:{port}/"
    token = os.environ.get("RP_TOKEN", "").strip()
    if token:
        url += "?" + urlencode({"token": token})

    print("\n🎭  AI Roleplayer")
    if token:
        print("    Keep the access token in this URL private.")
    print(f"    Open your browser at:  {url}")
    print("    Press Ctrl+C to stop.\n")
    Timer(1.2, _open_browser, args=(url,)).start()
    uvicorn.run("app.main:app", host=host, port=port, reload=False)
