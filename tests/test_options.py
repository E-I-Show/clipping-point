"""走らせ方と、開始の指定（cp_core.options）のテスト。道具の走らせ方と、アプリの既定も、ここで見る。pyxel は読み込まない。

アプリの既定は、cp_core/flow.py の default_start()。
開始の指定が、検証の口から世界まで届くことは、道具 run（確かめ sim_ids）と web-smoke が見る。ここでは、道具では見えない配線を、ソースで見る。
"""
import ast
import dataclasses
import json

import pytest

import input_reference
from cp_core import controls, options, profile
from cp_core.flow import CAR_ID, TRACK_ID, WORLD_SEED, default_controls, default_start
from cp_core.options import PEDALS, TRANSMISSIONS, RunOptions, StartSpec, start_from_value
from cp_core.profile import ControlSettings, Settings
from cp_core.setup import STANDARD
from test_screens import APP_PY, app_method, assigned_once, self_attribute_values

ANALOG, DIGITAL = (1, 2, 3, 4, 5, 1, 2, 3), (5, 4, 3, 2, 1, 5, 4, 3)
SETUP = (1, 2, 4, 5, 3, 1)  # セッティングの段階（標準でない組）
OPTIONS = RunOptions(assist=False, analog_levels=ANALOG, digital_levels=DIGITAL, pedals="r_stick", transmission="MT", setup=SETUP)
START = StartSpec("shirogane", "akane_short", OPTIONS)
VALUE = {
    "car": "shirogane", "track": "akane_short",
    "options": {"assist": False, "analog": list(ANALOG), "digital": list(DIGITAL), "pedals": "r_stick", "transmission": "MT", "setup": list(SETUP)},
}


# --- 走らせ方 ---
def test_options_have_no_defaults_and_cannot_be_changed():
    assert [field.name for field in dataclasses.fields(RunOptions)] == ["assist", "analog_levels", "digital_levels", "pedals", "transmission", "setup"]
    assert all(field.default is field.default_factory is dataclasses.MISSING for field in (*dataclasses.fields(RunOptions), *dataclasses.fields(StartSpec)))
    with pytest.raises(TypeError):
        RunOptions()  # 黙って、既定で走らない
    with pytest.raises(TypeError):
        RunOptions(False, ANALOG, DIGITAL, "trigger")  # 名を付けて渡す（2つの段階の組を、取り違えない）
    with pytest.raises(AttributeError):
        OPTIONS.assist = True
    assert PEDALS == ("trigger", "button", "r_stick") == (options.PEDALS_TRIGGER, options.PEDALS_BUTTON, options.PEDALS_R_STICK)
    assert (options.LEVEL_MIN, options.LEVEL_MAX, options.LEVEL_COUNT) == (1, 5, len(controls.ITEMS))
    # 変速の方式の名の組は、設定（保存する項目）と同じ1つ。
    assert TRANSMISSIONS == ("AT", "MT") == (options.TRANSMISSION_AT, options.TRANSMISSION_MT) and profile.TRANSMISSIONS is TRANSMISSIONS


@pytest.mark.parametrize("changes, word", [
    ({"assist": 1}, "assist"), ({"assist": None}, "assist"), ({"assist": "ON"}, "assist"),
    ({"analog_levels": ANALOG[:7]}, "analog_levels"), ({"digital_levels": (*DIGITAL, 3)}, "digital_levels"), ({"analog_levels": ()}, "analog_levels"),
    ({"analog_levels": list(ANALOG)}, "analog_levels"), ({"digital_levels": None}, "digital_levels"),
    ({"analog_levels": (0, *ANALOG[1:])}, "analog_levels"), ({"digital_levels": (*DIGITAL[:7], 6)}, "digital_levels"),
    ({"analog_levels": (True, *ANALOG[1:])}, "analog_levels"), ({"digital_levels": (3.0, *DIGITAL[1:])}, "digital_levels"), ({"digital_levels": ("3", *DIGITAL[1:])}, "digital_levels"),
    ({"pedals": "TRIGGER"}, "pedals"), ({"pedals": ""}, "pedals"), ({"pedals": None}, "pedals"), ({"pedals": ["trigger"]}, "pedals"),
    ({"transmission": "mt"}, "transmission"), ({"transmission": ""}, "transmission"), ({"transmission": None}, "transmission"), ({"transmission": True}, "transmission"),
    ({"setup": SETUP[:5]}, "setup"), ({"setup": (*SETUP, 2)}, "setup"), ({"setup": list(SETUP)}, "setup"), ({"setup": None}, "setup"), ({"setup": ()}, "setup"),
    ({"setup": (0, *SETUP[1:])}, "gear_ratio"), ({"setup": (3, 6, 3, 3, 3, 2)}, "wing"), ({"setup": (3, 3, 3.0, 3, 3, 2)}, "suspension"),
    ({"setup": (3, 3, 3, True, 3, 2)}, "brake_balance"), ({"setup": (3, 3, 3, 3, "3", 2)}, "traction"), ({"setup": (3, 3, 3, 3, 3, 4)}, "steering"),  # ステアリングは、3段階
])
def test_options_wrong_values_are_value_errors_that_name_the_field(changes, word):
    with pytest.raises(ValueError, match=word):
        dataclasses.replace(OPTIONS, **changes)


# --- 開始の指定 ---
def test_options_start_goes_to_a_json_value_and_back():
    assert START.as_value() == VALUE and start_from_value(VALUE) == START
    text = json.dumps(START.as_value())
    assert start_from_value(json.loads(text)) == START  # 環境変数と、window.CP_PROBE は、JSONの文で渡る
    assert start_from_value(input_reference.tool_start().as_value()) == input_reference.tool_start()
    with pytest.raises(AttributeError):
        START.car = "kazane"


@pytest.mark.parametrize("value, word", [
    (None, "start"), ([], "start"), ("kazane", "start"), ({}, "car"),
    ({**VALUE, "seed": 0}, "seed"), ({key: VALUE[key] for key in ("car", "track")}, "options"), ({key: VALUE[key] for key in ("car", "options")}, "track"),
    ({**VALUE, "car": None}, "car"), ({**VALUE, "car": ""}, "car"), ({**VALUE, "track": 3}, "track"),
    ({**VALUE, "options": None}, "options"), ({**VALUE, "options": [1]}, "options"),
    ({**VALUE, "options": {**VALUE["options"], "tune": [3]}}, "tune"),  # 知らない鍵
    ({**VALUE, "options": {key: value for key, value in VALUE["options"].items() if key != "setup"}}, "setup"),
    ({**VALUE, "options": {**VALUE["options"], "setup": [3]}}, "setup"), ({**VALUE, "options": {**VALUE["options"], "setup": "333332"}}, "setup"),
    ({**VALUE, "options": {**VALUE["options"], "setup": [3, 3, 3, 3, 3, 5]}}, "steering"),
    ({**VALUE, "screen": "title"}, "screen"), ({**VALUE, "options": {**VALUE["options"], "view": "chase"}}, "view"),  # 画面の名と視点は、入れない
    ({**VALUE, "options": {key: value for key, value in VALUE["options"].items() if key != "transmission"}}, "transmission"),
    ({**VALUE, "options": {**VALUE["options"], "transmission": "CVT"}}, "transmission"),
    ({**VALUE, "options": {key: value for key, value in VALUE["options"].items() if key != "assist"}}, "assist"),
    ({**VALUE, "options": {key: value for key, value in VALUE["options"].items() if key != "digital"}}, "digital"),
    ({**VALUE, "options": {**VALUE["options"], "analog": [3] * 7}}, "analog"),
    ({**VALUE, "options": {**VALUE["options"], "digital": "33333333"}}, "digital"),
    ({**VALUE, "options": {**VALUE["options"], "digital": [3.0] * 8}}, "digital"),
    ({**VALUE, "options": {**VALUE["options"], "assist": 1}}, "assist"),
    ({**VALUE, "options": {**VALUE["options"], "pedals": "stick"}}, "pedals"),
])
def test_options_a_start_of_another_shape_is_a_value_error_that_names_the_key(value, word):
    # 省いた鍵を、黙って既定で埋めない。
    with pytest.raises(ValueError, match=word):
        start_from_value(value)


def test_options_a_start_needs_run_options():
    with pytest.raises(ValueError, match="options"):
        StartSpec("kazane", "test_loop", VALUE["options"])


# --- 道具の側の値（tools/input_reference.py） ---
def shipped_presets() -> tuple:
    return controls.preset_levels(input_reference.load_data().entry("assists", controls.DEFAULT_SET))


def test_options_the_presets_written_in_the_tools_are_those_of_the_data():
    # 道具は、アプリの既定を、定義データを読まずに書いて持つ。presets を変えたら、ここが落ちる（tools/input_reference.py も変える合図）。
    assert (input_reference.PRESET_ANALOG, input_reference.PRESET_DIGITAL) == shipped_presets()


def test_options_of_the_tools_are_the_presets_with_the_curves_and_the_dead_zone_at_level_one():
    analog, digital = shipped_presets()
    made = input_reference.tool_options()
    straight = {"steer_curve", "throttle_curve", "brake_curve", "dead_zone"}
    assert dict(zip(controls.ITEMS, made.analog_levels)) == {name: 1 if name in straight else level for name, level in zip(controls.ITEMS, analog)}
    assert made.digital_levels == digital  # デジタルの STEER CURVE は、押し始めの速さなので、段階1にしない
    assert (made.assist, made.pedals, made.transmission) == (True, "trigger", "AT")
    assert input_reference.tool_options(assist=False) == dataclasses.replace(made, assist=False)
    assert input_reference.tool_start() == StartSpec("kazane", "test_loop", made)
    manual = dataclasses.replace(made, transmission="MT")  # MT は、頼んだときだけ
    assert input_reference.tool_options(transmission="MT") == manual and input_reference.tool_start(transmission="MT") == StartSpec("kazane", "test_loop", manual)
    # セッティングは、道具もアプリも、標準の組。ほかの段階は、頼んだときだけ。
    assert made.setup == (3, 3, 3, 3, 3, 2) == STANDARD == input_reference.APP_SETUP == input_reference.app_start().options.setup
    assert input_reference.tool_options(setup=SETUP) == dataclasses.replace(made, setup=SETUP)
    # アプリの既定と、違う走らせ方（渡した走らせ方を捨てて、既定で走ると、道具 run の sim_ids が落ちる）。
    assert made != input_reference.app_start().options


# --- アプリの既定（cp_core/flow.py）と、配線（app.py のソースを読む） ---
@pytest.mark.parametrize("transmission", ["AT", "MT"])
@pytest.mark.parametrize("assist", [True, False])
def test_options_app_default_start_comes_from_the_constants_the_saved_settings_and_the_presets(assist, transmission):
    made = default_start(Settings(assist=assist, transmission=transmission), default_controls(input_reference.load_data()))
    assert (made.car, made.track) == ("kazane", "akane_short") == (CAR_ID, TRACK_ID)  # コースは、道具の既定（test_loop）と違う
    assert made.options.assist is assist and made.options.transmission == transmission
    # アナログの組と、デジタルの組を、取り違えない。
    assert (made.options.analog_levels, made.options.digital_levels) == shipped_presets() == ((3, 3, 3, 3, 2, 2, 3, 3), (4, 3, 4, 3, 3, 3, 3, 3))
    assert made.options.pedals == "trigger" and WORLD_SEED == 0 and made.options.setup == (3, 3, 3, 3, 3, 2)  # セッティングは、選ぶ画面ができるまで、標準
    # 道具の側に書いた、アプリの既定（設定が保存されていないので、アシストはON、変速は AT）と同じ。
    want = dataclasses.replace(input_reference.app_start().options, assist=assist, transmission=transmission)
    assert made == dataclasses.replace(input_reference.app_start(), options=want)
    assert default_start(Settings(), default_controls(input_reference.load_data())) == input_reference.app_start()


def test_options_the_app_takes_the_levels_and_the_pedals_from_the_saved_control_settings():
    # 保存した操作設定があれば、定義データの既定でなく、その値。アナログの組とデジタルの組を、取り違えない。
    made = default_start(Settings(), ControlSettings(analog_levels=ANALOG, digital_levels=DIGITAL, pedals="r_stick")).options
    assert (made.analog_levels, made.digital_levels, made.pedals) == (ANALOG, DIGITAL, "r_stick")
    assert (made.assist, made.transmission, made.setup) == (True, "AT", STANDARD)


def test_options_default_controls_are_the_presets_of_the_data_and_the_triggers():
    made = default_controls(input_reference.load_data())
    assert (made.analog_levels, made.digital_levels) == shipped_presets() and made.pedals == "trigger"


def test_options_app_takes_the_default_start_and_the_seed_from_the_flow():
    # 守りのテスト。既定の車、コース、世界の種を、app.py に、別に書かない（画面の状態が作る世界と、食い違う）。世界の種は、読み込みもしない
    # （世界を作るのは、画面の状態だけ）。
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    imported = {alias.name for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "cp_core.flow" for alias in node.names}
    assert "default_start" in imported and "WORLD_SEED" not in imported
    named = {target.id for node in ast.walk(tree) if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
    assert not {"WORLD_SEED", "CAR_ID", "TRACK_ID"} & named and "default_start" not in {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}


def main_of_the_app() -> ast.FunctionDef:
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    return next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")


def test_options_app_uses_the_given_start_and_the_default_only_without_one():
    # 守りのテスト。渡された開始の指定があれば、それを、画面の状態へ渡す（その走行で始まる）。無ければ None（タイトルで始まる。走行の開始の指定は、
    # 保存した設定と選択の値から、画面の状態が作る。tests/test_flow.py）。3Dの場面の、始めの車とコースだけは、無ければ、既定から取る。
    main = main_of_the_app()
    start, first = assigned_once(main, "start"), assigned_once(main, "first")
    assert [ast.unparse(node.value) for node in start] == ["run_config.start if run_config is not None else probe.start if probe is not None else None"]
    assert [ast.unparse(node.value) for node in first] == ["start if start is not None else default_start(saved.settings, saved.controls)"]
    assert [ast.unparse(value) for value in self_attribute_values(app_method("__init__"), "flow")] == [
        "Flow(data, replace(saved, notice=selected.notice or saved.notice), profile.Keeper(store, saved).keep, start)"
    ]


def test_options_app_reports_the_start_the_world_used_not_the_one_it_was_given():
    # 守りのテスト。結果の start は、世界（画面の状態の session）から取る。渡された値を、そのまま写すと、世界が使っていなくても、道具の確かめ（sim_ids）が
    # 通る。世界の無い画面では、どれも None（作り物の値で埋めない）。
    report = app_method("world_report")
    assert [ast.unparse(node) for node in report.body[1:3]] == ["flow, session = (self.flow, self.flow.session)", "opened = flow.replay_screen"]
    returned = next(node.value for node in ast.walk(report) if isinstance(node, ast.Return))
    assert {key.value: ast.unparse(value) for key, value in zip(returned.keys, returned.values)} == {
        "screen": "flow.screen", "held_ticks": "flow.held_ticks",
        "sim": "None if session is None else session.summary()",
        "start": "None if session is None else StartSpec(session.car_id, session.track_id, session.options).as_value()",
        "recoveries": "None if session is None else session.recoveries",
        # 開いているリプレイの値は、開いている物から取る（直前の走り flow.last_replay を写すと、別の物を開いていても通る）。
        "replay": "None if opened is None else opened.summary()", "replay_ticks": "self.replay_ticks",
    }
    # 結果の2つの口が、どちらも、これを入れる。
    for name in ("finish_run", "finish_probe"):
        spread = [
            ast.unparse(value) for node in ast.walk(app_method(name)) if isinstance(node, ast.Dict)
            for key, value in zip(node.keys, node.values) if key is None
        ]
        assert spread == ["self.world_report()", "self.input_report()"], name
