# Deploying

Live:

| | |
|---|---|
| the app | <https://tilawah.space> |
| the audio we host | <https://media.tilawah.space> |
| the source | <https://github.com/akraiz/tilawah> |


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
then **Manage API tokens → Create token**, an **Account** token with Object
Read & Write. Account rather than User: it belongs to the account instead of
to one login, so it survives a change of who administers it.

The token screen shows the S3 credentials. If it only gives you the `cfat_`
value, the other two are derivable: the Access Key ID is the token's own id,
and the Secret Access Key is the SHA-256 of the token value.

```bash
curl -s https://api.cloudflare.com/client/v4/accounts/$R2_ACCOUNT_ID/tokens/verify \
  -H "Authorization: Bearer $CF_TOKEN"        # .result.id is the Access Key ID
printf '%s' "$CF_TOKEN" | shasum -a 256       # the Secret Access Key
```

```bash
export R2_ACCOUNT_ID=...
export R2_ACCESS_KEY_ID=...
export R2_SECRET_ACCESS_KEY=...
export R2_BUCKET=tilawah-media
uv run --with boto3 python3 tools/upload_media.py
```

Re-running is safe; it skips what is already there, so an interrupted upload
resumes.

The whole-surah recordings the cuts were made from go up separately:

```bash
uv run --with boto3 python3 tools/upload_media.py --masters
```

They sit under a `masters/` prefix and nothing requests them. They are there
because they are the only copy of the source: the per-ayah cuts can always be
made again from a master, and a master cannot be reconstructed from the cuts.

Then **Settings → Custom Domains → Connect Domain** and attach
`media.tilawah.space`. That hostname is what `app/data/audio.json` already
points at; if you use a different one, change `MEDIA_OURS` in
`app/build_data.py` and re-run `tools/rescan_audio.py`.

Until a domain is attached the bucket is private, so the audio 404s even
though every object is in place. This step is what publishes it.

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

DNS has to be Cloudflare's, not GoDaddy's. An R2 custom domain can only be
attached to a zone Cloudflare hosts, so `media.tilawah.space` is impossible
while the nameservers stay at the registrar. GoDaddy keeps the registration
and delegates.

1. Cloudflare → **Add a domain** → `tilawah.space` → Free plan. It returns two
   nameservers.
2. GoDaddy → the domain → **DNS → Nameservers → I'll use my own**, paste both.
   Under an hour as a rule; Cloudflare mails you when the zone is active.
3. Vercel → **Project → Settings → Domains → Add `tilawah.space`**.
4. In the Cloudflare zone:

```
CNAME  @      5d04b01305c501df.vercel-dns-017.com   DNS only
CNAME  www    cname.vercel-dns.com                  DNS only
```

A CNAME at the apex is not legal DNS, but Cloudflare flattens it to the
addresses behind it, so it works here and is what Vercel now asks for. The
older `A @ 76.76.21.21` is still served as a fallback; ask Vercel rather than
assuming either, with `vercel domains verify tilawah.space`, since the target
is per-project.

Vercel can also write these itself: `vercel domains verify tilawah.space`
prints a Domain Connect link that opens Cloudflare with the change staged for
approval.

DNS only, the grey cloud, on both. Vercel terminates its own TLS; proxying
Cloudflare in front of it serves a certificate for the wrong origin unless the
SSL mode is also set to Full (strict), which is complication for no gain here.

The `media` record is the exception: Cloudflare writes it itself when the
bucket's custom domain is connected, and it is proxied by design.

## What breaks if a source goes away

`verse.mp3quran.net` and `quran.com` are third parties. If either stops serving,
nine reciters or the mushaf glyphs go with it. The files are all still on the
machine this was built on, and `tools/upload_media.py` will push any of them to
the bucket by adding the folder to `OURS`.
