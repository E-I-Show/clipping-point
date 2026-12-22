"""車両モデルの、挙動の場面と、グラベルからの脱出のテスト。pyxel は読み込まない。

車の値は、実物の定義データ（clipping_point/data/cars.json の4台）。車両の式と、性質のテストは tests/test_vehicle.py。
挙動の場面（(a)〜(c)）は、段1の設計（docs/design/stage1.md の「挙動の課題」）の表のもので、線も、その表の値。場面の作り方は、設計の時の
場面の計算（spikes/stage1/scenes.py）と同じ（試作のファイルは、読み込まない。spikes/ は、テストの外）。どれも、操作補正とアシストを通さない。
  (a)  時速180 km、アクセル0.12、舵をアナログの段階3の上限いっぱいへ切って、3秒
  (b1) 半径60 m・0.85 G の円から、舵はその円の舵角のまま、アクセルを離して、2秒
  (b2) (b1) と同じに離し、同時に、一定の踏み量でブレーキ。後輪ブレーキの倍率は0。踏み量は、前の2輪の制動の使用率が、どのtickでも1を超えない、いちばん大きい値
  (c)  半径30 m・0.75 G の円から、舵はその円の舵角のまま、アクセルを踏んで、2.5秒。スピンは、滑り角が25度を超えること
グラベルからの脱出は、世界（cp_core.sim）で回す。アカネ・ショートの、T1の外側のグラベルの中央（手前の平らな所と、円弧の中）と、T4の手前の、バンクが変わる帯。
ここが落ちたら：車の値を変えて、限界で後ろが先に逃げる車になった（人の実機でのご意見「すぐスピンする」に戻る）か、抵抗が駆動に勝つ車になった（詰み）。
"""
import functools
import math

import pytest

import input_reference
from cp_app import data_files
from cp_core import controls, vehicle
from cp_core.input_frame import InputFrame
from cp_core.sim import Sim
from cp_core.vehicle import DT, GRAVITY, REVERSE, Car

CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")
OPTIONS = input_reference.tool_options()  # 走らせ方。道具の走らせ方
SPIN_DEG = 25.0  # 滑り角が、これを超えたら、スピン
LEVEL_3 = (1.0, 0.2)  # (a) の舵の上限の係数（ka、km）。操作設定の SPEED LOCK の、段階3の値（設計の「操作設定」の表）


@functools.cache
def game_data():
    return data_files.load({}, None)


@functools.cache
def spec(car_id: str) -> vehicle.CarSpec:
    return vehicle.spec_from_entry(game_data().entry("cars", car_id))


def slip_deg(car: Car) -> float:
    """車体の滑り角の大きさ（度）。後ろ向きに回った分まで数える（出す量の body_slip は、90度まで）。止まりかけは0。"""
    return abs(math.degrees(math.atan2(car.vy, car.vx))) if car.speed > 2.0 else 0.0


# --- 円に乗せる運転（場面の始まり） ---
def on_the_circle(car_id: str, radius: float, lateral_g: float) -> tuple:
    """中心 (0, radius) の左回りの円に、横加速度 lateral_g の速さで、10秒乗せる。返すのは (車, その円の舵角)。"""
    car, wheelbase = Car(spec(car_id)), spec(car_id).wheelbase
    speed = math.sqrt(lateral_g * GRAVITY * radius)
    car.reset(0.0, 0.0, 0.0, speed)
    steer_trim = throttle_trim = 0.0
    for _ in range(600):
        dx, dz = car.x, car.z - radius
        rho = math.hypot(dx, dz)
        error, error_rate = rho - radius, (car.wvx * dx + car.wvz * dz) / rho
        v = max(car.speed, 5.0)
        kp, kd = 4.0 * wheelbase / (v * v), 3.6 * wheelbase / (v * v)
        steer_trim = max(-0.3, min(0.3, steer_trim + 0.8 * kp * error * DT))
        slow = speed - car.speed
        throttle_trim = max(-0.5, min(1.0, throttle_trim + slow * 0.3 * DT))
        car.step(wheelbase / radius + kp * error + kd * error_rate + steer_trim, max(0.0, min(1.0, 0.6 * slow + throttle_trim)), 0.0, 1.0)
    assert abs(math.hypot(car.x, car.z - radius) - radius) < 1.0 and car.speed == pytest.approx(speed, rel=0.02), car_id  # 円に乗っている
    return car, car.steer


# --- 場面 ---
def fast_turn_in(car_id: str) -> float:
    """(a) の、最大の滑り角（度）。"""
    made = spec(car_id)
    params = controls.resolve(game_data().entry("assists", controls.DEFAULT_SET), OPTIONS)
    car = Car(made)
    car.reset(0.0, 0.0, 0.0, 180.0 / 3.6)
    steer = peak = 0.0
    for _ in range(180):
        limit = controls.steer_limit(*LEVEL_3, params, car.speed, made.max_steer, made.wheelbase, made.peak_slip, made.tire_mu, 1.0)
        steer += max(-DT, min(DT, limit - steer))  # 毎秒1 rad で切る
        car.step(steer, 0.12, 0.0, 1.0)
        peak = max(peak, slip_deg(car))
    assert steer > 0.02 and car.yaw_rate > 0.05  # 切って、曲がっている
    return peak


def lift_off(car_id: str, pedal: float = 0.0) -> tuple:
    """(b1)（pedal が0）と (b2)。返すのは (最大の滑り角（度）, 前の2輪の制動の使用率の最大, 落ちた速さ m/s)。"""
    car, steer = on_the_circle(car_id, 60.0, 0.85)
    began, throttle, peak, used = car.speed, 0.4, 0.0, 0.0
    for _ in range(120):
        throttle = max(0.0, throttle - DT / 0.12)  # 約0.05秒で離す
        car.step(steer, throttle, pedal, 1.0, rear_brake_scale=0.0)
        peak, used = max(peak, slip_deg(car)), max(used, -car.wheel_util[0], -car.wheel_util[1])
    return peak, used, began - car.speed


def corner_exit(car_id: str, pedal: float) -> tuple:
    """(c)。返すのは (最大の滑り角（度）, 滑り角が25度を超えた秒。超えなければ None)。"""
    car, steer = on_the_circle(car_id, 30.0, 0.75)
    began, throttle, peak, spun_at = car.speed, 0.2, 0.0, None
    for tick in range(150):
        throttle = min(pedal, throttle + DT / 0.28)
        car.step(steer, throttle, 0.0, 1.0)
        peak = max(peak, slip_deg(car))
        if spun_at is None and peak > SPIN_DEG:
            spun_at = tick * DT
    assert spun_at is not None or car.speed > began + 1.0  # スピンしないなら、立ち上がって、速くなっている
    return peak, spun_at


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_a_turning_in_at_180_kmh_with_the_throttle_almost_closed_keeps_the_rear_in_line(car_id):
    assert fast_turn_in(car_id) <= 15.0  # 実測は 7.7〜10.2度


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_b1_letting_go_of_the_throttle_near_the_limit_does_not_swing_the_rear_out(car_id):
    peak, used, lost = lift_off(car_id)
    assert peak <= 4.5  # 実測は 1.7〜3.2度
    assert lost > 1.0 and (used > 0.0) is (spec(car_id).front_drive > 0.0)  # ブレーキは踏んでいない（前に掛かるのは、前輪も駆動する車の、エンジンブレーキだけ）


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_b2_braking_with_the_front_wheels_near_the_limit_does_not_swing_the_rear_out(car_id):
    # 踏み量は、0.05刻みで上げて探す。前の2輪の制動の使用率が、どのtickでも1以下になる、いちばん大きい値。
    tried = {step: lift_off(car_id, step * 0.05) for step in range(1, 21)}
    allowed = [step for step, (_, used, _) in tried.items() if used <= 1.0]
    assert allowed and max(allowed) < 20  # 踏み切ると、前輪がロックする（使用率を見ていない探し方で、通らない）
    peak, _, lost = tried[max(allowed)]
    assert peak <= 5.0  # 実測は 1.5〜3.9度（踏み量0.20〜0.25）
    assert lost > lift_off(car_id)[2] + 1.0  # アクセルを離すだけより、減速している


@pytest.mark.parametrize("car_id", ["tsubame", "arashi"])
def test_handling_c_the_front_and_four_wheel_drive_cars_do_not_spin_on_full_throttle(car_id):
    for pedal in (0.7, 1.0):
        assert corner_exit(car_id, pedal)[1] is None, pedal


def test_handling_c_kazane_forgives_a_part_throttle_and_spins_late_on_full_throttle():
    # カザネは「素直に曲がり、パワーは控えめ」（正本）。踏み量0.7では流れず、全開でも、スピンまでに間がある（実測は 7.0度、1.37秒）。
    peak, spun_at = corner_exit("kazane", 0.7)
    assert peak <= 15.0 and spun_at is None
    spun_at = corner_exit("kazane", 1.0)[1]
    assert spun_at is None or spun_at >= 1.2


def test_handling_c_shirogane_steps_the_rear_out_on_full_throttle():
    # シロガネは「立ち上がりで踏みすぎると、リアが流れる」（正本）。その性格が、残っている（実測は 1.32秒）。
    assert 0.9 <= corner_exit("shirogane", 1.0)[1] <= 1.4


# --- グラベルからの脱出（詰みの確かめ） ---
def escape(car_id: str, s: float, forward: bool, limit_s: float = 15.0) -> float:
    """アカネ・ショートの、コースに沿った距離 s の、左のグラベルの中央に、コースの向きで止めて置く。10 m動くまでの秒数（動けなければ、無限大）。

    アクセルは、駆動輪の前後の使用率を、0.97に保つ（後退の駆動は、使用率が負なので、大きさで見る）。舵は、コースの向きを保つ簡単な式。
    世界へ、アナログの入力で渡す（後退は、ブレーキの入力。後退へ入るまでの、約0.5秒も含む）。
    """
    sim = Sim(0, game_data(), car_id, "akane_short", OPTIONS)
    course, made = sim.track, sim.spec
    _, grass, wall = course.side_at(s, "L")
    sim.place_car(*course.pose_at(s, 0.5 * (grass + wall)))
    assert set(sim.wheel_surfaces) == {"gravel"} and sim.surface == "gravel" and sim.roll_extra == pytest.approx(0.1)
    driven = (*((0, 1) if made.front_drive > 0.0 else ()), *((2, 3) if made.front_drive < 1.0 else ()))
    cap, moved, before = 1.0, 0.0, sim.s
    for tick in range(round(limit_s / DT)):
        here = course.query(sim.car.x, sim.car.z, sim.segment)
        turn = math.remainder(sim.car.heading - here.heading, 2.0 * math.pi)
        back = sim.car.gear == REVERSE
        want = made.wheelbase * here.curvature / (1.0 - here.curvature * here.lateral) - (1.5 * turn + 0.3 * sim.car.yaw_rate) * (-1.0 if back else 1.0)
        steer = max(-1.0, min(1.0, want / made.max_steer))
        sim.step(InputFrame(steer_analog=steer, throttle_analog=cap) if forward else InputFrame(steer_analog=steer, brake_analog=cap))
        used = max(abs(sim.car.wheel_util[index]) for index in driven)
        cap = max(0.15, cap * 0.97 / used) if used > 0.97 else min(1.0, cap + 0.04)
        moved += math.remainder(sim.s - before, course.length)
        before = sim.s
        if (moved if forward else -moved) >= 10.0:
            assert set(sim.wheel_surfaces) == {"gravel"} and sim.wall_hits == 0  # 舗装や芝へ出て、助かったのではない
            return (tick + 1) * DT
    return math.inf


# 手前の平らな所は、幅が最後まで開いていて、平らな所が、s＝130〜140 の約10 m だけ（その手前は、グラベルの幅が狭くなって、壁が寄る。先は、バンクが
# 変わり始める）。前へは130から、後ろへは140から始めて、同じ10 m を通る。
@pytest.mark.parametrize("car_id", CAR_IDS)
@pytest.mark.parametrize("ahead_from, back_from, bank_deg", [(130.0, 140.0, 0.0), (200.0, 200.0, 2.0)], ids=["flat", "banked"])
def test_handling_every_car_gets_out_of_the_gravel_forwards_and_backwards(car_id, ahead_from, back_from, bank_deg):
    course = Sim(0, game_data(), car_id, "akane_short", OPTIONS).track
    for s in (ahead_from, back_from):
        here = course.query(*course.pose_at(s, 12.0)[:2])
        assert math.degrees(math.atan(here.bank_slope)) == pytest.approx(bank_deg, abs=0.01) and here.bank_rate == pytest.approx(0.0, abs=1e-6)  # 平らか、バンクが一定
    assert escape(car_id, ahead_from, True) <= 15.0 and escape(car_id, back_from, False) <= 15.0  # 実測は 3.5〜7.0秒


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_every_car_backs_out_of_the_gravel_where_the_bank_changes(car_id):
    # T4の手前。バンクが、約6 mの間に3度変わり、路肩は、コースの向きに約9%の登りになる。後輪駆動の2台は、前へは登れない（割り切り。設計の
    # 「仮の値と割り切り」。見直すのは、カスミ・ヒルズを足すとき）。後ろへは、下りなので、必ず出られる。
    sim = Sim(0, game_data(), car_id, "akane_short", OPTIONS)
    _, grass, wall = sim.track.side_at(584.0, "L")
    sim.place_car(*sim.track.pose_at(584.0, 0.5 * (grass + wall)))
    assert sim.slope_long > 0.08
    assert escape(car_id, 584.0, False) <= 15.0


def out_of_the_gravel_with_the_keys(sim: Sim, pose: tuple, limit_s: float = 15.0) -> float:
    """キーの踏みっぱなしで、グラベルから抜けるまでの秒数。前進と後退を、舵なし、左、右の順に試し、抜けられた中の、いちばん早いもの（無ければ、無限大）。

    抜けた：10 m動くか、車の中心が、舗装か縁石に乗った。途中で操作を変えない（人は変えられるので、ここで出られるなら、人も出られる）。
    """
    for steer in (0, 1, -1):
        found = math.inf
        for pedal in ("throttle_digital", "brake_digital"):
            sim.place_car(*pose)
            frame = InputFrame(steer_digital=steer, **{pedal: 1})
            for tick in range(round(limit_s / DT)):
                sim.step(frame)
                if math.hypot(sim.car.x - pose[0], sim.car.z - pose[1]) >= 10.0 or sim.surface in ("asphalt", "kerb"):
                    found = min(found, (tick + 1) * DT)
                    break
        if found < math.inf:
            return found
    return math.inf


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_every_car_leaves_the_gravel_with_the_keys_even_when_it_faces_the_wall(car_id):
    # 壁ぎわで、壁へ鼻先を向けて（尾を向けて、斜めに）止まった車。前は壁なので、出る道は1つだけになる。場所は、主が全周の5 mごと（2,320か所 × 4台）を総当たりで
    # 回した中の、出にくかった所（グラベルの抵抗が0.12のとき、カザネが、290と1175で、同じ所を回って抜けられなかった。力で負けるのは、約0.17から）と、T4の出口の右（グラベルが、バンクの低い側まで
    # 伸びていて、後輪駆動の2台が動けなかった所。いまは芝）。
    sim = Sim(0, game_data(), car_id, "akane_short", OPTIONS)
    course, made = sim.track, sim.spec
    on_gravel = 0
    for s, side, turns in ((290.0, "L", (90, 270, 315)), (1175.0, "R", (90, 270, 135)), (646.0, "R", (90, 270, 225)), (655.0, "L", (90, 270))):
        for turn in turns:
            angle = math.radians(turn)
            room = made.half_length * abs(math.sin(angle)) + made.half_width * abs(math.cos(angle)) + 0.15  # 壁に、ちょうど触れない位置
            lateral = (course.side_at(s, side)[2] - room) * (1.0 if side == "L" else -1.0)
            x, z, heading = course.pose_at(s, lateral)
            sim.place_car(x, z, heading + angle)
            on_gravel += sim.surface == "gravel"
            assert out_of_the_gravel_with_the_keys(sim, (x, z, heading + angle)) < math.inf, (s, side, turn)
    assert on_gravel == 8  # T4の出口の右のほかは、グラベルの上から始まっている
