#!/usr/bin/env python3
"""Move a seam that put a word in the wrong file, and prove the move helped.

verify_text.py finds ayah files that open with the previous ayah's last word,
or close with the next ayah's first. The seam is usually sitting in a real
pause, just the wrong one: a breath the reciter took before his closing word
rather than the break after it. Geometry cannot tell those apart, so this
works on the pair of files either side of the seam.

The two files concatenated are exactly the original span, so the seam can be
moved to any pause inside them without touching the rest of the surah. The
move is one pause in the indicated direction, and it is kept only if whisper
then reads both ayat back correctly. Otherwise the originals are restored.

    uv run --with mlx-whisper python3 tools/nudge_seam.py Salman_Al-Mutairi \
        --seam 9:120:late --seam 26:133:early

late  = the file opens with the previous ayah, so the seam moves later
early = the file closes with the next ayah, so the seam moves earlier
"""
import argparse, json, pathlib, shutil, subprocess, sys, tempfile
import importlib.util
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("sa", HERE / "split_ayat.py")
sa = importlib.util.module_from_spec(spec); spec.loader.exec_module(sa)
spec2 = importlib.util.spec_from_file_location("vt", HERE / "verify_text.py")

TRIES = 3          # candidate pauses to try, nearest first
TILAWAT = HERE.parent
QURAN = json.loads((TILAWAT / "app" / "data" / "quran.json").read_text())
BISM = {s["id"]: bool(s["bismillah"]) for s in QURAN["surahs"]}


def words(n, a):
    w = [x for x in (sa.normalize(t) for t in QURAN["ayat"][str(n)][str(a)]["t"].split()) if x]
    return (sa.BASMALAH + w) if (a == 1 and BISM.get(n)) else w


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return float(r.stdout.strip())


def read(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1",
                        "-ar", "16000", "-f", "s16le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0


def pauses_of(x, hop=0.010, win=0.030, frac=0.25, minlen=0.12):
    n = (len(x) - int(win * 16000)) // int(hop * 16000) + 1
    f = np.lib.stride_tricks.as_strided(
        x, (n, int(win * 16000)),
        (x.strides[0] * int(hop * 16000), x.strides[0]))
    db = 20 * np.log10(np.sqrt((f ** 2).mean(1)) + 1e-12)
    floor, sp = np.percentile(db, 5), np.percentile(db, 95)
    q = db < floor + frac * (sp - floor)
    out, i = [], 0
    while i < n:
        if not q[i]:
            i += 1; continue
        j = i
        while j + 1 < n and q[j + 1]:
            j += 1
        if (j + 1 - i) * hop >= minlen:
            out.append((i * hop, (j + 1) * hop))
        i = j + 1
    return out


def hear(path, whisper, tmp):
    w = tmp / "h.wav"
    sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(w)])
    r = whisper.transcribe(str(w), path_or_hf_repo=sa.MODEL, language="ar",
                           verbose=False, condition_on_previous_text=False,
                           temperature=0.0, no_speech_threshold=None,
                           logprob_threshold=None, compression_ratio_threshold=None)
    w.unlink(missing_ok=True)
    return [x for x in (sa.normalize(t) for t in r["text"].split()) if x]



def word_seam(pair, e0, e1, whisper, tmp):
    """Time in `pair` where the second ayah's first word starts.

    Used when no pause sits where the seam belongs. Whisper's word times run
    early on recitation, but here the only alternative is a cut in the middle
    of a word, so early by a fraction beats wrong by one word.
    """
    w = tmp / "w.wav"
    sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(pair),
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(w)])
    r = whisper.transcribe(str(w), path_or_hf_repo=sa.MODEL, language="ar",
                           verbose=False, condition_on_previous_text=False,
                           temperature=0.0, word_timestamps=True,
                           no_speech_threshold=None, logprob_threshold=None,
                           compression_ratio_threshold=None)
    w.unlink(missing_ok=True)
    hyp = [{"n": sa.normalize(x["word"]), "start": x["start"], "end": x["end"]}
           for seg in r["segments"] for x in seg.get("words", [])]
    hyp = [h for h in hyp if h["n"]]
    if not hyp:
        return None
    ref = e0 + e1
    pairs = sa.align(ref, [h["n"] for h in hyp])
    for a, b in pairs:
        if a == len(e0) and b is not None:        # first word of the 2nd ayah
            return max(0.0, hyp[b]["start"] - 0.05)
    return None


def nudge(reciter, n, a, way, whisper, tmp):
    """Seam between ayah a-1 and a. Returns (moved, before, after)."""
    d = next((TILAWAT / reciter / "Ayat").glob(f"{n:03d}_*"))
    f0, f1 = d / f"{n:03d}{a-1:03d}.mp3", d / f"{n:03d}{a:03d}.mp3"
    if not (f0.exists() and f1.exists()):
        return False, None, "missing file"

    e0, e1 = words(n, a - 1), words(n, a)
    s0 = sa.sim(" ".join(hear(f0, whisper, tmp)), " ".join(e0))
    s1 = sa.sim(" ".join(hear(f1, whisper, tmp)), " ".join(e1))
    before = min(s0, s1)

    pair = tmp / "pair.mp3"
    lst = tmp / "l.txt"
    # The concat demuxer single-quotes each path, and several surah folders
    # carry an apostrophe (026_Ash-Shu'ara, 003_Ali-'Imran). Its escape for a
    # quote inside a quoted string is '\'' .
    q = lambda p: "'" + str(p).replace("'", "'\\''") + "'"
    lst.write_text(f"file {q(f0)}\nfile {q(f1)}\n")
    sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat",
            "-safe", "0", "-i", str(lst), "-c", "copy", "-y", str(pair)])

    seam = dur(f0)
    ps = pauses_of(read(pair))
    mids = [(s + e) / 2 for s, e in ps]
    # Try a few pauses in the indicated direction, nearest first, rather than
    # only the next one. A word can sit two pauses away when the reciter
    # breaks inside the phrase as well as at its end.
    order = [m for m in mids if m > seam + 0.15] if way == "late" else \
            [m for m in reversed(mids) if m < seam - 0.15]
    total = dur(pair)
    # An empty list is not a dead end: the word-timestamp fallback below
    # handles exactly the case where no pause sits where the seam belongs.
    order = [m for m in order if 0.5 <= m <= total - 0.5][:TRIES]

    bak = tmp / "bak"; bak.mkdir(exist_ok=True)
    shutil.copy2(f0, bak / f0.name); shutil.copy2(f1, bak / f1.name)
    best, best_at = before, None
    for new in order:
        for out, ss, to in ((f0, 0.0, new), (f1, new, total)):
            sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{ss:.3f}", "-to", f"{to:.3f}", "-i", str(pair),
                    "-c", "copy", "-y", str(out)])
        n0 = sa.sim(" ".join(hear(f0, whisper, tmp)), " ".join(e0))
        n1 = sa.sim(" ".join(hear(f1, whisper, tmp)), " ".join(e1))
        if min(n0, n1) > best + 0.02:
            best, best_at = min(n0, n1), new
    if best_at is None:
        # No pause works. That happens when the reciter elongates the closing
        # word and runs straight on, so the seam sits inside the word itself
        # and there is no silence anywhere near the right place. Ask whisper
        # where the next ayah's first word begins and cut there instead.
        at = word_seam(pair, e0, e1, whisper, tmp)
        if at is not None and 0.5 <= at <= total - 0.5:
            for out, ss, to in ((f0, 0.0, at), (f1, at, total)):
                sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{ss:.3f}", "-to", f"{to:.3f}", "-i", str(pair),
                        "-c", "copy", "-y", str(out)])
            n0 = sa.sim(" ".join(hear(f0, whisper, tmp)), " ".join(e0))
            n1 = sa.sim(" ".join(hear(f1, whisper, tmp)), " ".join(e1))
            if min(n0, n1) > before + 0.02:
                return True, before, min(n0, n1)
            best = max(best, min(n0, n1))
        shutil.copy2(bak / f0.name, f0); shutil.copy2(bak / f1.name, f1)
        return False, before, best
    for out, ss, to in ((f0, 0.0, best_at), (f1, best_at, total)):
        sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{ss:.3f}", "-to", f"{to:.3f}", "-i", str(pair),
                "-c", "copy", "-y", str(out)])
    return True, before, best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reciter")
    ap.add_argument("--seam", action="append", required=True,
                    help="SURAH:AYAH:late|early")
    ns = ap.parse_args()
    import mlx_whisper
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="nudge"))
    kept = 0
    for spec_ in ns.seam:
        n, a, way = spec_.split(":")
        n, a = int(n), int(a)
        moved, b, af = nudge(ns.reciter, n, a, way, mlx_whisper, tmp)
        bs = f"{b:.2f}" if isinstance(b, float) else "-"
        as_ = f"{af:.2f}" if isinstance(af, float) else af
        print(f"  {n:3d}:{a:<4} {way:<6} {'MOVED' if moved else 'kept  '} "
              f"worse-of-pair {bs} -> {as_}", flush=True)
        kept += moved
    print(f"\n{kept}/{len(ns.seam)} seams improved")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
