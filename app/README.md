# Tilawat

A local Quran reader and ayah player. Find a surah, read it in the exact mushaf
rasm, and follow it ayah by ayah with a reciter, or silently at the reciter's
own pace.

## Run it

Double-click `../START_TILAWAT.command`, or:

```bash
python3 app/serve.py          # http://127.0.0.1:8777
```

Python 3 stdlib only, no dependencies.

## The layout

Borrowed from YouTube's shape, repurposed: the big centre panel is the ayah,
not a video.

```
┌───────────────────────────────────────────────────────────────┐
│ ☰ تلاوة       [ أدخل كلمة للبحث في القرآن الكريم   🔍 ]    ⌂ │
├─────────────┬───────────────────────────────┬─────────────────┤
│ الأجزاء ١-٣٠ │ home → 114 surahs, by juz     │ القرّاء          │
│             │ read → one ayah in focus,     │   pick, swap    │
│ مواضع مشهورة │        the rest dimmed,       ├─────────────────┤
│ (per juz)   │        auto-scrolling          │ التفسير         │
│             │ search → ayah + juz + page    │ في ظلال القرآن   │
├─────────────┴───────────────────────────────┴─────────────────┤
│ ⏮ ▶ ⏭  الكهف · آية ١٠ (١٠/١١٠) ━━●━━ صامت تكرار ×1 ⧉        │
└───────────────────────────────────────────────────────────────┘
```

**Home** lists every surah grouped under its juz, scrolling continuously. Each
card shows a dot per reciter: filled where that reciter has the audio.

**Reading** puts one ayah in focus and dims the rest. During playback the focus
follows the recitation and the page scrolls itself, so nothing needs clicking.
Click any ayah to focus it; click `▶ من هنا` to start there.

**Search** matches across all 6236 ayat and reports surah, ayah, juz and page.
Type for instant suggestions, Enter for the full result list.

Keyboard: space plays and pauses, ← and → move an ayah.
The URL carries the view, so `#s=18&f=1&t=110&a=10` is a bookmark.

## Devices

One root size per class. Everything that must scale is a multiple of it, so a
television across a room and a phone in one hand are the same layout at two
scales rather than two layouts to keep in step.

| | width | root | layout |
|---|---|---|---|
| phone | < 768 | 16px | one column, rails become panels, two-row player |
| tablet | 768-1199 | 17px | one column, measure capped at 46rem |
| laptop | 1200-1699 | 16px | three columns |
| TV | ≥ 1700 | 21px | ayah centred, player floats in a corner |

`--fs-ayah` carries the mushaf line: 1.69rem on a phone, 2.25 on a tablet,
2.375 on a laptop, 3.25 on a TV. `--tap` is the smallest thing worth aiming
at, 2.375rem by default and **2.75rem (44px) on a phone or any coarse
pointer** — a phone is touched whatever its user agent claims.

### The rails do not vanish, they move

Below 1200px there is no room for the side rails. They used to be
`display:none`, which did not relocate the tafsir and the index so much as
delete them: on a 390px screen the menu, the sources and four of the player's
controls sat at negative x, off the side of the glass and unreachable.

Now the panel **lifts the rail's own nodes** into the sliding sheet and puts
them back on close. They keep their ids, so `buildQaris()`, `loadTafsir()` and
`drawRail()` go on writing to the same elements wherever those currently live.
Nothing is built twice and there is no second copy to fall out of step.

The player's secondary controls sit in `.ptools`, which is `display:contents`
on a wide screen — so they lay out in the single row exactly as before — and a
sideways-scrolling second row once the row runs out.

### Driving

Each mode is only offered where it is plausible: no `شاشة كبيرة` on a phone,
no `القيادة` on a laptop. Driving stays available on a phone and a tablet,
which is what ends up on a dashboard mount.

`القيادة` dims every ayah but the one being recited, sets the transport to
4rem with a 5rem play button, and puts the reciter's face next to it: one tap
to change shaikh without reading anything. The ayah stays at 2.5rem.

### Television

Entered on its own at 1700px and wider: a screen that size gets the big
layout without being asked, because nobody wants to hunt for a setting with a
remote in their hand. The pointer used to have to be coarse as well, which
ruled out every television driven by a keyboard or a phone app.

A choice beats the guess. Turning the mode on or off by hand is remembered in
`localStorage`, and the screen size stops arguing with it after that. The ayah is centred in a
38rem measure and the player stops being a full-width bar: it becomes a
rounded card in the bottom corner, so the page keeps the screen. The card
keeps exactly two controls, the tafsir panel the screen extends into and the
way back out.

## Reader mode, timed by the shaikh

`صامت` plays nothing but still advances ayah by ayah, holding each one for
**exactly as long as the reciter spends on it**. The timing comes from the real
duration of each audio file, measured at build time into `data/audio.json`, so a
silent read keeps the recitation's pacing. The speed control scales it.

## The floating mini window

`⧉` in the player opens a **Document Picture-in-Picture** window: a real OS
window that stays on top while the browser is minimised or behind another app,
holding live DOM rather than a video. It shows the ayah being recited in its
mushaf rasm, the surah, ayah, juz and page, and four controls: previous, play
and pause, next, and repeat this ayah.

The audio element stays in the main page, so those buttons drive exactly the
same playback. The window follows along as the recitation advances.

Chrome 116 or newer. Elsewhere the button is disabled and says why. The same
glyph rule applies inside it: if the page font will not load there, it shows
the Uthmani text instead of the glyphs in a substitute face.

## Tafsir

The right rail shows في ظلال القرآن for whichever ayah is in focus, pulled from
quran-tafsir.net and cached in `app/tafsir/` after the first view. Sayyid Qutb
comments on passages rather than on every ayah, so an entry can be long, short,
or absent; absent is reported as "no commentary", not as an error.

## Typography

Three faces, each doing one job. All self-hosted, nothing fetched at runtime.

| Where | Face | Why |
|---|---|---|
| The ayah | the mushaf page's own glyph font | it *is* the printed page |
| Everything else in the interface | **Alan Sans** (OFL) | clean Arabic UI face, variable 300–900 |
| Anything holding Quranic Unicode | **Estedad** (OFL) | it covers the Quranic marks |

The split is not cosmetic. Measured against the full Uthmani text, Alan Sans is
missing **11,500 characters**: the waqf marks (`ۚ ۖ ۗ`), the small high marks
(`۟`), and `ۥ`/`ۦ`, the small waw and yeh that sit *inside* words like `لَهُۥ`.
Estedad covers all of them. So the Uthmani line, the tafsir body, the search
results and the search suggestions are set in Estedad; the chrome is Alan Sans.

Mixing is per element, never per word: a stack like `'Alan Sans', 'Estedad'`
would let the browser pull individual marks from the second face mid-word.
`selftest.html` walks the DOM and fails if any element containing a Quranic
mark resolves to the interface font.

Refresh the mirrored copies with `python3 tools/fetch_ui_fonts.py`.

## The text is the printed page, not a lookalike

Ayah text is quran.com's `code_v2`: every word on a mushaf page is one glyph in
a font built for that page alone, so rendering it reproduces the printed Madinah
page, rosette included. Reasoning: `../../Quran_Ayah_Audio/MUSHAF_RASM.md`.

Three consequences this app has to respect.

**Copy never gives you the glyphs.** A glyph string pasted elsewhere is garbage,
and the same codepoint is a different word on a different page. Every copy
button puts the **Uthmani Unicode** on the clipboard. Press `النص` on an ayah to
see exactly what will be copied.

**A missing page font is worse than tofu.** The glyphs live in Arabic
Presentation Forms, a block ordinary system Arabic fonts also cover, so before
the page font arrives a browser will substitute a face and render fluent-looking
Arabic that is not the ayah. Caught in testing, with Al-Kahf 9-11 reading
"تن تى تي ثر ثز ثم". Glyphs are therefore never written into the page until
their own font is confirmed loaded, and every glyph is checked against that
font's coverage before drawing.

**Fonts load per page, lazily.** Al-Baqarah spans 48 mushaf pages, about 9MB of
fonts. They are fetched as their ayat approach the viewport, not up front.

## Searching across two orthographies

Uthmani rasm omits alifs that modern spelling writes: `ٱلسَّمَٰوَٰتِ` against
`السماوات`. Search strips diacritics, tatweel **and every alif** from both sides,
so typing either spelling finds the ayah.

## Files

```
app/
├── serve.py        local server; proxies and caches page fonts and tafsir
├── index.html      the whole app, one file
├── build_data.py   regenerate data/ (re-run after adding audio)
├── selftest.html   148 checks → http://127.0.0.1:8777/app/selftest.html
├── data/
│   ├── quran.json     114 surahs; per ayah: glyphs, page, juz, Uthmani text
│   ├── audio.json     which reciter has which ayah, plus each ayah duration
│   └── passages.json  47 well-known passages, each verified against the text
├── fonts/          mushaf page fonts, cached on first use (~200KB each)
│   ├── ui.css      @font-face for the two interface faces
│   └── ui/         Alan Sans + Estedad woff2, mirrored locally
└── tafsir/         one JSON per ayah, cached on first view
```

## Audio

`build_data.py` **scans** rather than assumes, so any layout works: a file named
`SSSAAA.mp3` anywhere under a reciter folder is picked up. A reciter with no
audio for the chosen range is greyed out rather than failing on play.

**Add a reciter:** drop the folder in `Tilawat/`, add a line to `RECITERS` in
`build_data.py`, re-run it.

Basil Mounis's As-Saffat is a tilawah **with repetition**: ayah 75 is recited
seven times, so that file runs 81 seconds. See `../Basil_Mounis/Ayat/037_As-Saffat/_README.md`.

For surahs that open with the basmalah, it is **heard** in the ayah 1 audio but
not **shown**, because this source does not treat it as part of ayah 1's rasm.
The app says so rather than quietly drawing it in a different font.

## Internet

Needed three times: once when `build_data.py` fetches the text, once per mushaf
page the first time you open it, and once per ayah whose tafsir you first view.
Everything is cached on disk afterwards.
