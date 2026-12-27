"""毎秒の回数の判定。ブラウザ版の実描画の回数が落ちたとき、アプリのせいか、環境のせいかを見分ける。

tools/web_smoke.py（筋書き probe、drive、replay）が使う。純Python。Pyxelもブラウザも要らない。時計も読まない（値は、アプリの結果から受ける）。

元になる値は、アプリの結果の perf の cycles（作るのは clipping_point/cp_app/perf.py の PerfMeter）。慣らしの後から、最後のtickの前の周期までの、
draw() の呼び出しごとに1件：
  [渡した時刻, 別に読んだ時刻, 周期の長さ, tick数, 実描画したか]
  渡した時刻     アプリが、間引きの判定へ渡した値（ms）。渡していなければ None
  別に読んだ時刻 アプリが、同じ時計を、別に読んだ値（ms）。どちらの時刻も、別に読んだ時刻の最初の値からの差（小数2桁）
  周期の長さ     前の draw() の後の最初の更新の始まりから、draw() の終わりまで（ms、小数2桁）。更新が無かった呼び出しは None
  tick数         前の呼び出しからの、更新の数
  実描画したか   true か false

見ること：
  gate_mismatch  アプリの間引きの判断が、決まりのとおりか。間引きの決まり（前回の実描画から2 tick以上、または1 tick以上かつ30 ms以上）を、
                 ここに自分で書いた式で、「別に読んだ時刻」を使って回し直し、アプリの判断と、1回も違わないこと。アプリの間引き
                 （cp_core の fixed_loop）は読み込まない（同じ誤りを、写さないため）
  gate_clock     渡した時刻と、別に読んだ時刻の差が、どの呼び出しでも、上限の内（渡し忘れ、秒とミリ秒の取り違えを拾う）
  抜け           画面の更新（16.7 msに1回）のうち、draw() が呼ばれなかった数。直前の周期の長さが 16.7 ms 以上の所の遅れは「アプリの抜け」、
                 残りは、アプリは軽いので「環境の抜け」。長さが分からない周期の後は、アプリの抜けに数える（甘く見ない）。
                 どちらも、間を1つずつ丸めず、遅れを足し合わせてから数える（少しずつ延びた遅れも数える）
測り直してよいのは、次の全部がそろうときだけ（may_measure_again()）：外れた確かめが、毎秒の回数の2本（RATE_CHECKS）と、処理時間の2本（TIME_CHECKS）だけ。
外れた確かめと、毎秒の回数の2本が、数として測れている。判断の食い違いが0。アプリの抜けが、上限以下。毎秒の回数が外れたなら、環境の抜けが、1回以上。
測り直して合格にしてよい理由：
  毎秒の回数  アプリに原因があれば、アプリの抜けか、判断の食い違いに出る（環境の抜けは、アプリの良し悪しと関係なく起き、毎秒の回数を、まとめて
              増やすことはない）
  処理時間    環境の揺れは、遅くなる向きにしか効かない（検証環境には、同じコードが約1.8倍の時間になる状態がある。段1の仕上げの実測で、デスクトップ版の
              実描画の95%点が、4.3 ms前後と8 ms前後を、数十秒から数分ごとに行き来した）。だから、1回でも線の内なら、アプリは線の内。本当に重く
              なっていれば、何回測っても外れる
上限まで測っても、全部が合う回が無かったとき：処理時間の線の、どちらか1本でも、どの回でも外れていれば、失敗（1。times_always_missed()）。環境のせいとは、
言い切れないため。ほか（毎秒の回数だけが外れた。回ごとに、違う線が外れた）は「環境が遅くて測れない」（2）。
値（測り直しの回数、アプリの抜けの上限、時計の差の上限）は tools/budgets.json（BUDGET_KEYS）。
"""
from dataclasses import dataclass

GATE_MISMATCH, GATE_CLOCK = "gate_mismatch", "gate_clock"  # 確かめの名（最後の1行の failed= に出る）
RATE_CHECKS = ("updates_per_s", "renders_per_s")  # 毎秒の回数の線の、確かめの名
TIME_CHECKS = ("update_ms_p95", "render_ms_p95")  # 処理時間の線の、確かめの名。測り直してよいのは、外れたのが、この2組の中だけのとき
FRAME_MS = 1000.0 / 60.0  # 画面の更新1回ぶん（60 Hz）。1 tickの長さと同じ
# 間引きの決まり（設計の「メインループ」）。アプリの定数は読み込まず、ここに自分で書く。
RENDER_AFTER_TICKS = 2  # 前回の実描画から、このtick数たてば、描く
RENDER_AFTER_MS = 30.0  # 1 tick以上たっていて、実時間で、この長さ（ms）たっていても、描く
# 30 ms の境目で、どちらの判断でも合っているとみなす幅（ms）。アプリは渡した時刻、道具は別に読んだ時刻で比べる。ブラウザの時計の刻みは
# 0.1 ms で、2つの読みが刻みをまたぐと、間の差は最大 0.2 ms ずれる。そこへ、小数2桁の丸めの分を足した。
EDGE_MS = 0.25
BUDGET_ATTEMPTS = "web_rate_attempts_max"  # 測る回数の上限（1回目を含む）
BUDGET_APP_SKIPS = "web_app_skips_max"  # 測り直してよい、アプリの抜けの上限
BUDGET_CLOCK = "web_gate_clock_max_ms"  # 渡した時刻と、別に読んだ時刻の差の上限（ms）
BUDGET_KEYS = (BUDGET_ATTEMPTS, BUDGET_APP_SKIPS, BUDGET_CLOCK)  # tools/budgets.json の鍵
ROW_LENGTH = 5  # cycles の1件の、値の数


@dataclass(frozen=True)
class Reading:
    """cycles を読んで数えた値。読めなければ、why に理由が入り、数えた値は None（どの確かめも、合格にしない）。"""

    calls: int | None = None  # draw() の呼び出しの数
    renders: int | None = None  # そのうち、実描画した数
    mismatches: int | None = None  # アプリの判断が、決まりと違った呼び出しの数
    clock_gap_ms: float | None = None  # 渡した時刻と、別に読んだ時刻の差の最大（ms）。渡していない呼び出しがあれば None
    env_skips: int | None = None  # 環境の抜け
    app_skips: int | None = None  # アプリの抜け
    why: str = ""  # 読めなかった理由


def missing_budgets(budgets: dict) -> list:
    """tools/budgets.json に無いか、形の違う値の鍵。空なら、判定できる。測る回数は1以上の整数、ほかは0以上の数。"""
    missing = []
    for key in BUDGET_KEYS:
        value, low = budgets.get(key), 1 if key == BUDGET_ATTEMPTS else 0
        kinds = (int, float) if key == BUDGET_CLOCK else (int,)
        if type(value) not in kinds or value < low:
            missing.append(key)
    return missing


def is_number(value) -> bool:
    """数か。bool は、測った値でない。"""
    return type(value) in (int, float)


def row_problem(row) -> str:
    """cycles の1件の形の、合わない所の文。無ければ、空の文字列。"""
    if type(row) not in (list, tuple) or len(row) != ROW_LENGTH:
        return f"値が {ROW_LENGTH} つの並びでない"
    gate_ms, clock_ms, length_ms, ticks, rendered = row
    if gate_ms is not None and not is_number(gate_ms):
        return "渡した時刻が、数でない"
    if not is_number(clock_ms):
        return "別に読んだ時刻が、数でない"
    if length_ms is not None and (not is_number(length_ms) or length_ms < 0):
        return "周期の長さが、0以上の数でない"
    if type(ticks) is not int or ticks < 0:
        return "tick数が、0以上の整数でない"
    return "" if type(rendered) is bool else "実描画したかが、真偽でない"


def cycles_problem(cycles) -> str:
    """cycles の全体の形の、合わない所の文。無ければ、空の文字列。空の並びは、何も見ていないので、合わない。"""
    if type(cycles) not in (list, tuple):
        return "結果の perf に cycles が無い"
    if not cycles:
        return "cycles が空（draw() の呼び出しの記しが、1件も無い）"
    for index, row in enumerate(cycles):
        problem = row_problem(row)
        if not problem and index and row[1] < cycles[index - 1][1]:
            problem = "別に読んだ時刻が、前の呼び出しより戻っている"
        if problem:
            return f"cycles の {index} 件目：{problem}（{row!r}）"
    return ""


def wrong_calls(cycles) -> list:
    """間引きの決まりを、自分の式で回し直して、アプリの判断が違った呼び出しの番号（0始まり）を返す。

    時刻は「別に読んだ時刻」を使う。「前回の実描画」は、アプリが実際に描いた呼び出し（1回の食い違いを、後の全部の食い違いに広げない）。
    頭の、最初の実描画までは、前回の実描画が、慣らしの間にあって見えない。分かっている分（この範囲で数えたtick数と時間。ほんとうの値は、
    これ以上）だけで描くはずと決まるのに、描いていなければ、食い違い。描いていれば、合っているとみなす。
    """
    wrong = []
    ticks, since_ms, seen_a_render = 0, cycles[0][1], False
    for index, (_, clock_ms, _, new_ticks, rendered) in enumerate(cycles):
        ticks += new_ticks
        waited_ms = clock_ms - since_ms
        due = ticks >= RENDER_AFTER_TICKS or (ticks >= 1 and waited_ms >= RENDER_AFTER_MS)
        on_the_edge = ticks == 1 and abs(waited_ms - RENDER_AFTER_MS) <= EDGE_MS
        unknown = not seen_a_render and rendered
        if rendered != due and not on_the_edge and not unknown:
            wrong.append(index)
        if rendered:
            ticks, since_ms, seen_a_render = 0, clock_ms, True
    return wrong


def clock_gap_ms(cycles):
    """渡した時刻と、別に読んだ時刻の差の最大（ms）。時刻を渡していない（None の）呼び出しが1つでもあれば None。"""
    if any(gate_ms is None for gate_ms, *_ in cycles):
        return None
    return max(abs(gate_ms - clock_ms) for gate_ms, clock_ms, *_ in cycles)


def count_skips(cycles) -> tuple:
    """画面の更新の抜けを数える。返すのは (環境の抜け, アプリの抜け)。

    全部の抜けは、最初から最後までの時間に入るはずの間の数 − 実際の間の数。
    アプリの抜けは、直前の周期（前の呼び出し）の長さが 16.7 ms 以上の所の、遅れ（呼び出しの間 − 16.7 ms）を足し合わせて、16.7 ms で割った数。
    全部の抜けを超えない（重い周期の後に追い付いて、全体では遅れていない列を、抜けに数えない）。
    環境の抜けは、残り。間を1つずつ丸めて数えると、間が20〜25 msに延びて少しずつ遅れる抜けが、0回になる（実測：840 tickで41回抜けたうち、
    4回しか数えられない）。片方だけを足し合わせで数えると、アプリの少しずつの遅れが、環境のせいになる。
    """
    all_skips = max(0, round((cycles[-1][1] - cycles[0][1]) / FRAME_MS) - (len(cycles) - 1))
    late_ms = 0.0
    for before, after in zip(cycles, cycles[1:]):
        length_ms = before[2]
        if length_ms is None or length_ms >= FRAME_MS:
            late_ms += max(0.0, after[1] - before[1] - FRAME_MS)
    app_skips = min(all_skips, round(late_ms / FRAME_MS))
    return all_skips - app_skips, app_skips


def steady_cycles(first_tick: int, last_tick: int, length_ms: float = 6.0) -> list:
    """抜けも食い違いも無い、合格の形の cycles。1 tickに1回呼ばれ、奇数のtickで実描画する（起動の最初の draw() が、1 tick目に描くため）。

    テストと、道具 selftest-break の「前回の実行が残した結果」の見本に使う。判定には使わない。
    """
    return [
        [round((tick - first_tick) * FRAME_MS, 2), round((tick - first_tick) * FRAME_MS, 2), length_ms if tick % 2 else 0.5, 1, tick % 2 == 1]
        for tick in range(first_tick, last_tick + 1)
    ]


def read(result) -> Reading:
    """アプリの結果（辞書）の perf の cycles を読んで、数える。"""
    perf = result.get("perf") if isinstance(result, dict) else None
    cycles = perf.get("cycles") if isinstance(perf, dict) else None
    why = cycles_problem(cycles)
    if why:
        return Reading(why=why)
    env_skips, app_skips = count_skips(cycles)
    return Reading(
        calls=len(cycles), renders=sum(1 for row in cycles if row[4]), mismatches=len(wrong_calls(cycles)),
        clock_gap_ms=clock_gap_ms(cycles), env_skips=env_skips, app_skips=app_skips,
    )


def gate_checks(reading: Reading, budgets: dict) -> list:
    """アプリの間引きの確かめ2つ。返すのは [(名前, 合っているか, 合わないときの文)]。読めなければ、2つとも、合格にしない。"""
    limit_ms = budgets[BUDGET_CLOCK]
    gap_ms = reading.clock_gap_ms
    return [
        (
            GATE_MISMATCH,
            reading.mismatches == 0,
            f"間引きの判断が、決まり（{RENDER_AFTER_TICKS} tick以上、または1 tick以上かつ {RENDER_AFTER_MS:g} ms以上）と違う呼び出しが "
            f"{reading.mismatches} 件（0件のはず。{reading.calls} 回の呼び出しのうち）{reading.why}",
        ),
        (
            GATE_CLOCK,
            gap_ms is not None and gap_ms <= limit_ms,
            f"間引きへ渡した時刻と、別に読んだ時刻の差が、最大 {gap_ms} ms（{limit_ms:g} ms以内のはず。None は、渡していない呼び出しがある）{reading.why}",
        ),
    ]


def why_not_again(failed: list, result, reading: Reading, budgets: dict) -> str:
    """測り直してはいけない理由の文。測り直してよければ、空の文字列。failed は、外れた確かめの名の並び。"""
    others = [name for name in failed if name not in RATE_CHECKS + TIME_CHECKS]
    if not failed:
        return "外れた確かめが無い"
    if others:
        return f"毎秒の回数と処理時間のほかの確かめも外れた：{others}"
    perf = result.get("perf") if isinstance(result, dict) and isinstance(result.get("perf"), dict) else {}
    if not all(is_number(perf.get(name)) for name in (*RATE_CHECKS, *failed)):
        return "毎秒の回数か、処理時間が、測れていない"
    if reading.mismatches != 0:
        return f"間引きの判断の食い違いが {reading.mismatches} 件"
    if reading.app_skips is None or reading.app_skips > budgets[BUDGET_APP_SKIPS]:
        return f"アプリの抜けが {reading.app_skips} 回（{budgets[BUDGET_APP_SKIPS]} 回まで）"
    return "環境の抜けが無い" if set(failed) & set(RATE_CHECKS) and not reading.env_skips else ""


def may_measure_again(failed: list, result, reading: Reading, budgets: dict) -> bool:
    """測り直してよいか。条件は、頭の注のとおり。"""
    return not why_not_again(failed, result, reading, budgets)


def times_always_missed(missed: list) -> list:
    """どの回でも外れた、処理時間の線の名の並び。missed は、回ごとの、外れた確かめの名の並び。線ごとに見る（1回でも線の内なら、その線は、線の内）。"""
    return [check for check in TIME_CHECKS if missed and all(check in failed for failed in missed)]


def time_words(tries: list, prefix: str = "", at_least: int = 2) -> str:
    """最後の1行に出す、測った回の、処理時間の全部（更新1回:実描画1回の、95%点。ms）。at_least 回より少なければ、空の文字列（1回で決まったら、
    値は、別に出ている。次の回の結果が読めずに終わるときは、別には出ないので、呼ぶ側が 1 を渡す）。"""
    if len(tries) < at_least:
        return ""
    perfs = [result.get("perf") if isinstance(result, dict) and isinstance(result.get("perf"), dict) else {} for result, _ in tries]
    return f"{prefix}times=" + "/".join(":".join(str(perf.get(check)) for check in TIME_CHECKS) for perf in perfs)


def attempt_words(name: str, tries: list, prefix: str = "") -> str:
    """最後の1行に出す、測った回数と、全部の回の値。tries は、回ごとの (結果, Reading)。回どうしは「/」で並べる。

    prefix は、値の名の頭に付ける語（走行の場面は drive_、リプレイの場面は replay_）。<筋書き>_attempts=、gate_mismatch=、env_skips=、app_skips=、
    rates=（更新の毎秒の回数:実描画の毎秒の回数）。
    """
    def joined(values) -> str:
        return "/".join(str(value) for value in values)

    rates = []
    for result, _ in tries:
        perf = result.get("perf") if isinstance(result, dict) and isinstance(result.get("perf"), dict) else {}
        rates.append(":".join(str(perf.get(check)) for check in RATE_CHECKS))
    readings = [reading for _, reading in tries]
    return (
        f"{name}_attempts={len(tries)} {prefix}gate_mismatch={joined(reading.mismatches for reading in readings)}"
        f" {prefix}env_skips={joined(reading.env_skips for reading in readings)}"
        f" {prefix}app_skips={joined(reading.app_skips for reading in readings)} {prefix}rates={joined(rates)}"
    )
