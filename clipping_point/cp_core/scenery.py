"""景観物（純Python）。看板、スタートのゲート、木の、形の数値と、置き場所の検査。決まりは docs/design/overview.md の「描画」。

景観物は、コースの項目の scenery（{kind, s_m, lateral_m, size_m} の並び。空でよい）で置く。描くだけの物で、車は当たらない。だから、
どこかの区間の、壁の内（舗装と路肩）には置かない（検査 scenery_problems）。
  sign_100、sign_50  ブレーキの目印。コーナーの、100 m手前と50 m手前。size_m は、板の高さ。板の幅は、その SIGN_WIDTH_RATIO 倍
                     板の下端は、壁の上端より SIGN_GAP_M 上（低いと、後方追従の視点では、板が丸ごと、壁に隠れる）。支柱2本。走ってくる車の側だけに表がある
  gate               スタートのゲート。size_m は、路面（中心線）から、梁の下までの高さ。lateral_m は0。柱は、左右の壁の GATE_OUTSIDE_M 外
                     scenery の1行から、3つの物（左の柱、右の柱、梁）を作る。見え隠れは、物ごとに決まる（梁だけが、道の上をまたぐ。over_road）
  tree               木。size_m は、高さ。いつもカメラを向く板（cp_app/render.py が、Node.sprite で描く）
後方追従のカメラと車の間に来た物は、描く側が隠す（cp_core/camera.py の blocks_car）。
足元の高さは、その場所の、法面か、遠い地面の高さ（Track.outside_height）。
形は、ロジックの座標（コースと同じ。Pyxelの3Dへは、z の反転と、頂点の順の入れ替えを通す）。面の向きの決まりは cp_core/mesh.py。
看板の数字は、点の表（SIGN_DOTS）を、色見本の絵の空きに描いて、板に貼る（描くのは cp_app/render.py）。板の、どの角に、絵のどの角を
当てるかは、ここで決める（取り違えると、数字が鏡写しになる）。文字は、数字だけ。
検査は、読み込み検査（cp_core/datadefs.py）が、コースの形の検査を通った項目にだけ呼ぶ。ここからは datadefs を読み込まない。
"""
from dataclasses import dataclass
from math import cos, sin

from cp_core import mesh

SIGN_100, SIGN_50, GATE, TREE = "sign_100", "sign_50", "gate", "tree"
KINDS = (SIGN_100, SIGN_50, GATE, TREE)
SIGNS = (SIGN_100, SIGN_50)
# 形の決め。大きさは、項目の size_m で変える。ここは、形の比と、細い所の太さ。
SIGN_WIDTH_RATIO = 1.6  # 看板の板の、幅 ÷ 高さ
SIGN_GAP_M = 0.4  # 板の下端の、壁の上端からの高さ（m）
SIGN_POST_M = 0.2  # 支柱の幅（m）
SIGN_POST_AT = 0.3  # 支柱の位置。板の真ん中から左右へ、板の幅の、この割合
GATE_OUTSIDE_M = 0.5  # ゲートの柱の中心の、壁からの距離（m）
GATE_PILLAR_M = 0.6  # ゲートの柱の、太さ（m。四角）
GATE_BEAM_M = 0.9  # ゲートの梁の、縦の厚さ（m）。奥行きは、柱と同じ
TREE_WIDTH_RATIO = 0.66  # 木の板の、幅 ÷ 高さ（絵の縦横比と、同じ）
# 部品の名と、色の役割の名（cp_core/palette.py の ROLES）。
BOARD, POST, PILLAR, BEAM = "sign_board", "sign_post", "gate_pillar", "gate_beam"
SIGN_BACK_ROLE, SIGN_INK_ROLE = "white", "black"  # 看板の、板の色と、数字の色
PART_ROLES = {BOARD: SIGN_BACK_ROLE, POST: "asphalt_dark", PILLAR: "silver", BEAM: "red"}
# 看板の数字。# が、数字の色の所。まわりに、1マスの余白を付けて、板いっぱいに貼る。100 の1は、1マスの幅（50 m先でも、0の穴がつぶれない太さにする）。
SIGN_DOTS = {
    SIGN_100: ("#.###.###", "#.#.#.#.#", "#.#.#.#.#", "#.#.#.#.#", "#.###.###"),
    SIGN_50: ("###.###", "#...#.#", "###.#.#", "..#.#.#", "###.###"),
}
# mesh.board() の頂点4つの、絵の中の位置。ロジックの座標では、頂点0は、表を見る人の、右下に来る（模型の座標なら、左下）。順に、右下、左下、左上、右上。
BOARD_SPOTS = ((1.0, 1.0), (0.0, 1.0), (0.0, 0.0), (1.0, 0.0))


@dataclass(frozen=True, slots=True)
class Sprite:
    """いつもカメラを向く板。位置は、ロジックの座標。書き換えられない。"""

    picture: str  # 絵の名（cp_app/render.py の PICTURES の鍵）
    position: tuple  # 板の真ん中 (x, y, z)（m）
    width: float  # 幅（m）
    height: float  # 高さ（m）


@dataclass(frozen=True, slots=True)
class Item:
    """置いた景観物1つ。ロジックの座標。書き換えられない。作るのは place()。"""

    kind: str  # KINDS のどれか
    center: tuple  # 中心 (x, z)。平面（m）。画面の外かを見るための円の、中心
    radius: float  # 円の半径（m）。どの頂点までも届く
    parts: tuple  # 部品（cp_core.mesh の MeshPart）。木は、空
    sprite: Sprite | None = None  # 木の板。木のほかは None
    over_road: bool = False  # 道の上をまたぐ物か（ゲートの梁）。平面では、くぐる間、カメラと車の間に来るが、上にあるので、車を隠さない

    @property
    def triangle_count(self) -> int:
        """描く三角形の数。カメラを向く板は、2つ。"""
        return sum(part.triangle_count for part in self.parts) + (2 if self.sprite is not None else 0)


def _gate_laterals(course, s: float) -> tuple:
    """ゲートの柱2本の、横のずれ（m）。(左, 右)。"""
    return course.side_at(s, "L")[2] + GATE_OUTSIDE_M, -course.side_at(s, "R")[2] - GATE_OUTSIDE_M


def _sign(row: dict, course, ground_y: float) -> tuple:
    s, lateral, height = row["s_m"], row["lateral_m"], row["size_m"]
    x, z, heading = course.pose_at(s, lateral)
    facing = (-cos(heading), -sin(heading))  # 走ってくる車の側
    wall = course.side_at(s, "L" if lateral > 0.0 else "R")[2]
    low = course.height_at(s, wall if lateral > 0.0 else -wall) + course.mesh_wall_height + SIGN_GAP_M  # 板の下端
    width = SIGN_WIDTH_RATIO * height
    vertices, triangles = mesh.board((x, low + 0.5 * height, z), facing, width, height)
    parts = [mesh.MeshPart(BOARD, PART_ROLES[BOARD], vertices, triangles, row["kind"], BOARD_SPOTS)]
    for side in (1.0, -1.0):
        at = lateral + side * SIGN_POST_AT * width
        foot = course.outside_height(s, at, ground_y)
        px, pz, _ = course.pose_at(s, at)
        parts.append(mesh.MeshPart(POST, PART_ROLES[POST], *mesh.board((px, 0.5 * (foot + low), pz), facing, SIGN_POST_M, low - foot)))
    return tuple(parts)


def _gate(row: dict, course, ground_y: float) -> tuple:
    s = row["s_m"]
    x, z, heading = course.pose_at(s)
    fx, fz = cos(heading), sin(heading)
    half, low = 0.5 * GATE_PILLAR_M, course.height_at(s) + row["size_m"]  # 柱の太さの半分と、梁の下の高さ

    def part(name: str, y0: float, y1: float, v0: float, v1: float) -> mesh.MeshPart:
        """コースに沿った向きに ±half、高さ y0〜y1、横のずれ v0〜v1 の箱。箱の向き（前が +x、左が +z）を、コースの向きへ回す。"""
        vertices, triangles = mesh.box(-half, half, y0, y1, v0, v1)
        return mesh.MeshPart(name, PART_ROLES[name], tuple((x + u * fx - v * fz, y, z + u * fz + v * fx) for u, y, v in vertices), triangles)

    left, right = _gate_laterals(course, s)
    return (
        *(part(PILLAR, course.outside_height(s, at, ground_y), low, at - half, at + half) for at in (left, right)),
        part(BEAM, low, low + GATE_BEAM_M, right - half, left + half),
    )


def _item(kind: str, center: tuple, parts: tuple, over_road: bool = False) -> Item:
    """部品のある景観物1つ。円の半径は、中心から、いちばん遠い頂点まで。"""
    radius = max(((px - center[0]) ** 2 + (pz - center[1]) ** 2) ** 0.5 for part in parts for px, _, pz in part.vertices)
    return Item(kind, center, radius, parts, over_road=over_road)


def place(rows, course, ground_y: float) -> tuple:
    """コースの項目の scenery（読み込み検査を通ったもの）を、コースの表 course（cp_core.track の Track）の上に置く。返すのは Item の並び。

    並びは、行の順。1行から1つ（ゲートだけ、左の柱、右の柱、梁の3つ）。ground_y は、遠い地面の板の高さ（Track.mesh_ground_y()）。
    """
    items = []
    for row in rows:
        kind, s, lateral, size = row["kind"], row["s_m"], row["lateral_m"], row["size_m"]
        x, z, _ = course.pose_at(s, lateral)
        if kind == TREE:
            width = TREE_WIDTH_RATIO * size
            foot = course.outside_height(s, lateral, ground_y)
            items.append(Item(kind, (x, z), 0.5 * width, (), Sprite(TREE, (x, foot + 0.5 * size, z), width, size)))
            continue
        if kind == GATE:
            *pillars, beam = _gate(row, course, ground_y)
            for pillar, at in zip(pillars, _gate_laterals(course, s), strict=True):
                items.append(_item(kind, course.pose_at(s, at)[:2], (pillar,)))
            items.append(_item(kind, (x, z), (beam,), over_road=True))
            continue
        items.append(_item(kind, (x, z), _sign(row, course, ground_y)))
    return tuple(items)


def scenery_problems(entry: dict, course) -> list:
    """景観物の置き場所の検査。返すのは [(鍵の道, 問題の文)]。course は、その項目から作ったコースの表。

    s_m が全長の内。ゲートの lateral_m は0。置く点（看板は、板の両端も。ゲートは、柱2本）が、どの区間でも、壁の外にあること。
    """
    problems = []
    for index, row in enumerate(entry["scenery"]):
        kind, s, lateral = row["kind"], row["s_m"], row["lateral_m"]
        if s >= course.length:
            problems.append((("scenery", index, "s_m"), f"{s} is beyond the lap length {course.length:.1f} m"))
            continue
        if kind == GATE and lateral != 0.0:
            problems.append((("scenery", index, "lateral_m"), f"{lateral} must be 0: a gate spans the road (its pillars go outside both walls)"))
            continue
        reach = 0.5 * SIGN_WIDTH_RATIO * row["size_m"] if kind in SIGNS else 0.0
        places = _gate_laterals(course, s) if kind == GATE else (lateral - reach, lateral, lateral + reach)
        for at in places:
            x, z, _ = course.pose_at(s, at)
            found = course.road_at(x, z)
            if found is not None:
                problems.append((("scenery", index), f"{kind} at s={s} reaches {at:.1f} m from the centre line, which is inside the walls of the road at s={found:.0f} m"))
                break
    return problems
