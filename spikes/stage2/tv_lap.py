# 段2 区切り4の前に、固定カメラ12台、ヘリ、構図、背景、見え隠れの式を決めるために使った、続き絵と測り（2026-12-27）。
# 使い方：python3 spikes/stage2/tv_lap.py <絵を置くディレクトリ>（約2分。決めた値は CAMERAS、TV、HELI。結果は out.txt、並べた絵は docs/img/stage2-tv-lap.png）
# いまの場面（cp_app/render.py の Scene）に、見え隠れ（円筒と視野の6面）、背景（拡大しない）、受け持ちの塊を近い版で描くこと、を差し込んで描く。出荷するコードは読むだけ。
import dataclasses
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "clipping_point"))
import pyxel  # noqa: E402

from cp_app import data_files, render  # noqa: E402
from cp_core import camera, car_shape, ideal_line, palette, vehicle  # noqa: E402
from cp_core.camera import CameraPose, car_pose_at  # noqa: E402

OUT = Path(sys.argv[1]).resolve()  # pyxel.init が、作業ディレクトリを変える前に引く
W, H = 320, 240
LOOK = car_shape.CarLook(0.05, 1.0, False, -0.02, 0.05)
# 名、コースに沿った距離、側、壁からの外、壁の下端の路面からの高さ、受け持ちの始まり（終わりは、次のカメラの始まり）
CAMERAS = (
    ("A1", 95.0, "R", 8.0, 4.0, 12.0), ("T1", 218.9, "L", 2.5, 3.5, 151.4), ("T2", 376.7, "R", 2.5, 3.0, 297.8), ("T3", 490.4, "L", 2.5, 3.5, 433.5),
    ("T4", 619.2, "L", 2.5, 7.0, 554.8), ("T5", 719.1, "R", 2.5, 3.5, 669.2), ("BACK", 885.5, "R", 8.0, 3.0, 802.3), ("T6", 1057.0, "L", 2.5, 4.0, 971.2),
    ("T7", 1210.2, "R", 2.5, 3.5, 1133.6), ("T8", 1355.5, "L", 2.5, 6.0, 1282.8), ("T9", 1582.0, "L", 2.5, 3.5, 1468.8), ("MAIN", 1745.0, "R", 2.5, 5.0, 1661.0),
)
TV = {"width": 13.0, "low": 5.0, "high": 45.0, "look": 0.6, "up": 0.14, "far": 400.0}  # up は、車を画面の中央から下げる量（画面の縦に対する割合）
HELI = {"back": 34.0, "height": 28.0, "ahead": 5.0, "fov": 34.0, "far": 300.0}

pyxel.init(W, H, quit_key=pyxel.KEY_NONE, capture_sec=0, headless=True)
DATA = data_files.load({}, None)
scene = render.Scene(pyxel, DATA, "shirogane", "akane_short")
scene.build()
course, LENGTH = scene.track, scene.track.length
ideal = ideal_line.IdealLine(course, DATA.entry("tracks", "akane_short"))
MARK = palette.number("grass_light")  # 車だけを描くときの、下地の色（車に無い色）
state = {"section": None, "cull": True, "triangles": 0}


# --- 見え隠れの式 ---
def planes_of(pose: CameraPose) -> list:
    """視野の6面。(法線, 切片)。内側が正。"""
    ex, ey, ez = pose.eye
    forward = [t - e for t, e in zip(pose.target, pose.eye)]
    size = math.sqrt(sum(v * v for v in forward))
    f = [v / size for v in forward]
    flat = math.hypot(f[0], f[2])
    r = (f[2] / flat, 0.0, -f[0] / flat) if flat > 1e-9 else (0.0, 0.0, -1.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    half = math.tan(math.radians(pose.fov_deg) / 2.0)
    planes = []
    for side, tangent in ((r, half * W / H), (u, half)):
        for sign in (1.0, -1.0):
            normal = [f[k] * tangent + sign * side[k] for k in range(3)]
            size = math.sqrt(sum(v * v for v in normal))
            normal = [v / size for v in normal]
            planes.append((normal, -(normal[0] * ex + normal[1] * ey + normal[2] * ez)))
    along = f[0] * ex + f[1] * ey + f[2] * ez
    return [*planes, (f, -(along + pose.near)), ([-v for v in f], along + pose.far)]


def seen(planes, x: float, z: float, radius: float, low: float, high: float) -> bool:
    """縦の円筒が、どの面についても、少しは内にあるか。"""
    return not state["cull"] or all(
        nx * x + nz * z + math.hypot(nx, nz) * radius + max(ny * low, ny * high) + offset >= 0.0 for (nx, ny, nz), offset in planes
    )


def heights(parts) -> tuple:
    ys = [y for part in parts for _, y, _ in part.vertices]
    return min(ys), max(ys)


chunk_y = [heights([*chunk.parts, *chunk.far_parts]) for chunk, _, _ in scene.chunks]
item_y = [
    heights(item.parts) if item.sprite is None else (item.sprite.position[1] - item.sprite.height / 2.0, item.sprite.position[1] + item.sprite.height / 2.0)
    for item, _ in scene.scenery
]


def in_section(chunk) -> bool:
    if state["section"] is None:
        return False
    first, last = state["section"]
    return chunk.s_start < last and chunk.s_end > first if first < last else chunk.s_end > first or chunk.s_start < last


def show(layers, view, pose, car) -> None:
    planes, track = planes_of(pose), render.TRACK in layers
    scene.ground.visible = render.GROUND in layers
    drawn = scene.stats["ground_triangles"] + scene.car.shape.triangle_count
    for (item, node), (low, high) in zip(scene.scenery, item_y):
        node.visible = track and seen(planes, *item.center, item.radius, low, high)
        drawn += item.triangle_count if node.visible else 0
    for (chunk, near_node, far_node), (low, high) in zip(scene.chunks, chunk_y):
        visible = track and seen(planes, *chunk.center, chunk.radius, low, high)
        near = in_section(chunk) if state["section"] else camera.chunk_near(pose, *chunk.center, chunk.radius, course.mesh_near)
        near_node.visible, far_node.visible = visible and near, visible and not near
        drawn += (chunk.triangle_count if near else chunk.far_triangle_count) if visible else 0
    for node in scene.car.nodes:
        node.visible = render.CAR in layers
    state["triangles"] = drawn


scene.show = show


# --- 位置 ---
def car_at(s: float, lateral=None):
    s %= LENGTH
    x, z, heading = course.pose_at(s, ideal.offset_at(s) if lateral is None else lateral)
    return car_pose_at(course, x, z, heading)


def eye_of(s: float, side: str, out: float, height: float) -> tuple:
    wall, sign = course.side_at(s, side)[2], 1.0 if side == "L" else -1.0
    x, z, _ = course.pose_at(s, sign * (wall + out))
    return x, course.height_at(s, sign * wall) + height, z


def tv_pose(eye: tuple, car) -> CameraPose:
    aim = (car.x, car.y + TV["look"], car.z)
    distance = math.dist(eye, aim)
    fov = max(TV["low"], min(TV["high"], math.degrees(2.0 * math.atan(TV["width"] * 0.75 / 2.0 / distance))))
    lift = TV["up"] * 2.0 * distance * math.tan(math.radians(fov) / 2.0)
    return CameraPose(eye, (aim[0], aim[1] + lift, aim[2]), fov, 1.0, TV["far"])


def heli_pose(car) -> CameraPose:
    along = course.query(car.x, car.z).heading
    fx, fz = math.cos(along), math.sin(along)
    return CameraPose(
        (car.x - HELI["back"] * fx, car.y + HELI["height"], car.z - HELI["back"] * fz), (car.x + HELI["ahead"] * fx, car.y, car.z + HELI["ahead"] * fz),
        HELI["fov"], 5.0, HELI["far"],
    )


# --- 描く、数える ---
shot, other = pyxel.Image(W, H), pyxel.Image(W, H)


def draw(pose, car, layers=None, image=shot, view: str = "chase") -> bytes:
    scene.draw(image, view, pose, car, LOOK, layers)
    return render.read_pixels(image)


def car_seen(pose, car) -> tuple:
    """(車の画素, 何にも隠れていない時に対する割合, 横の真ん中のずれ, 三角形)。"""
    full, triangles = draw(pose, car), state["triangles"]
    bare = draw(pose, car, (render.BACKDROP, render.GROUND, render.TRACK), other)
    xs = [index % W for index in range(W * H) if full[index] != bare[index]]
    kept, render.CLEAR_COL = render.CLEAR_COL, MARK
    whole = W * H - draw(pose, car, (render.CAR,), other).count(MARK)
    render.CLEAR_COL = kept
    return len(xs), len(xs) / whole, abs((min(xs) + max(xs)) / 2.0 - W / 2.0) if xs else W, triangles


def sections():
    """カメラごとの (名, 目, 受け持ちの始まり, 終わり, 長さ)。"""
    for index, (name, s, side, out, height, first) in enumerate(CAMERAS):
        last = CAMERAS[(index + 1) % len(CAMERAS)][5]
        yield name, eye_of(s, side, out, height), first, last, (last - first) % LENGTH


def lap() -> None:
    limits = ideal_line.limits_from_spec(vehicle.spec_from_entry(DATA.entry("cars", "shirogane")))
    speeds = ideal_line.speed_profile(course, ideal, limits).speeds
    for name, eye, first, last, span in sections():
        state["section"] = (first, last)
        rows = []
        for step in range(int(span // 5.0) + 1):
            for lateral in (None, 5.0, -5.0):
                car = car_at(first + 5.0 * step, lateral)
                rows.append((*car_seen(tv_pose(eye, car), car), math.dist(eye, (car.x, car.y, car.z))))
        turns, at, before = [], 0.0, None
        while at < span:  # 理想の速さで、1枚（30分の1秒）ごとに
            car = car_at(first + at)
            heading = tv_pose(eye, car).heading
            turns.append(0.0 if before is None else abs(math.remainder(heading - before, math.tau)) * 30.0)
            before, at = heading, at + speeds[int((first + at) % LENGTH / LENGTH * len(speeds)) % len(speeds)] / 30.0
        print(
            f"{name:5}{span:4.0f} m、{len(turns) / 30.0:.1f} 秒。車の画素 {min(row[0] for row in rows)}〜{max(row[0] for row in rows)}、見える割合の最小 {min(row[1] for row in rows):.2f}、"
            f"中心のずれ {max(row[2] for row in rows):.0f}、三角形 {max(row[3] for row in rows)}、距離 {min(row[4] for row in rows):.0f}〜{max(row[4] for row in rows):.0f} m、"
            f"回る速さの最大 毎秒{math.degrees(max(turns)):.0f}度、道の内 {course.road_at(eye[0], eye[2])}",
        )
    state["section"] = None
    rows = [car_seen(heli_pose(car), car) for step in range(int(LENGTH // 10.0)) for car in (car_at(step * 10.0, lateral) for lateral in (None, 5.0, -5.0))]
    print(f"ヘリ：車の画素 {min(row[0] for row in rows)}〜{max(row[0] for row in rows)}、見える割合の最小 {min(row[1] for row in rows):.2f}、三角形 {max(row[3] for row in rows)}")


def culling() -> None:
    """式で隠した絵と、全部を描いた絵を、画素で比べる。"""
    def compare(name: str, cases) -> None:
        differences, most, count = 0, 0, 0
        for section, pose, car, view in cases:
            state["section"], state["cull"] = section, True
            one, count = draw(pose, car, view=view), count + 1
            most, state["cull"] = max(most, state["triangles"]), False
            differences += draw(pose, car, view=view) != one
        state["cull"] = True
        print(f"見え隠れ {name}：{count} 枚のうち、違う絵 {differences}。三角形の最大 {most}")

    compare("TV", (((first, last), tv_pose(eye, car), car, "chase") for _, eye, first, last, span in sections() for car in (car_at(first + 5.0 * k) for k in range(int(span // 5.0) + 1))))
    compare("ヘリ", ((None, heli_pose(car), car, "chase") for car in (car_at(5.0 * k) for k in range(int(LENGTH // 5.0)))))
    for view in ("chase", "bumper"):
        compare(view, (
            (None, scene.pose(view, car), car, view) for k in range(int(LENGTH // 10.0)) for turn in range(8)
            for car in (car_pose_at(course, *course.pose_at(10.0 * k)[:2], course.pose_at(10.0 * k)[2] + turn * math.pi / 4.0),)
        ))


def sheet(path: Path) -> None:
    """カメラごとに2枚と、ヘリ6枚。横6枚。"""
    poses = [((first, last), tv_pose(eye, car), car) for _, eye, first, last, span in sections() for car in (car_at(first + span * part) for part in (0.05, 0.62))]
    poses += [(None, heli_pose(car), car) for car in map(car_at, (100.0, 230.0, 600.0, 900.0, 1350.0, 1600.0))]
    big = pyxel.Image(6 * (W + 4), -(-len(poses) // 6) * (H + 4))
    for index, (section, pose, car) in enumerate(poses):
        state["section"] = section
        draw(pose, car)
        big.blt(index % 6 * (W + 4), index // 6 * (H + 4), shot, 0, 0, W, H)
    big.save(str(path), 1)


if __name__ == "__main__":
    lap()
    culling()
    sheet(OUT / "stage2-tv-lap.png")
