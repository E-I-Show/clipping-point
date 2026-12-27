"""ブラウザ連携。外から渡された値を読む所と、結果をコンソールへ出す所。

ブラウザの機能（js のモジュール）は引数で受ける。テストから偽の実装を渡して確かめるため。
このモジュールは pyxel を読み込まない。js を読み込むのは browser_js() の中、pyodide.ffi を読み込むのは HiddenTab.watch() の中だけ（どちらも、ブラウザ版でだけ通る）。

外から渡す値（ブラウザ版の煙テストが、ページを開く前に差し込むスクリプトで置く）：
  window.CP_PROBE = {ticks: 660, warmup_ticks: 60, script: {…}, trace_max: 400, start: {…}}
    ticks         回すtick数。この数の更新の後に、結果の1行と完了の合図をコンソールへ出す
    start         開始の指定（車、コース、走らせ方。辞書。形は cp_core/options.py）。省くか null なら、タイトルから始まる
                  （世界は無い。走行へは、画面の操作で進む）
    warmup_ticks  慣らし。頭の、処理時間と回数の線の判定に入れないtick数（省けば0）
    script        台本（辞書。形は cp_core/input_script.py）。省くか null なら、入力アダプタから読む
    trace_max     入力の跡を取る件数の上限（0以上の整数。省けば0）。1以上なら、入力の跡を取り、
                  更新のたびに window.CP_PROBE_TICK へ、回した更新の数を置く（偽のコントローラーが、これを見て予定を進める）
値が無ければ None を返し、アプリは普通に起動する。出荷するHTMLは、この値を自分では置かない。
値の形が違えば ValueError。黙って普通に起動すると、煙テストが完了の合図を待ち続けるため。
ブラウザ版では、結果を出した後も終了しない（sys.exit と pyxel.quit を呼ぶと、メインループが止まり戻れない）。
ブラウザの時計（performance.now()。ページを開いてからの時間）を読む所（page_elapsed_s）も、ここに置く。開発用の表示 debug の PAGE に使う。

タブが隠れた合図（HiddenTab）。隠れると、画面の更新が呼ばれなくなり（世界は、ひとりでに止まる）、音だけが鳴り続ける（実測）。更新を待たずに、
合図の中で、音を止めて、旗を立てる。旗は、次の更新の頭で読んで下ろし、走行中ならポーズを開き、リプレイの再生中なら止める（戻っても、勝手に再開しない）。
音の出口（AudioContext）には触らない（止めると、戻った後に、再開の手順が要る）。
"""
import json
from dataclasses import dataclass, replace

from cp_core import input_script
from cp_core.options import StartSpec, start_from_value

WEB_PLATFORM = "emscripten"  # ブラウザ版の sys.platform
PROBE_NAME = "CP_PROBE"  # window に置く値の名前
PROBE_KEYS = ("ticks", "warmup_ticks", "script", "trace_max", "start")
TICK_NAME = "CP_PROBE_TICK"  # window に置く、tick の印の名前。値は、回した更新の数
RESULT_MARK = "CP_PROBE_RESULT"  # 結果の1行の頭。後ろにJSONが続く
DONE_MARK = "CP_PROBE_DONE"  # 完了の合図


@dataclass(frozen=True)
class Probe:
    """外から渡された、回すtick数などの指定。"""

    ticks: int
    warmup_ticks: int
    script: input_script.InputScript | None = None  # 台本。無ければ、入力アダプタから読む
    trace_max: int = 0  # 入力の跡を取る件数の上限。0なら取らない
    start: StartSpec | None = None  # 開始の指定（車、コース、走らせ方）。無ければ、タイトルから始まる


def browser_js(platform: str):
    """ブラウザ版なら js のモジュールを返す。デスクトップ版では None。"""
    if platform != WEB_PLATFORM:
        return None
    import js  # Pyodideが用意するモジュール。デスクトップ版には無い

    return js


def read_probe(js) -> Probe | None:
    """window.CP_PROBE を読む。js が None（デスクトップ版）か、値が無ければ None。形が違えば ValueError。"""
    if js is None:
        return None
    # 値はJSONの文字列にしてから受け取る。JavaScriptの値を、そのままPythonへ持ち込まない
    # （無い値は undefined、空の値は null で、Pyodideでは別々の物になる）。
    text = js.JSON.stringify(getattr(js, PROBE_NAME, None))
    if not isinstance(text, str):
        return None  # 値が置かれていない（undefined）
    value = json.loads(text)
    if value is None:
        return None  # null は「無い」と読む
    if not isinstance(value, dict):
        raise ValueError(f"{PROBE_NAME} must be an object, got {text[:80]}")
    unknown = sorted(set(value) - set(PROBE_KEYS))
    if unknown:
        raise ValueError(f"{PROBE_NAME} has unknown keys: {unknown}")
    ticks = value.get("ticks")
    warmup_ticks = value.get("warmup_ticks", 0)
    trace_max = value.get("trace_max", 0)
    for name, number in (("ticks", ticks), ("warmup_ticks", warmup_ticks), ("trace_max", trace_max)):
        if type(number) is not int:  # bool と小数を受けない
            raise ValueError(f"{PROBE_NAME}.{name} must be an integer, got {number!r}")
    if ticks < 1:
        raise ValueError(f"{PROBE_NAME}.ticks must be >= 1, got {ticks}")
    if not 0 <= warmup_ticks < ticks:
        raise ValueError(f"{PROBE_NAME}.warmup_ticks must be >= 0 and < ticks, got {warmup_ticks}")
    if trace_max < 0:
        raise ValueError(f"{PROBE_NAME}.trace_max must be >= 0, got {trace_max}")
    script = value.get("script")
    try:
        parsed = None if script is None else input_script.parse(script)  # null は「無い」と読む
    except ValueError as exc:
        raise ValueError(f"{PROBE_NAME}.script: {exc}") from exc
    start = value.get("start")
    try:
        parsed_start = None if start is None else start_from_value(start)  # null は「無い」と読む
    except ValueError as exc:
        raise ValueError(f"{PROBE_NAME}.start: {exc}") from exc
    return Probe(ticks, warmup_ticks, parsed, trace_max, parsed_start)


def page_elapsed_s(js):
    """ページを開いてから、いままでの時間（秒）。ブラウザの時計（performance.now()）で読む。js が None（デスクトップ版）なら None。

    アプリの main() の頭で1度だけ呼ぶ（debug の PAGE。ランタイムの読み込みと、開始のクリックを待った時間を含む）。
    時計が読めない、数でない値が返った、のどちらでも None（測れていない）。起動を、表示のための値で止めない。
    読んだ値は、表示にだけ使う。世界へは渡さない。
    """
    if js is None:
        return None
    try:
        elapsed_ms = float(js.performance.now())
    except Exception:  # noqa: BLE001 - 時計が無いブラウザ、数にならない値
        return None
    return elapsed_ms / 1000.0 if elapsed_ms == elapsed_ms and elapsed_ms >= 0.0 else None


class HiddenTab:
    """タブが隠れた合図の控え。デスクトップ版では、合図が来ないので、何もしない。"""

    def __init__(self, stop_sound) -> None:
        """stop_sound は、鳴っている音を全部止める関数（合図の中で呼ぶ）。"""
        self._stop_sound = stop_sound
        self._hidden = False  # 合図が来てから、まだ更新が読んでいないか
        self._proxies = ()  # ブラウザへ渡した関数の包み。持ち続ける（消えると、呼ばれなくなる）

    def watch(self, js) -> None:
        """ブラウザの合図を受け始める。起動時に1度だけ呼ぶ。js が None（デスクトップ版）なら、何もしない。

        受けるのは2つ：タブが見えなくなった（document の visibilitychange で、hidden が真）、ページを離れた（window の pagehide）。
        続けて来ることがある。何度来ても、同じ結果になる。
        """
        if js is None:
            return
        from pyodide.ffi import create_proxy  # Pyodideが用意するモジュール。デスクトップ版には無い

        def on_visibility_change(_event) -> None:
            if js.document.hidden:
                self.hide()

        def on_page_hide(_event) -> None:
            self.hide()

        self._proxies = (create_proxy(on_visibility_change), create_proxy(on_page_hide))
        js.document.addEventListener("visibilitychange", self._proxies[0])
        js.window.addEventListener("pagehide", self._proxies[1])

    def hide(self) -> None:
        """隠れた。その場で音を止めて、旗を立てる。"""
        self._stop_sound()
        self._hidden = True

    def frame_for(self, flow, frame):
        """更新の頭で、毎回呼ぶ。旗を読んで下ろし（どの画面でも）、立っていれば、画面の状態の request_pause() を呼ぶ（走行中ならポーズを開き、リプレイの再生中なら
        止める）。返すのは、画面の状態へ渡す入力フレーム。

        flow は画面の状態（cp_core.flow の Flow）、frame は、このtickの入力フレーム。開いたか、止めた更新では、押した瞬間を空にする
        （決定を押しながら戻った人の車が、ポーズの絵を1度も出さずに、走り出さないように。止めた再生が、すぐ動き出さないように）。
        """
        hidden, self._hidden = self._hidden, False
        return replace(frame, pressed=frozenset()) if hidden and flow.request_pause() else frame


def mark_tick(js, ticks: int) -> None:
    """tick の印を置く。window.CP_PROBE_TICK に、回した更新の数を書く。入力の跡を頼まれたときだけ、更新のたびに呼ぶ。"""
    setattr(js, TICK_NAME, ticks)


def emit_result(js, result: dict) -> None:
    """結果の1行（JSON）と完了の合図を、ブラウザのコンソールへ出す。全tickの後に1度だけ呼ぶ。"""
    js.console.log(f"{RESULT_MARK} {json.dumps(result, sort_keys=True)}")
    js.console.log(DONE_MARK)
