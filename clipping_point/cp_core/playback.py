"""リプレイの再生（純Python）。録り終えたもの（cp_core/replay.py の Replay）を、好きな時刻、好きな速さで読み出す。決まりは docs/design/stage2.md の5章。

使い方：Playback(リプレイ, 読み込んだ定義) を作り、1 tickに1回 step() を呼ぶ。絵とHUDは moment()、音は heard() から作る。操作のボタン、カメラ、HUDの入り切りは、
リプレイの画面（cp_core/replay_screen.py）が持つ。
時刻は2つの整数：再生位置 pos（1/240秒。1 tickが4、回分の間隔が12）と、時点の値を引く口 moment_at() が受ける at（256分の1 tick。出来事の tick × 256 ＋ sub と同じ
  単位。回分の間隔が768）。どちらも、残っている頭の回分が0。moment() は moment_at(pos × 64)。
その時点の値（Moment）：世界（cp_core.sim の Sim）と同じ名の属性を持つ、読むだけの物。camera.car_pose_of()、car_shape.car_look_of()、views.race_view() へ、世界の代わりに渡す。
  つなぐ欄    位置、向き、舵、回転数、加速度、カメラを回す角、速さ、前へ動いた距離の積み上げ。前後の回分の間を、直線でつなぐ。向きは、整数のまま、近い側へ折り返してから
  手前の値    ギア、灯と印、アクセル、縁石、タイヤの音。いつも、手前の回分の値
  切れ目      頭、終わり、「補間しない印」のある回分の手前。ここをまたいで、つながない：次の回分までは、全部、手前の値のまま。速さは、切れ目の側の差を使わない
  速さ        録ったtickでは、前後1回分の位置の差から。切れ目の隣は、片側だけ。両側が切れ目なら0
  積み上げ    続く2回分の位置の差を、2つの向きの真ん中の向きへ写した長さ（後退は負）を、開いた時に、1度だけ足し上げる。切れ目では0を足す
  高さと傾き  つないだ位置と向きから、コースの表で引く。照会は、1つの時点で1回
  周回        頭の状態から、出来事を advance() で順に当てた表を、開いた時に、1度だけ作る。出来事の時刻が at と同じなら、当てた後
同じ at なら、どこから来ても、同じ値になる（前の時点の値を、答えに使わない。照会へ渡す前回の区間と、直近の答えの控えは、速さのためだけ）。
逆向きの表示（WRONG WAY）は、続いた長さで決まり、飛ぶと作れないので、持たない（race_view() へは、呼ぶ側が False を渡す）。
"""
from bisect import bisect_right
from math import atan, cos, hypot, pi, sin
from typing import NamedTuple

from cp_core import track, vehicle
from cp_core import setup as car_setup
from cp_core.audio_model import Sounds
from cp_core.fixed_loop import TICK_HZ
from cp_core.race import FinishedLap
from cp_core.replay import (
    CAR_SELF, CONTACT, CONTACT_PARTS, HEADING_COUNT, LAP, LAP_ENDS, LAP_STARTS, LAYOUT, RECOVER, RESYNC, SAMPLE, SIZES, SUBS, TWO_PI, Head, Replay, advance,
    unpack_sample,
)

POS_PER_TICK = 4  # 再生位置の単位は 1/240 秒
SPEEDS = (-8, 1, 2, 4, 8, 16)  # 1 tickで進む量。巻き戻し（2倍）、1/4、1/2、等速、2倍、4倍
NORMAL = SPEEDS.index(POS_PER_TICK)  # 等速の番号
AT_PER_POS = SUBS // POS_PER_TICK  # 再生位置の1つは、256分の1 tick の、いくつ分か
LAP_BACK_POS = TICK_HZ // 2 * POS_PER_TICK  # 前の周へ飛ぶとき、いまの周の頭からこれ（0.5秒）以内なら、もう1つ前の頭へ
JUMP_BIT = LAYOUT["bits"]["flags"]["jump"]  # 旗の中の、補間しない印のビットの番号


# --- その時点の値 ---
class CarState(NamedTuple):
    """車の値。名と単位は、cp_core.vehicle の Car と同じ。"""

    x: float
    z: float
    heading: float  # rad（−π〜π）
    steer: float
    rpm: float
    gear: int
    speed: float
    axf: float
    ayf: float


class CommandState(NamedTuple):
    """車へ渡した指令のうち、見た目と音に要るもの。名は、cp_core.controls の Command と同じ。"""

    throttle: float  # アクセル（0〜1。変速中は0）
    brake: float  # 尾灯が点いていれば1、でなければ0（踏んだ量は、録っていない）
    abs_active: bool
    tcs_active: bool
    counter: bool


class LapState(NamedTuple):
    """周回の状態。名と意味は、cp_core.race の LapCounter と同じ。"""

    laps: int
    history: tuple
    best_ms: int | None
    lap_start: float | None  # いまの周の始まり（秒。Moment.tick ÷ 60 と同じ起点。頭より前なら負）。ライン待ちなら None
    lap_valid: bool


class Moment(NamedTuple):
    """その時点の値。世界（cp_core.sim の Sim）と同じ名の属性と、画面の状態（cp_core.flow の Flow）が持つ値。書き換えられない。"""

    car: CarState
    command: CommandState
    laps: LapState
    spec: vehicle.CarSpec  # 車の値（録ったセッティングを当てたもの）
    track: track.Track  # コースの表
    tick: float  # 時刻（tick。小数のまま）
    height: float  # 車の下の、路面の高さ（m）
    pitch: float  # 路面の、前後の傾きの角度（rad）
    roll: float
    s: float  # コースに沿った距離（m）
    car_id: str
    turn: float  # 滑りに合わせて、カメラを回す角（rad。DRIFT CAM の入り切りを見る前）
    rolled: float  # 車の前へ動いた距離の積み上げ（m。頭の回分が0）
    finished: FinishedLap | None  # HUDの「終えた周」


def _turned(before: int, after: int) -> int:
    """向きの整数 before から after への、近い側の差（−半周以上、半周未満）。"""
    return (after - before + HEADING_COUNT // 2) % HEADING_COUNT - HEADING_COUNT // 2


def _lap_state(head: Head) -> LapState:
    """周回の状態を、世界の周回判定と同じ名と単位（周の始まりは秒）にする。"""
    start = None if head.lap_start is None else (head.lap_start[0] + head.lap_start[1] / SUBS) / TICK_HZ
    return LapState(head.laps, head.history, head.best_ms, start, head.lap_valid)


# --- 再生 ---
class Playback:
    """リプレイ1本の再生。再生位置、速さ、止まっているかを持つ。リプレイは、読むだけ。"""

    def __init__(self, replay: Replay, data) -> None:
        """data は、読み込んだ定義（GameData）。車とコースの項目は、ここで1度だけ引く。開いた直後は、頭、等速、止まっていない。"""
        self._made = replay  # 受け取ったリプレイ。読むだけ
        car = replay.cars[CAR_SELF]
        self._car_id = car.car_id
        self._spec = vehicle.spec_from_entry(car_setup.apply_setup(data.entry("cars", car.car_id), car.setup))
        self._track = track.build_track(data.entry("tracks", replay.track_id))
        self._grid, self._samples, self._count = replay.grid, replay.samples[CAR_SELF], replay.count
        self._gap = replay.rate * SUBS  # 回分の間隔（256分の1 tick）
        self._read_samples(replay)
        self._read_events(replay)
        self._end = (replay.count - 1) * replay.rate * POS_PER_TICK
        self._pos, self._speed, self._paused = 0, NORMAL, False
        self._sounding = False  # 直近の step() が、等速で、ちょうど1 tick進んだか（音を鳴らすtickか）
        self._near = None  # 直近の照会の (at, 区間の番号)
        self._last = None  # 直近に引いた (at, 手前の回分, その時点の値)

    # --- 開いた時に、1度だけ作る表 ---
    def _read_samples(self, replay: Replay) -> None:
        """回分ごとの、切れ目、速さ、積み上げ。位置、向き、旗の欄だけを、整数のまま読む（全部の欄は、時点の値を引くときに戻す）。"""
        columns = dict(zip(SIZES, zip(*SAMPLE.iter_unpack(self._samples))))
        step_x, step_z = SIZES["x"] * self._grid.step_x_um * 1e-6, SIZES["z"] * self._grid.step_z_um * 1e-6  # 1刻み（m）
        xs, zs = [number * step_x for number in columns["x"]], [number * step_z for number in columns["z"]]  # 原点からの位置（使うのは、差だけ）
        headings, angle = columns["heading"], SIZES["heading"]
        # cuts[i] は、回分 i の手前が、切れ目か。頭の手前と、最後の回分の後ろ（番号が、回分の数）も、切れ目。
        cuts = [True, *(bool(flags >> JUMP_BIT & 1) for flags in columns["flags"][1:]), True]
        speeds, rolled, total = [], [], 0.0
        for index in range(self._count):
            before, after = index if cuts[index] else index - 1, index if cuts[index + 1] else index + 1
            span_s = (after - before) * replay.rate / TICK_HZ
            speeds.append(hypot(xs[after] - xs[before], zs[after] - zs[before]) / span_s if after > before else 0.0)
            if before < index:
                middle = (headings[before] + 0.5 * _turned(headings[before], headings[index])) * angle
                total += (xs[index] - xs[before]) * cos(middle) + (zs[index] - zs[before]) * sin(middle)
            rolled.append(total)
        self._headings, self._cuts, self._speeds, self._rolled = headings, cuts, speeds, rolled

    def _read_events(self, replay: Replay) -> None:
        """出来事ごとの、時刻（at）、当てた後の周回の状態と終えた周、接触の速さ。周の頭の、再生位置。"""
        events, head, finished = replay.events, replay.head, None
        self._event_ats = [event.tick * SUBS + event.sub for event in events]
        self._lap_states = [(_lap_state(head), None)]  # 番号は、当てた出来事の数
        for event in events:
            head = advance(head, event)
            if event.kind in LAP_ENDS:
                finished = FinishedLap(event.tick + (event.sub > 0), event.b, event.kind == LAP)  # 終えたtickは、越えた時刻を含むtickの終わり（走行と同じ）
            elif event.kind in (RESYNC, RECOVER):
                finished = None
            self._lap_states.append((_lap_state(head), finished))
        self._contacts = [event.a / CONTACT_PARTS if event.kind == CONTACT else 0.0 for event in events]  # m/s
        # 再生位置へは、切り上げる。切り捨てると、飛んだ先が、ラインを越える前になり、止めている間、1つ前の周が出続ける。
        self._lap_heads = sorted({-(-at // AT_PER_POS) for at, event in zip(self._event_ats, events) if event.kind in LAP_STARTS})

    # --- 読む口 ---
    @property
    def made(self) -> Replay:
        """再生しているリプレイ（作るときに受け取った物、そのもの）。"""
        return self._made

    @property
    def pos(self) -> int:
        """再生位置（1/240秒）。"""
        return self._pos

    @property
    def end(self) -> int:
        """最後の回分の、再生位置。"""
        return self._end

    @property
    def speed(self) -> int:
        """いまの速さ（SPEEDS の番号）。"""
        return self._speed

    @property
    def paused(self) -> bool:
        """止まっているか。"""
        return self._paused

    # --- 操作 ---
    def step(self) -> None:
        """1 tickに1回呼ぶ。いまの速さで進めて、端で切る。端に着いたら、止まる。止まっていれば、何もしない。"""
        self._sounding = False
        if self._paused:
            return
        before = self._pos
        self._pos = max(0, min(self._end, before + SPEEDS[self._speed]))
        self._paused = self._at_the_edge()
        self._sounding = self._speed == NORMAL and self._pos - before == POS_PER_TICK

    def toggle(self) -> None:
        """再生と一時停止。等速で動いていれば、止める。ほか（止まっている、等速でない）は、等速で動かす。終わりにいるときは、頭から。"""
        self._sounding = False
        if self._speed == NORMAL and not self._paused:
            self._paused = True
            return
        if self._pos == self._end:
            self._pos = 0
        self._speed, self._paused = NORMAL, False

    def pause(self) -> None:
        """止める。速さと再生位置は、変えない。何度呼んでも同じ。外から止める口（操作のメニューを開いた、タブが隠れた）。再開は、resume()（同じ速さで）、toggle()（等速で）、
        change_speed()。"""
        self._paused, self._sounding = True, False

    def resume(self) -> None:
        """いまの速さのまま、動かす。端で、その先へは進めない速さなら、止まったまま。操作のメニューを閉じたときの口（開く前に動いていたかは、呼ぶ側が覚える）。"""
        self._paused, self._sounding = self._at_the_edge(), False

    def change_speed(self, step: int) -> None:
        """速さを、1つ隣へ（step は −1 か +1。並びの端で止まる）。その速さで進める所にいれば、動く。端で、その先へは進めない速さなら、止まる。"""
        self._sounding = False
        self._speed = max(0, min(len(SPEEDS) - 1, self._speed + step))
        self._paused = self._at_the_edge()

    def seek(self, pos: int) -> None:
        """再生位置を、pos へ（0から終わりまでに切る）。止まっているかは、変えない。"""
        self._sounding = False
        self._pos = max(0, min(self._end, pos))

    def lap_back(self) -> None:
        """前の周：いまの周の頭へ。頭から0.5秒以内なら、もう1つ前の頭へ。無ければ、録った頭へ。"""
        known = bisect_right(self._lap_heads, self._pos)
        if known and self._pos - self._lap_heads[known - 1] <= LAP_BACK_POS:
            known -= 1
        self.seek(self._lap_heads[known - 1] if known else 0)

    def lap_ahead(self) -> None:
        """次の周：次の周の頭へ。無ければ、終わりへ。"""
        known = bisect_right(self._lap_heads, self._pos)
        self.seek(self._lap_heads[known] if known < len(self._lap_heads) else self._end)

    def _at_the_edge(self) -> bool:
        """いまの速さの向きの、端にいるか（その先へは、進めない）。"""
        return self._pos == (0 if SPEEDS[self._speed] < 0 else self._end)

    # --- 時点の値 ---
    def moment(self) -> Moment:
        """いまの再生位置の値。"""
        return self.moment_at(self._pos * AT_PER_POS)

    def moment_at(self, at: int) -> Moment:
        """時刻 at（256分の1 tick。整数）の値。最後の回分より先は、最後の回分の値、頭より前は、頭の回分の値。"""
        return self._read(at)[1]

    def heard(self) -> Sounds | None:
        """音の要求を作る値（AudioModel.request() へ渡す）。直近の step() が、等速で、ちょうど1 tick進んだときだけ。ほかは None。

        step() を呼んだ更新にだけ、1回読む（呼ばない更新で読むと、前の値が、もう1度返り、効果音が鳴り直す。その更新は、request() へ None を渡す）。

        ほか：止まっている、等速でない、飛んだ（seek()、頭出し）か操作した後の、まだ step() していない間、端で1 tick分は進めなかった。
        変速の音は、このtickで新しい回分に入り、ギアが、前の回分と違うとき（切れ目では、鳴らさない）。接触は、前の位置より後、いまの位置までの、いちばん速いもの。
        """
        if not self._sounding:
            return None
        at, before = self._pos * AT_PER_POS, (self._pos - POS_PER_TICK) * AT_PER_POS
        sample, moment = self._read(at)
        index = at // self._gap
        entered = index != before // self._gap and not self._cuts[index]
        contacts = self._contacts[bisect_right(self._event_ats, before):bisect_right(self._event_ats, at)]
        return Sounds(
            self._spec, moment.car.rpm, sample.throttle, moment.car.speed, sample.tyre, sample.amount, sample.kerb, max(contacts, default=0.0),
            entered and unpack_sample(self._grid, self._samples, index - 1).gear != sample.gear,
        )

    def _read(self, at: int) -> tuple:
        """時刻 at の (手前の回分, その時点の値)。直近に引いた時刻なら、控えを返す（音と絵が、同じ時点を続けて引くため）。"""
        if self._last is None or self._last[0] != at:
            self._last = at, *self._make(at)
        return self._last[1:]

    def _make(self, at: int) -> tuple:
        since = max(at, 0)
        index = min(since // self._gap, self._count - 1)
        share = 0.0 if self._cuts[index + 1] else (since - index * self._gap) / self._gap  # 手前の回分から、次の回分までの、どこか（0以上、1未満）
        here = unpack_sample(self._grid, self._samples, index)
        after = index + 1 if share > 0.0 else index
        there = unpack_sample(self._grid, self._samples, after) if share > 0.0 else here

        def between(a: float, b: float) -> float:
            return a + (b - a) * share

        x, z = between(here.x, there.x), between(here.z, there.z)
        heading = (self._headings[index] + _turned(self._headings[index], self._headings[after]) * share) * SIZES["heading"]
        heading += TWO_PI if heading <= -pi else -TWO_PI if heading > pi else 0.0
        query = self._track.query(x, z, self._hint(at))
        self._near = at, query.index
        slope_long, slope_lat = self._track.slopes(query, heading)
        laps, finished = self._lap_states[bisect_right(self._event_ats, at)]
        return here, Moment(
            car=CarState(
                x, z, heading, between(here.steer, there.steer), between(here.rpm, there.rpm), here.gear, between(self._speeds[index], self._speeds[after]),
                between(here.accel_long, there.accel_long), between(here.accel_lat, there.accel_lat),
            ),
            command=CommandState(here.throttle, 1.0 if here.lamp else 0.0, here.abs_active, here.tcs_active, here.counter),
            laps=laps, spec=self._spec, track=self._track, tick=at / SUBS, height=query.height, pitch=atan(slope_long), roll=atan(slope_lat), s=query.s, car_id=self._car_id,
            turn=between(here.turn, there.turn), rolled=between(self._rolled[index], self._rolled[after]), finished=finished,
        )

    def _hint(self, at: int) -> int | None:
        """照会へ渡す、前回の区間の番号。直近に引いた時点から、1回分以内のときだけ（離れていれば None。別の道の区間を渡さない）。"""
        return self._near[1] if self._near is not None and abs(at - self._near[0]) <= self._gap else None
