"""スワイプの舵（cp_app.input_touch）のテスト。偽の画面と、偽の指の出来事を渡す。pyxel も js も使わない。

前半は、指1本の動きから舵の値を作る所（Swipe）。後半は、ブラウザの合図の受け方、十字の絵とガイドの替わり、画面上パッドの無い端末。
本物の指の出来事で、アプリの全部を通すのは、道具 web-smoke の筋書き swipe（スマホの形で開いたヘッドレスのブラウザ）。実機の指は、人の試走で見る。
"""
import sys
import types

import pytest

import input_reference
from cp_app import input_touch
from cp_app.input_touch import CROSS_ID, GUIDE_ID, MENU_ID, SCREEN_ID, Swipe, TouchSteer
from cp_core import controls

TOUCH = input_reference.load_data().entry("assists", controls.DEFAULT_SET)["touch"]
FULL, AFTER = 70.0, 3  # 舵がいっぱいになる動き（画素）と、離した後に0を返す長さ（tick）
CROSS_BOX, MENU_BOX = (8.0, 202.0, 169.0, 169.0), (338.0, 338.0, 169.0, 48.0)  # 844×390 のときの、絵の置き場所（左、上、幅、高さ）
WIDTH = 844


def test_input_touch_shipped_values_are_the_ones_the_tests_use():
    assert TOUCH == {"full_px": FULL, "release_ticks": AFTER}


# --- 指の動きから、舵の値 ---
@pytest.fixture
def swipe() -> Swipe:
    made = Swipe(FULL, AFTER)
    assert made.value(True) is None  # 触れていなければ、None（スティックや、十字キーの舵のまま）
    return made


def test_input_touch_value_is_the_distance_from_where_the_finger_landed(swipe):
    # 触れた所が中心。右へ動かすと負（左が正）。動かしただけ切れ、full_px でいっぱい。縦の動きは、見ない（受け取らない）。
    swipe.press(7, 100.0)
    assert swipe.value(True) == 0.0
    for x, value in ((117.5, -0.25), (135.0, -0.5), (170.0, -1.0), (100.0, 0.0), (65.0, 0.5), (30.0, 1.0)):
        swipe.move(x)
        assert swipe.value(True) == pytest.approx(value), x


def test_input_touch_going_too_far_moves_the_center_along(swipe):
    # いっぱいを超えて動かした指を、戻し始めた瞬間から、舵も戻る。中心が動かないと、行き過ぎた分だけ、何も起きない（逆へ切るのが遅れる）。
    swipe.press(1, 100.0)
    swipe.move(300.0)
    assert swipe.value(True) == pytest.approx(-1.0)
    swipe.move(293.0)
    assert swipe.value(True) == pytest.approx(-0.9)
    swipe.move(230.0)  # 中心
    assert swipe.value(True) == pytest.approx(0.0)
    swipe.move(-500.0)
    assert swipe.value(True) == pytest.approx(1.0)
    swipe.move(-465.0)
    assert swipe.value(True) == pytest.approx(0.5)


def test_input_touch_letting_go_centers_and_keeps_zero_for_a_moment(swipe):
    # 離すと0。None に戻るのは、AFTER の後（Pyxelが、短く触れた押しを、離した後に1回だけ届けるので、その間も、十字キーを捨てさせる）。
    swipe.press(1, 100.0)
    swipe.move(150.0)
    assert swipe.value(True) != 0.0
    swipe.release()
    assert [swipe.value(True) for _ in range(AFTER + 2)] == [0.0] * AFTER + [None, None]
    # 1 tickも見ないうちに離した指でも、同じ。
    swipe.press(2, 40.0)
    swipe.release()
    assert [swipe.value(True) for _ in range(AFTER + 1)] == [0.0] * AFTER + [None]
    # 離した後の間に、また触れれば、その指の値。
    swipe.press(3, 200.0)
    swipe.release()
    swipe.press(4, 60.0)
    swipe.move(25.0)
    assert swipe.value(True) == pytest.approx(0.5)


def test_input_touch_is_silent_outside_the_race_and_starts_from_the_finger_when_the_race_begins(swipe):
    # メニューとポーズでは、なぞっても None（十字のまま）。触れたまま走行に入ったら、その時の指の所が中心。いきなり切れない。
    swipe.press(1, 100.0)
    swipe.move(150.0)
    assert swipe.value(False) is None and swipe.value(False) is None
    assert swipe.value(True) == 0.0
    swipe.move(185.0)
    assert swipe.value(True) == pytest.approx(-0.5)
    assert swipe.value(False) is None and swipe.value(True) == 0.0  # ポーズを挟んでも、同じ
    # 離した後の0は、画面が替わったら、残さない（十字の押しを、メニューで捨てない）。
    swipe.release()
    assert swipe.value(True) == 0.0 and swipe.value(False) is None and swipe.value(True) is None


# --- 偽の画面と、指の出来事 ---
class FakeStyle:
    def __init__(self) -> None:
        self.cssText = self.visibility = self.transform = self.left = self.top = self.width = self.height = ""
        self.given = {}

    def setProperty(self, name, value) -> None:  # noqa: N802 - ブラウザの口と同じ名
        self.given[name] = value


class FakeTarget:
    """合図を受けられる物（document、window、要素）。渡された関数と、受け方の指定を覚える。"""

    def __init__(self) -> None:
        self.listeners = {}

    def addEventListener(self, name, listener, options=None) -> None:  # noqa: N802
        self.listeners.setdefault(name, []).append((listener, options))

    def dispatch(self, name, event=None) -> None:
        for listener, _ in self.listeners.get(name, []):
            listener(event)


class FakeElement(FakeTarget):
    def __init__(self, box=(0.0, 0.0, 0.0, 0.0)) -> None:
        super().__init__()
        self.style, self.children, self.id = FakeStyle(), [], ""
        self.box = box

    def appendChild(self, child) -> None:  # noqa: N802
        self.children.append(child)

    def getBoundingClientRect(self):  # noqa: N802
        left, top, width, height = self.box
        return types.SimpleNamespace(left=left, top=top, width=width, height=height, right=left + width, bottom=top + height)


class FakeTouches:
    """TouchList の代わり。番号で引く（Pythonの並びではない）。"""

    def __init__(self, touches) -> None:
        self._touches, self.length = list(touches), len(touches)

    def item(self, index: int):
        return self._touches[index]


class JsNull:
    """ブラウザ版のPythonで見える、JavaScriptの null。"""


class Phone:
    """偽の、画面上パッドのあるページ。fingers は、触れている指 {番号: (x, y)}。"""

    def __init__(self, monkeypatch, pad: bool = True) -> None:
        monkeypatch.setitem(sys.modules, "pyodide", types.ModuleType("pyodide"))
        ffi = types.ModuleType("pyodide.ffi")
        ffi.create_proxy = lambda function: function
        ffi.to_js = lambda value, dict_converter: dict_converter(value.items())
        monkeypatch.setitem(sys.modules, "pyodide.ffi", ffi)
        self.document, self.window = FakeTarget(), FakeTarget()
        self.screen, self.cross, self.menu = FakeElement(), FakeElement(CROSS_BOX), FakeElement(MENU_BOX)
        elements = {SCREEN_ID: self.screen, CROSS_ID: self.cross, MENU_ID: self.menu} if pad else {SCREEN_ID: self.screen}
        self.document.getElementById = lambda name: elements.get(name, JsNull())
        self.document.createElement = lambda kind: FakeElement()
        self.document.documentElement = FakeElement()
        self.window.innerWidth = WIDTH
        self.fingers, self.prevented = {}, 0
        self.size_watchers = []  # 大きさの見張り [(見る要素, 呼ぶ関数)]
        js = types.SimpleNamespace(
            document=self.document, window=self.window, Object=types.SimpleNamespace(fromEntries=lambda pairs: ("options", dict(pairs))),
            ResizeObserver=types.SimpleNamespace(new=lambda callback: types.SimpleNamespace(observe=lambda element: self.size_watchers.append((element, callback)))),
        )
        self.steer = TouchSteer(js, TOUCH)
        self.steer.watch()

    def _send(self, name: str, changed, cancelable: bool = True) -> None:
        def touches(numbers) -> FakeTouches:
            return FakeTouches([types.SimpleNamespace(identifier=number, clientX=self.fingers[number][0], clientY=self.fingers[number][1]) for number in numbers])

        def prevent() -> None:
            assert cancelable, "取り消せない出来事で preventDefault を呼んだ（ブラウザが警告を出す）"
            self.prevented += 1

        gone = [number for number in changed if number not in self.fingers]
        self.document.dispatch(name, types.SimpleNamespace(
            type=name, touches=touches(self.fingers), changedTouches=FakeTouches([types.SimpleNamespace(identifier=number, clientX=0.0, clientY=0.0) for number in gone]) if gone else touches(changed),
            cancelable=cancelable, preventDefault=prevent,
        ))

    def press(self, number: int, x: float, y: float = 150.0) -> None:
        self.fingers[number] = (x, y)
        self._send("touchstart", [number])

    def move(self, number: int, x: float, cancelable: bool = True) -> None:
        self.fingers[number] = (x, self.fingers[number][1])
        self._send("touchmove", [number], cancelable)

    def lift(self, number: int, name: str = "touchend") -> None:
        del self.fingers[number]
        self._send(name, [number])

    def resize_cross(self, box: tuple) -> None:
        """十字の絵の大きさが変わった。見張りへ、並びと見張り自身の2つを渡して知らせる（ブラウザの ResizeObserver と同じ）。"""
        self.cross.box = box
        for element, callback in self.size_watchers:
            if element is self.cross:
                callback([], None)

    @property
    def guide(self) -> FakeElement:
        return self.screen.children[0]

    def knob(self) -> str:
        return self.guide.children[0].style.transform


@pytest.fixture
def phone(monkeypatch) -> Phone:
    return Phone(monkeypatch)


@pytest.fixture
def racing(phone) -> Phone:
    """走行に入った後（1 tick読んだ後）。入る時に触れていた指だけは、その時の所が中心になる（前半のテスト）。"""
    assert phone.steer.read(True) is None
    return phone


def test_input_touch_steers_with_the_left_half_while_the_other_hand_holds_a_button(racing):
    phone = racing
    phone.press(1, 751.0, 337.0)  # Aのボタン。右半分なので、舵ではない
    assert phone.steer.read(True) is None
    phone.press(2, 100.0)
    phone.move(2, 135.0)
    assert phone.steer.read(True) == pytest.approx(-0.5)
    phone.move(1, 300.0)  # 別の指の出来事では、変わらない。右半分で触れ始めた指は、左へ滑ってきても、舵にならない
    assert phone.steer.read(True) == pytest.approx(-0.5)
    phone.lift(2)
    assert [phone.steer.read(True) for _ in range(AFTER + 1)] == [0.0] * AFTER + [None]
    assert phone.steer.swipe_ticks == 2 + AFTER  # None を返したtickは、数えない


def test_input_touch_the_newest_finger_steers_and_the_one_left_behind_takes_over_from_where_it_is(racing):
    phone = racing
    phone.press(1, 5.0)  # 端末を持つ手が、左端に触れている
    phone.press(2, 100.0)  # 後から触れた親指で切れる
    phone.move(2, 135.0)
    phone.move(1, 40.0)  # 持つ手の指が動いても、変わらない
    assert phone.steer.read(True) == pytest.approx(-0.5)
    # 親指を離すと、残った指の、いまの所が中心。いきなり切れない。残っている間は、None にならない（十字の絵の上なら、十字キーとして届いてしまう）。
    phone.lift(2)
    assert [phone.steer.read(True) for _ in range(AFTER + 5)] == [0.0] * (AFTER + 5)
    phone.press(3, 200.0)  # また親指で切る
    phone.move(3, 165.0)
    assert phone.steer.read(True) == pytest.approx(0.5)
    phone.lift(1)  # 持つ手のほうが先に離れても、変わらない
    assert phone.steer.read(True) == pytest.approx(0.5)
    phone.lift(3)
    assert [phone.steer.read(True) for _ in range(AFTER + 1)] == [0.0] * AFTER + [None]
    # 残った指も、なぞれば切れる。
    phone.press(4, 100.0)
    phone.press(5, 200.0)
    phone.lift(5)
    phone.move(4, 65.0)
    assert phone.steer.read(True) == pytest.approx(0.5)


@pytest.mark.parametrize("name", ["touchend", "touchcancel"])
def test_input_touch_both_ways_of_ending_a_touch_let_go(racing, name):
    phone = racing
    phone.press(5, 100.0)
    phone.move(5, 170.0)
    assert phone.steer.read(True) == pytest.approx(-1.0)
    phone.lift(5, name)
    assert phone.steer.read(True) == 0.0


def test_input_touch_a_lost_end_is_noticed_with_the_next_event_and_when_the_page_goes_away(racing):
    phone = racing
    # 離した合図が来なくても、次の出来事に、その指がいなければ、離したとみなす。ページを離れる合図でも。
    phone.press(5, 100.0)
    phone.move(5, 170.0)
    del phone.fingers[5]
    phone.press(6, 600.0)
    assert phone.steer.read(True) == 0.0
    for target, name in ((phone.window, "blur"), (phone.window, "pagehide"), (phone.document, "visibilitychange")):
        phone.press(7, 100.0)
        phone.move(7, 30.0)
        assert phone.steer.read(True) == pytest.approx(1.0)
        target.dispatch(name)
        assert phone.steer.read(True) == 0.0, name
        phone.lift(7)
    phone.window.dispatch("blur")  # 触れていなければ、何も起きない
    assert [phone.steer.read(True) for _ in range(AFTER)][-1] is None


@pytest.mark.parametrize("x, y, steers", [
    (0.0, 0.0, True), (421.9, 100.0, True), (422.0, 100.0, False), (800.0, 100.0, False),  # 左半分だけ（844 の半分は 422）
    (60.0, 290.0, True),  # 十字の絵の上
    (400.0, 360.0, False), (400.0, 337.0, True), (337.0, 360.0, True),  # メニューの絵（BACK）の上だけは、除く
])
def test_input_touch_where_a_finger_can_steer(phone, x, y, steers):
    phone.press(1, x, y)
    phone.move(1, x + 35.0)
    assert (phone.steer.read(True) is not None) is steers
    assert (phone.prevented > 0) is steers  # 舵の指だけ、ブラウザの動きを止める（ボタンの指は、Pyxelが止める）


def test_input_touch_does_not_prevent_an_event_that_cannot_be_cancelled(racing):
    phone = racing
    phone.press(1, 100.0)
    before = phone.prevented
    phone.move(1, 135.0, cancelable=False)
    assert phone.prevented == before and phone.steer.read(True) == pytest.approx(-0.5)


def test_input_touch_listens_so_that_the_page_can_be_stopped(phone):
    # preventDefault が効く受け方（passive でない）。横へなぞっても、前のページへ戻らない、字や絵が選ばれない指定。
    for name in ("touchstart", "touchmove", "touchend", "touchcancel"):
        assert [options for _, options in phone.document.listeners[name]] == [("options", {"passive": False})], name
    assert phone.screen.style.given == {"touch-action": "none", "user-select": "none", "-webkit-user-select": "none", "-webkit-touch-callout": "none"}
    assert phone.document.documentElement.style.given == {"overscroll-behavior": "none"}


# --- 十字の絵と、ガイド ---
def test_input_touch_the_guide_replaces_the_cross_only_during_the_race(phone):
    def shown() -> tuple:
        return phone.cross.style.visibility, phone.guide.style.visibility

    assert phone.guide.id == GUIDE_ID and shown() == ("visible", "hidden") and "pointer-events:none" in phone.guide.style.cssText
    phone.steer.read(False)
    assert shown() == ("visible", "hidden")
    phone.steer.read(True)
    assert shown() == ("hidden", "visible")
    # 十字の絵と、左端と幅が同じ。縦は、真ん中の3割。
    assert (phone.guide.style.left, phone.guide.style.top, phone.guide.style.width, phone.guide.style.height) == ("8px", "261px", "169px", "51px")
    phone.steer.read(False)
    assert shown() == ("visible", "hidden")


def test_input_touch_the_guide_is_placed_again_when_the_picture_changes_its_size_or_the_phone_turns(phone):
    def placed() -> tuple:
        phone.steer.read(True)
        return phone.guide.style.left, phone.guide.style.top, phone.guide.style.width

    assert placed() == ("8px", "261px", "169px")
    phone.cross.box = (4.0, 500.0, 169.0, 169.0)
    assert placed() == ("8px", "261px", "169px")  # 毎tickは、測らない
    # 画面を回した順のとおり：まず画面の合図で、絵の置き場所だけが変わり、少し後に、Pyxelが絵の大きさを直す（合図は、絵の大きさの見張りだけ）。
    phone.window.dispatch("resize")
    assert placed() == ("4px", "559px", "169px")
    phone.resize_cross((4.0, 633.0, 200.0, 200.0))
    assert placed() == ("4px", "703px", "200px")


def test_input_touch_the_knob_follows_the_steering(phone):
    # つまみは、指と同じ向き（右へ動かすと右）。端で、ガイドの端に着く（つまみの幅の200%。ガイドの幅の40%）。
    phone.steer.read(True)
    assert phone.knob() == "translateX(0%)"
    phone.press(1, 100.0)
    for x, want in ((135.0, 100), (400.0, 200), (365.0, 100), (295.0, -100)):  # 400 で行き過ぎて、中心は 330
        phone.move(1, x)
        phone.steer.read(True)
        assert phone.knob() == f"translateX({want}%)", x
    phone.lift(1)
    phone.steer.read(True)
    assert phone.knob() == "translateX(0%)"
    assert input_touch.KNOB_TRAVEL * input_touch.KNOB_PERCENT / 100 == (100 - input_touch.KNOB_PERCENT) / 2


# --- 画面上パッドの無い端末 ---
def test_input_touch_does_nothing_without_the_pad_or_the_browser(monkeypatch):
    # PCのブラウザ（画面上パッドが出ない）と、デスクトップ版（js が無い）。合図も受けず、要素も足さない。
    computer = Phone(monkeypatch, pad=False)
    assert computer.steer.read(True) is None and computer.steer.read(False) is None and computer.steer.swipe_ticks == 0
    assert computer.document.listeners == computer.window.listeners == {} and computer.screen.children == [] and computer.screen.style.given == {}
    monkeypatch.delitem(sys.modules, "pyodide.ffi")
    monkeypatch.delitem(sys.modules, "pyodide")
    desktop = TouchSteer(None, TOUCH)
    desktop.watch()
    assert desktop.read(True) is None and "pyodide.ffi" not in sys.modules
