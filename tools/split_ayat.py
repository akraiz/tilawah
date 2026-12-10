#!/usr/bin/env python3
"""Split a whole-surah recitation into one file per ayah, by forced alignment.

    python3 tools/split_ayat.py --reciter Basil_Mounis --all
    python3 tools/split_ayat.py --reciter Basil_Mounis --surah 18
    python3 tools/split_ayat.py --reciter Basil_Mounis --all --no-verify

Why not silence detection. A reciter does not pause at every ayah end; he
breathes at meaning units and runs short ayat together. On As-Saffat a loose
threshold found 62 pauses where 181 boundaries were needed. Nor does ayah length
in letters predict duration well enough: fitted against 110 real ayah durations
from Yaser Salamah's Al-Kahf it drifted up to 19s, against a 7.8s average ayah.

So the boundaries come from the words themselves. Whisper large-v3 gives word
timestamps, those words are aligned to the Uthmani text by Needleman-Wunsch, and
each ayah's last word gives a cut, snapped to the nearest real pause.
Both halves of that matter: what counts as a pause is measured per recording
rather than at a fixed dBFS, and the search reaches a little outside whisper's
word timestamps, which on recitation run about half a second early.

Three things this has to get right, each learned from a failure:

  * Whisper reports no_speech_prob around 0.85 on this material and silently
    drops whole windows of real recitation. All of its suppression thresholds
    are therefore disabled, and audio is fed in short chunks cut at silences so
    the model has no room to skip ahead.
  * Reciters repeat ayat. Alignment anchors the last rendition and treats the
    earlier ones as insertions, which would file 70 seconds of ayah 75 under
    ayah 74. Insertion runs are reassigned to whichever ayah they actually are.
  * A surah that aligns badly must not be written. Every surah passes a gate
    before any file is cut, and the cut files are then transcribed back and
    compared to the text they are supposed to contain.

Needs mlx-whisper (Apple Silicon). Create the venv outside the synced folder:
    uv venv --python 3.12 ~/.venvs/tilawat && \
    uv pip install --python ~/.venvs/tilawat/bin/python mlx-whisper
"""
import argparse, difflib, json, os, pathlib, re, statistics, subprocess, sys, time
import unicodedata, wave
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
TILAWAT = HERE.parent
QURAN = TILAWAT / "app" / "data" / "quran.json"
MODEL = "mlx-community/whisper-large-v3-mlx"
CACHE = pathlib.Path(os.environ.get("TILAWAT_ASR_CACHE",
                     str(pathlib.Path.home() / ".cache" / "tilawat-asr")))

# pauses. The line between speech and silence is set per recording, not in
# absolute dBFS: see silences().
SIL_HOP, SIL_WIN = 0.010, 0.030    # envelope resolution
SIL_FRAC = 0.25                    # how far up from the noise floor the line sits
MIN_SIL = 0.12                     # shorter than this is a stop consonant, not a pause
# chunking
TARGET_CHUNK, MIN_CHUNK = 12.0, 6.0
# gate
MIN_ALIGNED = 0.75                 # sanity floor: catches wrong-audio, not word slips
MIN_AYAH_COVER = 0.34              # each ayah must anchor at least this much of itself
MIN_SEG = 0.5                      # no ayah may be cut shorter than this
# How far outside whisper's word window a pause may sit and still be this
# seam's. Asymmetric on purpose: measured over 207 missed cuts, 204 had the
# pause LATER than the cut and only 3 earlier, because whisper's word
# timestamps run early on recitation. Forward covers the 90th percentile of
# that lag; backward stays short so a cut cannot reach back into the ayah
# before it.
SNAP_FWD, SNAP_BACK = 1.50, 0.50
# Last-resort repair for a cut that still lands inside a word. Bounded hard:
# a long move is only ever right when the aligner put the ayah's last word on
# the wrong side of the pause, and a wrong long move swallows an ayah.
REPAIR_MAX, REPAIR_MIN_SEG = 2.00, 1.00
SIL_V = 2                          # bump when silences() changes: see the cache below
BASMALAH = ["بسم", "الله", "الرحمن", "الرحيم"]
# The reciter opens with the isti'adhah. It is not part of any ayah, but it has
# to live in some file and ayah 1 is where it falls, so it is tolerated there
# when scoring rather than counted as a wrong cut.
ISTIADHAH = ["اعوذ", "بالله", "من", "الشيطان", "الرجيم"]
VERIFY_OK = 0.85                   # per-ayah similarity counted as clean
REPAIR_UNDER = 0.60                # an ayah under this coverage gets a repair pass
REPAIR_ROUNDS = 3


# ---------------------------------------------------------------- Arabic

def strip_marks(s):
    out = [c for c in unicodedata.normalize("NFD", s)
           if unicodedata.category(c) != "Mn"]
    return re.sub("[ؐ-ًؚ-ٰٟۖ-ۭ]", "", "".join(out))


def normalize(w):
    w = strip_marks(w).replace("ـ", "")
    w = re.sub("[آأإاٱٲٳٵ]", "ا", w)
    w = w.replace("ى", "ي").replace("ة", "ه")
    w = w.replace("ؤ", "و").replace("ئ", "ي").replace("ء", "")
    return re.sub("[^ء-ي]", "", w)


def words_of(text):
    return [n for n in (normalize(t) for t in text.split()) if n]


def sim(a, b):
    return 1.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------- audio

def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)])
    return float(r.stdout.strip())


def to_wav(src, dst):
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
         "-y", str(dst)])


def silences(wav):
    """Pauses in this recording, measured against its own level.

    A fixed dBFS line does not carry across reciters. These files peak near
    -13 dBFS, so the -15 dB threshold this used to run at sat *above* the
    speech itself and returned most of the recitation as silence. snap() then
    centred each cut inside the longest such "silence", which is to say in the
    middle of a word. Measured afterwards on Al-Maidah, 100 of 119 cuts landed
    mid-speech, a quarter to seven tenths of a second away from the real pause.

    Text verification cannot catch this: a cut 0.4s early still holds all the
    words, so whisper reads it back correctly and the surah passes. It is an
    acoustic fault and only an acoustic check finds it, which is what
    tools/check_boundaries.py does.

    So the line is derived per file, a quarter of the way up from its noise
    floor to its speech level, both read off the frame-energy distribution.
    """
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    x = x.astype(np.float32) / 32768.0
    hop, win = int(SIL_HOP * sr), int(SIL_WIN * sr)
    n = (len(x) - win) // hop + 1
    if n < 2:
        return []
    frames = np.lib.stride_tricks.as_strided(
        x, (n, win), (x.strides[0] * hop, x.strides[0]))
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(1)) + 1e-12)
    floor, speech = np.percentile(db, 5), np.percentile(db, 95)
    if speech - floor < 6:             # no dynamic range to threshold against
        return []
    quiet = db < floor + SIL_FRAC * (speech - floor)

    out, i = [], 0
    while i < n:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and quiet[j + 1]:
            j += 1
        if (j + 1 - i) * SIL_HOP >= MIN_SIL:
            out.append((round(i * SIL_HOP, 3), round((j + 1) * SIL_HOP, 3)))
        i = j + 1
    return out


def chunk_bounds(sil, total):
    cands = [(s + e) / 2 for s, e in sil if 0.3 < (s + e) / 2 < total - 0.3]
    b = [0.0]
    while total - b[-1] > TARGET_CHUNK + MIN_CHUNK:
        fit = [c for c in cands if b[-1] + MIN_CHUNK < c <= b[-1] + TARGET_CHUNK + 4.0]
        b.append(fit[-1] if fit else b[-1] + TARGET_CHUNK)
    b.append(total)
    return list(zip(b[:-1], b[1:]))


def transcribe(wav, chunks, tmp, whisper):
    """Word timestamps over the whole file, chunk by chunk.

    Every suppression threshold is off on purpose: this material reads as
    no_speech to the model, and the default thresholds throw away real ayat."""
    out = []
    for i, (a, b) in enumerate(chunks):
        piece = tmp / f"c{i:04d}.wav"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(wav),
             "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-c:a", "pcm_s16le",
             "-y", str(piece)])
        r = whisper.transcribe(
            str(piece), path_or_hf_repo=MODEL, language="ar", word_timestamps=True,
            verbose=False, condition_on_previous_text=False, temperature=0.0,
            no_speech_threshold=None, logprob_threshold=None,
            compression_ratio_threshold=None)
        for s in r["segments"]:
            for w in s.get("words", []):
                n = normalize(w["word"])
                if n:
                    out.append({"n": n, "start": float(w["start"]) + a,
                                "end": float(w["end"]) + a})
        piece.unlink(missing_ok=True)
    return out


def transcribe_span(wav, lo, hi, tmp, whisper, prompt=None):
    """One window, optionally told what it should contain.

    Plain transcription silently collapses repeated ayat: Al-Kafirun, whose four
    middle ayat differ by a word, came back with two of them missing, and the
    whole file read as five words of nonsense. Whisper takes `initial_prompt`,
    and since forced alignment already knows the text, giving it the expected
    words recovers the passage exactly. It is used only to repair a window that
    the unbiased pass failed on, never to produce the first transcription, so a
    biased guess can never become the backbone of the alignment."""
    piece = tmp / "span.wav"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(wav),
         "-ss", f"{lo:.3f}", "-to", f"{hi:.3f}", "-c:a", "pcm_s16le",
         "-y", str(piece)])
    kw = {"initial_prompt": prompt} if prompt else {}
    r = whisper.transcribe(
        str(piece), path_or_hf_repo=MODEL, language="ar", word_timestamps=True,
        verbose=False, condition_on_previous_text=False, temperature=0.0,
        no_speech_threshold=None, logprob_threshold=None,
        compression_ratio_threshold=None, **kw)
    piece.unlink(missing_ok=True)
    out = []
    for seg in r["segments"]:
        for w in seg.get("words", []):
            n = normalize(w["word"])
            if n:
                out.append({"n": n, "start": float(w["start"]) + lo,
                            "end": float(w["end"]) + lo})
    return out


def cover_of(ayat, ref, rayah, hyp):
    pairs = align(ref, [h["n"] for h in hyp])
    hit = {a: 0 for a in ayat}
    pos = {}
    for a, b in pairs:
        if a is not None and b is not None and sim(ref[a], hyp[b]["n"]) >= 0.55:
            n = rayah[a]
            hit[n] += 1
            f, l = pos.get(n, (b, b))
            pos[n] = (min(f, b), max(l, b))
    return pairs, hit, pos


def repair(wav, total, ayat, ref, rayah, hyp, raw_text, tmp, whisper):
    """Re-transcribe the windows around ayat the first pass barely found."""
    fixed = []
    for _ in range(REPAIR_ROUNDS):
        pairs, hit, pos = cover_of(ayat, ref, rayah, hyp)
        weak = [a for a in ayat if hit[a] / max(1, len(ayat[a])) < REPAIR_UNDER]
        if not weak:
            break
        ns = sorted(ayat)
        spans = []
        for a in weak:
            before = [pos[x][1] for x in ns if x < a and x in pos]
            after = [pos[x][0] for x in ns if x > a and x in pos]
            lo = hyp[max(before)]["end"] if before else 0.0
            hi = hyp[min(after)]["start"] if after else total
            if hi - lo < 0.4:
                continue
            inside = [x for x in ns if (not before or x > max(
                y for y in ns if y < a and y in pos)) and
                (not after or x < min(y for y in ns if y > a and y in pos))] or [a]
            spans.append([max(0.0, lo - 0.25), min(total, hi + 0.25), inside])
        if not spans:
            break
        spans.sort()
        merged = []
        for lo, hi, ins in spans:
            if merged and lo <= merged[-1][1] + 0.05:
                merged[-1][1] = max(merged[-1][1], hi)
                merged[-1][2] = sorted(set(merged[-1][2]) | set(ins))
            else:
                merged.append([lo, hi, ins])
        before_cov = sum(hit.values())
        for lo, hi, ins in merged:
            prompt = " ".join(raw_text[a] for a in ins if a in raw_text)
            got = transcribe_span(wav, lo, hi, tmp, whisper, prompt=prompt or None)
            if not got:
                continue
            hyp = [h for h in hyp if not (lo <= h["start"] < hi)] + got
            hyp.sort(key=lambda h: h["start"])
        fixed.append({"ayat": sorted({a for *_, ins in merged for a in ins}),
                      "windows": len(merged)})
        _, hit2, _ = cover_of(ayat, ref, rayah, hyp)
        if sum(hit2.values()) <= before_cov:
            break                      # no progress, stop burning time
    return hyp, fixed


# ---------------------------------------------------------------- alignment

def align(ref, hyp):
    """Needleman-Wunsch over words. Returns the traceback pairs."""
    import numpy as np
    M, N, GAP = len(ref), len(hyp), -1.0
    S = np.full((M + 1, N + 1), -1e9)
    P = np.zeros((M + 1, N + 1), dtype=np.int8)
    S[0, :] = np.arange(N + 1) * GAP
    S[:, 0] = np.arange(M + 1) * GAP
    P[0, 1:], P[1:, 0] = 2, 1
    for i in range(1, M + 1):
        ri, prev, row = ref[i - 1], S[i - 1], S[i]
        for j in range(1, N + 1):
            s = sim(ri, hyp[j - 1])
            sc = 2.0 * s - 1.0 if s >= 0.55 else -1.2
            d, u, l = prev[j - 1] + sc, prev[j] + GAP, row[j - 1] + GAP
            if d >= u and d >= l:
                row[j], P[i, j] = d, 0
            elif u >= l:
                row[j], P[i, j] = u, 1
            else:
                row[j], P[i, j] = l, 2
    i, j, pairs = M, N, []
    while i > 0 or j > 0:
        p = P[i, j]
        if i > 0 and j > 0 and p == 0:
            pairs.append((i - 1, j - 1)); i -= 1; j -= 1
        elif i > 0 and p == 1:
            pairs.append((i - 1, None)); i -= 1
        else:
            pairs.append((None, j - 1)); j -= 1
    return pairs[::-1]


def boundaries(ayat, pairs, ref, rayah, hyp, sil, total):
    """Cut points, one per ayah, covering the file with no gaps.

    Insertion runs are repeated recitation. A run that begins with the next
    ayah's opening words belongs to that ayah, not to the one before it: the
    aligner anchors the last rendition, so without this every repeat lands in
    the previous ayah's file."""
    first, last, runs = {}, {}, {}
    cur, run_ = None, []
    for a, b in pairs:
        if a is not None and b is not None and sim(ref[a], hyp[b]["n"]) >= 0.55:
            n = rayah[a]
            if run_ and cur is not None:
                runs.setdefault((cur, n), []).extend(run_)
            run_ = []
            first.setdefault(n, b)
            last[n] = b
            cur = n
        elif a is None and b is not None:
            run_.append(b)
    if run_ and cur is not None:
        runs.setdefault((cur, None), []).extend(run_)

    start, end = dict(first), dict(last)
    for (k, nxt), idxs in runs.items():
        if nxt is None:
            if k in end:
                end[k] = max(end[k], idxs[-1])
            continue
        B = ayat[nxt]
        split = None
        for t, bi in enumerate(idxs):
            if sim(hyp[bi]["n"], B[0]) >= 0.70 and (
                    len(B) < 2 or t + 1 >= len(idxs)
                    or sim(hyp[idxs[t + 1]]["n"], B[1]) >= 0.60):
                split = t; break
        if split is None:
            if k in end:
                end[k] = max(end[k], idxs[-1])
        else:
            if split > 0 and k in end:
                end[k] = max(end[k], idxs[split - 1])
            if nxt in start:
                start[nxt] = min(start[nxt], idxs[split])

    def snap(lo, hi, ceil):
        """Put the cut in the reciter's pause, not on whisper's word boundary.

        The window is whisper's end of one ayah's last word to its start of
        the next ayah's first word. On recitation those two timestamps are
        usually identical, so the window is a single point and can contain
        nothing: measured on Al-Fatihah, all six seams had a zero or near-zero
        window and the real pause sat 0.42 to 0.65s later than the timestamp.
        Falling back to the midpoint therefore inherited whisper's bias and
        cut every ayah short by about half a second.

        So when nothing lies inside the window, look just outside it and take
        the nearest real pause. Beyond SNAP_PAD there is no pause belonging to
        this seam, which is the reciter running two ayat together, and the
        midpoint is then the honest answer.
        """
        inside = [(s, e) for s, e in sil if lo <= (s + e) / 2 <= hi]
        if inside:
            s, e = max(inside, key=lambda x: x[1] - x[0])
            return (s + e) / 2
        mid = (lo + hi) / 2
        near = [(s, e) for s, e in sil
                if lo - SNAP_BACK <= (s + e) / 2 <= min(hi + SNAP_FWD, ceil)]
        if near:
            s, e = min(near, key=lambda x: abs((x[0] + x[1]) / 2 - mid))
            return (s + e) / 2
        return mid

    ns = sorted(ayat)
    # Times for ayat the aligner found. Ayat it did not are filled in below.
    t_start = {a: hyp[start[a]]["start"] for a in ns if a in start}
    t_end = {a: hyp[end[a]]["end"] for a in ns if a in end}
    anchored = [a for a in ns if a in t_start]
    if not anchored:
        return None, "no ayah anchored at all"

    gaps = []
    run_ = []
    for a in ns:
        if a in t_start:
            if run_:
                gaps.append((run_, a)); run_ = []
        else:
            run_.append(a)
    if run_:
        gaps.append((run_, None))
    for run_, nxt in gaps:
        prev = [a for a in ns if a < run_[0] and a in t_end]
        lo = t_end[max(prev)] if prev else 0.0
        hi = t_start[nxt] if nxt is not None else total
        wts = [max(1, len(ayat[a])) for a in run_]
        span, acc = hi - lo, 0.0
        for a, w in zip(run_, wts):
            t_start[a] = lo + span * acc / sum(wts)
            acc += w
            t_end[a] = lo + span * acc / sum(wts)

    cuts = [0.0]
    for i, (k, nx) in enumerate(zip(ns, ns[1:])):
        e, s = t_end[k], t_start[nx]
        lo, hi = min(e, s), max(e, s)
        # Always snap. This used to skip snapping when the window was
        # narrower than 50ms, which is exactly the common case: whisper
        # normally ends one ayah's last word at the same instant it starts
        # the next ayah's first. Those seams took the raw timestamp and so
        # inherited its half-second lead, and they were the majority.
        ceil = t_end.get(nx, hi + SNAP_FWD)
        c = snap(lo, hi, ceil)
        c = max(c, cuts[-1] + MIN_SEG)
        # Keep enough audio for every ayah still to come. Without this the
        # forced minimum spacing could march the cut points past the end of
        # the file, and ffmpeg then wrote empty, unplayable mp3s for the tail
        # ayat without reporting anything wrong.
        c = min(c, total - (len(ns) - i - 1) * MIN_SEG)
        cuts.append(c)
    cuts.append(total)

    # No cut should sit inside a word when a pause exists between its
    # neighbours. The snap above works from whisper's word window, and where
    # the aligner has put an ayah's last word on the far side of the pause
    # that window points at speech and no widening of it helps: measured on
    # Basil Mounis, 38 such seams wanted a pause a median 2.1s behind the
    # window, which is further than any reach that stays safe elsewhere.
    # So those are repaired here instead, against the audio rather than the
    # transcript, and only where the move is small enough to be a correction
    # rather than a re-cut.
    for i in range(1, len(cuts) - 1):
        c = cuts[i]
        if any(s0 <= c <= e0 for s0, e0 in sil):
            continue
        cand = [(s0, e0) for s0, e0 in sil
                if cuts[i - 1] + REPAIR_MIN_SEG <= (s0 + e0) / 2
                <= cuts[i + 1] - REPAIR_MIN_SEG
                and abs((s0 + e0) / 2 - c) <= REPAIR_MAX]
        if cand:
            s0, e0 = min(cand, key=lambda x: abs((x[0] + x[1]) / 2 - c))
            cuts[i] = (s0 + e0) / 2

    short = [(ns[i], round(cuts[i + 1] - cuts[i], 2))
             for i in range(len(ns)) if cuts[i + 1] - cuts[i] < MIN_SEG]
    if short:
        return None, f"segments too short to hold audio: {short[:6]}" 
    if any(cuts[i] >= cuts[i + 1] for i in range(len(cuts) - 1)):
        return None, "cut points not monotonic"
    return [(ns[i], cuts[i], cuts[i + 1]) for i in range(len(ns))], None


def truncated_at(ayat, rayah, ref, pairs, hyp):
    """Last ayah the audio actually reaches, if the file is cut short.

    Returns None unless the shortfall really is a truncation: a long run of
    well-covered ayat followed by a tail with essentially no coverage. A
    recording that is merely hard to align is not this shape and must still
    fail, or a bad transcription would quietly ship as a short surah.
    """
    hit = {a: 0 for a in ayat}
    for a, b in pairs:
        if a is not None and b is not None and sim(ref[a], hyp[b]["n"]) >= 0.55:
            hit[rayah[a]] += 1
    ns = sorted(ayat)
    ok = [a for a in ns if hit[a] / max(1, len(ayat[a])) >= MIN_AYAH_COVER]
    if not ok:
        return None
    head = max(ok)
    tail = [a for a in ns if a > head]
    if len(tail) < 3:                       # not a truncation, just a weak end
        return None
    # the part that is there has to be solidly there, and the part that is
    # not has to be genuinely absent rather than merely poor
    kept = [a for a in ns if a <= head]
    if len(ok) / len(kept) < 0.9:
        return None
    # Not "no coverage at all": a handful of common words will match by
    # chance anywhere, and demanding zero hits made the test never fire on
    # the one real truncation in the library.
    tail_words = sum(len(ayat[a]) for a in tail)
    tail_hits  = sum(hit[a] for a in tail)
    if tail_hits / max(1, tail_words) > 0.08:
        return None
    return head


# ---------------------------------------------------------------- per surah

def do_surah(p, src, outdir, ayat_text, whisper, tmp, verify=True, bismillah=False,
             artist="", album_who=""):
    t0 = time.time()
    n, latin = p["surah"], p["latin"]
    rep = {"surah": n, "latin": latin, "ayat": len(ayat_text)}

    # Keyed by reciter as well as surah. Keyed by surah alone, a second
    # reciter silently reused the first one's transcription and timings, and
    # the cuts were then made against the wrong recitation.
    cache = CACHE / p["reciter_dir"] / f"{n:03d}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists():
        c = json.loads(cache.read_text())
        total, hyp = c["total"], c["hyp"]
        # Transcription is the expensive half and does not change. The pauses
        # do, whenever silences() is retuned, and recomputing them costs a
        # decode rather than an hour of whisper, so they carry a version and
        # are refreshed in place.
        if c.get("sil_v") == SIL_V:
            sil = [tuple(x) for x in c["sil"]]
        else:
            wav = tmp / "s.wav"
            to_wav(src, wav)
            sil = silences(wav)
            wav.unlink(missing_ok=True)
            c["sil"], c["sil_v"] = sil, SIL_V
            cache.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        rep["asr"] = "cached"
    else:
        wav = tmp / "s.wav"
        to_wav(src, wav)
        total = duration(wav)
        sil = silences(wav)
        hyp = transcribe(wav, chunk_bounds(sil, total), tmp, whisper)
        wav.unlink(missing_ok=True)
        CACHE.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"total": total, "sil": sil, "hyp": hyp,
                                     "sil_v": SIL_V},
                                    ensure_ascii=False), encoding="utf-8")

    ref, rayah, ayat = [], [], {}
    raw_text = dict(ayat_text)
    for a in sorted(ayat_text):
        ws = words_of(ayat_text[a])
        if a == 1 and bismillah:
            ws = BASMALAH + ws       # spoken, and belongs to ayah 1's file
        ayat[a] = ws
        ref.extend(ws)
        rayah.extend([a] * len(ws))

    if not hyp:
        return {**rep, "status": "FAIL", "why": "no words transcribed"}

    wav = tmp / "s.wav"
    if not wav.exists():
        to_wav(src, wav)
    hyp, fixed = repair(wav, total, ayat, ref, rayah, hyp, raw_text, tmp, whisper)
    wav.unlink(missing_ok=True)
    if fixed:
        rep["repaired"] = fixed

    def score(h):
        pr = align(ref, [x["n"] for x in h])
        return pr, sum(1 for a, b in pr if a is not None and b is not None
                       and sim(ref[a], h[b]["n"]) >= 0.55)

    pairs, matched = score(hyp)

    # Last resort for a short surah whose ayat repeat verbatim. Al-Kafirun's
    # ayat 3 and 5 are the same words, so window repair cannot tell which
    # rendition it is looking at, while one prompted pass over the whole file
    # transcribes all six cleanly. Only for short audio, where the prompt fits.
    if matched / max(1, len(ref)) < MIN_ALIGNED and total <= 180:
        wav2 = tmp / "s.wav"
        if not wav2.exists():
            to_wav(src, wav2)
        whole = transcribe_span(wav2, 0.0, total, tmp, whisper,
                                prompt=" ".join(raw_text[a] for a in sorted(raw_text)))
        wav2.unlink(missing_ok=True)
        if whole:
            pairs2, matched2 = score(whole)
            if matched2 > matched:
                hyp, pairs, matched = whole, pairs2, matched2
                rep["full_prompted"] = True

    frac = matched / max(1, len(ref))
    rep.update({"aligned": round(frac, 4), "ref_words": len(ref), "asr_words": len(hyp),
                "repeats": sum(1 for a, _ in pairs if a is None), "audio_s": round(total, 1)})
    if frac < MIN_ALIGNED:
        # A recording can simply stop early. Basil Mounis's Taha ends at ayah
        # 110 of 135 at the only source that carries it, and the file is
        # byte-identical there, so the tail does not exist to be fetched.
        # Failing the surah outright threw away 110 ayat that are perfectly
        # cut; so when the shortfall is a clean truncation - the ayat up to
        # some point align well and nothing after it aligns at all - cut what
        # is there and say what is missing.
        head = truncated_at(ayat, rayah, ref, pairs, hyp)
        if head:
            ayat = {a: w for a, w in ayat.items() if a <= head}
            ref = ref[:sum(len(w) for w in ayat.values())]
            pairs = [(a, b) for a, b in pairs if a is None or a < len(ref)]
            matched = sum(1 for a, b in pairs
                          if a is not None and b is not None
                          and sim(ref[a], hyp[b]["n"]) >= 0.55)
            frac = matched / max(1, len(ref))
            rep["partial_upto"] = head
            rep["missing_ayat"] = f"{head+1}-{rep['ayat']}"
            rep["aligned"] = round(frac, 4)
            print(f"           note  {n:03d} recording stops at ayah {head}; "
                  f"cutting 1-{head}, {rep['ayat']-head} ayat have no audio",
                  flush=True)
        else:
            return {**rep, "status": "FAIL", "why": f"only {frac:.1%} of words aligned"}

    # A dropped word inside an ayah is harmless; an ayah the aligner barely
    # recognises is where a boundary goes wrong, so gate per ayah instead.
    hit = {a: 0 for a in ayat}
    for a, b in pairs:
        if a is not None and b is not None and sim(ref[a], hyp[b]["n"]) >= 0.55:
            hit[rayah[a]] += 1
    weak = [a for a in ayat if hit[a] / max(1, len(ayat[a])) < MIN_AYAH_COVER]
    if weak:
        # Interpolate only a short run between two confident anchors. Over a
        # whole surah a length model drifts by whole ayat, but between two
        # anchors a few seconds apart it is sound, and the boundary still snaps
        # to a real silence. Anything bigger is refused instead.
        ns = sorted(ayat)
        runs, cur = [], []
        for a in ns:
            if a in weak:
                cur.append(a)
            elif cur:
                runs.append(cur); cur = []
        if cur:
            runs.append(cur)
        if any(len(r) > 3 for r in runs) or len(weak) > max(3, 0.1 * len(ayat)):
            return {**rep, "status": "FAIL",
                    "why": f"ayat barely recognised even after repair: {weak[:10]}"}
        rep["interpolated"] = weak
    cover = sorted((round(hit[a] / max(1, len(ayat[a])), 2), a) for a in ayat)
    rep["weakest_ayah"] = cover[0]
    rep["low_cover"] = [[c, a] for c, a in cover if c < 0.6][:10]

    segs, why = boundaries(ayat, pairs, ref, rayah, hyp, sil, total)
    if segs is None:
        return {**rep, "status": "FAIL", "why": why}

    outdir.mkdir(parents=True, exist_ok=True)
    for a, s, e in segs:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error",
             "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", str(src),
             "-map", "0:a:0", "-c", "copy", "-id3v2_version", "3",
             "-metadata", f"title={latin} {a}",
             "-metadata", f"artist={artist}",
             "-metadata", f"album={latin} ({n:03d}) - {album_who}",
             "-metadata", f"track={a}/{len(segs)}",
             "-y", str(outdir / f"{n:03d}{a:03d}.mp3")], check=True)
    # Nothing leaves this function unplayable: a cut that will not decode is a
    # failure of the split, not of the listener.
    broken = []
    for a, _, _ in segs:
        f = outdir / f"{n:03d}{a:03d}.mp3"
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", str(f)],
                           capture_output=True, text=True)
        try:
            if float(r.stdout.strip()) < MIN_SEG * 0.8:
                broken.append(a)
        except Exception:
            broken.append(a)
    if broken:
        for a, _, _ in segs:
            (outdir / f"{n:03d}{a:03d}.mp3").unlink(missing_ok=True)
        return {**rep, "status": "FAIL",
                "why": f"{len(broken)} cut(s) did not decode: {broken[:8]}"}
    rep["files"] = len(segs)
    rep["longest"] = sorted(((round(e - s, 1), a) for a, s, e in segs), reverse=True)[:3]

    if verify:
        good, bad = 0, []
        for a, _, _ in segs:
            f = outdir / f"{n:03d}{a:03d}.mp3"
            v = tmp / "v.wav"
            run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f),
                 "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(v)])
            r = whisper.transcribe(
                str(v), path_or_hf_repo=MODEL, language="ar", verbose=False,
                condition_on_previous_text=False, temperature=0.0,
                no_speech_threshold=None, logprob_threshold=None,
                compression_ratio_threshold=None)
            v.unlink(missing_ok=True)
            got = [x for x in (normalize(t) for t in r["text"].split()) if x]
            exp = ayat[a]          # already carries the basmalah for ayah 1
            if a == 1 and len(got) >= 3 and sim(" ".join(got[:5]),
                                                " ".join(ISTIADHAH)) >= 0.6:
                got = got[5:]      # drop the opening isti'adhah before scoring
            # collapse repeated renditions before comparing
            coll, i, L = [], 0, len(exp)
            while i < len(got):
                if sim(" ".join(got[i:i + L]), " ".join(exp)) >= 0.75:
                    if coll[-L:] != exp:
                        coll.extend(exp)
                    i += L
                else:
                    coll.append(got[i]); i += 1
            sc = sim(" ".join(coll), " ".join(exp))
            if sc >= VERIFY_OK:
                good += 1
            else:
                bad.append({"ayah": a, "score": round(sc, 2),
                            "heard": " ".join(got)[:110]})
        rep["verified"] = f"{good}/{len(segs)}"
        rep["flagged"] = bad

    rep["status"] = "ok"
    rep["secs"] = round(time.time() - t0)
    return rep


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reciter", required=True)
    ap.add_argument("--surah", type=int, action="append")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--out", default="Ayat")
    ap.add_argument("--report", default=None)
    ns = ap.parse_args()

    import mlx_whisper
    quran = json.loads(QURAN.read_text())
    latin = {s["id"]: s["latin"] for s in quran["surahs"]}
    counts = {s["id"]: s["count"] for s in quran["surahs"]}
    bism = {s["id"]: bool(s["bismillah"]) for s in quran["surahs"]}

    root = TILAWAT / ns.reciter
    srcdir = root / "Surahs"
    # tag the cut files with whoever is actually reciting, read from the app's
    # own reciter registry rather than hard-coded
    artist, album_who = ns.reciter.replace("_", " "), ns.reciter.replace("_", " ")
    try:
        reg = json.loads((TILAWAT / "app" / "data" / "audio.json").read_text())
        for r in reg["reciters"]:
            if r["dir"] == ns.reciter:
                artist, album_who = r["title"], r["latin"]
                break
    except Exception:
        pass
    print(f"reciter: {artist} ({album_who})")
    # whole-surah files only: NNN_Name.mp3, and never a "ماتيسر" selection
    jobs = []
    for f in sorted(srcdir.glob("*.mp3")):
        m = re.match(r"(\d{3})_", f.name)
        if not m or "_mutayassar" in f.name:
            continue
        s = int(m.group(1))
        if ns.surah and s not in ns.surah:
            continue
        jobs.append({"surah": s, "latin": latin[s], "src": f})
    if not ns.all and not ns.surah:
        sys.exit("pass --all or --surah N")

    tmp = pathlib.Path(os.environ.get("TMPDIR", "/tmp")) / "split_ayat"
    tmp.mkdir(parents=True, exist_ok=True)

    reports, t0 = [], time.time()
    for i, j in enumerate(jobs, 1):
        n = j["surah"]
        outdir = root / ns.out / f"{n:03d}_{j['latin'].replace(' ', '-')}"
        have = len(list(outdir.glob(f"{n:03d}*.mp3"))) if outdir.is_dir() else 0
        if have == counts[n]:
            print(f"[{i:2d}/{len(jobs)}] skip  {n:03d} {j['latin']:<18} "
                  f"already {have} files", flush=True)
            reports.append({"surah": n, "latin": j["latin"], "status": "skip",
                            "files": have})
            continue
        print(f"[{i:2d}/{len(jobs)}] ...   {n:03d} {j['latin']:<18} "
              f"{counts[n]} ayat", flush=True)
        try:
            ayat_text = {int(a): d["t"] for a, d in quran["ayat"][str(n)].items()}
            r = do_surah({"surah": n, "latin": j["latin"],
                          "reciter_dir": ns.reciter}, j["src"], outdir,
                         ayat_text, mlx_whisper, tmp, verify=not ns.no_verify,
                         bismillah=bism[n], artist=artist, album_who=album_who)
        except Exception as e:
            r = {"surah": n, "latin": j["latin"], "status": "ERROR", "why": str(e)[:160]}
        reports.append(r)
        tag = r["status"]
        extra = (f"aligned {r.get('aligned', 0):.1%}  verified {r.get('verified', '-')}"
                 if tag == "ok" else r.get("why", ""))
        print(f"           {tag:5s} {n:03d} {j['latin']:<18} {extra}  "
              f"[{r.get('secs', 0)}s]", flush=True)

    out = pathlib.Path(ns.report) if ns.report else (root / ns.out / "_split_report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = [r for r in reports if r["status"] == "ok"]
    print(f"\n{len(ok)} ok, {len([r for r in reports if r['status']=='skip'])} skipped, "
          f"{len([r for r in reports if r['status'] not in ('ok','skip')])} failed, "
          f"in {(time.time()-t0)/60:.0f} min")
    print(f"report: {out}")


if __name__ == "__main__":
    main()
