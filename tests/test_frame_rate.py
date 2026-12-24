"""毎秒の回数の判定（tools/frame_rate.py）のテスト。ブラウザもPyxelも使わない。作り物の、draw() の呼び出しの列を渡す。

1件は [渡した時刻, 別に読んだ時刻, 周期の長さ, tick数, 実描画したか]。煙テストの側（測り直しの流れ）は tests/test_web_smoke.py。
"""
import ast
import json

import pytest

import frame_rate
from conftest import ROOT
from cp_core.fixed_loop import RenderGate

BUDGETS = json.loads((ROOT / "tools" / "budgets.json").read_text(encoding="utf-8"))
FRAME = frame_rate.FRAME_MS
RATES = {"updates_per_s": 60.0, "renders_per_s": 28.5}
LIGHT, HEAVY = 6.0, 20.0  # 周期の長さ（ms）。1 tickの長さ（16.7 ms）に届かない周期と、届く周期


def column(gaps_ms: list, ticks: list | None = None, length_ms: float = LIGHT, gate=None) -> list:
    """呼び出しの間（ms）の並びから、cycles を作る。判断は、アプリの間引き（RenderGate）が行う。gate_ms は、別に読んだ時刻と同じ。"""
    gate = RenderGate() if gate is None else gate
    now_ms, rows = 0.0, []
    for gap_ms, count in zip([0.0, *gaps_ms], ticks or [1] * (len(gaps_ms) + 1), strict=True):
        now_ms += gap_ms
        for _ in range(count):
            gate.on_tick()
        rows.append([round(now_ms, 2), round(now_ms, 2), length_ms, count, gate.should_render(now_ms)])
    return rows


def result_of(cycles, **perf) -> dict:
    return {"perf": {**RATES, "cycles": cycles, **perf}}


def reading_of(cycles) -> frame_rate.Reading:
    return frame_rate.read(result_of(cycles))


def failed(checks: list) -> list:
    return [name for name, ok, _ in checks if not ok]


STEADY = frame_rate.steady_cycles(61, 659)  # 抜けも食い違いも無い列（599回の呼び出し）
SKIPPED_BY_THE_BROWSER = column([FRAME, FRAME, 2 * FRAME, FRAME, 3 * FRAME, FRAME, FRAME], [1, 1, 1, 1, 2, 1, 3, 1])  # 抜けは、1回と2回


# --- 列の種類ごと ---
def test_frame_rate_steady_column_has_no_skip_and_no_wrong_decision():
    reading = reading_of(STEADY)
    assert (reading.calls, reading.renders, reading.mismatches, reading.env_skips, reading.app_skips) == (599, 300, 0, 0, 0)
    assert reading.clock_gap_ms == 0 and reading.why == ""
    assert failed(frame_rate.gate_checks(reading, BUDGETS)) == []


def test_frame_rate_column_with_skips_by_the_environment_only():
    # アプリの周期は軽い（6 ms）のに、呼び出しの間が2回ぶん、3回ぶんあいた。
    reading = reading_of(SKIPPED_BY_THE_BROWSER)
    assert (reading.env_skips, reading.app_skips, reading.mismatches) == (3, 0, 0)
    assert failed(frame_rate.gate_checks(reading, BUDGETS)) == []
    assert frame_rate.may_measure_again(["renders_per_s"], result_of(SKIPPED_BY_THE_BROWSER), reading, BUDGETS) is True


def test_frame_rate_column_with_skips_by_a_heavy_app():
    # 直前の周期の長さが、1 tickの長さ以上。抜けは、アプリのせい。
    cycles = column([2 * FRAME] * 10, [1, 1, *[2] * 9], length_ms=HEAVY)
    reading = reading_of(cycles)
    assert (reading.env_skips, reading.app_skips, reading.mismatches) == (0, 10, 0)
    assert frame_rate.may_measure_again(["renders_per_s"], result_of(cycles), reading, BUDGETS) is False
    # 境目：16.7 ms ちょうどは、アプリの抜け。わずかに短ければ、環境の抜け。
    for length_ms, expected in ((FRAME, (0, 1)), (FRAME - 0.01, (1, 0))):
        rows = column([2 * FRAME])
        rows[0][2] = length_ms
        assert frame_rate.count_skips(rows) == expected
    # 長さが分からない（更新が無かった）周期の後の抜けは、環境のせいにしない。
    rows[0][2] = None
    assert frame_rate.count_skips(rows) == (0, 1)


def test_frame_rate_column_with_both_kinds_of_skips_counts_them_apart():
    cycles = column([FRAME, 2 * FRAME, FRAME, 4 * FRAME, FRAME, 2 * FRAME], [1, 1, 1, 2, 1, 4, 1])
    cycles[3][2] = HEAVY  # 4回ぶんあいた所の、直前の周期だけが重い（抜けは3回）
    assert frame_rate.count_skips(cycles) == (2, 3)


def test_frame_rate_drift_that_never_makes_a_whole_gap_is_still_a_skip_of_the_environment():
    # 呼び出しの間が、14 ms と 22 ms を行き来して、少しずつ遅れる（2026-12-22 の実測の形）。間を1つずつ丸めると、抜けは0回に見える。
    gaps = [14.0, 22.0] * 200
    assert all(round(gap / FRAME) == 1 for gap in gaps)
    cycles = column(gaps)
    span_ms = cycles[-1][1] - cycles[0][1]
    assert frame_rate.count_skips(cycles) == (round(span_ms / FRAME) - 400, 0) and frame_rate.count_skips(cycles)[0] == 32
    # 1度遅れて、次に早く呼ばれた（全体では、遅れていない）。抜けは、数えない。
    assert frame_rate.count_skips(column([26.0, 7.3] * 50)) == (0, 0)


def test_frame_rate_drift_after_heavy_cycles_is_a_skip_of_the_app():
    # 重い周期の後の間が、24 ms に延びて、少しずつ遅れる。間を1つずつ丸めると、アプリの抜けは0回に見え、全部が環境のせいになって測り直してしまう。
    cycles = column([24.0] * 400, length_ms=HEAVY)
    reading = reading_of(cycles)
    assert (reading.env_skips, reading.app_skips, reading.mismatches) == (0, 176, 0)
    assert frame_rate.may_measure_again(["renders_per_s"], result_of(cycles), reading, BUDGETS) is False
    # 重い周期でも、全体では遅れていなければ、抜けに数えない。
    assert frame_rate.count_skips(column([26.0, 7.3] * 50, length_ms=HEAVY)) == (0, 0)
    # 軽い周期の遅れの中に、重い周期が1つ。1回ぶんに届かない遅れは、環境の側に残る。
    mixed = column([24.0] * 100)
    mixed[10][2] = HEAVY
    assert frame_rate.count_skips(mixed) == (44, 0)


def test_frame_rate_screen_faster_than_60hz_has_no_negative_skips():
    assert frame_rate.count_skips(column([1000.0 / 144.0] * 300)) == (0, 0)


def test_frame_rate_time_passed_in_seconds_is_caught_by_the_clock_check():
    cycles = [[row[0] / 1000.0, *row[1:]] for row in STEADY]
    reading = reading_of(cycles)
    # 軽い周期が続く列では、判断は、たまたま合う。時計の差で落とす。
    assert reading.mismatches == 0 and reading.clock_gap_ms > 9000
    assert failed(frame_rate.gate_checks(reading, BUDGETS)) == [frame_rate.GATE_CLOCK] == ["gate_clock"]


def test_frame_rate_time_that_was_not_passed_is_caught_by_the_clock_check():
    for missing in (range(len(STEADY)), [300]):  # 全部の呼び出し、1回だけ
        cycles = [[None if index in missing else row[0], *row[1:]] for index, row in enumerate(STEADY)]
        reading = reading_of(cycles)
        assert reading.clock_gap_ms is None and failed(frame_rate.gate_checks(reading, BUDGETS)) == ["gate_clock"]


def test_frame_rate_clock_difference_on_the_limit_passes_and_just_over_it_fails():
    limit_ms = BUDGETS[frame_rate.BUDGET_CLOCK]
    assert limit_ms == 1
    for gap_ms, names in ((limit_ms, []), (-limit_ms, []), (limit_ms + 0.01, ["gate_clock"]), (-limit_ms - 0.01, ["gate_clock"])):
        # 1回の呼び出しだけが離れている列。境目は、別に読んだ時刻が0の、最初の呼び出しで見る（引き算の誤差が無い）。
        reading = reading_of([[gap_ms, *STEADY[0][1:]], *STEADY[1:]])
        assert reading.clock_gap_ms == abs(gap_ms) and failed(frame_rate.gate_checks(reading, BUDGETS)) == names, gap_ms


# --- 判断の食い違い ---
def test_frame_rate_app_that_ignores_the_real_time_differs_from_the_rule():
    # アプリが、実時間を渡さずに判断した列（tickの決まりだけ）。重い周期が続いて、呼び出しの間が2回ぶんのとき、1 tickの呼び出しで描かない。
    class TickRuleOnly:
        def __init__(self) -> None:
            self.gate = RenderGate(2, None)

        def on_tick(self) -> None:
            self.gate.on_tick()

        def should_render(self, now_ms) -> bool:
            return self.gate.should_render()

    gaps = [2 * FRAME] * 30
    with_time = column(gaps, length_ms=HEAVY)
    without = column(gaps, length_ms=HEAVY, gate=TickRuleOnly())
    assert reading_of(with_time).mismatches == 0 and sum(row[4] for row in with_time) == 31
    reading = reading_of(without)
    assert reading.mismatches == 15 and reading.renders == 16
    assert failed(frame_rate.gate_checks(reading, BUDGETS)) == [frame_rate.GATE_MISMATCH] == ["gate_mismatch"]
    assert frame_rate.may_measure_again(["renders_per_s"], result_of(without), reading, BUDGETS) is False


@pytest.mark.parametrize("index", [100, 101])
def test_frame_rate_one_wrong_decision_is_one_mismatch_and_does_not_spread(index):
    # 描くはずの所で描かない（100番目）。描かないはずの所で描く（101番目）。1回だけの食い違いを、後ろの全部に広げない。
    assert STEADY[100][4] is True and STEADY[101][4] is False
    cycles = [[*row[:4], not row[4]] if at == index else row for at, row in enumerate(STEADY)]
    wrong = frame_rate.wrong_calls(cycles)
    assert index in wrong and len(wrong) <= 2 and all(abs(at - index) <= 1 for at in wrong)
    assert failed(frame_rate.gate_checks(reading_of(cycles), BUDGETS)) == ["gate_mismatch"]


def test_frame_rate_app_that_never_renders_or_always_renders_is_a_mismatch():
    never = reading_of([[*row[:4], False] for row in STEADY])
    always = reading_of([[*row[:4], True] for row in STEADY])
    assert never.mismatches == 598  # 最初の呼び出しだけは、前回の実描画が見えないので、数えない
    assert always.mismatches == 598


def test_frame_rate_first_render_in_the_window_may_come_from_before_it():
    # 列の頭では、前回の実描画が、慣らしの間にあって見えない。1 tickで描いていても、描いていなくても、食い違いと決めない。
    for first_tick in (61, 62):
        assert reading_of(frame_rate.steady_cycles(first_tick, first_tick + 100)).mismatches == 0
    # 見えている分だけで、描くはずと決まる所（2 tick目）で描いていなければ、食い違い。
    assert frame_rate.wrong_calls([[0.0, 0.0, 1.0, 1, False], [16.7, 16.7, 1.0, 1, False], [33.3, 33.3, 6.0, 1, True]]) == [1]


def test_frame_rate_decision_on_the_30ms_edge_may_go_either_way_and_no_further():
    # アプリは渡した時刻、道具は別に読んだ時刻で比べる。30 ms の境目では、時計の刻みの分だけ、判断が分かれうる。
    def one_tick_after(waited_ms: float, rendered: bool) -> list:
        return frame_rate.wrong_calls([[0.0, 0.0, 6.0, 1, True], [waited_ms, waited_ms, 6.0, 1, rendered]])

    edge = frame_rate.EDGE_MS
    assert edge <= 0.25  # 周期の揺れ（数 ms）より、ずっと狭い
    for waited_ms in (30.0 - edge, 30.0, 30.0 + edge):
        assert one_tick_after(waited_ms, True) == [] and one_tick_after(waited_ms, False) == []
    assert one_tick_after(30.0 - edge - 0.01, True) == [1] and one_tick_after(30.0 - edge - 0.01, False) == []
    assert one_tick_after(30.0 + edge + 0.01, False) == [1] and one_tick_after(30.0 + edge + 0.01, True) == []
    # tickの決まりには、幅が無い（2 tickたっていれば、いつでも描く）。
    assert frame_rate.wrong_calls([[0.0, 0.0, 6.0, 1, True], [30.0, 30.0, 6.0, 2, False]]) == [1]


def test_frame_rate_own_rule_agrees_with_the_gate_of_the_app_on_irregular_columns():
    # 自分で書いた式が、アプリの間引きと同じ決まりであること。間とtick数が、不規則に混じる列で、1回も違わない。
    gaps = [5.0 + (index * 37 + index // 61 * 13) % 61 for index in range(2000)]
    assert min(gaps) < 16.0 and max(gaps) > 60.0 and 29.0 in gaps and 31.0 in gaps  # 境目の、すぐ手前と、すぐ後の間も、混じっている
    ticks = [1, *(max(0, (index * 5) % 4 - 1) for index in range(2000))]
    cycles = column(gaps, ticks)
    assert {0, 1, 2} <= set(ticks) and {True, False} == {row[4] for row in cycles}
    assert frame_rate.wrong_calls(cycles) == []


def test_frame_rate_does_not_import_the_gate_of_the_app():
    # 守りのテスト。アプリの間引きを読み込むと、同じ誤りを写す。pyxel、js、時計も読み込まない。
    tree = ast.parse((ROOT / "tools" / "frame_rate.py").read_text(encoding="utf-8"))
    imported = [node.module if isinstance(node, ast.ImportFrom) else alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names]
    assert imported == ["dataclasses"]


# --- 形の合わない値 ---
@pytest.mark.parametrize(
    "cycles",
    [
        None, [], {}, "cycles", 5, [[]], [None], [[0.0, 0.0, 6.0, 1]], [[0.0, 0.0, 6.0, 1, True, 0]], [["0", 0.0, 6.0, 1, True]], [[0.0, None, 6.0, 1, True]],
        [[0.0, True, 6.0, 1, True]], [[0.0, 0.0, -1.0, 1, True]], [[0.0, 0.0, "6", 1, True]], [[0.0, 0.0, 6.0, 1.0, True]], [[0.0, 0.0, 6.0, -1, True]],
        [[0.0, 0.0, 6.0, True, True]], [[0.0, 0.0, 6.0, 1, 1]], [[0.0, 0.0, 6.0, 1, True], [16.7, -16.7, 6.0, 1, False]],
    ],
)
def test_frame_rate_unreadable_cycles_fail_both_checks_and_are_not_measured_again(cycles):
    reading = reading_of(cycles)
    assert reading.why and reading.mismatches is None and reading.env_skips is None
    checks = frame_rate.gate_checks(reading, BUDGETS)
    assert failed(checks) == ["gate_mismatch", "gate_clock"] and all(reading.why in message for _, _, message in checks)
    assert frame_rate.may_measure_again(["renders_per_s"], result_of(cycles), reading, BUDGETS) is False


@pytest.mark.parametrize("result", [None, {}, {"perf": None}, {"perf": {}}, []])
def test_frame_rate_result_without_the_cycles_fails_both_checks(result):
    assert failed(frame_rate.gate_checks(frame_rate.read(result), BUDGETS)) == ["gate_mismatch", "gate_clock"]


# --- 測り直してよいか ---
def test_frame_rate_measuring_again_needs_every_condition():
    good = result_of(SKIPPED_BY_THE_BROWSER)
    reading = frame_rate.read(good)
    limit = BUDGETS[frame_rate.BUDGET_APP_SKIPS]
    assert limit == 3

    def again(names=("renders_per_s",), result=good, **changes) -> bool:
        return frame_rate.may_measure_again(list(names), result, frame_rate.Reading(**{**vars(reading), **changes}), BUDGETS)

    assert again() and again(("updates_per_s",)) and again(("updates_per_s", "renders_per_s"))
    assert again(app_skips=limit) and not again(app_skips=limit + 1)
    assert again(env_skips=1) and not again(env_skips=0)
    assert not again(mismatches=1)
    # 外れた確かめが無い。毎秒の回数と処理時間のほかの確かめも外れた。
    timed = result_of(SKIPPED_BY_THE_BROWSER, update_ms_p95=0.8, render_ms_p95=12.1)
    assert not again(())
    for other in ("sim", "scene3d", "error_overlay", "gate_clock", "perf_renders", "load.data_ms"):
        assert not again(("renders_per_s", other)) and not again((other,)) and not again(("render_ms_p95", other), timed)
    # 処理時間（環境の揺れは、遅くなる向きにしか効かない）。毎秒の回数が合っていれば、環境の抜けは、要らない。ほかの条件は、同じ。
    for name in ("update_ms_p95", "render_ms_p95"):
        assert again((name,), timed) and again((name,), timed, env_skips=0) and again((name, "renders_per_s"), timed)
        assert not again((name, "renders_per_s"), timed, env_skips=0)
        assert not again((name,), timed, mismatches=1) and not again((name,), timed, app_skips=limit + 1)
        for bad in (None, "12.1", True):
            assert not again((name,), result_of(SKIPPED_BY_THE_BROWSER, **{"update_ms_p95": 0.8, "render_ms_p95": 12.1, name: bad}))
    # 毎秒の回数が、数として測れていない。
    for bad in (None, "28.5", True):
        assert not again(result=result_of(SKIPPED_BY_THE_BROWSER, renders_per_s=bad))


def test_frame_rate_budgets_must_be_there_and_of_the_right_kind():
    assert frame_rate.missing_budgets(BUDGETS) == []
    for key in frame_rate.BUDGET_KEYS:
        assert frame_rate.missing_budgets({name: value for name, value in BUDGETS.items() if name != key}) == [key]
        for bad in (None, "3", True, -1):
            assert frame_rate.missing_budgets({**BUDGETS, key: bad}) == [key]
    assert frame_rate.missing_budgets({**BUDGETS, frame_rate.BUDGET_ATTEMPTS: 0}) == [frame_rate.BUDGET_ATTEMPTS]  # 1回も測らない
    assert frame_rate.missing_budgets({**BUDGETS, frame_rate.BUDGET_CLOCK: 0.5}) == []


def test_frame_rate_words_of_the_last_line_show_every_attempt():
    tries = [(result_of(cycles, renders_per_s=rate), reading_of(cycles)) for cycles, rate in ((SKIPPED_BY_THE_BROWSER, 28.5), (STEADY, 30.0))]
    assert frame_rate.attempt_words("probe", tries[:1]) == "probe_attempts=1 gate_mismatch=0 env_skips=3 app_skips=0 rates=60.0:28.5"
    words = frame_rate.attempt_words("drive", tries, "drive_")
    assert words == "drive_attempts=2 drive_gate_mismatch=0/0 drive_env_skips=3/0 drive_app_skips=0/0 drive_rates=60.0:28.5/60.0:30.0"
    # 処理時間は、測り直したときだけ、全部の回を並べる（1回で決まれば、値は、ほかの所に出ている）。
    tries = [(result_of(STEADY, update_ms_p95=0.8, render_ms_p95=render_ms), reading_of(STEADY)) for render_ms in (12.1, 9.0)]
    assert frame_rate.time_words(tries[:1], "drive_") == "" and frame_rate.time_words(tries, "drive_") == "drive_times=0.8:12.1/0.8:9.0"
    assert frame_rate.time_words([(None, reading_of(STEADY)), tries[0]]) == "times=None:None/0.8:12.1"
    assert frame_rate.time_words(tries[:1], at_least=1) == "times=0.8:12.1" and frame_rate.time_words([], at_least=1) == ""
    # どの回でも外れた、処理時間の線。線ごとに見る。毎秒の回数は、数えない。
    update, render, rate = "update_ms_p95", "render_ms_p95", "renders_per_s"
    assert frame_rate.times_always_missed([[render], [render, rate], [update, render]]) == [render]
    assert frame_rate.times_always_missed([[update, render]] * 3) == [update, render]
    for missed in ([], [[rate]] * 3, [[render], [render], [rate]], [[update], [render], [update]]):
        assert frame_rate.times_always_missed(missed) == []
