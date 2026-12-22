"""周回判定とラップ（cp_core.race）のテスト。pyxel は読み込まない。

コースに沿った距離の列を、LapCounter へ直に渡す（車も世界も要らない）。コースは、アカネ・ショート（ラインが、表の頭 s = 0 の上）と、
仮の周回路（ラインが s = 66 の所）の両方。世界への組み込みは tests/test_sim.py。
場面は、設計時の試作（spikes/track/verify_track.py）の6つと、試作で周回を数えなくなった2つ、ライン待ちの決まり、無効の周。
"""
import functools
import math

import pytest

from cp_app import data_files
from cp_core import race, track
from cp_core.race import LapCounter, LapEvent

COURSES = ("akane_short", "test_loop")
DT = 1.0 / 60.0


@functools.cache
def course(name: str) -> track.Track:
    return track.build_track(data_files.load({}, None).entry("tracks", name))


def gates_of(made: track.Track) -> list:
    """通過点の、ラインからの距離（m）。"""
    return [(place - made.line_s) % made.length for place in made.checkpoints]


class Driver:
    """ラインからの距離（進行距離。1周で折り返さない値）の列で、LapCounter を動かす。1 m ずつ進む、戻る、飛ぶ。"""

    def __init__(self, name: str, start: float) -> None:
        self.course = course(name)
        self.at = start  # いまの、進行距離（m）
        self.tick = 0
        self.events = []
        self.counter = LapCounter(self.course, self.course.line_s + start, 0)

    def step(self, place: float) -> tuple:
        """1 tickで、進行距離 place の所へ動かす。"""
        self.at, self.tick = place, self.tick + 1
        found = self.counter.update((self.course.line_s + place) % self.course.length, self.tick)
        self.events += found
        return found

    def drive(self, place: float, step_m: float = 1.0) -> "Driver":
        """place まで、step_m ずつ動かす（前へも、後ろへも）。"""
        count = math.ceil(abs(place - self.at) / step_m)
        start = self.at
        for index in range(1, count + 1):
            self.step(start + (place - start) * index / count)
        return self

    def kinds(self) -> list:
        return [event.kind for event in self.events]


LAP_KINDS = ["gate", "gate", "gate", "lap"]  # 1周ぶんの出来事（通過点は、どちらのコースも3つ）


@pytest.mark.parametrize("name", COURSES)
def test_race_counts_two_plain_laps_and_times_both(name):
    driver = Driver(name, -6.0)  # スタートの枠0（ラインの6 m手前）
    counter, length = driver.counter, driver.course.length
    assert (counter.progress, counter.laps, counter.gate, counter.lap_start, counter.lap_valid) == (pytest.approx(-6.0), 0, race.WAIT_LINE, None, True)
    assert (counter.last_ms, counter.best_ms, counter.history) == (None, None, ())
    driver.drive(1.0)  # 1 mずつ
    assert driver.kinds() == ["start"] and counter.gate == 1 and counter.lap_start is not None  # ラインを越えた所から、計る
    while driver.at < 2.0 * length + 5.0:
        driver.step(driver.at + 1.0)
    assert driver.kinds() == ["start", *LAP_KINDS, *LAP_KINDS] and counter.laps == 2 and counter.gate == 1
    assert [event.number for event in driver.events] == [0, 1, 2, 3, 1, 1, 2, 3, 2]  # 通過点の番号と、数えた周の番号
    assert counter.progress == pytest.approx(driver.at, abs=1e-6)
    # 毎tick 1 m なので、1周は、全長と同じ数のtick。止まった状態からの1周目も、ベストの対象。
    lap_ms = length / 60.0 * 1000.0
    assert len(counter.history) == 2 and all(valid is True and type(ms) is int and abs(ms - lap_ms) <= 1.0 for ms, valid in counter.history)
    assert counter.last_ms == counter.history[1][0] and counter.best_ms == min(ms for ms, _ in counter.history)
    # 出来事の時刻は、世界の始まりからの、越えた時刻。ラップの長さは、その差。
    crossings = [event.time_s for event in driver.events if event.kind in ("start", "lap")]
    assert [round((b - a) * 1000.0) for a, b in zip(crossings, crossings[1:])] == [ms for ms, _ in counter.history]


@pytest.mark.parametrize("name", COURSES)
def test_race_gate_number_goes_from_the_line_through_the_checkpoints_and_back(name):
    driver = Driver(name, -6.0)
    seen = {driver.counter.gate: driver.at}
    while driver.counter.laps == 0:
        driver.step(driver.at + 1.0)
        seen.setdefault(driver.counter.gate, driver.at)
    # ライン待ちが0、次が通過点1なら1、最後のラインを待つ間は、通過点の数＋1。
    assert list(seen) == [0, 1, 2, 3, 4]
    passed = [0.0, *gates_of(driver.course)]
    assert all(place <= seen[gate + 1] < place + 1.0 + 1e-6 for gate, place in enumerate(passed))
    assert driver.counter.gate == 1  # 1周を終えたら、次の周の、通過点1


# --- 越えた時刻の、tickの中の補間 ---
@pytest.mark.parametrize("name", COURSES)
def test_race_lap_times_are_interpolated_inside_the_tick(name):
    # 速さが揺れる走り（毎秒20〜40 m）。真の時刻は、式を二分法で解く。tickごとの速さは一定とみなすので、誤差は、ごくわずか。
    made = course(name)

    def place_at(t: float) -> float:
        return -6.0 + 30.0 * t - (10.0 / 0.7) * (math.cos(0.7 * t) - 1.0)

    def time_at(place: float) -> float:
        low, high = 0.0, 1000.0
        for _ in range(80):
            middle = 0.5 * (low + high)
            low, high = (middle, high) if place_at(middle) < place else (low, middle)
        return 0.5 * (low + high)

    driver = Driver(name, -6.0)
    while driver.counter.laps < 5:
        driver.step(place_at((driver.tick + 1) * DT))
    crossings = [event.time_s for event in driver.events if event.kind in ("start", "lap")]
    truth = [time_at(index * made.length) for index in range(6)]
    laps, true_laps = ([b - a for a, b in zip(times, times[1:])] for times in (crossings, truth))
    assert max(abs(a - b) for a, b in zip(laps, true_laps)) * 1000.0 <= 0.05  # ミリ秒へ丸める前。tick単位だと、最大16.7 ms
    assert [ms for ms, _ in driver.counter.history] == [round(lap * 1000.0) for lap in laps]
    gates = [event.time_s for event in driver.events if event.kind == "gate"]
    assert gates[:3] == pytest.approx([time_at(place) for place in gates_of(made)], abs=5e-5)


def test_race_two_gates_in_one_tick_both_count_in_order():
    # ラインの22 m後ろに通過点があるコース（いちばん狭い間隔は20 m）。1 tickに30 m動いて、ラインと通過点1を、一緒に越える。
    entry = data_files.load({}, None).entry("tracks", "test_loop")
    entry["checkpoints_s_m"] = [88.0, 400.0]
    made = track.Track(entry)
    counter = LapCounter(made, made.line_s - 5.0, 100)
    assert counter.update(made.line_s + 25.0, 101) == (
        LapEvent("start", 0, pytest.approx((100.0 + 5.0 / 30.0) / 60.0)), LapEvent("gate", 1, pytest.approx((100.0 + 27.0 / 30.0) / 60.0)),
    )
    assert counter.gate == 2 and counter.lap_start == pytest.approx((100.0 + 5.0 / 30.0) / 60.0)


# --- 試作の場面 ---
@pytest.mark.parametrize("name", COURSES)
def test_race_going_back_and_forth_over_the_line_starts_once_and_counts_nothing(name):
    driver = Driver(name, -10.0).drive(10.0).drive(-10.0).drive(10.0)
    assert driver.kinds() == ["start"] and driver.counter.laps == 0
    driver.drive(60.0).drive(-60.0).drive(60.0)  # 少し走ってから、近道で戻って「ゴール」しても、数えない
    assert driver.kinds() == ["start"] and driver.counter.laps == 0
    driver.drive(driver.course.length + 1.0)
    assert driver.kinds() == ["start", *LAP_KINDS]  # まっすぐ1周すれば、1周


@pytest.mark.parametrize("name", COURSES)
def test_race_a_whole_lap_the_wrong_way_round_counts_nothing(name):
    driver = Driver(name, 10.0)
    length = driver.course.length
    driver.drive(-length - 30.0)
    assert driver.counter.laps == 0 and driver.events == [] and driver.counter.progress == pytest.approx(-length - 30.0)


@pytest.mark.parametrize("name", COURSES)
def test_race_a_jump_back_waits_for_the_line_and_the_next_lap_counts(name):
    # 走り出した後に、300 m後ろへ置き直した。ラインを越えても、周は数えない（周が始まり直す）。試作は、ここまで。
    driver = Driver(name, -5.0).drive(25.0)
    assert driver.step(-275.0) == (LapEvent("resync", 0, driver.tick / 60.0),)
    assert (driver.counter.gate, driver.counter.laps, driver.counter.lap_start) == (race.WAIT_LINE, 0, None)
    driver.drive(5.0)
    assert driver.kinds() == ["start", "resync", "start"] and driver.counter.laps == 0
    driver.drive(driver.course.length + 5.0)
    assert driver.counter.laps == 1 and driver.kinds()[3:] == LAP_KINDS


@pytest.mark.parametrize("name", COURSES)
def test_race_a_jump_forward_over_a_checkpoint_voids_the_lap_but_never_stops_the_counting(name):
    # 前へ飛んで、通過点を越えた。試作は、門が後ろに残って、二度と周回を数えなかった（詰み）。ライン待ちに戻り、次のラインから、数え直す。
    driver = Driver(name, -5.0)
    first = gates_of(driver.course)[0]
    driver.drive(first - 40.0)
    assert [event.kind for event in driver.step(first + 60.0)] == ["resync"]
    length = driver.course.length
    driver.drive(length + 5.0)
    assert driver.counter.laps == 0 and driver.counter.history == () and driver.counter.gate == 1  # 飛んだ周は、数えない
    driver.drive(3.0 * length + 5.0)
    assert driver.counter.laps == 2 and [valid for _, valid in driver.counter.history] == [True, True]


@pytest.mark.parametrize("moved, jumps", [(39.9, False), (40.1, True), (-39.9, False), (-40.1, True)])
def test_race_a_jump_is_more_than_forty_metres_in_one_tick(moved, jumps):
    driver = Driver("akane_short", -5.0).drive(200.0)
    assert race.JUMP_M == 40.0
    driver.step(200.0 + moved)
    assert (driver.counter.gate == race.WAIT_LINE) is jumps and ("resync" in driver.kinds()) is jumps
    assert driver.counter.progress == pytest.approx(200.0 + moved)  # 進行距離は、どちらでも、動いた先


# --- 逆走 ---
@pytest.mark.parametrize("name", COURSES)
def test_race_backing_up_more_than_half_a_lap_waits_for_the_nearest_line(name):
    # 半周を超えて逆走した。試作は、余分に1周ぶん進むまで数えなかった。ライン待ちに戻り、向き直って、いちばん近いラインから数える。
    driver = Driver(name, -5.0)
    length = driver.course.length
    first = gates_of(driver.course)[0]
    driver.drive(first + 5.0)
    assert driver.counter.gate == 2
    driver.drive(first - 0.5 * length + 1.0)  # 最後に通った門（通過点1）から、半周の手前まで
    assert driver.counter.gate == 2 and "resync" not in driver.kinds()
    driver.drive(first - 0.5 * length - 1.5)
    assert driver.counter.gate == race.WAIT_LINE and driver.kinds()[-1] == "resync" and driver.counter.laps == 0
    driver.drive(-length - 20.0)  # そのまま、逆に走り続ける。出来事は、もう無い
    assert driver.kinds().count("resync") == 1
    driver.drive(-length + 5.0)  # 向き直って、いちばん近いライン（1周手前のライン）を越える
    assert driver.kinds()[-1] == "start"
    driver.drive(5.0)
    assert driver.counter.laps == 1 and driver.kinds()[-4:] == LAP_KINDS  # 余分に走らずに、1周で数える


@pytest.mark.parametrize("name", COURSES)
def test_race_a_lap_backwards_right_after_the_start_still_waits_for_the_nearest_line(name):
    # 発進の直後（ラインを越える前）に、1周ぶん逆走した。ライン待ちのままなので、戻りの判定はしない。次の門は、毎tick、決め直す。
    driver = Driver(name, -6.0)
    length = driver.course.length
    driver.drive(-length - 6.0)
    assert driver.counter.gate == race.WAIT_LINE and driver.events == []
    driver.drive(-length + 1.0)
    assert driver.kinds() == ["start"]
    driver.drive(1.0)
    assert driver.kinds() == ["start", *LAP_KINDS] and driver.counter.laps == 1


@pytest.mark.parametrize("name", COURSES)
def test_race_crossing_the_line_backwards_while_waiting_moves_the_waiting_line_back(name):
    # ラインの先に置かれて、ライン待ち。後ろへラインを越えて、向き直る。すぐ前のラインから、周が始まる（1周先のラインを待たない）。
    driver = Driver(name, 10.0)
    assert driver.counter.gate == race.WAIT_LINE
    driver.drive(-10.0)
    assert driver.events == []  # 後ろ向きに越えても、始まらない
    driver.drive(1.0)
    assert driver.kinds() == ["start"]
    # そのまま前へ走れば、1周先のラインを越えて、始まる（それまでは、数えない）。
    ahead = Driver(name, 10.0)
    ahead.drive(ahead.course.length + 1.0)
    assert ahead.kinds() == ["start"] and ahead.counter.laps == 0


def test_race_jumps_and_reverses_while_waiting_make_no_events():
    driver = Driver("test_loop", -6.0)
    for place in (-100.0, 200.0, -300.0, 30.0):  # ラインを飛び越えても、始まらない（置き直し）
        assert driver.step(place) == ()
    assert driver.counter.gate == race.WAIT_LINE and driver.counter.laps == 0
    driver.drive(-10.0).drive(1.0)
    assert driver.kinds() == ["start"]


# --- 1周の境目と、折り返し ---
def test_race_a_change_of_more_than_half_a_lap_is_read_the_short_way_round():
    made = course("test_loop")
    # 表の頭（s = 0）をまたぐ。ラインは s = 66 なので、進行距離は、そのまま続く。
    counter = LapCounter(made, made.length - 1.0, 0)
    assert counter.progress == pytest.approx(-67.0)
    assert counter.update(1.0, 1) == () and counter.progress == pytest.approx(-65.0)
    assert counter.update(made.length - 1.0, 2) == () and counter.progress == pytest.approx(-67.0)
    # 半周を超える変化は、近いほうへ折り返して読む。その値が40 mを超えれば、置き直し。
    counter.update(made.length - 1.0 - 0.6 * made.length, 3)
    assert counter.progress == pytest.approx(-67.0 + 0.4 * made.length)


def test_race_progress_starts_negative_behind_the_line_and_positive_after_it():
    made = course("akane_short")
    for s, want in ((made.length - 6.0, -6.0), (made.length - 41.0, -41.0), (0.0, 0.0), (6.0, 6.0), (0.5 * made.length - 1.0, 0.5 * made.length - 1.0), (0.5 * made.length + 1.0, 1.0 - 0.5 * made.length)):
        assert LapCounter(made, s).progress == pytest.approx(want, abs=1e-9), s


# --- 無効の周 ---
@pytest.mark.parametrize("name", COURSES)
def test_race_a_voided_lap_is_counted_without_a_time_and_the_next_one_is_valid(name):
    driver = Driver(name, -6.0)
    counter, length = driver.counter, driver.course.length
    driver.drive(length + 1.0)
    first_ms = counter.last_ms
    driver.drive(length + 100.0)
    counter.void_lap()
    counter.void_lap()  # 2度押しても、同じ
    assert counter.lap_valid is False and counter.laps == 1
    driver.drive(2.0 * length + 1.0, step_m=2.0)  # 1周目より速い
    assert driver.kinds()[-1] == "void_lap" and driver.events[-1].number == counter.laps == 2  # 周は、数える
    assert counter.history[-1][1] is False and counter.history[-1][0] < first_ms
    assert (counter.last_ms, counter.best_ms) == (first_ms, first_ms)  # 直近のラップも、ベストも、前の値のまま
    assert counter.lap_valid is True  # ラインを越えて始まった周は、有効
    driver.drive(3.0 * length + 1.0, step_m=1.5)
    assert driver.kinds()[-1] == "lap" and counter.last_ms == counter.best_ms == counter.history[-1][0] < first_ms
    assert [valid for _, valid in counter.history] == [True, False, True]


@pytest.mark.parametrize("name", COURSES)
def test_race_voiding_while_waiting_for_the_line_does_nothing(name):
    driver = Driver(name, -6.0)
    driver.counter.void_lap()  # スタートの直後に、コース中央へ戻した
    assert driver.counter.lap_valid is True
    driver.drive(driver.course.length + 1.0)
    assert driver.kinds() == ["start", *LAP_KINDS] and driver.counter.history[0][1] is True and driver.counter.best_ms is not None
    # 無効にした周の途中で、ライン待ちへ戻ったら、次の周は有効。
    driver.counter.void_lap()
    driver.step(driver.at + 100.0)
    assert driver.counter.gate == race.WAIT_LINE and driver.counter.lap_valid is True


def test_race_history_keeps_the_last_five_laps_and_the_best_survives():
    driver = Driver("test_loop", -6.0)
    length = driver.course.length
    for index, step_m in enumerate((1.0, 3.0, 1.0, 1.5, 1.2, 1.1, 1.0)):
        driver.drive((index + 1) * length + 0.5, step_m=step_m)
    counter = driver.counter
    assert counter.laps == 7 and len(counter.history) == race.HISTORY_MAX == 5 and type(counter.history) is tuple
    assert counter.last_ms == counter.history[-1][0]
    assert counter.best_ms < min(ms for ms, _ in counter.history)  # いちばん速い2周目は、もう並びに無い


def test_race_standing_still_and_the_event_type():
    driver = Driver("akane_short", -6.0)
    for _ in range(300):
        assert driver.step(-6.0) == ()  # 止まっている間は、何も起きない（空の組）
    assert driver.counter.progress == pytest.approx(-6.0) and LapEvent._fields == ("kind", "number", "time_s")
    assert (race.EVENT_START, race.EVENT_GATE, race.EVENT_LAP, race.EVENT_VOID_LAP, race.EVENT_RESYNC) == ("start", "gate", "lap", "void_lap", "resync")
    with pytest.raises(AttributeError):
        driver.counter.extra = 1
