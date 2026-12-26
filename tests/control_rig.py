"""操作補正とアシストの、挙動の場面を回す部品（pytest が集めるテストは、ここに無い。tests/reference_cars.py と同じ扱い）。

  python3 tests/control_rig.py                                 測った値の表を出す（場面ごとの値と、COUNTER の5段階 × 24組 × 4車種 × 2操作。約1分）
  python3 tests/control_rig.py --random 組の数 [--first 番号] [--off]   場面17（無作為の雑な操作）だけを、番号を続けて回して、数える
  python3 tests/control_rig.py --setup order|edges|quick|escape|wild   セッティングの表を1つ（段階の順、両端の組の場面、ステアリング3、グラベルからの脱出、
                                                               場面17。順に、約15秒、1分半、40秒、2分半、15秒）

場面は、段1の設計（docs/design/stage1.md の「合格の線（区切り3）」）の17個。線は、tests/test_control_scenes.py が持つ。
車の値と、切る速さの倍率は、走らせ方のセッティングの段階から、世界と同じ2つ（cp_core.setup）で引く。セッティングの段階の順を測る関数と、両端の組も、ここに
ある（線は tests/test_setup.py）。
平地で、操作補正（cp_core.controls の step）と、車両モデル（cp_core.vehicle の Car）を、直につないで回す（世界は通さない）。入力は、
必ず入力フレームで渡す（舵角や、ペダルの量を、車へ直に渡さない）。決めた舵角や量で走らせる所は、操作補正の式（上限、遊び）から逆算した入力にする
（応答カーブは直線。道具の走らせ方の段階1）。場面13〜17は、逆算をせず、人が触る段階（アプリの既定の走らせ方。APP）で回す。
滑り角（度）は、車体の向きと、進む向きの差（左が正。後ろ向きに回った分まで数える）。60度を超えたらスピンで、場面を打ち切る。
場面の形は、設計時の計算と試作から写した（spikes/stage1/scenes.py の counter()、spikes/assist/t_counter.py、t_assist.py、t_steer.py。読み込まない）。
円に乗せる運転（on_the_circle）は、tests/test_vehicle_handling.py も使う。
"""
import argparse
import dataclasses
import functools
import math
import multiprocessing
import random
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
if __name__ == "__main__":  # pytest からは、tests/conftest.py が、同じ道を足している
    sys.path[:0] = [str(ROOT / "clipping_point"), str(ROOT / "tools")]

import input_reference  # noqa: E402
from cp_app import data_files  # noqa: E402
from cp_core import controls, track, vehicle  # noqa: E402
from cp_core import setup as car_setup  # noqa: E402
from cp_core.input_frame import NEUTRAL, InputFrame  # noqa: E402
from cp_core.options import TRANSMISSION_AT, TRANSMISSION_MT  # noqa: E402
from cp_core.setup import STANDARD  # noqa: E402
from cp_core.vehicle import DT, GRAVITY, REVERSE, Car  # noqa: E402

CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")
KMH = 3.6
SPIN_DEG = 60.0  # 滑り角が、これを超えたら、スピン
SEEN_DEG = 8.0  # 滑り角が、これを超えたら、人が滑りに気づく（そこから反応の時間を数える）
ON = input_reference.tool_options()  # 道具の走らせ方。アシストON
OFF = input_reference.tool_options(assist=False)
APP = input_reference.app_start().options  # アプリの既定の走らせ方（人が触る段階）。アシストON
# 同じ走らせ方の、MT。場面1〜3は、始めのギア（その速さで AT が選ぶ段）のまま回す。場面13、14、16は、下げられるtickに、必ず下げる（hard()）。
MANUAL_ON, MANUAL_OFF, MANUAL_APP = (dataclasses.replace(options, transmission=TRANSMISSION_MT) for options in (ON, OFF, APP))
DOWN_BUTTON = frozenset({controls.BUTTON_DOWN})
GRAVEL = {"mu": 0.45, "roll_extra": 0.1, "roll_fast": 0.7, "bump": 0.5}  # 路面の種類の値（実物のコースのファイルと同じ。tests/test_control_scenes.py が照らす）
GRASS = {"mu": 0.55, "roll_extra": 0.03, "roll_fast": 0.12, "bump": 0.3}
KERB = {"mu": 0.92, "roll_extra": 0.0, "roll_fast": 0.0, "bump": 0.5}
SLIPPERY = {"mu": 0.5}  # 平らで、滑りやすい路面
# 場面のきつさ。グリップを1.25倍に上げたとき（2回目の試走の後）、円の横加速度を1.25倍、始めの速さを約1.12倍（√1.25）にした。同じ値のままだと、場面が
# ぬるくなり、「切ると滑る場面」が滑らない（限界に対する割合が、前と同じになる値）。止まる距離、高速の短い押し、走り出し、段階の順を測る速さは、前のまま。
# 場面1〜3の、低いほうの3つも、前のまま（馬力は上げていないので、カザネは、時速70 kmを超えると、アシストを切って全開にしても、もう後輪が流れない）。
EXIT_G, TURN_G, GRASS_G = 0.94, 1.06, 0.88  # 円の横加速度（G）。コーナーの出口（半径30 m）、旋回中の制動と離し（60 m）、芝に落ちる円（50 m）と曲がり込み（60 m）
FULL_STEER_KMH = (50, 60, 70, 90, 110, 135)  # 場面1〜3の、始めの速さ
HARD_KMH = (90, 125, 155, 190)  # 場面13〜16の、始めの速さ
# 逆へ切る操作の24組：(反応, 戻しの遅れ) × 始め方（全開か、ブレーキを残すか）× 時速。
STARTS = tuple(("throttle", kmh) for kmh in (50, 65, 110)) + tuple(("brake", kmh) for kmh in (110, 145, 180))
ALL_COUNTERS = tuple((react, late, *start) for react in (0.25, 0.40) for late in (0.15, 0.30) for start in STARTS)
FEW_COUNTERS = ALL_COUNTERS[:len(STARTS)]  # 反応0.25秒、戻しの遅れ0.15秒の6組


@functools.cache
def game_data():
    return data_files.load({}, None)


@functools.cache
def spec(car_id: str, setup: tuple = STANDARD) -> vehicle.CarSpec:
    """車の値。setup は、セッティングの段階（省くと標準）。世界と同じ道（apply_setup）で作る。"""
    return vehicle.spec_from_entry(car_setup.apply_setup(game_data().entry("cars", car_id), setup))


@functools.cache
def steer_scale(car_id: str, setup: tuple = STANDARD) -> float:
    """切る速さの倍率（セッティングのステアリング）。世界と同じ道で引く。"""
    return car_setup.steer_scale(game_data().entry("cars", car_id), setup)


def with_setup(options, setup: tuple):
    """セッティングだけを替えた走らせ方。"""
    return dataclasses.replace(options, setup=setup)


@functools.cache
def params(options) -> controls.ControlParams:
    return controls.resolve(game_data().entry("assists", controls.DEFAULT_SET), options)


@functools.cache
def without_slide_help(options) -> controls.ControlParams:
    """「前輪の制動を抜かない」と「横滑り防止」の2つだけを切った値（ほかのアシストは、入ったまま）。場面13〜17が、ぬるくなっていないことを見る。"""
    return dataclasses.replace(params(options), brake_hold=0.0, slide_brake=0.0)


def with_counter(options, level: int):
    """COUNTER の段階を、2つの組とも level にした走らせ方。"""
    return with_item(options, "counter", level)


def with_item(options, item: str, level: int):
    """調整項目 item の段階を、2つの組とも level にした走らせ方。"""
    at = controls.ITEMS.index(item)

    def changed(levels: tuple) -> tuple:
        return (*levels[:at], level, *levels[at + 1:])

    return dataclasses.replace(options, analog_levels=changed(options.analog_levels), digital_levels=changed(options.digital_levels))


def slip_deg(car: Car) -> float:
    """滑り角（度。左が正）。後ろ向きに回った分まで数える（出す量の body_slip は、90度まで）。止まりかけは0。"""
    return math.degrees(math.atan2(car.vy, car.vx)) if car.speed > 2.0 else 0.0


# --- 円に乗せる運転（場面の始まり） ---
class Circle(NamedTuple):
    car: Car
    steer: float  # その円の舵角（rad）
    throttle: float  # その速さを保つ、アクセルの量


def on_the_circle(made: vehicle.CarSpec, radius: float, lateral_g: float) -> Circle:
    """中心 (0, radius) の左回りの円に、横加速度 lateral_g の速さで、10秒乗せる。ここだけは、操作補正を通さず、車を直に動かす。"""
    car, wheelbase = Car(made), made.wheelbase
    speed = math.sqrt(lateral_g * GRAVITY * radius)
    car.reset(0.0, 0.0, 0.0, speed)
    steer_trim = throttle_trim = throttle = 0.0
    for _ in range(600):
        dx, dz = car.x, car.z - radius
        rho = math.hypot(dx, dz)
        error, error_rate = rho - radius, (car.wvx * dx + car.wvz * dz) / rho
        v = max(car.speed, 5.0)
        kp, kd = 4.0 * wheelbase / (v * v), 3.6 * wheelbase / (v * v)
        steer_trim = max(-0.3, min(0.3, steer_trim + 0.8 * kp * error * DT))
        slow = speed - car.speed
        throttle_trim = max(-0.5, min(1.0, throttle_trim + slow * 0.3 * DT))
        throttle = max(0.0, min(1.0, 0.6 * slow + throttle_trim))
        car.step(wheelbase / radius + kp * error + kd * error_rate + steer_trim, throttle, 0.0, 1.0)
    assert abs(math.hypot(car.x, car.z - radius) - radius) < 1.0 and abs(car.speed / speed - 1.0) < 0.02, made.car_id  # 円に乗っている
    return Circle(car, car.steer, throttle)


# --- 操作補正と、車をつないだもの ---
class Rig:
    """車1台と、操作補正。step() の1回が、世界の1 tickと同じ順（操作補正 → 変速の指示 → 車両モデル）。"""

    def __init__(
        self, car_id: str, options=ON, kmh: float = 0.0, circle: Circle | None = None, made: vehicle.CarSpec | None = None, values: controls.ControlParams | None = None,
    ) -> None:
        """車の値と、切る速さの倍率は、走らせ方のセッティングの段階から引く（世界と同じ2つ）。values を渡すと、走らせ方から引いた操作補正の値の代わりに、それを使う。"""
        self.spec = made or spec(car_id, options.setup)
        self.steer_scale = steer_scale(car_id, options.setup)
        self.params, self.state, self.command = values or params(options), controls.ControlState(), controls.IDLE
        self.straight = self.params.analog_curve_k == self.params.throttle_curve_k == self.params.brake_curve_k == 0.0  # 逆算は、曲線が直線の前提
        if circle is None:
            self.car = Car(self.spec)
            self.car.reset(0.0, 0.0, 0.0, kmh / KMH)  # ギアは、MT でも、その速さで AT が選ぶ段
        else:  # 円に乗った車を引き継ぐ。操作補正の状態は、車の今の値から始める
            assert circle.car.spec == self.spec, f"{car_id}: the car on the circle is not the car of the options"  # 円に、別のセッティングの車を乗せていない
            self.car = circle.car
            self.state.steer, self.state.throttle, self.state.throttle_sent = circle.steer, circle.throttle, circle.throttle
        self.car.auto = options.transmission == TRANSMISSION_AT  # 世界と同じ

    def step(self, frame: InputFrame, wheel_mu=None, wheel_bump=None, mu: float = 1.0, roll_extra: float = 0.0, roll_fast: float | None = None) -> controls.Command:
        """1 tick 進める。wheel_mu を渡せば、操作補正と、ヨーレートの目標には、4輪の平均を渡す（世界と同じ）。

        roll_extra と roll_fast は、路面の抵抗の、止まりかけの値と、基準の速さでの値（4輪の平均。roll_fast を渡さなければ、速さによらない）。
        """
        car, mean = self.car, mu if wheel_mu is None else sum(wheel_mu) / 4.0
        if roll_fast is not None:
            roll_extra += (roll_fast - roll_extra) * min(1.0, car.speed / track.ROLL_FAST_M_S)
        command = controls.step(self.params, self.state, frame, car, self.spec, mean, self.steer_scale)
        controls.apply_shift(car, command.shift)
        car.step(
            command.steer, command.throttle, command.brake, mean, wheel_mu=wheel_mu, wheel_bump=wheel_bump, roll_extra=roll_extra,
            rear_brake_scale=command.rear_brake, coast=command.coast,
        )
        self.command = command
        return command

    def pedal(self, amount: float) -> float:
        """車へ amount（0〜1）が渡る、ペダルのアナログ値（遊びと全踏みの線の逆算）。"""
        assert self.straight
        return 0.0 if amount <= 0.0 else self.params.pedal_dead + amount * (self.params.pedal_full - self.params.pedal_dead)

    def stick(self, share: float) -> float:
        """舵の上限の share 倍（−1〜1）を目標にする、スティックの値。"""
        assert self.straight
        size = min(abs(share), 1.0)
        return 0.0 if size == 0.0 else math.copysign(self.params.stick_dead + size * (self.params.steer_full - self.params.stick_dead), share)

    def stick_for(self, angle: float, mu: float = 1.0) -> float:
        """舵角 angle（rad）を目標にする、スティックの値。いまの上限を超える分は、全倒し。"""
        values = self.params
        return self.stick(angle / controls.steer_limit(values.analog_ka, values.analog_km, values, self.car.speed, self.spec, mu))


# --- 場面1、2、3、5：直進から、舵をいっぱい。滑りが見えたら、逆へ切る ---
class Slide(NamedTuple):
    spun: bool  # 滑り角が60度を超えた（そこで打ち切った）
    peak: float  # 最大の滑り角（度）
    back: float  # 逆側への振り返し（度）
    started: bool  # 逆へ切る操作が始まったか
    steer: float  # 最大の舵角（度）
    turned: float  # 向きの変わった量の最大（度）
    limited: int  # アクセルを絞ったtickの数
    widened: int  # カウンターの緩和で、上限を広げたtickの数
    recovered_s: object  # 逆へ切り始めてから、戻るまで（秒。recovered() の条件。戻らなければ None）
    end: float  # 終わりの1秒の、最大の滑り角（度）


def recovered(car: Car) -> bool:
    """滑りから、戻ったか：滑り角3度未満で、ヨーレートが毎秒0.6 rad未満。場面3と4で、同じ条件を使う。"""
    return abs(slip_deg(car)) < 3.0 and abs(car.yaw_rate) < 0.6


def slide(
    car_id: str, kmh: float, options, by_key: bool = False, react=None, late: float = 0.15, start: str = "throttle", keys_only: bool = False, way: int = 1,
) -> Slide:
    """直進から、舵を左いっぱい（way が −1 なら、右いっぱい）、全開（start が brake なら、0.5秒の後にブレーキ0.35）。7秒。

    react（秒）を渡すと、滑り角が8度を超えた react 秒後に、アクセル0.2・逆へいっぱい。滑りが戻り始めて late 秒たったら、滑り角に比例した舵で
    合わせる（キーなら、大きさ0.5以上で押す）。渡さなければ、逆へ切らない。keys_only なら、アクセルもキー（踏みっぱなし）。
    """
    rig = Rig(car_id, options, kmh)
    car = rig.car
    peak = back = before = steer = turned = heading = 0.0
    seen = returning = began = back_at = None
    sign, phase, limited, widened = 0, 0, 0, 0
    last_second = []
    for tick in range(420):
        t, slip = tick * DT, slip_deg(car)
        peak = max(peak, abs(slip))
        if peak > SPIN_DEG:
            break
        if seen is None and abs(slip) > SEEN_DEG:
            seen, sign = t, (1 if slip > 0 else -1)
        if seen is not None:
            back = max(back, -slip * sign)
        share, throttle, brake = float(way), 1.0, 0.0
        if start == "brake":
            throttle, brake = (0.4, 0.0) if t < 0.5 else (0.0, 0.35)
        if react is not None and seen is not None and t - seen >= react:
            throttle, brake, phase = 0.2, 0.0, max(phase, 1)
            began = t if began is None else began
            if phase == 1 and returning is None and ((abs(slip) - abs(before)) / DT < -8.0 or abs(slip) < 3.0):
                returning = t
            if phase == 1 and returning is not None and t - returning >= late:
                phase = 2
            share = float(sign) if phase == 1 else (max(-1.0, min(1.0, math.radians(slip) / 0.25)) if abs(slip) > 3.0 else 0.0)
        before = slip
        pedals = {"throttle_digital": 1} if keys_only else {"throttle_analog": rig.pedal(throttle), "brake_analog": rig.pedal(brake)}
        if by_key:
            wheel = {"steer_digital": 0 if abs(share) < 0.5 else 1 if share > 0 else -1}
        else:
            wheel = {"steer_analog": rig.stick(share)}
        command = rig.step(InputFrame(**wheel, **pedals))
        limited, widened = limited + command.tcs_active, widened + command.counter
        steer = max(steer, abs(math.degrees(car.steer)))
        heading += math.degrees(car.yaw_rate) * DT
        turned = max(turned, abs(heading))
        if began is not None and back_at is None and recovered(car) and (tick + 1) * DT > began + 0.2:
            back_at = (tick + 1) * DT - began
        last_second = [*last_second[-59:], abs(slip_deg(car))]
        if car.speed < 2.0:
            break
    return Slide(peak > SPIN_DEG, peak, back, phase > 0, steer, turned, limited, widened, back_at, max(last_second))


# --- 走行音（tests/test_audio_model.py）：同じ操作を続ける。スピンしても、打ち切らない ---
def keep_going(car_id: str, options, kmh: float, plan, ticks: int = 420):
    """時速 kmh の直進から、入力 plan(rig) -> InputFrame を、ticks 続ける。1 tick進めるごとに、Rig を渡す（車も、指令も、進めた後のもの）。止めるのは、呼ぶ側。"""
    rig = Rig(car_id, options, kmh)
    for _ in range(ticks):
        rig.step(plan(rig))
        yield rig


def full_steer_and_throttle(way: int = 1):
    """場面1の操作（舵いっぱい、全開）。keep_going() の plan。way が 1 なら左、−1 なら右。"""
    return lambda rig: InputFrame(steer_analog=rig.stick(float(way)), throttle_analog=rig.pedal(1.0))


# --- 場面4：円から、アクセルを踏みすぎて、逆へ切る ---
class PowerSlide(NamedTuple):
    peak: float  # 流れた側の、最大の滑り角（度）
    back: float  # 逆側への振り返し（度）
    seen_s: object  # 逆へ切り始めた時刻（秒。始まらなければ None）
    recovered_s: object  # 逆へ切り始めてから、戻るまで（秒。recovered() の条件。戻らなければ None）
    counter: float  # 逆へ切った、最大の舵角（度）


def power_slide(car_id: str, options, by_key: bool) -> PowerSlide:
    """半径30 m・EXIT_G の円から、舵はその円の舵角のまま、全開。滑りの増えが4度を超えてから0.15秒で、アクセルを離して逆へ切る。5秒。

    戻る速さが毎秒8度を超えるか、増えが3度未満になったら、中央へ。もう一度流れ出したら（6度）、また逆へ切る。
    逆へ切る大きさは、スティックなら、増えに比例（12度で、いっぱい）。キーなら、押す。
    """
    circle = on_the_circle(spec(car_id, options.setup), 30.0, EXIT_G)
    rig = Rig(car_id, options, circle=circle)
    car, delay = rig.car, 9
    steady = before = slip_deg(car)
    seen, phase = [], "wait"
    peak = back = counter = 0.0
    began = back_at = None
    for tick in range(300):
        slip = slip_deg(car)
        seen.append((slip - steady, (slip - before) / DT))
        before = slip
        more, rate = seen[-1 - delay] if len(seen) > delay else (0.0, 0.0)  # 0.15秒前に見えた、増えと、その速さ
        if phase == "wait" and abs(more) > 4.0:
            phase, began = "counter", tick * DT
        elif phase == "counter" and ((rate * more < 0.0 and abs(rate) > 8.0) or abs(more) < 3.0):
            phase = "release"
        elif phase == "release" and abs(more) > 6.0 and rate * more > 0.0:
            phase = "counter"
        if phase == "wait":
            frame = InputFrame(steer_analog=rig.stick_for(circle.steer), throttle_analog=1.0)
        elif phase == "release":
            frame = NEUTRAL
        elif by_key:
            frame = InputFrame(steer_digital=1 if more > 0.0 else -1)
        else:
            frame = InputFrame(steer_analog=rig.stick(more / 12.0))
        rig.step(frame)
        slip = slip_deg(car)
        peak, back = max(peak, -slip), max(back, slip)  # 左回りの円なので、流れる側は負
        if began is not None:
            counter = max(counter, -math.degrees(car.steer))
            if back_at is None and recovered(car) and (tick + 1) * DT > began + 0.2:
                back_at = (tick + 1) * DT - began
        if peak > SPIN_DEG:
            break
    return PowerSlide(peak, back, began, back_at, counter)


# --- 場面6：滑っていない切り返し ---
def slalom(car_id: str, kmh: float, amplitude: float = 0.7) -> tuple:
    """0.5 Hz の切り返しを10秒。返すのは (緩和が効いたtickの数, 最大の横加速度 g, 最大の滑り角（度）, 向きの変わる向きが入れ替わった回数)。"""
    rig = Rig(car_id, ON, kmh)
    car, throttle, wrong, turns, last = rig.car, 0.3, 0, 0, 0
    side = peak = 0.0
    for tick in range(600):
        stick = amplitude * math.sin(2.0 * math.pi * 0.5 * tick * DT)
        rig.step(InputFrame(steer_analog=stick, throttle_analog=rig.pedal(throttle)))
        throttle = max(0.0, min(0.8, throttle + 0.05 * (kmh / KMH - car.speed)))
        wrong += rig.state.counter_strength > 0.0 or rig.command.counter
        side, peak = max(side, abs(car.ay) / GRAVITY), max(peak, abs(slip_deg(car)))
        way = 1 if car.yaw_rate > 0.05 else -1 if car.yaw_rate < -0.05 else last
        turns, last = turns + (way != last), way
    return wrong, side, peak, turns


# --- 場面7：旋回中の全力ブレーキ ---
def brake_in_a_turn(car_id: str, options) -> tuple:
    """半径60 m・TURN_G の円から、舵はその円の舵角のまま、全力ブレーキ。2秒。返すのは (最大の滑り角（度）, 落ちた速さ km/h, ブレーキを絞ったtickの数)。"""
    circle = on_the_circle(spec(car_id, options.setup), 60.0, TURN_G)
    rig = Rig(car_id, options, circle=circle)
    began, peak, limited = rig.car.speed, 0.0, 0
    for _ in range(120):
        limited += rig.step(InputFrame(steer_analog=rig.stick_for(circle.steer), brake_analog=1.0)).abs_active
        peak = max(peak, abs(slip_deg(rig.car)))
    return peak, (began - rig.car.speed) * KMH, limited


# --- 場面8：制動 ---
def stop_from_100(car_id: str, options, mu: float) -> tuple:
    """時速100 kmから、まっすぐ、全力ブレーキ。返すのは (止まるまでの距離 m, 前輪がロックしたtickの数)。"""
    rig = Rig(car_id, options, 100.0)
    locked = 0
    for _ in range(1200):
        rig.step(InputFrame(brake_analog=1.0), mu=mu)
        locked += min(rig.car.wheel_util[:2]) < -1.0
        if rig.car.speed < 0.05:
            return rig.car.x, locked
    raise AssertionError(f"{car_id}: did not stop")


# --- 場面9：高速の直線で、キーを短く押す ---
def tap_at_180(car_id: str, ticks: int, options=ON) -> tuple:
    """時速180 kmの直線で、左のキーを ticks 押す。返すのは (押し始めから3秒で、横へ動いた m, 最大の舵角（度）, 最大の滑り角（度）)。"""
    rig = Rig(car_id, options, 180.0)
    car, throttle = rig.car, 0.3
    side = steer = peak = 0.0
    for tick in range(-30, 180):
        if tick == 0:
            side = car.z
        rig.step(InputFrame(steer_digital=1 if 0 <= tick < ticks else 0, throttle_analog=rig.pedal(throttle)))
        throttle = max(0.0, min(0.7, throttle + 0.05 * (180.0 / KMH - car.speed)))
        steer, peak = max(steer, math.degrees(car.steer)), max(peak, abs(slip_deg(car)))
    return car.z - side, steer, peak


# --- 場面10：止まった所から、走り出す ---
def pull_away(car_id: str, surface: dict, share: float, forward: bool, options=ON, limit_s: float = 15.0) -> tuple:
    """4輪とも surface の上で、舵を上限の share 倍へ切って、キーの踏みっぱなし。返すのは (10 m進むまでの秒数（進めなければ無限大）, アクセルを絞ったtickの数)。

    進んだ長さは、通った道のり。後退は、ブレーキのキー（後退へ入るまでの、約0.5秒も含む）。
    """
    rig = Rig(car_id, options)
    road = {"wheel_mu": (surface["mu"],) * 4, "wheel_bump": (surface.get("bump", 0.0),) * 4, "roll_extra": surface.get("roll_extra", 0.0), "roll_fast": surface.get("roll_fast")}
    way, limited = 0.0, 0
    for tick in range(round(limit_s / DT)):
        pedal = {"throttle_digital": 1} if forward else {"brake_digital": 1}
        limited += rig.step(InputFrame(steer_analog=rig.stick(share), **pedal), **road).tcs_active
        way += rig.car.vx * DT * (1.0 if forward else -1.0)
        if way >= 10.0:
            assert (rig.car.gear == REVERSE) is not forward
            return (tick + 1) * DT, limited
    return math.inf, limited


# --- グラベルへ、横を向いて飛び込む ---
def sand_trap(car_id: str, slip_deg: float, frame: InputFrame, options=ON, kmh: float = 90.0) -> tuple:
    """4輪ともグラベルの上で、+x へ kmh で進む車。車体は、進む向きから、右へ slip_deg 度だけ横を向いている。同じ操作 frame を、15秒まで続ける。

    返すのは (止まるまでの、始めからの遠さ（m。止まらなければ、無限大）, 6秒後から先の、いちばん速い速さ（km/h。それまでに止まれば0）)。
    """
    rig = Rig(car_id, options, kmh)
    rig.car.reset(0.0, 0.0, -math.radians(slip_deg), kmh / KMH)
    rig.car.relocate(0.0, 0.0, kmh / KMH, 0.0)
    road = {"wheel_mu": (GRAVEL["mu"],) * 4, "wheel_bump": (GRAVEL["bump"],) * 4, "roll_extra": GRAVEL["roll_extra"], "roll_fast": GRAVEL["roll_fast"]}
    fastest = 0.0
    for tick in range(round(15.0 / DT)):
        rig.step(frame, **road)
        if rig.car.speed < 0.5:
            return math.hypot(rig.car.x, rig.car.z), fastest
        if tick * DT >= 6.0:
            fastest = max(fastest, rig.car.speed * KMH)
    return math.inf, fastest


# --- 場面11：右の2輪だけ、芝 ---
def two_wheels_on_grass(car_id: str, kmh: float, braking: bool, options=ON) -> tuple:
    """右の2輪だけ芝の直線で、舵0。braking なら全力ブレーキで、止まるまで。でなければ、全開で3秒。

    返すのは (最大の滑り角（度）, 速さの変わった km/h, 絞ったtickの数)。
    """
    rig = Rig(car_id, options, kmh)
    road = {"wheel_mu": (1.0, GRASS["mu"]) * 2, "wheel_bump": (0.0, GRASS["bump"]) * 2, "roll_extra": GRASS["roll_extra"] * 0.5, "roll_fast": GRASS["roll_fast"] * 0.5}
    frame = InputFrame(brake_analog=1.0) if braking else InputFrame(throttle_analog=1.0)
    peak, limited = 0.0, 0
    for _ in range(600 if braking else 180):
        command = rig.step(frame, **road)
        limited += command.abs_active if braking else command.tcs_active
        peak = max(peak, abs(slip_deg(rig.car)))
        if peak > SPIN_DEG or (braking and rig.car.speed < 0.5):
            break
    return peak, rig.car.speed * KMH - kmh, limited


# --- 場面12：後退 ---
def reverse_then_stop(car_id: str, options=ON) -> dict:
    """止まった所から、ブレーキのキーで後退して、時速10 kmに届いたら、アクセルのキーで止まる。止まるまでの秒数と、その間の使用率。

    drive_use は、後退の駆動の使用率の最大（後ろ向きが正）。drive_s は、後退のギアに入ってから、時速10 kmまでの秒数。
    """
    rig = Rig(car_id, options)
    car, entered, use = rig.car, None, 0.0
    for tick in range(600):
        rig.step(InputFrame(brake_digital=1), mu=0.5)
        if car.gear == REVERSE:
            entered = tick if entered is None else entered
            use = max(use, -min(car.wheel_util))
        if car.vx <= -10.0 / KMH:
            break
    result = {"drive_s": (tick - entered) * DT, "drive_use": use, "speed": -car.vx * KMH}
    for tick in range(600):
        rig.step(InputFrame(throttle_digital=1), mu=1.0)
        if car.vx > -0.5:
            break
    return {**result, "stop_s": (tick + 1) * DT}


# --- 場面13〜16：高速の制動と、舵 ---
SLOW_KMH = 25.0  # 場面14と16は、これより速い間だけを見る（止まりかけは、滑り角の数字だけが、大きく出る）
LEFT_REAR_ON_GRASS = (1.0, 1.0, GRASS["mu"], 1.0)  # 場面15。並びは vehicle.WHEELS（前左、前右、後左、後右）


class Hard(NamedTuple):
    peak: float  # 見ている間の、最大の滑り角（度）。60度を超えたら、そこで打ち切る
    end_kmh: float  # 終わりの速さ（時速 km）
    seconds: float  # 回した秒数
    turned: float  # 向きの変わった量の最大（度）
    helped: int  # アクセルを絞ったか、横滑り防止が効いたtickの数
    downs: tuple  # 下げた変速の、下げた後の回転数（上限に対する割合）の並び


def hard(
    car_id: str, kmh: float, plan, values=None, wheel_mu=None, down_to_kmh: float = 0.0, limit_s: float = 12.0, options=APP,
) -> Hard:
    """時速 kmh の直進から、入力 plan(秒) -> InputFrame で走らせる。止まるか（時速2 km未満）、down_to_kmh まで落ちるか、limit_s 秒まで。

    options が MT なら、毎tick、下げるの押した瞬間を足す（操作補正が、断らないtickに、必ず下がる。人が押せる、いちばん早い下げ方）。
    """
    rig = Rig(car_id, options, kmh, values=values)
    manual, downs = options.transmission == TRANSMISSION_MT, []
    peak = turned = heading = 0.0
    helped = tick = 0
    for tick in range(round(limit_s / DT)):
        frame, gear, forward = plan(tick * DT), rig.car.gear, abs(rig.car.vx)
        helped += rig.step(dataclasses.replace(frame, held=DOWN_BUTTON, pressed=DOWN_BUTTON) if manual else frame, wheel_mu=wheel_mu).tcs_active
        if 0 < rig.car.gear < gear:
            downs.append(forward * rig.spec.rpm_per_m_s * rig.spec.gear_total[rig.car.gear] / rig.spec.redline_rpm)
        if rig.car.speed * KMH <= max(down_to_kmh, 2.0):
            break
        heading += math.degrees(rig.car.yaw_rate) * DT
        peak, turned = max(peak, abs(slip_deg(rig.car))), max(turned, abs(heading))
        if peak > SPIN_DEG:
            break
    return Hard(peak, rig.car.speed * KMH, (tick + 1) * DT, turned, helped, tuple(downs))


def braking_and_steering(car_id: str, kmh: float, by_key: bool = False, way: int = 1, values=None, options=APP) -> Hard:
    """場面13：全力ブレーキ。0.3秒後から、舵いっぱいを0.6秒、戻す。止まるまで。"""
    def plan(t: float) -> InputFrame:
        steer = way if 0.3 <= t < 0.9 else 0
        return InputFrame(steer_digital=steer, brake_digital=1) if by_key else InputFrame(steer_analog=float(steer), brake_analog=1.0)

    return hard(car_id, kmh, plan, values, options=options)


def light_braking_and_steering(car_id: str, kmh: float, way: int = 1, values=None, options=APP) -> Hard:
    """場面14：ブレーキ0.3のまま。0.3秒後から、舵いっぱい。時速25 kmより速い間だけ。"""
    return hard(
        car_id, kmh, lambda t: InputFrame(steer_analog=float(way) if t >= 0.3 else 0.0, brake_analog=0.3), values, down_to_kmh=SLOW_KMH, options=options,
    )


def one_rear_wheel_on_grass(car_id: str, kmh: float, braking: bool, values=None, options=APP) -> Hard:
    """場面15：左の後輪だけが芝。アクセルを離して、始めから舵いっぱい（左）か、ブレーキ0.3のまま、0.3秒後から舵いっぱい（左）。6秒。"""
    def plan(t: float) -> InputFrame:
        return InputFrame(steer_analog=1.0 if t >= 0.3 else 0.0, brake_analog=0.3) if braking else InputFrame(steer_analog=1.0)

    return hard(car_id, kmh, plan, values, LEFT_REAR_ON_GRASS, limit_s=6.0, options=options)


def letting_the_brake_go(car_id: str, kmh: float, by_key: bool = False, way: int = 1, values=None, options=APP) -> Hard:
    """場面16：全力ブレーキを1秒で離す。舵は、0.3秒後から、いっぱいのまま。時速25 kmより速い間だけ、6秒まで。"""
    def plan(t: float) -> InputFrame:
        steer, brake = way if t >= 0.3 else 0, 1 if t < 1.0 else 0
        return InputFrame(steer_digital=steer, brake_digital=brake) if by_key else InputFrame(steer_analog=float(steer), brake_analog=float(brake))

    return hard(car_id, kmh, plan, values, down_to_kmh=SLOW_KMH, limit_s=6.0, options=options)


# --- 場面17：無作為の、雑な操作 ---
class Wild(NamedTuple):
    number: int  # 組の番号（乱数の種）
    car_id: str
    kmh: float  # 始めの速さ
    by_key: bool
    patch: object  # 途中の、滑る路面。(始まりの秒, 終わりの秒, 摩擦係数, 荒れ, 落ちる輪の番号)。無ければ None
    peak: float  # 最大の滑り角（度）
    ticks: int  # 回したtick数（後退の指示が出るか、スピンしたら、そこまで）
    log: tuple  # 引き直した操作。(秒, 舵, アクセル, ブレーキ, そのときの時速) の並び


def wild(number: int, values=None, options=APP) -> Wild:
    """組1つ。番号だけで決まる：車、始めの速さ（時速60〜200 km）、スティックかキー（4割）、0.2〜1.2秒ごとに引き直す、舵（±1と0が多め）と、
    アクセルかブレーキ（どちらか、両方離す、まれに両方）。半分の組は、途中の0.3〜1.5秒だけ、1輪、片側の2輪、4輪のどれかが、芝か縁石。8秒。

    乱数を引く順を変えると、番号と組の対応が変わる（tests/test_control_scenes.py が、直す前にスピンする組の番号を、名指しで回している）。
    """
    draw = random.Random(number)
    car_id, kmh, by_key, patch = CAR_IDS[number % len(CAR_IDS)], draw.uniform(60.0, 200.0), draw.random() < 0.4, None
    if draw.random() < 0.5:
        begin = draw.uniform(0.3, 3.0)
        end, surface = begin + draw.uniform(0.3, 1.5), draw.choice((GRASS, GRASS, KERB))
        patch = (begin, end, surface["mu"], surface["bump"], draw.choice(((0, 2), (1, 3), (2,), (3,), (0,), (1,), (0, 1, 2, 3))))
    rig = Rig(car_id, options, kmh, values=values)
    peak = next_draw = steer = throttle = brake = 0.0
    log, tick = [], 0
    for tick in range(480):
        t = tick / 60
        if t >= next_draw:
            next_draw = t + draw.uniform(0.2, 1.2)
            steer = draw.choice((-1, 1, draw.uniform(-1, 1), draw.uniform(-1, 1), 0))
            kind = draw.random()
            if kind < 0.45:
                throttle, brake = draw.choice((1, draw.random())), 0
            elif kind < 0.85:
                throttle, brake = 0, draw.choice((1, draw.random()))
            else:
                throttle = brake = 0 if kind < 0.97 else 1
            log.append((round(t, 2), round(steer, 2), round(throttle, 2), round(brake, 2), round(rig.car.speed * KMH)))
        dropped = patch[4] if patch is not None and patch[0] <= t < patch[1] else ()
        if by_key:
            frame = InputFrame(steer_digital=round(steer), throttle_digital=int(throttle > 0.3), brake_digital=int(brake > 0.3))
        else:
            frame = InputFrame(steer_analog=float(steer), throttle_analog=float(throttle), brake_analog=float(brake))
        command = rig.step(
            frame, tuple(patch[2] if wheel in dropped else 1.0 for wheel in range(4)), tuple(patch[3] if wheel in dropped else 0.0 for wheel in range(4)),
        )
        peak = max(peak, abs(slip_deg(rig.car)))
        if command.shift == controls.SHIFT_TO_REVERSE or peak > SPIN_DEG:
            break
    return Wild(number, car_id, kmh, by_key, patch, peak, tick + 1, tuple(log))


def wild_without_help(number: int) -> Wild:
    """同じ組を、2つの働きを切って回す。"""
    return wild(number, without_slide_help(APP))


# --- 線の無い場面：全力ブレーキのまま、舵をいっぱい切る（ロック防止の役目。前輪がロックしていると、曲がらない） ---
def steer_while_braking(car_id: str, options) -> tuple:
    """時速100 kmから、全力ブレーキと同時に、舵を左いっぱい。1.5秒。返すのは (横へ動いた m, 最大の滑り角（度）)。"""
    rig = Rig(car_id, options, 100.0)
    peak = 0.0
    for _ in range(90):
        rig.step(InputFrame(steer_analog=1.0, brake_analog=1.0))
        peak = max(peak, abs(slip_deg(rig.car)))
    return rig.car.z, peak


# --- 線の無い場面：旋回の途中で、外側の2輪だけが、芝に落ちる ---
def outside_wheels_drop(car_id: str, options) -> tuple:
    """半径50 m・GRASS_G の左回りの円から、外側（右）の2輪だけが芝に落ちて、舵はそのまま、全開で2秒。

    返すのは (最大の滑り角（度）, 絞ったtickの数, 速さの変わった km/h)。
    """
    circle = on_the_circle(spec(car_id, options.setup), 50.0, GRASS_G)
    rig = Rig(car_id, options, circle=circle)
    began = rig.car.speed
    road = {"wheel_mu": (1.0, GRASS["mu"]) * 2, "wheel_bump": (0.0, GRASS["bump"]) * 2, "roll_extra": GRASS["roll_extra"] * 0.5, "roll_fast": GRASS["roll_fast"] * 0.5}
    peak, limited = 0.0, 0
    for _ in range(120):
        limited += rig.step(InputFrame(steer_analog=rig.stick_for(circle.steer, sum(road["wheel_mu"]) / 4.0), throttle_analog=1.0), **road).tcs_active
        peak = max(peak, abs(slip_deg(rig.car)))
    return peak, limited, (rig.car.speed - began) * KMH


# --- コーナーの出口：駆動の絞りの比べ（設計の「アシスト」。LSDのロック率ごと）と、セッティングのトラクションの段階の順 ---
def corner_exit_gain(car_id: str, options=ON, pedal: float = 1.0, lock: float | None = None) -> tuple:
    """半径30 m・EXIT_G の円から、舵はそのまま、アクセル pedal の一定で3秒。返すのは (速度の伸び km/h, 最大の滑り角（度）)。

    車の値は、走らせ方のセッティングの段階から。lock を渡すと、段階を当てずに、LSDのロック率だけを替えた車で回す。
    """
    made = spec(car_id, options.setup)
    if lock is not None:
        entry = game_data().entry("cars", car_id)
        entry["lsd"]["lock"] = lock
        made = vehicle.spec_from_entry(entry)
    circle = on_the_circle(made, 30.0, EXIT_G)
    rig = Rig(car_id, options, circle=circle, made=made)
    began, peak = rig.car.speed, 0.0
    for _ in range(180):
        rig.step(InputFrame(steer_analog=rig.stick_for(circle.steer), throttle_analog=1.0 if pedal == 1.0 else rig.pedal(pedal)))
        peak = max(peak, abs(slip_deg(rig.car)))
    return (rig.car.speed - began) * KMH, peak


# --- セッティングの段階の順（tests/test_setup.py と、下の setup_order_table()）。どの量も、測った条件は、この関数の注のとおり ---
def level_setup(item: str, level: int) -> tuple:
    """項目 item だけを、段階 level にした、段階の組。"""
    return tuple(level if name == item else step for name, step in zip(car_setup.ITEMS, STANDARD))


def reach_in_six_seconds(car_id: str, setup: tuple) -> float:
    """アシストON。時速40、50、…、100 kmの直進から、全開で360 tick。進んだ距離（m）の、7通りの平均。"""
    total = 0.0
    for kmh in range(40, 101, 10):
        rig = Rig(car_id, with_setup(ON, setup), float(kmh))
        for _ in range(360):
            rig.step(InputFrame(throttle_analog=1.0))
        total += rig.car.x
    return total / 7.0


def flat_out(car_id: str, setup: tuple, goal_kmh: float = 0.0, seconds: float = 60.0) -> tuple:
    """アシストON。時速100 kmから、全開。返すのは (時速 goal_kmh に達するまでの秒数（達しなければ無限大）, 終わりの速さ（時速 km）)。goal_kmh があれば、達した所で止める。"""
    rig = Rig(car_id, with_setup(ON, setup), 100.0)
    for tick in range(round(seconds / DT)):
        rig.step(InputFrame(throttle_analog=1.0))
        if goal_kmh and rig.car.speed * KMH >= goal_kmh:
            return (tick + 1) * DT, rig.car.speed * KMH
    return math.inf, rig.car.speed * KMH


def downforce_at_150(car_id: str, setup: tuple) -> float:
    """時速150 kmでの、ダウンフォース（N。式の値）。"""
    return spec(car_id, setup).lift_k * (150.0 / KMH) ** 2


def most_side_g(car_id: str, setup: tuple, bump: float = 0.0) -> float:
    """最大横加速度（g）。アシストOFF、時速80 km。スティックを、7秒かけて上限の0から1まで切り、8秒見る。アクセルは、時速80 kmを保つ。

    bump は、4輪の荒れ。始めの1秒を除いた、ならした横加速度の、大きさの最大。滑り角が20度を超えたら、打ち切る。
    """
    rig = Rig(car_id, with_setup(OFF, setup), 80.0)
    most, throttle = 0.0, 0.2
    for tick in range(480):
        throttle = max(0.0, min(0.8, throttle + 0.05 * (80.0 / KMH - rig.car.speed)))
        rig.step(InputFrame(steer_analog=rig.stick(tick / 420.0), throttle_analog=rig.pedal(throttle)), wheel_bump=(bump,) * 4)
        if tick > 60:
            most = max(most, abs(rig.car.ayf) / GRAVITY)
        if abs(slip_deg(rig.car)) > 20.0:
            break
    return most


def turn_in_under_braking(car_id: str, setup: tuple) -> float:
    """旋回中の制動の曲がり込み。アシストOFF。半径60 m・GRASS_G の円から、舵はその円の舵角、アクセル0。60 tickの、ヨーレートの合計の、ブレーキ0.3と0の比。"""
    options, sums = with_setup(OFF, setup), []
    for brake in (0.3, 0.0):
        circle = on_the_circle(spec(car_id, setup), 60.0, GRASS_G)
        rig, total = Rig(car_id, options, circle=circle), 0.0
        for _ in range(60):
            rig.step(InputFrame(steer_analog=rig.stick_for(circle.steer), brake_analog=rig.pedal(brake)))
            total += rig.car.yaw_rate
        sums.append(total)
    return sums[0] / sums[1]


def ticks_to_the_lock(car_id: str, setup: tuple, kmh: float, by_key: bool) -> int:
    """直進から、アクセル0.3で、舵が、いまの車速での上限（steer_limit()）の95%に達するまでの tick。スティックの全倒しか、キー。"""
    rig = Rig(car_id, with_setup(ON, setup), kmh)
    values = rig.params
    ka, km = (values.digital_ka, values.digital_km) if by_key else (values.analog_ka, values.analog_km)
    wheel = {"steer_digital": 1} if by_key else {"steer_analog": 1.0}
    for tick in range(120):
        rig.step(InputFrame(**wheel, throttle_analog=rig.pedal(0.3)))
        if rig.car.steer >= 0.95 * controls.steer_limit(ka, km, values, rig.car.speed, rig.spec, 1.0):
            return tick + 1
    raise AssertionError(f"{car_id}: the steer never reached its limit")


def turned_on_lift(car_id: str, setup: tuple) -> float:
    """曲がり始め。アシストON、スティック。時速100 kmの直進から、アクセル0、舵を上限いっぱい、90 tickの、向きの変わり（度）。"""
    rig = Rig(car_id, with_setup(ON, setup), 100.0)
    total = 0.0
    for _ in range(90):
        rig.step(InputFrame(steer_analog=1.0))
        total += rig.car.yaw_rate * DT
    return math.degrees(total)


# コーナーの出口を、アシストOFFで測るときの、一定の踏み量（スピンしない量）。内輪が空転し始める所に置く（少ないと、デフの差が、出口の伸びに出ない）。
EXIT_PEDALS = {"kazane": 0.88, "tsubame": 1.0, "shirogane": 0.67, "arashi": 1.0}


# --- セッティングの両端の組 ---
def edge_setups() -> dict:
    """両端の組。{名: 段階の組}。6項目を1つずつ両端へ振った12組と、崩れやすい4組（UNSTABLE）。"""
    found = {}
    for item, count in zip(car_setup.ITEMS, car_setup.LEVEL_COUNTS):
        found.update({f"{item}{level}": level_setup(item, level) for level in (1, count)})
    return {**found, **UNSTABLE}


# 崩れやすい側をそろえた組：ウイング1、ブレーキバランス5、ステアリング3に、サスペンション1か5 × トラクション1か5。
UNSTABLE = {f"unstable_susp{susp}_trac{trac}": (3, 1, susp, 5, trac, 3) for susp in (1, 5) for trac in (1, 5)}


def random_setup(number: int) -> tuple:
    """場面17（無作為の、雑な操作）の、番号 number の組に当てる、6項目の段階。場面の乱数とは、別の乱数で引く（番号と、操作の組の対応を変えない）。"""
    draw = random.Random(f"setup:{number}")
    return tuple(draw.randint(1, count) for count in car_setup.LEVEL_COUNTS)


def wild_with_setup(number: int) -> Wild:
    """場面17の番号 number の組を、乱数で引いたセッティングで回す。"""
    return wild(number, options=with_setup(APP, random_setup(number)))


# --- 表 ---
def counter_table(levels=(1, 2, 3, 4, 5), counters=ALL_COUNTERS) -> None:
    """COUNTER の段階ごとの表（段1の設計の6.2と同じ形）。平均と最大は、段階1か、その段階で、逆へ切る操作が始まった組のもの。"""
    for by_key in (False, True):
        for car_id in CAR_IDS:
            base = None
            for level in levels:
                options = with_counter(OFF, level)
                rows = [slide(car_id, kmh, options, by_key, react, late, start) for react, late, start, kmh in counters]
                base = rows if base is None else base
                live = [index for index, row in enumerate(rows) if row.started or base[index].started]
                used = [rows[index] for index in live]
                worse = [index for index in live if (rows[index].spun and not base[index].spun) or (not rows[index].spun and not base[index].spun and rows[index].peak > base[index].peak + 3.0)]
                print(
                    f"5 {'キー' if by_key else 'スティック'} {car_id:9s} 段階{level} 始まった組 {len(live):2d}/{len(rows)}  スピン {sum(row.spun for row in used):2d}"
                    f"  最大の滑り 平均{sum(row.peak for row in used) / len(used):5.1f} 最大{max(row.peak for row in used):5.1f}"
                    f"  振り返し 平均{sum(row.back for row in used) / len(used):5.1f} 最大{max(row.back for row in used):5.1f}  OFFより悪い組 {len(worse)}", flush=True,
                )


HARD_SCENES = (  # (場面の番号, 名, 走らせ方(車, 時速, 値, 走らせ方の指定) -> Hard)
    (13, "全力ブレーキ中に舵0.6秒、スティック", lambda car_id, kmh, values, options=APP: braking_and_steering(car_id, kmh, False, 1, values, options)),
    (13, "全力ブレーキ中に舵0.6秒、キー", lambda car_id, kmh, values, options=APP: braking_and_steering(car_id, kmh, True, 1, values, options)),
    (14, "ブレーキ0.3のまま舵いっぱい", lambda car_id, kmh, values, options=APP: light_braking_and_steering(car_id, kmh, 1, values, options)),
    (15, "左後輪が芝、離して舵いっぱい", lambda car_id, kmh, values, options=APP: one_rear_wheel_on_grass(car_id, kmh, False, values, options)),
    (15, "左後輪が芝、ブレーキ0.3で舵いっぱい", lambda car_id, kmh, values, options=APP: one_rear_wheel_on_grass(car_id, kmh, True, values, options)),
    (16, "ブレーキを1秒で離す、スティック", lambda car_id, kmh, values, options=APP: letting_the_brake_go(car_id, kmh, False, 1, values, options)),
    (16, "ブレーキを1秒で離す、キー", lambda car_id, kmh, values, options=APP: letting_the_brake_go(car_id, kmh, True, 1, values, options)),
)
MANUAL_SCENES = (  # MT でも回す場面。(場面の番号, 操作, 走らせ方(車, 時速, 向き, 走らせ方の指定) -> Hard)
    (13, "stick", lambda car_id, kmh, way, options: braking_and_steering(car_id, kmh, False, way, options=options)),
    (13, "key", lambda car_id, kmh, way, options: braking_and_steering(car_id, kmh, True, way, options=options)),
    (14, "stick", lambda car_id, kmh, way, options: light_braking_and_steering(car_id, kmh, way, options=options)),
    (16, "stick", lambda car_id, kmh, way, options: letting_the_brake_go(car_id, kmh, False, way, options=options)),
    (16, "key", lambda car_id, kmh, way, options: letting_the_brake_go(car_id, kmh, True, way, options=options)),
)


def manual_table() -> None:
    """場面13、14、16の、最大の滑り角。AT と、MT（下げられるtickに、必ず下げる）。"""
    for number, name, play in MANUAL_SCENES:
        for car_id in CAR_IDS:
            peaks = [(play(car_id, kmh, 1, APP).peak, play(car_id, kmh, 1, MANUAL_APP)) for kmh in HARD_KMH]
            print(
                f"{number} {name:5s} {car_id:9s} 時速{'、'.join(map(str, HARD_KMH))}（AT → MT。括弧は、下げた直後の回転数の最大。上限に対する割合）："
                + "  ".join(f"{plain:4.1f} → {run.peak:4.1f}（{max(run.downs):.2f}）" for plain, run in peaks), flush=True,
            )


def hard_table() -> None:
    """場面13〜16の、最大の滑り角。直した値（入）と、2つの働きを切った値（切）。"""
    for number, name, play in HARD_SCENES:
        for car_id in CAR_IDS:
            for word, values in (("入", None), ("切", without_slide_help(APP))):
                peaks = [play(car_id, kmh, values).peak for kmh in HARD_KMH]
                print(f"{number} {name} {car_id:9s} {word} 時速{'、'.join(map(str, HARD_KMH))}：" +" ".join("スピン" if peak > SPIN_DEG else f"{peak:5.1f}" for peak in peaks), flush=True)


def wild_table(count: int, first: int, off: bool) -> None:
    """場面17を、番号 first から count 組、回して数える。スピンした組は、操作の終わりの4つを添えて並べる。"""
    with multiprocessing.Pool() as pool:
        rows = pool.map(wild_without_help if off else wild, range(first, first + count), chunksize=20)
    spun = [row for row in rows if row.peak > SPIN_DEG]
    print(
        f"17 番号{first}〜{first + count - 1} {'2つの働きを切った値' if off else 'いまの値'}：スピン {len(spun)}/{count}  20度超 {sum(row.peak > 20.0 for row in rows)}"
        f"  12度超 {sum(row.peak > 12.0 for row in rows)}  最大（スピンのほか） {max((row.peak for row in rows if row.peak <= SPIN_DEG), default=0.0):.1f}度"
        "  車ごとのスピン " + " ".join(f"{car_id} {sum(row.car_id == car_id for row in spun)}" for car_id in CAR_IDS)
    )
    for row in spun:
        print(f"   {row.number} {row.car_id} 始め時速{row.kmh:.0f} {'キー' if row.by_key else 'スティック'} {row.ticks / 60:.1f}秒でスピン 路面{row.patch} 操作の終わり{row.log[-4:]}")


# --- セッティングの表（--setup）。1つのプロセスで回す ---
def setup_order_table() -> None:
    """段階の順（項目 × 車種 × 段階）。測った条件は、それぞれの関数の注。"""
    def row(item: str, word: str, measure, digits: int = 2) -> None:
        count = car_setup.LEVEL_COUNTS[car_setup.ITEMS.index(item)]
        for car_id in CAR_IDS:
            values = [measure(car_id, level_setup(item, level)) for level in range(1, count + 1)]
            way = "増" if all(a < b for a, b in zip(values, values[1:])) else "減" if all(a > b for a, b in zip(values, values[1:])) else "順でない"
            print(f"{word} {car_id:9s} " + "  ".join(f"{value:.{digits}f}" for value in values) + f"  {way}", flush=True)

    row("gear_ratio", "ギア比：6秒に進む距離（m）", reach_in_six_seconds)
    row("gear_ratio", "ギア比：最高速（時速 km）", lambda car_id, setup: flat_out(car_id, setup)[1])
    row("wing", "ウイング：時速150 kmのダウンフォース（N）", downforce_at_150, 1)
    row("wing", "ウイング：時速100〜180 km（秒）", lambda car_id, setup: flat_out(car_id, setup, 180.0)[0])
    row("suspension", "サスペンション：最大横加速度、平滑路（g）", most_side_g, 4)
    row("suspension", "サスペンション：最大横加速度、荒れ0.5（g）", lambda car_id, setup: most_side_g(car_id, setup, 0.5), 4)
    row("brake_balance", "ブレーキバランス：制動距離（m）", lambda car_id, setup: stop_from_100(car_id, with_setup(OFF, setup), 1.0)[0])
    row("brake_balance", "ブレーキバランス：旋回中の曲がり込み（倍）", turn_in_under_braking, 3)
    row("traction", "トラクション：出口の伸び、ON 全開（時速 km）", lambda car_id, setup: corner_exit_gain(car_id, with_setup(ON, setup))[0])
    row("traction", "トラクション：出口の伸び、OFF 一定（時速 km）", lambda car_id, setup: corner_exit_gain(car_id, with_setup(OFF, setup), EXIT_PEDALS[car_id])[0])
    row("traction", "トラクション：曲がり始め（度）", turned_on_lift)
    for by_key in (False, True):
        for kmh in (60, 100, 140):
            word = f"ステアリング：舵が上限の95%に達する、{'キー' if by_key else 'スティック'}、時速{kmh} km（tick）"
            row("steering", word, lambda car_id, setup, kmh=kmh, by_key=by_key: ticks_to_the_lock(car_id, setup, float(kmh), by_key), 0)


def worst_of(rows) -> str:
    """(値, 所) の並びの、いちばん大きい値と、その所。"""
    value, where = max(rows)
    return f"{'スピン' if value > SPIN_DEG else f'{value:.2f}'}（{where}）"


def setup_edge_table() -> None:
    """両端の組と標準の、場面ごとの、いちばん悪い値（滑り角は度、場面10は秒）。崩れやすい4組は、2つの働きを切った値でも回す。"""
    for name, setup in {"standard": STANDARD, **edge_setups()}.items():
        on, app = with_setup(ON, setup), with_setup(APP, setup)
        turns = [
            (slide(car_id, kmh, on, by_key, keys_only=by_key, way=way).peak, f"{car_id} {kmh} {'key' if by_key else 'stick'} {way}")
            for car_id in CAR_IDS for kmh, way in (*((kmh, 1) for kmh in FULL_STEER_KMH), (70, -1)) for by_key in (False, True)
        ]
        found = [f"1と2 {worst_of(turns)}"]
        caught = [(slide(car_id, kmh, with_setup(OFF, setup), react=0.25), f"{car_id} {kmh}") for car_id in ("kazane", "shirogane") for kmh in FULL_STEER_KMH]
        slowest = max((math.inf if run.recovered_s is None else run.recovered_s, where) for run, where in caught if run.started)
        found.append(f"3 OFF {worst_of([(run.peak, where) for run, where in caught])}  戻るまでの最長 {slowest[0]:.2f}秒（{slowest[1]}）")
        for word, surface in (("グラベル", GRAVEL), ("芝", GRASS), ("mu 0.5", SLIPPERY)):
            found.append(f"10 {word} " + worst_of([
                (pull_away(car_id, surface, share, forward, on)[0], f"{car_id} {'前' if forward else '後'} 舵{share}") for car_id in CAR_IDS for forward in (True, False) for share in (0.0, 0.5)
            ]))
        for number, word, play in HARD_SCENES:
            found.append(f"{number} {word} " + worst_of([(play(car_id, kmh, None, app).peak, f"{car_id} {kmh}") for car_id in CAR_IDS for kmh in HARD_KMH]))
        print(f"{name} {setup}\n   " + "\n   ".join(found), flush=True)
    plain = without_slide_help(APP)
    for name, setup in {"standard": STANDARD, **UNSTABLE}.items():
        app = with_setup(APP, setup)
        for car_id in CAR_IDS:
            print(
                f"2つの働きを切った値 {name} {car_id:9s} 13（170）{braking_and_steering(car_id, 170, values=plain, options=app).peak:.1f}"
                f"  14（170）{light_braking_and_steering(car_id, 170, values=plain, options=app).peak:.1f}  15（離して110）{one_rear_wheel_on_grass(car_id, 110, False, plain, app).peak:.1f}"
                f"  16（170）{letting_the_brake_go(car_id, 170, values=plain, options=app).peak:.1f}", flush=True,
            )


def setup_quick_table() -> None:
    """ステアリング3の車：場面9（STEER SPEED の段階3と5）、段階5を重ねた、場面1と2、場面5（キー）。標準の車も並べる。"""
    quick = {"standard": STANDARD, "steering3": level_setup("steering", 3), **UNSTABLE}
    for name, setup in quick.items():
        found = []
        for level in (3, 5):
            options = with_item(with_setup(ON, setup), "steer_speed", level)
            taps = {ticks: [(*tap_at_180(car_id, ticks, options)[::2], car_id) for car_id in CAR_IDS] for ticks in (6, 12)}
            found.append(f"9 STEER SPEED {level}：0.1秒 {max(taps[6])[0]:.3f} m（{max(taps[6])[2]}）、0.2秒 {max(taps[12])[0]:.3f} m（{max(taps[12])[2]}）、滑り角 {max(row[1] for row in taps[12]):.2f}度")
        options = with_item(with_setup(ON, setup), "steer_speed", 5)
        app = with_item(with_setup(APP, setup), "steer_speed", 5)
        found.append("1と2 STEER SPEED 5 " + worst_of([
            (slide(car_id, kmh, made, by_key, keys_only=by_key).peak, f"{word} {car_id} {kmh} {'key' if by_key else 'stick'}")
            for car_id in CAR_IDS for kmh in FULL_STEER_KMH for word, made, by_key in (("ON", options, False), ("ON", options, True), ("APP", app, True))
        ]))
        for car_id in CAR_IDS:
            rows = {}
            for level in (3, 1):
                made = with_counter(with_item(with_setup(OFF, setup), "steer_speed", 5), level)
                rows[level] = [slide(car_id, kmh, made, True, react, late, start) for react, late, start, kmh in ALL_COUNTERS]
            live = [index for index in range(len(ALL_COUNTERS)) if rows[3][index].started or rows[1][index].started]
            both = [index for index in live if not rows[3][index].spun and not rows[1][index].spun]
            found.append(
                f"5 キー {car_id:9s} 始まった組 {len(live)}  スピン {sum(rows[3][index].spun for index in live)}（OFF {sum(rows[1][index].spun for index in live)}）"
                f"  OFF との差の最大 {max((rows[3][index].peak - rows[1][index].peak for index in both), default=-math.inf):.1f}度"
            )
        print(f"{name} {setup}\n   " + "\n   ".join(found), flush=True)


def setup_escape_table() -> None:
    """グラベルの中央と、壁ぎわからの脱出（世界で回す。tests/test_vehicle_handling.py の運転）。両端の組と標準、アシストONとOFF、4車種。約2分半。"""
    import test_vehicle_handling as handling  # 場面のテストが、この部品を読み込むので、ここで読む

    for name, setup in {"standard": STANDARD, **edge_setups()}.items():
        for word, base in (("ON", ON), ("OFF", OFF)):
            options, middle, wall = with_setup(base, setup), [], []
            for car_id in CAR_IDS:
                for s, forward in handling.GRAVEL_MIDDLES:
                    middle.append((handling.escape(car_id, options, s, forward), f"{car_id} {s:.0f} {'前' if forward else '後'}"))
                wall += [(seconds, f"{car_id} {where}") for where, seconds in handling.escapes_from_the_wall(car_id, options)[0].items()]
            print(f"{name} {word}  中央 {max(middle)[0]:.2f}秒（{max(middle)[1]}）  壁ぎわ {max(wall)[0]:.2f}秒（{max(wall)[1]}）", flush=True)


def setup_wild_table(count: int, first: int = 0) -> None:
    """場面17を、セッティングも乱数で引いた組で、番号 first から count 組。"""
    rows = sorted((wild_with_setup(number) for number in range(first, first + count)), key=lambda row: -row.peak)
    print(f"17 セッティングも乱数、番号{first}〜{first + count - 1}：スピン {sum(row.peak > SPIN_DEG for row in rows)}/{count}  20度超 {sum(row.peak > 20.0 for row in rows)}  最大 {rows[0].peak:.1f}度")
    for row in rows[:8]:
        print(f"   {row.number} {row.car_id} {random_setup(row.number)} {row.peak:.1f}度 始め時速{row.kmh:.0f} {'キー' if row.by_key else 'スティック'}")


def main() -> None:
    ask = argparse.ArgumentParser(description="操作補正とアシストの場面を回して、測った値の表を出す（合否は、tests/test_control_scenes.py と tests/test_setup.py）")
    ask.add_argument("--random", type=int, metavar="組の数", help="場面17（無作為の雑な操作）だけを、この数だけ回す")
    ask.add_argument("--first", type=int, default=0, metavar="番号", help="場面17の、始めの組の番号")
    ask.add_argument("--off", action="store_true", help="場面17を、「前輪の制動を抜かない」と「横滑り防止」を切った値で回す")
    ask.add_argument("--setup", choices=("order", "edges", "quick", "escape", "wild"), help="セッティングの表を1つだけ出す：段階の順、両端の組の場面、ステアリング3、グラベルからの脱出、場面17（--random の数。省くと400）")
    args = ask.parse_args()
    if args.setup == "wild":
        return setup_wild_table(400 if args.random is None else args.random, args.first)
    if args.setup is not None:
        return {"order": setup_order_table, "edges": setup_edge_table, "quick": setup_quick_table, "escape": setup_escape_table}[args.setup]()
    if args.random is not None:
        return wild_table(args.random, args.first, args.off)
    for number, by_key in ((1, False), (2, True)):
        for car_id in CAR_IDS:
            rows = [slide(car_id, kmh, ON, by_key, keys_only=by_key) for kmh in FULL_STEER_KMH]
            print(f"{number} {car_id:9s} 時速{'、'.join(map(str, FULL_STEER_KMH))}：" +" ".join(f"{row.peak:5.1f}" for row in rows) + f"  舵 {rows[0].steer:.1f}〜{rows[-1].steer:.1f}度")
    for car_id in ("kazane", "shirogane"):
        rows = [slide(car_id, kmh, OFF, False, 0.25) for kmh in FULL_STEER_KMH]
        print(f"3 {car_id:9s} " + " ".join(f"{row.peak:5.1f}{'*' if row.started else ' '}" for row in rows) + "  （* は、逆へ切る操作が始まった）")
        print(f"3 {car_id:9s} 戻るまでの秒数 " + " ".join("  -  " if row.recovered_s is None else f"{row.recovered_s:5.2f}" for row in rows) + "  終わりの1秒の滑り角 " + " ".join(f"{row.end:.1f}" for row in rows))
        for by_key in (False, True):
            print(f"4 {car_id:9s} {'キー' if by_key else 'スティック'} {power_slide(car_id, OFF, by_key)}")
    for car_id in CAR_IDS:
        print(f"6 {car_id:9s} " + "  ".join(f"時速{kmh}: {slalom(car_id, kmh)}" for kmh in (80, 140)))
        print(f"7 {car_id:9s} ON {brake_in_a_turn(car_id, ON)}  OFF {brake_in_a_turn(car_id, OFF)}")
        print(f"8 {car_id:9s} " + "  ".join(f"mu {mu}: ON {stop_from_100(car_id, ON, mu)} OFF {stop_from_100(car_id, OFF, mu)}" for mu in (1.0, 0.5)))
        print(f"9 {car_id:9s} 0.1秒 {tap_at_180(car_id, 6)}  0.2秒 {tap_at_180(car_id, 12)}")
        for name, surface in (("グラベル", GRAVEL), ("芝", GRASS), ("mu 0.5", SLIPPERY)):
            times = [pull_away(car_id, surface, share, forward) for forward in (True, False) for share in (0.0, 0.5)]
            print(f"10 {car_id:9s} {name}：前進 舵0 {times[0]} 半分 {times[1]}、後退 舵0 {times[2]} 半分 {times[3]}")
        print(f"11 {car_id:9s} " + "  ".join(f"{kmh}: ON {two_wheels_on_grass(car_id, kmh, braking)} OFF {two_wheels_on_grass(car_id, kmh, braking, OFF)}" for kmh, braking in ((80, True), (100, True), (30, False))))
        print(f"12 {car_id:9s} ON {reverse_then_stop(car_id)}  OFF {reverse_then_stop(car_id, OFF)}")
        print(f"外側の2輪だけ芝 {car_id:9s} ON {outside_wheels_drop(car_id, ON)}  OFF {outside_wheels_drop(car_id, OFF)}")
        print(f"制動しながら舵 {car_id:9s} ON {steer_while_braking(car_id, ON)}  OFF {steer_while_braking(car_id, OFF)}")
        print(f"出口 {car_id:9s} LSD 0.10、0.40、0.80：" + "  ".join(f"{corner_exit_gain(car_id, lock=lock)}" for lock in (0.10, 0.40, 0.80)))
    hard_table()
    manual_table()
    counter_table()


if __name__ == "__main__":
    main()
