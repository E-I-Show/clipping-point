"""景観物（cp_core.scenery）のテスト。形、足元、看板の見え方、置き場所の検査。pyxel は読み込まない。

コースは、実物のアカネ・ショート（clipping_point/data/tracks/akane_short.json）。座標は、ロジックの座標。
絵を貼る所、z の反転、見え隠れは tests/test_render.py。読み込み検査の問題の行の形は tests/test_datadefs.py。
"""
import dataclasses
import functools
import math
from collections import Counter

import pytest

from cp_app import data_files
from cp_core import camera, mesh, palette, scenery, track
from cp_core.scenery import scenery_problems
from cp_ui.canvas import SCREEN_H

SCREEN_FOCAL_PX = camera.focal_px(58.0, SCREEN_H)  # 後方追従のカメラの、焦点距離（画素）
APPROACH_M = (55.0, 40.0, 25.0)  # 看板の、手前の距離（車から、看板まで）


@functools.cache
def loaded():
    return data_files.load({}, None)


def akane_entry() -> dict:
    """実物のアカネ・ショートの項目。引くたびに、新しい辞書。"""
    return loaded().entry("tracks", "akane_short")


@functools.cache
def course():
    return track.build_track(akane_entry())


@functools.cache
def placed() -> tuple:
    """実物の景観物の、(コースの項目の行, 置いたもの) の並び。ゲートの1行には、3つの物（左の柱、右の柱、梁）が当たる。"""
    rows = akane_entry()["scenery"]
    owners = [row for row in rows for _ in range(3 if row["kind"] == scenery.GATE else 1)]
    return tuple(zip(owners, scenery.place(rows, course(), course().mesh_ground_y()), strict=True))


def of_kind(*kinds) -> list:
    return [(row, item) for row, item in placed() if row["kind"] in kinds]


def wall_of(row: dict) -> float:
    """その景観物の側の、壁の位置（中心線からの距離 m）。"""
    return course().side_at(row["s_m"], "L" if row["lateral_m"] > 0.0 else "R")[2]


def wall_top(row: dict) -> float:
    """その景観物の側の、壁の上端の高さ（m）。"""
    side = 1.0 if row["lateral_m"] > 0.0 else -1.0
    return course().height_at(row["s_m"], side * wall_of(row)) + course().mesh_wall_height


def approach_pose(row: dict, before_m: float, lateral: float = 0.0) -> camera.CameraPose:
    """看板の before_m 手前を、コースの向きに走る車の、後方追従のカメラ。"""
    spec = camera.spec_from_entry(loaded().entry("cameras", camera.CHASE))
    return camera.view_pose(spec, camera.car_pose_at(course(), *course().pose_at(row["s_m"] - before_m, lateral)))


def crosses(eye, target, corners) -> bool:
    """目から点 target までの線が、三角形（頂点3つ）に、途中で当たるか。"""
    a, b, c = corners
    ray, side, other = ([q[k] - p[k] for k in range(3)] for p, q in ((eye, target), (a, b), (a, c)))
    px, py, pz = ray[1] * other[2] - ray[2] * other[1], ray[2] * other[0] - ray[0] * other[2], ray[0] * other[1] - ray[1] * other[0]
    det = side[0] * px + side[1] * py + side[2] * pz
    if abs(det) < 1e-12:
        return False
    away = [eye[k] - a[k] for k in range(3)]
    u = (away[0] * px + away[1] * py + away[2] * pz) / det
    qx, qy, qz = away[1] * side[2] - away[2] * side[1], away[2] * side[0] - away[0] * side[2], away[0] * side[1] - away[1] * side[0]
    v = (ray[0] * qx + ray[1] * qy + ray[2] * qz) / det
    t = (other[0] * qx + other[1] * qy + other[2] * qz) / det
    return u >= 0.0 and v >= 0.0 and u + v <= 1.0 and 0.001 < t < 0.999


# --- 実物の置き場所 ---
def test_scenery_of_akane_marks_the_braking_points_the_start_and_the_straights():
    rows = akane_entry()["scenery"]
    assert Counter(row["kind"] for row in rows) == {"sign_100": 2, "sign_50": 4, "gate": 1, "tree": 12}
    # 看板は、コーナーの始まりの、ちょうど 100 m 手前と 50 m 手前。曲がる側と逆の側（コーナーの向きは、曲率の符号で見る）。
    starts = {row["name"]: row["from_s_m"] for row in akane_entry()["corners"]}
    want = {("sign_100", "T1"), ("sign_50", "T1"), ("sign_50", "T4"), ("sign_100", "T6"), ("sign_50", "T6"), ("sign_50", "T7")}
    found = set()
    for row, _ in of_kind(*scenery.SIGNS):
        before = float(row["kind"].removeprefix("sign_"))
        name = next(name for name, start in starts.items() if abs(start - before - row["s_m"]) <= 0.11)
        found.add((row["kind"], name))
        end = next(corner["to_s_m"] for corner in akane_entry()["corners"] if corner["name"] == name)
        middle = course().pose_at(0.5 * (starts[name] + end))
        assert course().query(*middle[:2]).curvature * row["lateral_m"] < 0.0, name
    assert found == want
    # ゲートは、スタートラインの上。
    gate, = (row for row in rows if row["kind"] == scenery.GATE)
    assert (gate["s_m"], gate["lateral_m"]) == (course().line_s, 0.0)
    # 木は、どれも左の壁の外。隣どうしで、壁からの距離と、高さを変える（同じ間隔で並んだ柵に見えない）。
    trees = sorted((row for row, _ in of_kind(scenery.TREE)), key=lambda row: row["s_m"])
    assert all(row["lateral_m"] > 0.0 and 10.0 <= row["size_m"] <= 14.0 for row in trees)
    for one, other in zip(trees, trees[1:]):
        assert one["size_m"] != other["size_m"] and one["lateral_m"] != other["lateral_m"]


def test_scenery_shapes_stay_outside_the_walls_of_every_road():
    # 看板とゲートの、柱と板の頂点も、木の葉の端も、どの道の、壁の内にも入らない（梁だけは、道の上をまたぐ）。
    for row, item in placed():
        for part in item.parts:
            if part.name != scenery.BEAM:
                assert all(course().road_at(x, z) is None for x, _, z in part.vertices), (row, part.name)
        if item.sprite is not None:
            reach = 0.5 * item.sprite.width
            assert all(course().road_at(*course().pose_at(row["s_m"], row["lateral_m"] + side * reach)[:2]) is None for side in (1.0, -1.0)), row


def test_scenery_circles_hold_every_vertex_and_the_tree_board():
    for row, item in placed():
        cx, cz = item.center
        if row["kind"] != scenery.GATE:  # ゲートの物の中心は、下の、ゲートのテスト
            assert (cx, cz) == pytest.approx(course().pose_at(row["s_m"], row["lateral_m"])[:2])
        assert all(math.hypot(x - cx, z - cz) <= item.radius + 1e-9 for part in item.parts for x, _, z in part.vertices)
        if item.sprite is not None:
            assert item.radius >= 0.5 * item.sprite.width


def test_scenery_stays_within_its_share_of_the_triangles():
    counts = Counter()
    for row, item in placed():
        counts[row["kind"].split("_")[0]] += item.triangle_count
    # 看板6枚（板2、支柱2本で4）、ゲート（箱3つ）、木12本（板2）。合わせて130以下。
    assert counts == {"sign": 6 * 6, "gate": 3 * 12, "tree": 12 * 2} and sum(counts.values()) <= 130


def test_scenery_can_be_empty():
    assert scenery.place([], course(), 0.0) == () and scenery_problems({"scenery": []}, course()) == []


def test_scenery_items_cannot_be_changed_and_every_role_is_a_colour():
    _, item = placed()[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        item.radius = 1.0
    for role in (*scenery.PART_ROLES.values(), scenery.SIGN_BACK_ROLE, scenery.SIGN_INK_ROLE):
        assert role in palette.ROLES
    assert all(part.role == scenery.PART_ROLES[part.name] for _, item in placed() for part in item.parts)


# --- 看板 ---
def test_scenery_sign_boards_face_the_oncoming_car_above_the_wall():
    for row, item in of_kind(*scenery.SIGNS):
        board, *posts = item.parts
        assert (board.name, board.picture, len(posts)) == (scenery.BOARD, row["kind"], 2)
        _, _, heading = course().pose_at(row["s_m"])
        # 表は、走ってくる車の側（コースの向きと、逆）。支柱も、同じ向き。
        for part in item.parts:
            for triangle in part.triangles:
                nx, ny, nz = mesh.face_normal(part.vertices, triangle)
                size = math.hypot(nx, nz)
                assert (nx / size, ny, nz / size) == pytest.approx((-math.cos(heading), 0.0, -math.sin(heading)), abs=1e-6)
        # 幅は、高さの1.6倍。下端は、壁の上端より、0.4 m 上。
        heights = sorted({round(y, 6) for _, y, _ in board.vertices})
        (x0, _, z0), (x1, _, z1) = board.vertices[0], board.vertices[1]
        assert heights[1] - heights[0] == pytest.approx(row["size_m"], abs=1e-5) and math.hypot(x1 - x0, z1 - z0) == pytest.approx(1.6 * row["size_m"])
        assert heights[0] == pytest.approx(wall_top(row) + 0.4, abs=1e-5)
        # 支柱は、その場所の、法面か地面から、板の下端まで。
        for post in posts:
            low, high = min(y for _, y, _ in post.vertices), max(y for _, y, _ in post.vertices)
            x = sum(vertex[0] for vertex in post.vertices) / 4.0
            z = sum(vertex[2] for vertex in post.vertices) / 4.0
            found = course().query(x, z)
            assert low == pytest.approx(course().outside_height(found.s, found.lateral, course().mesh_ground_y()), abs=1e-3)
            assert high == pytest.approx(heights[0], abs=1e-5) and high - low > 1.0


def test_scenery_sign_digits_run_from_the_left_of_the_driver():
    # 板の4つの角の、絵の中の位置。走る車から見て、左の角が横0、右の角が横1、上の角が縦0、下の角が縦1（取り違えると、数字が鏡写しか、逆さまになる）。
    for row, item in of_kind(*scenery.SIGNS):
        board = item.parts[0]
        _, _, heading = course().pose_at(row["s_m"])
        middle = [sum(vertex[axis] for vertex in board.vertices) / 4.0 for axis in range(3)]
        for (x, y, z), spot in zip(board.vertices, board.spots, strict=True):
            left = -(x - middle[0]) * math.sin(heading) + (z - middle[2]) * math.cos(heading)  # コースの左向きの成分
            assert spot == (0.0 if left > 0.0 else 1.0, 0.0 if y > middle[1] else 1.0), row


@pytest.mark.parametrize("lateral", [0.0, 3.0, -3.0])
def test_scenery_sign_boards_are_seen_over_the_walls_from_the_chase_camera(lateral):
    # 後方追従の目から、板の4隅への線が、コースのどの面（壁、法面、路面）にも、当たらない。
    chunks = course().mesh_chunks()
    checked = 0
    for row, item in of_kind(*scenery.SIGNS):
        for before in APPROACH_M:
            eye = approach_pose(row, before, lateral).eye
            for corner in item.parts[0].vertices:
                middle, reach = (0.5 * (eye[0] + corner[0]), 0.5 * (eye[2] + corner[2])), 0.5 * math.dist(eye, corner)
                for chunk in chunks:
                    if math.dist(chunk.center, middle) > chunk.radius + reach:
                        continue
                    for part in chunk.far_parts:
                        for triangle in part.triangles:
                            checked += 1
                            assert not crosses(eye, corner, [part.vertices[index] for index in triangle]), (row, before, part.name)
    assert checked > 10000


def test_scenery_signs_seen_from_the_chase_camera_are_not_hidden_by_trees():
    # 目から看板の真ん中への線に、木（幅の円）が、手前でかからない。
    for row, item in of_kind(*scenery.SIGNS):
        half = 0.5 * scenery.SIGN_WIDTH_RATIO * row["size_m"]
        for before in APPROACH_M:
            ex, _, ez = approach_pose(row, before).eye
            dx, dz = item.center[0] - ex, item.center[1] - ez
            distance = math.hypot(dx, dz)
            for _, tree in of_kind(scenery.TREE):
                along = ((tree.center[0] - ex) * dx + (tree.center[1] - ez) * dz) / distance
                aside = abs((tree.center[0] - ex) * dz - (tree.center[1] - ez) * dx) / distance
                assert not 0.0 < along < distance or aside > tree.radius + half, (row, before, tree.center)


def test_scenery_sign_dots_are_wider_than_a_pixel_fifty_metres_away():
    # 50 m手前の車の、後方追従の目から見て、数字の点1つが、縦にも横にも1.2画素より大きい（1画素より小さいと、点が落ちて、読めない）。
    for row, item in of_kind(*scenery.SIGNS):
        rows = scenery.SIGN_DOTS[row["kind"]]
        assert len({len(line) for line in rows}) == 1 and set("".join(rows)) == {"#", "."}
        pose = approach_pose(row, 50.0)
        distance = math.hypot(item.center[0] - pose.eye[0], item.center[1] - pose.eye[2])
        _, _, heading = course().pose_at(row["s_m"])
        facing = abs(math.cos(heading) * (item.center[0] - pose.eye[0]) + math.sin(heading) * (item.center[1] - pose.eye[2])) / distance
        dot_high = row["size_m"] / (len(rows) + 2)
        dot_wide = scenery.SIGN_WIDTH_RATIO * row["size_m"] / (len(rows[0]) + 2)
        assert SCREEN_FOCAL_PX * dot_high / distance > 1.2 and SCREEN_FOCAL_PX * dot_wide * facing / distance > 1.2, row


# --- ゲート ---
def test_scenery_gate_spans_the_road_on_two_pillars_outside_the_walls():
    # 1行から、3つの物。物ごとに、見え隠れが決まる（車を隠す柱だけを、描かないため）。道の上をまたぐのは、梁だけ。
    row, *_ = (row for row, _ in of_kind(scenery.GATE))
    items = [item for _, item in of_kind(scenery.GATE)]
    parts = [part for item in items for part in item.parts]
    assert [part.name for part in parts] == [scenery.PILLAR, scenery.PILLAR, scenery.BEAM] and [len(item.parts) for item in items] == [1, 1, 1]
    assert [item.over_road for item in items] == [False, False, True] and not [item for _, item in placed() if item.over_road and item.kind != scenery.GATE]
    left, right, beam = parts
    road = course().height_at(row["s_m"])
    laterals = [[course().query(x, z).lateral for x, _, z in part.vertices] for part in parts]
    # 柱の円は、柱の真ん中を中心に、柱の太さ（0.6 m角）だけ（1つの大きい円だと、道の上の車が、いつも、円の中に入る）。梁の円の中心は、中心線の上。
    for item, part in zip(items[:2], parts[:2], strict=True):
        assert item.center == pytest.approx([sum(vertex[axis] for vertex in part.vertices) / 8.0 for axis in (0, 2)], abs=1e-6)
        assert item.radius == pytest.approx(0.3 * math.sqrt(2.0))
    assert items[2].center == pytest.approx(course().pose_at(row["s_m"])[:2]) and items[2].radius > 8.0
    # 柱の中心は、左右の壁の 0.5 m 外。足元は、法面か地面。梁の下は、路面から、size_m の高さ。
    for pillar, across, side in ((left, laterals[0], "L"), (right, laterals[1], "R")):
        wall = course().side_at(row["s_m"], side)[2]
        assert abs(sum(across) / 8.0) == pytest.approx(wall + 0.5, abs=1e-3) and min(abs(value) for value in across) > wall
        assert min(y for _, y, _ in pillar.vertices) < road < max(y for _, y, _ in pillar.vertices) == pytest.approx(road + row["size_m"])
    assert min(y for _, y, _ in beam.vertices) == pytest.approx(road + row["size_m"]) and row["size_m"] > 4.0  # 後方追従のカメラ（路面から 2.1 m）より、ずっと上
    assert max(laterals[2]) == pytest.approx(max(laterals[0]), abs=1e-3) and min(laterals[2]) == pytest.approx(min(laterals[1]), abs=1e-3)
    # どの面も、箱の外を向く。
    for part in parts:
        middle = [sum(vertex[axis] for vertex in part.vertices) / 8.0 for axis in range(3)]
        for triangle in part.triangles:
            face = [sum(part.vertices[index][axis] for index in triangle) / 3.0 - middle[axis] for axis in range(3)]
            assert sum(a * b for a, b in zip(face, mesh.face_normal(part.vertices, triangle))) > 0.0


# --- 木 ---
def test_scenery_trees_stand_on_the_ground_and_keep_the_shape_of_the_picture():
    ground_y = course().mesh_ground_y()
    for row, item in of_kind(scenery.TREE):
        sprite = item.sprite
        assert item.parts == () and sprite.picture == scenery.TREE and sprite.height == row["size_m"]
        assert sprite.width == pytest.approx(row["size_m"] * 0.66)
        x, y, z = sprite.position
        assert (x, z) == item.center
        assert y - 0.5 * sprite.height == pytest.approx(course().outside_height(row["s_m"], row["lateral_m"], ground_y))
        assert y - 0.5 * sprite.height < course().height_at(row["s_m"]) + 0.01  # 盛り土の下に立つ（宙に浮かない）


# --- 置き場所の検査 ---
def problems_with(change) -> list:
    entry = akane_entry()
    change(entry["scenery"])
    return scenery_problems(entry, course())


def test_scenery_problems_are_empty_for_the_shipped_course():
    assert scenery_problems(akane_entry(), course()) == []


def test_scenery_problem_when_a_tree_stands_inside_its_own_walls():
    (path, text), = problems_with(lambda rows: rows[7].update(lateral_m=9.0))
    assert path == ("scenery", 7) and "tree at s=1735.0" in text and "inside the walls" in text


def test_scenery_problem_when_a_tree_stands_on_the_road_across():
    # 自分の道の壁の外でも、向かいの道（T5の先）の、壁の内。
    (path, text), = problems_with(lambda rows: rows[7].update(s_m=560.0, lateral_m=-19.25))
    assert path == ("scenery", 7) and "the road at s=67" in text
    assert problems_with(lambda rows: rows[7].update(s_m=560.0, lateral_m=-12.0)) == []  # 2つの道の間


def test_scenery_problem_when_the_end_of_a_sign_board_reaches_over_the_wall():
    # 板の真ん中は壁の外でも、板の端が、壁の内へ出る。
    wall = course().side_at(102.5, "L")[2]
    (path, text), = problems_with(lambda rows: rows[1].update(lateral_m=wall + 1.0))
    assert path == ("scenery", 1) and "sign_50" in text
    assert problems_with(lambda rows: rows[1].update(lateral_m=wall + 2.4)) == []
    assert len(problems_with(lambda rows: rows[1].update(lateral_m=wall + 2.4, size_m=4.0))) == 1  # 大きくすると、また出る


def test_scenery_problem_when_the_distance_is_beyond_the_lap():
    (path, text), = problems_with(lambda rows: rows[0].update(s_m=course().length))
    assert path == ("scenery", 0, "s_m") and "beyond the lap length 1800.0 m" in text


def test_scenery_problem_when_a_gate_is_off_the_centre_or_its_pillar_is_on_another_road():
    (path, text), = problems_with(lambda rows: rows[6].update(lateral_m=0.5))
    assert path == ("scenery", 6, "lateral_m") and "must be 0" in text
    # 柱が、向かいの道の壁の内に立つ所（2つの道の間が狭い所を、広い路肩で作る）。
    entry = akane_entry()
    entry["sides"].append({"side": "R", "from_s_m": 600.0, "to_s_m": 760.0, "kerb_m": 0.0, "grass_m": 20.0, "gravel_m": 0.0})
    entry["scenery"] = [{"kind": "gate", "s_m": 560.0, "lateral_m": 0.0, "size_m": 5.0}]
    (path, text), = scenery_problems(entry, track.Track(entry))
    assert path == ("scenery", 0) and text.startswith("gate at s=560.0 reaches -")


def test_scenery_problems_list_every_wrong_item():
    found = problems_with(lambda rows: (rows[0].update(s_m=5000.0), rows[8].update(lateral_m=0.0), rows[9].update(lateral_m=1.0)))
    assert [path for path, _ in found] == [("scenery", 0, "s_m"), ("scenery", 8), ("scenery", 9)]
