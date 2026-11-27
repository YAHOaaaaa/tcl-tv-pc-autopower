"""python -m kindlecal [--port 8760] [--data DIR]

Without --once: serve the Kindle page on all interfaces and refresh the image every 5 minutes.
With --once OUT.png: render one image from --ics files (or the saved URLs) and exit.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import logging.handlers
import os
import sys

from . import events as ev
from .render import Fonts, Status, render
from .server import App, serve


def default_data_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
        return os.path.join(base, "kindle-calendar", "data")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "kindle-calendar")


def main() -> None:
    ap = argparse.ArgumentParser(prog="kindlecal")
    ap.add_argument("--port", type=int, default=8760)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--data", default=default_data_dir(), help="config.json, cache and log folder")
    ap.add_argument("--once", metavar="OUT_PNG", help="render one image and exit")
    ap.add_argument("--ics", action="append", default=[], help="with --once: local .ics file(s)")
    ap.add_argument("--now", help="with --once: pretend the time is this (ISO, Japan time)")
    ap.add_argument("--font-bold")
    ap.add_argument("--font-regular")
    args = ap.parse_args()

    os.makedirs(args.data, exist_ok=True)
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(
        os.path.join(args.data, "kindle-calendar.log"), maxBytes=1_000_000, backupCount=1, encoding="utf-8")]
    if sys.stderr is not None:  # None under pythonw.exe
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)

    if args.once:
        now = dt.datetime.now(ev.JST)
        if args.now:
            now = dt.datetime.fromisoformat(args.now)
            now = now.replace(tzinfo=ev.JST) if now.tzinfo is None else now.astimezone(ev.JST)
        if args.ics:
            cals = []
            for path in args.ics:
                with open(path, "rb") as f:
                    cals.append(ev.parse(f.read()))
            today = now.date()
            first = today.replace(day=1)
            end = max((first + dt.timedelta(days=32)).replace(day=1), today + dt.timedelta(days=2))
            events = ev.expand(cals, first, end)
            status = Status(configured=True, data_time=now, error=None)
            img, _ = render(now, events, status, Fonts(args.font_bold, args.font_regular))
            img.save(args.once)
        else:
            app = App(args.data, args.port)
            app.update(now)
            with open(args.once, "wb") as f:
                f.write(app.png)
        return

    try:
        app = App(args.data, args.port)
        if args.font_bold or args.font_regular:
            app.fonts = Fonts(args.font_bold, args.font_regular)
    except Exception:
        logging.exception("起動できません")
        sys.exit(1)
    try:
        serve(app, args.host)
    except OSError as e:
        logging.error("起動できません（ポート %d が使用中か、既に起動しています）: %s", args.port, e)
        sys.exit(1)
    except Exception:
        logging.exception("起動できません")
        sys.exit(1)


if __name__ == "__main__":
    main()
