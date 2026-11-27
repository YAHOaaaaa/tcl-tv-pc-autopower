"""Background updater (every 5 minutes) and the HTTP server for the Kindle and the setup page."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import json
import logging
import os
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import books
from . import dashboard
from . import events as ev
from . import remote
from .render import Fonts, Status, render

log = logging.getLogger("kindlecal")
INTERVAL = 300  # seconds between fetches, aligned to :00, :05, :10 ... (JST is a whole hour offset)
RETRY = 60  # seconds before retrying after a failed fetch


def lan_addresses() -> list[str]:
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))  # no packet is sent; picks the default-route address
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except OSError:
        pass
    seen, out = set(), []
    for ip in ips:
        if ip not in seen and not ip.startswith(("127.", "169.254.")):
            seen.add(ip)
            out.append(ip)
    return out


def mask_url(url: str) -> str:
    """Show enough of a secret URL to recognise it, but not enough to use it."""
    p = urllib.parse.urlsplit(url)
    parts = p.path.split("/")
    if any(s.startswith("private-") for s in parts):  # Google: .../ical/<calendar id>/private-<key>/basic.ics
        parts = ["private-…" + s[-4:] if s.startswith("private-") else s for s in parts]
        return f"{p.scheme}://{p.netloc}{'/'.join(parts)}"
    tail = p.path[-14:] if len(p.path) > 14 else ""
    return f"{p.scheme}://{p.netloc}/…{tail}"


class App:
    def __init__(self, data_dir: str, port: int):
        self.data_dir = data_dir
        self.port = port
        self.config_path = os.path.join(data_dir, "config.json")
        self.cache_dir = os.path.join(data_dir, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.config = self._load_config()
        self.fonts = Fonts(self.config.get("font_bold"), self.config.get("font_regular"))
        # url -> (sha256 of the feed, parsed calendar, fetch time)
        self.feeds: dict[str, tuple[str, object, dt.datetime]] = {}
        self.error: str | None = None
        self.png = b""
        self.version = "0"
        self.content_hash = ""
        self.last_attempt: dt.datetime | None = None
        self.remote = remote.Remote(data_dir)
        self.shelf = books.Shelf(self.config)
        self._dash = None
        self._load_cache()

    # --- config -------------------------------------------------------------
    def _load_config(self) -> dict:
        try:
            with open(self.config_path, encoding="utf-8") as f:
                cfg = json.load(f)
            return cfg if isinstance(cfg, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.exception("config.json を読めません")
            return {}

    @property
    def urls(self) -> list[str]:
        return [u for u in self.config.get("urls", []) if isinstance(u, str) and u]

    def set_urls(self, urls: list[str]) -> None:
        with self.lock:
            self.config["urls"] = urls
            tmp = self.config_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.config_path)
            self.feeds = {u: v for u, v in self.feeds.items() if u in urls}
            self.error = None
        for name in os.listdir(self.cache_dir):
            if name not in {self._cache_name(u) for u in urls}:
                try:
                    os.remove(os.path.join(self.cache_dir, name))
                except OSError:
                    pass
        self.wake.set()

    # --- feed cache (lets the image show the last data after a restart while offline) ---
    @staticmethod
    def _cache_name(url: str) -> str:
        return hashlib.sha256(url.encode()).hexdigest()[:16] + ".ics"

    def _load_cache(self) -> None:
        for url in self.urls:
            path = os.path.join(self.cache_dir, self._cache_name(url))
            try:
                with open(path, "rb") as f:
                    data = f.read()
                when = dt.datetime.fromtimestamp(os.path.getmtime(path), ev.JST)
                self.feeds[url] = (hashlib.sha256(data).hexdigest(), ev.parse(data), when)
            except FileNotFoundError:
                pass
            except Exception:
                log.exception("キャッシュを読めません")

    # --- update loop ----------------------------------------------------------
    def _fetch_all(self, now: dt.datetime) -> None:
        errors = []
        urls = self.urls
        for i, url in enumerate(urls, 1):
            try:
                data = ev.fetch(url)
                digest = hashlib.sha256(data).hexdigest()
                old = self.feeds.get(url)
                cal = old[1] if old and old[0] == digest else ev.parse(data)
                with self.lock:
                    if url in self.urls:
                        self.feeds[url] = (digest, cal, now)
                if not old or old[0] != digest:
                    path = os.path.join(self.cache_dir, self._cache_name(url))
                    with open(path + ".tmp", "wb") as f:
                        f.write(data)
                    os.replace(path + ".tmp", path)
            except Exception as e:  # keep showing the previous data for this feed
                msg = str(e).replace(url, "<URL>") or type(e).__name__
                prefix = f"URL {i}: " if len(urls) > 1 else ""
                errors.append(f"{prefix}{type(e).__name__}: {msg}")
                log.warning("取得失敗 %s%s: %s", prefix, type(e).__name__, msg)
        self.error = " / ".join(errors) or None

    def update(self, now: dt.datetime | None = None) -> None:
        now = now or dt.datetime.now(ev.JST)
        self.last_attempt = now
        if self.urls:
            self._fetch_all(now)
        self.render(now)

    def current_events(self, now: dt.datetime):
        """(events of this month and the next two days or None, configured, data time, error)."""
        with self.lock:
            urls = self.urls
            feeds = [self.feeds[u] for u in urls if u in self.feeds]
            error = self.error
        events = None
        if feeds:
            today = now.date()
            first = today.replace(day=1)
            end = max((first + dt.timedelta(days=32)).replace(day=1), today + dt.timedelta(days=2))
            events = ev.expand([f[1] for f in feeds], first, end)
        data_time = min(f[2] for f in feeds) if feeds else None
        return events, bool(urls), data_time, error

    def dash(self) -> tuple[str, str, bytes]:
        """Dashboard (version, content hash, PNG), redrawn once a minute or when the data changes."""
        now = dt.datetime.now(ev.JST)
        batt = str(self.remote.agent.get("batt") or "") or None
        key = (now.strftime("%Y%m%d%H%M"), self.version, batt)
        with self.lock:
            cached = self._dash
        if cached and cached[0] == key:
            return cached[1:]
        events, configured, data_time, error = self.current_events(now)
        png, content_hash = dashboard.render_dashboard(now, events, configured, data_time, error, batt, self.fonts)
        version = f"{key[0]}{abs(hash(key)) % 10000:04d}"
        with self.lock:
            self._dash = (key, version, content_hash, png)
        return version, content_hash, png

    def render(self, now: dt.datetime) -> None:
        events, configured, data_time, error = self.current_events(now)
        status = Status(configured=configured, data_time=data_time, error=error,
                        setup_url=f"http://localhost:{self.port}/setup")
        img, content_hash = render(now, events, status, self.fonts)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        png = buf.getvalue()
        with self.lock:
            self.png = png
            self.version = str(int(time.time() * 1000))
            self.content_hash = content_hash
        try:
            with open(os.path.join(self.data_dir, "calendar.png"), "wb") as f:
                f.write(png)
        except OSError:
            pass

    def run_updater(self) -> None:
        next_due = 0.0
        while True:
            if self.wake.is_set() or time.time() >= next_due:
                self.wake.clear()
                try:
                    self.update()
                except Exception:
                    log.exception("更新に失敗しました")
                    self.error = self.error or "内部エラー（ログを確認してください）"
                t = time.time()
                next_due = (t // INTERVAL + 1) * INTERVAL + 1
                if self.error and self.urls:
                    next_due = min(next_due, t + RETRY)
            # Short waits so a PC sleep/resume doesn't leave us waiting on a stale timer.
            self.wake.wait(min(30.0, max(0.5, next_due - time.time())))

    # --- status for the setup page ---------------------------------------------
    def snapshot(self) -> dict:
        with self.lock:
            feeds = [(u, self.feeds.get(u)) for u in self.urls]
            return {
                "feeds": feeds,
                "error": self.error,
                "last_attempt": self.last_attempt,
                "version": self.version,
            }


# --- HTML ----------------------------------------------------------------------------

KINDLE_PAGE = """<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>カレンダー</title>
<noscript><meta http-equiv="refresh" content="300"></noscript>
<style>
html, body { margin: 0; padding: 0; background: #fff; overflow: hidden; }
#cal { display: block; margin: 0 auto; width: 100%%; }
#flash { position: absolute; left: 0; top: 0; width: 100%%; height: 100%%; background: #000; display: none; }
</style>
</head><body>
<img id="cal" src="/calendar.png?v=%(version)s" alt="">
<div id="flash"></div>
<script>
(function () {
  var W = 758, H = 1024, FLASH = %(flash)s;
  var ver = "%(version)s", hash = "%(hash)s";
  var img = document.getElementById("cal"), flash = document.getElementById("flash");
  function fit() {
    var w = window.innerWidth || document.documentElement.clientWidth;
    var h = window.innerHeight || document.documentElement.clientHeight;
    if (!w || !h) { return; }
    var s = Math.min(w / W, h / H);
    img.style.width = Math.floor(W * s) + "px";
    img.style.height = Math.floor(H * s) + "px";
  }
  function show(src, full) {
    if (full && FLASH) {
      // Black then the new image: a full e-ink refresh that clears ghosting.
      flash.style.display = "block";
      setTimeout(function () { img.src = src; flash.style.display = "none"; }, 600);
    } else {
      img.src = src;
    }
  }
  function load(v, h) {
    var next = new Image();
    next.onload = function () {
      var full = (h != hash);
      ver = v; hash = h;
      show(next.src, full);
    };
    next.src = "/calendar.png?v=" + v;
  }
  function check() {
    var x = new XMLHttpRequest();
    x.onreadystatechange = function () {
      if (x.readyState != 4 || x.status != 200) { return; }
      var p = x.responseText.split(" ");
      if (p.length >= 2 && p[0] != ver) { load(p[0], p[1]); }
    };
    try {
      x.open("GET", "/version?t=" + new Date().getTime(), true);
      x.send(null);
    } catch (e) {}
  }
  fit();
  window.onresize = fit;
  setInterval(check, 60000);
})();
</script>
</body></html>
"""

SETUP_PAGE = """<!DOCTYPE html>
<html lang="ja"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kindle カレンダー 設定</title>
%(reload)s
<style>
body { font-family: "BIZ UDPGothic", "Yu Gothic UI", "Meiryo", sans-serif; max-width: 860px;
       margin: 24px auto; padding: 0 16px; color: #111; background: #fafafa; line-height: 1.6; }
h1 { font-size: 1.5em; margin-bottom: 4px; }
section { background: #fff; border: 1px solid #ddd; border-radius: 8px; padding: 16px 20px; margin: 16px 0; }
h2 { font-size: 1.1em; margin: 0 0 8px; }
textarea { width: 100%%; box-sizing: border-box; font-family: Consolas, monospace; font-size: 14px; padding: 8px; }
button { font-size: 1em; padding: 6px 18px; margin-top: 8px; cursor: pointer; }
.addr { font-size: 1.6em; font-weight: bold; font-family: Consolas, monospace; }
.ok { color: #0a6b2d; } .err { color: #b00020; } .note { color: #555; font-size: .92em; }
code { background: #eee; padding: 1px 4px; border-radius: 3px; }
img { border: 1px solid #999; max-width: 100%%; width: 379px; }
ol { padding-left: 1.4em; }
.msg { background: #e8f5e9; border: 1px solid #a5d6a7; padding: 8px 12px; border-radius: 6px; }
</style>
</head><body>
<h1>Kindle カレンダー 設定</h1>
<p class="note">このページはこの PC からだけ開けます（Kindle や他の端末からは開けません）。</p>
%(message)s
<section>
<h2>Kindle で開くアドレス</h2>
%(addresses)s
<p class="note">Kindle の「体験版ウェブブラウザ」で開いてください。PC の IP アドレスが変わるとアドレスも変わるので、ルーターで PC の IP を固定（DHCP 予約）しておくと安心です。</p>
</section>
<section>
<h2>Google カレンダーの非公開 iCal URL</h2>
<p>現在：%(saved)s</p>
<form method="post" action="/setup">
<textarea name="urls" rows="4" placeholder="https://calendar.google.com/calendar/ical/xxxxx%%40gmail.com/private-xxxxxxxx/basic.ics" autocomplete="off" spellcheck="false"></textarea>
<div class="note">複数のカレンダーを表示するときは 1 行に 1 つずつ入力します。保存すると今の設定は置き換わります。</div>
<button type="submit">保存して更新</button>
</form>
<details><summary>URL の調べ方</summary>
<ol>
<li>PC のブラウザで Google カレンダーを開き、右上の歯車 →「設定」</li>
<li>左の「マイカレンダーの設定」で表示したいカレンダーを選ぶ</li>
<li>「カレンダーの統合」の <b>「iCal 形式の非公開アドレス」</b> をコピーして上に貼り付け</li>
</ol>
<p class="note">非公開アドレスを知っている人は誰でも予定を見られます。他人に教えないでください。漏れたときは同じ画面の「リセット」で無効にできます。</p>
</details>
</section>
<section>
<h2>状態</h2>
%(status)s
<form method="post" action="/refresh"><button type="submit">今すぐ更新</button></form>
</section>
<section>
<h2>現在の画像（758×1024）</h2>
<img src="/calendar.png?v=%(version)s" alt="カレンダー画像">
</section>
</body></html>
"""


def _fmt_time(t: dt.datetime | None) -> str:
    return t.strftime("%Y/%m/%d %H:%M:%S") if t else "—"


class Handler(BaseHTTPRequestHandler):
    server_version = "kindle-calendar/1.0"
    app: App  # set on the subclass created in serve()

    # BaseHTTPRequestHandler writes to stderr, which is None under pythonw.exe.
    def log_message(self, fmt, *args):
        log.debug("%s %s", self.client_address[0], fmt % args)

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _is_local(self) -> bool:
        ip = self.client_address[0]
        if not (ip.startswith("127.") or ip in ("::1", "::ffff:127.0.0.1")):
            return False
        # The Host check also blocks DNS-rebinding pages in the PC's own browser.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("localhost", "127.0.0.1", "::1")

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return True
        host = (urllib.parse.urlsplit(origin).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        app = self.app
        if remote.handle(self, "GET", path, query) or books.handle(self, "GET", path):
            return
        if path == "/":
            params = urllib.parse.parse_qs(query)
            flash = "false" if params.get("flash", ["1"])[0] in ("0", "false", "no") else "true"
            with app.lock:
                body = KINDLE_PAGE % {"version": app.version, "hash": app.content_hash, "flash": flash}
            self._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/calendar.png":
            with app.lock:
                png, version = app.png, app.version
            # A versioned URL never changes, so the Kindle may cache it.
            versioned = urllib.parse.parse_qs(query).get("v", [""])[0] == version
            self._send(200, png, "image/png", "max-age=86400" if versioned else "no-store")
        elif path == "/version":
            with app.lock:
                body = f"{app.version} {app.content_hash}"
            self._send(200, body.encode(), "text/plain; charset=utf-8")
        elif path in ("/dash", "/dash/"):
            version, content_hash, _ = app.dash()
            self._send(200, dashboard.page_html(version, content_hash).encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/dash.png":
            version, _, png = app.dash()
            versioned = urllib.parse.parse_qs(query).get("v", [""])[0] == version
            self._send(200, png, "image/png", "max-age=86400" if versioned else "no-store")
        elif path == "/dash/library":
            seen = app.remote.agent.get("seen") or 0
            if time.time() - seen < 90:
                app.remote.enqueue(f"home {dashboard.LIBRARY_MINUTES}")
                body = (f"<p>Kindle のホーム画面を開いています…</p><p>これから {dashboard.LIBRARY_MINUTES} 分間は、"
                        "ホームボタンで Kindle のホーム画面（設定など）が開きます。その後はまたダッシュボードに戻ります。</p>")
            else:
                body = "<p>Kindle リモートが PC につながっていないため、Kindle のホーム画面を開けません。</p>"
            self._send(200, (dashboard.LIBRARY_PAGE % {"body": body}).encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/dash/version":
            version, content_hash, _ = app.dash()
            self._send(200, f"{version} {content_hash}".encode(), "text/plain; charset=utf-8")
        elif path == "/setup":
            if not self._is_local():
                self._send(403, "この PC からだけ開けます。".encode(), "text/plain; charset=utf-8")
                return
            self._send(200, self._setup_page(query).encode("utf-8"), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        path, _, query = self.path.partition("?")
        if remote.handle(self, "POST", path, query):
            return
        if path not in ("/setup", "/refresh"):
            self._send(404, b"not found", "text/plain")
            return
        if not self._is_local() or not self._same_origin():
            self._send(403, "この PC からだけ操作できます。".encode(), "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            self._send(413, b"too large", "text/plain")
            return
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        if path == "/refresh":
            self.app.wake.set()
            msg = "refresh"
        else:
            urls, bad = [], []
            for line in form.get("urls", [""])[0].splitlines():
                url = ev.normalize_url(line)
                if not url:
                    continue
                if urllib.parse.urlsplit(url).scheme in ("http", "https") and " " not in url:
                    if url not in urls:
                        urls.append(url)
                else:
                    bad.append(line)
            if bad or not urls:
                msg = "bad"
            else:
                self.app.set_urls(urls)
                msg = "saved"
        self._send(303, b"", "text/plain", extra={"Location": f"/setup?msg={msg}"})

    def _setup_page(self, query: str) -> str:
        app = self.app
        snap = app.snapshot()
        msg = urllib.parse.parse_qs(query).get("msg", [""])[0]
        message = {
            "saved": '<p class="msg">保存しました。取得が終わるとこのページが自動で再読み込みされます。</p>',
            "refresh": '<p class="msg">更新を開始しました。数秒後にこのページが自動で再読み込みされます。</p>',
            "bad": '<p class="msg err">http:// か https://（または webcal://）で始まる URL を入力してください。</p>',
        }.get(msg, "")
        ips = lan_addresses()
        if ips:
            addresses = "".join(f'<div class="addr">http://{ip}:{app.port}/</div>' for ip in ips[:1])
            if len(ips) > 1:
                others = "、".join(f"<code>http://{html.escape(ip)}:{app.port}/</code>" for ip in ips[1:])
                addresses += f'<p class="note">上で開けないときは：{others}</p>'
        else:
            addresses = '<p class="err">この PC の IP アドレスが見つかりません。ネットワークを確認してください。</p>'
        feeds = snap["feeds"]
        if feeds:
            saved = "<br>".join(f"<code>{html.escape(mask_url(u))}</code>" for u, _ in feeds)
        else:
            saved = '<span class="err">未設定</span>'
        rows = [f"<li>最終チェック：{_fmt_time(snap['last_attempt'])}</li>"]
        for i, (u, feed) in enumerate(feeds, 1):
            name = f"URL {i}" if len(feeds) > 1 else "予定データ"
            rows.append(f"<li>{name}：{'取得 ' + _fmt_time(feed[2]) if feed else '未取得'}</li>")
        if snap["error"]:
            rows.append(f'<li class="err">エラー：{html.escape(snap["error"])}</li>')
        elif feeds and all(f for _, f in feeds):
            rows.append('<li class="ok">正常に取得できています（5 分ごとに更新）</li>')
        status = "<ul>" + "".join(rows) + "</ul>"
        reload = '<meta http-equiv="refresh" content="4;url=/setup">' if msg in ("saved", "refresh") else ""
        return SETUP_PAGE % {
            "reload": reload,
            "message": message,
            "addresses": addresses,
            "saved": saved,
            "status": status,
            "version": html.escape(snap["version"]),
        }


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind the same port; refuse that instead.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(app: App, host: str = "0.0.0.0") -> None:
    handler = type("BoundHandler", (Handler,), {"app": app})
    httpd = Server((host, app.port), handler)
    threading.Thread(target=app.run_updater, name="updater", daemon=True).start()
    threading.Thread(target=app.shelf.run, name="shelf", daemon=True).start()
    log.info("listening on %s:%d (Kindle: %s)", host, app.port,
             ", ".join(f"http://{ip}:{app.port}/" for ip in lan_addresses()) or "?")
    httpd.serve_forever()
