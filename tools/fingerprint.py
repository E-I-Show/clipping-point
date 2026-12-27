"""指紋の照合。決まった筋書きで世界を回した要約（指紋）と、保存する項目の一覧と、録ったリプレイを、ふるまいの写しと照らす。

  python3 tools/fingerprint.py            3つのふるまいの写しと照らす
  python3 tools/fingerprint.py --update   3つのふるまいの写しと、データの版の写しを取り直す

ふるまいの写しは3つ。取り直す口は、ここの --update だけ（データの版の写しと合わせて、4つとも書き、変わったものの名を出す）。
取り直しは、単独のコミットで、理由を添える（cp_core や cp_ui の変更と、同じコミットにしない）。
  tests/snapshots/fingerprint.json     指紋の写し。筋書きごとの世界の要約と、環境の値（Pythonの版、数学関数の試し値）
  tests/snapshots/profile_schema.json  保存する項目の一覧の写し（cp_core/profile.py の schema()。鍵ごとの、形式バージョンと、項目の型、範囲、選べる値）
  tests/snapshots/replay.json          録ったリプレイの写し。筋書き3本を録ったものと、回分の形の表と、形式バージョン（中身と比べ方は tools/replay_snapshot.py）
もう1つ、ふるまいの写しではない写しも、同じ口で書く。照らすのは、ここではなく、道具 check の versions の節（tools/data_versions.py）。
  tests/snapshots/data_versions.json   データの版の写し。定義データの変更と、同じコミットに入れてよい
走りに効く値が変わったのに、データの版が上がっていなければ、--update は、何も書かずに1（最後の1行に reason=version_not_raised）。
リプレイの形の表（cp_core/replay.py の LAYOUT）が変わったのに、その形式バージョン（FORMAT）が上がっていないときも、同じ。
保存する項目が変わったのに、形式バージョンが上がっていない鍵があれば、--update は、書いて0で終わるが、名を挙げて知らせる（最後の1行に
same_format_version=鍵の名）。人にHTMLを渡す前の鍵なら、上げなくてよいため。
筋書き（SCENARIOS）は、名と、台本を作る組（tools/scripted.py）と、走行の下限。台本、回すtick数、車、コース、走らせ方は、組から引く。いまは7本：
  script_120、no_script_120   車は、スタート位置から、ほとんど動かない（世界用の台本と、何も押していない入力）
  drive_900                   運転役（デジタル操作）が、仮の周回路を走る。発進、加速、変速、最初のコーナー
  lap_2700                    同じ運転役が、1周を数え終わるまで
  akane_2400                  運転役が、シロガネ（ターボ）で、アカネ・ショートの、T4を抜けるまで
  wall_780                    壁の手順。壁に当たって、止まり、後退して、前進へ戻る
  manual_650                  MTの手順。3速まで上げて、止まり、1速まで下がって後退に入り、前進へ戻る。MT は、この1本だけ（ほかは AT）
名の数字は、設計で決めた名の一部で、回すtick数とは限らない（tick数は、組が持つ）。
lap_2700 と manual_650 のほかは、全体の検証の run が回す形と同じ（run、run --realtime、run-drive、run-akane、run-wall。tools/run.py が、アプリの
世界の要約を、指紋の写しと照らす）。
走行の下限（Scenario.floors）は、走行が成り立っていることの確かめ。止まったままの車では、何を変えても指紋が動かない。
要約の値だけで判定する（floor_problems。道具 run とテストも、同じ関数で見る）。下限を満たさなければ、写しと同じでも1。
運転役の台本は、世界を走らせて作るので、世界の式や値を変えると、台本も変わる（要約の input_digest も動く）。
--update は、下限を満たさない筋書きが1本でもあれば、何も書かずに1（最後の1行に reason=floor_not_met）。
世界は、純Pythonで回す（tools/input_reference.py。定義データは、アプリと同じ読み方で読む。pyxel は読み込まない）。
終了コード：0＝ふるまいの写しと同じ、1＝違う（どの筋書きの、どの項目が、何から何へ変わったか。保存する項目の一覧なら、どの項目が変わったか。リプレイなら、
どの筋書きの、どの値か、何番目の出来事か、形の表のどの欄か）・走行の下限を満たさない、2＝ふるまいの写しが無い・読めない、筋書きが0本、台本が作れない・読めない、
定義データが読めない。無いときに、黙って作らない。
回せない筋書きがあっても、残りの筋書きと、そのリプレイと、保存する項目の一覧は照らして、違いを出す（終了コードは2のまま。最後の1行の unmade= に、回せない筋書きの
名、reason= に、手順（壁、MT）が終わらない steps_not_finished か、読めない script_unreadable）。--update は、1本でも回せなければ、何も書かない。
合否は、世界の要約と、保存する項目の一覧と、録ったリプレイだけで決める。違ったものの名は、最後の1行の failed= に出す（world、schema、replay、floor の順）。
環境の値は、合否を変えず、最後の1行に env=same か env=changed で出す。
要約かリプレイが違い、環境の値も違えば、「環境が変わった」と先に出す（退行ではなく、Pythonか数学関数が変わったのかもしれない）。
数学関数の試し値は、sin、cos、tan、atan2、exp、sqrt、hypot を、決まった入力の列で回した結果の要約値（関数ごと）。
世界の要約は、浮動小数の計算の結果を量子化した整数で決まる（要約そのものは、整数と文字列だけ。小数は入れない）。
環境の値は、環境の違いと退行を見分けるための値。
"""
import argparse
import functools
import hashlib
import json
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import data_versions
import input_reference
import replay_snapshot
import scripted
from _common import FAIL, INCOMPLETE, OK, ROOT, finish

from cp_core import profile  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.options import StartSpec  # noqa: E402

FINGERPRINT_SNAPSHOT = "tests/snapshots/fingerprint.json"
SCHEMA_SNAPSHOT = "tests/snapshots/profile_schema.json"
MATH_PROBE_COUNT = 20000  # 数学関数の試し値の、入力の数（関数ごと）
DIGEST_CHARS = 16  # 試し値の要約値の長さ（sha256 の16進の頭）
FINGERPRINT_NOTE = (
    "指紋の写し。決まった筋書き（台本、回すtick数、種）で世界を回した要約。tools/fingerprint.py、tools/run.py、守りのテストが照らす。"
    "environment（Pythonの版と、数学関数の試し値）は、合否に使わない（環境が変わったことと、退行を見分けるための値）。"
    "取り直しは python3 tools/fingerprint.py --update。単独のコミットで、理由を添える。"
)
SCHEMA_NOTE = (
    "保存する項目の一覧の写し（cp_core/profile.py の schema()）。項目を足す、消す、型、範囲、選べる値を変えると、tools/fingerprint.py と守りのテストが落ちる。"
    "その鍵の形式バージョンを上げるか（移行を書くのは、公開の後から）、NOT_SAVED に理由つきで入れるかを決めてから、python3 tools/fingerprint.py --update で取り直す"
    "（単独のコミットで、理由を添える）。"
)


@dataclass(frozen=True)
class Scenario:
    """筋書き。"""

    name: str
    recipe: object  # 台本を作る組（tools/scripted.py の FileRecipe、DriveRecipe、WallRecipe、ManualRecipe）。下の2つは、ここから引く
    # 走行の下限。(要約の項目の名, 比べ方（FLOOR_OPS の名）, 値) の並び。要約の値だけで判定する。無ければ、空
    floors: tuple = ()
    seed: int = scripted.WORLD_SEED  # 世界の種
    replay: bool = False  # 録ったリプレイも、写し（tests/snapshots/replay.json）と照らすか

    @property
    def ticks(self) -> int:
        """回すtick数。手順（壁、MT）の組は、台本を作って測る（作れなければ ValueError）。"""
        return self.recipe.ticks

    @property
    def start(self) -> StartSpec:
        """この筋書きの、開始の指定（車、コース、走らせ方）。"""
        return self.recipe.start


# 走行の下限の比べ方。値が整数の比べ方（>=、<=）は、要約の値が整数でなければ、満たさない。
FLOOR_OPS = {
    ">=": lambda value, bound: type(value) is int and value >= bound,
    "<=": lambda value, bound: type(value) is int and value <= bound,
    "==": lambda value, bound: type(value) is type(bound) and value == bound,
}
# 走行の下限。仮の値：いまの値（運転役の台本で回した、世界の要約）の、およそ9割。車か、操作補正か、運転役の値を合わせて、満たさなくなった時に、
# 走りを見てから、置き直す。== の行と、1回以上の行と、進行距離の行は、値の割合ではなく、筋書きの役目そのもの（値を合わせても、残す）。
NO_ACCIDENT = (
    ("wall_hits", "==", 0),  # 壁に当たっていない
    ("requery_count", "==", 0),  # 照会を、1度も取り直していない（毎tick全部を探す退行を、ここで拾う）
)
DRIVE_FLOORS = (  # いまの値：280.1 m、毎秒26.8 m、変速3回
    ("odometer_mm", ">=", 252_000),  # 走った距離（最初のコーナーの中まで、進んでいる。コーナーの入口は、スタートから140 m）
    ("top_speed_mm_s", ">=", 24_000),  # 最高速（時速86 km以上）
    ("shifts", ">=", 1),  # 変速の回数（ATが、2速へ上げている）
    ("surface", "==", "asphalt"),  # 最後に、舗装の上にいる
    *NO_ACCIDENT,
)
LAP_FLOORS = (  # いまの値：750.6 m、毎秒33.9 m、変速6回
    ("laps", ">=", 1),  # 1周を、数え終わっている
    ("odometer_mm", ">=", 676_000),
    ("top_speed_mm_s", ">=", 30_700),
    ("shifts", ">=", 5),
    *NO_ACCIDENT,
)
AKANE_FLOORS = (  # いまの値：661.8 m、毎秒31.7 m、変速5回。進行距離は655.8 m
    # 進行距離が、T4の終わり（コースの項目の corners の 650.7 m）より先。s_mm では見ない（スタート位置が s = 1,794 m なので、動かない車でも満たす）。
    ("progress_mm", ">=", 650_700),
    ("odometer_mm", ">=", 596_000),
    ("top_speed_mm_s", ">=", 28_500),
    ("shifts", ">=", 4),
    *NO_ACCIDENT,
)
WALL_FLOORS = (  # いまの値：壁1回、後退1回、3.8 m（壁へ向いたまま終わるので、コースに沿っては、ほとんど進まない）
    ("wall_hits", ">=", 1),  # 壁に当たった
    ("reverse_count", ">=", 1),  # 後退に入った
    ("gear", ">=", 1),  # 最後に、前進へ戻っている
    ("odometer_mm", ">=", 3_400),  # 走った距離（スタートから、左へ曲がりながら進んだ分）
)
MANUAL_FLOORS = (  # いまの値：変速6回、後退1回、66.4 m
    ("shifts", "==", 6),  # 上げる2回、止まってから、世界が下げる2回（3速 → 1速）、後退へ1回、前進へ1回
    ("reverse_count", "==", 1),
    ("gear", ">=", 1),  # 最後に、前進へ戻っている
    ("odometer_mm", ">=", 59_700),
    *NO_ACCIDENT,
)
# 筋書きの一覧。足すときは、末尾に足して、指紋の写しを取り直す。
SCENARIOS = (
    Scenario("script_120", scripted.WORLD),  # run の既定（世界用の台本を渡す）と同じ
    Scenario("no_script_120", scripted.NO_SCRIPT),  # run --realtime の既定（台本を渡さない）と同じ
    Scenario("drive_900", scripted.DRIVE, DRIVE_FLOORS),  # 全体の検証の run-drive と同じ
    Scenario("wall_780", scripted.WALL, WALL_FLOORS, replay=True),  # 全体の検証の run-wall と同じ。リプレイは、接触、走行音、後退のギア
    Scenario("lap_2700", scripted.LAP, LAP_FLOORS, replay=True),  # ここだけで回す。リプレイは、周の始まりとラップ
    Scenario("akane_2400", scripted.AKANE, AKANE_FLOORS, replay=True),  # 全体の検証の run-akane と同じ。リプレイは、ほかのコースと車（範囲、データの版、車体の色）
    Scenario("manual_650", scripted.MANUAL, MANUAL_FLOORS),  # ここだけで回す（手で run --scenario に渡せば、アプリにも通る）
)


def scenario_named(name: str):
    """名の筋書き。無ければ None。"""
    return next((scenario for scenario in SCENARIOS if scenario.name == name), None)


def script_of(scenario: Scenario) -> tuple:
    """筋書きの台本。返すのは (台本の辞書, 検査済みの台本)。台本なしなら (None, None)。作れないか、読めなければ ValueError。"""
    return scripted.script_of(scenario.recipe)


def summary_of(scenario: Scenario) -> dict:
    """筋書きを回した、世界の要約（指紋）。台本が作れないか、定義データが読めなければ ValueError。"""
    return input_reference.sim_summary(script_of(scenario)[1], scenario.ticks, scenario.seed, None, scenario.start)


@functools.lru_cache(maxsize=None)
def replay_of(scenario: Scenario):
    """筋書きを録ったリプレイ（cp_core.replay の Replay）。要約（summary_of）とは別に、もう1度回す。書き換えられない値なので、覚えておいて、同じ物を返す。"""
    script = script_of(scenario)[1]
    sim = input_reference.make_sim(scenario.seed, None, scenario.start)
    made = replay_snapshot.record(sim, lambda world: input_reference.frame_at(script, world.tick), scenario.ticks)
    if made is None:
        raise ValueError(f"{scenario.name} is too short to be a replay ({scenario.ticks} ticks)")
    return made


def floor_problems(scenario: Scenario, summary) -> list:
    """走行の下限を満たさない項目についての文の一覧（満たしていれば、空）。要約の値だけで判定する。

    道具 fingerprint、道具 run（アプリを通した回の要約）、テストが、同じ関数で見る。
    """
    seen = summary if isinstance(summary, dict) else {}
    lines = []
    for name, op, bound in scenario.floors:
        value = seen.get(name)
        if not FLOOR_OPS[op](value, bound):
            lines.append(f"筋書き {scenario.name} の走行の下限：{name} が {value!r}（{op} {bound!r} のはず）")
    return lines


def floor_lines(current: dict, scenarios=SCENARIOS) -> list:
    """いまの値（current_scenarios() の形）が、走行の下限を満たさない筋書きの文の一覧。"""
    return [line for scenario in scenarios if scenario.name in current for line in floor_problems(scenario, current[scenario.name]["summary"])]


def scenario_for(script_value, ticks: int, start: StartSpec, scenarios=SCENARIOS):
    """台本（辞書。台本なしなら None）と、回すtick数と、開始の指定（車、コース、走らせ方）が同じ筋書き。無ければ None。台本は、中身で比べる。

    台本を作れない筋書きは、飛ばす（手順が終わらない退行のときに、関係の無い回まで、止めない）。
    """
    for scenario in scenarios:
        try:
            if scenario.start == start and scenario.ticks == ticks and script_of(scenario)[0] == script_value:
                return scenario
        except ValueError:
            continue
    return None


# --- 環境の値 ---
def digest_of(values: list) -> str:
    """小数の並びを、並べたバイト列（倍精度、リトルエンディアン）の要約値。"""
    return hashlib.sha256(struct.pack(f"<{len(values)}d", *values)).hexdigest()[:DIGEST_CHARS]


def math_probes(count: int = MATH_PROBE_COUNT) -> dict:
    """数学関数の試し値。{関数の名: 要約値}。入力の列は、番号から掛け算と足し算だけで作る（どの環境でも同じ入力になる）。"""
    numbers = range(count)
    return {
        "sin": digest_of([math.sin(-50.0 + i * 0.005) for i in numbers]),
        "cos": digest_of([math.cos(-50.0 + i * 0.005) for i in numbers]),
        "tan": digest_of([math.tan(-1.5 + i * 0.00015) for i in numbers]),
        "atan2": digest_of([math.atan2(-3.0 + i * 0.0003, 1.0 + (i % 97) * 0.11 - 5.0) for i in numbers]),
        "exp": digest_of([math.exp(-20.0 + i * 0.002) for i in numbers]),
        "sqrt": digest_of([math.sqrt(0.001 + i * 0.37) for i in numbers]),
        "hypot": digest_of([math.hypot(-3.0 + i * 0.0003, (i % 97) * 0.11) for i in numbers]),
    }


def environment() -> dict:
    """環境の値。Pythonの版（3.13.5 の形の3つの数）と、数学関数の試し値。"""
    return {"python": ".".join(str(part) for part in sys.version_info[:3]), "math": math_probes()}


# --- いまの値 ---
def current_scenarios(scenarios=SCENARIOS) -> dict:
    """いまのコードで回した、筋書きごとの値。{名: {script（組の名）, ticks, seed, summary}}。台本が作れなければ ValueError。"""
    return {
        scenario.name: {"script": scenario.recipe.name, "ticks": scenario.ticks, "seed": scenario.seed, "summary": summary_of(scenario)}
        for scenario in scenarios
    }


def made_scenarios(scenarios=SCENARIOS) -> tuple:
    """(いまの値, 回せなかった筋書き {名: ValueError})。台本を作れない筋書きがあっても、残りは回す。"""
    made, unmade = {}, {}
    for scenario in scenarios:
        try:
            made.update(current_scenarios((scenario,)))
        except ValueError as exc:
            print(f"  fingerprint: 筋書き {scenario.name} を回せない（台本が作れないか、定義データが読めない）：{exc}")
            unmade[scenario.name] = exc
    return made, unmade


def current_replays(scenarios=SCENARIOS, skipped=()) -> dict:
    """いまのコードで録ったリプレイと、形の表と、形式バージョン。写し（replay_snapshot.read_snapshot()）と同じ形。skipped は、回せない筋書きの名。"""
    return replay_snapshot.current({scenario.name: replay_of(scenario) for scenario in scenarios if scenario.replay and scenario.name not in skipped})


def unmade_words(unmade: dict) -> str:
    """最後の1行に出す、回せなかった筋書きの名と、理由の語。読めないものが1つでもあれば、そちらの語。"""
    reasons = {scripted.reason_of(exc) for exc in unmade.values()}
    return f"unmade={','.join(unmade)} reason={'script_unreadable' if 'script_unreadable' in reasons else 'steps_not_finished'}"


def current_schema() -> dict:
    """いまのコードの、保存する項目の一覧。{鍵: {"version": 形式バージョン, "items": {項目: 型、範囲、選べる値}}}。"""
    return profile.schema()


def field_count(schema: dict) -> int:
    """保存する項目の数（全部の鍵の合計）。最後の1行の fields=。"""
    return sum(len(entry["items"]) for entry in schema.values())


# --- ふるまいの写しを読む ---
def read_json(path: Path):
    """JSONのファイルを読む。無いか、読めなければ None。"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_fingerprint_snapshot(root: Path = ROOT):
    """指紋の写しを読む。返すのは {"environment": …, "scenarios": {名: {script, ticks, seed, summary}}}。無いか、形が違えば None。"""
    data = read_json(Path(root) / FINGERPRINT_SNAPSHOT)
    if not isinstance(data, dict) or not isinstance(data.get("environment"), dict) or not isinstance(data.get("scenarios"), dict):
        return None
    for entry in data["scenarios"].values():
        if not isinstance(entry, dict) or not isinstance(entry.get("summary"), dict):
            return None
    return {"environment": data["environment"], "scenarios": data["scenarios"]}


def read_schema_snapshot(root: Path = ROOT):
    """保存する項目の一覧の写しを読む。返すのは current_schema() と同じ形。無いか、形が違えば（鍵ごとになる前の形も）None。"""
    data = read_json(Path(root) / SCHEMA_SNAPSHOT)
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict) or not keys:
        return None
    for entry in keys.values():
        if not isinstance(entry, dict) or type(entry.get("version")) is not int or not isinstance(entry.get("items"), dict):
            return None
    return {name: {"version": entry["version"], "items": entry["items"]} for name, entry in keys.items()}


def recorded_summary(snapshot: dict, scenario: Scenario):
    """指紋の写しの中の、筋書きの世界の要約。その筋書きが、指紋の写しに無ければ None。"""
    entry = snapshot["scenarios"].get(scenario.name)
    return entry["summary"] if entry is not None else None


# --- 比べる ---
def diff_values(recorded: dict, current: dict, where: str) -> list:
    """2つの辞書（ふるまいの写しの値と、いまの値）の、項目ごとの違い。返すのは、文の一覧（同じなら空）。"""
    lines = []
    for key in sorted(set(recorded) | set(current)):
        if key not in recorded:
            lines.append(f"{where}.{key}: ふるまいの写しに無い項目（いま {current[key]!r}）")
        elif key not in current:
            lines.append(f"{where}.{key}: ふるまいの写しにあるが、いまは無い項目（ふるまいの写しは {recorded[key]!r}）")
        elif recorded[key] != current[key] or type(recorded[key]) is not type(current[key]):
            lines.append(f"{where}.{key}: {recorded[key]!r} から {current[key]!r} へ変わった")
    return lines


def compare_scenarios(recorded: dict, current: dict) -> list:
    """指紋の写しの筋書きと、いまの筋書きの違い。返すのは、文の一覧（同じなら空）。"""
    lines = []
    for name in sorted(set(recorded) | set(current)):
        if name not in recorded:
            lines.append(f"筋書き {name}: 指紋の写しに無い（筋書きを足したら、指紋の写しを取り直す）")
        elif name not in current:
            lines.append(f"筋書き {name}: 指紋の写しにあるが、いまは無い")
        else:
            old, new = recorded[name], current[name]
            lines += diff_values({key: old.get(key) for key in ("script", "ticks", "seed")}, {key: new[key] for key in ("script", "ticks", "seed")}, f"筋書き {name}")
            lines += diff_values(old["summary"], new["summary"], f"筋書き {name} の要約")
    return lines


def compare_schema(recorded: dict, current: dict) -> list:
    """保存する項目の一覧の違い。返すのは、文の一覧（同じなら空）。鍵ごとに、形式バージョンと、項目の1つずつを見る。"""
    lines = []
    for name in sorted(set(recorded) | set(current)):
        if name not in recorded or name not in current:
            lines.append(f"保存の鍵 {name}: {'ふるまいの写しに無い' if name not in recorded else 'ふるまいの写しにあるが、いまは無い'}")
            continue
        old, new = recorded[name], current[name]
        lines += diff_values({"version": old["version"]}, {"version": new["version"]}, f"保存の鍵 {name} の形式バージョン")
        lines += diff_values(old["items"], new["items"], f"保存する項目 {name}")
    return lines


def keys_with_the_same_version(recorded, current: dict) -> list:
    """保存する項目が変わったのに、形式バージョンが上がっていない、保存の鍵の名。recorded は、写しの一覧（無ければ None）。"""
    return [
        name for name, new in sorted(current.items())
        if recorded and name in recorded and recorded[name]["items"] != new["items"] and new["version"] <= recorded[name]["version"]
    ]


def environment_changed(recorded: dict, current: dict) -> list:
    """環境の値の違い。返すのは、文の一覧（同じなら空）。合否には使わない。"""
    lines = diff_values({"python": recorded.get("python")}, {"python": current["python"]}, "環境")
    recorded_math = recorded.get("math") if isinstance(recorded.get("math"), dict) else {}
    return lines + diff_values(recorded_math, current["math"], "数学関数の試し値")


# --- ふるまいの写しを書く ---
def snapshot_text(note: str, body: dict) -> str:
    return json.dumps({"_notes": note, **body}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def update(root: Path = ROOT, scenario_list=SCENARIOS, versions=None) -> int:
    """3つのふるまいの写しと、データの版の写しを書く。変わったものの名を出す。versions は、データの版と要約値（既定は、いまの定義データから作る）。

    走行の下限を満たさない筋書きが1本でもあるか、走りに効く値が変わったのに、データの版が上がっていないか、リプレイの形の表が変わったのに、形式バージョンが
    上がっていなければ、何も書かずに1。回せない筋書きが1本でもあれば、何も書かずに2。
    """
    scenarios, unmade = made_scenarios(scenario_list)
    if unmade:
        return finish("fingerprint", INCOMPLETE, f"updated=0 {unmade_words(unmade)}")
    if not scenarios:
        return finish("fingerprint", INCOMPLETE, "updated=0 reason=no_scenarios")
    below = floor_lines(scenarios, scenario_list)
    if below:
        # 走行が成り立っていない筋書きの要約を、写しにしない（止まったままの車の指紋は、何を変えても動かない）。
        for line in below:
            print(f"  fingerprint: {line}")
        return finish("fingerprint", FAIL, f"updated=0 reason=floor_not_met floors={len(below)}")
    versions = data_versions.current() if versions is None else versions  # 定義データは、読める（筋書きの世界を、もう作ってある）
    recorded = data_versions.read_snapshot(root)
    forgotten = data_versions.compare(recorded, versions)[0] if recorded is not None else []
    replays = current_replays(scenario_list)
    shape = replay_snapshot.read_shape(root)
    if shape is None and (Path(root) / replay_snapshot.SNAPSHOT).exists():
        # 断らない（断ると、壊れた写しを、書き直す口が無くなる）。上げ忘れを見ていないことは、知らせる。
        print(f"  fingerprint: リプレイの写し（{replay_snapshot.SNAPSHOT}）の、形の表が読めないので、形式バージョンの上げ忘れを、照らせなかった。前のコミットの写しと比べてから、コミットする")
    reshaped = replay_snapshot.forgotten(shape, replays)
    if forgotten or reshaped:
        # 写しだけを新しくすると、版の上げ忘れが、見えなくなる。
        for line in forgotten + reshaped:
            print(f"  fingerprint: {line}")
        return finish("fingerprint", FAIL, f"updated=0 reason=version_not_raised versions={len(forgotten) + bool(reshaped)}")  # 上げ忘れている版の数
    kept = keys_with_the_same_version(read_schema_snapshot(root), current_schema())
    for name in kept:
        # 断らない：人にHTMLを渡す前の鍵なら、上げなくてよい（cp_core/profile.py の頭の表）。渡したかどうかは、ここでは分からない。
        print(f"  fingerprint: 保存の鍵 {name}: 項目が変わったのに、形式バージョンが上がっていない。人に渡したHTMLが使っている鍵なら、上げてから、もう1度取り直す")
    texts = {
        FINGERPRINT_SNAPSHOT: snapshot_text(FINGERPRINT_NOTE, {"environment": environment(), "scenarios": scenarios}),
        SCHEMA_SNAPSHOT: snapshot_text(SCHEMA_NOTE, {"keys": current_schema()}),
        replay_snapshot.SNAPSHOT: snapshot_text(replay_snapshot.NOTE, replays),
        data_versions.SNAPSHOT: snapshot_text(data_versions.NOTE, versions),
    }
    changed = []
    for rel, text in texts.items():
        path = Path(root) / rel
        try:
            before = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            before = None
        if before != text:
            changed.append(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for rel in texts:
        print(f"  fingerprint: {rel}: {'変わった' if rel in changed else '変わっていない'}")
    names = ",".join(Path(rel).name for rel in changed) or "none"
    return finish("fingerprint", OK, f"updated={len(texts)} changed={names}" + (f" same_format_version={','.join(kept)}" if kept else ""))


def check(root: Path = ROOT, scenario_list=SCENARIOS) -> int:
    """3つのふるまいの写しと照らす。走行の下限も見る（写しと同じでも、満たさなければ1）。

    台本を作れない筋書きがあれば2（合格にしない）。それでも、残りの筋書きと、そのリプレイと、保存する項目は照らして、違いを出す。
    """
    snapshot, schema, recorded_replays = read_fingerprint_snapshot(root), read_schema_snapshot(root), replay_snapshot.read_snapshot(root)
    kept = ((FINGERPRINT_SNAPSHOT, snapshot), (SCHEMA_SNAPSHOT, schema), (replay_snapshot.SNAPSHOT, recorded_replays))
    missing = [Path(rel).name for rel, value in kept if value is None]
    if missing:
        for name in missing:
            print(f"  fingerprint: ふるまいの写し（tests/snapshots/{name}）が無いか、読めない。黙って作らない。取り直す口は --update")
        return finish("fingerprint", INCOMPLETE, f"scenarios=0 fields=0 replays=0 reason=no_snapshot missing={','.join(missing)}")
    scenarios, unmade = made_scenarios(scenario_list)
    if not scenarios and not unmade:
        return finish("fingerprint", INCOMPLETE, "scenarios=0 fields=0 replays=0 reason=no_scenarios")
    fields, replays = current_schema(), current_replays(scenario_list, unmade)
    world_lines = compare_scenarios({name: entry for name, entry in snapshot["scenarios"].items() if name not in unmade}, scenarios)
    schema_lines = compare_schema(schema, fields)
    replay_lines = replay_snapshot.compare(recorded_replays, replays, unmade)
    below = floor_lines(scenarios, scenario_list)
    env_lines = environment_changed(snapshot["environment"], environment())
    if (world_lines or replay_lines) and env_lines:
        # 先に出す。世界の要約とリプレイの違いは、退行ではなく、環境が変わったためかもしれない。
        print("  fingerprint: 環境が変わった（Pythonの版か、数学関数の結果が、指紋の写しを取ったときと違う）。下の違いは、退行とは限らない。")
    for line in env_lines:
        print(f"  fingerprint: 環境：{line}")
    found = (("world", world_lines), ("schema", schema_lines), ("replay", replay_lines), ("floor", below))
    for _, lines in found:
        for line in lines:
            print(f"  fingerprint: {line}")
    problems = sum(len(lines) for _, lines in found)
    summary = f"scenarios={len(scenarios)} fields={field_count(fields)} replays={len(replays['scenarios'])} problems={problems}"
    failed = [name for name, lines in found if lines]
    if failed:
        summary += " failed=" + ",".join(failed)
    if unmade:
        summary += f" {unmade_words(unmade)}"
    summary += f" env={'changed' if env_lines else 'same'}"
    return finish("fingerprint", INCOMPLETE if unmade else FAIL if problems else OK, summary)


def main() -> int:
    ap = argparse.ArgumentParser(description="指紋と、保存する項目の一覧と、録ったリプレイを、ふるまいの写しと照らす")
    ap.add_argument("--update", action="store_true", help="3つのふるまいの写し（単独のコミットで、理由を添える）と、データの版の写しを取り直す")
    args = ap.parse_args()
    return update() if args.update else check()


if __name__ == "__main__":
    sys.exit(main())
