#!/usr/bin/env python3
"""Do the cuts fall in the reciter's pauses, or in the middle of his words?

verify_cuts.py checks that the pieces add up. This checks where the seams are.
They are different faults: a split can partition the recording perfectly and
still clip the end of every ayah onto the start of the next one.

The transcription gate cannot see this either. A cut half a second early still
contains all the words, so whisper reads it back correctly and the surah
passes while sounding wrong. It is an acoustic fault, so the test is acoustic:
decode the source, find where the voice stops, and ask whether each cut landed
there.

    python3 tools/check_boundaries.py                      # every split reciter
    python3 tools/check_boundaries.py Salman_Al-Mutairi    # one
    python3 tools/check_boundaries.py Salman_Al-Mutairi 5  # one surah, per cut
"""
import pathlib, subprocess, sys
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOP, WIN = 0.010, 0.030
FRAC = 0.25            # speech/pause line, as a fraction of the file's range
MIN_PAUSE = 0.12       # shorter than this is a stop consonant
EDGE_TOL = 0.05        # residual slack after the drift correction below
NO_PAUSE = 1.00        # no real pause within this of the cut: none was available
OK_FRAC = 0.90         # a surah passes when this many placeable cuts sit in a pause


def envelope(src):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1",
                        "-ar", "16000", "-f", "s16le", "-"], capture_output=True)
    x = np.frombuffer(p.stdout, dtype="<i2").astype(np.float32) / 32768.0
    sr, hop, win = 16000, int(HOP * 16000), int(WIN * 16000)
    n = (len(x) - win) // hop + 1
    if n < 2:
        return None, None
    f = np.lib.stride_tricks.as_strided(
        x, (n, win), (x.strides[0] * hop, x.strides[0]))
    db = 20 * np.log10(np.sqrt((f ** 2).mean(1)) + 1e-12)
    floor, speech = np.percentile(db, 5), np.percentile(db, 95)
    return db, floor + FRAC * (speech - floor)


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def pauses(quiet):
    """Every quiet run long enough to be a pause, as (start, end) seconds.

    Runs shorter than MIN_PAUSE are dropped before anything is measured
    against them: a single quiet frame inside a stop consonant is not a seam,
    and treating one as the nearest pause understates how far off a cut is.
    """
    out, i, n = [], 0, len(quiet)
    while i < n:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and quiet[j + 1]:
            j += 1
        if (j + 1 - i) * HOP >= MIN_PAUSE:
            out.append((i * HOP, (j + 1) * HOP))
        i = j + 1
    return out


def nearest(ps, t):
    """The pause containing t, else the closest one. (start, end, inside)."""
    if not ps:
        return t, t, False
    for a, b in ps:
        if a - EDGE_TOL <= t <= b + EDGE_TOL:
            return a, b, True
    a, b = min(ps, key=lambda r: min(abs(t - r[0]), abs(t - r[1])))
    return a, b, False


def check(reciter, d, loud=False):
    n = int(d.name[:3])
    srcs = [f for f in sorted((reciter / "Surahs").glob(f"{n:03d}_*.mp3"))
            if "_mutayassar" not in f.name]
    if not srcs:
        return None
    db, thr = envelope(srcs[0])
    if db is None:
        return None
    ps = pauses(db < thr)

    # Seam positions in the source, from the cut durations. An mp3 cut lands
    # on a frame boundary, so each file is rounded out to whole frames and
    # runs about 26ms long; summed, that walks ahead of the real position by
    # a couple of seconds over a long surah and makes good cuts look late.
    # The total overshoot is known, so spread it back across the seams.
    ds = [dur(f) for f in sorted(d.glob("*.mp3")) if not f.stem.endswith("000")]
    whole = len(db) * HOP
    drift = (sum(ds) - whole) / max(1, len(ds))
    cuts = np.cumsum(ds)[:-1] - drift * np.arange(1, len(ds))
    # A reciter does not pause at every ayah end; he runs short ayat together.
    # Where no pause exists within NO_PAUSE of the seam there was nothing to
    # aim at, so the cut is unavoidably mid-speech and is counted apart rather
    # than held against the split.
    off, inside, nopause = [], 0, 0
    if loud:
        print(f"  {'cut':>4} {'t':>9} {'dB':>7}  {'pause':>14} {'offset':>8}")
    for i, c in enumerate(cuts):
        k = max(0, min(int(c / HOP), len(db) - 1))
        a, b, ok = nearest(ps, float(c))
        pse, pee = a, b
        far = min(abs(c - a), abs(c - b)) > NO_PAUSE
        if ok:
            inside += 1
        elif far:
            nopause += 1
        off.append(c - (pse + pee) / 2)
        if loud:
            tag = "" if ok else ("   (no pause here)" if far else "   <-- mid-speech")
            print(f"  {i+1:>4} {c:9.2f} {db[k]:7.1f}  {pse:6.2f}-{pee:5.2f} "
                  f"{off[-1]:+8.2f}{tag}")
    off = np.abs(np.array(off)) if len(off) else np.array([0.0])
    # Where the reciter paused at no seam at all there is nothing to place and
    # nothing to get wrong. Basil runs the short surahs straight through: in
    # An-Nas the whole file holds two pauses, neither at an ayah end. Scoring
    # that as 0 out of a floored 1 reported a clean split as a total failure.
    placeable = len(cuts) - nopause
    return dict(surah=n, name=d.name, cuts=len(cuts), inside=inside,
                nopause=nopause, placeable=placeable,
                frac=1.0 if placeable == 0 else inside / placeable,
                med=float(np.median(off)))


def main():
    args = [a for a in sys.argv[1:]]
    one = int(args[1]) if len(args) > 1 else None
    want = args[:1]
    reciters = [p for p in sorted(ROOT.iterdir())
                if p.is_dir() and (p / "Ayat").is_dir() and (p / "Surahs").is_dir()
                and (not want or p.name in want)]
    worst = 0
    for rec in reciters:
        dirs = sorted(x for x in (rec / "Ayat").iterdir() if x.is_dir())
        if one:
            dirs = [x for x in dirs if int(x.name[:3]) == one]
        rows = []
        for d in dirs:
            if one:
                print(f"{rec.name} / {d.name}")
            r = check(rec, d, loud=bool(one))
            if r:
                rows.append(r)
        bad = [r for r in rows if r["frac"] < OK_FRAC]
        tot = sum(r["placeable"] for r in rows)
        good = sum(r["inside"] for r in rows)
        nop = sum(r["nopause"] for r in rows)
        print(f"\n{rec.name}: {len(rows) - len(bad)}/{len(rows)} surahs clean, "
              f"{good}/{tot} placeable cuts in a pause ({good/max(1,tot):.0%}), "
              f"{nop} seams had no pause to aim at")
        for r in sorted(bad, key=lambda r: r["frac"])[:15]:
            print(f"  {r['name']:<22}{r['inside']:>4}/{r['placeable']:<4} placeable in pause, "
                  f"median miss {r['med']:.2f}s")
        if len(bad) > 15:
            print(f"  ... and {len(bad) - 15} more")
        worst = max(worst, len(bad))
    return 1 if worst else 0


if __name__ == "__main__":
    sys.exit(main())
