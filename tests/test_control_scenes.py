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
from control_rig import CAR_IDS, FULL_STEER_KMH, OFF, ON, game_data
from control_rig import HARD_KMH as SCENE_KMH
from cp_core.input_frame import NEUTRAL, InputFrame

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
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 3.0〜3.5度、キー 2.1〜2.9度
        # 横滑り防止が効き始める滑り角（7度）に、届かない：駆動の絞りだけで、抑えている。
        assert run.peak < math.degrees(rig.params(ON).slide_from_rad), (kmh, way, run)
        assert run.steer > 1.5 and run.turned > 60.0, (kmh, way, run)  # 切れて、曲がっている
        # 絞りが働いている。実測は、時速70 kmまでは 199 tick以上（それより速いと、カザネの馬力では、絞らなくても滑らない）。
        assert run.limited > 150 or kmh > 70, (kmh, way, run)
        # 同じ場面の、馬力のあるシロガネ。実測は 2.6〜4.5度、絞りは 129 tick以上。
        strong = rig.slide("shirogane", kmh, options, by_key, keys_only=by_key, way=way)
        assert strong.peak < math.degrees(rig.params(ON).slide_from_rad) and strong.turned > 60.0 and strong.limited > 100, (kmh, way, strong)


@OPERATIONS
def test_scenes_1_and_2_are_scenes_that_spin_without_the_assist(by_key):
    # 同じ操作で、アシストを切ると、シロガネはスピンする（時速110 kmまで）。カザネは、スピンまでは行かないが、大きく流れる（時速60 kmまで。実測は 42〜60度）。
    # 場面が、ぬるくなっていない。
    assert [rig.slide("shirogane", kmh, OFF, by_key, keys_only=by_key).spun for kmh in (50, 60, 70, 90, 110)] == [True] * 5
    assert min(rig.slide("kazane", kmh, OFF, by_key, keys_only=by_key).peak for kmh in (50, 60)) > 30.0


# --- 3：滑ってから、逆へ切る ---
@pytest.mark.parametrize("options", [OFF, rig.MANUAL_OFF], ids=["at", "mt"])
@pytest.mark.parametrize("car_id, line", [("kazane", 30.0), ("shirogane", 40.0)])
def test_scenes_3_steering_into_the_slide_brings_the_car_back_without_the_assist(car_id, line, options):
    runs = {(kmh, way): rig.slide(car_id, kmh, options, react=0.25, way=way) for kmh, way in (*((kmh, 1) for kmh in FULL_STEER_KMH), RIGHT_TURN)}
    assert not any(run.spun for run in runs.values()) and max(run.peak for run in runs.values()) <= line, runs  # 実測は、カザネ 12.9度、シロガネ 23.6度
    # カザネは時速70 km、シロガネは時速110 kmより速いと、滑り角が8度に届かず、逆へ切る操作が始まらない。
    must_start = [key for key in runs if key[0] <= (70 if car_id == "kazane" else 110)]
    assert len(must_start) == (4 if car_id == "kazane" else 6)
    for key in must_start:
        run = runs[key]
        assert run.started and run.peak > rig.SEEN_DEG and run.widened > 5, (key, run)
        # 立て直した：逆へ切り始めてから2秒以内に戻り（場面4と同じ条件と線）、終わりまで、戻ったまま。実測は、カザネ 0.48〜0.55秒、シロガネ 0.65〜1.13秒。
        assert run.recovered_s is not None and run.recovered_s <= 2.0 and run.end < 3.0, (key, run)


# --- 4：円から、アクセルを踏みすぎる ---
@OPERATIONS
@pytest.mark.parametrize("car_id", FR_CARS)
def test_scenes_4_a_power_slide_out_of_a_corner_is_caught_within_two_seconds(car_id, by_key):
    run = rig.power_slide(car_id, OFF, by_key)
    assert run.peak <= 20.0 and run.back <= 10.0 and run.recovered_s is not None and run.recovered_s <= 2.0, run  # 実測は 5.5〜8.2度、0.6度まで、0.6秒まで
    assert run.seen_s is not None and run.peak > 4.0 and run.counter > 2.0, run  # 流れて、逆へ切った


# --- 5：緩和は、どの段階でも、何もしないより悪くならない ---
@functools.cache
def counters(car_id: str, by_key: bool, level: int, every: bool) -> tuple:
    options, groups = rig.with_counter(OFF, level), rig.ALL_COUNTERS if every else rig.FEW_COUNTERS
    return tuple(rig.slide(car_id, kmh, options, by_key, react, late, start) for react, late, start, kmh in groups)


# 6組だけを回す段階（2、4、5）の、逆へ切る操作が始まった組の下限。実測（カザネは5、シロガネは6、ツバメとアラシは3）から、1つ引いた数。
FEW_STARTED = {"kazane": 4, "shirogane": 5, "tsubame": 2, "arashi": 2}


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
    assert peak <= 5.0  # 実測は 1.7〜3.2度
    # 実測は 時速56〜67 km（OFFの69〜79%）。下限は、グリップを上げる前の線（32。実測の最小43の約4分の3）と、同じきつさ。
    assert fell >= 0.5 * fell_off and fell >= 42.0 and limited > 60, (fell, fell_off)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_8_the_assist_does_not_make_a_straight_stop_longer(car_id):
    for mu, longer in ((1.0, 1.0), (0.5, 1.1)):
        (distance, _), (plain, locked) = rig.stop_from_100(car_id, ON, mu), rig.stop_from_100(car_id, OFF, mu)
        assert distance <= longer * plain, (mu, distance, plain)  # 実測の比は、mu 1.0 で 0.97〜0.9997、mu 0.5 で 0.977〜1.084
        assert locked > 100 and plain > 30.0  # OFF では、前輪がロックしている（絞る理由のある場面）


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
            assert seconds <= within_s, (forward, share, seconds)  # 実測の最長は、グラベルの、カザネの、舵を半分切った後退で 6.97秒
            assert seconds > 1.0 and limited > 30, (forward, share, limited)  # 絞りが働いていて、それでも進む


# --- グラベルが、車を止める（設計の線は無い。人の試走のご意見：コースアウトすると、前後ばかりが止まり、横の慣性だけが残る） ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_the_sand_trap_stops_the_car_whichever_way_it_slides(car_id):
    # 時速90 kmで、4輪ともグラベルの上。車体が、進む向きから 0、30、60、90度、横を向いている。
    for options in (ON, OFF):
        # 踏めば、どの向きでも、同じくらいの所で止まる。実測は 32〜37 m（前は、まっすぐが53〜60 m、60度が、アシストOFFで92〜118 m）。
        stops = [rig.sand_trap(car_id, slip, InputFrame(brake_analog=1.0), options)[0] for slip in (0.0, 30.0, 60.0, 90.0)]
        assert max(stops) <= 42.0 and max(stops) <= 1.25 * min(stops), (options.assist, stops)
        # 何も踏まなくても、止まる。横を向いているほど、早い。実測は 61〜63 m と 35〜47 m（前は、まっすぐが177〜197 m、横を向くと68〜113 m）。
        coasts = [rig.sand_trap(car_id, slip, NEUTRAL, options)[0] for slip in (0.0, 60.0, 90.0)]
        assert max(coasts) <= 70.0 and max(coasts[1:]) <= 52.0, (options.assist, coasts)
    # 踏み続けても、速くはならない：6秒後から先は、時速50 kmまで（実測は 時速25〜47 km。前は、時速100 kmを超えて、加速し続けた）。
    for slip in (0.0, 60.0):
        assert 5.0 < rig.sand_trap(car_id, slip, InputFrame(throttle_analog=1.0), ON)[1] <= 50.0, slip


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
PLAIN = rig.without_slide_help(rig.APP)  # 2つの働きを切った値


@OPERATIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_turning_the_wheel_and_back_under_full_braking_does_not_spin_the_car(car_id, by_key):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (155, -1)):
        run = rig.braking_and_steering(car_id, kmh, by_key, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 2.4〜7.9度、キー 1.4〜7.6度
        # 止まるまで見ていて、向きが変わっている（実測は、スティックが 10度から、キーが 3.9度から。いちばん小さいのは、ツバメの、時速190 kmのキー）。
        assert run.end_kmh <= 2.0 and run.turned > (3.0 if by_key else 5.0), (kmh, way, run)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_is_a_scene_that_slides_without_the_slide_help(car_id):
    # スティック、時速200 km。スピンまで行くのはアラシだけで、カザネは 57.3度、ツバメは 24.2度、シロガネは 22.2度（どれも、線の15度は超える）。
    peak = rig.braking_and_steering(car_id, 200, values=PLAIN).peak
    assert peak > {"arashi": rig.SPIN_DEG, "kazane": 45.0}.get(car_id, 20.0), peak


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_14_full_steer_on_a_light_brake_does_not_spin_the_car(car_id):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (155, -1)):
        run = rig.light_braking_and_steering(car_id, kmh, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は 8.8〜12.2度
        assert run.end_kmh <= rig.SLOW_KMH and run.turned > 45.0 and run.helped > 30, (kmh, way, run)  # 時速25 kmまで見ていて、曲がっていて、働いている
    # 切った値では、スピンする（シロガネだけは、45.8度まで）。
    assert rig.light_braking_and_steering(car_id, 190, values=PLAIN).peak > (40.0 if car_id == "shirogane" else rig.SPIN_DEG)


@pytest.mark.parametrize("braking", [False, True], ids=["coasting", "braking"])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_15_one_rear_wheel_on_the_grass_does_not_spin_the_car(car_id, braking):
    for kmh in SCENE_KMH:
        run = rig.one_rear_wheel_on_grass(car_id, kmh, braking)
        assert run.peak <= 20.0, (kmh, run)  # 実測は、離して 11.4〜16.9度、ブレーキ0.3で 14.9〜19.0度
        assert run.turned > 45.0 and run.helped > 30, (kmh, run)
        assert rig.one_rear_wheel_on_grass(car_id, kmh, braking, PLAIN).peak > rig.SPIN_DEG, kmh


@OPERATIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_16_letting_the_brake_go_with_the_wheel_held_does_not_spin_the_car(car_id, by_key):
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (155, -1)):
        run = rig.letting_the_brake_go(car_id, kmh, by_key, way)
        assert run.peak <= 15.0, (kmh, way, run)  # 実測は、スティック 6.5〜13.5度、キー 6.4〜12.9度
        assert run.turned > 45.0, (kmh, way, run)
    # この場面は、切った値でも、スピンまでは行かない（実測は、時速190 kmのスティックで 21.4〜38.7度）。線の15度を、大きく超えることを見る。
    if not by_key:
        assert rig.letting_the_brake_go(car_id, 190, values=PLAIN).peak > 20.0


# --- 13、14、16を、MT で：下げられるtickに、必ず下げる（上限の近くまで下げた直後の、強いエンジンブレーキで、後ろが流れないこと） ---
@pytest.mark.parametrize("number, name, play", rig.MANUAL_SCENES, ids=[f"{number}-{name}" for number, name, _ in rig.MANUAL_SCENES])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_13_14_and_16_going_down_the_gears_as_early_as_possible_does_not_spin_the_car(car_id, number, name, play):
    # 線は、AT の場面13、14、16と同じ。実測は、13が 1.3〜8.0度、14が 8.9〜12.4度、16が 6.2〜13.7度（AT との差は、−2.2〜＋2.0度）。
    # 時速50〜225 kmを5 km刻みで回しても、最大は 14.1度（場面16、スティック、アラシ、時速180 km）。
    for kmh, way in (*((kmh, 1) for kmh in SCENE_KMH), (155, -1)):
        run = play(car_id, kmh, way, rig.MANUAL_APP)
        assert run.peak <= 15.0, (kmh, way, run)
        assert run.turned > (45.0 if number != 13 else 3.0 if name == "key" else 5.0), (kmh, way, run)
        # 下げる運転になっている：2回以上下げて、下げた直後の回転数は、上限のすぐ下まで上がり、上限を超えない（AT は、上限の73%から下でしか下げない）。
        assert len(run.downs) >= 2 and 0.98 < max(run.downs) <= 1.0, (kmh, way, run)


# --- 17：無作為の、雑な操作（決めた場面では見えない穴を探す） ---
WILD_COUNT = 300  # 組の数。番号0から（1組が約18 ms。数を増やして回すのは、python3 tests/control_rig.py --random 組の数）
WILD_SPINS_WITHOUT_HELP = (24, 71, 84, 103, 118, 123, 128)  # 2つの働きを切ると、スピンする組の番号（初めの7つ）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_17_careless_random_driving_never_spins_the_car_with_the_assist(car_id):
    # スピン（滑り角60度超）が、1組も無い。実測は、300組で、20度超が9組、12度超が76組、最大 25.3度。
    # 番号0〜1,499で、スピン0、20度超が34組、最大 45.0度（2つの働きを切ると、スピンが49組）。番号100,000〜105,999でも、スピン0（20度超が99組、最大 43.9度）。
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
    # 1.5秒で横へ動く量の実測は、ONで 4.6〜5.8 m、OFFで 0.02〜0.54 m（ロックして、ほぼまっすぐ進む）。
    moved, peak = rig.steer_while_braking(car_id, ON)
    assert moved > 2.0 and rig.steer_while_braking(car_id, OFF)[0] < 1.0 and peak < rig.SPIN_DEG


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_scenes_with_the_assist_dropping_the_outside_wheels_on_the_grass_does_not_spin(car_id):
    # 設計の線は無い。線は、場面1、2、11と同じ15度に置いた。実測は、ONで 1.0〜5.0度。OFFは、シロガネだけがスピンする。
    peak, limited, gained = rig.outside_wheels_drop(car_id, ON)
    assert peak <= 15.0 and gained > 5.0, (peak, gained)  # 全開のまま、速くなっている（実測は 時速11.8〜21.5 km）
    # 絞りが働いている（実測は、120 tickのうち118）。シロガネのほかは、この場面では、絞るほど空転しない（グリップに、馬力が負ける）。
    assert limited > 60 or car_id != "shirogane", limited
    if car_id == "shirogane":
        assert rig.outside_wheels_drop(car_id, OFF)[0] > rig.SPIN_DEG  # アシストを切ると、スピンする場面
