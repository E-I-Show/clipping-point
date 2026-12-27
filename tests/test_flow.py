"""画面の状態（cp_core.flow）のテスト。Pyxelは使わない。

Flow：タイトルから、選択、走行、ポーズ、操作設定、リザルトまで、入力フレームだけで回す。画面の移り変わりの全部、1押しで2つ起きないこと、離すまで0、
端で止まるカーソル、世界を進めるtickと進めないtick、出来事、視点、保存の係を呼ぶ時、開始の指定。操作設定（行と値、PRESET、替えた値が効く時、開いたときの扱い）。
HUDのために Flow が持つ物（終えた周のタイム、逆向きの数え、略図）。リプレイ（録る係へのつなぎ込みと、直前の走り）。リプレイの画面の操作は tests/test_replay_screen.py、
3Dの絵が読む値（Flow.shown()）は tests/test_shown.py。
開発用の表示 debug の値（cp_core.views）：表示用の値の型、世界から車の値を作る所、測った値を、表示の桁に収める所。ほかの画面の、表示用の値は
tests/test_views.py。
既定の開始の指定（default_start）は tests/test_options.py。
"""
import dataclasses
import functools
import math

import pytest

import audio_reference
import input_reference
import scripted
from cp_app.input_pyxel import BRAKE_KEYS, BUTTON_KEYS, THROTTLE_KEYS
from cp_core import audio_model, camera, controls, flow, race, replay, views
from cp_core.flow import SCREEN_NAMES, Flow, GearEvent
from cp_core.input_frame import BUTTONS, NEUTRAL, InputFrame
from cp_core.options import PEDALS
from cp_core.profile import VIEWS, ControlSettings, Settings
from cp_core.storage import NOTICE_NOT_SAVED, NOTICES
from cp_core.vehicle import REVERSE
from cp_core.views import (
    PERF_FIELDS, PERF_NOT_MEASURED, CarView, DebugView, OptionsView, PauseView, PerfView, RaceView, ReplayMenuView, ReplayView, ResultView, SelectView, TitleView,
    car_view,
)

CAR = CarView(speed_kmh=87, gear=3, rpm=5200, x_dm=1234, z_dm=-56, surface="asphalt", abs_active=False, tcs_active=True, counter=False)
# 処理時間の値。更新1回が平均0.3 ms、最大1.2 ms。実描画1回が平均2.4 ms、最大4.1 ms。毎秒60回と30回。起動に1.2秒。PAGE は、測れていない。
PERF = PerfView(3, 12, 24, 41, 600, 300, 12, None)
GAS, BRAKE = InputFrame(throttle_digital=1), InputFrame(brake_digital=1)
# キー Z（コントローラーの A）と X（B）を、押し続けているとき。ペダルのデジタル値と、メニューのボタンの、両方が立つ。
Z_KEY, X_KEY = InputFrame(throttle_digital=1, held=frozenset({"confirm"})), InputFrame(brake_digital=1, held=frozenset({"back"}))
DATA = input_reference.load_data()
# 走行から、ポーズを開いて、OPTIONS、FINISH、TITLE を選ぶまでの操作。
TO_OPTIONS, FINISH, TO_TITLE = (("pause", *["down"] * downs, "confirm") for downs in (3, 4, 5))


# --- Flow を動かす道具 ---
def make(settings: Settings = Settings(), notice: str = "", start=None, keep=lambda settings, controls: "") -> Flow:
    return Flow(DATA, input_reference.nothing_saved(None, settings, notice), keep, start)


def pressing(*names: str, **values) -> InputFrame:
    """ボタンを押した瞬間の入力フレーム。"""
    return InputFrame(held=frozenset(names), pressed=frozenset(names), **values)


def tap(made: Flow, *names: str) -> Flow:
    """ボタンを、1つずつ、順に押して離す。"""
    for name in names:
        made.step(pressing(name))
        made.step(NEUTRAL)
    return made


def hold(made: Flow, frame: InputFrame, ticks: int) -> Flow:
    for _ in range(ticks):
        made.step(frame)
    return made


def key_frame(key: str) -> InputFrame:
    """キー（かコントローラーのボタン）1つの、押した瞬間の入力フレーム。割り当ては、入力アダプタの表（cp_app/input_pyxel.py）から引く。"""
    names = [name for name, keys in BUTTON_KEYS.items() if key in keys]
    return pressing(*names, throttle_digital=int(key in THROTTLE_KEYS), brake_digital=int(key in BRAKE_KEYS))


def at(screen: str) -> Flow:
    """その画面まで進めた Flow。走行は、選択から始めて、10 tick進めた所。操作設定は、ポーズから開いた所（タイトルから開く道は、操作設定のテスト）。リザルトは、
    1秒に満たない走りの後（REPLAY が並ばない形）。"""
    made = make()
    route = {"title": (), "select": ("confirm",), "race": ("confirm", "confirm"), "pause": ("confirm", "confirm", "pause")}
    if screen in ("replay", "replay_menu"):  # リプレイは、1秒より長く走ってから
        return tap(hold(at("race"), GAS, 120), *FINISH, "down", "confirm", *(("pause",) if screen == "replay_menu" else ()))
    if screen in ("result", "options"):
        return tap(at("race"), *{"result": FINISH, "options": TO_OPTIONS}[screen])
    tap(made, *route[screen][:2])
    if screen in ("race", "pause"):
        hold(made, NEUTRAL, 10)
    tap(made, *route[screen][2:])
    assert made.screen == screen
    return made


def cursor(made: Flow) -> str:
    """いちばん上の画面の、カーソル。"""
    name, view = made.view()[-1]
    assert name == made.screen
    return view.cursor


# --- 作り方と、始まり ---
def test_flow_starts_on_the_title_with_no_world():
    made = make()
    assert (made.screen, made.session, made.events, made.held_ticks, made.pedals) == ("title", None, (), 0, "trigger")
    assert made.view() == (("title", TitleView(cursor="time_attack", notice="")),)
    assert flow.FLOW_SCREENS == ("title", "select", "options", "race", "pause", "result", "replay", "replay_menu")
    assert SCREEN_NAMES == (*flow.FLOW_SCREENS, "debug")  # debug は、アプリが差し替える。Flow の画面ではない


def test_flow_needs_what_was_read_and_the_way_to_keep_it():
    saved = input_reference.nothing_saved()
    for args in ((DATA,), (DATA, saved)):  # 保存の係は、省けない（渡し忘れて、黙って保存しない、を作らない）
        with pytest.raises(TypeError):
            Flow(*args)
    for read, keep in ((None, print), (Settings(), print), (saved.controls, print), (saved, None), (saved, "")):
        with pytest.raises(TypeError):
            Flow(DATA, read, keep)
    with pytest.raises(TypeError):
        make().step(None)
    with pytest.raises(TypeError):
        make().step({"pressed": ["confirm"]})


def test_flow_the_notice_goes_to_every_menu_but_the_pause():
    made = make(notice=NOTICES[0])
    seen = {}
    for name in ("confirm", "confirm", *TO_OPTIONS, "back", "back", *FINISH, "down", "confirm", "pause"):
        seen.update(made.view())
        if made.screen == "race":
            hold(made, GAS, 80)  # リプレイの画面まで進めるように、1秒より長く走る
        tap(made, name)
    seen.update(made.view())
    assert set(seen) == set(flow.FLOW_SCREENS)
    assert {name for name, view in seen.items() if getattr(view, "notice", "") == NOTICES[0]} == {"title", "select", "options", "result"}


def test_flow_two_flows_do_not_share_their_state():
    a, b = at("race"), make()
    assert a.session is not None and b.session is None and b.screen == "title"


# --- 画面の移り変わり ---
def test_flow_goes_from_the_title_to_the_result_and_back():
    # 1周ぶんの道：タイトル → 選択 → 走行 → ポーズ → リザルト → もう一度 → ポーズ → タイトル。
    made = make()
    names = [made.screen]
    for name in ("confirm", "confirm", *FINISH, "confirm", *TO_TITLE):
        tap(made, name)
        if made.screen != names[-1]:
            names.append(made.screen)
    assert names == ["title", "select", "race", "pause", "result", "race", "pause", "title"]


# 画面ごとの、操作1つと、行き先。書いてない操作は、画面を替えない（下のテストが、10個のボタンの全部で見る）。
MOVES = {
    ("title", "confirm"): "select",
    ("select", "confirm"): "race", ("select", "back"): "title",
    ("options", "confirm"): "pause", ("options", "back"): "pause",  # 開いた画面へ戻る。始めの項目は、閉じる BACK
    ("race", "pause"): "pause",
    ("pause", "confirm"): "race", ("pause", "back"): "race", ("pause", "pause"): "race",
    ("result", "confirm"): "race", ("result", "back"): "select",
    ("replay", "back"): "result", ("replay", "pause"): "replay_menu",  # ほかのボタンは、再生の操作（tests/test_replay_screen.py）
    ("replay_menu", "confirm"): "replay", ("replay_menu", "back"): "replay", ("replay_menu", "pause"): "replay",
}


@pytest.mark.parametrize("screen", flow.FLOW_SCREENS)
@pytest.mark.parametrize("button", BUTTONS)
def test_flow_each_button_on_each_screen_goes_where_the_table_says(screen, button):
    made = at(screen)
    made.step(pressing(button))
    assert made.screen == MOVES.get((screen, button), screen)
    assert (made.session is not None) is (made.screen in ("race", "pause", "options"))
    # 押し続けている間は、何も起きない（見るのは、押した瞬間だけ）。1 tickごとに見る（2度起きると、元へ戻る操作がある）。リプレイは、止めてから見る（動いていれば、
    # 時刻が進む）。
    if made.screen == "replay":
        made.request_pause()
    after = made.view() if made.screen != "race" else made.screen
    for tick in range(30):
        made.step(InputFrame(held=frozenset({button})))
        assert (made.view() if made.screen != "race" else made.screen) == after, tick


@pytest.mark.parametrize("downs, item, screen, same_world", [
    (0, "resume", "race", True), (1, "return_to_track", "race", True), (2, "restart", "race", False), (4, "finish", "result", None), (5, "title", "title", None),
])
def test_flow_each_item_of_the_pause_goes_where_it_says(downs, item, screen, same_world):  # 3 の OPTIONS は、操作設定のテスト
    made = at("race")
    hold(made, GAS, 200)
    session, summary = made.session, made.session.summary()
    tap(made, "pause", *["down"] * downs)
    assert cursor(made) == item
    made.step(pressing("confirm"))
    assert made.screen == screen
    if same_world is None:
        assert made.session is None  # 世界は、手放す
        return
    assert (made.session is session) is same_world and made.session.options == session.options and made.session.car_id == session.car_id
    if item == "resume":
        assert made.session.summary() == summary and session.recoveries == 0
    elif item == "return_to_track":
        assert session.recoveries == 1 and session.car.speed == 0.0 and session.tick == summary["tick"] and session.lateral == pytest.approx(0.0, abs=1e-6)
    else:  # 新しい世界。周、ベスト、戻した回数も、始めから
        assert made.session.tick == 0 and made.session.recoveries == 0 and made.session.summary() == flow_world(made).summary()
    made.step(NEUTRAL)  # 離すまで0が、解ける
    hold(made, GAS, 60)
    assert made.session.car.speed > 1.0  # どれも、すぐ走れる


def flow_world(made: Flow):
    """いまの走行と同じ開始の指定の、作りたての世界。"""
    now = made.session
    return input_reference.make_sim(0, None, flow.StartSpec(now.car_id, now.track_id, now.options))


def test_flow_the_result_offers_again_and_the_title():
    made = at("result")
    assert cursor(made) == "again"
    tap(made, "down")
    assert cursor(made) == "title"
    tap(made, "confirm")
    assert made.screen == "title" and made.session is None


@pytest.mark.parametrize("key", ["KEY_X", "GAMEPAD1_BUTTON_B", "KEY_ESCAPE"])
def test_flow_going_back_alone_leaves_every_screen(key):
    # 詰みの確かめ。どの画面からも、戻るをくり返すだけで、タイトルか走行へ抜けられる。Esc は、ポーズのボタンでもある（走行では、ポーズを開く）。
    frame, chosen = key_frame(key), tap(hold(at("race"), GAS, 120), *FINISH, "down")
    assert "back" in frame.pressed and cursor(chosen) == "replay"
    for made in (*map(at, flow.FLOW_SCREENS), tap(make(), "down", "confirm"), chosen):  # 終わりの2つは、タイトルから開いた操作設定と、REPLAY を選んだリザルト
        start, seen = made.screen, []
        while made.screen not in ("title", "race"):
            assert len(seen) < 12, (start, seen)
            made.step(frame)
            made.step(NEUTRAL)
            seen.append(made.screen)
        assert len(seen) <= 4, (start, seen)


def test_flow_the_first_item_of_every_screen_leads_to_the_race():
    # 十字キーが届かないコントローラーでも、走行へ向かう道の画面では、決定だけで、走行へ進める（詰みの確かめ）。リプレイは、戻るだけで抜ける（上のテスト）。
    for made in (at("title"), at("select"), at("pause"), at("result"), at("options"), tap(make(), "down", "confirm")):  # 最後は、タイトルから開いた操作設定
        screen = made.view()
        for _ in range(3):
            if made.screen != "race":
                tap(made, "confirm")
        assert made.screen == "race" and made.session is not None, screen


# --- 1押しで、2つのことが起きない ---
@pytest.mark.parametrize("key, route", [
    # Enter と START は、ポーズと決定。決定が先。走行では、ポーズだけを見る。
    ("KEY_RETURN", ["title", "select", "race", "pause", "race", "pause", "race"]),
    ("GAMEPAD1_BUTTON_START", ["title", "select", "race", "pause", "race", "pause", "race"]),
    # Z と A は、決定（とアクセル）。走行では、画面を替えない。
    ("KEY_Z", ["title", "select", "race", "race"]),
    ("GAMEPAD1_BUTTON_A", ["title", "select", "race", "race"]),
])
def test_flow_one_press_of_a_shared_key_does_one_thing(key, route):
    made, frame = make(), key_frame(key)
    assert frame.pressed and "confirm" in frame.pressed
    seen = [made.screen]
    for _ in route[1:]:
        made.step(frame)
        seen.append(made.screen)
        hold(made, dataclasses.replace(frame, pressed=frozenset()), 5)  # 押したまま
        assert made.screen == seen[-1]
        hold(made, NEUTRAL, 2)
    assert seen == route


@pytest.mark.parametrize("screen, after", [
    ("title", "title"), ("select", "title"), ("race", "pause"), ("pause", "race"), ("options", "pause"), ("result", "select"), ("replay", "result"), ("replay_menu", "replay"),
])
def test_flow_escape_goes_back_or_opens_the_pause_but_never_both(screen, after):
    frame = key_frame("KEY_ESCAPE")
    assert frame.pressed == {"pause", "back"}
    made = at(screen)
    made.step(frame)
    assert made.screen == after


def test_flow_does_one_thing_per_tick_in_a_fixed_order():
    order = ("confirm", "back", "pause", "up", "left")
    for index, name in enumerate(order):
        assert flow.menu_action(frozenset(order[index:]), True) == name
    assert flow.menu_action(frozenset({"pause", "down"}), False) == "down"  # ポーズのほかのメニューは、ポーズのボタンを見ない
    # 逆向きの2つが同時なら、その2つは無かったことにする。もう片方の向きは、効く。
    assert flow.menu_action(frozenset({"up", "down"}), True) is flow.menu_action(frozenset({"left", "right"}), True) is None
    assert flow.menu_action(frozenset({"up", "down", "right"}), True) == "right" and flow.menu_action(frozenset({"left", "right", "down"}), True) == "down"
    assert flow.menu_action(frozenset(), True) is None and flow.menu_action(frozenset({"shift_up", "shift_down", "view"}), True) is None
    # 決定と同じtickの、下は捨てる：RESUME のまま決まる。
    made = at("pause")
    made.step(pressing("confirm", "down"))
    assert made.screen == "race" and made.session.recoveries == 0
    # ポーズと同じtickの、視点は捨てる。
    made.step(pressing("pause", "view"))
    assert made.screen == "pause" and made.viewpoint == "chase"


def test_flow_opposite_directions_in_one_tick_move_nothing():
    made = tap(at("select"), "right", "down")
    before = made.view()
    for names in (("up", "down"), ("left", "right"), ("up", "down", "left", "right")):
        made.step(pressing(*names))
        assert made.view() == before


# --- カーソル ---
@pytest.mark.parametrize("screen, items", [
    ("title", ["time_attack", "options"]), ("select", ["car", "transmission", "assist"]),
    ("pause", ["resume", "return_to_track", "restart", "options", "finish", "title"]), ("result", ["again", "title"]), ("replay_menu", ["resume", "exit"]),
    ("options", [
        "back", "control", "steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "dead_zone", "pedals", "sfx_volume", "bgm_volume",
        "drift_camera", "preset",
    ]),
])
def test_flow_the_cursor_stops_at_both_ends(screen, items):
    made = at(screen)
    seen = [cursor(made)]
    for _ in items:  # 1つ余分に押す
        tap(made, "down")
        seen.append(cursor(made))
    assert seen == [*items, items[-1]]  # 折り返さない
    for _ in items:
        tap(made, "up")
    assert cursor(made) == items[0]


@pytest.mark.parametrize("screen, leave", [
    ("pause", ("back", "pause")), ("select", ("back", "confirm")), ("result", ("back", "confirm", *FINISH)), ("options", ("back", *TO_OPTIONS[1:])),
    ("replay_menu", ("back", "pause")),
])
def test_flow_a_screen_opened_again_starts_from_its_first_item(screen, leave):
    # 残すと、前に TITLE で止めた人が、次のポーズで、うっかり走行を消す。
    made = at(screen)
    first = cursor(made)
    tap(made, "down")
    assert cursor(made) != first
    tap(made, *leave)
    assert made.screen == screen and cursor(made) == first


# --- 仮の選択 ---
def selected(made: Flow) -> tuple:
    view = made.view()[0][1]
    return view.car_name, view.car_number, view.transmission, view.assist


def test_flow_the_selection_starts_from_the_default_car_and_the_saved_settings():
    assert at("select").view() == (
        ("select", SelectView(cursor="car", car_name="KAZANE", car_number=1, car_count=4, transmission="AT", assist=True, notice="")),
    )
    made = tap(make(Settings(transmission="MT", assist=False, view="bumper")), "confirm")
    assert selected(made) == ("KAZANE", 1, "MT", False) and made.viewpoint == "bumper"
    tap(made, "confirm")
    assert made.session.options.transmission == "MT" and made.session.options.assist is False and made.session.car.auto is False


def test_flow_the_selection_moves_its_values_left_and_right_and_stops_at_the_ends():
    made = at("select")
    names = []
    for _ in range(5):
        names.append(selected(made)[:2])
        tap(made, "right")
    assert names == [("KAZANE", 1), ("TSUBAME", 2), ("SHIROGANE", 3), ("ARASHI", 4), ("ARASHI", 4)]
    tap(made, "left", "left", "left", "left")
    assert selected(made) == ("KAZANE", 1, "AT", True)
    tap(made, "down", "left")
    assert selected(made)[2] == "AT"
    tap(made, "right", "right")
    assert selected(made)[2] == "MT"
    tap(made, "left")
    assert selected(made)[2] == "AT"
    tap(made, "down", "left")
    assert selected(made)[3] is True
    tap(made, "right", "right")
    assert selected(made)[3] is False and selected(made)[:3] == ("KAZANE", 1, "AT")  # ほかの行は、動かない
    tap(made, "left")
    assert selected(made)[3] is True


@pytest.mark.parametrize("rights, car_id", [(0, "kazane"), (1, "tsubame"), (2, "shirogane"), (3, "arashi")])
@pytest.mark.parametrize("row", [0, 1, 2])
def test_flow_every_selected_car_becomes_the_car_of_the_world_from_any_row(rights, car_id, row):
    made = tap(at("select"), *["right"] * rights, *["down"] * row, "confirm")
    assert (made.screen, made.session.car_id, made.session.track_id, made.session.seed) == ("race", car_id, "akane_short", 0)
    # 選ばない値（段階、ペダルの割り当て）は、アプリの既定のまま。
    assert made.session.options == input_reference.app_start().options and made.pedals == "trigger"
    hold(made, GAS, 120)
    assert made.session.car.speed > 3.0


def test_flow_the_first_race_from_the_title_uses_the_default_start_of_the_app():
    made = tap(make(), "confirm", "confirm")
    now = made.session
    assert flow.StartSpec(now.car_id, now.track_id, now.options) == input_reference.app_start()


def test_flow_the_selection_keeps_its_values_when_it_is_opened_again():
    made = tap(at("select"), "right", "right", "down", "right", "down", "right")
    chosen = selected(made)
    assert chosen == ("SHIROGANE", 3, "MT", False)
    for route in (("back", "confirm"), ("confirm", *TO_TITLE, "confirm"), ("confirm", *FINISH, "back"), ("back", "down", "confirm", "back", "confirm")):
        tap(made, *route)
        assert made.screen == "select" and selected(made) == chosen


# --- 保存 ---
class Kept:
    """偽の保存の係。渡された (設定, 操作設定) を、順に控えて、notice を返す。"""

    def __init__(self, notice: str = "") -> None:
        self.calls, self.notice = [], notice

    def __call__(self, settings, controls) -> str:
        self.calls.append((settings, controls))
        return self.notice


CONTROLS = ControlSettings(analog_levels=(1, 2, 3, 4, 5, 1, 2, 3), digital_levels=(5, 4, 3, 2, 1, 5, 4, 3), pedals="r_stick")  # 既定と違う操作設定


def test_flow_the_decision_on_the_selection_is_kept_once_with_the_viewpoint():
    # 選んだ変速とアシスト、いまの視点を入れる。ほかの項目（音量、通し番号）と、操作設定は、読んだ値のまま。
    kept = Kept()
    read = Settings(sfx_volume=2, bgm_volume=3, race_serial=7)
    made = make(read, keep=kept)
    tap(made, "confirm", "confirm", "view")  # 1度目は、既定のまま決定。走行中に、視点を替える
    assert kept.calls == [(read, input_reference.nothing_saved().controls)]
    tap(made, *FINISH, "back", "down", "right", "down", "right")  # リザルトから、選択へ。MT とアシストOFF
    assert made.screen == "select" and len(kept.calls) == 1  # 替えただけでは、呼ばない
    tap(made, "confirm")
    assert made.screen == "race" and len(kept.calls) == 2
    assert kept.calls[1][0] == dataclasses.replace(read, transmission="MT", assist=False, view="bumper")


def test_flow_nothing_is_kept_except_on_the_decision_and_when_the_options_close():
    # 起動時（開始の指定で始めた回も）、走行中の視点、ポーズの、操作設定のほかの全部の項目、もう一度、戻る、では呼ばない（走行中に書くと、引っ掛かる）。
    kept = Kept()
    make(keep=kept)
    given = make(start=input_reference.tool_start(), keep=kept)
    tap(given, "view", "pause", "confirm", "pause", "down", "confirm", "pause", "down", "down", "confirm", "view", *FINISH)
    tap(given, "confirm", *TO_TITLE)
    assert given.screen == "title" and kept.calls == []
    tap(given, "confirm", "down", "right", "down", "right", "back")  # 選択で替えて、決定せずに、戻る
    assert given.screen == "title" and kept.calls == []
    # 操作設定は、開いて、値を替えている間も、呼ばない。閉じた時に、1回。
    tap(given, "down", "confirm", "down", "right", "down", "down", "right", *["down"] * 6, "left")
    assert given.screen == "options" and kept.calls == []
    tap(given, "back")
    assert given.screen == "title" and len(kept.calls) == 1


def test_flow_the_race_uses_the_saved_control_settings():
    # 保存した操作設定が、世界の走らせ方と、入力アダプタへ渡す割り当てに届く。やり直しと、もう一度でも、同じ。
    saved = dataclasses.replace(input_reference.nothing_saved(), controls=CONTROLS)
    made = tap(Flow(DATA, saved, Kept(), None), "confirm", "confirm")
    for route in ((), ("pause", "down", "down", "confirm"), (*FINISH, "confirm")):
        tap(made, *route)
        used = made.session.options
        assert (made.screen, used.analog_levels, used.digital_levels, used.pedals) == ("race", CONTROLS.analog_levels, CONTROLS.digital_levels, "r_stick")
        assert made.pedals == "r_stick" and made.session.control_params.pedal_dead == made.session.control_params.stick_dead


def test_flow_a_failed_save_replaces_the_notice_and_the_race_goes_on():
    kept = Kept(NOTICE_NOT_SAVED)
    made = make(notice=NOTICES[1], keep=kept)
    assert made.view()[0][1].notice == NOTICES[1]
    tap(made, "confirm", "down", "right", "confirm")
    assert made.screen == "race" and made.session.options.transmission == "MT"  # 書けなくても、選んだ値で走る
    tap(made, *FINISH)
    assert made.view()[0][1].notice == NOTICE_NOT_SAVED  # リザルト
    tap(made, "back")
    assert made.view()[0][1].notice == NOTICE_NOT_SAVED  # 選択
    # 書けても、前の文は消さない。
    kept.notice = ""
    tap(made, "confirm", *TO_TITLE)
    assert len(kept.calls) == 2 and made.view() == (("title", TitleView(cursor="time_attack", notice=NOTICE_NOT_SAVED)),)


# --- 操作設定 ---
ANALOG_ROWS = ("steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "dead_zone")
DIGITAL_ROWS = ("steer_curve", "steer_speed", "speed_lock", "counter", "pedal_speed")
PRESETS = input_reference.nothing_saved().controls  # 定義データの既定の段階と、TRIGGER
KEYS_LEFT, STICK_LEFT = InputFrame(steer_digital=1), InputFrame(steer_analog=0.6)


def options_of(made: Flow) -> OptionsView:
    """開いている操作設定の、表示用の値。"""
    ((name, view),) = made.view()
    assert name == "options"
    return view


def levels_of(made: Flow) -> dict:
    return {row.name: row.level for row in options_of(made).levels}


def pick(made: Flow, row: str, *names: str) -> Flow:
    """開いている操作設定の、行 row へ動かして、ボタンを順に押す。"""
    rows = views.option_rows(options_of(made).digital)
    return tap(made, *["up"] * len(rows), *["down"] * rows.index(row), *names)


def opened(controls: ControlSettings = CONTROLS, settings: Settings = Settings(), keep=lambda settings, controls: "", route=("down", "confirm")) -> Flow:
    """保存した値から始めて、route（既定は、タイトルから）で、操作設定を開いた Flow。"""
    made = tap(Flow(DATA, dataclasses.replace(input_reference.nothing_saved(None, settings), controls=controls), keep), *route)
    assert made.screen == "options"
    return made


@pytest.mark.parametrize("route, below", [(("down", "confirm"), "title"), (("confirm", "confirm", *TO_OPTIONS), "pause")])
@pytest.mark.parametrize("leave", ["back", "confirm"])
def test_flow_options_open_over_the_title_and_the_pause_and_close_to_them(route, below, leave):
    made = make(notice=NOTICES[1])
    tap(made, *route)
    held, world = made.held_ticks, made.session
    # 描くのは、この画面だけ。始めの項目は、閉じる BACK。知らせも、ここで見える。
    view = options_of(made)
    assert (view.cursor, view.digital, view.pedals, view.sfx_volume, view.bgm_volume, view.notice) == ("back", False, "trigger", 8, 8, NOTICES[1])
    assert (view.levels[0].label, view.levels[0].low, view.levels[0].high) == ("STEER CURVE", "LINEAR", "SOFT")  # 字は、定義データのもの
    made.step(pressing(leave))
    assert made.screen == below and cursor(made) in ("time_attack", "resume")  # どちらの画面でも、そのまま決定で、走行へ進める
    assert made.held_ticks == held + 1 and made.session is world


def test_flow_options_show_the_items_that_matter_for_the_handling_and_the_cursor_stays_on_the_switch():
    made = opened()
    assert levels_of(made) == dict(zip(ANALOG_ROWS, (1, 2, 3, 4, 5, 1, 3))) and views.option_rows(False)[2:-5] == ANALOG_ROWS
    pick(made, "control", "right")
    assert options_of(made).digital is True and cursor(made) == "control"
    assert levels_of(made) == dict(zip(DIGITAL_ROWS, (5, 4, 3, 2, 4))) and views.option_rows(True)[2:-5] == DIGITAL_ROWS
    tap(made, "right")
    assert options_of(made).digital is True  # 端で止まる（折り返さない）
    tap(made, "left", "left")
    assert options_of(made).digital is False and cursor(made) == "control"
    # カーソルは、短いほうの並びでも、端で止まる。
    pick(made, "control", "right", *["down"] * 20)
    assert cursor(made) == "preset"


@pytest.mark.parametrize("digital, group, rows", [(False, "analog_levels", ANALOG_ROWS), (True, "digital_levels", DIGITAL_ROWS)])
def test_flow_options_every_level_moves_by_one_and_stays_in_range(digital, group, rows):
    for row in rows:
        kept = Kept()
        made = pick(opened(keep=kept), "control", *["right"] * digital)
        start = levels_of(made)[row]
        seen = []
        for _ in range(6):
            pick(made, row, "right")
            seen.append(levels_of(made)[row])
        assert seen == [min(5, start + step) for step in range(1, 7)], row
        for _ in range(6):
            tap(made, "left")
        assert levels_of(made)[row] == 1
        # 動いたのは、見せている扱いの組の、その項目だけ。
        tap(made, "back")
        want = tuple(1 if name == row else level for name, level in zip(controls.ITEMS, getattr(CONTROLS, group)))
        assert kept.calls == [(Settings(), dataclasses.replace(CONTROLS, **{group: want}))], row


def test_flow_options_the_pedals_and_the_volumes_move_and_stay_in_range():
    made = opened(PRESETS)
    seen = [options_of(made).pedals]
    for name in ("left", "right", "right", "right", "left"):
        pick(made, "pedals", name)
        seen.append(options_of(made).pedals)
    assert seen == ["trigger", "trigger", "button", "r_stick", "r_stick", "button"]
    for row, other in (("sfx_volume", "bgm_volume"), ("bgm_volume", "sfx_volume")):
        before, seen = getattr(options_of(made), other), []
        for name in (*["right"] * 3, *["left"] * 12):
            pick(made, row, name)
            seen.append(getattr(options_of(made), row))
        assert seen == [9, 10, 10, *range(9, -1, -1), 0, 0] and getattr(options_of(made), other) == before
    # DRIFT CAM は、左が ON、右が OFF。端で止まる。
    seen = [options_of(made).drift_camera]
    for name in ("left", "right", "right", "left"):
        pick(made, "drift_camera", name)
        seen.append(options_of(made).drift_camera)
    assert seen == [True, True, False, False, True]


def test_flow_options_the_decision_does_nothing_except_on_back_and_preset():
    made = opened()
    for digital in (False, True):
        pick(made, "control", "right" if digital else "left")
        for row in views.option_rows(digital)[1:-1]:
            pick(made, row)
            before = made.view()
            for name in ("confirm", "pause", "view", "shift_up", "shift_down"):
                tap(made, name)
                assert made.view() == before, (row, name)


@pytest.mark.parametrize("digital, group", [(False, "analog_levels"), (True, "digital_levels")])
def test_flow_options_preset_brings_back_the_levels_of_the_shown_handling_only(digital, group):
    # 戻すのは、見せている扱いの8項目だけ（画面に出ない項目も、保存の中では戻る）。もう片方の扱い、ペダルの割り当て、音量、DRIFT CAM は、戻さない。
    kept, settings = Kept(), Settings(sfx_volume=2, bgm_volume=3, drift_camera=False)
    made = pick(opened(settings=settings, keep=kept), "control", *["right"] * digital)
    pick(made, "preset", "confirm")
    preset = dict(zip(controls.ITEMS, getattr(PRESETS, group)))
    assert made.screen == "options" and cursor(made) == "preset" and levels_of(made) == {name: preset[name] for name in (DIGITAL_ROWS if digital else ANALOG_ROWS)}
    assert (options_of(made).pedals, options_of(made).sfx_volume, options_of(made).bgm_volume) == ("r_stick", 2, 3) and kept.calls == []
    tap(made, "back")
    assert kept.calls == [(settings, dataclasses.replace(CONTROLS, **{group: getattr(PRESETS, group)}))]


def test_flow_options_are_kept_when_they_close_without_what_was_not_decided():
    # 閉じた時に、音量2つと、DRIFT CAM と、いまの視点と、操作設定を渡す。選択の画面で替えただけで、決定していない変速とアシストは、渡さない。
    kept, read = Kept(), Settings(race_serial=7)
    made = tap(make(read, keep=kept), "confirm", "confirm", "view", *FINISH, "back", "down", "right", "down", "right", "back")  # バンパー。MT とアシストOFF は、決定せずに戻る
    assert made.screen == "title" and len(kept.calls) == 1
    tap(made, "down", "confirm")
    pick(made, "sfx_volume", "left")
    pick(made, "bgm_volume", "right", "right")
    pick(made, "pedals", "right")
    pick(made, "drift_camera", "right")
    assert len(kept.calls) == 1
    tap(made, "back")
    read = dataclasses.replace(read, drift_camera=False)
    assert kept.calls[1:] == [(dataclasses.replace(read, sfx_volume=7, bgm_volume=10, view="bumper"), dataclasses.replace(PRESETS, pedals="button"))]
    # 決定していない値は、選択の画面には、残っている。決定すれば、音量と一緒に渡る。
    tap(made, "confirm")
    assert selected(made)[2:] == ("MT", False)
    tap(made, "confirm")
    assert kept.calls[2][0] == dataclasses.replace(read, sfx_volume=7, bgm_volume=10, view="bumper", transmission="MT", assist=False)
    # 開いて閉じただけでも、呼ぶ（書くかは、保存の係が決める）。渡すのは、同じ値。
    tap(made, *TO_OPTIONS, "back")
    assert kept.calls[3] == kept.calls[2]


def test_flow_options_show_the_notice_of_a_save_that_failed_and_the_values_are_used():
    made = opened(PRESETS, keep=Kept(NOTICE_NOT_SAVED), route=("confirm", "confirm", *TO_OPTIONS))
    pick(made, "steer_speed", "right")
    tap(made, "back", *["down"] * 3, "confirm")  # ポーズは、知らせを持たない。もう1度開くと、見える
    assert options_of(made).notice == NOTICE_NOT_SAVED and levels_of(made)["steer_speed"] == 4
    assert made.session.options.analog_levels[1] == 4


# 走っている途中で操作設定を替える。(行, 押すもの, 走らせ方の、替わる所)
CHANGES = [
    ("throttle_curve", ("right",), {"analog_levels": (3, 3, 3, 3, 3, 2, 3, 3)}), ("dead_zone", ("left", "left"), {"analog_levels": (3, 3, 3, 3, 2, 2, 3, 1)}),
    ("pedals", ("right", "right"), {"pedals": "r_stick"}),
]


@pytest.mark.parametrize("row, names, change", CHANGES, ids=[row for row, _, _ in CHANGES])
def test_flow_options_changed_in_the_pause_work_from_the_first_tick_back_in_the_race(row, names, change):
    frame = InputFrame(steer_analog=0.3, throttle_analog=0.5)
    made = hold(tap(make(), "confirm", "confirm"), frame, 150)
    world = input_reference.make_sim(0, None, input_reference.app_start())  # 比べる相手：同じ入力で、直に回した世界
    for tick in range(151):  # 決定を離したtickが、1 tick目
        world.step(NEUTRAL if tick == 0 else frame)
    session = made.session
    assert session.summary() == world.summary()
    tap(made, *TO_OPTIONS)
    pick(made, row, *names)
    assert session.options == input_reference.app_start().options and session.control_params == world.control_params  # 開いている間は、まだ
    tap(made, "back")
    want = dataclasses.replace(input_reference.app_start().options, **change)
    assert made.screen == "pause" and made.session is session and session.options == want
    assert session.control_params == controls.resolve(DATA.entry("assists", controls.DEFAULT_SET), want) != world.control_params
    assert session.summary() == world.summary()  # 世界は、進まず、跳ねない
    world.set_options(want)
    made.step(pressing("back"))
    for _ in range(60):
        made.step(frame)
        world.step(frame)
        assert session.summary() == world.summary()
    assert made.pedals == want.pedals  # 入力アダプタへ渡す割り当ても
    # やり直しと、もう一度でも、替えた値のまま。次に選択から始める走行も。
    for route in (("pause", "down", "down", "confirm"), (*FINISH, "confirm"), (*TO_TITLE, "confirm", "confirm")):
        tap(made, *route)
        assert made.screen == "race" and made.session is not session and made.session.options == want and made.pedals == want.pedals, route


def test_flow_options_opened_and_closed_do_not_touch_the_world():
    # 開始の指定で始めた回は、世界の値と、保存の値が違う。開いて閉じただけ、替えて戻しただけ、音量だけでは、渡した値を、上書きしない。
    start = input_reference.tool_start()
    made = tap(make(start=start), *TO_OPTIONS)
    session, calls = made.session, []
    session.set_options = calls.append
    tap(made, "back", "down", "down", "down", "confirm")
    pick(made, "steer_speed", "right", "left")
    pick(made, "sfx_volume", "left")
    tap(made, "back")
    assert calls == [] and session.options == start.options
    # 替えたら、1回だけ、段階の2組と割り当てを、まとめて差し替える（元は、画面に出ていた、保存の値）。ほかの走らせ方は、世界のまま。
    tap(made, "down", "down", "down", "confirm")
    pick(made, "steer_speed", "right")
    tap(made, "back")
    analog = (3, 4, 3, 3, 2, 2, 3, 3)
    assert calls == [dataclasses.replace(start.options, analog_levels=analog, digital_levels=PRESETS.digital_levels, pedals="trigger")]


@pytest.mark.parametrize("frame, digital", [(KEYS_LEFT, True), (STICK_LEFT, False)], ids=["keys", "stick"])
@pytest.mark.parametrize("route", [(), ("pause", "down", "confirm"), ("pause", "down", "down", "confirm"), (*FINISH, "confirm"), (*TO_TITLE, "confirm", "confirm")],
                         ids=["same_race", "return_to_track", "restart", "again", "next_race"])
def test_flow_options_open_with_the_handling_of_the_last_race(frame, digital, route):
    # 直近の走行の、舵の扱い。やり直しと、中央へ戻した直後（舵を切る前）は、世界の操作補正の状態が、アナログに戻っている。そこからは、読まない。
    made = tap(make(), "confirm", "confirm")
    hold(made, KEYS_LEFT if not digital else STICK_LEFT, 5)  # 先に、もう片方で切る（控えは、後のほうに替わる）
    hold(made, frame, 5)
    tap(made, *route)
    assert made.screen == "race"
    tap(made, *TO_OPTIONS)
    assert options_of(made).digital is digital
    # タイトルから開いても、同じ。
    tap(made, "back", *["down"] * 5, "confirm", "down", "confirm")
    assert options_of(made).digital is digital


def test_flow_options_keep_the_handling_that_was_chosen_until_the_wheel_turns_again():
    made = opened(PRESETS)  # 1度も走っていない：ANALOG
    assert options_of(made).digital is False
    pick(made, "control", "right")
    tap(made, "back", "confirm", "confirm")
    hold(made, GAS, 30)  # ペダルだけでは、替わらない（舵だけで決める）
    tap(made, *TO_OPTIONS)
    assert options_of(made).digital is True
    tap(made, "back", "back")
    hold(made, STICK_LEFT, 3)
    hold(made, NEUTRAL, 60)  # 離した後も、前の控えのまま
    tap(made, *TO_OPTIONS)
    assert options_of(made).digital is False


def test_flow_options_the_sound_volume_is_read_as_it_changes():
    made = make(Settings(sfx_volume=9))
    assert made.sfx_volume == 9
    tap(made, "down", "confirm")
    pick(made, "sfx_volume")
    made.step(pressing("right"))
    assert made.sfx_volume == 10  # 替えた更新から
    made.step(pressing("right"))
    assert made.sfx_volume == 10
    tap(made, "left", "left", "back")
    assert made.sfx_volume == 8
    tap(made, "confirm", "confirm")
    assert made.sfx_volume == 8


@pytest.mark.parametrize("pedals", PEDALS)
@pytest.mark.parametrize("keys", [
    {"down": "KEY_DOWN", "left": "KEY_LEFT", "ok": "KEY_Z", "back": "KEY_X", "pause": "KEY_RETURN", "gas": "KEY_Z"},
    {"down": "GAMEPAD1_BUTTON_DPAD_DOWN", "left": "GAMEPAD1_BUTTON_DPAD_LEFT", "ok": "GAMEPAD1_BUTTON_A", "back": "GAMEPAD1_BUTTON_B",
     "pause": "GAMEPAD1_BUTTON_START", "gas": "GAMEPAD1_BUTTON_A"},
], ids=["keyboard", "controller"])
def test_flow_options_no_assignment_locks_anyone_out(pedals, keys):
    # 詰みの確かめ。どの割り当てを保存していても、キーだけ、コントローラーのボタンだけで、操作設定を開き、TRIGGER へ戻して、閉じて、走れる。
    made = Flow(DATA, dataclasses.replace(input_reference.nothing_saved(), controls=dataclasses.replace(PRESETS, pedals=pedals)), Kept())

    def press(*names: str) -> None:
        for name in names:
            made.step(key_frame(keys[name]))
            made.step(NEUTRAL)

    press("ok", "ok", "pause", "down", "down", "down", "ok")
    assert made.screen == "options"
    press(*["down"] * 9, "left", "left", "back")
    assert made.screen == "pause" and made.pedals == "trigger"
    press("back")
    hold(made, dataclasses.replace(key_frame(keys["gas"]), pressed=frozenset()), 90)
    assert made.screen == "race" and made.session.car.speed > 1.0


# --- 離すまで0 ---
ENTRIES = {  # 走行へ入る操作：(入る前の画面, 決定の前に押すもの, 入る操作)
    "select": ("select", (), "confirm"), "again": ("result", (), "confirm"), "restart": ("pause", ("down", "down"), "confirm"),
    "resume": ("pause", (), "confirm"), "resume_by_back": ("pause", (), "back"), "resume_by_pause": ("pause", (), "pause"), "return_to_track": ("pause", ("down",), "confirm"),
}
EVERY_ENTRY = pytest.mark.parametrize("entry", ENTRIES)


def entered(entry: str, frame: InputFrame) -> Flow:
    """entry の操作で走行へ入る。その操作のtickから、frame のペダルを押している。"""
    screen, before, button = ENTRIES[entry]
    made = tap(at(screen), *before)
    made.step(dataclasses.replace(frame, held=frozenset({button}), pressed=frozenset({button})))
    assert made.screen == "race"
    return made


def sent(made: Flow, frame: InputFrame) -> InputFrame:
    """走行の1 tickで、世界へ渡った入力フレーム。"""
    given, step = [], made.session.step
    made.session.step = lambda received: given.append(received) or step(received)
    made.step(frame)
    del made.session.step
    assert len(given) == 1
    return given[0]


def stands(frame: InputFrame, **values) -> InputFrame:
    """離すまで0が掛かって、世界へ渡るはずの入力フレーム（デジタル値だけが違う）。"""
    return dataclasses.replace(frame, **values)


@EVERY_ENTRY
@pytest.mark.parametrize("name", ["throttle_digital", "brake_digital"])
def test_flow_a_pedal_held_over_from_the_menu_does_nothing_until_it_is_let_go(entry, name):
    frame = {"throttle_digital": Z_KEY, "brake_digital": X_KEY}[name]
    made = entered(entry, frame)
    x, z = made.session.car.x, made.session.car.z
    for _ in range(90):  # 押し続けている間は、進まない（ブレーキなら、0.5秒たっても、後退に入らない）
        assert sent(made, frame) == stands(frame, **{name: 0})
    assert (made.session.car.x, made.session.car.z, made.session.car.gear) == (x, z, 1)
    made.step(NEUTRAL)
    for _ in range(90):  # 離して踏み直すと、効く
        assert sent(made, frame) == frame
    assert made.session.car.speed > 1.0 and (made.session.car.gear == REVERSE) is (name == "brake_digital")


@EVERY_ENTRY
def test_flow_each_pedal_is_let_go_on_its_own(entry):
    both = InputFrame(throttle_digital=1, brake_digital=1, held=Z_KEY.held | X_KEY.held)
    made = entered(entry, both)
    assert sent(made, both) == stands(both, throttle_digital=0, brake_digital=0)
    assert sent(made, Z_KEY) == stands(Z_KEY, throttle_digital=0)  # ブレーキだけを離した。アクセルは、まだ
    assert sent(made, both) == stands(both, throttle_digital=0)  # ブレーキは、踏み直せば効く
    assert sent(made, X_KEY) == X_KEY and sent(made, both) == both  # アクセルも、離した後は効く


@EVERY_ENTRY
@pytest.mark.parametrize("name", ["throttle_digital", "brake_digital"])
def test_flow_a_pedal_is_let_go_when_either_the_value_or_the_menu_button_goes_up(entry, name):
    # 離したとみなすのは、デジタル値が0になるか、重なっているメニューのボタンが上がるかの、どちらか。
    frame, value_only = {"throttle_digital": (Z_KEY, GAS), "brake_digital": (X_KEY, BRAKE)}[name]
    # デジタル値が1のまま下りない機器（ブラウザ版で直読みができず、戻りきらないトリガー）：ボタンが上がったtickから、効く。
    made = entered(entry, frame)
    assert sent(made, frame) == stands(frame, **{name: 0})
    assert sent(made, value_only) is value_only and sent(made, frame) is frame
    hold(made, value_only, 60)
    assert made.session.car.speed > 1.0
    # デジタル値だけが、先に下りる：その次に踏んだtickから、効く。もう一方のペダルのボタンは、数えない。
    made = entered(entry, frame)
    other = frozenset({"confirm", "back"}) - frame.held
    for held in (frame.held, frame.held | other):
        assert sent(made, stands(frame, held=held)) == stands(frame, held=held, **{name: 0})
    button_only = InputFrame(held=frame.held)
    assert sent(made, button_only) is button_only and sent(made, frame) is frame


@EVERY_ENTRY
def test_flow_an_analog_pedal_is_never_held_back(entry):
    # アナログ値（トリガー、右スティック）には、掛けない。戻りが0.12で止まるトリガーでも、入ってすぐ効き、Z も、踏み直せば効く。
    rest, pressed = InputFrame(throttle_analog=0.12), stands(Z_KEY, throttle_analog=0.12)
    made = entered(entry, pressed)
    assert sent(made, pressed) == stands(pressed, throttle_digital=0)
    pulled = stands(Z_KEY, throttle_analog=0.9, brake_analog=0.4)
    assert sent(made, pulled) == stands(pulled, throttle_digital=0)
    assert sent(made, rest) == rest
    assert sent(made, pressed) is pressed  # 直す所が無ければ、受け取ったものを、そのまま渡す
    hold(made, pressed, 60)
    assert made.session.car.speed > 1.0


def test_flow_holding_a_pedal_back_changes_nothing_else_and_never_the_frame_it_was_given():
    frame = InputFrame(
        steer_analog=-0.4, steer_digital=1, throttle_analog=0.3, throttle_digital=1, brake_analog=0.2, brake_digital=1, held=frozenset({"confirm", "back", "left"}),
    )
    copy = dataclasses.replace(frame)
    made = entered("select", Z_KEY)
    got = sent(made, frame)
    assert got == dataclasses.replace(frame, throttle_digital=0, brake_digital=0) and got is not frame and frame == copy


def test_flow_a_pedal_is_not_held_back_at_the_start_of_a_given_start():
    # 開始の指定で始めた回の、始まりには掛けない（運転役の走りと指紋を、動かさない）。ポーズから戻ったときは、掛ける。
    made = make(start=input_reference.tool_start())
    assert sent(made, Z_KEY) is Z_KEY
    tap(made, "pause")
    made.step(pressing("confirm", throttle_digital=1))
    assert sent(made, Z_KEY) == stands(Z_KEY, throttle_digital=0)


# --- 世界を進めるtickと、進めないtick ---
def test_flow_the_world_stands_still_while_the_pause_is_open():
    made = at("race")
    hold(made, GAS, 120)
    before, held = made.session.summary(), made.held_ticks
    made.step(pressing("pause", throttle_digital=1))
    assert made.screen == "pause" and made.session.summary() == before  # ポーズを押したtickも、進めない
    hold(made, GAS, 200)
    tap(made, "down", "up")
    assert made.session.summary() == before and made.held_ticks - held == 1 + 200 + 4
    made.step(pressing("confirm"))
    assert made.screen == "race" and made.session.summary() == before  # 閉じたtickも、進めない
    made.step(NEUTRAL)
    assert made.session.tick == before["tick"] + 1 and made.held_ticks - held == 1 + 200 + 4 + 1


def test_flow_counts_every_update_as_a_world_tick_or_a_held_one():
    made, updates, ticks, worlds = make(), 0, 0, []
    for name in ("confirm", "confirm", "view", "pause", "confirm", "pause", "down", "down", "confirm", *TO_OPTIONS, "back", "back", *FINISH, "confirm", "shift_up"):
        for frame in (pressing(name), NEUTRAL, GAS):
            session, tick = made.session, None if made.session is None else made.session.tick
            made.step(frame)
            updates += 1
            ticks += made.session is session and session is not None and made.session.tick == tick + 1
            worlds += [] if made.session is None or made.session in worlds else [made.session]
    assert made.screen == "race" and len(worlds) == 3 and ticks > 10
    assert updates == ticks + made.held_ticks and ticks == sum(world.tick for world in worlds)


def test_flow_the_tick_that_enters_the_race_does_not_move_the_world():
    for entry in ("select", "again", "restart"):
        made = entered(entry, GAS)
        assert made.session.tick == 0, entry


def test_flow_the_view_button_changes_the_viewpoint_and_the_world_goes_on():
    made = at("race")
    tick = made.session.tick
    assert VIEWS == camera.VIEWS == ("chase", "bumper") and made.viewpoint == "chase"
    made.step(pressing("view"))
    assert made.viewpoint == "bumper" and made.session.tick == tick + 1 and made.events == ()
    made.step(pressing("view"))
    assert made.viewpoint == "chase" and made.session.tick == tick + 2
    # メニューでは、替わらない。走行を始め直しても、選び直しても、戻さない。
    tap(made, "view", "pause", "view")
    assert made.viewpoint == "bumper"
    for route in (("down", "down", "confirm"), (*FINISH, "confirm"), (*TO_OPTIONS, "back", "back"), (*TO_TITLE, "confirm", "confirm")):
        tap(made, *route)
        assert made.screen == "race" and made.viewpoint == "bumper", route


def test_flow_request_pause_opens_the_pause_at_once_and_only_in_the_race():
    for screen in flow.FLOW_SCREENS:
        if screen == "replay":
            continue  # 再生を止める（tests/test_replay_screen.py）
        made = at(screen)
        if screen == "pause":
            tap(made, "down")
        before, tick = made.view(), made.session.tick if made.session else None
        assert made.request_pause() is (screen == "race")  # 開いたかを、返す
        if screen == "race":
            assert made.screen == "pause" and cursor(made) == "resume" and made.session.tick == tick
        else:
            assert made.view() == before  # 開いているポーズの、カーソルも動かさない


# --- 出来事 ---
def test_flow_events_hand_over_the_lap_and_the_gear_changes_of_the_tick():
    made = make(start=scripted.LAP.start)
    script, seen = scripted.script_of(scripted.LAP)[1], []
    for tick in range(scripted.LAP.ticks):
        gear = made.session.car.gear
        made.step(script.frame_at(tick))
        assert made.events[:len(made.session.lap_events)] == made.session.lap_events
        assert bool(made.events[len(made.session.lap_events):]) is (made.session.car.gear != gear)
        seen += [(event.kind, event.gear if type(event) is GearEvent else None) for event in made.events]
    assert [kind for kind, gear in seen if gear is None] == [race.EVENT_START, race.EVENT_GATE, race.EVENT_GATE, race.EVENT_GATE, race.EVENT_LAP]
    gears = [(kind, gear) for kind, gear in seen if gear is not None]
    assert len(gears) == made.session.shifts > 2 and set(gears) <= {("shift_up", 2), ("shift_up", 3), ("shift_down", 1), ("shift_down", 2)}


def test_flow_events_name_the_way_into_and_out_of_reverse():
    made = make(start=scripted.MANUAL.start)
    script = scripted.script_of(scripted.MANUAL)[1]
    seen = []
    for tick in range(scripted.MANUAL.ticks):
        made.step(script.frame_at(tick))
        seen += [event for event in made.events if type(event) is GearEvent]
    assert seen == [("shift_up", 2), ("shift_up", 3), ("shift_down", 2), ("shift_down", 1), ("reverse", REVERSE), ("forward", 1)]
    kinds = {race.EVENT_START, race.EVENT_GATE, race.EVENT_LAP, race.EVENT_VOID_LAP, race.EVENT_RESYNC}
    assert flow.GEAR_EVENTS == ("shift_up", "shift_down", "reverse", "forward") and not kinds & set(flow.GEAR_EVENTS)  # 名が、重ならない


def test_flow_events_are_empty_on_every_tick_that_does_not_move_the_world():
    # 出来事のあったtickの直後に、ポーズを開く。ポーズ中に、同じ出来事を、くり返し渡さない（同じ音が鳴り続けない）。
    made = make(start=input_reference.tool_start(transmission="MT"))
    hold(made, GAS, 60)
    made.step(pressing("shift_up", throttle_digital=1))
    assert made.events == (GearEvent("shift_up", 2),)
    for frame in (pressing("pause"), NEUTRAL, GAS, pressing("down"), pressing("confirm")):  # RETURN TO TRACK まで。1速に戻るが、変速の出来事ではない
        made.step(frame)
        assert made.events == ()
    assert made.screen == "race" and made.session.recoveries == 1 and made.session.car.gear == 1
    made.step(NEUTRAL)
    assert made.events == ()


# --- やり直し ---
def test_flow_again_and_restart_use_the_same_start_in_a_new_world():
    made = tap(at("select"), "right", "right", "down", "right", "down", "right", "confirm")
    want = made.session
    for route in (("pause", "down", "down", "confirm"), (*FINISH, "confirm")):
        hold(made, GAS, 150)
        old = made.session
        assert old.tick > 100
        tap(made, *route)
        assert made.screen == "race" and made.session is not old and made.session.tick <= 1
        assert (made.session.car_id, made.session.track_id, made.session.options) == (want.car_id, want.track_id, want.options) == ("shirogane", "akane_short", want.options)
        assert made.session.options.transmission == "MT" and made.session.options.assist is False and made.session.car.auto is False


def test_flow_again_after_a_given_start_keeps_the_given_start():
    start = input_reference.tool_start("arashi", transmission="MT")
    made = tap(make(start=start), *FINISH)
    assert made.screen == "result"
    tap(made, "confirm")
    assert flow.StartSpec(made.session.car_id, made.session.track_id, made.session.options) == start


# --- 終えた周のタイム（HUD） ---
def advance(made: Flow, to_m: float, hop_m: float = 35.0) -> Flow:
    """進行距離が to_m（m。スタートラインから）になるまで、車を、中心線の上の少し先（か、後ろ）へ置いては1 tick進める。1 tickに動くのは、
    ライン待ちに戻らない距離（race.JUMP_M 未満）。門は、順に通るので、周は、ふつうに数えられる（ラップは、短くなる）。"""
    assert hop_m < race.JUMP_M
    while abs(to_m - made.session.laps.progress) > 0.01:
        laps, course = made.session.laps, made.session.track
        move = max(-hop_m, min(hop_m, to_m - laps.progress))
        made.session.place_car(*course.pose_at(course.line_s + laps.progress + move))
        made.step(NEUTRAL)
    return made


def shown(made: Flow) -> RaceView:
    """いちばん下の画面（走行）の、表示用の値。"""
    name, view = made.view()[0]
    assert name == "race"
    return view


def with_a_lap(void: bool = False) -> tuple:
    """仮の周回路を1周して、周を終えた tick にいる Flow と、直前のtickの表示用の値。void なら、その周の途中で、コース中央へ戻す。"""
    made = make(start=scripted.LAP.start)
    lap_m = made.session.track.length
    advance(made, 0.5 * lap_m)
    if void:
        tap(made, "pause", "down", "confirm")
    advance(made, lap_m - 1.0)
    before = shown(made)
    advance(made, lap_m + 1.0)
    assert made.session.laps.laps == 1 and made.events[0].kind == (race.EVENT_VOID_LAP if void else race.EVENT_LAP)
    return made, before


@pytest.mark.parametrize("void", [False, True], ids=["valid", "void"])
def test_flow_shows_the_time_of_the_finished_lap_for_three_seconds(void):
    made, before = with_a_lap(void)
    ((lap_ms, valid),) = made.session.laps.history
    assert valid is not void and (before.lap, before.time_state) == (1, "void" if void else "run") and before.time_ms < lap_ms
    # 終えたtick T から、T+179 までの180 tickは、終えた周のラップ。周の番号は、もう、次の周。
    for tick in range(180):
        view = shown(made)
        assert (view.lap, view.time_state, view.time_ms) == (2, "void" if void else "done", lap_ms), tick
        assert view.best_ms == (None if void else lap_ms)
        made.step(NEUTRAL)
    # T+180 から、いまの周（有効）。時間は、終えたtickから、進み続けている。
    view = shown(made)
    assert (view.lap, view.time_state) == (2, "run") and 180 * 1000 // 60 <= view.time_ms <= 181 * 1000 // 60 + 1


@pytest.mark.parametrize("downs, state", [(1, "void"), (2, "wait")], ids=["return_to_track", "restart"])
def test_flow_forgets_the_finished_lap_when_the_car_is_put_somewhere_else(downs, state):
    # コース中央へ戻した周は、無効のいまの周。やり直しは、ライン待ち。どちらも、終えた周の3秒の途中でも、いまの周へ戻る。
    made, _ = with_a_lap()
    assert shown(made).time_state == "done"
    tap(made, "pause", *("down",) * downs, "confirm")
    assert made.screen == "race" and made.session.laps.laps == (1 if downs == 1 else 0)
    view = shown(made)
    assert view.time_state == state and (view.time_ms is None if state == "wait" else view.time_ms < 1000)


def test_flow_a_lap_started_after_going_back_to_the_waiting_does_not_show_the_time_of_the_lap_before():
    # 周を終えてすぐ、半周を超えて逆走すると、ライン待ちに戻る（出来事 resync）。そこから、また前へ走って周が始まった時も、3秒の内だが、
    # 前の周のタイムを出さない（周の始まりの時刻と history だけから作ると、出る）。
    made, _ = with_a_lap()
    lap_m, finished = made.session.track.length, made.session.tick
    advance(made, 0.45 * lap_m)
    assert made.session.laps.gate == race.WAIT_LINE
    assert (shown(made).time_state, shown(made).time_ms, shown(made).lap) == ("wait", None, 2)
    advance(made, lap_m + 1.0)
    assert made.events[0].kind == race.EVENT_START and made.session.tick - finished < views.DONE_TICKS and made.session.laps.history
    assert shown(made).time_state == "run" and shown(made).time_ms <= 17


# --- 滑りに合わせて、カメラを回す角（DRIFT CAM） ---
def sliding(settings: Settings = Settings(), slip_deg: float = 20.0, speed: float = 20.0) -> Flow:
    """スタートの直線の上で、車体が、進む向きから横を向いて滑っている走行（向きだけを、右へ slip_deg 回して置く。進む向きは、車の左前）。"""
    made = make(settings, start=input_reference.app_start())
    x, z, heading = made.session.track.pose_at(100.0)
    made.session.place_car(x, z, heading - math.radians(slip_deg), speed)
    made.session.car.relocate(x, z, speed * math.cos(heading), speed * math.sin(heading))
    assert slip_of(made) == pytest.approx(slip_deg)
    return made


def slip_of(made: Flow) -> float:
    """いまの、進む向きと車の向きのずれ（度。左が正）。"""
    return math.degrees(math.atan2(made.session.car.vy, made.session.car.vx))


def test_flow_the_camera_turns_with_the_slide_of_the_car_and_holds_while_the_world_waits():
    made = sliding()
    assert made.view_turn == 0.0
    # 1 tickに3度まで開いて、滑り角に追い付く（追い付いた後は、ちょうど滑り角。後ろのタイヤが戻すので、滑り角は小さくなっていく）。
    made.step(NEUTRAL)
    assert math.degrees(made.view_turn) == pytest.approx(3.0) and slip_of(made) > 10.0
    hold(made, NEUTRAL, 9)
    assert math.degrees(made.view_turn) == pytest.approx(slip_of(made)) and slip_of(made) > 3.0
    # ポーズの間は、そのまま（世界が止まっているのに、カメラだけが動かない）。
    before = made.view_turn
    hold(tap(made, "pause"), NEUTRAL, 30)
    assert made.screen == "pause" and made.view_turn == before


@pytest.mark.parametrize("item, downs", [("return_to_track", 1), ("restart", 2)])
def test_flow_the_camera_is_straight_again_when_the_car_is_put_somewhere_else(item, downs):
    made = hold(sliding(), NEUTRAL, 5)
    assert made.view_turn > 0.1
    tap(made, "pause", *("down",) * downs)
    assert cursor(made) == item
    made.step(pressing("confirm"))
    assert made.screen == "race" and made.view_turn == 0.0


def test_flow_the_drift_camera_can_be_switched_off_and_on_in_the_middle_of_a_race():
    made = hold(sliding(Settings(drift_camera=False)), NEUTRAL, 5)
    assert made.view_turn == 0.0 and slip_of(made) > 3.0  # OFF なら、滑っていても0
    tap(made, "pause", *("down",) * 3, "confirm")
    assert options_of(made).drift_camera is False
    pick(made, "drift_camera", "left")
    # 替えた更新から効く。数えは、OFF の間も続けているので、いまの滑りに、すぐ合う。
    assert options_of(made).drift_camera is True and made.view_turn > 0.1
    pick(made, "drift_camera", "right")
    assert made.view_turn == 0.0


# --- 車の前へ動いた距離の積み上げ（車輪の回転） ---
def moved_forwards(made: Flow, frame: InputFrame, ticks: int) -> float:
    """ticks 進める間に、車の前へ動いた距離（m）。位置の動きを、1 tickごとに、車の向きへ写して足す。"""
    total, car = 0.0, made.session.car
    for _ in range(ticks):
        x, z = car.x, car.z
        made.step(frame)
        total += (car.x - x) * math.cos(car.heading) + (car.z - z) * math.sin(car.heading)
    return total


def test_flow_the_rolled_distance_goes_up_and_down_with_the_car_and_holds_while_the_world_waits():
    # 位置の動きとの差は、速さの変わり方の分だけ（車は、1 tickを割った刻みごとの速さで動く。積み上げは、tickの終わりの速さで足す）。
    made = make(start=input_reference.app_start())
    assert made.rolled == 0.0 and moved_forwards(made, GAS, 120) == pytest.approx(made.rolled, abs=0.1) and made.rolled > 10.0
    # ポーズと操作設定の間は、そのまま。閉じれば、続きから。
    before = made.rolled
    hold(tap(made, "pause"), NEUTRAL, 30)
    tap(made, *TO_OPTIONS[1:])
    assert hold(made, NEUTRAL, 10).screen == "options" and made.rolled == before
    tap(made, "back", "back")
    assert made.screen == "race" and made.rolled == pytest.approx(before, abs=1.0) and made.rolled > before  # 閉じた後に、1〜2 tick 走っている
    # 後退で減る。横へ滑った分は、数えない。
    while made.session.car.gear != REVERSE or made.session.car.vx > -2.0:
        made.step(BRAKE)
        assert made.session.tick < 2000
    before = made.rolled
    assert moved_forwards(made, BRAKE, 30) == pytest.approx(made.rolled - before, abs=0.1) and made.rolled < before - 1.0
    made = sliding(slip_deg=60.0)
    made.step(NEUTRAL)
    assert 0.0 < made.rolled < 0.7 * made.session.car.speed / 60.0


def test_flow_the_rolled_distance_starts_from_zero_in_a_new_world_only():
    made = hold(make(start=input_reference.app_start()), GAS, 60)
    before = made.rolled
    # コース中央へ戻しても、そのまま（見えるのは、車輪の向きだけ）。
    tap(made, "pause", "down")
    assert cursor(made) == "return_to_track" and made.rolled == pytest.approx(before, abs=1.0)
    before = made.rolled
    made.step(pressing("confirm"))
    assert (made.screen, made.session.car.speed, made.rolled) == ("race", 0.0, before) and before > 1.0
    tap(made, "pause", "down", "down")
    made.step(pressing("confirm"))
    assert (made.screen, made.session.tick, made.rolled) == ("race", 0, 0.0)  # RESTART
    hold(made, GAS, 60)
    tap(made, *FINISH, "confirm")
    assert made.screen == "race" and made.rolled < 0.1  # AGAIN


# --- リプレイ（録る係へのつなぎ込みと、直前の走り）。録った値そのものは tests/test_replay.py ---
def recorded_directly(recipe) -> tuple:
    """画面の状態を通さずに、世界と録る係だけで録ったもの。返すのは (リプレイ, スキールが、鳴り止みと鳴り始めの線の間で鳴り続ける6 tickの、始めのtick)。"""
    sim, script = input_reference.make_sim(scripted.WORLD_SEED, None, recipe.start), scripted.script_of(recipe)[1]
    values = audio_reference.audio_values()
    chase = camera.spec_from_entry(DATA.entry("cameras", camera.CHASE))
    recorder, judge, turn, between = replay.Recorder(sim, DATA), audio_model.SoundJudge(values), 0.0, []
    for tick in range(recipe.ticks):
        sim.step(script.frame_at(tick))
        turn = camera.follow_slip(chase, turn, sim.car.vx, sim.car.vy)
        recorder.after_tick(sim, turn)
        skidding = judge.step(audio_model.heard_from(sim, ())).tyre == audio_model.SKID
        between.append(skidding and values.skid_off < audio_model.slip_use(sim.car, sim.wheel_surfaces) < values.skid_on)
    return recorder.finish(), next(tick for tick in range(len(between)) if all(between[tick:tick + 6]))


def test_flow_records_what_the_world_does_and_goes_on_through_a_pause():
    # 画面の状態を通した録りが、世界と録る係を直に回した録りと、全部同じ（カメラを回す角も。DRIFT CAM が OFF でも、入り切りを見る前の値を録る）。
    # 途中で、スキールが鳴っている間に、ポーズを開いて閉じる。録る係の判定は、始まりに戻らず、鳴り続ける（戻すと、鳴り始めの線に届くまで、切れる）。
    want, pause_at = recorded_directly(scripted.AKANE)
    made, script = make(Settings(drift_camera=False), start=scripted.AKANE.start), scripted.script_of(scripted.AKANE)[1]
    for tick in range(scripted.AKANE.ticks):
        made.step(script.frame_at(tick))
        if tick == pause_at:
            hold(tap(made, "pause"), NEUTRAL, 4)
            made.step(pressing("confirm"))
            assert made.screen == "race" and made.session.tick == tick + 1 and made.view_turn == 0.0
    tap(made, *FINISH)
    got = made.last_replay
    assert got == want and got.content_crc == want.content_crc and got.count == scripted.AKANE.ticks // 3 + 1
    after = [replay.unpack_sample(got.grid, got.samples[0], (pause_at + 1) // 3 + index) for index in (1, 2)]
    assert [sample.tyre for sample in after] == [audio_model.SKID] * 2  # ポーズの後の回分
    assert max(abs(replay.unpack_sample(got.grid, got.samples[0], index).turn) for index in range(got.count)) > math.radians(1.0)


def test_flow_the_last_run_stays_until_the_next_one_is_a_second_long():
    made = tap(hold(at("race"), GAS, 100), *FINISH)
    first = made.last_replay
    assert type(first) is replay.Replay and first.count > 30 and first.track_id == "akane_short"
    with pytest.raises(AttributeError):
        made.last_replay = None
    tap(made, "back", "back", "down", "confirm", "back", "up", "confirm", "confirm")  # 選択、タイトル、操作設定を通って、次の走行へ
    assert made.screen == "race" and made.last_replay is first
    # 1秒たたずに終えても、残る。続けて押した AGAIN でも、消えない。
    hold(made, GAS, 50)
    tap(made, *FINISH)
    assert made.last_replay is first
    tap(made, "confirm")
    hold(made, GAS, 59 - made.session.tick)
    assert made.last_replay is first  # 20回分まで
    made.step(GAS)
    assert made.session.tick == 60 and made.last_replay is None  # 21回分目で、手放す
    # 20回分ちょうどで終えたら、新しい走りに替わる。
    made = tap(hold(at("race"), GAS, 100), *FINISH, "confirm")
    first = made.last_replay
    tap(hold(made, GAS, 57 - made.session.tick), *FINISH)
    assert made.last_replay is not first and made.last_replay.count == 20


def test_flow_title_and_restart_throw_the_recording_away():
    made = tap(hold(at("race"), GAS, 100), *FINISH, "confirm")
    first = made.last_replay
    hold(made, GAS, 30)
    tap(made, *TO_TITLE)
    assert made.screen == "title" and made.last_replay is first  # 録っていたものは、残さない。直前の走りは、そのまま
    tap(made, "confirm", "confirm")
    hold(made, GAS, 100)
    tap(made, *TO_TITLE)
    assert made.last_replay is None  # 1秒を超えて走ったので、直前の走りは、もう無い。TITLE で捨てた走りも、入らない
    tap(made, "confirm", "confirm")
    hold(made, GAS, 100)
    tap(made, "pause", "down", "down", "confirm")  # RESTART
    hold(made, GAS, 63 - made.session.tick)
    tap(made, *FINISH)
    assert made.last_replay.count == 22  # 始め直した後の分だけ


def test_flow_return_to_track_is_recorded_as_a_mark_and_an_event():
    made = hold(sliding(), NEUTRAL, 5)
    assert made.session.tick == 5 and made.view_turn > 0.1
    tap(made, "pause", "down", "confirm")
    assert made.session.recoveries == 1
    tap(hold(made, NEUTRAL, 80), *FINISH)
    got = made.last_replay
    samples = [replay.unpack_sample(got.grid, got.samples[0], index) for index in range(got.count)]
    assert [index for index, sample in enumerate(samples) if sample.jump] == [2]  # 5 tick 目で戻した。次に録るのは、6 tick 目
    assert [tuple(event) for event in got.events] == [(5, 0, replay.RECOVER, 0, 0, 0)]
    assert samples[1].turn > 0.1 and samples[2].turn == 0.0  # 戻した後の、カメラを回す角


# --- 逆向き（WRONG WAY） ---
# アカネ・ショートの、スタートの直線（コースの向きが、ほぼ0）と、バックの直線（ほぼ ±π。折り返しの境）の、コースに沿った距離。
START_STRAIGHT_M, BACK_STRAIGHT_M = 100.0, 900.0
STRAIGHTS = pytest.mark.parametrize("place_m, headings", [(START_STRAIGHT_M, (0.02, -0.02)), (BACK_STRAIGHT_M, (math.pi - 0.02, -math.pi + 0.02))], ids=["start", "back"])


def on_akane(place_m: float, heading: float, speed_m_s: float) -> Flow:
    """アカネ・ショートの、中心線の上に、向き heading（rad）、速さ speed_m_s（負は、後ろ向きに動く）で置いた走行。"""
    made = make(start=input_reference.app_start())
    x, z, course_heading = made.session.track.pose_at(place_m)
    assert abs(math.sin(course_heading)) < 0.001  # 直線の上
    made.session.place_car(x, z, heading, speed_m_s)
    made.step(NEUTRAL)  # 置き直したtick（進行距離が、大きく動く）
    return made


@STRAIGHTS
def test_flow_wrong_way_comes_on_after_sixty_ticks_of_driving_backwards_round_the_course(place_m, headings):
    for heading in headings:
        made = on_akane(place_m, heading + math.pi if heading < 0.0 else heading - math.pi, 15.0)
        hold(made, GAS, 30)
        made.session.place_car(made.session.car.x, made.session.car.z, heading, 0.0)
        made.step(NEUTRAL)  # コースの向きに、止まっている。数えは0から
        made.session.place_car(made.session.car.x, made.session.car.z, heading + math.pi if heading < 0.0 else heading - math.pi, 15.0)
        for tick in range(1, 62):
            before = made.session.laps.progress
            made.step(GAS)
            assert made.session.laps.progress < before
            assert shown(made).wrong_way is (tick >= 60 == flow.WRONG_WAY_TICKS), tick


@STRAIGHTS
def test_flow_wrong_way_does_not_come_on_while_backing_away_from_a_wall(place_m, headings):
    # コースの向きを向いたまま、後退で下がる（進行距離は減る）。コースの向きが ±π の直線では、向きを、そのまま引くと、2π近くずれて見える。
    for heading in headings:
        made = on_akane(place_m, heading, 0.0)
        before = made.session.laps.progress
        for _ in range(150):
            made.step(BRAKE)
            assert shown(made).wrong_way is False
        assert made.session.car.gear == REVERSE and made.session.laps.progress < before - 5.0


def test_flow_wrong_way_needs_the_distance_to_go_down():
    # 逆を向いたまま、コースの向きへ滑っていく間（スピンの後）は、出さない。
    made = on_akane(START_STRAIGHT_M, math.pi, -25.0)
    before = made.session.laps.progress
    for _ in range(90):
        made.step(NEUTRAL)
        assert shown(made).wrong_way is False
    assert made.session.laps.progress > before + 20.0


def driving_backwards(ticks: int) -> Flow:
    """アカネ・ショートのスタートの直線を、逆向きに ticks だけ走った走行。"""
    made = on_akane(START_STRAIGHT_M, 0.0, 0.0)
    made.session.place_car(made.session.car.x, made.session.car.z, math.pi, 15.0)
    return hold(made, GAS, ticks)


def test_flow_wrong_way_starts_counting_again_after_one_good_tick():
    made = driving_backwards(59)
    x, z = made.session.car.x, made.session.car.z
    made.session.place_car(x, z, 0.0, 15.0)
    made.step(GAS)
    made.session.place_car(x, z, math.pi, 15.0)
    assert shown(hold(made, GAS, 59)).wrong_way is False and shown(hold(made, GAS, 1)).wrong_way is True


def test_flow_wrong_way_keeps_its_count_under_the_pause_but_does_not_show_there():
    # 59 tick走って、ポーズを長く開いても、増えない。閉じて、あと1 tickで出る。
    made = hold(tap(driving_backwards(59), "pause"), NEUTRAL, 100)
    assert made.screen == "pause" and shown(made).wrong_way is False
    made.step(pressing("back"))  # 閉じる
    assert made.screen == "race" and shown(made).wrong_way is False
    made.step(GAS)
    assert shown(made).wrong_way is True
    # 出ている間にポーズを開くと、消える（ポーズの囲みと同じ所に出るので）。閉じれば、また出る。
    made.step(pressing("pause"))
    assert made.screen == "pause" and shown(made).wrong_way is False
    made.step(pressing("back"))
    assert shown(made).wrong_way is True


@pytest.mark.parametrize("downs", [1, 2], ids=["return_to_track", "restart"])
def test_flow_wrong_way_is_forgotten_when_the_car_is_put_somewhere_else(downs):
    made = driving_backwards(70)
    assert shown(made).wrong_way is True
    made.step(pressing("pause"))
    for name in (*("down",) * downs, "confirm"):
        made.step(pressing(name))
    assert made.screen == "race" and shown(made).wrong_way is False


def test_flow_what_the_hud_needs_is_not_in_the_summary_of_the_world():
    # 終えた周と、逆向きの数えは、Flow が持つ。世界を直に回しても、要約は同じ（上の「開始の指定」のテストも見る）。
    made = driving_backwards(70)
    assert not any("wrong" in name or "backward" in name or "finished" in name for name in made.session.summary())


def test_flow_makes_the_course_map_once_for_the_same_course():
    made = make(start=scripted.LAP.start)
    first = shown(made).course
    tap(made, "pause", "down", "down", "confirm")  # RESTART。新しい世界でも、略図は、作り直さない
    assert made.session.tick <= 2 and shown(made).course is first
    assert shown(at("race")).course != first  # 別のコース


# --- リザルト ---
def test_flow_the_result_shows_the_laps_of_the_race_that_was_finished():
    made = make(start=scripted.LAP.start, notice=NOTICES[2])
    script = scripted.script_of(scripted.LAP)[1]
    for tick in range(scripted.LAP.ticks):
        made.step(script.frame_at(tick))
    laps = made.session.laps
    assert laps.laps == 1
    name, view = made.view()[0]
    assert name == "race" and (view.lap, view.best_ms) == (2, laps.best_ms)
    tap(made, "pause", "down", "confirm")  # コース中央へ戻す
    assert made.view()[0][1].time_state == "void"
    tap(made, *FINISH)
    ((name, view),) = made.view()
    assert name == "result" and type(view) is ResultView
    assert [(row.number, row.time_ms, row.valid) for row in view.laps] == [(1, laps.last_ms, True)]
    assert (view.cursor, view.best_ms, view.recoveries, view.notice) == ("again", laps.best_ms, 1, NOTICES[2])
    assert view.replay is True
    for item in ("replay", "title"):
        tap(made, "down")
        assert made.view()[0][1] == dataclasses.replace(view, cursor=item)  # カーソルを動かしても、値は同じ


def test_flow_the_result_of_a_race_without_a_lap_is_empty():
    view = at("result").view()[0][1]
    assert (view.laps, view.best_ms, view.recoveries) == ((), None, 0)


# --- 表示用の値の並び ---
def test_flow_view_lists_the_screens_from_the_bottom_up():
    # 操作設定は、ポーズの上に開いても、それだけを返す（下の画面も描くと、HUDとポーズの字の上に、13行が載って読めない）。
    # リプレイは、リザルトの上に開いても、それだけ。操作のメニューは、リプレイの上に重ねる。
    kinds = {
        "title": [TitleView], "select": [SelectView], "options": [OptionsView], "race": [RaceView], "pause": [RaceView, PauseView], "result": [ResultView],
        "replay": [ReplayView], "replay_menu": [ReplayView, ReplayMenuView],
    }
    assert tuple(kinds) == flow.FLOW_SCREENS == tuple(flow.COVERS) and [name for name, covers in flow.COVERS.items() if not covers] == ["pause", "replay_menu"]
    for screen, types in kinds.items():
        views = at(screen).view()
        assert [type(view) for _, view in views] == types and views[-1][0] == screen
    assert [name for name, _ in at("pause").view()] == ["race", "pause"]  # ポーズは、走行の上


# --- 開始の指定 ---
@pytest.mark.parametrize("recipe", [scripted.WORLD, scripted.WALL, scripted.MANUAL], ids=lambda recipe: recipe.name)
def test_flow_a_race_from_a_given_start_is_the_same_as_the_world_stepped_directly(recipe):
    made = make(Settings(assist=False, transmission="MT", view="bumper"), start=recipe.start)  # 保存した設定は、走らせ方に混ざらない（視点だけ、設定から）
    assert (made.screen, made.viewpoint, made.session.tick) == ("race", "bumper", 0)
    script, world = scripted.script_of(recipe)[1], input_reference.make_sim(start=recipe.start)
    for tick in range(recipe.ticks):
        # キー Z と X で踏んだ形にする（重なるメニューのボタンも立てる）。始まりに、離すまで0を掛けていれば、ここで違いが出る。
        frame = script.frame_at(tick)
        keys = [button for name, button in flow.PEDAL_BUTTONS.items() if getattr(frame, name)]
        frame = dataclasses.replace(frame, held=frame.held.union(keys))
        made.step(frame)
        world.step(frame)
    assert made.held_ticks == 0 and made.session.summary() == world.summary()


def test_flow_the_pedals_of_the_adapter_follow_the_world():
    start = input_reference.tool_start()
    start = dataclasses.replace(start, options=dataclasses.replace(start.options, pedals="r_stick"))
    made = make(start=start)
    assert made.pedals == "r_stick"
    tap(made, "pause")
    assert made.pedals == "r_stick"
    tap(made, *FINISH[1:])
    assert made.session is None and made.pedals == "trigger"


def test_flow_works_with_the_longest_names_of_the_test_pack():
    # 試験用データの、いちばん長い車名（14字）まで、選べる。
    made = tap(input_reference.make_flow(pack="extreme"), "confirm", *["right"] * 10)
    view = made.view()[0][1]
    assert view.car_number == view.car_count > 4 and view.car_name == "WWWWWWWWWWWWWW"
    tap(made, "confirm")
    assert made.session.car_id == "wide_test_car"


# --- 開発用の表示 debug の値 ---
def test_flow_debug_view_holds_tick_renders_the_input_frame_the_car_and_the_measured_times():
    frame = InputFrame(steer_analog=0.5, held=frozenset({"up"}))
    view = DebugView(120, 60, frame, CAR, PERF)
    assert (view.tick, view.renders, view.frame, view.car, view.perf) == (120, 60, frame, CAR, PERF)
    # 知らせの1行は、持たない（タイトル、選択、操作設定、リザルトが出す）。
    assert [field.name for field in dataclasses.fields(DebugView)] == ["tick", "renders", "frame", "car", "perf"]


def test_flow_debug_view_cannot_be_changed():
    view = DebugView(0, 0, NEUTRAL, CAR, PERF)
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.renders = 5
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.car = CAR
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.car.gear = 4
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.perf = PERF
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.perf.boot_s_x10 = 5


def test_flow_debug_view_rejects_a_misspelt_field_and_a_missing_one():
    # 素の辞書だと、項目の打ち間違いは、描く時まで分からない。型なら、作る時に落ちる。車の値と、処理時間の値を渡し忘れても、止まった車や、
    # 測れていない値で、黙って描かない。
    values = {"tick": 1, "renders": 2, "frame": NEUTRAL, "car": CAR, "perf": PERF}
    assert DebugView(**values).renders == 2
    with pytest.raises(TypeError):
        DebugView(**{("render" if name == "renders" else name): value for name, value in values.items()})
    for name in values:
        with pytest.raises(TypeError):
            DebugView(**{key: value for key, value in values.items() if key != name})


@pytest.mark.parametrize("tick, renders", [(1.0, 2), (1, 2.5), (True, 2), (1, False), ("1", 2), (None, 2)])
def test_flow_debug_view_rejects_counts_that_are_not_integers(tick, renders):
    with pytest.raises(TypeError):
        DebugView(tick, renders, NEUTRAL, CAR, PERF)


@pytest.mark.parametrize("tick, renders", [(-1, 0), (0, -1)])
def test_flow_debug_view_rejects_negative_counts(tick, renders):
    with pytest.raises(ValueError):
        DebugView(tick, renders, NEUTRAL, CAR, PERF)


@pytest.mark.parametrize("frame", [None, (0, 0, 0), {"steer_analog": 0.0}, "NEUTRAL"])
def test_flow_debug_view_rejects_anything_but_an_input_frame(frame):
    with pytest.raises(TypeError):
        DebugView(0, 0, frame, CAR, PERF)


@pytest.mark.parametrize("car", [None, (87, 3, 5200, 1234, -56, "asphalt"), dataclasses.asdict(CAR), "CAR"])
def test_flow_debug_view_rejects_anything_but_a_car_view(car):
    with pytest.raises(TypeError):
        DebugView(0, 0, NEUTRAL, car, PERF)


@pytest.mark.parametrize("perf", [None, (3, 12, 24, 41, 600, 300, 12, None), dataclasses.asdict(PERF), "PERF"])
def test_flow_debug_view_rejects_anything_but_a_perf_view(perf):
    with pytest.raises(TypeError):
        DebugView(0, 0, NEUTRAL, CAR, perf)


# --- 処理時間の値（表示用の値の一部） ---
def test_flow_perf_view_holds_whole_tenths_or_not_measured():
    assert [field.name for field in dataclasses.fields(PerfView)] == list(PERF_FIELDS) == [
        "update_mean_ms_x10", "update_max_ms_x10", "render_mean_ms_x10", "render_max_ms_x10",
        "updates_per_s_x10", "renders_per_s_x10", "boot_s_x10", "page_s_x10",
    ]
    assert dataclasses.astuple(PERF) == (3, 12, 24, 41, 600, 300, 12, None)
    assert all(value is None or type(value) is int for value in dataclasses.astuple(PERF))
    # どれも測れていない値（最初の数tick）も、作れる。
    assert dataclasses.astuple(PERF_NOT_MEASURED) == (None,) * 8
    assert PerfView(0, 0, 0, 0, 0, 0, 0, 0).boot_s_x10 == 0


@pytest.mark.parametrize("field", PERF_FIELDS)
@pytest.mark.parametrize("value", [1.5, True, "12", [12]])
def test_flow_perf_view_rejects_values_that_are_not_integers(field, value):
    # 小数を、そのまま渡さない（丸めるのは、測った値を表示の桁に収める所 capped_tenths の1か所）。
    with pytest.raises(TypeError):
        dataclasses.replace(PERF, **{field: value})


@pytest.mark.parametrize("field", PERF_FIELDS)
def test_flow_perf_view_rejects_negative_values(field):
    with pytest.raises(ValueError):
        dataclasses.replace(PERF, **{field: -1})


@pytest.mark.parametrize("field", PERF_FIELDS)
def test_flow_perf_view_does_not_raise_on_a_value_beyond_the_digits(field):
    # 上限では、例外にしない（ふつうの起動の、実描画の中で作る。例外になると、ブラウザ版は、エラー表示で止まる）。
    assert getattr(dataclasses.replace(PERF, **{field: 10 ** 9}), field) == 10 ** 9


# --- 車の値（表示用の値の一部） ---
def test_flow_car_view_holds_integers_the_surface_name_and_the_three_marks_only():
    names = ["speed_kmh", "gear", "rpm", "x_dm", "z_dm", "surface", "abs_active", "tcs_active", "counter"]
    assert [field.name for field in dataclasses.fields(CarView)] == names
    assert dataclasses.astuple(CAR) == (87, 3, 5200, 1234, -56, "asphalt", False, True, False)
    assert [type(value) for value in dataclasses.astuple(CAR)] == [int] * 5 + [str] + [bool] * 3
    assert dataclasses.replace(CAR, speed_kmh=0, gear=REVERSE, x_dm=0).gear == -1  # 後退のギアは −1。位置は、負も、0もある
    assert (views.KMH_PER_M_S, views.DM_PER_M) == (3.6, 10)


@pytest.mark.parametrize("change", [
    {"speed_kmh": 87.5}, {"speed_kmh": True}, {"gear": 3.0}, {"gear": "R"}, {"rpm": 5200.0}, {"rpm": None},
    {"x_dm": 123.4}, {"z_dm": "-5.6"}, {"x_dm": False}, {"abs_active": 1}, {"tcs_active": None}, {"counter": 0.4},
])
def test_flow_car_view_rejects_values_of_another_type(change):
    # 小数を、そのまま渡さない（丸めるのは、世界から作る所の1か所）。作動の印は、真偽だけ（緩和の強さなどの数を、渡さない）。
    with pytest.raises(TypeError):
        dataclasses.replace(CAR, **change)


@pytest.mark.parametrize("change", [{"speed_kmh": -1}, {"rpm": -1}, {"gear": 0}, {"surface": "sand"}, {"surface": "ASPHALT"}, {"surface": ""}, {"surface": None}])
def test_flow_car_view_rejects_values_out_of_range(change):
    with pytest.raises(ValueError):
        dataclasses.replace(CAR, **change)


def test_flow_car_view_of_the_world_at_the_start():
    sim = input_reference.make_sim()
    view = car_view(sim)
    assert view == CarView(speed_kmh=0, gear=1, rpm=850, x_dm=600, z_dm=0, surface="asphalt", abs_active=False, tcs_active=False, counter=False)
    assert sim.summary() == input_reference.make_sim().summary()  # 世界は、書き換えない


@pytest.mark.parametrize("name", ["abs_active", "tcs_active", "counter"])
def test_flow_car_view_takes_each_mark_from_the_last_command_of_the_world(name):
    sim = input_reference.make_sim()
    sim.command = sim.command._replace(**{name: True})
    view = car_view(sim)
    assert {mark: getattr(view, mark) for mark in ("abs_active", "tcs_active", "counter")} == {
        "abs_active": name == "abs_active", "tcs_active": name == "tcs_active", "counter": name == "counter",
    }


def test_flow_car_view_rounds_the_speed_to_whole_kmh_and_the_position_to_tenths_of_a_metre():
    sim = input_reference.make_sim()
    x, z, heading = sim.track.pose_at(123.44, -9.06)  # 1本目の直線の、右の芝
    sim.place_car(x, z, heading, 27.0)
    view = car_view(sim)
    assert (view.speed_kmh, view.x_dm, view.z_dm, view.surface) == (97, 1234, -91, "grass")  # 毎秒27 m は、時速97.2 km
    assert view.gear >= 2 and view.rpm == round(sim.car.rpm)


@functools.cache
def views_of(recipe) -> tuple:
    """組（tools/scripted.py）の台本を回した世界の、全tickの、車の値。"""
    sim, script = scripted.world_of(recipe), scripted.script_of(recipe)[1]
    views = []
    for tick in range(recipe.ticks):
        sim.step(script.frame_at(tick))
        views.append((car_view(sim), sim.on_wall))
    return tuple(views)


def test_flow_car_view_can_be_made_on_every_tick_of_the_driver_scripts():
    # 仮の周回路を、1周と少し（3速まで上げる）。
    views = [view for view, _ in views_of(scripted.LAP)]
    assert len(views) == scripted.LAP.ticks
    assert max(view.speed_kmh for view in views) > 110 and {view.gear for view in views} == {1, 2, 3}
    assert max(view.rpm for view in views) > 6500 and {view.surface for view in views} == {"asphalt"}
    assert views[899].x_dm > 2000 and views[899].z_dm > 500  # 900 tickでは、最初のコーナーの中
    # アカネ・ショートで、縁石にも乗る。
    views = [view for view, _ in views_of(scripted.AKANE)]
    assert len(views) == scripted.AKANE.ticks and {view.surface for view in views} <= {"asphalt", "kerb"} and max(view.speed_kmh for view in views) > 100


def test_flow_car_view_can_be_made_on_every_tick_of_the_wall_script_in_reverse_on_the_grass_and_at_the_wall():
    views = views_of(scripted.WALL)
    assert len(views) == scripted.WALL.ticks
    in_reverse = [view for view, _ in views if view.gear == REVERSE]
    on_grass = [view for view, _ in views if view.surface == "grass"]
    at_the_wall = [view for view, on_wall in views if on_wall]
    assert len(in_reverse) > 60 and len(on_grass) > 100 and at_the_wall  # 後退のギア、芝の上、壁に当たっている間も、作れる
    assert {view.gear for view, _ in views} == {REVERSE, 1}
    assert max(view.speed_kmh for view in in_reverse) >= 5  # 後ろへ進んでいる間も、速度は0以上
    assert all(view.speed_kmh >= 0 and view.rpm >= 0 for view, _ in views)


# --- 測った値を、表示の 0.1 刻みの整数にして、桁いっぱいで頭打ちにする ---
@pytest.mark.parametrize("value, digits, want", [
    (0.0, 2, 0), (0.04, 2, 0), (0.05, 2, 0), (0.06, 2, 1), (1.0, 2, 10), (12.34, 2, 123), (12.36, 2, 124), (3, 2, 30),
    (99.8, 2, 998), (99.9, 2, 999), (99.94, 2, 999),  # 桁の内は、そのまま
    (59.96, 3, 600), (999.9, 3, 9999), (123.45, 1, 99),
])
def test_flow_capped_tenths_rounds_a_measured_value_to_tenths(value, digits, want):
    got = views.capped_tenths(value, digits)
    assert got == want and type(got) is int


@pytest.mark.parametrize("value, digits, want", [
    (99.95, 2, 999), (100.0, 2, 999), (12345.6, 2, 999), (1000.0, 3, 9999), (1e308, 3, 9999), (float("inf"), 2, 999), (10 ** 400, 2, 999),
])
def test_flow_capped_tenths_stops_at_the_widest_value_the_digits_can_show(value, digits, want):
    # 表示の桁を超えた値は、桁いっぱいの値にする。例外にしない（ふつうの起動の、更新か実描画の中で呼ぶ）。
    got = views.capped_tenths(value, digits)
    assert got == want and type(got) is int


def test_flow_capped_tenths_keeps_not_measured_apart_from_zero():
    assert views.capped_tenths(None, 2) is None  # 測れていない
    assert views.capped_tenths(float("nan"), 2) is None  # 数にならなかった値も、測れていない扱い
    assert views.capped_tenths(0.0, 2) == 0 and views.capped_tenths(0, 3) == 0
    assert views.capped_tenths(-0.5, 2) == 0 and views.capped_tenths(float("-inf"), 2) == 0  # 負の値は、0


def test_flow_capped_tenths_rejects_what_is_not_a_number_and_a_width_below_one():
    for value in ("1.5", True, [1.5], b"1"):
        with pytest.raises(TypeError):
            views.capped_tenths(value, 2)
    for digits in (0, -1, 2.0, True, None, "2"):
        with pytest.raises(ValueError):
            views.capped_tenths(1.5, digits)
