"""カメラ（純Python）。位置と向きの計算、塊が見えるかの判定、背景をずらす量、判定用の柱。決まりは docs/design/overview.md の「描画」。

ここで返す位置は、全部、ロジックの座標（平面が (x, z)、高さが y。+z は、+x の左。向きは +x が 0、+z が +π/2 で、増えると左旋回）。
Pyxelの3Dへ渡すときの、z の反転は、cp_app/render.py の1つの関数が行う（ここでは、反転しない）。
  車の姿勢（CarPose）     位置、車の下の路面の高さ、向き、路面の傾き。描く口、カメラ、判定用の柱へは、この1つを渡す。作る口は2つで、
                          世界から写す car_pose_of と、コースの表と位置から引く car_pose_at（世界の無い、巡回とテスト）
  後方追従（chase_pose）  車の後方 back m、高さ height m から、車の前方 look_ahead m、高さ look_height m を見る（高さは、車の下の路面から）。
                          車の位置と向きに、そのまま付いていく（遅れや、ならしは、入れない。路面の傾きも、使わない）
  見えるかの判定（chunk_visible）  塊の中心までの距離が、奥＋半径より近く、前方への射影が、−半径より大きく、画面の左右の外に出ていない
                          （平面で見る。画面の縦横比は、引数で受ける）
  近い版で描くかの判定（chunk_near）  目から塊の円の端までの距離で決める
  背景（backdrop_*、horizon_row）  空と山並みの横長の絵を、カメラの向きで、横にずらして写すための量。画角は、縦の画角
                          （Pyxelの3Dの fov。試作の記録）。焦点距離（画素）は、(画面の高さ÷2)÷tan(画角÷2)
  判定用の柱（pillar_positions、pillar_parts）  検証の口があるときにだけ使う、左右の向きの目印。車の左前と右前に置く
カメラの値（CameraSpec）は、定義データの表 cameras の項目から作る（spec_from_entry）。いまは、後方追従（CHASE）だけ。
バンパーの視点、TVカメラ、ヘリは、後の段（段1の「走行画面」、段2）。
"""
from dataclasses import dataclass
from math import atan, atan2, cos, floor, hypot, pi, radians, sin, tan

from cp_core import mesh

TWO_PI = 2.0 * pi
CHASE = "chase"  # 表 cameras の、後方追従の項目の id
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
    back: float  # 目の位置。車の後方へ（m）
    height: float  # 目の高さ（m）
    look_ahead: float  # 注視点。車の前方へ（m）
    look_height: float  # 注視点の高さ（m）
    fov_deg: float  # 画角（度。縦）
    near: float  # 手前の切り取り面（m）
    far: float  # 奥の切り取り面（m）


def spec_from_entry(entry: dict) -> CameraSpec:
    """定義データの表 cameras の項目（読み込み検査を通ったもの。GameData.entry("cameras", id)）から、カメラの値を作る。"""
    return CameraSpec(
        camera_id=entry["id"],
        back=float(entry["back_m"]),
        height=float(entry["height_m"]),
        look_ahead=float(entry["look_ahead_m"]),
        look_height=float(entry["look_height_m"]),
        fov_deg=float(entry["fov_deg"]),
        near=float(entry["near_m"]),
        far=float(entry["far_m"]),
    )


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
    """

    x: float  # 位置（m）
    y: float  # 車の中心の下の、路面の高さ（m）
    z: float
    heading: float  # 向き（rad。+x が 0、+z が +π/2）
    pitch: float  # 前後の傾きの角度（rad。前が高いとき正）
    roll: float  # 左右の傾きの角度（rad。左が高いとき正）


def car_pose_of(sim) -> CarPose:
    """世界（cp_core.sim の Sim）の、いまの車の姿勢。世界が毎tick持つ値を、写すだけ（読むだけで、世界は変えない）。"""
    car = sim.car
    return CarPose(car.x, sim.height, car.z, car.heading, sim.pitch, sim.roll)


def car_pose_at(course, x: float, z: float, heading: float) -> CarPose:
    """コースの表（cp_core.track の Track）の、位置 (x, z) に、向き heading（rad）で置いた車の姿勢。世界の無い所（巡回、テスト）が使う。

    同じ所へ置いた世界（Sim.place_car）の姿勢と、同じ値になる（照会、傾き、角度への直し方が、同じ）。
    """
    query = course.query(x, z)
    slope_long, slope_lat = course.slopes(query, heading)
    return CarPose(x, query.height, z, heading, atan(slope_long), atan(slope_lat))


def chase_pose(spec: CameraSpec, car: CarPose) -> CameraPose:
    """後方追従。車の姿勢から、カメラの位置と向きを作る。

    目は、車の後方 back m、注視点は、車の前方 look_ahead m。高さは、どちらも、車の下の路面の高さ car.y に、カメラの値を足す。
    路面の傾きは、使わない（カメラは、いつも水平に付いていく）。
    """
    fx, fz = cos(car.heading), sin(car.heading)
    return CameraPose(
        eye=(car.x - fx * spec.back, car.y + spec.height, car.z - fz * spec.back),
        target=(car.x + fx * spec.look_ahead, car.y + spec.look_height, car.z + fz * spec.look_ahead),
        fov_deg=spec.fov_deg,
        near=spec.near,
        far=spec.far,
    )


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
    (b−a)×(c−a) が (−cos h, 0, −sin h)。カメラと同じ高さに立つので、画面の中の位置は、どこでも同じ。
    ロジックの座標の形なので、Pyxelの3Dへは、コースと同じ変換（z の反転と、頂点の順の入れ替え）を通す。
    """
    facing = (-cos(car.heading), -sin(car.heading))
    parts = []
    for name, (px, pz) in zip((PILLAR_LEFT, PILLAR_RIGHT), pillar_positions(car)):
        vertices, triangles = mesh.board((px, car.y + 0.5 * PILLAR_HEIGHT_M, pz), facing, PILLAR_WIDTH_M, PILLAR_HEIGHT_M)
        parts.append(mesh.MeshPart(name, PILLAR_ROLES[name], vertices, triangles))
    return tuple(parts)
