"""指紋テスト（守りのテスト）。決まった筋書きで世界を回した要約（指紋）を、ふるまいの写し（tests/snapshots/fingerprint.json）と比べる。

道具 `python3 tools/fingerprint.py` と同じ関数で照らす。指紋の写しが無ければ、失敗にする（黙って作らない）。
指紋の写しを取り直す口は `python3 tools/fingerprint.py --update` だけ。取り直しは、単独のコミットで、理由を添える。
合否は、世界の要約だけで決める。環境の値（Pythonの版、数学関数の試し値）が、指紋の写しと違っても、ここでは落とさない。
文字列の集合の順に頼っていないことは、ハッシュの種（PYTHONHASHSEED）を変えた別プロセスで回して見る。
保存する項目の一覧の写しのテストは tests/test_profile.py。
走行の下限（筋書きの、走行が成り立っていることの確かめ）も、ここで見る。満たさなければ、道具は1で、--update は、何も書かない。
録ったリプレイの写し（tests/snapshots/replay.json）も、ここ。欄ごとの、世界の値との照らしは tests/test_replay.py。
"""
import copy
import dataclasses
import functools
import json
import os
import subprocess
import sys

import pytest

import data_versions
import fingerprint
import input_reference
import replay_snapshot
import scripted
from conftest import ROOT
from cp_core import replay
from cp_core.input_frame import BUTTONS, NEUTRAL, InputFrame

SCRIPT_SCENARIO = fingerprint.scenario_named("script_120")  # 道具の台本を回す筋書き。ボタンを2個押す区間を通る
NO_SCRIPT_SCENARIO = fingerprint.scenario_named("no_script_120")  # 台本なしの筋書き。車は、止まったまま
DRIVE_SCENARIO = fingerprint.scenario_named("drive_900")  # 運転役が、最初のコーナーまで走る筋書き
LAP_SCENARIO = fingerprint.scenario_named("lap_2700")  # 運転役が、1周を数え終わるまで走る筋書き
AKANE_SCENARIO = fingerprint.scenario_named("akane_2400")  # 運転役が、アカネ・ショートのT4を抜けるまで走る筋書き
WALL_SCENARIO = fingerprint.scenario_named("wall_780")  # 壁の手順の筋書き
MANUAL_SCENARIO = fingerprint.scenario_named("manual_650")  # MTの手順の筋書き
DRIVEN = (DRIVE_SCENARIO, LAP_SCENARIO, AKANE_SCENARIO)  # 運転役が走る筋書き
# ハッシュの種。道具の台本が同時に押すボタンの組（変速の上げと下げ）を回した順が、0と1では同じ、2では逆になる。
HASH_SEEDS = ("0", "1", "2")
# 別プロセスで回すコード。筋書きの要約と、文字列の集合を回した順（全部のボタンの名と、道具の台本が2個以上を押しているtickの組）と、
# 受け取ったハッシュの種を返す。
CHILD_CODE = (
    "import json, os, sys\n"
    "sys.dont_write_bytecode = True\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import fingerprint\n"
    "from cp_core.input_frame import BUTTONS\n"
    "script = fingerprint.script_of(fingerprint.scenario_named('script_120'))[1]\n"
    "held = [script.frame_at(tick).held for tick in range(script.total_ticks)]\n"
    "print(json.dumps({\n"
    "    'hash_seed': os.environ.get('PYTHONHASHSEED'),\n"
    "    'set_order': list(frozenset(BUTTONS)),\n"
    "    'held_orders': [list(names) for names in held if len(names) > 1],\n"
    "    'summaries': {scenario.name: fingerprint.summary_of(scenario) for scenario in fingerprint.SCENARIOS},\n"
    "}))\n"
)


def snapshot() -> dict:
    recorded = fingerprint.read_fingerprint_snapshot(ROOT)
    assert recorded is not None, f"指紋の写し（{fingerprint.FINGERPRINT_SNAPSHOT}）が無いか、読めない。黙って作らない"
    return recorded


@functools.cache
def current() -> dict:
    """いまのコードで回した、筋書きごとの値（1度だけ回す。読むだけ）。何度回しても同じことは、別のテストが見る。"""
    return fingerprint.current_scenarios()


def run_scenario(scenario, extra_ticks: int = 0, seed=None, change_tick=None) -> dict:
    """筋書きを、手で回す。extra_ticks は、余分に回すtick数。change_tick は、入力を1つ変えるtick。"""
    _, script = fingerprint.script_of(scenario)
    sim = input_reference.make_sim(scenario.seed if seed is None else seed, None, scenario.start)
    for tick in range(scenario.ticks + extra_ticks):
        frame = input_reference.frame_at(script, tick)
        if tick == change_tick:
            frame = InputFrame(throttle_digital=1 - frame.throttle_digital)
        sim.step(frame)
    return sim.summary()


# --- 指紋の写しと同じこと ---
@pytest.mark.parametrize("scenario", fingerprint.SCENARIOS, ids=[scenario.name for scenario in fingerprint.SCENARIOS])
def test_fingerprint_world_summary_matches_the_snapshot(scenario):
    # 世界の式を変えると、ここが落ちる。意図した変更なら、単独のコミットで、理由を添えて、指紋の写しを取り直す。
    recorded = fingerprint.recorded_summary(snapshot(), scenario)
    assert recorded is not None, f"筋書き {scenario.name} が、指紋の写しに無い"
    current = fingerprint.summary_of(scenario)
    assert current["tick"] == scenario.ticks > 0
    assert fingerprint.diff_values(recorded, current, scenario.name) == []
    assert current == recorded


def test_fingerprint_snapshot_and_the_code_name_the_same_scenarios():
    recorded = snapshot()
    assert fingerprint.compare_scenarios(recorded["scenarios"], current()) == []
    assert sorted(recorded["scenarios"]) == sorted(scenario.name for scenario in fingerprint.SCENARIOS)


def test_fingerprint_snapshot_carries_the_python_version_and_the_math_probes():
    # 合否には使わない。環境が変わったことと、退行を見分けるための値。
    environment = snapshot()["environment"]
    parts = environment["python"].split(".")
    assert len(parts) == 3 and all(part.isdigit() for part in parts)  # 3.13.5 の形の、3つの数
    assert sorted(environment["math"]) == ["atan2", "cos", "exp", "hypot", "sin", "sqrt", "tan"]
    assert all(type(value) is str and len(value) == 16 and int(value, 16) >= 0 for value in environment["math"].values())


def test_fingerprint_environment_differences_do_not_fail_the_world_comparison():
    recorded, scenarios = snapshot(), current()
    # 比べる相手は、いまの環境の値から作る（Pythonの版と、sin だけを置き換える）。指紋の写しの環境の値からは作らない。
    # 指紋の写しから作ると、指紋の写しといまの環境で、ほかの試し値（cos など）が違うだけで、返る行が増えて、ここが落ちる。
    now = fingerprint.environment()
    other = {"python": "9.9.9", "math": {**now["math"], "sin": "0" * 16}}
    lines = fingerprint.environment_changed(other, now)
    assert len(lines) == 2 and "python" in lines[0] and "sin" in lines[1]
    # 環境の値は、筋書きの比べ方に入っていない。
    assert fingerprint.compare_scenarios(recorded["scenarios"], scenarios) == []
    assert fingerprint.environment_changed(fingerprint.environment(), fingerprint.environment()) == []


# --- 筋書き ---
def test_fingerprint_scenarios_are_the_two_runs_of_the_full_verification():
    script, no_script = SCRIPT_SCENARIO, NO_SCRIPT_SCENARIO
    assert (script.recipe, script.ticks, script.seed) == (scripted.WORLD, 120, 0) and script.recipe.path == input_reference.WORLD_SCRIPT
    assert (no_script.recipe, no_script.ticks, no_script.seed) == (scripted.NO_SCRIPT, 120, 0) and no_script.recipe.path is None
    recorded = fingerprint.current_scenarios((script, no_script))
    assert recorded["script_120"]["script"] == "tools/input_script_world.json" and recorded["no_script_120"]["script"] is None
    # run の既定（世界用の台本、120 tick）と、run --realtime の既定（台本なし、120 tick）が、どちらも筋書きに当たる。
    script_value, _ = input_reference.load_script(input_reference.WORLD_SCRIPT)
    start = input_reference.tool_start()
    assert fingerprint.scenario_for(script_value, 120, start) is script
    assert fingerprint.scenario_for(None, 120, start) is no_script
    # 同じ筋書きが無い回し方。
    assert fingerprint.scenario_for(script_value, 200, start) is None and fingerprint.scenario_for(None, 121, start) is None
    assert fingerprint.scenario_for({"segments": [{"ticks": 3}]}, 120, start) is None
    # 台本とtick数が同じでも、車、コース、走らせ方のどれかが違えば、別の回（指紋と照らさない）。アプリの既定で回す回も、走らせ方が違う。
    for other in (
        input_reference.tool_start("tsubame"), input_reference.tool_start(track_id="akane_short"), input_reference.app_start(),
        dataclasses.replace(start, options=input_reference.tool_options(assist=False)), input_reference.tool_start(transmission="MT"),
    ):
        assert fingerprint.scenario_for(script_value, 120, other) is None and fingerprint.scenario_for(None, 120, other) is None
    assert script.floors == () and no_script.floors == ()  # 車が、ほとんど動かない筋書き。走行の下限は、持たない


def test_fingerprint_driven_and_wall_scenarios_are_run_through_the_app_by_the_full_verification():
    import verify

    assert [scenario.name for scenario in fingerprint.SCENARIOS] == ["script_120", "no_script_120", "drive_900", "wall_780", "lap_2700", "akane_2400", "manual_650"]
    assert [scenario.recipe for scenario in (DRIVE_SCENARIO, WALL_SCENARIO, LAP_SCENARIO, AKANE_SCENARIO, MANUAL_SCENARIO)] == [
        scripted.DRIVE, scripted.WALL, scripted.LAP, scripted.AKANE, scripted.MANUAL,
    ]
    assert {scenario.seed for scenario in fingerprint.SCENARIOS} == {0} and fingerprint.scenario_named("drive") is None
    # 写しの script の欄は、組の名。
    assert {name: entry["script"] for name, entry in current().items()} == {scenario.name: scenario.recipe.name for scenario in fingerprint.SCENARIOS}
    for scenario in (*DRIVEN, WALL_SCENARIO, MANUAL_SCENARIO):
        value, script = fingerprint.script_of(scenario)
        assert script.total_ticks <= scenario.ticks  # 台本の終わりまで、回す
        assert fingerprint.scenario_for(value, scenario.ticks, scenario.start) is scenario
    # 全体の検証の手順が、筋書きを名で渡して、アプリに通す（台本とtick数と開始の指定は、道具 run が、筋書きから引く）。1周の筋書きと、MTの手順は、ここだけで回す。
    steps = {step: words[2:] for step, words in verify.STEPS.items() if "--scenario" in words}
    assert steps == {
        "run-drive": ["--scenario", "drive_900"], "run-akane": ["--scenario", "akane_2400"], "run-wall": ["--scenario", "wall_780"],
        # 画面を進める筋書き（tools/flow_scenarios.py）。指紋の筋書きではない（写しに無い名）。
        "run-flow-drive": ["--scenario", "flow_drive"], "run-flow-replay": ["--scenario", "flow_replay"], "run-flow-menu": ["--scenario", "flow_menu"],
    }
    assert [fingerprint.scenario_named(name) for name in ("flow_drive", "flow_replay", "flow_menu")] == [None] * 3


def test_fingerprint_every_scenario_runs_with_the_start_of_its_recipe():
    tool = input_reference.tool_start()
    assert {scenario.name for scenario in fingerprint.SCENARIOS if scenario.start != tool} == {"akane_2400", "manual_650"}  # ほかは、道具の1か所の、車とコース
    assert MANUAL_SCENARIO.start == input_reference.tool_start(transmission="MT")
    assert [scenario.name for scenario in fingerprint.SCENARIOS if scenario.start.options.transmission != "AT"] == ["manual_650"]
    assert (AKANE_SCENARIO.start.car, AKANE_SCENARIO.start.track, AKANE_SCENARIO.start.options) == ("shirogane", "akane_short", input_reference.tool_options())
    for scenario in fingerprint.SCENARIOS:
        summary = current()[scenario.name]["summary"]
        assert (summary["car"], summary["track"]) == (scenario.start.car, scenario.start.track)  # 要約だけで、どの車とコースで回ったかを照らせる
    other = dataclasses.replace(NO_SCRIPT_SCENARIO, recipe=dataclasses.replace(scripted.NO_SCRIPT, start=input_reference.tool_start("no_such_car")))
    with pytest.raises(ValueError):
        fingerprint.summary_of(other)


# --- 走行の下限 ---
def test_fingerprint_driven_and_wall_scenarios_meet_their_floors():
    assert fingerprint.floor_lines(current()) == [] and all(scenario.floors for scenario in (*DRIVEN, WALL_SCENARIO, MANUAL_SCENARIO))
    # 値に関わらず、残す線：1周以上、T4の終わりより先、壁に当たって後退して最後が前進のギア、壁に当たらない、照会を取り直さない、最後に舗装の上。
    for scenario in DRIVEN:
        assert {("requery_count", "==", 0), ("wall_hits", "==", 0)} < set(scenario.floors), scenario.name
        assert {"odometer_mm", "top_speed_mm_s", "shifts"} < {name for name, _, _ in scenario.floors}, scenario.name
    assert ("surface", "==", "asphalt") in DRIVE_SCENARIO.floors and ("laps", ">=", 1) in LAP_SCENARIO.floors
    assert {("wall_hits", ">=", 1), ("reverse_count", ">=", 1), ("gear", ">=", 1)} < set(WALL_SCENARIO.floors)
    assert {("shifts", "==", 6), ("reverse_count", "==", 1), ("gear", ">=", 1), ("wall_hits", "==", 0)} < set(MANUAL_SCENARIO.floors)
    t4_end = next(row["to_s_m"] for row in input_reference.load_data().entry("tracks", "akane_short")["corners"] if row["name"] == "T4")
    assert ("progress_mm", ">=", round(t4_end * 1000)) in AKANE_SCENARIO.floors
    # 下限は、要約の項目の名で書いてある。
    names = set(fingerprint.summary_of(NO_SCRIPT_SCENARIO))
    assert all(name in names and op in fingerprint.FLOOR_OPS for scenario in fingerprint.SCENARIOS for name, op, _ in scenario.floors)


def test_fingerprint_floors_are_real_bounds_not_the_values_of_a_car_that_stands_still():
    # 止まったままの車の要約は、どの筋書きの下限も、満たさない。
    still = fingerprint.summary_of(NO_SCRIPT_SCENARIO)
    drive_lines = fingerprint.floor_problems(DRIVE_SCENARIO, still)
    assert len(drive_lines) == 3 and all("drive_900" in line for line in drive_lines)
    assert [line.split("：")[1].split(" ")[0] for line in drive_lines] == ["odometer_mm", "top_speed_mm_s", "shifts"]
    assert len(fingerprint.floor_problems(LAP_SCENARIO, still)) == 4  # 1周していない
    assert len(fingerprint.floor_problems(WALL_SCENARIO, still)) == 3  # 壁に当たっていない、後退に入っていない、進んでいない
    assert len(fingerprint.floor_problems(MANUAL_SCENARIO, still)) == 3  # 変速していない、後退に入っていない、進んでいない
    # 走る筋書きの要約は、壁の筋書きの下限を満たさない（逆も）。
    drive, wall = (current()[scenario.name]["summary"] for scenario in (DRIVE_SCENARIO, WALL_SCENARIO))
    assert fingerprint.floor_problems(WALL_SCENARIO, drive) and fingerprint.floor_problems(DRIVE_SCENARIO, wall)


def test_fingerprint_a_car_that_never_leaves_the_start_does_not_pass_t4_of_akane():
    # スタート位置は、コースに沿った距離では、T4の終わりより先（s = 1,794 m）。進行距離（−6 m）で見るので、動かない車は、満たさない。
    parked = input_reference.sim_summary(None, AKANE_SCENARIO.ticks, start=AKANE_SCENARIO.start)
    assert parked["s_mm"] > 1_790_000 and parked["progress_mm"] == -6000
    lines = fingerprint.floor_problems(AKANE_SCENARIO, parked)
    assert [line.split("：")[1].split(" ")[0] for line in lines] == ["progress_mm", "odometer_mm", "top_speed_mm_s", "shifts"]
    # T4の終わりの、手前で止まった車も、満たさない。
    assert len(fingerprint.floor_problems(AKANE_SCENARIO, {**current()["akane_2400"]["summary"], "progress_mm": 650_699})) == 1


@pytest.mark.parametrize(
    "change, name",
    [
        ({"odometer_mm": 221_999}, "odometer_mm"),
        ({"top_speed_mm_s": 22_899}, "top_speed_mm_s"),
        ({"shifts": 0}, "shifts"),
        ({"surface": "grass"}, "surface"),
        ({"wall_hits": 1}, "wall_hits"),
        ({"requery_count": 1}, "requery_count"),  # 照会を、1度でも取り直した
        ({"requery_count": 900}, "requery_count"),  # 毎tick、全部を探した（答えは同じで、遅いだけの退行）
        ({"odometer_mm": 258687.0}, "odometer_mm"),  # 小数は、満たさない（要約は、整数と文字列だけ）
        ({"shifts": True}, "shifts"),
        ({"wall_hits": False}, "wall_hits"),  # 0 と false を、同じに見ない
        ({"surface": None}, "surface"),
    ],
)
def test_fingerprint_each_drive_floor_fails_under_the_name_of_its_item(change, name):
    summary = {**current()["drive_900"]["summary"], **change}
    lines = fingerprint.floor_problems(DRIVE_SCENARIO, summary)
    assert len(lines) == 1 and f"：{name} が" in lines[0] and "drive_900" in lines[0]


def test_fingerprint_floor_of_a_missing_item_or_of_no_summary_is_not_met():
    summary = fingerprint.summary_of(WALL_SCENARIO)
    without = {key: value for key, value in summary.items() if key != "reverse_count"}
    assert len(fingerprint.floor_problems(WALL_SCENARIO, without)) == 1
    for nothing in (None, [], "summary", {}):
        assert len(fingerprint.floor_problems(WALL_SCENARIO, nothing)) == len(WALL_SCENARIO.floors)
    assert fingerprint.floor_problems(NO_SCRIPT_SCENARIO, None) == []  # 下限の無い筋書き


def test_fingerprint_script_scenario_goes_through_segments_with_two_buttons_held():
    # 文字列の集合の順が効きうる所（2個以上のボタンを、同時に押している区間）を、筋書きが通っていること。
    _, script = fingerprint.script_of(SCRIPT_SCENARIO)
    held_sizes = [len(script.frame_at(tick).held) for tick in range(SCRIPT_SCENARIO.ticks)]
    assert held_sizes.count(2) >= 20 and SCRIPT_SCENARIO.ticks >= script.total_ticks


def test_fingerprint_summary_is_repeatable_in_one_process():
    for scenario in fingerprint.SCENARIOS:
        assert fingerprint.summary_of(scenario) == fingerprint.summary_of(scenario) == run_scenario(scenario)


# --- 指紋が、変化を拾うこと ---
@pytest.mark.parametrize("scenario", fingerprint.SCENARIOS, ids=[scenario.name for scenario in fingerprint.SCENARIOS])
def test_fingerprint_one_more_tick_changes_the_summary(scenario):
    base, longer = run_scenario(scenario), run_scenario(scenario, extra_ticks=1)
    assert base != longer
    assert base["tick"] + 1 == longer["tick"] and base["input_digest"] != longer["input_digest"]


@pytest.mark.parametrize("scenario", fingerprint.SCENARIOS, ids=[scenario.name for scenario in fingerprint.SCENARIOS])
@pytest.mark.parametrize("tick", [0, 37, 119])
def test_fingerprint_one_changed_input_changes_the_summary(scenario, tick):
    base, changed = run_scenario(scenario), run_scenario(scenario, change_tick=tick)
    assert base["tick"] == changed["tick"]
    assert base["input_digest"] != changed["input_digest"]


def test_fingerprint_another_seed_changes_the_stream_states():
    base, other = run_scenario(SCRIPT_SCENARIO), run_scenario(SCRIPT_SCENARIO, seed=1)
    assert base["seed"] == 0 and other["seed"] == 1
    assert base["rng_ai"] != other["rng_ai"]
    assert base["tick"] == other["tick"] and base["input_digest"] == other["input_digest"]  # 入力の側は、種に頼らない


def test_fingerprint_the_scenarios_have_different_summaries():
    summaries = {name: entry["summary"] for name, entry in current().items()}
    no_script, drive, wall, lap, akane = (summaries[name] for name in ("no_script_120", "drive_900", "wall_780", "lap_2700", "akane_2400"))
    assert len({summary["input_digest"] for summary in summaries.values()}) == len(fingerprint.SCENARIOS) == 7
    assert no_script == input_reference.sim_summary(None, 120)
    neutral = input_reference.make_sim()
    for _ in range(120):
        neutral.step(NEUTRAL)
    assert no_script == neutral.summary()
    # 台本なしの筋書きでは、車は、スタート位置から動かない。走る筋書きと壁の筋書きでは、車の項目が、大きく動く。
    assert (no_script["x_mm"], no_script["odometer_mm"], no_script["top_speed_mm_s"]) == (60000, 0, 0)
    assert drive["odometer_mm"] > 200_000 and drive["z_mm"] > 50_000 and wall["reverse_count"] == 1
    # ラップと、過給（ターボの車）の項目も、0でない値を通る。
    assert lap["laps"] == 1 and lap["last_lap_ms"] == lap["best_lap_ms"] > 30_000 and lap["boost_e3"] > 0 < akane["boost_e3"]


def test_fingerprint_a_changed_input_moves_the_car_items_of_the_drive_scenario():
    # 運転役の台本の途中で、入力を1つ変える（コーナーの手前の、ブレーキの1 tickを、全開のアクセルに替える）。入力の要約値だけでなく、
    # 車の項目も変わる（止まったままの筋書きでは、何を変えても、車の項目が動かない）。
    _, script = fingerprint.script_of(DRIVE_SCENARIO)
    braking = next(tick for tick in range(300, 900) if script.frame_at(tick).brake_digital)
    base, changed = run_scenario(DRIVE_SCENARIO), run_scenario(DRIVE_SCENARIO, change_tick=braking)
    moved = {name for name in base if base[name] != changed[name]}
    assert {"input_digest", "x_mm", "z_mm", "s_mm", "odometer_mm"} <= moved


# --- 比べ方 ---
def test_fingerprint_diff_names_the_item_and_the_old_and_new_values():
    recorded = {"tick": 120, "input_digest": 5, "seed": 0, "rng_ai": "00000000000000aa"}
    assert fingerprint.diff_values(recorded, dict(recorded), "s") == []
    lines = fingerprint.diff_values(recorded, {**recorded, "input_digest": 6}, "筋書き script_120 の要約")
    assert lines == ["筋書き script_120 の要約.input_digest: 5 から 6 へ変わった"]
    assert len(fingerprint.diff_values(recorded, {**recorded, "cars": 1}, "s")) == 1  # 足した項目
    assert len(fingerprint.diff_values(recorded, {"tick": 120}, "s")) == 3  # 消えた項目
    assert len(fingerprint.diff_values({"flag": 1}, {"flag": True}, "s")) == 1  # 1 と true を、同じに見ない


def test_fingerprint_scenario_comparison_reports_added_removed_and_changed_scenarios():
    current = fingerprint.current_scenarios()
    name = SCRIPT_SCENARIO.name
    assert fingerprint.compare_scenarios(current, current) == []
    assert len(fingerprint.compare_scenarios({key: value for key, value in current.items() if key != name}, current)) == 1
    assert len(fingerprint.compare_scenarios({**current, "extra": current[name]}, current)) == 1
    longer = {**current, name: {**current[name], "ticks": 121}}
    assert any("ticks" in line for line in fingerprint.compare_scenarios(longer, current))
    moved = {**current, name: {**current[name], "summary": {**current[name]["summary"], "rng_ai": "0" * 16}}}
    lines = fingerprint.compare_scenarios(moved, current)
    assert len(lines) == 1 and name in lines[0] and "rng_ai" in lines[0]


# --- ふるまいの写しの読み書き（一時の置き場で） ---
def write_snapshots(root, fingerprint_text=None, schema_text=None) -> None:
    folder = root / "tests" / "snapshots"
    folder.mkdir(parents=True, exist_ok=True)
    if fingerprint_text is not None:
        (folder / "fingerprint.json").write_text(fingerprint_text, encoding="utf-8")
    if schema_text is not None:
        (folder / "profile_schema.json").write_text(schema_text, encoding="utf-8")


def last_line(capsys) -> str:
    return capsys.readouterr().out.strip().splitlines()[-1]


def test_fingerprint_update_writes_the_four_snapshots_and_names_what_changed(tmp_path, capsys):
    assert fingerprint.update(tmp_path) == 0
    assert "updated=4 changed=fingerprint.json,profile_schema.json,replay.json,data_versions.json" in last_line(capsys)
    written = fingerprint.read_fingerprint_snapshot(tmp_path)
    assert written["scenarios"] == fingerprint.current_scenarios() and written["environment"] == fingerprint.environment()
    assert fingerprint.read_schema_snapshot(tmp_path) == fingerprint.current_schema()
    assert replay_snapshot.read_snapshot(tmp_path) == fingerprint.current_replays()
    assert data_versions.read_snapshot(tmp_path) == data_versions.current()
    # もう一度書いても、変わらない。
    assert fingerprint.update(tmp_path) == 0
    assert "updated=4 changed=none" in last_line(capsys)
    # 1つだけが古ければ、その名だけを出す。鍵ごとになる前の、古い形の一覧も、書き直す。
    write_snapshots(tmp_path, schema_text=json.dumps({"version": 1, "fields": {}}))
    assert fingerprint.update(tmp_path) == 0
    assert "updated=4 changed=profile_schema.json" in last_line(capsys)
    assert fingerprint.check(tmp_path) == 0
    assert "replays=3 problems=0 env=same" in last_line(capsys)


def test_fingerprint_snapshot_files_explain_themselves(tmp_path, capsys):
    fingerprint.update(tmp_path)
    capsys.readouterr()
    for rel, words in (
        (fingerprint.FINGERPRINT_SNAPSHOT, "単独のコミット"), (fingerprint.SCHEMA_SNAPSHOT, "単独のコミット"), (replay_snapshot.SNAPSHOT, "単独のコミット"),
        (data_versions.SNAPSHOT, "同じコミットに入れてよい"),
    ):
        data = json.loads((tmp_path / rel).read_text(encoding="utf-8"))
        assert "tools/fingerprint.py --update" in data["_notes"] and words in data["_notes"]


def changed_version(table: str, ident: str, **changes) -> dict:
    """いまのデータの版の値の、1つの車かコースだけを替えたもの。"""
    now = data_versions.current()
    return {**now, table: {**now[table], ident: {**now[table][ident], **changes}}}


@pytest.mark.parametrize("table, ident", [("cars", "kazane"), ("tracks", "akane_short")])
def test_fingerprint_update_writes_nothing_when_a_value_changed_and_the_data_version_did_not(tmp_path, capsys, table, ident):
    # 走りに効く値が変わったのに、版が同じ（か、下がっている）。写しだけを新しくすると、上げ忘れが見えなくなるので、4つとも、何も書かずに1。
    fingerprint.update(tmp_path)
    write_snapshots(tmp_path, schema_text="{}")  # 書けば変わるもの
    before = {path.name: path.read_bytes() for path in (tmp_path / "tests" / "snapshots").iterdir()}
    now = data_versions.current()[table][ident]["data_version"]
    for version in (now, now - 1):
        capsys.readouterr()
        assert fingerprint.update(tmp_path, versions=changed_version(table, ident, digest="0" * 16, data_version=version)) == 1
        out = capsys.readouterr().out
        assert "updated=0 reason=version_not_raised versions=1" in out.strip().splitlines()[-1] and f"{table}.{ident}: " in out and "版を上げ忘れている" in out
        assert {path.name: path.read_bytes() for path in (tmp_path / "tests" / "snapshots").iterdir()} == before
    # 版を上げてあれば、書く。
    raised = changed_version(table, ident, digest="0" * 16, data_version=now + 1)
    assert fingerprint.update(tmp_path, versions=raised) == 0
    assert "updated=4 changed=profile_schema.json,data_versions.json" in last_line(capsys) and data_versions.read_snapshot(tmp_path) == raised


def test_fingerprint_update_names_the_key_whose_items_changed_without_a_new_format_version(tmp_path, capsys):
    # 保存する項目が変わったのに、形式バージョンが同じ。人にHTMLを渡す前の鍵なら上げなくてよいので、書くが、黙って通さない。
    now = fingerprint.current_schema()
    volume = now["settings"]["items"]["sfx_volume"]
    older = {name: value for name, value in now["settings"]["items"].items() if name != "view"}
    same = now["settings"]["version"]
    for items, version, named in (
        ({**now["settings"]["items"], "sfx_volume": {**volume, "max": volume["max"] + 2}}, same, True),  # 範囲
        (older, same, True), (older, same + 1, True),  # 項目を足した（写しの形式バージョンのほうが、上のときも）
        (older, same - 1, False),  # 上げてある
        (now["settings"]["items"], same - 1, False),  # 形式バージョンだけ
    ):
        write_snapshots(tmp_path, schema_text=json.dumps({"keys": {**now, "settings": {"version": version, "items": items}}}))
        capsys.readouterr()
        assert fingerprint.update(tmp_path) == 0 and fingerprint.read_schema_snapshot(tmp_path) == now
        out = capsys.readouterr().out
        assert (" same_format_version=settings" in out.strip().splitlines()[-1]) is named and ("保存の鍵 settings: 項目が変わった" in out) is named
    # 写しが無いか、鍵が増えただけなら、知らせない。
    (tmp_path / fingerprint.SCHEMA_SNAPSHOT).unlink()
    assert fingerprint.update(tmp_path) == 0 and "same_format_version" not in last_line(capsys)
    write_snapshots(tmp_path, schema_text=json.dumps({"keys": {"settings": now["settings"]}}))
    assert fingerprint.update(tmp_path) == 0 and "same_format_version" not in last_line(capsys)


@pytest.mark.parametrize("missing", ["fingerprint.json", "profile_schema.json", "replay.json"])
def test_fingerprint_check_with_a_missing_snapshot_is_2_and_writes_nothing(tmp_path, capsys, missing):
    fingerprint.update(tmp_path)
    (tmp_path / "tests" / "snapshots" / missing).unlink()
    assert fingerprint.check(tmp_path) == 2
    line = last_line(capsys)
    assert "reason=no_snapshot" in line and f"missing={missing}" in line
    assert not (tmp_path / "tests" / "snapshots" / missing).exists()  # 黙って作らない


@pytest.mark.parametrize("text", ["{not json", "[]", "{}", '{"environment": {}, "scenarios": []}', '{"environment": {}, "scenarios": {"a": 1}}'])
def test_fingerprint_unreadable_fingerprint_snapshot_reads_as_none(tmp_path, text):
    write_snapshots(tmp_path, fingerprint_text=text)
    assert fingerprint.read_fingerprint_snapshot(tmp_path) is None


@pytest.mark.parametrize("text", [
    "{not json", "[]", "{}", '{"version": 1, "fields": {}}', '{"keys": {}}', '{"keys": []}', '{"keys": {"settings": []}}',
    '{"keys": {"settings": {"version": "1", "items": {}}}}', '{"keys": {"settings": {"version": 1, "items": []}}}', '{"keys": {"settings": {"version": true, "items": {}}}}',
])
def test_fingerprint_unreadable_schema_snapshot_reads_as_none(tmp_path, text):
    write_snapshots(tmp_path, schema_text=text)
    assert fingerprint.read_schema_snapshot(tmp_path) is None


def test_fingerprint_check_fails_on_a_world_change_and_names_it(tmp_path, capsys):
    fingerprint.update(tmp_path)
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["scenarios"]["script_120"]["summary"]["input_digest"] += 1
    path.write_text(json.dumps(data), encoding="utf-8")
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 1
    out = capsys.readouterr().out
    assert "筋書き script_120 の要約.input_digest" in out and "環境が変わった" not in out
    assert "problems=1 failed=world env=same" in out.strip().splitlines()[-1]


def test_fingerprint_a_scenario_that_cannot_run_is_2_but_the_rest_is_still_compared(tmp_path, capsys, monkeypatch):
    # 終わらない壁の手順（向きが変わらない）。台本を作れない筋書きが1本あっても、残りの筋書きと、保存する項目は照らす。
    monkeypatch.setattr(scripted, "WALL_PHASES", tuple((name, NEUTRAL, done) for name, _, done in scripted.WALL_PHASES))
    never = fingerprint.Scenario("never", scripted.WallRecipe("never", input_reference.tool_start()))
    lost = fingerprint.Scenario("lost", scripted.FileRecipe(tmp_path / "no_such_script.json", input_reference.tool_start(), 120))
    assert fingerprint.update(tmp_path, (SCRIPT_SCENARIO,)) == 0
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["scenarios"]["never"] = data["scenarios"]["script_120"]  # 写しにはある。「いまは無い」とは、数えない
    path.write_text(json.dumps(data), encoding="utf-8")
    fields = fingerprint.field_count(fingerprint.current_schema())
    capsys.readouterr()
    assert fingerprint.check(tmp_path, (SCRIPT_SCENARIO, never)) == 2
    out = capsys.readouterr().out
    assert "stuck in 'turn'" in out and f"scenarios=1 fields={fields} replays=0 problems=0 unmade=never reason=steps_not_finished env=same" in out.strip().splitlines()[-1]
    # 残りの筋書きの違いも、出す。終了コードは、2のまま。読めない台本は、別の理由の語（混ざっていれば、こちら）。
    data["scenarios"]["script_120"] = {**data["scenarios"]["script_120"], "ticks": 121}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert fingerprint.check(tmp_path, (never, SCRIPT_SCENARIO, lost)) == 2
    out = capsys.readouterr().out
    assert "筋書き script_120.ticks" in out and "problems=1 failed=world unmade=never,lost reason=script_unreadable" in out.strip().splitlines()[-1]
    # 取り直しは、1本でも回せなければ、何も書かない。
    before = path.read_text(encoding="utf-8")
    assert fingerprint.update(tmp_path, (SCRIPT_SCENARIO, never)) == 2
    assert "updated=0 unmade=never reason=steps_not_finished" in last_line(capsys) and path.read_text(encoding="utf-8") == before


def test_fingerprint_scenario_for_a_run_passes_over_a_scenario_that_cannot_run(monkeypatch):
    # 道具 run が、手で渡された長さの回に当たる筋書きを探すとき、壁の手順が終わらなくても、止まらない。
    monkeypatch.setattr(scripted, "WALL_PHASES", tuple((name, NEUTRAL, done) for name, _, done in scripted.WALL_PHASES))
    start = input_reference.tool_start()
    never = fingerprint.Scenario("never", scripted.WallRecipe("never again", start))
    with pytest.raises(scripted.StepsNotFinished):
        never.ticks
    value = fingerprint.script_of(SCRIPT_SCENARIO)[0]
    assert fingerprint.scenario_for(value, 120, start, (never, SCRIPT_SCENARIO)) is SCRIPT_SCENARIO
    assert fingerprint.scenario_for(value, 300, start, (never, SCRIPT_SCENARIO)) is None


def test_fingerprint_check_fails_on_a_schema_change_and_names_it(tmp_path, capsys):
    fingerprint.update(tmp_path)
    path = tmp_path / fingerprint.SCHEMA_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["keys"]["settings"]["items"]["view"]
    data["keys"]["controls"]["items"]["analog_levels"]["max"] = 7  # 範囲だけの違いも、拾う
    path.write_text(json.dumps(data), encoding="utf-8")
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 1
    out = capsys.readouterr().out
    assert "settings.view" in out and "controls.analog_levels" in out
    assert "problems=2 failed=schema env=same" in out.strip().splitlines()[-1]


def test_fingerprint_check_passes_when_only_the_environment_changed(tmp_path, capsys):
    fingerprint.update(tmp_path)
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["environment"]["python"] = "3.12.0"
    data["environment"]["math"]["atan2"] = "f" * 16
    path.write_text(json.dumps(data), encoding="utf-8")
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 0  # 環境の値だけの違いでは、落とさない
    out = capsys.readouterr().out
    assert "problems=0 env=changed" in out.strip().splitlines()[-1]
    assert "環境：" in out and "環境が変わった" not in out  # 何が違うかは出す


def test_fingerprint_check_says_the_environment_changed_first_when_the_world_differs_too(tmp_path, capsys):
    fingerprint.update(tmp_path)
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["environment"]["math"]["sin"] = "0" * 16
    data["scenarios"]["no_script_120"]["summary"]["input_digest"] += 1
    path.write_text(json.dumps(data), encoding="utf-8")
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 1
    lines = [line for line in capsys.readouterr().out.strip().splitlines() if line.strip()]
    assert "環境が変わった" in lines[0]  # 先に出す
    assert any("筋書き no_script_120 の要約.input_digest" in line for line in lines[1:])
    assert "problems=1 failed=world env=changed" in lines[-1]


def with_an_unmet_floor() -> tuple:
    """筋書きの一覧の、台本なしの筋書きに、満たせない下限（止まったままの車に、走った距離1 mm以上）を足したもの。"""
    stuck = dataclasses.replace(NO_SCRIPT_SCENARIO, floors=(("odometer_mm", ">=", 1),))
    return tuple(stuck if scenario is NO_SCRIPT_SCENARIO else scenario for scenario in fingerprint.SCENARIOS)


def test_fingerprint_check_fails_on_an_unmet_floor_even_when_the_snapshot_is_the_same(tmp_path, capsys):
    fingerprint.update(tmp_path)
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 0
    assert fingerprint.check(tmp_path, with_an_unmet_floor()) == 1  # 写しと同じでも、走行が成り立っていなければ、落とす
    out = capsys.readouterr().out
    assert "筋書き no_script_120 の走行の下限：odometer_mm が 0（>= 1 のはず）" in out
    assert "scenarios=7 fields=10 replays=3 problems=1 failed=floor env=same" in out.strip().splitlines()[-1]


def test_fingerprint_update_writes_nothing_when_a_floor_is_not_met(tmp_path, capsys):
    # 走行が成り立っていない筋書きの要約を、写しにしない。何も書かずに、1。
    assert fingerprint.update(tmp_path, with_an_unmet_floor()) == 1
    out = capsys.readouterr().out
    assert "updated=0 reason=floor_not_met floors=1" in out.strip().splitlines()[-1] and "no_script_120" in out
    assert not (tmp_path / "tests").exists()
    # 前の写しがあれば、そのまま残す（どれも、書き換えない）。
    assert fingerprint.update(tmp_path) == 0
    before = {rel: (tmp_path / rel).read_bytes() for rel in (fingerprint.FINGERPRINT_SNAPSHOT, fingerprint.SCHEMA_SNAPSHOT, replay_snapshot.SNAPSHOT)}
    (tmp_path / fingerprint.SCHEMA_SNAPSHOT).write_text(json.dumps({"version": 1, "fields": {}}), encoding="utf-8")
    stale = (tmp_path / fingerprint.SCHEMA_SNAPSHOT).read_bytes()
    capsys.readouterr()
    assert fingerprint.update(tmp_path, with_an_unmet_floor()) == 1
    assert "reason=floor_not_met" in last_line(capsys)
    assert all((tmp_path / rel).read_bytes() == before[rel] for rel in (fingerprint.FINGERPRINT_SNAPSHOT, replay_snapshot.SNAPSHOT))
    assert (tmp_path / fingerprint.SCHEMA_SNAPSHOT).read_bytes() == stale  # 保存する項目の一覧の写しも、書かない


def test_fingerprint_check_never_rewrites_the_snapshots(tmp_path, capsys):
    fingerprint.update(tmp_path)
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["scenarios"]["script_120"]["summary"]["tick"] = 119
    path.write_text(json.dumps(data), encoding="utf-8")
    before = {rel: (tmp_path / rel).read_bytes() for rel in (fingerprint.FINGERPRINT_SNAPSHOT, fingerprint.SCHEMA_SNAPSHOT, replay_snapshot.SNAPSHOT)}
    assert fingerprint.check(tmp_path) == 1
    capsys.readouterr()
    assert {rel: (tmp_path / rel).read_bytes() for rel in before} == before


def test_fingerprint_tool_has_one_update_switch_and_check_does_not_take_it(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(fingerprint, "update", lambda: calls.append("update") or 0)
    monkeypatch.setattr(fingerprint, "check", lambda: calls.append("check") or 0)
    monkeypatch.setattr(sys, "argv", ["fingerprint.py"])
    assert fingerprint.main() == 0
    monkeypatch.setattr(sys, "argv", ["fingerprint.py", "--update"])
    assert fingerprint.main() == 0
    assert calls == ["check", "update"]


# --- 録ったリプレイの写し ---
REPLAYED = ("wall_780", "lap_2700", "akane_2400")  # 設計2.3の3本（筋書きの一覧の順）
WALL_ONLY = (WALL_SCENARIO,)  # 写しの読み書きと、版の決まりだけを見るときの、筋書きの一覧（いちばん短い1本。時間のため）


def recorded_replays() -> dict:
    """いまのリポジトリの、録ったリプレイの写し。無ければ、失敗にする（黙って作らない）。"""
    found = replay_snapshot.read_snapshot(ROOT)
    assert found is not None, f"{replay_snapshot.SNAPSHOT} が無いか、読めない。黙って作らない"
    return found


def edit_replays(root, change) -> None:
    """一時の置き場の、リプレイの写しを読んで、change で書き換える。"""
    path = root / replay_snapshot.SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def another_shape(monkeypatch, form: tuple) -> None:
    """いまのコードの、形の表（舵の刻みと、旗のビット1つ）と、形式バージョンだけを替える。録る値は、変わらない（量子化は、読み込みのときに表から作ってある）。"""
    layout = copy.deepcopy(replay.LAYOUT)
    layout["sample"][5]["step"] = 4
    layout["bits"]["flags"]["horn"] = 9
    monkeypatch.setattr(replay, "LAYOUT", layout)
    monkeypatch.setattr(replay, "FORMAT", form)


def test_fingerprint_replays_match_the_snapshot():
    # 録る係か、量子化か、形の表を変えると、ここが落ちる。意図した変更なら、形の表なら版を上げてから、単独のコミットで、理由を添えて、取り直す。
    recorded, now = recorded_replays(), fingerprint.current_replays()
    assert replay_snapshot.compare(recorded, now) == [] and recorded == now


def test_fingerprint_replay_snapshot_holds_the_three_scenarios_of_the_design_and_the_shape():
    recorded = recorded_replays()
    assert tuple(scenario.name for scenario in fingerprint.SCENARIOS if scenario.replay) == REPLAYED and sorted(recorded["scenarios"]) == sorted(REPLAYED)
    assert tuple(recorded["format"]) == replay.FORMAT and recorded["layout"] == replay.LAYOUT
    for name in REPLAYED:
        scenario, entry = fingerprint.scenario_named(name), recorded["scenarios"][name]
        assert set(entry) == set(replay_snapshot.ENTRY_KEYS) and entry["count"] == scenario.ticks // 3 + 1  # 頭を捨てていない
        assert (entry["track"]["id"], [car["car_id"] for car in entry["cars"]]) == (scenario.start.track, [scenario.start.car]) and set(entry["head"]) == set(replay.Head._fields)
        assert entry["events"] and all(len(event) == 6 and all(type(part) is int for part in event) for event in entry["events"])
    # 3本を合わせて、周の始まり、ラップ、接触を通る。
    assert {event[2] for entry in recorded["scenarios"].values() for event in entry["events"]} == {replay.START, replay.LAP, replay.CONTACT}


@pytest.mark.parametrize("text", [
    "{not json", "[]", "{}", '{"format": [0, 1], "layout": {"a": 1}}', '{"format": [0], "layout": {"a": 1}, "scenarios": {}}', '{"format": [0, true], "layout": {"a": 1}, "scenarios": {}}',
    '{"format": [0, 1], "layout": {}, "scenarios": {}}', '{"format": [0, 1], "layout": {"a": 1}, "scenarios": []}', '{"format": [0, 1], "layout": {"a": 1}, "scenarios": {"wall_780": {"count": 5}}}',
])
def test_fingerprint_broken_replay_snapshot_is_2_and_is_not_rewritten(tmp_path, capsys, text):
    fingerprint.update(tmp_path, WALL_ONLY)
    path = tmp_path / replay_snapshot.SNAPSHOT
    path.write_text(text, encoding="utf-8")
    capsys.readouterr()
    assert replay_snapshot.read_snapshot(tmp_path) is None and fingerprint.check(tmp_path) == 2
    assert "scenarios=0 fields=0 replays=0 reason=no_snapshot missing=replay.json" in last_line(capsys) and path.read_text(encoding="utf-8") == text


def test_fingerprint_check_fails_on_a_replay_change_and_names_the_scenario_and_the_item(tmp_path, capsys):
    fingerprint.update(tmp_path)

    def change(data: dict) -> None:
        lap, wall, akane = (data["scenarios"][name] for name in ("lap_2700", "wall_780", "akane_2400"))
        lap["events"][1][5] += 1  # ラップが、1 ms違う
        lap["content_crc"] += 1
        wall["events"].append([200, 0, 6, 0, 0, 0])  # いまは無い、出来事
        wall["head"]["lap_valid"] = 1  # 1 と true を、同じに見ない
        akane["grid"]["step_x_um"] -= 1
        akane["cars"][0]["paint"] = "blue"

    edit_replays(tmp_path, change)
    capsys.readouterr()
    assert fingerprint.check(tmp_path) == 1
    out = capsys.readouterr().out
    lap_ms = fingerprint.replay_of(LAP_SCENARIO).events[1].b
    for words in (
        "筋書き lap_2700 のリプレイ.events[1]: [", f", {lap_ms + 1}] から [", "筋書き lap_2700 のリプレイ.content_crc: ", "筋書き wall_780 のリプレイ.events[1]: リプレイの写しにあるが、いまは無い",
        "筋書き wall_780 のリプレイ.head.lap_valid: 1 から True へ", "筋書き akane_2400 のリプレイ.grid.step_x_um: ", "筋書き akane_2400 のリプレイ.cars[0].paint: 'blue' から 'silver' へ",
    ):
        assert words in out, words
    assert "環境が変わった" not in out and "replays=3 problems=6 failed=replay env=same" in out.strip().splitlines()[-1]


def test_fingerprint_check_says_the_environment_changed_first_when_only_a_replay_differs(tmp_path, capsys):
    fingerprint.update(tmp_path, WALL_ONLY)
    path = tmp_path / fingerprint.FINGERPRINT_SNAPSHOT
    data = json.loads(path.read_text(encoding="utf-8"))
    data["environment"]["math"]["log"] = "0" * 16
    path.write_text(json.dumps(data), encoding="utf-8")
    edit_replays(tmp_path, lambda data: data["scenarios"]["wall_780"].update(content_crc=1))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, WALL_ONLY) == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert "環境が変わった" in lines[0] and "problems=1 failed=replay env=changed" in lines[-1]


def test_fingerprint_check_names_a_replay_that_is_only_on_one_side(tmp_path, capsys):
    fingerprint.update(tmp_path, WALL_ONLY)
    edit_replays(tmp_path, lambda data: data["scenarios"].update(extra=data["scenarios"].pop("wall_780")))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, WALL_ONLY) == 1
    out = capsys.readouterr().out
    assert "筋書き extra のリプレイ: リプレイの写しにあるが、いまは無い" in out and "筋書き wall_780 のリプレイ: リプレイの写しに無い" in out
    assert "problems=2 failed=replay env=same" in out.strip().splitlines()[-1]


def test_fingerprint_a_replay_of_a_scenario_that_cannot_run_is_not_counted_as_a_difference(tmp_path, capsys, monkeypatch):
    # 壁の手順が終わらない。壁のリプレイは、照らさない（写しにだけある、と数えない）。残りの2本は、照らす。
    fingerprint.update(tmp_path)
    edit_replays(tmp_path, lambda data: data["scenarios"]["lap_2700"].update(count=1))
    monkeypatch.setattr(scripted, "WALL_PHASES", tuple((name, NEUTRAL, done) for name, _, done in scripted.WALL_PHASES))
    never = dataclasses.replace(WALL_SCENARIO, recipe=scripted.WallRecipe("never ends", input_reference.tool_start()))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, tuple(never if scenario is WALL_SCENARIO else scenario for scenario in fingerprint.SCENARIOS)) == 2
    assert "replays=2 problems=1 failed=replay unmade=wall_780 reason=steps_not_finished" in last_line(capsys)


@pytest.mark.parametrize("form", [(0, 1), (0, 0)])
def test_fingerprint_update_writes_nothing_when_the_shape_of_the_replay_changed_and_the_format_did_not(tmp_path, capsys, monkeypatch, form):
    # 形の表が変わったのに、形式バージョンが同じ（か、下がっている）。照らしは1。写しだけを新しくすると、上げ忘れが見えなくなるので、何も書かずに1。
    monkeypatch.setattr(replay, "FORMAT", (0, 1))  # 比べる元。いまの版が上がっても、ここは直さない
    fingerprint.update(tmp_path, WALL_ONLY)
    write_snapshots(tmp_path, schema_text="{}")  # 書けば変わるもの
    before = {path.name: path.read_bytes() for path in (tmp_path / "tests" / "snapshots").iterdir()}
    another_shape(monkeypatch, form)
    capsys.readouterr()
    assert fingerprint.update(tmp_path, WALL_ONLY) == 1
    out = capsys.readouterr().out
    assert "updated=0 reason=version_not_raised versions=1" in out.strip().splitlines()[-1] and f"形式バージョンを上げ忘れている（いま {form[0]}.{form[1]}、写しは 0.1）" in out
    assert "リプレイの形.sample[5 steer].step: 5 から 4 へ変わった" in out and "リプレイの形.bits.flags.horn: リプレイの写しに無い（いま 9）" in out  # どの欄か
    assert {path.name: path.read_bytes() for path in (tmp_path / "tests" / "snapshots").iterdir()} == before
    # 2つの版を、どちらも上げ忘れていれば、2つと数える。
    assert fingerprint.update(tmp_path, WALL_ONLY, changed_version("cars", "kazane", digest="0" * 16)) == 1
    assert "updated=0 reason=version_not_raised versions=2" in last_line(capsys)


def test_fingerprint_a_new_shape_of_the_replay_is_a_difference_until_the_snapshot_is_taken_again(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(replay, "FORMAT", (0, 1))
    fingerprint.update(tmp_path, WALL_ONLY)
    another_shape(monkeypatch, (0, 1))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, WALL_ONLY) == 1
    out = capsys.readouterr().out
    assert "リプレイの形.sample[5 steer].step: " in out and "problems=2 failed=replay env=same" in out.strip().splitlines()[-1]
    # 版を上げれば、書ける。上げただけで、取り直さなければ、照らしは1のまま。
    another_shape(monkeypatch, (0, 2))
    assert fingerprint.check(tmp_path, WALL_ONLY) == 1
    out = capsys.readouterr().out
    assert "リプレイの形式バージョン: [0, 1] から [0, 2] へ変わった" in out and "problems=3 failed=replay env=same" in out.strip().splitlines()[-1]
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0
    assert "updated=4 changed=replay.json" in last_line(capsys) and replay_snapshot.read_snapshot(tmp_path)["format"] == [0, 2]
    assert fingerprint.check(tmp_path, WALL_ONLY) == 0


def test_fingerprint_a_raised_format_alone_is_a_difference_and_can_be_written(tmp_path, capsys, monkeypatch):
    # 表は同じで、版だけを上げた（公開で 1.0 にするとき）。小さいほうの数が下がっても、大きいほうの数が上がっていれば、上がったと見る。
    monkeypatch.setattr(replay, "FORMAT", (0, 3))
    fingerprint.update(tmp_path, WALL_ONLY)
    monkeypatch.setattr(replay, "FORMAT", (1, 0))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, WALL_ONLY) == 1
    out = capsys.readouterr().out
    assert "リプレイの形式バージョン: [0, 3] から [1, 0] へ変わった" in out and "problems=1 failed=replay env=same" in out.strip().splitlines()[-1]
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0 and fingerprint.check(tmp_path, WALL_ONLY) == 0
    # 形の表も一緒に変わっていて、1.0 へ上げた場合も、書ける。
    monkeypatch.setattr(replay, "FORMAT", (0, 3))
    fingerprint.update(tmp_path, WALL_ONLY)
    another_shape(monkeypatch, (1, 0))
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0


def test_fingerprint_update_sees_a_forgotten_format_even_when_the_scenarios_of_the_snapshot_are_broken(tmp_path, capsys, monkeypatch):
    # 筋書きの値だけが壊れた写し。照らしは2で、取り直すことになる。そこで、上げ忘れを見逃さない。版を上げれば、書ける。
    monkeypatch.setattr(replay, "FORMAT", (0, 1))
    fingerprint.update(tmp_path, WALL_ONLY)
    edit_replays(tmp_path, lambda data: data["scenarios"]["wall_780"].pop("grid"))
    broken = (tmp_path / replay_snapshot.SNAPSHOT).read_bytes()
    another_shape(monkeypatch, (0, 1))
    capsys.readouterr()
    assert fingerprint.check(tmp_path, WALL_ONLY) == 2 and "missing=replay.json" in last_line(capsys)
    assert fingerprint.update(tmp_path, WALL_ONLY) == 1 and "reason=version_not_raised versions=1" in last_line(capsys)
    assert (tmp_path / replay_snapshot.SNAPSHOT).read_bytes() == broken
    another_shape(monkeypatch, (0, 2))
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0 and fingerprint.check(tmp_path, WALL_ONLY) == 0


def test_fingerprint_update_says_that_it_could_not_look_for_a_forgotten_format(tmp_path, capsys):
    # 形の表も読めない写しは、書き直す（断ると、直す口が無くなる）。照らせなかったことは、知らせる。
    fingerprint.update(tmp_path, WALL_ONLY)
    assert "照らせなかった" not in capsys.readouterr().out
    (tmp_path / replay_snapshot.SNAPSHOT).write_text("{not json", encoding="utf-8")
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0
    out = capsys.readouterr().out
    assert "形式バージョンの上げ忘れを、照らせなかった" in out and "updated=4 changed=replay.json" in out.strip().splitlines()[-1]
    assert fingerprint.check(tmp_path, WALL_ONLY) == 0


def test_fingerprint_update_makes_the_first_replay_snapshot(tmp_path, capsys):
    # 写しがまだ無いときは、照らす相手が無いので、断らずに書く。
    fingerprint.update(tmp_path, WALL_ONLY)
    (tmp_path / replay_snapshot.SNAPSHOT).unlink()
    capsys.readouterr()
    assert fingerprint.update(tmp_path, WALL_ONLY) == 0 and "updated=4 changed=replay.json" in last_line(capsys)
    assert replay_snapshot.read_snapshot(tmp_path) == fingerprint.current_replays(WALL_ONLY)


# --- 数学関数の試し値 ---
def test_fingerprint_math_probes_are_one_digest_per_function_and_repeatable():
    probes = fingerprint.math_probes()
    assert sorted(probes) == ["atan2", "cos", "exp", "hypot", "sin", "sqrt", "tan"]
    assert probes == fingerprint.math_probes()
    assert len(set(probes.values())) == 7
    assert fingerprint.math_probes(100) != fingerprint.math_probes(101)  # 入力の数を変えると、値が変わる


def test_fingerprint_digest_sees_the_last_bit_of_a_float():
    values = [0.1, 0.2, 0.30000000000000004]
    assert fingerprint.digest_of(values) == fingerprint.digest_of(list(values))
    assert fingerprint.digest_of(values) != fingerprint.digest_of([0.1, 0.2, 0.3])  # 最下位の1ビットの違い
    assert len(fingerprint.digest_of(values)) == 16


def test_fingerprint_environment_python_version_is_three_numbers():
    assert fingerprint.environment()["python"] == ".".join(str(part) for part in sys.version_info[:3])


# --- 文字列の集合の順に頼っていないこと（ハッシュの種を変えた別プロセス） ---
@functools.cache
def run_child(hash_seed: str) -> dict:
    """ハッシュの種を決めた別プロセスで、筋書きを回す。同じ種の結果は、使い回す。"""
    env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-c", CHILD_CODE, str(ROOT / "tools")], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_fingerprint_does_not_depend_on_the_hash_seed():
    # 層の分離の検査は、集合の順への頼りを拾えない。文字列の集合を回した順は、ハッシュの種ごとに変わる。
    # ここで見るのは、別プロセスどうしの比べだけ（指紋の写しとは比べない。比べるのは、下のテスト）。
    results = {seed: run_child(seed) for seed in HASH_SEEDS}
    # (1) 環境変数が、別プロセスへ届いている。
    assert {seed: result["hash_seed"] for seed, result in results.items()} == {seed: seed for seed in HASH_SEEDS}
    # (2) 文字列の集合を回した順が、3通りの間で実際に違う（種が効いている。順が同じなら、下の (3) は何も見ていない）。
    orders = [tuple(results[seed]["set_order"]) for seed in HASH_SEEDS]
    assert all(sorted(order) == sorted(BUTTONS) for order in orders)
    assert len(set(orders)) == len(HASH_SEEDS), f"集合を回した順が、ハッシュの種を変えても同じ：{orders}"
    # 台本が実際に押す組でも、順が変わる。全部のボタンの順が違っても、2個の組の順は、種によっては同じになる（そのときも、(3) は何も見ていない）。
    held_orders = [results[seed]["held_orders"] for seed in HASH_SEEDS]
    assert all(held_orders), "道具の台本が、ボタンを2個以上、同時に押していない"
    assert any(order != held_orders[0] for order in held_orders), f"台本が押す組を回した順が、ハッシュの種を変えても同じ：{held_orders[0][:3]}"
    # (3) それでも、世界の要約は同じ。筋書きは、全部（道具の台本はボタンの集合を通り、運転役の台本と壁の手順は、変速、後退、壁、芝を通る）。
    summaries = [results[seed]["summaries"] for seed in HASH_SEEDS]
    assert list(summaries[0]) == [scenario.name for scenario in fingerprint.SCENARIOS]
    for name in summaries[0]:
        assert summaries[0][name] == summaries[1][name] == summaries[2][name], f"{name}: 世界の要約が、ハッシュの種で変わる（文字列の集合を回した順に頼っている）"


def test_fingerprint_of_another_process_matches_the_snapshot():
    # 別プロセスで回した要約が、指紋の写しとも、このプロセスで回した要約とも同じ。筋書きは、全部。
    summaries = run_child(HASH_SEEDS[0])["summaries"]
    assert len(summaries) == len(fingerprint.SCENARIOS) == 7
    for scenario in fingerprint.SCENARIOS:
        assert summaries[scenario.name] == fingerprint.recorded_summary(snapshot(), scenario), scenario.name
        assert summaries[scenario.name] == fingerprint.summary_of(scenario), scenario.name
