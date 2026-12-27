"""全体の検証の道具（tools/verify.py）のテスト。ファイルから分野を引く所、回す手順の決め方、落ちた手順の数え方、
変更したファイルをgitから読む所。

道具を実際に順に回すこと（1本落ちると verify が1になること）は、道具 selftest-break が見る。
gitを使うテストは、一時のリポジトリ（tmp_path）の中だけで回す。ネットワークは使わない。
"""
import ast
import os
import re
import subprocess

import pytest

import flow_scenarios
import input_reference
import verify
from conftest import ROOT

VEHICLE = "車両"
TRACK = "コース"
INPUT = "操作補正と入力"
RENDER = "描画"
FLOW = "カメラと画面の状態"
REPLAY = "リプレイ"
UI = "画面（2D）"
AUDIO = "音"
WEB = "ブラウザ連携"
LOOP = "メインループと世界の状態"
RECORDS = "件数の下限とふるまいの写し"
TOOLS_AREA = "検証の道具と検査の決まり"
FULL_STEPS = [
    "check", "test", "selftest-plants", "fingerprint", "screen-check", "run", "run-default", "run-realtime", "run-pack", "run-drive", "run-akane", "run-wall",
    "run-flow-drive", "run-flow-replay", "run-flow-menu", "drive", "audio", "tour", "export", "web-smoke",
]
UI_WORDS = "canvas or screens or ui_check or fixtures or tour or digits"
FLOW_WORDS = "camera or flow or views or replay_screen or shown or options or fixtures or screens or fingerprint"
RENDER_WORDS = (
    "palette or mesh or car_shape or scenery or camera or render or shown or replay_picture or canvas or screens or ui_check or fixtures or tour or digits"
)
INPUT_WORDS = "input_frame or input_script or input_pyxel or input_trace or controls or control_scenes or options or profile or setup"
VEHICLE_WORDS = "vehicle or sim or fingerprint or control_scenes or setup"
SETUP, SETUP_WORDS = "セッティングの対応", "setup or sim or fingerprint or options or datadefs or data_files"
TRACK_WORDS = "track or scenery or ideal_line or sim or fingerprint or datadefs or data_files"
RACE, RACE_WORDS = "レース進行", "test_race or sim or fingerprint"
WEB_WORDS = "web_bridge or input_web or input_touch or storage or profile"
# どの分野にも当たらない見本。設計のモジュールの表に出てこない名前にする（本物のファイルと重ならないように）。
NO_AREA_CODE = "clipping_point/cp_core/zz_no_area.py"
NO_AREA_TEST = "tests/test_zz_no_area.py"
# 一時のリポジトリでgitを回すときの環境。この環境のgitの設定（署名、フックなど）を読ませない。
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "tester@example.com",
    "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "tester@example.com",
}


def names_of(path):
    return [area.name for area in verify.areas_of(path)]


def area(name):
    return next(a for a in verify.AREAS if a.name == name)


def step_names(plan):
    return [name for name, _ in plan]


# --- ファイルから分野を引く ---
def test_verify_watched_files_are_the_shipped_code_and_the_tests():
    # いまのリポジトリの全ファイルが分野に当たることは、ここでは見ない。見張るのは tools/check.py の areas の節。
    # ここで見ると、テストのファイルを足して確かめる selftest-break の件が、別の理由で落ちてしまう。
    files = verify.watched_files(ROOT)
    assert "clipping_point/main.py" in files and "tests/conftest.py" in files
    assert all(path.startswith(("clipping_point/", "tests/")) for path in files)
    assert not any("__pycache__" in path for path in files)


def test_verify_files_map_to_their_areas():
    assert names_of("clipping_point/cp_ui/canvas.py") == [UI]
    assert names_of("clipping_point/cp_app/canvas_pyxel.py") == [UI]
    assert names_of("tests/test_screens.py") == [UI]
    assert names_of("clipping_point/cp_app/web_bridge.py") == [WEB]
    assert names_of("tests/test_web_bridge.py") == [WEB]
    assert names_of("clipping_point/cp_core/sim.py") == [LOOP]
    assert names_of("clipping_point/cp_app/app.py") == [LOOP]
    assert names_of("tools/web/webrun.js") == [TOOLS_AREA]
    assert names_of("tests/snapshots/canon_digest.json") == [RECORDS]


def test_verify_screen_files_map_to_the_ui_area_and_the_checks_also_to_the_tools_area():
    # 描画命令の層、画面の組み立て、巡回の口は、画面（2D）。
    for path in (
        "clipping_point/cp_ui/canvas.py", "clipping_point/cp_ui/screens.py", "clipping_point/cp_app/canvas_pyxel.py",
        "clipping_point/cp_app/tour.py", "tests/test_canvas.py", "tests/test_screens.py", "tests/test_tour.py",
    ):
        assert names_of(path) == [UI], path
    # はみ出しの検査と見本データは、計画の表で selftest-break つきの分野（検査の決まり）でもある。
    for path in ("clipping_point/cp_ui/check.py", "clipping_point/cp_ui/fixtures.py", "tests/test_ui_check.py", "tests/test_fixtures.py"):
        assert names_of(path) == [UI, TOOLS_AREA], path
    assert area(TOOLS_AREA).selftest is True and area(UI).selftest is False
    # 道具の側（screen-check、tour と、その判定の関数のテスト）は、道具の分野。
    for path in ("tools/screen_check.py", "tools/tour.py", "tests/test_screen_tools.py"):
        assert names_of(path) == [TOOLS_AREA], path


def test_verify_flow_files_map_to_the_camera_and_screen_state_area():
    assert names_of("clipping_point/cp_core/flow.py") == [FLOW]
    assert names_of("tests/test_flow.py") == [FLOW]
    assert names_of("clipping_point/cp_core/views.py") == names_of("tests/test_views.py") == [FLOW]
    # カメラ（位置と向きの計算。段0 区切り10）も、計画の表の「カメラと画面の状態」。
    assert names_of("clipping_point/cp_core/camera.py") == [FLOW] and names_of("tests/test_camera.py") == [FLOW]
    # 計画の表の「カメラと画面の状態」：run、screen-check。アプリの既定で回す回（run-default。既定を作るのが flow.py のため）と、画面を進める筋書きの
    # 3つを足してある。
    plan, kind, not_yet = verify.plan_for([area(FLOW)], [], focused=True)
    assert kind == "focused"
    assert step_names(plan) == ["check", "test", "screen-check", "run", "run-default", "run-flow-drive", "run-flow-replay", "run-flow-menu"]
    # 計画の表に無い fixtures と screens（突き合わせのテスト）、options（既定の開始の指定のテスト）を足してある（理由は AREAS の行の注）。
    assert plan[1][1][-2:] == ["-k", FLOW_WORDS]
    assert not_yet == []


def test_verify_palette_mesh_and_car_shape_files_map_to_the_render_area():
    # 計画の表の「描画」：色の役割、メッシュ用の数値の型と面の向きの決まり、車の形、景観物、Pyxelの3Dに触れる所（3Dの場面）。
    for path in (
        "clipping_point/cp_core/palette.py", "clipping_point/cp_core/mesh.py", "clipping_point/cp_core/car_shape.py",
        "clipping_point/cp_core/scenery.py", "clipping_point/cp_app/render.py",
        "tests/test_palette.py", "tests/test_mesh.py", "tests/test_car_shape.py", "tests/test_scenery.py", "tests/test_render.py",
    ):
        assert names_of(path) == [RENDER], path
    # 計画の表の手順は run、tour、web-smoke。選んだ車、リプレイ、視点を、アプリを通して描く3つの回（画面を進める筋書き）を足してある。
    # テストの絞りは、画面（2D）の語に、描画とカメラのテストを足したもの。
    plan, kind, not_yet = verify.plan_for([area(RENDER)], [], focused=True)
    assert kind == "focused" and not_yet == []
    assert step_names(plan) == ["check", "test", "run", "run-flow-drive", "run-flow-replay", "run-flow-menu", "tour", "web-smoke"]
    assert plan[1][1][-2:] == ["-k", RENDER_WORDS]
    assert set(UI_WORDS.split(" or ")) <= set(RENDER_WORDS.split(" or "))
    assert area(RENDER).selftest is False
    # パレットとカメラの値（実物の定義データ）は、全部を回す分野。3Dの絵の判定の関数（道具）と、作る補助は、道具の分野。
    for path in ("clipping_point/data/palettes.json", "clipping_point/data/cameras.json"):
        assert names_of(path) == [LOOP], path
    for path in ("tools/scene_reference.py", "tests/test_scene_reference.py", "tools/claude/make_palette.py"):
        assert names_of(path) == [TOOLS_AREA], path
    # 並びは、計画の表の順。
    assert [a.name for a in verify.AREAS] == [VEHICLE, TRACK, INPUT, SETUP, RACE, RENDER, FLOW, REPLAY, UI, AUDIO, WEB, LOOP, RECORDS, TOOLS_AREA]


def test_verify_replay_files_map_to_the_replay_area():
    # 計画の表の「リプレイ」：テストの絞りは、リプレイ、保存、指紋。足す手順は run、web-smoke。録る係を持つ画面の状態と、結論を残す音の判定、
    # 再生の値を渡す車の見た目とHUD、車が走る回と、中央へ戻す、観返す、終える、始め直す回を、足してある。
    # リプレイの画面（中身、映すもの、走行の絵との比べ）と、その見本データを見る screen-check と tour も。
    for path in (
        "clipping_point/cp_core/replay.py", "clipping_point/cp_core/playback.py", "clipping_point/cp_core/replay_screen.py",
        "tests/test_replay.py", "tests/test_playback.py", "tests/test_replay_screen.py", "tests/test_replay_picture.py",
    ):
        assert names_of(path) == [REPLAY], path
    assert names_of("clipping_point/cp_core/shown.py") == names_of("tests/test_shown.py") == [RENDER, REPLAY]  # 走行の3Dの絵の値でもある
    plan, kind, not_yet = verify.plan_for([area(REPLAY)], [], focused=True)
    assert kind == "focused" and not_yet == [] and area(REPLAY).selftest is False
    assert step_names(plan) == [
        "check", "test", "screen-check", "run", "run-drive", "run-flow-drive", "run-flow-replay", "run-flow-menu", "tour", "web-smoke",
    ]
    assert plan[1][1][-2:] == [
        "-k", "replay or playback or shown or storage or fingerprint or audio_model or flow or car_shape or views or screens or fixtures",
    ]


def test_verify_audio_files_map_to_the_audio_area():
    # 計画の表の「音」：テストの絞りは、音、データ。足す手順は run、音の回帰、web-smoke。変速、接触、芝、ポーズを通る run の手順を、足してある。
    for path in ("clipping_point/cp_core/audio_model.py", "clipping_point/cp_app/audio.py", "tests/test_audio_model.py", "tests/test_audio.py"):
        assert names_of(path) == [AUDIO], path
    plan, kind, not_yet = verify.plan_for([area(AUDIO)], [], focused=True)
    assert kind == "focused" and not_yet == [] and "audio" not in verify.NOT_YET
    assert step_names(plan) == ["check", "test", "run", "run-drive", "run-akane", "run-wall", "run-flow-menu", "audio", "web-smoke"]
    assert plan[1][1][-2:] == ["-k", "audio or datadefs or data_files"] and area(AUDIO).selftest is False
    # 値（実物の定義データ）は、全部を回す分野。道具 audio、参照、差し込むスクリプトは、道具の分野。
    assert names_of("clipping_point/data/audio.json") == [LOOP]
    for path in ("tools/audio_check.py", "tools/audio_reference.py", "tests/test_audio_tool.py", "tools/web/capture_audio.js", "tools/web/hide_tab.js"):
        assert names_of(path) == [TOOLS_AREA], path


def readers_of(needle: str) -> list:
    """tests/ のテストのうち、関数の中に needle が出てくるもの。返すのは (ファイルの名, 関数の名) の一覧。"""
    found = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_") and needle in ast.get_source_segment(text, node):
                found.append((path.name, node.name))
    return found


def selected_by(expression: str, file_name: str, test_name: str) -> bool:
    """`-k` の式（語を or でつないだ形）が、テストに当たるか。pytest は、語を、ファイルの名と関数の名に、部分一致で当てる。"""
    return any(word.lower() in file_name.lower() or word.lower() in test_name.lower() for word in expression.split(" or "))


def test_verify_flow_area_selects_the_tests_that_compare_the_screen_names():
    # flow.py だけに触れたときの、絞った検証の `-k` の式。ロジックが持つ画面の名（cp_core.flow の、画面の名の並び）を見る
    # テストは、どれも選ばれること。選ばれないと、flow.py にだけ画面の名を足して、画面の登録と見本データへ足し忘れても、通る。
    areas, unknown = verify.areas_for(["clipping_point/cp_core/flow.py"])
    assert [a.name for a in areas] == [FLOW] and unknown == []
    plan, kind, _ = verify.plan_for(areas, unknown, focused=True)
    assert kind == "focused" and plan[1][1][-2] == "-k"
    expression = plan[1][1][-1]
    readers = readers_of("SCREEN" + "_NAMES")  # 名を割って書く。このテスト自身を、読むテストに数えないため
    # 突き合わせのテスト（画面の登録と見本データを、ロジックの画面の名と照らす）が、読むテストの中にあること。
    assert ("test_fixtures.py", "test_fixtures_logic_screens_registry_and_fixtures_name_the_same_screens") in readers
    assert ("test_screens.py", "test_screens_registry_has_the_same_names_as_the_logic") in readers
    missed = [f"{file_name}::{test_name}" for file_name, test_name in readers if not selected_by(expression, file_name, test_name)]
    assert missed == [], f"`-k {expression!r}` が当たらない：{missed}"
    # 語が flow だけだと、突き合わせのテストは選ばれない（この守りが、何でも通す形でないことの確かめ）。
    assert not selected_by("flow", "test_fixtures.py", "test_fixtures_logic_screens_registry_and_fixtures_name_the_same_screens")
    assert not selected_by("flow", "test_screens.py", "test_screens_registry_has_the_same_names_as_the_logic")


def test_verify_touching_only_the_overflow_check_runs_selftest_break():
    # はみ出しの検査か見本データの判定だけを変えた区切りでも、selftest-break が回る。
    for path in ("clipping_point/cp_ui/check.py", "clipping_point/cp_ui/fixtures.py"):
        areas, unknown = verify.areas_for([path])
        assert unknown == []
        assert step_names(verify.plan_for(areas, unknown)[0])[-1] == verify.SELFTEST
    areas, _ = verify.areas_for(["clipping_point/cp_ui/screens.py"])
    assert verify.SELFTEST not in step_names(verify.plan_for(areas, [])[0])


def test_verify_input_files_map_to_the_input_area_and_the_direct_read_to_the_web_area():
    for path in (
        "clipping_point/cp_core/input_frame.py", "clipping_point/cp_core/input_script.py", "clipping_point/cp_app/input_pyxel.py",
        "clipping_point/cp_app/input_trace.py", "tests/test_input_frame.py", "tests/test_input_script.py",
        "tests/test_input_pyxel.py", "tests/test_input_trace.py",
        "clipping_point/cp_core/controls.py", "clipping_point/cp_core/assist.py", "tests/test_controls.py", "tests/test_control_scenes.py",  # 操作補正とアシスト
        "clipping_point/cp_core/options.py", "tests/test_options.py",  # 走らせ方と、開始の指定（段1 区切り3）
    ):
        assert names_of(path) == [INPUT], path
    # 直読みは、計画の表の「ブラウザ連携（入力の直読み、保存先、ファイルの受け渡し）」。
    for name in ("input_web", "input_touch"):  # スワイプの舵（スマホ）も、同じ
        assert names_of(f"clipping_point/cp_app/{name}.py") == names_of(f"tests/test_{name}.py") == [WEB]
    # 道具の側（台本、参照、偽のコントローラー）は、道具の分野。
    for path in (
        "tools/input_script_smoke.json", "tools/input_script_world.json", "tools/input_reference.py", "tools/web/fake_gamepad.js",
        "tools/flow_scenarios.py", "tests/test_flow_scenarios.py",
    ):
        assert names_of(path) == [TOOLS_AREA], path


def test_verify_focused_plan_for_the_input_area_follows_the_plan_table():
    # 計画の表の「操作補正と入力」：run、run-drive、run-wall、drive、web-smoke。run-akane を足してある（操作補正の、舵の上限と、後退の出入りを、
    # アプリを通して通すのは、run-drive、run-akane、run-wall の3つの回）。アプリの既定の走らせ方を通す回（run-default）と、
    # MT で走る回（run-flow-drive）も足してある。
    plan, kind, not_yet = verify.plan_for([area(INPUT)], [], focused=True)
    assert kind == "focused"
    assert step_names(plan) == ["check", "test", "run", "run-default", "run-drive", "run-akane", "run-wall", "run-flow-drive", "drive", "web-smoke"]
    # 計画の表の「操作補正、保存する項目、セッティングの順」：操作補正（controls）、保存する項目（profile）、セッティングの順（setup）。
    assert plan[1][1][-2:] == ["-k", INPUT_WORDS]
    assert not_yet == []


def test_verify_vehicle_and_track_files_map_to_their_areas_and_follow_the_plan_table():
    # 計画の表の「車両」：テストの絞りは、車両、世界、指紋、セッティングの順（setup）。足す手順は run、run-drive、run-wall、drive。
    # 計画の表に無い run-akane（ターボの車が走る筋書きを、アプリに通す回）を足してある。既定の run では、車が、ほとんど動かない。
    for path in ("clipping_point/cp_core/vehicle.py", "tests/test_vehicle.py", "tests/test_vehicle_handling.py"):
        assert names_of(path) == [VEHICLE], path
    assert names_of("tests/reference_cars.py") == [VEHICLE, TRACK]  # 車の項目の固定の写しは、参照値と、理想のラップの、両方のテストが使う
    assert names_of("tests/control_rig.py") == [VEHICLE, INPUT]  # 場面を回す部品は、車両の場面と、操作補正の場面の、両方のテストが使う
    plan, kind, not_yet = verify.plan_for([area(VEHICLE)], [], focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "run", "run-drive", "run-akane", "run-wall", "drive"] and not_yet == []
    assert plan[1][1][-2:] == ["-k", VEHICLE_WORDS]
    # 計画の表の「セッティングの対応」：テストの絞りは、セッティングの順、世界、指紋、走らせ方、データ。足す手順は、車両と同じ回に、アプリの既定（標準の組）で走る回（run-default）。
    for path in ("clipping_point/cp_core/setup.py", "tests/test_setup.py"):
        assert names_of(path) == [SETUP], path
    plan, kind, not_yet = verify.plan_for([area(SETUP)], [], focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "run", "run-default", "run-drive", "run-akane", "run-wall", "drive"] and not_yet == []
    assert plan[1][1][-2:] == ["-k", SETUP_WORDS]
    # セッティングの順は、車両、操作補正のどちらに触れても回す（操作補正を通して測る分を含むため）。
    assert all("setup" in area(name).tests.split(" or ") for name in (VEHICLE, INPUT))
    # 計画の表の「コース」：テストの絞りは、コース（景観物の置き場所も。コースの表の高さと壁を使う）、世界、指紋、データ。足す手順は run、run-drive、run-wall、tour、drive（と、run-akane）。
    for path in ("clipping_point/cp_core/track.py", "tests/test_track.py", "clipping_point/cp_core/ideal_line.py", "tests/test_ideal_line.py"):
        assert names_of(path) == [TRACK], path
    plan, kind, not_yet = verify.plan_for([area(TRACK)], [], focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "run", "run-drive", "run-akane", "run-wall", "drive", "tour"] and not_yet == []
    assert plan[1][1][-2:] == ["-k", TRACK_WORDS]
    # 計画の表の「レース進行」：テストの絞りは、レース、世界、指紋。足す手順は run、screen-check、race-sim（と、run-drive、run-akane、run-wall）。
    for path in ("clipping_point/cp_core/race.py", "tests/test_race.py"):
        assert names_of(path) == [RACE], path
    plan, kind, not_yet = verify.plan_for([area(RACE)], [], focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "screen-check", "run", "run-drive", "run-akane", "run-wall"] and not_yet == ["race-sim"]
    assert plan[1][1][-2:] == ["-k", RACE_WORDS]
    # 並びは、計画の表の順（車両、コース、操作補正と入力、…）。
    assert [a.name for a in verify.AREAS][:3] == [VEHICLE, TRACK, INPUT]
    areas, unknown = verify.areas_for(["tests/test_controls.py", "clipping_point/cp_core/track.py", "clipping_point/cp_core/vehicle.py"])
    assert [a.name for a in areas] == [VEHICLE, TRACK, INPUT] and unknown == []


def test_verify_save_and_rng_files_map_to_the_main_loop_area_and_the_browser_backends_to_the_web_area():
    # 計画の表の「保存、データの検査、乱数、メインループ、世界の状態」：全部を回す。
    for path in (
        "clipping_point/cp_core/storage.py", "clipping_point/cp_core/profile.py", "clipping_point/cp_core/rng.py",
        "clipping_point/cp_app/storage_file.py", "tests/test_storage.py", "tests/test_profile.py", "tests/test_rng.py",
        "tests/test_storage_file.py",
    ):
        assert names_of(path) == [LOOP], path
    assert area(LOOP).tests == verify.ALL and area(LOOP).steps == verify.ALL
    # 計画の表の「ブラウザ連携（入力の直読み、保存先、ファイルの受け渡し）」：localStorage の保存先と、保存先を選ぶ所。
    for path in (
        "clipping_point/cp_app/storage_web.py", "clipping_point/cp_app/storage_select.py",
        "tests/test_storage_web.py", "tests/test_storage_select.py",
    ):
        assert names_of(path) == [WEB], path
    plan, kind, not_yet = verify.plan_for([area(WEB)], [], focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "web-smoke"]
    assert plan[1][1][-2:] == ["-k", WEB_WORDS]  # 計画の表のテストの絞り「保存」（storage と profile）を足してある
    assert not_yet == []


def test_verify_fingerprint_files_map_to_the_tools_area_and_the_test_to_the_world_area_too():
    # 道具と、差し込むスクリプトは、道具の分野（selftest-break も回す）。
    for path in ("tools/fingerprint.py", "tools/web/block_storage.js"):
        assert names_of(path) == [TOOLS_AREA], path
    # 指紋のテストは、世界の決定性と、道具の関数の両方を見る。
    assert names_of("tests/test_fingerprint.py") == [LOOP, TOOLS_AREA]


def test_verify_the_count_floor_and_the_snapshots_do_not_bring_selftest_break():
    # 計画の表の「件数の下限とふるまいの写し」。テストを1件足すか、写しを取り直すだけでは、selftest-break の全件（約20分）を回さない。
    records = (
        "tests/count_floor.txt", "tests/snapshots/fingerprint.json", "tests/snapshots/profile_schema.json", "tests/snapshots/replay.json", "tests/snapshots/canon_digest.json",
    )
    for path in records:
        assert names_of(path) == [RECORDS], path
    areas, unknown = verify.areas_for(list(records))
    assert [a.name for a in areas] == [RECORDS] and unknown == [] and area(RECORDS).selftest is False
    assert step_names(verify.plan_for(areas, unknown)[0]) == FULL_STEPS  # いまは、どの分野でも全体
    plan, kind, not_yet = verify.plan_for(areas, unknown, focused=True)
    assert kind == "focused" and step_names(plan) == ["check", "test", "fingerprint"] and not_yet == []
    assert plan[1][1][-2:] == ["-k", "fingerprint or canon_guard"]
    # 道具か、道具のテストに触れれば、いままでどおり、最後に回す。
    areas, unknown = verify.areas_for([*records, "tests/test_verify.py"])
    assert step_names(verify.plan_for(areas, unknown)[0])[-1] == verify.SELFTEST


def test_verify_data_files_map_to_the_main_loop_area_and_the_load_checks_to_the_tools_area_too():
    # 計画の表の「保存、データの検査、乱数、メインループ、世界の状態」：全部を回す。ファイルを読む所、実物の定義データ、試験用データ。
    for path in (
        "clipping_point/cp_app/data_files.py", "clipping_point/data/cars.json", "clipping_point/data/tracks/test_loop.json",
        "clipping_point/data/tracks/akane_short.json", "clipping_point/data/assists.json", "clipping_point/data/cameras.json", "clipping_point/data/palettes.json",
        "testpacks/extreme/cars.json", "testpacks/extreme/tracks/wide_test_loop.json", "testpacks/another/cars.json",
        "tests/test_data_files.py",
    ):
        assert names_of(path) == [LOOP], path  # 中身が、車の値、コースの形、操作補正の値、カメラ、パレットでも、実物の定義データは、ここ（全部を回す）
    # 読み込み検査の決まり（検査と重ね方）は、計画の表で selftest-break つきの分野（検査の決まり）でもある。
    for path in ("clipping_point/cp_core/datadefs.py", "tests/test_datadefs.py"):
        assert names_of(path) == [LOOP, TOOLS_AREA], path
        areas, unknown = verify.areas_for([path])
        assert unknown == [] and step_names(verify.plan_for(areas, unknown)[0])[-1] == verify.SELFTEST
    # 道具の側（数える所、節の関数のテスト）は、道具の分野。
    for path in ("tools/data_reference.py", "tests/test_check_tool.py", "tests/test_data_reference.py"):
        assert names_of(path) == [TOOLS_AREA], path
    # 実物の定義データは、1つずつ並べてある。新しいファイルは、分野を決めるまで当たらない（check の areas の節が落ちる）。
    assert names_of("clipping_point/data/tracks/zz_no_area.json") == []
    assert names_of("clipping_point/data/zz_no_area.json") == []
    # 実物の定義データの値を変えただけでは、selftest-break を回さない。
    areas, unknown = verify.areas_for(["clipping_point/data/cars.json", "testpacks/extreme/cars.json"])
    assert unknown == [] and verify.SELFTEST not in step_names(verify.plan_for(areas, unknown)[0])


def test_verify_run_with_the_test_pack_is_a_step_of_the_full_verification_right_after_the_realtime_run():
    # 試験用データを重ねて、足した車とコースで回す手順。重ねる口、保存の名前空間の切り替え、渡した id で世界が作られることを、毎回通す。
    names = list(verify.STEPS)
    assert names[names.index("run-realtime") + 1] == "run-pack" and "run-pack" not in verify.NOT_YET
    words = [str(part) for part in verify.STEPS["run-pack"][1:]]
    assert words == [str(ROOT / "tools" / "run.py"), "--pack", "extreme", "--car", "wide_test_car", "--track", "wide_test_loop"]
    # 渡す id は、試験用データにだけあり、アプリの定数とも、道具の既定とも違う（渡した id を捨てて、定数で走ると、落ちる）。
    packed, plain = input_reference.load_data("extreme"), input_reference.load_data()
    for table, ident in (("cars", "wide_test_car"), ("tracks", "wide_test_loop")):
        assert ident in packed.ids(table) and ident not in plain.ids(table)


def test_verify_run_with_the_defaults_of_the_app_is_a_step_of_the_full_verification():
    # 開始の指定を渡さずに回す手順は、4つ（これと、画面を進める筋書きの run-flow-drive、run-flow-replay、run-flow-menu）。アプリの既定（車、コース、走らせ方）の取り違えは、
    # 既定のまま走行へ進む、これと run-flow-menu で見える。
    names = list(verify.STEPS)
    assert names[names.index("run") + 1] == "run-default" and "run-default" not in verify.NOT_YET
    assert [str(part) for part in verify.STEPS["run-default"][1:]] == [str(ROOT / "tools" / "run.py"), "--app-default"]
    assert [name for name, cmd in verify.STEPS.items() if "--app-default" in cmd] == ["run-default"]


def test_verify_runs_of_the_driving_scenarios_are_steps_of_the_full_verification():
    # 車が走る筋書きを、アプリに通す回。変速、芝、壁、後退のギアが、HUDの値になる道と、アカネ・ショートとターボの車を、毎回通す。
    names = list(verify.STEPS)
    assert names[names.index("run-pack") + 1:names.index("run-pack") + 4] == ["run-drive", "run-akane", "run-wall"]
    # 渡すのは、筋書きの名だけ（台本、tick数、車、コースは、道具 run が、筋書きから引く）。名が筋書きにあることは tests/test_fingerprint.py。
    for step, scenario in (("run-drive", "drive_900"), ("run-akane", "akane_2400"), ("run-wall", "wall_780")):
        assert [str(part) for part in verify.STEPS[step][1:]] == [str(ROOT / "tools" / "run.py"), "--scenario", scenario]
        assert step not in verify.NOT_YET


def test_verify_runs_of_the_screens_are_steps_of_the_full_verification():
    # 画面を進める筋書きを、アプリに通す3つの回。全部の、画面を進める筋書きに、手順がある（足し忘れると、落ちる）。画面、描画、リプレイの分野の組も、回す。
    names, steps = list(verify.STEPS), ["run-flow-drive", "run-flow-replay", "run-flow-menu"]
    assert names[names.index("run-wall") + 1:names.index("run-wall") + 4] == steps
    for step, scenario in zip(steps, flow_scenarios.SCENARIOS, strict=True):
        assert [str(part) for part in verify.STEPS[step][1:]] == [str(ROOT / "tools" / "run.py"), "--scenario", scenario.name]
        for name in (FLOW, UI, RENDER, REPLAY):
            assert step in area(name).steps, name


def test_verify_the_short_laps_of_the_driver_are_a_step_of_the_full_verification():
    # 運転役の周回（道具 drive の、短い回）。引数を付けない（絞った回と、値を替えた回は、測れても2）。名の似た run-drive は、別の手順。
    names = list(verify.STEPS)
    assert names[names.index("run-flow-menu") + 1] == "drive" and "drive" not in verify.NOT_YET
    assert [str(part) for part in verify.STEPS["drive"][1:]] == [str(ROOT / "tools" / "drive.py")]
    # 走りに効く分野の組は、どれも、この手順を回す（世界の分野は、全部）。
    assert [name for name in (VEHICLE, TRACK, INPUT) if "drive" not in area(name).steps] == [] and area(LOOP).steps == verify.ALL


def test_verify_plant_only_and_fingerprint_are_steps_of_the_full_verification_right_after_the_tests():
    assert list(verify.STEPS)[:4] == ["check", "test", "selftest-plants", "fingerprint"]
    # 壊す所が当たるかだけを見る形。--plant-only を落とすと、全件（約20分）が回る。
    assert [str(part) for part in verify.STEPS["selftest-plants"][1:]] == [str(ROOT / "tools" / "selftest_break.py"), "--plant-only"]
    assert [str(part) for part in verify.STEPS["fingerprint"][1:]] == [str(ROOT / "tools" / "fingerprint.py")]  # --update は付けない
    assert "fingerprint" not in verify.NOT_YET


def test_verify_file_outside_every_area_is_unknown():
    assert names_of(NO_AREA_CODE) == []
    assert names_of(NO_AREA_TEST) == []
    areas, unknown = verify.areas_for([NO_AREA_CODE, "docs/plan.md", "tests/test_canvas.py"])
    assert [a.name for a in areas] == [UI]
    assert unknown == [NO_AREA_CODE, "docs/plan.md"]


def test_verify_new_file_next_to_listed_files_is_unknown():
    # 出荷するコードは1つずつ並べてある。同じディレクトリの新しいファイルは、分野を決めるまで当たらない。
    assert names_of("clipping_point/cp_ui/zz_no_area.py") == []
    assert names_of("clipping_point/cp_app/zz_no_area.py") == []


def test_verify_touched_areas_come_in_table_order_without_repeats():
    files = ["tools/run.py", "tests/test_web_bridge.py", "clipping_point/cp_ui/screens.py", "clipping_point/cp_ui/canvas.py"]
    areas, unknown = verify.areas_for(files)
    assert [a.name for a in areas] == [UI, WEB, TOOLS_AREA]
    assert unknown == []


def test_verify_file_that_hits_two_areas_touches_both():
    wide = verify.Area("wide", ("a/**",), "x", ("run",))
    narrow = verify.Area("narrow", ("a/x.py",), "y", ("web-smoke",))
    areas, unknown = verify.areas_for(["a/x.py"], areas=(wide, narrow))
    assert areas == [wide, narrow] and unknown == []


def test_verify_unassigned_file_in_a_repository_is_reported(tmp_path):
    for rel in ("clipping_point/cp_core/sim.py", NO_AREA_CODE, "tests/test_sim.py", "tests/__pycache__/x.pyc"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("", encoding="utf-8")
    count, problems = verify.unassigned_files(tmp_path)
    assert count == 3  # __pycache__ の中は数えない
    assert len(problems) == 1 and NO_AREA_CODE in problems[0]


# --- 分野ごとの組の表の中身 ---
def test_verify_every_step_name_in_the_table_is_known():
    known = set(verify.STEPS) | set(verify.NOT_YET)
    for a in verify.AREAS:
        if a.steps != verify.ALL:
            assert set(a.steps) <= known, a.name


def test_verify_every_test_word_in_the_table_matches_a_test_name():
    # tools/test.py の -k は、語がどのテスト名にも当たらないと2にする。絞った検証に切り替えた日に、まとめて出ないように。
    names = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        names.append(path.name.lower())
        names += [name.lower() for name in re.findall(r"^def (test_\w+)", path.read_text(encoding="utf-8"), re.M)]
    assert names
    for a in verify.AREAS:
        if a.tests != verify.ALL:
            for word in a.tests.split(" or "):
                assert any(word.lower() in name for name in names), f"{a.name}: {word}"


def test_verify_unknown_step_name_is_an_error_not_a_silent_drop():
    typo = verify.Area("typo", ("a/**",), "x", ("run", "web_smoke"))
    for focused in (False, True):
        with pytest.raises(ValueError):
            verify.plan_for([typo], [], focused=focused)


# --- 回す手順の決め方 ---
def test_verify_full_plan_runs_every_step_in_the_fixed_order():
    plan, kind, not_yet = verify.plan_for([], [], focused=False)
    assert step_names(plan) == FULL_STEPS
    assert kind == "full"
    assert not_yet == list(verify.NOT_YET)


def test_verify_any_area_runs_everything_while_focus_is_off():
    # 絞った検証へは切り替えていない。どの分野に触れても全体を回す（切り替えるかは、段の仕上げごとに見直す）。
    assert verify.FOCUS_ENABLED is False
    plan, kind, _ = verify.plan_for([area(UI)], [])
    assert step_names(plan) == FULL_STEPS and kind == "full"


def test_verify_focused_plan_for_one_area():
    plan, kind, not_yet = verify.plan_for([area(UI)], [], focused=True)
    assert kind == "focused"
    # 手順は、全体の検証と同じ順に並ぶ（分野の行に書いた順ではない）。
    assert step_names(plan) == ["check", "test", "screen-check", "run", "run-flow-drive", "run-flow-replay", "run-flow-menu", "tour"]
    assert plan[1][1][-2:] == ["-k", UI_WORDS]
    assert not_yet == []


def test_verify_focused_plan_joins_areas_in_the_fixed_order():
    plan, kind, _ = verify.plan_for([area(UI), area(WEB)], [], focused=True)
    assert kind == "focused"
    assert step_names(plan) == ["check", "test", "screen-check", "run", "run-flow-drive", "run-flow-replay", "run-flow-menu", "tour", "web-smoke"]
    # 語は、分野の順に並べる。
    assert plan[1][1][-2:] == ["-k", f"{UI_WORDS} or {WEB_WORDS}"]


def test_verify_focused_plan_does_not_repeat_a_word_two_areas_share():
    plan, _, _ = verify.plan_for([area(INPUT), area(WEB)], [], focused=True)
    words = plan[1][1][-1].split(" or ")
    assert words == [*INPUT_WORDS.split(" or "), "web_bridge", "input_web", "input_touch", "storage"]  # profile は、1度だけ
    assert len(words) == len(set(words))


def test_verify_screen_check_and_tour_are_no_longer_waiting_to_be_built():
    assert "screen-check" in verify.STEPS and "tour" in verify.STEPS
    assert "screen-check" not in verify.NOT_YET and "tour" not in verify.NOT_YET
    # 全体の検証での順：check → test → selftest-plants → fingerprint → screen-check → run → run-default → run-realtime → run-pack
    # → run-drive → run-akane → run-wall → run-flow-drive → run-flow-replay → run-flow-menu → drive → audio → tour → export → web-smoke。
    assert list(verify.STEPS) == FULL_STEPS


def test_verify_focused_plan_falls_back_to_everything():
    assert verify.plan_for([area(UI), area(LOOP)], [], focused=True)[1] == "full"  # 「全体の検証」の分野
    assert verify.plan_for([area(UI)], ["docs/plan.md"], focused=True)[1] == "full"  # どの分野にも当たらないファイル
    assert verify.plan_for([], [], focused=True)[1] == "full"  # 分野が無い


def test_verify_selftest_is_added_last_on_request_and_for_the_tools_area():
    assert step_names(verify.plan_for([], [])[0]) == FULL_STEPS
    assert step_names(verify.plan_for([], [], selftest=True)[0]) == [*FULL_STEPS, verify.SELFTEST]
    assert step_names(verify.plan_for([area(TOOLS_AREA)], [])[0]) == [*FULL_STEPS, verify.SELFTEST]
    assert step_names(verify.plan_for([area(UI)], [], focused=True, selftest=True)[0])[-1] == verify.SELFTEST


# --- 名を挙げた手順だけを回す（--steps） ---
def test_verify_named_steps_run_in_the_order_of_the_full_verification_and_once_each():
    plan, strange = verify.plan_steps("tour, check,screen-check,check")
    assert step_names(plan) == ["check", "screen-check", "tour"] and strange == []
    assert [cmd for _, cmd in plan] == [verify.STEPS[name] for name in ("check", "screen-check", "tour")]  # コマンドは、全体の検証と同じ
    assert plan[0][1] is not verify.STEPS["check"]  # 表の並びを、そのまま渡さない（書き換えが、表へ戻らない）
    everything, strange = verify.plan_steps(",".join(FULL_STEPS))
    assert step_names(everything) == FULL_STEPS and strange == []


@pytest.mark.parametrize("text, strange", [("check,web_smoke", ["web_smoke"]), ("", [""]), ("check,,tour", [""]), ("race-sim", ["race-sim"]), ("selftest-break", ["selftest-break"])])
def test_verify_unknown_named_steps_are_reported_not_skipped(text, strange):
    # まだ無い手順（NOT_YET）も、知らない名。selftest-break は、--selftest で足す。
    assert verify.plan_steps(text)[1] == strange


def run_main(monkeypatch, capsys, tmp_path, argv: list, outcomes: dict) -> tuple:
    """verify の main() を、道具を回さずに回す。outcomes は、手順の名ごとの終了コード（無ければ0）。返すのは (終了コード, 最後の1行, 回した手順の名)。"""
    names = {str(cmd[1:]): name for name, cmd in [*verify.STEPS.items(), (verify.SELFTEST, verify.SELFTEST_CMD)]}
    ran = []

    def fake_plan(plan):
        ran.extend(name for name, _ in plan)
        assert all(names[str(cmd[1:])] == name for name, cmd in plan)
        return [{"step": name, "exit": outcomes.get(name, 0), "seconds": 1.0, "summary": ""} for name, _ in plan]

    monkeypatch.setattr(verify, "run_plan", fake_plan)
    monkeypatch.setattr(verify, "OUT", tmp_path)
    monkeypatch.setattr("sys.argv", ["verify.py", *argv])
    code = verify.main()
    return code, capsys.readouterr().out.strip().splitlines()[-1], ran


def test_verify_steps_mode_says_so_and_counts_like_the_full_verification(monkeypatch, capsys, tmp_path):
    code, line, ran = run_main(monkeypatch, capsys, tmp_path, ["--steps", "tour,check"], {})
    assert code == 0 and ran == ["check", "tour"] and line.startswith("verify: OK mode=steps steps=2 ok=2 failed=0 seconds=") and "not_yet" not in line
    code, line, ran = run_main(monkeypatch, capsys, tmp_path, ["--steps", "check,run,tour"], {"run": 2, "tour": "not-run"})
    assert code == 1 and "mode=steps steps=3 ok=1 failed=2 failed_steps=run,tour" in line
    code, line, ran = run_main(monkeypatch, capsys, tmp_path, ["--steps", "check", "--selftest"], {})
    assert code == 0 and ran == ["check", verify.SELFTEST]
    # 知らない名が1つでもあれば、何も回さずに2。
    code, line, ran = run_main(monkeypatch, capsys, tmp_path, ["--steps", "check,nope"], {})
    assert code == 2 and ran == [] and line == "verify: INCOMPLETE mode=steps steps=0 reason=unknown_step"
    code, line, ran = run_main(monkeypatch, capsys, tmp_path, ["--all"], {})
    assert code == 0 and ran == FULL_STEPS and f"mode=all steps={len(FULL_STEPS)} ok={len(FULL_STEPS)} failed=0" in line


# --- 落ちた手順の数え方 ---
def test_verify_keeps_going_after_a_failed_step_and_counts_it(capsys):
    calls = []

    def runner(cmd, timeout):
        calls.append(cmd[0])
        return {"bad": (1, "bad: FAILED x=1\n", ""), "stuck": (None, "", "")}.get(cmd[0], (0, f"{cmd[0]}: OK\n", ""))

    plan = [("a", ["good"]), ("b", ["bad"]), ("c", ["stuck"]), ("d", ["good"])]
    rows = verify.run_plan(plan, runner=runner)
    capsys.readouterr()
    assert calls == ["good", "bad", "stuck", "good"]  # 落ちても最後まで回す
    assert [row["exit"] for row in rows] == [0, 1, "timeout", 0]
    assert rows[1]["summary"] == "bad: FAILED x=1"
    assert verify.failed_steps(plan, rows) == ["b", "c"]


def test_verify_step_that_cannot_start_counts_as_failed(capsys):
    def runner(cmd, timeout):
        raise FileNotFoundError(cmd[0])

    plan = [("a", ["no-such-command"])]
    rows = verify.run_plan(plan, runner=runner)
    capsys.readouterr()
    assert rows[0]["exit"] == "not-run"
    assert verify.failed_steps(plan, rows) == ["a"]


def test_verify_planned_step_without_a_row_counts_as_failed():
    plan = [("a", ["x"]), ("b", ["y"])]
    assert verify.failed_steps(plan, [{"step": "a", "exit": 0}]) == ["b"]
    assert verify.failed_steps(plan, [{"step": "a", "exit": 0}, {"step": "b", "exit": 0}]) == []


def test_verify_exit_2_of_a_step_is_not_a_pass():
    plan = [("web-smoke", ["x"])]
    assert verify.failed_steps(plan, [{"step": "web-smoke", "exit": 2}]) == ["web-smoke"]


def test_verify_last_line_prefers_stdout_then_stderr():
    assert verify.last_line("a\nb: OK\n\n", "noise") == "b: OK"
    assert verify.last_line("", "python3: can't open file\n") == "python3: can't open file"
    assert verify.last_line("", "") == "(no output)"


# --- 基点を選ぶ ---
def test_verify_base_is_the_latest_step_commit_not_a_midway_one():
    log = (
        "aaa 段0 区切り3（途中）：実装を退避\n"
        "bbb 進捗レポート：2026-11-11\n"
        "ccc 段0 区切り3（写しの取り直し）：理由\n"
        "ddd 段0 区切り2：骨組みと道具\n"
        "eee 段0 区切り1：文書の器\n"
    )
    assert verify.pick_base(log) == "ddd"


def test_verify_base_needs_the_subject_to_start_with_the_step_form():
    assert verify.pick_base("aaa 修正 段0 区切り2：骨組み\nbbb 段0 設計：下書き\nccc 改訂案0001：題\n") is None
    assert verify.pick_base("aaa 段0 区切り2：名前に（途中）を含む\n") is None
    assert verify.pick_base("aaa 段10 区切り12：二桁\n") == "aaa"
    assert verify.pick_base("") is None


# --- gitの出力を読む ---
def test_verify_changed_files_come_from_the_diff_and_the_untracked_entries():
    diff = "tools/run.py\0docs/a b.md\0tools/old.py\0tools/new.py\0"
    status = " M tools/run.py\0?? tests/test new.py\0R  tools/new.py\0tools/old.py\0D  docs/a b.md\0?? out put/x\0"
    assert verify.parse_changed(diff, status) == [
        "docs/a b.md", "out put/x", "tests/test new.py", "tools/new.py", "tools/old.py", "tools/run.py",
    ]


def test_verify_untracked_names_keep_their_first_character():
    assert verify.parse_changed("", "?? a\0?? tools/b.py\0") == ["a", "tools/b.py"]


def test_verify_old_name_of_a_rename_is_not_read_as_an_entry():
    # 名前の変更の項目の次の区切りは、元の名前。「?? 」で始まる名前でも、新しいファイルとして読まない。
    assert verify.parse_changed("", "R  new.py\0?? tricky\0") == []
    assert verify.parse_changed("", "R  new.py\0old.py\0?? real.py\0") == ["real.py"]


def test_verify_nothing_changed_reads_as_an_empty_list():
    assert verify.parse_changed("", "") == []
    assert verify.parse_changed("", " M tools/run.py\0") == []  # 管理下の変更は、diff の側から読む


# --- 一時のリポジトリで、gitを通して読む ---
def git(root, *args) -> str:
    done = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV})
    return done.stdout.strip()


def write(root, rel, text):
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def make_repo(tmp_path):
    """区切りのコミット、途中のコミット、未コミットの変更を持つ、一時のリポジトリ。返すのは (根, 区切りのコミット)。"""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    for rel in ("tools/run.py", "tools/old name.py", "clipping_point/cp_ui/canvas.py", "docs/a.md", "keep.txt"):
        write(root, rel, "one\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "段0 区切り2：骨組みと道具")
    step = git(root, "rev-parse", "HEAD")
    write(root, "tools/run.py", "two\n")
    git(root, "commit", "-q", "-am", "段0 区切り3（途中）：実装を退避")
    write(root, "clipping_point/cp_ui/canvas.py", "two\n")  # 未コミットの変更
    write(root, "tests/test new.py", "new\n")  # gitの管理に入っていない新しいファイル（名前に空白）
    (root / "docs/a.md").unlink()  # 消したファイル
    git(root, "mv", "tools/old name.py", "tools/new_name.py")  # 名前の変更
    return root, step


def test_verify_default_base_skips_midway_commits_in_a_real_repository(tmp_path):
    root, step = make_repo(tmp_path)
    assert verify.find_base(root) == step
    assert git(root, "rev-parse", "HEAD") != step


def test_verify_changed_files_since_the_step_commit_include_the_midway_commit(tmp_path):
    root, step = make_repo(tmp_path)
    assert verify.changed_files(step, root) == [
        "clipping_point/cp_ui/canvas.py", "docs/a.md", "tests/test new.py", "tools/new_name.py", "tools/old name.py", "tools/run.py",
    ]
    # HEAD を基点にすると、途中のコミットに入った変更（tools/run.py）が出ない。既定を HEAD にしない理由。
    assert "tools/run.py" not in verify.changed_files("HEAD", root)


def test_verify_repository_without_a_step_commit_has_no_base(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, "a.txt", "one\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "段0 区切り1（途中）：まだ途中")
    assert verify.find_base(root) is None


def test_verify_git_failures_read_as_none_not_as_no_changes(tmp_path):
    root, _ = make_repo(tmp_path)
    assert verify.changed_files("NO_SUCH_REV", root) is None
    assert verify.is_work_tree_root(root) is True
    assert verify.is_work_tree_root(root / "tools") is False  # 作業ツリーの根でない所
    outside = tmp_path / "plain"
    outside.mkdir()
    assert verify.is_work_tree_root(outside) is False
    assert verify.find_base(outside) is None
