"""Draw the 758x1024 grayscale calendar image (top: this month, bottom: today and tomorrow)."""
from __future__ import annotations

import calendar as pycal
import datetime as dt
import hashlib
import os
from dataclasses import dataclass

import jpholiday
from PIL import Image, ImageDraw, ImageFont

from .events import DayItem, Event, day_items, days_with_events

W, H = 758, 1024
HALF = H // 2
MARGIN = 20
WEEKDAYS = "月火水木金土日"  # date.weekday() order
HEADER_NAMES = "日月火水木金土"  # Sunday-first grid

BLACK, DARK, MID, LIGHT, WHITE = 0, 0x44, 0x88, 0xDD, 0xFF

_WIN_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
BOLD_FONTS = [
    os.path.join(_WIN_FONTS, "BIZ-UDGothicB.ttc"),
    os.path.join(_WIN_FONTS, "YuGothB.ttc"),
    os.path.join(_WIN_FONTS, "meiryob.ttc"),
    os.path.join(_WIN_FONTS, "msgothic.ttc"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]
REGULAR_FONTS = [
    os.path.join(_WIN_FONTS, "BIZ-UDGothicR.ttc"),
    os.path.join(_WIN_FONTS, "YuGothM.ttc"),
    os.path.join(_WIN_FONTS, "meiryo.ttc"),
    os.path.join(_WIN_FONTS, "msgothic.ttc"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
]


class Fonts:
    def __init__(self, bold: str | None = None, regular: str | None = None):
        self.bold = self._pick(bold, BOLD_FONTS)
        self.regular = self._pick(regular, REGULAR_FONTS) if regular or not bold else bold
        self._cache: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}

    @staticmethod
    def _pick(explicit: str | None, candidates: list[str]) -> str:
        for path in ([explicit] if explicit else candidates):
            if path and os.path.exists(path):
                return path
        raise FileNotFoundError(
            f"日本語フォントが見つかりません: {explicit or ', '.join(candidates[:3])}"
        )

    def get(self, size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
        key = (size, bold)
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(self.bold if bold else self.regular, size, index=0)
        return self._cache[key]


@dataclass
class Status:
    configured: bool  # at least one iCal URL is saved
    data_time: dt.datetime | None  # when the shown events were fetched
    error: str | None  # last fetch error, if the last attempt failed
    setup_url: str = "http://localhost:8760/setup"


def _fit(text: str, font, width: float) -> str:
    if font.getlength(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def _date_label(day: dt.date) -> str:
    return f"{day.month}月{day.day}日（{WEEKDAYS[day.weekday()]}）"


def _draw_month(d: ImageDraw.ImageDraw, fonts: Fonts, today: dt.date, marked: set[dt.date]) -> None:
    d.text((W / 2, 40), f"{today.year}年 {today.month}月", font=fonts.get(46), fill=BLACK, anchor="mm")

    cw = (W - 2 * MARGIN) / 7
    head_y = 96
    for i, name in enumerate(HEADER_NAMES):
        d.text((MARGIN + cw * (i + 0.5), head_y), name, font=fonts.get(24), fill=DARK, anchor="mm")
    d.line((MARGIN, head_y + 20, W - MARGIN, head_y + 20), fill=BLACK, width=2)

    weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(today.year, today.month)
    top, bottom = head_y + 26, HALF - 8
    rh = (bottom - top) / len(weeks)
    num_font = fonts.get(40 if len(weeks) <= 5 else 36)
    for r, week in enumerate(weeks):
        for c, day in enumerate(week):
            if day.month != today.month:
                continue
            cx = MARGIN + cw * (c + 0.5)
            y0 = top + rh * r
            box = (cx - cw / 2 + 5, y0 + 3, cx + cw / 2 - 5, y0 + rh - 3)
            red_day = c == 0 or jpholiday.is_holiday(day)
            fg = BLACK
            if day == today:
                d.rounded_rectangle(box, radius=10, fill=BLACK)
                fg = WHITE
            elif red_day:
                d.rounded_rectangle(box, radius=10, fill=LIGHT)
            num_y = y0 + rh * 0.44
            d.text((cx, num_y), str(day.day), font=num_font, fill=fg, anchor="mm")
            if day in marked:
                dot_y = y0 + rh * 0.82
                d.ellipse((cx - 5, dot_y - 5, cx + 5, dot_y + 5), fill=fg)


# Row height and font size, tried from largest to smallest until all events fit.
TIERS = [(60, 40), (50, 34), (43, 29)]
SECTION_HEAD = 54
FOOTER = 30


def _upcoming(items: list[DayItem]) -> int:
    """Rows a day needs once its finished timed events are dropped."""
    return max(sum(1 for it in items if it.state != "past" or it.label == "終日"), 1)


def _allocate(t_need: int, t_min: int, m_need: int, rows: int) -> tuple[int, int]:
    if t_need + m_need <= rows:
        return t_need, m_need
    if t_min + m_need <= rows:
        return rows - m_need, m_need
    today = min(t_min, max(rows - m_need, rows // 2))
    return today, rows - today


def _trim(items: list[DayItem], rows: int) -> tuple[list[DayItem], int]:
    """Fit items into rows: drop finished events first, then cut the tail and keep one row
    for "ほか N 件". Returns (shown, number of upcoming events not shown)."""
    kept = list(items)
    while len(kept) > rows:
        past = next((i for i, it in enumerate(kept) if it.state == "past" and it.label != "終日"), None)
        if past is None:
            break
        kept.pop(past)
    if len(kept) <= rows:
        return kept, 0
    shown = kept[: max(rows - 1, 0)]
    return shown, len(kept) - len(shown)


def _draw_section(d, fonts, y, title, day, items, rows, row_h, size, inverted):
    if inverted:
        d.rectangle((0, y, W, y + SECTION_HEAD - 6), fill=BLACK)
        fg = WHITE
    else:
        d.rectangle((0, y, W, y + SECTION_HEAD - 6), fill=WHITE, outline=BLACK, width=3)
        fg = BLACK
    mid = y + (SECTION_HEAD - 6) / 2
    d.text((MARGIN, mid), title, font=fonts.get(32), fill=fg, anchor="lm")
    x = MARGIN + fonts.get(32).getlength(title) + 18
    d.text((x, mid), _date_label(day), font=fonts.get(32), fill=fg, anchor="lm")
    holiday = jpholiday.is_holiday_name(day)
    if holiday:
        x += fonts.get(32).getlength(_date_label(day)) + 14
        d.text((x, mid), _fit(holiday, fonts.get(26), W - MARGIN - x), font=fonts.get(26), fill=fg, anchor="lm")
    y += SECTION_HEAD

    font = fonts.get(size)
    title_font = fonts.get(size, bold=False)
    time_right = MARGIN + 12 + font.getlength("00:00")
    title_x = time_right + 20
    shown, hidden = _trim(items, rows)
    if not items:
        d.text((title_x, y + row_h / 2), "予定なし", font=title_font, fill=MID, anchor="lm")
        return
    for it in shown:
        cy = y + row_h / 2
        color = MID if it.state == "past" else BLACK
        if it.state == "now" and it.label != "終日":
            d.polygon([(4, cy - 11), (4, cy + 11), (16, cy)], fill=BLACK)
        label_font = font if font.getlength(it.label) <= time_right - MARGIN else fonts.get(int(size * 0.72))
        d.text((time_right, cy), it.label, font=label_font, fill=color, anchor="rm")
        d.text((title_x, cy), _fit(it.title, title_font, W - MARGIN - title_x), font=title_font, fill=color, anchor="lm")
        y += row_h
    if hidden:
        d.text((title_x, y + row_h / 2), f"ほか {hidden} 件", font=fonts.get(int(size * 0.8), bold=False), fill=DARK, anchor="lm")


def _draw_days(d, fonts, now: dt.datetime, events: list[Event]) -> None:
    today = now.date()
    tomorrow = today + dt.timedelta(days=1)
    t_items = day_items(events, today, now)
    m_items = day_items(events, tomorrow, now)
    top = HALF + 6
    avail = H - FOOTER - top - 2 * SECTION_HEAD - 8
    need_t, need_m = max(len(t_items), 1), max(len(m_items), 1)
    min_t = _upcoming(t_items)
    for row_h, size in TIERS:
        rows = int(avail // row_h)
        if min_t + need_m <= rows:
            break
    rows_t, rows_m = _allocate(need_t, min_t, need_m, rows)
    _draw_section(d, fonts, top, "今日", today, t_items, rows_t, row_h, size, True)
    y = top + SECTION_HEAD + rows_t * row_h + 8
    _draw_section(d, fonts, y, "明日", tomorrow, m_items, rows_m, row_h, size, False)


def _draw_message(d, fonts, lines: list[str]) -> None:
    y = HALF + 60
    for line in lines:
        f = fonts.get(30, bold=False)
        d.text((W / 2, y), _fit(line, f, W - 2 * MARGIN), font=f, fill=BLACK, anchor="mm")
        y += 52


def render(now: dt.datetime, events: list[Event] | None, status: Status, fonts: Fonts) -> tuple[Image.Image, str]:
    """Returns the image and a hash of everything except the footer (update time)."""
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    today = now.date()
    month_start = today.replace(day=1)
    next_month = (month_start + dt.timedelta(days=32)).replace(day=1)
    marked = days_with_events(events or [], month_start, next_month)
    _draw_month(d, fonts, today, marked)

    if not status.configured:
        _draw_message(d, fonts, [
            "PC のブラウザで",
            status.setup_url,
            "を開いて、Google カレンダーの",
            "「iCal 形式の非公開アドレス」を",
            "入力してください",
        ])
    elif events is None:
        _draw_message(d, fonts, ["予定を取得できません", "PC のネットワークと URL を確認してください"])
    else:
        _draw_days(d, fonts, now, events)

    content_hash = hashlib.sha1(img.tobytes()).hexdigest()[:12]

    if status.error:
        if status.data_time:
            footer = f"※ 取得エラー　{status.data_time:%m/%d %H:%M} のデータを表示中"
        else:
            footer = "※ 取得エラー"
    elif status.data_time:
        footer = f"更新 {status.data_time:%m/%d %H:%M}"
    else:
        footer = ""
    if footer:
        d.text((W - MARGIN, H - FOOTER / 2), footer, font=fonts.get(20, bold=False), fill=DARK, anchor="rm")

    # The Paperwhite shows 16 gray levels.
    img = img.point(lambda v: round(v / 17) * 17)
    return img, content_hash
