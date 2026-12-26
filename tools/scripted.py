"""指紋の筋書きが回す台本を、組（回し方の決め）から作る。決まりは docs/design/stage1.md の「指紋の台本の作り替え」。

台本（入力フレームを時刻順に書いたもの。形は cp_core/input_script.py）は、使うたびに、ここで作る。ファイルでは、コミットしない（車や操作補正の値を
変えるたびに、手で作り直すことになるため）。道具 fingerprint、run、web-smoke と、テストは、script_of() だけを使う。
組は4つ。どれも、名（指紋の写しの script の欄）、開始の指定（車、コース、走らせ方）、回すtick数を持つ：
  FileRecipe    台本のファイル（世界用の台本）か、台本なし。名は、根からの相対パス（台本なしなら None）
  DriveRecipe   運転役（tools/driver.py）が、世界を走らせながら作る。長さは、決めたtick数
  WallRecipe    壁の手順。壁に当たって、止まり、後退して、前進へ戻る。長さは、手順が終わるまで（回すtick数は、50の刻みに切り上げる）
  ManualRecipe  MTの手順。3速まで上げて、止まり、ブレーキのまま後退に入って、前進へ戻る。長さは、壁の手順と同じ決め
手順（段の並び）は、tick数ではなく、世界の状態で、次へ進む（車の値を変えても、合わせ直さなくて済む）。壁の手順（WALL_PHASES）：
  turn     左のキーとアクセル。向きが、コースの向きから、約90度変わるまで
  cross    アクセルだけ。芝を渡って、壁に当たるまで
  stop     何も押さない。止まるまで
  brake    ブレーキだけ。後退に入るまで
  back     ブレーキだけ。1秒下がる
  return   アクセルだけ。前進のギアへ戻るまで
  forward  アクセルだけ。1秒走る
MTの手順（MANUAL_PHASES）。最初のコーナー（スタートから140 m）の、ずっと手前で止まる：
  launch   アクセルだけ。毎秒8 m まで
  second   アクセルと、上げるのボタン。2速になるまで（押した瞬間に受けられれば、1 tick）
  pull     アクセルだけ。毎秒14 m まで
  third    アクセルと、上げるのボタン。3速になるまで
  cruise   アクセルだけ。毎秒18 m まで
  brake    ブレーキだけ。3速のまま止まり、世界が1段ずつ下げて、後退に入るまで
  back、return、forward   壁の手順と同じ
同じ組からは、いつも同じ台本。作るのは1度だけで、覚えておいて、同じ物を返す（世界の種は WORLD_SEED。運転役の乱数は、組の中の種）。
世界を走らせて作るので、世界の式や、車、コース、操作補正の値を変えると、台本も変わる（指紋の写しの input_digest が動く）。
使うのは、デジタル操作の運転役だけ（入力が 0 と ±1 なので、数学関数の差で台本が変わりにくく、区間も短い）。
作れないとき（台本のファイルが読めない、定義データが読めない、手順が PHASES_LIMIT_TICKS までに終わらない）は ValueError。手順が終わらない
ときだけは、その中の StepsNotFinished（道具の最後の1行の理由の語を、分けるため。reason_of()）。
"""
import functools
import math
from dataclasses import dataclass, replace
from pathlib import Path

import input_reference
from _common import ROOT
from driver import Driver, DriverConfig

from cp_core import input_script  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.fixed_loop import TICK_HZ  # noqa: E402
from cp_core.input_frame import NEUTRAL, InputFrame  # noqa: E402
from cp_core.options import TRANSMISSION_MT, StartSpec  # noqa: E402
from cp_core.vehicle import REVERSE  # noqa: E402

WORLD_SEED = 0  # 筋書きの世界の種（アプリの世界の種と同じ値）
LENGTH_STEP = 50  # 組の長さの刻み（tick）。測った長さを、これに切り上げて決める
PHASES_LIMIT_TICKS = 1500  # 手順（壁、MT）の、長さの上限。超えたら、台本を作れない
WALL_TURN_RAD = math.radians(65.0)  # 左のキーを離す向き。離した後も回るので、壁へは、約90度で当たる（4車種の実測で、87〜92度）
MANUAL_SPEEDS_M_S = (8.0, 14.0, 18.0)  # MTの手順で、2速へ上げる速さ、3速へ上げる速さ、ブレーキを踏む速さ（スタートから約67 mで止まる）
GAS, BRAKE, LEFT_GAS = InputFrame(throttle_digital=1), InputFrame(brake_digital=1), InputFrame(steer_digital=1, throttle_digital=1)
GAS_AND_UP = replace(GAS, held=frozenset({"shift_up"}))  # 押した瞬間は、段の頭のtickに、phase_frames() が足す


class StepsNotFinished(ValueError):
    """手順（壁、MT）が、上限までに終わらない（後退に入らない、壁に当たらない、上げる操作が効かない、など。世界のふるまいの退行）。"""


def reason_of(exc: ValueError) -> str:
    """台本を作れなかった理由の語（道具の最後の1行の reason）。手順が終わらないのと、読めないのを、分ける。"""
    return "steps_not_finished" if isinstance(exc, StepsNotFinished) else "script_unreadable"


@dataclass(frozen=True)
class FileRecipe:
    """組：台本のファイルか、台本なし。"""

    path: Path | None  # 台本のファイル。None なら、台本なし（何も押していない入力）
    start: StartSpec  # 開始の指定
    ticks: int  # 回すtick数

    @property
    def name(self):
        """根からの相対パス（/ 区切り）。台本なしなら None。"""
        if self.path is None:
            return None
        path = Path(self.path).resolve()
        return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


@dataclass(frozen=True)
class DriveRecipe:
    """組：運転役が走らせる。"""

    name: str
    start: StartSpec  # 開始の指定
    driver: DriverConfig  # 運転役の設定
    ticks: int  # 走らせるtick数


@dataclass(frozen=True)
class PhasesRecipe:
    """組：状態で切り替える手順。段の並びは、子の型が持つ（phases）。"""

    name: str
    start: StartSpec  # 開始の指定

    @property
    def phases(self) -> tuple:
        raise NotImplementedError

    @property
    def ticks(self) -> int:
        """回すtick数。手順が終わるまでの長さを、LENGTH_STEP の刻みに切り上げたもの（終わった後の余りは、何も押さない）。"""
        return -(-script_of(self)[1].total_ticks // LENGTH_STEP) * LENGTH_STEP


@dataclass(frozen=True)
class WallRecipe(PhasesRecipe):
    """組：壁の手順。"""

    @property
    def phases(self) -> tuple:
        return WALL_PHASES


@dataclass(frozen=True)
class ManualRecipe(PhasesRecipe):
    """組：MTの手順。開始の指定の変速は、MT にする（AT だと、ボタンではなく、車が自分で上げるのを待つ手順になる）。"""

    @property
    def phases(self) -> tuple:
        return MANUAL_PHASES


# 手順の段。(名, 押し続ける入力, 次へ進む条件(世界, この段に入ってからのtick数))。上から順に、条件を満たすまで続ける。
BACK_AND_FORWARD = (  # 後退に入った後。1秒下がって、前進へ戻り、1秒走る
    ("back", BRAKE, lambda sim, ticks: ticks >= TICK_HZ),
    ("return", GAS, lambda sim, ticks: sim.car.gear > 0),
    ("forward", GAS, lambda sim, ticks: ticks >= TICK_HZ),
)
WALL_PHASES = (
    ("turn", LEFT_GAS, lambda sim, ticks: math.remainder(sim.car.heading - sim.track.pose_at(sim.s)[2], 2.0 * math.pi) >= WALL_TURN_RAD),
    ("cross", GAS, lambda sim, ticks: sim.wall_hits >= 1),
    ("stop", NEUTRAL, lambda sim, ticks: sim.car.speed < sim.control_params.stop_speed),
    ("brake", BRAKE, lambda sim, ticks: sim.car.gear == REVERSE),
    *BACK_AND_FORWARD,
)
MANUAL_PHASES = (
    ("launch", GAS, lambda sim, ticks: sim.car.speed >= MANUAL_SPEEDS_M_S[0]),
    ("second", GAS_AND_UP, lambda sim, ticks: sim.car.gear == 2),
    ("pull", GAS, lambda sim, ticks: sim.car.speed >= MANUAL_SPEEDS_M_S[1]),
    ("third", GAS_AND_UP, lambda sim, ticks: sim.car.gear == 3),
    ("cruise", GAS, lambda sim, ticks: sim.car.speed >= MANUAL_SPEEDS_M_S[2]),
    ("brake", BRAKE, lambda sim, ticks: sim.car.gear == REVERSE),
    *BACK_AND_FORWARD,
)


def world_of(recipe):
    """組の世界（始まりの状態）。"""
    return input_reference.make_sim(WORLD_SEED, None, recipe.start)


def drive_frames(recipe: DriveRecipe) -> list:
    """運転役に走らせた、入力フレームの並び。"""
    sim, driver, frames = world_of(recipe), Driver(recipe.driver), []
    for _ in range(recipe.ticks):
        frames.append(driver.decide(sim))
        sim.step(frames[-1])
    return frames


def phase_frames(recipe: PhasesRecipe) -> tuple:
    """手順を回した、(入力フレームの並び, 段の始まりのtick {名: tick})。上限までに終わらなければ StepsNotFinished。

    ボタンの「押した瞬間」は、台本（cp_core/input_script.py）と同じ導き方で足す（前のtickに押していなかったボタン）。
    """
    sim, frames, starts, held = world_of(recipe), [], {}, frozenset()
    for name, frame, done in recipe.phases:
        starts[name] = sim.tick
        while not done(sim, sim.tick - starts[name]):
            if sim.tick >= PHASES_LIMIT_TICKS:
                raise StepsNotFinished(f"{recipe.name}: the steps did not finish in {PHASES_LIMIT_TICKS} ticks (stuck in {name!r} since tick {starts[name]})")
            frames.append(replace(frame, pressed=frame.held - held))
            held = frame.held
            sim.step(frames[-1])
    return frames, starts


def script_value(frames: list) -> dict:
    """入力フレームの並びを、台本の辞書にする。同じ入力が続くtickは、1つの区間にまとめる。0の値は、書かない。

    「押した瞬間」は、台本に書けない（区間の頭で、導かれる）ので、比べるときも、外して見る。
    """
    segments, last = [], None
    for made in frames:
        frame = replace(made, pressed=frozenset()) if made.pressed else made
        if frame != last:
            values = {key: getattr(frame, key) for key in input_script.VALUE_KEYS if getattr(frame, key)}
            segments.append({"ticks": 0, **values, **({"held": sorted(frame.held)} if frame.held else {})})
            last = frame
        segments[-1]["ticks"] += 1
    return {"segments": segments}


@functools.lru_cache(maxsize=None)
def _made(recipe) -> tuple:
    value = script_value(drive_frames(recipe) if type(recipe) is DriveRecipe else phase_frames(recipe)[0])
    return value, input_script.parse(value)


def script_of(recipe) -> tuple:
    """組の台本。返すのは (台本の辞書, 検査済みの台本)。台本なしの組なら (None, None)。作れなければ ValueError。

    作った台本は、覚えておいて、同じ組なら、同じ物を返す（ファイルの台本は、毎回読む）。
    """
    if type(recipe) is FileRecipe:
        return (None, None) if recipe.path is None else input_reference.load_script(recipe.path)
    return _made(recipe)


# --- 指紋の筋書き（tools/fingerprint.py の SCENARIOS）が使う組 ---
WORLD = FileRecipe(input_reference.WORLD_SCRIPT, input_reference.tool_start(), 120)  # 世界用の台本
NO_SCRIPT = FileRecipe(None, input_reference.tool_start(), 120)
_KEYS = DriverConfig(analog=False, grip=0.72, seed=1)  # デジタル操作。グリップの使い方は、周回の条件と同じ
DRIVE = DriveRecipe("driver_test_loop", input_reference.tool_start(), _KEYS, 900)
# 1周を数え終わるまで（実測で2,022 tick）。走りに効く値を変えて、1周を数えなくなったら（走行の下限で落ちる）、測り直す。
LAP = DriveRecipe("driver_test_loop_lap", input_reference.tool_start(), _KEYS, 2050)
# ターボの車（シロガネ）で、アカネ・ショートの、T4の終わりを越えるまで（実測で1,945 tick）。グリップの使い方は、周回の条件より控えめ。
# 使い方と種は、縁石を踏み（19 tick）、スキールが合格の線（8%以上）の内で鳴る（8.9%、7回）組を選んだ。走りに効く値を変えて、音のテスト（test_audio_model.py の、
# 「場面が、ぬるくなっていない」と、合格の線）で落ちたら、線を緩めずに、選び直す（エンジンブレーキを強めたとき、前の 0.65 と種1では、縁石を1度も踏まず、
# スキールは7%だった。使い方0.56〜0.80 × 種7つの168組から選んだ）。
AKANE = DriveRecipe("driver_akane_short", input_reference.tool_start("shirogane", "akane_short"), DriverConfig(analog=False, grip=0.58, seed=4), 1950)
WALL = WallRecipe("wall_test_loop", input_reference.tool_start())
MANUAL = ManualRecipe("manual_test_loop", input_reference.tool_start(transmission=TRANSMISSION_MT))
