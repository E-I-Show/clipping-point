"""3Dの場面（cp_app.render）のテスト。Pyxelは使わない。

Pyxel（のモジュール）は、Scene の引数で受ける。ここでは、偽の Pyxel（3Dの口 cube つき）を渡す。偽のノードは、根の draw で、見えている
ノードを、名で決めた色の矩形で塗るだけ。形が、画面のどこに写るか（左右、欠け、深度）は、ここでは見えない。実物のPyxelで描いて数える
のは、道具 run、tour、web-smoke（判定は tools/scene_reference.py）と、selftest-break の、3Dの絵を壊す件。
ここで見ること：
  座標の変換（z の反転と、頂点の順の入れ替えは、to_cube() の1か所だけ。模型の座標の形は、通さない）
  パレットを当てる所、色見本の絵、背景の絵
  場面のノードの組み方（影が最初、車輪は、車の根の下。判定用の柱と印は、頼まれたときだけ）
  描く口（背景 → カメラと車 → 見えない塊を隠す → 根の draw を1回）と、描くもの（layers）
  車の見た目（車の色見本の絵、尾灯、舵と回転、車体の揺れ、影。符号は、点を動かした先で見る）
  判定用の実描画（4枚の順、数え方、判定の後に、柱と印を隠して、コースと車を戻す。例外でも戻す）
  画素を数える計算
  アプリと巡回の口の配線の、守りのテスト（ソースを読む。pyxel は読み込まない）
"""
import ast
import dataclasses
import inspect
import math
import zlib

import pytest

import fingerprint
import input_reference
import scripted
from _common import load_budgets
from conftest import ROOT
from cp_app import render
from cp_core import camera, car_shape, mesh, palette, scenery
from cp_core.camera import BUMPER, CHASE
from cp_core.car_shape import REST, CarLook
from cp_ui.canvas import SCREEN_H, SCREEN_W
from driver import Driver
from test_screens import APP_PY, app_method, is_attribute_of, is_self_attribute, self_attribute_values

APP_DIR = ROOT / "clipping_point" / "cp_app"
RENDER_PY = APP_DIR / "render.py"
TOUR_PY = APP_DIR / "tour.py"
DATA = input_reference.load_data()
CAR_ID, TRACK_ID = input_reference.CAR_ID, input_reference.TRACK_ID
PILLAR_COLS = {name: palette.number(role) for name, role in camera.PILLAR_ROLES.items()}
MARK_COLS = {name: palette.number(role) for name, role in car_shape.MARK_ROLES.items()}
# 偽のノードが、名で塗る矩形 (x, y, w, h, 色)。塊は、近い版も遠い版も、どれも同じ所（重なる）。地面は、背景の、地平線より下と同じ色なので、塗らない。
PAINT = {
    "chunk": (0, 130, SCREEN_W, 80, palette.ASPHALT_MID),
    "chunk_far": (0, 130, SCREEN_W, 80, palette.ASPHALT_MID),
    "shadow": (140, 170, 40, 25, palette.TRUNK),  # 影は、車体と車輪の下にも、広がっている（色は、ほかの物と違う色。実物は、市松の黒）
    "body": (140, 150, 40, 30, palette.RED),
    "wheel": (150, 185, 4, 4, palette.TIRE),
}
TRACK_PX, CAR_PX = SCREEN_W * 80, 40 * 30 + 40 * 15  # 塊と、車（車体と、その下の影。車輪4つは、影の中の、同じ所に重なる）の画素の数
LOOP_TRIANGLES, LOOP_FAR_TRIANGLES = 5188, 1766  # 仮の周回路の、全部の塊の三角形の数。近い版と、遠い版（内訳は tests/test_track.py）
PROBE_PX = 5 * 20  # 柱と印の1つの、画素の数
PROBE_X = {"pillar_left": 100, "pillar_right": 200, "mark_right": 210, "mark_nose": 157}  # 偽のノードが、柱と印を塗る x（幅5）


class FakeImage:
    """pyxel.Image の代わり。1画素1バイトの絵。呼ばれた描画関数を、calls に残す。"""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.data = bytearray(width * height)
        self.calls = []

    def cls(self, col) -> None:
        self.calls.append(("cls", col))
        self.data[:] = bytes([col]) * len(self.data)

    def rect(self, x, y, w, h, col) -> None:
        self.calls.append(("rect", x, y, w, h, col))
        left, right = max(x, 0), min(x + w, self.width)
        for row in range(max(y, 0), min(y + h, self.height)):
            if left < right:
                self.data[row * self.width + left:row * self.width + right] = bytes([col]) * (right - left)

    def blt(self, x, y, img, u, v, w, h) -> None:
        self.calls.append(("blt", x, y, img, u, v, w, h))
        for row in range(h):
            target_y = y + row
            if not 0 <= target_y < self.height:
                continue
            for column in range(max(0, -x), min(w, self.width - x)):
                self.data[target_y * self.width + x + column] = img.data[(v + row) * img.width + u + column]

    def pget(self, x, y) -> int:
        return self.data[y * self.width + x]

    def data_ptr(self):
        return self.data


class FakeVec3(tuple):
    def __new__(cls, x=0.0, y=0.0, z=0.0):
        return super().__new__(cls, (x, y, z))


class FakeMat4:
    """行列の代わり。掛けた変換を、順に覚えるだけ。"""

    def __init__(self, steps=()) -> None:
        self.steps = tuple(steps)

    def __eq__(self, other) -> bool:
        return isinstance(other, FakeMat4) and self.steps == other.steps

    @staticmethod
    def from_translation(vec):
        return FakeMat4([("translate", tuple(vec))])

    @staticmethod
    def look_at(eye, target):
        return FakeMat4([("look_at", tuple(eye), tuple(target))])

    def rotate_y(self, deg):
        return FakeMat4([*self.steps, ("rotate_y", deg)])

    def rotate_z(self, deg):
        return FakeMat4([*self.steps, ("rotate_z", deg)])

    def rotate_x(self, deg):
        return FakeMat4([*self.steps, ("rotate_x", deg)])

    def translate(self, vec):
        return FakeMat4([*self.steps, ("translate", tuple(vec))])

    def moved(self, point: tuple) -> tuple:
        """模型の点 (x, y, z) を、掛けた変換で動かした点。行列は、点に近い側（後から掛けた変換）から効く。回す向きは、右手系
        （rotate_z の正は +x を +y へ、rotate_x の正は +y を +z へ、rotate_y の正は +z を +x へ。Pyxelの3Dと同じ向き。実物の絵で確かめた）。"""
        x, y, z = point
        for name, value in reversed(self.steps):
            if name == "translate":
                x, y, z = x + value[0], y + value[1], z + value[2]
                continue
            ca, sa = math.cos(math.radians(value)), math.sin(math.radians(value))
            if name == "rotate_x":
                y, z = y * ca - z * sa, y * sa + z * ca
            elif name == "rotate_y":
                z, x = z * ca - x * sa, z * sa + x * ca
            else:
                x, y = x * ca - y * sa, x * sa + y * ca
        return x, y, z


FakeMat4.IDENTITY = FakeMat4()


class FakePrimitive:
    MODE_TRIANGLES = 2
    CULL_NONE, CULL_BACK, CULL_FRONT = 0, 1, 2

    def __init__(self, mode, positions, indices, normals=(), uvs=(), cull=1) -> None:
        self.mode, self.positions, self.indices, self.uvs, self.cull = mode, list(positions), list(indices), list(uvs), cull
        self.normals_computed = False

    def compute_normals(self) -> None:
        self.normals_computed = True

    def points(self) -> list:
        return [tuple(self.positions[index:index + 3]) for index in range(0, len(self.positions), 3)]

    def triangles(self) -> list:
        return [tuple(self.indices[index:index + 3]) for index in range(0, len(self.indices), 3)]

    def cols(self) -> list:
        """UV が指す、色見本の絵の色の番号。頂点の順に、重ねずに並べる。"""
        found = []
        for index in range(0, len(self.uvs), 2):
            u, v = self.uvs[index], self.uvs[index + 1]
            col = int(u * render.SWATCH_IMAGE_PX) // render.SWATCH_PX + int(v * render.SWATCH_IMAGE_PX) // render.SWATCH_PX * render.SWATCH_COLUMNS
            if col not in found:
                found.append(col)
        return found

    def col(self) -> int:
        """UV が指す、色の番号（1色だけの形）。"""
        (only,) = self.cols()
        return only


class FakeMesh:
    def __init__(self, primitives, transforms, parents, names, col_img) -> None:
        self.primitives, self.transforms, self.parents, self.names, self.col_img = primitives, transforms, parents, names, col_img


class FakeCamera:
    def __init__(self) -> None:
        self.transform, self.fov, self.near, self.far, self.clear_color = FakeMat4.IDENTITY, 60.0, 0.1, 1000.0, 0


class FakeShading:
    LEVEL_COUNT = 8

    def __init__(self, colors) -> None:
        self.colors = list(colors)
        self.rows = {}  # 手で直した (色, 段) → (色, 色)

    def __setitem__(self, key, value) -> None:
        col, level = key
        if not (0 <= col < len(self.colors) and 0 <= level < self.LEVEL_COUNT):
            raise IndexError(key)
        self.rows[key] = value


class FakeNode:
    """ノードの代わり。根の draw で、見えているノード（親が隠れていれば、子も隠れる）を、順に塗る。"""

    def __init__(self) -> None:
        self.children, self.visible, self.transform = [], True, FakeMat4.IDENTITY
        self.camera = self.shading = self.mesh = None
        self.name = ""
        self.draws = []  # 根の draw の呼び出し (x, y, w, h, 描き先, 塗ったノードの名の並び)
        self.states = []  # on_draw の中で呼ばれた描画の状態と、形

    @staticmethod
    def from_mesh(mesh_value):
        # 実物が返すのは、動かない変換の包み。Mesh へ渡した変換は、包みの中のノードに入る（実物で確かめた）。ここでは、包みだけにする。
        node = FakeNode()
        node.mesh, node.name = mesh_value, mesh_value.names[0]
        return node

    def add_child(self, node) -> None:
        self.children.append(node)

    def on_draw(self) -> None:
        pass

    def shaded(self, on) -> None:
        self.states.append(("shaded", on))

    def decal(self, distance=None) -> None:
        self.states.append(("decal", distance))

    def dither(self, alpha) -> None:
        self.states.append(("dither", alpha))

    def elli(self, mat, w, h, col) -> None:
        self.states.append(("elli", mat, w, h, col))

    def prim(self, mat, primitive, col_img) -> None:
        self.states.append(("prim", mat, primitive, col_img))

    def sprite(self, pos, img, uvs, w, h, colkey=None) -> None:
        self.states.append(("sprite", tuple(pos), img, uvs, w, h, colkey))

    def walk(self):
        """見えているノードを、深さ優先で並べる。"""
        if not self.visible:
            return
        yield self
        for child in self.children:
            yield from child.walk()

    def draw(self, x, y, w, h, target) -> None:
        painted = []
        for node in self.walk():
            if node.name in PAINT:
                target.rect(*PAINT[node.name])
                painted.append(node.name)
            node.states = []
            node.on_draw()
            if node.name in scenery.KINDS:  # 景観物は、名を残すだけ（色は、塗らない）
                painted.append(node.name)
                continue
            for state in node.states:
                if state[0] != "prim":
                    continue
                for col in state[2].cols():  # 柱と印。色ごとに、決めた x に、幅5、高さ20の矩形を塗る
                    name = next(name for name, number in {**PILLAR_COLS, **MARK_COLS}.items() if number == col)
                    target.rect(PROBE_X[name], 100, 5, 20, col)
                    painted.append(name)
        self.draws.append((x, y, w, h, target, tuple(painted)))


class FakeCube:
    Vec3, Mat4, Primitive, Mesh, Node, Camera, Shading = FakeVec3, FakeMat4, FakePrimitive, FakeMesh, FakeNode, FakeCamera, FakeShading


class FakePyxel:
    """pyxel のモジュールの代わり。3Dの口（cube）と、画像と、パレットだけを持つ。"""

    cube = FakeCube

    def __init__(self) -> None:
        self.colors = list(range(16))  # 始めたばかりの、16色
        self.images = []

    def Image(self, width, height):  # noqa: N802 - pyxel.Image と同じ名
        image = FakeImage(width, height)
        self.images.append(image)
        return image


def built(probes: bool = False, track_id: str = TRACK_ID) -> tuple:
    """組んだ場面と、渡した偽の Pyxel。"""
    pyxel = FakePyxel()
    scene = render.Scene(pyxel, DATA, CAR_ID, track_id)
    scene.build(probes=probes)
    return scene, pyxel


def level(x: float, z: float, heading: float) -> camera.CarPose:
    """高さ0の、傾いていない路面の上の、車の姿勢。"""
    return camera.CarPose(x, 0.0, z, heading, 0.0, 0.0)


def start_pose(scene) -> camera.CarPose:
    """スタート位置の、車の姿勢。"""
    return camera.car_pose_at(scene.track, *scene.track.start_pose())


def draw_from(scene, target, view: str, car, look, layers=None) -> None:
    """その視点の、いつものカメラの位置と向きで描く（場面の側の口 Scene.pose() で作る。アプリは、映すものから渡す）。"""
    scene.draw(target, view, scene.pose(view, car), car, look, layers)


def judge_from(scene, shown: bytes, rects, view: str, car, look) -> dict:
    """同じく、判定用の実描画。"""
    return scene.judge(shown, rects, view, scene.pose(view, car), car, look)


def show(scene, view: str, car) -> camera.CameraPose:
    """その視点で、ふだん描くものだけを見せる（描かない）。返すのは、カメラの位置と向き。"""
    pose = scene.pose(view, car)
    scene.show(render.VIEW_LAYERS[view], view, pose, car)
    return pose


# --- 座標の変換 ---
def test_render_to_cube_flips_z_and_swaps_the_order_of_the_vertices():
    points, triangles = render.to_cube(((1.0, 2.0, 3.0), (4.0, 5.0, -6.0), (0.0, 0.0, 0.0)), ((0, 1, 2), (2, 1, 0)))
    assert points == ((1.0, 2.0, -3.0), (4.0, 5.0, 6.0), (0.0, 0.0, 0.0))
    assert triangles == ((0, 2, 1), (2, 0, 1))
    # 点だけでも通せる（車の位置、カメラの目と注視点）。
    assert render.to_cube(((10.0, 0.0, 78.0),)) == (((10.0, 0.0, -78.0),), ())


def test_render_to_cube_keeps_the_face_pointing_outwards():
    # 上を向く三角形（ロジックの座標で、(b−a)×(c−a) が +y）は、z を反転して、頂点の順を入れ替えると、Pyxelの3Dの座標でも、上を向く。
    vertices, triangles = ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)), ((0, 1, 2),)
    assert mesh.face_normal(vertices, triangles[0])[1] > 0
    flipped, swapped = render.to_cube(vertices, triangles)
    assert mesh.face_normal(flipped, swapped[0])[1] > 0
    # 反転だけ、入れ替えだけでは、裏返る（裏の面を捨てる設定で、描かれなくなる）。
    assert mesh.face_normal(flipped, triangles[0])[1] < 0 and mesh.face_normal(vertices, swapped[0])[1] < 0


def unary_minus_on_z(tree) -> list:
    """ソースの中の、z の符号を反転している所（−z、−何か.z、−何か_z）の行番号。"""
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            operand = node.operand
            name = operand.id if isinstance(operand, ast.Name) else operand.attr if isinstance(operand, ast.Attribute) else ""
            if name == "z" or name.endswith("_z"):
                lines.append(node.lineno)
    return lines


def test_render_z_is_flipped_in_one_function_only():
    # 守りのテスト。z の反転を書くのは、cp_app/render.py の to_cube() の1か所だけ。ほかに書くと、打ち消し合って、鏡写しの絵が通る。
    tree = ast.parse(RENDER_PY.read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    inside = unary_minus_on_z(functions["to_cube"])
    assert len(inside) == 1 and unary_minus_on_z(tree) == inside
    # Pyxelに触れる層（cp_app）の、ほかのモジュールと、2Dの画面の層（cp_ui）には、無い。3Dの口（cube）に触れるのも、render.py だけ。
    # 車の姿勢、カメラ、柱を作る cp_core/camera.py にも、無い（姿勢は、ロジックの座標のまま渡す）。
    others = sorted(path for directory in (APP_DIR, ROOT / "clipping_point" / "cp_ui") for path in directory.glob("*.py") if path != RENDER_PY)
    assert len(others) >= 10
    for path in [*others, ROOT / "clipping_point" / "cp_core" / "camera.py"]:
        source = path.read_text(encoding="utf-8")
        other = ast.parse(source)
        assert unary_minus_on_z(other) == [], path.name
        touches_cube = [node for node in ast.walk(other) if isinstance(node, ast.Attribute) and node.attr in ("cube", "Vec3", "Mat4")]
        assert touches_cube == [], path.name


def test_render_module_does_not_import_pyxel():
    # pyxel は、頭で読み込まない（引数で受ける）。テストのプロセスに pyxel が入ると、道具 test が、全体を落とす。
    tree = ast.parse(RENDER_PY.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported == {"zlib", "dataclasses", "itertools", "math", "cp_core", "cp_ui"}


# --- 形を、Pyxelの3Dの物にする ---
def test_render_logic_parts_go_through_the_flip_and_model_parts_do_not():
    part = mesh.MeshPart("probe", "yellow", ((0.0, 0.0, 1.0), (1.0, 0.0, 2.0), (0.0, 1.0, 3.0)), ((0, 1, 2),))
    logic = render.logic_primitive(FakeCube, [part])
    assert logic.points() == [(0.0, 0.0, -1.0), (1.0, 0.0, -2.0), (0.0, 1.0, -3.0)] and logic.triangles() == [(0, 2, 1)]
    model = render.model_primitive(FakeCube, [part])
    assert model.points() == [(0.0, 0.0, 1.0), (1.0, 0.0, 2.0), (0.0, 1.0, 3.0)] and model.triangles() == [(0, 1, 2)]
    for primitive in (logic, model):
        # 裏の面は、捨てる。法線は、作っておく。UV は、頂点ごとに、その部品の色の矩形の中心。
        assert primitive.mode == FakePrimitive.MODE_TRIANGLES and primitive.cull == FakePrimitive.CULL_BACK and primitive.normals_computed
        assert primitive.uvs == list(render.swatch_uv(palette.YELLOW)) * 3 and primitive.col() == palette.YELLOW


def test_render_parts_are_merged_into_one_primitive_with_shifted_indices():
    first = mesh.MeshPart("a", "red", ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), ((0, 1, 2),))
    second = mesh.MeshPart("b", "blue", ((0.0, 0.0, 5.0), (1.0, 0.0, 5.0), (0.0, 1.0, 5.0), (1.0, 1.0, 5.0)), ((0, 1, 2), (1, 3, 2)))
    primitive = render.model_primitive(FakeCube, [first, second])
    assert len(primitive.points()) == 7 and primitive.triangles() == [(0, 1, 2), (3, 4, 5), (4, 6, 5)]
    assert primitive.uvs[:2] == list(render.swatch_uv(palette.RED)) and primitive.uvs[6:8] == list(render.swatch_uv(palette.BLUE))
    assert len(primitive.uvs) == 2 * 7


def test_render_unknown_color_role_is_an_error():
    with pytest.raises(KeyError):
        render.model_primitive(FakeCube, [mesh.MeshPart("a", "no_such_role", ((0.0, 0.0, 0.0),), ())])


# --- 色見本の絵 ---
def test_render_swatches_hold_every_color_and_the_uv_points_into_its_rectangle():
    pyxel = FakePyxel()
    image = render.make_swatches(pyxel)
    assert (image.width, image.height) == (256, 256) == (render.SWATCH_IMAGE_PX, render.SWATCH_IMAGE_PX)
    for col in range(palette.COLOR_COUNT):
        u, v = render.swatch_uv(col)
        assert 0.0 < u < 1.0 and 0.0 < v < 1.0  # UV は、0〜1に切り詰められる（繰り返せない）
        x, y = int(u * image.width), int(v * image.height)
        # 矩形の中心を指す。隣の色まで、8画素より多く離れている（最近傍の読みで、隣の色を拾わない）。
        assert {image.pget(x + dx, y + dy) for dx in (-8, 0, 8) for dy in (-8, 0, 8)} == {col}
    assert len({render.swatch_uv(col) for col in range(palette.COLOR_COUNT)}) == palette.COLOR_COUNT


def test_render_pictures_sit_apart_in_the_lower_half_of_the_swatches():
    # 景観物の絵（看板の数字と、木）は、色の矩形の下の、空き（下半分）に、離して置く。
    image = render.make_swatches(FakePyxel())
    assert set(render.PICTURES) == {*scenery.SIGNS, scenery.TREE}
    taken = set()
    for name, (x, y, w, h) in render.PICTURES.items():
        assert y >= image.height // 2 and x >= 0 and x + w <= image.width and y + h <= image.height, name
        cells = {(column, row) for column in range(x - 1, x + w + 1) for row in range(y - 1, y + h + 1)}  # まわりの1画素も入れる
        assert not cells & taken, name
        taken |= cells
        # UV は、いちばん外の画素の中心まで。4隅を読んでも、絵の外の色を拾わない。
        corners = render.picture_uv(name, render.SPRITE_SPOTS)
        assert [(int(u * image.width), int(v * image.height)) for u, v in corners] == [(x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1)]
    # 看板は、点の表のとおり（まわりに、1マスの余白）。
    back, ink = palette.number(scenery.SIGN_BACK_ROLE), palette.number(scenery.SIGN_INK_ROLE)
    for kind, rows in scenery.SIGN_DOTS.items():
        x, y, w, h = render.PICTURES[kind]
        size = render.SIGN_DOT_PX
        framed = ["." * (len(rows[0]) + 2), *(f".{row}." for row in rows), "." * (len(rows[0]) + 2)]
        assert (w, h) == (len(framed[0]) * size, len(framed) * size)
        for down in range(h):
            for across in range(w):
                assert image.pget(x + across, y + down) == (ink if framed[down // size][across // size] == "#" else back), (kind, across, down)
    # 木は、幹と、枝葉の2色。まわりは、番号0（描くときに、抜く色）で、いちばん下の行（足元）は、幹。縦横の比は、板と同じ。
    x, y, w, h = render.PICTURES[scenery.TREE]
    tree = [[image.pget(x + across, y + down) for across in range(w)] for down in range(h)]
    assert {col for row in tree for col in row} == {palette.BLACK, palette.TRUNK, palette.LEAF_DARK, palette.GRASS_MID}
    assert set(tree[-1]) == {palette.BLACK, palette.TRUNK} and tree[0][0] == tree[0][-1] == palette.BLACK
    assert w / h == pytest.approx(scenery.TREE_WIDTH_RATIO, abs=0.01)


# --- パレット ---
def test_render_apply_palette_replaces_the_colors_rebuilds_the_shading_and_keeps_the_lamps_bright():
    pyxel = FakePyxel()
    colors = palette.palette_from_entry(DATA.entry("palettes", palette.EVENING))
    shading = render.apply_palette(pyxel, colors)
    assert pyxel.colors == list(colors.colors) and len(pyxel.colors) == 32
    assert shading.colors == list(colors.colors)  # 陰影の表は、差し替えた後のパレットから作る
    # 陰影で暗くしない色（灯火）は、全部の段で、元の色。ほかの行には、触れない。
    assert set(shading.rows) == {(col, level) for col in colors.unshaded for level in range(FakeShading.LEVEL_COUNT)}
    assert all(shading.rows[(col, level)] == (col, col) for col, level in shading.rows)
    assert colors.unshaded == (palette.CREAM, palette.BRAKE_LAMP)


# --- 背景 ---
def test_render_backdrop_holds_the_sky_bands_from_the_top_and_two_ridges_at_the_horizon():
    pyxel = FakePyxel()
    period = camera.backdrop_period_px(58.0, SCREEN_H)
    colors = palette.palette_from_entry(DATA.entry("palettes", palette.EVENING))
    image = render.make_backdrop(pyxel, period, colors)
    assert (image.width, image.height) == (period, colors.backdrop_rows) == (1360, 96)
    # 絵の全部の画素の要約値。寸法をパレットの項目へ出す前（render.py の定数だったとき）の絵と、同じ。
    assert zlib.crc32(bytes(image.data)) == 1471044135
    for x in (0, period // 3, period - 1):
        column = [image.pget(x, y) for y in range(image.height)]
        sky = [col for col in column if col in palette.SKY]
        # 空は、上（天頂の側）から下へ、役割の順。山並みは、空の下。遠い尾根（明るい方）が、近い尾根より上まである。
        assert sky == sorted(sky, key=palette.SKY.index) and column[0] == palette.SKY[0]
        assert column[-1] == palette.MOUNTAIN_DARK and set(column) <= {*palette.SKY, *palette.MOUNTAINS}
        assert column.index(palette.MOUNTAIN_LIGHT) < column.index(palette.MOUNTAIN_DARK)
        assert set(column[column.index(palette.MOUNTAIN_LIGHT):]) <= set(palette.MOUNTAINS)
    assert {image.pget(x, 0) for x in range(period)} == {palette.SKY[0]}  # いちばん上の行は、空だけ（この上を、同じ色で埋める）


def test_render_ridges_close_up_after_one_turn_and_stay_below_the_picture():
    colors = palette.palette_from_entry(DATA.entry("palettes", palette.EVENING))
    for ridge in colors.ridges:
        heights = render.ridge_heights(1360, ridge)
        assert len(heights) == 1360 and 1 <= min(heights) and max(heights) < colors.backdrop_rows
        assert abs(heights[0] - heights[-1]) <= 1  # 継ぎ目が、つながる（1周で、元の高さへ戻る）
        assert max(heights) - min(heights) >= 5  # 平らでない
    far, near = (render.ridge_heights(1360, ridge) for ridge in colors.ridges)
    assert all(a > b for a, b in zip(far, near))  # 遠い尾根は、いつも、近い尾根より高い（隠れない）


# --- 地面 ---
@pytest.mark.parametrize("tile_m", [100.0, 60.0])
def test_render_ground_is_one_part_that_faces_up_below_the_road_and_reaches_past_the_far_plane(tile_m):
    track = input_reference.make_sim().track
    assert track.mesh_ground_tile == 100.0  # 場面が渡す値
    chunks = track.mesh_chunks()
    ground = render.ground_part(chunks, 300.0, -0.25, tile_m)
    assert ground.name == render.GROUND_NAME and ground.role == palette.ROLES[palette.FAR_GROUND]
    assert {vertex[1] for vertex in ground.vertices} == {-0.25}  # 高さは、渡した値
    assert all(mesh.face_normal(ground.vertices, triangle)[1] > 0 for triangle in ground.triangles)  # ロジックの座標で、上を向く
    xs, zs = [vertex[0] for vertex in ground.vertices], [vertex[2] for vertex in ground.vertices]
    for chunk in chunks:  # どの塊からも、奥の切り取り面より先まで、地面がある
        assert min(xs) <= chunk.center[0] - chunk.radius - 300.0 and max(xs) >= chunk.center[0] + chunk.radius + 300.0
        assert min(zs) <= chunk.center[1] - chunk.radius - 300.0 and max(zs) >= chunk.center[1] + chunk.radius + 300.0
    # 四角は、渡した大きさより、大きくない（割り過ぎてもいない）。三角形は、四角の2倍。
    columns = len({round(x, 6) for x in xs}) - 1
    rows = len({round(z, 6) for z in zs}) - 1
    assert 0.8 * tile_m < (max(xs) - min(xs)) / columns <= tile_m and 0.8 * tile_m < (max(zs) - min(zs)) / rows <= tile_m
    assert ground.triangle_count == 2 * columns * rows


# --- 場面を組む ---
def test_render_scene_builds_nothing_until_build_is_called():
    pyxel = FakePyxel()
    scene = render.Scene(pyxel, DATA, CAR_ID, TRACK_ID)
    assert scene.built is False and scene.probes is False and pyxel.images == [] and pyxel.colors == list(range(16))
    scene.build()
    assert scene.built is True
    with pytest.raises(RuntimeError):
        scene.build()


def test_render_scene_has_the_ground_the_chunks_and_the_car_under_one_root():
    scene, pyxel = built()
    assert pyxel.colors == list(scene.palette.colors)  # パレットは、組むときに当たる
    root = scene.root
    # 根が、陰影の表と、カメラを持つ。カメラは、描き先を消さない（先に写した背景が、残る）。
    assert root.shading is scene.shading and root.camera is scene.camera and scene.camera.clear_color is None
    chunks = scene.track.mesh_chunks()
    # 塊ごとに、近い版と遠い版の、2つのノード。
    # 地面は、コースの後（先に描くと、コースに隠れる分まで塗るので、遅い）。車の根（影も）は、地面の後（影は、もう描いてある面を塗り替える）。
    assert [node.name for node in root.children] == ["chunk", "chunk_far"] * len(chunks) + ["ground", ""]
    assert root.children[-2] is scene.ground and root.children[-1] is scene.car.root
    assert [node for _, *nodes in scene.chunks for node in nodes] == root.children[:-2] and [chunk for chunk, _, _ in scene.chunks] == list(chunks)
    # 車の根の下に、影、車体、車輪4つ。影は、最初の子（車体と車輪の前に描く。後に描くと、車輪と裾に、影の網目が付く）。
    # 車輪は、車体の子にしない。1つの形を、4輪で共有する。
    assert [node.name for node in scene.car.root.children] == ["shadow", "body", "wheel", "wheel", "wheel", "wheel"] and list(scene.car.nodes) == scene.car.root.children
    shadow, body, *wheels = scene.car.root.children
    assert shadow is scene.car.shadow and body is scene.car.body and wheels == [node for node, _, _ in scene.car.wheels]
    assert shadow.children == body.children == [] and len({id(wheel.mesh.primitives[0]) for wheel in wheels}) == 1
    assert scene.car.shape == car_shape.build_car_shape(DATA.entry("cars", CAR_ID))
    # Mesh へ渡す変換は、どれも、動かない変換（動かすのは、from_mesh() が返したノードだけ。両方に書くと、二重に掛かる）。
    meshed = [*root.children[:-1], body, *wheels]
    assert all(node.mesh.transforms == [FakeMat4.IDENTITY] for node in meshed)
    # コースと地面は、共用の色見本の絵。車は、車の色見本の絵。
    assert {id(node.mesh.col_img) for node in root.children[:-1]} == {id(scene.swatches)}
    assert {id(node.mesh.col_img) for node in [body, *wheels]} == {id(scene.car.skin)} and scene.car.skin is not scene.swatches
    assert scene.stats == {
        "chunks": 12, "track_triangles": LOOP_TRIANGLES, "far_triangles": LOOP_FAR_TRIANGLES, "scenery": 0, "scenery_triangles": 0,
        "ground_triangles": triangles_of(scene.ground), "car_triangles": 248,
    }
    assert sum(triangles_of(node) for node in scene.car.nodes) == 248 == scene.car.shape.triangle_count
    # 地面の板の高さは、コースの表が決めた値。
    assert {y for _, y, _ in scene.ground.mesh.primitives[0].points()} == {scene.track.mesh_ground_y()} == {-0.05}


def test_render_course_and_ground_are_flipped_and_the_car_model_is_not():
    scene, _ = built()
    chunk, near_node, far_node = scene.chunks[0]
    for node, part in ((near_node, chunk.parts[0]), (far_node, chunk.far_parts[0])):  # 近い版と、遠い版の、頭の部品
        primitive = node.mesh.primitives[0]
        count = len(part.vertices)
        assert primitive.points()[:count] == [(x, y, -z) for x, y, z in part.vertices]  # ロジックの座標の形は、z を反転
        assert primitive.triangles()[:len(part.triangles)] == [(a, c, b) for a, b, c in part.triangles]  # 頂点の順も、入れ替える
        assert any(z != 0.0 for _, _, z in part.vertices)
    for which, count in ((1, LOOP_TRIANGLES), (2, LOOP_FAR_TRIANGLES)):
        assert sum(len(primitive.triangles()) for nodes in scene.chunks for primitive in nodes[which].mesh.primitives) == count
    ground = scene.ground.mesh.primitives[0]
    assert all(mesh.face_normal(ground.points(), triangle)[1] > 0 for triangle in ground.triangles())  # 反転の後も、上を向く
    # 模型の座標の形（車体と車輪）は、そのまま。
    for node, parts in ((scene.car.body, scene.car.shape.body), (scene.car.wheels[0][0], scene.car.shape.wheel)):
        (primitive,) = node.mesh.primitives
        assert primitive.points() == [vertex for part in parts for vertex in part.vertices]
        assert primitive.triangles()[:parts[0].triangle_count] == list(parts[0].triangles)


def test_render_plain_start_builds_no_probes_and_no_extra_picture():
    # ふつうの起動（検証の口が無い）。柱も、印も、判定用の絵も、作らない。
    scene, pyxel = built(probes=False)
    assert scene.probes is False and scene.car.marks is None and not hasattr(scene, "pillars") and not hasattr(scene, "scratch")
    assert pyxel.images == [scene.swatches, scene.views[CHASE].backdrop, scene.views[BUMPER].backdrop, scene.car.skin]
    assert len(scene.car.root.children) == 6 and len(scene.root.children) == 1 + 2 * 12 + 1
    car = start_pose(scene)
    with pytest.raises(RuntimeError):
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST, (render.PROBES,))
    with pytest.raises(RuntimeError):
        judge_from(scene, bytes(SCREEN_W * SCREEN_H), (), CHASE, car, REST)


def test_render_probes_are_built_hidden_when_asked_for():
    scene, pyxel = built(probes=True)
    assert scene.probes is True and pyxel.images == [scene.swatches, scene.views[CHASE].backdrop, scene.views[BUMPER].backdrop, scene.scratch, scene.car.skin]
    assert (scene.scratch.width, scene.scratch.height) == (SCREEN_W, SCREEN_H)
    # 印は、車の根の下（模型の座標）。柱は、根の下（ロジックの座標）。どちらも、隠してある。車の根は、いちばん後ろ（後から作る車も、同じ並びになる）。
    assert scene.car.root.children[-1] is scene.car.marks and scene.root.children[-2:] == [scene.pillars, scene.car.root]
    assert scene.car.marks.visible is False and scene.pillars.visible is False
    marks = scene.car.marks.primitives[0]
    assert marks.points() == [vertex for part in car_shape.mark_parts() for vertex in part.vertices]  # そのまま（反転しない）
    assert marks.triangles() == [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7)]


# --- 視点（後方追従と、バンパー） ---
def test_render_views_hold_the_camera_the_layers_and_a_backdrop_of_their_own():
    # 場面の側の、視点の表。バンパーでは、車（影も）を描かない。背景の絵は、画角が違うので、1周の幅が違う。
    scene, _ = built()
    assert tuple(render.VIEW_LAYERS) == tuple(scene.views) == camera.VIEWS
    assert render.VIEW_LAYERS == {"chase": ("backdrop", "ground", "track", "car"), "bumper": ("backdrop", "ground", "track")}
    for name, view in scene.views.items():
        assert view.spec == camera.spec_from_entry(DATA.entry("cameras", name)) and view.layers == render.VIEW_LAYERS[name]
        assert view.backdrop.width == camera.backdrop_period_px(view.spec.fov_deg, SCREEN_H) and view.backdrop.height == scene.palette.backdrop_rows
    assert [scene.views[name].backdrop.width for name in (CHASE, BUMPER)] == [1360, 1255]
    car = level(60.0, 0.0, 0.3)
    assert [scene.pose(name, car) for name in (CHASE, BUMPER)] == [camera.view_pose(scene.views[name].spec, car) for name in (CHASE, BUMPER)]


@pytest.mark.parametrize("name", ["", "chasse", None])
def test_render_unknown_view_is_an_error_and_there_is_no_default(name):
    # 知らない視点を、黙って後方追従にしない。描く口も、判定も、視点の名を省けない。
    scene, _ = built(probes=True)
    car = start_pose(scene)
    eye_pose = scene.pose(CHASE, car)
    with pytest.raises(KeyError):
        scene.pose(name, car)
    with pytest.raises(KeyError):
        scene.draw(FakeImage(SCREEN_W, SCREEN_H), name, eye_pose, car, REST)
    with pytest.raises(KeyError):
        scene.judge(bytes(SCREEN_W * SCREEN_H), (), name, eye_pose, car, REST)
    for function in (render.Scene.draw, render.Scene.judge, render.Scene.show, render.Scene.pose):
        assert inspect.signature(function).parameters["view"].default is inspect.Parameter.empty
    for function in (render.Scene.draw, render.Scene.judge):  # カメラの位置と向きも、省けない（黙って、車の後ろから描かない）
        assert inspect.signature(function).parameters["eye_pose"].default is inspect.Parameter.empty


def test_render_draws_and_judges_from_the_camera_it_is_given_and_not_from_the_name():
    # カメラは、受けた位置と向きに置く（名からは、作らない）。名で引くのは、描くものの並びと背景だけ。判定の後に見え方を戻す所も、受けた値で決める。
    scene, _ = built(probes=True)
    car = start_pose(scene)
    x, z, _ = scene.track.pose_at(600.0)  # 車から離れた所の、上から見下ろすカメラ
    eye_pose = camera.CameraPose((x, 12.0, z), (x + 30.0, 0.0, z + 4.0), 40.0, 0.5, 200.0)
    target = FakeImage(SCREEN_W, SCREEN_H)
    scene.draw(target, CHASE, eye_pose, car, REST)
    want = FakeMat4.look_at((x, 12.0, -z), (x + 30.0, 0.0, -(z + 4.0)))
    assert scene.camera.transform == want and (scene.camera.fov, scene.camera.near, scene.camera.far) == (40.0, 0.5, 200.0)
    assert [call[1] for call in target.calls if call[0] == "blt"][1] == camera.backdrop_shift_px(eye_pose.heading, 1360)
    seen = visible_state(scene)
    draw_from(scene, target, CHASE, car, REST)
    assert visible_state(scene) != seen  # いつものカメラからは、別の塊が見える
    scene.judge(bytes(SCREEN_W * SCREEN_H), (), CHASE, eye_pose, car, REST)
    assert scene.camera.transform == want and visible_state(scene) == seen


def test_render_bumper_view_draws_everything_but_the_car():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    target = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, target, BUMPER, car, REST)
    assert painted(scene) == {"chunk", "chunk_far"} and scene.ground.visible is True and not any(node.visible for node in scene.car.nodes)
    # カメラは、バンパーの項目の値。
    (ex, ey, ez), (tx, ty, tz) = scene.pose(BUMPER, car).eye, scene.pose(BUMPER, car).target
    assert scene.camera.transform == FakeMat4.look_at((ex, ey, -ez), (tx, ty, -tz)) and ex > car.x + 1.5
    assert (scene.camera.fov, scene.camera.near, scene.camera.far) == (62.0, 0.15, 300.0)
    # 車の三角形は、数えない。後方追従へ戻せば、車も描く（前の視点を、覚えない）。
    nodes = [scene.ground, *(node for _, *nodes in scene.chunks for node in nodes)]
    assert scene.stats["triangles_drawn"] == sum(triangles_of(node) for node in nodes if node.visible)
    draw_from(scene, target, CHASE, car, REST)
    assert painted(scene) == {"chunk", "chunk_far", "shadow", "body", "wheel"}


def test_render_judge_reports_the_view_and_draws_no_car_in_the_bumper_view():
    scene, _ = built(probes=True)
    car, picture = start_pose(scene), FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, picture, BUMPER, car, REST)
    result = judge_from(scene, bytes(picture.data), (), BUMPER, car, REST)
    assert (result["view"], result["track"], result["car"], result["ink_outside"]) == ("bumper", TRACK_PX, 0, 0)
    assert [set(draw[5]) for draw in scene.root.draws[-4:]] == [
        set(), {"chunk", "chunk_far"}, {"chunk", "chunk_far"}, {"pillar_left", "pillar_right", "mark_right", "mark_nose"},
    ]
    # 判定の後は、その視点で、ふだん描くものだけが、見える状態。
    assert not any(node.visible for node in (scene.car.marks, scene.pillars, *scene.car.nodes)) and scene.ground.visible is True
    # 後方追従で描いた絵を、バンパーとして判定すると、車の画素の分だけ、違う（描くのと、判定の、視点の食い違い）。
    draw_from(scene, picture, CHASE, car, REST)
    assert judge_from(scene, bytes(picture.data), (), BUMPER, car, REST)["ink_outside"] >= CAR_PX


# --- 描く口 ---
@pytest.mark.parametrize("view, horizon, top", [(CHASE, 99, 3), (BUMPER, 119, 23)])
def test_render_draw_blits_the_backdrop_then_calls_the_root_draw_once(view, horizon, top):
    scene, _ = built()
    car = start_pose(scene)
    target = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, target, view, car, REST)
    # 背景：遠い地面の色で消し、背景の絵より上を、空のいちばん上の色で埋め、その視点の背景の絵を、横に2枚並べて写す。
    pose, backdrop = scene.pose(view, car), scene.views[view].backdrop
    rows, period = scene.palette.backdrop_rows, backdrop.width
    shift = camera.backdrop_shift_px(pose.heading, period)
    assert (camera.horizon_row(pose, SCREEN_H), horizon - rows) == (horizon, top)
    assert target.calls[:4] == [
        ("cls", palette.FAR_GROUND), ("rect", 0, 0, SCREEN_W, top, palette.SKY[0]),
        ("blt", shift - period, top, backdrop, 0, 0, period, rows),
        ("blt", shift, top, backdrop, 0, 0, period, rows),
    ]
    # 3Dは、根の draw を1回（深度の記録は、呼び出しごとに消える）。画面の全体へ、同じ描き先へ。
    assert len(scene.root.draws) == 1
    assert scene.root.draws[0][:5] == (0, 0, SCREEN_W, SCREEN_H, target)
    assert all(node.draws == [] for node in [scene.ground, scene.car.root, *scene.car.root.children, *[node for _, *nodes in scene.chunks for node in nodes]])
    # 空は、地平線より上。地面は、下。
    assert target.pget(0, 0) == palette.SKY[0] and target.pget(0, horizon - 1) in (*palette.SKY, *palette.MOUNTAINS)
    assert target.pget(0, horizon) == palette.FAR_GROUND and target.pget(0, horizon + 1) == palette.FAR_GROUND


@pytest.mark.parametrize("view, heading, shift", [(CHASE, 0.5, 108), (CHASE, 1.5, 324), (CHASE, -1.0, 1143), (BUMPER, 1.5, 299), (BUMPER, -1.0, 1055)])
def test_render_draw_shifts_the_backdrop_by_the_heading_of_the_camera(view, heading, shift):
    # 背景をずらす量は、カメラの向き（rad）から。向きが増える（左へ回る）と、絵は、右へ流れる。写す x を、数で固定する
    # （向き0のスタート位置では、単位の取り違え（度を渡す）も、符号の逆も、ずらす量が0のままで、分からない）。
    # 向きは、ずらす量が、画素の境目から離れる値（108.2、324.7、1143.5。バンパーは 299.6、1055.3）。1周の幅は、視点の画角で決まる。
    scene, _ = built()
    period = {CHASE: 1360, BUMPER: 1255}[view]
    target = FakeImage(SCREEN_W, SCREEN_H)
    car = level(10.0, 5.0, heading)
    draw_from(scene, target, view, car, REST)
    assert [(call[1], call[3], call[6]) for call in target.calls if call[0] == "blt"] == [
        (shift - period, scene.views[view].backdrop, period), (shift, scene.views[view].backdrop, period),
    ]


@pytest.mark.parametrize("car", [level(60.0, 0.0, 0.0), level(245.0, 78.0, 2.37), camera.CarPose(-57.2, 4.5, 80.1, -2.578, 0.05, -0.03)])
def test_render_draw_places_the_camera_and_the_car_through_the_flip(car):
    scene, _ = built()
    pose = scene.pose(CHASE, car)
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    # カメラの目と注視点は、z を反転して渡す。画角、手前、奥は、カメラの値のまま。
    (ex, ey, ez), (tx, ty, tz) = pose.eye, pose.target
    assert scene.camera.transform == FakeMat4.look_at((ex, ey, -ez), (tx, ty, -tz))
    assert (scene.camera.fov, scene.camera.near, scene.camera.far) == (58.0, 0.3, 300.0)
    # 車の姿勢は、位置（路面の高さつき。z を反転）へ移してから、向き、前後の傾き、左右の傾きの順に回す（度。符号は、どれも、そのまま）。
    want = FakeMat4.from_translation((car.x, car.y, -car.z)).rotate_y(math.degrees(car.heading)).rotate_z(math.degrees(car.pitch)).rotate_x(math.degrees(car.roll))
    assert scene.car.root.transform == want
    # 影の変換は、動かさない（車の根の変換の下にあり、路面の傾きに、車と一緒に傾く。車体の揺れは、掛からない）。
    assert scene.car.shadow.transform == FakeMat4.IDENTITY


@pytest.mark.parametrize("s, lateral, turn", [(1550.0, -3.0, 0.0), (1550.0, 0.0, 2.2), (1550.0, 0.0, -math.pi / 2.0), (1260.0, 0.0, 0.0), (1260.0, 2.0, math.pi)])
def test_render_the_car_stands_flat_on_the_sloping_road(s, lateral, turn):
    # 傾きの符号。車の根の変換で動かした、車輪の外の4点と、鼻先の先が、その真下の路面の高さに載る（バンク2度のT9と、下り約1.4%の、T8の手前）。
    # 前後か左右の符号を逆にすると、0.06〜0.2 m 浮くか、沈む。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    x, z, heading = scene.track.pose_at(s, lateral)
    car = camera.car_pose_at(scene.track, x, z, heading + turn)
    transform = render.car_transform(FakeCube, car)
    assert abs(car.pitch) + abs(car.roll) > 0.012 and car.y != 0.0
    for along, right in ((2.5, 0.0), (-2.5, 0.0), (1.4, 2.0), (1.4, -2.0), (-1.4, 2.0), (-1.4, -2.0)):  # 模型の座標（鼻先が +X、右が +Z）
        px, py, pz = transform.moved((along, 0.0, right))
        found = scene.track.query(px, -pz)  # ロジックの座標へ戻して、照会する
        assert py == pytest.approx(found.height, abs=0.01), (along, right)
        # 右の点は、車の右にある（ロジックの座標で、向き h の右は (sin h, −cos h)）。
        assert (px - car.x) * math.sin(car.heading) - (-pz - car.z) * math.cos(car.heading) == pytest.approx(right, abs=0.01)


def triangles_of(node) -> int:
    """ノードの形の、三角形の数（偽の形から数える）。そのつど描くノード（看板と木）は、持っている形と、カメラを向く板（1枚で2つ）から。
    影は、0（Pyxelが、描くときに作る）。"""
    primitives = node.mesh.primitives if node.mesh is not None else getattr(node, "primitives", ())
    return sum(len(primitive.triangles()) for primitive in primitives) + 2 * len(getattr(node, "sprites", ()))


def test_render_draw_hides_the_chunks_the_camera_cannot_see():
    scene, _ = built()
    for car in (level(60.0, 0.0, 0.0), level(245.0, 78.0, 2.37), level(66.4, 91.2, math.pi)):
        pose = scene.pose(CHASE, car)
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
        want = [camera.chunk_visible(pose, *chunk.center, chunk.radius, SCREEN_W / SCREEN_H) for chunk, _, _ in scene.chunks]
        assert [near.visible or far.visible for _, near, far in scene.chunks] == want
        assert not [chunk for chunk, near, far in scene.chunks if near.visible and far.visible]  # 2つの版を、重ねて描かない
        assert 0 < sum(want) < len(want) and scene.stats["chunks_drawn"] == sum(want)
        # 描いた三角形の数は、見えているノードの形から数えた数と、同じ。
        nodes = [node for _, *nodes in scene.chunks for node in nodes]
        assert scene.stats["triangles_drawn"] == sum(triangles_of(node) for node in [scene.ground, *nodes, *scene.car.nodes] if node.visible)
    # スタート位置では、後ろの塊が、隠れる。
    most = scene.stats["triangles_max"]
    car = start_pose(scene)
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    assert 0 < scene.stats["chunks_drawn"] < len(scene.chunks)
    # いちばん多く描いた数は、減らない（道具 run が、その回の全部の実描画について見る）。
    assert scene.stats["triangles_max"] == max(most, scene.stats["triangles_drawn"])
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST, (render.BACKDROP,))
    assert scene.stats["triangles_drawn"] == 0 < scene.stats["triangles_max"]


def test_render_near_chunks_are_drawn_in_the_near_version_and_the_others_in_the_far_version():
    # どちらの版で描くかは、目から塊の円の端までの距離（コースの mesh の near_m）だけで決まる。近い塊が近い版、残りが遠い版。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    assert scene.track.mesh_near == 40.0
    near_seen = far_seen = 0
    for k in range(18):
        car = camera.car_pose_at(scene.track, *scene.track.pose_at(100.0 * k))
        pose = show(scene, CHASE, car)
        for chunk, near, far in scene.chunks:
            if near.visible or far.visible:
                gap = math.hypot(chunk.center[0] - pose.eye[0], chunk.center[1] - pose.eye[2]) - chunk.radius
                assert (near.visible, far.visible) == (gap < 40.0, gap >= 40.0), (k, chunk.s_start)
                near_seen, far_seen = near_seen + near.visible, far_seen + far.visible
        assert scene.stats["chunks_near"] == sum(near.visible for _, near, _ in scene.chunks) >= 1  # 車のいる塊は、いつも近い版
    assert near_seen > 18 and far_seen > 50


def test_render_triangles_stay_under_the_line_all_the_way_round_the_course_of_the_app():
    # アプリが走るコースの1周（10 mごと）× 向き8通り × 4車種 × 2つの視点で、描く三角形の数（見える塊、景観物、地面、車）が、線の内。線は、いちばん多い所に
    # 合わせてある（余り過ぎていれば、線が、メッシュの細かさを見張っていない）。スピンして、内側を向いた向きも入れる（左右の外を隠すと、向きで大きく変わる）。
    # 見えるものは、車種に頼らない（カメラは、車の位置と向きだけで決まる。車を隠す景観物も、半幅が4台で同じ）ので、いちばん三角形の多い車を足せば、
    # 4車種の最大になる。バンパーは、画角が広いが、車の三角形が無い。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    cars = {ident: car_shape.build_car_shape(DATA.entry("cars", ident)).triangle_count for ident in DATA.ids("cars")}
    assert len(cars) == 4 and max(cars.values()) == 270 and scene.stats["car_triangles"] == cars[CAR_ID]
    assert {DATA.entry("cars", ident)["body"]["half_width_m"] for ident in cars} == {scene.car.half_width}
    drawn = {}
    for k in range(round(scene.track.length / 10.0)):
        x, z, heading = scene.track.pose_at(10.0 * k)
        for turn in range(8):
            for view in camera.VIEWS:
                show(scene, view, camera.car_pose_at(scene.track, x, z, heading + turn * math.pi / 4.0))
                drawn[(view, 10 * k, 45 * turn)] = scene.stats["triangles_drawn"]
    line = load_budgets()["scene_triangles_max"]
    assert len(drawn) == 180 * 8 * 2 and max(drawn.values()) == scene.stats["triangles_max"]
    drawn = {place: count + (max(cars.values()) - cars[CAR_ID] if place[0] == CHASE else 0) for place, count in drawn.items()}
    assert all(max(count for (view, _, _), count in drawn.items() if view == name) > 0.8 * line for name in camera.VIEWS)  # どちらの視点も、見ている
    most = max(drawn.values())
    assert 0.9 * line < most <= line <= 5500, (most, [place for place, count in drawn.items() if count == most])
    # 見えない塊を隠さないか、いつも近い版で描くと、線を超える。
    assert scene.stats["far_triangles"] + scene.stats["ground_triangles"] + scene.stats["car_triangles"] > line


def painted(scene) -> set:
    """直近の根の draw で、塗られたノードの名。"""
    return set(scene.root.draws[-1][5])


# --- 景観物 ---
def test_render_scenery_nodes_sit_under_the_root_and_go_through_the_flip():
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    items = scenery.place(DATA.entry("tracks", input_reference.APP_TRACK_ID)["scenery"], scene.track, scene.track.mesh_ground_y())
    assert [item for item, _ in scene.scenery] == list(items) and scene.stats["scenery"] == len(items) == 21
    assert [node for _, node in scene.scenery] == scene.root.children[-2 - len(items):-2] and scene.root.children[-2:] == [scene.ground, scene.car.root]  # 地面は、その後
    assert [node.name for _, node in scene.scenery] == [item.kind for item in items]
    for item, node in scene.scenery:
        node.on_draw()
        if item.kind == scenery.GATE:  # ふつうの形（陰影は、付けたまま）
            assert node.states == [] and node.mesh.col_img is scene.swatches
            (primitive,) = node.mesh.primitives
        elif item.kind == scenery.TREE:  # カメラを向く板。陰影を切り、番号0を抜いて描く
            assert node.mesh is None and node.primitives == []
            x, y, z = item.sprite.position
            assert abs(z) > 0.5  # z の反転が、位置に出る
            assert node.states == [
                ("shaded", False),
                ("sprite", (x, y, -z), scene.swatches, render.picture_uv("tree", ((0, 0), (1, 0), (0, 1), (1, 1))), item.sprite.width, item.sprite.height, 0),
            ]
            continue
        else:  # 看板。陰影を切って描く
            assert node.mesh is None and node.sprites == [] and node.states[0] == ("shaded", False)
            (_, (_, _, primitive, picture)) = node.states
            assert picture is scene.swatches
        assert primitive.points() == [(x, y, -z) for part in item.parts for x, y, z in part.vertices]
        assert len(primitive.triangles()) == item.triangle_count == triangles_of(node)


def test_render_signs_read_the_right_way_round_for_the_driver():
    # 看板の板を、走ってくる車の側から見て、左上から右へ、上から下へ、点の表と同じ並びに見えること。板の UV で、色見本の絵を読む（鏡写しと、天地の逆を拾う）。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    ink = palette.number(scenery.SIGN_INK_ROLE)
    rows = [row for row in DATA.entry("tracks", input_reference.APP_TRACK_ID)["scenery"] if row["kind"] in scenery.SIGNS]
    signs = list(zip(rows, (node for item, node in scene.scenery if item.kind in scenery.SIGNS), strict=True))
    assert len(signs) == 6
    for row, node in signs:
        (primitive,) = node.primitives
        corners = [(x, y, -z) for x, y, z in primitive.points()[:4]]  # 板の4つの角（ロジックの座標へ戻す）
        spots = [tuple(primitive.uvs[2 * k:2 * k + 2]) for k in range(4)]
        _, _, heading = scene.track.pose_at(row["s_m"])
        across = [-x * math.sin(heading) + z * math.cos(heading) for x, _, z in corners]  # コースの左向きの座標（走る車から見て、左が大きい）
        top_left = max(range(4), key=lambda k: across[k] + corners[k][1])
        top_right = max(range(4), key=lambda k: -across[k] + corners[k][1])
        low_left = max(range(4), key=lambda k: across[k] - corners[k][1])
        u0, v0 = spots[top_left]
        right, down = (spots[top_right][0] - u0, spots[top_right][1] - v0), (spots[low_left][0] - u0, spots[low_left][1] - v0)
        dots = scenery.SIGN_DOTS[row["kind"]]
        columns, rows = len(dots[0]) + 2, len(dots) + 2
        seen = []
        for k in range(1, rows - 1):
            line = ""
            for i in range(1, columns - 1):
                a, b = (i + 0.5) / columns, (k + 0.5) / rows
                u, v = u0 + a * right[0] + b * down[0], v0 + a * right[1] + b * down[1]
                line += "#" if scene.swatches.pget(int(u * scene.swatches.width), int(v * scene.swatches.height)) == ink else "."
            seen.append(line)
        assert tuple(seen) == dots, (row, seen)


def test_render_scenery_hides_with_the_course_and_counts_into_the_triangles():
    # 景観物は、コースの層に入る。塊と同じ決まりで、遠い物と、画面の外の物を隠す。三角形は、見えているノードの形から数えた数（遠い版の塊も）と、同じ。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    aspect = SCREEN_W / SCREEN_H
    seen_kinds, counts, far_seen = set(), set(), 0
    for s in range(0, 1800, 25):
        for turn in (0.0, 1.6, math.pi):
            x, z, heading = scene.track.pose_at(float(s))
            car = camera.car_pose_at(scene.track, x, z, heading + turn)
            pose = show(scene, CHASE, car)
            # 中心線の上では、どちらを向いても、車を隠す物は無い（隠す所は、下のテスト）。
            want = [camera.chunk_visible(pose, *item.center, item.radius, aspect) for item, _ in scene.scenery]
            assert [node.visible for _, node in scene.scenery] == want
            assert scene.stats["scenery_drawn"] == sum(want)
            nodes = [scene.ground, *(node for _, *nodes in scene.chunks for node in nodes), *(node for _, node in scene.scenery), *scene.car.nodes]
            assert scene.stats["triangles_drawn"] == sum(triangles_of(node) for node in nodes if node.visible), (s, turn)
            seen_kinds |= {item.kind for (item, _), visible in zip(scene.scenery, want) if visible}
            counts.add(sum(want))
            far_seen += sum(far.visible for _, _, far in scene.chunks)
            scene.show((render.BACKDROP, render.GROUND, render.CAR, render.PROBES), CHASE, pose, car)
            assert not any(node.visible for _, node in scene.scenery) and scene.stats["scenery_drawn"] == 0
    assert seen_kinds == set(scenery.KINDS) and len(counts) > 3 and far_seen > 200


def vanished(scene, view: str, car) -> list:
    """画面の内にあるのに、描いていない景観物（車を隠すので、消えた物）の、部品の名（木は tree、看板は sign_board）。"""
    pose = show(scene, view, car)
    gone = [
        item for item, node in scene.scenery
        if not node.visible and camera.chunk_visible(pose, *item.center, item.radius, SCREEN_W / SCREEN_H)
    ]
    return [item.parts[0].name if item.parts else item.kind for item in gone]


# 壁ぎわで、大きく横を向いた所（s、横のずれ、コースの向きからのずれ）と、車を隠すので消える物。カメラが、壁の外へ出る。
HIDING_PLACES = [
    (0.0, -4.0, math.pi / 2.0, "gate_pillar"),  # ゲートの右の柱の横（区切り5では、車の画素が0になった）
    (0.0, 8.5, -math.pi / 2.0, "gate_pillar"),  # 左の柱の横
    (540.0, 12.75, -0.8, "sign_board"),  # T4の手前の看板の横
    (1131.0, -8.4, math.pi / 2.0, "sign_board"),  # T7の手前の看板（右）の横
    (1735.0, 9.0, -math.pi / 2.0, "tree"),  # 最後の直線の、木の横
]


@pytest.mark.parametrize("s, lateral, turn, gone", HIDING_PLACES)
def test_render_scenery_between_the_camera_and_the_car_vanishes(s, lateral, turn, gone):
    # 後方追従で、カメラと車の間に来た看板、柱、木は、描かない（車が、見えなくなる）。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    x, z, heading = scene.track.pose_at(s, lateral)
    car = camera.car_pose_at(scene.track, x, z, heading + turn)
    assert vanished(scene, CHASE, car) == [gone]
    # 三角形の数えにも、入らない。
    nodes = [scene.ground, *(node for _, *nodes in scene.chunks for node in nodes), *(node for _, node in scene.scenery), *scene.car.nodes]
    assert scene.stats["triangles_drawn"] == sum(triangles_of(node) for node in nodes if node.visible)
    assert scene.stats["scenery_drawn"] == sum(node.visible for _, node in scene.scenery)
    # コースの向きに戻れば、また描く（前の呼び出しを、覚えない）。バンパーでは、車を描かないので、消さない。
    assert vanished(scene, CHASE, camera.car_pose_at(scene.track, x, z, heading)) == []
    assert vanished(scene, BUMPER, car) == []


def test_render_the_beam_of_the_gate_stays_while_the_car_goes_under_it():
    # 道の上をまたぐ梁は、平面では、カメラと車の間に来るが、上にあるので、消さない。ゲートをくぐる間、柱も消えない。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    beams = 0
    for step in range(-12, 13):
        car = camera.car_pose_at(scene.track, *scene.track.pose_at(0.5 * step % scene.track.length))
        assert vanished(scene, CHASE, car) == []
        beams += sum(node.visible for item, node in scene.scenery if item.over_road)
    assert beams >= 10


def test_render_no_scenery_vanishes_along_the_walls_all_the_way_round():
    # ふだんの走り：向きがコースと同じで、壁に触れる所（壁から、車の半幅）まで寄っても、どの物も、消えない（消えると、目の前で、看板が無くなる）。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    for s in range(0, 1800, 3):
        left, right = (scene.track.side_at(float(s), side)[2] - scene.car.half_width for side in ("L", "R"))
        for share in (0.0, 0.25, 0.5, 0.75, 1.0):
            car = camera.car_pose_at(scene.track, *scene.track.pose_at(float(s), left - share * (left + right)))
            assert vanished(scene, CHASE, car) == [], (s, share)


def test_render_no_scenery_vanishes_while_the_driver_goes_round():
    # 運転役の走り（指紋の筋書き akane_2400 と、別の車の、発進から1周）で、実描画の1回ごと（2 tick）に見て、1回も、消えない。
    scene, _ = built(track_id=input_reference.APP_TRACK_ID)
    recipe = fingerprint.scenario_named("akane_2400").recipe
    lap = dataclasses.replace(recipe, name="one lap", start=dataclasses.replace(recipe.start, car="kazane"), ticks=5600)
    for run in (recipe, lap):
        sim, driver = scripted.world_of(run), Driver(run.driver)
        assert sim.track.track_id == scene.track_id
        for tick in range(run.ticks):
            sim.step(driver.decide(sim))
            if tick % 2 == 0:
                assert vanished(scene, CHASE, camera.car_pose_of(sim, 0.0)) == [], (run.name, tick)
    assert sim.laps.progress > scene.track.length


def test_render_judge_counts_the_scenery_as_a_part_of_the_course():
    # 判定の2枚目（コース）にも、3枚目（＋車）にも、描く（車の画素に、混ざらない）。1枚目と4枚目には、描かない。判定の後は、元へ戻る。
    scene, _ = built(probes=True, track_id=input_reference.APP_TRACK_ID)
    car = camera.car_pose_at(scene.track, *scene.track.pose_at(20.0))
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    before = [node.visible for _, node in scene.scenery]
    shown = set(scenery.KINDS) & painted(scene)
    assert shown == {"sign_100", "sign_50", "tree"} and any(before)
    judge_from(scene, bytes(SCREEN_W * SCREEN_H), (), CHASE, car, REST)
    assert [set(scenery.KINDS) & set(entry[5]) for entry in scene.root.draws[-4:]] == [set(), shown, shown, set()]
    assert [node.visible for _, node in scene.scenery] == before


def test_render_draw_shows_only_the_layers_it_is_given():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    target = FakeImage(SCREEN_W, SCREEN_H)
    assert render.LAYERS == ("backdrop", "ground", "track", "car", "probes")
    draw_from(scene, target, CHASE, car, REST)  # 既定は、その視点の、ふだんの実描画（柱と印は、描かない）
    assert painted(scene) == {"chunk", "chunk_far", "shadow", "body", "wheel"} and scene.ground.visible is True
    draw_from(scene, target, CHASE, car, REST, (render.BACKDROP, render.GROUND))
    assert painted(scene) == set() and scene.ground.visible is True and not any(near.visible or far.visible for _, near, far in scene.chunks)
    draw_from(scene, target, CHASE, car, REST, (render.BACKDROP, render.GROUND, render.TRACK))
    assert painted(scene) == {"chunk", "chunk_far"} and not any(node.visible for node in scene.car.nodes)
    draw_from(scene, target, CHASE, car, REST, (render.PROBES,))
    assert painted(scene) == {"pillar_left", "pillar_right", "mark_right", "mark_nose"} and scene.ground.visible is False
    # 車を隠しても、車の根は、見えたまま（印は、車の根の変換の下に置く）。
    assert scene.car.root.visible is True and scene.car.marks.visible is True and scene.pillars.visible is True
    with pytest.raises(ValueError):
        draw_from(scene, target, CHASE, car, REST, ("backdrop", "sky"))


def test_render_draw_without_the_backdrop_clears_the_target_instead():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    target = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, target, CHASE, car, REST, (render.PROBES,))
    assert target.calls[0] == ("cls", render.CLEAR_COL) and not [call for call in target.calls if call[0] == "blt"]
    # 消す色は、柱と印の色とも、空の色とも、違う。
    assert render.CLEAR_COL not in {*PILLAR_COLS.values(), *MARK_COLS.values(), *palette.SKY}


def test_render_probes_are_drawn_unshaded_and_the_pillars_follow_the_car():
    scene, _ = built(probes=True)
    target = FakeImage(SCREEN_W, SCREEN_H)
    seen = []
    for car in (level(60.0, 0.0, 0.0), camera.CarPose(245.0, 4.5, 78.0, 2.37, 0.05, -0.03)):
        draw_from(scene, target, CHASE, car, REST, (render.PROBES,))
        for node in (scene.car.marks, scene.pillars):
            # 陰影を切ってから、形を描く。変換は、掛けない（親のノードの変換の下）。色見本の絵は、場面と同じ。
            assert node.states[0] == ("shaded", False) and [state[0] for state in node.states[1:]] == ["prim"]
            assert node.states[1][1] == FakeMat4.IDENTITY and node.states[1][3] is scene.swatches
        pillars = scene.pillars.primitives[0]
        want = [vertex for part in camera.pillar_parts(car) for vertex in part.vertices]
        assert pillars.points() == [(px, py, -pz) for px, py, pz in want]  # 柱は、ロジックの座標（z を反転）
        assert pillars.triangles() == [(0, 2, 1), (0, 3, 2), (4, 6, 5), (4, 7, 6)]
        seen.append(pillars.points())
    assert seen[0] != seen[1]  # 車の姿勢から、描くたびに作り直す
    assert len(scene.car.marks.primitives) == 1  # 印は、作り直さない（模型の座標。車の根に付いていく）


# --- 車の見た目（色見本の絵、尾灯、舵と回転、揺れ、影）。模型の座標（鼻先が +X、右が +Z、上が +Y） ---
CAR_IDS = DATA.ids("cars")
LOOK = CarLook(steer=0.3, spin=0.2, brake=True, pitch=-0.02, roll=0.03)  # 左へ切り、前へ少し回り、制動中で前が沈み、左が高い（左旋回）


def built_car(car_id: str):
    """仮の周回路に、車 car_id を置いた場面。"""
    scene = render.Scene(FakePyxel(), DATA, car_id, TRACK_ID)
    scene.build()
    return scene


def skin_cols(scene, primitive, count: int, start: int = 0) -> set:
    """形の、start 番目から count 個の頂点の UV が指す、車の色見本の絵の画素の色。"""
    spots = [(primitive.uvs[2 * k], primitive.uvs[2 * k + 1]) for k in range(start, start + count)]
    return {scene.car.skin.pget(int(u * scene.car.skin.width), int(v * scene.car.skin.height)) for u, v in spots}


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_render_car_skin_gives_every_face_of_the_car_its_own_colour(car_id):
    # 車体の面の UV が指す画素を、車の色見本の絵から読む。共用の絵の UV（役割の番号）のまま貼ると、違う矩形を指して、車が真っ黒になる。
    scene = built_car(car_id)
    assert (scene.car.skin.width, scene.car.skin.height) == (32, 32)
    paint = DATA.entry("cars", car_id)["shape"]["paint"]
    (primitive,) = scene.car.body.mesh.primitives
    start = 0
    for part in scene.car.shape.body:
        assert skin_cols(scene, primitive, len(part.vertices), start) == {palette.number(part.role)}, part.name
        assert part.role == (paint if part.name == car_shape.PAINT else car_shape.FACE_ROLES[part.name])
        start += len(part.vertices)
    assert start == len(primitive.points()) and {part.name for part in scene.car.shape.body} == {"paint", "glass", "trim", "head", "tail", "dark"}
    # 矩形の中心を指す（隣の面の色を、拾わない）。
    for face in car_shape.FACES:
        x, y = render._skin_cell(face)
        assert {scene.car.skin.pget(x + dx, y + dy) for dx in range(4) for dy in range(4)} == {palette.number(paint if face == "paint" else car_shape.FACE_ROLES[face])}, face


def test_render_the_four_cars_have_four_different_paints():
    # 後ろ姿で、車種が見分けられること。車体の色が、4台とも違う（色見本の絵を取り違えて、全部が同じ色にならない）。羽根は、2台だけ。
    scenes = [built_car(car_id) for car_id in CAR_IDS]
    seen = [scene.car.skin.pget(1, 1) for scene in scenes]
    assert seen == [palette.RED, palette.YELLOW, palette.SILVER, palette.BLUE] and len({id(scene.car.skin) for scene in scenes}) == 4
    assert [DATA.entry("cars", car_id)["shape"]["wing"] for car_id in CAR_IDS] == [False, False, True, True]


def test_render_wheel_face_shows_the_picture_the_right_way_up():
    # 車輪の外を向く面に、絵を貼る。面の上（+Y）が、絵の上。真ん中は銀、縁はタイヤ、真上に濃い穴、真下は銀（回った角度が、絵で分かる）。
    scene = built_car("kazane")
    (primitive,) = scene.car.wheels[1][0].mesh.primitives  # 右の車輪（裏返していない）
    tread, face = scene.car.shape.wheel
    count, radius = len(tread.vertices), scene.car.shape.wheel_radius
    assert skin_cols(scene, primitive, count) == {palette.TIRE} and skin_cols(scene, primitive, len(face.vertices), count) == {palette.TIRE}
    # 面の点 (x, y) の、絵の中の UV は、まっすぐな式（頂点の並びから引く）。
    points, uvs = primitive.points()[count:], [tuple(primitive.uvs[2 * k:2 * k + 2]) for k in range(count, count + len(face.vertices))]
    right = max(range(len(points)), key=lambda k: points[k][0])
    top = max(range(len(points)), key=lambda k: points[k][1])
    left = min(range(len(points)), key=lambda k: points[k][0])
    middle = tuple((a + b) / 2.0 for a, b in zip(uvs[right], uvs[left]))

    def seen(x: float, y: float) -> int:
        u = middle[0] + x * (uvs[right][0] - middle[0]) + y * (uvs[top][0] - middle[0])
        v = middle[1] + x * (uvs[right][1] - middle[1]) + y * (uvs[top][1] - middle[1])
        return scene.car.skin.pget(int(u * scene.car.skin.width), int(v * scene.car.skin.height))

    assert points[right] == pytest.approx((radius, 0.0, 0.11)) and points[top] == pytest.approx((0.0, radius, 0.11))
    assert (seen(0.0, 0.0), seen(0.0, 0.55), seen(0.0, -0.55), seen(0.98, 0.0)) == (palette.SILVER, palette.ASPHALT_DARK, palette.SILVER, palette.TIRE)


@pytest.mark.parametrize("car_id", CAR_IDS)
def test_render_brake_lamps_follow_the_look_in_every_picture(car_id):
    # 尾灯は、描くたびに、その回の見た目で塗る。点いて、消えて、また点く（前の値を持たない）。変わるのは、尾灯の矩形だけ。
    scene = built_car(car_id)
    car = start_pose(scene)
    x, y = render._skin_cell(car_shape.TAIL)
    pictures = []
    for brake in (False, True, False, True):
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, dataclasses.replace(REST, brake=brake))
        seen = {scene.car.skin.pget(x + dx, y + dy) for dx in range(4) for dy in range(4)}
        assert seen == {palette.BRAKE_LAMP if brake else palette.RED_DARK}
        pictures.append(bytes(scene.car.skin.data))
    assert pictures[0] == pictures[2] != pictures[1] == pictures[3] and render.count_diff(pictures[0], pictures[1]) == 4 * 4
    # 点いた色は、陰影で暗くならない色。車体の色とも、消えた色とも、違う。
    assert palette.BRAKE_LAMP in scene.palette.unshaded and palette.BRAKE_LAMP not in (scene.car.skin.pget(1, 1), palette.RED_DARK)


def wheel_parts_moved(scene, look, point: tuple) -> list:
    """車輪の形の点 point を、4輪の変換で動かした点の、輪の中心からのずれ。並びは WHEELS（前左、前右、後左、後右）。"""
    car = start_pose(scene)
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, look)
    return [tuple(a - b for a, b in zip(node.transform.moved(point), center)) for node, center, _ in scene.car.wheels]


def test_render_front_wheels_turn_to_the_left_when_the_steer_is_positive():
    # 点を動かした先で見る（式を写さない）。舵が正（左）なら、前輪の前の縁が、左（−Z）へ、後ろの縁が、右へ動く。後輪は、動かない。
    scene = built_car("kazane")
    radius, half = scene.car.shape.wheel_radius, 0.11
    for steer, side in ((0.3, -1.0), (-0.3, 1.0)):
        look = CarLook(steer, 0.0, False, 0.0, 0.0)
        # 前の縁：裏返していない右の車輪では (+r, 0, 0)、裏返した左の車輪では (−r, 0, 0)。
        front_edge = [right if k % 2 else left for k, (left, right) in enumerate(zip(wheel_parts_moved(scene, look, (-radius, 0.0, 0.0)), wheel_parts_moved(scene, look, (radius, 0.0, 0.0))))]
        assert all(x > 0.9 * radius for x, _, _ in front_edge)
        assert [z for _, _, z in front_edge[:2]] == pytest.approx([side * radius * math.sin(0.3)] * 2) and [z for _, _, z in front_edge[2:]] == pytest.approx([0.0, 0.0])
        # 外を向く面は、4輪とも、車の外（左は −Z、右は +Z）。
        faces = wheel_parts_moved(scene, look, (0.0, 0.0, half))
        assert [z > 0.0 for _, _, z in faces] == [False, True, False, True] and all(abs(z) > 0.9 * half for _, _, z in faces)


def test_render_wheels_roll_forwards_without_slipping_on_both_sides():
    # 前へ回ると、左右とも、上の縁が前（+X）へ動く。車が、回った分（角度 × 半径）だけ前へ進めば、地面に付いた点は、動かない（向きと、量の両方）。
    scene = built_car("kazane")
    radius, turned = scene.car.shape.wheel_radius, 0.05
    look = CarLook(0.0, turned, False, 0.0, 0.0)
    tops, bottoms = wheel_parts_moved(scene, look, (0.0, radius, 0.0)), wheel_parts_moved(scene, look, (0.0, -radius, 0.0))
    for (top_x, top_y, _), (low_x, low_y, _) in zip(tops, bottoms):
        assert top_x == pytest.approx(radius * math.sin(turned)) and top_x > 0.0 and top_y == pytest.approx(radius, abs=1e-3)
        assert low_x + radius * turned == pytest.approx(0.0, abs=1e-4) and low_y == pytest.approx(-radius, abs=1e-3)
    # 舵を切っていても、車輪の向く方へ、上の縁が動く（前輪は、少し左へも動く）。
    moved = wheel_parts_moved(scene, CarLook(0.3, turned, False, 0.0, 0.0), (0.0, radius, 0.0))
    assert all(x > 0.0 for x, _, _ in moved) and all(z < 0.0 for _, _, z in moved[:2]) and all(abs(z) < 1e-9 for _, _, z in moved[2:])


def test_render_body_sways_and_the_wheels_the_shadow_and_the_marks_do_not():
    scene, _ = built(probes=True)
    car = start_pose(scene)

    def drawn(look) -> tuple:
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, look)
        return scene.car.body.transform, [node.transform for node in (scene.car.shadow, scene.car.marks, *(node for node, _, _ in scene.car.wheels))]

    still, others = drawn(REST)
    points = {"nose": (2.1, 0.4, 0.0), "tail": (-2.1, 0.4, 0.0), "left": (0.0, 0.4, -0.8), "right": (0.0, 0.4, 0.8)}
    assert all(still.moved(point) == pytest.approx(point) for point in points.values())
    # 前後が負（制動）：鼻先が下がり、後ろが上がる。左右が正（左旋回）：左が上がり、右が下がる。
    for look, up, down in ((CarLook(0.0, 0.0, False, -0.03, 0.0), "tail", "nose"), (CarLook(0.0, 0.0, False, 0.0, 0.03), "left", "right")):
        swung, same = drawn(look)
        assert swung.moved(points[up])[1] > 0.4 + 0.02 and swung.moved(points[down])[1] < 0.4 - 0.02
        assert same == others  # 車輪、影、印は、動かない
    # 中心は、車軸の高さ：その高さの側面は、左右の揺れで、横へ動かない（動くと、車輪の外の面を隠す）。
    swung, _ = drawn(CarLook(0.0, 0.0, False, 0.0, 0.05))
    assert swung.moved((0.0, scene.car.shape.wheel_radius, 0.805))[2] == pytest.approx(0.805, abs=0.002)


def test_render_the_look_leaves_no_trace_in_the_next_picture():
    # 描く側に、状態を持たない：同じ見た目なら、間に何を描いても、同じ変換と、同じ絵。
    scene = built_car("arashi")
    car = start_pose(scene)

    def state(look) -> tuple:
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, look)
        return [node.transform for node in scene.car.nodes], bytes(scene.car.skin.data)

    first, rest = state(LOOK), state(REST)
    assert first != rest and state(LOOK) == first and state(REST) == rest


def test_render_judge_draws_the_car_with_the_look_it_is_given():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    seen = []
    dress = scene._dress_car
    scene._dress_car = lambda look: (seen.append(look), dress(look))
    judge_from(scene, bytes(SCREEN_W * SCREEN_H), (), CHASE, car, LOOK)
    assert seen == [LOOK] * 4


def test_render_shadow_is_pasted_on_the_road_before_the_body_and_the_wheels():
    scene, _ = built()
    car = start_pose(scene)
    target = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, target, CHASE, car, LOOK)
    # 描く順：コースの後、車体と車輪の前。影は、もう描いてある面を塗り替えるので、後に描くと、車輪と裾に、網目が付く。
    order = scene.root.draws[-1][5]
    assert order.index("shadow") > max(k for k, name in enumerate(order) if name.startswith("chunk"))
    assert order[order.index("shadow"):] == ("shadow", "body", "wheel", "wheel", "wheel", "wheel")
    assert target.pget(150, 175) == palette.RED and target.pget(151, 186) == palette.TIRE and target.pget(170, 186) == palette.TRUNK
    # 陰影を切り、貼る絵（decal）にして、市松（dither）の黒い楕円を1つ。後で、どちらも戻す。
    flat = FakeMat4.from_translation((0.0, 0.3, 0.0)).rotate_x(-90.0)
    assert scene.car.shadow.states == [("shaded", False), ("decal", 1.0), ("dither", 0.5), ("elli", flat, 4.4, 2.0, palette.BLACK), ("dither", 1.0), ("decal", None)]
    # 楕円は、寝ている：長い方が前後（X）、短い方が左右（Z）。表は、上。車体より、前後にも左右にも、少し広い。
    assert flat.moved((2.2, 0.0, 0.0)) == pytest.approx((2.2, 0.3, 0.0)) and flat.moved((0.0, 1.0, 0.0)) == pytest.approx((0.0, 0.3, -1.0))
    assert flat.moved((0.0, 0.0, 1.0))[1] > 0.3
    # 車を描かないときは、影も隠す。
    draw_from(scene, target, CHASE, car, LOOK, (render.BACKDROP, render.GROUND, render.TRACK))
    assert scene.car.shadow.visible is False and "shadow" not in painted(scene)


# --- 判定用の実描画 ---
def judged(scene, shown=None, rects=()) -> dict:
    car = start_pose(scene)
    if shown is None:
        picture = FakeImage(SCREEN_W, SCREEN_H)
        draw_from(scene, picture, CHASE, car, REST)
        shown = bytes(picture.data)
    return judge_from(scene, shown, rects, CHASE, car, REST)


def test_render_judge_draws_four_pictures_on_the_scratch_picture_in_the_fixed_order():
    scene, _ = built(probes=True)
    result = judged(scene)
    draws = scene.root.draws[1:]  # 頭の1回は、ふだんの実描画の絵
    assert len(draws) == 4 and all(draw[4] is scene.scratch for draw in draws)
    assert [set(draw[5]) for draw in draws] == [
        set(), {"chunk", "chunk_far"}, {"chunk", "chunk_far", "shadow", "body", "wheel"}, {"pillar_left", "pillar_right", "mark_right", "mark_nose"},
    ]
    assert list(result) == ["view", "sky", "track", "car", "paints", "ink_inside", "ink_outside", "probes", "palette", "digest"] and result["view"] == "chase"


def test_render_judge_counts_the_sky_the_course_the_car_and_the_probes():
    scene, pyxel = built(probes=True)
    result = judged(scene)
    # 空は、1枚目（背景と地面）の、空の役割の色の画素。背景の絵は、地平線（99行目）より上。山並みの分だけ、少ない。
    assert 0 < result["sky"] < SCREEN_W * 99 and result["sky"] > SCREEN_W * 40
    assert (result["track"], result["car"]) == (TRACK_PX, CAR_PX)
    # 同じ絵を渡したので、違う画素は、無い。
    assert (result["ink_inside"], result["ink_outside"]) == (0, 0)
    # 柱と印は、色ごとに数える。重心の x は、0.1画素の単位（幅5の矩形の中心は、左の端＋2）。
    assert result["probes"] == {name: {"pixels": PROBE_PX, "x10": (PROBE_X[name] + 2) * 10} for name in ("pillar_left", "pillar_right", "mark_right", "mark_nose")}
    assert result["palette"] == list(scene.palette.colors) == pyxel.colors and all(type(color) is int for color in result["palette"])
    # 3枚目（背景、地面、コース、車）の画素の要約値。渡した絵と、同じ絵。
    picture = FakeImage(SCREEN_W, SCREEN_H)
    car = start_pose(scene)
    draw_from(scene, picture, CHASE, car, REST)
    assert result["digest"] == zlib.crc32(bytes(picture.data)) and type(result["digest"]) is int


def test_render_judge_splits_the_difference_from_the_shown_picture_by_the_rectangles_of_the_2d_commands():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    picture = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, picture, CHASE, car, REST)
    picture.rect(2, 190, 316, 19, palette.BLACK)  # 2Dの描画命令（下地の矩形）
    picture.rect(0, 0, SCREEN_W, 12, palette.NAVY)
    rects = [(2, 190, 316, 19), (0, 0, SCREEN_W, 12)]
    result = judge_from(scene, bytes(picture.data), rects, CHASE, car, REST)
    assert (result["ink_inside"], result["ink_outside"]) == (316 * 19 + SCREEN_W * 12, 0)
    # 3Dを描かない絵（黒1色に、2Dだけ）を渡すと、矩形の外も、違う。
    blank = FakeImage(SCREEN_W, SCREEN_H)
    blank.rect(2, 190, 316, 19, palette.BLACK)
    result = judge_from(scene, bytes(blank.data), [(2, 190, 316, 19)], CHASE, car, REST)
    assert result["ink_outside"] > 50_000 and result["ink_inside"] == 316 * 19
    # 車を描かない絵を渡すと、車の画素の分だけ、矩形の外が違う。
    no_car = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, no_car, CHASE, car, REST, (render.BACKDROP, render.GROUND, render.TRACK))
    assert judge_from(scene, bytes(no_car.data), (), CHASE, car, REST)["ink_outside"] == CAR_PX


def test_render_judge_counts_the_paints_of_the_cars_in_the_pixels_of_the_car_only(monkeypatch):
    # 車体の色ごとの数。色は、定義データの車の全部の、車体の色。数えるのは、車の画素（2枚目と3枚目の違う画素）の中だけ（コースにある、同じ色は、数えない）。
    scene, _ = built(probes=True)
    assert judged(scene)["paints"] == {"red": 40 * 30, "yellow": 0, "silver": 0, "blue": 0}  # 偽の車体は、赤の 40×30
    x, y, w, h, _ = PAINT["body"]
    monkeypatch.setitem(PAINT, "body", (x, y, w, h, palette.YELLOW))
    for name in ("chunk", "chunk_far"):
        monkeypatch.setitem(PAINT, name, (*PAINT[name][:4], palette.SILVER))  # 銀のコース
    counted = judged(scene)
    assert counted["paints"] == {"red": 0, "yellow": 40 * 30, "silver": 0, "blue": 0} and counted["car"] == CAR_PX
    assert all(type(count) is int for count in counted["paints"].values())
    # バンパーでは、車を描かないので、どれも0。
    car = start_pose(scene)
    assert set(judge_from(scene, bytes(SCREEN_W * SCREEN_H), (), BUMPER, car, REST)["paints"].values()) == {0}


# --- 見せる車を替える ---
def test_render_clear_paints_the_target_black_and_draws_nothing():
    # 世界の無い画面（メニュー）の、裏画面の消し方。前の走行の絵を、残さない。
    scene, _ = built()
    target = FakeImage(SCREEN_W, SCREEN_H)
    draw_from(scene, target, CHASE, start_pose(scene), REST)
    draws = len(scene.root.draws)
    scene.clear(target)
    assert set(target.data) == {palette.BLACK} and len(scene.root.draws) == draws


def test_render_set_car_shows_one_car_and_keeps_the_ones_it_made():
    scene, pyxel = built(probes=True)
    first, nodes, images = scene.car, len(scene.root.children), len(pyxel.images)
    assert first.car_id == CAR_ID and list(scene.cars) == [CAR_ID]
    for ident in (*CAR_IDS, *reversed(CAR_IDS), *CAR_IDS):  # 何度替えても、車ごとに1度だけ作る
        scene.set_car(ident)
        entry = DATA.entry("cars", ident)
        assert scene.car is scene.cars[ident] and scene.car.car_id == ident
        # いまの1台から、形、半幅、色見本の絵が引ける。見えるのは、その車の根だけ（子は、親が隠れていれば、描かれない）。
        assert scene.car.shape == car_shape.build_car_shape(entry) and scene.car.half_width == entry["body"]["half_width_m"]
        assert scene.car.skin.pget(1, 1) == palette.number(entry["shape"]["paint"])
        assert [car.car_id for car in scene.cars.values() if car.root.visible] == [ident]
        assert scene.stats["car_triangles"] == scene.car.shape.triangle_count
        draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, start_pose(scene), REST)
        assert scene.root.draws[-1][5].count("body") == 1 and scene.root.draws[-1][5].count("wheel") == 4
        shown = [scene.ground, *(node for _, *pair in scene.chunks for node in pair), *scene.car.nodes]
        assert scene.stats["triangles_drawn"] == sum(triangles_of(node) for node in shown if node.visible)  # 隠した車は、数えない
    # ノードも、絵も、替えた回数では増えない（増えたのは、初めて見せた3台の分だけ）。
    assert len(scene.root.children) == nodes + len(CAR_IDS) - 1 and len(pyxel.images) == images + len(CAR_IDS) - 1
    assert scene.cars[CAR_ID] is first
    # 車の根は、どれも、コースと柱の後（影は、もう描いてある面を塗り替える）。
    assert scene.root.children[-len(CAR_IDS):] == [scene.cars[ident].root for ident in scene.cars]
    with pytest.raises(KeyError):
        scene.set_car("no_such_car")
    assert scene.car is scene.cars[CAR_IDS[-1]]  # 無い id では、いまの車のまま


def test_render_set_car_paints_the_lamps_of_the_car_it_shows_after_a_change_and_back():
    # A → B → A と替えた後も、A の尾灯が、踏むたびに変わる（前の車の絵へ塗らない）。隠した車の絵には、触れない。
    scene, _ = built(probes=True)
    first, second = CAR_IDS[0], CAR_IDS[1]
    target, car = FakeImage(SCREEN_W, SCREEN_H), start_pose(scene)
    x, y = render._skin_cell(car_shape.TAIL)
    for ident in (first, second, first):
        scene.set_car(ident)
        others = {other: bytes(made.skin.data) for other, made in scene.cars.items() if other != ident}
        seen = []
        for brake in (False, True, False, True):
            draw_from(scene, target, CHASE, car, dataclasses.replace(REST, brake=brake))
            seen.append(scene.cars[ident].skin.pget(x + 1, y + 1))
        assert seen == [palette.number(car_shape.TAIL_OFF_ROLE), palette.number(car_shape.TAIL_ON_ROLE)] * 2, ident
        assert {other: bytes(scene.cars[other].skin.data) for other in others} == others
        # 姿勢と、車輪の舵も、見せている車だけ。
        assert scene.cars[ident].root.transform == render.car_transform(FakeCube, car)


def test_render_set_car_keeps_the_marks_of_the_judge_with_the_car_it_shows():
    scene, _ = built(probes=True)
    for ident in CAR_IDS:
        scene.set_car(ident)
        result = judged(scene)
        assert {name: value["pixels"] for name, value in result["probes"].items()} == dict.fromkeys(("pillar_left", "pillar_right", "mark_right", "mark_nose"), PROBE_PX)
        assert result["car"] == CAR_PX and scene.car.marks.visible is False
    # ふつうの起動では、後から作る車にも、印を作らない。
    plain, _ = built()
    plain.set_car(CAR_IDS[1])
    assert plain.car.marks is None and len(plain.car.root.children) == 6


def test_render_set_car_measures_the_time_only_for_a_car_it_makes():
    ticks = iter(range(1000))
    scene = render.Scene(FakePyxel(), DATA, CAR_ID, TRACK_ID)
    scene.build(clock=lambda: float(next(ticks)))
    assert scene.stats["car_ms"] == 1000.0  # 時計の2回の読みの差（作り物の時計は、読むたびに1秒進む）
    scene.stats["car_ms"] = None
    scene.set_car(CAR_ID)
    assert scene.stats["car_ms"] is None
    scene.set_car(CAR_IDS[1])
    assert scene.stats["car_ms"] == 1000.0


def visible_state(scene) -> tuple:
    return (
        scene.car.marks.visible, scene.pillars.visible, scene.ground.visible, [node.visible for node in scene.car.nodes],
        [(near.visible, far.visible) for _, near, far in scene.chunks],
    )


def test_render_judge_hides_the_probes_and_shows_the_course_and_the_car_again():
    scene, _ = built(probes=True)
    car = start_pose(scene)
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    before = visible_state(scene)
    assert before[:2] == (False, False) and before[2] is True and all(before[3]) and any(near or far for near, far in before[4])
    judged(scene)
    # 4枚目は、柱と印だけを描く。その後に、戻してある（ブラウザ版は、結果を出した後も動き続ける）。
    assert visible_state(scene) == before
    # 判定の後の、ふだんの実描画に、柱も印も写らない。
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    assert painted(scene) == {"chunk", "chunk_far", "shadow", "body", "wheel"}


@pytest.mark.parametrize("fails_at", [1, 2, 3, 4])
def test_render_judge_restores_the_scene_even_when_a_picture_fails(fails_at):
    scene, _ = built(probes=True)
    car = start_pose(scene)
    draw_from(scene, FakeImage(SCREEN_W, SCREEN_H), CHASE, car, REST)
    before = visible_state(scene)
    real_draw, calls = scene.root.draw, []

    def failing_draw(*args):
        calls.append(args)
        real_draw(*args)
        if len(calls) == fails_at:
            raise RuntimeError("planted")

    scene.root.draw = failing_draw
    with pytest.raises(RuntimeError):
        judge_from(scene, bytes(SCREEN_W * SCREEN_H), (), CHASE, car, REST)
    assert len(calls) == fails_at
    assert visible_state(scene) == before  # 途中で例外が出ても、柱と印は隠れ、コースと車は、見える


# --- 画素を数える計算 ---
def picture(width: int, height: int, *ink, back: int = 0) -> bytes:
    data = bytearray([back]) * (width * height)
    for x, y, col in ink:
        data[y * width + x] = col
    return bytes(data)


def test_render_count_diff_counts_the_pixels_whose_color_differs():
    first = picture(8, 4, (1, 1, 5), (2, 1, 5), (7, 3, 9))
    assert render.count_diff(first, first) == 0
    assert render.count_diff(first, picture(8, 4)) == 3
    assert render.count_diff(first, picture(8, 4, (1, 1, 5), (2, 1, 6), (0, 0, 1))) == 3  # 色が違う1つ、片方にだけある2つ
    assert render.count_diff(bytes(SCREEN_W * SCREEN_H), bytes([31]) * (SCREEN_W * SCREEN_H)) == SCREEN_W * SCREEN_H
    with pytest.raises(ValueError):
        render.count_diff(first, first[:-1])


def test_render_split_diff_counts_inside_and_outside_the_rectangles():
    first = picture(8, 4)
    second = picture(8, 4, (1, 1, 5), (2, 1, 5), (7, 3, 9), (0, 0, 2))
    assert render.split_diff(first, second, 8, ()) == (0, 4)
    assert render.split_diff(first, second, 8, [(1, 1, 2, 1)]) == (2, 2)
    assert render.split_diff(first, second, 8, [(0, 0, 8, 4)]) == (4, 0)
    # 重なった矩形でも、画素は1度だけ数える。絵の外へ出た矩形は、切り詰める。幅か高さが無い矩形は、何も囲まない。
    assert render.split_diff(first, second, 8, [(1, 1, 2, 1), (0, 0, 3, 2), (2, 1, 1, 1)]) == (3, 1)
    assert render.split_diff(first, second, 8, [(-5, -5, 6, 6), (6, 2, 50, 50)]) == (2, 2)
    assert render.split_diff(first, second, 8, [(1, 1, 0, 1), (1, 1, 2, 0), (20, 20, 2, 2)]) == (0, 4)
    assert render.split_diff(first, first, 8, [(0, 0, 8, 4)]) == (0, 0)
    for width in (0, 5):
        with pytest.raises(ValueError):
            render.split_diff(first, second, width, ())


def test_render_color_centroid_gives_the_count_and_the_mean_x_in_tenths_of_a_pixel():
    pixels = picture(8, 4, (1, 0, 5), (2, 0, 5), (6, 3, 5), (0, 2, 9))
    assert render.color_centroid(pixels, 8, 5) == (3, 30)  # (1 + 2 + 6) ÷ 3 = 3.0
    assert render.color_centroid(pixels, 8, 9) == (1, 0)
    assert render.color_centroid(pixels, 8, 7) == (0, 0)  # 1つも無ければ、(0, 0)
    assert render.color_centroid(picture(8, 2, (0, 0, 3), (1, 1, 3), (1, 0, 3)), 8, 3) == (3, 7)  # 2 ÷ 3 = 0.67 → 0.7
    assert render.color_centroid(picture(8, 1, (0, 0, 3), (1, 0, 3)), 8, 3) == (2, 5)  # 0.5
    assert render.color_centroid(bytes([4]) * (SCREEN_W * SCREEN_H), SCREEN_W, 4) == (SCREEN_W * SCREEN_H, (SCREEN_W - 1) * 5)  # 全面なら、画面の中央
    assert all(type(value) is int for value in render.color_centroid(pixels, 8, 5))


def test_render_read_pixels_reads_one_byte_per_pixel_and_rejects_another_length():
    image = FakeImage(6, 4)
    image.rect(1, 1, 2, 2, 7)
    pixels = render.read_pixels(image)
    assert type(pixels) is bytes and len(pixels) == 24 and pixels[7] == 7 and pixels[0] == 0

    class TwoBytes(FakeImage):
        def data_ptr(self):
            return bytes(self.data) * 2

    with pytest.raises(RuntimeError):
        render.read_pixels(TwoBytes(6, 4))


# --- アプリと巡回の口の配線（守りのテスト。ソースを読む） ---
def calls_to(function, owner: str, name: str) -> list:
    """function の中の、self.<owner>.<name>(...) の呼び出しの一覧。"""
    return [
        call for call in ast.walk(function)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == name and is_self_attribute(call.func.value, owner)
    ]


def method_calls_in_app(name: str) -> list:
    """app.py の全体から、何か.<name>(...) の呼び出しを探す。返すのは [(呼んでいる関数の名, 呼び出し)]。"""
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    return [
        (function.name, call) for function in functions for call in ast.walk(function)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == name
    ]


def test_render_app_draws_the_3d_scene_under_the_2d_commands_through_the_one_draw_function():
    # 守りのテスト。実描画の順は、背景 → 3D（描く口を1回）→ 2Dの描画命令。描くのは paint()。覚えた値（Picture）だけから描く（世界も、画面の状態も、読まない）。
    paint = app_method("paint")
    draws = calls_to(paint, "scene", "draw")
    # 描くもの（layers）は、渡さない（既定＝その視点の、ふだんの実描画）。視点、カメラ、車の姿勢、見た目は、picture() が、画面の状態から引いたもの（映すもの）。
    assert len(draws) == 1 and [ast.unparse(arg) for arg in draws[0].args] == ["self.back", "shown.view", "shown.camera", "shown.pose", "shown.look"]
    assert not draws[0].keywords and "shown = picture.shown" in ast.unparse(paint)
    executes = [call for call in ast.walk(paint) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "execute"]
    assert [[ast.unparse(arg) for arg in call.args] for call in executes] == [["picture.commands", "self.back"]]
    assert draws[0].lineno < executes[0].lineno and not [node for node in ast.walk(paint) if is_self_attribute(node, "flow")]
    # app.py は、裏画面を、自分で消さない（走行が出ていないときに黒で消すのも、場面の側の口）。画面へ写すのは、draw() の1か所。
    assert method_calls_in_app("cls") == []
    blits = [(name, call) for name, call in method_calls_in_app("blt")]
    assert [name for name, _ in blits] == ["draw"] and is_attribute_of(blits[0][1].func, "pyxel", "blt")


def test_render_app_draws_the_3d_scene_whenever_there_is_something_to_show_and_for_no_other_reason():
    # 守りのテスト。3Dを描く条件は、画面の状態に、映すもの（Flow.shown()。描く画面が、走行かリプレイ。tests/test_shown.py）があるかだけ。検証の口があるときにだけ
    # 描く形にすると、道具（run、tour、web-smoke の検証の口つきの筋書き）は、どれも通り、ふつうの起動でだけ、3Dが出ない。無ければ、場面の側の口で、黒く消す
    # （前の走行の絵が、メニューの下に残らない）。
    picture, paint = app_method("picture"), app_method("paint")
    # (1) 映すものは、画面の状態の口から、条件なしで、そのまま渡す（返す文の中の1か所）。
    (returned,) = [node for node in ast.walk(picture) if isinstance(node, ast.Return)]
    assert returned is picture.body[-1] and ast.unparse(returned.value).endswith(", self.flow.shown())") and ast.unparse(picture).count("self.flow.shown(") == 1
    # (2) 描くか、消すかは、その値の有無だけ。見せる車も、その値の車。
    conditions = [node for node in ast.walk(paint) if isinstance(node, (ast.If, ast.IfExp, ast.BoolOp, ast.While))]
    assert [ast.unparse(node.test) for node in conditions] == ["shown is None"] and conditions[0] in paint.body
    assert [ast.unparse(node) for node in conditions[0].body] == ["self.scene.clear(self.back)"]
    assert [ast.unparse(node) for node in conditions[0].orelse][0] == "self.scene.set_car(shown.car_id)" and len(conditions[0].orelse) == 2
    assert [name for name, _ in method_calls_in_app("set_car")] == ["paint"]
    # (3) 実描画と、その中で呼ぶ口は、検証の口があるかを、見ない。
    for name in ("render", "picture", "paint", "debug_view"):
        assert not [node for node in ast.walk(app_method(name)) if any(is_self_attribute(node, switch) for switch in ("checked", "probe", "run_config", "meter"))], name


def test_render_app_renders_in_every_due_cycle_and_checks_the_back_buffer_that_was_left():
    # 守りのテスト。周期の中の実描画：draw() は、間引きの条件（should_render）の直下で、render() を1回呼ぶ（ほかの条件の下に置かない）。
    # 結果を書く直前の描き直しが、裏画面を描くので、ここを消しても、3Dと2Dの確かめ（scene_same、back_ink）は通る。
    draw = app_method("draw")
    # draw() の直下の条件は、2つだけ。間引きの条件と、全部をためる測り方へ渡す所（検証の口があるときだけ。ここでは描かない）。
    conditions = [statement for statement in draw.body if isinstance(statement, ast.If)]
    assert [ast.unparse(statement.test) for statement in conditions] == ["self.gate.should_render(gate_ms)", "self.meter is not None"]
    gates = conditions[:1]
    assert not gates[0].orelse
    in_gate = [
        statement.value for statement in gates[0].body
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and is_self_attribute(statement.value.func, "render")
    ]
    everywhere = [call for call in ast.walk(draw) if isinstance(call, ast.Call) and is_self_attribute(call.func, "render")]
    assert len(in_gate) == 1 and everywhere == in_gate
    # 結果を書く直前（scene_report()）の順：残っていた裏画面を読む → 直近の実描画が覚えたもので、もう1度描いて、照らす（1度も描いていなければ、None のまま）
    # → いまの画面の状態で描き直す → 判定用の実描画へ渡す。
    report = app_method("scene_report")
    left, again, now, *_ = report.body[1:]
    assert ast.unparse(left) == "left, drawn, stale, stale_ticks = (render.read_pixels(self.back), self.drawn, None, None)"
    assert ast.unparse(again) == (
        "if drawn is not None:\n    self.paint(drawn)\n"
        "    stale, stale_ticks = (render.count_diff(left, render.read_pixels(self.back)), self.ticks - drawn.ticks)"
    )
    assert ast.unparse(now) == "self.render()"
    # 描き直した絵に3Dが無ければ、判定へ渡さず、scene は null（世界の有無で見ると、ポーズから操作設定を開いた時の、黒い絵を渡す）。
    leave, again_shown, *_ = report.body[4:]
    assert ast.unparse(leave) == "if self.drawn.shown is None:\n    return None"
    # 判定へ渡すのは、描き直した絵と、その2Dの描画命令の矩形と、画面の状態からあらためて引いた、映すもの（描いた値の写し self.drawn.shown を渡すと、
    # まとめる所の誤りが、見えない）。
    assert ast.unparse(again_shown) == "shown = self.flow.shown()"
    (judge,) = calls_to(report, "scene", "judge")
    assert [ast.unparse(arg) for arg in judge.args] == [
        "render.read_pixels(self.back)", "rects", "shown.view", "shown.camera", "shown.pose", "shown.look",
    ] and not judge.keywords and judge.lineno > now.lineno
    assert "return {**judged, 'stale': stale, 'stale_ticks': stale_ticks}" in ast.unparse(report)
    # 覚えるのは、render() が、描いたのと同じ値を、描いた後に。ほかの所では、書き換えない（始めは None）。
    stored = [ast.unparse(node) for node in ast.walk(ast.parse(APP_PY.read_text(encoding="utf-8"))) if isinstance(node, ast.Assign) and is_self_attribute(node.targets[0], "drawn")]
    assert stored == ["self.drawn = None", "self.drawn = picture"]


def test_render_app_takes_every_value_of_the_3d_picture_from_the_one_place_of_the_flow():
    # 守りのテスト。3Dの絵の値（車、姿勢、見た目、カメラ）は、画面の状態の、映すもの（Flow.shown()）だけから来る。アプリが、いつも0の回す角や、止まった車の見た目（REST）を
    # 渡しても、描き直しの絵と、判定用の絵は同じになるので、道具（run、tour、web-smoke）は、全部通る（設定が効かない、車輪が回らない、が見えない）。
    # 値の中身（世界からも、リプレイからも、同じ式で、正しい所から作ること）は、純Pythonなので、tests/test_shown.py が、値で見る。
    source = APP_PY.read_text(encoding="utf-8")
    code = ast.unparse(ast.parse(source))  # 注を除く
    # (1) 引く所は、ふだんの実描画と、判定用の実描画の2つだけ。
    assert sorted(name for name, call in method_calls_in_app("shown") if is_self_attribute(call.func.value, "flow")) == ["picture", "scene_report"]
    # (2) アプリは、姿勢、見た目、カメラを、自分で作らない。画面の状態の、ばらばらの値（視点、回す角、積み上げ）も、読まない。
    names = {node.id for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Attribute)}
    assert not names & {"car_pose_of", "car_pose_at", "car_look_of", "view_pose", "REST", "CarPose", "CarLook", "CameraPose", "viewpoint", "view_turn", "rolled", "moment"}
    imported = {alias.name for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert not imported & {"camera", "car_shape", "playback", "Showing"} and "Shown" in imported
    # (3) 受けた値を、作り替えない（_replace で、1つだけ差し替えると、描くのと判定の両方で、同じに誤る）。
    assert "_replace(" not in code and "Shown(" not in code


def test_render_app_builds_the_probes_and_judges_only_behind_a_verification_switch():
    # 守りのテスト。ふつうの起動の道で、判定用の柱と印を作らない。判定用の実描画も、呼ばない。
    init = app_method("__init__")
    # (1) 検証の口があるか、は、画面なしで回す口か、外から渡す値があること。1度だけ決める。
    checked = self_attribute_values(init, "checked")
    assert len(checked) == 1 and isinstance(checked[0], ast.BoolOp) and isinstance(checked[0].op, ast.Or)
    assert [ast.unparse(value) for value in checked[0].values] == ["run_config is not None", "probe is not None"]
    # (2) 場面は、Pyxelを始めた後に、1度だけ組む。柱と印を作るかは、検証の口があるか、で決める（True を、直に渡さない）。
    builds = calls_to(init, "scene", "build")
    assert len(builds) == 1 and not builds[0].args
    keywords = {keyword.arg: keyword.value for keyword in builds[0].keywords}
    assert set(keywords) == {"probes", "clock"} and is_self_attribute(keywords["probes"], "checked")
    starts = [call for call in ast.walk(init) if isinstance(call, ast.Call) and is_attribute_of(call.func, "pyxel", "init")]
    assert len(starts) == 1 and starts[0].lineno < builds[0].lineno
    # (3) 判定用の実描画（Scene.judge）を呼ぶのは、scene_report() だけ。先に、裏画面を、いまの画面の状態で描き直す（ふだんの実描画と同じ道）。
    judges = method_calls_in_app("judge")
    assert [name for name, _ in judges] == ["scene_report"]
    report = app_method("scene_report")
    renders = [call for call in ast.walk(report) if isinstance(call, ast.Call) and is_self_attribute(call.func, "render")]
    assert len(renders) == 1 and renders[0].lineno < judges[0][1].lineno
    # (4) scene_report() を呼ぶのは、結果の2つの口（画面なしで回す口と、外から渡す値）だけ。どちらも、検証の口があるときにだけ通る。
    assert sorted(name for name, _ in method_calls_in_app("scene_report")) == ["finish_probe", "finish_run"]
    update = app_method("update")
    for name, switch in (("finish_run", "config"), ("finish_probe", "probe")):
        guards = [
            node for node in ast.walk(update) if isinstance(node, ast.If)
            and any(isinstance(call, ast.Call) and is_self_attribute(call.func, name) for call in ast.walk(node))
        ]
        assert len(guards) == 1 and f"{switch} is not None" in ast.unparse(guards[0].test), name


def test_render_main_makes_one_scene_and_gives_it_to_the_app_and_to_the_tour():
    # 守りのテスト。場面は、main() が1つだけ作って、アプリと、巡回の口へ渡す。コースと、始めの車の id は、渡された開始の指定（無ければ、アプリの既定）から取る。
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
    made = [node for node in ast.walk(main) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and is_attribute_of(node.value.func, "render", "Scene")]
    assert len(made) == 1 and [ast.unparse(arg) for arg in made[0].value.args] == ["pyxel", "data", "first.car", "first.track"]
    name = made[0].targets[0].id
    apps = [call for call in ast.walk(main) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "App"]
    tours = [call for call in ast.walk(main) if isinstance(call, ast.Call) and is_attribute_of(call.func, "tour", "run")]
    assert len(apps) == len(tours) == 1
    assert ast.unparse(apps[0].args[3]) == "start"  # アプリへは、渡された開始の指定だけを渡す（既定で埋めない。埋めると、タイトルが出ない）
    assert [node.lineno < made[0].lineno for node in ast.walk(main) if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) in ("start", "first")] == [True, True]
    assert isinstance(apps[0].args[2], ast.Name) and apps[0].args[2].id == name
    assert isinstance(tours[0].args[2], ast.Name) and tours[0].args[2].id == name
    init = app_method("__init__")
    assert [arg.arg for arg in init.args.args][:4] == ["self", "selected", "data", "scene"]
    # 巡回の口は、検証の口。Pyxelを始めた後に、柱と印つきで、場面を組む。
    tour_tree = ast.parse(TOUR_PY.read_text(encoding="utf-8"))
    run = next(node for node in tour_tree.body if isinstance(node, ast.FunctionDef) and node.name == "run")
    builds = [call for call in ast.walk(run) if isinstance(call, ast.Call) and is_attribute_of(call.func, "scene", "build")]
    starts = [call for call in ast.walk(run) if isinstance(call, ast.Call) and is_attribute_of(call.func, "pyxel", "init")]
    assert len(builds) == len(starts) == 1 and starts[0].lineno < builds[0].lineno
    probes = [keyword.value for keyword in builds[0].keywords if keyword.arg == "probes"]
    assert len(probes) == 1 and isinstance(probes[0], ast.Constant) and probes[0].value is True
