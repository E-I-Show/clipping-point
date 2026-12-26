"""操作補正（純Python）。決まりは docs/design/overview.md の「入力と操作補正」と、docs/design/stage1.md の「操作補正とアシスト」の章。

入力フレームから、車両モデルへ渡す、舵角の指令（rad）、アクセル、ブレーキ（0〜1）、後輪ブレーキの倍率、惰行の上乗せの割合と、変速の指示を作る。
毎tick、入力を読んだ直後、車両モデルの直前に、1回呼ぶ（step）。車の状態は、前のtickを終えたもの。AI車は通らない（使うのは limit_steer_rate だけ）。
1 tickの順：
  扱いの決め    舵、アクセル、ブレーキのそれぞれで、デジタル値が0でなければデジタル、アナログ値が遊びを超えていればアナログ。
                どちらでもなければ、直前の扱いを保つ（キーを離した舵が、アナログ操作の速さで戻らないように）
  舵            遊びの除去 → 応答カーブ → 車速に応じた最大舵角（舵の上限）→ カウンターの緩和 → 切る速さ → 舵そのものの速さの上限
    舵の上限    min(車の最大舵角, ka × L × a ÷ v² + km × αp)。L はホイールベース、v は車速、αp はタイヤが最大グリップを
                出す滑り角。a は、その路面で出せる横加速度（路面の摩擦係数（下限つき）× タイヤの摩擦係数 × 重力加速度）。
                車速が、決めた速さ未満なら、車の最大舵角。入力の全倒し（とキーの押しっぱなし）が、この上限に当たる
    緩和        後軸が横の限界を超えて流れている間、流れる向きへ切ると、上限を「前輪を、前軸の進む向きへ向ける舵角 ＋ 余裕」まで広げる。
                切る速さは、入力の向きに関わらず上げる（中央へ戻すときも）。車速では絞らない（中途半端に効かせると、何もしないより悪い）
    切る速さ    「舵の上限に対する割合」で決める（上限いっぱいを動く時間）。キーは、押し始めを遅くし、離したときは、別の速さで戻す
  ペダル        遊びの除去 → 応答カーブ → 踏む速さ
  後退の入れ替え 後退中は、ブレーキの入力を後退の駆動、アクセルの入力を制動として渡す。舵の向きは、変えない（左へ切れば、
                前輪は左を向く。後ろへ進むので、車体の向きは右へ回る）
  アシスト      ONのときだけ、ペダルの量に上限を掛ける（cp_core/assist.py）
  惰行の上乗せの割合  離したときに、エンジンブレーキを強める分の割合（0〜1）。アシストが絞る前のペダルから決める（絞っただけで、強めた分が
                戻らないように）。アシストONでは、曲がり込みで消す（assist.coast_scale()）
  変速の指示    ほぼ止まった状態で、ブレーキを押し続けると、後退へ入る指示（アクセルを押している間は、数えない）。後退中に、アクセルを
                押していて、ほぼ止まっていれば、前進へ戻る指示。「押している」は、合成した値（遊び、カーブ、踏む速さの前）が線
                （pedal_press_min）以上で、遊びの中でないこと
                MT（車の auto が False）では、後退の出入りの指示が無いtickに、上げる、下げるの押した瞬間から、上げ下げの指示も出す。両方が同じ
                tickなら、何もしない。後退のギア、変速中、いちばん上のギアからの上げ、1速からの下げ、下げた後の回転数が上限を超える下げは、断る
                （断った押しは、覚えておかない）。AT では、押しても、何も変わらない
状態（ControlState）は、世界が、車1台に1つ持つ。車を置き直すと、作り直す。後退中かは、持たない（車のギアから引く）。後退へ入る指示を、
車が受けなかったとき（1速でない、変速中）は、条件が続いていれば、次のtickに、また出る。
指示を、車の変速の口へ渡すのは apply_shift()。世界が、step() の後、車両モデルの前に呼ぶ。MT で、2速以上のまま止まって、後退へ入る指示が
出たら、1段ずつ下げて、1速になってから、後退へ入れる（下げないと、後退へ入れない＝詰み）。
値（ControlParams）は、定義データの表 assists の項目（id は DEFAULT_SET）と、走らせ方（cp_core.options の RunOptions）から、resolve() が作る。
項目は、次の5つを持つ。どの鍵も必須。
  items     調整項目（ITEMS の8つ）ごとの、画面に出す名（label）、両端の言葉（low、high）、段階1〜5の値の並び
  presets   既定の段階。アナログ操作の組と、デジタル操作の組（その扱いで意味の無い項目は3で、読まない）
  fixed     画面に出さない、固定の値
  reverse   後退の条件
  touch     スワイプの舵の値（操作補正は使わない。読むのは、入力の層の cp_app/input_touch.py）
段階を値に引き直すのは、世界を作るときと、操作設定を差し替えたとき（Sim.set_options()）だけ。毎tickの計算（step）は、段階も、ペダルの割り当ても見ない。
項目をまたぐ検査（段階の並び、対の順）は assist_problems()。読み込み検査（cp_core.datadefs の表の定義）が呼ぶ。
"""
from dataclasses import dataclass
from math import atan2
from typing import NamedTuple

from cp_core import assist
from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import InputFrame
from cp_core.options import PEDALS_R_STICK, RunOptions
from cp_core.vehicle import GRAVITY, REVERSE, Car, CarSpec, coast_share

DT = 1.0 / TICK_HZ  # 1 tick（秒）
DEFAULT_SET = "default"  # 表 assists の、使う項目の id（項目は、この1つだけ）
# 調整項目の名。段階の組（RunOptions の analog_levels、digital_levels）と、操作設定の画面の並びは、この順。
ITEMS = ("steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "pedal_speed", "dead_zone")
ITEM_WORDS = ("label", "low", "high")  # 調整項目の鍵のうち、段階の値の並びでないもの（画面に出す字）
# 扱いごとの、意味のある調整項目（resolve() が、その扱いの組から、値を引く項目）。操作設定の画面は、いま見せている扱いの、これだけを出す。並びは ITEMS の順。
ANALOG_ITEMS = tuple(name for name in ITEMS if name != "pedal_speed")
DIGITAL_ITEMS = tuple(name for name in ITEMS if name not in ("throttle_curve", "brake_curve", "dead_zone"))
# 固定の値の、対の順。左の値は、右の値より小さいこと（間を、0から1へ伸ばす。同じ値だと、0で割る）。
RISING_PAIRS = (
    ("counter_slide_from", "counter_slide_to"), ("slip_from", "slip_to"), ("coast_from", "coast_to"), ("drive_side_from_m_s", "drive_side_to_m_s"),
    ("brake_hold_from", "brake_hold_to"), ("slide_from_rad", "slide_to_rad"), ("coast_extra_from", "coast_extra_to"),
)
# アシストの、力の使用率の許容。左の値（下端）は、右の値を超えないこと。
TARGET_PAIRS = (
    ("brake_target_turning", "brake_target"), ("rear_brake_target_low", "brake_target"),
    ("drive_target_low_rear", "drive_target"), ("drive_target_low_front", "drive_target"),
)
# 変速の指示。apply_shift() が、車の変速の口（Car.shift_to_reverse()、shift_to_forward()、shift_up()、shift_down()）へ渡す。
SHIFT_NONE, SHIFT_TO_REVERSE, SHIFT_TO_FORWARD = "none", "to_reverse", "to_forward"
SHIFT_UP, SHIFT_DOWN = "up", "down"  # 上げる、下げる。MT のときだけ出る
BUTTON_UP, BUTTON_DOWN = "shift_up", "shift_down"  # 上げる、下げるのボタンの名（cp_core.input_frame の BUTTONS）


@dataclass(frozen=True, slots=True, kw_only=True)
class ControlParams:
    """操作補正とアシストの値。段階を値に引き直した、平らな値の組。resolve() が作る。書き換えられない。

    「アナログ操作」の値は、アナログの組の段階から、「デジタル操作」の値は、デジタルの組の段階から引いてある。
    固定の値の名は、定義データの fixed の鍵と同じ（単位つき）。
    """

    assist: bool  # アシスト。ON が真
    # --- 舵 ---
    analog_curve_k: float  # アナログ操作の、応答カーブの k
    analog_full_time: float  # アナログ操作で、舵の上限いっぱいを動く時間（秒）
    analog_ka: float  # アナログ操作の、舵の上限の式の係数 ka
    analog_km: float  # 同じく、余裕の係数 km
    analog_counter_gain: float  # アナログ操作の、カウンターの緩和の強さ（0なら切れている）
    analog_counter_margin: float  # 同じく、余裕（最大グリップの滑り角に掛ける）
    analog_counter_rate: float  # 同じく、切る速さの倍率
    digital_start: float  # デジタル操作の、押し始めの速さ（平均に対する倍）
    digital_full_time: float  # デジタル操作で、舵の上限いっぱいを動く時間（秒）
    digital_return_time: float  # デジタル操作で、離したときに、舵の上限いっぱいを戻る時間（秒）
    digital_ka: float  # デジタル操作の ka
    digital_km: float  # デジタル操作の km
    digital_counter_gain: float  # デジタル操作の、カウンターの緩和の強さ
    digital_counter_margin: float  # 同じく、余裕
    digital_counter_rate: float  # 同じく、切る速さの倍率
    stick_dead: float  # 左スティックの遊び（アナログの組の DEAD ZONE）
    # --- ペダル ---
    throttle_curve_k: float  # アクセルの、応答カーブの k（アナログ操作）
    brake_curve_k: float  # ブレーキの、応答カーブの k（アナログ操作）
    throttle_press_time: float  # アクセルを踏み切る時間（秒。デジタル操作）
    throttle_release_time: float  # アクセルを戻し切る時間（秒。デジタル操作）
    brake_press_time: float  # ブレーキを踏み切る時間（秒。デジタル操作）
    brake_release_time: float  # ブレーキを戻し切る時間（秒。デジタル操作）
    pedal_dead: float  # ペダルの遊び。fixed の値。割り当てが r_stick のときだけ、DEAD ZONE の値
    # --- 後退 ---
    stop_speed: float  # 「ほぼ止まった」と見る速さ（m/s）。これ未満
    brake_hold_ticks: int  # ブレーキを押し続けるtick数。これ以上で、後退へ入る指示を出す
    pedal_press_min: float  # ペダルを「押している」と見る線（0〜1）。これ以上
    # --- 固定の値（fixed）。舵 ---
    limit_mu_min: float  # 舵の上限の式で、路面の摩擦係数を、これ未満にしない
    limit_min_speed_m_s: float  # 車速が、これ未満なら、舵の上限は、車の最大舵角
    steer_full: float  # スティックの、ここから上は全倒し
    digital_ramp: float  # デジタル操作の、押し始めから全速までの長さ（舵の上限いっぱいを動く時間に対する割合）
    steer_rate_max_rad_s: float  # 舵の速さの上限（標準）
    counter_slide_from: float  # 滑りの強さが0から上がり始める、後軸の滑り（最大グリップの滑りに対する倍）
    counter_slide_to: float  # 滑りの強さが1になる、後軸の滑り（同じ）
    counter_slip_min_rad: float  # カウンターと判定する、車体の滑り角の下限
    counter_min_speed_m_s: float  # カウンターと判定する、速さの下限
    counter_hold_s: float  # 緩和の戻しの時定数
    counter_off: float  # 緩和の強さが、これ未満になったら0にする線
    # --- 固定の値。ペダル ---
    pedal_full: float  # ペダルの、ここから上は全踏み
    pedal_analog_s: float  # アナログ操作の、踏む速さ（全域の秒）
    # --- 固定の値。アシスト。「横の使用率」は、輪ごとの、タイヤの横の使用率 ---
    slip_from: float  # 許容を下げ始める、横の使用率
    slip_to: float  # 許容を下げ切る、横の使用率
    brake_target: float  # 前輪の、制動の使用率の許容（直進）
    brake_target_turning: float  # 同じく、横の使用率が1のとき
    rear_brake_target_low: float  # 後輪の、制動の使用率の許容の下端
    brake_recover_per_s: float  # ブレーキの上限と、後輪ブレーキの倍率を、1へ戻す速さ（毎秒）
    brake_cap_min: float  # 同じく、下限
    brake_hold: float  # 後輪が横の限界に近いときに、前輪の制動の許容へ足す量（前輪の制動を抜かない。0なら切れている）
    brake_hold_from: float  # 足し始める、後輪の横の使用率
    brake_hold_to: float  # 足し切る、後輪の横の使用率
    drive_target: float  # 駆動輪の、駆動の使用率の許容（直進）
    drive_target_low_rear: float  # 同じく、後軸の下端
    drive_target_low_front: float  # 同じく、前軸の下端
    drive_recover_per_s: float  # アクセルの上限を、1へ戻す速さ（毎秒）
    drive_cap_min: float  # 同じく、下限
    drive_side_from_m_s: float  # 駆動の許容を、横の使用率で下げ始める速さ
    drive_side_to_m_s: float  # 同じく、下げ切る速さ
    coast_throttle: float  # エンジンブレーキの抑えの、アクセルの下限（0なら切れている）
    coast_from: float  # 抑えを効かせ始める、後輪の横の使用率
    coast_to: float  # 抑えが、いっぱいに効く、後輪の横の使用率
    coast_min_speed_m_s: float  # 抑えを効かせる、速さの下限
    coast_extra_from: float  # 惰行の上乗せを消し始める、後輪の横の使用率
    coast_extra_to: float  # 惰行の上乗せが、消え切る、後輪の横の使用率
    slide_brake: float  # 横滑り防止の、足すブレーキの量の上限（0なら、アクセルを抜くのも含めて、切れている）
    slide_from_rad: float  # 横滑り防止を効かせ始める、車体の滑り角（大きさ）
    slide_to_rad: float  # 横滑り防止が、いっぱいに効く、車体の滑り角
    slide_min_speed_m_s: float  # 横滑り防止を効かせる、前進の速さの下限


class Command(NamedTuple):
    """操作補正の1 tickの結果。"""

    steer: float  # 舵角の指令（rad。左が正）
    throttle: float  # アクセル（0〜1）。後退中は、後ろ向きの駆動
    brake: float  # ブレーキ（0〜1）
    rear_brake: float  # 後輪ブレーキの倍率（0〜1）。車両モデルの rear_brake_scale へ渡す
    coast: float  # 惰行の上乗せの割合（0〜1）。車両モデルの coast へ渡す
    shift: str  # 変速の指示（SHIFT_NONE、SHIFT_TO_REVERSE、SHIFT_TO_FORWARD、SHIFT_UP、SHIFT_DOWN）
    abs_active: bool  # アシストが、ブレーキ（後輪の倍率を含む）を絞っている
    tcs_active: bool  # アシストが、アクセルを絞っている。または、横滑り防止が効いている
    counter: bool  # カウンターの緩和で、舵の上限を広げている


IDLE = Command(0.0, 0.0, 0.0, 1.0, 1.0, SHIFT_NONE, False, False, False)  # 何もしない指令（世界の始まりと、車を置き直した所）


class ControlState:
    """操作補正の状態。世界が、車1台に1つ持つ。"""

    __slots__ = (
        "steer", "limit", "steer_is_digital", "steer_pressed", "steer_held_s", "counter_strength",
        "throttle", "brake", "throttle_is_digital", "brake_is_digital", "brake_hold_ticks",
        "brake_cap", "rear_brake_cap", "throttle_cap", "brake_sent", "throttle_sent",
    )

    def __init__(self) -> None:
        # --- 舵 ---
        self.steer = 0.0  # 舵角の指令（前のtickの値。rad）
        self.limit = 0.0  # いまの舵の上限（緩和で広がった分も含む。rad）。運転役（tools/driver.py）が読む
        self.steer_is_digital = False  # 舵の扱い。デジタルか（始まりはアナログ）
        self.steer_pressed = 0  # 押しているキーの向き（−1、0、1）
        self.steer_held_s = 0.0  # 同じ向きのキーを、押している長さ（秒）。逆側に残っている間は、数えない
        self.counter_strength = 0.0  # カウンターの緩和の、滑りの強さ（0〜1）
        # --- ペダル（踏む速さの後の量。アシストの前。後退中も、アクセルのペダルは throttle） ---
        self.throttle = 0.0
        self.brake = 0.0
        self.throttle_is_digital = False  # ペダルごとの扱い。デジタルか（始まりはアナログ）
        self.brake_is_digital = False
        # --- 後退 ---
        self.brake_hold_ticks = 0  # ほぼ止まった状態で、ブレーキを押し続けているtick数
        # --- アシスト（cp_core.assist が書き換える。OFF なら、始まりの値のまま） ---
        self.brake_cap = 1.0  # ブレーキの量の上限（0〜1）
        self.rear_brake_cap = 1.0  # 後輪ブレーキの倍率（0〜1）
        self.throttle_cap = 1.0  # アクセルの量の上限（0〜1）
        self.brake_sent = 0.0  # 前のtickに、車へ出したブレーキの量
        self.throttle_sent = 0.0  # 同じく、アクセルの量

    def restart_assist(self) -> None:
        """アシストの5つの欄だけを、始まりの値に戻す。舵角、踏んでいる量、扱いなど、ほかの欄は、そのまま（走っている車が、跳ねない）。

        値（ControlParams）を引き直したときに、世界（Sim.set_options()）が呼ぶ。上限は、前の値で決めたものなので、持ち越さない。
        """
        self.brake_cap = self.rear_brake_cap = self.throttle_cap = 1.0
        self.brake_sent = self.throttle_sent = 0.0


def preset_levels(entry: dict) -> tuple:
    """既定の段階。返すのは (アナログ操作の組, デジタル操作の組)。どちらも、並びは ITEMS。entry は、表 assists の項目。"""
    analog, digital = entry["presets"]["analog"], entry["presets"]["digital"]
    return tuple(analog[name] for name in ITEMS), tuple(digital[name] for name in ITEMS)


def resolve(entry: dict, options: RunOptions) -> ControlParams:
    """段階を値に引き直して、操作補正とアシストの値を作る。世界を作るときと、操作設定を差し替えたときに呼ぶ（毎tickは呼ばない）。

    entry は、表 assists の項目（読み込み検査を通ったもの。GameData.entry("assists", DEFAULT_SET)）。options は、走らせ方。
    ペダルの遊びは、fixed の値。割り当てが r_stick のときだけ、アナログの組の DEAD ZONE の値（右スティックも、スティックなので）。
    """
    if type(options) is not RunOptions:
        raise TypeError(f"options must be a RunOptions, got {type(options).__name__}")
    items, fixed, reverse = entry["items"], dict(entry["fixed"]), entry["reverse"]

    def picked(levels: tuple) -> dict:
        """調整項目の、段階で引いた値。{項目: {鍵: 値}}。画面に出す字は、落とす。"""
        return {
            name: {key: values[level - 1] for key, values in items[name].items() if key not in ITEM_WORDS} for name, level in zip(ITEMS, levels, strict=True)
        }

    analog, digital = picked(options.analog_levels), picked(options.digital_levels)
    stick_dead, pedal_dead = analog["dead_zone"]["dead"], fixed.pop("pedal_dead")
    pedal_times = digital["pedal_speed"]
    return ControlParams(
        assist=options.assist,
        analog_curve_k=analog["steer_curve"]["analog_k"],
        analog_full_time=analog["steer_speed"]["analog_full_s"],
        analog_ka=analog["speed_lock"]["ka"],
        analog_km=analog["speed_lock"]["km"],
        analog_counter_gain=analog["counter"]["gain"],
        analog_counter_margin=analog["counter"]["margin"],
        analog_counter_rate=analog["counter"]["rate"],
        digital_start=digital["steer_curve"]["digital_start"],
        digital_full_time=digital["steer_speed"]["digital_full_s"],
        digital_return_time=digital["steer_speed"]["digital_return_s"],
        digital_ka=digital["speed_lock"]["ka"],
        digital_km=digital["speed_lock"]["km"],
        digital_counter_gain=digital["counter"]["gain"],
        digital_counter_margin=digital["counter"]["margin"],
        digital_counter_rate=digital["counter"]["rate"],
        stick_dead=stick_dead,
        throttle_curve_k=analog["throttle_curve"]["k"],
        brake_curve_k=analog["brake_curve"]["k"],
        throttle_press_time=pedal_times["throttle_press_s"],
        throttle_release_time=pedal_times["throttle_release_s"],
        brake_press_time=pedal_times["brake_press_s"],
        brake_release_time=pedal_times["brake_release_s"],
        pedal_dead=stick_dead if options.pedals == PEDALS_R_STICK else pedal_dead,
        stop_speed=reverse["stop_speed_m_s"],
        brake_hold_ticks=int(round(reverse["brake_hold_s"] * TICK_HZ)),
        pedal_press_min=reverse["pedal_press_min"],
        **fixed,
    )


def _out_of_order(values: list):
    """段階の値の並びが、上がり続けるか、下がり続けるかしていれば None（等しい隣どうしは、よい）。崩れていれば、崩れた所の番号。"""
    rising = values[-1] > values[0]
    for index in range(1, len(values)):
        step = values[index] - values[index - 1]
        if step < 0 if rising else step > 0:
            return index
    return None


def assist_problems(entry: dict) -> list:
    """操作補正の項目をまたぐ検査。読み込み検査が、鍵ごとの規則を全部通った項目にだけ呼ぶ。返すのは [(鍵の道, 問題の文)]。

    - 段階の値の並びが、上がり続けるか、下がり続ける（等しい隣どうしは、よい。5つとも同じは、受けない。選んでも、何も変わらないため）
    - COUNTER の段階1（OFF）の、緩和の強さが0（OFF を選んでも、切れない）
    - 固定の値の対の順（RISING_PAIRS は、左が右より小さい。TARGET_PAIRS は、左が右を超えない）
    """
    problems, items, fixed = [], entry["items"], entry["fixed"]
    for name in ITEMS:
        for key, values in items[name].items():
            if key in ITEM_WORDS:
                continue
            path = ("items", name, key)
            if len(set(values)) == 1:
                problems.append((path, f"every level has the same value ({values[0]})"))
                continue
            index = _out_of_order(values)
            if index is not None:
                problems.append(((*path, index), f"{values[index]} breaks the order of the levels ({values}): they must keep rising or keep falling"))
    if items["counter"]["gain"][0] != 0:
        problems.append((("items", "counter", "gain", 0), f"level 1 is OFF: the gain must be 0, got {items['counter']['gain'][0]}"))
    for low, high in RISING_PAIRS:
        if not fixed[low] < fixed[high]:
            problems.append((("fixed", high), f"{fixed[high]} is not above {low} ({fixed[low]})"))
    for low, high in TARGET_PAIRS:
        if fixed[low] > fixed[high]:
            problems.append((("fixed", low), f"{fixed[low]} is above {high} ({fixed[high]})"))
    return problems


def without_dead_zone(value: float, dead: float, full: float) -> float:
    """遊びの除去。大きさが dead 以下なら0、full 以上なら1。間は、直線で伸ばす。符号は、そのまま。"""
    size = value if value >= 0.0 else -value
    if size <= dead:
        return 0.0
    out = (size - dead) / (full - dead)
    if out > 1.0:
        out = 1.0
    return out if value > 0.0 else -out


def curve(value: float, k: float) -> float:
    """応答カーブ。k が0なら直線。大きいほど、中央が穏やか（傾きは 1 − k）。0と±1は、動かない。"""
    return value + k * (value * value * value - value)


def limit_steer_rate(current: float, target: float, max_rate: float) -> float:
    """舵角を、target へ近づける。1 tickで動くのは、max_rate（rad/s）まで。返すのは、次の舵角。AI車（段3）も、この関数を使う。"""
    step_max = max_rate * DT
    change = target - current
    if change > step_max:
        return current + step_max
    if change < -step_max:
        return current - step_max
    return target


def steer_limit(ka: float, km: float, params: ControlParams, speed: float, spec: CarSpec, surface_mu: float) -> float:
    """車速に応じた最大舵角（rad）。ka、km は、式の係数。speed は、車速（m/s。0以上）。surface_mu は、路面の摩擦係数。"""
    if speed < params.limit_min_speed_m_s:
        return spec.max_steer
    mu = surface_mu if surface_mu > params.limit_mu_min else params.limit_mu_min
    limit = ka * spec.wheelbase * (mu * spec.tire_mu * GRAVITY) / (speed * speed) + km * spec.peak_slip
    return limit if limit < spec.max_steer else spec.max_steer


def _step_steer(params: ControlParams, state: ControlState, frame: InputFrame, car: Car, spec: CarSpec, surface_mu: float, steer_scale: float) -> bool:
    """舵を 1 tick 進める（state.steer と state.limit を置く）。返すのは、カウンターの緩和で、上限を広げたか。"""
    # --- 扱い：アナログかデジタルか。どちらの入力も無ければ、直前の扱いを保つ（キーを離した舵が、アナログの速さで戻らないように） ---
    pressed = frame.steer_digital  # キーの向き（−1、0、1）
    stick = without_dead_zone(frame.steer_analog, params.stick_dead, params.steer_full)
    if pressed != 0:
        state.steer_is_digital = True
    elif stick != 0.0:
        state.steer_is_digital = False
    digital = state.steer_is_digital
    if digital:
        wanted = float(pressed)
        limit = steer_limit(params.digital_ka, params.digital_km, params, car.speed, spec, surface_mu)
        gain, margin, fast = params.digital_counter_gain, params.digital_counter_margin, params.digital_counter_rate
    else:
        wanted = curve(stick, params.analog_curve_k)
        limit = steer_limit(params.analog_ka, params.analog_km, params, car.speed, spec, surface_mu)
        gain, margin, fast = params.analog_counter_gain, params.analog_counter_margin, params.analog_counter_rate
    # --- カウンターの緩和。後軸が、横の限界を超えて流れている間だけ ---
    forward = car.vx
    along = forward if forward > 1.0 else 1.0
    rear_side = car.vy - spec.cg_to_rear * car.yaw_rate  # 後軸の、横の速度（左が正）。流れの向き
    body_slip = car.body_slip
    raw = 0.0
    if (
        gain > 0.0 and forward > params.counter_min_speed_m_s and body_slip * rear_side > 0.0
        and (body_slip if body_slip >= 0.0 else -body_slip) > params.counter_slip_min_rad
    ):
        slide = (rear_side if rear_side >= 0.0 else -rear_side) / along * spec.tan_peak_inv  # 後軸の滑り（最大グリップの滑りに対する倍）
        raw = (slide - params.counter_slide_from) / (params.counter_slide_to - params.counter_slide_from)
        raw = 0.0 if raw < 0.0 else 1.0 if raw > 1.0 else raw
    strength = state.counter_strength  # 滑りの強さ。上がりは即時、下がりは、時定数で
    if raw >= strength:
        strength = raw
    else:
        strength += (raw - strength) * DT / params.counter_hold_s
        if strength < params.counter_off:
            strength = 0.0
    state.counter_strength = strength
    widened, faster = False, 1.0
    if strength > 0.0:
        # 切る速さは、入力の向きに関わらず上げる（中央へ戻すときも。戻しが遅いと、逆側へ振り返す）。
        faster = 1.0 + (fast - 1.0) * strength
        if gain > 0.0 and wanted * rear_side > 0.0:  # OFF の扱いへ替わった直後は、強さだけが残っている（上限は広げず、印も点けない）
            # 上限を広げるのは、後軸の流れる向きへ切っている間だけ。前輪を、前軸の進む向きへ向ける舵角 ＋ 余裕 まで。
            front_side = car.vy + spec.cg_to_front * car.yaw_rate
            flow = atan2(front_side if front_side >= 0.0 else -front_side, along) if front_side * rear_side > 0.0 else 0.0
            wide = flow + margin * spec.peak_slip
            if wide > spec.max_steer:
                wide = spec.max_steer
            if wide > limit:
                limit += gain * strength * (wide - limit)
                widened = True
    state.limit = limit
    # --- 切る速さ。舵の上限（いまの舵角のほうが大きければ、そちら）に対する割合 ---
    current = state.steer
    size = current if current >= 0.0 else -current
    span = limit if limit > size else size
    wrong_side = current * pressed < 0.0  # 逆のキーへ持ち替えて、まだ中央を越えていない
    if pressed != state.steer_pressed:
        state.steer_pressed = pressed
        state.steer_held_s = 0.0
    elif not wrong_side:
        state.steer_held_s += DT
    if not digital:
        rate = span / params.analog_full_time
    elif pressed == 0 or wrong_side:
        rate = span / params.digital_return_time  # 離した。または、逆側に残っている（中央を越えるまでは、戻りの速さ）
    else:
        # 押し始めは遅く、押し続けると速い。舵の上限いっぱいを動く時間での平均が、ちょうど 1 ÷ digital_full_time になる。
        start, ramp = params.digital_start, params.digital_ramp
        top = (1.0 - start * ramp * 0.5) / (1.0 - ramp * 0.5)
        grown = state.steer_held_s / (ramp * params.digital_full_time)
        rate = span / params.digital_full_time * (start + (top - start) * (grown if grown < 1.0 else 1.0))
    # 舵そのものの速さの上限。
    if rate > params.steer_rate_max_rad_s:
        rate = params.steer_rate_max_rad_s
    # 緩和の倍率と、セッティングの倍率は、どちらの速さにも掛かる。
    state.steer = limit_steer_rate(current, wanted * limit, rate * faster * steer_scale)
    return widened


def _step_pedal(params: ControlParams, amount: float, is_digital: bool, key: int, trigger: float, k: float, press_time: float, release_time: float) -> tuple:
    """ペダル1つを 1 tick 進める。返すのは (踏んでいる量 0〜1, 扱いがデジタルか, 「押している」か)。

    amount と is_digital は、前のtickの量と扱い。key と trigger は、デジタル値とアナログ値。k は、応答カーブ。2つの時間は、デジタル操作の踏む速さ。
    「押している」（後退の出入りが見る）は、合成した値（遊び、カーブ、踏む速さの前）が線以上で、遊びの中でないこと。踏む速さの途中の値では見ない。
    """
    value = without_dead_zone(trigger, params.pedal_dead, params.pedal_full)
    if key:
        is_digital = True
    elif value > 0.0:
        is_digital = False
    if is_digital:
        wanted, down, up = float(key), press_time, release_time
        pressed = key != 0
    else:
        wanted, down, up = curve(value, k), params.pedal_analog_s, params.pedal_analog_s
        pressed = value > 0.0 and trigger >= params.pedal_press_min
    if wanted > amount:
        amount += DT / down
        return amount if amount < wanted else wanted, is_digital, pressed
    amount -= DT / up
    return amount if amount > wanted else wanted, is_digital, pressed


def step(params: ControlParams, state: ControlState, frame: InputFrame, car: Car, spec: CarSpec, surface_mu: float, steer_scale: float = 1.0) -> Command:
    """操作補正を 1 tick 進める。state を書き換え、車両モデルへ渡す値を返す。

    car は、前のtickを終えた車（読むだけ）。spec は、車の値。surface_mu は、路面の摩擦係数（4輪の平均）。
    steer_scale は、切る速さに掛ける倍率（セッティングの「ステアリング」。cp_core/setup.py の steer_scale()。渡すのは、世界と、場面の部品）。
    """
    counter = _step_steer(params, state, frame, car, spec, surface_mu, steer_scale)
    # --- ペダル。遊びの除去 → 応答カーブ → 踏む速さ ---
    state.throttle, state.throttle_is_digital, throttle_pressed = _step_pedal(
        params, state.throttle, state.throttle_is_digital, frame.throttle_digital, frame.throttle_analog,
        params.throttle_curve_k, params.throttle_press_time, params.throttle_release_time,
    )
    state.brake, state.brake_is_digital, brake_pressed = _step_pedal(
        params, state.brake, state.brake_is_digital, frame.brake_digital, frame.brake_analog,
        params.brake_curve_k, params.brake_press_time, params.brake_release_time,
    )
    # --- 後退の入れ替え。後退中は、ブレーキの入力が後退の駆動、アクセルの入力が制動 ---
    backwards = car.gear == REVERSE
    throttle, brake = (state.brake, state.throttle) if backwards else (state.throttle, state.brake)
    # --- アシスト。OFF なら、状態の上限は、始まりの1のまま（途中で切り替える口は、まだ無い） ---
    rear_brake, abs_active, tcs_active = 1.0, False, False
    pedal_throttle, pedal_brake = throttle, brake
    if params.assist:
        throttle, brake, rear_brake, abs_active, tcs_active = assist.limit_pedals(params, state, car, throttle, brake)
    # 惰行の上乗せ（離したときのエンジンブレーキ）は、人が離しているときだけ：アシストがペダルを絞っても、戻さない（踏んでいるのに、絞った間だけ
    # 後輪が引かれて、流れる）。アシストが足したブレーキとアクセルは、踏んだのと同じに見る。
    coast = coast_share(spec, max(pedal_throttle, throttle), max(pedal_brake, brake))
    if params.assist:
        coast *= assist.coast_scale(params, car)
    # --- 変速の指示 ---
    stopped = car.speed < params.stop_speed
    shift = SHIFT_NONE
    if backwards:
        # アクセルを押していて、ほぼ止まっていれば、前進へ戻る。
        state.brake_hold_ticks = 0
        if stopped and throttle_pressed:
            shift = SHIFT_TO_FORWARD
    elif stopped and brake_pressed and not throttle_pressed:
        # ほぼ止まった状態で、ブレーキだけを押しているtickを、続けて数える（アクセルを押している間は、数えない）。
        # 指示を出すのは、条件がそろっているtickだけ（押し続ける長さが0の値でも、条件の無いtickには出さない）。
        state.brake_hold_ticks += 1
        if state.brake_hold_ticks >= params.brake_hold_ticks:
            shift = SHIFT_TO_REVERSE
    else:
        state.brake_hold_ticks = 0
    if shift == SHIFT_NONE and not car.auto and not backwards:
        shift = _manual_shift(frame, car, spec)
    return Command(state.steer, throttle, brake, rear_brake, coast, shift, abs_active, tcs_active, counter)


def _manual_shift(frame: InputFrame, car: Car, spec: CarSpec) -> str:
    """MT の、上げ下げの指示。見るのは、押した瞬間だけ。前進のギアのときに呼ぶ。断る条件は、頭の注の「変速の指示」。"""
    up, down = BUTTON_UP in frame.pressed, BUTTON_DOWN in frame.pressed
    if up == down or car.shift_left > 0:  # どちらも押していないか、両方。または、変速中
        return SHIFT_NONE
    if up:
        return SHIFT_UP if car.gear < spec.n_gears else SHIFT_NONE
    if car.gear <= 1:
        return SHIFT_NONE
    forward = car.vx if car.vx >= 0.0 else -car.vx
    rpm_after = forward * spec.rpm_per_m_s * spec.gear_total[car.gear - 1]  # 下げた後の回転数
    return SHIFT_DOWN if rpm_after <= spec.redline_rpm else SHIFT_NONE


def apply_shift(car: Car, shift: str) -> None:
    """変速の指示を、車の変速の口へ渡す。世界が、step() の後、車両モデルの直前に、毎tick呼ぶ。受けるかは、車が決める。

    後退へ入る指示を、2速以上のまま受けたら：AT は、車が自分で1速まで下げるのを待つ。MT は、変速中でない1 tickに1段、ここで下げる
    （指示は、条件が続く間、毎tick出るので、1速になって変速が終わったtickに、後退へ入る）。
    """
    if shift == SHIFT_TO_REVERSE:
        if not car.shift_to_reverse() and not car.auto and car.shift_left == 0:
            car.shift_down()
    elif shift == SHIFT_TO_FORWARD:
        car.shift_to_forward()
    elif shift == SHIFT_UP:
        car.shift_up()
    elif shift == SHIFT_DOWN:
        car.shift_down()
