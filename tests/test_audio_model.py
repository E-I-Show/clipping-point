"""音の要求（cp_core.audio_model）のテスト。pyxel は読み込まない。

前半は、作り物の車で、式と、鳴り始めと鳴り止みの境目、効果音の優先、判定だけの型（SoundJudge）、結論から音の要求を作る口（request）を、1 tickずつ見る（値は、実物の
定義データのもの）。後半は、本物の車と世界で回す：
壁への接触（世界の impact）、ポーズを挟んだとき、筋書きで、世界から渡る値（アクセル、回転数、路面）、スキールの合格の線（段1の設計の「走行音」。鳴らなくなる退行と、符号の取り違えを拾うため、上と下の両方がある）。
鳴らす側は tests/test_audio.py、録れた音は、道具 audio（tools/audio_check.py）。
"""
import collections
import copy
import dataclasses
import math
import random
from types import SimpleNamespace

import pytest

import audio_reference
import control_rig
import input_reference
import scripted
from cp_core import audio_model, vehicle
from cp_core.audio_model import CONTACT, ENGINE_NA, ENGINE_TURBO, ROUGH, SHIFT, SILENT, SKID, AudioFrame, AudioModel, Effect, Heard, Judged, SoundJudge, Sounds, Tyre
from cp_core.controls import IDLE
from cp_core.datadefs import TABLES
from cp_core.flow import GearEvent, gear_events
from cp_core.input_frame import NEUTRAL, InputFrame

DATA = input_reference.load_data()
ENTRY = DATA.entry("audio", audio_model.DEFAULT_SET)
VALUES = audio_model.values_from_entry(ENTRY)
SPECS = {car: vehicle.spec_from_entry(DATA.entry("cars", car)) for car in control_rig.CAR_IDS}
KAZANE = SPECS["kazane"]  # アイドリング850、上限7,200回転。過給は無い
ROAD, KERB, GRASS, GRAVEL = ("asphalt",) * 4, ("kerb",) * 4, ("grass",) * 4, ("gravel",) * 4
UP = (GearEvent("shift_up", 2),)
FIVE_KMH = 5.0 / 3.6


def a_car(speed: float = 20.0, rpm: float = 4000.0, side: float = 0.0, along: float = 0.0, shift_left: int = 0, **changes) -> SimpleNamespace:
    """作り物の車。side と along は、後ろ右の輪の、横と前後の使用率（ほかの輪は0）。"""
    return SimpleNamespace(speed=speed, rpm=rpm, shift_left=shift_left, wheel_sy=[0.0, 0.0, 0.0, side], wheel_util=[0.0, 0.0, 0.0, along], **changes)


def heard(car=None, throttle: float = 0.0, surfaces: tuple = ROAD, impact: float = 0.0, shifts: tuple = (), spec=KAZANE) -> Heard:
    return Heard(car or a_car(), spec, IDLE._replace(throttle=throttle), surfaces, impact, shifts)


def tyres(model: AudioModel, uses, **changes) -> list:
    """使用率の並びを、1 tickずつ流した、タイヤの音の種類の並び（鳴っていなければ None）。"""
    return [kind_of(model.step(heard(a_car(side=use), **changes))) for use in uses]


def kind_of(frame: AudioFrame):
    return None if frame.tyre is None else frame.tyre.kind


@pytest.fixture
def model() -> AudioModel:
    return AudioModel(VALUES)


# --- エンジン ---
@pytest.mark.parametrize("rpm, cents", [(900.0, -1349), (1962.19, 0), (7000.0, 2202), (3924.38, 1200), (0.0, -13126)])
def test_audio_model_engine_pitch_is_the_logarithm_of_the_revs(model, rpm, cents):
    # 1,962.19回転で、音符そのままの高さ。2倍で1オクターブ（1,200セント）上。0回転でも、計算の例外にしない。
    engine = model.step(heard(a_car(rpm=rpm))).engine
    assert engine.cents == cents and type(engine.cents) is int  # Pyxel の detune は、整数しか受けない


@pytest.mark.parametrize("rpm, throttle, gain", [
    (850.0, 0.0, 0.10 * 0.75), (7200.0, 1.0, 0.22), (850.0, 1.0, 0.22 * 0.75), (7200.0, 0.0, 0.10), (4025.0, 0.5, 0.16 * 0.875),
    (400.0, 0.0, 0.10 * 0.75), (9000.0, 1.0, 0.22),  # 回転数の割合は、0〜1に切る
])
def test_audio_model_engine_gain_follows_the_throttle_and_the_revs(model, rpm, throttle, gain):
    assert model.step(heard(a_car(rpm=rpm), throttle)).engine.gain == pytest.approx(gain)


def test_audio_model_engine_ends_of_the_revs_come_from_the_car(model):
    # 同じ回転数でも、上限の高い車（ツバメ。900〜8,200）では、割合が小さい。
    tsubame = SPECS["tsubame"]
    assert (tsubame.idle_rpm, tsubame.redline_rpm) == (900.0, 8200.0)
    assert model.step(heard(a_car(rpm=4550.0), 1.0, spec=tsubame)).engine.gain == pytest.approx(0.22 * 0.875)


def test_audio_model_engine_is_turned_down_but_not_silent_while_shifting(model):
    # 変速中は、アクセルを0とみなす。音は、0にはならない（閉じたときの大きさ）。
    open_, shifting = (model.step(heard(a_car(rpm=7200.0, shift_left=left), 1.0)).engine for left in (0, 1))
    assert open_.gain == pytest.approx(0.22) and shifting.gain == pytest.approx(0.10) and shifting.cents == open_.cents


def test_audio_model_engine_tone_is_of_the_car_and_one_model_serves_every_car(model):
    tones = {car: model.step(heard(spec=spec)).engine.tone for car, spec in SPECS.items()}
    assert tones == {"kazane": ENGINE_NA, "tsubame": ENGINE_NA, "shirogane": ENGINE_TURBO, "arashi": ENGINE_TURBO}


def test_audio_model_engine_sounds_the_same_in_reverse(model):
    # 後退は、ブレーキのペダルで進む。鳴らす量は、車へ渡した駆動の量（指令の throttle）なので、後退でも、アクセルの分が鳴る。本物の車で。
    rigs = control_rig.keep_going("kazane", control_rig.ON, 0.0, lambda rig: InputFrame(brake_digital=1), 90)
    frames = [(rig.car.gear, rig.car.shift_left, model.step(Heard(rig.car, rig.spec, rig.command, ROAD, 0.0, ())).engine.gain) for rig in rigs]
    backwards = [gain for gear, left, gain in frames if gear == vehicle.REVERSE and left == 0]
    assert len(backwards) > 20 and max(backwards) > 0.15  # 閉じたままなら、0.10 まで


# --- 音なし ---
def test_audio_model_nothing_moves_the_state_back_to_the_start(model):
    assert SILENT == AudioFrame(None, None, None, False) and model.step(None) == SILENT
    # スキールの途中：線の間の使用率（1.00）では、鳴り続ける。音なしを挟むと、鳴り始めの線（1.06）に届くまで、鳴らない。
    assert tyres(model, [1.2, 1.0]) == [SKID, SKID]
    assert model.step(None) == SILENT
    assert tyres(model, [1.0, 1.0, 1.05, 1.06]) == [None, None, None, SKID]
    # 接触の間隔、効果音の残り、縁石も、始まりに戻る。
    assert model.step(heard(surfaces=KERB, impact=5.0)).effect.name == CONTACT and model.step(heard()).kerb is True
    model.step(None)
    after = model.step(heard(shifts=UP))
    assert after.effect.name == SHIFT and after.kerb is False
    model.step(None)
    assert model.step(heard(impact=5.0)).effect.name == CONTACT


def test_audio_model_gives_values_that_cannot_be_changed(model):
    frame = model.step(heard(a_car(side=1.2), surfaces=ROAD, impact=3.0))
    for owner, name in ((frame, "kerb"), (frame.engine, "gain"), (frame.tyre, "gain"), (frame.effect, "gain")):
        with pytest.raises(AttributeError):
            setattr(owner, name, 0.0)


# --- スキール ---
def test_audio_model_skid_starts_at_one_line_and_stops_below_the_other_for_six_ticks(model):
    assert tyres(model, [1.0, 1.0599, 1.06, 1.0, 0.97]) == [None, None, SKID, SKID, SKID]  # 鳴り始めは 1.06 から。0.97 ちょうどは、まだ下回っていない
    # 0.97 未満が、6 tick続いたら、その6 tick目で止む。途中で、線の上へ戻れば、数え直す。
    assert tyres(model, [0.96] * 5 + [0.98] + [0.96] * 5) == [SKID] * 11
    assert tyres(model, [0.96, 0.96, 1.05]) == [None, None, None]


@pytest.mark.parametrize("use, cents, gain", [(1.06, -210, 0.30 * (0.25 + 0.75 * 0.18)), (1.22, -50, 0.30 * 0.625), (1.47, 200, 0.30), (3.0, 200, 0.30)])
def test_audio_model_skid_is_louder_and_higher_with_the_amount(model, use, cents, gain):
    # 量は (使用率 − 0.97) ÷ 0.5 を0〜1に切った値。
    tyre = model.step(heard(a_car(side=use))).tyre
    assert tyre == Tyre(SKID, cents, pytest.approx(gain)) and type(tyre.cents) is int


def test_audio_model_skid_never_fades_to_nothing_while_it_sounds(model):
    # 鳴っている間に、使用率が鳴り止みの線を下回っても、量は0までで、大きさは残る。
    model.step(heard(a_car(side=1.2)))
    assert model.step(heard(a_car(side=0.0))).tyre == Tyre(SKID, -300, pytest.approx(0.30 * 0.25))


@pytest.mark.parametrize("side, along", [(1.2, 0.0), (-1.2, 0.0), (0.0, 1.2), (0.0, -1.2), (-0.3, -1.2), (-1.2, 0.3)])
def test_audio_model_skid_sees_the_size_and_not_the_sign(side, along):
    # 横は、滑る向きで符号が変わり、前後は、制動で負。どちらの向きでも、同じに鳴る。
    assert AudioModel(VALUES).step(heard(a_car(side=side, along=along))).tyre == Tyre(SKID, -70, pytest.approx(0.30 * 0.595))


def test_audio_model_skid_listens_only_to_the_wheels_on_the_road(model):
    # 滑っている後ろ右の輪だけが、芝の上。1輪だけなら、走行音にも替わらない。
    assert model.step(heard(a_car(side=2.0), surfaces=("asphalt", "asphalt", "asphalt", "grass"))).tyre is None
    assert kind_of(model.step(heard(a_car(side=2.0), surfaces=("asphalt", "asphalt", "grass", "kerb")))) == SKID  # 縁石は、道の内


def test_audio_model_skid_does_not_sound_at_a_walking_pace(model):
    # 時速5 km 未満では、鳴らず、鳴り始めも見ない。速さが戻っても、鳴り始めの線に届くまで、鳴らない（状態だけが残っていない）。
    def step(speed: float, use: float):
        return kind_of(model.step(heard(a_car(speed=speed, side=use))))

    assert step(1.38, 1.5) is None and step(1.39, 1.0) is None and step(1.39, 1.06) == SKID
    assert step(1.38, 1.5) is None and step(1.39, 1.0) is None and step(1.39, 1.5) == SKID
    assert VALUES.skid_min_speed == pytest.approx(FIVE_KMH, abs=1e-3)
    # 6 tickの数えも、0に戻る（5 tick下回った後で、いったん遅くなっても、続きから数えない）。
    assert [step(20.0, 0.9) for _ in range(5)] == [SKID] * 5
    assert step(1.0, 0.9) is None and step(20.0, 1.06) == SKID and [step(20.0, 0.9) for _ in range(6)] == [SKID] * 5 + [None]


# --- 芝とグラベル ---
@pytest.mark.parametrize("surfaces", [GRASS, GRAVEL, ("grass", "asphalt", "gravel", "kerb"), ("asphalt", "grass", "asphalt", "grass")])
def test_audio_model_two_wheels_off_the_road_roll_instead_of_skidding(model, surfaces):
    assert tyres(model, [1.5]) == [SKID]
    assert model.step(heard(a_car(speed=15.0, side=1.5), surfaces=surfaces)).tyre == Tyre(ROUGH, 0, pytest.approx(0.06))
    assert tyres(model, [1.0, 1.06]) == [None, SKID]  # 道へ戻っても、鳴り始めの線に届くまで、鳴らない


@pytest.mark.parametrize("speed, gain", [(1.99, None), (2.0, 0.12 * 2 / 30), (30.0, 0.12), (60.0, 0.12)])
def test_audio_model_rough_grows_with_the_speed_up_to_a_limit(model, speed, gain):
    tyre = model.step(heard(a_car(speed=speed, side=1.5), surfaces=GRASS)).tyre
    assert tyre is None if gain is None else tyre == Tyre(ROUGH, 0, pytest.approx(gain))


# --- 効果音 ---
@pytest.mark.parametrize("before, after", [(1, 2), (3, 2), (1, vehicle.REVERSE), (vehicle.REVERSE, 1)])
def test_audio_model_every_change_of_the_gear_makes_the_shift_sound(model, before, after):
    assert model.step(heard(shifts=gear_events(before, after))).effect == Effect(SHIFT, pytest.approx(0.20))
    assert model.step(heard(shifts=gear_events(after, after))).effect is None  # 変わらなければ、鳴らない


@pytest.mark.parametrize("impact, gain", [(0.0, None), (0.49, None), (0.5, 0.20 * (0.4 + 0.6 * 0.5 / 15)), (7.5, 0.14), (15.0, 0.20), (40.0, 0.20)])
def test_audio_model_contact_is_louder_with_the_speed_into_the_wall(model, impact, gain):
    effect = model.step(heard(impact=impact)).effect
    assert effect is None if gain is None else effect == Effect(CONTACT, pytest.approx(gain))


def test_audio_model_contacts_are_ten_ticks_apart(model):
    # 毎tick、当たり始めが来ても、鳴るのは、前の接触の音から10 tick空いたtickだけ。
    sounded = [tick for tick in range(31) if model.step(heard(impact=3.0)).effect]
    assert sounded == [0, 10, 20, 30]


def test_audio_model_the_contact_is_not_cut_by_a_shift(model):
    # 同じtickなら接触。接触の音の長さ（23 tick。始めのtickを含む）の間は、変速の音を出さない。接触は、接触を切る。
    assert VALUES.effect_ticks == (12, 23)
    assert model.step(heard(impact=3.0, shifts=UP)).effect.name == CONTACT
    assert [model.step(heard(shifts=UP)).effect for _ in range(22)] == [None] * 22
    assert model.step(heard(shifts=UP)).effect.name == SHIFT
    # 変速の音は、次の変速でも、接触でも、切られる。
    assert model.step(heard(shifts=UP)).effect.name == SHIFT and model.step(heard(impact=3.0)).effect.name == CONTACT


# --- 縁石 ---
def test_audio_model_kerb_sounds_while_a_wheel_is_on_it_and_the_car_moves(model):
    one = ("asphalt", "kerb", "asphalt", "asphalt")
    assert [model.step(heard(a_car(speed=speed), surfaces=surfaces)).kerb for speed, surfaces in ((2.0, one), (1.99, one), (20.0, KERB), (20.0, ROAD))] == [True, False, True, False]


@pytest.mark.parametrize("before, after", [(ROAD, KERB), (KERB, ROAD)])
def test_audio_model_kerb_does_not_change_while_an_effect_remains(model, before, after):
    # 効果音と同じチャンネルなので、途中で替えると、効果音が切れるか、終わった後に、縁石が戻って鳴り続ける。終わったtick（12 tick後）に、いまの値へ合わせる。
    on = before is KERB
    assert model.step(heard(surfaces=before, shifts=UP)).kerb is on  # 鳴らし始めるtickは、前の効果音が無いので、いまの値
    assert [model.step(heard(surfaces=after)).kerb for _ in range(11)] == [on] * 11
    assert model.step(heard(surfaces=after)).kerb is not on


# --- 判定だけの型（SoundJudge）。録る係が、走行の音とは別に、1つ持つ ---
def test_audio_model_judge_kept_through_a_pause_differs_only_until_the_lines_are_crossed_again(model):
    # 走行の音は、ポーズ（None）で、始まりに戻す。録る係の判定は、ポーズの間、呼ばれないだけで、続きから数える。違うのは、鳴り止みと鳴り始めの線の間と、
    # 接触の間隔の残りだけ。
    judge = SoundJudge(VALUES)

    def both(**changes) -> tuple:
        given = heard(**changes)
        frame, judged = model.step(given), judge.step(given)
        return kind_of(frame), judged.tyre, frame.effect is not None and frame.effect.name == CONTACT, judged.contact

    def skid(use: float) -> dict:
        return {"car": a_car(side=use)}

    assert both(**skid(1.2)) == (SKID, SKID, False, False) and both(**skid(1.0), impact=3.0) == (SKID, SKID, True, True)
    assert model.step(None) == model.step(None) == SILENT
    assert both(**skid(1.0)) == (None, SKID, False, False)  # 走行の音は切れて、録る係のほうは、鳴り続けている
    assert both(**skid(1.0), impact=3.0) == (None, SKID, True, False)  # 接触の間隔も、録る係のほうだけ、残っている
    assert both(**skid(1.06)) == (SKID, SKID, False, False)  # 鳴り始めの線に届けば、同じ
    assert [both(impact=3.0)[2:] for _ in range(9)] == [(False, False)] * 6 + [(False, True), (False, False), (True, False)]  # どちらも、前の接触から10 tick
    # 始まりに戻せば、作りたてと同じ。
    judge.start_over()
    assert judge.step(heard(**skid(1.0), impact=3.0)) == SoundJudge(VALUES).step(heard(**skid(1.0), impact=3.0)) == Judged(None, 0.0, False, True)


def test_audio_model_judge_gives_the_amount_and_the_kerb_before_the_hold(model):
    # 量は、走行の音の高さと大きさの元。縁石は、効果音の間の止めを、掛ける前の真偽（止めた後の値を録ると、再生で、同じ止めが2度掛かる）。
    judge = SoundJudge(VALUES)
    assert judge.step(heard(a_car(side=1.22))) == Judged(SKID, pytest.approx(0.5), False, False)
    assert judge.step(heard(a_car(speed=15.0, side=1.5), surfaces=GRASS)) == Judged(ROUGH, 0.0, False, False)
    seen = []
    for tick in range(24):
        given = heard(surfaces=KERB if tick else ROAD, impact=0.0 if tick else 5.0)
        seen.append((model.step(given).kerb, judge.step(given).kerb))
    assert seen == [(False, False)] + [(False, True)] * 22 + [(True, True)]  # 接触の音（23 tick）が終わるまで、走行の音だけが、止めている


# --- 結論から、音の要求を作る口（request）。再生が使う ---
def sounds(**changes) -> Sounds:
    """鳴らすものの無い、毎秒20 mの車の、音の値。"""
    return Sounds(KAZANE, 4000.0, 0.0, 20.0, None, 0.0, False, 0.0, False)._replace(**changes)


def test_audio_model_request_makes_the_same_sound_from_the_judged_values():
    # 判定を自分で済ませて、結論だけを渡しても、世界の値を渡したとき（step）と、全部同じ。乱数の値を、4,000 tick。途中に、音なし（どちらも、始まりに戻る）。
    rng, judge = random.Random(5), SoundJudge(VALUES)
    whole, half, kinds = AudioModel(VALUES), AudioModel(VALUES), collections.Counter()
    for _ in range(4000):
        if rng.random() < 0.01:
            judge.start_over()
            assert whole.step(None) == half.request(None) == SILENT
            continue
        car = a_car(rng.choice((0.5, 1.2, 1.9, 8.0, 40.0)), rng.uniform(800.0, 7500.0), rng.uniform(-1.3, 1.3), rng.uniform(-1.3, 1.3), rng.choice((0, 0, 0, 5)))
        given = heard(
            car, rng.random(), tuple(rng.choice(("asphalt", "asphalt", "asphalt", "kerb", "grass", "gravel")) for _ in range(4)), rng.choice((0.0,) * 12 + (0.4, 0.5, 6.0, 30.0)),
            UP if rng.random() < 0.3 else (), SPECS[rng.choice(control_rig.CAR_IDS)],
        )
        judged = judge.step(given)
        values = Sounds(
            given.spec, car.rpm, 0.0 if car.shift_left else given.command.throttle, car.speed, judged.tyre, judged.amount, judged.kerb, given.impact if judged.contact else 0.0, given.shifts != (),
        )
        frame = half.request(values)
        assert whole.step(given) == frame
        kinds.update((kind_of(frame), frame.effect and frame.effect.name, frame.kerb, judged.kerb is not frame.kerb and "held"))
    assert min(kinds[kind] for kind in (SKID, ROUGH, SHIFT, CONTACT, True, "held")) > 20, kinds


def test_audio_model_request_keeps_the_kerb_and_the_shift_back_while_an_effect_remains(model):
    assert model.request(sounds(contact=5.0, shifted=True)).effect.name == CONTACT  # 同じtickなら接触
    during = [model.request(sounds(kerb=True, shifted=True)) for _ in range(23)]
    assert [(frame.kerb, frame.effect and frame.effect.name) for frame in during] == [(False, None)] * 22 + [(True, SHIFT)]
    # 2つの口を、1つの AudioModel に、混ぜて呼んでよい。None は、どちらの口でも、判定（スキール、接触の間隔）も含めて、始まりに戻す。
    for silence in (model.step, model.request):
        assert model.step(heard(a_car(side=1.2), impact=5.0)).effect.name == CONTACT and tyres(model, [1.0]) == [SKID]
        assert silence(None) == SILENT and tyres(model, [1.0]) == [None]
        assert model.request(sounds(shifted=True, kerb=True)) == AudioFrame(audio_model.engine_sound(VALUES, KAZANE, 4000.0, 0.0), None, Effect(SHIFT, pytest.approx(0.20)), True)
        assert silence(None) == SILENT
        assert model.step(heard(impact=5.0)).effect.name == CONTACT and silence(None) == SILENT


# --- 定義データ ---
def problems_after(change) -> list:
    entry = copy.deepcopy(ENTRY)
    change(entry)
    return [(".".join(map(str, path)), text) for path, text in audio_model.audio_problems(entry)]


def test_audio_model_shipped_values_have_no_problem_and_the_check_is_in_the_table():
    assert audio_model.audio_problems(ENTRY) == [] and TABLES["audio"].check is audio_model.audio_problems
    assert [tone["number"] for tone in ENTRY["tones"]] == list(range(audio_model.TONE_COUNT))
    # MML のある鍵を、全部挙げている（足した鍵を、検査から漏らさない）。
    found = []

    def walk(value, path: str) -> None:
        for key, inner in value.items():
            if isinstance(inner, dict):
                walk(inner, f"{path}{key}.")
            elif isinstance(inner, str) and "@" in inner:
                found.append(path + key)

    walk({key: value for key, value in ENTRY.items() if key != "tones"}, "")
    assert sorted(found) == sorted(audio_model.MML_PATHS)


@pytest.mark.parametrize("mml, numbers", [
    ("T600 Q100 @4 V127 @GLI1{*,*} O0 L24 C", (4,)), ("@7 @ENV1{127,8} C @0 @ENV2{120,24,0} C", (7, 0)), ("@ 1 2 C", (12,)), ("C", ()), ("@VIB3{1,2,3} C @", ()),
])
def test_audio_model_reads_the_tone_numbers_of_an_mml(mml, numbers):
    # 名の付いた指定（@ENV1 など）の番号は、音色ではない。空白は無視する（Pyxel と同じ）。
    assert audio_model.tone_numbers(mml) == numbers


@pytest.mark.parametrize("change, want", [
    (lambda entry: entry["skid"].update(mml="T600 @8 C"), [("skid.mml", "tone @8 is not in the table of tones")]),
    (lambda entry: entry["engine"]["mml"].update(turbo="T600 @44 C @9 C"), [("engine.mml.turbo", f"tone @{number} is not in the table of tones") for number in (44, 9)]),
    (lambda entry: entry["effects"]["shift"].update(mml="T120 C"), [("effects.shift.mml", "names no tone (@number)")]),
    (lambda entry: entry["tones"][5].update(number=4), [("tones.5.number", "tone 4 is defined twice"), ("engine.mml.turbo", "tone @5 is not in the table of tones")]),
    (lambda entry: entry["tones"][4].update(wavetable=[]), [("tones.4.wavetable", "0 samples for the source 'wave' (a wave needs them, a noise has none)")]),
    (lambda entry: entry["tones"][6].update(wavetable=[1]), [("tones.6.wavetable", "1 samples for the source 'short_noise' (a wave needs them, a noise has none)")]),
    (lambda entry: entry["tones"][1].update(wavetable=[2, 0]), [("tones.1.wavetable", "2 does not fit in 1 bits (0..1)")]),
    (lambda entry: entry["skid"].update(use_off=1.06), [("skid.use_off", "1.06 is not below use_on (1.06)")]),
    (lambda entry: entry["rough"].update(min_speed_m_s=30.0), [("rough.min_speed_m_s", "30.0 is not below full_speed_m_s (30.0)")]),
    (lambda entry: entry["contact"].update(full_speed_m_s=0.5), [("contact.min_speed_m_s", "0.5 is not below full_speed_m_s (0.5)")]),
])
def test_audio_model_contradictions_between_the_values_are_problems(change, want):
    assert problems_after(change) == want


# --- 本物の世界で：接触 ---
def at_the_wall():
    """アカネ・ショートの直線で、壁の手前に、壁へ向けて置いた世界。毎秒20 m、3速。返すのは (世界, 進める関数)。"""
    sim = input_reference.make_sim(start=input_reference.tool_start("kazane", "akane_short"))
    x, z, heading = sim.track.pose_at(sim.s)
    sim.place_car(x, z, heading + 1.5, 20.0)
    assert sim.car.gear >= 3
    return sim


def run_world(sim, model: AudioModel, ticks: int, frame: InputFrame = NEUTRAL) -> list:
    """世界を ticks 進めて、音の要求と、その tick の (壁に当たった回数, 当たり始めの速さ, 変速の出来事) を並べる。"""
    rows = []
    for _ in range(ticks):
        gear = sim.car.gear
        sim.step(frame)
        shifts = gear_events(gear, sim.car.gear)
        rows.append((model.step(audio_model.heard_from(sim, shifts)), sim.wall_hits, sim.impact, shifts))
    return rows


def test_audio_model_a_real_hit_is_heard_and_the_downshift_after_it_is_not(model):
    # 壁に正面から当たると、速さが落ちて、すぐ後のtickに、ATが下げる。その変速の音が、接触の音を消さない（接触の後の23 tick）。
    rows = run_world(at_the_wall(), model, 200)
    hits = [tick for tick, (_, count, _, _) in enumerate(rows) if count > (rows[tick - 1][1] if tick else 0)]
    first = hits[0]
    assert rows[first][0].effect == Effect(CONTACT, pytest.approx(0.20)) and rows[first][2] > 15.0  # 毎秒15 m より速く当たった。いちばん大きい音
    during = rows[first + 1:first + 23]
    assert any(shifts for _, _, _, shifts in during)  # 接触の音の間に、変速が起きている（場面が、ぬるくなっていない）
    assert not [frame.effect for frame, _, _, _ in during if frame.effect and frame.effect.name == SHIFT]
    # 鳴った接触は、当たり始めのtickだけ。押し付けている間は、鳴らない。
    sounded = [tick for tick, (frame, _, _, _) in enumerate(rows) if frame.effect and frame.effect.name == CONTACT]
    assert set(sounded) <= set(hits) and all(rows[tick][2] >= 0.5 for tick in sounded)


def test_audio_model_pausing_right_after_a_hit_does_not_play_it_again():
    # アプリと同じ決め方（世界を進めなかった更新は None）で、当たった次の更新にポーズを開き、閉じる。ポーズを閉じた更新は、画面は走行でも、世界は進まず、
    # 世界には、当たり始めの速さが、残っている。
    flow, model, contacts = input_reference.make_flow(input_reference.tool_start("kazane", "akane_short")), AudioModel(VALUES), 0
    session = flow.session
    x, z, heading = session.track.pose_at(session.s)
    session.place_car(x, z, heading + 1.5, 20.0)
    pause, screens = InputFrame(held=frozenset({"pause"}), pressed=frozenset({"pause"})), []

    def update(frame: InputFrame) -> AudioFrame:
        held = flow.held_ticks
        flow.step(frame)
        return model.step(None if flow.held_ticks != held else audio_model.heard_from(flow.session, ()))

    while session.impact == 0.0:
        assert session.tick < 200
        contacts += update(NEUTRAL).effect is not None
    assert contacts == 1
    for frame in (pause, NEUTRAL, NEUTRAL, pause):
        assert update(frame) == SILENT
        screens.append(flow.screen)
    assert screens == ["pause", "pause", "pause", "race"] and session.impact > 0.0
    assert [update(NEUTRAL).effect for _ in range(30)] == [None] * 30


# --- 本物の世界で：運転役の走り ---
# 指紋の筋書き akane_2400 の走り（シロガネ、アカネ・ショートの、T4まで）を、周回の条件のグリップの使い方で、デジタルの判断の刻みのずれの全部（7通り）。
# 1つの走りだけで見ると、縁石を踏むか、いつ鳴るかが、走りに効く値の小さな違いで変わる（エンジンブレーキを強めたときに、2度崩れた）。
AKANE_LAPS = tuple(dataclasses.replace(scripted.AKANE, driver=dataclasses.replace(scripted.DRIVE.driver, seed=seed)) for seed in range(7))


def played(recipe):
    """運転役の組を、世界で回す。1 tick進めるごとに、(世界, 音の要求) を渡す。変速の出来事は、渡さない（効果音が鳴らないので、縁石は、いつも、いまの値）。"""
    _, script = scripted.script_of(recipe)
    sim, model = input_reference.make_sim(scripted.WORLD_SEED, start=recipe.start), AudioModel(audio_reference.audio_values())
    for tick in range(recipe.ticks):
        sim.step(input_reference.frame_at(script, tick))
        yield sim, model.step(audio_model.heard_from(sim, ()))


@pytest.mark.parametrize("recipes, seen", [((scripted.DRIVE,), "rough"), (AKANE_LAPS, "kerb")], ids=["rough", "kerb"])
def test_audio_model_hears_the_throttle_and_the_road_of_the_real_world(recipes, seen):
    # 世界から、音に要る値を作る所（heard_from）は、アプリも、道具の参照も使う。渡し間違いは、両方に同じに写り、鳴らした数を照らす道具 run では見えない。
    # ここで、世界を直に読んで、手で書いた式の値と、1 tickずつ照らす。
    counts = dict.fromkeys(("rough", "kerb", "open", "closed"), 0)
    for sim, frame in (row for recipe in recipes for row in played(recipe)):
        car, spec, off_road = sim.car, sim.spec, sum(surface in ("grass", "gravel") for surface in sim.wheel_surfaces)
        throttle = 0.0 if car.shift_left else sim.command.throttle
        revs = min(max((car.rpm - spec.idle_rpm) / (spec.redline_rpm - spec.idle_rpm), 0.0), 1.0)
        assert frame.engine.gain == pytest.approx((0.10 + 0.12 * throttle) * (0.75 + 0.25 * revs)) and frame.engine.cents == round(1200 * math.log2(car.rpm / 1962.19))
        rough = off_road >= 2 and car.speed >= 2.0
        assert (kind_of(frame) == ROUGH) is rough and frame.kerb is ("kerb" in sim.wheel_surfaces and car.speed >= 2.0)
        if rough:
            assert frame.tyre.gain == pytest.approx(0.12 * min(car.speed / 30.0, 1.0))
        for key, value in (("rough", rough), ("kerb", frame.kerb), ("open", throttle > 0.5), ("closed", throttle == 0.0)):
            counts[key] += value
    # 場面が、ぬるくなっていない（実測は、走行音が30、縁石が、7つの走りを合わせて約300 tick。アクセルは、どちらも、開けも閉じもする）。
    assert counts[seen] >= {"rough": 20, "kerb": 100}[seen] and min(counts["open"], counts["closed"]) > 100, counts


# --- 合格の線（スキール） ---
def skid_counts(recipe) -> tuple:
    """運転役の組を、世界で回す。返すのは (スキールを鳴らしているtick, 時速5 km以上のtick, ブレーキの掛かっているtick, 鳴り始めの数)。"""
    rolling, braking, kinds = 0, 0, []
    for sim, frame in played(recipe):
        kinds.append(kind_of(frame))
        rolling += sim.car.speed >= FIVE_KMH
        braking += sim.command.brake > 0.02
    return kinds.count(SKID), rolling, braking, starts_of(kinds)


def starts_of(kinds: list) -> int:
    return sum(kind == SKID != before for before, kind in zip([None, *kinds], kinds))


def test_audio_model_line_a_clean_lap_skids_a_little_but_not_all_the_time():
    skids, rolling, _, starts = skid_counts(scripted.DRIVE)
    assert 0.02 <= skids / rolling <= 0.20 and starts >= 1, (skids / rolling, starts)  # 実測は、3.6%（1回）


def test_audio_model_line_clean_laps_of_akane_skid_for_about_as_long_as_they_brake():
    # 運転役の走りでは、スキールは、ほとんどがブレーキ中に鳴る。鳴っている長さを、走っている時間でなく、ブレーキの時間に対して見る：走りに効く値を変えると、
    # 踏む時間が変わって、走っている時間に対する割合は動くが（エンジンブレーキを強めたとき、9%から7%へ）、この割合は、ほとんど動かない（グリップ1.25倍の車の、
    # エンジンブレーキを強める前が0.97〜1.04、後が0.95〜1.01）。鳴り始めの線を高くした音（1.10）では、前も後も 0.82〜0.87。
    rows = [skid_counts(recipe) for recipe in AKANE_LAPS]
    skids, rolling, braking = (sum(row[index] for row in rows) for index in range(3))
    assert 0.90 <= skids / braking <= 1.20, (skids, braking)
    assert 0.03 <= skids / rolling <= 0.30 and min(row[3] for row in rows) >= 2, rows  # 鳴りっぱなしでも、1度きりでもない（設計の上の線は30%）


def skids_of(rigs) -> list:
    """挙動の場面の部品を回して、(Rig, スキールが鳴っているか) を並べる。4輪とも舗装。Rig は、使い回されるので、tickごとの値は、その場で取る。"""
    model = AudioModel(VALUES)
    return [(rig.car.speed, control_rig.slip_deg(rig.car), kind_of(model.step(Heard(rig.car, rig.spec, rig.command, ROAD, 0.0, ())))) for rig in rigs]


@pytest.mark.parametrize("car_id", control_rig.CAR_IDS)
def test_audio_model_line_full_braking_and_a_launch_do_not_stutter(car_id):
    # アシストは、使用率を、1のすぐ上と下で行き来させる。鳴り始めと鳴り止みの線を分けてあるので、鳴り始めを、くり返さない。
    braking = skids_of(control_rig.keep_going(car_id, control_rig.ON, 150.0, lambda rig: InputFrame(brake_analog=1.0), 400))
    stopped = next(index for index, (speed, _, _) in enumerate(braking) if speed < 0.5)  # 止まるまで（踏み続けると、後退に入る）
    assert 1 <= starts_of([kind for *_, kind in braking[:stopped]]) <= 3  # 実測は、4車種とも1回
    launch = skids_of(control_rig.keep_going(car_id, control_rig.ON, 0.0, lambda rig: InputFrame(throttle_analog=1.0), 300))
    assert launch[-1][0] > 15.0 and starts_of([kind for *_, kind in launch]) <= 3  # 実測は、シロガネだけ1回


@pytest.mark.parametrize("car_id, kmh", [("kazane", 55.0), ("shirogane", 60.0), ("shirogane", 80.0), ("shirogane", 110.0)])
def test_audio_model_line_a_spin_is_heard_to_the_left_and_to_the_right(car_id, kmh):
    # アシストOFFで、舵いっぱい、全開を続ける。滑り角が25度を超えてから、毎秒2 mを割るか、7秒たつまでの、時速5 km以上のtickの、9割以上で鳴る。
    found = []
    for way in (1, -1):
        rows = skids_of(control_rig.keep_going(car_id, control_rig.OFF, kmh, control_rig.full_steer_and_throttle(way)))
        begin = next(index for index, (_, slip, _) in enumerate(rows) if abs(slip) > 25.0)
        end = next((index for index, (speed, _, _) in enumerate(rows) if index > begin and speed < 2.0), len(rows))
        kinds = [kind for speed, _, kind in rows[begin:end] if speed >= FIVE_KMH]
        assert len(kinds) > 100 and kinds.count(SKID) >= 0.9 * len(kinds), (way, len(kinds))  # 実測は、どれも100%（199〜287 tick）
        found.append((len(kinds), kinds.count(SKID)))
    assert found[0] == found[1]  # 左右で同じ
