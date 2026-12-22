"""運転役に周回させて、事故とラップを数える。決まりは docs/design/stage1.md の「道具 drive」。

  python3 tools/drive.py                 短い回（全体の検証の手順 drive）。4車種 × アナログとデジタル × 種1つ × （発進の周 ＋ 1周）
  python3 tools/drive.py --long          長い回（段1の通過条件の1つ目と2つ目）。4車種 × 2つの操作 × 種3つ × （発進の周 ＋ 10周）
  引数（どれかを渡すと、条件の一部だけの回か、値を替えた回になり、測れても2）：
    --car ID、--input analog|digital、--seed N、--laps N（計時する周の数。発進の周は含まない）、--grip X
    --set 鍵=値   操作補正の固定の値（assists.json の fixed）を、その回だけ替える（何度でも書ける。調べもの用）
  --jobs N       車ごとに1プロセスで、同時に回す数（短い回の既定は1、長い回は4）。答えは変わらない

世界は、純Pythonで回す（pyxel は読み込まない）。コースはアカネ・ショート、車は標準のまま、走らせ方は、道具の走らせ方（tools/input_reference.py の
tool_options()）。運転役（tools/driver.py）が、入力フレームだけで走らせる。世界の種は0、運転役の種は、長い回が1、2、3、短い回が1（結果を
見て替えない）。
数えるもの（Incidents）。線は、下の定数。段1の設計で決めたもので、以後は変えない：
  スピン              速さが SPIN_MIN_M_S を超え、車体の滑り角が SPIN_RAD を超えた。SPIN_EVERY_TICKS に1回まで
  4輪の脱輪           4輪とも、路面が、舗装でも縁石でもない。戻るまで1回
  壁への接触          世界の wall_hits（当たり始めの全部）
  コース中央へ戻す    速さ STUCK_M_S 未満が STUCK_TICKS、または、コースの向きとの差 WRONG_WAY_RAD 超が WRONG_WAY_TICKS 続いたら、世界の
                      return_to_center() を呼ぶ
  路肩へのはみ出し    2輪以上が、舗装でも縁石でもない。戻るまで1回。数えて出すだけで、線にしない
周：世界の出来事 lap と void_lap（無効の周）の両方を数え、1つ目を発進の周とする。平均ラップに入れるのは、2つ目から後の、有効な周（lap）だけ。
  理想のラップは、同じ車が、限界の全部を使って（grip 1.0）、理想ラインを走る時間（cp_core/ideal_line.py）。
1回の上限は、理想のラップ × TIME_LIMIT × 周の数（発進の周を含む）。それまでに、決めた周を数え終わらない組が1つでもあれば、2にする（周回判定が
壊れて数えられないときに、走れた分だけで、合格しない）。
出力：組ごとに1行。事故ごとに1行（周、コーナーの名、コースに沿った距離、1秒前の速さ・滑り角・舵・アクセル・ブレーキ）。最後の1行に、合計。
終了コード：0＝全部の組が、周を終え、事故が線の内（長い回は0、短い回は tools/budgets.json の drive_short_incidents_max）で、平均ラップが、理想の
ラップの RATIO_MAX 倍以内。1＝事故か、比が、線を外れた。2＝周を終えない組がある（failed=laps）、定義データが読めない、一部だけの回か、値を
替えた回（reason=partial）。
"""
import argparse
import functools
import json
import math
import sys
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from typing import NamedTuple

import input_reference
from _common import FAIL, INCOMPLETE, OK, finish, load_budgets
from driver import ON_ROAD, WHEELS_OFF, Driver, DriverConfig, ideal_of, profile_of

from cp_app import data_files  # noqa: E402 - cp_app と cp_core への道は、input_reference が足す
from cp_core import controls, datadefs  # noqa: E402
from cp_core.fixed_loop import TICK_HZ  # noqa: E402
from cp_core.race import EVENT_LAP, EVENT_VOID_LAP  # noqa: E402
from cp_core.sim import Sim  # noqa: E402

TRACK_ID = "akane_short"
CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")
INPUTS = ("analog", "digital")
GRIP = 0.72  # 運転役の、グリップの使い方（計画の通過条件）
LONG_SEEDS, SHORT_SEEDS = (1, 2, 3), (1,)
LONG_LAPS, SHORT_LAPS = 10, 1  # 計時する周の数（発進の周は、含まない）
LONG_JOBS, SHORT_JOBS = 4, 1
RATIO_MAX = 1.27  # 平均ラップ ÷ 理想のラップ の上限（計画の通過条件）
TIME_LIMIT = 1.5  # 1回の上限。理想のラップに掛ける
# --- 事故を数える線（段1の設計の「道具 drive」の表） ---
SPIN_MIN_M_S, SPIN_RAD, SPIN_EVERY_TICKS = 4.0, 0.7, 120
STUCK_M_S, STUCK_TICKS = 1.5, 240
WRONG_WAY_RAD, WRONG_WAY_TICKS = 1.9, 150
# 事故の種類。並びは、出す順。
SPIN, OFF, WALL, RECOVERY = INCIDENTS = ("spins", "off", "walls", "recoveries")
EDGE = "edge"  # 路肩へのはみ出し。事故に数えない
BEFORE_TICKS = 60  # 事故の行に出す状態を、何tick前から取るか（1秒）


class Case(NamedTuple):
    """1回ぶんの条件。"""

    car: str  # 車の id
    analog: bool  # アナログ操作か
    seed: int  # 運転役の種
    laps: int  # 計時する周の数（発進の周は、含まない）
    grip: float  # グリップの使い方
    changes: tuple = ()  # 操作補正の固定の値の、替える分。(鍵, 値) の並び


class Happening(NamedTuple):
    """起きたこと1つ（事故か、路肩へのはみ出し）と、その1秒前の状態。"""

    kind: str  # INCIDENTS のどれか、または EDGE
    lap: int  # 何周目か（発進の周が1）
    corner: str  # コーナーの名（外なら、直前のコーナーの終わりからの距離つき）
    s: float  # コースに沿った距離（m）
    before: tuple  # 1秒前の (速さ m/s, 滑り角 rad, 舵角 rad, アクセル, ブレーキ)


class Result(NamedTuple):
    """1回ぶんの結果。"""

    case: Case
    laps: int  # 数えた周（発進の周と、無効の周も入る）
    counts: dict  # {種類: 回数}。INCIDENTS と EDGE
    mean_s: object  # 平均ラップ（秒）。平均に入る周が無ければ None
    ideal_s: float  # 理想のラップ（秒）
    happenings: tuple  # 起きたこと（Happening）の並び。起きた順

    @property
    def ratio(self):
        """平均ラップ ÷ 理想のラップ。平均に入る周が無ければ None。"""
        return None if self.mean_s is None else self.mean_s / self.ideal_s


class Incidents:
    """事故の数え。毎tick、sim.step() の後に update(sim) を1回呼ぶ。動けないときに、コース中央へ戻すのも、ここ。"""

    def __init__(self) -> None:
        self.counts = dict.fromkeys((*INCIDENTS, EDGE), 0)
        self._quiet = 0  # 次のスピンを数えるまでの、残りのtick数
        self._all_off = self._some_off = False  # 前のtickで、4輪とも（2輪以上が）道の外にいたか
        self._wall_hits = 0  # 前のtickまでの、壁に当たった回数
        self._stuck = self._wrong_way = 0  # 続いているtick数

    def update(self, sim) -> tuple:
        """このtickで起きたことの、種類の並び（無ければ、空）。"""
        car, found = sim.car, []
        self._quiet = max(0, self._quiet - 1)
        if car.speed > SPIN_MIN_M_S and abs(car.body_slip) > SPIN_RAD and self._quiet == 0:
            found.append(SPIN)
            self._quiet = SPIN_EVERY_TICKS
        off = sum(name not in ON_ROAD for name in sim.wheel_surfaces)
        if off == len(sim.wheel_surfaces) and not self._all_off:
            found.append(OFF)
        if off >= WHEELS_OFF and not self._some_off:
            found.append(EDGE)
        self._all_off, self._some_off = off == len(sim.wheel_surfaces), off >= WHEELS_OFF
        found += [WALL] * (sim.wall_hits - self._wall_hits)
        self._wall_hits = sim.wall_hits
        turned = math.remainder(car.heading - sim.track.pose_at(sim.s)[2], 2.0 * math.pi)  # コースの向きとの差
        self._stuck = self._stuck + 1 if car.speed < STUCK_M_S else 0
        self._wrong_way = self._wrong_way + 1 if abs(turned) > WRONG_WAY_RAD else 0
        if self._stuck >= STUCK_TICKS or self._wrong_way >= WRONG_WAY_TICKS:
            found.append(RECOVERY)
            sim.return_to_center()
            self._stuck = self._wrong_way = 0
        for kind in found:
            self.counts[kind] += 1
        return tuple(found)


class LapTally:
    """周の数えと、平均に入れるラップ。毎tick、sim.step() の後に update(sim) を1回呼ぶ。"""

    def __init__(self) -> None:
        self.done = 0  # 数えた周（発進の周と、無効の周も入る）
        self.times_ms = []  # 平均に入れるラップ（ミリ秒）。2つ目から後の、有効な周

    def update(self, sim) -> None:
        for event in sim.lap_events:
            if event.kind in (EVENT_LAP, EVENT_VOID_LAP):
                self.done += 1
                # 無効の周では、last_ms に、前の周の値が残っている。
                if self.done > 1 and event.kind == EVENT_LAP:
                    self.times_ms.append(sim.laps.last_ms)

    @property
    def mean_s(self):
        return sum(self.times_ms) / len(self.times_ms) / 1000.0 if self.times_ms else None


def corner_at(corners: list, s: float, length: float) -> str:
    """コースに沿った距離 s（m）の所の、コーナーの名。コーナーの外なら、直前のコーナーの名と、その終わりからの距離（T4+12m）。"""
    row = min(corners, key=lambda corner: (s - corner["from_s_m"]) % length)
    past = (s - row["from_s_m"]) % length - (row["to_s_m"] - row["from_s_m"]) % length
    return row["name"] if past <= 0.0 else f"{row['name']}+{past:.0f}m"


@functools.lru_cache(maxsize=None)
def data_with(changes: tuple = ()):
    """定義データ。changes は、操作補正の固定の値の、替える分（読み込み検査を通す。知らない鍵と、範囲の外は DataError）。"""
    if not changes:
        return input_reference.load_data()
    sources = data_files.read_sources(data_files.DATA_DIR)
    name = f"assists{datadefs.SUFFIX}"
    doc = json.loads(sources[name])
    for entry in doc["assists"]:
        if entry["id"] == controls.DEFAULT_SET:
            entry["fixed"].update(changes)
    return datadefs.load_game_data({**sources, name: json.dumps(doc)})


def run_case(case: Case) -> Result:
    """1回ぶんを走らせる。発進の周と、計時する周を数え終わるか、上限まで。"""
    data = data_with(case.changes)
    sim = Sim(0, data, case.car, TRACK_ID, input_reference.tool_options())
    corners = data.entry("tracks", TRACK_ID)["corners"]
    ideal_s = profile_of(sim, ideal_of(sim), 1.0).lap_s
    driver = Driver(DriverConfig(analog=case.analog, grip=case.grip, seed=case.seed))
    incidents, tally, happenings = Incidents(), LapTally(), []
    recent = deque(maxlen=BEFORE_TICKS + 1)  # 直近の状態。頭が、1秒前
    for _ in range(math.ceil(ideal_s * TIME_LIMIT * (case.laps + 1) * TICK_HZ)):
        sim.step(driver.decide(sim))
        car, command = sim.car, sim.command
        recent.append((car.speed, car.body_slip, car.steer, command.throttle, command.brake))
        place = sim.s
        for kind in incidents.update(sim):
            happenings.append(Happening(kind, tally.done + 1, corner_at(corners, place, sim.track.length), place, recent[0]))
        tally.update(sim)
        if tally.done > case.laps:
            break
    return Result(case, tally.done, incidents.counts, tally.mean_s, ideal_s, tuple(happenings))


def standard_cases(long: bool) -> list:
    """短い回か、長い回の、条件の組の全部。車ごとに、続けて並べる。"""
    seeds, laps = (LONG_SEEDS, LONG_LAPS) if long else (SHORT_SEEDS, SHORT_LAPS)
    return [Case(car, kind == "analog", seed, laps, GRIP) for car in CAR_IDS for kind in INPUTS for seed in seeds]


def picked_cases(args) -> list:
    """引数で絞ったか、値を替えた、条件の組。"""
    cases = [case for case in standard_cases(args.long) if args.car in (None, case.car) and args.input in (None, INPUTS[0 if case.analog else 1])]
    if args.seed is not None:
        cases = list(dict.fromkeys(case._replace(seed=args.seed) for case in cases))
    changes = {"laps": args.laps, "grip": args.grip, "changes": tuple(args.set) or None}
    return [case._replace(**{name: value for name, value in changes.items() if value is not None}) for case in cases]


def run_cases(cases: list) -> list:
    return [run_case(case) for case in cases]


def run_all(cases: list, jobs: int, report) -> list:
    """全部の組を回す。車ごとにまとめて、同時に jobs プロセス。report は、結果が1つ出るたびに、組の順で呼ぶ。"""
    results = []
    if jobs == 1:
        for case in cases:
            results.append(run_case(case))
            report(results[-1])
        return results
    groups = [[case for case in cases if case.car == car] for car in dict.fromkeys(case.car for case in cases)]
    with ProcessPoolExecutor(min(jobs, len(groups))) as pool:
        for found in pool.map(run_cases, groups):
            results += found
            for result in found:
                report(result)
    return results


def print_result(result: Result) -> None:
    case, counts = result.case, " ".join(f"{name}={count}" for name, count in result.counts.items())
    lap = "mean_s=- ratio=-" if result.mean_s is None else f"mean_s={result.mean_s:.2f} ratio={result.ratio:.3f}"
    print(f"  {case.car:9s} {INPUTS[0 if case.analog else 1]:7s} seed={case.seed} laps={result.laps}/{case.laps + 1} {counts} {lap} ideal_s={result.ideal_s:.2f}")
    for happening in result.happenings:
        if happening.kind != EDGE:
            speed, slip, steer, throttle, brake = happening.before
            print(
                f"    {happening.kind}：{happening.lap}周目 {happening.corner}（s={happening.s:.0f}）。1秒前は 時速{speed * 3.6:.0f} km、滑り角 {math.degrees(slip):.1f}度、"
                f"舵 {math.degrees(steer):.1f}度、アクセル {throttle:.2f}、ブレーキ {brake:.2f}"
            )
    edges = [happening.corner.split("+")[0] for happening in result.happenings if happening.kind == EDGE]
    if edges:
        print("    路肩へのはみ出し（2輪以上）：" + "、".join(f"{name} {edges.count(name)}回" for name in dict.fromkeys(edges)) + "（コーナーの先も含む）")
    sys.stdout.flush()


def judge(results: list, incidents_max: int, partial: bool) -> tuple:
    """合否。返すのは (終了コード, 最後の1行の語)。"""
    if not results:
        return INCOMPLETE, "runs=0 reason=no_cases"
    laps, want = sum(result.laps for result in results), sum(result.case.laps + 1 for result in results)
    totals = {name: sum(result.counts[name] for result in results) for name in (*INCIDENTS, EDGE)}
    ratios = [result.ratio for result in results]
    worst = "-" if None in ratios else f"{max(ratios):.3f}"
    words = f"runs={len(results)} laps={laps}/{want} " + " ".join(f"{name}={totals[name]}" for name in INCIDENTS) + f" worst_ratio={worst} edge={totals[EDGE]}"
    failed = []
    if sum(totals[name] for name in INCIDENTS) > incidents_max:
        failed.append("incidents")
    if None in ratios or max(ratios) > RATIO_MAX:  # 平均に入る周が無い組は、比を出せない。合格にしない
        failed.append("ratio")
    code = FAIL if failed else OK
    if any(result.laps < result.case.laps + 1 for result in results):
        failed.insert(0, "laps")
        code = INCOMPLETE
    if failed:
        words += f" failed={','.join(failed)}"
    if partial:
        return INCOMPLETE, f"{words} reason=partial"
    return code, words


def changed_value(text: str) -> tuple:
    """--set の「鍵=値」。値は、数。"""
    key, mark, value = text.partition("=")
    try:
        if key and mark:
            return key, float(value)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"{text!r} は「鍵=数」でない")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="運転役に周回させて、事故とラップを数える")
    ap.add_argument("--long", action="store_true", help="長い回（種3つ × 10周）")
    ap.add_argument("--jobs", type=int, default=None, metavar="N", help=f"同時に回すプロセスの数（既定は、短い回が {SHORT_JOBS}、長い回が {LONG_JOBS}）")
    ap.add_argument("--car", choices=CAR_IDS, default=None, help="この車だけ")
    ap.add_argument("--input", choices=INPUTS, default=None, help="この操作だけ")
    ap.add_argument("--seed", type=int, default=None, metavar="N", help="運転役の種を、これ1つにする")
    ap.add_argument("--laps", type=int, default=None, metavar="N", help="計時する周の数（発進の周は、含まない）")
    ap.add_argument("--grip", type=float, default=None, metavar="X", help=f"グリップの使い方（既定は {GRIP}）")
    ap.add_argument("--set", type=changed_value, action="append", default=[], metavar="KEY=VALUE", help="操作補正の固定の値を、この回だけ替える")
    args = ap.parse_args(argv)
    jobs = (LONG_JOBS if args.long else SHORT_JOBS) if args.jobs is None else args.jobs
    if jobs < 1:
        ap.error("--jobs は1以上")
    if args.laps is not None and args.laps < 1:
        ap.error("--laps は1以上")
    try:
        cases = picked_cases(args)
        for case in cases:  # 引数の値の誤り（種、グリップ、知らない鍵、範囲の外）を、回す前に見つける
            DriverConfig(analog=case.analog, grip=case.grip, seed=case.seed)
            data_with(case.changes)
        incidents_max = 0 if args.long else int(load_budgets()["drive_short_incidents_max"])
        results = run_all(cases, jobs, print_result)
    except (KeyError, ValueError) as exc:  # DataError は ValueError の仲間。KeyError は、下限の値が無い
        print(f"  drive: {type(exc).__name__}: {exc}")
        return finish("drive", INCOMPLETE, "runs=0 reason=cannot_run")
    code, words = judge(results, incidents_max, partial=cases != standard_cases(args.long))
    return finish("drive", code, f"{words} mode={'long' if args.long else 'short'}")


if __name__ == "__main__":
    sys.exit(main())
