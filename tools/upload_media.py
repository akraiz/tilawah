#!/usr/bin/env python3
"""Put the three self-cut reciters into the media bucket.

Nine of the twelve sets stream from verse.mp3quran.net, where they came from,
and are not touched here.
Only Basil Mounis, Salman Al-Mutairi and Ahmed Amer were cut in this project,
so only those have to be hosted: 15,405 files, about 4.1 GB.

R2 speaks the S3 API. Set these and run it:

    export R2_ACCOUNT_ID=...      # from the Cloudflare dashboard
    export R2_ACCESS_KEY_ID=...   # R2 -> Manage API tokens
    export R2_SECRET_ACCESS_KEY=...
    export R2_BUCKET=tilawah-media
    uv run --with boto3 python3 tools/upload_media.py

Safe to re-run: it skips anything already up at the same size, so an
interrupted upload resumes rather than starting over.
"""
import os, pathlib, sys, concurrent.futures as cf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OURS = ["Basil_Mounis", "Salman_Al-Mutairi", "Ahmed_Amer"]

need = ["R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"]
missing = [k for k in need if not os.environ.get(k)]
if missing:
    sys.exit("set these first: " + ", ".join(missing) + "\n" + __doc__)

import boto3
from botocore.config import Config

s3 = boto3.client(
    "s3",
    endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
    aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    config=Config(retries={"max_attempts": 5, "mode": "standard"}),
    region_name="auto")
BUCKET = os.environ["R2_BUCKET"]

files = []
for d in OURS:
    for f in sorted((ROOT/d).rglob("*.mp3")):
        if f.parent.name == "Surahs":
            continue                      # whole-surah masters stay local
        files.append(f)
print(f"{len(files)} files, {sum(f.stat().st_size for f in files)/1e9:.2f} GB")

existing = {}
tok = None
while True:
    kw = {"Bucket": BUCKET, "MaxKeys": 1000}
    if tok: kw["ContinuationToken"] = tok
    r = s3.list_objects_v2(**kw)
    for o in r.get("Contents", []):
        existing[o["Key"]] = o["Size"]
    if not r.get("IsTruncated"):
        break
    tok = r.get("NextContinuationToken")
print(f"{len(existing)} already in the bucket")

def put(f):
    key = str(f.relative_to(ROOT))
    if existing.get(key) == f.stat().st_size:
        return 0
    s3.upload_file(str(f), BUCKET, key,
                   ExtraArgs={"ContentType": "audio/mpeg",
                              "CacheControl": "public, max-age=31536000, immutable"})
    return 1

sent = 0
with cf.ThreadPoolExecutor(16) as ex:
    for i, n in enumerate(ex.map(put, files), 1):
        sent += n
        if i % 500 == 0:
            print(f"  {i}/{len(files)}  uploaded {sent}", flush=True)
print(f"\nuploaded {sent}, skipped {len(files)-sent} already present")
