"""操作補正の最小版（純Python）。決まりは docs/design/overview.md の「入力と操作補正」。

入力フレームから、車両モデルへ渡す、舵角の指令（rad）、アクセル、ブレーキ（0〜1）と、変速の指示を作る。毎tick、入力を読んだ直後、
車両モデルの直前に、1回呼ぶ（step）。AI車は通らない。
入っているもの（段0 区切り9）：
  入力の合成    舵、アクセル、ブレーキのそれぞれで、デジタル値が0でなければデジタル値、そうでなければアナログ値を使う
  車速に応じた最大舵角（舵の上限）
                上限 = min(車の最大舵角, ka × L × a ÷ v² + km × αp)。L はホイールベース、v は車速、αp はタイヤが最大グリップを
                出す滑り角。a は、その路面で出せる横加速度（路面の摩擦係数（下限つき）× タイヤの摩擦係数 × 重力加速度）。
                車速が、決めた速さ未満なら、車の最大舵角。入力の全倒し（とキーの押しっぱなし）が、この上限に当たる
  切る速さ      舵角の指令を、目標へ、決めた速さで近づける。速さは「舵の上限に対する割合」で決める（上限いっぱいを動く時間）
  後退          ほぼ止まった状態で、ブレーキを押し続けると、後退へ入る指示を出す（アクセルを押している間は、数えない）。
                後退中は、ブレーキの入力を後退の駆動、アクセルの入力を制動として渡す。舵の向きは、変えない（左へ切れば、
                前輪は左を向く。後ろへ進むので、車体の向きは右へ回る）。後退中に、アクセルを押していて、ほぼ止まっていれば、
                前進へ戻る指示を出す。「押している」は、合成した後のペダルの値が、線（pedal_press_min）以上のこと
入れていないもの（段1の「操作補正とアシスト」の区切りで作り替える）：遊びの除去、応答カーブ、カウンターの緩和、デジタル操作の
押し始めの遅さと戻りの速さ、踏む速さ、アシスト、「どちらでもなければ、直前の扱いを保つ」。値は、もう ControlParams にある。
状態（ControlState）は、舵角の指令（前のtickの値）と、ブレーキを押し続けているtick数だけ。世界が持つ。後退中かは、持たない
（車のギアから引く。世界が、車のギアを渡す）。後退へ入る指示を、車が受けなかったとき（1速でない、変速中）は、条件が続いていれば、
次のtickに、また出る。
値（ControlParams）は、定義データの表 assists の項目（id は DEFAULT_SET）と、走らせ方（cp_core.options の RunOptions）から、resolve() が作る。
項目は、次の4つを持つ。
  items     調整項目（ITEMS の8つ）ごとの、画面に出す名（label）、両端の言葉（low、high）、段階1〜5の値の並び
  presets   既定の段階。アナログ操作の組と、デジタル操作の組（その扱いで意味の無い項目は3で、読まない）
  fixed     画面に出さない、固定の値
  reverse   後退の条件
段階を値に引き直すのは、世界を作るときの1度だけ。毎tickの計算（step）は、段階も、ペダルの割り当ても見ない。
いまの step() が読むのは、SPEED LOCK（ka、km）、STEER SPEED（全域を動く時間）、舵の上限の式の固定の値、後退の条件だけ。
項目をまたぐ検査（段階の並び、対の順）は assist_problems()。読み込み検査（cp_core.datadefs の表の定義）が呼ぶ。
"""
from dataclasses import dataclass
from typing import NamedTuple

from cp_core.fixed_loop import TICK_HZ
from cp_core.input_frame import InputFrame
from cp_core.options import PEDALS_R_STICK, RunOptions
from cp_core.vehicle import GRAVITY, REVERSE

DT = 1.0 / TICK_HZ  # 1 tick（秒）
DEFAULT_SET = "default"  # 表 assists の、使う項目の id（項目は、この1つだけ）
# 調整項目の名。段階の組（RunOptions の analog_levels、digital_levels）と、操作設定の画面の並びは、この順。
ITEMS = ("steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "pedal_speed", "dead_zone")
ITEM_WORDS = ("label", "low", "high")  # 調整項目の鍵のうち、段階の値の並びでないもの（画面に出す字）
# 固定の値の、対の順。左の値は、右の値より小さいこと（間を、0から1へ伸ばす。同じ値だと、0で割る）。
RISING_PAIRS = (
    ("counter_slide_from", "counter_slide_to"), ("slip_from", "slip_to"), ("coast_from", "coast_to"), ("drive_side_from_m_s", "drive_side_to_m_s"),
)
# アシストの、力の使用率の許容。左の値（下端）は、右の値を超えないこと。
TARGET_PAIRS = (
    ("brake_target_turning", "brake_target"), ("rear_brake_target_low", "brake_target"),
    ("drive_target_low_rear", "drive_target"), ("drive_target_low_front", "drive_target"),
)
# 変速の指示。世界が、車の変速の口（Car.shift_to_reverse()、Car.shift_to_forward()）へ渡す。
SHIFT_NONE, SHIFT_TO_REVERSE, SHIFT_TO_FORWARD = "none", "to_reverse", "to_forward"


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


class Command(NamedTuple):
    """操作補正の1 tickの結果。"""

    steer: float  # 舵角の指令（rad。左が正）
    throttle: float  # アクセル（0〜1）。後退中は、後ろ向きの駆動
    brake: float  # ブレーキ（0〜1）
    shift: str  # 変速の指示（SHIFT_NONE、SHIFT_TO_REVERSE、SHIFT_TO_FORWARD）


class ControlState:
    """操作補正の状態。世界が、車1台に1つ持つ。"""

    __slots__ = ("steer", "brake_hold_ticks")

    def __init__(self) -> None:
        self.steer = 0.0  # 舵角の指令（前のtickの値。rad）
        self.brake_hold_ticks = 0  # ほぼ止まった状態で、ブレーキを押し続けているtick数


def preset_levels(entry: dict) -> tuple:
    """既定の段階。返すのは (アナログ操作の組, デジタル操作の組)。どちらも、並びは ITEMS。entry は、表 assists の項目。"""
    analog, digital = entry["presets"]["analog"], entry["presets"]["digital"]
    return tuple(analog[name] for name in ITEMS), tuple(digital[name] for name in ITEMS)


def resolve(entry: dict, options: RunOptions) -> ControlParams:
    """段階を値に引き直して、操作補正とアシストの値を作る。世界を作るときに、1度だけ呼ぶ。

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


def combine(frame: InputFrame) -> tuple:
    """入力の合成。返すのは (舵 −1〜1、アクセル 0〜1、ブレーキ 0〜1、舵がデジタル操作か)。デジタル値が0でなければ、デジタル値を使う。"""
    digital = frame.steer_digital != 0
    return (
        float(frame.steer_digital) if digital else frame.steer_analog,
        1.0 if frame.throttle_digital else frame.throttle_analog,
        1.0 if frame.brake_digital else frame.brake_analog,
        digital,
    )


def steer_limit(ka: float, km: float, params: ControlParams, speed: float, max_steer: float, wheelbase: float, peak_slip: float, tire_mu: float, surface_mu: float) -> float:
    """車速に応じた最大舵角（rad）。引数の意味は step() と同じ。ka、km は、舵の上限の式の係数。"""
    if speed < params.limit_min_speed_m_s:
        return max_steer
    mu = surface_mu if surface_mu > params.limit_mu_min else params.limit_mu_min
    limit = ka * wheelbase * (mu * tire_mu * GRAVITY) / (speed * speed) + km * peak_slip
    return limit if limit < max_steer else max_steer


def step(
    params: ControlParams, state: ControlState, frame: InputFrame, speed: float, gear: int,
    max_steer: float, wheelbase: float, peak_slip: float, tire_mu: float, surface_mu: float,
) -> Command:
    """操作補正を 1 tick 進める。state を書き換え、車両モデルへ渡す値を返す。

    speed は、車速（m/s。0以上。世界座標での速度の大きさ）。gear は、車のギア（後退は REVERSE）。
    max_steer は、車の最大舵角（rad）。wheelbase は、ホイールベース（m）。peak_slip は、タイヤが最大グリップを出す滑り角（rad）。
    tire_mu は、タイヤの摩擦係数。surface_mu は、路面の摩擦係数。車の4つは、車の値（CarSpec）の同じ名の値。
    """
    steer_in, throttle_in, brake_in, digital = combine(frame)
    # --- 舵。車速に応じた最大舵角を掛け、切る速さで近づける ---
    if digital:
        limit = steer_limit(params.digital_ka, params.digital_km, params, speed, max_steer, wheelbase, peak_slip, tire_mu, surface_mu)
        full_time = params.digital_full_time
    else:
        limit = steer_limit(params.analog_ka, params.analog_km, params, speed, max_steer, wheelbase, peak_slip, tire_mu, surface_mu)
        full_time = params.analog_full_time
    current = state.steer
    size = current if current >= 0.0 else -current
    span = limit if limit > size else size  # 切る速さは、舵の上限（いまの舵角のほうが大きければ、そちら）に対する割合
    step_max = span / full_time * DT
    change = steer_in * limit - current
    if change > step_max:
        change = step_max
    elif change < -step_max:
        change = -step_max
    steer = current + change
    state.steer = steer
    # --- ペダルと後退 ---
    press = params.pedal_press_min
    stopped = speed < params.stop_speed
    if gear == REVERSE:
        # 後退中。ブレーキの入力が後退の駆動、アクセルの入力が制動。アクセルを押していて、ほぼ止まっていれば、前進へ戻る。
        state.brake_hold_ticks = 0
        shift = SHIFT_TO_FORWARD if stopped and throttle_in >= press else SHIFT_NONE
        return Command(steer, brake_in, throttle_in, shift)
    # 前進。ほぼ止まった状態で、ブレーキだけを押しているtickを、続けて数える（アクセルを押している間は、数えない）。
    # 指示を出すのは、条件がそろっているtickだけ（押し続ける長さが0の値でも、条件の無いtickには出さない）。
    if stopped and brake_in >= press and throttle_in < press:
        state.brake_hold_ticks += 1
        shift = SHIFT_TO_REVERSE if state.brake_hold_ticks >= params.brake_hold_ticks else SHIFT_NONE
    else:
        state.brake_hold_ticks = 0
        shift = SHIFT_NONE
    return Command(steer, throttle_in, brake_in, shift)
