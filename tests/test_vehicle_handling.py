"""車両モデルの、挙動の場面と、グラベルからの脱出のテスト。pyxel は読み込まない。

車の値は、実物の定義データ（clipping_point/data/cars.json の4台）。車両の式と、性質のテストは tests/test_vehicle.py。
挙動の場面（(a)〜(c)）は、段1の設計（docs/design/stage1.md の「挙動の課題」）の表のもの。線も、その表の値（グリップを1.25倍に
上げたとき、円の横加速度と踏み量を同じきつさに置き直し、シロガネの全開の上の端だけ、1.4から1.6秒にした。理由は、そのテストの注）。場面の作り方は、設計の時の
場面の計算（spikes/stage1/scenes.py）と同じ（試作のファイルは、読み込まない。spikes/ は、テストの外）。どれも、操作補正とアシストを通さない。
  (a)  時速180 km、アクセル0.12、舵をアナログの段階3の上限いっぱいへ切って、3秒
  (b1) 半径60 m・1.06 G（control_rig の TURN_G）の円から、舵はその円の舵角のまま、アクセルを離して、2秒
  (b3) (b1) と同じに離すが、ギアを2速か1速（崩れやすいセッティングの組では、2速か3速）に落としてから。惰行の上乗せが、低いギアで強すぎないこと
  (b2) (b1) と同じに離し、同時に、一定の踏み量でブレーキ。後輪ブレーキの倍率は0。踏み量は、前の2輪の制動の使用率が、どのtickでも1を超えない、いちばん大きい値
  (c)  半径30 m・0.94 G（control_rig の EXIT_G）の円から、舵はその円の舵角のまま、アクセルを踏んで、2.5秒。スピンは、滑り角が25度を超えること
グラベルからの脱出は、世界（cp_core.sim）で、アシストONとOFFの両方で回す（ONは、アクセルを絞るので、出られなくなることがある）。アカネ・ショートの、T1の外側の
グラベルの中央（手前の平らな所と、円弧の中）と、T4の手前の、バンクが変わる帯と、壁ぎわ。壁ぎわは、MT で、2〜5速のまま止まった所からも。
円に乗せる運転は、tests/control_rig.py（操作補正の場面のテストと、同じもの）。
ここが落ちたら：車の値を変えて、限界で後ろが先に逃げる車になった（人の実機でのご意見「すぐスピンする」に戻る）か、抵抗が駆動に勝つ車になった（詰み）。
"""
import math

import pytest

import control_rig
import input_reference
from control_rig import CAR_IDS, game_data, on_the_circle, spec
from cp_core import controls
from cp_core.input_frame import InputFrame
from cp_core.sim import Sim
from cp_core.vehicle import DT, REVERSE, Car

ON, OFF = input_reference.tool_options(), input_reference.tool_options(assist=False)  # 走らせ方。道具の走らせ方の、アシストONとOFF
BOTH_OPTIONS = pytest.mark.parametrize("options", [ON, OFF], ids=["assist_on", "assist_off"])
SPIN_DEG = 25.0  # 滑り角が、これを超えたら、スピン
LEVEL_3 = (1.0, 0.2)  # (a) の舵の上限の係数（ka、km）。操作設定の SPEED LOCK の、段階3の値（設計の「操作設定」の表）


def slip_deg(car: Car) -> float:
    """車体の滑り角の大きさ（度）。"""
    return abs(control_rig.slip_deg(car))


# --- 場面 ---
def fast_turn_in(car_id: str) -> float:
    """(a) の、最大の滑り角（度）。"""
    made = spec(car_id)
    params = control_rig.params(OFF)
    car = Car(made)
    car.reset(0.0, 0.0, 0.0, 180.0 / 3.6)
    steer = peak = 0.0
    for _ in range(180):
        limit = controls.steer_limit(*LEVEL_3, params, car.speed, made, 1.0)
        steer += max(-DT, min(DT, limit - steer))  # 毎秒1 rad で切る
        car.step(steer, 0.12, 0.0, 1.0)
        peak = max(peak, slip_deg(car))
    assert steer > 0.02 and car.yaw_rate > 0.05  # 切って、曲がっている
    return peak


def lift_off(car_id: str, pedal: float = 0.0) -> tuple:
    """(b1)（pedal が0）と (b2)。返すのは (最大の滑り角（度）, 前の2輪の制動の使用率の最大, 落ちた速さ m/s)。"""
    car, steer, _ = on_the_circle(spec(car_id), 60.0, control_rig.TURN_G)
    began, throttle, peak, used = car.speed, 0.4, 0.0, 0.0
    for _ in range(120):
        throttle = max(0.0, throttle - DT / 0.12)  # 約0.05秒で離す
        car.step(steer, throttle, pedal, 1.0, rear_brake_scale=0.0)
        peak, used = max(peak, slip_deg(car)), max(used, -car.wheel_util[0], -car.wheel_util[1])
    return peak, used, began - car.speed


def corner_exit(car_id: str, pedal: float) -> tuple:
    """(c)。返すのは (最大の滑り角（度）, 滑り角が25度を超えた秒。超えなければ None)。"""
    car, steer, _ = on_the_circle(spec(car_id), 30.0, control_rig.EXIT_G)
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
    assert fast_turn_in(car_id) <= 15.0  # 実測は 7.0〜7.5度


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_b1_letting_go_of_the_throttle_near_the_limit_does_not_swing_the_rear_out(car_id):
    peak, used, lost = lift_off(car_id)
    # 実測は 1.7〜2.9度（惰行の上乗せの前は 1.6〜2.7度）。3速だけ（低いギアは b3）。線は、デフが惰行中に働かない車（カザネで3.5度）を拾う所に置く（グリップを1.25倍に上げる前は、4.5）。
    assert peak <= 3.2
    assert lost > 1.0 and (used > 0.0) is (spec(car_id).front_drive > 0.0)  # ブレーキは踏んでいない（前に掛かるのは、前輪も駆動する車の、エンジンブレーキだけ）


STANDARD_SETUP, SHORT_GEARS, LOOSE = (3, 3, 3, 3, 3, 2), (1, 3, 3, 3, 3, 2), (1, 1, 1, 5, 1, 2)  # 標準、ギア比の左端（低いギアほど、エンジンブレーキが強い）、不安定な側をそろえた組


def lift_off_in_gear(car_id: str, levels: tuple, radius: float, lateral_g: float, gear: int) -> float:
    """(b1) と同じに離す。ギアを gear に落としてから。返すのは、最大の滑り角（度）。回転数の上限を超える組は None。"""
    made = spec(car_id, levels)
    car, steer, throttle = on_the_circle(made, radius, lateral_g)
    if car.speed * made.rpm_per_m_s * made.gear_total[gear] > made.redline_rpm:
        return None
    car.auto, car.gear, peak = False, gear, 0.0  # AT のままだと、上げる回転数を超えた組が、すぐ上のギアへ逃げて、低いギアを測らない
    for _ in range(120):
        throttle = max(0.0, throttle - DT / 0.12)
        car.step(steer, throttle, 0.0, 1.0)
        peak = max(peak, slip_deg(car))
    assert car.gear == gear
    return peak


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_b3_letting_go_of_the_throttle_in_a_low_gear_does_not_spin_the_car(car_id):
    # (b1) は3速。エンジンブレーキは、低いギアほど強い（同じ速さなら、2速は3速の約2倍）ので、2速と1速でも見る（段1の依頼のレビュー）。アシストOFF。
    # 惰行の上乗せに上限が無いと、標準でも5.0度（カザネ、2速）まで流れ、ギア比の左端のシロガネは、2速で28度、1速で49度のスピンになる。
    corners = ((60.0, control_rig.TURN_G, 2), (45.0, control_rig.TURN_G, 2), (30.0, control_rig.EXIT_G, 1), (25.0, control_rig.EXIT_G, 1))
    for levels, least in ((STANDARD_SETUP, 3), (SHORT_GEARS, 1)):
        peaks = {corner: lift_off_in_gear(car_id, levels, *corner) for corner in corners}
        held = [peak for peak in peaks.values() if peak is not None]
        assert len(held) >= least and max(held) <= 5.0, (levels, peaks)  # 実測は 1.3〜3.9度


@pytest.mark.parametrize("car_id, radius, gear", [("shirogane", 60.0, 2), ("arashi", 80.0, 3)])
def test_handling_b3_the_loosest_setup_slides_in_a_low_gear_but_does_not_spin(car_id, radius, gear):
    # セッティングを、全部、後ろが流れやすい側へ振った車。357通り（4車種 × 4つの組 × 半径と横の強さ8つ × ギア）で、いちばん流れた組と、
    # アラシでいちばん流れた組。
    # 実測は 8.2度と 6.1度（上乗せが無いと 2.7度と 4.1度。上限が無いと、37度と 10度）。
    assert lift_off_in_gear(car_id, LOOSE, radius, control_rig.TURN_G, gear) <= 12.0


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
    # カザネは「素直に曲がり、パワーは控えめ」（正本）。踏み量0.8では流れず、全開でも、スピンまでに間がある（実測は 2.7度、2.43秒）。
    # 後輪のグリップの倍率が1.0だと、0.8でも31度まで流れる（グリップを1.25倍に上げる前の、0.7に当たる量）。
    peak, spun_at = corner_exit("kazane", 0.8)
    assert peak <= 15.0 and spun_at is None
    spun_at = corner_exit("kazane", 1.0)[1]
    assert spun_at is None or spun_at >= 1.2


def test_handling_c_shirogane_steps_the_rear_out_on_full_throttle():
    # シロガネは「立ち上がりで踏みすぎると、リアが流れる」（正本）。その性格が、残っている（実測は 1.43秒。グリップを1.25倍に
    # 上げる前は 1.32秒で、上の端は1.4だった。馬力は上げていないので、その分だけ遅くなる）。
    assert 0.9 <= corner_exit("shirogane", 1.0)[1] <= 1.6


# --- グラベルからの脱出（詰みの確かめ） ---
def escape(car_id: str, options, s: float, forward: bool, limit_s: float = 15.0) -> float:
    """アカネ・ショートの、コースに沿った距離 s の、左のグラベルの中央に、コースの向きで止めて置く。10 m動くまでの秒数（動けなければ、無限大）。

    アクセルは、駆動輪の前後の使用率を、0.97に保つ（後退の駆動は、使用率が負なので、大きさで見る）。舵は、コースの向きを保つ簡単な式。
    世界へ、アナログの入力で渡す（後退は、ブレーキの入力。後退へ入るまでの、約0.5秒も含む）。
    """
    sim = Sim(0, game_data(), car_id, "akane_short", options)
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


# グラベルの中央からの脱出を見る所の全部：(s, 前へか)。下の2つのテストの場所と同じ。セッティングの両端の車でも回す（tests/test_setup.py と、表）。
GRAVEL_MIDDLES = ((130.0, True), (140.0, False), (200.0, True), (200.0, False), (584.0, False))


# 手前の平らな所は、幅が最後まで開いていて、平らな所が、s＝130〜140 の約10 m だけ（その手前は、グラベルの幅が狭くなって、壁が寄る。先は、バンクが
# 変わり始める）。前へは130から、後ろへは140から始めて、同じ10 m を通る。
@BOTH_OPTIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
@pytest.mark.parametrize("ahead_from, back_from, bank_deg", [(130.0, 140.0, 0.0), (200.0, 200.0, 2.0)], ids=["flat", "banked"])
def test_handling_every_car_gets_out_of_the_gravel_forwards_and_backwards(options, car_id, ahead_from, back_from, bank_deg):
    course = Sim(0, game_data(), car_id, "akane_short", options).track
    for s in (ahead_from, back_from):
        here = course.query(*course.pose_at(s, 12.0)[:2])
        assert math.degrees(math.atan(here.bank_slope)) == pytest.approx(bank_deg, abs=0.01) and here.bank_rate == pytest.approx(0.0, abs=1e-6)  # 平らか、バンクが一定
    assert escape(car_id, options, ahead_from, True) <= 15.0 and escape(car_id, options, back_from, False) <= 15.0


@BOTH_OPTIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_every_car_backs_out_of_the_gravel_where_the_bank_changes(options, car_id):
    # T4の手前。バンクが、約6 mの間に3度変わり、路肩は、コースの向きに約9%の登りになる。後輪駆動の2台は、前へは登れない（割り切り。設計の
    # 「仮の値と割り切り」。見直すのは、カスミ・ヒルズを足すとき）。後ろへは、下りなので、必ず出られる。
    sim = Sim(0, game_data(), car_id, "akane_short", options)
    _, grass, wall = sim.track.side_at(584.0, "L")
    sim.place_car(*sim.track.pose_at(584.0, 0.5 * (grass + wall)))
    assert sim.slope_long > 0.08
    assert escape(car_id, options, 584.0, False) <= 15.0


def steer_back(sim: Sim, heading: float) -> int:
    """車の向きが、heading（rad）から3度ずれていたら、戻すほうのキー（左が1、右が−1）。後退中は、逆。3度以内なら 0。"""
    off = math.degrees(math.remainder(heading - sim.car.heading, 2.0 * math.pi)) * (-1.0 if sim.car.gear == REVERSE else 1.0)
    return 0 if abs(off) < 3.0 else 1 if off > 0.0 else -1


def out_of_the_gravel_with_the_keys(sim: Sim, pose: tuple, limit_s: float = 15.0) -> float:
    """キーの踏みっぱなしで、グラベルから抜けるまでの秒数。前進と後退を、舵なし、左、右、向きを保つ舵、の順に試し、抜けられた中の、いちばん早いもの（無ければ、
    無限大）。

    抜けた：10 m動くか、車の中心が、舗装か縁石に乗った。始めの3つは、途中で操作を変えない（人は変えられるので、ここで出られるなら、人も出られる）。向きを保つ舵は、
    始めの向きから3度ずれたら、戻すほうのキーを押す（escape_with_the_manual() と同じ。人が、車が横を向いたら行う操作。アシストOFFの後輪駆動は、踏みっぱなしだと、
    その場で回り続けることがある）。
    """
    for steer in (0, 1, -1, None):
        found = math.inf
        for pedal in ("throttle_digital", "brake_digital"):
            sim.place_car(*pose)
            for tick in range(round(limit_s / DT)):
                sim.step(InputFrame(steer_digital=steer_back(sim, pose[2]) if steer is None else steer, **{pedal: 1}))
                if math.hypot(sim.car.x - pose[0], sim.car.z - pose[1]) >= 10.0 or sim.surface in ("asphalt", "kerb"):
                    found = min(found, (tick + 1) * DT)
                    break
        if found < math.inf:
            return found
    return math.inf


WALL_POSES = ((290.0, "L", (90, 270, 315)), (1175.0, "R", (90, 270, 135)), (646.0, "R", (90, 270, 225)), (655.0, "L", (90, 270)))  # (s, 側, コースの向きから回す度)


def pose_at_the_wall(sim: Sim, s: float, side: str, turn: int) -> tuple:
    """壁に、ちょうど触れない位置の (x, z, 向き)。コースの向きから、turn 度だけ回す。"""
    course, made, angle = sim.track, sim.spec, math.radians(turn)
    room = made.half_length * abs(math.sin(angle)) + made.half_width * abs(math.cos(angle)) + 0.15
    x, z, heading = course.pose_at(s, (course.side_at(s, side)[2] - room) * (1.0 if side == "L" else -1.0))
    return x, z, heading + angle


def escapes_from_the_wall(car_id: str, options) -> tuple:
    """壁ぎわの、WALL_POSES の全部から、キーの踏みっぱなしで抜ける。返すのは ({(s, 側, 回す度): 秒数}, グラベルの上から始まった数)。"""
    sim = Sim(0, game_data(), car_id, "akane_short", options)
    times, on_gravel = {}, 0
    for s, side, turns in WALL_POSES:
        for turn in turns:
            pose = pose_at_the_wall(sim, s, side, turn)
            sim.place_car(*pose)
            on_gravel += sim.surface == "gravel"
            times[(s, side, turn)] = out_of_the_gravel_with_the_keys(sim, pose)
    return times, on_gravel


@BOTH_OPTIONS
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_every_car_leaves_the_gravel_with_the_keys_even_when_it_faces_the_wall(options, car_id):
    # 壁ぎわで、壁へ鼻先を向けて（尾を向けて、斜めに）止まった車。前は壁なので、出る道は1つだけになる。場所は、主が全周の5 mごと（2,320か所 × 4台）を総当たりで
    # 回した中の、出にくかった所（グラベルの抵抗が0.12のとき、カザネが、290と1175で、同じ所を回って抜けられなかった。力で負けるのは、約0.17から。グリップを1.25倍に上げてからは、約0.22から）と、T4の出口の右（グラベルが、バンクの低い側まで
    # 伸びていて、後輪駆動の2台が動けなかった所。いまは芝）。
    times, on_gravel = escapes_from_the_wall(car_id, options)
    assert len(times) == 11 and max(times.values()) <= 15.0, times
    assert on_gravel == 8  # T4の出口の右のほかは、グラベルの上から始まっている


# --- MT：高いギアのまま止まった所からの脱出（詰みの確かめ） ---
# WALL_POSES を、出る道で分ける。尾を壁へ向けた所は、下げて、前へ。鼻先を壁へ向けた所（と、斜めに尾が空いた所）は、後退で。
TAIL_TO_THE_WALL = ((290.0, "L", 270), (290.0, "L", 315), (1175.0, "R", 90), (1175.0, "R", 135), (646.0, "R", 90), (655.0, "L", 270))
NOSE_TO_THE_WALL = ((290.0, "L", 90), (1175.0, "R", 270), (646.0, "R", 270), (646.0, "R", 225), (655.0, "L", 90))
UP, DOWN = frozenset({controls.BUTTON_UP}), frozenset({controls.BUTTON_DOWN})


def escape_with_the_manual(sim: Sim, pose: tuple, gear: int, forward: bool, limit_s: float = 15.0) -> tuple:
    """MT の車を置いて、gear 速まで上げてから、キーだけで抜ける。返すのは (秒数（抜けられなければ、無限大）, 通ったギアの並び)。

    前へは、下げるを押し続けながら（受けられるtickに、必ず下がる）、アクセル。後ろへは、ブレーキだけ（後退へ入るまでの、約0.5秒と、世界が下げる間も含む）。
    舵は、始めの向きから3度ずれたら、戻すほうへ押す（切ったままだと、アシストOFFの後輪駆動が、その場で回り続けることがある）。
    """
    sim.place_car(*pose)
    while sim.car.gear < gear or sim.car.shift_left > 0:
        sim.step(InputFrame(held=UP, pressed=UP) if sim.car.gear < gear else InputFrame())
    x, z, gears = sim.car.x, sim.car.z, [sim.car.gear]
    for tick in range(round(limit_s / DT)):
        steer = steer_back(sim, pose[2])
        sim.step(InputFrame(steer_digital=steer, throttle_digital=1, held=DOWN, pressed=DOWN) if forward else InputFrame(steer_digital=steer, brake_digital=1))
        if sim.car.gear != gears[-1]:
            gears.append(sim.car.gear)
        if math.hypot(sim.car.x - x, sim.car.z - z) >= 10.0 or sim.surface in ("asphalt", "kerb"):
            return (tick + 1) * DT, gears
    return math.inf, gears


@pytest.mark.parametrize("options", [control_rig.MANUAL_ON, control_rig.MANUAL_OFF], ids=["assist_on", "assist_off"])
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_handling_every_car_leaves_the_gravel_from_any_gear_with_the_manual(options, car_id):
    # 2〜5速のまま、グラベルの壁ぎわで止まった車。下げれば前へ、ブレーキを踏み続ければ後ろへ、抜けられる。実測は、前へ 5.9秒まで、後ろへ 6.4秒まで。
    sim = Sim(0, game_data(), car_id, "akane_short", options)
    assert sorted(TAIL_TO_THE_WALL + NOSE_TO_THE_WALL) == sorted((s, side, turn) for s, side, turns in WALL_POSES for turn in turns)
    for gear in (2, 3, 4, 5):
        down_to_first = list(range(gear, 0, -1))
        for place in TAIL_TO_THE_WALL:
            seconds, gears = escape_with_the_manual(sim, pose_at_the_wall(sim, *place), gear, True)
            assert seconds <= 15.0 and gears[:gear] == down_to_first, (place, gear, seconds, gears)
        for place in NOSE_TO_THE_WALL:
            seconds, gears = escape_with_the_manual(sim, pose_at_the_wall(sim, *place), gear, False)
            assert seconds <= 15.0 and gears == [*down_to_first, REVERSE], (place, gear, seconds, gears)
        # T4の手前の、前へは登れないことがある所（割り切り。上の、バンクが変わる所のテスト）。後退だけを見る。
        _, grass, wall = sim.track.side_at(584.0, "L")
        seconds, gears = escape_with_the_manual(sim, sim.track.pose_at(584.0, 0.5 * (grass + wall)), gear, False)
        assert seconds <= 15.0 and gears == [*down_to_first, REVERSE], (gear, seconds, gears)
