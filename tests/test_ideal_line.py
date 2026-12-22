"""理想ラインの読みと、目標速度、理想のラップ（cp_core.ideal_line）のテスト。pyxel は読み込まない。

式の確かめは、車の項目の固定の写し（tests/reference_cars.py。試作のカザネと同じ値）で行う。実物の車の値が動いても、動かない。
アカネ・ショートの理想のラップ 67.37秒は、設計時の試作（spikes/assist/sim.py の make_profile）の値。
"""
import copy
import functools
import math

import pytest

import reference_cars
from cp_app import data_files
from cp_core import ideal_line, track, vehicle
from cp_core.datadefs import TABLES
from cp_core.ideal_line import IdealLine, PaceLimits, limits_from_spec, speed_profile

PROTOTYPE_LAP_S = 67.36655  # 試作の、カザネの理想のラップ（秒）
PROTOTYPE_LAP_AT_72_S = 76.02939  # 同じく、限界の72%で走ったとき
LAP_TOLERANCE_S = 0.2  # 設計の合格の線


@functools.cache
def game_data():
    return data_files.load({}, None)


def entry_of(name: str) -> dict:
    return game_data().entry("tracks", name)


@functools.cache
def course(name: str = "akane_short") -> track.Track:
    return track.build_track(entry_of(name))


@functools.cache
def line(name: str = "akane_short") -> IdealLine:
    return IdealLine(course(name), entry_of(name))


def reference_spec(**pace) -> vehicle.CarSpec:
    """固定の写しから作った車の値。pace は、置き換える限界。"""
    entry = copy.deepcopy(reference_cars.KAZANE)
    entry["pace"].update(pace)
    return vehicle.spec_from_entry(entry)


@functools.cache
def reference_profile() -> ideal_line.SpeedProfile:
    return speed_profile(course(), line(), limits_from_spec(reference_spec()))


# --- 理想ラインの読み ---
def test_ideal_line_gives_the_baked_offsets_and_joins_them_with_straight_lines():
    made, length = line(), course().length
    offsets = entry_of("akane_short")["ideal"]["offsets_m"]
    step = length / len(offsets)
    for index in (0, 1, 7, 200, 449):
        assert made.offset_at(index * step) == pytest.approx(offsets[index], abs=1e-9)
        following = offsets[(index + 1) % len(offsets)]
        assert made.offset_at((index + 0.25) * step) == pytest.approx(0.75 * offsets[index] + 0.25 * following, abs=1e-9)  # 最後の点の次は、頭の点
        for laps in (1, -1):  # 1周で折り返す
            assert made.offset_at(index * step + laps * length) == pytest.approx(offsets[index], abs=1e-6)
    # どこでも、舗装の内（表の点の間も）。
    for index in range(3600):
        s = index * 0.5
        assert abs(made.offset_at(s)) <= course().query(*course().pose_at(s)[:2], int(s / course().ds)).half_left - 0.5
    with pytest.raises(AttributeError):
        made.extra = 1


# --- 限界 ---
def test_ideal_line_limits_come_from_the_car_and_the_skill_scales_grip_but_not_traction():
    spec = reference_spec()
    full = limits_from_spec(spec)
    assert type(full) is PaceLimits and full == limits_from_spec(spec, 1.0)
    assert (full.lateral_g, full.brake_g, full.traction_g) == (0.91, 0.92, 0.5)
    assert full.power_w == pytest.approx(145.0 * 735.5 * 0.9 * 0.92)  # 最高出力 × 伝達効率 × 0.92
    assert (full.mass, full.speed_cap) == (960.0, 75.0)  # 質量は、車だけ
    assert full.drag_k == pytest.approx(0.5 * 1.2 * 0.62) and full.rolling == pytest.approx(0.014 * 960.0 * 9.81)
    some = limits_from_spec(spec, 0.72)
    assert (some.lateral_g, some.brake_g) == pytest.approx((0.72 * 0.91, 0.72 * 0.92))
    assert some._replace(lateral_g=0.91, brake_g=0.92) == full  # 駆動、出力などは、変わらない


# --- 目標速度と、理想のラップ ---
def test_ideal_line_lap_of_the_prototype_car_on_akane_short_is_the_prototypes():
    made = reference_profile()
    assert made.lap_s == pytest.approx(67.37, abs=LAP_TOLERANCE_S)  # 設計の合格の線
    assert made.lap_s == pytest.approx(PROTOTYPE_LAP_S, abs=1e-3)  # 式も、係数も、試作と同じ
    assert speed_profile(course(), line(), limits_from_spec(reference_spec(), 0.72)).lap_s == pytest.approx(PROTOTYPE_LAP_AT_72_S, abs=1e-3)
    assert type(made.speeds) is tuple and len(made.speeds) == course().n
    assert (min(made.speeds), max(made.speeds)) == pytest.approx((10.970, 41.922), abs=0.01)  # 時速39 km（ヘアピン）〜151 km


def test_ideal_line_speeds_stay_inside_the_limits_of_the_car():
    # 出した速さから、横と前後の加速度を引き直す。横の限界を超えない。加速は出力と駆動の限界の内、減速は制動の限界の内。
    made, n, ds = reference_profile(), course().n, course().ds
    limits = limits_from_spec(reference_spec())
    points = [course().pose_at(index * ds, line().offset_at(index * ds))[:2] for index in range(n)]
    fastest_gain = hardest_brake = 0.0
    for i in range(n):
        a, b, c = points[i - 2], points[i], points[(i + 2) % n]
        area = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        curvature = 2.0 * area / (math.dist(a, b) * math.dist(b, c) * math.dist(a, c))
        speed, following = made.speeds[i], made.speeds[(i + 1) % n]
        assert speed * speed * curvature <= limits.lateral_g * 9.81 * (1.0 + 1e-9)
        gain = (following * following - speed * speed) / (2.0 * math.dist(points[i], points[(i + 1) % n]))
        drag = (limits.drag_k * speed * speed + limits.rolling) / limits.mass
        assert gain <= min(limits.power_w / limits.mass / max(speed, 3.0), limits.traction_g * 9.81) - drag + 1e-9
        fastest_gain, hardest_brake = max(fastest_gain, gain), min(hardest_brake, gain)
    assert fastest_gain > 3.0 and -limits.brake_g * 9.81 - 1.5 < hardest_brake < -0.9 * limits.brake_g * 9.81  # 限界の近くまで、使っている（減速は、空気抵抗の分だけ強い）
    assert made.lap_s == pytest.approx(sum(
        2.0 * math.dist(points[i], points[(i + 1) % n]) / (made.speeds[i] + made.speeds[(i + 1) % n]) for i in range(n)
    ))


@pytest.mark.parametrize("change", [{"lateral_g": 1.0}, {"brake_g": 1.1}, {"traction_g": 0.6}])
def test_ideal_line_every_limit_makes_the_lap_faster_when_it_is_raised(change):
    faster = speed_profile(course(), line(), limits_from_spec(reference_spec(**change)))
    assert faster.lap_s < reference_profile().lap_s - 0.02, change


def test_ideal_line_is_faster_than_the_centre_line():
    # 理想ラインが、実際に速い線であること（中心線を同じ限界で走るより、速い）。横のずれの左右を取り違えると、ここで落ちる。
    entry = entry_of("akane_short")
    count = len(entry["ideal"]["offsets_m"])
    limits = limits_from_spec(reference_spec())
    centre = speed_profile(course(), IdealLine(course(), {"ideal": {"offsets_m": [0.0] * count}}), limits).lap_s
    mirrored = speed_profile(course(), IdealLine(course(), {"ideal": {"offsets_m": [-offset for offset in entry["ideal"]["offsets_m"]]}}), limits).lap_s
    assert reference_profile().lap_s < centre - 4.0 < mirrored


def test_ideal_line_of_every_shipped_course_and_car_gives_a_lap():
    # 実物の車と、実物のコース。値は、動いてよい（車とコースの値を合わせるたびに変わる）。計算できて、もっともらしい速さであること。
    for car in game_data().ids("cars"):
        spec = vehicle.spec_from_entry(game_data().entry("cars", car))
        for name in game_data().ids("tracks"):
            made = speed_profile(course(name), line(name), limits_from_spec(spec))
            assert 15.0 < course(name).length / made.lap_s < 40.0 and min(made.speeds) > 5.0, (car, name)


def test_ideal_line_of_a_car_that_cannot_beat_its_rolling_resistance_does_not_divide_by_zero():
    # 範囲の中の値でも、駆動の限界が転がり抵抗に負ける車はありうる。速さは0へ落ちるが、計算は止まらない。
    limits = limits_from_spec(reference_spec())._replace(traction_g=0.05, rolling=0.2 * 960.0 * 9.81)
    made = speed_profile(course("test_loop"), line("test_loop"), limits)
    assert min(made.speeds) == 0.0 and math.isfinite(made.lap_s)


def test_ideal_line_reference_car_has_the_same_keys_as_the_shipped_cars():
    # 固定の写しが、いまの表の定義の鍵を、全部、同じ順で持つ（鍵を足したら、写しにも足す）。値は、照らさない。
    def shape_of(entry: dict) -> list:
        return [(key, list(value) if isinstance(value, dict) else None) for key, value in entry.items()]

    assert shape_of(reference_cars.KAZANE) == shape_of(game_data().entry("cars", "kazane"))
    assert list(reference_cars.KAZANE) == list(TABLES["cars"].fields) and TABLES["cars"].check(reference_cars.KAZANE) == []
