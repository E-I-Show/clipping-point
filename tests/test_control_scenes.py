"""操作補正とアシストの、挙動の場面のテスト。段1の設計（docs/design/stage1.md）の「合格の線（区切り3）」の17場面。pyxel は読み込まない。

MT でも回すのは、1〜3（ギアは、その速さで AT が選ぶ段のまま）と、13、14、16（下げられるtickに、必ず下げる）。線は、AT と同じ。
終わりに、設計の線が無い場面を2つ足してある（制動しながら曲がれること、旋回の途中で外側の2輪だけが芝に落ちること）。
場面を回す部品は tests/control_rig.py（`python3 tests/control_rig.py` で、測った値の表が出る）。ここには、線だけを置く。式が、決めた量を出すこと
は tests/test_controls.py。場面10の、アカネ・ショートの壁ぎわは tests/test_vehicle_handling.py（アシストONとOFF）。
どの場面も、線と一緒に、場面が成り立っていること（切れた、滑った、逆へ切る操作が始まった、減速した、絞りが働いた）を見る。何も起きずに通さない。
場面1、2、10は、必ず満たす線。値（data/assists.json の fixed と items）を変えて、ここが落ちたら、線を緩めずに、値を直す。
場面13〜17は、アシストONで、アプリの既定の段階。同じ操作を、「前輪の制動を抜かない」と「横滑り防止」を切った値でも回して、滑ることを見る。
ここが落ちたら：人の実機でのご意見「すぐスピンする」に戻ったか、逆へ切ると、かえってスピンする車になったか、走り出せない車になった。
"""
import functools
import math

import pytest

import control_rig as rig
from control_rig import CAR_IDS, OFF, ON, game_data

FULL_STEER_KMH = (50, 60, 70, 80, 100, 120)  # 場面1〜3の、始めの速さ
RIGHT_TURN = (70, -1)  # 右へ切る件（時速、向き）。左右の取り違えを見るだけなので、場面1〜3に、1つずつ足す（全部の速さは、左だけ）
FR_CARS = ("kazane", "shirogane")
OPERATIONS = pytest.mark.parametrize("by_key", [False, True], ids=["stick", "key"])


def test_scenes_surfaces_are_the_ones_of_the_shipped_course():
    surfaces = game_data().entry("tracks", "akane_short")["surfaces"]
    assert surfaces["gravel"] == rig.GRAVEL and surfaces["grass"] == rig.GRASS and surfaces["kerb"] == rig.KERB


# --- 1、2：舵いっぱい・全開（人の実機でのご意見の場面） ---
@pytest.mark.parametrize("options", [ON, rig.MANUAL_ON], ids=["at", "mt"])
@OPERATIONS
def test_scenes_1_and_2_full_steer_and_full_throttle_do_not_spin_the_kazane_with_the_assist(by_key, options):
    # MT は、その速さで AT が選ぶギアのまま、変速しない（線は同じ。実測も、ほぼ同じ）。
    for kmh, way in (*((kmh, 1) for kmh in FULL_STEER_KMH), RIGHT_TURN):
        run = rig.slide("kazane", kmh, options, by_key, keys_only=by_key, way=way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 2.8〜4.2度、キー 2.5〜3.4度
        # 横滑り防止が効き始める滑り角（7度）に、届かない：駆動の絞りだけで、抑えている（絞りを外すと、時速100 kmまでは 8〜10度。15度の線には収まる）。
        assert run.peak < math.degrees(rig.params(ON).slide_from_rad), (kmh, way, run)
        assert run.steer > 1.5 and run.turned > 60.0, (kmh, way, run)  # 切れて、曲がっている
        # 絞りが働いている。実測は、時速100 kmまでは 362 tick以上、時速120 kmのスティックは 100 tick（キーは、絞らなくても滑らないので、0）。
        assert run.limited > (50 if kmh == 120 else 200) or (by_key and kmh == 120), (kmh, way, run)


@OPERATIONS
def test_scenes_1_and_2_are_scenes_that_spin_without_the_assist(by_key):
    # 同じ操作で、アシストを切ると、スピンする（時速70 kmまで。上は、滑るが、60度に届かない）。場面が、ぬるくなっていない。
    assert [rig.slide("kazane", kmh, OFF, by_key, keys_only=by_key).spun for kmh in (50, 60, 70)] == [True, True, True]


# --- 3：滑ってから、逆へ切る ---
@pytest.mark.parametrize("options", [OFF, rig.MANUAL_OFF], ids=["at", "mt"])
@pytest.mark.parametrize("car_id, line", [("kazane", 30.0), ("shirogane", 40.0)])
def test_scenes_3_steering_into_the_slide_brings_the_car_back_without_the_assist(car_id, line, options):
    runs = {(kmh, way): rig.slide(car_id, kmh, options, react=0.25, way=way) for kmh, way in (*((kmh, 1) for kmh in FULL_STEER_KMH), RIGHT_TURN)}
    assert not any(run.spun for run in runs.values()) and max(run.peak for run in runs.values()) <= line, runs  # 実測は、カザネ 20.7度、シロガネ 26.3度
    # カザネの時速120 kmは、滑り角が8度に届かず、逆へ切る操作が始まらない。
    must_start = [key for key in runs if key != (120, 1) or car_id != "kazane"]
    assert len(must_start) == (6 if car_id == "kazane" else 7)
    for key in must_start:
        run = runs[key]
        assert run.started and run.peak > rig.SEEN_DEG and run.widened > 5, (key, run)
        # 立て直した：逆へ切り始めてから2秒以内に戻り（場面4と同じ条件と線）、終わりまで、戻ったまま。実測は、カザネ 0.65〜0.83秒、シロガネ 0.78〜1.60秒。
        assert run.recovered_s is not None and run.recovered_s <= 2.0 and run.end < 3.0, (key, run)


# --- 4：円から、アクセルを踏みすぎる ---
@OPERATIONS
@pytest.mark.parametrize("car_id", FR_CARS)
def test_scenes_4_a_power_slide_out_of_a_corner_is_caught_within_two_seconds(car_id, by_key):
    run = rig.power_slide(car_id, OFF, by_key)
    assert run.peak <= 20.0 and run.back <= 10.0 and run.recovered_s is not None and run.recovered_s <= 2.0, run  # 実測は 8.5〜10.3度、0.6度まで、0.7秒まで
    assert run.seen_s is not None and run.peak > 4.0 and run.counter > 2.0, run  # 流れて、逆へ切った


# --- 5：緩和は、どの段階でも、何もしないより悪くならない ---
@functools.cache
def counters(car_id: str, by_key: bool, level: int, every: bool) -> tuple:
    options, groups = rig.with_counter(OFF, level), rig.ALL_COUNTERS if every else rig.FEW_COUNTERS
    return tuple(rig.slide(car_id, kmh, options, by_key, react, late, start) for react, late, start, kmh in groups)


# 6組だけを回す段階（2、4、5）の、逆へ切る操作が始まった組の下限。実測（カザネとシロガネは6、ツバメとアラシは3）から、1つ引いた数。
FEW_STARTED = {"kazane": 5, "shirogane": 5, "tsubame": 2, "arashi": 2}


@OPERATIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
@pytest.mark.parametrize("level", [2, 3, 4, 5])
def test_scenes_5_no_level_of_the_counter_is_worse_than_off(level, car_id, by_key):
    # 比べるのは、その段階か OFF で、逆へ切る操作が始まった組だけ。既定の段階3は24組、ほかは6組（全部の組は、control_rig.py の表）。
    every = level == 3
    runs, plain = counters(car_id, by_key, level, every), counters(car_id, by_key, 1, True)[:24 if every else 6]
    live = [index for index in range(len(runs)) if runs[index].started or plain[index].started]
    assert len(live) >= (10 if every else FEW_STARTED[car_id]) and any(runs[index].widened for index in live)
    assert sum(runs[index].spun for index in live) <= sum(plain[index].spun for index in live)
    for index in live:
        if not runs[index].spun and not plain[index].spun:
            assert runs[index].peak <= plain[index].peak + 3.0, (rig.ALL_COUNTERS[index], runs[index], plain[index])
    # 悪くならないだけでなく、効いている（最大の滑り角の平均が、下がる）。
    assert sum(runs[index].peak for index in live) < sum(plain[index].peak for index in live)


# --- 6：滑っていない切り返しで、カウンターと間違えない ---
@pytest.mark.parametrize("kmh", [80, 140])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_6_a_slalom_without_a_slide_never_counts_as_a_counter(car_id, kmh):
    wrong, side_g, peak, turns = rig.slalom(car_id, kmh)
    assert wrong == 0
    assert side_g > 0.6 and turns >= 9 and peak < rig.SEEN_DEG  # 曲がって、切り返していて、滑ってはいない


# --- 7、8：制動 ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_7_full_braking_in_a_turn_keeps_the_rear_in_line_and_still_slows_the_car(car_id):
    (peak, fell, limited), (_, fell_off, _) = rig.brake_in_a_turn(car_id, ON), rig.brake_in_a_turn(car_id, OFF)
    assert peak <= 5.0  # 実測は 2.2〜4.4度
    assert fell >= 0.5 * fell_off and fell >= 32.0 and limited > 60, (fell, fell_off)  # 実測は 時速43〜47 km（OFFの67〜71%）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_8_the_assist_does_not_make_a_straight_stop_longer(car_id):
    for mu, longer in ((1.0, 1.0), (0.5, 1.1)):
        (distance, _), (plain, locked) = rig.stop_from_100(car_id, ON, mu), rig.stop_from_100(car_id, OFF, mu)
        assert distance <= longer * plain, (mu, distance, plain)  # 実測の比は、mu 1.0 で 0.96〜0.985、mu 0.5 で 0.955〜1.08
        assert locked > 100 and plain > 35.0  # OFF では、前輪がロックしている（絞る理由のある場面）


# --- 9：高速の直線で、キーを短く押す ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_9_a_short_tap_of_a_key_at_180_kmh_moves_the_car_only_a_little(car_id):
    for ticks, least, most in ((6, 0.1, 1.0), (12, 1.0, 4.0)):  # 0.1秒、0.2秒。実測は 0.36〜0.43 m、2.1〜2.6 m
        moved, steer, _ = rig.tap_at_180(car_id, ticks)
        assert least < moved <= most and steer > 0.1, (ticks, moved, steer)


# --- 10：止まった所から、必ず走り出せる ---
@pytest.mark.parametrize("name, surface, within_s", [("gravel", rig.GRAVEL, 8.0), ("grass", rig.GRASS, 15.0), ("slippery", rig.SLIPPERY, 15.0)])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_10_every_car_pulls_away_on_a_loose_surface_with_the_assist(car_id, name, surface, within_s):
    for forward in (True, False):
        for share in (0.0, 0.5):
            seconds, limited = rig.pull_away(car_id, surface, share, forward)
            assert seconds <= within_s, (forward, share, seconds)  # 実測の最長は、グラベルの、カザネの、舵を半分切った後退で 7.83秒
            assert seconds > 1.0 and limited > 30, (forward, share, limited)  # 絞りが働いていて、それでも進む


# --- 11：右の2輪だけ、芝 ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_11_two_wheels_on_the_grass_do_not_turn_the_car_around(car_id):
    for kmh, braking in ((80, True), (100, True), (30, False)):
        peak, change, limited = rig.two_wheels_on_grass(car_id, kmh, braking)
        assert peak <= 15.0, (kmh, peak)  # 実測は 0.2度まで
        assert limited > 60 and (change < -0.95 * kmh if braking else change > 15.0), (kmh, change, limited)  # 止まった、速くなった
    assert rig.two_wheels_on_grass(car_id, 100, True, OFF)[0] > rig.SPIN_DEG  # アシストを切ると、スピンする場面


# --- 12：後退 ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_12_reverse_keeps_going_on_the_brake_and_stops_on_the_throttle(car_id):
    result = rig.reverse_then_stop(car_id)
    assert result["stop_s"] <= 2.0, result  # 実測は 0.5秒まで
    # 後退の駆動が、グリップの限界まで使えている（絞りの符号が逆だと、制動と見て、別の量を絞る）。後退に入ってから3秒以内に、時速10 kmへ届く。
    assert result["speed"] >= 10.0 and result["drive_use"] > 1.0 and result["drive_s"] <= 3.0, result


# --- 13〜16：高速の制動と、舵（アシストONで、人が必ず行う操作。時速100 kmまでの場面1〜12では、見えなかった） ---
SCENE_KMH = (80, 110, 140, 170)
PLAIN = rig.without_slide_help(rig.APP)  # 2つの働きを切った値


@OPERATIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_turning_the_wheel_and_back_under_full_braking_does_not_spin_the_car(car_id, by_key):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (140, -1)):
        run = rig.braking_and_steering(car_id, kmh, by_key, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 2.3〜8.3度、キー 1.4〜7.9度
        assert run.end_kmh <= 2.0 and run.turned > 5.0, (kmh, way, run)  # 止まるまで見ていて、向きが変わっている（実測は 10.6度から）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_is_a_scene_that_slides_without_the_slide_help(car_id):
    # スティック、時速170 km。シロガネだけは、スピンまでは行かない（実測は 25.4度。線は超える）。
    peak = rig.braking_and_steering(car_id, 170, values=PLAIN).peak
    assert peak > (20.0 if car_id == "shirogane" else rig.SPIN_DEG), peak


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_14_full_steer_on_a_light_brake_does_not_spin_the_car(car_id):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (140, -1)):
        run = rig.light_braking_and_steering(car_id, kmh, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は 8.8〜12.5度
        assert run.end_kmh <= rig.SLOW_KMH and run.turned > 45.0 and run.helped > 30, (kmh, way, run)  # 時速25 kmまで見ていて、曲がっていて、働いている
    assert rig.light_braking_and_steering(car_id, 170, values=PLAIN).peak > rig.SPIN_DEG


@pytest.mark.parametrize("braking", [False, True], ids=["coasting", "braking"])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_15_one_rear_wheel_on_the_grass_does_not_spin_the_car(car_id, braking):
    for kmh in SCENE_KMH:
        run = rig.one_rear_wheel_on_grass(car_id, kmh, braking)
        assert run.peak <= 20.0, (kmh, run)  # 実測は、離して 11.8〜16.5度、ブレーキ0.3で 14.9〜18.9度
        assert run.turned > 45.0 and run.helped > 30, (kmh, run)
        assert rig.one_rear_wheel_on_grass(car_id, kmh, braking, PLAIN).peak > rig.SPIN_DEG, kmh


@OPERATIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_16_letting_the_brake_go_with_the_wheel_held_does_not_spin_the_car(car_id, by_key):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (140, -1)):
        run = rig.letting_the_brake_go(car_id, kmh, by_key, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 6.7〜13.5度、キー 5.6〜13.7度
        assert run.turned > 45.0, (kmh, way, run)
    # この場面は、切った値でも、スピンまでは行かない（実測は、時速170 kmのスティックで 26.5〜48.4度）。線の15度を、大きく超えることを見る。
    if not by_key:
        assert rig.letting_the_brake_go(car_id, 170, values=PLAIN).peak > 22.0


# --- 13、14、16を、MT で：下げられるtickに、必ず下げる（上限の近くまで下げた直後の、強いエンジンブレーキで、後ろが流れないこと） ---
@pytest.mark.parametrize("number, name, play", rig.MANUAL_SCENES, ids=[f"{number}-{name}" for number, name, _ in rig.MANUAL_SCENES])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_14_and_16_going_down_the_gears_as_early_as_possible_does_not_spin_the_car(car_id, number, name, play):
    # 線は、AT の場面13、14、16と同じ。実測は、13が 1.3〜8.4度、14が 7.9〜12.8度、16が 5.2〜13.9度（AT との差は、−3.4〜＋2.0度）。
    # 時速50〜200 kmを5 km刻みで回しても、最大は 14.3度（場面16、キー、カザネ、時速200 km）。
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (140, -1)):
        run = play(car_id, kmh, way, rig.MANUAL_APP)
        assert run.peak <= 15.0, (kmh, way, run)
        assert run.turned > (5.0 if number == 13 else 45.0), (kmh, way, run)
        # 下げる運転になっている：2回以上下げて、下げた直後の回転数は、上限のすぐ下まで上がり、上限を超えない（AT は、上限の73%から下でしか下げない）。
        assert len(run.downs) >= 2 and 0.98 < max(run.downs) <= 1.0, (kmh, way, run)


# --- 17：無作為の、雑な操作（決めた場面では見えない穴を探す） ---
WILD_COUNT = 300  # 組の数。番号0から（1組が約18 ms。数を増やして回すのは、python3 tests/control_rig.py --random 組の数）
WILD_SPINS_WITHOUT_HELP = (0, 24, 52, 71, 103, 118, 123)  # 2つの働きを切ると、スピンする組の番号（初めの7つ）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_17_careless_random_driving_never_spins_the_car_with_the_assist(car_id):
    # スピン（滑り角60度超）が、1組も無い。実測は、300組で、20度超が8組、12度超が49組、最大 24.1度。
    # 番号0〜1,499で、スピン0、20度超が24組、最大 38.7度（2つの働きを切ると、スピンが60組）。番号100,000〜105,999でも、スピン0。
    runs = [rig.wild(number) for number in range(CAR_IDS.index(car_id), WILD_COUNT, len(CAR_IDS))]
    assert {run.car_id for run in runs} == {car_id} and len(runs) == WILD_COUNT // len(CAR_IDS)
    assert [run for run in runs if run.peak > rig.SPIN_DEG] == []
    # 雑な操作になっている：キーとスティック、滑る路面のある組と無い組が、どちらもあり、滑った組がある。
    assert {run.by_key for run in runs} == {run.patch is not None for run in runs} == {True, False}
    assert min(run.ticks for run in runs) > 120 and sum(run.peak > rig.SEEN_DEG for run in runs) > 5


def test_scenes_17_the_same_random_driving_spins_the_car_without_the_slide_help():
    runs = [rig.wild_without_help(number) for number in WILD_SPINS_WITHOUT_HELP]
    assert [run.number for run in runs if run.peak <= rig.SPIN_DEG] == [] and len(runs) == 7


# --- 設計の線が無い場面 ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_with_the_assist_the_car_still_turns_under_full_braking(car_id):
    # ロック防止の役目。場面1〜12は、ロック防止を丸ごと外しても通る（前輪がロックした車は、滑り角が出ず、止まる距離もほとんど同じ）ので、ここで見る。
    # 1.5秒で横へ動く量の実測は、ONで 3.9〜4.8 m、OFFで 0.2 m 前後（ロックして、まっすぐ進む）。
    moved, peak = rig.steer_while_braking(car_id, ON)
    assert moved > 2.0 and rig.steer_while_braking(car_id, OFF)[0] < 1.0 and peak < rig.SPIN_DEG


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_with_the_assist_dropping_the_outside_wheels_on_the_grass_does_not_spin(car_id):
    # 設計の線は無い。線は、場面1、2、11と同じ15度に置いた。実測は、ONで 1.0〜4.9度。OFFは、後輪駆動の2台がスピンする（ツバメとアラシは、OFFでも回らない）。
    peak, limited, gained = rig.outside_wheels_drop(car_id, ON)
    assert peak <= 15.0 and gained > 5.0, (peak, gained)  # 全開のまま、速くなっている（実測は 時速8.8〜25.5 km）
    # 絞りが働いている（実測は、120 tickのうち118）。アラシだけは、4輪で分けるので、この場面では、絞るほど空転しない（1 tick）。
    assert limited > 60 or car_id == "arashi", limited
    if car_id in FR_CARS:
        assert rig.outside_wheels_drop(car_id, OFF)[0] > rig.SPIN_DEG  # アシストを切ると、スピンする場面
