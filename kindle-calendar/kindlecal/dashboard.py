"""Desk dashboard for the Kindle browser (/dash): clock, date, today's and tomorrow's events,
Kindle battery, and tiles that open the other Kindle pages ("apps").

The image is drawn on this PC (the Kindle's own clock is not reliable) at the size of the
experimental browser's page area on a Paperwhite 1 (758 x 897 below its toolbar).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io

import jpholiday
from PIL import Image, ImageDraw

from .events import Event, day_items
from .render import BLACK, DARK, LIGHT, MID, WHITE, WEEKDAYS, Fonts, _fit

W, H = 758, 897
M = 28  # side margin
CLOCK_BOX = (0, 0, W, 196)  # redrawn every minute; left out of the content hash
FOOT_H = 40

# Tiles at the bottom: (label, link). Later apps are added here.
# "本棚" is this PC's bookshelf (books.py). "Kindle" asks the Kindle agent to open the Kindle's own
# Home for a while (the Home button shows this dashboard otherwise), e.g. for its settings.
TILES = [("本棚", "/shelf"), ("カレンダー", "/"), ("Kindle", "/dash/library")]
LIBRARY_MINUTES = 10

LIBRARY_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kindle</title>
<style>body { margin: 40px 28px; font-size: 30px; line-height: 1.6; color: #000; background: #fff; }
a { color: #000; }</style></head><body>
%(body)s
<p><a href="/dash">ダッシュボードに戻る</a></p>
</body></html>
"""
TILE_H = 92


def tile_boxes() -> list[tuple[str, str, tuple[int, int, int, int]]]:
    top = H - FOOT_H - TILE_H - 12
    n = max(len(TILES), 1)
    gap = 16
    tw = (W - 2 * M - gap * (n - 1)) / n if n > 1 else (W - 2 * M) / 2
    out = []
    for i, (label, href) in enumerate(TILES):
        x0 = M + i * (tw + gap)
        out.append((label, href, (int(x0), top, int(x0 + tw), top + TILE_H)))
    return out


def _events_block(d: ImageDraw.ImageDraw, fonts: Fonts, now: dt.datetime, events: list[Event] | None,
                  configured: bool, top: int, bottom: int) -> None:
    today = now.date()
    tomorrow = today + dt.timedelta(days=1)
    if not configured:
        d.text((M, top + 20), "予定：未設定（PC の http://localhost:8760/setup）", font=fonts.get(26, False), fill=DARK)
        return
    if events is None:
        d.text((M, top + 20), "予定を取得できません", font=fonts.get(28, False), fill=DARK)
        return
    t_items = day_items(events, today, now)
    m_items = day_items(events, tomorrow, now)
    # Today gets the room it needs first, finished timed events are dropped when space runs out.
    row = 52
    head = 46
    avail = bottom - top - 2 * head - 16
    rows = max(int(avail // row), 2)
    upcoming = [it for it in t_items if it.state != "past" or it.label == "終日"]
    show_t = t_items if len(t_items) + max(len(m_items), 1) <= rows else upcoming
    n_t = min(max(len(show_t), 1), max(rows - min(max(len(m_items), 1), 3), 1))
    n_m = max(rows - n_t, 1)

    def section(y: int, title: str, day: dt.date, items, n: int, size: int) -> int:
        d.text((M, y + head / 2), title, font=fonts.get(30), fill=BLACK, anchor="lm")
        x = M + fonts.get(30).getlength(title) + 14
        label = f"{day.month}/{day.day}（{WEEKDAYS[day.weekday()]}）"
        d.text((x, y + head / 2), label, font=fonts.get(26, False), fill=DARK, anchor="lm")
        hol = jpholiday.is_holiday_name(day)
        if hol:
            x += fonts.get(26, False).getlength(label) + 10
            d.text((x, y + head / 2), _fit(hol, fonts.get(24, False), W - M - x), font=fonts.get(24, False), fill=DARK, anchor="lm")
        y += head
        d.line((M, y - 4, W - M, y - 4), fill=LIGHT, width=2)
        if not items:
            d.text((M + 8, y + row / 2), "予定なし", font=fonts.get(size, False), fill=MID, anchor="lm")
            return y + row
        shown = items[:n] if len(items) <= n else items[: max(n - 1, 0)]
        time_w = fonts.get(size).getlength("00:00") + 8
        for it in shown:
            cy = y + row / 2
            color = MID if it.state == "past" else BLACK
            if it.state == "now" and it.label != "終日":
                d.rounded_rectangle((M - 18, cy - 12, M - 8, cy + 12), radius=3, fill=BLACK)
            lf = fonts.get(size) if fonts.get(size).getlength(it.label) <= time_w else fonts.get(int(size * 0.75))
            d.text((M + time_w, cy), it.label, font=lf, fill=color, anchor="rm")
            tx = M + time_w + 18
            d.text((tx, cy), _fit(it.title, fonts.get(size, False), W - M - tx), font=fonts.get(size, False), fill=color, anchor="lm")
            y += row
        if len(items) > len(shown):
            d.text((M + time_w + 18, y + row / 2), f"ほか {len(items) - len(shown)} 件", font=fonts.get(24, False), fill=DARK, anchor="lm")
            y += row
        return y

    y = section(top, "今日", today, show_t, n_t, 32)
    section(y + 16, "明日", tomorrow, m_items, n_m, 28)


def render_dashboard(now: dt.datetime, events: list[Event] | None, configured: bool, data_time: dt.datetime | None,
                     error: str | None, battery: str | None, fonts: Fonts) -> tuple[bytes, str]:
    """PNG bytes and a hash of everything except the clock and the footer."""
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    tiles_top = H - FOOT_H - TILE_H - 12
    _events_block(d, fonts, now, events, configured, CLOCK_BOX[3] + 8, tiles_top - 12)
    for label, _href, (x0, y0, x1, y1) in tile_boxes():
        d.rounded_rectangle((x0, y0, x1, y1), radius=14, outline=BLACK, width=3, fill=WHITE)
        d.text(((x0 + x1) / 2, (y0 + y1) / 2), label, font=fonts.get(34), fill=BLACK, anchor="mm")
    content_hash = hashlib.sha1(img.tobytes()).hexdigest()[:12]

    # Clock: changes every minute, drawn after hashing so it never triggers a full refresh.
    d.text((M - 4, 104), now.strftime("%H:%M"), font=fonts.get(150), fill=BLACK, anchor="lm")
    day = now.date()
    d.text((W - M, 70), f"{day.month}月{day.day}日", font=fonts.get(44), fill=BLACK, anchor="rm")
    d.text((W - M, 124), f"{WEEKDAYS[day.weekday()]}曜日", font=fonts.get(32, False), fill=DARK, anchor="rm")
    hol = jpholiday.is_holiday_name(day)
    if hol:
        d.text((W - M, 166), _fit(hol, fonts.get(24, False), 300), font=fonts.get(24, False), fill=DARK, anchor="rm")
    d.line((M, CLOCK_BOX[3], W - M, CLOCK_BOX[3]), fill=BLACK, width=3)

    # Footer.
    parts = []
    if error:
        parts.append(f"※ 予定の取得エラー（{data_time:%H:%M} のデータ）" if data_time else "※ 予定の取得エラー")
    elif data_time:
        parts.append(f"予定 {data_time:%H:%M} 更新")
    if battery:
        parts.append(f"Kindle 電池 {battery}%")
    d.line((M, H - FOOT_H, W - M, H - FOOT_H), fill=LIGHT, width=2)
    d.text((W - M, H - FOOT_H / 2), "　・　".join(parts), font=fonts.get(20, False), fill=DARK, anchor="rm")

    img = img.point(lambda v: round(v / 17) * 17)  # the Paperwhite shows 16 gray levels
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), content_hash


PAGE = """<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ダッシュボード</title>
<noscript><meta http-equiv="refresh" content="120"></noscript>
<style>
html, body { margin: 0; padding: 0; background: #fff; overflow: hidden; }
#box { position: relative; margin: 0 auto; }
#dash { display: block; width: 100%%; height: 100%%; }
#flash { position: absolute; left: 0; top: 0; width: 100%%; height: 100%%; background: #000; display: none; }
a.tile { position: absolute; display: block; }
</style>
</head><body>
<div id="box"><img id="dash" src="/dash.png?v=%(version)s" alt="">%(tiles)s<div id="flash"></div></div>
<script>
(function () {
  var W = %(w)d, H = %(h)d, ver = "%(version)s", hash = "%(hash)s";
  var box = document.getElementById("box"), img = document.getElementById("dash"), flash = document.getElementById("flash");
  function fit() {
    var w = window.innerWidth || document.documentElement.clientWidth;
    var h = window.innerHeight || document.documentElement.clientHeight;
    if (!w || !h) { return; }
    var s = Math.min(w / W, h / H);
    box.style.width = Math.floor(W * s) + "px";
    box.style.height = Math.floor(H * s) + "px";
  }
  function show(src, full) {
    if (full) {
      flash.style.display = "block";
      setTimeout(function () { img.src = src; flash.style.display = "none"; }, 600);
    } else {
      img.src = src;
    }
  }
  function check() {
    var x = new XMLHttpRequest();
    x.onreadystatechange = function () {
      if (x.readyState != 4 || x.status != 200) { return; }
      var p = x.responseText.split(" ");
      if (p.length >= 2 && p[0] != ver) {
        var full = (p[1] != hash), next = new Image();
        next.onload = function () { ver = p[0]; hash = p[1]; show(next.src, full); };
        next.src = "/dash.png?v=" + p[0];
      }
    };
    try { x.open("GET", "/dash/version?t=" + new Date().getTime(), true); x.send(null); } catch (e) {}
  }
  fit();
  window.onresize = fit;
  setInterval(check, 20000);
})();
</script>
</body></html>
"""


def page_html(version: str, content_hash: str) -> str:
    tiles = "".join(
        f'<a class="tile" href="{href}" style="left:{x0 / W * 100:.2f}%;top:{y0 / H * 100:.2f}%;'
        f'width:{(x1 - x0) / W * 100:.2f}%;height:{(y1 - y0) / H * 100:.2f}%"></a>'
        for _label, href, (x0, y0, x1, y1) in tile_boxes()
    )
    return PAGE % {"version": version, "hash": content_hash, "tiles": tiles, "w": W, "h": H}
