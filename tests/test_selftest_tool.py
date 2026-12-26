"""道具 selftest-break（tools/selftest_break.py）の、件の回し方のテスト。件そのものは回さない（偽の回し役を渡す）。Pyxelは使わない。

見るのは、時間に頼る件（ブラウザ版の煙テスト、本番と同じ経路の run、音の回帰、全体の検証、全部のテスト）と、頼らない件の分け方と、回す順：
頼らない件は、同時に何件かずつ。頼る件は、頼らない件が全部終わった後に、1件ずつ（並列に回すと、毎秒の回数や、処理時間の線が揺れる）。
壊す所が当たるかだけを見る形（--plant-only）は、小さな複製（tmp_path）に、見本の件を当てて見る。期待の語の中の件数の組み立てと、
期待と違った件の1行を切らないこと、外れた件の名を1行で出すこと、分けて回す口（--part）が件を落とさないことも、ここ。
件を実際に回して、壊したら落ちることは、道具 selftest-break そのものが見る。
"""
import ast
import re
import threading
from pathlib import Path

import pytest

import fingerprint
import selftest_break as selftest
import verify
from _common import load_budgets

PY = selftest.PY


def case(name: str, *cmd) -> tuple:
    """件の見本。(名, 壊し方, コマンド, 期待の終了コード, 期待の語)。"""
    return (name, [], [PY, *cmd], {0}, "OK")


# --- 時間に頼る件の判定 ---
def test_selftest_tool_web_smoke_realtime_run_audio_and_verify_are_timed():
    assert selftest.is_timed([PY, "tools/audio_check.py"]) is True  # 実時間で鳴らして録る
    assert selftest.is_timed([PY, "tools/web_smoke.py"]) is True
    assert selftest.is_timed([PY, "tools/web_smoke.py", "--only", "probe"]) is True
    assert selftest.is_timed([PY, "tools/run.py", "--realtime"]) is True
    assert selftest.is_timed([PY, "tools/verify.py", "--all"]) is True  # ブラウザ版の煙テストと、本番と同じ経路の run を含む


def test_selftest_tool_the_whole_test_is_timed_and_a_narrowed_one_is_not():
    # 全部のテストは、それだけでCPUを使い切る。4件並べると、時間切れになる。
    assert selftest.is_timed([PY, "tools/test.py"]) is True
    assert selftest.is_timed([PY, "tools/test.py", "--update-floor"]) is True
    assert selftest.is_timed([PY, "tools/test.py", "-k", "fingerprint"]) is False


def test_selftest_tool_the_other_tools_are_not_timed():
    for cmd in (["tools/check.py"], ["tools/run.py"], ["tools/run.py", "--pack", "extreme"],
                ["tools/tour.py"], ["tools/export.py"], ["tools/screen_check.py"], ["tools/fingerprint.py"]):
        assert selftest.is_timed([PY, *cmd]) is False, cmd


def test_selftest_tool_every_real_case_with_a_timed_tool_is_run_one_by_one():
    free, timed = selftest.split_cases(selftest.CASES)
    assert len(free) + len(timed) == len(selftest.CASES) and free and timed
    for _, _, cmd, _, _ in free:
        words = [str(word) for word in cmd]
        assert not any(word.endswith(("web_smoke.py", "audio_check.py", "verify.py")) for word in words) and "--realtime" not in words, words
        assert "-k" in words or not any(word.endswith("/test.py") for word in words), words
    # 並びは、どちらも、元の順のまま。
    order = {entry[0]: index for index, entry in enumerate(selftest.CASES)}
    assert [order[entry[0]] for entry in free] == sorted(order[entry[0]] for entry in free)
    assert [order[entry[0]] for entry in timed] == sorted(order[entry[0]] for entry in timed)


def test_selftest_tool_case_names_are_unique():
    # 結果の行は、件の名で引く。同じ名が2つあると、片方の結果が消える。
    names = [entry[0] for entry in selftest.CASES]
    assert len(set(names)) == len(names)


def test_selftest_tool_no_constant_is_assigned_twice():
    # 守りのテスト。壊す所の文字列の定数は、道具の、モジュールの直下に並ぶ。同じ名に、2度代入すると、前の定数を使う件が、
    # 別の所を壊すか、壊す所を見つけられなくなる（段0 区切り10の直しで、1度起きた。道具は、その件を、回り切れない（2）にした）。
    tree = ast.parse(Path(selftest.__file__).read_text(encoding="utf-8"))
    names = [
        name.id for node in tree.body if isinstance(node, ast.Assign)
        for target in node.targets for name in ast.walk(target) if isinstance(name, ast.Name)
    ]
    assert len(names) > 100  # 数え方が、空振りしていない
    assert sorted({name for name in names if names.count(name) > 1}) == []


def test_selftest_tool_every_word_of_a_test_name_is_written_in_the_tests():
    # 守りのテスト。絞る語（-k）の打ち間違いは、件を回すまで見えない（--plant-only は、壊す所しか見ない。段1 区切り8で、2件が、テストを1つも
    # 選べないまま残った。場合の名の空白を、下線で書いていた）。どの語も、テストのファイルの名か中身の、どこかにあることを見る。
    # 語の組み合わせで0件になる誤りは、ここでは見えない（件を回せば、道具 test が2で終わる）。
    written = "\n".join(f"{path.name}\n{path.read_text(encoding='utf-8')}" for path in sorted(Path(__file__).parent.glob("*.py"))).lower()
    # わざと、無い語で絞る2件と、テストのファイルを足す1件。
    meant = {"test_k_matches_nothing", "test_k_one_word_is_a_typo", "test_exception_only_in_thread"}
    narrowed = {name: cmd[cmd.index("-k") + 1] for name, _, cmd, _, _ in selftest.CASES if "-k" in cmd}
    assert len(narrowed) > 300 and meant <= set(narrowed)  # 数え方が、空振りしていない
    lost = {
        name: word for name, words in narrowed.items() if name not in meant
        for word in re.findall(r"[^\s()]+", words) if word not in ("and", "or", "not") and word.lower() not in written
    }
    assert lost == {}


def test_selftest_tool_default_number_of_jobs_is_a_positive_integer():
    jobs = load_budgets()["selftest_jobs"]
    assert type(jobs) is int and jobs >= 1


# --- 期待の語の中の件数 ---
def test_selftest_tool_counts_in_the_expected_words_are_not_written_by_hand():
    # 守りのテスト。手順、筋書き、確かめ、描画命令の数を、件の行に直に書かない（件数が変わるたびに、数十か所を直すことになる）。
    # 0件（何も回していない）と、筋書きを1本だけ回す件の1は、数が変わらないので、書いてよい。
    source = Path(selftest.__file__).read_text(encoding="utf-8")
    assert re.findall(r"\b(?:steps|checks|commands)=[1-9]\d*", source) == []
    assert re.findall(r"\bscenarios=(?!1\b)[1-9]\d*", source) == []
    # 数え方が、空振りしていない。
    assert selftest.SCENARIO_COUNT == len(fingerprint.SCENARIOS) >= 4 and selftest.ALL_COMMANDS == sum(selftest.COMMANDS.values()) > 20
    assert all(count > 0 for count in selftest.COMMANDS.values())
    words = {name: needle for name, _, _, _, needle in selftest.CASES}
    assert words["control_verify_all"] == f"verify: OK mode=all steps={len(verify.STEPS)} ok={len(verify.STEPS)} failed=0"
    assert selftest.verify_words(("check", "test", "run"), "test", "run") == "steps=3 ok=1 failed=2 failed_steps=test,run"


def test_selftest_tool_only_one_case_runs_the_whole_verification():
    # 全体の検証（約130秒）を丸ごと回す件は、1つだけ。手順の落ち方を見る件は、名を挙げた手順だけを回す。
    assert [name for name, _, cmd, _, _ in selftest.CASES if cmd == selftest.VERIFY_ALL] == ["control_verify_all"]
    for name, _, cmd, _, _ in selftest.CASES:
        if "--steps" in cmd and name != "verify_unknown_step_name":
            assert verify.plan_steps(cmd[-1])[1] == [], name


# --- 壊す所が当たるかだけを見る形（--plant-only） ---
def small_repo(root: Path) -> Path:
    """壊す件の見本を当てる、小さな複製。ファイル、ディレクトリ、リンク（ランタイムの写しの代わり。指す先は、複製の外）。"""
    outside = root / "outside"
    outside.mkdir()
    (outside / "runtime.wasm").write_text("runtime\n", encoding="utf-8")
    work = root / "repo"
    for rel, text in {"a.py": "one\ntwo\nthree\n", "b.txt": "b\n", "pack/x.json": "{}\n", "pack/deep/y.json": "[]\n", "tests/test_1.py": "1\n", "tests/test_2.py": "2\n"}.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(text, encoding="utf-8")
    (work / ".cache").symlink_to(outside, target_is_directory=True)
    return work


def planted(name: str, *faults) -> tuple:
    return (name, list(faults), [PY, "tools/check.py"], {1}, "")


EVERY_KIND = [
    planted("replace", selftest.rep("a.py", "two\n", "2\n")),
    planted("append", selftest.app("a.py", "four\n")),
    planted("write_into_a_missing_directory", selftest.add("out/run/result.json", "{}\n")),
    planted("write_bytes", selftest.add_bytes("out/shots/x.png", b"\x89PNG")),
    planted("delete", selftest.rm("b.txt")),
    planted("delete_the_link", selftest.rm(".cache")),
    planted("delete_tree", selftest.rm_tree("pack")),
    planted("delete_glob", selftest.rm_glob("tests/test_*.py")),
    planted("drop_line", selftest.drop_line("a.py", "three")),
    planted("first_char", selftest.first_char("a.py")),
    planted("delete_then_write", selftest.rm("b.txt"), selftest.add("b.txt", "new\n")),
    planted("two_places_in_one_file", selftest.rep("a.py", "one", "1"), selftest.rep("a.py", "two", "2")),
    planted("write_twice_under_one_missing_directory", selftest.add("out/a.txt", "a"), selftest.add("out/deep/b.txt", "b")),
]


def test_selftest_tool_plant_only_puts_everything_back_after_each_case(tmp_path):
    work = small_repo(tmp_path)
    before = selftest.tree_state(work)
    assert len(before) == 7 and before[".cache"] == "-> " + str(tmp_path / "outside")
    # どの件も、前の件の壊し方が残っていれば、当たらない（同じ所を、2度ずつ通す）。
    errors, not_restored = selftest.plant_only(EVERY_KIND + [(name + "_again", *rest) for name, *rest in EVERY_KIND], work)
    assert (errors, not_restored) == ([], [])
    assert selftest.tree_state(work) == before
    assert (tmp_path / "outside" / "runtime.wasm").read_text(encoding="utf-8") == "runtime\n"  # リンクの先（本物の写し）には、触れない


def test_selftest_tool_plant_only_lists_every_case_that_does_not_hit_and_still_puts_back(tmp_path):
    work = small_repo(tmp_path)
    before = selftest.tree_state(work)
    cases = [
        EVERY_KIND[0],
        planted("no_such_text", selftest.rep("a.py", "zero", "0")),
        planted("two_hits", selftest.rep("a.py", "e\n", "E\n")),  # one と three の2か所
        planted("nothing_changes", selftest.rep("a.py", "one", "one")),  # 元の文字が古くなって、置き換えが、何もしない
        planted("first_fault_hits_and_the_second_does_not", selftest.rep("a.py", "one", "1"), selftest.rep("b.txt", "zero", "0")),
        planted("no_such_file", selftest.app("missing.py", "x")),
        planted("already_there", selftest.add("b.txt", "x")),
        planted("no_such_line", selftest.drop_line("a.py", "zero")),
        planted("glob_hits_nothing", selftest.rm_glob("nothing/*.py")),
        planted("tree_is_missing", selftest.rm_tree("no_such_dir")),
        EVERY_KIND[1],
    ]
    errors, not_restored = selftest.plant_only(cases, work)
    assert [name for name, _ in errors] == [entry[0] for entry in cases[1:-1]] and all(why for _, why in errors)
    assert not_restored == [] and selftest.tree_state(work) == before


def test_selftest_tool_plant_only_notices_what_was_not_put_back(tmp_path, monkeypatch):
    work = small_repo(tmp_path)
    monkeypatch.setattr(selftest.Backup, "restore", lambda self: None)
    errors, not_restored = selftest.plant_only([EVERY_KIND[0], EVERY_KIND[2]], work)
    assert errors == [] and not_restored == ["a.py", "out/run/result.json"]


@pytest.mark.parametrize(
    "result, code, tail",
    [
        (([], []), 0, "selftest_break: OK mode=plant_only cases=2 planted=2 plant_errors=0"),
        (([("replace", "壊す所が 0 か所に当たった")], []), 2, "selftest_break: INCOMPLETE mode=plant_only cases=2 planted=1 plant_errors=1"),
        (([], ["a.py"]), 2, "selftest_break: INCOMPLETE mode=plant_only cases=2 planted=2 plant_errors=0 reason=not_restored paths=1"),
    ],
)
def test_selftest_tool_plant_only_last_line_and_exit_code(tmp_path, monkeypatch, capsys, result, code, tail):
    monkeypatch.setattr(selftest, "SCRATCH", tmp_path)
    monkeypatch.setattr(selftest, "copy_repo", lambda work: work.mkdir())
    monkeypatch.setattr(selftest, "plant_only", lambda cases, work: result)
    monkeypatch.setattr(selftest, "run_cases", lambda *args, **kwargs: pytest.fail("道具を回した"))
    monkeypatch.setattr(selftest, "CASES", EVERY_KIND[:2])
    monkeypatch.setattr("sys.argv", ["selftest_break.py", "--plant-only"])
    assert selftest.main() == code
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1] == tail and (len(result[0]) == 0 or "replace" in out[0])


# --- 結果の行 ---
def test_selftest_tool_a_missed_case_keeps_and_shows_the_whole_last_line(tmp_path, monkeypatch, capsys):
    # 期待と違った理由の語は、行の終わりにある。段1 区切り8の全件で、煙テストの件が1つ外れ、行が300字で切れていて、理由が残らなかった。
    long_line = "web_smoke: INCOMPLETE " + "x" * 600 + " incomplete=drive.slow_environment"
    monkeypatch.setattr(selftest, "SCRATCH", tmp_path)
    monkeypatch.setattr(selftest, "copy_repo", lambda work: work.mkdir())
    monkeypatch.setattr(selftest, "run", lambda *args, **kwargs: (2, f"  途中の行\n{long_line}\n", ""))
    missed = selftest.run_case(("missed", [], [PY, "tools/web_smoke.py"], {0}, "web_smoke: OK"))
    expected = selftest.run_case(("expected", [], [PY, "tools/web_smoke.py"], {2}, "slow_environment"))
    assert (missed["verdict"], missed["last_line"]) == ("CONTROL FAILED", long_line)
    # 期待どおりの件は、短く残す（語は、切る前の行で見る）。
    assert (expected["verdict"], expected["last_line"]) == ("ok", long_line[:300])
    selftest.print_row(missed)
    selftest.print_row(expected)
    shown = capsys.readouterr().out.splitlines()
    assert len(shown) == 2 and shown[0].endswith("incomplete=drive.slow_environment") and len(shown[1]) < 300


def result_row(name: str, verdict: str) -> dict:
    """run_case() が返す行の見本。"""
    return {"case": name, "verdict": verdict, "exit": 0, "expected_exit": [1], "last_line": "tool: OK"}


def test_selftest_tool_names_every_missed_case_on_the_line_before_the_last(tmp_path, monkeypatch, capsys):
    # 出力の終わりだけを残しても、外れた件の名が分かる。壊す所が当たらなかった件も、期待と違った件と一緒に並べる。
    verdicts = {"replace": "NOT CAUGHT", "append": "ok", "delete": "COULD NOT PLANT", "drop_line": "WRONG REASON"}
    monkeypatch.setattr(selftest, "SCRATCH", tmp_path)
    monkeypatch.setattr(selftest, "CASES", [planted(name) for name in verdicts])
    monkeypatch.setattr(selftest, "run_cases", lambda cases, jobs, report: [result_row(entry[0], verdicts[entry[0]]) for entry in cases])
    monkeypatch.setattr("sys.argv", ["selftest_break.py"])
    assert selftest.main() == 1
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "  selftest_break: 外れた件：replace（NOT CAUGHT）、delete（COULD NOT PLANT）、drop_line（WRONG REASON）",
        "selftest_break: FAILED cases=4 planted=4 controls=0 wrong=2 plant_errors=1",
    ]
    # 0件なら、出さない。
    monkeypatch.setattr(selftest, "CASES", [planted("append")])
    assert selftest.main() == 0
    assert "外れた件" not in capsys.readouterr().out
    # 壊す所だけを見る形でも、同じ行を出す。
    monkeypatch.setattr(selftest, "copy_repo", lambda work: work.mkdir())
    monkeypatch.setattr(selftest, "plant_only", lambda cases, work: ([("append", "壊す所が 0 か所に当たった")], []))
    monkeypatch.setattr("sys.argv", ["selftest_break.py", "--plant-only"])
    assert selftest.main() == 2
    assert capsys.readouterr().out.splitlines()[-2] == "  selftest_break: 外れた件：append（COULD NOT PLANT）"


# --- 分けて回す口（--part） ---
def test_selftest_tool_parts_together_are_all_the_cases_in_the_same_order():
    # 実物の件と、時間に頼る件と頼らない件が混ざった小さな見本。
    for cases in (selftest.CASES, MIXED, MIXED[:1]):
        order = {entry[0]: index for index, entry in enumerate(cases)}
        for count in range(1, 5):
            parts = [selftest.take_part(cases, index, count) for index in range(1, count + 1)]
            places = [[order[entry[0]] for entry in part] for part in parts]
            assert sorted(place for part in places for place in part) == list(range(len(cases))), count  # 合わせると全部で、重なりが無い
            assert all(part == sorted(part) for part in places), count  # 並びは、元の順
            # どちらの組も、件の数がそろう（時間に頼る件は、1件ずつ回すので、片方へ寄せない）。
            for group in (0, 1):
                sizes = [len(selftest.split_cases(part)[group]) for part in parts]
                assert max(sizes) - min(sizes) <= 1, (count, group)
    assert selftest.take_part(selftest.CASES, 1, 1) == selftest.CASES
    # 隣り合う件は、別の組へ分かれる。
    assert [entry[0] for entry in selftest.take_part(MIXED, 1, 2)] == ["free_0", "timed_web", "free_2", "timed_realtime", "free_4"]


@pytest.mark.parametrize("text", ["0/2", "3/2", "1/0", "2", "a/b", "", "1/10", "1/2/3", "1.0/2", " 1/2", "１/２"])
def test_selftest_tool_a_bad_part_runs_nothing(monkeypatch, capsys, text):
    for name in ("run_cases", "plant_only", "copy_repo"):
        monkeypatch.setattr(selftest, name, lambda *args, **kwargs: pytest.fail("件を回した"))
    for more in ([], ["--plant-only"]):
        monkeypatch.setattr("sys.argv", ["selftest_break.py", "--part", text, *more])
        assert selftest.main() == 2
        assert capsys.readouterr().out.splitlines() == [f"selftest_break: INCOMPLETE cases=0 reason=bad_part part={text}"]


def test_selftest_tool_a_part_is_shown_on_the_last_line_and_has_its_own_result_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(selftest, "SCRATCH", tmp_path)
    monkeypatch.setattr(selftest, "CASES", MIXED + [case("other", "tools/check.py")])
    monkeypatch.setattr(selftest, "copy_repo", lambda work: work.mkdir())
    monkeypatch.setattr(selftest, "plant_only", lambda cases, work: ([], []))
    ran = []
    monkeypatch.setattr(selftest, "run_cases", lambda cases, jobs, report: ran.append([entry[0] for entry in cases]) or [result_row(entry[0], "ok") for entry in cases])

    def last_line(*args) -> tuple:
        monkeypatch.setattr("sys.argv", ["selftest_break.py", *args])
        return selftest.main(), capsys.readouterr().out.splitlines()[-1]

    # 分ける前の件数（all_cases）は、--only で選んだ後の数。
    assert last_line("--only", "free_", "--part", "2/4") == (0, "selftest_break: OK cases=2 planted=2 controls=0 wrong=0 plant_errors=0 part=2/4 all_cases=6")
    assert ran.pop() == ["free_1", "free_5"] and [path.name for path in tmp_path.iterdir()] == ["break_results_2of4.json"]
    assert last_line("--part", "1/2", "--plant-only") == (0, "selftest_break: OK mode=plant_only cases=6 planted=6 plant_errors=0 part=1/2 all_cases=10") and not ran
    # 分けた結果が0件なら、回さずに2。
    assert last_line("--only", "other", "--part", "2/2") == (2, "selftest_break: INCOMPLETE cases=0 only='other' part=2/2 all_cases=1") and not ran
    # 分けなければ、最後の1行も、結果のファイルの名も、いままでのまま。
    assert last_line() == (0, "selftest_break: OK cases=10 planted=10 controls=0 wrong=0 plant_errors=0")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["break_results.json", "break_results_2of4.json"]


# --- 回す順 ---
class Recorder:
    """偽の回し役。件ごとに、始まりと終わりを記録し、同時に動いている件の数を数える。"""

    def __init__(self, meet: int = 0) -> None:
        self.lock = threading.Lock()
        self.active = set()
        self.max_active = 0
        self.events = []  # ("start" か "end", 名, そのときに動いていた件の名の並び)
        # meet 件が同時に始まるまで待つ柵。並列に回っていることを、時間に頼らずに確かめる（そろわなければ、時間切れで例外）。
        self.barrier = threading.Barrier(meet) if meet else None
        self.meeting = set()

    def __call__(self, entry) -> dict:
        name = entry[0]
        with self.lock:
            self.active.add(name)
            self.max_active = max(self.max_active, len(self.active))
            self.events.append(("start", name, tuple(sorted(self.active))))
        if self.barrier is not None and name in self.meeting:
            self.barrier.wait(timeout=10)
        with self.lock:
            self.active.discard(name)
            self.events.append(("end", name, tuple(sorted(self.active))))
        return {"case": name, "verdict": "ok"}


FREE = [case(f"free_{index}", "tools/check.py") for index in range(6)]
TIMED = [case("timed_web", "tools/web_smoke.py"), case("timed_verify", "tools/verify.py", "--all"), case("timed_realtime", "tools/run.py", "--realtime")]
MIXED = [FREE[0], TIMED[0], FREE[1], FREE[2], TIMED[1], FREE[3], TIMED[2], FREE[4], FREE[5]]


def test_selftest_tool_rows_come_back_in_the_order_of_the_cases():
    rows = selftest.run_cases(MIXED, 4, runner=Recorder())
    assert [row["case"] for row in rows] == [entry[0] for entry in MIXED]


def test_selftest_tool_timed_cases_start_after_every_other_case_and_run_alone():
    recorder = Recorder()
    selftest.run_cases(MIXED, 4, runner=recorder)
    timed_names = {entry[0] for entry in TIMED}
    first_timed = next(index for index, event in enumerate(recorder.events) if event[1] in timed_names)
    # 時間に頼る件より前に、頼らない件が、全部終わっている。
    ended_before = {event[1] for event in recorder.events[:first_timed] if event[0] == "end"}
    assert ended_before == {entry[0] for entry in FREE}
    # 時間に頼る件が動いている間、ほかの件は動いていない。順は、元の順。
    for kind, name, active in recorder.events[first_timed:]:
        assert name in timed_names
        assert active == ((name,) if kind == "start" else ())
    assert [event[1] for event in recorder.events[first_timed:] if event[0] == "start"] == [entry[0] for entry in TIMED]


def test_selftest_tool_untimed_cases_run_side_by_side():
    recorder = Recorder(meet=2)
    recorder.meeting = {"free_0", "free_1"}  # 2件が同時に動かないと、柵が開かない
    selftest.run_cases(FREE, 4, runner=recorder)
    assert recorder.max_active >= 2


def test_selftest_tool_one_job_runs_one_case_at_a_time():
    recorder = Recorder()
    selftest.run_cases(MIXED, 1, runner=recorder)
    assert recorder.max_active == 1


def test_selftest_tool_report_is_called_once_for_each_case():
    seen = []
    selftest.run_cases(MIXED, 4, runner=Recorder(), report=lambda row: seen.append(row["case"]))
    assert sorted(seen) == sorted(entry[0] for entry in MIXED)
