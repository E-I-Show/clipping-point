"""周回判定とラップ（純Python）。決まりは docs/design/stage1.md の「周回判定とラップ」。元は、設計時の試作（spikes/track/track.py の LapTracker）。

車1台につき、LapCounter を1つ持つ。毎tick、照会の後に、コースに沿った距離 s を渡す（update）。順位は、段3の「レース進行」の区切りで足す。
進行距離（progress）：スタートラインから測った、コースに沿った距離を、1周で折り返さずに足し続けた値（m）。後退すると減る。
  ラインの手前に置くと、負から始まる。走った距離（世界の odometer）とは別。s が1周の半分を超えて変わったら、近いほうへ折り返して読む。
門：次に通る、通過点かライン。いつも1つだけ。順は、ライン待ち → 通過点1、2、…、最後 → ライン（1周）→ 通過点1 → …。
  門を進めるのは、前向きに越えたときだけ。後退や、同じ門の越え直しで、2度数えることは無い（次の門は、進行距離の上の、ただ1つの位置）。
  越えた時刻は、tickの中を、進んだ割合で補間する。1つのtickで2つの門を越えたら、順に両方を数える。
ライン待ち（gate が0）：1周が、始まっていない状態。始まり、置き直しの後、半周を超えて後ろへ戻った後が、これになる。
  次の門は、毎tick、動く前の進行距離より大きい、最初のライン（全長の整数倍）。どこからでも、前へ走れば、いちばん近いラインで周が始まる
  （門が後ろに残って、二度と周回を数えない詰みを、作らない）。
周が始まるのは、ラインを前向きに越えた時。スタートの枠からラインまでは、計らない。止まった状態からの1周目も、ベストの対象にする。
ライン待ちに戻すのは、2つの場面。どちらも、周は数えない。
  1 tickに JUMP_M を超えて動いた（置き直し）。そのtickは、門も数えない
  最後に通った門から、半周を超えて後ろへ戻った（逆走）
無効の周（void_lap）：コース中央へ戻す操作をした周。数える（laps は増える）が、直近のラップとベストには入れず、history に無効で残す。
  次にラインを越えて始まる周は、有効。ライン待ちの間は、何もしない。コースの外を走っただけでは、無効にしない。
ラップは、ミリ秒の整数（補間した秒の差を、1,000倍して丸める）。
"""
from math import floor
from typing import NamedTuple

from cp_core.fixed_loop import TICK_HZ

JUMP_M = 40.0  # 1 tickにこれを超えて動いたら、走ったのではなく、置き直し（毎秒2,400 m。値を合わせる対象ではない）
HISTORY_MAX = 5  # history に残す周の数（直近から）
WAIT_LINE = 0  # gate の値。ライン待ち
# 出来事の種類（LapEvent.kind）。
EVENT_START = "start"  # ライン待ちから、ラインを越えた。周が始まった
EVENT_GATE = "gate"  # 通過点を越えた
EVENT_LAP = "lap"  # 有効な周を終えた
EVENT_VOID_LAP = "void_lap"  # 無効の周が、ラインを越えた
EVENT_RESYNC = "resync"  # ライン待ちに戻した


class LapEvent(NamedTuple):
    """周回の出来事1つ。"""

    kind: str  # 種類（EVENT_…）
    number: int  # start と resync は0、gate は通過点の番号（1から）、lap と void_lap は、数えた周の番号（1から）
    time_s: float  # 世界の始まりから、越えた時刻まで（秒。tickの中を補間した値）。resync は、そのtickの終わり


class FinishedLap(NamedTuple):
    """直近に終えた周。HUDが、少しの間、そのラップを出すための値。作るのは、走行では画面の状態（cp_core.flow）、再生では cp_core.playback。"""

    tick: int  # 終えたtick（そのtickを数えた後の、世界のtick）
    time_ms: int  # ラップ
    valid: bool  # 有効な周か


class LapCounter:
    """車1台の、進行距離、門、ラップ。"""

    __slots__ = (
        "progress", "laps", "gate", "lap_start", "lap_valid", "last_ms", "best_ms", "history",
        "_length", "_line_s", "_gates", "_along", "_tick", "_lap_base",
    )

    def __init__(self, track, s: float, tick: int = 0) -> None:
        """track はコースの表（cp_core.track の Track）、s はいまのコースに沿った距離（m）、tick は世界が進めたtickの数。"""
        self._length = track.length
        self._line_s = track.line_s
        self._gates = tuple((place - track.line_s) % track.length for place in track.checkpoints)  # 通過点の、ラインからの距離（通る順）
        self._along = (s - track.line_s) % track.length  # いまの、ラインからの距離（0以上、全長未満）
        self._tick = tick  # 最後に受けた s の tick
        self._lap_base = 0.0  # いまの周の始まりのラインの、進行距離。ライン待ちの間は、意味を持たない
        # 進行距離（m）。ラインの手前（半周より近い）なら、負
        self.progress = self._along - self._length if self._along > 0.5 * self._length else self._along
        self.laps = 0  # 数えた周の数（無効の周も入る）
        self.gate = WAIT_LINE  # 次に通る門。0はライン待ち、1〜は通過点の番号、通過点の数＋1は、周を終えるライン
        self.lap_start = None  # いまの周が始まった時刻（世界の始まりからの秒）。ライン待ちなら None
        self.lap_valid = True  # いまの周が、有効か。ライン待ちの間は、いつも True
        self.last_ms = None  # 直近の、有効なラップ（ミリ秒の整数）。無ければ None
        self.best_ms = None  # 有効なラップの、いちばん速い値（ミリ秒の整数）。無ければ None
        self.history = ()  # 直近の周の（ミリ秒, 有効か）の組。古い順に、HISTORY_MAX 個まで

    def update(self, s: float, tick: int) -> tuple:
        """1 tickぶん、進める。s は、このtickの終わりの、コースに沿った距離（m）。tick は、このtickを数えた後の、世界のtickの数。

        返すのは、このtickの出来事（LapEvent）の組（無ければ、空）。1 tickの中の順は、門の判定、戻りの判定。
        """
        length = self._length
        along = (s - self._line_s) % length
        moved = along - self._along
        half = 0.5 * length
        if moved > half:
            moved -= length
        elif moved < -half:
            moved += length
        before = self.progress
        after = before + moved
        since = self._tick
        self.progress, self._along, self._tick = after, along, tick
        if moved > JUMP_M or moved < -JUMP_M:
            return self._wait_for_line(tick)
        if moved > 0.0:
            events = ()
            target = self._next_gate(before)
            while before < target <= after:
                time_s = (since + (target - before) / moved * (tick - since)) / TICK_HZ
                events += (self._pass_gate(target, time_s),)
                target = self._next_gate(before)
            return events
        # 後ろへ戻った（か、止まっている）。最後に通った門から、半周を超えて戻ったら、ライン待ちに戻す。
        if self.gate != WAIT_LINE and after < self._last_gate() - half:
            return self._wait_for_line(tick)
        return ()

    def void_lap(self) -> None:
        """いまの周を、無効にする（コース中央へ戻す操作をした）。ライン待ちの間は、何もしない。"""
        if self.gate != WAIT_LINE:
            self.lap_valid = False

    def _next_gate(self, before: float) -> float:
        """次に通る門の、進行距離（m）。before は、動く前の進行距離。"""
        if self.gate == WAIT_LINE:
            return (floor(before / self._length) + 1) * self._length
        if self.gate <= len(self._gates):
            return self._lap_base + self._gates[self.gate - 1]
        return self._lap_base + self._length

    def _last_gate(self) -> float:
        """最後に通った門の、進行距離（m）。ライン待ちの間は、呼ばない。"""
        return self._lap_base if self.gate == 1 else self._lap_base + self._gates[self.gate - 2]

    def _pass_gate(self, place: float, time_s: float) -> LapEvent:
        """門を1つ通る。place は、その門の進行距離（m）、time_s は、越えた時刻（秒）。"""
        if 0 < self.gate <= len(self._gates):
            self.gate += 1
            return LapEvent(EVENT_GATE, self.gate - 1, time_s)
        if self.gate == WAIT_LINE:
            event = LapEvent(EVENT_START, 0, time_s)
        else:
            lap_ms = round((time_s - self.lap_start) * 1000.0)
            self.laps += 1
            self.history = (*self.history, (lap_ms, self.lap_valid))[-HISTORY_MAX:]
            if self.lap_valid:
                self.last_ms = lap_ms
                self.best_ms = lap_ms if self.best_ms is None or lap_ms < self.best_ms else self.best_ms
            event = LapEvent(EVENT_LAP if self.lap_valid else EVENT_VOID_LAP, self.laps, time_s)
        # 新しい周が始まる。
        self.gate, self.lap_start, self.lap_valid, self._lap_base = 1, time_s, True, place
        return event

    def _wait_for_line(self, tick: int) -> tuple:
        """ライン待ちに戻す。すでにライン待ちなら、何も起きていない（出来事は無い）。"""
        if self.gate == WAIT_LINE:
            return ()
        self.gate, self.lap_start, self.lap_valid = WAIT_LINE, None, True
        return (LapEvent(EVENT_RESYNC, 0, tick / TICK_HZ),)
