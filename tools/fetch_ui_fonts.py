#!/usr/bin/env python3
"""Self-host the two interface fonts so the app keeps working offline.

    Alan Sans  (OFL, Raphaël Ronot & Samar Zureik)  -> interface chrome
    Estedad    (OFL, Amin Abedi / Fontamin)         -> Quranic Unicode text

Why two. Alan Sans covers every label in the interface but not the Quranic
marks: measured against the full Uthmani text it misses 11,500 characters,
among them U+06E5/U+06E6, the small waw and yeh that sit *inside* words like
لَهُۥ. Estedad covers the Uthmani text completely. So the chrome gets Alan Sans
and anything carrying Quranic Unicode gets Estedad. The ayah rasm is untouched:
that still uses the per-page mushaf glyph fonts.

Google serves one woff2 per unicode-range; this mirrors those files and
rewrites the @font-face rules to point at the local copies.
"""
import pathlib, re, sys, urllib.request

HERE = pathlib.Path(__file__).resolve().parent.parent / "app"
OUT = HERE / "fonts" / "ui"
CSS = HERE / "fonts" / "ui.css"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
FAMILIES = {
    "Alan Sans": "https://fonts.googleapis.com/css2?family=Alan+Sans:wght@300..900&display=swap",
    "Estedad":   "https://fonts.googleapis.com/css2?family=Estedad:wght@200..900&display=swap",
}


def get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read() if binary else r.read().decode("utf-8")


OUT.mkdir(parents=True, exist_ok=True)
chunks, total = [], 0
for fam, url in FAMILIES.items():
    css = get(url)
    urls = re.findall(r"url\((https://[^)]+\.woff2)\)", css)
    if not urls:
        sys.exit(f"{fam}: no woff2 in the stylesheet (wrong User-Agent?)")
    slug = fam.lower().replace(" ", "-")
    seen = {}
    for i, u in enumerate(urls):
        name = f"{slug}-{i}.woff2"
        data = get(u, binary=True)
        (OUT / name).write_bytes(data)
        seen[u] = name
        total += len(data)
    for u, name in seen.items():
        css = css.replace(u, f"ui/{name}")
    chunks.append(f"/* {fam} — OFL, mirrored by tools/fetch_ui_fonts.py */\n{css}")
    print(f"  {fam:<11} {len(urls)} subset file(s)")

CSS.write_text("\n".join(chunks), encoding="utf-8")
print(f"\nwrote {CSS.relative_to(HERE.parent)}  "
      f"({len(list(OUT.glob('*.woff2')))} files, {total/1024:.0f} KB)")
