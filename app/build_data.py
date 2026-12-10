#!/usr/bin/env python3
"""Build the app's two data files. Run once; re-run when audio is added.

    data/quran.json  114 surahs: Arabic name, ayah count, and per ayah the
                     code_v2 glyph string, its mushaf page, and the Uthmani
                     Unicode. Glyphs are for display, Uthmani is for copying:
                     see ../../Quran_Ayah_Audio/MUSHAF_RASM.md for why a glyph
                     string pasted anywhere else is garbage.
    data/audio.json  which reciter has which ayah, as a path relative to the
                     Tilawat folder. Built by scanning, not by assuming, so the
                     one surah that sits in a subfolder is picked up for free.
"""
import json, pathlib, re, sys, time, urllib.request

API = "https://api.quran.com/api/v4"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
HERE = pathlib.Path(__file__).resolve().parent
TILAWAT = HERE.parent

# Where each reciter's per-ayah audio is served from in production. Nine of
# these sets were downloaded from verse.mp3quran.net, at the bitrate named in
# the folder, and stream straight back from it, so only the three cut in this
# project need hosting of our own.
#
# everyayah.com mirrors the same files byte for byte (verified: identical
# sha256 on all nine) and would serve as a fallback, but mp3quran is the
# source these were chosen from, so it is the one we call.
MEDIA_MP3QURAN = "https://verse.mp3quran.net/data/"
MEDIA_OURS     = "https://media.tilawah.space/"

RECITERS = [
    {"id": "yaser", "title": "ياسر سلامة", "latin": "Yaser Salamah", "dir": "Yaser_Salamah_128kbps"},
    {"id": "basil", "title": "باسل مؤنس", "latin": "Basil Mounis",
     "dir": "Basil_Mounis", "url": "https://midad.com/collection/465379/%D9%85%D8%B5%D8%AD%D9%81-%D8%A8%D8%A7%D8%B3%D9%84-%D9%85%D8%A4%D9%86%D8%B3-%D9%85%D8%B1%D8%AA%D9%84"},
    {"id": "shaatree", "title": "أبو بكر الشاطري", "latin": "Abu Bakr Ash-Shaatree", "dir": "Abu_Bakr_Ash-Shaatree_128kbps"},
    {"id": "alijaber", "title": "علي عبد الله جابر", "latin": "Ali Jaber", "dir": "Ali_Jaber_64kbps"},
    {"id": "abdulbasit", "title": "عبد الباسط عبد الصمد", "latin": "Abdul Basit Abdul Samad", "dir": "Abdul_Basit_Murattal_192kbps"},
    {"id": "ahmedamer", "title": "أحمد عامر", "latin": "Ahmed Amer",
     "dir": "Ahmed_Amer", "url": "https://way2quran.com/ar/reciters/ahmed-amer"},
    {"id": "husary", "title": "الحصري", "latin": "Al-Husary", "dir": "Husary_128kbps"},
    {"id": "minshawy", "title": "المنشاوي", "latin": "Al-Minshawy", "dir": "Minshawy_Murattal_128kbps"},
    {"id": "tablaway", "title": "الطبلاوي", "latin": "Al-Tablaway", "dir": "Mohammad_al_Tablaway_128kbps"},
    {"id": "ayyoub", "title": "محمد أيوب", "latin": "Muhammad Ayyoub", "dir": "Muhammad_Ayyoub_128kbps"},
    {"id": "jibreel", "title": "محمد جبريل", "latin": "Muhammad Jibreel", "dir": "Muhammad_Jibreel_128kbps"},
    {"id": "mutairi", "title": "سلمان عبيد المطيري", "latin": "Salman Obaid Al-Mutairi",
     "dir": "Salman_Al-Mutairi", "url": "https://way2quran.com/ar/reciters/salman-obaid-al-mutairi"},
]

# Cut in this project, so nobody else serves them: these are the only sets that
# go in our bucket. Everything not listed here was downloaded per-ayah from
# mp3quran and is fetched back from there.
OURS = {"Basil_Mounis", "Salman_Al-Mutairi", "Ahmed_Amer"}

for _r in RECITERS:
    _ours = _r["dir"] in OURS
    _r["media"] = MEDIA_OURS if _ours else MEDIA_MP3QURAN
    # mp3quran serves one flat directory per reciter, so the remote name is
    # always <dir>/<SSSAAA>.mp3 however the local copy happens to be filed.
    # Yaser's Al-Kahf sits in a Kahaf/ subfolder on this disk, and pasting
    # that local path onto the remote base 404s all 110 of its ayat. Our own
    # bucket mirrors the local layout exactly, so it is not flat.
    if not _ours:
        _r["flat"] = True

# A reciter with no base would fall back to a relative path and 404 in
# production, which is a silent failure, so refuse to build without one.
assert all(r.get("media") for r in RECITERS), "reciter missing a media base"
assert {r["dir"] for r in RECITERS} >= OURS, "OURS names a reciter that is not listed"


def get(path, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(f"{API}/{path}", headers={
                "User-Agent": UA, "Referer": "https://quran.com/"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def scan_audio():
    """Map reciter -> surah -> ayah -> path, from whatever is actually on disk."""
    out, counts = {}, {}
    for rec in RECITERS:
        root = TILAWAT / rec["dir"]
        per = {}
        if root.is_dir():
            for f in root.rglob("*.mp3"):
                m = re.fullmatch(r"(\d{3})(\d{3})", f.stem)
                if not m:
                    continue          # whole-surah files and anything else
                s, a = int(m.group(1)), int(m.group(2))
                per.setdefault(str(s), {})[str(a)] = str(f.relative_to(TILAWAT))
        out[rec["id"]] = per
        counts[rec["id"]] = sum(len(v) for v in per.values())
    return out, counts


def main():
    print("chapters ...", flush=True)
    chapters = get("chapters?language=ar")["chapters"]

    surahs = []
    for c in chapters:
        surahs.append({"id": c["id"], "name": c["name_arabic"],
                       "latin": c["name_simple"], "count": c["verses_count"],
                       "bismillah": c["bismillah_pre"]})

    ayat = {}
    for c in chapters:
        n = c["id"]
        code = get(f"quran/verses/code_v2?chapter_number={n}")["verses"]
        uth = get(f"quran/verses/uthmani?chapter_number={n}")["verses"]
        if len(code) != c["verses_count"] or len(uth) != c["verses_count"]:
            sys.exit(f"ABORT surah {n}: expected {c['verses_count']} ayat, "
                     f"got {len(code)} glyph and {len(uth)} text rows")
        by = {}
        for cv, uv in zip(code, uth):
            if cv["verse_key"] != uv["verse_key"]:
                sys.exit(f"ABORT: verse_key mismatch {cv['verse_key']} vs {uv['verse_key']}")
            a = cv["verse_key"].split(":")[1]
            by[a] = {"g": cv["code_v2"], "p": cv["v2_page"],
                     "t": uv["text_uthmani"].strip()}
        ayat[str(n)] = by
        print(f"  surah {n:3d} {c['name_arabic']:<12} {len(by):3d} ayat", flush=True)

    audio, counts = scan_audio()

    (HERE / "data" / "quran.json").write_text(json.dumps(
        {"surahs": surahs, "ayat": ayat}, ensure_ascii=False), encoding="utf-8")
    (HERE / "data" / "audio.json").write_text(json.dumps(
        {"reciters": RECITERS, "have": audio}, ensure_ascii=False), encoding="utf-8")

    print("\naudio found:")
    for rec in RECITERS:
        have = audio[rec["id"]]
        print(f"  {rec['latin']:<14} {counts[rec['id']]:5d} ayat across "
              f"{len(have)} surah(s)")
    print("wrote data/quran.json and data/audio.json")


if __name__ == "__main__":
    main()
