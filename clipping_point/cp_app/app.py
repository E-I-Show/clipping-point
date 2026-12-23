"""起動とメインループ。決まりは docs/design/overview.md の「メインループ」。

1回の周期：入力を1度だけ読む → 更新（1 tick）→ 描画の番なら裏画面に描く → 裏画面を画面へ写す（毎回）。
入力フレームは、1 tickに1度だけ作る。台本があれば台本から、無ければ入力アダプタ（cp_app/input_pyxel.py）から。
ブラウザ版のトリガーは、直読み（cp_app/input_web.py）を先に試す。台本があるときは、入力アダプタも直読みも呼ばない。
実描画（render()）の順：背景 → 3D（根の draw を1回。背景を消さない設定）→ 2Dの描画命令 → （draw() が）裏画面を画面へ写す。
Pyxelの描画関数を呼ぶ所は、3つに分ける。背景と3Dは cp_app/render.py（Scene.draw）、2Dの描画命令の実行は cp_app/canvas_pyxel.py、
裏画面を画面へ写すのは、ここ（draw()）。ここでは、ほかの描画関数を直に呼ばない。
2Dの絵は必ず cp_ui の描画命令（Canvas）を通し、画面の組み立ては cp_ui.screens に置く。
描く画面は、画面の状態（cp_core.flow）のいまの画面の名で、画面の登録（cp_ui.screens の SCREENS）を引いて決める。
ファイルを読むときは、必ず Path(__file__) を基準にする（pyxel.init が作業ディレクトリを変える）。

3Dの場面（cp_app/render.py の Scene）は、main() が作って、アプリと、巡回の口へ渡す。Pyxelの物は、Pyxelを始めた後に、Scene.build() で組む
（パレットを当てる、色見本の絵、背景、コースと車のノード）。描くのは、世界の車の姿勢（cp_core/camera.py の CarPose）と、車の見た目（舵、車輪の回転、
ブレーキランプ、車体の揺れ。cp_core/car_shape.py の CarLook）。どちらの値も、描くたびに、世界から作る。3Dの描画は、世界へ、何も戻さない。
視点は、いつも後方追従（場面は、バンパーの視点も持つ。替えるボタンは、まだ無い）。

処理時間。更新1回と実描画1回の時間と、毎秒の回数は、ふつうの起動でも、直近の分だけ測って（cp_app/perf.py の処理時間の輪）、仮の表示に出す。
起動にかかった時間は、2つ出す。BOOT は、main() の始まりから、最初の更新まで（デスクトップ版もブラウザ版も）。PAGE は、ブラウザ版だけ、
ページを開いてから、main() が始まるまで（ブラウザの時計。cp_app/web_bridge.py を通して読む）。測った値は、世界へ渡さない。

画面なしで回す口（tools/run.py が使う）。環境変数が無ければ普通に起動する。ブラウザ版には環境変数が無い。
  CP_SMOKE=<結果ファイル（JSON）の絶対パス>   あれば画面なしで回し、決まったtickで終わる
  CP_SMOKE_TICKS=<回すtick数>                既定は120
  CP_SMOKE_DRIVER=flip|run                   flip：自前のループ（速い）。run：pyxel.run（本番と同じ経路）
  CP_SMOKE_SCRIPT=<台本（JSON）の絶対パス>    あれば、入力フレームを台本から作る。CP_SMOKE があるときだけ読む
  CP_SMOKE_START=<開始の指定（JSONの文）>      あれば、その車、コース、走らせ方で始める（形は cp_core/options.py）。CP_SMOKE があるときだけ読む。
                                             無ければ、アプリの既定（下の「開始の指定」）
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
                                                    draw() の呼び出しごとに、間引きへ渡した時刻と、同じ時計を別に読んだ値などを残し、
                                                    結果の perf の cycles に入れる（形は cp_app/perf.py。読むのは tools/frame_rate.py）
  保存の往復                                        下の「保存」
  判定用の実描画（scene_report()）                  結果を書く直前に、裏画面を、いまの世界で描き直し、判定用の柱と印を置いて、別の絵へ4枚描いて、
                                                    画素を数える（cp_app/render.py の Scene.judge）。結果の scene に入れる。形と確かめは tools/scene_reference.py。
                                                    柱と印と、判定用の絵は、検証の口があるときにだけ作る（Scene.build(probes=self.checked)）
結果の scene_stats には、場面を組んだときの数（三角形の数、塊の数、組むのにかかった時間）、直近に描いた数、起動にかかった時間、
定義データを読んで検査するのにかかった時間（data_ms）を入れる（報告のための値。線で見るのは、ブラウザ版の data_ms だけ）。

保存。保存先は、起動時に main() が選ぶ（cp_app/storage_select.py）。ブラウザ版は localStorage（試し書きが通らなければメモリ）。
デスクトップ版は、どの起動でも次の環境変数を読む。相対パスは、起動時に ValueError。
  CP_SAVE_DIR=<保存のファイルの置き場の絶対パス>   あればファイル、無ければメモリ（保存は残らない）
起動時に main() が、定義データの後に、設定を読み込む（壊れた値の退避と、既定値での書き直しを含む。巡回の口でも読む）。3Dの場面と世界を作るより前
（アシストのONとOFFが、開始の指定の既定に入るため）。設定を変える画面が、まだ無いので、保存はしない。
知らせの1行（保存先を切り替えた、保存が読めない）は、仮の表示に出す。一度に出すのは、多くて1つ（保存先の切り替えが先）。
保存の往復（cp_core/profile.py の selfcheck。名前空間 selfcheck）は、検証の口（CP_SMOKE、window.CP_PROBE）のときだけ回し、
結果の storage に {backend, ok, notice, detail} を入れる。notice は、最後に組み立てた表示用の値から取る。

定義データ。起動時に main() が、保存先を選んだ後に読んで、読み込み検査を通す（cp_app/data_files.py と cp_core/datadefs.py）。
問題があれば、全部を並べた例外（DataError）で止まる。デスクトップ版もブラウザ版も、巡回の口でも読む。
デスクトップ版は、どの起動でも次の環境変数を読む。ブラウザ版は読まない。
  CP_DATA_PACK=<試験用データの名>   あれば、testpacks/<名>/ を重ねる。置き場が無い、空、名の字が違う、は起動時に ValueError
重ねている間、設定を読む保存の口の名前空間は pack_<名>（main の代わり）。保存の往復の名前空間（selfcheck）は、そのまま。
結果の data に {tables, warnings, pack, namespace} を入れる。namespace は、設定を読んだ保存の口（SaveStore.namespace）から取る。

開始の指定（車、コース、走らせ方。cp_core/options.py の StartSpec）。検証の口から渡されていれば、それ。無ければ、アプリの既定（default_start()）：
車とコースは、ここの定数（CAR_ID、TRACK_ID）、アシストは保存した設定、調整項目の段階は定義データの既定、ペダルの割り当ては TRIGGER。
main() が1度だけ決めて、世界と3Dの場面を、同じ1つの値から作る。結果の start には、世界が実際に使った値を入れる（start_report()）。
世界（Sim）は、読み込んだ定義と、開始の指定から作る。Pyxelを始める前に作る（無い id は、分かる文の例外で、ここで止まる）。仮の表示には、車の値（速度、ギア、回転数、位置、路面の種類）を2行で出す。
車の値は、世界の状態から、cp_core.flow の car_view() が作る（ここでは、小数を丸めない）。
"""
import json
import os
import sys
import time
from dataclasses import dataclass

import pyxel

from cp_core import camera, car_shape, controls, input_script, profile
from cp_core.fixed_loop import TICK_HZ, RenderGate
from cp_core.flow import Flow, PlaceholderView, car_view
from cp_core.input_frame import NEUTRAL, InputFrame, quantize
from cp_core.options import PEDALS_TRIGGER, RunOptions, StartSpec, start_from_value
from cp_core.sim import Sim
from cp_core.storage import SaveStore
from cp_ui.canvas import SCREEN_H, SCREEN_W, Canvas
from cp_ui.screens import SCREENS, TITLE

from . import data_files, render, storage_select, tour, web_bridge
from .canvas_pyxel import execute
from .input_pyxel import PyxelInput
from .input_trace import InputTrace
from .input_web import TriggerReader
from .perf import RENDER_RING, UPDATE_RING, PerfMeter, PerfRing, view_of

DRIVERS = ("flip", "run")
# 速い経路だけ、Pyxelの周期を上げて実時間の待ちを縮める。世界は fps を読まないので、結果は変わらない。
FAST_FPS = 1000
# 割り切り：世界の種は、いつも0。乱数を引く所が、まだ無い（AIのばらつきは段3）。
# レースを作る段3で、レースの通し番号と設定から決める形に見直す。
WORLD_SEED = 0
# 割り切り：既定の車とコースは、いつも、この id（カザネと、アカネ・ショート）。選ぶ画面が、まだ無い。
# 仮の選択の画面を作る段1の「仮の画面とタイムアタック、MT」の区切りで、選んだ id を渡す形に見直す。道具の側の期待する値（tools/input_reference.py の
# APP_CAR_ID、APP_TRACK_ID）と、同じ値にする。
CAR_ID = "kazane"
TRACK_ID = "akane_short"


@dataclass(frozen=True)
class RunConfig:
    """画面なしで回すときの指定（結果ファイル、tick数、回す経路、台本、開始の指定）。"""

    result_path: str
    ticks: int
    driver: str
    script: input_script.InputScript | None = None  # 台本。無ければ、入力アダプタから読む
    start: StartSpec | None = None  # 開始の指定。無ければ、アプリの既定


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


def default_start(data, settings: profile.Settings) -> StartSpec:
    """開始の指定が渡されていないときの、アプリの既定。data は、読み込んだ定義。settings は、保存した設定。

    割り切り：アシストのほかは、いつも同じ値。調整項目の段階とペダルの割り当ては、まだ保存する項目に無い（段1の「操作設定」の区切りで見直す）。
    """
    analog, digital = controls.preset_levels(data.entry("assists", controls.DEFAULT_SET))
    return StartSpec(CAR_ID, TRACK_ID, RunOptions(assist=settings.assist, analog_levels=analog, digital_levels=digital, pedals=PEDALS_TRIGGER))


class App:
    def __init__(
        self, selected: storage_select.Selected, data, scene: render.Scene, start: StartSpec, store: SaveStore, loaded: profile.Loaded,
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
        # 世界。読み込んだ定義と、開始の指定（車、コース、走らせ方）から作る（定義は、世界が、ここで1度だけ引く）。無い id は、分かる文の例外で、
        # ここで止まる。ペダルの割り当ては、世界の持つ走らせ方から引く（read_frame()）。
        self.sim = Sim(WORLD_SEED, data, start.car, start.track, start.options)
        # 保存。設定は、main() が読み込んである（loaded）。壊れた値の退避と、既定値での書き直しは、読み込みの中で済んでいる。
        self.storage_name = selected.name  # 保存先の名。結果に入れる
        self.store = store  # 設定を読んだ保存の口
        self.settings = loaded.settings  # 設定。使う所は、いまは、アシストだけ（default_start()）。視点、変速、音は、作る区切りで足す
        # 知らせの1行。一度に出すのは、多くて1つ。保存先の切り替えを先にする。仮の表示に出す。
        self.notice = selected.notice or loaded.notice
        # 保存の往復は、検証の口のときだけ回す（名前空間 selfcheck。ふつうの鍵には触れない）。返るのは (通ったか, 失敗の理由)。
        self.storage_check = profile.selfcheck(selected.backend) if self.checked else None
        self.view = None  # 最後に組み立てた表示用の値。結果の知らせは、ここから取る
        self.canvas = None  # 最後に実行した描画命令（Canvas）。判定用の実描画が、2Dの描画命令の矩形を、ここから引く
        # 処理時間の輪。ふつうの起動でも回す（直近の分だけを持つ）。仮の表示に出す。世界（Sim）へは渡さない。
        self.update_ring, self.render_ring = PerfRing(UPDATE_RING), PerfRing(RENDER_RING)
        # 全部をためる測り方は、検証の口があるときだけ。慣らしは、外から渡された値（デスクトップ版は0）。世界（Sim）へは渡さない。
        self.meter = PerfMeter(probe.warmup_ticks if probe is not None else 0) if self.checked else None
        self.cycle_start_s = None  # 前の draw() の後の、最初の更新の始まり（秒）。全部をためる測り方へ渡す。更新が、まだ無ければ None
        # 入力の跡も、外から頼まれたときだけ取る。世界（Sim）へは渡さない。
        self.trace = InputTrace(probe.trace_max) if probe is not None and probe.trace_max >= 1 else None
        # 台本。デスクトップ版は環境変数から、ブラウザ版は外から渡す値から。無ければ、入力アダプタから読む。
        self.script = run_config.script if run_config is not None else probe.script if probe is not None else None
        self.script_reads = 0  # 台本から入力フレームを作った回数
        self.frame = NEUTRAL  # 直近の入力フレーム。仮の表示に出す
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
        self.flow = Flow()  # 画面の状態。いまの画面の名を持つ
        self.gate = RenderGate()
        # 3Dの場面を組む（パレットを当てる、色見本の絵、背景、コースと車のノード）。Pyxelを始めた後に。
        # 判定用の柱と印は、検証の口があるときにだけ作る。時計は、ここから渡す（組むのにかかった時間を、結果に出すため）。
        self.scene = scene
        self.scene.build(probes=self.checked, clock=time.perf_counter)
        self.back = pyxel.Image(SCREEN_W, SCREEN_H)  # 裏画面。3Dと2D（仮の表示）は、ここへ描く。最初の実描画までは、色の番号0（黒）
        self.ticks = 0  # 回した更新の数
        self.renders = 0  # 実描画の回数
        self.done = False
        self.loop = ""  # 実際に入ったループ（"flip" か "run"）。結果ファイルに書く
        self.started_s = time.perf_counter()

    # --- 入力 ---
    def read_frame(self) -> InputFrame:
        """このtickの入力フレームを作る。1 tickに1度だけ呼ぶ。台本があれば台本から、無ければ入力アダプタから。"""
        if self.script is not None:
            self.script_reads += 1
            return self.script.frame_at(self.sim.tick)
        pedals = self.sim.options.pedals
        direct = self.triggers.read() if pedals == PEDALS_TRIGGER else None  # 直読みは、トリガーで踏む割り当てのときだけ
        return self.adapter.read(self.js is not None, direct, pedals)

    def input_report(self) -> dict:
        """結果に足す、入力の出どころと、読んだ回数。指定ではなく、実際に読んだ所を書く。

        adapter_reads は入力アダプタ、direct_reads は直読みを呼んだ回数。どちらも、台本のときは0、
        入力アダプタから読むときは回したtickと同じになる（1 tickに1度。直読みは、ペダルの割り当てが trigger のとき）。
        """
        adapter_reads = self.adapter.reads
        if self.script_reads and adapter_reads:
            source = "mixed"
        elif self.script_reads:
            source = "script"
        else:
            source = "adapter" if adapter_reads else "none"
        return {"input_source": source, "adapter_reads": adapter_reads, "direct_reads": self.triggers.reads}

    # --- 開始の指定 ---
    def start_report(self) -> dict:
        """結果に足す、世界が実際に使った、車、コース、走らせ方（開始の指定と同じ形）。渡された値を写さない（写すと、使っていなくても通る）。"""
        return StartSpec(self.sim.car_id, self.sim.track_id, self.sim.options).as_value()

    # --- 保存 ---
    def storage_report(self) -> dict:
        """結果に足す、保存先の名、保存の往復の結果、知らせの1行。

        notice は、最後に組み立てた表示用の値から取る（アプリが持つ知らせを、直に入れない）。
        表示用の値へ渡し忘れると、ここが空になり、道具（保存先に触れると例外になる筋書き）で落ちる。
        """
        ok, detail = self.storage_check if self.storage_check is not None else (False, "the round trip was not run")
        notice = self.view.notice if self.view is not None else ""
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
        frame = self.read_frame()
        self.frame = frame
        self.sim.step(frame)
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
            self.meter.on_update(started_s, ended_s)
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
                self.meter.on_render(started_s, ended_s)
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
        """実描画。裏画面へ、背景 → 3D（根の draw を1回）→ 2Dの描画命令 の順に描く。画面へ写すのは draw()。"""
        canvas = Canvas()
        # 表示用の値。実描画の回数と、処理時間の値は、表示にだけ使う（世界へは渡さない）。車の値は、世界の状態から作る。
        view = PlaceholderView(self.sim.tick, self.renders, self.frame, self.notice, car_view(self.sim), view_of(self.update_ring, self.render_ring, self.boot_s, self.page_s))
        self.view = view
        SCREENS[self.flow.screen](canvas, view)
        # 背景と3D。世界の車の姿勢（位置、路面の高さ、向き、傾き）と、見た目（舵、回転、ランプ、揺れ）を、後方追従の視点で描く。
        # 世界は、読むだけ（何も戻さない）。
        self.scene.draw(self.back, camera.CHASE, camera.car_pose_of(self.sim), self.car_look())
        execute(canvas.commands, self.back)
        self.canvas = canvas

    def car_look(self) -> car_shape.CarLook:
        """いまの世界の、車の見た目。ふだんの実描画と、判定用の実描画が、どちらもここから取る（別に作ると、食い違う）。"""
        return car_shape.car_look_of(self.sim, self.scene.shape)

    # --- 判定用の実描画。検証の口があるときだけ、結果を書く直前に呼ぶ ---
    def scene_report(self) -> dict:
        """結果に足す、3Dの絵の判定の値（結果の scene。形は tools/scene_reference.py の頭の注）。

        結果を書くのは、更新の中。裏画面は、1〜2 tick前の世界の絵なので、先に、いまの世界で描き直す（ふだんの実描画と同じ道 render()）。
        その絵と、2Dの描画命令の矩形を、描き直したのと同じ視点で、判定用の実描画（Scene.judge）へ渡す。判定の後、柱と印は隠れ、コースと車は、見える状態に戻る。
        描き直す前の裏画面（周期の中の実描画 draw() が描いた絵）も読んで渡す（結果の stale。周期の中で描いていなければ、ここで分かる）。
        """
        before = render.read_pixels(self.back)
        self.render()
        rects = [command.bounds for command in self.canvas.commands]
        return self.scene.judge(render.read_pixels(self.back), rects, camera.CHASE, camera.car_pose_of(self.sim), self.car_look(), before)

    def scene_stats(self) -> dict:
        """結果に足す、場面の数（三角形の数、塊の数、組むのにかかった時間、直近に描いた数）と、起動にかかった時間（ms）。"""
        spans = {"boot_ms": self.boot_s, "page_ms": self.page_s, "data_ms": self.data_s}
        return {**self.scene.stats, **{name: None if span_s is None else round(span_s * 1000.0, 3) for name, span_s in spans.items()}}

    # --- 画面なしで回す口 ---
    def finish_run(self, config: RunConfig) -> None:
        """全tickの後に1度だけ呼ぶ。結果ファイルを書く。"""
        # 画面と裏画面で、色が違う画素の数。裏画面を描き直す前に数える（画面は、直近の draw() が写した絵）。画素は、まとめて読む。
        screen_diff = render.count_diff(render.read_pixels(pyxel.screen), render.read_pixels(self.back))
        scene = self.scene_report()  # 裏画面を、いまの世界で描き直してから、判定用の実描画
        result = {
            "ticks": self.ticks,
            "renders": self.renders,
            "sim": self.sim.summary(),
            "scene": scene,
            "scene_stats": self.scene_stats(),
            "screen_diff": screen_diff,
            "perf": self.meter.report(),
            "driver": self.loop,  # 指定された経路ではなく、実際に入ったループ
            "start": self.start_report(),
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
        scene = self.scene_report()  # 裏画面を、いまの世界で描き直してから、判定用の実描画
        result = {
            "ticks": self.ticks,
            "renders": self.renders,
            "sim": self.sim.summary(),
            "scene": scene,
            "scene_stats": self.scene_stats(),
            "warmup_ticks": self.probe.warmup_ticks,
            "perf": self.meter.report(),
            "start": self.start_report(),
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
    boot_started_s = time.perf_counter()  # アプリの起動の始まり。仮の表示の BOOT は、ここから、最初の更新まで
    js = web_bridge.browser_js(sys.platform)  # デスクトップ版では None
    # ブラウザ版だけ：ページを開いてから、ここまでの時間（仮の表示の PAGE）。デスクトップ版では None。
    page_s = web_bridge.page_elapsed_s(js)
    # 保存先を選ぶ。ブラウザ版は、ここで試し書きをする。デスクトップ版は、どの起動でも CP_SAVE_DIR を読む
    # （巡回の口でも読む。相対パスは、ここで ValueError）。
    selected = storage_select.select(js, os.environ)
    # 定義データを読んで、読み込み検査を通す。問題があれば、全部を並べた例外（DataError）で、ここで止まる（巡回の口でも読む）。
    # デスクトップ版は、どの起動でも CP_DATA_PACK を読む（試験用データを重ねる。置き場が無ければ、ここで ValueError）。
    data_started_s = time.perf_counter()
    data = data_files.load(os.environ, js)
    data_s = time.perf_counter() - data_started_s  # 読むのと検査にかかった時間（結果の scene_stats の data_ms）
    # 設定を読む保存の口。名前空間は、読み込んだ定義から取る（試験用データを重ねている間は pack_<名>。ふだんの保存に触れない）。
    store = SaveStore(selected.backend, data.save_namespace)
    loaded = profile.load_settings(store)
    # 開始の指定。検証の口から渡されていれば、それ。無ければ、アプリの既定。世界と3Dの場面を、この1つの値から作る。
    run_config, probe = read_run_config(os.environ), web_bridge.read_probe(js)
    given = run_config.start if run_config is not None else probe.start if probe is not None else None
    start = given if given is not None else default_start(data, loaded.settings)
    # 3Dの場面。ここでは、作るだけ（Pyxelの物は、Pyxelを始めた後に、アプリか、巡回の口が、build() で組む）。
    scene = render.Scene(pyxel, data, start.car, start.track)
    # 巡回の口。デスクトップ版で、CP_TOUR があるときだけ。ブラウザ版では読まない。
    tour_config = tour.read_config(os.environ) if js is None else None
    if tour_config is not None:
        tour.run(pyxel, tour_config, scene)
        # pyxel.quit() は常に終了コード0で終わり、失敗を消すので使わない。
        sys.exit(0)
    App(selected, data, scene, start, store, loaded, run_config, probe, js, boot_started_s, page_s, data_s).run()
