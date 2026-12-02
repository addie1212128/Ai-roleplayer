"""Launch the AI Roleplayer web app locally.

Run with:  python run.py
Then open: http://localhost:8000

By default it binds to 127.0.0.1 (this machine only). If you set HOST to a
non-loopback address (e.g. HOST=0.0.0.0 to reach it from your phone), the app
would otherwise be reachable with NO authentication — so a one-time access
token is generated and required. The token is printed below and included in
the URL this script opens.
"""
import os
import secrets
import webbrowser
from threading import Timer
from urllib.parse import urlencode

import uvicorn

from app.auth import shared_api_token

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}

def _open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    if not HOST.strip():
        raise SystemExit("HOST must be a non-blank bind address.")

    token = shared_api_token()
    # Set the token before Uvicorn imports app.main.
    if HOST not in _LOOPBACK and not token:
        token = os.environ["RP_TOKEN"] = secrets.token_urlsafe(16)

    url = f"http://localhost:{PORT}/"
    if token:
        url += "?" + urlencode({"token": token})

    print("\n🎭  AI Roleplayer")
    if token:
        print("    An access token is required. Open this exact URL (keep it private):")
    else:
        print("    Open your browser at:")
    print(f"      {url}")
    print("    Press Ctrl+C to stop.\n")
    Timer(1.2, _open_browser, args=(url,)).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False)
