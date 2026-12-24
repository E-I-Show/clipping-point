"""台本から、世界の要約と、tickごとの入力フレームを量子化した値を、純Pythonで計算する（参照）。

tools/run.py、tools/web_smoke.py、tools/fingerprint.py が使う。同じ計算を2か所に書かない。pyxel は読み込まない（cp_core と、cp_app の、
pyxel を読み込まないモジュールだけを読む）。
アプリ（cp_app）が、入力フレームを順のまま、欠かさずに世界へ渡していれば、アプリの世界の要約は、ここの値と同じになる。
世界は、アプリと同じ読み方（cp_app/data_files.py と cp_core/datadefs.py）で読んだ定義データから作る（load_data、make_sim）。
試験用データを重ねた回の参照は、同じ試験用データを重ねて作る（pack）。
道具が世界を回すときの、車、コース、走らせ方は、ここの1か所に置く（CAR_ID、TRACK_ID、tool_options()。まとめた開始の指定が tool_start()）。
指紋の筋書きも、筋書きに当たらない回の参照も、ここから引く。道具は、開始の指定を、検証の口からアプリへ渡す。
  道具の走らせ方は、アナログ操作の組の、応答カーブ3つと遊びを段階1にする（台本と運転役の入力が、そのまま効くように）。ほかは、既定の段階。
アプリの既定（開始の指定を渡さないときの、車、コース、走らせ方）も、ここに書く（app_start()）。アプリの側の値を読まない、道具の期待する値。
アプリの世界が、期待する値で回っていることは、結果の start（世界が実際に使った値）と照らして見る（start_problem。道具 run と web-smoke）。
道具が使う台本のファイル（運転役の台本と、壁とMTの手順の台本は、ファイルを持たない。tools/scripted.py が、使うたびに作る）。どちらも、合計は
100 tick以内。舵、アクセル、ブレーキのアナログ値とデジタル値のどれも、1度は0でない値になる。アナログ値に 1.0 と -1.0 を1か所ずつ持つ
（ブラウザへ渡すと整数で届く）。同じボタンを、間を空けて2度押す区間を持つ。この中身は tests/test_input_script.py が見張る。
  tools/input_script_world.json（WORLD_SCRIPT）  世界用。道具 run の既定と、指紋の筋書き script_120。押すボタンは、変速の2つだけ（画面を進める
      ボタンと、視点のボタンを含めない。世界の筋書きが、画面の操作に左右されないように）。2つを同時に押す区間が、合わせて20 tick以上ある。
  tools/input_script_smoke.json（SMOKE_SCRIPT）  入力の跡の確かめ用。10個のボタンの全部を押す。web-smoke の筋書き script が使う。
      途中で視点が替わり、ポーズが開くので、参照は、画面の状態（cp_core/flow.py の Flow）を通して作る（flow_reference()）。
ほかに、画面の入力だけの、小さい台本が1本ある（値は、どれも0）：
  tools/input_script_menu.json（MENU_SCRIPT）    決定を2度押して、タイトルから、選択、走行へ進む。道具 run の --app-default が使う。
      世界が進み始めるまでの更新の数は、ここに、数で書く（MENU_TICKS。参照も同じ Flow で作ると、同じ誤りを写すため）。
画面を進める筋書きの台本2本（tools/input_script_flow_drive.json、input_script_flow_menu.json）は、tools/flow_scenarios.py が持つ。
デスクトップ版とブラウザ版の突き合わせ（summary_differences）も、ここに置く。項目ごとの比べ方は、世界（cp_core/sim.py の
summary_compare()）から引く。比べ方の表に無い項目が、要約にあれば ValueError（道具は、2にする。見ずに通さない）。
"""
import functools
import json
import sys
from pathlib import Path

from _common import APP, TOOLS

if str(APP) not in sys.path:
    sys.path.append(str(APP))  # cp_core と cp_app を読む。後ろに足す（標準ライブラリの名前を隠さないように）

from cp_app import data_files  # noqa: E402 - pyxel を読み込まないモジュール
from cp_core import controls, input_script  # noqa: E402
from cp_core import sim as world  # noqa: E402
from cp_core.flow import Flow, default_controls  # noqa: E402
from cp_core.input_frame import DIGEST_START, NEUTRAL, fold, quantize  # noqa: E402
from cp_core.options import LEVEL_MIN, PEDALS_TRIGGER, TRANSMISSION_AT, RunOptions, StartSpec  # noqa: E402
from cp_core.profile import SAVED_KEYS, Saved, Settings  # noqa: E402
from cp_core.setup import STANDARD  # noqa: E402
from cp_core.sim import Sim  # noqa: E402

SMOKE_SCRIPT = TOOLS / "input_script_smoke.json"  # 入力の跡の確かめ用の台本（10個のボタンの全部）
WORLD_SCRIPT = TOOLS / "input_script_world.json"  # 世界用の台本（ボタンは、変速の2つだけ）
MENU_SCRIPT = TOOLS / "input_script_menu.json"  # 画面の入力だけの台本（決定を2度押す）
# MENU_SCRIPT で、世界が進み始めるまでの、更新の数。0〜4 が何も押さない（タイトル）、5 が1度目の決定（選択へ）、13 が2度目の決定（走行へ。画面が替わった
# tickは、世界を進めない）。14 から、世界が進む。
MENU_TICKS = 14
# 道具の、車とコースの id の既定。道具が世界を作るときは、ここから引く。
CAR_ID = "kazane"
TRACK_ID = "test_loop"
# アプリの既定の、車とコースの id（cp_core/flow.py の CAR_ID、TRACK_ID と同じはずの値）。コースは、道具の既定（テストと指紋の土台の、
# 仮の周回路）と違う。
APP_CAR_ID = "kazane"
APP_TRACK_ID = "akane_short"
# 既定の段階（定義データ assists.json の presets と同じはずの値）。並びは controls.ITEMS。定義データを読まずに、ここに書く（アプリが、
# アナログとデジタルの組を取り違えたことを、同じ間違いを写さずに拾うため）。presets を変えたら、ここも変える（tests/test_options.py が照らす）。
PRESET_ANALOG = (3, 3, 3, 3, 2, 2, 3, 3)
PRESET_DIGITAL = (4, 3, 4, 3, 3, 3, 3, 3)
APP_SFX_VOLUME = 8  # アプリの既定の、効果音の音量（cp_core/profile.py の Settings の既定値と同じはずの値）
APP_SETUP = (3, 3, 3, 3, 3, 2)  # アプリの既定のセッティングの段階（標準の組。cp_core/setup.py の STANDARD と同じはずの値）。並びは setup.ITEMS
# 道具の走らせ方で、アナログ操作の組の、段階1にする調整項目（応答カーブが直線、遊びが、いちばん小さい）。
STRAIGHT_ITEMS = ("steer_curve", "throttle_curve", "brake_curve", "dead_zone")


def tool_options(assist: bool = True, transmission: str = TRANSMISSION_AT, setup: tuple = STANDARD) -> RunOptions:
    """道具（指紋、参照、煙テスト、テスト）が世界を回すときの、走らせ方。変速は、既定では AT（MT は、MT の手順と、MT の場面のテストだけ）。

    セッティングは、既定では標準（ほかの段階は、セッティングのテストと、tests/control_rig.py の表だけ）。
    """
    analog = tuple(LEVEL_MIN if name in STRAIGHT_ITEMS else level for name, level in zip(controls.ITEMS, PRESET_ANALOG, strict=True))
    return RunOptions(assist=assist, analog_levels=analog, digital_levels=PRESET_DIGITAL, pedals=PEDALS_TRIGGER, transmission=transmission, setup=setup)


def tool_start(car_id: str = CAR_ID, track_id: str = TRACK_ID, transmission: str = TRANSMISSION_AT) -> StartSpec:
    """道具が、検証の口からアプリへ渡す、開始の指定。"""
    return StartSpec(car_id, track_id, tool_options(transmission=transmission))


def app_start() -> StartSpec:
    """開始の指定を渡さないときに、アプリが使うはずの値（アプリの既定。設定が、まだ保存されていないので、アシストはON、変速は AT。セッティングは標準）。"""
    options = RunOptions(
        assist=True, analog_levels=PRESET_ANALOG, digital_levels=PRESET_DIGITAL, pedals=PEDALS_TRIGGER, transmission=TRANSMISSION_AT, setup=APP_SETUP,
    )
    return StartSpec(APP_CAR_ID, APP_TRACK_ID, options)


def load_script(path) -> tuple:
    """台本のファイルを読む。返すのは (台本の辞書, 検査済みの台本)。読めない、JSONでない、形が違う、は ValueError。"""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: {type(exc).__name__}: {exc}") from exc
    return value, input_script.parse(value)


def frame_at(script, tick: int):
    """tick の入力フレーム。script が None（台本なし）なら、何も押していない入力フレーム。"""
    return NEUTRAL if script is None else script.frame_at(tick)


@functools.lru_cache(maxsize=None)
def load_data(pack=None):
    """定義データを、アプリと同じ読み方で読む（読み込み検査つき）。pack は、重ねる試験用データの名（無ければ None）。

    問題があれば datadefs.DataError、試験用データが無ければ ValueError（どちらも ValueError の仲間）。
    読み込んだ定義は、引くたびに複製を渡すので、覚えておいて、いくつの世界へ渡してもよい。
    """
    return data_files.load({} if pack is None else {data_files.PACK_ENV: pack}, None)


def make_sim(seed: int = 0, pack=None, start: StartSpec = tool_start()) -> Sim:
    """世界を作る。種は seed（アプリの世界の種は、いまは0）。車、コース、走らせ方の既定は、道具の既定。"""
    return Sim(seed, load_data(pack), start.car, start.track, start.options)


def advance(sim: Sim, frame, listener=None) -> None:
    """世界を1 tick進める。listener（tools/audio_reference.py の Listener）を渡せば、音の要求も数えさせる。"""
    gear = sim.car.gear
    sim.step(frame)
    if listener is not None:
        listener.hear(sim, gear)


def sim_summary(script, ticks: int, seed: int = 0, pack=None, start: StartSpec = tool_start(), first: int = 0, listener=None) -> dict:
    """世界に、台本の入力フレームを、first 番目から ticks 番目の手前まで、順に流したときの、世界の要約。pack は、重ねる試験用データの名。

    first は、世界が進み始めるまでの、更新の数（タイトルから始める回。開始の指定を渡す回は、0）。listener は、advance() の注。
    """
    sim = make_sim(seed, pack, start)
    for tick in range(first, ticks):
        advance(sim, frame_at(script, tick), listener)
    return sim.summary()


def nothing_saved(pack=None, settings: Settings = Settings(), notice: str = "") -> Saved:
    """保存が、まだ無いときの、読み込みの結果。settings と notice は、テストが替える値。操作設定は、読み込んだ定義の既定。"""
    return Saved(settings, default_controls(load_data(pack)), notice, frozenset(key.name for key in SAVED_KEYS))


def make_flow(start: StartSpec | None = None, pack=None, saved: Saved | None = None, keep=lambda settings, controls: "") -> Flow:
    """画面の状態（アプリと同じ Flow）。道具とテストは、ここから作る。既定は、保存が無く、書いても何も残さない（keep は、書けたふりをする）。"""
    return Flow(load_data(pack), nothing_saved(pack) if saved is None else saved, keep, start)


def flow_reference(script, ticks: int, start: StartSpec | None = tool_start(), pack=None) -> dict:
    """画面の状態（アプリと同じ Flow。設定は既定、知らせは無し）に、台本の入力フレームを、順に ticks 回流した後の、参照の値。

    返すのは、アプリの結果と同じ名の値：screen（いまの画面）、held_ticks（世界を進めなかった更新の数）、recoveries（コース中央へ戻した回数）、
    sim（世界の要約）と、view（いまの視点）。世界が無ければ、sim と recoveries は None。start が None なら、タイトルで始める。
    アプリと同じ Flow を通すので、Flow の誤りは、ここでは見えない（道具は、画面、止まった数、戻した回数、視点を、数でも持つ）。
    """
    flow = make_flow(start, pack)
    for tick in range(ticks):
        flow.step(frame_at(script, tick))
    session = flow.session
    return {
        "screen": flow.screen, "held_ticks": flow.held_ticks, "view": flow.viewpoint,
        "sim": None if session is None else session.summary(), "recoveries": None if session is None else session.recoveries,
    }


def quantized_rows(script, ticks: int) -> list:
    """tick 0 から ticks−1 までの、入力フレームを量子化した値の組の列。"""
    return [quantize(frame_at(script, tick)) for tick in range(ticks)]


def digest_of(rows) -> int:
    """量子化した値の組の列から、入力の要約値を計算し直す。"""
    digest = DIGEST_START
    for row in rows:
        digest = fold(digest, row)
    return digest


# --- アプリの世界が使った、車、コース、走らせ方 ---
def start_problem(result, want: StartSpec) -> str:
    """アプリの結果の start（世界が実際に使った、車、コース、走らせ方）が、期待する値 want と同じか。返すのは、違うときの文（同じなら、空の文字列）。

    型の違い（true と 1、3 と 3.0）も、違いに数える（JSONの文にして比べる）。
    """
    seen, wanted = (json.dumps(value, sort_keys=True) for value in (result.get("start") if isinstance(result, dict) else None, want.as_value()))
    if seen == wanted:
        return ""
    return f"世界が使った車、コース、走らせ方が {seen}（{wanted} のはず。渡した開始の指定が届いていないか、アプリの既定が、tools/input_reference.py と違う）"


# --- デスクトップ版とブラウザ版の突き合わせ ---
def summary_periods(start: StartSpec = tool_start()) -> dict:
    """折り返して比べる項目の、1周の長さ（量子化した整数）。コースで違うので、比べる回と同じ開始の指定の世界から引く（既定は、道具の既定）。"""
    return make_sim(start=start).summary_periods()


def unknown_summary_fields(*summaries) -> list:
    """要約（辞書でないものは飛ばす）の項目のうち、比べ方の表（cp_core/sim.py）に無い名。整列した順。"""
    rules = world.summary_compare()
    return sorted({str(name) for summary in summaries if isinstance(summary, dict) for name in summary if name not in rules})


def _whole(value) -> bool:
    return type(value) is int


def summary_gap(got, want, periods: dict):
    """2つの世界の要約の、量子化する項目（許容差つき、折り返した差）の差の、いちばん大きい値（量子化の刻みで数える）。

    許容差の余裕を見るための値（道具の最後の1行に出す。判定には使わない）。比べられない（辞書でない、片方に無い、整数でない、
    1周の長さが無い）項目があれば None。
    """
    if not isinstance(got, dict) or not isinstance(want, dict):
        return None
    worst = 0
    for name, kind in world.summary_compare().items():
        if kind == world.COMPARE_EXACT:
            continue
        a, b = got.get(name), want.get(name)
        if not (_whole(a) and _whole(b)) or (kind == world.COMPARE_WRAP and name not in periods):
            return None
        gap = a - b if a >= b else b - a
        if kind == world.COMPARE_WRAP:
            gap %= periods[name]
            gap = min(gap, periods[name] - gap)
        worst = max(worst, gap)
    return worst


def summary_differences(got, want, tolerance: int, periods: dict) -> list:
    """2つの世界の要約（デスクトップ版とブラウザ版）を、項目ごとの比べ方で比べる。返すのは、違いの文の一覧（同じなら空）。

    比べ方は、世界の表（cp_core/sim.py の summary_compare()）から引く。
      完全一致            値と型が同じ（1 と true を、同じに見ない）
      許容差つき          どちらも整数で、量子化の刻みで数えた差が tolerance 以下
      折り返した差        どちらも整数で、1周（periods の、その項目の長さ）で折り返した差が tolerance 以下
    片方にしか無い項目は、違い。要約が辞書でなければ、違い。
    比べ方の表に無い項目、1周の長さが無い項目があれば ValueError（見ずに通さない。道具は、2にする）。
    """
    if not isinstance(got, dict) or not isinstance(want, dict):
        return [f"世界の要約が、辞書でない（{type(got).__name__} と {type(want).__name__}）"]
    unknown = unknown_summary_fields(got, want)
    if unknown:
        raise ValueError(f"要約に、比べ方の表（cp_core/sim.py の SUMMARY_FIELDS）に無い項目がある：{unknown}")
    rules = world.summary_compare()
    lines = []
    for name in sorted(set(got) | set(want)):
        if name not in got or name not in want:
            lines.append(f"{name}: 片方にしか無い（{got.get(name)!r} と {want.get(name)!r}）")
            continue
        a, b, kind = got[name], want[name], rules[name]
        if kind == world.COMPARE_EXACT:
            if a != b or type(a) is not type(b):
                lines.append(f"{name}: {a!r} と {b!r}（完全一致のはず）")
            continue
        if not (_whole(a) and _whole(b)):
            lines.append(f"{name}: {a!r} と {b!r}（どちらも整数のはず）")
            continue
        gap = a - b if a >= b else b - a
        if kind == world.COMPARE_WRAP:
            if name not in periods:
                raise ValueError(f"折り返して比べる項目 {name} の、1周の長さが無い")
            gap %= periods[name]
            gap = min(gap, periods[name] - gap)
        if gap > tolerance:
            lines.append(f"{name}: {a!r} と {b!r}（差が、量子化の刻みで {gap}。許容差は {tolerance}）")
    return lines
