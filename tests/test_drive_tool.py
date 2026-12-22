"""道具 drive（tools/drive.py）のテスト。事故の数え方、周の数え、合否の決め方、引数。pyxel は読み込まない。

事故の数え方と、周の数えは、作り物の世界（決めた値を、1 tickずつ見せるだけのもの）で見る。実物の世界で、4車種を周回させるのは、道具そのもの
（全体の検証の手順 drive）。ここで実物を走らせるのは、終わらない場面と、動けない場面だけ。
"""
import math
from types import SimpleNamespace

import pytest

import drive
import input_reference
from cp_core import track
from cp_core.race import EVENT_GATE, EVENT_LAP, EVENT_RESYNC, EVENT_START, EVENT_VOID_LAP
from drive import EDGE, OFF, RECOVERY, SPIN, WALL, Case, Incidents, LapTally, Result

ROAD, KERB, GRASS, GRAVEL = track.SURFACES[0], track.SURFACES[1], track.SURFACES[2], track.SURFACES[3]
NOTHING = {SPIN: 0, OFF: 0, WALL: 0, RECOVERY: 0, EDGE: 0}


class FakeWorld:
    """作り物の世界。コースの向きは、いつも turned だけ、車とずれている。"""

    def __init__(self) -> None:
        self.car = SimpleNamespace(speed=20.0, body_slip=0.0, heading=0.0)
        self.wheel_surfaces, self.wall_hits, self.s = (ROAD,) * 4, 0, 100.0
        self.track = SimpleNamespace(pose_at=lambda s: (0.0, 0.0, 3.0))  # コースの向きは、折り返しの近くに置く
        self.car.heading = 3.0
        self.lap_events, self.laps, self.returned = (), SimpleNamespace(last_ms=None), 0

    def return_to_center(self) -> None:
        self.returned += 1

    def show(self, speed=20.0, slip=0.0, wheels=(ROAD,) * 4, walls=0, turned=0.0) -> "FakeWorld":
        self.car.speed, self.car.body_slip, self.car.heading = speed, slip, 3.0 + turned
        self.wheel_surfaces, self.wall_hits = wheels, walls
        return self


def counted(*steps) -> tuple:
    """作り物の世界に、(tick数, 見せる値) を順に見せて、数えたもの。返すのは (数え, 種類の並び, 世界)。"""
    world, incidents, kinds = FakeWorld(), Incidents(), []
    for ticks, values in steps:
        for _ in range(ticks):
            kinds += incidents.update(world.show(**values))
    return incidents.counts, kinds, world


# --- 事故の数え方 ---
def test_drive_tool_counts_nothing_while_the_car_just_drives():
    counts, kinds, world = counted((600, {"slip": 0.69, "wheels": (ROAD, KERB, GRASS, KERB), "turned": 1.8}), (239, {"speed": 1.4}))
    assert counts == NOTHING and kinds == [] and world.returned == 0


def test_drive_tool_counts_a_spin_once_per_120_ticks():
    assert counted((1, {"slip": 0.71}))[0] == {**NOTHING, SPIN: 1}
    assert counted((1, {"slip": -0.71}))[0] == {**NOTHING, SPIN: 1}  # 右へ滑っても
    assert counted((120, {"slip": 0.8}))[0][SPIN] == 1 and counted((121, {"slip": 0.8}))[0][SPIN] == 2 and counted((361, {"slip": 0.8}))[0][SPIN] == 4
    assert counted((1, {"slip": 0.8}), (60, {}), (1, {"slip": 0.8}))[0][SPIN] == 1  # 間に戻っても、120 tickのうちは、同じスピン
    assert counted((500, {"slip": 1.5, "speed": 4.0}))[0][SPIN] == 0  # 毎秒4 m以下は、数えない


def test_drive_tool_counts_four_wheels_off_once_until_the_car_comes_back():
    off = {"wheels": (GRASS, GRAVEL, GRASS, GRASS)}
    assert counted((300, off))[0] == {**NOTHING, OFF: 1, EDGE: 1}
    assert counted((9, off), (1, {"wheels": (GRASS, KERB, GRASS, GRASS)}), (9, off))[0] == {**NOTHING, OFF: 2, EDGE: 1}  # 1輪でも縁石に戻れば、次は、別の1回
    assert counted((9, off), (1, {}), (9, off))[0] == {**NOTHING, OFF: 2, EDGE: 2}
    # 2輪と3輪は、路肩へのはみ出し（事故に数えない）。1輪は、何も数えない。
    assert counted((9, {"wheels": (GRASS, ROAD, GRASS, ROAD)}))[0] == counted((9, {"wheels": (GRASS, GRASS, GRASS, ROAD)}))[0] == {**NOTHING, EDGE: 1}
    assert counted((9, {"wheels": (GRASS, ROAD, ROAD, ROAD)}))[0] == counted((9, {"wheels": (KERB,) * 4}))[0] == NOTHING


def test_drive_tool_counts_every_hit_of_the_wall():
    assert counted((5, {}), (5, {"walls": 1}), (5, {"walls": 2}), (1, {"walls": 4}))[0] == {**NOTHING, WALL: 4}


def test_drive_tool_puts_a_stuck_or_turned_around_car_back_on_the_road():
    # 毎秒1.5 m未満が240 tick。コースの向きとの差が1.9 radを超えて150 tick。間に戻れば、数え直す。
    counts, kinds, world = counted((240, {"speed": 1.4}))
    assert counts == {**NOTHING, RECOVERY: 1} and kinds == [RECOVERY] and world.returned == 1
    assert counted((239, {"speed": 1.4}), (1, {"speed": 1.5}), (239, {"speed": 1.4}))[2].returned == 0
    assert counted((480, {"speed": 0.0}))[2].returned == 2  # 戻しても動けなければ、また240 tickの後
    for turned in (1.95, -1.95, math.pi):  # 角度は、折り返して比べる
        assert counted((149, {"turned": turned}))[2].returned == 0 and counted((150, {"turned": turned}))[2].returned == 1
    assert counted((149, {"turned": 2.0}), (1, {}), (149, {"turned": 2.0}))[2].returned == 0


def test_drive_tool_brings_a_real_car_back_from_the_wall():
    # 実物の世界。壁へ向けて止めた車が、240 tickで、中心線の上へ戻る。
    sim, incidents = input_reference.make_sim(), Incidents()
    x, z, heading = sim.track.pose_at(100.0, 12.0)
    sim.place_car(x, z, heading + 0.5 * math.pi)
    from cp_core.input_frame import NEUTRAL

    for _ in range(240):
        sim.step(NEUTRAL)
        incidents.update(sim)
    assert incidents.counts[RECOVERY] == sim.recoveries == 1 and abs(sim.lateral) < 1e-6 and sim.wheel_surfaces == (ROAD,) * 4


# --- 周の数え ---
def test_drive_tool_counts_the_laps_and_averages_the_valid_ones_after_the_first():
    world, tally = FakeWorld(), LapTally()

    def lap(kind: str, last_ms) -> None:
        world.lap_events, world.laps.last_ms = (SimpleNamespace(kind=kind),), last_ms
        tally.update(world)

    for kind in (EVENT_START, EVENT_GATE, EVENT_RESYNC):  # 周の終わりでない出来事
        lap(kind, None)
    assert tally.done == 0 and tally.mean_s is None
    lap(EVENT_LAP, 90000)  # 発進の周。数えるが、平均に入れない
    assert tally.done == 1 and tally.mean_s is None
    lap(EVENT_LAP, 80000)
    lap(EVENT_VOID_LAP, 80000)  # 無効の周。周には数える。last_ms は、前の周の値のまま
    lap(EVENT_LAP, 81000)
    world.lap_events = ()
    tally.update(world)
    assert tally.done == 4 and tally.times_ms == [80000, 81000] and tally.mean_s == pytest.approx(80.5)
    # 1周目が無効でも、2周目から、平均に入れる。
    tally = LapTally()
    lap(EVENT_VOID_LAP, None)
    lap(EVENT_LAP, 70000)
    assert tally.done == 2 and tally.mean_s == pytest.approx(70.0)


# --- 合否 ---
def result(laps: int = 2, want: int = 1, mean_s=80.0, car: str = "kazane", **counts) -> Result:
    return Result(Case(car, True, 1, want, drive.GRIP), laps, {**NOTHING, **counts}, mean_s, 64.0, ())


def test_drive_tool_passes_when_every_run_finished_without_an_incident_in_time():
    code, words = drive.judge([result(), result(mean_s=81.28, edge=7)], 0, False)  # 64秒の1.27倍ちょうど
    assert (code, words) == (0, "runs=2 laps=4/4 spins=0 off=0 walls=0 recoveries=0 worst_ratio=1.270 edge=7")


@pytest.mark.parametrize("kind", [SPIN, OFF, WALL, RECOVERY])
def test_drive_tool_fails_on_any_kind_of_incident_above_the_budget(kind):
    rows = [result(), result(**{kind: 1})]
    assert drive.judge(rows, 0, False)[0] == 1 and drive.judge(rows, 0, False)[1].endswith(" failed=incidents")
    assert drive.judge(rows, 1, False)[0] == 0
    assert drive.judge([*rows, result(walls=1)], 1, False)[0] == 1  # 上限は、全部の組の、合計


def test_drive_tool_fails_when_the_mean_lap_is_too_slow_or_there_is_none():
    code, words = drive.judge([result(), result(mean_s=81.4)], 0, False)
    assert code == 1 and "worst_ratio=1.272" in words and words.endswith(" failed=ratio")
    code, words = drive.judge([result(), result(mean_s=None)], 0, False)  # 計時する周が、全部、無効
    assert code == 1 and "worst_ratio=-" in words and words.endswith(" failed=ratio")


def test_drive_tool_is_incomplete_when_a_run_did_not_finish_its_laps():
    code, words = drive.judge([result(), result(laps=1, mean_s=None)], 0, False)
    assert code == 2 and "laps=3/4" in words and words.endswith(" failed=laps,ratio")
    assert drive.judge([result(laps=1, mean_s=None, spins=3)], 0, False)[0] == 2  # 事故があっても、回り切れていないほうが先
    assert drive.judge([], 0, False) == (2, "runs=0 reason=no_cases")


def test_drive_tool_never_passes_a_part_of_the_cases():
    code, words = drive.judge([result()], 0, True)
    assert code == 2 and words.endswith(" reason=partial")
    code, words = drive.judge([result(spins=1)], 0, True)
    assert code == 2 and words.endswith(" failed=incidents reason=partial")


# --- 条件の組と、引数 ---
def test_drive_tool_standard_cases_are_the_planned_ones():
    short, long = drive.standard_cases(False), drive.standard_cases(True)
    cars = ("kazane", "tsubame", "shirogane", "arashi")
    assert len(short) == 8 and {case[:3] for case in short} == {(car, analog, 1) for car in cars for analog in (True, False)}
    assert len(long) == 24 and {case[:3] for case in long} == {(car, analog, seed) for car in cars for analog in (True, False) for seed in (1, 2, 3)}
    assert {case.laps for case in short} == {1} and {case.laps for case in long} == {10}
    assert {(case.grip, case.changes) for case in (*short, *long)} == {(0.72, ())} and drive.RATIO_MAX == 1.27
    # 事故の線（段1の設計の表。以後は変えない）。
    assert (drive.SPIN_MIN_M_S, drive.SPIN_RAD, drive.SPIN_EVERY_TICKS) == (4.0, 0.7, 120)
    assert (drive.STUCK_M_S, drive.STUCK_TICKS, drive.WRONG_WAY_RAD, drive.WRONG_WAY_TICKS) == (1.5, 240, 1.9, 150)


@pytest.fixture
def ran(monkeypatch):
    """main() に渡る組を覚えて、走らせずに、合格の結果を返す。"""
    seen = []

    def fake(case: Case) -> Result:
        seen.append(case)
        return Result(case, case.laps + 1, dict(NOTHING), 80.0, 64.0, ())

    monkeypatch.setattr(drive, "run_case", fake)
    return seen


@pytest.mark.parametrize("words, count, code", [
    ([], 8, 0), (["--jobs", "1"], 8, 0), (["--long", "--jobs", "1"], 24, 0),
    (["--grip", "0.72"], 8, 0), (["--laps", "1"], 8, 0),  # いつもの値を、書いただけ
    (["--car", "tsubame"], 2, 2), (["--input", "digital"], 4, 2), (["--seed", "2"], 8, 2), (["--laps", "3"], 8, 2), (["--grip", "0.8"], 8, 2),
    (["--set", "coast_throttle=0"], 8, 2), (["--long", "--jobs", "1", "--seed", "1"], 8, 2), (["--long", "--jobs", "1", "--laps", "1"], 24, 2),
])
def test_drive_tool_passes_only_with_all_the_cases_at_their_own_values(ran, capsys, words, count, code):
    assert drive.main(words) == code and len(ran) == len(set(ran)) == count
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert line.startswith("drive: OK runs=" if code == 0 else "drive: INCOMPLETE runs=") and line.endswith(" reason=partial mode=long" if code and "--long" in words else " reason=partial mode=short" if code else f" mode={'long' if '--long' in words else 'short'}")


def test_drive_tool_arguments_reach_the_cases(ran):
    drive.main(["--car", "arashi", "--input", "analog", "--seed", "5", "--laps", "4", "--grip", "0.8", "--set", "coast_throttle=0", "--set", "drive_target=0.9"])
    assert ran == [Case("arashi", True, 5, 4, 0.8, (("coast_throttle", 0.0), ("drive_target", 0.9)))]


@pytest.mark.parametrize("words", [
    ["--set", "coast_throtle=0"], ["--set", "coast_throttle=9"], ["--grip", "1.5"], ["--seed", "-1"],
])
def test_drive_tool_is_incomplete_when_a_value_cannot_be_used(ran, capsys, words):
    assert drive.main(words) == 2 and ran == []
    assert capsys.readouterr().out.strip().splitlines()[-1] == "drive: INCOMPLETE runs=0 reason=cannot_run"


@pytest.mark.parametrize("words", [["--jobs", "0"], ["--laps", "0"], ["--car", "x"], ["--input", "pad"], ["--set", "coast_throttle"], ["--set", "=1"], ["--set", "a=b"]])
def test_drive_tool_rejects_arguments_of_the_wrong_shape(ran, capsys, words):
    with pytest.raises(SystemExit) as stopped:
        drive.main(words)
    assert stopped.value.code == 2 and ran == []


def test_drive_tool_budget_is_read_for_the_short_run_only(ran, monkeypatch, capsys):
    monkeypatch.setattr(drive, "load_budgets", dict)
    assert drive.main([]) == 2 and ran == []  # 上限の値が無ければ、黙って0にしない
    assert drive.main(["--long", "--jobs", "1"]) == 0
    monkeypatch.setattr(drive, "run_case", lambda case: result(car=case.car, spins=1 if case == drive.standard_cases(False)[0] else 0))
    monkeypatch.setattr(drive, "load_budgets", lambda: {"drive_short_incidents_max": 1})
    assert drive.main([]) == 0
    monkeypatch.setattr(drive, "load_budgets", lambda: {"drive_short_incidents_max": 0})
    assert drive.main([]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1].endswith(" failed=incidents mode=short")


def test_drive_tool_set_changes_the_value_of_that_run_only():
    plain, changed = drive.data_with(), drive.data_with((("coast_throttle", 0.0),))
    before, after = (data.entry("assists", "default")["fixed"] for data in (plain, changed))
    assert before["coast_throttle"] == 0.12 and after == {**before, "coast_throttle": 0.0}
    assert changed.entry("cars", "kazane") == plain.entry("cars", "kazane") and drive.data_with() is plain


# --- 走らせる所 ---
def test_drive_tool_stops_at_the_time_limit_and_reports_the_laps_it_counted(monkeypatch):
    # 運転役が、何も押さない。周を数え終わらないまま、上限で止まる（理想のラップの1.5倍 × 周の数）。動けないので、コース中央へ戻し続ける。
    from cp_core.input_frame import NEUTRAL

    monkeypatch.setattr(drive.Driver, "decide", lambda self, sim: NEUTRAL)
    monkeypatch.setattr(drive, "TIME_LIMIT", 0.1)
    found = drive.run_case(Case("kazane", False, 1, 1, 0.72))
    ticks = math.ceil(found.ideal_s * 0.1 * 2 * 60)
    assert found.laps == 0 and found.mean_s is None and found.ratio is None and found.counts == {**NOTHING, RECOVERY: ticks // 240}
    assert found.counts[RECOVERY] >= 2 and drive.judge([found], 0, False)[0] == 2
    assert {(happening.kind, happening.lap, happening.corner) for happening in found.happenings} == {(RECOVERY, 1, "T9+114m")}  # スタート位置は、T9の先


def test_drive_tool_names_the_corner_or_the_way_past_it():
    corners = [{"name": "T1", "from_s_m": 100.0, "to_s_m": 200.0}, {"name": "T2", "from_s_m": 900.0, "to_s_m": 50.0}]  # T2 は、表の頭をまたぐ
    at = {s: drive.corner_at(corners, s, 1000.0) for s in (100.0, 199.0, 212.4, 899.0, 900.0, 990.0, 30.0, 60.0)}
    assert at == {100.0: "T1", 199.0: "T1", 212.4: "T1+12m", 899.0: "T1+699m", 900.0: "T2", 990.0: "T2", 30.0: "T2", 60.0: "T2+10m"}


def test_drive_tool_prints_the_state_one_second_before_each_incident(capsys):
    before = (25.0, math.radians(3.0), math.radians(-2.0), 1.0, 0.25)
    happenings = (drive.Happening(OFF, 3, "T8+24m", 1450.4, before), drive.Happening(EDGE, 3, "T8+20m", 1446.0, before), drive.Happening(EDGE, 2, "T8", 1400.0, before))
    drive.print_result(result(off=1, edge=2)._replace(happenings=happenings))
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["kazane", "analog", "seed=1", "laps=2/2", "spins=0", "off=1", "walls=0", "recoveries=0", "edge=2", "mean_s=80.00", "ratio=1.250", "ideal_s=64.00"]
    assert lines[1] == "    off：3周目 T8+24m（s=1450）。1秒前は 時速90 km、滑り角 3.0度、舵 -2.0度、アクセル 1.00、ブレーキ 0.25"
    assert lines[2] == "    路肩へのはみ出し（2輪以上）：T8 2回（コーナーの先も含む）" and len(lines) == 3


def test_drive_tool_with_several_processes_gives_the_same_results_in_the_same_order():
    # 車ごとのプロセスで回しても、答えと順は同じ（短い回を、1周の途中で止める代わりに、上限を縮めて回す）。
    cases = [Case(car, analog, 1, 1, 0.72) for car in ("tsubame", "kazane") for analog in (False, True)]
    reported = []
    before, drive.TIME_LIMIT = drive.TIME_LIMIT, 0.1  # 子プロセスにも、そのまま引き継がれる（fork）
    try:
        alone = drive.run_all(cases, 1, reported.append)
        together = drive.run_all(cases, 2, reported.append)
    finally:
        drive.TIME_LIMIT = before
    assert [row.case for row in together] == cases and together == alone and reported == alone + together
