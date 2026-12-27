"""音の要求の参照。世界を直に回して、アプリが鳴らしたはずの数を数える。道具 run（確かめ audio）が使う。pyxel は読み込まない。

アプリの数（結果の audio。cp_app/audio.py の AudioPlayer.report()）は、鳴らす側が、実際に呼んだ所の数。ここは、音の要求を作る側（cp_core/audio_model.py）だけを、
画面の状態（Flow）も、アプリも通さずに回した数。音をつなぎ忘れる、ポーズ中も鳴らす、周の終わりで変速の音を鳴らす、を拾う。
変速の出来事は、世界を進める前と後のギアから作る（cp_core/flow.py の gear_events()。アプリは、画面の状態の出来事から取る）。
リプレイの更新は、直に進めた再生の、音の値を受ける（play()。渡すのは tools/flow_scenarios.py の watch()）。走行も再生も、1つの AudioModel に、更新の順に流す（アプリと同じ。
効果音の残りと、縁石の止めが、続きになる）。
"""
import input_reference

from cp_core.audio_model import DEFAULT_SET, EFFECTS, ROUGH, SKID, AudioModel, heard_from, values_from_entry  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.flow import gear_events  # noqa: E402


def audio_values(pack=None):
    """定義データの、音の値。pack は、重ねる試験用データの名。"""
    return values_from_entry(input_reference.load_data(pack).entry("audio", DEFAULT_SET))


class Listener:
    """世界を直に回す所へ渡す、聞き役。1つの AudioModel に、更新の順に流して、音の要求を数える。"""

    def __init__(self, pack=None, samples: int = 0) -> None:
        """samples は、試し鳴らしの数。音の要求には無いので、数えられない。画面を進める筋書きが、数で持つ（tools/flow_scenarios.py の samples）。"""
        self._model = AudioModel(audio_values(pack))
        self._counts = {
            "engine": 0, SKID: 0, ROUGH: 0, "kerb": 0, "skid_starts": 0, "effects": dict.fromkeys(EFFECTS, 0), "stops": 0, "samples": samples,
        }
        self._skidding = False  # 直前の要求が、スキールだったか
        self.replay_ticks = 0  # 再生の音の値を渡された更新の数（結果の replay_ticks に当たる）

    def skip(self, updates: int) -> None:
        """世界を進めなかった更新。"""
        for _ in range(updates):
            self._count(self._model.step(None))

    def hear(self, sim, gear_before: int) -> None:
        """世界を進めた更新。sim は、進めた後の世界。gear_before は、進める前のギア。"""
        self._count(self._model.step(heard_from(sim, gear_events(gear_before, sim.car.gear))))

    def play(self, heard) -> None:
        """リプレイの画面の更新。heard は、再生の音の値（cp_core/playback.py の Playback.heard()。録った結論なので、判定し直さない）。鳴らさない更新は None。"""
        self.replay_ticks += heard is not None
        self._count(self._model.request(heard))

    def _count(self, frame) -> None:
        counts, skidding = self._counts, frame.tyre is not None and frame.tyre.kind == SKID
        counts["engine"] += frame.engine is not None
        counts["kerb"] += frame.kerb
        if frame.tyre is not None:
            counts[frame.tyre.kind] += 1
        counts["skid_starts"] += skidding and not self._skidding
        if frame.effect is not None:
            counts["effects"][frame.effect.name] += 1
        self._skidding = skidding

    def report(self) -> dict:
        """数えた値。形は、結果の audio と同じ。stops（外からの合図で止めた回数）は、いつも0。samples は、作るときに渡された数。"""
        return {**self._counts, "effects": dict(self._counts["effects"])}
