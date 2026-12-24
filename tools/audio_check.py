"""音の回帰。決めた音の要求を、実時間で鳴らして録り、録れた音を調べる（全体の検証の手順 audio。約15秒）。

  python3 tools/audio_check.py

別のプロセス（この道具を --feed で呼んだもの）が、Pyxelを画面なしで始め、決めた音の要求の列（parts()）を、毎秒60回、出荷する鳴らす側（cp_app/audio.py の AudioPlayer。
音量10）へ流す。音の出口は、SDLの「ファイルへ書く出口」（SDL_AUDIODRIVER=disk、SDL_DISKAUDIOFILE）で、全部のチャンネルを混ぜた後の音が、そのまま書かれる
（16ビット、モノラル、毎秒22,050個。試作の実測）。調べるのは、標準ライブラリだけ。
速い経路（道具 run の既定）では、音は実時間で進むので、録っても、時刻が合わない。だから、必ず実時間で流す。
音の要求の値は、出荷するコード（cp_core/audio_model.py）と、出荷する定義データから作る。期待する値（下）は、この道具の側に書く。
調べること：
  pitch_…       点火の周波数（回転数 ÷ 30。900回転で30.0 Hz、7,000回転で233.3 Hz）が、±3%の内。2つの音色の、両方の回転数。1つの回転数を2秒以上保ち、
                その前後（÷1.4〜×1.4）だけを、細かく刻んだ周波数で探す（短い区間のFFTは、刻みが粗く、正しい音でも外れる）
  octave_…      見つけた所が、その半分と2倍の所の、どちらよりも強い（探す範囲の中だけを見ると、ちょうど1オクターブ違う音の、倍音か、半分の成分を、点火と読む）
  engine_peak_… アクセル1、上限の回転数の、エンジンだけの山が、32767 × 0.22 の±20%の内（大きさを、二重に掛ける誤りを拾う）。2つの音色
  skid_rises    スキールの大きさが、滑りの量（0、0.5、1）とともに上がる
  silent        音なし（ポーズ）を受けた後が、無音（直前まで、エンジン、スキール、縁石、接触の全部が鳴っている所から）
  clipped       頭打ち（±32767に届いた所）が0。いちばん大きく重なる所（エンジンの上限、スキールの量1、強さ1の接触）を含む、録った全部で見る
線は tools/budgets.json の audio_ で始まる値。
録った音の中の、どこが、どの要求の分かは、流す側が、要求の区切りごとに、書かれたファイルの大きさを控えて分ける（MARGIN_S の注）。
終了コード：0＝合格、1＝問題あり、2＝回り切れない（流す側が落ちた、時間切れ、録れた長さが足りない、鳴っているはずの所の大きさが0。reason=not_recorded。
無音の確かめは、録れていないだけでも通るので、先に見る）。
最後の1行：recorded_s は録れた長さ（秒）、…_hz は測った点火の周波数、pitch_off は期待との差の最大（%）、octave_share は octave_… の割合の最大、engine_peak は山（32767 に対する割合。2つの音色）、
skid_rms は量0、0.5、1の大きさ、silent_peak と clipped は、上のとおり。
音の良し悪しは、見ない（人が聴いて決める）。
"""
import argparse
import cmath
import json
import math
import os
import shutil
import sys
from array import array
from pathlib import Path
from typing import NamedTuple

import input_reference
from _common import FAIL, INCOMPLETE, OK, OUT, child_env, finish, load_budgets, run, show_tail

from cp_core import vehicle  # noqa: E402 - cp_core への道は、input_reference が足す
from cp_core.audio_model import CONTACT, DEFAULT_SET, SILENT, AudioFrame, effect_sound, engine_sound, skid_sound, values_from_entry  # noqa: E402
from cp_core.fixed_loop import TICK_HZ  # noqa: E402

WORK = OUT / "audio"
RAW, MARKS = WORK / "sound.raw", WORK / "marks.json"  # 録れた音と、区切りの控え
RATE = 22050  # 録れる音の、毎秒の値の数
FULL = 32767  # 値の、いちばん大きい大きさ（頭打ちの所）
VOLUME = 10  # 音量の設定
CAR_OF = {"na": "kazane", "turbo": "shirogane"}  # 音色の名 → その音色で鳴る車
RPMS = (900, 7000)  # 高さを見る回転数
FIRING_DIVISOR = 30.0  # 点火の周波数 = 回転数 ÷ 30（4気筒の4ストローク）
ENGINE_PEAK = 0.22  # アクセル1、上限の回転数の、エンジンの山（32767 に対する割合）
SEARCH = 1.4  # 高さを探す範囲（期待する周波数の ÷ と ×）
SKID_AMOUNTS = (0.0, 0.5, 1.0)
CONTACT_GAP = 25  # 重ねる所で、接触の音を鳴らし直す間（tick）
SILENT_PART = "silent"  # 音なしの確かめに使う区切りの名
# 区切りの頭の、見ない長さ（秒）。書かれたファイルの大きさは、4,096バイト（約0.09秒）ずつ増え、鳴らした値が音に出るのも、最大で約0.05秒遅れる
# （音源が1度に作る約0.023秒と、音符1つ分）ので、控えた大きさは、本当の区切りより、その分だけ手前。区切りの終わりは、次の控えまでなので、余りは要らない。
MARGIN_S = 0.2
RECORDED_MIN_SHARE = 0.8  # 録れた長さが、流した長さの、この割合より短ければ、録れていない
BUDGET_PITCH, BUDGET_PEAK, BUDGET_SILENT = BUDGET_KEYS = ("audio_pitch_tolerance", "audio_peak_tolerance", "audio_silent_peak_max")


# --- 音の要求の列 ---
class Part(NamedTuple):
    """音の要求の区切り。"""

    name: str
    frames: tuple  # 毎tickの、音の要求
    sounding: bool = True  # 鳴っているはずか


def parts() -> tuple:
    """流す、音の要求の列。合わせて、約12.6秒。"""
    data = input_reference.load_data()
    values = values_from_entry(data.entry("audio", DEFAULT_SET))
    specs = {tone: vehicle.spec_from_entry(data.entry("cars", car)) for tone, car in CAR_OF.items()}

    def engine(tone: str, rpm: float) -> AudioFrame:
        return AudioFrame(engine_sound(values, specs[tone], rpm, 1.0), None, None, False)

    def hold(frame: AudioFrame, seconds: float) -> tuple:
        return (frame,) * round(seconds * TICK_HZ)

    made = [Part(f"{tone}_{rpm}", hold(engine(tone, rpm), 2.2)) for tone in CAR_OF for rpm in RPMS]
    made += [Part(f"peak_{tone}", hold(engine(tone, specs[tone].redline_rpm), 0.5)) for tone in CAR_OF]
    made += [Part(f"skid_{amount}", hold(AudioFrame(None, skid_sound(values, amount), None, False), 0.45)) for amount in SKID_AMOUNTS]
    # 全部を重ねる。縁石のループの上に、強さ1の接触を、くり返し鳴らす。最後のtickでも鳴らし、鳴っている途中で、音なしへ移る。
    loudest = engine("na", specs["na"].redline_rpm)._replace(tyre=skid_sound(values, 1.0), kerb=True)
    contact = loudest._replace(effect=effect_sound(values, CONTACT, 1.0))
    ticks = 2 * CONTACT_GAP + 1
    made.append(Part("all", tuple(contact if tick % CONTACT_GAP == 0 else loudest for tick in range(ticks))))
    # 止めた直後は、波の途中から0へ、ならされながら戻る（約0.25秒。聞こえない、ゆっくりした値。実測）。その分を、別の区切りに分けて、見ない。止め忘れた接触の音（0.375秒）は、
    # その後にも残るので、見える。
    made += [Part("stopping", hold(SILENT, 0.1), sounding=False), Part(SILENT_PART, hold(SILENT, 0.5), sounding=False)]
    return tuple(made)


# --- 流す側（別のプロセス） ---
def feed(sequence, volume: int = VOLUME, marks: Path = MARKS) -> None:
    """Pyxelを画面なしで始め、音の要求の列を、実時間で、鳴らす側へ流す。sequence は、(区切りの名, 音の要求の並び) の並び。
    区切りごとに、書かれたファイルの大きさ（値の数）を控え、終わりに marks へ書く。"""
    import pyxel  # この関数を呼ぶ、別のプロセスだけが読み込む

    from cp_app.audio import AudioPlayer

    raw = Path(os.environ["SDL_DISKAUDIOFILE"])

    def written() -> int:
        """ここまでに書かれた、値の数。音が録れていなければ（ファイルが無い）、0。録れていないことは、調べる側が見る。"""
        return raw.stat().st_size // 2 if raw.is_file() else 0

    pyxel.init(64, 64, fps=TICK_HZ, headless=True, quit_key=pyxel.KEY_NONE)
    player = AudioPlayer(pyxel, input_reference.load_data().entry("audio", DEFAULT_SET), volume)
    starts = []
    for name, frames in sequence:
        starts.append([name, written()])
        for frame in frames:
            player.step(frame)
            pyxel.flip()
    starts.append(["", written()])
    marks.write_text(json.dumps(starts), encoding="utf-8")


def record_env(raw: Path) -> dict:
    """音を raw へ録る、子プロセスの環境。"""
    return child_env(SDL_AUDIODRIVER="disk", SDL_DISKAUDIOFILE=raw)


# --- 録れた音を調べる ---
def read_raw(path: Path) -> array:
    """録れた音の、値の並び。無ければ、空。"""
    values = array("h")
    if path.is_file():
        data = path.read_bytes()
        values.frombytes(data[:len(data) // 2 * 2])
    return values


def cut(samples, marks: list) -> dict:
    """録れた音を、区切りごとに分ける（{名: 値の並び}）。頭の MARGIN_S は、外す。"""
    skip = round(MARGIN_S * RATE)
    return {name: samples[start + skip:end] for (name, start), (_, end) in zip(marks, marks[1:])}


def peak_of(samples) -> int:
    return max(max(samples), -min(samples)) if len(samples) else 0


def rms_of(samples) -> float:
    return math.sqrt(sum(value * value for value in samples) / len(samples)) if len(samples) else 0.0


def strength_meter(samples, high: float, rate: int = RATE) -> tuple:
    """samples の中の、周波数（Hz。high まで）ごとの強さを返す関数と、見分けられる細かさ（1 ÷ 長さ。Hz）。samples は、同じ高さが続く区間。

    先に、いくつかずつの平均で、値を減らし（high より、ずっと高い成分は、ならされて消える）、窓を掛けておく。
    """
    step = max(1, int(rate / (6.0 * high)))
    reduced = [sum(samples[index:index + step]) / step for index in range(0, len(samples) - step + 1, step)]
    count, rate_reduced = len(reduced), rate / step
    windowed = [value * (0.5 - 0.5 * math.cos(2.0 * math.pi * index / count)) for index, value in enumerate(reduced)]

    def strength(hz: float) -> float:
        turn, spin, total = cmath.exp(-2j * math.pi * hz / rate_reduced), 1.0 + 0j, 0j
        for value in windowed:
            total += value * spin
            spin *= turn
        return abs(total)

    return strength, rate_reduced / count


def strongest_hz(samples, low: float, high: float, rate: int = RATE) -> float:
    """low〜high（Hz）の中で、いちばん強い周波数。刻みを「1 ÷ 長さ」で1度探し、山のまわりを、その20分の1の刻みで探し直す。"""
    strength, grid = strength_meter(samples, high, rate)
    coarse = max((low + index * grid for index in range(int((high - low) / grid) + 1)), key=strength)
    return max((coarse + index * grid / 20.0 for index in range(-20, 21)), key=strength)


def octave_share(samples, hz: float) -> float:
    """周波数 hz の半分と2倍の所の、強いほうの強さ（hz の所の強さに対する割合）。1より小さければ、hz が、オクターブの違う倍音や、半分の成分ではない。"""
    strength, _ = strength_meter(samples, 2.0 * hz)
    here = strength(hz)
    return max(strength(hz / 2.0), strength(2.0 * hz)) / here if here else math.inf


def judge(cuts: dict, samples, budgets: dict) -> tuple:
    """録れた音の確かめ。返すのは ([(名, 合っているか, 合わないときの文)], 最後の1行に出す値)。cuts は、区切りごとの値の並び。samples は、録れた全部。"""
    checks, facts, off, octave = [], [], 0.0, 0.0
    for tone in CAR_OF:
        for rpm in RPMS:
            want, part = rpm / FIRING_DIVISOR, cuts[f"{tone}_{rpm}"]
            got = strongest_hz(part, want / SEARCH, want * SEARCH)
            share = octave_share(part, got)
            off, octave = max(off, abs(got / want - 1.0)), max(octave, share)
            facts.append(f"{tone}_{rpm}_hz={got:.2f}")
            checks.append((
                f"pitch_{tone}_{rpm}", abs(got / want - 1.0) <= budgets[BUDGET_PITCH],
                f"{rpm} 回転の点火の周波数が {got:.2f} Hz（{want:.2f} Hz の±{budgets[BUDGET_PITCH]:.0%} のはず。音色 {tone}）",
            ))
            checks.append((
                f"octave_{tone}_{rpm}", share < 1.0,
                f"{rpm} 回転の音で、{got:.2f} Hz の半分か2倍の所が、{share:.2f} 倍の強さ（1より小さいはず。1オクターブか、点火の山の数が違う。音色 {tone}）",
            ))
    facts += [f"pitch_off={off:.2%}", f"octave_share={octave:.2f}"]
    peaks = {tone: peak_of(cuts[f"peak_{tone}"]) / FULL for tone in CAR_OF}
    for tone, peak in peaks.items():
        checks.append((
            f"engine_peak_{tone}", abs(peak / ENGINE_PEAK - 1.0) <= budgets[BUDGET_PEAK],
            f"エンジンの山が {peak:.3f}（32767 に対する割合。{ENGINE_PEAK} の±{budgets[BUDGET_PEAK]:.0%} のはず。音色 {tone}）",
        ))
    facts.append("engine_peak=" + "/".join(f"{peak:.3f}" for peak in peaks.values()))
    skid = [rms_of(cuts[f"skid_{amount}"]) for amount in SKID_AMOUNTS]
    checks.append(("skid_rises", all(low < high for low, high in zip(skid, skid[1:])), f"スキールの大きさが {[round(value) for value in skid]}（量 {SKID_AMOUNTS} とともに上がるはず）"))
    facts.append("skid_rms=" + "/".join(f"{value:.0f}" for value in skid))
    silent, clipped = peak_of(cuts[SILENT_PART]), sum(1 for value in samples if value >= FULL or value <= -FULL)
    checks.append(("silent", silent <= budgets[BUDGET_SILENT], f"音なしの間の山が {silent}（{budgets[BUDGET_SILENT]} 以下のはず）"))
    checks.append(("clipped", clipped == 0, f"頭打ちが {clipped} 個ある（0 のはず）"))
    return checks, facts + [f"all_peak={peak_of(cuts['all']) / FULL:.3f}", f"silent_peak={silent}", f"clipped={clipped}"]


def not_recorded(cuts: dict, sequence: tuple, recorded: int) -> list:
    """録れていない所の名。長さが足りないか、鳴っているはずの所の大きさが0（区間が空、も含む）か、音なしの所の区間が空。録れていれば、空。"""
    fed = sum(len(part.frames) for part in sequence) / TICK_HZ
    lost = ["length"] if recorded < RECORDED_MIN_SHARE * fed * RATE else []
    lost += [part.name for part in sequence if part.sounding and peak_of(cuts.get(part.name, ())) == 0]
    return lost + ([] if len(cuts.get(SILENT_PART, ())) else [SILENT_PART])


def main() -> int:
    ap = argparse.ArgumentParser(description="音の回帰（鳴らして録り、録れた音を調べる）")
    ap.add_argument("--feed", action="store_true", help="流す側（この道具が、別のプロセスとして、自分で呼ぶ）")
    if ap.parse_args().feed:
        feed((part.name, part.frames) for part in parts())
        return OK
    budgets = load_budgets()
    missing = [key for key in BUDGET_KEYS if key not in budgets]
    if missing:
        return finish("audio", INCOMPLETE, f"checks=0 reason=no_audio_budgets missing={','.join(missing)}")
    shutil.rmtree(WORK, ignore_errors=True)  # 前回の音を調べて、合格にしない
    WORK.mkdir(parents=True)
    sequence = parts()
    code, out, err = run([sys.executable, __file__, "--feed"], timeout=90, env=record_env(RAW), cwd=WORK)
    if code != 0 or not MARKS.is_file():
        show_tail(out, err)
        return finish("audio", INCOMPLETE, f"checks=0 reason={'timeout' if code is None else 'feed_failed'} feed_exit={code}")
    samples = read_raw(RAW)
    cuts, seconds = cut(samples, json.loads(MARKS.read_text(encoding="utf-8"))), len(samples) / RATE
    lost = not_recorded(cuts, sequence, len(samples))
    if lost:
        print(f"  audio: 録れていない所がある：{', '.join(lost)}（録れた長さ {seconds:.2f} 秒）。音なしの確かめは、録れていないだけでも通るので、何も調べない")
        return finish("audio", INCOMPLETE, f"checks=0 recorded_s={seconds:.2f} reason=not_recorded lost={','.join(lost)}")
    checks, facts = judge(cuts, samples, budgets)
    failed = [name for name, ok, _ in checks if not ok]
    for _, ok, message in checks:
        if not ok:
            print(f"  audio: {message}")
    summary = f"parts={len(sequence)} recorded_s={seconds:.2f} {' '.join(facts)} checks={len(checks)} problems={len(failed)}"
    return finish("audio", FAIL if failed else OK, summary + (f" failed={','.join(failed)}" if failed else ""))


if __name__ == "__main__":
    sys.exit(main())
