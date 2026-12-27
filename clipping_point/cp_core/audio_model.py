"""音の要求（純Python）。1 tickの、車と路面と出来事から、何を、どの高さと大きさで鳴らすかを決める。決まりは docs/design/overview.md の「サウンド」。

鳴らすのは cp_app/audio.py。ここは、Pyxelにも、チャンネルにも、音量の設定にも触れない。世界へは、何も戻さない。
使い方：AudioModel（音の値）を1つ作り、更新のたびに step(1 tick分の値 か None) か、request(録ってある結論 か None) の、どちらかを1回呼ぶ（下の「2つに分かれている」）。
  返るのは音の要求（AudioFrame。書き換えられない）。
  1 tick分の値（Heard）  車、車の値、指令、輪ごとの路面、当たり始めの速さ、変速の出来事。世界から作るのは heard_from()。世界を持たない所
                         （挙動の場面の部品、道具 audio）も、同じ形で作れる。車が替わっても、AudioModel は使い回せる
  None                   音なし。世界も、等速の再生も進まなかったtick（メニュー、ポーズ、画面が替わったtick、ポーズを閉じたtick、止まっているか、等速でない再生）で
                         渡す。全部が無い SILENT を返し、状態（スキール、効果音の残り、接触の間隔、縁石）を、始まりに戻す。画面の名では決めない（ポーズを
                         閉じたtickは、画面は走行でも、世界が進まないので、前の接触の速さが残っている）
音は4つ：
  エンジン  いつも。高さは回転数の対数、大きさは、アクセル（車へ渡した量。後退でも同じ）と回転数の割合。変速中は、アクセルを0とみなす（音は残る）。
            音色は、過給のある車（boost_base が1未満）が turbo、無い車が na
  タイヤ    舗装でも縁石でもない輪が2つ以上なら、走行音（ROUGH）。そうでなければ、滑りに応じて、スキール（SKID）
            スキールの使用率は、舗装か縁石に乗っている輪の、横と前後の使用率の、大きさ（どちらも符号つき。制動では負）の、いちばん大きい値。
            鳴り始めと鳴り止みの線を分ける（アシストが、使用率を1のすぐ上と下で行き来させるので、1本だと、鳴り始めを繰り返す）
            歩くほどの速さ（min_speed_m_s 未満）と、2輪以上が路外の間は、鳴り止みに戻し、鳴り始めも見ない
  効果音    変速と、接触。接触の音が残っている間は、変速の音を出さない（正面から当たると、次のtickに、ATが下げる）。ほかは、後の音が前の音を切る
  縁石      乗っている間の真偽。効果音と同じチャンネルなので、効果音が残っている間は替えず、終わったtickに、いまの値へ合わせる
2つに分かれている：値を受けて、何を鳴らすかの結論（Judged。スキールの鳴り始めと鳴り止み、縁石に乗っているか、接触を音にするか）を出す SoundJudge と、
  結論から、音の要求（高さ、大きさ、効果音の優先、縁石の止め）を作る AudioModel。リプレイには、結論を残すので、録る係（cp_core/replay.py）も、
  SoundJudge を1つ持つ。録る係のほうは、ポーズでも、始まりに戻さない（ポーズの直後の鳴り方が、走行中と、少し違う）
  AudioModel の口は2つ：step() は、世界の値（Heard）から、判定して、request() へ。request() は、結論と車の値（Sounds）から、要求を作る。
  再生（cp_core/playback.py）は、録ってある結論を、request() へ渡す（判定し直すと、線の近くで、元と違う鳴り方になる）
大きさは、音量の設定を掛ける前の値で、Pyxel の Channel.gain の単位。高さは、セントの整数（Channel.detune は、整数しか受けない）。
値は、定義データの表 audio の項目から作る（values_from_entry）。項目をまたぐ検査（audio_problems）は、読み込み検査が呼ぶ。
MML（音の並びの文字列）は、ここでは、字と、指している音色の番号だけを見る。構文は、起動時に cp_app/audio.py が、Pyxel に解析させて見る。
"""
from dataclasses import dataclass
from math import log2
from typing import NamedTuple

from cp_core.track import SURFACE_ASPHALT, SURFACE_KERB

DEFAULT_SET = "default"  # 使う項目の id
ENGINE_NA, ENGINE_TURBO = ENGINE_TONES = ("na", "turbo")  # エンジンの音色の名（過給の無い車と、ある車）
SKID, ROUGH = "skid", "rough"  # タイヤの音の種類。スキールと、芝とグラベルの走行音
SHIFT, CONTACT = EFFECTS = ("shift", "contact")  # 効果音の名
SHIFT_STRENGTH = 1.0  # 変速の音の強さ（いつも同じ。操作設定の、音量の試し鳴らしも、これで作る）
ON_ROAD = (SURFACE_ASPHALT, SURFACE_KERB)  # 道の内とみなす路面
CENTS_PER_OCTAVE = 1200.0
TONE_COUNT = 8  # 音色（Pyxel の Tone）の数。番号は0〜7
SOURCES = ("wave", "short_noise", "long_noise")  # 音源の種類。並びは、Pyxel の Tone.mode の番号の順（0、1、2）
SOURCE_WAVE = SOURCES[0]
# MML に使ってよい字。大文字だけにそろえる（Pyxel は小文字も受けるが、同じ音を2通りに書かない）。命令の字と、音名、数字、記号。
MML_CHARS = frozenset("ABCDEFGIKLNOQRTVY0123456789 @{}[],*&#+-.<>")
MML_MAX = 400  # MML の字数の上限
MML_PATHS = ("engine.mml.na", "engine.mml.turbo", "skid.mml", "rough.mml", "kerb.mml", "effects.shift.mml", "effects.contact.mml")  # MML のある鍵の道


# --- 定義データ ---
@dataclass(frozen=True, slots=True)
class AudioValues:
    """音の要求を作る値。定義データの表 audio の項目から作る（values_from_entry）。意味は data/audio.json の _notes。"""

    ref_rpm: float
    engine_off: float
    engine_throttle: float
    rev_floor: float
    skid_on: float
    skid_off: float
    skid_off_ticks: int
    skid_span: float
    skid_min_speed: float
    skid_gain: float
    skid_floor: float
    skid_from_cents: int
    skid_span_cents: int
    rough_wheels: int
    rough_min_speed: float
    rough_full_speed: float
    rough_gain: float
    kerb_wheels: int
    kerb_min_speed: float
    effect_gain: float
    effect_floor: float
    effect_ticks: tuple  # 効果音の長さ（tick）。並びは EFFECTS
    contact_min_speed: float
    contact_full_speed: float
    contact_gap_ticks: int


def values_from_entry(entry: dict) -> AudioValues:
    """定義データの項目から、音の値を作る。"""
    engine, skid, rough, kerb, effects, contact = (entry[key] for key in ("engine", "skid", "rough", "kerb", "effects", "contact"))
    return AudioValues(
        ref_rpm=engine["ref_rpm"], engine_off=engine["gain_off"], engine_throttle=engine["gain_throttle"], rev_floor=engine["rev_floor"],
        skid_on=skid["use_on"], skid_off=skid["use_off"], skid_off_ticks=skid["off_ticks"], skid_span=skid["amount_span"],
        skid_min_speed=skid["min_speed_m_s"], skid_gain=skid["gain"], skid_floor=skid["gain_floor"],
        skid_from_cents=skid["from_cents"], skid_span_cents=skid["span_cents"],
        rough_wheels=rough["wheels"], rough_min_speed=rough["min_speed_m_s"], rough_full_speed=rough["full_speed_m_s"], rough_gain=rough["gain"],
        kerb_wheels=kerb["wheels"], kerb_min_speed=kerb["min_speed_m_s"],
        effect_gain=effects["gain"], effect_floor=effects["gain_floor"], effect_ticks=tuple(effects[name]["ticks"] for name in EFFECTS),
        contact_min_speed=contact["min_speed_m_s"], contact_full_speed=contact["full_speed_m_s"], contact_gap_ticks=contact["gap_ticks"],
    )


def tone_numbers(mml: str) -> tuple:
    """MML の中の「@番号」（音色の指定）の番号の並び。@ENV、@VIB、@GLI（名の付いた指定）は、数えない。空白は、Pyxel と同じく無視する。"""
    code, found = mml.replace(" ", ""), []
    for index, char in enumerate(code):
        if char == "@":
            end = index + 1
            while end < len(code) and code[end].isdigit():
                end += 1
            if end > index + 1:
                found.append(int(code[index + 1:end]))
    return tuple(found)


def audio_problems(entry: dict) -> list:
    """音の項目をまたぐ検査。返すのは [(鍵の道, 問題の文)]。鍵ごとの規則を、全部通った項目にだけ呼ぶ。

    音色の番号は、範囲の外だと、Pyxel は例外にせず、黙って別の音で鳴らす。MML の中の番号を、ここで、表に置いた音色と照らす。
    """
    problems, numbers = [], []
    for index, tone in enumerate(entry["tones"]):
        if tone["number"] in numbers:
            problems.append((("tones", index, "number"), f"tone {tone['number']} is defined twice"))
        numbers.append(tone["number"])
        table, top = tone["wavetable"], 2 ** tone["sample_bits"] - 1
        if (tone["source"] == SOURCE_WAVE) != bool(table):
            problems.append((("tones", index, "wavetable"), f"{len(table)} samples for the source {tone['source']!r} (a wave needs them, a noise has none)"))
        elif table and max(table) > top:
            problems.append((("tones", index, "wavetable"), f"{max(table)} does not fit in {tone['sample_bits']} bits (0..{top})"))
    for path in MML_PATHS:
        keys, value = tuple(path.split(".")), entry
        for key in keys:
            value = value[key]
        named = tone_numbers(value)
        if not named:
            problems.append((keys, "names no tone (@number)"))
        problems += [(keys, f"tone @{number} is not in the table of tones") for number in named if number not in numbers]
    skid, rough, contact = entry["skid"], entry["rough"], entry["contact"]
    if skid["use_off"] >= skid["use_on"]:
        problems.append((("skid", "use_off"), f"{skid['use_off']} is not below use_on ({skid['use_on']})"))
    for name, part in (("rough", rough), ("contact", contact)):
        if part["min_speed_m_s"] >= part["full_speed_m_s"]:
            problems.append(((name, "min_speed_m_s"), f"{part['min_speed_m_s']} is not below full_speed_m_s ({part['full_speed_m_s']})"))
    return problems


# --- 受ける値と、返す値 ---
class Heard(NamedTuple):
    """音に要る、1 tick分の値。世界を進めたtickの、終わりの値。"""

    car: object  # 車（cp_core.vehicle の Car）。読むだけ
    spec: object  # 車の値（CarSpec）
    command: object  # 車へ渡した指令（cp_core.controls の Command）
    surfaces: tuple  # 輪ごとの、路面の種類。並びは vehicle.WHEELS
    impact: float  # 壁に当たり始めた速さ（m/s）。当たり始めでないtickは0
    shifts: tuple  # 変速の出来事の組（cp_core.flow の GearEvent）。周回の出来事は、入れない


class Engine(NamedTuple):
    """エンジンの音。"""

    tone: str  # 音色の名（ENGINE_TONES）
    cents: int  # 高さ（セント）
    gain: float  # 大きさ


class Tyre(NamedTuple):
    """タイヤの音。"""

    kind: str  # 種類（SKID か ROUGH）
    cents: int
    gain: float


class Effect(NamedTuple):
    """このtickに鳴らし始める、効果音。"""

    name: str  # 名（EFFECTS）
    gain: float


class AudioFrame(NamedTuple):
    """音の要求。1 tick分。無い音は None。"""

    engine: Engine | None
    tyre: Tyre | None
    effect: Effect | None
    kerb: bool  # 縁石のループを鳴らしているか


SILENT = AudioFrame(None, None, None, False)  # 音なし


def heard_from(sim, shifts: tuple) -> Heard:
    """世界（cp_core.sim の Sim。進めたtickの後）から、1 tick分の値を作る。shifts は、そのtickの、変速の出来事の組。"""
    return Heard(sim.car, sim.spec, sim.command, sim.wheel_surfaces, sim.impact, shifts)


# --- 音ごとの、高さと大きさ ---
def _share(value: float) -> float:
    """0〜1に切る。"""
    return min(max(value, 0.0), 1.0)


def engine_sound(values: AudioValues, spec, rpm: float, throttle: float) -> Engine:
    """回転数 rpm、アクセル throttle（0〜1）の、エンジンの音。"""
    revs = _share((rpm - spec.idle_rpm) / (spec.redline_rpm - spec.idle_rpm))
    return Engine(
        ENGINE_TURBO if spec.boost_base < 1.0 else ENGINE_NA,
        round(CENTS_PER_OCTAVE * log2(max(rpm, 1.0) / values.ref_rpm)),
        (values.engine_off + values.engine_throttle * throttle) * (values.rev_floor + (1.0 - values.rev_floor) * revs),
    )


def skid_sound(values: AudioValues, amount: float) -> Tyre:
    """滑りの量 amount（0〜1）の、スキール。"""
    return Tyre(
        SKID, round(values.skid_from_cents + values.skid_span_cents * amount),
        values.skid_gain * (values.skid_floor + (1.0 - values.skid_floor) * amount),
    )


def effect_sound(values: AudioValues, name: str, strength: float) -> Effect:
    """強さ strength（0〜1）の、効果音。"""
    return Effect(name, values.effect_gain * (values.effect_floor + (1.0 - values.effect_floor) * strength))


def slip_use(car, surfaces: tuple) -> float:
    """スキールの使用率：道の内の輪の、横と前後の使用率の大きさの、いちばん大きい値。道の内の輪が無ければ0。"""
    return max((max(abs(side), abs(along)) for side, along, name in zip(car.wheel_sy, car.wheel_util, surfaces) if name in ON_ROAD), default=0.0)


class Judged(NamedTuple):
    """音の判定の結論。1 tick分（SoundJudge が作る）。"""

    tyre: str | None  # タイヤの音の種類（SKID、ROUGH。無ければ None）。走行音の大きさは、速さから決まるので、ここには無い
    amount: float  # スキールの量（0〜1）。スキールでなければ0
    kerb: bool  # 縁石に乗っているか（速さと輪の数の線）。効果音の間の止めは、まだ掛けていない
    contact: bool  # このtickの当たり始めを、音にするか（下の速さの線と、前の接触からの間隔）


class SoundJudge:
    """音の判定。1 tick分の値から、何を鳴らすかの結論を出す。走行の音（AudioModel）と、録る係（cp_core.replay の Recorder）が、1つずつ持つ。

    状態は、スキールの鳴り始めと鳴り止み、接触の間隔の数えだけ。効果音の残りと、縁石の止めは、AudioModel が持つ。
    """

    def __init__(self, values: AudioValues) -> None:
        self.values = values
        self.start_over()

    def start_over(self) -> None:
        """状態を、始まりに戻す（鳴っていない。間隔の数えも0）。"""
        self._skidding = False  # スキールが鳴っているか
        self._low_ticks = 0  # 鳴り止みの線を下回っている長さ（tick）
        self._contact_wait = 0  # 次の接触の音を出せるまで（tick）

    def step(self, heard: Heard) -> Judged:
        """1 tick分の値から、結論を出す。世界を進めたtickに1回。"""
        values, car = self.values, heard.car
        kerb = car.speed >= values.kerb_min_speed and heard.surfaces.count(SURFACE_KERB) >= values.kerb_wheels
        tyre, amount = self._tyre(car, heard.surfaces)
        self._contact_wait = max(0, self._contact_wait - 1)
        contact = heard.impact >= values.contact_min_speed and self._contact_wait == 0
        if contact:
            self._contact_wait = values.contact_gap_ticks
        return Judged(tyre, amount, kerb, contact)

    def _tyre(self, car, surfaces: tuple) -> tuple:
        """タイヤの音の (種類, スキールの量)。"""
        values, speed = self.values, car.speed
        off_road = sum(name not in ON_ROAD for name in surfaces) >= values.rough_wheels
        if off_road or speed < values.skid_min_speed:
            self._skidding, self._low_ticks = False, 0
            return ROUGH if off_road and speed >= values.rough_min_speed else None, 0.0
        use = slip_use(car, surfaces)
        if not self._skidding:
            self._skidding, self._low_ticks = use >= values.skid_on, 0
        else:
            self._low_ticks = self._low_ticks + 1 if use < values.skid_off else 0
            self._skidding = self._low_ticks < values.skid_off_ticks
        return (SKID, _share((use - values.skid_off) / values.skid_span)) if self._skidding else (None, 0.0)


class Sounds(NamedTuple):
    """音の要求を作る値：判定の結論と、車の値。1 tick分。走行では、世界から（AudioModel.step()）、再生では、リプレイから（cp_core/playback.py の heard()）作る。"""

    spec: object  # 車の値（CarSpec）
    rpm: float  # 回転数
    throttle: float  # アクセル（0〜1）。変速中を、0にした後の値
    speed: float  # 車の速さ（m/s）。走行音の大きさに使う
    tyre: str | None  # タイヤの音の種類（SKID、ROUGH。無ければ None）
    amount: float  # スキールの量（0〜1）
    kerb: bool  # 縁石に乗っているか。効果音の間の止めを、掛ける前
    contact: float  # 音にする、当たり始めの速さ（m/s）。音にしないtickは0
    shifted: bool  # このtickに、変速があったか


class AudioModel:
    """音の要求を作る。更新のたびに、step() か request() を、どちらか1回呼ぶ。

    step() は、世界の値を受けて、何を鳴らすかを SoundJudge に判定させてから、request() へ渡す。request() は、結論を受けて、要求を作る（再生が使う）。
    1つの AudioModel に、混ぜて呼んでよい（走行と再生の間に、必ず None が入るため。None は、どちらの口でも、判定も含めて、状態を始まりに戻す）。
    """

    def __init__(self, values: AudioValues) -> None:
        self.values = values
        self._judge = SoundJudge(values)
        self._effect_ticks = dict(zip(EFFECTS, values.effect_ticks))
        self._start_over()

    def _start_over(self) -> None:
        """状態を、始まりに戻す（何も鳴っていない）。"""
        self._judge.start_over()
        self._effect = ""  # 直近の効果音の名
        self._effect_left = 0  # その残り（tick）
        self._kerb = False  # 縁石のループを鳴らしているか

    def step(self, heard: Heard | None) -> AudioFrame:
        """1 tick分の値から、音の要求を作る。None なら SILENT（状態も、始まりに戻す）。"""
        if heard is None:
            return self.request(None)
        car, judged = heard.car, self._judge.step(heard)
        throttle = 0.0 if car.shift_left > 0 else heard.command.throttle
        contact = heard.impact if judged.contact else 0.0
        return self.request(Sounds(heard.spec, car.rpm, throttle, car.speed, judged.tyre, judged.amount, judged.kerb, contact, bool(heard.shifts)))

    def request(self, sounds: Sounds | None) -> AudioFrame:
        """判定の結論から、音の要求を作る。効果音の残り、縁石の止め、接触と変速の優先は、ここが持つ。None なら SILENT（状態も、始まりに戻す）。"""
        if sounds is None:
            self._start_over()
            return SILENT
        self._effect_left = max(0, self._effect_left - 1)
        if self._effect_left == 0:
            self._kerb = sounds.kerb
        return AudioFrame(engine_sound(self.values, sounds.spec, sounds.rpm, sounds.throttle), self._tyre(sounds), self._effect_of(sounds), self._kerb)

    def _tyre(self, sounds: Sounds) -> Tyre | None:
        if sounds.tyre == ROUGH:
            return Tyre(ROUGH, 0, self.values.rough_gain * min(sounds.speed / self.values.rough_full_speed, 1.0))
        return skid_sound(self.values, sounds.amount) if sounds.tyre == SKID else None

    def _effect_of(self, sounds: Sounds) -> Effect | None:
        """このtickに鳴らし始める効果音。無ければ None。同じtickなら、接触を採る。"""
        if sounds.contact > 0.0:
            return self._start(CONTACT, min(sounds.contact / self.values.contact_full_speed, 1.0))
        if sounds.shifted and not (self._effect == CONTACT and self._effect_left > 0):
            return self._start(SHIFT, SHIFT_STRENGTH)
        return None

    def _start(self, name: str, strength: float) -> Effect:
        self._effect, self._effect_left = name, self._effect_ticks[name]
        return effect_sound(self.values, name, strength)
