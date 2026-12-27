"""デスクトップ版を、画面なしで決まったtickだけ別プロセスで回す。

  python3 tools/run.py [--ticks N] [--realtime] [--script FILE | --no-script] [--car ID] [--track ID] [--app-default] [--pack 名] [--timeout 秒]
  python3 tools/run.py --scenario 名 [--pack 名] [--timeout 秒]

  --scenario 名  名指しした筋書きを、速い経路で、アプリに通す。台本、回すtick数、車、コース、走らせ方、走行の下限を、
              筋書きから引く（手で渡す値と、ずれない）。--ticks、--script、--no-script、--car、--track、--app-default、--realtime とは、一緒に使えない。
              名は、2つの表のどちらか：
                指紋の筋書き（tools/fingerprint.py の SCENARIOS）      走行から始める。指紋の写しと照らす
                画面を進める筋書き（tools/flow_scenarios.py の SCENARIOS）  タイトルから始めて、画面の操作で進む（開始の指定を渡さない）。期待する終わりの
                                                                  画面（走行か、リプレイ）、視点、止まった更新の数、戻した回数、変速の回数、録った回分の数、
                                                                  再生位置は、筋書きが、数で持つ。指紋は照らさない
  既定        速い経路。アプリ自前のループ（pyxel.flip）で回す。入力は、世界用の台本（tools/input_script_world.json）
  --realtime  本番と同じ経路。pyxel.run で実時間（毎秒60回）で回す。台本を渡さず、入力アダプタを実物のPyxelで毎tick呼ぶ
  --script FILE  この台本（JSON）を渡す。どちらの経路でも使える
  --no-script    台本を渡さない（入力アダプタから読む）。どちらの経路でも使える
  --car ID、--track ID  この車とコースで回す。省けば、道具の既定（tools/input_reference.py）
  --app-default  開始の指定を渡さない。アプリはタイトルで始まるので、画面の入力だけの台本（tools/input_script_menu.json。決定を2度押す）を渡して、選択、走行へ
              進める。--car、--track、--script、--no-script とは一緒に使えない（走行の前の更新の数を、道具の側に数で持つのは、この台本だけ）
  --pack 名      試験用データ（testpacks/<名>/）を重ねて回す（環境変数 CP_DATA_PACK でアプリへ渡す）。指紋は照らさない

開始の指定（車、コース、走らせ方）は、環境変数 CP_SMOKE_START でアプリへ渡す。走らせ方は、道具の走らせ方（tools/input_reference.py の
tool_options()）。参照の世界も、同じ車、コース、走らせ方で作る。--app-default の回は、道具の側に書いたアプリの既定（app_start()）で作り、台本は、走行の前の
更新の数（input_reference.MENU_TICKS）の後から流す。どの回も、参照は、世界を直に回して作る（アプリと同じ Flow を通さない。同じ誤りを写さないため）。
だから、--script で、途中でポーズを開く台本（tools/input_script_smoke.json など）を渡すと、合格しない。画面を進める筋書きは、世界がどう進むかを、
筋書きが持つ（tools/flow_scenarios.py の parts）ので、そのとおりに回した参照と照らす。

終了コード：0＝合格、1＝回ったが合わない、2＝全tickを回り切れない（時間切れ、結果ファイルが無い）・
台本が作れない・読めない・回すtick数が台本の合計より短い・--scenario の名の筋書きが無い・指紋の写しが無い（読めない。--scenario の筋書きが、写しに
無い、も含む）・--pack の名の試験用データが無い（置き場が無い、
置き場にファイルが1つも無い、名の字が違う）・参照の世界を作れない（道具が、定義データを読めない）。
アプリの終了コードが0でも、それだけでは合格にしない。pyxel.quit() は常に0で終わるため。
失敗にする条件：アプリの終了コード、結果ファイルが無い、回したtickが違う、終わりの画面が走行（race）でない（画面を進める筋書きは、筋書きの画面。確かめ screen）、
世界を進めなかった更新の数（held_ticks。--app-default の回は MENU_TICKS、画面を進める筋書きは筋書きの数、ほかは0）が違う、世界のtick（sim_tick）と、
コース中央へ戻した回数（recoveries）が違う、画面を進める筋書きの、変速の回数（shifts）が違う、
リプレイで終わる筋書きで、世界の値（sim、start、recoveries）が null でない、開いているリプレイの要約（結果の replay。車とコース、録った回分の数と中身の要約値、
再生位置と終わり、速さ、止まっているか、カメラ、HUD、その時点の車の位置と、前へ動いた距離）が、アプリの外で直に進めた参照と違うか、回分の数と再生位置が、筋書きの数と違う。
ほかの回で、それが null でない（確かめの名は、どちらも replay）、
再生の音の値を鳴らす側へ渡した更新の数（結果の replay_ticks）が、筋書きの数（リプレイを開かない回は0）と違う（確かめの名は replay_ticks）、
実描画の回数が範囲の外（tickの半分の前後）、3Dの絵の判定（下の一覧）が合わない、画面が裏画面と違う、回した経路が違う、
入力の出どころが違う（台本か入力アダプタか）、入力アダプタを呼んだ回数と、直読みを呼んだ回数が違う
（どちらも、台本なら0、入力アダプタなら回したtickと同じ。直読みは、デスクトップ版では値を返さないが、呼んだ回数は数える）、
世界の要約が参照（tools/input_reference.py。台本なしなら、何も押していない入力。世界は、アプリと同じ読み方で読んだ定義データから作る。
--pack の回は、同じ試験用データを重ねて作る）と違う、
世界が実際に使った車、コース、走らせ方（結果の start）が、渡した開始の指定（--app-default の回は、道具の側に書いたアプリの既定。画面を進める筋書きは、
選んだはずの値。途中で操作設定を差し替える筋書きは、差し替えた後の値）と違う
（確かめの名は sim_ids）、
世界の要約が、指紋の写し（tests/snapshots/fingerprint.json）の、同じ筋書き（台本の有無と中身、回したtick数、開始の指定が同じもの）の要約と違う、
同じ筋書き（--scenario の回は、名指しした筋書き）に、走行の下限（tools/fingerprint.py の Scenario.floors）があって、アプリの世界の要約が、それを
満たさない（確かめの名は floor。指紋を照らさない --pack の回でも、見る。リプレイで終わる回は、アプリの結果に世界が無いので、最後に走った世界の、参照の要約で
見る。アプリの走りが、参照と同じことは、replay の、中身の要約値が見る）、
鳴らした音の数（結果の audio。種類ごとの、鳴らしたtickの数、スキールの鳴り始め、効果音の数、外からの合図で止めた回数）が、世界と再生を直に回して数えた参照
（tools/audio_reference.py）と1つでも違う（確かめの名は audio。音そのものは、道具 audio が見る。音量の試し鳴らしの数だけは、画面を進める筋書きが、数で持つ）、
鳴らす側が使っている音量（結果の sfx_volume）が、アプリの既定（画面で音量を替える筋書きは、替えた値）でない（確かめの名は sfx_volume）、
保存の往復が通っていない・保存先の名が file でない、道具が自分で読んだ保存のファイル（設定と操作設定の2つ）が往復の見本と違う、
ふつうの保存の名前空間（main。--pack の回は pack_<名>）に、あるはずの鍵と値のほかのものがある・あるはずのものが無い（確かめの名は save_main。あるはずの
ものを持つのは、画面を進める筋書きだけ（tools/flow_scenarios.py の saved）。ほかの回は、0件。--pack の回は、main のファイルが0件であることも見る）、
結果の data が合わない（表ごとの件数が、道具が定義データのファイルを自分で読んで数えた件数と違う。警告が0件でない。
重ねた試験用データの名が、渡した名と違う（渡していなければ null）。設定を読んだ保存の口の名前空間が、main
（渡していれば pack_<名>）でない）。数え方と確かめは tools/data_reference.py。
保存は、置き場（out/run/saves）を、環境変数 CP_SAVE_DIR でアプリへ渡す。アプリは、検証の口のときだけ、名前空間 selfcheck で
保存の往復を回して、書いた鍵を残す。道具は、そのファイルを自分で読み、封筒を開けて、往復の見本と比べる（アプリの申告だけに頼らない）。
ふつうの保存の確かめは、保存の往復が main に触れないこと、起動時に書かないこと、選択の画面で決定した値と、操作設定を閉じた時の値だけが書かれることの確かめ。試験用データを重ねたときの、
名前空間の切り替えは、結果の data の namespace でも見る（値を替える、画面を進める筋書きのほかは、何も書かないので、ファイルでは分からない）。
指紋の筋書きに無い回し方（--ticks N、--script FILE、--car ID、--app-default、--pack 名 など）では、指紋の確かめを外して、最後の1行に
fingerprint=skipped と出す。運転役の台本と、壁とMTの手順の台本（tools/scripted.py）は、道具が作って out/run/script.json に書き、アプリへ渡す。
最後の1行の scenario= は、名指しした筋書き（無ければ none）。start= は、開始の指定を渡したか（given）、渡さなかったか（app_default）、画面の操作で
選んだか（chosen）と、期待した車とコース。
3Dの絵の判定（結果の scene。アプリが、結果を書く直前に、判定用の実描画で数えた値。判定の関数と、値の形は tools/scene_reference.py）：
  view        描いた視点が、期待するもの（後方追従。画面を進める筋書きは、筋書きが持つ、走行の視点か、リプレイのカメラ。ほかの確かめの期待も、その視点のもので見る）
  backdrop    背景が写っている（空の役割の色の画素が、下限以上）
  scene3d     3Dが描かれている（コースの画素と、車の画素が、どちらも下限以上。車だけの絵、コースだけの絵を、通さない）
  mirror      左右と前後が、正しく写っている（判定用の柱と印の重心）。スタート位置（向き0、z=0）では、向きの符号の誤りと、
              カメラや車の位置だけの反転の付け忘れは、絵に出ない。拾うのは、車が走る回（全体の検証の run-drive と run-akane）と、巡回
  palette     当てたパレットが、道具が定義データのファイルを自分で読んだ32色と同じ（--pack の回は、同じ試験用データを重ねて読む）
  scene_same  ふだんの実描画が、判定と同じ3Dを描いている（裏画面と、判定用の3枚目の、2Dの描画命令の矩形の外の違う画素が0）
  back_ink    2Dの描画命令が、裏画面に描かれている（矩形の内の違う画素が1以上）
  back_live   周期の中の実描画が、裏画面へ、覚えた値のとおりに描いている（結果を書く直前に、その値でもう1度描いた絵と、残っていた裏画面が、1画素も
              違わない。それが、速い経路では2回前まで、--realtime では道具の値の回数前までの更新のもの）。
              上の2つは、描き直した後の絵を見るので、周期の中で描いていない回を、通す。ここで拾う
  car_paint   期待する車の色（道具が、定義データの車の paint を自分で読む）が、車の画素の中で、いちばん多く、下限以上
3Dの場面が見せている車とコース（結果の scene_stats の car と track）が、世界が使ったもの（リプレイで終わる回は、再生しているもの）と同じ（確かめの名は scene_ids）。
三角形の数（確かめの名は triangles）：その回の実描画の中で、いちばん多く描いた三角形の数（結果の scene_stats の triangles_max）が、上限以下。
下限、上限、余裕は tools/budgets.json（無ければ2。reason=no_scene_budgets）。
最後の1行の audio= は、エンジン/スキール:鳴り始め/走行音/縁石/変速/接触 の数。replay= は、録った回分の数/再生位置/再生の音を渡した更新の数（リプレイで
終わらなければ none）。
最後の1行には、3Dの絵の値（sky、track、car、paints、ink、stale、stale_ticks、digest）、処理時間の要約（update_ms と render_ms は「平均/95%点/最大」。
cycles_over_tick は、実描画のある周期が、1 tickの長さを超えた回数）、場面の数（描いた三角形の数と、その最大、場面を組む時間、メッシュを
作る時間、直近に作った車1台の時間、起動にかかった時間）も出す。処理時間は、判定に使わない（線の判定は、ブラウザ版の煙テスト）。
"""
import argparse
import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import audio_reference
import data_reference
import fingerprint
import flow_scenarios
import input_reference
import scene_reference
import scripted
from _common import APP, FAIL, INCOMPLETE, OK, OUT, ROOT, child_env, finish, load_budgets, run, show_tail

from cp_app import data_files, storage_file, storage_select  # noqa: E402 - cp_app への道は、input_reference が足す。pyxel を読み込まないモジュールだけ
from cp_core import camera, datadefs, profile, storage  # noqa: E402
from cp_core.options import StartSpec  # noqa: E402

DEFAULT_TICKS = 120  # 回すtick数の既定
SCRIPT_FILE = "script.json"  # 名指しした筋書きの台本を書く、置き場の中のファイルの名
NOT_YET = ()  # 後の区切りで足す確かめ。いまは、無い（scene3d と mirror は、段0 区切り10で足した）


def save_file_name(namespace: str, key: str) -> str:
    """保存のファイルの名。"""
    return f"{namespace}{storage.NAMESPACE_SEPARATOR}{key}{storage_file.SUFFIX}"


def open_save_file(save_dir: Path, name: str) -> tuple:
    """保存のファイルを、道具が自分で読んで、封筒を開ける。返すのは (形式バージョン, 本体, 読めないときの文)。読めたら、文は空。"""
    try:
        blob = (save_dir / name).read_bytes()
    except OSError as exc:
        return None, b"", f"保存のファイル（{name}）が読めない：{type(exc).__name__}"
    try:
        version, payload = storage.unwrap(blob)
    except storage.CorruptError as exc:
        return None, b"", f"保存のファイル（{name}）の封筒が読めない：{exc}"
    return version, payload, ""


def read_round_trip(save_dir: Path) -> tuple:
    """保存の往復が残したファイルを、道具が自分で読む。返すのは (合っているか, 合わないときの文)。

    見るのは、名前空間 selfcheck の、全部の鍵（設定と操作設定）のファイル。封筒を開けて、形式バージョンと本体を、往復の見本と比べる。
    """
    for key, sample in profile.SELFCHECK_SAMPLES:
        name = save_file_name(profile.SELFCHECK_NAMESPACE, key.name)
        version, payload, unread = open_save_file(save_dir, name)
        if unread:
            return False, f"保存の往復が残すはずのものを、読めない。{unread}"
        if (version, payload) != (key.version, profile.encode(sample)):
            return False, f"保存の往復のファイル（{name}）が、往復の見本と違う（形式バージョン {version}、本体 {payload[:120]!r}）"
    return True, ""


def namespace_files(save_dir: Path, namespace: str) -> list:
    """置き場にある、名前空間 namespace のファイルの名（整列した順）。"""
    prefix = namespace + storage.NAMESPACE_SEPARATOR
    try:
        return sorted(path.name for path in save_dir.iterdir() if path.name.startswith(prefix))
    except OSError:
        return []


def check_kept_saves(save_dir: Path, pack, want: dict) -> tuple:
    """ふつうの保存の名前空間に、あるはずの鍵と値だけがあるか。返すのは (合っているか, 合わないときの文)。

    pack は、重ねた試験用データの名（無ければ None）。want は {鍵: (形式バージョン, 本体のJSONを読んだ値)}（flow_scenarios.py の saved と同じ形。空なら、0件のはず）。
    """
    namespace = storage.DEFAULT_NAMESPACE if pack is None else datadefs.PACK_NAMESPACE_PREFIX + pack
    in_main = namespace_files(save_dir, storage.DEFAULT_NAMESPACE)
    if pack is not None and in_main:
        return False, f"試験用データを重ねた回なのに、ふだんの保存（名前空間 {storage.DEFAULT_NAMESPACE}）のファイルができている：{in_main}"
    seen, names = namespace_files(save_dir, namespace), {save_file_name(namespace, key): value for key, value in want.items()}
    if seen != sorted(names):
        return False, f"ふつうの保存（名前空間 {namespace}）のファイルが {seen}（{sorted(names)} のはず。書くのは、選択の画面で決定した値か、操作設定を閉じた時の値が、読んだ値と違うときだけ）"
    for name, (version, value) in names.items():
        got_version, payload, unread = open_save_file(save_dir, name)
        # 本体は、JSONの文にして比べる（true と 1、3 と 3.0 を、同じに見ない）。
        if unread or (got_version, payload.decode("utf-8", "replace")) != (version, json.dumps(value, sort_keys=True, separators=(",", ":"))):
            return False, unread or f"ふつうの保存のファイル（{name}）が、形式バージョン {got_version}、本体 {payload!r}（{version} と {value} のはず）"
    return True, ""


def named_scenario(name: str) -> tuple:
    """--scenario の名の筋書き。返すのは (指紋の筋書き, 画面を進める筋書き)。当たらない側は None（どちらの表にも無ければ、両方 None）。"""
    return fingerprint.scenario_named(name), flow_scenarios.scenario_named(name)


def scenario_names() -> str:
    return ", ".join(entry.name for entry in (*fingerprint.SCENARIOS, *flow_scenarios.SCENARIOS))


def audio_words(audio) -> str:
    """最後の1行に出す、鳴らした音の数。読めなければ None。"""
    try:
        return f"audio={audio['engine']}/{audio['skid']}:{audio['skid_starts']}/{audio['rough']}/{audio['kerb']}/{audio['effects']['shift']}/{audio['effects']['contact']}"
    except (KeyError, TypeError):
        return "audio=None"


def replay_words(data: dict) -> str:
    """最後の1行に出す、開いているリプレイの、録った回分の数/再生位置/再生の音を渡した更新の数。リプレイで終わっていなければ none。"""
    shown = data.get("replay")
    return f"replay={shown.get('count')}/{shown.get('pos')}/{data.get('replay_ticks')}" if isinstance(shown, dict) else "replay=none"


@dataclass(frozen=True)
class End:
    """回の終わりの、画面の状態の値（結果の、アプリの world_report() の分）の期待。リプレイで終わる回では、世界の値が、どれも None（結果では null のはず）。"""

    screen: str  # 終わりの画面
    held_ticks: int  # 世界を進めなかった、更新の数
    sim_ticks: int | None  # 世界のtick
    recoveries: int | None  # コース中央へ戻した回数
    sim: dict | None  # 世界の要約の、参照
    start: StartSpec | None  # 世界が使っているはずの、車、コース、走らせ方
    replay: dict | None = None  # 開いているリプレイの要約の、参照。リプレイで終わらない回は None
    replay_numbers: dict = field(default_factory=dict)  # そのうち、道具の側が、数でも持つ値 {結果の replay の鍵: 値}
    replay_ticks: int = 0  # 再生の音の値を、鳴らす側へ渡した更新の数


def end_checks(data: dict, want: End) -> dict:
    """回の終わりの、画面の状態の値の確かめ。返すのは {確かめの名: (合っているか, 合わないときの文)}。data は、アプリの結果。

    None を期待する値は、結果に、その鍵があって、null であること（鍵が無い結果を、合格にしない）。真と1、1と1.0 は、同じに見ない（JSONの文にして比べる）。
    """
    def same(name: str, value) -> bool:
        return name in data and json.dumps(data[name], sort_keys=True) == json.dumps(value, sort_keys=True)

    sim = data.get("sim") if isinstance(data.get("sim"), dict) else {}
    shown = data.get("replay") if isinstance(data.get("replay"), dict) else {}
    differing = [name for name in sorted(set(shown) | set(want.replay or {})) if name not in shown or json.dumps(shown[name]) != json.dumps((want.replay or {}).get(name))]
    off = [name for name, value in want.replay_numbers.items() if shown.get(name) != value]  # 道具の側の数と違う項目（車の値を合わせた後は、ここだけが違うことがある）
    start_problem = input_reference.start_problem(data, want.start) if want.start is not None else "" if same("start", None) else (
        f"世界の無い画面で終わったのに、世界が使った車、コース、走らせ方がある（{data.get('start')!r}。null のはず）"
    )
    return {
        # 画面の状態。筋書きの無い回の終わりは、いつも走行。世界は、走行の前の更新のほかは、毎回進む（画面を進める筋書きは、ポーズの間も止まり、始め直しもする）。
        "screen": (same("screen", want.screen), f"終わりの画面が {data.get('screen')!r}（{want.screen!r} のはず）"),
        "held_ticks": (same("held_ticks", want.held_ticks), f"世界を進めなかった更新の数が {data.get('held_ticks')!r}（{want.held_ticks} のはず）"),
        "sim_tick": (
            sim.get("tick") == want.sim_ticks,
            f"世界のtickが {sim.get('tick')}（{want.sim_ticks} のはず。世界を進めない {want.held_ticks} 回のほかは、更新1回が1 tick。始め直すと、0から）",
        ),
        "recoveries": (same("recoveries", want.recoveries), f"コース中央へ戻した回数が {data.get('recoveries')!r}（{want.recoveries} のはず）"),
        # 3Dの場面の車とコースが、映している物（世界か、開いているリプレイ）と同じ。
        "scene_ids": scene_reference.check_scene_ids(data, "start" if want.replay is None else "replay"),
        "sim": (
            same("sim", want.sim),
            f"世界の要約が {data.get('sim')}（参照は {want.sim}。入力フレームが、順のまま世界へ届いていないか、アプリの世界が、別の車かコースで回っている）",
        ),
        # アプリの世界が実際に使った、車とコースの id と、走らせ方。期待する値と違えば、参照と、アプリの世界が、別のデータか、別の走らせ方で回っている。
        "sim_ids": (not start_problem, start_problem),
        # 開いているリプレイ。録った物、再生位置、操作の結果。道具の側に書いた数でも見る（参照も、同じ録る係と再生を使うため）。
        "replay": (
            same("replay", want.replay) and not off,
            f"開いているリプレイの要約が {data.get('replay')!r}（参照は {want.replay}、道具の側の数は {want.replay_numbers}。違う項目は、参照とは {differing}、数とは {off}）",
        ),
        "replay_ticks": (
            same("replay_ticks", want.replay_ticks),
            f"再生の音の値を、鳴らす側へ渡した更新の数が {data.get('replay_ticks')!r}（{want.replay_ticks} のはず。等速で1 tick進んだ再生の更新だけ）",
        ),
    }


def scene_checks_of(data: dict, budgets: dict, car_id: str, driver: str, pack=None, view: str = camera.CHASE) -> dict:
    """3Dの絵の判定。返すのは {確かめの名: (合っているか, 合わないときの文)}。並びは scene_reference.SCENE_CHECKS の順。

    view は、期待する視点（画面を進める筋書きのほかは、いつも後方追従）。data は、アプリの結果。budgets は、道具の値（下限と余裕がそろっていること）。car_id は、期待する車。
    driver は、回した経路（"flip" か "run"）。残っていた裏画面が、何回前の更新のものまでよいかが、違う。pack は、重ねた試験用データの名（無ければ None）。
    """
    want_palette, why = scene_reference.expected_palette(pack=pack)
    paints, _ = scene_reference.expected_paints(pack=pack)  # 読めなければ None。確かめ car_paint が、合格にしない
    checks = scene_reference.scene_checks(
        data, view, budgets, want_palette, f"（読めなかった：{why}）" if why else "", car=(car_id, paints),
        stale_max=scene_reference.FAST_STALE_TICKS if driver == "flip" else budgets[scene_reference.BUDGET_STALE],
    )
    return {name: (ok, message) for name, ok, message in checks}


def main() -> int:
    ap = argparse.ArgumentParser(description="デスクトップ版を画面なしで回す")
    ap.add_argument("--scenario", default=None, metavar="NAME", help=f"名指しした筋書きを回す（{scenario_names()}）")
    ap.add_argument("--ticks", type=int, default=None, help=f"回すtick数。既定は {DEFAULT_TICKS}")
    ap.add_argument("--realtime", action="store_true", help="pyxel.run で実時間で回す（本番と同じ経路）")
    choice = ap.add_mutually_exclusive_group()
    choice.add_argument("--script", default=None, metavar="FILE", help="渡す台本（JSON）。既定は、速い経路だけ tools/input_script_world.json")
    choice.add_argument("--no-script", action="store_true", help="台本を渡さない（入力アダプタから読む）")
    ap.add_argument("--car", default=None, metavar="ID", help="回す車の id。既定は、道具の既定")
    ap.add_argument("--track", default=None, metavar="ID", help="回すコースの id。既定は、道具の既定")
    ap.add_argument("--app-default", action="store_true", help="開始の指定を渡さない（タイトルから、決定を2度押して、アプリの既定の走行へ進める）")
    ap.add_argument("--pack", default=None, metavar="NAME", help="試験用データ（testpacks/NAME/）を重ねて回す。指紋は照らさない")
    ap.add_argument("--timeout", type=float, default=None, help="秒。既定は tick数から決める")
    args = ap.parse_args()
    if args.app_default and (args.car is not None or args.track is not None):
        ap.error("--app-default passes no start: it cannot be used with --car or --track")
    if args.app_default and (args.script is not None or args.no_script):
        ap.error("--app-default plays its own script (from the title to the race): it cannot be used with --script or --no-script")
    if "" in (args.car, args.track):
        ap.error("--car and --track need an id")
    # 名指しした筋書き。台本、tick数、開始の指定は、筋書きから引く。手で渡す値と混ぜない（どちらで回ったかが、分からなくなる）。
    # named は、指紋の筋書き。flow は、画面を進める筋書き（どちらかだけ）。
    named = flow = script_value = script = None
    if args.scenario is not None:
        by_hand = {
            "--ticks": args.ticks is not None, "--script": args.script is not None, "--no-script": args.no_script, "--car": args.car is not None,
            "--track": args.track is not None, "--app-default": args.app_default, "--realtime": args.realtime,
        }
        if any(by_hand.values()):
            ap.error(f"--scenario decides what to run: it cannot be used with {', '.join(flag for flag, given in by_hand.items() if given)}")
        named, flow = named_scenario(args.scenario)
        if named is None and flow is None:
            print(f"  run: 筋書き {args.scenario!r} が無い（ある名：{scenario_names()}）")
            return finish("run", INCOMPLETE, f"scenario_wanted={args.scenario} reason=no_such_scenario")
        try:
            script_value, script = fingerprint.script_of(named) if flow is None else input_reference.load_script(flow.script)
            args.ticks = named.ticks if flow is None else script.total_ticks
        except ValueError as exc:
            print(f"  run: 筋書き {args.scenario} の台本が作れない：{exc}")
            return finish("run", INCOMPLETE, f"scenario_wanted={args.scenario} reason={scripted.reason_of(exc)}")
    elif args.ticks is None:
        args.ticks = DEFAULT_TICKS
    # 期待する、車、コース、走らせ方。タイトルから始める回（--app-default と、画面を進める筋書き）のほかは、これを、開始の指定としてアプリへ渡す。
    from_title = args.app_default or flow is not None
    if named is not None or flow is not None:
        start = (named or flow).start
    elif args.app_default:
        start = input_reference.app_start()
    else:
        start = input_reference.tool_start(args.car or input_reference.CAR_ID, args.track or input_reference.TRACK_ID)
    # 世界を進めないはずの、更新の数。タイトルから始める回は、台本が走行へ進めるまでの数（道具の側に、数で持つ）。
    held_ticks = flow.held_ticks if flow is not None else input_reference.MENU_TICKS if args.app_default else 0
    view = camera.CHASE if flow is None else flow.scene_view  # 終わりの3Dの絵の、期待する視点
    driver = "run" if args.realtime else "flip"
    if flow is not None:
        script_path = flow.script
    elif named is not None:
        script_path = None if script is None else OUT / "run" / SCRIPT_FILE  # 置き場を作り直した後に、書く
    elif args.app_default:
        script_path = input_reference.MENU_SCRIPT
    elif args.no_script:
        script_path = None
    elif args.script is not None:
        script_path = Path(args.script).resolve()  # アプリには絶対パスで渡す（pyxel.init が作業ディレクトリを変える）
    else:
        script_path = None if args.realtime else input_reference.WORLD_SCRIPT
    want_source = "adapter" if script_path is None else "script"
    head = f"driver={driver} input={want_source} ticks_wanted={args.ticks}"
    if args.pack is not None:
        head += f" pack_wanted={args.pack}"
    budgets = load_budgets()
    tolerance = budgets["run_renders_tolerance"]
    # 実描画が0回でも幅の中に入ってしまう短さでは、判定にならない。
    min_ticks = 2 * (tolerance + 1)
    if args.ticks < min_ticks:
        return finish("run", INCOMPLETE, f"{head} reason=too_few_ticks min={min_ticks}")
    # 3Dの絵の判定に要る、下限と余裕（道具の値）。無ければ、判定できない（黙って、外さない）。
    missing_budgets = scene_reference.missing_budgets(budgets)
    if missing_budgets:
        print(f"  run: 3Dの絵の判定の下限と余裕が、道具の値（tools/budgets.json）に無い：{missing_budgets}")
        return finish("run", INCOMPLETE, f"{head} reason=no_scene_budgets")
    if named is None and flow is None and script_path is not None:
        try:
            script_value, script = input_reference.load_script(script_path)
        except ValueError as exc:
            print(f"  run: 台本が読めない：{exc}")
            return finish("run", INCOMPLETE, f"{head} reason=script_unreadable")
        # 台本の終わりまで回さないと、台本の後ろの入力が世界へ届いたことを見られない。
        if args.ticks < script.total_ticks:
            return finish("run", INCOMPLETE, f"{head} reason=ticks_shorter_than_script script_ticks={script.total_ticks}")
    snapshot = None
    if args.pack is not None:
        # 試験用データを重ねて回す。名に当たる置き場が無い、置き場にファイルが1つも無い、名の字が違う、は回り切れない
        # （アプリは、起動時に ValueError にする。道具は、同じ所を先に見て、2にする）。指紋は照らさない。
        why = data_reference.pack_or_reason(args.pack)
        if why:
            print(f"  run: 試験用データ（{args.pack}）が使えない：{why}")
            return finish("run", INCOMPLETE, f"{head} reason=no_such_pack")
    else:
        # 指紋の写し。無いか、読めなければ、回り切れない（黙って作らない。取り直す口は tools/fingerprint.py --update）。
        snapshot = fingerprint.read_fingerprint_snapshot(ROOT)
        if snapshot is None:
            print(f"  run: 指紋の写し（{fingerprint.FINGERPRINT_SNAPSHOT}）が無いか、読めない")
            return finish("run", INCOMPLETE, f"{head} reason=no_fingerprint_snapshot")
        if named is not None and fingerprint.recorded_summary(snapshot, named) is None:
            # 名指しした筋書きが、写しに無い。指紋の確かめを、黙って外さない。
            print(f"  run: 筋書き {named.name} が、指紋の写し（{fingerprint.FINGERPRINT_SNAPSHOT}）に無い")
            return finish("run", INCOMPLETE, f"{head} reason=scenario_not_in_snapshot")
    # 名指しした筋書きか、同じ筋書き（台本の有無と中身、回すtick数、車、コース、走らせ方が同じもの）。無ければ、指紋の確かめを外す
    # （台本を作れない筋書きは、同じ筋書きに数えない）。試験用データを重ねた回は、指紋を照らさないが、筋書きの走行の下限は見る。
    # 画面を進める筋書きも、指紋を照らさず、下限だけを見る。
    scenario = (named or flow) if args.scenario is not None else fingerprint.scenario_for(script_value, args.ticks, start)
    compare_fingerprint = scenario is not None and flow is None and snapshot is not None
    # 実時間で回す分（tick数÷60秒）の3倍に、起動の分を足す。
    timeout = args.timeout if args.timeout is not None else 30 + args.ticks / 20

    work = OUT / "run"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    result_path, save_dir = work / "result.json", work / "saves"
    # 保存のファイルの置き場は、絶対パスで渡す。置き場は、アプリが最初の書き込みで作る。
    env = child_env(CP_SMOKE=result_path, CP_SMOKE_TICKS=args.ticks, CP_SMOKE_DRIVER=driver, **{storage_select.SAVE_DIR_ENV: save_dir})
    if named is not None and script_path is not None:
        script_path.write_text(json.dumps(script_value), encoding="utf-8")
    if script_path is not None:
        env["CP_SMOKE_SCRIPT"] = str(script_path)
    if not from_title:
        env["CP_SMOKE_START"] = json.dumps(start.as_value())
    if args.pack is not None:
        env[data_files.PACK_ENV] = args.pack  # 重ねる試験用データの名
    code, out, err = run([sys.executable, APP / "main.py"], timeout=timeout, env=env, cwd=work)
    if code is None:
        show_tail(out, err)
        return finish("run", INCOMPLETE, f"{head} reason=timeout timeout_s={timeout:g}")
    if code != 0:
        show_tail(out, err)
        return finish("run", FAIL, f"{head} reason=app_exit_code app_exit={code}")
    if not result_path.exists():
        show_tail(out, err)
        return finish("run", INCOMPLETE, f"{head} reason=no_result_file app_exit=0")
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return finish("run", FAIL, f"{head} reason=result_unreadable")

    want_renders = args.ticks // 2
    want_reads = 0 if script is not None else args.ticks
    try:
        # 参照。台本なしなら、何も押していない入力。世界は、アプリと同じ読み方で読んだ定義データ（--pack の回は、同じ試験用データを
        # 重ねたもの）と、同じ車、コース、走らせ方から作る。走行の前の更新の分は、流さない。画面を進める筋書きは、筋書きが持つ進み方のとおりに。
        # 音の要求も、同じ世界（と、リプレイの再生）から数える（listener）。
        listener = audio_reference.Listener(args.pack, 0 if flow is None else flow.samples)
        if flow is None:
            want_sim = input_reference.sim_summary(script, args.ticks, 0, args.pack, start, held_ticks, listener)
            last_run, end = want_sim, End("race", held_ticks, args.ticks - held_ticks, 0, want_sim, start)
        else:
            want_sim, last_run, want_replay = flow_scenarios.reference(flow, script, args.pack, listener)
            # 終わりの世界が使っているはずの値。途中で操作設定を差し替えることがある（保存にも、音量にも、替えた値が残る）。リプレイで終わるなら、世界は無い。
            end = End(
                flow.screen, held_ticks, flow.sim_ticks, flow.recoveries, want_sim, None if want_sim is None else flow.end_start, want_replay,
                {} if want_replay is None else {"count": flow.replay_count, "pos": flow.replay_pos}, flow.replay_ticks,
            )
    except ValueError as exc:
        print(f"  run: 参照の世界を作れない（定義データが読めない、など）：{exc}")
        return finish("run", INCOMPLETE, f"{head} reason=no_reference")
    ends = end_checks(data, end)
    sfx_volume = input_reference.APP_SFX_VOLUME if flow is None else flow.sfx_volume
    seen_sim = data.get("sim") if isinstance(data.get("sim"), dict) else {}
    checks = {  # 名前: (合っているか, 合わないときの文)
        "app_exit": (True, ""),  # ここまで来たら、終了コードは0で、結果ファイルは読めている
        "result_file": (True, ""),
        "ticks": (data.get("ticks") == args.ticks, f"回したtickが {data.get('ticks')}（{args.ticks} のはず）"),
        **{name: ends[name] for name in ("screen", "held_ticks", "sim_tick", "recoveries")},  # 終わりの、画面の状態（end_checks()）
        # 画面を進める筋書きの、変速の回数（リプレイで終わるなら None）。参照（下の sim）も同じ世界の式で作るので、道具の側に書いた数でも見る。
        **({} if flow is None else {"shifts": (seen_sim.get("shifts") == flow.shifts, f"変速の回数が {seen_sim.get('shifts')}（{flow.shifts} のはず）")}),
        "renders": (
            isinstance(data.get("renders"), int) and abs(data["renders"] - want_renders) <= tolerance,
            f"実描画が {data.get('renders')} 回（{want_renders} 回の前後 {tolerance} 回のはず。毎秒30回）",
        ),
        # 3Dの絵の判定（名と順は scene_reference.SCENE_CHECKS）。判定の関数は、道具 tour、web-smoke と同じ。
        # パレットは、道具が、定義データのファイルを自分で読んで照らす（--pack の回は、同じ試験用データを重ねて読む）。
        **scene_checks_of(data, budgets, start.car, driver, args.pack, view),
        "scene_ids": ends["scene_ids"],
        "triangles": scene_reference.check_triangles(data, budgets),
        "screen_diff": (data.get("screen_diff") == 0, f"画面が裏画面と違う（違う画素が {data.get('screen_diff')}）"),
        "driver": (data.get("driver") == driver, f"回した経路が {data.get('driver')!r}（{driver!r} のはず）"),
        "input_source": (
            data.get("input_source") == want_source,
            f"入力の出どころが {data.get('input_source')!r}（{want_source!r} のはず）",
        ),
        "adapter_reads": (
            data.get("adapter_reads") == want_reads,
            f"入力アダプタを呼んだ回数が {data.get('adapter_reads')}（{want_reads} のはず。入力アダプタから読むなら、1 tickに1度）",
        ),
        "direct_reads": (
            data.get("direct_reads") == want_reads,
            f"直読みを呼んだ回数が {data.get('direct_reads')}（{want_reads} のはず。入力アダプタから読むなら1 tickに1度、台本なら呼ばない）",
        ),
        **{name: ends[name] for name in ("sim", "sim_ids", "replay", "replay_ticks")},
        "audio": (
            data.get("audio") == listener.report(),
            f"鳴らした音の数が {data.get('audio')}（参照は {listener.report()}。音の要求が、鳴らす側へ届いていないか、世界も再生も進めない更新で鳴らしている）",
        ),
        "sfx_volume": (
            type(data.get("sfx_volume")) is int and data["sfx_volume"] == sfx_volume,
            f"鳴らす側が使っている音量が {data.get('sfx_volume')!r}（{sfx_volume} のはず。設定か、画面で替えた値が、鳴らす側へ届いていない）",
        ),
    }
    if compare_fingerprint:
        # 指紋。参照（上の sim）は、いまのコードで計算し直した値。こちらは、保存してある指紋の写し。世界の式が変わると、こちらだけが落ちる。
        recorded = fingerprint.recorded_summary(snapshot, scenario)
        checks["fingerprint"] = (
            recorded is not None and data.get("sim") == recorded,
            f"世界の要約が {data.get('sim')}（指紋の写しの筋書き {scenario.name} は {recorded}。"
            "意図した変更なら、単独のコミットで python3 tools/fingerprint.py --update）",
        )
    if scenario is not None and scenario.floors:
        # 走行の下限。アプリを通した回でも、走行が成り立っていること（指紋を照らさない回でも、筋書きが同じなら見る）。リプレイで終わる回は、アプリの結果に世界が
        # 無いので、最後に走った世界の、参照の要約で見る。
        below = fingerprint.floor_problems(scenario, last_run if end.sim is None else data.get("sim"))
        checks["floor"] = (not below, "。".join(below))
    # 保存の往復。アプリの申告（通ったか、保存先の名）と、道具が自分で読んだファイル。
    saved = data.get("storage") if isinstance(data.get("storage"), dict) else {}
    checks["save"] = (
        saved.get("ok") is True and saved.get("backend") == storage_select.BACKEND_FILE,
        f"保存の往復が通っていない（保存先 {saved.get('backend')!r}、通ったか {saved.get('ok')!r}、理由 {saved.get('detail')!r}。"
        f"保存先は {storage_select.BACKEND_FILE!r} のはず）",
    )
    checks["save_file"] = read_round_trip(save_dir)
    checks["save_main"] = check_kept_saves(save_dir, args.pack, {} if flow is None else flow.saved)
    # 定義データ。アプリの申告（表ごとの件数、警告、重ねた名、保存の名前空間）を、道具が自分で数えた件数と、渡した名と照らす。
    want_tables, why = data_reference.expected_tables(args.pack)
    for name, ok, message in data_reference.data_checks(data, want_tables, args.pack, f"（数えられなかった：{why}）" if why else ""):
        checks[name] = (ok, message)
    loaded = data.get("data") if isinstance(data.get("data"), dict) else {}
    failed = [name for name, (ok, _) in checks.items() if not ok]
    for name in failed:
        print(f"  run: {checks[name][1]}")
    summary = (
        f"driver={driver} input={data.get('input_source')} ticks={data.get('ticks')} renders={data.get('renders')} "
        f"{scene_reference.scene_words(data)} screen_diff={data.get('screen_diff')} wall_s={data.get('wall_s')} "
        f"{scene_reference.perf_words(data)} {scene_reference.stats_words(data)} {audio_words(data.get('audio'))} {replay_words(data)} "
        f"scenario={args.scenario or 'none'} start={'chosen' if flow is not None else 'app_default' if args.app_default else 'given'}:{start.car}/{start.track} "
        f"pack={'none' if loaded.get('pack') is None else loaded.get('pack')} namespace={loaded.get('namespace')} "
        f"save={saved.get('backend')} checks={len(checks)} problems={len(failed)}"
    )
    if failed:
        summary += " failed=" + ",".join(failed)
    if not compare_fingerprint:
        summary += " fingerprint=skipped"
    summary += f" not_yet={len(NOT_YET)}" + (f"({','.join(NOT_YET)})" if NOT_YET else "")
    return finish("run", FAIL if failed else OK, summary)


if __name__ == "__main__":
    sys.exit(main())
