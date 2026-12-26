"""操作補正（cp_core.controls）と、アシスト（cp_core.assist）の式のテスト。pyxel は読み込まない。

操作補正の値は、実物の定義データ（clipping_point/data/assists.json の default）を、アプリと同じ読み方で読み、道具の走らせ方で、段階を引いて作る。
段階から値への引き直し（resolve）、既定の段階（preset_levels）、項目をまたぐ検査（assist_problems）も、ここで見る。
車の値は、実物の車（kazane）の値。舵の上限の式は、設計の「調整項目」の表（シロガネの、SPEED LOCK の段階ごとの最大舵角）とも照らす。
後退は、操作補正だけの確かめ（指示が出る条件）と、車両モデルとつないだ確かめ（実際に後ろへ進み、前進へ戻る）の両方で見る。
ここで見るのは、1つの式が、決めた量を出すこと。車とつないだ走りの良し悪し（合格の線）は、tests/test_control_scenes.py。
"""
import dataclasses
import functools
import math
from types import SimpleNamespace

import pytest

import input_reference
from cp_app import data_files
from cp_core import assist, controls, vehicle
from cp_core.controls import IDLE, ITEMS, SHIFT_DOWN, SHIFT_NONE, SHIFT_TO_FORWARD, SHIFT_TO_REVERSE, SHIFT_UP, Command, ControlParams, ControlState
from cp_core.input_frame import BUTTONS, NEUTRAL, InputFrame
from cp_core.options import LEVEL_COUNT, PEDALS
from cp_core.vehicle import DT, GRAVITY, REVERSE, Car

KMH = 3.6
HOLD_TICKS = 30  # ブレーキを0.5秒
BRAKE = InputFrame(brake_digital=1)
GAS = InputFrame(throttle_digital=1)
BOTH = InputFrame(throttle_digital=1, brake_digital=1)
LEFT_FULL = InputFrame(steer_analog=1.0)
LEFT_KEY = InputFrame(steer_digital=1)
OPTIONS = input_reference.tool_options()  # 走らせ方。道具の走らせ方


@functools.cache
def game_data():
    return data_files.load({}, None)


def entry() -> dict:
    """定義データの表 assists の項目。引くたびに、新しい複製。"""
    return game_data().entry("assists", controls.DEFAULT_SET)


@functools.cache
def params() -> ControlParams:
    return controls.resolve(entry(), OPTIONS)


@functools.cache
def unassisted() -> ControlParams:
    """アシストOFF の値。"""
    return controls.resolve(entry(), input_reference.tool_options(assist=False))


@functools.cache
def spec(car_id: str = "kazane") -> vehicle.CarSpec:
    return vehicle.spec_from_entry(game_data().entry("cars", car_id))


def moving(speed: float, gear: int = 1, car_id: str = "kazane", made: vehicle.CarSpec | None = None, **values) -> Car:
    """まっすぐ進んでいる車。滑っておらず、輪の使用率は、どれも0。values で、出す量を置き換える（車を回さずに、1つの式だけを見る）。made は、車の値（省くと、実物の car_id）。"""
    car = Car(made or spec(car_id))
    car.reset(0.0, 0.0, 0.0, speed)
    car.gear = gear
    for name, value in values.items():
        assert hasattr(car, name), name
        setattr(car, name, value)
    return car


def run(
    state: ControlState, frame: InputFrame, speed: float = 0.0, gear: int = 1, surface_mu: float = 1.0, values: ControlParams | None = None, car_id: str = "kazane",
    made: vehicle.CarSpec | None = None, **outputs,
) -> Command:
    return controls.step(values or params(), state, frame, moving(speed, gear, car_id, made, **outputs), made or spec(car_id), surface_mu)


def limit_of(kind: str, speed: float, surface_mu: float = 1.0) -> float:
    """実物の車の、舵の上限（rad）。kind は analog か digital。"""
    values = params()
    ka, km = (values.analog_ka, values.analog_km) if kind == "analog" else (values.digital_ka, values.digital_km)
    return controls.steer_limit(ka, km, values, speed, spec(), surface_mu)


# --- 操作補正の値 ---
def test_controls_params_come_from_the_shipped_entry_and_cannot_be_changed():
    values = params()
    assert type(values) is ControlParams and controls.DEFAULT_SET == "default"
    assert (values.analog_ka, values.analog_km, values.analog_full_time) == (1.0, 0.2, 0.09)  # 設計の、アナログ操作の既定の段階
    assert (values.digital_ka, values.digital_km, values.digital_full_time) == (0.92, 0.12, 0.32)  # デジタル操作の既定の段階
    assert (values.limit_mu_min, values.limit_min_speed_m_s) == (0.5, 1.0)
    assert (values.stop_speed, values.brake_hold_ticks, values.pedal_press_min) == (0.5, HOLD_TICKS, 0.1)
    assert type(values.brake_hold_ticks) is int
    with pytest.raises(AttributeError):
        values.stop_speed = 9.0


# 設計の「調整項目」の表（COUNTER の余裕と倍率は、段1 区切り3で決め直した値。キーでも、何もしないより悪くならない組）。{項目: (画面に出す名, 段階1の側の言葉, 段階5の側の言葉, {鍵: 段階1〜5の値})}。
DESIGN_ITEMS = {
    "steer_curve": ("STEER CURVE", "LINEAR", "SOFT", {"analog_k": [0.0, 0.2, 0.4, 0.6, 0.8], "digital_start": [1.0, 0.7, 0.5, 0.35, 0.2]}),
    "steer_speed": ("STEER SPEED", "SLOW", "FAST", {
        "analog_full_s": [0.16, 0.12, 0.09, 0.07, 0.05], "digital_full_s": [0.50, 0.40, 0.32, 0.25, 0.19], "digital_return_s": [0.32, 0.26, 0.21, 0.17, 0.13],
    }),
    "speed_lock": ("SPEED LOCK", "WIDE", "TIGHT", {"ka": [1.25, 1.10, 1.00, 0.92, 0.85], "km": [0.50, 0.30, 0.20, 0.12, 0.08]}),
    "counter": ("COUNTER", "OFF", "STRONG", {"gain": [0.0, 1.0, 1.0, 1.0, 1.0], "margin": [0.0, 0.0, 0.05, 0.10, 0.15], "rate": [1.0, 2.5, 3.0, 3.5, 4.0]}),
    "throttle_curve": ("THROTTLE CURVE", "LINEAR", "SOFT", {"k": [0.0, 0.2, 0.4, 0.6, 0.8]}),
    "brake_curve": ("BRAKE CURVE", "LINEAR", "SOFT", {"k": [0.0, 0.2, 0.4, 0.6, 0.8]}),
    "pedal_speed": ("PEDAL SPEED", "SLOW", "FAST", {
        "throttle_press_s": [0.50, 0.38, 0.28, 0.20, 0.12], "throttle_release_s": [0.20, 0.16, 0.12, 0.09, 0.06],
        "brake_press_s": [0.32, 0.24, 0.18, 0.13, 0.08], "brake_release_s": [0.16, 0.13, 0.10, 0.08, 0.05],
    }),
    "dead_zone": ("DEAD ZONE", "SMALL", "LARGE", {"dead": [0.03, 0.06, 0.10, 0.15, 0.20]}),
}


def test_controls_the_shipped_items_are_the_table_of_the_design_in_its_order():
    items = entry()["items"]
    assert tuple(items) == ITEMS == tuple(DESIGN_ITEMS) and len(ITEMS) == LEVEL_COUNT == 8
    for name, (label, low, high, values) in DESIGN_ITEMS.items():
        assert items[name] == {"label": label, "low": low, "high": high, **values}, name
        assert all(word == word.upper() and word.isascii() for word in (label, low, high))  # 画面に出すのは、英大文字


def test_controls_preset_levels_are_the_defaults_of_the_design_for_each_handling():
    # 並びは ITEMS。その扱いで意味の無い項目（アナログ操作の PEDAL SPEED、デジタル操作の THROTTLE CURVE、BRAKE CURVE、DEAD ZONE）は3。
    assert controls.preset_levels(entry()) == ((3, 3, 3, 3, 2, 2, 3, 3), (4, 3, 4, 3, 3, 3, 3, 3))
    # 名で引く（ファイルの中の並びに、頼らない）。
    shuffled = entry()
    shuffled["presets"]["analog"] = dict(reversed(shuffled["presets"]["analog"].items()))
    assert controls.preset_levels(shuffled) == controls.preset_levels(entry())


# 段階から引く値。{ControlParams の項目: (どちらの組か, 調整項目, 鍵)}。
LEVEL_FIELDS = {
    "analog_curve_k": ("analog", "steer_curve", "analog_k"), "analog_full_time": ("analog", "steer_speed", "analog_full_s"),
    "analog_ka": ("analog", "speed_lock", "ka"), "analog_km": ("analog", "speed_lock", "km"),
    "analog_counter_gain": ("analog", "counter", "gain"), "analog_counter_margin": ("analog", "counter", "margin"), "analog_counter_rate": ("analog", "counter", "rate"),
    "digital_start": ("digital", "steer_curve", "digital_start"),
    "digital_full_time": ("digital", "steer_speed", "digital_full_s"), "digital_return_time": ("digital", "steer_speed", "digital_return_s"),
    "digital_ka": ("digital", "speed_lock", "ka"), "digital_km": ("digital", "speed_lock", "km"),
    "digital_counter_gain": ("digital", "counter", "gain"), "digital_counter_margin": ("digital", "counter", "margin"), "digital_counter_rate": ("digital", "counter", "rate"),
    "stick_dead": ("analog", "dead_zone", "dead"),
    "throttle_curve_k": ("analog", "throttle_curve", "k"), "brake_curve_k": ("analog", "brake_curve", "k"),
    "throttle_press_time": ("digital", "pedal_speed", "throttle_press_s"), "throttle_release_time": ("digital", "pedal_speed", "throttle_release_s"),
    "brake_press_time": ("digital", "pedal_speed", "brake_press_s"), "brake_release_time": ("digital", "pedal_speed", "brake_release_s"),
}


def test_controls_the_items_of_each_handling_are_the_ones_whose_level_changes_a_value():
    # 操作設定の画面が、扱いごとに出す項目。段階を替えると、値が変わる項目の全部で、ほかは無い（出して、替えても、何も変わらない行を作らない。
    # 逆に、効くのに、替えられない項目も作らない）。ペダルの割り当てを r_stick にしても、同じ（遊びは、アナログの組の DEAD ZONE）。
    for group, shown in (("analog_levels", controls.ANALOG_ITEMS), ("digital_levels", controls.DIGITAL_ITEMS)):
        for pedals in PEDALS:
            base = dataclasses.replace(OPTIONS, pedals=pedals)
            levels = getattr(base, group)
            moved = {
                name: dataclasses.replace(base, **{group: (*levels[:at], 1 if levels[at] == 5 else 5, *levels[at + 1:])}) for at, name in enumerate(ITEMS)
            }
            assert tuple(name for name, options in moved.items() if controls.resolve(entry(), options) != controls.resolve(entry(), base)) == shown, (group, pedals)
    assert (len(controls.ANALOG_ITEMS), len(controls.DIGITAL_ITEMS)) == (7, 5)


@pytest.mark.parametrize("analog, digital", [
    ((1, 2, 3, 4, 5, 1, 2, 3), (5, 4, 3, 2, 1, 5, 4, 3)),  # 項目ごと、組ごとに、違う段階（項目と組の取り違えが、値に出る）
    ((5, 5, 5, 5, 5, 5, 5, 5), (1, 1, 1, 1, 1, 1, 1, 1)),
    ((1, 1, 1, 1, 1, 1, 1, 1), (5, 5, 5, 5, 5, 5, 5, 5)),
    ((3, 1, 5, 2, 4, 3, 5, 1), (2, 3, 1, 5, 3, 2, 1, 4)),
])
def test_controls_resolve_picks_the_value_of_the_level_of_each_item_from_the_right_set(analog, digital):
    values = controls.resolve(entry(), dataclasses.replace(OPTIONS, analog_levels=analog, digital_levels=digital))
    levels = {"analog": dict(zip(ITEMS, analog)), "digital": dict(zip(ITEMS, digital))}
    for field, (kind, item, key) in LEVEL_FIELDS.items():
        assert getattr(values, field) == DESIGN_ITEMS[item][3][key][levels[kind][item] - 1], field
    # 固定の値と、後退の条件は、段階で変わらない。ペダルの遊びのほかは、鍵の名のまま。
    fixed = entry()["fixed"]
    assert {key: getattr(values, key) for key in fixed} == fixed
    # 項目は、これで全部（足した項目を、ここで見ずに通さない）。
    named = {*LEVEL_FIELDS, *fixed, "assist", "stop_speed", "brake_hold_ticks", "pedal_press_min"}
    assert {field.name for field in dataclasses.fields(ControlParams)} == named


def test_controls_resolve_carries_the_assist_switch_and_the_pedal_dead_zone_of_the_assignment():
    for assist in (True, False):
        assert controls.resolve(entry(), dataclasses.replace(OPTIONS, assist=assist)).assist is assist
    # ペダルの遊び：右スティックで踏むときだけ、スティックの遊び（アナログの組の DEAD ZONE の値）。デジタルの組の段階は、使わない。
    levels = {"analog_levels": (3, 3, 3, 3, 2, 2, 3, 5), "digital_levels": (4, 3, 4, 3, 3, 3, 3, 1)}
    dead = {pedals: controls.resolve(entry(), dataclasses.replace(OPTIONS, pedals=pedals, **levels)) for pedals in PEDALS}
    assert {pedals: values.pedal_dead for pedals, values in dead.items()} == {"trigger": 0.04, "button": 0.04, "r_stick": 0.20}
    assert all(values.stick_dead == 0.20 for values in dead.values())


@pytest.mark.parametrize("options", [None, {}, ((3,) * 8, (3,) * 8), "trigger"])
def test_controls_resolve_takes_run_options_only(options):
    with pytest.raises(TypeError):
        controls.resolve(entry(), options)


# --- 項目をまたぐ検査 ---
def broken(*path, value) -> dict:
    """実物の項目の、鍵の道 path の所の値を、書き換えたもの。"""
    made = entry()
    holder = made
    for key in path[:-1]:
        holder = holder[key]
    holder[path[-1]] = value
    return made


def test_controls_assist_problems_finds_nothing_in_the_shipped_entry():
    assert controls.assist_problems(entry()) == []


@pytest.mark.parametrize("values, index", [
    ([0.0, 0.2, 0.1, 0.6, 0.8], 2),  # 上がる途中で、1つ下がる
    ([0.0, 0.2, 0.4, 0.6, 0.5], 4),
    ([0.8, 0.6, 0.7, 0.2, 0.0], 2),  # 下がる途中で、1つ上がる
    ([0.4, 0.6, 0.6, 0.6, 0.4], 1),  # 両端が同じ（上がって、下がる）
    ([0.0, 1.0, 0.0, 1.0, 0.2], 2),
])
def test_controls_assist_problems_names_the_level_that_breaks_the_order(values, index):
    problems = controls.assist_problems(broken("items", "brake_curve", "k", value=values))
    assert [path for path, _ in problems] == [("items", "brake_curve", "k", index)]
    assert str(values[index]) in problems[0][1] and "keep rising or keep falling" in problems[0][1]


@pytest.mark.parametrize("values", [[0.0, 0.0, 0.0, 0.0, 0.2], [0.0, 0.4, 0.4, 0.4, 0.4], [0.8, 0.8, 0.5, 0.5, 0.1], [0.0, 0.2, 0.4, 0.6, 0.8]])
def test_controls_assist_problems_lets_neighbours_be_equal(values):
    assert controls.assist_problems(broken("items", "brake_curve", "k", value=values)) == []


def test_controls_assist_problems_rejects_levels_that_are_all_the_same_and_a_counter_that_is_never_off():
    problems = controls.assist_problems(broken("items", "steer_speed", "digital_full_s", value=[0.3] * 5))
    assert problems == [(("items", "steer_speed", "digital_full_s"), "every level has the same value (0.3)")]
    # COUNTER の段階1（OFF）の、緩和の強さが0でない。
    problems = controls.assist_problems(broken("items", "counter", "gain", value=[0.1, 1.0, 1.0, 1.0, 1.0]))
    assert problems == [(("items", "counter", "gain", 0), "level 1 is OFF: the gain must be 0, got 0.1")]


@pytest.mark.parametrize("low, high", [
    ("counter_slide_from", "counter_slide_to"), ("slip_from", "slip_to"), ("coast_from", "coast_to"), ("drive_side_from_m_s", "drive_side_to_m_s"),
    ("brake_hold_from", "brake_hold_to"), ("slide_from_rad", "slide_to_rad"), ("coast_extra_from", "coast_extra_to"),
])
def test_controls_assist_problems_wants_the_start_of_a_range_below_its_end(low, high):
    for value in (entry()["fixed"][high], entry()["fixed"][high] + 0.5):  # 同じ値も、受けない（0で割る）
        problems = controls.assist_problems(broken("fixed", low, value=value))
        assert [path for path, _ in problems] == [("fixed", high)] and low in problems[0][1]


@pytest.mark.parametrize("low, high", [
    ("brake_target_turning", "brake_target"), ("rear_brake_target_low", "brake_target"), ("drive_target_low_rear", "drive_target"), ("drive_target_low_front", "drive_target"),
])
def test_controls_assist_problems_wants_a_lowered_target_not_above_the_full_one(low, high):
    assert controls.assist_problems(broken("fixed", low, value=entry()["fixed"][high])) == []  # 同じ値（下げない）は、よい
    problems = controls.assist_problems(broken("fixed", low, value=entry()["fixed"][high] + 0.01))
    assert [path for path, _ in problems] == [("fixed", low)] and high in problems[0][1]


def test_controls_assist_problems_lists_every_problem_in_a_fixed_order():
    made = broken("items", "speed_lock", "ka", value=[1.0, 1.1, 0.9, 0.8, 0.7])
    made["items"]["counter"]["rate"] = [2.0] * 5
    made["fixed"]["slip_to"] = 0.1
    made["fixed"]["drive_target_low_rear"] = 1.5
    assert [path for path, _ in controls.assist_problems(made)] == [
        ("items", "speed_lock", "ka", 1), ("items", "counter", "rate"), ("fixed", "slip_to"), ("fixed", "drive_target_low_rear"),
    ]


def test_controls_result_is_a_command_of_nine_and_the_state_starts_empty():
    state = ControlState()
    assert {name: getattr(state, name) for name in ControlState.__slots__} == {
        "steer": 0.0, "limit": 0.0, "steer_is_digital": False, "steer_pressed": 0, "steer_held_s": 0.0, "counter_strength": 0.0,
        "throttle": 0.0, "brake": 0.0, "throttle_is_digital": False, "brake_is_digital": False, "brake_hold_ticks": 0,
        "brake_cap": 1.0, "rear_brake_cap": 1.0, "throttle_cap": 1.0, "brake_sent": 0.0, "throttle_sent": 0.0,
    }
    command = run(state, NEUTRAL)
    assert type(command) is Command and command == IDLE == (0.0, 0.0, 0.0, 1.0, 1.0, SHIFT_NONE, False, False, False)
    assert Command._fields == ("steer", "throttle", "brake", "rear_brake", "coast", "shift", "abs_active", "tcs_active", "counter")
    assert len({SHIFT_NONE, SHIFT_TO_REVERSE, SHIFT_TO_FORWARD, SHIFT_UP, SHIFT_DOWN}) == 5 and {controls.BUTTON_UP, controls.BUTTON_DOWN} < set(BUTTONS)
    with pytest.raises(AttributeError):
        state.reversing = True  # 後退中かは、持たない（車のギアから引く）


# --- 遊びの除去と、応答カーブ ---
def test_controls_dead_zone_is_removed_and_the_rest_is_stretched_to_the_full_range():
    cut = controls.without_dead_zone
    assert [cut(value, 0.1, 0.9) for value in (0.0, 0.05, 0.1, -0.1)] == [0.0] * 4  # 遊びの中と、ちょうど
    assert cut(0.5, 0.1, 0.9) == pytest.approx(0.5) and cut(-0.3, 0.1, 0.9) == pytest.approx(-0.25)
    assert [cut(value, 0.1, 0.9) for value in (0.9, 1.0, -0.95)] == [1.0, 1.0, -1.0]  # 全倒しの線から上は、いっぱい
    assert 0.0 < cut(0.1001, 0.1, 0.9) < 0.001  # 遊びのすぐ外で、飛ばない


def test_controls_curve_is_gentle_in_the_middle_and_keeps_both_ends():
    # y = x + k (x^3 − x)。設計の「応答カーブ」。
    assert [controls.curve(value, 0.0) for value in (-1.0, -0.3, 0.0, 0.7, 1.0)] == [-1.0, -0.3, 0.0, 0.7, 1.0]
    for k in (0.4, 0.8):
        assert [controls.curve(value, k) for value in (-1.0, 0.0, 1.0)] == [-1.0, 0.0, 1.0]
        assert controls.curve(0.5, k) == pytest.approx(0.5 - 0.375 * k) == pytest.approx(-controls.curve(-0.5, k))
        line = [controls.curve(step / 50.0, k) for step in range(51)]
        assert line == sorted(line)  # 倒すほど、大きい


def test_controls_small_stick_values_inside_the_dead_zone_do_not_steer():
    speed = 100.0 / KMH
    for dead in (0.03, 0.20):
        values = dataclasses.replace(params(), stick_dead=dead)
        state = ControlState()
        for _ in range(30):
            run(state, InputFrame(steer_analog=dead - 0.001), speed, values=values)
        assert state.steer == 0.0
        for _ in range(30):
            run(state, InputFrame(steer_analog=dead + 0.1), speed, values=values)
        assert state.steer == pytest.approx(0.1 / (0.97 - dead) * limit_of("analog", speed))


def test_controls_the_stick_goes_through_the_curve_of_the_steer_and_a_key_does_not():
    # アプリの既定（STEER CURVE の段階3）の k。道具の走らせ方は、カーブが直線なので、ここでしか見えない。ペダルのカーブの値とは、違う値にする。
    speed = 100.0 / KMH
    curved = dataclasses.replace(params(), analog_curve_k=0.4, throttle_curve_k=0.8, brake_curve_k=0.2)
    for stick, share in ((0.5, 0.5 - 0.375 * 0.4), (-0.5, -(0.5 - 0.375 * 0.4)), (1.0, 1.0)):
        state = ControlState()
        for _ in range(30):
            run(state, InputFrame(steer_analog=stick), speed, values=curved)
        assert state.steer == pytest.approx(share * limit_of("analog", speed)), stick
    state = ControlState()
    for _ in range(40):
        run(state, LEFT_KEY, speed, values=curved)
    assert state.steer == pytest.approx(limit_of("digital", speed))


# --- 扱い（アナログか、デジタルか） ---
def test_controls_digital_value_wins_whenever_it_is_not_zero():
    # アナログ1.0とデジタルの逆向きが同時なら、デジタル。舵、アクセル、ブレーキのそれぞれで決める。
    state = ControlState()
    run(state, InputFrame(steer_analog=1.0, steer_digital=-1, throttle_analog=0.5, throttle_digital=1, brake_analog=0.5, brake_digital=1), 20.0)
    assert (state.steer_is_digital, state.throttle_is_digital, state.brake_is_digital) == (True, True, True) and state.steer < 0.0
    run(state, InputFrame(steer_analog=-0.4, throttle_analog=0.3, brake_analog=0.7), 20.0)
    assert (state.steer_is_digital, state.throttle_is_digital, state.brake_is_digital) == (False, False, False)
    # 混ぜてもよい。舵はアナログ、アクセルはデジタル、ブレーキはアナログ。
    run(state, InputFrame(steer_analog=0.25, throttle_analog=0.9, throttle_digital=1, brake_analog=0.5), 20.0)
    assert (state.steer_is_digital, state.throttle_is_digital, state.brake_is_digital) == (False, True, False)


def test_controls_with_no_input_the_last_handling_is_kept():
    # どちらでもなければ、直前の扱い。遊びの中のアナログ値（スティックの戻りのずれ）では、アナログへ替わらない。
    rest = InputFrame(steer_analog=0.02, throttle_analog=0.03, brake_analog=0.03)
    for first, digital in ((InputFrame(steer_digital=1, throttle_digital=1, brake_digital=1), True), (InputFrame(steer_analog=1.0, throttle_analog=1.0, brake_analog=1.0), False)):
        state = ControlState()
        for frame in (first, NEUTRAL, rest, NEUTRAL):
            run(state, frame, 20.0)
            assert (state.steer_is_digital, state.throttle_is_digital, state.brake_is_digital) == (digital,) * 3, frame


# --- ペダル ---
def test_controls_analog_pedals_lose_their_dead_zone_follow_the_curve_and_settle_in_a_few_ticks():
    state = ControlState()
    frame = InputFrame(throttle_analog=0.505, brake_analog=0.04)
    rows = [run(state, frame, 20.0)[1:3] for _ in range(4)]
    assert rows[0] == (pytest.approx(DT / 0.06), 0.0)  # 全域を0.06秒で動く。遊び（0.04）ちょうどは、0
    assert rows[3] == (pytest.approx(0.5), 0.0)  # (0.505 − 0.04) ÷ (0.97 − 0.04)
    # 応答カーブは、アクセルとブレーキで、別の値。
    values = dataclasses.replace(params(), throttle_curve_k=0.8, brake_curve_k=0.4)
    state = ControlState()
    for _ in range(6):
        command = run(state, InputFrame(throttle_analog=0.505, brake_analog=0.505), 20.0, values=values)
    assert command[1:3] == (pytest.approx(0.5 - 0.375 * 0.8), pytest.approx(0.5 - 0.375 * 0.4))
    assert run(state, InputFrame(throttle_analog=0.97), 20.0).throttle > 0.4  # 0.97から上は、全踏み


def test_controls_digital_pedals_are_pressed_and_released_at_their_own_speeds():
    # PEDAL SPEED の段階3：アクセルは0.28秒で踏み切り、0.12秒で戻し切る。ブレーキは0.18秒と0.10秒。
    state = ControlState()
    pressed = [run(state, BOTH, 20.0)[1:3] for _ in range(20)]
    assert pressed[0] == (pytest.approx(DT / 0.28), pytest.approx(DT / 0.18))
    assert pressed[9] == (pytest.approx(10 * DT / 0.28), pytest.approx(10 * DT / 0.18)) and pressed[11][1] == 1.0
    assert pressed[15][0] < 1.0 == pressed[17][0]
    released = [run(state, NEUTRAL, 20.0)[1:3] for _ in range(9)]
    assert released[0] == (pytest.approx(1.0 - DT / 0.12), pytest.approx(1.0 - DT / 0.10))
    assert released[5][1] == pytest.approx(0.0, abs=1e-9) and released[6][0] > 0.0 and released[8] == (0.0, 0.0)


# --- 車速に応じた最大舵角 ---
def test_controls_steer_limit_is_the_full_lock_at_low_speed_and_shrinks_with_speed():
    lock = spec().max_steer
    for kind in ("analog", "digital"):
        assert limit_of(kind, 0.0) == limit_of(kind, 0.99) == lock  # 毎秒1 m未満は、車の最大舵角
        assert limit_of(kind, 20.0 / KMH) == lock  # 時速20 km以下は、式の値が、車の最大舵角を超える
        limits = [limit_of(kind, kmh / KMH) for kmh in (40.0, 60.0, 100.0, 140.0, 180.0)]
        assert limits == sorted(limits, reverse=True) and limits[0] < lock and limits[-1] > 0.0  # 速いほど、小さい
    assert limit_of("digital", 100.0 / KMH) < limit_of("analog", 100.0 / KMH)  # デジタル操作のほうが、きつい


def test_controls_steer_limit_follows_the_formula_of_the_design():
    # 上限 = ka × L × a ÷ v² + km × αp。a = 路面の摩擦係数（下限0.5）× タイヤの摩擦係数 × 重力加速度。
    car, values = spec(), params()
    speed = 100.0 / KMH
    want = 1.0 * car.wheelbase * (1.0 * car.tire_mu * GRAVITY) / speed ** 2 + 0.2 * math.radians(7.5)
    assert limit_of("analog", speed) == pytest.approx(want) == pytest.approx(0.0623, abs=1e-4)
    want = 0.92 * car.wheelbase * (1.0 * car.tire_mu * GRAVITY) / speed ** 2 + 0.12 * math.radians(7.5)
    assert limit_of("digital", speed) == pytest.approx(want)
    # 路面の摩擦係数が小さいと、上限も小さい。0.5より下は、0.5として扱う。
    assert limit_of("analog", speed, 0.55) < limit_of("analog", speed, 1.0)
    assert limit_of("analog", speed, 0.1) == limit_of("analog", speed, 0.5) < limit_of("analog", speed, 0.55)
    assert values.limit_mu_min == 0.5


@pytest.mark.parametrize(
    "ka, km, degrees",
    [
        (1.00, 0.20, {20.0: 31.5, 40.0: 14.3, 60.0: 7.2, 100.0: 3.5, 180.0: 2.1}),  # SPEED LOCK の段階3（アナログ操作の既定）
        (0.92, 0.12, {20.0: 31.5, 40.0: 12.6, 60.0: 6.1, 100.0: 2.8, 180.0: 1.5}),  # 段階4（デジタル操作の既定）
    ],
)
def test_controls_steer_limit_reproduces_the_table_of_the_design(ka, km, degrees):
    # 設計の「調整項目」の、シロガネの最大舵角の表（ホイールベース2.67 m、タイヤの摩擦係数1.05、最大グリップの滑り角7.5度）。
    table = SimpleNamespace(max_steer=0.55, wheelbase=2.67, peak_slip=math.radians(7.5), tire_mu=1.05)  # 表を作った時の、シロガネの値
    for kmh, want in degrees.items():
        limit = controls.steer_limit(ka, km, params(), kmh / KMH, table, 1.0)
        assert math.degrees(limit) == pytest.approx(want, abs=0.06), kmh


def test_controls_full_stick_and_a_held_key_end_at_the_limit_not_at_the_full_lock():
    speed = 100.0 / KMH
    for frame, kind in ((LEFT_FULL, "analog"), (LEFT_KEY, "digital")):
        state = ControlState()
        for _ in range(60):
            command = run(state, frame, speed)
        assert command.steer == state.steer == pytest.approx(limit_of(kind, speed)) and command.steer < 0.07
        assert state.limit == limit_of(kind, speed)  # いまの上限は、状態から読める
        # 右は負。大きさは同じ。
        mirrored = ControlState()
        other = InputFrame(steer_analog=-1.0) if kind == "analog" else InputFrame(steer_digital=-1)
        for _ in range(60):
            run(mirrored, other, speed)
        assert mirrored.steer == pytest.approx(-state.steer)
    # 半分倒すと、上限の半分（遊び0.03と、全倒しの線0.97の、ちょうど真ん中）。
    state = ControlState()
    for _ in range(60):
        run(state, InputFrame(steer_analog=0.5), speed)
    assert state.steer == pytest.approx(0.5 * limit_of("analog", speed))
    # 止まっていれば、車の最大舵角まで切れる。それを超える指令は、出ない。
    state = ControlState()
    assert max(run(state, LEFT_FULL, 0.0).steer for _ in range(60)) == pytest.approx(spec().max_steer)


# --- 切る速さ ---
def test_controls_the_stick_moves_the_steer_at_a_share_of_the_limit_per_second():
    speed = 100.0 / KMH
    # アナログ操作は、上限いっぱいを0.09秒（5.4 tick）で動く。
    state, limit = ControlState(), limit_of("analog", speed)
    steps = [run(state, LEFT_FULL, speed).steer for _ in range(8)]
    assert steps[0] == pytest.approx(limit / 0.09 * DT)
    assert steps[4] == pytest.approx(5.0 * limit / 0.09 * DT) and steps[4] < limit
    assert steps[5] == steps[6] == steps[7] == pytest.approx(limit)  # 6 tick目で届き、行き過ぎない
    # 離すと、同じ速さで、0へ戻る。
    back = [run(state, NEUTRAL, speed).steer for _ in range(8)]
    assert back[0] == pytest.approx(limit - limit / 0.09 * DT) and back[7] == 0.0
    # セッティングの倍率は、切る速さに掛かる。
    slow = ControlState()
    controls.step(params(), slow, LEFT_FULL, moving(speed), spec(), 1.0, steer_scale=0.8)
    assert slow.steer == pytest.approx(0.8 * limit / 0.09 * DT)


def test_controls_a_held_key_starts_slowly_speeds_up_and_takes_the_same_time_as_without_the_slow_start():
    # 押し始めは、平均の0.35倍の速さ。0.6×0.32秒をかけて、いちばん速い所まで上がる。上限いっぱいに届く時間は、押し始めの遅さが無い形（0.32秒）と同じ。
    speed, limit = 100.0 / KMH, limit_of("digital", 100.0 / KMH)
    state = ControlState()
    line = [0.0] + [run(state, LEFT_KEY, speed).steer for _ in range(24)]
    steps = [after - before for before, after in zip(line, line[1:])]
    average = limit / 0.32 * DT
    assert steps[0] == pytest.approx(0.35 * average)
    top = (1.0 - 0.35 * 0.3) / (1.0 - 0.3)  # r1 = (1 − r0×ramp÷2) ÷ (1 − ramp÷2)
    assert all(after > before for before, after in zip(steps[:11], steps[1:12])) and steps[12] == steps[13] == pytest.approx(top * average)
    assert line[19] < limit and line[21] == pytest.approx(limit)  # 19.2 tick。tickの刻みの分だけ、遅れる
    # 段階1（押し始めの遅さが無い）は、最初から同じ速さ。
    flat = dataclasses.replace(params(), digital_start=1.0)
    state = ControlState()
    line = [run(state, LEFT_KEY, speed, values=flat).steer for _ in range(24)]
    assert line[0] == pytest.approx(average) and line[18] == pytest.approx(19.0 * average) and line[19] == pytest.approx(limit)


def test_controls_a_released_key_returns_the_steer_at_its_own_speed_and_the_other_key_starts_over():
    speed, limit = 100.0 / KMH, limit_of("digital", 100.0 / KMH)
    state = ControlState()
    for _ in range(40):
        run(state, LEFT_KEY, speed)
    held = state.steer
    # 離す：上限いっぱいを0.21秒（12.6 tick）で戻る、同じ速さ。アナログ操作の速さ（0.09秒）では、戻らない（直前の扱いを保つ）。
    line = [held] + [run(state, NEUTRAL, speed).steer for _ in range(14)]
    assert [before - after for before, after in zip(line[:12], line[1:13])] == [pytest.approx(limit / 0.21 * DT)] * 12 and line[14] == 0.0
    # 逆のキーへ持ち替える：中央を越えるまでは、戻りの速さで、押している長さは数えない。越えた所から、押し始めの遅さで切る。
    state = ControlState()
    for _ in range(40):
        run(state, LEFT_KEY, speed)
    line = [state.steer]
    while line[-1] > 0.0:
        assert len(line) < 20
        line.append(run(state, InputFrame(steer_digital=-1), speed).steer)
        assert state.steer_held_s == 0.0 or line[-1] <= 0.0
    assert line[0] - line[1] == pytest.approx(limit / 0.21 * DT)
    first = line[-1] - run(state, InputFrame(steer_digital=-1), speed).steer
    assert 0.35 * limit / 0.32 * DT <= first < 0.6 * limit / 0.32 * DT


def test_controls_the_steer_never_moves_faster_than_the_limit_of_the_wheel_itself():
    # 舵そのものの速さは、毎秒1 radまで。低速では、上限（31.5度）が大きいので、「全域を0.09秒」の速さが、これを超える。
    state = ControlState()
    line = [0.0] + [run(state, LEFT_FULL, 5.0).steer for _ in range(20)]
    assert line[1:4] == [pytest.approx(count * DT) for count in (1, 2, 3)] and limit_of("analog", 5.0) / 0.09 > 5.0
    assert all(abs(after - before) <= DT * (1.0 + 1e-9) for before, after in zip(line, line[1:]))
    # セッティングの倍率は、ここにも掛かる。
    slow = ControlState()
    controls.step(params(), slow, LEFT_FULL, moving(5.0), spec(), 1.0, steer_scale=0.8)
    assert slow.steer == pytest.approx(0.8 * DT)


def test_controls_limit_steer_rate_moves_towards_the_target_and_never_past_it():
    assert controls.limit_steer_rate(0.0, 0.5, 1.2) == pytest.approx(1.2 * DT)
    assert controls.limit_steer_rate(0.1, -0.5, 1.2) == pytest.approx(0.1 - 1.2 * DT)
    assert controls.limit_steer_rate(0.1, 0.101, 1.2) == 0.101 and controls.limit_steer_rate(0.1, 0.1, 1.2) == 0.1


def test_controls_steer_comes_back_when_the_limit_shrinks_under_the_current_angle():
    # 低速で大きく切ったまま、速くなる。上限が、いまの舵角より小さくなると、舵角の指令は、上限へ向かって戻る。
    state = ControlState()
    for _ in range(40):
        run(state, LEFT_FULL, 5.0)
    wide = state.steer
    assert wide == pytest.approx(limit_of("analog", 5.0)) and wide > 0.4
    fast, limit = 100.0 / KMH, limit_of("analog", 100.0 / KMH)
    # 戻る速さは、いまの舵角（上限より大きい）に対する割合。ここでは、舵そのものの速さの上限（毎秒1 rad）が効く。
    unlimited = dataclasses.replace(params(), steer_rate_max_rad_s=20.0)
    copy = ControlState()
    copy.steer = wide
    assert run(copy, LEFT_FULL, fast, values=unlimited).steer == pytest.approx(wide - wide / 0.09 * DT)
    assert run(state, LEFT_FULL, fast).steer == pytest.approx(wide - DT)
    for _ in range(40):
        run(state, LEFT_FULL, fast)
    assert state.steer == pytest.approx(limit)


# --- カウンターの緩和 ---
def sliding(rear_slip: float, front_deg: float = 0.0, speed: float = 25.0, way: int = 1) -> dict:
    """車体が左を向いて、後軸が右へ流れている車（左コーナーで、後ろが出た）の、出す量。way が −1 なら、左右の鏡写し（右コーナー）。

    rear_slip は、後軸の滑り（最大グリップの滑りに対する倍）。front_deg は、前軸の流れの角（度。後軸と同じ向きが正）。
    """
    made = spec()
    rear, front = -way * rear_slip / made.tan_peak_inv * speed, -way * math.tan(math.radians(front_deg)) * speed
    yaw_rate = (front - rear) / made.wheelbase
    vy = rear + made.cg_to_rear * yaw_rate
    return {"vx": speed, "vy": vy, "yaw_rate": yaw_rate, "body_slip": math.atan2(vy, speed), "speed": math.hypot(speed, vy)}


INTO_THE_SLIDE, AGAINST_THE_SLIDE = InputFrame(steer_analog=-1.0), InputFrame(steer_analog=1.0)  # 流れる向き（右）へ切る（逆へ切る操作）、切り足す
BOTH_CORNERS = pytest.mark.parametrize("way", [1, -1], ids=["left_corner", "right_corner"])  # 左コーナーと、その鏡写し


def into(way: int) -> InputFrame:
    """流れる向きへ、いっぱいに切る（way は、sliding() と同じ）。"""
    return INTO_THE_SLIDE if way > 0 else AGAINST_THE_SLIDE


@BOTH_CORNERS
def test_controls_counter_widens_the_limit_to_the_flow_of_the_front_wheels_only_when_steering_into_the_slide(way):
    car, normal = sliding(3.5, front_deg=10.0, way=way), limit_of("analog", math.hypot(25.0, sliding(3.5, front_deg=10.0)["vy"]))
    state = ControlState()
    command = run(state, into(way), **car)
    # 前輪を、前軸の進む向きへ向ける舵角 ＋ 余裕（最大グリップの滑り角の0.05倍）まで。
    assert command.counter and state.counter_strength == 1.0
    assert state.limit == pytest.approx(math.radians(10.0) + 0.05 * spec().peak_slip) and state.limit > 2.0 * normal
    # 切り足す向きと、何もしないときは、上限は、元のまま。
    for frame in (into(-way), NEUTRAL):
        state = ControlState()
        assert not run(state, frame, **car).counter and state.limit == pytest.approx(normal) and state.counter_strength == 1.0
    # 前軸の流れが、後軸と逆の向きなら、流れの角は使わない（余裕だけ。元の上限のほうが大きいので、広げない）。
    state = ControlState()
    assert not run(state, into(way), **sliding(3.5, front_deg=-3.0, way=way)).counter
    # 車の最大舵角は、超えない。
    state = ControlState()
    run(state, into(way), **sliding(12.0, front_deg=60.0, way=way))
    assert state.limit == spec().max_steer


@BOTH_CORNERS
def test_controls_counter_grows_with_the_slide_of_the_rear_and_is_off_without_one(way):
    strengths = []
    for rear_slip in (0.5, 0.94, 1.5, 2.0, 2.9, 3.1, 6.0):
        state = ControlState()
        run(state, into(way), **sliding(rear_slip, front_deg=8.0, way=way))
        strengths.append(state.counter_strength)
    assert strengths[:2] == [0.0, 0.0] and strengths[2] == pytest.approx((1.5 - 0.95) / (3.0 - 0.95)) and strengths[5:] == [1.0, 1.0]
    assert strengths == sorted(strengths)
    # 車体の滑り角が小さい（3度以下）、遅い（前後の速度が毎秒5 m以下）、後ろへ進んでいる、COUNTER が OFF：どれも、効かない。
    slide = sliding(3.5, front_deg=10.0, way=way)
    off = dataclasses.replace(params(), analog_counter_gain=0.0)
    for change, values in (({"body_slip": math.radians(-2.9 * way)}, None), ({"vx": 4.9}, None), ({"vx": -25.0}, None), ({}, off)):
        state = ControlState()
        assert not run(state, into(way), values=values, **{**slide, **change}).counter and state.counter_strength == 0.0, change


@BOTH_CORNERS
def test_controls_counter_speeds_up_the_steer_in_both_directions(way):
    # 切る速さと、舵そのものの速さの上限の、両方に、倍率（段階3で3.0）が掛かる。中央へ戻すときも（戻しが遅いと、逆側へ振り返す）。
    car = sliding(3.5, front_deg=10.0, way=way)
    state = ControlState()
    assert (math.radians(10.0) + 0.05 * spec().peak_slip) / 0.09 > 1.0 and 0.15 / 0.09 > 1.0  # どちらも、効くのは、舵そのものの速さの上限
    assert run(state, into(way), **car).steer == pytest.approx(-way * 3.0 * DT)
    state.steer = -way * 0.15
    assert run(state, NEUTRAL, **car).steer == pytest.approx(-way * (0.15 - 3.0 * DT))
    # 舵そのものの速さの上限を外すと、「上限に対する割合」の速さにも、同じ倍率が掛かっている。
    unlimited = dataclasses.replace(params(), steer_rate_max_rad_s=20.0)
    state = ControlState()
    state.steer = -way * 0.15
    assert run(state, NEUTRAL, values=unlimited, **car).steer == pytest.approx(-way * (0.15 - 3.0 * 0.15 / 0.09 * DT))


def test_controls_counter_takes_its_level_from_the_set_of_the_handling_in_use():
    # 段階は、アナログの組とデジタルの組で、別に選べる。2つの組の値を違えて、キーとスティックが、それぞれの組の値を使うことを見る。
    car, key = sliding(3.5, front_deg=10.0), InputFrame(steer_digital=-1)
    apart = dataclasses.replace(params(), digital_counter_margin=0.30, digital_counter_rate=1.5)
    by_stick, by_key = ControlState(), ControlState()
    run(by_stick, INTO_THE_SLIDE, values=apart, **car)
    run(by_key, key, values=apart, **car)
    assert by_stick.limit == pytest.approx(math.radians(10.0) + 0.05 * spec().peak_slip)
    assert by_key.limit == pytest.approx(math.radians(10.0) + 0.30 * spec().peak_slip)
    assert by_stick.steer == pytest.approx(-3.0 * DT)  # 舵そのものの速さの上限（毎秒1 rad）× 倍率
    assert by_key.steer == pytest.approx(-1.5 * 0.35 * by_key.limit / 0.32 * DT)  # キーの押し始めの速さ × 倍率
    # 片方だけ OFF（段階1）。
    for kind, frame, other in (("analog", INTO_THE_SLIDE, key), ("digital", key, INTO_THE_SLIDE)):
        off = dataclasses.replace(params(), **{f"{kind}_counter_gain": 0.0, f"{kind}_counter_rate": 1.0})
        state = ControlState()
        assert not run(state, frame, values=off, **car).counter and state.counter_strength == 0.0, kind
        assert run(ControlState(), other, values=off, **car).counter, kind


def test_controls_counter_mark_stays_off_right_after_changing_to_a_handling_whose_level_is_off():
    # キー（段階3）で逆へ切って、滑りの強さが上がった直後に、スティック（段階1＝OFF）へ持ち替える。強さは、時定数で残っているが、
    # 上限は広がらないので、広げた印（CNTR）も点けない。
    off = dataclasses.replace(params(), analog_counter_gain=0.0, analog_counter_rate=1.0)
    car, state = sliding(3.5, front_deg=10.0), ControlState()
    assert run(state, InputFrame(steer_digital=-1), values=off, **car).counter
    command = run(state, INTO_THE_SLIDE, values=off, **car)
    assert state.counter_strength > 0.9 and not command.counter
    assert state.limit == pytest.approx(limit_of("analog", car["speed"]))


def test_controls_counter_fades_over_the_hold_time_and_then_switches_off():
    state = ControlState()
    run(state, INTO_THE_SLIDE, **sliding(3.5, front_deg=10.0))
    fading = [state.counter_strength]
    while state.counter_strength > 0.0:
        run(state, NEUTRAL, 25.0)
        fading.append(state.counter_strength)
        assert len(fading) < 120
    assert fading[1] == pytest.approx(1.0 - DT / 0.3) and fading[18] == pytest.approx(math.exp(-1.0), abs=0.02)  # 時定数0.3秒
    assert min(value for value in fading if value > 0.0) >= 0.02  # 0.02未満になったら、0（いつまでも、消え残らない）


# --- アシスト（式だけ。走りの良し悪しは、場面のテスト） ---
ASSIST_OFF = dataclasses.replace(OPTIONS, assist=False)
FULL_BRAKE, FULL_GAS = InputFrame(brake_analog=1.0), InputFrame(throttle_analog=1.0)


def settled(**sent) -> ControlState:
    """ペダルを踏み切っていて、前のtickにも、同じ量を出した状態。"""
    state = ControlState()
    state.throttle = state.throttle_sent = sent.get("throttle", 0.0)
    state.brake = state.brake_sent = sent.get("brake", 0.0)
    return state


def test_controls_assist_cuts_the_brake_by_how_far_the_front_wheels_are_over_their_share():
    # まっすぐ：前輪の制動の使用率が、許容1.05を超えて、1.25 → ペダルの上限は、前に出した量 × 1.05 ÷ 1.25。
    state = settled(brake=1.0)
    command = run(state, FULL_BRAKE, 20.0, wheel_util=[-1.25, -1.0, -0.5, -0.5])
    assert command.brake == pytest.approx(0.84) and command.rear_brake == 1.0 and command.abs_active
    # 前輪が、横にも使われていると、許容は、0.9まで下がる。
    state = settled(brake=1.0)
    assert run(state, FULL_BRAKE, 20.0, wheel_util=[-1.25, -1.0, -0.5, -0.5], wheel_sy=[1.0, 0.8, 0.0, 0.0]).brake == pytest.approx(0.9 / 1.25)
    # 超えていなければ、毎秒4.0で、1へ戻す。踏んでいる量が、上限より小さければ、絞らない。
    state = settled(brake=0.5)
    state.brake_cap = 0.5
    command = run(state, FULL_BRAKE, 20.0, wheel_util=[-0.6, -0.6, -0.3, -0.3])
    assert state.brake_cap == pytest.approx(0.5 + 4.0 * DT) and command.brake == pytest.approx(state.brake_cap)
    # 下限は0.05。
    assert run(settled(brake=0.1), FULL_BRAKE, 20.0, wheel_util=[-9.0, -9.0, 0.0, 0.0]).brake == pytest.approx(0.05)


def test_controls_assist_takes_the_brake_off_the_rear_wheels_only_when_the_rear_is_sliding_sideways():
    # 後ろが横に使われているほど、後輪の制動の許容は下がる（下端は0.15）。ペダルではなく、後輪の倍率だけを絞る（前輪の制動は、抜けない）。
    used = [-0.5, -0.5, -0.6, -0.4]
    straight = run(settled(brake=1.0), FULL_BRAKE, 20.0, wheel_util=used)
    assert (straight.brake, straight.rear_brake, straight.abs_active) == (1.0, 1.0, False)
    slid = run(settled(brake=1.0), FULL_BRAKE, 20.0, wheel_util=used, wheel_sy=[0.0, 0.0, 1.05, 0.2])
    assert slid.brake == 1.0 and slid.rear_brake == pytest.approx(0.15 / 0.6) and slid.abs_active
    half = run(settled(brake=1.0), FULL_BRAKE, 20.0, wheel_util=[-0.5, -0.5, -0.8, -0.4], wheel_sy=[0.0, 0.0, 0.2, -0.8])
    assert half.rear_brake == pytest.approx((1.05 - 0.9 * 0.5) / 0.8)
    # 倍率も、前に出した倍率から割り戻す。ブレーキを離すと、戻す側。
    state = settled(brake=1.0)
    state.rear_brake_cap = 0.5
    assert run(state, FULL_BRAKE, 20.0, wheel_util=used, wheel_sy=[0.0, 0.0, 1.05, 0.0]).rear_brake == pytest.approx(0.5 * 0.15 / 0.6)
    state = settled()
    state.rear_brake_cap = 0.5
    released = run(state, NEUTRAL, 20.0, wheel_util=used, wheel_sy=[0.0, 0.0, 1.05, 0.0])
    assert released.rear_brake == pytest.approx(0.5 + 4.0 * DT) and not released.abs_active  # 踏んでいない間は、倍率が戻る途中でも、印を点けない


def test_controls_assist_cuts_the_throttle_by_the_driven_wheels_and_more_when_they_slide_sideways():
    # カザネは後輪駆動。後ろ2輪の、駆動の使用率の大きいほうを、許容（直進1.0、下端0.30）と比べる。
    assert spec().front_drive == 0.0
    straight = run(settled(throttle=1.0), FULL_GAS, 20.0, wheel_util=[0.0, 0.0, 2.0, 0.3])
    assert straight.throttle == pytest.approx(0.5) and straight.tcs_active
    slid = run(settled(throttle=1.0), FULL_GAS, 20.0, wheel_util=[0.0, 0.0, 0.6, 0.3], wheel_sy=[0.0, 0.0, 1.05, 1.05])
    assert slid.throttle == pytest.approx(0.30 / 0.6)
    # 駆動しない輪の使用率は、見ない。使用率が許容の内なら、絞らない。
    command = run(settled(throttle=1.0), FULL_GAS, 20.0, wheel_util=[5.0, 5.0, 0.6, 0.3])
    assert command.throttle == 1.0 and not command.tcs_active
    # 戻しは、毎秒3.0。変速中は、駆動が0で、使用率も0なので、戻す側。
    state = settled(throttle=0.4)
    state.throttle, state.throttle_cap = 1.0, 0.4
    assert run(state, FULL_GAS, 20.0).throttle == pytest.approx(0.4 + 3.0 * DT)


@pytest.mark.parametrize("car_id, used, want", [
    # ツバメ（前輪駆動）：前の2輪だけを、前軸の下端（0.55）と比べる。駆動しない後輪は、見ない。
    ("tsubame", (0.6, 0.3, 9.0, 9.0), 0.55 / 0.6),
    # アラシ（4WD）：前だけ超えた、後ろだけ超えた（後軸の下端は0.30）、両方超えた（超えた割合の大きいほう）、どちらも超えていない。
    ("arashi", (0.6, 0.3, 0.1, 0.1), 0.55 / 0.6),
    ("arashi", (0.1, 0.1, 0.3, 0.6), 0.30 / 0.6),
    ("arashi", (1.1, 0.3, 0.45, 0.1), 0.55 / 1.1),
    ("arashi", (0.5, 0.5, 0.25, 0.25), 1.0),
])
def test_controls_assist_cuts_the_throttle_by_the_front_axle_too_on_the_cars_that_drive_it(car_id, used, want):
    assert (spec("tsubame").front_drive, 0.0 < spec("arashi").front_drive < 1.0) == (1.0, True)
    side = [1.05, 0.2, 0.2, 1.05]  # どちらの軸も、横に使い切っている
    command = run(settled(throttle=1.0), FULL_GAS, 20.0, car_id=car_id, wheel_util=list(used), wheel_sy=side)
    assert command.throttle == pytest.approx(want) and command.tcs_active is (want < 1.0)
    # 後退：駆動の使用率は負。後退のギアで、後ろへ進んでいれば、同じ量。
    state = settled(throttle=1.0)
    state.brake = 1.0  # 後退の駆動は、ブレーキのペダル
    back = run(state, FULL_BRAKE, 20.0, REVERSE, car_id=car_id, vx=-20.0, wheel_util=[-value for value in used], wheel_sy=side)
    assert back.throttle == pytest.approx(want) and back.tcs_active is (want < 1.0)
    # まっすぐなら、どちらの軸の許容も1.0。
    straight = run(settled(throttle=1.0), FULL_GAS, 20.0, car_id=car_id, wheel_util=[2.0, 0.5, 0.5, 0.5])
    assert straight.throttle == pytest.approx(0.5)


def test_controls_assist_does_not_lower_the_drive_share_near_a_stop_or_while_moving_against_the_gear():
    # 止まりかけで、横の使用率が高くても、許容は直進の1.0のまま（下げると、走り出せない）。毎秒1〜4 mの間で、下げ始める。
    side = [0.0, 0.0, 1.05, 1.05]
    for forward, want in ((0.0, 1.0), (0.9, 1.0), (2.5, 1.0 - 0.70 * 0.5), (4.0, 0.30), (-6.0, 1.0)):  # 最後は、前進のギアのまま、後ろへ滑っている
        command = run(settled(throttle=1.0), FULL_GAS, abs(forward), vx=forward, wheel_util=[0.0, 0.0, 2.0, 2.0], wheel_sy=side)
        assert command.throttle == pytest.approx(want / 2.0), forward
    # 後退のギアなら、後ろへ進む速さで見る。
    for forward, want in ((-0.9, 1.0), (-4.0, 0.30), (3.0, 1.0)):
        state = settled(throttle=1.0)
        state.brake = 1.0  # 後退の駆動は、ブレーキのペダル
        command = run(state, FULL_BRAKE, abs(forward), REVERSE, vx=forward, wheel_util=[0.0, 0.0, -2.0, -2.0], wheel_sy=side)
        assert command.throttle == pytest.approx(want / 2.0), forward


@pytest.mark.parametrize("car_id, used, side", [
    ("kazane", (0.0, 0.0, 2.0, 2.0), (0.0, 0.0, 1.05, 1.05)), ("tsubame", (2.0, 2.0, 0.0, 0.0), (1.05, 1.05, 0.0, 0.0)),
], ids=["rear", "front"])
def test_controls_assist_scales_the_straight_drive_share_by_the_value_of_the_car_only_once_it_is_moving(car_id, used, side):
    # 車の値 drive_use_k（セッティングのトラクション）。直進の許容（1.0）に掛ける。速さで効き始める（毎秒1〜4 m）：止まりかけでは、掛けない。
    low, straight = (0.30 if car_id == "kazane" else 0.55), (0.0,) * 4
    for k, half, whole in ((0.8, 0.9, 0.8), (1.0, 1.0, 1.0), (1.1, 1.05, 1.1)):
        made = dataclasses.replace(spec(car_id), drive_use_k=k)
        for forward, want in ((0.0, 1.0), (0.9, 1.0), (2.5, half), (4.0, whole), (30.0, whole)):
            command = run(settled(throttle=1.0), FULL_GAS, forward, car_id=car_id, made=made, wheel_util=list(used), wheel_sy=list(straight))
            assert command.throttle == pytest.approx(want / 2.0) and command.tcs_active, (k, forward)
        # 横に使い切ったときの下端の値は、変えない。間は、直線。
        for forward, want in ((0.9, 1.0), (2.5, 0.5 * (half + low)), (4.0, low)):
            command = run(settled(throttle=1.0), FULL_GAS, forward, car_id=car_id, made=made, wheel_util=list(used), wheel_sy=list(side))
            assert command.throttle == pytest.approx(want / 2.0), (k, forward)
        # 後退も、ギアの向きの速さで、同じ。
        for forward, want in ((-0.9, 1.0), (-4.0, whole)):
            state = settled(throttle=1.0)
            state.brake = 1.0  # 後退の駆動は、ブレーキのペダル
            command = run(state, FULL_BRAKE, abs(forward), REVERSE, car_id=car_id, made=made, vx=forward, wheel_util=[-value for value in used], wheel_sy=list(straight))
            assert command.throttle == pytest.approx(want / 2.0), (k, forward)


@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_controls_assist_with_the_standard_scale_is_the_formula_without_it_to_the_last_digit(car_id):
    # 倍率が1.0なら、倍率の無い式と、浮動小数の最後の桁まで同じ（標準の車の走りを、1つも動かさない）。右辺は、倍率を足す前の式を、手で書いたもの。
    values, made = params(), spec(car_id)
    assert made.drive_use_k == 1.0
    full, tried = values.drive_target, 0
    for forward in (0.0, 0.7, 1.3, 2.0, 2.7, 3.1, 3.9, 4.0, 17.3):
        for side in (0.0, 0.6, 0.77, 0.91, 1.3):
            for use in (1.03, 1.37, 2.9):
                part, slid = assist.ramp(forward, values.drive_side_from_m_s, values.drive_side_to_m_s), assist.ramp(side, values.slip_from, values.slip_to)
                overs = []
                if made.front_drive > 0.0:
                    overs.append(use / (full - (full - values.drive_target_low_front) * slid * part))
                if made.front_drive < 1.0:
                    overs.append(use / (full - (full - values.drive_target_low_rear) * slid * part))
                state = settled(throttle=1.0)
                run(state, FULL_GAS, forward, car_id=car_id, wheel_util=[use] * 4, wheel_sy=[side] * 4)
                assert state.throttle_cap == 1.0 / max(overs), (forward, side, use)
                tried += 1
    assert tried == 135


def test_controls_assist_reads_the_sign_of_the_use_from_the_gear_and_from_the_way_the_car_moves():
    # 後退の駆動は、使用率が負。後退のギアでは、それを駆動と数えて、絞る。
    state = settled(throttle=1.0)
    state.brake = 1.0  # 後退の駆動は、ブレーキのペダル
    assert run(state, FULL_BRAKE, 2.0, REVERSE, vx=-0.5, wheel_util=[0.0, 0.0, -2.0, -2.0]).throttle == pytest.approx(0.5)
    # 前進のギアで、後ろへ動いている間の、アクセル（使用率は正）は、駆動。制動とは数えない。
    command = run(settled(throttle=1.0), FULL_GAS, 5.0, vx=-5.0, wheel_util=[0.0, 0.0, 0.9, 0.9])
    assert command.throttle == 1.0 and command.rear_brake == 1.0 and not command.abs_active
    # 後ろへ動いている車の、前輪の制動は、使用率が正。それを制動と数えて、絞る。
    state = settled(brake=1.0)
    state.throttle = 1.0  # 後退中の制動は、アクセルのペダル
    command = run(state, FULL_GAS, 5.0, REVERSE, vx=-5.0, wheel_util=[1.25, 1.25, 0.5, 0.5])
    assert command.brake == pytest.approx(0.84) and command.abs_active and not command.tcs_active


def test_controls_assist_keeps_a_little_throttle_while_the_rear_is_near_its_limit():
    # アクセルを離しても、後輪の横の使用率が高い間は、0.12まで残す（エンジンブレーキで、乱さない）。
    assert run(settled(), NEUTRAL, 20.0, 3, wheel_sy=[0.0, 0.0, 0.95, 0.3]).throttle == pytest.approx(0.12)
    assert run(settled(), NEUTRAL, 20.0, 3, wheel_sy=[0.0, 0.0, 0.775, 0.3]).throttle == pytest.approx(0.06)
    near = [0.0, 0.0, 1.2, 1.2]
    assert run(settled(), NEUTRAL, 20.0, 3, wheel_sy=[0.0, 0.0, 0.6, 0.3]).throttle == 0.0  # 余裕がある
    assert run(settled(), NEUTRAL, 7.9, 3, wheel_sy=near).throttle == 0.0  # 遅い
    assert run(settled(brake=0.5), InputFrame(brake_analog=0.5), 20.0, 3, wheel_sy=near).throttle == 0.0  # ブレーキを踏んでいる
    assert run(settled(), NEUTRAL, 20.0, REVERSE, wheel_sy=near).throttle == 0.0  # 後退のギア
    off = dataclasses.replace(params(), coast_throttle=0.0)
    assert run(settled(), NEUTRAL, 20.0, 3, values=off, wheel_sy=near).throttle == 0.0  # 係数0で、切れる


def test_controls_the_coasting_extra_follows_the_pedals_of_the_player_and_not_what_the_assist_left():
    # 惰行の上乗せの割合。人が、両方のペダルを離していれば1。ペダルを0.3まで踏むと0（間は、踏んだ量に比例）。
    for values in (params(), unassisted()):
        assert run(settled(), NEUTRAL, 20.0, 3, values=values).coast == 1.0
        for pedal in ("throttle", "brake"):
            part = run(settled(**{pedal: 0.15}), InputFrame(**{f"{pedal}_analog": 0.17}), 20.0, 3, values=values)
            assert 0.0 < getattr(part, pedal) < 0.3 and part.coast == pytest.approx(1.0 - getattr(part, pedal) / 0.3), pedal
            assert run(settled(**{pedal: 0.6}), InputFrame(**{f"{pedal}_analog": 0.6}), 20.0, 3, values=values).coast == 0.0, pedal
    # アシストが、踏んでいるブレーキやアクセルを0.3より小さく絞っても、上乗せは戻らない（踏んでいるのに、後輪が引かれない）。
    cut = run(settled(brake=1.0), FULL_BRAKE, 20.0, 3, wheel_util=[-6.0, -6.0, 0.0, 0.0])
    assert cut.brake < 0.3 and cut.abs_active and cut.coast == 0.0
    cut = run(settled(throttle=1.0), FULL_GAS, 20.0, 3, wheel_util=[0.0, 0.0, 6.0, 6.0])
    assert cut.throttle < 0.3 and cut.tcs_active and cut.coast == 0.0
    # アシストが足したブレーキ（横滑り防止）でも、消える。
    assert run(settled(), NEUTRAL, 20.0, 3, body_slip=math.radians(12.0)).coast == 0.0


def test_controls_assist_drops_the_coasting_extra_as_the_rear_starts_to_corner():
    # 後輪の横の使用率（左右の大きいほう。向きは見ない）が、0.15から0.5へ上がるにつれて消す。アシストOFFでは消さない。
    for side, want in ((0.0, 1.0), (0.15, 1.0), (0.325, 0.5), (0.5, 0.0), (0.9, 0.0)):
        for wheel_sy in ([0.0, 0.0, side, 0.0], [0.0, 0.0, 0.0, -side]):
            got = run(settled(), NEUTRAL, 7.0, 3, wheel_sy=wheel_sy).coast  # 時速29 kmより遅い所で見る（抑えのアクセルが、混ざらない）
            assert got == pytest.approx(want), wheel_sy
    assert run(settled(), NEUTRAL, 7.0, 3, wheel_sy=[0.9, -0.9, 0.0, 0.0]).coast == 1.0  # 前輪は見ない
    assert run(settled(), NEUTRAL, 20.0, 3, values=unassisted(), wheel_sy=[0.0, 0.0, 0.9, 0.9]).coast == 1.0


def test_controls_assist_keeps_the_front_brakes_on_while_the_rear_is_near_its_side_limit():
    # 前輪の制動の使用率が、許容1.05を超えて、1.25でも、後輪が横の限界に近ければ、許容を足す（0.8から0.6まで足し、1.1で足し切る）。
    used = [-1.25, -1.25, 0.0, 0.0]
    for side, want in ((0.8, 1.05), (0.95, 1.35), (1.1, 1.65), (-1.1, 1.65)):  # 左右、どちらへ使われていても、同じ
        command = run(settled(brake=1.0), FULL_BRAKE, 20.0, wheel_util=used, wheel_sy=[0.0, 0.0, 0.2, side])
        assert command.brake == pytest.approx(min(1.0, want / 1.25)), side
    # 前輪が横に使われている分だけ下げた許容（0.9）にも、同じ量を足す。足した許容も超えたら、割り戻す。
    command = run(settled(brake=1.0), FULL_BRAKE, 20.0, wheel_util=[-3.0, -3.0, 0.0, 0.0], wheel_sy=[1.0, 0.0, 1.1, 0.0])
    assert command.brake == pytest.approx(1.5 / 3.0) and command.abs_active
    off = dataclasses.replace(params(), brake_hold=0.0)
    assert run(settled(brake=1.0), FULL_BRAKE, 20.0, values=off, wheel_util=used, wheel_sy=[0.0, 0.0, 1.1, 1.1]).brake == pytest.approx(1.05 / 1.25)  # 0で、切れる


@pytest.mark.parametrize("way", [1.0, -1.0])
def test_controls_assist_brakes_and_takes_the_gas_away_while_the_body_slides(way):
    # 車体の滑り角が7度を超えると、ブレーキを足し（12度で0.8）、アクセルを抜く（12度で0）。左右のどちらへ滑っていても、同じ。作動の印は tcs。
    for degrees, part in ((6.9, 0.0), (7.0, 0.0), (9.5, 0.5), (12.0, 1.0), (40.0, 1.0)):
        state = settled(throttle=1.0)
        command = run(state, FULL_GAS, 20.0, body_slip=way * math.radians(degrees))
        assert (command.throttle, command.brake) == (pytest.approx(1.0 - part), pytest.approx(0.8 * part)), degrees
        assert command.tcs_active is (part > 0.0) and not command.abs_active
        assert (state.throttle_sent, state.brake_sent) == (command.throttle, command.brake)  # 次のtickの割り戻しは、出した量から
    # 踏んでいるブレーキのほうが強ければ、そのまま。
    slid = way * math.radians(12.0)
    assert run(settled(brake=1.0), FULL_BRAKE, 20.0, body_slip=slid).brake == 1.0
    # 足したブレーキも、ロック防止と、巻き込み防止を通る。
    command = run(settled(brake=0.8), NEUTRAL, 20.0, body_slip=slid, wheel_util=[-1.6, -1.6, -0.6, -0.6], wheel_sy=[0.0, 0.0, 1.05, 0.0])
    assert command.brake == pytest.approx(0.8 / (1.6 / 1.55)) and command.rear_brake == pytest.approx(0.15 / 0.6) and command.abs_active


def test_controls_assist_slide_help_waits_for_speed_and_never_adds_gas():
    slid = math.radians(12.0)
    # 前進の速さが、毎秒6 mを超えている間だけ。後ろへ進んでいる間は、効かない。
    for forward, helped in ((6.0, False), (6.1, True), (-20.0, False)):
        command = run(settled(throttle=0.5), InputFrame(throttle_analog=0.5), abs(forward), vx=forward, body_slip=slid)
        assert command.tcs_active is helped and (command.brake > 0.0) is helped and (command.throttle == 0.0) is helped, forward
    # 効いている間は、エンジンブレーキの抑えで、アクセルを足さない（わずかに効き始めた所でも）。
    near = {"wheel_sy": [0.0, 0.0, 1.0, 0.3]}
    for degrees, least in ((6.9, 0.12), (7.05, 0.0), (12.0, 0.0)):
        assert run(settled(), NEUTRAL, 20.0, 3, body_slip=math.radians(degrees), **near).throttle == pytest.approx(least), degrees
    # 足すブレーキを0にすると、アクセルを抜くのも含めて、切れる。
    off = dataclasses.replace(params(), slide_brake=0.0)
    command = run(settled(throttle=1.0), FULL_GAS, 20.0, values=off, body_slip=slid)
    assert (command.throttle, command.brake, command.tcs_active) == (1.0, 0.0, False)


def test_controls_without_the_assist_nothing_is_cut_and_its_state_stays_at_one():
    values = controls.resolve(entry(), ASSIST_OFF)
    state = settled(throttle=1.0, brake=1.0)
    command = run(state, InputFrame(throttle_analog=1.0, brake_analog=1.0), 20.0, values=values, wheel_util=[-9.0, -9.0, 9.0, -9.0], wheel_sy=[2.0] * 4)
    assert command[1:4] == (1.0, 1.0, 1.0) and not command.abs_active and not command.tcs_active
    assert (state.brake_cap, state.rear_brake_cap, state.throttle_cap) == (1.0, 1.0, 1.0)
    assert run(ControlState(), NEUTRAL, 20.0, 3, values=values, wheel_sy=[0.0, 0.0, 1.2, 1.2]).throttle == 0.0  # エンジンブレーキの抑えも、効かない


def test_controls_assist_ramp_is_a_straight_line_between_its_ends():
    assert [assist.ramp(value, 0.5, 1.5) for value in (-1.0, 0.5, 1.0, 1.5, 9.0)] == [0.0, 0.0, 0.5, 1.0, 1.0]


# --- 後退 ---
def hold(state: ControlState, frame: InputFrame, ticks: int, speed: float = 0.0, gear: int = 1) -> list:
    return [run(state, frame, speed, gear).shift for _ in range(ticks)]


def test_controls_brake_held_for_half_a_second_at_a_stop_asks_for_reverse():
    state = ControlState()
    shifts = hold(state, BRAKE, HOLD_TICKS + 5, speed=0.3)
    assert shifts[:HOLD_TICKS - 1] == [SHIFT_NONE] * (HOLD_TICKS - 1)
    # 30 tick目から、指示が出る。車が受けなければ（ギアが1のまま）、条件が続く間、毎tick出る。
    assert shifts[HOLD_TICKS - 1:] == [SHIFT_TO_REVERSE] * 6
    assert run(state, BRAKE, 0.3).brake == 1.0  # 後退に入るまでは、ブレーキはブレーキ
    # アナログのブレーキでも、同じ。線（0.1。遊び、カーブ、踏む速さの前の値で見る）ちょうどは、押している。
    for amount in (0.1, 0.5, 1.0):
        assert hold(ControlState(), InputFrame(brake_analog=amount), HOLD_TICKS, speed=0.0)[-1] == SHIFT_TO_REVERSE


@pytest.mark.parametrize(
    "frame, speed, gear",
    [
        (BRAKE, 0.5, 1),  # 毎秒0.5 mは、「ほぼ止まった」に入らない
        (BRAKE, 10.0, 1),  # 走りながらのブレーキ
        (InputFrame(brake_analog=0.09), 0.0, 1),  # 線より下
        (BOTH, 0.0, 1),  # アクセルを押している間は、数えない
        (InputFrame(throttle_analog=0.1, brake_digital=1), 0.0, 1),  # アクセルが、線ちょうど
        (GAS, 0.0, 1),
        (NEUTRAL, 0.0, 1),
    ],
)
def test_controls_reverse_is_not_asked_for_while_a_condition_is_missing(frame, speed, gear):
    state = ControlState()
    assert hold(state, frame, 300, speed, gear) == [SHIFT_NONE] * 300
    assert state.brake_hold_ticks == 0


def test_controls_a_pedal_inside_its_dead_zone_is_not_held_even_above_the_line():
    # R-STICK の割り当てで、遊び（DEAD ZONE の値）が線（0.1）より大きいとき。遊びの中の値を、「押している」と数えない（スティックの戻りのずれで、後退に入らない）。
    wide = dataclasses.replace(params(), pedal_dead=0.20)
    for amount, asks in ((0.15, False), (0.20, False), (0.25, True)):
        state = ControlState()
        shifts = [run(state, InputFrame(brake_analog=amount), values=wide).shift for _ in range(HOLD_TICKS + 5)]
        assert (SHIFT_TO_REVERSE in shifts) is asks, amount
        assert (run(ControlState(), InputFrame(throttle_analog=amount), 0.0, REVERSE, values=wide).shift == SHIFT_TO_FORWARD) is asks, amount


def test_controls_reverse_is_only_asked_for_on_a_tick_where_the_conditions_hold_even_with_no_hold_time():
    # 押し続ける長さが0の値（定義データの範囲の下の端）。条件がそろったtickに、すぐ出る。条件の無いtickには、出ない
    # （「数が、線以上」だけで決めると、何も押していなくても、毎tick、後退へ入る指示が出る）。
    quick = dataclasses.replace(params(), brake_hold_ticks=0)

    def ask(state: ControlState, frame: InputFrame, speed: float) -> str:
        return run(state, frame, speed, values=quick).shift

    state = ControlState()
    assert [ask(state, frame, speed) for frame, speed in ((NEUTRAL, 0.0), (GAS, 0.0), (BOTH, 0.0), (BRAKE, 20.0))] == [SHIFT_NONE] * 4
    assert ask(state, BRAKE, 0.0) == SHIFT_TO_REVERSE and ask(state, NEUTRAL, 0.0) == SHIFT_NONE


def test_controls_the_brake_count_starts_over_when_the_hold_is_broken():
    for breaker, speed in ((NEUTRAL, 0.0), (BOTH, 0.0), (BRAKE, 2.0)):  # 離す、アクセルも押す、動く
        state = ControlState()
        assert hold(state, BRAKE, HOLD_TICKS - 1) == [SHIFT_NONE] * (HOLD_TICKS - 1) and state.brake_hold_ticks == HOLD_TICKS - 1
        assert run(state, breaker, speed).shift == SHIFT_NONE and state.brake_hold_ticks == 0
        assert hold(state, BRAKE, HOLD_TICKS - 1) == [SHIFT_NONE] * (HOLD_TICKS - 1)  # 数え直し
        assert run(state, BRAKE).shift == SHIFT_TO_REVERSE


def test_controls_in_reverse_the_pedals_swap_and_the_steer_keeps_its_direction():
    state = ControlState()
    for _ in range(6):
        command = run(state, InputFrame(steer_analog=1.0, throttle_analog=0.319, brake_analog=0.784), 2.0, REVERSE)
    assert (command.throttle, command.brake) == (pytest.approx(0.8), pytest.approx(0.3))  # ブレーキの入力が後退の駆動、アクセルの入力が制動
    assert (state.throttle, state.brake) == (pytest.approx(0.3), pytest.approx(0.8))  # 状態が持つのは、入れ替える前の、ペダルの量
    assert command.steer > 0.0 and command.shift == SHIFT_NONE  # 左へ切れば、舵角の指令は左（正）のまま
    keys = run(ControlState(), InputFrame(steer_digital=-1, brake_digital=1), 2.0, REVERSE)
    assert keys[:3] == (pytest.approx(-0.35 * 0.55 / 0.32 * DT), pytest.approx(DT / 0.18), 0.0)
    # 後退中は、ブレーキを押し続けても、数えない。
    assert hold(state, BRAKE, 100, 0.0, REVERSE) == [SHIFT_NONE] * 100 and state.brake_hold_ticks == 0


def test_controls_in_reverse_the_throttle_at_a_stop_asks_for_forward():
    state = ControlState()
    assert run(state, GAS, 0.49, REVERSE).shift == SHIFT_TO_FORWARD
    assert run(state, InputFrame(throttle_analog=0.1), 0.0, REVERSE).shift == SHIFT_TO_FORWARD  # 線ちょうどは、押している
    assert run(state, BOTH, 0.0, REVERSE).shift == SHIFT_TO_FORWARD  # ブレーキも押していても、アクセルを押していれば戻る
    assert run(state, GAS, 0.5, REVERSE).shift == SHIFT_NONE  # まだ動いている。アクセルは、制動として働く
    for _ in range(20):
        command = run(state, GAS, 6.0, REVERSE)
    assert (command.throttle, command.brake, command.shift) == (0.0, 1.0, SHIFT_NONE)
    assert run(state, InputFrame(throttle_analog=0.09), 0.0, REVERSE).shift == SHIFT_NONE  # 線より下
    assert run(state, BRAKE, 0.0, REVERSE).shift == SHIFT_NONE and run(state, NEUTRAL, 0.0, REVERSE).shift == SHIFT_NONE


# --- MT の、上げ下げ ---
def pressing(*names: str, **values) -> InputFrame:
    """ボタンを押した瞬間の入力フレーム。"""
    return InputFrame(held=frozenset(names), pressed=frozenset(names), **values)


UP, DOWN = pressing("shift_up"), pressing("shift_down")


def asked(frame: InputFrame, speed: float = 0.0, gear: int = 1, auto: bool = False, shift_left: int = 0, car_id: str = "kazane") -> str:
    """作りたての状態の操作補正が、1 tickで出す、変速の指示。"""
    return run(ControlState(), frame, speed, gear, car_id=car_id, auto=auto, shift_left=shift_left).shift


def test_controls_manual_shifts_come_from_the_moment_a_button_goes_down():
    assert (asked(UP, 5.0), asked(DOWN, 5.0, 2)) == (SHIFT_UP, SHIFT_DOWN)
    # 押し続けている間は、出さない（見るのは、押した瞬間だけ）。ほかのボタンは、何も出さない。
    assert asked(InputFrame(held=frozenset({"shift_up"})), 5.0) == asked(InputFrame(held=frozenset({"shift_down"})), 5.0, 2) == SHIFT_NONE
    others = [name for name in BUTTONS if name not in ("shift_up", "shift_down")]
    assert asked(pressing(*others), 5.0, 2) == SHIFT_NONE
    # 同じtickに両方なら、何もしない。
    assert asked(pressing("shift_up", "shift_down"), 5.0, 2) == SHIFT_NONE


@pytest.mark.parametrize("speed, gear", [(0.0, 1), (5.0, 1), (15.0, 2), (30.0, 4), (0.0, REVERSE)])
def test_controls_automatic_never_takes_a_manual_shift(speed, gear):
    for frame in (UP, DOWN, pressing("shift_up", "shift_down")):
        assert asked(frame, speed, gear, auto=True) == SHIFT_NONE


@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_controls_manual_shifts_stop_at_the_ends_and_are_refused_while_shifting_and_in_reverse(car_id):
    top = spec(car_id).n_gears
    assert [asked(UP, 5.0, gear, car_id=car_id) for gear in range(1, top + 1)] == [SHIFT_UP] * (top - 1) + [SHIFT_NONE]
    assert [asked(DOWN, 0.0, gear, car_id=car_id) for gear in range(1, top + 1)] == [SHIFT_NONE] + [SHIFT_DOWN] * (top - 1)
    for left in (1, spec(car_id).shift_ticks):  # 変速中は、受けない（断った押しは、覚えない）
        assert asked(UP, 5.0, 2, shift_left=left, car_id=car_id) == asked(DOWN, 5.0, 2, shift_left=left, car_id=car_id) == SHIFT_NONE
    assert asked(UP, 5.0, REVERSE, car_id=car_id) == asked(DOWN, 5.0, REVERSE, car_id=car_id) == SHIFT_NONE


@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_controls_manual_downshift_is_refused_when_the_lower_gear_would_go_past_the_rpm_limit(car_id):
    # 下げた後の回転数（前後の速度の大きさ × 下のギアの総減速比）が、上限を超えるなら、断る。上限ちょうどまでは、受ける。後ろ向きに滑っていても、同じ。
    made = spec(car_id)
    for gear in range(2, made.n_gears + 1):
        limit = made.redline_rpm / (made.rpm_per_m_s * made.gear_total[gear - 1])  # 下のギアで、上限の回転数になる速さ
        for way in (1.0, -1.0):
            assert asked(DOWN, way * limit * 0.999, gear, car_id=car_id) == SHIFT_DOWN, (gear, way)
            assert asked(DOWN, way * limit * 1.001, gear, car_id=car_id) == SHIFT_NONE, (gear, way)
        assert asked(UP, limit * 1.5, gear, car_id=car_id) == (SHIFT_UP if gear < made.n_gears else SHIFT_NONE)  # 上げるほうは、回転数を見ない


def test_controls_the_way_into_and_out_of_reverse_comes_before_a_manual_shift():
    state = ControlState()
    frames = [pressing("shift_up", brake_digital=1)] * HOLD_TICKS
    shifts = [run(state, frame, 0.0, 1, auto=False).shift for frame in frames]
    assert shifts == [SHIFT_UP] * (HOLD_TICKS - 1) + [SHIFT_TO_REVERSE]  # 後退へ入る指示の出るtickは、そちらが先
    assert run(ControlState(), pressing("shift_up", throttle_digital=1), 0.0, REVERSE, auto=False).shift == SHIFT_TO_FORWARD


def test_controls_apply_shift_hands_each_order_to_the_car_once():
    car = Car(spec())
    car.auto = False
    controls.apply_shift(car, SHIFT_NONE)
    assert (car.gear, car.shift_left) == (1, 0)
    controls.apply_shift(car, SHIFT_UP)
    assert (car.gear, car.shift_left) == (2, car.spec.shift_ticks)
    controls.apply_shift(car, SHIFT_DOWN)
    assert car.gear == 1
    controls.apply_shift(car, SHIFT_TO_REVERSE)
    assert car.gear == 1  # 変速中は、車が受けない
    car.reset(0.0, 0.0, 0.0)
    controls.apply_shift(car, SHIFT_TO_REVERSE)
    assert car.gear == REVERSE
    car.shift_left = 0
    controls.apply_shift(car, SHIFT_TO_FORWARD)
    assert car.gear == 1


# --- 操作補正と車両モデルをつなぐ（世界がする形）。指示を、車の変速の口へ渡す ---
def drive(car: Car, state: ControlState, frame: InputFrame, ticks: int, surface_mu: float = 1.0) -> list:
    """入力フレームを ticks 回流す。返すのは、tickごとの (ギア, 車体座標の前後の速度, 出た指示)。"""
    values, rows = params(), []
    for _ in range(ticks):
        command = controls.step(values, state, frame, car, car.spec, surface_mu)
        controls.apply_shift(car, command.shift)
        car.step(command.steer, command.throttle, command.brake, surface_mu, rear_brake_scale=command.rear_brake, coast=command.coast)
        rows.append((car.gear, car.vx, command.shift))
    return rows


def test_controls_with_the_car_brake_backs_up_and_throttle_stops_and_goes_forward_again():
    car, state = Car(spec()), ControlState()
    rows = drive(car, state, BRAKE, 240)
    gears = [gear for gear, _, _ in rows]
    assert gears[:HOLD_TICKS - 1] == [1] * (HOLD_TICKS - 1) and gears[HOLD_TICKS - 1:] == [REVERSE] * (240 - HOLD_TICKS + 1)  # 0.5秒で、後退へ入る
    assert [shift for _, _, shift in rows].count(SHIFT_TO_REVERSE) == 1  # 車が受けたので、指示は1度だけ
    assert car.vx < -3.0 and car.x < -3.0  # ブレーキの入力で、後ろへ進む
    # アクセルの入力で、止まる（制動として働く）。止まると、前進へ戻り、そのまま前へ進む。
    rows = drive(car, state, GAS, 300)
    gears = [gear for gear, _, _ in rows]
    switch = gears.index(1)
    assert gears[:switch] == [REVERSE] * switch and all(gear >= 1 for gear in gears[switch:]) and 10 < switch < 150
    assert min(vx for _, vx, _ in rows[:switch]) < -3.0 and all(vx < 0.5 for _, vx, _ in rows[:switch])  # 戻るまでは、前へ進まない
    assert [shift for _, _, shift in rows].count(SHIFT_TO_FORWARD) == 1
    assert car.gear >= 1 and car.vx > 3.0


def test_controls_with_the_car_a_trigger_that_rests_above_zero_still_backs_up_and_stays_in_reverse():
    # アクセルが0.02のまま（線より下。戻りが0にならないトリガー）。ブレーキ0.5秒で後退に入り、入ったままでいる。
    car, state = Car(spec()), ControlState()
    rows = drive(car, state, InputFrame(throttle_analog=0.02, brake_digital=1), 300)
    gears = [gear for gear, _, _ in rows]
    assert gears.index(REVERSE) == HOLD_TICKS - 1 and set(gears[HOLD_TICKS - 1:]) == {REVERSE}
    assert [shift for _, _, shift in rows].count(SHIFT_TO_FORWARD) == 0
    assert car.vx < -3.0


def test_controls_with_the_car_both_pedals_held_at_a_stop_do_not_flip_between_the_gears():
    # 両方のペダルを押したまま、止まっている。前進のギアでは、後退へ入らない。後退のギアからは、前進へ戻って、そのまま。
    car, state = Car(spec()), ControlState()
    rows = drive(car, state, BOTH, 600)
    assert {gear for gear, _, _ in rows} == {1} and {shift for _, _, shift in rows} == {SHIFT_NONE}
    assert car.speed < 0.5  # ブレーキが勝って、止まったまま
    car, state = Car(spec()), ControlState()
    drive(car, state, BRAKE, 60)
    assert car.gear == REVERSE
    drive(car, state, NEUTRAL, 120)
    rows = drive(car, state, BOTH, 600)
    gears = [gear for gear, _, _ in rows]
    switch = gears.index(1)
    assert gears == [REVERSE] * switch + [1] * (600 - switch)  # 1度だけ、前進へ戻る
    assert [shift for _, _, shift in rows].count(SHIFT_TO_FORWARD) == 1 and SHIFT_TO_REVERSE not in {shift for _, _, shift in rows}


def test_controls_with_the_car_reverse_waits_until_the_car_is_in_first_and_not_shifting():
    # 5速のまま、急に止められた車（壁に当たった形）。ATが1速へ下げ終わるまで（変速4回で、約0.9秒）、車は、後退へ入る指示を
    # 受けない。指示は、出続ける。
    car, state = Car(spec()), ControlState()
    car.reset(0.0, 0.0, 0.0, 50.0)
    assert car.gear == 5
    car.relocate(0.0, 0.0, 0.0, 0.0)
    rows = drive(car, state, BRAKE, 120)
    gears = [gear for gear, _, _ in rows]
    entered = gears.index(REVERSE)
    assert entered > HOLD_TICKS - 1 and gears[HOLD_TICKS - 1] != REVERSE and set(gears[entered:]) == {REVERSE}
    orders = [shift for _, _, shift in rows].count(SHIFT_TO_REVERSE)
    assert orders == entered - (HOLD_TICKS - 1) + 1  # 受けられるまで、毎tick出て、受けたら止まる
    assert car.vx < 0.0


@pytest.mark.parametrize("gear", [2, 3, 4, 5])
def test_controls_with_the_manual_car_a_held_brake_steps_down_to_first_and_then_into_reverse(gear):
    # 詰みの確かめ。MT で、2速以上のまま止まった。ブレーキを押し続けると、変速が1つ終わるたびに1段ずつ下がり、1速になってから、後退へ入る。
    car, state = Car(spec()), ControlState()
    car.auto = False
    while car.gear < gear:
        car.shift_up()
    rows = drive(car, state, NEUTRAL, 60)
    assert {row[0] for row in rows} == {gear}  # 何も押さなければ、止まっていても、そのまま
    rows = drive(car, state, BRAKE, 180)
    gears = [row[0] for row in rows]
    changes = [(tick, now) for tick, (before, now) in enumerate(zip([gear, *gears], gears)) if now != before]
    steps = car.spec.shift_ticks
    want = [(HOLD_TICKS - 1 + steps * index, now) for index, now in enumerate([*range(gear - 1, 0, -1), REVERSE])]
    assert changes == want and car.vx < -1.0  # 0.5秒で下がり始め、13 tickごとに1段。後退へ入って、後ろへ進む
