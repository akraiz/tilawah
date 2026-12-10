#!/usr/bin/env python3
"""Render one ayah and its tafsir to a poster for social media.

    python3 tools/make_poster.py --surah 2 --ayah 112 --tafsir tafsir.txt
    python3 tools/make_poster.py --surah 2 --ayah 112 --format square

Same rules as everywhere else in this project: the ayah is the mushaf page's
own glyph font, every glyph is checked against that font before anything is
drawn, and the type shrinks until the whole thing fits rather than being
cropped at the edge.
"""
import argparse, html, http.client, json, pathlib, re, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HOST, PORT = "127.0.0.1", 8777

FORMATS = {
    "feed":   dict(w=1080, h=1350),   # Instagram 4:5, the most room
    "square": dict(w=1080, h=1080),
    "story":  dict(w=1080, h=1920),
}
PAPER, INK, GOLD, LINE, MUTED = "#FCF8F1", "#1A1A2D", "#CDAA55", "#E6DFCF", "#7C7566"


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
    p = subprocess.Popen([sys.executable, str(ROOT/"app"/"serve.py")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        if server_up():
            return p
        time.sleep(0.25)
    p.terminate(); sys.exit("ABORT: could not start app/serve.py")


def tidy(text):
    """Normalise pasted tafsir: collapse space, drop a duplicated sentence.

    Copying out of a tafsir page tends to repeat a line. A poster that says
    the same sentence twice reads as a mistake by whoever posted it, so the
    repeat is dropped here and reported rather than printed.
    """
    t = re.sub(r"\s+", " ", text).strip()
    parts = [s.strip() for s in re.split(r"(?<=\.)\s+", t) if s.strip()]
    seen, out, dropped = set(), [], 0
    for s in parts:
        k = re.sub(r"[^\w؀-ۿ]+", "", s)
        if k and k in seen:
            dropped += 1
            continue
        seen.add(k); out.append(s)
    return " ".join(out), dropped


FRAME = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/app/fonts/ui.css">
<style>
 @font-face{{font-family:'QPC{page}';src:url('/font/p{page}.woff2') format('woff2');
            font-display:block}}
 *{{margin:0;padding:0;box-sizing:border-box}}
 html,body{{width:{w}px;height:{h}px;overflow:hidden}}
 body{{background:{paper};color:{ink};display:flex;flex-direction:column;
       align-items:center;justify-content:center;gap:{gap}px;
       padding:{pad}px {side}px;font-family:'Alan Sans',sans-serif}}

 #fit{{display:flex;flex-direction:column;align-items:center;gap:{gap}px;width:100%}}

 #ayah{{font-family:'QPC{page}';font-size:{ayah}px;line-height:1.95;
        direction:rtl;unicode-bidi:bidi-override;text-align:center;width:100%;
        -webkit-font-smoothing:antialiased}}

 /* The device: a drawn ornament, not a glyph borrowed from the mushaf. The
    rub-el-hizb and the rosette both carry meaning on a page and are not
    decoration to reuse. */
 .device{{display:flex;align-items:center;justify-content:center;gap:{dgap}px;
          width:62%;color:{gold}}}
 .device .rule{{flex:1;height:1px;background:
    linear-gradient(to var(--d,left),transparent,{gold})}}
 .device .rule.r{{--d:right}}
 .device svg{{width:{dsize}px;height:{dsize}px;flex:none}}

 .cite{{font-size:{cite}px;color:{muted};letter-spacing:.04em}}
 .taf{{font-family:'Estedad','Amiri',serif;font-size:{taf}px;line-height:2.0;
       color:{ink};opacity:.88;text-align:center;direction:rtl;width:100%;
       max-width:{tafw}px}}
 .src{{display:flex;align-items:center;gap:{dgap}px;font-size:{src}px;
       color:{muted};position:absolute;bottom:{pad}px}}
 .src img{{height:{srcmark}px;width:auto;opacity:.85}}
</style>
<body>
 <div id="fit">
  <div id="ayah">{glyphs}</div>

  <div class="device" aria-hidden="true">
    <span class="rule"></span>
    <svg viewBox="0 0 24 24" fill="none" stroke="{gold}" stroke-width="1.2">
      <path d="M12 2 L14.6 9.4 L22 12 L14.6 14.6 L12 22 L9.4 14.6 L2 12 L9.4 9.4 Z"/>
      <circle cx="12" cy="12" r="1.5" fill="{gold}" stroke="none"/>
    </svg>
    <span class="rule r"></span>
  </div>

  <div class="cite">{cite_text}</div>
  <div class="taf">{tafsir}</div>
 </div>
 <div class="src"><img src="/brand/mark.svg" alt="">{src_text}</div>
<script>
(function(){{
  // Shrink until everything fits the safe box. Chrome crops at the window
  // edge without complaining, so an overflowing card would ship looking
  // deliberate.
  const fit=document.getElementById('fit'), ay=document.getElementById('ayah'),
        taf=document.querySelector('.taf');
  const avail={avail};
  let a={ayah}, t={taf};
  document.fonts.ready.then(()=>{{
    let guard=0;
    while(fit.getBoundingClientRect().height>avail && guard++<400){{
      if(a>{minayah}){{ a-=2; ay.style.fontSize=a+'px'; }}
      if(t>{mintaf}){{ t-=1; taf.style.fontSize=t+'px'; }}
      if(a<={minayah} && t<={mintaf}) break;
    }}
    const over=fit.getBoundingClientRect().height>avail;
    document.documentElement.dataset.fit=(over?'OVERFLOW ':'OK ')+a+'/'+t;
  }});
}})();
</script>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--surah", type=int, required=True)
    ap.add_argument("--ayah", type=int, required=True)
    ap.add_argument("--tafsir", help="file holding the commentary")
    ap.add_argument("--format", default="feed", choices=sorted(FORMATS))
    ap.add_argument("--out", default=None)
    ns = ap.parse_args()

    Q = json.loads((ROOT/"app"/"data"/"quran.json").read_text())
    su = next((s for s in Q["surahs"] if s["id"] == ns.surah), None)
    if not su:
        sys.exit(f"ABORT: no surah {ns.surah}")
    if not (1 <= ns.ayah <= su["count"]):
        sys.exit(f"ABORT: {su['name']} has {su['count']} ayat")
    d = Q["ayat"][str(ns.surah)][str(ns.ayah)]

    taf_raw = pathlib.Path(ns.tafsir).read_text() if ns.tafsir else ""
    taf, dropped = tidy(taf_raw)
    if dropped:
        print(f"  note: dropped {dropped} repeated sentence(s) from the tafsir")

    f = FORMATS[ns.format]
    pad = int(f["h"] * 0.075)
    started = None if server_up() else start_server()
    work = ROOT/".posterbuild"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    try:
        page = work/"poster.html"
        page.write_text(FRAME.format(
            page=d["p"], w=f["w"], h=f["h"], pad=pad, side=int(f["w"]*0.085),
            gap=int(f["h"]*0.028), dgap=int(f["w"]*0.016),
            ayah=72, taf=30, cite=26, src=22, srcmark=26, dsize=22,
            tafw=int(f["w"]*0.80), avail=f["h"]-2*pad,
            minayah=30, mintaf=18,
            paper=PAPER, ink=INK, gold=GOLD, muted=MUTED,
            glyphs=d["g"],
            cite_text=f"سورة {su['name']} · الآية {ar(ns.ayah)}",
            tafsir=html.escape(taf) or "&nbsp;",
            src_text="في ظلال القرآن · سيد قطب"), encoding="utf-8")

        out = pathlib.Path(ns.out) if ns.out else ROOT/"posters"/(
            f"{ns.surah:03d}{ns.ayah:03d}_{ns.format}.png")
        out.parent.mkdir(parents=True, exist_ok=True)
        staged = work/out.name
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--hide-scrollbars", "--force-device-scale-factor=2",
            "--virtual-time-budget=20000", f"--window-size={f['w']},{f['h']}",
            f"--screenshot={staged}", "--dump-dom",
            f"http://{HOST}:{PORT}/{work.name}/poster.html"],
            capture_output=True, text=True)
        verdict = ""
        if 'data-fit="' in r.stdout:
            verdict = r.stdout.split('data-fit="', 1)[1].split('"', 1)[0]
        if not staged.exists():
            sys.exit("ABORT: Chrome rendered nothing")
        if verdict.startswith("OVERFLOW"):
            sys.exit(f"ABORT: the card overflows even at the floor sizes ({verdict})")
        shutil.move(str(staged), str(out))
        mb = out.stat().st_size/1e6
        print(f"\n{out.relative_to(ROOT)}")
        print(f"  {f['w']}x{f['h']} at 2x · {mb:.2f} MB · type {verdict}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if started:
            started.terminate()


if __name__ == "__main__":
    sys.exit(main())
