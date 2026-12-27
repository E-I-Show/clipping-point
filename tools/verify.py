"""検証の道具を決まった順に、1本ずつ回して、表を1つ出す。分野ごとの組の表は、ここの AREAS だけに持つ。

  python3 tools/verify.py --all [--selftest]                 全体の検証（check → test → selftest-break --plant-only → fingerprint
                                                             → screen-check → run → run --app-default → run --realtime
                                                             → run --pack extreme → run --scenario（drive_900、akane_2400、wall_780、
                                                             flow_drive、flow_replay、flow_menu）→ drive → audio → tour → export
                                                             → web-smoke）
  python3 tools/verify.py --touched [--base REV] [--selftest] 変更したファイルから触れた分野を引いて回す
  python3 tools/verify.py --steps 名,名                      名を挙げた手順だけを、全体の検証の順に回す（名は STEPS の鍵。知らない名は2）
  python3 tools/verify.py --list                             分野ごとの組の表を出す

道具は並列に回さない（out/ と dist/ を取り合う）。1つ落ちても最後まで回し、落ちたものがあれば失敗にする。
回らなかった手順（道具が無い、時間切れ、起動できない）は失敗に数える。--selftest を付けると、最後に selftest-break も回す。
--touched の変更したファイルは、`git diff --name-only --no-renames <基点>` と、gitの管理に入っていない新しいファイル。
基点の既定は、題が「段N 区切りM：」で始まり「（途中）」を含まない、直近のコミット（根の CLAUDE.md の「gitの決まり」の題の形）。
区切りの途中のコミットに入った変更も、触れた分野に数えるため。見つからなければ2にする（HEAD には戻さない）。
触れた分野は申告ではなく、ファイルから引く。どの分野にも当たらないファイルは「全部」として扱う。
分野「検証の道具と検査の決まり」に触れたときは、--selftest を付けなくても selftest-break を回す。
終了コード：0＝計画した手順が全部0で終わった、1＝落ちた手順・回らなかった手順がある、
2＝何も回していない（変更したファイルが無い、gitが読めない、基点が見つからない、引数が無い、知らない手順の名）。
--steps は、道具を直している途中や、壊す件（tools/selftest_break.py）で使う。区切りの検証には使わない（回さない手順がある）。
出荷するコードとテストの全ファイルが、どれかの分野に当たることは、tools/check.py の areas の節が見張る（分野の見張り）。
分野の行は、その分野の最初のファイルを作る区切りで足す（足さないと check が落ちる）。
組の中身は docs/plan.md の「検証の組」の表を元にする。違えた所は、AREAS の行の注に書く。
"""
import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import rules_guard
from _common import APP, FAIL, INCOMPLETE, OK, OUT, ROOT, TESTS, TOOLS, finish, load_budgets, run, tail

PY = sys.executable
ALL = "ALL"  # テストの絞りでは「全部」、足す手順では「全体の検証」
# 割り切り：どの分野に触れても全体を回す。全体の検証は、絞り始める目安（tools/budgets.json の verify_full_limit_s）を段1で超えたが、触れる区切りの
# ほとんどが土台（定義データ、アプリの本体、世界）に当たり、絞っても全部を回すことになるので、切り替えていない。段の仕上げごとに見直す（docs/plan.md の「検証の組」）。
FOCUS_ENABLED = False
STEP_TIMEOUT_S = 14400  # 手順1つの時間切れ（秒）。いちばん長い手順（selftest-break の全件）で約2時間（段1の終わりの1,057件。機械が遅い時）。その2倍に置く
SUMMARY_MAX = 400  # 表に出す、道具の最後の1行の長さの上限
# 手順の名前と、回すコマンド。並びは、全体の検証で回す順。
STEPS = {
    "check": [PY, TOOLS / "check.py"],
    "test": [PY, TOOLS / "test.py"],
    # 壊す件の、壊す所が当たるかだけを、全部の件について見る（道具は回さない。数秒）。コードを直して古くなった件を、全件を回す前に見つける。
    "selftest-plants": [PY, TOOLS / "selftest_break.py", "--plant-only"],
    "fingerprint": [PY, TOOLS / "fingerprint.py"],  # 指紋と、保存する項目の一覧と、録ったリプレイを、ふるまいの写しと照らす
    "screen-check": [PY, TOOLS / "screen_check.py"],
    "run": [PY, TOOLS / "run.py"],
    # 開始の指定を渡さずに回す。タイトルから、決定を2度押して、選択、走行へ進み、アプリの既定の車、コース、走らせ方で走る。下の run-flow-… のほかの手順は、
    # どれも、道具の走らせ方を渡して、走行から始める。tick数は、既定の120。
    "run-default": [PY, TOOLS / "run.py", "--app-default"],
    "run-realtime": [PY, TOOLS / "run.py", "--realtime"],
    # 試験用データ（testpacks/extreme/）を重ねて、足した車とコースで回す。重ねる口、保存の名前空間の切り替え、渡した車とコースの id で世界が
    # 作られることを、毎回通す（道具の既定の車の id は、アプリの定数と同じ値なので、渡した車の id を捨てても、run と run-realtime では見えない）。
    # 巡回（tour）は、重ねて回さない：巡回の絵は、見本データで作るので、重ねても何も変わらず、落ちようが無い。試験用データの車名が、選択の画面に収まることは、
    # tests/test_screens.py が、実物の試験用データで見る。
    "run-pack": [PY, TOOLS / "run.py", "--pack", "extreme", "--car", "wide_test_car", "--track", "wide_test_loop"],
    # 指紋の筋書き（tools/fingerprint.py）のうち、車が走るものを、アプリに通す。画面なしの速い経路。変速、芝、壁、後退のギアが、画面の値に
    # なる道と、車とコースの違う回（run-akane。シロガネ、アカネ・ショート）を、毎回通す。指紋の写しと、筋書きの走行の下限を照らす。台本、tick数、
    # 車、コースは、道具 run が、筋書きから引く。1周の筋書き（lap_2700）は、fingerprint だけで回す。下の手順 drive（運転役の周回）とは、別の手順。
    "run-drive": [PY, TOOLS / "run.py", "--scenario", "drive_900"],
    "run-akane": [PY, TOOLS / "run.py", "--scenario", "akane_2400"],
    "run-wall": [PY, TOOLS / "run.py", "--scenario", "wall_780"],
    # 画面を進める筋書き（tools/flow_scenarios.py）。タイトルから、車、変速、アシストを選んで走り、ポーズ、中央へ戻す、リザルト、始め直しを通る。
    # 期待する値は、道具の側に、数で持つ。入力で画面を進める確かめは、巡回ではなく、ここで行う。run-flow-replay は、走った分を観返して、リプレイの画面のまま
    # 終わる、ただ1つの回（世界の無い画面の、3Dの絵と、再生の音を、アプリに通す）。
    "run-flow-drive": [PY, TOOLS / "run.py", "--scenario", "flow_drive"],
    "run-flow-replay": [PY, TOOLS / "run.py", "--scenario", "flow_replay"],
    "run-flow-menu": [PY, TOOLS / "run.py", "--scenario", "flow_menu"],
    # 運転役に、アカネ・ショートを周回させる（短い回。4車種 × アナログとデジタル × 発進の周と1周）。事故が無く、周回を数え、ラップが線の内。
    # 長い回（--long。計画の通過条件。約35秒）は、走りか周回か、コースのファイル（data/tracks/）に触れた区切りの最後に、手で回す。
    "drive": [PY, TOOLS / "drive.py"],
    # 音の回帰。決めた音の要求を、実時間で鳴らして録り、高さ、大きさ、無音、頭打ちを見る（録る約12.6秒は、縮められない）。どの音を、いつ要求するかは、
    # テスト（tests/test_audio_model.py）と、run の各手順（鳴らした数を、参照と照らす）で見る。
    "audio": [PY, TOOLS / "audio_check.py"],
    "tour": [PY, TOOLS / "tour.py"],
    "export": [PY, TOOLS / "export.py"],
    "web-smoke": [PY, TOOLS / "web_smoke.py"],
}
SELFTEST = "selftest-break"
SELFTEST_CMD = [PY, TOOLS / "selftest_break.py"]
ALWAYS = ("check", "test")  # どの組でも、頭に回す手順
NOT_YET = ("race-sim",)  # 後の区切りで足す手順。いまは回さない
# --touched の基点を選ぶときの、区切りのコミットの題の頭（根の CLAUDE.md の「gitの決まり」）。
STEP_COMMIT = re.compile(r"段\d+ 区切り\d+：")
MIDWAY_MARK = "（途中）"  # 区切りの途中のコミットの題にある印
BASE_LOG_MAX = 500  # 基点を探すときに、さかのぼるコミットの数


@dataclass(frozen=True)
class Area:
    """分野ごとの組。"""

    name: str  # 分野の名前
    paths: tuple  # 当たるファイルの形。規則ファイルの当て先と同じ書き方（** は階層をまたぐ）
    tests: str  # tools/test.py の -k に渡す式。ALL なら全部
    steps: object  # check と test に足す手順の名前の並び。ALL なら全体の検証
    selftest: bool = False  # selftest-break も回すか


# 分野ごとの組の表。ここ1か所にだけ持つ。
# 出荷するコードとテストのファイルは、1つずつ並べる（`**` でまとめない）。新しいファイルを足した区切りで
# check の areas の節が落ち、そのファイルの分野を決めさせるため。
AREAS = (
    Area(
        # 並びは、計画の表の順（車両 → コース → 操作補正と入力 → 描画 → カメラと画面の状態 → 画面（2D）→ ブラウザ連携 → …）。
        # 車両モデル（段0 区切り9）。車の値（clipping_point/data/cars.json）は、下の「メインループと世界の状態」に並べてある（全部を回す）。
        "車両",
        # 挙動の場面と、グラベルからの脱出のテスト（tests/test_vehicle_handling.py）は、段1の「車両モデル」で足した。
        # 車の項目の固定の写し（tests/reference_cars.py）は、参照値のテストが使う（下の「コース」にも並べてある）。
        # 場面を回す部品（tests/control_rig.py）は、円に乗せる運転を、ここの場面のテストと、下の「操作補正と入力」の場面のテストが使う。
        ("clipping_point/cp_core/vehicle.py", "tests/test_vehicle.py", "tests/test_vehicle_handling.py", "tests/reference_cars.py", "tests/control_rig.py"),
        # 計画の表のテストの絞りは「車両、世界、指紋、セッティングの順」。セッティングの順（setup）は、段1 区切り10で足した。
        # 操作補正の場面（control_scenes）を足した。車両の式を変えると、その合格の線も動く。
        "vehicle or sim or fingerprint or control_scenes or setup",
        # 計画の表は run、run-drive、run-wall、drive。計画の表に無い run-akane（ターボの車。段1 区切り4）を足した。
        # 既定の run（世界用の台本）では、車が、ほとんど動かない。アプリを通して、車が長く走るのは、run-drive、run-akane、run-wall の3つの回（画面を進める
        # 筋書き run-flow-drive も、短く走る。見るのは、画面を進める道なので、ここには足さない）。
        ("run", "run-drive", "run-akane", "run-wall", "drive"),
    ),
    Area(
        # コースの表、照会、壁の押し戻し、形の検査（段0 区切り9）。コースの形（clipping_point/data/tracks/ の下）は、
        # 下の「メインループと世界の状態」に並べてある（全部を回す）。
        # 理想ラインの読みと、目標速度、理想のラップ（cp_core/ideal_line.py。段1の「コースデータと照会」）も、ここ。車の項目の固定の写し
        # （tests/reference_cars.py）は、そのテストが使う。
        "コース",
        (
            "clipping_point/cp_core/track.py", "clipping_point/cp_core/ideal_line.py",
            "tests/test_track.py", "tests/test_ideal_line.py", "tests/reference_cars.py",
        ),
        # 計画の表のテストの絞りは「コース、世界、指紋、データ」。データは、読み込み検査（datadefs）と、ファイルを読む所（data_files）。
        "track or scenery or ideal_line or sim or fingerprint or datadefs or data_files",
        # 計画の表は run、run-drive、run-wall、tour、drive。run-akane を足した（上の「車両」と同じ理由。アカネ・ショートをアプリに通すのは、run-akane）。
        ("run", "run-drive", "run-akane", "run-wall", "tour", "drive"),
    ),
    Area(
        "操作補正と入力",
        (
            "clipping_point/cp_core/input_frame.py", "clipping_point/cp_core/input_script.py", "clipping_point/cp_core/controls.py",
            "clipping_point/cp_core/assist.py", "clipping_point/cp_core/options.py",
            "clipping_point/cp_app/input_pyxel.py", "clipping_point/cp_app/input_trace.py",
            "tests/test_input_frame.py", "tests/test_input_script.py", "tests/test_input_pyxel.py", "tests/test_input_trace.py",
            "tests/test_controls.py", "tests/test_control_scenes.py", "tests/control_rig.py", "tests/test_options.py",
        ),
        # 計画の表のテストの絞りは「操作補正、保存する項目、セッティングの順」。保存する項目（profile）は、段0 区切り7で足した。
        # 操作補正の式（controls）と、挙動の場面（control_scenes）は、段1 区切り3で、本体にした。アシスト（assist）の式のテストは、controls の中。
        # セッティングの順（setup）は、操作補正を通して測るので、ここでも回す（段1 区切り10で足した）。
        # 走らせ方と開始の指定（options）は、段1 区切り3で足した。
        "input_frame or input_script or input_pyxel or input_trace or controls or control_scenes or options or profile or setup",
        # 計画の表は run、run-drive、run-wall、drive、web-smoke。run-akane を足した（上の「車両」と同じ理由。操作補正の、舵の上限と、
        # 後退の出入りを、アプリを通して通すのは、run-drive、run-akane、run-wall の3つの回）。run-default は、アプリの既定の走らせ方を通す。
        # run-flow-drive は、アプリを通して MT で走る、ただ1つの回（段1 区切り7）。
        ("run", "run-default", "run-drive", "run-akane", "run-wall", "run-flow-drive", "drive", "web-smoke"),
    ),
    Area(
        # 計画の表の「セッティングの対応」（段1 区切り10）。段階から、車の値と、切る速さの倍率への対応（cp_core/setup.py）。段階の値（clipping_point/data/cars.json）は、
        # 下の「メインループと世界の状態」に並べてある（全部を回す）。
        "セッティングの対応",
        # 場面を回す部品（tests/control_rig.py）と、グラベルからの脱出（tests/test_vehicle_handling.py）は、上の2つに並べてある。どちらの絞りも、setup を含む。
        ("clipping_point/cp_core/setup.py", "tests/test_setup.py"),
        # 計画の表のテストの絞りは「セッティングの順、世界、指紋、走らせ方、データ」。標準の組が、いまの走りを動かさないことは、指紋が見る。
        "setup or sim or fingerprint or options or datadefs or data_files",
        # 計画の表は run、run-drive、run-wall、drive。上の「車両」と同じ理由で run-akane を足した。アプリの既定が、標準の組で走ることは、run-default。
        ("run", "run-default", "run-drive", "run-akane", "run-wall", "drive"),
    ),
    Area(
        # 計画の表の「レース進行」。いまは、周回判定とラップ（cp_core/race.py。段1の「コースデータと照会」）だけ。順位は、段3の「レース進行」の区切りで足す。
        "レース進行",
        ("clipping_point/cp_core/race.py", "tests/test_race.py"),
        # 計画の表のテストの絞りは「レース、世界、指紋」。race だけにすると、入力の跡のテスト（trace）にも当たるので、ファイルの名で絞る。
        "test_race or sim or fingerprint",
        # 計画の表は run、screen-check、race-sim。race-sim は段3で作る（いまは NOT_YET）。run-drive、run-akane、run-wall を足した（上の「車両」と同じ理由。
        # ラインと通過点を越えるのは、車が走る回だけ。1周を数え終わる筋書き lap_2700 は、テストの指紋が回す）。
        ("run", "run-drive", "run-akane", "run-wall", "screen-check", "race-sim"),
    ),
    Area(
        # 計画の表の「描画」（段0 区切り10）。色の役割（cp_core/palette.py）、メッシュ用の数値の型と面の向きの決まり（cp_core/mesh.py）、
        # 車の形と見た目の値（cp_core/car_shape.py）、景観物の形と置き場所の検査（cp_core/scenery.py）、Pyxelの3Dに触れる所（cp_app/render.py。3Dの場面、座標の変換、描く口、判定用の実描画）。
        # コースのメッシュ用の数値は、上の「コース」（cp_core/track.py）、カメラは、下の「カメラと画面の状態」。
        # パレットとカメラの値（clipping_point/data/ の下）は、下の「メインループと世界の状態」に並べてある（全部を回す）。
        "描画",
        (
            "clipping_point/cp_core/palette.py", "clipping_point/cp_core/mesh.py", "clipping_point/cp_core/car_shape.py",
            "clipping_point/cp_core/scenery.py", "clipping_point/cp_core/shown.py", "clipping_point/cp_app/render.py",
            "tests/test_palette.py", "tests/test_mesh.py", "tests/test_car_shape.py", "tests/test_scenery.py", "tests/test_render.py", "tests/test_shown.py",
        ),
        # 計画の表のテストの絞りは「画面」。画面（2D）の語に、ここのテスト（色の役割、面の向き、車の形、3Dの場面）と、
        # メッシュ用の数値とカメラ（どちらも、面の向きの決まりと、色の役割の名を使う）を足した。映すもの（shown。3Dの絵が読む値）と、リプレイの絵を、走行の絵と
        # 画素で比べるテスト（replay_picture）は、段2 区切り3で足した。
        "palette or mesh or car_shape or scenery or camera or render or shown or replay_picture or canvas or screens or ui_check or fixtures or tour or digits",
        # 計画の表は run、tour、web-smoke。run-flow-drive、run-flow-replay、run-flow-menu を足した（選んだ車へ替えて描く所、リプレイの絵、視点を替えて描く所を、
        # アプリに通す回）。
        ("run", "run-flow-drive", "run-flow-replay", "run-flow-menu", "tour", "web-smoke"),
    ),
    Area(
        # 計画の表の「カメラと画面の状態」。画面の状態（cp_core/flow.py）と、画面ごとの表示用の値（cp_core/views.py。段1 区切り7）と、カメラ
        # （cp_core/camera.py。段0 区切り10）。
        "カメラと画面の状態",
        (
            "clipping_point/cp_core/camera.py", "clipping_point/cp_core/flow.py", "clipping_point/cp_core/views.py",
            "tests/test_camera.py", "tests/test_flow.py", "tests/test_views.py",
        ),
        # 計画の表のテストの絞りは「カメラ、画面の状態、指紋」。指紋（fingerprint）は、段0 区切り7で、カメラ（camera）は、段0 区切り10で足した。
        # アプリの既定の開始の指定（flow.py の default_start()）は、test_options が見るので、options を足した（段1 区切り7）。
        # 計画の表に無い fixtures と screens を足した。突き合わせのテスト（ロジックが持つ画面の名、画面の登録、見本データが
        # 同じ集まりであること。tests/test_fixtures.py と tests/test_screens.py）は、名に flow を含まない。flow だけでは、
        # flow.py にだけ画面の名を足して、登録と見本データへ足し忘れても、絞った検証が通ってしまう（screen-check は、
        # 画面の登録から予定を作る）。この式が、画面の名を見るテストに当たることは、tests/test_verify.py が見る。
        # リプレイの画面（replay_screen）と、映すもの（shown）は、Flow を通して見るテストなので足した（段2 区切り3）。
        "camera or flow or views or replay_screen or shown or options or fixtures or screens or fingerprint",
        # 計画の表は run、screen-check。run-default（アプリの既定の開始の指定）と、画面を進める筋書きを足した（段1 区切り7。run-flow-replay は、段2 区切り3）。
        ("run", "run-default", "run-flow-drive", "run-flow-replay", "run-flow-menu", "screen-check"),
    ),
    Area(
        # 計画の表の「リプレイ」（段2 区切り1）。録る係と、回分の形（cp_core/replay.py）。持つのは、上の「カメラと画面の状態」の flow.py。
        # 再生（cp_core/playback.py）は、段2 区切り2で、リプレイの画面の中身（cp_core/replay_screen.py）と、映すもの（cp_core/shown.py。上の「描画」にも並べてある）は、
        # 区切り3で足した。
        "リプレイ",
        (
            "clipping_point/cp_core/replay.py", "clipping_point/cp_core/playback.py", "clipping_point/cp_core/replay_screen.py", "clipping_point/cp_core/shown.py",
            "tests/test_replay.py", "tests/test_playback.py", "tests/test_replay_screen.py", "tests/test_replay_picture.py", "tests/test_shown.py",
        ),
        # 計画の表のテストの絞りは「リプレイ、保存、指紋」。録るのは、画面の状態（flow）で、音の判定（audio_model）の結論を残すので、その2つを足した。
        # 再生の値は、世界の代わりに、車の見た目（car_shape）とHUD（views）の口へ渡すので、再生（playback）と一緒に、その2つも足した。リプレイの画面の組み立て
        # （screens と fixtures）と、映すもの（shown）は、区切り3で足した。
        "replay or playback or shown or storage or fingerprint or audio_model or flow or car_shape or views or screens or fixtures",
        # 計画の表は run、web-smoke。run-drive（車が走る回）と、run-flow-drive、run-flow-replay、run-flow-menu（中央へ戻す、観返す、終える、始め直す、を、
        # アプリに通す回）を足した。リプレイの画面の見本データを、はみ出しと画素で見るのは、screen-check と tour。
        ("run", "run-drive", "run-flow-drive", "run-flow-replay", "run-flow-menu", "screen-check", "tour", "web-smoke"),
    ),
    Area(
        "画面（2D）",
        # はみ出しの検査（check.py）と見本データ（fixtures.py）は、下の「検証の道具と検査の決まり」にも並べる。
        (
            "clipping_point/cp_ui/__init__.py", "clipping_point/cp_ui/canvas.py", "clipping_point/cp_ui/screens.py",
            "clipping_point/cp_ui/check.py", "clipping_point/cp_ui/fixtures.py", "clipping_point/cp_ui/digits.py",
            "clipping_point/cp_app/canvas_pyxel.py", "clipping_point/cp_app/tour.py",
            "tests/test_canvas.py", "tests/test_screens.py", "tests/test_ui_check.py", "tests/test_fixtures.py", "tests/test_tour.py",
            "tests/test_digits.py",
        ),
        # 大きい数字（digits）は、段1 区切り3で足した。
        "canvas or screens or ui_check or fixtures or tour or digits",
        # 計画の表は screen-check と tour だけ。run と、画面を進める筋書きを足した。tour は見本データで描くので、アプリが、画面の状態の名で
        # 画面の登録を引いて、表示用の値を渡して描く道（app.py の render()）を通すのは、run だけのため。全部の画面を、アプリに通すのは、
        # run-flow-menu（リプレイの、HUDを出した絵は、run-flow-replay）。入力で画面を進める巡回は、作らない（巡回は、画素を照らすだけ）。
        ("run", "run-flow-drive", "run-flow-replay", "run-flow-menu", "screen-check", "tour"),
    ),
    Area(
        # 計画の表の「音」（段1 区切り9）。音の要求を作る側（cp_core/audio_model.py）と、鳴らす側（cp_app/audio.py）。値（clipping_point/data/audio.json）は、下の
        # 「メインループと世界の状態」に並べてある（全部を回す）。道具 audio とそのテストは、下の「検証の道具と検査の決まり」。
        "音",
        ("clipping_point/cp_core/audio_model.py", "clipping_point/cp_app/audio.py", "tests/test_audio_model.py", "tests/test_audio.py"),
        # 計画の表のテストの絞りは「音、データ」。
        "audio or datadefs or data_files",
        # 計画の表は run、音の回帰、web-smoke。run-drive（芝）、run-akane（変速とスキール）、run-wall（接触）、run-flow-menu（ポーズと始め直し）を足した。
        # 既定の run では、鳴るのは、エンジンだけ。
        ("run", "run-drive", "run-akane", "run-wall", "run-flow-menu", "audio", "web-smoke"),
    ),
    Area(
        "ブラウザ連携",
        # 直読み（input_web）と、localStorage の保存先（storage_web）、保存先を選ぶ所（storage_select。ブラウザ版の試し書きと
        # 切り替えを持つ）は、計画の表の「ブラウザ連携（入力の直読み、保存先、ファイルの受け渡し）」に入る。スワイプの舵（input_touch。スマホ）も。
        (
            "clipping_point/cp_app/web_bridge.py", "clipping_point/cp_app/input_web.py", "clipping_point/cp_app/input_touch.py",
            "clipping_point/cp_app/storage_web.py", "clipping_point/cp_app/storage_select.py",
            "tests/test_web_bridge.py", "tests/test_input_web.py", "tests/test_input_touch.py", "tests/test_storage_web.py", "tests/test_storage_select.py",
        ),
        # 計画の表のテストの絞りは「保存」。保存のテスト（storage と profile。段0 区切り7）を、橋と直読みとスワイプの舵のテストに足した。
        "web_bridge or input_web or input_touch or storage or profile",
        ("web-smoke",),
    ),
    Area(
        # 計画の表の「保存、データの検査、乱数、メインループ、世界の状態」の行のうち、いまファイルがある分。
        # 保存は、保存の口と保存する項目（cp_core）と、ファイルの保存先（cp_app/storage_file.py。デスクトップ版）。
        # localStorage の保存先と、保存先を選ぶ所は、上の「ブラウザ連携」に並べた。
        # 計画の表の「データの検査」に当たるファイル（段0 区切り8）は、読み込み検査と重ね方（cp_core/datadefs.py）、ファイルを読む所（cp_app/data_files.py）、
        # 実物の定義データ（clipping_point/data/ の下。1つずつ並べる）、試験用データ（testpacks/。出荷物の外なので、まとめて当てる）。
        # 実物の定義データは、中身が車の値、コースの形、操作補正の値、カメラの値、パレットでも、ここに並べる（上の「車両」「コース」
        # 「操作補正と入力」「描画」「カメラと画面の状態」「音」には並べない。値を変えたら、全部を回す）。
        "メインループと世界の状態",
        (
            "clipping_point/main.py", "clipping_point/cp_app/__init__.py", "clipping_point/cp_app/app.py",
            "clipping_point/cp_app/perf.py", "clipping_point/cp_core/__init__.py", "clipping_point/cp_core/fixed_loop.py",
            "clipping_point/cp_core/sim.py", "clipping_point/cp_core/rng.py", "clipping_point/cp_core/storage.py",
            "clipping_point/cp_core/profile.py", "clipping_point/cp_app/storage_file.py",
            "clipping_point/cp_core/datadefs.py", "clipping_point/cp_app/data_files.py",
            "clipping_point/data/cars.json", "clipping_point/data/tracks/akane_short.json", "clipping_point/data/tracks/test_loop.json",
            "clipping_point/data/assists.json", "clipping_point/data/cameras.json", "clipping_point/data/palettes.json", "clipping_point/data/audio.json", "testpacks/**",
            "tests/test_fixed_loop.py", "tests/test_sim.py", "tests/test_perf.py", "tests/test_rng.py", "tests/test_storage.py",
            "tests/test_profile.py", "tests/test_storage_file.py", "tests/test_fingerprint.py",
            "tests/test_datadefs.py", "tests/test_data_files.py",
        ),
        ALL,
        ALL,
    ),
    Area(
        # 計画の表の「件数の下限とふるまいの写し」。テストを1件足す（件数の下限が上がる）か、写しを取り直すだけで、selftest-break の全件
        # （1時間半から2時間）が回らないように、下の「検証の道具と検査の決まり」から分けた（段1の準備）。テストの絞りは、写しを読むテスト
        # （指紋の写しと、保存する項目の一覧と、録ったリプレイは fingerprint、正本の要約値の写しは canon_guard）。件数の下限を見るのは、全部を回した test だけ。
        "件数の下限とふるまいの写し",
        ("tests/count_floor.txt", "tests/snapshots/**"),
        "fingerprint or canon_guard",
        ("fingerprint",),
    ),
    Area(
        # 計画の表の「検証の道具、検査の決まり（はみ出しの検査、データの検査、見本データ）」の行。
        # 道具そのもの（tools/**）は、まとめて当てる。はみ出しの検査と見本データは、「画面（2D）」にも並べてある。
        # 指紋のテスト（tests/test_fingerprint.py）は、道具 fingerprint の関数も見るので、「メインループと世界の状態」にも、ここにも並べる。
        # 道具 run の、保存のファイルを読む関数のテスト（tests/test_run_tool.py）は、道具の側なので、ここに並べる。
        # 読み込み検査の決まり（cp_core/datadefs.py と、そのテスト。計画の表の「データの検査」）は、「メインループと世界の状態」にも、ここにも並べる。
        # 道具 check の data の節の関数のテスト（tests/test_check_tool.py）と、道具が定義データを自分で数える所のテスト
        # （tests/test_data_reference.py）、3Dの絵の判定の関数のテスト（tests/test_scene_reference.py）、毎秒の回数の判定のテスト
        # （tests/test_frame_rate.py）、道具 test の、組の分け方とまとめ方のテスト（tests/test_test_tool.py）、運転役と、道具 drive のテスト
        # （tests/test_driver.py、test_drive_tool.py）、筋書きの台本を作る所のテスト（tests/test_scripted.py）、画面を進める筋書きのテスト
        # （tests/test_flow_scenarios.py）、道具 audio と、音の要求の参照のテスト（tests/test_audio_tool.py）は、道具の側なので、ここに並べる。
        # 実物の定義データと試験用データ（中身の値）は、ここには並べない（値を合わせるたびに selftest-break を回さない）。
        # selftest-break の壊す件は、実物の定義データの文字を壊す所に使う。id と表示名を変えたら、壊す件も確かめる（.claude/rules/data.md）。
        "検証の道具と検査の決まり",
        (
            "tools/**", "tests/conftest.py", "tests/test_arch_guard.py",
            "tests/test_rules_guard.py", "tests/test_canon_guard.py", "tests/test_export_inspect.py", "tests/test_verify.py",
            "tests/test_web_smoke.py", "tests/test_claude_tools.py", "tests/test_screen_tools.py", "tests/test_fingerprint.py",
            "tests/test_run_tool.py", "tests/test_check_tool.py", "tests/test_data_reference.py", "tests/test_selftest_tool.py",
            "tests/test_scene_reference.py", "tests/test_frame_rate.py", "tests/test_test_tool.py", "tests/test_driver.py", "tests/test_drive_tool.py",
            "tests/test_scripted.py", "tests/test_flow_scenarios.py", "tests/test_audio_tool.py",
            "clipping_point/cp_ui/check.py", "clipping_point/cp_ui/fixtures.py", "tests/test_ui_check.py", "tests/test_fixtures.py",
            "clipping_point/cp_core/datadefs.py", "tests/test_datadefs.py",
            "pytest.ini", "requirements-dev.txt",
        ),
        ALL,
        ALL,
        selftest=True,
    ),
)


def areas_of(path: str, areas=AREAS) -> list:
    """path（根からの相対パス。/ 区切り）が当たる分野の一覧。"""
    return [area for area in areas if any(rules_guard.glob_to_regex(pattern).match(path) for pattern in area.paths)]


def areas_for(files: list, areas=AREAS) -> tuple:
    """変更したファイルから、触れた分野を引く。返すのは (分野の一覧（表の順）, どの分野にも当たらないファイルの一覧)。"""
    touched, unknown = [], []
    for path in files:
        hits = areas_of(path, areas)
        if not hits:
            unknown.append(path)
        touched += [area for area in hits if area not in touched]
    return [area for area in areas if area in touched], unknown


def watched_files(root: Path = ROOT) -> list:
    """出荷するコード（clipping_point/）とテスト（tests/）の全ファイル。根からの相対パス。"""
    root = Path(root)
    files = []
    for base in (root / APP.name, root / TESTS.name):
        files += [p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return sorted(files)


def unassigned_files(root: Path = ROOT, areas=AREAS) -> tuple:
    """tools/check.py の areas の節。返すのは (調べたファイルの数, どの分野にも当たらないファイルについての文の一覧)。"""
    files = watched_files(root)
    return len(files), [f"{path}: どの分野にも当たらない（tools/verify.py の AREAS に足す）" for path in files if not areas_of(path, areas)]


def plan_for(areas: list, unknown: list, focused: bool = FOCUS_ENABLED, selftest: bool = False) -> tuple:
    """回す手順を決める。返すのは (手順の一覧 [(名前, コマンド)], "full" か "focused", まだ無い手順の名前の一覧)。

    全体を回すのは、FOCUS_ENABLED が False のとき、どの分野にも当たらないファイルがあるとき、
    「全体の検証」の分野に触れたとき、分野が1つも無いとき。
    分野の手順の名が STEPS にも NOT_YET にも無ければ ValueError（打ち間違いを、黙って落とさない）。
    """
    known = set(STEPS) | set(NOT_YET)
    for area in areas:
        strange = [] if area.steps == ALL else [step for step in area.steps if step not in known]
        if strange:
            raise ValueError(f"分野「{area.name}」の手順の名が、STEPS にも NOT_YET にも無い：{strange}")
    full = not focused or bool(unknown) or not areas or any(area.steps == ALL for area in areas)
    if full:
        plan = [(name, list(cmd)) for name, cmd in STEPS.items()]
        not_yet = list(NOT_YET)
    else:
        words, wanted = [], []
        for area in areas:
            words += [word for word in area.tests.split(" or ") if word not in words]
            wanted += [step for step in area.steps if step not in wanted]
        plan = [("check", list(STEPS["check"])), ("test", [*STEPS["test"], "-k", " or ".join(words)])]
        plan += [(name, list(cmd)) for name, cmd in STEPS.items() if name in wanted and name not in ALWAYS]
        not_yet = [step for step in wanted if step not in STEPS]
    if selftest or any(area.selftest for area in areas):
        plan.append((SELFTEST, list(SELFTEST_CMD)))
    return plan, "full" if full else "focused", not_yet


def plan_steps(text: str) -> tuple:
    """--steps の名の並び（コンマ区切り）から、回す手順を決める。返すのは (手順の一覧, 知らない名の一覧)。

    順は、書いた順でなく、全体の検証の順。同じ名を2度書いても、1度だけ回す。空の名（コンマの続き、空の文字列）も、知らない名に数える。
    """
    names = [name.strip() for name in text.split(",")]
    return [(name, list(cmd)) for name, cmd in STEPS.items() if name in names], [name for name in names if name not in STEPS]


def last_line(out: str, err: str) -> str:
    """道具の最後の1行。標準出力に何も無ければ、標準エラーの最後の行。"""
    for text in (out, err):
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return "(no output)"


def run_plan(plan: list, runner=run) -> list:
    """手順を順に、1本ずつ回す。1つ落ちても最後まで回す。返すのは、手順ごとの行の一覧。"""
    rows = []
    for name, cmd in plan:
        started = time.perf_counter()
        try:
            code, out, err = runner(cmd, timeout=STEP_TIMEOUT_S)
        except OSError as exc:  # コマンドを起動できない
            code, out, err = "not-run", "", f"{type(exc).__name__}: {exc}"
        if code is None:
            code = "timeout"
        if code != 0:
            print(f"--- {name}（終了コード {code}）---")
            print(tail(out + "\n" + err, 30))
        rows.append({"step": name, "exit": code, "seconds": round(time.perf_counter() - started, 2), "summary": last_line(out, err)[:SUMMARY_MAX]})
    return rows


def failed_steps(plan: list, rows: list) -> list:
    """落ちた手順と、回らなかった手順の名前。計画にあって行が無い手順も数える。"""
    done = {row["step"]: row["exit"] for row in rows}
    return [name for name, _ in plan if done.get(name, "not-run") != 0]


# --- 変更したファイルを、gitから読む ---
def git(args: list, root: Path):
    """git を回して、標準出力を返す。終了コードが0でなければ None。"""
    code, out, _ = run(["git", *args], cwd=root)
    return out if code == 0 else None


def is_work_tree_root(root: Path = ROOT) -> bool:
    """root が、gitの作業ツリーの根か。複製の中（親のリポジトリの下）では False。親の変更を読まないための守り。"""
    out = git(["rev-parse", "--show-toplevel"], root)
    return out is not None and Path(out.strip()).resolve() == Path(root).resolve()


def pick_base(log_text: str):
    """`git log --format="%H %s"`（新しい順）の出力から、基点にするコミットのハッシュを選ぶ。無ければ None。

    選ぶのは、題が「段N 区切りM：」で始まり、「（途中）」を含まない、いちばん新しいコミット。
    """
    for line in log_text.splitlines():
        commit, _, subject = line.partition(" ")
        if STEP_COMMIT.match(subject) and MIDWAY_MARK not in subject:
            return commit
    return None


def find_base(root: Path = ROOT):
    """--touched の基点の既定。直近の、区切りのコミット。見つからなければ None。"""
    out = git(["log", f"--max-count={BASE_LOG_MAX}", "--format=%H %s"], root)
    return None if out is None else pick_base(out)


def parse_changed(diff_text: str, status_text: str) -> list:
    """gitの出力（NUL区切り）から、変更したファイルの一覧を作る。

    diff_text は `git diff --name-only -z --no-renames <基点>` の出力。消したファイルと、名前を変える前の名前も出る。
    status_text は `git status --porcelain -z --untracked-files=all` の出力。ここからは、gitの管理に入っていない
    新しいファイル（??）だけを取る。名前の変更（R）と複製（C）の項目は、次の区切りに元の名前が続くので、読み飛ばす。
    """
    files = {name for name in diff_text.split("\0") if name}
    entries = status_text.split("\0")
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            index += 1
        if code == "??":
            files.add(path)
    return sorted(files)


def changed_files(base: str, root: Path = ROOT):
    """変更したファイル。基点との差と、gitの管理に入っていない新しいファイル。gitが読めなければ None。"""
    diff = git(["diff", "--name-only", "-z", "--no-renames", base, "--"], root)
    status = git(["status", "--porcelain", "-z", "--untracked-files=all"], root)
    if diff is None or status is None:
        return None
    return parse_changed(diff, status)


def print_table() -> None:
    limit_s = load_budgets()["verify_full_limit_s"]
    print("| 触れた分野 | 当たるファイル | テストの絞り | 足す手順 |")
    print("| --- | --- | --- | --- |")
    for area in AREAS:
        tests = "全部" if area.tests == ALL else f'`-k "{area.tests}"`'
        steps = "全体の検証" if area.steps == ALL else "、".join(area.steps)
        if area.selftest:
            steps += "とselftest-break"
        print(f"| {area.name} | {'、'.join(f'`{p}`' for p in area.paths)} | {tests} | {steps} |")
    print("| （どの分野にも当たらないファイル） | — | 全部 | 全体の検証 |")
    print(f"まだ無い手順（いまは回さない）：{'、'.join(NOT_YET)}")
    print(f"絞った検証：{'有効' if FOCUS_ENABLED else f'無効（どの分野に触れても全体を回す。絞り始める目安は {limit_s} 秒。切り替えるかは、段の仕上げごとに見直す）'}")


def main() -> int:
    ap = argparse.ArgumentParser(description="検証の道具を決まった順に回す")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="全体の検証")
    mode.add_argument("--touched", action="store_true", help="変更したファイルから触れた分野を引いて回す")
    mode.add_argument("--steps", default=None, metavar="NAMES", help=f"名を挙げた手順だけを回す（コンマ区切り。{', '.join(STEPS)}）")
    mode.add_argument("--list", action="store_true", help="分野ごとの組の表を出す")
    ap.add_argument("--base", default=None, metavar="REV", help="--touched の基点（既定は、直近の区切りのコミット）")
    ap.add_argument("--selftest", action="store_true", help="最後に selftest-break も回す")
    args = ap.parse_args()
    if args.list:
        print_table()
        return finish("verify", OK, f"mode=list areas={len(AREAS)}")
    if args.all:
        plan, kind, not_yet = plan_for([], [], selftest=args.selftest)
        head = "mode=all"
    elif args.steps is not None:
        plan, strange = plan_steps(args.steps)
        if strange:
            print(f"  verify: 知らない手順の名：{strange}（使える名：{', '.join(STEPS)}）")
            return finish("verify", INCOMPLETE, "mode=steps steps=0 reason=unknown_step")
        if args.selftest:
            plan.append((SELFTEST, list(SELFTEST_CMD)))
        head, not_yet = "mode=steps", []
    elif args.touched:
        if not is_work_tree_root():
            return finish("verify", INCOMPLETE, "mode=touched steps=0 reason=git_failed (not the root of a git work tree)")
        base = args.base if args.base is not None else find_base()
        if base is None:
            print("  verify: 基点にする区切りのコミット（題が「段N 区切りM：」で始まり「（途中）」を含まない）が見つからない。--base <コミット> を付ける。")
            return finish("verify", INCOMPLETE, "mode=touched steps=0 reason=no_base")
        short = git(["rev-parse", "--short", "--verify", f"{base}^{{commit}}"], ROOT)
        files = changed_files(base) if short is not None else None
        if files is None:
            return finish("verify", INCOMPLETE, f"mode=touched steps=0 reason=git_failed base={base}")
        short = short.strip()
        if not files:
            return finish("verify", INCOMPLETE, f"mode=touched steps=0 reason=no_changes base={short}")
        areas, unknown = areas_for(files)
        for area in areas:
            hits = [path for path in files if area in areas_of(path)]
            print(f"  verify: 触れた分野「{area.name}」（{len(hits)} ファイル）")
        if unknown:
            print(f"  verify: どの分野にも当たらないファイル（全部として扱う）：{', '.join(unknown[:8])}" + (f" ほか {len(unknown) - 8} 件" if len(unknown) > 8 else ""))
        plan, kind, not_yet = plan_for(areas, unknown, selftest=args.selftest)
        head = f"mode=touched({kind}) base={short} files={len(files)} areas={len(areas)} unknown={len(unknown)}"
    else:
        return finish("verify", INCOMPLETE, "steps=0 reason=nothing_asked (--all | --touched | --steps | --list)")

    started = time.perf_counter()
    rows = run_plan(plan)
    total = time.perf_counter() - started
    print(f"{'step':15s} {'exit':>8s} {'sec':>7s}  summary")
    for row in rows:
        print(f"{row['step']:15s} {str(row['exit']):>8s} {row['seconds']:7.2f}  {row['summary']}")
    bad = failed_steps(plan, rows)
    (OUT / "verify").mkdir(parents=True, exist_ok=True)
    (OUT / "verify" / "last.json").write_text(
        json.dumps({"head": head, "rows": rows, "failed_steps": bad, "seconds": round(total, 1)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    limit_s = load_budgets()["verify_full_limit_s"]
    selftest_s = sum(row["seconds"] for row in rows if row["step"] == SELFTEST)
    if total - selftest_s > limit_s and not FOCUS_ENABLED:
        print(f"  verify: 全体の検証が {limit_s} 秒を超えた（{total - selftest_s:.0f} 秒）。絞った検証へは切り替えない。段の仕上げごとに見直す（docs/plan.md の「検証の組」）。")
    summary = f"{head} steps={len(plan)} ok={len(plan) - len(bad)} failed={len(bad)}"
    if bad:
        summary += " failed_steps=" + ",".join(bad)
    summary += f" seconds={total:.1f}"
    if not_yet:
        summary += f" not_yet={len(not_yet)}({','.join(not_yet)})"
    if not plan:
        return finish("verify", INCOMPLETE, summary)
    return finish("verify", FAIL if bad else OK, summary)


if __name__ == "__main__":
    sys.exit(main())
