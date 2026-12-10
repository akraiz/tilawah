#!/usr/bin/env python3
"""The places of prostration, derived from the mushaf text rather than sourced.

A sajdah is not an outside fact that has to be looked up and graded: the
mushaf prints ۩ at each one, and that character is already in the Uthmani text
this app ships. So the list is read out of data/quran.json, which means it
cannot drift from the text on screen and needs no citation beyond the mushaf
itself.

Note on the count. The Madinah mushaf marks fifteen. Several schools count
fourteen, holding ص ٢٤ to be a prostration of thanks rather than of
recitation. The file records what the mushaf marks and says so; it does not
settle the difference.

    python3 tools/build_sajdat.py
"""
import json, pathlib

HERE = pathlib.Path(__file__).resolve().parent
Q = json.loads((HERE.parent / "app" / "data" / "quran.json").read_text())
OUT = HERE.parent / "app" / "data" / "sajdat.json"

SAJDAH = "۩"          # ۩ PLACE OF SAJDAH

rows = []
for s in Q["surahs"]:
    for a in range(1, s["count"] + 1):
        d = Q["ayat"][str(s["id"])][str(a)]
        if SAJDAH not in d["t"]:
            continue
        rows.append({"name": f"{s['name']} {a}", "s": s["id"], "a": a, "b": a,
                     "surah": s["name"], "juz": d["j"], "page": d["p"],
                     "n": len(rows) + 1})

assert len(rows) == 15, f"expected the mushaf's 15 marks, found {len(rows)}"
OUT.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
print(f"{len(rows)} places of prostration -> {OUT.relative_to(HERE.parent)}")
for r in rows:
    print(f"  {r['n']:>2}  {r['surah']:<12} {r['s']}:{r['a']:<4} juz {r['juz']:<3} page {r['page']}")
