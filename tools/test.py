"""テスト（pytest。ロジックのテストと守りのテスト）を、見かけの合格の穴をふさいで回す。

  python3 tools/test.py                    tests/ の全部
  python3 tools/test.py -k "sim or canvas" 名前で絞る（式のどの語も、どれかのテスト名に当たること）
  python3 tools/test.py --update-floor     件数の下限（tests/count_floor.txt）を、いまの件数に合わせる（下げる、作り直す）
  python3 tools/test.py --jobs 1           同時に回す組の数（省くと、CPUの数か、4の、小さいほう）

テストのファイルを組に分け、組ごとに別の pytest を同時に回す（1つのファイルのテストは、同じ組）。分け方は、いつも同じ：時間のかかる
ファイル（HEAVY）を先に、残りを名の順に並べて、組へ、行って戻る順に配る。
合格（0）にするのは、どの組も、pytest が0で終わり、結果の報告（junit。組ごとに別のファイル）があり、1件以上通り、スキップが0件で、
通った数の合計が、先に集めたテストの数（-k のときは、選ばれた数）と同じで、全部を回したときに件数が下限を下回らない場合だけ。
  1＝失敗、エラー、スキップ、数が合わない、件数が下限より少ない、下限のファイルが無い、テストのプロセスに pyxel が読み込まれた
  2＝何も確かめていない（0件、-k の語がどのテスト名にも当たらない、報告が無い組がある＝途中でプロセスが消えた、時間切れの組がある）
件数が下限より増えたら、下限を自動で上げる。下げるのと作り直すのは --update-floor だけ。
pytest の中では Pyxel を動かさない（pyxel.quit() は終了コード0で終わり、後ろの失敗を消す）。
組どうしは、同じリポジトリの中で同時に回る。テストは、一時の置き場（tmp_path）の外へ書かない。
"""
import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from _common import FAIL, INCOMPLETE, OK, OUT, ROOT, TESTS, finish, run, show_tail

PYTEST = [sys.executable, "-m", "pytest", "-c", ROOT / "pytest.ini", "--rootdir", ROOT]
FLOOR = TESTS / "count_floor.txt"
REPORTS = OUT / "test"  # 組ごとの報告（junit_1.xml、junit_2.xml、…）の置き場
FORBIDDEN_MARK = "FORBIDDEN MODULES LOADED"  # tests/conftest.py が出す行の目印
MAX_JOBS = 4  # 同時に回す組の数の、既定の上限
# 時間のかかるテストのファイル。ほぼ、かかる順（段1 区切り10の実測。1つの組で30.7秒から2.9秒まで。ここだけで、全体の約9割）。
# 組へ、この順に配る。順が古くなっても、合否は変わらず、組の時間が偏るだけ。名を変えたら、ここも直す（tests/test_test_tool.py が見る）。
HEAVY = (
    "test_control_scenes.py", "test_fingerprint.py", "test_track.py", "test_vehicle_handling.py", "test_datadefs.py", "test_setup.py", "test_render.py",
    "test_web_smoke.py", "test_sim.py", "test_vehicle.py", "test_camera.py", "test_verify.py", "test_scripted.py",
)


class Group(NamedTuple):
    """1つの組の結果。"""

    code: object  # pytest の終了コード。時間切れなら None
    out: str
    err: str
    counts: object  # 報告（junit）の (件数, 失敗, エラー, スキップ)。報告が無いか、読めなければ None


def read_floor():
    """件数の下限。ファイルが無いか、整数として読めなければ None。"""
    try:
        return int(FLOOR.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def name_parts(test_id: str) -> list:
    """pytest の -k が語を当てる名前（ファイル名、クラス名、関数名）。ディレクトリの名は入らない。

    pytest は語を名前1つずつに当てる。「tests/test_sim.py」のように「/」や「::」をまたぐ語は、どの名前にも当たらない。
    """
    parts = test_id.split("::")
    return [parts[0].rsplit("/", 1)[-1].lower(), *(part.lower() for part in parts[1:])]


def default_jobs() -> int:
    """同時に回す組の数の既定。CPUの数（道具は1本ずつ回すので、テストの間、ほかに回っている物は無い）。"""
    return max(1, min(MAX_JOBS, os.cpu_count() or 1))


def split_files(files, jobs: int) -> list:
    """テストのファイル（根からの相対パス）を、jobs 個までの組に分ける。返すのは、空でない組の一覧。同じ入力なら、いつも同じ分け方。"""
    names = {path: path.rsplit("/", 1)[-1] for path in files}
    order = sorted(names, key=lambda path: (HEAVY.index(names[path]) if names[path] in HEAVY else len(HEAVY), path))
    groups = [[] for _ in range(jobs)]
    for index, path in enumerate(order):
        turn = index % (2 * jobs)  # 0、1、2、2、1、0、0、1、… の順に配る（重いものの次に、軽いものが同じ組へ入る）
        groups[turn if turn < jobs else 2 * jobs - 1 - turn].append(path)
    return [group for group in groups if group]


def read_report(path):
    """報告（junit）の (件数, 失敗, エラー, スキップ)。無いか、読めなければ None。"""
    try:
        suite = ET.parse(path).getroot()
        suite = suite if suite.tag == "testsuite" else suite.find("testsuite")
        return tuple(int(suite.get(key, 0)) for key in ("tests", "failures", "errors", "skipped"))
    except (OSError, ET.ParseError, AttributeError, ValueError):
        return None


def judge(groups: list, selected: int) -> tuple:
    """組の結果をまとめる。返すのは (終了コード, 理由（合格なら空）, (件数, 失敗, エラー, スキップ) の合計, 出力を見せる組の一覧)。

    selected は、先に集めたテストの数。組の1つでも、合格の形でなければ、合格にしない。本当の失敗がある組が1つでもあれば、ほかの組が回り切れて
    いなくても、答えは1（問題あり）。
    """
    totals = tuple(sum(group.counts[index] for group in groups if group.counts) for index in range(4))
    ran, failures, errors, skipped = totals
    worst = max((group.code for group in groups if group.code), default=0)
    failed = [group for group in groups if group.counts and (group.counts[1] or group.counts[2])]
    if failed:
        return FAIL, f"reason=failed pytest_exit={worst}", totals, failed
    late = [group for group in groups if group.code is None]
    if late:
        return INCOMPLETE, "reason=timeout", totals, late
    silent = [group for group in groups if group.counts is None]
    if silent:
        return INCOMPLETE, f"reason=no_report pytest_exit={silent[0].code}", totals, silent
    loaded = [group for group in groups if group.code != 0 and FORBIDDEN_MARK in group.out]
    if loaded:
        return FAIL, f"reason=pyxel_loaded pytest_exit={worst}", totals, loaded
    empty = [group for group in groups if group.counts[0] == 0]
    if empty or not groups:  # 組には、選ばれたテストのあるファイルしか入れていない
        return INCOMPLETE, f"reason=no_tests pytest_exit={worst}", totals, empty
    stopped = [group for group in groups if group.code != 0]
    if stopped:
        return FAIL, f"reason=pytest_exit pytest_exit={worst}", totals, stopped
    if skipped:
        return FAIL, "reason=skipped", totals, [group for group in groups if group.counts[3]]
    if ran != selected:
        return FAIL, f"reason=count_mismatch want={selected}", totals, []
    return OK, "", totals, []


def collect(timeout: int, expr: str = "") -> tuple:
    """テスト名を集める（回さない）。返すのは (終了コード, 標準出力, 標準エラー, テスト名の一覧)。"""
    code, out, err = run([*PYTEST, "--collect-only", "-q", TESTS, *(["-k", expr] if expr else [])], timeout=timeout)
    return code, out, err, [line.strip() for line in out.splitlines() if "::" in line]


def run_group(number: int, files: list, expr: str, timeout: int) -> Group:
    report = REPORTS / f"junit_{number}.xml"
    code, out, err = run([*PYTEST, "-q", "-rfEs", f"--junitxml={report}", *files, *(["-k", expr] if expr else [])], timeout=timeout)
    return Group(code, out, err, read_report(report))


def main() -> int:
    ap = argparse.ArgumentParser(description="テスト（pytest）を回す")
    ap.add_argument("-k", default="", metavar="EXPR", help="テスト名で絞る式")
    ap.add_argument("--update-floor", action="store_true", help="件数の下限を、いまの件数に合わせる（下げる、作り直す）")
    ap.add_argument("--timeout", type=int, default=600, help="秒（組ごと）")
    ap.add_argument("--jobs", type=int, default=default_jobs(), help="同時に回す組の数")
    args = ap.parse_args()
    if args.jobs < 1:
        ap.error("--jobs は1以上")
    if args.k and args.update_floor:
        return finish("test", INCOMPLETE, "reason=update_floor_needs_full_run")
    if not TESTS.is_dir():
        return finish("test", INCOMPLETE, "collected=0 reason=no_tests")
    REPORTS.mkdir(parents=True, exist_ok=True)
    for old in REPORTS.glob("junit*.xml"):  # 前の回の報告を読んで、合格にしない
        old.unlink()

    # 先に全テスト名を取る。0件と、-k の語の打ち間違いを見分けるため。-k のときは、選ばれる名も、同時に取る。
    with ThreadPoolExecutor(2) as pool:
        everything, picked = pool.submit(collect, args.timeout), pool.submit(collect, args.timeout, args.k) if args.k else None
        code, out, err, ids = everything.result()
        picked = picked.result() if picked else (code, out, err, ids)
    if code is None or picked[0] is None:
        return finish("test", INCOMPLETE, f"reason=timeout timeout_s={args.timeout}")
    if code not in (0, 5):
        show_tail(out, err)
        # テストのファイルの頭で pyxel が読み込まれると、テスト名を集める段でここへ来る。
        reason = "pyxel_loaded" if FORBIDDEN_MARK in out else "collection_error"
        return finish("test", FAIL, f"collected={len(ids)} reason={reason} pytest_exit={code}")
    if not ids:
        show_tail(out, err)
        return finish("test", INCOMPLETE, f"collected=0 reason=no_tests pytest_exit={code}")
    names = {name for test_id in ids for name in name_parts(test_id)}
    for word in re.findall(r"[^\s()]+", args.k):
        if word in ("and", "or", "not"):
            continue
        if not any(word.lower() in name for name in names):
            return finish("test", INCOMPLETE, f"collected={len(ids)} k={args.k!r} reason=k_word_matches_nothing word={word!r}")

    # 回すのは、選ばれたテストのあるファイルだけ。どの組にも、1件以上ある。
    code, out, err, chosen = picked
    groups = split_files({test_id.split("::")[0] for test_id in chosen}, args.jobs)
    if groups:
        with ThreadPoolExecutor(len(groups)) as pool:
            results = list(pool.map(lambda item: run_group(item[0], item[1], args.k, args.timeout), enumerate(groups, 1)))
        verdict, reason, (total, failures, errors, skipped), shown = judge(results, len(chosen))
    else:
        show_tail(out, err)
        verdict, reason, (total, failures, errors, skipped), shown = INCOMPLETE, f"reason=no_tests pytest_exit={code}", (0, 0, 0, 0), []
    for group in shown:
        show_tail(group.out, group.err)
    passed = total - failures - errors - skipped
    floor = read_floor()
    floor_word = "none" if floor is None else str(floor)
    counts = (
        f"passed={passed} failed={failures} errors={errors} skipped={skipped} "
        f"selected={total} collected={len(ids)} floor={floor_word}"
    )
    if args.k:
        counts += f" k={args.k!r}"
    counts += f" jobs={len(groups)}"
    if verdict != OK:
        return finish("test", verdict, f"{counts} {reason}" + (f" timeout_s={args.timeout}" if reason == "reason=timeout" else ""))
    if not args.k:
        # 下限と照らすのは、全部を回したときだけ。
        if floor is None and not args.update_floor:
            return finish("test", FAIL, f"{counts} reason=floor_missing")
        if floor is not None and passed < floor and not args.update_floor:
            return finish("test", FAIL, f"{counts} reason=below_floor")
        if passed != floor:
            # 増えたら自動で上げる。下げるのと作り直すのは --update-floor のときだけ（上の2つで止まる）。
            FLOOR.write_text(f"{passed}\n", encoding="utf-8")
            counts = counts.replace(f"floor={floor_word}", f"floor={passed}") + f" floor_was={floor_word}"
    return finish("test", OK, counts)


if __name__ == "__main__":
    sys.exit(main())
