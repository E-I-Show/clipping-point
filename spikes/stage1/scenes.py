# 段1の設計で使った、挙動の場面の計算（2026-12-22）。
# 使い方：python3 spikes/stage1/scenes.py [lift|knobs|levels|all]
#   lift     半径60 m・0.85 G から、アクセルを離す。試作、段0のコード、式を直した形を比べる
#   knobs    車の値を振って、設計の 5.6 の (a)(c) と、全開 → 逆へ切る場面を見る
#   levels   COUNTER の段階の値の候補（採らなかった、旧い段階2と、高速で絞る形も）を、24場面で比べる
# 段0の vehicle.py（コミット 854cd7a のころ）を読み、エンジンブレーキの間もデフの左右の移しを働かせる形（式の直し）を、
# 読み込むときに差し込む。区切り2で本体を直した後は、差し込む所が見つからずに止まる（そのときは、差し込みを外す）。
import copy
import importlib.util
import sys
import types
from math import atan2, degrees, hypot, sqrt, tan
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "clipping_point")]
from cp_app import data_files  # noqa: E402
from cp_core import controls, vehicle  # noqa: E402

G, DT = 9.81, 1 / 60
data = data_files.load({}, None)
KAZANE = data.entry("cars", "kazane")
PARAMS = controls.params_from_entry(data.entry("assists", "default"))


def fixed_vehicle():
    """式を直した車両モデル（写しのモジュール）。アクセルを離した間も、速い輪から遅い輪へ力を渡す。"""
    src = (ROOT / "clipping_point/cp_core/vehicle.py").read_text(encoding="utf-8")
    for share, (a, b) in (("front_drive", ("c0", "c1")), ("(1.0 - front_drive)", ("c2", "c3"))):
        old = f"            else:\n                {a} = {b} = 0.0\n"
        assert src.count(old) == 1, "差し込む所が無い（本体の式が、もう直っている）"
        src = src.replace(old, (
            f"            elif engine_brake > 0.0 and {share} > 0.0:\n"
            f"                move = lock * coupling * wheel_dv\n"
            f"                lim = lock * (preload + ramp * engine_brake * {share})\n"
            f"                move = lim if move > lim else -lim if move < -lim else move\n"
            f"                {a} = move\n                {b} = -move\n" + old
        ))
    module = types.ModuleType("vehicle_fixed")
    sys.modules["vehicle_fixed"] = module
    exec(compile(src, "vehicle_fixed", "exec"), module.__dict__)
    return module


def prototype():
    """設計時の試作の車両モデル（spikes/vehicle/vehicle.py）。"""
    spec = importlib.util.spec_from_file_location("prototype_vehicle", ROOT / "spikes/vehicle/vehicle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def car(cid, mass, ps, wheelbase, track, front, height, radius, gears, final, idle, red, shift, launch, curve, eff, cda, cla, mu, rear, roll, force, drive):
    """試作の3台の値を、カザネの項目の形に入れる（ターボは入れない。過給の遅れが無い分、立ち上がりは速め）。"""
    e = copy.deepcopy(KAZANE)
    e["id"] = cid
    e["body"].update(mass_kg=mass, wheelbase_m=wheelbase, track_m=track, front_weight=front, cg_height_m=height, yaw_inertia_k=1.0)
    e["engine"].update(power_ps=ps, idle_rpm=idle, redline_rpm=red, launch_rpm=launch)
    key = next(k for k in e["engine"] if "curve" in k)
    names = list(e["engine"][key][0])
    e["engine"][key] = [dict(zip(names, point)) for point in curve]
    e["drivetrain"].update(front_drive=drive, gears=gears, final_gear=final, efficiency=eff, wheel_radius_m=radius, shift_up_rpm=shift)
    e["tires"].update(mu=mu, grip_rear=rear)
    e["suspension"]["roll_front"] = roll
    e["brakes"].update(force_g=force, front_share=front + height / wheelbase + 0.02)
    e["aero"].update(drag_area_m2=cda, lift_area_m2=cla)
    return e


CARS = {
    "tsubame": car("tsubame", 1040, 165, 2.57, 1.47, .62, .50, .298, [3.230, 2.105, 1.458, 1.107, .930], 4.40, 900, 8200, 8000, 5000,
                   [(1000, .70), (3000, .82), (5000, .90), (5800, .98), (7000, 1.0), (7600, .97), (8200, .88)], .90, .60, .30, 1.0, 1.0, .66, 1.25, 1.0),
    "kazane": KAZANE,
    "shirogane": car("shirogane", 1340, 280, 2.67, 1.49, .54, .50, .317, [3.214, 1.925, 1.302, 1.0, .817], 4.111, 850, 7200, 6900, 4500,
                     [(1000, .45), (2000, .70), (3200, 1.0), (4800, 1.0), (6400, .86), (7200, .72)], .89, .68, .45, 1.05, 1.02, .57, 1.30, 0.0),
    "arashi": car("arashi", 1390, 280, 2.51, 1.51, .59, .52, .315, [2.785, 1.950, 1.407, 1.031, .761], 4.529, 900, 7200, 6900, 5500,
                  [(1000, .40), (2000, .62), (3000, 1.0), (5000, .97), (6500, .82), (7200, .68)], .86, .74, .45, 1.05, 1.0, .62, 1.30, .40),
}


def tuned(cid, rear=1.03, aero=.30, ellipse=None):
    """設計の 5.5 の、始めの値。カザネだけ、後輪を1.05倍、楕円を0.85にする。"""
    e = copy.deepcopy(CARS[cid])
    if cid == "kazane":
        rear, ellipse = max(rear, 1.05), ellipse or .85
    e["tires"]["grip_rear"] *= rear
    e["aero"]["front_share"] = aero
    if ellipse:
        e["tires"]["ellipse_k"] = ellipse
    return e


class CircleDriver:
    """半径Rの円に乗せる（試作の spikes/vehicle/common.py と同じ式）。"""

    def __init__(self, c, wheelbase, radius, v):
        self.c, self.wheelbase, self.radius, self.i, self.si = c, wheelbase, radius, 0.0, 0.0
        c.reset(0.0, 0.0, 0.0, v)

    def steer(self):
        c = self.c
        dx, dz = c.x, c.z - self.radius
        rho = hypot(dx, dz)
        e, ed = rho - self.radius, (c.wvx * dx + c.wvz * dz) / rho
        v = max(c.speed, 5.0)
        kp, kd = 4 * self.wheelbase / (v * v), 3.6 * self.wheelbase / (v * v)
        self.si = max(-.3, min(.3, self.si + .8 * kp * e * DT))
        return self.wheelbase / self.radius + kp * e + kd * ed + self.si

    def throttle(self, v):
        e = v - self.c.speed
        self.i = max(-.5, min(1.0, self.i + e * .3 * DT))
        return max(0.0, min(1.0, .6 * e + self.i))


def on_circle(c, wheelbase, radius, g):
    v = sqrt(g * G * radius)
    driver = CircleDriver(c, wheelbase, radius, v)
    for _ in range(600):
        c.step(driver.steer(), driver.throttle(v), 0.0, 1.0)
    return c.steer


def slip(c):
    return degrees(atan2(c.vy, c.vx)) if c.speed > 2 else 0.0


def lift(c, wheelbase):
    """(b1) 半径60 m・0.85 G から、舵を固定してアクセルを0.05秒で離し、2秒。最大の滑り角（度）。"""
    steer = on_circle(c, wheelbase, 60.0, .85)
    throttle, peak = .4, 0.0
    for _ in range(120):
        throttle = max(0.0, throttle - DT / .12)
        c.step(steer, throttle, 0.0, 1.0)
        peak = max(peak, abs(slip(c)))
    return peak


def limit(spec, v, ka=1.0, km=.2):
    return controls.steer_limit(ka, km, PARAMS, v, spec.max_steer, spec.wheelbase, spec.peak_slip, spec.tire_mu, 1.0)


def fast_lift(veh, e):
    """(a) 時速180 km、アクセル0.12、舵を段階3の上限いっぱいへ（毎秒1 rad）、3秒。"""
    spec = veh.spec_from_entry(e)
    c = veh.Car(spec)
    c.reset(0, 0, 0, 50.0)
    steer = peak = 0.0
    for _ in range(180):
        steer += max(-DT, min(DT, limit(spec, c.speed) - steer))
        c.step(steer, .12, 0, 1.0)
        peak = max(peak, abs(slip(c)))
    return peak


def corner_exit(veh, e, pedal):
    """(c) 半径30 m・0.75 G から、舵を固定して踏む。(最大の滑り角, 25度に達した秒)。"""
    spec = veh.spec_from_entry(e)
    c = veh.Car(spec)
    steer = on_circle(c, spec.wheelbase, 30.0, .75)
    throttle, peak, at = .2, 0.0, None
    for i in range(150):
        throttle = min(pedal, throttle + DT / .28)
        c.step(steer, throttle, 0, 1.0)
        peak = max(peak, abs(slip(c)))
        if at is None and peak > 25:
            at = round(i / 60, 2)
    return peak, at


def counter(veh, e, kmh, level, start="throttle", react=.25, late=.15):
    """直進から、舵をいっぱい、全開（または、0.5秒の後にブレーキ0.35）。滑り角8度の react 秒後に、アクセル0.2・逆へいっぱい。
    滑りが戻り始めて late 秒たったら、滑り角に比例した舵で合わせる。level は (強さ, 余裕 km, 切る速さの倍率, 時速120 km以上での広げる量の倍率) か、None（緩和なし）。
    最後の値が1.0未満なら、時速80 kmから120 kmへ直線で絞る。
    返すのは (スピンしたか, 最大の滑り角, 逆側への振り返し, 逆へ切る操作が始まったか)。"""
    spec = veh.spec_from_entry(e)
    c = veh.Car(spec)
    c.reset(0, 0, 0, kmh / 3.6)
    steer = slide = peak = back = before = 0.0
    hit = turned = None
    sign, phase = 0, 0
    for i in range(420):
        t, b = i / 60, slip(c)
        peak = max(peak, abs(b))
        if hit is None and abs(b) > 8:
            hit, sign = t, (1 if b > 0 else -1)
        if hit is not None:
            back = max(back, -b * sign)
        y, throttle, brake = 1.0, (1.0 if start == "throttle" else 0.0), (.35 if start == "brake" else 0.0)
        if start == "brake" and t < .5:
            throttle, brake = .4, 0.0
        if hit is not None and t - hit >= react:
            throttle, brake, phase = .2, 0.0, max(phase, 1)
            if phase == 1 and turned is None and ((abs(b) - abs(before)) * 60 < -8 or abs(b) < 3):
                turned = t
            if phase == 1 and turned is not None and t - turned >= late:
                phase = 2
            y = float(sign) if phase == 1 else (max(-1.0, min(1.0, b / 57.3 / .25)) if abs(b) > 3 else 0.0)
        before = b
        lim, rate = limit(spec, c.speed), 1.0
        den = max(c.vx, 1.0)
        rear, front = atan2(c.vy - spec.cg_to_rear * c.yaw_rate, den), atan2(c.vy + spec.cg_to_front * c.yaw_rate, den)
        raw = 0.0
        if c.vx > 5 and level and abs(b) > 3 and b * rear > 0:
            raw = max(0.0, min(1.0, (tan(min(abs(rear), 1.4)) * spec.tan_peak_inv - .95) / .4))
        slide = raw if raw >= slide else slide + (raw - slide) * DT / .3
        if slide < .02:
            slide = 0.0
        if slide > 0.0:
            gain, margin, fast, narrow = level
            rate = 1 + (fast - 1) * slide  # 切る速さは、入力の向きに関わらず上げる（中央へ戻すときも）
            if y * rear > 0:
                part = gain * (1 - (1 - narrow) * max(0.0, min(1.0, (c.speed - 22) / 11)))
                wide = min(spec.max_steer, (abs(front) if front * rear > 0 else 0.0) + margin * spec.peak_slip)
                if wide > lim:
                    lim += part * slide * (wide - lim)
        move = min(max(lim, abs(steer)) / .09 * rate, rate) * DT
        steer += max(-move, min(move, y * lim - steer))
        c.step(steer, throttle, brake, 1.0)
        if c.speed < 2:
            break
    return peak > 60, peak, back, hit is not None and t - hit >= react


LEVELS = {
    "1（OFF）": None, "2": (1.0, .05, 1.7, 1.0), "3": (1.0, .15, 2.0, 1.0), "4": (1.0, .30, 2.5, 1.0), "5": (1.0, .50, 3.0, 1.0),
    "旧い2": (.6, 0.0, 1.5, 1.0), "3を絞る0.7": (1.0, .15, 2.0, .7), "3を絞る0.4": (1.0, .15, 2.0, .4),
}


def main() -> None:
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    fixed = fixed_vehicle()
    if what in ("lift", "all"):
        old = prototype()
        for cid, e in CARS.items():
            o, now, new, best = old.Car(cid), vehicle.spec_from_entry(e), fixed.spec_from_entry(e), fixed.spec_from_entry(tuned(cid))
            print(f"(b1) {cid:9s} 試作 {lift(o, o.L):4.1f}  段0 {lift(vehicle.Car(now), now.wheelbase):4.1f}  式を直す {lift(fixed.Car(new), new.wheelbase):4.1f}  値も直す {lift(fixed.Car(best), best.wheelbase):4.1f} 度")
    if what in ("knobs", "all"):
        for cid in CARS:
            for name, e in (("そのまま", CARS[cid]), ("始めの値", tuned(cid))):
                full, half = corner_exit(fixed, e, 1.0), corner_exit(fixed, e, .7)
                turns = " ".join(f"{k}:{counter(fixed, e, k, None)[1]:.0f}/{counter(fixed, e, k, LEVELS['3'])[1]:.0f}" for k in (50, 60, 70, 80, 100, 120))
                print(f"{cid:9s} {name} (a) {fast_lift(fixed, e):4.1f}  (c) 0.7で {half[0]:4.1f}、全開で25度まで {full[1]}秒  全開→逆（緩和なし/段階3） {turns}")
    if what in ("levels", "all"):
        for cid in CARS:
            base = {}
            for name, level in LEVELS.items():
                rows = {(react, late, start, k): counter(fixed, tuned(cid), k, level, start, react, late) for react in (.25, .40) for late in (.15, .30)
                        for start, speeds in (("throttle", (50, 70, 100)), ("brake", (100, 130, 160))) for k in speeds}
                base = base or rows
                live = [key for key, r in rows.items() if r[3] or base[key][3]]  # どちらかで、逆へ切る操作が始まった組
                used = [rows[key] for key in live] or [(False, 0.0, 0.0, False)]
                worse = sum(rows[key][0] and not base[key][0] for key in live), sum(not rows[key][0] and not base[key][0] and rows[key][1] > base[key][1] + 3 for key in live)
                print(f"{cid:9s} 段階{name:9s} 始まった組 {len(live):2d}/24  スピン {sum(r[0] for r in used):2d}  最大の滑り 平均{sum(r[1] for r in used) / len(used):5.1f} 最大{max(r[1] for r in used):4.0f}"
                      f"  振り返し 平均{sum(r[2] for r in used) / len(used):5.1f} 最大{max(r[2] for r in used):4.0f}  OFFより悪い組 スピン{worse[0]} 3度超{worse[1]}", flush=True)


if __name__ == "__main__":
    main()
