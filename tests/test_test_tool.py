"""テストの道具（tools/test.py）の、組の分け方と、組の結果のまとめ方のテスト。pytest は、起動しない。

道具が、ファイルを組に分けて、組ごとに別の pytest を回すようになったので、1つの組の失敗、消えたプロセス、数え落としを、合格に見せないことを見る。
道具を丸ごと回す確かめは、tools/selftest_break.py の test_ で始まる件。
"""
import importlib.util

import pytest

from _common import FAIL, INCOMPLETE, OK
from conftest import ROOT

# 名が標準ライブラリの test と同じなので、ファイルから読む。
SPEC = importlib.util.spec_from_file_location("test_tool_under_test", ROOT / "tools" / "test.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

FILES = sorted(f"tests/{path.name}" for path in (ROOT / "tests").glob("test_*.py"))


def group(tests: int = 10, failures: int = 0, errors: int = 0, skipped: int = 0, code: object = 0, out: str = "", report: bool = True):
    return tool.Group(code, out, "", (tests, failures, errors, skipped) if report else None)


# --- 組の分け方 ---
@pytest.mark.parametrize("jobs", [1, 2, 3, 4, 7, 200])
def test_test_tool_splits_every_file_into_exactly_one_group_the_same_way_every_time(jobs):
    groups = tool.split_files(FILES, jobs)
    assert sorted(path for files in groups for path in files) == FILES  # 落とさない。2度回さない
    assert len(groups) == min(jobs, len(FILES)) and all(groups)
    assert groups == tool.split_files(set(FILES), jobs) == tool.split_files(reversed(FILES), jobs)  # 渡した順に、よらない


def test_test_tool_deals_the_slow_files_to_different_groups():
    assert {f"tests/{name}" for name in tool.HEAVY} <= set(FILES)  # 名を変えたファイルが、並びに残っていない
    for jobs in (2, 3, 4):
        groups = tool.split_files(FILES, jobs)
        assert [files[0] for files in groups] == [f"tests/{name}" for name in tool.HEAVY[:jobs]]
        heavy = [sum(path.rsplit("/", 1)[-1] in tool.HEAVY for path in files) for files in groups]
        assert max(heavy) - min(heavy) <= 1
    assert tool.split_files([], 3) == []


def test_test_tool_leaves_a_cpu_free_and_never_starts_less_than_one_group(monkeypatch):
    for cpus, jobs in ((None, 1), (1, 1), (2, 1), (3, 2), (4, 3), (5, 4), (64, 4)):
        monkeypatch.setattr(tool.os, "cpu_count", lambda: cpus)
        assert tool.default_jobs() == jobs, cpus


# --- 組の結果のまとめ方 ---
def test_test_tool_passes_only_when_every_group_passed_and_the_counts_add_up():
    assert tool.judge([group(10), group(5)], 15) == (OK, "", (15, 0, 0, 0), [])
    assert tool.judge([group(10)], 10)[0] == OK
    # 1件でも、数え落とすか、余れば、合格にしない。
    for selected in (14, 16):
        code, reason, totals, _ = tool.judge([group(10), group(5)], selected)
        assert (code, reason, totals[0]) == (FAIL, f"reason=count_mismatch want={selected}", 15)
    assert tool.judge([], 0)[:2] == (INCOMPLETE, "reason=no_tests pytest_exit=0")  # 組が1つも無い


@pytest.mark.parametrize("bad, code, reason", [
    (group(5, failures=1, code=1), FAIL, "reason=failed pytest_exit=1"),
    (group(5, errors=1, code=1), FAIL, "reason=failed pytest_exit=1"),
    (group(5, skipped=1), FAIL, "reason=skipped"),
    (group(5, code=None, report=False), INCOMPLETE, "reason=timeout"),
    (group(5, code=0, report=False), INCOMPLETE, "reason=no_report pytest_exit=0"),  # 終了コード0で、消えた
    (group(0, code=5), INCOMPLETE, "reason=no_tests pytest_exit=5"),
    (group(5, code=1, out=f"\n{tool.FORBIDDEN_MARK} IN THE TEST PROCESS: ['pyxel']"), FAIL, "reason=pyxel_loaded pytest_exit=1"),
    (group(5, code=3), FAIL, "reason=pytest_exit pytest_exit=3"),
], ids=["failed", "error", "skipped", "timeout", "no_report", "no_tests", "pyxel_loaded", "pytest_exit"])
@pytest.mark.parametrize("place", [0, 1, 2])
def test_test_tool_one_bad_group_is_enough_wherever_it_is(place, bad, code, reason):
    groups = [group(10), group(20)]
    groups.insert(place, bad)
    got, why, totals, shown = tool.judge(groups, 30 + (bad.counts[0] if bad.counts else 5))
    assert (got, why) == (code, reason) and shown == [bad]  # 出力を見せるのは、悪い組だけ
    assert totals[0] == 30 + (bad.counts[0] if bad.counts else 0)


def test_test_tool_a_real_failure_is_not_hidden_by_a_group_that_did_not_finish():
    gone, failed = group(report=False), group(5, failures=2, code=1)
    code, reason, totals, shown = tool.judge([gone, group(10), failed], 25)
    assert (code, reason, totals) == (FAIL, "reason=failed pytest_exit=1", (15, 2, 0, 0)) and shown == [failed]


# --- 報告を読む ---
def test_test_tool_reads_the_counts_of_a_report_and_takes_a_broken_one_as_none(tmp_path):
    path = tmp_path / "junit_1.xml"
    assert tool.read_report(path) is None
    inner = '<testsuite name="pytest" errors="1" failures="2" skipped="3" tests="40"></testsuite>'
    for text, want in ((f"<testsuites>{inner}</testsuites>", (40, 2, 1, 3)), (inner, (40, 2, 1, 3)), ("", None), ("<testsuites>", None), ("<testsuites></testsuites>", None)):
        path.write_text(text, encoding="utf-8")
        assert tool.read_report(path) == want, text
