"""車両モデル（cp_core.vehicle）のテスト。pyxel は読み込まない。

車の値は、実物の定義データ（clipping_point/data/cars.json の4台）を、アプリと同じ読み方で読んで作る。性質（静止、エネルギー、後退、AT、
設計の表との近さ）は、4台で見る。式が変わっていないことは、車の項目の固定の写し（tests/reference_cars.py。試作の3台と同じ値）を回した
数字で見る（STRAIGHT、TURBO_STRAIGHT、TURN_4WD、MIXED。実物の車の値を直しても、動かない）。挙動の場面と、グラベルからの脱出は tests/test_vehicle_handling.py。
測り方（0-100 km/h、最高速、制動距離、最大横加速度）は、設計時の試作（spikes/vehicle/common.py）の測り方を、そのまま写した。
試作のファイルは、読み込まない（spikes/ は、テストの外）。試作を、同じ値と同じ入力で回した値は、数字で写してある（STRAIGHT、TURBO_STRAIGHT、TURN_4WD）。
設計の表の値からの幅は、道具の値（tools/budgets.json の vehicle_ で始まる値）。
"""
import dataclasses
import functools
import math

import pytest

import reference_cars
from _common import load_budgets
from cp_app import data_files
from cp_core import vehicle
from cp_core.vehicle import DT, GRAVITY, REVERSE, SLOPE_MAX, Car, CarSpec

KMH = 3.6  # m/s を km/h にする
CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")  # 実物の車の id
# 実装設計の「車両モデル」の表の値。{車の id: (0-100 km/h の秒数, 最高速 km/h, 100-0 km/h の制動距離 m, 最大横加速度 g)}
DESIGN = {
    "kazane": (5.9, 213.0, 34.5, 1.13), "tsubame": (6.4, 225.0, 35.0, 1.11), "shirogane": (4.8, 256.0, 32.0, 1.19), "arashi": (5.3, 248.0, 33.0, 1.17),
}
NEAR = {"rel": 1e-9, "abs": 1e-9}  # 参照値との比べ方（数学関数の、最下位の桁の違いは通す。式の違いは通さない）


@functools.cache
def game_data():
    return data_files.load({}, None)


def car_entry(car_id: str = "kazane") -> dict:
    """実物の車の項目。引くたびに、新しい複製（テストの中で、書き換えてよい）。"""
    return game_data().entry("cars", car_id)


@functools.cache
def spec(car_id: str = "kazane") -> CarSpec:
    return vehicle.spec_from_entry(car_entry(car_id))


def new_car(speed: float = 0.0, heading: float = 0.0, car_id: str = "kazane") -> Car:
    car = Car(spec(car_id))
    car.reset(0.0, 0.0, heading, speed)
    return car


def reference_car(speed: float = 0.0) -> Car:
    """固定の写し（試作のカザネと同じ値）の車。"""
    car = Car(vehicle.spec_from_entry(reference_cars.KAZANE))
    car.reset(0.0, 0.0, 0.0, speed)
    return car


def energy(car: Car) -> float:
    """運動エネルギー（並進と、ヨーの回転。J）。"""
    return 0.5 * car.spec.mass * car.speed ** 2 + 0.5 * car.spec.yaw_inertia * car.yaw_rate ** 2


def lcg(seed: int):
    """整数の線形合同法。同じ種から、同じ列。"""
    value = seed
    while True:
        value = (value * 1103515245 + 12345) % 2147483648
        yield value


# --- 車の値 ---
def test_vehicle_spec_is_built_from_the_shipped_entry_and_cannot_be_changed():
    made = spec()
    assert type(made) is CarSpec and made.car_id == "kazane"
    assert made.mass == 960.0 and made.wheelbase == 2.27 and made.max_steer == 0.55
    assert made.cg_to_front + made.cg_to_rear == pytest.approx(made.wheelbase)
    assert 2.0 * (made.static_front + made.static_rear) == pytest.approx(made.mass * GRAVITY)  # 4輪の荷重の合計は、車の重さ
    assert made.n_gears == 5 and len(made.gear_total) == 7
    assert made.gear_total[1] == pytest.approx(3.136 * 4.3) and made.gear_total[REVERSE] == pytest.approx(-3.0 * 4.3)
    assert made.peak_slip == pytest.approx(math.radians(7.5)) and made.tan_peak_inv == pytest.approx(1.0 / math.tan(math.radians(7.5)))
    assert made.half_length == 2.1 and made.half_width == 0.85
    # トルクの表は、最高出力が power_ps になる倍率を掛けてある。
    power = max(torque * index * made.torque_step * 2.0 * math.pi / 60.0 for index, torque in enumerate(made.torque_table))
    assert power / vehicle.PS_TO_W == pytest.approx(145.0) and made.power_w == pytest.approx(power)
    # 目標速度の計算（cp_core/ideal_line.py）だけが使う値。
    assert (made.pace_lateral_g, made.pace_brake_g, made.pace_traction_g) == (1.134, 1.15, 0.625)
    assert made.shift_ticks == 13 and made.boost_base == 1.0 and made.bump_loss == 0.2
    assert made.shift_cue_rpm == pytest.approx(0.93 * made.shift_up_rpm) == pytest.approx(6510.0)  # 上げ時の合図（表示用）
    with pytest.raises(AttributeError):
        made.mass = 1.0
    with pytest.raises(TypeError):
        Car(car_entry())  # 項目そのものは受けない（車の値にしてから渡す）


def test_vehicle_two_cars_from_the_same_spec_do_not_share_state():
    a, b = new_car(), new_car()
    for _ in range(60):
        a.step(0.1, 1.0, 0.0, 1.0)
    assert b.state() == new_car().state() and a.state() != b.state()
    assert a.wheel_load is not b.wheel_load


# --- 設計の表の値の近くにあること（試作の測り方） ---
class IdealThrottle:
    """駆動輪の前後の使用率が、目標を超えないように、アクセルを戻す運転（試作の TCS）。"""

    def __init__(self, target: float = 0.97) -> None:
        self.cap, self.target = 1.0, target

    def __call__(self, car: Car, want: float = 1.0) -> float:
        self.cap = max(0.05, self.cap * self.target / car.drive_util) if car.drive_util > self.target else min(1.0, self.cap + 0.04)
        return min(want, self.cap)


class IdealBrake:
    """制動の使用率が、目標を超えないように、ブレーキを戻す運転（試作の ABS）。"""

    def __init__(self, target: float = 0.97) -> None:
        self.cap, self.target = 1.0, target

    def __call__(self, car: Car, want: float = 1.0) -> float:
        self.cap = max(0.05, self.cap * self.target / car.brake_util) if car.brake_util > self.target else min(1.0, self.cap + 0.04)
        return min(want, self.cap)


def accel_run(car_id: str, seconds: float = 60.0) -> tuple:
    """止まった状態から、舵0で全開（駆動輪が空転しない運転）。返すのは (0-100 km/hの秒数, 最後の速さ km/h, 最後のギア)。"""
    car, driver = new_car(car_id=car_id), IdealThrottle()
    throttle, reached = 1.0, None
    for tick in range(int(seconds / DT)):
        car.step(0.0, throttle, 0.0, 1.0)
        throttle = driver(car)
        if reached is None and car.speed * KMH >= 100.0:
            reached = (tick + 1) * DT
    return reached, car.speed * KMH, car.gear


def brake_run(car_id: str, from_kmh: float = 100.0) -> float:
    """決めた速さから、舵0で、ロックしない全制動。返すのは、止まるまでの距離（m）。"""
    car, driver = new_car(from_kmh / KMH, car_id=car_id), IdealBrake()
    for _ in range(30):
        car.step(0.0, 0.3, 0.0, 1.0)  # 荷重を落ち着かせる
    car.relocate(car.x, car.z, from_kmh / KMH, 0.0)
    start, brake, ticks = car.x, 1.0, 0
    while car.speed > 0.01 and ticks < 3000:
        car.step(0.0, 0.0, brake, 1.0)
        brake = driver(car)
        ticks += 1
    assert ticks < 3000, "止まらない"
    return car.x - start


def circle_ramp(car_id: str, radius: float, v0: float, v1: float, rate: float = 0.25) -> tuple:
    """中心 (0, radius) の左回りの円に沿って走らせ、速さを少しずつ上げる。返すのは (保てた横加速度の最大 g, 外れた時の速さ m/s)。"""
    car = new_car(v0, car_id=car_id)
    wheelbase = car.spec.wheelbase
    target, best, steer_trim, throttle_trim, window, limiter, lost = v0, 0.0, 0.0, 0.0, [], IdealThrottle(), None
    for tick in range(int((v1 - v0) / rate / DT) + 600):
        dx, dz = car.x, car.z - radius
        rho = math.hypot(dx, dz)
        error = rho - radius
        error_rate = (car.wvx * dx + car.wvz * dz) / rho
        v = max(car.speed, 5.0)
        kp, kd = 4.0 * wheelbase / (v * v), 3.6 * wheelbase / (v * v)
        steer_trim = max(-0.3, min(0.3, steer_trim + 0.8 * kp * error * DT))
        throttle_trim = max(-0.5, min(1.0, throttle_trim + (target - car.speed) * 0.3 * DT))
        throttle = limiter(car, max(0.0, min(1.0, 0.6 * (target - car.speed) + throttle_trim)))
        car.step(wheelbase / radius + kp * error + kd * error_rate + steer_trim, throttle, 0.0, 1.0)
        if tick > 240:
            target = min(v1, target + rate * DT)
        window.append(car.speed ** 2 / math.hypot(car.x, car.z - radius) / GRAVITY)
        if len(window) > 30:
            window.pop(0)
        if abs(error) < 1.0 and len(window) == 30:
            best = max(best, sum(window) / 30.0)
        if abs(error) > 2.5 or abs(car.body_slip) > 0.6:
            lost = car.speed
            break
    return best, lost


def test_vehicle_the_four_shipped_cars_are_the_ones_of_the_design_table():
    assert game_data().ids("cars") == CAR_IDS == tuple(DESIGN)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_acceleration_and_top_speed_are_near_the_design_table(car_id):
    budgets = load_budgets()
    reached, top_kmh, gear = accel_run(car_id)
    assert reached is not None and abs(reached - DESIGN[car_id][0]) <= budgets["vehicle_accel_0_100_tolerance_s"], reached
    assert abs(top_kmh - DESIGN[car_id][1]) <= budgets["vehicle_top_speed_tolerance_kmh"], top_kmh
    assert gear == 5  # 最高速は、いちばん上のギアで出る


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_braking_distance_is_near_the_design_table(car_id):
    distance = brake_run(car_id)
    assert abs(distance - DESIGN[car_id][2]) <= load_budgets()["vehicle_brake_100_0_tolerance_m"], distance


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_maximum_lateral_acceleration_is_near_the_design_table_and_the_pace_of_the_car(car_id):
    best, lost = circle_ramp(car_id, 30.0, 8.0, 22.0)
    tolerance = load_budgets()["vehicle_lateral_g_tolerance"]
    assert abs(best - DESIGN[car_id][3]) <= tolerance, best
    assert abs(best - spec(car_id).pace_lateral_g) <= tolerance, best  # 目標速度の計算が使う横の限界は、測った値を置いてある
    assert lost is not None and lost < 22.0  # 限界を超えた所で、円から外れる（限界が無いまま、最後まで回らない）


# --- 数字で固定した参照値 ---
# 舵0・アクセル全開の直進。試作（spikes/vehicle/vehicle.py）を、同じ値（カザネ RS の標準）と同じ入力で回した値
# （段0 区切り9。3,600 tickまで、状態の全部の値の差が0.0だった）。{tick: (x, 世界座標の速度のx成分, ギア, 回転数)}
STRAIGHT = {
    60: (2.430524031351723, 4.93419159383034, 1, 4499.999987906731),
    300: (59.78122771728876, 22.657800149063462, 2, 5993.383986067143),
    600: (207.88414594993245, 35.725718165755744, 3, 6703.375557127502),
    900: (405.9870966474634, 43.35776697198185, 4, 6127.358210762815),
}
# ターボの車の、同じ直進。試作のシロガネ（spikes/vehicle/vehicle.py の "shirogane"）を回した値（段1 区切り2。1,800 tickまで、位置、速度、
# 回転数、過給の差が0.0だった）。{tick: (x, 世界座標の速度のx成分, ギア, 回転数, 過給)}。固定の写しのシロガネで回す（turbo_reference_car）。
TURBO_STRAIGHT = {
    60: (2.4821748089641877, 4.896062156360881, 1, 4499.999987906731, 0.8421799028011528),
    300: (58.322413758193065, 22.85917278272175, 2, 5375.836365633418, 0.9298539658811537),
    600: (218.117831679718, 39.67825656735141, 3, 6370.147184847848, 0.9991082987430125),
    900: (442.1665780842133, 49.58645925317268, 4, 6127.103857370972, 0.9992394704687965),
}
# 舵とペダルを変える走り。この実装を、固定の写しの車で回した値（試作から変えた所が効く入力なので、試作とは比べない）。
# 始まりは、向き0、毎秒25 m。(x, z, 向き, 速さ, ヨーレート, ギア, 回転数)
# 段1 区切り2で、1度置き直した：アクセルを離している間も、デフの左右の移しを働かせる式に直したため（速い外側の輪を遅らせるので、曲がり込みが
# 減る）。アクセルを踏んでいる1つ目の区間は、前と同じ値。2つ目と3つ目が動いた（前は、3つ目の終わりで、ヨーレートが0.715、滑り角が24度のスピンの途中だった）。
MIXED = (
    ((0.03, 0.5, 0.0, 1.0), 120, (49.82685779193432, 11.351174038341627, 0.5025555253744877, 26.5441555970166, 0.26126841112666954, 3, 4989.044347950786)),
    # 段1の依頼（コースアウトの慣性）で、2つ目から後を置き直した：深くロックした輪の力を、滑っている向きの逆へ働かせる式に直したため（動いたのは、最大で約0.01%）。
    ((0.05, 0.0, 0.6, 1.0), 60, (69.05822944590575, 23.18337751879921, 0.7204544507066848, 18.628597111839746, 0.3382546713588383, 2, 4934.296915074324)),
    ((-0.02, 0.0, 0.0, 0.55), 60, (82.03993309955843, 35.78661027107489, 0.8729097421429496, 17.64539867696572, -0.08756993907012747, 2, 4729.19295057785)),
    # 段1 区切り2で足した：舵を大きく切って全開。後輪が空転し、4輪とも横の限界を超える（前は、3つ目の区間のスピンが、限界を超えた所の式を通っていた）。
    ((0.35, 1.0, 0.0, 1.0), 70, (92.19375756791428, 54.2312786120887, 1.6679107682751018, 18.060656180677967, 0.9762624174121131, 2, 4556.270780984246)),
)


def test_vehicle_straight_line_at_full_throttle_matches_the_spike():
    car = reference_car()
    for tick in range(1, 901):
        car.step(0.0, 1.0, 0.0, 1.0)
        if tick in STRAIGHT:
            x, wvx, gear, rpm = STRAIGHT[tick]
            assert car.x == pytest.approx(x, **NEAR) and car.wvx == pytest.approx(wvx, **NEAR), tick
            assert car.gear == gear and car.rpm == pytest.approx(rpm, **NEAR), tick


def turbo_reference_car() -> Car:
    """固定の写しの、試作のシロガネと同じ値の車（実物の車の値を直しても、動かない）。"""
    return Car(vehicle.spec_from_entry(reference_cars.SHIROGANE))


def test_vehicle_straight_line_of_a_turbo_car_matches_the_spike():
    car = turbo_reference_car()
    for tick in range(1, 901):
        car.step(0.0, 1.0, 0.0, 1.0)
        if tick in TURBO_STRAIGHT:
            x, wvx, gear, rpm, boost = TURBO_STRAIGHT[tick]
            assert (car.x, car.wvx, car.rpm, car.boost) == pytest.approx((x, wvx, rpm, boost), **NEAR) and car.gear == gear, tick


def test_vehicle_mixed_inputs_match_the_recorded_values():
    car = reference_car(25.0)
    assert car.gear == 3  # ATは、置いた速さに合うギアを選ぶ
    for inputs, ticks, want in MIXED:
        for _ in range(ticks):
            car.step(*inputs)
        got = (car.x, car.z, car.heading, car.speed, car.yaw_rate, car.gear, car.rpm)
        assert got == pytest.approx(want, **NEAR), inputs


# 出す量（段1の操作補正とアシストが使う）。MIXED の各区間の終わりの値。この実装を回した値（式は、試作と読み比べて同じ。段0 区切り9。
# 2つ目から後は、MIXED と同じ理由で、段1 区切り2と、段1の依頼で置き直した）。
# (車体の滑り角, 前軸の滑り, 後軸の滑り, ヨーレートの目標, ヨーレートの差, 限界か, 駆動の使用率（軸）, 制動の使用率,
#  輪ごとの荷重, 輪ごとの前後の使用率, 輪ごとの横の使用率)。輪の並びは WHEELS（左前、右前、左後、右後）。
MIXED_OUTPUTS = (
    (
        -0.027668332128876892, -0.046721514532906495, -0.03905488094295756, 0.3506695504469758, -0.08940113932030624, False,
        0.28508143579073636, 0.0,
        (1219.2813381672097, 3466.4681973423585, 1432.9168648261254, 3425.7052116418226),
        (0.0, 0.0, 0.609091458726957, 0.13061858675659854),
        (-0.3558676452739465, -0.3540902098382885, -0.2987479710215624, -0.2945991793915783),
    ),
    (
        -0.06533215508012934, -0.09515443172832012, -0.08627680250016966, 0.40944614799114815, -0.07119147663230985, True,
        0.0, 1.0943954530657949,
        (2357.7954109227203, 3968.6242315321515, 862.8048209761017, 2291.275661893899),
        (-1.0943954530657949, -0.7227070434394396, -1.0003897911100554, -0.41165454581886224),
        (-0.7244619279632593, -0.7157038953864302, -0.6588854399963608, -0.6421649011534195),
    ),
    (
        -0.011997589987719952, 0.0024831471093379634, -0.006252279466175379, -0.15545487871145877, 0.0678849396413313, False,
        0.0, 0.39111000376503646,
        (2163.713552606565, 2816.8400250585846, 1956.97306459238, 2536.1606911064355),
        (0.0, 0.0, -0.39111000376503646, -0.06333836884339632),
        (0.013883685751591223, 0.012932898624729286, -0.05496074709144614, -0.05533941041415407),
    ),
    (
        -0.3824163422278935, -0.6754159864120367, -0.4390894366542797, 0.5431696335870201, 0.433092783825093, True,
        0.9333112042274802, 0.0,
        (1189.3556321514543, 3420.395765195837, 1444.0832003723244, 3422.552752317343),
        (0.0, 0.0, 1.4825386448523397, 0.4376059564671299),
        (-6.183570957595641, -5.87888331177266, -3.6700554938208696, -3.380376111728688),
    ),
)


def test_vehicle_output_quantities_match_the_recorded_values():
    # 出す量は、世界の要約にも、状態の比べ（state()）にも入らない。式を取り違えても、ほかの確かめは通るので、ここで値を固定する。
    car = reference_car(25.0)
    assert len(MIXED_OUTPUTS) == len(MIXED)
    for (inputs, ticks, _), want in zip(MIXED, MIXED_OUTPUTS):
        for _ in range(ticks):
            car.step(*inputs)
        body_slip, slip_front, slip_rear, yaw_ref, yaw_err, on_limit, drive_axle, brake_util, loads, utils, sides = want
        got = (car.body_slip, car.slip_front, car.slip_rear, car.yaw_ref, car.yaw_err, car.drive_util_axle, car.brake_util)
        assert got == pytest.approx((body_slip, slip_front, slip_rear, yaw_ref, yaw_err, drive_axle, brake_util), **NEAR), inputs
        assert car.on_limit is on_limit, inputs
        assert tuple(car.wheel_load) == pytest.approx(loads, **NEAR), inputs
        assert tuple(car.wheel_util) == pytest.approx(utils, **NEAR), inputs
        assert tuple(car.wheel_sy) == pytest.approx(sides, **NEAR), inputs


def test_vehicle_output_quantities_have_the_signs_of_the_turn():
    # 左へ切った定常旋回（限界の内）。ヨーレートと、その目標は正（左回り）。荷重は、外側（右）の輪が大きい。
    # 横の使用率と、前後の軸の滑りは、4輪とも負で、大きさは1（限界）の内。ヨーレートの差は、実際 − 目標。
    left, right = new_car(20.0), new_car(20.0)
    for _ in range(180):
        left.step(0.04, 0.3, 0.0, 1.0)
        right.step(-0.04, 0.3, 0.0, 1.0)
    assert left.yaw_rate > 0.2 and left.yaw_ref > 0.2 and not left.on_limit
    front_left, front_right, rear_left, rear_right = left.wheel_load
    assert front_right > front_left + 1000.0 and rear_right > rear_left + 1000.0
    assert all(-1.0 < value < -0.1 for value in left.wheel_sy)
    assert left.slip_front < 0.0 and left.slip_rear < 0.0 and left.body_slip < 0.0
    assert left.yaw_err == pytest.approx(left.yaw_rate - left.yaw_ref, abs=1e-12) and left.yaw_err < 0.0  # 目標より回らない（アンダーステア）
    # 右へ切ると、符号が全部逆で、左右の輪が入れ替わる。
    assert (right.yaw_rate, right.yaw_ref, right.yaw_err) == pytest.approx((-left.yaw_rate, -left.yaw_ref, -left.yaw_err), **NEAR)
    assert (right.slip_front, right.slip_rear, right.body_slip) == pytest.approx((-left.slip_front, -left.slip_rear, -left.body_slip), **NEAR)
    assert tuple(right.wheel_load) == pytest.approx((front_right, front_left, rear_right, rear_left), **NEAR)
    left_sides = left.wheel_sy
    assert tuple(right.wheel_sy) == pytest.approx((-left_sides[1], -left_sides[0], -left_sides[3], -left_sides[2]), **NEAR)


# 前輪も駆動する車（4WD）の、舵つきの走り。固定の写しのアラシ（試作と同じ値）で、毎秒15 mから。前軸のデフと、空転の振り分けを、数字で固定する
# （ほかの参照値は、どれも後輪駆動の車）。踏んでいる3つの区間は、試作を回した値と同じ（差は最大4.5e-12。試作は舵の速さを制限するので、区間の頭で、
# 実舵角を指令の値に置いて比べた。段1 区切り2）。離す4つ目の区間は、試作とエンジンブレーキの形が違うので、この実装の値。
# (入力, tick数, (x, z, 向き, 速さ, ヨーレート, ギア, 回転数, 過給), 駆動の使用率（軸）, 駆動の使用率（輪）, 輪ごとの前後の使用率, 輪ごとの横の使用率)
TURN_4WD = (
    ((0.1, 1.0, 0.0, 1.0), 60, (16.23553806032925, 3.403799402207647, 0.40246773471002734, 18.6046827479279, 0.3453857870592403, 2, 5499.9999950830315, 0.7895546299395803),
     0.6506129666116195, 1.091080977300598, (1.0484596359845602, 0.1900747653282672, 1.091080977300598, 0.3588902566199516), (-0.7096109705295883, -0.7110679234186841, -0.3085757944598108, -0.30000770283293815)),
    ((0.3, 1.0, 0.0, 1.0), 60, (33.36547239777178, 14.108473967600673, 0.7246898305176402, 21.93458092242261, 0.29858456591255805, 2, 5819.162457407835, 0.9557127462201329),
     0.6975253775621116, 1.1432654445692823, (1.0265198481135356, 0.20142053832611254, 1.1432654445692823, 0.37690736466771324), (-2.3729675792965486, -2.3724909153585005, -0.28444201660263074, -0.2786342839323535)),
    ((-0.15, 1.0, 0.0, 1.0), 60, (53.4216444627949, 27.061709812553726, 0.40942542041793784, 25.69055108298669, -0.16325715397660887, 2, 6819.187861890881, 0.9906799524893365),
     0.5964149618913095, 1.0211970462429072, (0.1706613653909373, 1.0004306406630754, 0.3619498845802316, 1.0211970462429072), (1.2864434225702688, 1.2877727156373653, 0.25474597732736576, 0.25718509260632455)),
    ((0.12, 0.0, 0.0, 1.0), 40, (67.73149097775926, 35.42992473731381, 0.7895825784683991, 24.014678388836494, 0.6744145474598633, 2, 6433.058761326791, 0.1006908543125683),
     0.0, 0.0, (-0.05863492620823224, -0.06985421955559185, -0.22114197464069127, -0.15392800509010085), (-1.7701626028499566, -1.733926694805953, -1.3828317189769546, -1.3249170103734031)),
)


def test_vehicle_turning_four_wheel_drive_car_matches_the_spike_and_the_recorded_values():
    car = Car(vehicle.spec_from_entry(reference_cars.ARASHI))
    car.reset(0.0, 0.0, 0.0, 15.0)
    for inputs, ticks, state, axle, wheel, utils, slips in TURN_4WD:
        for _ in range(ticks):
            car.step(*inputs)
        assert (car.x, car.z, car.heading, car.speed, car.yaw_rate, car.gear, car.rpm, car.boost) == pytest.approx(state, **NEAR), inputs
        assert (car.drive_util_axle, car.drive_util) == pytest.approx((axle, wheel), **NEAR), inputs
        assert (*car.wheel_util, *car.wheel_sy) == pytest.approx((*utils, *slips), **NEAR), inputs


def test_vehicle_same_inputs_give_the_same_state():
    a, b = new_car(20.0, 0.4), new_car(20.0, 0.4)
    numbers = lcg(7)
    for _ in range(600):
        steer, throttle, brake = (next(numbers) % 1101 - 550) / 1000.0, next(numbers) % 3 / 2.0, next(numbers) % 2 * 0.5
        a.step(steer, throttle, brake, 1.0)
        b.step(steer, throttle, brake, 1.0)
        assert a.state() == b.state()
    assert a.wheel_util == b.wheel_util and a.wheel_sy == b.wheel_sy and a.yaw_err == b.yaw_err


# --- 止まること（4台） ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_stays_exactly_at_rest_while_the_wheel_is_turned_and_the_brake_is_pumped(car_id):
    car = Car(spec(car_id))
    car.reset(3.0, -2.0, 0.7)
    for tick in range(300):
        car.step(0.5 * math.sin(tick * 0.2), 0.0, 1.0 if tick // 30 % 2 else 0.0, 1.0)
        assert (car.x, car.z, car.heading, car.speed, car.yaw_rate) == (3.0, -2.0, 0.7, 0.0, 0.0), tick


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_full_braking_stops_without_rolling_back(car_id):
    car = new_car(60.0 / KMH, car_id=car_id)
    stopped_at, lowest = None, 0.0
    for tick in range(1, 601):
        car.step(0.2, 0.0, 1.0, 1.0)
        lowest = min(lowest, car.vx)
        if stopped_at is None and car.speed == 0.0 and car.yaw_rate == 0.0:
            stopped_at = tick
    assert stopped_at is not None and stopped_at * DT < 2.5  # 試作では1.8〜1.9秒
    assert lowest > -1e-3  # 行き過ぎて、後ろへ動かない
    assert car.speed == 0.0 and car.yaw_rate == 0.0 and car.vx == 0.0  # 止まった後は、ちょうど0のまま


def yaw_flip_ratio(rates: list) -> float:
    """ヨーレートの、増える・減るが、tickごとに入れ替わる割合（0〜1）。1に近いほど、毎tick反転している。"""
    steps = [b - a for a, b in zip(rates, rates[1:]) if abs(b - a) > 1e-9]
    if len(steps) < 3:
        return 0.0
    return sum(1 for a, b in zip(steps, steps[1:]) if a * b < 0.0) / (len(steps) - 1)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_coasting_with_full_lock_comes_to_rest_without_the_yaw_rate_flipping(car_id):
    # 止める力の頭打ちの確かめ。外すと、極低速で、ヨーレートが毎tick反転して、静止しない（試作の実測）。
    car = new_car(5.0, car_id=car_id)
    rates, rest_tick = [], None
    for tick in range(1, 60 * 30 + 1):
        car.step(0.5, 0.0, 0.0, 1.0)
        if 0.05 < car.speed < 3.0:
            rates.append(car.yaw_rate)
        if car.speed == 0.0 and car.yaw_rate == 0.0:
            rest_tick = tick
            break
    assert rest_tick is not None and rest_tick * DT < 20.0  # 試作では9〜12秒
    assert len(rates) > 100 and yaw_flip_ratio(rates) < 0.05


# 舵いっぱいで全開にした5秒後の、ヨーレートの下限（rad/s）。アラシ（4WD）だけは、回らずに大きく膨らみ、速く走る（毎秒17 m）ので、小さい。
@pytest.mark.parametrize("car_id, turning", [("kazane", 0.5), ("tsubame", 0.5), ("shirogane", 0.5), ("arashi", 0.35)])
def test_vehicle_spinning_with_full_throttle_then_letting_go_never_gains_energy_and_stops(car_id, turning):
    car = new_car(car_id=car_id)
    for _ in range(300):
        car.step(0.5, 1.0, 0.0, 1.0)  # 舵いっぱいで全開を5秒
    assert car.speed > 3.0 and abs(car.yaw_rate) > turning
    before, rest_tick = energy(car), None
    for tick in range(1, 60 * 40 + 1):
        car.step(0.0, 0.0, 0.0, 1.0)
        now = energy(car)
        assert now <= before + 1e-6, tick
        before = now
        if car.speed == 0.0 and car.yaw_rate == 0.0:
            rest_tick = tick
            break
    assert rest_tick is not None
    assert math.isfinite(car.x + car.z + car.heading)


# --- アクセルを離している間、平地で、運動エネルギーが増えない（4台） ---
def place(start: str, car_id: str) -> Car:
    """前向き、後ろ向き、横向きに動いている車（どれも、前進のギア）。"""
    car = Car(spec(car_id))
    if start == "forward":
        car.reset(0.0, 0.0, 0.3, 30.0)
    elif start == "backward":
        car.reset(0.0, 0.0, 0.3, -15.0)
    else:
        car.reset(0.0, 0.0, 0.0)
        car.relocate(0.0, 0.0, 0.0, 20.0)  # 向きは +x、動きは +z（真横）
    return car


@pytest.mark.parametrize("car_id", CAR_IDS)
@pytest.mark.parametrize("start", ["forward", "backward", "sideways"])
@pytest.mark.parametrize("with_brake", [False, True])
@pytest.mark.parametrize("seed, hold", [(1, 1), (2, 7), (3, 20)])
def test_vehicle_energy_never_rises_while_the_throttle_is_released(start, with_brake, seed, hold, car_id):
    # 舵（とブレーキ）を、整数の線形合同法で作って、hold tickごとに変える。ブレーキを踏まない組は、エンジンブレーキ（デフの左右の移しも働く）と
    # 抵抗だけで減る。
    car, numbers = place(start, car_id), lcg(seed)
    assert car.gear >= 1
    began = before = energy(car)
    steer = brake = 0.0
    for tick in range(1200):
        if tick % hold == 0:
            steer = (next(numbers) % 1101 - 550) / 1000.0
            brake = next(numbers) % 3 * 0.5 if with_brake else 0.0
        car.step(steer, 0.0, brake, 1.0)
        now = energy(car)
        assert now <= before + 1e-6, (tick, steer, brake)
        before = now
    assert before < 0.5 * began  # 20秒で、半分より減っている（何も起きていない走りで、通らない）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_energy_never_rises_on_mixed_surfaces_either(car_id):
    # 輪ごとに違う路面（左が芝とグラベル、右が舗装と縁石）で、路面の抵抗と荒れがあっても、平らなら、エネルギーは増えない。
    ground = {"wheel_mu": (0.55, 1.0, 0.45, 0.92), "wheel_bump": (0.3, 0.0, 0.5, 0.5), "roll_extra": 0.05, "rear_brake_scale": 0.3}
    car, numbers = place("forward", car_id), lcg(5)
    before = energy(car)
    steer = brake = 0.0
    for tick in range(900):
        if tick % 10 == 0:
            steer, brake = (next(numbers) % 1101 - 550) / 1000.0, next(numbers) % 3 * 0.5
        car.step(steer, 0.0, brake, 0.73, **ground)
        now = energy(car)
        assert now <= before + 1e-6, (tick, steer, brake)
        before = now
    assert car.speed == 0.0


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_rolling_backwards_in_a_forward_gear_slows_down(car_id):
    # 試作の形（エンジンブレーキが、負の駆動力）では、前進のギアのまま後ろ向きに動くと、車が後ろ向きに加速した
    # （毎秒8 mから、16秒で毎秒17〜20 m）。エンジンブレーキは、車輪の進む向きに逆らう。
    car = new_car(-8.0, car_id=car_id)
    assert car.gear == 1 and car.vx == -8.0
    fastest = car.speed
    for _ in range(16 * 60):
        car.step(0.0, 0.0, 0.0, 1.0)
        assert car.speed <= fastest + 1e-9
        fastest = car.speed
    assert car.speed < 4.0 and car.vx <= 0.0


def test_vehicle_engine_braking_goes_to_the_driven_wheels_as_a_braking_demand():
    car = new_car(100.0 / KMH)
    car.step(0.0, 0.0, 0.0, 1.0)
    # 後輪駆動。アクセルを離すと、駆動力は0で、エンジンブレーキが、後輪の制動の使用率（負）に出る。前輪には出ない。
    assert car.drive_force == 0.0 and car.engine_brake_force > 100.0
    assert car.wheel_util[0] == car.wheel_util[1] == 0.0 and car.wheel_util[2] < -0.01 and car.wheel_util[3] < -0.01
    assert car.ax < 0.0
    coasting = car.ax
    car.step(0.0, 1.0, 0.0, 1.0)
    assert car.drive_force > 0.0 and car.engine_brake_force == 0.0 and car.ax > coasting


def without_the_coasting_extra(car_id: str, speed: float) -> Car:
    """実物の車から、惰行の上乗せだけを抜いた車。"""
    car = Car(dataclasses.replace(spec(car_id), coast_brake=0.0))
    car.reset(0.0, 0.0, 0.0, speed)
    return car


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_letting_go_of_both_pedals_doubles_the_engine_braking(car_id):
    # 人の試走のご意見（アクセルオフのエンジンブレーキを、もう少し効かせる）。離したときの、エンジンブレーキの分が、上乗せの無い車の、ちょうど2倍。
    # ただし、足す分は、車の重さの0.05倍まで（低いギアで、曲がりながら離したときに、後ろが流れない。test_vehicle_handling.py の b3）。
    most, capped = 0.05 * GRAVITY * spec(car_id).mass, set()
    for gear, kmh in ((1, 40.0), (2, 60.0), (2, 80.0), (3, 100.0), (4, 140.0), (5, 180.0)):
        car, plain = new_car(kmh / KMH, car_id=car_id), without_the_coasting_extra(car_id, kmh / KMH)
        for each in (car, plain):
            each.gear = gear
            each.step(0.0, 0.0, 0.0, 1.0)
        assert car.gear == plain.gear == gear and car.engine_brake_force == pytest.approx(plain.engine_brake_force + min(plain.engine_brake_force, most), rel=1e-9), gear
        capped.add(plain.engine_brake_force > most)
    assert capped == {True, False}  # 上限に届く所と、届かない所（ちょうど2倍）を、どちらも見ている
    # 時速100 kmから70 kmまで。実測は 7.0〜8.6秒（上乗せの無い車は 10.6〜12.8秒）。空気抵抗と転がり抵抗だけなら、23秒より長い。
    seconds = []
    for each in (new_car(100.0 / KMH, car_id=car_id), without_the_coasting_extra(car_id, 100.0 / KMH)):
        ticks = 0
        while each.speed > 70.0 / KMH:
            each.step(0.0, 0.0, 0.0, 1.0)
            ticks += 1
        seconds.append(ticks * DT)
    assert 6.0 < seconds[0] < 9.5 and seconds[0] < 0.75 * seconds[1], seconds


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_the_coasting_extra_fades_with_either_pedal_and_is_gone_at_three_tenths(car_id):
    # 上乗せは、アクセルかブレーキを、0.3まで踏むと消える。そこから先は、上乗せの無い車と、1ビットも違わない（制動しながらの挙動と、立ち上がりを変えない）。
    def extra(throttle: float, brake: float) -> float:
        car, plain = new_car(100.0 / KMH, car_id=car_id), without_the_coasting_extra(car_id, 100.0 / KMH)
        for each in (car, plain):
            each.step(0.0, throttle, brake, 1.0)
        if car.state() == plain.state():
            return 0.0
        return car.engine_brake_force - plain.engine_brake_force

    full = extra(0.0, 0.0)
    assert full > 100.0
    for brake, share in ((0.075, 0.75), (0.15, 0.5), (0.27, 0.1), (0.3, 0.0), (0.31, 0.0), (1.0, 0.0)):
        assert extra(0.0, brake) == pytest.approx(share * full, rel=1e-6), brake
    assert extra(0.03, 0.15) == pytest.approx(0.9 * 0.5 * full, rel=1e-6)  # 両方を踏むと、掛け合わせて消える
    assert extra(0.3, 0.0) == extra(0.5, 0.0) == extra(1.0, 0.0) == 0.0
    # ペダルの途中に、踏むほど遅くならない所や、踏むほど進まなくなる所が、できていない。
    def pull(throttle: float, brake: float) -> float:
        car = new_car(100.0 / KMH, car_id=car_id)
        car.step(0.0, throttle, brake, 1.0)
        return car.ax

    by_brake, by_throttle = [pull(0.0, step * 0.02) for step in range(26)], [pull(step * 0.02, 0.0) for step in range(26)]
    assert all(after < before for before, after in zip(by_brake, by_brake[1:])) and all(after > before for before, after in zip(by_throttle, by_throttle[1:]))


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_the_given_coast_share_wins_over_the_pedals(car_id):
    # 操作補正が渡す割合（coast）が、そのまま効く。車が、ペダルの量から決め直すと、アシストがアクセルかブレーキを絞ったときと、曲がり込みで、上乗せが戻る。
    def braking(throttle: float, brake: float, **given) -> float:
        car = new_car(100.0 / KMH, car_id=car_id)
        car.step(0.0, throttle, brake, 1.0, **given)
        return car.engine_brake_force

    for throttle, brake in ((0.0, 0.0), (0.0, 1.0), (0.01, 0.2)):  # 離し切り、上乗せが消える深さのブレーキ、途中
        none = braking(throttle, brake, coast=0.0)
        extra = braking(throttle, brake, coast=1.0) - none
        assert none > 0.0 and extra > 100.0 and braking(throttle, brake, coast=0.5) == pytest.approx(none + 0.5 * extra, rel=1e-9), (throttle, brake)
    assert braking(0.0, 0.0) == braking(0.0, 0.0, coast=1.0) and braking(0.0, 1.0) == braking(0.0, 1.0, coast=0.0)  # 渡さなければ、ペダルから決める


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_differential_slows_the_outer_driven_wheel_while_engine_braking(car_id):
    # アクセルを離して曲がっている間も、デフは、速い輪（外側）から、遅い輪（内側）へ力を渡す。エンジンブレーキだけなら、左右の輪への要求は同じで、
    # 引く力（使用率 × 荷重）も、ほぼ同じ（外側が1.1〜1.2倍）。移しが働くと、外側のほうが、ずっと強く引かれる（実測は 2.3〜3.2倍）。旋回を抑える向き。
    # 使用率どうしでは比べない：エンジンブレーキが強くなると、移しが同じでも、荷重の軽い内側の使用率が、外側に並ぶ。舵角は、60 tickの後が、変速の間（エンジンブレーキが掛からない）に、どの車も当たらない値。
    for turn, inner, outer in ((0.06, 0, 1), (-0.06, 1, 0)):  # 左へ曲がると、左が内側
        car = new_car(20.0, car_id=car_id)
        for _ in range(60):
            car.step(turn, 0.0, 0.0, 1.0)
        assert car.engine_brake_force > 100.0 and car.drive_force == 0.0 and car.yaw_rate * turn > 0.0
        assert car.wheel_load[inner] < car.wheel_load[outer]
        for first, driven in ((0, car.spec.front_drive > 0.0), (2, car.spec.front_drive < 1.0)):
            inside, outside = (car.wheel_util[index] * car.wheel_load[index] for index in (first + inner, first + outer))
            if driven:
                assert inside < 0.0 and outside < 1.8 * inside and car.wheel_util[first + outer] < -0.05, (first, turn, inside, outside)
            else:
                assert inside == outside == 0.0, (first, turn)  # 駆動しない軸には、何も掛からない


# --- 舵。最大舵角で切るだけで、速さを制限しない ---
def test_vehicle_steer_command_is_only_clamped_to_the_lock_and_never_rate_limited():
    car = new_car(10.0)
    lock = car.spec.max_steer
    for command, want in ((0.5, 0.5), (-0.5, -0.5), (lock, lock), (0.9, lock), (-9.0, -lock), (float("inf"), lock), (0.0, 0.0), (0.001, 0.001)):
        car.step(command, 0.0, 0.0, 1.0)
        assert car.steer == want, command  # 1 tickで、指令のとおりになる


# --- AT（4台） ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_automatic_shifts_up_through_every_gear_and_cuts_the_drive_while_shifting(car_id):
    car = new_car(car_id=car_id)
    gears, shifting_ticks = [1], 0
    for _ in range(60 * 40):
        before = car.gear
        car.step(0.0, 1.0, 0.0, 1.0)
        if car.gear != before:
            gears.append(car.gear)
        if car.shift_left > 0:
            shifting_ticks += 1
            assert car.drive_force == 0.0  # 変速中は、駆動力が0
    assert gears == [1, 2, 3, 4, 5]
    # 変速1回が、13 tick（約0.22秒。試作の0.2秒を、残り時間を小数で減らす形で数えた長さと同じ）。
    assert shifting_ticks == 4 * car.spec.shift_ticks == 4 * 13
    assert car.rpm < car.spec.redline_rpm


@pytest.mark.parametrize("car_id, kmh", [("kazane", 150.0), ("tsubame", 170.0), ("shirogane", 180.0), ("arashi", 180.0)])
def test_vehicle_automatic_shifts_down_while_braking_and_ends_in_first(car_id, kmh):
    car = new_car(kmh / KMH, car_id=car_id)
    assert car.gear == 5
    gears = [5]
    for _ in range(60 * 12):
        before = car.gear
        car.step(0.0, 0.0, 0.5, 1.0)
        if car.gear != before:
            gears.append(car.gear)
    assert gears == [5, 4, 3, 2, 1] and car.speed == 0.0


def test_vehicle_with_the_automatic_off_only_shifts_when_asked():
    car = new_car()
    car.auto = False
    for _ in range(600):
        car.step(0.0, 1.0, 0.0, 1.0)
    assert car.gear == 1 and car.rpm > car.spec.shift_up_rpm  # 自分では上げない
    assert car.shift_down() is False and car.gear == 1
    assert car.shift_up() is True and car.gear == 2 and car.shift_left == car.spec.shift_ticks
    assert car.shift_up() is True and car.shift_up() is True and car.shift_up() is True and car.gear == 5
    assert car.shift_up() is False and car.gear == 5  # いちばん上
    assert car.shift_down() is True and car.gear == 4


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_reset_picks_the_gear_for_the_speed_with_the_automatic_off_too(car_id):
    # MT の場面を、AT と同じ所から始める。止まっていれば（後ろ向きでも）、1速。前のギアは、残らない。
    seen = set()
    for speed in (0.0, -5.0, 5.0, 12.0, 20.0, 27.0, 30.0, 40.0, 55.0):
        auto, manual = new_car(car_id=car_id), new_car(car_id=car_id)
        manual.auto = False
        manual.shift_up()
        for car in (auto, manual):
            car.reset(1.0, 2.0, 0.3, speed)
        assert manual.state() == auto.state() and manual.auto is False and (manual.gear == 1 or speed > 0.0)
        seen.add(manual.gear)
    assert {1, 2, 3, 4} <= seen


def test_vehicle_shift_length_is_counted_in_whole_ticks():
    # 変速の長さは、定義データの shift_ticks ちょうど。1 tickでも60 tickでも、数がずれない（小数の引き算で決めない）。
    for ticks in (1, 2, 13, 60):
        entry = car_entry()
        entry["drivetrain"]["shift_ticks"] = ticks
        car = Car(vehicle.spec_from_entry(entry))
        car.auto = False
        car.shift_up()
        cut = 0
        for _ in range(80):
            car.step(0.0, 1.0, 0.0, 1.0)
            cut += car.drive_force == 0.0
        assert cut == ticks and car.shift_left == 0, ticks


# --- ターボ ---
def test_vehicle_boost_follows_the_throttle_late_and_falls_when_it_is_released():
    # シロガネ。過給がかかる回転数を保つ速さで、アクセルを踏むと、過給は、上がる時間（lag_up_s）で63%まで上がり、離すと、下がる時間で37%まで下がる。
    car = new_car(80.0 / KMH, car_id="shirogane")
    car.auto = False
    assert car.boost == 0.0 and car.spec.boost_base == 0.55
    up, down = round(0.55 / DT), round(0.30 / DT)
    drives = []
    for _ in range(up):
        car.step(0.0, 1.0, 0.0, 1.0)
        car.relocate(car.x, car.z, 80.0 / KMH, 0.0)  # 速さを保つ（回転数が変わらない）
        drives.append(car.drive_force)
    assert car.boost == pytest.approx(1.0 - math.exp(-1.0), abs=0.01)
    assert all(later > earlier for earlier, later in zip(drives, drives[1:]))  # 駆動力は、遅れて立ち上がる
    # 駆動力は、過給の分だけ増える。最初のtickの過給は、1 tickの分。
    first, last = 0.55 + 0.45 * DT / 0.55, 0.55 + 0.45 * car.boost
    assert drives[-1] / drives[0] == pytest.approx(last / first, rel=1e-6)
    top = car.boost
    for _ in range(down):
        car.step(0.0, 0.0, 0.0, 1.0)
        car.relocate(car.x, car.z, 80.0 / KMH, 0.0)
    assert car.boost == pytest.approx(top * math.exp(-1.0), abs=0.01) and car.engine_brake_force > 0.0


def test_vehicle_boost_needs_the_engine_speed_and_drops_while_shifting():
    # 回転数が、かかり始める回転数より低ければ、踏んでも過給はかからない。変速中は、踏んでいても下がる。置き直すと、0に戻る。
    car = new_car(20.0, car_id="arashi")
    car.auto = False
    for _ in range(4):
        car.shift_up()
    for _ in range(60):
        car.step(0.0, 0.2, 0.0, 1.0)  # 5速、毎秒20 m。クラッチの滑りの回転数も、低い
    assert car.gear == 5 and car.rpm < car.spec.spool_low_rpm and car.boost == 0.0
    car = new_car(30.0, car_id="arashi")
    for _ in range(90):
        car.step(0.0, 1.0, 0.0, 1.0)
        car.relocate(car.x, car.z, 30.0, 0.0)
    boosted = car.boost
    assert boosted > 0.5 and car.shift_down()
    for _ in range(car.spec.shift_ticks):
        car.step(0.0, 1.0, 0.0, 1.0)
    assert car.shift_left == 0 and car.boost == pytest.approx(boosted * (1.0 - DT / 0.30) ** 13)
    car.reset(0.0, 0.0, 0.0, 30.0)
    assert car.boost == 0.0


def test_vehicle_boost_does_nothing_in_a_car_without_a_turbo():
    # base が1の車では、ほかの4つの値を何にしても、結果は1ビットも変わらない（過給の値そのものは、動いてよい）。
    entry = car_entry("tsubame")
    entry["engine"]["turbo"].update(lag_up_s=2.0, lag_down_s=0.05, spool_low_rpm=500.0, spool_high_rpm=9000.0)
    plain, other = new_car(20.0, car_id="tsubame"), Car(vehicle.spec_from_entry(entry))
    other.reset(0.0, 0.0, 0.0, 20.0)
    for tick in range(300):
        for car in (plain, other):
            car.step(0.03, 1.0 if tick % 60 < 40 else 0.0, 0.0, 1.0)
        assert (plain.x, plain.z, plain.heading, plain.rpm, plain.drive_force) == (other.x, other.z, other.heading, other.rpm, other.drive_force)
    assert plain.boost != other.boost and plain.boost in plain.state()  # 過給は、次のtickを決める値の1つ


# --- 後退 ---
def test_vehicle_reverse_gear_is_taken_only_from_first_and_not_while_shifting():
    car = new_car()
    assert car.shift_to_forward() is False and car.gear == 1  # 後退でなければ、受けない
    assert car.shift_to_reverse() is True and car.gear == REVERSE == -1 and car.shift_left == car.spec.shift_ticks
    before = car.state()
    assert car.shift_to_reverse() is False and car.shift_to_forward() is False  # 変速中は、どちらも受けない
    assert car.shift_up() is False and car.shift_down() is False  # 後退からは、上げ下げできない
    assert car.state() == before
    for _ in range(car.spec.shift_ticks):
        car.step(0.0, 0.0, 0.0, 1.0)
    assert car.shift_left == 0 and car.shift_to_forward() is True and car.gear == 1
    # 2速からは、後退へ入れない。
    second = new_car()
    second.auto = False
    second.shift_up()
    for _ in range(20):
        second.step(0.0, 0.0, 0.0, 1.0)
    before = second.state()
    assert second.gear == 2 and second.shift_left == 0 and second.shift_to_reverse() is False and second.state() == before


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_in_reverse_the_throttle_drives_backwards_and_left_lock_turns_the_heading_right(car_id):
    car = new_car(car_id=car_id)
    assert car.shift_to_reverse()
    for _ in range(180):
        car.step(0.2, 0.5, 0.0, 1.0)
    assert car.gear == REVERSE  # 後退のギアでは、ATは変速しない
    assert car.vx < -3.0 and car.x < -5.0  # 後ろへ進む
    assert car.yaw_rate < 0.0 and car.heading < -0.3  # 左へ切って後ろへ進むと、車体の向きは右へ回る
    assert car.z > 0.0  # 車体の後ろは、左（+z）へ出る
    # 後退中のブレーキで、止まる。
    for _ in range(300):
        car.step(0.0, 0.0, 1.0, 1.0)
    assert car.speed == 0.0 and car.gear == REVERSE


# --- 置き直す口 ---
def test_vehicle_relocate_also_resets_the_body_frame_velocity():
    car = new_car(20.0, 0.5)
    for _ in range(30):
        car.step(0.0, 0.3, 0.0, 1.0)
    heading, yaw_rate, gear = car.heading, car.yaw_rate, car.gear
    car.relocate(7.0, -3.0, 0.0, 4.0)
    assert (car.x, car.z, car.wvx, car.wvz) == (7.0, -3.0, 0.0, 4.0) and car.speed == 4.0
    assert car.vx == pytest.approx(4.0 * math.sin(heading)) and car.vy == pytest.approx(4.0 * math.cos(heading))
    assert (car.heading, car.yaw_rate, car.gear) == (heading, yaw_rate, gear)  # 向き、ヨーレート、ギアは、変えない
    # 次のtickの駆動系は、置き直した速度を読む（1 tick古い値を使わない）。速さを0に置けば、回転数は、アイドリングへ向かう。
    car.relocate(7.0, -3.0, 0.0, 0.0)
    assert car.vx == 0.0 and car.vy == 0.0
    before = car.rpm
    car.step(0.0, 0.0, 0.0, 1.0)
    assert car.rpm < before


def test_vehicle_relocate_takes_a_yaw_rate_only_when_it_is_given():
    # 壁に当たって回り込む動きの口。渡さなければ、ヨーレートは変えない（0 を渡したら、0になる）。
    car = new_car(20.0)
    for _ in range(30):
        car.step(0.1, 0.3, 0.0, 1.0)
    turning = car.yaw_rate
    assert turning > 0.1
    car.relocate(0.0, 0.0, 20.0, 0.0)
    assert car.yaw_rate == turning
    car.relocate(0.0, 0.0, 20.0, 0.0, -0.25)
    assert car.yaw_rate == -0.25
    car.relocate(0.0, 0.0, 20.0, 0.0, yaw_rate=0.0)
    assert car.yaw_rate == 0.0


# --- 路面と傾きと倍率の口 ---
NEUTRAL_GROUND = {
    "wheel_mu": (1.0,) * 4, "wheel_bump": (0.0,) * 4, "roll_extra": 0.0, "slope_long": 0.0, "slope_lat": 0.0, "rear_brake_scale": 1.0, "drag_scale": 1.0,
}


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_arguments_with_no_effect_give_exactly_the_same_run_as_leaving_them_out(car_id):
    plain, given = new_car(25.0, 0.4, car_id), new_car(25.0, 0.4, car_id)
    numbers = lcg(11)
    for _ in range(600):
        steer, throttle, brake = (next(numbers) % 1101 - 550) / 1000.0, next(numbers) % 3 / 2.0, next(numbers) % 2 * 0.5
        plain.step(steer, throttle, brake, 1.0)
        given.step(steer, throttle, brake, 1.0, **NEUTRAL_GROUND)
        assert plain.state() == given.state() and plain.wheel_util == given.wheel_util and plain.wheel_sy == given.wheel_sy


def test_vehicle_wheel_grip_goes_to_the_wheel_of_its_place_in_the_order():
    # 輪1つだけを、つるつるにする。その輪だけが、力を出さない（使用率が0）。並びは WHEELS（左前、右前、左後、右後）。
    for wheel in range(4):
        car = new_car(20.0, car_id="arashi")
        for _ in range(30):
            car.step(0.03, 0.0, 0.3, 1.0)
        car.step(0.03, 0.0, 0.3, 1.0, wheel_mu=tuple(0.0 if index == wheel else 1.0 for index in range(4)))
        assert [index for index in range(4) if car.wheel_sy[index] == 0.0 and car.wheel_util[index] == 0.0] == [wheel]


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_braking_with_the_left_wheels_on_grass_pulls_the_car_to_the_right(car_id):
    # 左の輪が芝なら、右の輪のほうが強く止める。車の向きは、右（負）へ回る。左右を入れ替えると、逆。
    left, right = new_car(30.0, car_id=car_id), new_car(30.0, car_id=car_id)
    for _ in range(20):
        left.step(0.0, 0.0, 0.8, 0.775, wheel_mu=(0.55, 1.0, 0.55, 1.0))
        right.step(0.0, 0.0, 0.8, 0.775, wheel_mu=(1.0, 0.55, 1.0, 0.55))
    assert left.yaw_rate < -0.05 and left.heading < 0.0
    assert (right.yaw_rate, right.heading) == pytest.approx((-left.yaw_rate, -left.heading), **NEAR)


def test_vehicle_bump_takes_the_bump_loss_of_the_car_off_the_grip():
    # 荒れ1の舗装は、摩擦係数が（1 − bump_loss）倍の、荒れの無い路面と同じ。荒れを渡して、輪ごとの摩擦係数を省いたら、mu を使う。
    rough, smooth, short = new_car(25.0), new_car(25.0), new_car(25.0)
    assert rough.spec.bump_loss == 0.2
    for _ in range(120):
        rough.step(0.05, 0.6, 0.0, 1.0, wheel_mu=(1.0,) * 4, wheel_bump=(1.0, 0.5, 0.0, 1.0))
        smooth.step(0.05, 0.6, 0.0, 1.0, wheel_mu=(0.8, 0.9, 1.0, 0.8))
        short.step(0.05, 0.6, 0.0, 1.0, wheel_bump=(1.0, 0.5, 0.0, 1.0))
    assert rough.state() == pytest.approx(smooth.state(), **NEAR) and short.state() == rough.state()
    assert rough.state() != pytest.approx(new_car(25.0).state(), **NEAR)


def test_vehicle_yaw_target_uses_the_common_grip_and_not_the_wheels():
    car = new_car(30.0)
    car.step(0.3, 0.0, 0.0, 0.7, wheel_mu=(1.0, 0.4, 1.0, 0.4))
    assert car.yaw_ref == pytest.approx(0.7 * car.spec.tire_mu * GRAVITY / car.speed)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_ground_resistance_is_added_in_proportion_to_the_wheel_loads(car_id):
    plain, gravel = new_car(20.0, car_id=car_id), new_car(20.0, car_id=car_id)
    plain.step(0.0, 0.0, 0.0, 1.0)
    gravel.step(0.0, 0.0, 0.0, 1.0, roll_extra=0.1)
    assert plain.ax - gravel.ax == pytest.approx(0.1 * sum(gravel.wheel_load) / gravel.spec.mass, rel=0.01)
    # 抵抗は、車を逆向きに動かさない。抵抗だけで止めても、後ろへ行き過ぎず、ちょうど0になる。
    car, lowest = new_car(3.0, car_id=car_id), 0.0
    for _ in range(300):
        car.step(0.0, 0.0, 0.0, 1.0, roll_extra=1.0)
        lowest = min(lowest, car.vx)
    assert lowest > -1e-3 and car.speed == 0.0


def thrown(car_id: str, speed: float, slip_deg: float, yaw_rate: float = 0.0) -> Car:
    """+x へ、速さ speed（m/s）で飛んでいく車。車体は、進む向きから、右へ slip_deg 度だけ横を向いている（90度を超えれば、後ろ向き）。"""
    car = new_car(speed, car_id=car_id)
    car.reset(0.0, 0.0, -math.radians(slip_deg), speed)
    car.relocate(0.0, 0.0, speed, 0.0, yaw_rate)
    return car


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_ground_resistance_works_against_the_motion_whichever_way_the_body_points(car_id):
    # 摩擦の無い路面（タイヤの力が0）で、路面の抵抗だけを見る。前を向いていても、横を向いていても、後ろ向きでも、同じように遅くなり、進む向きは変わらない
    # （前後の速さにだけ掛けると、横を向いた車は、止まらない）。回っている車は、回転も止まる。どれも、行き過ぎずに、ちょうど0になる。
    left = {}
    for slip in (0.0, 40.0, 90.0, 150.0):
        car = thrown(car_id, 20.0, slip, yaw_rate=1.0)
        spins = []
        for tick in range(400):
            car.step(0.0, 0.0, 0.0, 0.0, roll_extra=0.5)
            spins.append(car.yaw_rate)
            if tick == 59:
                left[slip] = car.speed
                assert abs(car.wvz) < 0.02 * car.wvx, slip  # 進む向きは、+x のまま
        assert min(spins) >= 0.0 and spins == sorted(spins, reverse=True) and spins[59] < 0.75, slip
        assert car.speed == car.yaw_rate == 0.0, slip
    # 1秒で、0.5 g ぶん（約4.9 m/s）遅くなる。どの向きでも、2%の内。
    assert left[0.0] == pytest.approx(20.0 - 0.5 * GRAVITY, abs=0.4) and all(speed == pytest.approx(left[0.0], rel=0.02) for speed in left.values()), left
    # その場で回っているだけの車も、止まる。
    car = thrown(car_id, 0.0, 0.0, yaw_rate=3.0)
    for _ in range(120):
        car.step(0.0, 0.0, 0.0, 0.0, roll_extra=0.5)
    assert car.yaw_rate == car.speed == 0.0


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_wheels_locked_deep_drag_against_the_slide_and_not_along_the_wheel(car_id):
    # 滑る路面（グラベルの摩擦だけ。路面の抵抗は掛けない）で、横を向いて滑りながら、いっぱいに踏む。輪は回らないので、力は、滑っている向きの逆へ働く：進む
    # 向きは変わらず、まっすぐの制動に近い強さで止まる（輪の向きにだけ働くと、前後ばかりが止まり、横の慣性だけが残る。前は、60度で滑って1秒踏むと、
    # 前後の速さは3分の2になったのに、横は4%しか減らなかった）。
    for slip in (30.0, 60.0):
        car = thrown(car_id, 25.0, slip)
        began = (car.vx, car.vy)
        for _ in range(60):
            car.step(0.0, 0.0, 1.0, 0.45, wheel_mu=(0.45,) * 4, wheel_bump=(0.5,) * 4)
        assert abs(car.wvz) < 0.1 * car.wvx, slip  # 進む向きが、ほとんど変わらない
        assert math.hypot(*began) - car.speed > 3.2, (slip, car.speed)  # 0.33 g より強く止まっている（まっすぐの制動と、同じくらい）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_spinning_wheels_keep_pushing_when_the_brake_is_only_touched(car_id):
    # グラベルで全開にして、駆動輪が空転しているまま、ブレーキにわずかに触れる（踏み替えの間に起きる）。空転は、ロックではない：力は、進む向きのまま。
    # ロックとみて、滑っている向きの逆へ働かせると、後輪駆動の2台は、時速1.7 kmから進めなくなる（段1の依頼のレビューで見つかった。詰み）。後退でも同じ。
    ground = {"wheel_mu": (0.45,) * 4, "wheel_bump": (0.5,) * 4, "roll_extra": 0.1}
    for forward in (True, False):
        reached = []
        for brake in (0.0, 0.02):
            car = new_car(0.0, car_id=car_id)
            assert forward or car.shift_to_reverse()
            for _ in range(300):
                car.step(0.0, 1.0, brake, 0.45, **ground)
            reached.append(car.speed if (car.vx > 0.0) == forward else -car.speed)
        assert reached[0] > 2.0 and reached[1] > 0.7 * reached[0], (forward, reached)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_braking_to_a_stop_on_the_gravel_ends_at_rest_and_not_in_a_shiver(car_id):
    # 制動と路面の抵抗が、別々に「車体を分割1回で止める力」まで出ると、合わせて行き過ぎ、前後に震えたまま、速さが0にならない（段1 区切り2の
    # レビューで見つかった）。止まり際の速さは、いろいろに散らばるので、始まりの速さを変えて回す。後ろ向きでも同じ。
    ground = {"wheel_mu": (0.45,) * 4, "wheel_bump": (0.5,) * 4, "roll_extra": 0.12}  # いまのグラベル（0.10）より重い。前の式では、約0.108を超えると震えた
    for index in range(40):
        for way in (1.0, -1.0):
            for brake in (0.2, 1.0):
                car = new_car(way * (0.5 + 0.037 * index), car_id=car_id)
                turned = 0.0
                for _ in range(120):
                    car.step(0.0, 0.0, brake, 0.45, **ground)
                    turned = min(turned, car.vx * way)
                assert car.speed == 0.0 and turned > -1e-3, (index, way, brake)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_slopes_pull_the_car_downhill_and_stay_out_of_the_load_transfer(car_id):
    # 1秒走らせて、平地と比べる。前が高いと遅くなり、左が高いと右（−z）へ寄る。差は、重力 × 傾き × 時間。符号を逆にすると、逆へ動く。
    def rolled(**slope) -> Car:
        car = new_car(20.0, car_id=car_id)
        car.auto = False
        for _ in range(60):
            car.step(0.0, 0.0, 0.0, 1.0, **slope)
        return car

    flat, uphill, downhill = rolled(), rolled(slope_long=0.05), rolled(slope_long=-0.05)
    assert flat.speed - uphill.speed == pytest.approx(GRAVITY * 0.05, rel=0.05) and downhill.speed - flat.speed == pytest.approx(GRAVITY * 0.05, rel=0.05)
    left_high, right_high = rolled(slope_lat=0.05), rolled(slope_lat=-0.05)
    # 横は、タイヤが踏ん張るので、わずかに寄るだけ（1秒で4 cmほど）。
    assert -0.1 < left_high.z < -0.02 and right_high.z == pytest.approx(-left_high.z, rel=1e-6) and flat.z == 0.0
    # 出す量の加速度（ax、ay）と、荷重移動のならした加速度には、重力の分を入れない（同じ状態から1 tickなら、平地と同じ値）。
    # タイヤの力が無い路面（摩擦係数0）で見る。タイヤが踏ん張ると、その力が ay に出て、重力の分と見分けられない。
    plain, uphill, banked = (new_car(20.0, car_id=car_id) for _ in range(3))
    for car, slope in ((plain, {}), (uphill, {"slope_long": 0.3}), (banked, {"slope_lat": 0.3})):
        car.step(0.0, 0.0, 0.0, 0.0, **slope)
    assert uphill.ax == pytest.approx(plain.ax, abs=0.002) and uphill.axf == pytest.approx(plain.axf, abs=0.0002)
    assert (banked.ay, banked.ayf, banked.ax) == (plain.ay, plain.ayf, plain.ax) == (0.0, 0.0, plain.ax)
    assert uphill.wvx - plain.wvx == pytest.approx(-GRAVITY * 0.3 * DT, rel=0.001) and banked.wvz == pytest.approx(-GRAVITY * 0.3 * DT)


@pytest.mark.parametrize("car_id", CAR_IDS)
@pytest.mark.parametrize("slope", [
    {"slope_long": 0.05}, {"slope_long": -0.05}, {"slope_lat": 0.05}, {"slope_lat": -0.05}, {"slope_long": 0.035, "slope_lat": 0.035},
])
def test_vehicle_stays_exactly_where_it_is_on_a_slope_with_the_throttle_released(car_id, slope):
    # 傾き0.05の坂に止めた車は、ペダルを離しても、ブレーキを踏んでも、舵を切っても、300 tick、位置も向きも動かない
    # （速度だけを0に戻すと、毎秒 数 mm ずつ滑る）。
    car = Car(spec(car_id))
    car.reset(3.0, -2.0, 0.7)
    for tick in range(300):
        car.step(0.3 if tick > 150 else 0.0, 0.0, 1.0 if tick // 50 % 2 else 0.0, 1.0, **slope)
        assert (car.x, car.z, car.heading, car.speed, car.yaw_rate) == (3.0, -2.0, 0.7, 0.0, 0.0), tick
    # 急な坂（傾き0.2）では、離すと転がり出す（吸い付きが、坂の重力を隠さない）。
    for _ in range(60):
        car.step(0.0, 0.0, 0.0, 1.0, slope_long=0.2)
    assert car.vx < -1.0


def test_vehicle_a_car_that_stops_on_a_slope_stays_there():
    car = new_car(8.0)
    for _ in range(300):
        car.step(0.0, 0.0, 1.0, 1.0, slope_long=0.04, slope_lat=0.02)
    where = (car.x, car.z, car.heading)
    assert car.speed == 0.0 and car.x > 1.0
    for _ in range(300):
        car.step(0.0, 0.0, 0.0, 1.0, slope_long=0.04, slope_lat=0.02)
    assert (car.x, car.z, car.heading) == where


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_vehicle_rear_brake_scale_takes_only_the_pedal_part_off_the_rear_wheels(car_id):
    def braked(brake: float, scale: float) -> Car:
        car = without_the_coasting_extra(car_id, 30.0)  # 惰行の上乗せは、踏むと消えるので、離した車と比べられない
        car.step(0.0, 0.0, brake, 1.0, rear_brake_scale=scale)
        return car

    full, half, none, coasting = braked(0.4, 1.0), braked(0.4, 0.5), braked(0.4, 0.0), braked(0.0, 1.0)
    assert full.wheel_util[0] == pytest.approx(none.wheel_util[0], rel=0.05)  # 前の制動は、変わらない
    assert none.wheel_util[2] == pytest.approx(coasting.wheel_util[2], abs=0.005)  # 0なら、後ろに残るのは、エンジンブレーキの分だけ
    if car_id != "tsubame":
        assert none.engine_brake_force > 100.0 and none.wheel_util[2] < -0.01
    assert full.wheel_util[2] < half.wheel_util[2] - 0.02 < none.wheel_util[2] - 0.04
    assert half.wheel_util[2] == pytest.approx(0.5 * (full.wheel_util[2] + none.wheel_util[2]), abs=0.01)


def test_vehicle_drag_scale_only_thins_the_air_resistance():
    full, thin, none = new_car(50.0), new_car(50.0), new_car(50.0)
    for car, scale in ((full, 1.0), (thin, 0.6), (none, 0.0)):
        car.step(0.0, 0.5, 0.0, 1.0, drag_scale=scale)
    drag = full.spec.drag_k * 50.0 ** 2 / full.spec.mass
    assert none.ax - full.ax == pytest.approx(drag, rel=0.01) and thin.ax - full.ax == pytest.approx(0.4 * drag, rel=0.01)
    assert sum(none.wheel_load) == pytest.approx(sum(full.wheel_load), rel=1e-3)  # ダウンフォースは、変わらない


# --- 範囲の外の入力 ---
@pytest.mark.parametrize(
    "inputs",
    [
        (0.0, -0.01, 0.0, 1.0), (0.0, 1.01, 0.0, 1.0), (0.0, float("nan"), 0.0, 1.0), (0.0, 0.0, -0.5, 1.0), (0.0, 0.0, 2.0, 1.0),
        (0.0, 0.0, float("nan"), 1.0), (float("nan"), 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, -0.1), (0.0, 0.0, 0.0, float("nan")),
        (0.0, 0.0, 0.0, float("inf")), (0.0, float("inf"), 0.0, 1.0),
    ],
)
def test_vehicle_inputs_outside_the_range_are_value_errors_and_change_nothing(inputs):
    car = new_car(10.0)
    before = car.state()
    with pytest.raises(ValueError):
        car.step(*inputs)
    assert car.state() == before


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    "ground",
    [
        {"wheel_mu": (1.0, 1.0, 1.0)}, {"wheel_mu": (1.0,) * 5}, {"wheel_mu": ()}, {"wheel_mu": (1.0, -0.1, 1.0, 1.0)}, {"wheel_mu": (1.0, 1.0, 1.0, NAN)},
        {"wheel_mu": (INF, 1.0, 1.0, 1.0)}, {"wheel_bump": (0.0, 0.0)}, {"wheel_bump": (0.0, 0.0, 1.01, 0.0)}, {"wheel_bump": (-0.01, 0.0, 0.0, 0.0)},
        {"wheel_bump": (0.0, NAN, 0.0, 0.0)}, {"roll_extra": -0.01}, {"roll_extra": 1.01}, {"roll_extra": NAN},
        {"slope_long": 0.51}, {"slope_long": -0.51}, {"slope_long": NAN}, {"slope_lat": 0.51}, {"slope_lat": -INF}, {"slope_lat": NAN},
        {"rear_brake_scale": 1.01}, {"rear_brake_scale": -0.01}, {"rear_brake_scale": NAN}, {"drag_scale": 1.01}, {"drag_scale": -0.01}, {"drag_scale": NAN},
        {"coast": 1.01}, {"coast": -0.01}, {"coast": NAN},
    ],
)
def test_vehicle_ground_and_scales_outside_the_range_are_value_errors_and_change_nothing(ground):
    car = new_car(10.0)
    before = car.state()
    with pytest.raises(ValueError, match=next(iter(ground))):  # 文は、引数の名を挙げる
        car.step(0.0, 0.5, 0.0, 1.0, **ground)
    assert car.state() == before


def test_vehicle_edges_of_the_ranges_are_accepted():
    car = new_car(10.0)
    for inputs in ((0.0, 0.0, 0.0, 0.0), (0.0, 1.0, 1.0, 1.0), (0, 1, 0, 1), (-0.55, 0.0, 1.0, 0.55)):
        car.step(*inputs)
    assert SLOPE_MAX == 0.5
    for ground in (
        {"wheel_mu": (0.0,) * 4, "wheel_bump": (1.0,) * 4, "roll_extra": 1.0}, {"wheel_mu": [1, 1, 1, 1], "wheel_bump": [0, 1, 0, 1]},
        {"slope_long": SLOPE_MAX, "slope_lat": -SLOPE_MAX}, {"slope_long": -SLOPE_MAX, "slope_lat": SLOPE_MAX}, {"rear_brake_scale": 0.0, "drag_scale": 0.0},
        {"rear_brake_scale": 1, "drag_scale": 1}, {"coast": 0.0}, {"coast": 1},
    ):
        car.step(0.0, 0.5, 0.5, 1.0, **ground)
    assert math.isfinite(car.x + car.z + car.heading + car.speed)


def test_vehicle_grass_gives_less_grip_than_asphalt():
    on_asphalt, on_grass = new_car(100.0 / KMH), new_car(100.0 / KMH)
    for _ in range(60):
        on_asphalt.step(0.0, 0.0, 1.0, 1.0)
        on_grass.step(0.0, 0.0, 1.0, 0.55)
    assert on_grass.speed > on_asphalt.speed + 3.0  # 摩擦係数が小さいと、減速が弱い


# --- 車の値の矛盾の検査 ---
def test_vehicle_spec_problems_are_none_for_the_shipped_entries():
    assert [vehicle.spec_problems(car_entry(car_id)) for car_id in CAR_IDS] == [[]] * 4
    assert vehicle.spec_problems(reference_cars.KAZANE) == []


def test_vehicle_top_gear_reaches_the_rpm_limit_just_below_the_drag_limited_speed():
    # 最高段で上限の回転数に達する速さ ÷ 釣り合いの速さ。4台とも、手計算（段1の頼みの文）の約0.95〜0.96。
    shares = {car_id: vehicle.top_gear_share(car_entry(car_id)) for car_id in CAR_IDS}
    assert shares == pytest.approx({"kazane": 0.9566, "tsubame": 0.9587, "shirogane": 0.9536, "arashi": 0.9615}, abs=5e-5)
    # 釣り合いの速さで、最高出力 × 効率が、抵抗に使う出力と同じになっている（カザネ）。
    made = spec()
    speed = made.redline_rpm / (made.rpm_per_m_s * made.gear_total[5]) / shares["kazane"]
    assert (made.drag_k * speed * speed + made.rolling_force) * speed == pytest.approx(made.power_w * made.efficiency, rel=1e-9)
    # 抵抗が0の車でも、計算は終わる（釣り合う速さが無いので、比は、とても小さい）。
    slippery = car_entry()
    slippery["aero"]["drag_area_m2"] = slippery["tires"]["rolling_resistance"] = 0.0
    assert 0.0 < vehicle.top_gear_share(slippery) < 0.1


@pytest.mark.parametrize("top_gear, problems", [
    (0.88, 0), (0.823, 0), (0.885, 1), (0.8, 1), (0.95, 1), (0.6, 1),
])
def test_vehicle_spec_problems_list_a_top_gear_that_misses_the_drag_limited_speed(top_gear, problems):
    # カザネの5速（0.86）を変える。比は 0.9566 × 0.86 ÷ 変速比 なので、通るのは 0.823〜0.884（比が 0.93〜1.00）。
    entry = car_entry()
    entry["drivetrain"]["gears"][4] = top_gear
    found = vehicle.spec_problems(entry)
    assert [path for path, _ in found] == [("drivetrain", "gears", 4)] * problems
    if problems:
        assert found[0][1] == f"gear ratio {top_gear} reaches the rpm limit at {vehicle.top_gear_share(entry):.3f} of the drag-limited speed (must be 0.93..1.0)"


@pytest.mark.parametrize("group, key, value, words", [
    ("engine", "launch_rpm", 7200.0, "7200.0 is not below the rpm limit (7200.0)"),  # 上限ちょうどでは、トルクが0で、全開で発進できない
    ("engine", "launch_rpm", 9000.0, "9000.0 is not below the rpm limit (7200.0)"),
    ("drivetrain", "shift_up_rpm", 7200.0, "7200.0 is not below the rpm limit (7200.0)"),  # 上げる前に、回転数が頭打ちになる
])
def test_vehicle_spec_problems_list_rpm_values_at_or_above_the_limit(group, key, value, words):
    entry = car_entry()
    entry[group][key] = value
    assert vehicle.spec_problems(entry) == [((group, key), words)]


@pytest.mark.parametrize("high", [2000.0, 1500.0])
def test_vehicle_spec_problems_list_a_spool_range_that_is_empty(high):
    entry = car_entry()
    entry["engine"]["turbo"]["spool_high_rpm"] = high
    assert vehicle.spec_problems(entry) == [(("engine", "turbo", "spool_high_rpm"), f"{high} is not above spool_low_rpm (2000.0)")]


def test_vehicle_spec_problems_list_gear_ratios_that_do_not_fall():
    entry = car_entry()
    entry["drivetrain"]["gears"] = [3.1, 1.9, 1.9, 1.0, 1.2]  # 3速が2速と同じ、5速が4速より大きい
    assert vehicle.spec_problems(entry) == [
        (("drivetrain", "gears", 2), "gear ratio 1.9 is not below the gear before it (1.9)"),
        (("drivetrain", "gears", 4), "gear ratio 1.2 is not below the gear before it (1.0)"),
    ]


def test_vehicle_spec_problems_list_torque_points_that_do_not_rise():
    entry = car_entry()
    curve = entry["engine"]["torque_curve"]
    curve[2]["rpm"] = curve[1]["rpm"]  # 同じ回転数が2つ（折れ線を引くと、0で割る）
    curve[5]["rpm"] = 100.0
    assert vehicle.spec_problems(entry) == [
        (("engine", "torque_curve", 2, "rpm"), "rpm 2500.0 is not above the point before it (2500.0)"),
        (("engine", "torque_curve", 5, "rpm"), "rpm 100.0 is not above the point before it (6500.0)"),
    ]
