"""リプレイの画面の中身（純Python）。再生、選んでいるカメラ、HUDの入り切りと、操作の選び方。決まりは docs/design/stage2.md の6章。

画面の状態（cp_core/flow.py の Flow）が、リプレイを開くときに ReplayScreen を1つ作り、抜けるときに手放す（開き直すと、頭から、等速、始めのカメラ、HUDなしで始まる）。
画面の積み重ね、操作のメニューの開け閉め、映すもの（cp_core/shown.py）は、Flow が持つ。ここには、世界も、保存も無い。

操作（replay_action() が、1 tickに1つだけ選ぶ。見るのは、押した瞬間だけ）。順は、上から：
  back       抜ける（Flow が行う）。Esc は「ポーズ」と「戻る」の両方に入るので、抜けるほうが先
  pause      操作のメニューを開く（Flow が行う）。Enter と START は「ポーズ」と「決定」の両方に入るので、開くほうが先
  confirm    再生と一時停止（等速で動いていれば止める。ほかは、等速の再生へ）
  view       次のカメラへ（終わりの次は、始めへ）
  shift_up   HUDの入り切り
  up、down   前の周の頭へ、次の周の頭へ
  left、right  速さを、1つ隣へ
下げる（shift_down）は、段3の「注目する車」に空けてある。いまは、何もしない。
"""
from cp_core.audio_model import Sounds
from cp_core.camera import REPLAY_CAMERAS
from cp_core.fixed_loop import TICK_HZ
from cp_core.playback import POS_PER_TICK, SPEEDS, Playback
from cp_core.replay import Replay
from cp_core.views import COUNT_MAX, CourseMap, ReplayView, race_view

POS_PER_S = POS_PER_TICK * TICK_HZ  # 再生位置の、1秒ぶん
MM = 1000  # 要約の、長さ（m）の倍率。mm の整数にする
ACTIONS = ("back", "pause", "confirm", "view", "shift_up")  # 先に見るボタン。並びは、選ぶ順


def replay_action(pressed: frozenset) -> str | None:
    """リプレイの画面で、このtickに行う操作1つ（ボタンの名。無ければ None）。pressed は、押した瞬間のボタン。"""
    for name in ACTIONS:
        if name in pressed:
            return name
    for first, second in (("up", "down"), ("left", "right")):
        if (first in pressed) != (second in pressed):  # 逆向きの2つが同時なら、無かったことにする
            return first if first in pressed else second
    return None


def _ms(pos: int) -> int:
    """再生位置を、ミリ秒の整数にする（切り捨て。いまの時刻が、全体の長さを超えない）。"""
    return pos * 1000 // POS_PER_S


class ReplayScreen:
    """リプレイの画面が持つ物。リプレイ1本の再生、選んでいるカメラ、HUDを出すか。"""

    def __init__(self, made: Replay, data) -> None:
        """made は、観返すリプレイ、data は、読み込んだ定義（GameData）。開いた直後は、頭、等速の再生、始めのカメラ、HUDなし。"""
        self._playback = Playback(made, data)
        self._camera = REPLAY_CAMERAS[0]
        self._hud = False
        self._goes_on = False  # hold() の前に、動いていたか（release() で、続きを動かすか）

    # --- 読む口 ---
    @property
    def playback(self) -> Playback:
        """再生。"""
        return self._playback

    @property
    def camera(self) -> str:
        """選んでいるカメラの名（REPLAY_CAMERAS のどれか）。走行の視点とは別で、保存しない。"""
        return self._camera

    @property
    def hud(self) -> bool:
        """HUDを出すか。"""
        return self._hud

    def view(self, course: CourseMap) -> ReplayView:
        """表示用の値。course は、このリプレイのコースの、略図の元（画面の状態が持つ）。"""
        playback, moment = self._playback, self._playback.moment()
        return ReplayView(
            camera=self._camera, speed=SPEEDS[playback.speed], paused=playback.paused, pos_ms=_ms(playback.pos), length_ms=_ms(playback.end),
            lap=min(moment.laps.laps + 1, COUNT_MAX), hud=race_view(moment, course, moment.finished, False) if self._hud else None,
        )

    def heard(self) -> Sounds | None:
        """直近の更新の、音の値。等速で、続きとして1 tick進んだ更新だけ。ほかは None（音なし）。"""
        return self._playback.heard()

    def summary(self) -> dict:
        """いまの値の要約。整数、文字列、真偽だけの辞書（JSONに、そのまま書ける）。検証の口（アプリの結果の replay）だけが読む。

        録った物の値は、再生が受け取ったリプレイそのもの（Playback.made）から引く。画面の状態の「直前の走り」から写さない（別の物を開いていても、合ってしまう）。
        """
        playback, made = self._playback, self._playback.made
        moment = playback.moment()
        return {
            "car": moment.car_id, "track": made.track_id, "count": made.count, "content_crc": made.content_crc,
            "pos": playback.pos, "end": playback.end, "speed": SPEEDS[playback.speed], "paused": playback.paused, "camera": self._camera, "hud": self._hud,
            "x_mm": round(moment.car.x * MM), "z_mm": round(moment.car.z * MM), "rolled_mm": round(moment.rolled * MM),
        }

    # --- 進める口 ---
    def step(self, action: str | None) -> None:
        """操作1つを行ってから、再生を1 tick進める。action は replay_action() の値。抜ける操作と、メニューを開く操作では、呼ばない（Flow が行う）。"""
        playback = self._playback
        if action == "confirm":
            playback.toggle()
        elif action == "view":
            self._camera = REPLAY_CAMERAS[(REPLAY_CAMERAS.index(self._camera) + 1) % len(REPLAY_CAMERAS)]
        elif action == "shift_up":
            self._hud = not self._hud
        elif action == "up":
            playback.lap_back()
        elif action == "down":
            playback.lap_ahead()
        elif action in ("left", "right"):
            playback.change_speed(1 if action == "right" else -1)
        playback.step()

    def hold(self) -> bool:
        """外から止める（操作のメニューを開いた、タブが隠れた）。速さと位置は、変えない。返すのは、動いていたか（動いていて、止めたら真）。"""
        self._goes_on = not self._playback.paused
        self._playback.pause()
        return self._goes_on

    def release(self) -> None:
        """hold() で止めた所から、続ける（操作のメニューを閉じた）。hold() の前に動いていたなら、同じ速さで動かす。止まっていたなら、止まったまま。"""
        if self._goes_on:
            self._playback.resume()
        self._goes_on = False
