"""世界（Sim）のテスト。車1台が、仮の周回路を走る。pyxel は読み込まない。

世界は、実物の定義データ（clipping_point/data/）を、アプリと同じ読み方で読んで作る（車は kazane、コースは test_loop）。
見るのは、1回の step() で1 tick、入力の要約値、種と乱数の流れ、要約の項目（名、倍率、比べ方、整数と文字列だけ）、
1 tickの順（路面の摩擦係数は、前のtickの照会から）、走った距離と走行の数え、壁、置き直す口、周回、コース中央へ戻す、無い id。
周回判定の決まり（門、ライン待ち、ラップ）そのものは tests/test_race.py。
運転役の台本と、壁の手順の台本（指紋の筋書きの組。tools/scripted.py）を回した世界も、ここで見る。
"""
import dataclasses
import functools
import json
import math

import pytest

import driver
import input_reference
import scripted
from cp_app import data_files
from cp_core import controls, race, sim as world, track, vehicle
from cp_core.input_frame import DIGEST_START, NEUTRAL, InputFrame, fold, quantize
from cp_core.rng import PURPOSES, RngSet
from cp_core.sim import Sim

LEFT = InputFrame(steer_analog=0.5, held=frozenset({"left"}), pressed=frozenset({"left"}))
GAS = InputFrame(throttle_digital=1)
BRAKE = InputFrame(brake_digital=1)
RNG_AI_OF_SEED_0 = "0ad0a11cea5bd376"  # 種0の世界の、用途 ai の流れの、始まりの状態（16桁の16進）
CAR_ID, TRACK_ID = "kazane", "test_loop"
OPTIONS = input_reference.tool_options()  # 走らせ方。道具の走らせ方（指紋の筋書きと同じ）
MANUAL = input_reference.tool_options(transmission="MT")  # 同じ走らせ方の、MT
# 始まりの要約。車は、スタート位置（1本目の直線の、頭から60 m。中心線の上）に、+x を向いて、止まっている。
START = {
    "tick": 0, "input_digest": DIGEST_START, "seed": 0, "car": CAR_ID, "track": TRACK_ID,
    "x_mm": 60000, "z_mm": 0, "vx_mm_s": 0, "vz_mm_s": 0, "heading_e5": 0, "yaw_rate_e5": 0, "steer_e5": 0,
    "rpm": 850, "gear": 1, "surface": "asphalt", "s_mm": 60000, "lateral_mm": 0, "odometer_mm": 0, "top_speed_mm_s": 0,
    "shifts": 0, "wall_hits": 0, "reverse_count": 0, "requery_count": 0,
    # 周回。スタートの枠0は、ラインの6 m手前。ライン待ちから始まる。ラップは、まだ無い。
    "laps": 0, "gate": 0, "progress_mm": -6000, "last_lap_ms": 0, "best_lap_ms": 0, "boost_e3": 0, "rng_ai": RNG_AI_OF_SEED_0,
}
# 要約の項目の名（乱数の流れの状態を除く）と、倍率と、デスクトップ版とブラウザ版の比べ方。頼みの文の「要約の項目」の表を、ここに固定する。
FIELDS = (
    ("tick", 0, "exact"), ("input_digest", 0, "exact"), ("seed", 0, "exact"), ("car", 0, "exact"), ("track", 0, "exact"),
    ("x_mm", 1000, "near"), ("z_mm", 1000, "near"), ("vx_mm_s", 1000, "near"), ("vz_mm_s", 1000, "near"),
    ("heading_e5", 100000, "wrap"), ("yaw_rate_e5", 100000, "near"), ("steer_e5", 100000, "near"),
    ("rpm", 1, "near"), ("gear", 0, "exact"), ("surface", 0, "exact"),
    ("s_mm", 1000, "wrap"), ("lateral_mm", 1000, "near"), ("odometer_mm", 1000, "near"), ("top_speed_mm_s", 1000, "near"),
    ("shifts", 0, "exact"), ("wall_hits", 0, "exact"), ("reverse_count", 0, "exact"), ("requery_count", 0, "exact"),
    ("laps", 0, "exact"), ("gate", 0, "exact"), ("progress_mm", 1000, "near"), ("last_lap_ms", 0, "near"), ("best_lap_ms", 0, "near"),
    ("boost_e3", 1000, "near"),
)
GRASS_MU, ASPHALT_MU = 0.55, 1.0  # 実物のコースの、路面の摩擦係数
WALL_M = 14.0  # 中心線から壁まで（幅の半分6 m＋芝8 m）


@functools.cache
def game_data():
    return data_files.load({}, None)


def make(seed: int = 0) -> Sim:
    return Sim(seed, game_data(), CAR_ID, TRACK_ID, OPTIONS)


def make_manual() -> Sim:
    return Sim(0, game_data(), CAR_ID, TRACK_ID, MANUAL)


def pressing(*names: str, **values) -> InputFrame:
    """ボタンを押した瞬間の入力フレーム。"""
    return InputFrame(held=frozenset(names), pressed=frozenset(names), **values)


def run(sim: Sim, frame: InputFrame, ticks: int) -> Sim:
    for _ in range(ticks):
        sim.step(frame)
    return sim


def place(sim: Sim, s: float, lateral: float, turn: float = 0.0, speed: float = 0.0) -> None:
    """車を、コースに沿った距離 s、横のずれ lateral の所に、コースの向きから turn（rad。左が正）だけ回して置く。"""
    x, z, heading = sim.track.pose_at(s, lateral)
    sim.place_car(x, z, heading + turn, speed)


def played(recipe, ticks: int) -> Sim:
    """組（tools/scripted.py）の台本を、組の世界に、頭から ticks だけ流す。"""
    sim, script = scripted.world_of(recipe), scripted.script_of(recipe)[1]
    for tick in range(ticks):
        sim.step(script.frame_at(tick))
    return sim


# --- 作り方と、始まりの状態 ---
def test_sim_starts_at_tick_zero():
    assert make().tick == 0
    assert make().summary() == START
    assert DIGEST_START == 2166136261  # 要約の値を、数字でも固定する


def test_sim_takes_the_seed_the_loaded_data_the_two_ids_and_the_options_without_defaults():
    with pytest.raises(TypeError):
        Sim()  # 既定の値は、置かない（車、コース、走らせ方を決めるのは、アプリと道具）
    with pytest.raises(TypeError):
        Sim(0)
    with pytest.raises(TypeError):
        Sim(0, game_data(), CAR_ID)
    with pytest.raises(TypeError):
        Sim(0, game_data(), CAR_ID, TRACK_ID)
    sim = Sim(0, game_data(), CAR_ID, TRACK_ID, OPTIONS)
    assert (sim.car_id, sim.track_id) == (CAR_ID, TRACK_ID) and sim.options is OPTIONS
    assert type(sim.spec) is vehicle.CarSpec and type(sim.car) is vehicle.Car and type(sim.track) is track.Track
    assert type(sim.control_params) is controls.ControlParams and type(sim.control) is controls.ControlState


def test_sim_options_decide_the_control_values_and_are_not_in_the_summary():
    # 世界は、渡された走らせ方で、操作補正の値を作る（段階を取り違えない）。要約の項目は、増えない。
    entry = game_data().entry("assists", controls.DEFAULT_SET)
    wide = dataclasses.replace(OPTIONS, assist=False, analog_levels=(1, 5, 1, 1, 1, 1, 3, 5), digital_levels=(4, 1, 5, 3, 3, 3, 1, 3), pedals="r_stick")
    for options in (OPTIONS, wide):
        sim = Sim(0, game_data(), CAR_ID, TRACK_ID, options)
        assert sim.control_params == controls.resolve(entry, options) and sim.options is options
        assert sim.summary() == START
    assert controls.resolve(entry, wide) != controls.resolve(entry, OPTIONS)


# --- 操作設定の差し替え ---
ANALOG_SWAP, DIGITAL_SWAP = (5, 1, 5, 1, 5, 5, 1, 5), (1, 5, 1, 5, 1, 1, 5, 1)


def swapped(options):
    """段階の2組と、ペダルの割り当てだけが違う走らせ方。"""
    return dataclasses.replace(options, analog_levels=ANALOG_SWAP, digital_levels=DIGITAL_SWAP, pedals="r_stick")


# 差し替えたときに、保つ欄と、始まりへ戻す欄。欄を足したら、どちらかに入れるまで、下のテストが落ちる。
SWAP_KEEPS = {
    "steer", "limit", "steer_is_digital", "steer_pressed", "steer_held_s", "counter_strength",
    "throttle", "brake", "throttle_is_digital", "brake_is_digital", "brake_hold_ticks",
}
SWAP_RESTARTS = {"brake_cap": 1.0, "rear_brake_cap": 1.0, "throttle_cap": 1.0, "brake_sent": 0.0, "throttle_sent": 0.0}


@pytest.mark.parametrize("options", [OPTIONS, MANUAL, dataclasses.replace(MANUAL, assist=False)], ids=["at", "mt", "mt_assist_off"])
def test_sim_set_options_makes_the_control_values_again_from_the_same_entry(options):
    data = data_files.load({}, None)
    sim = Sim(0, data, CAR_ID, TRACK_ID, options)
    run(sim, GAS, 200)
    before, spec, scale = sim.control_params, sim.spec, sim.steer_scale
    data.entry = None  # 定義を、もう1度は引かない（作るときに引いた項目を、持ち続ける）
    sim.set_options(swapped(options))
    want = controls.resolve(game_data().entry("assists", controls.DEFAULT_SET), swapped(options))
    assert sim.control_params == want != before and sim.options == swapped(options)
    assert sim.spec is spec and sim.steer_scale == scale and sim.car.auto is (options.transmission == "AT")  # 車の値と、セッティングの分には、触れない
    run(sim, GAS, 60)
    assert sim.car.speed > 5.0


def test_sim_set_options_before_the_first_tick_drives_like_a_world_made_with_them():
    # 引き直した値が、毎tickの計算に使われる。差し替えずに走った世界とは、違う走りになる。
    sims = [make(), make(), Sim(0, game_data(), CAR_ID, TRACK_ID, swapped(OPTIONS))]
    sims[0].set_options(swapped(OPTIONS))
    for sim in sims:
        run(sim, GAS, 240)
        run(sim, InputFrame(steer_digital=1, throttle_digital=1), 60)
        run(sim, InputFrame(steer_analog=-0.4), 60)
    assert sims[0].summary() == sims[2].summary() != sims[1].summary()


def test_sim_set_options_keeps_or_restarts_every_field_of_the_control_state_as_the_table_says():
    assert SWAP_KEEPS | set(SWAP_RESTARTS) == set(controls.ControlState.__slots__) and not SWAP_KEEPS & set(SWAP_RESTARTS)
    assert len(SWAP_KEEPS) == 11 and len(controls.ControlState.__slots__) == 16
    sim, fresh = make(), controls.ControlState()
    for name in controls.ControlState.__slots__:  # 始まりと違う値を、全部の欄に入れる
        start = getattr(fresh, name)
        setattr(sim.control, name, True if type(start) is bool else start + type(start)(3))
    before = {name: getattr(sim.control, name) for name in SWAP_KEEPS}
    sim.set_options(swapped(OPTIONS))
    assert {name: getattr(sim.control, name) for name in SWAP_KEEPS} == before
    assert {name: getattr(sim.control, name) for name in SWAP_RESTARTS} == SWAP_RESTARTS == {name: getattr(fresh, name) for name in SWAP_RESTARTS}


def test_sim_set_options_does_not_make_the_moving_car_jump():
    # 曲がりながら踏んでいる途中で替えても、次のtickの、舵角と踏んでいる量は、続きから動く。
    sim = make()
    run(sim, GAS, 240)
    run(sim, InputFrame(steer_analog=0.8, throttle_analog=0.7), 40)
    steer, throttle, car = sim.control.steer, sim.control.throttle, (sim.car.x, sim.car.z, sim.car.vx, sim.car.steer)
    assert steer > 0.02 and throttle > 0.5
    sim.set_options(swapped(OPTIONS))
    assert (sim.car.x, sim.car.z, sim.car.vx, sim.car.steer) == car and (sim.control.steer, sim.control.throttle) == (steer, throttle)
    sim.step(InputFrame(steer_analog=0.8, throttle_analog=0.7))
    assert abs(sim.control.steer - steer) <= sim.control_params.steer_rate_max_rad_s * controls.DT + 1e-9
    assert abs(sim.control.throttle - throttle) <= controls.DT / sim.control_params.pedal_analog_s + 1e-9


@pytest.mark.parametrize("options", [OPTIONS, dataclasses.replace(MANUAL, assist=False)], ids=["at", "mt_assist_off"])
def test_sim_set_options_with_the_same_values_leaves_the_summary_alone(options):
    sim, other = (Sim(0, game_data(), CAR_ID, TRACK_ID, options) for _ in range(2))
    for world_ in (sim, other):
        run(world_, GAS, 200)
        run(world_, InputFrame(steer_digital=1, throttle_digital=1), 30)
    before = sim.summary()
    sim.set_options(dataclasses.replace(options))
    assert sim.summary() == before == other.summary() and sim.control_params == other.control_params
    if not options.assist:  # アシストOFFなら、戻す5つの欄は、いつも始まりの値。続きの走りも、同じ
        for world_ in (sim, other):
            run(world_, InputFrame(steer_digital=-1, brake_digital=1), 60)
        assert sim.summary() == other.summary()


@pytest.mark.parametrize("changes, word", [
    ({"assist": False}, "assist"), ({"transmission": "MT"}, "transmission"), ({"setup": (3, 3, 3, 3, 3, 1)}, "setup"),
    ({"assist": False, "setup": (1, 3, 3, 3, 3, 2)}, "assist, setup"),
])
def test_sim_set_options_refuses_what_needs_a_new_world_and_changes_nothing(changes, word):
    sim = make()
    run(sim, GAS, 60)
    sim.control.throttle_cap = 0.5
    params = sim.control_params
    with pytest.raises(ValueError, match=word):
        sim.set_options(dataclasses.replace(swapped(OPTIONS), **changes))
    assert sim.options is OPTIONS and sim.control_params is params and sim.control.throttle_cap == 0.5
    # 替えてよい項目を並べる形なので、後から走らせ方に足した項目は、決めるまで、差し替えられない。
    assert set(world.SWAPPABLE_OPTIONS) == {"analog_levels", "digital_levels", "pedals"}


@pytest.mark.parametrize("options", [None, {}, "trigger", (1,) * 8])
def test_sim_set_options_takes_only_run_options(options):
    with pytest.raises(TypeError):
        make().set_options(options)


# --- 変速の方式（AT と MT） ---
def test_sim_transmission_decides_whether_the_car_shifts_by_itself():
    auto, manual = make(), make_manual()
    assert auto.car.auto is True and manual.car.auto is False and manual.summary() == auto.summary() == START  # 要約に、変速の方式は入らない
    for sim in (auto, manual):
        run(sim, GAS, 300)
    assert (auto.car.gear, auto.shifts) == (2, 1) and (manual.car.gear, manual.shifts) == (1, 0)
    manual.step(pressing("shift_up"))
    assert (manual.car.gear, manual.shifts, manual.command.shift) == (2, 1, controls.SHIFT_UP)
    run(manual, GAS, 20)
    manual.step(pressing("shift_down"))  # 1速の上限の速さなので、断る
    assert (manual.car.gear, manual.shifts, manual.command.shift) == (2, 1, controls.SHIFT_NONE)
    run(manual, BRAKE, 40)
    assert manual.car.speed > 3.0
    manual.step(pressing("shift_down"))
    assert (manual.car.gear, manual.shifts, manual.command.shift) == (1, 2, controls.SHIFT_DOWN)
    # 置き直しても、コース中央へ戻しても、変速の方式は変わらない。ギアは、速さに合うもの（止まっていれば1速）。
    for sim in (auto, manual):
        place(sim, 100.0, 0.0, speed=30.0)
    assert manual.car.auto is False and manual.car.gear == auto.car.gear > 2
    manual.return_to_center()
    assert manual.car.auto is False and manual.car.gear == 1


def test_sim_with_the_automatic_the_shift_buttons_change_nothing_but_the_input_digest():
    # AT では、上げる、下げるを押しても、走りは1つも変わらない。
    plain, pressed = make(), make()
    for tick in range(600):
        gas, brake = int(tick < 420), int(tick >= 420)
        plain.step(InputFrame(throttle_digital=gas, brake_digital=brake))
        name = "shift_up" if tick % 14 < 7 else "shift_down"
        pressed.step(pressing(*([name] if tick % 7 == 0 else []), throttle_digital=gas, brake_digital=brake))
    first, second = plain.summary(), pressed.summary()
    assert first.pop("input_digest") != second.pop("input_digest") and first == second and first["shifts"] >= 2


def test_sim_with_the_manual_a_car_stopped_in_a_high_gear_is_brought_into_reverse():
    sim = make_manual()
    for _ in range(3):
        sim.step(pressing("shift_up"))
        run(sim, NEUTRAL, 20)
    assert sim.car.gear == 4 and (sim.shifts, sim.reverse_count) == (3, 0)
    run(sim, BRAKE, 150)
    assert sim.car.gear == vehicle.REVERSE and (sim.shifts, sim.reverse_count) == (7, 1) and sim.car.vx < -1.0  # 4 → 3 → 2 → 1 → R
    run(sim, GAS, 240)
    assert sim.car.gear == 1 and (sim.shifts, sim.reverse_count) == (8, 1) and sim.car.vx > 1.0


@pytest.mark.parametrize("options", [None, {}, {"assist": True}, (True,), "trigger"])
def test_sim_options_must_be_run_options(options):
    with pytest.raises(TypeError):
        Sim(0, game_data(), CAR_ID, TRACK_ID, options)


def test_sim_puts_the_car_on_the_start_position_at_rest():
    sim = make()
    x, z, heading = sim.track.start_pose()
    car = sim.car
    assert (car.x, car.z, car.heading, car.speed, car.gear) == (x, z, heading, 0.0, 1)
    assert (sim.s, sim.lateral, sim.surface, sim.mu) == (pytest.approx(60.0), pytest.approx(0.0, abs=1e-9), "asphalt", ASPHALT_MU)
    assert (sim.odometer, sim.top_speed, sim.shifts, sim.wall_hits, sim.reverse_count, sim.requery_count, sim.on_wall) == (0.0, 0.0, 0, 0, 0, 0, False)


@pytest.mark.parametrize("car_id, track_id, words", [
    ("no_such_car", TRACK_ID, ("no car", "'no_such_car'", "'cars'", "kazane")),
    (CAR_ID, "no_such_track", ("no track", "'no_such_track'", "'tracks'", "test_loop")),
    ("test_loop", "kazane", ("no car", "'test_loop'")),  # 車とコースの id を、取り違えた
])
def test_sim_an_id_that_is_not_in_the_data_stops_with_a_message_that_names_it(car_id, track_id, words):
    # 起動時に、分かる文で止まる（KeyError の、id だけの文にしない）。文は、無い id、表の名、表にある id を挙げる。
    with pytest.raises(ValueError) as caught:
        Sim(0, game_data(), car_id, track_id, OPTIONS)
    assert not isinstance(caught.value, KeyError)
    for word in words:
        assert word in str(caught.value), str(caught.value)


def test_sim_empty_data_stops_with_a_message_too():
    from cp_core.datadefs import TABLES, GameData

    empty = GameData({name: {} for name in TABLES}, (), None)
    with pytest.raises(ValueError, match="no car with id 'kazane'.*nothing"):
        Sim(0, empty, CAR_ID, TRACK_ID, OPTIONS)
    with pytest.raises(ValueError, match="no car"):
        Sim(0, GameData({}, (), None), CAR_ID, TRACK_ID, OPTIONS)  # 表そのものが無い


@pytest.mark.parametrize("data", [None, {}, {"cars": {}}, "data"])
def test_sim_data_must_be_the_loaded_data(data):
    with pytest.raises(TypeError):
        Sim(0, data, CAR_ID, TRACK_ID, OPTIONS)


@pytest.mark.parametrize("car_id, track_id", [(None, TRACK_ID), (CAR_ID, None), (1, TRACK_ID), (CAR_ID, ["test_loop"])])
def test_sim_ids_must_be_strings(car_id, track_id):
    with pytest.raises(TypeError):
        Sim(0, game_data(), car_id, track_id, OPTIONS)


def test_sim_reads_the_data_once_when_it_is_made_and_never_in_a_step(monkeypatch):
    # 読み込んだ定義は、引くたびに、奥まで複製される。世界は、作るときに1度だけ引く。
    data = data_files.load({}, None)
    asked = []
    entry = data.entry
    monkeypatch.setattr(data, "entry", lambda table, ident: asked.append((table, ident)) or entry(table, ident))
    sim = Sim(0, data, CAR_ID, TRACK_ID, OPTIONS)
    assert asked == [("cars", CAR_ID), ("tracks", TRACK_ID), ("assists", controls.DEFAULT_SET)]
    run(sim, GAS, 120)
    sim.summary()
    assert len(asked) == 3


def test_sim_two_worlds_share_the_track_table_but_not_the_car():
    a, b = make(), make()
    assert a.track is b.track  # コースの表は、書き換えられない。同じ中身の項目からは、同じ表
    assert a.car is not b.car and a.control is not b.control
    run(a, GAS, 60)
    assert b.summary() == START


# --- 1 tick ---
def test_sim_step_advances_exactly_one_tick():
    sim = make()
    for expected in range(1, 121):
        sim.step(NEUTRAL)
        assert sim.tick == expected
    assert sim.summary()["tick"] == 120


def test_sim_car_stays_put_without_any_input():
    sim = run(make(), NEUTRAL, 120)
    assert sim.summary() == {**START, "tick": 120, "input_digest": sim.input_digest}


def test_sim_summary_is_plain_json_data():
    sim = run(make(), GAS, 200)
    sim.step(LEFT)
    summary = sim.summary()
    assert json.loads(json.dumps(summary)) == summary
    assert all(type(value) in (int, str) for value in summary.values())


def test_sim_summary_is_a_copy_not_the_state():
    sim = make()
    summary = sim.summary()
    for name in summary:
        summary[name] = 999
    assert sim.tick == 0
    assert sim.summary() == START


def test_sim_two_worlds_with_the_same_steps_agree():
    a, b = make(), make()
    for index in range(600):
        frame = LEFT if index % 70 < 10 else NEUTRAL if index % 30 == 0 else GAS  # ペダルのキーは、踏み切るまでに0.28秒かかる
        a.step(frame)
        b.step(frame)
    assert a.summary() == b.summary()
    assert a.car.state() == b.car.state()  # 同じ環境の中では、小数も、最後の1ビットまで同じ
    assert a.summary()["odometer_mm"] > 50_000  # 走っている（止まったままの世界どうしを、比べていない）


# --- 入力フレームを受ける ---
def test_sim_step_needs_an_input_frame():
    sim = make()
    with pytest.raises(TypeError):
        sim.step()  # 引数は必須
    for bad in (None, {"steer_analog": 0.0}, (0, 0, 0, 0, 0, 0, 0, 0), "neutral", 0):
        with pytest.raises(TypeError):
            sim.step(bad)
    assert sim.summary() == START  # 受けなかった入力では、進まない


def test_sim_input_digest_folds_the_quantized_frame_of_every_tick():
    sim = make()
    digest = DIGEST_START
    for frame in (NEUTRAL, LEFT, LEFT, GAS, NEUTRAL):
        sim.step(frame)
        digest = fold(digest, quantize(frame))
        assert sim.input_digest == digest
    assert (sim.summary()["tick"], sim.summary()["input_digest"]) == (5, digest)
    assert digest == 3821819394  # 5 tick分を畳み込んだ値を、数字でも固定する


def test_sim_input_digest_changes_even_when_nothing_is_pressed():
    # 何も押していないtickも畳み込む。入力フレームが1 tick欠けたことを、拾えるように。
    a, b = make(), make()
    a.step(NEUTRAL)
    assert a.input_digest != DIGEST_START
    b.step(NEUTRAL)
    b.step(NEUTRAL)
    assert a.input_digest != b.input_digest


def test_sim_input_digest_depends_on_the_order_of_the_frames():
    a, b = make(), make()
    for frame in (LEFT, GAS, NEUTRAL):
        a.step(frame)
    for frame in (GAS, LEFT, NEUTRAL):
        b.step(frame)
    assert a.tick == b.tick and a.input_digest != b.input_digest


def test_sim_input_digest_sees_a_frame_that_arrives_one_tick_late():
    frames = [NEUTRAL, LEFT, GAS, NEUTRAL, NEUTRAL]
    on_time, late = make(), make()
    for frame in frames:
        on_time.step(frame)
    for frame in [NEUTRAL, *frames[:-1]]:
        late.step(frame)
    assert on_time.input_digest != late.input_digest


def test_sim_input_digest_is_a_32_bit_integer():
    sim = make()
    for _ in range(200):
        sim.step(LEFT)
        assert type(sim.input_digest) is int and 0 <= sim.input_digest < 2**32


# --- 種と、用途ごとの乱数の流れ ---
def test_sim_takes_a_seed_and_puts_it_and_the_stream_states_into_the_summary():
    assert make().seed == 0 and make(seed=7).seed == 7
    assert make(1).summary() == {**START, "seed": 1, "rng_ai": "3c07e3cc992538ed"}
    assert make(20261111).summary() == {**START, "seed": 20261111, "rng_ai": "3581644b167e57b5"}


def test_sim_summary_has_one_stream_state_per_registered_purpose():
    summary = make(3).summary()
    assert list(summary) == [*(name for name, _, _ in FIELDS), *(f"rng_{name}" for name in PURPOSES)]
    for name in PURPOSES:
        text = summary[f"rng_{name}"]
        # 16桁の16進の文字列（小文字）。64ビットの整数を、JavaScriptを通っても欠けない形にする。
        assert type(text) is str and len(text) == 16 and text == text.lower()
        assert int(text, 16) == RngSet(3).state()[name]


def test_sim_summary_stays_flat_integers_and_strings():
    # 要約は、整数と文字列だけの、入れ子の無い辞書（JSONにそのまま書ける）。走った後も、小数を入れない。
    for sim in (make(), make(2**63 + 12345), run(make(), GAS, 300), played(scripted.WALL, 330)):  # 終わりの1つは、後退の途中
        summary = sim.summary()
        assert all(type(key) is str for key in summary)
        assert all(type(value) in (int, str) for value in summary.values())
        assert json.loads(json.dumps(summary)) == summary


def test_sim_stream_state_in_the_summary_follows_the_stream():
    sim = make(7)
    assert sim.summary()["rng_ai"] == "7da0ebdcb37404f3"
    sim.rng.stream("ai").next_u64()  # 流れを1回引くと、要約が変わる
    assert sim.summary()["rng_ai"] == "1bd8659632be8108"


def test_sim_steps_do_not_draw_from_the_streams_yet():
    # いまは、乱数を引く所が無い（AIを作る段3から）。入力を流しても、流れの状態は動かない。
    sim = make(7)
    for frame in (NEUTRAL, LEFT, GAS) * 40:
        sim.step(frame)
    assert sim.summary()["rng_ai"] == make(7).summary()["rng_ai"]


def test_sim_worlds_with_different_seeds_differ_only_in_the_seed_and_the_streams():
    a, b = make(1), make(2)
    for frame in (LEFT, GAS, NEUTRAL) * 30:
        a.step(frame)
        b.step(frame)
    assert a.summary() != b.summary()
    assert {key for key in a.summary() if a.summary()[key] != b.summary()[key]} == {"seed", "rng_ai"}


@pytest.mark.parametrize("seed", [1.0, True, "1", None])
def test_sim_seed_must_be_an_integer(seed):
    with pytest.raises(TypeError):
        Sim(seed, game_data(), CAR_ID, TRACK_ID, OPTIONS)


# --- 要約の項目（名、倍率、比べ方） ---
def test_sim_summary_field_table_is_the_one_the_request_fixed():
    assert world.SUMMARY_FIELDS == FIELDS
    assert (world.COMPARE_EXACT, world.COMPARE_NEAR, world.COMPARE_WRAP) == ("exact", "near", "wrap")
    assert (world.MM, world.E5, world.E3) == (1000, 100000, 1000)
    names = [name for name, _, _ in FIELDS]
    assert len(set(names)) == len(names) == 29


def test_sim_summary_compare_names_every_field_of_the_summary_and_the_streams_are_exact():
    rules = world.summary_compare()
    assert set(rules) == set(make().summary())  # 比べ方の表と、要約の項目が、同じ集まり
    assert {name: kind for name, _, kind in FIELDS}.items() <= rules.items()
    assert all(rules[f"rng_{name}"] == "exact" for name in PURPOSES)
    # 回数と、名と、ギアと、路面は、完全一致（許容差つきにすると、変速の回数が1違っても通る）。
    exact = {name for name, kind in rules.items() if kind == "exact"}
    assert {"tick", "input_digest", "seed", "car", "track", "gear", "surface", "shifts", "wall_hits", "reverse_count", "requery_count", "laps", "gate"} <= exact
    assert {name for name, kind in rules.items() if kind == "wrap"} == {"heading_e5", "s_mm"}


def test_sim_summary_periods_are_one_turn_and_one_lap():
    sim = make()
    assert sim.summary_periods() == {"heading_e5": 628319, "s_mm": round(sim.track.length * 1000)}
    assert world.HEADING_TURN_E5 == round(2.0 * math.pi * 100000) == 628319
    assert set(sim.summary_periods()) == {name for name, kind in world.summary_compare().items() if kind == "wrap"}


def test_sim_summary_quantizes_the_car_state_by_rounding_value_times_scale():
    sim = played(scripted.DRIVE, 800)  # コーナーの中。舵、ヨーレート、横の速度が、0でない
    car, summary = sim.car, sim.summary()
    raw = {
        "x_mm": car.x, "z_mm": car.z, "vx_mm_s": car.wvx, "vz_mm_s": car.wvz, "heading_e5": car.heading, "yaw_rate_e5": car.yaw_rate,
        "steer_e5": car.steer, "rpm": car.rpm, "s_mm": sim.s, "lateral_mm": sim.lateral, "odometer_mm": sim.odometer, "top_speed_mm_s": sim.top_speed,
        "progress_mm": sim.laps.progress, "boost_e3": car.boost,
    }
    scales = {name: scale for name, scale, _ in FIELDS if scale}
    assert set(raw) == set(scales)
    for name, value in raw.items():
        assert summary[name] == round(value * scales[name]) and type(summary[name]) is int, name
        assert value != 0.0 and value * scales[name] != summary[name], name  # 元は、端数のある小数（丸めていることを、見ている）
    assert (summary["gear"], summary["surface"], summary["car"], summary["track"]) == (car.gear, sim.surface, CAR_ID, TRACK_ID)
    assert -314160 <= summary["heading_e5"] <= 314160  # 向きは、−π〜π に折り返した値


# --- 走る ---
def test_sim_full_throttle_moves_the_car_down_the_straight_and_the_distance_grows():
    sim = make()
    seen = []
    for _ in range(240):
        sim.step(GAS)
        seen.append((sim.odometer, sim.s, sim.car.x))
    assert all(later[0] >= earlier[0] for earlier, later in zip(seen, seen[1:]))  # 走った距離は、減らない
    assert seen[-1][0] == pytest.approx(seen[-1][1] - 60.0, abs=1e-6) == pytest.approx(seen[-1][2] - 60.0, abs=0.05)  # 直線では、進んだ分
    assert seen[-1][0] > 30.0 and sim.top_speed > 15.0 and sim.shifts >= 1 and sim.car.gear >= 2
    assert sim.top_speed == max(sim.top_speed, sim.car.speed) and (sim.wall_hits, sim.reverse_count, sim.requery_count) == (0, 0, 0)


def test_sim_drive_script_accelerates_shifts_brakes_and_turns_into_the_first_corner():
    sim = played(scripted.DRIVE, 900)
    summary = sim.summary()
    assert summary["odometer_mm"] > 265_000 and summary["top_speed_mm_s"] > 25_000  # 約281 m、時速約96 km
    assert summary["shifts"] == 3 and summary["gear"] == 2  # 1速 → 2速 → 3速 と上げて、コーナーの手前で、2速へ下げた
    assert sim.car.speed < 0.8 * sim.top_speed  # コーナーの手前で、落としている（終わりの所は、半円の出口の近くで、もう踏み始めている）
    assert (summary["surface"], summary["wall_hits"], summary["reverse_count"], summary["requery_count"]) == ("asphalt", 0, 0, 0)
    assert abs(sim.lateral - driver.ideal_of(sim).offset_at(sim.s)) < 2.0  # 理想ラインの近くを、回っている（スピンしていない）
    assert summary["heading_e5"] > 200_000  # 半円の中で、向きが、115度より大きく変わっている
    assert summary["s_mm"] == pytest.approx(60_000 + summary["odometer_mm"], abs=2)


def test_sim_wall_script_hits_the_wall_backs_up_and_drives_forwards_again():
    sim, script = scripted.world_of(scripted.WALL), scripted.script_of(scripted.WALL)[1]
    gears, surfaces, on_wall, laterals = set(), set(), 0, []
    for tick in range(script.total_ticks):
        sim.step(script.frame_at(tick))
        gears.add(sim.car.gear)
        surfaces.add(sim.surface)
        on_wall += sim.on_wall
        laterals.append(sim.lateral)
    summary = sim.summary()
    assert (summary["wall_hits"], summary["reverse_count"]) == (1, 1)
    assert vehicle.REVERSE in gears and surfaces == {"asphalt", "grass"} and on_wall >= 1
    assert max(laterals) == pytest.approx(WALL_M - sim.spec.half_length, abs=0.05)  # 左の壁へ、正面から（車体の前の端が、壁に着く）
    assert summary["gear"] == 1 and summary["vz_mm_s"] > 1000  # 最後は、前進のギアで、壁のほうへ進んでいる（壁には、まだ着いていない）
    assert summary["shifts"] == 2 and summary["requery_count"] == 0  # 後退へ入る、前進へ戻る


# --- 路面と傾き。輪ごとに引いて、前のtickの照会の値を、車両モデルへ渡す ---
# 実物の (mu, bump, roll_extra, roll_fast)
SURFACE_VALUES = {"asphalt": (1.0, 0.0, 0.0, 0.0), "kerb": (0.92, 0.5, 0.0, 0.0), "grass": (0.55, 0.3, 0.03, 0.12), "gravel": (0.45, 0.5, 0.1, 0.7)}
WHEEL_PLACES = ((1, 1), (1, -1), (-1, 1), (-1, -1))  # 輪の並び（vehicle.WHEELS）の、前後（前が1）と左右（左が1）


def wheel_names(sim: Sim, hint=None) -> tuple:
    """4輪の所の路面の種類を、輪の位置を1つずつ照会して、引き直したもの（世界の近似を使わない、正しい答え）。hint は、前回の区間（渡すと速い）。"""
    car, spec = sim.car, sim.spec
    c, s = math.cos(car.heading), math.sin(car.heading)
    names = []
    for front, left in WHEEL_PLACES:
        ahead, side = (spec.cg_to_front if front > 0 else -spec.cg_to_rear), 0.5 * spec.track * left
        names.append(sim.track.query(car.x + ahead * c - side * s, car.z + ahead * s + side * c, hint).surface)
    return tuple(names)


def ground_of(names, speed: float) -> tuple:
    """4輪の路面の種類と、速さから、世界が車両モデルへ渡すはずの (摩擦係数の平均, 輪ごとの摩擦係数, 輪ごとの荒れ, 抵抗の平均)。

    抵抗は、止まりかけの値から、毎秒25 mでの値まで、速さに比例して増え、その上は変わらない。
    """
    rows = [SURFACE_VALUES[name] for name in names]
    drag = sum(row[2] + (row[3] - row[2]) * min(speed, 25.0) / 25.0 for row in rows) / 4.0
    return (pytest.approx(sum(row[0] for row in rows) / 4.0), tuple(row[0] for row in rows), tuple(row[1] for row in rows), pytest.approx(drag))


def test_sim_surface_grip_follows_the_surface_one_tick_later(monkeypatch):
    # 舗装の上から、左の芝へ出て行く。車両モデルへ渡す、輪ごとの路面の値と、その平均は、前のtickの照会から出したもの。前の2輪が、先に芝へ入る。
    given = []
    car_step = vehicle.Car.step

    def recording_step(car, steer, throttle, brake, mu, **ground):
        assert set(ground) == {"wheel_mu", "wheel_bump", "roll_extra", "slope_long", "slope_lat", "rear_brake_scale", "coast"}  # 空気抵抗の倍率は、まだ渡さない（既定の1）
        given.append((mu, ground["wheel_mu"], ground["wheel_bump"], ground["roll_extra"]))
        car_step(car, steer, throttle, brake, mu, **ground)

    monkeypatch.setattr(vehicle.Car, "step", recording_step)
    sim = make()
    place(sim, 100.0, 4.0, turn=math.pi / 2.0, speed=8.0)  # 中心線の左4 m。左（芝のほう）を向いて、毎秒8 m
    assert (sim.surface, sim.mu, sim.wheel_surfaces) == ("asphalt", ASPHALT_MU, ("asphalt",) * 4)
    wheels, surfaces, speeds = [("asphalt",) * 4], [], [sim.car.speed]
    for _ in range(40):
        sim.step(NEUTRAL)
        assert sim.wheel_surfaces == wheel_names(sim)
        wheels.append(sim.wheel_surfaces)
        surfaces.append(sim.surface)
        speeds.append(sim.car.speed)
    # tick n の車両モデルは、tick n−1 の終わりの路面の値を受ける（始まりは、置いた所の照会。芝へ入ったtickは、まだ舗装の値）。
    assert given == [ground_of(names, speed) for names, speed in zip(wheels[:-1], speeds)]
    front, rear = wheels.index(("grass", "grass", "asphalt", "asphalt")), wheels.index(("grass",) * 4)
    assert 3 < front < 1 + surfaces.index("grass") < rear < 35 and set(wheels[rear:]) == {("grass",) * 4}  # 前の2輪、車の中心、後ろの2輪の順
    assert given[front - 1][0] == ASPHALT_MU and given[front][0] == pytest.approx(0.5 * (ASPHALT_MU + GRASS_MU)) and given[rear][0] == GRASS_MU
    assert sim.mu == GRASS_MU == sim.track.surface("grass").mu  # 4輪とも同じ路面なら、平均は、ちょうどその値


def test_sim_the_drag_of_the_ground_grows_with_speed_up_to_ninety_kmh():
    # 止まりかけは弱く（グラベルから出られる）、速いほど強く、時速90 km（毎秒25 m）で、いっぱい。舗装と縁石には、いつも無い。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    kerb, grass, _ = sim.track.side_at(280.0, "L")  # T1の外側
    for lateral, name, drags in ((grass + 3.0, "gravel", (0.1, 0.4, 0.7, 0.7)), (0.0, "asphalt", (0.0,) * 4)):
        for speed, want in zip((0.0, 12.5, 25.0, 50.0), drags):
            place(sim, 280.0, lateral, speed=speed)
            assert (sim.surface, sim.roll_extra) == (name, pytest.approx(want)), (name, speed)


def test_sim_wheels_on_the_two_sides_of_an_edge_get_their_own_surface():
    # 左の輪だけが芝に乗る。左右を取り違えない（コースの向きと、逆の向きの両方）。右の路肩でも同じ。
    sim = make()
    for lateral, turn, want in (
        (6.0, 0.0, ("grass", "asphalt", "grass", "asphalt")), (6.0, math.pi, ("asphalt", "grass", "asphalt", "grass")),
        (-6.0, 0.0, ("asphalt", "grass", "asphalt", "grass")), (6.0, -math.pi / 2.0, ("asphalt", "asphalt", "grass", "grass")),
    ):
        place(sim, 100.0, lateral, turn=turn)
        assert sim.wheel_surfaces == want == wheel_names(sim), (lateral, turn)
        assert (sim.mu, sim.wheel_mu, sim.wheel_bump, sim.roll_extra) == ground_of(want, 0.0)
    # 左の輪だけを芝に乗せて、ブレーキを踏む。右の輪のほうが強く止まり、車の向きは、右（負）へ回る。アシストOFF（ONは、芝の輪に合わせて
    # ブレーキを絞るので、左右の差が小さく、ほとんど回らない。その線は tests/test_control_scenes.py）。
    sim = Sim(0, game_data(), CAR_ID, TRACK_ID, input_reference.tool_options(assist=False))
    place(sim, 100.0, 6.0, speed=20.0)
    run(sim, BRAKE, 20)
    assert sim.car.yaw_rate < -0.02


def test_sim_wheel_surfaces_looked_up_at_the_centre_are_almost_always_right():
    # 割り切り（輪の所の路面を、車の中心の、コースに沿った距離で引く）の誤差。アカネ・ショートの、壁の内の全部で、輪を1つずつ照会した答えと違う割合。
    # 設計の線は2%。細かく測った値（s は1 m、横は0.25 m、向きは5つ）は、4台で0.3〜0.5%。ここは、間を粗くした（s は5 m、横は0.5 m、向きは3つ）。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    course, car = sim.track, sim.car
    wheels = wrong = off_the_asphalt = 0
    for index in range(int(course.length / 5.0)):
        s = index * 5.0
        left, right = course.side_at(s, "L")[2], course.side_at(s, "R")[2]
        for step in range(-int(right / 0.5), int(left / 0.5) + 1):
            car.x, car.z, along = course.pose_at(s, step * 0.5)
            query = course.query(car.x, car.z, int(s / course.ds))
            for turn in (0.0, 0.3, -1.0):
                car.heading = along + turn
                sim._take_ground(query)
                real = wheel_names(sim, query.index)
                wheels += 4
                wrong += sum(a != b for a, b in zip(sim.wheel_surfaces, real))
                off_the_asphalt += sum(name != "asphalt" for name in real)
    assert wheels > 100_000 and off_the_asphalt > 0.2 * wheels and wrong > 0  # 舗装の中だけを見ていない。近似の食い違いも、測れている
    assert wrong / wheels <= 0.02, wrong / wheels


def test_sim_slopes_and_height_of_the_ground_come_from_the_lookup():
    # アカネ・ショート。バンクが2度（左が高い）の、T1の円弧の中。コースの向きに置くと、左が高い。逆向きなら右が、右向きなら後ろが高い。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    bank = math.tan(math.radians(2.0))
    for turn, long, lat in ((0.0, 0.0, bank), (math.pi, 0.0, -bank), (math.pi / 2.0, bank, 0.0), (-math.pi / 2.0, -bank, 0.0)):
        place(sim, 200.0, 0.0, turn=turn)
        query = sim.track.query(sim.car.x, sim.car.z)
        assert (sim.slope_long, sim.slope_lat) == sim.track.slopes(query, sim.car.heading) == (pytest.approx(long, abs=0.007), pytest.approx(lat, abs=0.007))
        assert (sim.pitch, sim.roll) == (math.atan(sim.slope_long), math.atan(sim.slope_lat))
        assert sim.height == query.height == pytest.approx(sim.track.height_at(200.0), abs=1e-6)
    # 仮の周回路は平ら。
    flat = make()
    assert (flat.slope_long, flat.slope_lat, flat.pitch, flat.roll, flat.height) == (0.0, 0.0, 0.0, 0.0, 0.0)


def test_sim_a_car_let_go_on_a_bank_stays_and_one_on_a_steep_part_of_the_road_rolls_down():
    # 止めて置いて、ペダルを離す。バンク2度の円弧の中と、約9%の登りのグラベル（T4の手前。路面の抵抗のほうが大きい）では、動かない。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    for s, lateral, turn in ((200.0, -3.0, 0.4), (584.0, 10.8, 0.0)):
        place(sim, s, lateral, turn=turn)
        where = (sim.car.x, sim.car.z, sim.car.heading)
        run(sim, NEUTRAL, 300)
        assert (sim.car.x, sim.car.z, sim.car.heading) == where and sim.car.speed == 0.0, s
    # T7の出口は、バンクが短い区間で変わり、舗装の端で、斜めに向けて置くと、傾きが6%を超える。そこでは、転がり出す（割り切り。設計の
    # 「仮の値と割り切り」）。世界の傾きが、車に届いていることの確かめでもある。
    place(sim, 1240.0, -5.0, turn=0.8)
    assert sim.wheel_surfaces[1] == "asphalt" and sim.slope_long < -0.06
    run(sim, NEUTRAL, 60)
    assert sim.car.vx > 0.1


def test_sim_slopes_reach_the_car_one_tick_later_with_the_right_sign_and_side(monkeypatch):
    # バンクが2度の円弧の中を、斜めに走る。車両モデルが受ける前後と左右の傾きは、前のtickの終わりに、世界が持っていた値（符号も、左右も、そのまま）。
    given = []
    car_step = vehicle.Car.step

    def recording_step(car, *args, **ground):
        given.append((ground["slope_long"], ground["slope_lat"]))
        car_step(car, *args, **ground)

    monkeypatch.setattr(vehicle.Car, "step", recording_step)
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    place(sim, 200.0, 0.0, turn=0.5, speed=15.0)
    held = [(sim.slope_long, sim.slope_lat)]
    for _ in range(20):
        sim.step(NEUTRAL)
        held.append((sim.slope_long, sim.slope_lat))
    assert given == held[:-1] and len(set(held)) > 10
    assert all(long > 0.01 and lat > 0.02 for long, lat in given)  # 左が高いバンクで、左を向いているので、どちらも正。大きさも違う（取り違えない）


def test_sim_slopes_are_cut_to_the_range_the_car_takes_and_the_angles_are_not(monkeypatch):
    monkeypatch.setattr(track.Track, "slopes", lambda self, query, heading: (0.8, -3.0))
    sim = make()
    assert (sim.slope_long, sim.slope_lat) == (vehicle.SLOPE_MAX, -vehicle.SLOPE_MAX) and (sim.pitch, sim.roll) == (math.atan(0.8), math.atan(-3.0))
    run(sim, NEUTRAL, 3)  # 範囲の外として、例外にならない


def test_sim_car_stops_later_on_the_grass_than_on_the_asphalt():
    def stopping_distance(lateral: float) -> float:
        sim = make()
        place(sim, 20.0, lateral, speed=15.0)
        start = sim.car.x
        for _ in range(240):
            sim.step(BRAKE)
            if sim.car.speed == 0.0:  # 止まった所まで（押し続けると、0.5秒後に、後退へ入る）
                break
        assert sim.car.speed == 0.0 and sim.car.gear == 1
        return sim.car.x - start

    on_asphalt, on_grass = stopping_distance(0.0), stopping_distance(10.0)
    assert on_grass > 1.5 * on_asphalt > 10.0


def test_sim_controls_get_the_surface_grip_too(monkeypatch):
    seen = []
    step = controls.step

    def recording(params, state, frame, car, spec, surface_mu, steer_scale):
        seen.append((params, state, car, spec, car.speed, surface_mu))
        return step(params, state, frame, car, spec, surface_mu, steer_scale)

    monkeypatch.setattr(controls, "step", recording)
    sim = make()
    place(sim, 20.0, 10.0, speed=12.0)  # 芝の上
    sim.step(GAS)
    assert seen == [(sim.control_params, sim.control, sim.car, sim.spec, 12.0, GRASS_MU)]
    # 左の輪だけが芝なら、4輪の平均（車の中心の所の路面の値ではない）。
    place(sim, 20.0, 5.9, speed=12.0)
    assert sim.surface == "asphalt"
    sim.step(GAS)
    assert seen[1][-1] == pytest.approx(0.5 * (ASPHALT_MU + GRASS_MU))


def test_sim_gives_the_whole_command_to_the_car_and_keeps_the_last_one(monkeypatch):
    # 後輪ブレーキの倍率も、車へ渡す（渡し忘れると、アシストが絞ったつもりで、後輪が効いたまま、旋回中のブレーキで巻き込む）。
    # 惰行の上乗せの割合も、同じ（違う値を渡すと、ブレーキ中も、曲がり込みでも、エンジンブレーキが強いまま）。
    given = []
    car_step = vehicle.Car.step

    def recording_step(car, steer, throttle, brake, mu, **ground):
        given.append((steer, throttle, brake, ground["rear_brake_scale"], ground["coast"]))
        car_step(car, steer, throttle, brake, mu, **ground)

    monkeypatch.setattr(vehicle.Car, "step", recording_step)
    sim = make()
    assert sim.command is controls.IDLE
    place(sim, 40.0, -5.0, speed=30.0)
    commands = []
    for index in range(100):
        sim.step(InputFrame(steer_analog=1.0) if index < 20 else InputFrame(steer_analog=1.0, brake_analog=1.0))
        commands.append(sim.command)
    assert given == [command[:5] for command in commands]
    assert {0.0, 1.0} < {command.coast for command in commands}  # 惰行の始め（1）、曲がり込みで消える途中、ブレーキ（0）を、全部通っている
    assert min(command.rear_brake for command in commands) < 0.8 and any(command.abs_active for command in commands)  # 後輪が横に使われて、倍率が下がった
    place(sim, 40.0, 0.0)
    assert sim.command is controls.IDLE  # 車を置き直すと、何もしない指令に戻る


# --- 壁 ---
def test_sim_wall_stops_the_car_and_counts_the_hit_once():
    sim = make()
    place(sim, 100.0, 6.0, turn=math.pi / 2.0, speed=10.0)  # 左の壁へ、正面から、毎秒10 m
    half_length = sim.spec.half_length
    hits = []
    for _ in range(120):
        sim.step(NEUTRAL)
        hits.append(sim.wall_hits)
        assert sim.lateral + half_length <= WALL_M + 1e-6  # 壁の外へ、出ない
    assert hits[0] == 0 and hits[-1] == 1  # 当たり始めを、1回
    # 壁へ向かう速さは、無くなった（弱く跳ね返って、ゆっくり離れていく）。壁を、突き抜けていない。
    assert sim.car.wvz <= 0.0 and sim.car.speed < 2.0 and WALL_M - half_length - 4.0 < sim.lateral < WALL_M - half_length
    assert sim.summary()["surface"] == "grass"


def test_sim_impact_is_the_speed_into_the_wall_only_on_the_tick_of_the_hit():
    # 音が読む、当たり始めの速さ。当たった回数を数えるtickだけ、壁へ向かう速さ（m/s）。押し付けている間も、離れている間も、0。要約には入れない。
    sim = make()
    place(sim, 100.0, 6.0, turn=math.pi / 2.0, speed=10.0)
    assert sim.impact == 0.0
    rows = []
    for _ in range(400):
        before, speed = sim.wall_hits, sim.car.speed
        sim.step(GAS)
        rows.append((sim.wall_hits > before, sim.impact, speed, sim.on_wall))
    hits = [row for row in rows if row[0]]
    assert hits and all(impact == 0.0 for hit, impact, _, _ in rows if not hit)
    assert sum(on_wall for *_, on_wall in rows) > len(hits) + 100  # 押し付けている間がある（場面が、ぬるくなっていない）
    first = hits[0]
    assert first[1] == pytest.approx(first[2], abs=0.5) and first[1] > 9.0  # 正面からなので、ほぼ、その時の速さ
    assert "impact" not in sim.summary()


def test_sim_impact_is_cleared_when_the_car_is_put_back():
    sim = make()
    place(sim, 100.0, 9.0, turn=math.pi / 2.0, speed=10.0)
    while sim.impact == 0.0:
        assert sim.tick < 100
        sim.step(NEUTRAL)
    sim.return_to_center()
    assert sim.impact == 0.0


def test_sim_car_pressed_against_the_wall_does_not_count_a_hit_on_every_tick():
    sim = make()
    place(sim, 100.0, 9.0, turn=math.pi / 2.0, speed=5.0)
    contact = 0
    for _ in range(400):
        sim.step(GAS)  # アクセルを踏んだまま、壁に押し付ける
        contact += sim.on_wall
    assert contact > 200  # 大半のtickで、壁に当たっている
    assert 1 <= sim.wall_hits <= 8  # 数えるのは、当たり始めだけ（跳ね返って離れた後の、当たり直しを含む）
    settled = sim.wall_hits
    run(sim, GAS, 200)
    assert sim.wall_hits == settled and sim.on_wall  # 押し付けられている間は、増えない
    assert sim.lateral + sim.spec.half_length <= WALL_M + 1e-6


def test_sim_summary_position_is_the_one_after_the_wall_pushed_the_car_back():
    sim = make()
    place(sim, 100.0, 9.0, turn=math.pi / 2.0, speed=20.0)
    for _ in range(120):  # 上限つきで回す（壁の押し戻しが当たりを返さない崩れで、終わらないテストにしない）
        if sim.on_wall:
            break
        sim.step(NEUTRAL)
    assert sim.on_wall
    # 壁に当たったtick。要約の横のずれと、コースに沿った距離は、押し戻した後の位置の値（車の位置を、照会し直した値と同じ）。
    again = sim.track.query(sim.car.x, sim.car.z)
    assert (sim.s, sim.lateral) == (pytest.approx(again.s, abs=1e-9), pytest.approx(again.lateral, abs=1e-9))
    assert sim.lateral + sim.spec.half_length == pytest.approx(WALL_M, abs=1e-6) and sim.requery_count == 0


# --- 走った距離 ---
def test_sim_distance_does_not_shrink_when_the_car_backs_up():
    sim = make()
    run(sim, GAS, 120)
    run(sim, BRAKE, 200)  # 止まって、後退へ入り、後ろへ進む
    assert sim.car.gear == vehicle.REVERSE and sim.reverse_count == 1
    before, s_before = sim.odometer, sim.s
    run(sim, BRAKE, 120)
    assert sim.s < s_before - 3.0  # 後ろへ動いた
    assert sim.odometer == before  # 後ろへ動いた分は、引かない（足しもしない）


def test_sim_distance_keeps_growing_across_the_lap_boundary():
    sim = make()
    length = sim.track.length
    place(sim, length - 6.0, 0.0, speed=20.0)
    run(sim, GAS, 60)
    assert 10.0 < sim.s < 30.0  # コースに沿った距離は、1周で0へ戻る
    assert sim.odometer == pytest.approx(sim.s + 6.0, abs=1e-6)  # 走った距離は、戻らない


def test_sim_distance_ignores_a_jump_no_car_can_make():
    assert world.ODOMETER_MAX_STEP_M == 40.0
    sim = make()
    run(sim, GAS, 60)
    before = sim.odometer
    x, z, heading = sim.track.pose_at(sim.s + 45.0)
    sim.car.reset(x, z, heading, 10.0)  # 置き直す口を通さずに、車を、45 m先へ動かす
    sim.step(NEUTRAL)
    assert sim.odometer == before and sim.requery_count == 1  # 走った距離には足さない。照会は、取り直した


# --- 置き直す口（テストと道具用） ---
def test_sim_place_car_moves_the_car_and_looks_the_position_up_afresh():
    sim = make()
    run(sim, GAS, 100)
    tick, digest, odometer, top_speed, shifts = sim.tick, sim.input_digest, sim.odometer, sim.top_speed, sim.shifts
    x, z, heading = sim.track.pose_at(400.0, -9.0)  # 向かい側の直線の、右の芝
    sim.place_car(x, z, heading, 12.0)
    assert (sim.car.x, sim.car.z, sim.car.heading, sim.car.speed) == (x, z, heading, 12.0)
    assert (sim.s, sim.lateral, sim.surface, sim.mu) == (pytest.approx(400.0), pytest.approx(-9.0), "grass", GRASS_MU)
    assert (sim.control.steer, sim.control.brake_hold_ticks, sim.on_wall) == (0.0, 0, False)
    # tick、入力の要約値、走行の数えは、変えない。置き直した分は、走った距離に入らず、取り直しにも数えない。
    assert (sim.tick, sim.input_digest, sim.odometer, sim.top_speed, sim.shifts, sim.requery_count) == (tick, digest, odometer, top_speed, shifts, 0)
    sim.step(NEUTRAL)
    assert sim.requery_count == 0 and 0.0 < sim.odometer - odometer < 1.0  # 次のtickは、置いた所から、ふつうに進む


@pytest.mark.parametrize("put_back", [lambda sim: sim.place_car(100.0, 0.0, 0.0, 12.0), lambda sim: sim.return_to_center()], ids=["place_car", "return_to_center"])
def test_sim_putting_the_car_back_starts_the_controls_over(put_back):
    # 前の場所の、絞った上限、緩和の強さ、踏んでいる量、キーの扱いなどを、置き直した先へ持ち込まない。項目は、全部見る（足した項目も、ここで見える）。
    sim, fresh = make(), controls.ControlState()
    run(sim, GAS, 30)
    for name in controls.ControlState.__slots__:
        start = getattr(fresh, name)
        setattr(sim.control, name, True if type(start) is bool else start + type(start)(3))
        assert getattr(sim.control, name) != start, name  # 0（上限は1）でない値を、入れた
    sim.command = controls.IDLE._replace(steer=0.1, throttle=0.5, rear_brake=0.2, abs_active=True, tcs_active=True, counter=True)
    put_back(sim)
    assert {name: getattr(sim.control, name) for name in controls.ControlState.__slots__} == {name: getattr(fresh, name) for name in controls.ControlState.__slots__}
    assert sim.command == controls.IDLE


def test_sim_on_the_real_course_starts_in_the_first_grid_slot_and_takes_the_grip_of_every_surface():
    # アカネ・ショート。スタートの枠0（ラインの6 m手前の左）から走り出せる。4種類の路面の、摩擦係数を、輪ごとに受ける。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    course = sim.track
    assert (sim.s, sim.lateral, sim.surface, sim.mu) == (pytest.approx(course.length - 6.0, abs=1e-3), pytest.approx(2.6, abs=1e-3), "asphalt", ASPHALT_MU)
    run(sim, GAS, 180)
    assert 5.0 < sim.s < 60.0 and sim.requery_count == 0 and sim.wall_hits == 0  # ライン（表の頭）を越えて、進んだ
    half, (kerb, grass, _) = course.query(*course.pose_at(280.0)[:2]).half_left, course.side_at(280.0, "L")  # T1の外側
    # 帯の幅は、縁石が1 m、芝が1.5 m で、左右の輪の間（1.42 m）と同じくらい。車の中心が縁石の中央なら、左の輪は芝、右の輪は舗装に乗る。
    for lateral, name, left, right in ((half + 0.5, "kerb", "grass", "asphalt"), (kerb + 0.7, "grass", "grass", "kerb"), (grass + 3.0, "gravel", "gravel", "gravel")):
        place(sim, 280.0, lateral)
        for _ in range(2):  # 置いた直後も、1 tick 進めた後も
            assert (sim.surface, sim.wheel_surfaces) == (name, (left, right, left, right)) and sim.wheel_surfaces == wheel_names(sim)
            assert (sim.mu, sim.wheel_mu, sim.wheel_bump, sim.roll_extra) == ground_of(sim.wheel_surfaces, sim.car.speed)
            sim.step(NEUTRAL)
    assert {name: tuple(course.surface(name))[1:] for name in track.SURFACES} == {name: (mu, extra, fast, bump) for name, (mu, bump, extra, fast) in SURFACE_VALUES.items()}


# --- 周回（周回判定の決まりそのものは tests/test_race.py） ---
def test_sim_updates_the_lap_counter_at_the_end_of_every_tick():
    sim = make()
    assert type(sim.laps) is race.LapCounter and sim.lap_events == () and sim.laps.progress == pytest.approx(-6.0, abs=1e-6)
    seen = []
    for tick in range(1, 901):
        sim.step(scripted.script_of(scripted.DRIVE)[1].frame_at(tick - 1))
        seen += sim.lap_events
        assert sim.laps.progress == pytest.approx(sim.s - sim.track.line_s, abs=1e-6)  # このtickの照会の答え（1 tick遅れない）
        assert all((tick - 1) / 60.0 < event.time_s <= tick / 60.0 for event in sim.lap_events)
    assert [(event.kind, event.number) for event in seen] == [("start", 0), ("gate", 1)]  # ラインと、最初の通過点（s = 250）を越えた
    summary = sim.summary()
    assert (summary["laps"], summary["gate"], summary["last_lap_ms"], summary["best_lap_ms"]) == (0, 2, 0, 0)
    assert summary["progress_mm"] == summary["odometer_mm"] - 6000  # 前へだけ走ったので、走った距離と同じだけ進んだ


def test_sim_progress_shrinks_when_the_car_backs_up_and_the_distance_driven_does_not():
    # 前へ少し進んでから、ブレーキのまま止まって、後退に入り、コースに沿って下がる。
    sim = run(make(), GAS, 60)
    ahead = sim.odometer
    run(sim, BRAKE, 240)
    assert sim.reverse_count == 1 and sim.car.vx < -1.0 and sim.odometer >= ahead > 1.0
    assert sim.laps.progress < sim.odometer - 6.0 - 0.5
    assert sim.laps.progress == pytest.approx(sim.s - 66.0, abs=1e-6)


def carried(sim: Sim, start: float, laps: float, speed: float = 60.0) -> list:
    """車を、進行距離 start の所から、中心線の上を、前へ laps 周ぶん運ぶ（毎tick置き直す。速さは、周回の数えだけに効く）。返すのは、出来事の並び。"""
    events, place_m = [], start
    while place_m < start + laps * sim.track.length:
        x, z, heading = sim.track.pose_at(sim.track.line_s + place_m)
        sim.place_car(x, z, heading, speed)
        sim.step(NEUTRAL)
        events += sim.lap_events
        place_m += speed / 60.0
    return events


@pytest.mark.parametrize("track_id", ["test_loop", "akane_short"])
def test_sim_counts_a_lap_of_the_car_and_puts_it_into_the_summary(track_id):
    sim = Sim(0, game_data(), CAR_ID, track_id, OPTIONS)
    events = carried(sim, -6.0, 2.05)
    assert [event.kind for event in events] == ["start", *["gate", "gate", "gate", "lap"] * 2]
    summary = sim.summary()
    lap_ms = 1000.0 * sim.track.length / 60.0  # 毎秒60 m
    assert summary["laps"] == 2 and summary["gate"] == 1 and summary["last_lap_ms"] == sim.laps.last_ms == pytest.approx(lap_ms, abs=2.0)
    assert summary["best_lap_ms"] == min(ms for ms, _ in sim.laps.history) and all(type(summary[name]) is int for name in ("last_lap_ms", "best_lap_ms", "progress_mm"))


def test_sim_placing_the_car_far_away_goes_back_to_waiting_for_the_line():
    sim = make()
    run(sim, GAS, 240)
    assert sim.laps.gate == 1
    place(sim, 400.0, 0.0)
    sim.step(NEUTRAL)
    assert [event.kind for event in sim.lap_events] == ["resync"] and sim.laps.gate == 0 and sim.laps.laps == 0
    sim.step(NEUTRAL)
    assert sim.lap_events == ()  # 直近のtickの分だけ


# --- コース中央へ戻す ---
def test_sim_return_to_center_puts_the_car_at_rest_on_the_centre_line_and_voids_the_lap():
    sim = make()
    run(sim, GAS, 300)
    assert sim.laps.gate == 1 and sim.car.speed > 10.0
    place(sim, sim.s, 12.5, turn=1.5, speed=0.0)  # 左の壁へ向いて、はまった
    run(sim, GAS, 60)
    assert sim.on_wall and abs(sim.lateral) > 10.0
    s, odometer, progress, tick = sim.s, sim.odometer, sim.laps.progress, sim.tick
    sim.return_to_center()
    x, z, heading = sim.track.pose_at(s)
    assert (sim.car.x, sim.car.z, sim.car.heading) == (x, z, heading) and sim.car.speed == 0.0 and sim.car.gear == 1
    assert (sim.lateral, sim.s) == pytest.approx((0.0, s), abs=1e-6) and sim.surface == "asphalt" and sim.on_wall is False
    assert (sim.control.steer, sim.control.brake_hold_ticks) == (0.0, 0) and sim.recoveries == 1
    assert (sim.tick, sim.odometer, sim.laps.progress) == (tick, odometer, progress) and sim.laps.lap_valid is False
    sim.step(GAS)
    assert sim.lap_events == () and sim.laps.gate == 1 and sim.laps.progress == pytest.approx(progress, abs=0.01)  # ライン待ちには戻らない


def test_sim_return_to_center_leaves_the_ground_of_the_old_place_behind():
    # グラベルから戻した直後のtickに、グラベルの摩擦係数、荒れ、抵抗、傾きを渡さない。
    sim = Sim(0, game_data(), CAR_ID, "akane_short", OPTIONS)
    place(sim, 583.0, 10.8)  # T4の手前の、左のグラベル（約9%の登り）
    sim.step(NEUTRAL)  # グラベルの値を、step() の側で置いてから戻す（置き直しの側だけを壊した世界でも、ここまでは通る）
    assert set(sim.wheel_surfaces) == {"gravel"} and sim.slope_long > 0.08
    sim.return_to_center()
    query = sim.track.query(sim.car.x, sim.car.z)
    assert (sim.wheel_surfaces, sim.wheel_mu, sim.wheel_bump, sim.mu, sim.roll_extra) == (("asphalt",) * 4, (1.0,) * 4, (0.0,) * 4, 1.0, 0.0)
    assert (sim.slope_long, sim.slope_lat) == sim.track.slopes(query, sim.car.heading) and abs(sim.slope_long) < 0.02
    assert sim.height == query.height == pytest.approx(sim.track.height_at(583.0), abs=1e-6)


def test_sim_return_to_center_right_after_the_start_leaves_the_first_lap_valid():
    sim = make()
    sim.return_to_center()
    assert sim.recoveries == 1 and sim.laps.lap_valid is True and sim.laps.gate == 0
    run(sim, GAS, 240)
    assert sim.laps.gate == 1 and sim.laps.lap_valid is True and "recoveries" not in sim.summary()


@pytest.mark.parametrize("options", [OPTIONS, MANUAL], ids=["at", "mt"])
@pytest.mark.parametrize("track_id", ["test_loop", "akane_short"])
def test_sim_the_car_can_drive_away_from_the_centre_wherever_it_was_put_back(track_id, options):
    # 詰みの確かめ。1周の20 mごとに、壁際へ、壁へ向けて置いて、コース中央へ戻す。そこから全開で、10 m進める。
    # MT では、5速に上げてから戻す（1速に戻らなければ、走り出せない）。
    sim = Sim(0, game_data(), CAR_ID, track_id, options)
    places = [20.0 * index for index in range(int(sim.track.length // 20.0) + 1)]
    for index, s in enumerate(places):
        side = "L" if index % 2 else "R"
        sign = 1.0 if side == "L" else -1.0
        place(sim, s, sign * (sim.track.side_at(s, side)[2] - 0.5), turn=sign * 1.2)
        run(sim, GAS, 5)
        while not sim.car.auto and sim.car.gear < 5:
            run(sim, pressing("shift_up"), 1)
        sim.return_to_center()
        assert sim.recoveries == index + 1 and abs(sim.lateral) < 1e-6 and sim.car.speed == 0.0 and sim.car.gear == 1
        before = sim.odometer
        run(sim, GAS, 180)
        assert sim.odometer - before > 10.0, (track_id, s)
    assert sim.requery_count == 0


def test_sim_ordinary_driving_never_looks_the_whole_track_up_again():
    for recipe in (scripted.WORLD, scripted.DRIVE, scripted.LAP, scripted.AKANE, scripted.WALL, scripted.MANUAL):
        assert played(recipe, recipe.ticks).requery_count == 0, recipe.name
