"""Bookshelf for the Kindle: turns books exported by kindle-ai-export (page screenshots) into
PDFs sized for a Kindle Paperwhite 1 screen, and lists the shelf for the Kindle agent to sync.

Source: <kindle-ai-export>/out/<ASIN>/{metadata.json, pages/*.png}, converted once the book is
listed in out/本の一覧.txt (written when the export has finished).
Shelf:  a plain folder (default: Documents/Kindle本棚). Converted books are saved as <ASIN>.pdf;
any other PDF/AZW3/MOBI/TXT put there by hand is synced as well.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time

from PIL import Image, ImageFilter

log = logging.getLogger("kindlecal")

PAGE_W, PAGE_H = 758, 1024  # Paperwhite 1 screen
EXTS = (".pdf", ".azw3", ".azw", ".mobi", ".prc", ".txt")
JPEG_QUALITY = 75


def _home() -> str:
    home = os.environ.get("USERPROFILE")
    if not home and os.environ.get("LOCALAPPDATA"):
        home = os.path.dirname(os.path.dirname(os.environ["LOCALAPPDATA"]))
    return home or os.path.expanduser("~")


def default_source() -> str:
    return os.path.join(_home(), "Documents", "kindle-ai-export", "out")


def default_shelf() -> str:
    return os.path.join(_home(), "Documents", "Kindle本棚")


# --- conversion ---------------------------------------------------------------------------

def _is_blank(img: Image.Image) -> bool:
    small = img.resize((64, 90))
    lo, hi = small.getextrema()
    return lo > 235 or hi - lo < 12


def _content_box(img: Image.Image) -> tuple[int, int, int, int]:
    """Box left after cutting plain margins (white page margins, the reader's gray background)."""
    k = 4
    small = img.resize((max(img.width // k, 1), max(img.height // k, 1)))
    w, h = small.size

    def plain(box) -> bool:
        lo, hi = small.crop(box).getextrema()
        return hi - lo < 18

    x0, x1, y0, y1 = 0, w, 0, h
    while x0 < x1 - 1 and plain((x0, 0, x0 + 1, h)):
        x0 += 1
    while x1 > x0 + 1 and plain((x1 - 1, 0, x1, h)):
        x1 -= 1
    while y0 < y1 - 1 and plain((x0, y0, x1, y0 + 1)):
        y0 += 1
    while y1 > y0 + 1 and plain((x0, y1 - 1, x1, y1)):
        y1 -= 1
    return x0 * k, y0 * k, min(x1 * k, img.width), min(y1 * k, img.height)


def _trim(img: Image.Image) -> Image.Image:
    """Cut plain margins from every edge, keeping a small border, so the text gets big."""
    x0, y0, x1, y1 = _content_box(img)
    if (x1 - x0) * (y1 - y0) < img.width * img.height * 0.25:  # tiny content: keep the page as it is
        return img
    pad = int(min(img.width, img.height) * 0.015)
    return img.crop((max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, img.width), min(y1 + pad, img.height)))


def _fit(img: Image.Image) -> Image.Image:
    img = _trim(img)
    s = min(PAGE_W / img.width, PAGE_H / img.height)
    img = img.resize((max(int(img.width * s), 1), max(int(img.height * s), 1)), Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    page = Image.new("L", (PAGE_W, PAGE_H), 255)
    page.paste(img, ((PAGE_W - img.width) // 2, (PAGE_H - img.height) // 2))
    return page.point(lambda v: round(v / 17) * 17)  # 16 gray levels


def _gutter(img: Image.Image) -> int:
    """Where to cut a wide shot in two: the plainest column near the middle (the gutter between
    two pages, or a gap between lines of vertical text), so no text column is cut."""
    k = 4
    small = img.resize((max(img.width // k, 1), max(img.height // k, 1)))
    w, h = small.size
    best, best_score = w // 2, None
    for x in range(int(w * 0.42), int(w * 0.58) + 1):
        lo, hi = small.crop((x, 0, x + 1, h)).getextrema()
        score = (hi - lo, abs(x - w // 2))
        if best_score is None or score < best_score:
            best, best_score = x, score
    return best * k


def split_pages(path: str, rtl: bool) -> list[Image.Image]:
    """One screenshot -> one or two book pages (a landscape shot is a two-page spread)."""
    with Image.open(path) as im:
        img = im.convert("L")
    w, h = img.size
    x0, y0, x1, y1 = _content_box(img)
    # A cover or a single page is shown alone in the middle of a wide shot: keep it whole.
    if w > h * 1.15 and (x1 - x0) > (y1 - y0) * 1.05:
        cut = _gutter(img)
        left, right = img.crop((0, 0, cut, h)), img.crop((cut, 0, w, h))
        halves = [right, left] if rtl else [left, right]
    else:
        halves = [img]
    return [p for p in halves if not _is_blank(p)]


CONVERTER_VERSION = 3  # bump when the output changes, so every book is converted again


def _signature(pages: list[str]) -> str:
    h = hashlib.sha1(f"v{CONVERTER_VERSION};".encode())
    for p in pages:
        st = os.stat(p)
        h.update(f"{os.path.basename(p)}:{st.st_size}:{int(st.st_mtime)};".encode())
    return h.hexdigest()[:16]


def finished_books(source: str) -> dict[str, str]:
    """ASIN -> title for books whose export has finished (listed in 本の一覧.txt)."""
    out: dict[str, str] = {}
    try:
        with open(os.path.join(source, "本の一覧.txt"), encoding="utf-8-sig") as f:
            for line in f:
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) >= 2 and re.fullmatch(r"[A-Z0-9]{10}", parts[0]):
                    out[parts[0]] = parts[1]
    except OSError:
        pass
    return out


def convert_book(book_dir: str, out_pdf: str) -> int:
    with open(os.path.join(book_dir, "metadata.json"), encoding="utf-8") as f:
        meta = json.load(f).get("meta") or {}
    rtl = meta.get("progressionDirection") == "rtl"
    shots = sorted(os.path.join(book_dir, "pages", n) for n in os.listdir(os.path.join(book_dir, "pages"))
                   if n.lower().endswith(".png"))
    pages: list[Image.Image] = []
    for shot in shots:
        pages += [_fit(p) for p in split_pages(shot, rtl)]
    if not pages:
        raise ValueError("no pages")
    tmp = out_pdf + ".tmp"
    pages[0].save(tmp, "PDF", save_all=True, append_images=pages[1:], resolution=212.0, quality=JPEG_QUALITY,
                  title=meta.get("title") or os.path.basename(book_dir),
                  author="、".join(meta.get("authorList") or []))
    os.replace(tmp, out_pdf)
    return len(pages)


def update_shelf(source: str, shelf: str) -> list[str]:
    """Convert finished, new or changed books. Returns the ASINs converted."""
    if not os.path.isdir(source):
        return []
    os.makedirs(shelf, exist_ok=True)
    state_dir = os.path.join(shelf, ".kindlecal")
    os.makedirs(state_dir, exist_ok=True)
    done = []
    for asin, title in finished_books(source).items():
        book_dir = os.path.join(source, asin)
        pages_dir = os.path.join(book_dir, "pages")
        if not os.path.isdir(pages_dir):
            continue
        shots = sorted(os.path.join(pages_dir, n) for n in os.listdir(pages_dir) if n.lower().endswith(".png"))
        if not shots:
            continue
        # A book taken again stays listed in 本の一覧.txt: wait until no page has been written for a while.
        if time.time() - max(os.path.getmtime(p) for p in shots) < 120:
            continue
        sig = _signature(shots)
        state = os.path.join(state_dir, f"{asin}.json")
        out_pdf = os.path.join(shelf, f"{asin}.pdf")
        try:
            with open(state, encoding="utf-8") as f:
                if json.load(f).get("signature") == sig and os.path.exists(out_pdf):
                    continue
        except (OSError, ValueError):
            pass
        try:
            n = convert_book(book_dir, out_pdf)
        except Exception:
            log.exception("本の変換に失敗: %s", asin)
            continue
        with open(state, "w", encoding="utf-8") as f:
            json.dump({"signature": sig, "title": title, "pages": n}, f, ensure_ascii=False)
        log.info("本棚に追加: %s %s（%d ページ）", asin, title, n)
        done.append(asin)
    return done


# --- index for the Kindle -------------------------------------------------------------------

def _kindle_name(title: str, ext: str) -> str:
    """The file name used on the Kindle. Its library shows a PDF's file name as the title, so
    this is the book title, made safe for FAT storage and the index format."""
    t = re.sub(r"\s*\(Japanese Edition\)\s*$", "", title)
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", t)
    t = re.sub(r"\s+", " ", t).strip().rstrip(".")
    return (t[:70].rstrip() or "book") + ext.lower()


def shelf_index(shelf: str) -> list[tuple[str, int, int, str, str]] | None:
    """[(id, size, mtime, kindle name, path)] or None when the shelf folder is missing."""
    if not os.path.isdir(shelf):
        return None
    titles = {}
    state_dir = os.path.join(shelf, ".kindlecal")
    if os.path.isdir(state_dir):
        for n in os.listdir(state_dir):
            try:
                with open(os.path.join(state_dir, n), encoding="utf-8") as f:
                    titles[os.path.splitext(n)[0]] = json.load(f).get("title") or ""
            except (OSError, ValueError):
                pass
    out, used = [], set()
    for name in sorted(os.listdir(shelf)):
        path = os.path.join(shelf, name)
        if not os.path.isfile(path) or not name.lower().endswith(EXTS) or name.endswith(".tmp"):
            continue
        st = os.stat(path)
        fid = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
        base, ext = os.path.splitext(name)
        kname = _kindle_name(titles.get(base) or base, ext)
        if kname in used:  # two books with the same title
            kname = _kindle_name(f"{os.path.splitext(kname)[0]} {fid[:4]}", ext)
        used.add(kname)
        out.append((fid, st.st_size, int(st.st_mtime), kname, path))
    return out


# --- background job and HTTP (called from server) ----------------------------------------------

INTERVAL = 600  # seconds between shelf updates


class Shelf:
    def __init__(self, config: dict):
        self.source = config.get("books_source") or default_source()
        self.shelf = config.get("books_shelf") or default_shelf()

    def run(self) -> None:
        time.sleep(20)
        while True:
            try:
                update_shelf(self.source, self.shelf)
            except Exception:
                log.exception("本棚の更新に失敗しました")
            time.sleep(INTERVAL)


# --- the Kindle's own bookshelf page (/shelf) ---------------------------------------------------

KINDLE_BOOKS = "/mnt/us/documents/pc-books"
SHELF_PER_PAGE = 5

SHELF_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>本棚</title>
<style>
html, body { margin: 0; padding: 0; background: #fff; color: #000; font-family: sans-serif; }
body { position: relative; height: 897px; overflow: hidden; }
a { color: #000; text-decoration: none; }
/* The Kindle browser injects a:-webkit-any-link { text-decoration: underline !important } */
a.row:-webkit-any-link, a.btn:-webkit-any-link, a#back:-webkit-any-link { text-decoration: none !important; }
#top { height: 66px; border-bottom: 3px solid #000; position: relative; }
#top h1 { margin: 0; font-size: 32px; line-height: 66px; text-align: center; }
#back { position: absolute; left: 10px; top: 9px; height: 44px; line-height: 44px; padding: 0 14px;
        font-size: 24px; border: 2px solid #000; border-radius: 8px; }
.row { display: block; position: relative; height: 146px; border-bottom: 1px solid #888; }
.row img, .row .noimg { position: absolute; left: 16px; top: 8px; width: 96px; height: 130px; border: 1px solid #000; }
.row .t { position: absolute; left: 128px; right: 16px; top: 12px; font-size: 27px; line-height: 35px;
          height: 105px; overflow: hidden; }
.row .a { position: absolute; left: 128px; right: 16px; bottom: 8px; font-size: 20px; color: #444;
          white-space: nowrap; overflow: hidden; }
#nav { position: absolute; left: 0; right: 0; bottom: 0; height: 92px; border-top: 3px solid #000; }
#nav .btn { position: absolute; top: 12px; width: 230px; height: 62px; line-height: 62px; text-align: center;
            font-size: 30px; border: 3px solid #000; border-radius: 12px; }
#prev { left: 14px; } #next { right: 14px; }
#nav .off { border-color: #bbb; color: #bbb; }
#pg { position: absolute; left: 250px; right: 250px; top: 12px; line-height: 62px; text-align: center; font-size: 28px; }
.on, .on .t, .on .a { background: #000; color: #fff; }
.msg { font-size: 28px; line-height: 44px; margin: 40px 28px; }
</style></head><body>
<div id="top"><a id="back" href="/dash" onclick="return tap(this)">◀ 戻る</a><h1>本棚</h1></div>
%(body)s
<script>
// E Ink shows no animation: turn the touched button black at once, then go.
function tap(el) {
  el.className += " on";
  var h = el.getAttribute("href");
  setTimeout(function () { location.href = h; }, 120);
  return false;
}
</script>
</body></html>
"""


def _esc(s: str) -> str:
    import html

    return html.escape(s, quote=True)


def shelf_items(shelf: Shelf) -> list[dict]:
    rows = shelf_index(shelf.shelf) or []
    items = []
    for fid, size, mtime, kname, path in rows:
        base = os.path.splitext(os.path.basename(path))[0]
        title, author = os.path.splitext(kname)[0], ""
        meta_path = os.path.join(shelf.source, base, "metadata.json")
        if re.fullmatch(r"[A-Z0-9]{10}", base) and os.path.exists(meta_path):
            try:
                with open(meta_path, encoding="utf-8") as f:
                    meta = json.load(f).get("meta") or {}
                author = "、".join(meta.get("authorList") or [])
            except (OSError, ValueError):
                pass
        items.append({"id": fid, "title": title, "author": author, "kname": kname, "asin": base})
    items.sort(key=lambda it: it["title"])
    return items


def shelf_page(shelf: Shelf, page: int) -> str:
    items = shelf_items(shelf)
    pages = max((len(items) + SHELF_PER_PAGE - 1) // SHELF_PER_PAGE, 1)
    page = min(max(page, 1), pages)
    rows = []
    for it in items[(page - 1) * SHELF_PER_PAGE: page * SHELF_PER_PAGE]:
        cover = f'<img src="/shelf/cover/{it["id"]}.png" alt="">'
        rows.append(f'<a class="row" href="/shelf/open?id={it["id"]}" onclick="return tap(this)">{cover}'
                    f'<div class="t">{_esc(it["title"])}</div><div class="a">{_esc(it["author"])}</div></a>')
    if not items:
        rows.append('<p class="msg">本棚に本がありません。<br>PC の「Documents\\Kindle本棚」に入れると、'
                    '10 分以内にここに出ます。</p>')
    prev = (f'<a id="prev" class="btn" href="/shelf?p={page - 1}" onclick="return tap(this)">◀ 前へ</a>'
            if page > 1 else '<span id="prev" class="btn off">◀ 前へ</span>')
    nxt = (f'<a id="next" class="btn" href="/shelf?p={page + 1}" onclick="return tap(this)">次へ ▶</a>'
           if page < pages else '<span id="next" class="btn off">次へ ▶</span>')
    nav = f'<div id="nav">{prev}<div id="pg">{page} / {pages}</div>{nxt}</div>'
    return SHELF_PAGE % {"body": "".join(rows) + nav}


def cover_png(shelf: Shelf, asin: str) -> bytes | None:
    """Small cover (the first page of the book), cached."""
    cache = shelf.__dict__.setdefault("_covers", {})
    if asin in cache:
        return cache[asin]
    png = None
    pages_dir = os.path.join(shelf.source, asin, "pages")
    try:
        with open(os.path.join(shelf.source, asin, "metadata.json"), encoding="utf-8") as f:
            rtl = (json.load(f).get("meta") or {}).get("progressionDirection") == "rtl"
        first = sorted(n for n in os.listdir(pages_dir) if n.lower().endswith(".png"))[0]
        page = _fit(split_pages(os.path.join(pages_dir, first), rtl)[0])
        import io

        buf = io.BytesIO()
        page.resize((96, 130), Image.LANCZOS).save(buf, "PNG", optimize=True)
        png = buf.getvalue()
    except (OSError, ValueError, IndexError):
        png = None
    cache[asin] = png
    return png


def open_script(kname: str) -> str:
    """Shell script for the agent: open a book of documents/pc-books in the Kindle reader."""
    from urllib.parse import quote

    uri = "app://com.lab126.booklet.reader" + quote(f"{KINDLE_BOOKS}/{kname}", safe="/")
    return f"lipc-set-prop com.lab126.appmgrd start '{uri}'\n"


def handle(handler, method: str, path: str) -> bool:
    """/books/* (the agent's sync) and /shelf* (the bookshelf page), for this PC and the Kindle only."""
    if not (path.startswith("/books/") or path == "/shelf" or path.startswith("/shelf/")):
        return False
    app = handler.app
    ip = handler.client_address[0]
    if not (handler._is_local() or ip == app.remote.agent.get("ip")):
        handler._send(403, b"forbidden", "text/plain")
        return True
    if path.startswith("/shelf"):
        import urllib.parse

        q = {k: v[0] for k, v in urllib.parse.parse_qs(handler.path.partition("?")[2]).items()}
        if path == "/shelf":
            page = int(q["p"]) if q.get("p", "").isdigit() else 1
            handler._send(200, shelf_page(app.shelf, page).encode("utf-8"), "text/html; charset=utf-8")
        elif path.startswith("/shelf/cover/"):
            fid = path.rsplit("/", 1)[1].split(".")[0]
            it = next((i for i in shelf_items(app.shelf) if i["id"] == fid), None)
            png = cover_png(app.shelf, it["asin"]) if it else None
            if png:
                handler._send(200, png, "image/png", "max-age=86400")
            else:
                handler._send(404, b"", "image/png")
        elif path == "/shelf/open":
            it = next((i for i in shelf_items(app.shelf) if i["id"] == q.get("id")), None)
            if it and time.time() - (app.remote.agent.get("seen") or 0) < 90:
                app.remote.enqueue("sh", open_script(it["kname"]).encode("utf-8"))
                body = f'<p class="msg">『{_esc(it["title"])}』を開いています…</p>'
            elif it:
                body = '<p class="msg">Kindle リモートが PC につながっていないため、本を開けません。</p>'
            else:
                body = '<p class="msg">その本は本棚にありません。</p>'
            handler._send(200, (SHELF_PAGE % {"body": body}).encode("utf-8"), "text/html; charset=utf-8")
        else:
            handler._send(404, b"not found", "text/plain")
        return True
    rows = shelf_index(app.shelf.shelf)
    if rows is None:
        handler._send(503, b"shelf folder missing", "text/plain")
        return True
    if method == "GET" and path == "/books/index":
        body = "".join(f"{fid}|{size}|{mtime}|{name}\n" for fid, size, mtime, name, _ in rows)
        handler._send(200, body.encode("utf-8"), "text/plain; charset=utf-8")
        return True
    if method == "GET" and path.startswith("/books/file/"):
        fid = path.rsplit("/", 1)[1]
        hit = next((r for r in rows if r[0] == fid), None)
        if not hit:
            handler._send(404, b"not found", "text/plain")
            return True
        size, fpath = hit[1], hit[4]
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Length", str(size))
        handler.end_headers()
        with open(fpath, "rb") as f:
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                handler.wfile.write(chunk)
        return True
    handler._send(404, b"not found", "text/plain")
    return True


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser(prog="python -m kindlecal.books")
    ap.add_argument("--source", default=default_source())
    ap.add_argument("--shelf", default=default_shelf())
    a = ap.parse_args()
    print("converted:", update_shelf(a.source, a.shelf))
    for row in shelf_index(a.shelf) or []:
        print(row[:4])
