"""見本データ（cp_ui.fixtures）のテストと、画面の一覧の突き合わせ。Pyxelは使わない。

突き合わせ：ロジックが持つ画面の名（cp_core.flow の SCREEN_NAMES）、画面の登録（cp_ui.screens の SCREENS）の鍵、
見本データが組み立てられる画面（全部の変種）が、同じ集まりであること。登録の無い画面があれば、ここで落ちる。
"""
import dataclasses

import pytest

import input_reference
from cp_core import datadefs, race, replay, storage, track, views
from cp_core.flow import SCREEN_NAMES
from cp_core.input_frame import BUTTONS, InputFrame, quantize
from cp_core.vehicle import REVERSE
from cp_core.views import (
    CarView, DebugView, MapView, OptionsView, PauseView, PerfView, RaceView, ReplayMenuView, ReplayView, ResultView, SelectView, TitleView,
)
from cp_ui import fixtures, screens
from cp_ui.canvas import Canvas
from cp_ui.check import find_violations
from cp_ui.screens import SCREENS

VIEW_TYPES = {
    "title": TitleView, "select": SelectView, "options": OptionsView, "race": RaceView, "pause": PauseView, "result": ResultView, "replay": ReplayView,
    "replay_menu": ReplayMenuView, "debug": DebugView,
}
NOTICE_SCREENS = ("title", "select", "options", "result")  # 知らせの1行を持つ画面


def test_fixtures_has_a_typical_and_an_extreme_variant():
    assert fixtures.VARIANTS == ("typical", "extreme")


@pytest.mark.parametrize("variant", fixtures.VARIANTS)
@pytest.mark.parametrize("screen", VIEW_TYPES)
def test_fixtures_every_screen_is_a_view_value_that_cannot_be_changed(screen, variant):
    view = fixtures.build(screen, variant)
    assert type(view) is VIEW_TYPES[screen]
    name = dataclasses.fields(view)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(view, name, getattr(view, name))


# --- 知らせ ---
@pytest.mark.parametrize("screen", NOTICE_SCREENS)
def test_fixtures_extreme_carries_the_longest_notice_of_the_storage_notices(screen):
    # 知らせの文は、保存の口（cp_core/storage.py）の組から引く。文を足したり伸ばしたりすると、極端な値も一緒に変わる。
    notice = fixtures.build(screen, "extreme").notice
    assert notice == fixtures.longest_notice() and notice in storage.NOTICES
    assert all(len(notice) >= len(other) for other in storage.NOTICES)
    assert notice == "SAVE STORAGE UNAVAILABLE. PROGRESS WILL NOT BE KEPT" and len(notice) == 51
    assert fixtures.build(screen, "typical").notice == ""  # ふつうの値は、知らせが無い


def test_fixtures_only_the_menus_carry_a_notice():
    assert {screen for screen in SCREEN_NAMES if hasattr(fixtures.build(screen, "extreme"), "notice")} == set(NOTICE_SCREENS)


def test_fixtures_longest_notice_follows_the_notices_of_the_storage(monkeypatch):
    longer = "SAVE STORAGE UNAVAILABLE. A NOTICE THAT IS LONGER THAN ALL THE OTHERS"
    monkeypatch.setattr(fixtures, "NOTICES", (*storage.NOTICES, longer))
    assert fixtures.longest_notice() == longer
    assert fixtures.build("title", "extreme").notice == longer


# --- メニューと、HUD ---
def test_fixtures_select_extreme_carries_the_longest_car_name_and_both_marks():
    view = fixtures.build("select", "extreme")
    assert len(view.car_name) == datadefs.NAME_MAX == 14 and view.car_name == "W" * 14
    assert 1 < view.car_number < view.car_count  # 左右へ替えられる印が、両方出る
    assert len(str(view.car_count)) == 2 and view.transmission == "MT" and view.assist is False


def test_fixtures_options_typical_is_what_the_app_shows_with_the_shipped_data():
    # ふつうの値は、実物の定義データの字と既定の段階で、デジタル操作の側、知らせなし。cp_ui からは定義データを読めないので、手で書いた値を、ここで照らす。
    flow = input_reference.make_flow()
    for name in ("down", "confirm", "down", "right", "down", "down"):  # タイトルから開いて、CONTROL を DIGITAL へ、STEER SPEED の行へ
        flow.step(InputFrame(held=frozenset({name}), pressed=frozenset({name})))
    assert flow.view() == (("options", fixtures.build("options", "typical")),)


def test_fixtures_options_extreme_is_the_tightest_form():
    # 行がいちばん多いアナログ操作の側。字は字数の上限いっぱい、段階と音量は上限、いちばん下の行を選び、いちばん長い知らせも出す。
    view = fixtures.build("options", "extreme")
    assert view.digital is False and len(view.levels) == 7 > len(fixtures.build("options", "typical").levels) and view.cursor == views.option_rows(False)[-1]
    assert {word for row in view.levels for word in (row.label, row.low, row.high)} == {"W" * datadefs.ITEM_WORD_MAX} and datadefs.ITEM_WORD_MAX == 14
    assert {row.level for row in view.levels} == {5} and (view.sfx_volume, view.bgm_volume, view.pedals) == (10, 10, "r_stick")


def test_fixtures_times_and_counts_of_the_extreme_are_the_widest_the_views_can_hold():
    race_view, result = fixtures.build("race", "extreme"), fixtures.build("result", "extreme")
    assert (race_view.lap, race_view.time_ms, race_view.best_ms, race_view.diff_ms) == (999, 5_999_999, 5_999_999, 99_999)
    assert (views.COUNT_MAX, views.TIME_MAX_MS, views.DIFF_MAX_MS) == (999, 5_999_999, 99_999)
    assert len(result.laps) == race.HISTORY_MAX == 5 and result.recoveries == 999 and result.best_ms == 5_999_999
    assert {(row.number, row.time_ms, row.valid) for row in result.laps} == {(999, 5_999_999, True)}  # 無効の周の VOID より、時刻のほうが長い
    # ふつうの値には、無効の周もある（色が違う字を、巡回の絵で見る）。
    assert [row.valid for row in fixtures.build("result", "typical").laps] == [True, False, True]


def test_fixtures_race_extreme_fills_the_hud():
    # 速度は3桁、ギアは後退（R）、タコメーターは右端まで（赤い棒も描かせる）、作動の印は3つ、逆向きの知らせも出す。
    view = fixtures.build("race", "extreme")
    assert (view.speed_kmh, view.gear, view.rev) == (999, REVERSE, 1000) == (views.KMH_MAX, REVERSE, views.REV_FULL)
    assert view.shift_cue and view.abs_active and view.tcs_active and view.counter and view.wrong_way
    # ふつうの値は、どれも消えている（命令の数は、これで見る）。前周との差は、2つの変種で、符号が違う（色が違う字を、巡回の絵で見る）。
    typical = fixtures.build("race", "typical")
    assert not (typical.shift_cue or typical.abs_active or typical.tcs_active or typical.counter or typical.wrong_way)
    assert typical.diff_ms < 0 < view.diff_ms and 0 < typical.rev < typical.rev_cue < 1000


def test_fixtures_race_maps_are_closed_loops_and_the_extreme_fills_the_figure():
    for variant in fixtures.VARIANTS:
        course = fixtures.build("race", variant).course
        assert type(course) is MapView and len(course.points) == views.MAP_POINTS == 48 and len(set(course.points)) == 48
        # 隣の点とは、最後から頭へ戻る所も、6画素の内（閉じた輪）。
        assert all(max(abs(a - c), abs(b - d)) <= 6 for (a, b), (c, d) in zip(course.points, (*course.points[1:], course.points[0])))
        xs, ys = zip(*course.points)
        assert (min(xs), min(ys), max(ys)) == (0, 0, course.height - 1) and max(xs) < views.MAP_W and course.height <= views.MAP_H
        assert course.points[0] == ((course.line[0] + course.line[2]) // 2, (course.line[1] + course.line[3]) // 2)  # 印は、頭の点の上
    assert (max(xs), max(ys)) == (65, 41) == (views.MAP_W - 1, views.MAP_H - 1)  # 極端な値は、図の幅と高さを、いっぱいに使う
    assert fixtures.build("race", "extreme").car_at == (65, 41)  # 自車の点は、角


# --- 重ねた組 ---
def test_fixtures_overlays_are_screens_drawn_one_over_the_other_on_one_canvas():
    assert fixtures.OVERLAYS == {"race_pause": ("race", "pause"), "replay_with_menu": ("replay", "replay_menu")}
    assert fixtures.canvas_names() == (*SCREENS, "race_pause", "replay_with_menu")
    assert not set(fixtures.OVERLAYS) & set(SCREEN_NAMES)  # 画面の名ではない
    for variant in fixtures.VARIANTS:
        for screen in SCREENS:
            alone = Canvas()
            SCREENS[screen](alone, fixtures.build(screen, variant))
            assert fixtures.compose(screen, variant).commands == alone.commands
        # ポーズを重ねている間、画面の状態は、逆向きの知らせを消した値を渡し、操作のメニューを重ねている間、再生は、止まっている（tests/test_flow.py、
        # tests/test_replay_screen.py）。見本も、同じ。
        for name, lower, change, upper in (("race_pause", "race", {"wrong_way": False}, "pause"), ("replay_with_menu", "replay", {"paused": True}, "replay_menu")):
            both = Canvas()
            SCREENS[lower](both, dataclasses.replace(fixtures.build(lower, variant), **change))
            below = len(both.commands)
            SCREENS[upper](both, fixtures.build(upper, variant))
            made = fixtures.compose(name, variant)
            assert made.commands == both.commands and [box.name for box in made.boxes] == [box.name for box in both.boxes] and 0 < below < len(made.commands)
    with pytest.raises(KeyError):
        fixtures.compose("no_such_screen", "typical")
    with pytest.raises(KeyError):
        fixtures.compose("race_pause", "no_such_variant")


def test_fixtures_pause_extreme_picks_the_item_with_the_longest_text():
    cursor = fixtures.build("pause", "extreme").cursor
    assert max(views.PAUSE_ITEMS, key=lambda name: len(screens.ITEM_TEXTS[name])) == cursor != fixtures.build("pause", "typical").cursor


# --- リプレイ ---
def test_fixtures_replay_extreme_is_the_tightest_form():
    # いちばん長いカメラの名と速さの字、出しうるいちばん長い時刻（残す回分の数の上限ぶん）と周の数、止まっている（印と、案内の行が出る）、HUDも桁いっぱい。
    view = fixtures.build("replay", "extreme")
    assert (view.camera, view.speed, view.paused, view.lap) == ("bumper", 1, True, 999) and screens.PACE_TEXTS[view.speed] == "1/4X"
    assert all(len(screens.CAMERA_TEXTS[view.camera]) >= len(text) for text in screens.CAMERA_TEXTS.values())
    assert view.pos_ms == view.length_ms == (replay.COUNT_MAX - 1) * 50 == 599_950  # 12,000回分。3 tick は 50 ms
    assert view.hud == dataclasses.replace(fixtures.build("race", "extreme"), wrong_way=False)
    # ふつうの値は、HUDなしで、等速で動いていて、案内の行も消えている（いちばん長く見る形）。
    typical = fixtures.build("replay", "typical")
    assert (typical.camera, typical.speed, typical.paused, typical.hud) == ("chase", 4, False, None) and screens.GUIDE_MS <= typical.pos_ms < typical.length_ms
    # リザルトは、どちらの変種も、REPLAY が並ぶ形（行の数が、多いほう）。
    assert all(fixtures.build("result", variant).replay for variant in fixtures.VARIANTS)


# --- debug ---
def test_fixtures_debug_extreme_holds_the_longest_values():
    view = fixtures.build("debug", "extreme")
    assert (view.tick, view.renders) == (9_999_999, 9_999_999)
    # 舵のアナログ値が −1（符号の分、1字長い）。アクセルとブレーキは最大。ボタンを10個とも押している。
    assert quantize(view.frame)[:6] == (-1000, -1, 1000, 1, 1000, 1)
    assert view.frame.held == frozenset(BUTTONS) and len(view.frame.held) == 10


def test_fixtures_debug_extreme_carries_the_widest_car_values():
    # 車の値は、debug の桁をいっぱいに使う。ギアは後退（R）。位置は、コースの座標の上限の、負の側（符号の分、1字長い）。
    car = fixtures.build("debug", "extreme").car
    assert car == CarView(
        speed_kmh=999, gear=REVERSE, rpm=99_999, x_dm=-200_000, z_dm=-200_000, surface="asphalt", abs_active=True, tcs_active=True, counter=True,
    )  # 作動の印は、3つとも出す
    assert fixtures.farthest_position_dm() == -round(track.MAX_LENGTH_M * 10) == -200_000
    # 路面の種類は、コース（cp_core/track.py）の組から引く。種類を足すと、極端な値も一緒に変わる。
    assert car.surface == fixtures.longest_surface() and car.surface in track.SURFACES
    assert all(len(car.surface) >= len(name) for name in track.SURFACES)


def test_fixtures_longest_surface_follows_the_surfaces_of_the_track(monkeypatch):
    monkeypatch.setattr(fixtures, "SURFACES", (*track.SURFACES, "wet_asphalt"))
    assert fixtures.longest_surface() == "wet_asphalt"


def test_fixtures_debug_extreme_carries_the_widest_measured_times():
    # 処理時間の値は、debug の桁をいっぱいに使う（99.9 ms、毎秒999.9回、999.9秒）。桁を変えると、ここも付いて変わる。
    perf = fixtures.build("debug", "extreme").perf
    assert perf == PerfView(999, 999, 999, 999, 9999, 9999, 9999, 9999)
    assert fixtures.widest_measured(screens.MS_DIGITS) == 999 and fixtures.widest_measured(screens.RATE_DIGITS) == 9999
    assert fixtures.widest_measured(screens.SECONDS_DIGITS) == 9999
    # どの項目も、測れている（「-」より、長い字になる）。
    assert all(value is not None for value in dataclasses.astuple(perf))
    # ふつうの値は、デスクトップ版の形（PAGE は、測れていない）。ほかは、測れている。
    typical = fixtures.build("debug", "typical").perf
    assert typical == PerfView(3, 12, 24, 41, 600, 300, 12, None)
    assert all(a < b for a, b in zip(dataclasses.astuple(typical)[:-1], dataclasses.astuple(perf)[:-1]))


def test_fixtures_debug_typical_is_not_the_extreme():
    typical, extreme = fixtures.build("debug", "typical"), fixtures.build("debug", "extreme")
    assert typical != extreme
    assert typical.tick < extreme.tick and typical.renders < extreme.renders
    assert 0 < len(typical.frame.held) < len(extreme.frame.held)
    # ふつうの値の車は、舗装の上を、前進のギアで走っている。作動の印は、無い。
    assert typical.car == CarView(
        speed_kmh=87, gear=3, rpm=5200, x_dm=1234, z_dm=-56, surface="asphalt", abs_active=False, tcs_active=False, counter=False,
    )
    assert typical.car.speed_kmh < extreme.car.speed_kmh and typical.car.rpm < extreme.car.rpm


# --- 作る口 ---
def test_fixtures_build_gives_the_same_value_every_time():
    for screen in SCREEN_NAMES:
        for variant in fixtures.VARIANTS:
            assert fixtures.build(screen, variant) == fixtures.build(screen, variant)


@pytest.mark.parametrize("screen, variant", [("no_such_screen", "typical"), ("placeholder", "typical"), ("title", "no_such_variant"), ("", ""), ("debug", "")])
def test_fixtures_unknown_screen_or_variant_is_a_key_error(screen, variant):
    with pytest.raises(KeyError):
        fixtures.build(screen, variant)


@pytest.mark.parametrize("screen", SCREEN_NAMES)
def test_fixtures_extreme_text_is_not_shorter_than_the_typical_text(screen):
    def longest(variant: str) -> int:
        canvas = Canvas()
        SCREENS[screen](canvas, fixtures.build(screen, variant))
        return sum(len(command.text) for command in canvas.commands if command.kind == "text")

    assert longest("extreme") > longest("typical") or screen in ("pause", "replay_menu")  # この2つは、選んでいる行だけが違う


# --- 突き合わせ ---
def test_fixtures_logic_screens_registry_and_fixtures_name_the_same_screens():
    logic, registered, with_fixtures = set(SCREEN_NAMES), set(SCREENS), set(fixtures.screen_names())
    assert logic == registered, f"ロジックだけ：{sorted(logic - registered)}、登録だけ：{sorted(registered - logic)}"
    assert registered == with_fixtures, f"登録だけ：{sorted(registered - with_fixtures)}、見本データだけ：{sorted(with_fixtures - registered)}"
    assert logic == {"title", "select", "options", "race", "pause", "result", "replay", "replay_menu", "debug"}  # 重ねる画面（pause、replay_menu、debug）も、入れる
    # 同じ名が2度並んでいない。
    assert len(SCREEN_NAMES) == len(logic) and len(fixtures.screen_names()) == len(with_fixtures)


def test_fixtures_every_logic_screen_builds_in_every_variant():
    assert fixtures.VARIANTS, "変種が1つも無い"
    for screen in SCREEN_NAMES:
        for variant in fixtures.VARIANTS:
            canvas = Canvas()
            SCREENS[screen](canvas, fixtures.build(screen, variant))
            assert canvas.commands, f"{screen}/{variant}: 画面が、描画命令を1つも残さない"
            assert find_violations(canvas) == [], f"{screen}/{variant}"
