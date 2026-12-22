"""理想ラインの読みと、目標速度、理想のラップ（純Python）。決まりは docs/design/stage1.md の「理想ラインと目標速度」。
元は、設計時の試作（spikes/track/track.py の speed_profile と、spikes/assist/sim.py の make_profile）。

理想ライン（IdealLine）：定義データに焼いてある横のずれ（コースの項目の ideal）を読むだけ。計算して焼くのは tools/claude/ideal_bake.py。
目標速度（speed_profile）：理想ラインの上で、車の限界（PaceLimits）のまま走ったときの、コースの表の点ごとの速さ。
  (1) 曲率から、横の限界で曲がれる速さの上限を出す
  (2) いちばん遅い点から、前向きに1周：加速できる速さまでに抑える（横に使った残りの駆動の限界と、出力の、小さいほうから、空気抵抗と転がり抵抗を引く）
  (3) 後ろ向きに1周：止まれる速さまでに抑える（横に使った残りの制動の限界に、空気抵抗と転がり抵抗を足す）。(2) と (3) を、2度くり返す
理想のラップ：その速さで1周する時間。その車の値で走れる、いちばん速い目安。運転役のラップの条件（この値の何倍まで）と、車どうしの速さの差を見るのに使う。
計算の置き方（出力に掛ける割合、最高速の上限、質量は車だけ）は、試作のまま、ここに定数で持つ。変えると、理想のラップの意味が変わり、
運転役のラップの条件の倍率も、決め直しになる。車ごとの限界（横、制動、駆動）は、車の項目の pace。
割り切り：目標速度に、勾配とバンクを入れない（アカネ・ショートは、勾配が最大1.4%、バンクが最大3度で、差は小さい見込み）。見直す時：カスミ・ヒルズを足すとき。
計算は、1回にデスクトップ版で約2ミリ秒。毎tickは呼ばず、レースの開始時に1度計算して持つ。
"""
from math import hypot, sqrt
from typing import NamedTuple

from cp_core.vehicle import GRAVITY

POWER_USE = 0.92  # 最高出力のうち、加速に使える割合（変速の間と、最高出力の回転数から外れている分。試作の値）
SPEED_CAP_M_S = 75.0  # 目標速度の上限（m/s。時速270 km。試作の値）
MIN_POWER_SPEED_M_S = 3.0  # 出力を駆動力に直すときの、速さの下限（m/s。0で割らないための守り）
MIN_LAP_SPEED_M_S = 0.5  # 理想のラップを足すときの、速さの下限（m/s。駆動が転がり抵抗に負ける値の車でも、0で割らないための守り）
CURVATURE_BASE = 2  # 理想ラインの曲率を、前後いくつ離れた点との3点で測るか
PASSES = 2  # 前向きと後ろ向きの計算の、くり返しの数（1周の継ぎ目が落ち着くまで）


class IdealLine:
    """理想ライン。焼いてある横のずれを、コースに沿った距離で引く。"""

    __slots__ = ("_length", "_offsets")

    def __init__(self, track, entry: dict) -> None:
        """track はコースの表、entry は同じコースの項目（定義データの、読み込み検査を通ったもの）。"""
        self._length = track.length
        self._offsets = tuple(float(offset) for offset in entry["ideal"]["offsets_m"])  # 1周を等しく割った点の、横のずれ（左が正）

    def offset_at(self, s: float) -> float:
        """コースに沿った距離 s（m。1周で折り返す）の所の、横のずれ（m。左が正）。点の間は、直線で補う。"""
        offsets = self._offsets
        count = len(offsets)
        f = (s % self._length) / self._length * count
        i = min(int(f), count - 1)
        here, there = offsets[i], offsets[i + 1 if i + 1 < count else 0]
        return here + (f - i) * (there - here)


class PaceLimits(NamedTuple):
    """目標速度の計算に使う、車の限界。"""

    lateral_g: float  # 横の限界（重力加速度の倍数）
    brake_g: float  # 制動の限界（同じ）
    traction_g: float  # 駆動の限界（同じ）
    power_w: float  # 加速に使える出力（W）
    mass: float  # 質量（kg）
    drag_k: float  # 空気抵抗（N ÷ (m/s)²）
    rolling: float  # 転がり抵抗（N）
    speed_cap: float  # 速さの上限（m/s）


class SpeedProfile(NamedTuple):
    """目標速度と、理想のラップ。"""

    speeds: tuple  # コースの表の点ごとの、目標速度（m/s）。並びと数は、表の点と同じ
    lap_s: float  # 理想のラップ（秒）


def limits_from_spec(spec, skill: float = 1.0) -> PaceLimits:
    """車の値（cp_core.vehicle の CarSpec）から、限界を作る。skill は、限界をどこまで使うか（1で全部）。横と制動に掛け、駆動には掛けない。"""
    return PaceLimits(
        lateral_g=skill * spec.pace_lateral_g, brake_g=skill * spec.pace_brake_g, traction_g=spec.pace_traction_g,
        power_w=spec.power_w * spec.efficiency * POWER_USE, mass=spec.mass, drag_k=spec.drag_k, rolling=spec.rolling_force, speed_cap=SPEED_CAP_M_S,
    )


def speed_profile(track, line: IdealLine, limits: PaceLimits) -> SpeedProfile:
    """理想ライン line の上の、目標速度と、理想のラップ。track はコースの表、limits は車の限界。"""
    n = track.n
    points = [track.pose_at(index * track.ds, line.offset_at(index * track.ds))[:2] for index in range(n)]
    steps = [hypot(points[(i + 1) % n][0] - points[i][0], points[(i + 1) % n][1] - points[i][1]) for i in range(n)]  # 次の点までの長さ
    lateral, brake, traction = limits.lateral_g * GRAVITY, limits.brake_g * GRAVITY, limits.traction_g * GRAVITY
    power, drag, rolling = limits.power_w / limits.mass, limits.drag_k / limits.mass, limits.rolling / limits.mass
    bends = [abs(_curvature(points[i - CURVATURE_BASE], points[i], points[(i + CURVATURE_BASE) % n])) for i in range(n)]
    speeds = [min(limits.speed_cap, sqrt(lateral / bend)) if bend > 1e-9 else limits.speed_cap for bend in bends]
    slowest = speeds.index(min(speeds))

    def spare(speed: float, bend: float) -> float:
        """横に使った残り。前後に使える割合（0〜1）。"""
        used = speed * speed * bend / lateral
        return sqrt(1.0 - used * used) if used < 1.0 else 0.0

    for _ in range(PASSES):
        for k in range(n):  # 前向き。加速できる速さまで
            i = (slowest + k) % n
            j = (i + 1) % n
            speed = speeds[i]
            gain = min(power / max(speed, MIN_POWER_SPEED_M_S), traction * spare(speed, bends[i])) - drag * speed * speed - rolling
            speeds[j] = min(speeds[j], sqrt(max(0.0, speed * speed + 2.0 * gain * steps[i])))
        for k in range(n):  # 後ろ向き。次の点の速さまで、落とせる速さまで
            j = (slowest - k) % n
            i = (j - 1) % n
            speed = speeds[j]
            loss = brake * spare(speed, bends[j]) + drag * speed * speed + rolling
            speeds[i] = min(speeds[i], sqrt(speed * speed + 2.0 * loss * steps[i]))
    lap_s = sum(steps[i] / max(MIN_LAP_SPEED_M_S, 0.5 * (speeds[i] + speeds[(i + 1) % n])) for i in range(n))
    return SpeedProfile(tuple(speeds), lap_s)


def _curvature(a: tuple, b: tuple, c: tuple) -> float:
    """3点を通る円の曲率（1/m）。左へ曲がるとき正。"""
    x1, z1 = b[0] - a[0], b[1] - a[1]
    x2, z2 = c[0] - b[0], c[1] - b[1]
    x3, z3 = c[0] - a[0], c[1] - a[1]
    spread = hypot(x1, z1) * hypot(x2, z2) * hypot(x3, z3)
    return 2.0 * (x1 * z2 - z1 * x2) / spread if spread > 1e-12 else 0.0
