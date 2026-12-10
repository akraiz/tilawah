"""Serverless twin of serve.py's /tafsir route.

The commentary is fetched from quran-tafsir.net and cached, exactly as the
local server does. Pre-generating all 6236 instead would mean 6,236 scrapes of
someone else's site for pages most readers will never open, so this fetches on
demand and lets the CDN hold the result.
"""
import html as _html, json, re, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler

URL = "https://quran-tafsir.net/qotb/sura{s}-aya{a}.html"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"


def extract_nass(page):
    """Pull the commentary out of the page.

    The body sits in a div of class "nass"; everything else is navigation and
    the surrounding ayat. Matched by walking div depth rather than by a regex,
    because the block contains nested divs.
    """
    i = page.find('class="nass"')
    if i < 0:
        return ""
    start = page.rfind("<div", 0, i)
    depth, j = 0, start
    while j < len(page):
        m = re.compile(r"<(/?)div\b").search(page, j)
        if not m:
            break
        depth += 1 if not m.group(1) else -1
        close = page.find(">", m.end())
        j = (close + 1) if close >= 0 else m.end()
        if depth == 0:
            break
    block = page[start:j]
    block = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", block, flags=re.S)
    block = re.sub(r"<br\s*/?>", "\n", block)
    block = re.sub(r"</(p|div)>", "\n\n", block)
    txt = _html.unescape(re.sub(r"<[^>]+>", "", block))
    txt = re.sub(r"[ \t]+", " ", txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # The rewrite hands this over as ?s=&a=, but the same function is
        # useful at /api/tafsir/2/255 directly, so accept both rather than
        # depend on one routing rule staying as it is.
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if "s" in q and "a" in q:
                s, a = int(q["s"][0]), int(q["a"][0])
            else:
                parts = [x for x in u.path.split("/") if x]
                s, a = int(parts[-2]), int(parts[-1])
        except (ValueError, IndexError, KeyError):
            return self.fail(400, "expected /tafsir/<surah>/<ayah>")
        if not (1 <= s <= 114 and 1 <= a <= 286):
            return self.fail(404, "no such ayah")
        try:
            req = urllib.request.Request(URL.format(s=s, a=a), headers={
                "User-Agent": UA, "Referer": "https://quran-tafsir.net/"})
            with urllib.request.urlopen(req, timeout=20) as r:
                body = extract_nass(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                return self.fail(502, f"tafsir fetch failed: {e}")
            body = ""                       # Qutb comments on passages, not
        except Exception as e:              # on every ayah: absent is a real
            return self.fail(502, f"tafsir fetch failed: {e}")   # answer
        out = json.dumps({"s": s, "a": a, "text": body},
                         ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # Commentary does not change. Let the edge keep it so a second reader
        # of the same ayah never reaches the origin.
        self.send_header("Cache-Control", "public, max-age=86400, "
                                          "s-maxage=31536000, immutable")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def fail(self, code, msg):
        out = json.dumps({"error": msg}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
