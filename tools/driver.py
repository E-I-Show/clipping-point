"""運転役。理想ラインを追い、入力フレームだけで走る、自動の運転手。決まりは docs/design/stage1.md の「運転役」。

使い方：世界（cp_core.sim の Sim）1つにつき Driver を1つ作り、毎tick、sim.step() の前に decide(sim) を1回呼んで、返った入力フレームを step() へ渡す。
使うのは道具 drive（tools/drive.py）。出荷するコードは、ここを読まない。
世界は、読むだけ（書き換えない。世界の乱数の流れも引かない）。乱数は、運転役が、自分の種で持つ。同じ設定（DriverConfig）と、同じ世界からは、
いつも同じ入力の列になる。
人より上手くも、下手すぎもしないように、反応の遅れ（delay_ticks）、手のぶれ（noise。アナログだけ）、判断の刻み（period_ticks。デジタルだけ）を
持つ。この3つと、グリップの使い方（grip）は、計画の条件なので、走りを合わせるために動かさない。
1 tickの順（decide）：
  狙う点        LOOK_S 秒ぶん先の、理想ラインの上の点。そこへの向きと、車の向きの差（η）から、その点を通る円の曲率を出す
  要る舵角      その曲率を回る舵角 ＋ 滑り角の分（UNDERSTEER）。車体が滑っている間は、η（前輪を、行きたい向きへ向ける）
  減速の要求    先の5か所の目標速度に間に合う減速度（m/s²）の、いちばん大きいもの
  舵とペダル    アナログは、量で出す（_analog）。デジタルは、押すか離すかを、period_ticks ごとに決め直す（_digital）
  離す決め      アクセルは、2輪以上が、舗装と縁石の外にいる間と、舵を上限の近くまで切っているのに、曲がりの外側へ膨らんでいる間。ブレーキは、
                止まりかけ（_let_go）。アナログは毎tick、デジタルは、舵とペダルと同じく、period_ticks ごとにだけ決める（間は、押したまま）
  反応の遅れ    ここまでの答えを、待ち行列に入れて、delay_ticks だけ前の答えを出す
  後退          ギアが後退なら、待たずに、アクセルだけを踏む（前進へ戻る。後退に入ったまま、下がり続けない）
目標速度は、車の限界（車の項目の pace）を grip 倍に下げて、理想ラインの上で計算した表（cp_core/ideal_line.py）。点の間は、線形に補う。
アナログの出力は、操作補正の遊びと、全倒しの線を逆算して、入力フレームに入れる（出した量が、そのまま効くように。応答カーブは、道具の走らせ方で
直線）。舵の上限は、操作補正の状態の値（緩和で広がった分も含む）。0なら（世界の始まりと、コース中央へ戻した直後）、車の最大舵角。
式の値（下の定数）は、設計時の試作（spikes/assist/sim.py の Driver）から。主の試作で変えた所：狙う点の下限（6 m → 10 m）、アナログの舵の式
（6.0 × η → 要る舵角 ÷ 舵の上限）、デジタルの判断の始まりのずれ（乱数 → 種を period_ticks で割った余り）、止まりかけのデジタルの舵。足した所：
外へ出たら離す、膨らんだら離す、止まる前にブレーキを離す、後退から戻る、前輪で駆動する車の舵（FRONT_DRIVE_GAIN）。
"""
import math
import random
from collections import deque
from dataclasses import dataclass

import input_reference

from cp_core.fixed_loop import TICK_HZ  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.ideal_line import IdealLine, SpeedProfile, limits_from_spec, speed_profile  # noqa: E402
from cp_core.input_frame import InputFrame  # noqa: E402
from cp_core.track import SURFACE_ASPHALT, SURFACE_KERB  # noqa: E402
from cp_core.vehicle import GRAVITY, REVERSE  # noqa: E402

DT = 1.0 / TICK_HZ  # 1 tick（秒）
ON_ROAD = (SURFACE_ASPHALT, SURFACE_KERB)  # 道の内とみなす路面。道具 drive の、脱輪の数え方も、これを使う
WHEELS_OFF = 2  # この数以上の輪が、道の外にあれば、アクセルを離す
# --- 狙う点と、要る舵角 ---
# グリップを1.25倍に上げたとき（段1の2回目の試走の後）、0.9から0.85へ直した。同じコーナーを約1.12倍（√1.25）の速さで走るので、時間のままだと、遠くを狙って内へ
# 切り込む。滑り角の見込みも、同じ横の力を出す滑り角が小さくなった分だけ、0.03から0.024へ直した。デジタルの、ずれ7通り × 計時14周の実測：0.8では、カザネに2件、アラシに
# 5件の事故、0.85では、4車種とも0件（直す前の車と値も、0件）。
LOOK_S = 0.85  # 狙う点までの時間（秒）
LOOK_MIN_M, LOOK_MAX_M = 10.0, 30.0  # 狙う点までの距離の範囲（m）
UNDERSTEER = 0.024  # 滑り角の分として、要る舵角へ足す係数（rad ÷ 重力加速度の倍数）
# 前輪で駆動する車（前軸の取り分が1なら、前輪駆動）は、アクセルを踏むと、前輪の横の力が減って、外へ逃げる。その分だけ、要る舵角を、大きく見る。
# デジタルのツバメとアラシ（ずれ7通り × 計時6周）の事故は、0で4件、0.2〜0.4で0件、0.5で2件、0.7で7件、1.0で40件（大きいほど、曲がりの内へ
# 切りすぎて、T1とT6で外へ出る）。0件の範囲の、真ん中を置いた（段1 区切り4）。
FRONT_DRIVE_GAIN = 0.3
# 車体の滑り角が、これを超えたら、滑っていると見る（約9度）。小さいと、わずかな滑りに、長く逆へ切りすぎて、反対側へ振れる。離す決めを判断の刻みに
# 合わせ、横滑り防止を入れた後の、デジタルの実測：ずれ7通り × 計時6周では、0.09、0.12、0.15、0.20のどれでも、事故0。シロガネが2輪を路肩へ落とす
# 回数は、0.09で9回、ほかは0回。長い回（種1〜3 × 計時10周）では、0.09で、アラシがT6で外へ出て、壁に1回当たる（0.15では、事故0）。（段1 区切り4）
SLIDE_RAD = 0.15
SLIDE_MIN_M_S = 5.0  # 同じく、速さの下限
# --- 減速の要求と、いまの目標 ---
AHEAD_M = (4.0, 10.0, 20.0, 35.0, 55.0)  # 目標速度を見る、先の距離（m）
TARGET_S = 0.10  # いまの目標速度は、この秒数だけ先の値
# --- アナログ操作 ---
WHEEL_GAIN = 1.5  # 要る舵角 ÷ 舵の上限 に掛ける
HAND_TIME_S = 0.4  # 手のぶれの時定数（秒）
BRAKE_FROM = 1.0  # 減速の要求が、これ（m/s²）を超えたら、ブレーキ
GAS_BASE, GAS_PER_M_S = 0.25, 0.4  # 目標より遅いときのアクセル。底の量と、遅い分（m/s）に掛ける量
GAS_SIDE, GAS_SIDE_END, GAS_SIDE_MIN = 1.6, 1.05, 0.15  # 横の使用率での、アクセルの上限 max(MIN, SIDE × (END − 使用率))
GAS_KEEP = 0.1  # 目標より速く、ブレーキも要らないときのアクセル
# --- デジタル操作 ---
KEY_WHEEL_FROM = 0.15  # (要る舵角 − いまの舵角) ÷ 舵の上限 が、これを超えたら、その向きのキーを押す
KEY_SLOW_M_S, KEY_SLOW_RAD = 3.0, 0.5  # 止まりかけで、狙う点が、これより横にあれば、舵角でなく、η の向きで決める
KEY_BRAKE_ON, KEY_BRAKE_KEEP = 0.75, 0.30  # 減速の要求が、制動の目安の、この割合を超えたら踏む（踏み始めと、踏み続け）
KEY_GAS_SLOWER_M_S = 0.3  # 目標より、これ以上遅ければ、アクセル
KEY_GAS_REQUEST_MAX = 1.0  # 減速の要求（m/s²）が、これ未満なら
KEY_GAS_SIDE_MAX = 0.80  # 横の使用率が、これ未満なら
# --- どちらの操作でも ---
WIDE_STEER, WIDE_M, WIDE_MIN_M_S = 0.9, 1.0, 8.0  # 膨らんだ：舵が上限のこの割合を超え、狙う線よりこの距離（m）以上外側で、この速さより速い
STOP_BRAKE_M_S = 2.0  # これ未満の速さでは、ブレーキを踏まない（止まってから踏み続けると、後退に入る）
START_ANALOG, START_DIGITAL = 0.6, 1.0  # 待ち行列が埋まるまでの、アクセルの量


@dataclass(frozen=True, slots=True, kw_only=True)
class DriverConfig:
    """運転役の設定。書き換えられない。作るときに、型と範囲を検査する。"""

    analog: bool  # 真ならアナログ操作、偽ならデジタル操作
    grip: float  # グリップの使い方。車の限界（横と制動）の、どこまでを使うか（0より大きく、1まで）
    seed: int  # 種（0以上）。アナログは手のぶれ、デジタルは判断の刻みのずれ（period_ticks で割った余り）に効く
    delay_ticks: int = 6  # 反応の遅れ（tick）
    noise: float = 0.03  # 手のぶれの標準偏差（スティックの全域に対する割合。アナログだけ）
    period_ticks: int = 7  # 判断の刻み（tick。デジタルだけ）

    def __post_init__(self) -> None:
        if type(self.analog) is not bool:
            raise ValueError(f"analog must be true or false, got {self.analog!r}")
        for name, least in (("seed", 0), ("delay_ticks", 0), ("period_ticks", 1)):
            value = getattr(self, name)
            if type(value) is not int or value < least:
                raise ValueError(f"{name} must be an integer of {least} or more, got {value!r}")
        if type(self.grip) is not float or not 0.0 < self.grip <= 1.0:
            raise ValueError(f"grip must be a float above 0 and up to 1, got {self.grip!r}")
        if type(self.noise) is not float or not 0.0 <= self.noise <= 1.0:
            raise ValueError(f"noise must be a float in 0..1, got {self.noise!r}")


def clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def ideal_of(sim) -> IdealLine:
    """世界のコースの、理想ライン。コースの項目は、道具が読んだ定義データから引く（世界は、コースの表しか持たない）。"""
    return IdealLine(sim.track, input_reference.load_data().entry("tracks", sim.track_id))


def profile_of(sim, line: IdealLine, grip: float) -> SpeedProfile:
    """世界の車が、限界（横と制動）を grip 倍に下げて、理想ラインを走るときの、目標速度の表と、1周の時間。"""
    return speed_profile(sim.track, line, limits_from_spec(sim.spec, grip))


class Driver:
    """運転役1人。世界1つにつき、1つ作る（待ち行列、手のぶれ、押しているキーを持つ）。"""

    def __init__(self, config: DriverConfig) -> None:
        if type(config) is not DriverConfig:
            raise TypeError(f"Driver takes a DriverConfig, got {type(config).__name__}")
        self.config = config
        self._sim = None  # 走らせている世界。最初の decide() で決まる
        self._line = None  # 理想ライン
        self._speeds = ()  # 目標速度（m/s）。コースの表の点ごと
        self._side_limit = 0.0  # 車の横の限界（m/s²）
        self._brake_guide = 0.0  # 制動の目安（m/s²）
        self._rng = random.Random(config.seed)
        self._queue = deque()  # 反応の遅れの待ち行列。中は (舵, アクセル, ブレーキ)
        self._hand = 0.0  # いまの手のぶれ（アナログ）
        self._keys = (0, 0, 0)  # 押しているキー（デジタル）。(舵, アクセル, ブレーキ)
        self._count = config.seed % config.period_ticks  # 判断の刻みの数え（始まりのずれを含む）

    def _take(self, sim) -> None:
        """最初の decide() で、世界の車とコースから、理想ラインと目標速度を作る（毎tickは、作らない）。"""
        grip = self.config.grip
        self._sim, self._line = sim, ideal_of(sim)
        self._speeds = profile_of(sim, self._line, grip).speeds
        self._side_limit = sim.spec.pace_lateral_g * GRAVITY
        self._brake_guide = grip * sim.spec.pace_brake_g * GRAVITY

    def target_speed(self, s: float) -> float:
        """コースに沿った距離 s（m。1周で折り返す）の、目標速度（m/s）。表の点の間は、線形に補う。"""
        speeds, course = self._speeds, self._sim.track
        f = (s % course.length) / course.ds
        i = int(f)
        here, there = speeds[i % course.n], speeds[(i + 1) % course.n]
        return here + (f - i) * (there - here)

    def decide(self, sim) -> InputFrame:
        """このtickの入力フレーム。1 tickに1回、sim.step() の前に呼ぶ。"""
        if self._sim is None:
            self._take(sim)
        elif sim is not self._sim:
            raise ValueError("a Driver drives one world: make another one for this world")
        car, speed = sim.car, sim.car.speed
        limit = sim.control.limit or sim.spec.max_steer  # 舵の上限（rad）
        aim, wanted = self._wheel(sim)
        side = abs(car.ay) / self._side_limit  # 横の使用率
        request = max(0.0, max((speed * speed - self.target_speed(sim.s + ahead) ** 2) / (2.0 * ahead) for ahead in AHEAD_M))
        slower = self.target_speed(sim.s + speed * TARGET_S) - speed  # 目標より遅い分（m/s）
        if self.config.analog:
            steer, throttle, brake = self._analog(sim, wanted / limit, request, slower, side)
            throttle, brake = self._let_go(sim, limit, throttle, brake)
        else:
            steer, throttle, brake = self._digital(sim, limit, aim, (wanted - car.steer) / limit, request, slower, side)
        self._queue.append((steer, throttle, brake))
        if len(self._queue) > self.config.delay_ticks:
            steer, throttle, brake = self._queue.popleft()
        else:
            steer, throttle, brake = 0, START_ANALOG if self.config.analog else START_DIGITAL, 0
        if car.gear == REVERSE:
            throttle, brake = 1, 0
        return self._frame(sim, steer, throttle, brake)

    def _wheel(self, sim) -> tuple:
        """狙う点への向きの差 η（rad）と、要る舵角（rad）。どちらも、左が正。"""
        car, speed = sim.car, sim.car.speed
        ahead = clamp(LOOK_S * speed, LOOK_MIN_M, LOOK_MAX_M)
        x, z, _ = sim.track.pose_at(sim.s + ahead, self._line.offset_at(sim.s + ahead))
        aim = math.remainder(math.atan2(z - car.z, x - car.x) - car.heading, 2.0 * math.pi)
        if abs(car.body_slip) > SLIDE_RAD and speed > SLIDE_MIN_M_S:
            return aim, aim
        bend = 2.0 * math.sin(aim) / ahead  # いまの向きから、狙う点を通る円の曲率
        return aim, (1.0 + FRONT_DRIVE_GAIN * sim.spec.front_drive) * (sim.spec.wheelbase * bend + UNDERSTEER * bend * speed * speed / GRAVITY)

    def _analog(self, sim, share: float, request: float, slower: float, side: float) -> tuple:
        """アナログ操作の (舵 −1〜1, アクセル, ブレーキ)。share は、要る舵角 ÷ 舵の上限。"""
        self._hand += -self._hand * DT / HAND_TIME_S + self._rng.gauss(0.0, 1.0) * self.config.noise * math.sqrt(2.0 * DT / HAND_TIME_S)
        steer = clamp(WHEEL_GAIN * share + self._hand, -1.0, 1.0)
        if request > BRAKE_FROM:
            return steer, 0.0, min(1.0, request * sim.spec.mass / sim.spec.brake_force)
        if slower > 0.0:
            return steer, min(1.0, GAS_BASE + GAS_PER_M_S * slower, max(GAS_SIDE_MIN, GAS_SIDE * (GAS_SIDE_END - side))), 0.0
        return steer, GAS_KEEP, 0.0

    def _digital(self, sim, limit: float, aim: float, error: float, request: float, slower: float, side: float) -> tuple:
        """デジタル操作の (舵 −1・0・1, アクセル 0・1, ブレーキ 0・1)。period_ticks ごとに決め直し（離す決めも）、間は、押したまま。

        limit は舵の上限（rad）、error は、(要る舵角 − いまの舵角) ÷ 舵の上限。
        """
        turn, self._count = self._count % self.config.period_ticks == 0, self._count + 1
        if not turn:
            return self._keys
        if sim.car.speed < KEY_SLOW_M_S and abs(aim) > KEY_SLOW_RAD:
            error = 2.0 * aim
        steer = 1 if error > KEY_WHEEL_FROM else -1 if error < -KEY_WHEEL_FROM else 0
        throttle = brake = 0
        if request > (KEY_BRAKE_KEEP if self._keys[2] == 1 else KEY_BRAKE_ON) * self._brake_guide:
            brake = 1
        elif slower > KEY_GAS_SLOWER_M_S and request < KEY_GAS_REQUEST_MAX and side < KEY_GAS_SIDE_MAX:
            throttle = 1
        self._keys = (steer, *self._let_go(sim, limit, throttle, brake))
        return self._keys

    def _let_go(self, sim, limit: float, throttle, brake) -> tuple:
        """離す決め。返すのは (アクセル, ブレーキ)。道の外か、膨らんでいる間は、アクセルを離す。止まりかけでは、ブレーキを離す。"""
        if self._off_road(sim) or self._running_wide(sim, limit):
            throttle = 0
        if sim.car.speed < STOP_BRAKE_M_S:
            brake = 0
        return throttle, brake

    @staticmethod
    def _off_road(sim) -> bool:
        """2つ以上の輪が、舗装と縁石の外にあるか。"""
        return sum(name not in ON_ROAD for name in sim.wheel_surfaces) >= WHEELS_OFF

    def _running_wide(self, sim, limit: float) -> bool:
        """舵を上限の近くまで切っているのに、狙う線より、曲がりの外側へ、膨らんでいるか。"""
        steer = sim.car.steer
        if abs(steer) <= WIDE_STEER * limit or sim.car.speed <= WIDE_MIN_M_S:
            return False
        gap = sim.lateral - self._line.offset_at(sim.s)  # 狙う線からのずれ（左が正）
        return gap * steer < 0.0 and abs(gap) >= WIDE_M

    def _frame(self, sim, steer, throttle, brake) -> InputFrame:
        """出す量を、入力フレームにする。アナログは、操作補正の遊びと、全倒し（全踏み）の線を逆算する。"""
        if not self.config.analog:
            return InputFrame(steer_digital=int(steer), throttle_digital=int(throttle), brake_digital=int(brake))
        params = sim.control_params

        def pedal(amount: float) -> float:
            return params.pedal_dead + amount * (params.pedal_full - params.pedal_dead) if amount > 0.0 else 0.0

        stick = math.copysign(params.stick_dead + abs(steer) * (params.steer_full - params.stick_dead), steer) if steer else 0.0
        return InputFrame(steer_analog=stick, throttle_analog=pedal(throttle), brake_analog=pedal(brake))
