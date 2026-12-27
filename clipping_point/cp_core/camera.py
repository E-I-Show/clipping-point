"""カメラ（純Python）。位置と向きの計算、塊が見えるかの判定、背景をずらす量、判定用の柱。決まりは docs/design/overview.md の「描画」。

ここで返す位置は、全部、ロジックの座標（平面が (x, z)、高さが y。+z は、+x の左。向きは +x が 0、+z が +π/2 で、増えると左旋回）。
Pyxelの3Dへ渡すときの、z の反転は、cp_app/render.py の1つの関数が行う（ここでは、反転しない）。
  車の姿勢（CarPose）     位置、車の下の路面の高さ、向き、路面の傾き。描く口、カメラ、判定用の柱へは、この1つを渡す。作る口は2つで、
                          世界から写す car_pose_of と、コースの表と位置から引く car_pose_at（世界の無い、巡回とテスト）
  カメラの位置（view_pose）  どの視点も、この1つの口で作る。車の後方 back m（負なら前方）、高さ height m から、車の前方 look_ahead m、
                          高さ look_height m を見る（高さは、車の下の路面から）。車の位置と向きに、そのまま付いていく（遅れや、ならしは、入れない）。
                          路面の前後の傾きは、割合 pitch_share だけ足す（後方追従は0、バンパーは1）。左右の傾きと、車体の揺れは、足さない
  滑りに合わせて回す角（slip_turn、follow_slip）  設定 DRIFT CAM が ON のとき、車の周りで、カメラだけを、車の進む向きへ回す角。車が滑ると、画面の中で、
                          車が斜めを向く。前の tick の値を持つのは、画面の状態（cp_core/flow.py）で、ここには持たない。車の姿勢の view_turn に入れて渡す
  見えるかの判定（chunk_visible）  塊の中心までの距離が、奥＋半径より近く、前方への射影が、−半径より大きく、画面の左右の外に出ていない
                          （平面で見る。画面の縦横比は、引数で受ける）
  近い版で描くかの判定（chunk_near）  目から塊の円の端までの距離で決める
  車を隠すかの判定（blocks_car）  景観物の円が、目と車の間に来ているか（平面で見る）。後方追従で、壁ぎわで横を向いたとき、車を隠す物を描かないため
  背景（backdrop_*、horizon_row）  空と山並みの横長の絵を、カメラの向きで、横にずらして写すための量。画角は、縦の画角
                          （Pyxelの3Dの fov。試作の記録）。焦点距離（画素）は、(画面の高さ÷2)÷tan(画角÷2)
  判定用の柱（pillar_positions、pillar_parts）  検証の口があるときにだけ使う、左右の向きの目印。車の左前と右前に置く
カメラの値（CameraSpec）は、定義データの表 cameras の項目から作る（spec_from_entry）。項目の id は、視点の名（VIEWS）。
走行の視点は、後方追従（CHASE）と、バンパー（BUMPER）。リプレイのカメラの並び（REPLAY_CAMERAS）は別に持つ。TVカメラとヘリは、段2の区切り4で、そちらに足す。
"""
from dataclasses import dataclass
from math import atan, atan2, copysign, cos, floor, hypot, pi, radians, sin, tan

from cp_core import mesh
from cp_core.fixed_loop import TICK_HZ

TWO_PI = 2.0 * pi
# 視点の名。表 cameras の項目の id で、保存する設定 view の値（cp_core/profile.py の VIEWS）と同じ。
CHASE, BUMPER = "chase", "bumper"  # 後方追従と、バンパー
VIEWS = (CHASE, BUMPER)
# リプレイで切り替わるカメラの名。走行中に選ぶ視点（VIEWS）とは、別の並び（足しても、走行中の切り替えと、保存する設定は、変わらない）。始めが、開いたときのカメラ。
REPLAY_CAMERAS = (CHASE, BUMPER)
# 画面の左右の外の塊を隠す判定（chunk_visible）の決め。調整する値ではなく、隠しすぎないための、式の側の余裕。
# 見下ろすカメラでは、目より下にある点の写る幅が、平面で測った画角より、少し広い。広がりは、目より下へ d（m）の点で、d × sin(見下ろす角) × tan θ × cos θ まで。
# 後方追従（見下ろす角5.6度。目より下は、いちばん深い地面でも約8 m）で約0.5 m。見下ろす角が20度でも、目より下が6 mまでなら、約1.2 m。
# 割り切り：余裕は、目の高さを見ない固定の値。高い所（地面から30 mなど）から浅く見下ろすカメラでは足りず、画面の端の塊まで隠す。前後の判定も、
# 目の真下より後ろまで写る、深い見下ろしを考えていない。見直す時：高い所のカメラを足すとき（段2の「TVカメラとヘリ」）。
CULL_SIDE_MARGIN_M = 2.0  # 左右の外の判定の余裕（m）
CULL_STEEP_DEG = 20.0  # 見下ろす角が、これ（度）を超えるカメラでは、左右を見ない
# 判定用の柱（左右の向きの目印）。調整する値ではなく、検証の決め（道具の判定の余裕 tools/budgets.json と、対で決める）。
PILLAR_AHEAD_M = 8.0  # 柱を置く所。車の前方へ（m）
PILLAR_SIDE_M = 3.0  # 同じく、車の横へ（m）。左の柱は左へ、右の柱は右へ
PILLAR_WIDTH_M = 0.5  # 柱の板の幅（m）
PILLAR_HEIGHT_M = 2.0  # 柱の板の高さ（m）。車の下の路面の高さから立てる
PILLAR_LEFT, PILLAR_RIGHT = "pillar_left", "pillar_right"  # 柱の名（部品の名。結果の鍵にも使う）
PILLAR_ROLES = {PILLAR_LEFT: "red", PILLAR_RIGHT: "blue"}  # 柱の、色の役割の名。2本は、違う色


@dataclass(frozen=True, slots=True)
class CameraSpec:
    """カメラの値。定義データの表 cameras の項目から作る（spec_from_entry）。書き換えられない。"""

    camera_id: str  # カメラの id
    back: float  # 目の位置。車の中心から、後方へ（m。負なら、前方）
    height: float  # 目の高さ（m）
    look_ahead: float  # 注視点。車の前方へ（m）
    look_height: float  # 注視点の高さ（m）
    pitch_share: float  # 路面の前後の傾きを、目と注視点の高さに足す割合（0〜1。0なら、いつも水平に付いていく。1なら、路面と一緒に傾く）
    fov_deg: float  # 画角（度。縦）
    near: float  # 手前の切り取り面（m）
    far: float  # 奥の切り取り面（m）
    # 滑りに合わせて、カメラを進む向きへ回す値（slip_turn、follow_slip）
    slip_max: float  # 回す角の上限（rad。0なら、この視点では、回さない）
    slip_from: float  # 回し始める速さ（m/s）
    slip_to: float  # いっぱいに回す速さ（m/s）
    slip_step: float  # 1 tickに、回す角が動く上限（rad）


def spec_from_entry(entry: dict) -> CameraSpec:
    """定義データの表 cameras の項目（読み込み検査を通ったもの。GameData.entry("cameras", id)）から、カメラの値を作る。"""
    return CameraSpec(
        camera_id=entry["id"],
        back=float(entry["back_m"]),
        height=float(entry["height_m"]),
        look_ahead=float(entry["look_ahead_m"]),
        look_height=float(entry["look_height_m"]),
        pitch_share=float(entry["pitch_share"]),
        fov_deg=float(entry["fov_deg"]),
        near=float(entry["near_m"]),
        far=float(entry["far_m"]),
        slip_max=radians(entry["slip_max_deg"]),
        slip_from=float(entry["slip_from_m_s"]),
        slip_to=float(entry["slip_to_m_s"]),
        slip_step=radians(entry["slip_rate_deg_s"]) / TICK_HZ,
    )


def camera_problems(entry: dict) -> list:
    """カメラの項目をまたぐ検査。返すのは [(鍵の道, 問題の文)]。呼ぶのは、読み込み検査（cp_core/datadefs.py）。

    注視点が、目より前にあること。目は、車の前方にも置ける（back_m が負）ので、鍵ごとの範囲だけでは、後ろ向きのカメラを通す。
    滑りに合わせて、いっぱいに回す速さが、回し始める速さより上であること。
    """
    problems = []
    eye = -entry["back_m"]  # 目の、車の中心から前方への距離
    if entry["look_ahead_m"] <= eye:
        problems.append((("look_ahead_m",), f"{entry['look_ahead_m']} is not ahead of the eye, which is {eye} m ahead of the car (back_m)"))
    if entry["slip_to_m_s"] <= entry["slip_from_m_s"]:
        problems.append((("slip_to_m_s",), f"{entry['slip_to_m_s']} is not above slip_from_m_s ({entry['slip_from_m_s']})"))
    return problems


@dataclass(frozen=True, slots=True)
class CameraPose:
    """カメラの位置と向き。位置は、ロジックの座標。書き換えられない。"""

    eye: tuple  # 目 (x, y, z)。ロジックの座標（m）
    target: tuple  # 注視点 (x, y, z)。ロジックの座標（m）
    fov_deg: float  # 画角（度。縦）
    near: float  # 手前の切り取り面（m）
    far: float  # 奥の切り取り面（m）

    @property
    def heading(self) -> float:
        """目から注視点への、平面での向き（rad。+x が 0、+z が +π/2。−π〜π）。真下か真上を見ているときは 0。"""
        return atan2(self.target[2] - self.eye[2], self.target[0] - self.eye[0])

    @property
    def pitch(self) -> float:
        """仰角（rad。上が正。見下ろしていれば負）。"""
        flat = hypot(self.target[0] - self.eye[0], self.target[2] - self.eye[2])
        return atan2(self.target[1] - self.eye[1], flat)


@dataclass(frozen=True, slots=True)
class CarPose:
    """車の姿勢。描く口、カメラ、判定用の柱が受ける、ただ1つの値。位置は、ロジックの座標。書き換えられない。

    作るのは car_pose_of()（世界から）か car_pose_at()（コースの表と、位置と向きから）。高さと傾きは、車の下の路面のもの。
    view_turn は、カメラだけが読む（車、影、柱、印は、動かない）。
    """

    x: float  # 位置（m）
    y: float  # 車の中心の下の、路面の高さ（m）
    z: float
    heading: float  # 向き（rad。+x が 0、+z が +π/2）
    pitch: float  # 前後の傾きの角度（rad。前が高いとき正）
    roll: float  # 左右の傾きの角度（rad。左が高いとき正）
    view_turn: float = 0.0  # カメラだけを、車の向きから、車の周りに回す角（rad。左が正）。上限は、視点ごと（CameraSpec の slip_max）


def car_pose_of(sim, view_turn: float) -> CarPose:
    """世界（cp_core.sim の Sim）の、いまの車の姿勢。世界が毎tick持つ値を、写すだけ（読むだけで、世界は変えない）。

    view_turn は、滑りに合わせてカメラを回す角（走行では cp_core/flow.py の Flow.view_turn、再生では、録った角。どちらも、DRIFT CAM が OFF なら0）。省けない
    （渡し忘れると、設定が効かないのが、見えない）。sim には、再生の、その時点の値（cp_core/playback.py の Moment）も渡せる。
    """
    car = sim.car
    return CarPose(car.x, sim.height, car.z, car.heading, sim.pitch, sim.roll, view_turn)


def car_pose_at(course, x: float, z: float, heading: float) -> CarPose:
    """コースの表（cp_core.track の Track）の、位置 (x, z) に、向き heading（rad）で置いた車の姿勢。世界の無い所（巡回、テスト）が使う。

    同じ所へ置いた世界（Sim.place_car）の姿勢と、同じ値になる（照会、傾き、角度への直し方が、同じ）。
    """
    query = course.query(x, z)
    slope_long, slope_lat = course.slopes(query, heading)
    return CarPose(x, query.height, z, heading, atan(slope_long), atan(slope_lat))


def view_pose(spec: CameraSpec, car: CarPose) -> CameraPose:
    """車に付いていくカメラの位置と向き。後方追従も、バンパーも、カメラの値 spec だけの違いで、ここで作る。

    目は、車の後方 back m（負なら前方）、注視点は、車の前方 look_ahead m。高さは、どちらも、車の下の路面の高さ car.y に、カメラの値を足す。
    さらに、路面の前後の傾き（前へ1 m進むごとの、高さの増し）の pitch_share 倍を、車の中心からの距離の分だけ足す（前が高ければ、前方の点が上がる）。
    左右の傾きと、車体の揺れは、使わない。「前方」と「後方」は、車の向きから car.view_turn だけ回した向き（視点の上限 slip_max で切る。バンパーは0）。
    """
    ahead = car.heading + max(-spec.slip_max, min(spec.slip_max, car.view_turn))
    fx, fz = cos(ahead), sin(ahead)
    climb = spec.pitch_share * tan(car.pitch)
    return CameraPose(
        eye=(car.x - fx * spec.back, car.y + spec.height - climb * spec.back, car.z - fz * spec.back),
        target=(car.x + fx * spec.look_ahead, car.y + spec.look_height + climb * spec.look_ahead, car.z + fz * spec.look_ahead),
        fov_deg=spec.fov_deg,
        near=spec.near,
        far=spec.far,
    )


# --- 滑りに合わせて、カメラを進む向きへ回す角 ---
def slip_turn(spec: CameraSpec, vx: float, vy: float) -> float:
    """車の速度（車体の座標。vx が前、vy が左。m/s）に見合う、カメラを車の向きから回す角（rad。左が正）。ならす前の値。

    進む向きと、車の向きのずれ（滑り角）が slip_max までは、ずれと同じ角（カメラは、進む向きを見る）。slip_max を超えたら、そこで止め、90度を超えたら、
    180度（後ろ向きに進む）で0になるまで、減らす。速さが slip_from から slip_to までは、割合を0から1へ上げる（止まりかけと、車庫入れのような低い速さで、
    向きのずれだけが大きく出るため）。どこでも、つながっている（後ろ向きになった瞬間に、カメラが反対側へ跳ばない）。
    """
    slip, speed = atan2(vy, vx), hypot(vx, vy)
    turn = min(abs(slip), spec.slip_max, spec.slip_max * (pi - abs(slip)) / (0.5 * pi))
    return copysign(turn * max(0.0, min(1.0, (speed - spec.slip_from) / (spec.slip_to - spec.slip_from))), slip)


def follow_slip(spec: CameraSpec, turn: float, vx: float, vy: float) -> float:
    """滑りに合わせて回す角の、1 tick後の値。turn は、いまの値。

    動く上限 slip_step までは、slip_turn() に遅れずに付いていく（ならすと、車が素早く向きを変えたときに、カメラも一緒に回って、揺れて見える）。
    上限があるのは、壁に当たったときのため：進む向きが、1 tickで大きく変わる。
    """
    return turn + max(-spec.slip_step, min(spec.slip_step, slip_turn(spec, vx, vy) - turn))


def chunk_visible(pose: CameraPose, center_x: float, center_z: float, radius: float, aspect: float) -> bool:
    """塊（中心 (center_x, center_z)、半径 radius。ロジックの座標の平面）が、見えるか。aspect は、画面の縦横比（幅 ÷ 高さ）。

    中心までの距離が、奥＋半径より近く、前方への射影が、−半径より大きく（試作の決め）、画面の左右の外に出ていなければ、見える。
    左右の外：前方の距離 f、横の距離 l、横の画角の半分 θ（tan θ ＝ tan(縦の画角 ÷ 2) × 縦横比）で、|l|cosθ − f sinθ（画面の左右の端の面までの、
    平面での距離）が、半径＋CULL_SIDE_MARGIN_M より大きいこと。
    見下ろす角が CULL_STEEP_DEG を超えるカメラでは、左右を見ない（足元の写る幅が、平面の計算より広い）。真下か真上を見ているとき
    （前方が、平面で決まらない）は、距離だけで決める。
    """
    dx, dz = center_x - pose.eye[0], center_z - pose.eye[2]
    reach = pose.far + radius
    if dx * dx + dz * dz >= reach * reach:
        return False
    fx, fz = pose.target[0] - pose.eye[0], pose.target[2] - pose.eye[2]
    flat = hypot(fx, fz)
    if flat <= 0.0:
        return True
    ahead = (dx * fx + dz * fz) / flat
    if ahead <= -radius:
        return False
    if pose.pitch < -radians(CULL_STEEP_DEG):
        return True
    half = atan(tan(0.5 * radians(pose.fov_deg)) * aspect)
    return abs(dx * fz - dz * fx) / flat * cos(half) - ahead * sin(half) <= radius + CULL_SIDE_MARGIN_M


def chunk_near(pose: CameraPose, center_x: float, center_z: float, radius: float, near_m: float) -> bool:
    """塊（中心と半径は chunk_visible と同じ）を、近い版で描くか。目から塊の円の端までの、平面での距離が、near_m（m）より近ければ、近い版。

    カメラの位置だけで決める（前に、どちらで描いたかを、覚えない。判定用の描き直しと、ふだんの実描画が、同じ版になる）。
    """
    return hypot(center_x - pose.eye[0], center_z - pose.eye[2]) - radius < near_m


def blocks_car(pose: CameraPose, car: CarPose, center_x: float, center_z: float, radius: float, half_width: float) -> bool:
    """景観物の円（中心 (center_x, center_z)、半径 radius。ロジックの座標の平面）が、目と車の間に来て、車を隠すか。half_width は、車の半幅（m）。

    目から車の中心までの線分と、円の中心との、平面での距離が、radius ＋ half_width より小さければ、隠す。半幅を足さないと、車の片側だけを隠す柱が残る。
    カメラと車の位置だけで決める（前の呼び出しを、覚えない）。高さは見ない（道の上をまたぐ物には、使わない）。
    """
    dx, dz = car.x - pose.eye[0], car.z - pose.eye[2]
    px, pz = center_x - pose.eye[0], center_z - pose.eye[2]
    long2 = dx * dx + dz * dz
    share = min(1.0, max(0.0, (px * dx + pz * dz) / long2)) if long2 > 0.0 else 0.0  # 線分の上の、円の中心にいちばん近い点（目が0、車が1）
    return hypot(px - share * dx, pz - share * dz) < radius + half_width


# --- 背景（空と山並みの横長の絵）を写すための量 ---
def focal_px(fov_deg: float, screen_h: int) -> float:
    """焦点距離（画素）。画角は、縦の画角（度）。画面の中央では、向きが 1 rad 変わると、絵が、この画素だけ動く。"""
    return 0.5 * screen_h / tan(0.5 * radians(fov_deg))


def backdrop_period_px(fov_deg: float, screen_h: int) -> int:
    """背景の絵が、1周する幅（画素）。向きが1周（2π）で、絵が、ちょうど1周ぶん動く幅。絵は、この幅で、横に繰り返す。"""
    return max(1, int(round(TWO_PI * focal_px(fov_deg, screen_h))))


def backdrop_shift_px(heading: float, period_px: int) -> int:
    """背景の絵を、右へずらす量（画素。0以上、period_px 未満）。絵の列 u は、画面の x = (u + ずらす量) を period_px で折り返した所に写る。

    heading は、カメラの向き（rad。CameraPose.heading）。向きが増える（左へ回る）と、絵は、右へ流れる。1周で、元に戻る。
    """
    return int(floor(heading / TWO_PI * period_px)) % period_px


def horizon_row(pose: CameraPose, screen_h: int) -> int:
    """地平線が写る行（画面の y。上が0）。見下ろしているほど、上へ行く。画面の外の値も、そのまま返す。"""
    return int(round(0.5 * screen_h + focal_px(pose.fov_deg, screen_h) * tan(pose.pitch)))


# --- 判定用の柱（検証の口があるときにだけ使う） ---
def pillar_positions(car: CarPose) -> tuple:
    """判定用の柱の位置。返すのは ((左の柱の x, z), (右の柱の x, z))。ロジックの座標。

    車の位置と向きから、前へ PILLAR_AHEAD_M、左（と右）へ PILLAR_SIDE_M。
    左の向きの単位ベクトルは (−sin h, cos h)（向き0で、左は +z）。
    """
    fx, fz = cos(car.heading), sin(car.heading)
    ahead_x, ahead_z = car.x + fx * PILLAR_AHEAD_M, car.z + fz * PILLAR_AHEAD_M
    left_x, left_z = -fz * PILLAR_SIDE_M, fx * PILLAR_SIDE_M
    return (ahead_x + left_x, ahead_z + left_z), (ahead_x - left_x, ahead_z - left_z)


def pillar_parts(car: CarPose) -> tuple:
    """判定用の柱の形。返すのは (左の柱, 右の柱)。どちらも、片面の板（cp_core.mesh の MeshPart）。ロジックの座標。

    板は、車の下の路面の高さ car.y から、まっすぐ上へ立ち（傾きは使わない）、表が、車の後ろの側（カメラの側）を向く：
    (b−a)×(c−a) が (−cos h, 0, −sin h)。カメラと同じ高さに立つので、画面の中の位置は、カメラが
    車の真後ろにいる間（回す角 view_turn が0の間）、どこでも同じ。
    ロジックの座標の形なので、Pyxelの3Dへは、コースと同じ変換（z の反転と、頂点の順の入れ替え）を通す。
    """
    facing = (-cos(car.heading), -sin(car.heading))
    parts = []
    for name, (px, pz) in zip((PILLAR_LEFT, PILLAR_RIGHT), pillar_positions(car)):
        vertices, triangles = mesh.board((px, car.y + 0.5 * PILLAR_HEIGHT_M, pz), facing, PILLAR_WIDTH_M, PILLAR_HEIGHT_M)
        parts.append(mesh.MeshPart(name, PILLAR_ROLES[name], vertices, triangles))
    return tuple(parts)
