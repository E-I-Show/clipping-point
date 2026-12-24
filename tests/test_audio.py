"""音の要求を、Pyxelの音源へ反映する所（cp_app.audio）のテスト。偽の Pyxel を渡す。Pyxelは使わない。

見るのは、呼び方：続く音の鳴らし始めは1度だけ、毎tick高さと大きさを書く、効果音は割り込む、縁石の大きさを書く時、音なしと、外からの合図で止まり、また鳴り始める、
音量の設定を1度だけ掛ける、途中で替えられる、試し鳴らし、例外を隠さない、鳴らした数。実物の Pyxel の音は、道具 audio（tools/audio_check.py）が録って見る。
"""
import copy

import pytest

import input_reference
from cp_app import audio
from cp_app.audio import AudioPlayer
from cp_core import audio_model
from cp_core.audio_model import CONTACT, ROUGH, SHIFT, SILENT, SKID, AudioFrame, Effect, Engine, Tyre

ENTRY = input_reference.load_data().entry("audio", audio_model.DEFAULT_SET)
MML = {"na": ENTRY["engine"]["mml"]["na"], "turbo": ENTRY["engine"]["mml"]["turbo"], **{name: ENTRY[name]["mml"] for name in (SKID, ROUGH, "kerb")},
       **{name: ENTRY["effects"][name]["mml"] for name in (SHIFT, CONTACT)}}
NAME_OF = {code: name for name, code in MML.items()}
SECONDS = {SHIFT: 0.1875, CONTACT: 0.375}  # 実物の Pyxel が解析した長さ
ENGINE = Engine("na", -100, 0.10)
QUIET_FRAME = AudioFrame(ENGINE, None, None, False)
ON_KERB = QUIET_FRAME._replace(kerb=True)
NO_COUNT = {"engine": 0, "skid": 0, "rough": 0, "kerb": 0, "skid_starts": 0, "effects": {"shift": 0, "contact": 0}, "stops": 0, "samples": 0}


class FakeSound:
    def __init__(self) -> None:
        self.code = None

    def mml(self, code) -> None:
        if "Z" in code:
            raise Exception(f"MML:{code.index('Z')}: Unexpected character 'Z'")
        self.code = code

    def total_sec(self):
        if not set(self.code) & set("CDEFGAB"):
            return 0.0  # 音符が1つも無い（実物も、例外にしない）
        return None if self.code.endswith("]") else SECONDS.get(NAME_OF.get(self.code), 1 / 60)


class FakeChannel:
    """チャンネル。書いた値と、呼ばれた口を、順に覚える。detune に整数でない値を書くと、実物と同じく TypeError。"""

    def __init__(self) -> None:
        self.calls = []
        self._gain, self._detune = 0.125, 0

    gain = property(lambda self: self._gain)
    detune = property(lambda self: self._detune)

    @gain.setter
    def gain(self, value) -> None:
        self._gain = value
        self.calls.append(("gain", round(value, 6)))

    @detune.setter
    def detune(self, value) -> None:
        if type(value) is not int:
            raise TypeError("'float' object cannot be interpreted as an integer")
        self._detune = value
        self.calls.append(("detune", value))

    def play(self, sound, sec=0, loop=False, resume=False) -> None:
        self.calls.append(("play", NAME_OF[sound.code], *(["loop"] if loop else []), *(["resume"] if resume else [])))

    def stop(self) -> None:
        self.calls.append(("stop",))


class FakeTone:
    def __init__(self) -> None:
        self.mode, self.sample_bits, self.gain, self.wavetable = 0, 4, 1.0, []


class FakePyxel:
    Channel, Tone, Sound = FakeChannel, FakeTone, FakeSound

    def __init__(self) -> None:
        self.channels, self.tones = [FakeChannel() for _ in range(4)], [FakeTone() for _ in range(4)]
        self.stops = 0

    def stop(self) -> None:
        self.stops += 1


class Player:
    """偽の Pyxel につないだ、鳴らす側。step() は、そのtickに、チャンネル（エンジン、タイヤ、効果音）が受けた呼び出しを返す。"""

    def __init__(self, volume: int = 10, entry=ENTRY) -> None:
        self.pyxel = FakePyxel()
        self.audio = AudioPlayer(self.pyxel, entry, volume)

    def step(self, frame: AudioFrame) -> tuple:
        self.audio.step(frame)
        seen = tuple(list(channel.calls) for channel in self.pyxel.channels[:3])
        for channel in self.pyxel.channels:
            channel.calls.clear()
        return seen


@pytest.fixture
def player() -> Player:
    return Player()


def plays(calls: list) -> list:
    return [call for call in calls if call[0] == "play"]


# --- 準備 ---
def test_audio_prepares_eight_channels_and_eight_tones(player):
    pyxel = player.pyxel
    assert len(pyxel.channels) == len(pyxel.tones) == 8 == audio.CHANNEL_COUNT == audio_model.TONE_COUNT
    for tone, value in zip(pyxel.tones, ENTRY["tones"], strict=True):
        assert (tone.sample_bits, tone.gain, tone.wavetable) == (value["sample_bits"], value["gain"], value["wavetable"])
    assert [tone.mode for tone in pyxel.tones] == [0, 0, 0, 2, 0, 0, 1, 2]  # 波形表が0、短周期のノイズが1、長周期のノイズが2
    assert not any(channel.calls for channel in pyxel.channels) and player.audio.report() == NO_COUNT  # 始めは、何も鳴らさない
    assert (audio.CH_ENGINE, audio.CH_TYRE, audio.CH_EFFECT) == (0, 1, 2)  # 正本の割り当て


@pytest.mark.parametrize("change, error, text", [
    (lambda entry: entry["skid"].update(mml="T600 @6 Z"), Exception, "Unexpected character 'Z'"),
    (lambda entry: entry["effects"]["contact"].update(mml="@7 Z"), Exception, "Unexpected character 'Z'"),
    (lambda entry: entry["rough"].update(mml="T600 Q100 @7 V127 O7 L24"), ValueError, "the MML has no note: 'T600 Q100 @7 V127 O7 L24'"),  # 黙って無音にしない
    (lambda entry: entry["effects"]["contact"].update(ticks=22), ValueError, "audio.effects.contact.ticks is 22, but its MML lasts 0.375 s"),
    (lambda entry: entry["effects"]["shift"].update(ticks=13), ValueError, "audio.effects.shift.ticks is 13"),
    (lambda entry: entry["effects"]["shift"].update(mml="@1 [C]"), ValueError, "audio.effects.shift.ticks is 12, but its MML lasts None s"),
])
def test_audio_wrong_mml_and_wrong_lengths_stop_the_start(change, error, text):
    entry = copy.deepcopy(ENTRY)
    change(entry)
    with pytest.raises(error, match=text.replace("(", r"\(").replace("'", ".")):
        AudioPlayer(FakePyxel(), entry, 10)


# --- 続く音 ---
def test_audio_engine_starts_once_and_is_written_every_tick(player):
    # 鳴らし始めは1度だけ（毎tick鳴らし直すと、滑らかにつながらない）。高さと大きさは、毎tick。鳴らし始めるtickは、書くのが先。
    assert player.step(QUIET_FRAME) == ([("detune", -100), ("gain", 0.1), ("play", "na", "loop")], [], [])
    for cents in (0, 50, 50):
        assert player.step(AudioFrame(Engine("na", cents, 0.2), None, None, False)) == ([("detune", cents), ("gain", 0.2)], [], [])
    # 音色が替わったら、鳴らし直す（車を替えた）。
    assert plays(player.step(AudioFrame(Engine("turbo", 0, 0.2), None, None, False))[0]) == [("play", "turbo", "loop")]
    assert player.audio.report() == {**NO_COUNT, "engine": 5}


def test_audio_tyre_starts_when_the_kind_changes_and_stops_when_there_is_none(player):
    def step(tyre) -> list:
        return player.step(QUIET_FRAME._replace(tyre=tyre))[1]

    assert step(None) == []
    assert step(Tyre(SKID, -300, 0.1)) == [("detune", -300), ("gain", 0.1), ("play", "skid", "loop")]
    assert step(Tyre(SKID, -200, 0.2)) == [("detune", -200), ("gain", 0.2)]
    assert step(Tyre(ROUGH, 0, 0.05)) == [("detune", 0), ("gain", 0.05), ("play", "rough", "loop")]
    assert plays(step(Tyre(SKID, 0, 0.2))) == [("play", "skid", "loop")]
    assert step(None) == [("stop",)] and step(None) == []
    assert plays(step(Tyre(SKID, 0, 0.2))) == [("play", "skid", "loop")]
    assert player.audio.report() == {**NO_COUNT, "engine": 8, "skid": 4, "rough": 1, "skid_starts": 3}


# --- 効果音と、縁石 ---
def test_audio_effect_interrupts_and_the_kerb_gets_its_gain_back_when_it_ends(player):
    shift = Effect(SHIFT, 0.15)
    assert player.step(ON_KERB)[2] == [("gain", 0.2), ("play", "kerb", "loop")]
    assert player.step(ON_KERB)[2] == []  # 縁石の大きさは、毎tickは書かない
    assert player.step(ON_KERB._replace(effect=shift))[2] == [("gain", 0.15), ("play", "shift", "resume")]
    # 効果音（12 tick）の途中で大きさを書くと、2つ目の音符が、縁石の大きさで鳴る。書くのは、終わったtickだけ。
    assert [player.step(ON_KERB)[2] for _ in range(11)] == [[]] * 11
    assert player.step(ON_KERB)[2] == [("gain", 0.2)]
    assert player.step(ON_KERB)[2] == []
    assert player.step(QUIET_FRAME)[2] == [("stop",)] and player.step(QUIET_FRAME)[2] == []
    assert player.audio.report() == {**NO_COUNT, "engine": 18, "kerb": 16, "effects": {"shift": 1, "contact": 0}}


def test_audio_effect_alone_leaves_the_channel_alone_afterwards(player):
    assert player.step(QUIET_FRAME._replace(effect=Effect(CONTACT, 0.1)))[2] == [("gain", 0.1), ("play", "contact", "resume")]
    assert [player.step(QUIET_FRAME)[2] for _ in range(40)] == [[]] * 40


def test_audio_a_later_effect_counts_its_own_length(player):
    player.step(ON_KERB)
    player.step(ON_KERB._replace(effect=Effect(CONTACT, 0.1)))
    assert [player.step(ON_KERB)[2] for _ in range(9)] == [[]] * 9
    assert player.step(ON_KERB._replace(effect=Effect(CONTACT, 0.2)))[2] == [("gain", 0.2), ("play", "contact", "resume")]
    assert [player.step(ON_KERB)[2] for _ in range(23)] == [[]] * 22 + [[("gain", 0.2)]]


def test_audio_kerb_and_an_effect_that_start_together_leave_the_kerb_behind(player):
    # 縁石のループを先に鳴らす。後だと、効果音が切れる。
    assert player.step(ON_KERB._replace(effect=Effect(SHIFT, 0.15)))[2] == [("gain", 0.2), ("play", "kerb", "loop"), ("gain", 0.15), ("play", "shift", "resume")]


# --- 音なしと、外からの合図 ---
def test_audio_nothing_stops_every_channel_once_even_in_the_middle_of_an_effect(player):
    assert player.step(SILENT) == ([], [], [])
    player.step(ON_KERB._replace(tyre=Tyre(SKID, 0, 0.1), effect=Effect(CONTACT, 0.2)))
    assert player.step(SILENT) == ([("stop",)],) * 3
    assert player.step(SILENT) == ([], [], [])
    # また鳴り始める。効果音の残りは、消えている（縁石の大きさを、途中で書かない）。
    again = player.step(ON_KERB._replace(tyre=Tyre(SKID, 0, 0.1)))
    assert [plays(calls) for calls in again] == [[("play", "na", "loop")], [("play", "skid", "loop")], [("play", "kerb", "loop")]]
    assert [player.step(ON_KERB)[2] for _ in range(30)] == [[]] * 30


def test_audio_nothing_right_after_a_short_sound_stops_its_tail(player):
    # 効果音は、数えた長さより、少し後まで鳴る（音が出るまでの遅れの分）。鳴り終わったはずの後でも、音なしなら、止める。
    player.step(QUIET_FRAME._replace(effect=Effect(SHIFT, 0.2)))
    for _ in range(12):
        player.step(QUIET_FRAME)
    assert player.step(SILENT)[2] == [("stop",)]


def test_audio_stops_from_outside_and_starts_again_with_the_next_frame(player):
    loud = ON_KERB._replace(tyre=Tyre(SKID, 0, 0.1), effect=Effect(SHIFT, 0.2))
    player.step(loud)
    player.audio.stop_all()
    assert player.pyxel.stops == 1
    # 続けて来ても、同じ（止める回数だけが増える）。
    player.audio.stop_all()
    assert player.pyxel.stops == 2 and player.step(SILENT) == ([], [], [])
    again = player.step(ON_KERB._replace(tyre=Tyre(SKID, 0, 0.1)))
    assert [plays(calls) for calls in again] == [[("play", "na", "loop")], [("play", "skid", "loop")], [("play", "kerb", "loop")]]
    # 音なしを挟まなくても、鳴り直す。
    player.audio.stop_all()
    assert plays(player.step(QUIET_FRAME)[0]) == [("play", "na", "loop")]
    assert player.audio.report()["stops"] == 3


# --- 音量の設定 ---
@pytest.mark.parametrize("volume, share", [(0, 0.0), (1, 0.1), (5, 0.5), (8, 0.8), (10, 1.0)])
def test_audio_volume_is_multiplied_once_into_every_gain(volume, share):
    player = Player(volume)
    seen = player.step(AudioFrame(Engine("na", 0, 0.22), Tyre(SKID, 0, 0.3), Effect(CONTACT, 0.2), True))
    gains = [[value for name, value, *_ in calls if name == "gain"] for calls in seen]
    assert gains == [[pytest.approx(0.22 * share)], [pytest.approx(0.3 * share)], [pytest.approx(0.2 * share)] * 2]
    for _ in range(22):
        player.step(ON_KERB)
    assert player.step(ON_KERB)[2] == [("gain", pytest.approx(0.2 * share))]  # 効果音が終わった後の、縁石の大きさにも


def test_audio_volume_can_be_changed_and_is_read_back_from_what_is_used():
    player = Player(8)
    assert player.audio.volume == 8
    for volume in (*range(11), 3, 3):
        player.audio.set_volume(volume)
        assert player.audio.volume == volume and type(player.audio.volume) is int
        assert player.step(QUIET_FRAME)[0][:2] == [("detune", -100), ("gain", round(0.1 * volume / 10, 6))]  # 次に書く大きさから、その音量
    assert not any(channel.calls for channel in player.pyxel.channels)  # 替えただけでは、何も鳴らさない


# --- 試し鳴らし ---
def test_audio_sample_plays_one_effect_with_the_new_volume_and_is_not_cut_by_the_silence():
    # 操作設定の画面で、音量を替えた更新の形：走行の音が止まった後に、音なし → 音量 → 試し鳴らし。大きさは、数で照らす：走行中の変速の音と同じ要求の大きさ
    # （定義データの 0.20）に、替えた後の音量を掛けたもの。
    values = audio_model.values_from_entry(ENTRY)
    shift = audio_model.effect_sound(values, SHIFT, audio_model.SHIFT_STRENGTH)
    assert shift == Effect(SHIFT, pytest.approx(0.20)) == audio_model.AudioModel(values)._start(SHIFT, 1.0)
    player = Player(8)
    player.step(ON_KERB._replace(tyre=Tyre(SKID, 0, 0.1)))
    player.step(SILENT)
    player.audio.set_volume(7)
    player.audio.sample(shift)
    assert player.step(SILENT) == ([], [], [("gain", 0.14), ("play", "shift")])  # 割り込みにしない（戻る先のループが無い）。次の音なしでは、止めない
    assert [player.step(SILENT) for _ in range(30)] == [([], [], [])] * 30
    # 数えるのは、別の名。走行の効果音の数には、足さない。
    assert player.audio.report() == {**NO_COUNT, "engine": 1, "skid": 1, "skid_starts": 1, "kerb": 1, "samples": 1}


def test_audio_sample_leaves_nothing_behind_for_the_race(player):
    # 「鳴っている」の控え、効果音の残り、縁石には、触れない：走行へ戻った後の呼び方は、試し鳴らしをしなかったときと同じ。
    plain = Player()
    player.audio.sample(Effect(SHIFT, 0.15))
    player.pyxel.channels[audio.CH_EFFECT].calls.clear()
    frames = [ON_KERB, ON_KERB._replace(effect=Effect(CONTACT, 0.1)), *[ON_KERB] * 24, QUIET_FRAME, SILENT, QUIET_FRAME]
    assert [player.step(frame) for frame in frames] == [plain.step(frame) for frame in frames]
    assert player.audio.report() == {**plain.audio.report(), "samples": 1}


# --- 例外 ---
def test_audio_errors_are_not_hidden(player):
    with pytest.raises(TypeError):
        player.step(AudioFrame(Engine("na", 1.5, 0.1), None, None, False))
    with pytest.raises(KeyError):
        player.step(AudioFrame(Engine("rotary", 0, 0.1), None, None, False))


def test_audio_report_is_a_fresh_copy(player):
    report = player.audio.report()
    report["effects"]["shift"] = 99
    assert player.audio.report() == NO_COUNT
