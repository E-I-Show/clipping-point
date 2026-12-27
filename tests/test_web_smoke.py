"""ブラウザ版の煙テストの判定（tools/web_smoke.py）と、ランタイムの写しの取得と照合（tools/web/fetch_runtime.py）のテスト。

ブラウザは開かない。ブラウザの実行役（tools/web/webrun.js）が書く結果の形を、判定の関数に直に与える。
ネットワークも使わない。取得の道は、一時の置き場（tmp_path）と偽の取得の関数で通す。
実物のブラウザを通した確かめは、道具 web-smoke と selftest-break が見る。
"""
import argparse
import base64
import dataclasses
import hashlib
import http.client
import io
import json
import sys
import tarfile
import threading
import types
import urllib.error

import pytest

import fingerprint
import frame_rate
import input_reference
import scripted
import web_smoke
from conftest import ROOT
from cp_app import input_pyxel, input_web, storage_select, storage_web, web_bridge
from cp_app.input_trace import InputTrace
from cp_core import profile, storage
from cp_core.input_frame import BUTTONS, NEUTRAL, QUANTIZED_FIELDS, InputFrame, button_bits
from cp_ui import fixtures, screens
from cp_ui.canvas import SCREEN_H, SCREEN_W, Canvas
from cp_ui.screens import SCREENS

fetch_runtime = web_smoke.fetch_runtime  # tools/web/ の中。web_smoke が読み込んだものを使う
SHA = "a" * 64
BUDGETS = json.loads((ROOT / "tools" / "budgets.json").read_text(encoding="utf-8"))
TICKS, WARMUP = 660, 60
RENDERS, MEASURED_RENDERS = TICKS // 2, (TICKS - WARMUP) // 2
CYCLES = frame_rate.steady_cycles(WARMUP + 1, TICKS - 1)  # draw() の呼び出しごとの記し。慣らしの後から、最後のtickの前の周期まで
# 台本を渡す筋書きと、偽のコントローラーの筋書きの値。
SCRIPT_VALUE, SCRIPT = input_reference.load_script(input_reference.SMOKE_SCRIPT)
SCRIPT_TICKS = BUDGETS["web_script_ticks"]
SCRIPT_SIM = input_reference.flow_reference(SCRIPT, SCRIPT_TICKS)["sim"]  # 台本を、画面の状態を通して回した、世界の要約（参照）
SIM_TOLERANCE = BUDGETS["web_summary_tolerance"]  # 世界の要約の、許容差つきの項目に許す差（量子化の刻みで数える）
STAGE, SETTLE = BUDGETS["web_pad_stage_ticks"], BUDGETS["web_pad_settle_ticks"]
PAD_TICKS = web_smoke.pad_ticks(STAGE)
FIELD = {name: index for index, name in enumerate(QUANTIZED_FIELDS)}
WARN_LINE = {"t": 5, "type": "warning", "text": input_web.WARN_MARK + " direct trigger read failed: AttributeError: mapping"}
# 保存の往復が、ブラウザの localStorage に残す値（base64 の文字列）と、その鍵。
SELFCHECK_KEY, SELFCHECK_CONTROLS_KEY = "clippingpoint/selfcheck.settings", "clippingpoint/selfcheck.controls"
SELFCHECK_BLOB = storage.wrap(profile.encode(profile.SELFCHECK_SETTINGS), 2)
SELFCHECK_CONTROLS_BLOB = storage.wrap(profile.encode(profile.SELFCHECK_CONTROLS), 1)
# 道具が、定義データのファイルを自分で読んで数えた、表ごとの項目の数（実物）。probe の筋書きが、結果の data と照らす。
DATA_TABLES = web_smoke.data_reference.expected_tables()[0]
# 道具が、定義データのファイルを自分で読んだ、パレットの32色（実物）。probe、drive、replay の筋書きが、結果の scene と照らす。
WANT_PALETTE = web_smoke.scene_reference.expected_palette()[0]
# 正しく写った、判定用の実描画の値（実物のアプリの、スタート位置の値）。
SCENE = {
    "view": "chase", "sky": 24565, "track": 43215, "car": 4795, "paints": {"red": 1461, "yellow": 0, "silver": 0, "blue": 0},
    "ink_inside": 23380, "ink_outside": 0, "stale": 0, "stale_ticks": 2,
    "probes": {
        "pillar_left": {"pixels": 229, "x10": 1138}, "pillar_right": {"pixels": 211, "x10": 2052},
        "mark_right": {"pixels": 292, "x10": 2111}, "mark_nose": {"pixels": 132, "x10": 1595},
    },
    "palette": list(WANT_PALETTE), "digest": 3123312044,
}
DRIVE_SCENE = {**SCENE, "car": 5006, "paints": {"red": 0, "yellow": 0, "silver": 1157, "blue": 0}}  # 走行の場面の車（シロガネ。銀）
# 開始の指定。検証の口を通す筋書きが渡す値と、アプリの既定（渡していないときの値）。
GIVEN_START, APP_START = input_reference.tool_start().as_value(), input_reference.app_start().as_value()
SCENE_CHECKS = ["view", "backdrop", "scene3d", "mirror", "palette", "scene_same", "back_ink", "back_live", "car_paint"]
TITLE_INK = 10877  # デスクトップ版の巡回の口で描いた、タイトルの絵の、背景と違う画素の数（実物の値）


@pytest.fixture(autouse=True)
def work_in_tmp(monkeypatch, tmp_path):
    """道具の置き場（out/web_smoke）を、一時の置き場に替える（走行の場面の筋書きが、台本のファイルを書く）。"""
    monkeypatch.setattr(web_smoke, "WORK", tmp_path)


def stored(blob: bytes = SELFCHECK_BLOB) -> str:
    return base64.b64encode(blob).decode("ascii")


ROUND_TRIP = {SELFCHECK_KEY: stored(), SELFCHECK_CONTROLS_KEY: stored(SELFCHECK_CONTROLS_BLOB)}  # 保存の往復が残す、2つの鍵


def page(**changes) -> dict:
    """問題の無い、ブラウザの実行役の結果。localStorage は、頼まなければ読まない（null）。"""
    base = {
        "htmlSha256": SHA,
        "failures": [],
        "console": [],
        "clickedAt": 3500,
        "untilAt": None,
        "state": {"overlayText": None, "hasFatalError": False, "initialized": True},
        "canvas": {"ink": 97893, "pixels": 691200, "colors": 5},  # 実物の、タイトルの絵（画面の3倍のスクリーンショット）
        "localStorage": None,
    }
    return {**base, **changes}


def local_storage(entries=None, error=None) -> dict:
    """ブラウザの実行役が読んだ、localStorage の中身。既定は、保存の往復が残した値だけ。"""
    entries = ROUND_TRIP if entries is None and error is None else entries
    return {"prefix": storage_web.PREFIX, "entries": entries, "error": error}


def probe_page(**changes) -> dict:
    """問題の無い、probe の筋書きの、ブラウザの実行役の結果。完了の合図が出ていて、localStorage を読んである。"""
    return page(**{"untilAt": 14000, "localStorage": local_storage(), **changes})


def shipped_page(**changes) -> dict:
    """問題の無い、shipped の筋書きの、ブラウザの実行役の結果。localStorage を読んであり、このアプリの鍵は1つも無い。"""
    return page(**{"localStorage": local_storage({}), **changes})


def result(**changes) -> dict:
    """問題の無い、アプリがコンソールへ出す結果。"""
    measured = {"updates": 600, "renders": MEASURED_RENDERS, "span_s": 9.983, "updates_per_s": 60.0, "renders_per_s": 30.05, "update_ms_p95": 0.1, "render_ms_p95": 0.2}
    whole = {"updates": TICKS, "renders": RENDERS, "span_s": 10.983, "updates_per_s": 60.0, "renders_per_s": 30.04, "update_ms_p95": 0.1, "render_ms_p95": 0.3}
    base = {
        "ticks": TICKS,
        "renders": RENDERS,
        "sim": {"tick": TICKS},
        "warmup_ticks": WARMUP,
        "platform": "emscripten",
        "python": "3.14.2",
        "pyxel": "3.0.1",
        "perf": {**measured, "with_warmup": whole, "cycles": CYCLES},
        "start": GIVEN_START,  # 世界が使った車、コース、走らせ方。渡した開始の指定と同じ
        # 台本を渡さない筋書き。入力アダプタと直読みを、1 tickに1度ずつ呼んでいる。
        "input_source": "adapter",
        "adapter_reads": TICKS,
        "direct_reads": TICKS,
        # 保存先は localStorage。保存の往復が通っていて、知らせは無い。
        "storage": {"backend": "localstorage", "ok": True, "notice": "", "detail": ""},
        # 定義データ。警告は無く、試験用データを重ねていない（ブラウザ版は重ねない）。設定を読んだ保存の口の名前空間は main。
        "data": {"tables": dict(DATA_TABLES), "warnings": 0, "pack": None, "namespace": "main"},
        # 3Dの絵。判定用の実描画の値。
        "scene": {**SCENE, "probes": dict(SCENE["probes"])},
        # 場面が見せている車とコース、場面の数と、起動にかかった時間。id は、世界の id（start）と照らす。線で見るのは、定義データを読む時間（data_ms）だけ。
        "scene_stats": {"car": "kazane", "track": "test_loop", "triangles_drawn": 2972, "boot_ms": 900.0, "page_ms": 4200.0, "data_ms": 90.5},
    }
    return {**base, **changes}


def with_scene(**changes) -> dict:
    return result(scene={**result()["scene"], **changes})


def with_perf(**changes) -> dict:
    return result(perf={**result()["perf"], **changes})


def with_skips(at_calls, cycles=CYCLES, length_ms=None) -> list:
    """cycles の、at_calls 番目の呼び出しを抜いたもの（画面の更新の抜け）。抜けた分の更新は、次の呼び出しで、続けて行う。判断は、決まりのとおり。

    length_ms を渡すと、抜けの直前の周期の長さを、その値にする（1 tickの長さ以上なら、アプリの抜け）。
    """
    rows, ticks, since_render, rendered_ms = [], 0, 0, -1000.0
    for index, (_, clock_ms, length, _, _) in enumerate(cycles):
        ticks += 1
        if index in at_calls:
            if length_ms is not None:
                rows[-1][2] = length_ms
            continue
        since_render += ticks
        rendered = since_render >= 2 or clock_ms - rendered_ms >= 30.0
        if rendered:
            since_render, rendered_ms = 0, clock_ms
        rows.append([clock_ms, clock_ms, length, ticks, rendered])
        ticks = 0
    return rows


def with_cycles(base: dict, cycles: list, **perf_changes) -> dict:
    """cycles を差し替えた結果。実描画の回数（全部、慣らしを除いた分、測った回数）は、cycles と、つじつまを合わせる。"""
    perf, renders = base["perf"], sum(row[4] for row in cycles)
    total = base["renders"] - perf["renders"] + renders
    return {**base, "renders": total, "perf": {**perf, "renders": renders, "cycles": cycles, "with_warmup": {**perf["with_warmup"], "renders": total}, **perf_changes}}


ENV_SKIPS = frozenset(range(20, 590, 20))  # 環境の抜けを入れる、呼び出しの番号（29回）


def slow_result(base: dict, **perf_changes) -> dict:
    """環境の抜けで、実描画の毎秒の回数だけが、線に届かなかった結果（測り直してよい形）。"""
    return with_cycles(base, with_skips(ENV_SKIPS, base["perf"]["cycles"]), **{"renders_per_s": 28.7, **perf_changes})


def with_storage(**changes) -> dict:
    return result(storage={**result()["storage"], **changes})


def with_data(**changes) -> dict:
    return result(data={**result()["data"], **changes})


def failed(checks) -> list:
    return [name for name, ok, _ in checks if not ok]


def judge_shipped(a_page, sha) -> list:
    """何も渡さずに開く筋書きの確かめ。デスクトップ版のタイトルの絵の画素の数は、実物の値。"""
    return web_smoke.judge_shipped(a_page, sha, TITLE_INK)


def probe_failed(res, sim=None, a_page=None) -> list:
    desktop_sim = {"tick": TICKS} if sim is None else sim
    return failed(web_smoke.judge_probe(a_page or probe_page(), SHA, res, desktop_sim, TICKS, WARMUP, BUDGETS, DATA_TABLES, want_palette=WANT_PALETTE))


def console_page(*lines, done=True) -> dict:
    return page(untilAt=14000 if done else None, console=[{"t": 1, "type": "log", "text": line} for line in lines])


def last_line(capsys) -> str:
    return capsys.readouterr().out.strip().splitlines()[-1]


# --- 何も渡さずに開く筋書き ---
def test_web_smoke_clean_shipped_page_passes():
    assert failed(judge_shipped(shipped_page(), SHA)) == []


def test_web_smoke_shipped_page_that_does_not_show_the_title_fails():
    # タイトルの画素の数は、デスクトップ版の巡回の絵の、9倍（画面は3倍）。背景と違う画素が1つ以上あること、だけでは、別の画面が出ていても通る。
    assert web_smoke.CANVAS_SCALE == 3 and web_smoke.TITLE_INK_TOLERANCE == 0 and 9 * TITLE_INK == 97893
    for ink in (0, 97892, 97894, 9 * 12103, 9 * 13664, 510750):  # 何も写っていない、選択の画面、知らせの出たタイトル、3Dの絵
        assert failed(judge_shipped(shipped_page(canvas={"ink": ink, "colors": 5}), SHA)) == ["title_ink"], ink
    for ink in (None, True, 97893.0, "97893"):  # 数えていない結果、数でない値
        assert failed(judge_shipped(shipped_page(canvas={"ink": ink}), SHA)) == ["title_ink"], ink
    assert failed(judge_shipped(shipped_page(canvas=None), SHA)) == ["title_ink"]
    message = next(text for name, _, text in judge_shipped(shipped_page(canvas={"ink": 123, "colors": 5}), SHA) if name == "title_ink")
    assert "123" in message and "97893" in message and "10877" in message
    # 比べる相手が0なら、何も写っていない画面を、通さない。
    assert "title_ink" in failed(web_smoke.judge_shipped(shipped_page(canvas={"ink": 0, "colors": 1}), SHA, 0))


def test_web_smoke_page_that_never_started_fails():
    assert "started" in failed(judge_shipped(shipped_page(clickedAt=None), SHA))
    not_initialized = {"overlayText": None, "hasFatalError": False, "initialized": False}
    assert failed(judge_shipped(shipped_page(state=not_initialized), SHA)) == ["started"]
    assert failed(judge_shipped(shipped_page(state=None), SHA)) == ["started"]  # 状態を読めなかった


@pytest.mark.parametrize("kind", list(web_smoke.FAILURE_KINDS))
def test_web_smoke_each_failure_kind_fails_under_its_own_name(kind):
    bad = shipped_page(failures=[{"t": 5, "kind": kind, "detail": "Traceback (most recent call last):\nRuntimeError: planted"}])
    assert failed(judge_shipped(bad, SHA)) == [kind]


def test_web_smoke_unresponsive_page_is_a_failure_kind():
    assert "unresponsive" in web_smoke.FAILURE_KINDS


def test_web_smoke_unknown_failure_kind_is_not_ignored():
    bad = shipped_page(failures=[{"t": 5, "kind": "something_new", "detail": "x"}])
    assert failed(judge_shipped(bad, SHA)) == ["other_failure"]


def test_web_smoke_other_html_bytes_fail():
    assert failed(judge_shipped(shipped_page(htmlSha256="b" * 64), SHA)) == ["html_bytes"]


# --- 保存（shipped の筋書き）：ふつうの起動の後の localStorage に、このアプリの鍵が1つも無い ---
def test_web_smoke_shipped_storage_check_comes_last_and_only_once():
    names = [name for name, _, _ in judge_shipped(shipped_page(), SHA)]
    assert names[-3:] == ["started", "title_ink", "storage_empty"] and names.count("storage_empty") == 1
    assert web_smoke.nothing_stored_check(shipped_page())[:2] == ("storage_empty", True)


@pytest.mark.parametrize(
    "entries",
    [
        ROUND_TRIP,  # 検証の口でないのに、保存の往復を回した
        {storage_web.PREFIX + storage_web.PROBE_KEY: storage_web.PROBE_VALUE},  # 試し書きの鍵を、消していない
        {"clippingpoint/main.settings": stored()},  # 何も操作していないのに、設定を書いた
        {"clippingpoint/main.controls": stored(SELFCHECK_CONTROLS_BLOB)},
        {"clippingpoint/main.settings.bad": "x"},
        {"clippingpoint/": ""},
        {SELFCHECK_KEY: stored(), "clippingpoint/storage-probe": "cp", "clippingpoint/main.settings": stored()},
    ],
)
def test_web_smoke_shipped_any_key_of_the_app_left_in_local_storage_fails(entries):
    checks = judge_shipped(shipped_page(localStorage=local_storage(entries)), SHA)
    assert failed(checks) == ["storage_empty"]
    message = next(text for name, _, text in checks if name == "storage_empty")
    assert all(key in message for key in entries)  # 残っている鍵の名を出す


@pytest.mark.parametrize(
    "seen",
    [
        None,  # 頼んでいない（ブラウザの実行役へ --local-storage を渡していない）
        {},
        "entries",
        local_storage(error="SecurityError: Access is denied"),  # 触れると例外
        {"prefix": storage_web.PREFIX, "entries": [], "error": None},
        {"prefix": "someone_else/", "entries": {}, "error": None},  # 別の頭の鍵を読んだ。空でも、何も見ていない
        {"entries": {}, "error": None},
    ],
)
def test_web_smoke_shipped_local_storage_that_was_not_read_is_not_a_pass(seen):
    # 鍵が0件で通す確かめなので、読めていないことと、鍵が無いことを、取り違えない。
    assert failed(judge_shipped(shipped_page(localStorage=seen), SHA)) == ["storage_empty"]
    assert failed(judge_shipped(page(), SHA)) == ["storage_empty"]


def test_web_smoke_shipped_keys_of_other_pages_are_not_counted():
    # ブラウザの実行役は、鍵の頭で絞って読む。絞り漏れがあっても、このアプリの鍵でなければ数えない。
    entries = {"someone_else": "x", "clippingpoint": "y", "other/clippingpoint/main.settings": "z"}
    assert failed(judge_shipped(shipped_page(localStorage=local_storage(entries)), SHA)) == []


def test_web_smoke_shipped_scenario_asks_the_browser_runner_for_the_local_storage(monkeypatch):
    asked = []

    def fake_open_page(name, timeout_s, extra):
        asked.append((name, timeout_s, [str(part) for part in extra]))
        return shipped_page()

    monkeypatch.setattr(web_smoke, "open_page", fake_open_page)
    monkeypatch.setattr(web_smoke, "desktop_title_ink", lambda: TITLE_INK)
    args = argparse.Namespace(timeout=7.0)
    checks, facts, reason = web_smoke.scenario_shipped(args, BUDGETS, SHA, {})
    assert failed(checks) == [] and reason == "" and facts == ["canvas_ink=97893", "title_ink=10877", "canvas_colors=5"]
    (name, timeout_s, extra), = asked
    assert (name, timeout_s) == ("shipped", 7.0)
    at = extra.index("--local-storage")
    assert extra[at + 1] == storage_web.PREFIX == "clippingpoint/"
    assert extra[extra.index("--watch-ms") + 1] == str(int(BUDGETS["web_shipped_watch_s"] * 1000))
    # ブラウザの実行役の結果が無ければ、回り切れない。
    monkeypatch.setattr(web_smoke, "open_page", lambda name, timeout_s, extra: None)
    assert web_smoke.scenario_shipped(args, BUDGETS, SHA, {}) == (None, [], "no_runner_result")
    # 比べる相手（デスクトップ版のタイトルの絵）が取れなければ、開く前に、回り切れない。
    monkeypatch.setattr(web_smoke, "desktop_title_ink", lambda: None)
    monkeypatch.setattr(web_smoke, "open_page", lambda name, timeout_s, extra: pytest.fail("比べる相手が無いのに、開いた"))
    assert web_smoke.scenario_shipped(args, BUDGETS, SHA, {}) == (None, [], "no_desktop_title")


@pytest.mark.parametrize("code, shots, want", [
    (0, [{"screen": "title", "variant": "typical", "screen_ink": 10877}, {"screen": "title", "variant": "extreme", "screen_ink": 13664}], 10877),
    (0, [{"screen": "title", "variant": "extreme", "screen_ink": 13664}], None), (0, [{"screen": "title", "variant": "typical", "screen_ink": 0}], None),
    (0, [{"screen": "title", "variant": "typical"}], None), (0, None, None), (1, [{"screen": "title", "variant": "typical", "screen_ink": 10877}], None),
])
def test_web_smoke_desktop_title_ink_is_counted_by_the_tour_port_on_the_typical_title(monkeypatch, tmp_path, code, shots, want):
    def fake_run(cmd, timeout=None, env=None, cwd=None):
        assert (env["CP_TOUR"], env["CP_TOUR_DIR"], env["CP_TOUR_ONLY"]) == (str(tmp_path / "desktop_title.json"), str(tmp_path), "title")
        (tmp_path / "desktop_title.json").write_text(json.dumps({"shots": shots}), encoding="utf-8")
        return code, "", ""

    monkeypatch.setattr(web_smoke, "run", fake_run)
    assert web_smoke.desktop_title_ink() == want


def test_web_smoke_without_node_is_2_before_anything_is_touched(monkeypatch, capsys):
    def must_not_run(*args, **kwargs):
        pytest.fail("node が無いのに、先へ進んだ")

    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: None)
    monkeypatch.setattr(web_smoke.shutil, "rmtree", must_not_run)  # out/ に触れる前に戻ること
    monkeypatch.setattr(web_smoke, "run", must_not_run)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py"])
    assert web_smoke.main() == 2
    assert "reason=no_node" in last_line(capsys)


# --- 回すtick数を渡して開く筋書き ---
def test_web_smoke_clean_probe_passes():
    assert probe_failed(result()) == []


def test_web_smoke_probe_result_is_read_from_the_console():
    line = web_bridge.RESULT_MARK + " " + json.dumps(result())
    assert web_smoke.read_probe_result(console_page("Loaded pyxel", line, web_bridge.DONE_MARK)) == (result(), "")


def test_web_smoke_probe_without_done_signal_has_no_result():
    line = web_bridge.RESULT_MARK + " " + json.dumps(result())
    assert web_smoke.read_probe_result(console_page(line, done=False)) == (None, "no_done_signal")


def test_web_smoke_probe_result_line_must_be_exactly_one_and_readable():
    line = web_bridge.RESULT_MARK + " " + json.dumps(result())
    assert web_smoke.read_probe_result(console_page(web_bridge.DONE_MARK)) == (None, "result_line_count")
    assert web_smoke.read_probe_result(console_page(line, line, web_bridge.DONE_MARK)) == (None, "result_line_count")
    assert web_smoke.read_probe_result(console_page(web_bridge.RESULT_MARK + " {broken", web_bridge.DONE_MARK)) == (None, "result_unreadable")
    assert web_smoke.read_probe_result(console_page(web_bridge.RESULT_MARK + " [1]", web_bridge.DONE_MARK)) == (None, "result_unreadable")


@pytest.mark.parametrize(
    "res, name",
    [
        (result(platform="linux"), "platform"),
        (result(python="3.13.18"), "python"),
        (result(ticks=TICKS - 1), "ticks"),
        (result(ticks=TICKS + 1), "ticks"),
        (result(input_source="script"), "input_source"),
        (result(input_source="none"), "input_source"),
        (result(input_source=None), "input_source"),
        (result(adapter_reads=0), "adapter_reads"),
        (result(adapter_reads=2 * TICKS), "adapter_reads"),
        (result(adapter_reads=None), "adapter_reads"),
        (result(direct_reads=0), "direct_reads"),
        (result(direct_reads=2 * TICKS), "direct_reads"),
        (result(direct_reads=None), "direct_reads"),
        (result(sim={"tick": TICKS + 1}), "sim"),
        # 実描画の回数と、時間を測った回数。1回でも違えば、落とす（回数そのものに、幅は置かない）。
        (result(renders=220), "perf_renders"),
        (result(renders=RENDERS + 1), "perf_renders"),
        (result(renders=RENDERS - 1), "perf_renders"),
        (result(renders=None), "perf_renders"),
        (with_perf(with_warmup=None), "perf_renders"),
        (with_perf(updates=599), "measured_ticks"),
        (with_perf(renders=MEASURED_RENDERS + 1), "perf_renders"),
        (with_perf(renders=MEASURED_RENDERS - 1), "perf_renders"),
        (with_perf(renders=2 * MEASURED_RENDERS), "perf_renders"),
        # アプリの間引きの判断と、間引きへ渡した時刻（中身は tests/test_frame_rate.py）。
        (with_cycles(result(), [[*row[:4], False] if index == 100 else row for index, row in enumerate(CYCLES)]), "gate_mismatch"),
        (with_perf(cycles=[[row[0] + 1.5, *row[1:]] if index == 7 else row for index, row in enumerate(CYCLES)]), "gate_clock"),
        (with_perf(cycles=[[None, *row[1:]] for row in CYCLES]), "gate_clock"),
        (with_perf(cycles=[[row[0] / 1000.0, *row[1:]] for row in CYCLES]), "gate_clock"),
        (with_perf(renders=0), "perf_renders"),
        (with_perf(renders=None), "perf_renders"),
        (with_perf(updates_per_s=58.9), "updates_per_s"),
        (with_perf(updates_per_s=None), "updates_per_s"),
        (with_perf(renders_per_s=28.9), "renders_per_s"),
        (with_perf(renders_per_s=20.0), "renders_per_s"),
        (with_perf(renders_per_s=None), "renders_per_s"),
        (with_perf(update_ms_p95=4.1), "update_ms_p95"),
        (with_perf(update_ms_p95=None), "update_ms_p95"),
        (with_perf(render_ms_p95=12.1), "render_ms_p95"),
        (with_perf(render_ms_p95=True), "render_ms_p95"),
    ],
)
def test_web_smoke_probe_each_value_off_the_line_fails_under_its_own_name(res, name):
    assert probe_failed(res) == [name]


def test_web_smoke_probe_values_on_the_line_pass():
    on_the_line = with_perf(updates_per_s=59, renders_per_s=29, update_ms_p95=4, render_ms_p95=12)
    assert probe_failed(on_the_line) == []
    # 環境の抜けで、実描画の回数が減っていても、毎秒の回数が線の上なら、通る（回数の幅は、置かない）。
    bursts = frozenset(start + step for start in ENV_SKIPS if start < 580 for step in range(3))  # 続けて3回の抜けを、28か所
    fewer = with_cycles(result(), with_skips(bursts), renders_per_s=29)
    assert fewer["renders"] < RENDERS - 10 and probe_failed(fewer) == []


def test_web_smoke_probe_judges_the_measured_values_not_the_ones_with_the_warmup():
    # 慣らしを入れた値は、出すだけ。線の判定には使わない。
    slow_start = with_perf(with_warmup={**result()["perf"]["with_warmup"], "update_ms_p95": 50.0, "updates_per_s": 40.0})
    assert probe_failed(slow_start) == []


def test_web_smoke_probe_without_perf_fails_every_timing_check():
    names = probe_failed(result(perf=None))
    assert names == ["measured_ticks", "gate_mismatch", "gate_clock", "perf_renders", *web_smoke.TIMING_CHECKS]
    # draw() の呼び出しごとの記しだけが無い（空の）結果も、合格にしない。
    for cycles in (None, []):
        assert probe_failed(with_perf(cycles=cycles)) == ["gate_mismatch", "gate_clock", "perf_renders"]


def test_web_smoke_probe_summary_must_equal_the_desktop_one():
    assert probe_failed(result(), sim={"tick": TICKS, "cars": 1}) == ["sim"]


def test_web_smoke_probe_measures_updates_that_read_the_input():
    # 通過条件の時間の線を見るのは、この筋書きだけ。入力アダプタも直読みも呼ばない更新で測った結果は、
    # 世界の要約も時間の線も通ってしまう（どちらも、何も押していない入力）。出どころと回数で落とす。
    no_input = result(input_source="none", adapter_reads=0, direct_reads=0)
    assert probe_failed(no_input) == ["input_source", "adapter_reads", "direct_reads"]
    old_shape = {key: value for key, value in result().items() if key not in ("input_source", "adapter_reads", "direct_reads")}
    assert probe_failed(old_shape) == ["input_source", "adapter_reads", "direct_reads"]


def test_web_smoke_probe_input_checks_come_right_after_the_ticks_check():
    # 回したtickが足りないときの、最後の1行の語（failed=probe.ticks,…）が変わらないように、ticks の後ろに置く。
    names = [name for name, _, _ in web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, DATA_TABLES)]
    at = names.index("ticks")
    assert names[at:at + 5] == ["ticks", "input_source", "adapter_reads", "direct_reads", "measured_ticks"]
    assert names.count("platform") == 1 and names.count("ticks") == 1  # 二重に見ない
    short = result(ticks=TICKS - 1, adapter_reads=TICKS - 1, direct_reads=TICKS - 1)
    assert probe_failed(short)[0] == "ticks"


def test_web_smoke_probe_python_error_is_reported_with_the_values():
    bad = probe_page(failures=[{"t": 9, "kind": "error_overlay", "detail": "Traceback"}])
    assert probe_failed(result(), a_page=bad) == ["error_overlay"]


# --- 保存（probe の筋書き）：アプリの申告と、道具が自分で読んだ localStorage の値 ---
STORAGE_CHECKS = ["storage_backend", "storage_ok", "storage_value", "storage_main"]  # 知らせは、見ない（走行の画面は、知らせを持たないので、いつも空）


def test_web_smoke_probe_storage_checks_come_right_after_the_summary_check():
    names = [name for name, _, _ in web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, DATA_TABLES)]
    at = names.index("sim")
    assert names[at + 1:at + 1 + len(STORAGE_CHECKS)] == STORAGE_CHECKS
    assert all(names.count(name) == 1 for name in STORAGE_CHECKS) and "storage_notice" not in names


@pytest.mark.parametrize(
    "res, names",
    [
        (with_storage(backend="memory"), ["storage_backend"]),  # 試し書きが通らずに、切り替えた
        (with_storage(backend="file"), ["storage_backend"]),
        (with_storage(backend=None), ["storage_backend"]),
        (with_storage(ok=False, detail="CorruptError: checksum mismatch"), ["storage_ok"]),
        (with_storage(ok=None), ["storage_ok"]),
        (with_storage(ok=1), ["storage_ok"]),  # 真偽の値でなければ、通っていない
        (result(storage=None), ["storage_backend", "storage_ok"]),
        ({key: value for key, value in result().items() if key != "storage"}, ["storage_backend", "storage_ok"]),  # 古い形の結果
    ],
)
def test_web_smoke_probe_each_storage_deviation_fails_under_its_own_name(res, names):
    assert probe_failed(res) == names


def blob_of(value=profile.SELFCHECK_SETTINGS, version: int | None = None) -> bytes:
    """封筒つきの値。version を渡さなければ、いまの形式バージョン（設定は2、操作設定は1）。"""
    return storage.wrap(profile.encode(value), {profile.Settings: 2, profile.ControlSettings: 1}[type(value)] if version is None else version)


@pytest.mark.parametrize(
    "entries, names",
    [
        ({}, ["storage_value"]),  # 保存の往復の鍵が無い
        ({"clippingpoint/other.settings": stored()}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_KEY: None}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_KEY: "not base64 at all!"}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_KEY: stored(SELFCHECK_BLOB[:-1])}, ["storage_value"]),  # 最後の1バイトが欠けた封筒
        ({**ROUND_TRIP, SELFCHECK_KEY: stored(b"not an envelope")}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_KEY: stored(blob_of(profile.Settings()))}, ["storage_value"]),  # 往復の見本でない設定（既定値）
        ({**ROUND_TRIP, SELFCHECK_KEY: stored(blob_of(version=1))}, ["storage_value"]),  # 形式バージョンが違う
        # 操作設定の鍵だけが、合わない（設定が合っていれば通る、にしない）。
        ({SELFCHECK_KEY: stored()}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_CONTROLS_KEY: stored(SELFCHECK_CONTROLS_BLOB[:-1])}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_CONTROLS_KEY: stored(blob_of(input_reference.nothing_saved().controls))}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_CONTROLS_KEY: stored(blob_of(profile.SELFCHECK_CONTROLS, 2))}, ["storage_value"]),
        ({**ROUND_TRIP, SELFCHECK_CONTROLS_KEY: stored()}, ["storage_value"]),  # 設定の値が、操作設定の鍵に入っている
        ({**ROUND_TRIP, "clippingpoint/main.settings": stored()}, ["storage_main"]),  # ふつうの鍵に触れている
        ({**ROUND_TRIP, "clippingpoint/main.controls": "x"}, ["storage_main"]),
        ({"clippingpoint/main.settings": stored()}, ["storage_value", "storage_main"]),  # 往復を、名前空間 main で回した
    ],
)
def test_web_smoke_probe_checks_the_stored_value_it_read_itself(entries, names):
    # アプリの申告（往復が通った）は合っている。道具が、ブラウザの localStorage を自分で読んだ値で落とす。
    assert probe_failed(result(), a_page=probe_page(localStorage=local_storage(entries))) == names


def test_web_smoke_probe_other_keys_under_the_prefix_do_not_fail():
    # 退避の鍵や、後の段で足す鍵があっても、落とさない。見るのは、保存の往復の鍵と、ふつうの保存（名前空間 main）の鍵だけ。
    entries = {**ROUND_TRIP, "clippingpoint/selfcheck.settings.bad": "x", "clippingpoint/pack.settings": "y"}
    assert probe_failed(result(), a_page=probe_page(localStorage=local_storage(entries))) == []


@pytest.mark.parametrize("seen", [None, {}, "entries", local_storage(error="SecurityError: Access is denied"), {"entries": [SELFCHECK_KEY]}])
def test_web_smoke_probe_local_storage_that_was_not_read_fails_both_value_checks(seen):
    # ブラウザの実行役が、localStorage を読めていない（頼んでいない、触れると例外）。何も見ずに通さない。
    assert probe_failed(result(), a_page=probe_page(localStorage=seen)) == ["storage_value", "storage_main"]


def test_web_smoke_reads_the_stored_settings_from_base64_and_the_envelope():
    assert web_smoke.read_stored_round_trip(ROUND_TRIP) == (True, "")
    assert [web_smoke.SELFCHECK_STORAGE_PREFIX + key.name for key in profile.SAVED_KEYS] == list(ROUND_TRIP)
    assert web_smoke.MAIN_STORAGE_PREFIX == "clippingpoint/main."
    ok, message = web_smoke.read_stored_round_trip({**ROUND_TRIP, SELFCHECK_KEY: stored(blob_of(profile.Settings()))})
    assert ok is False and "往復の見本と違う" in message and SELFCHECK_KEY in message
    ok, message = web_smoke.read_stored_round_trip({SELFCHECK_KEY: stored()})
    assert ok is False and SELFCHECK_CONTROLS_KEY in message
    for entries in (None, [], {}, {SELFCHECK_KEY: 5}):
        assert web_smoke.read_stored_round_trip(entries)[0] is False


# --- 定義データ（probe の筋書き）：結果の data を、道具が自分で数えた件数と照らす ---
DATA_CHECKS = ["data_tables", "data_warnings", "data_pack", "data_namespace"]


def test_web_smoke_probe_data_checks_come_right_after_the_storage_checks():
    names = [name for name, _, _ in web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, DATA_TABLES)]
    at = names.index("storage_main")
    assert names[at + 1:at + 5] == DATA_CHECKS == list(web_smoke.data_reference.DATA_CHECKS)
    assert all(names.count(name) == 1 for name in DATA_CHECKS)
    assert DATA_TABLES == {"cars": 4, "tracks": 2, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1}  # 実物の定義データを、道具が自分で数えた件数


@pytest.mark.parametrize(
    "res, names",
    [
        (with_data(tables={"cars": 2, "tracks": 1}), ["data_tables"]),
        (with_data(tables={"cars": 0, "tracks": 0}), ["data_tables"]),  # 定義データを読まずに、空の定義で起動した
        (with_data(tables=None), ["data_tables"]),
        (with_data(warnings=1), ["data_warnings"]),
        (with_data(warnings=None), ["data_warnings"]),
        (with_data(pack="extreme"), ["data_pack"]),  # ブラウザ版は、試験用データを重ねない
        (with_data(namespace="pack_extreme"), ["data_namespace"]),
        (with_data(namespace=None), ["data_namespace"]),
        (with_data(pack="extreme", namespace="pack_extreme", tables={"cars": 2, "tracks": 2}), ["data_tables", "data_pack", "data_namespace"]),
        (result(data=None), DATA_CHECKS),
        ({key: value for key, value in result().items() if key != "data"}, DATA_CHECKS),  # 古い形の結果
    ],
)
def test_web_smoke_probe_each_data_deviation_fails_under_its_own_name(res, names):
    assert probe_failed(res) == names


def test_web_smoke_probe_data_that_the_tool_could_not_count_does_not_pass():
    # 道具が、定義データのファイルを数えられなかった（読めない）。アプリの申告だけで通さない。
    checks = web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, None, "cars.json: ValueError", want_palette=WANT_PALETTE)
    assert failed(checks) == ["data_tables"]
    assert "cars.json: ValueError" in next(message for name, _, message in checks if name == "data_tables")


# --- 3Dの絵（probe、drive、replay の筋書き）：結果の scene の確かめ9つと、場面の車とコースの id。判定の関数は tools/scene_reference.py ---
def test_web_smoke_probe_scene_checks_come_right_after_the_data_checks_and_before_the_lines():
    names = [name for name, _, _ in web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, DATA_TABLES)]
    at, count = names.index("data_namespace"), len(SCENE_CHECKS)
    assert count == 9 and names[at + 1:at + 1 + count] == SCENE_CHECKS == list(web_smoke.scene_reference.SCENE_CHECKS)
    assert names[at + 1 + count:] == ["scene_ids", "gate_mismatch", "gate_clock", "perf_renders", *web_smoke.TIMING_CHECKS]
    assert all(names.count(name) == 1 for name in SCENE_CHECKS)


@pytest.mark.parametrize(
    "res, names",
    [
        (with_scene(view="bumper"), ["view"]),  # アプリの視点は、後方追従（道具の側が、いつも、そう決めている）
        (with_scene(sky=960), ["backdrop"]),  # 背景を写していない
        (with_scene(track=0), ["scene3d"]),  # コースを描いていない（車だけの絵）
        (with_scene(car=0), ["scene3d"]),
        (with_scene(probes={**SCENE["probes"], "pillar_left": {"pixels": 229, "x10": 2052}}), ["mirror"]),  # 左の柱が、右に写った
        (with_scene(probes={**SCENE["probes"], "mark_right": {"pixels": 0, "x10": 0}}), ["mirror"]),  # 模型の右の印が、写っていない
        (with_scene(palette=[0] * 32), ["palette"]),  # パレットを当てていない
        (with_scene(ink_outside=5), ["scene_same"]),  # ふだんの実描画の3Dが、判定と違う
        (with_scene(ink_inside=0), ["back_ink"]),  # 2Dの描画命令が、描かれていない
        (with_scene(stale=None, stale_ticks=None), ["back_live"]),  # 周期の中の実描画が、1度も描いていない
        (with_scene(stale_ticks=9), ["back_live"]),  # 描かなくなった（残っていた裏画面が、環境の抜けの余裕を超えて、古い）
        (with_scene(stale=3), ["back_live"]),  # 覚えた値と違う絵
        (with_scene(paints={"red": 0, "yellow": 1328, "silver": 0, "blue": 0}), ["car_paint"]),  # 別の車が描かれている
        (result(scene_stats={**result()["scene_stats"], "car": "tsubame"}), ["scene_ids"]),
        (result(scene_stats={**result()["scene_stats"], "track": "akane_short"}), ["scene_ids"]),
        (result(scene=None), SCENE_CHECKS),
        ({key: value for key, value in result().items() if key != "scene"}, SCENE_CHECKS),  # 古い形の結果
    ],
)
def test_web_smoke_probe_each_scene_deviation_fails_under_its_own_name(res, names):
    assert probe_failed(res) == names


def test_web_smoke_probe_palette_that_the_tool_could_not_read_does_not_pass():
    # 道具が、パレットの定義データを読めなかった。アプリが読み戻した色だけで、通さない。
    checks = web_smoke.judge_probe(probe_page(), SHA, result(), {"tick": TICKS}, TICKS, WARMUP, BUDGETS, DATA_TABLES, want_palette=None, palette_why="palettes.json: OSError")
    assert failed(checks) == ["palette"]
    assert "palettes.json: OSError" in next(message for name, _, message in checks if name == "palette")


def test_web_smoke_scene_budgets_are_in_the_tool_values():
    assert web_smoke.scene_reference.missing_budgets(BUDGETS) == []
    # コースの画素の下限は、車だけが描かれた絵（コースの画素が0）を、通さない値。空の画素の下限は、背景を写さない絵（960）を、通さない値。
    assert BUDGETS["scene_track_min_px"] > 0 and BUDGETS["scene_car_min_px"] > 0 and BUDGETS["scene_sky_min_px"] > 960
    # 残っていた裏画面の古さの上限は、環境の抜けのある回（実測の最大は 4）を通し、途中で描かなくなった回を、通さない値（筋書きのtick数より、ずっと小さい）。
    assert 4 < BUDGETS["scene_stale_max_ticks"] < 30
    # 筋書き play の線。色の数の下限は、3Dを描かない画面（15色。前の画面の色の上に、HUDが重なる）とタイトル（5色）を通さず、3Dの絵（実測は 28〜30色）を
    # 通す値。左の帯の下限は、踏まない回（0）と、0.3秒だけ踏んだ回（6,021）を通さず、2.5秒踏んだ回（3万以上）を通す値。空の帯の上限は、ポーズを開いた絵
    # （20,520）を通さない値。
    assert 15 + 4 < BUDGETS["web_play_colors_min"] < 28 - 4 and "web_shipped_colors_min" not in BUDGETS
    assert 6_021 < BUDGETS["web_play_moved_min_px"] < 30_000 and 72 < BUDGETS["web_play_sky_max_px"] < 20_520 // 2
    # 観返している間の線。色の数の下限は、3Dを描かない画面（12色）と、リザルト（10色）を通さず、実測（27色）を通す値。左の帯の下限は、止まった絵（0）を通さず、
    # 実測の最小（42,435）を、余裕を持って通す値。抜けた後の色の数の上限は、リザルト（10色）を通し、3Dの絵が残った画面を通さない値。
    assert 12 + 4 < BUDGETS["web_play_replay_colors_min"] < 27 - 4 and 5_000 < BUDGETS["web_play_replay_moved_min_px"] < 42_435 // 2
    assert 10 < BUDGETS["web_play_result_colors_max"] < BUDGETS["web_play_replay_colors_min"]


# --- 保存先に触れると例外になるようにして開く筋書き ---
BLOCKED_TICKS = BUDGETS["web_blocked_ticks"]


def blocked_result(**changes) -> dict:
    """問題の無い、保存先に触れると例外になる筋書きの結果。タイトルのまま、保存先はメモリへ切り替わり、知らせが出ている。"""
    base = {
        "ticks": BLOCKED_TICKS,
        "renders": BLOCKED_TICKS // 2,
        "screen": "title",
        "held_ticks": BLOCKED_TICKS,
        "sim": None,
        "start": None,
        "scene": None,
        "recoveries": None,
        "warmup_ticks": 0,
        "platform": "emscripten",
        "python": "3.14.2",
        "pyxel": "3.0.1",
        "input_source": "adapter",
        "adapter_reads": BLOCKED_TICKS,
        "direct_reads": BLOCKED_TICKS,
        "storage": {"backend": "memory", "ok": True, "notice": storage.NOTICE_MEMORY_FALLBACK, "detail": ""},
    }
    return {**base, **changes}


def blocked_failed(res, a_page=None) -> list:
    return failed(web_smoke.judge_storage_blocked(a_page or page(untilAt=6000), SHA, res, BLOCKED_TICKS))


def blocked_storage(**changes) -> dict:
    return blocked_result(storage={**blocked_result()["storage"], **changes})


def test_web_smoke_clean_storage_blocked_scenario_passes():
    assert blocked_failed(blocked_result()) == []
    assert storage_select.BACKEND_MEMORY == "memory"


@pytest.mark.parametrize(
    "res, names",
    [
        (blocked_storage(backend="localstorage"), ["storage_backend"]),  # 試し書きをせずに、localStorage を使っている
        (blocked_storage(notice=""), ["storage_notice"]),  # 切り替えたのに、知らせが出ていない（表示用の値へ渡っていない）
        (blocked_storage(notice=storage.NOTICE_UNREADABLE), ["storage_notice"]),  # 別の文
        (blocked_storage(notice=None), ["storage_notice"]),
        (blocked_storage(ok=False, detail="StorageError: localStorage is missing"), ["storage_ok"]),
        (blocked_storage(backend="localstorage", ok=False, notice=storage.NOTICE_BACKEND_UNREADABLE), ["storage_backend", "storage_ok", "storage_notice"]),
        (blocked_result(storage=None), ["storage_backend", "storage_ok", "storage_notice"]),
        (blocked_result(screen="race", sim=input_reference.sim_summary(None, BLOCKED_TICKS)), ["screen", "no_world"]),  # タイトルを飛ばして、走行から始まった
        (blocked_result(screen="select"), ["screen"]),
        ({key: value for key, value in blocked_result().items() if key not in ("screen", "sim")}, ["screen", "no_world"]),  # 古い形の結果
        (blocked_result(platform="linux"), ["platform"]),
        (blocked_result(ticks=BLOCKED_TICKS - 1), ["ticks"]),
        (blocked_result(input_source="script"), ["input_source"]),
        (blocked_result(adapter_reads=0), ["adapter_reads"]),
        (blocked_result(direct_reads=2 * BLOCKED_TICKS), ["direct_reads"]),
    ],
)
def test_web_smoke_storage_blocked_each_deviation_fails_under_its_own_name(res, names):
    assert blocked_failed(res) == names


def test_web_smoke_storage_blocked_python_error_and_input_warning_are_reported():
    # 切り替えの判定を誤って、例外が外へ出た形。
    bad = page(untilAt=6000, failures=[{"t": 9, "kind": "error_overlay", "detail": "Traceback\nJsException: SecurityError"}])
    assert blocked_failed(blocked_result(), a_page=bad) == ["error_overlay"]
    assert blocked_failed(blocked_result(), a_page=page(untilAt=6000, console=[WARN_LINE])) == ["input_warn"]


def test_web_smoke_storage_blocked_does_not_look_at_the_timing_lines_or_the_stored_value():
    names = [name for name, _, _ in web_smoke.judge_storage_blocked(page(untilAt=6000), SHA, blocked_result(), BLOCKED_TICKS)]
    assert not set(names) & set(web_smoke.TIMING_CHECKS)
    assert "storage_value" not in names and "storage_main" not in names  # localStorage は読めない。メモリの中は、道具から見えない
    assert names[-5:] == ["screen", "no_world", "storage_backend", "storage_ok", "storage_notice"] and "sim_ids" not in names


def test_web_smoke_blocked_init_script_is_the_block_script_then_the_probe_line():
    script = web_smoke.blocked_init_script(BLOCKED_TICKS)
    lines = script.splitlines()
    assert lines[-1] == f"window.{web_bridge.PROBE_NAME} = " + json.dumps({"ticks": BLOCKED_TICKS}) + ";"
    assert web_smoke.BLOCK_STORAGE_JS.read_text(encoding="utf-8").strip() in script
    assert script.index("localStorage") < script.index(web_bridge.PROBE_NAME)  # 保存先を止めてから、値を置く
    assert BLOCKED_TICKS >= 2  # 知らせを入れた表示用の値が、1度は組み立てられる長さ


def test_web_smoke_block_storage_script_makes_touching_local_storage_throw():
    source = web_smoke.BLOCK_STORAGE_JS.read_text(encoding="utf-8")
    assert web_smoke.BLOCK_STORAGE_JS.name == "block_storage.js"
    assert 'Object.defineProperty(window, "localStorage"' in source and "get()" in source and "throw error;" in source
    assert 'new DOMException(MESSAGE, "SecurityError")' in source
    # ブラウザが自分で投げる例外と同じく、stack を持たせる（無いと、Pythonから見える例外の名が変わる。実測）。
    assert 'Object.defineProperty(error, "stack"' in source


def test_web_smoke_browser_runner_reads_local_storage_only_when_asked_and_through_the_guarded_call():
    source = web_smoke.WEBRUN.read_text(encoding="utf-8")
    assert '"--local-storage": "localStorage"' in source
    assert source.count("if (opt.localStorage) result.localStorage = await readStorage(ask, opt.localStorage);") == 1  # 頼まれたときだけ
    # ページへの問い合わせは、時間切れつきの口（ask）を通す。
    block = source[source.index("function readStorage("):source.index("async function drive(")]
    assert "return ask(" in block and "page.evaluate(" not in block
    assert "window.localStorage.getItem(key)" in block and "key.startsWith(head)" in block


def test_web_smoke_browser_runner_reloads_in_the_same_context_and_gives_the_probe_to_the_second_start_only():
    # 差し込むのは、1度目を見終わった後（先に差し込むと、1度目も検証の口つきで始まる）。読み直しは、同じページ、同じ文脈（localStorage が残る）。
    source = web_smoke.WEBRUN.read_text(encoding="utf-8")
    assert '"--reload-init-script": "reloadInitScript"' in source
    block = source[source.index("async function drive("):source.index("async function main()")]
    opened, looked, first, probe, again, second = (block.index(text) for text in (
        "page.goto(pageUrl", "await startAndWatch(browser, page, opt, result, { ...env, ask }, again ?", "result.first = {",
        "await page.context().addInitScript(opt.reloadInitScript)", "await page.reload(", "{ steps: false, watchMs: 0,",
    ))
    assert opened < looked < first < probe < again < second
    assert source.count("addInitScript(") == 2 and "newContext(" not in block  # ほかに差し込むのは、開く前の --init-script だけ


# --- 開始の指定（車、コース、走らせ方）が、ブラウザ版の世界に届いていること。世界のある、どの筋書きでも見る ---
def test_web_smoke_every_scenario_with_a_world_checks_what_the_world_used():
    judged = {
        "probe": (probe_failed, result), "script": (script_failed, script_result), "gamepad": (pad_failed, pad_result), "drive": (drive_failed, drive_result),
        "tab": (tab_failed, tab_result), "swipe": (swipe_failed, swipe_result), "options": (options_failed, options_result), "r_stick": (stick_failed, stick_result),
    }
    wants = {"drive": DRIVE.start, "options": web_smoke.OPTIONS_WANT, "r_stick": web_smoke.STICK_START}  # 走行の場面は、筋書きの車とコース。操作設定は、替えた値
    # shipped と storage_blocked は、開始の指定を渡さず、タイトルのまま終わる。play は、検証の口が無いので、世界の値を読めない（絵で見る）。replay は、世界の無い
    # 画面で終わるので、車とコースを、開いているリプレイの要約で見る。
    assert set(judged) == set(web_smoke.SCENARIOS) - {"shipped", "storage_blocked", "play", "replay"}
    for name, (failed_of, result_of) in judged.items():
        want = wants[name].as_value() if name in wants else GIVEN_START
        # 3Dの絵を見る筋書きでは、場面の id とも食い違う。
        names = ["sim_ids", "scene_ids"] if name in ("probe", "drive") else ["sim_ids"]
        assert want != APP_START and failed_of(result_of(start=want)) == [], name
        elsewhere = {"akane_short": "test_loop", "test_loop": "akane_short"}[want["track"]]
        for other in (APP_START if name != "drive" else GIVEN_START, {**want, "track": elsewhere}, None):  # 渡した値を捨てて、既定で回った、など
            assert failed_of(result_of(start=other)) == names, (name, other)
        slower = {**want, "options": {**want["options"], "assist": False}}
        assert failed_of(result_of(start=slower)) == ["sim_ids"], name  # 走らせ方だけが違う


def test_web_smoke_desktop_reference_starts_from_the_same_start(monkeypatch, tmp_path):
    # デスクトップ版の参照も、同じ開始の指定で回す（渡さないと、アプリの既定の走らせ方になり、ブラウザ版と、別の走らせ方を比べる）。
    seen = []

    def fake_run(cmd, timeout=None, env=None, cwd=None):
        seen.append(env)
        return 1, "", ""

    monkeypatch.setattr(web_smoke, "WORK", tmp_path)
    monkeypatch.setattr(web_smoke, "run", fake_run)
    other = input_reference.tool_start("tsubame", "akane_short")
    assert web_smoke.desktop_result("probe", 60) is None and web_smoke.desktop_result("drive", 60, None, other) is None
    assert [json.loads(env["CP_SMOKE_START"]) for env in seen] == [GIVEN_START, other.as_value()]


# --- 筋書きの並びと、直読みの警告（どの筋書きでも見る） ---
def test_web_smoke_scenarios_come_in_the_fixed_order():
    assert web_smoke.SCENARIOS == ("shipped", "probe", "script", "gamepad", "storage_blocked", "drive", "replay", "play", "tab", "swipe", "options", "r_stick")
    assert tuple(web_smoke.RUNNERS) == web_smoke.SCENARIOS
    assert set(web_smoke.TIMED) == {"probe", "drive", "replay"} < set(web_smoke.SCENARIOS) and BUDGETS["web_side_by_side"] == 2


def test_web_smoke_input_warning_fails_the_shipped_and_the_probe_scenario():
    # 直読みは、読めないときに「未接続」と同じ値を返す。読み方の誤りは、警告の行でしか拾えない。
    assert failed(judge_shipped(shipped_page(console=[WARN_LINE]), SHA)) == ["input_warn"]
    assert probe_failed(result(), a_page=probe_page(console=[WARN_LINE])) == ["input_warn"]


def test_web_smoke_other_console_lines_are_not_input_warnings():
    lines = [{"t": 1, "type": "warning", "text": "some other warning"}, {"t": 2, "type": "log", "text": "CP_PROBE_DONE"}]
    assert failed(judge_shipped(shipped_page(console=lines), SHA)) == []


# --- 走行中に、タブが隠れて、戻る筋書き ---
TAB_TICKS, TAB_AT = BUDGETS["web_tab_ticks"], BUDGETS["web_tab_hide_tick"]


def tab_levels(before: float = 2300, after: float = 0, step: int = 20) -> list:
    """出音の控え。隠れる前は、大きさ before（山は、その2倍）。隠れた後は、2回ぶんが、まだ前の音で、300 ms の後は、山が after。"""
    levels = [[at, before, 2 * before] for at in range(-500, 40, step)]
    return levels + [[at, 0 if at >= 300 else 5, after if at >= 300 else 13] for at in range(40, 500, step)]


def tab_hidden(**changes) -> dict:
    return {"hide_tick": TAB_AT, "show_tick": TAB_AT, "hidden_ms": 501, "kept": 1, "levels": tab_levels(), **changes}


def tab_line(value) -> dict:
    return {"t": 9, "type": "log", "text": f"CP_HIDDEN_TAB {value if type(value) is str else json.dumps(value)}"}


def tab_result(**changes) -> dict:
    """問題の無い、タブが隠れる筋書きの結果。隠れた時のtickで、世界が止まり、ポーズのまま終わる。"""
    base = {
        "ticks": TAB_TICKS, "screen": "pause", "held_ticks": TAB_TICKS - TAB_AT, "sim": {"tick": TAB_AT}, "start": GIVEN_START, "platform": "emscripten",
        "input_source": "script", "adapter_reads": 0, "direct_reads": 0, "audio": {"engine": TAB_AT, "stops": 2},
    }
    return {**base, **changes}


def tab_failed(res, hidden=None, a_page=None) -> list:
    return failed(web_smoke.judge_tab(a_page or page(untilAt=6000), SHA, res, hidden or tab_hidden(), TAB_TICKS, BUDGETS))


def test_web_smoke_clean_tab_scenario_passes():
    assert tab_failed(tab_result()) == []
    # 隠す時までに、隠れる前の 500 ms の音が録れ、止めた直後を除いても、見る所が残る長さ。
    assert TAB_AT / 60 > 0.5 and TAB_TICKS - TAB_AT >= 60 and BUDGETS["web_tab_hidden_ms"] >= web_smoke.TAB_QUIET_FROM_MS + 150


@pytest.mark.parametrize("res, hidden, names", [
    (tab_result(screen="race", held_ticks=0, sim={"tick": TAB_TICKS}), tab_hidden(), ["screen", "stopped"]),  # 隠れても、ポーズにならない
    (tab_result(screen="race", held_ticks=1, sim={"tick": TAB_TICKS - 1}), tab_hidden(), ["screen", "stopped"]),  # ポーズを開いて、すぐ再開した
    (tab_result(sim=None), tab_hidden(), ["stopped"]),
    (tab_result(audio={"stops": 0}), tab_hidden(levels=tab_levels(after=4600)), ["audio_stops", "silent"]),  # 音を止めていない
    (tab_result(audio={"stops": 1}), tab_hidden(), ["audio_stops"]),  # 合図の片方しか、受けていない
    (tab_result(audio=None), tab_hidden(), ["audio_stops"]),
    (tab_result(), tab_hidden(levels=tab_levels(after=51)), ["silent"]),
    (tab_result(), tab_hidden(levels=[row for row in tab_levels() if row[0] < 330]), ["silent"]),  # 隠れている間の控えが、足りない
    (tab_result(), tab_hidden(show_tick=TAB_AT + 1), ["frozen"]),  # 隠している間に、更新が進んだ
    (tab_result(), tab_hidden(kept=0), ["frozen"]),  # 画面の更新を止めていない（Pyxelが、自分で止めただけ）
    (tab_result(), {key: value for key, value in tab_hidden().items() if key != "kept"}, ["frozen"]),
    (tab_result(), tab_hidden(hide_tick=None, show_tick=None), ["frozen", "stopped"]),
    (tab_result(platform="linux"), tab_hidden(), ["platform"]),
    (tab_result(ticks=TAB_TICKS - 1), tab_hidden(), ["ticks"]),
    (tab_result(input_source="adapter"), tab_hidden(), ["input_source"]),
])
def test_web_smoke_tab_each_deviation_fails_under_its_own_name(res, hidden, names):
    assert tab_failed(res, hidden) == names


def test_web_smoke_tab_reads_the_one_line_of_the_hide_script():
    want = tab_hidden()
    assert web_smoke.read_hidden_tab(page(console=[{"t": 1, "type": "log", "text": "x"}, tab_line(want)])) == want
    for lines in ([], [tab_line(want), tab_line(want)], [tab_line("{")], [tab_line("[]")], [tab_line({**want, "levels": None})], [tab_line({**want, "levels": [[1, 2]]})],
                  [tab_line({**want, "levels": [[1, 2, "x"]]})]):
        assert web_smoke.read_hidden_tab(page(console=lines)) is None
    assert web_smoke.tab_sound(want) == (2300, [0] * 10) and web_smoke.tab_sound(tab_hidden(levels=[])) == (0.0, [])


@pytest.mark.parametrize("console, state, reason", [
    ([tab_line(tab_hidden())], True, ""),
    ([], None, "tab_not_hidden"),  # 隠れた形を、作れていない
    ([tab_line(tab_hidden(levels=[]))], None, "no_sound_recorded"),  # 出音を、控えられていない
    ([tab_line(tab_hidden(levels=tab_levels(before=0)))], None, "no_sound_recorded"),  # 隠れる前から、鳴っていない（無音の確かめだけでは、通ってしまう）
    ([tab_line(tab_hidden(levels=tab_levels(before=BUDGETS["web_tab_sound_min"] - 1)))], None, "no_sound_recorded"),
])
def test_web_smoke_tab_without_a_sound_before_it_was_hidden_is_not_a_pass(monkeypatch, console, state, reason):
    monkeypatch.setattr(web_smoke, "open_with_probe", lambda *args: (page(untilAt=6000, console=console), tab_result(), None, ""))
    checks, _, got = web_smoke.scenario_tab(argparse.Namespace(timeout=9), BUDGETS, SHA, {"tab_init_script": ""})
    assert got == reason and (checks is None if state is None else failed(checks) == [])


def test_web_smoke_tab_init_script_captures_the_sound_before_it_hides_the_tab():
    script = web_smoke.tab_init_script(TAB_TICKS, TAB_AT, 500)
    lines = script.splitlines()
    assert lines[0] == f'window.CP_HIDE_TAB = {{"tick": {TAB_AT}, "ms": 500}};'
    probe = web_bridge.read_probe(types.SimpleNamespace(JSON=types.SimpleNamespace(stringify=lambda value: value), CP_PROBE=lines[-1].partition(" = ")[2][:-1]))
    assert (probe.ticks, probe.trace_max >= 1, probe.start.as_value()) == (TAB_TICKS, True, GIVEN_START)  # 入力の跡を頼むと、アプリが tick の印を置く
    assert probe.script.frame_at(TAB_TICKS - 1).throttle_digital == 1 and probe.script.frame_at(0).pressed == frozenset()
    # 名は、差し込むスクリプトと同じ。出音を控えるスクリプトが先（隠すスクリプトが、控えを読む）。
    source = web_smoke.HIDE_TAB_JS.read_text(encoding="utf-8")
    assert all(name in source for name in (web_smoke.TAB_PLAN_NAME, f"`{web_smoke.TAB_MARK} ", web_bridge.TICK_NAME, "window.CP_AUDIO_LEVELS"))
    assert script.index("window.CP_AUDIO_LEVELS = levels") < script.index("window.CP_AUDIO_LEVELS.filter")
    # 投げる合図は2つ。画面の更新は、もう予約してある1回も、溜める（溜めないと、Pyxelが、自分で音を止める）。
    assert source.count(".dispatchEvent(new Event(") == web_smoke.TAB_SIGNALS + 1  # 隠すときの2つと、戻すときの1つ
    assert "later((time) => (stopped ? kept.push(draw) : draw(time)))" in source


# --- スマホの形で開いて、画面をなぞる筋書き ---
def trace_report(rows, max_changes: int = 100000) -> dict:
    """tickごとの値の列から、アプリが出す形の入力の跡を作る。"""
    trace = InputTrace(max_changes)
    for tick, row in enumerate(rows):
        trace.on_tick(tick, row)
    return trace.report()


SWIPE_TICKS = BUDGETS["web_swipe_ticks"]  # 回すtick数
SWIPE_STEPS = web_smoke.swipe_steps(70.0)
SWIPE_AT = [sum(step["wait"] for step in SWIPE_STEPS[:index + 1]) + 2 * index for index in range(len(SWIPE_STEPS))]  # 手ごとの、行ったtick（1手で2 tick遅れる形）
SWIPE_PAUSE = next(index for index, step in enumerate(SWIPE_STEPS) if step.get("touch") and step["touch"][-1][0] == 4)  # STARTを押す手
SWIPE_WORLD = SWIPE_AT[SWIPE_PAUSE] + 1  # ポーズを開くまでに、世界が進むtick数
PAD_CROSS, PAUSE = 1 << BUTTONS.index("left"), 1 << BUTTONS.index("pause")


def swipe_values() -> list:
    """手ごとの、舵のアナログ値（千分率）。指の動きだけから計算し直す（アプリの側の計算は、使わない）。舵の指は、後から触れたほうで、いつも左半分から始まる。"""
    full, holder, center, values = 70.0, None, 0.0, []
    for index, step in enumerate(SWIPE_STEPS):
        if "touch" not in step or index >= SWIPE_PAUSE:  # 短くたたく手と、要素を控える手では、変わらない。ポーズの間は0
            values.append(values[-1] if index < SWIPE_PAUSE else 0)
            continue
        gas, *fingers = step["touch"]
        assert gas[0] == 1  # アクセルの指は、離さない
        number, x = fingers[-1][:2] if fingers else (None, 0.0)
        if number != holder:
            assert x < web_smoke.SWIPE_PHONE[0] / 2
            holder, center = number, x
        center = min(max(center, x - full), x + full)
        values.append(round((center - x) / full * 1000))
    return values


SWIPE_VALUES = swipe_values()


def swipe_changed(changes: dict) -> list:
    """手ごとの舵の値のうち、挙げた手（番号）だけを替えたもの。"""
    return [changes.get(index, value) for index, value in enumerate(SWIPE_VALUES)]


def swipe_rows(values=SWIPE_VALUES, **at) -> list:
    """入力の跡の列。手を行った次のtickから、その手の舵の値（values）になる。最初の手から終わりまで、アクセルを押している。at は、値の名ごとの {tick: 値} の上書き。"""
    rows = []
    for tick in range(SWIPE_TICKS):
        done = sum(at_tick < tick for at_tick in SWIPE_AT)  # 済んだ手の数
        row = [values[done - 1] if done else 0, 0, 0, 1 if done else 0, 0, 0, PAUSE if tick == SWIPE_WORLD else 0, PAUSE if tick == SWIPE_WORLD else 0]
        for name, changes in at.items():
            row[QUANTIZED_FIELDS.index(name)] = changes.get(tick, row[QUANTIZED_FIELDS.index(name)])
        rows.append(tuple(row))
    return rows


def swipe_result(rows=None, **changes) -> dict:
    """問題の無い、画面をなぞる筋書きの結果。"""
    rows = swipe_rows() if rows is None else rows
    base = {
        "ticks": SWIPE_TICKS, "screen": "pause", "held_ticks": SWIPE_TICKS - SWIPE_WORLD, "start": GIVEN_START, "platform": "emscripten",
        "input_source": "adapter", "adapter_reads": SWIPE_TICKS, "direct_reads": SWIPE_TICKS, "swipe_ticks": 143, "inputs": trace_report(rows),
        "sim": {"tick": SWIPE_WORLD, "input_digest": input_reference.digest_of(rows[:SWIPE_WORLD]), "steer_e5": 0, "lateral_mm": -2300},
    }
    return {**base, **changes}


def swipe_look(name: str, cross=True, box=(8.0, 261.0, 169.0, 51.0), knob="translateX(-100%)") -> dict:
    """要素の控え。走行中は、十字の絵が隠れて、ガイドが出ている（cross は、十字の絵が見えているか）。"""
    elements = {
        "pyxel-gamepad-cross": {"visible": cross, "box": [8.4, 201.7, 168.8, 168.8], "child": None},
        "cp-steer-guide": {"visible": not cross, "box": list(box), "child": knob},
    }
    return {"name": name, "elements": elements}


def swipe_page(race=None, pause=None, steps=len(SWIPE_STEPS), last=SWIPE_AT[-1]) -> dict:
    """実行役の結果。steps は、済んだ手の数。last は、最後の手を行ったtick。"""
    done = [{"tick": tick, **{key: value for key, value in step.items() if key != "wait"}} for tick, step in zip(SWIPE_AT, SWIPE_STEPS)][:steps]
    done[-1]["tick"] = min(last, SWIPE_AT[steps - 1]) if last < SWIPE_TICKS else last
    return page(untilAt=14000, looks=[race or swipe_look("race", cross=False), pause or swipe_look("pause", knob="translateX(0%)")], steps=done)


def swipe_failed(res, a_page=None) -> list:
    return failed(web_smoke.judge_swipe(a_page or swipe_page(), SHA, res, SWIPE_TICKS))


def test_web_smoke_clean_swipe_scenario_passes():
    assert swipe_failed(swipe_result()) == []


@pytest.mark.parametrize("res, a_page, names", [
    (swipe_result(swipe_rows([0] * len(SWIPE_STEPS))), None, ["steer"]),  # スワイプが、舵に届いていない
    (swipe_result(swipe_rows([-value for value in SWIPE_VALUES])), None, ["steer"]),  # 左右が逆
    (swipe_result(swipe_rows(swipe_changed({4: -1000}))), None, ["steer"]),  # 行き過ぎた指を戻し始めても、舵が戻らない（中心がついてこない）
    # 離しても、0に戻らない。次に触れた時に0になるので、舵の値の並びは同じ（手ごとに見る確かめだけが拾う）。
    (swipe_result(swipe_rows(swipe_changed({5: -500}))), None, ["lets_go"]),
    (swipe_result(swipe_rows(swipe_changed({9: 500}))), None, ["lets_go"]),
    (swipe_result(swipe_rows(swipe_changed({len(SWIPE_STEPS) - 3: 500}))), None, ["steer"]),  # ポーズの間も、舵になる
    (swipe_result(swipe_rows(steer_digital={40: 1})), None, ["cross_is_dropped"]),
    (swipe_result(swipe_rows(held={40: PAD_CROSS})), None, ["cross_is_dropped"]),
    (swipe_result(swipe_rows(pressed={151: PAD_CROSS})), None, ["cross_is_dropped"]),
    (swipe_result(swipe_rows(throttle_digital={95: 0})), None, ["other_finger"]),
    (swipe_result(sim={**swipe_result()["sim"], "input_digest": 5}), None, ["sim_from_trace"]),
    (swipe_result(sim={**swipe_result()["sim"], "steer_e5": -40}), None, ["centered"]),
    (swipe_result(sim={**swipe_result()["sim"], "lateral_mm": 2300}), None, ["turned"]),
    (swipe_result(sim=None), None, ["sim_from_trace", "centered", "turned", "screen"]),
    (swipe_result(screen="race"), None, ["screen"]),
    (swipe_result(held_ticks=0), None, ["screen"]),
    (swipe_result(inputs=None), None, ["trace_complete", "steer", "lets_go", "cross_is_dropped", "other_finger", "sim_from_trace"]),
    (swipe_result(inputs={**trace_report(swipe_rows()), "truncated": True}), None, ["trace_complete", "steer", "lets_go", "cross_is_dropped", "other_finger", "sim_from_trace"]),
    (swipe_result(platform="linux"), None, ["platform"]),
    (swipe_result(ticks=SWIPE_TICKS - 1), None, ["ticks"]),
    (swipe_result(input_source="script"), None, ["input_source"]),
    # 指の手が、足りない。最後の手が、回し終わった後。
    (swipe_result(), swipe_page(steps=len(SWIPE_STEPS) - 1), ["steps"]),
    (swipe_result(), swipe_page(last=SWIPE_TICKS), ["steps"]),
    (swipe_result(), page(untilAt=14000), ["steps", "lets_go", "guide", "guide_place"]),
    # 絵の出方：走行中も十字のまま、ポーズでもガイドのまま、ガイドの置き場所と大きさ、つまみ。
    (swipe_result(), swipe_page(race=swipe_look("race", cross=True)), ["guide"]),
    (swipe_result(), swipe_page(pause=swipe_look("pause", cross=False)), ["guide"]),
    (swipe_result(), swipe_page(race=swipe_look("race", cross=False, box=(8.0, 305.0, 98.0, 29.0))), ["guide_place"]),  # 絵が読み込まれる前の大きさ
    (swipe_result(), swipe_page(race=swipe_look("race", cross=False, knob="translateX(100%)")), ["guide_place"]),
    (swipe_result(), swipe_page(race=swipe_look("race", cross=False, box=(8.0, 261.0, None, 51.0))), ["guide_place"]),
])
def test_web_smoke_swipe_each_deviation_fails_under_its_own_name(res, a_page, names):
    assert swipe_failed(res, a_page) == names


def test_web_smoke_swipe_steps_are_the_ones_the_expected_runs_were_counted_from():
    # 手の並びから計算し直した舵の値（swipe_values()）の、同じ値の続きをまとめると、SWIPE_RUNS になる。
    places = web_smoke.swipe_places()
    assert [0, *(value for index, value in enumerate(SWIPE_VALUES) if index and value != SWIPE_VALUES[index - 1])] == web_smoke.SWIPE_RUNS
    assert [step["tap"][1:] for step in SWIPE_STEPS if "tap" in step] == [list(places["arm"])] * 3
    assert min(step["wait"] for step in SWIPE_STEPS[:-1]) == 10 > web_smoke.SWIPE_LIFTED_AFTER  # 離した後の舵は、次の手の前に見る
    waits = sum(step["wait"] for step in SWIPE_STEPS)
    assert waits == 315 and SWIPE_TICKS >= waits + 8 * len(SWIPE_STEPS)  # 手ごとに、数tick遅れる
    assert {name: tuple(round(value) for value in place) for name, place in places.items()} == {"A": (751, 337), "arm": (42, 286), "start": (464, 362), "other": (253, 117)}


def test_web_smoke_swipe_opens_the_page_as_a_phone(monkeypatch):
    seen = {}

    def opened(name, timeout, script, sha, extra=()):
        seen.update(name=name, script=script, extra=dict(zip(extra[::2], extra[1::2])))
        return swipe_page(), swipe_result(), None, ""

    monkeypatch.setattr(web_smoke, "open_with_probe", opened)
    checks, facts, reason = web_smoke.scenario_swipe(argparse.Namespace(timeout=9), BUDGETS, SHA, {"swipe_steps": SWIPE_STEPS})
    assert failed(checks) == [] and reason == "" and facts == [f"swipe_ticks=143 swipe_last_step={SWIPE_AT[-1]}/{SWIPE_TICKS}"]
    assert seen["name"] == "swipe" and seen["extra"]["--phone"] == "844x390" and json.loads(seen["extra"]["--steps"]) == json.loads(json.dumps(SWIPE_STEPS))
    assert json.loads(seen["extra"]["--look"]) == ["pyxel-gamepad-cross", "cp-steer-guide"]
    assert '"script"' not in seen["script"] and '"trace_max": 400' in seen["script"]  # 台本は渡さない（渡すと、指を読まない）


# --- 台本を渡して開く筋書き ---
def script_rows() -> list:
    return input_reference.quantized_rows(SCRIPT, SCRIPT_TICKS)


def script_result(**changes) -> dict:
    """問題の無い、台本を渡した筋書きの結果。"""
    base = {
        "ticks": SCRIPT_TICKS,
        "renders": SCRIPT_TICKS // 2,
        "screen": "race",
        "held_ticks": 18,
        "recoveries": 1,
        "scene": {"view": "bumper"},  # 3Dの絵の値のうち、見るのは、視点の名だけ
        "sim": dict(SCRIPT_SIM),
        "warmup_ticks": 0,
        "platform": "emscripten",
        "python": "3.14.2",
        "pyxel": "3.0.1",
        "input_source": "script",
        "adapter_reads": 0,
        "direct_reads": 0,  # 台本のときは、入力アダプタも直読みも呼ばない
        "start": GIVEN_START,
        "inputs": trace_report(script_rows()),
    }
    return {**base, **changes}


SAME = object()  # デスクトップ版を、もう1度回したときの世界の要約が、1回目と同じ、という印


def script_failed(res, desktop_sim=None, a_page=None, again_sim=SAME, tolerance: int = SIM_TOLERANCE) -> list:
    """台本の筋書きの判定で、落ちた確かめの名。again_sim は、デスクトップ版を、もう1度回したときの、世界の要約（既定は、1回目と同じ）。"""
    sim = dict(SCRIPT_SIM) if desktop_sim is None else desktop_sim
    again = dict(sim) if again_sim is SAME else again_sim
    return failed(web_smoke.judge_script(a_page or page(untilAt=6000), SHA, res, sim, SCRIPT, SCRIPT_TICKS, tolerance, again))


def changed_row(rows: list, tick: int, **values) -> list:
    """rows の tick の値を、名前で書き換えた列。"""
    row = list(rows[tick])
    for name, value in values.items():
        row[FIELD[name]] = value
    return [*rows[:tick], tuple(row), *rows[tick + 1:]]


def test_web_smoke_clean_script_scenario_passes():
    assert script_failed(script_result()) == []


def test_web_smoke_script_scenario_runs_past_the_end_of_the_script():
    assert SCRIPT_TICKS > SCRIPT.total_ticks  # 台本を過ぎた後の、何も押していない入力も通す
    assert BUDGETS["web_input_trace_max"] > len(trace_report(script_rows())["changes"])  # 打ち切りにならない


@pytest.mark.parametrize(
    "res, names",
    [
        (script_result(platform="linux"), ["platform"]),
        (script_result(ticks=SCRIPT_TICKS - 1), ["ticks"]),
        (script_result(input_source="adapter"), ["input_source"]),
        (script_result(input_source="mixed"), ["input_source"]),
        (script_result(input_source=None), ["input_source"]),
        (script_result(adapter_reads=SCRIPT_TICKS), ["adapter_reads"]),
        (script_result(adapter_reads=None), ["adapter_reads"]),
        (script_result(direct_reads=SCRIPT_TICKS), ["direct_reads"]),  # 台本のときも、直読みを呼んでいる
        (script_result(direct_reads=1), ["direct_reads"]),
        (script_result(direct_reads=None), ["direct_reads"]),
        (script_result(sim={"tick": SCRIPT_TICKS - 18, "input_digest": 1}), ["sim", "sim_reference"]),
        (script_result(sim=None), ["end_sim_tick", "sim", "sim_reference"]),
        # 終わりの、画面の状態。道具の側の数と違う。
        (script_result(screen="pause"), ["end_screen"]),
        (script_result(held_ticks=0), ["end_held_ticks"]),
        (script_result(held_ticks=18.0), ["end_held_ticks"]),
        (script_result(recoveries=0), ["end_recoveries"]),
        (script_result(recoveries=True), ["end_recoveries"]),
        (script_result(scene={"view": "chase"}), ["end_view"]),
        (script_result(scene=None), ["end_view"]),
        (script_result(inputs=None), ["trace_complete", "trace"]),
        (script_result(inputs=trace_report(script_rows(), max_changes=5)), ["trace_complete", "trace"]),
        (script_result(inputs={**trace_report(script_rows()), "truncated": True}), ["trace_complete", "trace"]),
        (script_result(inputs=trace_report(changed_row(script_rows(), 40, steer_digital=0))), ["trace"]),
        (script_result(inputs=trace_report(changed_row(script_rows(), SCRIPT_TICKS - 1, held=1))), ["trace"]),
        (script_result(inputs=trace_report([script_rows()[0], *script_rows()[:-1]])), ["trace"]),  # 1 tick遅れ
        (script_result(inputs=trace_report([(0,) * 8] * SCRIPT_TICKS)), ["trace"]),  # 入力アダプタから読んだ（何も押していない）
    ],
)
def test_web_smoke_script_each_deviation_fails_under_its_own_name(res, names):
    assert script_failed(res) == names


def test_web_smoke_script_summary_must_equal_the_desktop_one_and_the_reference():
    # デスクトップ版だけが違う（ブラウザ版は参照と同じ）なら、sim だけが落ちる。
    assert script_failed(script_result(), desktop_sim={"tick": SCRIPT_TICKS, "input_digest": 1}) == ["sim"]
    # 何も押していない入力で回した世界の要約は、台本の参照と違う。
    neutral = input_reference.sim_summary(None, SCRIPT_TICKS - 18)
    assert script_failed(script_result(sim=neutral), desktop_sim=neutral) == ["sim_reference"]
    # ポーズの間も世界を進めた要約（世界を直に回した値）は、デスクトップ版も同じ誤りなら、数と、参照で落ちる。
    straight = input_reference.sim_summary(SCRIPT, SCRIPT_TICKS)
    assert script_failed(script_result(sim=straight, held_ticks=0), desktop_sim=straight) == ["end_held_ticks", "end_sim_tick", "sim_reference"]


def test_web_smoke_script_end_values_are_those_of_the_flow():
    # 道具の側に書いた数と、参照（画面の状態を通した値）が、同じ。台本を変えたら、数え直す。
    want = input_reference.flow_reference(SCRIPT, SCRIPT_TICKS)
    assert {name: want[name] for name in web_smoke.SCRIPT_END} == web_smoke.SCRIPT_END == {"screen": "race", "held_ticks": 18, "recoveries": 1, "view": "bumper"}
    assert SCRIPT_SIM["tick"] == SCRIPT_TICKS - 18 == 102


# --- 世界の要約の突き合わせ（デスクトップ版とブラウザ版。項目ごとの比べ方） ---
def drive_summary() -> dict:
    """運転役の台本を回した、世界の要約（車の項目が、0でない値を持つ見本）。"""
    return fingerprint.summary_of(fingerprint.scenario_named("drive_900"))


PERIODS = input_reference.summary_periods()
LAP_MM = PERIODS["s_mm"]
NEAR_FIELDS = ("x_mm", "z_mm", "vx_mm_s", "vz_mm_s", "yaw_rate_e5", "steer_e5", "rpm", "lateral_mm", "odometer_mm", "top_speed_mm_s", "progress_mm", "last_lap_ms", "best_lap_ms", "boost_e3")
EXACT_FIELDS = ("tick", "input_digest", "seed", "rng_ai", "car", "track", "gear", "surface", "shifts", "wall_hits", "reverse_count", "requery_count", "laps", "gate")


def differences(got, want, tolerance: int = SIM_TOLERANCE) -> list:
    return input_reference.summary_differences(got, want, tolerance, PERIODS)


def test_web_smoke_summary_tolerance_is_two_steps_of_the_quantization():
    assert SIM_TOLERANCE == 2 and type(SIM_TOLERANCE) is int
    assert PERIODS == {"heading_e5": 628319, "s_mm": LAP_MM} and 700_000 < LAP_MM < 760_000  # 仮の周回路は、約733 m


def test_web_smoke_summaries_that_are_the_same_have_no_difference_even_with_no_tolerance():
    summary = drive_summary()
    assert differences(summary, dict(summary)) == [] and differences(summary, dict(summary), 0) == []
    assert set(NEAR_FIELDS) | set(EXACT_FIELDS) | {"heading_e5", "s_mm"} == set(summary)  # 下のテストが、全部の項目を通る


@pytest.mark.parametrize("name", NEAR_FIELDS)
@pytest.mark.parametrize("sign", [1, -1])
def test_web_smoke_near_fields_may_differ_by_the_tolerance_and_no_more(name, sign):
    summary = drive_summary()
    assert differences({**summary, name: summary[name] + sign * SIM_TOLERANCE}, summary) == []
    lines = differences({**summary, name: summary[name] + sign * (SIM_TOLERANCE + 1)}, summary)
    assert len(lines) == 1 and lines[0].startswith(f"{name}: ") and "3" in lines[0]
    assert len(differences({**summary, name: summary[name] + sign}, summary, 0)) == 1  # 許容差が0なら、1つの違いも通さない


@pytest.mark.parametrize("name", EXACT_FIELDS)
def test_web_smoke_exact_fields_must_be_the_same(name):
    # 回数の項目を、許容差つきにしない（変速の回数が1違っても、通ってしまう）。
    summary = drive_summary()
    other = summary[name] + 1 if type(summary[name]) is int else summary[name] + "x"
    lines = differences({**summary, name: other}, summary)
    assert len(lines) == 1 and lines[0].startswith(f"{name}: ") and "完全一致" in lines[0]


def test_web_smoke_heading_is_compared_around_the_turn():
    summary = drive_summary()
    # 向きは、−π〜π に折り返した値。π の両側（+314159 と −314159）は、1刻みの違い。
    assert differences({**summary, "heading_e5": 314159}, {**summary, "heading_e5": -314159}) == []
    assert differences({**summary, "heading_e5": -314158}, {**summary, "heading_e5": 314159}) == []
    assert len(differences({**summary, "heading_e5": 314159}, {**summary, "heading_e5": -314150})) == 1
    assert len(differences({**summary, "heading_e5": 100}, {**summary, "heading_e5": 103})) == 1  # 折り返さない所でも、許容差まで
    assert differences({**summary, "heading_e5": 100}, {**summary, "heading_e5": 102}) == []
    assert len(differences({**summary, "heading_e5": 0}, {**summary, "heading_e5": 314159})) == 1  # 逆向きは、違い


def test_web_smoke_distance_along_the_track_is_compared_around_the_lap():
    summary = drive_summary()
    # コースに沿った距離は、0以上、全長未満。スタートの線の両側（全長の手前1 mm と、0 mm）は、1刻みの違い。
    assert differences({**summary, "s_mm": LAP_MM - 1}, {**summary, "s_mm": 0}) == []
    assert differences({**summary, "s_mm": 1}, {**summary, "s_mm": LAP_MM - 1}) == []
    assert len(differences({**summary, "s_mm": 2}, {**summary, "s_mm": LAP_MM - 1})) == 1
    assert len(differences({**summary, "s_mm": 0}, {**summary, "s_mm": LAP_MM // 2})) == 1  # 半周の違い
    # 走った距離と、進行距離は、折り返さない（1周ぶんの違いは、違い）。
    for name in ("odometer_mm", "progress_mm"):
        assert len(differences({**summary, name: summary[name] + LAP_MM}, summary)) == 1


@pytest.mark.parametrize("bad", [258687.0, "258687", None, True, [258687]])
def test_web_smoke_a_quantized_field_that_is_not_an_integer_is_a_difference(bad):
    summary = drive_summary()
    for name in ("odometer_mm", "heading_e5", "s_mm"):
        lines = differences({**summary, name: bad}, summary)
        assert len(lines) == 1 and "整数" in lines[0], name


def test_web_smoke_a_field_on_one_side_only_or_no_summary_is_a_difference():
    summary = drive_summary()
    without = {key: value for key, value in summary.items() if key != "gear"}
    assert len(differences(without, summary)) == 1 and len(differences(summary, without)) == 1
    assert len(differences({"tick": 900}, summary)) == len(summary) - 1
    for nothing in (None, [], "sim", 5):
        assert len(differences(nothing, summary)) == 1 and len(differences(summary, nothing)) == 1


def test_web_smoke_a_field_without_a_compare_rule_is_an_error_not_a_pass():
    # 比べ方の表（cp_core/sim.py の SUMMARY_FIELDS）に無い項目が、要約にあれば、見ずに通さない。道具は、2にする。
    summary = drive_summary()
    grown = {**summary, "lap": 1}
    assert input_reference.unknown_summary_fields(grown, summary, None) == ["lap"]
    assert web_smoke.summary_fields_without_rule(summary, {**summary, "zz": 1, "aa": 2}) == ["aa", "zz"]
    assert input_reference.unknown_summary_fields(summary, dict(summary)) == []
    for got, want in ((grown, summary), (summary, grown), (grown, grown)):
        with pytest.raises(ValueError, match="lap"):
            differences(got, want)
    # 判定の関数は、例外にせず、落とす（筋書きの側が、先に、回り切れないにする）。
    name, ok, message = web_smoke.summary_check("sim", grown, grown, SIM_TOLERANCE, PERIODS, "デスクトップ版")
    assert (name, ok) == ("sim", False) and "lap" in message
    # 折り返して比べる項目の、1周の長さが無い。
    with pytest.raises(ValueError, match="s_mm"):
        input_reference.summary_differences(summary, summary, SIM_TOLERANCE, {"heading_e5": 628319})


def test_web_smoke_summary_check_names_the_other_side_and_fails_without_it():
    summary = drive_summary()
    assert web_smoke.summary_check("sim", summary, dict(summary), SIM_TOLERANCE, PERIODS, "デスクトップ版")[:2] == ("sim", True)
    name, ok, message = web_smoke.summary_check("sim_reference", {**summary, "shifts": 4}, summary, SIM_TOLERANCE, PERIODS, "参照")
    assert (name, ok) == ("sim_reference", False) and "参照" in message and "shifts" in message
    assert web_smoke.summary_check("sim", summary, None, SIM_TOLERANCE, PERIODS, "デスクトップ版")[1] is False  # 相手が、取れていない


def test_web_smoke_summary_gap_is_the_largest_difference_in_steps_of_the_quantization():
    summary = drive_summary()
    gap = input_reference.summary_gap
    assert gap(summary, dict(summary), PERIODS) == 0
    assert gap({**summary, "x_mm": summary["x_mm"] + 1, "rpm": summary["rpm"] - 3}, summary, PERIODS) == 3
    assert gap({**summary, "heading_e5": 314159}, {**summary, "heading_e5": -314159}, PERIODS) == 1  # 折り返して数える
    assert gap({**summary, "shifts": 99}, summary, PERIODS) == 0  # 完全一致の項目は、数えない（判定は、別にする）
    for broken in ({**summary, "x_mm": 1.5}, {"tick": 900}, None):
        assert gap(broken, summary, PERIODS) is None  # 比べられない


def test_web_smoke_script_summary_within_the_tolerance_of_the_desktop_and_the_reference_passes():
    reference = dict(SCRIPT_SIM)
    near = {**reference, "x_mm": reference["x_mm"] + SIM_TOLERANCE, "vx_mm_s": reference["vx_mm_s"] - SIM_TOLERANCE, "rpm": reference["rpm"] + 1}
    assert script_failed(script_result(sim=near)) == []
    far = {**reference, "x_mm": reference["x_mm"] + SIM_TOLERANCE + 1}
    assert script_failed(script_result(sim=far)) == ["sim", "sim_reference"]
    assert script_failed(script_result(sim=near), tolerance=0) == ["sim", "sim_reference"]
    # 完全一致の項目（ギア）は、1つ違っても落ちる。
    assert script_failed(script_result(sim={**reference, "gear": reference["gear"] + 1})) == ["sim", "sim_reference"]


def test_web_smoke_script_second_run_of_the_desktop_must_give_exactly_the_same_summary():
    # 同じ環境の中では、同じ入力から、同じ結果が出る。2回目との比べは、許容差なし（全部の項目が、完全に同じ）。比べるのは、デスクトップ版の2回。
    reference = dict(SCRIPT_SIM)
    assert script_failed(script_result(), again_sim=dict(reference)) == []
    assert script_failed(script_result(), again_sim={**reference, "x_mm": reference["x_mm"] + 1}) == ["sim_repeat"]
    assert script_failed(script_result(), again_sim={**reference, "requery_count": 1}) == ["sim_repeat"]
    assert script_failed(script_result(), again_sim={key: value for key, value in reference.items() if key != "rpm"}) == ["sim_repeat"]
    for nothing in (None, [], "sim"):
        assert script_failed(script_result(), again_sim=nothing) == ["sim_repeat"]  # 2回目の要約が、取れていない
    name, ok, message = web_smoke.repeat_check(reference, {**reference, "x_mm": reference["x_mm"] + 1})
    assert (name, ok) == ("sim_repeat", False) and "['x_mm']" in message


def test_web_smoke_script_summary_checks_come_in_a_fixed_order():
    names = [name for name, _, _ in web_smoke.judge_script(
        page(untilAt=6000), SHA, script_result(), dict(SCRIPT_SIM), SCRIPT, SCRIPT_TICKS, SIM_TOLERANCE,
        dict(SCRIPT_SIM),
    )]
    at = names.index("sim")
    assert names[at:] == ["sim", "sim_reference", "sim_repeat", "trace_complete", "trace"]


def test_web_smoke_probe_summary_is_compared_field_by_field_too():
    desktop = input_reference.sim_summary(None, TICKS)
    assert probe_failed(result(sim=dict(desktop)), sim=desktop) == []
    assert probe_failed(result(sim={**desktop, "x_mm": desktop["x_mm"] + SIM_TOLERANCE}), sim=desktop) == []
    assert probe_failed(result(sim={**desktop, "x_mm": desktop["x_mm"] + SIM_TOLERANCE + 1}), sim=desktop) == ["sim"]
    assert probe_failed(result(sim={**desktop, "track": "wide_test_loop"}), sim=desktop) == ["sim"]
    assert probe_failed(result(sim=dict(desktop)), sim=None) == ["sim"]  # デスクトップ版の要約が、取れていない


def test_web_smoke_the_three_comparisons_with_the_desktop_go_through_one_function(monkeypatch):
    # probe の sim、script の sim と sim_reference。比べる関数は、1つ。
    seen = []

    def spy(name, got, want, tolerance, periods, label):
        seen.append((name, tolerance, periods, label))
        return name, True, ""

    monkeypatch.setattr(web_smoke, "summary_check", spy)
    assert probe_failed(result(sim={"anything": 1})) == []
    assert script_failed(script_result(sim={"anything": 1})) == ["end_sim_tick"]
    assert seen == [
        ("sim", SIM_TOLERANCE, PERIODS, "デスクトップ版"), ("sim", SIM_TOLERANCE, PERIODS, "デスクトップ版"), ("sim_reference", SIM_TOLERANCE, PERIODS, "参照"),
    ]


# --- 台本の筋書きの流れ（デスクトップ版を2度回す、比べ方の表に無い項目）。ブラウザは開かない ---
def fake_openings(monkeypatch, results: list, desktop_sim, again_sim=SAME) -> list:
    """web_smoke の、ページを開く所と、デスクトップ版を回す所を、偽物に替える。返すのは、開いた名の記録。again_sim は、デスクトップ版の2回目の要約。"""
    opened = []

    def open_with_probe(name, timeout_s, init_script, html_sha256, extra=()):
        opened.append((name, init_script))
        res = results[len([entry for entry in opened if entry[0] != "desktop"]) - 1]
        return (page(untilAt=6000), res, None, "") if res is not None else (None, None, None, "no_runner_result")

    def desktop_reference(name, ticks, script_path=None):
        opened.append(("desktop", name, ticks, script_path)) if script_path is not None else None
        return again_sim if name == "script_again" and again_sim is not SAME else desktop_sim

    monkeypatch.setattr(web_smoke, "open_with_probe", open_with_probe)
    monkeypatch.setattr(web_smoke, "desktop_reference", desktop_reference)
    return opened


def decided(name: str, run_one) -> tuple:
    """処理時間の線を見る筋書きを、道具と同じ回し方で、決まるまで回した組（測り直しも含む）。"""
    return web_smoke.run_scenarios([name], lambda given: run_one(), BUDGETS["web_side_by_side"])[name]


def run_script_scenario() -> tuple:
    args = argparse.Namespace(timeout=30, ticks=TICKS)
    context = {"script_value": SCRIPT_VALUE, "script": SCRIPT, "periods": PERIODS}
    return web_smoke.scenario_script(args, BUDGETS, SHA, context)


def test_web_smoke_script_scenario_opens_the_page_once_and_runs_the_desktop_twice(monkeypatch):
    # デスクトップ版は、同じ台本を、同じtick数で、別の名の結果ファイルへ、2度（1回目の結果を、読み直さない）。ブラウザ版は、1度だけ開く。
    opened = fake_openings(monkeypatch, [script_result()], dict(SCRIPT_SIM))
    checks, facts, reason = run_script_scenario()
    assert reason == "" and failed(checks) == []
    assert opened[:2] == [("desktop", name, SCRIPT_TICKS, input_reference.SMOKE_SCRIPT) for name in ("script", "script_again")]
    assert [entry[0] for entry in opened[2:]] == ["script"]
    assert facts == [f"script_end=race/18/1 script_changes={len(script_result()['inputs']['changes'])} script_gap=0"]


def test_web_smoke_script_scenario_fails_when_the_second_run_differs(monkeypatch):
    reference = dict(SCRIPT_SIM)
    fake_openings(monkeypatch, [script_result()], reference, {**reference, "odometer_mm": reference["odometer_mm"] + 1})
    checks, _, reason = run_script_scenario()
    assert reason == "" and failed(checks) == ["sim_repeat"]


def test_web_smoke_script_scenario_is_incomplete_without_both_desktop_runs_or_the_runner_result(monkeypatch):
    fake_openings(monkeypatch, [None], dict(SCRIPT_SIM))
    assert run_script_scenario() == (None, [], "no_runner_result")
    for first, second in ((None, SAME), (dict(SCRIPT_SIM), None)):
        opened = fake_openings(monkeypatch, [script_result()], first, second)
        assert run_script_scenario() == (None, [], "no_desktop_reference")
        assert {entry[0] for entry in opened} == {"desktop"}  # ページは、開かない


@pytest.mark.parametrize("where", ["browser", "desktop_again", "desktop"])
def test_web_smoke_script_scenario_is_incomplete_when_a_summary_has_a_field_without_a_rule(monkeypatch, capsys, where):
    reference = dict(SCRIPT_SIM)
    grown = {**reference, "lap": 0}
    fake_openings(
        monkeypatch, [script_result(sim=grown if where == "browser" else reference)],
        grown if where == "desktop" else reference, grown if where == "desktop_again" else reference,
    )
    assert run_script_scenario() == (None, [], "summary_field_without_rule")  # 見ずに通さない（道具は、2になる）
    assert "lap" in capsys.readouterr().out


def test_web_smoke_probe_scenario_is_incomplete_when_a_summary_has_a_field_without_a_rule(monkeypatch, capsys):
    desktop = input_reference.sim_summary(None, TICKS)
    fake_openings(monkeypatch, [result(sim={**desktop, "lap": 0})], desktop)
    args = argparse.Namespace(timeout=30, ticks=TICKS)
    assert web_smoke.scenario_probe(args, BUDGETS, SHA, {"periods": PERIODS}) == (None, [], "summary_field_without_rule")
    assert "lap" in capsys.readouterr().out
    # 表にある項目だけなら、判定まで進む（最後の1行に、デスクトップ版との差の最大を出す）。
    fake_openings(monkeypatch, [result(sim=dict(desktop))], desktop)
    checks, facts, reason = decided("probe", lambda: web_smoke.scenario_probe(args, BUDGETS, SHA, {"periods": PERIODS}))
    assert reason == "" and "sim" not in failed(checks) and facts[-1].endswith(" probe_gap=0")


def test_web_smoke_script_python_error_and_input_warning_are_reported():
    bad = page(untilAt=6000, failures=[{"t": 9, "kind": "error_overlay", "detail": "Traceback"}])
    assert script_failed(script_result(), a_page=bad) == ["error_overlay"]
    assert script_failed(script_result(), a_page=page(untilAt=6000, console=[WARN_LINE])) == ["input_warn"]


def test_web_smoke_first_difference_names_the_first_tick_that_differs():
    rows = script_rows()
    assert web_smoke.first_difference(rows, list(rows)) is None
    assert web_smoke.first_difference(changed_row(rows, 17, brake_digital=1), rows) == 17
    assert web_smoke.first_difference(rows[:50], rows) == 50  # 長さが違う


def test_web_smoke_probe_script_line_sets_the_window_value():
    line = web_smoke.probe_script({"ticks": SCRIPT_TICKS, "script": SCRIPT_VALUE, "trace_max": 400})
    head = f"window.{web_bridge.PROBE_NAME} = "
    assert line.startswith(head) and line.endswith(";")
    assert json.loads(line[len(head):-1]) == {"ticks": SCRIPT_TICKS, "script": SCRIPT_VALUE, "trace_max": 400}


# --- キーで操作設定を替えて閉じ、読み直して、走行まで進める筋書き ---
OPTIONS_TICKS = BUDGETS["web_options_ticks"]
MENU_VALUE, MENU_SCRIPT = input_reference.load_script(input_reference.MENU_SCRIPT)


def options_result(**changes) -> dict:
    """問題の無い、2度目の結果。保存した値で、走行している。"""
    base = {
        "ticks": OPTIONS_TICKS, "screen": "race", "held_ticks": input_reference.MENU_TICKS, "sim": {"tick": OPTIONS_TICKS - input_reference.MENU_TICKS},
        "platform": "emscripten", "python": "3.14.2", "pyxel": "3.0.1", "input_source": "script", "adapter_reads": 0, "direct_reads": 0,
        "start": web_smoke.OPTIONS_WANT.as_value(), "sfx_volume": 7, "storage": {"backend": "localstorage", "ok": True, "notice": "", "detail": ""},
    }
    return {**base, **changes}


def options_entries(**changes) -> dict:
    """1度目の終わりの、localStorage の中身。changes は {鍵: 保存する値}（None なら、その鍵が無い）。"""
    values = {
        "settings": profile.Settings(sfx_volume=7, drift_camera=False),
        "controls": profile.ControlSettings(analog_levels=(3, 3, 3, 3, 2, 2, 3, 3), digital_levels=(4, 4, 4, 3, 3, 3, 3, 3), pedals="trigger"), **changes,
    }
    return {f"clippingpoint/main.{key}": stored(blob_of(value)) for key, value in values.items() if value is not None}


def options_page(entries=None, started: bool = True, **changes) -> dict:
    first = {
        "promptAt": 900, "clickedAt": 1000 if started else None, "state": {"overlayText": None, "hasFatalError": False, "initialized": started},
        "localStorage": {"prefix": storage_web.PREFIX, "entries": options_entries() if entries is None else entries, "error": None},
    }
    return page(**{"untilAt": 16000, "first": first, **changes})


def options_failed(res, a_page=None) -> list:
    return failed(web_smoke.judge_options(a_page or options_page(), SHA, res, OPTIONS_TICKS))


def test_web_smoke_clean_options_scenario_passes():
    assert options_failed(options_result()) == []


@pytest.mark.parametrize("res, a_page, names", [
    # 読むが、使わない（既定で走り、既定の音量で鳴らす）。中身が残っているだけでは、合格にしない。
    (options_result(start=APP_START, sfx_volume=8), None, ["sim_ids", "sfx_volume"]),
    (options_result(start=APP_START), None, ["sim_ids"]), (options_result(sfx_volume=8), None, ["sfx_volume"]),
    (options_result(sfx_volume=7.0), None, ["sfx_volume"]), (options_result(sfx_volume=None), None, ["sfx_volume"]),
    ({key: value for key, value in options_result().items() if key != "sfx_volume"}, None, ["sfx_volume"]),
    # 1度目に、書けていない、違う値、余計な鍵（試し書き、保存の往復）、読めない。
    (options_result(), options_page({}), ["stored"]), (options_result(), options_page(options_entries(controls=None)), ["stored"]),
    (options_result(), options_page(options_entries(settings=profile.Settings(sfx_volume=6, drift_camera=False))), ["stored"]),
    (options_result(), options_page(options_entries(settings=profile.Settings(sfx_volume=7))), ["stored"]),  # DRIFT CAM が、OFF になっていない
    (options_result(), options_page({**options_entries(), **ROUND_TRIP}), ["stored"]), (options_result(), options_page({"clippingpoint/main.settings": "x"}), ["stored"]),
    (options_result(), options_page(first=None), ["first_started", "stored"]), (options_result(), options_page(started=False), ["first_started"]),
    (options_result(screen="title", held_ticks=OPTIONS_TICKS, sim=None, start=None), None, ["sim_ids", "screen"]),  # 走行まで進んでいない
    (options_result(held_ticks=13), None, ["screen"]), (options_result(storage={"backend": "memory", "ok": True}), None, ["storage_backend"]),
    (options_result(platform="linux"), None, ["platform"]), (options_result(input_source="adapter", adapter_reads=OPTIONS_TICKS), None, ["input_source", "adapter_reads"]),
])
def test_web_smoke_options_each_deviation_fails_under_its_own_name(res, a_page, names):
    assert options_failed(res, a_page) == names


def test_web_smoke_options_python_error_in_the_first_start_is_reported():
    bad = options_page(failures=[{"t": 9, "kind": "error_overlay", "detail": "Traceback\nValueError: x"}])
    assert options_failed(options_result(), bad) == ["error_overlay"]


def test_web_smoke_options_keys_change_what_the_tool_expects():
    # 手の並びを、画面の状態に流す（キーの割り当ては、入力アダプタの表から）。道具の側に数で書いた期待と、同じ値になる。
    kept = []
    flow = input_reference.make_flow(keep=lambda settings, controls: kept.append((settings, controls)) or "")
    names = {"ArrowDown": "KEY_DOWN", "ArrowRight": "KEY_RIGHT", "ArrowLeft": "KEY_LEFT", "Enter": "KEY_RETURN", "x": "KEY_X"}
    for step in web_smoke.OPTIONS_STEPS:
        buttons = frozenset(button for button, keys in input_pyxel.BUTTON_KEYS.items() if names[step["key"]] in keys)
        flow.step(InputFrame(held=buttons, pressed=buttons))
        flow.step(NEUTRAL)
    assert flow.screen == "title" and len(kept) == 1
    settings, controls = kept[0]
    assert settings.drift_camera is False is not profile.Settings().drift_camera
    assert {"settings": (2, profile.to_plain(settings)), "controls": (1, profile.to_plain(controls))} == web_smoke.OPTIONS_STORED
    want = web_smoke.OPTIONS_WANT.options
    assert (want.analog_levels, want.digital_levels, want.pedals) == (controls.analog_levels, controls.digital_levels, controls.pedals)
    assert settings.sfx_volume == web_smoke.OPTIONS_SFX_VOLUME == 7 != profile.Settings().sfx_volume
    assert web_smoke.OPTIONS_WANT.as_value() == {**APP_START, "options": {**APP_START["options"], "digital": [4, 4, 4, 3, 3, 3, 3, 3]}} != APP_START
    # 手は、前の手（押している間を含む）が終わってから、200 ms 以上後（筋書き play で、取りこぼしが無かった間）。見続ける長さは、最後の手より後まで。
    ends = [step["at"] + step["hold"] for step in web_smoke.OPTIONS_STEPS]
    assert all(step["at"] - end >= 200 for step, end in zip(web_smoke.OPTIONS_STEPS[1:], ends)) and web_smoke.OPTIONS_WATCH_MS >= ends[-1] + 300
    assert all(set(step) == {"at", "key", "hold"} for step in web_smoke.OPTIONS_STEPS)  # 1度目は、更新の数では待てない（何も渡さないので、印が無い）


def test_web_smoke_options_scenario_gives_nothing_to_the_first_start_and_no_start_to_the_second(monkeypatch):
    seen = {}

    def opened(name, timeout, script, sha, extra=()):
        seen.update(name=name, script=script, extra=dict(zip(extra[::2], extra[1::2])))
        return options_page(), options_result(), None, ""

    monkeypatch.setattr(web_smoke, "open_with_probe", opened)
    context = {"menu_script_value": MENU_VALUE}
    checks, facts, reason = web_smoke.scenario_options(argparse.Namespace(timeout=9), BUDGETS, SHA, context)
    assert failed(checks) == [] and reason == "" and facts == ["options_volume=7"] and set(context["loads"]) == {"options"}
    assert seen["name"] == "options" and seen["script"] == ""  # 1度目は、何も差し込まない（ふつうの起動）
    assert set(seen["extra"]) == {"--steps", "--watch-ms", "--local-storage", "--reload-init-script"}
    assert json.loads(seen["extra"]["--steps"]) == list(web_smoke.OPTIONS_STEPS)
    # 2度目に渡すのは、回すtick数と、決定を2度押す台本だけ。開始の指定を渡すと、その値で走るので、保存した値を使っているかが、分からない。
    head, value = seen["extra"]["--reload-init-script"].split(" = ", 1)
    assert head == f"window.{web_bridge.PROBE_NAME}" and json.loads(value.rstrip(";")) == {"ticks": OPTIONS_TICKS, "script": MENU_VALUE}
    assert OPTIONS_TICKS > MENU_SCRIPT.total_ticks > input_reference.MENU_TICKS


def test_web_smoke_options_judge_does_not_look_at_the_timing_lines():
    names = [name for name, _, _ in web_smoke.judge_options(options_page(), SHA, options_result(), OPTIONS_TICKS)]
    assert not set(names) & set(web_smoke.TIMING_CHECKS) and "options" not in web_smoke.TIMED


# --- 割り当てを R-STICK にして、右スティックで踏む筋書き ---
STICK_SPANS = web_smoke.stick_spans(BUDGETS)
STICK_TICKS = STICK_SPANS[-1][2]


def stick_rows(lag: int = 0) -> list:
    """予定どおりに見えたときの、tickごとの値（pad_rows() と同じ形。実測では、境目のtickちょうどに見える）。"""
    rows, previous = [], (0,) * len(QUANTIZED_FIELDS)
    for stage, first, end in STICK_SPANS:
        want = web_smoke.pad_expected_row(stage)
        rows += [previous] * lag + [want] * (end - first - lag)
        previous = want
    return rows


def stick_sim(rows: list) -> dict:
    """世界の要約の見本。入力の跡のとおりに、世界（Sim）を回して作る。"""
    sim = input_reference.make_sim(start=web_smoke.STICK_START)
    for row in rows:
        sim.step(InputFrame(throttle_analog=row[FIELD["throttle_analog"]] / 1000, brake_analog=row[FIELD["brake_analog"]] / 1000))
    return sim.summary()


STICK_SIM = stick_sim(stick_rows())


def stick_result(rows=None, sim=None, **changes) -> dict:
    rows = stick_rows() if rows is None else rows
    base = {
        "ticks": STICK_TICKS, "sim": {**STICK_SIM, "input_digest": input_reference.digest_of(rows), **(sim or {})}, "platform": "emscripten", "python": "3.14.2",
        "pyxel": "3.0.1", "input_source": "adapter", "adapter_reads": STICK_TICKS, "direct_reads": 0, "start": web_smoke.STICK_START.as_value(), "inputs": trace_report(rows),
    }
    return {**base, **changes}


def stick_page(entries=None) -> dict:
    return page(untilAt=9000, console=pad_log([(index + 1, first) for index, (_, first, _) in enumerate(STICK_SPANS)] if entries is None else entries))


def stick_failed(res, a_page=None) -> list:
    return failed(web_smoke.judge_stick(a_page or stick_page(), SHA, res, BUDGETS))


def test_web_smoke_clean_stick_scenario_passes_and_stops_before_the_reverse():
    assert stick_failed(stick_result()) == []
    # 下限は、実測（世界を直に回した値と同じ）の、およそ9割。下へ倒す区間は、止まる前に終わる（止まって0.5秒で、後退に入る）。
    top, slowed = web_smoke.stick_speeds(stick_result())
    assert 0.88 <= BUDGETS["web_stick_top_speed_min_mm_s"] / top <= 0.92 and 0.88 <= BUDGETS["web_stick_slowed_min_mm_s"] / slowed <= 0.92
    assert top - slowed > 2000 and STICK_SIM["reverse_count"] == 0
    # 値が、境目から4 tick遅れて見えても、下限を割らない（1回の周期に更新が2回入ると、遅れる）。
    assert stick_failed(stick_result(stick_rows(4), stick_sim(stick_rows(4)))) == []


@pytest.mark.parametrize("res, entries, names", [  # entries は、偽のコントローラーが通った跡（None なら、予定どおり）
    (stick_result(direct_reads=STICK_TICKS), None, ["direct_reads"]),  # この割り当てでは、直読みを呼ばない（gamepad は、同じtick数のはず）
    (stick_result(adapter_reads=0), None, ["adapter_reads"]), (stick_result(input_source="script"), None, ["input_source"]),
    (stick_result(start=GIVEN_START), None, ["sim_ids"]),  # 割り当てが、世界に届いていない
    (stick_result([(0,) * 8] * STICK_TICKS), None, ["pad_stage_3", "pad_stage_4"]),  # 右スティックを、読んでいない
    # 上下を取り違えた。
    (stick_result([(*row[:2], row[4], row[3], row[2], *row[5:]) for row in stick_rows()]), None, ["pad_stage_3", "pad_stage_4"]),
    (stick_result(sim={"input_digest": 1}), None, ["sim_from_trace"]),
    (stick_result(sim={"top_speed_mm_s": 9000, "vx_mm_s": 1000, "vz_mm_s": 0}), None, ["speeds_up"]),
    (stick_result(sim={"vx_mm_s": 8600, "vz_mm_s": 0}), None, ["slows_down"]),  # ブレーキが効いていない
    (stick_result(sim={"vx_mm_s": 0, "vz_mm_s": -8600}), None, ["slows_down"]),  # 向きによらない（速さで見る）
    (stick_result(sim={"reverse_count": 1}), None, ["no_reverse"]), (stick_result(sim={"reverse_count": False}), None, ["no_reverse"]),
    (stick_result(sim={"top_speed_mm_s": None}), None, ["speeds_up", "slows_down"]),
    (stick_result(), [(1, 0)], ["pad_plan"]), (stick_result(platform="linux"), None, ["platform"]),
])
def test_web_smoke_stick_each_deviation_fails_under_its_own_name(res, entries, names):
    assert stick_failed(res, stick_page(entries)) == names


def test_web_smoke_stick_result_without_a_summary_or_a_trace_fails_without_an_error():
    names = stick_failed({**stick_result(), "sim": None, "inputs": None})
    assert {"trace_complete", "sim_from_trace", "speeds_up", "slows_down", "no_reverse"} <= set(names)


def test_web_smoke_stick_plan_moves_the_right_stick_up_then_down_after_a_nudge():
    stages = [stage for stage, _ in web_smoke.STICK_STAGES]
    assert [stage.pad["axes"] for stage in stages] == [[0, 0, 0, 0], [0, 0, 0, web_smoke.AXIS_NUDGE], [0, 0, 0, -1.0], [0, 0, 0, 1.0]]  # 軸3が、右スティックの上下。下が正
    assert all(stage.pad["mapping"] == "standard" and stage.pad["buttons"] == {} for stage in stages)  # 未接続の区間は、置かない（予定が進まない）
    assert [stage.expect for stage in stages] == [{}, {}, {"throttle_analog": 1000}, {"brake_analog": 1000}]
    lead, up, down = (BUDGETS[f"web_stick_{name}_ticks"] for name in ("lead", "up", "down"))
    assert [(first, end) for _, first, end in STICK_SPANS] == [(0, lead), (lead, 2 * lead), (2 * lead, 2 * lead + up), (2 * lead + up, 2 * lead + up + down)]
    assert up > STAGE and min(lead, up, down) > SETTLE  # gamepad の区間（30 tick）では、速さが付かない
    script = web_smoke.fake_pad_script(STICK_SPANS, 400, web_smoke.STICK_START).splitlines()
    assert json.loads(script[0].split(" = ", 1)[1].rstrip(";")) == [{"until": end, "pad": stage.pad} for stage, _, end in STICK_SPANS]
    assert json.loads(script[-1].split(" = ", 1)[1].rstrip(";")) == {"ticks": STICK_TICKS, "trace_max": 400, "start": web_smoke.STICK_START.as_value()}
    options = web_smoke.STICK_START.options
    assert options.pedals == "r_stick" and dataclasses.replace(web_smoke.STICK_START, options=dataclasses.replace(options, pedals="trigger")) == web_smoke.START


# --- 偽のコントローラーを差し込んで開く筋書き ---
def pad_rows(lag: int = 1) -> list:
    """予定どおりに見えたときの、tickごとの値。予定の区間の値は、境目から lag tick遅れて見える。押した瞬間は、見えた最初のtickだけ。"""
    rows, previous = [], (0,) * len(QUANTIZED_FIELDS)
    for stage in web_smoke.PAD_STAGES:
        want = web_smoke.pad_expected_row(stage)
        rows += [previous] * lag + [want] * (STAGE - lag)
        previous = want
    press_tick = web_smoke.PAD_PRESS_STAGE * STAGE + lag
    return changed_row(rows, press_tick, pressed=rows[press_tick][FIELD["held"]])


def pad_log(entries=None) -> list:
    entries = [(index + 1, index * STAGE) for index in range(len(web_smoke.PAD_STAGES))] if entries is None else entries
    return [{"t": 1, "type": "log", "text": f"CP_FAKE_PAD stage={stage} tick={tick}"} for stage, tick in entries]


def pad_page(**changes) -> dict:
    return page(**{"untilAt": 9000, "console": pad_log(), **changes})


def pad_sim(rows: list, ticks: int = PAD_TICKS) -> dict:
    """世界の要約の見本。形は世界（Sim）に作らせる（ここで手で組まない）。入力の要約値だけを、渡した列から計算した値にする。"""
    return {**input_reference.sim_summary(None, ticks), "input_digest": input_reference.digest_of(rows)}


def pad_result(rows=None, **changes) -> dict:
    """問題の無い、偽のコントローラーの筋書きの結果。世界の要約は、渡した列から計算する。"""
    rows = pad_rows() if rows is None else rows
    base = {
        "ticks": PAD_TICKS,
        "renders": PAD_TICKS // 2,
        "sim": pad_sim(rows),
        "warmup_ticks": 0,
        "platform": "emscripten",
        "python": "3.14.2",
        "pyxel": "3.0.1",
        "input_source": "adapter",
        "adapter_reads": PAD_TICKS,
        "direct_reads": PAD_TICKS,  # 入力アダプタと同じく、1 tickに1度
        "start": GIVEN_START,
        "inputs": trace_report(rows),
    }
    return {**base, **changes}


def pad_failed(res, a_page=None, settle: int = SETTLE) -> list:
    return failed(web_smoke.judge_gamepad(a_page or pad_page(), SHA, res, STAGE, settle))


def stage_names(*numbers) -> list:
    return [f"pad_stage_{number}" for number in numbers]


ALL_STAGES = stage_names(*range(1, len(web_smoke.PAD_STAGES) + 1))


def test_web_smoke_pad_plan_is_the_nine_stages_of_the_request():
    stages = web_smoke.PAD_STAGES
    assert len(stages) == 9 and PAD_TICKS == 9 * STAGE
    assert [stage.pad is None for stage in stages] == [True, False, False, False, False, True, False, False, True]
    assert [stage.pad["mapping"] for stage in stages if stage.pad] == ["standard"] * 4 + [""] * 2
    # 接続するときは、全部0で接続する。値は次の区間で変える。
    for index in (1, 6):
        assert stages[index].pad["buttons"] == {} and stages[index].pad["axes"] == [0, 0, 0, 0]
    assert stages[2].pad["buttons"] == {"7": 0.3}
    assert stages[3].pad["buttons"] == {"7": 1.0, "6": 0.6}
    assert stages[4].pad["buttons"] == {"0": 1.0, "12": 1.0} and stages[4].pad["axes"] == [-1.0, 0, 0, 0]
    assert stages[7].pad["buttons"] == {"6": 0.6, "7": 1.0}


def test_web_smoke_pad_plan_nudges_the_stick_before_it_is_moved():
    # ブラウザ版のランタイムは、接続の後の最初の軸の変化を、Pyxelへ届けない（実測）。先に、わずかに動かしておく。
    stages = web_smoke.PAD_STAGES
    assert 0 < web_smoke.AXIS_NUDGE <= 0.01
    assert stages[2].pad["axes"][0] == web_smoke.AXIS_NUDGE and stages[3].pad["axes"][0] == web_smoke.AXIS_NUDGE
    assert "steer_analog" not in stages[2].expect and "steer_analog" not in stages[3].expect  # この値そのものは、見えない


def test_web_smoke_pad_stages_expect_the_values_of_the_request():
    rows = [web_smoke.pad_expected_row(stage) for stage in web_smoke.PAD_STAGES]
    zero = (0,) * 8
    assert rows[0] == rows[1] == zero  # 区間1、2：全部0
    assert rows[2] == (0, 0, 300, 0, 0, 0, 0, 0)  # 区間3：アクセルのアナログ値が300。アクセルのデジタル値も0
    assert rows[3] == (0, 0, 1000, 0, 600, 0, 0, 0)  # 区間4：アクセルが1000、ブレーキが600
    assert rows[4] == (1000, 0, 0, 1, 0, 0, button_bits(("up", "confirm")), 0)  # 区間5：舵が+1000（左が正）、Aボタン、十字キーの上
    assert rows[5] == rows[6] == rows[8] == zero  # 区間6、9：押したまま切断すると、全部0へ戻る（実測）。区間7：標準でない並びで接続
    assert rows[7] == (0, 0, 0, 1, 0, 1, 0, 0)  # 区間8：標準でない並びのトリガーは、デジタル値へ入る。アナログ値は0


def test_web_smoke_pad_plan_for_the_fake_gamepad_is_plain_json():
    plan = web_smoke.pad_plan(STAGE)
    assert json.loads(json.dumps(plan)) == plan
    assert [entry["until"] for entry in plan] == [STAGE * (index + 1) for index in range(9)]
    assert [entry["pad"] for entry in plan] == [stage.pad for stage in web_smoke.PAD_STAGES]


def test_web_smoke_pad_init_script_is_the_plan_line_then_the_fake_gamepad_then_the_probe_line():
    script = web_smoke.pad_init_script(STAGE, 400)
    lines = script.splitlines()
    assert lines[0] == f"window.{web_smoke.PAD_PLAN_NAME} = {json.dumps(web_smoke.pad_plan(STAGE))};"
    assert lines[-1] == f"window.{web_bridge.PROBE_NAME} = " + json.dumps({"ticks": PAD_TICKS, "trace_max": 400, "start": GIVEN_START}) + ";"
    assert web_smoke.FAKE_PAD_JS.read_text(encoding="utf-8").strip() in script
    assert "script" not in json.loads(lines[-1].split(" = ", 1)[1].rstrip(";"))  # 台本は渡さない


def test_web_smoke_fake_gamepad_uses_the_names_the_tool_and_the_app_use():
    source = web_smoke.FAKE_PAD_JS.read_text(encoding="utf-8")
    assert f"window.{web_smoke.PAD_PLAN_NAME}" in source  # 予定を置く名前
    assert f"window.{web_bridge.TICK_NAME}" in source  # アプリが置く tick の印
    assert 'const LOG_MARK = "CP_FAKE_PAD";' in source and "${LOG_MARK} stage=${index + 1} tick=${tick}" in source
    assert web_smoke.PAD_LOG.fullmatch("CP_FAKE_PAD stage=3 tick=60").groups() == ("3", "60")
    assert "navigator.getGamepads = " in source
    assert "gamepadconnected" in source and "gamepaddisconnected" in source and "setTimeout" in source


@pytest.mark.parametrize("lag", [0, 1, 2, SETTLE - 1])
def test_web_smoke_clean_gamepad_scenario_passes_with_a_lag_inside_the_settle_ticks(lag):
    assert pad_failed(pad_result(pad_rows(lag))) == []
    assert web_smoke.pad_lag(pad_rows(lag), STAGE) == lag


def test_web_smoke_gamepad_values_that_arrive_after_the_settle_ticks_fail():
    # 判定する最初のtickに、ちょうど見えた形。値は間に合うが、押した瞬間が、区間の頭の外になる。
    assert pad_failed(pad_result(pad_rows(SETTLE))) == [*stage_names(5), "pad_pressed_once"]
    # さらに1 tick遅れると、値が変わる区間（3、4、5、6、8、9）が落ちる。
    assert pad_failed(pad_result(pad_rows(SETTLE + 1))) == [*stage_names(3, 4, 5, 6, 8, 9), "pad_pressed_once"]


@pytest.mark.parametrize("number", range(1, 10))
def test_web_smoke_gamepad_wrong_value_in_a_stage_fails_under_that_stage(number):
    start = (number - 1) * STAGE
    for tick in (start + SETTLE, start + STAGE - 1):  # 判定する最初のtickと、最後のtick
        assert pad_failed(pad_result(changed_row(pad_rows(), tick, steer_digital=-1))) == stage_names(number)


@pytest.mark.parametrize("number", range(1, 10))
def test_web_smoke_gamepad_head_of_each_stage_is_not_judged(number):
    tick = (number - 1) * STAGE + SETTLE - 1  # 判定しない最後のtick
    assert pad_failed(pad_result(changed_row(pad_rows(), tick, steer_digital=-1))) == []


def all_ticks(rows: list, number: int, **values) -> list:
    """予定の区間 number（1始まり）の全tickの値を、名前で書き換えた列。"""
    for tick in range((number - 1) * STAGE, number * STAGE):
        rows = changed_row(rows, tick, **values)
    return rows


def test_web_smoke_gamepad_steer_with_the_wrong_sign_fails_stage_5():
    assert pad_failed(pad_result(all_ticks(pad_rows(), 5, steer_analog=-1000))) == stage_names(5)


def test_web_smoke_gamepad_swapped_triggers_fail_stages_3_and_4():
    rows = all_ticks(pad_rows(), 3, throttle_analog=0, brake_analog=300)
    rows = all_ticks(rows, 4, throttle_analog=600, brake_analog=1000)
    assert pad_failed(pad_result(rows)) == stage_names(3, 4)


def test_web_smoke_gamepad_pyxel_trigger_in_the_digital_value_during_a_direct_read_fails():
    # 直読みができたtickに、Pyxel経由の2値のトリガーがデジタル値へ入った形。
    rows = all_ticks(pad_rows(), 3, throttle_digital=1)
    rows = all_ticks(rows, 4, throttle_digital=1, brake_digital=1)
    assert pad_failed(pad_result(rows)) == stage_names(3, 4)


def test_web_smoke_gamepad_direct_read_that_never_works_fails_stages_3_and_4():
    # 直読みが、いつも「未接続」を返す形（空の枠の見分けの誤りなど）。Pyxel経由の2値のトリガーが、デジタル値へ入る。
    rows = all_ticks(pad_rows(), 3, throttle_analog=0, throttle_digital=1)
    rows = all_ticks(rows, 4, throttle_analog=0, brake_analog=0, throttle_digital=1, brake_digital=1)
    assert pad_failed(pad_result(rows)) == stage_names(3, 4)


def test_web_smoke_gamepad_values_left_after_the_unplug_fail_stages_6_and_9():
    rows = all_ticks(pad_rows(), 6, steer_analog=1000, throttle_digital=1)
    rows = all_ticks(rows, 9, throttle_digital=1, brake_digital=1)
    assert pad_failed(pad_result(rows)) == stage_names(6, 9)


def test_web_smoke_gamepad_pressed_must_stay_empty_in_stages_2_to_4():
    for number in (2, 3, 4):
        in_head = (number - 1) * STAGE + 1  # 区間の頭の、判定しないtickでも見る
        assert pad_failed(pad_result(changed_row(pad_rows(), in_head, pressed=button_bits(("confirm",))))) == ["pad_pressed_quiet"]
    # 区間1と、区間6より後は、見ない（区間の頭の中なら）。
    for number in (1, 6, 7, 8, 9):
        in_head = (number - 1) * STAGE + 1
        assert pad_failed(pad_result(changed_row(pad_rows(), in_head, pressed=button_bits(("confirm",))))) == []


def test_web_smoke_gamepad_confirm_must_be_pressed_on_exactly_one_tick_in_the_head_of_stage_5():
    start = 4 * STAGE
    press = button_bits(("up", "confirm"))
    twice = changed_row(pad_rows(), start + 3, pressed=press)
    assert pad_failed(pad_result(twice)) == ["pad_pressed_once"]
    never = changed_row(pad_rows(), start + 1, pressed=0)
    assert pad_failed(pad_result(never)) == ["pad_pressed_once"]
    only_up = changed_row(pad_rows(), start + 1, pressed=button_bits(("up",)))
    assert pad_failed(pad_result(only_up)) == ["pad_pressed_once"]
    late = changed_row(never, start + SETTLE, pressed=press)  # 区間の頭の外
    assert pad_failed(pad_result(late)) == [*stage_names(5), "pad_pressed_once"]


def test_web_smoke_gamepad_truncated_or_missing_trace_fails_everything_that_needs_it():
    needs_trace = ["trace_complete", "sim_from_trace", *ALL_STAGES, "pad_pressed_quiet", "pad_pressed_once"]
    assert pad_failed(pad_result(inputs=trace_report(pad_rows(), max_changes=4))) == needs_trace
    assert pad_failed(pad_result(inputs=None)) == needs_trace
    assert pad_failed(pad_result(inputs={"changes": [], "truncated": False})) == needs_trace


def test_web_smoke_gamepad_world_must_have_received_the_frames_of_the_trace():
    # 入力の跡から計算し直した入力の要約値が、世界の要約と同じこと。比べるのは、世界の要約の tick と入力の要約値の2項目。
    summary = pad_sim(pad_rows())
    assert pad_failed(pad_result(sim={**summary, "input_digest": 1})) == ["sim_from_trace"]
    assert pad_failed(pad_result(sim={**summary, "tick": PAD_TICKS - 1})) == ["sim_from_trace"]
    # 1 tick分だけ違う入力（判定しないtickの中）を世界が受けていたら、入力の要約値が合わない。
    other = pad_sim(changed_row(pad_rows(), 3, steer_digital=1))
    assert pad_failed(pad_result(sim=other)) == ["sim_from_trace"]


def test_web_smoke_gamepad_world_summary_may_grow_new_items():
    # 世界の要約に項目が足されても、この確かめは落ちない。要約の形を、道具が手で組んで辞書ごと比べない。
    grown = {**pad_sim(pad_rows()), "cars": 1, "fingerprint": "abc"}
    assert pad_failed(pad_result(sim=grown)) == []


@pytest.mark.parametrize("bad", [None, [], "sim", 0, {}, {"tick": PAD_TICKS}, {"input_digest": 1}, [PAD_TICKS, 1]])
def test_web_smoke_gamepad_world_summary_of_another_shape_fails_without_an_error(bad):
    # 世界の要約が辞書でない、2項目が欠けている。例外にせず、この確かめだけが落ちる。
    assert pad_failed(pad_result(sim=bad)) == ["sim_from_trace"]


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"platform": "linux"}, ["platform"]),
        ({"ticks": PAD_TICKS + 1}, ["ticks"]),
        ({"input_source": "script"}, ["input_source"]),
        ({"input_source": None}, ["input_source"]),
        ({"adapter_reads": 2 * PAD_TICKS}, ["adapter_reads"]),
        ({"adapter_reads": 0}, ["adapter_reads"]),
        ({"adapter_reads": None}, ["adapter_reads"]),
        ({"direct_reads": 2 * PAD_TICKS}, ["direct_reads"]),  # 直読みを、1 tickに2度呼んでいる
        ({"direct_reads": 0}, ["direct_reads"]),
        ({"direct_reads": None}, ["direct_reads"]),
    ],
)
def test_web_smoke_gamepad_each_other_deviation_fails_under_its_own_name(changes, names):
    assert pad_failed(pad_result(**changes)) == names


@pytest.mark.parametrize(
    "entries",
    [
        [],
        [(1, 0)],
        [(index + 1, index * STAGE) for index in range(8)],  # 最後の区間へ入っていない
        [(index + 1, index * STAGE + (1 if index == 4 else 0)) for index in range(9)],  # 区間5へ、境目の1 tick後に入った
        [(index + 1, 0) for index in range(9)],  # 全部の区間へ、tick 0で入った（境目のtickが違う）
    ],
)
def test_web_smoke_gamepad_fake_pad_must_enter_every_stage_at_its_boundary(entries):
    assert pad_failed(pad_result(), a_page=pad_page(console=pad_log(entries))) == ["pad_plan"]


def test_web_smoke_gamepad_input_warning_and_python_error_are_reported():
    assert pad_failed(pad_result(), a_page=pad_page(console=[*pad_log(), WARN_LINE])) == ["input_warn"]
    bad = pad_page(failures=[{"t": 9, "kind": "error_overlay", "detail": "Traceback"}])
    assert pad_failed(pad_result(), a_page=bad) == ["error_overlay"]


def test_web_smoke_pad_lag_is_none_when_a_stage_never_shows_its_values():
    assert web_smoke.pad_lag(all_ticks(pad_rows(), 5, steer_analog=-1000), STAGE) is None
    assert web_smoke.pad_lag(pad_rows(0), STAGE) == 0


def test_web_smoke_pad_stage_with_an_unknown_value_name_is_an_error():
    typo = web_smoke.PadStage("typo", None, {"throttle": 300})
    with pytest.raises(ValueError):
        web_smoke.pad_expected_row(typo)


def test_web_smoke_pad_budgets_leave_ticks_to_judge_and_room_in_the_trace():
    assert 0 <= SETTLE < STAGE
    assert BUDGETS["web_input_trace_max"] > len(trace_report(pad_rows())["changes"])
    assert web_smoke.PAD_PRESS_BUTTON in BUTTONS


# --- 走行の場面の筋書き（運転役の台本を渡して開く。処理時間と回数の線、走行の下限、3Dの絵） ---
DRIVE = web_smoke.drive_scenario()
DRIVE_VALUE, DRIVE_SCRIPT = fingerprint.script_of(DRIVE)
DRIVE_TICKS = DRIVE.ticks
DRIVE_SIM = input_reference.sim_summary(DRIVE_SCRIPT, DRIVE_TICKS, start=DRIVE.start)  # 運転役の台本を回した、世界の要約（参照）
DRIVE_PERIODS = input_reference.summary_periods(DRIVE.start)  # 折り返す長さは、走行の場面のコースのもの
DRIVE_LINES = ["gate_mismatch", "gate_clock", "perf_renders", *web_smoke.TIMING_CHECKS]
DRIVE_CYCLES = frame_rate.steady_cycles(WARMUP + 1, DRIVE_TICKS - 1)


def drive_result(**changes) -> dict:
    """問題の無い、走行の場面の筋書きの結果。台本から読み、慣らしの後の全部のtickを測っている。"""
    measured = {"updates": DRIVE_TICKS - WARMUP, "renders": (DRIVE_TICKS - WARMUP) // 2, "span_s": round((DRIVE_TICKS - WARMUP) / 60.0, 2), "updates_per_s": 60.0, "renders_per_s": 29.97, "update_ms_p95": 0.3, "render_ms_p95": 6.0}
    base = result(
        ticks=DRIVE_TICKS, renders=DRIVE_TICKS // 2, sim=dict(DRIVE_SIM),
        perf={**measured, "with_warmup": {**measured, "renders": DRIVE_TICKS // 2}, "cycles": DRIVE_CYCLES},
        input_source="script", adapter_reads=0, direct_reads=0, start=DRIVE.start.as_value(),
        scene=dict(DRIVE_SCENE), scene_stats={**result()["scene_stats"], "car": DRIVE.start.car, "track": DRIVE.start.track},
    )
    return {**base, **changes}


def drive_failed(res, desktop_sim=None, want_palette=WANT_PALETTE) -> list:
    desktop_sim = DRIVE_SIM if desktop_sim is None else desktop_sim
    return failed(web_smoke.judge_drive(page(untilAt=20000), SHA, res, desktop_sim, DRIVE_SCRIPT, DRIVE, WARMUP, BUDGETS, DRIVE_PERIODS, want_palette))


def test_web_smoke_clean_drive_passes():
    assert drive_failed(drive_result()) == []


def test_web_smoke_drive_is_the_head_of_the_fingerprint_scenario_on_the_course_of_the_app():
    # アプリが走るコースの、指紋の筋書き akane_2400 の、頭の947 tick。
    whole = fingerprint.scenario_named(web_smoke.DRIVE_SCENARIO)
    assert web_smoke.DRIVE_SCENARIO == "akane_2400" and whole.recipe is scripted.AKANE
    assert DRIVE_TICKS == web_smoke.DRIVE_TICKS == 947 == DRIVE_SCRIPT.total_ticks < whole.ticks
    assert DRIVE.start == whole.start and DRIVE.start.track == input_reference.APP_TRACK_ID
    # 短く作った台本は、長い台本の頭と、全tickで同じ。
    full = fingerprint.script_of(whole)[1]
    assert all(input_reference.frame_at(DRIVE_SCRIPT, tick) == input_reference.frame_at(full, tick) for tick in range(DRIVE_TICKS))
    assert DRIVE_TICKS - WARMUP >= web_smoke.MIN_MEASURED_TICKS + 600  # 慣らしの後に、600 tick以上を測る（計画の通過条件）


def test_web_smoke_drive_has_its_own_floors_for_the_shorter_run():
    # 切った長さ用の下限。およそ9割で、止まったままの車も、指紋の筋書きの下限（長い走り）も、取り違えない。
    assert DRIVE.floors == web_smoke.DRIVE_FLOORS and fingerprint.floor_problems(DRIVE, DRIVE_SIM) == []
    assert {("wall_hits", "==", 0), ("requery_count", "==", 0)} < set(DRIVE.floors)
    for name, _, bound in DRIVE.floors[:2]:
        assert 0.88 * DRIVE_SIM[name] <= bound <= 0.92 * DRIVE_SIM[name], name
    parked = input_reference.sim_summary(None, DRIVE_TICKS, start=DRIVE.start)
    assert [line.split("：")[1].split(" ")[0] for line in fingerprint.floor_problems(DRIVE, parked)] == ["odometer_mm", "top_speed_mm_s"]
    whole = fingerprint.scenario_named(web_smoke.DRIVE_SCENARIO)
    assert fingerprint.floor_problems(whole, DRIVE_SIM) != []


def test_web_smoke_drive_scenario_that_cannot_be_cut_is_none(monkeypatch):
    # 名の筋書きが無い、運転役の組でない、切る長さより短い、は、別の物で代わりに回さない。
    whole = fingerprint.scenario_named(web_smoke.DRIVE_SCENARIO)
    short = dataclasses.replace(whole, recipe=dataclasses.replace(whole.recipe, ticks=web_smoke.DRIVE_TICKS - 1))
    wall = dataclasses.replace(whole, recipe=scripted.WALL)
    for scenarios in ((), (short,), (wall,)):
        monkeypatch.setattr(fingerprint, "SCENARIOS", scenarios)
        assert web_smoke.drive_scenario() is None


def test_web_smoke_drive_checks_come_in_a_fixed_order():
    names = [name for name, _, _ in web_smoke.judge_drive(page(untilAt=20000), SHA, drive_result(), DRIVE_SIM, DRIVE_SCRIPT, DRIVE, WARMUP, BUDGETS, DRIVE_PERIODS, WANT_PALETTE)]
    at = names.index("platform")
    assert names[at:] == [
        "platform", "ticks", "input_source", "adapter_reads", "direct_reads", "measured_ticks", "sim_ids", "sim", "sim_reference", "floor",
        *SCENE_CHECKS, "scene_ids", *DRIVE_LINES,
    ]
    assert len(set(names)) == len(names)


def test_web_smoke_drive_without_the_script_fails_on_the_input_the_summary_and_the_floor():
    # 台本を渡さずに開いた形。入力アダプタから、何も押していない入力を読んで、車は、スタート位置から動かない。
    parked = input_reference.sim_summary(None, DRIVE_TICKS, start=DRIVE.start)
    res = drive_result(sim=parked, input_source="adapter", adapter_reads=DRIVE_TICKS, direct_reads=DRIVE_TICKS)
    assert drive_failed(res) == ["input_source", "adapter_reads", "direct_reads", "sim", "sim_reference", "floor"]


def test_web_smoke_drive_floor_is_judged_from_the_summary_of_the_browser():
    # デスクトップ版の要約と同じでも、走行が成り立っていなければ、落とす（どちらも、同じ壊れ方で回った場合）。
    slow = {**DRIVE_SIM, "odometer_mm": 1000}
    assert drive_failed(drive_result(sim=slow), desktop_sim=slow) == ["sim_reference", "floor"]
    assert drive_failed(drive_result(sim=None)) == ["sim", "sim_reference", "floor"]


def test_web_smoke_drive_summary_is_compared_field_by_field_with_the_desktop_and_the_reference():
    near = {**DRIVE_SIM, "x_mm": DRIVE_SIM["x_mm"] + SIM_TOLERANCE}
    assert drive_failed(drive_result(sim=near)) == []
    far = {**DRIVE_SIM, "x_mm": DRIVE_SIM["x_mm"] + SIM_TOLERANCE + 1}
    assert drive_failed(drive_result(sim=far)) == ["sim", "sim_reference"]
    assert drive_failed(drive_result(), desktop_sim={**DRIVE_SIM, "shifts": DRIVE_SIM["shifts"] + 1}) == ["sim"]


@pytest.mark.parametrize(
    "res, name",
    [
        (drive_result(platform="linux"), "platform"),
        (drive_result(ticks=DRIVE_TICKS - 1), "ticks"),
        (drive_result(renders=DRIVE_TICKS // 2 - 1), "perf_renders"),
        (with_cycles(drive_result(), [[*row[:4], True] if index == 201 else row for index, row in enumerate(DRIVE_CYCLES)]), "gate_mismatch"),
        (drive_result(perf={**drive_result()["perf"], "cycles": [[None, *row[1:]] for row in DRIVE_CYCLES]}), "gate_clock"),
        (drive_result(perf={**drive_result()["perf"], "updates": DRIVE_TICKS}), "measured_ticks"),
        (drive_result(perf={**drive_result()["perf"], "renders": 0}), "perf_renders"),
        (drive_result(perf={**drive_result()["perf"], "updates_per_s": 58.9}), "updates_per_s"),
        (drive_result(perf={**drive_result()["perf"], "renders_per_s": 28.9}), "renders_per_s"),
        (drive_result(perf={**drive_result()["perf"], "update_ms_p95": 4.1}), "update_ms_p95"),
        (drive_result(perf={**drive_result()["perf"], "render_ms_p95": 12.1}), "render_ms_p95"),
        (drive_result(scene={**DRIVE_SCENE, "track": 0}), "scene3d"),
        (drive_result(scene={**DRIVE_SCENE, "view": "bumper"}), "view"),
        (drive_result(scene={**DRIVE_SCENE, "sky": 960}), "backdrop"),
        (drive_result(scene={**DRIVE_SCENE, "probes": {**SCENE["probes"], "mark_nose": {"pixels": 132, "x10": 600}}}), "mirror"),  # 車の向きの符号が、逆
        (drive_result(scene={**DRIVE_SCENE, "ink_outside": 1}), "scene_same"),
    ],
)
def test_web_smoke_drive_each_deviation_fails_under_its_own_name(res, name):
    assert drive_failed(res) == [name]


def test_web_smoke_drive_palette_that_the_tool_could_not_read_does_not_pass():
    assert drive_failed(drive_result(), want_palette=None) == ["palette"]


def fake_drive_openings(monkeypatch, res, desktop) -> list:
    """web_smoke の、ページを開く所と、デスクトップ版を回す所を、偽物に替える。返すのは、開いた (名, 差し込むスクリプト) の記録。

    res は、結果の辞書（何度開いても同じ）か、開いた順の結果の並び（測り直しの確かめ）。
    """
    opened, pages = [], []

    def open_with_probe(name, timeout_s, init_script, html_sha256, extra=()):
        assert extra == ("--window", "640x480")  # 線を見る筋書きは、測り直しも、小さい窓で開く（理由は、道具の TIMED_WINDOW の注）
        opened.append((name, init_script))
        pages.append(name)
        seen = res[len(pages) - 1] if isinstance(res, list) else res
        return (page(untilAt=20000), seen, None, "") if seen is not None else (None, None, None, "no_runner_result")

    def desktop_result(name, ticks, script_path=None, start=None, in_replay=False):
        assert in_replay is (name == "replay")  # リプレイで終わるはずの回だけ、世界の要約の無い結果を、参照に使う
        opened.append(("desktop", name, ticks, script_path, start))
        return desktop

    monkeypatch.setattr(web_smoke, "open_with_probe", open_with_probe)
    monkeypatch.setattr(web_smoke, "desktop_result", desktop_result)
    return opened


def run_drive_scenario() -> tuple:
    args = argparse.Namespace(timeout=30, ticks=TICKS)
    context = {"drive_scenario": DRIVE, "drive_script_value": DRIVE_VALUE, "drive_script": DRIVE_SCRIPT, "drive_periods": DRIVE_PERIODS}
    return decided("drive", lambda: web_smoke.scenario_drive(args, BUDGETS, SHA, context))


def test_web_smoke_drive_scenario_passes_the_script_and_the_warmup_and_takes_no_trace(monkeypatch, tmp_path):
    desktop = {"ticks": DRIVE_TICKS, "sim": dict(DRIVE_SIM), "scene": dict(SCENE)}
    opened = fake_drive_openings(monkeypatch, drive_result(), desktop)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == []
    # デスクトップ版の参照は、同じ台本を、同じtick数で回したアプリ。台本は、作った物を、置き場のファイルで渡す。
    assert opened[0] == ("desktop", "drive", DRIVE_TICKS, tmp_path / "drive_script.json", DRIVE.start)
    assert input_reference.load_script(tmp_path / "drive_script.json")[0] == DRIVE_VALUE
    name, init_script = opened[1]
    assert name == "drive" and len(opened) == 2
    value = json.loads(init_script[len(f"window.{web_bridge.PROBE_NAME} = "):-1])
    want = {"ticks": DRIVE_TICKS, "warmup_ticks": BUDGETS["web_probe_warmup_ticks"], "script": DRIVE_VALUE, "start": DRIVE.start.as_value()}
    assert value == want and want["start"] != GIVEN_START  # 入力の跡は、取らない。開始の指定は、道具の既定でなく、筋書きの値
    # 最後の1行に出す値。絵の要約値が、デスクトップ版の参照と同じ。
    # 測った回数と、抜けの数も出す（1回で通った）。
    assert facts[0] == "drive_attempts=1 drive_gate_mismatch=0 drive_env_skips=0 drive_app_skips=0 drive_rates=60.0:29.97"
    assert len(facts) == 2
    words = dict(word.split("=", 1) for word in " ".join(facts).split())
    assert words["drive_ticks"] == str(DRIVE_TICKS) and words["drive_gap"] == "0" and words["drive_picture"] == "same"
    assert words["drive_update_ms_p95"] == "0.3" and words["drive_render_ms_p95"] == "6.0"
    assert all(word.startswith("drive_") for word in words)


def test_web_smoke_drive_scenario_says_when_the_picture_differs_from_the_desktop_without_failing(monkeypatch):
    # 絵の要約値の違いは、最後の1行に出すだけ。合否には、使わない。
    desktop = {"ticks": DRIVE_TICKS, "sim": dict(DRIVE_SIM), "scene": {**SCENE, "digest": SCENE["digest"] + 1}}
    fake_drive_openings(monkeypatch, drive_result(), desktop)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == [] and "drive_picture=differs" in facts[-1]
    assert web_smoke.picture_word(drive_result(), {"sim": {}}) == "unknown"
    assert web_smoke.picture_word({"scene": {"digest": True}}, desktop) == "unknown"


def test_web_smoke_drive_scenario_is_incomplete_without_the_desktop_reference_or_the_runner_result(monkeypatch):
    fake_drive_openings(monkeypatch, drive_result(), None)
    assert run_drive_scenario() == (None, [], "no_desktop_reference")
    fake_drive_openings(monkeypatch, None, {"ticks": DRIVE_TICKS, "sim": dict(DRIVE_SIM), "scene": dict(SCENE)})
    assert run_drive_scenario() == (None, [], "no_runner_result")


def test_web_smoke_drive_scenario_is_incomplete_when_the_summary_has_a_field_without_a_compare_rule(monkeypatch, capsys):
    strange = {**DRIVE_SIM, "tyre_temp_c": 80}
    fake_drive_openings(monkeypatch, drive_result(sim=strange), {"ticks": DRIVE_TICKS, "sim": dict(DRIVE_SIM), "scene": dict(SCENE)})
    assert run_drive_scenario() == (None, [], "summary_field_without_rule")
    assert "tyre_temp_c" in capsys.readouterr().out


# --- 毎秒の回数の測り直し（環境の抜けだけが原因のとき。中身の判定は tests/test_frame_rate.py） ---
DRIVE_DESKTOP = {"ticks": DRIVE_TICKS, "sim": dict(DRIVE_SIM), "scene": dict(SCENE)}
SLOW_DRIVE = slow_result(drive_result())  # 環境の抜けで、毎秒の回数だけが外れた回


def pages_of(opened: list) -> list:
    return [entry[0] for entry in opened if entry[0] != "desktop"]


def test_web_smoke_rates_that_only_the_environment_missed_are_measured_again_until_one_passes(monkeypatch, capsys):
    opened = fake_drive_openings(monkeypatch, [SLOW_DRIVE, drive_result()], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    # 2回目が、全部の確かめを通った。デスクトップ版は、1度だけ回す。2回目は、別の名の結果ファイルに書く（1回目の結果を、読み直さない）。
    assert reason == "" and failed(checks) == [] and pages_of(opened) == ["drive", "drive_2"]
    assert opened[0][0] == "desktop" and len(opened) == 3 and opened[1][1] == opened[2][1]
    assert facts[0].startswith("drive_attempts=2 drive_gate_mismatch=0/0 drive_env_skips=29/0 drive_app_skips=0/0 drive_rates=60.0:28.7/60.0:29.97 drive_times=")
    out = capsys.readouterr().out
    assert "1 回目：実描画が毎秒 28.7 回" in out and "後で測り直す（2 回目" in out  # 外れた回の値も、読める


def test_web_smoke_rates_missed_every_time_are_incomplete_not_a_failure_and_not_a_pass(monkeypatch, capsys):
    limit = BUDGETS["web_rate_attempts_max"]
    assert limit == 3
    opened = fake_drive_openings(monkeypatch, [SLOW_DRIVE] * limit, DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert checks is None and reason == web_smoke.SLOW_ENVIRONMENT == "slow_environment"
    assert pages_of(opened) == ["drive", "drive_2", "drive_3"]
    assert "drive_attempts=3 " in facts[0] and "drive_env_skips=29/29/29 " in facts[0] and "drive_rates=60.0:28.7/60.0:28.7/60.0:28.7 " in facts[0]
    assert "回ごとに外れた線：renders_per_s / renders_per_s / renders_per_s）" in capsys.readouterr().out


def timed_drive(**perf) -> dict:
    """処理時間だけを替えた、走行の場面の結果（毎秒の回数と、抜けは、合格の形のまま）。"""
    return drive_result(perf={**drive_result()["perf"], **perf})


@pytest.mark.parametrize("name, slow, fast, words", [("render_ms_p95", 12.1, 12, "実描画1回が 12.1 ms"), ("update_ms_p95", 4.1, 4, "更新1回が 4.1 ms")])
def test_web_smoke_a_time_line_missed_by_a_slow_machine_is_measured_again_until_one_passes(monkeypatch, capsys, name, slow, fast, words):
    # 環境の揺れは、遅くなる向きにしか効かないので、1回でも線の内（線ちょうども）なら、合格。すぐには続けず、ほかの筋書きの後に測るのは、毎秒の回数と同じ道。
    opened = fake_drive_openings(monkeypatch, [timed_drive(**{name: slow}), timed_drive(**{name: slow}), timed_drive(**{name: fast})], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == [] and pages_of(opened) == ["drive", "drive_2", "drive_3"] and facts[0].startswith("drive_attempts=3 ")
    times = facts[0].split(" drive_times=")[1].split("/")
    assert [float(pair.split(":")[name == "render_ms_p95"]) for pair in times] == [slow, slow, fast]  # 外れた回の値も、最後の1行に残る
    out = capsys.readouterr().out
    assert words in out and "後で測り直す（3 回目" in out


def test_web_smoke_a_time_line_missed_every_time_is_a_failure_and_not_the_fault_of_the_environment(monkeypatch, capsys):
    # 本当に重くなった形。何回測っても外れる。毎秒の回数と違い、2（回り切れない）にしない。
    slow = timed_drive(render_ms_p95=12.1)
    opened = fake_drive_openings(monkeypatch, [slow] * 3, DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == ["render_ms_p95"] and pages_of(opened) == ["drive", "drive_2", "drive_3"]
    assert "3 回とも、処理時間の線（render_ms_p95）に届かない" in capsys.readouterr().out
    # 毎秒の回数か、もう1本の処理時間が、一緒に外れた回があっても、同じ。
    both = slow_result(drive_result(), render_ms_p95=12.1)
    fake_drive_openings(monkeypatch, [slow, timed_drive(update_ms_p95=4.1, render_ms_p95=12.1), both], DRIVE_DESKTOP)
    checks, _, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == ["renders_per_s", "render_ms_p95"]
    assert "回ごとに外れた線：render_ms_p95 / update_ms_p95,render_ms_p95 / renders_per_s,render_ms_p95）" in capsys.readouterr().out


def test_web_smoke_different_lines_missed_each_time_are_incomplete_whatever_the_order(monkeypatch, capsys):
    # どの処理時間の線にも、線の内だった回がある。重いとは言えず、合格でもない。最後の回に何が外れたかで、終わり方を変えない。
    slow, update = timed_drive(render_ms_p95=12.1), timed_drive(update_ms_p95=4.1)
    for tries in ([SLOW_DRIVE, SLOW_DRIVE, slow], [slow, slow, SLOW_DRIVE], [slow, SLOW_DRIVE, slow], [slow, update, slow], [update, slow, update]):
        fake_drive_openings(monkeypatch, tries, DRIVE_DESKTOP)
        checks, facts, reason = run_drive_scenario()
        assert (checks, reason) == (None, "slow_environment") and facts[0].startswith("drive_attempts=3 ") and " drive_times=" in facts[0]
        assert "全部の線に届いた回が無い" in capsys.readouterr().out


@pytest.mark.parametrize(
    "res, names",
    [
        # 毎秒の回数と処理時間のほかの確かめも外れた（走行の要約、3Dの絵）。処理時間が、測れていない。
        (drive_result(perf={**drive_result()["perf"], "render_ms_p95": 12.1}, scene={**DRIVE_SCENE, "track": 0}), ["scene3d", "render_ms_p95"]),
        (drive_result(perf={**drive_result()["perf"], "render_ms_p95": None}), ["render_ms_p95"]),
        (slow_result(drive_result(sim={**DRIVE_SIM, "shifts": DRIVE_SIM["shifts"] + 1})), ["sim", "sim_reference", "renders_per_s"]),
        (slow_result(drive_result(scene={**DRIVE_SCENE, "track": 0})), ["scene3d", "renders_per_s"]),
        # 判断の食い違い。抜けがあっても、アプリのせい。
        (with_cycles(drive_result(), [[*row[:4], False] if index % 6 == 0 else row for index, row in enumerate(DRIVE_CYCLES)], renders_per_s=20.0), ["gate_mismatch", "renders_per_s"]),
        # アプリの抜けが、上限を超えた（抜けの直前の周期が、1 tickの長さ以上）。
        (with_cycles(drive_result(), with_skips(ENV_SKIPS, DRIVE_CYCLES, length_ms=20.0), renders_per_s=28.7), ["renders_per_s"]),
        # 抜けが無いのに、毎秒の回数が線に届かない。
        (drive_result(perf={**drive_result()["perf"], "renders_per_s": 28.7}), ["renders_per_s"]),
        # 毎秒の回数が、測れていない。
        (slow_result(drive_result(), updates_per_s=None), ["updates_per_s", "renders_per_s"]),
    ],
)
def test_web_smoke_other_ways_to_miss_the_rate_fail_at_once_without_measuring_again(monkeypatch, capsys, res, names):
    opened = fake_drive_openings(monkeypatch, [res, drive_result()], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == names and pages_of(opened) == ["drive"] and facts[0].startswith("drive_attempts=1 ")
    said_why = "測り直してよい条件に当たらない" in capsys.readouterr().out
    assert said_why is (set(names) <= set(web_smoke.TIMING_CHECKS))


def test_web_smoke_a_second_attempt_that_fails_for_another_reason_is_a_failure(monkeypatch, capsys):
    broken = drive_result(scene={**DRIVE_SCENE, "track": 0})
    fake_drive_openings(monkeypatch, [SLOW_DRIVE, broken, drive_result()], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert reason == "" and failed(checks) == ["scene3d"] and "drive_attempts=2 " in facts[0]
    # 2回目の結果が取れなければ、回り切れない。1回目の値は、出す。
    fake_drive_openings(monkeypatch, [SLOW_DRIVE, None], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert (checks, reason) == (None, "no_runner_result") and len(facts) == 1 and facts[0].startswith("drive_attempts=1 ")
    # 1回目が、処理時間で外れた回でも、その値が、最後の1行に残る（ほかの値の並びは、もう無い）。
    fake_drive_openings(monkeypatch, [timed_drive(render_ms_p95=12.1), None], DRIVE_DESKTOP)
    checks, facts, reason = run_drive_scenario()
    assert (checks, reason) == (None, "no_runner_result") and len(facts) == 1 and facts[0].endswith(":12.1") and " drive_times=" in facts[0]
    capsys.readouterr()


def test_web_smoke_probe_is_measured_again_under_its_own_name(monkeypatch, capsys):
    desktop = input_reference.sim_summary(None, TICKS)
    good = result(sim=dict(desktop))
    opened = []

    def open_with_probe(name, timeout_s, init_script, html_sha256, extra=()):
        opened.append((name, extra))
        return probe_page(), [slow_result(good), good][len(opened) - 1], None, ""

    monkeypatch.setattr(web_smoke, "open_with_probe", open_with_probe)
    monkeypatch.setattr(web_smoke, "desktop_reference", lambda name, ticks, script_path=None: desktop)
    args = argparse.Namespace(timeout=30, ticks=TICKS)
    checks, facts, reason = decided("probe", lambda: web_smoke.scenario_probe(args, BUDGETS, SHA, {"periods": PERIODS}))
    # 偽のページの HTML の要約値と、パレットは、合っている形。2回目も、localStorage を読ませ、小さい窓で開く。
    extra = ("--local-storage", storage_web.PREFIX, "--window", "640x480")
    assert reason == "" and failed(checks) == [] and opened == [("probe", extra), ("probe_2", extra)]
    assert facts[0] == "probe_attempts=2 gate_mismatch=0/0 env_skips=29/0 app_skips=0/0 rates=60.0:28.7/60.0:30.05 times=0.1:0.2/0.1:0.2"
    capsys.readouterr()


# --- リプレイの場面の筋書き（走って、終えて、観返す。リプレイの間の処理時間、開いているリプレイの要約、3Dの絵） ---
REPLAY_START, REPLAY_VALUE, REPLAY_SCRIPT = web_smoke.replay_script()
REPLAY_ALL_TICKS = REPLAY_SCRIPT.total_ticks
REPLAY_CYCLES = frame_rate.steady_cycles(WARMUP + 1, REPLAY_ALL_TICKS - 1)
# 開いているリプレイの要約の見本。項目は実物と同じで、道具の側に書いていない値（位置、距離、要約値）は、作り物。
# 台本を画面の状態に流して作らない。このファイルを読み込む時に回すと、画面の進み方の誤りで、煙テストの全部のテストが読めなくなる（回すのは、下の replay_flow() を呼ぶテストの中）。
REPLAY_SHOWN = {
    "car": REPLAY_START.car, "track": REPLAY_START.track, **web_smoke.REPLAY_END,
    "x_mm": 120_345, "z_mm": -67_890, "rolled_mm": BUDGETS["web_replay_rolled_min_mm"] + 20_000, "content_crc": 3_141_592_653,
}
REPLAY_DESKTOP = {"ticks": REPLAY_ALL_TICKS, "sim": None, "replay": REPLAY_SHOWN, "scene": dict(DRIVE_SCENE)}


def replay_flow() -> tuple:
    """リプレイの場面の台本を、画面の状態に流す。返すのは (画面の状態, 再生の音の値があった更新の数)。"""
    flow, heard = input_reference.make_flow(REPLAY_START), 0
    for tick in range(REPLAY_ALL_TICKS):
        flow.step(REPLAY_SCRIPT.frame_at(tick))
        heard += flow.replay_heard() is not None
    return flow, heard


def screen_perf(updates: int, renders: int, update_ms: float, render_ms: float) -> dict:
    """結果の perf の by_screen の、画面1つの値。"""
    times = {f"{name}_ms_{part}": value for name, value in (("update", update_ms), ("render", render_ms)) for part in ("p95", "mean", "max")}
    return {"updates": updates, "renders": renders, **times}


def replay_result(shown=None, watched=None, **changes) -> dict:
    """問題の無い、リプレイの場面の筋書きの結果。shown は、開いているリプレイの要約の、違えた値。watched は、リプレイの画面の間の処理時間の、違えた値。"""
    count = REPLAY_ALL_TICKS - WARMUP
    # 全部の画面を混ぜた95%点は、どちらも線の外にしておく（線で見るのは、リプレイの間だけ）。
    measured = {"updates": count, "renders": sum(row[4] for row in REPLAY_CYCLES), "updates_per_s": 60.0, "renders_per_s": 29.97, "update_ms_p95": 9.0, "render_ms_p95": 30.0}
    screens_seen = {
        "race": screen_perf(840, 420, 9.0, 30.0), "pause": screen_perf(34, 17, 0.1, 0.5), "result": screen_perf(20, 10, 0.1, 0.5),
        "replay": {**screen_perf(610, 305, 0.4, 6.5), **(watched or {})},
    }
    base = drive_result(
        ticks=REPLAY_ALL_TICKS, renders=measured["renders"] + 30, screen="replay", held_ticks=REPLAY_ALL_TICKS - web_smoke.REPLAY_DRIVE_TICKS, sim=None, start=None, recoveries=None,
        replay={**REPLAY_SHOWN, **(shown or {})}, replay_ticks=609,
        perf={**measured, "with_warmup": {**measured, "renders": measured["renders"] + 30}, "cycles": REPLAY_CYCLES, "by_screen": screens_seen},
    )
    return {**base, **changes}


def replay_failed(res, desktop_replay=REPLAY_SHOWN, want_palette=WANT_PALETTE) -> list:
    return failed(web_smoke.judge_replay(page(untilAt=30000), SHA, res, desktop_replay, REPLAY_START, REPLAY_ALL_TICKS, WARMUP, BUDGETS, want_palette))


def test_web_smoke_clean_replay_passes_with_the_checks_in_a_fixed_order():
    assert replay_failed(replay_result()) == []
    checks = web_smoke.judge_replay(page(untilAt=30000), SHA, replay_result(), REPLAY_SHOWN, REPLAY_START, REPLAY_ALL_TICKS, WARMUP, BUDGETS, WANT_PALETTE)
    names = [name for name, _, _ in checks]
    assert names[names.index("platform"):] == [
        "platform", "ticks", "input_source", "adapter_reads", "direct_reads", "measured_ticks", "screen", "no_world", "replay", "replay_end", "replay_ticks", "rolled",
        *SCENE_CHECKS, "scene_ids", "by_screen", *DRIVE_LINES,
    ]
    assert len(set(names)) == len(names)


def test_web_smoke_replay_script_runs_the_head_of_the_drive_and_ends_while_it_is_played():
    # 走る分は、走行の場面と同じ組の、頭の900 tick。その後の手を、画面の状態に流した値が、道具の側に書いた数と同じ。
    head = web_smoke.REPLAY_DRIVE_TICKS
    assert REPLAY_START == DRIVE.start and REPLAY_VALUE["segments"][-len(web_smoke.REPLAY_SEGMENTS):] == list(web_smoke.REPLAY_SEGMENTS)
    assert all(input_reference.frame_at(REPLAY_SCRIPT, tick) == input_reference.frame_at(DRIVE_SCRIPT, tick) for tick in range(head))
    flow, heard = replay_flow()
    assert (flow.screen, flow.held_ticks, heard) == ("replay", REPLAY_ALL_TICKS - head, web_smoke.REPLAY_TICKS)
    seen = flow.replay_screen.summary()
    assert {name: type(value) for name, value in seen.items()} == {name: type(value) for name, value in REPLAY_SHOWN.items()}  # 見本の項目と型が、実物と同じ
    assert (seen["car"], seen["track"]) == (REPLAY_START.car, REPLAY_START.track)
    assert {name: seen[name] for name in web_smoke.REPLAY_END} == web_smoke.REPLAY_END and set(seen) - set(web_smoke.REPLAY_END) == {
        "car", "track", *web_smoke.REPLAY_NEAR, *web_smoke.REPLAY_NOT_COMPARED,
    }
    # 等速の再生を、600 tick以上測る。端に着かない（着くと止まり、止まった絵の軽い更新が、測りに混ざる）。
    assert web_smoke.REPLAY_TICKS >= 600 and seen["pos"] == 4 * web_smoke.REPLAY_TICKS < seen["end"]
    assert 0.88 * seen["rolled_mm"] <= BUDGETS["web_replay_rolled_min_mm"] <= 0.92 * seen["rolled_mm"]


def test_web_smoke_replay_script_without_the_scenario_to_cut_is_an_error(monkeypatch):
    monkeypatch.setattr(fingerprint, "SCENARIOS", ())
    with pytest.raises(ValueError, match="no scenario"):
        web_smoke.replay_script()


@pytest.mark.parametrize(
    "res, names",
    [
        (replay_result(platform="linux"), ["platform"]),
        (replay_result(ticks=REPLAY_ALL_TICKS - 1), ["ticks"]),
        (replay_result(screen="result"), ["screen"]),
        (replay_result(sim=dict(DRIVE_SIM)), ["no_world"]), (replay_result(recoveries=0), ["no_world"]), (replay_result(start=REPLAY_START.as_value()), ["no_world"]),
        ({key: value for key, value in replay_result().items() if key != "sim"}, ["no_world"]),  # 古い形の結果
        (replay_result({"count": 300}), ["replay", "replay_end"]), (replay_result({"end": 3588}), ["replay", "replay_end"]),
        (replay_result({"pos": 2432}), ["replay", "replay_end"]), (replay_result({"speed": 8}), ["replay", "replay_end"]),
        (replay_result({"paused": True}), ["replay", "replay_end"]), (replay_result({"paused": 0}), ["replay", "replay_end"]),
        (replay_result({"camera": "bumper"}), ["replay", "replay_end"]), (replay_result({"hud": False}), ["replay", "replay_end"]),
        (replay_result({"car": "kazane"}), ["replay", "replay_end", "scene_ids"]), (replay_result({"track": "test_loop"}), ["replay", "replay_end", "scene_ids"]),
        (replay_result({"content_crc": 1}), []),  # 回分のバイト列の要約値は、版で一致しない前提
        (replay_result({"x_mm": REPLAY_SHOWN["x_mm"] + SIM_TOLERANCE, "z_mm": REPLAY_SHOWN["z_mm"] - SIM_TOLERANCE}), []),
        (replay_result({"x_mm": REPLAY_SHOWN["x_mm"] + SIM_TOLERANCE + 1}), ["replay"]),
        (replay_result({"z_mm": float(REPLAY_SHOWN["z_mm"])}), ["replay"]), (replay_result({"rolled_mm": 0}), ["replay", "rolled"]),  # 止まった車を観返している
        (replay_result(replay=None), ["replay", "replay_end", "rolled", "scene_ids"]),
        (replay_result(replay={key: value for key, value in REPLAY_SHOWN.items() if key != "content_crc"}), ["replay"]),
        (replay_result(replay_ticks=608), ["replay_ticks"]), (replay_result(replay_ticks=None), ["replay_ticks"]), (replay_result(replay_ticks=609.0), ["replay_ticks"]),
        (replay_result(scene_stats={**drive_result()["scene_stats"], "car": "kazane"}), ["scene_ids"]),
        (replay_result(scene={**DRIVE_SCENE, "paints": {"red": 1461, "yellow": 0, "silver": 0, "blue": 0}}), ["car_paint"]),  # 前の世界の車を見せている
        (replay_result(scene={**DRIVE_SCENE, "view": "bumper"}), ["view"]), (replay_result(scene=None), SCENE_CHECKS),  # 世界が無いので、3Dを描かない
        # 処理時間は、リプレイの間だけを見る（ほかの画面と、全体の95%点は、いつも線の外の見本）。
        (replay_result(watched={"update_ms_p95": 4.1}), ["update_ms_p95"]), (replay_result(watched={"render_ms_p95": 12.1}), ["render_ms_p95"]),
        (replay_result(watched={"update_ms_p95": 4, "render_ms_p95": 12, "update_ms_max": 40.0}), []),
        (replay_result(watched={"updates": 609}), ["by_screen"]),
        (replay_result(perf={key: value for key, value in replay_result()["perf"].items() if key != "by_screen"}), ["by_screen", "update_ms_p95", "render_ms_p95"]),
        # 画面ごとの分けが、いつも走行へ入る形。
        (replay_result(perf={**replay_result()["perf"], "by_screen": {"race": screen_perf(1505, 752, 0.4, 6.5)}}), ["by_screen", "update_ms_p95", "render_ms_p95"]),
    ],
)
def test_web_smoke_replay_each_deviation_fails_under_its_own_name(res, names):
    assert replay_failed(res) == names


def test_web_smoke_replay_the_numbers_of_the_tool_are_looked_at_even_when_the_desktop_agrees():
    # デスクトップ版も、同じコードで、同じに誤る。再生が半分の速さで進む、など。
    half = {**REPLAY_SHOWN, "pos": 1218}
    assert replay_failed(replay_result({"pos": 1218}), desktop_replay=half) == ["replay_end"]
    assert replay_failed(replay_result(), desktop_replay=None) == ["replay"]  # 比べる相手が無い
    assert replay_failed(replay_result(), want_palette=None) == ["palette"]


def run_replay_scenario() -> tuple:
    args = argparse.Namespace(timeout=30, ticks=TICKS)
    context = {"replay_script": (REPLAY_START, REPLAY_VALUE, REPLAY_SCRIPT)}
    return decided("replay", lambda: web_smoke.scenario_replay(args, BUDGETS, SHA, context))


def test_web_smoke_replay_scenario_passes_the_script_and_the_warmup_and_shows_the_times_of_each_screen(monkeypatch, tmp_path):
    opened = fake_drive_openings(monkeypatch, replay_result(), REPLAY_DESKTOP)
    checks, facts, reason = run_replay_scenario()
    assert reason == "" and failed(checks) == []
    assert opened[0] == ("desktop", "replay", REPLAY_ALL_TICKS, tmp_path / "replay_script.json", REPLAY_START) and len(opened) == 2
    assert input_reference.load_script(tmp_path / "replay_script.json")[0] == REPLAY_VALUE
    name, init_script = opened[1]
    value = json.loads(init_script[len(f"window.{web_bridge.PROBE_NAME} = "):-1])
    assert name == "replay" and value == {
        "ticks": REPLAY_ALL_TICKS, "warmup_ticks": BUDGETS["web_probe_warmup_ticks"], "script": REPLAY_VALUE, "start": REPLAY_START.as_value(),
    }
    assert facts[0] == "replay_attempts=1 replay_gate_mismatch=0 replay_env_skips=0 replay_app_skips=0 replay_rates=60.0:29.97" and len(facts) == 2
    words = dict(word.split("=", 1) for word in " ".join(facts).split())
    assert (words["replay_end"], words["replay_rolled"], words["replay_picture"]) == ("301/2436/609", str(REPLAY_SHOWN["rolled_mm"]), "same")
    assert (words["replay_race_render_ms"], words["replay_replay_update_ms"], words["replay_replay_render_ms"]) == ("30.0/30.0/30.0", "0.4/0.4/0.4", "6.5/6.5/6.5")
    assert words["replay_whole_render_ms"] == "None/30.0/None" and all(word.startswith("replay_") for word in words)


def test_web_smoke_replay_scenario_is_incomplete_without_the_desktop_reference_or_the_runner_result(monkeypatch):
    fake_drive_openings(monkeypatch, replay_result(), None)
    assert run_replay_scenario() == (None, [], "no_desktop_reference")
    fake_drive_openings(monkeypatch, None, REPLAY_DESKTOP)
    assert run_replay_scenario() == (None, [], "no_runner_result")


@pytest.mark.parametrize("name, slow", [("render_ms_p95", 12.1), ("update_ms_p95", 4.1)])
def test_web_smoke_replay_a_time_line_missed_by_a_slow_machine_is_measured_again(monkeypatch, capsys, name, slow):
    # リプレイの間の線だけが外れたら、測り直しに入る（確かめの名が、決まった名のまま。新しい名だと、環境の遅れだけで、1回目で落ちる）。値の並びも、リプレイの間のもの。
    slow_one = replay_result(watched={name: slow})
    opened = fake_drive_openings(monkeypatch, [slow_one, replay_result()], REPLAY_DESKTOP)
    checks, facts, reason = run_replay_scenario()
    assert reason == "" and failed(checks) == [] and pages_of(opened) == ["replay", "replay_2"] and facts[0].startswith("replay_attempts=2 ")
    pair = {"update_ms_p95": 0.4, "render_ms_p95": 6.5}
    assert facts[0].endswith(f" replay_times={':'.join(str({**pair, name: slow}[key]) for key in pair)}/0.4:6.5")
    # 何回測っても外れるなら、1（重くなっている）。測れていなければ、測り直さずに、その場で1。
    fake_drive_openings(monkeypatch, [slow_one] * 3, REPLAY_DESKTOP)
    checks, _, reason = run_replay_scenario()
    assert reason == "" and failed(checks) == [name]
    opened = fake_drive_openings(monkeypatch, [replay_result(watched={name: None}), replay_result()], REPLAY_DESKTOP)
    checks, _, reason = run_replay_scenario()
    assert reason == "" and failed(checks) == [name] and pages_of(opened) == ["replay"]
    capsys.readouterr()


@pytest.mark.parametrize(
    "data, in_replay, ok",
    [
        ({"sim": {"tick": 60}}, False, True), ({"sim": None, "replay": {"count": 1}}, False, False),
        ({"sim": None, "replay": {"count": 1}}, True, True), ({"sim": None, "replay": None}, True, False), ({"replay": {"count": 1}}, True, False),
        ({"sim": {"tick": 60}, "replay": {"count": 1}}, True, False), ({"sim": {"tick": 60}, "replay": None}, True, False),
    ],
)
def test_web_smoke_desktop_result_that_ended_in_another_way_is_not_a_reference(monkeypatch, tmp_path, data, in_replay, ok):
    # リプレイで終わる回は、世界の要約が null で、リプレイの要約がある。条件を外すだけにすると、走行かメニューで終わった回を、参照に使う。
    def fake_run(cmd, timeout=None, env=None, cwd=None):
        (tmp_path / "desktop_replay.json").write_text(json.dumps({"ticks": 60, **data}), encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(web_smoke, "WORK", tmp_path)
    monkeypatch.setattr(web_smoke, "run", fake_run)
    seen = web_smoke.desktop_result("replay", 60, None, REPLAY_START, in_replay=in_replay)
    assert (seen is not None) is ok


# --- 回す順：線を見る筋書きを1本ずつ → 残りを同時に → 測り直し ---
class FakeMeasurement(web_smoke.Measurement):
    """決まるまでに、times 回測る控え。測るたびに、記録へ書く。"""

    def __init__(self, name: str, times: int, log: list) -> None:
        super().__init__(name, BUDGETS, None)
        self.left, self.log = times, log

    def measure(self):
        self.log.append(f"{self.name}#{len(self.tries) + 1}")
        self.tries.append(None)
        self.left -= 1
        return self if self.left else ([(self.name, True, "")], [], "")


def test_web_smoke_timed_scenarios_run_first_and_alone_and_are_measured_again_after_the_others():
    log, running, most = [], [], []
    gate = threading.Barrier(2, timeout=20)

    def run_one(name):
        if name in web_smoke.TIMED:
            assert not running, "線を見る筋書きを、ほかと重ねた"
            return FakeMeasurement(name, {"probe": 3, "drive": 2, "replay": 1}[name], log).measure()
        running.append(name)
        most.append(len(running))
        if name in ("shipped", "script"):  # 始めの2本は、同時に開いている（片方だけでは、先へ進まない）
            gate.wait()
        log.append(name)
        running.remove(name)
        return [(name, True, "")], [], ""

    done = web_smoke.run_scenarios(list(web_smoke.SCENARIOS), run_one, 2)
    # 1回目 → 線を見ない筋書きの全部 → 2回目を1本ずつ → 3回目。
    assert log[:3] == ["probe#1", "drive#1", "replay#1"] and log[-3:] == ["probe#2", "drive#2", "probe#3"]
    assert sorted(log[3:-3]) == sorted(set(web_smoke.SCENARIOS) - set(web_smoke.TIMED)) and max(most) <= 2
    # 並びは、回した順によらず、渡した名の順。
    assert tuple(done) == web_smoke.SCENARIOS and all(checks == [(name, True, "")] for name, (checks, _, _) in done.items())


def test_web_smoke_a_missed_rate_waits_for_the_other_scenarios(monkeypatch, capsys):
    # 実物の控え（Measurement）で。1回目が外れたら、ほかの筋書きを済ませてから、2回目を開く。
    opened = fake_drive_openings(monkeypatch, [SLOW_DRIVE, drive_result()], DRIVE_DESKTOP)
    context = {"drive_scenario": DRIVE, "drive_script_value": DRIVE_VALUE, "drive_script": DRIVE_SCRIPT, "drive_periods": DRIVE_PERIODS}

    def run_one(name):
        if name == "drive":
            return web_smoke.scenario_drive(argparse.Namespace(timeout=30, ticks=TICKS), BUDGETS, SHA, context)
        opened.append((name, ""))
        return [(name, True, "")], [], ""

    done = web_smoke.run_scenarios(["shipped", "drive"], run_one, 2)
    assert pages_of(opened) == ["drive", "shipped", "drive_2"] and list(done) == ["shipped", "drive"]
    assert failed(done["drive"][0]) == [] and done["drive"][1][0].startswith("drive_attempts=2 ")
    capsys.readouterr()


def test_web_smoke_one_scenario_alone_is_measured_again_at_once():
    log = []
    done = web_smoke.run_scenarios(["probe"], lambda name: FakeMeasurement(name, 3, log).measure(), 2)
    assert log == ["probe#1", "probe#2", "probe#3"] and list(done) == ["probe"]


def test_web_smoke_an_error_in_a_side_by_side_scenario_comes_out():
    # 同時に回した筋書きの中の、道具の誤り（例外）を、黙って飲み込まない。
    def run_one(name):
        raise RuntimeError(name)

    with pytest.raises(RuntimeError):
        web_smoke.run_scenarios(["shipped", "script"], run_one, 2)


# --- 筋書き play（ふつうの起動で、キーだけで、走行まで進む） ---
PLAY_LAST = {"name": "play_race", "t": 8010, "file": "play_race.png", "colors": 29, "ink": 531019, "changed": {"side": 38_103, "sky": 0}}


PLAY_CARS = (495, 621)  # 右のキーを1度押すたびの、車の行の違う画素の数（実測）
PLAY_PANEL = 7_020  # F2 を押す前と後の、HUDのタイムの囲みの中の、違う画素の数（実測。範囲の全部）
PLAY_WATCHED, PLAY_PASSED, PLAY_LEFT = (27, 28), 44_883, 10  # 観返している間の2枚の色の数、2枚の左の帯の違う画素の数、抜けた後の絵の色の数（実測）


def play_page(last=None, names=web_smoke.PLAY_SHOTS, cars=PLAY_CARS, panel=PLAY_PANEL, watched=PLAY_WATCHED, passed=PLAY_PASSED, left=PLAY_LEFT, **changes) -> dict:
    """筋書き play の結果。last は、アクセルを踏んだ後の絵（play_race）の、違えた値。panel は、F2 を押した後の絵の、範囲 panel の違う画素の数。
    watched、passed、left は、観返している間の2枚の色の数、2枚目の、範囲 side の違う画素の数、抜けた後の絵の色の数。"""
    changed = {name: {"car": car, "side": 0, "sky": 0} for name, car in zip(web_smoke.PLAY_PICKED, cars)}
    # F2 を押した後の絵は、ほかの確かめには使わない（空の帯にも、debug の囲みは掛からないが、数を、上限の外にしておく）。
    changed[web_smoke.PLAY_DEBUG] = {"car": 0, "side": 0, "sky": 20_520, "panel": panel}
    # 観返している間の1枚目と、抜けた後の絵の、違う画素の数は、使わない（1枚目を見る形に取り違えると、0なので、落ちる）。
    changed.update(zip(web_smoke.PLAY_REPLAY, ({"car": 0, "side": 0, "sky": 0}, {"car": 0, "side": passed, "sky": 0})))
    colors = {**dict(zip(web_smoke.PLAY_REPLAY, watched)), web_smoke.PLAY_RESULT: left}
    shots = [
        {**PLAY_LAST, "name": name, **(last or {})} if name == web_smoke.PLAY_RACE
        else {**PLAY_LAST, "name": name, "colors": colors.get(name, 5), "changed": changed.get(name)}
        for name in names
    ]
    return shipped_page(**{"shots": shots, "localStorage": None, **changes})


def test_web_smoke_clean_play_scenario_passes_without_looking_at_the_storage():
    checks = web_smoke.judge_play(play_page(), SHA, BUDGETS)
    assert failed(checks) == [] and [name for name, _, _ in checks][-10:] == [
        "started", "shots", "picked", "colors", "moved", "no_overlay", "debug", "replay_colors", "replay_moved", "replay_left",
    ]
    entries = {"clippingpoint/main.settings": stored()}
    assert failed(web_smoke.judge_play(play_page(localStorage=local_storage(entries)), SHA, BUDGETS)) == []  # 選択の画面で決定すると、設定を書くことがある


@pytest.mark.parametrize(
    "last, names",
    [
        ({"colors": 15}, ["colors"]),  # 3Dの絵が載っていない（HUDと、消えずに残った、前の画面の色だけ）
        ({"changed": {"side": 0, "sky": 0}}, ["moved"]),  # アクセルが、世界へ届いていない
        ({"changed": {"side": 6_021, "sky": 0}}, ["moved"]),  # 0.3秒しか踏んでいない
        ({"changed": {"side": 0, "sky": 20_520}}, ["moved", "no_overlay"]),  # ポーズを開いて、止まったまま
        ({"changed": {"side": 31_275, "sky": 20_520}}, ["no_overlay"]),  # 走った後に、ポーズが重なっている
        ({"colors": 5, "changed": {"side": 0, "sky": 0}}, ["colors", "moved"]),  # タイトルのまま
        ({"colors": None, "changed": None}, ["colors", "moved", "no_overlay"]),  # 数えていない
        ({"colors": True, "changed": {"side": "38103", "sky": False}}, ["colors", "moved", "no_overlay"]),
    ],
)
def test_web_smoke_play_each_deviation_fails_under_its_own_name(last, names):
    assert failed(web_smoke.judge_play(play_page(last), SHA, BUDGETS)) == names


@pytest.mark.parametrize(
    "cars",
    [
        (0, 0),  # 右のキーが、1度も届かない
        (0, 495), (495, 0),  # 1度だけの取りこぼし
        (72, 621), (495, 27),  # 何台目かの字だけが替わった
        (8_712, 495), (495, 7_947),  # 画面か、選んでいる行の帯が替わった（車の名ではない）
        (None, 621), (495, None), (True, 621), (495, "621"),  # 数えていない
        (4_357, 621), (249, 621),  # 線の、すぐ外
    ],
)
def test_web_smoke_play_a_car_that_was_not_picked_key_by_key_fails(cars):
    assert failed(web_smoke.judge_play(play_page(cars=cars), SHA, BUDGETS)) == ["picked"]


@pytest.mark.parametrize("panel", [0, 396, BUDGETS["web_play_debug_min_px"] - 1, None, True, "7020"])
def test_web_smoke_play_without_the_debug_after_the_key_fails(panel):
    # F2 が効かなければ、HUDのタイムの囲みの中は、時刻の数字の分（実測で396）しか違わない。数えていないのも、合格にしない。
    assert failed(web_smoke.judge_play(play_page(panel=panel), SHA, BUDGETS)) == ["debug"]


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"watched": (10, 10), "passed": 0}, ["replay_colors", "replay_moved"]),  # REPLAY のキーが届かず、リザルトのまま
        ({"watched": (12, 12)}, ["replay_colors"]),  # リプレイの画面で、3Dの絵を描いていない（世界が無いので、など）
        ({"watched": (27, 10)}, ["replay_colors"]), ({"watched": (10, 28)}, ["replay_colors"]),  # 片方だけ
        ({"passed": 0}, ["replay_moved"]),  # 再生が進まない。AGAIN で、止まった車の走行が始まった
        ({"left": 27}, ["replay_left"]),  # 抜けるキーが、効かない
        ({"watched": (None, 28)}, ["replay_colors"]), ({"passed": None}, ["replay_moved"]), ({"left": None}, ["replay_left"]),  # 数えていない
        ({"watched": (True, "28"), "passed": "44883", "left": False}, ["replay_colors", "replay_moved", "replay_left"]),
        ({"watched": (BUDGETS["web_play_replay_colors_min"],) * 2, "passed": BUDGETS["web_play_replay_moved_min_px"], "left": BUDGETS["web_play_result_colors_max"]}, []),
        ({"passed": BUDGETS["web_play_replay_moved_min_px"] - 1, "left": BUDGETS["web_play_result_colors_max"] + 1}, ["replay_moved", "replay_left"]),  # 線の、すぐ外
    ],
)
def test_web_smoke_play_the_replay_that_is_not_watched_or_not_left_fails_under_its_own_name(changes, names):
    assert failed(web_smoke.judge_play(play_page(**changes), SHA, BUDGETS)) == names


def test_web_smoke_play_the_line_for_the_debug_lies_between_the_moving_digits_and_the_whole_box():
    x, y, w, h = web_smoke.PLAY_REGIONS["panel"]
    assert w * h * web_smoke.CANVAS_SCALE ** 2 == PLAY_PANEL and 396 * 2 < BUDGETS["web_play_debug_min_px"] <= PLAY_PANEL // 2
    # 範囲は、HUDのタイムの囲みの中で、debug では、題の帯の中。どちらも、範囲の全体を、1つの矩形が覆う（3Dの絵が、写らない）。色は、違う。
    grounds = []
    for name in ("race", "debug"):
        canvas = Canvas()
        SCREENS[name](canvas, fixtures.build(name, "typical"))
        covers = [command for command in canvas.commands if command.kind == "rect" and covering(command.bounds, (x, y, w, h))]
        assert len(covers) == 1, name
        grounds.append(covers[0].col)
    assert grounds == [screens.COL_PANEL, screens.COL_BAR]


def covering(outer: tuple, inner: tuple) -> bool:
    """矩形 outer が、矩形 inner を、すっかり覆うか。"""
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[0] + inner[2] <= outer[0] + outer[2] and inner[1] + inner[3] <= outer[1] + outer[3]


def test_web_smoke_play_the_line_for_the_picked_car_lies_between_the_number_and_the_name():
    # 下限は、何台目かの字だけの違い（72）を通さず、いちばん小さい実測（495）を通す値。
    assert 72 * 2 < BUDGETS["web_play_car_min_px"] < 495 * 2 // 3
    for cars in ((250, 621), (495, 4_356)):
        assert failed(web_smoke.judge_play(play_page(cars=cars), SHA, BUDGETS)) == []


def test_web_smoke_play_without_all_the_pictures_does_not_pass():
    want = ["shots", "picked", "colors", "moved", "no_overlay", "debug", "replay_colors", "replay_moved", "replay_left"]
    for names in ((), web_smoke.PLAY_SHOTS[:-1], web_smoke.PLAY_SHOTS[1:], tuple(reversed(web_smoke.PLAY_SHOTS))):
        assert failed(web_smoke.judge_play(play_page(names=names), SHA, BUDGETS)) == want, names
    assert failed(web_smoke.judge_play(play_page(shots=None), SHA, BUDGETS)) == want
    assert failed(web_smoke.judge_play(play_page(clickedAt=None), SHA, BUDGETS)) == ["started"]
    broken = [{"t": 5, "kind": "error_overlay", "detail": "Traceback"}]
    assert failed(web_smoke.judge_play(play_page(failures=broken), SHA, BUDGETS)) == ["error_overlay"]


def test_web_smoke_play_steps_go_forward_with_room_between_them():
    # 手は、前の手（押している間を含む）が終わってから、50 ms 以上後。撮る絵の名は、重ならない。
    ends = [step["at"] + step.get("hold", 0) for step in web_smoke.PLAY_STEPS]
    assert all(step["at"] - end >= 50 for step, end in zip(web_smoke.PLAY_STEPS[1:], ends))
    # 絵を撮った後は、200 ms 以上空ける（撮るのに100〜200 msかかる）。
    assert all(after["at"] - step["at"] >= 200 for step, after in zip(web_smoke.PLAY_STEPS, web_smoke.PLAY_STEPS[1:]) if "shot" in step)
    assert web_smoke.PLAY_SHOTS == (
        "play_title", "play_select_1", "play_select_2", "play_select_3", "play_start", "play_race", "play_debug", "play_replay_1", "play_replay_2", "play_result",
    )
    assert (web_smoke.PLAY_RACE, web_smoke.PLAY_DEBUG) == web_smoke.PLAY_SHOTS[5:7] and web_smoke.PLAY_PICKED == ("play_select_2", "play_select_3")
    assert (*web_smoke.PLAY_REPLAY, web_smoke.PLAY_RESULT) == web_smoke.PLAY_SHOTS[7:]
    # F2 を1度押して、撮る。2つの絵の間の手は、それだけ（違いは、HUDから debug への差し替えと、進んだ分だけ）。
    shot_at = {step["shot"]: index for index, step in enumerate(web_smoke.PLAY_STEPS) if "shot" in step}
    race, key, debug = web_smoke.PLAY_STEPS[shot_at["play_race"]:shot_at["play_debug"] + 1]
    assert (race.get("shot"), key.get("key"), debug.get("shot")) == ("play_race", "F2", "play_debug") and key["at"] - race["at"] >= 250
    assert f"KEY_{key['key']}" == input_pyxel.DEBUG_KEY
    # 車を選んだ絵の、1つ前の絵との間の手は、右のキーを1度押すことだけ。
    for name in web_smoke.PLAY_PICKED:
        at = [step.get("shot") for step in web_smoke.PLAY_STEPS].index(name)
        before, key = web_smoke.PLAY_STEPS[at - 2], web_smoke.PLAY_STEPS[at - 1]
        assert before.get("shot", "").startswith("play_select_") and key["key"] == "ArrowRight"
    # 踏む時間は、踏む前と後の絵の間で、いちばん長い手。
    (gas,) = [step for step in web_smoke.PLAY_STEPS if step.get("hold", 0) >= 1000]
    assert gas["key"] == "z" and web_smoke.PLAY_STEPS.index(gas) == shot_at["play_race"] - 1


def test_web_smoke_play_the_replay_is_opened_by_the_keys_and_the_two_pictures_are_taken_while_the_car_moves():
    # 走行の絵の後の手は、画面の状態に、更新の数へ直して流すと、FINISH → REPLAY と進み、2枚の絵は、再生中（端に着く前）の、車が動いている所に当たる。
    keys = {"Enter": {"pause", "confirm"}, "ArrowDown": {"down"}, "ArrowRight": {"right"}, "x": {"back"}, "z": {"confirm"}}
    flow, frames, seen = input_reference.make_flow(), [NEUTRAL] * (web_smoke.PLAY_STEPS[-1]["at"] * 60 // 1000 + 1), {}
    for step in (step for step in web_smoke.PLAY_STEPS if step.get("key") in keys):
        first, held = step["at"] * 60 // 1000, step["hold"] * 60 // 1000
        for tick in range(first, first + held):
            frames[tick] = InputFrame(
                held=frozenset(keys[step["key"]]), pressed=frozenset(keys[step["key"]] if tick == first else ()), throttle_digital=int(step["key"] == "z"),
            )
    shots = {step["at"] * 60 // 1000: step["shot"] for step in web_smoke.PLAY_STEPS if "shot" in step}
    for tick, frame in enumerate(frames):
        if tick in shots:
            opened = flow.replay_screen
            seen[shots[tick]] = (flow.screen, None if opened is None else opened.summary())
        flow.step(frame)
    assert [seen[name][0] for name in ("play_title", "play_select_3", "play_race", "play_debug", "play_result")] == ["title", "select", "race", "race", "result"]
    (first, before), (second, after) = (seen[name] for name in web_smoke.PLAY_REPLAY)
    assert first == second == "replay" and not before["paused"] and not after["paused"] and before["pos"] < after["pos"] < after["end"] - 240
    assert before["rolled_mm"] > 1_000 and after["rolled_mm"] - before["rolled_mm"] > 3_000  # もう動き出していて、2枚の間に、3 m以上進む
    assert flow.last_replay is not None and flow.screen == "result"


def test_web_smoke_play_regions_are_clear_of_the_2d_screens():
    # 比べる範囲に、毎回変わる2Dの字が無い（HUD）。左の帯は、ポーズの囲みに掛からず、空の帯は、囲みの中（囲みが重なれば、全部が変わる）。
    # 逆向きの知らせ（WRONG WAY）だけは、空の帯に掛かる。前へ走る筋書きなので、出ない（出れば、違う画素が増えて、落ちる）。
    canvas = Canvas()
    for variant in fixtures.VARIANTS:
        SCREENS["race"](canvas, dataclasses.replace(fixtures.build("race", variant), wrong_way=False))
    drawn = [command.bounds for command in canvas.commands]
    pause = screens.PAUSE_BOX
    side, sky = web_smoke.PLAY_REGIONS["side"], web_smoke.PLAY_REGIONS["sky"]
    for x, y, w, h in (side, sky):
        assert 0 <= x and x + w <= SCREEN_W and 0 <= y and y + h <= SCREEN_H
        assert not [box for box in drawn if box[0] < x + w and x < box[0] + box[2] and box[1] < y + h and y < box[1] + box[3]]
    assert side[0] + side[2] <= pause[0]
    assert pause[0] < sky[0] and sky[0] + sky[2] < pause[0] + pause[2] and pause[1] < sky[1] and sky[1] + sky[3] < pause[1] + pause[3]


def test_web_smoke_play_region_of_the_car_holds_the_name_and_the_number_only():
    # 車の行の範囲：いちばん長い車名と、何台目かの字が入る。左の印（2台目から出る）と、ほかの行の字は、入らない。
    x, y, w, h = web_smoke.PLAY_REGIONS["car"]
    view = dataclasses.replace(fixtures.build("select", "typical"), cursor="car", car_name="W" * screens.VALUE_CHARS, car_number=2, car_count=4)
    canvas = Canvas()
    SCREENS["select"](canvas, view)
    texts = {command.text: command.bounds for command in canvas.commands if command.kind == "text"}
    for text in ("W" * screens.VALUE_CHARS, "2/4"):
        left, top, width, height = texts[text]
        assert x <= left and left + width <= x + w and y <= top and top + height <= y + h
    touching = [
        command for command in canvas.commands
        if command.bounds[0] < x + w and x < command.bounds[0] + command.bounds[2] and command.bounds[1] < y + h and y < command.bounds[1] + command.bounds[3]
    ]
    assert sorted(command.text for command in touching if command.kind == "text") == sorted(["W" * screens.VALUE_CHARS, "2/4", ">"])  # 右の印は、2台目でも3台目でも出る
    assert [command.bounds for command in touching if command.kind != "text"] == [(screens.SELECT_LEFT, y, screens.SELECT_W, h)]  # 選んでいる行の帯


def test_web_smoke_play_scenario_hands_the_steps_and_the_scaled_regions_to_the_browser_runner(monkeypatch):
    asked = []
    monkeypatch.setattr(web_smoke, "open_page", lambda name, timeout_s, extra: asked.append((name, timeout_s, extra)) or play_page())
    args = argparse.Namespace(timeout=7.0)
    checks, facts, reason = web_smoke.scenario_play(args, BUDGETS, SHA, {})
    assert failed(checks) == [] and reason == "" and facts == [
        "play_picked=495/621", "play_colors=29", "play_moved=38103", "play_sky=0", "play_debug=7020",
        "play_replay_colors=27/28", "play_replay_moved=44883", "play_result_colors=10",
    ]
    ((name, timeout_s, extra),) = asked
    words = dict(zip(extra[::2], extra[1::2]))
    assert (name, timeout_s) == ("play", 7.0) and set(words) == {"--steps", "--shot-dir", "--regions"}  # 外から渡す値（--init-script）は、無い
    assert json.loads(words["--steps"]) == list(web_smoke.PLAY_STEPS) and words["--shot-dir"] == web_smoke.WORK
    assert json.loads(words["--regions"]) == {"car": [372, 246, 264, 33], "side": [0, 132, 288, 378], "sky": [300, 159, 360, 57], "panel": [720, 6, 234, 30]}
    monkeypatch.setattr(web_smoke, "open_page", lambda name, timeout_s, extra: None)
    assert web_smoke.scenario_play(args, BUDGETS, SHA, {}) == (None, [], "no_runner_result")


def main_with_runner(monkeypatch, capsys, tmp_path, outcome: tuple, only: bool = True, drive_load=None) -> tuple:
    """main() を、筋書き drive の関数だけ偽物にして回す。返すのは (終了コード, 最後の1行)。ビルドもブラウザも、使わない。

    drive_load は、偽物が控える結果（読み込みの時間を、ここから取る）。既定は、線の内の値。
    """
    drive_load = {"scene_stats": {"data_ms": 90.5}} if drive_load is None else drive_load
    html = tmp_path / "game.html"
    html.write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(web_smoke, "WORK", tmp_path / "work")
    monkeypatch.setattr(web_smoke, "HTML", html)
    monkeypatch.setattr(web_smoke, "run", lambda cmd, **kwargs: (0, "", ""))
    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: "/usr/bin/node")
    monkeypatch.setattr(fetch_runtime, "check_mirror", lambda sums: ([], []))

    def runner(args, budgets, html_sha256, context):
        if outcome[0] is not None:
            web_smoke.note_load(context, "drive", drive_load)
        return outcome

    monkeypatch.setitem(web_smoke.RUNNERS, "drive", runner)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", *(["--only", "drive"] if only else [])])
    return web_smoke.main(), last_line(capsys)


def test_web_smoke_slow_environment_is_2_with_its_reason_and_the_values_in_the_last_line(monkeypatch, capsys, tmp_path):
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, (None, ["drive_attempts=3"], web_smoke.SLOW_ENVIRONMENT))
    assert code == 2 and line.startswith("web_smoke: INCOMPLETE scenarios=1 drive=incomplete drive_attempts=3 ")
    assert line.endswith(" incomplete=drive.slow_environment reason=slow_environment")
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, ([("sim", True, "")], ["drive_attempts=2"], ""))
    assert code == 0 and line == "web_smoke: OK scenarios=1 drive=ok drive_attempts=2 data_ms_min=90.5 data_ms_all=90.5 checks=2 problems=0"
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, (None, [], "no_runner_result"))
    assert code == 2 and "reason=" not in line


def test_web_smoke_drive_folds_the_distance_at_the_lap_length_of_its_own_course(monkeypatch, capsys, tmp_path):
    # 折り返す長さは、道具の既定のコース（仮の周回路）でなく、走行の場面のコースのもの。
    seen = {}
    monkeypatch.setattr(web_smoke, "SCENARIOS", ("probe", "drive"))
    monkeypatch.setitem(web_smoke.RUNNERS, "probe", lambda args, budgets, html_sha256, context: (seen.update(context) or [("sim", True, "")], [], ""))
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, ([("sim", True, "")], [], ""), only=False)
    assert code == 0, line
    lap = round(input_reference.make_sim(start=DRIVE.start).track.length * 1000)
    assert seen["drive_periods"]["s_mm"] == lap and seen["periods"]["s_mm"] == LAP_MM != lap
    # 渡さずに判定したときも、筋書きの長さで比べる（ラインをまたいだ1刻みの差を、大きな差と数えない）。
    near, far = {**DRIVE_SIM, "s_mm": 1}, {**DRIVE_SIM, "s_mm": lap - 1}
    checks = web_smoke.judge_drive(page(untilAt=20000), SHA, drive_result(sim=near), far, DRIVE_SCRIPT, DRIVE, WARMUP, BUDGETS, want_palette=WANT_PALETTE)
    assert dict((name, ok) for name, ok, _ in checks)["sim"] is True


def test_web_smoke_a_real_problem_is_not_hidden_by_a_slow_environment(monkeypatch, capsys, tmp_path):
    # 1本に本当の誤り（1）、もう1本が環境の抜けで測れない（2）。答えは1で、環境のせいとは書かない。
    monkeypatch.setitem(web_smoke.RUNNERS, "probe", lambda args, budgets, html_sha256, context: ([("sim", False, "違う")], [], ""))
    monkeypatch.setattr(web_smoke, "SCENARIOS", ("probe", "drive"))
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, (None, [], web_smoke.SLOW_ENVIRONMENT), only=False)
    assert code == 1 and line.startswith("web_smoke: FAILED scenarios=2 probe=failed drive=incomplete ")
    # 偽の probe は、読み込みの時間を控えない。筋書きが回ったのに控えが無いことも、問題に数える。
    assert line.endswith(" failed=probe.sim,load.data_ms incomplete=drive.slow_environment")


# --- 定義データの読み込みの時間：開いたページの全部の、最小で見る ---
@pytest.mark.parametrize(
    "loads, ok",
    [
        ({"probe": 200.0}, True),  # 線の上
        ({"probe": 200.1}, False),
        ({"probe": 229.3, "script": 98.7, "drive": 241.0}, True),  # 環境の揺れで遅いページがあっても、いちばん速いページが線の内
        ({"probe": 229.3, "script": 201.0, "drive": 241.0}, False),  # どのページも遅い（重くなった）
        ({"probe": 90.0, "script": None}, False),  # 測れていないページがある
        ({"probe": 90.0, "script": True}, False),
        ({}, False),  # 1つも控えていない
    ],
)
def test_web_smoke_load_time_is_judged_by_the_fastest_page(loads, ok):
    name, passed, message = web_smoke.load_time_check(loads, BUDGETS)
    assert BUDGETS["web_data_ms_max"] == 200 and name == "data_ms" and passed is ok and str(loads) in message


def test_web_smoke_slow_load_on_every_page_fails_the_run_under_its_own_name(monkeypatch, capsys, tmp_path):
    good = ([("sim", True, "")], [], "")
    code, line = main_with_runner(monkeypatch, capsys, tmp_path, good, drive_load={"scene_stats": {"data_ms": 200.1}})
    assert code == 1 and " data_ms_min=200.1 data_ms_all=200.1 " in line and line.endswith(" checks=2 problems=1 failed=load.data_ms")
    # 測れていない結果（古い形）も、合格にしない。
    for old in ({"scene_stats": None}, {"scene_stats": {"data_ms": None}}, {}):
        code, line = main_with_runner(monkeypatch, capsys, tmp_path, good, drive_load=old)
        assert code == 1 and " data_ms_min=None data_ms_all=None " in line and line.endswith(" failed=load.data_ms")


@pytest.mark.parametrize(
    "loads, extra, want",
    [
        ({"probe": 250.0, "script": 199.9}, [], []),  # 1ページでも線の内なら、足さない
        ({"probe": 250.0, "script": 210.0}, [120.0], ["load_1"]),  # 静かに開いて、線の内になれば、止める
        ({"probe": 250.0}, [230.0, 199.0], ["load_1", "load_2"]),
        ({"probe": 250.0}, [230.0, 220.0, 210.0, 240.0, 100.0], ["load_1", "load_2", "load_3", "load_4"]),  # 上限まで。本当に重ければ、足しても超える
        ({"probe": 250.0}, [None, 100.0], ["load_1"]),  # 開けなければ、止める（そのまま、不合格）
        ({"probe": None, "script": 250.0}, [100.0], []),  # 測れていないページを、足した値で隠さない
        ({}, [100.0], []),
    ],
)
def test_web_smoke_a_load_over_the_line_on_every_page_is_measured_again_alone(monkeypatch, capsys, loads, extra, want):
    assert BUDGETS["web_load_extra_pages"] == 4
    opened, context, left = [], {"loads": dict(loads)}, list(extra)

    def open_with_probe(name, timeout_s, init_script, html_sha256, extra=()):
        opened.append(name)
        value = left.pop(0)
        assert json.loads(init_script[len(f"window.{web_bridge.PROBE_NAME} = "):-1]) == {"ticks": web_smoke.LOAD_TICKS}
        return page(untilAt=6000), None if value is None else {"scene_stats": {"data_ms": value}}, None, ""

    monkeypatch.setattr(web_smoke, "open_with_probe", open_with_probe)
    web_smoke.add_quiet_loads(argparse.Namespace(timeout=30), BUDGETS, SHA, context)
    assert opened == want
    assert context["loads"] == {**loads, **{name: value for name, value in zip(want, extra) if value is not None}}
    capsys.readouterr()


def test_web_smoke_every_page_with_a_result_notes_its_load_time():
    # 結果が読めたページの全部で控える。控え忘れた筋書きがあっても、ほかのページの値で通ってしまうため、呼ぶ所の数を、ソースで見る。
    source = (ROOT / "tools" / "web_smoke.py").read_text(encoding="utf-8")
    assert source.count(" = open_with_probe(") == source.count("    note_load(context, ") == 11


def test_web_smoke_desktop_reference_is_the_summary_of_the_desktop_result(monkeypatch):
    whole = {"ticks": 120, "sim": {"tick": 120}, "scene": dict(SCENE)}
    monkeypatch.setattr(web_smoke, "desktop_result", lambda name, ticks, script_path=None: whole)
    assert web_smoke.desktop_reference("probe", 120) == {"tick": 120}
    monkeypatch.setattr(web_smoke, "desktop_result", lambda name, ticks, script_path=None: None)
    assert web_smoke.desktop_reference("probe", 120) is None


# --- 回す前の守り。何も開かずに2 ---
def guarded_main(monkeypatch, capsys, argv: list, **budget_changes) -> tuple:
    """道具の値を差し替えて main() を回す。何かを回そうとしたら失敗にする。返すのは (終了コード, 最後の1行)。"""

    def must_not_run(*args, **kwargs):
        pytest.fail("守りを通り抜けて、先へ進んだ")

    monkeypatch.setattr(web_smoke, "load_budgets", lambda: {**BUDGETS, **budget_changes})
    monkeypatch.setattr(web_smoke.shutil, "which", must_not_run)
    monkeypatch.setattr(web_smoke.shutil, "rmtree", must_not_run)
    monkeypatch.setattr(web_smoke, "run", must_not_run)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", *argv])
    return web_smoke.main(), last_line(capsys)


@pytest.mark.parametrize("argv", [[], ["--only", "probe"], ["--only", "drive"]])
def test_web_smoke_without_the_scene_budgets_is_2_before_anything_is_opened(monkeypatch, capsys, argv):
    # 3Dの絵の判定の下限が、道具の値に無い（数でない）。判定を、黙って外さない。
    code, line = guarded_main(monkeypatch, capsys, argv, scene_track_min_px=None)
    assert code == 2 and "reason=no_scene_budgets" in line and "scenarios=0" in line


@pytest.mark.parametrize("name", frame_rate.BUDGET_KEYS)
def test_web_smoke_without_the_rate_budgets_is_2_before_anything_is_opened(monkeypatch, capsys, name):
    # 測り直しの回数と、上限が、道具の値に無い。黙って、測り直さない（何度でも測り直す）形にしない。
    code, line = guarded_main(monkeypatch, capsys, ["--only", "drive"], **{name: None})
    assert code == 2 and "scenarios=0 reason=no_rate_budgets" in line


def test_web_smoke_drive_too_short_a_warmup_window_is_2_before_anything_is_opened(monkeypatch, capsys):
    # 慣らしが長すぎて、運転役の台本の900 tickの中に、測るtickが足りない。
    code, line = guarded_main(monkeypatch, capsys, ["--only", "drive"], web_probe_warmup_ticks=DRIVE_TICKS - 10)
    assert code == 2 and "reason=ticks_shorter_than_script" in line and "scenarios=0" in line


@pytest.mark.parametrize("name", ["CAPTURE_AUDIO_JS", "HIDE_TAB_JS"])
def test_web_smoke_missing_hide_tab_scripts_are_2_before_anything_is_opened(monkeypatch, capsys, tmp_path, name):
    # 隠さずに開いて、別の理由で落とさない。使わない筋書きだけを回すときは、止まらない。
    monkeypatch.setattr(web_smoke, name, tmp_path / "no_such_script.js")
    for argv in (["--only", "tab"], []):
        code, line = guarded_main(monkeypatch, capsys, argv)
        assert code == 2 and "reason=no_hide_tab" in line and "scenarios=0" in line
    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", "--only", "script"])
    assert web_smoke.main() == 2 and "reason=no_node" in last_line(capsys)


@pytest.mark.parametrize("settle", [STAGE, STAGE + 5, -1])
def test_web_smoke_pad_stage_without_a_tick_to_judge_is_2_before_anything_is_opened(monkeypatch, capsys, settle):
    # 予定の区間の頭で判定しないtick数が、区間の長さ以上。どの区間も、何も見ずに通ってしまう。
    for argv in (["--only", "gamepad"], []):
        code, line = guarded_main(monkeypatch, capsys, argv, web_pad_settle_ticks=settle)
        assert code == 2 and "reason=pad_stage_too_short" in line and "scenarios=0" in line


@pytest.mark.parametrize("name", ["web_stick_lead_ticks", "web_stick_up_ticks", "web_stick_down_ticks"])
def test_web_smoke_stick_stage_without_a_tick_to_judge_is_2_before_anything_is_opened(monkeypatch, capsys, name):
    for argv in (["--only", "r_stick"], []):
        code, line = guarded_main(monkeypatch, capsys, argv, **{name: SETTLE})
        assert code == 2 and "reason=stick_stage_too_short" in line and "scenarios=0" in line


def test_web_smoke_options_without_the_menu_script_or_the_ticks_for_it_is_2_before_anything_is_opened(monkeypatch, capsys, tmp_path):
    for argv in (["--only", "options"], []):
        code, line = guarded_main(monkeypatch, capsys, argv, web_options_ticks=MENU_SCRIPT.total_ticks - 1)
        assert code == 2 and "reason=ticks_shorter_than_script" in line and "scenarios=0" in line
    monkeypatch.setattr(input_reference, "MENU_SCRIPT", tmp_path / "no_such_script.json")
    code, line = guarded_main(monkeypatch, capsys, ["--only", "options"])
    assert code == 2 and "reason=script_unreadable" in line


def test_web_smoke_missing_fake_gamepad_script_is_2_before_anything_is_opened(monkeypatch, capsys, tmp_path):
    # 偽のコントローラーのスクリプトが無い、読めない。例外で終わらせず（終了コード1）、回り切れない（2）にする。
    monkeypatch.setattr(web_smoke, "FAKE_PAD_JS", tmp_path / "no_such_fake_gamepad.js")
    for argv in (["--only", "gamepad"], ["--only", "r_stick"], []):
        code, line = guarded_main(monkeypatch, capsys, argv)
        assert code == 2 and "reason=no_fake_gamepad" in line and "scenarios=0" in line
    not_text = tmp_path / "fake_gamepad.js"
    not_text.write_bytes(b"\xff\xfe\x00navigator")  # UTF-8として読めない
    monkeypatch.setattr(web_smoke, "FAKE_PAD_JS", not_text)
    code, line = guarded_main(monkeypatch, capsys, ["--only", "gamepad"])
    assert code == 2 and "reason=no_fake_gamepad" in line


def test_web_smoke_missing_fake_gamepad_script_does_not_stop_the_other_scenarios(monkeypatch, capsys, tmp_path):
    # 偽のコントローラーを使わない筋書きだけを回すときは、止まらない（次の確かめの、node があるかまで進む）。
    monkeypatch.setattr(web_smoke, "FAKE_PAD_JS", tmp_path / "no_such_fake_gamepad.js")
    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", "--only", "script"])
    assert web_smoke.main() == 2
    assert "reason=no_node" in last_line(capsys)


def test_web_smoke_missing_block_storage_script_is_2_before_anything_is_opened(monkeypatch, capsys, tmp_path):
    # 保存先に触れると例外にするスクリプトが無い、読めない。保存先を止めずに開いて、別の理由で落とさない。回り切れない（2）にする。
    monkeypatch.setattr(web_smoke, "BLOCK_STORAGE_JS", tmp_path / "no_such_block_storage.js")
    for argv in (["--only", "storage_blocked"], []):
        code, line = guarded_main(monkeypatch, capsys, argv)
        assert code == 2 and "reason=no_block_storage" in line and "scenarios=0" in line
    not_text = tmp_path / "block_storage.js"
    not_text.write_bytes(b"\xff\xfe\x00window")  # UTF-8として読めない
    monkeypatch.setattr(web_smoke, "BLOCK_STORAGE_JS", not_text)
    code, line = guarded_main(monkeypatch, capsys, ["--only", "storage_blocked"])
    assert code == 2 and "reason=no_block_storage" in line


def test_web_smoke_missing_block_storage_script_does_not_stop_the_other_scenarios(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(web_smoke, "BLOCK_STORAGE_JS", tmp_path / "no_such_block_storage.js")
    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", "--only", "probe"])
    assert web_smoke.main() == 2
    assert "reason=no_node" in last_line(capsys)


def test_web_smoke_script_ticks_shorter_than_the_script_is_2_before_anything_is_opened(monkeypatch, capsys):
    for argv in (["--only", "script"], []):
        code, line = guarded_main(monkeypatch, capsys, argv, web_script_ticks=SCRIPT.total_ticks - 1)
        assert code == 2 and "reason=ticks_shorter_than_script" in line and "scenarios=0" in line


def test_web_smoke_unreadable_script_is_2_before_anything_is_opened(monkeypatch, capsys, tmp_path):
    broken = tmp_path / "script.json"
    broken.write_text('{"segments": []}', encoding="utf-8")
    monkeypatch.setattr(input_reference, "SMOKE_SCRIPT", broken)
    code, line = guarded_main(monkeypatch, capsys, ["--only", "script"])
    assert code == 2 and "reason=script_unreadable" in line


def test_web_smoke_guards_of_one_scenario_do_not_stop_the_others(monkeypatch, capsys):
    # 回さない筋書きの守りでは止まらない。ここでは、次の確かめ（node があるか）まで進むことを見る。
    monkeypatch.setattr(web_smoke, "load_budgets", lambda: {**BUDGETS, "web_pad_settle_ticks": STAGE, "web_script_ticks": 1})
    monkeypatch.setattr(web_smoke.shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["web_smoke.py", "--only", "probe"])
    assert web_smoke.main() == 2
    assert "reason=no_node" in last_line(capsys)


# --- ランタイムの写しの照合 ---
def test_fetch_runtime_sums_list_names_every_runtime_file():
    sums = fetch_runtime.read_sums()
    assert len(sums) == 17
    assert all(len(digest) == 64 for digest in sums.values())
    wanted = fetch_runtime.mirror_wanted(sums)
    assert len(wanted) == 16  # tgz そのものは、組み立てたランタイムの写し（mirror/）に入れない
    assert "kitao.dev/pyxel/3.0.1/pyxel.js" in wanted
    assert "kitao.dev/pyxel/pyodide/v314.0.7/pyodide.asm.wasm" in wanted
    assert all(path.startswith("kitao.dev/pyxel/") for path in wanted)


def test_fetch_runtime_source_constants_are_github_and_npm():
    assert fetch_runtime.PYXEL_URL.startswith("https://raw.githubusercontent.com/kitao/pyxel/v3.0.1/wasm/")
    assert fetch_runtime.PYODIDE_URL == "https://registry.npmjs.org/pyodide/-/pyodide-314.0.7.tgz"


def test_fetch_runtime_unreadable_sums_are_an_error(tmp_path):
    path = tmp_path / "SHA256SUMS"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        fetch_runtime.read_sums(path)
    path.write_text("abc  pyxel_wasm_orig/pyxel.js\n", encoding="utf-8")
    with pytest.raises(ValueError):
        fetch_runtime.read_sums(path)
    path.write_text("a" * 64 + "  ../outside.js\n", encoding="utf-8")
    with pytest.raises(ValueError):
        fetch_runtime.read_sums(path)


def test_fetch_runtime_check_reports_missing_and_mismatched_files(tmp_path):
    (tmp_path / "good.js").write_bytes(b"good")
    (tmp_path / "changed.js").write_bytes(b"changed")
    wanted = {
        "good.js": hashlib.sha256(b"good").hexdigest(),
        "changed.js": hashlib.sha256(b"original").hexdigest(),
        "absent.js": hashlib.sha256(b"absent").hexdigest(),
    }
    assert fetch_runtime.check_files(tmp_path, wanted) == (["absent.js"], ["changed.js"])


# --- ランタイムの写しの取得（一時の置き場と、偽の取得の関数で通す） ---
PYXEL_FILES = {"pyxel.js": b"pyxel-js", "images/logo.png": b"png-bytes"}
PACKAGE_FILES = {"pyodide.js": b"pyodide-js", "pyodide.asm.wasm": b"wasm-bytes"}


def make_tgz(members: dict) -> bytes:
    """npmのtgzと同じ並び（package/ の下）の、小さなtgz。"""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo("package/" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class FakeSource:
    """取得の関数の代わり。呼ばれたURLを覚え、決めたバイト列を返す。知らないURLは、取得できない扱いにする。"""

    def __init__(self, served: dict) -> None:
        self.served = dict(served)
        self.calls = []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if url not in self.served:
            raise fetch_runtime.FetchError(f"{url}: not served")
        return self.served[url]


class Runtime:
    """小さな偽のランタイム。照合用の一覧、置き場、取得元を、tmp_path の下に持つ。"""

    def __init__(self, tmp_path) -> None:
        self.tgz = make_tgz(PACKAGE_FILES)
        self.sums_path = tmp_path / "SHA256SUMS"
        self.vendor = tmp_path / "cache" / "vendor"
        self.mirror = tmp_path / "cache" / "mirror"
        lines = [f"{hashlib.sha256(data).hexdigest()}  {fetch_runtime.PYXEL_DIR}{name}" for name, data in PYXEL_FILES.items()]
        lines.append(f"{hashlib.sha256(self.tgz).hexdigest()}  {fetch_runtime.PYODIDE_TGZ}")
        lines += [f"{hashlib.sha256(data).hexdigest()}  {fetch_runtime.PYODIDE_DIR}{name}" for name, data in PACKAGE_FILES.items()]
        self.sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.served = {fetch_runtime.PYXEL_URL + name: data for name, data in PYXEL_FILES.items()}
        self.served[fetch_runtime.PYODIDE_URL] = self.tgz

    def main(self, source, *argv) -> int:
        return fetch_runtime.main(list(argv), sums_path=self.sums_path, vendor=self.vendor, mirror=self.mirror, downloader=source)


def test_fetch_runtime_fetches_from_the_two_sources_only_and_builds_the_mirror(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    source = FakeSource(runtime.served)
    assert runtime.main(source) == 0
    assert "fetched=3 " in last_line(capsys)
    assert len(source.calls) == 3  # Pyxelの側の2ファイルと、Pyodideのtgz
    assert all(url.startswith(fetch_runtime.PYXEL_URL) or url == fetch_runtime.PYODIDE_URL for url in source.calls)
    assert (runtime.mirror / "kitao.dev/pyxel/3.0.1/pyxel.js").read_bytes() == b"pyxel-js"
    assert (runtime.mirror / "kitao.dev/pyxel/3.0.1/images/logo.png").read_bytes() == b"png-bytes"
    assert (runtime.mirror / "kitao.dev/pyxel/pyodide/v314.0.7/pyodide.asm.wasm").read_bytes() == b"wasm-bytes"


def test_fetch_runtime_does_not_fetch_again_when_everything_matches(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    assert runtime.main(FakeSource(runtime.served)) == 0
    again = FakeSource(runtime.served)
    assert runtime.main(again) == 0
    assert again.calls == []
    assert "fetched=0 " in last_line(capsys)


def test_fetch_runtime_rebuilds_what_it_can_without_the_network(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    assert runtime.main(FakeSource(runtime.served)) == 0
    (runtime.mirror / "kitao.dev/pyxel/3.0.1/pyxel.js").unlink()  # 組み立てた側が欠けた
    (runtime.vendor / fetch_runtime.PYODIDE_DIR / "pyodide.js").unlink()  # tgzから取り出した側が欠けた
    offline = FakeSource({})
    assert runtime.main(offline) == 0
    assert offline.calls == []
    assert (runtime.mirror / "kitao.dev/pyxel/3.0.1/pyxel.js").read_bytes() == b"pyxel-js"
    capsys.readouterr()


def test_fetch_runtime_fetch_failure_is_2(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    without_tgz = {url: data for url, data in runtime.served.items() if url != fetch_runtime.PYODIDE_URL}
    assert runtime.main(FakeSource(without_tgz)) == 2
    assert "reason=fetch_failed" in last_line(capsys)
    assert not runtime.mirror.exists()


def test_fetch_runtime_cut_off_tgz_is_2_not_a_traceback(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    cut = {**runtime.served, fetch_runtime.PYODIDE_URL: runtime.tgz[: len(runtime.tgz) // 2]}
    assert runtime.main(FakeSource(cut)) == 2
    assert "reason=fetch_failed" in last_line(capsys)


def test_fetch_runtime_wrong_bytes_after_the_fetch_are_1(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    wrong = {**runtime.served, fetch_runtime.PYXEL_URL + "pyxel.js": b"tampered"}
    assert runtime.main(FakeSource(wrong)) == 1
    line = last_line(capsys)
    assert "reason=checksum_mismatch" in line and "mismatched=1 " in line
    assert not runtime.mirror.exists()  # 照合が合わない物からは、組み立てない


def test_fetch_runtime_other_tgz_with_other_contents_is_1(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    other = make_tgz({**PACKAGE_FILES, "pyodide.js": b"other"})
    assert runtime.main(FakeSource({**runtime.served, fetch_runtime.PYODIDE_URL: other})) == 1
    assert "reason=checksum_mismatch" in last_line(capsys)


def test_fetch_runtime_check_never_fetches(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    source = FakeSource(runtime.served)
    assert runtime.main(source, "--check") == 2
    assert "reason=missing" in last_line(capsys)
    assert source.calls == [] and not runtime.vendor.exists()


def test_fetch_runtime_unwritable_cache_is_2_with_a_last_line(tmp_path, capsys):
    runtime = Runtime(tmp_path)
    runtime.vendor.parent.mkdir(parents=True)
    runtime.vendor.write_text("not a directory", encoding="utf-8")  # 置き場の名前が、ファイルでふさがっている
    assert runtime.main(FakeSource(runtime.served)) == 2
    assert "reason=io_error" in last_line(capsys)


@pytest.mark.parametrize(
    "error",
    [http.client.IncompleteRead(b"half"), urllib.error.URLError("no route"), TimeoutError("slow"), ValueError("bad url")],
)
def test_fetch_runtime_download_turns_every_network_error_into_fetch_error(monkeypatch, error):
    # 途中で切れた接続は IncompleteRead（HTTPException の子。OSError ではない）になる。
    def broken(url, timeout):
        raise error

    monkeypatch.setattr(fetch_runtime.urllib.request, "urlopen", broken)
    with pytest.raises(fetch_runtime.FetchError):
        fetch_runtime.download(fetch_runtime.PYODIDE_URL)
