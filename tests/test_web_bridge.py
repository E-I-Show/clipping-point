"""ブラウザ連携（cp_app.web_bridge）のテスト。ブラウザの機能（js）の代わりに、偽の実装を渡す。

実物のブラウザで値が渡ることは、道具 web-smoke（`python3 tools/web_smoke.py`）の筋書き probe が、タブが隠れた合図は、筋書き tab が見る。
"""
import json
import sys
import types

import pytest

import input_reference
from cp_app import web_bridge
from cp_core.flow import Flow
from cp_core.input_frame import NEUTRAL, InputFrame
from cp_core.options import StartSpec
from cp_core.profile import Settings

JS_NULL = object()  # JavaScriptの null の代わり。Pyodideでは None と別の物になる


class FakeJSON:
    """js.JSON の代わり。undefined（Pythonから見ると None）には、undefined を返す。"""

    @staticmethod
    def stringify(value):
        if value is None:
            return None
        return "null" if value is JS_NULL else json.dumps(value)


class FakeConsole:
    def __init__(self) -> None:
        self.lines = []

    def log(self, text):
        self.lines.append(text)


class FakeJs:
    """js のモジュールの代わり。window に置いた値を、属性として持つ。置いていない名前は AttributeError になる。"""

    def __init__(self, **window) -> None:
        self.JSON = FakeJSON()
        self.console = FakeConsole()
        for name, value in window.items():
            setattr(self, name, value)


def test_web_bridge_reads_ticks_and_warmup():
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 660, "warmup_ticks": 60}))
    assert probe == web_bridge.Probe(ticks=660, warmup_ticks=60)


def test_web_bridge_warmup_defaults_to_zero():
    assert web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120})) == web_bridge.Probe(ticks=120, warmup_ticks=0)


def test_web_bridge_no_value_means_normal_start():
    # 出荷するHTMLをそのまま開いたとき。window に値が無い。
    assert web_bridge.read_probe(FakeJs()) is None


def test_web_bridge_undefined_and_null_mean_normal_start():
    assert web_bridge.read_probe(FakeJs(CP_PROBE=None)) is None
    assert web_bridge.read_probe(FakeJs(CP_PROBE=JS_NULL)) is None


@pytest.mark.parametrize(
    "value",
    [
        [600],
        "600",
        600,
        {},
        {"ticks": "600"},
        {"ticks": 600.0},
        {"ticks": True},
        {"ticks": 0},
        {"ticks": -5},
        {"ticks": 600, "warmup_ticks": 600},
        {"ticks": 600, "warmup_ticks": -1},
        {"ticks": 600, "warmup_ticks": 1.5},
        {"ticks": 600, "frames": 300},
    ],
)
def test_web_bridge_wrong_shape_is_an_error(value):
    # 黙って普通に起動しない。煙テストが完了の合図を待ち続けるため。
    with pytest.raises(ValueError):
        web_bridge.read_probe(FakeJs(CP_PROBE=value))


# --- 台本と、入力の跡の件数の上限 ---
SCRIPT = {"segments": [{"ticks": 3, "steer_analog": 0.5, "held": ["shift_up"]}, {"ticks": 2, "throttle_digital": 1}]}


def test_web_bridge_script_and_trace_max_default_to_none_and_zero():
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120}))
    assert probe.script is None and probe.trace_max == 0


def test_web_bridge_reads_the_script_and_the_trace_limit():
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, "script": SCRIPT, "trace_max": 400}))
    assert (probe.ticks, probe.warmup_ticks, probe.trace_max) == (120, 0, 400)
    assert probe.script.total_ticks == 5
    assert probe.script.frame_at(0) == InputFrame(steer_analog=0.5, held=frozenset({"shift_up"}), pressed=frozenset({"shift_up"}))
    assert probe.script.frame_at(3) == InputFrame(throttle_digital=1)
    assert probe.script.frame_at(5) == NEUTRAL


def test_web_bridge_null_script_means_no_script():
    # JSONの null は、Pythonでは None で届く。入力アダプタから読む。
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, "script": None, "trace_max": 5}))
    assert probe.script is None and probe.trace_max == 5


def test_web_bridge_script_with_whole_analog_values_arrives_as_integers():
    # JavaScriptを通ると、1.0 と -1.0 は整数になる。型を厳しく見ると、ブラウザ版でだけ落ちる。
    script = {"segments": [{"ticks": 2, "steer_analog": -1, "throttle_analog": 1}]}
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 10, "script": script}))
    assert probe.script.frame_at(0) == InputFrame(steer_analog=-1.0, throttle_analog=1.0)


@pytest.mark.parametrize(
    "extra",
    [
        {"trace_max": -1},
        {"trace_max": 1.5},
        {"trace_max": True},
        {"trace_max": "400"},
        {"trace_max": None},
        {"script": []},
        {"script": "segments"},
        {"script": {}},
        {"script": {"segments": []}},
        {"script": {"segments": [{"ticks": 0}]}},
        {"script": {"segments": [{"ticks": 1, "pressed": ["up"]}]}},
        {"script": {"segments": [{"ticks": 1, "steer_analog": 2}]}},
        {"script": {"segments": [{"ticks": 1}], "loop": True}},
    ],
)
def test_web_bridge_wrong_script_or_trace_limit_is_an_error(extra):
    with pytest.raises(ValueError):
        web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, **extra}))


# --- 開始の指定 ---
START = {
    "car": "kazane", "track": "test_loop",
    "options": {
        "assist": False, "analog": [1, 2, 3, 4, 5, 1, 2, 3], "digital": [5, 4, 3, 2, 1, 5, 4, 3], "pedals": "r_stick", "transmission": "MT", "setup": [1, 2, 4, 5, 3, 1],
    },
}


def test_web_bridge_reads_the_start_and_defaults_to_none():
    probe = web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, "start": START}))
    assert type(probe.start) is StartSpec and probe.start.as_value() == START
    assert web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120})).start is None  # 省けば、タイトルから始まる（世界は無い。走行へは、画面の操作で進む）
    assert web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, "start": None})).start is None  # null は「無い」と読む


@pytest.mark.parametrize("start", [
    {}, [], "kazane", 1, {**START, "seed": 0}, {"car": "kazane", "track": "test_loop"}, {**START, "options": {**START["options"], "pedals": "TRIGGER"}},
    {**START, "options": {**START["options"], "analog": [1, 2, 3]}}, {**START, "options": {**START["options"], "assist": 1}},
    {**START, "options": {key: value for key, value in START["options"].items() if key != "transmission"}},  # 変速の方式の無い、前の形
    {**START, "options": {key: value for key, value in START["options"].items() if key != "setup"}},  # セッティングの段階の無い、前の形
])
def test_web_bridge_wrong_start_is_an_error_that_names_it(start):
    # 黙って、省いたことにしない（タイトルのまま、世界が無いまま回る）。
    with pytest.raises(ValueError, match="CP_PROBE.start"):
        web_bridge.read_probe(FakeJs(CP_PROBE={"ticks": 120, "start": start}))


def test_web_bridge_tick_mark_is_put_on_the_window():
    js = FakeJs()
    assert not hasattr(js, web_bridge.TICK_NAME)
    for ticks in (1, 2, 120):
        web_bridge.mark_tick(js, ticks)
        assert getattr(js, web_bridge.TICK_NAME) == ticks
    assert web_bridge.TICK_NAME == "CP_PROBE_TICK"


def test_web_bridge_probe_keys_are_the_five_documented_ones():
    assert web_bridge.PROBE_KEYS == ("ticks", "warmup_ticks", "script", "trace_max", "start")


def test_web_bridge_desktop_has_no_js():
    assert web_bridge.browser_js("linux") is None
    assert web_bridge.browser_js(sys.platform) is None  # テストはデスクトップ版のPythonで回る
    assert web_bridge.read_probe(None) is None


def test_web_bridge_browser_js_returns_the_js_module_on_the_web(monkeypatch):
    fake = FakeJs()
    monkeypatch.setitem(sys.modules, "js", fake)
    assert web_bridge.browser_js(web_bridge.WEB_PLATFORM) is fake
    assert web_bridge.browser_js("linux") is None


def test_web_bridge_emits_one_result_line_then_the_done_mark():
    js = FakeJs()
    result = {"ticks": 660, "sim": {"tick": 660}, "perf": {"updates_per_s": 60.0}}
    web_bridge.emit_result(js, result)
    assert len(js.console.lines) == 2
    head, _, body = js.console.lines[0].partition(" ")
    assert head == web_bridge.RESULT_MARK
    assert json.loads(body) == result
    assert js.console.lines[1] == web_bridge.DONE_MARK


# --- ページを開いてからの時間（debug の PAGE） ---
class FakePerformance:
    """js.performance の代わり。now() は、ページを開いてからのミリ秒を返す。"""

    def __init__(self, value) -> None:
        self.value, self.reads = value, 0

    def now(self):
        self.reads += 1
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def test_web_bridge_page_time_is_the_browser_clock_in_seconds():
    performance = FakePerformance(4479.6)
    assert web_bridge.page_elapsed_s(FakeJs(performance=performance)) == pytest.approx(4.4796)
    assert performance.reads == 1  # 時計は、1度だけ読む
    assert web_bridge.page_elapsed_s(FakeJs(performance=FakePerformance(0))) == 0.0
    assert web_bridge.page_elapsed_s(FakeJs(performance=FakePerformance(1500))) == 1.5  # JavaScriptを通った整数も、受ける


def test_web_bridge_page_time_is_not_measured_on_the_desktop():
    assert web_bridge.page_elapsed_s(None) is None


@pytest.mark.parametrize("value", [RuntimeError("no clock"), "soon", None, float("nan"), -5.0, JS_NULL])
def test_web_bridge_page_time_that_cannot_be_read_is_not_measured_and_does_not_stop_the_start(value):
    # 時計が無い、数にならない、負。どれも「測れていない」。起動を、表示のための値で止めない。
    assert web_bridge.page_elapsed_s(FakeJs(performance=FakePerformance(value))) is None
    assert web_bridge.page_elapsed_s(FakeJs()) is None  # performance そのものが無い


# --- タブが隠れた合図 ---
class FakeTarget:
    """document か window の代わり。渡された合図の関数を覚え、投げる。"""

    def __init__(self) -> None:
        self.hidden = False
        self.listeners = {}

    def addEventListener(self, name, listener) -> None:  # noqa: N802 - ブラウザの口と同じ名
        self.listeners.setdefault(name, []).append(listener)

    def dispatch(self, name) -> None:
        for listener in self.listeners.get(name, []):
            listener(object())


class FakeProxy:
    """pyodide.ffi.create_proxy の代わり。持ち続けている間だけ、呼べる。"""

    def __init__(self, function) -> None:
        self.function = function

    def __call__(self, event) -> None:
        self.function(event)


class Browser:
    """偽の js と、タブの合図の控えと、画面の状態。音を止めた回数を数える。"""

    def __init__(self, monkeypatch, start=None) -> None:
        monkeypatch.setitem(sys.modules, "pyodide", types.ModuleType("pyodide"))
        ffi = types.ModuleType("pyodide.ffi")
        ffi.create_proxy = FakeProxy
        monkeypatch.setitem(sys.modules, "pyodide.ffi", ffi)
        self.document, self.window, self.stops = FakeTarget(), FakeTarget(), 0
        self.tab = web_bridge.HiddenTab(self.stop)
        self.tab.watch(FakeJs(document=self.document, window=self.window))
        self.flow = Flow(input_reference.load_data(), Settings(), "", start)

    def stop(self) -> None:
        self.stops += 1

    def hide(self) -> None:
        self.document.hidden = True
        self.document.dispatch("visibilitychange")

    def show(self) -> None:
        self.document.hidden = False
        self.document.dispatch("visibilitychange")

    def update(self, *pressed: str) -> str:
        """更新1回（アプリと同じ順）。pressed は、押した瞬間のボタン。返すのは、その後の画面の名。"""
        buttons = frozenset(pressed)
        self.flow.step(self.tab.frame_for(self.flow, InputFrame(held=buttons, pressed=buttons)))
        return self.flow.screen


def test_web_bridge_hiding_the_tab_stops_the_sound_inside_the_event(monkeypatch):
    browser = Browser(monkeypatch)
    assert {name: len(rows) for name, rows in browser.document.listeners.items()} == {"visibilitychange": 1}
    assert {name: len(rows) for name, rows in browser.window.listeners.items()} == {"pagehide": 1}
    assert all(isinstance(rows[0], FakeProxy) for target in (browser.document, browser.window) for rows in target.listeners.values())
    browser.hide()
    assert browser.stops == 1  # 更新を待たずに、その場で
    browser.show()
    assert browser.stops == 1  # 見えるようになった合図では、止めない
    browser.window.dispatch("pagehide")
    assert browser.stops == 2


def test_web_bridge_hiding_during_the_race_opens_the_pause_and_it_stays(monkeypatch):
    # 走行中に隠れて、戻った最初の更新で、決定を押していても、ポーズのまま（押した瞬間を、空にする）。その後の決定は、効く。
    browser = Browser(monkeypatch, input_reference.tool_start())
    assert browser.update() == "race" and browser.flow.session.tick == 1
    browser.hide()
    browser.window.dispatch("pagehide")  # 2つの合図が続けて来ても、同じ
    browser.show()
    assert browser.update("confirm") == "pause" and browser.flow.session.tick == 1 and browser.flow.held_ticks == 1
    assert [browser.update() for _ in range(3)] == ["pause"] * 3 and browser.flow.session.tick == 1
    assert browser.update("confirm") == "race"
    assert browser.update() == "race" and browser.flow.session.tick == 2  # 旗は下りている


def test_web_bridge_hiding_on_a_menu_does_not_pause_the_next_race(monkeypatch):
    # タイトルで隠れて戻る。旗は、そこで下りる（下ろし忘れると、次の走行で、覚えの無いポーズが開く）。メニューの操作は、消えない。
    browser = Browser(monkeypatch)
    browser.hide()
    browser.show()
    assert browser.update("confirm") == "select" and browser.update("confirm") == "race"
    assert [browser.update() for _ in range(3)] == ["race"] * 3 and browser.flow.session.tick == 3


def test_web_bridge_hiding_during_the_pause_keeps_the_cursor(monkeypatch):
    browser = Browser(monkeypatch, input_reference.tool_start())
    browser.update("pause")
    browser.update("down")
    browser.update("down")
    before = browser.flow.view()[-1]
    assert before[0] == "pause" and before[1].cursor == "restart"
    browser.hide()
    browser.show()
    assert browser.update() == "pause" and browser.flow.view()[-1] == before


def test_web_bridge_frames_pass_unchanged_when_nothing_was_hidden(monkeypatch):
    browser, frame = Browser(monkeypatch, input_reference.tool_start()), InputFrame(steer_analog=0.5, held=frozenset({"view"}), pressed=frozenset({"view"}))
    assert browser.tab.frame_for(browser.flow, frame) is frame
    browser.hide()
    changed = browser.tab.frame_for(browser.flow, frame)
    assert changed == InputFrame(steer_analog=0.5, held=frozenset({"view"}))  # 空にするのは、押した瞬間だけ
    assert browser.tab.frame_for(browser.flow, frame) is frame


def test_web_bridge_desktop_has_no_signals():
    # デスクトップ版では、js が無い。何も受けず、Pyodideのモジュールも読み込まない。
    tab = web_bridge.HiddenTab(lambda: pytest.fail("音を止めた"))
    tab.watch(None)
    assert tab.frame_for(None, NEUTRAL) is NEUTRAL and "pyodide.ffi" not in sys.modules


def test_web_bridge_names_are_plain_ascii_words():
    # 名前は、道具（tools/web_smoke.py）がスクリプトと正規表現に、そのまま埋め込む。
    for name in (web_bridge.PROBE_NAME, web_bridge.RESULT_MARK, web_bridge.DONE_MARK, web_bridge.TICK_NAME):
        assert name.isascii() and name.replace("_", "").isalnum()
