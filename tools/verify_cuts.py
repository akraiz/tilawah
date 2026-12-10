#!/usr/bin/env python3
"""Check every split surah against the file it was cut from.

A per-ayah split is a partition of the source recitation: the pieces must add
up to the whole, and nothing may be shorter than a breath. Anything else means
the cuts were computed against different audio than they were applied to,
which is how one reciter's timings once ended up slicing another's recitation.

Cheap enough to run over every reciter: ffprobe only, no transcription.

    python3 tools/verify_cuts.py                 # every reciter
    python3 tools/verify_cuts.py Basil_Mounis    # one
"""
import json, pathlib, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOL_S, TOL_FRAC = 2.0, 0.01   # pieces vs whole: 2s or 1%, whichever is larger
MIN_SEG = 0.5                 # no ayah shorter than this
BASMALAH = "000"              # a per-surah basmalah file sits outside the ayat


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def surah_dirs(reciter):
    ayat = reciter / "Ayat"
    return sorted(d for d in ayat.iterdir() if d.is_dir()) if ayat.is_dir() else []


def check(reciter, d):
    n = int(d.name[:3])
    # Same rule the splitter uses: whole-surah files only, never a
    # "ماتيسر" selection. Globbing without it picks up either file in
    # filesystem order and compares the cuts against the wrong recording.
    srcs = [f for f in sorted((reciter / "Surahs").glob(f"{n:03d}_*.mp3"))
            if "_mutayassar" not in f.name]
    src = srcs[0] if srcs else None
    if src is None:
        return dict(surah=n, name=d.name, status="no-source")

    cuts = sorted(f for f in d.glob("*.mp3") if not f.stem.endswith(BASMALAH))
    if not cuts:
        return dict(surah=n, name=d.name, status="empty")

    with ThreadPoolExecutor(8) as ex:
        ds = list(ex.map(dur, cuts))
    whole = dur(src)

    bad = [(f.stem, x) for f, x in zip(cuts, ds) if x is None]
    if bad:
        return dict(surah=n, name=d.name, status="undecodable",
                    detail=[b[0] for b in bad[:6]])

    short = [(f.stem, round(x, 2)) for f, x in zip(cuts, ds) if x < MIN_SEG]
    total = sum(ds)
    gap = total - whole
    tol = max(TOL_S, TOL_FRAC * whole)

    r = dict(surah=n, name=d.name, ayat=len(cuts),
             whole=round(whole, 1), cut=round(total, 1), gap=round(gap, 1))
    if short:
        r.update(status="too-short", detail=short[:6])
    elif abs(gap) > tol:
        r.update(status="mismatch")
    else:
        r.update(status="ok")
    return r


def main():
    want = sys.argv[1:]
    # Only reciters this tool actually split. A reciter whose per-ayah files
    # arrived already cut has no whole-surah file to compare against, so
    # there is nothing here to verify; say so rather than flag every surah.
    cand = [p for p in sorted(ROOT.iterdir())
            if p.is_dir() and (p / "Ayat").is_dir()
            and (not want or p.name in want)]
    reciters = [p for p in cand if (p / "Surahs").is_dir()]
    for p in cand:
        if p not in reciters:
            print(f"{p.name}: pre-split, no source to check against")
    worst = 0
    for rec in reciters:
        rows = [check(rec, d) for d in surah_dirs(rec)]
        bad = [r for r in rows if r["status"] != "ok"]
        print(f"\n{rec.name}: {len(rows) - len(bad)}/{len(rows)} ok")
        for r in bad:
            extra = f" {r.get('detail','')}" if r.get("detail") else ""
            if r["status"] == "mismatch":
                extra = (f" cut {r['cut']}s vs source {r['whole']}s"
                         f" ({r['gap']:+.1f}s)")
            print(f"  {r['status']:<13}{r['name']}{extra}")
        worst = max(worst, len(bad))
    return 1 if worst else 0


if __name__ == "__main__":
    sys.exit(main())
