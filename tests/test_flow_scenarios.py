"""画面を進める筋書き（tools/flow_scenarios.py）のテスト。Pyxelは使わない。

筋書きが数で持つ値（終わりの画面、止まった更新の数、世界のtick、戻した回数、変速の回数、視点、開始の指定、リプレイの回分の数、再生位置、カメラ、HUD）と、画面の状態を
通さずに作る参照（世界の要約、開いているリプレイの要約）が、画面の状態（cp_core/flow.py の Flow）に、同じ台本を流した値と同じこと。台本を変えて、数え直し忘れたら、
ここで落ちる。筋書きが、途中の誤り（ポーズが世界を止めない、離すまで0が効かない、中央へ戻さない、選んだ値が届かない、押したボタンが1つ効かない）で変わることも見る。
アプリを通した回は、道具 run の --scenario flow_drive、flow_replay、flow_menu（全体の検証の run-flow-drive、run-flow-replay、run-flow-menu）。
"""
import json
from dataclasses import replace

import pytest

import audio_reference
import fingerprint
import flow_scenarios
import input_reference
from conftest import ROOT
from cp_core import input_script, profile
from cp_core.audio_model import AudioModel, heard_from
from cp_core.camera import REPLAY_CAMERAS
from cp_core.flow import FLOW_SCREENS, GEAR_EVENTS
from cp_core.input_frame import NEUTRAL
from cp_core.storage import MemoryBackend, SaveStore

EACH = pytest.mark.parametrize("scenario", flow_scenarios.SCENARIOS, ids=[scenario.name for scenario in flow_scenarios.SCENARIOS])
DRIVE, WATCH, MENU = flow_scenarios.SCENARIOS
# リプレイの画面で押すボタン → 再生（Playback）の口の、名と引数。視点と、上げる（HUD）は、再生には何もしない。
REPLAY_CALLS = {
    "pause": (flow_scenarios.OPEN_MENU,), "confirm": ("toggle",), "left": ("change_speed", -1), "right": ("change_speed", 1), "up": ("lap_back",), "down": ("lap_ahead",),
}


def script_of(scenario):
    return input_reference.load_script(scenario.script)[1]


def play(scenario, change=lambda tick, frame: frame) -> tuple:
    """台本を、タイトルから始めた画面の状態に流す。返すのは (終わりの Flow, 更新ごとの画面の名)。change は、流す前に入力フレームを替える関数。"""
    flow, script, screens = input_reference.make_flow(), script_of(scenario), []
    for tick in range(script.total_ticks):
        flow.step(change(tick, script.frame_at(tick)))
        screens.append(flow.screen)
    return flow, screens


def ended(flow) -> tuple:
    """終わりの、道具が照らす値：(画面, 止まった更新の数, 世界の要約, コース中央へ戻した回数, 開いているリプレイの要約)。世界か、リプレイが無ければ、そこは None。"""
    world, opened = flow.session, flow.replay_screen
    return (
        flow.screen, flow.held_ticks, None if world is None else world.summary(), None if world is None else world.recoveries, None if opened is None else opened.summary(),
    )


def watched(change=lambda tick, frame: frame) -> tuple:
    """筋書き flow_replay の台本を流した後の、ended() の値と、再生の音の値を渡した更新の数（道具 run の確かめ replay_ticks）。頭出しは、飛ぶ先が決まっているので、
    その前の操作（一時停止、速さ）の誤りは、終わりの再生位置には残らず、この数にだけ出る。"""
    flow, script, heard = input_reference.make_flow(), script_of(WATCH), 0
    for tick in range(script.total_ticks):
        flow.step(change(tick, script.frame_at(tick)))
        heard += flow.replay_heard() is not None
    return (*ended(flow), heard)


def test_flow_scenarios_are_not_in_the_fingerprint():
    # 指紋の筋書きとは、別の表。名が重ならず、指紋の写しにも書かれていない。
    names = [scenario.name for scenario in flow_scenarios.SCENARIOS]
    assert names == ["flow_drive", "flow_replay", "flow_menu"] and not set(names) & {scenario.name for scenario in fingerprint.SCENARIOS}
    assert not set(names) & set(fingerprint.read_fingerprint_snapshot(ROOT)["scenarios"])
    assert [flow_scenarios.scenario_named(name) for name in names] == list(flow_scenarios.SCENARIOS)
    assert flow_scenarios.scenario_named("drive_900") is None and flow_scenarios.scenario_named("") is None


@EACH
def test_flow_scenarios_numbers_and_the_reference_agree_with_the_flow(scenario):
    flow, _ = play(scenario)
    world, watching = flow.session, scenario.camera is not None
    assert flow.viewpoint == scenario.view and flow.sfx_volume == scenario.sfx_volume
    assert (scenario.end_start.car, scenario.end_start.track) == (scenario.start.car, scenario.start.track)
    want_sim, last, want_replay = flow_scenarios.reference(scenario, script_of(scenario))
    assert ended(flow) == (scenario.screen, scenario.held_ticks, want_sim, scenario.recoveries, want_replay)
    assert fingerprint.floor_problems(scenario, last) == [] and last["tick"] == sum(part[1] - part[0] for part in scenario.parts if part not in flow_scenarios.MARKS)
    assert (world is None) is (want_sim is None) is watching is (want_replay is not None) is (scenario.screen == "replay")
    if watching:
        # 世界は、もう無い。数は、リプレイの側で持つ。3Dの絵の期待は、リプレイのカメラ。
        assert (scenario.sim_ticks, scenario.recoveries, scenario.shifts) == (None, None, None) and scenario.scene_view == scenario.camera != scenario.view
        assert (want_replay["count"], want_replay["pos"], want_replay["camera"], want_replay["hud"]) == (
            scenario.replay_count, scenario.replay_pos, scenario.camera, scenario.hud,
        )
        assert flow.shown().view == scenario.camera and flow.shown().car_id == want_replay["car"] == scenario.start.car
        assert all(type(value) in (int, str, bool) for value in want_replay.values()) and json.loads(json.dumps(want_replay)) == want_replay
        return
    assert want_sim == last and (world.tick, world.shifts) == (last["tick"], last["shifts"]) == (scenario.sim_ticks, scenario.shifts)
    assert (world.car_id, world.track_id, world.options) == (scenario.end_start.car, scenario.end_start.track, scenario.end_start.options)
    assert (scenario.replay_count, scenario.replay_pos, scenario.hud) == (None, None, False) and scenario.scene_view == scenario.view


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
    # 終わりより前の世界（earlier）も、同じ。残りの更新は、どの世界も進めていない（held_ticks。リプレイの更新も入る）。
    script = script_of(scenario)
    runs = [part for part in scenario.parts if part not in flow_scenarios.MARKS]
    if scenario.camera is None:
        assert sum(end - first for first, end, _ in runs) == scenario.sim_ticks and runs[-1][1] == script.total_ticks
    else:
        # 録った回分の数は、3 tickに1つと、頭の1つ。終わりは、リプレイのまま、台本の終わり。
        assert sum(end - first for first, end, _ in runs) // 3 + 1 == scenario.replay_count and scenario.visits[-1].left == script.total_ticks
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
def test_flow_scenarios_visits_are_cut_where_the_script_presses_the_buttons(scenario):
    # リプレイを見る所の、境目と操作は、台本のボタンの、押した瞬間のtick。開くのは、その世界の終わりより後の決定。抜けるのは、戻るか、操作のメニューの EXIT の決定
    # （そのまま終わるなら、台本の終わり）。間の操作は、ボタンごとに、再生の口の1つ。カメラとHUDの操作は、筋書きの終わりの値と合う。
    script, worlds = script_of(scenario), (*scenario.earlier, scenario.parts)
    assert [visit.world for visit in scenario.visits] == {"flow_drive": [], "flow_replay": [0], "flow_menu": [0]}[scenario.name]
    for visit in scenario.visits:
        assert worlds[visit.world][-1][1] < visit.opened < visit.left and "confirm" in script.frame_at(visit.opened).pressed
        assert visit.left == script.total_ticks or script.frame_at(visit.left).pressed & {"confirm", "back"}
        assert visit.world == len(worlds) - 1 or visit.left < worlds[visit.world + 1][0][0]
        calls, in_menu, views, huds = [], False, 0, 0
        for tick in range(visit.opened + 1, visit.left):
            pressed = script.frame_at(tick).pressed
            assert len(pressed) <= 1
            if in_menu:
                if pressed & {"confirm", "pause", "back"}:
                    calls.append((tick, flow_scenarios.CLOSE_MENU))
                    in_menu = False
                continue
            calls += [(tick, *REPLAY_CALLS[name]) for name in pressed if name in REPLAY_CALLS]
            in_menu, views, huds = "pause" in pressed, views + ("view" in pressed), huds + ("shift_up" in pressed)
        assert tuple(calls) == visit.calls
        if visit.left == script.total_ticks:
            assert (REPLAY_CAMERAS[views % len(REPLAY_CAMERAS)], huds % 2 == 1) == (scenario.camera, scenario.hud)


@EACH
def test_flow_scenarios_the_sounds_are_counted_over_every_world(scenario):
    # 鳴らす音の数の参照（道具 run の確かめ audio）。画面の状態を通した、アプリと同じ流し方（世界を進めなかった更新は、リプレイの音の値か、None）と、同じ数になる。
    flow, script, model, want = input_reference.make_flow(), script_of(scenario), AudioModel(audio_reference.audio_values()), []
    samples = replay_ticks = 0
    for tick in range(script.total_ticks):
        held, volume = flow.held_ticks, flow.sfx_volume
        flow.step(script.frame_at(tick))
        samples += flow.sfx_volume != volume  # アプリが、試しに1つ鳴らす更新
        shifts = tuple(event for event in flow.events if event.kind in GEAR_EVENTS)
        replay_ticks += flow.replay_heard() is not None
        want.append(model.request(flow.replay_heard()) if flow.held_ticks != held else model.step(heard_from(flow.session, shifts)))
    listener = audio_reference.Listener(None, scenario.samples)
    flow_scenarios.reference(scenario, script, None, listener)
    report = listener.report()
    assert report["samples"] == samples == (1 if scenario is MENU else 0)
    assert listener.replay_ticks == replay_ticks == scenario.replay_ticks
    assert report["engine"] == sum(frame.engine is not None for frame in want) == script.total_ticks - scenario.held_ticks + scenario.replay_ticks
    assert report["effects"] == {name: sum(frame.effect is not None and frame.effect.name == name for frame in want) for name in ("shift", "contact")}
    skids = [frame.tyre is not None and frame.tyre.kind == "skid" for frame in want]
    assert (report["skid"], report["skid_starts"]) == (sum(skids), sum(now and not before for before, now in zip([False, *skids], skids))) and report["stops"] == 0
    # 前の世界か、リプレイを数え忘れると、数が違う（flow_drive だけが、どちらも通らない）。
    last_only = audio_reference.Listener()
    flow_scenarios.reference(replace(scenario, earlier=(), visits=(), camera=None), script, None, last_only)
    assert (last_only.report()["engine"] < report["engine"]) is bool(scenario.earlier or scenario.visits) is (scenario is not DRIVE)


def test_flow_scenarios_the_replay_is_heard_with_a_shift_and_the_start_of_a_skid():
    # 等速の再生の間に、変速と、スキールの鳴り始めが、1回以上ある（無ければ、再生の音の、効果音と、タイヤの音の誤りが、道具 run で見えない）。再生の分は、
    # 全部の数から、走行だけを回した数を引いたもの。
    script, whole, race = script_of(WATCH), audio_reference.Listener(), audio_reference.Listener()
    flow_scenarios.reference(WATCH, script, None, whole)
    flow_scenarios.reference(replace(WATCH, visits=(), camera=None), script, None, race)
    assert whole.report()["effects"]["shift"] - race.report()["effects"]["shift"] >= 1 and whole.report()["skid_starts"] - race.report()["skid_starts"] >= 1
    assert race.report()["effects"]["shift"] >= 1 and race.report()["skid_starts"] >= 1 and race.replay_ticks == 0


def test_flow_scenarios_the_replay_never_runs_into_an_end():
    # 台本に、端に着いて止まる所を作らない（止まった後の操作が、何も起こさなくなる）。止まっているのは、台本の一時停止と、操作のメニューの間だけ。
    # 頭出しは、1度目の「前の周」で、ラインを越えた所へ、2度目で、録った頭へ、「次の周」で、またラインを越えた所へ、飛ぶ。
    for scenario in (WATCH, MENU):
        flow, script, stopped, jumps, before = input_reference.make_flow(), script_of(scenario), [], [], 0
        for tick in range(script.total_ticks):
            frame = script.frame_at(tick)
            flow.step(frame)
            opened = flow.replay_screen
            if opened is None:
                continue
            playback = opened.playback
            assert playback.pos < playback.end
            if playback.paused and (not stopped or stopped[-1][1] != tick - 1):
                stopped.append([tick, tick])
            elif playback.paused:
                stopped[-1][1] = tick
            if flow.screen == "replay" and frame.pressed & {"up", "down"}:
                jumps.append((playback.pos - 4, before))  # 飛んだ先（続けて、1 tick進んだ後なので、その分を引く）と、飛ぶ前
            before = playback.pos
        if scenario is WATCH:
            assert stopped == [[645, 659], [1153, 1170], [1216, 1238]]  # 一時停止 → 再生、操作のメニュー、終わりの一時停止
            (line, far), (head, near), (again, _) = jumps
            assert head == 0 < line == again and far - line > 120 >= near - line > 0  # 1度目は、頭から0.5秒（120）より先で、2度目は、それより前で押す
        else:
            assert stopped == [[160, 170]] and jumps == []


def test_flow_scenarios_a_run_that_was_returned_to_the_centre_can_be_watched():
    # 録る係へ、コース中央へ戻したことも、画面の状態と同じ所で伝える（いまの筋書きには、戻した走りを観返す所が無い）。flow_drive の台本の後に、終えて、観返す手を続ける。
    down, value = [{"ticks": 2, "held": ["down"]}, {"ticks": 2}], json.loads(DRIVE.script.read_text(encoding="utf-8"))
    value["segments"] += [
        {"ticks": 2, "held": ["pause"]}, {"ticks": 2}, *down * 4, {"ticks": 2, "held": ["confirm"]}, {"ticks": 2}, *down, {"ticks": 2, "held": ["confirm"]}, {"ticks": 200},
    ]
    script, flow = input_script.parse(value), input_reference.make_flow()
    for tick in range(script.total_ticks):
        flow.step(script.frame_at(tick))
    watched = replace(DRIVE, visits=(flow_scenarios.Visit(0, 431, script.total_ticks),), camera="chase")
    want_sim, last, want_replay = flow_scenarios.reference(watched, script)
    assert flow.screen == "replay" and want_sim is None and last["tick"] == DRIVE.sim_ticks and flow.replay_screen.summary() == want_replay
    assert flow.replay_screen.playback.pos == 4 * 201 and flow.replay_screen.playback.made.events


def test_flow_scenarios_a_run_too_short_to_watch_is_an_error_of_the_table():
    # 1秒に満たない走りを観返す筋書きは、作れない（黙って、リプレイの無い参照を返さない）。
    with pytest.raises(ValueError, match="too short to watch"):
        flow_scenarios.reference(replace(WATCH, parts=((29, 80, 29),)), script_of(WATCH))


def test_flow_scenarios_drive_chooses_the_car_the_transmission_and_the_assist():
    default = input_reference.app_start()
    assert DRIVE.start.car == "shirogane" and DRIVE.start.options == replace(default.options, assist=False, transmission="MT")
    assert MENU.start == default
    assert DRIVE.start.track == default.track
    assert WATCH.start == replace(default, car="tsubame", options=replace(default.options, assist=False))


def test_flow_scenarios_menu_goes_through_every_screen():
    _, screens = play(MENU)
    order = [name for index, name in enumerate(screens) if index == 0 or name != screens[index - 1]]
    assert order == [
        "title", "select", "race", "pause", "result", "replay", "replay_menu", "result", "race", "pause", "race", "pause", "race", "pause", "options", "pause", "race",
    ]
    assert set(order) == set(FLOW_SCREENS)


def test_flow_scenarios_menu_changes_the_control_settings_of_the_running_world():
    # 替えた段階が、同じ世界の走りに出る。差し替えなければ（値を引き直さなければ）、参照の要約が違う。いっぱいに踏むと、応答カーブの段階は、値に出ない
    # （台本が、替えた後に、半端な量で踏む訳）。
    script, change = script_of(MENU), flow_scenarios.CHANGE
    default = input_reference.app_start()
    assert MENU.start == default and MENU.end_start.options == replace(default.options, analog_levels=(3, 3, 3, 3, 3, 2, 3, 3)) and MENU.sfx_volume == 7
    assert DRIVE.end_start == DRIVE.start and DRIVE.sfx_volume == 8 == input_reference.APP_SFX_VOLUME == profile.Settings().sfx_volume
    want, never = (
        flow_scenarios.reference(scenario, script)[0] for scenario in (MENU, replace(MENU, parts=tuple(part for part in MENU.parts if part != change)))
    )
    assert want["input_digest"] == never["input_digest"] and want["odometer_mm"] < never["odometer_mm"]  # 段階3は、半端な踏み方で、弱い
    after = MENU.parts[MENU.parts.index(change) + 1]
    assert {script.frame_at(tick).throttle_analog for tick in range(*after[:2])} == {0.0, 0.6}


def test_flow_scenarios_the_return_moves_the_car_back_to_the_centre():
    # 戻す前は、中央から4 m あまり離れている。戻した後は、中央をまっすぐ走る。戻さなければ、下限を満たさない。
    script = script_of(DRIVE)
    before, _, _ = flow_scenarios.reference(replace(DRIVE, parts=DRIVE.parts[:1]), script)
    assert before["lateral_mm"] > 4_000
    never, _, _ = flow_scenarios.reference(replace(DRIVE, parts=(DRIVE.parts[0], DRIVE.parts[2])), script)
    assert any("lateral_mm" in line for line in fingerprint.floor_problems(DRIVE, never))


def test_flow_scenarios_a_car_that_does_not_go_is_below_the_floors():
    # 踏み直しが効かなければ（アクセルが、ずっと0）、走った距離の下限を満たさない。
    script = script_of(DRIVE)
    still, _, _ = flow_scenarios.reference(replace(DRIVE, parts=tuple(part if part == flow_scenarios.RETURN else (*part[:2], part[1]) for part in DRIVE.parts)), script)
    assert still["odometer_mm"] < 1_000 and any("odometer_mm" in line for line in fingerprint.floor_problems(DRIVE, still))


def test_flow_scenarios_watching_a_car_that_does_not_go_is_below_the_floors():
    # 止まった車を観返しても、回分の数は、同じになる。下限は、最後に走った世界の要約で見る（結果に、世界は無い）。
    script, (first, end, _) = script_of(WATCH), WATCH.parts[0]
    want_sim, last, want_replay = flow_scenarios.reference(replace(WATCH, parts=((first, end, end),)), script)
    assert want_sim is None and want_replay["count"] == WATCH.replay_count and want_replay["rolled_mm"] == 0
    assert [line.split("：")[1].split(" ")[0] for line in fingerprint.floor_problems(WATCH, last)] == ["odometer_mm"]
    assert fingerprint.floor_problems(WATCH, None) != []  # 結果の sim（null）で見ると、正しい走りでも、いつも落ちる


@pytest.mark.parametrize("button", ["confirm", "left", "right", "up", "down", "view", "shift_up", "pause"])
def test_flow_scenarios_replay_notices_a_button_that_does_nothing(button):
    # ボタンが1つ効かなければ、道具の側に書いた数か、参照の、どれかが違う。
    want_sim, _, want_replay = flow_scenarios.reference(WATCH, script_of(WATCH))
    want = (WATCH.screen, WATCH.held_ticks, want_sim, WATCH.recoveries, want_replay, WATCH.replay_ticks)
    assert watched() == want
    assert watched(lambda tick, frame: replace(frame, held=frame.held - {button}, pressed=frame.pressed - {button})) != want


def test_flow_scenarios_replay_notices_every_press_that_is_lost():
    # 台本の、押した瞬間の、どれか1つだけが届かなくても、違う（2度の「前の周」の片方だけ、など、後の操作に隠れて、同じ終わりにならない）。
    script = script_of(WATCH)
    want_sim, _, want_replay = flow_scenarios.reference(WATCH, script)
    want = (WATCH.screen, WATCH.held_ticks, want_sim, WATCH.recoveries, want_replay, WATCH.replay_ticks)
    presses = [tick for tick in range(script.total_ticks) if script.frame_at(tick).pressed]
    assert len(presses) == 32
    assert [lost for lost in presses if watched(lambda tick, frame, lost=lost: replace(frame, pressed=frozenset()) if tick == lost else frame) == want] == []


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
        flow_scenarios.reference(scenario, script)[0]
        for scenario in (DRIVE, replace(DRIVE, parts=tuple(part if part == flow_scenarios.RETURN else (*part[:2], part[0]) for part in DRIVE.parts)))
    )
    assert masked["tick"] == unmasked["tick"] and masked["odometer_mm"] < unmasked["odometer_mm"] and masked["input_digest"] != unmasked["input_digest"]


@EACH
def test_flow_scenarios_scripts_reach_the_end_with_nothing_left_to_press(scenario):
    # 回すtick数は、台本の合計。台本を過ぎた後は、何も押さない。
    value, script = input_reference.load_script(scenario.script)
    assert script.total_ticks == sum(segment["ticks"] for segment in value["segments"]) and script.frame_at(script.total_ticks) == NEUTRAL
    assert json.loads(scenario.script.read_text(encoding="utf-8")) == value
