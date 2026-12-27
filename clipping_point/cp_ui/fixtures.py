"""見本データ（純Python）。はみ出しの検査（tools/screen_check.py）と巡回（tools/tour.py）で、画面を組み立てるための表示用の値。

変種は2つ。typical は、ふつうの値。extreme は、極端な値（いちばん長くなる文字、いちばん大きい数）。
極端な値でだけ起きるはみ出しがあるので、道具は両方で回す。
build(画面の名, 変種) が、その画面の表示用の値（cp_core.views の型）を返す。知らない画面と変種は KeyError。
画面を足したら、BUILDERS に足す（画面の登録 cp_ui.screens.SCREENS と同じ集まりであることを、突き合わせのテストが見る）。
極端な値は、桁の上限（cp_core.views の TIME_MAX_MS、COUNT_MAX、DIFF_MAX_MS、KMH_MAX、REV_FULL、略図の大きさ、cp_ui.screens の桁）、字数の上限
（cp_core.datadefs の NAME_MAX、ITEM_WORD_MAX）、知らせの文の組（cp_core.storage の NOTICES）、リプレイの長さの上限（cp_core.replay の COUNT_MAX）から導く。

道具（はみ出しの検査、巡回）と、巡回の口は、compose(名, 変種) が返す Canvas を使う。名は canvas_names()：画面の全部と、重ねた組（OVERLAYS）。
重ねた組は、アプリが重ねる画面を、1枚の Canvas に、下から順に組み立てたもの。画面を1つずつ組み立てるだけでは、画面どうしの重なりが見えない。
"""
from dataclasses import replace

from cp_core import replay
from cp_core.camera import CHASE
from cp_core.controls import ANALOG_ITEMS
from cp_core.datadefs import ITEM_WORD_MAX, NAME_MAX
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import BUTTONS, InputFrame
from cp_core.options import LEVEL_MAX, PEDALS_R_STICK, PEDALS_TRIGGER, TRANSMISSION_AT, TRANSMISSION_MT
from cp_core.playback import NORMAL, SPEEDS
from cp_core.profile import VOLUME_MAX
from cp_core.race import HISTORY_MAX
from cp_core.storage import NOTICES
from cp_core.track import MAX_LENGTH_M, SURFACE_ASPHALT, SURFACES
from cp_core.vehicle import REVERSE
from cp_core.views import (
    COUNT_MAX, DIFF_MAX_MS, DM_PER_M, ITEM_AGAIN, ITEM_EXIT, ITEM_RESUME, ITEM_RETURN, ITEM_TIME_ATTACK, ITEM_TITLE, KMH_MAX, MAP_H, MAP_POINTS, MAP_W, REV_FULL,
    ROW_CAR, ROW_PRESET, ROW_TRANSMISSION, TIME_MAX_MS, TIME_RUN, TIME_VOID, CarView, DebugView, LapRow, LevelRow, MapView, OptionsView, PauseView, PerfView, RaceView,
    ReplayMenuView, ReplayView, ResultView, SelectView, TitleView,
)
from cp_ui.canvas import Canvas
from cp_ui.screens import CAMERA_TEXTS, MS_DIGITS, PACE_TEXTS, RATE_DIGITS, RPM_DIGITS, SCREENS, SECONDS_DIGITS, SPEED_DIGITS

VARIANTS = ("typical", "extreme")
# 重ねた組。名 → 重ねる画面（下から順）。アプリが重ねるのは、走行の上のポーズと、リプレイの上の操作のメニューだけ。
OVERLAYS = {"race_pause": ("race", "pause"), "replay_with_menu": ("replay", "replay_menu")}
# 上に画面を重ねている間、画面の状態が渡す値の、替わる所。ポーズの下では、逆向きの知らせを出さない。操作のメニューの下では、再生は、いつも止まっている。
UNDER_A_MENU = {"race": {"wrong_way": False}, "replay": {"paused": True}}
# 極端な値に使う、debug の tick と実描画の回数（7桁。毎秒60 tickで約46時間ぶん）。開発用の表示なので、頭打ちにはしない。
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


# ふつうの値の、調整項目（デジタル操作の5つ）。(項目, 名, 段階1の側の言葉, 段階5の側の言葉, 段階)。字と段階は、実物の定義データの既定と同じ
# （cp_ui からは、定義データを読めないので、手で書く。tests/test_fixtures.py が照らす）。
TYPICAL_LEVELS = (
    ("steer_curve", "STEER CURVE", "LINEAR", "SOFT", 4), ("steer_speed", "STEER SPEED", "SLOW", "FAST", 3), ("speed_lock", "SPEED LOCK", "WIDE", "TIGHT", 4),
    ("counter", "COUNTER", "OFF", "STRONG", 3), ("pedal_speed", "PEDAL SPEED", "SLOW", "FAST", 3),
)


def _options(variant: str) -> OptionsView:
    if variant == "extreme":
        # 行がいちばん多い扱い（アナログ操作）。字は、どれも字数の上限いっぱい。段階と音量も、いちばん大きい値。選んでいるのは、いちばん下の行（知らせに近い）。
        word = "W" * ITEM_WORD_MAX
        rows = tuple(LevelRow(name=name, label=word, low=word, high=word, level=LEVEL_MAX) for name in ANALOG_ITEMS)
        return OptionsView(
            cursor=ROW_PRESET, digital=False, levels=rows, pedals=PEDALS_R_STICK, sfx_volume=VOLUME_MAX, bgm_volume=VOLUME_MAX, drift_camera=False,
            notice=longest_notice(),
        )
    rows = tuple(LevelRow(name=name, label=label, low=low, high=high, level=level) for name, label, low, high, level in TYPICAL_LEVELS)
    return OptionsView(cursor="steer_speed", digital=True, levels=rows, pedals=PEDALS_TRIGGER, sfx_volume=8, bgm_volume=8, drift_camera=True, notice="")


def _pause(variant: str) -> PauseView:
    return PauseView(cursor=ITEM_RETURN if variant == "extreme" else ITEM_RESUME)  # 極端な値は、いちばん長い字の項目を選んでいる


def _result(variant: str) -> ResultView:
    if variant == "extreme":
        rows = tuple(LapRow(number=COUNT_MAX, time_ms=TIME_MAX_MS, valid=True) for _ in range(HISTORY_MAX))
        return ResultView(cursor=ITEM_TITLE, replay=True, best_ms=TIME_MAX_MS, laps=rows, recoveries=COUNT_MAX, notice=longest_notice())
    rows = (LapRow(number=1, time_ms=81_402, valid=True), LapRow(number=2, time_ms=79_950, valid=False), LapRow(number=3, time_ms=75_234, valid=True))
    return ResultView(cursor=ITEM_AGAIN, replay=True, best_ms=75_234, laps=rows, recoveries=1, notice="")


# --- 走行の絵に重ねるもの ---
# ふつうの値の略図。手で書いた、48点（点の数の上限）の閉じた輪（コースのデータからは引けない。実物のコースの略図は、直線の途中の点を外すので、
# これより少ない。tests/test_views.py が見る）。
TYPICAL_LOOP = (
    *((x, 0) for x in range(8, 57, 3)), (60, 2), (63, 6), (64, 10), (64, 14), (64, 18), (63, 22), (60, 26), (56, 28), (52, 28), (48, 28), (44, 28),
    (42, 25), (40, 21), (38, 18), (35, 16), (32, 16), (29, 18), (27, 21), (25, 25), (22, 28), (18, 28), (14, 28), (11, 28), (8, 28),
    (4, 26), (1, 22), (0, 18), (0, 14), (0, 10), (1, 6), (4, 2),
)


def widest_loop() -> tuple:
    """極端な値に使う、略図の点。図の幅と高さ（cp_core.views の MAP_W、MAP_H）を、いっぱいに使う四角。1辺に、同じ数ずつ。"""
    side, right, bottom = MAP_POINTS // 4, MAP_W - 1, MAP_H - 1
    return (
        *((right * k // side, 0) for k in range(side)), *((right, bottom * k // side) for k in range(side)),
        *((right - right * k // side, bottom) for k in range(side)), *((0, bottom - bottom * k // side) for k in range(side)),
    )


def _race(variant: str) -> RaceView:
    if variant == "extreme":
        # 桁をいっぱいに使う。後退では、上げ時の合図は出ないが、合図の棒（赤）も描かせるために、出しておく。自車の点は、図の角。
        corner = MapView(points=widest_loop(), line=(0, -2, 0, 2), height=MAP_H)
        return RaceView(
            lap=COUNT_MAX, time_state=TIME_VOID, time_ms=TIME_MAX_MS, best_ms=TIME_MAX_MS, diff_ms=DIFF_MAX_MS,
            speed_kmh=KMH_MAX, gear=REVERSE, rev=REV_FULL, rev_cue=904, shift_cue=True, abs_active=True, tcs_active=True, counter=True,
            course=corner, car_at=(MAP_W - 1, MAP_H - 1), wrong_way=True,
        )
    loop = MapView(points=TYPICAL_LOOP, line=(8, -2, 8, 2), height=29)
    return RaceView(
        lap=3, time_state=TIME_RUN, time_ms=34_567, best_ms=75_234, diff_ms=-312,
        speed_kmh=148, gear=4, rev=805, rev_cue=904, shift_cue=False, abs_active=False, tcs_active=False, counter=False,
        course=loop, car_at=(30, 17), wrong_way=False,
    )


def longest_replay_ms() -> int:
    """極端な値に使う、リプレイの全体の長さ（ミリ秒）。残す回分の数の上限（cp_core.replay の COUNT_MAX）ぶん。"""
    return (replay.COUNT_MAX - 1) * replay.RATE * 1000 // TICK_HZ


def _replay(variant: str) -> ReplayView:
    if variant == "extreme":
        # いちばん長いカメラの名と、いちばん長い速さの字。終わりで止まっている（案内の行と、止まっている印が出て、進みの棒は、幅いっぱい）。HUDも、桁いっぱい。
        longest_name, longest_pace = (max(texts, key=lambda key: len(texts[key])) for texts in (CAMERA_TEXTS, PACE_TEXTS))
        end = longest_replay_ms()
        return ReplayView(camera=longest_name, speed=longest_pace, paused=True, pos_ms=end, length_ms=end, lap=COUNT_MAX, hud=replace(_race(variant), wrong_way=False))
    # HUDなし。等速で動いていて、始めの3秒は、過ぎている（案内の行は、消えている）。
    return ReplayView(camera=CHASE, speed=SPEEDS[NORMAL], paused=False, pos_ms=52_350, length_ms=241_650, lap=1, hud=None)


def _replay_menu(variant: str) -> ReplayMenuView:
    return ReplayMenuView(cursor=ITEM_EXIT if variant == "extreme" else ITEM_RESUME)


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
BUILDERS = {
    "title": _title, "select": _select, "options": _options, "race": _race, "pause": _pause, "result": _result, "replay": _replay, "replay_menu": _replay_menu,
    "debug": _debug,
}


def screen_names() -> tuple:
    """見本データを組み立てられる画面の名。"""
    return tuple(BUILDERS)


def build(screen: str, variant: str):
    """screen の、variant の見本データ（表示用の値）を返す。知らない画面と変種は KeyError。"""
    if variant not in VARIANTS:
        raise KeyError(variant)
    return BUILDERS[screen](variant)


def views_of(name: str, variant: str) -> tuple:
    """画面か、重ねた組の、下から順の (画面の名, 表示用の値)。画面の状態の並び（cp_core.flow の Flow.view()）と、同じ形。"""
    screens = OVERLAYS.get(name, (name,))
    views = tuple((screen, build(screen, variant)) for screen in screens)
    return tuple((screen, view if screen == screens[-1] else replace(view, **UNDER_A_MENU[screen])) for screen, view in views)


def canvas_names() -> tuple:
    """1枚の Canvas に組み立てる名の全部（登録の順の画面と、重ねた組）。道具と、巡回の口は、これを回す。"""
    return (*SCREENS, *OVERLAYS)


def compose(name: str, variant: str) -> Canvas:
    """画面か、重ねた組（canvas_names() のどれか）を、variant の見本データで、1枚の Canvas に組み立てる。知らない名と変種は KeyError。"""
    canvas = Canvas()
    for screen, view in views_of(name, variant):
        SCREENS[screen](canvas, view)
    return canvas
