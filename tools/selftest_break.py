"""道具と検査をわざと壊して、落ちることを確かめる。

  python3 tools/selftest_break.py [--only 名前の頭] [--jobs N] [--part I/N]
  python3 tools/selftest_break.py --plant-only [--only 名前の頭] [--part I/N]     壊す所が当たるかだけを見る（数秒。全体の検証の手順 selftest-plants）

件ごとに、要るファイルだけを out/selftest/ の下へ一時に複製し、複製の上で1か所壊し、
複製の中の道具を1本回して、終了コードと最後の1行の語を期待と比べる。作業ツリーは書き換えない。
時間に頼らない件（絞った test、check、画面なしの run、tour、export など）は、同時に N 件ずつ回す（既定は tools/budgets.json の selftest_jobs）。
時間に頼る件（ブラウザ版の煙テスト、本番と同じ経路の run、音の回帰、全体の検証、全部のテスト。is_timed()）は、その後に、1件ずつ回す
（並列に回すと、毎秒の回数や、処理時間の線や、録れる音が揺れ、全部のテストは時間切れになる）。件は、どれも自分の複製の中だけを書くので、
同時に回しても、取り合わない。
壊したのに落ちない件（終了コードが違う、落ちた理由が違う）が1つでもあれば1。
壊さない件（control）は0で通ること。何でも落とす道具になっていないことの確かめ。
終了コード：0＝全件が期待どおり、1＝期待と違う件がある、2＝壊す所が見つからず回せない件がある・件が0。
--plant-only は、道具を回さない。複製を1つだけ作り、全部の件の壊し方を順に当てて、1件ごとに、触った所を元へ戻す。当たらない件は、
全部並べて2（コードを直して、壊す所の文字が古くなったことを、全件を回す前に見つけるため）。
--part I/N は、--only で選んだ後の件を N 個に分けた、I 番目だけを回す（全件が、背景で回せる上限の2時間を超えることがあるため）。
分け方は take_part()。1番目から N 番目までを、同じコードの上で全部回すと、分けないときと同じ件になる（間に件を足すか消すと、並びがずれて、どの番号でも
回らない件が出る。直しは、全部の番号を回し終えてから入れるか、1番目から回し直す）。最後の1行の終わりに part= と all_cases=（分ける前の件数）を足し、
結果のファイルは break_results_1of2.json の形の名にする。
期待と違った件と、壊す所が当たらなかった件の名は、最後の1行のすぐ前に、1行で全部出す。
期待の語の中の件数（steps=、scenarios=、checks=、commands=）は、数字を直に書かず、道具の側の数から組み立てる（下の「件数」）。
道具か検査の決まりに触れた区切りと、段の仕上げで回す。新しい検査を足したら、ここに壊す件を足す。
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import audio_reference
import data_reference
import data_versions
import drive
import fingerprint
import flow_scenarios
import frame_rate
import input_reference
import scene_reference
import screen_check
import tour as tour_tool
import verify
import web_smoke
from _common import FAIL, INCOMPLETE, OK, OUT, ROOT, child_env, finish, load_budgets, run

from cp_core import profile, storage  # noqa: E402 - cp_core への道は、input_reference が足す

PY = sys.executable
SCRATCH = OUT / "selftest"
# 複製するもの。道具、テスト、見張りが読むファイルの全部。足りなければ control の件が落ちる。
# testpacks（試験用データ）が無いと、複製の中で、規則ファイルの当て先（testpacks/**）が空振りし、run --pack が2になる。
# spikes/track の2つは、アカネ・ショートの表を、設計時の試作と照らすテスト（tests/test_track.py）が読む。
COPY_ITEMS = (
    "clipping_point", "tools", "tests", "testpacks", ".claude/rules", ".claude/agents", ".claude/settings.json", "docs/canon", "docs/handoff.md",
    "spikes/track/track.py", "spikes/track/akane_short.json", "CLAUDE.md", "pytest.ini",
)
CASE_TIMEOUT_S = 600  # 1件の時間切れ（秒）。いちばん長い件（verify --all。ブラウザ版の煙テストの全部を含む）で約230〜300秒

RUNTIME_CACHE = ".cache"  # ランタイムの写しの置き場。複製には、ここへのリンクだけを置く（中身は書き換えない）

APP_PY = "clipping_point/cp_app/app.py"
BRIDGE_PY = "clipping_point/cp_app/web_bridge.py"
WEBRUN_JS = "tools/web/webrun.js"
SUMS = "tools/web/SHA256SUMS"
SIM_PY = "clipping_point/cp_core/sim.py"
GATE_PY = "clipping_point/cp_core/fixed_loop.py"
CANVAS_PY = "clipping_point/cp_ui/canvas.py"
UI_RULE = ".claude/rules/ui.md"
FRAME_PY = "clipping_point/cp_core/input_frame.py"
SCRIPT_PY = "clipping_point/cp_core/input_script.py"
PYXEL_INPUT_PY = "clipping_point/cp_app/input_pyxel.py"
WEB_INPUT_PY = "clipping_point/cp_app/input_web.py"
TRACE_PY = "clipping_point/cp_app/input_trace.py"
BUDGETS_JSON = "tools/budgets.json"
SMOKE_SCRIPT_JSON = "tools/input_script_smoke.json"  # 10個のボタンの台本（web-smoke の筋書き script）
WORLD_SCRIPT_JSON = "tools/input_script_world.json"  # 世界用の台本（run の既定と、指紋の筋書き script_120）
SCREENS_PY = "clipping_point/cp_ui/screens.py"
FIXTURES_PY = "clipping_point/cp_ui/fixtures.py"
FLOW_PY = "clipping_point/cp_core/flow.py"
EXECUTE_PY = "clipping_point/cp_app/canvas_pyxel.py"
TOUR_APP_PY = "clipping_point/cp_app/tour.py"
TOUR_TOOL_PY = "tools/tour.py"
STORAGE_PY = "clipping_point/cp_core/storage.py"
PROFILE_PY = "clipping_point/cp_core/profile.py"
RNG_PY = "clipping_point/cp_core/rng.py"
FILE_STORAGE_PY = "clipping_point/cp_app/storage_file.py"
WEB_STORAGE_PY = "clipping_point/cp_app/storage_web.py"
SELECT_PY = "clipping_point/cp_app/storage_select.py"
RUN_TOOL_PY = "tools/run.py"
FRAME_RATE_PY = "tools/frame_rate.py"
FINGERPRINT_JSON = fingerprint.FINGERPRINT_SNAPSHOT  # 指紋の写し
SCHEMA_JSON = fingerprint.SCHEMA_SNAPSHOT  # 保存する項目の一覧の写し
SKIP_ALL_HOOK = (
    "\n\ndef pytest_collection_modifyitems(items):\n    import pytest\n\n"
    "    for item in items:\n        item.add_marker(pytest.mark.skip(reason='planted'))\n"
)
# 前回の実行が残した、合格の形の結果ファイル。道具が古い結果を読んで合格にしないことの確かめに置く。
STALE_JUNIT = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites>'
    '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="999"></testsuite></testsuites>\n'
)
# 前回の実行が残した、合格の形の、3Dの絵の判定の値（結果の scene）。読まれたら合格になる形（パレットは、道具が、いまの定義データから
# 自分で読んだ32色。柱と印は、正しい側）。
STALE_SCENE = {
    "view": "chase", "sky": 22000, "track": 43000, "car": 5000, "paints": {"red": 1500, "yellow": 0, "silver": 0, "blue": 0},
    "ink_inside": 20000, "ink_outside": 0, "stale": 0, "stale_ticks": 1,
    "probes": {
        "pillar_left": {"pixels": 229, "x10": 1138}, "pillar_right": {"pixels": 211, "x10": 2052},
        "mark_right": {"pixels": 292, "x10": 2111}, "mark_nose": {"pixels": 132, "x10": 1595},
    },
    "palette": scene_reference.expected_palette()[0], "digest": 1,
}
# 同じく、バンパーの見本の値（車の画素も、模型の右の印の画素も、0）。
STALE_BUMPER_SCENE = {
    **STALE_SCENE, "view": "bumper", "car": 0, "paints": dict.fromkeys(STALE_SCENE["paints"], 0), "probes": {**STALE_SCENE["probes"], "mark_right": {"pixels": 0, "x10": 0}},
}
# 場面が見せている車とコース（世界の id と照らす）と、三角形の最大。
STALE_SCENE_STATS = {"car": input_reference.CAR_ID, "track": input_reference.TRACK_ID, "triangles_drawn": 1800, "triangles_max": 1800, "data_ms": 90.0}
# いまの結果の形に合わせる（入力の出どころ、入力アダプタと直読みを呼んだ回数、種と乱数の流れの状態つきの世界の要約、3Dの絵の判定の値、
# 鳴らした音の数、開いているリプレイ（無い）、保存の往復、定義データ）。読まれたら合格になる形。保存の往復が残したファイル（STALE_SAVES）も、一緒に置く。
STALE_LISTENER = audio_reference.Listener()
STALE_FIELDS = {
    "ticks": 120, "renders": 60,
    "sim": input_reference.sim_summary(input_reference.load_script(input_reference.WORLD_SCRIPT)[1], 120, listener=STALE_LISTENER), "audio": STALE_LISTENER.report(),
    "screen": "race", "held_ticks": 0, "recoveries": 0, "replay": None, "replay_ticks": 0, "scene_stats": STALE_SCENE_STATS,
    "scene": STALE_SCENE, "screen_diff": 0, "driver": "flip", "start": input_reference.tool_start().as_value(),
    "input_source": "script", "adapter_reads": 0, "direct_reads": 0,
    "storage": {"backend": "file", "ok": True, "notice": "", "detail": ""},
}
# 定義データの件数は、道具が自分で数えた値（いまの定義データで、読まれたら合格になる値）。
STALE_DATA = {"tables": data_reference.expected_tables()[0], "warnings": 0, "pack": None, "namespace": "main"}
STALE_RESULT = json.dumps({**STALE_FIELDS, "data": STALE_DATA}) + "\n"
# 試験用データ（extreme）を重ねて回した形の、前回の結果。
STALE_PACK_DATA = {"tables": data_reference.expected_tables("extreme")[0], "warnings": 0, "pack": "extreme", "namespace": "pack_extreme"}
STALE_PACK_RESULT = json.dumps({**STALE_FIELDS, "data": STALE_PACK_DATA}) + "\n"
# 前回の実行が残した、保存の往復の値（封筒つき。鍵ごとに1つ）。置き場は、run が out/run/saves（下の STALE_SAVES）、ブラウザ版が localStorage。
STALE_ROUND_TRIP = {key.name: storage.wrap(profile.encode(sample), key.version) for key, sample in profile.SELFCHECK_SAMPLES}
EXIT_0_TEST = "import os\n\n\ndef test_zz_exit():\n    os._exit(0)\n"
# 前回の実行が残した、合格の形の、ブラウザの実行役の結果（240 tickの probe。入力アダプタから、何も押していない入力を読んだ形）。
STALE_WEB_RESULT = {
    "ticks": 240, "renders": 120, "sim": input_reference.sim_summary(None, 240), "platform": "emscripten", "python": "3.14.2",
    "start": input_reference.tool_start().as_value(), "input_source": "adapter", "adapter_reads": 240, "direct_reads": 240, "warmup_ticks": 60,
    # draw() の呼び出しごとの記し（慣らしの後から、最後のtickの前の周期まで）は、抜けも食い違いも無い形。実描画の数は、下の回数と合う。
    "perf": {
        "updates": 180, "renders": 90, "updates_per_s": 60.0, "renders_per_s": 30.0, "update_ms_p95": 0.1, "render_ms_p95": 0.2,
        "with_warmup": {"updates": 240, "renders": 120}, "cycles": frame_rate.steady_cycles(61, 239),
    },
    "storage": {"backend": "localstorage", "ok": True, "notice": "", "detail": ""},
    "data": STALE_DATA,
    "screen": "race", "held_ticks": 0, "recoveries": 0, "replay": None, "replay_ticks": 0,
    "scene": STALE_SCENE,
    "scene_stats": STALE_SCENE_STATS,
}
STALE_WEB_PAGE = json.dumps({
    "htmlSha256": "", "failures": [], "clickedAt": 3500, "untilAt": 7000, "state": {"initialized": True}, "canvas": {"ink": 35000, "colors": 19},
    "console": [
        {"t": 7000, "type": "log", "text": "CP_PROBE_RESULT " + json.dumps(STALE_WEB_RESULT)},
        {"t": 7000, "type": "log", "text": "CP_PROBE_DONE"},
    ],
    "localStorage": {
        "prefix": "clippingpoint/", "error": None,
        "entries": {f"clippingpoint/selfcheck.{name}": base64.b64encode(blob).decode("ascii") for name, blob in STALE_ROUND_TRIP.items()},
    },
}) + "\n"


def snapshot_with_another_environment() -> str:
    """指紋の写しの、環境の値（Pythonの版と、数学関数の試し値の1つ）だけを変えたもの。写しが読めなければ、空の文字列。

    変える試し値は cos。指紋のテストが、自分で置き換える試し値（sin）とは別の関数にする。同じ関数だと、テストが、
    指紋の写しの環境の値に頼っていても（指紋の写しといまの環境で、ほかの試し値が違うと落ちる形でも）、壊さない件では見えない。
    """
    try:
        data = json.loads((ROOT / FINGERPRINT_JSON).read_text(encoding="utf-8"))
        data["environment"]["python"] = "0.0.0"
        data["environment"]["math"]["cos"] = "0" * 16
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


OTHER_ENVIRONMENT_SNAPSHOT = snapshot_with_another_environment()


SCENE_SHOT_VIEWS, _, SCENE_FILE_HEAD = tour_tool.load_scene_plan()  # 巡回の、3Dの絵の見本の {名: 視点の名} と、画像の名の頭


def stale_tour_result() -> str:
    """前回の実行が残した、合格の形の、巡回の結果ファイル。命令の数は、いまの画面と見本データから数える（読まれたら合格になる形）。

    3Dの絵の件（scenes）も、いまの見本の名と視点で、合格の形の値を入れる。
    """
    names, variants, compose, _ = screen_check.load_ui()
    shots = []
    for screen, variant in screen_check.plan(names, variants):
        canvas, _ = screen_check.build_canvas(compose, screen, variant)
        count = len(canvas.commands) if canvas is not None else 0
        shots.append({
            "screen": screen, "variant": variant, "file": f"{screen}_{variant}.png", "commands": count, "checked": count,
            "margin_ink": 0, "screen_ink": 5000, "command_problems": [], "violations": [], "check_ms": 1.0,
        })
    scenes = [
        {
            "name": name, "file": f"{SCENE_FILE_HEAD}{name}.png", "x_mm": 0, "z_mm": 0, "heading_mrad": 0,
            "scene": {**(STALE_BUMPER_SCENE if view == "bumper" else STALE_SCENE), "ink_inside": 0},
        }
        for name, view in SCENE_SHOT_VIEWS.items()
    ]
    return json.dumps({"shots": shots, "scenes": scenes, "margin": 16, "scale": 2, "wall_s": 0.1}) + "\n"


def command_kinds() -> Counter:
    """全部の画面 × 変種の、描画命令の数を、種類ごとに数えたもの（実行の側を壊した件の、問題の数）。flat_line は、線のうち、高さが1画素のもの
    （横の線。下へ1画素ずらすと、矩形の内に、画素が1つも残らない）。hud は、命令の数でなく、HUDのある絵の枚数（走行と、HUDを出したリプレイ。重ねた組も）。

    1つも無い種類は0。種類を1つ捨てる壊し方をした複製でも、このファイルは読み込まれる（テスト `test_selftest_tool.py`）。引いて例外になると、
    その件は、狙ったテストでなく、読み込みの失敗で落ちる。
    """
    names, variants, compose, _ = screen_check.load_ui()
    counts = Counter()
    for screen, variant in screen_check.plan(names, variants):
        canvas, _ = screen_check.build_canvas(compose, screen, variant)
        commands = canvas.commands if canvas is not None else ()
        counts.update(command.kind for command in commands)
        counts.update("flat_line" for command in commands if command.kind == "line" and command.bounds[3] == 1)
        counts["hud"] += canvas is not None and any(box.name == "times" for box in canvas.boxes)
    return counts


def blank_png(width: int, height: int) -> bytes:
    """黒1色の、本物のPNG。前回の実行が残した画像の代わりに置く。"""
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    rows = (b"\x00" + b"\x00" * width) * height  # 行ごとに、フィルターの種類（0）と、8ビットの灰色の画素
    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


STALE_TOUR_RESULT = stale_tour_result()
STALE_TOUR_PNG = blank_png(640, 480)


# --- 壊し方 ---
def rep(path, old, new):
    """old（ちょうど1か所にあること）を new に置き換える。"""
    return ("replace", path, old, new)


def app(path, text):
    """末尾に足す。"""
    return ("append", path, text)


def add(path, text):
    """新しいファイルを置く。"""
    return ("write", path, text)


def add_bytes(path, data):
    """新しいファイルを、バイト列のまま置く（画像など）。"""
    return ("write_bytes", path, data)


def rm(path):
    return ("delete", path)


def rm_tree(path):
    """ディレクトリを、中身ごと消す（ディレクトリであること）。"""
    return ("delete_tree", path)


def rm_glob(pattern):
    """当たるファイルを全部消す（1つ以上当たること）。"""
    return ("delete_glob", pattern)


def drop_line(path, needle):
    """needle を含む行（ちょうど1行あること）を消す。"""
    return ("drop_line", path, needle)


def first_char(path):
    """頭の1文字を別の文字に変える。"""
    return ("first_char", path)


def tool(name, *args):
    return [PY, f"tools/{name}.py", *args]


STALE_SAVES = [add_bytes(f"out/run/saves/selfcheck.{name}.sav", blob) for name, blob in STALE_ROUND_TRIP.items()]
CHECK, TEST, RUN, RUN_RT, EXPORT = tool("check"), tool("test"), tool("run"), tool("run", "--realtime"), tool("export")
# テストを1件、集められない名前に変える。件数だけが1つ減る。
# テストのファイルを丸ごと消す形にしない（規則ファイルの当て先の空振りが先に落ちて、件数の下限まで届かない）。
FEWER_TESTS = rep("tests/test_sim.py", "def test_sim_starts_at_tick_zero():", "def no_longer_collected():")
IN_UPDATE = "        self.flow.step(frame)\n"
IN_DRAW = "        if self.gate.should_render(gate_ms):\n"
GATE_TIME = "        gate_ms = time.perf_counter() * 1000.0\n"  # 間引きの判定へ渡す時刻を読む所
PRESENT = "        pyxel.blt(0, 0, self.back, 0, 0, SCREEN_W, SCREEN_H)\n"
EXECUTE = "        execute(picture.commands, self.back)\n"
QUIT_EARLY = IN_UPDATE + "        if self.ticks == 5:\n            pyxel.quit()\n"
# ブラウザ版の煙テスト。probe の件は、慣らしの60 tickの後に180 tick（3秒）だけ測って、件の時間を縮める。
WEB, WEB_SHIPPED = tool("web_smoke"), tool("web_smoke", "--only", "shipped")
WEB_PROBE = tool("web_smoke", "--only", "probe", "--ticks", "240")
VERIFY_ALL = tool("verify", "--all")
FETCH_CHECK = tool("web/fetch_runtime", "--check")
ONLY_ON_WEB = "        if sys.platform == 'emscripten' and self.ticks == 5:\n"
HANG_ON_WEB = ONLY_ON_WEB + "            while True:\n                pass\n"  # ブラウザ版でだけ、抜けないループに入る


def busy_on_web(ms: int, indent: str = "        ") -> str:
    """ブラウザ版でだけ、ms ミリ秒の空回しをする文。"""
    return (
        f"{indent}if sys.platform == 'emscripten':\n{indent}    busy_until = time.perf_counter() + {ms / 1000}\n"
        f"{indent}    while time.perf_counter() < busy_until:\n{indent}        pass\n"
    )


FETCH_OUTSIDE = "\nif sys.platform == 'emscripten':\n    import js\n\n    js.fetch('https://example.com/ping')\n"
RENDER_HEAD = "        canvas = Canvas()\n"  # 実描画の中の、2Dの画面を組み立てる所（picture()）
METER_RENDER = "                self.meter.on_render(started_s, ended_s, self.flow.screen)\n"
DRAW_ENDED = "            ended_s = time.perf_counter()\n"  # draw() の中の、実描画の終わりの時刻を読む所（update() の同じ文は、字下げが浅い）
# 実描画のある周期を、実描画の始まりから31 msたつまで、空回しで延ばす（ブラウザ版でだけ。終わりの時刻を読んだ後に置くので、
# 測る区間の外。更新と実描画の時間の線には掛からない）。実描画が何 ms でも、周期は約31 msで一定。間引きの実時間の決まり（30 ms）より
# 長くする：次の呼び出しは、空回しが終わるとすぐ来ることがあり、20 msでは、速い環境で約25 ms後に来て、30 msに届かず、時刻を渡さなくても
# 差が出なかった（段1の終わりの全件で見逃した。実測で8回のうち7回。31 msなら、次の呼び出しは約36 ms後で、環境の速さに頼らない）。
# 重くしただけなら、判断は決まりのとおり（作り物の周期の列で見る。tests/test_fixed_loop.py。31 msでも、時刻を渡せば、食い違いは0件）。
# 重くするのは、実描画の8回に1回だけ。毎回重くすると、環境が遅い回に、どの呼び出しにも更新が2回以上入り、tickの決まりだけで足りて、
# 実時間を渡さなくても差が出ない（実測：食い違いが61件の回と、0件の回があった）。軽い周期の後の1回だけが遅れれば、遅れは1つ後の
# 呼び出しで知らされるので、30 ms以上たっていて、更新が1回だけの呼び出しが、必ずできる。
HEAVY_FRAME = DRAW_ENDED + (
    "            if sys.platform == 'emscripten' and self.renders % 8 == 0:\n"
    "                while time.perf_counter() < started_s + 0.031:\n"
    "                    pass\n"
)
# 入力の土台。台本を渡す筋書きと、偽のコントローラーの筋書きは、1本ずつ回す（偽のコントローラーの予定の区間の長さは縮めない）。
WEB_SCRIPT, WEB_PAD = tool("web_smoke", "--only", "script"), tool("web_smoke", "--only", "gamepad")
FROM_SCRIPT = "            return self.script.frame_at(self.ticks)\n"  # 台本から入力フレームを作る所
SCRIPT_BY_THE_WORLD_TICK = rep(APP_PY, FROM_SCRIPT, FROM_SCRIPT.replace("self.ticks", "self.ticks if self.flow.session is None else self.flow.session.tick"))
FROM_ADAPTER = "        return self.adapter.read(self.js is not None, direct, pedals, swipe)\n"  # 入力アダプタから作る所
DIRECT_READ = "self.triggers.read()\n"  # 直読みを、余分に1度呼ぶ文
# 道具が、台本を相対パスで渡す。パスは、アプリの作業ディレクトリ（out/run）から見て実在する形にする。
# 実在しないパスだと、アプリの絶対パスの検査が無くても、ファイルが見つからずに同じ落ち方になり、検査の有無を見分けられない。
RELATIVE_SCRIPT = rep("tools/run.py", '        env["CP_SMOKE_SCRIPT"] = str(script_path)\n', f'        env["CP_SMOKE_SCRIPT"] = "../../{WORLD_SCRIPT_JSON}"\n')
ABS_SCRIPT_CHECK = "        if not os.path.isabs(script_path):\n"  # アプリの、台本の絶対パスの検査
# 開発用の表示 debug の、表示用の値へ、入力フレームと、車の値を入れる所。
DEBUG_VALUES = "            tick=session.tick, renders=self.renders, frame=self.frame, car=car_view(session),\n"
# 走行の画面（HUD）を、debug に差し替える所（出す設定のときの、条件の中）。
DEBUG_IN_PLACE = "            views = tuple((SCREEN_DEBUG, self.debug_view(self.flow.session)) if name == SCREEN_RACE else (name, view) for name, view in views)\n"
DEBUG_BY_DEFAULT = "        self.show_debug = False  #"  # 走行の画面に出すものの、始まりの値（HUD）
DEBUG_TOGGLE = "            self.show_debug = not self.show_debug\n"  # F2 で、替える所
DEBUG_VIEW_HEAD = "        return DebugView(\n"  # アプリが、debug の値を作る所
# アプリが、画面の状態を作る所。
MAKE_FLOW = "        self.flow = Flow(data, replace(saved, notice=selected.notice or saved.notice), profile.Keeper(store, saved).keep, start)\n"
STEER_AXIS_READ = "steer_analog = _clamp(-btnv(self._steer_axis) / AXIS_MAX, -1.0, 1.0)"
DIRECT_ANALOG = "            throttle_analog, brake_analog = _clamp(float(right), 0.0, 1.0), _clamp(float(left), 0.0, 1.0)\n"
# 直読みができたtickにも、Pyxel経由の2値のトリガーをデジタル値へ入れる。
DIRECT_PLUS_DIGITAL = (
    DIRECT_ANALOG
    + "            throttle_digital = 1 if throttle_digital or btnv(self._throttle_axis) > 0 else 0\n"
    + "            brake_digital = 1 if brake_digital or btnv(self._brake_axis) > 0 else 0\n"
)
SKIP_EMPTY_SLOT = "        if is_empty_slot(pad):\n            continue\n"
INT_TO_FLOAT = "    if type(value) is int:\n        value = float(value)\n"  # アナログ値の整数を、小数に直す所
# はみ出しの検査と巡回。
SCREEN, TOUR = tool("screen_check"), tool("tour")
TICK_TEXT = 'f"TICK {view.tick}"'  # debug の、tick の文字
RENDER_TEXT = 'f"RENDER {view.renders}"'  # debug の、実描画の回数の文字
TITLE_TEXT = "canvas.text(4, 3, text, COL_TEXT)"  # 題の帯の文字
UNDER_BAR = "canvas.line(0, 12, SCREEN_W - 1, 12, COL_EDGE)"  # 帯の下の線
SCREEN_HEAD = "    # --- 上の帯 ---\n    _heading(canvas, TITLE)\n"  # debug の組み立ての頭
HEADED = ("title", "select", "options", "result", "debug")  # 題の帯のある画面（画面の登録の順）
HEADED_WORDS = ",".join(f"{screen}/{variant}" for screen in HEADED for variant in ("typical", "extreme"))  # 題の帯を壊したときに、落ちる件の名の並び
# 文字を、囲み（status。x=2〜63）より長くする。ふつうの値でも、極端な値でも、16字（x=4〜66）で、右へ3ピクセルはみ出す。
# 右隣の囲み（perf）の文字は x=72 から。16字なら、隣の文字とは重ならない（出るのは、囲みの外、の1種類だけ）。
TEXT_TOO_LONG = rep(SCREENS_PY, TICK_TEXT, 'f"TICK {view.tick:011d}"')
# 極端な値のときだけ、はみ出す。ふつうの値（RENDER NO 60。12字）は、囲みの内に収まる。極端な値（RENDER NO 9999999。17字で x=4〜70）は、
# 囲みの外へ出るが、右隣の囲みの文字（x=72 から）とは、重ならない。
TEXT_TOO_LONG_WHEN_EXTREME = rep(SCREENS_PY, RENDER_TEXT, 'f"RENDER NO {view.renders}"')
TEXT_OFF_SCREEN = rep(SCREENS_PY, TITLE_TEXT, TITLE_TEXT.replace("(4, 3,", "(300, 3,"))
TEXT_NOT_ASCII = rep(SCREENS_PY, TICK_TEXT, 'f"ティック {view.tick}"')
NO_VARIANTS = rep(FIXTURES_PY, 'VARIANTS = ("typical", "extreme")', "VARIANTS = ()")
# 見本データに無い画面を、画面の登録に足す。
SCREEN_WITHOUT_FIXTURES = app(SCREENS_PY, '\nSCREENS["extra"] = build_debug\n')
# 文字の幅の計算を、小さく間違える。ためた命令だけを調べる検査（screen_check）は通り、実物の画素と照らす巡回が拾う。
FONT_TOO_NARROW = rep(CANVAS_PY, "FONT_W, FONT_H = 4, 6", "FONT_W, FONT_H = 3, 6")
EXEC_TEXT = "            target.text(command.x + ox, command.y + oy, command.text, command.col)\n"
EXEC_RECTB = "target.rectb(command.x + ox, command.y + oy, command.w, command.h, command.col)"
EXEC_LINE = "target.line(command.x1 + ox, command.y1 + oy, command.x2 + ox, command.y2 + oy, command.col)"
TOUR_VARIANTS = "        for variant in fixtures.VARIANTS:\n"  # 巡回が、変種を順に回す所
TOUR_COMMANDS = "    for index, command in enumerate(commands):\n"  # 巡回が、命令を1つずつ照らす所
TOUR_DRAW_WHOLE = "    execute(commands, whole, MARGIN, MARGIN)\n"  # 巡回が、全体の絵を描く所
TOUR_SAVE = "    shot.save(path, SHOT_SCALE)\n"  # 巡回が、画像を保存する所
TOUR_READY = "    check_reader(single)\n"  # 巡回が、Pyxelを始めた後、画面を回す前
TOUR_ENV = "    env = child_env(CP_TOUR=result_path, CP_TOUR_DIR=WORK)\n"  # 道具が、巡回の口の環境変数を渡す所
TOUR_RELATIVE_RESULT = rep(TOUR_TOOL_PY, TOUR_ENV, TOUR_ENV.replace("CP_TOUR=result_path", 'CP_TOUR="result.json"'))
TOUR_BOTH_SWITCHES = rep(TOUR_TOOL_PY, TOUR_ENV, TOUR_ENV.replace("CP_TOUR_DIR=WORK", "CP_TOUR_DIR=WORK, CP_SMOKE=result_path"))
TOUR_CLEAR_WHOLE = "    whole.cls(COL_BACK)\n"  # 巡回が、全体の絵を、描く前に消す所
TOUR_BUILD = "fixtures.compose(screen, variant)"  # 巡回が、見本データで、画面を組み立てる所
TOUR_WRITE_RESULT = "        json.dump(result, f, indent=1, sort_keys=True)\n"  # 巡回が、結果ファイルの中身を書く所
RENDER_TEXT_AT = 'canvas.text(4, 25, f"RENDER {view.renders}", COL_TEXT)'  # debug の、実描画の回数の文字を置く所（tick の文字は、その上の (4, 17)）
BAR_RECT = "canvas.rect(0, 0, SCREEN_W, 12, COL_BAR)"  # 題の帯
STATUS_BOX = '    with canvas.box("status", 2, 15, 62, 17):\n'  # debug の、状態の2行の囲み
SCREEN_DEF = "def build_debug(canvas: Canvas, view: DebugView) -> None:\n"
# 画面の組み立てのモジュールに、構文の誤りを入れる（行末の「:」を落とす）。道具は、画面の登録を読み込めない。
SCREENS_SYNTAX_ERROR = rep(SCREENS_PY, SCREEN_DEF, SCREEN_DEF.replace(" -> None:\n", " -> None\n"))
# 保存と決定性の土台。
FINGERPRINT = tool("fingerprint")
# 指紋のテストだけに絞る。絞らないと、定数を数字で固定している入力フレームのテストが先に落ちて、指紋のテストが効いているかを見られない。
TEST_FINGERPRINT = tool("test", "-k", "fingerprint")
TEST_FRAME_RATE = tool("test", "-k", "frame_rate")  # 毎秒の回数の判定のテスト
# この道具（tools/selftest_break.py）の、件の回し方のテストだけを回す。壊す所は、時間に頼る件の判定と、件の分け方。
SELFTEST_PY = "tools/selftest_break.py"
TEST_TOOL_PY = "tools/test.py"
TEST_SELFTEST_TOOL = tool("test", "-k", "selftest_tool")
PLANT_ONLY = tool("selftest_break", "--plant-only")  # 壊す所が当たるかだけを、全部の件について見る（複製の中で、もう1度複製する）
SELFTEST_IS_TIMED = '    return any(name in words for name in ("web_smoke.py", "audio_check.py", "verify.py")) or "--realtime" in words\n'
SELFTEST_WHOLE_TEST = '    if "test.py" in words and "-k" not in words:\n        return True\n'
SELFTEST_SPLIT = "    return [case for case in cases if not is_timed(case[2])], [case for case in cases if is_timed(case[2])]\n"
SELFTEST_PART = "    taken = {case[0] for group in split_cases(cases) for case in group[index - 1::count]}\n"  # 件を分けて取る所（--part）
SELFTEST_MISSED = "    if missed:\n"  # 外れた件の名を、1行で出す所
SELFTEST_KEPT_LINE = '        "last_line": line[:300] if verdict == VERDICT_OK else line,\n'
SELFTEST_SHOWN_LINE = '    line = row["last_line"][:150] if row["verdict"] == VERDICT_OK else row["last_line"]\n'
# ハッシュの種を変えた別プロセスどうしを比べるテストだけに絞る（指紋の写しと比べるテストを入れない。集合の順に頼ったことだけで落ちる形にする）。
TEST_HASH_SEED = tool("test", "-k", "fingerprint and hash_seed")
# 保存する項目の一覧の写しのテスト1件だけに絞る。絞らないと、設定の項目と既定値を、数字と文字で固定しているテストが先に落ちて、
# 一覧の写しのテストが効いているかを見られない。
TEST_SCHEMA_SNAPSHOT = tool("test", "-k", "saved_item_list_matches_the_snapshot")
# 退避の途中で、容量超過でない失敗が出る道のテストだけに絞る（ほかのテストは、読み込みが捕まえる型を狭めても通る）。
TEST_SET_ASIDE_MIDWAY = tool("test", "-k", "set_aside_fails_midway")
WEB_BLOCKED = tool("web_smoke", "--only", "storage_blocked")
CHECKSUM_CHECK = "    if zlib.crc32(blob[:ENVELOPE.size + length]) != checksum:\n"  # 封筒のチェックサムを見る所
NEWER_GUARD = "            if existing_version is not None and existing_version > version:\n"  # put の、新しい形式バージョンを上書きしない守り
FILE_WRITE = "                f.write(data)  # 全部を、1度に書く\n"  # ファイルの保存先が、一時ファイルへ書く所
TO_PLAIN = 'item.metadata["rule"].dump(getattr(value, item.name)) for item in saved_items(type(value))}\n'  # 保存する値を、保存の本体の辞書にする所
LAST_SETTING = "    race_serial: int = _item(Whole(0), default=0)  # レースの通し番号\n"  # 設定の、最後の項目
ONE_MORE_SETTING = LAST_SETTING + "    hud_visible: bool = _item(YesNo(), default=True)\n"  # 設定に、項目を1つ足す
LOAD_NEWER = "        return Loaded(default, NOTICE_NEWER_VERSION, False)\n"  # 読み込みが、新しい形式バージョンを、触れずに返す所
LOAD_UNREADABLE = "    except StorageError:\n        return Loaded(default, NOTICE_BACKEND_UNREADABLE, False)\n"  # 読み込みが、保存先の例外を捕まえる所
SELFCHECK_STORE = "        store = SaveStore(backend, SELFCHECK_NAMESPACE)\n"  # 保存の往復の、名前空間
WEB_READ = "            return base64.b64decode(value, validate=True)\n"  # localStorage の保存先が、読んだ値を開ける所
WEB_NOT_BASE64 = '            return value.encode("utf-8", "surrogatepass")\n'  # base64 として読めない値を、バイト列で返す所
PROBE_TOUCH = (  # 試し書きが、localStorage に触れたときの例外を捕まえる所
    "        except Exception as exc:  # noqa: BLE001 - 触れると例外になる文書、localStorage が無いブラウザ\n"
    "            return PROBE_UNAVAILABLE, describe(exc)\n"
)
PROBE_CALL = "        state, _ = backend.probe()\n"  # 保存先を選ぶ所の、試し書き
FALLBACK = "            return Selected(MemoryBackend(), BACKEND_MEMORY, NOTICE_MEMORY_FALLBACK)\n"  # メモリへ切り替える所
SAVE_DIR_READ = '    directory = env.get(SAVE_DIR_ENV, "")\n'  # デスクトップ版が、保存のファイルの置き場を読む所
SELFCHECK_CALL = "profile.selfcheck(selected.backend) if self.checked else None"  # アプリが、保存の往復を回す所（検証の口があるときだけ）
SAVE_DIR_ENV_ARG = "**{storage_select.SAVE_DIR_ENV: save_dir})"  # 道具 run が、置き場を絶対パスで渡す所
HELD_BITS = "        button_bits(frame.held),\n"  # 入力の量子化の、押しているボタンのビット
# 押しているボタンを、ビットの和でなく、名の集合を回した順の番号の列（16進の桁）で返す。2個以上を押していると、回した順で値が変わる。
HELD_IN_SET_ORDER = "        sum(BUTTONS.index(name) * 16 ** place for place, name in enumerate(frame.held)),\n"
NO_NOTICE_IN_VIEW = rep(APP_PY, MAKE_FLOW, MAKE_FLOW.replace("selected.notice or saved.notice", '""'))  # 知らせを、画面の状態へ渡さない
# 世界の式を変える（入力の要約値へ入れる、入力フレームの量子化。どのtickの値も変わる）。畳み込みの定数（DIGEST_PRIME）は、変えない：
# コースの平面の形の要約値も、同じ畳み込みを使うので、定義データの読み込みで先に止まり、世界の要約の違いを見る件にならない。
WORLD_FORMULA = rep(FRAME_PY, "        button_bits(frame.pressed),\n    )", "        button_bits(frame.pressed) + 1024,\n    )")
RNG_FORMULA = rep(RNG_PY, "GAMMA = 0x9E3779B97F4A7C15", "GAMMA = 0x9E3779B97F4A7C17")  # 乱数の式を変える（状態の増分）
FILE_DROPS_LAST_BYTE = rep(FILE_STORAGE_PY, FILE_WRITE, "                f.write(data[:-1])\n")
ROUND_TRIP_IN_MAIN = rep(PROFILE_PY, SELFCHECK_STORE, "        store = SaveStore(backend)\n")
NO_PROBE = rep(SELECT_PY, PROBE_CALL, '        state = "ok"\n')
SELFCHECK_PASSED = '    return True, ""\n'  # 保存の往復が、通ったと返す所
# 保存の往復の終わりに、別の値で書き直す（設定は、既定値。操作設定は、アナログの組とデジタルの組を入れ替えた値）。封筒は読めて、アプリの申告
# （往復が通った）も合っている。本体だけが、往復の見本と違う。
ROUND_TRIP_ENDS_WITH_DEFAULTS = rep(PROFILE_PY, SELFCHECK_PASSED, "    save(store, SETTINGS, Settings())\n" + SELFCHECK_PASSED)
ROUND_TRIP_ENDS_WITH_OTHER_CONTROLS = rep(PROFILE_PY, SELFCHECK_PASSED, "    save(store, CONTROLS, other)\n" + SELFCHECK_PASSED)
PROFILE_IMPORT_END = "    StorageError,\n)\n"  # 保存する項目のモジュールが、保存の口から読み込む名の並びの、終わり
SET_ASIDE_CATCH = (  # 読み込みが、退避の失敗を捕まえる所
    "    except StorageError:\n        return Loaded(default, NOTICE_UNREADABLE, False)  # 退避できない。元の鍵に触れない\n"
)
# 読み込みが、退避の失敗のうち、容量超過（StorageFull）だけを捕まえる（名を読み込ませてから、捕まえる型を狭める）。
SET_ASIDE_CATCHES_ONLY_FULL = [
    rep(PROFILE_PY, PROFILE_IMPORT_END, "    StorageError,\n    StorageFull,\n)\n"),
    rep(PROFILE_PY, SET_ASIDE_CATCH, SET_ASIDE_CATCH.replace("except StorageError:", "except StorageFull:")),
]
ROUND_TRIP_ON_EVERY_START = rep(APP_PY, SELFCHECK_CALL, "profile.selfcheck(selected.backend)")  # 検証の口でなくても、保存の往復を回す
PROBE_READ_AND_REMOVE = "            back = storage.getItem(name)\n            storage.removeItem(name)\n"  # 試し書きが、試しの鍵を読んで、消す所
PROBE_KEY_NOT_REMOVED = rep(WEB_STORAGE_PY, PROBE_READ_AND_REMOVE, "            back = storage.getItem(name)\n")  # 試しの鍵を、消さない
# 規則ファイルの末尾に足す、上限（tools/budgets.json の rule_file_max_bytes）より大きい埋め草。上限の数字を、ここに直に書かない。
RULE_FILLER_LINE = "- filler line\n"
RULE_FILLER = RULE_FILLER_LINE * (load_budgets()["rule_file_max_bytes"] // len(RULE_FILLER_LINE) + 1)
OTHER_ENVIRONMENT = [rm(FINGERPRINT_JSON), add(FINGERPRINT_JSON, OTHER_ENVIRONMENT_SNAPSHOT)]  # 指紋の写しの、環境の値だけを変える
# 定義データの読み込み検査と、試験用データ。
# check は、data の節だけに絞る。絞らないと、ファイルを足す件、消す件が、分野の見張り（areas）や規則ファイルの見張り（rules）でも
# 落ちて、読み込み検査で落ちたのかを見分けられない。期待の語の data=2 は、調べた組の数（出荷するデータと、試験用データ extreme）。
CHECK_DATA = tool("check", "--only", "data")
RUN_PACK = tool("run", "--pack", "extreme")  # 試験用データを重ねて回す（車とコースは、道具の既定）
# 全体の検証の手順 run-pack と run-default と同じ形。試験用データにだけある車とコースを渡す回と、開始の指定を渡さない回。
RUN_PACK_WIDE = tool("run", *verify.STEPS["run-pack"][2:])
RUN_DEFAULT = tool("run", *verify.STEPS["run-default"][2:])
RUN_PACK_DEFAULT = tool("run", "--pack", "extreme", "--app-default")  # 試験用データを重ねて、開始の指定を渡さずに回す
CARS_JSON = "clipping_point/data/cars.json"
LOOP_JSON = "clipping_point/data/tracks/test_loop.json"
PACK_DIR = "testpacks/extreme"
PACK_CARS_JSON = f"{PACK_DIR}/cars.json"
PACK_LOOP_JSON = f"{PACK_DIR}/tracks/wide_test_loop.json"
DATADEFS_PY = "clipping_point/cp_core/datadefs.py"
DATA_FILES_PY = "clipping_point/cp_app/data_files.py"
CHECK_TOOL_PY = "tools/check.py"
EXPORT_TOOL_PY = "tools/export.py"
COMMON_PY = "tools/_common.py"
CAR_NAME = '      "name": "KAZANE",\n'  # 実物の車の、表示名の行
CAR_NAME_VALUE = '"name": "KAZANE"'
KAZANE_VERSION = data_versions.current()["cars"]["kazane"]["data_version"]  # いまのデータの版（走りの値を変えるたびに上がるので、数を直に書かない）
CAR_VERSION = CAR_NAME + f'      "data_version": {KAZANE_VERSION},\n'  # 頭の車（カザネ）の、表示名とデータの版の行（版の行だけだと、4台に当たる）
CAR_VERSION_ZERO, CAR_VERSION_TRUE = (CAR_VERSION.replace(f": {KAZANE_VERSION},", f": {value},") for value in ("0", "true"))
CAR_TABLE_END = "    }\n  ]"  # 実物の車の表の、並びの終わり
CAR_TABLE_HEAD = '  "cars": [\n'  # 実物の車の表の、並びの頭
CAR_ENTRY_GAP = "\n    },\n"  # 実物の車の表の、項目と項目の間（項目の中の入れ子は、字下げが深い）
NO_SUCH_TEXT = "\0 no such text \0"  # どのファイルにも無い文。壊し方を作れなかったときに、置けない壊し方にするために使う


def second_car_with_the_same_id() -> list:
    """実物の車の表の末尾に、頭の車の項目の複製（同じ id）を、もう1台足す。作れなければ、置けない壊し方。

    3つの鍵だけの項目を足す形にしない（足りない鍵の問題も並んで、id の重複だけの確かめにならない）。
    """
    try:
        text = (ROOT / CARS_JSON).read_text(encoding="utf-8")
    except OSError:
        return [rep(CARS_JSON, NO_SUCH_TEXT, "")]
    if text.count(CAR_TABLE_HEAD) != 1 or text.count(CAR_TABLE_END) != 1 or CAR_ENTRY_GAP not in text:
        return [rep(CARS_JSON, NO_SUCH_TEXT, "")]
    entry = text[text.index(CAR_TABLE_HEAD) + len(CAR_TABLE_HEAD):text.index(CAR_ENTRY_GAP)] + "\n    }"  # 頭の車の項目の、頭の { から、終わりの } まで
    return [rep(CARS_JSON, CAR_TABLE_END, "    },\n" + entry + "\n  ]")]


DATA_UNKNOWN_KEY = rep(CARS_JSON, CAR_NAME, CAR_NAME + '      "nmae": "KAZANE",\n')  # 出荷するデータに、知らない鍵（鍵の名の打ち間違い）
DATA_CARS_DELETED = rm(CARS_JSON)
PACK_NAME_TOO_LONG = rep(PACK_CARS_JSON, '"name": "WWWWWWWWWWWWWW"', '"name": "WWWWWWWWWWWWWWW"')  # 試験用データの表示名を、15字にする


def loop_file_under_another_name() -> list:
    """実物のコースのファイルを、中身はそのままで、別の名に置き直す（ファイルの名と id が食い違う）。読めなければ、置けない壊し方。"""
    try:
        text = (ROOT / LOOP_JSON).read_text(encoding="utf-8")
    except OSError:
        return [rm(LOOP_JSON), rm(LOOP_JSON)]  # 2つ目で、壊す所が見つからずに止まる
    return [rm(LOOP_JSON), add("clipping_point/data/tracks/other_loop.json", text)]


LOAD_DATA = "    data = data_files.load(os.environ, js)\n"  # アプリが、起動時に定義データを読む所
# 定義データを読まずに、空の定義で起動する。世界が、車の id を引けないので、起動時に、例外で止まる。
NO_DATA_AT_START = LOAD_DATA.replace("data_files.load(os.environ, js)", "data_files.datadefs.GameData({name: {} for name in data_files.datadefs.TABLES}, (), None)")
# 読み込んだ定義に、ファイルに無い車を1台足す（中身は、カザネと同じ。選択の画面が、表示名を引く）。世界は、決めた id の車とコースで動くので、
# 起動して、最後まで回る。表ごとの件数だけが、道具が、定義データのファイルを自分で読んで数えた件数と違う（件数の確かめだけが落ちる形）。
ENTRY_NOT_ON_DISK = '    data._entries["cars"]["zz_not_on_disk"] = data._entries["cars"]["kazane"]\n'
READ_PACK_ENV = '        name = env.get(PACK_ENV, "")\n'  # デスクトップ版が、重ねる試験用データの名を読む所
SETTINGS_STORE = "    store = SaveStore(selected.backend, data.save_namespace)\n"  # アプリの main() が、設定を読む保存の口を作る所
# 重ねたのに、設定を読む保存の口へ、名前空間を渡さない（main のままになる）。
NAMESPACE_NOT_PASSED = rep(APP_PY, SETTINGS_STORE, "    store = SaveStore(selected.backend)\n")
EXPORT_DATA_CHECK = "    problems += inspect_data(names, source_data_files(), data_reference.datadefs.TABLES)\n"  # 道具 export が、出荷物の中の定義データのファイルを調べる所
UNKNOWN_KEY_FOUND = '        found.append(((*path, key), "unknown key"))\n'  # 読み込み検査が、知らない鍵を問題にする所
RAISE_ALL = "        raise DataError(problems)\n"  # 読み込み検査が、全部の問題を並べて止まる所
RETURN_DATA = "    return GameData(entries, warnings, pack_name)\n"  # 読み込み検査が、警告を付けて返す所
SHIPPED_WARNINGS = '        problems += [f"({SHIPPED_SET}) warning: {line}" for line in shipped_warnings]\n'  # check の data の節が、出荷するデータの警告を問題に数える所
# check の data の節が、試験用データを重ねた組の警告を問題に数える所。
PACK_WARNINGS = '            problems += [f"({path.name}) warning: {line}" for line in overlaid.warnings if line not in shipped_warnings]\n'
# 項目の中の、注の鍵の値に NaN を置く。規則の部品は、注の鍵を見ない。拾えるのは、JSONの文を読む所で NaN を受けない検査だけ。
DATA_NAN_IN_A_NOTE = rep(CARS_JSON, CAR_NAME, CAR_NAME + '      "_trial": NaN,\n')
APP_ENV_LIST = 'APP_ENV_PREFIXES = ("CP_SMOKE", "CP_TOUR", "CP_SAVE", "CP_DATA")'  # 道具が、子プロセスへ渡さない環境変数の名の頭

# --- 車両モデル、コース、操作補正、車とコースの定義データ（段0 区切り9） ---
VEHICLE_PY = "clipping_point/cp_core/vehicle.py"
TRACK_PY = "clipping_point/cp_core/track.py"
TRACK_SURFACES_TUPLE = '        self._surfaces = tuple(Surface(name, *(float(entry["surfaces"][name][key]) for key in Surface._fields[1:])) for name in SURFACES)'  # コースの表の、路面の種類の値の持ち方
CONTROLS_PY = "clipping_point/cp_core/controls.py"
ASSISTS_JSON = "clipping_point/data/assists.json"
TIRE_BRAKE_CLAMP = "            if fbrk > lim:\n                fbrk = lim\n"  # タイヤの制動力の、止める力の頭打ち
TIRE_SIDE_CLAMP = "        if fy > lim:\n            fy = lim\n"  # タイヤの横力の、止める力の頭打ち
STEER_CLAMP = "        steer = max_steer if steer_cmd > max_steer else -max_steer if steer_cmd < -max_steer else steer_cmd\n"  # 車両モデルが、舵角の指令を最大舵角で切る所
# 車両モデルが、舵の速さも制限する（毎秒1 rad。試作の形）。
STEER_RATE_LIMITED = STEER_CLAMP + "        steer = max(self.steer - DT, min(self.steer + DT, steer))\n"
COAST_SHARE = "    return off_throttle * off_brake if off_throttle > 0.0 and off_brake > 0.0 else 0.0\n"  # 惰行の上乗せの割合
COAST_PEDALS = "coast_share(spec, max(pedal_throttle, throttle), max(pedal_brake, brake))"  # 操作補正が、人のペダルから、その割合を決める所
COAST_SCALED = "        coast *= assist.coast_scale(params, car)\n"  # アシストが、曲がり込みで、その割合を下げる所
COAST_PASSED = "            coast=command.coast,\n"  # 世界が、その割合を、車へ渡す所
COAST_GIVEN = "share = coast_share(spec, throttle, brake) if coast is None else coast\n"  # 車が、渡された割合を使う所
COAST_RANGE = "if coast is not None and not 0.0 <= coast <= 1.0:"  # 車が、割合の範囲を見る所
COAST_EXTRA = "                torque -= share * (extra if extra < most else most)\n"  # 両方のペダルを離している間だけ、エンジンブレーキに足す所
ENGINE_BRAKE_BRANCH = "            if torque >= 0.0:\n"  # 車両モデルが、正味のトルクの符号で、駆動とエンジンブレーキを分ける所
WHEEL_SPEED_GAP = "            wheel_dv = r * half_track * 2.0"  # 車両モデルのデフが、左右の車輪の速さの差を作る所（移す力の向きは、これで決まる）
COASTING_DIFF_FRONT = "            elif engine_front > 0.0:\n"  # エンジンブレーキの間も、デフの左右の移しを働かせる枝（前軸、後軸）
COASTING_DIFF_REAR = "            elif engine_rear > 0.0:\n"
SLOPE_LONG_PULL = "        gravity_x = GRAVITY * slope_long"  # 傾きの、重力の分（前後、左右）
SLOPE_LAT_PULL = "        gravity_y = GRAVITY * slope_lat"
RESIST_LEFT_OVER = "            if against > 0.0:\n                lim = lim - against if lim > against else 0.0\n"  # 転がり抵抗の頭打ちから、タイヤの力が、もう止めている分を除く所
DRAG_CAP = "                    slow = grip if grip < stop_body else stop_body\n"  # 路面の抵抗を、いまの速さを止める分までで切る所
DRAG_SIDE = "                    force_y -= slow * uy\n"  # 路面の抵抗が、横の動きを止める所
DRAG_SPIN = "                    moment -= (slow if slow < stop_yaw else stop_yaw) * turn\n"  # 路面の抵抗が、向きの変わりを止める所
LOCKED_WHEEL = "        if locked > 1.0 and fbrk > 0.0 and fxc * vlong < 0.0:\n"  # 深くロックした輪の力を、滑っている向きの逆へ移す所
GROUND_DRAG = "        self.roll_extra = slow + (fast - slow) * min(1.0, self.car.speed / track.ROLL_FAST_M_S)\n"  # 世界が、路面の抵抗を、速さで強める所
REST_KEEPS_THE_PLACE = "            if self.wvx == 0.0 and self.wvz == 0.0 and self.yaw_rate == 0.0:"  # 止まっている間は、位置と向きも戻す所
BOOST_LAG = "        boost += (target - boost) * DT * (spec.boost_up_inv if target > boost else spec.boost_down_inv)\n"  # 過給が、目標へ遅れて近づく所
TOP_GEAR_CHECK = "        if not TOP_GEAR_MIN <= share <= TOP_GEAR_MAX:\n"  # 車の値の矛盾の検査が、最高段を見る所
WALL_NO_CONTACT = "        if side == 0:\n            return x, z, wvx, wvz, False, 0.0\n"  # 壁の押し戻しが、当たっていないときに、そのまま返す所
QUERY_FROM_HINT = "            found, i, t = self._locate(x, z, hint % n, QUERY_MAX_WALK)\n"  # 照会が、前回の区間から探す所
QUERY_REQUERY = "        if not found:\n            start = self.nearest_index(x, z)\n"  # 照会が、届かなかったときに、全部を探して取り直す所
ASSIST_PY = "clipping_point/cp_core/assist.py"
ASK_REVERSE = "        if state.brake_hold_ticks >= params.brake_hold_ticks:\n"  # 操作補正が、後退へ入る指示を出す所
NEVER_ASK_REVERSE = "        if False:\n"  # 後退へ入る指示を、出さない
REVERSE_PEDALS = "    throttle, brake = (state.brake, state.throttle) if backwards else (state.throttle, state.brake)\n"  # 操作補正が、後退中に、ペダルを読み替える所
STEER_LIMIT_RESULT = "    return limit if limit < spec.max_steer else spec.max_steer\n"  # 操作補正が、車速に応じた最大舵角を返す所
STEER_CURVE_USED = "        wanted = curve(stick, params.analog_curve_k)\n"  # スティックを、応答カーブに通す所
KEY_COUNTER_VALUES = "        gain, margin, fast = params.digital_counter_gain, params.digital_counter_margin, params.digital_counter_rate\n"  # キーの、カウンターの緩和の値を選ぶ所
COUNTER_FRONT_FLOW = "atan2(front_side if front_side >= 0.0 else -front_side, along)"  # カウンターの緩和が、前軸の流れの角を出す所
SETTLE_CONTROLS = "        self.car.reset(x, z, heading, speed)\n        self.control = controls.ControlState()\n"  # 世界が、車を置き直すときに、操作補正の状態を作り直す所
FRONT_DRIVE_LOW = "(full - params.drive_target_low_front)"  # アシストが、前軸の、駆動の許容を下げる所
BRAKE_MARK = "    brake_cut = brake > cap or (brake > 0.0 and rear < 1.0)\n"  # アシストが、ブレーキの作動の印を決める所
DRIVE_PERIODS = '            context["drive_periods"] = input_reference.summary_periods(scenario.start)\n'  # 煙テストが、走行の場面の、1周の長さを引く所
COUNTER_WAY = "        if gain > 0.0 and wanted * rear_side > 0.0:"  # カウンターの緩和が、流れる向きへ切っているかを見る所
COUNTER_WIDEN = "            if wide > limit:\n"  # カウンターの緩和が、上限を広げる所
COUNTER_FASTER = "        faster = 1.0 + (fast - 1.0) * strength\n"  # カウンターの緩和が、切る速さを上げる所
STEER_RATE_LAST = "    if rate > params.steer_rate_max_rad_s:\n        rate = params.steer_rate_max_rad_s\n"  # 舵そのものの速さの上限を掛ける所
KEY_SLOW_START = "        rate = span / params.digital_full_time * (start + (top - start) * (grown if grown < 1.0 else 1.0))\n"  # キーの押し始めを、遅くする所
DEAD_ZONE_CUT = "    if size <= dead:\n        return 0.0\n    out = (size - dead) / (full - dead)\n"  # 遊びの除去
KEEP_HANDLING = "    elif stick != 0.0:\n        state.steer_is_digital = False\n"  # 舵の扱いを、アナログへ替える所（遊びの中なら、替えない）
BRAKE_LIMIT = "    if brake > cap:\n        brake = cap\n"  # アシストが、ブレーキに上限を掛ける所
THROTTLE_LIMIT = "    if throttle_cut:\n        throttle = cap\n"  # アシストが、アクセルに上限を掛ける所
# アシストが、後輪が横の限界に近いとき、前輪の制動の許容を足す所（前輪の制動を抜かない）。
BRAKE_HOLD = "    target_front += params.brake_hold * ramp(side_rear, params.brake_hold_from, params.brake_hold_to)  # 前輪の制動を抜かない\n"
SLIDE_GATE = "    if params.slide_brake > 0.0 and forward > params.slide_min_speed_m_s:\n"  # 横滑り防止を、効かせるかを決める所
SLIDE_SIZE = "slip if slip >= 0.0 else -slip"  # 横滑り防止が見る、滑り角の大きさ（左右の両方）
SLIDE_PAIRS = '    ("brake_hold_from", "brake_hold_to"), ("slide_from_rad", "slide_to_rad"), ("coast_extra_from", "coast_extra_to"),\n'  # 対の順の検査に足した、3つの組
DRIVE_WAY = "(-rear_low if backwards else rear_high)"  # アシストが、駆動の使用率の符号を、ギアでそろえる所（後軸）
DRIVE_MOVING = "    moving = ramp(-forward if backwards else forward, params.drive_side_from_m_s, params.drive_side_to_m_s)\n"  # アシストが、止まりかけで、駆動の許容を下げない所
REAR_BRAKE_PASSED = ", rear_brake_scale=command.rear_brake,"  # 世界が、後輪ブレーキの倍率を、車へ渡す所
CROSS_CHECK_CALL = "    if not found and item.has_id and definition.check is not None:\n"  # 読み込み検査が、項目をまたぐ検査を呼ぶ条件
CROSS_CHECK_CATCH = "        except Exception as exc:  # noqa: BLE001 - どの例外も、その項目の問題の行にする\n"  # 検査の関数の例外を、問題の行に直す所
CAR_GEARS = '"gears": [3.136, 1.888, 1.33, 1.0, 0.86]'  # 実物の車の、変速比
LOOP_POINT = '    {"x_m": 100.0, "z_m": 0.0, "y_m": 0.0, "width_m": 12.0, "bank_deg": 0.0},\n'  # 仮の周回路の、1本目の直線の途中の制御点
LOOP_POINT_HEAD = '    {"x_m": '  # 仮の周回路の、制御点の行の頭
LOOP_LINE = '  "line": {"s_m": 66.0},\n'  # 仮の周回路の、スタートライン（動かすと、車の置き場所が動く。平面の形の要約値には、入らない）
# アカネ・ショートの、スタートライン、スタートの枠、通過点、路肩の区間の頭と終わり、コーナー、理想ラインの頭。
AKANE_JSON = "clipping_point/data/tracks/akane_short.json"
AKANE_LINE = '  "line": {"s_m": 0.0},\n'
AKANE_LATERAL = '"lateral_m": 2.6'
AKANE_CHECKPOINTS = '"checkpoints_s_m": [680.7, 885.5, 1269.8]'
AKANE_FIRST_RUN = '    {"side": "L", "from_s_m": 122.5, "to_s_m": 310.3, "kerb_m": 0.0, "grass_m": 1.5, "gravel_m": 10.0},\n'
AKANE_LAST_RUN = '    {"side": "R", "from_s_m": 1720.0, "to_s_m": 92.5, "kerb_m": 0.0, "grass_m": 1.5, "gravel_m": 0.0}\n'
AKANE_CORNER = '{"name": "T2", '
AKANE_OFFSETS_HEAD = '"offsets_m": [\n    4.7, '
# コースの照会、傾き、路肩、形の要約値、検査の中の、壊す所。
SLOPE_ALONG = "        along = (query.grade + query.lateral * query.bank_rate) / "  # コースに沿った傾きの式
QUERY_HEIGHT = "        result.height = self._y[i] + t * self._dy[i] + lateral * bank_slope\n"  # 照会の高さ
KERB_BAND = "            return SURFACE_KERB\n"  # 路面の種類を引く所の、縁石の帯
SIDE_TAPER = "SIDE_TAPER = 2  #"  # 路肩の帯の幅をならす、点の数
STALE_CHECK = '    if ideal["shape_digest"] != digest:\n'  # 形の検査が、理想ラインの古さを見る所
ROAD_BEYOND = "            beyond = hypot(dx, dz) - reach\n"  # 道の上かを見る口が、飛ばしてよい距離を出す所
CROSSING_CALL = '    crossing = "" if problems else _crossing(track)\n'  # 形の検査が、自己交差を見る所
WALL_SLOPE = '"wall_slope_max": 0.2'  # コースの、壁の寄り方の上限
WALL_LIMITED = "        edges[side] = (kerb_edge, grass_edge, _limit_slope(wall, rise))\n"  # 表を作る所が、壁の寄り方を抑える所
WALL_NOT_LIMITED = rep("clipping_point/cp_core/track.py", WALL_LIMITED, WALL_LIMITED.replace("_limit_slope(wall, rise)", "wall"))  # 上限を掛けない
WALL_SLOPE_CHECK = "        if steps[worst] > track.wall_slope_max * track.ds + SLOPE_ROUNDING_M:\n"  # 形の検査が、壁の寄り方を見る所
WALL_INSIDE_CHECK = "        if kerb[inside] - wall[inside] > SLOPE_ROUNDING_M:\n"  # 形の検査が、縁石より内の壁を見る所
EMPTY_RUN = "            if not outside and (start == end or not _points_between(start, end, track.ds, track.n)):\n"  # 形の検査が、効かない区間を見る所
IDEAL_STEP_CHECK = "    if not IDEAL_STEP_MIN_M <= step <= IDEAL_STEP_MAX_M:\n"  # 形の検査が、理想ラインの点の間隔を見る所
# 周回判定とラップ、目標速度、世界への組み込みの、壊す所。
RACE_PY = "clipping_point/cp_core/race.py"
IDEAL_LINE_PY = "clipping_point/cp_core/ideal_line.py"
LAP_JUMP = "        if moved > JUMP_M or moved < -JUMP_M:\n"  # 周回判定が、置き直しを見る所
LAP_WAIT_LINE = "            return (floor(before / self._length) + 1) * self._length\n"  # ライン待ちの、次の門を決める所
LAP_BACKED_UP = "        if self.gate != WAIT_LINE and after < self._last_gate() - half:\n"  # 半周を超える逆走を見る所
LAP_CROSS_TIME = "                time_s = (since + (target - before) / moved * (tick - since)) / TICK_HZ\n"  # 門を越えた時刻の補間
LAP_VALID_ONLY = "            if self.lap_valid:\n                self.last_ms = lap_ms\n"  # 有効な周だけを、直近のラップとベストに入れる所
LAP_EVENT = "            event = LapEvent(EVENT_LAP if self.lap_valid else EVENT_VOID_LAP, self.laps, time_s)\n"  # 周を終えた出来事を作る所
SIM_LAPS = "        self.lap_events = self.laps.update(query.s, self.tick)\n"  # 世界が、毎tick、周回判定を進める所
SIM_VOID_LAP = "        self.laps.void_lap()\n"  # コース中央へ戻した周を、無効にする所
MESH_BAND = "    return (*((near,) if here_m > MESH_MIN_BAND_M else ()), *((far,) if there_m > MESH_MIN_BAND_M else ()))\n"  # 路肩の帯の、幅が無い断面の扱い
MESH_BAND_ENDS = "        return kerb, wall if wall - grass <= GRAVEL_MIN_M else grass, wall\n"  # 描く帯の境（芝の端と壁）を決める所
# 縁石と壁の色を決める所。
MESH_STRIPES = "        stripes = [tuple(int((k + 0.5) * spacing / stripe) % 2 for stripe in (self.mesh_kerb_stripe, self.mesh_wall_stripe)) for k in range(count)]\n"
MESH_START_LINE_AT = "[(self.line_s, ((-1.0, 0.0), (1.0, 0.0)))] if low <= self.line_s < high else []"  # スタート線を置く所
MESH_SEAMS_AT = "(self.line_s + (k + 0.5) * self.length / seam_count) % self.length"  # 路面の継ぎ目を置く所
MESH_FAR_LINE = "            far += (line,) if line.triangles else ()\n"  # 遠い版の、路面に重ねる帯（スタート線だけ）
MESH_BAR_LIFT = "length_m, MESH_SEAM_LIFT_M, rows, spacing)"  # 継ぎ目と印を、浮かせる高さ
MESH_MARK_ROWS = "zip((0.25, 0.75), self.mesh_mark_sides)"  # 路面の印の、2つの列の、間隔の中の位置
MESH_MARK_SHORT = "    if not mesh[\"mark_m\"] < mesh[\"mark_gap_m\"]:\n"  # 路面の印の、長さの検査
MESH_MARK_REACH = "        if reach > edge:\n"  # 路面の印が、白線の内側に収まることの検査


def loop_lines() -> tuple:
    """実物のコースのファイルの行と、制御点の行の番号。読めないか、制御点が無ければ、(None, [])。"""
    try:
        lines = (ROOT / LOOP_JSON).read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return None, []
    return lines, [index for index, line in enumerate(lines) if line.startswith(LOOP_POINT_HEAD)]


def loop_with_only_the_first_points(keep: int) -> list:
    """実物のコースの制御点を、頭の keep 点だけにする（末尾から頭へ戻るすき間が、大きく空く）。作れなければ、置けない壊し方。"""
    lines, points = loop_lines()
    if len(points) <= keep:
        return [rep(LOOP_JSON, NO_SUCH_TEXT, "")]
    cut = "".join(lines[points[keep - 1]:points[-1] + 1])  # 残す最後の点の行から、最後の点の行まで
    return [rep(LOOP_JSON, cut, lines[points[keep - 1]].rstrip("\n").rstrip(",") + "\n")]


PACK_STEERING_GROUP = '      "steering": {\n        "max_steer_rad": 0.55\n      },\n'  # 試験用データの車の、入れ子の項目の1つ（2台とも持つ）


def pack_car_without_the_steering_group() -> list:
    """試験用データ（extreme）の、1台目の車（kazane の差し替え）から、入れ子の項目 steering を消す。作れなければ、置けない壊し方。"""
    try:
        text = (ROOT / PACK_CARS_JSON).read_text(encoding="utf-8")
    except OSError:
        return [rep(PACK_CARS_JSON, NO_SUCH_TEXT, "")]
    if text.count(PACK_STEERING_GROUP) != 2:
        return [rep(PACK_CARS_JSON, NO_SUCH_TEXT, "")]
    return [rm(PACK_CARS_JSON), add(PACK_CARS_JSON, text.replace(PACK_STEERING_GROUP, "", 1))]


def loop_with_every_point_at_the_same_place() -> list:
    """実物のコースの制御点を、全部、同じ点にする（鍵ごとの規則は通る。表を作る計算は、0で割る）。作れなければ、置けない壊し方。"""
    lines, points = loop_lines()
    if not points:
        return [rep(LOOP_JSON, NO_SUCH_TEXT, "")]
    for index in points:
        lines[index] = LOOP_POINT_HEAD + '5.0, "z_m": 5.0, "y_m": 0.0, "width_m": 12.0, "bank_deg": 0.0}' + ("," if lines[index].rstrip("\n").endswith(",") else "") + "\n"
    return [rm(LOOP_JSON), add(LOOP_JSON, "".join(lines))]


# --- 世界への組み込み、指紋の筋書きと、その台本（段0 区切り9、段1 区切り4） ---
FINGERPRINT_PY = "tools/fingerprint.py"
SCRIPTED_PY = "tools/scripted.py"
# 車が走る筋書きを、アプリに通す回（全体の検証の run-drive、run-akane、run-wall と同じ形）。画面なしの速い経路。
RUN_DRIVE = tool("run", *verify.STEPS["run-drive"][2:])
RUN_AKANE = tool("run", *verify.STEPS["run-akane"][2:])
RUN_WALL = tool("run", *verify.STEPS["run-wall"][2:])
RUN_PACK_DRIVE = tool("run", "--pack", "extreme", *verify.STEPS["run-drive"][2:])  # 試験用データを重ねて、走る筋書きを回す
# 画面を進める筋書きを、アプリに通す回（全体の検証の run-flow-drive、run-flow-replay、run-flow-menu と同じ形）。
RUN_FLOW_DRIVE = tool("run", *verify.STEPS["run-flow-drive"][2:])
RUN_FLOW_REPLAY = tool("run", *verify.STEPS["run-flow-replay"][2:])
RUN_FLOW_MENU = tool("run", *verify.STEPS["run-flow-menu"][2:])
# 運転役と、道具 drive の、壊す所。
DRIVE_PY = "tools/drive.py"
DRIVER_PY = "tools/driver.py"
DRIVE = tool("drive")  # 短い回（全体の検証の手順 drive と同じ形）
DRIVE_RUNS = len(drive.standard_cases(False))  # 短い回の、組の数
DRIVE_LAPS = sum(case.laps + 1 for case in drive.standard_cases(False))  # 同じく、数えるはずの周の数（発進の周も入る）
DRIVE_SPIN = "        if car.speed > SPIN_MIN_M_S and abs(car.body_slip) > SPIN_RAD and self._quiet == 0:\n"  # スピンを数える所
DRIVE_OFF = "        if off == len(sim.wheel_surfaces) and not self._all_off:\n"  # 4輪の脱輪を数える所
DRIVE_WALL = "        found += [WALL] * (sim.wall_hits - self._wall_hits)\n"  # 壁を数える所
DRIVE_STUCK = "        if self._stuck >= STUCK_TICKS or self._wrong_way >= WRONG_WAY_TICKS:\n"  # 動けない車を戻す所
DRIVE_LAPS_CHECK = "    if any(result.laps < result.case.laps + 1 for result in results):\n"  # 周が足りない組を見る所
DRIVE_RATIO_CHECK = "    if None in ratios or max(ratios) > RATIO_MAX:"  # 平均ラップの比の線を見る所
DRIVE_INCIDENTS_CHECK = "    if sum(totals[name] for name in INCIDENTS) > incidents_max:\n"  # 事故の線を見る所
DRIVE_PARTIAL = "partial=cases != standard_cases(args.long)"  # 一部だけの回か、値を替えた回かを決める所
DRIVE_FIRST_LAP = "                if self.done > 1 and event.kind == EVENT_LAP:\n"  # 平均に入れる周を選ぶ所
DRIVER_DECIDE = "        limit = sim.control.limit or sim.spec.max_steer  # 舵の上限（rad）\n"  # 運転役が、世界を読み始める所
DRIVER_RNG = "        self._rng = random.Random(config.seed)\n"  # 運転役の、乱数の種
DRIVER_DELAY = "        if len(self._queue) > self.config.delay_ticks:\n"  # 反応の遅れの待ち行列
DRIVER_LIFT = "        if self._off_road(sim) or self._running_wide(sim, limit):\n"  # アクセルを離す所
DRIVER_REVERSE = "        if car.gear == REVERSE:\n            throttle, brake = 1, 0\n"  # 後退から、前進へ戻る所
DRIVER_HOLD_KEYS = "        if not turn:\n            return self._keys\n"  # デジタルで、判断の刻みの間、押したままにする所
DRIVER_HAND = "self.config.noise * math.sqrt(2.0 * DT / HAND_TIME_S)"  # 手のぶれの大きさ
# 運転役が、デジタル操作で、アクセルを踏まない。台本は作れるが、車は、スタート位置から動かない（指紋の運転役は、デジタル操作だけ）。
DRIVER_NEVER_PRESSES_THE_GAS = rep(DRIVER_PY, "throttle_digital=int(throttle), ", "throttle_digital=0, ")
SCRIPT_ZERO_LEFT_OUT = "for key in input_script.VALUE_KEYS if getattr(frame, key)}"  # 台本の区間に、0でない値だけを書く所
RUN_NAMED_START = "        start = (named or flow).start\n"  # 道具 run が、開始の指定を、筋書きから引く所
RUN_NAMED_SNAPSHOT = "        if named is not None and fingerprint.recorded_summary(snapshot, named) is None:\n"  # 道具 run が、名指しした筋書きの写しの有無を見る所
SIM_SURFACE_MU = "        self._take_ground(query)  # 次のtickの、操作補正と車両モデルへ渡す、路面と傾き\n"  # 世界が、step の終わりに、次のtickの路面と傾きを置く所
SIM_SETTLE_WALL = "        self.on_wall, self.impact = False, 0.0\n"  # 世界が、車を置いたときに、壁に当たっていない形へ戻す所
SIM_SETTLE_GROUND = SIM_SETTLE_WALL + "        self._take_ground(query)\n"  # その続きの、車を置いた所の路面と傾きを置く所
# 世界が、4輪の所の路面の種類を、輪ごとに引く所。
SIM_WHEEL_SURFACES = "        names = (surface_at(s, front + side), surface_at(s, front - side), surface_at(s, rear + side), surface_at(s, rear - side))\n"
SIM_FIELD_X = '    ("x_mm", MM, COMPARE_NEAR),  # 位置\n'  # 要約の項目の表の、位置の x の行
SIM_QUANTIZE = "            summary[name] = round(values[name] * scale) if scale else values[name]\n"  # 世界が、要約の値を量子化する所
SIM_COMPARE_RULES = "    kinds = {name: kind for name, _, kind in SUMMARY_FIELDS}\n"  # 世界が、項目ごとの比べ方の表を作る所
SIM_WALL_HIT = "            if not self.on_wall:\n                self.wall_hits += 1  # 当たり始めだけを数える\n"  # 世界が、壁に当たった回数を数える所
SIM_ODOMETER = "        if 0.0 < moved <= ODOMETER_MAX_STEP_M:\n"  # 世界が、前へ進んだ分だけを、走った距離に足す所
SIM_QUERY_AFTER_PUSH = "            query = course.query(x, z, query.index)\n"  # 世界が、押し戻した後の位置で、照会し直す所
SIM_TICK = "        self.tick += 1\n"  # 世界が、tick を数える所（step の終わり）
# 世界が、標準の乱数を読む（毎tick、乱数を、照会を取り直した回数に足す）。同じ入力でも、回すたびに、要約が変わる。
SIM_READS_RANDOM = SIM_TICK + "        import random\n\n        self.requery_count += random.getrandbits(20)\n"
APP_TRACK_ID = 'TRACK_ID = "akane_short"\n'  # アプリの、既定のコースの id の定数（cp_core/flow.py。道具の既定の test_loop と違う）
APP_CAR, APP_TRACK = '"kazane"', '"akane_short"'  # アプリの既定の、車とコースの id（渡された id の代わりに、壊した所へ直に書く）
# --- 開始の指定（車、コース、走らせ方）、ペダルの割り当て、操作補正の段階、大きい速度の表示（段1 区切り3の前半） ---
DIGITS_PY = "clipping_point/cp_ui/digits.py"
READ_START = "    start = start_from_value(json.loads(start_text)) if start_text else None  # 同じく、起動時に例外\n"  # デスクトップ版が、開始の指定を読む所
BRIDGE_START = "    return Probe(ticks, warmup_ticks, parsed, trace_max, parsed_start)\n"  # ブラウザ版が、開始の指定を渡す所
CHOOSE_START = "    start = run_config.start if run_config is not None else probe.start if probe is not None else None\n"  # 渡された開始の指定を決める所
GIVEN_OPTIONS_DROPPED = "    start = StartSpec(start.car, start.track, default_start(saved.settings, saved.controls).options)\n"  # 渡された走らせ方を、既定で上書きする
# 画面の状態が、開始の指定から、世界を作る所（car と track を、別の id に替える件で使う）。
FLOW_WORLD = "        self.session = Sim(WORLD_SEED, self._data, start.car, start.track, start.options)\n"
DEFAULT_LEVELS = '    analog, digital = controls.preset_levels(data.entry("assists", controls.DEFAULT_SET))\n'  # アプリの既定の、段階の組（cp_core/flow.py の default_controls()）
# --- MT の変速と、画面の状態（段1 区切り7の1回目） ---
OPTIONS_PY = "clipping_point/cp_core/options.py"
OPTIONS_READ = '_fields_of("start.options", options, OPTION_KEYS)'  # 開始の指定の、options の鍵を読む所
VIEWS_PY = "clipping_point/cp_core/views.py"
MANUAL_ONLY = "    if shift == SHIFT_NONE and not car.auto and not backwards:\n"  # 操作補正が、上げ下げの指示を見るかを決める所
MANUAL_REFUSED = "    if up == down or car.shift_left > 0:"  # 上げ下げを、両方押したときと、変速中に、断る所
MANUAL_DOWN = "    return SHIFT_DOWN if rpm_after <= spec.redline_rpm else SHIFT_NONE\n"  # 上限の回転数を超える下げを、断る所
MANUAL_TO_FIRST = "        if not car.shift_to_reverse() and not car.auto and car.shift_left == 0:\n            car.shift_down()\n"  # 後退へ入る前に、1段ずつ下げる所
SIM_TRANSMISSION = "        self.car.auto = options.transmission == TRANSMISSION_AT  # AT か。MT なら、車は、自分では変速しない\n"  # 世界が、変速の方式を、車へ渡す所
RESET_GEAR = "        if speed > 0.0:\n"  # 車を置き直すときに、速さに合うギアを選ぶ所
SCRIPT_HELD = '**({"held": sorted(frame.held)} if frame.held else {})'  # 台本の区間に、押しているボタンを書く所
FLOW_WAIT = "        self._waiting = tuple(PEDAL_BUTTONS)\n"  # 画面の操作で走行へ入ったときに、離すまで0を掛ける所
FLOW_GIVEN = "            self._open(SCREEN_RACE)  # 画面の操作で入ったのではないので、離すまで0は、掛けない\n"  # 開始の指定で、走行から始める所
# 離したペダルを、離すまで0から外す所（まだ離していないのは、デジタル値と、重なっているメニューのボタンの、両方が立ったままのとき）。
FLOW_STILL_DOWN = "        self._waiting = tuple(name for name in self._waiting if getattr(frame, name) and PEDAL_BUTTONS[name] in frame.held)\n"
FLOW_ZERO = "dict.fromkeys(self._waiting, 0)"  # デジタル値だけを、0に直す所
FLOW_MENU_STEP = "            self._step_menu(menu_action(frame.pressed, with_pause=self.screen in CLOSED_BY_PAUSE))\n"  # メニューの画面を進める所
FLOW_RESTART = "                self._make_world(self._start)  # 同じ開始の指定で、新しい世界\n"  # やり直しで、世界を作る所
FLOW_AGAIN = "                self._make_world(self._start)\n                self._go_race()\n"  # もう一度で、世界を作る所
FLOW_OPEN = "        self._stack = ((screen, 0),)\n"  # 画面を替えて、カーソルを始めの項目にする所
FLOW_PUSH = "        self._stack = (*self._stack, (screen, 0))\n"  # いまの画面の上に開いて、カーソルを始めの項目にする所
FLOW_OLD_CURSOR = "min(self._stack[-1][1], len(MENU_ITEMS.get(screen, TITLE_ITEMS)) - 1)"  # 前の画面のカーソル（新しい画面の、項目の数の内に切る）
FLOW_MOVED = "    return max(0, min(count - 1, index + step))\n"  # カーソルと値が、端で止まる所
FLOW_NO_EVENTS = "        self.events = ()\n        if self.screen == SCREEN_RACE and"  # 出来事を、毎tick、空に戻す所
FLOW_RETURN = "                self.session.return_to_center()\n"  # ポーズの RETURN TO TRACK が、世界の口を呼ぶ所
FLOW_VIEW_BUTTON = '            if "view" in frame.pressed:\n'  # 視点のボタンを見る所
SIM_RETURN_PLACE = "        self._settle(x, z, heading, 0.0)\n        self.laps.void_lap()\n"  # コース中央へ戻す口が、車を置く所
WORLD_MOVES_WHILE_PAUSED = rep(FLOW_PY, FLOW_MENU_STEP, "            if self.screen == SCREEN_PAUSE:\n                self._step_world(frame)\n" + FLOW_MENU_STEP)
# アプリが、上げるのボタンの、押した瞬間を、世界へ渡さない。
NO_SHIFT_UP_IN_APP = rep(
    APP_PY, IN_UPDATE, '        import dataclasses\n\n        frame = dataclasses.replace(frame, pressed=frame.pressed - {"shift_up"})\n' + IN_UPDATE,
)
FLOW_SCENARIOS_PY = "tools/flow_scenarios.py"
FLOW_CHOSEN_CAR = ", car=self._cars[self._car][0]"  # 選んだ車を、開始の指定に入れる所
# 選択の画面の決定で、選んだ変速とアシスト、いまの視点を、いまの設定に入れて、保存の係を呼ぶ所。
FLOW_DECIDED = "            self._save(replace(self._settings, transmission=self._transmission, assist=self._assist, view=self.viewpoint))\n"
FLOW_CHOICE_DROPPED = rep(FLOW_PY, FLOW_DECIDED, "            self._save(replace(self._settings, view=self.viewpoint))\n")  # 選んだ変速とアシストを、入れない
VIEWS_FIRST_LAP = "    first = laps.laps - len(laps.history) + 1  # 残っている周のうち、いちばん古いものの番号\n"  # リザルトの、周の番号の始まり
REPORT_START = "StartSpec(session.car_id, session.track_id, session.options).as_value()"  # 結果の start を作る所
MAKE_SCENE = "    scene = render.Scene(pyxel, data, first.car, first.track)\n"  # アプリが、3Dの場面を作る所
SCENE_ON_THE_COURSE_OF_THE_APP = rep(APP_PY, MAKE_SCENE, MAKE_SCENE.replace("first.car, first.track", f"{APP_CAR}, {APP_TRACK}"))
FLOW_NOTICE = "            return TitleView(cursor=cursor, notice=self._notice)\n"  # 画面の状態が、タイトルの表示用の値を作る所
FLOW_HELD = "        self.held_ticks += 1\n"  # 画面の状態が、世界を進めなかった更新を数える所
DIRECT_ONLY_FOR_TRIGGER = "        direct = self.triggers.read() if pedals == PEDALS_TRIGGER else None  # 直読みは、トリガーで踏む割り当てのときだけ\n"  # 直読みを呼ぶ所
ASSIST_LOCK_KA = "[1.25, 1.1, 1.0, 0.92, 0.85]"  # 実物の操作補正の、SPEED LOCK の ka の段階
CAR_MASS = '"mass_kg": 960.0'  # 実物の車の、質量（走りに効く値）
DRIVE_FLOOR_ODOMETER = '("odometer_mm", ">=", 252_000)'  # 筋書き drive_900 の、走った距離の下限
TURBO_LAG = '"lag_up_s": 0.55'  # シロガネの、過給が上がる時間（指紋では、筋書き akane_2400 だけが、ターボの車を走らせる）
VIEWS_GEAR_CHECK = '    if _whole("gear", value) == 0:\n'  # 表示用の値（HUDと debug）が、ギアを検査する所（cp_core/views.py）
HUD_SPEED_PLACE = "HUD_SPEED_BOX = (232, 204, 86, 34)"  # HUDの、速度の囲みの、位置と大きさ
HUD_LAP_PLACE = "LAP_BOX, LAP_AT = (2, 2, 46, 14), 20"  # 同じく、周の囲みと、番号の左端
# HUDのタイムの囲みを広げて、ポーズの囲みにだけ重ねる（x 214〜224、y 52〜62。逆向きの知らせの囲みは、x が212まで）。
HUD_TIMES_ON_THE_PAUSE = rep(SCREENS_PY, "TIMES_BOX, TIMES_RIGHT = (240, 2, 78, 31), 316", "TIMES_BOX, TIMES_RIGHT = (214, 2, 104, 60), 316")
VIEWS_FINISHED = "    if finished is not None and sim.tick - finished.tick < DONE_TICKS:\n"  # 終えた周のタイムを、出し続けるかを決める所
FLOW_RESYNC = "            elif event.kind == EVENT_RESYNC:\n                self._finished = None\n"  # ライン待ちに戻ったときに、終えた周を消す所
FLOW_FORGET = "                self._forget_the_run()\n"  # RETURN TO TRACK で、終えた周と、逆向きの数えを消す所
FLOW_BACKWARDS = "session.laps.progress < progress and cos(session.car.heading - session.track.pose_at(session.s)[2]) < 0.0"  # 逆向きに走っているかを見る所
MAP_ROW = "round((self._top - z) * self._scale)"  # コース略図の、縦の画素を決める所（+z が上）
# ブラウザ版でだけ、台本の筋書きの、最後の更新で、世界を進めた直後に、世界の値を、外から動かす文の頭
# （回すtick数は tools/budgets.json の web_script_ticks。最後の更新の中では、回した更新の数は、まだ、それより1つ少ない）。
ONLY_ON_WEB_AT_THE_END = f"        if sys.platform == 'emscripten' and self.ticks == {load_budgets()['web_script_ticks'] - 1}:\n"

# --- 縦切りの描画の、純Pythonの部品と定義データ（段0 区切り10の前半。カメラ、メッシュ用の数値、色の役割、車の形、処理時間の輪、3Dの絵の判定） ---
CAMERA_PY = "clipping_point/cp_core/camera.py"
MESH_PY = "clipping_point/cp_core/mesh.py"
CAR_SHAPE_PY = "clipping_point/cp_core/car_shape.py"
PERF_PY = "clipping_point/cp_app/perf.py"
SCENE_REFERENCE_PY = "tools/scene_reference.py"
CAMERAS_JSON = "clipping_point/data/cameras.json"
PALETTES_JSON = "clipping_point/data/palettes.json"
MAKE_PALETTE_CHECK = tool("claude/make_palette", "--check")  # 作業の補助：夕方のパレットを、定義データと照らす
VIEW_EYE = "        eye=(car.x - fx * spec.back, car.y + spec.height - climb * spec.back, car.z - fz * spec.back),\n"  # カメラの、目の位置
VIEW_TARGET = "        target=(car.x + fx * spec.look_ahead, car.y + spec.look_height + climb * spec.look_ahead, car.z + fz * spec.look_ahead),\n"  # 同じく、注視点
# 後方と前方を取り違える（目を、注視点までの距離だけ後ろへ、注視点を、目の距離だけ前へ置く）。
CAMERA_BACK_AND_AHEAD_SWAPPED = [
    rep(CAMERA_PY, VIEW_EYE, VIEW_EYE.replace("spec.back", "spec.look_ahead")),
    rep(CAMERA_PY, VIEW_TARGET, VIEW_TARGET.replace("spec.look_ahead", "spec.back")),
]
VIEW_CLIMB = "    climb = spec.pitch_share * tan(car.pitch)\n"  # カメラに、路面の前後の傾きを足す所
VIEW_FORWARD = "    fx, fz = cos(ahead), sin(ahead)\n"  # カメラが、見る向きから、前方の向きを作る所
VIEW_AHEAD = "    ahead = car.heading + max(-spec.slip_max, min(spec.slip_max, car.view_turn))\n"  # カメラの見る向き（車の向きと、滑りに合わせて回す角）を作る所
SLIP_TURN = "    turn = min(abs(slip), spec.slip_max, spec.slip_max * (pi - abs(slip)) / (0.5 * pi))\n"  # 滑り角から、カメラを回す角を作る所
SLIP_FADE = "max(0.0, min(1.0, (speed - spec.slip_from) / (spec.slip_to - spec.slip_from)))"  # 同じく、遅い間は回さない割合
SLIP_STEP = "max(-spec.slip_step, min(spec.slip_step, slip_turn(spec, vx, vy) - turn))"  # 回す角が、1 tickに動く上限
BLOCKS_NEAR = "    return hypot(px - share * dx, pz - share * dz) < radius + half_width\n"  # 景観物の円が、車を隠すかを決める所
CAMERA_CHECK = "TableDef(ONE_TABLE, CAMERA_FIELDS, camera.camera_problems)"  # 読み込み検査が、カメラの項目をまたぐ検査を持つ所
BUMPER_LOOK_AHEAD = '"look_ahead_m": 30.0'  # 実物のカメラの、バンパーの注視点
CAR_POSE_OF = "    return CarPose(car.x, sim.height, car.z, car.heading, sim.pitch, sim.roll, view_turn)\n"  # 世界から、車の姿勢を作る所
PILLAR_LEFT_SIDE = "    left_x, left_z = -fz * PILLAR_SIDE_M, fx * PILLAR_SIDE_M\n"  # 判定用の柱の、左の向き
CHUNK_AHEAD = "    if ahead <= -radius:\n"  # 塊が見えるかの判定の、前方への射影
CHUNK_STEEP = "    if pose.pitch < -radians(CULL_STEEP_DEG):\n"  # 同じく、見下ろすカメラでは、左右を見ない所
CHUNK_HALF_WIDE = "    half = atan(tan(0.5 * radians(pose.fov_deg)) * aspect)\n"  # 同じく、横の画角の半分
BACKDROP_SHIFT = "    return int(floor(heading / TWO_PI * period_px)) % period_px\n"  # 背景を、右へずらす量
MESH_ROAD_QUAD = "                road_triangles += quad(a, a + 1, b + 1, b)\n"  # コースのメッシュの、路面の四角形（上向き）
MESH_WALL_QUADS = "            wall_triangles[wall_colour].extend(quad(a, b, b + 1, a + 1) + quad(a + 2, a + 3, b + 3, b + 2))\n"  # 同じく、右の壁と左の壁
# 最後の断面を、頭の断面へつなぐ所。
MESH_SEAM = "            near = self._ribbon_parts([rows[k % count] for k in inside], [outlines[k % count] for k in inside], stripes[first:last], self.mesh_strips, self.mesh_line)\n"
MESH_POINT = "        return self.x + self.nx * lateral, self.y + lateral * self.bank + lift_m, self.z + self.nz * lateral\n"  # 断面の点の、位置と高さ
MESH_GROUND_LOW = "min(min(row.height(row.left[2]), row.height(-row.right[2])) for row in rows)"  # 遠い地面の板の高さを決める、いちばん低い所
MESH_SLOPE_PART = ", (MESH_SLOPE, slope, slope_triangles),\n"  # 法面の部品を、並びに入れる所
MESH_BAR_BED = "                bed = row._replace(y=here.y + share * (there.y - here.y), bank=here.bank + share * (there.bank - here.bank))\n"  # 横切る帯の下の、路面の面
MESH_FAR_ENDS = "if k % stride == 0 or k in (first, last)]"  # 遠い版の断面を選ぶ所
MESH_FAR_WALL = "int(0.5 * (a + b) * spacing / self.mesh_wall_stripe) % 2"  # 遠い版の、壁の色を決める所
MESH_FAR_STEP_CHECK = "    if times < 1 or abs(far_step - times * step) > MESH_STEP_ROUNDING_M:\n"  # 遠い版の断面の間隔の検査
BOX_FIRST_FACE = "BOX_FACES = ((1, 2, 6, 5), "  # 箱の面の表の、頭の面（+x）
MARK_RIGHT_CENTER = "MARK_RIGHT: (0.0, 1.0, 1.5)"  # 判定用の、模型の右の印の中心（模型の座標。右が +Z）
FRONT_WHEELS = '        "front_left": (front_x, radius, -half_track), "front_right": (front_x, radius, half_track),\n'  # 車の形の、前の2輪の中心
# 車の形（cp_core/car_shape.py）と、見た目の値を作る所。
CAR_CAP_FORWARD = "if forward else (low_left, low_right, high_right, high_left)"  # 前後の蓋の、面の向きを決める所
CAR_FLOOR = "    _add_floor(faces, rings)\n"  # 床を作る所
CAR_MIRRORED_SPLIT = "                faces.quad(face, behind[k + 1], ahead[k + 1], ahead[k], behind[k])\n"  # 右の側面の、割る対角線を、左と鏡写しにする所
CAR_BURIES = "            if not section[key] < outer:\n"  # 断面の半幅が、車輪の外の面より小さいことを見る所
CAR_LAMP = "brake=brake_lamp_on(sim.command)"  # 世界から、ブレーキランプの値を作る所
CAR_SPIN = "spin=(rolled / shape.wheel_radius) % TWO_PI"  # 前へ動いた距離から、車輪の回転を作る所
CAR_SWAY_PITCH, CAR_SWAY_ROLL = "_limited(sway.pitch_per_g * car.axf", "_limited(sway.roll_per_g * car.ayf"  # 世界から、車体の揺れ（前後、左右）を作る所
CAR_CHECKS = "    return vehicle.spec_problems(entry) + car_shape.shape_problems(entry) or car_setup.setup_problems(\n"  # 読み込み検査が、車の項目をまたぐ検査を、続けて呼ぶ所
RING_RATE = "        return (self.count - 1) / span_s if span_s > 0 else None\n"  # 処理時間の輪が、区間が0以下なら「測れていない」を返す所
CAP_TENTHS = "    if value * 10 >= top:  # 無限大も、ここで頭打ちになる（丸める前に比べる。無限大は、整数に丸められない）\n        return top\n"  # 表示の桁の頭打ち
# 3Dの絵の判定（tools/scene_reference.py）。柱と印が、写るはずの側にあるかを決める行、空の画素の下限、パレットの照らし。
PROBE_PLACED = "        placed = offset10 < -margin10 if side == LEFT_OF_CENTER else offset10 > margin10 if side == RIGHT_OF_CENTER else -margin10 <= offset10 <= margin10\n"
SKY_FLOOR = "    return _count(sky) and sky >= low, "
PALETTE_SAME = "    ok = want_palette is not None and listed and seen == list(want_palette)\n"
PALETTE_LAST_COLOR = ", 14836871\n"  # 実物のパレットの、32番目の色（桃）
PALETTE_WHITE = "15848639"  # 実物のパレットの、白
PALETTE_UNSHADED = '"unshaded": [15, 30]'  # 実物のパレットの、陰影で暗くしない色の番号
# コースの、メッシュの寸法（どのコースも同じ値。作るのは tools/claude/track_file.py）。
LOOP_MESH = (
    '  "mesh": {"step_m": 4.0, "road_strips": 4, "line_m": 0.2, "kerb_stripe_m": 4.0, "start_line_m": 2.0, "seam_gap_m": 25.0, "seam_m": 0.6, '
    '"mark_gap_m": 8.0, "mark_m": 2.4, "mark_width_m": 0.16, "mark_sides": [0.17, 0.55], "wall_height_m": 0.9, "wall_stripe_m": 8.0, "chunk_m": 60.0, '
    '"far_step_m": 8.0, "far_turn_deg": 12.0, "far_line_m": 0.4, "near_m": 40.0, "slope_ratio": 1.5, "ground_drop_m": 0.05, "ground_tile_m": 100.0},\n'
)
KAZANE_ROOF_SECTION = '{"x_m": 0.05, "sill_half_m": 0.805, '  # 実物の車（カザネ）の、屋根の前の断面
SHIROGANE_REAR_ROOF_SECTION = '{"x_m": -0.7, "sill_half_m": 0.84, '  # 同じく、羽根の付く車（シロガネ）の、屋根の後ろの断面
KAZANE_HEIGHT = '"height_m": 1.24,'  # 同じく、カザネの全高
KAZANE_SHIFT = (  # 同じく、カザネの、ATが上げる回転数から、上げ時の合図まで
    '"shift_up_rpm": 7000.0,\n        "shift_down_k": 0.75,\n        "shift_down_first_k": 0.55,\n        "shift_ticks": 13,\n        "shift_cue_k": 0.93'
)
KAZANE_PAINT = '"paint": "red"'  # 同じく、カザネの車体の色

# --- 縦切りの描画（段0 区切り10の後半。3Dの場面、座標の変換、アプリの実描画、判定用の実描画、巡回の3Dの絵、走行の場面の筋書き） ---
RENDER_PY = "clipping_point/cp_app/render.py"
GROUND_NODE = "        self.ground = self._add(self.root, logic_primitive(cube, [ground]), GROUND_NAME)\n"  # 場面が、地面のノードを足す所
WEB_SMOKE_PY = "tools/web_smoke.py"
TOUR_SCENES = tool("tour", "--only", "scene")  # 3Dの絵だけを回す
WEB_DRIVE = tool("web_smoke", "--only", "drive")  # 走行の場面の筋書きだけを回す
WEB_REPLAY = tool("web_smoke", "--only", "replay")  # リプレイの場面の筋書きだけを回す
WEB_PLAY = tool("web_smoke", "--only", "play")  # キーで走行とリプレイまで進む筋書きだけを回す
# ブラウザ版でだけ、アクセルが、世界へ届かない（入力フレームの、アクセルの2つの値を0にする）。ブラウザ版でだけ、世界のtickが100になったら、ポーズが開く。
EVERY_TICK_ON_WEB = "        if sys.platform == 'emscripten':\n"
NO_THROTTLE_ON_WEB = rep(
    APP_PY, IN_UPDATE, EVERY_TICK_ON_WEB + "            import dataclasses\n\n            frame = dataclasses.replace(frame, throttle_analog=0.0, throttle_digital=0)\n" + IN_UPDATE,
)
# ブラウザ版でだけ、右のキーの、押した瞬間が届かない（選択の画面で、車が替わらない）。
NO_RIGHT_KEY_ON_WEB = rep(
    APP_PY, IN_UPDATE, EVERY_TICK_ON_WEB + '            import dataclasses\n\n            frame = dataclasses.replace(frame, pressed=frame.pressed - {"right"})\n' + IN_UPDATE,
)
PAUSE_OPENS_ON_WEB = rep(
    APP_PY, IN_UPDATE,
    IN_UPDATE + EVERY_TICK_ON_WEB + "            if self.flow.session is not None and self.flow.session.tick == 100:\n                self.flow.request_pause()\n",
)
KEY_DOWN = '      await within(page.keyboard.down(step.key), ASK_TIMEOUT_MS, "page.keyboard.down");\n'  # ブラウザの実行役が、キーを押す所
TAKE_SHOT = "      shots.push({ name: step.shot,"  # ブラウザの実行役が、途中の絵を撮る所
TIMED_FIRST = "    done = {name: run_one(name) for name in names if name in TIMED}\n"  # 線を見る筋書きを、先に、1本ずつ回す所
UNTIMED_LATER = "    others = [name for name in names if name not in TIMED]\n"  # 同時に回す筋書きを、選ぶ所
MEASURE_LATER = "        return self\n"  # 測り直しを、呼んだ側へ返す所
FLIP_Z = "tuple((x, y, -z) for x, y, z in points)"  # 座標の変換の、z の反転
SWAP_ORDER = "tuple((a, c, b) for a, b, c in triangles)"  # 座標の変換の、頂点の順の入れ替え
CAR_HEADING = ".rotate_y(degrees(car.heading))"  # 車の姿勢の、向き
CAR_PITCH, CAR_ROLL = ".rotate_z(degrees(car.pitch))", ".rotate_x(degrees(car.roll))"  # 同じく、前後の傾きと、左右の傾き
CAR_PLACE = "to_cube(((car.x, car.y, car.z),))"  # 同じく、位置（路面の高さつき）
CAMERA_FLIP = "        (eye, aim), _ = to_cube((eye_pose.eye, eye_pose.target))\n"  # カメラの目と注視点を、座標の変換に通す所
MODEL_SHAPES = "(part.vertices, part.triangles, uvs_of(part))"  # 模型の座標の形を、そのまま渡す所
# 車の見た目（cp_app/render.py）。舵、左右の車輪の回転、尾灯の色、揺れ、車輪を車の根に置く所、車体の色と UV、影。
WHEEL_STEER = "        placed = placed.rotate_y(degrees(look.steer))\n"  # 前輪に、舵を掛ける所
WHEEL_LEFT = "        return placed.rotate_y(180.0).rotate_z(degrees(look.spin))\n"  # 左の車輪を裏返して、回す所
WHEEL_RIGHT = "    return placed.rotate_z(-degrees(look.spin))\n"  # 右の車輪を、回す所
LAMP_ROLE = "car_shape.TAIL_ON_ROLE if look.brake else car_shape.TAIL_OFF_ROLE"  # 尾灯の色を決める所
BODY_PITCH, BODY_ROLL = ".rotate_z(degrees(look.pitch))", ".rotate_x(degrees(look.roll))"  # 車体の揺れの、前後と、左右
WHEEL_PARENT = "(self._add(root, wheel, WHEEL_NAME, skin), center, "  # 車輪を、車の根の下に置く所
CAR_SKIN = "        skin = make_skin(self.pyxel, shape.paint)\n"  # 車の色見本の絵を作る所
SHOW_ONE_CAR = "            car.root.visible = car is self.car\n"  # 場面が、見せる1台を切り替える所
MAKE_A_CAR_ONCE = "        if car_id not in self.cars:\n"  # 場面が、初めての車だけを作る所
LAMP_SKIN = "        paint_face(shown.skin, "  # 描く口が、見せている車の絵に、尾灯を塗る所
PAINTS_OF_THE_CAR = "{paint: car_pixels.count(palette.number(paint)) for paint in self.paints}"  # 判定が、車の画素の中の、車体の色を数える所
APP_SET_CAR = "            self.scene.set_car(shown.car_id)  # 初めての車なら、ここで作る\n"  # アプリが、描くときに、映すものの車を、場面に見せさせる所
APP_NEVER_SETS_THE_CAR = (rep(APP_PY, APP_SET_CAR, ""),)  # アプリが、場面の車を、替えない
CAR_PAINT_MOST = "all(count < seen[paint] for name, count in seen.items() if name != paint)"  # 確かめ car_paint が、期待する色が、いちばん多いことを見る所
BODY_UVS = "model_primitive(cube, shape.body, _skin_uvs)"  # 車体の UV を、車の色見本の絵から取る所
SHADOW_ELLIPSE = "            self.elli(flat, car_shape.SHADOW_LENGTH_M, car_shape.SHADOW_WIDTH_M, palette.BLACK)\n"  # 影の楕円を描く所
SHADOW_FIRST = "        root.add_child(shadow)\n"  # 影を、車の根の最初の子にする所
CAR_ROOT_ADDED = "        self.root.add_child(root)\n"  # 車の根を、場面に足す所（車輪を足した後）
SHOWN_PY = "clipping_point/cp_core/shown.py"
SHOWN_LOOK = "car_look_of(world, self._shape_of(world.car_id), rolled)"  # 映すものの、車の見た目を作る所（走行も、リプレイも）
SHOWN_ALWAYS_AT_REST = rep(SHOWN_PY, SHOWN_LOOK, "CarLook(0.0, 0.0, False, 0.0, 0.0)")
APP_TAKES_SHOWN = "tuple(canvas.commands), self.flow.shown())\n"  # アプリの実描画が、映すものを引く所
FLOW_SHOWS_THE_RACE = "            return self._showing.shown(self.session, self.viewpoint, self.view_turn, self._rolled)\n"  # 画面の状態が、走行の、映すものを作る所
TOUR_LOOK = "SCENE_LOOKS.get(name, REST)"  # 巡回が、見本の、車の見た目を引く所
SHOW_CAR = "            node.visible = CAR in layers\n"  # 描く口が、車を見せるか隠すかを決める所
SHOW_CHUNK = "            visible = TRACK in layers and camera.chunk_visible(*place, ASPECT)\n"  # 同じく、塊
SHOW_NEAR = "            near = camera.chunk_near(*place, self.track.mesh_near)\n"  # 塊を、近い版で描くか、遠い版で描くかを決める所
BLIT_BACKDROP = "            target.blt(left, top, backdrop, 0, 0, period, rows)\n"  # 背景の絵を写す所
VIEW_BACKDROP = "self._blit_backdrop(target, self.views[view].backdrop, eye_pose)"  # 描く口が、視点ごとの背景の絵を選ぶ所
VIEW_SPEC = 'camera.spec_from_entry(self.data.entry("cameras", name))'  # 場面が、視点ごとのカメラの値を引く所
BUMPER_LAYERS = "    camera.BUMPER: (BACKDROP, GROUND, TRACK),\n"  # バンパーで、ふだん描くもの
BUMPER_DRAWS_THE_CAR = rep(RENDER_PY, BUMPER_LAYERS, BUMPER_LAYERS.replace("TRACK)", "TRACK, CAR)"))
# 景観物（cp_core/scenery.py と、cp_app/render.py の、置く所、見え隠れ、三角形の数え）。
SCENERY_PY = "clipping_point/cp_core/scenery.py"
AKANE_TREE = '{"kind": "tree", "s_m": 1735.0, "lateral_m": 16.0, '  # アカネ・ショートの、頭の木
SCENERY_ROAD = "            found = course.road_at(x, z)\n"  # 置く点が、どこかの道の壁の内かを見る所
SCENERY_FOUND = "            if found is not None:\n"  # 同じく、内なら、問題にする所
SCENERY_CHECKS = "    return track.shape_problems(entry) or scenery.scenery_problems(entry, track.build_track(entry))\n"  # 読み込み検査が、コースの2つの検査を呼ぶ所
SIGN_SPOTS = "BOARD_SPOTS = ((1.0, 1.0), (0.0, 1.0), (0.0, 0.0), (1.0, 0.0))\n"  # 看板の板の4つの角の、絵の中の位置
SIGN_FACING = "    facing = (-cos(heading), -sin(heading))  # 走ってくる車の側\n"  # 看板の、表の向き
SIGN_LOW = " + course.mesh_wall_height + SIGN_GAP_M  # 板の下端\n"  # 看板の板の、下端の高さ
TREE_PLACE = "            (place,), _ = to_cube((item.sprite.position,))\n"  # 木の位置を、座標の変換に通す所
SPRITE_KEY = ", colkey=palette.BLACK)"  # カメラを向く板を、番号0を抜いて描く所
SHOW_SCENERY = "            seen = TRACK in layers and camera.chunk_visible(pose, *item.center, item.radius, ASPECT)\n"  # 景観物が、画面の内かを決める所
SCENERY_HIDES_CAR = "            node.visible = seen and not self._hides_car(item, view, pose, car)\n"  # 同じく、車を隠す物を、隠す所
SPARES_THE_BEAM = "not item.over_road and "  # 車を隠すかの判定から、ゲートの梁を外す所
COUNT_SCENERY = "                drawn += item.triangle_count\n"  # 見えている景観物の三角形を、数えに入れる所
BACKDROP_WAVES = '"waves": 3, '  # 実物のパレットの、遠い尾根の、1周の波の数
SET_PALETTE = "    pyxel.colors[:] = list(colors.colors)\n"  # パレットを差し替える所
JUDGE_RESTORE = "        finally:\n            self.show(normal, view, eye_pose, car)\n"  # 判定の後に、柱と印を隠して、コースと車を戻す所
APP_DRAW_SCENE = "            self.scene.draw(self.back, shown.view, shown.camera, shown.pose, shown.look)\n"  # アプリの実描画が、3Dを描く所
APP_NO_WORLD = "            self.scene.clear(self.back)\n"  # アプリの実描画が、映すものが無いときに、裏画面を黒で消す所
APP_JUDGE_VIEW = "rects, shown.view, shown.camera, shown.pose"  # アプリが、判定用の実描画へ、視点と、カメラの位置と向きを渡す所
SHOWN_VIEW, FROM_THE_BUMPER = "shown.view, shown.camera", '"bumper", self.scene.pose("bumper", shown.pose)'  # 視点と、カメラ。どちらも、バンパーに替える
APP_DRAWS_FROM_THE_BUMPER = rep(APP_PY, APP_DRAW_SCENE, APP_DRAW_SCENE.replace(SHOWN_VIEW, FROM_THE_BUMPER))
APP_JUDGES_FROM_THE_BUMPER = rep(APP_PY, APP_JUDGE_VIEW, APP_JUDGE_VIEW.replace(SHOWN_VIEW, FROM_THE_BUMPER))
TOUR_VIEW = "    name, view = sample[:2]\n"  # 巡回が、見本の視点を引く所
TOUR_DRAW_VIEW = "    scene.draw(shot, view, eye_pose, car, look)\n"  # 巡回が、3Dの絵を描く所
TOUR_JUDGE_VIEW = "    judged = scene.judge(read_pixels(shot), (), view, eye_pose, car, look)\n"  # 巡回が、3Dの絵を判定用に描く所
TOUR_CAMERA, FROM_BEHIND = "view, eye_pose", "CHASE, scene.pose(CHASE, car)"  # 見本の視点とカメラ。どちらも、後方追従に替える
TOUR_PLAN_VIEW = "{sample[0]: sample[1] for sample in "  # 道具 tour が、見本の視点（期待を引く視点）を読む所
VIEW_CHECK = "    return view in VIEW_WANTS and seen == view, "  # 判定が、結果の視点と、道具の側の視点を比べる所
SCENE_BUMPER_NO_CAR = "(car >= car_low if want.car else car == 0)"  # 判定が、車の写らない視点で、車の画素が0かを見る所
NOT_SEEN_PROBE = "            if type(pixels) is not int or pixels != 0:\n"  # 判定が、写らないはずの印の、画素が0かを見る所
APP_REDRAW = "        self.render()\n        if self.drawn.shown is None:\n"  # 判定の前に、裏画面を、いまの画面の状態で描き直す所
APP_BUILD_SCENE = "        self.scene.build(probes=self.checked, clock=time.perf_counter)\n"  # アプリが、場面を組む所
APP_UPDATE_RING = "        self.update_ring.add(started_s, ended_s)\n"  # アプリが、更新1回の時間を、処理時間の輪へ足す所
PERF_TEXTS = "        canvas.text(72, 17, times, COL_TEXT)\n        canvas.text(72, 25, rates, COL_TEXT)\n"  # debug の、処理時間の2行
TOUR_SCENE_LOOP = "        for sample in SCENE_SHOTS[scene.track.track_id]:"  # 巡回が、3Dの絵の見本を順に回す所
TOUR_SCENE_SAVE = "    shot.save(os.path.join(shot_dir, file), SHOT_SCALE)\n"  # 巡回が、3Dの絵を保存する所
DRIVE_PROBE = '"warmup_ticks": warmup_ticks, "script": script_value, "start": scenario.start.as_value()})'  # 走行の場面の筋書きが、台本と、開始の指定を渡す所
SCENE_CAR_BUDGET = '  "scene_car_min_px": 3000,\n'  # 道具の値の、車の画素の下限
DRAW_RENDER = "            self.render()\n"  # draw() の中の、周期の中の実描画（scene_report() の描き直しは、字下げが浅い）
# 周期の中の実描画を、最初の1回だけにする。検証の口があるときにだけ、呼ぶ。
RENDERS_ONLY_ONCE = rep(APP_PY, DRAW_RENDER, "            if self.renders == 1:\n                self.render()\n")
RENDERS_ONLY_WHEN_CHECKED = rep(APP_PY, DRAW_RENDER, "            if self.checked:\n                self.render()\n")
# 周期の中の実描画だけが、覚えた値と違う絵を描く（描いた後に、別の視点か、0.5 m 先の姿勢で、描き直す）。結果を書く直前の描き直しは、正しい。
CYCLE_DRAWS_AGAIN = (
    DRAW_RENDER + "            shown = self.drawn.shown\n            view, pose = {view}, {pose}\n"
    "            self.scene.draw(self.back, view, self.scene.pose(view, pose), pose, shown.look)\n            execute(self.drawn.commands, self.back)\n"
)
CYCLE_DRAWS_ANOTHER_VIEW = rep(APP_PY, DRAW_RENDER, CYCLE_DRAWS_AGAIN.format(view='"bumper"', pose="shown.pose"))
CYCLE_DRAWS_ANOTHER_POSE = rep(APP_PY, DRAW_RENDER, CYCLE_DRAWS_AGAIN.format(view="shown.view", pose="replace(shown.pose, x=shown.pose.x + 0.5)"))
# ふつうの起動（検証の口が無い）でだけ、3Dを描かない。
NO_3D_ON_A_PLAIN_START = rep(APP_PY, APP_DRAW_SCENE, APP_DRAW_SCENE.replace("            self.scene.draw(", "            if self.checked:\n                self.scene.draw("))
# 世界が無いのに、3Dを描く（スタート位置の絵が、メニューの下に出る）。
SCENE_WITHOUT_A_WORLD = rep(
    APP_PY, APP_NO_WORLD,
    "            from cp_core import camera, car_shape\n\n            car = camera.car_pose_at(self.scene.track, *self.scene.track.start_pose())\n"
    "            self.scene.draw(self.back, camera.CHASE, self.scene.pose(camera.CHASE, car), car, car_shape.REST)\n",
)
# debug を、タイトルにも重ねる（世界が無いので、見本データの値で）。タイトルに、余計な2Dの絵が出る誤りの見本。
DEBUG_ON_THE_TITLE = rep(
    APP_PY, RENDER_HEAD,
    '        if self.flow.session is None:\n            from cp_ui import fixtures\n\n            views = (*views, (SCREEN_DEBUG, fixtures.build("debug", "typical")))\n' + RENDER_HEAD,
)
DRAW_BACKDROP_SHIFT = "        shift = camera.backdrop_shift_px(pose.heading, period)\n"  # 描く口が、背景をずらす量を決める所
# 背景をずらす量に、度を渡す（単位の取り違え）。
BACKDROP_SHIFT_IN_DEGREES = rep(RENDER_PY, DRAW_BACKDROP_SHIFT, DRAW_BACKDROP_SHIFT.replace("pose.heading", "degrees(pose.heading)"))
# 車の向きの符号を、逆にする（描画の試作の決まり。向きが増えると、右旋回）。向き0では、同じ絵になる。
HEADING_SIGN_FLIPPED = rep(RENDER_PY, CAR_HEADING, ".rotate_y(-degrees(car.heading))")
# カメラの目と注視点だけ、座標の変換を通さない（z を反転しない）。z=0 では、同じ絵になる。
CAMERA_NOT_FLIPPED = rep(RENDER_PY, CAMERA_FLIP, "        eye, aim = eye_pose.eye, eye_pose.target\n")
# 車を、いつも隠す。
CAR_NEVER_SHOWN = rep(RENDER_PY, SHOW_CAR, "            node.visible = False\n")

# --- 走行音（段1 区切り9） ---
AUDIO_MODEL_PY = "clipping_point/cp_core/audio_model.py"
AUDIO_PY = "clipping_point/cp_app/audio.py"
AUDIO_JSON = "clipping_point/data/audio.json"
AUDIO_TOOL_PY = "tools/audio_check.py"
CAPTURE_AUDIO_JS, HIDE_TAB_JS = "tools/web/capture_audio.js", "tools/web/hide_tab.js"
AUDIO_CHECK = tool("audio_check")  # 音の回帰。鳴らして録る（1件で約15秒）
WEB_TAB = tool("web_smoke", "--only", "tab")  # 走行中にタブが隠れて戻る筋書きだけを回す
ENGINE_CENTS = "log2(max(rpm, 1.0) / values.ref_rpm)"  # 回転数から、高さを出す式
ENGINE_CENTS_REVERSED = rep(AUDIO_MODEL_PY, ENGINE_CENTS, "log2(values.ref_rpm / max(rpm, 1.0))")
SHIFTING_THROTTLE = "        throttle = 0.0 if car.shift_left > 0 else heard.command.throttle\n"  # 変速中は、アクセルを0とみなす所
SLIP_SIZE = "max(abs(side), abs(along))"  # 使用率の、大きさを見る所
SKID_STOPS = "            self._skidding = self._low_ticks < values.skid_off_ticks\n"  # スキールが、鳴り止みを決める所
OFF_ROAD_FIRST = "        if off_road or speed < values.skid_min_speed:\n"  # 路外か、遅いときに、スキールを止める所
MODEL_STARTS_OVER = "        if sounds is None:\n            self._start_over()\n"  # 音なしで、状態を始まりに戻す所
CONTACT_WAITS = "            self._contact_wait = values.contact_gap_ticks\n"
SHIFT_AFTER_CONTACT = "        if sounds.shifted and not (self._effect == CONTACT and self._effect_left > 0):\n"  # 接触の音の間は、変速の音を出さない所
KERB_HOLDS = "        if self._effect_left == 0:\n"  # 効果音の間は、縁石の真偽を替えない所
HEARD_FROM = "    return Heard(sim.car, sim.spec, sim.command, sim.wheel_surfaces, sim.impact, shifts)\n"  # 世界から、音に要る値を作る所（アプリも、参照も使う）
ENGINE_NOTE = "@4 V127 @GLI1{*,*} O0 L24 C"  # 過給の無い車の、エンジンの音符
ROUGH_MML = '"T600 Q100 @7 V127 O7 L24 C"'  # 芝とグラベルの走行音
PLAYER_NEEDS_A_NOTE = "        if sound.total_sec() == 0.0:\n            raise ValueError(f\"the MML has no note: {mml!r}\")\n"  # 音符の無い MML を、起動時に止める所
PLAYER_SCALE = "        self._scale = volume / VOLUME_MAX\n"  # 音量の設定
PLAYER_WRITES = "            channel.detune, channel.gain = sound.cents, sound.gain * self._scale\n"  # 続く音の、高さと大きさを書く所
PLAYER_STARTS = "            if changed:\n                channel.play(self._loops[name], loop=True)\n"  # 続く音を、鳴らし始める所
PLAYER_KERB_STOPS = "            else:\n                channel.stop()\n            self._kerb_on = kerb\n"  # 縁石のループを、止める所
PLAYER_KERB_GAIN = "        elif kerb and ended:\n"  # 効果音が終わったtickだけ、縁石の大きさを書く所
PLAYER_EFFECT = "            channel.play(self._effects[effect.name], resume=True)\n"
PLAYER_SILENCE = "                for number in (CH_ENGINE, CH_TYRE, CH_EFFECT):\n"  # 音なしで、止めるチャンネル
PLAYER_STOP_ALL = "        self._pyxel.stop()\n        self._forget()\n"  # 外からの合図で、全部を止める所
IN_AUDIO = "        self.audio.step(self.sound(held_ticks))\n"  # アプリが、音の要求を作って、鳴らす所
HEARD_ONLY_WHEN_MOVED = "        if self.flow.held_ticks != held_before:\n"  # アプリが、世界を進めなかった更新を、音なしにする所
ONLY_GEAR_EVENTS = " if event.kind in GEAR_EVENTS)"  # アプリが、周回の出来事を、音へ渡さない所
TAB_FRAME = "        frame = self.tab.frame_for(self.flow, self.read_frame())  # タブが隠れていたら、ここでポーズを開くか、再生を止める\n"  # アプリが、隠れた合図の旗を読む所
TAB_STOPS_SOUND = "        self._stop_sound()\n"  # 合図の中で、音を止める所
TAB_TAKES_FLAG = "        hidden, self._hidden = self._hidden, False\n"  # 旗を読んで、下ろす所
TAB_EMPTY_PRESS = "        return replace(frame, pressed=frozenset()) if hidden and flow.request_pause() else frame\n"  # ポーズを開いた更新で、押した瞬間を空にする所
TAB_PAGE_HIDE = '        js.window.addEventListener("pagehide", self._proxies[1])\n'
SIM_IMPACT = "        self.impact = 0.0 if self.on_wall else impact"  # 世界が、当たり始めの速さを置く所
AUDIO_LOST = "    if lost:\n        print(f\"  audio: 録れていない所がある"  # 道具が、録れていない回を、調べずに終える所
AUDIO_LOST_LIST = '    lost = ["length"] if recorded < RECORDED_MIN_SHARE * fed * RATE else []\n'
RECORDS_TO_NOWHERE = rep(AUDIO_TOOL_PY, 'SDL_AUDIODRIVER="disk"', 'SDL_AUDIODRIVER="dummy"')  # 録らない音の出口（鳴らす側は、同じに動く）
# --- リプレイを録ること（段2 区切り1） ---
REPLAY_PY = "clipping_point/cp_core/replay.py"
REPLAY_GATHERS = "        self._marks = [before or mark for before, mark in zip(self._marks, now)]\n"  # 真偽の印を、3 tickの分、まとめる所
REPLAY_USES_UP = "        self._marks, self._jump = [False] * 5, False\n"  # 録った後に、溜めた印を消す所
REPLAY_JUMP_FIELD = "            lamp, self._jump, abs_active,"  # 回分に、補間しない印を入れる所
REPLAY_RETURNS = "        self._marks, self._jump = [False] * 5, True\n"  # コース中央へ戻した後の、印の扱い
REPLAY_APPLIES = "            self._head = advance(self._head, self._events[gone])\n"  # 捨てる出来事を、頭の状態へ当てる所
REPLAY_LIMITS = "        while self.count > COUNT_MAX or len(self._events) > EVENT_MAX:\n"  # 回分の数と、出来事の数の上限
REPLAY_KEEPS_HALF = "self.count - dropped < COUNT_KEEP"  # 周で捨てると、残りが少なすぎるかを見る所
REPLAY_AHEAD = "for event in self._events if event.kind in LAP_STARTS)"  # 上限を超えたときに、次の周の始まりを探す所
REPLAY_VOIDS = "    if event.kind == RECOVER and head.lap_start is not None:\n"  # 頭の状態が、コース中央へ戻した周を、無効にする所
REPLAY_ACCEL_LAT = '{"name": "accel_lat", "type": "b", "step": 125, "unit": "1e-4 g", "low": -127, "high": 127}'  # 形の表の、左右の加速度の行
REPLAY_CONTACT = "        if judged.contact:\n"  # 音にすると決めた接触だけを、録る所
REPLAY_CLAMP = "            tick, sub = min((event.tick, event.sub), last)\n"  # 最後の回分より後の出来事を、寄せる所
REPLAY_CROSSING = "ceil(event.time_s * TICK_HZ * SUBS - 1e-6)"  # ラインを越えた時刻を、切り上げる所
JUDGE_KERB = "        kerb = car.speed >= values.kerb_min_speed and heard.surfaces.count(SURFACE_KERB) >= values.kerb_wheels\n"  # 音の判定が、縁石を見る所
FLOW_OPENS_PAUSE = "            self._push(SCREEN_PAUSE)\n"  # 画面の状態が、ポーズを開く所
FLOW_TO_TITLE = "        elif item == ITEM_TITLE:  # 録っていたものは、捨てる\n"  # ポーズの TITLE
FLOW_LAST_RUN = "made or self._last_replay"  # FINISH で、直前の走りを決める所
FLOW_TELLS_RETURN = "                self._recorder.after_recover(self.session)\n"  # RETURN TO TRACK を、録る係へ伝える所
REPLAY_SNAPSHOT_PY, REPLAY_JSON = "tools/replay_snapshot.py", fingerprint.replay_snapshot.SNAPSHOT  # 録ったリプレイの写しと照らす所と、その写し
REPLAY_STEER_ROW = '"name": "steer", "type": "b", "step": 5'  # 形の表の、舵の行
REPLAY_ANOTHER_STEER = rep(REPLAY_PY, REPLAY_STEER_ROW, REPLAY_STEER_ROW.replace("5", "4"))  # 舵の刻みを変える（形の表も、録る値も変わる）
REPLAY_FORMAT_RAISED = rep(REPLAY_PY, "FORMAT = (0, 1)", "FORMAT = (0, 2)")
REPLAYS_COMPARED = "    replay_lines = replay_snapshot.compare(recorded_replays, replays, unmade)\n"  # 道具が、録ったリプレイを、写しと照らす所
SNAPSHOTS_MISSING = "    if missing:\n"  # 道具が、写しが無いときに、照らさずに終える所
REPLAY_NOT_RAISED = '    if recorded is None or now["format"] > recorded["format"]:\n'  # 形式バージョンの上げ忘れを見ない場合
# --- リプレイの画面（段2 区切り3） ---
REPLAY_SCREEN_PY = "clipping_point/cp_core/replay_screen.py"
FLOW_OFFERS_REPLAY = "replay=made is not None"  # FINISH で、リザルトに REPLAY を並べるかを決める所
FLOW_CLOSE = "        self._stack = self._stack[:-1]\n"  # いちばん上の画面を閉じる所（下の画面のカーソルは、残る）
FLOW_POINTS_FIRST = "        self._point(0)  # 下の画面も、始めの項目から（そのまま決定をくり返せば、走行へ進める）\n"  # 操作設定を閉じたときに、下の画面を、始めの項目へ戻す所
FLOW_HOLDS_REPLAY = "            self._replay.hold()\n"  # 操作のメニューを開いたときに、再生を止める所
FLOW_TAB_HOLDS = "        return self.screen == SCREEN_REPLAY and self._replay.hold()\n"  # タブが隠れたときに、再生を止める所
FLOW_REPLAY_STEP = "            self._step_replay(replay_action(frame.pressed))\n"  # リプレイの画面を進める所
FLOW_REPLAY_ACTS = "            self._replay.step(action)\n"  # リプレイの画面で、操作1つを行って、再生を進める所
FLOW_SHOWS_THE_REPLAY = "            return self._showing.shown(moment, self._replay.camera, self._turned(moment.turn), moment.rolled)\n"  # 画面の状態が、リプレイの、映すものを作る所
FLOW_MAPS_REPLAY = "        self._map_the_course(self._replay.playback.moment().track)  # 世界は、無い。コースの表は、再生が持つものから\n"  # リプレイのコースの略図にする所
FLOW_COVERS_REPLAY = "SCREEN_RESULT: True, SCREEN_REPLAY: True"  # リプレイが、下のリザルトを覆うか
REPLAY_ORDER = '("back", "pause", "confirm", "view", "shift_up")'  # リプレイの画面で、先に見るボタンの順
REPLAY_GOES_ON = "            self._playback.resume()\n"  # 操作のメニューを閉じたときに、同じ速さで続ける所
REPLAY_HUD = "race_view(moment, course, moment.finished, False)"  # リプレイの画面の、HUDの値を作る所
APP_ASKS_REPLAY = "            heard = self.flow.replay_heard()\n"  # アプリが、世界を進めなかった更新の、音の値を引く所
# アプリが、音の値が無い更新に、前の値を渡す（メニューや一時停止の間も、鳴り続ける）。
SOUND_OF_THE_REPLAY_GOES_ON = rep(APP_PY, APP_ASKS_REPLAY, '            heard = self.last = self.flow.replay_heard() or getattr(self, "last", None)\n')
APP_SHOWN = "tuple(canvas.commands), self.flow.shown())"  # アプリが、描くものに、映すものを入れる所
APP_REPORTS_REPLAY = '"replay": None if opened is None else opened.summary(),'  # アプリが、結果に、開いているリプレイの要約を入れる所
# 結果の、録った回分の数と要約値を、開いている物からでなく、直前の走りから写す（この筋書きでは、同じ物なので、値は変わらない）。
REPLAY_COPIED_FROM_THE_LAST_RUN = rep(
    APP_PY, APP_REPORTS_REPLAY,
    '"replay": None if opened is None else {**opened.summary(), "count": flow.last_replay.count, "content_crc": flow.last_replay.content_crc},',
)
APP_METERS_UPDATE = "            self.meter.on_update(started_s, ended_s, self.flow.screen)"  # アプリが、更新の時間を、画面の名と一緒に渡す所
# 処理時間を、いつも走行の画面のものとして渡す。
TIMES_ALL_IN_THE_RACE = (
    rep(APP_PY, APP_METERS_UPDATE, APP_METERS_UPDATE.replace("self.flow.screen", '"race"')), rep(APP_PY, METER_RENDER, METER_RENDER.replace("self.flow.screen", '"race"')),
)
REPLAY_STEPS = '            playback.change_speed(1 if action == "right" else -1)\n        playback.step()\n'  # リプレイの画面の中身が、操作の後に、再生を進める所
# リプレイの絵を、走行の視点で描く。世界が無ければ、3Dを描かない。
REPLAY_FROM_THE_VIEWPOINT = rep(FLOW_PY, FLOW_SHOWS_THE_REPLAY, FLOW_SHOWS_THE_REPLAY.replace("self._replay.camera", "self.viewpoint"))
NO_3D_WITHOUT_A_WORLD = rep(APP_PY, APP_SHOWN, "tuple(canvas.commands), None if self.flow.session is None else self.flow.shown())")
# ブラウザ版でだけ、リプレイが、開いたとたんに閉じる（リザルトのまま）。
REPLAY_CLOSES_ON_WEB = rep(APP_PY, IN_UPDATE, IN_UPDATE + EVERY_TICK_ON_WEB + '            if self.flow.screen == "replay":\n                self.flow._leave_replay()\n')
FLOW_WATCHED = flow_scenarios.scenario_named("flow_replay")  # リプレイで終わる、画面を進める筋書き
REPLAY_WORDS = f"replay={FLOW_WATCHED.replay_count}/{FLOW_WATCHED.replay_pos}/{FLOW_WATCHED.replay_ticks}"  # その回の、最後の1行にあるはずの語
SCENARIO_MOVES = "        moves = name not in (OPEN_MENU, CLOSE_MENU)\n"  # 筋書きの参照が、操作のメニューを開け閉めした更新で、再生を進めない所
SCENARIO_HEARS = "            listener.play(playback.heard() if moves else None)\n"  # 筋書きの参照が、再生の音を、数えさせる所
SCENARIO_RETURNS = "                    recording.returned(sim)\n"  # 筋書きの参照が、コース中央へ戻したことを、録る係へ伝える所
RUN_REPLAY_NUMBERS = " and not off,\n"  # 道具 run が、リプレイの値を、筋書きの数とも照らす所
WEB_TIMES_OF_THE_REPLAY = '*timing_checks(timed_on(result, "replay"), budgets)'  # 煙テストが、リプレイの間の処理時間を、線と照らす所
WEB_AGAIN_BY_THE_REPLAY = '    return checks, timed_on(result, "replay"), [fact], ""\n'  # 煙テストが、測り直しの判断へ、リプレイの間の値を渡す所
WEB_ENDED_IN_REPLAY = ' and isinstance(data.get("replay"), dict)\n'  # 煙テストが、デスクトップ版の、リプレイで終わる回を、参照に使ってよいかを見る所
BAND_GUIDED = "    guided = view.paused or view.pos_ms < GUIDE_MS\n"  # 再生の帯の、案内の行を出す条件
BAND_FILLED = "BAND_W * view.pos_ms // max(1, view.length_ms)"  # 進みの棒の、塗る長さ
DRAW_LAYERS = "        layers = self.views[view].layers if layers is None else layers\n"  # 描く口が、受けたカメラの位置を使い始める前の所
# --- リプレイの再生（段2 区切り2） ---
PLAYBACK_PY = "clipping_point/cp_core/playback.py"
PLAYBACK_RESUMES = "        self._paused, self._sounding = self._at_the_edge(), False\n"  # いまの速さのまま、動かす所
PLAYBACK_TURN = "turn=between(here.turn, there.turn)"  # その時点の、カメラを回す角
PLAYBACK_FOLDS = "    return (after - before + HEADING_COUNT // 2) % HEADING_COUNT - HEADING_COUNT // 2\n"  # 向きの差を、近い側へ折り返す所
PLAYBACK_CUTS = '*(bool(flags >> JUMP_BIT & 1) for flags in columns["flags"][1:])'  # 補間しない印を、切れ目にする所
PLAYBACK_SPEED = "            speeds.append(hypot(xs[after] - xs[before], zs[after] - zs[before]) / span_s if after > before else 0.0)\n"  # 録ったtickの速さ
PLAYBACK_BOTH_SIDES = (  # 切れ目を見ずに、いつも前後1回分の差を使う
    "            left, right = max(index - 1, 0), min(index + 1, self._count - 1)\n"
    "            speeds.append(hypot(xs[right] - xs[left], zs[right] - zs[left]) * TICK_HZ / (max(right - left, 1) * replay.rate))\n"
)
PLAYBACK_ROLLS = "                total += (xs[index] - xs[before]) * cos(middle) + (zs[index] - zs[before]) * sin(middle)\n"  # 前へ動いた距離を足す所
PLAYBACK_HEADS = "-(-at // AT_PER_POS)"  # 周の頭の時刻を、再生位置へ切り上げる所
PLAYBACK_STOPS = "        self._paused = self._at_the_edge()\n        self._sounding = "  # 進めた後に、端で止まる所
PLAYBACK_STARTS = "        self._speed = max(0, min(len(SPEEDS) - 1, self._speed + step))\n        self._paused = self._at_the_edge()\n"  # 速さを替えて、動かす所
PLAYBACK_SOUNDS = "        self._sounding = self._speed == NORMAL and self._pos - before == POS_PER_TICK\n"  # 音を鳴らすtickかを決める所
PLAYBACK_PAUSES = "        self._paused, self._sounding = True, False\n"  # 外から止める所
PLAYBACK_KEEPS_GEAR = "between(here.rpm, there.rpm), here.gear, "  # 間のtickのギアを、手前の回分から取る所
PLAYBACK_KEEPS_COMMAND = "CommandState(here.throttle, 1.0 if here.lamp else 0.0, here.abs_active, here.tcs_active, here.counter)"  # 同じく、灯、印、アクセル
PLAYBACK_APPLIED = "self._lap_states[bisect_right(self._event_ats, at)]"  # 時刻までの出来事を、当てた状態を引く所
PLAYBACK_CLEARS = "            elif event.kind in (RESYNC, RECOVER):\n"  # 終えた周を、消す所
PLAYBACK_ENTERS = "index != before // self._gap and not self._cuts[index]"  # 変速の音のために、新しい回分に入ったかを見る所
PLAYBACK_CONTACTS = "self._contacts[bisect_right(self._event_ats, before):"  # 前の位置より後の、接触を引く所
PLAYBACK_HINT = " if self._near is not None and abs(at - self._near[0]) <= self._gap else None\n"  # 照会へ、前回の区間を渡すかを決める所
PLAYBACK_SETUP = 'car_setup.apply_setup(data.entry("cars", car.car_id), car.setup)'  # 録ったセッティングを、車の値に当てる所
FLOW_ROLLS = "        self._rolled += session.car.vx / TICK_HZ\n"  # 画面の状態が、前へ動いた距離を足す所
FLOW_WAITS = "        self.held_ticks += 1\n"  # 画面の状態が、世界を進めなかった更新を数える所
FLOW_ROLLED_AGAIN = "        self._rolled = 0.0\n        self._forget_the_run()\n"  # 新しい世界で、前へ動いた距離を0に戻す所
# --- スワイプの舵（スマホ） ---
TOUCH_PY, ADAPTER_PY = "clipping_point/cp_app/input_touch.py", "clipping_point/cp_app/input_pyxel.py"
WEB_SWIPE = tool("web_smoke", "--only", "swipe")  # スマホの形で開いて、画面をなぞる筋書きだけを回す
SWIPE_READ = "        swipe = self.touch.read(self.flow.screen == SCREEN_RACE)  # スワイプの舵は、走行の画面でだけ\n"  # アプリが、スワイプの舵を読む所
SWIPE_VALUE = "            return (self._origin - self._x) / self._full_px\n"  # 動かした量を、舵の値にする所
SWIPE_FOLLOWS = "        self._origin = min(max(self._origin, x - self._full_px), x + self._full_px)\n"  # 行き過ぎた分だけ、中心がついてくる所
SWIPE_LIFTED = "            self._let_go()\n            return\n"  # 舵の指が、1本も残っていないとき
SWIPE_NEWEST = "self._fingers[-1] if self._fingers"  # いちばん後に触れた指を、舵の指にする所
SWIPE_STILL_HERE = "[finger for finger in self._fingers if finger in here]"  # まだ触れている指を、残す所（舵の指が離れたら、残りが引き継ぐ）
SWIPE_DROPS_CROSS = "            down, hit = down & ~self._cross, hit & ~self._cross\n"  # 入力アダプタが、舵の指の下の十字キーを捨てる所
SWIPE_LEFT_HALF = "        if x >= self._js.window.innerWidth / 2:\n            return False\n"  # 舵の指を、左半分だけで受ける所
SWIPE_ENTERS = "            if entered:\n                self._origin = self._x\n"  # 触れたまま走行に入った指の、中心を取り直す所
SWIPE_KEEPS_ZERO = "        self.finger, self._left = None, self._release_ticks\n"  # 離した後に、0を返す長さを置く所
SWIPE_LOADS = "        self._observer.observe(cross)\n"  # 十字の絵の大きさが変わったら（読み込まれた、画面を回した）、ガイドを置き直す合図
SWIPE_HIDES_CROSS = '        self._cross.style.visibility = "hidden" if racing else "visible"\n'  # 走行中に、十字の絵を隠す所
# --- 操作設定（段1 区切り11の1回目）：保存の係、画面の状態が保存の係を呼ぶ時、世界の差し替え、データの版の見張り ---
VOLUME_RANGE = "VOLUME_MIN, VOLUME_MAX = 0, 10\n"  # 音量の範囲
PEDALS_ITEM = "    pedals: str = _item(OneOf(PEDALS))  # ペダルの割り当て\n"  # 操作設定の、割り当ての項目
LOAD_CONTROLS = "load(store, CONTROLS, default_controls)\n"  # 全部の鍵を読む所の、操作設定（渡された既定で読む）
CONTROLS_DEFAULT_INSIDE = "load(store, CONTROLS, ControlSettings(analog_levels=(3,) * 8, digital_levels=(3,) * 8, pedals=PEDALS_TRIGGER))\n"  # 既定を、モジュールの中の値にする
SET_ASIDE_ONE_KEY = "        store.quarantine(key.name)\n"  # 壊れた値を、退避する所
KEEPER_SKIPS = "            if value == self._known[key.name]:\n"  # 保存の係が、比べる元と同じ鍵を、飛ばす所
KEEPER_REFUSES = "            if key.name not in self._writable:\n"  # 保存の係が、書いてよくない鍵を、書かずに済ませる所
KEEPER_TELLS = "                notices.append(self._refusal(key))\n"  # 書いてよくない鍵の、替えた値が残らないことを、知らせる所
KEEPER_WHY = "        return NOTICE_NEWER_VERSION if got is not None and got[0] > key.version else NOTICE_NOT_SAVED\n"  # その文を選ぶ所
KEEPER_MOVES_ON = "            else:\n                self._known[key.name] = value\n"  # 保存の係が、書けた値を、比べる元にする所
FLOW_KEEPS = "        notice = self._keep(self._settings, self._controls)\n"  # 画面の状態が、保存の係を呼ぶ所
FLOW_TOLD = "        if notice:  # 起動時の文より新しいので、替える。書けたときは、前の文を消さない\n"  # 書けなかったときの文を、知らせにする所
FLOW_READ_NOTICE = "        self._notice = saved.notice\n"  # 画面の状態が、作られるときに、読み込みの知らせを受ける所
FLOW_SELECT_BACK = '        elif action == "back":\n            self._open(SCREEN_TITLE)\n'  # 選択の画面で、決定せずに戻る所
APP_LOADS_SAVED = "    saved = profile.load_all(store, default_controls(data))\n"  # アプリが、起動時に、保存を読む所
SIM_SWAP = "        self.control_params = controls.resolve(self._assists, options)\n        self.options = options\n        self.control.restart_assist()\n"  # 世界が、操作設定を差し替える所
SIM_SWAPPABLE = 'SWAPPABLE_OPTIONS = ("analog_levels", "digital_levels", "pedals")'  # 差し替えてよい項目
CONTROL_RESTART = "        self.brake_sent = self.throttle_sent = 0.0\n"  # 操作補正の状態が、アシストの欄を始まりへ戻す所の、終わり
RUN_PACK_FLOW_DRIVE = tool("run", "--pack", "extreme", "--scenario", "flow_drive")  # 試験用データを重ねて、値を替えて決定する筋書きを回す
VERSIONS_PY = "tools/data_versions.py"
VERSIONS_JSON = data_versions.SNAPSHOT  # データの版の写し
CHECK_VERSIONS = tool("check", "--only", "versions")
HEAVIER_CAR = rep(CARS_JSON, CAR_MASS, '"mass_kg": 961.0')  # 走りに効く値を、1つだけ変える（車）
GRIPPIER_TRACK = rep(AKANE_JSON, '"asphalt": {"mu": 1.0,', '"asphalt": {"mu": 1.01,')  # 同じく、コース
VERSION_RAISED = rep(CARS_JSON, CAR_VERSION, CAR_VERSION.replace(f": {KAZANE_VERSION},", f": {KAZANE_VERSION + 1},"))  # カザネの、データの版を上げる
VERSIONS_STALE = "            elif old != new:\n"  # 見張りが、版の違いを見る所
UPDATE_REFUSES = "    if forgotten or reshaped:\n"  # 写しの取り直しが、版の上げ忘れを断る所（データの版と、リプレイの形式バージョン）
UPDATE_NAMES_KEYS = "    kept = keys_with_the_same_version(read_schema_snapshot(root), current_schema())\n"  # 写しの取り直しが、形式バージョンの同じ鍵を探す所
# --- 操作設定の画面（段1 区切り11の2回目） ---
FLOW_PRESET = "            self._edited = replace(self._edited, **{group: getattr(self._presets, group)})\n"  # PRESET が、見せている扱いの組を戻す所
FLOW_SWAP = "                self.session.set_options(replace(self.session.options, **swapped))\n"  # 閉じたときに、いまの世界を差し替える所
FLOW_SWAP_START = "                self._start = replace(self._start, options=replace(self._start.options, **swapped))\n"  # 同じく、いまの走行の開始の指定へ入れる所
FLOW_CHANGED = "        changed, self._controls = self._edited != self._controls, self._edited\n"  # 開いた時と違うかを見る所
FLOW_CLOSES = "        self._save(replace(self._settings, **self._volumes, drift_camera=self._drift_camera, view=self.viewpoint))\n"  # 閉じたときに、保存の係を呼ぶ所
FLOW_FOLLOWS_SLIP = "        self._turn = camera.follow_slip(self._chase, self._turn, session.car.vx, session.car.vy)\n"  # 世界を進めたtickに、カメラを回す角を動かす所
FLOW_VIEW_TURN = "        return turn if self._drift_camera else 0.0\n"  # カメラを回す角を、入り切りを見て返す所（走行も、リプレイも）
FLOW_FORGETS = "        self._finished, self._backwards, self._turn = None, 0, 0.0\n"  # 車を置き直したときに、走りの続きの値を消す所
SETTINGS_KEY_LINE = 'SETTINGS = SavedKey("settings", 2, Settings, {1: _settings_from_1})'  # 設定の鍵の、形式バージョンと、移行の表
FLOW_SHOWN = "for name, cursor in self._drawn())\n"  # いちばん上の、覆う画面から、上だけを返す所（操作設定を開いている間は、それだけ）
FLOW_STEERS_DIGITAL = "        if session.control.steer_is_digital:\n            self._digital = True\n"  # 直近の走行の、舵の扱いを控える所
FLOW_VOLUMES = "        self._volumes = {row: getattr(saved.settings, row) for row in VOLUME_ROWS}"  # 読み込んだ設定から、音量を受ける所
FLOW_PEDALS = "        return PEDALS_TRIGGER if self.session is None else self.session.options.pedals\n"  # 入力アダプタへ渡す割り当て
FLOW_READ_SAVED = "        self._settings, self._controls = saved.settings, saved.controls  # いまの設定（決定した値）と、操作設定\n"  # 読み込んだ保存を受ける所
FLOW_RACE_IS_SHOWN = "        if below == SCREEN_RACE:\n"  # 画面の状態が、走行の、映すものを作る条件
APP_VOLUME = "        self.audio.set_volume(self.flow.sfx_volume)\n"  # アプリが、更新のたびに、音量を渡す所
APP_DIRECT = "        direct = self.triggers.read() if pedals == PEDALS_TRIGGER else None  # 直読みは、トリガーで踏む割り当てのときだけ\n"  # アプリが、直読みを呼ぶ所
PLAYER_SAMPLE = "        channel.play(self._effects[effect.name])\n        self._samples += 1\n"  # 試し鳴らし
PLAYER_SAMPLE_GAIN = "        channel = self._pyxel.channels[CH_EFFECT]\n        channel.gain = effect.gain * self._scale\n"  # 試し鳴らしの、大きさを書く所
VOLUME_STAYS = rep(AUDIO_PY, PLAYER_SCALE, "        self._scale = getattr(self, \"_scale\", volume / VOLUME_MAX)\n")  # 音量を、始まりの値から替えない
UNDERLINE = "            canvas.line(x, y + FONT_H, x + width - 1, y + FONT_H, COL_LIT)\n"  # 選んでいる値の、下線
ANALOG_ITEMS_LINE = 'ANALOG_ITEMS = tuple(name for name in ITEMS if name != "pedal_speed")\n'  # アナログ操作で、画面に出す項目
SAVED_IS_READ_BUT_NOT_USED = rep(FLOW_PY, FLOW_READ_SAVED, "        self._settings, self._controls = saved.settings, default_controls(data)\n")
WEB_OPTIONS = tool("web_smoke", "--only", "options")  # 操作設定を替えて、読み直す筋書きだけを回す
WEB_STICK = tool("web_smoke", "--only", "r_stick")  # 右スティックで踏む筋書きだけを回す
WEBRUN_RELOAD = "    await page.reload({ waitUntil: \"load\", timeout: opt.timeoutMs });\n"  # ブラウザの実行役が、読み直す所


# --- 件数 ---
# 期待の語の中の件数。数字を、件の行に直に書かない（件数が変わるたびに、数十か所を直すことになる）。道具の側から数えられるものは、数える。
SCENARIO_COUNT = len(fingerprint.SCENARIOS)  # 指紋の筋書きの数
FIELD_COUNT = fingerprint.field_count(fingerprint.current_schema())  # 保存する項目の数（全部の鍵の合計）
VERSION_COUNT = sum(len(entries) for entries in data_versions.current().values())  # データの版を見張る、車とコースの数
REPLAY_COUNT = sum(scenario.replay for scenario in fingerprint.SCENARIOS)  # 録ったリプレイも、写しと照らす筋書きの数
SNAPSHOT_COUNT = 4  # 道具 fingerprint の --update が書く写しの数（ふるまいの写し3つと、データの版の写し）
# 壁の手順だけ、MTの手順だけ、その両方が終わらないときの、fingerprint の最後の1行（残りの筋書きと、そのリプレイと、保存する項目は、照らしてあって、違いが無い）。
WALL_NOT_FINISHED = f"scenarios={SCENARIO_COUNT - 1} fields={FIELD_COUNT} replays={REPLAY_COUNT - 1} problems=0 unmade=wall_780 reason=steps_not_finished env="
MANUAL_NOT_FINISHED = f"scenarios={SCENARIO_COUNT - 1} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems=0 unmade=manual_650 reason=steps_not_finished env="
REVERSE_NOT_REACHED = f"scenarios={SCENARIO_COUNT - 2} fields={FIELD_COUNT} replays={REPLAY_COUNT - 1} problems=0 unmade=wall_780,manual_650 reason=steps_not_finished env="
WEB_SCENARIO_WORDS = f"scenarios={len(web_smoke.SCENARIOS)} " + " ".join(f"{name}=ok" for name in web_smoke.SCENARIOS)
# 画面の描画命令の数。変種ごと（ふつうの値、極端な値）と、合わせた数。
COMMANDS = {
    variant: sum(shot["commands"] for shot in json.loads(STALE_TOUR_RESULT)["shots"] if shot["variant"] == variant) for variant in ("typical", "extreme")
}
ALL_COMMANDS = sum(COMMANDS.values())
COMMAND_KINDS = command_kinds()  # 種類ごとの、描画命令の数（全部の画面 × 変種）
SHOTS = len(json.loads(STALE_TOUR_RESULT)["shots"])  # 巡回の、画面の絵の枚数（画面 × 変種）
HUD_SHOTS = COMMAND_KINDS["hud"]  # そのうち、HUDのある枚数（重ねた組も）
SCREENS_OK = f"screen_check: OK screens={SHOTS}/{SHOTS} violations=0 not_checked=0"
SCENE_COUNT = len(SCENE_SHOT_VIEWS)  # 巡回の、3Dの絵の枚数
BUMPER_COUNT = list(SCENE_SHOT_VIEWS.values()).count("bumper")  # そのうち、バンパーの視点の枚数（車を描かない）
# 道具 run の確かめの数。道具の側に、数の定数は無い（確かめは、回しながら組み立てる）。確かめを足したら、ここだけを直す。
# どの回にもある確かめが、CHECKS_PACK。指紋の写しと照らす回は、1つ多い。走行の下限のある筋書きの回も、1つ多い。画面を進める筋書きの回も、1つ多い
# （変速の回数）。
CHECKS_PACK = 37  # 試験用データを重ねた回（指紋は照らさない）
CHECKS_RUN = CHECKS_PACK + 1  # 既定の回
CHECKS_DRIVE = CHECKS_PACK + 2  # 車が走る筋書きの回、壁の筋書きの回
CHECKS_PACK_DRIVE = CHECKS_PACK + 1  # 試験用データを重ねて、走る筋書きを回す回
CHECKS_FLOW_DRIVE = CHECKS_FLOW_REPLAY = CHECKS_PACK + 2  # 画面を進める筋書きの回のうち、走行の下限も持つ2つ
CHECKS_FLOW_MENU = CHECKS_PACK + 1


def verify_steps(*names) -> list:
    """全体の検証の道具を、名を挙げた手順だけで回すコマンド。"""
    return tool("verify", "--steps", ",".join(names))


def verify_words(names, *failed) -> str:
    """全体の検証の道具の、最後の1行にあるはずの語（手順の数、通った数、落ちた数、落ちた手順の名）。failed の順は、全体の検証の順。"""
    return f"steps={len(names)} ok={len(names) - len(failed)} failed={len(failed)}" + (f" failed_steps={','.join(failed)}" if failed else "")


# 全体の検証の道具が、手順の落ち方を正しく数えることを見る件の組。落とす手順と、その前後の、軽い手順だけ（丸ごと回すのは control_verify_all）。
STEPS_AROUND_TEST = ("check", "test", "fingerprint")
STEPS_AROUND_RUN = ("screen-check", "run", "run-default", "run-realtime", "run-pack", "run-drive", "run-akane", "run-wall", "tour")
STEPS_AROUND_SCREENS = ("fingerprint", "screen-check", "run", "tour", "export")
STEPS_AROUND_FINGERPRINT = ("check", "fingerprint", "screen-check", "run", "run-pack", "run-drive", "run-akane", "run-wall", "export")

# --- セッティングの対応（段1 区切り10） ---
SETUP_PY = "clipping_point/cp_core/setup.py"
CONTROL_RIG_PY = "tests/control_rig.py"
SETUP_GROUP = '"setup": {'  # 実物の車の、セッティングの段階の値の頭
SETUP_STANDARD = "    if level == STANDARD[ITEMS.index(item)]:\n        return []\n"  # 標準の段階の項目を、計算せずに、そのまま返す所
SETUP_UNDO_LOCK = '            amount = amount * entry["lsd"]["lock"] / table["lock"][level - 1]\n'  # 渡す強さから、ロック率の違いを打ち消す所
SETUP_IDENTITY = "            if value != want:\n"  # 読み込み検査が、標準の段階が元の値を変えないことを見る所
SETUP_RANGE = "                if message is not None:\n"  # 読み込み検査が、当てた後の値の範囲を見る所
SIM_SETUP = "car_setup.apply_setup(entry, options.setup)"  # 世界が、段階を当てた車の項目を作る所
SIM_STEER_SCALE = "frame, car, spec, mu, self.steer_scale)"  # 世界が、切る速さの倍率を、操作補正へ渡す所
RIG_STEER_SCALE = "frame, car, self.spec, mean, self.steer_scale)"  # 場面の部品が、同じく渡す所
RIG_SPEC = "        self.spec = made or spec(car_id, options.setup)\n"  # 場面の部品が、段階を当てた車の値を引く所
RIG_CIRCLE = "    circle = on_the_circle(spec(car_id, options.setup), 60.0, TURN_G)\n"  # 場面7が、円に車を乗せる所
DRIVE_USE_FULL = "    full = params.drive_target * (1.0 - (1.0 - car.spec.drive_use_k) * moving)\n"  # アシストが、駆動の直進の許容に、車の値の倍率を掛ける所


def filled_options(pair: str) -> str:
    """開始の指定の options に、足りない鍵を黙って埋めてから読む形。options が辞書でなければ、そのまま渡す（狙いと違う件が、別の例外で落ちないように）。"""
    return OPTIONS_READ.replace("options, ", f"{{{pair}, **options}} if type(options) is dict else options, ")


def kazane_levels(item: str, key: str, change) -> list:
    """実物の車（カザネ）の、セッティングの段階の値の並び1つ（setup の item の key）を、change(並び) に替える。作れなければ、置けない壊し方。

    4台の並びは、同じ文字のことが多いので、カザネの塊（setup の頭から、後ろの全高の行まで）を、まるごと置き換える。
    """
    try:
        text = (ROOT / CARS_JSON).read_text(encoding="utf-8")
    except OSError:
        return [rep(CARS_JSON, NO_SUCH_TEXT, "")]
    end = text.find(KAZANE_HEIGHT)
    start = text.rfind(SETUP_GROUP, 0, max(end, 0))
    group = text.find(f'"{item}": {{', max(start, 0))
    left = text.find(f'"{key}": [', max(group, 0))
    right = text.find("]", max(left, 0))
    if not 0 <= start < group < left < right < end:
        return [rep(CARS_JSON, NO_SUCH_TEXT, "")]
    left += len(f'"{key}": ')
    changed = json.dumps(change(json.loads(text[left:right + 1])))
    whole = text[start:end + len(KAZANE_HEIGHT)]
    return [rep(CARS_JSON, whole, text[start:left] + changed + text[right + 1:end + len(KAZANE_HEIGHT)])]


def reversed_levels(item: str, key: str) -> list:
    """カザネの段階の値の並びを、左右逆にする。標準は真ん中なので、読み込み検査は通る。"""
    return kazane_levels(item, key, lambda levels: levels[::-1])


# 段階の値の並びの全部（14。ステアリングの切る速さは、別の件）。鍵ごとに、逆にして、手で書いた数と照らすテストが落ちることを見る。
SETUP_KEYS = (
    ("gear_ratio", "final_gear_k"), ("gear_ratio", "efficiency_k"), ("wing", "lift_area_k"), ("wing", "drag_area_add_m2"), ("wing", "front_share_add"),
    ("suspension", "load_transfer_s"), ("suspension", "peak_slip_k"), ("suspension", "mu_k"), ("suspension", "bump_loss"), ("brake_balance", "front_share_add"),
    ("traction", "lock"), ("traction", "transfer_k"), ("traction", "drive_use_k"),
)
# 段階の順のテストが、逆の並びで落ちることを見る件（項目ごとに1つ。走りの量で見える鍵）。
SETUP_ORDERS = (
    ("gear_ratio", "final_gear_k"), ("wing", "drag_area_add_m2"), ("suspension", "mu_k"), ("brake_balance", "front_share_add"), ("traction", "drive_use_k"), ("steering", "rate_k"),
)

# (名前, 壊し方の並び, 回す道具, 期待する終了コード, 最後の1行にあるはずの語)
CASES = [
    # --- 壊さない件。0で通ること ---
    ("control_check", [], CHECK, {0}, "check: OK"),
    ("control_test", [], TEST, {0}, "test: OK"),
    ("control_test_k", [], tool("test", "-k", "sim or canvas"), {0}, "test: OK"),
    ("control_test_floor_rises", [add("tests/test_zz_more.py", "def test_zz_more():\n    assert True\n")], TEST, {0}, "floor_was="),
    ("control_test_update_floor", [FEWER_TESTS], tool("test", "--update-floor"), {0}, "floor_was="),
    ("control_run", [], RUN, {0}, "run: OK driver=flip input=script"),
    ("control_run_realtime", [], RUN_RT, {0}, "run: OK driver=run input=adapter"),
    # 台本の有無は、どちらの経路でも入れ替えられる。
    ("control_run_without_script", [], tool("run", "--no-script"), {0}, "run: OK driver=flip input=adapter"),
    ("control_run_realtime_with_script", [], tool("run", "--realtime", "--script", WORLD_SCRIPT_JSON), {0}, "run: OK driver=run input=script"),
    ("control_export", [], EXPORT, {0}, "export: OK"),
    ("control_export_leaves_out_caches", [add("clipping_point/cp_core/__pycache__/sim.cpython-313.pyc", "x")], EXPORT, {0}, "export: OK"),
    ("control_fetch_runtime_check", [], FETCH_CHECK, {0}, "fetch_runtime: OK"),
    ("control_web_smoke", [], WEB, {0}, "web_smoke: OK " + WEB_SCENARIO_WORDS),
    ("control_web_smoke_short_probe", [], WEB_PROBE, {0}, "web_smoke: OK scenarios=1 probe=ok"),
    ("control_verify_list", [], tool("verify", "--list"), {0}, "verify: OK mode=list"),
    ("control_verify_all", [], VERIFY_ALL, {0}, "verify: OK mode=all " + verify_words(verify.STEPS)),
    ("control_verify_steps", [], tool("verify", "--steps", "screen-check,check"), {0}, "verify: OK mode=steps " + verify_words(("check", "screen-check"))),
    ("control_selftest_plant_only", [], PLANT_ONLY, {0}, "selftest_break: OK mode=plant_only cases="),
    ("control_screen_check", [], SCREEN, {0}, SCREENS_OK),
    ("control_screen_check_only_one_screen", [], tool("screen_check", "--only", "debug"), {0}, "screen_check: OK screens=2/2 violations=0 not_checked=0"),
    # 命令の数は、画面と見本データから数える（上の「件数」）。3Dの絵の枚数も、見本の表から。
    ("control_tour", [], TOUR, {0}, f"tour: OK shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0"),
    # 画面を1つだけ回す。3Dの絵は、回さない。
    ("control_tour_only_one_screen", [], tool("tour", "--only", "debug"), {0}, "tour: OK shots=2/2 commands="),
    # 3Dの絵だけを回す。画面は、回さない。
    ("control_tour_only_the_scenes", [], TOUR_SCENES, {0}, f"tour: OK shots=0/0 commands=0 scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0"),
    # 期待の語は `env=` で止める（下の、世界の式や設定の項目を変える件も同じ）。環境の値（Pythonの版、数学関数の試し値）が、
    # 指紋の写しと違うだけで、この道具を落とさない。env=same になることは、一時の置き場で取り直して照らすテスト（tests/test_fingerprint.py）が見る。
    ("control_fingerprint", [], FINGERPRINT, {0}, f"fingerprint: OK scenarios={SCENARIO_COUNT} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems=0 env="),
    # 環境の値（Pythonの版、数学関数の試し値）だけが、指紋の写しと違っても、合否は変えない。最後の1行に出すだけ。
    ("control_fingerprint_passes_when_only_the_environment_changed", OTHER_ENVIRONMENT, FINGERPRINT, {0}, f"fingerprint: OK scenarios={SCENARIO_COUNT} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems=0 env=changed"),
    ("control_test_fingerprint_passes_when_only_the_environment_changed", OTHER_ENVIRONMENT, TEST_FINGERPRINT, {0}, "test: OK"),
    ("control_web_smoke_storage_blocked", [], WEB_BLOCKED, {0}, "web_smoke: OK scenarios=1 storage_blocked=ok blocked_save=memory"),
    # 指紋の筋書きに無い回し方（回すtick数が違う）。指紋の確かめを外して、通る。
    ("control_run_other_ticks_skips_the_fingerprint", [], tool("run", "--ticks", "200"), {0}, "problems=0 fingerprint=skipped not_yet="),
    # 定義データの読み込み検査だけを回す。調べた組は、出荷するデータと、試験用データ（extreme）を重ねたものの2つ。
    ("control_check_data", [], CHECK_DATA, {0}, "check: OK data=2 problems=0"),
    # 試験用データを重ねて回す。重ねた名と、保存の名前空間（pack_extreme）が結果に出る。指紋は照らさない（確かめは1つ少ない）。
    ("control_run_pack", [], RUN_PACK, {0}, f"pack=extreme namespace=pack_extreme save=file checks={CHECKS_PACK} problems=0 fingerprint=skipped not_yet="),
    # 重ねずに回す。重ねた名は無く、保存の名前空間は main。
    ("control_run_reports_no_pack", [], RUN, {0}, f"pack=none namespace=main save=file checks={CHECKS_RUN} problems=0 not_yet="),
    # 車が走る筋書きの回（全体の検証の run-drive、run-akane、run-wall）。指紋の写しと、筋書きの走行の下限を照らす（確かめは1つ多い）。
    ("control_run_drive", [], RUN_DRIVE, {0}, f"scenario=drive_900 start=given:kazane/test_loop pack=none namespace=main save=file checks={CHECKS_DRIVE} problems=0 not_yet="),
    ("control_run_akane", [], RUN_AKANE, {0}, f"scenario=akane_2400 start=given:shirogane/akane_short pack=none namespace=main save=file checks={CHECKS_DRIVE} problems=0 not_yet="),
    ("control_run_wall", [], RUN_WALL, {0}, f"scenario=wall_780 start=given:kazane/test_loop pack=none namespace=main save=file checks={CHECKS_DRIVE} problems=0 not_yet="),
    # 試験用データを重ねて、走る筋書きを回す。指紋は照らさないが、名指しした筋書きの、走行の下限は見る。
    ("control_run_pack_drive_checks_the_floor", [], RUN_PACK_DRIVE, {0}, f"pack=extreme namespace=pack_extreme save=file checks={CHECKS_PACK_DRIVE} problems=0 fingerprint=skipped not_yet="),
    # 指紋の写しを取り直しても、変わらない（いまの写しは、いまのコードの値）。期待の語に、変わったファイルの名を入れない
    # （環境の値が、写しを取ったときと違うと、fingerprint.json だけが変わる）。
    ("control_fingerprint_update", [], tool("fingerprint", "--update"), {0}, f"fingerprint: OK updated={SNAPSHOT_COUNT} changed="),
    # 文字の幅の計算を小さく間違えても、ためた命令だけを調べる検査は通る（検査の穴。巡回が拾うことは tour_text_metrics_too_small）。
    ("control_screen_check_passes_with_text_metrics_too_small", [FONT_TOO_NARROW], SCREEN, {0}, SCREENS_OK),
    # --- check：構文 ---
    ("check_syntax_error_in_app", [rep(SIM_PY, "    def step(self, frame: InputFrame) -> None:\n", "    def step(self, frame: InputFrame) -> None\n")], CHECK, {1}, "failed=syntax"),
    ("check_syntax_error_in_test_file", [add("tests/test_zz_broken.py", "def test_zz(:\n    pass\n")], CHECK, {1}, "failed=syntax"),
    ("check_syntax_error_in_tool", [app("tools/run.py", "\ndef broken(:\n    pass\n")], CHECK, {1}, "failed=syntax"),
    # --- check：層の分離（cp_core と cp_ui へ、エンジン、上の層、乱数、実時間を持ち込む） ---
    ("check_core_imports_pyxel", [app(SIM_PY, "\nimport pyxel\n")], CHECK, {1}, "failed=arch"),
    ("check_core_from_import_pyxel", [app(SIM_PY, "\nfrom pyxel import btn\n")], CHECK, {1}, "failed=arch"),
    ("check_core_lazy_import_in_function", [app(SIM_PY, "\n\ndef debug_draw():\n    import pyxel\n\n    pyxel.cls(0)\n")], CHECK, {1}, "failed=arch"),
    ("check_core_guarded_import", [app(SIM_PY, "\ntry:\n    import pyxel\nexcept ImportError:\n    pyxel = None\n")], CHECK, {1}, "failed=arch"),
    ("check_core_dunder_import", [app(SIM_PY, "\npx = __import__('py' + 'xel')\n")], CHECK, {1}, "failed=arch"),
    ("check_core_importlib", [app(SIM_PY, "\nimport importlib\n\npx = importlib.import_module('pyxel')\n")], CHECK, {1}, "failed=arch"),
    ("check_core_exec_string", [app(SIM_PY, "\nexec('import pyxel')\n")], CHECK, {1}, "failed=arch"),
    ("check_core_new_module_nobody_imports", [add("clipping_point/cp_core/debug_overlay.py", "import pyxel\n")], CHECK, {1}, "failed=arch"),
    ("check_core_imports_adapter", [app(SIM_PY, "\nfrom cp_app.canvas_pyxel import execute\n")], CHECK, {1}, "failed=arch"),
    ("check_core_imports_ui", [app(SIM_PY, "\nfrom cp_ui.canvas import Canvas\n")], CHECK, {1}, "failed=arch"),
    ("check_ui_imports_adapter", [app(CANVAS_PY, "\nfrom cp_app import canvas_pyxel\n")], CHECK, {1}, "failed=arch"),
    ("check_ui_imports_pyxel", [app(CANVAS_PY, "\nimport pyxel\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_random", [app(SIM_PY, "\nimport random\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_time", [app(GATE_PY, "\nimport time\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_builtin_hash", [app(SIM_PY, "\nBAD = hash('x')\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_os", [app(SIM_PY, "\nimport os\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_os_urandom", [app(SIM_PY, "\nfrom os import urandom\n")], CHECK, {1}, "failed=arch"),
    ("check_core_uses_pathlib", [app(SIM_PY, "\nfrom pathlib import Path\n")], CHECK, {1}, "failed=arch"),
    # 組み込みの open。import を1つも足さずに、ファイルに届く。呼ばれない関数の中に置いても、拾う。違反は、この1件だけ。
    ("check_core_uses_open", [app(SIM_PY, "\n\ndef read_text(path):\n    with open(path, encoding='utf-8') as f:\n        return f.read()\n")], CHECK, {1}, "problems=1 failed=arch"),
    ("check_no_pure_sources", [rm_glob("clipping_point/cp_core/*.py"), rm_glob("clipping_point/cp_ui/*.py")], CHECK, {2}, "empty=arch"),
    # --- check：規則ファイルの見張り ---
    ("check_rules_target_matches_nothing", [rep(UI_RULE, '"clipping_point/cp_ui/**"', '"clipping_point/cp_gui/**"')], CHECK, {1}, "failed=rules"),
    ("check_rules_target_hits_hub_file", [rep(UI_RULE, '"clipping_point/cp_app/canvas_pyxel.py"', '"clipping_point/cp_app/*.py"')], CHECK, {1}, "failed=rules"),
    ("check_rules_file_not_in_index", [drop_line("CLAUDE.md", "| `.claude/rules/ui.md` |")], CHECK, {1}, "failed=rules"),
    ("check_rules_new_file_not_in_index", [add(".claude/rules/extra.md", '---\npaths:\n  - "tools/check.py"\n---\n\n# extra\n')], CHECK, {1}, "failed=rules"),
    ("check_rules_index_row_without_file", [rm(UI_RULE)], CHECK, {1}, "failed=rules"),
    ("check_rules_file_without_paths", [rep(UI_RULE, "---\npaths:\n", "---\nnotes:\n")], CHECK, {1}, "failed=rules"),
    ("check_rules_file_too_big", [app(".claude/rules/tools.md", RULE_FILLER)], CHECK, {1}, "failed=rules"),
    ("check_claude_md_too_long", [app("CLAUDE.md", "- filler\n" * 200)], CHECK, {1}, "failed=rules"),
    ("check_handoff_too_long", [app("docs/handoff.md", "- filler\n" * 30)], CHECK, {1}, "failed=rules"),
    ("check_no_rule_files", [rm_glob(".claude/rules/*.md")], CHECK, {2}, "empty=rules"),
    # --- check：正本の見張り ---
    ("check_canon_one_char_changed", [first_char("docs/canon/planning.md")], CHECK, {1}, "failed=canon"),
    ("check_canon_text_appended", [app("docs/canon/planning.md", "\n")], CHECK, {1}, "failed=canon"),
    ("check_canon_new_file_without_digest", [add("docs/canon/appendix.md", "appendix\n")], CHECK, {1}, "failed=canon"),
    ("check_canon_snapshot_deleted", [rm("tests/snapshots/canon_digest.json")], CHECK, {2}, "empty=canon"),
    ("check_has_no_update_flag", [], tool("check", "--update"), {2}, "unrecognized arguments"),
    # --- test ---
    ("test_zero_tests", [rm_glob("tests/test_*.py")], TEST, {2}, "reason=no_tests"),
    ("test_all_skipped", [app("tests/conftest.py", SKIP_ALL_HOOK)], TEST, {1}, "reason=skipped"),
    ("test_one_skipped", [rep("tests/test_sim.py", "def test_sim_starts_at_tick_zero():", "import pytest\n\n\n@pytest.mark.skip(reason='later')\ndef test_sim_starts_at_tick_zero():")], TEST, {1}, "reason=skipped"),
    ("test_k_matches_nothing", [], tool("test", "-k", "zzz"), {2}, "reason=k_word_matches_nothing"),
    ("test_k_one_word_is_a_typo", [], tool("test", "-k", "sim or canvsa"), {2}, "reason=k_word_matches_nothing"),
    ("test_k_word_spans_a_path", [], tool("test", "-k", "canvas or tests/test_sim.py"), {2}, "reason=k_word_matches_nothing"),
    ("test_pyxel_loaded_at_import_time", [app("clipping_point/cp_app/canvas_pyxel.py", "\nimport pyxel\n")], TEST, {1}, "reason=pyxel_loaded"),
    # 前の回の報告は、組の番号の数だけ置く（消えるテストが、どの組に入っても、読まれうる）。
    (
        "test_stale_report_is_not_reused", [*(add(f"out/test/junit_{number}.xml", STALE_JUNIT) for number in range(1, 5)), add("tests/test_zz_exit.py", EXIT_0_TEST)],
        TEST, {2}, "reason=no_report",
    ),
    # 組の結果のまとめ方：1組の結果を数え落とす（数が合わないので、道具が自分で落ちる）。合わない数を見ない。先頭の組のほかの、失敗を見ない。
    (
        "test_tool_drops_the_result_of_a_group", [rep(TEST_TOOL_PY, "judge(results, len(chosen))", "judge(results[:-1], len(chosen))")],
        tool("test", "-k", "sim or canvas", "--jobs", "2"), {1}, "reason=count_mismatch want=",
    ),
    ("test_tool_ignores_a_count_that_does_not_add_up", [rep(TEST_TOOL_PY, "    if ran != selected:\n", "    if False:\n")], tool("test", "-k", "test_tool and counts_add_up"), {1}, "reason=failed"),
    (
        "test_tool_sees_the_failures_of_the_first_group_only", [rep(TEST_TOOL_PY, "failed = [group for group in groups if", "failed = [group for group in groups[:1] if")],
        tool("test", "-k", "test_tool and one_bad_group"), {1}, "reason=failed",
    ),
    ("test_tool_takes_a_group_without_a_report_as_passed", [rep(TEST_TOOL_PY, "silent = [group for group in groups if group.counts is None]", "silent = []")], tool("test", "-k", "test_tool and one_bad_group"), {1}, "reason=failed"),
    # 出荷するコードと道具を壊す件は、狙ったテストのファイルに絞る。絞らないと、1件で全部のテストを回すうえに、別のテストが落ちても合格になり、
    # 狙ったテストが効かなくなっても気づけない。絞らないのは、道具 test 自身の数え方（件数の下限、飛ばしたテスト、報告）を見る件。
    ("test_gate_default_drops_the_time_rule", [rep(GATE_PY, "min_interval_ms: float | None = RENDER_MIN_INTERVAL_MS", "min_interval_ms: float | None = None")], tool("test", "-k", "test_fixed_loop"), {1}, "reason=failed"),
    ("test_export_payload_check_disabled", [rep("tools/export.py", "    return bool(payload) and base64.b64decode(payload.group(1)) == pyxapp_bytes\n", "    return True\n")], tool("test", "-k", "test_export_inspect"), {1}, "reason=failed"),
    ("test_debug_text_not_ascii", [TEXT_NOT_ASCII], tool("test", "-k", "test_screens"), {1}, "reason=failed"),
    ("test_count_below_floor", [FEWER_TESTS], TEST, {1}, "reason=below_floor"),
    ("test_floor_file_deleted", [rm("tests/count_floor.txt")], TEST, {1}, "reason=floor_missing"),
    ("test_one_failing", [add("tests/test_zz_fail.py", "def test_zz_fail():\n    assert 1 == 2\n")], TEST, {1}, "reason=failed"),
    ("test_file_fails_to_load", [add("tests/test_zz_load.py", "import no_such_module_xyz\n\n\ndef test_zz_load():\n    pass\n")], TEST, {1}, "reason=collection_error"),
    ("test_process_dies_with_exit_0", [add("tests/test_zz_exit.py", EXIT_0_TEST)], TEST, {2}, "reason=no_report"),
    ("test_pyxel_loaded_in_test_process", [add("tests/test_zz_px.py", "def test_zz_px():\n    import pyxel\n\n    assert pyxel.VERSION\n")], TEST, {1}, "reason=pyxel_loaded"),
    ("test_exception_only_in_thread", [add("tests/test_zz_thread.py", "import threading\n\n\ndef test_zz_thread():\n    t = threading.Thread(target=lambda: 1 / 0)\n    t.start()\n    t.join()\n")], tool("test", "-k", "zz_thread"), {1}, "reason=failed"),
    ("test_sim_steps_two_ticks", [rep(SIM_PY, "        self.tick += 1\n", "        self.tick += 2\n")], tool("test", "-k", "test_sim"), {1}, "reason=failed"),
    ("test_gate_thins_too_much", [rep(GATE_PY, "due = self._ticks_since_render >= self.divisor", "due = self._ticks_since_render > self.divisor")], tool("test", "-k", "test_fixed_loop"), {1}, "reason=failed"),
    ("test_gate_redraws_without_new_tick", [rep(GATE_PY, "            and self._ticks_since_render >= 1  #", "            and self._ticks_since_render >= 0  #")], tool("test", "-k", "test_fixed_loop"), {1}, "reason=failed"),
    ("test_canvas_drops_text", [rep(CANVAS_PY, "        self.commands.append(TextCommand(x, y, s, col, self._open[-1]))\n", "        pass\n")], tool("test", "-k", "test_canvas"), {1}, "reason=failed"),
    ("test_canvas_accepts_float", [rep(CANVAS_PY, "        if type(value) is not int:\n", "        if False:\n")], tool("test", "-k", "test_canvas"), {1}, "reason=failed"),
    # --- run：速い経路 ---
    ("run_exception_in_update", [rep(APP_PY, IN_UPDATE, IN_UPDATE + "        if self.ticks == 5:\n            raise RuntimeError('planted')\n")], RUN, {1}, "reason=app_exit_code"),
    ("run_exception_in_draw", [rep(APP_PY, "        canvas = Canvas()\n", "        canvas = Canvas()\n        if self.renders == 3:\n            raise RuntimeError('planted')\n")], RUN, {1}, "reason=app_exit_code"),
    ("run_quit_early_exit_0", [rep(APP_PY, IN_UPDATE, QUIT_EARLY)], RUN, {2}, "reason=no_result_file"),
    ("run_stall_hits_timeout", [rep(APP_PY, IN_UPDATE, IN_UPDATE + "        if self.ticks == 5:\n            time.sleep(3600)\n")], tool("run", "--timeout", "4"), {2}, "reason=timeout"),
    ("run_ticks_short", [rep(APP_PY, "self.ticks >= config.ticks:", "self.ticks >= config.ticks - 1:")], RUN, {1}, "failed=ticks"),
    ("run_sim_not_stepped", [rep(APP_PY, IN_UPDATE, "        pass\n")], RUN, {1}, "failed=sim_tick"),
    ("run_sim_steps_two_ticks", [rep(SIM_PY, "        self.tick += 1\n", "        self.tick += 2\n")], RUN, {1}, "failed=sim_tick"),
    ("run_zero_renders", [rep(APP_PY, IN_DRAW, "        if False:\n")], RUN, {1}, "failed=renders"),
    ("run_renders_every_tick", [rep(APP_PY, IN_DRAW, "        if True:\n")], RUN, {1}, "failed=renders"),
    # 2Dの描画命令を、実行しない。3Dは描かれているので、落ちるのは、2Dの描画命令の矩形の内の画素を数える確かめだけ。
    ("run_back_buffer_blank", [rep(APP_PY, EXECUTE, "        len(picture.commands)\n")], RUN, {1}, "problems=1 failed=back_ink not_yet="),
    ("run_not_presented", [rep(APP_PY, PRESENT, "        pass\n")], RUN, {1}, "failed=screen_diff"),
    (
        "run_stale_result_is_not_reused",
        [add("out/run/result.json", STALE_RESULT), *STALE_SAVES, rep(APP_PY, IN_UPDATE, QUIT_EARLY)],
        RUN, {2}, "reason=no_result_file",
    ),
    ("run_too_few_ticks", [], tool("run", "--ticks", "3"), {2}, "reason=too_few_ticks"),
    # --- run：本番と同じ経路（pyxel.run） ---
    ("run_realtime_exception_in_update", [rep(APP_PY, IN_UPDATE, IN_UPDATE + "        if self.ticks == 5:\n            raise RuntimeError('planted')\n")], RUN_RT, {1}, "reason=app_exit_code"),
    ("run_realtime_quit_early_exit_0", [rep(APP_PY, IN_UPDATE, QUIT_EARLY)], RUN_RT, {2}, "reason=no_result_file"),
    ("run_realtime_zero_renders", [rep(APP_PY, IN_DRAW, "        if False:\n")], RUN_RT, {1}, "failed=renders"),
    ("run_realtime_takes_fast_path", [rep(APP_PY, 'driver = env.get("CP_SMOKE_DRIVER", "flip")', 'driver = "flip"')], RUN_RT, {1}, "failed=driver"),
    # 指定は run のまま、自前のループへ入る。結果ファイルには、実際に入ったループが書かれる。
    ("run_realtime_loop_ignores_driver", [rep(APP_PY, '        if config is not None and config.driver == "flip":\n', "        if config is not None:\n")], RUN_RT, {1}, "failed=driver"),
    # --- export ---
    ("export_tests_dir_mixed_in", [add("clipping_point/tests/test_zz.py", "def test_zz():\n    pass\n")], EXPORT, {1}, "failed=forbidden"),
    ("export_test_file_mixed_in", [add("clipping_point/cp_core/test_sim.py", "def test_zz():\n    pass\n")], EXPORT, {1}, "failed=forbidden"),
    ("export_doc_mixed_in", [add("clipping_point/README.md", "# notes\n")], EXPORT, {1}, "failed=forbidden"),
    ("export_tool_mixed_in", [add("clipping_point/tools/check.py", "print('tool')\n")], EXPORT, {1}, "failed=forbidden"),
    ("export_unknown_file_type", [add("clipping_point/data/notes.txt", "notes\n")], EXPORT, {1}, "failed=unknown_type"),
    ("export_over_size_limit", [rep("tools/budgets.json", '"html_max_bytes": 1000000', '"html_max_bytes": 1000')], EXPORT, {1}, "failed=size"),
    ("export_main_py_missing", [rm("clipping_point/main.py")], EXPORT, {2}, "reason=pyxel_package_failed"),
    # --- check：分野ごとの組の表（tools/verify.py の AREAS）に当たらないファイル ---
    # 見本の名前は、設計のモジュールの表に出てこないものにする（本物のファイルと重ならないように）。
    ("check_shipped_file_in_no_area", [add("clipping_point/cp_core/zz_no_area.py", '"""placeholder"""\n')], CHECK, {1}, "failed=areas"),
    ("check_ui_file_in_no_area", [add("clipping_point/cp_ui/zz_no_area.py", '"""placeholder"""\n')], CHECK, {1}, "failed=areas"),
    ("check_test_file_in_no_area", [add("tests/test_zz_new.py", "def test_zz_new():\n    assert True\n")], CHECK, {1}, "failed=areas"),
    # --- fetch_runtime：ランタイムの写しの照合 ---
    ("fetch_runtime_checksum_mismatch", [rep(SUMS, "0ecaf7fa", "1ecaf7fa")], FETCH_CHECK, {1}, "reason=checksum_mismatch"),
    ("fetch_runtime_cache_missing", [rm(RUNTIME_CACHE)], FETCH_CHECK, {2}, "reason=missing"),
    # --- web-smoke：回り切れない（2。合格にしない） ---
    ("web_runtime_mirror_missing", [rm(RUNTIME_CACHE)], WEB, {2}, "reason=no_runtime_mirror"),
    ("web_runtime_mirror_does_not_match_sums", [rep(SUMS, "0ecaf7fa", "1ecaf7fa")], WEB, {2}, "reason=runtime_mirror_mismatch"),
    ("web_build_fails", [rm("clipping_point/main.py")], WEB, {2}, "reason=export_failed"),
    ("web_too_few_ticks", [], tool("web_smoke", "--only", "probe", "--ticks", "30"), {2}, "reason=too_few_ticks"),
    ("web_no_done_signal", [rep(BRIDGE_PY, "    js.console.log(DONE_MARK)\n", "    pass\n")], [*WEB_PROBE, "--timeout", "15"], {2}, "incomplete=probe.no_done_signal"),
    # ブラウザの実行役が、結果を書かずに終了コード0で終わる。前回の合格の形の結果が残っていても、読まない。
    (
        "web_stale_result_is_not_reused",
        [add("out/web_smoke/probe.json", STALE_WEB_PAGE), rep(WEBRUN_JS, 'const crypto = require("crypto");\n', "process.exit(0);\n")],
        WEB_PROBE, {2}, "incomplete=probe.no_runner_result",
    ),
    # --- web-smoke：ブラウザ版でだけ起きる崩れ（1）。どれも、デスクトップ版の道具（run）は通る ---
    ("web_python_error_only_in_browser", [rep(APP_PY, IN_UPDATE, IN_UPDATE + ONLY_ON_WEB + "            raise RuntimeError('planted')\n")], WEB_SHIPPED, {1}, "failed=shipped.error_overlay"),
    ("web_request_outside_mirror", [app(APP_PY, FETCH_OUTSIDE)], WEB_SHIPPED, {1}, "shipped.outside_mirror"),
    ("web_blank_screen", [rep(APP_PY, PRESENT, "        pass\n")], WEB_SHIPPED, {1}, "failed=shipped.title_ink"),
    # ふつうの起動で、タイトルに、余計なものが出る：世界が無いのに3Dを描く、debug も重ねる。背景と違う画素はあるので、「1つ以上」だけでは通る。
    # ふつうの起動でだけ3Dを描かない誤りは、タイトルでは見えない（拾うのは、下の web_play_… と、守りのテスト）。
    ("web_shipped_draws_the_3d_without_a_world", [SCENE_WITHOUT_A_WORLD], WEB_SHIPPED, {1}, "problems=1 failed=shipped.title_ink"),
    ("web_shipped_shows_the_debug_on_the_title", [DEBUG_ON_THE_TITLE], WEB_SHIPPED, {1}, "problems=1 failed=shipped.title_ink"),
    # --- web-smoke の筋書き play：ふつうの起動で、実物のキーで、走行とリプレイまで進んで、抜ける ---
    ("control_web_play", [], WEB_PLAY, {0}, "web_smoke: OK scenarios=1 play=ok"),
    # ふつうの起動（検証の口が無い）でだけ、3Dを描かない（黒地に、2Dの文字だけ）。デスクトップ版の道具と、検証の口つきの筋書きは、どれも通る
    # （control_run_passes_when_the_3d_needs_a_verification_switch）。左の帯に3Dの絵が無いので、車が進んだことも見えない。観返す絵も、同じ。
    ("web_play_draws_no_3d", [NO_3D_ON_A_PLAIN_START], WEB_PLAY, {1}, "problems=4 failed=play.colors,play.moved,play.replay_colors,play.replay_moved"),
    # ブラウザ版でだけ、アクセルが、世界へ届かない。絵は出ているが、車は、スタート位置のまま（観返しても、同じ）。
    ("web_play_throttle_does_not_reach_the_world", [NO_THROTTLE_ON_WEB], WEB_PLAY, {1}, "problems=2 failed=play.moved,play.replay_moved"),
    # ブラウザ版でだけ、走っている途中（100 tick）で、ポーズが開く。車は進んだ後なので、進んだことだけを見る形では、通る。録れた走りも100 tickなので、観返す2枚は、
    # 端に着いて、止まっている。
    ("web_play_ends_under_the_pause", [PAUSE_OPENS_ON_WEB], WEB_PLAY, {1}, "problems=2 failed=play.no_overlay,play.replay_moved"),
    # ブラウザ版でだけ、右のキーが届かない。既定の車のまま走行へ進むので、走行の絵を見る確かめは、どれも通る。
    ("web_play_right_key_does_not_reach_the_selection", [NO_RIGHT_KEY_ON_WEB], WEB_PLAY, {1}, "problems=1 failed=play.picked"),
    # ブラウザの実行役が、キーを押さない。タイトルのまま終わる。途中の絵を、1枚撮らない（ほかの絵で、代わりにしない）。
    ("web_play_keys_are_not_pressed", [rep(WEBRUN_JS, KEY_DOWN, "")], WEB_PLAY, {1}, "problems=6 failed=play.picked,play.colors,play.moved,play.debug,play.replay_colors,play.replay_moved"),
    (
        "web_play_one_picture_is_not_taken", [rep(WEBRUN_JS, TAKE_SHOT, '      if (step.shot !== "play_select_1") shots.push({ name: step.shot,')],
        WEB_PLAY, {1}, "problems=9 failed=play.shots,play.picked,play.colors,play.moved,play.no_overlay,play.debug,play.replay_colors,play.replay_moved,play.replay_left",
    ),
    # F2 を押しても、HUDのまま。3Dの絵は動き続けるので、画面の全体を比べる形では、通る。
    ("web_play_debug_key_does_nothing", [rep(APP_PY, DEBUG_TOGGLE, "            pass\n")], WEB_PLAY, {1}, "problems=1 failed=play.debug"),
    # ブラウザ版でだけ、リプレイが開かない。その前の、走行までの確かめは、どれも通る。
    ("web_play_replay_does_not_open", [REPLAY_CLOSES_ON_WEB], WEB_PLAY, {1}, "problems=2 failed=play.replay_colors,play.replay_moved"),
    # アプリが debug の値を作る所で、例外が出る。既定はHUDなので、debug を作って描く道を、実物で通すのは、この筋書きだけ（デスクトップ版の道具は、通る）。
    ("web_play_debug_view_raises", [rep(APP_PY, DEBUG_VIEW_HEAD, "        raise RuntimeError('planted')\n" + DEBUG_VIEW_HEAD)], WEB_PLAY, {1}, "play.error_overlay"),
    ("control_run_passes_when_the_debug_view_raises", [rep(APP_PY, DEBUG_VIEW_HEAD, "        raise RuntimeError('planted')\n" + DEBUG_VIEW_HEAD)], RUN, {0}, "run: OK driver=flip input=script"),
    # --- web-smoke：全部の筋書きを、道具の回し方（線を見ない筋書きは、同時に2本ずつ）で回す ---
    # 別々の筋書きで落ちる、2つの誤り（知らせが、画面に出ない。直読みの左右のトリガーを取り違える）。同時に回しても、狙いの筋書きの名で落ち、
    # ほかの筋書きは通る。
    (
        "web_two_problems_side_by_side_keep_their_own_names",
        [NO_NOTICE_IN_VIEW, rep(PYXEL_INPUT_PY, "            left, right = direct\n", "            right, left = direct\n")],
        WEB, {1}, "problems=3 failed=gamepad.pad_stage_3,gamepad.pad_stage_4,storage_blocked.storage_notice",
    ),
    # 回す順：線を見る筋書きを、ほかと同時に回す。測り直しを、すぐに続ける。読み込みの時間を、測り足さない。
    (
        "test_web_smoke_timed_scenarios_run_beside_the_others", [rep(WEB_SMOKE_PY, TIMED_FIRST, "    done = {}\n"), rep(WEB_SMOKE_PY, UNTIMED_LATER, "    others = list(names)\n")],
        tool("test", "-k", "web_smoke_timed_scenarios"), {1}, "reason=failed",
    ),
    (
        "test_web_smoke_measures_again_at_once", [rep(WEB_SMOKE_PY, MEASURE_LATER, "        return self.measure()\n")],
        tool("test", "-k", "web_smoke_a_missed_rate"), {1}, "reason=failed",
    ),
    ("test_web_smoke_slow_loads_are_not_measured_again", [rep(WEB_SMOKE_PY, 'budgets["web_load_extra_pages"] + 1', "1")], tool("test", "-k", "web_smoke_a_load_over"), {1}, "reason=failed"),
    # 筋書き play の判定：右のキーの、2度のうち1度が届けば通す。車の行ごと替わったのを、車を選んだことにする。
    ("test_web_smoke_play_passes_with_one_key_missed", [rep(WEB_SMOKE_PY, "whole and all(type(car) is int", "whole and any(type(car) is int")], tool("test", "-k", "web_smoke_play_a_car"), {1}, "reason=failed"),
    ("test_web_smoke_play_takes_another_screen_for_a_car", [rep(WEB_SMOKE_PY, "car_min <= car <= car_max for car", "car_min <= car for car")], tool("test", "-k", "web_smoke_play_a_car"), {1}, "reason=failed"),
    # 進んだことを見ない。ポーズの重なりを見ない。撮れていない絵があっても通す。
    ("test_web_smoke_play_does_not_look_at_the_movement", [rep(WEB_SMOKE_PY, "type(side) is int and side >= side_min", "True")], tool("test", "-k", "web_smoke_play_each"), {1}, "reason=failed"),
    ("test_web_smoke_play_does_not_look_at_the_pause", [rep(WEB_SMOKE_PY, "type(sky) is int and sky <= sky_max", "True")], tool("test", "-k", "web_smoke_play_each"), {1}, "reason=failed"),
    ("test_web_smoke_play_does_not_look_at_the_debug", [rep(WEB_SMOKE_PY, "type(panel) is int and panel >= panel_min", "True")], tool("test", "-k", "web_smoke_play_without_the_debug"), {1}, "reason=failed"),
    ("test_web_smoke_play_passes_with_a_picture_missing", [rep(WEB_SMOKE_PY, "    whole = names == PLAY_SHOTS\n", "    whole = bool(names)\n")], tool("test", "-k", "web_smoke_play_without"), {1}, "reason=failed"),
    # 観返している間の、再生が進んだことを見ない。抜けた後に、3Dの絵が残っていても通す。
    ("test_web_smoke_play_does_not_look_at_the_replay_moving", [rep(WEB_SMOKE_PY, "type(passed) is int and passed >= passed_min", "True")], tool("test", "-k", "web_smoke_play_the_replay_that"), {1}, "reason=failed"),
    ("test_web_smoke_play_does_not_look_at_the_way_out", [rep(WEB_SMOKE_PY, "type(menu) is int and menu <= menu_max", "True")], tool("test", "-k", "web_smoke_play_the_replay_that"), {1}, "reason=failed"),
    # 筋書き replay の判定：処理時間を、全部の画面を混ぜた値で見る。測り直しの判断と、値の並びだけが、混ぜた値を見る。大きい窓で開く。道具の側の数を見ない。
    # デスクトップ版の、リプレイで終わっていない回を、参照に使う。
    ("test_web_smoke_replay_times_are_those_of_every_screen", [rep(WEB_SMOKE_PY, WEB_TIMES_OF_THE_REPLAY, "*timing_checks(result, budgets)")], tool("test", "-k", "web_smoke_clean_replay"), {1}, "passed=0 failed=1 "),
    ("test_web_smoke_replay_is_measured_again_by_every_screen", [rep(WEB_SMOKE_PY, WEB_AGAIN_BY_THE_REPLAY, '    return checks, result, [fact], ""\n')], tool("test", "-k", "web_smoke_replay_a_time_line"), {1}, "passed=0 failed=2 "),
    ("test_web_smoke_replay_opens_the_big_window", [rep(WEB_SMOKE_PY, "probe_script(given), html_sha256, TIMED_WINDOW)", "probe_script(given), html_sha256)")], tool("test", "-k", "web_smoke_replay_scenario_passes"), {1}, "passed=0 failed=1 "),
    ("test_web_smoke_replay_numbers_of_the_tool_are_not_looked_at", [rep(WEB_SMOKE_PY, '("replay_end", not wrong,', '("replay_end", True,')], tool("test", "-k", "web_smoke_replay_the_numbers"), {1}, "passed=0 failed=1 "),
    ("test_web_smoke_desktop_run_without_a_replay_is_a_reference", [rep(WEB_SMOKE_PY, WEB_ENDED_IN_REPLAY, "\n")], tool("test", "-k", "web_smoke_desktop_result_that_ended"), {1}, "passed=6 failed=1 "),
    ("web_probe_ticks_short", [rep(APP_PY, "self.ticks >= probe.ticks:", "self.ticks >= probe.ticks - 1:")], WEB_PROBE, {1}, "failed=probe.ticks"),
    ("web_summary_differs_from_desktop", [rep(APP_PY, IN_UPDATE, IN_UPDATE + ONLY_ON_WEB + "            self.flow.step(frame)\n")], WEB_PROBE, {1}, "failed=probe.sim"),
    # 線を見る筋書きを、大きい窓で開く（GPUの無い環境で、窓へ出す時間が、毎秒の回数に混ざる）。偽のページのテストが拾う。ブラウザの実行役が、窓の大きさを
    # 見ない形は、回数が揺れるだけなので、件にしない（絵の大きさは、結果の canvas に出る）。
    ("test_web_smoke_drive_opens_the_big_window", [rep(WEB_SMOKE_PY, "init_script, html_sha256, TIMED_WINDOW)", "init_script, html_sha256)")], tool("test", "-k", "web_smoke_drive_scenario_passes"), {1}, "passed=0 failed=1 "),
    ("test_web_smoke_probe_opens_the_big_window", [rep(WEB_SMOKE_PY, "storage_web.PREFIX, *TIMED_WINDOW)", "storage_web.PREFIX)")], tool("test", "-k", "web_smoke_probe and again"), {1}, "reason=failed"),
    # 通過条件の線。更新1回の時間、実描画1回の時間、更新の毎秒の回数（実描画の毎秒の回数は web_gate_gets_no_real_time）。
    ("web_update_over_the_time_line", [rep(APP_PY, IN_UPDATE, IN_UPDATE + busy_on_web(6))], WEB_PROBE, {1}, "probe.update_ms_p95"),
    ("web_render_over_the_time_line", [rep(APP_PY, RENDER_HEAD, RENDER_HEAD + busy_on_web(15))], WEB_PROBE, {1}, "probe.render_ms_p95"),
    ("web_update_far_too_slow", [rep(APP_PY, IN_UPDATE, IN_UPDATE + busy_on_web(20))], WEB_PROBE, {1}, "probe.updates_per_s"),
    # 時間を測る所が、実描画1回につき2度呼ばれる（数える所の付け間違い）。
    ("web_render_time_counted_twice", [rep(APP_PY, METER_RENDER, METER_RENDER + METER_RENDER)], WEB_PROBE, {1}, "failed=probe.perf_renders"),
    # ブラウザ版でだけ、更新の中で抜けないループに入る。ページが返らなくなる。集めた分の結果は残り、合格にはならない。
    ("web_browser_hangs_in_update", [rep(APP_PY, IN_UPDATE, IN_UPDATE + HANG_ON_WEB)], [*WEB_SHIPPED, "--timeout", "20"], {1}, "failed=shipped.unresponsive"),
    # アプリが実時間を RenderGate へ渡さない。デスクトップ版の道具では見えず、ブラウザ版の、間引きの判断の食い違いで見える
    # （道具が、アプリの残した時刻で、決まりを回し直す。tools/frame_rate.py）。差が出るのは、実描画のある周期が1周期（16.7 ms）に
    # 収まらないときだけ。重い周期を足して確かめる。期待の語は、落ちた確かめの名（最後の1行には、いつも gate_mismatch=N が出る）。
    (
        "web_gate_gets_no_real_time",
        [rep(APP_PY, DRAW_ENDED, HEAVY_FRAME), rep(APP_PY, IN_DRAW, "        if self.gate.should_render():\n")],
        WEB_PROBE, {1}, "failed=probe.gate_mismatch",
    ),
    # アプリが、実時間を秒で渡す（ミリ秒との取り違え）。軽い周期では、判断も回数も変わらない。別に読んだ時刻との差で見える。
    ("web_gate_gets_seconds", [rep(APP_PY, GATE_TIME, "        gate_ms = time.perf_counter()\n")], WEB_PROBE, {1}, "probe.gate_clock"),
    # 毎秒の回数の判定の値（測り直しの回数）が、道具の値に無い。黙って、判定を外さない。
    ("web_rate_budget_left_out", [drop_line(BUDGETS_JSON, '"web_rate_attempts_max": 3,')], WEB_PROBE, {2}, "scenarios=0 reason=no_rate_budgets"),
    # 毎秒の回数の判定そのもの（tools/frame_rate.py）を壊す。ブラウザは使わず、作り物の列のテストが拾う。
    # アプリの抜けを、環境の抜けに数える。判断の食い違いがあっても、測り直す。環境の抜けが上限まで続いても、2にしない。
    ("test_frame_rate_blames_the_environment_for_a_heavy_app", [rep(FRAME_RATE_PY, "if length_ms is None or length_ms >= FRAME_MS:", "if length_ms is None:")], TEST_FRAME_RATE, {1}, "reason=failed"),
    ("test_frame_rate_measures_again_after_a_wrong_decision", [rep(FRAME_RATE_PY, "    if reading.mismatches != 0:\n", "    if False:\n")], TEST_FRAME_RATE, {1}, "reason=failed"),
    ("test_frame_rate_rule_without_the_30ms_part", [rep(FRAME_RATE_PY, "(ticks >= 1 and waited_ms >= RENDER_AFTER_MS)", "False")], TEST_FRAME_RATE, {1}, "reason=failed"),
    ("test_web_smoke_slow_environment_passes", [rep(WEB_SMOKE_PY, "        return None, facts, SLOW_ENVIRONMENT\n", '        return [], facts, ""\n')], tool("test", "-k", "web_smoke_rates"), {1}, "reason=failed"),
    # 処理時間の線だけが外れたときに、測り直さない（機械が遅い時に、合格するアプリを落とす）。何回測っても外れるのに、環境のせいにして終わる。
    ("test_frame_rate_does_not_measure_the_time_again", [rep(FRAME_RATE_PY, "if name not in RATE_CHECKS + TIME_CHECKS]", "if name not in RATE_CHECKS]")], tool("test", "-k", "frame_rate and every_condition or web_smoke and missed_by_a_slow_machine"), {1}, "passed=0 failed=5 "),
    ("test_web_smoke_heavy_app_is_blamed_on_the_environment", [rep(WEB_SMOKE_PY, "        if always:\n", "        if False:\n")], tool("test", "-k", "web_smoke and a_time_line_missed_every_time"), {1}, "passed=0 failed=1 "),
    # 終わり方を、最後の回だけで決める（線の内の回があったアプリを、重いと言う。逆の順なら、環境のせいにする）。測り直す元になった処理時間が、最後の1行に残らない。
    ("test_web_smoke_only_the_last_attempt_decides", [rep(WEB_SMOKE_PY, "times_always_missed(self.missed)", "times_always_missed(self.missed[-1:])")], tool("test", "-k", "web_smoke and different_lines_missed"), {1}, "passed=0 failed=1 "),
    ("test_web_smoke_time_is_lost_when_the_next_result_is_unreadable", [rep(WEB_SMOKE_PY, "[self.words(at_least=1)]", "[self.words()]")], tool("test", "-k", "web_smoke and a_second_attempt_that_fails"), {1}, "passed=0 failed=1 "),
    # アプリが、draw() の呼び出しごとの記しを残さない。守りのテストが拾う（ブラウザ版では、gate_mismatch と gate_clock が落ちる）。
    ("test_app_keeps_no_record_of_the_draw_calls", [drop_line(APP_PY, "self.meter.on_cycle(")], tool("test", "-k", "fixed_loop"), {1}, "reason=failed"),
    # 周期の長さを、更新の終わりから測る（重い更新の分が消え、アプリの抜けが、環境の抜けに見える）。
    ("test_app_measures_the_cycle_from_the_end_of_the_update", [rep(APP_PY, "self.cycle_start_s = started_s", "self.cycle_start_s = ended_s")], tool("test", "-k", "fixed_loop"), {1}, "reason=failed"),
    # 重い周期の、少しずつの遅れを、数えない（環境の抜けに見える）。
    ("test_frame_rate_ignores_the_drift_of_a_heavy_app", [rep(FRAME_RATE_PY, "round(late_ms / FRAME_MS)", "0")], TEST_FRAME_RATE, {1}, "reason=failed"),
    # 本当の誤りと、環境の抜けが並んだとき、環境のせいにして終わる。
    ("test_web_smoke_slow_environment_hides_a_real_problem", [rep(WEB_SMOKE_PY, "FAIL if failed else max(states.values())", "max(states.values())")], tool("test", "-k", "web_smoke_a_real_problem"), {1}, "reason=failed"),
    # 走行の場面の1周の長さを、筋書きのコースでなく、道具の既定のコースから引く（いまは、同じコースなので、web-smoke は通る）。
    ("test_web_smoke_drive_folds_at_the_default_course", [rep(WEB_SMOKE_PY, DRIVE_PERIODS, DRIVE_PERIODS.replace("(scenario.start)", "()"))], tool("test", "-k", "web_smoke and lap_length"), {1}, "reason=failed"),
    # --- verify：1本落ちても最後まで回し、失敗にする。回らなかった手順も失敗に数える ---
    # 落とす手順と、その前後の、軽い手順だけの組で回す（verify --steps）。手順の落ち方の数え方は、全体の検証と同じ道を通る。
    (
        "verify_one_step_fails",
        [rep("tests/test_sim.py", "    assert make().tick == 0\n", "    assert make().tick == 1\n")],
        verify_steps(*STEPS_AROUND_TEST), {1}, "mode=steps " + verify_words(STEPS_AROUND_TEST, "test"),
    ),
    # 道具 run のファイルを消す。run で始まる手順は、どれも、起動できない（回らなかった手順）。
    (
        "verify_step_cannot_run", [rm("tools/run.py")],
        verify_steps(*STEPS_AROUND_RUN), {1}, "mode=steps " + verify_words(STEPS_AROUND_RUN, *(name for name in STEPS_AROUND_RUN if name.startswith("run"))),
    ),
    # screen-check と tour が落ちる（文字を、画面の外に置く）。間の run は、通る。
    (
        "verify_screen_check_and_tour_fail", [TEXT_OFF_SCREEN],
        verify_steps(*STEPS_AROUND_SCREENS), {1}, "mode=steps " + verify_words(STEPS_AROUND_SCREENS, "screen-check", "tour"),
    ),
    # 指紋の照合（fingerprint）が落ちる（世界の式を変える。run の、指紋の確かめも落ちる）。指紋の写しと比べる手順だけが落ちる
    # （車が走る筋書きの回も、指紋の写しと比べる）。試験用データを重ねて回す手順（run-pack）は、指紋を照らさないので、通る。
    (
        "verify_fingerprint_step_fails", [WORLD_FORMULA], verify_steps(*STEPS_AROUND_FINGERPRINT), {1},
        "mode=steps " + verify_words(STEPS_AROUND_FINGERPRINT, "fingerprint", "run", "run-drive", "run-akane", "run-wall"),
    ),
    # 知らない手順の名。黙って飛ばさず、何も回さない。
    ("verify_unknown_step_name", [], tool("verify", "--steps", "check,web_smoke"), {2}, "mode=steps steps=0 reason=unknown_step"),
    ("verify_nothing_asked", [], tool("verify"), {2}, "reason=nothing_asked"),
    # 複製は、gitの作業ツリーの根でない（親のリポジトリの下にある）。親の変更を読んで回さない。
    ("verify_touched_outside_a_git_work_tree", [], tool("verify", "--touched"), {2}, "reason=git_failed"),
    # --- test：アプリが実時間を RenderGate へ渡していることの守りのテスト ---
    ("test_app_drops_real_time_for_the_gate", [rep(APP_PY, IN_DRAW, "        if self.gate.should_render():\n")], tool("test", "-k", "test_fixed_loop"), {1}, "reason=failed"),
    # --- 入力の土台：test（入力フレーム、台本、入力アダプタ、直読み、入力の跡、世界） ---
    ("test_sim_accepts_anything_as_a_frame", [rep(SIM_PY, "        if not isinstance(frame, InputFrame):\n", "        if False:\n")], tool("test", "-k", "test_sim"), {1}, "reason=failed"),
    ("test_frame_rejects_whole_analog_values", [rep(FRAME_PY, INT_TO_FLOAT, "")], tool("test", "-k", "test_input_frame"), {1}, "reason=failed"),
    # 台本の「押した瞬間」が、区間の全tickに立つ。アプリと参照が同じ台本の読み方を通るので、run では見えない。テストで拾う。
    (
        "test_script_pressed_on_every_tick_of_a_segment",
        [rep(SCRIPT_PY, "        return self._first[index] if tick == self._starts[index] else self._rest[index]\n", "        return self._first[index]\n")],
        tool("test", "-k", "test_input_script"), {1}, "reason=failed",
    ),
    ("test_adapter_keeps_the_steer_axis_sign", [rep(PYXEL_INPUT_PY, STEER_AXIS_READ, STEER_AXIS_READ.replace("-btnv", "btnv"))], tool("test", "-k", "test_input_pyxel"), {1}, "reason=failed"),
    ("test_adapter_reads_the_axis_with_btn", [rep(PYXEL_INPUT_PY, STEER_AXIS_READ, STEER_AXIS_READ.replace("-btnv", "-btn"))], tool("test", "-k", "test_input_pyxel"), {1}, "reason=failed"),
    (
        "test_direct_read_looks_past_a_pad_that_is_not_standard",
        [rep(WEB_INPUT_PY, "        if pad.mapping != STANDARD_MAPPING:\n            return None\n", "        if pad.mapping != STANDARD_MAPPING:\n            continue\n")],
        tool("test", "-k", "test_input_web"), {1}, "reason=failed",
    ),
    ("test_trace_keeps_every_tick", [rep(TRACE_PY, "        if self.truncated or values == self._last:\n", "        if self.truncated:\n")], tool("test", "-k", "test_input_trace"), {1}, "reason=failed"),
    # debug へ、何も押していない入力フレームを渡す。世界へは正しい入力フレームが届くので、道具は全部通る。守りのテストで拾う。
    (
        "test_app_draws_a_neutral_frame_on_the_debug", [rep(APP_PY, DEBUG_VALUES, DEBUG_VALUES.replace("self.frame,", "NEUTRAL,"))],
        tool("test", "-k", "screens and app_shows_the_input"), {1}, "reason=failed",
    ),
    # debug の切り替えのキーを、押している間、毎tick読む（出たり消えたりし続ける）。
    ("test_input_pyxel_debug_key_repeats_while_held", [rep(PYXEL_INPUT_PY, "self._btnp(self._debug_key)", "self._btn(self._debug_key)")], tool("test", "-k", "input_pyxel and debug_key"), {1}, "reason=failed"),
    # --- 入力の土台：run（速い経路。台本を渡して回す） ---
    # 世界の要約が違うと、参照との確かめ（sim）と、指紋の写しとの確かめ（fingerprint）の両方が落ちる。
    # アプリが、入力フレームの代わりに、何も押していない入力フレームを世界へ渡す。
    ("run_world_gets_neutral_instead_of_the_frame", [rep(APP_PY, IN_UPDATE, "        self.flow.step(NEUTRAL)\n")], RUN, {1}, "failed=sim,fingerprint not_yet="),
    # 台本を1 tickずらして読む。
    ("run_script_read_one_tick_off", [rep(APP_PY, FROM_SCRIPT, FROM_SCRIPT.replace("self.ticks", "self.ticks + 1"))], RUN, {1}, "failed=sim,fingerprint not_yet="),
    # 台本を、世界のtickで引く（世界が無い間だけ、更新の数）。走行から始める回は、2つが同じ数なので、通る。タイトルから始める回では、走行に入ると、台本が
    # 頭に戻る。
    ("run_default_script_is_read_by_the_tick_of_the_world", [SCRIPT_BY_THE_WORLD_TICK], RUN_DEFAULT, {1}, "failed=sim fingerprint=skipped"),
    ("control_run_passes_when_the_script_is_read_by_the_tick_of_the_world", [SCRIPT_BY_THE_WORLD_TICK], RUN, {0}, "run: OK driver=flip input=script"),
    # 台本があるのに、入力アダプタから読む。
    ("run_script_is_ignored", [rep(APP_PY, "        if self.script is not None:\n", "        if False:\n")], RUN, {1}, "failed=input_source,adapter_reads,direct_reads,sim,fingerprint not_yet="),
    # 台本のときも、直読みを呼ぶ。値は変わらないので、呼んだ回数でしか見えない。
    ("run_direct_read_called_with_a_script", [rep(APP_PY, FROM_SCRIPT, "            " + DIRECT_READ + FROM_SCRIPT)], RUN, {1}, "failed=direct_reads not_yet="),
    ("run_ticks_shorter_than_the_script", [], tool("run", "--ticks", "60"), {2}, "reason=ticks_shorter_than_script"),
    ("run_script_file_is_not_a_script", [], tool("run", "--script", BUDGETS_JSON), {2}, "reason=script_unreadable"),
    ("run_script_file_is_missing", [], tool("run", "--script", "tools/no_such_script.json"), {2}, "reason=script_unreadable"),
    # 道具が、台本を相対パスで渡す。アプリは、起動時に例外にする（pyxel.init が作業ディレクトリを変えるため）。
    ("run_script_path_is_relative", [RELATIVE_SCRIPT], RUN, {1}, "reason=app_exit_code"),
    # 上の件の対。同じ相対パスのまま、アプリの絶対パスの検査を外すと、最後まで回って通る。
    # 上の件が落ちる理由が、ファイルが見つからないことではなく、検査であることの確かめ（壊さない件と同じく、0で通ること）。
    (
        "control_run_relative_script_path_passes_without_the_check",
        [RELATIVE_SCRIPT, rep(APP_PY, ABS_SCRIPT_CHECK, "        if False:\n")],
        RUN, {0}, "run: OK driver=flip input=script",
    ),
    # --- 入力の土台：run --realtime（台本を渡さず、入力アダプタを実物のPyxelで毎tick呼ぶ） ---
    ("run_realtime_adapter_read_twice_per_tick", [rep(APP_PY, FROM_ADAPTER, "        self.adapter.read(self.js is not None, None, pedals)\n" + FROM_ADAPTER)], RUN_RT, {1}, "failed=adapter_reads not_yet="),
    # 直読みを、1 tickに2度呼ぶ。デスクトップ版では値を返さないが、呼んだ回数は数える。
    ("run_realtime_direct_read_twice_per_tick", [rep(APP_PY, FROM_ADAPTER, "        " + DIRECT_READ + FROM_ADAPTER)], RUN_RT, {1}, "failed=direct_reads not_yet="),
    # 軸のキーを btn で読む。実物のPyxelの中で落ちる。
    ("run_realtime_axis_key_read_with_btn", [rep(PYXEL_INPUT_PY, STEER_AXIS_READ, STEER_AXIS_READ.replace("-btnv", "-btn"))], RUN_RT, {1}, "reason=app_exit_code"),
    # ボタンのキーを btnv で読む（舵の軸の名を、十字キーの名に取り違える）。これも、実物のPyxelの中で落ちる。
    ("run_realtime_button_key_read_with_btnv", [rep(PYXEL_INPUT_PY, 'STEER_AXIS = "GAMEPAD1_AXIS_LEFTX"', 'STEER_AXIS = "GAMEPAD1_BUTTON_DPAD_LEFT"')], RUN_RT, {1}, "reason=app_exit_code"),
    # 割り当ての表に、Pyxelに無い定数の名前がある。起動時に落ちる（押されるまで分からない形にしない）。
    ("run_realtime_unknown_pyxel_constant", [rep(PYXEL_INPUT_PY, '"shift_up": ("KEY_S", ', '"shift_up": ("KEY_NO_SUCH", ')], RUN_RT, {1}, "reason=app_exit_code"),
    # --- 入力の土台：web-smoke（回り切れない。2。何も開かない） ---
    ("web_pad_stage_has_no_tick_to_judge", [rep(BUDGETS_JSON, '"web_pad_settle_ticks": 10', '"web_pad_settle_ticks": 30')], WEB_PAD, {2}, "reason=pad_stage_too_short"),
    ("web_stick_stage_has_no_tick_to_judge", [rep(BUDGETS_JSON, '"web_stick_lead_ticks": 15', '"web_stick_lead_ticks": 10')], WEB_STICK, {2}, "reason=stick_stage_too_short"),
    ("web_options_ticks_shorter_than_the_script", [rep(BUDGETS_JSON, '"web_options_ticks": 40', '"web_options_ticks": 10')], WEB_OPTIONS, {2}, "reason=ticks_shorter_than_script"),
    ("web_script_ticks_shorter_than_the_script", [rep(BUDGETS_JSON, '"web_script_ticks": 120', '"web_script_ticks": 40')], WEB_SCRIPT, {2}, "reason=ticks_shorter_than_script"),
    ("web_script_file_is_not_a_script", [rep(SMOKE_SCRIPT_JSON, '"segments"', '"parts"')], WEB_SCRIPT, {2}, "reason=script_unreadable"),
    # 偽のコントローラーのスクリプトが無い。例外で終わらせず（終了コード1）、回り切れない（2）にする。
    ("web_fake_gamepad_script_is_missing", [rm("tools/web/fake_gamepad.js")], WEB_PAD, {2}, "reason=no_fake_gamepad"),
    # --- 入力の土台：web-smoke の筋書き script（台本を渡して開く）。どれも、デスクトップ版の道具（run）は通る ---
    # ブラウザ版でだけ、台本を読まずに入力アダプタから読む。
    (
        "web_script_ignored_only_in_browser",
        [rep(APP_PY, "        if self.script is not None:\n", "        if self.script is not None and sys.platform != 'emscripten':\n")],
        WEB_SCRIPT, {1}, "failed=script.input_source",
    ),
    # 入力の跡が打ち切られる（件数の上限が小さい）。合格にしない。
    ("web_script_trace_is_truncated", [rep(BUDGETS_JSON, '"web_input_trace_max": 400', '"web_input_trace_max": 5')], WEB_SCRIPT, {1}, "failed=script.trace_complete"),
    # アナログ値の整数を受けない。台本の 1.0 と -1.0 は、JavaScriptを通ると整数で届くので、ブラウザ版でだけ落ちる。
    ("web_script_whole_analog_values_are_rejected", [rep(FRAME_PY, INT_TO_FLOAT, "")], WEB_SCRIPT, {1}, "failed=script.error_overlay"),
    # --- 入力の土台：web-smoke の筋書き gamepad（偽のコントローラーを差し込んで開く） ---
    ("web_pad_steer_axis_sign_is_kept", [rep(PYXEL_INPUT_PY, STEER_AXIS_READ, STEER_AXIS_READ.replace("-btnv", "btnv"))], WEB_PAD, {1}, "failed=gamepad.pad_stage_5"),
    ("web_pad_triggers_are_swapped", [rep(PYXEL_INPUT_PY, "            left, right = direct\n", "            right, left = direct\n")], WEB_PAD, {1}, "failed=gamepad.pad_stage_3,gamepad.pad_stage_4"),
    # 直読みができたtickに、Pyxel経由の2値のトリガーをデジタル値へ入れる。
    ("web_pad_pyxel_trigger_goes_digital_beside_a_direct_read", [rep(PYXEL_INPUT_PY, DIRECT_ANALOG, DIRECT_PLUS_DIGITAL)], WEB_PAD, {1}, "failed=gamepad.pad_stage_3,gamepad.pad_stage_4"),
    # 空のコントローラーの枠を見分けずに、属性を読む。例外は捕まえられて「未接続」と同じ値になるので、直読みの警告でしか落ちない。
    ("web_pad_empty_slot_is_not_told_apart", [rep(WEB_INPUT_PY, SKIP_EMPTY_SLOT, "")], WEB_PAD, {1}, "failed=gamepad.input_warn"),
    # tick の印を置かない。偽のコントローラーが、予定を進められない。
    ("web_pad_tick_mark_is_not_set", [rep(APP_PY, "            web_bridge.mark_tick(self.js, self.ticks)\n", "            pass\n")], WEB_PAD, {1}, "failed=gamepad.pad_plan"),
    # --- はみ出しの検査：screen-check（はみ出しがあれば1） ---
    ("screen_text_longer_than_its_box", [TEXT_TOO_LONG], SCREEN, {1}, "violations=2 not_checked=0 failed=debug/typical,debug/extreme kinds=out_of_box"),
    ("screen_text_off_screen", [TEXT_OFF_SCREEN], SCREEN, {1}, f"failed={HEADED_WORDS} kinds=off_screen,out_of_box"),
    ("screen_text_not_ascii", [TEXT_NOT_ASCII], SCREEN, {1}, "violations=2 not_checked=0 failed=debug/typical,debug/extreme kinds=bad_char"),
    # 極端な値のときだけ、はみ出す。落ちるのは extreme だけ（ふつうの値だけを回す検査なら、通ってしまう）。
    ("screen_overflow_only_in_extreme_variant", [TEXT_TOO_LONG_WHEN_EXTREME], SCREEN, {1}, "violations=1 not_checked=0 failed=debug/extreme kinds=out_of_box"),
    # 文字を2つ、同じ位置に置く（文字どうしの重なり）。実描画の回数の文字を、tick の文字の位置 (4, 17) へ動かす。
    ("screen_two_texts_at_the_same_place", [rep(SCREENS_PY, RENDER_TEXT_AT, RENDER_TEXT_AT.replace("(4, 25,", "(4, 17,"))], SCREEN, {1}, "violations=2 not_checked=0 failed=debug/typical,debug/extreme kinds=text_overlap"),
    # 矩形の幅を0にする（空の矩形）。
    ("screen_rectangle_without_width", [rep(SCREENS_PY, BAR_RECT, BAR_RECT.replace("SCREEN_W, 12", "0, 12"))], SCREEN, {1}, f"violations={2 * len(HEADED)} not_checked=0 failed={HEADED_WORDS} kinds=empty"),
    # 囲みの1つから `with` を外す（開かれなかった囲み）。中の文字は囲みに入らないので、囲みの外へ出ても数えられなくなる。
    (
        "screen_box_declared_without_with",
        [rep(SCREENS_PY, STATUS_BOX, STATUS_BOX.replace("    with canvas.box(", "    canvas.box(").replace("):\n", ")\n    if True:\n"))],
        SCREEN, {1}, "violations=2 not_checked=0 failed=debug/typical,debug/extreme kinds=box_not_entered",
    ),
    # --- はみ出しの検査：screen-check（回り切れなければ2。合格にしない） ---
    ("screen_raises", [rep(SCREENS_PY, SCREEN_HEAD, "    raise RuntimeError('planted')\n" + SCREEN_HEAD)], SCREEN, {2}, f"screens={SHOTS - 2}/{SHOTS} violations=0 not_checked=2"),
    ("screen_draws_nothing", [rep(SCREENS_PY, SCREEN_HEAD, "    return\n" + SCREEN_HEAD)], SCREEN, {2}, f"screens={SHOTS - 2}/{SHOTS} violations=0 not_checked=2"),
    ("screen_only_unknown_name", [], tool("screen_check", "--only", "nosuch"), {2}, "reason=unknown_screen"),
    ("screen_no_variants", [NO_VARIANTS], SCREEN, {2}, "screens=0/0 violations=0 not_checked=0 reason=nothing_planned"),
    ("screen_registered_without_fixtures", [SCREEN_WITHOUT_FIXTURES], SCREEN, {2}, f"screens={SHOTS}/{SHOTS + 2} violations=0 not_checked=2"),
    # 画面の組み立てのモジュールが、読み込めない（構文の誤り）。例外で終わらせず（終了コード1）、回り切れない（2）にする。
    ("screen_module_cannot_be_loaded", [SCREENS_SYNTAX_ERROR], SCREEN, {2}, "screens=0/0 violations=0 not_checked=0 reason=cannot_load"),
    # --- 画面の登録と配線：test（突き合わせのテストと、アプリから画面への配線の守りのテスト） ---
    ("test_screen_registered_without_fixtures", [SCREEN_WITHOUT_FIXTURES], tool("test", "-k", "test_fixtures"), {1}, "reason=failed"),
    ("test_logic_screen_without_registration", [rep(FLOW_PY, "SCREEN_NAMES = (*FLOW_SCREENS, SCREEN_DEBUG)", 'SCREEN_NAMES = (*FLOW_SCREENS, SCREEN_DEBUG, "theater")')], tool("test", "-k", "test_fixtures"), {1}, "reason=failed"),
    # アプリが、いちばん上の画面だけを描く（ポーズの下の、HUDが消える）。debug を、既定で出す。HUDと差し替えずに、いちばん上へ重ねる。どれも、run は通る
    # （2Dの絵は、描画命令の画素があることまでしか見ない）。守りのテストで拾う。
    (
        "test_app_draws_only_the_top_screen", [rep(APP_PY, "        for name, view in views:\n", "        for name, view in views[-1:]:\n")],
        tool("test", "-k", "screens and every_view_of_the_flow"), {1}, "reason=failed",
    ),
    ("test_app_shows_the_debug_by_default", [rep(APP_PY, DEBUG_BY_DEFAULT, DEBUG_BY_DEFAULT.replace("False", "True"))], tool("test", "-k", "screens and every_view_of_the_flow"), {1}, "reason=failed"),
    (
        "control_run_default_passes_when_the_debug_is_shown_by_default", [rep(APP_PY, DEBUG_BY_DEFAULT, DEBUG_BY_DEFAULT.replace("False", "True"))],
        RUN_DEFAULT, {0}, "run: OK driver=flip input=script",
    ),
    (
        "test_app_draws_the_debug_over_the_hud", [rep(APP_PY, DEBUG_IN_PLACE, "            views = (*views, (SCREEN_DEBUG, self.debug_view(self.flow.session)))\n")],
        tool("test", "-k", "screens and every_view_of_the_flow"), {1}, "reason=failed",
    ),
    # 画面の組み立て：選んでいる行の印を出さない（色だけになる）。無効の周のタイムの色を変えない。VOID の代わりに、時刻を出す。秒の頭の0を落とす。
    ("test_screens_picked_row_has_no_sign", [rep(SCREENS_PY, "                canvas.text(left + 4, y + 3, PICK_MARK, COL_TEXT)\n", "")], tool("test", "-k", "screens and picked_row"), {1}, "passed=0 failed=28 "),
    ("test_screens_voided_lap_keeps_its_colour", [rep(SCREENS_PY, "TIME_VOID: COL_VOID", "TIME_VOID: COL_TEXT")], tool("test", "-k", "screens and colour_of_its_kind"), {1}, "passed=4 failed=1 "),
    ("test_screens_result_shows_the_time_of_a_void_lap", [rep(SCREENS_PY, "time_text(row.time_ms) if row.valid else VOID", "time_text(row.time_ms)")], tool("test", "-k", "screens and marks_the_void"), {1}, "reason=failed"),
    ("test_screens_time_text_drops_the_leading_zero", [rep(SCREENS_PY, "{value // 1000 % 60:02d}", "{value // 1000 % 60}")], tool("test", "-k", "screens and time_text"), {1}, "reason=failed"),
    # 選択の車名の幅を、いちばん長い車名より狭くする。出荷する4台の名では重ならず、試験用データの14字の名で、右の印と重なる。
    ("test_screens_select_is_narrower_than_the_longest_name", [rep(SCREENS_PY, "VALUE_AT, VALUE_CHARS = 84, 14", "VALUE_AT, VALUE_CHARS = 84, 12")], tool("test", "-k", "screens and every_car_of_the_test_pack"), {1}, "passed=0 failed=1 "),
    # 囲みどうしの重なり。はみ出しの検査は、文字どうしの重なりしか数えないので、テストで拾う：ポーズの囲みを、debug の下の帯に重なる所へ下げる。HUDの
    # タイムの囲みを、ポーズの囲みにだけ重なる所まで広げる（HUDの中の、逆向きの知らせの囲みには、触れない）。周の番号（大きい字）を、LAP の字に重ねる。
    ("test_screens_pause_box_lies_on_the_debug_band", [rep(SCREENS_PY, "PAUSE_BOX = (96, 52, 128, 117)", "PAUSE_BOX = (96, 92, 128, 117)")], tool("test", "-k", "screens_race and do_not_touch"), {1}, "passed=0 failed=1 "),
    ("test_screens_hud_times_lie_on_the_pause_box", [HUD_TIMES_ON_THE_PAUSE], tool("test", "-k", "screens_race and do_not_touch"), {1}, "passed=0 failed=1 "),
    ("test_screens_hud_lap_number_lies_on_its_label", [rep(SCREENS_PY, HUD_LAP_PLACE, HUD_LAP_PLACE.replace("20", "12"))], tool("test", "-k", "screens_race and do_not_touch"), {1}, "passed=0 failed=1 "),
    ("control_screen_check_passes_when_the_hud_lies_on_the_pause_box", [HUD_TIMES_ON_THE_PAUSE], SCREEN, {0}, SCREENS_OK),
    # 無効の周で、タイムのほかの字の色も変える（周の番号）。
    (
        "test_screens_lap_number_changes_its_colour_in_a_voided_lap", [rep(SCREENS_PY, "str(view.lap), COL_TEXT, HUD_SCALE)", "str(view.lap), TIME_COLORS[view.time_state], HUD_SCALE)")],
        tool("test", "-k", "screens and nothing_but_the_colour"), {1}, "passed=0 failed=1 ",
    ),
    # HUDの周の囲みを、ポーズの題の字の所へ動かす。どちらも単独では収まるので、重ねた組を回さないと、見えない。重ねた組を、道具へ渡さない。
    (
        "screen_check_hud_text_lies_under_the_pause_text", [rep(SCREENS_PY, HUD_LAP_PLACE, "LAP_BOX, LAP_AT = (100, 56, 46, 14), 118")],
        SCREEN, {1}, "violations=2 not_checked=0 failed=race_pause/typical,race_pause/extreme kinds=text_overlap",
    ),
    ("test_fixtures_overlays_are_not_handed_to_the_tools", [rep(FIXTURES_PY, "    return (*SCREENS, *OVERLAYS)\n", "    return tuple(SCREENS)\n")], tool("test", "-k", "fixtures and overlays_are"), {1}, "reason=failed"),
    # はみ出しの検査が、囲みの外を数えない。
    ("test_overflow_check_ignores_the_boxes", [rep("clipping_point/cp_ui/check.py", "    if parent != SCREEN_BOX:\n", "    if False:\n")], tool("test", "-k", "test_ui_check"), {1}, "reason=failed"),
    # はみ出しの検査が、開かれなかった囲みを数えない。
    ("test_overflow_check_ignores_boxes_that_were_not_entered", [rep("clipping_point/cp_ui/check.py", "        if index not in canvas.entered:\n", "        if False:\n")], tool("test", "-k", "test_ui_check"), {1}, "reason=failed"),
    # 分野「カメラと画面の状態」のテストの絞りが、突き合わせのテストに当たらない（絞りを、カメラと flow だけに戻す）。
    (
        "test_flow_area_does_not_select_the_registry_tests",
        [rep("tools/verify.py", '"camera or flow or views or replay_screen or shown or options or fixtures or screens or fingerprint"', '"camera or flow"')],
        tool("test", "-k", "test_verify"), {1}, "reason=failed",
    ),
    # --- 巡回の口：test（保存する絵の中身。道具 tour は、画像の大きさまでしか見ない） ---
    # 全体の絵を、描く前に消さない。前の件の絵が残る。命令の数も、画面が空でないことも変わらないので、道具は通る。
    ("test_tour_whole_picture_is_not_cleared", [rep(TOUR_APP_PY, TOUR_CLEAR_WHOLE, "    pass\n")], tool("test", "-k", "test_tour"), {1}, "reason=failed"),
    # 見本データの変種を取り違える（どの変種でも、ふつうの値で描く）。極端な値の名の画像が、ふつうの値の絵になる。
    ("test_tour_draws_the_typical_values_for_every_variant", [rep(TOUR_APP_PY, TOUR_BUILD, 'fixtures.compose(screen, "typical")')], tool("test", "-k", "test_tour"), {1}, "reason=failed"),
    # --- 巡回：tour（実物の画素と照らす。問題があれば1） ---
    # 文字の幅の計算を小さく間違える。screen_check は通る（control_screen_check_passes_with_text_metrics_too_small）。
    # 全部の画面の、文字の命令の全部。HUDのベストの時刻は、数えた幅で右にそろえるので、狭く数えると、画面の右へも出る（HUDのある絵に、1つずつ）。
    (
        "tour_text_metrics_too_small", [FONT_TOO_NARROW],
        TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={COMMAND_KINDS['text'] + HUD_SHOTS} failed=ink_outside,margin_ink",
    ),
    # 実行の側で、縁だけの矩形を、命令より2ピクセル広く描く。
    (
        "tour_outline_drawn_wider_than_its_command", [rep(EXECUTE_PY, EXEC_RECTB, EXEC_RECTB.replace("command.w,", "command.w + 2,"))],
        TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={COMMAND_KINDS['rectb']} failed=ink_outside",
    ),
    # 実行の側で、文字の命令を描かない。どの画面も、文字のほかの絵があり、全体の絵は空にならないので、命令ごとに照らさないと見えない。
    (
        "tour_text_commands_not_drawn", [rep(EXECUTE_PY, EXEC_TEXT, "            pass\n")],
        TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={COMMAND_KINDS['text']} failed=no_ink",
    ),
    # 実行の側で、線を、命令より1ピクセル下に描く。どの線も、矩形の外へ出る。横の線は、矩形の内に、画素が残らない。
    (
        "tour_line_drawn_at_another_place",
        [rep(EXECUTE_PY, EXEC_LINE, EXEC_LINE.replace("command.y1 + oy,", "command.y1 + oy + 1,").replace("command.y2 + oy,", "command.y2 + oy + 1,"))],
        TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={COMMAND_KINDS['line'] + COMMAND_KINDS['flat_line']} failed=ink_outside,no_ink",
    ),
    # 画面が、余白へ描く（線が、画面の右へ4ピクセル出る）。はみ出しの検査も数える。
    ("tour_screen_draws_into_the_margin", [rep(SCREENS_PY, UNDER_BAR, UNDER_BAR.replace("SCREEN_W - 1", "SCREEN_W + 3"))], TOUR, {1}, f"problems={4 * len(HEADED)} failed=margin_ink,violation"),
    ("tour_overflow_only_in_extreme_variant", [TEXT_TOO_LONG_WHEN_EXTREME], TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems=1 failed=violation"),
    # --- 巡回：tour（回り切れなければ2。合格にしない） ---
    # ふつうの値を飛ばして、極端な値だけを回す。
    ("tour_one_variant_skipped", [rep(TOUR_APP_PY, TOUR_VARIANTS, TOUR_VARIANTS.replace("VARIANTS:", "VARIANTS[1:]:"))], TOUR, {2}, f"shots={SHOTS // 2}/{SHOTS} commands={COMMANDS['extreme']} scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0 incomplete=missing_shot"),
    (
        "tour_exception_midway",
        [rep(TOUR_APP_PY, TOUR_VARIANTS, TOUR_VARIANTS + "            if variant == 'extreme':\n                raise RuntimeError('planted')\n")],
        TOUR, {2}, "reason=app_exit_code",
    ),
    ("tour_only_unknown_name", [], tool("tour", "--only", "nosuch"), {2}, "reason=unknown_screen"),
    # 見本データの変種が無い。画面の予定が0件（3Dの絵の予定はあっても、合格にしない）。
    ("tour_no_variants", [NO_VARIANTS], TOUR, {2}, f"shots=0/0 commands=0 scenes=0/{SCENE_COUNT} problems=0 reason=nothing_planned"),
    ("tour_screen_registered_without_fixtures", [SCREEN_WITHOUT_FIXTURES], TOUR, {2}, "reason=cannot_build"),
    # 画面の組み立てのモジュールが、読み込めない（構文の誤り）。アプリを回す前に、道具が止まる。
    ("tour_screen_module_cannot_be_loaded", [SCREENS_SYNTAX_ERROR], TOUR, {2}, "shots=0/0 commands=0 scenes=0/0 problems=0 reason=cannot_load"),
    # 巡回の口が、画面を回す前に止まる。時間切れ。
    ("tour_stall_hits_timeout", [rep(TOUR_APP_PY, TOUR_READY, TOUR_READY + "    time.sleep(3600)\n")], tool("tour", "--timeout", "4"), {2}, "reason=timeout timeout_s=4"),
    # 巡回の口が、結果ファイルに、JSONでない字を書く。
    ("tour_result_file_is_not_json", [rep(TOUR_APP_PY, TOUR_WRITE_RESULT, "        f.write('not json')\n")], TOUR, {2}, "reason=result_unreadable"),
    # 巡回が、命令ごとの照合を飛ばす（1つ飛ばす。全部飛ばす）。照らした命令の数が、道具が組み立てた命令の数と合わない。
    ("tour_one_command_not_checked", [rep(TOUR_APP_PY, TOUR_COMMANDS, TOUR_COMMANDS.replace("(commands)", "(commands[1:])"))], TOUR, {2}, f"shots=0/{SHOTS} commands=0 scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0 incomplete=commands_checked"),
    ("tour_no_command_checked", [rep(TOUR_APP_PY, TOUR_COMMANDS, TOUR_COMMANDS.replace("(commands)", "(commands[:0])"))], TOUR, {2}, f"shots=0/{SHOTS} commands=0 scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0 incomplete=commands_checked"),
    # 巡回が、全体の絵でない絵を保存する（余白ごとの大きさ）。画像を保存しない。全体の絵を描かない（画面が空）。
    ("tour_saves_the_picture_with_its_margin", [rep(TOUR_APP_PY, TOUR_SAVE, "    whole.save(path, SHOT_SCALE)\n")], TOUR, {2}, "incomplete=image_size"),
    ("tour_saves_no_picture", [rep(TOUR_APP_PY, TOUR_SAVE, "    pass\n")], TOUR, {2}, "incomplete=no_image"),
    ("tour_whole_picture_is_blank", [rep(TOUR_APP_PY, TOUR_DRAW_WHOLE, "    len(commands)\n")], TOUR, {2}, "incomplete=blank_screen"),
    # アプリが、何も回さずに終了コード0で終わる。前回の合格の形の結果ファイルと画像が残っていても、読まない。
    (
        "tour_stale_result_is_not_reused",
        [
            add("out/tour/result.json", STALE_TOUR_RESULT),
            *(add_bytes(f"out/tour/{shot['file']}", STALE_TOUR_PNG) for shot in json.loads(STALE_TOUR_RESULT)["shots"]),
            *(add_bytes(f"out/tour/{SCENE_FILE_HEAD}{name}.png", STALE_TOUR_PNG) for name in SCENE_SHOT_VIEWS),
            rep(TOUR_APP_PY, TOUR_READY, TOUR_READY + "    pyxel.quit()\n"),
        ],
        TOUR, {2}, "reason=no_result_file",
    ),
    # 道具が、結果ファイルを相対パスで渡す。アプリは、起動時に例外にする（pyxel.init が作業ディレクトリを変えるため）。
    ("tour_result_path_is_relative", [TOUR_RELATIVE_RESULT], TOUR, {2}, "reason=app_exit_code"),
    # 上の件の対。同じ相対パスのまま、アプリの絶対パスの検査を外すと、アプリは終了コード0で終わるが、結果ファイルが
    # 道具の見る所に無い。上の件が落ちる理由が、検査であることの確かめ（落ち方が変わること）。
    (
        "tour_relative_result_path_gets_lost_without_the_check",
        [TOUR_RELATIVE_RESULT, rep(TOUR_APP_PY, "    if not os.path.isabs(result_path):\n", "    if False:\n")],
        TOUR, {2}, "reason=no_result_file",
    ),
    # 画面なしで回す口と、巡回の口を、同時に開く。アプリは、起動時に例外にする。
    ("tour_both_app_switches_at_once", [TOUR_BOTH_SWITCHES], TOUR, {2}, "reason=app_exit_code"),
    # 上の件の対。同じ環境変数のまま、アプリの検査を外すと、巡回して通る（壊さない件と同じく、0で通ること）。
    (
        "control_tour_both_app_switches_pass_without_the_check",
        [TOUR_BOTH_SWITCHES, rep(TOUR_APP_PY, '    if env.get("CP_SMOKE", ""):\n', "    if False:\n")],
        TOUR, {0}, f"tour: OK shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0",
    ),
    # --- 保存の口と保存する項目：test ---
    # 封筒のチェックサムを見ない。1ビットの違いを、壊れた値にしなくなる。
    ("test_envelope_checksum_is_not_checked", [rep(STORAGE_PY, CHECKSUM_CHECK, "    if False:\n")], tool("test", "-k", "test_storage"), {1}, "reason=failed"),
    # ファイルの保存先が、最後の1バイトを落として書く（run の側は run_file_backend_drops_the_last_byte）。
    ("test_file_backend_drops_the_last_byte", [FILE_DROPS_LAST_BYTE], tool("test", "-k", "test_storage_file"), {1}, "reason=failed"),
    # 設定の項目を1つ、保存の本体から落とす。
    ("test_settings_item_dropped_from_the_payload", [rep(PROFILE_PY, TO_PLAIN, TO_PLAIN.replace("(value))}", '(value)) if item.name != "view"}'))], tool("test", "-k", "test_profile"), {1}, "reason=failed"),
    # 設定に項目を足して、保存する項目の一覧の写しを直さない。回すのは、一覧の写しのテスト1件だけ（道具の側は fingerprint_settings_item_added_without_the_snapshot）。
    ("test_settings_item_added_without_the_snapshot", [rep(PROFILE_PY, LAST_SETTING, ONE_MORE_SETTING)], TEST_SCHEMA_SNAPSHOT, {1}, "reason=failed"),
    # 範囲と、選べる値だけを変えて、形式バージョンも、一覧の写しも、そのまま（音量の上限。ペダルの割り当て）。
    ("test_settings_range_changed_without_the_snapshot", [rep(PROFILE_PY, VOLUME_RANGE, VOLUME_RANGE.replace("10", "20"))], TEST_SCHEMA_SNAPSHOT, {1}, "reason=failed"),
    ("test_controls_choice_changed_without_the_snapshot", [rep(PROFILE_PY, PEDALS_ITEM, PEDALS_ITEM.replace("(PEDALS)", '((*PEDALS, "auto"))'))], TEST_SCHEMA_SNAPSHOT, {1}, "reason=failed"),
    # 保存しない項目の一覧に、無い項目の名を足す。
    ("test_not_saved_list_names_an_item_that_does_not_exist", [rep(PROFILE_PY, "NOT_SAVED = {}\n", 'NOT_SAVED = {"Settings.no_such_item": "planted: an item that does not exist"}\n')], tool("test", "-k", "test_profile"), {1}, "reason=failed"),
    # 新しい形式バージョンの値を、読み込みが退避して、既定値で上書きする。返す結果は、壊していないときと同じにする（退避したことだけで落ちること）。
    ("test_load_sets_aside_a_newer_format_version", [rep(PROFILE_PY, LOAD_NEWER, "        _set_aside(store, key, default)\n" + LOAD_NEWER)], tool("test", "-k", "profile_load_row_4 and gives_defaults"), {1}, "passed=0 failed=1 "),
    # 新しい形式バージョンの値がある鍵へ、put が上書きする（守りを外す）。
    ("test_put_overwrites_a_newer_format_version", [rep(STORAGE_PY, NEWER_GUARD, "            if False:\n")], tool("test", "-k", "test_storage"), {1}, "reason=failed"),
    # 読み込みが、保存先の例外を外へ出す。
    ("test_load_lets_a_backend_error_out", [rep(PROFILE_PY, LOAD_UNREADABLE, "    except StorageError:\n        raise\n")], tool("test", "-k", "test_profile"), {1}, "reason=failed"),
    # 読み込みが、退避の失敗のうち、容量超過（StorageFull）だけを捕まえる。退避の途中の、ほかの失敗（元の鍵の削除、退避のための読み直し）が
    # 外へ出て、起動のたびに止まる。回すのは、その道のテストだけ（ほかのテストは、捕まえる型を狭めても通る）。
    ("test_load_lets_a_set_aside_failure_that_is_not_full_out", SET_ASIDE_CATCHES_ONLY_FULL, TEST_SET_ASIDE_MIDWAY, {1}, "reason=failed"),
    # localStorage の保存先が、base64 として読めない値を例外にする。
    ("test_web_backend_raises_on_a_value_that_is_not_base64", [rep(WEB_STORAGE_PY, WEB_NOT_BASE64, "            raise\n")], tool("test", "-k", "test_storage_web"), {1}, "reason=failed"),
    # 知らせを、表示用の値へ渡さない。ふつうの起動では知らせが無いので、run も、web-smoke の probe も通る。守りのテストで拾う
    # （ブラウザ版で実際に落ちることは web_blocked_notice_is_not_passed_to_the_view）。
    ("test_notice_is_not_passed_to_the_view", [NO_NOTICE_IN_VIEW], tool("test", "-k", "test_screens"), {1}, "reason=failed"),
    # 操作設定が壊れているときに、設定まで退避する（逆も）。操作設定の既定を、渡された値でなく、モジュールの中の値で埋める。
    ("test_load_sets_every_key_aside", [rep(PROFILE_PY, SET_ASIDE_ONE_KEY, "        for each in SAVED_KEYS:\n            store.quarantine(each.name)\n")], tool("test", "-k", "profile and leaves_the_other_one_alone"), {1}, "passed=0 failed=2 "),
    ("test_load_fills_the_controls_with_defaults_of_its_own", [rep(PROFILE_PY, LOAD_CONTROLS, CONTROLS_DEFAULT_INSIDE)], tool("test", "-k", "profile and load_all_reads_both"), {1}, "passed=0 failed=1 "),
    # 保存の係：値が変わっていないのに書く、書けなかった鍵を、次の時に書き直さない、書いてよくない鍵に書こうとする。
    ("test_keeper_writes_unchanged_values", [rep(PROFILE_PY, KEEPER_SKIPS, "            if False:\n")], tool("test", "-k", "profile_keeper and only_once"), {1}, "passed=0 failed=1 "),
    ("test_keeper_forgets_what_could_not_be_written", [rep(PROFILE_PY, KEEPER_MOVES_ON, "            self._known[key.name] = value\n")], tool("test", "-k", "profile_keeper and writes_again"), {1}, "passed=0 failed=2 "),
    # （新しい形式バージョンの鍵は、保存の口の守りも断る。壊れていて退避できない鍵は、この係だけが守る）。残らないことを、知らせない。理由を取り違える。
    ("test_keeper_writes_a_key_that_may_not_be_written", [rep(PROFILE_PY, KEEPER_REFUSES, "            if False:\n")], tool("test", "-k", "profile_keeper and notice_of_the_start"), {1}, "passed=0 failed=1 "),
    ("test_keeper_does_not_tell_what_is_not_kept", [rep(PROFILE_PY, KEEPER_TELLS, "")], tool("test", "-k", "profile_keeper and (may_not_be_written or notice_of_the_start or cannot_be_read)"), {1}, "passed=0 failed=4 "),
    ("test_keeper_hides_that_a_newer_version_is_the_reason", [rep(PROFILE_PY, KEEPER_WHY, "        return NOTICE_NOT_SAVED\n")], tool("test", "-k", "profile_keeper and may_not_be_written"), {1}, "passed=0 failed=2 "),
    # 画面の状態：決定しても、保存の係を呼ばない。作られるとき（起動時）に呼ぶ。決定せずに戻った変速を、保存する。書けなかった知らせを、出さない。
    ("test_flow_decision_is_not_kept", [rep(FLOW_PY, FLOW_KEEPS, '        notice = ""\n')], tool("test", "-k", "flow and kept_once"), {1}, "passed=0 failed=1 "),
    ("test_flow_keeps_at_the_start", [rep(FLOW_PY, FLOW_READ_NOTICE, FLOW_READ_NOTICE + "        keep(saved.settings, saved.controls)\n")], tool("test", "-k", "flow and nothing_is_kept"), {1}, "passed=0 failed=1 "),
    (
        "test_flow_keeps_a_choice_that_was_not_decided",
        [rep(FLOW_PY, FLOW_SELECT_BACK, FLOW_SELECT_BACK + "            self._save(replace(self._settings, transmission=self._transmission, assist=self._assist))\n")],
        tool("test", "-k", "flow and nothing_is_kept"), {1}, "passed=0 failed=1 ",
    ),
    ("test_flow_failed_save_is_not_told", [rep(FLOW_PY, FLOW_TOLD, "        if False:\n")], tool("test", "-k", "flow and failed_save"), {1}, "passed=0 failed=1 "),
    ("test_flow_successful_save_clears_the_notice", [rep(FLOW_PY, FLOW_TOLD, "        if True:\n")], tool("test", "-k", "flow and failed_save"), {1}, "passed=0 failed=1 "),
    # 操作設定の画面：PRESET が、両方の扱いを戻す。替えた値が、いまの世界へ届かない。やり直しと、もう一度で、古い値に戻る。
    ("test_flow_options_preset_brings_back_both_handlings", [rep(FLOW_PY, FLOW_PRESET, "            self._edited = replace(self._presets, pedals=self._edited.pedals)\n")], tool("test", "-k", "flow_options and preset_brings_back"), {1}, "passed=0 failed=2 "),
    ("test_flow_options_do_not_reach_the_world", [rep(FLOW_PY, FLOW_SWAP, "                pass\n")], tool("test", "-k", "flow_options and from_the_first_tick"), {1}, "passed=0 failed=3 "),
    ("test_flow_options_are_lost_with_a_new_race", [rep(FLOW_PY, FLOW_SWAP_START, "                pass\n")], tool("test", "-k", "flow_options and from_the_first_tick"), {1}, "passed=0 failed=3 "),
    # 開いて閉じただけで、開始の指定で渡した値を、保存の値で上書きする。閉じた時に、保存しない。決定していない変速まで、保存する。
    ("test_flow_options_overwrite_the_given_start", [rep(FLOW_PY, FLOW_CHANGED, "        changed, self._controls = True, self._edited\n")], tool("test", "-k", "flow_options and do_not_touch_the_world"), {1}, "passed=0 failed=1 "),
    ("test_flow_options_are_not_kept", [rep(FLOW_PY, FLOW_CLOSES, "")], tool("test", "-k", "flow_options and without_what_was_not_decided"), {1}, "passed=0 failed=1 "),
    (
        "test_flow_options_keep_a_choice_that_was_not_decided",
        [rep(FLOW_PY, FLOW_CLOSES, FLOW_CLOSES.replace("**self._volumes", "**self._volumes, transmission=self._transmission, assist=self._assist"))],
        tool("test", "-k", "flow_options and without_what_was_not_decided"), {1}, "passed=0 failed=1 ",
    ),
    # view() が、下の画面も返す。割り当てが、入力アダプタへ届かない。いつも ANALOG で開く。開いた時に、世界の操作補正の状態から読む（やり直しの直後は、アナログ）。
    ("test_flow_options_show_the_screen_below_too", [rep(FLOW_PY, FLOW_SHOWN, "for name, cursor in self._stack)\n")], tool("test", "-k", "flow and from_the_bottom_up"), {1}, "passed=0 failed=1 "),
    ("test_flow_pedals_do_not_reach_the_adapter", [rep(FLOW_PY, FLOW_PEDALS, "        return PEDALS_TRIGGER\n")], tool("test", "-k", "flow and pedals_of_the_adapter"), {1}, "passed=0 failed=1 "),
    ("test_flow_options_always_open_with_analog", [rep(FLOW_PY, FLOW_STEERS_DIGITAL, FLOW_STEERS_DIGITAL.replace("session.control.steer_is_digital", "False"))], tool("test", "-k", "flow_options and handling_of_the_last_race"), {1}, "passed=5 failed=5 "),
    (
        "test_flow_options_read_the_handling_when_they_open",
        [rep(FLOW_PY, FLOW_PUSH, FLOW_PUSH + "        if screen == SCREEN_OPTIONS:\n            self._digital = self.session is not None and self.session.control.steer_is_digital\n")],
        tool("test", "-k", "flow_options and handling_of_the_last_race"), {1}, "passed=5 failed=5 ",
    ),
    # 画面に出す項目に、替えても何も変わらない項目を入れる。選んでいる値を、色だけで示す。ポーズの囲みが低く、いちばん下の行の帯が、案内の字にかかる。
    ("test_controls_an_item_that_changes_nothing_is_shown", [rep(CONTROLS_PY, ANALOG_ITEMS_LINE, "ANALOG_ITEMS = ITEMS\n")], tool("test", "-k", "controls and items_of_each_handling"), {1}, "passed=0 failed=1 "),
    ("test_screens_options_mark_the_choice_by_its_color_only", [rep(SCREENS_PY, UNDERLINE, "            pass\n")], tool("test", "-k", "screens_options and mark_the_chosen"), {1}, "passed=0 failed=6 "),
    # DRIFT CAM の、選んでいる値の印が、逆（入れているのに、OFF に付く）。
    ("test_screens_options_drift_camera_is_marked_the_wrong_way", [rep(SCREENS_PY, "ASSIST_TEXTS[view.drift_camera]", "ASSIST_TEXTS[not view.drift_camera]")], tool("test", "-k", "screens_options and mark_the_chosen"), {1}, "passed=4 failed=2 "),
    ("test_screens_pause_box_is_too_low_for_six_items", [rep(SCREENS_PY, "PAUSE_BOX = (96, 52, 128, 117)", "PAUSE_BOX = (96, 52, 128, 104)")], tool("test", "-k", "screens and sits_in_the_middle"), {1}, "passed=0 failed=6 "),
    # 段階の行の、右の言葉を、数にかかる所まで寄せる（字数の上限いっぱいの、極端な値でだけ、重なる）。
    ("screen_options_words_run_into_the_number", [rep(SCREENS_PY, "LEVEL_HIGH_AT = 158, 164, 218", "LEVEL_HIGH_AT = 158, 164, 232")], SCREEN, {1}, "text_overlap"),
    # 世界の差し替え口：走らせ方だけを替えて、値を引き直さない。アシストの違いを受ける。舵角を0へ戻す。アシストの上限を戻さない。
    ("test_sim_set_options_keeps_the_old_values", [rep(SIM_PY, SIM_SWAP, SIM_SWAP.split("\n", 1)[1])], tool("test", "-k", "sim_set_options and from_the_same_entry"), {1}, "passed=0 failed=3 "),
    ("test_sim_set_options_accepts_another_assist", [rep(SIM_PY, SIM_SWAPPABLE, SIM_SWAPPABLE.replace(")", ', "assist")'))], tool("test", "-k", "sim_set_options and refuses"), {1}, "reason=failed"),
    ("test_sim_set_options_puts_the_steering_back_to_zero", [rep(CONTROLS_PY, CONTROL_RESTART, CONTROL_RESTART + "        self.steer = 0.0\n")], tool("test", "-k", "sim_set_options and moving_car_jump"), {1}, "passed=0 failed=1 "),
    ("test_sim_set_options_keeps_the_caps", [rep(SIM_PY, SIM_SWAP, SIM_SWAP.replace("self.control.restart_assist()", "pass"))], tool("test", "-k", "sim_set_options and every_field"), {1}, "passed=0 failed=1 "),
    # 保存する項目の一覧の写しを消す。黙って作り直さない。
    ("test_schema_snapshot_deleted", [rm(SCHEMA_JSON)], TEST_SCHEMA_SNAPSHOT, {1}, "reason=failed"),
    # 乱数の式を変える。
    ("test_rng_formula_changed", [RNG_FORMULA], tool("test", "-k", "rng"), {1}, "reason=failed"),
    # --- 指紋：test（指紋のテストだけに絞る）、fingerprint、run ---
    # 世界の式を変える（入力の要約値へ入れる、入力フレームの量子化）。参照（いまのコードで計算し直す値）との確かめは通り、指紋の写しとの確かめだけが落ちる。
    ("test_world_formula_changed", [WORLD_FORMULA], TEST_FINGERPRINT, {1}, "reason=failed"),
    # 問題は、筋書きごとに1件（入力の要約値）。車は動かないので、録ったリプレイは、同じまま。
    ("fingerprint_world_formula_changed", [WORLD_FORMULA], FINGERPRINT, {1}, f"scenarios={SCENARIO_COUNT} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems={SCENARIO_COUNT} failed=world env="),
    ("run_world_formula_changed", [WORLD_FORMULA], RUN, {1}, "failed=fingerprint not_yet="),
    ("run_realtime_world_formula_changed", [WORLD_FORMULA], RUN_RT, {1}, "failed=fingerprint not_yet="),
    # 乱数の式を変える。流れの状態（要約の rng_ai）が変わる。
    ("fingerprint_rng_formula_changed", [RNG_FORMULA], FINGERPRINT, {1}, f"problems={SCENARIO_COUNT} failed=world env="),
    # 世界の式を変え、指紋の写しの環境の値も違う。環境が変わったことを、最後の1行に出す（退行とは限らない）。
    ("fingerprint_world_and_environment_changed", [WORLD_FORMULA, *OTHER_ENVIRONMENT], FINGERPRINT, {1}, f"problems={SCENARIO_COUNT} failed=world env=changed"),
    # 設定に項目を足して、保存する項目の一覧の写しを直さない。
    ("fingerprint_settings_item_added_without_the_snapshot", [rep(PROFILE_PY, LAST_SETTING, ONE_MORE_SETTING)], FINGERPRINT, {1}, f"fields={FIELD_COUNT + 1} replays={REPLAY_COUNT} problems=1 failed=schema env="),
    # 指紋の写しを消す。黙って作り直さない。
    ("test_fingerprint_snapshot_deleted", [rm(FINGERPRINT_JSON)], TEST_FINGERPRINT, {1}, "reason=failed"),
    ("fingerprint_snapshot_deleted", [rm(FINGERPRINT_JSON)], FINGERPRINT, {2}, "reason=no_snapshot missing=fingerprint.json"),
    ("run_fingerprint_snapshot_deleted", [rm(FINGERPRINT_JSON)], RUN, {2}, "reason=no_fingerprint_snapshot"),
    ("fingerprint_schema_snapshot_deleted", [rm(SCHEMA_JSON)], FINGERPRINT, {2}, "reason=no_snapshot missing=profile_schema.json"),
    # 指紋の写しが、JSONとして読めない。
    ("fingerprint_snapshot_is_not_json", [first_char(FINGERPRINT_JSON)], FINGERPRINT, {2}, "reason=no_snapshot missing=fingerprint.json"),
    # 筋書きの台本が読めない。何も照らしていないので、合格にしない。
    ("fingerprint_script_file_is_not_a_script", [rep(WORLD_SCRIPT_JSON, '"segments"', '"parts"')], FINGERPRINT, {2}, "unmade=script_120 reason=script_unreadable"),
    # 世界の要約が、文字列の集合を回した順に頼る（入力の量子化が、押しているボタンを、名の集合を回した順の番号の列で返す）。
    # 回すのは、ハッシュの種を変えた別プロセスどうしを比べるテストだけ。層の分離の検査（check）は、これを拾えない。
    ("test_summary_depends_on_the_order_of_a_set", [rep(FRAME_PY, HELD_BITS, HELD_IN_SET_ORDER)], TEST_HASH_SEED, {1}, "reason=failed"),
    ("control_check_passes_when_the_summary_depends_on_the_order_of_a_set", [rep(FRAME_PY, HELD_BITS, HELD_IN_SET_ORDER)], CHECK, {0}, "check: OK"),
    # アプリの世界の種が、筋書きの種（0）と違う。種と、流れの状態が、要約に入っている。
    ("run_world_seed_differs", [rep(FLOW_PY, "WORLD_SEED = 0\n", "WORLD_SEED = 1\n")], RUN, {1}, "failed=sim,fingerprint not_yet="),
    # --- 保存：run（保存のファイルの置き場を渡して回す。道具が、書かれたファイルを自分で読む） ---
    ("run_file_backend_drops_the_last_byte", [FILE_DROPS_LAST_BYTE], RUN, {1}, "failed=save,save_file not_yet="),
    # 保存の往復を、名前空間 main で回す。アプリの申告（往復が通った）は合っているので、道具が自分で見たファイルで落とす。
    ("run_round_trip_in_the_main_namespace", [ROUND_TRIP_IN_MAIN], RUN, {1}, "failed=save_file,save_main not_yet="),
    # アプリが、保存の往復を回さない。
    ("run_round_trip_is_not_run", [rep(APP_PY, SELFCHECK_CALL, "None")], RUN, {1}, "failed=save,save_file not_yet="),
    # 保存の往復の終わりに、既定値で書き直す。ファイルはあり、封筒も読める。落ちるのは、道具が本体を往復の見本と比べる所だけ
    # （ほかの save_file の件は、ファイルが無いか、封筒が読めないかで落ちる。「封筒が読めれば合格」の道具では、この件だけが通ってしまう）。
    ("run_round_trip_ends_with_the_defaults", [ROUND_TRIP_ENDS_WITH_DEFAULTS], RUN, {1}, f"save=file checks={CHECKS_RUN} problems=1 failed=save_file not_yet="),
    ("run_round_trip_ends_with_other_controls", [ROUND_TRIP_ENDS_WITH_OTHER_CONTROLS], RUN, {1}, f"save=file checks={CHECKS_RUN} problems=1 failed=save_file not_yet="),
    # --- ふつうの保存：run（save_main） ---
    # アプリが、起動時に設定を書く。保存の係が、読んだ値と同じでも書く（既定のまま決定する run-default で、分かる）。
    ("run_settings_are_written_at_the_start", [rep(APP_PY, APP_LOADS_SAVED, APP_LOADS_SAVED + "    profile.save(store, profile.SETTINGS, saved.settings)\n")], RUN, {1}, f"checks={CHECKS_RUN} problems=1 failed=save_main not_yet="),
    ("run_default_keeper_writes_unchanged_values", [rep(PROFILE_PY, KEEPER_SKIPS, "            if False:\n")], RUN_DEFAULT, {1}, f"checks={CHECKS_PACK} problems=1 failed=save_main fingerprint=skipped"),
    # 選択の画面で決定しても、保存しない。重ねた試験用データの回でも、同じ筋書きの保存を見る（名前空間は pack_extreme。main に書けば落ちる）。
    ("run_flow_drive_decision_is_not_saved", [rep(FLOW_PY, FLOW_KEEPS, '        notice = ""\n')], RUN_FLOW_DRIVE, {1}, "problems=1 failed=save_main fingerprint=skipped"),
    ("control_run_pack_flow_drive", [], RUN_PACK_FLOW_DRIVE, {0}, f"pack=extreme namespace=pack_extreme save=file checks={CHECKS_FLOW_DRIVE} problems=0 fingerprint=skipped"),
    ("run_pack_flow_drive_saves_into_the_main_namespace", [NAMESPACE_NOT_PASSED], RUN_PACK_FLOW_DRIVE, {1}, "problems=2 failed=save_main,data_namespace fingerprint=skipped"),
    # 操作設定の既定を、定義データからでなく、モジュールの中の値で埋める。世界が使った段階が、アプリの既定と違う。
    ("run_default_controls_default_is_inside_the_module", [rep(PROFILE_PY, LOAD_CONTROLS, CONTROLS_DEFAULT_INSIDE)], RUN_DEFAULT, {1}, f"checks={CHECKS_PACK} problems=1 failed=sim_ids fingerprint=skipped"),
    # デスクトップ版が、保存のファイルの置き場を読まない（メモリの保存先になる）。
    ("run_save_directory_is_ignored", [rep(SELECT_PY, SAVE_DIR_READ, '    directory = ""\n')], RUN, {1}, f"save=memory checks={CHECKS_RUN} problems=2 failed=save,save_file not_yet="),
    # 道具が、置き場を相対パスで渡す。アプリは、起動時に例外にする（pyxel.init が作業ディレクトリを変えるため）。
    ("run_save_directory_is_relative", [rep(RUN_TOOL_PY, SAVE_DIR_ENV_ARG, '**{storage_select.SAVE_DIR_ENV: "saves"})')], RUN, {1}, "reason=app_exit_code"),
    # 巡回の口でも、置き場の環境変数を読む（相対パスなら、起動時に例外）。
    ("tour_save_directory_is_relative", [rep(TOUR_TOOL_PY, TOUR_ENV, TOUR_ENV.replace("CP_TOUR_DIR=WORK", 'CP_TOUR_DIR=WORK, CP_SAVE_DIR="saves"'))], TOUR, {2}, "reason=app_exit_code"),
    # --- 保存：web-smoke の筋書き probe（保存先は localStorage） ---
    # localStorage の保存先が、読んだ値の最後の1バイトを落とす。書いた値は正しいので、道具が自分で読んだ値は合う。アプリの往復で落ちる。
    ("web_storage_read_drops_the_last_byte", [rep(WEB_STORAGE_PY, WEB_READ, WEB_READ.replace("validate=True)", "validate=True)[:-1]"))], WEB_PROBE, {1}, "failed=probe.storage_ok"),
    # 保存の往復を、名前空間 main で回す。アプリの申告は合っているので、道具が自分で読んだ localStorage の値で落とす。
    ("web_round_trip_in_the_main_namespace", [ROUND_TRIP_IN_MAIN], WEB_PROBE, {1}, "failed=probe.storage_value,probe.storage_main"),
    # --- 保存：web-smoke の筋書き shipped（ふつうの起動の後の localStorage に、このアプリの鍵が1つも無い） ---
    # 検証の口でなくても、保存の往復を回す。往復の鍵（clippingpoint/selfcheck.settings）が残る。run も、ほかの筋書きも通る。
    ("web_shipped_round_trip_runs_on_a_plain_start", [ROUND_TRIP_ON_EVERY_START], WEB_SHIPPED, {1}, "problems=1 failed=shipped.storage_empty"),
    # 試し書きが、試しの鍵（clippingpoint/storage-probe）を消さない。保存先は使えると判定されるので、ほかの筋書きは通る。
    ("web_shipped_probe_key_is_not_removed", [PROBE_KEY_NOT_REMOVED], WEB_SHIPPED, {1}, "problems=1 failed=shipped.storage_empty"),
    # ブラウザの実行役が、localStorage を読まない。鍵が0件で通す確かめなので、読めていないことを、鍵が無いことと取り違えて通さない。
    ("web_shipped_local_storage_is_not_read", [rep(WEBRUN_JS, "  if (opt.localStorage) result.localStorage", "  if (false) result.localStorage")], WEB_SHIPPED, {1}, "problems=1 failed=shipped.storage_empty"),
    # --- 保存：web-smoke の筋書き storage_blocked（localStorage に触れると例外） ---
    # 試し書きをせずに、localStorage を使う。保存先が切り替わらない。
    ("web_blocked_storage_is_used_without_a_probe", [NO_PROBE], WEB_BLOCKED, {1}, "failed=storage_blocked.storage_backend,storage_blocked.storage_ok,storage_blocked.storage_notice"),
    # 保存先を切り替えても、知らせを作らない。
    ("web_blocked_fallback_makes_no_notice", [rep(SELECT_PY, FALLBACK, FALLBACK.replace("NOTICE_MEMORY_FALLBACK", '""'))], WEB_BLOCKED, {1}, "failed=storage_blocked.storage_notice"),
    # 知らせを、表示用の値へ渡さない。結果の知らせは、表示用の値から取るので、空になる。
    ("web_blocked_notice_is_not_passed_to_the_view", [NO_NOTICE_IN_VIEW], WEB_BLOCKED, {1}, "failed=storage_blocked.storage_notice"),
    # 試し書きが、localStorage に触れたときの例外を、外へ出す。起動時に、Pythonの例外になる。
    ("web_blocked_probe_lets_the_error_out", [rep(WEB_STORAGE_PY, PROBE_TOUCH, PROBE_TOUCH.replace("return PROBE_UNAVAILABLE, describe(exc)", "raise"))], WEB_BLOCKED, {1}, "failed=storage_blocked.error_overlay"),
    # 差し込むスクリプトが無い。保存先を止めずに開いて、別の理由で落とさない。回り切れない（2）にする。
    ("web_block_storage_script_is_missing", [rm("tools/web/block_storage.js")], WEB_BLOCKED, {2}, "reason=no_block_storage"),
    # 差し込むスクリプトが、保存先を止めない（何もしない）。保存先が localStorage のままなので、落ちる（筋書きが、空振りで通らない）。
    ("web_block_storage_script_blocks_nothing", [rm("tools/web/block_storage.js"), add("tools/web/block_storage.js", "// does nothing\n")], WEB_BLOCKED, {1}, "failed=storage_blocked.storage_backend,storage_blocked.storage_notice"),
    # --- 定義データ：check --only data（出荷するデータを、1か所ずつ壊す。問題は1件。調べた組は2つのまま） ---
    # 知らない鍵（鍵の名の打ち間違い）。試験用データ（extreme）は、同じ id の項目を差し替えるので、重ねた組では、この問題は出ない。
    ("check_data_unknown_key", [DATA_UNKNOWN_KEY], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_missing_key", [rep(CARS_JSON, CAR_NAME, "")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_value_out_of_range", [rep(CARS_JSON, CAR_VERSION, CAR_VERSION_ZERO)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_name_not_ascii", [rep(CARS_JSON, CAR_NAME_VALUE, '"name": "カザネ"')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_name_of_15_characters", [rep(CARS_JSON, CAR_NAME_VALUE, '"name": "KAZANE RS TESTS"')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_duplicate_id", second_car_with_the_same_id(), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_bool_where_an_integer_belongs", [rep(CARS_JSON, CAR_VERSION, CAR_VERSION_TRUE)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # JSONの文を読む所で見つかる問題。標準の読み方は、重複した鍵と NaN を、黙って通す。
    ("check_data_file_is_not_json", [first_char(CARS_JSON)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_duplicate_key", [rep(CARS_JSON, CAR_NAME, CAR_NAME + CAR_NAME)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # NaN は、規則の部品が見ない所（項目の中の、注の鍵の値）に置く。データの版の値に置くと、JSONの文を読む所の検査が無くても、
    # 整数の型の検査が、同じ語（problems=1）で落とす。注の鍵なら、その検査が無くなると、問題0件で通ってしまい、この件が拾う。
    ("check_data_nan", [DATA_NAN_IN_A_NOTE], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # ファイルの頭の形の誤り（表の鍵の名が違う）。知らない鍵と、表の鍵が無い、の2件。
    ("check_data_file_head_has_another_table_key", [rep(CARS_JSON, '  "cars": [', '  "car": [')], CHECK_DATA, {1}, "check: FAILED data=2 problems=2 failed=data"),
    # 1ファイル1項目のファイルが、項目そのものでない（並びで包んである）。
    ("check_data_entry_file_is_a_list", [rep(LOOP_JSON, '{\n  "_notes"', '[{\n  "_notes"'), app(LOOP_JSON, "]\n")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_cars_file_deleted", [DATA_CARS_DELETED], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # コースのファイルの名と、中の id が違う。
    ("check_data_file_name_differs_from_the_id", loop_file_under_another_name(), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # data/ に、表の定義に無いファイルを置く。黙って無視しない。
    ("check_data_file_that_no_table_reads", [add("clipping_point/data/sounds.json", '{"sounds": []}\n')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # --- 定義データ：check --only data（試験用データを壊す。出荷するデータの組は通り、重ねた組だけが落ちる） ---
    ("check_data_test_pack_broken", [PACK_NAME_TOO_LONG], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 試験用データの置き場に、2つの形に当たらない名のファイルを置く。「重ねたつもりで、重なっていない」まま通さない。
    ("check_data_test_pack_has_a_file_that_no_table_reads", [add(f"{PACK_DIR}/notes.txt", "notes\n")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_test_pack_has_a_table_file_in_the_other_shape", [add(f"{PACK_DIR}/tracks.json", '{"tracks": []}\n')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 試験用データの置き場が、空（ファイルが1つも無い）。重ねられないので、組に数えない（調べた組は1つ）。問題は1件。
    ("check_data_test_pack_directory_is_empty", [rm(PACK_CARS_JSON), rm(PACK_LOOP_JSON)], CHECK_DATA, {1}, "check: FAILED data=1 problems=1 failed=data"),
    # 節を絞らない check でも、落ちる（data の節が、全体の check に入っている）。定義データが読めないので、versions の節は、何も照らせない（終了コードは2）。
    ("check_all_sections_data_unknown_key", [DATA_UNKNOWN_KEY], CHECK, {2}, "data=2 versions=0 problems=2 failed=data empty=versions"),
    # --- データの版の見張り：check --only versions、fingerprint --update ---
    ("control_check_versions", [], CHECK_VERSIONS, {0}, f"check: OK versions={VERSION_COUNT} problems=0"),
    # 走りに効く値を変えて、版を上げ忘れる（車とコースで、1つずつ）。版を上げただけで、写しを取り直さない。
    ("check_versions_car_value_changed", [HEAVIER_CAR], CHECK_VERSIONS, {1}, f"check: FAILED versions={VERSION_COUNT} problems=1 failed=versions"),
    ("check_versions_track_value_changed", [GRIPPIER_TRACK], CHECK_VERSIONS, {1}, f"check: FAILED versions={VERSION_COUNT} problems=1 failed=versions"),
    ("check_versions_version_raised_without_the_snapshot", [HEAVIER_CAR, VERSION_RAISED], CHECK_VERSIONS, {1}, f"check: FAILED versions={VERSION_COUNT} problems=1 failed=versions"),
    ("check_versions_snapshot_deleted", [rm(VERSIONS_JSON)], CHECK_VERSIONS, {2}, "check: INCOMPLETE versions=0 problems=1 empty=versions"),
    # 写しの取り直しは、版の上げ忘れを通さない。版を上げてあれば、書く。
    ("fingerprint_update_refuses_a_forgotten_data_version", [HEAVIER_CAR], tool("fingerprint", "--update"), {1}, "updated=0 reason=version_not_raised versions=1"),
    ("control_fingerprint_update_after_the_version_is_raised", [HEAVIER_CAR, VERSION_RAISED], tool("fingerprint", "--update"), {0}, f"updated={SNAPSHOT_COUNT} changed="),
    # 見張りが、値の変化を見ない（車とコースで、1つずつ。要約から、走りに効く鍵を除く）。版が違っても通す。取り直しが、上げ忘れを通す。
    ("test_versions_digest_misses_a_car_key", [rep(VERSIONS_PY, '"pace", "shape"', '"pace", "shape", "body"')], tool("test", "-k", "check_tool_versions and only_the_named_keys"), {1}, "passed=1 failed=1 "),
    ("test_versions_digest_misses_a_track_key", [rep(VERSIONS_PY, '"mesh", "scenery"', '"mesh", "scenery", "line"')], tool("test", "-k", "check_tool_versions and only_the_named_keys"), {1}, "passed=1 failed=1 "),
    ("test_versions_raised_version_alone_passes", [rep(VERSIONS_PY, VERSIONS_STALE, '            elif old["digest"] == "never":\n')], tool("test", "-k", "check_tool_versions and stale_snapshot"), {1}, "passed=0 failed=2 "),
    ("test_versions_update_lets_a_forgotten_version_through", [rep(FINGERPRINT_PY, UPDATE_REFUSES, "    if False:\n")], tool("test", "-k", "fingerprint and data_version_did_not"), {1}, "passed=0 failed=2 "),
    # 保存する項目が変わったのに、形式バージョンが同じ鍵を、取り直しが、名を挙げて知らせる（実物。音量の範囲）。知らせない。
    ("control_fingerprint_update_names_a_key_with_the_same_format_version", [rep(PROFILE_PY, VOLUME_RANGE, VOLUME_RANGE.replace("10", "12"))], tool("fingerprint", "--update"), {0}, "same_format_version=settings"),
    ("test_fingerprint_update_is_silent_about_the_format_version", [rep(FINGERPRINT_PY, UPDATE_NAMES_KEYS, "    kept = []\n")], tool("test", "-k", "fingerprint and without_a_new_format_version"), {1}, "passed=0 failed=1 "),
    # --- 定義データ：起動時の読み込み検査（run、tour、export） ---
    # 出荷するデータに問題があると、アプリは、起動時に例外で止まる。巡回の口でも、定義データを読む。
    ("run_data_unknown_key", [DATA_UNKNOWN_KEY], RUN, {1}, "reason=app_exit_code"),
    ("run_realtime_data_unknown_key", [DATA_UNKNOWN_KEY], RUN_RT, {1}, "reason=app_exit_code"),
    ("tour_data_unknown_key", [DATA_UNKNOWN_KEY], TOUR, {2}, "reason=app_exit_code"),
    ("run_data_cars_file_deleted", [DATA_CARS_DELETED], RUN, {1}, "reason=app_exit_code"),
    # ソースから消すと、出荷物にも入らない（一覧は、両方に無くて同じ）。表の定義が求めるファイルが無い、で落とす。
    ("export_data_cars_file_deleted", [DATA_CARS_DELETED], EXPORT, {1}, "failed=missing"),
    # ソースの木にある定義データが、出荷物に入らない。pyxel package は、名が「.」で始まるファイルとディレクトリを入れない（実測）。
    # デスクトップ版は読めて、ブラウザ版には無い、という食い違いを、出荷物の一覧とソースの木の一覧を比べて拾う。
    ("export_data_file_left_out_by_the_packager", [add("clipping_point/data/tracks/.hidden_loop.json", '{"id": ".hidden_loop"}\n')], EXPORT, {1}, "failed=data_files"),
    # 試験用データが、出荷物に入る。
    ("export_test_pack_mixed_in", [add("clipping_point/testpacks/extreme/cars.json", '{"cars": []}\n')], EXPORT, {1}, "failed=forbidden"),
    # 起動時に、定義データを読まない（空の定義で起動する）。世界が、車の id を引けずに、起動時の例外で止まる。
    ("run_data_is_not_loaded_at_start", [rep(APP_PY, LOAD_DATA, NO_DATA_AT_START)], RUN, {1}, "reason=app_exit_code"),
    # アプリが読み込んだ定義に、ファイルに無い車が1台ある。起動して、最後まで回る。落ちるのは、表ごとの件数が、道具が、定義データの
    # ファイルを自分で読んで数えた件数と違う、という確かめだけ。
    ("run_data_tables_differ_from_the_files", [rep(APP_PY, LOAD_DATA, LOAD_DATA + ENTRY_NOT_ON_DISK)], RUN, {1}, f"checks={CHECKS_RUN} problems=1 failed=data_tables not_yet="),
    # --- 試験用データを重ねて回す：run --pack extreme ---
    # 試験用データが壊れている。重ねない run は通り（上の check の件と対）、重ねた run は、起動時の例外で落ちる。
    ("control_run_passes_with_a_broken_test_pack", [PACK_NAME_TOO_LONG], RUN, {0}, "run: OK driver=flip input=script"),
    ("run_pack_test_pack_broken", [PACK_NAME_TOO_LONG], RUN_PACK, {1}, "reason=app_exit_code"),
    # デスクトップ版が、重ねる口（CP_DATA_PACK）を読まない。重ねていない結果が返る。
    ("run_pack_variable_is_not_read", [rep(DATA_FILES_PY, READ_PACK_ENV, '        name = ""\n')], RUN_PACK, {1}, f"pack=none namespace=main save=file checks={CHECKS_PACK} problems=3 failed=data_tables,data_pack,data_namespace fingerprint=skipped"),
    # 重ねたのに、アプリが、設定を読む保存の口へ、名前空間を渡さない。結果の名前空間が main になる。この回は、設定を書かないので、
    # 保存のファイルでは分からない（save_main は通る）。落ちるのは、結果の名前空間の確かめだけ。値を替えて決定する回では、ファイルでも分かる（下の件）。
    ("run_pack_namespace_is_not_passed_to_the_settings_store", [NAMESPACE_NOT_PASSED], RUN_PACK, {1}, f"pack=extreme namespace=main save=file checks={CHECKS_PACK} problems=1 failed=data_namespace fingerprint=skipped"),
    # 上の件の対。同じ壊し方でも、重ねない run は通る（重ねて回す手順が要る理由）。守りのテスト（app.py のソースを読む）は落ちる。
    ("control_run_passes_when_the_namespace_is_not_passed", [NAMESPACE_NOT_PASSED], RUN, {0}, f"pack=none namespace=main save=file checks={CHECKS_RUN} problems=0 not_yet="),
    ("test_app_does_not_pass_the_namespace_to_the_settings_store", [NAMESPACE_NOT_PASSED], tool("test", "-k", "data_files and namespace"), {1}, "reason=failed"),
    # 試験用データの置き場が無い、置き場にファイルが1つも無い、無い名。回り切れない（2）。重ねずに回して、合格にしない。
    ("run_pack_directory_deleted", [rm_tree(PACK_DIR)], RUN_PACK, {2}, "reason=no_such_pack"),
    ("run_pack_directory_is_empty", [rm(PACK_CARS_JSON), rm(PACK_LOOP_JSON)], RUN_PACK, {2}, "reason=no_such_pack"),
    ("run_pack_unknown_name", [], tool("run", "--pack", "nosuch"), {2}, "reason=no_such_pack"),
    # アプリが、何も回さずに終了コード0で終わる。前回の、重ねて回した合格の形の結果が残っていても、読まない。
    (
        "run_pack_stale_result_is_not_reused",
        [add("out/run/result.json", STALE_PACK_RESULT), *STALE_SAVES, rep(APP_PY, IN_UPDATE, QUIT_EARLY)],
        RUN_PACK, {2}, "reason=no_result_file",
    ),
    # --- 定義データ：test（読み込み検査と、道具の判定の関数。狙ったテストに絞る） ---
    # 読み込み検査が、知らない鍵を見ない。
    ("test_data_check_ignores_unknown_keys", [rep(DATADEFS_PY, UNKNOWN_KEY_FOUND, "        pass\n")], tool("test", "-k", "datadefs and broken_shipped"), {1}, "reason=failed"),
    # 読み込み検査が、最初の1件で止まる。
    ("test_data_check_stops_at_the_first_problem", [rep(DATADEFS_PY, RAISE_ALL, "        raise DataError(problems[:1])\n")], tool("test", "-k", "datadefs and three_planted"), {1}, "reason=failed"),
    # 読み込み検査が、警告（どこからも参照されていない定義）を数えない。
    ("test_data_check_counts_no_warnings", [rep(DATADEFS_PY, RETURN_DATA, "    return GameData(entries, (), pack_name)\n")], tool("test", "-k", "datadefs and unreferenced"), {1}, "reason=failed"),
    # 道具 check の data の節が、出荷するデータの警告を、問題に数えない。実物には参照が無い（警告は、どう壊しても0件）ので、
    # 節の関数のテスト（作り物の表の定義）で拾う。
    ("test_check_data_section_does_not_count_warnings", [rep(CHECK_TOOL_PY, SHIPPED_WARNINGS, "        pass\n")], tool("test", "-k", "check_tool and warning"), {1}, "reason=failed"),
    # 道具 check の data の節が、試験用データを重ねた組の警告を、問題に数えない。同じ試験用データで、check は通り、run --pack は
    # 警告0件を求めて落ちる、という食い違いになる。これも、節の関数のテスト（作り物の表の定義）で拾う。
    ("test_check_data_section_does_not_count_pack_warnings", [rep(CHECK_TOOL_PY, PACK_WARNINGS, "            pass\n")], tool("test", "-k", "check_tool and warning and pack"), {1}, "reason=failed"),
    # 道具が、外から入った CP_DATA_PACK を、子プロセスへ渡す。守りのテストで拾う。
    ("test_tools_pass_an_outside_data_pack_to_the_app", [rep(COMMON_PY, APP_ENV_LIST, APP_ENV_LIST.replace(', "CP_DATA")', ")"))], tool("test", "-k", "outside_data_pack"), {1}, "reason=failed"),
    # --- 定義データ：web-smoke（ブラウザ版） ---
    # ブラウザ版が、定義データを読めない（出荷物に、車の表のファイルが無い）。起動時の例外を、エラー表示として拾う。
    # 道具 export が、出荷物の中の定義データのファイルを調べる所を外して重ねる（外さないと、export が1になり、web-smoke は、
    # ページを開かずに2を返す）。デスクトップ版と照らさない筋書きで見る（shipped は、デスクトップ版のタイトルを描けずに、ページを開く前に2を返す）。
    ("web_data_file_is_not_in_the_shipped_html", [DATA_CARS_DELETED, rep(EXPORT_TOOL_PY, EXPORT_DATA_CHECK, "")], WEB_BLOCKED, {1}, "failed=storage_blocked.error_overlay"),
    # 上の件の対。道具 export の検査を外さなければ、ページを開く前に、回り切れない（2）で止まる。
    ("web_data_file_deleted_stops_at_the_export", [DATA_CARS_DELETED], WEB_SHIPPED, {2}, "reason=export_failed"),
    # ブラウザ版でだけ、アプリが読み込んだ定義に、ファイルに無い車が1台ある。デスクトップ版の道具（run）は通る。
    # （空の定義で起動する形にしない。世界が、車の id を引けずに、起動時の例外になり、件数の確かめまで届かない。）
    (
        "web_probe_data_tables_differ_only_in_browser",
        [rep(APP_PY, LOAD_DATA, LOAD_DATA + "    if js is not None:\n    " + ENTRY_NOT_ON_DISK)],
        WEB_PROBE, {1}, "failed=probe.data_tables",
    ),
    # ブラウザ版でだけ、定義データの読み込みが、線（budgets の web_data_ms_max）を超えて遅い（読み込みの直後に、線の1.5倍の空回し）。
    (
        "web_data_load_over_the_time_line", [rep(APP_PY, LOAD_DATA, LOAD_DATA + busy_on_web(load_budgets()["web_data_ms_max"] * 3 // 2, "    "))],
        WEB_PROBE, {1}, "load.data_ms",  # 毎秒の回数の線も、環境の抜けで、一緒に外れることがある
    ),
    # --- 車両モデル：test（狙ったテストに絞る） ---
    # 止める力の頭打ち（タイヤの制動力と横力）を外す。極低速で、ヨーレートが毎tick反転して、静止しない。
    (
        "test_vehicle_stop_clamp_removed", [rep(VEHICLE_PY, TIRE_BRAKE_CLAMP, ""), rep(VEHICLE_PY, TIRE_SIDE_CLAMP, "")],
        tool("test", "-k", "vehicle and coasting_with_full_lock"), {1}, "reason=failed",
    ),
    # 1 tickの中を、1回だけで積分する。数字で固定した参照値が、変わる。
    ("test_vehicle_one_substep", [rep(VEHICLE_PY, "SUBSTEPS = 2\n", "SUBSTEPS = 1\n")], tool("test", "-k", "vehicle and mixed_inputs"), {1}, "reason=failed"),
    # エンジンブレーキを、試作の形（負の駆動力）に戻す。前進のギアのまま後ろ向きに動くと、増速する。
    (
        "test_vehicle_engine_brake_as_negative_drive", [rep(VEHICLE_PY, ENGINE_BRAKE_BRANCH, "            if True:\n")],
        tool("test", "-k", "vehicle and rolling_backwards"), {1}, "reason=failed",
    ),
    # 惰行の上乗せを、足さない（離しても、前と同じ弱さ）。ブレーキを踏んでも消えない（制動しながら舵を切ると、後ろが流れる）。アクセルを踏んでも消えない。
    ("test_vehicle_coasting_extra_is_lost", [rep(VEHICLE_PY, COAST_EXTRA, "                pass\n")], tool("test", "-k", "vehicle and letting_go_of_both"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_coasting_extra_stays_under_the_brake", [rep(VEHICLE_PY, COAST_SHARE, "    return max(0.0, off_throttle)\n")], tool("test", "-k", "vehicle and the_coasting_extra_fades"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_coasting_extra_stays_under_the_throttle", [rep(VEHICLE_PY, COAST_SHARE, "    return max(0.0, off_brake)\n")], tool("test", "-k", "vehicle and the_coasting_extra_fades"), {1}, "passed=0 failed=4 "),
    # 上乗せを、アシストが絞った後の量で決める（踏んでいるのに、絞った間だけ、後輪が引かれる）。曲がり込みで消さない（アラシのキー操作で、T1の脱輪が増える）。
    # 操作補正が決めた割合を、世界が、車へ渡さない。
    ("test_controls_coasting_extra_comes_back_when_the_assist_cuts", [rep(CONTROLS_PY, COAST_PEDALS, "coast_share(spec, throttle, brake)")], tool("test", "-k", "controls and follows_the_pedals_of"), {1}, "passed=0 failed=1 "),
    ("test_controls_coasting_extra_stays_in_the_corner", [rep(CONTROLS_PY, COAST_SCALED, "        pass\n")], tool("test", "-k", "controls and drops_the_coasting_extra"), {1}, "passed=0 failed=1 "),
    ("test_sim_does_not_pass_the_coasting_extra", [rep(SIM_PY, COAST_PASSED, "")], tool("test", "-k", "sim_surface_grip_follows"), {1}, "passed=0 failed=1 "),
    # 世界が、いつも1を渡す（ブレーキ中も強いまま）。車が、渡された割合を捨てて、ペダルから決め直す（曲がり込みで消えない）。範囲の外の割合を、そのまま使う。
    ("test_sim_passes_the_full_coasting_extra", [rep(SIM_PY, COAST_PASSED, "            coast=1.0,\n")], tool("test", "-k", "sim_gives_the_whole_command"), {1}, "passed=0 failed=1 "),
    ("test_vehicle_ignores_the_given_coast_share", [rep(VEHICLE_PY, COAST_GIVEN, "share = coast_share(spec, throttle, brake)\n")], tool("test", "-k", "vehicle and the_given_coast_share"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_takes_any_coast_share", [rep(VEHICLE_PY, COAST_RANGE, "if False:")], tool("test", "-k", "vehicle_ground_and_scales_outside"), {1}, "failed=3 "),
    # 上乗せの上限を外す（低いギアで曲がりながら離すと、スピンする）。
    ("test_vehicle_handling_coasting_extra_has_no_limit", [rep(VEHICLE_PY, COAST_EXTRA, COAST_EXTRA.replace("(extra if extra < most else most)", "extra"))], tool("test", "-k", "handling_b3"), {1}, "reason=failed"),
    # 車両モデルが、舵の速さを制限する（試作の形）。舵の速さを決めるのは、操作補正の1か所だけ。
    ("test_vehicle_rate_limits_the_steer", [rep(VEHICLE_PY, STEER_CLAMP, STEER_RATE_LIMITED)], tool("test", "-k", "vehicle and never_rate_limited"), {1}, "reason=failed"),
    # デフの左右の移しの向きを、逆にする（遅い輪から、速い輪へ渡す。旋回を強める）。
    ("test_vehicle_differential_moves_the_wrong_way", [rep(VEHICLE_PY, WHEEL_SPEED_GAP, WHEEL_SPEED_GAP.replace("r * half", "-r * half"))], tool("test", "-k", "vehicle and slows_the_outer_driven"), {1}, "reason=failed"),
    # エンジンブレーキの間の、デフの左右の移しを消す（段0の形。限界の近くでアクセルを離すと、後ろが出る）。軸ごとに、1つずつ。
    ("test_vehicle_front_differential_is_off_while_coasting", [rep(VEHICLE_PY, COASTING_DIFF_FRONT, "            elif False:\n")], tool("test", "-k", "vehicle and slows_the_outer_driven"), {1}, "reason=failed"),
    ("test_vehicle_rear_differential_is_off_while_coasting", [rep(VEHICLE_PY, COASTING_DIFF_REAR, "            elif False:\n")], tool("test", "-k", "vehicle and slows_the_outer_driven"), {1}, "reason=failed"),
    # 同じ崩れを、挙動の場面（半径60 m・1.06 G から、アクセルを離す）でも拾うこと。
    ("test_vehicle_handling_without_the_rear_differential", [rep(VEHICLE_PY, COASTING_DIFF_REAR, "            elif False:\n")], tool("test", "-k", "handling_b1"), {1}, "reason=failed"),
    # カザネの後輪のグリップの倍率を、試作の値へ戻す。挙動の場面が、車の値の後戻りを拾うこと。
    ("test_vehicle_handling_kazane_rear_grip_of_the_prototype", [rep(CARS_JSON, '"grip_rear": 1.065,', '"grip_rear": 1.0,')], tool("test", "-k", "handling_c_kazane"), {1}, "reason=failed"),
    # グラベルの抵抗を、重くする（後輪駆動の車の、空転しているときの駆動は、重さの約0.21倍。壁へ向いて止まると、抜け出せない）。
    ("test_vehicle_handling_gravel_too_heavy_to_leave", [rep(AKANE_JSON, '"gravel": {"mu": 0.45, "roll_extra": 0.1,', '"gravel": {"mu": 0.45, "roll_extra": 0.24,')], tool("test", "-k", "handling and faces_the_wall"), {1}, "reason=failed"),
    # 転がり抵抗と制動が、別々に、車体を止める力まで出る（合わせて行き過ぎ、制動の終わりに、後ろへ動く）。
    ("test_vehicle_rolls_back_at_the_end_of_braking", [rep(VEHICLE_PY, RESIST_LEFT_OVER, "")], tool("test", "-k", "vehicle and without_rolling_back"), {1}, "reason=failed"),
    # 路面の抵抗が、いまの速さを止める分を超えて出る（行き過ぎて、グラベルの上で、震えたまま止まらない）。抵抗が、前後にしか掛からない（横を向いて滑る車の、横の
    # 慣性が残る）。向きの変わりを止めない。深くロックした輪の力が、輪の向きのまま（制動しながら滑ると、横の慣性が残る）。グラベルの抵抗が、速さで強まらない。
    ("test_vehicle_ground_drag_never_lets_the_car_rest", [rep(VEHICLE_PY, DRAG_CAP, "                    slow = grip\n")], tool("test", "-k", "vehicle and against_the_motion"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_ground_drag_leaves_the_side_speed", [rep(VEHICLE_PY, DRAG_SIDE, "")], tool("test", "-k", "vehicle and against_the_motion"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_ground_drag_leaves_the_spin", [rep(VEHICLE_PY, DRAG_SPIN, "")], tool("test", "-k", "vehicle and against_the_motion"), {1}, "passed=0 failed=4 "),
    ("test_vehicle_locked_wheels_pull_along_the_wheel", [rep(VEHICLE_PY, LOCKED_WHEEL, "        if False:\n")], tool("test", "-k", "vehicle and locked_deep"), {1}, "passed=0 failed=4 "),
    # 空転している輪を、ロックとみる（全開のままブレーキに触れると、駆動の力が、制動に裏返る。グラベルで、進めなくなる）。
    ("test_vehicle_spinning_wheel_counts_as_locked", [rep(VEHICLE_PY, " and fxc * vlong < 0.0:\n", ":\n")], tool("test", "-k", "vehicle and spinning_wheels_keep"), {1}, "passed=0 failed=4 "),
    ("test_sim_ground_drag_does_not_grow_with_speed", [rep(SIM_PY, GROUND_DRAG, "        self.roll_extra = slow\n")], tool("test", "-k", "sim_the_drag_of_the_ground"), {1}, "passed=0 failed=1 "),
    ("test_control_scenes_sand_trap_leaves_the_side_speed", [rep(VEHICLE_PY, DRAG_SIDE, "")], tool("test", "-k", "control_scenes and sand_trap"), {1}, "passed=0 failed=4 "),
    # 傾きの、重力の分の符号を、逆にする（坂を登るほうへ引かれる。左右も）。
    ("test_vehicle_slope_pulls_uphill", [rep(VEHICLE_PY, SLOPE_LONG_PULL, SLOPE_LONG_PULL.replace("= G", "= -G"))], tool("test", "-k", "vehicle and slopes_pull"), {1}, "reason=failed"),
    ("test_vehicle_bank_pulls_uphill", [rep(VEHICLE_PY, SLOPE_LAT_PULL, SLOPE_LAT_PULL.replace("= G", "= -G"))], tool("test", "-k", "vehicle and slopes_pull"), {1}, "reason=failed"),
    # 傾きのある所に止まっている間、位置と向きを戻さない（速度だけが0に戻り、毎tick、わずかに滑り続ける）。
    ("test_vehicle_creeps_down_a_slope_at_rest", [rep(VEHICLE_PY, REST_KEEPS_THE_PLACE, "            if False:")], tool("test", "-k", "vehicle and stays_exactly_where_it_is"), {1}, "reason=failed"),
    # 過給の遅れを無くす（踏んだtickに、いっぱいまでかかる）。
    ("test_vehicle_boost_has_no_lag", [rep(VEHICLE_PY, BOOST_LAG, "        boost = target\n")], tool("test", "-k", "vehicle and boost_follows"), {1}, "reason=failed"),
    # 車の値の矛盾の検査が、最高段を見ない。
    ("test_vehicle_top_gear_is_not_checked", [rep(VEHICLE_PY, TOP_GEAR_CHECK, "        if False:\n")], tool("test", "-k", "vehicle and misses_the_drag_limited"), {1}, "reason=failed"),
    # --- コース：test ---
    # 壁の押し戻しを外す（当たっていても、そのまま返す）。
    (
        "test_track_wall_does_not_push_out", [rep(TRACK_PY, WALL_NO_CONTACT, WALL_NO_CONTACT.replace("if side == 0:", "if True:"))],
        tool("test", "-k", "track and wall_takes_speed_away"), {1}, "reason=failed",
    ),
    # 照会が、前回の区間を使わずに、いつも区間0から探す。答えは同じで、毎回、全部を探して取り直す（遅くなるだけの退行）。
    (
        "test_track_query_ignores_the_previous_segment", [rep(TRACK_PY, QUERY_FROM_HINT, QUERY_FROM_HINT.replace("hint % n", "0"))],
        tool("test", "-k", "track and never_requeries"), {1}, "reason=failed",
    ),
    # 照会が、前回の区間の近くで探し当てられなかったときに、取り直さない（区間の端に寄せた、違う答えになる）。
    (
        "test_track_query_does_not_requery", [rep(TRACK_PY, QUERY_REQUERY, QUERY_REQUERY.replace("if not found:", "if not found and hint is None:"))],
        tool("test", "-k", "track and far_segment"), {1}, "reason=failed",
    ),
    # 道の上かを見る口が、点を飛ばし過ぎる（届く上限を引かずに、点までの距離の分だけ、先へ進む）。
    ("test_track_road_at_skips_too_far", [rep(TRACK_PY, ROAD_BEYOND, "            beyond = hypot(dx, dz)\n")], tool("test", "-k", "track and road_at_skips"), {1}, "passed=0 failed=2 "),
    # 路面の種類の値を、辞書で持つ（中身を書き換えられる。表は、覚えて、世界どうしで同じものを持つ）。
    (
        "test_track_surface_friction_kept_in_a_dict",
        [
            rep(TRACK_PY, TRACK_SURFACES_TUPLE, TRACK_SURFACES_TUPLE.replace("tuple(Surface(", "{name: Surface(").replace(" for name in SURFACES)", " for name in SURFACES}")),
            rep(TRACK_PY, "        return self._surfaces[SURFACE_INDEX[name]]\n", "        return self._surfaces[name]\n"),
        ],
        tool("test", "-k", "track and cannot_be_changed"), {1}, "reason=failed",
    ),
    # 車の向きから見た傾きに、バンクの変化を入れない（バンクが変わる所の路肩で、大きく外れる）。
    ("test_track_slopes_leave_the_bank_rate_out", [rep(TRACK_PY, SLOPE_ALONG, "        along = query.grade / ")], tool("test", "-k", "track and slopes_seen"), {1}, "reason=failed"),
    # 照会の高さの、バンクの向きを逆にする（左の縁が、低くなる）。
    ("test_track_height_bank_sign_flipped", [rep(TRACK_PY, QUERY_HEIGHT, QUERY_HEIGHT.replace("+ lateral *", "- lateral *"))], tool("test", "-k", "track and left_edge_is_higher"), {1}, "reason=failed"),
    # 縁石の帯を、芝にする。
    ("test_track_kerb_is_read_as_grass", [rep(TRACK_PY, KERB_BAND, KERB_BAND.replace("SURFACE_KERB", "SURFACE_GRASS"))], tool("test", "-k", "track and run_from_the_asphalt"), {1}, "reason=failed"),
    # 路肩の幅を、前後1点だけでならす（試作の表と違う壁の位置になる）。
    ("test_track_run_off_taper_is_shorter", [rep(TRACK_PY, SIDE_TAPER, "SIDE_TAPER = 1  #")], tool("test", "-k", "track and edges_are_the_ones_of_the_prototype"), {1}, "reason=failed"),
    # 壁の寄り方の上限を、掛けない（T1の外側の終わりで、壁に触れた車が、減速しないまま、横へ運ばれる）。形の検査も外す（外さないと、読み込みで
    # 止まる。その側は check_data_track_wall_slope_is_not_limited）。形の検査が、壁の寄り方を見ない。縁石の端より内に立つ壁を見ない。
    ("test_track_wall_slope_is_not_limited", [WALL_NOT_LIMITED, rep(TRACK_PY, WALL_SLOPE_CHECK, "        if False:\n")], tool("test", "-k", "track and coasting_car_sideways"), {1}, "passed=0 failed=4 "),
    ("test_track_wall_slope_is_not_checked", [rep(TRACK_PY, WALL_SLOPE_CHECK, "        if False:\n")], tool("test", "-k", "track and moves_too_fast"), {1}, "reason=failed"),
    ("test_track_wall_on_the_kerb_is_not_checked", [rep(TRACK_PY, WALL_INSIDE_CHECK, "        if False:\n")], tool("test", "-k", "track and moves_too_fast"), {1}, "reason=failed"),
    # 形の検査が、理想ラインの古さ（平面の形の要約値の違い）を見ない。自己交差を見ない。表の点を1つも含まない区間を見ない。
    # 理想ラインの点の間隔を見ない。
    ("test_track_stale_ideal_line_is_not_checked", [rep(TRACK_PY, STALE_CHECK, "    if False:\n")], tool("test", "-k", "track and stale_or_off_the_asphalt"), {1}, "reason=failed"),
    ("test_track_crossing_is_not_checked", [rep(TRACK_PY, CROSSING_CALL, '    crossing = ""\n')], tool("test", "-k", "track and crosses_itself"), {1}, "reason=failed"),
    ("test_track_side_run_without_a_point_is_not_checked", [rep(TRACK_PY, EMPTY_RUN, "            if False:\n")], tool("test", "-k", "track and side_runs_and_corners"), {1}, "reason=failed"),
    ("test_track_ideal_line_spacing_is_not_checked", [rep(TRACK_PY, IDEAL_STEP_CHECK, "    if False:\n")], tool("test", "-k", "track and stale_or_off_the_asphalt"), {1}, "reason=failed"),
    # 車両モデルの出す量：ヨーレートの差の符号を、逆にする（目標 − 実際）。世界の要約にも、状態の比べにも入らない量なので、値を固定したテストだけが拾う。
    (
        "test_vehicle_yaw_error_sign_flipped", [rep(VEHICLE_PY, "        self.yaw_err = r - yaw_ref\n", "        self.yaw_err = yaw_ref - r\n")],
        tool("test", "-k", "vehicle and output_quantities"), {1}, "reason=failed",
    ),
    # --- 周回判定とラップ、目標速度：test ---
    # 置き直し（1 tickに40 mを超える変化）を見ない。飛んだ周を、数えてしまうか、門が後ろに残る。
    ("test_race_jump_is_not_seen", [rep(RACE_PY, LAP_JUMP, "        if False:\n")], tool("test", "-k", "test_race and a_jump"), {1}, "reason=failed"),
    # ライン待ちの次の門を、いつも最初のライン（進行距離0）にする（試作の形。1周ぶん逆走した後に、余分に走るまで数えない）。
    ("test_race_waiting_line_is_never_moved", [rep(RACE_PY, LAP_WAIT_LINE, "            return 0.0\n")], tool("test", "-k", "test_race and nearest_line"), {1}, "reason=failed"),
    # 半周を超える逆走で、ライン待ちに戻さない（同じ詰み）。
    ("test_race_backing_up_is_not_seen", [rep(RACE_PY, LAP_BACKED_UP, "        if False:\n")], tool("test", "-k", "test_race and backing_up"), {1}, "reason=failed"),
    # 越えた時刻を、tickの中で補間しない。
    ("test_race_crossing_time_is_the_end_of_the_tick", [rep(RACE_PY, LAP_CROSS_TIME, "                time_s = tick / TICK_HZ\n")], tool("test", "-k", "test_race and interpolated"), {1}, "reason=failed"),
    # 無効の周を、ベストに入れる。
    ("test_race_voided_lap_becomes_the_best", [rep(RACE_PY, LAP_VALID_ONLY, LAP_VALID_ONLY.replace("if self.lap_valid:", "if True:"))], tool("test", "-k", "test_race and voided_lap"), {1}, "reason=failed"),
    # 目標速度の、出力に掛ける割合を変える（理想のラップが、試作の値から外れる）。
    ("test_ideal_line_power_share_changed", [rep(IDEAL_LINE_PY, "POWER_USE = 0.92 ", "POWER_USE = 1.0 ")], tool("test", "-k", "ideal_line and lap_of_the_prototype"), {1}, "reason=failed"),
    # --- 操作補正：test ---
    # 後退に入らない（後退へ入る指示を、出さない）。壁に正面から当たって止まると、抜けられない（詰み）。
    ("test_controls_never_asks_for_reverse", [rep(CONTROLS_PY, ASK_REVERSE, NEVER_ASK_REVERSE)], tool("test", "-k", "controls and asks_for_reverse"), {1}, "reason=failed"),
    # 後退中に、ペダルを読み替えない（ブレーキの入力が、ブレーキのまま）。
    (
        "test_controls_pedals_are_not_swapped_in_reverse", [rep(CONTROLS_PY, REVERSE_PEDALS, "    throttle, brake = state.throttle, state.brake\n")],
        tool("test", "-k", "controls and pedals_swap"), {1}, "reason=failed",
    ),
    # 車速に応じた最大舵角を外す（いつも、車の最大舵角）。
    ("test_controls_steer_has_no_speed_limit", [rep(CONTROLS_PY, STEER_LIMIT_RESULT, "    return spec.max_steer\n")], tool("test", "-k", "controls and steer_limit"), {1}, "reason=failed"),
    # カウンターの緩和を、切り足す向きで効かせる。緩和（上限の広げ）を外す。切る速さを、逆へ切っている間しか上げない（中央へ戻すのが遅い）。
    ("test_controls_counter_widens_when_steering_against_the_slide", [rep(CONTROLS_PY, COUNTER_WAY, COUNTER_WAY.replace("rear_side > 0.0", "rear_side < 0.0"))], tool("test", "-k", "controls and only_when_steering_into"), {1}, "reason=failed"),
    # OFF の扱いへ持ち替えた直後に、残った強さだけで、緩和の印を点ける。
    ("test_controls_counter_mark_stays_on_after_changing_to_off", [rep(CONTROLS_PY, COUNTER_WAY, COUNTER_WAY.replace("gain > 0.0 and ", ""))], tool("test", "-k", "controls and whose_level_is_off"), {1}, "reason=failed"),
    # キーの緩和に、アナログの組の段階を使う。前軸の流れの角を、左コーナーの符号でだけ出す（右コーナーで滑ると、逆へ切っても、上限が広がらない）。
    ("test_controls_key_counter_uses_the_analog_level", [rep(CONTROLS_PY, KEY_COUNTER_VALUES, KEY_COUNTER_VALUES.replace("digital_", "analog_"))], tool("test", "-k", "controls and set_of_the_handling"), {1}, "reason=failed"),
    ("test_controls_counter_works_in_left_corners_only", [rep(CONTROLS_PY, COUNTER_FRONT_FLOW, "atan2(-front_side, along)")], tool("test", "-k", "controls and only_when_steering_into"), {1}, "passed=1 failed=1 "),
    # スティックを、応答カーブに通さない（道具の走らせ方は、カーブが直線なので、ほかのどの確かめも通る）。
    ("test_controls_stick_skips_the_curve", [rep(CONTROLS_PY, STEER_CURVE_USED, "        wanted = stick\n")], tool("test", "-k", "controls and goes_through_the_curve"), {1}, "reason=failed"),
    ("test_control_scenes_counter_never_widens_the_limit", [rep(CONTROLS_PY, COUNTER_WIDEN, "            if False:\n")], tool("test", "-k", "control_scenes and scenes_3"), {1}, "reason=failed"),
    (
        "test_controls_counter_does_not_speed_up_the_return", [rep(CONTROLS_PY, COUNTER_FASTER, COUNTER_FASTER.replace(" * strength\n", " * strength if wanted * rear_side > 0.0 else 1.0\n"))],
        tool("test", "-k", "controls and in_both_directions"), {1}, "reason=failed",
    ),
    # カウンターの緩和の立ち上がりを、設計の時の値（試作の1.35）に戻す。キーで逆へ切ると、逆側へ振り返して、何もしないより、スピンが増える。
    ("test_control_scenes_counter_grows_too_early", [rep(ASSISTS_JSON, '"counter_slide_to": 3.0', '"counter_slide_to": 1.35')], tool("test", "-k", "control_scenes and scenes_5"), {1}, "reason=failed"),
    # 舵そのものの速さの上限を外す。キーの、押し始めの遅さを外す。遊びを外す。どちらも押していないtickに、直前の扱いを保たない。
    ("test_controls_steer_rate_has_no_limit", [rep(CONTROLS_PY, STEER_RATE_LAST, "")], tool("test", "-k", "controls and faster_than_the_limit"), {1}, "reason=failed"),
    ("test_controls_key_starts_at_full_speed", [rep(CONTROLS_PY, KEY_SLOW_START, "        rate = span / params.digital_full_time\n")], tool("test", "-k", "controls and starts_slowly"), {1}, "reason=failed"),
    ("test_controls_dead_zone_is_not_removed", [rep(CONTROLS_PY, DEAD_ZONE_CUT, "    out = size / full\n")], tool("test", "-k", "controls and inside_the_dead_zone_do_not_steer"), {1}, "reason=failed"),
    ("test_controls_last_handling_is_not_kept", [rep(CONTROLS_PY, KEEP_HANDLING, KEEP_HANDLING.replace("elif stick != 0.0:", "else:"))], tool("test", "-k", "controls and last_handling"), {1}, "reason=failed"),
    # --- アシスト：test ---
    # ロック防止を外す（制動しながら曲がれない。設計の場面1〜12は、外しても通る）。後輪ブレーキの倍率を、世界が、車へ渡さない。駆動の絞りを外す（人の実機でのご意見の場面で、横滑り防止が効くまで滑る）。
    ("test_control_scenes_assist_never_limits_the_brake", [rep(ASSIST_PY, BRAKE_LIMIT, "")], tool("test", "-k", "control_scenes and under_full_braking"), {1}, "reason=failed"),
    ("test_sim_rear_brake_share_is_not_passed_to_the_car", [rep(SIM_PY, REAR_BRAKE_PASSED, ",")], tool("test", "-k", "test_sim and whole_command"), {1}, "reason=failed"),
    ("test_control_scenes_assist_never_limits_the_throttle", [rep(ASSIST_PY, THROTTLE_LIMIT, "")], tool("test", "-k", "control_scenes and do_not_spin_the_kazane"), {1}, "reason=failed"),
    # 前輪の制動の許容を足さない（高速の全力ブレーキ中に舵を切ると、スピンに戻る）。横滑り防止を外す（軽いブレーキのまま舵いっぱいで、スピンに戻る）。
    # 横滑り防止が、滑り角の片側だけを見る（左へ切ったときだけ、または右へ切ったときだけ、効かない）。
    ("test_control_scenes_front_brakes_let_go_in_a_slide", [rep(ASSIST_PY, BRAKE_HOLD, "")], tool("test", "-k", "control_scenes and scenes_13_turning"), {1}, "passed=3 failed=5 "),
    ("test_control_scenes_front_brakes_let_go_in_random_driving", [rep(ASSIST_PY, BRAKE_HOLD, "")], tool("test", "-k", "control_scenes and careless_random"), {1}, "reason=failed"),
    ("test_control_scenes_slide_help_is_off", [rep(ASSIST_PY, SLIDE_GATE, "    if False:\n")], tool("test", "-k", "control_scenes and scenes_14"), {1}, "passed=0 failed=4 "),
    ("test_control_scenes_slide_help_sees_left_slides_only", [rep(ASSIST_PY, SLIDE_SIZE, "slip")], tool("test", "-k", "control_scenes and scenes_14"), {1}, "passed=0 failed=4 "),
    ("test_control_scenes_slide_help_sees_right_slides_only", [rep(ASSIST_PY, SLIDE_SIZE, "-slip")], tool("test", "-k", "control_scenes and scenes_14"), {1}, "passed=0 failed=4 "),
    # 横滑り防止が効いているのに、作動の印を点けない。足した値の対の順を、検査しない（同じ値だと、0で割る）。
    (
        "test_controls_slide_help_leaves_the_mark_off", [rep(ASSIST_PY, "throttle_cut or sliding > 0.0", "throttle_cut")],
        tool("test", "-k", "controls and while_the_body_slides"), {1}, "passed=0 failed=2 ",
    ),
    ("test_controls_slide_pairs_are_not_checked", [rep(CONTROLS_PY, SLIDE_PAIRS, "")], tool("test", "-k", "controls and range_below_its_end"), {1}, "passed=4 failed=3 "),
    # 駆動の使用率の符号を、後退でそろえない。止まりかけでも、横の使用率で、駆動の許容を下げる（走り出せなくなる）。
    ("test_controls_assist_drive_sign_ignores_reverse", [rep(ASSIST_PY, DRIVE_WAY, "rear_high")], tool("test", "-k", "controls and reads_the_sign"), {1}, "reason=failed"),
    ("test_controls_assist_lowers_the_drive_share_near_a_stop", [rep(ASSIST_PY, DRIVE_MOVING, "    moving = 1.0\n")], tool("test", "-k", "controls and near_a_stop"), {1}, "reason=failed"),
    # 前軸の許容の下端に、後軸の値を使う（ツバメとアラシが、曲がりながらの全開で、絞られすぎる）。踏んでいない間も、ブレーキの作動の印を点ける。
    ("test_controls_assist_front_axle_uses_the_rear_share", [rep(ASSIST_PY, FRONT_DRIVE_LOW, FRONT_DRIVE_LOW.replace("low_front", "low_rear"))], tool("test", "-k", "controls and front_axle_too"), {1}, "reason=failed"),
    ("test_controls_assist_brake_mark_stays_on_after_the_release", [rep(ASSIST_PY, BRAKE_MARK, "    brake_cut = brake > cap or rear < 1.0\n")], tool("test", "-k", "controls and off_the_rear_wheels"), {1}, "reason=failed"),
    # 車を置き直すときに、操作補正の状態を作り直さない（前の場所の、絞った上限や、踏んでいる量が残る）。
    ("test_sim_putting_the_car_back_keeps_the_old_controls", [rep(SIM_PY, SETTLE_CONTROLS, SETTLE_CONTROLS.split("\n")[0] + "\n")], tool("test", "-k", "test_sim and controls_over"), {1}, "passed=0 failed=2 "),
    # --- 項目をまたぐ検査（車の値の矛盾、コースの形）：test ---
    # 読み込み検査が、項目をまたぐ検査を呼ばない。
    ("test_data_cross_check_is_never_called", [rep(DATADEFS_PY, CROSS_CHECK_CALL, "    if False:\n")], tool("test", "-k", "datadefs and cross_check_lines"), {1}, "reason=failed"),
    # 鍵ごとの規則を通らなかった項目にも、検査を呼ぶ（規則を通らない値で、計算を始める）。
    (
        "test_data_cross_check_runs_on_entries_that_fail_a_rule", [rep(DATADEFS_PY, CROSS_CHECK_CALL, "    if item.has_id and definition.check is not None:\n")],
        tool("test", "-k", "datadefs and called_only"), {1}, "reason=failed",
    ),
    # 検査の関数の例外を、問題の行に直さない（DataError のほかの例外が、外へ出る）。
    (
        "test_data_cross_check_exception_escapes", [rep(DATADEFS_PY, CROSS_CHECK_CATCH, "        except DataError as exc:\n")],
        tool("test", "-k", "datadefs and cross_check_that_raises"), {1}, "reason=failed",
    ),
    # --- 車とコースと操作補正の定義データ：check --only data（出荷するデータを、1か所ずつ壊す。調べた組は2つのまま） ---
    # 車の値の矛盾。5速の変速比が、4速より大きい。
    ("check_data_car_gear_ratios_do_not_fall", [rep(CARS_JSON, CAR_GEARS, CAR_GEARS.replace("0.86", "1.2"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 最高段が、空気抵抗で決まる最高速から外れている。上げる回転数と、発進の回転数が、上限の回転数より低くない。過給がかかる回転数の幅が、空。
    ("check_data_car_top_gear_misses_the_drag_limited_speed", [rep(CARS_JSON, CAR_GEARS, CAR_GEARS.replace("0.86", "0.7"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shifts_up_at_the_rpm_limit", [rep(CARS_JSON, '"shift_up_rpm": 7000.0', '"shift_up_rpm": 7200.0')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_launches_at_the_rpm_limit", [rep(CARS_JSON, '"launch_rpm": 5500.0', '"launch_rpm": 7200.0')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_turbo_spools_up_nowhere", [rep(CARS_JSON, '"spool_high_rpm": 3800.0', '"spool_high_rpm": 2200.0')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # コースの形の誤り。制御点が、頭の40点だけ（末尾から頭へ、閉じていない）。
    ("check_data_track_is_not_closed", loop_with_only_the_first_points(40), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # コースの形の誤り。直線の途中の制御点を、横へ8 m動かす。最小半径より小さく曲がり、内側の壁も折り返す（2件。理想ラインも古くなるが、
    # 「焼き直す」の行は、ほかの形の問題があるときは、混ざらない）。
    (
        "check_data_track_radius_too_small", [rep(LOOP_JSON, LOOP_POINT, LOOP_POINT.replace('"z_m": 0.0', '"z_m": 8.0'))],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=2 failed=data",
    ),
    # 退化したコース。制御点が、全部同じ点。表を作る計算（0で割る）へ進まずに、問題にする（節が例外で止まって、2にならない）。
    # 問題は、制御点の間隔ごとに1件（72件）。
    ("check_data_track_every_point_is_the_same", loop_with_every_point_at_the_same_place(), CHECK_DATA, {1}, "check: FAILED data=2 problems=72 failed=data"),
    # 勾配。直線の途中の制御点1つを、3 m持ち上げる。
    ("check_data_track_grade_too_steep", [rep(LOOP_JSON, LOOP_POINT, LOOP_POINT.replace('"y_m": 0.0', '"y_m": 3.0'))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 路肩の重なり。ヘアピンへ入る直線の、右のグラベルを30 mにする。戻る道と、壁が交わる（壁の寄り方の上限も広げる。いつもの上限では、壁が、
    # 向こうの道まで届く前に、戻り始める）。
    (
        "check_data_track_run_off_areas_overlap",
        [
            rep(AKANE_JSON, AKANE_LAST_RUN, AKANE_LAST_RUN.replace("}\n", "},\n") + '    {"side": "R", "from_s_m": 532.7, "to_s_m": 581.7, "kerb_m": 0.0, "grass_m": 4.0, "gravel_m": 30.0}\n'),
            rep(AKANE_JSON, WALL_SLOPE, WALL_SLOPE.replace("0.2", "1.0")),
        ],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    # 表を作る所が、壁の寄り方の上限を掛けない。アカネ・ショートの、左右の壁の2件。
    ("check_data_track_wall_slope_is_not_limited", [WALL_NOT_LIMITED], CHECK_DATA, {1}, "check: FAILED data=2 problems=2 failed=data"),
    # コースの上に置くもの。スタートラインが全長の外。スタートの枠が、コーナー（T1）の途中と、舗装の外。通過点の順が違う。
    # 路肩の区間が、全長の外まで続く。コーナーの名が重なる。
    ("check_data_track_line_beyond_the_lap", [rep(AKANE_JSON, AKANE_LINE, AKANE_LINE.replace("0.0", "1900.0"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_track_grid_on_a_curve", [rep(AKANE_JSON, AKANE_LINE, AKANE_LINE.replace("0.0", "210.0"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_track_grid_off_the_asphalt", [rep(AKANE_JSON, AKANE_LATERAL, '"lateral_m": 5.8')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    (
        "check_data_track_checkpoints_out_of_order", [rep(AKANE_JSON, AKANE_CHECKPOINTS, '"checkpoints_s_m": [885.5, 680.7, 1269.8]')],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    ("check_data_track_side_run_beyond_the_lap", [rep(AKANE_JSON, AKANE_LAST_RUN, AKANE_LAST_RUN.replace("92.5", "1892.5"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 外側のグラベルが、隣のヘアピンの、バンクの低い側まで伸びている（止まった後輪駆動の車が、抜け出せない）。
    ("check_data_track_gravel_on_the_low_side", [rep(AKANE_JSON, '"side": "R", "from_s_m": 661.1', '"side": "R", "from_s_m": 640.7')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_track_corner_name_used_twice", [rep(AKANE_JSON, AKANE_CORNER, AKANE_CORNER.replace("T2", "T1"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 理想ライン。路肩を1か所変えて、焼き直さない（形の問題は無い。古い理想ラインの、1件だけ）。横のずれの1つが、舗装の外。
    ("check_data_track_ideal_line_is_stale", [rep(AKANE_JSON, AKANE_FIRST_RUN, AKANE_FIRST_RUN.replace("10.0", "9.0"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_track_ideal_line_off_the_asphalt", [rep(AKANE_JSON, AKANE_OFFSETS_HEAD, AKANE_OFFSETS_HEAD.replace("4.7", "9.0"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 操作補正の値が、範囲の外（ペダルを押していると見る線が0。いつも押している扱いになり、後退へ入れない）。
    (
        "check_data_assist_press_line_is_zero", [rep(ASSISTS_JSON, '"pedal_press_min": 0.1', '"pedal_press_min": 0.0')],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    # 操作補正の表のファイルが無い。起動時にも、例外で止まる。
    ("check_data_assists_file_deleted", [rm(ASSISTS_JSON)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("run_data_assists_file_deleted", [rm(ASSISTS_JSON)], RUN, {1}, "reason=app_exit_code"),
    # 試験用データの車が、足した鍵を持たない（項目ごと差し替える重ね方なので、足りない鍵は、問題になる）。出荷するデータの組は通る。
    ("check_data_test_pack_car_leaves_a_group_out", pack_car_without_the_steering_group(), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # --- 作業の補助：コースのファイルを、寸法の式から作る（tools/claude/make_akane.py、make_test_loop.py） ---
    ("control_make_akane_check", [], tool("claude/make_akane", "--check"), {0}, "make_akane: OK points=135 sides=28 corners=9 ideal=450"),
    # 部品の角度を、1つだけ変えた。1周で向きが戻らないので、書かずに止まる（長さは解けて、読み込み検査を通りうる形になる）。
    ("make_akane_corner_angles_do_not_close", [rep("tools/claude/make_akane.py", "radius=72.0, angle=-140.0", "radius=72.0, angle=-135.0")], tool("claude/make_akane"), {1}, "reason=not_closed"),
    # 路肩を、手で変えた。理想ラインの横のずれを、手で変えた（読み込み検査は通る値）。どちらも、作ったファイルと違う。
    ("make_akane_side_run_changed_by_hand", [rep(AKANE_JSON, AKANE_LAST_RUN, AKANE_LAST_RUN.replace("1.5", "1.6"))], tool("claude/make_akane", "--check"), {1}, "files=1 same=no"),
    ("make_akane_ideal_offset_changed_by_hand", [rep(AKANE_JSON, AKANE_OFFSETS_HEAD, AKANE_OFFSETS_HEAD.replace("4.7", "4.6"))], tool("claude/make_akane", "--check"), {1}, "files=1 same=no"),
    ("control_make_test_loop_check", [], tool("claude/make_test_loop", "--check"), {0}, "make_test_loop: OK points=72"),
    # 制御点を、手で動かした。式から作った制御点と違う。
    (
        "make_test_loop_point_moved_by_hand", [rep(LOOP_JSON, LOOP_POINT, LOOP_POINT.replace('"z_m": 0.0', '"z_m": 0.5'))],
        tool("claude/make_test_loop", "--check"), {1}, "same=no",
    ),
    # --- 世界への組み込み（段0 区切り9）：test（狙ったテストに絞る） ---
    # 世界が、路面の種類を、次のtickの摩擦係数へ渡さない（芝へ出ても、舗装の値のまま）。
    ("test_sim_surface_grip_is_not_passed_on", [rep(SIM_PY, SIM_SURFACE_MU, "        pass\n")], tool("test", "-k", "sim and surface_grip_follows"), {1}, "reason=failed"),
    # 世界が、輪ごとの路面を、車の中心の所の1つで済ませる（縁石や芝に、片側だけ乗っても、4輪とも同じ）。
    ("test_sim_wheels_all_get_the_surface_of_the_centre", [rep(SIM_PY, SIM_WHEEL_SURFACES, "        names = (query.surface,) * 4\n")], tool("test", "-k", "sim and two_sides_of_an_edge"), {1}, "reason=failed"),
    # 世界が、左右の傾きの符号を、逆にして車へ渡す（バンクのあるコーナーで、車が逆へ引かれる）。
    ("test_sim_bank_reaches_the_car_with_the_wrong_sign", [rep(SIM_PY, "slope_lat=self.slope_lat", "slope_lat=-self.slope_lat")], tool("test", "-k", "sim and slopes_reach_the_car"), {1}, "reason=failed"),
    # 世界が、車を置いた所の路面と傾きを、引き直さない（コース中央へ戻した直後のtickに、前の場所の値を渡す）。
    ("test_sim_ground_of_the_old_place_after_a_return", [rep(SIM_PY, SIM_SETTLE_GROUND, SIM_SETTLE_WALL)], tool("test", "-k", "sim and leaves_the_ground_of_the_old_place"), {1}, "reason=failed"),
    # 世界の要約から、車の項目を1つ落とす（位置の x）。指紋の写しとも、違う（筋書きごとに1件）。
    ("test_sim_summary_drops_a_car_item", [rep(SIM_PY, SIM_FIELD_X, "")], tool("test", "-k", "sim and field_table"), {1}, "reason=failed"),
    ("fingerprint_summary_drops_a_car_item", [rep(SIM_PY, SIM_FIELD_X, "")], FINGERPRINT, {1}, f"scenarios={SCENARIO_COUNT} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems={SCENARIO_COUNT} failed=world env="),
    # 要約に、小数をそのまま入れる（量子化しない）。
    (
        "test_sim_summary_holds_floats", [rep(SIM_PY, SIM_QUANTIZE, SIM_QUANTIZE.replace("round(values[name] * scale)", "values[name] * scale"))],
        tool("test", "-k", "sim and flat_integers"), {1}, "reason=failed",
    ),
    # 壁に当たった回数を、当たっているtickごとに数える（押し付けられている間も、増える）。
    ("test_sim_wall_hits_counted_on_every_tick", [rep(SIM_PY, SIM_WALL_HIT, "            self.wall_hits += 1\n")], tool("test", "-k", "sim and pressed_against"), {1}, "reason=failed"),
    # 走った距離から、後ろへ動いた分を引く。
    ("test_sim_distance_shrinks_when_backing_up", [rep(SIM_PY, SIM_ODOMETER, "        if moved <= ODOMETER_MAX_STEP_M:\n")], tool("test", "-k", "sim and backs_up"), {1}, "reason=failed"),
    # 壁に押し戻した後の位置で、照会し直さない（要約の横のずれが、押し戻す前の、壁の外の値のまま）。
    (
        "test_sim_summary_keeps_the_position_before_the_push_out", [rep(SIM_PY, SIM_QUERY_AFTER_PUSH, "            pass\n")],
        tool("test", "-k", "sim and after_the_wall_pushed"), {1}, "reason=failed",
    ),
    # 項目ごとの比べ方の表から、要約の項目が1つ漏れる（ブラウザ版の側は web_script_summary_field_without_a_compare_rule）。
    (
        "test_sim_summary_field_without_a_compare_rule", [rep(SIM_PY, SIM_COMPARE_RULES, SIM_COMPARE_RULES.replace("SUMMARY_FIELDS}", "SUMMARY_FIELDS[:-1]}"))],
        tool("test", "-k", "sim and summary_compare"), {1}, "reason=failed",
    ),
    # debug へ、進めている世界の車でない車の値を渡す（最初の世界を覚えておいて、やり直した後も、その車の値を出す）。道具は全部通る。守りのテストで拾う。
    (
        "test_app_draws_a_car_that_is_not_the_one_in_the_world",
        [rep(APP_PY, MAKE_FLOW, MAKE_FLOW + "        self.world = self.flow.session\n"), rep(APP_PY, DEBUG_VALUES, DEBUG_VALUES.replace("car_view(session)", "car_view(self.world or session)"))],
        tool("test", "-k", "screens and app_holds_no_world"), {1}, "reason=failed",
    ),
    # 世界が、周回判定を進めない。コース中央へ戻した周を、無効にしない。
    ("test_sim_lap_counter_is_never_updated", [rep(SIM_PY, SIM_LAPS, "        pass\n")], tool("test", "-k", "sim and lap_counter_at_the_end"), {1}, "reason=failed"),
    ("test_sim_return_to_center_keeps_the_lap_valid", [rep(SIM_PY, SIM_VOID_LAP, "")], tool("test", "-k", "sim and return_to_center_puts"), {1}, "reason=failed"),
    # --- 世界への組み込み：fingerprint（指紋の写しと、筋書きの走行の下限） ---
    # 周回判定を進めない（test の側は、上の test_sim_lap_counter_is_never_updated）。車が動く筋書きの、進行距離と門が違う。1周の筋書きの下限
    # （数えた周）と、アカネ・ショートの筋書きの下限（進行距離）も、満たさない。録ったリプレイの出来事（周の始まりとラップ）も、無くなる。
    ("fingerprint_lap_counter_is_never_updated", [rep(SIM_PY, SIM_LAPS, "        pass\n")], FINGERPRINT, {1}, "failed=world,replay,floor env="),
    # 1 tickの中を、1回だけで積分する（test の側は test_vehicle_one_substep）。
    ("fingerprint_vehicle_one_substep", [rep(VEHICLE_PY, "SUBSTEPS = 2\n", "SUBSTEPS = 1\n")], FINGERPRINT, {1}, "failed=world"),
    # 壁の押し戻しを外す（test の側は test_track_wall_does_not_push_out）。壁の手順が、壁に当たるのを待ったまま、上限まで終わらない。台本を
    # 作れないので、2（合格にしない）。残りの筋書きと、保存する項目は、照らしてある。
    (
        "fingerprint_wall_does_not_push_out", [rep(TRACK_PY, WALL_NO_CONTACT, WALL_NO_CONTACT.replace("if side == 0:", "if True:"))],
        FINGERPRINT, {2}, WALL_NOT_FINISHED,
    ),
    # 後退に入らない（test の側は test_controls_never_asks_for_reverse）。壁の手順も、MTの手順も、後退に入るのを待ったまま、終わらない。
    ("fingerprint_controls_never_asks_for_reverse", [rep(CONTROLS_PY, ASK_REVERSE, NEVER_ASK_REVERSE)], FINGERPRINT, {2}, REVERSE_NOT_REACHED),
    # 回せない筋書きがあるのに、残りだけで合格にする（道具の側を壊す）。後退に入らない車で、写しを取り直そうとしても、書かない。
    (
        "test_fingerprint_scenario_that_cannot_run_is_passed_over", [rep("tools/fingerprint.py", "INCOMPLETE if unmade else FAIL if problems", "FAIL if problems")],
        tool("test", "-k", "test_fingerprint and cannot_run"), {1}, "reason=failed",
    ),
    (
        "fingerprint_update_refuses_a_scenario_that_cannot_run", [rep(CONTROLS_PY, ASK_REVERSE, NEVER_ASK_REVERSE)],
        tool("fingerprint", "--update"), {2}, "updated=0 unmade=wall_780,manual_650 reason=steps_not_finished",
    ),
    # 同じ壊し方で、2つの手順の筋書きと関係の無い回は、止まらずに回る（写しと照らさない長さ）。
    ("control_run_goes_on_without_the_wall_scenario", [rep(CONTROLS_PY, ASK_REVERSE, NEVER_ASK_REVERSE)], tool("run", "--ticks", "300"), {0}, "fingerprint=skipped"),
    # 照会が、前回の区間を使わずに、いつも区間0から探す（test の側は test_track_query_ignores_the_previous_segment）。位置の答えは同じで、
    # 毎tick、全部を探して取り直す。走る筋書きの下限（照会を取り直した回数が0）を、満たさない。
    (
        "fingerprint_track_query_ignores_the_previous_segment", [rep(TRACK_PY, QUERY_FROM_HINT, QUERY_FROM_HINT.replace("hint % n", "0"))],
        # 1周の筋書きは、区間0の近くへ戻った所で、違う道の答えになり、走りも、録ったリプレイも変わる。
        FINGERPRINT, {1}, "failed=world,replay,floor env=",
    ),
    # 運転役が、アクセルを踏まない。指紋の写しとも、リプレイの写しとも違い、走行の下限も満たさない。
    ("fingerprint_driver_never_presses_the_gas", [DRIVER_NEVER_PRESSES_THE_GAS], FINGERPRINT, {1}, "failed=world,replay,floor env="),
    # そのまま、指紋の写しを取り直そうとする。走行が成り立っていない筋書きの要約を、写しにしない（何も書かずに、1）。
    ("fingerprint_update_refuses_a_driver_that_does_not_drive", [DRIVER_NEVER_PRESSES_THE_GAS], tool("fingerprint", "--update"), {1}, "updated=0 reason=floor_not_met"),
    # ターボの車の、過給が上がる時間を変える。ターボの車を走らせる筋書き（akane_2400）だけが、拾う。
    ("fingerprint_turbo_lag_changed", [rep(CARS_JSON, TURBO_LAG, '"lag_up_s": 0.56')], FINGERPRINT, {1}, "failed=world,replay env="),
    # 走行の下限を、届かない値に上げる。世界の要約は、指紋の写しと同じ。それでも、下限を満たさなければ、落とす。
    (
        "fingerprint_floor_not_met_with_the_same_snapshot", [rep(FINGERPRINT_PY, DRIVE_FLOOR_ODOMETER, '("odometer_mm", ">=", 999_000)')],
        FINGERPRINT, {1}, f"scenarios={SCENARIO_COUNT} fields={FIELD_COUNT} replays={REPLAY_COUNT} problems=1 failed=floor env=",
    ),
    # 車の値を1つ変える（質量。走りに効く値）。道具 run は、参照（いまのデータで計算し直す値）とは合い、指紋の写しとの確かめだけが落ちる。
    ("fingerprint_car_value_changed", [rep(CARS_JSON, CAR_MASS, '"mass_kg": 1000.0')], FINGERPRINT, {1}, "failed=world"),
    ("run_car_value_changed", [rep(CARS_JSON, CAR_MASS, '"mass_kg": 1000.0')], RUN, {1}, f"checks={CHECKS_RUN} problems=1 failed=fingerprint not_yet="),
    # コースの値を、1つ動かす（スタートライン。車の置き場所が、1 m動く）。制御点や路肩を動かすと、理想ラインが古くなって、読み込み検査で
    # 止まるので、平面の形の要約値に入らない値を動かす。読み込み検査は通る（下の、対の件）。
    ("fingerprint_track_point_moved", [rep(LOOP_JSON, LOOP_LINE, LOOP_LINE.replace("66.0", "67.0"))], FINGERPRINT, {1}, "failed=world"),
    ("control_check_data_passes_with_a_track_point_moved_a_little", [rep(LOOP_JSON, LOOP_LINE, LOOP_LINE.replace("66.0", "66.5"))], CHECK_DATA, {0}, "check: OK data=2 problems=0"),
    # --- 運転役と、道具 drive：drive（短い回） ---
    ("control_drive", [], DRIVE, {0}, f"drive: OK runs={DRIVE_RUNS} laps={DRIVE_LAPS}/{DRIVE_LAPS} spins=0 off=0 walls=0 recoveries=0 worst_ratio="),
    # 車を1台に絞る。測れても、2（一部だけの回を、合格と読み違えない）。
    ("drive_only_one_car_is_not_a_pass", [], tool("drive", "--car", "kazane", "--input", "digital"), {2}, " reason=partial mode=short"),
    # アラシの後輪のグリップを弱める（曲がり込みで、後ろが先に負けて、T1で外へ出る）。長い回が、事故を拾うこと（脱輪4、壁4。1.03で1と1、0.97で5と2）。
    # 前は、駆動の絞りを外す形だった。グリップを上げ、アラシの後輪を1.05にした後は、アシストの働きを1つか2つ外しても、事故が出ない（種7つ × 31周 ×
    # 4車種で0）。アシストの働きは、test_control_scenes_ の件が見る。
    ("drive_long_run_meets_a_loose_rear", [rep(CARS_JSON, '"grip_rear": 1.05,', '"grip_rear": 1.0,')], tool("drive", "--long"), {1}, "failed=incidents mode=long"),
    # 周回判定が、周を終えた出来事を、通過点の出来事として出す。走れていても、決めた周を数え終わらないので、2（合格にしない）。
    ("drive_laps_are_never_counted", [rep(RACE_PY, LAP_EVENT, "            event = LapEvent(EVENT_GATE, self.laps, time_s)\n")], DRIVE, {2}, f"laps=0/{DRIVE_LAPS} spins="),
    # 平均ラップの線を、届かない値にする。
    ("drive_ratio_line_not_met", [rep(DRIVE_PY, "RATIO_MAX = 1.27 ", "RATIO_MAX = 1.1 ")], DRIVE, {1}, "failed=ratio mode=short"),
    # 短い回の、事故の上限の値が無い。黙って0にも、無限にもしない。
    ("drive_budget_left_out", [rep(BUDGETS_JSON, '  "drive_short_incidents_max": 0,\n', "")], DRIVE, {2}, "runs=0 reason=cannot_run"),
    # --- 運転役と、道具 drive：test（数え方と、合否の決め方は、作り物の世界で見る） ---
    ("test_drive_tool_spins_are_not_counted", [rep(DRIVE_PY, DRIVE_SPIN, "        if False:\n")], tool("test", "-k", "drive_tool and a_spin_once"), {1}, "reason=failed"),
    ("test_drive_tool_four_wheels_off_are_not_counted", [rep(DRIVE_PY, DRIVE_OFF, "        if False:\n")], tool("test", "-k", "drive_tool and wheels_off_once"), {1}, "reason=failed"),
    ("test_drive_tool_walls_are_not_counted", [rep(DRIVE_PY, DRIVE_WALL, "")], tool("test", "-k", "drive_tool and hit_of_the_wall"), {1}, "reason=failed"),
    ("test_drive_tool_stuck_car_is_never_put_back", [rep(DRIVE_PY, DRIVE_STUCK, "        if False:\n")], tool("test", "-k", "drive_tool and stuck_or_turned"), {1}, "reason=failed"),
    # 周を数え終わらない組があっても、合格にする。比の線を見ない。事故の線を見ない。絞った回も、合格にする。発進の周を、平均に入れる。
    ("test_drive_tool_unfinished_laps_pass", [rep(DRIVE_PY, DRIVE_LAPS_CHECK, "    if False:\n")], tool("test", "-k", "drive_tool and did_not_finish"), {1}, "reason=failed"),
    ("test_drive_tool_ratio_is_not_checked", [rep(DRIVE_PY, DRIVE_RATIO_CHECK, "    if False:")], tool("test", "-k", "drive_tool and too_slow"), {1}, "reason=failed"),
    ("test_drive_tool_incidents_are_not_checked", [rep(DRIVE_PY, DRIVE_INCIDENTS_CHECK, "    if False:\n")], tool("test", "-k", "drive_tool and above_the_budget"), {1}, "reason=failed"),
    ("test_drive_tool_partial_run_passes", [rep(DRIVE_PY, DRIVE_PARTIAL, "partial=False")], tool("test", "-k", "drive_tool and at_their_own_values"), {1}, "reason=failed"),
    ("test_drive_tool_first_lap_is_averaged", [rep(DRIVE_PY, DRIVE_FIRST_LAP, "                if event.kind == EVENT_LAP:\n")], tool("test", "-k", "drive_tool and after_the_first"), {1}, "reason=failed"),
    # 運転役が、世界を書き換える（車の滑り角を、0にする）。世界の乱数の流れを引く。自分の種を、使わない。反応の遅れを、入れない。
    ("test_driver_changes_the_world", [rep(DRIVER_PY, DRIVER_DECIDE, DRIVER_DECIDE + "        car.body_slip = 0.0\n")], tool("test", "-k", "test_driver and changes_nothing"), {1}, "reason=failed"),
    ("test_driver_draws_from_the_world", [rep(DRIVER_PY, DRIVER_DECIDE, DRIVER_DECIDE + "        self._hand += 0.001 * sim.rng.stream(next(iter(sim.rng.state()))).unit()\n")], tool("test", "-k", "test_driver and changes_nothing"), {1}, "reason=failed"),
    ("test_driver_ignores_its_seed", [rep(DRIVER_PY, DRIVER_RNG, "        self._rng = random.Random(1)\n")], tool("test", "-k", "test_driver and same_config"), {1}, "reason=failed"),
    ("test_driver_reacts_at_once", [rep(DRIVER_PY, DRIVER_DELAY, "        if self._queue:\n")], tool("test", "-k", "test_driver and late_by_the_delay"), {1}, "reason=failed"),
    # 外へ出ても、膨らんでも、アクセルを離さない。後退に入ったら、そのまま下がり続ける。
    ("test_driver_never_lifts_off_the_gas", [rep(DRIVER_PY, DRIVER_LIFT, "        if False:\n")], tool("test", "-k", "test_driver and lifts_off"), {1}, "passed=0 failed=4 "),
    ("test_driver_stays_in_reverse", [rep(DRIVER_PY, DRIVER_REVERSE, "")], tool("test", "-k", "test_driver and in_reverse"), {1}, "reason=failed"),
    # デジタルの離す決めを、毎tick効かせる（計画の、判断の刻みの条件より、甘くなる）。手のぶれの式から、平方根が落ちる（ぶれが、3割に減る）。
    (
        "test_driver_keys_are_let_go_between_the_decisions", [rep(DRIVER_PY, DRIVER_HOLD_KEYS, "        if not turn:\n            return self._keys[0], *self._let_go(sim, limit, *self._keys[1:])\n")],
        tool("test", "-k", "test_driver and only_when_the_keys_are_decided"), {1}, "passed=0 failed=2 ",
    ),
    ("test_driver_hand_shakes_too_little", [rep(DRIVER_PY, DRIVER_HAND, "self.config.noise * (2.0 * DT / HAND_TIME_S)")], tool("test", "-k", "test_driver and hand_shakes"), {1}, "passed=0 failed=3 "),
    # --- 台本を作る所：test ---
    # 右へ切る（−1）を、台本に書かない。書き出した台本を読み直して回すと、作ったときと違う走りになる。
    ("test_scripted_right_turns_are_lost", [rep(SCRIPTED_PY, SCRIPT_ZERO_LEFT_OUT, SCRIPT_ZERO_LEFT_OUT.replace("getattr(frame, key)}", "getattr(frame, key) > 0}"))], tool("test", "-k", "scripted and read_back"), {1}, "reason=failed"),
    # --- 世界への組み込み：run（車が走る筋書きの回、筋書きの名、車とコースの id） ---
    # 運転役が、アクセルを踏まない。アプリを通した回でも、指紋の写しと、走行の下限で落ちる。
    ("run_drive_driver_never_presses_the_gas", [DRIVER_NEVER_PRESSES_THE_GAS], RUN_DRIVE, {1}, f"checks={CHECKS_DRIVE} problems=2 failed=fingerprint,floor not_yet="),
    # 試験用データを重ねた回は、指紋を照らさない。名指しした筋書きの、走行の下限は見る。
    ("run_pack_drive_driver_never_presses_the_gas", [DRIVER_NEVER_PRESSES_THE_GAS], RUN_PACK_DRIVE, {1}, f"checks={CHECKS_PACK_DRIVE} problems=1 failed=floor fingerprint=skipped"),
    # 道具 run が、筋書きの開始の指定を使わず、道具の既定で回す。参照も同じ既定なので、落ちるのは、指紋の写しと、走行の下限だけ。
    ("run_akane_start_of_the_scenario_is_dropped", [rep(RUN_TOOL_PY, RUN_NAMED_START, "        start = input_reference.tool_start()\n")], RUN_AKANE, {1}, "failed=fingerprint,floor not_yet="),
    # 名指しした筋書きが無い。写しに無い。手で渡す値と、一緒に使う。どれも、指紋の確かめを、黙って外さない（2）。
    ("run_scenario_is_not_known", [], tool("run", "--scenario", "drive_9000"), {2}, "scenario_wanted=drive_9000 reason=no_such_scenario"),
    ("run_scenario_is_not_in_the_snapshot", [rep(FINGERPRINT_JSON, '    "akane_2400": {\n', '    "akane": {\n')], RUN_AKANE, {2}, "reason=scenario_not_in_snapshot"),
    ("run_scenario_with_ticks_by_hand", [], tool("run", "--scenario", "drive_900", "--ticks", "900"), {2}, "cannot be used with --ticks"),
    # 名指しした筋書きが写しに無いことを、見ない。指紋の確かめが、「写しは None」で落ちる（合格にはならない）。
    (
        "run_scenario_missing_in_the_snapshot_is_not_seen",
        [rep(FINGERPRINT_JSON, '    "akane_2400": {\n', '    "akane": {\n'), rep(RUN_TOOL_PY, RUN_NAMED_SNAPSHOT, "        if False:\n")], RUN_AKANE, {1}, "problems=1 failed=fingerprint not_yet=",
    ),
    # アプリの既定のコースの id を、試験用データ（extreme）にだけあるコースに変える。開始の指定を渡さない回だけが、アプリの既定で始まる。
    # 重ねた回は、起動して回る（コースの形は、同じ）。世界が使ったコースが、道具の側に書いたアプリの既定と違う。
    (
        "run_pack_app_track_id_differs_from_the_tools", [rep(FLOW_PY, APP_TRACK_ID, 'TRACK_ID = "wide_test_loop"\n')],
        RUN_PACK_DEFAULT, {1}, f"checks={CHECKS_PACK} problems=2 failed=sim,sim_ids fingerprint=skipped",
    ),
    # 上の件の対。同じ id のまま、重ねずに回すと、その id のコースが無い。起動時に、例外で止まる（分かる文は tests/test_sim.py が見る）。
    ("run_app_track_id_is_not_in_the_data", [rep(FLOW_PY, APP_TRACK_ID, 'TRACK_ID = "wide_test_loop"\n')], RUN_DEFAULT, {1}, "reason=app_exit_code"),
    # 開始の指定を渡す回（既定の run）は、アプリの定数を使わないので、通る（渡さない手順 run-default が要る理由）。
    ("control_run_does_not_use_the_track_id_of_the_app", [rep(FLOW_PY, APP_TRACK_ID, 'TRACK_ID = "wide_test_loop"\n')], RUN, {0}, "run: OK driver=flip input=script"),
    # --- 開始の指定（車、コース、走らせ方）：run、test、web-smoke ---
    ("control_run_default", [], RUN_DEFAULT, {0}, f"start=app_default:kazane/akane_short pack=none namespace=main save=file checks={CHECKS_PACK} problems=0 fingerprint=skipped"),
    ("control_run_pack_with_its_own_car_and_track", [], RUN_PACK_WIDE, {0}, f"start=given:wide_test_car/wide_test_loop pack=extreme namespace=pack_extreme save=file checks={CHECKS_PACK} problems=0 fingerprint=skipped"),
    ("run_app_default_with_a_car_is_refused", [], tool("run", "--app-default", "--car", "kazane"), {2}, "--app-default passes no start"),
    # アプリが、環境変数の開始の指定を読まない（タイトルから始まる）。世界用の台本は、画面のボタンを含まないので、タイトルのまま終わる。
    ("run_given_start_is_not_read", [rep(APP_PY, READ_START, "    start = None\n")], RUN, {1}, "failed=screen,held_ticks,sim_tick,recoveries,view,"),
    # 渡された走らせ方を捨てて、既定の走らせ方で走る（車とコースは、渡された値）。
    ("run_given_options_are_dropped", [rep(APP_PY, CHOOSE_START, CHOOSE_START + GIVEN_OPTIONS_DROPPED)], RUN, {1}, f"checks={CHECKS_RUN} problems=3 failed=sim,sim_ids,fingerprint not_yet="),
    # 渡された車の id、コースの id を捨てて、アプリの定数で走る。道具の既定の車の id は、アプリの定数と同じ値なので、車を捨てても、既定の run は
    # 通る。コースは違う値なので、既定の run でも落ちる（場面は、渡されたコースで組むので、場面と世界のコースも、食い違う）。
    ("run_pack_given_car_is_dropped", [rep(FLOW_PY, FLOW_WORLD, FLOW_WORLD.replace("start.car", APP_CAR))], RUN_PACK_WIDE, {1}, f"checks={CHECKS_PACK} problems=2 failed=sim,sim_ids fingerprint=skipped"),
    ("run_pack_given_track_is_dropped", [rep(FLOW_PY, FLOW_WORLD, FLOW_WORLD.replace("start.track", APP_TRACK))], RUN_PACK_WIDE, {1}, f"checks={CHECKS_PACK} problems=3 failed=scene_ids,sim,sim_ids fingerprint=skipped"),
    ("control_run_passes_when_the_given_car_is_dropped", [rep(FLOW_PY, FLOW_WORLD, FLOW_WORLD.replace("start.car", APP_CAR))], RUN, {0}, "run: OK driver=flip input=script"),
    ("run_given_track_is_dropped", [rep(FLOW_PY, FLOW_WORLD, FLOW_WORLD.replace("start.track", APP_TRACK))], RUN, {1}, f"checks={CHECKS_RUN} problems=4 failed=scene_ids,sim,sim_ids,fingerprint not_yet="),
    # アプリの既定の、アナログの組とデジタルの組を、入れ替える。test の側は、default_start() を動かすテスト。
    ("run_default_level_sets_are_swapped", [rep(FLOW_PY, DEFAULT_LEVELS, DEFAULT_LEVELS.replace("analog, digital", "digital, analog"))], RUN_DEFAULT, {1}, f"checks={CHECKS_PACK} problems=1 failed=sim_ids fingerprint=skipped"),
    ("test_options_default_level_sets_are_swapped", [rep(FLOW_PY, DEFAULT_LEVELS, DEFAULT_LEVELS.replace("analog, digital", "digital, analog"))], tool("test", "-k", "options and default_start"), {1}, "reason=failed"),
    # アシストのONとOFF、変速の方式を、保存した設定から取らない（いつもON、いつも AT）。設定が保存されていない回では、道具は通る。
    ("test_options_default_assist_ignores_the_settings", [rep(FLOW_PY, "assist=settings.assist, ", "assist=True, ")], tool("test", "-k", "options and default_start"), {1}, "passed=3 failed=2 "),
    (
        "test_options_default_transmission_ignores_the_settings", [rep(FLOW_PY, "transmission=settings.transmission", 'transmission="AT"')],
        tool("test", "-k", "options and default_start"), {1}, "passed=3 failed=2 ",
    ),
    # 変速の方式の無い開始の指定を、黙って AT で埋める（道具とアプリの食い違いに、気づけない）。
    (
        "test_options_missing_transmission_becomes_at",
        [rep(OPTIONS_PY, OPTIONS_READ, filled_options('"transmission": "AT"'))], tool("test", "-k", "options and another_shape"), {1}, " failed=1 ",
    ),
    # --- MT の変速：test、fingerprint ---
    # 上げ下げを、AT でも受ける。変速中も受ける。上限の回転数を超える下げを、断らない。同じtickに両方なら、上げる。
    ("test_controls_shift_buttons_work_in_the_automatic", [rep(CONTROLS_PY, MANUAL_ONLY, MANUAL_ONLY.replace(" and not car.auto", ""))], tool("test", "-k", "controls and automatic_never_takes"), {1}, "passed=1 failed=4 "),  # 後退のギアの組は、AT でなくても断るので、通る
    ("test_sim_shift_buttons_work_in_the_automatic", [rep(CONTROLS_PY, MANUAL_ONLY, MANUAL_ONLY.replace(" and not car.auto", ""))], tool("test", "-k", "test_sim and buttons_change_nothing"), {1}, "reason=failed"),
    ("test_controls_manual_shifts_while_shifting", [rep(CONTROLS_PY, MANUAL_REFUSED, MANUAL_REFUSED.replace(" or car.shift_left > 0", ""))], tool("test", "-k", "controls and refused_while_shifting"), {1}, "passed=0 failed=4 "),
    ("test_controls_manual_downshift_past_the_limit", [rep(CONTROLS_PY, MANUAL_DOWN, "    return SHIFT_DOWN\n")], tool("test", "-k", "controls and past_the_rpm_limit"), {1}, "passed=0 failed=4 "),
    ("test_control_scenes_manual_downshift_past_the_limit", [rep(CONTROLS_PY, MANUAL_DOWN, "    return SHIFT_DOWN\n")], tool("test", "-k", "control_scenes and going_down_the_gears"), {1}, "passed=0 failed=20 "),
    ("test_controls_manual_both_buttons_shift_up", [rep(CONTROLS_PY, MANUAL_REFUSED, "    if not (up or down) or car.shift_left > 0:")], tool("test", "-k", "controls and moment_a_button"), {1}, "reason=failed"),
    # MT で、2速以上のまま止まると、後退へ入れない（詰み）。指紋では、MTの手順が、後退に入るのを待ったまま、終わらない。
    ("test_controls_manual_car_never_steps_down_for_reverse", [rep(CONTROLS_PY, MANUAL_TO_FIRST, "        car.shift_to_reverse()\n")], tool("test", "-k", "controls and steps_down_to_first"), {1}, "passed=0 failed=4 "),
    ("test_handling_manual_car_is_stuck_in_a_high_gear", [rep(CONTROLS_PY, MANUAL_TO_FIRST, "        car.shift_to_reverse()\n")], tool("test", "-k", "handling and from_any_gear"), {1}, "passed=0 failed=8 "),
    ("fingerprint_manual_car_never_steps_down_for_reverse", [rep(CONTROLS_PY, MANUAL_TO_FIRST, "        car.shift_to_reverse()\n")], FINGERPRINT, {2}, MANUAL_NOT_FINISHED),
    # 1 tickに、1速まで下げる（変速の長さが、1段ぶんしか掛からない）。
    (
        "test_controls_manual_car_steps_down_without_waiting", [rep(CONTROLS_PY, MANUAL_TO_FIRST, MANUAL_TO_FIRST.replace(" and car.shift_left == 0", ""))],
        tool("test", "-k", "controls and steps_down_to_first"), {1}, "passed=1 failed=3 ",
    ),
    # 世界が、走らせ方の変速の方式を、車へ渡さない（いつも AT）。MT の筋書きだけが、拾う。
    ("test_sim_transmission_is_not_given_to_the_car", [rep(SIM_PY, SIM_TRANSMISSION, "")], tool("test", "-k", "test_sim and transmission_decides"), {1}, "reason=failed"),
    ("fingerprint_transmission_is_not_given_to_the_car", [rep(SIM_PY, SIM_TRANSMISSION, "")], FINGERPRINT, {1}, "failed=world"),
    # 置き直した MT の車を、いつも1速にする（高速の場面が、上限の回転数を超えて始まる）。
    ("test_vehicle_reset_ignores_the_speed_in_the_manual", [rep(VEHICLE_PY, RESET_GEAR, "        if self.auto and speed > 0.0:\n")], tool("test", "-k", "vehicle and reset_picks"), {1}, "passed=0 failed=4 "),
    # 台本に、押しているボタンを書かない。書き出した台本を読み直して回すと、MTの手順が、上がらない。
    ("test_scripted_held_buttons_are_lost", [rep(SCRIPTED_PY, SCRIPT_HELD, SCRIPT_HELD.replace("if frame.held", "if False"))], tool("test", "-k", "scripted and read_back"), {1}, "passed=4 failed=1 "),
    # --- 画面の状態（cp_core/flow.py の Flow）：test ---
    # 離すまで0が、効かない。開始の指定で始めた回の、始まりにも掛ける（指紋が動く）。アナログ値にも掛ける（戻りの悪いトリガーで、走れない）。
    ("test_flow_held_pedal_goes_through", [rep(FLOW_PY, FLOW_WAIT, "        self._waiting = ()\n")], tool("test", "-k", "flow and held_over_from_the_menu"), {1}, "passed=0 failed=14 "),
    ("test_flow_given_start_waits_for_the_pedals", [rep(FLOW_PY, FLOW_GIVEN, "            self._go_race()\n")], tool("test", "-k", "flow and start_of_a_given_start"), {1}, "reason=failed"),
    ("test_flow_given_start_differs_from_the_world", [rep(FLOW_PY, FLOW_GIVEN, "            self._go_race()\n")], tool("test", "-k", "flow and same_as_the_world"), {1}, "passed=1 failed=2 "),  # 世界用の台本は、頭の6 tickに何も押さないので、通る
    (
        "test_flow_analog_pedals_are_held_back_too", [rep(FLOW_PY, FLOW_ZERO, "{**dict.fromkeys(self._waiting, 0), 'throttle_analog': 0.0, 'brake_analog': 0.0}")],
        tool("test", "-k", "flow and analog_pedal_is_never"), {1}, "passed=0 failed=7 ",
    ),
    (
        "test_flow_both_pedals_wait_for_each_other",
        [rep(FLOW_PY, FLOW_STILL_DOWN, FLOW_STILL_DOWN.replace("if getattr(frame, name) and PEDAL_BUTTONS[name] in frame.held)", "if frame.throttle_digital or frame.brake_digital)"))],
        tool("test", "-k", "flow and let_go_on_its_own"), {1}, "passed=0 failed=7 ",
    ),
    # 離したかを、デジタル値だけで見る（1のまま下りない機器で、いつまでも走れない）。メニューのボタンだけで見る（値が0に戻っても、終わらない）。
    (
        "test_flow_let_go_looks_at_the_value_only", [rep(FLOW_PY, FLOW_STILL_DOWN, FLOW_STILL_DOWN.replace(" and PEDAL_BUTTONS[name] in frame.held", ""))],
        tool("test", "-k", "flow and either_the_value"), {1}, "passed=0 failed=14 ",
    ),
    (
        "test_flow_let_go_looks_at_the_button_only", [rep(FLOW_PY, FLOW_STILL_DOWN, FLOW_STILL_DOWN.replace("getattr(frame, name) and ", ""))],
        tool("test", "-k", "flow and either_the_value"), {1}, "passed=0 failed=14 ",
    ),
    # 画面が替わったtickに、世界を進める。ポーズ中に、世界を進める。
    ("test_flow_world_moves_on_the_tick_of_the_change", [rep(FLOW_PY, FLOW_MENU_STEP, FLOW_MENU_STEP + "            if self.screen == SCREEN_RACE:\n                self._step_world(frame)\n")], tool("test", "-k", "flow and does_not_move_the_world"), {1}, "reason=failed"),
    ("test_flow_world_moves_while_paused", [WORLD_MOVES_WHILE_PAUSED], tool("test", "-k", "flow and stands_still"), {1}, "reason=failed"),
    # 決定とポーズが、両方効く（Enter の1押しで、走行へ入って、すぐポーズが開く）。メニューの押した瞬間を、走行でも見る（決定でポーズが開く）。
    ("test_flow_confirm_and_pause_both_work", [rep(FLOW_PY, FLOW_MENU_STEP, FLOW_MENU_STEP + '            if "pause" in frame.pressed:\n                self.request_pause()\n')], tool("test", "-k", "flow and shared_key"), {1}, "passed=2 failed=2 "),
    # やり直しが、前の世界のまま。もう一度が、既定の開始の指定で始まる。前の画面の、カーソルを残す。端で、折り返す。
    ("test_flow_restart_keeps_the_old_world", [rep(FLOW_PY, FLOW_RESTART, "                pass\n")], tool("test", "-k", "flow and same_start_in_a_new_world"), {1}, "reason=failed"),
    ("test_flow_again_uses_the_default_start", [rep(FLOW_PY, FLOW_AGAIN, FLOW_AGAIN.replace("self._start", "default_start(self._settings, self._controls)"))], tool("test", "-k", "flow and same_start_in_a_new_world"), {1}, "reason=failed"),
    (
        "test_flow_cursor_is_kept_when_a_screen_opens",
        [rep(FLOW_PY, old, old.replace("screen, 0", f"screen, {FLOW_OLD_CURSOR}")) for old in (FLOW_OPEN, FLOW_PUSH)],
        tool("test", "-k", "flow and opened_again_starts"), {1}, "reason=failed",
    ),
    ("test_flow_cursor_wraps_around", [rep(FLOW_PY, FLOW_MOVED, "    return (index + step) % count\n")], tool("test", "-k", "flow and stops_at_both_ends"), {1}, "passed=0 failed=6 "),
    # ポーズ中に、直前の出来事を渡し続ける（同じ音が、鳴り続ける）。視点を、走行を始めるたびに、設定の値へ戻す。
    ("test_flow_events_are_repeated_while_paused", [rep(FLOW_PY, FLOW_NO_EVENTS, FLOW_NO_EVENTS.split("\n")[1])], tool("test", "-k", "flow and events_are_empty"), {1}, "reason=failed"),
    ("test_flow_view_goes_back_with_a_new_race", [rep(FLOW_PY, FLOW_WAIT, FLOW_WAIT + "        self.viewpoint = VIEWS[0]\n")], tool("test", "-k", "flow and changes_the_viewpoint"), {1}, "reason=failed"),
    # 選んだ車、変速、アシストを、世界へ渡さない。
    ("test_flow_selected_car_is_not_used", [rep(FLOW_PY, FLOW_CHOSEN_CAR, "")], tool("test", "-k", "flow and every_selected_car"), {1}, "passed=3 failed=9 "),
    ("test_flow_selected_options_are_not_used", [FLOW_CHOICE_DROPPED], tool("test", "-k", "flow and same_start_in_a_new_world"), {1}, "reason=failed"),
    # 知らせが、タイトルに出ない（選択とリザルトには出る）。
    ("test_flow_notice_is_not_shown_on_the_title", [rep(FLOW_PY, FLOW_NOTICE, FLOW_NOTICE.replace("self._notice", '""'))], tool("test", "-k", "flow and notice_goes"), {1}, "reason=failed"),
    # 世界を進めなかった更新を、数えない（アプリは、これで音なしを決めるので、世界の無いタイトルで、音を作ろうとして、例外で止まる）。2度数える。
    # 決定を2度目に押さない台本で、選択の画面のまま終わる（世界が無い終わりを、合格にしない）。
    ("run_default_held_ticks_are_not_counted", [rep(FLOW_PY, FLOW_HELD, "")], RUN_DEFAULT, {1}, "reason=app_exit_code app_exit=1"),
    ("run_default_held_ticks_are_counted_twice", [rep(FLOW_PY, FLOW_HELD, FLOW_HELD.replace("+= 1", "+= 2"))], RUN_DEFAULT, {1}, "problems=1 failed=held_ticks"),
    (
        "run_default_ends_on_the_selection",
        [rep("tools/input_script_menu.json", '{"ticks": 3, "held": ["confirm"]},\n    {"ticks": 4}', '{"ticks": 3},\n    {"ticks": 4}')],
        RUN_DEFAULT, {1}, "failed=screen,held_ticks",
    ),
    # --- 画面を進める筋書き：run --scenario flow_drive、flow_menu（全体の検証の run-flow-drive、run-flow-menu。flow_replay は、下） ---
    ("control_run_flow_drive", [], RUN_FLOW_DRIVE, {0}, f"scenario=flow_drive start=chosen:shirogane/akane_short pack=none namespace=main save=file checks={CHECKS_FLOW_DRIVE} problems=0 fingerprint=skipped"),
    ("control_run_flow_menu", [], RUN_FLOW_MENU, {0}, f"scenario=flow_menu start=chosen:kazane/akane_short pack=none namespace=main save=file checks={CHECKS_FLOW_MENU} problems=0 fingerprint=skipped"),
    # アプリが、いまの世界の車を、場面に見せさせない。車を替えた回なので、前の車（既定の赤い車）のままの絵で落ちる。
    ("run_flow_drive_app_never_sets_the_car", list(APP_NEVER_SETS_THE_CAR), RUN_FLOW_DRIVE, {1}, "problems=2 failed=car_paint,scene_ids fingerprint=skipped"),
    # 選んだ車と、選んだアシストと変速を、世界へ渡さない（走りが違うので、鳴らす音の数も違う。下の件も同じ）。
    ("run_flow_drive_selected_car_is_dropped", [rep(FLOW_PY, FLOW_CHOSEN_CAR, "")], RUN_FLOW_DRIVE, {1}, "problems=4 failed=car_paint,sim,sim_ids,audio fingerprint=skipped"),
    ("run_flow_drive_selected_options_are_dropped", [FLOW_CHOICE_DROPPED], RUN_FLOW_DRIVE, {1}, "problems=5 failed=shifts,sim,sim_ids,audio,save_main fingerprint=skipped"),
    # RETURN TO TRACK が、車を戻さない：画面の状態が、世界の口を呼ばない。世界の口が、数えるだけで、車を動かさない（参照も同じ世界で作るので、
    # 下限の、横のずれだけが拾う）。
    ("run_flow_drive_return_is_not_called", [rep(FLOW_PY, FLOW_RETURN, "                pass\n")], RUN_FLOW_DRIVE, {1}, "problems=4 failed=recoveries,sim,audio,floor fingerprint=skipped"),
    ("run_flow_drive_return_does_not_move_the_car", [rep(SIM_PY, SIM_RETURN_PLACE, SIM_RETURN_PLACE.split("\n")[1] + "\n")], RUN_FLOW_DRIVE, {1}, "problems=1 failed=floor fingerprint=skipped"),
    # MT の「上げる」が、アプリで効かない：アプリが、押した瞬間を世界へ渡さない。操作補正が、指示を出さない（参照も同じ世界で作るので、数で拾う）。
    ("run_flow_drive_shift_up_does_not_reach_the_world", [NO_SHIFT_UP_IN_APP], RUN_FLOW_DRIVE, {1}, "problems=3 failed=shifts,sim,audio fingerprint=skipped"),
    ("run_flow_drive_shift_up_gives_no_order", [rep(CONTROLS_PY, "return SHIFT_UP if car.gear < spec.n_gears else SHIFT_NONE", "return SHIFT_NONE")], RUN_FLOW_DRIVE, {1}, "problems=1 failed=shifts fingerprint=skipped"),
    # 離すまで0が、アプリで効かない（決定の Z を押し続けている間も、進む）。
    ("run_flow_drive_held_throttle_goes_through", [rep(FLOW_PY, FLOW_WAIT, "        self._waiting = ()\n")], RUN_FLOW_DRIVE, {1}, "problems=2 failed=sim,audio fingerprint=skipped"),
    # ポーズが、世界を止めない。ブラウザ版の筋書き script でも落ちる（デスクトップ版も、参照も、同じ誤りなので、道具の側に書いた数で拾う）。
    # 止まるはずの間も加速するので、筋書きの終わりまでに、変速も1回起きる（グリップを上げてから。shifts）。
    ("run_flow_menu_world_moves_while_paused", [WORLD_MOVES_WHILE_PAUSED], RUN_FLOW_MENU, {1}, "problems=4 failed=sim_tick,shifts,sim,audio fingerprint=skipped"),
    ("web_script_world_moves_while_paused", [WORLD_MOVES_WHILE_PAUSED], WEB_SCRIPT, {1}, "problems=1 failed=script.end_sim_tick"),
    # 画面の進み方が違う：RESTART が、走行へ戻らない（ポーズのまま。後の操作が、別の画面で効く。終わりの画面は、走行に戻るので、止まった更新の数で拾う）。
    # 視点のボタンが、効かない。AGAIN が、前の走行の世界を使う誤りは、後の RESTART が新しい世界を作るので、この筋書きでは見えない（拾うのは、tests/test_flow.py）。
    ("run_flow_menu_restart_stays_in_the_pause", [rep(FLOW_PY, FLOW_RESTART, FLOW_RESTART + "                return\n")], RUN_FLOW_MENU, {1}, "failed=held_ticks,sim_tick,view,"),
    ("run_flow_menu_view_button_does_nothing", [rep(FLOW_PY, FLOW_VIEW_BUTTON, "            if False:\n")], RUN_FLOW_MENU, {1}, "failed=view,"),
    # ポーズから替えた操作設定が、いまの世界へ届かない（走りと、結果の start。画面と保存は、替わっている）。世界の側が、走らせ方だけを替えて、値を引き直さない
    # 誤りは、参照も同じ世界の口で作るので、ここでは見えない（拾うのは test_sim_set_options_keeps_the_old_values）。閉じた時に、保存しない。
    ("run_flow_menu_options_do_not_reach_the_world", [rep(FLOW_PY, FLOW_SWAP, "                pass\n")], RUN_FLOW_MENU, {1}, "problems=2 failed=sim,sim_ids fingerprint=skipped"),
    ("run_flow_menu_options_are_not_saved", [rep(FLOW_PY, FLOW_KEEPS, '        notice = ""\n')], RUN_FLOW_MENU, {1}, "problems=1 failed=save_main fingerprint=skipped"),
    # 閉じた時に、いまの視点を入れない。ファイルの名は合っていて、中身の値だけが違う（「ファイルがあれば合格」の道具では、この件だけが通ってしまう）。
    ("run_flow_menu_options_are_saved_without_the_view", [rep(FLOW_PY, FLOW_CLOSES, FLOW_CLOSES.replace(", view=self.viewpoint", ""))], RUN_FLOW_MENU, {1}, "problems=1 failed=save_main fingerprint=skipped"),
    # --- リプレイで終わる、画面を進める筋書き：run --scenario flow_replay（全体の検証の run-flow-replay） ---
    ("control_run_flow_replay", [], RUN_FLOW_REPLAY, {0}, f"{REPLAY_WORDS} scenario=flow_replay start=chosen:tsubame/akane_short pack=none namespace=main save=file checks={CHECKS_FLOW_REPLAY} problems=0 fingerprint=skipped"),
    # リプレイの絵を、走行の視点（後方追従）で描く。視点のボタンが、リプレイで効かない。前の世界の車（既定の車）を見せる（バンパーなので、色では見えず、場面の
    # id で落ちる。煙テストの replay は、始めの車のまま走るので、この誤りは見えない）。世界が無いので、3Dを描かない。
    ("run_flow_replay_is_drawn_from_the_viewpoint_of_the_race", [REPLAY_FROM_THE_VIEWPOINT], RUN_FLOW_REPLAY, {1}, "problems=4 failed=view,scene3d,mirror,car_paint fingerprint=skipped"),
    ("run_flow_replay_view_button_does_nothing", [rep(REPLAY_SCREEN_PY, '        elif action == "view":\n', '        elif action == "no such button":\n')], RUN_FLOW_REPLAY, {1}, "problems=5 failed=view,scene3d,mirror,car_paint,replay fingerprint=skipped"),
    ("run_flow_replay_app_never_sets_the_car", list(APP_NEVER_SETS_THE_CAR), RUN_FLOW_REPLAY, {1}, "problems=1 failed=scene_ids fingerprint=skipped"),
    ("run_flow_replay_is_not_drawn_without_a_world", [NO_3D_WITHOUT_A_WORLD], RUN_FLOW_REPLAY, {1}, f"problems={len(scene_reference.SCENE_CHECKS)} failed={','.join(scene_reference.SCENE_CHECKS)} fingerprint=skipped"),
    # 一時停止が効かない（再生の部品の誤り）。参照も、同じ部品で作るので、同じに誤る。筋書きが数で持つ、終わりの再生位置と、音を渡した更新の数で落ちる。
    ("run_flow_replay_does_not_pause", [rep(PLAYBACK_PY, "            self._paused = True\n            return\n", "            return\n")], RUN_FLOW_REPLAY, {1}, "problems=2 failed=replay,replay_ticks fingerprint=skipped"),
    # 再生が進まない。等速の再生で、音を渡さない。止まっている間も、音を渡し続ける。
    ("run_flow_replay_does_not_move_on", [rep(REPLAY_SCREEN_PY, REPLAY_STEPS, REPLAY_STEPS.split("\n")[0] + "\n")], RUN_FLOW_REPLAY, {1}, "problems=3 failed=replay,replay_ticks,audio fingerprint=skipped"),
    ("run_flow_replay_sound_is_not_passed", [rep(APP_PY, APP_ASKS_REPLAY, "            heard = None\n")], RUN_FLOW_REPLAY, {1}, "problems=2 failed=replay_ticks,audio fingerprint=skipped"),
    ("run_flow_replay_sound_goes_on_while_it_stands_still", [SOUND_OF_THE_REPLAY_GOES_ON], RUN_FLOW_REPLAY, {1}, "problems=2 failed=replay_ticks,audio fingerprint=skipped"),
    ("run_flow_menu_sound_of_the_replay_goes_on_in_the_menus", [SOUND_OF_THE_REPLAY_GOES_ON], RUN_FLOW_MENU, {1}, "problems=2 failed=replay_ticks,audio fingerprint=skipped"),
    # 対照：結果の値を、直前の走りから写す。この筋書きでは、開いている物と同じなので、通る（拾うのは test_options_app_copies_the_last_run_into_the_result）。
    ("control_run_flow_replay_passes_when_the_result_is_copied_from_the_last_run", [REPLAY_COPIED_FROM_THE_LAST_RUN], RUN_FLOW_REPLAY, {0}, f"{REPLAY_WORDS} scenario=flow_replay"),
    # 道具の側：下限を、結果の世界（リプレイで終わる回では null）で見ると、正しい走りでも落ちる。鍵の無い結果を、null と同じに見る。筋書きの数と照らさない。
    ("run_flow_replay_floor_is_read_from_the_result", [rep(RUN_TOOL_PY, 'last_run if end.sim is None else data.get("sim")', 'data.get("sim")')], RUN_FLOW_REPLAY, {1}, "problems=1 failed=floor fingerprint=skipped"),
    ("test_run_tool_a_missing_value_passes_as_null", [rep(RUN_TOOL_PY, "return name in data and json.dumps(data[name], sort_keys=True)", "return json.dumps(data.get(name), sort_keys=True)")], tool("test", "-k", "run_tool and ends_in_the_race"), {1}, "passed=0 failed=1 "),
    ("test_run_tool_numbers_of_the_replay_are_not_compared", [rep(RUN_TOOL_PY, RUN_REPLAY_NUMBERS, ",\n")], tool("test", "-k", "run_tool and numbers_of_the_scenario"), {1}, "passed=0 failed=1 "),
    ("test_scene_reference_ids_are_always_those_of_the_world", [rep(SCENE_REFERENCE_PY, 'for key in ("scene_stats", source))', 'for key in ("scene_stats", "start"))')], tool("test", "-k", "scene_reference and scene_ids"), {1}, "reason=failed"),
    # 筋書きの側：参照が、操作のメニューを開け閉めした更新でも、再生を進める。再生の音を、数えさせない。コース中央へ戻したことを、録る係へ伝えない。
    ("test_flow_scenarios_replay_moves_while_the_menu_opens", [rep(FLOW_SCENARIOS_PY, SCENARIO_MOVES, "        moves = True\n")], tool("test", "-k", "flow_scenarios_numbers"), {1}, "passed=2 failed=1 "),
    ("test_flow_scenarios_replays_are_not_heard", [rep(FLOW_SCENARIOS_PY, SCENARIO_HEARS, "            listener.skip(1)\n")], tool("test", "-k", "flow_scenarios and every_world"), {1}, "passed=1 failed=2 "),
    ("test_flow_scenarios_return_is_not_told_to_the_recorder", [rep(FLOW_SCENARIOS_PY, SCENARIO_RETURNS, "                    pass\n")], tool("test", "-k", "flow_scenarios and can_be_watched"), {1}, "passed=0 failed=1 "),
    # 筋書きの側：離すまで0の間を、参照へ入れない。戻す所と、差し替える所を、参照から抜く。どれも、画面の状態と照らすテストで拾う。
    ("test_flow_scenarios_reference_ignores_the_change", [rep(FLOW_SCENARIOS_PY, "                sim.set_options(scenario.end_start.options)\n", "                pass\n")], tool("test", "-k", "flow_scenarios_numbers"), {1}, "passed=2 failed=1 "),
    ("test_flow_scenarios_reference_ignores_the_let_go", [rep(FLOW_SCENARIOS_PY, "if tick < free else frame", "if False else frame")], tool("test", "-k", "flow_scenarios_numbers"), {1}, "reason=failed"),
    ("test_flow_scenarios_reference_ignores_the_return", [rep(FLOW_SCENARIOS_PY, "            sim.return_to_center()\n", "            pass\n")], tool("test", "-k", "flow_scenarios_numbers"), {1}, "reason=failed"),
    # 道具の側：変速の回数を見ない。操作補正が、上げる指示を出さない誤り（run_flow_drive_shift_up_gives_no_order）が、通ってしまう（参照も同じ誤りを写す）。
    (
        "control_run_flow_drive_without_the_numbers_misses_the_shift",
        [rep(CONTROLS_PY, "return SHIFT_UP if car.gear < spec.n_gears else SHIFT_NONE", "return SHIFT_NONE"), rep(RUN_TOOL_PY, "seen_sim.get(\"shifts\") == flow.shifts", "True")],
        RUN_FLOW_DRIVE, {0}, "run: OK driver=flip input=script",
    ),
    # 表示する時刻を、頭打ちにしない。無効の周を、有効として渡す。リザルトの周の番号が、いつも1から始まる。
    ("test_views_time_is_not_capped", [rep(VIEWS_PY, "min(value, TIME_MAX_MS)", "value")], tool("test", "-k", "views and widest_values"), {1}, "reason=failed"),
    ("test_views_void_lap_looks_valid", [rep(VIEWS_PY, "time_ms=_shown_time(time_ms), valid=valid)", "time_ms=_shown_time(time_ms), valid=True)")], tool("test", "-k", "views and marks_the_void"), {1}, "reason=failed"),
    ("test_views_result_laps_are_numbered_from_one", [rep(VIEWS_PY, VIEWS_FIRST_LAP, "    first = 1\n")], tool("test", "-k", "views and marks_the_void"), {1}, "reason=failed"),
    # --- HUDの値：test（世界から作る所と、画面の状態が持つ物。道具 run と巡回は、描いた矩形の画素までしか見ない） ---
    # コース略図：+z を下に描く（線も自車の点も、鏡写し）。自車の点だけ、上下が逆。
    (
        "test_views_course_map_draws_z_downwards", [rep(VIEWS_PY, "self._top = max(zs)", "self._top = min(zs)"), rep(VIEWS_PY, MAP_ROW, "round((z - self._top) * self._scale)")],
        tool("test", "-k", "views and turns_the_same_way"), {1}, "passed=0 failed=2 ",
    ),
    (
        "test_views_course_map_draws_only_the_car_upside_down",
        [rep(VIEWS_PY, "max(0, min(self.view.height - 1, row))", "self.view.height - 1 - max(0, min(self.view.height - 1, row))")],
        tool("test", "-k", "views and car_on_the_line"), {1}, "passed=0 failed=2 ",
    ),
    # 直線の途中の点を外すときに、折り返す所（同じ線の上を戻る、ヘアピンの先）も外す。
    ("test_views_course_map_drops_the_tip_of_a_hairpin", [rep(VIEWS_PY, " or dx * ahead_x + dy * ahead_y < 0:", ":")], tool("test", "-k", "views and middle_of_a_straight"), {1}, "reason=failed"),
    # 前周との差：引く向きが逆。無効の周も入れる。
    ("test_views_difference_has_the_wrong_sign", [rep(VIEWS_PY, "times[-1] - times[-2]", "times[-2] - times[-1]")], tool("test", "-k", "views and last_two_valid_laps"), {1}, "reason=failed"),
    ("test_views_difference_takes_the_void_laps", [rep(VIEWS_PY, "for time_ms, valid in history if valid]", "for time_ms, valid in history]")], tool("test", "-k", "views and last_two_valid_laps"), {1}, "reason=failed"),
    # 無効の周を終えたタイムが、有効な周と同じ黄色。終えた周のタイムが、いつまでも残る。ライン待ちに戻っても残る。コース中央へ戻しても残る。
    ("test_views_finished_void_lap_looks_valid", [rep(VIEWS_PY, "return TIME_DONE if finished.valid else TIME_VOID, ", "return TIME_DONE, ")], tool("test", "-k", "views and up_to_the_tick_179"), {1}, "passed=1 failed=1 "),
    ("test_views_finished_lap_stays_for_ever", [rep(VIEWS_PY, VIEWS_FINISHED, "    if finished is not None:\n")], tool("test", "-k", "views and up_to_the_tick_179"), {1}, "passed=0 failed=2 "),
    ("test_flow_finished_lap_stays_after_the_resync", [rep(FLOW_PY, FLOW_RESYNC, "")], tool("test", "-k", "flow and going_back_to_the_waiting"), {1}, "reason=failed"),
    ("test_flow_finished_lap_stays_after_the_return", [rep(FLOW_PY, FLOW_FORGET, "")], tool("test", "-k", "flow and forgets_the_finished_lap"), {1}, "passed=1 failed=1 "),
    # タコメーター：右端が、どの車でも同じ回転数（上限が違うのは、ツバメだけ）。上げられないギアでも、合図を出す。
    ("test_views_revs_have_the_same_limit_for_every_car", [rep(VIEWS_PY, "_rev(car.rpm, spec.redline_rpm)", "_rev(car.rpm, 7200.0)")], tool("test", "-k", "views and limit_of_each_car"), {1}, "passed=3 failed=1 "),
    ("test_views_shift_cue_in_the_top_gear", [rep(VIEWS_PY, "0 < car.gear < spec.n_gears and rev > rev_cue", "rev > rev_cue")], tool("test", "-k", "views and shift_cue_only"), {1}, "passed=0 failed=2 "),
    # 逆向きの知らせ：壁から後退で離れるだけで出る。向きの差を折り返さない（バックの直線は、コースの向きが ±π なので、後退で出る。スタートの直線では、通る）。
    # 逆を向いていれば、前へ滑っていても出る。ポーズ中も数える。60 tick目に出ない。
    ("test_flow_wrong_way_comes_on_in_reverse_gear", [rep(FLOW_PY, FLOW_BACKWARDS, "session.laps.progress < progress")], tool("test", "-k", "flow and backing_away"), {1}, "passed=0 failed=2 "),
    (
        "test_flow_wrong_way_does_not_wrap_the_angle", [rep(FLOW_PY, FLOW_BACKWARDS, FLOW_BACKWARDS.replace("cos(", "abs(").replace("< 0.0", "> 1.5708"))],
        tool("test", "-k", "flow and backing_away"), {1}, "passed=1 failed=1 ",
    ),
    ("test_flow_wrong_way_looks_at_the_heading_only", [rep(FLOW_PY, FLOW_BACKWARDS, FLOW_BACKWARDS.replace("session.laps.progress < progress and ", ""))], tool("test", "-k", "flow and distance_to_go_down"), {1}, "reason=failed"),
    ("test_flow_wrong_way_counts_under_the_pause", [rep(FLOW_PY, FLOW_HELD, FLOW_HELD + "        self._backwards += 1 if self._backwards else 0\n")], tool("test", "-k", "flow and keeps_its_count"), {1}, "reason=failed"),
    ("test_flow_wrong_way_comes_on_one_tick_late", [rep(FLOW_PY, "self._backwards >= WRONG_WAY_TICKS", "self._backwards > WRONG_WAY_TICKS")], tool("test", "-k", "flow and after_sixty_ticks"), {1}, "passed=0 failed=2 "),
    # 結果の start を、世界からでなく、渡された値から写す。正しく走っている間は、道具では見えない。守りのテスト（ソースを読む）で拾う。
    (
        "test_options_result_start_is_copied_from_the_given_value",
        [rep(APP_PY, MAKE_FLOW, MAKE_FLOW + "        self.start = start\n"), rep(APP_PY, REPORT_START, "self.start.as_value()")],
        tool("test", "-k", "options and reports_the_start"), {1}, "reason=failed",
    ),
    # 3Dの場面だけを、アプリの定数の車とコースで作る（渡された開始の指定を使わない）。場面のコースの id と、3Dの絵の、コースの画素が落ちる
    # （2つのコースは、スタート位置が違う。走る筋書きの回では、車が、アカネ・ショートのメッシュの外にいる）。
    ("run_scene_is_built_on_the_course_of_the_app", [SCENE_ON_THE_COURSE_OF_THE_APP], RUN, {1}, "problems=2 failed=scene3d,scene_ids not_yet="),
    ("run_drive_scene_is_built_on_the_course_of_the_app", [SCENE_ON_THE_COURSE_OF_THE_APP], RUN_DRIVE, {1}, "failed=scene3d,scene_ids not_yet="),
    ("test_render_scene_ignores_the_given_start", [SCENE_ON_THE_COURSE_OF_THE_APP], tool("test", "-k", "render and makes_one_scene"), {1}, "reason=failed"),
    # ブラウザ版の、外から渡す値の start を読まない（既定で始まる）。デスクトップ版の道具（run）は通る。
    ("web_script_given_start_is_not_read", [rep(BRIDGE_PY, BRIDGE_START, "    return Probe(ticks, warmup_ticks, parsed, trace_max, None)\n")], WEB_SCRIPT, {1}, "failed=script.sim_ids"),
    # ブラウザ版でだけ、アプリの既定のデジタルの組を、アナログの組にする。開始の指定を渡さない筋書き（storage_blocked）は、タイトルのまま終わり、世界を
    # 作らないので、通る。キーで走る筋書き（play）も、検証の口が無く、世界の値を読めないので、見ない。承知で残す穴：既定を作るのは、どちらの版でも、同じ
    # cp_core の関数（flow.py の default_start()）で、デスクトップ版の手順 run-default が見る（run_default_level_sets_are_swapped）。
    (
        "control_web_blocked_passes_when_the_default_levels_differ_only_in_browser",
        [rep(FLOW_PY, DEFAULT_LEVELS, DEFAULT_LEVELS + "    import sys\n\n    if sys.platform == 'emscripten':\n        digital = analog\n")],
        WEB_BLOCKED, {0}, "web_smoke: OK scenarios=1",
    ),
    # --- 操作補正の定義データ：段階、既定の段階、固定の値（読み込み検査） ---
    ("check_data_assist_levels_out_of_order", [rep(ASSISTS_JSON, ASSIST_LOCK_KA, "[1.25, 1.1, 1.2, 0.92, 0.85]")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_levels_are_all_the_same", [rep(ASSISTS_JSON, ASSIST_LOCK_KA, "[1.0, 1.0, 1.0, 1.0, 1.0]")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_four_levels", [rep(ASSISTS_JSON, ASSIST_LOCK_KA, "[1.25, 1.1, 1.0, 0.92]")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_counter_is_never_off", [rep(ASSISTS_JSON, '"gain": [0.0, ', '"gain": [0.5, ')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_time_is_too_short", [rep(ASSISTS_JSON, '"analog_full_s": [0.16, 0.12, 0.09, 0.07, 0.05]', '"analog_full_s": [0.16, 0.12, 0.09, 0.07, 0.01]')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_pair_is_upside_down", [rep(ASSISTS_JSON, '"slip_to": 1.05', '"slip_to": 0.5')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_lowered_target_is_above_the_full_one", [rep(ASSISTS_JSON, '"drive_target_low_rear": 0.3', '"drive_target_low_rear": 1.3')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_assist_preset_item_is_missing", [rep(ASSISTS_JSON, '"steer_curve": 4, ', "")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 項目をまたぐ検査を、表の定義につながない。鍵ごとの規則だけでは、段階の並びの誤りは通る（出荷するデータは、正しいので、check も通る）。
    ("test_data_assist_cross_check_is_not_connected", [rep(DATADEFS_PY, "ASSIST_FIELDS, controls.assist_problems)", "ASSIST_FIELDS)")], tool("test", "-k", "datadefs and real_table_definitions"), {1}, "reason=failed"),
    # 段階を引くときに、番号を1つずらす。アナログとデジタルの組を取り違える。
    ("test_controls_levels_are_off_by_one", [rep(CONTROLS_PY, "values[level - 1]", "values[level - 2]")], tool("test", "-k", "controls and resolve_picks"), {1}, "reason=failed"),
    ("test_controls_digital_values_come_from_the_analog_levels", [rep(CONTROLS_PY, "picked(options.digital_levels)", "picked(options.analog_levels)")], tool("test", "-k", "controls and resolve_picks"), {1}, "reason=failed"),
    # 上の2つは、指紋の写しとも違う（走りが変わる）。
    ("fingerprint_controls_levels_are_off_by_one", [rep(CONTROLS_PY, "values[level - 1]", "values[level - 2]")], FINGERPRINT, {1}, "failed=world"),
    # 右スティックで踏むときに、スティックの遊びを使わない。
    ("test_controls_r_stick_keeps_the_trigger_dead_zone", [rep(CONTROLS_PY, "stick_dead if options.pedals == PEDALS_R_STICK else pedal_dead", "pedal_dead")], tool("test", "-k", "controls and dead_zone"), {1}, "reason=failed"),
    # --- ペダルの割り当て：test ---
    # 右スティックの上下を取り違える。button のときも、トリガーを読む。直読みを、どの割り当てでも呼ぶ。
    ("test_input_pyxel_r_stick_is_upside_down", [rep(PYXEL_INPUT_PY, "_clamp(-stick / AXIS_MAX, 0.0, 1.0), _clamp(stick / AXIS_MAX, 0.0, 1.0)", "_clamp(stick / AXIS_MAX, 0.0, 1.0), _clamp(-stick / AXIS_MAX, 0.0, 1.0)")], tool("test", "-k", "input_pyxel and r_stick_up"), {1}, "reason=failed"),
    ("test_input_pyxel_button_still_reads_the_triggers", [rep(PYXEL_INPUT_PY, "        elif pedals == PEDALS_TRIGGER:\n", "        else:\n")], tool("test", "-k", "input_pyxel and only_its_own_axes"), {1}, "reason=failed"),
    ("test_input_pyxel_app_reads_the_browser_triggers_in_every_assignment", [rep(APP_PY, DIRECT_ONLY_FOR_TRIGGER, "        direct = self.triggers.read()\n")], tool("test", "-k", "input_pyxel and browser_triggers"), {1}, "reason=failed"),
    # --- 大きい字の表示：test、screen-check ---
    # HUDの速度の囲みを、横に広げて、道路の真ん中へ出す（はみ出しではないので、screen-check は通る）。
    ("test_screens_hud_spreads_over_the_road", [rep(SCREENS_PY, HUD_SPEED_PLACE, HUD_SPEED_PLACE.replace("232, 204, 86", "200, 204, 118"))], tool("test", "-k", "screens and leaves_the_middle"), {1}, "reason=failed"),
    # 大きい速度の数字を、2度並べる。極端な値（999999）のときだけ、囲みの外へ出る（ふつうの値の8787は、収まる）。
    ("screen_check_big_speed_leaves_its_box_only_when_extreme", [rep(SCREENS_PY, 'str(view.car.speed_kmh), SPEED_RIGHT', 'str(view.car.speed_kmh) * 2, SPEED_RIGHT')], SCREEN, {1}, "failed=debug/extreme kinds=out_of_box"),
    # 点の表の1つを、別の字と同じにする（6を8と読み違える）。無い字を、例外にせず、黙って飛ばす（描く口も、幅を引く口も）。
    ("test_digits_six_looks_like_eight", [rep(DIGITS_PY, '"6": ("###", "#..", ', '"6": ("###", "#.#", ')], tool("test", "-k", "digits and all_different"), {1}, "reason=failed"),
    (
        "test_digits_unknown_characters_are_skipped",
        [
            rep(DIGITS_PY, "    if strange:\n", "    if False:\n"), rep(DIGITS_PY, "GAP for char in text)", "GAP for char in text if char in GLYPHS)"),
            rep(DIGITS_PY, "    for char in text:\n", "    for char in (char for char in text if char in GLYPHS):\n"),
        ],
        tool("test", "-k", "digits and unknown_characters"), {1}, "passed=0 failed=5 ",
    ),
    # 時刻の : と . も、数字と同じ幅で並べる（字は合っているが、右にそろえた幅が、描いた幅と違う）。
    ("test_digits_every_character_is_three_dots_wide", [rep(DIGITS_PY, "WIDTHS = {char: len(rows[0]) ", "WIDTHS = {char: 3 ")], tool("test", "-k", "digits and width_that_was_drawn"), {1}, "reason=failed"),
    # HUDの値が、後退のギアを受けない。壁の筋書きの回だけが、後退に入ったtickの実描画で、例外になる（既定の run では、
    # 車が後退に入らないので、通る。壁の筋書きを、アプリに通す手順が要る理由）。
    (
        "run_wall_reverse_gear_breaks_the_hud", [rep(VIEWS_PY, VIEWS_GEAR_CHECK, VIEWS_GEAR_CHECK.replace("== 0", "< 1"))],
        RUN_WALL, {1}, "reason=app_exit_code",
    ),
    (
        "control_run_passes_when_reverse_gear_breaks_the_hud", [rep(VIEWS_PY, VIEWS_GEAR_CHECK, VIEWS_GEAR_CHECK.replace("== 0", "< 1"))],
        RUN, {0}, "run: OK driver=flip input=script",
    ),
    # --- 世界の要約の突き合わせ：web-smoke の筋書き script（デスクトップ版とブラウザ版。項目ごとの比べ方） ---
    # ブラウザ版でだけ、完全一致の項目（変速の回数）が、1つ違う。デスクトップ版のアプリとも、道具の参照とも合わない
    # （デスクトップ版の2回は、同じ値なので、sim_repeat は通る）。
    (
        "web_script_exact_field_differs_from_desktop", [rep(APP_PY, IN_UPDATE, IN_UPDATE + ONLY_ON_WEB + "            self.flow.session.shifts += 1\n")],
        WEB_SCRIPT, {1}, "problems=2 failed=script.sim,script.sim_reference",
    ),
    # ブラウザ版でだけ、許容差つきの項目（位置の x）が、2 mm違う（最後の更新の後に動かす）。許容差（量子化の刻みで±2）の内なので、通る。
    # 最後の1行の script_gap= に、差の最大（2）が出る。
    (
        "control_web_script_near_field_within_the_tolerance_passes",
        [rep(APP_PY, IN_UPDATE, IN_UPDATE + ONLY_ON_WEB_AT_THE_END + "            self.flow.session.car.x += 0.002\n")],
        WEB_SCRIPT, {0}, "script_gap=2 data_ms_min=",
    ),
    # 世界が、標準の乱数を読む。同じ台本でも、回すたびに、要約が変わる。デスクトップ版の2回の要約が違う（ブラウザ版とも、参照とも違う）。
    ("web_script_world_reads_the_standard_random", [rep(SIM_PY, SIM_TICK, SIM_READS_RANDOM)], WEB_SCRIPT, {1}, "failed=script.sim,script.sim_reference,script.sim_repeat"),
    # 項目ごとの比べ方の表から、要約の項目が1つ漏れる。見ずに通さない（回り切れない）。
    (
        "web_script_summary_field_without_a_compare_rule", [rep(SIM_PY, SIM_COMPARE_RULES, SIM_COMPARE_RULES.replace("SUMMARY_FIELDS}", "SUMMARY_FIELDS[:-1]}"))],
        WEB_SCRIPT, {2}, "incomplete=script.summary_field_without_rule",
    ),
    # --- この道具の、件の回し方（時間に頼る件は、1件ずつ。tests/test_selftest_tool.py） ---
    # 時間に頼る件の判定が、いつも「頼らない」と答える。ブラウザ版の煙テストや全体の検証が、並列に回ってしまう。
    ("test_selftest_timed_cases_are_not_told_apart", [rep(SELFTEST_PY, SELFTEST_IS_TIMED, "    return False\n")], TEST_SELFTEST_TOOL, {1}, "reason=failed"),
    # 全部のテストを回す件が、並列の組へ戻る（4件並ぶと、時間切れになる）。
    ("test_selftest_whole_test_runs_beside_the_others", [rep(SELFTEST_PY, SELFTEST_WHOLE_TEST, "")], TEST_SELFTEST_TOOL, {1}, "reason=failed"),
    # 時間に頼る件を、並列の件と一緒に、まとめて回す（1件ずつにしない）。
    ("test_selftest_timed_cases_run_in_the_pool", [rep(SELFTEST_PY, SELFTEST_SPLIT, "    return cases, []\n")], TEST_SELFTEST_TOOL, {1}, "reason=failed"),
    # 壊す所の文字列の定数と、同じ名の定数を、もう1つ足す（前の定数を使う件が、別の所を壊すか、壊す所を見つけられなくなる）。
    ("test_selftest_constant_assigned_twice", [app(SELFTEST_PY, '\nIN_UPDATE = "        pass\\n"\n')], TEST_SELFTEST_TOOL, {1}, "reason=failed"),
    # 絞る語（-k）を打ち間違えた件を足す（テストを1つも選べない。--plant-only は通る）。
    (
        "test_selftest_word_of_a_case_matches_no_test", [app(SELFTEST_PY, '\nCASES.append(("planted", [], tool("test", "-k", "test_sim and zz_no_such_name"), {1}, "reason=failed"))\n')],
        tool("test", "-k", "selftest_tool and word_of_a_test_name"), {1}, "passed=0 failed=1 ",
    ),
    # 期待と違った件の1行を、途中で切る（結果のファイルと、画面の行）。理由の語は、行の終わりにあるので、消える。
    (
        "test_selftest_missed_case_is_kept_without_its_reason", [rep(SELFTEST_PY, SELFTEST_KEPT_LINE, '        "last_line": line[:300],\n')],
        tool("test", "-k", "selftest_tool and whole_last_line"), {1}, "passed=0 failed=1 ",
    ),
    (
        "test_selftest_missed_case_is_shown_without_its_reason", [rep(SELFTEST_PY, SELFTEST_SHOWN_LINE, '    line = row["last_line"][:150]\n')],
        tool("test", "-k", "selftest_tool and whole_last_line"), {1}, "passed=0 failed=1 ",
    ),
    # 分けて回す口（--part）が、1番目を、並びの頭でなく、次の件から取る（全部の番号を回しても、頭の件が、どこにも入らない）。
    (
        "test_selftest_part_loses_cases", [rep(SELFTEST_PY, SELFTEST_PART, SELFTEST_PART.replace("[index - 1::count]", "[index::count]"))],
        tool("test", "-k", "selftest_tool and parts_together"), {1}, "passed=0 failed=1 ",
    ),
    # 外れた件の名の行を、出さない（出力を絞って見ると、どの件が外れたかが、残らない）。
    (
        "test_selftest_missed_cases_are_not_named", [rep(SELFTEST_PY, SELFTEST_MISSED, "    if False:\n")],
        tool("test", "-k", "selftest_tool and names_every_missed"), {1}, "passed=0 failed=1 ",
    ),
    # 壊す所が当たるかを見る形（--plant-only）。コードを、意味を変えずに書き直して、壊す所の文字を古くする。当たらない件は、この文字を使う
    # web_gate_gets_seconds と、この件の2つ（全部を並べる）。
    (
        "selftest_plant_only_finds_the_stale_cases", [rep(APP_PY, GATE_TIME, "        gate_ms = 1000.0 * time.perf_counter()\n")],
        PLANT_ONLY, {2}, " plant_errors=2",
    ),
    # 件ごとに、元へ戻さない。後の件の当たりが、前の件の壊し方に頼る。複製の全体を、始めと比べる所が拾う。
    ("selftest_plant_only_does_not_put_back", [rep(SELFTEST_PY, "        backup.restore()\n", "")], PLANT_ONLY, {2}, "reason=not_restored"),
    # --- 縦切りの描画（段0 区切り10の前半）：純Pythonの部品。test（狙ったテストに絞る） ---
    # カメラ。後方と前方を取り違える。
    ("test_camera_back_and_ahead_swapped", CAMERA_BACK_AND_AHEAD_SWAPPED, tool("test", "-k", "camera and chase"), {1}, "reason=failed"),
    # カメラ。向きの符号を逆にする（描画の試作の決まり。向きが増えると、右旋回）。向き0では同じ答えになるので、向きを振ったテストで拾う。
    (
        "test_camera_heading_grows_to_the_right", [rep(CAMERA_PY, VIEW_FORWARD, VIEW_FORWARD.replace("sin(ahead)", "-sin(ahead)"))],
        tool("test", "-k", "camera and chase"), {1}, "reason=failed",
    ),
    # 滑りに合わせるカメラ（DRIFT CAM）。回さない、逆へ回す、30度で止めない、バンパーでも回す、遅い車でも回す、後ろ向きで反対側へ跳ぶ、壁に当たると跳ぶ。
    # どれも、描き直しの絵と判定用の絵が同じになるので、道具は通る。テストで拾う。
    ("test_camera_drift_camera_does_not_turn", [rep(CAMERA_PY, VIEW_AHEAD, "    ahead = car.heading\n")], tool("test", "-k", "camera and view_turn_swings"), {1}, "passed=0 failed=4 "),
    (
        "test_camera_drift_camera_turns_the_other_way", [rep(CAMERA_PY, VIEW_AHEAD, VIEW_AHEAD.replace("car.heading + ", "car.heading - "))],
        tool("test", "-k", "camera and view_turn_swings"), {1}, "passed=0 failed=4 ",
    ),
    (
        "test_camera_drift_camera_turns_the_bumper_too", [rep(CAMERA_PY, VIEW_AHEAD, "    ahead = car.heading + car.view_turn\n")],
        tool("test", "-k", "camera and view_turn_swings"), {1}, "passed=0 failed=4 ",
    ),
    ("test_camera_drift_camera_has_no_limit", [rep(CAMERA_PY, SLIP_TURN, "    turn = abs(slip)\n")], tool("test", "-k", "camera and slip_turn"), {1}, "reason=failed"),
    (
        "test_camera_drift_camera_jumps_when_the_car_goes_backwards", [rep(CAMERA_PY, SLIP_TURN, "    turn = min(abs(slip), spec.slip_max)\n")],
        tool("test", "-k", "camera and never_jumps"), {1}, "passed=0 failed=1 ",
    ),
    ("test_camera_drift_camera_turns_a_slow_car", [rep(CAMERA_PY, SLIP_FADE, "1.0")], tool("test", "-k", "camera and waits_for_speed"), {1}, "passed=0 failed=1 "),
    (
        "test_camera_drift_camera_jumps_at_the_wall", [rep(CAMERA_PY, SLIP_STEP, "slip_turn(spec, vx, vy) - turn")],
        tool("test", "-k", "camera and follow_slip"), {1}, "passed=0 failed=1 ",
    ),
    # 画面の状態と、アプリ。角を動かさない、設定を見ない、車を置き直しても残る、アプリが渡さない。
    ("test_flow_drift_camera_never_moves", [rep(FLOW_PY, FLOW_FOLLOWS_SLIP, "")], tool("test", "-k", "flow_the_camera_turns or flow_the_drift_camera"), {1}, "passed=0 failed=2 "),
    ("test_flow_drift_camera_ignores_the_setting", [rep(FLOW_PY, FLOW_VIEW_TURN, "        return turn\n")], tool("test", "-k", "flow_the_drift_camera"), {1}, "passed=0 failed=1 "),
    (
        "test_flow_drift_camera_stays_turned_after_the_car_is_put_back", [rep(FLOW_PY, FLOW_FORGETS, FLOW_FORGETS.replace(", self._turn = None, 0, 0.0", " = None, 0"))],
        tool("test", "-k", "flow_the_camera_is_straight_again"), {1}, "passed=0 failed=2 ",
    ),
    # 映すものへ、回す角を渡さない（設定が効かない。道具では見えない）。アプリが、受けた値の1つだけを、差し替える（同じく、見えない）。
    (
        "test_shown_in_the_race_loses_the_turn_of_the_camera", [rep(FLOW_PY, FLOW_SHOWS_THE_RACE, FLOW_SHOWS_THE_RACE.replace("self.view_turn", "0.0"))],
        tool("test", "-k", "shown_in_the_race"), {1}, "passed=0 failed=1 ",
    ),
    (
        "test_render_app_changes_a_part_of_what_is_shown", [rep(APP_PY, APP_TAKES_SHOWN, APP_TAKES_SHOWN.replace("shown())", "shown() and self.flow.shown()._replace(view=\"chase\"))"))],
        tool("test", "-k", "render_app_takes_every_value"), {1}, "passed=0 failed=1 ",
    ),
    # 前にお渡ししたHTMLの設定を、読めない値として退避する（移行を書き忘れる）。
    (
        "test_settings_of_the_html_before_are_thrown_away", [rep(PROFILE_PY, SETTINGS_KEY_LINE, 'SETTINGS = SavedKey("settings", 2, Settings)')],
        tool("test", "-k", "profile and handed_over_before"), {1}, "passed=0 failed=1 ",
    ),
    # 読み込み検査が、いっぱいに回す速さと、回し始める速さの逆転を通す。
    (
        "check_data_camera_drift_camera_is_full_before_it_starts", [rep(CAMERAS_JSON, '"slip_max_deg": 30.0,\n      "slip_from_m_s": 3.0,', '"slip_max_deg": 30.0,\n      "slip_from_m_s": 9.0,')],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    # バンパーに、路面の前後の傾きを足さない。傾きの符号が逆（上りで、カメラが、路面へ下を向く）。傾きは小さいので、道具は通る。テストで拾う。
    ("test_camera_bumper_ignores_the_slope", [rep(CAMERA_PY, VIEW_CLIMB, "    climb = 0.0\n")], tool("test", "-k", "camera and bumper"), {1}, "reason=failed"),
    ("test_camera_bumper_slope_sign_flipped", [rep(CAMERA_PY, VIEW_CLIMB, VIEW_CLIMB.replace("tan(", "-tan("))], tool("test", "-k", "camera and bumper"), {1}, "reason=failed"),
    # バンパーの、手前の切り取り面を、設計の値（0.3）へ戻す。T4の外の壁に正面から当たると、壁が消えて、コースの外が見える。
    ("test_camera_bumper_near_plane_cuts_the_wall", [rep(CAMERAS_JSON, '"near_m": 0.15', '"near_m": 0.3')], tool("test", "-k", "camera and head_on"), {1}, "reason=failed"),
    # 景観物が車を隠すかの判定に、車の半幅を足さない（車の片側を隠す柱が、残る）。
    ("test_camera_blocks_only_the_middle_of_the_car", [rep(CAMERA_PY, BLOCKS_NEAR, BLOCKS_NEAR.replace(" + half_width", ""))], tool("test", "-k", "camera and blocks"), {1}, "reason=failed"),
    # 読み込み検査が、注視点が目より前にあることを見ない（後ろ向きのカメラを、通す）。
    (
        "test_data_camera_check_is_not_called", [rep(DATADEFS_PY, CAMERA_CHECK, "TableDef(ONE_TABLE, CAMERA_FIELDS)")],
        tool("test", "-k", "datadefs and broken_shipped"), {1}, "reason=failed",
    ),
    # 判定用の柱。左と右を取り違える（柱の位置の計算に、右旋回が正の決まりが混ざる。3つの誤りが打ち消し合うと、鏡写しの絵が通る）。
    (
        "test_camera_pillars_on_the_wrong_sides", [rep(CAMERA_PY, PILLAR_LEFT_SIDE, PILLAR_LEFT_SIDE.replace("-fz * PILLAR_SIDE_M, fx", "fz * PILLAR_SIDE_M, -fx"))],
        tool("test", "-k", "camera and pillar"), {1}, "reason=failed",
    ),
    # 見えるかの判定を、逆にする（前の塊を隠し、後ろの塊を見せる）。
    ("test_camera_hides_the_chunks_ahead", [rep(CAMERA_PY, CHUNK_AHEAD, CHUNK_AHEAD.replace("<= -radius", ">= -radius"))], tool("test", "-k", "camera and chunk"), {1}, "reason=failed"),
    # 左右の外を、隠しすぎる（横の画角に、縦の画角を使う。画面の端の塊が、欠ける）。三角形は減るので、道具は通る。隠した塊の点を投影するテストで拾う。
    (
        "test_camera_hides_too_much_at_the_sides", [rep(CAMERA_PY, CHUNK_HALF_WIDE, CHUNK_HALF_WIDE.replace(" * aspect", ""))],
        tool("test", "-k", "camera and no_hidden_chunk"), {1}, "reason=failed",
    ),
    # 左右の外を、隠さない。絵は同じ。1周 × 向き8通りの、三角形の数の線で拾う。
    (
        "test_camera_does_not_hide_the_sides", [rep(CAMERA_PY, CHUNK_STEEP, "    if True:\n")],
        tool("test", "-k", "render and under_the_line"), {1}, "reason=failed",
    ),
    # 路面の高さを、カメラだけに足し忘れる（坂の上で、カメラが、路面の下へ潜る）。
    (
        "test_camera_forgets_the_height_of_the_road",
        [rep(CAMERA_PY, VIEW_EYE, VIEW_EYE.replace("car.y + ", "")), rep(CAMERA_PY, VIEW_TARGET, VIEW_TARGET.replace("car.y + ", ""))],
        tool("test", "-k", "camera and rides_on_the_height"), {1}, "reason=failed",
    ),
    # 世界から車の姿勢を作る所が、路面の高さを写さない。巡回の口（コースの表から作る）だけが、正しい高さになる。
    (
        "test_camera_car_pose_of_the_world_has_no_height", [rep(CAMERA_PY, CAR_POSE_OF, CAR_POSE_OF.replace("sim.height", "0.0"))],
        tool("test", "-k", "camera and pose_of_a_world"), {1}, "reason=failed",
    ),
    # 背景を、逆へ流す（向きが増えると、絵が左へ流れる）。
    (
        "test_camera_backdrop_flows_the_other_way", [rep(CAMERA_PY, BACKDROP_SHIFT, BACKDROP_SHIFT.replace("heading / TWO_PI", "-heading / TWO_PI"))],
        tool("test", "-k", "camera and backdrop"), {1}, "reason=failed",
    ),
    # コースのメッシュ。路面の面の向きを、逆にする（下を向く。裏の面を捨てる設定で、路面が描かれなくなる）。
    (
        "test_track_mesh_road_faces_down", [rep(TRACK_PY, MESH_ROAD_QUAD, MESH_ROAD_QUAD.replace("quad(a, a + 1, b + 1, b)", "quad(a, b, b + 1, a + 1)"))],
        tool("test", "-k", "track_mesh"), {1}, "reason=failed",
    ),
    # 壁の面の向きを、逆にする（コースの外を向く。コースの側からは、見えなくなる）。
    (
        "test_track_mesh_walls_face_away_from_the_track",
        [rep(TRACK_PY, MESH_WALL_QUADS, MESH_WALL_QUADS.replace("quad(a, b, b + 1, a + 1) + quad(a + 2, a + 3, b + 3, b + 2)", "quad(a, a + 1, b + 1, b) + quad(a + 2, b + 2, b + 3, a + 3)"))],
        tool("test", "-k", "track_mesh"), {1}, "reason=failed",
    ),
    # 1周の継ぎ目を、つながない（最後の断面が、頭の断面へ戻らない）。
    (
        "test_track_mesh_seam_is_left_open", [rep(TRACK_PY, MESH_SEAM, MESH_SEAM.replace("k % count", "min(k, count - 1)"))],
        tool("test", "-k", "track_mesh"), {1}, "reason=failed",
    ),
    # 路面の高さを、コースだけに足し忘れる（平らなまま。車とカメラだけが、上がる）。
    (
        "test_track_mesh_is_flat", [rep(TRACK_PY, MESH_POINT, MESH_POINT.replace("self.y + lateral * self.bank + lift_m", "lift_m"))],
        tool("test", "-k", "track_mesh and and_the_height"), {1}, "reason=failed",
    ),
    # 遠い地面の板の高さを、中心線だけから決める（バンクの低い側を見ない）。T9の右の舗装と路肩が、板の下に沈む。
    (
        "test_track_mesh_ground_plate_is_too_high", [rep(TRACK_PY, MESH_GROUND_LOW, "min(row.y for row in rows)")],
        tool("test", "-k", "track_mesh and ground_plate"), {1}, "reason=failed",
    ),
    # 法面を作らない（高さのある所で、壁の下が浮いて見える）。
    (
        "test_track_mesh_has_no_slopes", [rep(TRACK_PY, MESH_SLOPE_PART, ",\n")],
        tool("test", "-k", "track_mesh and slopes_run"), {1}, "reason=failed",
    ),
    # 継ぎ目とスタート線を、照会の高さから浮かせる（路面のメッシュの面からでなく）。バンクが急に変わる所で、片側が沈む。
    (
        "test_track_mesh_bars_follow_the_query_height", [rep(TRACK_PY, MESH_BAR_BED, "                bed = row\n")],
        tool("test", "-k", "track_mesh and bars_float"), {1}, "reason=failed",
    ),
    # 遠い版の断面に、塊の終わりを入れない（隣の塊との間に、すき間が開く）。
    (
        "test_track_mesh_far_version_misses_the_end", [rep(TRACK_PY, MESH_FAR_ENDS, MESH_FAR_ENDS.replace("(first, last)", "(first,)"))],
        tool("test", "-k", "track_mesh and share_the_outline"), {1}, "reason=failed",
    ),
    # 遠い版の壁の色を、4 m ずらす（版が替わる瞬間に、壁の縞が動く）。
    (
        "test_track_mesh_far_walls_shift_the_stripes", [rep(TRACK_PY, MESH_FAR_WALL, MESH_FAR_WALL.replace("0.5 * (a + b) * spacing", "(0.5 * (a + b) * spacing + 4.0)"))],
        tool("test", "-k", "track_mesh and same_colour"), {1}, "reason=failed",
    ),
    # 遠い版の断面の間隔が、近い版の整数倍かを、見ない。
    (
        "test_track_mesh_far_step_is_not_checked", [rep(TRACK_PY, MESH_FAR_STEP_CHECK, "    if False:\n")],
        tool("test", "-k", "datadefs and broken_shipped_data and far"), {1}, "reason=failed",
    ),
    # 芝の帯が終わる所で、幅が無い断面の2点を使う三角形も作る（つぶれた三角形になる）。
    (
        "test_track_mesh_flat_triangle_where_the_grass_ends", [rep(TRACK_PY, MESH_BAND, "    return near, far\n")],
        tool("test", "-k", "track_mesh and grass_ends"), {1}, "reason=failed",
    ),
    # グラベルを描かない（壁まで芝の色）。描いた色と、車が踏む路面の種類が、食い違う。
    (
        "test_track_mesh_gravel_is_painted_as_grass", [rep(TRACK_PY, MESH_BAND_ENDS, "        return kerb, wall, wall\n")],
        tool("test", "-k", "track_mesh and surface_the_car_feels"), {1}, "reason=failed",
    ),
    # 縁石と壁の色を、コースに沿った距離でなく、断面の番号で決める（断面の間隔を変えると、模様が変わる）。
    (
        "test_track_mesh_stripes_follow_the_segment_number", [rep(TRACK_PY, MESH_STRIPES, "        stripes = [(k % 2, k // 2 % 2) for k in range(count)]\n")],
        tool("test", "-k", "track_mesh and stripes_change"), {1}, "passed=0 failed=2 ",
    ),
    # 壁の縞に、縁石の長さ（4 m）を使う（項目の wall_stripe_m が、効かない）。
    (
        "test_track_mesh_walls_take_the_stripe_of_the_kerbs", [rep(TRACK_PY, MESH_STRIPES, MESH_STRIPES.replace("self.mesh_wall_stripe", "self.mesh_kerb_stripe"))],
        tool("test", "-k", "track_mesh and stripes_change"), {1}, "passed=1 failed=1 ",
    ),
    # スタート線を、表の頭に置く（ラインの所でなく。アカネ・ショートのラインは表の頭なので、仮の周回路で落ちる）。
    (
        "test_track_mesh_start_line_is_not_on_the_line", [rep(TRACK_PY, MESH_START_LINE_AT, MESH_START_LINE_AT.replace("self.line_s", "0.0"))],
        tool("test", "-k", "track_mesh and start_line_lies"), {1}, "reason=failed",
    ),
    # 路面の継ぎ目を、半分ずらさない（1本が、スタート線の真下に重なる）。
    (
        "test_track_mesh_a_seam_lies_under_the_start_line", [rep(TRACK_PY, MESH_SEAMS_AT, MESH_SEAMS_AT.replace("(k + 0.5)", "k"))],
        tool("test", "-k", "track_mesh and seams_cross"), {1}, "reason=failed",
    ),
    # 路面の印：遠い版にも置く（遠くで、ちらつく）。浮かせない（路面と同じ高さで競り合い、バンクの変わる所では沈む）。間隔を半分にする（速いと、逆に流れて
    # 見える）。外側の列を、半分ずらさない（4本が横に並ぶ）。
    (
        "test_track_mesh_marks_in_the_far_version", [rep(TRACK_PY, MESH_FAR_LINE, "            far += tuple(part for part in (mark, line) if part.triangles)\n")],
        tool("test", "-k", "track_mesh and no_seams_or_marks"), {1}, "reason=failed",
    ),
    (
        "test_track_mesh_marks_do_not_float", [rep(TRACK_PY, MESH_BAR_LIFT, "length_m, 0.0 if name == MESH_MARK else MESH_SEAM_LIFT_M, rows, spacing)")],
        tool("test", "-k", "track_mesh and bars_float"), {1}, "reason=failed",
    ),
    (
        "test_track_mesh_marks_are_too_close", [rep(AKANE_JSON, '"mark_gap_m": 8.0', '"mark_gap_m": 4.0')],
        tool("test", "-k", "track_mesh and run_backwards"), {1}, "reason=failed",
    ),
    (
        "test_track_mesh_outer_marks_are_not_shifted", [rep(TRACK_PY, MESH_MARK_ROWS, MESH_MARK_ROWS.replace("0.75", "0.25"))],
        tool("test", "-k", "track_mesh and two_rows"), {1}, "reason=failed",
    ),
    # 印の寸法の検査をしない：間隔より長い印（1本の線につながる）、白線に掛かる印。
    # 壊した場合の名（tests/test_datadefs.py の BROKEN の鍵）には、空白が入る。語は、空白をまたがずに並べる。
    ("test_track_mesh_long_marks_are_let_through", [rep(TRACK_PY, MESH_MARK_SHORT, "    if False:\n")], tool("test", "-k", "datadefs and broken_shipped_data and marks and gap"), {1}, "passed=0 failed=1 "),
    ("test_track_mesh_marks_over_the_line_are_let_through", [rep(TRACK_PY, MESH_MARK_REACH, "        if False:\n")], tool("test", "-k", "datadefs and broken_shipped_data and marks and white"), {1}, "passed=0 failed=1 "),
    # 箱の面を1つ、内向きにする（車のミラーと、羽根の支柱の、前の面。ゲートの柱と梁も）。
    ("test_mesh_box_face_points_inwards", [rep(MESH_PY, BOX_FIRST_FACE, "BOX_FACES = ((1, 5, 6, 2), ")], tool("test", "-k", "test_mesh or car_shape"), {1}, "reason=failed"),
    # 判定用の、模型の右の印を、左（−Z）に置く（模型の座標を、ロジックの座標と取り違える。+z が左）。
    ("test_car_shape_right_mark_on_the_left", [rep(CAR_SHAPE_PY, MARK_RIGHT_CENTER, "MARK_RIGHT: (0.0, 1.0, -1.5)")], tool("test", "-k", "car_shape and marks"), {1}, "reason=failed"),
    # 車の形の、前の左右の車輪を、取り違える。
    (
        "test_car_shape_front_wheels_on_the_wrong_sides",
        [rep(CAR_SHAPE_PY, FRONT_WHEELS, FRONT_WHEELS.replace("radius, -half_track), \"front_right\": (front_x, radius, half_track)", "radius, half_track), \"front_right\": (front_x, radius, -half_track)"))],
        tool("test", "-k", "car_shape and wheels"), {1}, "reason=failed",
    ),
    # 前後の蓋を、内向きにする（裏の面は捨てるので、前後から、車の中が見える）。床を作らない。右の側面の対角線を、左と鏡写しにしない（陰影が、左右で違う）。
    ("test_car_shape_caps_face_inwards", [rep(CAR_SHAPE_PY, CAR_CAP_FORWARD, CAR_CAP_FORWARD.replace("if forward", "if not forward"))], tool("test", "-k", "car_shape and outwards"), {1}, "reason=failed"),
    ("test_car_shape_has_no_floor", [rep(CAR_SHAPE_PY, CAR_FLOOR, "")], tool("test", "-k", "car_shape and no_holes"), {1}, "reason=failed"),
    (
        "test_car_shape_sides_are_split_the_same_way", [rep(CAR_SHAPE_PY, CAR_MIRRORED_SPLIT, "                faces.quad(face, behind[k], behind[k + 1], ahead[k + 1], ahead[k])\n")],
        tool("test", "-k", "car_shape and left_and_on_the_right"), {1}, "reason=failed",
    ),
    # 車輪が車体に埋まる断面を、検査が通す。
    ("test_car_shape_buried_wheels_are_let_through", [rep(CAR_SHAPE_PY, CAR_BURIES, "            if False:\n")], tool("test", "-k", "car_shape and buries"), {1}, "reason=failed"),
    # 世界から作る見た目の値：ランプがいつも点いている、いつも消えている、回転が逆、揺れの前後が逆、左右が逆。絵の判定には出ない（描き直しも、同じ値で描く）。
    ("test_car_look_lamps_are_always_on", [rep(CAR_SHAPE_PY, CAR_LAMP, "brake=True")], tool("test", "-k", "car_look and lamps"), {1}, "reason=failed"),
    ("test_car_look_lamps_are_always_off", [rep(CAR_SHAPE_PY, CAR_LAMP, "brake=False")], tool("test", "-k", "car_look and lamps"), {1}, "reason=failed"),
    ("test_car_look_wheels_spin_backwards", [rep(CAR_SHAPE_PY, CAR_SPIN, CAR_SPIN.replace("(rolled", "(-rolled"))], tool("test", "-k", "car_look and spin_follows"), {1}, "reason=failed"),
    ("test_car_look_nose_rises_under_braking", [rep(CAR_SHAPE_PY, CAR_SWAY_PITCH, CAR_SWAY_PITCH.replace("(sway", "(-sway"))], tool("test", "-k", "car_look and sinks_the_nose"), {1}, "reason=failed"),
    ("test_car_look_leans_into_the_turn", [rep(CAR_SHAPE_PY, CAR_SWAY_ROLL, CAR_SWAY_ROLL.replace("(sway", "(-sway"))], tool("test", "-k", "car_look and leans_out"), {1}, "reason=failed"),
    # 読み込み検査が、車の形の、寸法の矛盾の検査を呼ばない。
    ("test_data_car_shape_check_is_not_called", [rep(DATADEFS_PY, CAR_CHECKS, CAR_CHECKS.replace(" + car_shape.shape_problems(entry)", ""))], tool("test", "-k", "datadefs and broken_shipped"), {1}, "reason=failed"),
    # 処理時間の輪が、区間が0のとき（始まりの時刻が、全部同じ）に、0で割る。
    ("test_perf_ring_divides_by_a_span_of_zero", [rep(PERF_PY, RING_RATE, "        return (self.count - 1) / span_s\n")], tool("test", "-k", "perf and ring"), {1}, "reason=failed"),
    # 表示の桁を超えた値を、頭打ちにしない。
    ("test_flow_value_beyond_the_digits_is_not_capped", [rep(VIEWS_PY, CAP_TENTHS, "")], tool("test", "-k", "flow and capped"), {1}, "reason=failed"),
    # 3Dの絵の判定。柱と印が、どちらの側に写っていても、通す（鏡写しの絵が、通る）。
    ("test_scene_mirror_passes_on_either_side", [rep(SCENE_REFERENCE_PY, PROBE_PLACED, "        placed = True\n")], tool("test", "-k", "scene_reference"), {1}, "reason=failed"),
    # 空の画素の下限を、見ない（背景を写していない絵が、通る）。
    ("test_scene_sky_floor_is_not_checked", [rep(SCENE_REFERENCE_PY, SKY_FLOOR, "    return _count(sky), ")], tool("test", "-k", "scene_reference"), {1}, "reason=failed"),
    # 読み戻したパレットを、定義データの色と照らさない（パレットを当てていない絵が、通る）。
    ("test_scene_palette_is_not_compared", [rep(SCENE_REFERENCE_PY, PALETTE_SAME, "    ok = listed\n")], tool("test", "-k", "scene_reference"), {1}, "reason=failed"),
    # --- 縦切りの描画の定義データ：check --only data（出荷するデータを、1か所ずつ壊す。調べた組は2つのまま） ---
    # パレットの色の数が、31個。
    ("check_data_palette_has_31_colors", [rep(PALETTES_JSON, PALETTE_LAST_COLOR, "\n")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # パレットの色が、24ビットを超える。
    ("check_data_palette_color_beyond_24_bits", [rep(PALETTES_JSON, PALETTE_WHITE, "16777216")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_palettes_file_deleted", [rm(PALETTES_JSON)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # カメラの、手前の切り取り面が、1.0 を超える（足元が欠ける）。
    ("check_data_camera_near_plane_too_far", [rep(CAMERAS_JSON, '"fov_deg": 58.0,\n      "near_m": 0.3', '"fov_deg": 58.0,\n      "near_m": 3.0')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # バンパーの注視点が、目（車の前方1.6 m）より手前（カメラが、後ろを向く）。
    ("check_data_camera_looks_backwards", [rep(CAMERAS_JSON, BUMPER_LOOK_AHEAD, '"look_ahead_m": 1.0')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_cameras_file_deleted", [rm(CAMERAS_JSON)], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 車の形の、寸法の矛盾。断面の並びが前後する。半幅が、試作の幅のままで、車輪が車体に埋まる。全高が、屋根と違う。羽根の付く車で、三角形が270を超える。
    # 車体の色が、灯火の色（決めた役割の外）。
    ("check_data_car_shape_sections_out_of_order", [rep(CARS_JSON, KAZANE_ROOF_SECTION, KAZANE_ROOF_SECTION.replace("0.05", "0.9"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shape_buries_the_wheels", [rep(CARS_JSON, KAZANE_ROOF_SECTION, KAZANE_ROOF_SECTION.replace("0.805", "0.86"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shape_height_is_not_the_roof", [rep(CARS_JSON, KAZANE_HEIGHT, KAZANE_HEIGHT.replace("1.24", "1.3"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shape_has_too_many_triangles", [rep(CARS_JSON, SHIROGANE_REAR_ROOF_SECTION, SHIROGANE_REAR_ROOF_SECTION.replace("0.84", "0.83"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shape_painted_like_a_lamp", [rep(CARS_JSON, KAZANE_PAINT, '"paint": "brake_lamp"')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # コースの、メッシュの寸法が無い。出荷するデータのコースと、試験用データのコース（項目ごと差し替える重ね方なので、足りない鍵は、問題になる）。
    ("check_data_track_mesh_left_out", [rep(LOOP_JSON, LOOP_MESH, "")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 遠い版の断面の間隔が、近い版の間隔（4 m）の、整数倍でない。
    (
        "check_data_track_mesh_far_step_is_not_a_multiple", [rep(LOOP_JSON, LOOP_MESH, LOOP_MESH.replace('"far_step_m": 8.0', '"far_step_m": 6.0'))],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    # 路面の印が、間隔と同じ長さ。白線に掛かる。上げ時の合図が、ATが上げる回転数より後（0より大きく、1以下）。
    ("check_data_track_mesh_marks_as_long_as_the_gap", [rep(LOOP_JSON, LOOP_MESH, LOOP_MESH.replace('"mark_m": 2.4', '"mark_m": 8.0'))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_track_mesh_marks_over_the_white_line", [rep(LOOP_JSON, LOOP_MESH, LOOP_MESH.replace("[0.17, 0.55]", "[0.17, 0.97]"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_car_shift_cue_after_the_shift", [rep(CARS_JSON, KAZANE_SHIFT, KAZANE_SHIFT.replace("0.93", "1.05"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # 景観物が、自分の道の壁の内にある。向かいの道（ヘアピンの反対側）の上にある。
    ("check_data_track_scenery_inside_the_walls", [rep(AKANE_JSON, AKANE_TREE, AKANE_TREE.replace("16.0", "9.0"))], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    (
        "check_data_track_scenery_on_the_road_across", [rep(AKANE_JSON, AKANE_TREE, AKANE_TREE.replace("1735.0", "560.0").replace("16.0", "-19.25"))],
        CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data",
    ),
    # 背景の山並みの、波の数が、整数でない（1周で、継ぎ目がつながらない）。
    ("check_data_palette_ridge_with_half_a_wave", [rep(PALETTES_JSON, BACKDROP_WAVES, '"waves": 3.5, ')], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_test_pack_track_leaves_the_mesh_out", [rep(PACK_LOOP_JSON, LOOP_MESH, "")], CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    # パレットの色の数が違えば、起動時にも、例外で止まる。出荷物にも、パレットのファイルが要る。
    ("run_data_palette_has_31_colors", [rep(PALETTES_JSON, PALETTE_LAST_COLOR, "\n")], RUN, {1}, "reason=app_exit_code"),
    ("export_data_palettes_file_deleted", [rm(PALETTES_JSON)], EXPORT, {1}, "failed=missing"),
    # --- 作業の補助：夕方のパレットを、試作の昼の32色から作る（tools/claude/make_palette.py） ---
    ("control_make_palette_check", [], MAKE_PALETTE_CHECK, {0}, "make_palette: OK palette=evening colors=32 unshaded=2 same=yes"),
    # 色を1つ、手で変えた（白）。式から作った色と違う。読み込み検査は、通る（32個の、範囲の内の整数）。
    ("make_palette_color_changed_by_hand", [rep(PALETTES_JSON, PALETTE_WHITE, "15848640")], MAKE_PALETTE_CHECK, {1}, "same=no"),
    ("control_check_data_passes_with_a_palette_color_changed_by_hand", [rep(PALETTES_JSON, PALETTE_WHITE, "15848640")], CHECK_DATA, {0}, "check: OK data=2 problems=0"),
    # 陰影で暗くしない色の番号を、手で変えた（ブレーキランプを外す）。
    ("make_palette_unshaded_changed_by_hand", [rep(PALETTES_JSON, PALETTE_UNSHADED, '"unshaded": [15]')], MAKE_PALETTE_CHECK, {1}, "same=no"),
    # パレットのファイルが無い。照らせない（合格にしない）。
    ("make_palette_file_deleted", [rm(PALETTES_JSON)], MAKE_PALETTE_CHECK, {2}, "reason=cannot_read"),
    # --- 縦切りの描画（段0 区切り10の後半）：run（アプリが、結果を書く直前に、判定用の実描画で数えた値。tools/scene_reference.py） ---
    # 座標の変換が、z を反転しない。頂点の順だけが入れ替わるので、コースも、判定用の柱も、裏返って、描かれない。
    ("run_scene_z_is_not_flipped", [rep(RENDER_PY, FLIP_Z, "tuple((x, y, z) for x, y, z in points)")], RUN, {1}, "problems=2 failed=scene3d,mirror not_yet="),
    # 座標の変換が、頂点の順を入れ替えない（z の反転だけ）。同じく、コースと柱が、裏返る。
    ("run_scene_vertex_order_is_not_swapped", [rep(RENDER_PY, SWAP_ORDER, "tuple((a, b, c) for a, b, c in triangles)")], RUN, {1}, "problems=2 failed=scene3d,mirror not_yet="),
    # 模型の座標の形（車と印）にも、頂点の順の入れ替えを掛ける。車の輪郭は、ほとんど変わらない（車の画素は、下限を超える）。片面の印が、写らなくなる。
    (
        "run_scene_model_vertex_order_is_swapped",
        [rep(RENDER_PY, MODEL_SHAPES, "(part.vertices, tuple((a, c, b) for a, b, c in part.triangles), uvs_of(part))")],
        RUN, {1}, "problems=1 failed=mirror not_yet=",
    ),
    # 車の向きの符号が、逆。既定の run（車は、スタート位置の近く。向きは、ほぼ0）は、通る。走る筋書きの回（drive_900 の終わりの向きは、約2.14 rad）と、
    # 巡回（コーナーの途中と、壁の近く）が、模型の印の位置で拾う。
    ("control_run_passes_with_the_heading_sign_flipped", [HEADING_SIGN_FLIPPED], RUN, {0}, "run: OK driver=flip input=script"),
    ("run_drive_heading_sign_flipped", [HEADING_SIGN_FLIPPED], RUN_DRIVE, {1}, "problems=1 failed=mirror not_yet="),
    # 巡回では、向き0の1枚（スタート線の手前）のほかの、全部の絵。
    ("tour_heading_sign_flipped", [HEADING_SIGN_FLIPPED], TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={SCENE_COUNT - 1} failed=mirror"),
    # カメラの目と注視点だけ、z を反転しない。既定の run（z は、ほぼ0）は、通る。走る筋書きの回（drive_900 の終わりの z は、約66 m）は、カメラが、別の所を見る。
    ("control_run_passes_when_the_camera_is_not_flipped", [CAMERA_NOT_FLIPPED], RUN, {0}, "run: OK driver=flip input=script"),
    ("run_drive_camera_is_not_flipped", [CAMERA_NOT_FLIPPED], RUN_DRIVE, {1}, "problems=3 failed=scene3d,mirror,car_paint not_yet="),
    # アプリの、ふだんの実描画が、3Dを描かない（裏画面を消すだけ）。判定用の絵は、別に描くので、3Dの確かめは通る。落ちるのは、
    # 裏画面と、判定用の3枚目を比べる確かめだけ。
    ("run_scene_normal_render_draws_no_3d", [rep(APP_PY, APP_DRAW_SCENE, APP_NO_WORLD)], RUN, {1}, "problems=1 failed=scene_same not_yet="),
    # 周期の中の実描画（draw() が呼ぶ render()）を、呼ばない。結果を書く直前の描き直しが、裏画面を描くので、3Dと2Dの確かめは、通る。
    # 落ちるのは、残っていた裏画面を見る確かめだけ（覚えたものが無い）。
    ("run_scene_cycle_never_renders", [rep(APP_PY, DRAW_RENDER, "            pass\n")], RUN, {1}, "problems=1 failed=back_live not_yet="),
    # 周期の中の実描画を、最初の1回だけにする。覚えたものが、ずっと前の更新のもの（stale_ticks）なので、車が動かない回でも落ちる。
    ("run_scene_cycle_renders_only_once", [RENDERS_ONLY_ONCE], tool("run", "--no-script"), {1}, "problems=1 failed=back_live not_yet="),
    ("run_drive_cycle_renders_only_once", [RENDERS_ONLY_ONCE], RUN_DRIVE, {1}, "problems=1 failed=back_live not_yet="),
    ("run_scene_wall_cycle_renders_only_once", [RENDERS_ONLY_ONCE], RUN_WALL, {1}, "problems=1 failed=back_live not_yet="),
    # 周期の中の実描画だけが、覚えたものと違う絵を描く：バンパーの視点。姿勢を 0.5 m ずらしたもの（車も、カメラも、一緒にずれる）。結果を書く直前の
    # 描き直しと、判定用の4枚は、正しい。残っていた裏画面と、1画素も違わないことを見る確かめ（stale）だけが落ちる。
    ("run_scene_cycle_draws_another_view", [CYCLE_DRAWS_ANOTHER_VIEW], RUN, {1}, "problems=1 failed=back_live not_yet="),
    ("run_drive_cycle_draws_another_pose", [CYCLE_DRAWS_ANOTHER_POSE], RUN_DRIVE, {1}, "problems=1 failed=back_live not_yet="),
    # 判定の側。残っていた裏画面の、違う画素の数を見ない。何回前の更新のものかを見ない。
    ("test_scene_reference_back_live_ignores_the_difference", [rep(SCENE_REFERENCE_PY, "_count(stale) and stale == 0 and ", "_count(stale) and ")], tool("test", "-k", "scene_reference and each_deviation"), {1}, "reason=failed"),
    ("test_scene_reference_back_live_ignores_the_age", [rep(SCENE_REFERENCE_PY, " and ticks <= stale_max\n", "\n")], tool("test", "-k", "scene_reference and each_deviation"), {1}, "reason=failed"),
    # 周期の中の実描画を、検証の口があるときにだけ、呼ぶ。道具（run。検証の口つき）は、通る。守りのテストで拾う。
    ("test_render_app_cycle_render_needs_a_verification_switch", [RENDERS_ONLY_WHEN_CHECKED], tool("test", "-k", "render and every_due_cycle"), {1}, "reason=failed"),
    ("control_run_passes_when_the_cycle_render_needs_a_verification_switch", [RENDERS_ONLY_WHEN_CHECKED], RUN, {0}, "run: OK driver=flip input=script"),
    # ふつうの起動（検証の口が無い）でだけ、3Dを描かない。道具（run）は、通る。守りのテストで拾う（ブラウザ版の、何も渡さずに開く筋書き shipped は、
    # タイトルで終わるので、ここは見えない）。
    ("test_render_app_3d_needs_a_verification_switch", [NO_3D_ON_A_PLAIN_START], tool("test", "-k", "render and there_is_something_to_show"), {1}, "reason=failed"),
    ("control_run_passes_when_the_3d_needs_a_verification_switch", [NO_3D_ON_A_PLAIN_START], RUN, {0}, "run: OK driver=flip input=script"),
    # 背景をずらす量に、度を渡す。向き0のスタート位置では、ずらす量が同じ（既定の run は、通る）。写す x を、数で固定したテストで拾う。
    # 曲がっている回でも、同じ場面が、同じ値で描くので、道具では落ちない。符号を逆にした誤りも、同じ。
    ("test_render_backdrop_shift_takes_degrees", [BACKDROP_SHIFT_IN_DEGREES], tool("test", "-k", "render and shifts_the_backdrop"), {1}, "reason=failed"),
    ("control_run_passes_when_the_backdrop_shift_takes_degrees", [BACKDROP_SHIFT_IN_DEGREES], RUN, {0}, "run: OK driver=flip input=script"),
    # 判定の前に、裏画面を、いまの画面の状態で描き直さない（1〜2 tick前の絵と比べる）。車が走っている回で、落ちる。
    ("run_drive_judges_a_stale_back_buffer", [rep(APP_PY, APP_REDRAW, "        if self.drawn.shown is None:\n")], RUN_DRIVE, {1}, "problems=1 failed=scene_same not_yet="),
    # 地面を、コースより先に描く（絵は同じで、遅くなるだけ。道具の時間の線では、分からない）。
    (
        "test_render_ground_is_drawn_before_the_course",
        [
            rep(RENDER_PY, GROUND_NODE, ""),
            rep(RENDER_PY, "        # 塊ごとに、近い版と遠い版の、2つのノード。描くたびに、多くて、どちらか1つを見せる（show）。\n", GROUND_NODE),
        ],
        tool("test", "-k", "render and under_one_root"), {1}, "passed=0 failed=1 ",
    ),
    # 世界が無いのに、3Dを描く（メニューの下に、スタート位置の絵が出る）。世界のある画面で終わる回は、通る。守りのテストで拾う
    # （ブラウザ版の件は web_shipped_draws_the_3d_without_a_world）。
    ("test_render_app_draws_the_3d_without_a_world", [SCENE_WITHOUT_A_WORLD], tool("test", "-k", "render and there_is_something_to_show"), {1}, "reason=failed"),
    # 3Dを描く条件（映すものが、あるか）を、世界の有無にする（ポーズから操作設定を開くと、メニューの後ろに、走行の絵が出る）。操作設定の画面で終わる回は、無いので、
    # テストで拾う。描かなかった絵を、判定へ渡さない所も、同じ（世界の有無で見ると、黒い絵を渡す）。
    ("test_shown_draws_the_3d_behind_the_options", [rep(FLOW_PY, FLOW_RACE_IS_SHOWN, "        if self.session is not None:\n")], tool("test", "-k", "shown_is_there_only"), {1}, "passed=0 failed=1 "),
    ("test_render_app_judges_a_picture_without_the_3d", [rep(APP_PY, APP_REDRAW, "        self.render()\n        if self.flow.session is None:\n")], tool("test", "-k", "render and every_due_cycle"), {1}, "reason=failed"),
    ("control_run_default_passes_when_the_3d_is_drawn_without_a_world", [SCENE_WITHOUT_A_WORLD], RUN_DEFAULT, {0}, "run: OK driver=flip input=script"),
    # 車の切り替え（set_car）。アプリが、いまの世界の車を、場面に見せさせない（最初の車のまま）。選択の画面で車を替えない回は、通る。守りのテストで拾う。
    ("test_render_app_never_sets_the_car_of_the_world", list(APP_NEVER_SETS_THE_CAR), tool("test", "-k", "render and there_is_something_to_show"), {1}, "reason=failed"),
    # 選択の画面で車を替える回は、落ちる（run_flow_drive_app_never_sets_the_car）。
    ("control_run_default_passes_when_the_app_never_sets_the_car", list(APP_NEVER_SETS_THE_CAR), RUN_DEFAULT, {0}, "run: OK driver=flip input=script"),
    # 前の車を、見せたままにする（2台とも見えている）。替えた車を、見せない（前の車のまま）。
    ("test_render_set_car_leaves_the_old_car_visible", [rep(RENDER_PY, SHOW_ONE_CAR, "            car.root.visible = car.root.visible or car is self.car\n")], tool("test", "-k", "render and shows_one_car"), {1}, "reason=failed"),
    ("test_render_set_car_keeps_showing_the_first_car", [rep(RENDER_PY, SHOW_ONE_CAR, "            car.root.visible = car.car_id == self.first_car_id\n")], tool("test", "-k", "render and shows_one_car"), {1}, "reason=failed"),
    # 替えるたびに、作り直す（ノードと、描く三角形が増えていく）。尾灯を、最初の車の絵へ塗る（替えた車のランプが、点かない）。
    ("test_render_set_car_builds_the_car_every_time", [rep(RENDER_PY, MAKE_A_CAR_ONCE, "        if True:\n")], tool("test", "-k", "render and shows_one_car"), {1}, "reason=failed"),
    (
        "test_render_set_car_paints_the_lamps_of_the_first_car", [rep(RENDER_PY, LAMP_SKIN, LAMP_SKIN.replace("shown.skin", "self.cars[self.first_car_id].skin"))],
        tool("test", "-k", "render and paints_the_lamps"), {1}, "reason=failed",
    ),
    # 世界の車と、場面の車の id が違う（場面が、いつもアプリの定数の車を見せる）。3Dの絵の車の色と、結果の id で拾う。
    (
        "run_scene_shows_another_car", [rep(APP_PY, APP_SET_CAR, APP_SET_CAR.replace("shown.car_id", "\"kazane\""))],
        tool("run", "--car", "shirogane"), {1}, f"checks={CHECKS_PACK} problems=2 failed=car_paint,scene_ids fingerprint=skipped",
    ),
    # 判定の側。車の色が、いちばん多いことを見ない。車の画素でなく、絵の全部から、色を数える。
    ("test_scene_reference_car_paint_takes_any_car", [rep(SCENE_REFERENCE_PY, CAR_PAINT_MOST, "True")], tool("test", "-k", "scene_reference and each_deviation"), {1}, "reason=failed"),
    (
        "test_render_judge_counts_the_paints_of_the_whole_picture", [rep(RENDER_PY, PAINTS_OF_THE_CAR, PAINTS_OF_THE_CAR.replace("car_pixels", "shown"))],
        tool("test", "-k", "render and counts_the_paints"), {1}, "reason=failed",
    ),
    # 車を描かない。コースを描かない。
    ("run_scene_car_is_not_drawn", [CAR_NEVER_SHOWN], RUN, {1}, "problems=2 failed=scene3d,car_paint not_yet="),
    ("run_scene_track_is_not_drawn", [rep(RENDER_PY, SHOW_CHUNK, "            visible = False\n")], RUN, {1}, "problems=1 failed=scene3d not_yet="),
    # 見えない塊を隠す判定を、逆にする（前の塊を隠し、後ろの塊を見せる）。
    (
        "run_scene_chunk_culling_is_inverted", [rep(RENDER_PY, SHOW_CHUNK, SHOW_CHUNK.replace("and camera.chunk_visible(", "and not camera.chunk_visible("))],
        RUN, {1}, "problems=1 failed=scene3d not_yet=",
    ),
    # 見えない塊を、1つも隠さない。絵は同じ（後ろの塊は、画面の外）。アカネ・ショートの回の、三角形の数の線が拾う（仮の周回路は、全部描いても線の内）。
    (
        "run_akane_no_chunk_is_hidden", [rep(RENDER_PY, SHOW_CHUNK, "            visible = TRACK in layers\n")],
        RUN_AKANE, {1}, "problems=1 failed=triangles not_yet=",
    ),
    (
        "test_render_no_chunk_is_hidden", [rep(RENDER_PY, SHOW_CHUNK, "            visible = TRACK in layers\n")],
        tool("test", "-k", "render and under_the_line"), {1}, "reason=failed",
    ),
    # いつも、近い版で描く。絵は、ほとんど同じ。アカネ・ショートの回の、三角形の数の線が拾う。
    ("run_akane_every_chunk_is_near", [rep(RENDER_PY, SHOW_NEAR, "            near = True\n")], RUN_AKANE, {1}, "problems=1 failed=triangles not_yet="),
    # いつも、遠い版で描く（足元の縁石が1色、継ぎ目が無い）。三角形は減るので、道具は通る。版の決め方のテストで拾う。
    (
        "test_render_every_chunk_is_far", [rep(RENDER_PY, SHOW_NEAR, "            near = False\n")],
        tool("test", "-k", "render and near_version"), {1}, "reason=failed",
    ),
    # 車の姿勢。路面の高さを、車だけに足し忘れる。前後の傾きの符号が逆。左右の傾きの符号が逆。傾きは小さいので、道具の下限では分からない。
    # 車輪の外の点と、鼻先が、真下の路面の高さに載ることを見るテストで拾う。
    (
        "test_render_car_forgets_the_height_of_the_road", [rep(RENDER_PY, CAR_PLACE, "to_cube(((car.x, 0.0, car.z),))")],
        tool("test", "-k", "render and stands_flat"), {1}, "reason=failed",
    ),
    (
        "test_render_car_pitch_sign_flipped", [rep(RENDER_PY, CAR_PITCH, ".rotate_z(-degrees(car.pitch))")],
        tool("test", "-k", "render and stands_flat"), {1}, "reason=failed",
    ),
    (
        "test_render_car_roll_sign_flipped", [rep(RENDER_PY, CAR_ROLL, ".rotate_x(-degrees(car.roll))")],
        tool("test", "-k", "render and stands_flat"), {1}, "reason=failed",
    ),
    # 車の見た目の、描く側（段1 区切り6）。どれも、道具の回は通る（描き直しも、判定も、同じ描く口）。点を動かした先と、色見本の絵の画素を見るテストで拾う。
    # 舵の向きが逆。
    (
        "test_render_front_wheels_steer_the_other_way", [rep(RENDER_PY, WHEEL_STEER, WHEEL_STEER.replace("degrees(", "-degrees("))],
        tool("test", "-k", "render and front_wheels"), {1}, "reason=failed",
    ),
    # 車輪の回る向きが、4輪とも逆。左の車輪だけ、逆。左の車輪を、裏返さない（外を向く面が、内を向いて、描かれない）。
    (
        "test_render_wheels_spin_backwards",
        [rep(RENDER_PY, WHEEL_LEFT, WHEEL_LEFT.replace("(degrees(", "(-degrees(")), rep(RENDER_PY, WHEEL_RIGHT, WHEEL_RIGHT.replace("-degrees(", "degrees("))],
        tool("test", "-k", "render and roll_forwards"), {1}, "reason=failed",
    ),
    ("test_render_left_wheels_spin_backwards", [rep(RENDER_PY, WHEEL_LEFT, WHEEL_LEFT.replace("(degrees(", "(-degrees("))], tool("test", "-k", "render and roll_forwards"), {1}, "reason=failed"),
    ("test_render_left_wheels_face_inwards", [rep(RENDER_PY, WHEEL_LEFT, WHEEL_RIGHT.replace("    return", "        return"))], tool("test", "-k", "render and front_wheels"), {1}, "reason=failed"),
    # ブレーキランプが、いつも消えている。いつも点いている。
    ("test_render_brake_lamps_never_light", [rep(RENDER_PY, LAMP_ROLE, "car_shape.TAIL_OFF_ROLE")], tool("test", "-k", "render and brake_lamps"), {1}, "reason=failed"),
    ("test_render_brake_lamps_are_always_lit", [rep(RENDER_PY, LAMP_ROLE, "car_shape.TAIL_ON_ROLE")], tool("test", "-k", "render and brake_lamps"), {1}, "reason=failed"),
    # 揺れの前後が逆、左右が逆。揺れが、車輪にも掛かる（車輪を、車体の子にする）。
    ("test_render_body_pitches_the_other_way", [rep(RENDER_PY, BODY_PITCH, ".rotate_z(-degrees(look.pitch))")], tool("test", "-k", "render and body_sways"), {1}, "reason=failed"),
    ("test_render_body_rolls_the_other_way", [rep(RENDER_PY, BODY_ROLL, ".rotate_x(-degrees(look.roll))")], tool("test", "-k", "render and body_sways"), {1}, "reason=failed"),
    (
        "test_render_wheels_sway_with_the_body", [rep(RENDER_PY, WHEEL_PARENT, WHEEL_PARENT.replace("_add(root,", "_add(body,"))],
        tool("test", "-k", "render and under_one_root"), {1}, "reason=failed",
    ),
    # 車の色が、4台とも同じ。車体の UV を、共用の色見本の絵の並びで作る（車が、真っ黒になる）。
    ("test_render_every_car_is_red", [rep(RENDER_PY, CAR_SKIN, CAR_SKIN.replace("shape.paint", '"red"'))], tool("test", "-k", "render and four_different"), {1}, "reason=failed"),
    ("test_render_car_takes_the_shared_swatches", [rep(RENDER_PY, BODY_UVS, "model_primitive(cube, shape.body)")], tool("test", "-k", "render and car_skin"), {1}, "reason=failed"),
    # 影を描かない。影を、車体と車輪の後に描く（車輪と裾に、網目が付く）。
    ("test_render_car_has_no_shadow", [rep(RENDER_PY, SHADOW_ELLIPSE, "")], tool("test", "-k", "render and shadow_is_pasted"), {1}, "reason=failed"),
    (
        "test_render_shadow_is_drawn_over_the_wheels", [rep(RENDER_PY, SHADOW_FIRST, ""), rep(RENDER_PY, CAR_ROOT_ADDED, SHADOW_FIRST + CAR_ROOT_ADDED)],
        tool("test", "-k", "render and shadow_is_pasted"), {1}, "reason=failed",
    ),
    # 映すものが、いつも、止まった車の見た目になる（ランプも、舵も、揺れも、動かない）。描き直しも、判定も同じ値なので、走る回も通る。テストで拾う。
    ("test_shown_always_draws_the_car_at_rest", [SHOWN_ALWAYS_AT_REST], tool("test", "-k", "test_shown"), {1}, "reason=failed"),
    ("control_run_drive_passes_when_the_car_is_always_at_rest", [SHOWN_ALWAYS_AT_REST], RUN_DRIVE, {0}, "run: OK driver=flip input=script"),
    # 巡回が、T4の入口の1枚も、止まった車で撮る（ランプの点いた絵が、道具の回に1枚も無い）。
    ("test_tour_scene_braking_car_is_at_rest", [rep(TOUR_APP_PY, TOUR_LOOK, "REST")], tool("test", "-k", "tour and braking"), {1}, "reason=failed"),
    # 背景の絵を、写さない（遠い地面の色と、画面の上の3行の空だけ）。
    ("run_scene_backdrop_is_not_blitted", [rep(RENDER_PY, BLIT_BACKDROP, "            pass\n")], RUN, {1}, "problems=1 failed=backdrop not_yet="),
    # パレットを、当てない（Pyxelの既定の16色を、2度並べた32色のまま）。色の番号は同じなので、画素の数は変わらない。読み戻した色で拾う。
    ("run_scene_palette_is_not_applied", [rep(RENDER_PY, SET_PALETTE, "    pyxel.colors[:] = list(pyxel.colors) * 2\n")], RUN, {1}, "problems=1 failed=palette not_yet="),
    # 3Dの絵の判定の下限が、道具の値に無い。判定を、黙って外さない（回り切れない）。
    ("run_scene_budget_left_out", [rep(BUDGETS_JSON, SCENE_CAR_BUDGET, "")], RUN, {2}, "reason=no_scene_budgets"),
    ("tour_scene_budget_left_out", [rep(BUDGETS_JSON, SCENE_CAR_BUDGET, "")], TOUR, {2}, "reason=no_scene_budgets"),
    ("web_scene_budget_left_out", [rep(BUDGETS_JSON, SCENE_CAR_BUDGET, "")], WEB_DRIVE, {2}, "scenarios=0 reason=no_scene_budgets"),
    # --- 縦切りの描画：tour（3Dの絵） ---
    # 車を描かない。後方追従の、どの絵も、車の画素が0。バンパーの絵は、もともと0なので、通る。
    (
        "tour_scene_car_is_not_drawn", [CAR_NEVER_SHOWN],
        TOUR, {1}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT}/{SCENE_COUNT} problems={2 * (SCENE_COUNT - BUMPER_COUNT)} failed=scene3d,car_paint",
    ),
    # 視点の取り違え（段1 区切り6）。期待は、見本の視点の欄（道具の側）で引く。バンパーの見本を：
    # 描くのも判定も、後方追従で行う。絵の中では、つじつまが合っている（結果の申告だけで期待を引くと、通る）。
    (
        "tour_scene_bumper_is_drawn_and_judged_as_chase", [rep(TOUR_APP_PY, TOUR_VIEW, "    name, view = sample[0], CHASE\n")],
        TOUR_SCENES, {1}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems={4 * BUMPER_COUNT} failed=view,scene3d,mirror,car_paint",
    ),
    # 描くのだけ、後方追従。申告と、判定用の絵は、バンパー。保存した絵と、判定用の3枚目が、違う。
    (
        "tour_scene_bumper_is_drawn_as_chase", [rep(TOUR_APP_PY, TOUR_DRAW_VIEW, TOUR_DRAW_VIEW.replace(TOUR_CAMERA, FROM_BEHIND))],
        TOUR_SCENES, {1}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems={BUMPER_COUNT} failed=scene_same",
    ),
    # 判定だけ、後方追従。
    (
        "tour_scene_bumper_is_judged_as_chase", [rep(TOUR_APP_PY, TOUR_JUDGE_VIEW, TOUR_JUDGE_VIEW.replace(TOUR_CAMERA, FROM_BEHIND))],
        TOUR_SCENES, {1}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems={5 * BUMPER_COUNT} failed=view,scene3d,mirror,scene_same,car_paint",
    ),
    # 道具の期待だけ、後方追従。
    (
        "tour_scene_tool_expects_chase_everywhere", [rep(TOUR_TOOL_PY, TOUR_PLAN_VIEW, '{sample[0]: "chase" for sample in ')],
        TOUR_SCENES, {1}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems={4 * BUMPER_COUNT} failed=view,scene3d,mirror,car_paint",
    ),
    # 場面が、どちらの視点にも、後方追従のカメラの値を使う。申告も、描くものも、バンパーのもの。模型の右の印が、写ってしまうことで拾う。
    (
        "tour_scene_bumper_camera_is_the_chase_camera", [rep(RENDER_PY, VIEW_SPEC, VIEW_SPEC.replace("name", "camera.CHASE"))],
        TOUR_SCENES, {1}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems={BUMPER_COUNT} failed=mirror",
    ),
    # アプリの視点の取り違え。描くのだけ。判定だけ。両方（ふだんの実描画も、判定も、バンパー）。既定の run と web-smoke の期待は、いつも後方追従。
    ("run_scene_app_draws_from_the_bumper", [APP_DRAWS_FROM_THE_BUMPER], RUN, {1}, "problems=1 failed=scene_same not_yet="),
    ("run_scene_app_judges_from_the_bumper", [APP_JUDGES_FROM_THE_BUMPER], RUN, {1}, "problems=5 failed=view,scene3d,mirror,scene_same,car_paint not_yet="),
    ("run_scene_app_runs_in_the_bumper_view", [APP_DRAWS_FROM_THE_BUMPER, APP_JUDGES_FROM_THE_BUMPER], RUN, {1}, "problems=4 failed=view,scene3d,mirror,car_paint not_yet="),
    # 判定の側。結果の視点を見ない。バンパーで、車の画素と、右の印の画素が、0でなくても通す。
    ("test_scene_reference_does_not_compare_the_view", [rep(SCENE_REFERENCE_PY, VIEW_CHECK, "    return True, ")], tool("test", "-k", "scene_reference and wants_come"), {1}, "reason=failed"),
    (
        "test_scene_reference_lets_a_car_into_the_bumper_view", [rep(SCENE_REFERENCE_PY, SCENE_BUMPER_NO_CAR, "(car >= car_low if want.car else True)")],
        tool("test", "-k", "scene_reference and wants_come"), {1}, "reason=failed",
    ),
    (
        "test_scene_reference_lets_the_right_mark_into_the_bumper_view", [rep(SCENE_REFERENCE_PY, NOT_SEEN_PROBE, "            if False:\n")],
        tool("test", "-k", "scene_reference and wants_come"), {1}, "reason=failed",
    ),
    # バンパーで、車も描く。目が車体の中にあるので、面の裏が捨てられて、いまの車の形では、1画素も写らない（道具は、通る）。偽の Pyxel のテストで拾う。
    ("test_render_bumper_view_draws_the_car", [BUMPER_DRAWS_THE_CAR], tool("test", "-k", "render and bumper"), {1}, "reason=failed"),
    ("control_tour_passes_when_the_bumper_view_draws_the_car", [BUMPER_DRAWS_THE_CAR], TOUR_SCENES, {0}, f"scenes={SCENE_COUNT}/{SCENE_COUNT} problems=0"),
    # バンパーの背景に、後方追従の絵を写す（1周の幅が違い、山並みが、曲がる速さと合わない）。画素の数は、ほぼ同じ。写す絵を見るテストで拾う。
    (
        "test_render_bumper_takes_the_backdrop_of_the_chase_view", [rep(RENDER_PY, VIEW_BACKDROP, VIEW_BACKDROP.replace("[view]", "[camera.CHASE]"))],
        tool("test", "-k", "render and backdrop"), {1}, "reason=failed",
    ),
    # 3Dの絵を、1枚飛ばす。3Dの絵を、保存しない。
    (
        "tour_scene_one_is_skipped", [rep(TOUR_APP_PY, TOUR_SCENE_LOOP, TOUR_SCENE_LOOP.replace("track_id]:", "track_id][1:]:"))],
        TOUR, {2}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes={SCENE_COUNT - 1}/{SCENE_COUNT} problems=0 incomplete=missing_shot",
    ),
    # アプリの既定のコースを、仮の周回路に戻す。撮った見本が、道具の期待するコースのものでない。
    (
        "tour_scene_shoots_another_course", [rep(FLOW_PY, APP_TRACK_ID, 'TRACK_ID = "test_loop"\n')],
        TOUR, {2}, f"shots={SHOTS}/{SHOTS} commands={ALL_COMMANDS} scenes=0/{SCENE_COUNT} problems=0 incomplete=missing_shot",
    ),
    ("tour_scene_picture_is_not_saved", [rep(TOUR_APP_PY, TOUR_SCENE_SAVE, "    pass\n")], TOUR, {2}, f"scenes=0/{SCENE_COUNT} problems=0 incomplete=no_image"),
    # --- 縦切りの描画：test（偽の Pyxel で回すテストと、守りのテスト。狙ったテストに絞る） ---
    # 判定の後に、柱と印を隠さない（コースと車も、隠れたまま）。ブラウザ版は、結果を出した後も動き続ける。
    ("test_render_judge_does_not_restore_the_scene", [rep(RENDER_PY, JUDGE_RESTORE, "        finally:\n            pass\n")], tool("test", "-k", "render and judge"), {1}, "reason=failed"),
    # ふつうの起動（検証の口が無い）でも、判定用の柱と印を作る。隠してあるので、道具（run、web-smoke）は、どれも通る。守りのテストで拾う。
    (
        "test_render_app_builds_the_probes_on_every_start", [rep(APP_PY, APP_BUILD_SCENE, APP_BUILD_SCENE.replace("probes=self.checked", "probes=True"))],
        tool("test", "-k", "render and verification_switch"), {1}, "reason=failed",
    ),
    ("control_run_passes_when_the_probes_are_built_on_every_start", [rep(APP_PY, APP_BUILD_SCENE, APP_BUILD_SCENE.replace("probes=self.checked", "probes=True"))], RUN, {0}, "run: OK driver=flip input=script"),
    # z の反転を、座標の変換のほかの所にも書く（世界から車の姿勢を作る所が、位置の z を、反転して渡す）。2か所の反転は、打ち消し合うことがある。
    (
        "test_render_z_flipped_in_a_second_place", [rep(CAMERA_PY, CAR_POSE_OF, CAR_POSE_OF.replace("car.z,", "-car.z,"))],
        tool("test", "-k", "render and flipped_in_one"), {1}, "reason=failed",
    ),
    # --- 景観物（看板、ゲート、木）：test ---
    # 置き場所の検査が、道の上の物を通す（どの点も、壁の外とみなす）。
    ("test_scenery_inside_the_walls_is_let_through", [rep(SCENERY_PY, SCENERY_FOUND, "            if False:\n")], tool("test", "-k", "scenery_problem"), {1}, "reason=failed"),
    # 自分の道の壁だけを見る。向かいの道の上の物を通す。
    (
        "test_scenery_on_the_road_across_is_let_through",
        [rep(SCENERY_PY, SCENERY_ROAD, '            found = s if abs(at) < course.side_at(s, "L" if at > 0.0 else "R")[2] else None\n')],
        tool("test", "-k", "scenery_problem and road_across"), {1}, "reason=failed",
    ),
    # 読み込み検査が、置き場所の検査を呼ばない。
    (
        "test_data_scenery_check_is_not_called", [rep(DATADEFS_PY, SCENERY_CHECKS, "    return track.shape_problems(entry)\n")],
        tool("test", "-k", "datadefs and broken_shipped"), {1}, "reason=failed",
    ),
    # 看板の数字が、左右逆（板の角に、絵の左右を逆に当てる）。絵の判定は、柱と印だけを見るので、道具は通る。
    (
        "test_render_sign_digits_are_mirrored", [rep(SCENERY_PY, SIGN_SPOTS, "BOARD_SPOTS = ((0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0))\n")],
        tool("test", "-k", "render and right_way_round"), {1}, "reason=failed",
    ),
    # 看板の表が、逆向き（走ってくる車からは、裏の面で、描かれない）。
    ("test_scenery_sign_faces_away", [rep(SCENERY_PY, SIGN_FACING, "    facing = (cos(heading), sin(heading))\n")], tool("test", "-k", "scenery and oncoming"), {1}, "reason=failed"),
    # 板の下端を、壁の下端に置く（後方追従の目からは、板の下が、壁に隠れる）。
    ("test_scenery_sign_hides_behind_the_wall", [rep(SCENERY_PY, SIGN_LOW, "\n")], tool("test", "-k", "scenery and over_the_walls"), {1}, "reason=failed"),
    # 木の位置の z を、反転し忘れる（木だけが、鏡写しの所に立つ）。
    ("test_render_tree_is_not_flipped", [rep(RENDER_PY, TREE_PLACE, "            place = item.sprite.position\n")], tool("test", "-k", "render and scenery_nodes"), {1}, "reason=failed"),
    # 木の絵の、まわりの色（番号0）を抜かない（黒い四角が立つ）。
    ("test_render_tree_is_a_black_box", [rep(RENDER_PY, SPRITE_KEY, ")")], tool("test", "-k", "render and scenery_nodes"), {1}, "reason=failed"),
    # 景観物を、いつも隠す。逆に、画面の外の物も、隠さない。
    ("test_render_scenery_is_always_hidden", [rep(RENDER_PY, SHOW_SCENERY, "            seen = False\n")], tool("test", "-k", "render and scenery_hides"), {1}, "reason=failed"),
    ("test_render_no_scenery_is_hidden", [rep(RENDER_PY, SHOW_SCENERY, "            seen = TRACK in layers\n")], tool("test", "-k", "render and scenery_hides"), {1}, "reason=failed"),
    # 車を隠す景観物を、隠さない（壁ぎわで横を向くと、車が見えなくなる）。ゲートの梁まで隠す（ゲートをくぐる間、梁が消える）。どちらも、道具は通る。
    ("test_render_scenery_hides_the_car", [rep(RENDER_PY, SCENERY_HIDES_CAR, "            node.visible = seen\n")], tool("test", "-k", "render and vanish"), {1}, "reason=failed"),
    ("test_render_the_beam_of_the_gate_vanishes", [rep(RENDER_PY, SPARES_THE_BEAM, "")], tool("test", "-k", "render and beam_of_the_gate"), {1}, "reason=failed"),
    # 見えている景観物の三角形を、数えに入れない（線と照らす数が、少なく出る）。
    ("test_render_scenery_is_not_counted", [rep(RENDER_PY, COUNT_SCENERY, "")], tool("test", "-k", "render and scenery_hides"), {1}, "reason=failed"),
    # debug に、処理時間の2行を出さない。はみ出しの検査は通る（文字が減るだけ）。画面の組み立てのテストで拾う。
    ("test_debug_measured_times_are_not_shown", [rep(SCREENS_PY, PERF_TEXTS, "        len(times + rates)\n")], tool("test", "-k", "screens and measured_times"), {1}, "reason=failed"),
    ("control_screen_check_passes_when_the_measured_times_are_not_shown", [rep(SCREENS_PY, PERF_TEXTS, "        len(times + rates)\n")], SCREEN, {0}, SCREENS_OK),
    # アプリが、更新1回の時間を、処理時間の輪へ足さない（debug の値が、測れていないままになる）。道具は、どれも通る。守りのテストで拾う。
    ("test_app_measured_times_are_not_fed", [rep(APP_PY, APP_UPDATE_RING, "")], tool("test", "-k", "screens and app_shows_the_times"), {1}, "reason=failed"),
    # --- 縦切りの描画：web-smoke の筋書き drive（走行の場面。ブラウザ版） ---
    # 車の向きの符号が、逆。ブラウザ版でも、走った後の、模型の印の位置で拾う（デスクトップ版の道具は run_drive_heading_sign_flipped）。
    # 問題の数は、期待に入れない：ほかの確かめが落ちているので、道具は測り直さず、環境の抜けのある時間帯は、毎秒の回数（drive.renders_per_s）も並ぶ。
    ("web_drive_heading_sign_flipped", [HEADING_SIGN_FLIPPED], WEB_DRIVE, {1}, "failed=drive.mirror"),
    # 筋書きが、台本を渡さない。入力アダプタから、何も押していない入力を読んで、車は動かない。走行の下限で落ちる。
    (
        "web_drive_script_is_not_passed", [rep(WEB_SMOKE_PY, DRIVE_PROBE, DRIVE_PROBE.replace('"script": script_value, ', ""))],
        WEB_DRIVE, {1}, "failed=drive.input_source,drive.adapter_reads,drive.direct_reads,drive.sim,drive.sim_reference,drive.floor",
    ),
    # --- リプレイの画面：web-smoke の筋書き replay（走って、終えて、観返す。ブラウザ版） ---
    ("control_web_replay", [], WEB_REPLAY, {0}, "web_smoke: OK scenarios=1 replay=ok"),
    # 処理時間が、いつも走行の画面へ入る。リプレイの間の時間が無いので、測れていない（測り直さず、その場で落ちる）。
    ("web_replay_times_are_all_put_in_the_race", list(TIMES_ALL_IN_THE_RACE), WEB_REPLAY, {1}, "failed=replay.by_screen,replay.update_ms_p95,replay.render_ms_p95"),
    # ブラウザ版でだけ、リプレイが開かない（リザルトのまま）。デスクトップ版の道具は、どれも通る。ふつうの起動の筋書き play も、同じ誤りを、絵で拾う（上の
    # web_play_replay_does_not_open）。
    ("web_replay_does_not_open", [REPLAY_CLOSES_ON_WEB], WEB_REPLAY, {1}, "failed=replay.screen,replay.replay,replay.replay_end,replay.replay_ticks,replay.rolled,replay.view,"),
    # --- 走行音：音の要求（作る側） ---
    ("control_audio", [], AUDIO_CHECK, {0}, "audio: OK parts="),
    # エンジンの高さの符号が、逆（回転数が上がると、下がる）。式のテストと、録った音の両方で拾う。
    ("test_audio_model_engine_pitch_is_reversed", [ENGINE_CENTS_REVERSED], tool("test", "-k", "audio_model and engine_pitch"), {1}, "reason=failed"),
    ("audio_engine_pitch_is_reversed", [ENGINE_CENTS_REVERSED], AUDIO_CHECK, {1}, "failed=pitch_na_900,"),
    # エンジンの音符が、ちょうど1オクターブ高いか、低い。探す範囲の中では、期待する周波数と同じに見えるので、半分と2倍の所と比べて拾う。
    ("audio_engine_is_an_octave_high", [rep(AUDIO_JSON, ENGINE_NOTE, ENGINE_NOTE.replace("O0", "O1"))], AUDIO_CHECK, {1}, "problems=2 failed=octave_na_900,octave_na_7000"),
    ("audio_engine_is_an_octave_low", [rep(AUDIO_JSON, ENGINE_NOTE, ENGINE_NOTE.replace("O0", "O-1"))], AUDIO_CHECK, {1}, "problems=2 failed=octave_na_900,octave_na_7000"),
    # 世界から値を作る所が、アクセルか、路面を渡し間違える。アプリも参照も同じ関数を使うので、鳴らした数（道具 run）では見えない。
    (
        "test_audio_model_world_throttle_is_dropped", [rep(AUDIO_MODEL_PY, HEARD_FROM, HEARD_FROM.replace("sim.command", "sim.command._replace(throttle=0.0)"))],
        tool("test", "-k", "audio_model and of_the_real_world"), {1}, "reason=failed",
    ),
    (
        "test_audio_model_world_road_is_dropped", [rep(AUDIO_MODEL_PY, HEARD_FROM, HEARD_FROM.replace("sim.wheel_surfaces", "(SURFACE_ASPHALT,) * 4"))],
        tool("test", "-k", "audio_model and of_the_real_world"), {1}, "reason=failed",
    ),
    # アクセルで、大きさが変わらない。変速中も、アクセルの分の大きさが残る。
    (
        "test_audio_model_throttle_does_not_change_the_gain", [rep(AUDIO_MODEL_PY, "values.engine_throttle * throttle", "values.engine_throttle")],
        tool("test", "-k", "audio_model and engine_gain"), {1}, "reason=failed",
    ),
    (
        "test_audio_model_throttle_stays_while_shifting", [rep(AUDIO_MODEL_PY, SHIFTING_THROTTLE, "        throttle = heard.command.throttle\n")],
        tool("test", "-k", "audio_model and while_shifting"), {1}, "reason=failed",
    ),
    # 過給の有る車と無い車の、音色が逆。
    ("test_audio_model_tones_are_swapped", [rep(AUDIO_MODEL_PY, "spec.boost_base < 1.0", "spec.boost_base >= 1.0")], tool("test", "-k", "audio_model and tone_is_of_the_car"), {1}, "reason=failed"),
    # スキールの線が、高すぎる（設計の始めの案。速い周回でも、ほとんど鳴らず、滑り出しに気づけない）。合格の線の、下の線で拾う。
    (
        "test_audio_model_skid_line_is_too_high", [rep(AUDIO_JSON, '"use_on": 1.06', '"use_on": 1.1'), rep(AUDIO_JSON, '"use_off": 0.97', '"use_off": 1.0')],
        tool("test", "-k", "audio_model and as_long_as_they_brake"), {1}, "passed=0 failed=1 ",
    ),
    # 使用率の、大きさでなく、値を見る（右へ滑るときと、制動で、鳴らない）。
    ("test_audio_model_skid_sees_the_sign", [rep(AUDIO_MODEL_PY, SLIP_SIZE, "max(side, along)")], tool("test", "-k", "audio_model and full_braking"), {1}, "reason=failed"),
    ("test_audio_model_skid_is_deaf_to_one_side", [rep(AUDIO_MODEL_PY, SLIP_SIZE, "max(side, abs(along))")], tool("test", "-k", "audio_model and size_and_not_the_sign"), {1}, "reason=failed"),
    # 鳴り止みの線が無い（鳴りっぱなし）。
    ("test_audio_model_skid_never_stops", [rep(AUDIO_MODEL_PY, SKID_STOPS, "            self._skidding = True\n")], tool("test", "-k", "audio_model and starts_at_one_line"), {1}, "reason=failed"),
    # 路外でも、スキール。
    (
        "test_audio_model_skid_on_the_grass", [rep(AUDIO_MODEL_PY, OFF_ROAD_FIRST, "        if speed < values.skid_min_speed:\n")],
        tool("test", "-k", "audio_model and off_the_road_roll"), {1}, "reason=failed",
    ),
    # 音なしで、状態を戻さない（前の走行のスキールと、効果音の残りが、次へ続く）。
    ("test_audio_model_state_is_not_cleared", [rep(AUDIO_MODEL_PY, MODEL_STARTS_OVER, "        if sounds is None:\n")], tool("test", "-k", "audio_model and back_to_the_start"), {1}, "reason=failed"),
    # 接触の間隔が無い。
    ("test_audio_model_contacts_have_no_gap", [rep(AUDIO_MODEL_PY, CONTACT_WAITS, "            pass\n")], tool("test", "-k", "audio_model and ten_ticks_apart"), {1}, "reason=failed"),
    # 接触の音を、変速の音が消す。本物の世界で、壁に当てて拾う。
    ("test_audio_model_shift_cuts_the_contact", [rep(AUDIO_MODEL_PY, SHIFT_AFTER_CONTACT, "        if sounds.shifted:\n")], tool("test", "-k", "audio_model and real_hit"), {1}, "reason=failed"),
    # 効果音の途中で、縁石の真偽を替える（止めると、効果音も切れる）。
    ("test_audio_model_kerb_changes_during_an_effect", [rep(AUDIO_MODEL_PY, KERB_HOLDS, "        if True:\n")], tool("test", "-k", "audio_model and kerb_does_not_change"), {1}, "reason=failed"),
    # 世界の、当たり始めの速さ：押し付けている間も入る。車を置き直しても、残る。
    ("test_sim_impact_is_kept_while_pressed", [rep(SIM_PY, SIM_IMPACT, "        self.impact = impact or self.impact")], tool("test", "-k", "sim_impact and only_on_the_tick"), {1}, "reason=failed"),
    (
        "test_sim_impact_survives_a_return", [rep(SIM_PY, SIM_SETTLE_WALL, "        self.on_wall = False\n")],
        tool("test", "-k", "sim_impact and put_back"), {1}, "reason=failed",
    ),
    # --- 走行音：鳴らす側と、つなぎ ---
    # 縁石を降りても、鳴り続ける。効果音が終わった後でなく、毎tick、縁石の大きさを書く。効果音で、ループが消える。
    (
        "test_audio_kerb_never_stops", [rep(AUDIO_PY, PLAYER_KERB_STOPS, "            self._kerb_on = kerb\n")],
        tool("test", "-k", "test_audio and kerb_gets_its_gain_back"), {1}, "reason=failed",
    ),
    ("test_audio_kerb_gain_is_written_every_tick", [rep(AUDIO_PY, PLAYER_KERB_GAIN, "        elif kerb:\n")], tool("test", "-k", "test_audio and kerb_gets_its_gain_back"), {1}, "reason=failed"),
    ("test_audio_effect_does_not_resume_the_kerb", [rep(AUDIO_PY, PLAYER_EFFECT, PLAYER_EFFECT.replace(", resume=True", ""))], tool("test", "-k", "test_audio and kerb_gets_its_gain_back"), {1}, "reason=failed"),
    # 音量の設定を、掛けない。
    ("test_audio_volume_is_ignored", [rep(AUDIO_PY, PLAYER_SCALE, "        self._scale = volume ** 0\n")], tool("test", "-k", "test_audio and volume_is_multiplied"), {1}, "reason=failed"),
    # 音量を、途中で替えられない（始まりの値のまま）。アプリが、替えた値を渡さない。どちらも、試し鳴らしも出ない。
    ("test_audio_volume_cannot_be_changed", [VOLUME_STAYS], tool("test", "-k", "test_audio and volume_can_be_changed"), {1}, "passed=0 failed=1 "),
    ("run_flow_menu_volume_cannot_be_changed", [VOLUME_STAYS], RUN_FLOW_MENU, {1}, "problems=2 failed=audio,sfx_volume fingerprint=skipped"),
    ("run_flow_menu_volume_is_not_passed", [rep(APP_PY, APP_VOLUME, "")], RUN_FLOW_MENU, {1}, "problems=2 failed=audio,sfx_volume fingerprint=skipped"),
    # 試し鳴らしが、次のtickの音なしで切れる（「鳴っている」の控えに触れる）。音量を掛けない。走行の効果音の数に足す。
    ("test_audio_sample_is_cut_by_the_next_silence", [rep(AUDIO_PY, PLAYER_SAMPLE, PLAYER_SAMPLE + "        self._quiet = False\n")], tool("test", "-k", "test_audio and sample_plays_one"), {1}, "passed=0 failed=1 "),
    ("test_audio_sample_ignores_the_volume", [rep(AUDIO_PY, PLAYER_SAMPLE_GAIN, PLAYER_SAMPLE_GAIN.replace(" * self._scale", ""))], tool("test", "-k", "test_audio and sample_plays_one"), {1}, "passed=0 failed=1 "),
    ("run_flow_menu_sample_counts_as_an_effect_of_the_race", [rep(AUDIO_PY, PLAYER_SAMPLE, PLAYER_SAMPLE.replace("self._samples", "self._started[effect.name]"))], RUN_FLOW_MENU, {1}, "problems=1 failed=audio fingerprint=skipped"),
    # 大きさを、二重に掛ける（エンジンが、約5分の1になる）。録った音の山で拾う。
    ("audio_gain_is_multiplied_twice", [rep(AUDIO_PY, PLAYER_WRITES, PLAYER_WRITES.replace("sound.gain *", "0.22 * sound.gain *"))], AUDIO_CHECK, {1}, "failed=engine_peak_na,engine_peak_turbo"),
    # 鳴らし始めを、毎tick呼ぶ。
    ("test_audio_loop_starts_every_tick", [rep(AUDIO_PY, PLAYER_STARTS, PLAYER_STARTS.replace("if changed:", "if True:"))], tool("test", "-k", "test_audio and engine_starts_once"), {1}, "reason=failed"),
    # 音なしで、効果音の途中が残る（ポーズの頭で、接触の音が鳴り続ける）。録った音でも拾う。
    ("test_audio_effect_plays_on_into_the_pause", [rep(AUDIO_PY, PLAYER_SILENCE, PLAYER_SILENCE.replace(", CH_EFFECT", ""))], tool("test", "-k", "test_audio and stops_every_channel"), {1}, "reason=failed"),
    ("audio_effect_plays_on_into_the_pause", [rep(AUDIO_PY, PLAYER_SILENCE, PLAYER_SILENCE.replace(", CH_EFFECT", ""))], AUDIO_CHECK, {1}, "failed=silent"),
    # 外から止めた後に、鳴り直さない（「鳴っている」の控えが残る）。
    ("test_audio_does_not_start_again", [rep(AUDIO_PY, PLAYER_STOP_ALL, "        self._pyxel.stop()\n")], tool("test", "-k", "test_audio and starts_again"), {1}, "reason=failed"),
    # アプリが、音をつなぎ忘れる。ポーズ中も鳴らす。周の出来事でも、変速の音を鳴らす。どれも、鳴らした数が、参照と違う。
    ("run_audio_is_not_wired", [rep(APP_PY, IN_AUDIO, "")], RUN, {1}, "problems=1 failed=audio not_yet="),
    ("run_flow_menu_audio_goes_on_in_the_pause", [rep(APP_PY, HEARD_ONLY_WHEN_MOVED, "        if self.flow.session is None:\n")], RUN_FLOW_MENU, {1}, "problems=1 failed=audio fingerprint=skipped"),
    ("run_akane_audio_shifts_at_every_gate", [rep(APP_PY, ONLY_GEAR_EVENTS, ")")], RUN_AKANE, {1}, "problems=1 failed=audio not_yet="),
    # MML の、構文の打ち間違い（15分音符は無い）と、MML に合わない長さ。どちらも、起動時に、アプリが例外で止まる。
    ("run_audio_mml_does_not_parse", [rep(AUDIO_JSON, "@ENV1{127,8,40,16,0} O5 L16 C", "@ENV1{127,8,40,16,0} O5 L15 C")], RUN, {1}, "reason=app_exit_code app_exit=1"),
    ("run_audio_effect_length_is_wrong", [rep(AUDIO_JSON, '"ticks": 23', '"ticks": 30')], RUN, {1}, "reason=app_exit_code app_exit=1"),
    # 音符の無い MML（Pyxel は例外にせず、黙って無音にする）。実物の Pyxel で、起動が止まることと、止める所を外すとテストが落ちること。
    ("run_audio_mml_has_no_note", [rep(AUDIO_JSON, ROUGH_MML, ROUGH_MML.replace(" C", ""))], RUN, {1}, "reason=app_exit_code app_exit=1"),
    ("test_audio_mml_without_a_note_is_accepted", [rep(AUDIO_PY, PLAYER_NEEDS_A_NOTE, "")], tool("test", "-k", "test_audio and stop_the_start"), {1}, "reason=failed"),
    # 音色の、無い番号を指す MML（Pyxel は例外にせず、黙って別の音で鳴らす）。
    ("check_data_audio_tone_is_not_defined", [rep(AUDIO_JSON, '"T600 Q100 @6 V127 O9 L24 Y3600 B"', '"T600 Q100 @8 V127 O9 L24 Y3600 B"')], CHECK_DATA, {1}, "problems=1 failed=data"),
    (
        "test_data_audio_check_is_not_called", [rep(DATADEFS_PY, '    "audio": TableDef(ONE_TABLE, AUDIO_FIELDS, audio_model.audio_problems),\n', '    "audio": TableDef(ONE_TABLE, AUDIO_FIELDS),\n')],
        tool("test", "-k", "datadefs and broken_shipped"), {1}, "reason=failed",
    ),
    # 参照が、手放した世界の音を数えない（AGAIN と RESTART を通る回だけが、違う）。
    ("test_flow_scenarios_earlier_worlds_are_not_counted", [rep(FLOW_SCENARIOS_PY, "(*scenario.earlier, scenario.parts)", "(scenario.parts,)")], tool("test", "-k", "flow_scenarios and every_world"), {1}, "reason=failed"),
    # --- 走行音：道具 audio ---
    # 音が、録れない。無音の確かめだけは、録れていなくても通るので、合格にせず、回り切れない（2）にする。
    ("audio_nothing_is_recorded", [RECORDS_TO_NOWHERE], AUDIO_CHECK, {2}, "reason=not_recorded lost=length,na_900,"),
    ("test_audio_tool_silence_passes_as_a_recording", [rep(AUDIO_TOOL_PY, AUDIO_LOST, AUDIO_LOST.replace("if lost:", "if False:"))], tool("test", "-k", "audio_tool and without_a_recording"), {1}, "reason=failed"),
    ("test_audio_tool_length_is_not_checked", [rep(AUDIO_TOOL_PY, AUDIO_LOST_LIST, "    lost = [] if fed else [recorded]\n")], tool("test", "-k", "audio_tool and told_apart"), {1}, "reason=failed"),
    ("test_audio_tool_clipping_is_not_counted", [rep(AUDIO_TOOL_PY, '("clipped", clipped == 0,', '("clipped", clipped >= 0,')], tool("test", "-k", "audio_tool and clipped"), {1}, "reason=failed"),
    ("audio_budget_left_out", [drop_line(BUDGETS_JSON, '"audio_peak_tolerance": 0.2,')], AUDIO_CHECK, {2}, "reason=no_audio_budgets missing=audio_peak_tolerance"),
    # --- 走行音：タブが隠れたとき ---
    ("control_web_tab", [], WEB_TAB, {0}, "web_smoke: OK scenarios=1 tab=ok"),
    # 隠れても、音を止めない（画面の更新が呼ばれないので、鳴り続ける）。
    ("web_tab_sound_is_not_stopped", [rep(BRIDGE_PY, TAB_STOPS_SOUND, "")], WEB_TAB, {1}, "failed=tab.audio_stops,tab.silent"),
    ("test_web_bridge_sound_is_not_stopped", [rep(BRIDGE_PY, TAB_STOPS_SOUND, "")], tool("test", "-k", "web_bridge and inside_the_event"), {1}, "reason=failed"),
    # 隠れても、ポーズにならない（アプリが、旗を読まない）。
    ("web_tab_does_not_pause", [rep(APP_PY, TAB_FRAME, "        frame = self.read_frame()\n")], WEB_TAB, {1}, "failed=tab.screen,tab.stopped"),
    # 合図の片方（ページを離れた）を、受けない。
    ("web_tab_page_hide_is_not_heard", [rep(BRIDGE_PY, TAB_PAGE_HIDE, "")], WEB_TAB, {1}, "failed=tab.audio_stops"),
    # 旗を下ろし忘れる（タイトルで隠れて戻ると、次の走行で、覚えの無いポーズが開く）。押した瞬間を、空にしない（決定を押しながら戻ると、すぐ走り出す）。
    ("test_web_bridge_flag_is_not_lowered", [rep(BRIDGE_PY, TAB_TAKES_FLAG, "        hidden = self._hidden\n")], tool("test", "-k", "web_bridge and hiding_on_a_menu"), {1}, "reason=failed"),
    (
        "test_web_bridge_press_is_not_emptied", [rep(BRIDGE_PY, TAB_EMPTY_PRESS, "        return frame if not hidden or flow.request_pause() is not None else None\n")],
        tool("test", "-k", "web_bridge and opens_the_pause"), {1}, "reason=failed",
    ),
    # 隠れた形を、作れていない（画面の更新が、止まっていない）。出音を、控えられていない。どちらも、合格にしない。
    ("web_tab_frames_go_on", [rep(HIDE_TAB_JS, "        stopped = true;\n", "")], WEB_TAB, {1}, "failed=tab.frozen"),
    ("web_tab_sound_is_not_captured", [rep(CAPTURE_AUDIO_JS, "          note(event.outputBuffer.getChannelData(0));\n", "")], WEB_TAB, {2}, "incomplete=tab.no_sound_recorded"),
    ("web_tab_hide_script_is_missing", [rm(HIDE_TAB_JS)], WEB_TAB, {2}, "scenarios=0 reason=no_hide_tab"),
    # --- セッティングの対応：test、check --only data ---
    # 段階の並びが、左右逆（鍵ごとに1つ）。手で書いた数と照らすテストが拾う（空力の前の配分、荷重移動の時間、滑り角は、走りの量の線には掛からない）。
    *(
        (f"test_setup_{item}_{key}_is_reversed", reversed_levels(item, key), tool("test", "-k", f"setup and nothing_else and kazane and {item}"), {1}, "passed=0 failed=1 ")
        for item, key in SETUP_KEYS
    ),
    ("test_setup_steering_rate_k_is_reversed", reversed_levels("steering", "rate_k"), tool("test", "-k", "setup and only_scales_the_speed"), {1}, "passed=3 failed=1 "),
    # 段階の順のテストも、逆の並びで落ちる（項目ごとに1つ）。
    *(
        (f"test_setup_order_of_the_{item}_is_reversed", reversed_levels(item, key), tool("test", "-k", f"setup and order_of_the_{item} and kazane"), {1}, "passed=0 failed=1 ")
        for item, key in SETUP_ORDERS
    ),
    # 標準の組が、恒等でない：データ（掛ける値、足す値、置き換える値）と、標準の段階でも計算する対応と、それを見ない検査。
    ("check_data_setup_standard_multiplies", kazane_levels("wing", "lift_area_k", lambda levels: [*levels[:2], 1.05, *levels[3:]]), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_setup_standard_adds", kazane_levels("wing", "front_share_add", lambda levels: [*levels[:2], 0.01, *levels[3:]]), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_setup_standard_replaces", kazane_levels("traction", "lock", lambda levels: [*levels[:2], 0.45, *levels[3:]]), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("test_setup_standard_is_calculated", [rep(SETUP_PY, SETUP_STANDARD, "")], tool("test", "-k", "setup and very_same_values"), {1}, "passed=0 failed=4 "),
    ("test_setup_standard_is_not_checked", [rep(SETUP_PY, SETUP_IDENTITY, "            if False:\n")], tool("test", "-k", "setup and leaves_the_car_alone"), {1}, "passed=0 failed=10 "),
    # 段階の数が足りない。当てた後の値が、範囲の外（効率が1を超える）。それを見ない検査。
    ("check_data_setup_level_is_missing", kazane_levels("steering", "rate_k", lambda levels: levels[:2]), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("check_data_setup_level_out_of_range", kazane_levels("gear_ratio", "efficiency_k", lambda levels: [1.2, *levels[1:]]), CHECK_DATA, {1}, "check: FAILED data=2 problems=1 failed=data"),
    ("test_setup_range_is_not_checked", [rep(SETUP_PY, SETUP_RANGE, "                if False:\n")], tool("test", "-k", "setup and out_of_the_range_of_its_key"), {1}, "passed=0 failed=1 "),
    # 段階の値の検査を、ほかの矛盾のある車にも回す（矛盾のある車の計算の例外で、出ていた行が消える）。
    (
        "test_data_setup_check_runs_on_a_broken_car", [rep(DATADEFS_PY, CAR_CHECKS, CAR_CHECKS.replace(" or car_setup", " + car_setup"))],
        tool("test", "-k", "datadefs and real_table_definitions"), {1}, "passed=0 failed=1 ",
    ),
    # 渡す強さから、ロック率の違いを打ち消さない（左端が、標準の約5分の1しか渡さない）。
    ("test_setup_lock_is_not_undone", [rep(SETUP_PY, SETUP_UNDO_LOCK, "            pass\n")], tool("test", "-k", "setup and nothing_else and traction"), {1}, "passed=0 failed=4 "),
    # 世界が、段階を当てない。切る速さの倍率を渡さない（世界と、場面の部品）。場面の部品が、段階を当てない車で走る。円に、標準の車を乗せる。
    ("test_setup_world_ignores_the_levels", [rep(SIM_PY, SIM_SETUP, "entry")], tool("test", "-k", "setup and world_drives"), {1}, "passed=0 failed=4 "),
    ("test_setup_world_keeps_the_steer_scale", [rep(SIM_PY, SIM_STEER_SCALE, "frame, car, spec, mu)")], tool("test", "-k", "setup and moves_faster_at_every_level"), {1}, "passed=0 failed=1 "),
    ("test_setup_scenes_keep_the_steer_scale", [rep(CONTROL_RIG_PY, RIG_STEER_SCALE, "frame, car, self.spec, mean)")], tool("test", "-k", "setup and moves_faster_at_every_level"), {1}, "passed=0 failed=1 "),
    ("test_setup_scenes_ignore_the_levels", [rep(CONTROL_RIG_PY, RIG_SPEC, "        self.spec = made or spec(car_id)\n")], tool("test", "-k", "setup and world_drives"), {1}, "passed=0 failed=4 "),
    ("test_setup_circle_has_the_standard_car", [rep(CONTROL_RIG_PY, RIG_CIRCLE, RIG_CIRCLE.replace(", options.setup", ""))], tool("test", "-k", "setup and start_on_a_circle"), {1}, "passed=0 failed=1 "),
    # 駆動の許容の倍率を、止まりかけにも掛ける（左端の車が、グラベルから出るのが遅くなる）。アシストが、倍率を読まない。項目から、車の値へ渡さない。
    ("test_controls_drive_use_works_near_a_stop", [rep(ASSIST_PY, DRIVE_USE_FULL, "    full = params.drive_target * car.spec.drive_use_k\n")], tool("test", "-k", "controls and only_once_it_is_moving"), {1}, "passed=0 failed=2 "),
    ("test_controls_drive_use_is_not_read", [rep(ASSIST_PY, DRIVE_USE_FULL, "    full = params.drive_target\n")], tool("test", "-k", "controls and only_once_it_is_moving"), {1}, "passed=0 failed=2 "),
    ("test_setup_drive_use_is_lost_on_the_way", [rep(VEHICLE_PY, 'drive_use_k=lsd["drive_use_k"]', "drive_use_k=1.0")], tool("test", "-k", "setup and order_of_the_traction"), {1}, "passed=1 failed=3 "),
    # 開始の指定から、段階が落ちる：書き出さない、足りない鍵を黙って標準で埋める。走らせ方が、段階の範囲を見ない。
    ("test_options_setup_is_not_written", [rep(OPTIONS_PY, ', "setup": list(options.setup),', ",")], tool("test", "-k", "options and json_value_and_back"), {1}, "passed=0 failed=1 "),
    ("run_setup_is_not_written", [rep(OPTIONS_PY, ', "setup": list(options.setup),', ",")], RUN, {1}, "reason=app_exit_code"),
    (
        "test_options_missing_setup_becomes_the_standard",
        [rep(OPTIONS_PY, OPTIONS_READ, filled_options('"setup": [3, 3, 3, 3, 3, 2]'))], tool("test", "-k", "options and another_shape"), {1}, " failed=1 ",
    ),
    # 両端の車でも、駆動の絞りの崩れが、横滑り防止に隠れない（15度の線だけだと、通る）。アシストOFFで滑ってから逆へ切ると、スピンする（緩和が無い）。
    ("test_setup_edges_assist_never_limits_the_throttle", [rep(ASSIST_PY, THROTTLE_LIMIT, "")], tool("test", "-k", "setup and edges_full_steer"), {1}, "reason=failed"),
    ("test_setup_edges_counter_never_widens_the_limit", [rep(CONTROLS_PY, COUNTER_WIDEN, "            if False:\n")], tool("test", "-k", "setup and edges_steering_into_the_slide"), {1}, "reason=failed"),
    ("test_options_setup_range_is_not_checked", [rep(OPTIONS_PY, "        car_setup.check_levels(self.setup)\n", "")], tool("test", "-k", "options and wrong_values"), {1}, "reason=failed"),
    # --- スワイプの舵（スマホ）。本物の指の出来事で通す筋書きと、単体のテスト ---
    ("control_web_swipe", [], WEB_SWIPE, {0}, "web_smoke: OK scenarios=1 swipe=ok"),
    # アプリが、スワイプの舵を読まない（十字の絵の上の指が、十字キーの押しとして届き、いっぱいに切れる）。
    ("web_swipe_is_not_wired", [rep(APP_PY, SWIPE_READ, "        swipe = None\n")], WEB_SWIPE, {1}, "failed=swipe.steer,swipe.cross_is_dropped,"),
    # ポーズの間も、舵として読む。
    ("web_swipe_steers_in_the_pause", [rep(APP_PY, SWIPE_READ, "        swipe = self.touch.read(True)\n")], WEB_SWIPE, {1}, "failed=swipe.steer,swipe.guide"),
    # 左右が逆。
    ("web_swipe_is_mirrored", [rep(TOUCH_PY, SWIPE_VALUE, "            return (self._x - self._origin) / self._full_px\n")], WEB_SWIPE, {1}, "failed=swipe.steer,swipe.turned"),
    # 舵の指の下の、十字キーを捨てない（デジタル操作と見なされて、少し動かしただけで、いっぱいに切れる）。
    ("web_swipe_cross_goes_through", [rep(ADAPTER_PY, SWIPE_DROPS_CROSS, "")], WEB_SWIPE, {1}, "failed=swipe.cross_is_dropped"),
    ("test_input_pyxel_swipe_keeps_the_cross", [rep(ADAPTER_PY, SWIPE_DROPS_CROSS, "")], tool("test", "-k", "input_pyxel and swipe_drops_the_cross"), {1}, "reason=failed"),
    # 指を離しても、舵が戻らない。
    ("web_swipe_never_lets_go", [rep(TOUCH_PY, SWIPE_LIFTED, "            return\n")], WEB_SWIPE, {1}, "failed=swipe.lets_go"),
    # 舵の指を離したとき、残った指が引き継がない（十字の絵の上に残った指が、十字キーとして届き、いっぱいに切れる）。後から触れた指が、舵の指にならない。
    ("web_swipe_finger_left_behind_becomes_the_cross", [rep(TOUCH_PY, SWIPE_STILL_HERE, SWIPE_STILL_HERE + " if swipe.finger in here else []")], WEB_SWIPE, {1}, "failed=swipe.cross_is_dropped"),
    ("test_input_touch_first_finger_keeps_the_wheel", [rep(TOUCH_PY, SWIPE_NEWEST, SWIPE_NEWEST.replace("[-1]", "[0]"))], tool("test", "-k", "input_touch and newest_finger"), {1}, "reason=failed"),
    # 行き過ぎた指を戻し始めても、舵が戻らない（中心がついてこない）。
    ("web_swipe_center_does_not_follow", [rep(TOUCH_PY, SWIPE_FOLLOWS, "")], WEB_SWIPE, {1}, "failed=swipe.steer"),
    ("test_input_touch_center_does_not_follow", [rep(TOUCH_PY, SWIPE_FOLLOWS, "")], tool("test", "-k", "input_touch and going_too_far"), {1}, "reason=failed"),
    # 右半分（ボタンの側）でも、舵の指として受ける。
    ("test_input_touch_right_half_steers_too", [rep(TOUCH_PY, SWIPE_LEFT_HALF, "")], tool("test", "-k", "input_touch and where_a_finger_can_steer"), {1}, "reason=failed"),
    # 触れたまま走行に入ると、その間に動かした分だけ、いきなり切れる。離した直後に、十字キーの押しを通す。
    ("test_input_touch_race_starts_with_the_old_center", [rep(TOUCH_PY, SWIPE_ENTERS, "")], tool("test", "-k", "input_touch and starts_from_the_finger"), {1}, "reason=failed"),
    ("web_swipe_tap_becomes_the_cross", [rep(TOUCH_PY, SWIPE_KEEPS_ZERO, "        self.finger = None\n")], WEB_SWIPE, {1}, "failed=swipe.cross_is_dropped"),
    ("test_input_touch_release_is_not_covered", [rep(TOUCH_PY, SWIPE_KEEPS_ZERO, "        self.finger = None\n")], tool("test", "-k", "input_touch and keeps_zero"), {1}, "reason=failed"),
    # 十字の絵が読み込まれる前の大きさで、ガイドを置いたまま。走行中も、十字の絵が出たまま。
    ("web_swipe_guide_is_placed_too_early", [rep(TOUCH_PY, SWIPE_LOADS, "")], WEB_SWIPE, {1}, "failed=swipe.guide_place"),
    ("web_swipe_cross_stays", [rep(TOUCH_PY, SWIPE_HIDES_CROSS, "")], WEB_SWIPE, {1}, "failed=swipe.guide"),
    # スマホの形で開けていない（指で触れられず、画面上パッドも出ない）。合格にせず、回り切れない（2）にする。
    ("web_swipe_is_not_a_phone", [rep(WEBRUN_JS, "{ viewport: opt.phone, isMobile: true, hasTouch: true }", "{ viewport: opt.phone }")], WEB_SWIPE, {2}, "incomplete=swipe.no_runner_result"),
    # --- 操作設定：web-smoke の筋書き options（キーで替えて、読み直す）と、r_stick（右スティックで踏む） ---
    # 読み直すと戻る：保存は残っていて、読んでもいるが、使わない（操作設定と、音量を、1つずつ）。localStorage の中身だけを見る形では、通ってしまう。
    ("web_options_saved_controls_are_read_but_not_used", [SAVED_IS_READ_BUT_NOT_USED], WEB_OPTIONS, {1}, "problems=1 failed=options.sim_ids"),
    ("web_options_saved_volume_is_read_but_not_used", [rep(FLOW_PY, FLOW_VOLUMES, FLOW_VOLUMES.replace("saved.settings", "Settings()"))], WEB_OPTIONS, {1}, "problems=1 failed=options.sfx_volume"),
    # 閉じた時に、保存しない。読み直す前に、保存が消える（同じ文脈で開き直していない形）。
    ("web_options_are_not_saved", [rep(FLOW_PY, FLOW_KEEPS, '        notice = ""\n')], WEB_OPTIONS, {1}, "problems=3 failed=options.stored,options.sim_ids,options.sfx_volume"),
    ("web_options_storage_is_lost_before_the_reload", [rep(WEBRUN_JS, WEBRUN_RELOAD, "    await ask(() => window.localStorage.clear(), null);\n" + WEBRUN_RELOAD)], WEB_OPTIONS, {1}, "problems=2 failed=options.sim_ids,options.sfx_volume"),
    # 道具が、2度目に、開始の指定を渡す（保存した値を使わなくても、通る形）。道具が、直読みの回数の期待を、割り当てによらず、同じにする。
    (
        "test_web_smoke_options_are_opened_with_a_start",
        [rep(WEB_SMOKE_PY, '{"ticks": ticks, "script": menu_script}', '{"ticks": ticks, "script": menu_script, "start": OPTIONS_WANT.as_value()}')],
        tool("test", "-k", "web_smoke_options and no_start_to_the_second"), {1}, "passed=0 failed=1 ",
    ),
    ("test_web_smoke_stick_expects_direct_reads", [rep(WEB_SMOKE_PY, "want_direct = want_reads if pedals == PEDALS_TRIGGER else 0", "want_direct = want_reads")], tool("test", "-k", "web_smoke_clean_stick"), {1}, "passed=0 failed=1 "),
    # 割り当てが、入力アダプタへ届かない（トリガーのまま読む）。直読みを、使わない割り当てでも呼ぶ。右スティックの上下を、取り違える。
    ("web_stick_pedals_do_not_reach_the_adapter", [rep(FLOW_PY, FLOW_PEDALS, "        return PEDALS_TRIGGER\n")], WEB_STICK, {1}, "failed=r_stick.direct_reads,r_stick.pad_stage_3,r_stick.pad_stage_4,r_stick.speeds_up,r_stick.slows_down"),
    (
        "web_stick_direct_read_is_called_for_nothing", [rep(APP_PY, APP_DIRECT, "        direct = self.triggers.read()\n        direct = direct if pedals == PEDALS_TRIGGER else None\n")],
        WEB_STICK, {1}, "problems=1 failed=r_stick.direct_reads",
    ),
    ("web_stick_up_and_down_are_swapped", [rep(PYXEL_INPUT_PY, "            stick = btnv(self._pedal_stick_axis)", "            stick = -btnv(self._pedal_stick_axis)")], WEB_STICK, {1}, "failed=r_stick.pad_stage_3,r_stick.pad_stage_4,"),
    # --- リプレイを録ること（cp_core/replay.py。段2 区切り1）：test ---
    # 真偽の印が、録るtickの値だけになる（1〜2 tickだけの作動が、消える）。表の刻みを変えても、量子化が付いてくる（ずれた値を、別に書いた式が拾う）。
    ("test_replay_marks_are_only_of_the_recorded_tick", [rep(REPLAY_PY, REPLAY_GATHERS, "        self._marks = list(now)\n")], tool("test", "-k", "test_replay and every_field"), {1}, "reason=failed"),
    ("test_replay_step_of_the_wheel_is_changed", [REPLAY_ANOTHER_STEER], tool("test", "-k", "test_replay and every_field"), {1}, "passed=0 failed=4 "),
    # 前後と左右の加速度は、同じ刻み。左右の行だけを変えても、量子化が付いてくること（前後の行で代わりにしていると、通る）と、表だけの誤りを、数で書いた表が拾うこと。
    ("test_replay_step_of_one_acceleration_is_changed", [rep(REPLAY_PY, REPLAY_ACCEL_LAT, REPLAY_ACCEL_LAT.replace("125", "250"))], tool("test", "-k", "test_replay and every_field"), {1}, "passed=0 failed=4 "),
    ("test_replay_range_of_one_acceleration_is_changed", [rep(REPLAY_PY, REPLAY_ACCEL_LAT, REPLAY_ACCEL_LAT.replace('"high": 127', '"high": 126'))], tool("test", "-k", "test_replay and table_of_the_design"), {1}, "passed=0 failed=1 "),
    # 補間しない印が、次の次の回分に付く。戻す前に溜めた灯が、戻した後の回分に残る。
    (
        "test_replay_the_mark_of_a_return_is_one_sample_late",
        [rep(REPLAY_PY, REPLAY_USES_UP, "        self._late = self._jump\n" + REPLAY_USES_UP), rep(REPLAY_PY, REPLAY_JUMP_FIELD, REPLAY_JUMP_FIELD.replace("self._jump", 'getattr(self, "_late", False)'))],
        tool("test", "-k", "test_replay and not_to_blend"), {1}, "passed=0 failed=6 ",
    ),
    ("test_replay_marks_before_a_return_are_kept", [rep(REPLAY_PY, REPLAY_RETURNS, "        self._jump = True\n")], tool("test", "-k", "test_replay and not_to_blend"), {1}, "passed=2 failed=4 "),
    # 頭を捨てるときに、出来事を、頭の状態へ当てない（7周目から後の、周の数とベストが、走行中と違う）。
    ("test_replay_dropped_events_do_not_reach_the_head", [rep(REPLAY_PY, REPLAY_APPLIES, "")], tool("test", "-k", "test_replay and last_five_laps"), {1}, "passed=0 failed=2 "),
    # ライン待ちの間に、コース中央へ戻しても、無効にする（実物の周回判定は、何もしない）。
    ("test_replay_a_return_before_the_line_voids_the_head", [rep(REPLAY_PY, REPLAY_VOIDS, "    if event.kind == RECOVER:\n")], tool("test", "-k", "test_replay and waits_for_the_line"), {1}, "passed=0 failed=1 "),
    # 長さの上限が効かない。出来事の数の上限が効かない。10分を超える周を終えたら、その周を、まるごと捨てる。残す長さの線が、1回分だけ低い。
    ("test_replay_limit_does_nothing", [rep(REPLAY_PY, REPLAY_LIMITS, "        while False:\n")], tool("test", "-k", "test_replay and never_starts_a_lap"), {1}, "passed=0 failed=2 "),
    ("test_replay_limit_of_events_does_nothing", [rep(REPLAY_PY, REPLAY_LIMITS, "        while self.count > COUNT_MAX:\n")], tool("test", "-k", "test_replay and limit_of_events"), {1}, "passed=0 failed=2 "),
    ("test_replay_a_long_lap_is_dropped_whole", [rep(REPLAY_PY, REPLAY_KEEPS_HALF, "False")], tool("test", "-k", "test_replay and more_than_ten_minutes"), {1}, "passed=0 failed=1 "),
    ("test_replay_keeps_one_sample_less_than_half", [rep(REPLAY_PY, "COUNT_KEEP = 6_000 ", "COUNT_KEEP = 5_999 ")], tool("test", "-k", "test_replay and wait_before_the_first_lap"), {1}, "passed=2 failed=1 "),
    # 周の始まり（ラインを初めて越えた所）を、「次の周の始まり」に数えない。スタート前に長く止まっていた回が、周の始まりまで捨てられない。
    ("test_replay_the_first_start_is_not_a_place_to_cut", [rep(REPLAY_PY, REPLAY_AHEAD, REPLAY_AHEAD.replace("LAP_STARTS", "LAP_ENDS"))], tool("test", "-k", "test_replay and wait_before_the_first_lap"), {1}, "passed=1 failed=2 "),
    # 音の判定を見ずに、当たり始めを、全部録る。最後の回分より後の出来事を、寄せない。
    ("test_replay_every_hit_is_recorded", [rep(REPLAY_PY, REPLAY_CONTACT, "        if sim.impact > 0.0:\n")], tool("test", "-k", "test_replay and would_be_heard"), {1}, "passed=0 failed=1 "),
    ("test_replay_events_stay_after_the_end", [rep(REPLAY_PY, REPLAY_CLAMP, "            tick, sub = event.tick, event.sub\n")], tool("test", "-k", "test_replay and move_to_it"), {1}, "passed=0 failed=1 "),
    # ラインを越えた時刻を、四捨五入する（tickの境目のすぐ後に越えると、再生で、周が1 tick早く替わる）。
    ("test_replay_crossing_time_is_rounded", [rep(REPLAY_PY, REPLAY_CROSSING, "round(event.time_s * TICK_HZ * SUBS)")], tool("test", "-k", "test_replay and same_tick_as_in_the_race"), {1}, "passed=3 failed=1 "),
    # 録る係が、世界に触れる。視点の回す角の上限が、量子化の範囲を超える（出荷するデータと、試験用データを重ねた組の、両方で落ちる）。
    ("test_replay_recording_moves_the_car", [rep(REPLAY_PY, REPLAY_GATHERS, REPLAY_GATHERS + "        sim.car.x += 1e-4\n")], tool("test", "-k", "test_replay and does_not_touch"), {1}, "passed=0 failed=3 "),
    ("test_replay_a_view_turns_beyond_the_range", [rep(CAMERAS_JSON, '"slip_max_deg": 30.0', '"slip_max_deg": 35.0')], tool("test", "-k", "test_replay and fits_in_the_range"), {1}, "passed=0 failed=2 "),
    # 音の判定が、効果音の止めの後の、縁石の値を返す（再生で、同じ止めが2度掛かる）。
    (
        "test_audio_model_judge_gives_the_kerb_after_the_hold", [rep(AUDIO_MODEL_PY, JUDGE_KERB, JUDGE_KERB.replace(">= values.kerb_wheels", ">= values.kerb_wheels and self._contact_wait == 0"))],
        tool("test", "-k", "audio_model_judge and before_the_hold"), {1}, "passed=0 failed=1 ",
    ),
    # 画面の状態へのつなぎ込み：ポーズを開くと、録る係の判定が、始まりに戻る。TITLE で捨てた走りが、直前の走りに入る。1秒たたない走りが、
    # 直前の走りを消す。コース中央へ戻したことを、伝えない。
    ("test_flow_replay_pause_starts_the_judge_over", [rep(FLOW_PY, FLOW_OPENS_PAUSE, FLOW_OPENS_PAUSE + "            self._recorder._judge.start_over()\n")], tool("test", "-k", "flow_records and through_a_pause"), {1}, "passed=0 failed=1 "),
    (
        "test_flow_replay_title_replaces_the_last_run", [rep(FLOW_PY, FLOW_TO_TITLE, FLOW_TO_TITLE + "            self._last_replay = self._recorder.finish() or self._last_replay\n")],
        tool("test", "-k", "flow_title_and_restart"), {1}, "passed=0 failed=1 ",
    ),
    ("test_flow_replay_short_run_erases_the_last_one", [rep(FLOW_PY, FLOW_LAST_RUN, "made")], tool("test", "-k", "flow_the_last_run"), {1}, "passed=0 failed=1 "),
    ("test_flow_replay_return_is_not_told", [rep(FLOW_PY, FLOW_TELLS_RETURN, "")], tool("test", "-k", "flow_return_to_track_is_recorded"), {1}, "passed=0 failed=1 "),
    # --- 録ったリプレイの写し：fingerprint、fingerprint --update、test ---
    # 録る値だけが変わる（真偽の印が、録るtickの値だけになる）。世界も、形の表も同じなので、落とすのは、リプレイの写しだけ。問題は、筋書きごとに1件（回分の要約値）。
    (
        "fingerprint_replay_values_changed", [rep(REPLAY_PY, REPLAY_GATHERS, "        self._marks = list(now)\n")],
        FINGERPRINT, {1}, f"replays={REPLAY_COUNT} problems={REPLAY_COUNT} failed=replay env=",
    ),
    # 形の表を変えて、形式バージョンを上げ忘れる。取り直しは、何も書かない。上げてあれば、書く。版だけを上げて、写しを取り直さない。
    ("fingerprint_replay_shape_changed_without_a_new_format", [REPLAY_ANOTHER_STEER], tool("fingerprint", "--update"), {1}, "updated=0 reason=version_not_raised versions=1"),
    ("control_fingerprint_replay_shape_changed_with_a_new_format", [REPLAY_ANOTHER_STEER, REPLAY_FORMAT_RAISED], tool("fingerprint", "--update"), {0}, f"fingerprint: OK updated={SNAPSHOT_COUNT} changed="),
    ("fingerprint_replay_format_raised_without_the_snapshot", [REPLAY_FORMAT_RAISED], FINGERPRINT, {1}, "problems=1 failed=replay env="),
    # 写しが無い、JSONとして読めない。黙って作らない。
    ("fingerprint_replay_snapshot_deleted", [rm(REPLAY_JSON)], FINGERPRINT, {2}, "reason=no_snapshot missing=replay.json"),
    ("fingerprint_replay_snapshot_is_not_json", [first_char(REPLAY_JSON)], FINGERPRINT, {2}, "reason=no_snapshot missing=replay.json"),
    # 道具の側を壊す：リプレイを写しと照らさない。写しが無くても、合格にする（照らす相手の代わりに、いまの値を使う）。上げ忘れを見ない。守りのテストが、写しを見ない道具を拾う。
    ("test_fingerprint_replay_is_not_compared", [rep(FINGERPRINT_PY, REPLAYS_COMPARED, "    replay_lines = []\n")], tool("test", "-k", "test_fingerprint_check_fails_on_a_replay_change"), {1}, "passed=0 failed=1 "),
    (
        "test_fingerprint_replay_missing_snapshot_passes",
        [
            rep(FINGERPRINT_PY, SNAPSHOTS_MISSING, '    if [name for name in missing if name != "replay.json"]:\n'),
            rep(FINGERPRINT_PY, REPLAYS_COMPARED, REPLAYS_COMPARED.replace("recorded_replays, ", "recorded_replays or replays, ")),
        ],
        tool("test", "-k", "test_fingerprint and with_a_missing_snapshot"), {1}, "passed=2 failed=1 ",
    ),
    (
        "test_fingerprint_replay_forgotten_format_goes_through", [rep(REPLAY_SNAPSHOT_PY, REPLAY_NOT_RAISED, "    if True:\n")],
        tool("test", "-k", "test_fingerprint and the_format_did_not"), {1}, "passed=0 failed=2 ",
    ),
    # 筋書きの値が壊れた写しでは、形の表も読まない（壊れた写しを取り直すときに、上げ忘れを見逃す）。
    (
        "test_fingerprint_replay_broken_snapshot_hides_a_forgotten_format", [rep(FINGERPRINT_PY, "replay_snapshot.read_shape(root)", "replay_snapshot.read_snapshot(root)")],
        tool("test", "-k", "test_fingerprint and scenarios_of_the_snapshot_are_broken"), {1}, "passed=0 failed=1 ",
    ),
    # コースの範囲が、左の壁だけを見る（左回りのコースの、外側の壁が、範囲の外）。もう無いコースの版を引くと、例外になる。
    ("test_track_bounds_miss_the_right_wall", [rep(TRACK_PY, "max(*left_z, *right_z)", "max(left_z)")], tool("test", "-k", "track_bounds"), {1}, "reason=failed"),
    ("test_data_version_of_a_missing_table_is_an_error", [rep(DATADEFS_PY, "self._entries.get(table, {})", "self._entries[table]")], tool("test", "-k", "datadefs_data_version"), {1}, "passed=0 failed=1 "),
    # --- リプレイの再生（cp_core/playback.py。段2 区切り2）と、車輪の回転の元、結論から音を作る口：test ---
    # 向きを折り返さずにつなぐ（向き0をまたぐ所で、逆に1周回る）。前へ動いた距離が、後退で増える。
    ("test_playback_heading_is_not_folded", [rep(PLAYBACK_PY, PLAYBACK_FOLDS, "    return after - before\n")], tool("test", "-k", "playback_is_made_of_the_recorded"), {1}, "reason=failed"),
    (
        "test_playback_rolls_forwards_in_reverse", [rep(PLAYBACK_PY, PLAYBACK_ROLLS, PLAYBACK_ROLLS.replace("+= ", "+= abs(").replace("\n", ")\n"))],
        tool("test", "-k", "playback_is_made_of_the_recorded"), {1}, "passed=3 failed=1 ",
    ),
    # 補間しない印を見ない（戻す前と後の間を、直線でつなぐ）。印の所の速さを、片側だけで出さない。印の所の、ギアの差で、変速の音を鳴らす。
    ("test_playback_blends_across_a_return", [rep(PLAYBACK_PY, PLAYBACK_CUTS, '*(False for _ in columns["flags"][1:])')], tool("test", "-k", "playback_does_not_blend"), {1}, "passed=0 failed=3 "),
    ("test_playback_speed_uses_both_sides_of_a_return", [rep(PLAYBACK_PY, PLAYBACK_SPEED, PLAYBACK_BOTH_SIDES)], tool("test", "-k", "playback_does_not_blend"), {1}, "passed=0 failed=3 "),
    (
        "test_playback_a_return_sounds_like_a_shift", [rep(PLAYBACK_PY, PLAYBACK_ENTERS, "index != before // self._gap")],
        tool("test", "-k", "playback_does_not_blend"), {1}, "passed=0 failed=3 ",
    ),
    # 間のtickで、次の回分の、ギアと、灯、印、アクセルを、先に出す（録ったtickでは、同じ値）。
    (
        "test_playback_the_next_sample_shows_early",
        [rep(PLAYBACK_PY, PLAYBACK_KEEPS_GEAR, PLAYBACK_KEEPS_GEAR.replace("here.gear", "there.gear")), rep(PLAYBACK_PY, PLAYBACK_KEEPS_COMMAND, PLAYBACK_KEEPS_COMMAND.replace("here.", "there."))],
        tool("test", "-k", "playback_looks_like"), {1}, "passed=0 failed=4 ",
    ),
    # 外から止めても、直前のtickの音の値が残る（止めている間、同じ効果音が鳴り直す）。
    ("test_playback_pause_leaves_the_sound", [rep(PLAYBACK_PY, PLAYBACK_PAUSES, "        self._paused = True\n")], tool("test", "-k", "playback_pause_silences"), {1}, "passed=0 failed=1 "),
    # 端に着いても、一時停止にならない。終わりで止まった後、速さを替えても、動かない。
    ("test_playback_does_not_pause_at_the_end", [rep(PLAYBACK_PY, PLAYBACK_STOPS, "        self._sounding = ")], tool("test", "-k", "playback_moves_by_its_speed"), {1}, "passed=0 failed=6 "),
    (
        "test_playback_a_new_speed_does_not_start_it", [rep(PLAYBACK_PY, PLAYBACK_STARTS, PLAYBACK_STARTS.split("\n")[0] + "\n")],
        tool("test", "-k", "playback_changing_the_speed"), {1}, "passed=0 failed=1 ",
    ),
    # 出来事を、ちょうどの時刻で当てない（1つ前の状態のまま）。周の頭を、切り捨てる（止めたまま頭出しすると、1つ前の周が出続ける）。終えた周を、戻しても消さない。
    ("test_playback_an_event_is_applied_late", [rep(PLAYBACK_PY, PLAYBACK_APPLIED, PLAYBACK_APPLIED.replace(", at)", ", at - 1)"))], tool("test", "-k", "playback_applies_the_events"), {1}, "passed=0 failed=1 "),
    ("test_playback_heads_of_the_laps_are_cut_down", [rep(PLAYBACK_PY, PLAYBACK_HEADS, "at // AT_PER_POS")], tool("test", "-k", "playback_a_jump_while_it_stands"), {1}, "passed=0 failed=1 "),
    ("test_playback_the_finished_lap_stays_after_a_return", [rep(PLAYBACK_PY, PLAYBACK_CLEARS, "            elif event.kind == RESYNC:\n")], tool("test", "-k", "playback_shows_the_laps"), {1}, "passed=0 failed=1 "),
    # 等速でないときも、音を返す。接触を、続く2 tickで、2度鳴らす。
    ("test_playback_is_heard_at_every_speed", [rep(PLAYBACK_PY, PLAYBACK_SOUNDS, "        self._sounding = self._pos != before\n")], tool("test", "-k", "playback_is_heard_only"), {1}, "passed=0 failed=1 "),
    ("test_playback_a_contact_sounds_twice", [rep(PLAYBACK_PY, PLAYBACK_CONTACTS, PLAYBACK_CONTACTS.replace("before)", "before - 1)"))], tool("test", "-k", "playback_hears_each_contact"), {1}, "passed=0 failed=1 "),
    # 照会へ、前回の区間を、離れていても渡す。いつも渡さない（遅い）。録ったセッティングを、車の値に当てない。
    (
        "test_playback_hint_is_given_from_far_away", [rep(PLAYBACK_PY, PLAYBACK_HINT, " if self._near is not None else None\n")],
        tool("test", "-k", "playback_asks_the_course"), {1}, "passed=0 failed=1 ",
    ),
    ("test_playback_hint_is_never_given", [rep(PLAYBACK_PY, PLAYBACK_HINT, " if False else None\n")], tool("test", "-k", "playback_asks_the_course"), {1}, "passed=0 failed=1 "),
    ("test_playback_setup_is_ignored", [rep(PLAYBACK_PY, PLAYBACK_SETUP, 'data.entry("cars", car.car_id)')], tool("test", "-k", "playback_uses_the_car"), {1}, "passed=0 failed=1 "),
    # 画面の状態の積み上げ：ポーズ中も進む、後退と横滑りでも増える、新しい世界で0に戻らない。映すものへ、渡さない（車輪が回らない。道具では見えない）。
    (
        "test_flow_rolled_goes_on_under_the_pause",
        [rep(FLOW_PY, FLOW_WAITS, FLOW_WAITS + "        self._rolled += self.session.car.vx / TICK_HZ if self.session is not None else 0.0\n")],
        tool("test", "-k", "flow_the_rolled_distance and holds_while"), {1}, "passed=0 failed=1 ",
    ),
    ("test_flow_rolled_never_goes_down", [rep(FLOW_PY, FLOW_ROLLS, FLOW_ROLLS.replace("car.vx", "car.speed"))], tool("test", "-k", "flow_the_rolled_distance and holds_while"), {1}, "passed=0 failed=1 "),
    ("test_flow_rolled_stays_in_a_new_world", [rep(FLOW_PY, FLOW_ROLLED_AGAIN, "        self._forget_the_run()\n")], tool("test", "-k", "flow_the_rolled_distance and new_world"), {1}, "passed=0 failed=1 "),
    ("test_shown_in_the_race_loses_the_rolled_distance", [rep(FLOW_PY, FLOW_SHOWS_THE_RACE, FLOW_SHOWS_THE_RACE.replace("self._rolled", "0.0"))], tool("test", "-k", "shown_in_the_race"), {1}, "passed=0 failed=1 "),
    # 結論から音を作る口が、縁石の止めを掛けない（再生で、縁石が、効果音を切る）。
    (
        "test_audio_model_request_does_not_hold_the_kerb", [rep(AUDIO_MODEL_PY, KERB_HOLDS, "        if True:\n")],
        tool("test", "-k", "audio_model_request and keeps_the_kerb"), {1}, "passed=0 failed=1 ",
    ),
    # --- リプレイの画面（cp_core/replay_screen.py、flow.py、shown.py。段2 区切り3）：test ---
    # 録れていないのに REPLAY を並べる。いま終えた走りが短くて録れていないのに、前の走りが残っていれば、並べる（別の走りのリザルトから、前の走りが出る）。
    ("test_replay_screen_is_offered_without_a_recording", [rep(FLOW_PY, FLOW_OFFERS_REPLAY, "replay=True")], tool("test", "-k", "replay_screen_is_offered"), {1}, "passed=0 failed=1 "),
    (
        "test_replay_screen_is_offered_for_the_run_before", [rep(FLOW_PY, FLOW_OFFERS_REPLAY, "replay=(made or self._last_replay) is not None")],
        tool("test", "-k", "replay_screen_is_offered"), {1}, "passed=0 failed=1 ",
    ),
    # 抜けた後の、リザルトのカーソルが、始めの項目へ戻る。操作設定を閉じたときに、下の画面のカーソルを残す（決定をくり返しても、操作設定が開き続ける）。
    ("test_replay_screen_leaves_to_the_first_row", [rep(FLOW_PY, FLOW_CLOSE, FLOW_CLOSE + "        self._point(0)\n")], tool("test", "-k", "replay_screen_goes_back"), {1}, "passed=0 failed=2 "),
    ("test_flow_options_leave_the_cursor_below", [rep(FLOW_PY, FLOW_POINTS_FIRST, "")], tool("test", "-k", "flow_options_open_over"), {1}, "passed=0 failed=4 "),
    # リプレイが、下のリザルトを覆わない（リザルトの字の上に、再生の帯が出る）。
    ("test_flow_replay_does_not_cover_the_result", [rep(FLOW_PY, FLOW_COVERS_REPLAY, FLOW_COVERS_REPLAY.replace("REPLAY: True", "REPLAY: False"))], tool("test", "-k", "flow and from_the_bottom_up"), {1}, "passed=0 failed=1 "),
    # 操作のメニューを開いても、止まらない。閉じると、等速に替わる（等速だった回だけは、通る）。端でも動き出す。
    ("test_replay_menu_does_not_stop_the_playback", [rep(FLOW_PY, FLOW_HOLDS_REPLAY, "")], tool("test", "-k", "replay_menu_stops"), {1}, "passed=0 failed=18 "),
    ("test_replay_menu_goes_on_at_the_normal_speed", [rep(REPLAY_SCREEN_PY, REPLAY_GOES_ON, "            self._playback.toggle()\n")], tool("test", "-k", "replay_menu_stops"), {1}, "passed=3 failed=15 "),
    ("test_replay_menu_starts_what_stood_still", [rep(REPLAY_SCREEN_PY, "        if self._goes_on:\n", "        if True:\n")], tool("test", "-k", "replay_menu_leaves_what"), {1}, "reason=failed"),
    ("test_playback_resume_runs_past_the_edge", [rep(PLAYBACK_PY, PLAYBACK_RESUMES, "        self._paused, self._sounding = False, False\n")], tool("test", "-k", "playback_resume"), {1}, "passed=0 failed=6 "),
    # タブが隠れても、止まらない。
    ("test_replay_screen_plays_on_in_a_hidden_tab", [rep(FLOW_PY, FLOW_TAB_HOLDS, "        return False\n")], tool("test", "-k", "replay_screen_stops_when or empties_the_press"), {1}, "passed=0 failed=7 "),
    # Enter が、メニューを開くのと、再生の、両方に効く。順を替えて、再生だけに効く（メニューが、開かない）。
    (
        "test_replay_screen_enter_opens_the_menu_and_plays",
        [rep(FLOW_PY, FLOW_REPLAY_STEP, FLOW_REPLAY_STEP + '            if "confirm" in frame.pressed and self._replay is not None:\n                self._replay.playback.toggle()\n')],
        tool("test", "-k", "replay_screen_one_press"), {1}, "reason=failed",
    ),
    (
        "test_replay_screen_looks_at_the_play_button_first", [rep(REPLAY_SCREEN_PY, REPLAY_ORDER, '("back", "confirm", "pause", "view", "shift_up")')],
        tool("test", "-k", "replay_screen_picks or replay_screen_one_press"), {1}, "passed=5 failed=3 ",
    ),
    # リプレイのカメラが、走行の視点に入る（次の決定で、保存される）。
    (
        "test_replay_screen_camera_becomes_the_viewpoint", [rep(FLOW_PY, FLOW_REPLAY_ACTS, FLOW_REPLAY_ACTS + "            self.viewpoint = self._replay.camera\n")],
        tool("test", "-k", "replay_screen_touches"), {1}, "passed=0 failed=1 ",
    ),
    # 映すもの：DRIFT CAM を見ない。前の走行が残した値（回す角、積み上げ）を読む。走行の視点から描く。どれも、道具では見えない。
    (
        "test_shown_in_the_replay_ignores_the_drift_camera", [rep(FLOW_PY, FLOW_SHOWS_THE_REPLAY, FLOW_SHOWS_THE_REPLAY.replace("self._turned(moment.turn)", "moment.turn"))],
        tool("test", "-k", "shown_in_the_replay_follows"), {1}, "passed=1 failed=1 ",
    ),
    (
        "test_shown_in_the_replay_reads_the_race_before",
        [rep(FLOW_PY, FLOW_SHOWS_THE_REPLAY, FLOW_SHOWS_THE_REPLAY.replace("self._turned(moment.turn), moment.rolled", "self.view_turn, self._rolled"))],
        tool("test", "-k", "shown_in_the_replay_follows"), {1}, "passed=0 failed=2 ",
    ),
    (
        "test_shown_in_the_replay_uses_the_viewpoint_of_the_race", [rep(FLOW_PY, FLOW_SHOWS_THE_REPLAY, FLOW_SHOWS_THE_REPLAY.replace("self._replay.camera", "self.viewpoint"))],
        tool("test", "-k", "shown_in_the_replay_follows"), {1}, "passed=0 failed=2 ",
    ),
    # 時点の値が、カメラを回す角を落とす。走行の絵と、画素で比べると、見える（比べが、空振りしていないこと）。
    ("test_replay_picture_loses_the_turn_of_the_camera", [rep(PLAYBACK_PY, PLAYBACK_TURN, "turn=0.0")], tool("test", "-k", "test_replay_picture"), {1}, "reason=failed"),
    # 略図が、前のコースのまま。HUDに、終えた周のラップが出ない。
    ("test_replay_screen_keeps_the_map_of_another_course", [rep(FLOW_PY, FLOW_MAPS_REPLAY, "")], tool("test", "-k", "replay_screen_draws_the_map"), {1}, "passed=0 failed=1 "),
    ("test_replay_screen_hud_forgets_the_finished_lap", [rep(REPLAY_SCREEN_PY, REPLAY_HUD, REPLAY_HUD.replace("moment.finished", "None"))], tool("test", "-k", "replay_screen_shows_the_hud"), {1}, "passed=2 failed=1 "),
    # 再生の帯：進みの棒が逆。案内の行が、消えない。境目が、1 ms ずれる。帯が、略図に掛かる。メニューの囲みが、帯に掛かる（どちらも、文字は重ならない）。
    ("test_screens_replay_bar_runs_backwards", [rep(SCREENS_PY, BAND_FILLED, BAND_FILLED.replace("view.pos_ms", "(view.length_ms - view.pos_ms)"))], tool("test", "-k", "screens_replay_progress"), {1}, "passed=2 failed=4 "),
    ("test_screens_replay_guide_never_goes_away", [rep(SCREENS_PY, BAND_GUIDED, "    guided = True\n")], tool("test", "-k", "screens_replay_guide"), {1}, "passed=4 failed=2 "),
    ("test_screens_replay_guide_stays_a_moment_too_long", [rep(SCREENS_PY, BAND_GUIDED, BAND_GUIDED.replace("<", "<="))], tool("test", "-k", "screens_replay_guide"), {1}, "passed=5 failed=1 "),
    ("test_screens_replay_band_touches_the_map", [rep(SCREENS_PY, "BAND_LEFT, BAND_BOTTOM, BAND_W = 76, 238, 154", "BAND_LEFT, BAND_BOTTOM, BAND_W = 73, 238, 154")], tool("test", "-k", "screens_replay_the_band"), {1}, "passed=0 failed=1 "),
    ("test_screens_replay_menu_touches_the_band", [rep(SCREENS_PY, "REPLAY_MENU_BOX = (96, 60, 128, 94)", "REPLAY_MENU_BOX = (96, 117, 128, 94)")], tool("test", "-k", "screens_replay_the_band"), {1}, "passed=0 failed=1 "),
    # アプリが、音の値が無い更新に、前の値を渡す（メニューや一時停止の間も、鳴り続ける）。リプレイの画面も、debug に差し替える。守りのテストで拾う。
    (
        "test_screens_app_repeats_the_last_sound_of_the_replay",
        [SOUND_OF_THE_REPLAY_GOES_ON],
        tool("test", "-k", "screens and asks_for_the_sound"), {1}, "passed=0 failed=1 ",
    ),
    # 開いているリプレイの要約：速さを、並びの番号で出す。アプリが、直前の走りから写す（守りのテストで拾う。道具からは見えない）。
    ("test_replay_screen_sums_up_the_number_of_the_speed", [rep(REPLAY_SCREEN_PY, '"speed": SPEEDS[playback.speed]', '"speed": playback.speed')], tool("test", "-k", "replay_screen_sums_up"), {1}, "passed=0 failed=1 "),
    ("test_options_app_copies_the_last_run_into_the_result", [REPLAY_COPIED_FROM_THE_LAST_RUN], tool("test", "-k", "options and app_reports_the_start"), {1}, "passed=0 failed=1 "),
    # 処理時間の分け方：アプリが、いつも走行の名を渡す。慣らしを除かない。
    ("test_perf_app_names_the_race_on_every_screen", list(TIMES_ALL_IN_THE_RACE), tool("test", "-k", "test_perf and app_passes_the_screen"), {1}, "passed=0 failed=1 "),
    ("test_perf_times_of_a_screen_hold_the_warmup", [rep(PERF_PY, "zip(self._update_screens, self._update_ms))[self.warmup_ticks:]", "zip(self._update_screens, self._update_ms))")], tool("test", "-k", "test_perf and divided_by_the_screen"), {1}, "passed=0 failed=1 "),
    (
        "test_app_shows_the_debug_over_the_replay", [rep(APP_PY, DEBUG_IN_PLACE, DEBUG_IN_PLACE.replace("name == SCREEN_RACE", 'name in (SCREEN_RACE, "replay")'))],
        tool("test", "-k", "screens and every_view_of_the_flow"), {1}, "passed=0 failed=1 ",
    ),
    # 描く口が、受けたカメラを使わずに、名と車の姿勢から作る。判定の後に、見え方を戻す所だけが、同じ誤り（いまのカメラでは、同じ値になるので、道具では見えない）。
    (
        "test_render_draw_makes_the_camera_from_the_name", [rep(RENDER_PY, DRAW_LAYERS, DRAW_LAYERS + "        eye_pose = self.pose(view, car)\n")],
        tool("test", "-k", "render_draws_and_judges_from"), {1}, "passed=0 failed=1 ",
    ),
    (
        "test_render_judge_restores_with_the_camera_of_the_name", [rep(RENDER_PY, JUDGE_RESTORE, JUDGE_RESTORE.replace("eye_pose", "self.pose(view, car)"))],
        tool("test", "-k", "render_draws_and_judges_from"), {1}, "passed=0 failed=1 ",
    ),
]


def plant(work: Path, faults) -> None:
    """複製の上で壊す。壊す所が見つからなければ RuntimeError（このスクリプトの件が古くなっている）。"""
    for kind, path, *rest in faults:
        target = work / path
        if kind == "replace":
            text = target.read_text(encoding="utf-8")
            if text.count(rest[0]) != 1:
                raise RuntimeError(f"{path}: 壊す所が {text.count(rest[0])} か所に当たった（1か所のはず）")
            if rest[0] == rest[1]:
                raise RuntimeError(f"{path}: 置き換えても、文が変わらない（壊し方の元の文字が、古くなっている）")
            target.write_text(text.replace(rest[0], rest[1]), encoding="utf-8")
        elif kind == "append":
            target.write_text(target.read_text(encoding="utf-8") + rest[0], encoding="utf-8")
        elif kind == "write":
            if target.exists():
                raise RuntimeError(f"{path}: 置くはずのファイルが既にある")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rest[0], encoding="utf-8")
        elif kind == "write_bytes":
            if target.exists():
                raise RuntimeError(f"{path}: 置くはずのファイルが既にある")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(rest[0])
        elif kind == "delete":
            target.unlink()
        elif kind == "delete_tree":
            if not target.is_dir() or target.is_symlink():
                raise RuntimeError(f"{path}: 消すはずのディレクトリが無い")
            shutil.rmtree(target)
        elif kind == "delete_glob":
            hits = sorted(work.glob(path))
            if not hits:
                raise RuntimeError(f"{path}: 消すファイルが1つも無い")
            for hit in hits:
                hit.unlink()
        elif kind == "drop_line":
            lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
            hits = [line for line in lines if rest[0] in line]
            if len(hits) != 1:
                raise RuntimeError(f"{path}: 消す行が {len(hits)} 行に当たった（1行のはず）")
            target.write_text("".join(line for line in lines if rest[0] not in line), encoding="utf-8")
        elif kind == "first_char":
            text = target.read_text(encoding="utf-8")
            target.write_text(("=" if text[0] != "=" else "#") + text[1:], encoding="utf-8")
        else:
            raise RuntimeError(f"知らない壊し方：{kind}")


class Backup:
    """1件ぶんの、壊す前の姿。壊し方が触る所だけを覚えて、元へ戻す（壊す所が当たるかだけを見る形で、複製を使い回すため）。

    覚えるのは、ファイル（中身）、リンク（指す先。中身は触らない）、ディレクトリ（下のファイルの全部）、無い（いちばん上の、無いディレクトリ）。
    """

    def __init__(self, work: Path) -> None:
        self.work = work
        self.saved = []  # (道, 種類, 中身)。覚えた順

    def keep(self, faults) -> None:
        """faults の触る所を、壊す前に、全部覚える。"""
        for kind, path, *_ in faults:
            for target in sorted(self.work.glob(path)) if kind == "delete_glob" else [self.work / path]:
                self._keep_one(target)

    def _keep_one(self, target: Path) -> None:
        if target.is_symlink():
            self.saved.append((target, "link", os.readlink(target)))
        elif target.is_dir():
            self.saved.append((target, "tree", {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}))
        elif target.is_file():
            self.saved.append((target, "file", target.read_bytes()))
        else:
            while not target.parent.exists():
                target = target.parent
            self.saved.append((target, "missing", None))

    def restore(self) -> None:
        """覚えた所を、逆の順に、元へ戻す。"""
        for target, kind, content in reversed(self.saved):
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
            if kind == "link":
                target.symlink_to(content, target_is_directory=True)
            elif kind == "file":
                target.write_bytes(content)
            elif kind == "tree":
                target.mkdir()
                for rel, data in content.items():
                    (target / rel).parent.mkdir(parents=True, exist_ok=True)
                    (target / rel).write_bytes(data)


def tree_state(work: Path) -> dict:
    """複製の中の、全部のファイルの中身の要約値と、リンクの指す先。リンクの中へは入らない。"""
    state = {}
    for folder, dirs, names in os.walk(work):
        for name in [*names, *dirs]:
            path = Path(folder) / name
            if path.is_symlink():
                state[path.relative_to(work).as_posix()] = "-> " + os.readlink(path)
            elif path.is_file():
                state[path.relative_to(work).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return state


def plant_only(cases: list, work: Path) -> tuple:
    """道具を回さずに、全部の件の壊し方を、1つの複製（work）に、順に当てる。返すのは ([(件の名, 当たらなかった理由)], 戻し切れなかった道の並び)。

    1件ごとに、触った所を元へ戻す（当たらなかった件も）。最後に、複製の全体が、始めと同じかを見る（戻し漏れがあると、後の件の当たりが、
    前の件の壊し方に頼る）。
    """
    before, errors = tree_state(work), []
    for name, faults, *_ in cases:
        backup = Backup(work)
        backup.keep(faults)
        try:
            plant(work, faults)
        except (RuntimeError, OSError) as exc:
            errors.append((name, str(exc)))
        backup.restore()
    after = tree_state(work)
    return errors, sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def copy_repo(work: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__")
    for item in COPY_ITEMS:
        source, target = ROOT / item, work / item
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=ignore)
        else:
            shutil.copyfile(source, target)
    # ランタイムの写し（約45 MB）は複製せず、リンクを置く。複製の中の道具は、ここを読むだけ
    # （取得して書き込む `fetch_runtime.py` は、--check を付けた形でしか回さない）。
    if (ROOT / RUNTIME_CACHE).is_dir():
        (work / RUNTIME_CACHE).symlink_to(ROOT / RUNTIME_CACHE, target_is_directory=True)


def last_line(out: str, err: str) -> str:
    """道具の最後の1行。標準出力に何も無ければ、標準エラーの最後の行。"""
    for text in (out, err):
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return "(no output)"


PLANT_ERROR = "plant-error"  # 壊す所が見つからなかった件の、終了コードの欄に入れる語
VERDICT_OK = "ok"
VERDICT_PLANT_ERROR = "COULD NOT PLANT"
PART_MAX = 9  # --part で分ける数の上限


def is_timed(cmd) -> bool:
    """時間に頼る件か。ブラウザ版の煙テスト、本番と同じ経路の run（--realtime）、音の回帰（実時間で鳴らして録る）、全体の検証（どれも含む）、
    全部のテスト（-k で絞らない test）。

    時間に頼る件は、1件ずつ回す。並列に回すと、毎秒の回数や、処理時間の線が揺れて、壊さない件が落ちる。全部のテストは、それだけでCPUを使い切る
    （組に分けて同時に回す）ので、4件並べると、1件で約80秒のものが約300秒になり、時間切れになる（2026-12-24 の全件で2件）。
    """
    words = [Path(str(word)).name for word in cmd]
    if "test.py" in words and "-k" not in words:
        return True
    return any(name in words for name in ("web_smoke.py", "audio_check.py", "verify.py")) or "--realtime" in words


def run_case(case) -> dict:
    """件を1つ回して、結果の行を返す。自分の複製（out/selftest/<名>-<乱数>/repo）の中だけを書く。"""
    name, faults, cmd, expected, needle = case
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=SCRATCH, prefix=name + "-") as tmp:
        work = Path(tmp) / "repo"
        copy_repo(work)
        try:
            plant(work, faults)
        except (RuntimeError, OSError) as exc:
            code, line = PLANT_ERROR, str(exc)
        else:
            code, out, err = run(cmd, timeout=CASE_TIMEOUT_S, cwd=work, env=child_env())
            line = last_line(out, err)
    if code == PLANT_ERROR:
        verdict = VERDICT_PLANT_ERROR
    elif code not in expected:
        verdict = "CONTROL FAILED" if expected == {0} else "NOT CAUGHT"
    elif needle not in line:
        verdict = "WRONG REASON"
    else:
        verdict = VERDICT_OK
    return {
        "case": name, "command": " ".join(c.replace(PY, "python3") for c in cmd), "expected_exit": sorted(expected),
        "expected_word": needle, "exit": code, "verdict": verdict, "seconds": round(time.perf_counter() - started, 2),
        # 期待と違った件は、1行を切らない。理由の語（reason=、incomplete=）は行の終わりにあり、複製は件ごとに消えるので、切ると、後から分からない。
        "last_line": line[:300] if verdict == VERDICT_OK else line,
    }


def split_cases(cases: list) -> tuple:
    """件を、(並列に回す件, 1件ずつ回す件) に分ける。並びは、どちらも、元の順。"""
    return [case for case in cases if not is_timed(case[2])], [case for case in cases if is_timed(case[2])]


def parse_part(text: str):
    """--part の文 I/N を (I, N) にする。形が違えば（整数でない、1 ≤ I ≤ N ≤ PART_MAX でない）、None。"""
    found = re.fullmatch(r"([0-9]+)/([0-9]+)", text)
    if found is None:
        return None
    index, count = int(found[1]), int(found[2])
    return (index, count) if 1 <= index <= count <= PART_MAX else None


def take_part(cases: list, index: int, count: int) -> list:
    """件を count 個に分けた、index 番目（1から）。並びは、元の順。件の名は、重ならないこと。

    時間に頼らない件と、頼る件を、別々に、1つおき（count 個おき）に取る。隣り合う件は同じ道具を回すことが多く、重さが似ているので、時間がそろう。
    時間に頼る件は1件ずつ回すので、どれか1つへ寄せない。
    """
    taken = {case[0] for group in split_cases(cases) for case in group[index - 1::count]}
    return [case for case in cases if case[0] in taken]


def results_name(part) -> str:
    """結果のファイルの名。分けたときは、番号を付ける（分けた回どうしで、上書きしない）。part は (I, N)。分けなければ None。"""
    return "break_results.json" if part is None else f"break_results_{part[0]}of{part[1]}.json"


def run_cases(cases: list, jobs: int, runner=run_case, report=None) -> list:
    """件を全部回して、結果の行を、元の順で返す。時間に頼らない件を、同時に jobs 件ずつ。時間に頼る件は、その後に、1件ずつ。

    並列の件が全部終わってから、時間に頼る件を始める（重ねない）。report は、行が1つ出るたびに呼ぶ（進み具合の表示）。
    """
    free, timed = split_cases(cases)
    rows = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for case, row in zip(free, pool.map(runner, free)):
            rows[case[0]] = row
            if report:
                report(row)
    for case in timed:
        rows[case[0]] = row = runner(case)
        if report:
            report(row)
    return [rows[case[0]] for case in cases]


def print_row(row: dict) -> None:
    line = row["last_line"][:150] if row["verdict"] == VERDICT_OK else row["last_line"]
    print(f"[{row['verdict']}] {row['case']:40s} exit={row['exit']} expected={row['expected_exit']}  {line}", flush=True)


def print_missed(missed: list) -> None:
    """期待と違った件と、壊す所が当たらなかった件の名を、1行で全部出す（最後の1行のすぐ前。出力を絞って見ても、名が残るように）。

    missed は [(件の名, 判定)]。無ければ、何も出さない。
    """
    if missed:
        print(f"  selftest_break: 外れた件：{'、'.join(f'{name}（{verdict}）' for name, verdict in missed)}", flush=True)


def main_plant_only(cases: list, tail: str = "") -> int:
    """--plant-only。壊す所が当たらない件を全部並べる。1件でもあれば、回り切れない（2）。tail は、最後の1行の終わりに足す文（--part の分け方）。"""
    with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="plant-only-") as tmp:
        work = Path(tmp) / "repo"
        copy_repo(work)
        errors, not_restored = plant_only(cases, work)
    for name, why in errors:
        print(f"[{VERDICT_PLANT_ERROR}] {name:40s} {why}")
    summary = f"mode=plant_only cases={len(cases)} planted={len(cases) - len(errors)} plant_errors={len(errors)}"
    if not_restored:
        print(f"  selftest_break: 複製を、元へ戻し切れていない：{', '.join(not_restored[:8])}")
        summary += f" reason=not_restored paths={len(not_restored)}"
    print_missed([(name, VERDICT_PLANT_ERROR) for name, _ in errors])
    return finish("selftest_break", INCOMPLETE if errors or not_restored else OK, summary + tail)


def main() -> int:
    ap = argparse.ArgumentParser(description="道具と検査をわざと壊して、落ちることを確かめる")
    ap.add_argument("--only", default="", metavar="PREFIX", help="名前がこの語で始まる件だけ回す")
    ap.add_argument("--jobs", type=int, default=None, metavar="N", help="時間に頼らない件を、同時に回す数（既定は tools/budgets.json の selftest_jobs）")
    ap.add_argument("--part", default=None, metavar="I/N", help=f"--only で選んだ後の件を N 個に分けた、I 番目だけを回す（1 ≤ I ≤ N ≤ {PART_MAX}）")
    ap.add_argument("--plant-only", action="store_true", help="壊す所が当たるかだけを、全部の件について見る（道具は回さない。数秒）")
    args = ap.parse_args()
    part, tail = None, ""  # (I, N) と、最後の1行の終わりに足す文。--part が無ければ、どちらも無し
    cases = [case for case in CASES if case[0].startswith(args.only)]
    if len({case[0] for case in cases}) != len(cases):
        return finish("selftest_break", INCOMPLETE, "cases=0 reason=duplicate_case_names")
    if args.part is not None:
        part = parse_part(args.part)
        if part is None:
            return finish("selftest_break", INCOMPLETE, f"cases=0 reason=bad_part part={args.part}")
        tail = f" part={part[0]}/{part[1]} all_cases={len(cases)}"
        cases = take_part(cases, *part)
    if not cases:
        return finish("selftest_break", INCOMPLETE, f"cases=0 only={args.only!r}{tail}")
    jobs = int(load_budgets()["selftest_jobs"]) if args.jobs is None else args.jobs
    if jobs < 1:
        return finish("selftest_break", INCOMPLETE, f"cases=0 jobs={jobs}")
    missing = [item for item in COPY_ITEMS if not (ROOT / item).exists()]
    if missing:
        return finish("selftest_break", INCOMPLETE, f"cases=0 missing={','.join(missing)}")
    SCRATCH.mkdir(parents=True, exist_ok=True)
    if args.plant_only:
        return main_plant_only(cases, tail)
    free, timed = split_cases(cases)
    print(f"  selftest_break: jobs={jobs} parallel_cases={len(free)} one_by_one_cases={len(timed)}", flush=True)
    rows = run_cases(cases, jobs, report=print_row)
    wrong = sum(1 for row in rows if row["verdict"] not in (VERDICT_OK, VERDICT_PLANT_ERROR))
    plant_errors = sum(1 for row in rows if row["verdict"] == VERDICT_PLANT_ERROR)
    (SCRATCH / results_name(part)).write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    controls = sum(1 for row in rows if row["expected_exit"] == [0])
    summary = f"cases={len(rows)} planted={len(rows) - controls} controls={controls} wrong={wrong} plant_errors={plant_errors}{tail}"
    print_missed([(row["case"], row["verdict"]) for row in rows if row["verdict"] != VERDICT_OK])
    return finish("selftest_break", FAIL if wrong else INCOMPLETE if plant_errors else OK, summary)


if __name__ == "__main__":
    sys.exit(main())
