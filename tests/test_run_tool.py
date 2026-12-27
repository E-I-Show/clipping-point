"""道具 run（tools/run.py）の、保存のファイルを自分で読む関数のテスト。一時の置き場（tmp_path）の中だけで回す。Pyxelは使わない。

アプリを別プロセスで回すこと（終了コード、結果ファイルの有無、古い結果、世界の要約、保存の往復の申告）は、道具 selftest-break が見る。
ここでは、道具が、保存の往復が残したファイル（設定と操作設定）を読んで、往復の見本と比べる所（read_round_trip）と、
ふつうの保存の名前空間に、あるはずのものだけがあることを見る所（check_kept_saves）を見る。
合っている場合だけでなく、合わない場合（違う値、違う形式バージョン、壊れた封筒、ファイルが無い）が、どれも落ちること。
定義データ（結果の data の確かめ、試験用データを重ねて回す口 --pack）は、道具が使う関数（tools/data_reference.py）を、
道具 run の使い方で見る。数え方と確かめの1つずつは tests/test_data_reference.py。
名指しした筋書き（--scenario）は、一緒に使えない引数、無い名、アプリへ渡す物を、アプリを回す手前で止めて見る。
回の終わりの、画面の状態の値（end_checks。世界で終わる回と、リプレイで終わる回）は、結果の値を1つずつ替えて、それぞれの名で落ちること。
"""
import dataclasses
import json

import pytest

import fingerprint
import flow_scenarios
import run as run_tool
from cp_app.storage_file import FileBackend
from cp_core import profile, storage
from cp_core.storage import SaveStore

MAIN_FILE = "main.settings.sav"  # ふつうの保存の、設定のファイルの名


VERSIONS = {profile.Settings: 2, profile.ControlSettings: 1}  # 値の型 → いまの形式バージョン（変えたら、ここも直す）


def blob_of(value, version: int | None = None) -> bytes:
    """保存する値の、封筒つきの形。version を渡さなければ、その型の、いまの形式バージョン。"""
    return storage.wrap(profile.encode(value), VERSIONS[type(value)] if version is None else version)


# 保存の往復が残すファイルの名 → 中身。
ROUND_TRIP = {"selfcheck.settings.sav": blob_of(profile.SELFCHECK_SETTINGS), "selfcheck.controls.sav": blob_of(profile.SELFCHECK_CONTROLS)}
SETTINGS_FILE, CONTROLS_FILE = ROUND_TRIP
EACH_FILE = pytest.mark.parametrize("name", list(ROUND_TRIP))
SAMPLES = {SETTINGS_FILE: profile.SELFCHECK_SETTINGS, CONTROLS_FILE: profile.SELFCHECK_CONTROLS}


def saves_with(tmp_path, files: dict):
    """置き場を作って、ファイルを、バイト列のまま置く（None のものは、置かない）。返すのは、置き場。"""
    saves = tmp_path / "saves"
    saves.mkdir(parents=True)
    for name, blob in files.items():
        if blob is not None:
            (saves / name).write_bytes(blob)
    return saves


# --- 保存の往復が残したファイルを読む ---
def test_run_tool_reads_the_files_that_the_round_trip_of_the_app_leaves(tmp_path):
    # アプリと同じ道（ファイルの保存先で、保存の往復を回す）で書かせたファイルを、道具が読める。ファイルの名も、ここで合う。
    saves = tmp_path / "saves"
    assert profile.selfcheck(FileBackend(saves)) == (True, "")
    assert {path.name: path.read_bytes() for path in saves.iterdir()} == ROUND_TRIP
    assert run_tool.read_round_trip(saves) == (True, "")
    assert run_tool.check_kept_saves(saves, None, {}) == run_tool.check_kept_saves(saves, "extreme", {}) == (True, "")


@pytest.mark.parametrize(
    "name, value",
    [
        (SETTINGS_FILE, profile.Settings()),  # 既定値（往復の終わりに、既定値で書き直した形）
        (SETTINGS_FILE, dataclasses.replace(profile.SELFCHECK_SETTINGS, race_serial=profile.SELFCHECK_SETTINGS.race_serial + 1)),  # 1項目だけ違う
        (SETTINGS_FILE, dataclasses.replace(profile.SELFCHECK_SETTINGS, assist=not profile.SELFCHECK_SETTINGS.assist)),
        (CONTROLS_FILE, run_tool.input_reference.nothing_saved().controls),
        (CONTROLS_FILE, dataclasses.replace(profile.SELFCHECK_CONTROLS, pedals="button")),
        (CONTROLS_FILE, dataclasses.replace(  # アナログの組とデジタルの組の、取り違え
            profile.SELFCHECK_CONTROLS, analog_levels=profile.SELFCHECK_CONTROLS.digital_levels, digital_levels=profile.SELFCHECK_CONTROLS.analog_levels,
        )),
        (CONTROLS_FILE, profile.SELFCHECK_SETTINGS),  # 設定の値が、操作設定のファイルに入っている
    ],
)
def test_run_tool_saved_file_with_another_value_fails(tmp_path, name, value):
    # 封筒は読める。本体が、往復の見本と違う。「封筒が読めれば合格」にしない。もう片方のファイルが合っていても、落ちる。
    ok, message = run_tool.read_round_trip(saves_with(tmp_path, {**ROUND_TRIP, name: blob_of(value)}))
    assert ok is False and "往復の見本と違う" in message and name in message


@EACH_FILE
@pytest.mark.parametrize("version", [3, 8, storage.VERSION_MAX])
def test_run_tool_saved_file_with_another_format_version_fails(tmp_path, name, version):
    # 本体は往復の見本と同じ。形式バージョンだけが違う。
    ok, message = run_tool.read_round_trip(saves_with(tmp_path, {**ROUND_TRIP, name: blob_of(SAMPLES[name], version)}))
    assert ok is False and "往復の見本と違う" in message and f"形式バージョン {version}" in message and name in message


@EACH_FILE
@pytest.mark.parametrize(
    "damage",
    [
        lambda blob: blob[:-1],  # 最後の1バイトが欠けた
        lambda blob: bytes([blob[0] ^ 1]) + blob[1:],  # 印の1ビットが違う
        lambda blob: blob[:-1] + bytes([blob[-1] ^ 0x80]),  # チェックサムの1ビットが違う
        lambda blob: blob + b"\x00",  # 1バイト長い
        lambda blob: b"",
        lambda blob: b"not an envelope",
        lambda blob: storage.unwrap(blob)[1],  # 封筒の無い、本体だけ
    ],
    ids=["cut", "magic", "checksum", "longer", "empty", "text", "payload"],
)
def test_run_tool_saved_file_with_a_damaged_envelope_fails(tmp_path, name, damage):
    ok, message = run_tool.read_round_trip(saves_with(tmp_path, {**ROUND_TRIP, name: damage(ROUND_TRIP[name])}))
    assert ok is False and "封筒が読めない" in message and name in message


@EACH_FILE
def test_run_tool_missing_saved_file_fails(tmp_path, name):
    # 往復の見本と同じ値が、別の名（名前空間 main、一時ファイル、退避の鍵）にあっても、読まない。
    key = name.split(".")[1]
    for index, other in enumerate((f"main.{key}.sav", f"selfcheck.{key}.tmp", f"selfcheck.{key}.bad.sav", f"selfcheck.{key}")):
        ok, message = run_tool.read_round_trip(saves_with(tmp_path / f"other_{index}", {**ROUND_TRIP, name: None, other: ROUND_TRIP[name]}))
        assert ok is False and "読めない" in message and name in message, other
    # ファイルの名の所に、ディレクトリがある。
    folder = saves_with(tmp_path / "folder", {**ROUND_TRIP, name: None})
    (folder / name).mkdir()
    assert run_tool.read_round_trip(folder)[0] is False


def test_run_tool_no_saved_file_at_all_fails(tmp_path):
    ok, message = run_tool.read_round_trip(tmp_path / "no_such_saves")  # 置き場が無い（アプリが、1度も書いていない）
    assert ok is False and "読めない" in message and SETTINGS_FILE in message
    assert run_tool.read_round_trip(saves_with(tmp_path, {}))[0] is False  # 置き場はあるが、空


# --- ふつうの保存の名前空間 ---
def test_run_tool_files_of_a_namespace_are_listed_in_order(tmp_path):
    names = ("main.settings.sav", "main.settings.bad.sav", "main.controls.sav", "mainline.settings.sav", "selfcheck.main.sav", "pack_a.settings.sav", "pack_ab.settings.sav")
    saves = saves_with(tmp_path, dict.fromkeys(names, b"x"))
    # その名前空間のものだけ（名の頭が「main.」）。中身は見ない。
    assert run_tool.namespace_files(saves, "main") == ["main.controls.sav", "main.settings.bad.sav", "main.settings.sav"]
    assert run_tool.namespace_files(saves, "pack_a") == ["pack_a.settings.sav"] and run_tool.namespace_files(tmp_path / "no_such_saves", "main") == []


def test_run_tool_a_run_that_decides_nothing_leaves_no_ordinary_save(tmp_path):
    # 起動時に書いた、保存の往復を名前空間 main で回した（アプリの申告は「通った」になる）。道具は、ファイルで見分ける。
    saves = tmp_path / "saves"
    SaveStore(FileBackend(saves)).put("settings", profile.encode(profile.SELFCHECK_SETTINGS), 2)
    ok, message = run_tool.check_kept_saves(saves, None, {})
    assert ok is False and MAIN_FILE in message
    assert run_tool.read_round_trip(saves)[0] is False  # 名前空間 selfcheck のファイルは、できていない
    # 試験用データを重ねた回は、main にも、pack_<名> にも、あってはいけない。
    assert run_tool.check_kept_saves(saves, "extreme", {})[0] is False
    assert run_tool.check_kept_saves(saves_with(tmp_path / "pack", {"pack_extreme.settings.sav": b"x"}), "extreme", {})[0] is False


DRIVE_SAVED, MENU_SAVED = (flow_scenarios.scenario_named(name).saved for name in ("flow_drive", "flow_menu"))
CHOSEN = profile.Settings(transmission="MT", assist=False)  # flow_drive の終わりに、書かれているはずの設定


def test_run_tool_the_scenarios_hold_what_they_leave_in_the_ordinary_save():
    # 数と字で持つ。flow_drive は、選択の画面で、既定と違う値を決定した設定だけ。flow_menu は、操作設定を閉じた時の、音量と視点（設定）と、段階（操作設定）。
    assert DRIVE_SAVED == {"settings": (2, {"sfx_volume": 8, "bgm_volume": 8, "transmission": "MT", "assist": False, "view": "chase", "race_serial": 0, "drift_camera": True})}
    # flow_replay は、選択の画面で決定した、アシストのOFFだけ（リプレイのカメラは、保存しない）。
    assert flow_scenarios.scenario_named("flow_replay").saved == {"settings": (2, {**DRIVE_SAVED["settings"][1], "transmission": "AT"})}
    assert MENU_SAVED == {
        "settings": (2, {"sfx_volume": 7, "bgm_volume": 8, "transmission": "AT", "assist": True, "view": "bumper", "race_serial": 0, "drift_camera": True}),
        "controls": (1, {"analog_levels": [3, 3, 3, 3, 3, 2, 3, 3], "digital_levels": [4, 3, 4, 3, 3, 3, 3, 3], "pedals": "trigger"}),
    }


def test_run_tool_the_kept_saves_of_two_keys_are_both_compared(tmp_path):
    settings = profile.Settings(sfx_volume=7, view="bumper")
    controls = profile.ControlSettings(analog_levels=(3, 3, 3, 3, 3, 2, 3, 3), digital_levels=(4, 3, 4, 3, 3, 3, 3, 3), pedals="trigger")
    right = {"main.settings.sav": blob_of(settings), "main.controls.sav": blob_of(controls)}
    cases = {
        "right": (right, True), "no_controls": ({"main.settings.sav": blob_of(settings)}, False), "no_settings": ({"main.controls.sav": blob_of(controls)}, False),
        "other_level": ({**right, "main.controls.sav": blob_of(dataclasses.replace(controls, analog_levels=controls.digital_levels))}, False),
        "other_volume": ({**right, "main.settings.sav": blob_of(profile.Settings(view="bumper"))}, False),
    }
    for case, (files, want) in cases.items():
        ok, message = run_tool.check_kept_saves(saves_with(tmp_path / case, {**ROUND_TRIP, **files}), None, MENU_SAVED)
        assert ok is want and bool(message) is not want, (case, message)


@pytest.mark.parametrize("pack, namespace", [(None, "main"), ("extreme", "pack_extreme")])
def test_run_tool_the_kept_save_is_opened_and_compared(tmp_path, pack, namespace):
    name = f"{namespace}.settings.sav"
    cases = {
        "right": ({name: blob_of(CHOSEN)}, True),
        "nothing": ({}, False),  # 保存しない
        "other_value": ({name: blob_of(profile.Settings(transmission="MT"))}, False),
        "defaults": ({name: blob_of(profile.Settings())}, False),
        "other_version": ({name: blob_of(CHOSEN, 1)}, False), "newer_version": ({name: blob_of(CHOSEN, 3)}, False),
        "damaged": ({name: blob_of(CHOSEN)[:-1]}, False),
        "one_for_true": ({name: storage.wrap(profile.encode(CHOSEN).replace(b"false", b"0"), 2)}, False),
        "not_json": ({name: storage.wrap(b"\xff{", 2)}, False),
        "controls_too": ({name: blob_of(CHOSEN), f"{namespace}.controls.sav": ROUND_TRIP[CONTROLS_FILE]}, False),  # 替えていない鍵まで書いた
        "set_aside": ({name: blob_of(CHOSEN), f"{namespace}.settings.bad.sav": b"x"}, False),
    }
    for index, (case, (files, want)) in enumerate(cases.items()):
        ok, message = run_tool.check_kept_saves(saves_with(tmp_path / str(index), {**ROUND_TRIP, **files}), pack, DRIVE_SAVED)
        assert ok is want and bool(message) is not want, case
    # 名前空間を取り違えた（重ねたのに main へ、重ねていないのに pack_ へ）。
    other = "main.settings.sav" if pack else "pack_extreme.settings.sav"
    assert run_tool.check_kept_saves(saves_with(tmp_path / "other", {other: blob_of(CHOSEN)}), pack, DRIVE_SAVED)[0] is False
    if pack:
        both = {other: blob_of(CHOSEN), name: blob_of(CHOSEN)}
        assert run_tool.check_kept_saves(saves_with(tmp_path / "both", both), pack, DRIVE_SAVED)[0] is False


# --- 定義データと、試験用データを重ねて回す口（--pack） ---
def test_run_tool_passes_the_pack_by_the_variable_the_app_reads_and_counts_by_itself():
    # 道具は、アプリが読む環境変数の名で、試験用データの名を渡す。外から入った値は、子プロセスへ渡さない。
    import _common

    assert run_tool.data_files.PACK_ENV == "CP_DATA_PACK"
    assert run_tool.data_files.PACK_ENV.startswith(_common.APP_ENV_PREFIXES)
    # 結果の data と照らす件数は、道具が、定義データのファイルを自分で読んで数える（数え方のテストは tests/test_data_reference.py）。
    assert run_tool.data_reference.expected_tables() == ({"cars": 4, "tracks": 2, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1}, "")
    assert run_tool.data_reference.expected_tables("extreme") == ({"cars": 5, "tracks": 3, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1}, "")


def test_run_tool_result_data_of_a_plain_run_and_of_a_pack_run():
    checks = run_tool.data_reference.data_checks
    plain = {"data": {"tables": {"cars": 1, "tracks": 1}, "warnings": 0, "pack": None, "namespace": "main"}}
    packed = {"data": {"tables": {"cars": 2, "tracks": 2}, "warnings": 0, "pack": "extreme", "namespace": "pack_extreme"}}
    assert [name for name, ok, _ in checks(plain, {"cars": 1, "tracks": 1}, None) if not ok] == []
    assert [name for name, ok, _ in checks(packed, {"cars": 2, "tracks": 2}, "extreme") if not ok] == []
    # 試験用データを渡したのに、重ねていない結果（重ねる口を読まない）。
    assert [name for name, ok, _ in checks(plain, {"cars": 2, "tracks": 2}, "extreme") if not ok] == ["data_tables", "data_pack", "data_namespace"]
    # 重ねたのに、設定を読む保存の口の名前空間が main のまま。
    packed["data"]["namespace"] = storage.DEFAULT_NAMESPACE
    assert [name for name, ok, _ in checks(packed, {"cars": 2, "tracks": 2}, "extreme") if not ok] == ["data_namespace"]


def test_run_tool_pack_that_is_missing_or_empty_is_found_before_the_app_runs(tmp_path):
    # --pack の名に当たる置き場が無い、置き場にファイルが1つも無い、は回り切れない（2）。アプリを回す前に見る。
    reason = run_tool.data_reference.pack_or_reason
    assert reason("extreme") == ""
    assert reason("no_such_pack_zz") and reason("Bad Name")
    (tmp_path / "empty").mkdir()
    assert reason("empty", tmp_path) and reason("nosuch", tmp_path)


# --- 3Dの絵の判定（結果の scene）。判定の関数は tools/scene_reference.py。数え方と確かめの1つずつは tests/test_scene_reference.py ---
BUDGETS = run_tool.load_budgets()
PALETTE = run_tool.scene_reference.expected_palette()[0]
# 実物のアプリの、既定の run（道具の台本。120 tick）の値。
SCENE = {
    "view": "chase", "sky": 24555, "track": 43218, "car": 4793, "paints": {"red": 1461, "yellow": 0, "silver": 0, "blue": 0},
    "ink_inside": 23380, "ink_outside": 0, "stale": 0, "stale_ticks": 1,
    "probes": {
        "pillar_left": {"pixels": 229, "x10": 1138}, "pillar_right": {"pixels": 211, "x10": 2052},
        "mark_right": {"pixels": 292, "x10": 2111}, "mark_nose": {"pixels": 132, "x10": 1595},
    },
    "palette": list(PALETTE), "digest": 3335000676,
}


def scene_failed(scene, pack=None, car_id="kazane", driver="flip") -> list:
    return [name for name, (ok, _) in run_tool.scene_checks_of({"scene": scene}, BUDGETS, car_id, driver, pack).items() if not ok]


def test_run_tool_scene_checks_are_those_of_the_scene_reference_in_their_order():
    checks = run_tool.scene_checks_of({"scene": SCENE}, BUDGETS, "kazane", "flip")
    assert list(checks) == ["view", "backdrop", "scene3d", "mirror", "palette", "scene_same", "back_ink", "back_live", "car_paint"] == list(run_tool.scene_reference.SCENE_CHECKS)
    assert scene_failed(SCENE) == []
    assert all(type(message) is str and message for _, message in checks.values())
    # まだ無い確かめの一覧から、scene3d と mirror は、外れた。
    assert run_tool.NOT_YET == ()
    assert run_tool.scene_reference.missing_budgets(BUDGETS) == []


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"view": "bumper"}, ["view"]),  # アプリの視点は、後方追従（道具の側が、いつも、そう決めている）
        ({"sky": 960}, ["backdrop"]),  # 背景を写さない（画面の上の3行だけが、空の色）
        ({"track": 0}, ["scene3d"]),  # コースを描かない。車だけの絵
        ({"car": 0}, ["scene3d"]),  # 車を描かない
        ({"probes": {**SCENE["probes"], "pillar_left": {"pixels": 229, "x10": 2052}, "pillar_right": {"pixels": 211, "x10": 1138}}}, ["mirror"]),  # 鏡写し
        ({"probes": {name: {"pixels": 0, "x10": 0} for name in SCENE["probes"]}}, ["mirror"]),  # 頂点の順の取り違え（片面の板が、写らない）
        ({"palette": list(range(32))}, ["palette"]),  # パレットを当てていない
        ({"ink_outside": 61234}, ["scene_same"]),  # ふだんの実描画が、3Dを描いていない
        ({"ink_inside": 0}, ["back_ink"]),  # 2Dの描画命令を、実行していない
        ({"stale": None, "stale_ticks": None}, ["back_live"]),  # 周期の中の実描画が、1度も描いていない
        ({"stale_ticks": 119}, ["back_live"]),  # 最初の1回だけ描いた。絵は、覚えた値のとおり（車が動かない回でも、拾う）
        ({"stale": 1}, ["back_live"]),  # 覚えた値と、1画素でも違う絵
        ({"paints": {"red": 0, "yellow": 1328, "silver": 0, "blue": 0}}, ["car_paint"]),  # 別の車を見せている
    ],
)
def test_run_tool_each_broken_picture_fails_under_its_own_name(changes, names):
    assert scene_failed({**SCENE, **changes}) == names


def test_run_tool_result_without_the_left_back_buffer_fails_the_live_check():
    # 残っていた裏画面を見ていない結果（stale か stale_ticks が無い）。見ずに通さない。
    for name in ("stale", "stale_ticks"):
        assert scene_failed({key: value for key, value in SCENE.items() if key != name}) == ["back_live"]


def test_run_tool_the_left_back_buffer_may_be_two_updates_old_in_the_fast_loop_and_a_little_older_in_real_time():
    # 速い経路は、間引きの決まりから、多くて2回前。本番と同じ経路は、環境の抜けがあるので、道具の値まで。
    high = BUDGETS["scene_stale_max_ticks"]
    assert [scene_failed({**SCENE, "stale_ticks": ticks}) for ticks in (0, 1, 2, 3, high)] == [[], [], [], ["back_live"], ["back_live"]] and high > 3
    assert [scene_failed({**SCENE, "stale_ticks": ticks}, driver="run") for ticks in (1, 3, high, high + 1)] == [[], [], [], ["back_live"]]


def test_run_tool_the_paint_is_that_of_the_car_the_tool_asked_for():
    silver = {**SCENE, "paints": {"red": 0, "yellow": 0, "silver": 2055, "blue": 0}}
    assert scene_failed(silver, car_id="shirogane") == [] and scene_failed(silver) == ["car_paint"] and scene_failed(SCENE, car_id="shirogane") == ["car_paint"]
    assert scene_failed(SCENE, car_id="no_such_car") == ["car_paint"]


def test_run_tool_result_without_a_scene_fails_every_scene_check():
    for data in ({}, {"scene": None}, {"scene": []}, {"back_ink": 4321}):  # 3Dの絵の無い画面で終わった回（null）と、古い形の結果（back_ink が、結果の頭にある）
        assert [name for name, (ok, _) in run_tool.scene_checks_of(data, BUDGETS, "kazane", "flip").items() if not ok] == list(run_tool.scene_reference.SCENE_CHECKS)


def test_run_tool_palette_of_a_pack_run_is_read_with_the_pack_overlaid():
    # 試験用データ（extreme）は、パレットを持たない。重ねた回でも、出荷するデータの32色と照らす。無い名の試験用データでも、同じ。
    assert run_tool.scene_reference.expected_palette(pack="extreme") == (PALETTE, "")
    assert scene_failed(SCENE, "extreme") == []


# --- 名指しした筋書き（--scenario） ---
class AppStarted(Exception):
    """アプリを回す所まで来た。"""


@pytest.fixture
def run_main(monkeypatch, tmp_path):
    """引数を渡して、道具を回す。アプリは回さず、渡すはずの環境を持って止まる。置き場は tmp_path。"""
    def stop(command, timeout, env, cwd):
        raise AppStarted(env)

    def call(*words):
        monkeypatch.setattr(run_tool.sys, "argv", ["run.py", *words])
        return run_tool.main()

    monkeypatch.setattr(run_tool, "run", stop)
    monkeypatch.setattr(run_tool, "OUT", tmp_path)
    return call


@pytest.mark.parametrize(
    "words",
    [("--ticks", "900"), ("--script", "tools/input_script_smoke.json"), ("--no-script",), ("--car", "kazane"), ("--track", "test_loop"), ("--app-default",), ("--realtime",)],
)
def test_run_tool_scenario_is_not_mixed_with_values_given_by_hand(run_main, capsys, words):
    with pytest.raises(SystemExit) as stopped:
        run_main("--scenario", "drive_900", *words)
    assert stopped.value.code == 2 and f"cannot be used with {words[0]}" in capsys.readouterr().err


# --- タイトルから始める回（--app-default） ---
@pytest.mark.parametrize("words", [(), ("--realtime",), ("--pack", "extreme")])
def test_run_tool_app_default_plays_the_menu_script_and_passes_no_start(run_main, words):
    with pytest.raises(AppStarted) as started:
        run_main("--app-default", *words)
    env = started.value.args[0]
    assert env["CP_SMOKE_SCRIPT"] == str(run_tool.input_reference.MENU_SCRIPT) and "CP_SMOKE_START" not in env


@pytest.mark.parametrize("words", [("--script", "tools/input_script_smoke.json"), ("--no-script",), ("--car", "kazane"), ("--track", "akane_short")])
def test_run_tool_app_default_is_not_mixed_with_a_script_or_a_start_given_by_hand(run_main, capsys, words):
    with pytest.raises(SystemExit) as stopped:
        run_main("--app-default", *words)
    assert stopped.value.code == 2 and f"cannot be used with {'--script' if 'script' in words[0] else '--car'}" in capsys.readouterr().err


# --- 回の終わりの、画面の状態の値（end_checks）。世界で終わる回と、リプレイで終わる回 ---
START = run_tool.input_reference.tool_start()
RACE_SIM = {"tick": 120, "shifts": 1, "car": START.car}
REPLAY = {
    "car": "tsubame", "track": "akane_short", "count": 161, "content_crc": 7, "pos": 1679, "end": 1920, "speed": 4, "paused": True, "camera": "bumper", "hud": True,
    "x_mm": 107310, "z_mm": -871, "rolled_mm": 113586,
}
WANT_RACE = run_tool.End("race", 14, 120, 0, RACE_SIM, START)
WANT_REPLAY = run_tool.End("replay", 759, None, None, None, None, REPLAY, {"count": 161, "pos": 1679}, 534)
ENDED_RACE = {
    "screen": "race", "held_ticks": 14, "sim": RACE_SIM, "start": START.as_value(), "recoveries": 0, "replay": None, "replay_ticks": 0,
    "scene_stats": {"car": START.car, "track": START.track},
}
ENDED_REPLAY = {
    "screen": "replay", "held_ticks": 759, "sim": None, "start": None, "recoveries": None, "replay": REPLAY, "replay_ticks": 534,
    "scene_stats": {"car": "tsubame", "track": "akane_short"},
}


def end_failed(data, want) -> list:
    return [name for name, (ok, _) in run_tool.end_checks(data, want).items() if not ok]


def without(data: dict, name: str) -> dict:
    return {key: value for key, value in data.items() if key != name}


def test_run_tool_a_run_ends_in_the_race_or_in_the_replay():
    assert end_failed(ENDED_RACE, WANT_RACE) == [] and end_failed(ENDED_REPLAY, WANT_REPLAY) == []
    names = ["screen", "held_ticks", "sim_tick", "recoveries", "scene_ids", "sim", "sim_ids", "replay", "replay_ticks"]
    assert list(run_tool.end_checks(ENDED_REPLAY, WANT_REPLAY)) == list(run_tool.end_checks({}, WANT_RACE)) == names
    # 終わり方を取り違えた回は、どちらの向きでも、落ちる。
    assert end_failed(ENDED_RACE, WANT_REPLAY) == names and end_failed(ENDED_REPLAY, WANT_RACE) == names
    assert end_failed({}, WANT_REPLAY) == [name for name in names if name != "sim_tick"]  # 鍵の無い結果は、null と同じに見ない


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"screen": "result"}, ["screen"]), ({"screen": "replay_menu"}, ["screen"]), ({"held_ticks": 758}, ["held_ticks"]), ({"held_ticks": 759.0}, ["held_ticks"]),
        ({"sim": RACE_SIM}, ["sim_tick", "sim"]), ({"start": START.as_value()}, ["sim_ids"]), ({"recoveries": 0}, ["recoveries"]),  # 世界が残っている
        ({"replay": None}, ["scene_ids", "replay"]), ({"replay_ticks": 535}, ["replay_ticks"]), ({"replay_ticks": 0}, ["replay_ticks"]), ({"replay_ticks": None}, ["replay_ticks"]),
        ({"scene_stats": {"car": "kazane", "track": "akane_short"}}, ["scene_ids"]),  # 前の世界の車を見せている
        ({"scene_stats": {"car": "tsubame", "track": "test_loop"}}, ["scene_ids"]),
    ],
)
def test_run_tool_a_replay_ending_each_deviation_fails_under_its_own_name(changes, names):
    assert end_failed({**ENDED_REPLAY, **changes}, WANT_REPLAY) == names


@pytest.mark.parametrize(
    "name, value",
    [
        ("count", 160), ("content_crc", 8), ("pos", 1675), ("end", 1908), ("speed", 8), ("paused", False), ("paused", 1), ("camera", "chase"), ("hud", False), ("x_mm", 107311),
        ("z_mm", -871.0), ("rolled_mm", 0),
    ],
)
def test_run_tool_every_value_of_the_open_replay_is_compared(name, value):
    ended = {**ENDED_REPLAY, "replay": {**REPLAY, name: value}}
    ok, message = run_tool.end_checks(ended, WANT_REPLAY)["replay"]
    assert end_failed(ended, WANT_REPLAY) == ["replay"] and not ok and f"参照とは ['{name}']" in message
    assert end_failed({**ENDED_REPLAY, "replay": without(REPLAY, name)}, WANT_REPLAY) == ["replay"]
    assert end_failed({**ENDED_REPLAY, "replay": {**REPLAY, "more": 1}}, WANT_REPLAY) == ["replay"]


def test_run_tool_the_numbers_of_the_scenario_are_compared_beside_the_reference():
    # 参照も、アプリと同じ録る係と再生で作る。どちらも同じに誤ったとき（回分の数が違う、など）に、筋書きの数で落ちる。
    shifted = {**REPLAY, "count": 321, "pos": 1000}
    both = dataclasses.replace(WANT_REPLAY, replay=shifted)
    assert end_failed({**ENDED_REPLAY, "replay": shifted}, both) == ["replay"]
    assert end_failed({**ENDED_REPLAY, "replay": shifted}, dataclasses.replace(both, replay_numbers={})) == []
    # 車の値を合わせた後も、この形になる。どの数を直すかが、文で分かる。
    assert "参照とは []、数とは ['count', 'pos']" in run_tool.end_checks({**ENDED_REPLAY, "replay": shifted}, both)["replay"][1]


@pytest.mark.parametrize(
    "changes, names",
    [
        ({"screen": "pause"}, ["screen"]), ({"held_ticks": 15}, ["held_ticks"]), ({"recoveries": 1}, ["recoveries"]), ({"recoveries": False}, ["recoveries"]),
        ({"sim": {**RACE_SIM, "tick": 119}}, ["sim_tick", "sim"]), ({"sim": {**RACE_SIM, "shifts": 2}}, ["sim"]), ({"sim": None}, ["sim_tick", "sim"]),
        ({"start": None}, ["scene_ids", "sim_ids"]), ({"replay": REPLAY}, ["replay"]), ({"replay_ticks": 1}, ["replay_ticks"]),  # 走行の回に、再生の音が混ざる
    ],
)
def test_run_tool_a_race_ending_each_deviation_fails_under_its_own_name(changes, names):
    assert end_failed({**ENDED_RACE, **changes}, WANT_RACE) == names


def test_run_tool_results_of_the_time_before_the_replay_do_not_pass():
    for name in ("replay", "replay_ticks"):  # 古い形の結果
        assert end_failed(without(ENDED_RACE, name), WANT_RACE) == [name]


def test_run_tool_shows_the_open_replay_in_the_last_line():
    assert run_tool.replay_words(ENDED_REPLAY) == "replay=161/1679/534" and run_tool.replay_words(ENDED_RACE) == "replay=none"
    for strange in ({}, {"replay": 5}, {"replay": []}):
        assert run_tool.replay_words(strange) == "replay=none"


# --- 画面を進める筋書き（--scenario flow_drive、flow_replay、flow_menu） ---
@pytest.mark.parametrize("pack", [(), ("--pack", "extreme")])
@pytest.mark.parametrize("name", [scenario.name for scenario in flow_scenarios.SCENARIOS])
def test_run_tool_flow_scenario_starts_at_the_title_with_its_own_script(run_main, name, pack):
    # 開始の指定は、渡さない（アプリは、タイトルで始まる）。台本は、筋書きのファイル。回すtick数は、台本の合計。
    scenario = flow_scenarios.scenario_named(name)
    with pytest.raises(AppStarted) as started:
        run_main("--scenario", name, *pack)
    env = started.value.args[0]
    assert env["CP_SMOKE_SCRIPT"] == str(scenario.script) and "CP_SMOKE_START" not in env
    assert env["CP_SMOKE_TICKS"] == str(run_tool.input_reference.load_script(scenario.script)[1].total_ticks)


def test_run_tool_flow_scenario_is_not_mixed_with_values_given_by_hand(run_main, capsys):
    for words in (("--ticks", "900"), ("--app-default",), ("--car", "shirogane")):
        with pytest.raises(SystemExit) as stopped:
            run_main("--scenario", "flow_drive", *words)
        assert stopped.value.code == 2 and f"cannot be used with {words[0]}" in capsys.readouterr().err


def test_run_tool_scene_is_judged_from_the_view_the_scenario_ends_in():
    bumper = {**SCENE, "view": "bumper", "car": 0, "paints": dict.fromkeys(SCENE["paints"], 0), "probes": {**SCENE["probes"], "mark_right": {"pixels": 0, "x10": 0}}}
    seen = {view: [name for name, (ok, _) in run_tool.scene_checks_of({"scene": bumper}, BUDGETS, "kazane", "flip", view=view).items() if not ok] for view in ("bumper", "chase")}
    assert seen["bumper"] == [] and "view" in seen["chase"] and "car_paint" in seen["chase"]


def test_run_tool_scenario_that_does_not_exist_is_incomplete(run_main, capsys):
    assert run_main("--scenario", "drive") == 2
    assert "scenario_wanted=drive reason=no_such_scenario" in capsys.readouterr().out


@pytest.mark.parametrize("pack", [(), ("--pack", "extreme")])
def test_run_tool_scenario_hands_its_own_script_ticks_and_start_to_the_app(run_main, tmp_path, pack):
    # 台本は、道具が、置き場を作り直した後に書く。前の回の物は、残らない。
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "old.json").write_text("{}", encoding="utf-8")
    scenario = fingerprint.scenario_named("akane_2400")
    with pytest.raises(AppStarted) as started:
        run_main("--scenario", scenario.name, *pack)
    env = started.value.args[0]
    written = tmp_path / "run" / run_tool.SCRIPT_FILE
    assert [path.name for path in (tmp_path / "run").iterdir()] == [written.name]
    assert env["CP_SMOKE_SCRIPT"] == str(written) and env["CP_SMOKE_TICKS"] == str(scenario.ticks)
    assert json.loads(written.read_text(encoding="utf-8")) == fingerprint.script_of(scenario)[0]
    assert json.loads(env["CP_SMOKE_START"]) == scenario.start.as_value()


def test_run_tool_files_of_a_missing_or_empty_directory_are_none(tmp_path):
    assert run_tool.namespace_files(tmp_path / "no_such_saves", "main") == []
    assert run_tool.namespace_files(tmp_path, "main") == []
    not_a_directory = tmp_path / "file"
    not_a_directory.write_bytes(b"x")
    assert run_tool.namespace_files(not_a_directory, "main") == []
