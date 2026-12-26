# 段2の設計で使った、TVカメラ、ヘリ、半透明の車の試し描き（2026-12-26）。
# 使い方：python3 spikes/stage2/tv_proto.py <絵を置くディレクトリ>
# いまの場面（cp_app/render.py の Scene）に、カメラの位置と向き、背景の拡大だけを差し込んで描く。見え隠れの式は、いまのまま（後方追従の値）。
# 出荷するコードを読むだけ。区切り3で、Scene.draw() がカメラを受け取る形になった後は、差し込みを外す。並べた絵は docs/img/stage2-tv-proto.png。
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "clipping_point"))
import pyxel  # noqa: E402

from cp_app import data_files, render  # noqa: E402
from cp_core import camera, car_shape, palette  # noqa: E402
from cp_core.camera import CameraPose, car_pose_at  # noqa: E402

W, H = 320, 240
OUT = Path(sys.argv[1])
pyxel.init(W, H, quit_key=pyxel.KEY_NONE, capture_sec=0, headless=True)
scene = render.Scene(pyxel, data_files.load({}, None), "shirogane", "akane_short")
scene.build(clock=time.perf_counter)
course, chosen, own_pose = scene.track, {"pose": None}, scene.pose
scene.pose = lambda view, car: chosen["pose"] or own_pose(view, car)
base_focal = camera.focal_px(scene.views["chase"].spec.fov_deg, H)


def scaled_backdrop(target, backdrop, pose) -> None:
    """背景の絵を、焦点距離の比で拡大して写す。画面に入る列だけを写す（折り返しをまたぐときは、2回に分ける）。"""
    scale, horizon, rows, period = camera.focal_px(pose.fov_deg, H) / base_focal, camera.horizon_row(pose, H), scene.palette.backdrop_rows, backdrop.width
    target.cls(palette.FAR_GROUND)
    if horizon - rows * scale > 0:
        target.rect(0, 0, W, horizon - rows * scale + 1, palette.SKY[0])
    if horizon <= 0:
        return
    middle = W / 2 / scale - pose.heading / math.tau * period  # 画面の真ん中に来る、絵の列
    left = math.floor(middle - W / 2 / scale) - 2
    rest = math.ceil(W / scale) + 4
    while rest > 0:
        column = left % period
        width = min(rest, period - column)
        center_x, center_y = W / 2 + (left + width / 2 - middle) * scale, horizon - rows * scale / 2
        target.blt(center_x - width / 2, center_y - rows / 2, backdrop, column, 0, width, rows, scale=scale)
        left, rest = left + width, rest - width


scene._blit_backdrop = scaled_backdrop


def car_at(s: float, lateral: float = 0.0, turn: float = 0.0):
    x, z, heading = course.pose_at(s, lateral)
    return car_pose_at(course, x, z, heading + turn)


def fixed_eye(s: float, side: str, height: float, out: float = 2.5) -> tuple:
    """固定カメラの目。側 side の壁から外へ out m、その側の壁の下端の路面から height m。"""
    wall, sign = course.side_at(s, side)[2], 1.0 if side == "L" else -1.0
    x, z, _ = course.pose_at(s, sign * (wall + out))
    return x, course.height_at(s, sign * wall) + height, z


def tv_pose(eye: tuple, car) -> CameraPose:
    """車の所で、幅16 m が横いっぱいに入る画角。"""
    aim = (car.x, car.y + 0.6, car.z)
    return CameraPose(eye, aim, max(6.0, min(46.0, math.degrees(2.0 * math.atan(16.0 * 0.75 / 2.0 / math.dist(eye, aim))))), 1.0, 700.0)


def shoot(name: str, pose, car) -> None:
    chosen["pose"], picture, started = pose, pyxel.Image(W, H), time.perf_counter()
    scene.draw(picture, "chase", car, car_shape.CarLook(0.05, 1.0, False, -0.02, 0.05))
    spent = (time.perf_counter() - started) * 1000.0
    picture.save(str(OUT / f"tv_{name}.png"), 2)
    print(f"{name}：画角 {pose.fov_deg if pose else 0.0:.1f}、{spent:.2f} ms、三角形 {scene.stats['triangles_drawn']}、塊 {scene.stats['chunks_drawn']}")


straight, first = fixed_eye(1740.0, "R", 4.0), fixed_eye(219.0, "L", 5.0)
for index, place in enumerate((1640.0, 1700.0, 1735.0, 1775.0)):
    shoot(f"main{index}", tv_pose(straight, car_at(place)), car_at(place))
for index, place in enumerate((120.0, 190.0, 230.0)):
    shoot(f"t1_{index}", tv_pose(first, car_at(place, 0.0, 0.1)), car_at(place, 0.0, 0.1))
car = car_at(600.0)
along = course.query(car.x, car.z).heading
shoot("heli", CameraPose((car.x - 18.0 * math.cos(along), car.y + 45.0, car.z - 18.0 * math.sin(along)), (car.x, car.y, car.z), 35.0, 5.0, 300.0), car)
ghost = scene._build_car("kazane")
scene.root.add_child(ghost.root)
ghost.root.transform, ghost.root.opacity = render.car_transform(pyxel.cube, car_at(312.0, 2.0)), 0.5
ghost.root.visible, ghost.shadow.visible = True, False
shoot("ghost", None, car_at(300.0))
