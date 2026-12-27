"""画面の状態（純Python）。決まりは docs/design/overview.md の「画面とシーン管理」と、docs/design/stage1.md の「仮の画面とタイムアタック」、docs/design/stage2.md の6章。

Flow が、いまの画面（積み重ね。画面ごとに、カーソルを持つ）、選択の値、世界（Sim）、いまの視点を持つ。更新のたびに step(入力フレーム) を1回呼ぶ。
  title    タイトル。TIME ATTACK で select、OPTIONS で options
  select   仮の選択（車、変速、アシスト）。上下で行、左右で値、どの行でも、決定で走行、戻るで title。1度決めた値は、戻ってきたときも残す
  options  操作設定（調整項目の段階、ペダルの割り当て、音量、滑りに合わせるカメラ）。title か pause の上に積む。上下で行、左右で値、決定は BACK と PRESET だけ、戻るで閉じる。
           閉じると、下の画面へ戻る。開いている間、描くのは、この画面だけ（view() は、下の画面を返さない）
  race     走行。タイムアタック（周回は無制限）。世界を進めるのは、この画面だけ
  pause    ポーズ。走行の上に重ねる。再開、コース中央へ戻す、やり直し、操作設定、終えてリザルトへ、タイトルへ
  result   リザルト。もう一度、いま終えた走りを観返す（録れたときだけ、並ぶ）、タイトルへ。戻るで select
  replay   リプレイ。いまの画面（result）の上に積む。世界は、無い。中身（再生、カメラ、HUDの入り切り）は cp_core/replay_screen.py の ReplayScreen が持ち、ここは、
           開くときに作り、抜けるときに手放す。操作の選び方も、そこ（replay_action()。メニューとは、順が違う）
  replay_menu  リプレイの、操作のメニュー。リプレイの上に重ねる。再開、抜ける。開いている間、再生は止まり、閉じれば、開く前の速さで続く（止まっていたなら、止まったまま）
画面の積み重ね：(画面の名, カーソルの番号) の並び。上の画面を閉じても、下の画面のカーソルは、残る（リプレイを抜けたリザルトは、REPLAY を選んだまま）。操作設定を
  閉じたときだけは、下の画面を、始めの項目へ戻す。画面ごとに、下を覆うか、重ねるかを、表 COVERS に持つ。描くのは、いちばん上の、覆う画面から、上（view()）
操作の決まり：
  見るのは、押した瞬間だけ。1 tickに行う画面の操作は1つ。順は、決定 → 戻る → ポーズ → 上下 → 左右（逆向きの2つが同時なら、その2つは無かったことにする）。
  Enter はポーズと決定、Esc はポーズと戻るの両方に入るので、1押しで2つのことが起きないようにする
  走行で見るのは、ポーズと視点（と、世界が見る変速）だけ。メニューで見るのは、上下左右、決定、戻る（ポーズと、リプレイの操作のメニューでは、
  ポーズも。「閉じる」）
  画面が替わったtickは、世界を進めない。残りの押した瞬間は捨てる。視点を替えたtickは、世界も進める
  カーソルは、端で止まる（折り返さない）。画面を開くたびに、始めの項目から始まる
  詰まないための決まりは2つ。(1) どの画面からも、戻る（B、X、Esc）をくり返すだけで、タイトルか走行へ抜けられる。(2) 走行へ向かう道の画面（タイトル、選択、操作設定、
  ポーズ、リザルト）では、始めの項目のまま決定をくり返せば、走行へ進む（操作設定の始めの項目は、閉じる BACK。閉じた先の画面も、始めの項目から）
離すまで0：画面の操作で走行へ入った直後は、ペダルごとに、離すまで、そのデジタル値（キーとボタン）を0に直した入力フレームを、世界へ渡す（決定（Z、A）と
  戻る（X、B）が、アクセルとブレーキと同じキーなので）。離したとみなすのは、デジタル値が0になるか、重なっているメニューのボタン（PEDAL_BUTTONS）が
  押されていないとき（どちらか）。デジタル値だけで見ると、戻らずに1のまま届くトリガー（ブラウザ版で、直読みができないとき）で、いつまでも終わらない。
  アナログ値には掛けない（離しても0に戻りきらないトリガーをつないだ人が、いつまでも走れなくなる）。開始の指定で始めた回の、始まりには掛けない
操作設定の画面：行は、見せている扱い（ANALOG か DIGITAL）で意味のある調整項目だけ（cp_core/views.py の option_rows()）。
  見せる扱いの始まりは、直近の走行の、舵の扱い。世界を進めた更新のたびに控える（キーで切っていれば DIGITAL、そうでなく、舵を切っていれば ANALOG、どちらでも
  なければ、前のまま。始まりは ANALOG）。開いた時に、世界の操作補正の状態を読まない（やり直しと、コース中央へ戻したときに、アナログへ戻っている）
  PRESET は、見せている扱いの8項目だけを、定義データの既定へ戻す。ペダルの割り当て、音量、DRIFT CAM は、戻さない
  音量と DRIFT CAM は、替えた更新から効く（アプリが、更新のたびに sfx_volume を、描くたびに shown() を読む）。ほかの値は、閉じたときに、まとめて効く：
  段階か割り当てが、開いた時と違えば、いまの世界を差し替え（Sim.set_options()。だから、走行へ戻った最初のtickから効く）、同じ値を、いまの走行の開始の指定
  （AGAIN と RESTART が使う）にも入れる。次に選択で始める走行は、いまの操作設定から作る。変わっていなければ、世界に触れない（開始の指定で始めた回の、渡された値を、
  上書きしない）
保存：保存の係（作るときに受け取る keep。cp_core/profile.py の Keeper）を呼ぶのは、次の2つの時だけ。1回ずつ。何を書くかは、保存の係が決める（値が変わっていなければ、
  書かない）。返った文が空でなければ、知らせを、それに替える（空なら、前の文を消さない）。起動時と、走行中の視点の切り替えでは、呼ばない（走行中に書くと、引っ掛かる）
    選択の画面で決定したとき  設定に、選んだ変速とアシスト、いまの視点を入れる。車は保存しない
    操作設定を閉じたとき      設定に、音量2つ、DRIFT CAM、いまの視点を入れる。選択の画面で替えただけで、決定していない変速とアシストは、入れない
世界は、Flow が作って、進める。種は WORLD_SEED、車とコースの既定は CAR_ID と TRACK_ID、既定の走らせ方は default_start()。
走行の画面（HUD）のために、世界のほかに3つを持つ（どれも、世界にも、その要約にも入れない）：
  コース略図の元（views.CourseMap）  世界を作るときに、コースの表から作る。同じコースなら、作り直さない。リプレイの画面も、これを使う（コースが違えば、作り直す）
  直近に終えた周（race.FinishedLap）  世界を進めたtickの出来事（周を終えた）で知り、値は、周回判定の history の末尾から取る。周の始まりの時刻と history だけから
              作ると、逆走してライン待ちに戻った後に周が始まったときも、前の周のタイムが出る。ライン待ちに戻ったとき、コース中央へ戻したとき、世界を作り直したときに、消す
  逆向きに走っている長さ（tick）  車の向きとコースの向きの差が90度を超え、かつ、進行距離が前のtickより減ったtickが、続いた数。どちらかが欠けたら0から
              （壁から後退で離れるだけでは、増えない）。世界を進めたtickだけ数える。ポーズの間は、数えを保ち、知らせは出さない
カメラのために、もう1つ持つ（これも、世界と要約に入れない）：車の滑りに合わせて、カメラを進む向きへ回す角（cp_core/camera.py の follow_slip()）。世界を
  進めたtickだけ動かし、設定が OFF でも、数えておく（読む口 view_turn が、OFF なら0を返す。走行の途中で ON にしても、すぐ、いまの滑りに合う）。車を、走りの
  続きでない所へ置いたら、0に戻す
車輪の回転のために、もう1つ持つ（これも、世界と要約に入れない）：車の前へ動いた距離の積み上げ（rolled。m。後退で減る）。世界を進めたtickだけ、車体の前への速さ × 1 tick を
  足す。新しい世界を作ったら、0に戻す。コース中央へ戻したときは、そのまま（見えるのは、車輪の向きだけ）
リプレイ：録る係（cp_core/replay.py の Recorder）を、走行ごとに1つ持つ（世界を作るときに作る。これも、世界と要約に入れない）。世界を進めたtickと、コース中央へ
  戻したときだけ、渡す。FINISH で録り終えて、「直前の走り」（last_replay）として持つ（1秒に満たなければ、替えずに、前の走りのまま。いま終えた走行のものとは
  限らない）。TITLE と RESTART では、録っていたものを捨てる（直前の走りは、残る）。
  直前の走りは、次の走行が、1秒ぶん録れるまで残す（続けて押した AGAIN と、1秒たたない FINISH で、消えないため）
  リザルトに REPLAY を並べるのは、いま終えた走りが録れたときだけ（直前の走りが残っているかでは、決めない）。だから、開くのは、いつも、いま終えた走り
描くのは、アプリ（cp_app/app.py）。view() の並びの順に、画面の名で cp_ui.screens の SCREENS を引いて組み立てる。3Dの絵が読む値（映すもの）は、shown() の1つから取る：
  描く画面の、いちばん下が、走行なら世界から、リプレイなら、その時点の値から。ほかなら None で、3Dの絵を描かない（ポーズから操作設定を開いている間は、世界があっても、描かない）。
音は、世界を進めた更新は、世界から、アプリが作る。進めなかった更新は、replay_heard()（等速で進んだ再生の、音の値。ほかは None）。

表示用の値の型と、世界から値を作る所は cp_core/views.py。
画面の名の全部（SCREEN_NAMES）は、Flow の画面と、アプリが走行の画面（HUD）と差し替える、開発用の表示 debug。cp_ui.screens の SCREENS、
cp_ui.fixtures の見本データと、同じ集まり（tests/test_fixtures.py が見る）。
"""
from dataclasses import replace
from math import cos
from typing import NamedTuple

from cp_core import camera, controls, replay
from cp_core.audio_model import Sounds
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import InputFrame
from cp_core.options import LEVEL_MAX, LEVEL_MIN, PEDALS, PEDALS_TRIGGER, TRANSMISSIONS, RunOptions, StartSpec
from cp_core.profile import VIEWS, VOLUME_MAX, VOLUME_MIN, ControlSettings, Saved, Settings
from cp_core.race import EVENT_LAP, EVENT_RESYNC, EVENT_VOID_LAP, FinishedLap
from cp_core.replay_screen import ReplayScreen, replay_action
from cp_core.setup import STANDARD
from cp_core.shown import Showing, Shown
from cp_core.sim import SWAPPABLE_OPTIONS, Sim
from cp_core.vehicle import REVERSE
from cp_core.views import (
    ITEM_FINISH, ITEM_OPTIONS, ITEM_REPLAY, ITEM_RESTART, ITEM_RESUME, ITEM_RETURN, ITEM_TITLE, PAUSE_ITEMS, REPLAY_MENU_ITEMS, ROW_ASSIST, ROW_BACK, ROW_CAR, ROW_CONTROL,
    ROW_DRIFT, ROW_PEDALS, ROW_PRESET, ROW_SFX, ROW_TRANSMISSION, SELECT_ROWS, TITLE_ITEMS, VOLUME_ROWS, CourseMap, LevelRow, OptionsView, PauseView, ReplayMenuView,
    SelectView, TitleView, option_rows, race_view, result_items, result_view,
)

# 割り切り：世界の種は、いつも0。乱数を引く所が、まだ無い（AIのばらつきは段3）。
# レースを作る段3で、レースの通し番号と設定から決める形に見直す。
WORLD_SEED = 0
# 既定の車とコース（カザネと、アカネ・ショート）。車は、仮の選択の、始まりの値。
# 割り切り：コースは、いつも、この id（選ぶ行を出さない）。2本目のコースを足すときに、選択の行を足す。道具の側の期待する値
# （tools/input_reference.py の APP_CAR_ID、APP_TRACK_ID）と、同じ値にする。
CAR_ID = "kazane"
TRACK_ID = "akane_short"
# Flow の画面の名。
FLOW_SCREENS = (SCREEN_TITLE, SCREEN_SELECT, SCREEN_OPTIONS, SCREEN_RACE, SCREEN_PAUSE, SCREEN_RESULT, SCREEN_REPLAY, SCREEN_REPLAY_MENU) = (
    "title", "select", "options", "race", "pause", "result", "replay", "replay_menu",
)
SCREEN_DEBUG = "debug"  # 開発用の表示の名。Flow の画面ではない（アプリが、走行の画面を、これに差し替える）
SCREEN_NAMES = (*FLOW_SCREENS, SCREEN_DEBUG)  # 画面の名の全部
# 画面が、下の画面を覆うか。真なら覆う（下は、描かない）。偽なら重ねる（下の画面も、描く）。
COVERS = {
    SCREEN_TITLE: True, SCREEN_SELECT: True, SCREEN_OPTIONS: True, SCREEN_RACE: True, SCREEN_PAUSE: False, SCREEN_RESULT: True, SCREEN_REPLAY: True,
    SCREEN_REPLAY_MENU: False,
}
# メニューの画面の、項目の並び。操作設定の行と、リザルトの項目は、場合で替わるので、ここに置かない（Flow._items()）。
MENU_ITEMS = {SCREEN_TITLE: TITLE_ITEMS, SCREEN_SELECT: SELECT_ROWS, SCREEN_PAUSE: PAUSE_ITEMS, SCREEN_REPLAY_MENU: REPLAY_MENU_ITEMS}
CLOSED_BY_PAUSE = (SCREEN_PAUSE, SCREEN_REPLAY_MENU)  # ポーズのボタンでも閉じる、メニューの画面
ASSIST_VALUES = (True, False)  # 入り切りの行（アシスト、DRIFT CAM）の値の並び（左が ON、右が OFF）
PEDAL_BUTTONS = {"throttle_digital": "confirm", "brake_digital": "back"}  # 離すまで0にする、入力フレームの値の名 → 同じキーに重なる、メニューのボタンの名
WRONG_WAY_TICKS = TICK_HZ  # 逆向きに走った状態が、これだけ（tick）続いたら、WRONG WAY を出す
# 変速の出来事の種類（GearEvent.kind）。周回の出来事（cp_core.race の EVENT_…）と、重ならない名。
EVENT_SHIFT_UP, EVENT_SHIFT_DOWN, EVENT_REVERSE, EVENT_FORWARD = GEAR_EVENTS = ("shift_up", "shift_down", "reverse", "forward")


# --- 操作設定の既定と、開始の指定の既定 ---
def default_controls(data) -> ControlSettings:
    """保存が無いときの、操作設定。定義データの既定の段階と、TRIGGER。data は、読み込んだ定義。"""
    analog, digital = controls.preset_levels(data.entry("assists", controls.DEFAULT_SET))
    return ControlSettings(analog_levels=analog, digital_levels=digital, pedals=PEDALS_TRIGGER)


def default_start(settings: Settings, control_settings: ControlSettings) -> StartSpec:
    """開始の指定が渡されていないときの、アプリの既定。settings は、保存した設定。control_settings は、保存した操作設定。

    割り切り：セッティングは、いつも標準（STANDARD）。選ぶ画面と、保存が、まだ無い。見直す時は、段3の「セッティング画面」の区切り。
    """
    options = RunOptions(
        assist=settings.assist, analog_levels=control_settings.analog_levels, digital_levels=control_settings.digital_levels,
        pedals=control_settings.pedals, transmission=settings.transmission, setup=STANDARD,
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

    def __init__(self, data, saved: Saved, keep, start: StartSpec | None = None) -> None:
        """data は、読み込んだ定義（GameData）。saved は、保存の読み込みの結果（cp_core.profile の Saved。設定、操作設定、知らせの1行）。

        keep は、保存の係を呼ぶ関数（Keeper.keep と同じ形。(設定, 操作設定) → 書けなかったときの知らせの1行か、空）。省けない（渡し忘れて、黙って保存しない、を作らない）。
        start は、開始の指定（検証の口から渡されたとき）。渡せば、その車、コース、走らせ方の走行で始まる。渡さなければ、タイトルで始まる。
        """
        if type(saved) is not Saved:
            raise TypeError(f"saved must be a Saved, got {type(saved).__name__}")
        if not callable(keep):
            raise TypeError(f"keep must be callable, got {type(keep).__name__}")
        self._data = data
        self._keep = keep
        self._settings, self._controls = saved.settings, saved.controls  # いまの設定（決定した値）と、操作設定
        self._notice = saved.notice
        # --- 仮の選択の値。始まりは、既定の車と、保存した設定 ---
        self._cars = tuple((ident, data.entry("cars", ident)["name"]) for ident in data.ids("cars"))  # 選べる車の (id, 表示名)。定義データの順
        self._car = [ident for ident, _ in self._cars].index(CAR_ID)  # 選んでいる車の、並びの中の番号
        self._transmission = saved.settings.transmission
        self._assist = saved.settings.assist
        # --- 操作設定の画面の値 ---
        self._presets = default_controls(data)  # 定義データの既定。PRESET が戻す値
        items = data.entry("assists", controls.DEFAULT_SET)["items"]
        self._item_words = {name: {word: items[name][word] for word in controls.ITEM_WORDS} for name in controls.ITEMS}  # 調整項目の、画面に出す字
        self._digital = False  # 見せる扱い。直近の走行の、舵の扱いを控え、画面で切り替えたときも書き換える（始まりは ANALOG）
        self._edited = saved.controls  # 画面で替えている操作設定。閉じたときに _controls へ移す（開いていない間は、いつも同じ）
        self._volumes = {row: getattr(saved.settings, row) for row in VOLUME_ROWS}  # いまの音量。閉じたときに _settings へ移す
        self._drift_camera = saved.settings.drift_camera  # 滑りに合わせるカメラの、入り切り。閉じたときに _settings へ移す
        # --- いまの画面 ---
        self._stack = ((SCREEN_TITLE, 0),)  # 画面の積み重ね。下から順の (画面の名, カーソルの番号)。番号は、_items() の並びの中（項目の無い画面は、いつも0）
        self._result = None  # リザルトの値（views.ResultView）。走行を終えたときに作る
        self._replay = None  # リプレイの画面の中身（replay_screen.ReplayScreen）。開いている間だけある
        self._showing = Showing(data)  # 映すものを作る所
        # --- 走行 ---
        self.session = None  # 世界（cp_core.sim の Sim）。走行とポーズの間だけある
        self._start = start  # いまの（または直前の）走行の、開始の指定。AGAIN と RESTART が使う
        self._waiting = ()  # 離すまで0にしているペダル（PEDAL_BUTTONS の鍵のうち、まだ離していないもの）
        self._course = None  # いまのコースの、略図の元（views.CourseMap）。世界を作るときに作る
        self._finished = None  # 直近に終えた周（race.FinishedLap）。無ければ None
        self._backwards = 0  # 逆向きに走っている長さ（tick）
        self._chase = camera.spec_from_entry(data.entry("cameras", camera.CHASE))  # 後方追従のカメラの値（滑りに合わせて回す角の計算に使う）
        self._turn = 0.0  # 滑りに合わせて、カメラを回す角（rad）。入り切りを見る前の値
        self._rolled = 0.0  # 車の前へ動いた距離の積み上げ（m）
        self._recorder = None  # 録る係（replay.Recorder）。世界と一緒に作り、一緒に手放す
        self._last_replay = None  # 直前の走り（replay.Replay）。無ければ None
        self.viewpoint = saved.settings.view  # いまの視点の名（profile.VIEWS）。アプリを閉じるまで残す（走行を始め直しても、戻さない）
        self.events = ()  # 直近の step() の出来事（周回の LapEvent と、変速の GearEvent）。世界を進めなかったtickは、空
        self.held_ticks = 0  # 世界を進めなかった step() の回数
        if start is not None:
            self._make_world(start)
            self._open(SCREEN_RACE)  # 画面の操作で入ったのではないので、離すまで0は、掛けない

    # --- 読む口 ---
    @property
    def screen(self) -> str:
        """いちばん上の画面の名（FLOW_SCREENS のどれか）。"""
        return self._stack[-1][0]

    @property
    def pedals(self) -> str:
        """入力アダプタへ渡す、ペダルの割り当て。世界があれば、その走らせ方のもの。無ければ TRIGGER（メニューでは、ペダルを使わない）。"""
        return PEDALS_TRIGGER if self.session is None else self.session.options.pedals

    @property
    def sfx_volume(self) -> int:
        """いまの、効果音の音量（0〜10）。アプリが、更新のたびに、鳴らす側へ渡す。操作設定の画面では、替えた更新から、その値。"""
        return self._volumes[ROW_SFX]

    @property
    def view_turn(self) -> float:
        """滑りに合わせて、カメラを、車の向きから回す角（rad。左が正）。DRIFT CAM が OFF なら0。映すもの（shown()）が読む。"""
        return self._turned(self._turn)

    @property
    def rolled(self) -> float:
        """いまの走行で、車の前へ動いた距離の積み上げ（m。後退で減る）。映すもの（shown()）が読む。車輪の回転の元。"""
        return self._rolled

    @property
    def last_replay(self) -> replay.Replay | None:
        """直前の走り：FINISH で終えた、1秒以上の走行のうち、直近のリプレイ。無ければ None。次の走行が、1秒ぶん録れるまで残る。

        いま終えた走行のものとは限らない：1秒に満たない FINISH では、前の走りのまま（リザルトは、新しい走行の値なのに、ここは、前の走り）。
        """
        return self._last_replay

    @property
    def replay_screen(self) -> ReplayScreen | None:
        """開いているリプレイの画面の中身。リプレイの画面（と、その操作のメニュー）のほかでは None。読むだけ（アプリの、検証の結果 replay のための口）。"""
        return self._replay

    def view(self) -> tuple:
        """描く画面。下から順の、(画面の名, 表示用の値) の並び。いちばん上の、覆う画面から、上だけ（操作設定を開いている間は、それだけ。下の画面は、積み重ねに残すが、描かない）。"""
        return tuple((name, self._view_of(name, cursor)) for name, cursor in self._drawn())

    def shown(self) -> Shown | None:
        """映すもの（3Dの絵が読む値の全部）。描く画面が、走行なら世界から、リプレイなら、その時点の値から。どちらでもなければ None（3Dの絵は、描かない）。"""
        below = self._drawn()[0][0]  # 描く画面のうち、いちばん下（覆う画面）
        if below == SCREEN_RACE:
            return self._showing.shown(self.session, self.viewpoint, self.view_turn, self._rolled)
        if below == SCREEN_REPLAY:
            moment = self._replay.playback.moment()
            return self._showing.shown(moment, self._replay.camera, self._turned(moment.turn), moment.rolled)
        return None

    def replay_heard(self) -> Sounds | None:
        """世界を進めなかった更新の、音の値。リプレイの画面で、再生が、等速で1 tick進んだときだけ。ほかは None（音なし）。"""
        return self._replay.heard() if self.screen == SCREEN_REPLAY else None

    def _drawn(self) -> tuple:
        """積み重ねのうち、描く所：いちばん上の、覆う画面から、上。"""
        return self._stack[max(at for at, (name, _) in enumerate(self._stack) if COVERS[name]):]

    def _turned(self, turn: float) -> float:
        """滑りに合わせてカメラを回す角 turn を、設定 DRIFT CAM に合わせる（OFF なら0）。走行も、リプレイも、ここを通す。"""
        return turn if self._drift_camera else 0.0

    def _items(self, name: str) -> tuple:
        """メニューの画面 name の、項目の並び。"""
        if name == SCREEN_OPTIONS:
            return option_rows(self._digital)
        return result_items(self._result.replay) if name == SCREEN_RESULT else MENU_ITEMS[name]

    def _view_of(self, name: str, at: int):
        """画面 name の、表示用の値。at は、その画面のカーソルの番号。"""
        if name == SCREEN_RACE:
            wrong_way = self._backwards >= WRONG_WAY_TICKS and self.screen == SCREEN_RACE  # ポーズを重ねている間は、出さない
            return race_view(self.session, self._course, self._finished, wrong_way)
        if name == SCREEN_REPLAY:
            return self._replay.view(self._course)
        cursor = self._items(name)[at]
        if name == SCREEN_OPTIONS:
            levels = dict(zip(controls.ITEMS, getattr(self._edited, self._level_group()), strict=True))
            rows = tuple(LevelRow(name=item, level=levels[item], **self._item_words[item]) for item in self._items(name) if item in levels)
            return OptionsView(
                cursor=cursor, digital=self._digital, levels=rows, pedals=self._edited.pedals, drift_camera=self._drift_camera, notice=self._notice, **self._volumes,
            )
        if name == SCREEN_TITLE:
            return TitleView(cursor=cursor, notice=self._notice)
        if name == SCREEN_SELECT:
            return SelectView(
                cursor=cursor, car_name=self._cars[self._car][1], car_number=self._car + 1, car_count=len(self._cars),
                transmission=self._transmission, assist=self._assist, notice=self._notice,
            )
        if name == SCREEN_REPLAY_MENU:
            return ReplayMenuView(cursor=cursor)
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
        elif self.screen == SCREEN_REPLAY:
            self._step_replay(replay_action(frame.pressed))
        else:
            self._step_menu(menu_action(frame.pressed, with_pause=self.screen in CLOSED_BY_PAUSE))

    def request_pause(self) -> bool:
        """走行中なら、ポーズを開く。リプレイが動いていれば、止める（どちらも、次の step() を待たない）。ほかの画面では、何もしない（操作のメニューの下の再生は、もう
        止まっている）。返すのは、開いたか、止めたか。タブが隠れたときにも、アプリが呼ぶ。止めた再生は、人が再生を押すまで、止まったまま。"""
        if self.screen == SCREEN_RACE:
            self._push(SCREEN_PAUSE)
            return True
        return self.screen == SCREEN_REPLAY and self._replay.hold()

    # --- 走行 ---
    def _make_world(self, start: StartSpec) -> None:
        """新しい世界を作る（スタート位置に止まった車。周、ベスト、戻した回数も、始めから）。前の世界は手放す。"""
        self._start = start
        self.session = Sim(WORLD_SEED, self._data, start.car, start.track, start.options)
        self._map_the_course(self.session.track)
        self._recorder = replay.Recorder(self.session, self._data)
        self._rolled = 0.0
        self._forget_the_run()

    def _map_the_course(self, course) -> None:
        """略図の元を、コースの表 course（cp_core.track の Track）のものにする。同じコースなら、作り直さない。"""
        if self._course is None or self._course.track_id != course.track_id:
            self._course = CourseMap(course)

    def _forget_the_run(self) -> None:
        """終えた周のタイム、逆向きに走っている長さ、カメラを回す角を、消す。車を、走りの続きでない所へ置いたとき（世界を作った、コース中央へ戻した）に呼ぶ。"""
        self._finished, self._backwards, self._turn = None, 0, 0.0

    def _go_race(self) -> None:
        """画面の操作で、走行へ入る。ペダルは、どちらも、離すまで0。"""
        self._open(SCREEN_RACE)
        self._waiting = tuple(PEDAL_BUTTONS)

    def _let_go(self, frame: InputFrame) -> InputFrame:
        """離すまで0。まだ離していないペダルの、デジタル値だけを0に直した入力フレーム（直す所が無ければ、受け取ったものを、そのまま返す）。

        まだ離していないのは、デジタル値と、重なっているメニューのボタンの、両方が立ったままのとき。
        """
        self._waiting = tuple(name for name in self._waiting if getattr(frame, name) and PEDAL_BUTTONS[name] in frame.held)
        return replace(frame, **dict.fromkeys(self._waiting, 0)) if self._waiting else frame

    def _step_world(self, frame: InputFrame) -> None:
        session = self.session
        gear, progress = session.car.gear, session.laps.progress
        session.step(frame)
        self.events = (*session.lap_events, *gear_events(gear, session.car.gear))
        # 舵の扱い。操作設定の画面が、始めに見せる。どちらの入力も無く、舵が戻っていれば、前の控えのまま。
        if session.control.steer_is_digital:
            self._digital = True
        elif session.control.steer != 0.0:
            self._digital = False
        for event in session.lap_events:
            if event.kind in (EVENT_LAP, EVENT_VOID_LAP):
                self._finished = FinishedLap(session.tick, *session.laps.history[-1])
            elif event.kind == EVENT_RESYNC:
                self._finished = None
        # 逆向き。向きは −π〜π に折り返した値なので、引いた差を、そのまま比べない（コースの向きが、ちょうど ±π の直線がある）。余弦で見る。
        backwards = session.laps.progress < progress and cos(session.car.heading - session.track.pose_at(session.s)[2]) < 0.0
        self._backwards = self._backwards + 1 if backwards else 0
        self._turn = camera.follow_slip(self._chase, self._turn, session.car.vx, session.car.vy)
        self._rolled += session.car.vx / TICK_HZ
        self._recorder.after_tick(session, self._turn)
        if self._recorder.count > replay.COUNT_MIN:  # 次の走行が録れたので、直前の走りを手放す
            self._last_replay = None

    # --- 画面の積み重ね ---
    def _open(self, screen: str) -> None:
        """画面を、screen だけに替える（積み重ねは、全部を閉じる）。カーソルは、始めの項目から。"""
        self._stack = ((screen, 0),)

    def _push(self, screen: str) -> None:
        """いまの画面の上に、screen を開く。カーソルは、始めの項目から。"""
        self._stack = (*self._stack, (screen, 0))

    def _close(self) -> None:
        """いちばん上の画面を閉じる。下の画面のカーソルは、開く前のまま。"""
        self._stack = self._stack[:-1]

    def _point(self, at: int) -> None:
        """いちばん上の画面のカーソルを、at 番目へ。"""
        self._stack = (*self._stack[:-1], (self.screen, at))

    # --- メニュー ---
    def _step_menu(self, action) -> None:
        """メニューの画面で、操作1つを行う。action は、menu_action() の値。"""
        screen, at = self._stack[-1]
        items = self._items(screen)
        item = items[at]
        if action in ("up", "down"):
            self._point(_moved(at, 1 if action == "down" else -1, len(items)))
        elif screen == SCREEN_TITLE:
            if action == "confirm":  # 戻るは、何もしない
                if item == ITEM_OPTIONS:
                    self._push(SCREEN_OPTIONS)
                else:
                    self._open(SCREEN_SELECT)
        elif screen == SCREEN_SELECT:
            self._step_select(action, item)
        elif screen == SCREEN_OPTIONS:
            self._step_options(action, item)
        elif screen == SCREEN_PAUSE:
            if action in ("back", "pause"):  # どちらも「閉じる」。RESUME と同じ
                self._step_pause(ITEM_RESUME)
            elif action == "confirm":
                self._step_pause(item)
        elif screen == SCREEN_REPLAY_MENU:
            if action in ("back", "pause") or (action == "confirm" and item == ITEM_RESUME):
                self._close()
                self._replay.release()  # 開く前に動いていたなら、同じ速さで続ける
            elif action == "confirm":  # EXIT
                self._close()
                self._leave_replay()
        elif action == "back":  # リザルト
            self._open(SCREEN_SELECT)
        elif action == "confirm":
            if item == ITEM_TITLE:
                self._open(SCREEN_TITLE)
            elif item == ITEM_REPLAY:
                self._open_replay()
            else:  # AGAIN。同じ開始の指定で、もう一度
                self._make_world(self._start)
                self._go_race()

    def _step_select(self, action, row: str) -> None:
        if action == "confirm":  # どの行でも、走行へ
            self._save(replace(self._settings, transmission=self._transmission, assist=self._assist, view=self.viewpoint))
            self._make_world(replace(default_start(self._settings, self._controls), car=self._cars[self._car][0]))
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

    # --- リプレイ ---
    def _open_replay(self) -> None:
        """直前の走りを、頭から観返す。いまの画面（リザルト）の上に開く。"""
        self._replay = ReplayScreen(self._last_replay, self._data)
        self._map_the_course(self._replay.playback.moment().track)  # 世界は、無い。コースの表は、再生が持つものから
        self._push(SCREEN_REPLAY)

    def _step_replay(self, action) -> None:
        """リプレイの画面で、操作1つを行い、再生を1 tick進める（画面が替わる操作なら、進めない）。action は、replay_action() の値。"""
        if action == "back":
            self._leave_replay()
        elif action == "pause":
            self._replay.hold()
            self._push(SCREEN_REPLAY_MENU)
        else:
            self._replay.step(action)

    def _leave_replay(self) -> None:
        """いちばん上のリプレイの画面を閉じて、下の画面へ戻る。中身は、手放す（開き直すと、頭から始まる）。"""
        self._replay = None
        self._close()

    # --- 操作設定 ---
    def _level_group(self) -> str:
        """見せている扱いの、段階の組の名（ControlSettings の項目の名）。"""
        return "digital_levels" if self._digital else "analog_levels"

    def _step_options(self, action, row: str) -> None:
        group, step = self._level_group(), 1 if action == "right" else -1
        if action == "back" or (action == "confirm" and row == ROW_BACK):
            self._close_options()
        elif action == "confirm" and row == ROW_PRESET:
            self._edited = replace(self._edited, **{group: getattr(self._presets, group)})
        elif action not in ("left", "right"):  # ほかの行の決定は、何もしない
            return
        elif row == ROW_CONTROL:  # 並びは、左が ANALOG、右が DIGITAL。どちらでも、この行は同じ番号なので、カーソルは動かない
            self._digital = action == "right"
        elif row == ROW_PEDALS:
            self._edited = replace(self._edited, pedals=PEDALS[_moved(PEDALS.index(self._edited.pedals), step, len(PEDALS))])
        elif row in VOLUME_ROWS:
            self._volumes[row] = max(VOLUME_MIN, min(VOLUME_MAX, self._volumes[row] + step))
        elif row == ROW_DRIFT:
            self._drift_camera = ASSIST_VALUES[_moved(ASSIST_VALUES.index(self._drift_camera), step, len(ASSIST_VALUES))]
        elif row in controls.ITEMS:
            levels = list(getattr(self._edited, group))
            at = controls.ITEMS.index(row)
            levels[at] = max(LEVEL_MIN, min(LEVEL_MAX, levels[at] + step))
            self._edited = replace(self._edited, **{group: tuple(levels)})

    def _close_options(self) -> None:
        """操作設定を閉じて、下の画面へ戻る。替えた値を保存し、段階か割り当てが、開いた時と違えば、いまの世界と、いまの走行の開始の指定へも入れる。"""
        changed, self._controls = self._edited != self._controls, self._edited
        self._save(replace(self._settings, **self._volumes, drift_camera=self._drift_camera, view=self.viewpoint))
        if changed:
            swapped = {name: getattr(self._controls, name) for name in SWAPPABLE_OPTIONS}  # 世界が差し替えを受ける項目。操作設定の項目と、同じ名
            if self._start is not None:
                self._start = replace(self._start, options=replace(self._start.options, **swapped))
            if self.session is not None:
                self.session.set_options(replace(self.session.options, **swapped))
        self._close()
        self._point(0)  # 下の画面も、始めの項目から（そのまま決定をくり返せば、走行へ進める）

    def _save(self, settings: Settings) -> None:
        """いまの設定を settings に替えて、保存の係を1回呼ぶ。書けなくても、替えた値で走る。"""
        self._settings = settings
        notice = self._keep(self._settings, self._controls)
        if notice:  # 起動時の文より新しいので、替える。書けたときは、前の文を消さない
            self._notice = notice

    def _step_pause(self, item: str) -> None:
        if item == ITEM_FINISH:
            made = self._recorder.finish()  # 1秒に満たない走りなら None
            self._result = result_view(self.session, self._notice, replay=made is not None)
            self._last_replay = made or self._last_replay  # 短すぎる走りなら、前の、直前の走りを残す（リザルトに、REPLAY は出さない）
            self.session = self._recorder = None
            self._open(SCREEN_RESULT)
        elif item == ITEM_TITLE:  # 録っていたものは、捨てる
            self.session = self._recorder = None
            self._open(SCREEN_TITLE)
        elif item == ITEM_OPTIONS:
            self._push(SCREEN_OPTIONS)
        else:  # RESUME、RETURN TO TRACK、RESTART。どれも、すぐ走行へ戻る
            if item == ITEM_RETURN:
                self.session.return_to_center()
                self._forget_the_run()
                self._recorder.after_recover(self.session)
            elif item == ITEM_RESTART:
                self._make_world(self._start)  # 同じ開始の指定で、新しい世界
            self._go_race()
