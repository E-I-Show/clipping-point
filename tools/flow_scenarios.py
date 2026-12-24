"""画面を進める筋書き。タイトルから始めて、画面の操作で、走行、ポーズ、リザルトを通る。道具 run（--scenario flow_drive、flow_menu）が、アプリに通す。

指紋の筋書き（tools/fingerprint.py の SCENARIOS）とは、別の表。指紋の写しには、書かない（見るのは、世界の式ではなく、アプリが画面を進める道）。
開始の指定は、アプリへ渡さない。台本は、筋書きごとのファイル（tools/input_script_flow_drive.json、input_script_flow_menu.json）。
  flow_drive  タイトル → 選択（車を2つ右、MT、アシストOFF）→ 走行（決定の Z を押し続けている間は、進まない → 離して踏み直す → 上げる → 左へ寄る）
              → ポーズ → RETURN TO TRACK → 踏み直して、上げる、で終わる。後方追従のまま。
              見るもの：選んだ車、変速、アシストが世界に届く、選んだ車が3Dに出る、離すまで0、MTの上げる、コース中央へ戻る。
  flow_menu   タイトル → 選択（既定のまま）→ 走行 → ポーズ → FINISH → リザルト → AGAIN → 走行 → ポーズ → RESTART → 走行 → ポーズ（ポーズのボタンで開いて、
              閉じる。アクセルは踏んだまま）→ 視点を替える → ポーズ → OPTIONS（THROTTLE CURVE を1つ右、SFX VOLUME を1つ左）→ 閉じる → RESUME → 走行、で終わる。
              バンパー。
              見るもの：画面の移り変わり、RESTART が新しい世界で始まる、ポーズが世界を止める、視点の切り替え、替えた操作設定が、いまの世界、保存、音量へ届く。
              AGAIN の世界は、RESTART で消えるので、世界の要約では見えない（鳴らした音の数には入る。中身は tests/test_flow.py が見る）。
              操作設定は、最後の RESTART より後で替える（前に替えると、新しい世界が、替えた値で作られるので、差し替え（Sim.set_options()）を、1度も通らない）。
              替えた後のアクセルは、半端な量で踏む（いっぱいでは、応答カーブの段階が、値に出ない）。
1本にまとめない。まとめると、最後の RESTART で世界が新しくなり、変速と戻した回数が0に戻って、途中の誤りが見えない。バンパーは、車を描かないので、
選んだ車が3Dに出ているかも見えない。
期待する値は、アプリと同じ画面の状態（cp_core/flow.py の Flow）を通さずに作る（同じ誤りを、写さないため）：
  終わりの画面、世界を進めなかった更新の数、世界のtick、戻した回数、変速の回数、視点、開始の指定は、下の表に、数で書く。
  世界の要約は、世界を直に回して作る（reference()）。どの更新で世界が進み、どこまで離すまで0が掛かり、どこで中央へ戻し、どこで操作設定を差し替えるかは、
  表の parts に、更新の番号と印で書く。差し替えた後の走らせ方は、表の end_options（世界が終わりに使っている値。結果の start を、これと照らす）。
  音の数え（アプリの結果の audio の参照）は、手放した世界の分も要るので、終わりより前の世界の進み方も、同じ形で、表の earlier に書く。試し鳴らしの数は samples。
  終わりに、ふつうの保存の名前空間にあるはずの鍵と値は、表の saved に、数と字で書く（決定した値か、操作設定を閉じた時の値が、読んだ値と違う鍵だけ、書かれる）。
番号は、台本を、1つずつ数えて書いた。台本を変えたら、数え直す（テスト tests/test_flow_scenarios.py が、台本の区間と照らす）。
"""
from dataclasses import dataclass, field, replace
from pathlib import Path

import input_reference
from _common import TOOLS

from cp_core import camera  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.options import TRANSMISSION_MT, RunOptions, StartSpec  # noqa: E402

RETURN = "return"  # parts の印：コース中央へ戻す
CHANGE = "change"  # parts の印：操作設定を、end_options に差し替える
MARKS = (RETURN, CHANGE)


@dataclass(frozen=True)
class FlowScenario:
    """画面を進める筋書き。"""

    name: str
    script: Path  # 台本のファイル。回すtick数は、台本の合計
    start: StartSpec  # 終わりの世界を作る、車、コース、走らせ方（アプリへは、渡さない）
    # 終わりの世界が、どう進むか。(始めの更新, 次の更新（入らない）, 離すまで0が終わる更新) と、印（RETURN、CHANGE）の並び。離すまで0の間は、アクセルの
    # デジタル値を0とみなす
    parts: tuple
    held_ticks: int  # 世界を進めなかった、更新の数（どの世界でも。タイトルからの全部）
    sim_ticks: int  # 終わりの世界のtick
    recoveries: int  # コース中央へ戻した回数
    shifts: int  # 変速の回数
    view: str  # 終わりの視点
    # 走行の下限と同じ形（tools/fingerprint.py の floor_problems() が読む）
    floors: tuple = ()
    screen: str = "race"  # 終わりの画面
    # 終わりより前の世界（手放した世界）の進み方。世界ごとに、parts と同じ形。音の数え（tools/audio_reference.py）は、アプリが鳴らした全部の世界の分なので、要る
    earlier: tuple = ()
    # 終わりに、ふつうの保存の名前空間（main。試験用データを重ねた回は pack_<名>）にあるはずの、全部の鍵。{鍵: (形式バージョン, 本体のJSONを読んだ値)}。
    # 空なら、1つも無いはず
    saved: dict = field(default_factory=dict)
    end_options: RunOptions | None = None  # 終わりの世界が、使っているはずの走らせ方（CHANGE の後の値）。None なら、start のまま（途中で差し替えない）
    samples: int = 0  # 音量の、試し鳴らしの数

    @property
    def end_start(self) -> StartSpec:
        """終わりの世界が、使っているはずの、車、コース、走らせ方（結果の start の期待）。"""
        return self.start if self.end_options is None else replace(self.start, options=self.end_options)

    @property
    def sfx_volume(self) -> int:
        """終わりに、鳴らす側が使っているはずの音量。保存にあるはずの値（設定が書かれないはずの筋書きは、アプリの既定）。"""
        return self.saved["settings"][1]["sfx_volume"] if "settings" in self.saved else input_reference.APP_SFX_VOLUME


# 選んだ値：3台目の車（シロガネ）、MT、アシストOFF。
CHOSEN = replace(
    input_reference.app_start(), car="shirogane",
    options=replace(input_reference.app_start().options, assist=False, transmission=TRANSMISSION_MT),
)
SCENARIOS = (
    FlowScenario(
        "flow_drive", TOOLS / "input_script_flow_drive.json", CHOSEN,
        # 36 で走行に入り、Z を押し続けたまま75まで。228 でポーズ、239 で RETURN TO TRACK を選び、Z を押し続けたまま268まで。
        ((37, 228, 76), RETURN, (240, 403, 269)),
        held_ticks=49, sim_ticks=354, recoveries=1, shifts=2, view=camera.CHASE,
        floors=(
            ("lateral_mm", ">=", -20), ("lateral_mm", "<=", 20),  # 中央へ戻した後は、まっすぐ走る（戻す前は、中央の左、約4.1 m）
            ("odometer_mm", ">=", 25_900),  # 走った距離（踏み直して、進んでいる）。仮の値：いまの値 28.8 m の、およそ9割。車の値を合わせて、満たさなくなった時に、置き直す
        ),
        # 36 で選択を決めたときに、MT とアシストOFFが、設定に入る。操作設定は、替えていないので、書かれない。
        saved={"settings": (2, {"sfx_volume": 8, "bgm_volume": 8, "transmission": "MT", "assist": False, "view": "chase", "race_serial": 0, "drift_camera": True})},
    ),
    FlowScenario(
        "flow_menu", TOOLS / "input_script_flow_menu.json", input_reference.app_start(),
        # 142 で RESTART を選んで、新しい世界。185 でポーズ、208 で閉じる（この間も、アクセルは踏んだまま）。221 で視点を替える（世界は進む）。274 でポーズ、
        # 291 で OPTIONS、320 で THROTTLE CURVE を右、340 で SFX VOLUME を左、344 で閉じる（ここで差し替わる）。349 で RESUME。
        ((143, 185, 143), (209, 274, 209), CHANGE, (350, 412, 350)),
        held_ticks=159, sim_ticks=169, recoveries=0, shifts=0, view=camera.BUMPER,
        # 11 で選択を決めて、1つ目の世界。64 でポーズ、85 で FINISH。96 で AGAIN を決めて、2つ目の世界。129 でポーズ。
        earlier=(((12, 64, 12),), ((97, 129, 97),)),
        # 11 で決めた選択は、既定のままなので、何も書かれない。書かれるのは、344 で操作設定を閉じた時：音量と、その時の視点と、段階。
        saved={
            "settings": (2, {"sfx_volume": 7, "bgm_volume": 8, "transmission": "AT", "assist": True, "view": "bumper", "race_serial": 0, "drift_camera": True}),
            "controls": (1, {"analog_levels": [3, 3, 3, 3, 3, 2, 3, 3], "digital_levels": [4, 3, 4, 3, 3, 3, 3, 3], "pedals": "trigger"}),
        },
        end_options=replace(input_reference.app_start().options, analog_levels=(3, 3, 3, 3, 3, 2, 3, 3)),
        samples=1,
    ),
)


def scenario_named(name: str):
    """名の筋書き。無ければ None。"""
    return next((scenario for scenario in SCENARIOS if scenario.name == name), None)


def reference(scenario: FlowScenario, script, pack=None, listener=None) -> dict:
    """終わりの世界の要約の、参照。画面の状態を通さずに、世界を直に回す。script は、検査済みの台本。pack は、重ねる試験用データの名。

    listener（tools/audio_reference.py の Listener）を渡せば、前の世界も含めて、更新の順に、音の要求を数えさせる（世界を進めなかった更新は、音なし）。
    """
    done = 0  # ここまでの更新は、済んだ
    for parts in (*scenario.earlier, scenario.parts):
        sim = input_reference.make_sim(0, pack, scenario.start)
        for part in parts:
            if part == RETURN:
                sim.return_to_center()
                continue
            if part == CHANGE:
                sim.set_options(scenario.end_start.options)
                continue
            first, end, free = part
            if listener is not None:
                listener.skip(first - done)
            for tick in range(first, end):
                frame = script.frame_at(tick)
                input_reference.advance(sim, replace(frame, throttle_digital=0) if tick < free else frame, listener)
            done = end
    return sim.summary()
