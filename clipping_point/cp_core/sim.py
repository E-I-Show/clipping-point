"""世界の状態と1 tickの進行（純Python）。

世界は、tick を数え、受け取った入力フレームを畳み込み、用途ごとの乱数の流れを持ち、車1台（4車種のどれか）を、コースの上で走らせて、
周回とラップを数える（ほかの車と一緒に走るのは、段3）。
作るとき：種、読み込んだ定義（cp_core.datadefs の GameData）、車の id、コースの id、走らせ方（cp_core.options の RunOptions）を受ける
  （既定の値は、置かない。決めるのは、アプリと道具）。走らせ方は、操作補正の値（control_params）に引き直し、options にも持つ。
  セッティングの段階（options.setup）は、車の値（spec）と、切る速さの倍率（steer_scale）に直す（cp_core.setup）。
  定義は、ここで1度だけ引く（車の項目、コースの項目、操作補正の項目）。毎tickは引かない。無い id は、分かる文の ValueError。
  車は、コースのスタート位置に、止まった状態で置く。
1 tickの順（step）：
  入力の要約値 → 操作補正（cp_core.controls）→ 車両モデル（cp_core.vehicle）→ 照会（cp_core.track）→ 壁の押し戻し → 走った距離と走行の数え
  → 次のtickの路面と傾き → tick を1進める → 周回判定（cp_core.race）
  車両モデルへ渡す路面の値（輪ごとの摩擦係数と荒れ、4輪の平均の抵抗）と、傾き（前後、左右）は、前のtickの照会から出す（_take_ground。始まりは、
  スタート位置の照会）。操作補正と、車両モデルのヨーレートの目標には、摩擦係数の4輪の平均を渡す。要約の路面の種類は、車の中心の所のもの。
  照会には、前回の区間の番号を渡す（世界が持つ）。壁に押し戻されたtickは、押し戻した後の位置で、もう1度、前回の区間つきで照会する
  （要約と、次のtickの路面と傾きは、押し戻した後の位置の値）。
走行の数え（どれも、要約に入る。走行が成り立っていることを、要約だけで判定するための値）：
  走った距離    コースに沿った距離の、前へ進んだ分だけを積み上げる（1周で折り返さない。後ろへ動いた分は、引かない）。
                1 tickで ODOMETER_MAX_STEP_M を超えて変わった分は、足さない。周回の判定と順位には使わない
                （使うのは、後退で減る「進行距離」。周回判定（laps）が、別に持つ）
  最高速        tickの終わりの速さの、いちばん大きい値
  変速の回数    tickの前後で、ギアが変わった回数（上げ下げと、後退の出入り。ATもMTも）
  壁に当たった回数  当たり始めを1回と数える（押し付けられている間は、増やさない）
  後退に入った回数  車が、後退へ入る指示を受けた回数
  照会を取り直した回数  照会が、前回の区間の近くで探し当てられず、全部を探した回数（ふつうに走っていれば0。増えるのは、退行）
周回（laps。cp_core.race の LapCounter）：進行距離、数えた周、次の門、ラップ。要約に入れるのは、数えた周、次の門、進行距離、
  直近のラップ、ベスト。直近のtickの出来事（周の始まり、通過点、周の終わりなど）は lap_events。
コース中央へ戻す（return_to_center）：いまの所の、中心線の上へ、コースの向きで、止めて置く。その周は、無効になる。
操作設定を差し替える（set_options）：走っている途中で、走らせ方のうち、調整項目の段階とペダルの割り当てだけを替える。tick は進めない。
世界の要約（summary）が、指紋。決まった筋書きで回した要約を、ふるまいの写し（tests/snapshots/fingerprint.json）と比べる
（tools/fingerprint.py と tests/test_fingerprint.py）。要約は、整数と文字列だけの、入れ子の無い辞書。車の状態は、量子化した整数
（round(値 × 倍率)。入力フレームの量子化と同じ形）で入れる。小数を、そのまま入れない。
要約の項目の名、倍率、デスクトップ版とブラウザ版の比べ方は、ここの表（SUMMARY_FIELDS）の1か所に持つ。道具とテストは、ここから引く。
"""
from dataclasses import fields
from math import atan, cos, pi, sin

from cp_core import controls, race, track, vehicle
from cp_core import setup as car_setup
from cp_core.datadefs import GameData
from cp_core.input_frame import DIGEST_START, InputFrame, fold, quantize
from cp_core.options import TRANSMISSION_AT, RunOptions
from cp_core.rng import PURPOSES, RngSet

RNG_STATE_FORMAT = "016x"  # 乱数の流れの状態（64ビットの整数）を、要約に入れる形。16桁の16進の文字列
RNG_PREFIX = "rng_"  # 要約の、乱数の流れの状態の項目の名の頭（rng_<用途の名>）
# デスクトップ版とブラウザ版の突き合わせでの、項目の比べ方（デスクトップ版どうしは、全部の項目が完全一致）。
COMPARE_EXACT = "exact"  # 完全一致
COMPARE_NEAR = "near"  # 許容差つき（量子化の刻みで数えた差が、道具の値まで）
COMPARE_WRAP = "wrap"  # 1周で折り返した差が、許容差の内（向きと、コースに沿った距離。1周の長さは Sim.summary_periods()）
MM = 1000  # 長さ（m）と速度（m/s）の倍率。mm と mm/s の整数にする
E5 = 100000  # 角度（rad）と角速度（rad/s）の倍率
E3 = 1000  # 0〜1の量の倍率。千分率の整数にする
# 要約の項目（乱数の流れの状態を除く）。(名, 倍率, 比べ方)。倍率が0の項目は、量子化しない（元から、整数か文字列）。
# 足すときは、末尾に足し、summary() の値の表と、tests/test_sim.py に足して、指紋の写しを取り直す。
SUMMARY_FIELDS = (
    ("tick", 0, COMPARE_EXACT),
    ("input_digest", 0, COMPARE_EXACT),
    ("seed", 0, COMPARE_EXACT),
    ("car", 0, COMPARE_EXACT),  # 車の id
    ("track", 0, COMPARE_EXACT),  # コースの id
    ("x_mm", MM, COMPARE_NEAR),  # 位置
    ("z_mm", MM, COMPARE_NEAR),
    ("vx_mm_s", MM, COMPARE_NEAR),  # 世界座標の速度
    ("vz_mm_s", MM, COMPARE_NEAR),
    ("heading_e5", E5, COMPARE_WRAP),  # 向き（−π〜π に折り返した値）
    ("yaw_rate_e5", E5, COMPARE_NEAR),  # ヨーレート
    ("steer_e5", E5, COMPARE_NEAR),  # 実舵角
    ("rpm", 1, COMPARE_NEAR),  # 回転数
    ("gear", 0, COMPARE_EXACT),  # ギア（後退は −1。前進は1〜）
    ("surface", 0, COMPARE_EXACT),  # 路面の種類
    ("s_mm", MM, COMPARE_WRAP),  # コースに沿った距離
    ("lateral_mm", MM, COMPARE_NEAR),  # 横のずれ（左が正）
    ("odometer_mm", MM, COMPARE_NEAR),  # 走った距離
    ("top_speed_mm_s", MM, COMPARE_NEAR),  # 最高速
    ("shifts", 0, COMPARE_EXACT),  # 変速の回数
    ("wall_hits", 0, COMPARE_EXACT),  # 壁に当たった回数
    ("reverse_count", 0, COMPARE_EXACT),  # 後退に入った回数
    ("requery_count", 0, COMPARE_EXACT),  # 照会を取り直した回数
    ("laps", 0, COMPARE_EXACT),  # 数えた周の数
    ("gate", 0, COMPARE_EXACT),  # 次に通る門（0はライン待ち、1〜は通過点の番号、通過点の数＋1は、周を終えるライン）
    ("progress_mm", MM, COMPARE_NEAR),  # 進行距離（後退すると減る。ラインの手前から始まると、負から）
    ("last_lap_ms", 0, COMPARE_NEAR),  # 直近の、有効なラップ（ミリ秒の整数。無ければ0）
    ("best_lap_ms", 0, COMPARE_NEAR),  # 有効なラップの、いちばん速い値（同じ）
    ("boost_e3", E3, COMPARE_NEAR),  # 過給（0〜1）。ターボの無い車でも、アクセルと回転数で動く（トルクには効かない）
)
HEADING_TURN_E5 = round(2.0 * pi * E5)  # 要約の向き（heading_e5）の、1周の長さ
# 走った距離に足す、1 tickの変化の上限（m）。これを超える変化は、走った分ではない（置き直しや、照会が別の道へ飛んだ分を、走った距離に
# 入れないための守り）。周回判定が、置き直しと見る線と、同じ値。
ODOMETER_MAX_STEP_M = race.JUMP_M
SWAPPABLE_OPTIONS = ("analog_levels", "digital_levels", "pedals")  # 走らせ方（RunOptions）のうち、世界を作り直さずに差し替えてよい項目（Sim.set_options()）


def summary_compare() -> dict:
    """要約の項目の名 → デスクトップ版とブラウザ版の比べ方。乱数の流れの状態（rng_<用途の名>）は、完全一致。"""
    kinds = {name: kind for name, _, kind in SUMMARY_FIELDS}
    kinds.update({f"{RNG_PREFIX}{name}": COMPARE_EXACT for name in PURPOSES})
    return kinds


def _entry(data: GameData, table: str, ident, what: str) -> dict:
    """読み込んだ定義から、項目を1つ引く。無い id は、分かる文の ValueError（起動時に、ここで止まる）。"""
    if type(ident) is not str:
        raise TypeError(f"Sim: the {what} id must be str, got {type(ident).__name__}")
    known = data.ids(table) if table in data.counts() else ()
    if ident not in known:
        raise ValueError(f"Sim: the loaded data has no {what} with id {ident!r} (table {table!r} has: {', '.join(known) or 'nothing'})")
    return data.entry(table, ident)


class Sim:
    """世界。step() の1回が1 tick（1/60秒）。fps、フレーム番号、実時間は読まない。"""

    def __init__(self, seed: int, data: GameData, car_id: str, track_id: str, options: RunOptions) -> None:
        """seed は、世界の種（bool でない整数）。用途ごとの乱数の流れの、始まりの状態を決める。

        data は、読み込んだ定義。car_id と track_id は、車とコースの id。options は、走らせ方。どれも、既定の値は無い。
        """
        self.rng = RngSet(seed)  # 用途ごとの乱数の流れ。いまは、引く所が無い（AIを作る段3から）
        self.seed = self.rng.seed  # 世界の種
        if not isinstance(data, GameData):
            raise TypeError(f"Sim takes the loaded data (GameData), got {type(data).__name__}")
        if type(options) is not RunOptions:
            raise TypeError(f"Sim takes RunOptions, got {type(options).__name__}")
        # 定義は、ここで1度だけ引く（引くたびに、奥まで複製される。毎tick引かない）。
        entry = _entry(data, "cars", car_id, "car")
        self.spec = vehicle.spec_from_entry(car_setup.apply_setup(entry, options.setup))  # 車の値（セッティングの段階を当てたもの）
        self.steer_scale = car_setup.steer_scale(entry, options.setup)  # 切る速さの倍率（セッティングのステアリング）。操作補正へ、毎tick渡す
        self.track = track.build_track(_entry(data, "tracks", track_id, "track"))  # コースの表
        self._assists = _entry(data, "assists", controls.DEFAULT_SET, "assist set")  # 操作補正の項目。差し替えるとき（set_options）に、また引き直すので、持ち続ける
        self.control_params = controls.resolve(self._assists, options)  # 操作補正の値
        self.options = options  # 走らせ方（アシスト、調整項目の段階、ペダルの割り当て、変速の方式、セッティングの段階）。要約には入れない
        self.car_id = self.spec.car_id  # 車の id（要約の car）
        self.track_id = self.track.track_id  # コースの id（要約の track）
        self.car = vehicle.Car(self.spec)  # 車（状態を持つ）
        self.car.auto = options.transmission == TRANSMISSION_AT  # AT か。MT なら、車は、自分では変速しない
        self.control = controls.ControlState()  # 操作補正の状態（舵角の指令、踏んでいる量、アシストの上限など）
        self.command = controls.IDLE  # 直近のtickに、車両モデルへ渡した指令（表示と、テストが読む。要約には入れない）
        self.tick = 0  # 始まってから進めたtickの数（整数）
        self.input_digest = DIGEST_START  # 入力の要約値。受け取った入力フレームを、毎tick量子化して畳み込んだ整数
        # --- 走行の数え ---
        self.odometer = 0.0  # 走った距離（m）
        self.top_speed = 0.0  # 最高速（m/s）
        self.shifts = 0  # 変速の回数
        self.wall_hits = 0  # 壁に当たった回数
        self.reverse_count = 0  # 後退に入った回数
        self.requery_count = 0  # 照会を取り直した回数
        self.recoveries = 0  # コース中央へ戻した回数（要約には入れない）
        # --- 直近の照会の値。_settle() が置く ---
        self.segment = 0  # 前回の区間の番号（次の照会へ渡す）
        self.s = 0.0  # コースに沿った距離（m）
        self.lateral = 0.0  # 横のずれ（m。左が正）
        self.surface = track.SURFACE_ASPHALT  # 路面の種類（車の中心の所）
        self.on_wall = False  # 直近のtickで、壁に当たっていたか
        self.impact = 0.0  # 直近のtickで、壁に当たり始めた速さ（壁へ向かう速さ。m/s）。当たり始めでないtickは0。音と、リプレイを録る係が読む（要約には入れない）
        # --- 路面が車に渡す値。直近の照会から _take_ground() が置き、次のtickの、操作補正（mu）と車両モデル（全部）へ渡す ---
        self.wheel_surfaces = (track.SURFACE_ASPHALT,) * 4  # 輪ごとの、路面の種類。並びは vehicle.WHEELS
        self.wheel_mu = (0.0,) * 4  # 輪ごとの、路面の摩擦係数
        self.wheel_bump = (0.0,) * 4  # 輪ごとの、路面の荒れ（0〜1）
        self.mu = 0.0  # 路面の摩擦係数の、4輪の平均
        self.roll_extra = 0.0  # 路面の抵抗（4輪の平均。いまの速さでの値）
        self.slope_long = 0.0  # 車の向きから見た、前後の傾き（前が高いとき正。±vehicle.SLOPE_MAX で切った値）
        self.slope_lat = 0.0  # 同じく、左右の傾き（左が高いとき正）
        # --- 描画と音が読む値（同じ照会から） ---
        self.height = 0.0  # 車の中心の所の、路面の高さ（m）
        self.pitch = 0.0  # 路面の、前後の傾きの角度（rad。前が高いとき正）
        self.roll = 0.0  # 路面の、左右の傾きの角度（rad。左が高いとき正）
        x, z, heading = self.track.start_pose()
        self._settle(x, z, heading, 0.0)
        # --- 周回 ---
        self.laps = race.LapCounter(self.track, self.s, self.tick)  # 進行距離、数えた周、次の門、ラップ
        self.lap_events = ()  # 直近のtickの、周回の出来事（cp_core.race の LapEvent の組）

    def _settle(self, x: float, z: float, heading: float, speed: float) -> None:
        """車を置いて、その位置を、前回の区間なしで照会する（全部を探す。取り直しには数えない）。操作補正の状態は、始まりに戻す。"""
        self.car.reset(x, z, heading, speed)
        self.control = controls.ControlState()
        self.command = controls.IDLE
        query = self.track.query(x, z)
        self.segment = query.index
        self.s = query.s
        self.lateral = query.lateral
        self.surface = query.surface
        self.on_wall, self.impact = False, 0.0
        self._take_ground(query)

    def _take_ground(self, query) -> None:
        """照会の結果から、路面が車に渡す値（次のtickに使う）と、路面の高さと傾きの角度を置く。車の位置と向きは、照会した所のもの。

        step() の終わりと、車を置く所（_settle()）の、両方が呼ぶ（置き直した直後のtickに、前の場所の値を渡さない）。
        割り切り：輪の所の路面は、車の中心の、コースに沿った距離で引く（輪ごとに照会しない。横のずれだけを、輪の位置で変える）。
        4輪を別々に照会した答えと違う輪は、アカネ・ショートの、壁の内の全部で、0.3〜0.5%（4車種）。見直す時：違う割合が、2%を超えたとき。
        """
        course, spec = self.track, self.spec
        turn = self.car.heading - query.heading  # 車の向き − コースの向き
        along, across = sin(turn), cos(turn)
        front = query.lateral + spec.cg_to_front * along  # 前軸の中央の、横のずれ
        rear = query.lateral - spec.cg_to_rear * along
        side = spec.track * 0.5 * across  # 軸の中央から、左の輪までの、横のずれ
        s, surface_at = query.s, course.surface_at
        names = (surface_at(s, front + side), surface_at(s, front - side), surface_at(s, rear + side), surface_at(s, rear - side))
        a, b, c, d = (course.surface(name) for name in names)
        self.wheel_surfaces = names
        self.wheel_mu = (a.mu, b.mu, c.mu, d.mu)
        self.wheel_bump = (a.bump, b.bump, c.bump, d.bump)
        # 平均は、2つずつ足す（4輪とも同じ路面なら、平均が、その路面の値と、ちょうど同じになる）。
        self.mu = ((a.mu + b.mu) + (c.mu + d.mu)) * 0.25
        # 路面の抵抗は、速いほど強い（止まりかけの値から、基準の速さでの値まで、速さに比例してつなぐ）。止まりかけを弱く保つのは、グラベルから出られるように。
        slow = ((a.roll_extra + b.roll_extra) + (c.roll_extra + d.roll_extra)) * 0.25
        fast = ((a.roll_fast + b.roll_fast) + (c.roll_fast + d.roll_fast)) * 0.25
        self.roll_extra = slow + (fast - slow) * min(1.0, self.car.speed / track.ROLL_FAST_M_S)
        slope_long, slope_lat = course.slopes(query, self.car.heading)
        limit = vehicle.SLOPE_MAX
        self.slope_long = max(-limit, min(limit, slope_long))
        self.slope_lat = max(-limit, min(limit, slope_lat))
        self.height = query.height
        self.pitch = atan(slope_long)
        self.roll = atan(slope_lat)

    def place_car(self, x: float, z: float, heading: float, speed: float = 0.0) -> None:
        """車を、決めた位置 (x, z)（m）と、向き heading（rad）と、速さ speed（m/s。負は後ろ向き）に置き直す。

        テストと道具が、世界を、決めた場面から回すための口（芝の上、壁の前、など）。出荷するコードの、ふつうの道では、使わない。
        前回の区間は、捨てる（離れた所へ置き直した後に、別の道の区間を渡さないため）。tick、入力の要約値、走行の数えは、変えない
        （置き直した分は、走った距離に入らない）。周回判定は、次のtickの照会で、動いた分を見る（race.JUMP_M を超えていれば、ライン待ちに戻る）。
        """
        self._settle(x, z, heading, speed)

    def return_to_center(self) -> None:
        """コース中央へ戻す。いまのコースに沿った距離の、中心線の上へ、コースの向きで、止めて置く。tick は進めない。

        壁や路肩で動けなくなった時の口。ポーズの RETURN TO TRACK（cp_core.flow）が呼ぶ。
        コースに沿った距離は変わらないので、進行距離も、走った距離も、変わらない。いまの周は、無効になる（ライン待ちの間は、何も変わらない）。
        """
        x, z, heading = self.track.pose_at(self.s)
        self._settle(x, z, heading, 0.0)
        self.laps.void_lap()
        self.recoveries += 1

    def set_options(self, options: RunOptions) -> None:
        """操作設定を差し替える。替えてよいのは、走らせ方のうち SWAPPABLE_OPTIONS（調整項目の段階の2組と、ペダルの割り当て）だけ。tick は進めない。

        ほかの項目（変速、アシスト、セッティング。後から足した項目も）が、いまと違えば ValueError（何も変えない）。
        操作補正の値は、ここで引き直す。操作補正の状態は、アシストの5つの欄だけを始まりに戻し、舵角も、踏んでいる量も、そのまま。
        車の値と、切る速さの倍率（セッティングの分）には、触れない。
        """
        if type(options) is not RunOptions:
            raise TypeError(f"Sim.set_options takes RunOptions, got {type(options).__name__}")
        fixed = [item.name for item in fields(RunOptions) if item.name not in SWAPPABLE_OPTIONS]
        changed = [name for name in fixed if getattr(options, name) != getattr(self.options, name)]
        if changed:
            raise ValueError(f"Sim.set_options cannot change {', '.join(changed)}: a new world is needed")
        self.control_params = controls.resolve(self._assists, options)
        self.options = options
        self.control.restart_assist()

    def step(self, frame: InputFrame) -> None:
        """世界を1 tick進める。frame は、このtickの入力フレーム（必須）。"""
        if not isinstance(frame, InputFrame):
            raise TypeError(f"Sim.step takes an InputFrame, got {type(frame).__name__}")
        # 入力の要約値は、指紋（世界の要約）の一部。入力フレームが、世界へ、順のまま、欠けずに届いたことを見る。
        self.input_digest = fold(self.input_digest, quantize(frame))
        car = self.car
        spec = self.spec
        course = self.track
        mu = self.mu  # 前のtickの照会の、路面の摩擦係数（4輪の平均）
        gear_before = car.gear
        # --- 操作補正。入力フレームから、舵角の指令、アクセル、ブレーキ、変速の指示を作る ---
        command = controls.step(self.control_params, self.control, frame, car, spec, mu, self.steer_scale)
        self.command = command
        controls.apply_shift(car, command.shift)
        if car.gear == vehicle.REVERSE != gear_before:  # 車が受けたときだけ、後退に入った（1速でない、変速中は、受けない。指示は、次のtickにも出る）
            self.reverse_count += 1
        # --- 車両モデル。路面と傾きは、前のtickの照会から出した値 ---
        car.step(
            command.steer, command.throttle, command.brake, mu, wheel_mu=self.wheel_mu, wheel_bump=self.wheel_bump,
            roll_extra=self.roll_extra, slope_long=self.slope_long, slope_lat=self.slope_lat, rear_brake_scale=command.rear_brake,
            coast=command.coast,
        )
        if car.gear != gear_before:
            self.shifts += 1
        # --- 照会と、壁の押し戻し ---
        query = course.query(car.x, car.z, self.segment)
        if query.requeried:
            self.requery_count += 1
        x, z, wvx, wvz, hit, impact = course.push_out(query, car.x, car.z, car.wvx, car.wvz, car.heading, spec.half_length, spec.half_width)
        self.impact = 0.0 if self.on_wall else impact  # 当たり始めだけ（壁に押し付けている間は0）。当たっていなければ、impact は0
        if hit:
            car.relocate(x, z, wvx, wvz)
            # 押し戻した後の位置で、照会し直す（前回の区間つき。要約と、次のtickの路面は、押し戻した後の位置の値にする）。
            query = course.query(x, z, query.index)
            if query.requeried:
                self.requery_count += 1
            if not self.on_wall:
                self.wall_hits += 1  # 当たり始めだけを数える
        self.on_wall = hit
        self.segment = query.index
        # --- 走った距離と、走行の数え ---
        moved = query.s - self.s
        half = course.length * 0.5
        if moved > half:  # 1周をまたいだ
            moved -= course.length
        elif moved < -half:
            moved += course.length
        if 0.0 < moved <= ODOMETER_MAX_STEP_M:
            self.odometer += moved
        if car.speed > self.top_speed:
            self.top_speed = car.speed
        self.s = query.s
        self.lateral = query.lateral
        self.surface = query.surface
        self._take_ground(query)  # 次のtickの、操作補正と車両モデルへ渡す、路面と傾き
        self.tick += 1
        # --- 周回判定。このtickの終わりの、コースに沿った距離を渡す ---
        self.lap_events = self.laps.update(query.s, self.tick)

    def summary_periods(self) -> dict:
        """折り返して比べる項目（COMPARE_WRAP）の、1周の長さ（量子化した整数）。{項目の名: 長さ}。"""
        return {"heading_e5": HEADING_TURN_E5, "s_mm": round(self.track.length * MM)}

    def summary(self) -> dict:
        """世界の要約（指紋）を返す。値は整数と文字列だけの、入れ子の無い辞書にし、JSONにそのまま書ける形にする。

        量子化する項目（倍率が0でない項目）は、round(値 × 倍率)。項目の並びは、SUMMARY_FIELDS の順で、その後ろに、乱数の流れの状態。
        乱数の流れの状態は、用途ごとの「rng_<用途の名>」に、16桁の16進の文字列で入れる
        （64ビットの整数を、JavaScriptを通っても欠けない形にする）。
        """
        car, laps = self.car, self.laps
        values = {
            "tick": self.tick, "input_digest": self.input_digest, "seed": self.seed,
            "car": self.car_id, "track": self.track_id,
            "x_mm": car.x, "z_mm": car.z, "vx_mm_s": car.wvx, "vz_mm_s": car.wvz,
            "heading_e5": car.heading, "yaw_rate_e5": car.yaw_rate, "steer_e5": car.steer,
            "rpm": car.rpm, "gear": car.gear, "surface": self.surface,
            "s_mm": self.s, "lateral_mm": self.lateral,
            "odometer_mm": self.odometer, "top_speed_mm_s": self.top_speed,
            "shifts": self.shifts, "wall_hits": self.wall_hits, "reverse_count": self.reverse_count, "requery_count": self.requery_count,
            "laps": laps.laps, "gate": laps.gate, "progress_mm": laps.progress, "last_lap_ms": laps.last_ms or 0, "best_lap_ms": laps.best_ms or 0,
            "boost_e3": car.boost,
        }
        summary = {}
        for name, scale, _ in SUMMARY_FIELDS:
            summary[name] = round(values[name] * scale) if scale else values[name]
        for name, state in self.rng.state().items():
            summary[f"{RNG_PREFIX}{name}"] = format(state, RNG_STATE_FORMAT)
        return summary
