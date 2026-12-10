#!/usr/bin/env python3
"""Rebuild app/data/audio.json only: what each reciter has, and how long it is.

Separate from build_data.py because that one re-fetches all 114 surahs of text
(about seven minutes) and would overwrite quran.json, which now also carries the
juz map. Adding audio does not change the text, so this is the one to run.
"""
import json, pathlib, re, subprocess, sys, time
import concurrent.futures as cf

TILAWAT = pathlib.Path(__file__).resolve().parent.parent
OUT = TILAWAT / "app" / "data" / "audio.json"
old = json.loads(OUT.read_text())

AVATARS = ("avatar.jpg", "avatar.jpeg", "avatar.png", "avatar.webp")

have = {}
for rec in old["reciters"]:
    # Drop avatar.jpg (or .png/.webp) in the reciter's folder and it is picked
    # up here; without one the app falls back to the initial-letter badge.
    rec.pop("img", None)
    for cand in AVATARS:
        f = TILAWAT / rec["dir"] / cand
        if f.exists():
            rec["img"] = str(f.relative_to(TILAWAT))
            print(f"  avatar for {rec['latin']}: {rec['img']}")
            break
    per = {}
    root = TILAWAT / rec["dir"]
    if root.is_dir():
        for f in root.rglob("*.mp3"):
            m = re.fullmatch(r"(\d{3})(\d{3})", f.stem)
            if not m:
                continue
            s, a = int(m.group(1)), int(m.group(2))
            # SSS000.mp3 is the surah's basmalah, not an ayah: these sets ship
            # one per surah and it would otherwise land in the map as ayah 0.
            if a == 0:
                continue
            per.setdefault(str(s), {})[str(a)] = str(f.relative_to(TILAWAT))
    have[rec["id"]] = per
    print(f"  {rec['latin']:<15} {sum(len(v) for v in per.values()):5d} ayat "
          f"across {len(per):3d} surah(s)", flush=True)

prev = old.get("dur", {})
# Re-probe anything written since the last scan. Taking a cached duration on
# the strength of the path alone is wrong whenever a surah is re-cut: the file
# at that path is a different file, and the stale number then drives the
# progress bar and the silent reader's pacing.
stamp = OUT.stat().st_mtime if OUT.exists() else 0
def fresh(rid, s, a, rel):
    d = prev.get(rid, {}).get(s, {}).get(a)
    if not d:
        return False
    try:
        return (TILAWAT / rel).stat().st_mtime <= stamp
    except OSError:
        return False
jobs = [(rid, s, a, rel) for rid, per in have.items()
        for s, ay in per.items() for a, rel in ay.items()
        if not fresh(rid, s, a, rel)]
print(f"probing {len(jobs)} new files ...", flush=True)

def dur(j):
    rid, s, a, rel = j
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(TILAWAT / rel)],
                       capture_output=True, text=True)
    try:
        return rid, s, a, round(float(r.stdout.strip()), 2)
    except Exception:
        return rid, s, a, None

d = {rid: {s: dict(v) for s, v in prev.get(rid, {}).items()} for rid in have}
bad, t0 = 0, time.time()
with cf.ThreadPoolExecutor(12) as ex:
    for rid, s, a, v in ex.map(dur, jobs):
        if v is None:
            bad += 1
            continue
        d.setdefault(rid, {}).setdefault(s, {})[a] = v
# drop durations for files that no longer exist
for rid in list(d):
    for s in list(d[rid]):
        d[rid][s] = {a: v for a, v in d[rid][s].items() if have.get(rid, {}).get(s, {}).get(a)}
        if not d[rid][s]:
            del d[rid][s]

OUT.write_text(json.dumps({"reciters": old["reciters"], "have": have, "dur": d},
                          ensure_ascii=False), encoding="utf-8")
print(f"done in {time.time()-t0:.0f}s, unreadable {bad}")
for rid in have:
    n = sum(len(v) for v in d[rid].values())
    tot = sum(x for v in d[rid].values() for x in v.values())
    print(f"  {rid}: {n} durations, {tot/3600:.2f} h")
