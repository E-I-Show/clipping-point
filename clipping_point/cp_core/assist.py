"""アシスト（純Python）。決まりは docs/design/stage1.md の「アシスト」と、docs/design/overview.md の「アシスト」。

操作補正（cp_core.controls の step）が、アシストONのとき、ペダルと後退の入れ替えの後に、毎tick 1回呼ぶ。AI車は通らない。舵には手を出さない。
車両モデルが出す、前のtickの「輪ごとの使用率」と「車体の滑り角」を見て、ペダルの量を直す（反応は、1 tick遅れる）。順は、次のとおり。
  横滑り防止            前進の速さが slide_min_speed_m_s を超えていて、車体の滑り角が大きいとき、ブレーキを足し、アクセルを抜く。どれだけ効かせるかは、
                        滑り角が slide_from_rad 〜 slide_to_rad の間で、0から1（左右は見ない）。足したブレーキも、下の2つを通す（後輪の分は、
                        巻き込み防止が抜くので、主に前輪が効いて、車体の向きを戻す）
  ロック防止            前の2輪の、制動の使用率が、許容を超えたら、ブレーキの量を絞る。前輪が横にも使われているほど、許容は小さい。後軸が横の限界に
                        近いほど、許容を足す（brake_hold。下の「前輪の制動を抜かない」）
  巻き込み防止          後ろの2輪の、制動の使用率が、許容を超えたら、後輪ブレーキの倍率だけを絞る（ペダルごと絞ると、前輪の制動まで抜けて、
                        減速が半分になり、かえって巻き込む）。後軸が横に滑っているほど、許容は小さい
  駆動の絞り            駆動輪の、駆動の使用率が、許容を超えたら、アクセルの量を絞る。その軸が横に滑っているほど、許容は小さい（後軸のほうが、小さい）
  エンジンブレーキの抑え  前進のギアで、ブレーキを離していて、後輪が横の限界に近いとき、アクセルを、わずかに入れておく（離したときに、車が乱れない）。
                        横滑り防止が効いている間は、入れない
  惰行の上乗せを消す    離したときに強めるエンジンブレーキの分を、後輪が横に使われるにつれて消す。ペダルの量は直さない。操作補正が、上の働きの後に、
                        別に呼ぶ（coast_scale()）
前輪の制動を抜かない：強い制動で荷重が前へ移ると、後輪の横の限界が下がる。そこで前輪の制動を抜くと、前輪の横の力だけが先に戻って、かえって回る
（段1 区切り4。時速110 km以上の制動中に舵を切ると、スピンしていた）。前輪の制動を効かせたままにすると、前輪の横の力が抑えられて、回らない。
上限の動き：超えていれば「前のtickに出した量 ÷ 超えた割合」（使用率は、出した量に比例するので、ちょうど許容になる量。下限つき）。
超えていなければ、毎秒決まった速さで1へ戻す。変速中は、駆動が0で、使用率も0なので、ここでも戻す側になる。
使用率の符号：制動は、車が進む向きに逆らう側を正に、駆動は、ギアの向きを正に、そろえる（負は0と見る）。後退中と、前進のギアのまま後ろへ
滑っている間に、逆に働かせない。
止まりかけでも走り出せること：駆動の許容を、横の使用率で下げる分は、ギアの向きの速さが上がるまで（drive_side_from_m_s 〜 drive_side_to_m_s）、
効かせない。直進の許容（drive_target）での絞りは、いつも効かせる（空転させると、駆動が落ちて、グラベルや坂で、かえって進めない）。
駆動の絞りが見るのは、軸の2輪の、使用率の大きいほう（荷重の抜けた内輪のことが多い）。荷重の大きい輪で見る形も比べたが、後輪駆動の2台が、
コーナーの出口の全開で、スピンに戻った（段1 区切り3。どちらの形でも、LSDのロック率だけを強めると、出口の伸びは大きくならない）。
駆動の許容の倍率（車の値 drive_use_k）：直進の許容（drive_target）に掛ける。セッティングのトラクションが、立ち上がりの伸びを、段階の順に並べるための値で、
標準は1.0（cp_core/setup.py）。速さで効き始める（moving）。止まりかけにも掛けると、左端の車が、グラベルから出るのが遅くなる。
値は、操作補正の値（cp_core.controls の ControlParams）。状態（上限3つと、前のtickに出した量）は、操作補正の状態（ControlState）が持つ。
"""
from cp_core.fixed_loop import TICK_HZ
from cp_core.vehicle import REVERSE

DT = 1.0 / TICK_HZ  # 1 tick（秒）
BRAKE_RELEASED = 0.02  # ブレーキの量が、これ未満なら、離していると見る（エンジンブレーキの抑え）


def ramp(value: float, low: float, high: float) -> float:
    """value が low 以下なら0、high 以上なら1。間は、直線。"""
    part = (value - low) / (high - low)
    return 0.0 if part < 0.0 else 1.0 if part > 1.0 else part


def _larger_size(a: float, b: float) -> float:
    """2つの値の、大きさの大きいほう。"""
    a = a if a >= 0.0 else -a
    b = b if b >= 0.0 else -b
    return a if a > b else b


def _next_cap(cap: float, sent: float, over: float, recover_per_s: float, cap_min: float) -> float:
    """上限を 1 tick 進める。over は、使用率 ÷ 許容。sent は、前のtickに出した量（0なら、絞るものが無いので、戻す側）。"""
    if over > 1.0 and sent > 0.0:
        cap = sent / over
        return cap if cap > cap_min else cap_min
    cap += recover_per_s * DT
    return cap if cap < 1.0 else 1.0


def coast_scale(params, car) -> float:
    """惰行の上乗せ（離したときのエンジンブレーキの、強めた分）に掛ける倍率。後輪が、横に使われているほど消す。まっすぐと、ゆるい曲がりでは1。

    「エンジンブレーキの抑え」より早く、曲がり込みの始めから消す：限界に近づいてから消すと、ブレーキを離して切り込む所で、後輪が引かれて、
    向きが変わりすぎる（段1の依頼。測った数は、assists.json の _notes の fixed_coast_extra）。
    """
    return 1.0 - ramp(_larger_size(car.wheel_sy[2], car.wheel_sy[3]), params.coast_extra_from, params.coast_extra_to)


def limit_pedals(params, state, car, throttle: float, brake: float) -> tuple:
    """アシストを 1 tick 進める。返すのは (アクセル, ブレーキ, 後輪ブレーキの倍率, ブレーキを絞ったか, アクセルを絞ったか横滑り防止が効いたか)。

    params は ControlParams、state は ControlState（書き換える）、car は、前のtickを終えた車（読むだけ）。
    throttle と brake は、駆動と制動の量（後退中は、ペダルを入れ替えた後）。
    """
    # --- 横滑り防止。slide_brake が0なら、働きごと切れる ---
    forward, sliding = car.vx, 0.0
    if params.slide_brake > 0.0 and forward > params.slide_min_speed_m_s:
        slip = car.body_slip
        sliding = ramp(slip if slip >= 0.0 else -slip, params.slide_from_rad, params.slide_to_rad)
        if sliding > 0.0:
            least = params.slide_brake * sliding
            if brake < least:
                brake = least
            throttle *= 1.0 - sliding
    use0, use1, use2, use3 = car.wheel_util  # 並びは vehicle.WHEELS（前左、前右、後左、後右）
    side0, side1, side2, side3 = car.wheel_sy
    side_front, side_rear = _larger_size(side0, side1), _larger_size(side2, side3)
    slip_rear = ramp(side_rear, params.slip_from, params.slip_to)
    # 軸の2輪の使用率の、大きいほうと小さいほう。符号をそろえるとき、逆の向きなら、小さいほうの符号を変えたものが、大きいほうになる。
    front_high, front_low = (use0, use1) if use0 > use1 else (use1, use0)
    rear_high, rear_low = (use2, use3) if use2 > use3 else (use3, use2)
    # --- ロック防止と、巻き込み防止。制動の使用率は、進む向きに逆らう側が正 ---
    if forward > 0.0:
        use_front, use_rear = -front_low, -rear_low
    elif forward < 0.0:
        use_front, use_rear = front_high, rear_high
    else:
        use_front = use_rear = 0.0
    full = params.brake_target
    target_front = full - (full - params.brake_target_turning) * (side_front if side_front < 1.0 else 1.0)
    target_front += params.brake_hold * ramp(side_rear, params.brake_hold_from, params.brake_hold_to)  # 前輪の制動を抜かない
    target_rear = full - (full - params.rear_brake_target_low) * slip_rear
    sent = state.brake_sent
    cap = _next_cap(state.brake_cap, sent, use_front / target_front, params.brake_recover_per_s, params.brake_cap_min)
    # 後ろは、倍率を割り戻す（ブレーキを離していれば、戻す側）。
    rear = _next_cap(state.rear_brake_cap, state.rear_brake_cap if sent > 0.0 else 0.0, use_rear / target_rear, params.brake_recover_per_s, params.brake_cap_min)
    state.brake_cap, state.rear_brake_cap = cap, rear
    brake_cut = brake > cap or (brake > 0.0 and rear < 1.0)
    if brake > cap:
        brake = cap
    # --- 駆動の絞り。駆動の使用率は、ギアの向きが正 ---
    backwards = car.gear == REVERSE
    moving = ramp(-forward if backwards else forward, params.drive_side_from_m_s, params.drive_side_to_m_s)
    # 走り出した後（moving）だけ、直進の許容に、車の値の倍率を掛ける（セッティングのトラクション。標準は1.0で、ちょうど元の値になる）。下端の値は、変えない。
    front_drive, over = car.spec.front_drive, 0.0
    full = params.drive_target * (1.0 - (1.0 - car.spec.drive_use_k) * moving)
    if front_drive > 0.0:
        slip_front = ramp(side_front, params.slip_from, params.slip_to)
        over = (-front_low if backwards else front_high) / (full - (full - params.drive_target_low_front) * slip_front * moving)
    if front_drive < 1.0:
        over_rear = (-rear_low if backwards else rear_high) / (full - (full - params.drive_target_low_rear) * slip_rear * moving)
        if over_rear > over:
            over = over_rear
    cap = _next_cap(state.throttle_cap, state.throttle_sent, over, params.drive_recover_per_s, params.drive_cap_min)
    state.throttle_cap = cap
    throttle_cut = throttle > cap
    if throttle_cut:
        throttle = cap
    # --- エンジンブレーキの抑え ---
    if not backwards and brake < BRAKE_RELEASED and forward > params.coast_min_speed_m_s and sliding == 0.0:
        least = params.coast_throttle * ramp(side_rear, params.coast_from, params.coast_to)
        if throttle < least:
            throttle = least
    state.brake_sent, state.throttle_sent = brake, throttle
    return throttle, brake, rear, brake_cut, throttle_cut or sliding > 0.0
