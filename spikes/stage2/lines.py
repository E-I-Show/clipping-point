# 段2の設計で使った、再生のずれの測り（2026-12-26）。設計5.5の線を置くための値。
# 使い方：python3 spikes/stage2/lines.py
# 筋書き3本（指紋の筋書きのうち、設計が使うもの）と、縁石とスキールを通す速い周回を回し、3 tickごとに残した値から、間のtickを作り直して、世界の値と比べる。
# 比べるもの：位置、向き、回転数、位置の差から出した速さ、車体の揺れ、舵、カメラを回す角。変速の前後、壁に当たった前後は、分けて数える。
# 続く長さ：作動の印、尾灯、縁石、スキール、走行音が、何tick続いたか（3 tick未満で消えるものは、録るtickに当たらないことがある）。
# 出荷するコードと道具を読むだけ。何も書かない。結果は out.txt。
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "clipping_point")]
import fingerprint  # noqa: E402
import input_reference  # noqa: E402
from driver import Driver, DriverConfig  # noqa: E402

from cp_core import audio_model, camera, car_shape  # noqa: E402

DATA = input_reference.load_data()
CHASE = camera.spec_from_entry(DATA.entry("cameras", camera.CHASE))
SHIFT_NEAR, HIT_BEFORE, HIT_AFTER = 4, 6, 12  # 分けて数える幅（tick）


class Listener:
    """tickごとの、世界の値の控え。"""

    def __init__(self, sim) -> None:
        self.sim, self.turn, self.rows = sim, 0.0, []
        self.shape = car_shape.build_car_shape(DATA.entry("cars", sim.car_id))
        self.model = audio_model.AudioModel(audio_model.values_from_entry(DATA.entry("audio", audio_model.DEFAULT_SET)))

    def after(self, gear_before: int) -> None:
        sim, car, command = self.sim, self.sim.car, self.sim.command
        self.turn = camera.follow_slip(CHASE, self.turn, car.vx, car.vy)
        look, tyre = car_shape.car_look_of(sim, self.shape), self.model._tyre(car, sim.wheel_surfaces)
        self.rows.append({
            "x": car.x, "z": car.z, "heading": car.heading, "rpm": car.rpm, "speed": car.speed, "steer": car.steer, "pitch": look.pitch, "roll": look.roll, "turn": self.turn,
            "gear": car.gear, "shifted": car.gear != gear_before, "hit": sim.impact, "redline": sim.spec.redline_rpm,
            "尾灯": look.brake, "ABS": command.abs_active, "TCS": command.tcs_active, "カウンター": command.counter,
            "縁石": "kerb" in sim.wheel_surfaces and car.speed >= 2.0, "スキール": self.model._skidding, "走行音": tyre is not None and not self.model._skidding,
            "events": [event.kind for event in sim.lap_events],
        })


def report(label: str, rows: list) -> None:
    shifts = {i for i, row in enumerate(rows) if row["shifted"]}
    hits = {i for i, row in enumerate(rows) if row["hit"] > 0.0}
    near_shift = {i + k for i in shifts for k in range(-SHIFT_NEAR, SHIFT_NEAR + 1)}
    near_hit = {i + k for i in hits for k in range(-HIT_BEFORE, HIT_AFTER + 1)}
    worst = {}

    def note(name: str, i: int, error: float) -> None:
        where = "当たった前後" if i in near_hit else "変速の前後" if i in near_shift and name == "回転数" else "ふだん"
        worst.setdefault((name, where), []).append(abs(error))

    kept = [row for i, row in enumerate(rows) if (i + 1) % 3 == 0]
    for index in range(len(kept) - 1):
        a, b, first = kept[index], kept[index + 1], 3 * index + 2
        for k in range(3):
            i, t = first + k, k / 3
            real = rows[i]
            note("位置 mm", i, 1000 * math.hypot(a["x"] + (b["x"] - a["x"]) * t - real["x"], a["z"] + (b["z"] - a["z"]) * t - real["z"]))
            note("向き 度", i, math.degrees(math.remainder(a["heading"] + math.remainder(b["heading"] - a["heading"], math.tau) * t - real["heading"], math.tau)))
            for name, key, scale in (("舵 度", "steer", 57.2958), ("揺れ（前後）度", "pitch", 57.2958), ("揺れ（左右）度", "roll", 57.2958), ("回す角 度", "turn", 57.2958)):
                note(name, i, scale * (a[key] + (b[key] - a[key]) * t - real[key]))
            note("回転数", i, 1000 * (a["rpm"] + (b["rpm"] - a["rpm"]) * t - real["rpm"]) / real["redline"])
        if index:
            before = kept[index - 1]
            note("速さ km/h", first, 3.6 * (math.hypot(b["x"] - before["x"], b["z"] - before["z"]) / 0.1 - a["speed"]))
    print(f"{label}：{len(rows)} tick、変速 {len(shifts)}、当たり {len(hits)}（最大 毎秒{max((row['hit'] for row in rows), default=0.0):.1f} m）、周の出来事 {sum((row['events'] for row in rows), []).count('lap')}")
    for (name, where), errors in sorted(worst.items()):
        errors.sort()
        print(f"  {name}（{where}）：最大 {errors[-1]:.2f}、99% {errors[int(0.99 * (len(errors) - 1))]:.2f}")
    for name in ("尾灯", "ABS", "TCS", "カウンター", "縁石", "スキール", "走行音"):
        lengths, run = [], 0
        for row in [*rows, {name: False}]:
            if row[name]:
                run += 1
            elif run:
                lengths.append(run)
                run = 0
        if lengths:
            print(f"  {name}：{sum(lengths)} tick、{len(lengths)}回、3 tick未満 {sum(length < 3 for length in lengths)}回（最短 {min(lengths)}）")


def scenario(name: str) -> None:
    chosen = fingerprint.scenario_named(name)
    script, sim = fingerprint.script_of(chosen)[1], input_reference.make_sim(chosen.seed, None, chosen.start)
    listener = Listener(sim)
    for tick in range(chosen.ticks):
        gear = sim.car.gear
        sim.step(input_reference.frame_at(script, tick))
        listener.after(gear)
    report(name, listener.rows)


def fast(car_id: str, grip: float, ticks: int) -> None:
    from cp_core.options import StartSpec
    sim = input_reference.make_sim(0, None, StartSpec(car=car_id, track="akane_short", options=input_reference.tool_options()))
    driver, listener = Driver(DriverConfig(analog=False, grip=grip, seed=3)), Listener(sim)
    for _ in range(ticks):
        gear = sim.car.gear
        sim.step(driver.decide(sim))
        listener.after(gear)
    report(f"速い周回 {car_id} {grip}", listener.rows)


for item in ("lap_2700", "akane_2400", "wall_780"):
    scenario(item)
fast("kazane", 0.98, 9000)
fast("shirogane", 0.95, 9000)
