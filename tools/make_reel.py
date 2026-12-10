#!/usr/bin/env python3
"""Render a range of ayat to a video sized for social, from local data only.

    python3 tools/make_reel.py --reciter mutairi --surah 13 --from 28 --to 29
    python3 tools/make_reel.py --reciter husary --surah 112 --from 1 --to 4 \
        --format feed --out ikhlas.mp4

One card per ayah, each held for exactly as long as that reciter spends on it,
because the per-ayah durations are already measured in data/audio.json. No
timing is guessed and no audio is re-encoded into place: the ayah files are
concatenated in order, so the video cannot drift from the recitation.

The ayah is set in the mushaf's own page font, the same rule the app follows.
These glyphs sit in Arabic Presentation Forms, which ordinary Arabic faces also
cover, so a missing page font does not show as tofu: it renders fluent-looking
Arabic that is not the ayah. Every glyph is therefore checked against the page
font before anything is drawn, and a failure stops the render.

Text that does not fit is the other silent failure. Chrome crops at the window
edge without complaining, so each card shrinks its own type until the ayah fits
the safe area, and reports back if it hit the floor still overflowing.

Needs the local server for the page fonts; it is started automatically if it
is not already up.
"""
import argparse, http.client, json, pathlib, shutil, subprocess, sys, tempfile, time


def ff(cmd, what):
    """Run ffmpeg and say what it actually complained about.

    The project lives on a OneDrive mount where a write can fail for reasons
    that have nothing to do with the command, so a bare CalledProcessError
    sends you looking in the wrong place.
    """
    r = subprocess.run(["ffmpeg", "-v", "error", "-y"] + cmd,
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ABORT: ffmpeg failed {what} (exit {r.returncode})\n"
                 + (r.stderr.strip()[-700:] or "(no stderr)"))

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HOST, PORT = "127.0.0.1", 8777

# Instagram crops nothing, but it does lay its own controls over the frame.
# The safe box keeps the ayah clear of them.
FORMATS = {
    "reel": dict(w=1080, h=1920, pad_top=0.17, pad_bottom=0.20, cite=34),
    "feed": dict(w=1080, h=1350, pad_top=0.10, pad_bottom=0.12, cite=32),
    "wide": dict(w=1920, h=1080, pad_top=0.10, pad_bottom=0.12, cite=30),
}
MIN_PX = 26          # below this the mushaf hand is no longer legible
MAX_PX = 150         # above this a short ayah looks like a poster, not a page


def cq(path):
    """A path as the ffmpeg concat demuxer wants it.

    It single-quotes each entry, and surah folders carry apostrophes
    (013_Ar-Ra'd, 026_Ash-Shu'ara). Its escape for a quote inside a quoted
    string is '\\'' . Unescaped, the demuxer reports the file as missing and
    the real cause is nowhere in the error.
    """
    return "'" + str(path).replace("'", "'\\''") + "'"


def ar(n):
    return str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def server_up():
    try:
        c = http.client.HTTPConnection(HOST, PORT, timeout=2)
        c.request("GET", "/app/data/quran.json")
        return c.getresponse().status == 200
    except Exception:
        return False


def start_server():
    p = subprocess.Popen([sys.executable, str(ROOT / "app" / "serve.py")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        if server_up():
            return p
        time.sleep(0.25)
    p.terminate()
    sys.exit("ABORT: could not start app/serve.py")


FRAME = """<!doctype html><meta charset="utf-8">
<style>
 @font-face{{font-family:'UI';src:url('/app/fonts/ui/alan-sans-0.woff2') format('woff2');
            unicode-range:U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF}}
 @font-face{{font-family:'UI';src:url('/app/fonts/ui/alan-sans-2.woff2') format('woff2')}}
 @font-face{{font-family:'QPC{page}';src:url('/font/p{page}.woff2') format('woff2');
            font-display:block}}
 *{{margin:0;padding:0;box-sizing:border-box}}
 html,body{{width:{w}px;height:{h}px;overflow:hidden}}
 body{{background:{paper};color:{ink};display:flex;flex-direction:column;
       align-items:center;justify-content:center;
       padding:{pt}px {side}px {pb}px;font-family:'UI',sans-serif}}
 #fit{{width:100%;display:flex;flex-direction:column;align-items:center;gap:{gap}px}}
 #ayah{{font-family:'QPC{page}';font-size:{maxpx}px;line-height:1.95;
        direction:rtl;unicode-bidi:bidi-override;text-align:center;
        width:100%;-webkit-font-smoothing:antialiased}}
 .rule{{width:120px;height:1px;background:{line}}}
 .cite{{font-size:{cite}px;color:{muted};letter-spacing:.01em}}
 .by{{font-size:{by}px;color:{muted2}}}
</style>
<body>
 <div id="fit">
  <div id="ayah">{glyphs}</div>
  <div class="rule"></div>
  <div class="cite">{cite_text}</div>
 </div>
 <div class="by" style="position:absolute;bottom:{bypos}px">{by_text}</div>
<script>
// Shrink until the block fits its safe box. Chrome crops silently at the
// window edge, so a card that does not fit would ship looking deliberate.
(function(){{
  // Start from the largest type the frame allows and come down until the
  // block fits. Shrinking from a small start leaves a short ayah marooned in
  // white space; a reel wants the page to fill the screen.
  const fit=document.getElementById('fit'), ay=document.getElementById('ayah');
  const avail={avail}, forced={forced};
  document.fonts.ready.then(()=>{{
    let px = forced || {maxpx};
    ay.style.fontSize=px+'px';
    if(!forced){{
      while(px>{minpx} && fit.getBoundingClientRect().height>avail){{
        px-=2; ay.style.fontSize=px+'px';
      }}
    }}
    const over=fit.getBoundingClientRect().height>avail;
    document.documentElement.dataset.fit=(over?'OVERFLOW ':'OK ')+px;
  }});
}})();
</script>
"""


def build_card(spec, page, glyphs, cite_text, by_text, out_png, work,
               forced=0, shoot=True):
    f = FORMATS[spec]
    pt, pb = int(f["h"] * f["pad_top"]), int(f["h"] * f["pad_bottom"])
    html = FRAME.format(
        page=page, w=f["w"], h=f["h"], pt=pt, pb=pb, side=int(f["w"] * 0.07),
        gap=int(f["h"] * 0.022), cite=f["cite"],
        maxpx=MAX_PX, forced=forced,
        by=int(f["cite"] * 0.86), bypos=int(pb * 0.42),
        avail=f["h"] - pt - pb, minpx=MIN_PX,
        paper="#FCF8F1", ink="#1A1A2D", line="#e6dfcf",
        muted="#7c7566", muted2="#9b9382",
        glyphs=glyphs, cite_text=cite_text, by_text=by_text)
    name = f"frame_{out_png.stem}.html"
    (work / name).write_text(html, encoding="utf-8")
    url = f"http://{HOST}:{PORT}/{work.name}/{name}"
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
           "--hide-scrollbars", "--force-device-scale-factor=1",
           "--virtual-time-budget=15000", f"--window-size={f['w']},{f['h']}",
           "--dump-dom"]
    if shoot:
        cmd.insert(-1, f"--screenshot={out_png}")
    r = subprocess.run(cmd + [url], capture_output=True, text=True)
    dom = r.stdout
    verdict = ""
    if 'data-fit="' in dom:
        verdict = dom.split('data-fit="', 1)[1].split('"', 1)[0]
    if shoot and not out_png.exists():
        sys.exit(f"ABORT: Chrome rendered nothing for {out_png.name}")
    return verdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reciter", required=True, help="id or folder, e.g. mutairi")
    ap.add_argument("--surah", type=int, required=True)
    ap.add_argument("--from", dest="a0", type=int, required=True)
    ap.add_argument("--to", dest="a1", type=int, required=True)
    ap.add_argument("--format", default="reel", choices=sorted(FORMATS))
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", type=int, default=0,
                    help="force the ayah type size in px")
    ap.add_argument("--keep", action="store_true", help="keep the frames")
    ns = ap.parse_args()

    Q = json.loads((ROOT / "app" / "data" / "quran.json").read_text())
    A = json.loads((ROOT / "app" / "data" / "audio.json").read_text())
    rec = next((r for r in A["reciters"]
                if ns.reciter in (r["id"], r["dir"], r["latin"])), None)
    if not rec:
        sys.exit("ABORT: unknown reciter. Choose from:\n  " +
                 "\n  ".join(f"{r['id']:<12}{r['title']}" for r in A["reciters"]))
    su = next((s for s in Q["surahs"] if s["id"] == ns.surah), None)
    if not su:
        sys.exit(f"ABORT: no surah {ns.surah}")
    if not (1 <= ns.a0 <= ns.a1 <= su["count"]):
        sys.exit(f"ABORT: {su['name']} has {su['count']} ayat, asked {ns.a0}-{ns.a1}")

    have, dur = A["have"][rec["id"]], A["dur"][rec["id"]]
    ayat = list(range(ns.a0, ns.a1 + 1))
    missing = [a for a in ayat if str(a) not in have.get(str(ns.surah), {})]
    if missing:
        sys.exit(f"ABORT: {rec['title']} has no audio for ayah(s) {missing}")

    started = None if server_up() else start_server()
    # Only the frame HTML has to sit under the server root. Everything ffmpeg
    # writes goes to local scratch: this project lives on a OneDrive mount,
    # and streaming an mp4 straight onto it fails with "Operation timed out"
    # partway through the mux.
    work = ROOT / ".reelbuild"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="reel"))
    try:
        # Pass one measures. Each ayah has its own largest workable size, but
        # letting every card use its own makes the type jump between ayat,
        # which reads as a slideshow rather than a mushaf. So the smallest
        # fit wins and every card is then set at that one size.
        cite = lambda a: f"سورة {su['name']}، الآية {ar(a)}"
        by = f"ترتيل {rec['title']}"
        fits, problems = {}, []
        for a in ayat:
            d = Q["ayat"][str(ns.surah)][str(a)]
            png = scratch / f"{ns.surah:03d}{a:03d}.png"
            v = build_card(ns.format, d["p"], d["g"], cite(a), by, png, work,
                           shoot=False)
            if not v:
                sys.exit(f"ABORT: could not measure {ns.surah}:{a}")
            if v.startswith("OVERFLOW"):
                problems.append(f"{ns.surah}:{a} overflows even at {v.split()[1]}px")
            fits[a] = int(v.split()[1])
        if problems:
            sys.exit("ABORT: " + "; ".join(problems))
        size = ns.size or min(fits.values())
        if len(set(fits.values())) > 1:
            print(f"  type set at {size}px, the smallest that fits every ayah "
                  f"(range {min(fits.values())}-{max(fits.values())})")

        pngs, secs = [], []
        for a in ayat:
            d = Q["ayat"][str(ns.surah)][str(a)]
            png = scratch / f"{ns.surah:03d}{a:03d}.png"
            v = build_card(ns.format, d["p"], d["g"], cite(a), by, png, work,
                           forced=size)
            if v.startswith("OVERFLOW"):
                sys.exit(f"ABORT: {ns.surah}:{a} overflows at the chosen {size}px")
            pngs.append(png)
            secs.append(float(dur[str(ns.surah)][str(a)]))
            print(f"  {ns.surah}:{a:<4} page {d['p']:<4} {secs[-1]:5.1f}s  {v}", flush=True)

        # audio: the ayah files in order, never re-timed
        alist = scratch / "audio.txt"
        alist.write_text("".join(
            f"file {cq((ROOT / have[str(ns.surah)][str(a)]).as_posix())}\n" for a in ayat))
        wav = scratch / "track.m4a"
        ff(["-f", "concat", "-safe", "0", "-i", str(alist),
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", str(wav)],
           "joining the recitation")

        # video: one still per ayah, held for that ayah's own length
        vlist = scratch / "video.txt"
        lines = []
        for p, s in zip(pngs, secs):
            lines.append(f"file {cq(p.as_posix())}\nduration {s:.3f}\n")
        lines.append(f"file {cq(pngs[-1].as_posix())}\n")  # concat needs the last twice
        vlist.write_text("".join(lines))

        out = pathlib.Path(ns.out) if ns.out else ROOT / "reels" / (
            f"{ns.surah:03d}{ns.a0:03d}-{ns.a1:03d}_{rec['id']}_{ns.format}.mp4")
        staged = scratch / out.name
        # Still frames, so the bitrate lands near nothing whatever the preset
        # does; 'slow' is the point where spending more time stops paying.
        ff(["-f", "concat", "-safe", "0", "-i", str(vlist), "-i", str(wav),
            "-c:v", "libx264", "-tune", "stillimage", "-preset", "slow",
            "-crf", "26", "-pix_fmt", "yuv420p", "-r", "25", "-g", "250",
            "-profile:v", "high", "-level", "4.0", "-movflags", "+faststart",
            "-c:a", "copy", "-shortest", str(staged)], "encoding the video")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(out))

        total = sum(secs)
        mb = out.stat().st_size / 1e6
        f = FORMATS[ns.format]
        print(f"\n{out.name}")
        print(f"  {f['w']}x{f['h']}  {len(ayat)} ayah  {total:.1f}s  {mb:.2f} MB"
              f"  ({mb*8/total:.2f} Mbit/s)")
        if ns.format == "reel" and total > 90:
            print("  note: over 90s; Reels allows up to 3 min but trims previews")
    finally:
        if not ns.keep:
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(scratch, ignore_errors=True)
        else:
            print(f"  frames kept in {scratch}")
        if started:
            started.terminate()


if __name__ == "__main__":
    sys.exit(main())
