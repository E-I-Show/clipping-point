"""画面を進める筋書き。タイトルから始めて、画面の操作で、走行、ポーズ、リザルト、リプレイを通る。道具 run（--scenario flow_drive、flow_replay、flow_menu）が、アプリに通す。

指紋の筋書き（tools/fingerprint.py の SCENARIOS）とは、別の表。指紋の写しには、書かない（見るのは、世界の式ではなく、アプリが画面を進める道）。
開始の指定は、アプリへ渡さない。台本は、筋書きごとのファイル（tools/input_script_flow_drive.json、input_script_flow_replay.json、input_script_flow_menu.json）。
  flow_drive  タイトル → 選択（車を2つ右、MT、アシストOFF）→ 走行（決定の Z を押し続けている間は、進まない → 離して踏み直す → 上げる → 左へ寄る）
              → ポーズ → RETURN TO TRACK → 踏み直して、上げる、で終わる。後方追従のまま。
              見るもの：選んだ車、変速、アシストが世界に届く、選んだ車が3Dに出る、離すまで0、MTの上げる、コース中央へ戻る。
  flow_replay タイトル → 選択（車を1つ右、アシストOFF）→ 走行（約8秒。まっすぐ踏んで変速し、右、左、右と切って滑らせる）→ ポーズ → FINISH → リザルト → REPLAY
              → 等速 → 一時停止 → 再生 → 2倍、4倍、等速 → 前の周を2度 → 次の周 → 等速 → 1/2、1/4、巻き戻し → 再生（等速）→ カメラを替える → HUDを出す
              → 操作のメニューを開いて、閉じる → 等速 → 一時停止、で終わる。リプレイの画面のまま。バンパー、HUDあり。
              見るもの：リプレイが開き、操作が、再生位置、速さ、カメラ、HUDに届く。世界の無い画面で、3Dの絵が出て、選んだ車とコースが写る。再生の音を鳴らす。
              走行の視点（後方追従のまま）と、リプレイのカメラが違うので、走行の視点で描く誤りも、視点のボタンが効かない誤りも、絵の判定で落ちる。
              「前の周」が2度なのは、この長さの走りでは、周の頭が、最初にラインを越えた所の1つしか無いため：1度目でそこへ戻り、続けて（頭から0.5秒以内に）
              押した2度目で、録った頭へ戻る。その後の「次の周」で、ラインを越えた所へ飛ぶ（ラインより後で押すと、終わりへ飛んで、止まる）。台本に、端へ着いて
              止まる所を作らない（後の操作が、何も起こさなくなる）。
              アシストをOFFにするのは、ONでは、この走りで、スキールが鳴らないため（等速の再生の間に、変速と、スキールの鳴り始めが入るように、走りを作る）。
  flow_menu   タイトル → 選択（既定のまま）→ 走行 → ポーズ → FINISH → リザルト → REPLAY → 等速 → 操作のメニュー → EXIT → リザルト（REPLAY を選んだまま）→ 上へ
              → AGAIN → 走行 → ポーズ → RESTART → 走行 → ポーズ（ポーズのボタンで開いて、閉じる。アクセルは踏んだまま）→ 視点を替える → ポーズ
              → OPTIONS（THROTTLE CURVE を1つ右、SFX VOLUME を1つ左）→ 閉じる → RESUME → 走行、で終わる。バンパー。全部の画面を通る。
              見るもの：画面の移り変わり、リプレイを抜けた後も走れる、RESTART が新しい世界で始まる、ポーズが世界を止める、視点の切り替え、替えた操作設定が、
              いまの世界、保存、音量へ届く。
              AGAIN の世界は、RESTART で消えるので、世界の要約では見えない（鳴らした音の数には入る。中身は tests/test_flow.py が見る）。
              操作設定は、最後の RESTART より後で替える（前に替えると、新しい世界が、替えた値で作られるので、差し替え（Sim.set_options()）を、1度も通らない）。
              替えた後のアクセルは、半端な量で踏む（いっぱいでは、応答カーブの段階が、値に出ない）。
1本にまとめない。まとめると、最後の RESTART で世界が新しくなり、変速と戻した回数が0に戻って、途中の誤りが見えない。バンパーは、車を描かないので、
選んだ車が3Dに出ているかも見えない。
期待する値は、アプリと同じ画面の状態（cp_core/flow.py の Flow）を通さずに作る（同じ誤りを、写さないため）：
  終わりの画面、世界を進めなかった更新の数、世界のtick、戻した回数、変速の回数、視点、開始の指定、録った回分の数、終わりの再生位置、再生の音を鳴らした更新の数は、
  下の表に、数で書く。
  世界の要約は、世界を直に回して作る（reference()）。どの更新で世界が進み、どこまで離すまで0が掛かり、どこで中央へ戻し、どこで操作設定を差し替えるかは、
  表の parts に、更新の番号と印で書く。差し替えた後の走らせ方は、表の end_options（世界が終わりに使っている値。結果の start を、これと照らす）。
  音の数え（アプリの結果の audio の参照）は、手放した世界の分も要るので、終わりより前の世界の進み方も、同じ形で、表の earlier に書く。試し鳴らしの数は samples。
  リプレイを見る所は、表の visits に、開いた更新、抜けた更新、操作の並びを書く（Visit）。参照は、その世界を録りながら回し（cp_core/replay.py の Recorder。渡す所は、
  画面の状態と同じ）、録ったものを、再生（cp_core/playback.py の Playback）で直に進める。リプレイの画面の中身（ReplayScreen）も、通さない。
  リプレイの中身の要約値（content_crc）は、参照だけと照らす（車の値を合わせるたびに変わるので、数では持たない）。
  終わりに、ふつうの保存の名前空間にあるはずの鍵と値は、表の saved に、数と字で書く（決定した値か、操作設定を閉じた時の値が、読んだ値と違う鍵だけ、書かれる）。
リプレイで終わる筋書きでは、アプリの結果に、世界の値が無い（null）。sim_ticks、recoveries、shifts も None で持ち、結果が null であることを照らす。走行の下限は、最後に
走った世界の、参照の要約で見る（アプリの走りが、参照と同じことは、content_crc が見る）。
番号は、台本を、1つずつ数えて書いた。台本を変えたら、数え直す（テスト tests/test_flow_scenarios.py が、台本の区間と照らす）。
車の値か、操作補正か、コースを変えたときは、台本が同じでも、変速の回数と、終わりの再生位置（replay_pos。ラインを越えた時刻から数える）が動く。数え直して、書き換える
（アプリと参照が同じで、ここの数とだけ違うなら、再生の誤りではない）。
"""
from dataclasses import dataclass, field, replace
from pathlib import Path

import input_reference
from _common import TOOLS

from cp_core import camera, replay  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.options import TRANSMISSION_MT, RunOptions, StartSpec  # noqa: E402
from cp_core.playback import SPEEDS, Playback  # noqa: E402

RETURN = "return"  # parts の印：コース中央へ戻す
CHANGE = "change"  # parts の印：操作設定を、end_options に差し替える
MARKS = (RETURN, CHANGE)
OPEN_MENU, CLOSE_MENU = "pause", "resume"  # Visit の操作のうち、操作のメニューを開けた更新と、閉じた更新の、再生の口の名。画面が替わるので、その更新では、再生を進めない
MM = 1000  # 長さ（m）の倍率。結果の replay の、位置と距離は、mm の整数


@dataclass(frozen=True)
class Visit:
    """リプレイを見る所の、1回ぶん。更新の番号は、台本の頭からの数。"""

    world: int  # 何番目の世界の後か（0から。earlier、parts の順に数える）。その世界の走りを、観返す
    opened: int  # 開いた更新（画面が替わるので、再生は進まない）
    left: int  # 抜けた更新（同じく、進まない）。リプレイのまま終わるなら、台本の長さ
    # 操作の並び。(更新の番号, 再生（Playback）の口の名, 引数…)。その更新で、口を呼んでから、再生を1 tick進める（OPEN_MENU と CLOSE_MENU の更新だけは、進めない）。
    # カメラとHUDの操作は、再生には何もしないので、ここには無い（終わりの値を、筋書きの camera と hud に書く）
    calls: tuple = ()


@dataclass(frozen=True)
class FlowScenario:
    """画面を進める筋書き。"""

    name: str
    script: Path  # 台本のファイル。回すtick数は、台本の合計
    start: StartSpec  # 最後に走る世界を作る、車、コース、走らせ方（アプリへは、渡さない）
    # 最後に走る世界が、どう進むか。(始めの更新, 次の更新（入らない）, 離すまで0が終わる更新) と、印（RETURN、CHANGE）の並び。離すまで0の間は、アクセルの
    # デジタル値を0とみなす
    parts: tuple
    held_ticks: int  # 世界を進めなかった、更新の数（どの世界でも。タイトルからの全部。リプレイの更新も、全部入る）
    # 終わりの世界の、tick、コース中央へ戻した回数、変速の回数。リプレイで終わる筋書きは、世界が無いので None（結果も null のはず）
    sim_ticks: int | None
    recoveries: int | None
    shifts: int | None
    view: str  # 終わりの、走行の視点（リプレイのカメラとは別。結果には出ないので、リプレイで終わる筋書きでは、テストだけが見る）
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
    # --- リプレイ ---
    visits: tuple = ()  # リプレイを見る所（Visit）の並び
    replay_ticks: int = 0  # 再生の音の値を鳴らす側へ渡す、更新の数（等速で1 tick進んだ再生のtick。どの回の分も）
    # 下の4つは、リプレイで終わる筋書きだけ（ほかは None と偽）
    camera: str | None = None  # 終わりの、リプレイのカメラ
    hud: bool = False  # 終わりに、HUDを出しているか
    replay_count: int | None = None  # 録った回分の数
    replay_pos: int | None = None  # 終わりの再生位置（1/240秒）

    @property
    def scene_view(self) -> str:
        """終わりの3Dの絵の、期待する視点。リプレイで終わるなら、リプレイのカメラ。ほかは、走行の視点。"""
        return self.view if self.camera is None else self.camera

    @property
    def end_start(self) -> StartSpec:
        """最後に走る世界が、使っているはずの、車、コース、走らせ方（結果の start の期待。リプレイで終わる筋書きでは、結果の start は null）。"""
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
# 観返す走りで、選んだ値：2台目の車（ツバメ）、アシストOFF。
WATCHED = replace(input_reference.app_start(), car="tsubame", options=replace(input_reference.app_start().options, assist=False))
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
        "flow_replay", TOOLS / "input_script_flow_replay.json", WATCHED,
        # 28 で選択を決めて、走行。311 から舵を切る（右、左、右）。509 でポーズ、530 で FINISH。
        ((29, 509, 29),),
        held_ticks=759, sim_ticks=None, recoveries=None, shifts=None, view=camera.CHASE, screen="replay",
        floors=(("odometer_mm", ">=", 128_000),),  # 走った距離（録った走りの車が、動いている）。仮の値：いまの値 142.6 m の、およそ9割。車の値を合わせて、満たさなくなった時に、置き直す
        # 545 で REPLAY を決めて開く。頭出しは、728 で、ラインを越えた所（再生位置 393）へ、736 で録った頭へ、748 で、またラインを越えた所へ。998 からの3度で、
        # 1/2、1/4、巻き戻し。1050 の再生で、等速へ戻る。1060 でカメラをバンパーへ、1073 でHUDを出す（どちらも、再生には何もしない）。1153 で操作のメニューを
        # 開き、1171 で RESUME。1216 で止めて、そのまま終わる。終わりの再生位置は、ラインを越えた所（393。車の加速で決まる）＋1286。
        visits=(Visit(0, 545, 1239, (
            (645, "toggle"), (660, "toggle"), (668, "change_speed", 1), (688, "change_speed", 1), (708, "change_speed", -1), (718, "change_speed", -1),
            (728, "lap_back"), (736, "lap_back"), (748, "lap_ahead"), (998, "change_speed", -1), (1004, "change_speed", -1), (1010, "change_speed", -1),
            (1050, "toggle"), (1153, OPEN_MENU), (1171, CLOSE_MENU), (1216, "toggle"),
        )),),
        replay_ticks=534, camera=camera.BUMPER, hud=True, replay_count=161, replay_pos=1679,
        # 28 で選択を決めたときに、アシストOFFが、設定に入る。操作設定は、替えていないので、書かれない。
        saved={"settings": (2, {"sfx_volume": 8, "bgm_volume": 8, "transmission": "AT", "assist": False, "view": "chase", "race_serial": 0, "drift_camera": True})},
    ),
    FlowScenario(
        "flow_menu", TOOLS / "input_script_flow_menu.json", input_reference.app_start(),
        # 228 で RESTART を選んで、新しい世界。271 でポーズ、294 で閉じる（この間も、アクセルは踏んだまま）。307 で視点を替える（世界は進む）。360 でポーズ、
        # 377 で OPTIONS、406 で THROTTLE CURVE を右、426 で SFX VOLUME を左、430 で閉じる（ここで差し替わる）。435 で RESUME。
        ((229, 271, 229), (295, 360, 295), CHANGE, (436, 498, 436)),
        held_ticks=220, sim_ticks=169, recoveries=0, shifts=0, view=camera.BUMPER,
        # 11 で選択を決めて、1つ目の世界。89 でポーズ、110 で FINISH。182 で AGAIN を決めて、2つ目の世界。215 でポーズ。
        earlier=(((12, 89, 12),), ((183, 215, 183),)),
        # 1つ目の世界を、観返す。125 で REPLAY を決めて開く。160 で操作のメニューを開き、171 で EXIT を決めて抜ける。
        visits=(Visit(0, 125, 171, ((160, OPEN_MENU),)),),
        replay_ticks=34,
        # 11 で決めた選択は、既定のままなので、何も書かれない。書かれるのは、430 で操作設定を閉じた時：音量と、その時の視点と、段階。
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


class Recording:
    """世界を直に回しながら、録る。渡す所と、カメラを回す角の式は、画面の状態（cp_core/flow.py）と同じ。"""

    def __init__(self, sim, data) -> None:
        """sim は、作った直後の世界。data は、読み込んだ定義。"""
        self._recorder, self._turn = replay.Recorder(sim, data), 0.0
        self._chase = camera.spec_from_entry(data.entry("cameras", camera.CHASE))

    def advanced(self, sim) -> None:
        """世界を1 tick進めた後。"""
        self._turn = camera.follow_slip(self._chase, self._turn, sim.car.vx, sim.car.vy)
        self._recorder.after_tick(sim, self._turn)

    def returned(self, sim) -> None:
        """コース中央へ戻した直後。"""
        self._turn = 0.0
        self._recorder.after_recover(sim)

    def finish(self):
        """録り終えたもの（Replay）。1秒に満たなければ ValueError（観返す所のある筋書きでは、録れているはず）。"""
        made = self._recorder.finish()
        if made is None:
            raise ValueError(f"the run is too short to watch ({self._recorder.count} samples)")
        return made


def watch(visit: Visit, made, data, listener=None) -> Playback:
    """録ったもの made を、開いた更新の次から、抜ける更新の手前まで、再生で直に進める。返すのは、その再生。listener には、更新ごとに、再生の音の値を渡す。"""
    playback, calls = Playback(made, data), {tick: call for tick, *call in visit.calls}
    for tick in range(visit.opened + 1, visit.left):
        name, *words = calls.get(tick, (None,))
        if name is not None:
            getattr(playback, name)(*words)
        moves = name not in (OPEN_MENU, CLOSE_MENU)
        if moves:
            playback.step()
        if listener is not None:
            listener.play(playback.heard() if moves else None)
    return playback


def replay_values(scenario: FlowScenario, playback: Playback) -> dict:
    """結果の replay の、参照。カメラとHUDは、筋書きの表の値。ほかは、直に進めた再生と、録ったものから。"""
    made, moment = playback.made, playback.moment()
    return {
        "car": scenario.start.car, "track": scenario.start.track, "count": made.count, "content_crc": made.content_crc,
        "pos": playback.pos, "end": playback.end, "speed": SPEEDS[playback.speed], "paused": playback.paused, "camera": scenario.camera, "hud": scenario.hud,
        "x_mm": round(moment.car.x * MM), "z_mm": round(moment.car.z * MM), "rolled_mm": round(moment.rolled * MM),
    }


def reference(scenario: FlowScenario, script, pack=None, listener=None) -> tuple:
    """参照。画面の状態も、リプレイの画面の中身も通さずに、世界と、録る係と、再生を、直に回す。script は、検査済みの台本。pack は、重ねる試験用データの名。

    返すのは3つ：結果の sim の期待（終わりの世界の要約。リプレイで終わる筋書きでは None）、最後に走った世界の要約（いつも辞書。走行の下限は、これで見られる）、
    結果の replay の期待（リプレイで終わらない筋書きでは None）。
    listener（tools/audio_reference.py の Listener）を渡せば、前の世界も含めて、更新の順に、音の要求を数えさせる（世界も、等速の再生も進まなかった更新は、音なし）。
    """
    data, playback = input_reference.load_data(pack), None
    done = 0  # ここまでの更新は、済んだ
    for number, parts in enumerate((*scenario.earlier, scenario.parts)):
        sim = input_reference.make_sim(0, pack, scenario.start)
        visits = [visit for visit in scenario.visits if visit.world == number]
        recording = Recording(sim, data) if visits else None
        for part in parts:
            if part == RETURN:
                sim.return_to_center()
                if recording is not None:
                    recording.returned(sim)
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
                if recording is not None:
                    recording.advanced(sim)
            done = end
        for visit in visits:
            if listener is not None:
                listener.skip(visit.opened + 1 - done)
            playback, done = watch(visit, recording.finish(), data, listener), visit.left
    last = sim.summary()
    return (last, last, None) if scenario.camera is None else (None, last, replay_values(scenario, playback))
