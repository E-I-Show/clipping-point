"""画面ごとの、表示用の値（cp_core.views）のテスト。型と範囲の検査、世界から値を作る所（周とタイム、リザルト）。Pyxelは使わない。

画面の移り変わりと、どの画面がどの値を持つかは tests/test_flow.py。
"""
import dataclasses
import functools

import pytest

import input_reference
import scripted
from cp_core import race, views
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import NEUTRAL
from cp_core.storage import NOTICES
from cp_core.views import LapRow, PauseView, RaceView, ResultView, SelectView, TitleView, race_view, result_view

ROW = LapRow(number=3, time_ms=75_234, valid=True)
SAMPLES = {  # 型ごとの、正しい値
    TitleView: TitleView(cursor="time_attack", notice=""),
    SelectView: SelectView(cursor="car", car_name="KAZANE", car_number=1, car_count=4, transmission="AT", assist=True, notice=NOTICES[0]),
    RaceView: RaceView(lap=2, time_ms=34_567, best_ms=75_234, lap_valid=True),
    PauseView: PauseView(cursor="resume"),
    ResultView: ResultView(cursor="again", best_ms=75_234, laps=(ROW,), recoveries=1, notice=""),
    LapRow: ROW,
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

    assert {type(value) for value in flat(dataclasses.astuple(view))} <= {int, str, bool}


@pytest.mark.parametrize("kind, change", [
    (TitleView, {"cursor": 0}), (TitleView, {"cursor": None}), (TitleView, {"notice": None}), (TitleView, {"notice": b"SAVE"}),
    (SelectView, {"cursor": 1}), (SelectView, {"car_name": None}), (SelectView, {"car_number": 1.0}), (SelectView, {"car_number": True}), (SelectView, {"car_count": "4"}),
    (SelectView, {"transmission": None}), (SelectView, {"assist": 1}), (SelectView, {"assist": "ON"}), (SelectView, {"notice": None}),
    (RaceView, {"lap": 2.0}), (RaceView, {"lap": None}), (RaceView, {"time_ms": 34_567.0}), (RaceView, {"time_ms": "0:34.567"}), (RaceView, {"best_ms": False}),
    (RaceView, {"lap_valid": 1}), (RaceView, {"lap_valid": None}),
    (PauseView, {"cursor": None}),
    (ResultView, {"best_ms": 1.5}), (ResultView, {"laps": [ROW]}), (ResultView, {"laps": None}), (ResultView, {"laps": ((3, 75_234, True),)}), (ResultView, {"laps": (ROW, None)}),
    (ResultView, {"recoveries": 1.0}), (ResultView, {"recoveries": None}), (ResultView, {"notice": 0}),
    (LapRow, {"number": "3"}), (LapRow, {"time_ms": None}), (LapRow, {"time_ms": 75.2}), (LapRow, {"valid": 0}),
])
def test_views_reject_values_of_another_type(kind, change):
    with pytest.raises(TypeError):
        dataclasses.replace(SAMPLES[kind], **change)


@pytest.mark.parametrize("kind, change", [
    (TitleView, {"cursor": "single_race"}), (TitleView, {"cursor": ""}),
    (SelectView, {"cursor": "time_attack"}), (SelectView, {"car_name": ""}), (SelectView, {"car_number": 0}), (SelectView, {"car_number": 5}), (SelectView, {"car_count": 0}),
    (SelectView, {"transmission": "mt"}),
    (RaceView, {"lap": 0}), (RaceView, {"time_ms": -1}), (RaceView, {"best_ms": -1}),
    (PauseView, {"cursor": "again"}), (ResultView, {"cursor": "resume"}), (ResultView, {"best_ms": -1}), (ResultView, {"recoveries": -1}),
    (LapRow, {"number": 0}), (LapRow, {"time_ms": -1}),
])
def test_views_reject_values_out_of_range(kind, change):
    with pytest.raises(ValueError):
        dataclasses.replace(SAMPLES[kind], **change)


def test_views_let_a_time_be_missing_and_do_not_raise_on_big_numbers():
    # まだ無い時刻は None。桁を超えた値では、例外にしない（ふつうの起動の、実描画の中で作る。頭打ちにするのは、世界から作る所）。
    assert dataclasses.replace(SAMPLES[RaceView], time_ms=None, best_ms=None).time_ms is None and dataclasses.replace(SAMPLES[ResultView], best_ms=None, laps=()).laps == ()
    assert dataclasses.replace(SAMPLES[RaceView], lap=10 ** 9, time_ms=10 ** 12).lap == 10 ** 9


def test_views_item_lists_start_with_the_item_that_leads_to_the_race():
    assert views.TITLE_ITEMS == ("time_attack",) and views.SELECT_ROWS == ("car", "transmission", "assist")
    assert views.PAUSE_ITEMS == ("resume", "return_to_track", "restart", "finish", "title") and views.RESULT_ITEMS == ("again", "title")


# --- 世界から作る ---
def history_of(sim, rows) -> None:
    """世界の周回判定に、終えた周（ミリ秒, 有効か）を順に入れる（1周ぶん、走らせずに、形だけを見る）。"""
    laps = sim.laps
    for time_ms, valid in rows:
        laps.laps += 1
        laps.history = (*laps.history, (time_ms, valid))[-race.HISTORY_MAX:]
        if valid:
            laps.last_ms, laps.best_ms = time_ms, time_ms if laps.best_ms is None else min(time_ms, laps.best_ms)


def test_views_race_view_waits_for_the_line_and_then_counts_from_it():
    sim, script = scripted.world_of(scripted.DRIVE), scripted.script_of(scripted.DRIVE)[1]
    assert race_view(sim) == RaceView(lap=1, time_ms=None, best_ms=None, lap_valid=True)  # ライン待ち
    before = sim.summary()
    race_view(sim)
    assert sim.summary() == before  # 世界は、書き換えない
    started, times = None, []
    for tick in range(400):
        sim.step(script.frame_at(tick))
        started = started or next((event.time_s for event in sim.lap_events if event.kind == race.EVENT_START), None)
        view = race_view(sim)
        assert (view.time_ms is None) is (started is None)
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
    assert race_view(sim).lap_valid is True and race_view(sim).time_ms is not None  # ラインを越えて、周が始まった
    sim.return_to_center()
    assert race_view(sim).lap_valid is False and race_view(sim).time_ms is not None  # 時間は、進み続ける


def test_views_race_view_and_result_view_stop_at_the_widest_values():
    # 頭打ち：時刻は 99:59.999、周の数と戻した回数は3桁。
    sim = input_reference.make_sim()
    sim.laps.laps, sim.laps.lap_start, sim.laps.best_ms, sim.tick, sim.recoveries = 5000, 0.0, 10 ** 8, 60 * 60 * 100, 1234
    sim.laps.history = ((10 ** 8, True), (5, False))
    assert race_view(sim) == RaceView(lap=999, time_ms=5_999_999, best_ms=5_999_999, lap_valid=True)
    result = result_view(sim, "")
    assert (result.best_ms, result.recoveries) == (5_999_999, 999)
    assert [(row.number, row.time_ms, row.valid) for row in result.laps] == [(999, 5_999_999, True), (999, 5, False)]
    assert (views.TIME_MAX_MS, views.COUNT_MAX) == ((99 * 60 + 59) * 1000 + 999, 999)
    sim.tick = 60 * 60 * 100 - 1  # 99:59.983
    assert race_view(sim).time_ms == 5_999_983


def test_views_result_view_without_a_lap_has_no_rows_and_no_best():
    sim = input_reference.make_sim()
    assert result_view(sim, NOTICES[1]) == ResultView(cursor="again", best_ms=None, laps=(), recoveries=0, notice=NOTICES[1])


def test_views_result_view_numbers_the_last_five_laps_and_marks_the_void_ones():
    sim = input_reference.make_sim()
    history_of(sim, [(80_000, True), (70_000, False)])
    sim.recoveries = 2
    result = result_view(sim, "")
    assert result.laps == (LapRow(number=1, time_ms=80_000, valid=True), LapRow(number=2, time_ms=70_000, valid=False))
    assert result.best_ms == 80_000 and result.recoveries == 2  # 無効の周は、速くても、ベストにならない
    history_of(sim, [(79_000 + index, True) for index in range(5)])
    result = result_view(sim, "")
    # 5周より多ければ、直近の5周。番号は、終えた順の番号のまま。ベストは、消えた周も含めた、いちばん速いもの。
    assert [(row.number, row.time_ms) for row in result.laps] == [(3 + index, 79_000 + index) for index in range(5)] and len(result.laps) == race.HISTORY_MAX
    only_void = input_reference.make_sim()
    history_of(only_void, [(70_000, False)])
    assert result_view(only_void, "").best_ms is None and len(result_view(only_void, "").laps) == 1  # 1周は終えているので、NO LAP ではない
