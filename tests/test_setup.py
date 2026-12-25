"""セッティングの対応（cp_core.setup）のテスト。pyxel は読み込まない。

見るものは4つ。
  対応      1項目を1段階だけ振ったとき、当てた後の値が、ここに手で書いた数（段1の設計の「セッティングの対応」の表）と合い、ほかの鍵が1つも動かないこと。
            走りの量では見えない向きの誤り（空力の前の配分、荷重移動の時間、最大グリップの滑り角）は、ここだけが拾う
  配線      世界と、場面の部品（tests/control_rig.py）が、段階を当てた車と、切る速さの倍率を使うこと
  段階の順  項目ごとに決めた量が、段階の順に並ぶこと（4車種。量と、測った条件は、control_rig.py の関数の注）
  両端の車  両端に振った車が、必ず守る線（場面1と2、10、13〜17、グラベルからの脱出）の内にあること。全部の組は `python3 tests/control_rig.py --setup edges` などの
            表で回し、ここには、いちばん悪い組と速さだけを置く（値は、2026-12-24 の実測）
標準の組が、いまの走りを動かさないことは、指紋の写し（tests/test_fingerprint.py）と、ここの「標準の組は、元の項目」。段階の値の読み込み検査は、中身を
ここで、読み込み検査を通した行の形を tests/test_datadefs.py で見る。段階の組の型と範囲（走らせ方）は tests/test_options.py。
線を外れたら、線を緩めず、段階の値（data/cars.json の setup）を直す。
"""
import copy
import math

import pytest

import control_rig as rig
import input_reference
import test_vehicle_handling as handling
from control_rig import APP, CAR_IDS, OFF, ON, UNSTABLE, game_data, level_setup, with_setup
from cp_core import controls, setup, vehicle
from cp_core.input_frame import InputFrame
from cp_core.setup import ITEMS, LEVEL_COUNTS, STANDARD
from cp_core.sim import Sim

CARS = pytest.mark.parametrize("car_id", CAR_IDS)
FIVE = (1, 2, 3, 4, 5)
# --- 手で書いた対応（段1の設計の表）。{項目: {(車の項目の組, 鍵): (当て方, 段階1〜5の数)}}。x は掛ける、+ は足す、= は置き換える ---
FOR_EVERY_CAR = {
    "gear_ratio": {("drivetrain", "final_gear"): ("x", (1.12, 1.06, 1.0, 0.95, 0.91))},
    "wing": {
        ("aero", "lift_area_m2"): ("x", (0.4, 0.7, 1.0, 1.6, 2.4)), ("aero", "drag_area_m2"): ("+", (-0.12, -0.06, 0.0, 0.06, 0.12)),
        ("aero", "front_share"): ("+", (0.06, 0.03, 0.0, -0.03, -0.06)),
    },
    "suspension": {
        ("suspension", "load_transfer_s"): ("=", (0.20, 0.17, 0.14, 0.11, 0.08)), ("tires", "peak_slip_rad"): ("x", (1.12, 1.06, 1.0, 0.94, 0.88)),
        ("tires", "mu"): ("x", (0.98, 0.99, 1.0, 1.01, 1.02)), ("suspension", "bump_loss"): ("=", (0.10, 0.15, 0.20, 0.22, 0.24)),
    },
    "brake_balance": {("brakes", "front_share"): ("+", (0.06, 0.03, 0.0, -0.03, -0.06))},
    "traction": {("lsd", "lock"): ("=", (0.10, 0.25, 0.40, 0.60, 0.80))},
    "steering": {},
}
EFFICIENCY = {**dict.fromkeys(CAR_IDS, (1.06, 1.03, 1.0, 0.99, 0.98)), "arashi": (1.06, 1.03, 1.0, 0.98, 0.97)}
# 渡す強さの倍率 f と、走り出した後の駆動の許容の倍率 k。シロガネの f の段階1だけ、始めの決め（0.75）から動かした（OFF の出口の伸びの、段階1から2への下がりが0.54で、線の0.5を超えたため、0.76へ。
# グリップを1.25倍に上げた後、同じ理由で、0.80へ）。
TRANSFER = {
    "kazane": (0.75, 0.88, 1.0, 0.95, 0.90), "tsubame": (0.75, 0.88, 1.0, 1.05, 1.10), "shirogane": (0.8, 0.88, 1.0, 0.93, 0.86), "arashi": (0.75, 0.88, 1.0, 1.05, 1.10),
}
DRIVE_USE = {
    "kazane": (0.86, 0.93, 1.0, 1.0, 1.05), "tsubame": (0.86, 0.94, 1.0, 1.05, 1.08), "shirogane": (0.76, 0.87, 1.0, 1.0, 1.0), "arashi": (0.80, 0.89, 1.0, 1.05, 1.10),
}
UNDO_LOCK = (4.0, 1.6, 1.0, 2.0 / 3.0, 0.5)  # 標準のロック率0.40 ÷ その段階のロック率


def entry_of(car_id: str) -> dict:
    """実物の車の項目。引くたびに、新しい複製。"""
    return game_data().entry("cars", car_id)


def by_hand(car_id: str, item: str) -> dict:
    """項目 item の、手で書いた対応。車ごとの分も足したもの。"""
    rows = dict(FOR_EVERY_CAR[item])
    if item == "gear_ratio":
        rows["drivetrain", "efficiency"] = ("x", EFFICIENCY[car_id])
    if item == "traction":
        moved = tuple(share * undo for share, undo in zip(TRANSFER[car_id], UNDO_LOCK, strict=True))
        rows.update({("lsd", key): ("x", moved) for key in ("coupling_n_s_per_m", "preload_n", "ramp")})
        rows["lsd", "drive_use_k"] = ("=", DRIVE_USE[car_id])
    return rows


# --- 対応 ---
def test_setup_the_items_the_number_of_levels_and_the_standard_are_those_of_the_design():
    assert ITEMS == ("gear_ratio", "wing", "suspension", "brake_balance", "traction", "steering") == tuple(setup.RULES)
    assert LEVEL_COUNTS == (5, 5, 5, 5, 5, 3) and STANDARD == (3, 3, 3, 3, 3, 2)
    # 6項目が書き換える鍵は、重ならない（どの順に当てても同じで、1項目ずつの検査で足りる）。
    changed = [(group, target) for rows in setup.RULES.values() for _, group, targets, _ in rows for target in targets]
    assert len(changed) == len(set(changed)) == 15


@CARS
def test_setup_the_standard_levels_give_back_the_very_same_values(car_id):
    entry = entry_of(car_id)
    made = setup.apply_setup(entry, STANDARD)
    assert made == entry and made is not entry and setup.steer_scale(entry, STANDARD) == 1.0
    assert vehicle.spec_from_entry(made) == vehicle.spec_from_entry(entry)
    # 標準の段階では、段階の値の表を読まない（計算もしない）。表の標準の所が違っていても、元の値のまま。
    for item, count in zip(ITEMS, LEVEL_COUNTS):
        for values in entry["setup"][item].values():
            values[count // 2] = 7.5
    made = setup.apply_setup(entry, STANDARD)
    assert made == entry and setup.steer_scale(entry, STANDARD) == 1.0
    assert {key: value for key, value in made.items() if key != "setup"} == {key: value for key, value in entry_of(car_id).items() if key != "setup"}


@CARS
@pytest.mark.parametrize("item", [item for item in ITEMS if item != "steering"])
def test_setup_one_item_moves_its_own_values_by_the_numbers_of_the_design_and_nothing_else(car_id, item):
    plain, rows = entry_of(car_id), by_hand(car_id, item)
    for level in FIVE:
        entry, want = entry_of(car_id), entry_of(car_id)
        for (group, key), (way, numbers) in rows.items():
            base, number = plain[group][key], numbers[level - 1]
            want[group][key] = base * number if way == "x" else base + number if way == "+" else number
        made = setup.apply_setup(entry, level_setup(item, level))
        assert entry == plain  # 渡した項目は、書き換えない
        for group, key in rows:
            assert made[group][key] == pytest.approx(want[group][key], rel=1e-12), (level, group, key)
            made[group][key] = want[group][key]
        assert made == want, level  # ほかの鍵は、1つも動かない（段階の値の表も）
        assert setup.steer_scale(entry, level_setup(item, level)) == 1.0


def test_setup_the_values_that_no_scene_can_see_move_to_the_right_side():
    # 走りの量の線に掛からない鍵を、カザネの、当てた後の数そのもので見る（左の段階から）。
    def after(item: str, group: str, key: str) -> list:
        return [setup.apply_setup(entry_of("kazane"), level_setup(item, level))[group][key] for level in FIVE]

    assert after("wing", "aero", "front_share") == pytest.approx([0.36, 0.33, 0.30, 0.27, 0.24])  # 右ほど、後ろを押さえる
    assert after("suspension", "suspension", "load_transfer_s") == pytest.approx([0.20, 0.17, 0.14, 0.11, 0.08])  # 右ほど、荷重が早く移る
    assert [math.degrees(value) for value in after("suspension", "tires", "peak_slip_rad")] == pytest.approx([8.4, 7.95, 7.5, 7.05, 6.6])  # 右ほど、早く限界に達する
    assert after("traction", "lsd", "coupling_n_s_per_m") == pytest.approx([12000.0, 5632.0, 4000.0, 2533.3333333333, 1800.0])
    # 実際に渡す強さは、ロック率 × 渡す強さ。標準の、0.75、0.88、1、0.95、0.90倍になる。
    lock = after("traction", "lsd", "lock")
    assert [a * b / 1600.0 for a, b in zip(lock, after("traction", "lsd", "coupling_n_s_per_m"))] == pytest.approx([0.75, 0.88, 1.0, 0.95, 0.90])


@CARS
def test_setup_the_steering_only_scales_the_speed_of_the_steer(car_id):
    entry = entry_of(car_id)
    assert [setup.steer_scale(entry, level_setup("steering", level)) for level in (1, 2, 3)] == [0.7, 1.0, 1.4]
    for level in (1, 3):
        assert setup.apply_setup(entry, level_setup("steering", level)) == entry


@CARS
def test_setup_several_items_at_once_are_the_changes_of_each_item_put_together(car_id):
    entry, levels = entry_of(car_id), (1, 5, 2, 4, 5, 3)
    want = entry_of(car_id)
    for item, level in zip(ITEMS, levels):
        alone = setup.apply_setup(entry, level_setup(item, level))
        for group, key in by_hand(car_id, item):
            want[group][key] = alone[group][key]
    assert setup.apply_setup(entry, levels) == want


@pytest.mark.parametrize("levels", [None, 3, [3, 3, 3, 3, 3, 2], (3, 3, 3, 3, 3), (3, 3, 3, 3, 3, 2, 3), (0, 3, 3, 3, 3, 2), (3, 6, 3, 3, 3, 2), (3, 3, 3, 3, 3, 4), (3, True, 3, 3, 3, 2), (3, 3.0, 3, 3, 3, 2)])
def test_setup_levels_of_another_shape_are_a_value_error(levels):
    for function in (setup.apply_setup, setup.steer_scale):
        with pytest.raises(ValueError, match="setup"):
            function(entry_of("kazane"), levels)


@CARS
def test_setup_a_car_can_be_built_at_every_end(car_id):
    # 両端の組（1つずつ振った12組、崩れやすい4組、全部を左、全部を右）の全部で、車の値が作れて、数の値が有限。標準と違う車になる（ステアリングだけは、車の値を変えない）。
    plain = rig.spec(car_id)
    ends = {**rig.edge_setups(), "all_left": (1,) * 6, "all_right": (5, 5, 5, 5, 5, 3)}
    assert len(ends) == 18
    for name, levels in ends.items():
        made = rig.spec(car_id, levels)
        assert all(math.isfinite(value) for value in (getattr(made, field) for field in made.__slots__) if type(value) is float), name
        assert (made == plain) is name.startswith("steering"), name


# --- 読み込み検査の中身 ---
def nothing_wrong(group: str, key: str, value: float):
    return None


def test_setup_problems_finds_nothing_in_the_shipped_cars_and_tries_every_level_but_the_standard():
    for car_id in CAR_IDS:
        asked = []
        assert setup.setup_problems(entry_of(car_id), lambda group, key, value: asked.append((group, key, value))) == []
        # 1項目ずつ、標準のほかの段階：ギア比2、ウイング3、サスペンション4、ブレーキバランス1、トラクション5つの鍵 × 4段階。
        assert len(asked) == (2 + 3 + 4 + 1 + 5) * 4


@pytest.mark.parametrize("item, key, bad, want", [
    ("gear_ratio", "final_gear_k", 1.0000001, 1), ("wing", "lift_area_k", 0.99, 1), ("wing", "drag_area_add_m2", 0.001, 0), ("suspension", "mu_k", 1.01, 1),
    ("suspension", "bump_loss", 0.21, 0.2), ("suspension", "load_transfer_s", 0.13, 0.14), ("traction", "lock", 0.41, 0.4), ("traction", "transfer_k", 0.98, 1),
    ("traction", "drive_use_k", 1.02, 1.0), ("steering", "rate_k", 1.1, 1),
])
def test_setup_problems_wants_a_standard_level_that_leaves_the_car_alone(item, key, bad, want):
    entry, at = entry_of("kazane"), 1 if item == "steering" else 2
    entry["setup"][item][key][at] = bad
    assert setup.setup_problems(entry, nothing_wrong) == [(("setup", item, key, at), f"{bad} at the standard level changes the car (must be {want})")]


def test_setup_problems_names_the_level_that_takes_a_value_out_of_the_range_of_its_key():
    def check(group: str, key: str, value: float):
        return f"{value:.3f} is too much" if (group, key) == ("lsd", "preload_n") and value > 850.0 else None

    assert setup.setup_problems(entry_of("kazane"), check) == [(("setup", "traction", "transfer_k", 0), "level 1 makes lsd.preload_n wrong: 900.000 is too much")]


# --- 配線：世界と、場面の部品 ---
@CARS
def test_setup_the_world_drives_the_car_and_the_steer_of_its_levels(car_id):
    entry = entry_of(car_id)
    for levels in (STANDARD, (1, 5, 1, 5, 1, 3), (5, 1, 5, 1, 5, 1)):
        options = with_setup(ON, levels)
        sim, made = Sim(0, game_data(), car_id, "test_loop", options), rig.Rig(car_id, options, 90.0)
        assert sim.spec == vehicle.spec_from_entry(setup.apply_setup(entry, levels)) == made.spec == sim.car.spec and sim.options.setup == levels
        assert sim.steer_scale == made.steer_scale == setup.steer_scale(entry, levels)
        # 同じ操作で、世界の車と、部品の車が、同じように走る（平らな直線。0.5秒）。切る速さの倍率を、どちらかが渡し忘れると、舵が違う。
        sim.place_car(sim.car.x, sim.car.z, sim.car.heading, 25.0)
        for _ in range(30):
            frame = InputFrame(steer_digital=1, throttle_digital=1)
            sim.step(frame)
            made.step(frame)
        assert sim.surface == "asphalt" and sim.car.steer > 0.01
        assert (sim.car.steer, sim.car.speed, sim.car.yaw_rate) == pytest.approx((made.car.steer, made.car.speed, made.car.yaw_rate), rel=1e-9)


def test_setup_the_steer_moves_faster_at_every_level_in_the_world_and_in_the_scenes():
    # 渡し忘れると、どの段階でも、同じ舵になる。
    in_the_world, in_the_scenes = [], []
    for level in (1, 2, 3):
        options = with_setup(ON, level_setup("steering", level))
        sim, made = Sim(0, game_data(), "kazane", "test_loop", options), rig.Rig("kazane", options, 90.0)
        sim.place_car(sim.car.x, sim.car.z, sim.car.heading, 25.0)
        for _ in range(3):
            sim.step(InputFrame(steer_analog=1.0))
            made.step(InputFrame(steer_analog=1.0))
        in_the_world.append(sim.car.steer)
        in_the_scenes.append(made.car.steer)
    for steers in (in_the_world, in_the_scenes):
        assert [value / steers[1] for value in steers] == pytest.approx([0.7, 1.0, 1.4], rel=0.02)


def test_setup_the_scenes_that_start_on_a_circle_put_the_car_of_the_levels_on_it():
    # 円に乗せる車と、その後を走る車が違えば、部品（Rig）が止める。ここでは、標準の車と違う結果になることも見る。
    levels = (1, 5, 5, 5, 1, 1)  # サスペンション1の車は、1.06 G の円（場面7。control_rig の TURN_G）に乗れない
    for play in (
        lambda options: rig.power_slide("kazane", options, False), lambda options: rig.brake_in_a_turn("kazane", options),
        lambda options: rig.outside_wheels_drop("kazane", options), lambda options: rig.corner_exit_gain("kazane", options),
    ):
        assert play(with_setup(ON, levels)) != play(ON)
    with pytest.raises(AssertionError):
        rig.Rig("kazane", with_setup(ON, levels), circle=rig.on_the_circle(rig.spec("kazane"), 30.0, 0.75))


# --- 段階の順 ---
def rising(values) -> bool:
    return all(a < b for a, b in zip(values, values[1:]))


def falling(values) -> bool:
    return all(a > b for a, b in zip(values, values[1:]))


@CARS
def test_setup_order_of_the_gear_ratio_from_acceleration_to_top_speed(car_id):
    reach = [rig.reach_in_six_seconds(car_id, level_setup("gear_ratio", level)) for level in FIVE]
    assert falling(reach), reach  # 実測の、隣との差は 0.15 m から
    top = [rig.flat_out(car_id, level_setup("gear_ratio", level))[1] for level in FIVE]
    assert rising(top[:3]) and min(top[3:]) > top[2], top  # 右の2段どうしは、空気抵抗で頭打ちになるので、順を問わない


@CARS
def test_setup_order_of_the_wing_from_straight_line_speed_to_downforce(car_id):
    force = [rig.downforce_at_150(car_id, level_setup("wing", level)) for level in FIVE]
    seconds = [rig.flat_out(car_id, level_setup("wing", level), 180.0)[0] for level in FIVE]
    assert rising(force) and rising(seconds) and seconds[4] < 30.0, (force, seconds)


@CARS
def test_setup_order_of_the_suspension_from_rough_to_smooth_roads(car_id):
    smooth = [rig.most_side_g(car_id, level_setup("suspension", level)) for level in FIVE]
    assert rising(smooth) and smooth[0] > 1.0, smooth  # 実測の最小は、ツバメの 1.05 g
    # 荒れた路面では、左端が、標準より大きい（右は、平滑路のグリップの分で、わずかに戻る。順は見ない）。
    assert rig.most_side_g(car_id, level_setup("suspension", 1), 0.5) > rig.most_side_g(car_id, STANDARD, 0.5)


@CARS
def test_setup_order_of_the_brake_balance_from_steady_to_short(car_id):
    distance = [rig.stop_from_100(car_id, with_setup(OFF, level_setup("brake_balance", level)), 1.0)[0] for level in FIVE]
    turn_in = [rig.turn_in_under_braking(car_id, level_setup("brake_balance", level)) for level in FIVE]
    assert falling(distance) and rising(turn_in), (distance, turn_in)


@CARS
def test_setup_order_of_the_traction_from_turning_in_to_driving_out(car_id):
    levels = [level_setup("traction", level) for level in FIVE]
    # アシストONの、全開の立ち上がりは、順に増える（同じ値は、時速0.1 kmまで許す。実測の、いちばん小さい差は、シロガネの段階2から3の、時速0.02 km）。
    assisted = [rig.corner_exit_gain(car_id, with_setup(ON, each))[0] for each in levels]
    assert all(b > a - 0.1 for a, b in zip(assisted, assisted[1:])) and assisted[4] > assisted[2] > assisted[0], assisted
    # OFF（車ごとの、一定の踏み量）では、逆の並びが、1段で時速0.5 km以内。右端が、左端と標準より速い（実測の、いちばん大きい下がりは、シロガネの段階2から3の、時速0.49 km。1から2は、0.40）。
    plain = [rig.corner_exit_gain(car_id, with_setup(OFF, each), rig.EXIT_PEDALS[car_id]) for each in levels]
    gains = [gain for gain, _ in plain]
    assert all(b >= a - 0.5 for a, b in zip(gains, gains[1:])) and gains[4] > max(gains[0], gains[2]), gains
    assert max(peak for _, peak in plain) < 20.0  # スピンしない踏み量（実測は 15.5度まで）
    # 曲がり始めは、左端が、標準と右端より、よく向きを変える。
    turned = [rig.turned_on_lift(car_id, each) for each in levels]
    assert turned[0] > max(turned[2], turned[4]), turned


@CARS
def test_setup_order_of_the_steering_from_mild_to_quick(car_id):
    for by_key in (False, True):
        for kmh in (60.0, 100.0, 140.0):
            ticks = [rig.ticks_to_the_lock(car_id, level_setup("steering", level), kmh, by_key) for level in (1, 2, 3)]
            assert falling(ticks), (by_key, kmh, ticks)


# --- 両端の車：必ず守る線。組と速さは、表で、いちばん悪かったもの ---
@CARS
def test_setup_edges_full_steer_and_full_throttle_stay_within_15_degrees(car_id):
    # 場面1と2。実測の最大は、サスペンション1、トラクション5の崩れやすい組の、シロガネ、時速135 kmの 5.9度。横滑り防止の始まり（7度）にも届かないこと：
    # 届くと、ほかの働きの崩れを、横滑り防止が隠し、舵いっぱいの全開のたびに、勝手に減速する車になる（標準の車の場面1、2と同じ見方）。
    begins = math.degrees(rig.params(ON).slide_from_rad)
    assert 5.0 < begins < 15.0
    for name in ("unstable_susp1_trac5", "unstable_susp1_trac1"):
        for kmh, by_key in ((50, False), (110, False), (135, False), (70, True)):
            run = rig.slide(car_id, kmh, with_setup(ON, UNSTABLE[name]), by_key, keys_only=by_key)
            assert run.peak < begins and run.turned > 60.0, (name, kmh, by_key, run)


@pytest.mark.parametrize("car_id", ["kazane", "shirogane"])
def test_setup_edges_steering_into_the_slide_without_the_assist_never_spins_the_car(car_id):
    # 場面3（アシストOFF。滑ってから0.25秒で、スティックで逆へ切る）。標準の車の線（30度と40度、2秒以内に戻る）は、両端では見ない：グリップを
    # 上げる前は、トラクション5のシロガネが、47.5度まで流れて、2.75秒で戻っていた（いまは、31.2度、0.83秒）。立ち上がり重視に振って、アシストを切った車の性格とみて、
    # スピンしないことだけを守る。
    for levels in (level_setup("traction", 5), UNSTABLE["unstable_susp1_trac5"], level_setup("gear_ratio", 1)):
        runs = {kmh: rig.slide(car_id, kmh, with_setup(OFF, levels), react=0.25) for kmh in (50, 60)}
        assert all(run.started and run.peak <= rig.SPIN_DEG and run.end < 3.0 for run in runs.values()), (levels, runs)


@CARS
def test_setup_edges_pull_away_on_the_gravel_within_8_seconds(car_id):
    # 場面10。実測の最長は、サスペンション5の、カザネの、舵を半分切った後退で 7.02秒（標準の車は 6.97秒）。
    for levels in (level_setup("gear_ratio", 1), level_setup("suspension", 5), UNSTABLE["unstable_susp5_trac5"]):
        for forward in (True, False):
            seconds, _ = rig.pull_away(car_id, rig.GRAVEL, 0.5, forward, with_setup(ON, levels))
            assert 1.0 < seconds <= 8.0, (levels, forward, seconds)


@CARS
@pytest.mark.parametrize("name", list(UNSTABLE))
def test_setup_edges_high_speed_braking_and_steering_never_spins_the_car(car_id, name):
    # 場面13〜16。実測の最大は、15（ブレーキ0.3、時速90 km）の 19.2度と、16（キー、時速190 km）の 16.7度。
    app = with_setup(APP, UNSTABLE[name])
    for number, word, play in rig.HARD_SCENES:
        kmh = 90 if number == 15 else 190
        run = play(car_id, kmh, None, app)
        assert run.peak <= rig.SPIN_DEG and run.turned > 5.0, (number, word, run)


@CARS
@pytest.mark.parametrize("name", list(UNSTABLE))
def test_setup_edges_the_same_scenes_slide_without_the_slide_help(car_id, name):
    # 場面が、ぬるくなっていない：2つの働き（前輪の制動を抜かない、横滑り防止）を切った値では、滑る。
    app, plain = with_setup(APP, UNSTABLE[name]), rig.without_slide_help(APP)
    assert rig.light_braking_and_steering(car_id, 190, values=plain, options=app).peak > rig.SPIN_DEG
    assert rig.one_rear_wheel_on_grass(car_id, 125, False, plain, app).peak > rig.SPIN_DEG
    # 場面13は、シロガネだけ、サスペンション5の組で、スピンまでは行かない（実測は 27度。線の15度は、大きく超える）。
    assert rig.braking_and_steering(car_id, 190, values=plain, options=app).peak > (25.0 if car_id == "shirogane" else rig.SPIN_DEG)
    # 場面16は、サスペンション1の2組がスピン、サスペンション5の2組は、実測の最小が 21度。
    assert rig.letting_the_brake_go(car_id, 190, values=plain, options=app).peak > (rig.SPIN_DEG if "susp1" in name else 20.0)


@CARS
def test_setup_edges_careless_random_driving_never_spins_a_car_with_random_levels(car_id):
    # 場面17を、セッティングも（別の乱数で）引いた組で。番号0〜99。表では400組でスピン0、最大 27.3度。
    runs = [rig.wild_with_setup(number) for number in range(CAR_IDS.index(car_id), 100, len(CAR_IDS))]
    assert len(runs) == 25 and {run.car_id for run in runs} == {car_id}
    assert [run for run in runs if run.peak > rig.SPIN_DEG] == [] and max(run.peak for run in runs) > rig.SEEN_DEG  # 滑った組もある


def test_setup_random_levels_are_drawn_apart_from_the_random_driving():
    # 段階を引いても、番号と操作の組の対応は、変わらない。6項目とも、全部の段階が出る。
    assert rig.wild(24, options=with_setup(APP, rig.random_setup(24))).log[0] == rig.wild(24).log[0]
    drawn = [rig.random_setup(number) for number in range(100)]
    assert [set(column) for column in zip(*drawn)] == [set(range(1, count + 1)) for count in LEVEL_COUNTS] and rig.random_setup(7) == drawn[7]


@pytest.mark.parametrize("options", [ON, OFF], ids=["assist_on", "assist_off"])
@CARS
def test_setup_edges_leave_the_gravel_and_the_wall_within_15_seconds(car_id, options):
    # グラベルの中央と、壁ぎわから（世界で回す）。サスペンション5とトラクション1の崩れやすい組。中央は、表で、この組がいちばん長い（6.4秒）。壁ぎわの、
    # いちばん長い所は、アシストOFFのツバメの、(1175, R, 270)（標準の車と、この組に効かない項目を振った組で 13.0秒、この組で 12.4秒）。
    given = with_setup(options, UNSTABLE["unstable_susp5_trac1"])
    for s, forward in ((200.0, True), (200.0, False), (584.0, False)):
        assert handling.escape(car_id, given, s, forward) <= 15.0, (s, forward)
    sim = Sim(0, game_data(), car_id, "akane_short", given)
    for place in ((1175.0, "R", 270), (1175.0, "R", 90), (290.0, "L", 90)):
        assert handling.out_of_the_gravel_with_the_keys(sim, handling.pose_at_the_wall(sim, *place)) <= 15.0, place


# --- ステアリング3（クイック） ---
def quick(options, name: str, level: int):
    """崩れやすい組 name の車に、STEER SPEED の段階 level を重ねた走らせ方。"""
    return rig.with_item(with_setup(options, UNSTABLE[name]), "steer_speed", level)


@CARS
def test_setup_quick_a_short_tap_of_a_key_stays_within_the_line_of_the_quick_steering(car_id):
    # 場面9の線（0.1秒で1.0 m、0.2秒で4.0 m）。標準の車は、いまも内（tests/test_control_scenes.py）。両端の車は、0.2秒の線だけ、5.0 m にする：横へ動く量は、
    # 舵の上限の式を通して、グリップに比例し、グリップを1.25倍に上げたため。STEER SPEED が既定の段階3。実測の最大は、シロガネの 0.79 m、4.69 m。
    assert input_reference.PRESET_DIGITAL[controls.ITEMS.index("steer_speed")] == 3
    for name in UNSTABLE:
        for ticks, most in ((6, 1.0), (12, 5.0)):
            assert 0.1 < rig.tap_at_180(car_id, ticks, quick(ON, name, 3))[0] <= most, (name, ticks)


@CARS
def test_setup_quick_with_the_fastest_steer_speed_is_still_a_car_to_drive(car_id):
    # STEER SPEED の段階5を重ねる。上の線を超えるので、別の線（2.0 m、9.4 m。グリップを上げる前の 1.6 m、7.5 m の、1.25倍）で見る。実測の最大は 1.72 m、8.16 m。
    name = "unstable_susp1_trac1"
    for ticks, most in ((6, 2.0), (12, 9.4)):
        moved, _, slip = rig.tap_at_180(car_id, ticks, quick(ON, name, 5))
        assert 0.1 < moved <= most and slip < 3.0, (ticks, moved, slip)
    # 場面1と2。実測の最大は、シロガネの、時速135 kmの 5.9度（いちばん悪い速さ。90、110、120では、4.9〜5.6度）。
    for kmh, by_key in ((70, True), (135, False)):
        assert rig.slide(car_id, kmh, quick(ON, "unstable_susp1_trac5", 5), by_key, keys_only=by_key).peak <= 15.0, (kmh, by_key)


@CARS
def test_setup_quick_the_counter_with_the_keys_is_not_worse_than_off_at_the_fastest_steer_speed(car_id):
    # 場面5（キー）。COUNTER の段階3と、OFF（段階1）を比べる。反応0.25秒と戻しの遅れ0.15秒の6組。全部の24組は表で、この組の4車種のスピンは、合わせて 2と52。
    groups = {level: rig.with_counter(quick(OFF, "unstable_susp1_trac5", 5), level) for level in (3, 1)}
    runs, plain = ([rig.slide(car_id, kmh, options, True, react, late, start) for react, late, start, kmh in rig.FEW_COUNTERS] for options in groups.values())
    live = [index for index in range(len(runs)) if runs[index].started or plain[index].started]
    assert len(live) >= 3 and any(runs[index].widened for index in live)
    assert sum(runs[index].spun for index in live) <= sum(plain[index].spun for index in live)
    for index in live:
        if not runs[index].spun and not plain[index].spun:
            assert runs[index].peak <= plain[index].peak + 3.0, (rig.FEW_COUNTERS[index], runs[index], plain[index])
    assert sum(runs[index].peak for index in live) < sum(plain[index].peak for index in live)  # 効いている


def test_setup_the_hand_written_table_covers_the_whole_table_of_the_data():
    # 上の表の数が、段階の値の並びの全部を見ている（鍵を足したのに、手で書いた数を足し忘れることを、拾う）。
    entry = copy.deepcopy(entry_of("kazane"))
    covered = {(group, key) for item in ITEMS for group, key in by_hand("kazane", item)}
    assert covered == {(group, target) for rows in setup.RULES.values() for _, group, targets, _ in rows for target in targets}
    assert {item: list(values) for item, values in entry["setup"].items()} == {item: [key for key, *_ in rows] for item, rows in setup.RULES.items()}
