#!/usr/bin/env python3
"""Does each ayah file actually contain its ayah?

The other two checks are geometric. verify_cuts.py says the pieces add up;
check_boundaries.py says the seams fall in the reciter's pauses. Neither reads
the words, so neither would notice an ayah filed one place off.

This transcribes every cut file and scores it against the Uthmani text. It is
the slow check, about an hour per reciter, and it is the one that matters
after any change that moves a cut: the repair pass in split_ayat.py can shift
a seam by up to two seconds, which is enough to carry a word across.

    python3 tools/verify_text.py Salman_Al-Mutairi            # all of him
    python3 tools/verify_text.py Salman_Al-Mutairi --sample 8 # 8 random surahs
    python3 tools/verify_text.py Basil_Mounis --surah 37

Run under uv, like the splitter: uv run --with mlx-whisper python3 ...
"""
import argparse, json, pathlib, random, subprocess, sys, time
import importlib.util

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("sa", HERE / "split_ayat.py")
sa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sa)

TILAWAT = HERE.parent
QURAN = json.loads((TILAWAT / "app" / "data" / "quran.json").read_text())


BISM = {s["id"]: bool(s["bismillah"]) for s in QURAN["surahs"]}


def expected(n):
    """Ayah -> normalised words, with the basmalah folded into ayah 1.

    It is heard in the ayah 1 audio but is not part of ayah 1's text, so
    scoring without it would flag every surah's opening. Which surahs it
    applies to comes from the same per-surah flag the splitter uses, not from
    "every surah but At-Tawbah": in Al-Fatihah the basmalah *is* ayah 1, and
    prepending it there scores the opening against a doubled text.
    """
    ay = {int(a): [w for w in (sa.normalize(t) for t in QURAN["ayat"][str(n)][a]["t"].split()) if w]
          for a in QURAN["ayat"][str(n)]}
    if BISM.get(n):
        ay[1] = sa.BASMALAH + ay[1]
    return ay


def score(got, exp):
    """Similarity, tolerating the isti'adhah and repeated renditions."""
    if len(got) >= 3 and sa.sim(" ".join(got[:5]), " ".join(sa.ISTIADHAH)) >= 0.6:
        got = got[5:]
    coll, i, L = [], 0, len(exp)
    while i < len(got):
        if sa.sim(" ".join(got[i:i + L]), " ".join(exp)) >= 0.75:
            if coll[-L:] != exp:
                coll.extend(exp)
            i += L
        else:
            coll.append(got[i]); i += 1
    return sa.sim(" ".join(coll), " ".join(exp))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reciter")
    ap.add_argument("--surah", type=int, action="append")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--report", default=None)
    ns = ap.parse_args()

    import mlx_whisper
    root = TILAWAT / ns.reciter
    dirs = sorted(d for d in (root / "Ayat").iterdir() if d.is_dir())
    if ns.surah:
        dirs = [d for d in dirs if int(d.name[:3]) in ns.surah]
    if ns.sample:
        random.seed(0)
        dirs = sorted(random.sample(dirs, min(ns.sample, len(dirs))))

    tmp = pathlib.Path("/tmp/verify_text"); tmp.mkdir(parents=True, exist_ok=True)
    rows, t0 = [], time.time()
    for i, d in enumerate(dirs, 1):
        n = int(d.name[:3])
        exp = expected(n)
        files = sorted(f for f in d.glob("*.mp3") if not f.stem.endswith("000"))
        good, bad = 0, []
        for f in files:
            a = int(f.stem[3:])
            if a not in exp:
                continue
            w = tmp / "v.wav"
            sa.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f),
                    "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", str(w)])
            r = mlx_whisper.transcribe(
                str(w), path_or_hf_repo=sa.MODEL, language="ar", verbose=False,
                condition_on_previous_text=False, temperature=0.0,
                no_speech_threshold=None, logprob_threshold=None,
                compression_ratio_threshold=None)
            w.unlink(missing_ok=True)
            got = [x for x in (sa.normalize(t) for t in r["text"].split()) if x]
            s = score(got, exp[a])
            if s >= sa.VERIFY_OK:
                good += 1
            else:
                bad.append({"ayah": a, "score": round(s, 2),
                            "heard": " ".join(got)[:100]})
        rows.append({"surah": n, "name": d.name, "ayat": len(files),
                     "good": good, "flagged": bad})
        mark = "ok  " if not bad else "FLAG"
        print(f"[{i:3d}/{len(dirs)}] {mark} {d.name:<22} {good}/{len(files)}"
              f"  [{time.time()-t0:.0f}s]", flush=True)

    tot = sum(r["ayat"] for r in rows)
    ok = sum(r["good"] for r in rows)
    print(f"\n{ns.reciter}: {ok}/{tot} ayat read back correctly "
          f"({ok/max(1,tot):.1%}), {len(dirs)} surahs, {(time.time()-t0)/60:.0f} min")
    for r in rows:
        for b in r["flagged"][:4]:
            print(f"  {r['name']} ayah {b['ayah']}  score {b['score']}  heard: {b['heard']}")
    if ns.report:
        pathlib.Path(ns.report).write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if ok < tot else 0


if __name__ == "__main__":
    sys.exit(main())
