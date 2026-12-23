"""画面の状態（純Python）。決まりは docs/design/overview.md の「画面とシーン管理」と、docs/design/stage1.md の「仮の画面とタイムアタック」。

Flow が、いまの画面（積み重ね）、カーソル、選択の値、世界（Sim）、いまの視点を持つ。更新のたびに step(入力フレーム) を1回呼ぶ。
  title    タイトル。TIME ATTACK だけ。決定で select
  select   仮の選択（車、変速、アシスト）。上下で行、左右で値、どの行でも、決定で走行、戻るで title。1度決めた値は、戻ってきたときも残す（保存はしない）
  race     走行。タイムアタック（周回は無制限）。世界を進めるのは、この画面だけ
  pause    ポーズ。走行の上に重ねる。再開、コース中央へ戻す、やり直し、終えてリザルトへ、タイトルへ
  result   リザルト。もう一度、タイトルへ。戻るで select
操作の決まり：
  見るのは、押した瞬間だけ。1 tickに行う画面の操作は1つ。順は、決定 → 戻る → ポーズ → 上下 → 左右（逆向きの2つが同時なら、その2つは無かったことにする）。
  Enter はポーズと決定、Esc はポーズと戻るの両方に入るので、1押しで2つのことが起きないようにする
  走行で見るのは、ポーズと視点（と、世界が見る変速）だけ。メニューで見るのは、上下左右、決定、戻る（ポーズの画面では、ポーズも。「閉じる」）
  画面が替わったtickは、世界を進めない。残りの押した瞬間は捨てる。視点を替えたtickは、世界も進める
  カーソルは、端で止まる（折り返さない）。画面を開くたびに、始めの項目へ戻る。どの画面でも、始めの項目のまま決定を押せば、走行へ進める
離すまで0：画面の操作で走行へ入った直後は、ペダルごとに、デジタル値（キーとボタン）が0になるまで、そのデジタル値を0に直した入力フレームを、世界へ
  渡す（決定（Z、A）と戻る（X、B）が、アクセルとブレーキと同じキーなので）。アナログ値には掛けない（離しても0に戻りきらないトリガーをつないだ人が、
  いつまでも走れなくなる）。開始の指定で始めた回の、始まりには掛けない
世界は、Flow が作って、進める。種は WORLD_SEED、車とコースの既定は CAR_ID と TRACK_ID、既定の走らせ方は default_start()。
アプリは、まだ Flow を使わず、自分で作った世界と、仮の表示のまま（つなぐのは、段1の「仮の画面とタイムアタック、MT」の区切りの、2回目）。

仮の表示の、表示用の値の型と、世界から値を作る所（car_view）、測った値（処理時間、毎秒の回数、起動にかかった時間）を、表示の 0.1 刻みの整数にして、
桁いっぱいで頭打ちにする所（capped_tenths）も、いまは、ここに置く（ほかの画面の型は cp_core/views.py）。
処理時間の値の型（PerfView）は、整数か None（測れていない）だけを持つ。測るのは cp_app（実時間を読むのは、そこだけ）。
仮の表示の画面の名（SCREEN_NAMES）は、cp_ui.screens の SCREENS、cp_ui.fixtures の見本データと同じ集まり（tests/test_fixtures.py が見る）。
"""
from dataclasses import dataclass, replace
from typing import NamedTuple

from cp_core import controls
from cp_core.input_frame import InputFrame
from cp_core.options import PEDALS_TRIGGER, TRANSMISSIONS, RunOptions, StartSpec
from cp_core.profile import VIEWS, Settings
from cp_core.sim import Sim
from cp_core.track import SURFACES
from cp_core.vehicle import REVERSE
from cp_core.views import (
    ITEM_FINISH, ITEM_RESTART, ITEM_RESUME, ITEM_RETURN, ITEM_TITLE, PAUSE_ITEMS, RESULT_ITEMS, ROW_ASSIST, ROW_CAR, ROW_TRANSMISSION, SELECT_ROWS, TITLE_ITEMS,
    PauseView, SelectView, TitleView, _count, _whole, race_view, result_view,
)

# いまアプリが描く、仮の表示の画面の名。アプリは、この名で cp_ui.screens の SCREENS を引いて描く。
SCREEN_NAMES = ("placeholder",)
START_SCREEN = "placeholder"  # 起動したときの画面
KMH_PER_M_S = 3.6  # 速さ（m/s）を、表示の km/h にする
DM_PER_M = 10  # 位置（m）を、表示の 0.1 m 刻みの整数にする
# 割り切り：世界の種は、いつも0。乱数を引く所が、まだ無い（AIのばらつきは段3）。
# レースを作る段3で、レースの通し番号と設定から決める形に見直す。
WORLD_SEED = 0
# 既定の車とコース（カザネと、アカネ・ショート）。車は、仮の選択の、始まりの値。
# 割り切り：コースは、いつも、この id（選ぶ行を出さない）。2本目のコースを足すときに、選択の行を足す。道具の側の期待する値
# （tools/input_reference.py の APP_CAR_ID、APP_TRACK_ID）と、同じ値にする。
CAR_ID = "kazane"
TRACK_ID = "akane_short"
# Flow の画面の名。
FLOW_SCREENS = (SCREEN_TITLE, SCREEN_SELECT, SCREEN_RACE, SCREEN_PAUSE, SCREEN_RESULT) = ("title", "select", "race", "pause", "result")
MENU_ITEMS = {SCREEN_TITLE: TITLE_ITEMS, SCREEN_SELECT: SELECT_ROWS, SCREEN_PAUSE: PAUSE_ITEMS, SCREEN_RESULT: RESULT_ITEMS}  # メニューの画面の、項目の並び
ASSIST_VALUES = (True, False)  # アシストの行の値の並び（左が ON、右が OFF）
PEDAL_KEYS = ("throttle_digital", "brake_digital")  # 離すまで0にする、入力フレームの値の名
# 変速の出来事の種類（GearEvent.kind）。周回の出来事（cp_core.race の EVENT_…）と、重ならない名。
EVENT_SHIFT_UP, EVENT_SHIFT_DOWN, EVENT_REVERSE, EVENT_FORWARD = GEAR_EVENTS = ("shift_up", "shift_down", "reverse", "forward")


def capped_tenths(value, whole_digits: int):
    """測った値（処理時間の ms、毎秒の回数、秒など。小数）を、表示の 0.1 刻みの整数にする（12.34 は 123）。描く側で、小数を丸めない。

    None（測れていない）は、None のまま返す。NaN も、測れていない扱いで None。
    表示の桁（整数部が whole_digits 桁）を超えた値は、桁いっぱいの値に頭打ちにする（2桁なら 999 ＝ 99.9。無限大も）。負の値は 0。
    値の大きさでは、例外にしない（ふつうの起動の、更新か実描画の中で呼ぶ。例外になると、ブラウザ版は、エラー表示で止まる）。
    数でない値（文字列、bool）と、1未満の桁の数は、呼ぶ側の誤りなので、TypeError と ValueError。
    """
    if type(whole_digits) is not int or whole_digits < 1:
        raise ValueError(f"whole_digits={whole_digits!r} must be an integer >= 1")
    if value is None:
        return None
    if type(value) not in (int, float):
        raise TypeError(f"value={value!r} must be a number or None (bool and str are not accepted)")
    if value != value:  # NaN
        return None
    top = 10 ** (whole_digits + 1) - 1  # 桁いっぱいの値（0.1 刻みの整数）
    if value <= 0:
        return 0
    if value * 10 >= top:  # 無限大も、ここで頭打ちになる（丸める前に比べる。無限大は、整数に丸められない）
        return top
    return round(value * 10)


@dataclass(frozen=True)
class CarView:
    """仮の表示の、車の値（表示用の値の一部）。整数、文字列、真偽だけ。作るときに、型と範囲を検査する。世界から作るのは car_view()。"""

    speed_kmh: int  # 速度（km/h）。0以上
    gear: int  # ギア。後退は −1（表示は R）。前進は1〜。0は無い
    rpm: int  # 回転数。0以上
    x_dm: int  # 位置の x（0.1 m 刻み。1234 は 123.4 m）
    z_dm: int  # 位置の z（0.1 m 刻み）
    surface: str  # 路面の種類（cp_core.track の SURFACES のどれか）
    abs_active: bool  # アシストが、ブレーキを絞っている
    tcs_active: bool  # アシストが、アクセルを絞っている
    counter: bool  # カウンターの緩和で、舵の上限を広げている

    def __post_init__(self) -> None:
        for name in ("abs_active", "tcs_active", "counter"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name}={getattr(self, name)!r} must be bool")
        _count("speed_kmh", self.speed_kmh)
        if _whole("gear", self.gear) == 0:
            raise ValueError("gear=0 is not a gear (reverse is -1, forward gears start at 1)")
        _count("rpm", self.rpm)
        _whole("x_dm", self.x_dm)
        _whole("z_dm", self.z_dm)
        if type(self.surface) is not str or self.surface not in SURFACES:
            raise ValueError(f"surface={self.surface!r} must be one of {SURFACES}")


def car_view(sim) -> CarView:
    """世界（cp_core.sim の Sim）の、いまの状態から、仮の表示の車の値を作る。世界は、書き換えない。

    速度は km/h の整数、位置は 0.1 m 刻みの整数に丸める。後退のギア、芝の上、壁に当たっている間も、作れる。
    作動の印（ABS、TCS、カウンター）は、直近のtickの、操作補正の指令（Sim.command）から取る。
    """
    car, command = sim.car, sim.command
    return CarView(
        speed_kmh=round(car.speed * KMH_PER_M_S),
        gear=car.gear,
        rpm=round(car.rpm),
        x_dm=round(car.x * DM_PER_M),
        z_dm=round(car.z * DM_PER_M),
        surface=sim.surface,
        abs_active=command.abs_active,
        tcs_active=command.tcs_active,
        counter=command.counter,
    )


@dataclass(frozen=True)
class PerfView:
    """仮の表示の、処理時間の値（表示用の値の一部）。どれも、0.1 刻みの整数（123 は 12.3）か、None（測れていない）。

    実時間で決まる値。表示にだけ使い、世界へ戻さない。作るのは cp_app/perf.py の view_of()（測った値を、capped_tenths で、
    表示の桁いっぱいに頭打ちにして渡す）。ここでは、型と、0以上であることだけを検査する。上限では、例外にしない
    （ふつうの起動の、実描画の中で作る。例外になると、ブラウザ版は、エラー表示で止まる）。
    """

    update_mean_ms_x10: int | None  # 更新1回の時間の、直近の平均（0.1 ms 刻み）
    update_max_ms_x10: int | None  # 同じく、直近の最大
    render_mean_ms_x10: int | None  # 実描画1回の時間の、直近の平均（0.1 ms 刻み）
    render_max_ms_x10: int | None  # 同じく、直近の最大
    updates_per_s_x10: int | None  # 毎秒の更新の回数（0.1回刻み）
    renders_per_s_x10: int | None  # 毎秒の実描画の回数（0.1回刻み）
    boot_s_x10: int | None  # アプリの起動にかかった時間（0.1秒刻み）。main() の始まりから、最初の更新まで
    page_s_x10: int | None  # ブラウザ版だけ。ページを開いてから、main() が始まるまで（0.1秒刻み）。デスクトップ版は None

    def __post_init__(self) -> None:
        for field in PERF_FIELDS:
            value = getattr(self, field)
            if value is not None:
                _count(field, value)


# 処理時間の値の、項目の名（並びは、PerfView の項目の順）。
PERF_FIELDS = (
    "update_mean_ms_x10", "update_max_ms_x10", "render_mean_ms_x10", "render_max_ms_x10",
    "updates_per_s_x10", "renders_per_s_x10", "boot_s_x10", "page_s_x10",
)
PERF_NOT_MEASURED = PerfView(*(None,) * len(PERF_FIELDS))  # どれも、測れていない


@dataclass(frozen=True)
class PlaceholderView:
    """仮の表示の、表示用の値。作るときに、型と範囲を検査する。

    renders（実描画の回数）は、実時間で決まる値。表示にだけ使い、世界へ戻さない。
    いまは cp_app/app.py が、世界のtick、実描画の回数、直近の入力フレーム、知らせの1行、車の値、処理時間の値から組み立てる
    （実描画の回数と、処理時間を、ロジックは持たないため）。
    notice は、保存についての知らせの1行（文は cp_core/storage.py の NOTICES）。無ければ空。省けない
    （アプリが渡し忘れたら、作る時に落ちる）。本物の通知は、段1の「仮の画面とタイムアタック、MT」の区切りで作る。
    car は、車の値（速度、ギア、回転数、位置、路面の種類）。省けない。実機で、車が動いていることを見るための表示（HUDは、段1の「HUD」の区切り）。
    perf は、処理時間の値（更新1回と実描画1回の時間、毎秒の回数、起動にかかった時間）。省けない。実機で、人が読んで知らせるための表示。
    """

    tick: int  # 世界のtick
    renders: int  # 実描画の回数。表示にだけ使う
    frame: InputFrame  # 直近の入力フレーム
    notice: str  # 知らせの1行。無ければ空
    car: CarView  # 車の値
    perf: PerfView  # 処理時間の値。表示にだけ使う

    def __post_init__(self) -> None:
        _count("tick", self.tick)
        _count("renders", self.renders)
        if not isinstance(self.frame, InputFrame):
            raise TypeError(f"frame must be an InputFrame, got {type(self.frame).__name__}")
        if type(self.notice) is not str:
            raise TypeError(f"notice={self.notice!r} must be str")
        if not isinstance(self.car, CarView):
            raise TypeError(f"car must be a CarView, got {type(self.car).__name__}")
        if not isinstance(self.perf, PerfView):
            raise TypeError(f"perf must be a PerfView, got {type(self.perf).__name__}")


# --- 開始の指定の既定 ---
def default_start(data, settings: Settings) -> StartSpec:
    """開始の指定が渡されていないときの、アプリの既定。data は、読み込んだ定義。settings は、保存した設定。

    割り切り：アシストと変速の方式のほかは、いつも同じ値。調整項目の段階とペダルの割り当ては、まだ保存する項目に無い（段1の「操作設定」の区切りで見直す）。
    """
    analog, digital = controls.preset_levels(data.entry("assists", controls.DEFAULT_SET))
    options = RunOptions(
        assist=settings.assist, analog_levels=analog, digital_levels=digital, pedals=PEDALS_TRIGGER, transmission=settings.transmission,
    )
    return StartSpec(CAR_ID, TRACK_ID, options)


# --- 画面の状態 ---
class GearEvent(NamedTuple):
    """変速の出来事1つ。世界を進めたtickの、前と後のギアから作る（ATもMTも）。"""

    kind: str  # 種類（GEAR_EVENTS のどれか）
    gear: int  # 変わった後のギア（後退は −1）


def gear_events(before: int, after: int) -> tuple:
    """前と後のギアから、変速の出来事の組（変わっていなければ、空）。"""
    if after == before:
        return ()
    kind = EVENT_REVERSE if after == REVERSE else EVENT_FORWARD if before == REVERSE else EVENT_SHIFT_UP if after > before else EVENT_SHIFT_DOWN
    return (GearEvent(kind, after),)


def menu_action(pressed: frozenset, with_pause: bool):
    """メニューの画面で、このtickに行う操作1つ（ボタンの名。無ければ None）。pressed は、押した瞬間のボタン。with_pause は、ポーズのボタンも見るか。"""
    for name in ("confirm", "back"):
        if name in pressed:
            return name
    if with_pause and "pause" in pressed:
        return "pause"
    for first, second in (("up", "down"), ("left", "right")):
        if (first in pressed) != (second in pressed):  # 逆向きの2つが同時なら、無かったことにする
            return first if first in pressed else second
    return None


def _moved(index: int, step: int, count: int) -> int:
    """並びの中の番号を、step だけ動かす。端で止まる（折り返さない）。"""
    return max(0, min(count - 1, index + step))


class Flow:
    """画面の状態。更新のたびに step() を1回呼び、描くときに view() を読む。"""

    def __init__(self, data, settings: Settings, notice: str, start: StartSpec | None = None) -> None:
        """data は、読み込んだ定義（GameData）。settings は、保存した設定。notice は、保存についての知らせの1行（無ければ空。省けない）。

        start は、開始の指定（検証の口から渡されたとき）。渡せば、その車、コース、走らせ方の走行で始まる。渡さなければ、タイトルで始まる。
        """
        if type(settings) is not Settings:
            raise TypeError(f"settings must be a Settings, got {type(settings).__name__}")
        if type(notice) is not str:
            raise TypeError(f"notice={notice!r} must be str")
        self._data = data
        self._notice = notice
        # --- 仮の選択の値。始まりは、アプリの既定（既定の車と、保存した設定） ---
        self._default = default_start(data, settings)
        self._cars = tuple((ident, data.entry("cars", ident)["name"]) for ident in data.ids("cars"))  # 選べる車の (id, 表示名)。定義データの順
        self._car = [ident for ident, _ in self._cars].index(self._default.car)  # 選んでいる車の、並びの中の番号
        self._transmission = self._default.options.transmission
        self._assist = self._default.options.assist
        # --- いまの画面 ---
        self._stack = (SCREEN_TITLE,)  # 画面の積み重ね。下から順
        self._cursor = 0  # いちばん上の画面の、カーソルの番号（MENU_ITEMS の並びの中）
        self._result = None  # リザルトの値（views.ResultView）。走行を終えたときに作る
        # --- 走行 ---
        self.session = None  # 世界（cp_core.sim の Sim）。走行とポーズの間だけある
        self._start = start  # いまの（または直前の）走行の、開始の指定。AGAIN と RESTART が使う
        self._waiting = ()  # 離すまで0にしているペダル（PEDAL_KEYS のうち、まだ離していないもの）
        self.viewpoint = settings.view  # いまの視点の名（profile.VIEWS）。アプリを閉じるまで残す（走行を始め直しても、戻さない）
        self.events = ()  # 直近の step() の出来事（周回の LapEvent と、変速の GearEvent）。世界を進めなかったtickは、空
        self.held_ticks = 0  # 世界を進めなかった step() の回数
        if start is not None:
            self._make_world(start)
            self._open(SCREEN_RACE)  # 画面の操作で入ったのではないので、離すまで0は、掛けない

    # --- 読む口 ---
    @property
    def screen(self) -> str:
        """いちばん上の画面の名（FLOW_SCREENS のどれか）。"""
        return self._stack[-1]

    @property
    def pedals(self) -> str:
        """入力アダプタへ渡す、ペダルの割り当て。世界があれば、その走らせ方のもの。無ければ TRIGGER（メニューでは、ペダルを使わない）。"""
        return PEDALS_TRIGGER if self.session is None else self.session.options.pedals

    def view(self) -> tuple:
        """描く画面。下から順の、(画面の名, 表示用の値) の並び。"""
        return tuple((name, self._view_of(name)) for name in self._stack)

    def _view_of(self, name: str):
        if name == SCREEN_RACE:
            return race_view(self.session)
        cursor = MENU_ITEMS[name][self._cursor]  # カーソルを持つ画面は、いつも、いちばん上（ポーズの下は、走行だけ）
        if name == SCREEN_TITLE:
            return TitleView(cursor=cursor, notice=self._notice)
        if name == SCREEN_SELECT:
            return SelectView(
                cursor=cursor, car_name=self._cars[self._car][1], car_number=self._car + 1, car_count=len(self._cars),
                transmission=self._transmission, assist=self._assist, notice=self._notice,
            )
        return PauseView(cursor=cursor) if name == SCREEN_PAUSE else replace(self._result, cursor=cursor)

    # --- 進める口 ---
    def step(self, frame: InputFrame) -> None:
        """1 tick進める。走行なら、世界も1 tick進める（画面が替わるtickは、進めない）。frame は、このtickの入力フレーム（書き換えない）。"""
        if not isinstance(frame, InputFrame):
            raise TypeError(f"Flow.step takes an InputFrame, got {type(frame).__name__}")
        self.events = ()
        if self.screen == SCREEN_RACE and "pause" not in frame.pressed:
            if "view" in frame.pressed:
                self.viewpoint = VIEWS[(VIEWS.index(self.viewpoint) + 1) % len(VIEWS)]
            self._step_world(self._let_go(frame))
            return
        self.held_ticks += 1
        if self.screen == SCREEN_RACE:
            self.request_pause()
        else:
            self._step_menu(menu_action(frame.pressed, with_pause=self.screen == SCREEN_PAUSE))

    def request_pause(self) -> None:
        """走行中なら、ポーズを開く（次の step() を待たない）。ほかの画面では、何もしない。タブが隠れたときにも、アプリが呼ぶ。"""
        if self.screen == SCREEN_RACE:
            self._open(SCREEN_RACE, SCREEN_PAUSE)

    # --- 走行 ---
    def _make_world(self, start: StartSpec) -> None:
        """新しい世界を作る（スタート位置に止まった車。周、ベスト、戻した回数も、始めから）。前の世界は手放す。"""
        self._start = start
        self.session = Sim(WORLD_SEED, self._data, start.car, start.track, start.options)

    def _go_race(self) -> None:
        """画面の操作で、走行へ入る。ペダルは、どちらも、離すまで0。"""
        self._open(SCREEN_RACE)
        self._waiting = PEDAL_KEYS

    def _let_go(self, frame: InputFrame) -> InputFrame:
        """離すまで0。まだ離していないペダルの、デジタル値だけを0に直した入力フレーム（直す所が無ければ、受け取ったものを、そのまま返す）。"""
        self._waiting = tuple(name for name in self._waiting if getattr(frame, name))
        return replace(frame, **dict.fromkeys(self._waiting, 0)) if self._waiting else frame

    def _step_world(self, frame: InputFrame) -> None:
        session = self.session
        gear = session.car.gear
        session.step(frame)
        self.events = (*session.lap_events, *gear_events(gear, session.car.gear))

    # --- メニュー ---
    def _open(self, *stack: str) -> None:
        """画面を替える。stack は、下から順の画面の名。カーソルは、始めの項目へ戻す。"""
        self._stack = stack
        self._cursor = 0

    def _step_menu(self, action) -> None:
        """メニューの画面で、操作1つを行う。action は、menu_action() の値。"""
        screen, items = self.screen, MENU_ITEMS[self.screen]
        if action in ("up", "down"):
            self._cursor = _moved(self._cursor, 1 if action == "down" else -1, len(items))
        elif screen == SCREEN_TITLE:
            if action == "confirm":  # 項目は、TIME ATTACK だけ。戻るは、何もしない
                self._open(SCREEN_SELECT)
        elif screen == SCREEN_SELECT:
            self._step_select(action, items[self._cursor])
        elif screen == SCREEN_PAUSE:
            if action in ("back", "pause"):  # どちらも「閉じる」。RESUME と同じ
                self._step_pause(ITEM_RESUME)
            elif action == "confirm":
                self._step_pause(items[self._cursor])
        elif action == "back":  # リザルト
            self._open(SCREEN_SELECT)
        elif action == "confirm":
            if items[self._cursor] == ITEM_TITLE:
                self._open(SCREEN_TITLE)
            else:  # AGAIN。同じ開始の指定で、もう一度
                self._make_world(self._start)
                self._go_race()

    def _step_select(self, action, row: str) -> None:
        if action == "confirm":  # どの行でも、走行へ
            options = replace(self._default.options, assist=self._assist, transmission=self._transmission)
            self._make_world(replace(self._default, car=self._cars[self._car][0], options=options))
            self._go_race()
        elif action == "back":
            self._open(SCREEN_TITLE)
        elif action in ("left", "right"):
            step = 1 if action == "right" else -1
            if row == ROW_CAR:
                self._car = _moved(self._car, step, len(self._cars))
            elif row == ROW_TRANSMISSION:
                self._transmission = TRANSMISSIONS[_moved(TRANSMISSIONS.index(self._transmission), step, len(TRANSMISSIONS))]
            elif row == ROW_ASSIST:
                self._assist = ASSIST_VALUES[_moved(ASSIST_VALUES.index(self._assist), step, len(ASSIST_VALUES))]

    def _step_pause(self, item: str) -> None:
        if item == ITEM_FINISH:
            self._result = result_view(self.session, self._notice)
            self.session = None
            self._open(SCREEN_RESULT)
        elif item == ITEM_TITLE:
            self.session = None
            self._open(SCREEN_TITLE)
        else:  # RESUME、RETURN TO TRACK、RESTART。どれも、すぐ走行へ戻る
            if item == ITEM_RETURN:
                self.session.return_to_center()
            elif item == ITEM_RESTART:
                self._make_world(self._start)  # 同じ開始の指定で、新しい世界
            self._go_race()
