#!/usr/bin/env python3
"""Local server for the Tilawat app. Python 3 stdlib only, no dependencies.

    python3 app/serve.py            # then open http://127.0.0.1:8777

Rooted at the Tilawat folder so the audio paths in data/audio.json resolve as
they are, with one extra route: /font/<page>.woff2 fetches that mushaf page's
glyph font from quran.com and caches it in app/fonts/. The font is per page and
about 200KB, so it is fetched when first needed rather than all 604 up front.
"""
import html as _html
import http.server, json, pathlib, re, socketserver, sys
import urllib.error, urllib.request


def extract_nass(page):
    """Pull the commentary out of a quran-tafsir.net page.

    The body sits in a div of class "nass"; everything else on the page is
    navigation and the surrounding ayat. Matched by walking div depth rather
    than by a regex, because the block contains nested divs."""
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

HERE = pathlib.Path(__file__).resolve().parent
TILAWAT = HERE.parent
FONTS = HERE / "fonts"
FONT_URL = "https://quran.com/fonts/quran/hafs/v2/woff2/p{page}.woff2"
TAFSIR_URL = "https://quran-tafsir.net/qotb/sura{s}-aya{a}.html"
TAFSIR = HERE / "tafsir"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8777


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(TILAWAT), **kw)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/app/index.html")
            self.end_headers()
            return
        if self.path.startswith("/font/"):
            return self.font()
        if self.path.startswith("/tafsir/"):
            return self.tafsir()
        return super().do_GET()

    def font(self):
        name = self.path.rsplit("/", 1)[-1].split("?")[0]
        if not name.startswith("p") or not name.endswith(".woff2") \
                or not name[1:-6].isdigit():
            self.send_error(400, "expected /font/p<page>.woff2")
            return
        page = int(name[1:-6])
        if not 1 <= page <= 604:
            self.send_error(404, "no such mushaf page")
            return
        FONTS.mkdir(exist_ok=True)
        f = FONTS / name
        if not f.exists():
            try:
                req = urllib.request.Request(FONT_URL.format(page=page), headers={
                    "User-Agent": UA, "Referer": "https://quran.com/"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    f.write_bytes(r.read())
                sys.stderr.write(f"  cached page font p{page} "
                                 f"({f.stat().st_size // 1024}KB)\n")
            except Exception as e:
                # Do not fall back to another face: a wrong font is a wrong rasm.
                self.send_error(502, f"could not fetch page font p{page}: {e}")
                return
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "font/woff2")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=31536000")
        self.end_headers()
        self.wfile.write(body)

    def tafsir(self):
        """في ظلال القرآن for one ayah, fetched once and then served from disk.

        Sayyid Qutb comments on passages rather than on every ayah, so a page
        can be long, short, or absent. Absent is answered as empty text rather
        than as an error, because an ayah with no commentary is normal here."""
        parts = self.path.split("?")[0].strip("/").split("/")
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            self.send_error(400, "expected /tafsir/<surah>/<ayah>")
            return
        s, a = int(parts[1]), int(parts[2])
        if not (1 <= s <= 114 and 1 <= a <= 286):
            self.send_error(404, "no such ayah")
            return
        TAFSIR.mkdir(exist_ok=True)
        f = TAFSIR / f"{s:03d}{a:03d}.json"
        if not f.exists():
            try:
                req = urllib.request.Request(TAFSIR_URL.format(s=s, a=a), headers={
                    "User-Agent": UA, "Referer": "https://quran-tafsir.net/"})
                with urllib.request.urlopen(req, timeout=40) as r:
                    html = r.read().decode("utf-8", "replace")
                body = extract_nass(html)
                f.write_text(json.dumps({"s": s, "a": a, "text": body},
                                        ensure_ascii=False), encoding="utf-8")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    f.write_text(json.dumps({"s": s, "a": a, "text": ""},
                                            ensure_ascii=False), encoding="utf-8")
                else:
                    self.send_error(502, f"tafsir fetch failed: {e}")
                    return
            except Exception as e:
                self.send_error(502, f"tafsir fetch failed: {e}")
                return
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if self.path.endswith(".mp3"):
            self.send_header("Accept-Ranges", "bytes")
        # The app's own files must never be served stale. Adding two icons to
        # data/icons.json once left a browser rendering empty buttons because
        # it had heuristically cached the older copy. Fonts and audio keep
        # their long cache: those are content-addressed by name.
        if self.path.split("?")[0].endswith((".html", ".css", ".js", ".json")):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "/font/" in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    for need in ("data/quran.json", "data/audio.json"):
        if not (HERE / need).exists():
            sys.exit(f"missing app/{need} - run: python3 app/build_data.py")
    cached = len(list(FONTS.glob("p*.woff2"))) if FONTS.is_dir() else 0
    print(f"Tilawat app  http://127.0.0.1:{PORT}")
    print(f"  serving    {TILAWAT}")
    print(f"  page fonts {cached} cached in app/fonts (fetched on demand)")
    print("  Ctrl+C to stop")
    with Server(("127.0.0.1", PORT), Handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
