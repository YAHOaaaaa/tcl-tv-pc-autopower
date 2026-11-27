"""Kindle remote: see and tap the Kindle's screen from this PC.

A small agent on a jailbroken Kindle (kindlecal/kindle/agent.sh) long-polls this server for
commands, uploads its framebuffer and writes touch events that this server builds.

Kindle-facing endpoints (home network):
  GET  /kr/poll            commands for the agent, one per line: "<id> <cmd> [args]"
  POST /kr/shot?id=..      gzip'ed raw framebuffer (+ w, h, stride, bpp)
  POST /kr/out?id=..       output of a command
  GET  /kr/ev/<id>         input_event bytes for a tap/swipe
  GET  /kr/script/<id>     shell script for an "sh" command
  GET  /kr/agent.sh        the current agent (self-update)
This PC only:
  GET  /kr                 page: the Kindle screen, click to tap
  GET  /kr/screen.png      latest screenshot
  GET  /kr/status          JSON
  POST /kr/do              action=shot|tap|swipe|sh|rec|update|config (+ x, y, x2, y2, script, ...)
  GET  /kr/result?id=..&wait=20
"""
from __future__ import annotations

import gzip
import io
import json
import os
import struct
import threading
import time
import urllib.parse

from PIL import Image

KINDLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kindle")
POLL_WAIT = 25.0  # seconds a poll is held open when there is nothing to do

# Linux input event types/codes used for touch.
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_REPORT, SYN_MT_REPORT = 0, 2
BTN_TOUCH = 0x14A
ABS_X, ABS_Y = 0x00, 0x01
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 0x35, 0x36
ABS_MT_SLOT, ABS_MT_TRACKING_ID = 0x2F, 0x39
BTN_TOOL_FINGER = 0x145

# Kindle Paperwhite 1 (cyttsp, MT protocol B, axes 0..758 x 0..1024 as the X log reports):
# used when no tap has been recorded.
PW1_TOUCH = {
    "touch_dev": "/dev/input/event0",
    "down": [[EV_ABS, ABS_MT_SLOT, 0], [EV_ABS, ABS_MT_TRACKING_ID, 1], [EV_ABS, ABS_MT_POSITION_X, 0],
             [EV_ABS, ABS_MT_POSITION_Y, 0], [EV_KEY, BTN_TOUCH, 1], [EV_KEY, BTN_TOOL_FINGER, 1],
             [EV_ABS, ABS_X, 0], [EV_ABS, ABS_Y, 0], [EV_SYN, SYN_REPORT, 0]],
    "move": [[EV_ABS, ABS_MT_SLOT, 0], [EV_ABS, ABS_MT_POSITION_X, 0], [EV_ABS, ABS_MT_POSITION_Y, 0],
             [EV_ABS, ABS_X, 0], [EV_ABS, ABS_Y, 0], [EV_SYN, SYN_REPORT, 0]],
    "up": [[EV_ABS, ABS_MT_SLOT, 0], [EV_ABS, ABS_MT_TRACKING_ID, -1], [EV_KEY, BTN_TOUCH, 0],
           [EV_KEY, BTN_TOOL_FINGER, 0], [EV_SYN, SYN_REPORT, 0]],
}
X_CODES = (ABS_X, ABS_MT_POSITION_X)
Y_CODES = (ABS_Y, ABS_MT_POSITION_Y)


def pack_events(events: list[tuple[int, int, int]]) -> bytes:
    """32-bit ARM struct input_event: timeval (2 x int32), u16 type, u16 code, s32 value."""
    return b"".join(struct.pack("<iiHHi", 0, 0, t, c, v) for t, c, v in events)


def unpack_events(data: bytes) -> list[tuple[int, int, int, float]]:
    out = []
    for i in range(0, len(data) - len(data) % 16, 16):
        sec, usec, t, c, v = struct.unpack_from("<iiHHi", data, i)
        out.append((t, c, v, sec + usec / 1e6))
    return out


def split_frames(events) -> list[list[tuple[int, int, int]]]:
    """Group events into frames ending with SYN_REPORT."""
    frames, cur = [], []
    for t, c, v, *_ in events:
        cur.append((t, c, v))
        if t == EV_SYN and c == SYN_REPORT:
            frames.append(cur)
            cur = []
    if cur:
        frames.append(cur)
    return frames


class Remote:
    def __init__(self, data_dir: str):
        self.lock = threading.Condition()
        self.queue: list[str] = []
        self.payloads: dict[int, bytes | list[bytes]] = {}
        self.results: dict[int, tuple[float, bytes]] = {}
        self.next_id = 1
        self.shot_png = b""
        self.shot_time: float | None = None
        self.shot_seq = 0
        self.shot_info: dict = {}
        self.agent: dict = {}
        self.notes: list[tuple[float, str]] = []
        self.track = int(time.time()) % 15
        self.cfg_path = os.path.join(data_dir, "kremote.json")
        self.cfg = {**PW1_TOUCH, **self._load_cfg()}

    # --- config (touch device and event template, learned from a recorded tap) ----------
    def _load_cfg(self) -> dict:
        try:
            with open(self.cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
                return cfg if isinstance(cfg, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_cfg(self, updates: dict) -> None:
        with self.lock:
            self.cfg.update(updates)
            tmp = self.cfg_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.cfg_path)

    # --- commands -------------------------------------------------------------------------
    def enqueue(self, cmd: str, payload: bytes | list[bytes] | None = None) -> int:
        with self.lock:
            cid = self.next_id
            self.next_id += 1
            if payload is not None:
                self.payloads[cid] = payload
            self.queue.append(f"{cid} {cmd}")
            self.lock.notify_all()
            return cid

    def take(self, wait: float) -> list[str]:
        end = time.time() + wait
        with self.lock:
            while not self.queue:
                left = end - time.time()
                if left <= 0:
                    return []
                self.lock.wait(left)
            lines, self.queue = self.queue, []
            return lines

    def put_result(self, cid: int, data: bytes) -> None:
        with self.lock:
            self.results[cid] = (time.time(), data)
            for old in sorted(self.results)[:-200]:
                self.results.pop(old, None)
            self.payloads.pop(cid, None)
            self.lock.notify_all()

    def wait_result(self, cid: int, wait: float) -> bytes | None:
        end = time.time() + wait
        with self.lock:
            while cid not in self.results:
                left = end - time.time()
                if left <= 0:
                    return None
                self.lock.wait(left)
            return self.results[cid][1]

    # --- screenshots ----------------------------------------------------------------------
    def put_shot(self, cid: int, params: dict, body: bytes) -> None:
        raw = gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body
        w, h = int(params.get("w", 758)), int(params.get("h", 1024))
        stride = int(params.get("stride", w))
        bpp = int(params.get("bpp", 8))
        if bpp == 8:
            img = Image.frombytes("L", (stride, h), raw[: stride * h].ljust(stride * h, b"\xff"))
        elif bpp == 16:
            img = Image.frombytes("RGB", (stride // 2, h), raw[: stride * h], "raw", "BGR;16")
        else:
            img = Image.frombytes("RGBA", (stride // 4, h), raw[: stride * h], "raw", "BGRA")
        img = img.crop((0, 0, w, h))
        if self.cfg.get("invert"):
            img = Image.eval(img.convert("L"), lambda v: 255 - v)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        with self.lock:
            self.shot_png = buf.getvalue()
            self.shot_time = time.time()
            self.shot_seq += 1
            self.shot_info = {"w": w, "h": h, "stride": stride, "bpp": bpp}
            self.lock.notify_all()
        self.put_result(cid, b"ok")

    # --- touch ----------------------------------------------------------------------------
    def _map(self, x: float, y: float) -> tuple[int, int]:
        """Screen pixels -> touch panel units (from the calibration in kremote.json)."""
        c = self.cfg
        if c.get("swap_xy"):
            x, y = y, x
        tx = c.get("x_scale", 1.0) * x + c.get("x_offset", 0.0)
        ty = c.get("y_scale", 1.0) * y + c.get("y_offset", 0.0)
        return round(tx), round(ty)

    def _frame(self, template: list, x: int, y: int, track: int | None = None) -> list[tuple[int, int, int]]:
        out = []
        for t, c, v in template:
            if t == EV_ABS and c in X_CODES:
                v = x
            elif t == EV_ABS and c in Y_CODES:
                v = y
            elif t == EV_ABS and c == ABS_MT_TRACKING_ID and v >= 0 and track is not None:
                v = track
            out.append((t, c, v))
        return out

    def touch_events(self, points: list[tuple[float, float]], hold_frames: int = 1) -> list[bytes]:
        """Segments to write one after another (the agent fetches each separately, which leaves a
        short gap between them): a press at points[0], moves through the rest, then a release."""
        down = self.cfg.get("down")
        move = self.cfg.get("move") or down
        up = self.cfg.get("up")
        if not down or not up:
            raise ValueError("touch is not calibrated yet (record a tap first)")
        # A new contact needs a new tracking id (the X driver allows 0..16; the kernel drops repeats).
        self.track = self.track % 15 + 1
        x, y = self._map(*points[0])
        segs = [pack_events(self._frame(down, x, y, self.track))]
        for _ in range(max(hold_frames - 1, 0)):
            segs.append(pack_events(self._frame(move, x, y)))
        for p in points[1:]:
            x, y = self._map(*p)
            segs.append(pack_events(self._frame(move, x, y)))
        segs.append(pack_events(self._frame(up, x, y)))
        return segs

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "agent": self.agent,
                "shot_seq": self.shot_seq,
                "shot_time": self.shot_time,
                "shot": self.shot_info,
                "queued": len(self.queue),
                "calibrated": bool(self.cfg.get("down") and self.cfg.get("up")),
                "touch_dev": self.cfg.get("touch_dev"),
                "notes": [q for _, q in self.notes[-30:]],
            }


def learn_tap(rec: bytes) -> dict:
    """Turn a recorded real tap into down/move/up frame templates."""
    frames = [f for f in split_frames(unpack_events(rec)) if any(t == EV_ABS or t == EV_KEY for t, _, _ in f)]
    if len(frames) < 2:
        raise ValueError(f"not enough touch frames in the recording ({len(frames)})")
    down, up = frames[0], frames[-1]
    move = frames[1] if len(frames) > 2 else down
    # A release frame often carries no coordinates; drop any that it does (we fill them in).
    return {"down": down, "move": move, "up": up, "frames": len(frames)}


# --- HTTP handling (called from server.Handler) ---------------------------------------------

PAGE = """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kindle リモート</title>
<style>
body { font-family: "BIZ UDPGothic", "Yu Gothic UI", "Meiryo", sans-serif; margin: 16px; color: #202124; background: #fff; }
h1 { font-size: 20px; font-weight: 500; margin: 0 0 8px; }
.row { display: flex; gap: 24px; flex-wrap: wrap; align-items: flex-start; }
#screen { width: 379px; height: 512px; border: 1px solid #dadce0; border-radius: 8px; cursor: crosshair; background: #f1f3f4; }
button { font: inherit; padding: 6px 14px; margin: 0 6px 6px 0; border: 1px solid #dadce0; border-radius: 4px; background: #fff; color: #1a73e8; cursor: pointer; }
button:hover { background: #f8f9fa; }
#log { font-family: Consolas, monospace; font-size: 12px; white-space: pre-wrap; color: #5f6368; max-width: 520px; }
.muted { color: #5f6368; font-size: 13px; }
</style></head><body>
<h1>Kindle リモート</h1>
<p class="muted">画面をクリックすると、その位置を Kindle でタップします（この PC からだけ使えます）。</p>
<div class="row">
<div><img id="screen" alt="Kindle の画面" src="/kr/screen.png"></div>
<div>
<button id="shot">画面を取得</button>
<div id="status" class="muted"></div>
<div id="log"></div>
</div></div>
<script>
var seq = -1, img = document.getElementById("screen"), log = document.getElementById("log");
function post(params) {
  var body = Object.keys(params).map(function (k) { return k + "=" + encodeURIComponent(params[k]); }).join("&");
  return fetch("/kr/do", {method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"}, body: body})
    .then(function (r) { return r.json(); });
}
function say(t) { log.textContent = t + "\\n" + log.textContent.slice(0, 2000); }
img.addEventListener("click", function (e) {
  var r = img.getBoundingClientRect(), w = img.naturalWidth || 758, h = img.naturalHeight || 1024;
  var x = Math.round((e.clientX - r.left) * w / r.width), y = Math.round((e.clientY - r.top) * h / r.height);
  post({action: "tap", x: x, y: y, shot: 1}).then(function (j) { say("tap " + x + "," + y + " -> " + JSON.stringify(j)); });
});
document.getElementById("shot").onclick = function () { post({action: "shot"}).then(function (j) { say("shot -> " + JSON.stringify(j)); }); };
function tick() {
  fetch("/kr/status").then(function (r) { return r.json(); }).then(function (s) {
    var a = s.agent || {}, ago = a.seen ? Math.round(Date.now() / 1000 - a.seen) : null;
    document.getElementById("status").textContent = (ago === null ? "Kindle: 未接続" : "Kindle: " + (ago < 40 ? "接続中" : ago + " 秒前") + " (" + (a.ip || "") + ")")
      + (s.calibrated ? "" : " / タップ未調整");
    if (s.shot_seq !== seq) { seq = s.shot_seq; img.src = "/kr/screen.png?seq=" + seq; }
  }).catch(function () {});
}
setInterval(tick, 1000); tick();
</script></body></html>
"""


def handle(handler, method: str, path: str, query: str) -> bool:
    """Serve /kr/*. Returns False if the path is not ours."""
    if not (path == "/kr" or path.startswith("/kr/")):
        return False
    app = handler.app
    rem: Remote = app.remote
    q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}

    def body() -> bytes:
        n = int(handler.headers.get("Content-Length") or 0)
        if n > 20_000_000:
            raise ValueError("too large")
        return handler.rfile.read(n) if n else b""

    def send_json(obj, code=200):
        handler._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    # ---- Kindle-facing ----
    if method == "GET" and path == "/kr/poll":
        with rem.lock:
            rem.agent = {"seen": time.time(), "ip": handler.client_address[0], "id": q.get("agent", ""),
                         "v": q.get("v", ""), "get": q.get("get", ""), "post": q.get("post", ""),
                         "batt": q.get("batt", "") if q.get("batt", "").isdigit() else ""}
        lines = rem.take(float(q.get("wait", POLL_WAIT)))
        with rem.lock:
            rem.agent["seen"] = time.time()
        handler._send(200, ("\n".join(lines) + ("\n" if lines else "")).encode(), "text/plain; charset=utf-8")
        return True
    if method == "POST" and path == "/kr/shot":
        rem.put_shot(int(q.get("id", 0)), q, body())
        handler._send(200, b"ok", "text/plain")
        return True
    if method == "POST" and path == "/kr/out":
        rem.put_result(int(q.get("id", 0)), body())
        handler._send(200, b"ok", "text/plain")
        return True
    if method == "GET" and (path.startswith("/kr/ev/") or path.startswith("/kr/script/")):
        parts = path.split("/")  # ["", "kr", "ev", id, seg]
        cid = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        with rem.lock:
            data = rem.payloads.get(cid)
        if isinstance(data, list):
            k = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
            data = data[k] if k < len(data) else None
        if data is None:
            handler._send(404, b"", "text/plain")
        else:
            handler._send(200, data, "application/octet-stream")
        return True
    if method == "GET" and path == "/kr/note":
        # Tiny messages from the agent through a plain GET (used for probing what the device can do).
        with rem.lock:
            rem.notes.append((time.time(), query))
            del rem.notes[:-200]
        handler._send(200, b"ok", "text/plain")
        return True
    if method == "GET" and path == "/kr/agent.sh":
        with open(os.path.join(KINDLE_DIR, "agent.sh"), "rb") as f:
            handler._send(200, f.read().replace(b"\r\n", b"\n"), "text/plain; charset=utf-8")
        return True

    # ---- this PC only ----
    if not handler._is_local() or (method == "POST" and not handler._same_origin()):
        handler._send(403, "この PC からだけ使えます。".encode(), "text/plain; charset=utf-8")
        return True
    if method == "GET" and path == "/kr":
        handler._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        return True
    if method == "GET" and path == "/kr/screen.png":
        with rem.lock:
            png = rem.shot_png
        if png:
            handler._send(200, png, "image/png")
        else:
            handler._send(404, b"no screenshot yet", "text/plain")
        return True
    if method == "GET" and path == "/kr/status":
        send_json(rem.snapshot())
        return True
    if method == "GET" and path == "/kr/result":
        data = rem.wait_result(int(q.get("id", 0)), min(float(q.get("wait", 20)), 120))
        if data is None:
            handler._send(504, b"", "text/plain")
        else:
            handler._send(200, data, "application/octet-stream")
        return True
    if method == "POST" and path == "/kr/do":
        raw = body()
        ctype = handler.headers.get("Content-Type", "")
        if ctype.startswith("application/json"):
            f = json.loads(raw or b"{}")
        else:
            f = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode("utf-8", "replace")).items()}
        try:
            send_json(do_action(rem, f))
        except (ValueError, KeyError) as e:
            send_json({"error": str(e)}, 400)
        return True
    handler._send(404, b"not found", "text/plain")
    return True


def do_action(rem: Remote, f: dict) -> dict:
    action = f.get("action", "")
    delay = int(f.get("delay", 2500))  # e-ink redraws (and menu animations) take ~1-2 s
    if action == "shot":
        return {"id": rem.enqueue(f"shot {int(f.get('delay', 0))}")}
    if action in ("tap", "swipe"):
        dev = rem.cfg.get("touch_dev")
        if not dev:
            raise ValueError("touch device unknown (record a tap first)")
        pts = [(float(f["x"]), float(f["y"]))]
        if action == "swipe":
            x2, y2 = float(f["x2"]), float(f["y2"])
            n = 8
            pts += [(pts[0][0] + (x2 - pts[0][0]) * i / n, pts[0][1] + (y2 - pts[0][1]) * i / n) for i in range(1, n + 1)]
        segs = rem.touch_events(pts, hold_frames=int(f.get("hold", 1)))
        cid = rem.enqueue(f"ev {dev} {len(segs)}", segs)
        out = {"id": cid}
        if str(f.get("shot", "")) in ("1", "true"):
            out["shot_id"] = rem.enqueue(f"shot {delay}")
        return out
    if action == "sh":
        script = str(f.get("script", "")).replace("\r\n", "\n").encode("utf-8")
        return {"id": rem.enqueue("sh", script)}
    if action == "rec":
        return {"id": rem.enqueue(f"rec {int(f.get('secs', 60))}")}
    if action == "update":
        return {"id": rem.enqueue("update")}
    if action == "books":
        return {"id": rem.enqueue("books")}
    if action == "learn":
        # f["id"]: result id of a "rec" command; f["dev"]: which device file in it to use
        data = rem.results.get(int(f["id"]), (0, b""))[1]
        blobs = parse_rec(data)
        dev = f.get("dev") or max(blobs, key=lambda k: len(blobs[k]))
        t = learn_tap(blobs[dev])
        rem.save_cfg({"touch_dev": dev, **{k: t[k] for k in ("down", "move", "up")}})
        return {"touch_dev": dev, "frames": t["frames"], "down": t["down"], "up": t["up"]}
    if action == "config":
        upd = json.loads(f.get("json", "{}"))
        rem.save_cfg(upd)
        return {"ok": True, "cfg": {k: rem.cfg.get(k) for k in upd}}
    raise ValueError(f"unknown action: {action}")


def parse_rec(data: bytes) -> dict[str, bytes]:
    """The agent's "rec" output: for each device, a line '#DEV <path> <nbytes>' then the bytes."""
    out, i = {}, 0
    while i < len(data):
        nl = data.find(b"\n", i)
        if nl < 0:
            break
        head = data[i:nl].decode("ascii", "replace").split()
        i = nl + 1
        if len(head) == 3 and head[0] == "#DEV":
            n = int(head[2])
            out[head[1]] = data[i:i + n]
            i += n
    return out


def deploy(target: str, url: str) -> list[str]:
    """Copy the agent files to a Kindle mounted at `target` (e.g. F:\\)."""
    written = []
    kdir = os.path.join(target, "kremote")
    os.makedirs(kdir, exist_ok=True)
    for name in ("agent.sh", "kremote.conf"):
        with open(os.path.join(KINDLE_DIR, name), "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        with open(os.path.join(kdir, name), "wb") as f:
            f.write(data)
        written.append(os.path.join(kdir, name))
    urls = url.split()
    with open(os.path.join(kdir, "config"), "wb") as f:
        f.write(f'KR_URL="{urls[0]}"\nKR_URLS="{" ".join(urls)}"\n'.encode())
    written.append(os.path.join(kdir, "config"))
    with open(os.path.join(KINDLE_DIR, "RUNME.sh"), "rb") as f:
        data = f.read().replace(b"\r\n", b"\n")
    with open(os.path.join(target, "RUNME.sh"), "wb") as f:
        f.write(data)
    written.append(os.path.join(target, "RUNME.sh"))
    # The standalone dashboard (runs in the Kindle's browser without this PC).
    os.makedirs(os.path.join(target, "kdash"), exist_ok=True)
    for name in os.listdir(os.path.join(KINDLE_DIR, "kdash")):
        with open(os.path.join(KINDLE_DIR, "kdash", name), "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        with open(os.path.join(target, "kdash", name), "wb") as f:
            f.write(data)
        written.append(os.path.join(target, "kdash", name))
    return written


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(prog="python -m kindlecal.remote")
    ap.add_argument("--deploy", metavar="DRIVE", required=True, help="Kindle USB drive root, e.g. F:\\")
    ap.add_argument("--url", required=True, nargs="+",
                    help="this PC's server as the Kindle reaches it, e.g. http://192.168.0.8:8760 (more = fallbacks)")
    a = ap.parse_args()
    for p in deploy(a.deploy, " ".join(u.rstrip("/") for u in a.url)):
        print(p)
