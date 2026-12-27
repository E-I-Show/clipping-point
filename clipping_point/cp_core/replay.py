"""リプレイ（純Python）。走行中の車の状態を、3 tickごとに14バイトの整数で録り、出来事と一緒に、書き換えられない値にまとめる。決まりは docs/design/stage2.md の4章。

録る係（Recorder）は、画面の状態（cp_core/flow.py）が、走行ごとに1つ持つ。世界は読むだけで、世界にも、その要約にも、何も足さない。
使い方：世界を作った直後に Recorder(世界, 読み込んだ定義) を作り（tick 0 を1回分録る）、世界を1 tick進めるたびに after_tick()、コース中央へ戻した
  直後に after_recover()、走行を終えるときに finish()。返るのは Replay（短すぎれば None）。
回分：録った1回の、1台分の14バイト（SAMPLE）。欄の並び、刻み、範囲、旗のビット、出来事の種類の番号と単位は、下の表 LAYOUT の1か所に持ち、
  量子化も、物理の単位へ戻すのも、欄ごとに、その欄の行から引く。
  位置（x、z）    コースの範囲（Track.bounds()）から作る原点（mm）と刻み（µm）で割った値（Grid）。読む側は、コースの表が無くても、位置へ戻せる
  tyre            タイヤの音。0＝無し、1〜254＝スキールの量、255＝走行音。音の判定は、録る時に1度だけ行い、結論を残す（cp_core/audio_model.py の SoundJudge）
  真偽の印        尾灯、ABS、TCS、カウンター、縁石の音。前の回分より後の3 tickのどれかで立っていれば、立てる（1 tickだけ点く印が多い）。ほかの欄は、録るtickの値
  補間しない印    コース中央へ戻した後の、初めの回分に、1度だけ
  録らない値      高さと路面の傾き（位置と向きから引く）、速さと車輪の回転（位置の差から出す）、周とラップ（出来事と、頭の状態から）
出来事（Event）：周の始まり、ラップ、無効の周、ライン待ちに戻した、接触、コース中央へ戻した。いつも、時刻の順に並ぶ。通過点は、録らない。
  時刻は、tick と、その tick の中の位置（sub。256分の1 tick）の、2つの整数。録る係の中では世界のtick、Replay の中では、残っている頭の回分を0とした値
残す範囲：終えた周（無効の周も1周）を直近の5周と、いまの周。長さの上限は COUNT_MAX、出来事の数の上限は EVENT_MAX。頭を捨てるときは、捨てる所の出来事を、頭の状態（Head）へ当てて、
  並びから外す（advance()）。だから、6周以上走っても、周の数もベストも、残った範囲だけから、走行中と同じ値を作れる。
"""
import struct
import zlib
from dataclasses import dataclass
from math import ceil, floor, log, pi, radians
from typing import NamedTuple

from cp_core import audio_model, car_shape
from cp_core.fixed_loop import TICK_HZ
from cp_core.race import EVENT_LAP, EVENT_RESYNC, EVENT_START, EVENT_VOID_LAP, HISTORY_MAX
from cp_core.vehicle import GRAVITY, REVERSE

RATE = 3  # 録る間隔（tick）
FORMAT = (0, 1)  # 形式バージョン（メジャー、マイナー）。LAYOUT を変えたら、マイナーを1つ上げる（公開まで。docs/design/stage2.md の8.2）
MODE = "time_attack"  # ゲームモード
CAR_SELF = 0  # 出来事の car の値。自車
COUNT_MIN = TICK_HZ // RATE  # これに満たない走行は、リプレイにしない（1秒ぶんの回分の数）
COUNT_MAX = 12_000  # 残す回分の数の上限（10分）
COUNT_KEEP = 6_000  # 上限を超えて、頭の周を捨てるときに、残っていなければならない回分の数（5分）。割るなら、周では捨てない
COUNT_DROP = 200  # 周では捨てられないときに、1度に捨てる回分の数（10秒）
EVENT_MAX = 4_096  # 残す出来事の数の上限。リプレイのファイルの検査の上限と、同じ値（docs/design/stage2.md の8.3）

# 回分と出来事の形。JSONに書ける、整数と文字列だけの辞書。type は struct の字（b は ±127 まで使う）。刻みは、整数（step）と単位（unit）。
LAYOUT = {
    "sample": [  # 回分の欄。並びの順
        {"name": "x", "type": "H", "step": 1, "unit": "grid step_x_um", "low": 0, "high": 65535},
        {"name": "z", "type": "H", "step": 1, "unit": "grid step_z_um", "low": 0, "high": 65535},
        {"name": "heading", "type": "H", "step": 1, "unit": "1/65536 turn", "low": 0, "high": 65535},
        {"name": "accel_long", "type": "b", "step": 125, "unit": "1e-4 g", "low": -127, "high": 127},
        {"name": "accel_lat", "type": "b", "step": 125, "unit": "1e-4 g", "low": -127, "high": 127},
        {"name": "steer", "type": "b", "step": 5, "unit": "mrad", "low": -127, "high": 127},
        {"name": "rpm", "type": "B", "step": 1, "unit": "1/255 of log(rpm_high / rpm_low)", "low": 0, "high": 255, "rpm_low": 600, "rpm_high": 8400},
        {"name": "flags", "type": "B", "step": 1, "unit": "bits", "low": 0, "high": 255, "gear_high": 7},
        {"name": "pedal", "type": "B", "step": 1, "unit": "bits", "low": 0, "high": 31, "throttle_high": 15},
        {"name": "tyre", "type": "B", "step": 1, "unit": "sound", "low": 0, "high": 255, "silent": 0, "skid_low": 1, "skid_high": 254, "rough": 255},
        {"name": "turn", "type": "b", "step": 25, "unit": "1e-2 deg", "low": -127, "high": 127},
    ],
    "bits": {  # 旗のビットの番号。gear と throttle は、いちばん下のビット（ギアは3ビット、アクセルは4ビット）
        "flags": {"gear": 0, "lamp": 3, "jump": 4, "abs": 5, "tcs": 6, "counter": 7},
        "pedal": {"throttle": 0, "kerb": 4},
    },
    "event": {  # 出来事の欄（並びの順。x は、詰め物の1バイト）、種類の番号、a と b の意味。1つの大きさは、単位（unit）を parts 個に分けた1つ
        "fields": [
            {"name": "tick", "type": "I", "parts": 1, "unit": "tick"}, {"name": "sub", "type": "B", "parts": 256, "unit": "tick"},
            {"name": "kind", "type": "B"}, {"name": "car", "type": "B"}, {"name": "pad", "type": "x"},
            {"name": "a", "type": "H", "high": 65535}, {"name": "b", "type": "I", "high": 4294967295},
        ],
        "kinds": {EVENT_START: 1, EVENT_LAP: 2, EVENT_VOID_LAP: 3, EVENT_RESYNC: 4, "contact": 5, "recover": 6},
        "values": {  # 種類ごとの、a と b。無い所は、いつも0
            EVENT_START: {"a": {"parts": 1, "unit": "lap"}},
            EVENT_LAP: {"a": {"parts": 1, "unit": "lap"}, "b": {"parts": 1000, "unit": "s"}},  # ラップは、ミリ秒
            EVENT_VOID_LAP: {"a": {"parts": 1, "unit": "lap"}, "b": {"parts": 1000, "unit": "s"}},
            "contact": {"a": {"parts": 100, "unit": "m/s"}},  # cm/s
        },
    },
}
_FIELDS = {field["name"]: field for field in LAYOUT["sample"]}
_FLAGS, _PEDAL = LAYOUT["bits"]["flags"], LAYOUT["bits"]["pedal"]
_EVENT_FIELDS = {field["name"]: field for field in LAYOUT["event"]["fields"]}
SUBS = _EVENT_FIELDS["sub"]["parts"]  # 1 tickの中の位置（sub）の数
A_MAX, B_MAX = _EVENT_FIELDS["a"]["high"], _EVENT_FIELDS["b"]["high"]  # 出来事の a と b の上限
CONTACT_PARTS = LAYOUT["event"]["values"]["contact"]["a"]["parts"]  # 毎秒1 m を分ける数（接触の a）
KINDS = LAYOUT["event"]["kinds"]  # 出来事の種類の名 → 番号
START, LAP, VOID_LAP, RESYNC, CONTACT, RECOVER = (KINDS[name] for name in (EVENT_START, EVENT_LAP, EVENT_VOID_LAP, EVENT_RESYNC, "contact", "recover"))
LAP_ENDS = (LAP, VOID_LAP)  # 周を終えた出来事
LAP_STARTS = (START, *LAP_ENDS)  # 周の始まりになる出来事（終えた周の終わりは、次の周の始まり）
SAMPLE = struct.Struct("<" + "".join(field["type"] for field in LAYOUT["sample"]))  # 回分1つ（14バイト）
EVENT = struct.Struct("<" + "".join(field["type"] for field in LAYOUT["event"]["fields"]))  # 出来事1つ（14バイト）
# 量子化の刻みと、範囲。どれも LAYOUT から。欄ごとの範囲（low、high）は、使う所で、その欄の行から引く。
TWO_PI = 2.0 * pi
# 回分の欄の、単位の名 → 刻みの整数（step）を、1刻みの大きさにする関数。LAYOUT に、ここに無い単位を書くと、読み込みで KeyError。
UNITS = {
    **dict.fromkeys(("grid step_x_um", "grid step_z_um", "1/255 of log(rpm_high / rpm_low)", "bits", "sound"), lambda step: step),  # 数える前の量が、もう、この単位
    "1/65536 turn": lambda step: step * TWO_PI / 65536,  # rad
    "1e-4 g": lambda step: step * 1e-4 * GRAVITY,  # m/s²
    "mrad": lambda step: step * 1e-3,  # rad
    "1e-2 deg": lambda step: radians(step * 1e-2),  # rad
}
SIZES = {name: UNITS[field["unit"]](field["step"]) for name, field in _FIELDS.items()}  # 欄の名 → 1刻みの大きさ。並びは、回分の欄の順
HEADING_LOW, HEADING_COUNT = _FIELDS["heading"]["low"], _FIELDS["heading"]["high"] - _FIELDS["heading"]["low"] + 1  # 向きを折り返す範囲の、頭と、長さ
RPM_LOW, RPM_HIGH, RPM_PARTS = _FIELDS["rpm"]["rpm_low"], _FIELDS["rpm"]["rpm_high"], _FIELDS["rpm"]["high"] - _FIELDS["rpm"]["low"]
RPM_SPAN = log(RPM_HIGH / RPM_LOW)
GEAR_MAX, THROTTLE_MAX = _FIELDS["flags"]["gear_high"], _FIELDS["pedal"]["throttle_high"]
TYRE_SILENT, TYRE_ROUGH = _FIELDS["tyre"]["silent"], _FIELDS["tyre"]["rough"]
SKID_LOW, SKID_SPAN = _FIELDS["tyre"]["skid_low"], _FIELDS["tyre"]["skid_high"] - _FIELDS["tyre"]["skid_low"]


# --- 形 ---
class Grid(NamedTuple):
    """位置の量子化の、原点と刻み。全部整数。"""

    origin_x_mm: int
    origin_z_mm: int
    step_x_um: int
    step_z_um: int


class Event(NamedTuple):
    """出来事1つ。全部整数。"""

    tick: int
    sub: int  # tick の中の位置（0〜255。256分の1 tick）
    kind: int  # 種類の番号（KINDS）
    car: int  # 車の番号（自車は0）
    a: int  # start は、始まる周の番号。lap と void_lap は、数えた周の番号。contact は、当たり始めの速さ（cm/s）。ほかは0
    b: int  # lap と void_lap は、ラップ（ミリ秒）。ほかは0


class Head(NamedTuple):
    """頭の状態：残っている頭の時点の、周回の状態。項目の意味は、周回判定（cp_core.race の LapCounter）と同じ。"""

    laps: int  # 数えた周の数（無効の周も入る）
    best_ms: int | None  # 有効な周の、いちばん速いラップ。無ければ None
    history: tuple  # 直近の周の (ミリ秒, 有効か)。古い順に、HISTORY_MAX 個まで
    lap_start: tuple | None  # いまの周の始まりの (tick, sub)。頭より前なら、tick は負。ライン待ちなら None
    lap_valid: bool  # いまの周が、有効か。ライン待ちの間は、いつも True


class CarInfo(NamedTuple):
    """録った車1台の、車と走らせ方。"""

    car_id: str
    version: int | None  # 車の、データの版
    paint: str  # 車体の色の役割の名
    setup: tuple  # セッティングの段階
    transmission: str
    assist: bool


@dataclass(frozen=True, slots=True)
class Replay:
    """録り終えたリプレイ。書き換えられない。時刻は、全部、頭の回分を0とした値。"""

    mode: str  # ゲームモード
    track_id: str
    track_version: int | None  # コースの、データの版
    layout: str  # レイアウト（走る向きの別）
    rate: int  # 録った間隔（tick）
    count: int  # 回分の数（1台あたり）
    grid: Grid
    cars: tuple  # CarInfo の並び
    samples: tuple  # 車ごとの、回分のバイト列（SAMPLE × count）。並びは cars と同じ
    events: tuple  # Event の並び（時刻の順）
    head: Head

    @property
    def content_crc(self) -> int:
        """中身の要約値：録った順の回分（車の順につなげる）と、EVENT で詰めた出来事の crc32。名前と日時に頼らない、同じ走りの目印。"""
        return zlib.crc32(b"".join(EVENT.pack(*event) for event in self.events), zlib.crc32(b"".join(self.samples)))


class Sample(NamedTuple):
    """回分1つの、物理の単位の値。"""

    x: float  # m
    z: float
    heading: float  # rad（戻した値は、−π より大きく、π 以下）
    accel_long: float  # ならした車体加速度（m/s²）
    accel_lat: float
    steer: float  # 前輪の舵（rad）
    rpm: float
    gear: int  # 後退は vehicle.REVERSE
    lamp: bool  # 尾灯
    jump: bool  # 補間しない印
    abs_active: bool
    tcs_active: bool
    counter: bool
    throttle: float  # アクセル（0〜1。変速中は0）
    kerb: bool  # 縁石の音
    tyre: str | None  # タイヤの音の種類（audio_model の SKID、ROUGH。無ければ None）
    amount: float  # スキールの量（0〜1）
    turn: float  # 滑りに合わせて、カメラを回す角（rad）。DRIFT CAM の入り切りを見る前の値


# --- 量子化 ---
def grid_of(bounds: tuple) -> Grid:
    """コースの範囲 (x_min, x_max, z_min, z_max)（m。Track.bounds()）から、原点と刻みを作る。原点は切り捨て、刻みは切り上げ（範囲の端まで届く）。"""
    x_min, x_max, z_min, z_max = bounds
    origins = floor(x_min * 1000.0), floor(z_min * 1000.0)
    reaches = (_FIELDS[name]["high"] * SIZES[name] for name in ("x", "z"))  # 範囲の端までの、刻みの数
    return Grid(*origins, *(ceil((top * 1000.0 - origin) * 1000.0 / reach) for top, origin, reach in zip((x_max, z_max), origins, reaches)))


def _number(name: str, amount: float) -> int:
    """欄 name に入れる整数。量 amount（欄の単位で測ったもの）を、刻みで割って丸め、範囲の端で切る。刻みも範囲も、LAYOUT の、その欄の行のもの。"""
    field = _FIELDS[name]
    return max(field["low"], min(field["high"], round(amount / SIZES[name])))


def pack_sample(grid: Grid, sample: Sample) -> bytes:
    """物理の単位の値を、丸めて、範囲の端で切り、14バイトにする。向きだけは、切らずに、1周で折り返す。"""
    if sample.tyre is None:
        tyre = TYRE_SILENT
    else:
        tyre = TYRE_ROUGH if sample.tyre == audio_model.ROUGH else SKID_LOW + round(sample.amount * SKID_SPAN)
    flags = (
        max(0, min(GEAR_MAX, sample.gear)) << _FLAGS["gear"] | sample.lamp << _FLAGS["lamp"] | sample.jump << _FLAGS["jump"]
        | sample.abs_active << _FLAGS["abs"] | sample.tcs_active << _FLAGS["tcs"] | sample.counter << _FLAGS["counter"]
    )
    return SAMPLE.pack(
        _number("x", (sample.x * 1000.0 - grid.origin_x_mm) * 1000.0 / grid.step_x_um), _number("z", (sample.z * 1000.0 - grid.origin_z_mm) * 1000.0 / grid.step_z_um),
        HEADING_LOW + (round(sample.heading / SIZES["heading"]) - HEADING_LOW) % HEADING_COUNT,
        _number("accel_long", sample.accel_long), _number("accel_lat", sample.accel_lat), _number("steer", sample.steer),
        _number("rpm", _FIELDS["rpm"]["low"] + log(max(RPM_LOW, min(RPM_HIGH, sample.rpm)) / RPM_LOW) / RPM_SPAN * RPM_PARTS),
        _number("flags", flags), _number("pedal", round(sample.throttle * THROTTLE_MAX) << _PEDAL["throttle"] | sample.kerb << _PEDAL["kerb"]),
        _number("tyre", tyre), _number("turn", sample.turn),
    )


def unpack_sample(grid: Grid, samples: bytes, index: int = 0) -> Sample:
    """1台分の回分のバイト列 samples の、index 番目の回分を、物理の単位へ戻す。pedal の上の3ビットは、見ない。"""
    x, z, angle, accel_long, accel_lat, steer, rpm, flags, pedal, tyre, turn = (
        number * size for number, size in zip(SAMPLE.unpack_from(samples, index * SAMPLE.size), SIZES.values())
    )
    gear = flags >> _FLAGS["gear"] & GEAR_MAX
    lamp, jump, abs_active, tcs_active, counter = (bool(flags >> _FLAGS[name] & 1) for name in ("lamp", "jump", "abs", "tcs", "counter"))
    kind = None if tyre == TYRE_SILENT else audio_model.ROUGH if tyre == TYRE_ROUGH else audio_model.SKID
    return Sample(
        (grid.origin_x_mm + x * grid.step_x_um / 1000.0) / 1000.0, (grid.origin_z_mm + z * grid.step_z_um / 1000.0) / 1000.0,
        angle - TWO_PI if angle > pi else angle, accel_long, accel_lat, steer,
        RPM_LOW * (RPM_HIGH / RPM_LOW) ** ((rpm - _FIELDS["rpm"]["low"]) / RPM_PARTS), gear or REVERSE, lamp, jump, abs_active, tcs_active, counter,
        (pedal >> _PEDAL["throttle"] & THROTTLE_MAX) / THROTTLE_MAX, bool(pedal >> _PEDAL["kerb"] & 1),
        kind, (tyre - SKID_LOW) / SKID_SPAN if kind == audio_model.SKID else 0.0, turn,
    )


# --- 頭の状態 ---
NEW_HEAD = Head(0, None, (), None, True)  # 走行の始まり（ライン待ち）


def advance(head: Head, event: Event) -> Head:
    """出来事1つを当てた後の、周回の状態。録る係が頭を捨てるときと、再生が、同じものを使う。lap_start の tick は、渡した出来事の tick と同じ数え方。"""
    if event.kind in LAP_ENDS:
        valid = event.kind == LAP
        best = event.b if valid and (head.best_ms is None or event.b < head.best_ms) else head.best_ms
        return Head(head.laps + 1, best, (*head.history, (event.b, valid))[-HISTORY_MAX:], (event.tick, event.sub), True)
    if event.kind == START:
        return head._replace(lap_start=(event.tick, event.sub), lap_valid=True)
    if event.kind == RESYNC:
        return head._replace(lap_start=None, lap_valid=True)
    if event.kind == RECOVER and head.lap_start is not None:
        return head._replace(lap_valid=False)
    return head


# --- 録る係 ---
class Recorder:
    """録る係。走行ごとに1つ。世界は、読むだけ。"""

    def __init__(self, sim, data) -> None:
        """sim は、作った直後の世界（tick 0）。data は、読み込んだ定義（GameData。音の値、データの版、車体の色、レイアウトを、ここで1度だけ引く）。"""
        options = sim.options
        self._car = CarInfo(
            sim.car_id, data.data_version("cars", sim.car_id), data.entry("cars", sim.car_id)["shape"]["paint"], options.setup, options.transmission, options.assist,
        )
        self._track = sim.track_id, data.data_version("tracks", sim.track_id), data.entry("tracks", sim.track_id)["layout"]
        self._grid = grid_of(sim.track.bounds())
        # 割り切り：ポーズの直後の、スキールと接触の鳴り方が、走行中と少し違う（走行の音は、ポーズで判定を始まりに戻す。ここは、戻さず、続きから数える。戻すと、
        # ポーズした所でスキールが切れたリプレイになる）。見直す時：耳で聴いて音を合わせる、段4の「音の仕上げ」。
        self._judge = audio_model.SoundJudge(audio_model.values_from_entry(data.entry("audio", audio_model.DEFAULT_SET)))
        self._buffer = bytearray()  # 残っている回分
        self._first = sim.tick  # 頭の回分の、世界のtick
        self._events = []  # 残っている出来事。時刻は、世界のtick
        self._head = NEW_HEAD  # 頭の状態。lap_start の時刻も、世界のtick
        self._marks = [False] * 5  # 前の回分より後に立った、真偽の印（尾灯、ABS、TCS、カウンター、縁石の音）
        self._jump = False  # 次の回分に、補間しない印を付けるか
        self._take(sim, 0.0, None, 0.0)

    @property
    def count(self) -> int:
        """いま残っている、回分の数。"""
        return len(self._buffer) // SAMPLE.size

    def after_tick(self, sim, turn: float) -> None:
        """世界を1 tick進めた後に、毎回呼ぶ。turn は、滑りに合わせてカメラを回す角（rad。DRIFT CAM の入り切りを見る前の値）。"""
        command, judged, ended = sim.command, self._judge.step(audio_model.heard_from(sim, ())), False
        now = (car_shape.brake_lamp_on(command), command.abs_active, command.tcs_active, command.counter, judged.kerb)
        self._marks = [before or mark for before, mark in zip(self._marks, now)]
        # 周回の出来事は、前のtickとの間の時刻なので、接触より前。
        for event in sim.lap_events:
            if event.kind in KINDS:  # 通過点は、録らない
                self._add_lap_event(sim.laps, KINDS[event.kind], event)
                ended = ended or KINDS[event.kind] in LAP_ENDS
        if judged.contact:
            self._add(sim.tick, 0, CONTACT, round(sim.impact * CONTACT_PARTS))
        if sim.tick % RATE == 0:
            self._take(sim, turn, judged.tyre, judged.amount)
        if ended:
            self._drop_old_laps()
        self._keep_the_limits()

    def after_recover(self, sim) -> None:
        """コース中央へ戻した直後に呼ぶ（tick は進んでいない）。次の回分に、補間しない印を付ける。戻す前に溜めた印は、捨てる。

        tick を進めずに続けて戻したときは、出来事を1つにまとめる（2つ目は、何も変えない。まとめないと、走らずに、いくつでも増やせる）。
        """
        self._marks, self._jump = [False] * 5, True
        last = self._events[-1] if self._events else None
        if last is None or (last.kind, last.tick) != (RECOVER, sim.tick):
            self._add(sim.tick, 0, RECOVER)
            self._keep_the_limits()

    def finish(self) -> Replay | None:
        """残っている分を、リプレイにまとめる。1秒ぶん（COUNT_MIN）に満たなければ None。録る係は、変わらない（続けて録れる）。"""
        count, first = self.count, self._first
        if count < COUNT_MIN:
            return None
        last = (first + (count - 1) * RATE, 0)  # 最後の回分の時刻。後の出来事は、ここへ寄せる
        events = []
        for event in self._events:
            tick, sub = min((event.tick, event.sub), last)
            events.append(event._replace(tick=tick - first, sub=sub))
        start = self._head.lap_start
        head = self._head._replace(lap_start=None if start is None else (start[0] - first, start[1]))
        track_id, track_version, layout = self._track
        return Replay(MODE, track_id, track_version, layout, RATE, count, self._grid, (self._car,), (bytes(self._buffer),), tuple(events), head)

    # --- 録る ---
    def _take(self, sim, turn: float, tyre: str | None, amount: float) -> None:
        """いまの世界を、1回分録る。溜めた印は、ここで使い切る。"""
        car, (lamp, abs_active, tcs_active, counter, kerb) = sim.car, self._marks
        throttle = 0.0 if car.shift_left > 0 else sim.command.throttle
        self._buffer += pack_sample(self._grid, Sample(
            car.x, car.z, car.heading, car.axf, car.ayf, car.steer, car.rpm, car.gear,
            lamp, self._jump, abs_active, tcs_active, counter, throttle, kerb, tyre, amount, turn,
        ))
        self._marks, self._jump = [False] * 5, False

    def _add_lap_event(self, laps, kind: int, event) -> None:
        """周回の出来事1つ（race.LapEvent）を足す。laps は、そのtickを数えた後の周回判定。

        時刻は、切り上げる。四捨五入だと、tickの境目のすぐ後に越えたラインが、境目ちょうどになり、再生で、周が1 tick早く替わる（切り上げなら、どのtickでも、
        走行中と同じ周になる）。引いているのは、秒へ直したときの、最後の桁の誤差の分（tick ちょうどの時刻を、1つ先へ送らないため）。
        """
        tick, sub = divmod(ceil(event.time_s * TICK_HZ * SUBS - 1e-6), SUBS)
        a, b = 0, 0
        if kind == START:
            a = laps.laps + 1  # これから始まる周の番号（LapEvent.number は、start ではいつも0）
        elif kind in LAP_ENDS:
            a, b = laps.laps, laps.history[-1][0]
        self._add(tick, sub, kind, a, b)

    def _add(self, tick: int, sub: int, kind: int, a: int = 0, b: int = 0) -> None:
        """自車の出来事1つを、並びの後ろに足す。a と b は、欄の上限で切る。"""
        self._events.append(Event(tick, sub, kind, CAR_SELF, min(a, A_MAX), min(b, B_MAX)))

    # --- 頭を捨てる ---
    def _keep_the_limits(self) -> None:
        """回分か、出来事の数が、上限を超えている間、頭から捨てる。

        出来事のために捨てても、回分は無くならない：出来事は、1 tickに4つまで（周回の出来事が2つ、接触、コース中央へ戻した、が1つずつ）なので、
        EVENT_MAX 個より多ければ、残っている回分は COUNT_DROP より多い（4,096 ÷ 4 tick ＝ 約341回分）。
        """
        while self.count > COUNT_MAX or len(self._events) > EVENT_MAX:
            self._drop_overflow()

    def _drop_old_laps(self) -> None:
        """終えた周が HISTORY_MAX より多ければ、残す中でいちばん古い周の始まりを含む回分より前を、捨てる。"""
        starts, begin = [], self._head.lap_start  # 残っている範囲で終えた周の、始まりの時刻
        for event in self._events:
            if event.kind in LAP_ENDS:
                starts.append(begin)
            if event.kind in LAP_STARTS:
                begin = event.tick, event.sub
        if len(starts) > HISTORY_MAX:
            self._drop(self._samples_before(starts[-HISTORY_MAX][0]))

    def _drop_overflow(self) -> None:
        """上限を超えた分を、頭から1度捨てる。次の周の始まりまで。それが無いか、残りが COUNT_KEEP を割るなら、COUNT_DROP 回分。

        次の周の始まりは、それを含む回分が、頭の回分より後のもの（頭の周の始まりは、頭の回分の0〜2 tick後に残っている。数えると、捨てる量が0になる）。
        """
        ahead = (self._samples_before(event.tick) for event in self._events if event.kind in LAP_STARTS)
        dropped = next((count for count in ahead if count > 0), None)
        self._drop(COUNT_DROP if dropped is None or self.count - dropped < COUNT_KEEP else dropped)

    def _samples_before(self, tick: int) -> int:
        """世界のtick tick を含む回分（その時刻以下で、いちばん近い、録ったtick）より前に、残っている回分の数。"""
        return (tick - self._first) // RATE

    def _drop(self, count: int) -> None:
        """頭の count 回分を捨てる。新しい頭より前の出来事は、順に頭の状態へ当てて、並びから外す。頭とちょうど同じ時刻の出来事は、残す。"""
        del self._buffer[:count * SAMPLE.size]
        self._first += count * RATE
        gone = 0
        while gone < len(self._events) and self._events[gone].tick < self._first:
            self._head = advance(self._head, self._events[gone])
            gone += 1
        del self._events[:gone]
