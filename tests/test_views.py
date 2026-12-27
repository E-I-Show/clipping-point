"""画面ごとの、表示用の値（cp_core.views）のテスト。型と範囲の検査、世界から値を作る所（HUDの、周、タイム、車の値、コース略図。リザルト）。Pyxelは使わない。

画面の移り変わりと、どの画面がどの値を持つか、HUDのために画面の状態が持つ物（終えた周、逆向きの数え）は tests/test_flow.py。
"""
import dataclasses
import functools
import math

import pytest

import input_reference
import scripted
from cp_core import race, views
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import NEUTRAL
from cp_core.playback import SPEEDS
from cp_core.race import FinishedLap
from cp_core.storage import NOTICES
from cp_core.track import build_track
from cp_core.vehicle import REVERSE
from cp_core.views import (
    CourseMap, LapRow, LevelRow, MapView, OptionsView, PauseView, RaceView, ReplayMenuView, ReplayView, ResultView, SelectView, TitleView, option_rows, result_items,
    result_view,
)

ROW = LapRow(number=3, time_ms=75_234, valid=True)
LEVELS = tuple(LevelRow(name=name, label="STEER CURVE", low="SLOW", high="FAST", level=3) for name in ("steer_curve", "steer_speed", "speed_lock", "counter", "pedal_speed"))
SQUARE = MapView(points=((0, 0), (10, 0), (10, 10), (0, 10)), line=(0, -2, 0, 2), height=11)
SAMPLES = {  # 型ごとの、正しい値
    TitleView: TitleView(cursor="time_attack", notice=""),
    SelectView: SelectView(cursor="car", car_name="KAZANE", car_number=1, car_count=4, transmission="AT", assist=True, notice=NOTICES[0]),
    OptionsView: OptionsView(cursor="pedal_speed", digital=True, levels=LEVELS, pedals="button", sfx_volume=0, bgm_volume=10, drift_camera=True, notice=""),
    LevelRow: LEVELS[0],
    RaceView: RaceView(
        lap=2, time_state="run", time_ms=34_567, best_ms=75_234, diff_ms=-312, speed_kmh=148, gear=4, rev=805, rev_cue=904, shift_cue=False,
        abs_active=False, tcs_active=True, counter=False, course=SQUARE, car_at=(5, 0), wrong_way=False,
    ),
    MapView: SQUARE,
    PauseView: PauseView(cursor="resume"),
    ResultView: ResultView(cursor="again", replay=True, best_ms=75_234, laps=(ROW,), recoveries=1, notice=""),
    LapRow: ROW,
    ReplayView: ReplayView(camera="bumper", speed=-8, paused=False, pos_ms=12_345, length_ms=83_456, lap=3, hud=None),
    ReplayMenuView: ReplayMenuView(cursor="exit"),
}
EVERY = pytest.mark.parametrize("view", SAMPLES.values(), ids=lambda view: type(view).__name__)


# --- 型と範囲 ---
@EVERY
def test_views_cannot_be_changed_and_have_no_defaults(view):
    fields = dataclasses.fields(view)
    assert fields and all(field.default is field.default_factory is dataclasses.MISSING for field in fields)
    for field in fields:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(view, field.name, getattr(view, field.name))
    with pytest.raises(TypeError):
        type(view)(*dataclasses.astuple(view))  # 名を付けて渡す（2つの時刻などを、取り違えない）
    # 1つでも渡し忘れたら、作る時に落ちる。
    values = {field.name: getattr(view, field.name) for field in fields}
    for name in values:
        with pytest.raises(TypeError):
            type(view)(**{key: value for key, value in values.items() if key != name})


@EVERY
def test_views_hold_integers_texts_and_truths_only(view):
    # 小数を渡さない（描く側で、丸めない）。
    def flat(value):
        return [inner for item in value for inner in flat(item)] if type(value) is tuple else [value]

    kinds = {type(value) for value in flat(dataclasses.astuple(view))}
    assert kinds <= {int, str, bool} | ({type(None)} if type(view) is ReplayView else set())  # HUDを出さないリプレイは、hud が None


@pytest.mark.parametrize("kind, change", [
    (TitleView, {"cursor": 0}), (TitleView, {"cursor": None}), (TitleView, {"notice": None}), (TitleView, {"notice": b"SAVE"}),
    (SelectView, {"cursor": 1}), (SelectView, {"car_name": None}), (SelectView, {"car_number": 1.0}), (SelectView, {"car_number": True}), (SelectView, {"car_count": "4"}),
    (SelectView, {"transmission": None}), (SelectView, {"assist": 1}), (SelectView, {"assist": "ON"}), (SelectView, {"notice": None}),
    (OptionsView, {"cursor": 1}), (OptionsView, {"digital": 1}), (OptionsView, {"digital": "DIGITAL"}), (OptionsView, {"levels": list(LEVELS)}), (OptionsView, {"levels": (4, 3, 4, 3, 3)}),
    (OptionsView, {"levels": None}), (OptionsView, {"pedals": None}), (OptionsView, {"sfx_volume": 8.0}), (OptionsView, {"bgm_volume": True}), (OptionsView, {"notice": None}),
    (OptionsView, {"drift_camera": 1}), (OptionsView, {"drift_camera": "ON"}), (OptionsView, {"drift_camera": None}),
    (LevelRow, {"name": 0}), (LevelRow, {"label": None}), (LevelRow, {"low": 1}), (LevelRow, {"high": b"FAST"}), (LevelRow, {"level": 3.0}), (LevelRow, {"level": True}),
    (RaceView, {"lap": 2.0}), (RaceView, {"lap": None}), (RaceView, {"time_ms": 34_567.0}), (RaceView, {"time_ms": "0:34.567"}), (RaceView, {"best_ms": False}),
    (RaceView, {"time_state": None}), (RaceView, {"diff_ms": 0.5}), (RaceView, {"diff_ms": "-"}), (RaceView, {"speed_kmh": 148.2}), (RaceView, {"gear": None}), (RaceView, {"gear": "R"}),
    (RaceView, {"rev": 0.8}), (RaceView, {"rev_cue": None}), (RaceView, {"shift_cue": 1}), (RaceView, {"abs_active": 0}), (RaceView, {"tcs_active": None}), (RaceView, {"counter": 1}),
    (RaceView, {"wrong_way": 60}), (RaceView, {"course": None}), (RaceView, {"course": SQUARE.points}), (RaceView, {"car_at": [5, 0]}), (RaceView, {"car_at": (5.0, 0)}),
    (RaceView, {"car_at": (5, 0, 0)}),
    (MapView, {"points": []}), (MapView, {"points": ()}), (MapView, {"points": ((0.5, 0),)}), (MapView, {"points": (0, 0)}), (MapView, {"line": (0, 0, 0)}), (MapView, {"line": (0.0, 0, 0, 2)}),
    (MapView, {"height": 11.0}),
    (PauseView, {"cursor": None}),
    (ResultView, {"best_ms": 1.5}), (ResultView, {"laps": [ROW]}), (ResultView, {"laps": None}), (ResultView, {"laps": ((3, 75_234, True),)}), (ResultView, {"laps": (ROW, None)}),
    (ResultView, {"recoveries": 1.0}), (ResultView, {"recoveries": None}), (ResultView, {"notice": 0}), (ResultView, {"replay": 1}), (ResultView, {"replay": None}),
    (ReplayView, {"camera": 0}), (ReplayView, {"camera": None}), (ReplayView, {"speed": 4.0}), (ReplayView, {"speed": True}), (ReplayView, {"speed": "1X"}),
    (ReplayView, {"paused": 0}), (ReplayView, {"pos_ms": 12.5}), (ReplayView, {"pos_ms": None}), (ReplayView, {"length_ms": 1e5}), (ReplayView, {"lap": None}),
    (ReplayView, {"hud": False}), (ReplayView, {"hud": SQUARE}), (ReplayMenuView, {"cursor": 0}),
    (LapRow, {"number": "3"}), (LapRow, {"time_ms": None}), (LapRow, {"time_ms": 75.2}), (LapRow, {"valid": 0}),
])
def test_views_reject_values_of_another_type(kind, change):
    with pytest.raises(TypeError):
        dataclasses.replace(SAMPLES[kind], **change)


@pytest.mark.parametrize("kind, change", [
    (TitleView, {"cursor": "single_race"}), (TitleView, {"cursor": ""}),
    (OptionsView, {"cursor": "resume"}), (OptionsView, {"cursor": "throttle_curve"}), (OptionsView, {"digital": False}),  # 見せている扱いに、無い行と、合わない項目の並び
    (OptionsView, {"levels": LEVELS[:-1]}), (OptionsView, {"levels": LEVELS[::-1]}), (OptionsView, {"levels": ()}), (OptionsView, {"pedals": "R-STICK"}),
    (OptionsView, {"sfx_volume": 11}), (OptionsView, {"sfx_volume": -1}), (OptionsView, {"bgm_volume": 11}), (OptionsView, {"bgm_volume": -1}),
    (LevelRow, {"name": ""}), (LevelRow, {"label": ""}), (LevelRow, {"low": ""}), (LevelRow, {"high": ""}), (LevelRow, {"level": 0}), (LevelRow, {"level": 6}),
    (SelectView, {"cursor": "time_attack"}), (SelectView, {"car_name": ""}), (SelectView, {"car_number": 0}), (SelectView, {"car_number": 5}), (SelectView, {"car_count": 0}),
    (SelectView, {"transmission": "mt"}),
    (RaceView, {"lap": 0}), (RaceView, {"time_ms": -1}), (RaceView, {"best_ms": -1}),
    (RaceView, {"time_state": "stop"}), (RaceView, {"time_state": "wait"}), (RaceView, {"time_ms": None}),  # 時刻が無いのは、ライン待ちのときだけ
    (RaceView, {"speed_kmh": -1}), (RaceView, {"gear": 0}), (RaceView, {"rev": -1}), (RaceView, {"rev_cue": -1}), (RaceView, {"car_at": (-1, 0)}),
    (MapView, {"points": ((0, -1),)}), (MapView, {"height": 0}),
    (PauseView, {"cursor": "again"}), (ResultView, {"cursor": "resume"}), (ResultView, {"best_ms": -1}), (ResultView, {"recoveries": -1}),
    (ResultView, {"cursor": "replay", "replay": False}),  # 観返せない走りでは、REPLAY の行が無い
    (ReplayView, {"camera": "tv"}), (ReplayView, {"speed": 0}), (ReplayView, {"speed": 3}), (ReplayView, {"pos_ms": -1}), (ReplayView, {"length_ms": -1}),
    (ReplayView, {"pos_ms": 83_457}), (ReplayView, {"lap": 0}), (ReplayMenuView, {"cursor": "again"}), (ReplayMenuView, {"cursor": ""}),
    (LapRow, {"number": 0}), (LapRow, {"time_ms": -1}),
])
def test_views_reject_values_out_of_range(kind, change):
    with pytest.raises(ValueError):
        dataclasses.replace(SAMPLES[kind], **change)


def test_views_let_a_time_be_missing_and_do_not_raise_on_big_numbers():
    # まだ無い時刻は None。桁を超えた値では、例外にしない（ふつうの起動の、実描画の中で作る。頭打ちにするのは、世界から作る所）。
    empty = dataclasses.replace(SAMPLES[RaceView], time_state="wait", time_ms=None, best_ms=None, diff_ms=None)
    assert (empty.time_ms, empty.best_ms, empty.diff_ms) == (None, None, None) and dataclasses.replace(SAMPLES[ResultView], best_ms=None, laps=()).laps == ()
    big = dataclasses.replace(SAMPLES[RaceView], lap=10 ** 9, time_ms=10 ** 12, diff_ms=-10 ** 9, speed_kmh=10 ** 6, rev=10 ** 6, car_at=(10 ** 4, 10 ** 4))
    assert big.lap == 10 ** 9


def test_views_replay_view_takes_every_speed_and_every_place_up_to_the_end():
    sample = SAMPLES[ReplayView]
    assert [dataclasses.replace(sample, speed=speed).speed for speed in SPEEDS] == [-8, 1, 2, 4, 8, 16]
    for pos_ms, length_ms in ((0, 83_456), (83_456, 83_456), (0, 0), (10 ** 12, 10 ** 12)):  # 上限では、例外にしない
        assert dataclasses.replace(sample, pos_ms=pos_ms, length_ms=length_ms).pos_ms == pos_ms
    assert dataclasses.replace(sample, hud=SAMPLES[RaceView]).hud is SAMPLES[RaceView]


def test_views_item_lists_start_with_the_item_that_leads_to_the_race():
    assert views.TITLE_ITEMS == ("time_attack", "options") and views.SELECT_ROWS == ("car", "transmission", "assist")
    assert views.PAUSE_ITEMS == ("resume", "return_to_track", "restart", "options", "finish", "title")
    # リザルトの REPLAY は、AGAIN の次。観返せない走りでは、並ばない。始めの項目は、どちらでも AGAIN。
    assert result_items(True) == ("again", "replay", "title") and result_items(False) == ("again", "title")
    assert views.REPLAY_MENU_ITEMS == ("resume", "exit")  # 走行へ向かう道ではないので、始めの項目は、続けて観る
    # 操作設定は、閉じる BACK から。調整項目は、見せている扱いで意味のあるものだけ。どちらでも、扱いの切り替えは2番目（切り替えても、カーソルが動かない）。
    assert option_rows(True) == ("back", "control", *(row.name for row in LEVELS), "pedals", "sfx_volume", "bgm_volume", "drift_camera", "preset")
    assert option_rows(False) == (
        "back", "control", "steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "dead_zone", "pedals", "sfx_volume", "bgm_volume",
        "drift_camera", "preset",
    )


# --- 世界から作る ---
def history_of(sim, rows) -> None:
    """世界の周回判定に、終えた周（ミリ秒, 有効か）を順に入れる（1周ぶん、走らせずに、形だけを見る）。"""
    laps = sim.laps
    for time_ms, valid in rows:
        laps.laps += 1
        laps.history = (*laps.history, (time_ms, valid))[-race.HISTORY_MAX:]
        if valid:
            laps.last_ms, laps.best_ms = time_ms, time_ms if laps.best_ms is None else min(time_ms, laps.best_ms)


@functools.cache
def course_map(track_id: str) -> CourseMap:
    return CourseMap(course_of(track_id))


def course_of(track_id: str):
    return build_track(input_reference.load_data().entry("tracks", track_id))


def race_view(sim, finished: FinishedLap | None = None, wrong_way: bool = False) -> RaceView:
    """世界の、走行の値。略図は、世界のコースのもの。終えた周と、逆向きは、省けば、無い（どちらも、画面の状態が持つ。tests/test_flow.py）。"""
    return views.race_view(sim, course_map(sim.track_id), finished, wrong_way)


def test_views_race_view_waits_for_the_line_and_then_counts_from_it():
    sim, script = scripted.world_of(scripted.DRIVE), scripted.script_of(scripted.DRIVE)[1]
    view = race_view(sim)
    assert (view.lap, view.time_state, view.time_ms, view.best_ms, view.diff_ms) == (1, "wait", None, None, None)  # ライン待ち
    before = sim.summary()
    race_view(sim)
    assert sim.summary() == before  # 世界は、書き換えない
    started, times = None, []
    for tick in range(400):
        sim.step(script.frame_at(tick))
        started = started or next((event.time_s for event in sim.lap_events if event.kind == race.EVENT_START), None)
        view = race_view(sim)
        assert (view.time_ms is None) is (started is None) and view.time_state == ("wait" if started is None else "run")
        if started is not None:
            times.append(view.time_ms)
            assert abs(view.time_ms - 1000.0 * (sim.tick / TICK_HZ - started)) <= 0.5
    assert 0 <= times[0] <= 17 and all(16 <= later - earlier <= 17 for earlier, later in zip(times, times[1:])) and len(times) > 200


@functools.cache
def one_lap():
    """1周の筋書きの、周を終えたtickの、直前と直後の値と、世界。"""
    sim, script = scripted.world_of(scripted.LAP), scripted.script_of(scripted.LAP)[1]
    for tick in range(scripted.LAP.ticks):
        before = race_view(sim)
        sim.step(script.frame_at(tick))
        if sim.laps.laps:
            return before, race_view(sim), sim
    raise AssertionError("no lap")


def test_views_race_view_goes_on_to_the_next_lap_and_shows_the_best():
    before, after, sim = one_lap()
    assert (before.lap, before.best_ms, after.lap, after.best_ms) == (1, None, 2, sim.laps.best_ms)
    # 周を終えた時刻は、直前のtickの時間の、1 tick以内の先。次の周は、そこから計り直す。
    assert 0 <= sim.laps.last_ms - before.time_ms <= 17 and 0 <= after.time_ms <= 17


def test_views_race_view_shows_a_voided_lap_until_the_next_line():
    sim = input_reference.make_sim()
    x, z, heading = sim.track.pose_at(sim.track.line_s + 5.0)
    sim.place_car(x, z, heading, 20.0)
    sim.step(NEUTRAL)
    assert race_view(sim).time_state == "run" and race_view(sim).time_ms is not None  # ラインを越えて、周が始まった
    sim.return_to_center()
    assert race_view(sim).time_state == "void" and race_view(sim).time_ms is not None  # 時間は、進み続ける


@pytest.mark.parametrize("valid, state", [(True, "done"), (False, "void")])
def test_views_race_view_shows_the_finished_lap_up_to_the_tick_179_after_it(valid, state):
    # 終えたtickを T として、T〜T+179 が、終えた周のラップ。T+180 から、いまの周。いまの周が無効でも、ライン待ちでも、同じ決まり。
    sim = input_reference.make_sim()
    sim.laps.lap_start, sim.laps.laps, finished = 9.99, 1, FinishedLap(600, 75_234, valid)
    for after, want in ((0, (state, 75_234)), (179, (state, 75_234)), (180, ("run", round((780 / 60 - 9.99) * 1000)))):
        sim.tick = finished.tick + after
        assert (race_view(sim, finished).time_state, race_view(sim, finished).time_ms) == want and race_view(sim, finished).lap == 2, after
    assert views.DONE_TICKS == 180 and views.TIME_STATES == ("wait", "run", "void", "done")
    sim.laps.lap_valid = False
    assert race_view(sim, finished).time_state == "void"
    sim.tick -= 1
    assert race_view(sim, finished).time_state == state  # 終えた周が有効なら、いまの周が無効でも、終えた周の色


@pytest.mark.parametrize("rows, diff", [
    ([], None), ([(80_000, True)], None), ([(80_000, False), (79_000, False)], None), ([(80_000, False), (79_000, True)], None),  # 有効な周が、2つ無い
    ([(80_000, True), (79_688, True)], -312), ([(80_000, True), (81_204, True)], 1204), ([(80_000, True), (80_000, True)], 0),
    ([(80_000, True), (70_000, False), (79_500, True)], -500),  # 無効の周をはさむ：その前の、有効な周と比べる
    ([(80_000, True), (79_500, True), (60_000, False)], -500),  # 直近が無効の周：前の差のまま
    ([(1_000, True), (300_000, True)], 99_999), ([(300_000, True), (1_000, True)], -99_999),  # 頭打ち
    ([(90_000, True)] + [(80_000, False)] * 5, None),  # 有効な周が、直近の5周より前にしか無い
])
def test_views_race_view_shows_the_difference_between_the_last_two_valid_laps(rows, diff):
    # 直近の有効な周 − その前の有効な周。負は、速くなった。
    sim = input_reference.make_sim()
    history_of(sim, rows)
    assert race_view(sim).diff_ms == diff


def test_views_race_view_and_result_view_stop_at_the_widest_values():
    # 頭打ち：時刻は 99:59.999、前周との差は ±99.999、周の数と戻した回数と速度は3桁、回転数は、上限に対する千分率の 0〜1000。
    sim = input_reference.make_sim()
    sim.laps.laps, sim.laps.lap_start, sim.laps.best_ms, sim.tick, sim.recoveries = 5000, 0.0, 10 ** 8, 60 * 60 * 100, 1234
    sim.laps.history = ((10 ** 8, True), (5, False))
    view = race_view(sim)
    assert (view.lap, view.time_state, view.time_ms, view.best_ms) == (999, "run", 5_999_999, 5_999_999)
    assert race_view(sim, FinishedLap(sim.tick, 10 ** 8, True)).time_ms == 5_999_999  # 終えた周のラップも
    sim.car.speed, sim.car.rpm = 1000.0, 1.5 * sim.spec.redline_rpm
    assert (race_view(sim).speed_kmh, race_view(sim).rev) == (999, 1000) == (views.KMH_MAX, views.REV_FULL)
    sim.car.rpm = -1.0
    assert race_view(sim).rev == 0
    result = result_view(sim, "", False)
    assert (result.best_ms, result.recoveries) == (5_999_999, 999)
    assert [(row.number, row.time_ms, row.valid) for row in result.laps] == [(999, 5_999_999, True), (999, 5, False)]
    assert (views.TIME_MAX_MS, views.COUNT_MAX) == ((99 * 60 + 59) * 1000 + 999, 999)
    sim.tick = 60 * 60 * 100 - 1  # 99:59.983
    assert race_view(sim).time_ms == 5_999_983


# --- 車の値（速度、ギア、タコメーター、作動の印） ---
CARS = ("kazane", "tsubame", "shirogane", "arashi")


@pytest.mark.parametrize("car_id", CARS)
def test_views_race_view_measures_the_revs_against_the_limit_of_each_car(car_id):
    # タコメーターの右端は、車ごとの、回転数の上限。上げ時の印は、ATが上げる回転数の0.93倍。
    sim = input_reference.make_sim(start=input_reference.tool_start(car_id))
    redline = {"kazane": 7200.0, "tsubame": 8200.0, "shirogane": 7200.0, "arashi": 7200.0}[car_id]
    shift_up = {"kazane": 7000.0, "tsubame": 8000.0, "shirogane": 6900.0, "arashi": 6900.0}[car_id]
    assert sim.spec.redline_rpm == redline
    for rpm in (850.0, 3600.0, 6000.0, redline):
        sim.car.rpm = rpm
        assert race_view(sim).rev == round(1000.0 * rpm / redline)
    assert race_view(sim).rev == 1000 and race_view(sim).rev_cue == round(1000.0 * 0.93 * shift_up / redline)
    assert 880 < race_view(sim).rev_cue < 910  # 右端の、少し手前


@pytest.mark.parametrize("transmission", ["AT", "MT"])
def test_views_race_view_gives_the_shift_cue_only_in_a_gear_that_can_go_up(transmission):
    sim = input_reference.make_sim(start=input_reference.tool_start(transmission=transmission))
    cue = 0.93 * 7000.0
    assert sim.spec.n_gears == 5
    for gear, able in ((1, True), (2, True), (4, True), (5, False), (REVERSE, False)):  # いちばん上のギアと、後退では、上げられない
        sim.car.gear = gear
        for rpm, over in ((cue - 50.0, False), (cue + 50.0, True), (7200.0, True)):
            sim.car.rpm = rpm
            view = race_view(sim)
            assert view.shift_cue is (able and over) and view.gear == gear, (gear, rpm)


def test_views_race_view_carries_the_speed_and_the_marks_of_the_last_command():
    sim = input_reference.make_sim()
    x, z, heading = sim.track.pose_at(50.0)
    sim.place_car(x, z, heading, 41.0)
    assert race_view(sim).speed_kmh == round(41.0 * 3.6) == 148
    sim.place_car(x, z, heading, -5.0)
    assert race_view(sim).speed_kmh == 18  # 後ろへ動いていても、0以上
    for name in ("abs_active", "tcs_active", "counter"):
        sim.command = sim.command._replace(**{other: other == name for other in ("abs_active", "tcs_active", "counter")})
        view = race_view(sim)
        assert [other for other in ("abs_active", "tcs_active", "counter") if getattr(view, other)] == [name]
    assert race_view(sim).wrong_way is False and race_view(sim, wrong_way=True).wrong_way is True


# --- コース略図 ---
BOTH_COURSES = pytest.mark.parametrize("track_id", ["akane_short", "test_loop"])


def even_points(track_id: str) -> list:
    """略図の、間引く前の48点（1周を等しく割った、中心線の点）を、ここで計算し直したもの。縮尺は、表の点の全部が 66×42 に収まる、縦横同じ倍率。
    横が余れば左右の真ん中、上端はコースの +z の端。"""
    course = course_of(track_id)
    xs, zs = zip(*(course.sample(index)[:2] for index in range(course.n)))
    scale = min(65.0 / (max(xs) - min(xs)), 41.0 / (max(zs) - min(zs)))
    margin = 0.5 * (65.0 - scale * (max(xs) - min(xs)))
    places = [course.pose_at(course.line_s + k / 48.0 * course.length) for k in range(48)]
    return [(round(margin + scale * (x - min(xs))), round(scale * (max(zs) - z))) for x, z, _ in places]


def line_at(points: list, share: float) -> tuple:
    """略図の線の上の、頭の点から1周の share（0〜1）だけ進んだ所。points は、コースに沿って等しい間隔に並ぶ点。"""
    place = share % 1.0 * len(points)
    index = int(place)
    (x1, y1), (x2, y2) = points[index], points[(index + 1) % len(points)]
    return x1 + (place - index) * (x2 - x1), y1 + (place - index) * (y2 - y1)


@pytest.mark.parametrize("track_id, clockwise", [("akane_short", True), ("test_loop", False)])
def test_views_course_map_turns_the_same_way_as_the_course(track_id, clockwise):
    # +z を上に描く。裏返し忘れると、鏡写しの図になる（右回りのコースが、左回りに見える）。画面の y は下が正なので、右回りの輪は、面積の符号が正。
    points = course_map(track_id).view.points
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, (*points[1:], points[0])))
    assert (course_of(track_id).turning < 0.0) is clockwise  # 右へ曲がり続けるコースは、向きが減っていく
    assert area * (1 if clockwise else -1) > 500
    # 左右も、裏返っていない：スタートラインでは、どちらのコースも +x（向き0）へ進む。
    assert points[1][0] > points[0][0] and points[1][1] == points[0][1]


@pytest.mark.parametrize("track_id, count", [("akane_short", 32), ("test_loop", 19)])
def test_views_course_map_drops_only_the_points_in_the_middle_of_a_straight(track_id, count):
    # 描く線の数を減らすために、前後の点を結ぶ線の上に、ちょうどある点だけを外す。残った点は、48点の一部で、順もそのまま。外した点も、線の上にある。
    points, even = course_map(track_id).view.points, even_points(track_id)
    assert points[0] == even[0] and len(points) == count < 48 == len(even)
    places = [even.index(point) for point in points]
    assert places == sorted(places) and len(set(places)) == count
    for start, end in zip(places, (*places[1:], 48)):
        (x1, y1), (x2, y2) = even[start], even[end % 48]
        for x, y in even[start + 1:end]:
            assert (x - x1) * (y2 - y1) == (y - y1) * (x2 - x1) and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)
    # 折り返す所（同じ線の上を戻る、ヘアピンの先）は、残す。続けて同じ画素の点は、1つにする。
    assert views._corners([(0, 0), (4, 0), (8, 0), (4, 0), (4, 0), (4, 6)]) == ((0, 0), (8, 0), (4, 0), (4, 6))


@BOTH_COURSES
def test_views_course_map_fits_in_the_figure_with_one_scale(track_id):
    made, course = course_map(track_id), course_of(track_id)
    assert (views.MAP_POINTS, views.MAP_W, views.MAP_H) == (48, 66, 42)
    # 抑える前の値で見る：表の点（約2 mごと）の、どれも、図の内。
    drawn = [made._pixels(*course.sample(index)[:2]) for index in range(course.n)]
    xs, ys = zip(*drawn)
    assert min(xs) >= 0 and max(xs) <= 65 and min(ys) == 0 and max(ys) == made.view.height - 1 <= 41
    assert (min(xs), max(xs)) == (0, 65) or made.view.height == 42  # どちらかの向きは、いっぱい
    # 縦横は、同じ倍率：平面での長さの比と、図での比が、同じ。
    table = [course.sample(index)[:2] for index in range(course.n)]
    wide, tall = (max(values) - min(values) for values in zip(*table))
    assert (max(ys) - min(ys)) / (max(xs) - min(xs)) == pytest.approx(tall / wide, abs=0.02)


@BOTH_COURSES
def test_views_course_map_puts_the_car_on_the_line_all_the_way_round(track_id):
    # 中心線の上の車（4分の1周ごとと、その間）の、自車の点の真ん中が、同じ所の線から2画素以内。自車の点だけ、上下か左右が逆でも、ここで落ちる。
    made, course = course_map(track_id), course_of(track_id)
    for k in range(16):
        x, z, _ = course.pose_at(course.line_s + k / 16.0 * course.length)
        line_x, line_y = line_at(even_points(track_id), k / 16.0)  # 線は、これと同じ（下の、間引きのテスト）
        x, y = made.car_at(x, z)
        assert type(x) is int and type(y) is int and math.hypot(x - line_x, y - line_y) <= 2.0, k


@BOTH_COURSES
def test_views_course_map_marks_the_start_line_across_the_course(track_id):
    made, course = course_map(track_id), course_of(track_id)
    x1, y1, x2, y2 = made.view.line
    x, z, heading = course.pose_at(course.line_s)
    assert made.view.points[0] == made.car_at(x, z) == ((x1 + x2) // 2, (y1 + y2) // 2)  # 印の真ん中は、ラインの所の、線の上
    along = (math.cos(heading), -math.sin(heading))  # 画面での、コースの向き
    assert abs(along[0] * (x2 - x1) + along[1] * (y2 - y1)) < 0.5 and math.hypot(x2 - x1, y2 - y1) == pytest.approx(4.0, abs=0.5)  # コースと直角


def test_views_course_map_keeps_the_car_inside_the_figure():
    # コースの外の、壁ぎわを走っても、囲みからはみ出さない（図のまわりの余白は3画素、点は3×3）。
    made = course_map("akane_short")
    for x, z in ((-10_000.0, 0.0), (10_000.0, 0.0), (0.0, 10_000.0), (0.0, -10_000.0)):
        column, row = made.car_at(x, z)
        assert 0 <= column <= 65 and 0 <= row <= made.view.height - 1
    assert made.car_at(10_000.0, -10_000.0) == (65, made.view.height - 1) and made.car_at(-10_000.0, 10_000.0) == (0, 0)


def test_views_result_view_without_a_lap_has_no_rows_and_no_best():
    sim = input_reference.make_sim()
    for replay in (True, False):  # その走りが録れたかは、受け取った真偽のまま
        assert result_view(sim, NOTICES[1], replay) == ResultView(cursor="again", replay=replay, best_ms=None, laps=(), recoveries=0, notice=NOTICES[1])


def test_views_result_view_numbers_the_last_five_laps_and_marks_the_void_ones():
    sim = input_reference.make_sim()
    history_of(sim, [(80_000, True), (70_000, False)])
    sim.recoveries = 2
    result = result_view(sim, "", False)
    assert result.laps == (LapRow(number=1, time_ms=80_000, valid=True), LapRow(number=2, time_ms=70_000, valid=False))
    assert result.best_ms == 80_000 and result.recoveries == 2  # 無効の周は、速くても、ベストにならない
    history_of(sim, [(79_000 + index, True) for index in range(5)])
    result = result_view(sim, "", False)
    # 5周より多ければ、直近の5周。番号は、終えた順の番号のまま。ベストは、消えた周も含めた、いちばん速いもの。
    assert [(row.number, row.time_ms) for row in result.laps] == [(3 + index, 79_000 + index) for index in range(5)] and len(result.laps) == race.HISTORY_MAX
    only_void = input_reference.make_sim()
    history_of(only_void, [(70_000, False)])
    result = result_view(only_void, "", False)
    assert result.best_ms is None and len(result.laps) == 1  # 1周は終えているので、NO LAP ではない
