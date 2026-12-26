# 段2の設計で使った、壁に当たった前後の、再生のずれの測り（2026-12-26）。設計5.5の、当たった前後の線を置くための値。
# 使い方：python3 spikes/stage2/hits.py
# アカネ・ショートの直線で、壁の近くに、速さと角度と距離を変えて車を置き、壁に当てる。録る位相（3 tickのうちのどこか）を3通りずつ試す。
# ずれは、当たった速さ（壁に向かう速さ）で1 tickに進む距離に対する割合で出す。1回の当たりだけで線を置くと、録る位相の偶然に頼るため。
# 出荷するコードと道具を読むだけ。何も書かない。結果は out.txt。
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "clipping_point")]
import input_reference  # noqa: E402

from cp_core.options import StartSpec  # noqa: E402

BEFORE, AFTER = 6, 12  # 当たった前後の幅（tick）
CARS = ("shirogane", "kazane")
SPEEDS = (6.0, 9.0, 14.0, 20.0, 30.0, 45.0)  # 置く速さ（m/s）
ANGLES = (8.0, 20.0, 45.0, 80.0)  # 壁への角度（度）
GAPS = tuple(2.0 + 0.137 * k for k in range(8))  # 車から壁までの距離（m）。当たるtickの中の位置を、ばらけさせる


def main() -> None:
    worst, count = {}, 0
    for car_id in CARS:
        sim = input_reference.make_sim(0, None, StartSpec(car=car_id, track="akane_short", options=input_reference.tool_options()))
        quiet = input_reference.frame_at(None, 0)
        for speed in SPEEDS:
            for angle in ANGLES:
                for gap in GAPS:
                    s = 100.0 + 0.31 * gap
                    x, z, heading = sim.track.pose_at(s, sim.track.side_at(s, "L")[2] - gap)
                    sim.place_car(x, z, heading + math.radians(angle), speed)
                    rows = []
                    for _ in range(150):
                        sim.step(quiet)
                        car = sim.car
                        rows.append((car.x, car.z, car.heading, car.speed, sim.impact, car.rpm / sim.spec.redline_rpm))
                        if any(row[4] > 0.0 for row in rows[:-AFTER - 6]):
                            break
                    hits = [i for i, row in enumerate(rows) if row[4] >= 1.0]
                    if not hits or hits[0] < BEFORE:
                        continue
                    hit, count = hits[0], count + 1
                    impact = rows[hit][4]
                    for phase in range(3):
                        for i in range(max(3, hit - BEFORE), min(len(rows) - 4, hit + AFTER)):
                            back = (i - phase) % 3
                            a, b, t, real = rows[i - back], rows[i - back + 3], back / 3, rows[i]
                            off = math.hypot(a[0] + (b[0] - a[0]) * t - real[0], a[1] + (b[1] - a[1]) * t - real[1])
                            turn = math.degrees(abs(math.remainder(a[2] + math.remainder(b[2] - a[2], math.tau) * t - real[2], math.tau)))
                            found = {"位置（1 tickの距離に対する割合）": off / (impact / 60.0), "位置 mm": 1000 * off, "向き 度": turn, "回転数（千分率）": 1000 * abs(a[5] + (b[5] - a[5]) * t - real[5])}
                            if back == 0:
                                made = math.hypot(rows[i + 3][0] - rows[i - 3][0], rows[i + 3][1] - rows[i - 3][1]) / 0.1
                                name = "速さ（当たった速さに対する割合。前後3 tick）" if abs(i - hit) <= 3 else "速さ km/h（ほか）"
                                found[name] = abs(made - real[3]) / impact if abs(i - hit) <= 3 else 3.6 * abs(made - real[3])
                            for name, value in found.items():
                                worst.setdefault(name, []).append((value, impact, angle, phase, i - hit))
    print(f"当たり {count} 回（車 {len(CARS)}、速さ {len(SPEEDS)}、角度 {len(ANGLES)}、距離 {len(GAPS)}）× 録る位相3通り")
    for name, values in worst.items():
        values.sort()
        value, impact, angle, phase, after = values[-1]
        print(f"  {name}：最大 {value:.3f}（当たった速さ 毎秒{impact:.1f} m、角度 {angle:.0f} 度、当たってから {after} tick）、99% {values[int(0.99 * (len(values) - 1))][0]:.3f}")


main()
