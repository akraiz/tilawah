#!/usr/bin/env python3
"""Download the Material Symbols the app uses and inline them locally.

Google's material-design-icons, Apache 2.0. Fetched once into
app/data/icons.json as bare path data, then rendered as inline SVG, so the app
needs no icon font, no CDN at runtime, and keeps working offline. Every symbol
is a single path on a 0 -960 960 960 viewBox, filled with currentColor, which
is why they inherit the surrounding text colour for free.
"""
import json, pathlib, re, sys, urllib.request

SRC = ("https://raw.githubusercontent.com/google/material-design-icons/master/"
       "symbols/web/{n}/materialsymbolsoutlined/{n}_24px.svg")
OUT = pathlib.Path(__file__).resolve().parent.parent / "app" / "data" / "icons.json"

WANT = ["menu", "home", "search", "play_arrow", "pause", "skip_next",
        "skip_previous", "content_copy", "close", "expand_more", "repeat",
        "volume_off", "notes", "play_circle", "open_in_new", "speed",
        "import_contacts", "bookmark", "arrow_back", "arrow_forward",
        "picture_in_picture_alt", "replay", "info"]

icons, bad = {}, []
for n in WANT:
    try:
        req = urllib.request.Request(SRC.format(n=n),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=40) as r:
            svg = r.read().decode("utf-8")
    except Exception as e:
        bad.append((n, str(e)[:60])); continue
    box = re.search(r'viewBox="([^"]+)"', svg)
    paths = re.findall(r'<path[^>]*\sd="([^"]+)"', svg)
    if not paths or not box:
        bad.append((n, "no path/viewBox")); continue
    icons[n] = {"v": box.group(1), "d": paths}
    print(f"  {n:<18} {len(''.join(paths)):5d} chars  viewBox {box.group(1)}")

if bad:
    print("\nFAILED:", bad)
    if not icons:
        sys.exit("nothing fetched")
boxes = {i["v"] for i in icons.values()}
print(f"\n{len(icons)}/{len(WANT)} icons, viewBoxes seen: {boxes}")
OUT.write_text(json.dumps(icons, ensure_ascii=False), encoding="utf-8")
print("wrote", OUT.relative_to(OUT.parent.parent.parent))
