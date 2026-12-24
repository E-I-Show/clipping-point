"""スワイプの舵。スマホで、走行中に、画面の左半分を横へなぞって、舵を切る。指を離すと、中央へ戻る（cp_app の中だけで使う）。

使うのは、Pyxelの画面上パッド（十字、ボタン、メニューの3枚の絵）が出ている端末だけ（出すかは、Pyxelが、起動の前に、指で触れる端末かで決める）。
ほかの端末と、デスクトップ版では、何もせず、いつも None を返す。アクセル、ブレーキ、変速、ポーズは、画面上パッドのボタンのまま。
このモジュールは js をimportしない（引数で受ける）。pyodide.ffi を読み込むのは watch() の中だけ（ブラウザ版でだけ通る）。

舵の値（Swipe。ブラウザに触れない）：
  触れた所を中心に、横へ動かした量 ÷ full_px を、−1〜1に切った値。左が正（入力フレームと同じ）。遊びと応答カーブは、入れない（操作補正に置く）
  full_px を超えて動かした分は、中心がついてくる。行き過ぎた指を戻し始めた瞬間から、舵も戻り始める（逆へ切るのが、遅れないように）
  指を離すと0。舵が中央へ戻る速さは、操作補正が決める（スティックを離したときと同じ）。離した後の release_ticks の間は、None でなく 0.0 を返す
  走行に入ったとき（ポーズを閉じたときも）、もう触れている指は、その時の所を中心に数え直す
触れてよい所：画面の左半分。メニューの絵の上は除く（ほかの指は、ボタンを押していてよい）。
舵の指は、そこで触れ始めて、まだ離れていない指のうち、いちばん後に触れた1本。端末を持つ手が、左端に触れたままでも、親指で切れる。舵の指を離すと、残りの指が、
その時の所を中心に引き継ぐ（いきなり切れない。引き継がないと、十字の絵の上に残った指が、十字キーとして届いて、いっぱいに切れる）。
走行していない間も、指の位置は控える（値は返さない）。メニューとポーズは、十字のまま操作する。

十字の絵は、左半分の中にある。Pyxelは、その上の指を、十字キーの押しとしても届ける。走行中に、舵の値を返している間は、入力アダプタが、十字キーと左右の
デジタル値を捨てる（cp_app/input_pyxel.py の read()）。離した直後にも0を返すのは、短く触れた押しを、Pyxelが、離した後に1回だけ届けるため。
絵の替わり：走行中は、十字の絵を隠し、同じ所に、横長のガイド（舵の量だけ、つまみが動く）を出す。描くのは、ページの要素（Pyxelの画面の外）。
ブラウザの動き（横へなぞると前のページへ戻る、下へ引くと読み直す、長押しで選ぶ）は、起きないようにする。
"""
from .input_web import is_empty_slot

SCREEN_ID = "pyxel-screen"  # Pyxelが作る、画面の全体の要素
CROSS_ID, MENU_ID = "pyxel-gamepad-cross", "pyxel-gamepad-menu"  # 画面上パッドの、十字と、メニュー（START、BACK）の絵
GUIDE_ID = "cp-steer-guide"  # 舵のガイド
GUIDE_TOP, GUIDE_HEIGHT = 0.35, 0.3  # ガイドの上端と高さ（十字の絵の高さに対する割合）
KNOB_PERCENT = 20  # つまみの幅（ガイドの幅に対する%）
KNOB_TRAVEL = (100 - KNOB_PERCENT) / 2 / KNOB_PERCENT * 100  # つまみが、中央から端まで動く量（つまみの幅に対する%）
TOUCH_EVENTS = ("touchstart", "touchmove", "touchend", "touchcancel")
# 色は、画面上パッドの絵と同じ2色。
GUIDE_STYLE = "position:absolute;box-sizing:border-box;border:2px solid #7696de;box-shadow:0 0 0 2px #2b335f,inset 0 0 0 2px #2b335f;border-radius:6px;pointer-events:none;"
KNOB_STYLE = f"position:absolute;box-sizing:border-box;left:{(100 - KNOB_PERCENT) / 2:g}%;top:12%;width:{KNOB_PERCENT}%;height:76%;background:#7696de;border-radius:3px;"
# 画面の全体に置く指定。スワイプで、ページが動かない、前のページへ戻らない、字や絵が選ばれない。
SCREEN_STYLES = (("touch-action", "none"), ("user-select", "none"), ("-webkit-user-select", "none"), ("-webkit-touch-callout", "none"))


class Swipe:
    """指1本の横の動きから、舵のアナログ値を作る。"""

    def __init__(self, full_px: float, release_ticks: int) -> None:
        self._full_px, self._release_ticks = full_px, release_ticks
        self.finger = None  # 舵の指の番号。触れていなければ None
        self._x = self._origin = 0.0  # 指の横の位置と、中心（ページの画素）
        self._left = 0  # 離した後に、0.0 を返す残り（tick）
        self._racing = False  # 前に value() を呼んだとき、走行中だったか

    def press(self, finger, x: float) -> None:
        """指が触れた。ここが中心になる。"""
        self.finger, self._x, self._origin = finger, x, x

    def move(self, x: float) -> None:
        """指が動いた。行き過ぎた分は、中心がついてくる。"""
        self._x = x
        self._origin = min(max(self._origin, x - self._full_px), x + self._full_px)

    def release(self) -> None:
        """指が離れた。"""
        self.finger, self._left = None, self._release_ticks

    def value(self, racing: bool):
        """このtickの、舵の値（−1〜1。左が正）。舵に使わないtickは None。1 tickに1度だけ呼ぶ。"""
        entered, self._racing = racing and not self._racing, racing
        if not racing:
            self._left = 0
            return None
        if self.finger is not None:
            if entered:
                self._origin = self._x
            return (self._origin - self._x) / self._full_px
        if self._left > 0:
            self._left -= 1
            return 0.0
        return None


class TouchSteer:
    """スワイプの舵の口。watch() を起動時に1度、read() を1 tickに1度だけ呼ぶ。"""

    def __init__(self, js, entry: dict) -> None:
        """js は、ブラウザの機能（デスクトップ版では None）。entry は、定義データの表 assists の項目の touch。"""
        self._js = js
        self._swipe = Swipe(entry["full_px"], entry["release_ticks"])
        self._cross = self._menu = self._guide = self._knob = None  # 画面の要素。画面上パッドが無ければ None
        self._proxies = ()  # ブラウザへ渡した関数の包み。持ち続ける（消えると、呼ばれなくなる）
        self._observer = None  # 十字の絵の大きさの見張り。持ち続ける
        self._fingers = []  # 舵に使ってよい所で触れ始めて、まだ離れていない指の番号。触れた順
        self._shown = None  # ガイドを出しているか（None は、まだ決めていない）
        self._drawn = None  # つまみに描いてある、舵の値
        self.swipe_ticks = 0  # 舵の値を返した回数。検証が見る

    def watch(self) -> None:
        """指の動きを受け始める。画面上パッドが出ていなければ（デスクトップ版、PCのブラウザ）、何もしない。"""
        if self._js is None:
            return
        document, window = self._js.document, self._js.window
        cross, menu, screen = (document.getElementById(name) for name in (CROSS_ID, MENU_ID, SCREEN_ID))
        if any(is_empty_slot(element) for element in (cross, menu, screen)):
            return
        from pyodide.ffi import create_proxy, to_js  # Pyodideが用意するモジュール。デスクトップ版には無い

        self._cross, self._menu = cross, menu
        self._guide, self._knob = document.createElement("div"), document.createElement("div")
        self._guide.id = GUIDE_ID
        self._guide.style.cssText, self._knob.style.cssText = GUIDE_STYLE, KNOB_STYLE
        self._guide.appendChild(self._knob)
        screen.appendChild(self._guide)
        for name, value in SCREEN_STYLES:
            screen.style.setProperty(name, value)
        document.documentElement.style.setProperty("overscroll-behavior", "none")
        on_touch, on_leave, on_resize = self._proxies = tuple(create_proxy(function) for function in (self._on_touch, self._on_leave, self._on_resize))
        options = to_js({"passive": False}, dict_converter=self._js.Object.fromEntries)  # preventDefault を効かせる
        for name in TOUCH_EVENTS:
            document.addEventListener(name, on_touch, options)
        # 離した合図が来ないまま、ページを離れることがある。舵が切れたまま残らないように、離したとみなす。
        window.addEventListener("blur", on_leave)
        window.addEventListener("pagehide", on_leave)
        document.addEventListener("visibilitychange", on_leave)
        # ガイドを置き直す合図。画面の大きさだけでは足りない：十字の絵は、読み込まれるまで大きさが決まらず（走行から始まる形で開くと、ガイドを出すほうが
        # 先になる）、画面を回したときも、Pyxelが、合図の100 ms後に大きさを直す。絵の大きさそのものを見張る。
        window.addEventListener("resize", on_resize)
        self._observer = self._js.ResizeObserver.new(on_resize)
        self._observer.observe(cross)
        self._show(False)

    # --- ブラウザの合図 ---
    def _on_touch(self, event) -> None:
        swipe, here = self._swipe, {touch.identifier: float(touch.clientX) for touch in _each(event.touches)}
        self._fingers = [finger for finger in self._fingers if finger in here]  # 離した合図を取りこぼしても、いない指は、離れたとみなす
        if event.type == "touchstart":
            self._fingers += [touch.identifier for touch in _each(event.changedTouches) if self._can_steer(touch.clientX, touch.clientY)]
        finger = self._fingers[-1] if self._fingers else None  # いちばん後に触れた指
        if finger is None:
            self._let_go()
            return
        if finger == swipe.finger:
            swipe.move(here[finger])
        else:
            swipe.press(finger, here[finger])  # 新しい指か、残っていた指。どちらも、いまの所が中心
        if event.cancelable:
            event.preventDefault()

    def _on_leave(self, _event) -> None:
        self._fingers = []
        self._let_go()

    def _let_go(self) -> None:
        if self._swipe.finger is not None:
            self._swipe.release()

    def _on_resize(self, *_event) -> None:
        self._shown = None  # 画面か、十字の絵の大きさが変わった。次の read() で、置き直す

    def _can_steer(self, x: float, y: float) -> bool:
        """舵の指として受ける所か。画面の左半分で、メニューの絵の外。"""
        if x >= self._js.window.innerWidth / 2:
            return False
        menu = self._menu.getBoundingClientRect()
        return not (menu.left <= x <= menu.right and menu.top <= y <= menu.bottom)

    # --- 毎tick ---
    def read(self, racing: bool):
        """このtickの、舵の値（−1〜1。左が正）。舵に使わないtickと、画面上パッドが無い端末では None。racing は、走行の画面か。"""
        if self._cross is None:
            return None
        if self._shown is not racing:
            self._show(racing)
        value = self._swipe.value(racing)
        if value is not None:
            self.swipe_ticks += 1
        drawn = value or 0.0
        if drawn != self._drawn:
            self._drawn = drawn
            self._knob.style.transform = f"translateX({0.0 - drawn * KNOB_TRAVEL:.0f}%)"  # 舵は左が正、画面は右が正
        return value

    def _show(self, racing: bool) -> None:
        """走行中は、十字の絵を隠して、同じ所にガイドを出す。ほかの画面は、その逆。"""
        self._shown = racing
        style, cross = self._guide.style, self._cross.getBoundingClientRect()  # 絵を隠しても、大きさは変わらない
        style.left, style.top = f"{cross.left:.0f}px", f"{cross.top + cross.height * GUIDE_TOP:.0f}px"
        style.width, style.height = f"{cross.width:.0f}px", f"{cross.height * GUIDE_HEIGHT:.0f}px"
        style.visibility = "visible" if racing else "hidden"
        self._cross.style.visibility = "hidden" if racing else "visible"


def _each(touches):
    """JavaScriptの TouchList を、頭から順に渡す。"""
    return (touches.item(index) for index in range(touches.length))
