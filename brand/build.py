#!/usr/bin/env python3
"""Build the Tilawah mark assets from the two traced qalam strokes.

Everything downstream is generated from brand/_paths.json, so the master and
the favicon can never drift apart. Run after any change to the artwork:

    uv run --with pillow --with numpy --with svgpathtools python3 brand/build.py
"""
import json, pathlib, subprocess, re
import subprocess as _sp, json as _json
import numpy as np
from svgpathtools import parse_path, wsvg

HERE = pathlib.Path(__file__).resolve().parent
OUT  = HERE
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

PAPER, INK, GOLD = "#FCF8F1", "#1A1A2D", "#CDAA55"
# Reversed treatment for dark grounds. The ink stroke measures 1.07:1 against
# a near-black field, which is not low contrast so much as absent; cream takes
# it to 15.1:1. The gold already holds at 8.3:1 and is kept, so the two-colour
# idea survives the inversion. Geometry is untouched.
CREAM, NEARBLACK = "#EFE9DC", "#14141D"
BOX  = 512                 # master canvas
# Outline added to the small cut, in master units. Measured at 16px: the gold
# stroke falls to 10 pixels when the master is simply scaled down, which is
# most of the way to invisible. The tighter frame recovers it to 13 and this
# outline to 18; going further to 14 units bought one more pixel and started
# closing the paper gap between the two strokes.
SMALL_BOLD = 10
PAD  = 0.085               # breathing room on the long side

raw = json.load(open(HERE/'_paths.json'))

def bbox(paths):
    xs, ys = [], []
    for d in paths:
        x0,x1,y0,y1 = parse_path(d).bbox(); xs += [x0,x1]; ys += [y0,y1]
    return min(xs), max(xs), min(ys), max(ys)

def fit(paths, box=BOX, pad=PAD):
    """Centre the artwork in a square, scaled to leave `pad` on the long side."""
    x0,x1,y0,y1 = bbox(paths.values())
    w, h = x1-x0, y1-y0
    s = (box*(1-2*pad)) / max(w,h)
    tx = (box - w*s)/2 - x0*s
    ty = (box - h*s)/2 - y0*s
    return {k: transform(d, s, tx, ty) for k,d in paths.items()}

ARGS = {'M':1, 'L':1, 'C':3, 'Z':0}        # points per command
TOK  = re.compile(r'[MLCZ]|-?\d+(?:\.\d+)?')

def transform(d, s, tx, ty):
    """Scale and translate a path of absolute M/L/C/Z commands.

    Emitted as "C x1,y1 x2,y2 x3,y3" with real separators. An earlier version
    only put a comma between a point's own x and y, so the y of one point ran
    straight into the x of the next and the parser read a different curve.
    """
    toks = TOK.findall(d)
    out, i = [], 0
    while i < len(toks):
        cmd = toks[i]; i += 1
        n = ARGS[cmd] * 2
        nums = [float(v) for v in toks[i:i+n]]; i += n
        pts = [f"{nums[k]*s+tx:.2f},{nums[k+1]*s+ty:.2f}" for k in range(0, n, 2)]
        out.append(cmd + (" " + " ".join(pts) if pts else ""))
    return " ".join(out)

P = fit(raw)

def svg(body, box=BOX, bg=None, extra=""):
    g = f'<rect width="{box}" height="{box}" fill="{bg}"/>' if bg else ''
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box} {box}" '
            f'width="{box}" height="{box}">{extra}{g}'
            f'{body}</svg>\n')

def strokes(paths, ink=INK, gold=GOLD, bold=0):
    b = ''
    for name, col in (('ink',ink), ('gold',gold)):
        e = f' stroke="{col}" stroke-width="{bold}" stroke-linejoin="round"' if bold else ''
        b += f'<path d="{paths[name]}" fill="{col}"{e}/>'
    return b

# ---------------------------------------------------------------- masters
(OUT/'mark.svg').write_text(svg(strokes(P)))

# One flat colour, as currentColor: inlined in a page it takes the surrounding
# ink, and as a plain <img> it falls back to the attribute below. Hard-coding
# the dark ink made it invisible on a near-black ground, which is exactly one
# of the two grounds it has to survive.
# The dark-ground master: same paths, reversed ink.
(OUT/'mark-dark.svg').write_text(svg(strokes(P, ink=CREAM, gold=GOLD)))

mono = svg(strokes(P, ink='currentColor', gold='currentColor'))
(OUT/'mark-mono.svg').write_text(
    mono.replace('<svg ', f'<svg color="{INK}" ', 1))

# A separate cut for small sizes. It is NOT the master scaled down, and it is
# not meant to be looked at large: at 512 it reads as chunky, which is the
# point - it is drawn for a 16px box where the master's hairlines vanish.
# Outlines, not a stroke around a fill: the silhouette is then defined by the
# path itself and cannot change with a renderer that treats stroke differently.
_sp.run(["uv","run","--with","pillow","--with","potracer","--with","numpy",
         "--with","svgpathtools","python3", str(HERE/'_outline16.py'),
         str(SMALL_BOLD)], cwd=HERE.parent, capture_output=True)
raw16 = _json.loads((HERE/'_paths16.json').read_text())
(OUT/'mark-16.svg').write_text(svg(strokes(fit(raw16, pad=0.03))))

# ------------------------------------------------------------- the lockup
# The wordmark is outlined, not set as live text with an embedded font. The
# previous file drew correctly in Chrome and came back from review as
# missing-glyph boxes in another renderer; outlines remove the question.
_sp.run(["uv","run","--with","uharfbuzz","--with","fonttools","--with","brotli",
         "python3", str(HERE/'_wordmark.py')], cwd=HERE.parent, capture_output=True)
WM = _json.loads((HERE/'_wordmark.json').read_text())

def place(paths, x, y, h):
    """Put artwork at (x,y) with a given height, keeping its aspect."""
    x0,x1,y0,y1 = bbox(paths.values())
    sc = h/(y1-y0)
    return {k: transform(d, sc, x-x0*sc, y-y0*sc) for k,d in paths.items()}

MH = 200                                   # mark height
CS = MH//2                                 # clear space: half the mark height
_x0,_x1,_y0,_y1 = bbox(raw.values())
mw = MH*(_x1-_x0)/(_y1-_y0)                # mark width at that height

wx0,wx1,wy0,wy1 = bbox([WM['d']])          # the outlined name, as drawn
ww, wh = wx1-wx0, wy1-wy0

# The canvas is derived from the content, so the keep-out rule is true by
# construction rather than asserted and then violated. The old file had the
# name's descenders four pixels outside its own guide.
CONTENT_W = mw + CS + ww
CONTENT_H = max(MH, wh)
LW, LH = round(CONTENT_W + 2*CS), round(CONTENT_H + 2*CS)

mark_y = CS + (CONTENT_H - MH)/2
MK = place(raw, LW - CS - mw, mark_y, MH)          # RTL: the mark leads, right
word_dx = CS - wx0                                  # name sits to its left
word_dy = CS + (CONTENT_H - wh)/2 - wy0

lock = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {LW} {LH}"
     width="{LW}" height="{LH}">
  <title>تِلَاوَة</title>
  <rect width="{LW}" height="{LH}" fill="{PAPER}"/>

  <!-- keep-out: nothing enters this margin. 0.5 x mark height on every side.
       The box below encloses the complete lockup, name included. -->
  <rect x="{CS}" y="{CS}" width="{LW-2*CS}" height="{LH-2*CS}"
        fill="none" stroke="{GOLD}" stroke-width="2" stroke-dasharray="8 8"
        opacity=".5"/>

  {strokes(MK)}
  <path d="{WM['d']}" fill="{INK}"
        transform="translate({word_dx:.2f},{word_dy:.2f})"/>
</svg>
'''
(OUT/'lockup.svg').write_text(lock)

# The lockup paints its own ground, so it cannot sit on a dark page. The
# reversed pair ships alongside it rather than leaving a white block.
dark_lock = (lock.replace(f'fill="{PAPER}"', f'fill="{NEARBLACK}"')
                 .replace(f'fill="{INK}"',   f'fill="{CREAM}"'))
(OUT/'lockup-dark.svg').write_text(dark_lock)

# ------------------------------------------------------------- rasters
def shot(src_svg, px, out_png, bg=None):
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
        "--hide-scrollbars", "--force-device-scale-factor=1",
        f"--default-background-color={bg or '00000000'}",
        "--virtual-time-budget=5000", f"--window-size={px},{px}",
        f"--screenshot={out_png}", f"file://{src_svg}"],
        capture_output=True)

def sized(paths, px, pad, bg, dest, bold=0, ink=INK):
    tmp = OUT/'_tmp.svg'
    tmp.write_text(svg(strokes(fit(raw, box=px, pad=pad), ink=ink, bold=bold),
                       box=px, bg=bg))
    shot(tmp, px, dest, 'FCF8F1' if bg else None)
    tmp.unlink()

sized(raw, 512, PAD,  None,  OUT/'icon-512.png')
sized(raw, 192, PAD,  None,  OUT/'icon-192.png')
# A transparent PNG cannot adapt to the ground it lands on, so the dark
# treatment ships as its own pair.
sized(raw, 512, PAD,  None,  OUT/'icon-512-dark.png',  ink=CREAM)
sized(raw, 192, PAD,  None,  OUT/'icon-192-dark.png',  ink=CREAM)
# maskable: the platform may crop to a circle, so the art stays inside the
# middle 80% and the ground is opaque.
sized(raw, 512, 0.20, PAPER, OUT/'icon-maskable.png')
sized(raw, 180, 0.12, PAPER, OUT/'apple-touch.png')

# favicon.ico: the small-size cut for 16 and 32, the master at 48 where the
# finer tips survive.
from PIL import Image
import io, struct
small = OUT/'_s.png'; big = OUT/'_b.png'
sized(raw, 128, 0.03, None, small, bold=SMALL_BOLD*(128/512))
sized(raw, 192, PAD,  None, big)

def write_ico(dest, entries):
    """ICO with different artwork per size.

    Pillow's writer resizes one image into every requested size, which defeats
    the point of drawing a separate small cut: 16 and 32 take the fat cut, 48
    takes the master, where the finer tips still survive.
    """
    blobs = []
    for px, src in entries:
        buf = io.BytesIO()
        Image.open(src).convert('RGBA').resize((px, px), Image.LANCZOS)\
             .save(buf, format='PNG')
        blobs.append((px, buf.getvalue()))
    head = struct.pack('<HHH', 0, 1, len(blobs))
    off = len(head) + 16*len(blobs)
    dirs, data = b'', b''
    for px, blob in blobs:
        dirs += struct.pack('<BBBBHHII', px % 256, px % 256, 0, 0, 1, 32,
                            len(blob), off)
        off += len(blob); data += blob
    dest.write_bytes(head + dirs + data)

write_ico(OUT/'favicon.ico', [(16, small), (32, small), (48, big)])

# The same cuts in the reversed treatment. An .ico carries one artwork per
# size and cannot respond to the browser's theme, so dark chrome needs its
# own file; at 16px the ink stroke otherwise merges into the tab.
sized(raw, 128, 0.03, None, small, bold=SMALL_BOLD*(128/512), ink=CREAM)
sized(raw, 192, PAD,  None, big,  ink=CREAM)
write_ico(OUT/'favicon-dark.ico', [(16, small), (32, small), (48, big)])
small.unlink(); big.unlink()

# One SVG that answers for both. This is the favicon, not the brand master:
# a media query belongs here and does not belong in mark.svg.
adaptive = svg(
    f'<style>'
    f'.i{{fill:{INK}}}.g{{fill:{GOLD}}}'
    f'@media (prefers-color-scheme: dark){{.i{{fill:{CREAM}}}}}'
    f'</style>'
    f'<path class="i" d="{P["ink"]}"/><path class="g" d="{P["gold"]}"/>')
(OUT/'favicon.svg').write_text(adaptive)

# ------------------------------------------------------------- the stamp
# A review that cannot name the build it looked at produces findings nobody
# can place. Every file carries the same short id, derived from the artwork
# and this script, and MANIFEST.txt records a hash per file.
import hashlib, datetime
seed = (HERE/'_paths.json').read_bytes() + pathlib.Path(__file__).read_bytes()
BUILD = hashlib.sha256(seed).hexdigest()[:8]
DATE  = datetime.date.today().isoformat()

for f in sorted(OUT.glob('*.svg')):
    t = f.read_text()
    if '<!-- tilawah ' not in t:
        f.write_text(t.replace('<svg ', f'<!-- tilawah mark · build {BUILD} · '
                                        f'{DATE} -->\n<svg ', 1))

lines = [f"tilawah mark — build {BUILD} — {DATE}", ""]
for f in sorted(OUT.iterdir()):
    if f.suffix in ('.svg','.png','.ico','.webmanifest'):
        h = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
        lines.append(f"{h}  {f.stat().st_size:>8}  {f.name}")
lines += ["", "Quote the build id when reporting on these files."]
(OUT/'MANIFEST.txt').write_text("\n".join(lines) + "\n")

print("\n".join(lines))
# The archive is written from the same inventory, so it cannot disagree with
# it. The previous zip was typed out by hand and silently omitted lockup.svg
# while the manifest listed it.
import zipfile
names = [l.split("  ")[-1] for l in lines[2:] if l and "  " in l]
zp = OUT/f'tilawah-mark-{BUILD}.zip'
for old in OUT.glob('tilawah-mark-*.zip'): old.unlink()
with zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED) as z:
    z.write(OUT/'MANIFEST.txt', 'MANIFEST.txt')
    for n in names:
        z.write(OUT/n, n)
missing = [n for n in names if not (OUT/n).exists()]
assert not missing, f"manifest lists files that do not exist: {missing}"
with zipfile.ZipFile(zp) as z:
    packed = set(z.namelist())
expected = set(names) | {'MANIFEST.txt'}
assert packed == expected, f"archive differs from manifest: {expected ^ packed}"
print(f"\narchive {zp.name}: {len(packed)} files, matches the manifest exactly")
print(f"all assets written · build {BUILD}")
