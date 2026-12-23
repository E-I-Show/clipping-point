"""見本データ（cp_ui.fixtures）のテストと、画面の一覧の突き合わせ。Pyxelは使わない。

突き合わせ：ロジックが持つ画面の名（cp_core.flow の SCREEN_NAMES）、画面の登録（cp_ui.screens の SCREENS）の鍵、
見本データが組み立てられる画面（全部の変種）が、同じ集まりであること。登録の無い画面があれば、ここで落ちる。
"""
import dataclasses

import pytest

from cp_core import datadefs, race, storage, track, views
from cp_core.flow import SCREEN_NAMES
from cp_core.input_frame import BUTTONS, quantize
from cp_core.vehicle import REVERSE
from cp_core.views import CarView, DebugView, PauseView, PerfView, RaceView, ResultView, SelectView, TitleView
from cp_ui import fixtures, screens
from cp_ui.canvas import Canvas
from cp_ui.check import find_violations
from cp_ui.screens import SCREENS

VIEW_TYPES = {"title": TitleView, "select": SelectView, "race": RaceView, "pause": PauseView, "result": ResultView, "debug": DebugView}
NOTICE_SCREENS = ("title", "select", "result")  # 知らせの1行を持つ画面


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


# --- メニューと、走行の1行 ---
def test_fixtures_select_extreme_carries_the_longest_car_name_and_both_marks():
    view = fixtures.build("select", "extreme")
    assert len(view.car_name) == datadefs.NAME_MAX == 14 and view.car_name == "W" * 14
    assert 1 < view.car_number < view.car_count  # 左右へ替えられる印が、両方出る
    assert len(str(view.car_count)) == 2 and view.transmission == "MT" and view.assist is False


def test_fixtures_times_and_counts_of_the_extreme_are_the_widest_the_views_can_hold():
    race_view, result = fixtures.build("race", "extreme"), fixtures.build("result", "extreme")
    assert race_view == RaceView(lap=999, time_ms=5_999_999, best_ms=5_999_999, lap_valid=False)
    assert (views.COUNT_MAX, views.TIME_MAX_MS) == (999, 5_999_999)
    assert len(result.laps) == race.HISTORY_MAX == 5 and result.recoveries == 999 and result.best_ms == 5_999_999
    assert {(row.number, row.time_ms, row.valid) for row in result.laps} == {(999, 5_999_999, True)}  # 無効の周の VOID より、時刻のほうが長い
    # ふつうの値には、無効の周もある（色が違う字を、巡回の絵で見る）。
    assert [row.valid for row in fixtures.build("result", "typical").laps] == [True, False, True]


def test_fixtures_pause_extreme_picks_the_item_with_the_longest_text():
    cursor = fixtures.build("pause", "extreme").cursor
    assert max(views.PAUSE_ITEMS, key=lambda name: len(screens.ITEM_TEXTS[name])) == cursor != fixtures.build("pause", "typical").cursor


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

    assert longest("extreme") > longest("typical") or screen == "pause"  # ポーズは、選んでいる行だけが違う


# --- 突き合わせ ---
def test_fixtures_logic_screens_registry_and_fixtures_name_the_same_screens():
    logic, registered, with_fixtures = set(SCREEN_NAMES), set(SCREENS), set(fixtures.screen_names())
    assert logic == registered, f"ロジックだけ：{sorted(logic - registered)}、登録だけ：{sorted(registered - logic)}"
    assert registered == with_fixtures, f"登録だけ：{sorted(registered - with_fixtures)}、見本データだけ：{sorted(with_fixtures - registered)}"
    assert logic == {"title", "select", "race", "pause", "result", "debug"}  # 重ねる画面（pause、debug）も、入れる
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
