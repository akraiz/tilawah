# Deploying

The app is static plus one function. The audio is not: 72,633 files and 23 GB,
which no repository or static host will carry. It is split by where it came
from.

| | where it is served from | size |
|---|---|---|
| nine reciters | `verse.mp3quran.net`, the source they were downloaded from | nothing to host |
| باسل مؤنس · سلمان المطيري · أحمد عامر | our own bucket, cut in this project | 15,405 files · 4.1 GB |
| page fonts | `quran.com`, which serves them with `access-control-allow-origin: *` | nothing to host |
| tafsir | `api/tafsir.py`, fetched on demand and cached at the edge | nothing to host |

Served from this machine, all of it still comes off local disk: the app checks
`location.hostname` and only reaches out once it is deployed. So development
needs no network and no bucket.

## 1. The media bucket

R2 is the cheap answer at this size: about $0.06 a month for 4.1 GB, and it
charges nothing for traffic, which plain S3 does at roughly $0.09/GB. One
listener going through a full mushaf pulls about 3 GB.

In the Cloudflare dashboard: **R2 → Create bucket**, name it `tilawah-media`,
then **Manage API tokens → Create token** with Object Read & Write.

```bash
export R2_ACCOUNT_ID=...
export R2_ACCESS_KEY_ID=...
export R2_SECRET_ACCESS_KEY=...
export R2_BUCKET=tilawah-media
uv run --with boto3 python3 tools/upload_media.py
```

Re-running is safe; it skips what is already there, so an interrupted upload
resumes.

Then **Settings → Public access → Connect a domain** and attach
`media.tilawah.space`. That hostname is what `app/data/audio.json` already
points at; if you use a different one, change `MEDIA_OURS` in
`app/build_data.py` and re-run `tools/rescan_audio.py`.

## 2. GitHub

```bash
git commit -m "Tilawah"
gh repo create tilawah --private --source=. --push
```

## 3. Vercel

```bash
vercel link
vercel --prod
```

`vercel.json` serves `/` from `app/index.html` and maps `/tafsir/:s/:a` to the
function.

## 4. tilawah.space

In Vercel: **Project → Settings → Domains → Add `tilawah.space`**. It will show
the records to create. At GoDaddy, under **DNS → Manage Zones**:

```
A      @      76.76.21.21
CNAME  www    cname.vercel-dns.com
```

For the bucket, Cloudflare will ask for its own CNAME on `media`. Propagation
is usually minutes, occasionally an hour.

## What breaks if a source goes away

`verse.mp3quran.net` and `quran.com` are third parties. If either stops serving,
nine reciters or the mushaf glyphs go with it. The files are all still on the
machine this was built on, and `tools/upload_media.py` will push any of them to
the bucket by adding the folder to `OURS`.
