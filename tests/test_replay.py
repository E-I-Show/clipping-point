"""リプレイを録ること（cp_core.replay）のテスト。pyxel は読み込まない。

前半は、本物の世界。指紋の筋書き3本と、縁石とカウンターを通す周回1本を、世界と録る係だけで、1度だけ回して使い回す。録った回分の全部の欄と、出来事の全部を、
tickごとに控えた世界の値から、ここに別に書いた式（docs/design/stage2.md の4章の数。replay.py の関数と値を引かない）で作った整数と、== で比べる。
後半は、作り物の世界（車の値は一定。周回判定だけが実物で、進む距離を渡す）。残す範囲、長さの上限、補間しない印、録り終えること。
画面の状態につないだ録りは tests/test_flow.py、音の判定は tests/test_audio_model.py、コースの範囲は tests/test_track.py。
"""
import functools
import json
import math
import struct
import zlib
from types import SimpleNamespace
from typing import NamedTuple

import pytest

import data_reference
import fingerprint
import input_reference
import replay_snapshot
from cp_core import audio_model, camera, replay, track, vehicle
from cp_core.controls import IDLE
from cp_core.input_frame import NEUTRAL
from cp_core.options import StartSpec
from cp_core.race import LapCounter, LapEvent
from cp_core.replay import Event, Grid, Head, Recorder, Replay, Sample
from driver import Driver, DriverConfig

DATA = input_reference.load_data()
CHASE = camera.spec_from_entry(DATA.entry("cameras", camera.CHASE))
SCENARIOS = ("lap_2700", "akane_2400", "wall_780")
KERBS = "kerbs"  # 縁石とカウンターを通す周回の名
SAMPLE_FORMAT, EVENT_FORMAT = "<HHHbbbBBBBb", "<IBBBxHI"
KINDS = {"start": 1, "lap": 2, "void_lap": 3, "resync": 4, "contact": 5, "recover": 6}
MARGIN_M = 2.0  # コースの範囲の、壁の外の余白


# --- 本物の世界を回して、tickごとの値を控える ---
class Row(NamedTuple):
    """1 tick分の、世界の値の控え。"""

    x: float
    z: float
    heading: float
    axf: float
    ayf: float
    steer: float
    rpm: float
    gear: int
    shift_left: int
    speed: float
    throttle: float
    brake: float
    marks: tuple  # ABS、TCS、カウンター
    surfaces: tuple
    use: float  # 道の内の輪の、使用率の大きさの、いちばん大きい値
    impact: float
    turn: float
    lap_events: tuple
    laps: int
    history: tuple


class Run(NamedTuple):
    rows: list  # Row。番号が tick（0は、作った直後）
    made: Replay
    summary: dict


def row_of(sim, turn: float) -> Row:
    car, command = sim.car, sim.command
    uses = [max(abs(side), abs(along)) for side, along, name in zip(car.wheel_sy, car.wheel_util, sim.wheel_surfaces) if name in ("asphalt", "kerb")]
    return Row(
        car.x, car.z, car.heading, car.axf, car.ayf, car.steer, car.rpm, car.gear, car.shift_left, car.speed, command.throttle, command.brake,
        (command.abs_active, command.tcs_active, command.counter), sim.wheel_surfaces, max(uses, default=0.0), sim.impact, turn,
        sim.lap_events, sim.laps.laps, sim.laps.history,
    )


def recorded(sim, frame_of, ticks: int) -> Run:
    """世界と録る係だけを ticks 回す（道具 fingerprint が、写しを録るのと同じ関数）。frame_of(世界) は、次のtickの入力フレーム。

    tickごとの値は、世界から直に控える。カメラを回す角も、録る関数からは受け取らず、ここで進める。
    """
    rows = []

    def seen(sim) -> None:
        rows.append(row_of(sim, camera.follow_slip(CHASE, rows[-1].turn, sim.car.vx, sim.car.vy) if rows else 0.0))

    made = replay_snapshot.record(sim, frame_of, ticks, seen)
    return Run(rows, made, sim.summary())


@functools.cache
def run_of(name: str) -> Run:
    if name == KERBS:  # 縁石は、筋書き3本では、1度も通らない
        driver = Driver(DriverConfig(analog=False, grip=0.98, seed=3))
        return recorded(input_reference.make_sim(0, None, StartSpec("kazane", "akane_short", input_reference.tool_options())), driver.decide, 9000)
    chosen = fingerprint.scenario_named(name)
    script = fingerprint.script_of(chosen)[1]
    return recorded(input_reference.make_sim(chosen.seed, None, chosen.start), lambda sim: input_reference.frame_at(script, sim.tick), chosen.ticks)


# --- 別に書いた式 ---
@functools.cache
def sounds_of(name: str) -> tuple:
    """tickごとの、音の結論 (種類, 量, 縁石, 接触) を、控えから数え直す。番号が tick（0は、鳴っていない）。"""
    entry = DATA.entry("audio", "default")
    skid, rough, kerb, contact = (entry[key] for key in ("skid", "rough", "kerb", "contact"))
    ringing, low, last_contact, found = False, 0, -1000, [(None, 0.0, False, False)]
    for tick, row in enumerate(run_of(name).rows[1:], start=1):
        off_road = sum(surface in ("grass", "gravel") for surface in row.surfaces) >= rough["wheels"]
        if off_road or row.speed < skid["min_speed_m_s"]:
            ringing, low = False, 0
        elif ringing:
            low = low + 1 if row.use < skid["use_off"] else 0
            ringing = low < skid["off_ticks"]
        else:
            ringing, low = row.use >= skid["use_on"], 0
        hit = row.impact >= contact["min_speed_m_s"] and tick - last_contact >= contact["gap_ticks"]
        last_contact = tick if hit else last_contact
        kind = "skid" if ringing else "rough" if off_road and row.speed >= rough["min_speed_m_s"] else None
        amount = min(max((row.use - skid["use_off"]) / skid["amount_span"], 0.0), 1.0) if ringing else 0.0
        found.append((kind, amount, row.surfaces.count("kerb") >= kerb["wheels"] and row.speed >= kerb["min_speed_m_s"], hit))
    return tuple(found)


def grid_by_hand(course) -> tuple:
    """左右の壁の点の外接箱に、余白を足した範囲の、(原点 x, z（mm）, 刻み x, z（µm）)。"""
    xs, zs = [], []
    for index in range(course.n):
        x, z, heading, _, _, left, right = course.sample(index)
        for wall in (left, -right):
            xs.append(x - wall * math.sin(heading))
            zs.append(z + wall * math.cos(heading))
    lows = [math.floor((min(places) - MARGIN_M) * 1000) for places in (xs, zs)]
    return (*lows, *(math.ceil(((max(places) + MARGIN_M) * 1000 - low) * 1000 / 65535) for places, low in zip((xs, zs), lows)))


def signed_byte(value: float) -> int:
    return min(127, max(-127, round(value)))


def samples_by_hand(name: str) -> list:
    """回分の全部の欄（整数）を、控えから作る。"""
    rows, sounds, made = run_of(name).rows, sounds_of(name), run_of(name).made
    x_mm, z_mm, step_x, step_z = grid_by_hand(track.build_track(DATA.entry("tracks", made.track_id)))
    found = []
    for tick in range(0, len(rows), 3):
        row, (kind, amount, _, _) = rows[tick], sounds[tick]
        near = range(max(1, tick - 2), tick + 1)  # 前の回分より後の3 tick（tick 0 は、空）
        abs_active, tcs_active, counter = (any(rows[t].marks[index] for t in near) for index in range(3))
        flags = (0 if row.gear == vehicle.REVERSE else row.gear) + 8 * any(rows[t].brake > 0.05 for t in near) + 32 * abs_active + 64 * tcs_active + 128 * counter
        found.append((
            round((row.x * 1e6 - x_mm * 1e3) / step_x), round((row.z * 1e6 - z_mm * 1e3) / step_z), round(row.heading * 65536 / math.tau) & 65535,
            signed_byte(row.axf / (0.0125 * 9.81)), signed_byte(row.ayf / (0.0125 * 9.81)), signed_byte(row.steer / 0.005),
            min(255, max(0, round(255 * math.log2(row.rpm / 600) / math.log2(8400 / 600)))),
            flags, (0 if row.shift_left > 0 else round(15 * row.throttle)) + 16 * any(sounds[t][2] for t in near),
            {None: 0, "rough": 255}.get(kind, 1 + round(253 * amount)), signed_byte(row.turn / math.radians(0.25)),
        ))
    return found


def place_of(time_s: float) -> int:
    """時刻（秒）を含む、256分の1 tick の区切り。区切りの間なら、後ろの区切り（秒へ直したときの誤差で、ちょうどの時刻が、1つ先へ行かないように）。"""
    near = round(time_s * 15360)
    return near if abs(time_s * 15360 - near) < 1e-6 else math.floor(time_s * 15360) + 1


def events_by_hand(name: str) -> list:
    """出来事の全部を、控えから作る。"""
    found = []
    for tick, (row, sound) in enumerate(zip(run_of(name).rows, sounds_of(name), strict=True)):
        for event in row.lap_events if tick else ():
            if event.kind != "gate":
                at = place_of(event.time_s)
                a, b = {"start": (row.laps + 1, 0), "resync": (0, 0)}.get(event.kind) or (row.laps, row.history[-1][0])
                found.append((at // 256, at % 256, KINDS[event.kind], 0, a, b))
        if sound[3]:
            found.append((tick, 0, KINDS["contact"], 0, min(65535, round(100 * row.impact)), 0))
    return found


def samples_of(made: Replay) -> list:
    return list(struct.iter_unpack(SAMPLE_FORMAT, made.samples[0]))


# --- 録った値と、出来事 ---
@pytest.mark.parametrize("name", [*SCENARIOS, KERBS])
def test_replay_every_field_of_every_sample_is_the_value_of_the_world(name):
    run = run_of(name)
    got, want = samples_of(run.made), samples_by_hand(name)
    assert run.made.count == len(got) == len(want) == (len(run.rows) - 1) // 3 + 1 > 100
    wrong = [(index, a, b) for index, (a, b) in enumerate(zip(got, want)) if a != b]
    assert wrong == [], (len(wrong), wrong[:3])
    assert run.made.grid == grid_by_hand(track.build_track(DATA.entry("tracks", run.made.track_id)))
    assert got[0][7:] == (1, 0, 0, 0)  # 作った直後の1回分は、1速で、印は、どれも立たない


def test_replay_the_compared_runs_pass_through_everything_that_is_recorded():
    # 比べた4本を合わせて、どれも1回分以上（0なら、比べたことにならない）。印は、録るtickでは消えているものも、残っている。
    counts, faded = dict.fromkeys(("lamp", "abs", "tcs", "counter", "kerb", "skid", "rough", "shifting", "geared", "reverse", "contact"), 0), 0
    for name in (*SCENARIOS, KERBS):
        rows, got = run_of(name).rows, samples_of(run_of(name).made)
        flags, tyres = [sample[7] for sample in got], [sample[9] for sample in got]
        for key, bit in (("lamp", 8), ("abs", 32), ("tcs", 64), ("counter", 128)):
            counts[key] += sum(bool(value & bit) for value in flags)
        counts["kerb"] += sum(sample[8] >= 16 for sample in got)
        counts["skid"] += sum(0 < tyre < 255 for tyre in tyres)
        counts["rough"] += tyres.count(255)
        counts["shifting"] += sum(row.shift_left > 0 and row.throttle > 0.0 and sample[8] & 15 == 0 for row, sample in zip(rows[::3], got))  # 踏んだまま、変速中で0
        counts["geared"] += sum(a & 7 != b & 7 for a, b in zip(flags, flags[1:]))
        counts["reverse"] += sum(value & 7 == 0 for value in flags)
        counts["contact"] += sum(event.kind == KINDS["contact"] for event in run_of(name).made.events)
        faded += sum(bool(value & 64) and not row.marks[1] for value, row in zip(flags, rows[::3]))
    assert min(counts.values()) >= 1 and faded >= 1, (counts, faded)


@pytest.mark.parametrize("name", [*SCENARIOS, KERBS])
def test_replay_every_event_is_the_event_of_the_world(name):
    made = run_of(name).made
    assert [tuple(event) for event in made.events] == events_by_hand(name) != []
    times = [(event.tick, event.sub) for event in made.events]
    assert times == sorted(times) and made.head == Head(0, None, (), None, True)  # 頭を捨てていない


@pytest.mark.parametrize("name", SCENARIOS)
def test_replay_recording_does_not_touch_the_world(name):
    assert run_of(name).summary == fingerprint.summary_of(fingerprint.scenario_named(name))


@pytest.mark.parametrize("name", [*SCENARIOS, KERBS])
def test_replay_a_sample_comes_back_in_the_units_of_the_world(name):
    # 物理の単位へ戻した値は、録ったtickの値と、刻みの半分まで。戻した値を、もう1度詰めると、同じバイト列。
    run = run_of(name)
    grid, blob = run.made.grid, run.made.samples[0]
    half = {"x": grid.step_x_um / 2e6, "z": grid.step_z_um / 2e6, "axf": 0.0125 * 9.81 / 2, "ayf": 0.0125 * 9.81 / 2, "steer": 0.0025, "turn": math.radians(0.125)}
    for index, row in enumerate(run.rows[::3]):
        back = replay.unpack_sample(grid, blob, index)
        assert replay.pack_sample(grid, back) == blob[14 * index:14 * index + 14], index
        far = {
            "x": back.x - row.x, "z": back.z - row.z, "axf": back.accel_long - row.axf, "ayf": back.accel_lat - row.ayf, "steer": back.steer - row.steer, "turn": back.turn - row.turn,
        }
        assert all(abs(far[key]) <= half[key] + 1e-9 for key in half), (index, far)
        assert abs(math.remainder(back.heading - row.heading, math.tau)) <= math.pi / 65536 + 1e-9 and -math.pi < back.heading <= math.pi
        assert abs(math.log(back.rpm / row.rpm)) <= math.log(14.0) / 510 + 1e-9 and back.gear == row.gear
        assert back.throttle == pytest.approx(0.0 if row.shift_left > 0 else row.throttle, abs=1 / 30 + 1e-9)
        kind, amount, _, _ = sounds_of(name)[3 * index]
        assert back.tyre == kind and back.amount == pytest.approx(amount, abs=1 / 506 + 1e-9)


def test_replay_carries_the_car_the_course_and_the_way_it_was_driven():
    made = run_of("akane_2400").made
    assert (made.mode, made.track_id, made.track_version, made.layout, made.rate) == ("time_attack", "akane_short", DATA.entry("tracks", "akane_short")["data_version"], "forward", 3)
    assert made.cars == (("shirogane", DATA.entry("cars", "shirogane")["data_version"], "silver", (3, 3, 3, 3, 3, 2), "AT", True),)
    with pytest.raises(AttributeError):
        made.count = 0
    # 中身の要約値は、回分と、詰めた出来事の順の crc32。回分か出来事が1つ違えば、変わる。
    events = b"".join(struct.pack(EVENT_FORMAT, *event) for event in made.events)
    assert made.content_crc == zlib.crc32(made.samples[0] + events) and len(events) == 14 * len(made.events) > 0


def test_replay_carries_the_options_that_are_not_the_usual_ones():
    # 道具の既定（AT、アシストON、標準のセッティング）と、どれも違う走らせ方。既定の値を、決め打ちで入れていないこと。
    options = input_reference.tool_options(assist=False, transmission="MT", setup=(1, 5, 2, 4, 3, 1))
    sim = input_reference.make_sim(0, None, StartSpec("arashi", "test_loop", options))
    run = recorded(sim, lambda sim: NEUTRAL, 57)
    assert run.made.cars == (("arashi", DATA.entry("cars", "arashi")["data_version"], "blue", (1, 5, 2, 4, 3, 1), "MT", False),)


# --- 形の表 ---
# 設計4.1の表。(名, 型, step, unit, low, high) と、その欄だけの値。
FIELDS = [
    ("x", "H", 1, "grid step_x_um", 0, 65535, {}),
    ("z", "H", 1, "grid step_z_um", 0, 65535, {}),
    ("heading", "H", 1, "1/65536 turn", 0, 65535, {}),
    ("accel_long", "b", 125, "1e-4 g", -127, 127, {}),
    ("accel_lat", "b", 125, "1e-4 g", -127, 127, {}),
    ("steer", "b", 5, "mrad", -127, 127, {}),
    ("rpm", "B", 1, "1/255 of log(rpm_high / rpm_low)", 0, 255, {"rpm_low": 600, "rpm_high": 8400}),
    ("flags", "B", 1, "bits", 0, 255, {"gear_high": 7}),
    ("pedal", "B", 1, "bits", 0, 31, {"throttle_high": 15}),
    ("tyre", "B", 1, "sound", 0, 255, {"silent": 0, "skid_low": 1, "skid_high": 254, "rough": 255}),
    ("turn", "b", 25, "1e-2 deg", -127, 127, {}),
]
LAP_NUMBER, LAP_TIME = {"parts": 1, "unit": "lap"}, {"parts": 1000, "unit": "s"}


def test_replay_layout_is_the_table_of_the_design():
    assert (replay.SAMPLE.format, replay.SAMPLE.size, replay.EVENT.format, replay.EVENT.size) == (SAMPLE_FORMAT, 14, EVENT_FORMAT, 14)
    assert (replay.RATE, replay.SUBS, replay.FORMAT) == (3, 256, (0, 1))
    layout = replay.LAYOUT
    assert list(layout) == ["sample", "bits", "event"] and json.loads(json.dumps(layout)) == layout
    assert layout["sample"] == [
        {"name": name, "type": kind, "step": step, "unit": unit, "low": low, "high": high, **more} for name, kind, step, unit, low, high, more in FIELDS
    ]
    assert layout["bits"] == {"flags": {"gear": 0, "lamp": 3, "jump": 4, "abs": 5, "tcs": 6, "counter": 7}, "pedal": {"throttle": 0, "kerb": 4}}
    assert layout["event"] == {
        "fields": [
            {"name": "tick", "type": "I", "parts": 1, "unit": "tick"}, {"name": "sub", "type": "B", "parts": 256, "unit": "tick"}, {"name": "kind", "type": "B"},
            {"name": "car", "type": "B"}, {"name": "pad", "type": "x"}, {"name": "a", "type": "H", "high": 65535}, {"name": "b", "type": "I", "high": 2 ** 32 - 1},
        ],
        "kinds": KINDS,
        "values": {
            "start": {"a": LAP_NUMBER}, "lap": {"a": LAP_NUMBER, "b": LAP_TIME}, "void_lap": {"a": LAP_NUMBER, "b": LAP_TIME}, "contact": {"a": {"parts": 100, "unit": "m/s"}},
        },
    }
    assert Event._fields == tuple(field["name"] for field in layout["event"]["fields"] if field["name"] != "pad")
    kinds = set()

    def walk(value) -> None:  # 小数と真偽を入れない（写しに書いて、照らすため）
        kinds.add(type(value))
        for inner in value.values() if type(value) is dict else value if type(value) is list else ():
            walk(inner)

    walk(layout)
    assert kinds == {dict, list, int, str}


def test_replay_grid_starts_below_the_course_and_reaches_its_far_end():
    # 原点は切り捨て（mm）、刻みは切り上げ（µm）。範囲の両端が、16ビットに収まる。
    assert replay.grid_of((-1.0004, 64.5346, 10.0, 10.0 + 65.535)) == Grid(-1001, 10000, 1001, 1000)
    for name in DATA.ids("tracks"):
        bounds = track.build_track(DATA.entry("tracks", name)).bounds()
        grid = replay.grid_of(bounds)
        assert all(type(value) is int for value in grid)
        for low, high, origin, step in ((bounds[0], bounds[1], grid[0], grid[2]), (bounds[2], bounds[3], grid[1], grid[3])):
            assert origin / 1000 <= low < (origin + 1) / 1000 and origin / 1000 + 65535 * step / 1e6 >= high > origin / 1000 + 65535 * (step - 1) / 1e6


SOMEWHERE = Sample(1.0, 2.0, 0.0, 0.0, 0.0, 0.0, 600.0, 1, False, False, False, False, False, 0.0, False, None, 0.0, 0.0)


@pytest.mark.parametrize("change, field, value", [
    ({"x": -5.0}, 0, 0), ({"x": 900.0}, 0, 65535), ({"z": 900.0}, 1, 65535), ({"heading": -math.pi}, 2, 32768), ({"heading": math.pi}, 2, 32768), ({"heading": -1e-9}, 2, 0),
    ({"z": -5.0}, 1, 0), ({"accel_long": 30.0}, 3, 127), ({"accel_long": -30.0}, 3, -127), ({"accel_lat": 30.0}, 4, 127), ({"accel_lat": -30.0}, 4, -127), ({"accel_lat": -9.81}, 4, -80),
    ({"turn": 2.0}, 10, 127), ({"steer": 1.2}, 5, 127), ({"steer": -1.2}, 5, -127), ({"steer": 0.55}, 5, 110),
    ({"rpm": 0.0}, 6, 0), ({"rpm": 8400.0}, 6, 255), ({"rpm": 20000.0}, 6, 255), ({"gear": -1}, 7, 0), ({"gear": 7}, 7, 7), ({"gear": 8}, 7, 7), ({"gear": 3, "jump": True}, 7, 19),
    ({"throttle": 1.0, "kerb": True}, 8, 31), ({"tyre": "skid"}, 9, 1), ({"tyre": "skid", "amount": 1.0}, 9, 254), ({"tyre": "rough"}, 9, 255),
    ({"turn": math.radians(30.0)}, 10, 120), ({"turn": -2.0}, 10, -127),
])
def test_replay_a_value_beyond_the_range_is_cut_at_its_end(change, field, value):
    # 範囲の外は、端で切る（別の欄のビットへ、あふれない）。符号つき1バイトの −128 は使わない。
    grid = Grid(0, 0, 10000, 10000)
    got = struct.unpack(SAMPLE_FORMAT, replay.pack_sample(grid, SOMEWHERE._replace(**change)))
    plain = struct.unpack(SAMPLE_FORMAT, replay.pack_sample(grid, SOMEWHERE))
    assert plain == (100, 200, 0, 0, 0, 0, 0, 1, 0, 0, 0) and got == (*plain[:field], value, *plain[field + 1:])


def test_replay_the_unused_bits_of_the_pedal_are_not_read():
    blob = bytearray(replay.pack_sample(Grid(0, 0, 10000, 10000), SOMEWHERE._replace(throttle=0.4, kerb=True)))
    before = replay.unpack_sample(Grid(0, 0, 10000, 10000), blob)
    blob[11] |= 0b11100000
    assert replay.unpack_sample(Grid(0, 0, 10000, 10000), blob) == before and before.kerb is True and before.throttle == pytest.approx(0.4)


def out_of_range(data) -> list:
    """量子化の範囲に入らない定義の一覧。(表, id, 何が)。"""
    found = []
    for name in data.ids("tracks"):
        grid = replay.grid_of(track.build_track(data.entry("tracks", name)).bounds())
        found += [("tracks", name, "step")] * (max(grid.step_x_um, grid.step_z_um) > 20_000)
    for name in data.ids("cars"):
        spec = vehicle.spec_from_entry(data.entry("cars", name))
        found += [("cars", name, "steer")] * (spec.max_steer > 0.635) + [("cars", name, "gears")] * (spec.n_gears > 7)
        found += [("cars", name, "idle")] * (spec.idle_rpm < 600.0) + [("cars", name, "redline")] * (spec.redline_rpm > 8400.0)
    return found + [("cameras", name, "slip") for name in data.ids("cameras") if data.entry("cameras", name)["slip_max_deg"] > 31.75]


@pytest.mark.parametrize("pack", [None, *data_reference.pack_names()])
def test_replay_every_course_car_and_view_fits_in_the_range(pack):
    # 範囲に入らないものは、録ると、端で切れて、黙って違う値になる。出荷するデータと、試験用データの全部で見る。
    assert out_of_range(input_reference.load_data(pack)) == []


def test_replay_the_range_check_finds_what_does_not_fit():
    class Changed:
        """1つの表の1項目だけを、書き換えた定義。"""

        def __init__(self, table: str, ident: str, change) -> None:
            self.table, self.ident, self.change = table, ident, change

        def ids(self, table: str) -> tuple:
            return DATA.ids(table)

        def entry(self, table: str, ident: str) -> dict:
            made = DATA.entry(table, ident)
            if (table, ident) == (self.table, self.ident):
                self.change(made)
            return made

    def wide(entry: dict) -> None:
        for point in entry["control_points"]:
            point["x_m"] *= 6.0

    for table, ident, change, what in (
        ("tracks", "test_loop", wide, "step"),
        ("cars", "arashi", lambda entry: entry["steering"].update(max_steer_rad=0.64), "steer"),
        ("cars", "arashi", lambda entry: entry["drivetrain"].update(gears=[3.0, 2.4, 2.0, 1.7, 1.4, 1.2, 1.1, 1.0]), "gears"),
        ("cars", "tsubame", lambda entry: entry["engine"].update(idle_rpm=599.0), "idle"),
        ("cars", "tsubame", lambda entry: entry["engine"].update(redline_rpm=8401.0), "redline"),
        ("cameras", "chase", lambda entry: entry.update(slip_max_deg=32.0), "slip"),
    ):
        assert out_of_range(Changed(table, ident, change)) == [(table, ident, what)]


# --- 作り物の世界 ---
LOOP = track.build_track(DATA.entry("tracks", "test_loop"))  # 全長は、約732.7 m
BRAKING = IDLE._replace(brake=1.0, abs_active=True)


class FakeWorld:
    """作り物の世界。周回判定だけが実物で、車の値は一定。進む距離、当たり始めの速さ、指令を、テストが渡す。

    向きは、回分の番号（tick ÷ 3）を、そのまま量子化した値になる角。録った回分が、どのtickのものかを、向きから読める。
    """

    def __init__(self, before_line_m: float = 10.0) -> None:
        self.car_id, self.track_id, self.options, self.track, self.spec = "kazane", LOOP.track_id, input_reference.tool_options(), LOOP, None
        self.car = SimpleNamespace(
            x=10.0, z=5.0, heading=0.0, axf=0.0, ayf=0.0, steer=0.0, rpm=850.0, gear=1, shift_left=0, speed=0.0, wheel_sy=[0.0] * 4, wheel_util=[0.0] * 4,
        )
        self.command, self.wheel_surfaces, self.impact, self.tick = IDLE, ("asphalt",) * 4, 0.0, 0
        self.s = LOOP.line_s - before_line_m
        self.laps, self.lap_events = LapCounter(LOOP, self.s % LOOP.length, 0), ()

    def step(self, move_m: float, impact: float, command) -> None:
        self.tick += 1
        self.s += move_m
        self.impact, self.command = impact, command
        self.car.heading = self.tick // 3 * math.tau / 65536
        self.lap_events = self.laps.update(self.s % LOOP.length, self.tick)


class Ride:
    """作り物の世界を、録りながら進める。残っているはずの値を、録る係を見ずに、周回判定から控える。"""

    def __init__(self, before_line_m: float = 10.0) -> None:
        self.world = FakeWorld(before_line_m)
        self.recorder = Recorder(self.world, DATA)
        self.counters = [self.counter()]  # tickごとの、周回判定の値（番号が tick）
        self.starts = []  # 終えた周の、始まりの時刻（秒）。終えた順
        self.log = []  # 起きた出来事の全部。(256分の1 tick の時刻, 種類, a, b)
        self.most = 0  # 残っていた回分の、いちばん多い数

    def counter(self) -> tuple:
        laps = self.world.laps
        return laps.laps, laps.best_ms, laps.history, laps.lap_start, laps.lap_valid

    def go(self, move_m: float = 0.0, ticks: int = 1, impact: float = 0.0, command=IDLE) -> "Ride":
        world, laps = self.world, self.world.laps
        for _ in range(ticks):
            began = laps.lap_start
            world.step(move_m, impact, command)
            for event in world.lap_events:
                if event.kind in ("lap", "void_lap"):
                    self.starts.append(began)
                    self.log.append((place_of(event.time_s), KINDS[event.kind], laps.laps, laps.history[-1][0]))
                elif event.kind != "gate":
                    self.log.append((place_of(event.time_s), KINDS[event.kind], laps.laps + 1 if event.kind == "start" else 0, 0))
            self.recorder.after_tick(world, 0.0)
            self.counters.append(self.counter())
            self.most = max(self.most, self.recorder.count)
        return self

    def lap(self, ticks: int, recover_at: int = -1) -> "Ride":
        """1周ぶんの距離を、ticks で進む。recover_at なら、そこで、コース中央へ戻す。"""
        for tick in range(ticks):
            self.go(LOOP.length / ticks)
            if tick == recover_at:
                self.recover()
        return self

    def recover(self) -> "Ride":
        self.world.laps.void_lap()
        event = (self.world.tick * 256, KINDS["recover"], 0, 0)
        if self.log[-1:] != [event]:  # tick を進めずに続けて戻したときは、1つにまとめる
            self.log.append(event)
        self.recorder.after_recover(self.world)
        return self

    def check(self, made: Replay, first: int) -> None:
        """残っている範囲の頭が、世界の tick first で、回分、出来事、頭の状態が、控えと合う。"""
        assert made.count == len(made.samples[0]) // 14 == (self.world.tick - first) // 3 + 1
        assert [sample[2] for sample in samples_of(made)] == [(first // 3 + index) % 65536 for index in range(made.count)]
        last = 3 * (made.count - 1) * 256
        want = [(min(at - first * 256, last), kind, a, b) for at, kind, a, b in self.log if at >= first * 256]
        assert [(event.tick * 256 + event.sub, event.kind, event.a, event.b) for event in made.events] == want
        assert all(event.car == 0 and 0 <= event.sub < 256 for event in made.events)
        on_the_head = any(at == first * 256 and kind != KINDS["recover"] for at, kind, _, _ in self.log)  # 頭とちょうど同じ時刻の出来事は、まだ当てていない
        laps, best, history, start, valid = self.counters[first - on_the_head]
        assert made.head == Head(laps, best, history, None if start is None else divmod(place_of(start) - first * 256, 256), valid)
        # 残りの出来事を当てると、最後の、周回判定の値になる。
        end = functools.reduce(replay.advance, made.events, made.head)
        laps, best, history, start, valid = self.counter()
        assert (end.laps, end.best_ms, end.history, end.lap_valid) == (laps, best, history, valid)
        assert end.lap_start is None if start is None else abs(end.lap_start[0] * 256 + end.lap_start[1] + first * 256 - start * 15360) <= 1.0


# --- 接触 ---
def test_replay_contacts_are_the_ones_that_would_be_heard():
    # 前の接触の音から、決めた間隔が空いていない当たりと、下の速さに届かない当たりは、録らない（ちょうどなら、録る）。間隔と速さは、audio.json から引く。
    # 速さは cm/s に丸め、16ビットで切る。ラインを越えるtickと、当たるtickが同じなら、越えた時刻が先。
    contact = DATA.entry("audio", "default")["contact"]
    gap, floor_m_s = contact["gap_ticks"], contact["min_speed_m_s"]
    assert gap >= 2 and 0.0 < floor_m_s < 600.0  # 下の並びの前提
    second, slow, fast, line = 5 + gap, 5 + 2 * gap, 6 + 2 * gap, 5 + 4 * gap
    hits = {  # tick → (当たり始めの速さ, 録るはずの a。録らないなら None)
        5: (floor_m_s, round(100 * floor_m_s)),  # ちょうど、下の速さ
        second - 1: (floor_m_s + 4.0, None),  # 間隔の、1つ手前
        second: (floor_m_s + 1.504, round(100 * floor_m_s + 150.4)),  # ちょうど、間隔どおり
        slow: (floor_m_s - 1e-6, None),  # わずかに、下の速さより遅い（間隔は空いている。ここから数え直さない）
        fast: (700.0, 65535),
        line: (floor_m_s + 0.5, round(100 * floor_m_s + 50)),
        line + 1: (floor_m_s + 1.0, None),
    }
    ride = Ride(before_line_m=100.0)
    for tick in range(1, line + 60):
        ride.go(100.0 / (line - 0.5), impact=hits.get(tick, (0.0, None))[0])  # ラインは、tick line の真ん中で越える
    want = [(tick, 0, KINDS["contact"], a) for tick, (_, a) in hits.items() if a is not None]
    want.insert(-1, (line - 1, 128, KINDS["start"], 1))
    assert [(event.tick, event.sub, event.kind, event.a) for event in ride.recorder.finish().events] == want and len(want) == 5


def test_replay_numbers_too_large_for_an_event_are_cut():
    # 周の番号（16ビット）と、ラップ（32ビット。約50日）。詰めるときに、例外にならない。
    ride = Ride().go(1.0, 60)
    ride.world.laps = SimpleNamespace(laps=70_000, history=((5_000_000_000, True),))
    ride.world.lap_events = (LapEvent("lap", 70_000, 60.5 / 60),)
    ride.world.tick += 3
    ride.recorder.after_tick(ride.world, 0.0)
    made = ride.recorder.finish()
    assert made.events[-1] == Event(60, 128, KINDS["lap"], 0, 65535, 2 ** 32 - 1) and type(made.content_crc) is int


# --- 頭の状態 ---
def test_replay_the_head_follows_the_lap_counter_while_it_waits_for_the_line():
    # 実物の周回判定と同じ：ライン待ちの間は、いつも有効。コース中央へ戻しても変わらず、無効の周の途中でライン待ちに戻れば、有効に戻る。
    def after(head: Head, *events: tuple) -> Head:
        return functools.reduce(replay.advance, (Event(tick, 7, KINDS[kind], 0, 1, 0) for kind, tick in events), head)

    done = (2, 61000, ((61000, True), (63000, True)))
    waiting = Head(*done, None, True)
    assert after(waiting, ("recover", 5)) == waiting
    assert after(waiting, ("start", 9)) == after(waiting, ("start", 9), ("contact", 10)) == Head(*done, (9, 7), True)
    assert after(waiting, ("start", 9), ("recover", 12)) == Head(*done, (9, 7), False)
    assert after(waiting, ("start", 9), ("recover", 12), ("resync", 20)) == waiting
    assert after(waiting, ("start", 9), ("recover", 12), ("resync", 20), ("start", 30)) == Head(*done, (30, 7), True)


@pytest.mark.parametrize("past_the_line_m", [0.001, 0.5, 0.999, 1.0])
def test_replay_the_lap_changes_on_the_same_tick_as_in_the_race(past_the_line_m):
    # ラインを越えたのが、tickの境目のすぐ後でも、すぐ前でも、ちょうどでも、頭の状態に、そのtickまでの出来事を当てた値は、どのtickでも、走行中の周回判定と同じ。
    ride = Ride(before_line_m=31.0 - past_the_line_m)  # 1 tickに1 m。31 tick目の終わりに、ラインの past_the_line_m 先にいる
    ride.go(1.0, 31 + 733).go(-1.0, 420).go(1.0, 40)  # 周を始め、1周を終え、半周を超えて戻って、ライン待ちになる
    made = ride.recorder.finish()
    assert [event.kind for event in made.events] == [KINDS["start"], KINDS["lap"], KINDS["resync"]] and made.head == Head(0, None, (), None, True)
    for tick, (laps, best, history, start, valid) in enumerate(ride.counters[:3 * made.count - 3]):
        now = functools.reduce(replay.advance, (event for event in made.events if event[:2] <= (tick, 0)), made.head)
        assert (now.laps, now.best_ms, now.history, now.lap_valid, now.lap_start is None) == (laps, best, history, valid, start is None), tick


# --- 残す範囲 ---
@pytest.mark.parametrize("odd", ["early", "late"])
def test_replay_keeps_the_last_five_laps_and_the_one_being_driven(odd):
    # 8周を終える。無効の周と、ライン待ちに戻った所が、捨てた範囲にある場合（頭の状態に入る）と、残した範囲にある場合（出来事に残る）。
    ride = Ride().go(5.0, 7)  # 助走
    lengths, checked = (71, 52, 45, 62, 53, 48, 58, 51, 66), 0
    for number, ticks in enumerate(lengths, start=1):
        void, resync = (2, 3) if odd == "early" else (7, 8)
        if number == resync:  # 途中で、離れた所へ置き直した。ライン待ちに戻り、次のラインから、始め直す（この回は、周を終えない）
            ride.go(15.0, 20).go(-200.0)
        ride.lap(ticks, recover_at=20 if number == void else -1).go(5.0, 3)  # 終えた後の、録るtickまで（最後の回分より後の出来事は、寄せられる）
        done = len(ride.starts)
        first = 0 if done <= 5 else math.floor(ride.starts[-5] * 60 / 3) * 3  # 残す中で、いちばん古い周の始まりを含む回分
        made = ride.recorder.finish()
        ride.check(made, first)
        checked += done > 5
        # 残る周は、5つまで（始まりが、残した範囲の中にある周を数える）。頭の出来事は、頭の回分の0〜2 tick後。
        if done > 5:
            assert sum(start * 60 >= first for start in ride.starts) == 5 and made.events[0].tick < 3 and made.events[0].kind in (1, 2, 3)
    assert ride.world.laps.laps == len(ride.starts) == 8 and checked >= 3
    # 場面が、ぬるくなっていない：無効の周、ライン待ちに戻した、コース中央へ戻した、が、どれも起きていて、残した範囲か、捨てた範囲の、狙ったほうにある。
    kept, happened = {event.kind for event in made.events}, {kind for _, kind, _, _ in ride.log}
    odd_kinds = {KINDS[name] for name in ("void_lap", "resync", "recover")}
    assert odd_kinds <= happened and kept & odd_kinds == (odd_kinds if odd == "late" else set())
    assert [valid for _, valid in made.head.history] == [True, odd == "late"]


def test_replay_a_lap_that_starts_exactly_on_the_head_stays_in_the_events():
    # 頭の時刻と、ちょうど同じ出来事は、残す（頭の状態には、入れない）。より前の出来事だけを、当てる。
    ride = Ride(before_line_m=30.0)
    ride.go(10.0, 3)  # 3 tick 目の終わりで、ちょうど、ラインの上
    ride.lap(30).lap(33).lap(30).lap(30).lap(30).lap(30).go(1.0, 3)
    made = ride.recorder.finish()
    assert ride.starts[1] * 60 == pytest.approx(33.0, abs=1e-6) and made.events[0][:3] == (0, 0, KINDS["lap"])
    assert made.head.laps == 0 and made.head.lap_start == (-30, 0)
    ride.check(made, 33)


# --- 長さの上限 ---
@pytest.mark.parametrize("move", ["still", "rocking"])
def test_replay_a_car_that_never_starts_a_lap_stays_under_the_limit(move):
    # 止まったまま、または、ライン待ちで前後に動くだけ。捨てられる周が無いので、頭から10秒ずつ捨てる。
    ride = Ride()
    for _ in range(9_100):
        ride.go(0.0 if move == "still" else 1.0, 2).go(0.0 if move == "still" else -1.0, 2)
    made = ride.recorder.finish()
    assert ride.most == 12_000 and ride.log == [] and made.events == ()
    ride.check(made, 3 * 200)  # 1度だけ、200回分


def test_replay_a_lap_of_more_than_ten_minutes_keeps_its_last_part_after_it_ends():
    # 周の終わりまで捨てると、残りが約100〜300回分になる。だから、周では捨てずに、200回分ずつ、4度捨てる。
    ride = Ride().go(10.0, 2).lap(37_300)  # 1 tick 目に始まり、36,792 tick 目に終わる周
    ride.go(0.0, 900)  # 終えた後に、もう1度、上限を超える
    made = ride.recorder.finish()
    ride.check(made, 2_400)
    assert ride.most == 12_000 and made.head.lap_start == (1 - 2_400, 0)
    assert [(event.tick, event.kind) for event in made.events] == [(36_792 - 2_400, KINDS["lap"])]  # その周の終わりの、約9分半が残る


@pytest.mark.parametrize("wait, first", [(14_400, 14_400), (18_003, 18_003), (18_006, 600)], ids=["four_minutes", "leaves_6000", "leaves_5999"])
def test_replay_the_wait_before_the_first_lap_is_dropped_up_to_its_start(wait, first):
    # スタート前に止まっていて、それから周を始めた回。上限を超えたら、周の始まりを含む回分まで捨てる。ただし、残りが6,000回分以上のときだけ：
    # 上限を超えた時の回分は12,001。周の始まりが6,001番目の回分なら、ちょうど6,000が残る。6,002番目なら5,999しか残らないので、200回分だけ捨てる。
    ride = Ride().go(0.0, wait).go(20.0)  # ラインは、tick wait の次のtickの、真ん中で越える
    ride.go(0.0, 36_000 - ride.world.tick)
    made = ride.recorder.finish()
    ride.check(made, first)
    assert ride.most == 12_000 and made.count == 12_001 - first // 3
    assert made.events == (Event(wait - first, 128, KINDS["start"], 0, 1, 0),) and made.head == Head(0, None, (), None, True)


def test_replay_a_car_that_drives_backwards_stays_under_the_limit():
    # 周を始めた後、半周を超えて後ろへ戻る（ライン待ちに戻る）。そのまま後ろへ走り続けて、上限を2度超える。
    ride = Ride().go(0.0, 300).go(20.0)  # 300 tick 目の次のtickの真ん中で、周が始まる
    ride.go(-2.0, 200)
    assert [kind for _, kind, _, _ in ride.log] == [KINDS["start"], KINDS["resync"]] and ride.log[1][0] == 490 * 256
    ride.go(-1.0, 36_000 - ride.world.tick)
    made = ride.recorder.finish()
    ride.check(made, 300)  # 1度目は、周の始まりを含む回分まで
    assert [event.kind for event in made.events] == [KINDS["start"], KINDS["resync"]]
    ride.go(-1.0, 300)
    made = ride.recorder.finish()
    ride.check(made, 900)  # 2度目からは、200回分ずつ。頭の状態は、ライン待ちに戻った後の値
    assert ride.most == 12_000 and made.events == () and made.head == Head(0, None, (), None, True)


def test_replay_reaches_the_limit_again_after_the_laps_were_cut():
    # 1周が約2分。6周目を終えて頭を切った後は、残した範囲の始まりの周の lap が、頭の0〜2 tick後にある。それを「次の周の始まり」に数えると、抜けられない。
    ride = Ride().go(10.0, 2)
    for _ in range(6):
        ride.lap(7_001)
    made = ride.recorder.finish()
    ride.check(made, math.floor(ride.starts[1] * 20) * 3)
    assert made.events[0].tick < 3 and 11_600 < made.count < 12_000 and made.head.laps == 0
    ride.go(LOOP.length / 7_001, 1_200)
    made = ride.recorder.finish()
    assert ride.most == 12_000 and made.head.laps == 1 and made.events[0].tick < 3  # 頭の1周だけを捨てた
    ride.check(made, math.floor(ride.starts[2] * 20) * 3)


# --- 出来事の数の上限 ---
def test_replay_returns_without_a_tick_between_them_are_one_event():
    ride = Ride().go(1.0, 90)
    for _ in range(5_000):
        ride.recover()
    made = ride.go(1.0, 3).recorder.finish()
    assert [event for event in made.events if event.kind == KINDS["recover"]] == [Event(90, 0, 6, 0, 0, 0)] and jumps(made) == [31]
    ride.check(made, 0)


@pytest.mark.parametrize("interval, looks, last_first", [
    # 見る時（戻した回数）→ (頭の tick, 残っている出来事の数)。1度目は、周の始まりと、頭の600 tick の分が外れる。2度目からは、600 tick の分だけ
    (1, {4_095: (0, 4_096), 4_096: (600, 4_097 - 598), 4_693: (600, 4_096), 4_694: (1_200, 4_097 - 600)}, 1_200),
    (2, {4_095: (0, 4_096), 4_096: (600, 4_097 - 299), 4_394: (600, 4_096), 4_395: (1_200, 4_097 - 300)}, 2_400),
], ids=["every_tick", "every_other_tick"])
def test_replay_a_car_that_is_returned_again_and_again_stays_under_the_limit_of_events(interval, looks, last_first):
    # 周を始めた後、1 tickごと（か、1 tickおき）に戻し続ける。残す出来事は、4,096個まで。超えたら、頭から200回分（600 tick）捨てる。捨てた後も、
    # 頭の状態と出来事が、実物の周回判定と合う。回分は、無くならない。
    ride = Ride().go(10.0, 2)  # 周の始まりで、1個
    for number in range(1, 5_001):
        ride.go(0.0, interval).recover()
        if number in looks:
            made, (first, events) = ride.recorder.finish(), looks[number]
            ride.check(made, first)
            assert len(made.events) == events and made.count > 1_000 and made.head.lap_valid is (first == 0)
    made = ride.lap(40).go(5.0, 3).recorder.finish()  # 無効の周を、終える
    ride.check(made, last_first)
    assert made.events[-1].kind == KINDS["void_lap"]


# --- 補間しない印と、録り終えること ---
def jumps(made: Replay) -> list:
    return [index for index, sample in enumerate(samples_of(made)) if sample[7] & 16]


@pytest.mark.parametrize("twice", [False, True])
@pytest.mark.parametrize("late", [0, 1, 2])
def test_replay_the_sample_after_a_return_says_not_to_blend(late, twice):
    # 録ったtickの直後、1 tick後、2 tick後に戻す。印は、次の回分に、1度だけ。戻す前に溜めた、尾灯とABSの印は、戻した後の回分に残さない。
    ride = Ride().go(1.0, 90)
    ride.go(1.0, late, command=BRAKING).recover()
    if twice:
        ride.recover()  # 録る前に、もう1度戻しても、落とさない
    ride.go(1.0, 60)
    made = ride.recorder.finish()
    assert jumps(made) == [31] and [sample[7] for sample in samples_of(made)] == [1] * 31 + [17] + [1] * (made.count - 32)
    assert [event for event in made.events if event.kind == KINDS["recover"]] == [Event(90 + late, 0, 6, 0, 0, 0)]  # 続けて2度でも、出来事は1つ
    # 戻した後の印は、いつもどおり、まとめる。
    ride.go(1.0, 1, command=BRAKING).go(1.0, 2)
    assert samples_of(ride.recorder.finish())[-1][7] == 1 + 8 + 32


@pytest.mark.parametrize("late", [0, 1, 2])
def test_replay_a_return_just_before_the_end_leaves_no_sample_to_mark(late):
    ride = Ride().go(1.0, 90 + late).recover()
    made = ride.recorder.finish()
    assert made.count == 31 and jumps(made) == [] and made.events[-1] == Event(90, 0, KINDS["recover"], 0, 0, 0)  # 最後の回分の時刻へ寄せる
    assert jumps(ride.go(1.0, 3).recorder.finish()) == [31]  # 録る係は、壊れない


def test_replay_a_run_shorter_than_a_second_is_not_a_replay():
    ride = Ride().go(1.0, 56)
    assert ride.recorder.count == 19 and ride.recorder.finish() is None
    ride.go(1.0)
    made = ride.recorder.finish()
    assert ride.recorder.count == made.count == 20 and made == ride.recorder.finish()  # 2度呼んでも、同じ


def test_replay_what_was_handed_over_does_not_change_when_the_recording_goes_on():
    ride = Ride().go(5.0, 7).lap(50).go(1.0, 1)
    made, again = ride.recorder.finish(), ride.recorder.finish()
    crc, count = made.content_crc, made.count
    ride.recover()
    for _ in range(7):
        ride.lap(40)
    assert (made.content_crc, made.count) == (crc, count) and made == again and ride.recorder.finish() != made


def test_replay_events_after_the_last_sample_move_to_it():
    # ラインを越えたのも、当たったのも、最後の回分（60）より後。どちらも、最後の回分の時刻、sub 0 へ寄せる。順は、そのまま。
    ride = Ride(before_line_m=61.5).go(1.0, 61).go(1.0, impact=3.0)
    made = ride.recorder.finish()
    assert made.count == 21 and made.events == (Event(60, 0, 1, 0, 1, 0), Event(60, 0, 5, 0, 300, 0))
    ride.go(1.0)  # 続きが録れれば、もとの時刻
    assert ride.recorder.finish().events == (Event(61, 128, 1, 0, 1, 0), Event(62, 0, 5, 0, 300, 0))


def test_replay_the_sound_is_judged_from_the_first_tick_and_goes_on():
    # 録る係の判定は、走行の音と同じ値で動く。1 tickも進まない間（ポーズ）は、呼ばれないので、続きから。つないだ所は、tests/test_flow.py。
    values = audio_model.values_from_entry(DATA.entry("audio", audio_model.DEFAULT_SET))
    ride = Ride()
    ride.world.car.speed, ride.world.car.wheel_sy = 20.0, [0.0, 0.0, 0.0, values.skid_on]
    ride.go(0.1, 3)
    ride.world.car.wheel_sy = [0.0, 0.0, 0.0, 0.5 * (values.skid_on + values.skid_off)]  # 鳴り止みと、鳴り始めの、線の間
    ride.go(0.1, 60)
    tyres = [sample[9] for sample in samples_of(ride.recorder.finish())]
    assert tyres[0] == 0 and len(set(tyres[2:])) == 1 and 1 < tyres[2] < tyres[1] < 255
