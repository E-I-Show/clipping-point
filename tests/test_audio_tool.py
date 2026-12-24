"""道具 audio（tools/audio_check.py）の、録れた音を調べる所と、音の要求の参照（tools/audio_reference.py）、道具 run の確かめ audio のテスト。

音は鳴らさない（作り物の波を調べる）。Pyxelは使わない。実際に鳴らして録るのは、道具 audio そのもの（全体の検証の手順）。
"""
import json
import math
import sys
from array import array

import pytest

import audio_check
import audio_reference
import input_reference
import run as run_tool
from _common import load_budgets
from cp_core.input_frame import NEUTRAL, InputFrame
from cp_core.vehicle import REVERSE

BUDGETS = load_budgets()
RATE = audio_check.RATE
CHECKS = [f"{name}_{tone}_{rpm}" for tone in ("na", "turbo") for rpm in (900, 7000) for name in ("pitch", "octave")]
CHECKS += ["engine_peak_na", "engine_peak_turbo", "skid_rises", "silent", "clipped"]


def wave(hz: float, seconds: float, size: float = 0.2, half: float = 0.3, double: float = 0.0) -> array:
    """点火の周波数 hz の、作り物のエンジンの音。山の高さが不ぞろいな形（半分の高さの成分 half）と、倍音（2倍の double と、3倍）を混ぜる。山は、いちばん大きい値の size 倍。"""
    turn = 2.0 * math.pi * hz / RATE
    values = [
        math.sin(turn * index) + half * math.sin(0.5 * turn * index) + double * math.sin(2.0 * turn * index) + 0.3 * math.sin(3.0 * turn * index)
        for index in range(round(seconds * RATE))
    ]
    scale = size * audio_check.FULL / max(map(abs, values))
    return array("h", (round(scale * value) for value in values))


def recording(**changes) -> dict:
    """問題の無い、区切りごとの音。changes は、その区切りだけを替える。"""
    cuts = {f"{tone}_{rpm}": wave(rpm / 30.0, 1.6) for tone in ("na", "turbo") for rpm in (900, 7000)}
    cuts |= {f"peak_{tone}": wave(240.0, 0.3, 0.22) for tone in ("na", "turbo")}
    cuts |= {"skid_0.0": wave(1374.0, 0.2, 0.05), "skid_0.5": wave(1374.0, 0.2, 0.12), "skid_1.0": wave(1374.0, 0.2, 0.2)}
    cuts |= {"all": wave(240.0, 0.5, 0.6), "stopping": array("h", [900, -40]), "silent": array("h", [0, 1, -1, 0])}
    return {**cuts, **changes}


def failed(cuts: dict, samples=None) -> list:
    samples = array("h", [value for part in cuts.values() for value in part]) if samples is None else samples
    checks, _ = audio_check.judge(cuts, samples, BUDGETS)
    assert [name for name, _, _ in checks] == CHECKS and all(message for _, _, message in checks)
    return [name for name, ok, _ in checks if not ok]


# --- 高さの測り方 ---
@pytest.mark.parametrize("hz", [30.0, 41.0, 100.0, 233.3])
def test_audio_tool_finds_the_firing_frequency_finer_than_the_line(hz):
    assert audio_check.strongest_hz(wave(hz, 1.6), hz / 1.4, hz * 1.4) == pytest.approx(hz, rel=0.002)


def test_audio_tool_looks_only_near_the_wanted_frequency():
    # 点火の半分の高さの成分のほうが強くても、探す範囲の外なので、取り違えない。
    assert audio_check.strongest_hz(wave(100.0, 1.6, half=3.0), 100.0 / 1.4, 140.0) == pytest.approx(100.0, rel=0.002)


# --- 判定 ---
def test_audio_tool_clean_recording_passes():
    assert failed(recording()) == []


@pytest.mark.parametrize("changes, names", [
    ({"na_900": wave(30.0 * 1.04, 1.6)}, ["pitch_na_900"]),
    ({"turbo_7000": wave(7000 / 30.0 * 0.96, 1.6)}, ["pitch_turbo_7000"]),
    ({"na_900": wave(35.65, 1.6)}, ["pitch_na_900"]),  # 高さの符号が逆（約4,280回転の音。そのエンジンの1周期の周波数が、探す範囲に入る）
    # ちょうど1オクターブ高い（探す範囲に入るのは、弱い半分の成分）、低い（入るのは、2倍の倍音）。どちらも、見つけた所は、期待する周波数と同じになる。
    ({"na_900": wave(60.0, 1.6, half=0.06)}, ["octave_na_900"]),
    ({"turbo_7000": wave(7000 / 15.0, 1.6, half=0.06)}, ["octave_turbo_7000"]),
    ({"turbo_900": wave(15.0, 1.6, double=0.5)}, ["octave_turbo_900"]),
    ({"na_7000": wave(7000 / 60.0, 1.6, double=0.5)}, ["octave_na_7000"]),
    ({"peak_na": wave(240.0, 0.3, 0.22 * 0.22)}, ["engine_peak_na"]),  # 大きさを、二重に掛けた
    ({"peak_turbo": wave(240.0, 0.3, 0.30)}, ["engine_peak_turbo"]),
    ({"skid_0.5": wave(1374.0, 0.2, 0.2)}, ["skid_rises"]),
    ({"skid_1.0": wave(1374.0, 0.2, 0.05)}, ["skid_rises"]),
    ({"silent": array("h", [0, 51])}, ["silent"]),
    ({"silent": array("h", [-2000])}, ["silent"]),
])
def test_audio_tool_each_deviation_fails_under_its_own_name(changes, names):
    assert failed(recording(**changes)) == names


@pytest.mark.parametrize("value", [32767, -32767, -32768])
def test_audio_tool_one_clipped_sample_anywhere_fails(value):
    assert failed(recording(), array("h", [0, 32766, -32766, value])) == ["clipped"]
    assert failed(recording(), array("h", [0, 32766, -32766])) == []


# --- 録れていない ---
def test_audio_tool_nothing_recorded_is_told_apart_from_silence():
    # 無音の確かめは、録れていないだけでも通る。先に、鳴っているはずの所の大きさと、長さを見る。
    sequence = audio_check.parts()
    whole = round(sum(len(part.frames) for part in sequence) / 60 * RATE)
    assert audio_check.not_recorded(recording(), sequence, whole) == []
    assert audio_check.not_recorded(recording(), sequence, whole // 2) == ["length"]
    assert audio_check.not_recorded(recording(na_900=array("h", [0] * 100)), sequence, whole) == ["na_900"]
    assert audio_check.not_recorded(recording(silent=array("h")), sequence, whole) == ["silent"]  # 音なしの所も、録れてはいる
    lost = audio_check.not_recorded({}, sequence, 0)
    assert lost == ["length", *(part.name for part in sequence if part.sounding), "silent"]


def run_main(monkeypatch, capsys, tmp_path, outcome: int, raw=None, marks=None, budgets=BUDGETS) -> tuple:
    """流す側を、偽物に替えて main() を回す。raw は録れた音、marks は区切りの控え（どちらも、無ければ書かない）。"""
    work = tmp_path / "audio"
    work.mkdir(exist_ok=True)
    (work / "sound.raw").write_bytes(b"\x01\x00" * RATE * 20)  # 前回の音。読まれたら、録れたことになる

    def fake_run(cmd, timeout=None, env=None, cwd=None):
        assert env["SDL_AUDIODRIVER"] == "disk" and env["SDL_DISKAUDIOFILE"] == str(work / "sound.raw") and cmd[-1] == "--feed"
        if raw is not None:
            (work / "sound.raw").write_bytes(raw)
        if marks is not None:
            (work / "marks.json").write_text(json.dumps(marks), encoding="utf-8")
        return outcome, "", ""

    for name, value in (("WORK", work), ("RAW", work / "sound.raw"), ("MARKS", work / "marks.json"), ("run", fake_run), ("load_budgets", lambda: budgets)):
        monkeypatch.setattr(audio_check, name, value)
    monkeypatch.setattr(sys, "argv", ["audio_check.py"])
    return audio_check.main(), capsys.readouterr().out.strip().splitlines()[-1]


def test_audio_tool_is_incomplete_without_a_recording(monkeypatch, capsys, tmp_path):
    marks = [[part.name, index * 100] for index, part in enumerate(audio_check.parts())] + [["", 9999]]
    code, line = run_main(monkeypatch, capsys, tmp_path, 0, None, marks)  # 音が、1つも書かれていない（前回の音は、先に消える）
    assert code == 2 and line.startswith("audio: INCOMPLETE checks=0 recorded_s=0.00 reason=not_recorded lost=length,na_900,")
    code, line = run_main(monkeypatch, capsys, tmp_path, 0, bytes(2 * RATE * 13), marks)  # 長さはあるが、全部0
    assert code == 2 and "recorded_s=13.00 reason=not_recorded lost=na_900," in line
    assert run_main(monkeypatch, capsys, tmp_path, 1) == (2, "audio: INCOMPLETE checks=0 reason=feed_failed feed_exit=1")
    assert run_main(monkeypatch, capsys, tmp_path, None) == (2, "audio: INCOMPLETE checks=0 reason=timeout feed_exit=None")
    assert run_main(monkeypatch, capsys, tmp_path, 0) == (2, "audio: INCOMPLETE checks=0 reason=feed_failed feed_exit=0")  # 控えが無い
    left = {key: value for key, value in BUDGETS.items() if key != "audio_silent_peak_max"}
    assert run_main(monkeypatch, capsys, tmp_path, 0, budgets=left) == (2, "audio: INCOMPLETE checks=0 reason=no_audio_budgets missing=audio_silent_peak_max")


def test_audio_tool_cuts_off_the_head_of_each_part():
    samples = array("h", range(20000))
    skip = round(audio_check.MARGIN_S * RATE)
    cuts = audio_check.cut(samples, [["a", 0], ["b", 6000], ["c", 9000], ["", 20000]])
    assert (cuts["a"][0], cuts["a"][-1], len(cuts["b"]), cuts["c"][0], cuts["c"][-1]) == (skip, 5999, 0, 9000 + skip, 19999)


def test_audio_tool_plays_what_it_says(monkeypatch):
    # 高さは、2つの音色の、2つの回転数を、2秒以上ずつ。重ねる所は、どれも、いちばん大きい要求。合わせて、およそ12秒。
    parts = {part.name: part for part in audio_check.parts()}
    assert all(len(parts[name].frames) >= 120 and len(set(parts[name].frames)) == 1 for name in ("na_900", "na_7000", "turbo_900", "turbo_7000"))
    assert (parts["na_900"].frames[0].engine.cents, parts["turbo_7000"].frames[0].engine.cents) == (-1349, 2202)
    assert parts["peak_na"].frames[0].engine.gain == pytest.approx(0.22) and parts["peak_turbo"].frames[0].engine.tone == "turbo"
    loud = parts["all"].frames
    assert all((frame.engine.gain, frame.tyre.gain, frame.kerb) == (pytest.approx(0.22), pytest.approx(0.30), True) for frame in loud)
    assert loud[0].effect.gain == loud[-1].effect.gain == pytest.approx(0.20)  # 音なしへ移る直前にも、鳴らし始める（途中で止まることを見る）
    assert [name for name in parts][-3:] == ["all", "stopping", "silent"] and not parts["silent"].sounding
    assert 11.0 <= sum(len(part.frames) for part in parts.values()) / 60 <= 13.0


# --- 参照と、道具 run の確かめ ---
def test_audio_tool_reference_counts_what_a_run_should_play():
    listener, sim = audio_reference.Listener(), input_reference.make_sim()
    listener.skip(3)
    for tick in range(200):
        input_reference.advance(sim, InputFrame(brake_digital=1) if tick < 100 else NEUTRAL, listener)
    listener.skip(1)
    report = listener.report()
    # 後退へ入る変速が1回。後退の空転で、スキールも鳴る（続けて鳴っている間は、鳴り始めは1回）。
    assert sim.car.gear == REVERSE and 0 < report["skid"] < 200 and report == {
        "engine": 200, "skid": report["skid"], "rough": 0, "kerb": 0, "skid_starts": 1, "effects": {"shift": 1, "contact": 0}, "stops": 0, "samples": 0,
    }
    report["effects"]["shift"] = 9
    assert listener.report()["effects"]["shift"] == 1


def test_audio_tool_reference_and_the_player_report_the_same_items():
    from test_audio import NO_COUNT

    assert audio_reference.Listener().report() == NO_COUNT and audio_reference.Listener(None, 2).report() == {**NO_COUNT, "samples": 2}


def test_audio_tool_run_shows_the_counts_and_does_not_stop_on_a_strange_result():
    audio = {"engine": 900, "skid": 61, "rough": 70, "kerb": 3, "skid_starts": 2, "effects": {"shift": 1, "contact": 4}, "stops": 0}
    assert run_tool.audio_words(audio) == "audio=900/61:2/70/3/1/4"
    for strange in (None, {}, 5, {**audio, "effects": None}):
        assert run_tool.audio_words(strange) == "audio=None"
