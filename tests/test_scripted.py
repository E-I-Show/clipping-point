"""指紋の筋書きが回す台本を、組から作る所（tools/scripted.py）のテスト。pyxel は読み込まない。

見るのは、同じ組から同じ台本、書き出した台本を読み直して回すと同じ要約、同じ入力の区間のまとめ方、壁の手順（段の順、終わらなければ ValueError）。
指紋の写しと、走行の下限は tests/test_fingerprint.py。運転役そのものは tests/test_driver.py。
"""
import dataclasses
import json

import pytest

import input_reference
import scripted
from cp_core import input_script
from cp_core.input_frame import NEUTRAL, InputFrame, quantize
from cp_core.vehicle import REVERSE
from driver import Driver, DriverConfig
from scripted import DriveRecipe, FileRecipe, WallRecipe

MADE = pytest.mark.parametrize("recipe", [scripted.DRIVE, scripted.LAP, scripted.AKANE, scripted.WALL], ids=lambda recipe: recipe.name)


def short(ticks: int = 200, analog: bool = False, seed: int = 1) -> DriveRecipe:
    return DriveRecipe("short", input_reference.tool_start(), DriverConfig(analog=analog, grip=0.72, seed=seed), ticks)


# --- 組 ---
def test_scripted_recipes_hold_the_designed_cars_courses_and_drivers():
    tool, akane = input_reference.tool_start(), input_reference.tool_start("shirogane", "akane_short")
    assert [recipe.start for recipe in (scripted.SMOKE, scripted.NO_SCRIPT, scripted.DRIVE, scripted.LAP, scripted.WALL)] == [tool] * 5 and scripted.AKANE.start == akane
    keys = DriverConfig(analog=False, grip=0.72, seed=1)  # デジタル操作（入力が 0 と ±1 だけなので、数学関数の差で、台本が変わりにくい）
    assert scripted.DRIVE.driver == scripted.LAP.driver == keys and scripted.AKANE.driver == dataclasses.replace(keys, grip=0.65)
    assert (scripted.SMOKE.ticks, scripted.NO_SCRIPT.ticks, scripted.DRIVE.ticks) == (120, 120, 900) and scripted.WORLD_SEED == 0
    assert all(recipe.ticks % scripted.LENGTH_STEP == 0 for recipe in (scripted.DRIVE, scripted.LAP, scripted.AKANE, scripted.WALL))
    # 名は、指紋の写しの script の欄。ファイルの組は、根からの相対パス。台本なしは None。
    names = [recipe.name for recipe in (scripted.SMOKE, scripted.NO_SCRIPT, scripted.DRIVE, scripted.LAP, scripted.AKANE, scripted.WALL)]
    assert names[:2] == ["tools/input_script_smoke.json", None] and len(set(names)) == 6


def test_scripted_lengths_reach_the_place_each_recipe_is_for_and_little_more():
    # 1周を数え終わる所と、T4の終わりを越える所。測った長さを、50 tickの刻みに切り上げた値（値を合わせて、届かなくなったら、測り直す）。
    def reached(recipe, done) -> int:
        sim, script = scripted.world_of(recipe), scripted.script_of(recipe)[1]
        for tick in range(recipe.ticks):
            sim.step(script.frame_at(tick))
            if done(sim):
                return tick + 1
        raise AssertionError(recipe.name)

    t4_end = next(row["to_s_m"] for row in input_reference.load_data().entry("tracks", "akane_short")["corners"] if row["name"] == "T4")
    for recipe, done in ((scripted.LAP, lambda sim: sim.laps.laps >= 1), (scripted.AKANE, lambda sim: sim.laps.progress > t4_end)):
        assert recipe.ticks - scripted.LENGTH_STEP < reached(recipe, done) <= recipe.ticks, recipe.name


# --- 同じ組から、同じ台本 ---
def test_scripted_same_recipe_gives_the_very_same_script_and_makes_it_once(monkeypatch):
    made = []
    original = scripted.drive_frames
    monkeypatch.setattr(scripted, "drive_frames", lambda recipe: made.append(recipe.name) or original(recipe))
    recipe, twin = short(201), short(201)
    first = scripted.script_of(recipe)
    assert scripted.script_of(twin) is first and made == ["short"]  # 中身が同じ組なら、覚えている物を返す
    assert scripted.script_of(short(201, seed=2)) is not first and made == ["short", "short"]
    # 覚えた物に頼らず、もう1度作っても、同じ。
    assert [scripted.script_value(original(recipe)) for _ in range(2)] == [first[0]] * 2
    assert scripted.wall_frames(scripted.WALL) == scripted.wall_frames(WallRecipe("other", scripted.WALL.start))


def test_scripted_file_recipes_read_the_file_and_no_script_is_none(tmp_path):
    assert scripted.script_of(scripted.NO_SCRIPT) == (None, None)
    assert scripted.script_of(scripted.SMOKE)[0] == input_reference.load_script(input_reference.SMOKE_SCRIPT)[0]
    path = tmp_path / "script.json"
    recipe = FileRecipe(path, input_reference.tool_start(), 10)
    assert recipe.name == path.resolve().as_posix()  # 根の外のファイルは、絶対パス
    with pytest.raises(ValueError):
        scripted.script_of(recipe)
    path.write_text('{"segments": [{"ticks": 3}]}', encoding="utf-8")
    assert scripted.script_of(recipe)[1].total_ticks == 3  # 読めなかったことも、前の中身も、覚えない


# --- 書き出した台本を、読み直して回す ---
@MADE
def test_scripted_script_written_out_and_read_back_drives_the_same_way(recipe, tmp_path):
    # 作りながら走らせた世界の要約と、台本をファイルに書いて、道具の読み方で読み直し、参照と同じ道で回した要約が、同じ。
    sim = scripted.world_of(recipe)
    if type(recipe) is DriveRecipe:
        driver = Driver(recipe.driver)
        for _ in range(recipe.ticks):
            sim.step(driver.decide(sim))
    else:
        for frame in scripted.wall_frames(recipe)[0]:
            sim.step(frame)
        while sim.tick < recipe.ticks:
            sim.step(NEUTRAL)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(scripted.script_of(recipe)[0]), encoding="utf-8")
    value, script = input_reference.load_script(path)
    assert value == scripted.script_of(recipe)[0]
    assert input_reference.sim_summary(script, recipe.ticks, scripted.WORLD_SEED, None, recipe.start) == sim.summary()


def test_scripted_analog_driver_survives_the_trip_through_the_file_too():
    # 指紋では使わないが、口は、アナログの運転役も受ける（毎tick違う小数。JSONを通っても、同じ値）。
    recipe = short(150, analog=True)
    value, script = scripted.script_of(recipe)
    frames = scripted.drive_frames(recipe)
    assert len(value["segments"]) > 100
    again = input_script.parse(json.loads(json.dumps(value)))
    assert [again.frame_at(tick) for tick in range(150)] == [script.frame_at(tick) for tick in range(150)] == frames


# --- 区間のまとめ方 ---
def test_scripted_equal_frames_become_one_segment_and_zeros_are_left_out():
    left = InputFrame(steer_digital=1, throttle_digital=1)
    value = scripted.script_value([NEUTRAL, NEUTRAL, left, left, left, NEUTRAL, InputFrame(brake_analog=0.25), left])
    assert value == {"segments": [
        {"ticks": 2}, {"ticks": 3, "steer_digital": 1, "throttle_digital": 1}, {"ticks": 1}, {"ticks": 1, "brake_analog": 0.25},
        {"ticks": 1, "steer_digital": 1, "throttle_digital": 1},
    ]}
    assert scripted.script_value([InputFrame(held=frozenset({"view", "pause"}))] * 2) == {"segments": [{"ticks": 2, "held": ["pause", "view"]}]}


@MADE
def test_scripted_scripts_are_made_of_key_presses_and_short_enough_to_hand_over(recipe):
    value, script = scripted.script_of(recipe)
    keys = {"steer_digital", "throttle_digital", "brake_digital"}
    assert set(value) == {"segments"} and all(set(segment) <= {"ticks", *keys} for segment in value["segments"])
    assert all(a != b for a, b in zip(value["segments"], value["segments"][1:])) and script.total_ticks <= recipe.ticks
    rows = [quantize(script.frame_at(tick)) for tick in range(script.total_ticks)]
    assert {row[1] for row in rows} >= {0, 1} and {row[3] for row in rows} == {row[5] for row in rows} == {0, 1}  # 舵、アクセル、ブレーキを使う
    # ブラウザ版へは、コマンドの引数1つ（約128 KBまで）で渡す。
    assert len(json.dumps(value)) < 40_000


# --- 壁の手順 ---
@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_scripted_wall_steps_go_on_by_the_state_of_the_world_for_every_car(car_id):
    # 車を替えても、合わせ直さずに、壁に正面から当たり、止まり、後退し、前進へ戻る。
    recipe = WallRecipe(f"wall_{car_id}", input_reference.tool_start(car_id))
    frames, starts = scripted.wall_frames(recipe)
    assert list(starts) == ["turn", "cross", "stop", "brake", "back", "return", "forward"] == [name for name, _, _ in scripted.WALL_PHASES]
    sim, seen = scripted.world_of(recipe), {}
    names = {tick: name for name, tick in starts.items()}
    for frame in frames:
        if sim.tick in names:
            seen[names[sim.tick]] = (sim.car.gear, sim.wall_hits, sim.reverse_count, sim.car.speed, abs(sim.car.heading), sim.surface)
        sim.step(frame)
    assert seen["cross"][1] == 0 and seen["stop"][1] == 1 and seen["stop"][5] == "grass"  # 芝を渡って、壁に当たった
    assert 1.45 < seen["stop"][4] < 1.70  # 壁へ、約90度で
    assert seen["brake"][3] < 0.5 and seen["back"][0] == REVERSE and seen["back"][2] == 1  # 止まってから、後退に入った
    assert starts["return"] - starts["back"] == 60 == len(frames) - starts["forward"]  # 1秒下がる。1秒走る
    assert seen["forward"][0] == 1 == sim.car.gear and sim.car.speed > 1.0 and (sim.wall_hits, sim.reverse_count) == (1, 1)
    assert len(frames) <= recipe.ticks < len(frames) + scripted.LENGTH_STEP


def test_scripted_wall_steps_that_do_not_finish_are_a_value_error(monkeypatch):
    # 向きが変わらない（何も押さない）。台本を作れないことを、段の名つきで言う。
    phases = tuple((name, NEUTRAL if name == "turn" else frame, done) for name, frame, done in scripted.WALL_PHASES)
    monkeypatch.setattr(scripted, "WALL_PHASES", phases)
    assert scripted.WALL_LIMIT_TICKS == 1500
    with pytest.raises(ValueError, match="stuck in 'turn'") as caught:
        scripted.script_of(WallRecipe("never", input_reference.tool_start()))
    # 理由の語は、読めない台本と、分ける。
    assert scripted.reason_of(caught.value) == "steps_not_finished" and scripted.reason_of(ValueError("x")) == "script_unreadable"
