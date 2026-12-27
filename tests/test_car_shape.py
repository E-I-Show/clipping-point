"""車の形と、見た目の値（cp_core.car_shape）のテスト。面の向き、穴、左右の対称、車輪との位置、寸法の矛盾の検査、世界から作る見た目の値、
判定用の印。pyxel は読み込まない。

形は、全部、模型の座標（鼻先が +X、右が +Z、上が +Y、原点は接地中心）。ロジックの座標（+z が左）ではない。
車の項目は、実物の定義データ（clipping_point/data/cars.json）を、アプリと同じ読み方で読む。4車種とも、同じ決まりを見る。
面の向きの決まり（(b−a)×(c−a) が外向き）は cp_core/mesh.py。色見本の絵と、ノードの変換（符号）は tests/test_render.py。
形は、面の名ごとの部品に分かれているので、点を共有する三角形をつないで、物（胴、ミラー、羽根の板、支柱）に組み直して見る。
"""
import dataclasses
import functools
import math

import pytest

import input_reference
from cp_app import data_files
from cp_core import car_shape, palette
from cp_core.camera import PILLAR_ROLES
from cp_core.car_shape import REST, CarLook, CarShape, build_car_shape, car_look_of, mark_parts, shape_problems
from cp_core.input_frame import InputFrame
from cp_core.mesh import MeshPart
from cp_core.vehicle import GRAVITY, WHEELS

CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")
WINGED = ("shirogane", "arashi")  # 後ろの羽根の付く車
# 車輪の外の面（トレッド ÷ 2 ＋ タイヤの幅 ÷ 2）、胴のいちばん広い半幅、全高。車ごと（cars.json の値から、手で計算した数）。
OUTER_FACE_M = {"kazane": 0.82, "tsubame": 0.845, "shirogane": 0.855, "arashi": 0.865}
WIDEST_M = {"kazane": 0.805, "tsubame": 0.83, "shirogane": 0.84, "arashi": 0.85}
HEIGHT_M = {"kazane": 1.24, "tsubame": 1.3, "shirogane": 1.28, "arashi": 1.36}
HALF_LENGTH_M, HALF_WIDTH_M, CLEARANCE_M, TIRE_WIDTH_M = 2.1, 0.85, 0.17, 0.22


@functools.cache
def loaded():
    return data_files.load({}, None)


def car_entry(car_id: str = "kazane") -> dict:
    """実物の車の項目。引くたびに、新しい複製（テストの中で、書き換えてよい）。"""
    return loaded().entry("cars", car_id)


@functools.cache
def shape(car_id: str = "kazane") -> CarShape:
    return build_car_shape(car_entry(car_id))


def corners_of(parts) -> list:
    """部品の並びの、三角形の一覧（頂点の座標の3つ組）。"""
    return [tuple(part.vertices[index] for index in triangle) for part in parts for triangle in part.triangles]


def normal_of(triangle) -> tuple:
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
    ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
    return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx


def middle_of(points) -> tuple:
    points = list(points)
    return tuple(sum(point[axis] for point in points) / len(points) for axis in range(3))


def extent(points, axis: int) -> tuple:
    values = [point[axis] for point in points]
    return min(values), max(values)


def pieces(parts) -> list:
    """三角形を、点を共有するものどうしでつないだ、物ごとの一覧。大きい順（頭が、胴）。"""
    groups = []  # [(点の集まり, 三角形の一覧)]
    for triangle in corners_of(parts):
        points, triangles = set(triangle), [triangle]
        rest = []
        for group in groups:
            if group[0] & points:
                points |= group[0]
                triangles = group[1] + triangles
            else:
                rest.append(group)
        groups = [*rest, (points, triangles)]
    return [triangles for _, triangles in sorted(groups, key=lambda group: -len(group[1]))]


def points_of(triangles) -> set:
    return {point for triangle in triangles for point in triangle}


def torso(car_id: str) -> list:
    """胴（輪の間の帯、床、前後の蓋）の三角形。"""
    return pieces(shape(car_id).body)[0]


# --- 形 ---
@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_has_a_body_of_coloured_faces_and_one_wheel_for_four_places(car_id):
    made = shape(car_id)
    assert type(made) is CarShape and made.car_id == car_id and made.paint == car_entry(car_id)["shape"]["paint"]
    assert all(type(part) is MeshPart for part in (*made.body, *made.wheel))
    # 部品は、面の名ごとに1つ。色の役割は、面の名の表（車体の色だけ、車の項目）から。
    assert [part.name for part in made.body] == ["paint", "glass", "trim", "head", "tail", "dark"]
    assert [part.role for part in made.body] == [made.paint, "navy", "asphalt_dark", "cream", "red_dark", "black"]
    assert [(part.name, part.role, part.picture) for part in made.wheel] == [("tire", "tire", ""), ("wheel_face", "tire", "wheel_face")]
    assert {part.role for part in (*made.body, *made.wheel)} <= set(palette.ROLES) and len(made.wheel_centers) == 4
    # 三角形：胴144（帯112、床12、蓋20）、ミラー8 × 2、羽根の板10と支柱6 × 2（付く車だけ）、車輪22 × 4。1台270まで。
    winged = car_id in WINGED
    assert [len(piece) for piece in pieces(made.body)] == ([144, 10, 8, 8, 6, 6] if winged else [144, 8, 8])
    assert (made.body_triangles, made.wheel_triangles, made.triangle_count) == ((182, 22, 270) if winged else (160, 22, 248))
    assert made.triangle_count <= car_shape.TRIANGLES_MAX == 270
    with pytest.raises(dataclasses.FrozenInstanceError):
        made.body = ()


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_every_face_points_outwards(car_id):
    # 胴は、面の中心から、車の中ほどを前後に通る線（高さ0.42 m）へ向いた側が、内。ミラー、羽根、支柱、車輪は、それぞれの真ん中が、内。
    for number, triangles in enumerate(pieces(shape(car_id).body) + pieces(shape(car_id).wheel)):
        center = middle_of(points_of(triangles))
        for triangle in triangles:
            x, y, z = middle_of(triangle)
            inside = (0.9 * x, 0.42, 0.0) if number == 0 else center
            normal = normal_of(triangle)
            assert sum(n * (p - q) for n, p, q in zip(normal, (x, y, z), inside)) > 1e-6, (number, triangle)


def uncovered_edges(triangles) -> list:
    """穴の縁：三角形の辺を、直線ごとに、向きを符号にして足し合わせ、0にならない区間の一覧。

    閉じた形では、どの辺も、反対の向きの辺で覆われる。辺の途中に、隣の三角形の点が接していても（1本の辺が、向こう側では2本）、覆われていれば、穴は無い。
    """
    lines = {}
    for triangle in triangles:
        for a, b in zip(triangle, (*triangle[1:], triangle[0])):
            low, high = min(a, b), max(a, b)
            length = math.dist(low, high)
            along = tuple(round((q - p) / length, 4) + 0.0 for p, q in zip(low, high))
            start = sum(p * d for p, d in zip(low, along))
            foot = tuple(round(p - start * d, 3) + 0.0 for p, d in zip(low, along))  # 原点から、直線への垂線の足（直線の名の一部）
            lines.setdefault((along, foot), []).append((start, start + length, 1 if a == low else -1))
    holes = []
    for name, spans in lines.items():
        cuts = sorted({round(value, 3) for span in spans for value in span[:2]})
        for low, high in zip(cuts, cuts[1:]):
            middle = 0.5 * (low + high)
            if high - low > 0.002 and sum(sign for start, end, sign in spans if start < middle < end):
                holes.append((name, low, high))
    return holes


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_the_torso_has_no_holes(car_id):
    # 胴（輪、前後の蓋、床）に、穴が見えない。ミラーと羽根は除く（車体に隠れる面と、下の面を、作っていない）。
    triangles = torso(car_id)
    assert uncovered_edges(triangles) == []
    # 見張りの確かめ：三角形を1つ抜くと、穴になる。1つ裏返しても、分かる。
    assert uncovered_edges(triangles[1:]) and uncovered_edges([triangles[0][::-1], *triangles[1:]])


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_is_the_same_on_the_left_and_on_the_right(car_id):
    made = shape(car_id)
    for part in made.body:
        assert {(x, round(y, 9), round(-z, 9) + 0.0) for x, y, z in part.vertices} == {(x, round(y, 9), round(z, 9) + 0.0) for x, y, z in part.vertices}, part.name
        # 面の向きごとの広さも、左右で同じ（陰影が、左右で同じになる）。側面は、ねじれた四角なので、割る対角線を鏡写しにしないと、向きが変わる。
        areas = {}
        for triangle in corners_of([part]):
            normal = normal_of(triangle)
            size = math.hypot(*normal)
            way = tuple(round(value / size, 4) + 0.0 for value in normal)
            areas[way] = areas.get(way, 0.0) + 0.5 * size
        assert {(x, y, -z + 0.0): pytest.approx(area) for (x, y, z), area in areas.items()} == areas, part.name
    front_left, front_right, rear_left, rear_right = made.wheel_centers
    assert (front_left[0], front_left[1], -front_left[2]) == front_right and (rear_left[0], rear_left[1], -rear_left[2]) == rear_right


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_the_torso_has_the_size_of_the_car_and_the_wheels_stand_out_of_it(car_id):
    points = points_of(torso(car_id))
    # 前後は ±半長（鼻先が +X の端）、下は最低地上高、上は全高。
    assert extent(points, 0) == (-HALF_LENGTH_M, HALF_LENGTH_M) and extent(points, 1) == (CLEARANCE_M, HEIGHT_M[car_id])
    assert HALF_LENGTH_M == car_entry(car_id)["body"]["half_length_m"]
    # 車輪の外の面は、胴のどこよりも、1.5 cm外（車輪が、車体に埋まらない）。ミラーは、比べない。
    assert extent(points, 2) == (-WIDEST_M[car_id], WIDEST_M[car_id])
    made = shape(car_id)
    faces = [abs(z) + 0.5 * TIRE_WIDTH_M for _, _, z in made.wheel_centers]
    assert faces == pytest.approx([OUTER_FACE_M[car_id]] * 4) and OUTER_FACE_M[car_id] - WIDEST_M[car_id] == pytest.approx(0.015)
    # 屋根は、車の真ん中より、後ろ寄り（鼻先の側が、長い）。前後を取り違えると、ここで分かる。鼻先は、尾より低い。
    roof = [x for x, y, _ in points if y > HEIGHT_M[car_id] - 0.03]
    assert HALF_LENGTH_M - max(roof) > min(roof) + HALF_LENGTH_M
    assert max(y for x, y, _ in points if x == HALF_LENGTH_M) < max(y for x, y, _ in points if x == -HALF_LENGTH_M)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_lamps_and_windows_sit_where_they_should(car_id):
    parts = {part.name: part for part in shape(car_id).body}
    # 尾灯は、後ろの端。前照灯は、鼻先。どちらも、左右の両方にあり、真ん中には無い。
    for name, end in (("tail", -1.0), ("head", 1.0)):
        points = parts[name].vertices
        assert all(end * x >= 1.95 for x, _, _ in points) and {z > 0.0 for _, _, z in points} == {True, False} and min(abs(z) for _, _, z in points) > 0.2
    # 窓は、窓の下の線より上。前後の窓は、前と後ろへ傾いて、上を向く。横の窓は、外を向く。
    assert extent(parts["glass"].vertices, 1) == (0.76, HEIGHT_M[car_id])
    ways = [normal_of(triangle) for triangle in corners_of([parts["glass"]])]
    assert {(x > 0.0) for x, _, z in ways if abs(z) < 1e-9} == {True, False} and {(z > 0.0) for _, _, z in ways if abs(z) > 1e-3} == {True, False}
    # 裾（濃い色）は、車の下の縁をぐるりと囲む。床は、底の高さ。
    assert extent(parts["trim"].vertices, 0) == (-HALF_LENGTH_M, HALF_LENGTH_M)
    assert any(all(y == CLEARANCE_M for _, y, _ in triangle) for triangle in corners_of([parts["dark"]]))


def inside_the_torso(car_id: str, point: tuple) -> bool:
    """点が、胴の中か（上へのばした線が、胴の面を、奇数回横切るか）。"""
    px, py, pz = point
    crossed = 0
    for (ax, ay, az), (bx, by, bz), (cx, cy, cz) in torso(car_id):
        area = (bx - ax) * (cz - az) - (cx - ax) * (bz - az)
        if abs(area) < 1e-12:
            continue
        s = ((px - ax) * (cz - az) - (cx - ax) * (pz - az)) / area
        t = ((bx - ax) * (pz - az) - (px - ax) * (bz - az)) / area
        if s >= 0.0 and t >= 0.0 and s + t <= 1.0 and ay + s * (by - ay) + t * (cy - ay) > py:
            crossed += 1
    return crossed % 2 == 1


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_mirrors_and_the_wing_are_attached_to_the_body(car_id):
    groups = [points_of(triangles) for triangles in pieces(shape(car_id).body)[1:]]
    mirrors = [points for points in groups if extent(points, 0)[0] > 0.0]
    wing = [points for points in groups if extent(points, 0)[1] < 0.0]
    assert len(mirrors) == 2 and len(mirrors) + len(wing) == len(groups)
    # ミラー：内の端の4つの角が、どれも、胴の中（車体から浮かない）。外の端は、窓の下の線より、14 cm外。
    for points in mirrors:
        inner = min(abs(z) for _, _, z in points)
        ends = [point for point in points if abs(point[2]) == inner]
        assert len(ends) == 4 and all(inside_the_torso(car_id, (x, y, z * 0.999)) for x, y, z in ends)
        assert max(abs(z) for _, _, z in points) == pytest.approx(WIDEST_M[car_id] + 0.14) and 0.55 < middle_of(points)[0] < 0.7
    # 羽根：シロガネとアラシだけ。板は、トランクより上で、屋根より下。幅は、車体の幅の9割。
    assert bool(wing) is (car_id in WINGED) is car_entry(car_id)["shape"]["wing"]
    if wing:
        board, *legs = sorted(wing, key=lambda points: -extent(points, 2)[1] + extent(points, 2)[0])
        assert extent(board, 2) == pytest.approx((-0.9 * WIDEST_M[car_id], 0.9 * WIDEST_M[car_id]))
        assert 0.95 < extent(board, 1)[0] < extent(board, 1)[1] < HEIGHT_M[car_id] and extent(board, 0)[0] >= -HALF_LENGTH_M
        for points in legs:  # 支柱：下の端は、胴の中（トランクから浮かない）。上の端は、板の下の面
            low, high = extent(points, 1)
            assert all(inside_the_torso(car_id, (x, y + 1e-6, z)) for x, y, z in points if y == low) and high == pytest.approx(extent(board, 1)[0])
        assert len(legs) == 2


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_wheels_sit_at_the_wheelbase_and_the_track(car_id):
    entry, made = car_entry(car_id), shape(car_id)
    wheelbase, track, weight, radius = entry["body"]["wheelbase_m"], entry["body"]["track_m"], entry["body"]["front_weight"], entry["drivetrain"]["wheel_radius_m"]
    centers = dict(zip(WHEELS, made.wheel_centers))
    assert list(centers) == ["front_left", "front_right", "rear_left", "rear_right"] and made.wheel_radius == radius
    # 前軸と後軸の間は、ホイールベース。原点（車の位置＝重心）から、前軸までは、ホイールベース×(1−前軸の重量配分)。
    assert centers["front_left"][0] - centers["rear_left"][0] == pytest.approx(wheelbase)
    assert centers["front_left"][0] == pytest.approx(wheelbase * (1.0 - weight)) and centers["front_left"][0] > 0.0 > centers["rear_left"][0]
    # 左右の間は、トレッド。右が +Z、左が −Z。高さは、タイヤの半径（地面に付く）。
    assert centers["front_right"][2] - centers["front_left"][2] == pytest.approx(track)
    assert centers["front_left"][2] == pytest.approx(-track / 2.0) and centers["rear_right"][2] == pytest.approx(track / 2.0)
    assert all(center[1] == radius for center in made.wheel_centers)
    # 車輪の形は、中心が原点の、8角の筒。軸は Z。外を向く面は、+Z の側だけ。
    tread, face = made.wheel
    points = {point for part in made.wheel for point in part.vertices}
    assert len(points) == 16 and all(math.hypot(x, y) == pytest.approx(radius) for x, y, _ in points)
    assert extent(points, 1) == pytest.approx((-radius, radius)) and extent(points, 2) == pytest.approx((-TIRE_WIDTH_M / 2.0, TIRE_WIDTH_M / 2.0))
    assert {z for _, _, z in face.vertices} == {TIRE_WIDTH_M / 2.0} and all(normal_of(triangle)[2] > 0.0 for triangle in corners_of([face]))
    assert all(abs(normal_of(triangle)[2]) < 1e-9 for triangle in corners_of([tread]))
    # 絵の中の位置：上（+Y）が、絵の上（縦0）。前（+X）が、絵の右（横1）。
    spots = dict(zip(face.vertices, face.spots, strict=True))
    top, front = max(spots, key=lambda point: point[1]), max(spots, key=lambda point: point[0])
    assert spots[top] == pytest.approx((0.5, 0.0)) and spots[front] == pytest.approx((1.0, 0.5))
    # 車輪は、車体の前後の内に収まる。
    assert all(abs(x) + radius <= HALF_LENGTH_M for x, _, _ in made.wheel_centers)


def test_car_shape_wheel_picture_is_a_square_of_known_dots():
    rows = car_shape.WHEEL_DOTS
    assert len(rows) == 16 and all(len(row) == 16 for row in rows) and {dot for row in rows for dot in row} == set(car_shape.WHEEL_DOT_ROLES)
    assert set(car_shape.WHEEL_DOT_ROLES.values()) <= set(palette.ROLES)
    assert all(row == row[::-1] for row in rows) and rows != rows[::-1]  # 左右は対称。上下は違う（回った角度が、絵で分かる）


def test_car_shape_is_the_same_for_the_same_entry_and_follows_the_sizes():
    assert build_car_shape(car_entry()) == shape()
    entry = car_entry()
    entry["shape"].update(ground_clearance_m=0.1, tire_width_m=0.3, paint="white", wing=True)
    entry["shape"]["sections"][4]["top_y_m"] = 1.5
    entry["drivetrain"].update(wheel_radius_m=0.33)
    other = build_car_shape(entry)
    assert extent(points_of(pieces(other.body)[0]), 1) == (0.1, 1.5) and other.paint == "white" == other.body[0].role
    assert all(center[1] == 0.33 for center in other.wheel_centers) and extent(other.wheel[0].vertices, 2) == pytest.approx((-0.15, 0.15))
    assert other.triangle_count == 270  # 羽根を付けた


def test_car_shape_floor_follows_the_lower_edge_wherever_it_bends():
    # 床は、輪の下の端に合わせる。幅が同じ所は、1枚にまとめる。どこかで幅を変えると、割り方が変わるが、穴は開かない。
    entry = car_entry()
    entry["shape"]["sections"][3]["sill_half_m"] = 0.79
    made = pieces(build_car_shape(entry).body)[0]
    assert len(made) == 144 + 4 and uncovered_edges(made) == []


# --- 寸法の矛盾の検査 ---
def problems_with(car_id: str = "kazane", sections=None, **sizes) -> list:
    """実物の車の shape を書き換えて、検査に通す。sections は {断面の番号: {鍵: 値}}。"""
    entry = car_entry(car_id)
    entry["shape"].update(sizes)
    for index, values in (sections or {}).items():
        entry["shape"]["sections"][index].update(values)
    return shape_problems(entry)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_shape_problems_are_none_for_the_shipped_entries(car_id):
    assert shape_problems(car_entry(car_id)) == []


def test_car_shape_check_finds_sections_out_of_order_or_off_the_ends():
    where = ("shape", "sections")
    assert problems_with(sections={3: {"x_m": -1.3}}) == [((*where, 3, "x_m"), "-1.3 is not ahead of the section behind it (-1.3)")]
    assert problems_with(sections={0: {"x_m": -2.0}}) == [((*where, 0, "x_m"), "-2.0 is not at the tail (-2.1)")]
    assert problems_with(sections={8: {"x_m": 2.2}}) == [((*where, 8, "x_m"), "2.2 is not at the nose (2.1)")]


def test_car_shape_check_finds_faces_that_would_be_inside_out():
    where = ("shape", "sections")
    assert problems_with(ground_clearance_m=0.4) == [(("shape", "sill_y_m"), "0.4 is not above the ground clearance (0.4)")]
    assert problems_with(sections={8: {"belt_y_m": 0.4}}) == [((*where, 8, "belt_y_m"), "0.4 is not above the sill (0.4)")]
    assert problems_with(sections={2: {"top_y_m": 0.76}}) == [((*where, 2, "top_y_m"), "0.76 is not above the belt line (0.76)")]


def test_car_shape_check_finds_a_body_that_buries_the_wheels():
    # 試作の幅（半幅0.86 m）のまま。どの半幅も、車輪の外の面（0.82 m）より小さいこと。
    for key in ("sill_half_m", "belt_half_m", "top_half_m"):
        assert problems_with(sections={4: {key: 0.86}}) == [(("shape", "sections", 4, key), "0.86 buries the wheels (their outer faces are 0.820 m from the centre line)")]
    assert [path for path, _ in problems_with(sections={4: {"belt_half_m": 0.82}})] == [("shape", "sections", 4, "belt_half_m")]  # ちょうど同じ面も、競り合うので、だめ
    assert problems_with(sections={4: {"belt_half_m": 0.819}}) == []
    # 細いタイヤでも、同じ。
    assert len(problems_with(tire_width_m=0.18)) == 2 * 4  # 半幅が0.805の、4つの断面の、腰板と窓の下


def test_car_shape_check_finds_a_height_that_is_not_the_roof():
    assert problems_with(height_m=1.3) == [(("shape", "height_m"), "1.3 is not the height of the highest section (1.24)")]
    assert problems_with(sections={4: {"top_y_m": 1.3}}) == [(("shape", "height_m"), "1.24 is not the height of the highest section (1.3)")]


def test_car_shape_check_counts_the_triangles_of_the_whole_car():
    # 羽根の付く車で、床を1枚にまとめられない断面にすると、270を超える。羽根の無い車は、超えない。
    bent = {3: {"sill_half_m": 0.79}}
    assert problems_with("shirogane", sections=bent) == [(("shape",), "274 triangles (at most 270 for one car)")]
    assert problems_with("kazane", sections=bent) == []


def test_car_shape_problems_come_all_at_once_as_key_paths_and_texts():
    problems = problems_with(sections={0: {"x_m": -2.0, "belt_y_m": 0.3}, 5: {"top_half_m": 0.9}}, height_m=1.0)
    assert [path for path, _ in problems] == [
        ("shape", "sections", 0, "x_m"), ("shape", "sections", 0, "belt_y_m"), ("shape", "sections", 5, "top_half_m"), ("shape", "height_m"),
    ]
    assert all(type(message) is str and message for _, message in problems)


def test_car_shape_paints_are_colour_roles_that_the_lamps_do_not_share():
    assert set(car_shape.PAINTS) <= set(palette.ROLES) and not set(car_shape.PAINTS) & {car_shape.TAIL_ON_ROLE, car_shape.TAIL_OFF_ROLE}
    paints = [car_entry(car_id)["shape"]["paint"] for car_id in CAR_IDS]
    assert paints == ["red", "yellow", "silver", "blue"] and len(set(paints)) == 4  # 車種が、後ろ姿の色で見分けられる
    assert palette.number(car_shape.TAIL_ON_ROLE) in palette.palette_from_entry(loaded().entry("palettes", palette.EVENING)).unshaded


# --- 見た目の値（世界から作る） ---
def world(car_id: str = "kazane", s: float = 1700.0, speed: float = 0.0):
    """アカネ・ショートのメインの直線に、車を、コースの向きで置いた世界。"""
    sim = input_reference.make_sim(start=input_reference.tool_start(car_id=car_id, track_id="akane_short"))
    x, z, heading = sim.track.pose_at(s)
    sim.place_car(x, z, heading, speed)
    if speed:
        sim.step(InputFrame())  # 周回判定が、置き直した所を見る
    return sim


def run(sim, ticks: int, **inputs):
    for _ in range(ticks):
        sim.step(InputFrame(**inputs))
    return sim


def test_car_look_of_a_standing_car_is_at_rest_but_for_the_spin():
    sim = world()
    before = sim.summary()
    look = car_look_of(sim, shape(), 0.1)
    assert type(look) is CarLook and dataclasses.replace(look, spin=0.0) == REST == CarLook(0.0, 0.0, False, 0.0, 0.0) == car_look_of(sim, shape(), 0.0) != look
    assert sim.summary() == before and car_look_of(sim, shape(), 0.1) == look  # 世界は、読むだけ。何度作っても、同じ
    with pytest.raises(dataclasses.FrozenInstanceError):
        look.brake = True
    with pytest.raises(TypeError):  # 前へ動いた距離は、省けない
        car_look_of(sim, shape())


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_look_lights_the_lamps_and_sinks_the_nose_under_braking(car_id):
    made = shape(car_id)
    sim = run(world(car_id, speed=30.0), 40, brake_analog=1.0)
    look = car_look_of(sim, made, 0.0)
    # 制動：ランプが点き、前が沈む（前が高い、が正なので、負）。大きさは、1 g あたり1.5度。
    assert look.brake is True and sim.command.brake > 0.5 and sim.car.axf < -5.0
    assert look.pitch == pytest.approx(math.radians(1.5) * sim.car.axf / GRAVITY) and math.degrees(look.pitch) < -0.8 and look.roll == pytest.approx(0.0, abs=1e-3)
    # 離せば、消える。踏めば、加速で、後ろが沈む。
    look = car_look_of(run(sim, 60, throttle_analog=1.0), made, 0.0)
    assert look.brake is False and look.pitch > 0.0


def test_car_look_lamps_light_from_the_command_beyond_a_small_amount():
    # 点くのは、直近の指令（操作補正の後の値）が、0.05を超えている間。入力そのものではない。
    class Command:
        brake = 0.05

    sim = world()
    sim.command = Command()
    assert car_look_of(sim, shape(), 0.0).brake is False
    Command.brake = 0.051
    assert car_look_of(sim, shape(), 0.0).brake is True


def test_car_look_leans_out_of_the_turn_and_turns_the_front_wheels_into_it():
    for steer, side in ((1.0, 1.0), (-1.0, -1.0)):
        sim = run(world(speed=20.0), 30, steer_analog=steer, throttle_analog=0.3)
        look = car_look_of(sim, shape(), 0.0)
        # 左旋回：舵が正、左右の揺れも正（左が高い＝右が沈む）。右旋回は、逆。
        assert look.steer == sim.car.steer and side * look.steer > 0.02
        # 大きさは、1 g あたり5度（限界の旋回で、5度を超える）。
        assert side * sim.car.ayf > 3.0 and look.roll == pytest.approx(math.radians(5.0) * sim.car.ayf / GRAVITY) and side * math.degrees(look.roll) > 1.5


def test_car_look_sway_stops_at_its_limits():
    sim = world()
    sim.car.axf, sim.car.ayf = -30.0, 30.0
    look = car_look_of(sim, shape(), 0.0)
    assert (math.degrees(look.pitch), math.degrees(look.roll)) == pytest.approx((-2.0, 6.5))
    sim.car.axf, sim.car.ayf = 30.0, -30.0
    look = car_look_of(sim, shape(), 0.0)
    assert (math.degrees(look.pitch), math.degrees(look.roll)) == pytest.approx((2.0, -6.5))


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_car_look_sway_at_the_limits_keeps_the_body_off_the_road(car_id):
    # 中心は、車軸の高さ（cp_app/render.py の body_transform）。
    made = shape(car_id)
    sway, pivot, points = made.sway, made.wheel_radius, points_of(torso(car_id))

    def lowest(pitch: float, roll: float) -> float:
        """揺れた胴の、下の端の高さ（m）。"""
        return min(pivot + (y - pivot) * math.cos(pitch) * math.cos(roll) - abs(x) * math.sin(pitch) - abs(z) * math.sin(roll) for x, y, z in points)

    # 合わせて1.4 g までの、どの向きの加速度でも（4車種の限界は、1.11〜1.19 g）、4 cmの余裕がある。
    for step in range(19):
        ahead, side = 1.4 * math.cos(math.radians(5.0 * step)), 1.4 * math.sin(math.radians(5.0 * step))
        assert 0.04 < lowest(min(sway.pitch_max, sway.pitch_per_g * ahead), min(sway.roll_max, sway.roll_per_g * side)) < CLEARANCE_M, step
    # 前後と左右の上限を重ねても（走りでは、起きない）、平らな路面に届かない。
    assert lowest(sway.pitch_max, sway.roll_max) > 0.0


def test_car_look_spin_follows_the_distance_the_car_moved_forwards_and_reverses_when_backing_up():
    # 走行で積み上げを持つのは、画面の状態（tests/test_flow.py）。ここでは、位置の動きを、車の向きへ写して、足し上げる。
    radius = shape().wheel_radius

    def turned(before: CarLook, after: CarLook) -> float:
        """2つの見た目の間に、前へ回った角度（−π〜π）。"""
        return (after.spin - before.spin + math.pi) % (2.0 * math.pi) - math.pi

    def spins(sim, ticks: int, **inputs) -> list:
        """1 tickごとの (前へ動いた距離, 前へ回った角度)。"""
        rolled, found = 0.0, []
        for _ in range(ticks):
            before, x, z = car_look_of(sim, shape(), rolled), sim.car.x, sim.car.z
            run(sim, 1, **inputs)
            moved = (sim.car.x - x) * math.cos(sim.car.heading) + (sim.car.z - z) * math.sin(sim.car.heading)
            rolled += moved
            after = car_look_of(sim, shape(), rolled)
            assert 0.0 <= after.spin < 2.0 * math.pi and turned(before, after) == pytest.approx(moved / radius, abs=1e-9)
            found.append((moved, turned(before, after)))
        return found

    # 前進：前へ動いた距離 ÷ 半径だけ、正へ。1回転で折り返す（0以上、2π未満）。後退：負へ。
    assert min(turn for _, turn in spins(world(speed=5.0), 40, throttle_analog=0.3)) > 0.2
    assert max(turn for _, turn in spins(run(world(), 90, brake_analog=1.0), 10, brake_analog=1.0)) < -0.05
    # コースと逆を向いて前進しても、前へ回る（進行距離は、減っている）。
    sim = world()
    x, z, heading = sim.track.pose_at(1700.0)
    sim.place_car(x, z, heading + math.pi, 10.0)
    run(sim, 1)
    progress = sim.laps.progress
    assert min(turn for _, turn in spins(sim, 20, throttle_analog=0.3)) > 0.4 and sim.laps.progress < progress - 3.0


# --- 判定用の印（模型の座標） ---
def test_car_shape_marks_sit_on_the_right_and_ahead_of_the_nose_in_model_coordinates():
    right, nose = mark_parts()
    assert [part.name for part in (right, nose)] == ["mark_right", "mark_nose"] == [car_shape.MARK_RIGHT, car_shape.MARK_NOSE]
    assert all(type(part) is MeshPart and len(part.vertices) == 4 and part.triangle_count == 2 for part in (right, nose))
    # 右の印は、+Z へ 1.5 m（模型の座標では、右が +Z）。鼻先の印は、+X へ 3 m。高さは、どちらも 1 m。
    assert middle_of(right.vertices) == pytest.approx((0.0, 1.0, 1.5)) and middle_of(nose.vertices) == pytest.approx((3.0, 1.0, 0.0))
    assert middle_of(right.vertices)[2] > HALF_WIDTH_M and middle_of(nose.vertices)[0] > HALF_LENGTH_M  # 車体の外
    assert car_shape.MARK_CENTERS == {"mark_right": (0.0, 1.0, 1.5), "mark_nose": (3.0, 1.0, 0.0)} and car_shape.MARK_SIZE_M == 0.5
    for part in (right, nose):
        assert extent(part.vertices, 1) == (0.75, 1.25)  # 0.5 m 角
        assert extent(part.vertices, 2)[1] - extent(part.vertices, 2)[0] == pytest.approx(0.5)
        assert extent(part.vertices, 0)[0] == extent(part.vertices, 0)[1]  # 前後の向きに、厚みは無い（X に直角な板）


def test_car_shape_marks_face_the_rear_of_the_car_where_the_camera_is():
    # 模型の座標は、右手系。(b−a)×(c−a) が (−1, 0, 0)＝車の後ろ。Pyxelの3Dへは、反転も、頂点の順の入れ替えも、せずに渡す。
    for triangle in corners_of(mark_parts()):
        assert normal_of(triangle) == pytest.approx((-0.25, 0.0, 0.0))


def test_car_shape_marks_and_pillars_have_four_different_colour_roles():
    roles = [part.role for part in mark_parts()] + list(PILLAR_ROLES.values())
    assert [part.role for part in mark_parts()] == ["yellow", "pink"]
    assert len(set(roles)) == 4 and set(roles) <= set(palette.ROLES)
    assert "black" not in roles  # 何も描かれていない所の色とは、違う色
