# tools

Build-side scripts. The app itself needs none of them at runtime.

| Script | Job |
|---|---|
| `split_ayat.py` | cut a whole-surah recitation into one file per ayah |
| `verify_cuts.py` | check that cuts still add up to the recording they came from |
| `check_boundaries.py` | check that cuts land in the reciter's pauses, not mid-word |
| `verify_text.py` | check that each ayah file actually contains its ayah |
| `nudge_seam.py` | move one seam that put a word in the wrong file |
| `rescan_audio.py` | rebuild `app/data/audio.json` (coverage, per-ayah durations, avatars) |
| `fetch_icons.py` | mirror the Material Symbols the UI uses into `app/data/icons.json` |
| `fetch_ui_fonts.py` | mirror Alan Sans + Estedad into `app/fonts/ui/` |
| `make_reel.py` | render a range of ayat to a video for social |

## Splitting

```bash
uv run --with mlx-whisper python3 tools/split_ayat.py \
    --reciter Salman_Al-Mutairi --all \
    --report Salman_Al-Mutairi/Ayat/_split_report.json
```

Needs `mlx-whisper`, which lives in the uv environment, not in the system
python. Run it any other way and it fails at the import.

How it works: transcribe with word timestamps, align the words to the Uthmani
text with Needleman-Wunsch, take each ayah's first word as its anchor, then
snap the cut to the reciter's nearest real pause. Cutting is stream-copy, so
no re-encode.

### Where the pause is, and where whisper thinks it is

Three settings decide whether a seam lands in silence or in the middle of a
word. All three were wrong at once, and the result was every transition about
half a second early.

**The silence threshold is measured, not fixed.** It used to be `-15 dBFS`.
These recordings peak at -13 to -15 dBFS, so that line sat *above* the speech
and `silencedetect` returned most of the recitation as silence. The line is
now drawn per recording, a quarter of the way up from that file's own noise
floor to its own speech level.

**Every seam gets snapped.** Snapping used to be skipped when whisper's window
was narrower than 50ms. That is the common case, not the rare one: whisper
normally ends one ayah's last word at the same instant it starts the next
ayah's first, so most seams took the raw timestamp.

**The search reaches forward, because whisper runs early.** Measured over 207
missed cuts, 204 had the real pause *later* than the cut and 3 earlier. So the
search is asymmetric, `SNAP_FWD` 1.5s against `SNAP_BACK` 0.5s, bounded by the
end of the following ayah's words so a long reach cannot take the next seam's
pause and swallow a short ayah whole.

Before and after, on Salman Al-Mutairi's full mushaf:

```
cuts landing in a real pause     5243/5894  (89%)  ->  5949/5978  (99.5%)
surahs with every seam clean         59/114        ->     113/114
```

Rate: roughly two minutes per surah on an M-series mac. All 114 takes about
three and a half hours.

Only whole-surah files are read: `NNN_Name.mp3`. A `_mutayassar` file is a
selection, not the surah, and is skipped. A surah whose output already holds
the right number of files is skipped too, so a re-run resumes. **To redo a
surah, delete its output folder first.**

### The transcription cache is per reciter

```
~/.cache/tilawat-asr/<Reciter_Dir>/NNN.json
```

Transcription is the slow part, so it is cached. It was first keyed by surah
number alone, and the second reciter through the tool silently inherited the
first one's transcription: 32 of Salman Al-Mutairi's surahs were cut using
Basil Mounis's timings. Where the two recitations differ enough in length the
cuts land in the wrong ayah, and where they differ a lot ffmpeg writes cut
points past the end of the file as unplayable 869-byte stubs.

The reciter directory is part of the key now. `TILAWAT_ASR_CACHE` moves the
cache; deleting a reciter's folder under it forces a re-transcribe.

### What makes a split fail

A surah fails rather than shipping doubtful cuts when:

- fewer than 75% of the text's words align to transcribed words
- any ayah gets less than 34% of its words matched, after a repair pass and a
  prompted re-transcribe
- any segment comes out under 0.5s, which means the anchors are nonsense
- any cut file will not decode

A failure leaves no output: the files are deleted so a half-cut surah cannot
be mistaken for a finished one.

Reciters who repeat ayat are handled: the aligner anchors the **last**
rendition, and a run of inserted words is reassigned to the ayah that follows.
Basil's As-Saffat recites ayah 75 seven times, so that one file runs 81s.

## Verifying

Three faults, three checks, and none of them substitutes for another.

```
verify_cuts.py        do the pieces add up to the recording?     seconds
check_boundaries.py   do the seams fall in the reciter's pauses?  ~1 min
verify_text.py        does each file contain its own ayah?        ~1 h
```

The first two are geometric and fast. They cannot read, so they cannot see an
ayah filed one word off: a seam can sit in a perfectly good pause and still be
the wrong pause, the breath a reciter takes before his closing word rather
than the break after it. Only the third catches that, and it is the one to run
after any change that moves a cut.

Measured over all 9059 cut files, most of what the text check flags is not a
cut defect at all:

```
                     flagged   whisper misreading   words in the wrong file
Salman Al-Mutairi        108                   95                        13
Basil Mounis             148                  139                         9
```

`بينات` heard for `بينت`, `الداعي` for `الداع`. Basil's rate is the higher of
the two because his murattal is slow with long madd, which whisper handles
worse, not because his cuts are worse.

```bash
python3 tools/verify_cuts.py                 # every reciter that was split
python3 tools/verify_cuts.py Basil_Mounis    # one
```

ffprobe only, no transcription, about a minute for all of it. A split is a
partition of the recording, so it asserts the arithmetic:

```
┌──────────────── 009_At-Tawbah.mp3 · 2969.4s ────────────────┐
│ 009001 │ 009002 │ 009003 │ ... │ 009128 │ 009129 │
└─────────────────────────────────────────────────────────────┘
          sum of the pieces == the whole, within 1%
```

Three failures, each meaning something specific:

- **mismatch**, pieces do not sum to the whole: the cuts were computed against
  different audio than they were applied to. This is the signature of the
  cache bug above.
- **too-short**, a segment under 0.5s: bad anchors, from before the clamp.
- **undecodable**: cut points ran past the end of the file.

Exits non-zero if anything failed, so it can gate a build. Reciters whose
per-ayah files arrived already cut have no source to compare against and are
reported as such, not flagged.

## Checking the seams

```bash
python3 tools/check_boundaries.py                      # every split reciter
python3 tools/check_boundaries.py Salman_Al-Mutairi 5  # one surah, cut by cut
```

Decodes the source, finds where the voice actually stops, and asks whether
each cut landed there. The transcription gate cannot do this: a cut half a
second early still contains all the words, so whisper reads it back correctly
and the surah passes while sounding wrong. It is an acoustic fault and only an
acoustic check finds it.

Two things it is careful about:

- **Seams with no pause to aim at.** A reciter runs short ayat together. Where
  no pause exists within a second of the seam there was nothing to hit, so
  those are counted apart rather than held against the split.
- **mp3 frame rounding.** A stream-copy cut lands on a frame boundary, so each
  file runs about 26ms long. Summed, that walks two or three seconds ahead
  over a long surah and makes good cuts look late. The total overshoot is
  known, so it is spread back across the seams before anything is measured.

## Checking the words

```bash
uv run --with mlx-whisper python3 tools/verify_text.py Salman_Al-Mutairi
uv run --with mlx-whisper python3 tools/verify_text.py Basil_Mounis --sample 8
```

Transcribes every cut file and scores it against the Uthmani text. Tolerates
the isti'adhah before ayah 1 and collapses repeated renditions before
comparing, so a reciter who repeats an ayah seven times still scores clean.
The basmalah is folded into ayah 1 using the same per-surah flag the splitter
uses, not "every surah but At-Tawbah": in Al-Fatihah the basmalah *is* ayah 1.

## Fixing one seam

```bash
uv run --with mlx-whisper python3 tools/nudge_seam.py Salman_Al-Mutairi \
    --seam 23:69:late --seam 26:133:early
```

`late` where the file opens with the previous ayah, `early` where it closes
with the next. The two files either side of a seam are, concatenated, exactly
the original span, so the seam moves without touching the rest of the surah.
It tries the three nearest pauses in that direction, then falls back to
whisper's word timestamps for the case where the reciter elongates his closing
word and runs straight on, leaving no pause anywhere near the right place.

**The move is kept only if whisper then reads both ayat back better**, else the
originals are restored. Of 22 bleeds found across both reciters it fixed 12,
refused 10, and one of the refusals would have made things worse (2:186,
0.81 down to 0.69).

The 10 it cannot fix are not bugs in it. At 9:119/120 the word الصادقين is
split across the two files because the reciter never stops; Basil's remaining
five are his short oath ayat, والفجر and والضحى, run together the same way.
No boundary placement yields two clean files there.

## After any audio change

```bash
python3 tools/rescan_audio.py
```

Rewrites `app/data/audio.json` only, leaving the Quran text alone. The app
reads coverage from it, so a reciter stays greyed out until this runs.

## Making a video

```bash
python3 tools/make_reel.py --reciter mutairi --surah 13 --from 28 --to 29
python3 tools/make_reel.py --reciter husary --surah 112 --from 1 --to 4 --format feed
python3 tools/make_reel.py --reciter abdulbasit --surah 18 --from 10 --to 10 \
    --format wide --out ~/Desktop/kahf10.mp4
```

One card per ayah, each held for **exactly as long as that reciter spends on
it**. Nothing is timed by hand: the per-ayah durations are already measured in
`data/audio.json`, and the ayah files are concatenated in order, so the video
cannot drift out of sync with the recitation.

| `--format` | size | for |
|---|---|---|
| `reel` (default) | 1080x1920 | Reels, Stories, TikTok |
| `feed` | 1080x1350 | Instagram feed, 4:5 |
| `wide` | 1920x1080 | YouTube, presentations |

Output lands in `reels/` unless `--out` says otherwise. Everything is local:
the text, the page fonts and the audio all come from what the app already
ships, so this runs with no network once a page font has been seen once.

### Why the files are so small

The frames are still, so x264 spends almost nothing on them: Ar-Rahman 1-16 is
**86 seconds in 2.0 MB**, and most of that is the audio. Every output is H.264
High / yuv420p / 25fps with AAC at 44.1kHz, which is inside Instagram's limits
with room to spare.

### Type size is measured, not chosen

Two passes. The first asks each card how large its ayah can be and still fit
the safe area; the second renders every card at the smallest of those sizes.
Per-card sizing would let the type jump between ayat, which reads as a
slideshow rather than a mushaf.

The safe area keeps the ayah clear of the controls the platform lays over the
frame: 17% off the top and 20% off the bottom for `reel`.

### What it refuses to do

- **Render an ayah whose page font is missing a glyph.** These glyphs sit in
  Arabic Presentation Forms, which ordinary Arabic faces also cover, so the
  failure is not tofu: it is fluent-looking Arabic that is not the ayah.
- **Ship a cropped card.** Chrome crops at the window edge without
  complaining, so a card that still overflows at the floor size stops the run.
- **Invent audio.** A reciter with no recording for part of the range is an
  abort, naming the ayat.

### A note on this filesystem

The project sits on a OneDrive mount, and streaming an mp4 onto it fails
partway through the mux with `Operation timed out`. So ffmpeg writes to local
scratch and the finished file is moved into place. Only the frame HTML is
written under the project, because the local server has to serve it.
