"""道具 check（tools/check.py）の、data の節の関数（data_sets）と、versions の節の関数（tools/data_versions.py）のテスト。一時の置き場（tmp_path）で回す。
data の節は、作り物の表の定義で、versions の節は、実物の車とコースの値から作った写しで見る。

道具を別プロセスで回すこと（実物の定義データを壊すと、`check --only data` が1になること）は、道具 selftest-break が見る。
ここでは、節の関数が、調べた組の数と、問題の一覧を、決めたとおりに返すことを見る。
  件数は、調べた組の数（読み込み検査まで届いた組。問題があった組も数える）。全部の組に問題があっても、0にならない
  （0だと、道具 check は「何も調べていない」の2にする。問題があるのだから、1のはず）。
  警告は、どの組でも、問題として数える（出荷するデータの組も、試験用データを重ねた組も。道具 run の --pack が、
  警告0件を求めるのと、同じ向き）。出荷するデータの組で挙げた警告は、重ねた組で繰り返さない。
  実物の表の定義には、参照が無いので、警告は、作り物の表の定義で起こす。
読み込み検査そのものは tests/test_datadefs.py、ファイルを読む所は tests/test_data_files.py。
"""
import json

import pytest

import check
import data_versions
import input_reference
from conftest import ROOT
from cp_core.datadefs import ONE_ENTRY, ONE_TABLE, DataError, Ident, Label, Ref, TableDef

# 作り物の表の定義。車が、音を参照する。参照されていない音は、警告になる。
TABLES = {
    "sounds": TableDef(ONE_TABLE, {"id": Ident(), "name": Label(14)}),
    "cars": TableDef(ONE_TABLE, {"id": Ident(), "name": Label(14), "sound": Ref("sounds")}),
    "tracks": TableDef(ONE_ENTRY, {"id": Ident(), "name": Label(14)}),
}
SOUND = {"id": "eng_na", "name": "ENGINE"}
CAR = {"id": "kazane", "name": "KAZANE", "sound": "eng_na"}
TRACK = {"id": "test_loop", "name": "TEST LOOP"}


def write(path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if type(value) is str else json.dumps(value), encoding="utf-8")


def places(tmp_path, sounds=None, cars=None, packs=None) -> tuple:
    """一時の置き場と、試験用データの根を作る。packs は {名: {相対の名: 中身}}。返すのは (置き場, 試験用データの根)。"""
    data, root = tmp_path / "data", tmp_path / "testpacks"
    write(data / "sounds.json", {"sounds": [SOUND] if sounds is None else sounds})
    write(data / "cars.json", {"cars": [CAR] if cars is None else cars})
    write(data / "tracks" / "test_loop.json", TRACK)
    for name, files in (packs or {}).items():
        (root / name).mkdir(parents=True, exist_ok=True)
        for rel, value in files.items():
            write(root / name / rel, value)
    return data, root


def test_check_tool_clean_data_counts_the_shipped_set_and_every_pack(tmp_path):
    more = {"cars.json": {"cars": [{"id": "wide", "name": "W" * 14, "sound": "eng_na"}]}}
    data, root = places(tmp_path, packs={"extreme": more, "other": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}})
    assert check.data_sets(data, root, TABLES) == (3, [])  # 出荷するデータと、試験用データ2つ


def test_check_tool_no_pack_directory_still_counts_the_shipped_set(tmp_path):
    # 試験用データは、あるだけ調べる。0個でもよい（根が無くても、空でも）。
    data, root = places(tmp_path)
    assert not root.exists()
    assert check.data_sets(data, root, TABLES) == (1, [])
    root.mkdir()
    assert check.data_sets(data, root, TABLES) == (1, [])


def test_check_tool_warning_in_the_shipped_data_is_counted_as_a_problem(tmp_path):
    # どこからも参照されていない定義。読み込みは通る（警告）。道具 check は、問題に数える。
    data, root = places(tmp_path, sounds=[SOUND, {"id": "sfx_unused", "name": "UNUSED"}])
    assert check.data_sets(data, root, TABLES) == (1, ["(shipped) warning: sounds.sfx_unused: defined but never referenced"])


def test_check_tool_warning_only_in_a_pack_set_is_counted_as_a_problem(tmp_path):
    # 試験用データが足した、参照されていない定義も、問題に数える。同じ試験用データで、道具 run の --pack は、警告0件を
    # 求めて落ちる（tests/test_data_reference.py）。check だけが通る、という食い違いを作らない。
    pack = {"sounds.json": {"sounds": [{"id": "sfx_trial", "name": "TRIAL"}]}}
    data, root = places(tmp_path, packs={"trial": pack, "fine": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}})
    assert check.data_sets(data, root, TABLES) == (3, ["(trial) warning: sounds.sfx_trial: defined but never referenced"])


def test_check_tool_warning_of_the_shipped_data_is_not_repeated_in_a_pack_set(tmp_path):
    # 出荷するデータの組で挙げた警告は、試験用データを重ねた組で、もう1度は挙げない。重ねた組で増えた警告だけを、その名で挙げる。
    more = {"sounds.json": {"sounds": [{"id": "sfx_trial", "name": "TRIAL"}]}}
    uses = {"cars.json": {"cars": [{"id": "second", "name": "SECOND", "sound": "sfx_unused"}]}}
    data, root = places(
        tmp_path, sounds=[SOUND, {"id": "sfx_unused", "name": "UNUSED"}],
        packs={"fine": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}, "more": more, "uses": uses},
    )
    assert check.data_sets(data, root, TABLES) == (4, [
        "(shipped) warning: sounds.sfx_unused: defined but never referenced",
        "(more) warning: sounds.sfx_trial: defined but never referenced",
    ])  # uses は、参照を足して、出荷するデータの警告を消す。何も挙げない


def test_check_tool_problems_of_the_shipped_data_are_listed_once(tmp_path):
    # 出荷するデータの問題は、出荷するデータの組で1度だけ挙げる（試験用データを重ねた組で、同じ行を繰り返さない）。
    cars = [{**CAR, "nmae": "X"}, {"id": "second", "name": "K" * 15, "sound": "nobody"}]
    data, root = places(tmp_path, cars=cars, packs={"extreme": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}})
    assert check.data_sets(data, root, TABLES) == (2, [
        "(shipped) cars.json:cars[0].nmae: unknown key",
        f"(shipped) cars.json:cars[1].name: '{'K' * 15}' is 15 characters (at most 14)",
        "(shipped) cars.json:cars[1].sound: no sounds with id 'nobody'",
    ])


def test_check_tool_problems_of_a_pack_are_listed_under_its_name(tmp_path):
    bad = {"cars.json": {"cars": [{"id": "kazane", "name": "カザネ", "sound": "eng_na"}]}, "notes.txt": "x"}
    data, root = places(tmp_path, packs={"broken": bad, "fine": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}})
    assert check.data_sets(data, root, TABLES) == (3, [
        "(broken) testpacks/broken/notes.txt: unknown file (no table reads this name)",
        "(broken) testpacks/broken/cars.json:cars[0].name: 'カザネ' has characters outside printable ASCII",
    ])


def test_check_tool_count_is_the_number_of_sets_even_when_every_set_has_problems(tmp_path):
    # 全部の組に問題がある。件数は、調べた組の数（2）。0にしない（0だと、道具 check は、1でなく2を返してしまう）。
    pack = {"cars.json": {"cars": [{"id": "wide", "name": "W" * 15, "sound": "eng_na"}]}}
    data, root = places(tmp_path, cars=[{**CAR, "nmae": "X"}], packs={"extreme": pack})
    count, problems = check.data_sets(data, root, TABLES)
    assert count == 2
    assert problems == [
        "(shipped) cars.json:cars[0].nmae: unknown key",
        f"(extreme) testpacks/extreme/cars.json:cars[0].name: '{'W' * 15}' is 15 characters (at most 14)",
    ]
    # 置き場そのものが無くても、出荷するデータの組は、読み込み検査まで届く（表のファイルが無い、という問題になる）。
    count, problems = check.data_sets(tmp_path / "no_such_data", tmp_path / "no_such_packs", TABLES)
    assert count == 1 and problems == ["(shipped) sounds.json: missing file", "(shipped) cars.json: missing file", "(shipped) tracks/: no entry files"]


def test_check_tool_pack_that_cannot_be_overlaid_is_a_problem_and_not_a_set(tmp_path):
    # 空の置き場、名の字が違う置き場、根の直下のファイル。黙って飛ばさない。読み込み検査まで届かないので、組には数えない。
    data, root = places(tmp_path, packs={"fine": {"tracks/extra.json": {"id": "extra", "name": "EXTRA"}}})
    (root / "empty" / "tracks").mkdir(parents=True)
    write(root / "Bad Name" / "cars.json", {"cars": [CAR]})
    write(root / "readme.txt", "x")
    count, problems = check.data_sets(data, root, TABLES)
    assert count == 2  # 出荷するデータと、fine
    assert len(problems) == 3
    assert problems[0].startswith("testpacks/Bad Name: 重ねられない：") and "bad test pack name" in problems[0]
    assert problems[1].startswith("testpacks/empty: 重ねられない：") and "has no files" in problems[1]
    assert problems[2].startswith("testpacks/readme.txt: 試験用データの置き場（ディレクトリ）でない")


def test_check_tool_real_data_section_passes_and_counts_the_real_sets():
    # いまのリポジトリ。出荷するデータと、testpacks/ の下の全部の試験用データ。
    packs = sorted(path.name for path in (ROOT / "testpacks").iterdir() if path.is_dir())
    assert "extreme" in packs
    assert check.data() == (1 + len(packs), [])
    assert check.SECTIONS["data"] is check.data and list(check.SECTIONS)[-2:] == ["data", "versions"]


# --- データの版の見張り（versions の節。tools/data_versions.py） ---
DATA = input_reference.load_data()
CAR_ENTRY, TRACK_ENTRY = DATA.entry("cars", "kazane"), DATA.entry("tracks", "akane_short")
# 走りに効く値の、見本の変え方。鍵ごとに1つずつ、要約に入っていることを見る。
CAR_KEYS = ["body", "steering", "engine", "drivetrain", "lsd", "tires", "suspension", "brakes", "aero", "rest", "outputs", "setup"]
TRACK_KEYS = ["layout", "table", "surfaces", "wall", "line", "grid", "checkpoints_s_m", "sides_default", "sides", "ideal", "control_points"]


def write_versions(root, versions) -> None:
    write(root / data_versions.SNAPSHOT, versions)


def edited_version(table: str, ident: str, **changes) -> dict:
    """いまの値の、1つの車かコースだけを替えたもの。"""
    now = data_versions.current()
    return {**now, table: {**now[table], ident: {**now[table][ident], **changes}}}


@pytest.mark.parametrize("table, entry, keys", [("cars", CAR_ENTRY, CAR_KEYS), ("tracks", TRACK_ENTRY, TRACK_KEYS)])
def test_check_tool_versions_digest_leaves_out_only_the_named_keys(table, entry, keys):
    # 項目の鍵は、要約に入るか、除くかの、どちらか。除く鍵を並べる形なので、後から足した鍵は、要約に入る。
    assert set(data_versions.EXCLUDED[table]) | set(keys) == set(entry) and not set(data_versions.EXCLUDED[table]) & set(keys)
    before = data_versions.digest_of(table, entry)
    for key in data_versions.EXCLUDED[table]:
        assert data_versions.digest_of(table, {**entry, key: "changed"}) == before, key
    for key in keys:
        assert data_versions.digest_of(table, {**entry, key: "changed"}) != before, key
    assert data_versions.digest_of(table, {**entry, "added_later": 1}) != before
    assert data_versions.digest_of(table, dict(reversed(entry.items()))) == before  # 鍵の並びの順には、頼らない


def test_check_tool_versions_digest_sees_a_small_change_deep_inside():
    # 入れ子の奥の、最後の桁だけの違い。スタートラインと、表の刻みも。
    heavier = {**CAR_ENTRY, "body": {**CAR_ENTRY["body"], "mass_kg": CAR_ENTRY["body"]["mass_kg"] + 0.001}}
    assert data_versions.digest_of("cars", heavier) != data_versions.digest_of("cars", CAR_ENTRY)
    points = [list(point) if type(point) is list else point for point in TRACK_ENTRY["control_points"]]
    points[0], points[1] = points[1], points[0]
    assert data_versions.digest_of("tracks", {**TRACK_ENTRY, "control_points": points}) != data_versions.digest_of("tracks", TRACK_ENTRY)


def test_check_tool_versions_that_match_the_snapshot_pass(tmp_path):
    write_versions(tmp_path, data_versions.current())
    assert data_versions.check_versions(tmp_path) == (6, [])  # 車4台と、コース2本


@pytest.mark.parametrize("table, ident", [("cars", "tsubame"), ("tracks", "test_loop")])
def test_check_tool_versions_tell_a_forgotten_version_from_a_stale_snapshot(tmp_path, table, ident):
    write_versions(tmp_path, data_versions.current())
    # 値が違い、版が同じ：上げ忘れ。
    count, problems = data_versions.check_versions(tmp_path, edited_version(table, ident, digest="0" * 16))
    assert count == 6 and len(problems) == 1 and problems[0].startswith(f"{table}.{ident}: ") and "版を上げ忘れている" in problems[0]
    # 版を上げただけでは、通らない：写しを取り直す（取り直し忘れると、次の値の変化が、通ってしまう）。値が同じでも、違っても。
    raised = data_versions.current()[table][ident]["data_version"] + 1
    for changes in ({"data_version": raised}, {"data_version": raised, "digest": "0" * 16}):
        count, problems = data_versions.check_versions(tmp_path, edited_version(table, ident, **changes))
        assert count == 6 and len(problems) == 1 and "写しを取り直す" in problems[0] and "版を上げ忘れている" not in problems[0]


def test_check_tool_versions_name_every_car_and_track_that_was_added_or_removed(tmp_path):
    now = data_versions.current()
    fewer = {**now, "cars": {ident: row for ident, row in now["cars"].items() if ident != "arashi"}}
    write_versions(tmp_path, fewer)
    count, problems = data_versions.check_versions(tmp_path)
    assert count == 6 and len(problems) == 1 and problems[0].startswith("cars.arashi: 写しに無い")
    write_versions(tmp_path, now)
    count, problems = data_versions.check_versions(tmp_path, fewer)
    assert count == 6 and len(problems) == 1 and problems[0].startswith("cars.arashi: 写しにあるが、いまは無い")


@pytest.mark.parametrize("text", [None, "{not json", "[]", "{}", '{"cars": {}}', '{"cars": {"kazane": 1}, "tracks": {}}', '{"cars": [], "tracks": {}}',
                                  '{"cars": {"kazane": {"data_version": "1", "digest": "x"}}, "tracks": {}}', '{"cars": {"kazane": {"data_version": 1}}, "tracks": {}}'])
def test_check_tool_versions_without_a_readable_snapshot_check_nothing(tmp_path, text):
    # 件数は0（道具 check は、2にする）。黙って作らない。
    if text is not None:
        write_versions(tmp_path, text)
    count, problems = data_versions.check_versions(tmp_path)
    assert count == 0 and len(problems) == 1 and "無いか、読めない" in problems[0]
    assert (tmp_path / data_versions.SNAPSHOT).exists() is (text is not None)


def test_check_tool_versions_with_data_that_cannot_be_read_check_nothing(tmp_path, monkeypatch):
    write_versions(tmp_path, data_versions.current())

    def broken():
        raise DataError(["cars.json: broken"])

    monkeypatch.setattr(data_versions, "current", broken)
    count, problems = data_versions.check_versions(tmp_path)
    assert count == 0 and len(problems) == 1 and "照らせない" in problems[0]


def test_check_tool_real_versions_section_passes():
    # いまのリポジトリ。値を変えたら、その車かコースの data_version を上げてから、python3 tools/fingerprint.py --update で、写しを取り直す。
    assert check.versions() == (6, [])
    assert data_versions.read_snapshot(ROOT) == data_versions.current()
