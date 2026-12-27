"""画面の組み立て（cp_ui.screens）のテスト。Pyxelは使わない。"""
import ast
import dataclasses

import pytest

import input_reference
import scripted
from conftest import ROOT
from cp_core import camera, palette, playback, storage, views
from cp_core.flow import SCREEN_NAMES
from cp_core.input_frame import BUTTONS, NEUTRAL, InputFrame
from cp_core.vehicle import REVERSE
from cp_core.views import (
    PERF_NOT_MEASURED, CarView, DebugView, LapRow, OptionsView, PauseView, PerfView, RaceView, ReplayMenuView, ReplayView, ResultView, SelectView, TitleView, car_view,
)
from cp_ui import fixtures, screens
from cp_ui.canvas import FONT_H, SCREEN_BOX, SCREEN_H, SCREEN_W, Canvas
from cp_ui.check import find_violations
from cp_ui.digits import big_text, big_text_width
from cp_ui.screens import COL_BACK, SCREENS, TITLE, build_debug, car_lines, perf_lines, time_text

APP_PY = ROOT / "clipping_point" / "cp_app" / "app.py"
# いちばん長くなる入力フレーム。舵は負（符号の分、1字長い）、10個のボタンを全部押している。
EVERYTHING = InputFrame(
    steer_analog=-1.0, steer_digital=-1, throttle_analog=1.0, throttle_digital=1, brake_analog=1.0, brake_digital=1,
    held=frozenset(BUTTONS), pressed=frozenset(BUTTONS),
)
# ふつうの車の値と、いちばん長くなる車の値（見本データの極端な値と同じ）。
CAR = CarView(speed_kmh=87, gear=3, rpm=5200, x_dm=1234, z_dm=-56, surface="asphalt", abs_active=False, tcs_active=False, counter=False)
FAR_CAR = fixtures.build("debug", "extreme").car
# ふつうの処理時間の値と、いちばん長くなる処理時間の値（見本データの極端な値と同じ）。
PERF = PerfView(3, 12, 24, 41, 600, 300, 12, None)
WIDEST_PERF = fixtures.build("debug", "extreme").perf
# debug の文字の並び。題 → tick → 実描画の回数 → 処理時間の2行 → 入力の値の2行 → 車の値の2行。
TEXT_COUNT = 9
PERF_AT, INPUT_AT, HELD_AT, CAR_AT = 3, 5, 6, 7
# HUDが、隠さない範囲（左端, 上端, 右端, 下端）。道路と車が写る、画面の真ん中の、下まで。逆向きの知らせだけは、この上のほうに出る。
CLEAR_ROAD = (80, 0, 232, SCREEN_H)


def debug_canvas(tick: int = 120, renders: int = 60, frame: InputFrame = NEUTRAL, car: CarView = CAR, perf: PerfView = PERF) -> Canvas:
    canvas = Canvas()
    build_debug(canvas, DebugView(tick, renders, frame, car, perf))
    return canvas


def debug_commands(*args, **kwargs) -> list:
    return debug_canvas(*args, **kwargs).commands


def texts_in(canvas: Canvas, box: str = "") -> list:
    """文字の命令の、文字の並び。box があれば、その名の囲みに直に入ったものだけ。"""
    return [
        command.text for command in canvas.commands
        if command.kind == "text" and (not box or command.box != SCREEN_BOX and canvas.boxes[command.box].name == box)
    ]


def texts(*args, **kwargs) -> list:
    return texts_in(debug_canvas(*args, **kwargs))


def screen_canvas(screen: str, view) -> Canvas:
    canvas = Canvas()
    SCREENS[screen](canvas, view)
    return canvas


def test_screens_debug_shows_title_tick_and_render_count():
    assert texts(120, 60)[:3] == [TITLE, "TICK 120", "RENDER 60"]


def test_screens_debug_follows_the_given_numbers():
    assert texts(7, 3)[1:3] == ["TICK 7", "RENDER 3"]


def test_screens_debug_has_two_lines_for_the_input_frame():
    assert len(texts()) == TEXT_COUNT
    values, held = texts()[INPUT_AT:INPUT_AT + 2]
    assert values == "STEER A    +0 D +0  THROTTLE A    0 D 0  BRAKE A    0 D 0"
    assert held == "HELD -"


# --- 処理時間の2行 ---
def test_screens_debug_has_two_lines_for_the_measured_times_after_the_counts():
    # 並びの順：題 → tick と実描画の回数 → 処理時間の2行。
    times, rates = texts()[PERF_AT:PERF_AT + 2]
    assert times == "UPDATE MS AVG  0.3 MAX  1.2  RENDER MS AVG  2.4 MAX  4.1"
    assert rates == "PER SEC UPDATE  60.0 RENDER  30.0  BOOT S   1.2  PAGE S     -"
    assert (times, rates) == perf_lines(PERF)
    assert texts()[:PERF_AT] == [TITLE, "TICK 120", "RENDER 60"]


def test_screens_perf_lines_show_a_dash_for_what_is_not_measured():
    # 測れていない間（最初の数tick）と、デスクトップ版の PAGE は、「-」を、同じ幅で出す。
    assert perf_lines(PERF_NOT_MEASURED) == (
        "UPDATE MS AVG    - MAX    -  RENDER MS AVG    - MAX    -",
        "PER SEC UPDATE     - RENDER     -  BOOT S     -  PAGE S     -",
    )
    assert screens.NOT_MEASURED == "-"
    with_page = PerfView(0, 0, 0, 0, 0, 0, 0, 45)
    assert perf_lines(with_page)[1] == "PER SEC UPDATE   0.0 RENDER   0.0  BOOT S   0.0  PAGE S   4.5"


@pytest.mark.parametrize("value, text", [(0, "0.0"), (5, "0.5"), (10, "1.0"), (123, "12.3"), (999, "99.9")])
def test_screens_measured_times_are_written_from_whole_tenths(value, text):
    # 0.1 刻みの整数を、整数だけで、小数第1位までの字にする（描く側で、小数を丸めない）。
    assert perf_lines(PerfView(value, None, None, None, None, None, None, None))[0].startswith("UPDATE MS AVG " + text.rjust(4) + " MAX")


def test_screens_perf_lines_keep_their_width_up_to_the_widest_values():
    # 値が変わっても、行の長さは変わらない（数字がちらつかない）。極端な値は、桁をいっぱいに使う（99.9 ms、毎秒999.9回、999.9秒）。
    lines = [perf_lines(perf) for perf in (PERF, WIDEST_PERF, PERF_NOT_MEASURED, PerfView(0, 0, 0, 0, 0, 0, 0, 0))]
    assert len({len(first) for first, _ in lines}) == 1 and len({len(second) for _, second in lines}) == 1
    assert perf_lines(WIDEST_PERF) == (
        "UPDATE MS AVG 99.9 MAX 99.9  RENDER MS AVG 99.9 MAX 99.9",
        "PER SEC UPDATE 999.9 RENDER 999.9  BOOT S 999.9  PAGE S 999.9",
    )
    assert (screens.MS_DIGITS, screens.RATE_DIGITS, screens.SECONDS_DIGITS) == (2, 3, 3)


def test_screens_debug_measured_times_sit_in_their_own_box_and_stay_inside_with_the_widest_values():
    canvas = debug_canvas(9999999, 9999999, EVERYTHING, car=FAR_CAR, perf=WIDEST_PERF)
    box = next(box for box in canvas.boxes if box.name == "perf")
    lines = [command for command in canvas.commands if command.kind == "text" and canvas.boxes[command.box] is box]
    assert [command.text for command in lines] == list(perf_lines(WIDEST_PERF))
    assert box.parent == SCREEN_BOX
    assert find_violations(canvas) == []


def test_screens_debug_puts_a_dark_rectangle_behind_the_text_of_every_box():
    # debug は、3Dの絵の上に重ねる。文字の後ろに、囲みごとに、暗い色の矩形を敷く（文字より先に描く。囲みの全体を覆う）。
    canvas = debug_canvas(frame=EVERYTHING, car=FAR_CAR)
    outer = [index for index, box in enumerate(canvas.boxes) if box.parent == SCREEN_BOX]
    assert [canvas.boxes[index].name for index in outer] == ["title", "status", "perf", "speed", "marks", "input", "car"]
    for index in outer:
        box = canvas.boxes[index]
        inside = [
            command for command in canvas.commands
            if command.box != SCREEN_BOX and (command.box == index or canvas.boxes[command.box].parent == index)
        ]
        first = inside[0]
        assert first.kind == "rect" and first.bounds == box.bounds, box.name
        assert first.col in (screens.COL_PANEL, screens.COL_BAR) and first.col != screens.COL_TEXT
        if box.name == "speed":
            # 大きい速度とギア。文字の命令は使わず、下地の矩形が1つと、数字の矩形（文字の色。下地の内で、下地より小さい）。
            digits = inside[1:]
            assert digits and all(command.kind == "rect" and command.col == screens.COL_TEXT for command in digits)
            assert all(command.w <= 9 and command.h == screens.BIG_SCALE for command in digits)
        else:
            assert any(command.kind == "text" for command in inside[1:]), box.name
    # 塗りつぶした矩形は、囲みごとの下地と、speed の数字だけ（画面の全体を、塗らない）。
    rects = [command for command in canvas.commands if command.kind == "rect"]
    grounds = [command for command in rects if canvas.boxes[command.box].name != "speed" or command.col != screens.COL_TEXT]
    assert len(grounds) == len(outer) and all(command.h < 20 for command in rects)


def test_screens_debug_colors_come_from_the_palette_roles():
    # 色の番号は、役割の名で引く（夕方のパレットの、番号の役割と合わせる）。
    assert (screens.COL_BACK, screens.COL_BAR, screens.COL_PANEL) == (palette.BLACK, palette.NAVY, palette.BLACK)
    assert (screens.COL_TEXT, screens.COL_EDGE) == (palette.WHITE, palette.BLUE)
    assert (screens.COL_PICK, screens.COL_VOID) == (palette.BLUE_DARK, palette.PINK)
    used = {command.col for command in debug_commands(frame=EVERYTHING)}
    assert used == {screens.COL_BAR, screens.COL_PANEL, screens.COL_TEXT, screens.COL_EDGE}
    assert all(command.col == screens.COL_TEXT for command in debug_commands() if command.kind == "text")


# --- 車の値の2行 ---
def test_screens_debug_has_two_lines_for_the_car():
    first, second = texts()[CAR_AT:CAR_AT + 2]
    assert first == "SPEED  87 KM/H  GEAR 3  RPM  5200"
    assert second == "POS X   +123.4 Z     -5.6  ON ASPHALT"
    assert (first, second) == car_lines(CAR)


def test_screens_car_lines_show_reverse_as_r_and_the_surface_in_upper_case():
    car = CarView(speed_kmh=12, gear=REVERSE, rpm=3000, x_dm=-5, z_dm=0, surface="grass", abs_active=False, tcs_active=True, counter=False)
    assert car_lines(car) == ("SPEED  12 KM/H  GEAR R  RPM  3000", "POS X     -0.5 Z     +0.0  ON GRASS")
    assert car_lines(CarView(0, 1, 850, 600, 0, "asphalt", False, False, False)) == ("SPEED   0 KM/H  GEAR 1  RPM   850", "POS X    +60.0 Z     +0.0  ON ASPHALT")


@pytest.mark.parametrize("x_dm, text", [(0, "+0.0"), (5, "+0.5"), (-5, "-0.5"), (10, "+1.0"), (-19, "-1.9"), (1234, "+123.4"), (-200000, "-20000.0")])
def test_screens_car_position_is_written_from_whole_tenths_with_a_sign(x_dm, text):
    # 位置は、0.1 m 刻みの整数を、整数だけで、小数第1位までの字にする（−0.5 の整数部を、切り上げない）。
    line = car_lines(dataclasses.replace(CAR, x_dm=x_dm))[1]
    assert line.split(" Z ")[0] == "POS X " + text.rjust(8)


def test_screens_car_lines_keep_their_width_up_to_the_longest_values():
    # 値が変わっても、行の長さは変わらない（数字がちらつかない）。路面の名だけは、長さが違う。
    cars = (CAR, FAR_CAR, CarView(0, 1, 0, 0, 0, "asphalt", False, False, False), CarView(213, 5, 7200, -3, 15000, "asphalt", True, False, False))
    assert len({len(car_lines(car)[0]) for car in cars}) == 1 and len({len(car_lines(car)[1]) for car in cars}) == 1
    assert car_lines(FAR_CAR) == ("SPEED 999 KM/H  GEAR R  RPM 99999", "POS X -20000.0 Z -20000.0  ON ASPHALT")


def test_screens_debug_car_lines_sit_in_their_own_box_below_the_input_frame():
    canvas = debug_canvas(frame=EVERYTHING, car=FAR_CAR)
    box = next(box for box in canvas.boxes if box.name == "car")
    input_box = next(box for box in canvas.boxes if box.name == "input")
    lines = [command for command in canvas.commands if command.kind == "text" and canvas.boxes[command.box] is box]
    assert [command.text for command in lines] == list(car_lines(FAR_CAR))
    # 入力の値の囲みの下に置く（重ならない）。
    assert box.parent == SCREEN_BOX and box.y >= input_box.y + input_box.h and all(command.y >= box.y for command in lines)
    assert find_violations(canvas) == []


@pytest.mark.parametrize("recipe, surfaces", [(scripted.DRIVE, {"ASPHALT"}), (scripted.WALL, {"ASPHALT", "GRASS"})], ids=["drive", "wall"])
def test_screens_race_and_debug_build_without_violations_on_every_tick_of_the_scripts(recipe, surfaces):
    # アプリが描く道と同じ形：世界の状態から、走行の値（HUD）と、debug の値を作って、組み立てる（出すのは、どちらか1つ。同じ Canvas へは重ねない）。
    # 後退のギア、芝、壁に当たっている間も。
    made, script = input_reference.make_flow(recipe.start), scripted.script_of(recipe)[1]
    seen = set()
    for tick in range(recipe.ticks):
        frame = script.frame_at(tick)
        made.step(frame)
        ((name, view),) = made.view()
        assert name == "race" and find_violations(screen_canvas(name, view)) == [], tick
        canvas = screen_canvas("debug", DebugView(made.session.tick, tick // 2, frame, car_view(made.session), PERF))
        assert find_violations(canvas) == [], tick
        seen.add(canvas.commands[-1].text.split("ON ")[1])
    assert seen == surfaces


def test_screens_debug_shows_analog_values_in_thousandths_and_digital_values():
    frame = InputFrame(steer_analog=0.5, steer_digital=1, throttle_analog=0.3, throttle_digital=1, brake_analog=0.6)
    assert texts(frame=frame)[INPUT_AT] == "STEER A  +500 D +1  THROTTLE A  300 D 1  BRAKE A  600 D 0"
    # 舵は左が正。右へ切ると負。
    right = InputFrame(steer_analog=-1.0, steer_digital=-1, brake_analog=1.0, brake_digital=1)
    assert texts(frame=right)[INPUT_AT] == "STEER A -1000 D -1  THROTTLE A    0 D 0  BRAKE A 1000 D 1"


def test_screens_debug_shows_the_held_buttons_in_upper_case_in_the_fixed_order():
    assert texts(frame=InputFrame(held=frozenset({"confirm", "up"})))[HELD_AT] == "HELD UP CONFIRM"
    assert texts(frame=EVERYTHING)[HELD_AT] == "HELD " + " ".join(name.upper() for name in BUTTONS)


def test_screens_debug_shows_held_buttons_not_the_pressed_ones():
    # 押した瞬間は1 tickだけなので、目で追えない。出すのは、押しているボタン。
    assert texts(frame=InputFrame(pressed=frozenset({"pause"})))[HELD_AT] == "HELD -"


def test_screens_debug_input_lines_keep_their_width():
    # 値が変わっても、1行目の長さは変わらない（数字がちらつかない）。
    lengths = {len(texts(frame=frame)[INPUT_AT]) for frame in (NEUTRAL, EVERYTHING, InputFrame(steer_analog=0.001, throttle_analog=0.5))}
    assert len(lengths) == 1


@pytest.mark.parametrize("frame", [NEUTRAL, EVERYTHING])
def test_screens_debug_text_is_ascii_only(frame):
    for command in debug_commands(frame=frame):
        if command.kind == "text":
            assert command.text.isascii() and command.text.isprintable()
            assert command.text == command.text.upper()


@pytest.mark.parametrize("frame", [NEUTRAL, EVERYTHING])
def test_screens_debug_stays_inside_the_screen(frame):
    # 7桁のtick（約46時間ぶん）でも、10個のボタンを全部押していても、画面の内に収まる。
    canvas = debug_canvas(9999999, 9999999, frame)
    for command in canvas.commands:
        x, y, w, h = command.bounds
        assert w > 0 and h > 0
        assert 0 <= x and x + w <= SCREEN_W and 0 <= y and y + h <= SCREEN_H
    assert find_violations(canvas) == []


def overlapping_texts(commands) -> list:
    """矩形（インクの箱）が重なっている、文字の命令の組（文字の組）の一覧。"""
    lines = [command for command in commands if command.kind == "text"]
    pairs = []
    for index, first in enumerate(lines):
        ax, ay, aw, ah = first.bounds
        for second in lines[index + 1:]:
            bx, by, bw, bh = second.bounds
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                pairs.append((first.text, second.text))
    return pairs


def lines_too_close(canvas: Canvas) -> list:
    """同じ囲みの中で、行の間隔が、1字の高さより詰まっている所の一覧（囲みの名, 上の行の y, 下の行の y）。

    同じ y の文字は、1つの行と数える（作動の印のように、横に並ぶ文字。横の重なりは、overlapping_texts() が見る）。
    """
    close = []
    for index, box in enumerate(canvas.boxes):
        rows = sorted({command.y for command in canvas.commands if command.kind == "text" and command.box == index})
        close += [(box.name, earlier, later) for earlier, later in zip(rows, rows[1:]) if later - earlier < FONT_H]
    return close


def test_screens_debug_lines_do_not_overlap():
    # 上の帯では、tick と実描画の回数の囲みと、処理時間の囲みが、横に並ぶ。重なりは、文字の矩形で見る（行の y だけでは、見ない）。
    canvas = debug_canvas(9999999, 9999999, EVERYTHING, car=FAR_CAR, perf=WIDEST_PERF)
    assert overlapping_texts(canvas.commands) == []
    assert lines_too_close(canvas) == []


def test_screens_debug_draws_something_other_than_the_background():
    assert any(command.col != COL_BACK for command in debug_commands())


def test_screens_debug_uses_every_kind_of_command():
    # 巡回が、どの種類の命令も、実物のPyxelの画素と照らせるようにするため。1つも使わない種類は、照らされない。
    assert {command.kind for command in debug_commands()} == {"text", "rect", "rectb", "line"}


def test_screens_debug_is_built_from_boxes():
    canvas = debug_canvas(frame=EVERYTHING)
    # 並びの順：題 → tick と実描画 → 処理時間。大きい速度とギア → 入力の値 → 車の値。
    assert [box.name for box in canvas.boxes] == ["title", "status", "perf", "speed", "input", "input_values", "car"]
    # 入力の2行の囲みは、縁だけの矩形の囲みの中（入れ子）。
    assert [box.parent for box in canvas.boxes] == [SCREEN_BOX, SCREEN_BOX, SCREEN_BOX, SCREEN_BOX, SCREEN_BOX, 4, SCREEN_BOX]
    # どの文字も、どれかの囲みの中にある（囲みの外へ出たことを、数えられる）。
    assert all(command.box != SCREEN_BOX for command in canvas.commands if command.kind == "text")
    by_box = {box.name: [c.text for c in canvas.commands if c.kind == "text" and canvas.boxes[c.box] is box] for box in canvas.boxes}
    assert [len(by_box[name]) for name in ("title", "status", "perf", "speed", "input", "input_values", "car")] == [1, 2, 2, 0, 0, 2, 2]


# --- 大きい速度とギア（下の帯の右の肩） ---
def speed_digits(car: CarView) -> list:
    """囲み speed の中の、数字の矩形（下地の後ろ）の、位置と大きさ。"""
    canvas = debug_canvas(car=car)
    return [command.bounds for command in canvas.commands if canvas.boxes[command.box].name == "speed"][1:]


def big_text_bounds(right: int, text: str) -> list:
    """text を、右端を right にそろえて、大きい数字で描いたときの、矩形の位置と大きさ。"""
    canvas = Canvas()
    big_text(canvas, right - big_text_width(text, 3), 172, text, screens.COL_TEXT, 3)
    return [command.bounds for command in canvas.commands]


@pytest.mark.parametrize("speed, gear, texts_wanted", [
    (87, 3, ("87", "3")), (0, 1, ("0", "1")), (5, REVERSE, ("5", "R")), (100, 4, ("100", "4")), (999, REVERSE, ("999", "R")),
])
def test_screens_debug_draws_the_speed_and_the_gear_large_and_aligned_to_the_right(speed, gear, texts_wanted):
    # 値は、文字の1行目と同じ（CarView の speed_kmh と gear。後退は R）。桁が減っても、右端は動かない（頭の空きは、0で埋めずに、空ける）。
    digits = speed_digits(dataclasses.replace(CAR, speed_kmh=speed, gear=gear))
    assert digits == big_text_bounds(296, texts_wanted[0]) + big_text_bounds(316, texts_wanted[1])


def test_screens_debug_speed_box_sits_right_above_the_input_box_and_holds_the_widest_values():
    canvas = debug_canvas(frame=EVERYTHING, car=FAR_CAR)
    box = next(box for box in canvas.boxes if box.name == "speed")
    assert box.bounds == (252, 170, 66, 19) == screens.SPEED_BOX and box.parent == SCREEN_BOX
    assert FAR_CAR.speed_kmh == 999 and FAR_CAR.gear == REVERSE and find_violations(canvas) == []
    # 速度とギアの間は、字の間（2画素）より広い（1つの数に見えない）。
    assert min(x for x, _, _, _ in big_text_bounds(316, "R")) - max(x + w for x, _, w, _ in big_text_bounds(296, "999")) >= 10
    # 4桁になっても（実物の車では、ならない）、囲みから出ない。
    assert find_violations(debug_canvas(car=dataclasses.replace(FAR_CAR, speed_kmh=9999))) == []


# --- アシストとカウンターの、作動の印（下の帯の左の肩） ---
def marks_of(**lit) -> list:
    """囲み marks の中の文字と、その x。囲みが無ければ None。"""
    canvas = debug_canvas(car=dataclasses.replace(CAR, **lit))
    if "marks" not in [box.name for box in canvas.boxes]:
        return None
    return [(command.text, command.x) for command in canvas.commands if command.kind == "text" and canvas.boxes[command.box].name == "marks"]


def test_screens_debug_shows_a_mark_for_each_help_that_is_working_and_keeps_its_place():
    assert marks_of() is None  # 1つも無ければ、囲みも、下に敷く矩形も作らない
    assert marks_of(abs_active=True) == [("ABS", 6)] and marks_of(tcs_active=True) == [("TCS", 24)] and marks_of(counter=True) == [("CNTR", 42)]
    assert marks_of(abs_active=True, counter=True) == [("ABS", 6), ("CNTR", 42)]  # ほかの印が消えても、動かない
    assert marks_of(abs_active=True, tcs_active=True, counter=True) == [("ABS", 6), ("TCS", 24), ("CNTR", 42)]
    canvas = debug_canvas(car=FAR_CAR)
    box = next(box for box in canvas.boxes if box.name == "marks")
    assert box.bounds == (2, 180, 66, 9) == screens.MARKS_BOX and box.parent == SCREEN_BOX and find_violations(canvas) == []


# --- 時刻の字 ---
@pytest.mark.parametrize("value, text", [
    (None, "-:--.---"), (0, "0:00.000"), (7, "0:00.007"), (34_567, "0:34.567"), (59_999, "0:59.999"), (60_000, "1:00.000"), (75_234, "1:15.234"),
    (605_020, "10:05.020"), (views.TIME_MAX_MS, "99:59.999"),
])
def test_screens_time_text_is_written_from_whole_milliseconds(value, text):
    assert time_text(value) == text


# --- HUD（走行の画面） ---
RACE = fixtures.build("race", "typical")  # 3周目、0:34.567、ベスト 1:15.234、前周との差 -0.312、時速148 km、4速
WIDEST_RACE = fixtures.build("race", "extreme")
HUD_BOXES = {"lap": (2, 2, 46, 14), "times": (240, 2, 78, 31), "map": (2, 203, 72, 35), "speed": (232, 204, 86, 34)}  # ふつうの値の、囲み4つ


def race_canvas(**change) -> Canvas:
    return screen_canvas("race", dataclasses.replace(RACE, **change))


def commands_in(canvas: Canvas, name: str) -> list:
    """名 name の囲みに、直に入った命令。"""
    return [command for command in canvas.commands if command.box != SCREEN_BOX and canvas.boxes[command.box].name == name]


def big_dots(right_or_left: int, y: int, text: str, scale: int, col: int, from_right: bool = True) -> list:
    """text を、大きい字で、右端（か左端）をそろえて描いたときの、(矩形, 色) の並び。"""
    canvas = Canvas()
    big_text(canvas, right_or_left - (big_text_width(text, scale) if from_right else 0), y, text, col, scale)
    return [(command.bounds, command.col) for command in canvas.commands]


def cells(commands) -> list:
    return [(command.bounds, command.col) for command in commands]


def touching(a: tuple, b: tuple) -> bool:
    """2つの矩形が、1画素でも重なるか。"""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def test_screens_race_places_four_boxes_in_the_corners_each_on_a_dark_ground():
    canvas = race_canvas()
    assert {box.name: box.bounds for box in canvas.boxes} == HUD_BOXES and all(box.parent == SCREEN_BOX for box in canvas.boxes)
    for box in canvas.boxes:
        first = commands_in(canvas, box.name)[0]
        assert (first.kind, first.bounds, first.col) == ("rect", box.bounds, screens.COL_PANEL)
    # 命令の数は、見本の絵（約135）と同じくらい（WRONG WAY の無い絵。増やすと、実描画が重くなる）。
    assert len(canvas.commands) <= 137


def test_screens_race_leaves_the_middle_of_the_road_to_the_3d_picture():
    # 道路の真ん中（x 80〜232 の、上から下まで）を、隠さない。極端な値でも（逆向きの知らせだけは、上のほうの、決まった所）。
    left, top, right, bottom = CLEAR_ROAD
    clear = (left, top, right - left, bottom - top)
    for view in (RACE, WIDEST_RACE):
        canvas = screen_canvas("race", view)
        inside = {canvas.boxes[command.box].name for command in canvas.commands if touching(command.bounds, clear)}
        assert inside == ({"wrong_way"} if view.wrong_way else set())
    box = next(box for box in screen_canvas("race", WIDEST_RACE).boxes if box.name == "wrong_way")
    assert box.bounds == (107, 56, 105, 23) and abs(2 * box.x + box.w - SCREEN_W) <= 1  # 幅は、字に合わせる。中央


def test_screens_race_shows_the_lap_number_large_next_to_a_small_label():
    for lap in (1, 12, 999):
        canvas = race_canvas(lap=lap)
        ground, label, *digits = commands_in(canvas, "lap")
        assert (label.text, label.x, label.y, label.col) == ("LAP", 4, 7, screens.COL_TEXT)
        assert cells(digits) == big_dots(20, 4, str(lap), 2, screens.COL_TEXT, from_right=False)  # 左にそろえる


@pytest.mark.parametrize("state, time_ms, text, role", [
    ("wait", None, "-:--.---", palette.WHITE), ("run", 34_567, "0:34.567", palette.WHITE), ("void", 94_567, "1:34.567", palette.PINK),
    ("done", 68_123, "1:08.123", palette.YELLOW), ("run", views.TIME_MAX_MS, "99:59.999", palette.WHITE),
])
def test_screens_race_shows_the_time_large_in_the_colour_of_its_kind(state, time_ms, text, role):
    # ライン待ちといまの周は白、無効の周は桃（リザルトの VOID と同じ色）、終えたばかりの有効な周は黄。右にそろえる。
    ground, *rest = commands_in(race_canvas(time_state=state, time_ms=time_ms), "times")
    assert cells(command for command in rest if command.kind == "rect") == big_dots(316, 4, text, 2, role)
    assert (role == palette.PINK) is (role == screens.COL_VOID)
    assert set(screens.TIME_COLORS) == set(views.TIME_STATES)


def test_screens_race_kind_of_the_time_changes_nothing_but_the_colour_of_the_large_time():
    # 無効の周と、終えた周は、タイムの色だけを変える。画面の命令の全部を比べ、違うのは、囲み times の大きい字（矩形）の色だけ。
    running = race_canvas(time_state="run")
    for state, role in (("void", palette.PINK), ("done", palette.YELLOW)):
        other = race_canvas(time_state=state)
        assert other.boxes == running.boxes and len(other.commands) == len(running.commands)
        changed = [(a, b) for a, b in zip(running.commands, other.commands) if a != b]
        digits = commands_in(running, "times")[1:1 + len(big_dots(316, 4, "0:34.567", 2, palette.WHITE))]
        assert [a for a, _ in changed] == digits and all(b == dataclasses.replace(a, col=role) for a, b in changed)


@pytest.mark.parametrize("diff_ms, text, role", [
    (-312, "-0.312", palette.GRASS_LIGHT), (1204, "+1.204", palette.ORANGE), (0, "0.000", palette.WHITE), (None, "-", palette.WHITE),
    (-99_999, "-99.999", palette.GRASS_LIGHT), (99_999, "+99.999", palette.ORANGE), (-5, "-0.005", palette.GRASS_LIGHT), (60_000, "+60.000", palette.ORANGE),
])
def test_screens_race_shows_the_best_and_the_difference_aligned_to_the_right(diff_ms, text, role):
    # 速くなった差は緑、遅くなった差は橙。0と、まだ無い差は、白。
    lines = [command for command in commands_in(race_canvas(diff_ms=diff_ms), "times") if command.kind == "text"]
    assert [(command.text, command.y, command.col) for command in lines] == [
        ("BEST", 17, palette.SILVER), ("1:15.234", 17, palette.WHITE), ("DIFF", 25, palette.SILVER), (text, 25, role),
    ]
    assert [command.x for command in lines[::2]] == [242, 242]
    assert all(command.bounds[0] + command.bounds[2] == 316 for command in lines[1::2])  # 右端は、大きい字の時刻と同じ
    assert texts_in(race_canvas(best_ms=None), "times")[1] == "-:--.---"


def test_screens_race_draws_the_map_from_the_points_with_the_car_on_top():
    course = RACE.course
    canvas = race_canvas(car_at=(8, 0))
    box = next(box for box in canvas.boxes if box.name == "map")
    assert box.y + box.h == 238 and box.h == course.height + 6 and box.w == views.MAP_W + 6  # 下端は決まった所。まわりに、3画素の余白
    ground, *lines, mark, car = commands_in(canvas, "map")
    left, top = box.x + 3, box.y + 3
    want = [(left + x, top + y) for x, y in course.points]
    assert [(line.x1, line.y1) for line in lines] == want and [(line.x2, line.y2) for line in lines] == [*want[1:], want[0]]  # 閉じた輪
    assert {line.col for line in lines} == {palette.SILVER}
    assert ((mark.x1 - left, mark.y1 - top, mark.x2 - left, mark.y2 - top), mark.col) == (course.line, palette.WHITE)
    # 自車の点は、3×3の黄。真ん中が、その位置。線と印より、後に描く（隠れない）。
    assert (car.kind, car.bounds, car.col) == ("rect", (left + 8 - 1, top - 1, 3, 3), palette.YELLOW)
    # 図の高さが上限のときも、囲みは、決まった大きさ（48）まで。図の四隅の車でも、囲みから出ない。
    tall = screen_canvas("race", WIDEST_RACE)
    assert next(box for box in tall.boxes if box.name == "map").bounds == (2, 190, 72, 48)
    for corner in ((0, 0), (65, 0), (0, 41), (65, 41)):
        assert find_violations(screen_canvas("race", dataclasses.replace(WIDEST_RACE, car_at=corner))) == []


@pytest.mark.parametrize("speed, gear, texts_wanted", [
    (148, 4, ("148", "4")), (0, 1, ("0", "1")), (61, 2, ("61", "2")), (18, REVERSE, ("18", "R")), (999, REVERSE, ("999", "R")),
])
def test_screens_race_draws_the_speed_and_the_gear_large_and_aligned_to_the_right(speed, gear, texts_wanted):
    ground, *rest = commands_in(race_canvas(speed_kmh=speed, gear=gear), "speed")
    digits = [command for command in rest if command.kind == "rect" and command.y < 222]
    assert cells(digits) == big_dots(268, 206, texts_wanted[0], 3, screens.COL_TEXT) + big_dots(313, 206, texts_wanted[1], 3, screens.COL_TEXT)
    (unit,) = [command for command in rest if command.kind == "text" and command.text == "KM/H"]
    assert (unit.x, unit.y, unit.col) == (271, 216, palette.SILVER)


@pytest.mark.parametrize("rev, cue, shift_cue, want", [
    (0, 904, False, [((234, 223, 82, 5), "back"), ((308, 223, 1, 5), "cue")]),  # 棒が無くても、印はある
    (500, 904, False, [((234, 223, 82, 5), "back"), ((234, 223, 41, 5), "bar"), ((308, 223, 1, 5), "cue")]),
    (950, 904, True, [((234, 223, 82, 5), "back"), ((234, 223, 77, 5), "bar"), ((308, 223, 3, 5), "over")]),  # 超えた分だけ、赤
    (1000, 904, True, [((234, 223, 82, 5), "back"), ((234, 223, 82, 5), "bar"), ((308, 223, 8, 5), "over")]),  # 右端まで
    (1000, 904, False, [((234, 223, 82, 5), "back"), ((234, 223, 82, 5), "bar"), ((308, 223, 1, 5), "cue")]),  # 上げられないギアでは、色を変えない
    (300, 1000, False, [((234, 223, 82, 5), "back"), ((234, 223, 24, 5), "bar"), ((315, 223, 1, 5), "cue")]),  # 印が右端でも、棒から出ない
])
def test_screens_race_draws_the_revs_as_a_bar_with_a_mark_where_to_shift(rev, cue, shift_cue, want):
    colours = {"back": palette.ASPHALT_DARK, "bar": palette.WHITE, "cue": palette.ORANGE, "over": palette.RED}
    commands = commands_in(race_canvas(rev=rev, rev_cue=cue, shift_cue=shift_cue), "speed")
    assert cells(command for command in commands if command.kind == "rect" and command.y == 223) == [(bounds, colours[name]) for bounds, name in want]
    gear = [command.col for command in commands if command.kind == "rect" and command.x >= 304 and 206 <= command.y < 221]
    assert set(gear) == {palette.YELLOW if shift_cue else palette.WHITE}  # ギアの字は、合図の間だけ黄


def test_screens_race_keeps_the_three_marks_and_lights_the_ones_at_work():
    # 印は、消えているときも、暗い字で、同じ所に出す。
    def marks(**lit) -> list:
        return [(command.text, command.x, command.y, command.col) for command in commands_in(race_canvas(**lit), "speed") if command.kind == "text" and command.y > 228]

    dark, lit = palette.ASPHALT_LIGHT, palette.YELLOW
    assert marks() == [("ABS", 234, 231, dark), ("TCS", 252, 231, dark), ("CNTR", 270, 231, dark)]
    assert [mark[3] for mark in marks(abs_active=True)] == [lit, dark, dark] and [mark[3] for mark in marks(tcs_active=True)] == [dark, lit, dark]
    assert [mark[3] for mark in marks(counter=True)] == [dark, dark, lit] and [mark[:3] for mark in marks(counter=True)] == [mark[:3] for mark in marks()]


def test_screens_race_shows_the_wrong_way_only_while_it_is_wrong():
    assert "wrong_way" not in [box.name for box in race_canvas().boxes]
    ground, *letters = commands_in(race_canvas(wrong_way=True), "wrong_way")
    assert (ground.bounds, ground.col) == ((107, 56, 105, 23), palette.RED_DARK) and cells(letters) == big_dots(111, 60, "WRONG WAY", 3, palette.WHITE, from_right=False)


def test_screens_race_and_debug_and_pause_do_not_touch_each_other_with_the_widest_values():
    # はみ出しの検査は、文字どうしの重なりしか数えない。ここでは、矩形も見る：HUDの囲みどうし、大きい字と内蔵フォントの字、HUDの囲みとポーズの囲みが、
    # 1画素も重ならない。ポーズを重ねている間、逆向きの知らせは消えている（画面の状態が、消した値を渡す）。debug の囲みとポーズの囲みも、同じ。
    alone = screen_canvas("race", WIDEST_RACE)
    assert [box.name for box in alone.boxes] == ["lap", "times", "map", "speed", "wrong_way"]
    paused = fixtures.compose("race_pause", "extreme")
    over_debug = debug_canvas(9999999, 9999999, EVERYTHING, FAR_CAR, WIDEST_PERF)
    SCREENS["pause"](over_debug, fixtures.build("pause", "extreme"))
    for canvas, names in ((alone, 5), (paused, 5), (over_debug, 8)):
        assert find_violations(canvas) == []
        outer = [box for box in canvas.boxes if box.parent == SCREEN_BOX]
        assert len(outer) == names  # 重ねた組は、HUDの4つと、ポーズ
        for index, box in enumerate(outer):
            assert not [other.name for other in outer[index + 1:] if touching(box.bounds, other.bounds)], box.name
    for name in ("lap", "times", "speed"):
        ground, *inside = commands_in(alone, name)
        small = [command for command in inside if command.kind == "text"]
        large = [command for command in inside if command.kind == "rect"]
        assert small and large
        assert not [(a.text, b.bounds) for a in small for b in large if touching(a.bounds, b.bounds)], name


def test_screens_race_texts_are_ascii_and_the_labels_are_the_agreed_ones():
    assert texts_in(screen_canvas("race", WIDEST_RACE)) == ["LAP", "BEST", "99:59.999", "DIFF", "+99.999", "KM/H", "ABS", "TCS", "CNTR"]
    assert screens.WRONG_WAY == "WRONG WAY" and screens.diff_text(None) == "-"


# --- メニュー ---
MENUS = {
    "title": TitleView(cursor="time_attack", notice=""),
    "select": SelectView(cursor="car", car_name="TSUBAME", car_number=2, car_count=4, transmission="AT", assist=True, notice=""),
    "options": fixtures.build("options", "typical"),  # デジタル操作の側。アナログ操作の側は、下の「操作設定」
    "pause": PauseView(cursor="resume"),
    "result": ResultView(
        cursor="again", replay=True, best_ms=75_234, laps=(LapRow(number=6, time_ms=80_000, valid=True), LapRow(number=7, time_ms=70_000, valid=False)), recoveries=1,
        notice="",
    ),
    "replay_menu": ReplayMenuView(cursor="resume"),
}
MENU_ITEMS = {
    "title": views.TITLE_ITEMS, "select": views.SELECT_ROWS, "options": views.option_rows(True), "pause": views.PAUSE_ITEMS, "result": views.result_items(True),
    "replay_menu": views.REPLAY_MENU_ITEMS,
}
OVER_A_PICTURE = ("pause", "replay_menu")  # 3Dの絵に重ねるメニュー。題と案内の帯が無い


@pytest.mark.parametrize("screen, cursor", [(screen, cursor) for screen, items in MENU_ITEMS.items() for cursor in items])
def test_screens_menu_marks_the_picked_row_with_a_band_and_a_sign(screen, cursor):
    # 選んでいる行は、色（帯）だけに頼らず、「>」の印でも示す。
    canvas = screen_canvas(screen, dataclasses.replace(MENUS[screen], cursor=cursor))
    rows = [box for box in canvas.boxes if box.name.startswith("row_")]
    assert [box.name for box in rows] == [f"row_{name}" for name in MENU_ITEMS[screen]]  # 並びは、項目の並びのとおり、上から
    assert all(earlier.y + earlier.h <= later.y for earlier, later in zip(rows, rows[1:]))
    for box in rows:
        inside = [command for command in canvas.commands if command.box != SCREEN_BOX and canvas.boxes[command.box] is box]
        bands = [command for command in inside if command.kind == "rect" and command.w == box.w]  # 操作設定の目盛りは、数えない
        signs = [command for command in inside if command.kind == "text" and command.x == box.x + 4]
        if box.name == f"row_{cursor}":
            assert [(band.bounds, band.col) for band in bands] == [(box.bounds, screens.COL_PICK)] and inside[0] is bands[0]  # 帯は、文字より先
            assert [sign.text for sign in signs] == [">"]
        else:
            assert bands == [] and signs == []
    assert find_violations(canvas) == []


@pytest.mark.parametrize("screen, words", [
    ("title", ["TIME ATTACK", "OPTIONS"]), ("select", ["CAR", "TRANSMISSION", "ASSIST"]),
    ("options", [
        "BACK", "CONTROL", "STEER CURVE", "STEER SPEED", "SPEED LOCK", "COUNTER", "PEDAL SPEED", "PEDALS", "SFX VOLUME", "BGM VOLUME", "DRIFT CAM",
        "PRESET (DIGITAL)",
    ]),
    ("pause", ["RESUME", "RETURN TO TRACK", "RESTART", "OPTIONS", "FINISH", "TITLE"]), ("result", ["AGAIN", "REPLAY", "TITLE"]), ("replay_menu", ["RESUME", "EXIT"]),
])
def test_screens_menu_items_have_their_words(screen, words):
    canvas = screen_canvas(screen, MENUS[screen])
    assert [next(text for text in texts_in(canvas, f"row_{name}") if text != ">") for name in MENU_ITEMS[screen]] == words
    assert set(MENU_ITEMS) == set(SCREEN_NAMES) - {"race", "replay", "debug"}


def test_screens_result_without_a_replay_has_no_row_for_it():
    canvas = screen_canvas("result", dataclasses.replace(MENUS["result"], replay=False))
    assert [box.name for box in canvas.boxes if box.name.startswith("row_")] == ["row_again", "row_title"] and "REPLAY" not in texts_in(canvas)


def test_screens_menu_headings_and_guides():
    # 上に題の帯。下に、使うボタンの案内（キーとコントローラーのボタンの、両方）。
    assert {screen: texts_in(screen_canvas(screen, view), "title") for screen, view in MENUS.items() if screen not in OVER_A_PICTURE} == {
        "title": ["CLIPPING POINT"], "select": ["SELECT"], "options": ["OPTIONS"], "result": ["RESULT"],
    }
    assert {screen: texts_in(screen_canvas(screen, view), "guide") for screen, view in MENUS.items() if screen not in OVER_A_PICTURE} == {
        "title": ["UP/DOWN ROW  Z/A OK"], "select": ["UP/DOWN ROW  LEFT/RIGHT CHANGE  Z/A START  X/B BACK"],
        "options": ["UP/DOWN ROW  LEFT/RIGHT CHANGE  Z/A OK  X/B BACK"], "result": ["UP/DOWN ROW  Z/A OK  X/B BACK"],
    }
    assert texts_in(screen_canvas("pause", MENUS["pause"]), "pause") == ["PAUSE", "Z/A OK  X/B RESUME"]


@pytest.mark.parametrize("number, marks", [(1, [">"]), (2, ["<", ">"]), (3, ["<", ">"]), (4, ["<"])])
def test_screens_select_shows_the_car_its_number_and_where_it_can_go(number, marks):
    # 左右へ替えられる印は、端では出さない（折り返さない）。
    canvas = screen_canvas("select", dataclasses.replace(MENUS["select"], cursor="assist", car_number=number))
    row = texts_in(canvas, "row_car")
    assert [text for text in row if text in ("<", ">")] == marks and row[0] == "CAR" and "TSUBAME" in row and row[-1] == f"{number}/4"


def test_screens_select_fits_every_car_of_the_test_pack():
    # 見本データでなく、実物の試験用データ（testpacks/extreme）を重ねた画面の状態から、全部の車の、選択の画面を組み立てる。いちばん長い車名（14字）が、
    # 右の印にも、台数の字にも重ならず、囲みに収まる（巡回は、見本データで描くので、試験用データを重ねても、何も変わらない）。
    flow = input_reference.make_flow(pack="extreme", saved=input_reference.nothing_saved("extreme", notice=storage.NOTICES[0]))
    flow.step(InputFrame(held=frozenset({"confirm"}), pressed=frozenset({"confirm"})))
    names = []
    while True:
        (screen, view), = flow.view()
        assert screen == "select" and find_violations(screen_canvas(screen, view)) == [], view.car_name
        names.append(view.car_name)
        if view.car_number == view.car_count:
            break
        flow.step(InputFrame(held=frozenset({"right"}), pressed=frozenset({"right"})))
    assert len(names) == view.car_count == 5 and "KAZANE RS TEST" in names and max(map(len, names)) == 14


@pytest.mark.parametrize("change, row, want", [
    ({"transmission": "AT"}, "row_transmission", ["TRANSMISSION", "AT", ">"]), ({"transmission": "MT"}, "row_transmission", ["TRANSMISSION", "<", "MT"]),
    ({"assist": True}, "row_assist", ["ASSIST", "ON", ">"]), ({"assist": False}, "row_assist", ["ASSIST", "<", "OFF"]),
])
def test_screens_select_shows_the_transmission_and_the_assist(change, row, want):
    assert texts_in(screen_canvas("select", dataclasses.replace(MENUS["select"], **change)), row) == want


def test_screens_result_lists_the_laps_and_marks_the_void_ones():
    canvas = screen_canvas("result", MENUS["result"])
    assert texts_in(canvas, "best") == ["BEST  1:15.234"] and texts_in(canvas, "recoveries") == ["RETURNED TO TRACK  1"]
    assert texts_in(canvas, "laps") == ["LAP 6", "1:20.000", "LAP 7", "VOID"]  # 無効の周は、時刻の代わりに VOID
    assert [command.col for command in canvas.commands if getattr(command, "text", "") == "VOID"] == [screens.COL_VOID]
    empty = screen_canvas("result", dataclasses.replace(MENUS["result"], best_ms=None, laps=(), recoveries=0))
    assert texts_in(empty, "laps") == ["NO LAP"] and texts_in(empty, "best") == ["BEST  -:--.---"]


# --- 操作設定 ---
def options_view(digital: bool, notice: str = "", **change) -> OptionsView:
    """実物の定義データから、画面の状態が作った値（タイトルから開いた所）に、change を当てたもの。"""
    flow = input_reference.make_flow(saved=input_reference.nothing_saved(notice=notice))
    for names in ({"down"}, {"confirm"}, *([{"down"}, {"right"}] if digital else [])):
        flow.step(InputFrame(held=frozenset(names), pressed=frozenset(names)))
    ((screen, view),) = flow.view()
    assert screen == "options" and view.digital is digital
    return dataclasses.replace(view, **change)


@pytest.mark.parametrize("notice", ["", fixtures.longest_notice()], ids=["quiet", "notice"])
@pytest.mark.parametrize("digital", [False, True], ids=["analog", "digital"])
def test_screens_options_fit_in_both_handlings_with_and_without_a_notice(digital, notice):
    # 見本データの変種は2つだけ（デジタルで知らせなし、アナログで知らせあり）なので、逆の組も、実物の字で組み立てて見る。どの行を選んでも、どの値でも。
    rows = views.option_rows(digital)
    for cursor in rows:
        for level, volume, pedals in ((1, 0, "trigger"), (3, 5, "button"), (5, 10, "r_stick")):
            view = options_view(digital, notice)
            view = dataclasses.replace(
                view, cursor=cursor, levels=tuple(dataclasses.replace(row, level=level) for row in view.levels), pedals=pedals, sfx_volume=volume, bgm_volume=volume,
            )
            canvas = screen_canvas("options", view)
            assert find_violations(canvas) == [] and overlapping_texts(canvas.commands) == [], (cursor, level)
            assert [box.name for box in canvas.boxes if box.name.startswith("row_")] == [f"row_{name}" for name in rows]
            for index, box in enumerate(canvas.boxes):  # 題の帯、行、知らせ、案内が、1画素も重ならない
                assert not [other.name for other in canvas.boxes[index + 1:] if touching(box.bounds, other.bounds)], box.name
    assert ("notice" in [box.name for box in canvas.boxes]) is bool(notice) and len(canvas.commands) <= 115


def gauge_of(canvas: Canvas, name: str) -> list:
    """行 name の、目盛りの色の並び（左から）。"""
    cells = [command for command in commands_in(canvas, f"row_{name}") if command.kind == "rect" and (command.w, command.h) == (8, 7)]
    assert [cell.x - cells[0].x for cell in cells] == [10 * index for index in range(len(cells))]
    return [cell.col for cell in cells]


def test_screens_options_show_each_level_as_cells_a_number_and_the_words_of_the_data():
    view = options_view(False)
    levels = dict(zip([row.name for row in view.levels], (1, 2, 3, 4, 5, 2, 3)))
    view = dataclasses.replace(view, levels=tuple(dataclasses.replace(row, level=levels[row.name]) for row in view.levels), sfx_volume=10, bgm_volume=0, cursor="counter")
    canvas = screen_canvas("options", view)
    for row in view.levels:
        on = palette.YELLOW if row.name == "counter" else palette.WHITE  # 選んでいる行の目盛りは、黄色
        assert gauge_of(canvas, row.name) == [on] * row.level + [palette.ASPHALT_DARK] * (5 - row.level), row.name
        assert [text for text in texts_in(canvas, f"row_{row.name}") if text != ">"] == [row.label, row.low, str(row.level), row.high]
    assert gauge_of(canvas, "sfx_volume") == [palette.WHITE] * 10 and gauge_of(canvas, "bgm_volume") == [palette.ASPHALT_DARK] * 10
    assert texts_in(canvas, "row_sfx_volume") == ["SFX VOLUME", "10"] and texts_in(canvas, "row_bgm_volume") == ["BGM VOLUME", "0"]
    # 数は、段階も音量も、右端がそろう。
    numbers = [command for command in canvas.commands if command.kind == "text" and command.text.isdigit()]
    assert len(numbers) == 9 and {command.x + 4 * len(command.text) for command in numbers} == {286}


@pytest.mark.parametrize("change, row, texts, picked", [
    ({}, "control", ["ANALOG", "DIGITAL"], "ANALOG"), ({"pedals": "trigger"}, "pedals", ["TRIGGER", "BUTTON", "R-STICK"], "TRIGGER"),
    ({"pedals": "button"}, "pedals", ["TRIGGER", "BUTTON", "R-STICK"], "BUTTON"), ({"pedals": "r_stick"}, "pedals", ["TRIGGER", "BUTTON", "R-STICK"], "R-STICK"),
    ({"drift_camera": True}, "drift_camera", ["ON", "OFF"], "ON"), ({"drift_camera": False}, "drift_camera", ["ON", "OFF"], "OFF"),
])
def test_screens_options_mark_the_chosen_value_with_its_color_and_a_line_under_it(change, row, texts, picked):
    # 選べる値は、並べて出す。選んでいる値は、黄色の字と、その下の線（色だけに頼らない）。
    commands = commands_in(screen_canvas("options", options_view(False, **change)), f"row_{row}")
    words, lines = [command for command in commands[1:] if command.kind == "text"], [command for command in commands if command.kind == "line"]
    assert [word.text for word in words] == texts and {word.text: word.col == palette.YELLOW for word in words} == {text: text == picked for text in texts}
    word = next(word for word in words if word.text == picked)
    x, y, width, height = word.bounds
    assert [(line.bounds, line.col) for line in lines] == [((x, y + height + 1, width, 1), palette.YELLOW)]


def test_screens_options_say_which_handling_the_preset_brings_back():
    for digital, text in ((False, "PRESET (ANALOG)"), (True, "PRESET (DIGITAL)")):
        canvas = screen_canvas("options", options_view(digital))
        assert texts_in(canvas, "row_preset") == [text]
        picked = [command.text for command in commands_in(canvas, "row_control") if getattr(command, "col", None) == palette.YELLOW and command.kind == "text"]
        assert picked == ["DIGITAL" if digital else "ANALOG"]


@pytest.mark.parametrize("cursor", views.PAUSE_ITEMS)
def test_screens_pause_sits_in_the_middle_over_the_race(cursor):
    # アプリと同じ順（走行 → ポーズ）で重ねる。左右の真ん中。HUDの囲みとの重なりは、上の「1画素も重ならない」のテスト。
    canvas = screen_canvas("race", dataclasses.replace(WIDEST_RACE, wrong_way=False))
    SCREENS["pause"](canvas, PauseView(cursor=cursor))
    assert find_violations(canvas) == []
    box = next(box for box in canvas.boxes if box.name == "pause")
    assert 2 * box.x + box.w == SCREEN_W
    inside = [command for command in canvas.commands if command.box != SCREEN_BOX and canvas.boxes[command.box] is box]
    assert inside[0].kind == "rect" and inside[0].bounds == box.bounds and inside[0].col == screens.COL_PANEL  # 暗い囲みを、先に敷く
    # 行の帯が、題と案内の字に、1画素もかからない（はみ出しの検査は、文字どうしの重なりしか見ない）。
    title, guide = [command for command in inside if command.kind == "text"]
    rows = [row for row in canvas.boxes if row.name.startswith("row_")]
    assert len(rows) == 6 and not [row.name for row in rows for text in (title, guide) if touching(row.bounds, text.bounds)]


# --- リプレイ ---
REPLAY = ReplayView(camera="chase", speed=4, paused=False, pos_ms=52_350, length_ms=241_650, lap=3, hud=None)
WIDEST_REPLAY = fixtures.build("replay", "extreme")
BAND_BOX = (76, 216, 154, 22)  # 再生の帯。案内の行があると、上へ8画素伸びる


def replay_canvas(**change) -> Canvas:
    return screen_canvas("replay", dataclasses.replace(REPLAY, **change))


def test_screens_replay_shows_the_camera_the_speed_the_times_and_the_lap_in_the_band():
    canvas = replay_canvas()
    assert [(box.name, box.bounds) for box in canvas.boxes] == [("band", BAND_BOX)]  # HUDは、無い
    assert texts_in(canvas) == ["CHASE", "1X", "0:52.350 / 4:01.650", "LAP 3"]
    ground = commands_in(canvas, "band")[0]
    assert (ground.kind, ground.bounds, ground.col) == ("rect", BAND_BOX, screens.COL_PANEL)
    assert texts_in(replay_canvas(camera="bumper"))[0] == "BUMPER" and set(screens.CAMERA_TEXTS) == set(camera.REPLAY_CAMERAS)
    assert [texts_in(replay_canvas(speed=speed))[1] for speed in playback.SPEEDS] == ["-2X", "1/4X", "1/2X", "1X", "2X", "4X"]
    # 帯は、略図の囲みと、速度の囲みの間。下の端が、そろう。
    assert BAND_BOX[0] >= HUD_BOXES["map"][0] + HUD_BOXES["map"][2] and BAND_BOX[0] + BAND_BOX[2] <= HUD_BOXES["speed"][0]
    assert {box[1] + box[3] for box in (BAND_BOX, HUD_BOXES["map"], HUD_BOXES["speed"])} == {238}


def test_screens_replay_says_when_it_stands_still_and_still_shows_the_speed():
    paused = replay_canvas(paused=True, speed=-8)
    assert texts_in(paused) == ["START/ENTER MENU  X/B EXIT", "CHASE", "PAUSE", "-2X", "0:52.350 / 4:01.650", "LAP 3"]
    mark = next(command for command in paused.commands if getattr(command, "text", "") == "PAUSE")
    assert mark.col == screens.COL_LIT


@pytest.mark.parametrize("pos_ms, paused, guided", [(0, False, True), (2_999, False, True), (3_000, False, False), (241_650, False, False), (3_000, True, True), (0, True, True)])
def test_screens_replay_guide_is_there_for_three_seconds_and_while_it_stands_still(pos_ms, paused, guided):
    canvas = replay_canvas(pos_ms=pos_ms, paused=paused)
    assert ("START/ENTER MENU  X/B EXIT" in texts_in(canvas)) is guided and ("PAUSE" in texts_in(canvas)) is paused
    (box,) = canvas.boxes
    assert box.bounds == ((76, 208, 154, 30) if guided else BAND_BOX)
    # 案内の行が出ても、消えても、ほかの字は、動かない（上へ伸びるだけ）。
    places = {command.text: command.bounds for command in canvas.commands if command.kind == "text"}
    assert (places["CHASE"][1], places["1X"][1], places["LAP 3"][1]) == (218, 218, 226)


@pytest.mark.parametrize("pos_ms, length_ms, filled", [(0, 100_000, 0), (50_000, 100_000, 77), (99_999, 100_000, 153), (100_000, 100_000, 154), (25_000, 100_000, 38), (0, 0, 0)])
def test_screens_replay_progress_bar_grows_from_the_left_to_the_whole_width(pos_ms, length_ms, filled):
    bars = [command for command in replay_canvas(pos_ms=pos_ms, length_ms=length_ms).commands if command.kind == "rect" and command.h == 2]
    assert (bars[0].bounds, bars[0].col) == ((76, 234, 154, 2), screens.COL_CELL)  # 帯の下の端から、2画素上
    assert [(bar.bounds, bar.col) for bar in bars[1:]] == ([((76, 234, filled, 2), screens.COL_TEXT)] if filled else [])


def test_screens_replay_draws_the_hud_of_the_race_with_the_same_parts():
    # HUDを出すときは、走行の画面の4つの囲みが、そのまま出る。逆向きの知らせは、値が真でも、出さない。
    alone, both = screen_canvas("race", RACE), replay_canvas(hud=RACE)
    assert [box.name for box in both.boxes] == ["lap", "times", "map", "speed", "band"] and both.commands[:len(alone.commands)] == alone.commands
    assert "wrong_way" not in [box.name for box in replay_canvas(hud=dataclasses.replace(RACE, wrong_way=True)).boxes]
    assert len(both.commands) <= 145  # 走行の画面の約135に、帯の分


def test_screens_replay_the_band_the_hud_and_the_menu_do_not_touch_each_other_with_the_widest_values():
    # はみ出しの検査は、文字どうしの重なりしか数えない。ここでは、囲みも見る。帯は、案内の行がある、いちばん高い形。
    assert WIDEST_REPLAY.paused and WIDEST_REPLAY.hud is not None
    for name, count in (("replay", 5), ("replay_with_menu", 6)):
        canvas = fixtures.compose(name, "extreme")
        assert find_violations(canvas) == [] and overlapping_texts(canvas.commands) == []
        outer = [box for box in canvas.boxes if box.parent == SCREEN_BOX]
        assert [box.name for box in outer] == ["lap", "times", "map", "speed", "band", "replay_menu"][:count]
        for index, box in enumerate(outer):
            assert not [other.name for other in outer[index + 1:] if touching(box.bounds, other.bounds)], box.name
    # 帯の中の字と、進みの棒も、重ならない。
    ground, *inside = commands_in(screen_canvas("replay", WIDEST_REPLAY), "band")
    bars, small = [command for command in inside if command.kind == "rect"], [command for command in inside if command.kind == "text"]
    assert len(bars) == 2 and not [(a.text, b.bounds) for a in small for b in bars if touching(a.bounds, b.bounds)]


def test_screens_replay_menu_lists_the_buttons_of_the_replay():
    canvas = screen_canvas("replay_menu", MENUS["replay_menu"])
    assert texts_in(canvas, "replay_menu") == [
        "REPLAY", "Z/A          PLAY / PAUSE", "LEFT/RIGHT   SPEED", "UP/DOWN      LAP", "C/BACK       CAMERA", "S/X          HUD",
    ]
    box = next(box for box in canvas.boxes if box.name == "replay_menu")
    first = commands_in(canvas, "replay_menu")[0]
    assert (first.kind, first.bounds, first.col) == ("rect", box.bounds, screens.COL_PANEL) and 2 * box.x + box.w == SCREEN_W
    # 行の帯が、題と一覧の字に、1画素もかからない。
    rows = [row for row in canvas.boxes if row.name.startswith("row_")]
    small = [command for command in commands_in(canvas, "replay_menu") if command.kind == "text"]
    assert len(rows) == 2 and not [row.name for row in rows for text in small if touching(row.bounds, text.bounds)]


# --- 知らせの1行 ---
@pytest.mark.parametrize("screen", ["title", "select", "options", "result"])
def test_screens_menus_show_the_notice_as_one_more_line_in_its_own_box(screen):
    notice = "SAVE DATA UNREADABLE. USING DEFAULTS"
    without, canvas = screen_canvas(screen, MENUS[screen]), screen_canvas(screen, dataclasses.replace(MENUS[screen], notice=notice))
    assert "notice" not in [box.name for box in without.boxes]  # 無いときは、囲みも、下に敷く矩形も作らない
    assert texts_in(canvas, "notice") == [notice] and sorted(texts_in(canvas)) == sorted([*texts_in(without), notice])  # ほかの行は、そのまま
    box, guide = (next(box for box in canvas.boxes if box.name == name) for name in ("notice", "guide"))
    assert box.y + box.h <= guide.y  # 案内の帯の、すぐ上


@pytest.mark.parametrize("notice", storage.NOTICES)
@pytest.mark.parametrize("screen", ["title", "select", "options", "result"])
def test_screens_menus_with_every_notice_stay_inside_the_screen_and_the_box(screen, notice):
    canvas = screen_canvas(screen, dataclasses.replace(fixtures.build(screen, "extreme"), notice=notice))
    assert find_violations(canvas) == []
    assert overlapping_texts(canvas.commands) == [] and lines_too_close(canvas) == []  # 行が重ならない


def test_screens_notice_box_has_room_for_78_characters_and_no_more():
    # 知らせの文の長さの上限。囲みの内に収まるのは、78字まで（文は cp_core/storage.py の NOTICES。いまは、いちばん長くて51字）。
    assert find_violations(screen_canvas("title", TitleView(cursor="time_attack", notice="X" * 78))) == []
    assert [violation.kind for violation in find_violations(screen_canvas("title", TitleView(cursor="time_attack", notice="X" * 79)))] == ["off_screen", "out_of_box"]
    assert max(len(notice) for notice in storage.NOTICES) <= 78


# --- 画面の登録 ---
def test_screens_registry_holds_the_builders():
    assert SCREENS == {
        "title": screens.build_title, "select": screens.build_select, "options": screens.build_options, "race": screens.build_race, "pause": screens.build_pause,
        "result": screens.build_result, "replay": screens.build_replay, "replay_menu": screens.build_replay_menu, "debug": build_debug,
    }


@pytest.mark.parametrize("screen", sorted(SCREENS))
def test_screens_no_screen_paints_over_the_whole_picture(screen):
    # 背景は塗らない（消すのは、描く側）。塗ると、走行の上に重ねたとき、3Dの絵が消える。字は、英数字と記号だけ。
    for variant in fixtures.VARIANTS:
        canvas = screen_canvas(screen, fixtures.build(screen, variant))
        assert all(command.w * command.h < SCREEN_W * SCREEN_H // 4 for command in canvas.commands if command.kind == "rect")
        assert all(text.isascii() and text.isprintable() and text == text.upper() for text in texts_in(canvas))


def test_screens_registry_has_the_same_names_as_the_logic():
    # 突き合わせ（見本データを含めた形は tests/test_fixtures.py）。
    assert set(SCREENS) == set(SCREEN_NAMES) and len(SCREENS) == len(SCREEN_NAMES)


@pytest.mark.parametrize("screen", sorted(SCREENS))
@pytest.mark.parametrize("variant", fixtures.VARIANTS)
def test_screens_every_screen_builds_without_violations_in_every_variant(screen, variant):
    canvas = Canvas()
    SCREENS[screen](canvas, fixtures.build(screen, variant))
    assert canvas.commands, "画面が、描画命令を1つも残さない"
    assert find_violations(canvas) == []


# --- アプリから画面への配線 ---
def app_method(name: str) -> ast.FunctionDef:
    """app.py の App のメソッドを、ソースから読む。pyxel は読み込まない。"""
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    found = [
        node
        for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef) and cls.name == "App"
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    assert len(found) == 1, name
    return found[0]


def is_self_attribute(node, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.value, ast.Name) and node.value.id == "self"


def assigned_once(function: ast.FunctionDef, name: str) -> list:
    """function の中で、名 name へ代入している文の一覧。"""
    return [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
    ]


def values_given_to(function: ast.FunctionDef, called: str) -> dict:
    """function の中の、名 called の、ただ1つの呼び出しへ、名を付けて渡している値 {名: 式の文}（位置で渡した値は、番号が鍵）。"""
    calls = [call for call in ast.walk(function) if isinstance(call, ast.Call) and ast.unparse(call.func) == called]
    assert len(calls) == 1, called
    return {**dict(enumerate(ast.unparse(arg) for arg in calls[0].args)), **{keyword.arg: ast.unparse(keyword.value) for keyword in calls[0].keywords}}


def test_screens_app_shows_the_input_frame_it_gave_to_the_screens():
    # 守りのテスト。debug の入力フレームの2行は、実機で、実物のコントローラーの値を見るための表示。
    # update() の `self.frame = frame` を消しても、表示用の値に NEUTRAL を入れても、世界へは正しい入力フレームが届くので、道具は全部通り、
    # 表示だけが0と「HELD -」で固まる（run も web-smoke も、2Dの絵は「描画命令の画素がある」までしか見ない。巡回は、見本データで描くので、
    # この配線を通らない）。見るのは、ソースの上のつながりだけ。
    update = app_method("update")
    # (1) update() が、このtickの入力フレームを1度だけ読み、同じ名のまま、self.frame に残し、画面の状態へ渡し、入力の跡に入れる
    # （どれも、離すまで0を掛ける前のもの。掛けるのは、画面の状態の中）。タブが隠れた後の1回だけ、押した瞬間が空になる（tests/test_web_bridge.py）。
    assert [ast.unparse(node.value) for node in assigned_once(update, "frame")] == ["self.tab.frame_for(self.flow, self.read_frame())"]
    assert [ast.unparse(value) for value in self_attribute_values(update, "frame")] == ["frame"]
    assert values_given_to(update, "self.flow.step") == {0: "frame"} and values_given_to(update, "quantize") == {0: "frame"}
    # (2) debug の値の、入力フレームに、self.frame を入れる。
    assert values_given_to(app_method("debug_view"), "DebugView")["frame"] == "self.frame"


def test_screens_app_draws_every_view_of_the_flow_in_order_and_puts_the_debug_in_place_of_the_race():
    # 守りのテスト。いま描くものを作る picture()：画面の状態の view() の並びの順に、名で画面の登録を引いて、同じ Canvas へ組み立てる。
    # debug は、並びに走行の画面があり、出す設定のときだけ、走行の画面（HUD）と、同じ所で差し替える（ポーズは、その上のまま。HUDと、両方は出さない）。
    # 既定で debug を出す形、順を逆にする形（ポーズが、HUDに隠れる）は、道具では見えない（巡回は、見本データで描く）。
    picture = app_method("picture")
    first = picture.body[1]  # 説明の文の次
    assert ast.unparse(first) == "views = self.flow.view()"
    # 条件は2つだけ：debug を出すかと、その中の、差し替えるのは走行の画面か（リプレイと、メニューは、差し替えない。世界の有無では見ない。ポーズから操作設定を
    # 開いている間も、世界はある）。
    conditions = [node for node in ast.walk(picture) if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.BoolOp))]
    assert [ast.unparse(node.test) for node in conditions] == ["self.show_debug", "name == SCREEN_RACE"]
    shown, _ = conditions
    assert shown in picture.body and not shown.orelse
    assert [ast.unparse(node) for node in shown.body] == [
        "views = tuple(((SCREEN_DEBUG, self.debug_view(self.flow.session)) if name == SCREEN_RACE else (name, view) for name, view in views))",
    ]
    assert len(assigned_once(picture, "views")) == 2  # ほかに、並びを変える所は無い
    loops = [node for node in picture.body if isinstance(node, ast.For)]
    assert [ast.unparse(loop) for loop in loops] == ["for name, view in views:\n    SCREENS[name](canvas, view)"]
    assert [ast.unparse(node.value) for node in assigned_once(picture, "canvas")] == ["Canvas()"] and loops[0].lineno > shown.lineno
    returned = [ast.unparse(node.value) for node in ast.walk(picture) if isinstance(node, ast.Return)]
    assert returned == ["Picture(self.ticks, views, tuple(canvas.commands), self.flow.shown())"]
    # 既定はHUD。検証の口でも、同じ。替えるのは、入力を読む所の1か所（入力アダプタの、入力フレームに入らない口）。
    assert [ast.unparse(value) for value in self_attribute_values(app_method("__init__"), "show_debug")] == ["False"]
    toggles = [node for node in ast.walk(app_method("read_frame")) if isinstance(node, ast.If) and "show_debug" in ast.unparse(node)]
    assert [ast.unparse(node) for node in toggles] == ["if self.adapter.debug_pressed():\n    self.show_debug = not self.show_debug"]


def self_attribute_values(function: ast.FunctionDef, name: str) -> list:
    """function の中で、self.<name> へ代入している値の一覧。"""
    return [
        node.value
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and any(is_self_attribute(target, name) for target in node.targets)
    ]


def test_screens_app_asks_for_the_sound_after_every_step_and_listens_to_the_tab():
    # 守りのテスト。音の配線。数は、道具 run が参照と照らすが、時間を測る内側にあること、音量が保存した設定から来ること、タブの合図がつながっていることは、
    # デスクトップ版の道具では見えない（合図は、web-smoke の筋書き tab）。
    update, init = app_method("update"), app_method("__init__")
    order = [ast.unparse(node) for node in update.body]
    at = order.index("self.flow.step(frame)")
    assert order[at - 1:at + 2] == ["held_ticks = self.flow.held_ticks", "self.flow.step(frame)", "self.audio.step(self.sound(held_ticks))"]
    # 音の要求は、世界を進めなかった更新なら、リプレイの、録ってある音の値から（無ければ None で、音なし。判定は、し直さない）。進めた更新なら、世界から。
    # 画面の名では決めない。どちらの値も、画面の状態から、そのつど引く（前の更新の値を控えると、メニューや一時停止の間も、鳴り続ける）。
    assert [ast.unparse(node) for node in app_method("sound").body[1:]] == [
        "if self.flow.held_ticks != held_before:\n    heard = self.flow.replay_heard()\n    self.replay_ticks += heard is not None\n    return self.audio_model.request(heard)",
        "return self.audio_model.step(audio_model.heard_from(self.flow.session, tuple((event for event in self.flow.events if event.kind in GEAR_EVENTS))))",
    ]
    assert order.index("started_s = time.perf_counter()") < at + 1 < order.index("ended_s = time.perf_counter()")
    given = values_given_to(init, "AudioPlayer")
    assert given == {0: "pyxel", 1: "audio_entry", 2: "saved.settings.sfx_volume"}
    starts = [call for call in ast.walk(init) if isinstance(call, ast.Call) and is_attribute_of(call.func, "pyxel", "init")]
    assert self_attribute_values(init, "audio")[0].lineno > starts[0].lineno  # チャンネルと音色は、Pyxelを始めた後にしか、足せない
    assert [ast.unparse(value) for value in self_attribute_values(init, "tab")] == ["web_bridge.HiddenTab(self.audio.stop_all)"]
    assert values_given_to(init, "self.tab.watch") == {0: "js"}
    for name in ("finish_run", "finish_probe"):
        assert ast.unparse(app_method(name)).count("'audio': self.audio.report()") == 1, name
        # 音量は、鳴らす側が、いま使っている値（設定や、画面の状態の値を写すと、鳴らす側へ届いていなくても、合う）。
        assert ast.unparse(app_method(name)).count("'sfx_volume': self.audio.volume") == 1, name
    # 音量は、更新のたびに、画面の状態の値を渡す。音の要求を反映した後（同じ更新の音なしで、試し鳴らしが切れないように）。替わった更新だけ、変速の音を1つ、
    # 走行中と同じ式と強さで鳴らす。
    assert order[at + 2] == "self.follow_volume()"
    assert [ast.unparse(node) for node in app_method("follow_volume").body[1:]] == [
        "before = self.audio.volume", "self.audio.set_volume(self.flow.sfx_volume)",
        "if self.audio.volume != before:\n    self.audio.sample(audio_model.effect_sound(self.audio_model.values, audio_model.SHIFT, audio_model.SHIFT_STRENGTH))",
    ]


def is_attribute_of(node, owner: str, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.value, ast.Name) and node.value.id == owner


def test_screens_app_passes_the_notice_to_the_view_and_reports_it_from_the_view():
    # 守りのテスト。知らせの1行（保存先を切り替えた、保存が読めない）が、画面の状態を通って、表示用の値へ渡っていること。
    # ふつうの起動では知らせが無いので、渡し忘れても、run も、web-smoke のほかの筋書きも通る。落ちるのは、
    # 保存先に触れると例外になる筋書き（storage_blocked）だけ。ここでは、ソースの上のつながりを見る。
    # (1) __init__() が、画面の状態を1度だけ作り、知らせを渡す。保存先の切り替えの知らせが先で、無ければ、読み込みの知らせ（一度に出すのは、多くて1つ）。
    # どの画面が知らせを持つかは、tests/test_flow.py（タイトル、選択、操作設定、リザルト）。
    init = app_method("__init__")
    assert [ast.unparse(value) for value in self_attribute_values(init, "flow")] == [
        "Flow(data, replace(saved, notice=selected.notice or saved.notice), profile.Keeper(store, saved).keep, start)"
    ]
    # (2) render() が、描いたもの（表示用の値の並びを持つ）を、描いた後に self.drawn に残す。
    render = app_method("render")
    assert [ast.unparse(node) for node in render.body[1:]] == ["picture = self.picture()", "self.paint(picture)", "self.drawn = picture"]
    # (3) 結果に入れる知らせは、最後に描いた表示用の値の並びから取る（知らせを持つ画面が無ければ、空）。アプリや画面の状態が持つ知らせを、直に入れない。
    report = app_method("storage_report")
    assert [ast.unparse(node.value) for node in assigned_once(report, "views")] == ["() if self.drawn is None else self.drawn.views"]
    assert [ast.unparse(node.value) for node in assigned_once(report, "notice")] == ["next((view.notice for _, view in views if hasattr(view, 'notice')), '')"]
    assert not [node for node in ast.walk(report) if is_self_attribute(node, "flow")]
    # (4) 結果の2つの口（画面なしで回す口と、外から渡す値）が、どちらも storage_report() を呼ぶ。
    for name in ("finish_run", "finish_probe"):
        calls = [
            call for call in ast.walk(app_method(name))
            if isinstance(call, ast.Call) and is_self_attribute(call.func, "storage_report")
        ]
        assert len(calls) == 1, name


def test_screens_app_holds_no_world_and_shows_the_car_of_the_world_of_the_flow():
    # 守りのテスト。debug の車の値の2行は、実機で、車が動いていることを見るための表示。
    # アプリが、別の世界（作ったばかりの、止まった車）を持って、そこから車の値を作っても、道具は全部通る（run も web-smoke も、2Dの絵は
    # 「描画命令の画素がある」までしか見ない）。ここでは、ソースの上のつながりを見る。
    # (1) アプリは、世界を持たず、作らない。世界を読むのは、いつも self.flow.session。
    source = APP_PY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert not names & {"Sim", "make_sim"} and "self.sim" not in source
    sessions = {ast.unparse(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "session"}
    assert sessions == {"self.flow"}
    # (2) 画面の状態は、Pyxelを始める前に作る（渡された開始の指定の、無い id は、ウィンドウを開く前に、分かる文の例外で止まる）。
    init = app_method("__init__")
    assert [arg.arg for arg in init.args.args][:5] == ["self", "selected", "data", "scene", "start"]
    starts = [call for call in ast.walk(init) if isinstance(call, ast.Call) and is_attribute_of(call.func, "pyxel", "init")]
    assert len(starts) == 1 and self_attribute_values(init, "flow")[0].lineno < starts[0].lineno
    # (3) debug の車の値と tick を、受け取った世界から作る（小数を、ここで丸めない）。渡すのは、画面の状態の、いまの世界。
    given = values_given_to(app_method("debug_view"), "DebugView")
    assert (given["car"], given["tick"], given["renders"]) == ("car_view(session)", "session.tick", "self.renders")
    assert values_given_to(app_method("picture"), "self.debug_view") == {0: "self.flow.session"}


def ring_adds(function: ast.FunctionDef, ring: str) -> list:
    """function の中の、self.<ring>.add(...) の呼び出しの一覧。"""
    return [
        call for call in ast.walk(function)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "add" and is_self_attribute(call.func.value, ring)
    ]


def test_screens_app_shows_the_times_it_measures_on_every_start():
    # 守りのテスト。debug の処理時間の2行は、実機で、人が読んで知らせるための表示（計画の段0の通過条件）。
    # 処理時間の輪へ値を足し忘れても、表示用の値へ渡し忘れても、道具は全部通る（画面は「2Dの描画命令の画素がある」までしか見ない）。
    # ここでは、ソースの上のつながりを見る。
    # (1) __init__() が、処理時間の輪を2つ作る（更新と実描画）。検証の口があるかどうかに、よらない。
    init = app_method("__init__")
    made = [
        node for node in ast.walk(init)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple)
        and [is_self_attribute(target, name) for target, name in zip(node.targets[0].elts, ("update_ring", "render_ring"))] == [True, True]
    ]
    assert len(made) == 1 and isinstance(made[0].value, ast.Tuple)
    sizes = [call.args[0].id for call in made[0].value.elts if isinstance(call, ast.Call) and call.func.id == "PerfRing"]
    assert sizes == ["UPDATE_RING", "RENDER_RING"]
    conditional = [node for node in ast.walk(init) if isinstance(node, (ast.If, ast.IfExp)) and made[0] in ast.walk(node)]
    assert conditional == []
    # (2) update() が、更新のたびに、更新の輪へ、draw() が、実描画のたびに、実描画の輪へ、1度ずつ足す。
    update, draw = app_method("update"), app_method("draw")
    assert len(ring_adds(update, "update_ring")) == 1 and len(ring_adds(draw, "render_ring")) == 1
    assert not ring_adds(update, "render_ring") and not ring_adds(draw, "update_ring")
    for call in ring_adds(update, "update_ring") + ring_adds(draw, "render_ring"):
        assert [arg.id for arg in call.args] == ["started_s", "ended_s"]
    # (3) debug の処理時間の値を、view_of(更新の輪, 実描画の輪, 起動にかかった時間, ページの時間) で作る。
    assert values_given_to(app_method("debug_view"), "DebugView")["perf"] == "view_of(self.update_ring, self.render_ring, self.boot_s, self.page_s)"
    # (4) 起動にかかった時間は、update() が、最初の更新で1度だけ決める。main() の始まりの実時間から。
    boots = self_attribute_values(update, "boot_s")
    assert len(boots) == 1 and isinstance(boots[0], ast.BinOp) and isinstance(boots[0].op, ast.Sub)
    assert is_self_attribute(boots[0].right, "boot_started_s")
