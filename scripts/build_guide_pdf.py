#!/usr/bin/env python3
"""Build docs/HOW_LANTERN_WORKS.pdf from docs/HOW_LANTERN_WORKS.md.

The markdown is the source: edit it, then run this. Screenshots (docs/img/guide-*.jpg)
are embedded; retake them with scripts/guide_screenshots.py. Needs the `markdown`
package and Playwright + Chromium (the browser test's setup).

    python scripts/build_guide_pdf.py
"""
from __future__ import annotations

import base64
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "HOW_LANTERN_WORKS.md"
OUT = ROOT / "docs" / "HOW_LANTERN_WORKS.pdf"
sys.path.insert(0, str(ROOT / "tests"))
# The app's own fonts (as static/index.html loads them); offline, the installed fallbacks are used.
FONTS = ("https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600;700"
         "&family=Inter:ital,wght@0,400;0,600;0,700;1,400&display=swap")

CSS = """
@page { size: A4; margin: 18mm 17mm 20mm; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 10pt/1.58 "Inter", system-ui, sans-serif; color: #1d1a26; margin: 0; }
h1 { font: 600 34pt/1.08 "Cormorant Garamond", Georgia, serif; color: #33206f; margin: 0 0 10px;
     padding-bottom: 12px; border-bottom: 3px solid #e2b04a; letter-spacing: .01em; }
h1 + p { color: #5d5870; font-size: 10.6pt; margin-top: 12px; }
h2 { font: 700 15pt/1.3 "Inter", sans-serif; color: #4a2fa8; margin: 24px 0 10px; padding-left: 12px;
     border-left: 4px solid #7c5cf0; break-after: avoid; clear: both; }
h3 { font: 700 11.5pt/1.3 "Inter", sans-serif; color: #5b3fc4; margin: 18px 0 6px; break-after: avoid; }
p { margin: 8px 0; }
ul, ol { margin: 6px 0 10px; padding-left: 22px; }
li { margin: 3px 0; }
li::marker { color: #7c5cf0; }
strong { color: #14111c; }
em { color: #3a3550; }
code { font: 9.4pt "DejaVu Sans Mono", monospace; background: #f1edfb; padding: 1px 5px; border-radius: 4px; }
hr { display: none; }      /* the markdown's section rules; headings already divide the page */
table { width: 100%; border-collapse: collapse; margin: 10px 0 14px; font-size: 9.6pt; break-inside: auto; }
th, td { text-align: left; vertical-align: top; padding: 7px 10px; border: 1px solid #e0dbef; }
th { background: #efeafd; color: #33206f; font-weight: 700; }
tr { break-inside: avoid; }
td:first-child { font-weight: 600; white-space: nowrap; width: 1%; }
blockquote { margin: 12px 0; padding: 10px 14px; background: #fdf8ec; border-left: 4px solid #e2b04a; color: #4b4436; }
figure { margin: 12px 0 14px; break-inside: avoid; text-align: center; }
figure img { width: 88%; border-radius: 10px; box-shadow: 0 4px 18px rgba(30, 16, 70, .18);
             border: 1px solid #d9d2ee; }
figure.side { float: right; width: 31%; margin: 2px 0 10px 18px; }     /* phone-sized shots sit beside the text */
figure.side img { width: 100%; }
figure.panel { width: 36%; }
figcaption { font-size: 8.6pt; line-height: 1.4; color: #6b6680; margin-top: 6px; font-style: italic; }
"""


def build_html() -> str:
    import markdown
    body = markdown.markdown(SRC.read_text(encoding="utf-8"), extensions=["tables", "sane_lists"])

    def figure(m: re.Match) -> str:           # <p><img></p> → a captioned figure, image inlined
        attrs = m.group(1)
        src = re.search(r'src="([^"]+)"', attrs).group(1)
        alt = html.unescape(re.search(r'alt="([^"]*)"', attrs).group(1))
        data = base64.b64encode((SRC.parent / src).read_bytes()).decode()
        mime = "image/png" if src.endswith(".png") else "image/jpeg"
        side = " side panel" if "panel" in src else " side" if any(k in src for k in ("phone", "call")) else ""
        return (f'<figure class="shot{side}"><img src="data:{mime};base64,{data}" alt="{html.escape(alt)}">'
                f"<figcaption>{html.escape(alt)}</figcaption></figure>")
    body = re.sub(r"<p>\s*<img ([^>]+?)\s*/?>\s*</p>", figure, body)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>How LANTERN works</title>'
            f'<link rel="stylesheet" href="{FONTS}"><style>{CSS}</style></head><body>{body}</body></html>')


def main():
    from browser_test import _detect_chrome
    from playwright.sync_api import sync_playwright
    page_html = build_html()
    footer = ('<div style="width:100%;font:8pt Inter,sans-serif;color:#8a85a0;padding:0 17mm;'
              'display:flex;justify-content:space-between"><span>How LANTERN works</span>'
              '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=_detect_chrome() or None, args=["--no-sandbox"])
        pg = b.new_page()
        try:
            pg.set_content(page_html, wait_until="networkidle", timeout=20000)
        except Exception:               # no network: carry on with the fonts installed here
            pg.set_content(page_html, wait_until="domcontentloaded")
        pg.evaluate("document.fonts.ready")
        pg.pdf(path=str(OUT), format="A4", print_background=True, display_header_footer=True,
               header_template="<span></span>", footer_template=footer,
               margin={"top": "18mm", "bottom": "20mm", "left": "17mm", "right": "17mm"})
        b.close()
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
