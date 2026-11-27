"""Fetch iCal feeds and expand them (recurring and all-day events included) in Japan time."""
from __future__ import annotations

import datetime as dt
import urllib.request
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

JST = ZoneInfo("Asia/Tokyo")
MAX_FEED_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class Event:
    title: str
    start: dt.datetime  # aware, JST; all-day events start at 00:00 of their first day
    end: dt.datetime  # aware, JST, exclusive
    all_day: bool


@dataclass(frozen=True)
class DayItem:
    """One row of the today/tomorrow list."""

    label: str  # "9:00", "終日" or "〜11:00" (continues from the previous day)
    title: str
    state: str  # "past", "now" or "future"
    continued: bool  # started on an earlier day and ends during this day


def normalize_url(url: str) -> str:
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    return url


def fetch(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "kindle-calendar/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES:
        raise ValueError("iCal が大きすぎます")
    if b"BEGIN:VCALENDAR" not in data[:4096]:
        raise ValueError("iCal 形式ではありません（URL を確認してください）")
    return data


def parse(data: bytes) -> icalendar.Calendar:
    return icalendar.Calendar.from_ical(data)


def _to_jst(value) -> tuple[dt.datetime, bool]:
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:  # floating time: treat as Japan time
            value = value.replace(tzinfo=JST)
        return value.astimezone(JST), False
    return dt.datetime.combine(value, dt.time(), JST), True


def expand(calendars, first_day: dt.date, end_day: dt.date) -> list[Event]:
    """All event occurrences overlapping [first_day, end_day) in JST, de-duplicated."""
    start = dt.datetime.combine(first_day, dt.time(), JST)
    stop = dt.datetime.combine(end_day, dt.time(), JST)
    seen = set()
    events = []
    for cal in calendars:
        for comp in recurring_ical_events.of(cal, skip_bad_series=True).between(start, stop):
            if str(comp.get("STATUS", "")).upper() == "CANCELLED":
                continue
            if comp.get("DTSTART") is None:
                continue
            begin, all_day = _to_jst(comp["DTSTART"].dt)
            if comp.get("DTEND") is not None:
                finish, _ = _to_jst(comp["DTEND"].dt)
            elif comp.get("DURATION") is not None:
                finish = begin + comp["DURATION"].dt
            else:
                finish = begin + (dt.timedelta(days=1) if all_day else dt.timedelta())
            finish = max(finish, begin)
            title = " ".join(str(comp.get("SUMMARY", "")).split()) or "(無題)"
            ev = Event(title, begin, finish, all_day)
            if ev not in seen:
                seen.add(ev)
                events.append(ev)
    return events


def _day_bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    begin = dt.datetime.combine(day, dt.time(), JST)
    return begin, begin + dt.timedelta(days=1)


def _overlaps(ev: Event, begin: dt.datetime, end: dt.datetime) -> bool:
    if ev.start == ev.end:  # zero-length event: belongs to the day it starts on
        return begin <= ev.start < end
    return ev.start < end and ev.end > begin


def days_with_events(events: list[Event], first_day: dt.date, end_day: dt.date) -> set[dt.date]:
    days = set()
    day = first_day
    while day < end_day:
        begin, end = _day_bounds(day)
        if any(_overlaps(ev, begin, end) for ev in events):
            days.add(day)
        day += dt.timedelta(days=1)
    return days


def _hm(t: dt.datetime) -> str:
    return f"{t.hour}:{t.minute:02d}"


def day_items(events: list[Event], day: dt.date, now: dt.datetime) -> list[DayItem]:
    """Events of one day, in time order: all-day first, then by start time."""
    begin, end = _day_bounds(day)
    rows = []
    for ev in events:
        if not _overlaps(ev, begin, end):
            continue
        title = ev.title
        continued = False
        if ev.all_day or (ev.start <= begin and ev.end >= end):
            label, key = "終日", (0, begin, ev.title)
            last_day = (ev.end - dt.timedelta(seconds=1)).date()
            if last_day > day:
                title = f"{ev.title}（〜{last_day.month}/{last_day.day}）"
        elif ev.start < begin:
            label, key, continued = f"〜{_hm(ev.end)}", (1, ev.end, ev.title), True
        else:
            label, key = _hm(ev.start), (2, ev.start, ev.title)
        if day > now.date():  # tomorrow's list: no "now"/"past" marks
            state = "future"
        elif ev.end <= now and ev.start < now:
            state = "past"
        elif ev.start <= now < ev.end:
            state = "now"
        else:
            state = "future"
        rows.append((key, DayItem(label, title, state, continued)))
    rows.sort(key=lambda r: r[0])
    return [item for _, item in rows]
