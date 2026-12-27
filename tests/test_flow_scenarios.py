"""画面を進める筋書き（tools/flow_scenarios.py）のテスト。Pyxelは使わない。

筋書きが数で持つ値（終わりの画面、止まった更新の数、世界のtick、戻した回数、変速の回数、視点、開始の指定）と、画面の状態を通さずに作る参照が、
画面の状態（cp_core/flow.py の Flow）に、同じ台本を流した値と同じこと。台本を変えて、数え直し忘れたら、ここで落ちる。
筋書きが、途中の誤り（ポーズが世界を止めない、離すまで0が効かない、中央へ戻さない、選んだ値が届かない）で変わることも見る。
アプリを通した回は、道具 run の --scenario flow_drive と flow_menu（全体の検証の run-flow-drive、run-flow-menu）。
"""
import json
from dataclasses import replace

import pytest

import audio_reference
import fingerprint
import flow_scenarios
import input_reference
from conftest import ROOT
from cp_core import profile
from cp_core.audio_model import AudioModel, heard_from
from cp_core.flow import FLOW_SCREENS, GEAR_EVENTS
from cp_core.input_frame import NEUTRAL
from cp_core.storage import MemoryBackend, SaveStore

EACH = pytest.mark.parametrize("scenario", flow_scenarios.SCENARIOS, ids=[scenario.name for scenario in flow_scenarios.SCENARIOS])
DRIVE, MENU = flow_scenarios.SCENARIOS


def script_of(scenario):
    return input_reference.load_script(scenario.script)[1]


def play(scenario, change=lambda tick, frame: frame) -> tuple:
    """台本を、タイトルから始めた画面の状態に流す。返すのは (終わりの Flow, 更新ごとの画面の名)。change は、流す前に入力フレームを替える関数。"""
    flow, script, screens = input_reference.make_flow(), script_of(scenario), []
    for tick in range(script.total_ticks):
        flow.step(change(tick, script.frame_at(tick)))
        screens.append(flow.screen)
    return flow, screens


def test_flow_scenarios_are_not_in_the_fingerprint():
    # 指紋の筋書きとは、別の表。名が重ならず、指紋の写しにも書かれていない。
    names = [scenario.name for scenario in flow_scenarios.SCENARIOS]
    assert names == ["flow_drive", "flow_menu"] and not set(names) & {scenario.name for scenario in fingerprint.SCENARIOS}
    assert not set(names) & set(fingerprint.read_fingerprint_snapshot(ROOT)["scenarios"])
    assert [flow_scenarios.scenario_named(name) for name in names] == list(flow_scenarios.SCENARIOS)
    assert flow_scenarios.scenario_named("drive_900") is None and flow_scenarios.scenario_named("") is None


@EACH
def test_flow_scenarios_numbers_and_the_reference_agree_with_the_flow(scenario):
    flow, _ = play(scenario)
    world = flow.session
    assert (flow.screen, flow.held_ticks, flow.viewpoint) == (scenario.screen, scenario.held_ticks, scenario.view)
    assert (world.tick, world.recoveries, world.shifts) == (scenario.sim_ticks, scenario.recoveries, scenario.shifts)
    assert (world.car_id, world.track_id, world.options) == (scenario.end_start.car, scenario.end_start.track, scenario.end_start.options)
    assert (scenario.end_start.car, scenario.end_start.track) == (scenario.start.car, scenario.start.track) and flow.sfx_volume == scenario.sfx_volume
    summary = flow_scenarios.reference(scenario, script_of(scenario))
    assert summary == world.summary() and summary["tick"] == scenario.sim_ticks and summary["shifts"] == scenario.shifts
    assert fingerprint.floor_problems(scenario, summary) == []


@EACH
def test_flow_scenarios_the_saves_agree_with_the_flow_and_the_keeper(scenario):
    # 表に数と字で書いた、終わりの保存（saved）。アプリと同じつなぎ方（1つの保存の口から読んで、保存の係を渡す）で、台本を流した後の、保存先の中身と同じ。
    store = SaveStore(MemoryBackend())
    read = profile.load_all(store, input_reference.nothing_saved().controls)
    flow, script = input_reference.make_flow(saved=read, keep=profile.Keeper(store, read).keep), script_of(scenario)
    for tick in range(script.total_ticks):
        flow.step(script.frame_at(tick))
    seen = {key: store.get(key) for key in store.keys()}
    assert {key: (version, json.loads(payload)) for key, (version, payload) in seen.items()} == scenario.saved


@EACH
def test_flow_scenarios_parts_are_cut_where_the_script_presses_the_buttons(scenario):
    # 世界が進む所の境目は、台本のボタンの、押した瞬間のtick。始めは、決定か、ポーズを閉じるボタンの次。終わりは、ポーズを開くボタンか、台本の終わり。
    # 終わりより前の世界（earlier）も、同じ。残りの更新は、どの世界も進めていない（held_ticks）。
    script = script_of(scenario)
    runs = [part for part in scenario.parts if part not in flow_scenarios.MARKS]
    assert sum(end - first for first, end, _ in runs) == scenario.sim_ticks and runs[-1][1] == script.total_ticks
    runs = [part for parts in scenario.earlier for part in parts if part not in flow_scenarios.MARKS] + runs
    assert script.total_ticks - sum(end - first for first, end, _ in runs) == scenario.held_ticks
    assert all(earlier[1] < later[0] for earlier, later in zip(runs, runs[1:]))  # 更新の順で、間に、進めない更新がある
    for first, end, free in runs:
        assert script.frame_at(first - 1).pressed & {"confirm", "pause"}
        assert end == script.total_ticks or "pause" in script.frame_at(end).pressed
        assert first <= free < end
        # 離すまで0が掛かっている間は、決定とアクセルのデジタル値が、両方立ったまま。終わりは、離したtick。
        assert all(frame.throttle_digital == 1 and "confirm" in frame.held for frame in map(script.frame_at, range(first, free)))
        assert script.frame_at(free).throttle_digital == 0


@EACH
def test_flow_scenarios_the_sounds_are_counted_over_every_world(scenario):
    # 鳴らす音の数の参照（道具 run の確かめ audio）。画面の状態を通した、アプリと同じ流し方（世界を進めなかった更新は None）と、同じ数になる。
    flow, script, model, want = input_reference.make_flow(), script_of(scenario), AudioModel(audio_reference.audio_values()), []
    samples = 0
    for tick in range(script.total_ticks):
        held, volume = flow.held_ticks, flow.sfx_volume
        flow.step(script.frame_at(tick))
        samples += flow.sfx_volume != volume  # アプリが、試しに1つ鳴らす更新
        shifts = tuple(event for event in flow.events if event.kind in GEAR_EVENTS)
        want.append(model.step(None if flow.held_ticks != held else heard_from(flow.session, shifts)))
    listener = audio_reference.Listener(None, scenario.samples)
    flow_scenarios.reference(scenario, script, None, listener)
    report = listener.report()
    assert report["samples"] == samples == (1 if scenario is MENU else 0)
    assert report["engine"] == sum(frame.engine is not None for frame in want) == script.total_ticks - scenario.held_ticks
    assert report["effects"] == {name: sum(frame.effect is not None and frame.effect.name == name for frame in want) for name in ("shift", "contact")}
    assert report["skid"] == sum(frame.tyre is not None and frame.tyre.kind == "skid" for frame in want) and report["stops"] == 0
    # 前の世界を数え忘れると、数が違う（flow_menu だけが、始め直しを通る）。
    last_only = audio_reference.Listener()
    flow_scenarios.reference(replace(scenario, earlier=()), script, None, last_only)
    assert (last_only.report()["engine"] < report["engine"]) is bool(scenario.earlier) is (scenario is MENU)


def test_flow_scenarios_drive_chooses_the_car_the_transmission_and_the_assist():
    default = input_reference.app_start()
    assert DRIVE.start.car == "shirogane" and DRIVE.start.options == replace(default.options, assist=False, transmission="MT")
    assert MENU.start == default
    assert DRIVE.start.track == default.track


def test_flow_scenarios_menu_goes_through_every_screen():
    _, screens = play(MENU)
    order = [name for index, name in enumerate(screens) if index == 0 or name != screens[index - 1]]
    assert order == ["title", "select", "race", "pause", "result", "race", "pause", "race", "pause", "race", "pause", "options", "pause", "race"]
    # 割り切り：リプレイと、その操作のメニューは、まだ通らない。見直す時：段2 区切り3の2回目（台本に、リプレイの寄り道を足して、「全部の画面」に戻す）。
    assert set(FLOW_SCREENS) - set(order) == {"replay", "replay_menu"} and set(order) <= set(FLOW_SCREENS)


def test_flow_scenarios_menu_changes_the_control_settings_of_the_running_world():
    # 替えた段階が、同じ世界の走りに出る。差し替えなければ（値を引き直さなければ）、参照の要約が違う。いっぱいに踏むと、応答カーブの段階は、値に出ない
    # （台本が、替えた後に、半端な量で踏む訳）。
    script, change = script_of(MENU), flow_scenarios.CHANGE
    default = input_reference.app_start()
    assert MENU.start == default and MENU.end_start.options == replace(default.options, analog_levels=(3, 3, 3, 3, 3, 2, 3, 3)) and MENU.sfx_volume == 7
    assert DRIVE.end_start == DRIVE.start and DRIVE.sfx_volume == 8 == input_reference.APP_SFX_VOLUME == profile.Settings().sfx_volume
    want = flow_scenarios.reference(MENU, script)
    never = flow_scenarios.reference(replace(MENU, parts=tuple(part for part in MENU.parts if part != change)), script)
    assert want["input_digest"] == never["input_digest"] and want["odometer_mm"] < never["odometer_mm"]  # 段階3は、半端な踏み方で、弱い
    after = MENU.parts[MENU.parts.index(change) + 1]
    assert {script.frame_at(tick).throttle_analog for tick in range(*after[:2])} == {0.0, 0.6}


def test_flow_scenarios_the_return_moves_the_car_back_to_the_centre():
    # 戻す前は、中央から4 m あまり離れている。戻した後は、中央をまっすぐ走る。戻さなければ、下限を満たさない。
    script = script_of(DRIVE)
    before = flow_scenarios.reference(replace(DRIVE, parts=DRIVE.parts[:1]), script)
    assert before["lateral_mm"] > 4_000
    never = flow_scenarios.reference(replace(DRIVE, parts=(DRIVE.parts[0], DRIVE.parts[2])), script)
    assert any("lateral_mm" in line for line in fingerprint.floor_problems(DRIVE, never))


def test_flow_scenarios_a_car_that_does_not_go_is_below_the_floors():
    # 踏み直しが効かなければ（アクセルが、ずっと0）、走った距離の下限を満たさない。
    script = script_of(DRIVE)
    still = flow_scenarios.reference(replace(DRIVE, parts=tuple(part if part == flow_scenarios.RETURN else (*part[:2], part[1]) for part in DRIVE.parts)), script)
    assert still["odometer_mm"] < 1_000 and any("odometer_mm" in line for line in fingerprint.floor_problems(DRIVE, still))


@pytest.mark.parametrize("button, names", [("shift_up", ["shifts"]), ("pause", ["screen", "held", "tick"]), ("right", ["start"]), ("down", ["start"])])
def test_flow_scenarios_drive_notices_a_button_that_does_nothing(button, names):
    # ボタンが1つ効かなければ、道具の側に書いた数か、開始の指定の、どれかが違う。
    flow, _ = play(DRIVE, lambda tick, frame: replace(frame, held=frame.held - {button}, pressed=frame.pressed - {button}))
    world = flow.session
    seen = {
        "screen": flow.screen == DRIVE.screen, "held": flow.held_ticks == DRIVE.held_ticks, "tick": world.tick == DRIVE.sim_ticks,
        "shifts": world.shifts == DRIVE.shifts, "recoveries": world.recoveries == DRIVE.recoveries,
        "start": (world.car_id, world.options) == (DRIVE.start.car, DRIVE.start.options),
    }
    assert not all(seen.values()) and any(not seen[name] for name in names), seen


def test_flow_scenarios_the_let_go_changes_the_reference():
    # 決定を押し続けている間もアクセルが効けば、参照と違う（離すまで0の間に、入力の値がある）。
    script = script_of(DRIVE)
    masked, unmasked = (
        flow_scenarios.reference(scenario, script)
        for scenario in (DRIVE, replace(DRIVE, parts=tuple(part if part == flow_scenarios.RETURN else (*part[:2], part[0]) for part in DRIVE.parts)))
    )
    assert masked["tick"] == unmasked["tick"] and masked["odometer_mm"] < unmasked["odometer_mm"] and masked["input_digest"] != unmasked["input_digest"]


@EACH
def test_flow_scenarios_scripts_reach_the_end_with_nothing_left_to_press(scenario):
    # 回すtick数は、台本の合計。台本を過ぎた後は、何も押さない。
    value, script = input_reference.load_script(scenario.script)
    assert script.total_ticks == sum(segment["ticks"] for segment in value["segments"]) and script.frame_at(script.total_ticks) == NEUTRAL
    assert json.loads(scenario.script.read_text(encoding="utf-8")) == value
