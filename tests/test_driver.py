"""運転役（tools/driver.py）のテスト。pyxel は読み込まない。

運転役が、周回の条件を満たすこと（事故0、ラップの比）は、道具 drive（tools/drive.py）が見る。ここでは、約束を1つずつ見る：同じ設定なら同じ入力、
世界を書き換えない、世界の乱数を引かない、反応の遅れ、デジタルの値、アクセルを離す場面、止まりかけと後退、アナログの逆算。
コースは、仮の周回路（短く、平ら）と、アカネ・ショート。車は、4車種。
"""
import dataclasses
import functools
import math

import pytest

import driver
import input_reference
from cp_core import controls, track
from cp_core.input_frame import NEUTRAL, InputFrame
from cp_core.vehicle import GRAVITY, REVERSE
from driver import Driver, DriverConfig

GRIP = 0.72
BOTH = pytest.mark.parametrize("analog", [True, False], ids=["analog", "digital"])


def config(analog: bool, seed: int = 1, **values) -> DriverConfig:
    return DriverConfig(analog=analog, grip=GRIP, seed=seed, **values)


def make(car_id: str = "kazane", track_id: str = "test_loop", seed: int = 0):
    return input_reference.make_sim(seed=seed, start=input_reference.tool_start(car_id, track_id))


def drive(setting: DriverConfig, ticks: int, sim=None) -> tuple:
    """世界を、運転役で走らせる。返すのは (入力フレームの並び, 世界)。"""
    sim, hand, frames = sim or make(), Driver(setting), []
    for _ in range(ticks):
        frames.append(hand.decide(sim))
        sim.step(frames[-1])
    return frames, sim


@functools.cache
def driven(analog: bool, ticks: int = 900) -> tuple:
    return drive(config(analog), ticks)


def place(sim, s: float, lateral: float, speed: float = 0.0, turn: float = 0.0) -> None:
    x, z, heading = sim.track.pose_at(s, lateral)
    sim.place_car(x, z, heading + turn, speed)


def now(setting: DriverConfig, sim) -> InputFrame:
    """待ち時間の無い運転役の、1回目の答え（いまの世界だけで決まる）。"""
    return Driver(dataclasses.replace(setting, delay_ticks=0)).decide(sim)


def everything(sim) -> dict:
    """世界の中の、書き換わりうる値の全部（車、操作補正の状態、周回、乱数の流れも、中まで開く）。"""
    found = {}

    def open_up(name: str, thing) -> None:
        names = [slot for kind in type(thing).__mro__ for slot in getattr(kind, "__slots__", ())] or list(vars(thing))
        for key in names:
            value = getattr(thing, key, None)
            if type(value).__module__.startswith("cp_core") and type(value).__name__ in ("Car", "ControlState", "LapCounter", "RngSet"):
                open_up(f"{name}.{key}", value)
            else:
                found[f"{name}.{key}"] = value if type(value) in (int, float, str, bool, tuple, type(None)) else id(value)

    open_up("sim", sim)
    return {**found, "rng": sim.rng.state(), "summary": sim.summary()}


# --- 設定 ---
def test_driver_config_has_the_planned_defaults_and_cannot_be_changed():
    made = config(True)
    # 反応の遅れ6 tick、手のぶれ0.03、判断の刻み7 tick。計画の条件なので、走りを合わせるために動かさない。
    assert (made.delay_ticks, made.noise, made.period_ticks) == (6, 0.03, 7)
    with pytest.raises(AttributeError):
        made.seed = 2
    for name in ("analog", "grip", "seed"):  # 既定の値は、置かない
        with pytest.raises(TypeError):
            DriverConfig(**{key: value for key, value in {"analog": True, "grip": GRIP, "seed": 1}.items() if key != name})


@pytest.mark.parametrize("values", [
    {"analog": 1}, {"seed": -1}, {"seed": True}, {"seed": 1.0}, {"grip": 0.0}, {"grip": 1.01}, {"grip": 1}, {"grip": math.nan},
    {"delay_ticks": -1}, {"noise": -0.1}, {"noise": 0}, {"period_ticks": 0},
])
def test_driver_config_rejects_values_of_the_wrong_kind_or_out_of_range(values):
    with pytest.raises(ValueError):
        DriverConfig(**{"analog": True, "grip": GRIP, "seed": 1, **values})
    with pytest.raises(TypeError):
        Driver(values)  # 設定でないものは、受けない


# --- 同じ設定なら同じ入力。世界は、読むだけ ---
@BOTH
def test_driver_with_the_same_config_gives_the_same_frames(analog):
    frames, sim = driven(analog)
    again, other = drive(config(analog), 900)
    assert again == frames and other.summary() == sim.summary()
    # 世界の種が違っても、入力は同じ（世界の乱数の流れを、引かない）。
    assert drive(config(analog), 300, make(seed=12345))[0] == frames[:300]
    # 種を替えると、入力が変わる（同じ走りを、3度回すだけにしない）。
    assert len({tuple(drive(config(analog, seed), 300)[0]) for seed in (1, 2, 3)}) == 3
    assert sim.odometer > 150.0 and sim.wall_hits == 0 and sim.track.n == 366  # 走れている


def test_driver_digital_seed_only_shifts_when_the_keys_are_decided():
    # デジタルの種は、判断の刻みのずれ（7通り）だけに効く。種を7だけ増やすと、同じ走り。
    first = {seed: drive(config(False, seed), 240)[0] for seed in range(9)}
    assert first[7] == first[0] and first[8] == first[1]
    assert len({tuple(first[seed]) for seed in range(7)}) >= 5  # ずれが違えば、ほとんどが、違う走り


@BOTH
def test_driver_reads_the_world_and_changes_nothing(analog):
    sim, hand = make("tsubame", "akane_short"), Driver(config(analog))
    for tick in range(240):
        before = everything(sim)
        frame = hand.decide(sim)
        assert everything(sim) == before, tick
        sim.step(frame)
    assert len(before) > 60 and sim.odometer > 20.0  # 中まで見ている


def test_driver_drives_one_world_only():
    hand = Driver(config(True))
    hand.decide(make())
    with pytest.raises(ValueError):
        hand.decide(make())


# --- 反応の遅れ ---
@BOTH
@pytest.mark.parametrize("ticks", [6, 3])
def test_driver_answers_come_late_by_the_delay(analog, ticks):
    # 同じ世界を、待ち時間の無い運転役にも見せる。走らせるのは、遅れのあるほう。遅れのあるほうの答えは、いつも、ticks だけ前の答え。
    sim, late, quick = make(), Driver(config(analog, delay_ticks=ticks)), Driver(config(analog, delay_ticks=0))
    seen, given = [], []
    for _ in range(400):
        seen.append(quick.decide(sim))
        given.append(late.decide(sim))
        sim.step(given[-1])
    assert given[ticks:] == seen[:-ticks] and given[ticks:] != seen[1:len(seen) - ticks + 1]
    # 埋まるまでは、舵0で、アクセルだけ。
    params = sim.control_params
    start = InputFrame(throttle_analog=params.pedal_dead + 0.6 * (params.pedal_full - params.pedal_dead)) if analog else InputFrame(throttle_digital=1)
    assert given[:ticks] == [start] * ticks


# --- 出す値 ---
def test_driver_digital_uses_the_keys_only_and_holds_them_for_the_period():
    frames, _ = driven(False)
    assert {(f.steer_analog, f.throttle_analog, f.brake_analog, f.held, f.pressed) for f in frames} == {(0.0, 0.0, 0.0, frozenset(), frozenset())}
    assert {f.steer_digital for f in frames} == {-1, 0, 1} and {f.throttle_digital for f in frames} == {f.brake_digital for f in frames} == {0, 1}
    # 押しているキーが変わるのは、判断の刻みの所だけ（離す決めも、同じ。種1なら、決めるのは、数えが6、13、… のtickで、出るのは6 tick後）。
    # 始まりの6 tickは、待ち行列が埋まるまでの、決まった入力（6 tick目で、ふつうの答えに替わる）。
    keys = [(frame.steer_digital, frame.throttle_digital, frame.brake_digital) for frame in frames]
    changes = [tick for tick in range(7, len(keys)) if keys[tick] != keys[tick - 1]]
    assert len(changes) > 10 and {(tick - 6) % 7 for tick in changes} == {6}


def test_driver_digital_lets_go_only_when_the_keys_are_decided():
    # 直線で、目標より遅く、アクセルを踏んでいる。判断の刻みの途中で、4輪が芝に落ちても、次に決めるtickまで、押したまま。戻ったときも、同じ。
    # アナログ（刻みが無い）は、その場で離し、その場で踏む。
    def gas(analog: bool) -> list:
        sim, hand, given = make(), Driver(config(analog, seed=0, delay_ticks=0)), []
        for tick in range(28):
            place(sim, 60.0, -9.0 if 3 <= tick < 17 else 0.0, 15.0)
            frame = hand.decide(sim)
            given.append(max(frame.throttle_analog, frame.throttle_digital) > 0.0)
        return given

    assert gas(False) == [True] * 7 + [False] * 14 + [True] * 7  # 決めるのは、0、7、14、21 tick目
    assert gas(True) == [True] * 3 + [False] * 14 + [True] * 11


def test_driver_digital_lets_the_brake_go_only_when_the_keys_are_decided():
    # 同じく、止まりかけで、ブレーキを離す決め。刻みの途中で、毎秒2 mを切っても、次に決めるtickまで、踏んだまま。
    sim, hand, given = make(), Driver(config(False, seed=0, delay_ticks=0)), []
    hand._take(sim)
    hand._speeds, hand._brake_guide = (0.1,) * sim.track.n, 0.1  # どこでも、止まれ、の目標
    for tick in range(14):
        place(sim, 60.0, 0.0, 2.5 if tick < 3 else 1.9)
        given.append(hand.decide(sim).brake_digital)
    assert given == [1] * 7 + [0] * 7


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_driver_hand_shakes_by_three_percent_of_the_stick(seed):
    # 手のぶれの大きさは、計画の条件（標準偏差が、スティックの全域の3%）。要る舵角が0のまま、舵の式だけを、繰り返し呼んで測る（世界を走らせると、
    # ぶれで車が動いて、要る舵角が0でなくなり、混ざる）。始まりのぶれは0なので、時定数（0.4秒）の5倍を過ぎてから、数える。
    sim, hand = make(), Driver(config(True, seed))
    shakes = [hand._analog(sim, 0.0, 0.0, 0.0, 0.0)[0] for _ in range(30_120)][120:]
    mean = sum(shakes) / len(shakes)
    spread = math.sqrt(sum((shake - mean) ** 2 for shake in shakes) / len(shakes))
    assert 0.025 < spread < 0.035 and abs(mean) < 0.005, (spread, mean)
    # 1 tickごとに引き直した雑音ではなく、ゆっくり動く手（隣のtickとの差は、ぶれの大きさより、ずっと小さい）。
    step = math.sqrt(sum((after - before) ** 2 for before, after in zip(shakes, shakes[1:])) / (len(shakes) - 1))
    assert step < 0.4 * spread, step
    assert Driver(config(True, seed, noise=0.0))._analog(sim, 0.0, 0.0, 0.0, 0.0)[0] == 0.0


def test_driver_analog_undoes_the_dead_zone_and_the_full_line():
    frames, sim = driven(True)
    params = sim.control_params
    assert {(f.steer_digital, f.throttle_digital, f.brake_digital) for f in frames} == {(0, 0, 0)}
    # ペダルは、0か、遊びより大きい値から全踏みの線まで。踏む量が、そのまま、操作補正の中の量になる。
    for name in ("throttle_analog", "brake_analog"):
        values = {getattr(f, name) for f in frames}
        assert 0.0 in values and min(values - {0.0}) > params.pedal_dead and max(values) <= params.pedal_full
    assert max(abs(f.steer_analog) for f in frames) <= params.steer_full
    for amount in (0.1, 0.5, 1.0):
        out = Driver(config(True))._frame(sim, -amount, amount, amount)
        assert controls.without_dead_zone(out.steer_analog, params.stick_dead, params.steer_full) == pytest.approx(-amount)
        assert controls.without_dead_zone(out.throttle_analog, params.pedal_dead, params.pedal_full) == pytest.approx(amount)
        assert controls.without_dead_zone(out.brake_analog, params.pedal_dead, params.pedal_full) == pytest.approx(amount)
    assert Driver(config(True))._frame(sim, 0, 0, 0) == NEUTRAL  # 量が0なら0（遊びの端を、出さない）


# --- 目標 ---
@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_driver_limits_come_from_the_values_of_the_car(car_id):
    sim, hand = make(car_id, "akane_short"), Driver(config(True))
    hand.decide(sim)
    entry = input_reference.load_data().entry("cars", car_id)["pace"]
    assert hand._side_limit == pytest.approx(entry["lateral_g"] * GRAVITY) and hand._brake_guide == pytest.approx(GRIP * entry["brake_g"] * GRAVITY)
    # 目標速度は、限界を grip 倍に下げた表。表の点の間は、線形に補い、1周で折り返す。
    line = driver.ideal_of(sim)
    slow, fast = driver.profile_of(sim, line, GRIP), driver.profile_of(sim, line, 1.0)
    assert slow.lap_s > 1.1 * fast.lap_s
    course = sim.track
    assert hand.target_speed(10 * course.ds) == pytest.approx(slow.speeds[10]) and hand.target_speed(course.length + 10 * course.ds) == pytest.approx(slow.speeds[10])
    assert hand.target_speed((course.n - 0.5) * course.ds) == pytest.approx(0.5 * (slow.speeds[-1] + slow.speeds[0]))


@BOTH
def test_driver_brakes_for_a_corner_and_presses_the_gas_when_it_is_slow(analog):
    # T4（ヘアピン）の手前40 mで、時速120 km。間に合わないので、ブレーキ。直線で、時速60 kmなら、アクセル。
    sim = make("kazane", "akane_short")
    setting = config(analog, seed=0)  # 種0なら、デジタルも、1回目に決める
    place(sim, 545.0, 0.0, 120.0 / 3.6)
    frame = now(setting, sim)
    assert max(frame.brake_analog, frame.brake_digital) > 0.5 and frame.throttle_analog == frame.throttle_digital == 0
    place(sim, 900.0, driver.ideal_of(sim).offset_at(900.0), 60.0 / 3.6)
    frame = now(setting, sim)
    assert max(frame.throttle_analog, frame.throttle_digital) > 0.5 and frame.brake_analog == frame.brake_digital == 0


@BOTH
@pytest.mark.parametrize("side", [1.0, -1.0])
def test_driver_steers_back_to_the_ideal_line(analog, side):
    sim = make()
    place(sim, 60.0, driver.ideal_of(sim).offset_at(60.0) + side * 4.0, 60.0 / 3.6)  # 直線で、線の左か右へ、4 mずれている
    frame = now(config(analog, seed=0, noise=0.0), sim)
    assert (frame.steer_analog + frame.steer_digital) * side < 0.0


def test_driver_front_wheel_drive_asks_for_more_steering():
    # 同じ場面で、要る舵角は、前輪で駆動する割合が大きい車ほど、（ホイールベースと曲率で決まる舵角に対して）大きい。
    asked = {}
    for car_id in ("kazane", "tsubame", "arashi"):
        sim, hand = make(car_id), Driver(config(True))
        place(sim, 60.0, 3.0, 20.0)
        hand.decide(sim)
        aim, wanted = hand._wheel(sim)
        bend = 2.0 * math.sin(aim) / 17.0  # 狙う点は、0.85秒ぶん（17 m）先
        asked[car_id] = wanted / (bend * (sim.spec.wheelbase + driver.UNDERSTEER * 400.0 / GRAVITY))
    assert asked == {"kazane": pytest.approx(1.0), "tsubame": pytest.approx(1.0 + driver.FRONT_DRIVE_GAIN), "arashi": pytest.approx(1.0 + 0.4 * driver.FRONT_DRIVE_GAIN)}


# --- アクセルを離す。止まりかけと、後退 ---
@BOTH
def test_driver_lifts_off_the_gas_while_two_wheels_are_off_the_road(analog):
    # 直線で、目標より遅い。舗装の上なら踏む。右の2輪が芝に落ちたら、離す（戻るまで）。縁石は、道の内。
    sim, setting = make(), config(analog, seed=0)
    for lateral, off in ((0.0, 0), (-5.9, 2), (-9.0, 4)):
        place(sim, 60.0, lateral, 15.0)
        assert sum(name not in ("asphalt", "kerb") for name in sim.wheel_surfaces) == off
        frame = now(setting, sim)
        assert (max(frame.throttle_analog, frame.throttle_digital) > 0.0) is (off == 0), lateral
    kerbed = make("kazane", "akane_short")
    place(kerbed, 950.0, 0.0, 15.0)
    kerbed.wheel_surfaces = (track.SURFACE_KERB,) * 4
    assert max(now(setting, kerbed).throttle_analog, now(setting, kerbed).throttle_digital) > 0.0


@BOTH
def test_driver_lifts_off_the_gas_when_it_runs_wide_with_the_wheel_near_the_limit(analog):
    # 左へ、舵を上限の近くまで切っていて、線より右（外側）へ 1.5 m。目標より遅いが、離す。舵が小さい、内側にいる、遅い、のどれかなら、踏む。
    def gas(steer_share: float, gap: float, speed: float) -> bool:
        sim = make()
        place(sim, 719.0, driver.ideal_of(sim).offset_at(719.0) + gap, speed)  # 狙う線が、舗装の真ん中を通る所（脱輪の決めと、混ざらない）
        assert set(sim.wheel_surfaces) == {"asphalt"}
        sim.control.limit = 0.1
        sim.car.steer = 0.1 * steer_share
        frame = now(config(analog, seed=0), sim)
        return max(frame.throttle_analog, frame.throttle_digital) > 0.0

    assert gas(0.95, -1.5, 12.0) is False and gas(-0.95, 1.5, 12.0) is False
    assert gas(0.85, -1.5, 12.0) is True and gas(0.95, -0.9, 12.0) is True and gas(0.95, 1.5, 12.0) is True and gas(0.95, -1.5, 7.0) is True


@BOTH
def test_driver_lets_the_brake_go_before_the_car_stops(analog, monkeypatch):
    # 止まってから踏み続けると、後退に入る。毎秒2 m未満では、踏まない。アナログは、ブレーキの線を下げて見る（いつもの線では、遅い所で、要求が届かない）。
    monkeypatch.setattr(driver, "BRAKE_FROM", 0.1)
    setting = config(analog, seed=0)
    for speed, pressed in ((2.5, True), (1.9, False)):
        sim, hand = make(), Driver(dataclasses.replace(setting, delay_ticks=0))
        hand._take(sim)
        hand._speeds = (0.1,) * sim.track.n  # どこでも、止まれ、の目標
        place(sim, 60.0, 0.0, speed)
        hand._brake_guide = 0.1
        frame = hand.decide(sim)
        assert (max(frame.brake_analog, frame.brake_digital) > 0.0) is pressed, speed


@BOTH
def test_driver_in_reverse_presses_the_gas_at_once_and_goes_on_forwards(analog):
    # 後退に入った車を渡しても、待たずにアクセルを踏んで、前進へ戻り、走り出す。
    sim = make()
    for _ in range(120):
        sim.step(InputFrame(brake_digital=1))
    assert sim.car.gear == REVERSE and sim.car.vx < -0.5
    hand = Driver(config(analog))
    frame = hand.decide(sim)
    assert max(frame.throttle_analog, frame.throttle_digital) >= 0.97 and frame.brake_analog == frame.brake_digital == 0
    for _ in range(360):
        sim.step(frame)
        frame = hand.decide(sim)
    assert sim.car.gear > 0 and sim.car.vx > 10.0


@BOTH
@pytest.mark.parametrize("turn_deg", [0.0, 60.0, -60.0])
def test_driver_starts_from_a_standstill_and_joins_the_line(analog, turn_deg):
    # 止まった車を、斜めに向けて置いても、走り出して、線に乗る（始まりの舵の上限は0なので、車の最大舵角で割る）。
    sim = make("arashi")
    place(sim, 60.0, 2.0, 0.0, math.radians(turn_deg))
    assert sim.control.limit == 0.0
    drive(config(analog), 480, sim)
    assert sim.wall_hits == 0 and sim.car.speed > 12.0 and abs(sim.lateral - driver.ideal_of(sim).offset_at(sim.s)) < 2.0
