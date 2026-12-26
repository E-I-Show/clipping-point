# 段2の設計で使った、ブラウザ版の測り（2026-12-26）の、ページの中で動く側。web_run.js が、HTMLに埋めて開く。
# 測ること：棚の上限いっぱいを読む時間、キーと指を離した合図の中での、ファイル選択とダウンロード、ドロップが届く所、録画を持つときのメモリと時間。
# 結果は、「X 」で始まるコンソールの行に出す。
import base64
import json
import os
import time
import zlib

import js
import pyxel
from pyodide.ffi import create_proxy, to_js

CAPTURE_S = int(js.window.CAPTURE_S)  # 録画の長さ（秒）。0なら、録画しない
SHELF = ((30_000, 12), (187_000, 12))  # (1本のバイト数, 本数)。後ろが、棚の上限（300万文字）
keep, armed, spent = [], [None], {"sum": 0.0, "count": 0, "last": None}


def log(name, value):
    js.console.log(f"X {name} {json.dumps(value)}")


def listen(target, kind, work, capture=False):
    proxy = create_proxy(work)
    keep.append(proxy)
    target.addEventListener(kind, proxy, to_js({"capture": capture}, dict_converter=js.Object.fromEntries))


chooser = js.document.createElement("input")
chooser.type = "file"


def on_change(event):
    chosen = chooser.files.item(0)
    proxy = create_proxy(lambda buffer: log("file", [chosen.name, chosen.size, zlib.crc32(buffer.to_bytes())]))
    keep.append(proxy)
    chosen.arrayBuffer().then(proxy)


listen(chooser, "change", on_change)


def save_file():
    parts = js.Array.new()
    parts.push(to_js(bytes(range(256)) * 40))
    link = js.document.createElement("a")
    link.href, link.download = js.URL.createObjectURL(js.Blob.new(parts)), "lap one.cpr"
    link.click()


def on_event(kind):
    def work(event):
        log("event", [kind, bool(js.navigator.userActivation.isActive), bool(event.defaultPrevented)])
        if armed[0] == f"open:{kind}":
            armed[0] = None
            chooser.click()
            log("opened_in", kind)
        elif armed[0] == f"save:{kind}":
            armed[0] = None
            save_file()
            log("saved_in", kind)

    return work


for name in ("keydown", "keyup", "touchstart", "touchend", "pointerup", "mouseup"):
    listen(js.window, name, on_event(name), capture=True)
arm = create_proxy(lambda what: armed.__setitem__(0, what))
js.window.arm = arm


def read_shelf():
    store, rows = js.localStorage, []
    for size, count in SHELF:
        store.clear()
        text = base64.b64encode(os.urandom(size)).decode()
        started = time.perf_counter()
        for index in range(count):
            store.setItem(f"k{index}", text)
        written = time.perf_counter()
        for index in range(count):
            blob = base64.b64decode(store.getItem(f"k{index}"))
            zlib.crc32(blob)
            zlib.crc32(blob)
        rows.append({"chars": len(text) * count, "write_ms": round((written - started) * 1000, 1), "read_ms": round((time.perf_counter() - written) * 1000, 1)})
    store.clear()
    return rows


def update():
    now, frame = time.perf_counter(), pyxel.frame_count
    if spent["last"] is not None and 120 < frame <= 780:
        spent["sum"], spent["count"] = spent["sum"] + now - spent["last"], spent["count"] + 1
    spent["last"] = now
    if frame == 30:
        log("shelf", read_shelf())
    if frame == 100:
        log("memory_start", js.wasmBytes())
    if frame == 780:
        log("cycle_ms", round(spent["sum"] / spent["count"] * 1000, 3))
        log("memory_full", js.wasmBytes())
        if CAPTURE_S:
            started = time.perf_counter()
            pyxel.screencast("x.gif", 1)
            log("screencast_ms", round((time.perf_counter() - started) * 1000))
            pyxel.reset_screencast()
            log("memory_reset", js.wasmBytes())
        log("done", True)
    for name in ("dropped_files", "_dropped_files"):
        paths = getattr(pyxel, name, None)
        if paths:
            log("drop", [name, list(paths), [os.path.getsize(path) for path in paths]])
            paths.clear()


def draw():
    pyxel.cls(1)
    for index in range(300):
        pyxel.pset((index * 37 + pyxel.frame_count * 3) % 320, (index * 53 + pyxel.frame_count) % 240, index % 16)
    pyxel.rect(pyxel.frame_count % 300, 50, 40, 40, 8)


pyxel.init(320, 240, fps=60, capture_sec=CAPTURE_S, capture_scale=1)
log("ready", CAPTURE_S)
pyxel.run(update, draw)
