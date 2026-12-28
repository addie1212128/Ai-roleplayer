#!/usr/bin/env python3
"""Build a LANTERN dev log as a PDF in the app's look (dark violet, gold, Cinzel).

    python scripts/build_devlog_pdf.py docs/devlogs/devlog-02.md     → docs/devlogs/devlog-02.pdf

The source is markdown with a short header (issue, title, date between --- lines) and a
`<!-- page -->` line between pages. Each page is laid out on its own (US Letter), and the
build stops if a page's text runs past the bottom, so move text to the next page and
rebuild. `> ...` quotes become boxes; images are embedded (an alt text starting "side:" sits
the picture beside the text). Needs the `markdown` package
and Playwright + Chromium; the fonts come from Google Fonts, as in the app.
"""
from __future__ import annotations

import base64
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
FONTS = ("https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700"
         "&family=Cormorant+Garamond:ital,wght@1,500;1,600&family=Inter:wght@400;600;700&display=swap")
LANTERN_SVG = ("<svg viewBox='0 0 32 32' fill='none' aria-hidden='true'><path d='M13 4h6M16 4v3M9 25h14' "
               "stroke='#c3a8f5' stroke-width='2' stroke-linecap='round'/><path d='M10 10c0-1.5 2.7-3 6-3s6 1.5 6 "
               "3v12c0 1.5-2.7 3-6 3s-6-1.5-6-3V10z' stroke='#c3a8f5' stroke-width='2'/><path d='M16 11c2.2 1.6 "
               "2.2 5.4 0 7-2.2-1.6-2.2-5.4 0-7z' fill='#e8b06a'/></svg>")

CSS = """
@page { size: Letter; margin: 0; }
:root { --bg:#0e0a17; --panel:#191224; --line:#33284c; --ink:#ece6f7; --muted:#a59dc2; --violet:#c3a8f5; --gold:#e8b06a; }
html, body { margin: 0; background: var(--bg); -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 10.6pt/1.62 "Inter", system-ui, sans-serif; color: var(--ink); }
.page { width: 8.5in; height: 11in; box-sizing: border-box; padding: 0.55in 0.72in 0.45in; display: flex;
  flex-direction: column; overflow: hidden; break-after: page; position: relative;
  background: radial-gradient(ellipse 7.5in 4.2in at 85% -6%, rgba(122,92,240,.30), transparent 70%),
              radial-gradient(ellipse 6in 3.6in at -5% 106%, rgba(232,176,106,.11), transparent 70%), var(--bg); }
.page:last-child { break-after: auto; }
.content { flex: 1; overflow: hidden; }
.foot { display: flex; justify-content: space-between; font-size: 7.6pt; letter-spacing: .06em; color: var(--muted);
  border-top: 1px solid var(--line); padding-top: 8px; margin-top: 12px; }
.mast-top { display: flex; justify-content: space-between; align-items: center; }
.brand { display: flex; align-items: center; gap: 10px; font: 700 15pt/1 "Cinzel", Georgia, serif; letter-spacing: .24em; }
.brand svg { width: 30px; height: 30px; }
.issue { font: 600 8pt/1 "Inter", sans-serif; letter-spacing: .2em; color: var(--gold); padding: 7px 12px;
  border: 1px solid rgba(232,176,106,.5); border-radius: 999px; }
h1 { font: italic 600 36pt/1.08 "Cormorant Garamond", Georgia, serif; color: #f7f2ff; margin: 26px 0 8px; }
.rule { display: flex; align-items: center; gap: 10px; color: var(--gold); font-size: 11px; margin: 4px 0 18px; }
.rule i { flex: 1; height: 1px; background: linear-gradient(90deg, rgba(232,176,106,.9), rgba(232,176,106,0)); }
.rule i:first-child { flex: 0 0 34px; background: linear-gradient(90deg, rgba(232,176,106,0), rgba(232,176,106,.9)); }
h2 { font: 700 12.5pt/1.3 "Cinzel", Georgia, serif; letter-spacing: .07em; color: var(--violet); margin: 20px 0 8px; }
h2::before { content: "✦  "; color: var(--gold); }
.content > h2:first-child { margin-top: 0; }
p { margin: 7px 0; }
strong { color: #fff; }
ul, ol { margin: 8px 0; padding-left: 0; }
ul { list-style: none; }
ul li { padding-left: 1.65em; text-indent: -1.65em; margin: 7px 0; }
ol { padding-left: 1.4em; }
ol li { margin: 7px 0; padding-left: .3em; }
ol li::marker { color: var(--gold); font-weight: 700; }
blockquote { margin: 16px 0; padding: 13px 18px; background: color-mix(in srgb, var(--panel) 92%, transparent);
  border: 1px solid var(--line); border-left: 3px solid var(--gold); border-radius: 12px; }
blockquote p:first-child { margin-top: 0; }
blockquote p:last-child, blockquote ul:last-child { margin-bottom: 0; }
blockquote ul li { text-indent: 0; padding-left: 1em; position: relative; }
blockquote ul li::before { content: "•"; color: var(--gold); position: absolute; left: 0; }
figure { margin: 16px 0 4px; }
figure img { width: 100%; display: block; border-radius: 12px; border: 1px solid var(--line);
  box-shadow: 0 0 0 1px rgba(154,108,245,.18), 0 12px 32px rgba(0,0,0,.5); }
figcaption { font-size: 8.4pt; color: var(--muted); text-align: center; margin-top: 8px; font-style: italic; }
figure.side { float: right; width: 34%; margin: 4px 0 12px 24px; }
figure.side img { border-radius: 18px; }
blockquote { clear: both; }
.content::after { content: ""; display: block; clear: both; }
.signoff { margin-top: 18px; font: italic 600 15pt/1.3 "Cormorant Garamond", Georgia, serif; color: #f2ecff; }
.links { margin-top: 16px; font-size: 8.6pt; color: var(--muted); letter-spacing: .03em; }
"""


def parse(src: Path) -> tuple[dict, list[str]]:
    text = src.read_text(encoding="utf-8")
    head = {}
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                head[k.strip()] = v.strip()
        text = text[m.end():]
    pages = [p.strip() for p in re.split(r"^<!--\s*page\s*-->\s*$", text, flags=re.M) if p.strip()]
    return head, pages


def render_page(md_text: str, base: Path) -> str:
    import markdown
    body = markdown.markdown(md_text, extensions=["sane_lists"])

    def figure(m: re.Match) -> str:
        attrs = m.group(1)
        src = re.search(r'src="([^"]+)"', attrs).group(1)
        alt = html.unescape(re.search(r'alt="([^"]*)"', attrs).group(1))
        side = alt.startswith("side:")
        alt = alt[5:].strip() if side else alt
        data = base64.b64encode((base / src).read_bytes()).decode()
        mime = "image/png" if src.endswith(".png") else "image/jpeg"
        return (f'<figure{" class=\"side\"" if side else ""}><img src="data:{mime};base64,{data}" '
                f'alt="{html.escape(alt)}"><figcaption>{html.escape(alt)}</figcaption></figure>')
    return re.sub(r"<p>\s*<img ([^>]+?)\s*/?>\s*</p>", figure, body)


def build_html(head: dict, pages: list[str], base: Path) -> str:
    issue, title, date = head.get("issue", "?"), head.get("title", ""), head.get("date", "")
    out = []
    for i, md_text in enumerate(pages, 1):
        body = render_page(md_text, base)
        if i == len(pages):        # the last paragraph is the sign-off
            body = re.sub(r"<p>((?:(?!<p>).)*?)</p>\s*$", r'<p class="signoff">\1</p>', body, flags=re.S)
            body += ('<p class="links">LANTERN is for adults (18+) · playlantern.world · '
                     'patreon.com/The_Lantern_</p>')
        mast = ""
        if i == 1:
            mast = (f'<header class="mast"><div class="mast-top"><div class="brand">{LANTERN_SVG}<span>LANTERN</span></div>'
                    f'<div class="issue">DEV LOG #{html.escape(issue)} · {html.escape(date.upper())}</div></div>'
                    f'<h1>{html.escape(title)}</h1><div class="rule"><i></i><b>✦</b><i></i></div></header>')
        out.append(f'<section class="page">{mast}<div class="content">{body}</div>'
                   f'<div class="foot"><span>LANTERN · DEV LOG #{html.escape(issue)} · {html.escape(date)}</span>'
                   f'<span>{i} / {len(pages)}</span></div></section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>LANTERN Dev Log #{html.escape(issue)}</title>'
            f'<link rel="stylesheet" href="{FONTS}"><style>{CSS}</style></head><body>{"".join(out)}</body></html>')


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python scripts/build_devlog_pdf.py docs/devlogs/devlog-NN.md")
    src = Path(sys.argv[1]).resolve()
    out = src.with_suffix(".pdf")
    head, pages = parse(src)
    page_html = build_html(head, pages, src.parent)
    from browser_test import _detect_chrome
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=_detect_chrome() or None, args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 816, "height": 1056})
        try:
            pg.set_content(page_html, wait_until="networkidle", timeout=20000)
        except Exception:               # no network: carry on with the fonts installed here
            pg.set_content(page_html, wait_until="domcontentloaded")
        pg.evaluate("document.fonts.ready")
        over = pg.evaluate("[...document.querySelectorAll('.content')].map((c, i) => "
                           "c.scrollHeight > c.clientHeight + 1 ? (i + 1) + ' (' + (c.scrollHeight - c.clientHeight) + 'px)' : '')"
                           ".filter(Boolean)")
        if over:
            b.close()
            sys.exit(f"Too much on page {', '.join(over)}: move some text to the next page and rebuild.")
        pg.pdf(path=str(out), width="8.5in", height="11in", print_background=True,
               margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
        b.close()
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB, {len(pages)} pages)")


if __name__ == "__main__":
    main()
