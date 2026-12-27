"""リプレイの3Dの絵を、同じtickの走行の絵と、画素で比べるテスト。実物のPyxelで描くのは、子のプロセス（このファイルを、直に回したもの）。

テストのプロセスは、pyxel を読み込まない。子が、違う画素の数だけをJSONで返し、テストは、その数だけを見る。
走行の絵は、世界から、再生の絵は、録ったリプレイのその時点の値（Moment）から、どちらも同じ口（cp_core.shown の Showing.shown()）で作った値で、同じ描く口（Scene.draw()）で描く。
比べるのは、指紋の筋書きのうち、録るもの3本の、頭から終わりまで等間隔の30か所（録ったtick）を、後方追従とバンパーで。
空振りを防ぐため、わざと1 tick前の時点の値で描いた絵が、線より大きく違うことも見る（壁に当てる筋書きは、止まっている間が長く、1 tickずれても違いが出にくいので、除く）。
"""
import functools
import json
import statistics
import sys

import pytest

import conftest  # noqa: F401 - 子として直に回したときも、cp_core と道具を読めるように、道を足す（下の import より先に置く）

import fingerprint
import input_reference
from _common import run
from cp_app import render
from cp_core import camera, playback
from cp_core.camera import BUMPER, CHASE
from cp_core.shown import Showing
from cp_ui.canvas import SCREEN_H, SCREEN_W

NAMES = tuple(scenario.name for scenario in fingerprint.SCENARIOS if scenario.replay)
MOVING = ("lap_2700", "akane_2400")  # わざと1 tickずらした絵も描く筋書き
PLACES = 30  # 比べる所の数
PIXELS = SCREEN_W * SCREEN_H
# 合格の線（docs/design/stage2.md の6.7。画面の画素に対する割合）。主の測り（2026-12-27）：正しい絵は、最大0.64%、中央値0.01〜0.18%。わざと1 tickずらした絵の
# 中央値は、0.9〜1.8%。
MOST, MIDDLE, WRONG_MIDDLE = 0.010, 0.003, 0.006


def measure() -> dict:
    """子のプロセスの中で呼ぶ。{筋書き: {"視点" か "視点 late": 違う画素の数の並び}}。late は、わざと1 tick前の値で描いた絵。"""
    import pyxel

    pyxel.init(SCREEN_W, SCREEN_H, headless=True)
    data, target, scenes, found = input_reference.load_data(), pyxel.Image(SCREEN_W, SCREEN_H), {}, {}
    showing, chase = Showing(data), camera.spec_from_entry(data.entry("cameras", CHASE))
    for name in NAMES:
        scenario = fingerprint.scenario_named(name)
        car_id, track_id = scenario.start.car, scenario.start.track
        if track_id not in scenes:  # 場面は、コースごとに1つ
            scenes[track_id] = render.Scene(pyxel, data, car_id, track_id)
            scenes[track_id].build()
        scene, script = scenes[track_id], fingerprint.script_of(scenario)[1]
        made = fingerprint.replay_of(scenario)
        player, sim, turn, rolled = playback.Playback(made, data), input_reference.make_sim(scenario.seed, None, scenario.start), 0.0, 0.0
        places = {3 * round(index * (made.count - 1) / (PLACES - 1)) for index in range(PLACES)}
        counts = found[name] = {}

        def pixels_of(shown) -> bytes:
            scene.set_car(shown.car_id)
            scene.draw(target, shown.view, shown.camera, shown.pose, shown.look)
            return render.read_pixels(target)

        for tick in range(3 * (made.count - 1) + 1):
            if tick:
                sim.step(input_reference.frame_at(script, sim.tick))
                turn = camera.follow_slip(chase, turn, sim.car.vx, sim.car.vy)
                rolled += sim.car.vx / 60.0
            if tick not in places:
                continue
            for view in (CHASE, BUMPER):
                race = pixels_of(showing.shown(sim, view, turn, rolled))
                for key, at in ((view, tick), (f"{view} late", tick - 1)):
                    if at == tick or (at >= 0 and name in MOVING):
                        moment = player.moment_at(256 * at)
                        counts.setdefault(key, []).append(render.count_diff(race, pixels_of(showing.shown(moment, view, moment.turn, moment.rolled))))
    return found


@functools.cache
def measured() -> dict:
    code, out, err = run([sys.executable, __file__], timeout=120)
    assert code == 0, err[-2000:]
    return json.loads(out.splitlines()[-1])


@pytest.mark.parametrize("view", [CHASE, BUMPER])
@pytest.mark.parametrize("name", NAMES)
def test_replay_picture_is_the_picture_of_the_race(name, view):
    counts = measured()[name][view]
    assert set(measured()) == set(NAMES) == {"wall_780", "lap_2700", "akane_2400"} and len(counts) == PLACES
    assert max(counts) <= MOST * PIXELS and statistics.median(counts) <= MIDDLE * PIXELS, counts


@pytest.mark.parametrize("view", [CHASE, BUMPER])
@pytest.mark.parametrize("name", MOVING)
def test_replay_picture_of_the_tick_before_is_seen_as_another_picture(name, view):
    counts = measured()[name][f"{view} late"]
    assert len(counts) == PLACES - 1 and statistics.median(counts) > WRONG_MIDDLE * PIXELS, counts


if __name__ == "__main__":
    print(json.dumps(measure()))
