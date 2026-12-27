"""画面ごとの、表示用の値の型と、世界から値を作る所（純Python）。決まりは docs/design/stage1.md の「仮の画面とタイムアタック」と「HUD」。

表示用の値は、画面の組み立て（cp_ui.screens）に渡す、書き換えられない値。描く側は、受け取って描くだけにする。作るときに、型と範囲を検査する。
中身は、整数、文字列、真偽と、その組だけ（小数を、描く側で丸めない）。時刻は、ミリ秒の整数。まだ無い時刻は None。
作るのは、画面の状態（cp_core.flow の Flow.view()）。世界の値から作る所（race_view()、result_view()、car_view()）は、ここに置く。世界は、読むだけ。
選んでいる項目（cursor）は、番号ではなく、項目の名で渡す（画面の側が、並びを、別に持たないように）。並びは、画面ごとの組（TITLE_ITEMS など）。
操作設定だけは、見せている扱いで、行が替わる（option_rows()）。
画面に出す字（TIME ATTACK など）は、画面の組み立ての側が、項目の名から引く。車名と、調整項目の名と両端の言葉は、定義データの字を、そのまま渡す。
表示の桁に収まる値：時刻は TIME_MAX_MS、前周との差は DIFF_MAX_MS、周の数と戻した回数は COUNT_MAX、速度は KMH_MAX で、作る所が頭打ちにする。型は、
上限では例外にしない（ふつうの起動の、実描画の中で作る。例外になると、ブラウザ版は、エラー表示で止まる）。

走行の値（RaceView。HUD）は、世界のほかに、画面の状態が持つ3つの物から作る：コース略図（CourseMap。世界を作るときに、コースの表から1度だけ作る）、
直近に終えた周（cp_core.race の FinishedLap）、逆向きに走っているか。リプレイの画面の値（ReplayView。作るのは cp_core.replay_screen）も、HUDを出すときは、
同じ RaceView を1つ持つ（世界の代わりに、その時点の値から、同じ race_view() で作る）。略図は、小数の縮尺と原点を自分の中に持ち、表示用の値へは、画素の整数だけを渡す。

開発用の表示 debug の値（DebugView と、その中の CarView、PerfView）だけは、アプリが作る（実描画の回数と、処理時間を、ロジックは持たないため）。
処理時間の値の型（PerfView）は、整数か None（測れていない）だけを持つ。測るのは cp_app（実時間を読むのは、そこだけ）。測った値を、表示の
0.1 刻みの整数にして、桁いっぱいで頭打ちにするのは capped_tenths()。
"""
from dataclasses import dataclass
from math import cos, sin

from cp_core.camera import REPLAY_CAMERAS
from cp_core.controls import ANALOG_ITEMS, DIGITAL_ITEMS
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import InputFrame
from cp_core.options import LEVEL_MAX, LEVEL_MIN, PEDALS, TRANSMISSIONS
from cp_core.playback import SPEEDS
from cp_core.profile import VOLUME_MAX, VOLUME_MIN
from cp_core.race import FinishedLap
from cp_core.track import SURFACES

TIME_MAX_MS = 5_999_999  # 表示する時刻の頭打ち（99:59.999）
DIFF_MAX_MS = 99_999  # 表示する、前周との差の頭打ち（±99.999）
COUNT_MAX = 999  # 表示する、周の数と、戻した回数の頭打ち（3桁）
KMH_MAX = 999  # HUDに表示する、速度（km/h）の頭打ち（3桁）
KMH_PER_M_S = 3.6  # 速さ（m/s）を、表示の km/h にする
DM_PER_M = 10  # 位置（m）を、表示の 0.1 m 刻みの整数にする
REV_FULL = 1000  # タコメーターの右端。回転数を、上限（車の redline_rpm）に対する千分率にする
DONE_TICKS = 3 * TICK_HZ  # 周を終えてから、終えた周のタイムを出し続ける長さ（tick）。終えたtickを T として、T から T＋DONE_TICKS−1 まで
# HUDのタイムの、時刻の種類：ライン待ち（時刻は無い）、いまの周、無効の周（いまの周か、終えたばかりの周）、終えたばかりの有効な周。
TIME_STATES = (TIME_WAIT, TIME_RUN, TIME_VOID, TIME_DONE) = ("wait", "run", "void", "done")
# コース略図。中心線を引く点の数（1周を等しく割る）と、図の大きさの上限（画素）。縦横は同じ縮尺なので、どちらかの向きだけが、いっぱいになる。
MAP_POINTS = 48
MAP_W, MAP_H = 66, 42
MAP_LINE_HALF = 2  # スタートラインの印の、中心線から片側への長さ（画素）
# 画面ごとの、項目の名の並び（上から）。始めのカーソルは、いつも頭の項目。走行へ向かう道の画面（タイトル、選択、操作設定、ポーズ、リザルト）は、頭の項目のまま
# 決定をくり返せば、走行へ進む並びにする。リザルトの並びは result_items()。
TITLE_ITEMS = (ITEM_TIME_ATTACK, ITEM_OPTIONS) = ("time_attack", "options")
SELECT_ROWS = (ROW_CAR, ROW_TRANSMISSION, ROW_ASSIST) = ("car", "transmission", "assist")
PAUSE_ITEMS = (ITEM_RESUME, ITEM_RETURN, ITEM_RESTART, ITEM_OPTIONS, ITEM_FINISH, ITEM_TITLE) = (
    "resume", "return_to_track", "restart", "options", "finish", "title",
)
ITEM_AGAIN, ITEM_REPLAY = "again", "replay"  # リザルトの項目。もう1つは ITEM_TITLE
REPLAY_MENU_ITEMS = (ITEM_RESUME, ITEM_EXIT) = ("resume", "exit")  # リプレイの、操作のメニュー
# 操作設定の行のうち、調整項目でないもの。音量の2つと、滑りに合わせるカメラは、設定（cp_core.profile の Settings）の項目と、同じ名。並びは option_rows()。
ROW_BACK, ROW_CONTROL, ROW_PEDALS, ROW_SFX, ROW_BGM, ROW_DRIFT, ROW_PRESET = "back", "control", "pedals", "sfx_volume", "bgm_volume", "drift_camera", "preset"
VOLUME_ROWS = (ROW_SFX, ROW_BGM)


def option_rows(digital: bool) -> tuple:
    """操作設定の行の並び（上から）。調整項目は、いま見せている扱い（digital が真なら、デジタル操作）で意味のあるものだけ。"""
    return (ROW_BACK, ROW_CONTROL, *(DIGITAL_ITEMS if digital else ANALOG_ITEMS), ROW_PEDALS, *VOLUME_ROWS, ROW_DRIFT, ROW_PRESET)


def result_items(replay: bool) -> tuple:
    """リザルトの項目の並び（上から）。replay は、いま終えた走りを、観返せるか（録れていれば真）。"""
    return (ITEM_AGAIN, ITEM_REPLAY, ITEM_TITLE) if replay else (ITEM_AGAIN, ITEM_TITLE)


# --- 検査 ---
def _whole(name: str, value) -> int:
    """整数。bool と小数は受けない。"""
    if type(value) is not int:
        raise TypeError(f"{name}={value!r} must be int (bool and float are not accepted)")
    return value


def _count(name: str, value) -> int:
    """0以上の整数。bool と小数は受けない。"""
    if _whole(name, value) < 0:
        raise ValueError(f"{name}={value!r} must be >= 0")
    return value


def _number(name: str, value) -> int:
    """1以上の整数（周の番号）。"""
    if _whole(name, value) < 1:
        raise ValueError(f"{name}={value!r} must be >= 1")
    return value


def _time(name: str, value) -> None:
    """時刻（ミリ秒の整数。0以上）か、None（まだ無い）。"""
    if value is not None:
        _count(name, value)


def _truth(name: str, value) -> None:
    if type(value) is not bool:
        raise TypeError(f"{name}={value!r} must be bool")


def _text(name: str, value) -> str:
    if type(value) is not str:
        raise TypeError(f"{name}={value!r} must be str")
    return value


def _one_of(name: str, value, allowed: tuple) -> None:
    if _text(name, value) not in allowed:
        raise ValueError(f"{name}={value!r} must be one of {allowed}")


def _between(name: str, value, low: int, high: int) -> None:
    """low 以上 high 以下の整数。"""
    if not low <= _whole(name, value) <= high:
        raise ValueError(f"{name}={value!r} must be in {low}..{high}")


def _gear(value) -> None:
    """ギア。0は無い。"""
    if _whole("gear", value) == 0:
        raise ValueError("gear=0 is not a gear (reverse is -1, forward gears start at 1)")


def _pixel(name: str, value) -> None:
    """図の中の点 (x, y)。どちらも、0以上の整数。"""
    if type(value) is not tuple or len(value) != 2:
        raise TypeError(f"{name}={value!r} must be a point (x, y)")
    for part in value:
        _count(name, part)


# --- 型 ---
@dataclass(frozen=True, slots=True, kw_only=True)
class TitleView:
    """タイトル。"""

    cursor: str  # 選んでいる項目。TITLE_ITEMS のどれか
    notice: str  # 保存についての知らせの1行（文は cp_core/storage.py の NOTICES）。無ければ空

    def __post_init__(self) -> None:
        _one_of("cursor", self.cursor, TITLE_ITEMS)
        _text("notice", self.notice)


@dataclass(frozen=True, slots=True, kw_only=True)
class SelectView:
    """仮の選択。行は SELECT_ROWS。"""

    cursor: str  # 選んでいる行。SELECT_ROWS のどれか
    car_name: str  # 選んでいる車の、表示名（定義データの name）
    car_number: int  # その車が、並びの何台目か（1から）
    car_count: int  # 選べる車の数。car_number が、1か、この数なら、その先へは動かない（端で止まる）
    transmission: str  # 変速の方式。cp_core.options の TRANSMISSIONS のどれか
    assist: bool  # アシスト。ON が真
    notice: str  # 知らせの1行。無ければ空

    def __post_init__(self) -> None:
        _one_of("cursor", self.cursor, SELECT_ROWS)
        if not _text("car_name", self.car_name):
            raise ValueError("car_name must not be empty")
        if _number("car_number", self.car_number) > _number("car_count", self.car_count):
            raise ValueError(f"car_number={self.car_number!r} is beyond car_count={self.car_count!r}")
        _one_of("transmission", self.transmission, TRANSMISSIONS)
        _truth("assist", self.assist)
        _text("notice", self.notice)


@dataclass(frozen=True, slots=True, kw_only=True)
class LevelRow:
    """操作設定の、調整項目1つ。字は、定義データ（表 assists）のもの。"""

    name: str  # 項目の名。cp_core.controls の ITEMS のどれか
    label: str  # 画面に出す名
    low: str  # 段階1の側の言葉
    high: str  # 段階5の側の言葉
    level: int  # 段階（1〜5）

    def __post_init__(self) -> None:
        for name in ("name", "label", "low", "high"):
            if not _text(name, getattr(self, name)):
                raise ValueError(f"{name} must not be empty")
        _between("level", self.level, LEVEL_MIN, LEVEL_MAX)


@dataclass(frozen=True, slots=True, kw_only=True)
class OptionsView:
    """操作設定。行は option_rows(digital)。"""

    cursor: str  # 選んでいる行。option_rows(digital) のどれか
    digital: bool  # 見せている扱い。DIGITAL が真、ANALOG が偽
    levels: tuple  # その扱いで意味のある調整項目（LevelRow）の組。並びは、行の並びと同じ
    pedals: str  # ペダルの割り当て。cp_core.options の PEDALS のどれか
    sfx_volume: int  # 効果音の音量（0〜10）
    bgm_volume: int  # BGMの音量（0〜10）
    drift_camera: bool  # 滑りに合わせるカメラ。ON が真
    notice: str  # 知らせの1行。無ければ空

    def __post_init__(self) -> None:
        _truth("digital", self.digital)
        _truth("drift_camera", self.drift_camera)
        _one_of("cursor", self.cursor, option_rows(self.digital))
        if type(self.levels) is not tuple or any(type(row) is not LevelRow for row in self.levels):
            raise TypeError(f"levels={self.levels!r} must be a tuple of LevelRow")
        names = tuple(row.name for row in self.levels)
        if names != (DIGITAL_ITEMS if self.digital else ANALOG_ITEMS):
            raise ValueError(f"levels has the items {names}, which are not the ones of digital={self.digital!r}")
        _one_of("pedals", self.pedals, PEDALS)
        for name in VOLUME_ROWS:
            _between(name, getattr(self, name), VOLUME_MIN, VOLUME_MAX)
        _text("notice", self.notice)


@dataclass(frozen=True, slots=True, kw_only=True)
class MapView:
    """コース略図（HUD）の、動かない所。図の左上が (0, 0)、右が +x（コースの +x）、下が +y（コースの −z）の、画素の整数。作るのは CourseMap。"""

    points: tuple  # 中心線の点 (x, y) の組。コースの向きに並ぶ。最後の点は、頭の点へつなぐ。多くて MAP_POINTS 個（直線の途中の点は、外してある）
    line: tuple  # スタートラインの印。両端の (x1, y1, x2, y2)。図から、少しはみ出すことがある
    height: int  # 図の高さ（画素。1以上、MAP_H 以下）。幅は、いつも MAP_W

    def __post_init__(self) -> None:
        if type(self.points) is not tuple or not self.points:
            raise TypeError(f"points={self.points!r} must be a tuple with at least one point")
        for point in self.points:
            _pixel("points", point)
        if type(self.line) is not tuple or len(self.line) != 4 or any(type(value) is not int for value in self.line):
            raise TypeError(f"line={self.line!r} must be a tuple of 4 int")
        _number("height", self.height)


@dataclass(frozen=True, slots=True, kw_only=True)
class RaceView:
    """走行（HUD）。世界から作るのは race_view()。"""

    # --- 周とタイム ---
    lap: int  # いま走っている周の番号（数えた周＋1）。1以上
    time_state: str  # 出す時刻の種類。TIME_STATES のどれか
    time_ms: int | None  # 出す時刻。いまの周の、始まりからの時間か、終えたばかりの周のラップ。ライン待ち（TIME_WAIT）のときだけ None
    best_ms: int | None  # ベスト。まだ無ければ None
    diff_ms: int | None  # 前周との差（直近の有効な周 − その前の有効な周）。負は、速くなった。2つ無ければ None
    # --- 車の値 ---
    speed_kmh: int  # 速度（km/h）。0以上
    gear: int  # ギア。後退は −1（表示は R）。前進は1〜。0は無い
    rev: int  # 回転数の、上限に対する千分率。0〜REV_FULL
    rev_cue: int  # 同じ千分率での、上げ時の合図の回転数
    shift_cue: bool  # 上げ時の合図を出すか（上げられるギアで、回転数が、合図の回転数を超えている）
    abs_active: bool  # アシストが、ブレーキを絞っている
    tcs_active: bool  # アシストが、アクセルを絞っている
    counter: bool  # カウンターの緩和で、舵の上限を広げている
    # --- コース ---
    course: MapView  # コース略図
    car_at: tuple  # 略図の中の、自車の点の真ん中 (x, y)。略図と同じ座標
    wrong_way: bool  # 逆向きに走っている

    def __post_init__(self) -> None:
        _number("lap", self.lap)
        _one_of("time_state", self.time_state, TIME_STATES)
        _time("time_ms", self.time_ms)
        if (self.time_ms is None) is not (self.time_state == TIME_WAIT):
            raise ValueError(f"time_ms={self.time_ms!r} does not go with time_state={self.time_state!r}")
        _time("best_ms", self.best_ms)
        if self.diff_ms is not None:
            _whole("diff_ms", self.diff_ms)
        for name in ("speed_kmh", "rev", "rev_cue"):
            _count(name, getattr(self, name))
        _gear(self.gear)
        for name in ("shift_cue", "abs_active", "tcs_active", "counter", "wrong_way"):
            _truth(name, getattr(self, name))
        if type(self.course) is not MapView:
            raise TypeError(f"course must be a MapView, got {type(self.course).__name__}")
        _pixel("car_at", self.car_at)


@dataclass(frozen=True, slots=True, kw_only=True)
class PauseView:
    """ポーズ。走行の上に重ねる。"""

    cursor: str  # 選んでいる項目。PAUSE_ITEMS のどれか

    def __post_init__(self) -> None:
        _one_of("cursor", self.cursor, PAUSE_ITEMS)


@dataclass(frozen=True, slots=True, kw_only=True)
class LapRow:
    """リザルトの、周1つ。"""

    number: int  # 周の番号（1から）
    time_ms: int  # ラップ
    valid: bool  # 有効か。無効の周（コース中央へ戻した周）は、時刻の代わりに VOID と出す

    def __post_init__(self) -> None:
        _number("number", self.number)
        _count("time_ms", self.time_ms)
        _truth("valid", self.valid)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResultView:
    """リザルト。終えた走行の値。世界から作るのは result_view()。"""

    cursor: str  # 選んでいる項目。result_items(replay) のどれか
    replay: bool  # いま終えた走りを、観返せるか。真なら、項目に REPLAY が並ぶ
    best_ms: int | None  # ベスト。有効な周が無ければ None
    laps: tuple  # 直近の周（LapRow）の組。古い順。1周も終えていなければ空（NO LAP と出す）
    recoveries: int  # コース中央へ戻した回数
    notice: str  # 知らせの1行。無ければ空

    def __post_init__(self) -> None:
        _truth("replay", self.replay)
        _one_of("cursor", self.cursor, result_items(self.replay))
        _time("best_ms", self.best_ms)
        if type(self.laps) is not tuple or any(type(row) is not LapRow for row in self.laps):
            raise TypeError(f"laps={self.laps!r} must be a tuple of LapRow")
        _count("recoveries", self.recoveries)
        _text("notice", self.notice)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplayView:
    """リプレイの画面。3Dの絵に重ねる、再生の帯と、HUD。作るのは cp_core.replay_screen の ReplayScreen.view()。"""

    camera: str  # カメラの名。cp_core.camera の REPLAY_CAMERAS のどれか
    speed: int  # 1 tickに進む量。cp_core.playback の SPEEDS のどれか
    paused: bool  # 止まっているか
    pos_ms: int  # いまの時刻（ミリ秒。録った頭が0）。length_ms 以下
    length_ms: int  # 全体の長さ（ミリ秒）
    lap: int  # いまの周の番号（1から）
    hud: RaceView | None  # HUDを出すときだけ。逆向きの知らせは、いつも偽

    def __post_init__(self) -> None:
        _one_of("camera", self.camera, REPLAY_CAMERAS)
        if _whole("speed", self.speed) not in SPEEDS:
            raise ValueError(f"speed={self.speed!r} must be one of {SPEEDS}")
        _truth("paused", self.paused)
        if _count("pos_ms", self.pos_ms) > _count("length_ms", self.length_ms):
            raise ValueError(f"pos_ms={self.pos_ms!r} is beyond length_ms={self.length_ms!r}")
        _number("lap", self.lap)
        if self.hud is not None and type(self.hud) is not RaceView:
            raise TypeError(f"hud must be a RaceView or None, got {type(self.hud).__name__}")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplayMenuView:
    """リプレイの、操作のメニュー。リプレイの画面の上に重ねる。"""

    cursor: str  # 選んでいる項目。REPLAY_MENU_ITEMS のどれか

    def __post_init__(self) -> None:
        _one_of("cursor", self.cursor, REPLAY_MENU_ITEMS)


# --- 開発用の表示（debug）の型 ---
@dataclass(frozen=True)
class CarView:
    """debug の、車の値（表示用の値の一部）。整数、文字列、真偽だけ。作るときに、型と範囲を検査する。世界から作るのは car_view()。"""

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
            _truth(name, getattr(self, name))
        _count("speed_kmh", self.speed_kmh)
        _gear(self.gear)
        _count("rpm", self.rpm)
        _whole("x_dm", self.x_dm)
        _whole("z_dm", self.z_dm)
        if type(self.surface) is not str or self.surface not in SURFACES:
            raise ValueError(f"surface={self.surface!r} must be one of {SURFACES}")


@dataclass(frozen=True)
class PerfView:
    """debug の、処理時間の値（表示用の値の一部）。どれも、0.1 刻みの整数（123 は 12.3）か、None（測れていない）。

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
class DebugView:
    """開発用の表示。走行の画面を、HUD（RaceView）の代わりに、アプリが差し替える。作るときに、型と範囲を検査する。どの項目も省けない。

    作るのは cp_app/app.py（世界のtick、実描画の回数、直近の入力フレーム、車の値、処理時間の値から）。
    renders（実描画の回数）と perf（処理時間）は、実時間で決まる値。表示にだけ使い、世界へ戻さない。実機で、人が読んで知らせるための表示。
    """

    tick: int  # 世界のtick
    renders: int  # 実描画の回数。表示にだけ使う
    frame: InputFrame  # 直近の入力フレーム（画面の状態へ渡す前のもの。離すまで0を掛けていない）
    car: CarView  # 車の値
    perf: PerfView  # 処理時間の値。表示にだけ使う

    def __post_init__(self) -> None:
        _count("tick", self.tick)
        _count("renders", self.renders)
        for name, kind in (("frame", InputFrame), ("car", CarView), ("perf", PerfView)):
            if not isinstance(getattr(self, name), kind):
                raise TypeError(f"{name} must be of the type {kind.__name__}, got {type(getattr(self, name)).__name__}")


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


# --- 世界から作る ---
def car_view(sim) -> CarView:
    """世界（cp_core.sim の Sim）の、いまの状態から、debug の車の値を作る。世界は、書き換えない。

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


def _shown_time(value):
    """表示する時刻。頭打ちにする。まだ無ければ None のまま。"""
    return None if value is None else min(value, TIME_MAX_MS)


def _corners(points: list) -> tuple:
    """閉じた輪の点の並びから、前と次の点を結ぶ線の上に、ちょうどある点（直線の途中）を外す。描く線の数が減り、絵は変わらない。頭の点は、残す。"""
    kept = [points[0]]
    for (x, y), (next_x, next_y) in zip(points[1:], (*points[2:], points[0])):
        dx, dy, ahead_x, ahead_y = x - kept[-1][0], y - kept[-1][1], next_x - x, next_y - y
        if dx * ahead_y != dy * ahead_x or dx * ahead_x + dy * ahead_y < 0:  # 曲がる所か、折り返す所
            kept.append((x, y))
    return tuple(kept)


class CourseMap:
    """コース略図の元。コースの表から1度だけ作り、画面の状態（cp_core.flow）が持つ。中心線を、MAP_W × MAP_H の図に、縦横同じ縮尺で収める。

    +z を上に描く（画面の y は下が正なので、z の向きを裏返す。裏返さないと、鏡写しの図になる）。小数（縮尺と、図の左上の位置）は、この中だけで使い、
    外へ渡すのは、画素の整数（view と、car_at() の点）だけ。
    """

    __slots__ = ("track_id", "view", "_left", "_top", "_scale")

    def __init__(self, track) -> None:
        """track は、コースの表（cp_core.track の Track）。"""
        samples = [track.sample(index)[:2] for index in range(track.n)]
        xs, zs = [x for x, _ in samples], [z for _, z in samples]
        wide, tall = max(xs) - min(xs), max(zs) - min(zs)
        self.track_id = track.track_id
        self._scale = min((MAP_W - 1) / wide, (MAP_H - 1) / tall)  # 1 m が何画素か
        self._left = min(xs) - 0.5 * ((MAP_W - 1) / self._scale - wide)  # 図の左端の x（m）。横が余れば、左右の真ん中に置く
        self._top = max(zs)  # 図の上端の z（m）
        gap = track.length / MAP_POINTS
        points = _corners([self._pixels(*track.pose_at(track.line_s + gap * index)[:2]) for index in range(MAP_POINTS)])  # 頭の点は、スタートラインの上
        # スタートラインの印。中心線の点から、コースと直角の向き（左の法線は (−sin h, cos h)。画面では、縦を裏返す）へ、両側に。
        heading, (x, y) = track.pose_at(track.line_s)[2], points[0]
        dx, dy = round(-sin(heading) * MAP_LINE_HALF), round(-cos(heading) * MAP_LINE_HALF)
        self.view = MapView(points=points, line=(x - dx, y - dy, x + dx, y + dy), height=round(tall * self._scale) + 1)

    def _pixels(self, x: float, z: float) -> tuple:
        """平面の位置 (x, z)（m）の、図の中の画素。図の外へ出ることもある。"""
        return round((x - self._left) * self._scale), round((self._top - z) * self._scale)

    def car_at(self, x: float, z: float) -> tuple:
        """自車の位置 (x, z)（m）の、図の中の点。図の内に抑える（コースの外の、壁ぎわを走っても、囲みから、はみ出さない）。"""
        column, row = self._pixels(x, z)
        return max(0, min(MAP_W - 1, column)), max(0, min(self.view.height - 1, row))


def _shown_lap(sim, finished: FinishedLap | None) -> tuple:
    """HUDに出す時刻。返すのは (時刻の種類, ミリ秒)。周を終えてから DONE_TICKS の間は、終えた周のラップ。その後は、いまの周。

    いまの周の時間は、ラップと同じ丸め（秒の差を1,000倍して、整数に丸める）。周の始まりは、tickの中を補間した時刻なので、周が始まったtickの値は、
    0〜17 ms になる。
    """
    if finished is not None and sim.tick - finished.tick < DONE_TICKS:
        return TIME_DONE if finished.valid else TIME_VOID, finished.time_ms
    laps = sim.laps
    if laps.lap_start is None:
        return TIME_WAIT, None
    return TIME_RUN if laps.lap_valid else TIME_VOID, max(0, round((sim.tick / TICK_HZ - laps.lap_start) * 1000.0))


def _diff_ms(history: tuple):
    """前周との差（ミリ秒。±DIFF_MAX_MS で頭打ち）。history は、直近の周の（ミリ秒, 有効か）の組。有効な周だけを見て、2つ無ければ None。"""
    times = [time_ms for time_ms, valid in history if valid]
    return max(-DIFF_MAX_MS, min(DIFF_MAX_MS, times[-1] - times[-2])) if len(times) > 1 else None


def _rev(rpm: float, redline_rpm: float) -> int:
    """回転数の、上限に対する千分率。0〜REV_FULL に抑える。"""
    return max(0, min(REV_FULL, round(rpm / redline_rpm * REV_FULL)))


def race_view(sim, course: CourseMap, finished: FinishedLap | None, wrong_way: bool) -> RaceView:
    """世界（cp_core.sim の Sim）の、いまの走行の値（HUD）。世界は、書き換えない。

    course は、このコースの略図の元。finished は、直近に終えた周（無ければ None）。wrong_way は、逆向きに走っているか。どれも、画面の状態が持つ。
    作動の印（ABS、TCS、カウンター）は、直近のtickの、操作補正の指令（Sim.command）から取る。
    """
    laps, car, spec, command = sim.laps, sim.car, sim.spec, sim.command
    time_state, time_ms = _shown_lap(sim, finished)
    rev, rev_cue = _rev(car.rpm, spec.redline_rpm), _rev(spec.shift_cue_rpm, spec.redline_rpm)
    return RaceView(
        lap=min(laps.laps + 1, COUNT_MAX), time_state=time_state, time_ms=_shown_time(time_ms), best_ms=_shown_time(laps.best_ms), diff_ms=_diff_ms(laps.history),
        speed_kmh=min(KMH_MAX, round(car.speed * KMH_PER_M_S)), gear=car.gear, rev=rev, rev_cue=rev_cue,
        shift_cue=0 < car.gear < spec.n_gears and rev > rev_cue,  # いちばん上のギアと、後退では、上げられない
        abs_active=command.abs_active, tcs_active=command.tcs_active, counter=command.counter,
        course=course.view, car_at=course.car_at(car.x, car.z), wrong_way=wrong_way,
    )


def result_view(sim, notice: str, replay: bool) -> ResultView:
    """世界の、終えた周の値。カーソルは、始めの項目。走行を終えるときに、1度だけ作る（その後、世界は手放す）。replay は、その走りが録れたか。"""
    laps = sim.laps
    first = laps.laps - len(laps.history) + 1  # 残っている周のうち、いちばん古いものの番号
    rows = tuple(
        LapRow(number=min(first + index, COUNT_MAX), time_ms=_shown_time(time_ms), valid=valid) for index, (time_ms, valid) in enumerate(laps.history)
    )
    return ResultView(
        cursor=result_items(replay)[0], replay=replay, best_ms=_shown_time(laps.best_ms), laps=rows, recoveries=min(sim.recoveries, COUNT_MAX), notice=notice,
    )
