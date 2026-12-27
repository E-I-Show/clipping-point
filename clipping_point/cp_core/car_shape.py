"""車の形と、見た目の値（純Python）。定義データの断面の表から、車体と車輪の頂点と三角形を作る。決まりは .claude/rules/car-look.md。

ここで作る形は、全部、模型の座標（鼻先が +X、右が +Z、上が +Y、原点は接地中心。右手系）。ロジックの座標ではない。
Pyxelの3Dへは、そのまま渡す（z の反転も、頂点の順の入れ替えも、しない。車の根のノードの変換の下に置く）。
ロジックの座標と同じ扱いにすると、車だけが、鏡写しになる。面の向きの決まりは cp_core/mesh.py（(b−a)×(c−a) が外向き）。
  断面（sections） 車を横切る線。後ろから前へ9つ。1つの断面は、左右対称の8つの点（輪）：左の底、左の腰板、左の窓の下、左の上面、
                   右の上面、右の窓の下、右の腰板、右の底。底の半幅は、腰板の半幅の SKIRT_RATIO 倍
  車体（body）     胴：隣り合う輪の間を、7本の帯（裾、側面、上の側面、上面、上の側面、側面、裾）と床でつなぎ、後ろと前に蓋をする。
                   ほかに、ミラー2つと、付ける車（shape の wing）だけ、後ろの羽根。どれも、位置を断面から決める
  車輪（wheel）    8角の筒と、外を向く面（中心が原点。軸は Z で、面は +Z）。4輪で共有し、左の車輪は、描く側が裏返して置く。
                   前軸は、重心から前へ（ホイールベース×(1−前軸の重量配分)）、後軸は、後ろへ。左右は ∓トレッド÷2。高さは、タイヤの半径
  面の名           色を決める名（PAINT、GLASS など）。同じ名の三角形を、1つの部品（MeshPart）にまとめる。部品の名が、面の名
車輪は、車体の子にしない（車の根の下に置く。車体の揺れで、車輪が浮かないため）。
寸法は、車の項目の body（半長、ホイールベース、トレッド、前軸の重量配分）、drivetrain（タイヤの半径）、shape。
寸法の矛盾の検査（shape_problems）は、読み込み検査（cp_core/datadefs.py）が呼ぶ。ここからは datadefs を読み込まない。
見た目の値（CarLook）は、舵、車輪の回転、ブレーキランプ、車体の揺れ。世界と、車の前へ動いた距離の積み上げだけから作る（car_look_of。前の呼び出しの値を持たない。
  積み上げを持つのは、走行では画面の状態（cp_core/flow.py）、再生では cp_core/playback.py）。
判定用の印（mark_parts）は、検証の口があるときにだけ使う、左右と前後の向きの目印。模型の座標で、車の根の下に置く。
"""
from dataclasses import dataclass
from math import cos, pi, radians, sin

from cp_core import mesh
from cp_core.vehicle import GRAVITY, WHEELS

TWO_PI = 2.0 * pi
SECTION_COUNT = 9  # 断面の数。面の名の表（SEGMENT_FACES）が、断面の間の数（8つ）で決まるので、固定
TRIANGLES_MAX = 270  # 1台の三角形の数の上限（docs/design/overview.md の「描画」の決め）。影は、Pyxelが描くときに作るので、含まない
# 車体の色に使ってよい、色の役割の名（cp_core/palette.py の ROLES）。1段暗い兄弟色があり、広い面に陰影が付く色だけ。
PAINTS = ("white", "red", "orange", "yellow", "blue", "blue_light", "silver")

# --- 面の名と、色 ---
PAINT, GLASS, TRIM, HEAD, TAIL, DARK, TIRE = "paint", "glass", "trim", "head", "tail", "dark", "tire"
TAIL_OFF_ROLE, TAIL_ON_ROLE = "red_dark", "brake_lamp"  # 尾灯の色。点いた色は、陰影で暗くならない（パレットの unshaded）
# 面の名と、色の役割の名。車体の色（PAINT）は、車の項目の paint。尾灯（TAIL）は、描く側が、描くたびに、点いた色か消えた色で塗る。
# 窓（GLASS）は、役割 glass でなく、紺：glass は、日の当たる面で、陰影が路面の色（asphalt_mid）になり、後ろの窓が、路面に溶けて、屋根だけが浮いて見える。
FACE_ROLES = {GLASS: "navy", TRIM: "asphalt_dark", HEAD: "cream", TAIL: TAIL_OFF_ROLE, DARK: "black", TIRE: "tire"}
FACES = (PAINT, *FACE_ROLES)  # 並びが、車の色見本の絵の、矩形の番号（cp_app/render.py の make_skin）
WHEEL_FACE = "wheel_face"  # 車輪の、外を向く面。1色でなく、絵（WHEEL_DOTS）を貼る
WHEEL_DOT_ROLES = {".": "tire", "o": "silver", "x": "asphalt_dark"}  # 車輪の面の絵の、点の字と、色の役割の名
WHEEL_DOTS = (  # 車輪の面の絵（外から見た向き）。タイヤの輪、銀のホイール、濃い穴5つ（回った角度が、穴の位置で分かる）
    "................",
    "................",
    "......oooo......",
    "....ooxxxxoo....",
    "...ooooxxoooo...",
    "...oxooxxooxo...",
    "..oxxxooooxxxo..",
    "..oxxxooooxxxo..",
    "..oooooooooooo..",
    "..ooooxooxoooo..",
    "...oxxxooxxxo...",
    "...ooxxooxxoo...",
    "....ooxooxoo....",
    "......oooo......",
    "................",
    "................",
)
# 割り切り：窓、灯火、裾の割り当て（SEGMENT_FACES と、前後の蓋）、ミラー、羽根の形は、4車種で同じものを、ここに置く。
# 見直す時：段4の、車ごとの作り分け。
# 断面の間ごとの、面の名（裾、側面、上の側面、上面）。後ろから前へ。左右は、同じ。
SEGMENT_FACES = (
    (TRIM, TRIM, TAIL, PAINT),  # 後ろの端。角に、尾灯が回り込む
    (TRIM, PAINT, PAINT, PAINT),  # トランク
    (TRIM, PAINT, GLASS, GLASS),  # 後ろの窓
    (TRIM, PAINT, GLASS, PAINT),  # 屋根
    (TRIM, PAINT, GLASS, GLASS),  # 前の窓
    (TRIM, PAINT, PAINT, PAINT),  # ボンネット
    (TRIM, PAINT, PAINT, PAINT),
    (TRIM, TRIM, HEAD, PAINT),  # 前の端
)
SKIRT_RATIO = 0.94  # 底の半幅の、腰板の半幅に対する割合
LAMP_SHARE = 0.3  # 前後の蓋の、上の帯の、灯火1つの幅の割合（残りが、真ん中）
MIRROR_X_M, MIRROR_LENGTH_M, MIRROR_HEIGHT_M = 0.62, 0.10, 0.09  # ミラーの、前後の位置（真ん中）、前後の長さ、高さ
MIRROR_LIFT_M, MIRROR_OUT_M = 0.06, 0.14  # 窓の下の線から、ミラーの真ん中まで上へ。窓の下の線の半幅から、外の端まで外へ
WING_X_M, WING_THICK_M, WING_LIFT_M = (-2.05, -1.75), 0.04, 0.18  # 羽根の板の、前後の端、厚み、トランクの上面から板の下まで
WING_HALF_RATIO, WING_LEG_RATIO = 0.9, 0.64  # 羽根の板の半幅と、支柱の横の位置の、いちばん広い半幅に対する割合
WING_LEG_X_M, WING_LEG_WIDTH_M = (-1.93, -1.83), 0.05  # 支柱の、前後の端と、幅
SINK_M = 0.03  # 車体に付ける物（ミラー、支柱）の端を、車体の中へ埋める深さ（すき間を見せない。窓の面は、ねじれた四角なので、補った幅から1〜2 cmずれる）
FACE_TOP, FACE_BOTTOM, FACE_RIGHT, FACE_LEFT = 2, 3, 4, 5  # 箱の面の番号（mesh.BOX_FACES の並び）。上（+y）、下（−y）、右（+z）、左（−z）
WHEEL_SIDES = 8  # 車輪の角の数
BRAKE_LAMP_FROM = 0.05  # ブレーキの指令（0〜1）が、これを超えている間、尾灯が点く（docs/design/stage1.md の8.2）
# 割り切り：影は、4車種で同じ楕円（形も向きも、日の向きに頼らない）。見直す時：段4の、車ごとの作り分け。
SHADOW_LENGTH_M, SHADOW_WIDTH_M = 4.4, 2.0  # 影の楕円の、前後の長さと、幅
SHADOW_LIFT_M, SHADOW_REACH_M = 0.3, 1.0  # 楕円を置く高さと、そこから、貼る先の面を探す距離
SHADOW_DITHER = 0.5  # 影の濃さ（0〜1。画素を、市松に、この割合だけ黒くする）
# 判定用の印（左右と前後の向きの目印）。調整する値ではなく、検証の決め（道具の判定の余裕 tools/budgets.json と、対で決める）。
MARK_RIGHT, MARK_NOSE = "mark_right", "mark_nose"  # 印の名（部品の名。結果の鍵にも使う）
MARK_CENTERS = {MARK_RIGHT: (0.0, 1.0, 1.5), MARK_NOSE: (3.0, 1.0, 0.0)}  # 印の中心（模型の座標。m）。右の印は +Z、鼻先の印は +X
MARK_ROLES = {MARK_RIGHT: "yellow", MARK_NOSE: "pink"}  # 印の、色の役割の名。柱（cp_core/camera.py の PILLAR_ROLES）とも、違う色
MARK_SIZE_M = 0.5  # 印の板の、幅と高さ（m）


@dataclass(frozen=True, slots=True)
class Sway:
    """車体の揺れの値（見た目だけ。走りには効かない）。角度は rad。"""

    pitch_per_g: float  # 前後の車体加速度が 1 g のときの、前後の傾き
    roll_per_g: float  # 左右の車体加速度が 1 g のときの、左右の傾き
    pitch_max: float  # 前後の傾きの上限
    roll_max: float  # 左右の傾きの上限


@dataclass(frozen=True, slots=True)
class CarShape:
    """車の形。模型の座標。書き換えられない。"""

    car_id: str  # 車の id
    paint: str  # 車体の色の役割の名
    body: tuple  # 車体の部品（面の名ごとに1つ。cp_core.mesh の MeshPart）。車体のノード（揺れを掛ける）に置く
    wheel: tuple  # 車輪1つの部品（筒と、外を向く面。中心が原点、面は +Z）。4輪で共有する
    wheel_centers: tuple  # 4輪の中心 ((x, y, z), …)。模型の座標。並びは cp_core.vehicle の WHEELS（前左、前右、後左、後右）
    wheel_radius: float  # タイヤの半径（m）。回転の計算と、車体の揺れの中心の高さに使う
    sway: Sway  # 車体の揺れの値

    @property
    def body_triangles(self) -> int:
        return sum(part.triangle_count for part in self.body)

    @property
    def wheel_triangles(self) -> int:
        """車輪1つの三角形の数。"""
        return sum(part.triangle_count for part in self.wheel)

    @property
    def triangle_count(self) -> int:
        return self.body_triangles + len(self.wheel_centers) * self.wheel_triangles


@dataclass(frozen=True, slots=True)
class CarLook:
    """車の見た目の値。描く口と、判定用の実描画が、車の姿勢（cp_core/camera.py の CarPose）の隣で受ける。書き換えられない。

    傾きの符号は、CarPose と同じ（前が高い、左が高い、が正）。車体だけに掛ける（車輪、影、印には、掛けない）。
    """

    steer: float  # 前輪の舵角（rad。左が正）
    spin: float  # 車輪が前へ回った角度（rad。0以上、1回転（2π）未満）
    brake: bool  # ブレーキランプが点いているか
    pitch: float  # 車体の揺れの、前後の傾き（rad。前が高いとき正。制動で負）
    roll: float  # 車体の揺れの、左右の傾き（rad。左が高いとき正。左旋回で正）


REST = CarLook(0.0, 0.0, False, 0.0, 0.0)  # 止まった車の見た目（巡回と、テストが使う）


def _limited(value: float, most: float) -> float:
    return max(-most, min(most, value))


def brake_lamp_on(command) -> bool:
    """尾灯が点くか。command は、直近のtickの指令（cp_core.controls の Command）。リプレイを録る係（cp_core/replay.py）も、これを使う。"""
    return command.brake > BRAKE_LAMP_FROM


def car_look_of(sim, shape: CarShape, rolled: float) -> CarLook:
    """世界（cp_core.sim の Sim）の、いまの車の見た目。shape は、その車の形。世界は、読むだけ（何も変えない）。再生では、世界の代わりに、その時点の値
    （cp_core/playback.py の Moment）を渡す。

    rolled は、車の前へ動いた距離の積み上げ（m。後退で減る。走行では Flow.rolled、再生では Moment.rolled）。省けない（渡し忘れると、車輪が回らないのが、
    見えない）。回転は、それを、タイヤの半径で割って、1回転で折り返した値。コースと逆を向いて前進しても、前へ回る。
    揺れは、ならした車体加速度（荷重移動と同じ値）から：制動で前が下がり、加速で後ろが下がり、左旋回で右が下がる。
    どれも、渡された値だけで決まる（同じ値から、もう1度描いても、同じ絵になる）。
    """
    car, sway = sim.car, shape.sway
    return CarLook(
        steer=car.steer,
        spin=(rolled / shape.wheel_radius) % TWO_PI,
        brake=brake_lamp_on(sim.command),
        pitch=_limited(sway.pitch_per_g * car.axf / GRAVITY, sway.pitch_max),
        roll=_limited(sway.roll_per_g * car.ayf / GRAVITY, sway.roll_max),
    )


# --- 寸法の矛盾の検査 ---
def _outer_face(entry: dict) -> float:
    """車輪の外の面の、車の中心線からの距離（m）。"""
    return 0.5 * float(entry["body"]["track_m"]) + 0.5 * float(entry["shape"]["tire_width_m"])


def shape_problems(entry: dict) -> list:
    """車の形の、寸法の矛盾の検査。読み込み検査が、鍵ごとの規則を全部通った項目にだけ呼ぶ。返すのは [(鍵の道, 問題の文)]。

    - 断面の x が、後ろから前へ増え、両端が、車体の半長（当たりの箱）と同じ
    - どの断面も、底 ＜ 腰板 ＜ 窓の下 ＜ 上面（面が、裏返らない）
    - どの半幅も、車輪の外の面より小さい（車輪が、車体に埋まらない）
    - いちばん高い上面が、全高と同じ
    - 三角形が、1台の上限以内（ほかの問題が無いときだけ、形を作って数える）
    """
    shape, half_length = entry["shape"], entry["body"]["half_length_m"]
    sections, sill_y, outer = shape["sections"], shape["sill_y_m"], _outer_face(entry)
    problems = []
    if not sill_y > shape["ground_clearance_m"]:
        problems.append((("shape", "sill_y_m"), f"{sill_y} is not above the ground clearance ({shape['ground_clearance_m']})"))
    for index, want, end in ((0, -half_length, "tail"), (len(sections) - 1, half_length, "nose")):
        if sections[index]["x_m"] != want:
            problems.append((("shape", "sections", index, "x_m"), f"{sections[index]['x_m']} is not at the {end} ({want})"))
    for index, section in enumerate(sections):
        path = ("shape", "sections", index)
        if index and not section["x_m"] > sections[index - 1]["x_m"]:
            problems.append(((*path, "x_m"), f"{section['x_m']} is not ahead of the section behind it ({sections[index - 1]['x_m']})"))
        if not section["belt_y_m"] > sill_y:
            problems.append(((*path, "belt_y_m"), f"{section['belt_y_m']} is not above the sill ({sill_y})"))
        if not section["top_y_m"] > section["belt_y_m"]:
            problems.append(((*path, "top_y_m"), f"{section['top_y_m']} is not above the belt line ({section['belt_y_m']})"))
        for key in ("sill_half_m", "belt_half_m", "top_half_m"):
            if not section[key] < outer:
                problems.append(((*path, key), f"{section[key]} buries the wheels (their outer faces are {outer:.3f} m from the centre line)"))
    highest = max(section["top_y_m"] for section in sections)
    if highest != shape["height_m"]:
        problems.append((("shape", "height_m"), f"{shape['height_m']} is not the height of the highest section ({highest})"))
    if not problems and (count := build_car_shape(entry).triangle_count) > TRIANGLES_MAX:
        problems.append((("shape",), f"{count} triangles (at most {TRIANGLES_MAX} for one car)"))
    return problems


# --- 形を作る ---
class _Faces:
    """面の名ごとに、頂点と三角形をためる。同じ点は、面の名の中で、共有する。"""

    def __init__(self) -> None:
        self.points, self.triangles = {}, {}  # {面の名: {点: 番号}}、{面の名: [三角形, …]}

    def quad(self, face: str, a: tuple, b: tuple, c: tuple, d: tuple) -> None:
        """四角形を1つ足す。点は、輪の順。(b−a)×(c−a) が外向き。割る対角線は、a と c の間。"""
        points = self.points.setdefault(face, {})
        self.triangles.setdefault(face, []).extend(mesh.quad(*(points.setdefault(point, len(points)) for point in (a, b, c, d))))

    def parts(self, roles: dict) -> tuple:
        """部品の並び（FACES の順）。roles は、面の名から、色の役割の名を引く表。"""
        return tuple(mesh.MeshPart(face, roles[face], tuple(self.points[face]), tuple(self.triangles[face])) for face in FACES if face in self.points)


def _ring(section: dict, bottom_y: float, sill_y: float) -> tuple:
    """断面1つの、8つの点。左の底から、上を通って、右の底へ。"""
    x, sill, belt, top = section["x_m"], section["sill_half_m"], section["belt_half_m"], section["top_half_m"]
    left = ((x, bottom_y, -SKIRT_RATIO * sill), (x, sill_y, -sill), (x, section["belt_y_m"], -belt), (x, section["top_y_m"], -top))
    return (*left, *((px, py, -pz) for px, py, pz in reversed(left)))


def _add_strips(faces: _Faces, rings: tuple) -> None:
    """隣り合う輪の間の、7本の帯。左右で、割る対角線を、鏡写しにする（面がねじれていても、陰影が左右で同じになる）。"""
    for behind, ahead, names in zip(rings[:-1], rings[1:], SEGMENT_FACES, strict=True):
        for k, face in enumerate((*names, *reversed(names[:3]))):
            if k <= 3:
                faces.quad(face, behind[k], behind[k + 1], ahead[k + 1], ahead[k])
            else:
                faces.quad(face, behind[k + 1], ahead[k + 1], ahead[k], behind[k])


def _add_floor(faces: _Faces, rings: tuple) -> None:
    """床。輪の下の端に合わせる。下の端の幅が同じ所は、断面をまたいで、1枚にまとめる（途中の点は、辺に接する）。"""
    start = 0
    for index in range(1, len(rings)):
        same = index + 1 < len(rings) and rings[start][0][2] == rings[index][0][2] == rings[index + 1][0][2]
        if not same:
            behind, ahead = rings[start], rings[index]
            faces.quad(DARK, behind[7], behind[0], ahead[0], ahead[7])
            start = index


def _between(a: tuple, b: tuple, share: float) -> tuple:
    return tuple(p + (q - p) * share for p, q in zip(a, b))


def _add_cap(faces: _Faces, ring: tuple, forward: bool, lamp: str, middle: str) -> None:
    """前か後ろの蓋。下から、裾の帯、板、上の帯（左右の灯火と、真ん中）。forward なら、+X を向く。"""

    def add(face: str, low_left: tuple, low_right: tuple, high_right: tuple, high_left: tuple) -> None:
        faces.quad(face, *((low_left, high_left, high_right, low_right) if forward else (low_left, low_right, high_right, high_left)))

    add(TRIM, ring[0], ring[7], ring[6], ring[1])
    add(PAINT, ring[1], ring[6], ring[5], ring[2])
    shares = (0.0, LAMP_SHARE, 1.0 - LAMP_SHARE, 1.0)
    low = [_between(ring[2], ring[5], share) for share in shares]
    high = [_between(ring[3], ring[4], share) for share in shares]
    for k, face in enumerate((lamp, middle, lamp)):
        add(face, low[k], low[k + 1], high[k + 1], high[k])


def _add_box(faces: _Faces, face: str, x: tuple, y: tuple, z: tuple, skip: tuple) -> None:
    """軸に沿った箱。x、y、z は、(小さい端, 大きい端)。skip に並べた面（mesh.BOX_FACES の番号）は、作らない。"""
    vertices, _ = mesh.box(*x, *y, *z)
    for index, corners in enumerate(mesh.BOX_FACES):
        if index not in skip:
            faces.quad(face, *(vertices[corner] for corner in corners))


def _at(sections: list, x: float, key: str) -> float:
    """断面の間を補った、前後の位置 x での、断面の値 key。"""
    for behind, ahead in zip(sections, sections[1:]):
        if x <= ahead["x_m"]:
            break
    share = (x - behind["x_m"]) / (ahead["x_m"] - behind["x_m"])
    return behind[key] + (ahead[key] - behind[key]) * share


def _side_half(sections: list, x: float, y: float) -> float:
    """上の側面（窓の下の線から、上面まで）の、前後の位置 x、高さ y での半幅。"""
    low, high = _at(sections, x, "belt_y_m"), _at(sections, x, "top_y_m")
    belt, top = _at(sections, x, "belt_half_m"), _at(sections, x, "top_half_m")
    return belt + (top - belt) * max(0.0, min(1.0, (y - low) / (high - low)))


def _add_mirrors(faces: _Faces, sections: list) -> None:
    """ドアミラー2つ。内の端は、車体の側面に付ける（上へいくほど細いので、ミラーの上の端の高さで合わせる）。見えない面（内側と下）は、作らない。"""
    ends = (MIRROR_X_M - 0.5 * MIRROR_LENGTH_M, MIRROR_X_M + 0.5 * MIRROR_LENGTH_M)
    middle = _at(sections, MIRROR_X_M, "belt_y_m") + MIRROR_LIFT_M
    heights = (middle - 0.5 * MIRROR_HEIGHT_M, middle + 0.5 * MIRROR_HEIGHT_M)
    inner = min(_side_half(sections, x, heights[1]) for x in ends) - SINK_M
    outer = _at(sections, MIRROR_X_M, "belt_half_m") + MIRROR_OUT_M
    _add_box(faces, PAINT, ends, heights, (-outer, -inner), (FACE_BOTTOM, FACE_RIGHT))
    _add_box(faces, PAINT, ends, heights, (inner, outer), (FACE_BOTTOM, FACE_LEFT))


def _add_wing(faces: _Faces, sections: list) -> None:
    """後ろの羽根（板1枚と、支柱2本）。支柱は、トランクの上面から立てる。見えない面（板の下、支柱の上下と内側）は、作らない。"""
    top, widest = min(_at(sections, x, "top_y_m") for x in WING_LEG_X_M), max(section["belt_half_m"] for section in sections)
    low, half, leg = top + WING_LIFT_M, WING_HALF_RATIO * widest, WING_LEG_RATIO * widest
    _add_box(faces, PAINT, WING_X_M, (low, low + WING_THICK_M), (-half, half), (FACE_BOTTOM,))
    for side, inside in ((-1.0, FACE_RIGHT), (1.0, FACE_LEFT)):
        across = (side * leg - 0.5 * WING_LEG_WIDTH_M, side * leg + 0.5 * WING_LEG_WIDTH_M)
        _add_box(faces, DARK, WING_LEG_X_M, (top - SINK_M, low), across, (FACE_TOP, FACE_BOTTOM, inside))


def _body_parts(shape: dict) -> tuple:
    """車体の部品。面の名ごとに1つ（FACES の順）。"""
    sections, faces = shape["sections"], _Faces()
    rings = tuple(_ring(section, shape["ground_clearance_m"], shape["sill_y_m"]) for section in sections)
    _add_strips(faces, rings)
    _add_floor(faces, rings)
    _add_cap(faces, rings[0], False, TAIL, PAINT)
    _add_cap(faces, rings[-1], True, HEAD, DARK)
    _add_mirrors(faces, sections)
    if shape["wing"]:
        _add_wing(faces, sections)
    return faces.parts({**FACE_ROLES, PAINT: shape["paint"]})


def _wheel_parts(radius: float, width: float) -> tuple:
    """車輪1つの部品（筒と、外を向く面）。中心が原点。軸は Z で、外を向く面は +Z。内側の面は、車体に隠れるので、作らない。"""
    corners = [(cos(TWO_PI * k / WHEEL_SIDES), sin(TWO_PI * k / WHEEL_SIDES)) for k in range(WHEEL_SIDES)]
    outer = tuple((radius * cx, radius * cy, 0.5 * width) for cx, cy in corners)
    tread = _Faces()
    for k in range(WHEEL_SIDES):
        (ax, ay, az), (bx, by, bz) = outer[k], outer[(k + 1) % WHEEL_SIDES]
        tread.quad(TIRE, (ax, ay, -az), (bx, by, -bz), (bx, by, bz), (ax, ay, az))
    face = mesh.MeshPart(
        WHEEL_FACE, FACE_ROLES[TIRE], outer, tuple((0, k, k + 1) for k in range(1, WHEEL_SIDES - 1)),
        picture=WHEEL_FACE, spots=tuple((0.5 + 0.5 * cx, 0.5 - 0.5 * cy) for cx, cy in corners),
    )
    return (*tread.parts(FACE_ROLES), face)


def build_car_shape(entry: dict) -> CarShape:
    """定義データの車の項目（読み込み検査を通ったもの。GameData.entry("cars", id)）から、車の形を作る。模型の座標。"""
    body, shape = entry["body"], entry["shape"]
    radius = float(entry["drivetrain"]["wheel_radius_m"])
    # 車の位置は、重心（車両モデルの決め）。前軸は、重心から前へ、後軸は、後ろへ。
    front_x = float(body["wheelbase_m"]) * (1.0 - float(body["front_weight"]))
    rear_x = front_x - float(body["wheelbase_m"])
    half_track = 0.5 * float(body["track_m"])
    centers = {
        "front_left": (front_x, radius, -half_track), "front_right": (front_x, radius, half_track),
        "rear_left": (rear_x, radius, -half_track), "rear_right": (rear_x, radius, half_track),
    }
    return CarShape(
        car_id=entry["id"],
        paint=shape["paint"],
        body=_body_parts(shape),
        wheel=_wheel_parts(radius, float(shape["tire_width_m"])),
        wheel_centers=tuple(centers[name] for name in WHEELS),
        wheel_radius=radius,
        sway=Sway(*(radians(shape[key]) for key in ("pitch_deg_per_g", "roll_deg_per_g", "pitch_max_deg", "roll_max_deg"))),
    )


def mark_parts() -> tuple:
    """判定用の印の形。返すのは (右の印, 鼻先の印)。どちらも、片面の板（cp_core.mesh の MeshPart）。模型の座標。

    板の表は、車の後ろの側（カメラの側）を向く：(b−a)×(c−a) が (−1, 0, 0)。模型の座標の形なので、Pyxelの3Dへは、そのまま渡し、
    車の根のノードの変換の下に置く（反転も、頂点の順の入れ替えも、しない）。
    """
    parts = []
    for name in (MARK_RIGHT, MARK_NOSE):
        vertices, triangles = mesh.board(MARK_CENTERS[name], (-1.0, 0.0), MARK_SIZE_M, MARK_SIZE_M)
        parts.append(mesh.MeshPart(name, MARK_ROLES[name], vertices, triangles))
    return tuple(parts)
