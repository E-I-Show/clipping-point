"""実描画の間引き（RenderGate）のテスト。Pyxelは使わない。"""
import ast

import pytest

from conftest import ROOT
from cp_core.fixed_loop import RENDER_DIVISOR, RENDER_HZ, RENDER_MIN_INTERVAL_MS, TICK_HZ, RenderGate

APP_PY = ROOT / "clipping_point" / "cp_app" / "app.py"


def test_fixed_loop_app_passes_real_time_to_the_gate():
    # 守りのテスト。アプリの draw() が、should_render に実時間を渡していること。ソースを読むだけで、pyxel は読み込まない。
    # 引数を落としても例外にならず（既定は None）、デスクトップ版の道具も、ブラウザ版の煙テストも通ってしまう。差が出るのは、
    # 実描画のある周期が、1 tickの長さ（16.7 ms）を超えるときだけ。段0 区切り10で載った走行の場面では、超えるのは、
    # ブラウザ版の600〜840 tickに0〜1回（実測。結果の perf の cycles_over_tick）で、実描画の回数には、出ない。
    # 煙テストは、判断の食い違い（tools/frame_rate.py の gate_mismatch）で見る。それでも、軽い場面では、食い違いが出ない回がある。
    # ここで見るのは、渡す値と、記しへ渡す値が、同じ名（gate_ms）であることと、別の読みが、そこから取られていないこと。
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    draws = [
        node
        for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef) and cls.name == "App"
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name == "draw"
    ]
    assert len(draws) == 1

    def gate_calls(scope):
        return [
            node
            for node in ast.walk(scope)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "should_render"
        ]

    assert len(gate_calls(draws[0])) == 1
    assert all(len(call.args) + len(call.keywords) == 1 for call in gate_calls(tree))
    # draw() の呼び出しごとの記し（on_cycle）。間引きへ渡した、その値を渡す。検証の口があるときだけ（全部をためる測り方があるとき）。
    assert ast.unparse(gate_calls(draws[0])[0].args[0]) == "gate_ms"
    records = [
        node for node in ast.walk(draws[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "on_cycle"
    ]
    assert len(records) == 1 and [ast.unparse(arg) for arg in records[0].args[:3]] == ["gate_ms", "clock_ms", "self.cycle_start_s"]
    guards = [node for node in draws[0].body if isinstance(node, ast.If) and records[0] in ast.walk(node)]
    assert [ast.unparse(node.test) for node in guards] == ["self.meter is not None"]
    values = {
        node.targets[0].id: ast.unparse(node.value) for node in ast.walk(draws[0])
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }
    assert values["gate_ms"] == "time.perf_counter() * 1000.0"
    assert values["before_ms"] == values["after_ms"] == "self.read_clock_ms()"  # 渡した値の写しでなく、別に読む
    # 周期の長さ。前の draw() の後の、最初の更新の始まりから、draw() の終わりまで（環境の抜けとアプリの抜けを分ける、ただ1つの元）。
    assert ast.unparse(records[0].args[3]) == "time.perf_counter()"
    after_record = guards[0].body[guards[0].body.index(next(node for node in guards[0].body if records[0] in ast.walk(node))) + 1:]
    assert [ast.unparse(node) for node in after_record] == ["self.cycle_start_s = None"]
    updates = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "update"]
    starts = [node for node in ast.walk(updates[0]) if isinstance(node, ast.If) and "self.cycle_start_s" in ast.unparse(node.test)]
    assert "self.meter is not None" in [ast.unparse(node.test) for node in ast.walk(updates[0]) if isinstance(node, ast.If) and starts[0] in node.body]
    assert [ast.unparse(node) for node in starts] == ["if self.cycle_start_s is None:\n    self.cycle_start_s = started_s"]
    assert ast.unparse(updates[0].body[0]) == "started_s = time.perf_counter()"  # 更新のいちばん頭で読む


def drive_gate(pattern: str, divisor: int = 2) -> list:
    """pattern の 'U' は更新1回、'D' は描画の呼び出し1回。実描画が走ったときのtick数の並びを返す。"""
    gate = RenderGate(divisor)
    tick = 0
    rendered_at = []
    for ch in pattern:
        if ch == "U":
            gate.on_tick()
            tick += 1
        elif gate.should_render():
            rendered_at.append(tick)
    return rendered_at


def test_fixed_loop_constants_match_the_design():
    assert (TICK_HZ, RENDER_HZ, RENDER_DIVISOR) == (60, 30, 2)
    assert RENDER_MIN_INTERVAL_MS == 30.0


def test_fixed_loop_renders_30_times_per_second_at_normal_pace():
    # ふつうの進み方：更新1回につき描画の呼び出しが1回。60 tick（1秒）で実描画は30回。
    rendered = drive_gate("UD" * TICK_HZ)
    assert len(rendered) == RENDER_HZ
    assert all(b - a == 2 for a, b in zip(rendered, rendered[1:]))


def test_fixed_loop_renders_30_times_per_second_with_real_time_at_60hz():
    # 実時間を渡しても、毎秒60回の進み方では実時間の決まりは働かず、30回のまま。
    gate = RenderGate()
    rendered = 0
    for i in range(TICK_HZ):
        gate.on_tick()
        rendered += gate.should_render(i * 1000.0 / TICK_HZ)
    assert rendered == RENDER_HZ


def test_fixed_loop_first_draw_renders():
    gate = RenderGate()
    gate.on_tick()
    assert gate.should_render()


def test_fixed_loop_keeps_rendering_while_pyxel_catches_up():
    # 処理落ちから追い付く間、Pyxelは描画1回につき更新を2回呼ぶ（実測：U D UUD UUD …）。
    # どの描画の呼び出しでも実描画が走り、0回にならない。
    rendered = drive_gate("UD" + "UUD" * 59)
    assert len(rendered) == 60


@pytest.mark.parametrize("pattern", ["UD" + "UUUD" * 20, "UD" + "UUD" * 5 + "UD" * 9 + "UUUUUD" * 4])
def test_fixed_loop_never_starves_under_irregular_patterns(pattern):
    rendered = drive_gate(pattern)
    assert rendered, "実描画が0回なら不合格"
    longest_run = max(len(run) for run in pattern.split("D"))
    assert max(b - a for a, b in zip(rendered, rendered[1:])) <= max(2, longest_run) + 1


def test_fixed_loop_parity_gate_would_render_nothing_under_catch_up():
    """落とし穴を残しておく：フレーム番号の偶奇で間引くと、追い付く間に1度も描かれない。"""
    frame_count = 0
    renders = 0
    # Pyxel：余分な更新のたびにフレーム番号が進み、最後の更新と描画は同じ番号を見る。
    for updates in [1] + [2] * 59:
        frame_count += updates - 1
        if frame_count % 2 == 1:
            renders += 1
        frame_count += 1
    assert renders == 0
    # 同じ進み方で、RenderGate は描画の呼び出しのたびに描く。
    assert len(drive_gate("UD" + "UUD" * 59)) == 60


def test_fixed_loop_time_rule_recovers_30fps_in_the_browser_lag_pattern():
    # ブラウザ版：遅れた周期は1つ後の呼び出しで知らされる。(呼び出しの時刻 ms, その回の更新の数)
    calls = [(0.0, 1), (33.3, 1), (66.7, 2), (100.0, 2), (133.3, 2)]
    gate = RenderGate()  # アプリと同じ、既定の引数で作る。既定から実時間の決まりが外れたら、ここで落ちる
    rendered = []
    for now_ms, ticks in calls:
        for _ in range(ticks):
            gate.on_tick()
        rendered.append(gate.should_render(now_ms))
    assert rendered == [True, True, True, True, True]


def test_fixed_loop_tick_rule_alone_skips_a_late_frame():
    # 実時間の決まりを切ると、2つ目の呼び出しが飛ぶ（毎秒20回に落ち着く形）。
    gate = RenderGate(2, None)
    rendered = []
    for now_ms, ticks in [(0.0, 1), (33.3, 1), (50.0, 2)]:
        for _ in range(ticks):
            gate.on_tick()
        rendered.append(gate.should_render(now_ms))
    assert rendered == [True, False, True]


FRAME_MS = 1000.0 / TICK_HZ


def browser_renders(gate: RenderGate, heavy_ms: float, frames: int = 1800, skipped=frozenset(), light_ms: float = 1.0) -> int:
    """ブラウザ版の周期の、作り物。画面の更新（60 Hz）を frames 回ぶん進め、実描画した回数を返す。時計は使わない。

    アプリの呼び出しの長さは、実描画する周期が heavy_ms、しない周期が light_ms。1回の更新に収まらなければ、次に呼ばれるのは、終わった後の
    画面の更新。skipped は、ブラウザが抜かした画面の更新の番号（環境の抜け）。更新の数の決め方は、Pyxel 3.0.1 のブラウザ版の写し：
    遅れた分を、1つ後の呼び出しで知らせる（spikes/frameloop の試作のモデルと同じ）。
    """
    renders, frame, last_ms, next_ms = 0, 0, 0.0, 0.0
    while frame < frames:
        if frame in skipped:
            frame += 1
            continue
        now_ms = frame * FRAME_MS + 0.4  # 時計は、画面の更新の少し後に読む
        ticks = max(1, round((next_ms - last_ms) / FRAME_MS))
        last_ms, next_ms = next_ms, next_ms + FRAME_MS
        while next_ms <= now_ms:
            next_ms += FRAME_MS
        for _ in range(ticks):
            gate.on_tick()
        rendered = gate.should_render(now_ms)
        renders += rendered
        frame += 1 + int((heavy_ms if rendered else light_ms) / FRAME_MS)
    return renders


def test_fixed_loop_heavy_20ms_cycles_keep_30_renders_per_second_only_with_the_real_time():
    # 実描画する周期が20 msで続く（1 tickの長さ 16.7 ms を超える）。実時間を渡していれば、毎秒30回のまま。渡さないと、毎秒20回ほどに落ちる。
    seconds = 1800 / TICK_HZ
    assert browser_renders(RenderGate(), heavy_ms=20.0) >= 29.9 * seconds
    assert browser_renders(RenderGate(RENDER_DIVISOR, None), heavy_ms=20.0) <= 21.0 * seconds
    # 軽い周期（6 ms）では、どちらでも毎秒30回。渡し忘れは、軽い場面の回数には出ない。
    assert browser_renders(RenderGate(), heavy_ms=6.0) == browser_renders(RenderGate(RENDER_DIVISOR, None), heavy_ms=6.0) == 30 * seconds


@pytest.mark.parametrize("heavy_ms", [6.0, 20.0])
def test_fixed_loop_skipped_screen_updates_cost_at_most_one_render_each(heavy_ms):
    # 環境の抜けが混じる列。抜け1回で動く実描画は、多くて1回（まとめて減らない）。抜けの後の追い付きで、1回多く描くこともある。
    skipped = frozenset(range(45, 1800, 45))  # 0.75秒に1回、39回
    whole, with_skips = browser_renders(RenderGate(), heavy_ms), browser_renders(RenderGate(), heavy_ms, skipped=skipped)
    assert len(skipped) == 39 and whole >= 897
    assert abs(with_skips - whole) <= len(skipped)
    # 続けて抜けても、抜けた後は、すぐに毎秒30回へ戻る。
    burst = browser_renders(RenderGate(), heavy_ms, skipped=frozenset(range(600, 612)))
    assert abs(burst - whole) <= 12


def test_fixed_loop_time_rule_does_not_fire_on_a_75hz_display():
    # 75 Hzの画面では、周期の間が13.3 msと26.7 msになる。26.7 msでは実時間の決まりを働かせない。
    gate = RenderGate(2, 30.0)
    gate.on_tick()
    assert gate.should_render(0.0)
    gate.on_tick()
    assert not gate.should_render(26.7)


def test_fixed_loop_never_renders_again_without_a_new_tick():
    # 新しいtickが無ければ、どれだけ時間がたっても同じ絵を描き直さない。
    gate = RenderGate(2, 30.0)
    gate.on_tick()
    assert gate.should_render(0.0)
    assert not gate.should_render(500.0)
    assert not gate.should_render()


def test_fixed_loop_uses_only_the_tick_rule_when_no_time_is_given():
    # 実時間は引数でだけ受ける。渡さなければ、tickの決まりだけで決まる。
    gate = RenderGate(2, 30.0)
    rendered = []
    for _ in range(6):
        gate.on_tick()
        rendered.append(gate.should_render())
    assert rendered == [True, False, True, False, True, False]


def test_fixed_loop_time_rule_needs_30ms_since_the_last_render():
    # 1 tickたっていても、前回の実描画から30 ms未満なら描かない。30 ms以上なら描く。
    gate = RenderGate()  # アプリと同じ、既定の引数で作る
    gate.on_tick()
    assert gate.should_render(100.0)
    gate.on_tick()
    assert not gate.should_render(129.9)
    assert gate.should_render(130.0)


def test_fixed_loop_rejects_a_divisor_below_one():
    with pytest.raises(ValueError):
        RenderGate(0)
