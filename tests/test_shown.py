"""映すもの（cp_core.shown の Shown と Showing、cp_core.flow の Flow.shown()）のテスト。Pyxelは使わない。

見ること：3Dの絵の値（車、姿勢、見た目、カメラ）が、世界からも、リプレイのその時点の値からも、同じ1つの口で、正しい所から作られること。画面ごとに、あるか、無いか。
描いた絵を、走行の絵と画素で比べるのは tests/test_replay_picture.py。アプリが、この口だけから値を取ることは tests/test_render.py（ソースを読む守りのテスト）。
道具（run、tour、web-smoke）は、渡し忘れ（いつも0の回す角、回らない車輪、別のカメラ）を拾わない：描き直しも、判定も、同じ値で描くため。
"""
import math

import pytest

import input_reference
import scripted
from cp_core import camera, car_shape, shown
from cp_core.camera import BUMPER, CHASE
from cp_core.input_frame import NEUTRAL
from cp_core.profile import Settings
from cp_core.shown import Showing, Shown
from test_flow import FINISH, GAS, TO_OPTIONS, at, hold, make, pressing, sliding, tap

DATA = input_reference.load_data()


def by_hand(world, view: str, turn: float, rolled: float) -> Shown:
    """世界（か、その時点の値）から、定義データの項目を引いて、直に作った、映すもの。"""
    car = world.car
    pose = camera.CarPose(car.x, world.height, car.z, car.heading, world.pitch, world.roll, turn)
    look = car_shape.car_look_of(world, car_shape.build_car_shape(DATA.entry("cars", world.car_id)), rolled)
    return Shown(car_id=world.car_id, pose=pose, look=look, view=view, camera=camera.view_pose(camera.spec_from_entry(DATA.entry("cameras", view)), pose))


# --- 作る口 ---
@pytest.mark.parametrize("view", [CHASE, BUMPER])
@pytest.mark.parametrize("car_id", ["kazane", "shirogane"])
def test_shown_is_made_of_the_world_the_view_the_turn_and_the_rolled_distance(car_id, view):
    sim = input_reference.make_sim(start=input_reference.tool_start(car_id, "akane_short"))
    sim.place_car(*sim.track.pose_at(584.0, -4.5), 20.0)  # T4の入口の、右の舗装の端。路面が、左右と前後に傾く
    for _ in range(5):
        sim.step(NEUTRAL)
    before = sim.summary()
    got = Showing(DATA).shown(sim, view, 0.1, 12.3)
    assert got == by_hand(sim, view, 0.1, 12.3) and sim.summary() == before
    assert abs(got.pose.roll) > 0.01 and got.pose.view_turn == 0.1 and got.look.spin == pytest.approx((12.3 / car_shape.build_car_shape(DATA.entry("cars", car_id)).wheel_radius) % math.tau)
    # カメラは、回す角の分だけ、車の向きから回る（バンパーは、回さない）。
    turned = math.remainder(got.camera.heading - got.pose.heading, math.tau)
    assert turned == pytest.approx(0.1 if view == CHASE else 0.0)


def test_shown_cannot_be_changed_and_every_value_must_be_given():
    showing, sim = Showing(DATA), input_reference.make_sim()
    got = showing.shown(sim, CHASE, 0.0, 0.0)
    assert Shown._fields == ("car_id", "pose", "look", "view", "camera")
    for name in Shown._fields:
        with pytest.raises(AttributeError):
            setattr(got, name, None)
    for args in ((sim,), (sim, CHASE), (sim, CHASE, 0.0)):  # どれも、省けない（渡し忘れが、絵にしか出ないため）
        with pytest.raises(TypeError):
            showing.shown(*args)
    with pytest.raises(KeyError):
        showing.shown(sim, "tv", 0.0, 0.0)  # 知らない名を、黙って後方追従にしない


def test_shown_builds_the_shape_of_a_car_once(monkeypatch):
    built, build = [], car_shape.build_car_shape
    monkeypatch.setattr(shown, "build_car_shape", lambda entry: built.append(entry["name"]) or build(entry))
    showing = Showing(DATA)
    assert built == []
    worlds = [input_reference.make_sim(start=input_reference.tool_start(car_id)) for car_id in ("kazane", "arashi", "kazane")]
    for world in worlds * 2:
        assert showing.shown(world, CHASE, 0.0, 0.0).car_id == world.car_id
    assert built == ["KAZANE", "ARASHI"]


# --- 画面の状態 ---
def test_shown_is_there_only_while_the_race_or_the_replay_is_on_the_screen():
    # 世界の有無では決めない：ポーズから操作設定を開いている間は、世界があっても無し。リプレイは、世界が無くても有り。
    there = {name: at(name).shown() is not None for name in ("title", "select", "options", "race", "pause", "result", "replay", "replay_menu")}
    assert there == {"title": False, "select": False, "options": False, "race": True, "pause": True, "result": False, "replay": True, "replay_menu": True}
    assert at("options").session is not None and at("replay").session is None


def test_shown_in_the_race_follows_the_world_the_viewpoint_and_the_slide():
    made = hold(sliding(), NEUTRAL, 6)
    assert made.view_turn > 0.1 and made.rolled > 0.5
    assert made.shown() == by_hand(made.session, CHASE, made.view_turn, made.rolled)
    made.step(pressing("view"))
    assert made.shown() == by_hand(made.session, BUMPER, made.view_turn, made.rolled)
    # ポーズの下でも、同じ絵のまま。
    before = made.shown()
    tap(made, "pause", "down")
    assert made.screen == "pause" and made.shown() == before
    tap(made, "up", *TO_OPTIONS[1:])
    assert made.screen == "options" and made.shown() is None
    # DRIFT CAM が OFF なら、滑っていても、カメラは回さない。
    made = hold(sliding(Settings(drift_camera=False)), NEUTRAL, 6)
    assert made.shown() == by_hand(made.session, CHASE, 0.0, made.rolled) and made.shown().pose.view_turn == 0.0


@pytest.mark.parametrize("drift_camera", [True, False], ids=["on", "off"])
def test_shown_in_the_replay_follows_the_moment_the_camera_of_the_replay_and_the_drift_camera(drift_camera):
    # アカネ・ショートの筋書き（滑って、カメラが回る所がある）を、バンパーの視点で走ってから、観返す。リプレイは、後方追従から始まる（走行の視点は、使わない）。
    made, script = make(Settings(drift_camera=drift_camera, view="bumper"), start=scripted.AKANE.start), scripted.script_of(scripted.AKANE)[1]
    for tick in range(scripted.AKANE.ticks):
        made.step(script.frame_at(tick))
    tap(made, *FINISH, "down")
    made.step(pressing("confirm"))
    playback, turned = made._replay.playback, []
    for tick in range(0, scripted.AKANE.ticks, 37):
        playback.seek(4 * tick)
        moment = playback.moment()
        want = moment.turn if drift_camera else 0.0
        assert made.shown() == by_hand(moment, CHASE, want, moment.rolled), tick
        turned.append(abs(made.shown().pose.view_turn))
    assert (max(turned) > math.radians(1.0)) is drift_camera and made.shown().look.spin > 0.0
    made.step(pressing("view"))
    moment = playback.moment()
    assert made.shown().view == BUMPER and made.shown() == by_hand(moment, BUMPER, moment.turn if drift_camera else 0.0, moment.rolled) and made.viewpoint == "bumper"
    made.step(pressing("view"))
    assert made.shown().view == CHASE and made.viewpoint == "bumper"
    # 操作のメニューの下でも、止まった所の絵のまま。
    made.step(pressing("pause"))
    assert made.screen == "replay_menu" and made.shown() == by_hand(playback.moment(), CHASE, playback.moment().turn if drift_camera else 0.0, playback.moment().rolled)


def test_shown_in_the_replay_is_the_car_of_the_replay():
    # 車を替えて走った後のリプレイ。見せる車は、録った車。
    made = tap(at("select"), "right", "right", "confirm")
    tap(hold(made, GAS, 90), *FINISH, "down", "confirm")
    hold(made, NEUTRAL, 60)
    assert made.screen == "replay" and made.shown().car_id == "shirogane" and made.shown().look.spin > 0.0
