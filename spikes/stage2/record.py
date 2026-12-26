# 段2の設計で使った、記録の大きさとずれの測り（2026-12-26）。
# 使い方：python3 spikes/stage2/record.py <車の id> <analog|digital> <周の数> <グリップの使い方>
#   例：python3 spikes/stage2/record.py shirogane digital 4 0.72
#        python3 spikes/stage2/record.py roads     … 前回の区間なしの照会が、別の道を答える所を数える（2コース）
# 出すもの：設計4.1の14バイトの大きさ（圧縮の前と後）、直線でつないだずれ、位置と向きから引き直したずれ、位置の差から出した速さのずれ。
# 出荷するコードと道具を読むだけ。何も書かない。結果は out.txt。
import math
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "clipping_point")]
import input_reference  # noqa: E402
from driver import Driver, DriverConfig  # noqa: E402

from cp_core import audio_model, car_shape, track  # noqa: E402
from cp_core.sim import Sim  # noqa: E402

G, TRACK_ID, MARGIN_M = 9.80665, "akane_short", 2.0
WIDE = ("x", "z", "heading")  # 2バイトの欄
ORDER = {"x": 2, "z": 2, "heading": 2, "accel_long": 1, "accel_lat": 1, "steer": 1, "rpm": 1, "flags": 0, "pedal": 0, "tyre": 0, "turn": 1}  # 差分を取る回数


def small(value: float, step: float) -> int:
    return max(-127, min(127, round(value / step))) & 255


def bounds(course) -> tuple:
    points = []
    for i in range(course.n):
        x, z, heading, _, _, left, right = course.sample(i)
        points += [(x - left * math.sin(heading), z + left * math.cos(heading)), (x + right * math.sin(heading), z - right * math.cos(heading))]
    xs, zs = [p[0] for p in points], [p[1] for p in points]
    return min(xs) - MARGIN_M, max(xs) + MARGIN_M, min(zs) - MARGIN_M, max(zs) + MARGIN_M


def packed(name: str, column: list) -> bytes:
    """差分 → ジグザグ → （2バイトの欄は）下位の列、上位の列。"""
    top = 65536 if name in WIDE else 256
    for _ in range(ORDER[name]):
        column = [column[0]] + [(b - a) % top for a, b in zip(column, column[1:])]
    if ORDER[name]:
        column = [(v << 1) if v < top // 2 else ((top - v) << 1) - 1 for v in column]
    return bytes(v & 255 for v in column) + (bytes(v >> 8 for v in column) if name in WIDE else b"")


def report(label: str, errors: list, unit: str) -> None:
    errors.sort()
    print(f"  {label}：最大 {errors[-1]:.4f} {unit}、99% {errors[int(len(errors) * 0.99)]:.4f}")


def run(car_id: str, analog: bool, laps: int, grip: float) -> None:
    data = input_reference.load_data()
    sim = Sim(0, data, car_id, TRACK_ID, input_reference.tool_options())
    shape = car_shape.build_car_shape(data.entry("cars", car_id))
    driver = Driver(DriverConfig(analog=analog, grip=grip, seed=2))
    x0, x1, z0, z1 = bounds(sim.track)
    rows, done = [], 0
    while done <= laps and len(rows) < 6000 * (laps + 1):
        sim.step(driver.decide(sim))
        car, command, look = sim.car, sim.command, car_shape.car_look_of(sim, shape)
        done += sum(event.kind in ("lap", "void_lap") for event in sim.lap_events)
        use = audio_model.slip_use(car, sim.wheel_surfaces)
        rows.append({
            "x": car.x, "z": car.z, "heading": car.heading, "steer": car.steer, "rpm": car.rpm, "gear": car.gear, "speed": car.speed,
            "accel_long": car.axf / G, "accel_lat": car.ayf / G, "brake": look.brake, "abs": command.abs_active, "tcs": command.tcs_active, "counter": command.counter,
            "throttle": 0.0 if car.shift_left > 0 else command.throttle, "kerb": track.SURFACE_KERB in sim.wheel_surfaces if hasattr(track, "SURFACE_KERB") else "kerb" in sim.wheel_surfaces,
            "amount": max(0.0, min(1.0, (use - 0.97) / 0.5)), "slip": car.body_slip if car.speed > 8.0 else 0.0, "height": sim.height, "pitch": sim.pitch, "roll": sim.roll,
        })
    kept = rows[::3]
    columns = {
        "x": [round((r["x"] - x0) / (x1 - x0) * 65535) for r in kept], "z": [round((r["z"] - z0) / (z1 - z0) * 65535) for r in kept],
        "heading": [round(r["heading"] / math.tau * 65536) % 65536 for r in kept],
        "accel_long": [small(r["accel_long"], 0.0125) for r in kept], "accel_lat": [small(r["accel_lat"], 0.0125) for r in kept], "steer": [small(r["steer"], 0.005) for r in kept],
        "rpm": [round(math.log(max(600.0, min(8400.0, r["rpm"])) / 600.0) / math.log(14.0) * 255) for r in kept],
        "flags": [max(0, r["gear"]) | r["brake"] << 3 | r["abs"] << 5 | r["tcs"] << 6 | r["counter"] << 7 for r in kept],
        "pedal": [round(r["throttle"] * 15) | r["kerb"] << 4 for r in kept], "tyre": [round(r["amount"] * 254) for r in kept],
        "turn": [small(max(-0.5236, min(0.5236, r["slip"])), math.radians(0.25)) for r in kept],
    }
    raw = b"".join(packed(name, column) for name, column in columns.items())
    small_kb, seconds = len(zlib.compress(raw, 6)) / 1000, len(rows) / 60
    print(f"{car_id} {'analog' if analog else 'digital'} {grip}：{seconds:.0f}秒、{len(raw) // len(kept)}バイト/回分、圧縮の前 {len(raw) / 1000:.1f} KB、後 {small_kb:.1f} KB（{small_kb * 1000 / len(raw):.2f}）、10分で {small_kb / seconds * 600:.0f} KB")
    print(f"  刻み：x {(x1 - x0) / 65.535:.2f} mm、z {(z1 - z0) / 65.535:.2f} mm。最大の回転数 {max(r['rpm'] for r in rows):.0f}、加速度 {max(abs(r['accel_long']) for r in rows):.2f} g、{max(abs(r['accel_lat']) for r in rows):.2f} g")
    place, heading, steer = [], [], []
    for i in range(0, len(rows) - 3, 3):
        a, b = rows[i], rows[i + 3]
        for k in (1, 2):
            real, t = rows[i + k], k / 3
            place.append(1000 * math.hypot(a["x"] + (b["x"] - a["x"]) * t - real["x"], a["z"] + (b["z"] - a["z"]) * t - real["z"]))
            heading.append(math.degrees(abs(math.remainder(a["heading"] + math.remainder(b["heading"] - a["heading"], math.tau) * t - real["heading"], math.tau))))
            steer.append(math.degrees(abs(a["steer"] + (b["steer"] - a["steer"]) * t - real["steer"])))
    report("直線でつないだ位置", place, "mm")
    report("直線でつないだ向き", heading, "度")
    report("直線でつないだ舵", steer, "度")
    back = [(x0 + columns["x"][i] / 65535 * (x1 - x0), z0 + columns["z"][i] / 65535 * (z1 - z0), columns["heading"][i] / 65536 * math.tau) for i in range(len(kept))]
    height, slope, speed = [], [], []
    for i, ((x, z, h), r) in enumerate(zip(back, kept)):
        query = sim.track.query(x, z)
        along, across = sim.track.slopes(query, h)
        height.append(1000 * abs(query.height - r["height"]))
        slope.append(math.degrees(max(abs(math.atan(along) - r["pitch"]), abs(math.atan(across) - r["roll"]))))
        if 0 < i < len(kept) - 1:
            (ax, az, _), (bx, bz, _) = back[i - 1], back[i + 1]
            speed.append(3.6 * abs(math.hypot(bx - ax, bz - az) / 0.1 - r["speed"]))
    report("引き直した高さ", height, "mm")
    report("引き直した路面の傾き", slope, "度")
    report("位置の差から出した速さ", speed, "km/h")


def roads() -> None:
    """壁の内（車の半幅の分だけ内側）の全部で、前回の区間なしの照会が、同じ道を答えるか。"""
    data = input_reference.load_data()
    for ident in ("akane_short", "test_loop"):
        course, count, wrong = track.build_track(data.entry("tracks", ident)), 0, 0
        for i in range(course.n):
            s, walls = i * course.ds, course.sample(i)[5:7]
            for sign, wall in zip((1.0, -1.0), walls):
                for step in range(int((wall - 0.9) / 0.5) + 1):
                    x, z, _ = course.pose_at(s, sign * 0.5 * step)
                    count += 1
                    wrong += abs(math.remainder(course.query(x, z).s - s, course.length)) > 25.0
        print(f"{ident}：{count}点、別の道 {wrong}点")


if __name__ == "__main__":
    if sys.argv[1:] == ["roads"]:
        roads()
    else:
        run(sys.argv[1], sys.argv[2] == "analog", int(sys.argv[3]), float(sys.argv[4]))
