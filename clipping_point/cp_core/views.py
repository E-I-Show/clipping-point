"""画面ごとの、表示用の値の型と、世界から値を作る所（純Python）。決まりは docs/design/stage1.md の「仮の画面とタイムアタック」。

表示用の値は、画面の組み立て（cp_ui.screens）に渡す、書き換えられない値。描く側は、受け取って描くだけにする。作るときに、型と範囲を検査する。
中身は、整数、文字列、真偽と、その組だけ（小数を、描く側で丸めない）。時刻は、ミリ秒の整数。まだ無い時刻は None。
作るのは、画面の状態（cp_core.flow の Flow.view()）。世界の値から作る所（race_view()、result_view()）は、ここに置く。世界は、読むだけ。
選んでいる項目（cursor）は、番号ではなく、項目の名で渡す（画面の側が、並びを、別に持たないように）。並びは、画面ごとの組（TITLE_ITEMS など）。
画面に出す字（TIME ATTACK など）は、画面の組み立ての側が、項目の名から引く。車名だけは、定義データの字を、そのまま渡す。
表示の桁に収まる値：時刻は TIME_MAX_MS、周の数と戻した回数は COUNT_MAX で、作る所が頭打ちにする。型は、上限では例外にしない（ふつうの起動の、
実描画の中で作る。例外になると、ブラウザ版は、エラー表示で止まる）。
仮の表示の値（CarView、PerfView、PlaceholderView）は、まだ cp_core/flow.py にある（アプリを、新しい画面へつなぐときに、ここへ移す）。
"""
from dataclasses import dataclass

from cp_core.fixed_loop import TICK_HZ
from cp_core.options import TRANSMISSIONS

TIME_MAX_MS = 5_999_999  # 表示する時刻の頭打ち（99:59.999）
COUNT_MAX = 999  # 表示する、周の数と、戻した回数の頭打ち（3桁）
# 画面ごとの、項目の名の並び（上から）。始めのカーソルは、いつも頭の項目。頭の項目で決定すれば、走行へ進める並びにする。
TITLE_ITEMS = (ITEM_TIME_ATTACK,) = ("time_attack",)
SELECT_ROWS = (ROW_CAR, ROW_TRANSMISSION, ROW_ASSIST) = ("car", "transmission", "assist")
PAUSE_ITEMS = (ITEM_RESUME, ITEM_RETURN, ITEM_RESTART, ITEM_FINISH, ITEM_TITLE) = ("resume", "return_to_track", "restart", "finish", "title")
RESULT_ITEMS = (ITEM_AGAIN, ITEM_TITLE) = ("again", "title")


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
class RaceView:
    """走行の、周とタイム。世界から作るのは race_view()。"""

    lap: int  # いま走っている周の番号（数えた周＋1）。1以上
    time_ms: int | None  # いまの周の、始まりからの時間。ライン待ちなら None
    best_ms: int | None  # ベスト。まだ無ければ None
    lap_valid: bool  # いまの周が、有効か（コース中央へ戻した周は、無効）

    def __post_init__(self) -> None:
        _number("lap", self.lap)
        _time("time_ms", self.time_ms)
        _time("best_ms", self.best_ms)
        _truth("lap_valid", self.lap_valid)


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

    cursor: str  # 選んでいる項目。RESULT_ITEMS のどれか
    best_ms: int | None  # ベスト。有効な周が無ければ None
    laps: tuple  # 直近の周（LapRow）の組。古い順。1周も終えていなければ空（NO LAP と出す）
    recoveries: int  # コース中央へ戻した回数
    notice: str  # 知らせの1行。無ければ空

    def __post_init__(self) -> None:
        _one_of("cursor", self.cursor, RESULT_ITEMS)
        _time("best_ms", self.best_ms)
        if type(self.laps) is not tuple or any(type(row) is not LapRow for row in self.laps):
            raise TypeError(f"laps={self.laps!r} must be a tuple of LapRow")
        _count("recoveries", self.recoveries)
        _text("notice", self.notice)


# --- 世界から作る ---
def _shown_time(value):
    """表示する時刻。頭打ちにする。まだ無ければ None のまま。"""
    return None if value is None else min(value, TIME_MAX_MS)


def race_view(sim) -> RaceView:
    """世界（cp_core.sim の Sim）の、いまの周とタイム。世界は、書き換えない。

    いまの周の時間は、ラップと同じ丸め（秒の差を1,000倍して、整数に丸める）。周の始まりは、tickの中を補間した時刻なので、周が始まったtickの値は、
    0〜17 ms になる。
    """
    laps = sim.laps
    elapsed = None if laps.lap_start is None else max(0, round((sim.tick / TICK_HZ - laps.lap_start) * 1000.0))
    return RaceView(lap=min(laps.laps + 1, COUNT_MAX), time_ms=_shown_time(elapsed), best_ms=_shown_time(laps.best_ms), lap_valid=laps.lap_valid)


def result_view(sim, notice: str) -> ResultView:
    """世界の、終えた周の値。カーソルは、始めの項目。走行を終えるときに、1度だけ作る（その後、世界は手放す）。"""
    laps = sim.laps
    first = laps.laps - len(laps.history) + 1  # 残っている周のうち、いちばん古いものの番号
    rows = tuple(
        LapRow(number=min(first + index, COUNT_MAX), time_ms=_shown_time(time_ms), valid=valid) for index, (time_ms, valid) in enumerate(laps.history)
    )
    return ResultView(cursor=RESULT_ITEMS[0], best_ms=_shown_time(laps.best_ms), laps=rows, recoveries=min(sim.recoveries, COUNT_MAX), notice=notice)
