"""起動とメインループ。決まりは docs/design/overview.md の「メインループ」。

1回の周期：入力を1度だけ読む → 更新（1 tick）→ 描画の番なら裏画面に描く → 裏画面を画面へ写す（毎回）。
入力フレームは、1 tickに1度だけ作る。台本があれば台本から、無ければ入力アダプタ（cp_app/input_pyxel.py）から。
ブラウザ版のトリガーは、直読み（cp_app/input_web.py）を先に試す。スマホでは、走行中の舵を、スワイプ（cp_app/input_touch.py）で切る。
台本があるときは、入力アダプタも、直読みも、スワイプの舵も呼ばない。
画面の状態（いまの画面、カーソル、選択の値、世界、視点）は、cp_core/flow.py の Flow が持つ。アプリは、更新のたびに Flow.step() へ入力フレームを渡し、
描くときに、いまの画面と世界を読むだけ（世界を、自分では持たない）。世界（Flow.session）は、走行とポーズの間だけある。
実描画（render()）の順：背景 → 3D（根の draw を1回。背景を消さない設定）→ 2Dの描画命令 → （draw() が）裏画面を画面へ写す。
3Dを描くのは、映すもの（Flow.shown()）があるとき（描く画面が、走行かリプレイ）。無ければ、裏画面を黒で消す（どちらも、場面の側の口）。世界の有無では決めない
（ポーズから操作設定を開いている間は、世界があっても、描かない。リプレイは、世界が無くても、描く）。条件は、これだけにする（検証の口を、条件に入れない。
ふつうの起動でだけ、3Dが出ない、を作らないため）。
Pyxelの描画関数を呼ぶ所は、3つに分ける。背景と3Dは cp_app/render.py（Scene.draw、Scene.clear）、2Dの描画命令の実行は cp_app/canvas_pyxel.py、
裏画面を画面へ写すのは、ここ（draw()）。ここでは、ほかの描画関数を直に呼ばない。
2Dの絵は必ず cp_ui の描画命令（Canvas）を通し、画面の組み立ては cp_ui.screens に置く。Flow.view() の並び（下から順）を、同じ Canvas へ組み立てる。
走行の画面に出すのは、HUDか、開発用の表示 debug の、どちらか1つ（既定はHUD。検証の口でも。F2 キーで替える）。debug のときは、アプリが、並びの中の
走行の画面を、同じ所で debug に差し替える（ポーズは、その上）。debug の値は、アプリが作る。リプレイでは、出さない（世界が無い）。
実描画1回が描いたものは、1つの値（Picture。更新の数、画面の表示用の値、2Dの描画命令、映すもの）にまとめて、覚えておく。
ファイルを読むときは、必ず Path(__file__) を基準にする（pyxel.init が作業ディレクトリを変える）。

音。更新のたびに、画面の状態を進めた後で、音の要求を作り（sound()。cp_core/audio_model.py の AudioModel）、音源へ反映する（cp_app/audio.py の AudioPlayer）。
更新1回の時間を測る、内側で行う。デスクトップ版の速い経路でも、同じ道を通す（音は実時間で進むので、速い経路では、聞こえる長さは合わない）。
世界を進めた更新は、世界の値から。進めなかった更新は、リプレイの、録ってある音の値から（Flow.replay_heard()）。世界も、等速の再生も進まなかった更新は、
音なし（None）。世界へは、何も戻さない。結果の audio は、鳴らした数（AudioPlayer.report()）。
音量は、更新のたびに、Flow の値を鳴らす側へ渡す。替わった更新では、変速の音を1つ、試しに鳴らす（follow_volume()）。結果の sfx_volume は、鳴らす側が、
いま使っている音量（設定や Flow の値を、写さない）。
ブラウザ版では、タブが隠れた合図（cp_app/web_bridge.py の HiddenTab）の中で音を止め、次の更新の頭で、走行中ならポーズを開き、リプレイの再生中なら、止める。

3Dの場面（cp_app/render.py の Scene）は、main() が作って、アプリと、巡回の口へ渡す。Pyxelの物は、Pyxelを始めた後に、Scene.build() で組む
（パレットを当てる、色見本の絵、背景、コースと車のノード）。描くのに要る値は、1つの値（映すもの。cp_core/shown.py の Shown。車の id、姿勢、見た目、視点の名、
カメラの位置と向き）で、描くたびに、画面の状態から引く（Flow.shown()）。世界からも、リプレイからも、ここでは作らない。描く口と、判定の両方へ、同じ口から渡す。
見せる車も、映すものの車（Scene.set_car()。初めての車だけ、そこで作る）。3Dの描画は、世界へ、何も戻さない。

処理時間。更新1回と実描画1回の時間と、毎秒の回数は、ふつうの起動でも、直近の分だけ測って（cp_app/perf.py の処理時間の輪）、debug に出す。
起動にかかった時間は、2つ出す。BOOT は、main() の始まりから、最初の更新まで（デスクトップ版もブラウザ版も）。PAGE は、ブラウザ版だけ、
ページを開いてから、main() が始まるまで（ブラウザの時計。cp_app/web_bridge.py を通して読む）。測った値は、世界へ渡さない。

画面なしで回す口（tools/run.py が使う）。環境変数が無ければ普通に起動する。ブラウザ版には環境変数が無い。
  CP_SMOKE=<結果ファイル（JSON）の絶対パス>   あれば画面なしで回し、決まったtickで終わる
  CP_SMOKE_TICKS=<回すtick数>                既定は120
  CP_SMOKE_DRIVER=flip|run                   flip：自前のループ（速い）。run：pyxel.run（本番と同じ経路）
  CP_SMOKE_SCRIPT=<台本（JSON）の絶対パス>    あれば、入力フレームを台本から作る。CP_SMOKE があるときだけ読む
  CP_SMOKE_START=<開始の指定（JSONの文）>      あれば、その車、コース、走らせ方の走行で始める（形は cp_core/options.py）。CP_SMOKE があるときだけ読む。
                                             無ければ、タイトルで始める（下の「開始の指定」）
台本は、更新の数（世界のtickではない）で引く。画面を進める入力も、台本に書ける。
結果ファイルは全tickの後にだけ書く。終了コードが0でも、結果ファイルが無ければ回り切っていない。
台本のパスが相対パス、ファイルが読めない、台本か開始の指定の形が違う、のどれでも、起動時に例外にする。

巡回の口（tools/tour.py が使う）。デスクトップ版で、環境変数 CP_TOUR があるときだけ動く。読む所と形は cp_app/tour.py。
  CP_TOUR、CP_TOUR_DIR、CP_TOUR_ONLY
あれば、メインループへ入らずに、見本データで画面を描いて照らし、結果ファイルを書いて終わる。CP_SMOKE とは一緒に使えない。

ブラウザ版で外から渡す値（tools/web_smoke.py が使う）。読む所と形は cp_app/web_bridge.py。
  window.CP_PROBE = {ticks, warmup_ticks, script, trace_max, start}
あれば、決まったtickの後に、結果の1行と完了の合図をコンソールへ出す。
値が無ければ普通に起動する。結果を出した後も終了しない（ブラウザ版では sys.exit と pyxel.quit を呼ばない）。
trace_max が1以上のときだけ、入力の跡を取り（cp_app/input_trace.py）、更新のたびに tick の印（window.CP_PROBE_TICK）を置く。

検証の口（CP_SMOKE か window.CP_PROBE があること。self.checked）があるときだけ行うこと。ふつうの起動には、効かない。
  全部をためる測り方（cp_app/perf.py の PerfMeter）  更新と実描画の全部の時間をためて、結果の perf に要約を入れる（線の判定は、ブラウザ版だけ）。
                                                    いちばん上の画面の名も渡し、画面ごとの要約（perf の by_screen）も出す。
                                                    draw() の呼び出しごとに、間引きへ渡した時刻と、同じ時計を別に読んだ値などを残し、
                                                    結果の perf の cycles に入れる（形は cp_app/perf.py。読むのは tools/frame_rate.py）
  保存の往復                                        下の「保存」
  判定用の実描画（scene_report()）                  結果を書く直前に、裏画面を、いまの画面の状態で描き直し、判定用の柱と印を置いて、別の絵へ4枚描いて、
                                                    画素を数える（cp_app/render.py の Scene.judge）。結果の scene に入れる。形と確かめは tools/scene_reference.py。
                                                    柱と印と、判定用の絵は、検証の口があるときにだけ作る（Scene.build(probes=self.checked)）
  残っていた裏画面の確かめ（scene_report()）        周期の中の実描画が、直近に描いたもの（Picture）で、もう1度描き、残っていた裏画面との、違う画素の数
                                                    （0のはず）と、それが何回前の更新のものかを、結果の scene の stale と stale_ticks に入れる
結果の、画面の状態の値（world_report()）：いまの画面の名 screen、世界を進めなかった更新の数 held_ticks、世界の要約 sim、世界が使った開始の指定 start、
コース中央へ戻した回数 recoveries、開いているリプレイの要約 replay、再生の音の値を鳴らす側へ渡した更新の数 replay_ticks。世界の無い画面で終わったら、sim、start、
recoveries は null。replay は、リプレイの画面（と、その操作のメニュー）で終わったときだけの辞書（中身は cp_core/replay_screen.py の ReplayScreen.summary()）で、
ほかは null。scene が null なのは、3Dの絵の無い画面（メニューと、ポーズから開いた操作設定）で終わったとき（リプレイの画面には、世界が無いが、3Dの絵はある）。
結果の scene_stats には、場面が見せている車とコースの id（car、track）、場面を組んだときの数（三角形の数、塊の数、組むのにかかった時間）、
直近に描いた数、直近に作った車の時間（car_ms）、起動にかかった時間、定義データを読んで検査するのにかかった時間（data_ms）を入れる
（id は、道具が、世界か、開いているリプレイの id と照らす。ほかは、報告のための値。線で見るのは、三角形の最大と、ブラウザ版の data_ms だけ）。

保存。保存先は、起動時に main() が選ぶ（cp_app/storage_select.py）。ブラウザ版は localStorage（試し書きが通らなければメモリ）。
デスクトップ版は、どの起動でも次の環境変数を読む。相対パスは、起動時に ValueError。
  CP_SAVE_DIR=<保存のファイルの置き場の絶対パス>   あればファイル、無ければメモリ（保存は残らない）
起動時に main() が、定義データの後に、設定と操作設定を読み込む（cp_core/profile.py の load_all()。壊れた値の退避と、既定値での書き直しを含む。巡回の口でも
読む）。操作設定の既定は、定義データから作る（cp_core/flow.py の default_controls()）。3Dの場面と、画面の状態を作るより前（アシストのONとOFF、変速の方式、
視点、調整項目の段階、ペダルの割り当てが、始まりの値に入るため）。
書くのは、保存の係（profile.Keeper）。アプリが、読んだのと同じ保存の口で1つ作って、Flow へ渡す。いつ書くかは、Flow が決める（選択の画面で決定したときと、
操作設定の画面を閉じたとき）。値が変わっていなければ、書かない。起動時と、走行中には、書かない。
知らせの1行（保存先を切り替えた、保存が読めない、書けなかった）は、Flow が持つ。出すのは、タイトル、選択、操作設定、リザルト。一度に出すのは、多くて1つ
（保存先の切り替えが、読み込みの知らせより先）。
保存の往復（cp_core/profile.py の selfcheck。名前空間 selfcheck）は、検証の口（CP_SMOKE、window.CP_PROBE）のときだけ回し、
結果の storage に {backend, ok, notice, detail} を入れる。notice は、最後に描いた画面の、知らせを持つ表示用の値から取る（走行の画面で終われば、いつも空）。

定義データ。起動時に main() が、保存先を選んだ後に読んで、読み込み検査を通す（cp_app/data_files.py と cp_core/datadefs.py）。
問題があれば、全部を並べた例外（DataError）で止まる。デスクトップ版もブラウザ版も、巡回の口でも読む。
デスクトップ版は、どの起動でも次の環境変数を読む。ブラウザ版は読まない。
  CP_DATA_PACK=<試験用データの名>   あれば、testpacks/<名>/ を重ねる。置き場が無い、空、名の字が違う、は起動時に ValueError
重ねている間、設定を読み書きする保存の口の名前空間は pack_<名>（main の代わり）。保存の往復の名前空間（selfcheck）は、そのまま。
結果の data に {tables, warnings, pack, namespace} を入れる。namespace は、設定を読んだ保存の口（SaveStore.namespace）から取る。

開始の指定（車、コース、走らせ方。cp_core/options.py の StartSpec）。検証の口から渡されていれば、Flow へ渡し、その走行で始まる。無ければ、タイトルで始まり、
選択の値と、アプリの既定（cp_core/flow.py の default_start()：車とコースは、そこの定数（CAR_ID、TRACK_ID）、アシストと変速の方式は保存した設定、
調整項目の段階とペダルの割り当ては保存した操作設定）から、Flow が作る。
結果の start には、世界が実際に使った値を入れる（渡された値を写さない。写すと、使っていなくても通る）。
渡された開始の指定の世界は、Pyxelを始める前に作る（無い id は、分かる文の例外で、ここで止まる）。
割り切り：3Dの場面のコースは、起動時に1つだけ組む（渡された開始の指定か、アプリの既定のコース）。コースを選ぶ画面を作るときに、見直す。
"""
import json
import os
import sys
import time
from dataclasses import dataclass, replace

import pyxel

from cp_core import audio_model, controls, input_script, profile
from cp_core.fixed_loop import TICK_HZ, RenderGate
from cp_core.flow import GEAR_EVENTS, SCREEN_DEBUG, SCREEN_RACE, Flow, default_controls, default_start
from cp_core.input_frame import NEUTRAL, InputFrame, quantize
from cp_core.options import PEDALS_TRIGGER, StartSpec, start_from_value
from cp_core.shown import Shown
from cp_core.storage import SaveStore
from cp_core.views import DebugView, car_view
from cp_ui.canvas import SCREEN_H, SCREEN_W, Canvas
from cp_ui.screens import SCREENS, TITLE

from . import data_files, render, storage_select, tour, web_bridge
from .audio import AudioPlayer
from .canvas_pyxel import execute
from .input_pyxel import PyxelInput
from .input_touch import TouchSteer
from .input_trace import InputTrace
from .input_web import TriggerReader
from .perf import RENDER_RING, UPDATE_RING, PerfMeter, PerfRing, view_of

DRIVERS = ("flip", "run")
# 速い経路だけ、Pyxelの周期を上げて実時間の待ちを縮める。世界は fps を読まないので、結果は変わらない。
FAST_FPS = 1000


@dataclass(frozen=True)
class RunConfig:
    """画面なしで回すときの指定（結果ファイル、tick数、回す経路、台本、開始の指定）。"""

    result_path: str
    ticks: int
    driver: str
    script: input_script.InputScript | None = None  # 台本。無ければ、入力アダプタから読む
    start: StartSpec | None = None  # 開始の指定。無ければ、タイトルで始まる


@dataclass(frozen=True)
class Picture:
    """実描画1回が描いたもの。これだけから、同じ絵を描き直せる（App.paint()）。"""

    ticks: int  # 描いた時の、更新の数
    views: tuple  # 描いた画面。下から順の、(画面の名, 表示用の値) の並び
    commands: tuple  # 2Dの描画命令
    shown: Shown | None  # 映すもの（3Dの絵の値）。描いた画面に、走行もリプレイも無ければ None（裏画面を、黒で消す）


def read_run_config(env) -> RunConfig | None:
    """環境変数から、画面なしで回す指定を読む。CP_SMOKE が無ければ None（普通の起動）。"""
    result_path = env.get("CP_SMOKE", "")
    if not result_path:
        return None
    if not os.path.isabs(result_path):
        raise ValueError("CP_SMOKE must be an absolute path (pyxel.init changes the working directory)")
    ticks = int(env.get("CP_SMOKE_TICKS", "120"))
    if ticks < 1:
        raise ValueError("CP_SMOKE_TICKS must be >= 1")
    driver = env.get("CP_SMOKE_DRIVER", "flip")
    if driver not in DRIVERS:
        raise ValueError(f"CP_SMOKE_DRIVER must be one of {DRIVERS}, got {driver!r}")
    script = None
    script_path = env.get("CP_SMOKE_SCRIPT", "")
    if script_path:
        if not os.path.isabs(script_path):
            raise ValueError("CP_SMOKE_SCRIPT must be an absolute path (pyxel.init changes the working directory)")
        with open(script_path, encoding="utf-8") as f:
            script = input_script.parse(json.load(f))  # 読めない、形が違う、は起動時に例外
    start_text = env.get("CP_SMOKE_START", "")
    start = start_from_value(json.loads(start_text)) if start_text else None  # 同じく、起動時に例外
    return RunConfig(result_path, ticks, driver, script, start)


class App:
    def __init__(
        self, selected: storage_select.Selected, data, scene: render.Scene, start: StartSpec | None, store: SaveStore, saved: profile.Saved,
        run_config: RunConfig | None = None, probe: web_bridge.Probe | None = None, js=None, boot_started_s: float | None = None,
        page_s: float | None = None, data_s: float | None = None,
    ) -> None:
        self.run_config = run_config
        self.probe = probe  # ブラウザ版で外から渡された、回すtick数などの指定。無ければ None
        self.js = js  # ブラウザの機能（js のモジュール）。デスクトップ版では None
        self.probe_reported = False
        # 検証の口があるか（画面なしで回す口か、ブラウザ版の外から渡す値）。全部をためる測り方、保存の往復、判定用の柱と印は、
        # これが True のときだけ作る。ふつうの起動には、効かない。
        self.checked = run_config is not None or probe is not None
        # 起動にかかった時間。main() の始まりの実時間（秒）と、ブラウザ版の、ページを開いてから main() が始まるまでの時間（秒）と、
        # 定義データを読んで検査するのにかかった時間（秒）。どれも、表示と報告にだけ使う。世界（Sim）へは渡さない。
        self.boot_started_s = boot_started_s
        self.boot_s = None  # main() の始まりから、最初の更新まで（秒）。最初の更新で決まる
        self.page_s = page_s
        self.data_s = data_s
        # 読み込んだ定義（cp_core.datadefs の GameData）。読み込み検査は、main() で済んでいる。
        self.data = data
        # 保存。設定と操作設定は、main() が読み込んである（saved）。壊れた値の退避と、既定値での書き直しは、読み込みの中で済んでいる。
        self.storage_name = selected.name  # 保存先の名。結果に入れる
        self.store = store  # 設定を読んだ保存の口。書くのも、ここへ
        # 保存の往復は、検証の口のときだけ回す（名前空間 selfcheck。ふつうの鍵には触れない）。返るのは (通ったか, 失敗の理由)。
        self.storage_check = profile.selfcheck(selected.backend) if self.checked else None
        # 画面の状態。世界も、ここが持つ。渡すのは、読み込んだ定義、保存の読み込みの結果（知らせの1行は、一度に、多くて1つ。保存先の切り替えを先にする）、
        # 保存の係、開始の指定（検証の口から渡されたときだけ。渡せば、その走行で始まる。無い id は、分かる文の例外で、ここで止まる）。
        self.flow = Flow(data, replace(saved, notice=selected.notice or saved.notice), profile.Keeper(store, saved).keep, start)
        self.show_debug = False  # 走行の画面に、HUDの代わりに、開発用の表示 debug を出すか。F2 キーで替える
        self.drawn = None  # 直近の実描画が描いたもの（Picture）。1度も描いていなければ None
        # 処理時間の輪。ふつうの起動でも回す（直近の分だけを持つ）。debug に出す。世界（Sim）へは渡さない。
        self.update_ring, self.render_ring = PerfRing(UPDATE_RING), PerfRing(RENDER_RING)
        # 全部をためる測り方は、検証の口があるときだけ。慣らしは、外から渡された値（デスクトップ版は0）。世界（Sim）へは渡さない。
        self.meter = PerfMeter(probe.warmup_ticks if probe is not None else 0) if self.checked else None
        self.cycle_start_s = None  # 前の draw() の後の、最初の更新の始まり（秒）。全部をためる測り方へ渡す。更新が、まだ無ければ None
        # 入力の跡も、外から頼まれたときだけ取る。世界（Sim）へは渡さない。
        self.trace = InputTrace(probe.trace_max) if probe is not None and probe.trace_max >= 1 else None
        # 台本。デスクトップ版は環境変数から、ブラウザ版は外から渡す値から。無ければ、入力アダプタから読む。
        self.script = run_config.script if run_config is not None else probe.script if probe is not None else None
        self.script_reads = 0  # 台本から入力フレームを作った回数
        self.frame = NEUTRAL  # 直近の入力フレーム（画面の状態へ渡したもの。離すまで0は、掛かっていない）。debug に出す
        fast = run_config is not None and run_config.driver == "flip"
        pyxel.init(
            SCREEN_W,
            SCREEN_H,
            title=TITLE,
            fps=FAST_FPS if fast else TICK_HZ,  # 更新1回が1 tick
            quit_key=pyxel.KEY_NONE,  # Escで終了させない。ブラウザ版で終了すると戻れない
            capture_sec=0,  # 画面の録画は切る。既定のままだと直近10秒分の画面を常に持つ
            headless=run_config is not None,
        )
        pyxel.integer_scale(True)  # 拡大は整数倍にする
        self.adapter = PyxelInput(pyxel)  # 入力アダプタ。割り当ての表の名前を、ここ（起動時）で全部引く
        self.triggers = TriggerReader(js)  # 直読み。デスクトップ版では、いつも None を返す
        self.touch = TouchSteer(js, data.entry("assists", controls.DEFAULT_SET)["touch"])  # スワイプの舵。画面上パッドの出ない端末では、いつも None を返す
        self.touch.watch()
        # 音。要求を作る側と、鳴らす側（チャンネルと音色の準備と、MMLの解析は、ここで済む）。音量は、保存した設定から。
        audio_entry = data.entry("audio", audio_model.DEFAULT_SET)
        self.audio_model = audio_model.AudioModel(audio_model.values_from_entry(audio_entry))
        self.audio = AudioPlayer(pyxel, audio_entry, saved.settings.sfx_volume)
        self.tab = web_bridge.HiddenTab(self.audio.stop_all)  # タブが隠れた合図。その場で、音を止める
        self.tab.watch(js)
        self.gate = RenderGate()
        # 3Dの場面を組む（パレットを当てる、色見本の絵、背景、コースと車のノード）。Pyxelを始めた後に。
        # 判定用の柱と印は、検証の口があるときにだけ作る。時計は、ここから渡す（組むのにかかった時間を、結果に出すため）。
        self.scene = scene
        self.scene.build(probes=self.checked, clock=time.perf_counter)
        self.back = pyxel.Image(SCREEN_W, SCREEN_H)  # 裏画面。3Dと2Dは、ここへ描く。最初の実描画までは、色の番号0（黒）
        self.ticks = 0  # 回した更新の数
        self.renders = 0  # 実描画の回数
        self.replay_ticks = 0  # 再生の音の値を、鳴らす側へ渡した更新の数。結果に出すだけ
        self.done = False
        self.loop = ""  # 実際に入ったループ（"flip" か "run"）。結果ファイルに書く
        self.started_s = time.perf_counter()

    # --- 入力 ---
    def read_frame(self) -> InputFrame:
        """このtickの入力フレームを作る。1 tickに1度だけ呼ぶ。台本があれば台本から（更新の数で引く）、無ければ入力アダプタから。

        debug の切り替えのキーも、ここで読む（入力フレームには入らない。台本のときは、読まない）。
        """
        if self.script is not None:
            self.script_reads += 1
            return self.script.frame_at(self.ticks)
        if self.adapter.debug_pressed():
            self.show_debug = not self.show_debug
        pedals = self.flow.pedals
        direct = self.triggers.read() if pedals == PEDALS_TRIGGER else None  # 直読みは、トリガーで踏む割り当てのときだけ
        swipe = self.touch.read(self.flow.screen == SCREEN_RACE)  # スワイプの舵は、走行の画面でだけ
        return self.adapter.read(self.js is not None, direct, pedals, swipe)

    def input_report(self) -> dict:
        """結果に足す、入力の出どころと、読んだ回数。指定ではなく、実際に読んだ所を書く。

        adapter_reads は入力アダプタ、direct_reads は直読みを呼んだ回数。どちらも、台本のときは0、
        入力アダプタから読むときは回したtickと同じになる（1 tickに1度。直読みは、ペダルの割り当てが trigger のとき）。
        swipe_ticks は、スワイプの舵の値を使ったtickの数（画面上パッドの出ない端末と、台本のときは0）。
        """
        adapter_reads = self.adapter.reads
        if self.script_reads and adapter_reads:
            source = "mixed"
        elif self.script_reads:
            source = "script"
        else:
            source = "adapter" if adapter_reads else "none"
        return {"input_source": source, "adapter_reads": adapter_reads, "direct_reads": self.triggers.reads, "swipe_ticks": self.touch.swipe_ticks}

    # --- 画面の状態と、世界 ---
    def world_report(self) -> dict:
        """結果に足す、いまの画面の名、世界を進めなかった更新の数、世界の要約、世界が実際に使った、車、コース、走らせ方、コース中央へ戻した回数、
        開いているリプレイの要約、再生の音の値を鳴らす側へ渡した更新の数。

        start は、開始の指定と同じ形。渡された値を写さない（写すと、使っていなくても通る）。世界が無ければ、sim、start、recoveries は None。
        replay は、リプレイの画面（と、その操作のメニュー）で終わったときだけ。開いている再生から作る（直前の走り Flow.last_replay を写さない。別の物を
        開いていても、合ってしまう）。replay_ticks は、どの画面で終わっても出す（開かなければ0）。
        """
        flow, session = self.flow, self.flow.session
        opened = flow.replay_screen
        return {
            "screen": flow.screen,
            "held_ticks": flow.held_ticks,
            "sim": None if session is None else session.summary(),
            "start": None if session is None else StartSpec(session.car_id, session.track_id, session.options).as_value(),
            "recoveries": None if session is None else session.recoveries,
            "replay": None if opened is None else opened.summary(),
            "replay_ticks": self.replay_ticks,
        }

    # --- 音 ---
    def sound(self, held_before: int) -> audio_model.AudioFrame:
        """直近の更新の、音の要求。世界を進めた更新は、世界の値から、判定して作る。進めなかった更新（held_ticks が、更新の前の held_before から増えた）は、
        リプレイの、録ってある結論から（判定し直さない）。それも無ければ（メニュー、ポーズ、止まっている再生など）、音なし。

        画面の名では決めない（ポーズを閉じた更新は、画面は走行でも、世界は進まない。前の接触の速さが残っているので、鳴り直す）。
        出来事のうち、渡すのは、変速だけ（周回の出来事も、同じ並びに入っている）。
        リプレイの音の値を渡した更新は、数えておく（結果の replay_ticks。等速で1 tick進んだ再生のtick）。
        """
        if self.flow.held_ticks != held_before:
            heard = self.flow.replay_heard()
            self.replay_ticks += heard is not None
            return self.audio_model.request(heard)
        return self.audio_model.step(audio_model.heard_from(self.flow.session, tuple(event for event in self.flow.events if event.kind in GEAR_EVENTS)))

    def follow_volume(self) -> None:
        """いまの音量を、鳴らす側へ渡す（更新のたびに）。替わった更新では、変速の音を1つ、試しに鳴らす（操作設定の画面では、ほかの音が鳴っていない）。

        試し鳴らしの大きさは、走行中の変速の音と、同じ式と強さで作る。音の要求を作る側の状態は、通さない（音なしの間なので、すぐ切れる）。
        """
        before = self.audio.volume
        self.audio.set_volume(self.flow.sfx_volume)
        if self.audio.volume != before:
            self.audio.sample(audio_model.effect_sound(self.audio_model.values, audio_model.SHIFT, audio_model.SHIFT_STRENGTH))

    # --- 保存 ---
    def storage_report(self) -> dict:
        """結果に足す、保存先の名、保存の往復の結果、知らせの1行。

        notice は、最後に描いた画面の、知らせを持つ表示用の値から取る（アプリが持つ知らせを、直に入れない）。無ければ空。
        画面の状態へ渡し忘れると、ここが空になり、道具（保存先に触れると例外になる筋書き）で落ちる。
        """
        ok, detail = self.storage_check if self.storage_check is not None else (False, "the round trip was not run")
        views = () if self.drawn is None else self.drawn.views
        notice = next((view.notice for _, view in views if hasattr(view, "notice")), "")
        return {"backend": self.storage_name, "ok": ok, "notice": notice, "detail": detail}

    # --- 定義データ ---
    def data_report(self) -> dict:
        """結果に足す、表ごとの件数、警告の数、重ねた試験用データの名（無ければ None）、保存の名前空間。

        namespace は、設定を読んだ保存の口から取る（読み込んだ定義の側の値を、直に入れない）。
        保存の口へ名前空間を渡し忘れると、ここが main になり、道具（試験用データを重ねて回す手順）で落ちる。
        """
        return {"tables": self.data.counts(), "warnings": len(self.data.warnings), "pack": self.data.pack, "namespace": self.store.namespace}

    # --- 毎秒60回 ---
    def update(self) -> None:
        started_s = time.perf_counter()
        if self.boot_s is None and self.boot_started_s is not None:
            self.boot_s = started_s - self.boot_started_s  # 起動にかかった時間。最初の更新で決まる。表示と報告にだけ使う
        frame = self.tab.frame_for(self.flow, self.read_frame())  # タブが隠れていたら、ここでポーズを開くか、再生を止める
        self.frame = frame
        held_ticks = self.flow.held_ticks
        self.flow.step(frame)
        self.audio.step(self.sound(held_ticks))
        self.follow_volume()
        if self.trace is not None:
            self.trace.on_tick(self.ticks, quantize(frame))
        self.gate.on_tick()
        self.ticks += 1
        if self.trace is not None:
            # tick の印。偽のコントローラーが、これを見て予定を進める。
            web_bridge.mark_tick(self.js, self.ticks)
        # 更新1回の時間。処理時間の輪は、いつも。全部をためる測り方は、検証の口があるときだけ。測った値は、世界へ渡さない。
        ended_s = time.perf_counter()
        self.update_ring.add(started_s, ended_s)
        if self.meter is not None:
            self.meter.on_update(started_s, ended_s, self.flow.screen)  # 画面の名は、進めた後の、いちばん上（リプレイを開いた更新は、リプレイに入る）
            if self.cycle_start_s is None:
                self.cycle_start_s = started_s  # 前の draw() の後の、最初の更新
        config = self.run_config
        if config is not None and self.ticks >= config.ticks:
            self.finish_run(config)
        probe = self.probe
        if probe is not None and not self.probe_reported and self.ticks >= probe.ticks:
            self.finish_probe()

    # --- Pyxelが毎周期呼ぶ。実描画は毎秒30回に間引く ---
    def draw(self) -> None:
        # 実時間は見た目の判断（間引き）にだけ使う。世界へは渡さない。
        # 前と後の read_clock_ms() は、間引きへ渡した値と照らすための、別の読み。
        before_ms = self.read_clock_ms()
        gate_ms = time.perf_counter() * 1000.0
        after_ms = self.read_clock_ms()
        if self.gate.should_render(gate_ms):
            self.renders += 1
            started_s = time.perf_counter()
            self.render()
            # 実描画1回の時間。処理時間の輪は、いつも。全部をためる測り方は、検証の口があるときだけ。
            ended_s = time.perf_counter()
            self.render_ring.add(started_s, ended_s)
            if self.meter is not None:
                self.meter.on_render(started_s, ended_s, self.flow.screen)
        # 裏画面を画面へ写すのは毎回。描かない周期でも、Pyxelが性能表示とカーソルを画面に描き足すため。
        pyxel.blt(0, 0, self.back, 0, 0, SCREEN_W, SCREEN_H)
        if self.meter is not None:
            # draw() の呼び出し1回の記し（実描画しなかった呼び出しも）。検証の口があるときだけ。世界へは渡さない。
            # 別に読んだ値は、前と後のうち、近いほう。読みと読みの間で機械に止められると、片方だけが離れる（実測で 2 ms）。
            clock_ms = min(before_ms, after_ms, key=lambda value_ms: abs(value_ms - gate_ms))
            self.meter.on_cycle(gate_ms, clock_ms, self.cycle_start_s, time.perf_counter())
            self.cycle_start_s = None

    def read_clock_ms(self):
        """実時間（ms）。間引きへ渡した値と照らすための、別の読み。検証の口があるときだけ読む（無ければ None）。"""
        return time.perf_counter() * 1000.0 if self.meter is not None else None

    def render(self) -> None:
        """実描画。いま描くものをまとめて、裏画面へ描き、描いたものを覚えておく。画面へ写すのは draw()。"""
        picture = self.picture()
        self.paint(picture)
        self.drawn = picture

    def picture(self) -> Picture:
        """いま描くもの。画面の状態と世界は、読むだけ（何も戻さない）。3Dの絵の値は、画面の状態の、映すもの（Flow.shown()）だけから取る。"""
        views = self.flow.view()
        if self.show_debug:  # 差し替えるのは、走行の画面だけ（リプレイと、メニューでは、何も替わらない）
            views = tuple((SCREEN_DEBUG, self.debug_view(self.flow.session)) if name == SCREEN_RACE else (name, view) for name, view in views)
        canvas = Canvas()
        for name, view in views:
            SCREENS[name](canvas, view)
        return Picture(self.ticks, views, tuple(canvas.commands), self.flow.shown())

    def paint(self, picture: Picture) -> None:
        """裏画面へ、背景 → 3D（根の draw を1回）→ 2Dの描画命令 の順に描く。3Dの絵が無ければ、黒で消す。picture だけから、いつも同じ絵を描く。"""
        shown = picture.shown
        if shown is None:
            self.scene.clear(self.back)
        else:
            self.scene.set_car(shown.car_id)  # 初めての車なら、ここで作る
            self.scene.draw(self.back, shown.view, shown.camera, shown.pose, shown.look)
        execute(picture.commands, self.back)

    def debug_view(self, session) -> DebugView:
        """開発用の表示 debug の値。実描画の回数と、処理時間の値は、表示にだけ使う（世界へは渡さない）。"""
        return DebugView(
            tick=session.tick, renders=self.renders, frame=self.frame, car=car_view(session),
            perf=view_of(self.update_ring, self.render_ring, self.boot_s, self.page_s),
        )

    # --- 判定用の実描画。検証の口があるときだけ、結果を書く直前に呼ぶ ---
    def scene_report(self) -> dict | None:
        """結果に足す、3Dの絵の判定の値（結果の scene。形は tools/scene_reference.py の頭の注）。描いた絵に3Dが無ければ None。

        結果を書くのは、更新の中。残っている裏画面は、周期の中の実描画（draw()）が、1〜2回前の更新の後に描いた絵。
        先に、その実描画が覚えたもの（drawn）で、もう1度描いて、残っていた絵と照らす（stale。1画素も違わないはず。周期の中で、別の姿勢か視点で描くか、
        途中から描かなくなれば、ここで分かる）。何回前の更新のものかも数える（stale_ticks）。1度も描いていなければ、どちらも None。
        その後で、いまの画面の状態で描き直して（ふだんの実描画と同じ道 render()）、その絵と、2Dの描画命令の矩形を、判定用の実描画（Scene.judge）へ渡す。
        判定へ渡す値は、描いた値の写しでなく、画面の状態（Flow.shown()）から、あらためて引く。リプレイの画面で終わっても、同じ。
        判定の後、柱と印は隠れ、コースと車は、見える状態に戻る。
        """
        left, drawn, stale, stale_ticks = render.read_pixels(self.back), self.drawn, None, None
        if drawn is not None:
            self.paint(drawn)
            stale, stale_ticks = render.count_diff(left, render.read_pixels(self.back)), self.ticks - drawn.ticks
        self.render()
        if self.drawn.shown is None:
            return None  # 3Dの絵を描いていない（メニューか、ポーズから操作設定を開いている）。黒い絵を、判定へ渡さない
        shown = self.flow.shown()
        rects = [command.bounds for command in self.drawn.commands]
        judged = self.scene.judge(render.read_pixels(self.back), rects, shown.view, shown.camera, shown.pose, shown.look)
        return {**judged, "stale": stale, "stale_ticks": stale_ticks}

    def scene_stats(self) -> dict:
        """結果に足す、場面が見せている車とコースの id、場面の数（三角形の数、塊の数、組むのにかかった時間、直近に描いた数）、起動にかかった時間（ms）。"""
        spans = {"boot_ms": self.boot_s, "page_ms": self.page_s, "data_ms": self.data_s}
        return {
            "car": self.scene.car.car_id, "track": self.scene.track_id,
            **self.scene.stats, **{name: None if span_s is None else round(span_s * 1000.0, 3) for name, span_s in spans.items()},
        }

    # --- 画面なしで回す口 ---
    def finish_run(self, config: RunConfig) -> None:
        """全tickの後に1度だけ呼ぶ。結果ファイルを書く。"""
        # 画面と裏画面で、色が違う画素の数。裏画面を描き直す前に数える（画面は、直近の draw() が写した絵）。画素は、まとめて読む。
        screen_diff = render.count_diff(render.read_pixels(pyxel.screen), render.read_pixels(self.back))
        scene = self.scene_report()  # 裏画面を、いまの画面の状態で描き直してから、判定用の実描画
        result = {
            "ticks": self.ticks,
            "renders": self.renders,
            **self.world_report(),
            "scene": scene,
            "scene_stats": self.scene_stats(),
            "screen_diff": screen_diff,
            "perf": self.meter.report(),
            "driver": self.loop,  # 指定された経路ではなく、実際に入ったループ
            "audio": self.audio.report(),
            "sfx_volume": self.audio.volume,
            **self.input_report(),
            "storage": self.storage_report(),
            "data": self.data_report(),
            "wall_s": round(time.perf_counter() - self.started_s, 3),
            "python": sys.version.split()[0],
            "pyxel": pyxel.VERSION,
        }
        tmp_path = config.result_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, sort_keys=True)
        os.replace(tmp_path, config.result_path)
        self.done = True
        if config.driver == "run":
            # pyxel.run の中から抜ける。pyxel.quit() は常に終了コード0で終わり、失敗を消すので使わない。
            sys.exit(0)

    # --- ブラウザ版で、外から回すtick数を渡されたときの口 ---
    def finish_probe(self) -> None:
        """決まったtickの後に1度だけ呼ぶ。結果の1行と完了の合図をコンソールへ出す。終了はしない。"""
        self.probe_reported = True
        scene = self.scene_report()  # 裏画面を、いまの画面の状態で描き直してから、判定用の実描画
        result = {
            "ticks": self.ticks,
            "renders": self.renders,
            **self.world_report(),
            "scene": scene,
            "scene_stats": self.scene_stats(),
            "warmup_ticks": self.probe.warmup_ticks,
            "perf": self.meter.report(),
            "audio": self.audio.report(),
            "sfx_volume": self.audio.volume,
            **self.input_report(),
            "storage": self.storage_report(),
            "data": self.data_report(),
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "pyxel": pyxel.VERSION,
        }
        if self.trace is not None:
            result["inputs"] = self.trace.report()  # 入力の跡
        web_bridge.emit_result(self.js, result)

    def run(self) -> None:
        config = self.run_config
        if config is not None and config.driver == "flip":
            # 自前のループ。デスクトップ版だけで使う（ブラウザ版に pyxel.flip は無い）。
            self.loop = "flip"
            while not self.done:
                self.update()
                self.draw()
                pyxel.flip()
            return
        self.loop = "run"
        pyxel.run(self.update, self.draw)


def main() -> None:
    boot_started_s = time.perf_counter()  # アプリの起動の始まり。debug の BOOT は、ここから、最初の更新まで
    js = web_bridge.browser_js(sys.platform)  # デスクトップ版では None
    # ブラウザ版だけ：ページを開いてから、ここまでの時間（debug の PAGE）。デスクトップ版では None。
    page_s = web_bridge.page_elapsed_s(js)
    # 保存先を選ぶ。ブラウザ版は、ここで試し書きをする。デスクトップ版は、どの起動でも CP_SAVE_DIR を読む
    # （巡回の口でも読む。相対パスは、ここで ValueError）。
    selected = storage_select.select(js, os.environ)
    # 定義データを読んで、読み込み検査を通す。問題があれば、全部を並べた例外（DataError）で、ここで止まる（巡回の口でも読む）。
    # デスクトップ版は、どの起動でも CP_DATA_PACK を読む（試験用データを重ねる。置き場が無ければ、ここで ValueError）。
    data_started_s = time.perf_counter()
    data = data_files.load(os.environ, js)
    data_s = time.perf_counter() - data_started_s  # 読むのと検査にかかった時間（結果の scene_stats の data_ms）
    # 設定と操作設定を読み書きする保存の口。名前空間は、読み込んだ定義から取る（試験用データを重ねている間は pack_<名>。ふだんの保存に触れない）。
    store = SaveStore(selected.backend, data.save_namespace)
    saved = profile.load_all(store, default_controls(data))
    # 開始の指定。検証の口から渡されていれば、それ（その走行で始まる）。無ければ None（タイトルで始まる）。
    run_config, probe = read_run_config(os.environ), web_bridge.read_probe(js)
    start = run_config.start if run_config is not None else probe.start if probe is not None else None
    # 3Dの場面。ここでは、作るだけ（Pyxelの物は、Pyxelを始めた後に、アプリか、巡回の口が、build() で組む）。コースと、始めに見せる車は、
    # 開始の指定か、アプリの既定のもの（車は、走行へ入るときに、選んだ車へ替わる）。
    first = start if start is not None else default_start(saved.settings, saved.controls)
    scene = render.Scene(pyxel, data, first.car, first.track)
    # 巡回の口。デスクトップ版で、CP_TOUR があるときだけ。ブラウザ版では読まない。
    tour_config = tour.read_config(os.environ) if js is None else None
    if tour_config is not None:
        tour.run(pyxel, tour_config, scene)
        # pyxel.quit() は常に終了コード0で終わり、失敗を消すので使わない。
        sys.exit(0)
    App(selected, data, scene, start, store, saved, run_config, probe, js, boot_started_s, page_s, data_s).run()
