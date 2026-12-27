"""リプレイの画面（cp_core.replay_screen の ReplayScreen と replay_action、cp_core.flow の画面 replay と replay_menu）のテスト。Pyxelは使わない。

見ること：開き方と抜け方、10個のボタンのすること、1押しで2つ起きないこと、操作のメニューの開け閉め（6つの速さで、続きから動く）、タブが隠れたとき、
リプレイの間に、世界、直前の走り、設定が動かないこと、音の値、表示用の値と、HUDの値（走行中の値と、録った全tickで比べる）。
画面の移り変わりの表は tests/test_flow.py、3Dの絵の値は tests/test_shown.py と tests/test_replay_picture.py、再生そのものは tests/test_playback.py。
"""
import json

import pytest

import input_reference
import scripted
from cp_app.web_bridge import HiddenTab
from cp_core import audio_model, replay, views
from cp_core.camera import BUMPER, CHASE, REPLAY_CAMERAS, VIEWS
from cp_core.flow import Flow
from cp_core.input_frame import NEUTRAL, InputFrame
from cp_core.playback import NORMAL, SPEEDS, Playback
from cp_core.profile import Settings
from cp_core.replay_screen import ReplayScreen, replay_action
from cp_core.views import CourseMap, ReplayMenuView, ReplayView
from test_flow import FINISH, GAS, Kept, at, cursor, hold, key_frame, make, pressing, tap
from test_playback import DATA, SCENARIOS, VALUES, Gaps, check_hud, check_hud_of_the_car, run_of

EVERY_SPEED = pytest.mark.parametrize("speed", range(len(SPEEDS)))


# --- 動かす道具 ---
def screen_of(made: Flow) -> ReplayScreen:
    """開いているリプレイの画面の中身。"""
    return made._replay


def state_of(made: Flow) -> tuple:
    """リプレイの画面の、(速さの番号, 再生位置, 止まっているか, カメラ, HUD)。"""
    screen = screen_of(made)
    return screen.playback.speed, screen.playback.pos, screen.playback.paused, screen.camera, screen.hud


def replay_view(made: Flow) -> ReplayView:
    """リプレイの画面の、表示用の値（操作のメニューの下でも）。"""
    name, view = made.view()[0]
    assert name == "replay" and type(view) is ReplayView
    return view


def playing(speed: int = NORMAL, pos: int = 200, paused: bool = False) -> Flow:
    """リプレイの画面で、決めた速さ、位置、止まっているか。速さは、左右で替える。"""
    made = at("replay")
    playback = screen_of(made).playback
    playback.seek(300)  # 替えている間に、端へ着いて止まらない所
    while playback.speed != speed:
        made.step(pressing("right" if speed > playback.speed else "left"))
    if paused:
        playback.pause()
    playback.seek(pos)
    assert state_of(made) == (speed, pos, paused, CHASE, False)
    return made


def finished(ticks: int = 120, **kwargs) -> Flow:
    """ticks だけ走って終えた、リザルト。"""
    return tap(hold(make(start=input_reference.app_start(), **kwargs), GAS, ticks), *FINISH)


# --- 入口 ---
def test_replay_screen_opens_at_the_head_at_the_normal_speed_from_the_first_camera():
    made = tap(finished(), "down")
    assert cursor(made) == "replay"
    held = made.held_ticks
    made.step(pressing("confirm"))
    assert (made.screen, made.session, made.events, made.held_ticks) == ("replay", None, (), held + 1)
    assert state_of(made) == (NORMAL, 0, False, CHASE, False) and made.replay_heard() is None  # 開いた更新では、進めない。音なし
    view = replay_view(made)
    assert (view.camera, view.speed, view.paused, view.pos_ms, view.lap, view.hud) == ("chase", 4, False, 0, 1, None)
    assert view.length_ms == (made.last_replay.count - 1) * 50 > 1900
    assert REPLAY_CAMERAS == ("chase", "bumper") and screen_of(made).playback.end == (made.last_replay.count - 1) * 12
    # 次の更新から、等速で進む。どの更新も、世界を進めなかった更新に数える。
    for tick in range(1, 40):
        made.step(NEUTRAL)
        assert (screen_of(made).playback.pos, made.held_ticks, made.events) == (4 * tick, held + 1 + tick, ())


@pytest.mark.parametrize("leave", [("back",), ("pause", "down", "confirm")], ids=["back", "exit"])
def test_replay_screen_goes_back_to_the_row_it_was_opened_from_and_starts_over_next_time(leave):
    made = tap(finished(), "down", "confirm", "view", "shift_up", "right", "right")
    assert state_of(made)[0] == 5 and state_of(made)[3:] == (BUMPER, True)
    before = made.last_replay
    tap(made, *leave)
    assert made.screen == "result" and cursor(made) == "replay" and made._replay is None  # REPLAY を選んだまま
    assert made.last_replay is before
    made.step(pressing("confirm"))
    assert state_of(made) == (NORMAL, 0, False, CHASE, False)  # 頭から、等速、始めのカメラ、HUDなし
    # 抜けた後も、AGAIN で走れて、次は、新しい走りが出る。
    tap(made, "back", "up", "confirm")
    assert made.screen == "race" and made.session is not None
    tap(hold(made, GAS, 200), *FINISH, "down", "confirm")
    assert made.last_replay is not before and screen_of(made).playback.end == (made.last_replay.count - 1) * 12 > 12 * 60


def test_replay_screen_is_offered_only_for_the_run_that_was_just_finished():
    # 1秒に満たない走り：録れていないので、並ばない。
    for made in (at("result"), finished(50)):
        assert made.last_replay is None and made.view()[0][1].replay is False
        tap(made, "down")
        assert cursor(made) == "title"
    # 前の走りが、直前の走りとして残っていても、いま終えた走りが短ければ、並ばない（別の走りのリザルトから、前の走りが出る、を作らない）。
    made = finished()
    assert made.view()[0][1].replay is True
    first = made.last_replay
    tap(made, "confirm")
    hold(made, GAS, 40)
    tap(made, *FINISH)
    assert made.last_replay is first and made.view()[0][1].replay is False
    tap(made, "down", "confirm")
    assert made.screen == "title"
    # 20回分ちょうどから、並ぶ。
    for ticks, offered in ((56, False), (57, True)):
        assert finished(ticks).view()[0][1].replay is offered, ticks


def test_replay_screen_draws_the_map_of_the_course_of_the_replay_without_a_world():
    # 略図の元は、いま持っているものを使う。リプレイのコースが違えば、作り直す（世界は、無い）。
    made = finished()
    course = made._course
    tap(made, "down", "confirm", "shift_up")
    assert made._course is course and replay_view(made).hud.course is course.view
    made = tap(hold(make(start=scripted.LAP.start), GAS, 90), *FINISH, "down")
    assert made.session is None and made._course.track_id == "test_loop"
    made._last_replay = run_of("akane_2400").replay
    tap(made, "confirm", "shift_up")
    assert made._course.track_id == "akane_short" and replay_view(made).hud.course == CourseMap(run_of("akane_2400").sim.track).view
    # 次の走行は、その世界のコースで作り直す。
    tap(made, "back", "up", "confirm")
    assert made.screen == "race" and made._course.track_id == made.session.track_id == "test_loop"


# --- 操作 ---
def test_replay_screen_picks_one_thing_per_tick_in_a_fixed_order():
    order = ("back", "pause", "confirm", "view", "shift_up", "up", "left")
    for index, name in enumerate(order):
        assert replay_action(frozenset(order[index:])) == name
    # 逆向きの2つが同時なら、その2つは無かったことにする。もう片方の向きは、効く。
    assert replay_action(frozenset({"up", "down"})) is replay_action(frozenset({"left", "right"})) is None
    assert replay_action(frozenset({"up", "down", "right"})) == "right" and replay_action(frozenset({"left", "right", "down"})) == "down"
    assert replay_action(frozenset()) is None and replay_action(frozenset({"shift_down"})) is None  # A と Y は、段3に空けてある


@pytest.mark.parametrize("button, want", [
    ("confirm", (NORMAL, 200, True, CHASE, False)),  # 止める
    ("view", (NORMAL, 204, False, BUMPER, False)), ("shift_up", (NORMAL, 204, False, CHASE, True)),  # 操作した更新でも、再生は進む
    ("shift_down", (NORMAL, 204, False, CHASE, False)),  # 何もしない
    ("up", (NORMAL, 4, False, CHASE, False)), ("down", (NORMAL, 347, False, CHASE, False)),  # 録った頭と、周の始まり（343）へ。飛んだ更新でも、続けて進む
    ("left", (NORMAL - 1, 202, False, CHASE, False)), ("right", (NORMAL + 1, 208, False, CHASE, False)),
])
def test_replay_screen_each_button_does_its_one_thing(button, want):
    # 画面が替わる2つ（back、pause）は、tests/test_flow.py の表。
    made = tap(finished(121), "down", "confirm")
    assert screen_of(made).playback.end == 480 and [event[:3] for event in made.last_replay.events] == [(85, 130, replay.START)]
    screen_of(made).playback.seek(200)
    made.step(pressing(button))
    assert made.screen == "replay" and state_of(made) == want
    # 押し続けても、2度目は起きない。1 tickごとに見る（カメラとHUDは、2度替わると、元へ戻る）。
    screen_of(made).playback.pause()
    before = state_of(made)
    for tick in range(30):
        made.step(InputFrame(held=frozenset({button})))
        assert state_of(made) == before, tick


def test_replay_screen_the_camera_goes_round_and_the_play_button_starts_again_from_the_end():
    made = playing()
    seen = []
    for _ in range(3):
        made.step(pressing("view"))
        seen.append(replay_view(made).camera)
    assert seen == ["bumper", "chase", "bumper"]
    tap(made, "down", "down")  # 周の始まりへ、終わりへ。終わりでは、止まる
    assert replay_view(made).paused and replay_view(made).pos_ms == replay_view(made).length_ms
    made.step(pressing("left"))  # 前へ進む速さのままなら、速さだけが替わる
    assert (replay_view(made).speed, replay_view(made).paused) == (2, True)
    tap(made, "left", "left")  # 巻き戻しまで替えると、それだけで動く
    assert (replay_view(made).speed, replay_view(made).paused) == (-8, False)
    made.step(pressing("confirm"))  # 再生は、等速で
    assert replay_view(made).speed == 4 and replay_view(made).paused is False
    tap(made, "down", "down")
    made.step(pressing("confirm"))  # 終わりからは、頭から
    assert (screen_of(made).playback.pos, replay_view(made).paused) == (4, False)


@pytest.mark.parametrize("key, screens, paused", [
    # Enter と START は、ポーズと決定の両方。リプレイでは、メニューを開くだけ（再生のボタンは、効かない）。メニューでは、選んでいる項目の決定が先。
    ("KEY_RETURN", ("replay_menu", "replay", "replay_menu"), (True, False, True)), ("GAMEPAD1_BUTTON_START", ("replay_menu", "replay", "replay_menu"), (True, False, True)),
    # Esc は、ポーズと戻るの両方。リプレイでは、抜けるだけ。
    ("KEY_ESCAPE", ("result",), ()), ("KEY_X", ("result",), ()), ("GAMEPAD1_BUTTON_B", ("result",), ()),
    ("KEY_Z", ("replay",) * 3, (True, False, True)), ("GAMEPAD1_BUTTON_A", ("replay",) * 3, (True, False, True)),
])
def test_replay_screen_one_press_of_a_shared_key_does_one_thing(key, screens, paused):
    made, frame = playing(), key_frame(key)
    for index, screen in enumerate(screens):
        made.step(frame)
        assert made.screen == screen
        hold(made, InputFrame(held=frame.held), 5)  # 押したまま
        assert made.screen == screen
        if screen != "result":
            assert (screen_of(made).playback.paused, screen_of(made).playback.speed) == (paused[index], NORMAL)
        made.step(NEUTRAL)


@pytest.mark.parametrize("key", ["KEY_RETURN", "GAMEPAD1_BUTTON_START", "KEY_Z", "GAMEPAD1_BUTTON_A"])
def test_replay_menu_decides_the_picked_item_with_every_key_of_the_decision(key):
    made = playing()
    made.step(pressing("pause"))
    assert made.view()[1] == ("replay_menu", ReplayMenuView(cursor="resume"))
    made.step(pressing("down"))
    assert cursor(made) == "exit" and made.screen == "replay_menu"
    made.step(key_frame(key))
    assert made.screen == "result" and cursor(made) == "replay"
    # メニューの Esc は、メニューを閉じるだけ（リザルトまでは、抜けない）。
    made = playing()
    made.step(pressing("pause"))
    made.step(key_frame("KEY_ESCAPE"))
    assert made.screen == "replay"


@pytest.mark.parametrize("button", ["left", "right", "view", "shift_up", "shift_down", "up"])
def test_replay_menu_leaves_the_playback_alone(button):
    made = playing()
    made.step(pressing("pause"))
    before = state_of(made)
    tap(made, button)
    assert made.screen == "replay_menu" and state_of(made) == before


# --- 操作のメニューの開け閉め ---
@EVERY_SPEED
@pytest.mark.parametrize("close", ["confirm", "back", "pause"])
def test_replay_menu_stops_the_playback_and_it_goes_on_at_the_same_speed(speed, close):
    made = playing(speed)
    made.step(pressing("pause"))
    assert made.screen == "replay_menu" and state_of(made) == (speed, 200, True, CHASE, False) and made.replay_heard() is None
    hold(made, NEUTRAL, 30)
    assert state_of(made)[:3] == (speed, 200, True) and replay_view(made).speed == SPEEDS[speed]
    made.step(pressing(close))
    assert made.screen == "replay" and state_of(made) == (speed, 200, False, CHASE, False) and made.replay_heard() is None  # 閉じた更新では、進めない
    made.step(NEUTRAL)
    assert state_of(made)[:3] == (speed, 200 + SPEEDS[speed], False)


@EVERY_SPEED
@pytest.mark.parametrize("pos", [0, 200])
def test_replay_menu_leaves_what_stood_still_standing_still(speed, pos):
    made = playing(speed, pos, paused=True)
    for _ in range(2):  # 2度開け閉めしても
        tap(made, "pause", "back")
        assert made.screen == "replay" and state_of(made)[:3] == (speed, pos, True)
    made.step(pressing("confirm"))  # 再生は、いつでも効く
    assert state_of(made)[:3] == (NORMAL, pos + 4, False)


# --- タブが隠れたとき ---
@EVERY_SPEED
def test_replay_screen_stops_when_the_tab_is_hidden_and_waits_for_the_play_button(speed):
    made = playing(speed)
    assert made.request_pause() is True and state_of(made)[:3] == (speed, 200, True) and made.screen == "replay"
    assert made.request_pause() is False  # もう止まっている
    hold(made, NEUTRAL, 10)
    tap(made, "pause", "back")  # メニューを開け閉めしても、動き出さない（止めたのは、メニューではない）
    assert state_of(made)[:3] == (speed, 200, True)
    made.step(pressing("confirm"))
    assert state_of(made)[:3] == (NORMAL, 204, False)


def test_replay_screen_hiding_the_tab_under_the_menu_changes_nothing():
    made = playing(5)
    made.step(pressing("pause"))
    made.step(pressing("down"))
    assert made.request_pause() is False and cursor(made) == "exit" and made.screen == "replay_menu"
    tap(made, "back")
    assert made.screen == "replay" and state_of(made)[2] is False  # 開く前に動いていたので、続く


def test_replay_screen_the_signal_of_the_hidden_tab_empties_the_press_of_the_tick_that_stopped_it():
    # 決定を押しながら戻った人の再生が、止まらずに（止まって、すぐ動いて）見えないように。止まっていたときは、押したとおりに効く。
    made, tab = playing(), HiddenTab(lambda: None)
    tab.hide()
    frame = tab.frame_for(made, pressing("confirm"))
    assert frame.pressed == frozenset() and frame.held == {"confirm"}
    made.step(frame)
    assert state_of(made)[:3] == (NORMAL, 200, True) and made.replay_heard() is None
    tab.hide()
    frame = pressing("confirm")
    assert tab.frame_for(made, frame) is frame


# --- 動かないもの ---
def test_replay_screen_touches_neither_the_world_nor_the_last_run_nor_the_settings():
    kept, read = Kept(), Settings(view="chase")
    made = tap(finished(settings=read, keep=kept), "down", "confirm")
    last = made.last_replay
    for names in (("view",), ("shift_up", "right"), ("pause", "back"), ("left", "left", "confirm"), ("up", "down"), ("view", "view")):
        tap(made, *names)
        assert (made.screen, made.session, made.last_replay, made.viewpoint, made.pedals) == ("replay", None, last, "chase", "trigger")
    assert screen_of(made).camera == BUMPER and kept.calls == []
    # リプレイのカメラは、走行の視点にも、保存する設定にも、入らない。
    tap(made, "back", "back", "confirm")
    assert made.screen == "race" and made.viewpoint == "chase" in VIEWS and [settings.view for settings, _ in kept.calls] == ["chase"]


# --- 音 ---
def recorded_flow() -> Flow:
    """アカネ・ショートの筋書きを、画面の状態に通して、終えた所（リザルトで、REPLAY を選んでいる）。"""
    made, script = make(start=scripted.AKANE.start), scripted.script_of(scripted.AKANE)[1]
    for tick in range(scripted.AKANE.ticks):
        made.step(script.frame_at(tick))
    return tap(made, *FINISH, "down")


def test_replay_screen_is_heard_as_the_playback_that_is_stepped_directly():
    made = recorded_flow()
    made.step(pressing("confirm"))
    assert made.screen == "replay" and made.replay_heard() is None
    direct, kinds, count = Playback(made.last_replay, DATA), set(), 0
    model = audio_model.AudioModel(VALUES)
    while not direct.paused:
        made.step(NEUTRAL)
        direct.step()
        heard = made.replay_heard()
        assert heard == direct.heard() is not None
        frame = model.request(heard)
        kinds |= {frame.effect and frame.effect.name, frame.tyre and frame.tyre.kind}
        count += 1
    assert count == 3 * (made.last_replay.count - 1) and {"shift", "skid"} <= kinds
    made.step(NEUTRAL)
    assert made.replay_heard() is None  # 終わりで止まった後


@pytest.mark.parametrize("names, heard", [
    (("confirm",), [False]), (("confirm", "confirm"), [False, True]), (("right",), [False]), (("right", "left"), [False, True]), (("left",), [False]),
    (("view",), [True]), (("shift_up",), [True]), (("shift_down",), [True]), (("down", "down"), [True, False]), (("up",), [True]),
    (("pause",), [False]), (("pause", "back"), [False, False]), (("pause", "down"), [False, False]), (("back",), [False]), (("pause", "down", "confirm"), [False] * 3),
])
def test_replay_screen_is_silent_on_every_update_that_does_not_go_on_at_the_normal_speed(names, heard):
    made = playing()
    made.step(NEUTRAL)
    assert made.replay_heard() is not None
    seen = []
    for name in names:
        made.step(pressing(name))
        seen.append(made.replay_heard() is not None)
    assert seen == heard
    if made.screen == "replay_menu":
        hold(made, NEUTRAL, 3)
        assert made.replay_heard() is None
    for other in ("title", "select", "result", "race", "pause", "options"):  # リプレイの画面のほかでは、いつも音なし（走行の音は、世界から、アプリが作る）
        assert at(other).replay_heard() is None


# --- 表示用の値 ---
@pytest.mark.parametrize("name", SCENARIOS)
def test_replay_screen_shows_the_hud_of_the_race_on_every_tick(name):
    # HUDの値を、走行中の値と、録った全tickで比べる。比べ方と線は、再生のテストと同じ（周の番号、時刻の種類、ベスト、差、終えた周のラップは、同じ。いまの周の時間は
    # 1 ms まで）。帯の周の番号と時刻も、ここで見る。
    run, gaps = run_of(name), Gaps()
    screen = ReplayScreen(run.replay, DATA)
    screen.step("shift_up")
    screen.step("up")  # 頭へ戻して、HUDを出したまま
    assert screen.hud and screen.playback.pos == 4
    for tick in range(1, run.last + 1):
        assert screen.playback.pos == 4 * tick
        view = screen.view(run.course)
        assert view.lap == view.hud.lap == run.rows[tick].view.lap and view.pos_ms == tick * 1000 // 60 and view.length_ms == run.last * 1000 // 60
        assert view.paused is (tick == run.last)
        check_hud(gaps, run, tick, view.hud)
        check_hud_of_the_car(gaps, run, tick, view.hud)
        screen.step(None)
    assert gaps.over() == {} and gaps.counts["HUDの周、時刻の種類、ベスト、差"] == run.last and gaps.counts["HUDの略図の点"] == run.last
    if name == "lap_2700":  # 周を終えて、番号が進み、終えた周のラップが出る所まで
        assert {row.view.lap for row in run.rows} == {1, 2} and any(row.done for row in run.rows)


# --- 要約（アプリの、検証の結果 replay。道具が、参照と照らす） ---
def test_replay_screen_sums_up_what_is_open_and_not_the_last_run():
    made = playing(speed=NORMAL, pos=200)
    opened, moment = screen_of(made), screen_of(made).playback.moment()
    assert made.replay_screen is opened and opened.playback.made is made.last_replay
    seen = opened.summary()
    assert seen == {
        "car": "kazane", "track": "akane_short", "count": made.last_replay.count, "content_crc": made.last_replay.content_crc, "pos": 200, "end": opened.playback.end,
        "speed": 4, "paused": False, "camera": "chase", "hud": False,
        "x_mm": round(moment.car.x * 1000), "z_mm": round(moment.car.z * 1000), "rolled_mm": round(moment.rolled * 1000),
    }
    assert json.loads(json.dumps(seen)) == seen and seen["rolled_mm"] > 0  # JSONに、そのまま書ける（tuple も、数のクラスも、入らない）
    # 直前の走りが、開いている物と別の物になっても、開いている物の値のまま（写していると、別の物を開いていても、道具の照らしに合う）。
    made._last_replay = run_of("akane_2400").replay
    assert opened.summary() == seen
    # 操作の結果が、出る。速さは、番号でなく、1 tickに進む量。操作のメニューの下でも、読める。抜けると、もう無い。
    tap(made, "view", "shift_up", "right", "pause")
    after = made.replay_screen.summary()
    assert (after["speed"], after["paused"], after["camera"], after["hud"]) == (8, True, "bumper", True) and after["pos"] > 200 and made.screen == "replay_menu"
    tap(made, "down", "confirm")
    assert made.screen == "result" and made.replay_screen is None


def test_replay_screen_stops_the_lap_number_at_the_widest_value():
    whole = run_of("akane_2400").replay
    head = replay.Head(5000, None, (), (0, 0), True)
    screen = ReplayScreen(replay.Replay(**{name: getattr(whole, name) for name in replay.Replay.__slots__} | {"head": head, "events": ()}), DATA)
    assert screen.view(CourseMap(run_of("akane_2400").sim.track)).lap == 999 == views.COUNT_MAX
