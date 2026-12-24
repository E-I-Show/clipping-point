"""音の要求（cp_core/audio_model.py の AudioFrame）を、Pyxelの音源へ反映する（cp_app の中だけで使う）。決まりは docs/design/overview.md の「サウンド」。

このモジュールは pyxel をimportしない。Pyxel（のモジュール）は引数で受ける。テストから偽の実装で確かめるため。Pyxelの音に触れるのは、ここだけ。
作るとき（pyxel.init の後）：チャンネルと音色を8つずつにし、定義データの音色を書き、MML を全部、Pyxel に解析させる（構文の誤りと、音符の無い MML は、ここで例外になる。
走行の途中では、起きない）。効果音の長さ（ticks。作る側が、残りを数えるのに使う）が、解析した長さと合わなければ ValueError。
チャンネルの割り当て（正本の表）：0 エンジン、1 タイヤ、2 効果音と縁石。3（ほかの車）と4〜7（BGM）は、段3で使う。
鳴らし方。Pyxelは、チャンネルの高さ（detune）と大きさ（gain）を、音符の鳴り始めにしか読まない（試作の実測。デスクトップ版もブラウザ版も同じ）：
  エンジン、スキール、走行音  1/60秒の音符1つを、繰り返し鳴らし続ける。毎tick、高さと大きさを書く。鳴らし始めるのは、種類が替わったときと、止まっていたときだけ
  縁石                        0.2秒のループ。大きさを書くのは、鳴らし始めと、効果音が終わったtickだけ（毎tick書くと、効果音の2つ目の音符が、縁石の大きさで鳴る）
  効果音                      resume=True で割り込む。終わると、縁石のループへ、ひとりでに戻る
  大きさは、要求の大きさ × 音量の設定 ÷ 10 だけ（要求の大きさに、チャンネルごとの大きさは、もう入っている。重ねて掛けない）
音なし（SILENT）を受けたら、鳴っている全部を止める（効果音の途中でも）。例外は、試し鳴らし（下）。続けて受けた音なしでは、止め直さない。
音量の設定は、途中で替えられる（set_volume()。アプリが、更新のたびに、いまの値を渡す）。効くのは、次に大きさを書く所から（替わるのは、何も鳴っていない、
操作設定の画面だけ）。
試し鳴らし（sample()）は、メニューの間（音なしが続いている間）に、効果音を1つだけ鳴らす口。「鳴っている」の控え、効果音の残り、縁石には、触れない。だから、次の
音なしでは切れず、鳴り終わるまで聞こえる。走行の音（step()）とは、別に数える。
外からの合図（タブが隠れた。stop_all()）でも、その場で全部を止め、「鳴っている」の控えを消す。消さないと、次の要求で、鳴らし直さない。
音の出口が無い環境でも、Pyxelの口は全部呼べる（音は出ず、再生の位置も進まない）。再生の位置（play_pos）には、頼らない。例外は、捕まえない。
鳴らした数（report()。結果の audio）：実際に呼んだ所で数える。道具 run が、世界を直に回した参照と照らす。ふつうの起動でも数える（足し算だけ）。
"""
from math import ceil

from cp_core.audio_model import EFFECTS, ENGINE_TONES, ROUGH, SILENT, SKID, SOURCES, TONE_COUNT, AudioFrame, Effect
from cp_core.fixed_loop import TICK_HZ
from cp_core.profile import VOLUME_MAX

CHANNEL_COUNT = 8  # チャンネルの数（Pyxelの既定は4つ）
CH_ENGINE, CH_TYRE, CH_EFFECT = 0, 1, 2  # チャンネルの番号
ENGINE, KERB = "engine", "kerb"  # 鳴らした数の、エンジンと縁石の名（タイヤの2つは、種類の名 SKID、ROUGH）
TICK_SLACK = 0.01  # 効果音の長さを比べるときの、丸めの余裕（tick）


class AudioPlayer:
    """音の要求を、Pyxelの音源へ反映する。更新のたびに step() を1回呼ぶ。"""

    def __init__(self, pyxel, entry: dict, volume: int) -> None:
        """pyxel は、Pyxelのモジュール（pyxel.init の後）。entry は、定義データの表 audio の項目。volume は、音量の設定（0〜10）。"""
        self._pyxel = pyxel
        self.set_volume(volume)
        while len(pyxel.channels) < CHANNEL_COUNT:
            pyxel.channels.append(pyxel.Channel())
        while len(pyxel.tones) < TONE_COUNT:
            pyxel.tones.append(pyxel.Tone())
        for value in entry["tones"]:
            tone = pyxel.tones[value["number"]]
            tone.mode, tone.sample_bits, tone.gain = SOURCES.index(value["source"]), value["sample_bits"], value["gain"]
            tone.wavetable[:] = value["wavetable"]
        # 続く音。(エンジンの音色の名か、タイヤの音の種類) → 音。
        self._loops = {name: self._parsed(entry["engine"]["mml"][name]) for name in ENGINE_TONES}
        self._loops |= {SKID: self._parsed(entry[SKID]["mml"]), ROUGH: self._parsed(entry[ROUGH]["mml"])}
        self._kerb_loop, self._kerb_gain = self._parsed(entry[KERB]["mml"]), entry[KERB]["gain"]
        self._effects = {name: self._parsed(entry["effects"][name]["mml"]) for name in EFFECTS}
        self._effect_ticks = {name: entry["effects"][name]["ticks"] for name in EFFECTS}
        for name, sound in self._effects.items():
            seconds = sound.total_sec()  # 終わらない繰り返しなら None
            if seconds is None or ceil(seconds * TICK_HZ - TICK_SLACK) != self._effect_ticks[name]:
                raise ValueError(f"audio.effects.{name}.ticks is {self._effect_ticks[name]}, but its MML lasts {seconds} s (rounded up to whole ticks of 1/{TICK_HZ} s)")
        self._forget()
        # 鳴らした数。
        self._ticks = dict.fromkeys((ENGINE, SKID, ROUGH, KERB), 0)  # 鳴らしたtickの数
        self._skid_starts = 0  # スキールの、鳴り始めの数
        self._started = dict.fromkeys(EFFECTS, 0)  # 効果音の、名ごとの数
        self._stops = 0  # 外からの合図で、全部を止めた回数
        self._samples = 0  # 試し鳴らしの数

    # --- 音量 ---
    @property
    def volume(self) -> int:
        """いま使っている音量の設定（0〜10）。実際に掛けている倍率から戻す（渡された値を、別に覚えない。覚えると、使っていなくても、同じ値が出る）。"""
        return round(self._scale * VOLUME_MAX)

    def set_volume(self, volume: int) -> None:
        """音量の設定（0〜10）を替える。同じ値を、何度渡してもよい。"""
        self._scale = volume / VOLUME_MAX

    def sample(self, effect: Effect) -> None:
        """試し鳴らし。いまの音量で、効果音を1つ鳴らす（走行の外で呼ぶ。効果音のチャンネルは、空いている）。"""
        channel = self._pyxel.channels[CH_EFFECT]
        channel.gain = effect.gain * self._scale
        channel.play(self._effects[effect.name])
        self._samples += 1

    def _parsed(self, mml: str):
        """MML を解析した音。構文の誤りは、Pyxelの例外（位置つき）のまま、外へ出す。音符の無い MML は、例外にならず、黙って無音になるので、ここで止める。"""
        sound = self._pyxel.Sound()
        sound.mml(mml)
        if sound.total_sec() == 0.0:
            raise ValueError(f"the MML has no note: {mml!r}")
        return sound

    def _forget(self) -> None:
        """「鳴っている」の控えを消す。"""
        self._on = [None, None]  # エンジンとタイヤのチャンネルで、鳴らし続けている音の名。並びは、チャンネルの番号
        self._kerb_on = False  # 縁石のループを鳴らしているか
        self._effect_left = 0  # 効果音の残り（tick）
        self._quiet = True  # 前に全部を止めてから、何も鳴らしていないか

    # --- 毎tick ---
    def step(self, frame: AudioFrame) -> None:
        """音の要求1つを、音源へ反映する。"""
        if frame == SILENT:
            if not self._quiet:
                for number in (CH_ENGINE, CH_TYRE, CH_EFFECT):
                    self._pyxel.channels[number].stop()
                self._forget()
            return
        self._quiet = False
        engine, tyre = frame.engine, frame.tyre
        self._hold(CH_ENGINE, engine.tone if engine else None, engine)
        if engine:
            self._ticks[ENGINE] += 1
        started = self._hold(CH_TYRE, tyre.kind if tyre else None, tyre)
        if tyre:
            self._ticks[tyre.kind] += 1
            self._skid_starts += started and tyre.kind == SKID
        self._short_sounds(frame.kerb, frame.effect)

    def _hold(self, number: int, name, sound) -> bool:
        """続く音を、鳴らし続ける。name は、鳴らす音の名（None なら、止める）。sound は、高さと大きさ。返すのは、鳴らし始めたか。"""
        channel, changed = self._pyxel.channels[number], name != self._on[number]
        if name is None:
            if changed:
                channel.stop()
        else:
            # 高さと大きさは、鳴らし始めるより先に書く（後だと、頭の音符が、前の値で鳴る）。
            channel.detune, channel.gain = sound.cents, sound.gain * self._scale
            if changed:
                channel.play(self._loops[name], loop=True)
        self._on[number] = name
        return changed and name is not None

    def _short_sounds(self, kerb: bool, effect: Effect | None) -> None:
        """効果音と、縁石のループ。作る側は、効果音が残っている間は、縁石の真偽を替えない（ここで止めると、効果音も切れる）。"""
        channel = self._pyxel.channels[CH_EFFECT]
        ended = self._effect_left == 1
        self._effect_left = max(0, self._effect_left - 1)
        if kerb != self._kerb_on:
            if kerb:
                channel.gain = self._kerb_gain * self._scale
                channel.play(self._kerb_loop, loop=True)
            else:
                channel.stop()
            self._kerb_on = kerb
        elif kerb and ended:
            channel.gain = self._kerb_gain * self._scale  # 効果音が終わって、ループへ戻った。大きさは、効果音のもののまま残っている
        if effect:
            channel.gain = effect.gain * self._scale
            channel.play(self._effects[effect.name], resume=True)
            self._effect_left = self._effect_ticks[effect.name]
            self._started[effect.name] += 1
        self._ticks[KERB] += kerb

    # --- 外からの合図と、報告 ---
    def stop_all(self) -> None:
        """その場で、全部を止める（タブが隠れた合図の中から呼ばれる）。次の要求から、また鳴らし始める。何度続けて呼んでも、同じ結果になる。"""
        self._pyxel.stop()
        self._forget()
        self._stops += 1

    def report(self) -> dict:
        """鳴らした数。{engine、skid、rough、kerb（鳴らしたtickの数）、skid_starts、effects（名ごとの数）、stops、samples（試し鳴らし。effects には入れない）}。"""
        return {**self._ticks, "skid_starts": self._skid_starts, "effects": dict(self._started), "stops": self._stops, "samples": self._samples}
