"""見本データ（純Python）。はみ出しの検査（tools/screen_check.py）と巡回（tools/tour.py）で、画面を組み立てるための表示用の値。

変種は2つ。typical は、ふつうの値。extreme は、極端な値（いちばん長くなる文字、いちばん大きい数）。
極端な値でだけ起きるはみ出しがあるので、道具は両方で回す。
build(画面の名, 変種) が、その画面の表示用の値（cp_core.views の型）を返す。知らない画面と変種は KeyError。
画面を足したら、BUILDERS に足す（画面の登録 cp_ui.screens.SCREENS と同じ集まりであることを、突き合わせのテストが見る）。
極端な値は、桁の上限（cp_core.views の TIME_MAX_MS と COUNT_MAX、cp_ui.screens の桁）、字数の上限（cp_core.datadefs の NAME_MAX）、
知らせの文の組（cp_core.storage の NOTICES）から導く。
"""
from cp_core.datadefs import NAME_MAX
from cp_core.input_frame import BUTTONS, InputFrame
from cp_core.options import TRANSMISSION_AT, TRANSMISSION_MT
from cp_core.race import HISTORY_MAX
from cp_core.storage import NOTICES
from cp_core.track import MAX_LENGTH_M, SURFACE_ASPHALT, SURFACES
from cp_core.vehicle import REVERSE
from cp_core.views import (
    COUNT_MAX, DM_PER_M, ITEM_AGAIN, ITEM_RESUME, ITEM_RETURN, ITEM_TIME_ATTACK, ITEM_TITLE, ROW_CAR, ROW_TRANSMISSION, TIME_MAX_MS, CarView, DebugView,
    LapRow, PauseView, PerfView, RaceView, ResultView, SelectView, TitleView,
)
from cp_ui.screens import MS_DIGITS, RATE_DIGITS, RPM_DIGITS, SECONDS_DIGITS, SPEED_DIGITS

VARIANTS = ("typical", "extreme")
# 仮の値：極端な値に使う、tick と実描画の回数（7桁。毎秒60 tickで約46時間ぶん）。表示の桁の上限は、まだ決めていない。
# debug を、既定で隠す表示にする段1の「HUD」の区切りで合わせる。
BIGGEST_COUNT = 9_999_999
# 極端な値に使う、速度（km/h）と回転数。debug の桁（cp_ui.screens の SPEED_DIGITS、RPM_DIGITS）を、いっぱいに使う値
# （999 と 99,999。実物の車は、時速213 km、毎分7,200回転まで）。桁を変えると、ここも付いて変わる。
FASTEST_KMH = 10 ** SPEED_DIGITS - 1
HIGHEST_RPM = 10 ** RPM_DIGITS - 1


def longest_notice() -> str:
    """知らせの文の組（cp_core.storage の NOTICES）の、いちばん長い文。同じ長さなら、組の中で先のもの。"""
    return max(NOTICES, key=len)


def longest_surface() -> str:
    """路面の種類（cp_core.track の SURFACES）の、いちばん長い名。同じ長さなら、組の中で先のもの。"""
    return max(SURFACES, key=len)


def farthest_position_dm() -> int:
    """極端な値に使う、位置（0.1 m 刻み）。コースの座標の上限（cp_core.track の MAX_LENGTH_M）の、負の側（符号の分、1字長い）。"""
    return -round(MAX_LENGTH_M * DM_PER_M)


def widest_measured(whole_digits: int) -> int:
    """極端な値に使う、測った値（0.1 刻みの整数）。整数部が whole_digits 桁の、いちばん大きい値（2桁なら 999 ＝ 99.9）。"""
    return 10 ** (whole_digits + 1) - 1


# --- メニュー ---
def _title(variant: str) -> TitleView:
    # ふつうの値は、知らせが無い（保存先が使えて、保存が読めた起動。ブラウザ版の煙テストの筋書き shipped が、この絵の画素の数と比べる）。
    return TitleView(cursor=ITEM_TIME_ATTACK, notice=longest_notice() if variant == "extreme" else "")


def _select(variant: str) -> SelectView:
    if variant == "extreme":
        # 車名は、字数の上限いっぱい。左右の印が、両方出る番号。何台目かは、2桁。
        return SelectView(
            cursor=ROW_CAR, car_name="W" * NAME_MAX, car_number=98, car_count=99, transmission=TRANSMISSION_MT, assist=False, notice=longest_notice(),
        )
    return SelectView(cursor=ROW_TRANSMISSION, car_name="KAZANE", car_number=1, car_count=4, transmission=TRANSMISSION_AT, assist=True, notice="")


def _pause(variant: str) -> PauseView:
    return PauseView(cursor=ITEM_RETURN if variant == "extreme" else ITEM_RESUME)  # 極端な値は、いちばん長い字の項目を選んでいる


def _result(variant: str) -> ResultView:
    if variant == "extreme":
        rows = tuple(LapRow(number=COUNT_MAX, time_ms=TIME_MAX_MS, valid=True) for _ in range(HISTORY_MAX))
        return ResultView(cursor=ITEM_TITLE, best_ms=TIME_MAX_MS, laps=rows, recoveries=COUNT_MAX, notice=longest_notice())
    rows = (LapRow(number=1, time_ms=81_402, valid=True), LapRow(number=2, time_ms=79_950, valid=False), LapRow(number=3, time_ms=75_234, valid=True))
    return ResultView(cursor=ITEM_AGAIN, best_ms=75_234, laps=rows, recoveries=1, notice="")


# --- 走行の絵に重ねるもの ---
def _race(variant: str) -> RaceView:
    if variant == "extreme":
        return RaceView(lap=COUNT_MAX, time_ms=TIME_MAX_MS, best_ms=TIME_MAX_MS, lap_valid=False)
    return RaceView(lap=2, time_ms=34_567, best_ms=75_234, lap_valid=True)


def _perf(variant: str) -> PerfView:
    if variant == "extreme":
        # 処理時間の値は、どれも、debug の桁をいっぱいに使う（99.9 ms、毎秒999.9回、999.9秒）。PAGE も出ている（ブラウザ版）。
        ms, rate, seconds = widest_measured(MS_DIGITS), widest_measured(RATE_DIGITS), widest_measured(SECONDS_DIGITS)
        return PerfView(ms, ms, ms, ms, rate, rate, seconds, seconds)
    # ふつうの値は、デスクトップ版（PAGE は、測れていない）。更新1回が平均0.3 ms、実描画1回が平均2.4 ms、毎秒60回と30回、起動に1.2秒。
    return PerfView(
        update_mean_ms_x10=3, update_max_ms_x10=12, render_mean_ms_x10=24, render_max_ms_x10=41,
        updates_per_s_x10=600, renders_per_s_x10=300, boot_s_x10=12, page_s_x10=None,
    )


def _debug(variant: str) -> DebugView:
    if variant == "extreme":
        # 舵は負（符号の分、1字長い）。アクセルとブレーキは最大。ボタンを10個とも押している。
        frame = InputFrame(
            steer_analog=-1.0, steer_digital=-1, throttle_analog=1.0, throttle_digital=1, brake_analog=1.0, brake_digital=1,
            held=frozenset(BUTTONS), pressed=frozenset(BUTTONS),
        )
        # 車の値は、桁をいっぱいに使う。ギアは後退（R）。位置は、コースの座標の上限の、負の側。路面は、いちばん長い名。作動の印は、3つとも出す。
        far = farthest_position_dm()
        car = CarView(
            speed_kmh=FASTEST_KMH, gear=REVERSE, rpm=HIGHEST_RPM, x_dm=far, z_dm=far, surface=longest_surface(),
            abs_active=True, tcs_active=True, counter=True,
        )
        return DebugView(tick=BIGGEST_COUNT, renders=BIGGEST_COUNT, frame=frame, car=car, perf=_perf(variant))
    # 車は、舗装の上を、3速で走っている。作動の印は、無い。
    frame = InputFrame(steer_analog=0.5, steer_digital=1, throttle_analog=0.3, throttle_digital=1, held=frozenset({"up", "confirm"}))
    car = CarView(
        speed_kmh=87, gear=3, rpm=5200, x_dm=1234, z_dm=-56, surface=SURFACE_ASPHALT, abs_active=False, tcs_active=False, counter=False,
    )
    return DebugView(tick=120, renders=60, frame=frame, car=car, perf=_perf(variant))


# 画面の名ごとの、見本データの作り方。(変種) を受けて、表示用の値を返す。
BUILDERS = {"title": _title, "select": _select, "race": _race, "pause": _pause, "result": _result, "debug": _debug}


def screen_names() -> tuple:
    """見本データを組み立てられる画面の名。"""
    return tuple(BUILDERS)


def build(screen: str, variant: str):
    """screen の、variant の見本データ（表示用の値）を返す。知らない画面と変種は KeyError。"""
    if variant not in VARIANTS:
        raise KeyError(variant)
    return BUILDERS[screen](variant)
