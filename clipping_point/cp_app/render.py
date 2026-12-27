"""3Dの場面。Pyxelの3D機能（pyxel.cube）に触れるのは、ここだけ。決まりは docs/design/overview.md の「描画」。

このモジュール自身は pyxel をimportしない。Pyxel（のモジュール）は、Scene の引数で受ける（cp_app/canvas_pyxel.py、cp_app/tour.py と同じ形）。
Pyxelの型に頼る物（ノードの子クラス）は、関数の中で作る。偽の Pyxel を渡して、テストできる（tests/test_render.py）。
形（頂点、三角形、色の役割の名）は、純Pythonの層が、数値として作る（cp_core の track、scenery、car_shape、camera）。ここは、それを Pyxel の物にするだけ。

座標の決まりは、2つある（cp_core/mesh.py の頭の注）。
  ロジックの座標  コース、地面、景観物（木の板の位置も）、カメラの目と注視点、車の位置、判定用の柱。to_cube() を通す（z の符号を反転し、三角形は頂点の順も入れ替える）
  模型の座標      車の模型と、模型に付ける印。そのまま渡す（反転も、入れ替えも、しない）。車の根のノードの変換の下に置く
z の反転と、頂点の順の入れ替えを書くのは、to_cube() の1か所だけ（ほかの所に書くと、打ち消し合って、鏡写しの絵が通る）。
車の姿勢は、描く口が、1つの値（cp_core/camera.py の CarPose）で受ける。車の根の変換は、位置（路面の高さつき）、向き、前後の傾き、左右の傾きの順
（car_transform）。傾きは、車の下の路面のもの。車の見た目（舵、車輪の回転、ブレーキランプ、車体の揺れ）も、描く口が、1つの値（cp_core/car_shape.py
の CarLook）で受ける。車体の変換（揺れ。body_transform）と、車輪の変換（位置、舵、回転。wheel_transform）は、どちらも、車の根の変換の下。

場面（Scene）のノード：
  根 ─ 塊ごとに2つのノード（近い版、遠い版） / 景観物ごとに1つのノード / 地面 / 柱（検証の口があるときだけ） /
       車ごとに、車の根（車の姿勢）─ 影、車体、車輪4つ、印（検証の口があるときだけ）
ノードは、足した順に描かれる。影は、もう描いてある面の色を塗り替える（貼る絵。decal）ので、コースの後、車体と車輪の前に置く。
車は、いつも1台だけを見せる。見せる車を替えるのは Scene.set_car(車の id)。車1台ぶんの物（SceneCar。車の根、形、半幅、車の色見本の絵、影、車体、車輪、印）は、
初めて見せるときに作って、覚えておく（多くて、表 cars の台数）。前の車は、根を隠すだけ（ノードを外さない。作り直さない）。車の値は、いつも、いまの1台
（Scene.car）から引く（ばらばらの属性に写すと、前の車の絵へ尾灯を塗る誤りが、絵にしか出ない）。
描く口は、1つ（Scene.draw）。ふだんの実描画も、判定用の実描画の4枚も、巡回の3Dの絵も、ここで描く。
  背景を写す（描くものに無ければ、黒で消す）→ カメラと車を置く → 見えない塊と景観物と、描かないものを隠す → 根の draw を1回（背景を消さない設定）
走行の絵が無い画面（メニュー）の、裏画面を黒で消すのも、ここ（Scene.clear）。呼ぶ側は、消す色を持たない。
視点は、名と、計算済みのカメラの位置と向き（cp_core/camera.py の CameraPose）で受ける。名（後方追従と、バンパー）は、視点ごとの
決まり（描くものの並び、背景の絵、車を隠す景観物を消すか）を引くためだけに使う。
カメラは、受けた値の所に置く（ここでは、計算しない）。アプリは、どちらも、映すもの（cp_core/shown.py の Shown）から渡す。画面の状態を持たない所（巡回とテスト）は、
Scene.pose() で作る。描く口と判定に、既定の視点は無い（渡し忘れを、黙って後方追従にしない）。
視点ごとに、カメラの値、ふだん描くもの（VIEW_LAYERS。バンパーでは、車を描かない）、背景の絵（画角で、1周の幅が違う）を、組むときに作る（View）。
後方追従では、カメラと車の間に来た景観物を隠す（壁ぎわで大きく横を向くと、カメラが壁の外へ出て、看板や柱が、車を隠すため）。
深度の記録は、draw の呼び出しごとに消える。3Dは、1回の呼び出しで描く。2Dの画面は、呼ぶ側が、この後に重ねる。
色は、256×256の1枚の色見本の絵（32色の矩形）を、三角形ごとに、矩形の中の1点をUVで指して出す。部品の中は、1色（模様は入れない）。
絵を貼るのは、景観物（看板の数字と、木）と、車輪の外を向く面だけ。景観物の絵は、色見本の絵の空きに描く（PICTURES）。
車の色は、別の絵（車の色見本の絵。32×32。車ごとに1枚。make_skin）から出す。面の名ごとの矩形と、車輪の面の絵を持つ。尾灯の矩形は、描くたびに、
点いた色か、消えた色で塗る（車ごとに点けるため）。判定用の印は、共用の色見本の絵のまま。
パレットを当てる所は apply_palette() の1か所（パレットの差し替え、陰影の表の作り直し、灯火の手直し）。巡回の口も、Scene.build() を通して、ここで当てる。

判定用の実描画（Scene.judge）は、検証の口（画面なしで回す口、巡回の口、ブラウザ版の外から渡す値）があるときだけ、結果を書く直前に呼ぶ。
裏画面とは別の絵へ、同じ描く口で4枚描いて、画素を数える（結果の形は tools/scene_reference.py の頭の注）。
  1枚目  背景と地面。空の役割の色の画素の数
  2枚目  1枚目＋コース（景観物も）。1枚目との、違う画素の数（コースの画素）
  3枚目  その視点で、ふだん描くもの（後方追従なら、2枚目＋車。バンパーなら、2枚目と同じ）。2枚目との、違う画素の数（車の画素）と、
         その中の、車体の色（表 cars の車の paint）ごとの画素の数（選んだ車が、本当に描かれているかを見るため）。
         呼ぶ側が渡した絵（ふだんの実描画の絵）との、違う画素を、2Dの描画命令の矩形の内と外に分ける
  4枚目  柱と印だけ。色ごとの画素の数と、重心の x
返す値には、受けた視点の名も入れる（合うかを決めるのは、道具の側）。
柱と印（陰影を切った、片面の板）は、build(probes=True) のときだけ作る。ふつうの起動では、柱も、印も、判定用の絵も、作らない。
判定の後は、柱と印を隠し、コースと車を、見える状態に戻す（途中で例外が出ても戻す）。
画素は、絵の data_ptr() でまとめて読む（1画素1バイト、左上から行ごと）。
描いた結果と、測った値は、世界（Sim）へ、何も戻さない。
"""
import zlib
from dataclasses import dataclass
from itertools import compress
from math import degrees, pi, sin

from cp_core import camera, car_shape, mesh, palette, scenery
from cp_core.track import build_track
from cp_core.vehicle import WHEELS
from cp_ui.canvas import SCREEN_H, SCREEN_W

# 描くもの（描く口の引数 layers に並べる名）。
BACKDROP, GROUND, TRACK, CAR, PROBES = "backdrop", "ground", "track", "car", "probes"
LAYERS = (BACKDROP, GROUND, TRACK, CAR, PROBES)
# 視点の名と、その視点の、ふだんの実描画で描くもの。バンパーの目は、車体の中にあるので、車（影も）を描かない。
VIEW_LAYERS = {
    camera.CHASE: (BACKDROP, GROUND, TRACK, CAR),
    camera.BUMPER: (BACKDROP, GROUND, TRACK),
}
ASPECT = SCREEN_W / SCREEN_H  # 画面の縦横比。画面の左右の外の塊を、隠すため
CLEAR_COL = palette.BLACK  # 背景を写さないとき（判定用の4枚目）に、描き先を消す色。柱と印の色とは、違う色
# 色見本の絵。256×256の1枚に、32色を、8列で、1色 SWATCH_PX 角の矩形に並べる（UVは、0〜1に切り詰められ、繰り返せない。試作の記録）。
SWATCH_IMAGE_PX = 256
SWATCH_COLUMNS = 8
SWATCH_PX = SWATCH_IMAGE_PX // SWATCH_COLUMNS
NEAR_NAME, FAR_NAME = "chunk", "chunk_far"  # 塊のノードの名。近い版と、遠い版
# 地面（コースの外の、遠い地面の色の板）。高さは、コースの表が決める（Track.mesh_ground_y。コースのいちばん低い所より、少し低い）。
# 試作の実測では、0.02〜0.2 m 低い板と、コースの間に、深度の競り合いは出ない。
GROUND_NAME = "ground"
# 割り切り：地面は、コースを囲む範囲（塊の外接の箱に、カメラの奥を足した範囲）を、同じ大きさの四角（コースの mesh の ground_tile_m）に割った板。
# 視点から遠い所も、同じ大きさ。見直す時：三角形の線（tools/budgets.json の scene_triangles_max）に、余りが無くなったとき。

# 色見本の絵の下半分の空きに描く、景観物の絵。{名: (左, 上, 幅, 高さ)}（画素）。名は cp_core/scenery.py の kind。絵どうしは、離して置く。
SIGN_DOT_PX = 4  # 看板の数字の、点1つの大きさ（画素）
PICTURES = {
    **{
        kind: (left, SWATCH_IMAGE_PX // 2, (len(rows[0]) + 2) * SIGN_DOT_PX, (len(rows) + 2) * SIGN_DOT_PX)
        for left, (kind, rows) in zip((0, 48), scenery.SIGN_DOTS.items())
    },
    scenery.TREE: (96, SWATCH_IMAGE_PX // 2, 32, 48),
}
# 木（針葉樹）の絵。幹と、枝葉（TREE_ROW_PX 画素ごとの行の、幅の半分。3行ごとに、1段）。枝葉は暗い緑で、各段の下の2行だけ、左の端に、明るい緑を重ねる。
TREE_ROW_PX = 3
TREE_CROWN = (2, 4, 6, 8, 5, 8, 11, 7, 10, 13, 9, 12, 15)
TREE_LIT_ROWS = (2, 3, 5, 6, 8, 9, 11, 12)
TREE_RECTS = (
    (14, 38, 4, 10, palette.TRUNK),
    *((16 - half, TREE_ROW_PX * row, 2 * half, TREE_ROW_PX, palette.LEAF_DARK) for row, half in enumerate(TREE_CROWN)),
    *((16 - TREE_CROWN[row], TREE_ROW_PX * row, TREE_CROWN[row] // 2, TREE_ROW_PX, palette.GRASS_MID) for row in TREE_LIT_ROWS),
)
SPRITE_SPOTS = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0))  # カメラを向く板の、4隅の、絵の中の位置（左上、右上、左下、右下の順。Pyxelの3Dの決まり）
# 車の色見本の絵（車ごとに1枚）。上に、面の名（car_shape.FACES の順）ごとの、SKIN_FACE_PX 角の矩形。左下に、車輪の外を向く面の絵。
SKIN_IMAGE_PX, SKIN_FACE_PX = 32, 4
SKIN_COLUMNS = SKIN_IMAGE_PX // SKIN_FACE_PX
SKIN_PICTURES = {car_shape.WHEEL_FACE: (0, SKIN_IMAGE_PX // 2, len(car_shape.WHEEL_DOTS[0]), len(car_shape.WHEEL_DOTS))}  # {名: (左, 上, 幅, 高さ)}（画素）
SHADOW_NAME, BODY_NAME, WHEEL_NAME = "shadow", "body", "wheel"  # 車のノードの名
TWO_PI = 2.0 * pi
NONZERO_TO_ONE = bytes([0] + [1] * 255)  # 色の番号の差（0は同じ）を、「違う＝1」に直す表


# --- 座標の変換。z の反転と、頂点の順の入れ替えを書くのは、ここだけ ---
def to_cube(points, triangles=()) -> tuple:
    """ロジックの座標の形を、Pyxelの3Dの座標の形にする。返すのは (点の並び, 三角形の並び)。

    points は、ロジックの座標の点 ((x, y, z), …)。triangles は、頂点の番号の3つ組 ((a, b, c), …)。
    z の符号を反転する（Pyxelの3Dは右手系。反転しないと、左右が鏡写しになる）。反転で、面の向きが裏返るので、三角形は、頂点の順も入れ替える。
    コースのメッシュ、地面、判定用の柱（点と三角形）、車の位置、カメラの目と注視点（点だけ）が、ここを通る。
    模型の座標の形（車の模型と、模型に付ける印）は、通さない。
    """
    return tuple((x, y, -z) for x, y, z in points), tuple((a, c, b) for a, b, c in triangles)


def car_transform(cube, car: camera.CarPose):
    """車の根のノードの変換。車の姿勢（ロジックの座標）から：位置へ移す → 向き → 前後の傾き → 左右の傾き。

    模型は、鼻先が +X、上が +Y、右が +Z。だから、前が高い（pitch が正）は、+X を +Y の側へ回す rotate_z の正、左が高い（roll が正）は、
    右の +Z を下へ回す rotate_x の正。向きは rotate_y の正。3つとも、符号は、そのまま。
    """
    (place,), _ = to_cube(((car.x, car.y, car.z),))
    turned = cube.Mat4.from_translation(cube.Vec3(*place)).rotate_y(degrees(car.heading))
    return turned.rotate_z(degrees(car.pitch)).rotate_x(degrees(car.roll))


def body_transform(cube, look: car_shape.CarLook, pivot_y: float):
    """車体のノードの変換（車体の揺れ。車の根の変換の下）。模型の座標。符号は、car_transform() と同じで、そのまま。

    揺れの中心は、車の真ん中の、高さ pivot_y（車軸の高さ）。車の下の端を中心にすると、左右の揺れで、車体の側面が横へ動いて、車輪の外の面を隠す。
    """
    swung = cube.Mat4.from_translation(cube.Vec3(0.0, pivot_y, 0.0)).rotate_z(degrees(look.pitch)).rotate_x(degrees(look.roll))
    return swung.translate(cube.Vec3(0.0, -pivot_y, 0.0))


def wheel_transform(cube, look: car_shape.CarLook, center: tuple, front: bool):
    """車輪1つのノードの変換（車の根の変換の下）：位置 → 舵（前輪だけ）→ 左の車輪は裏返す → 回転。模型の座標。

    舵は、左が正。上から見て、前の縁が、左（−Z）へ動く rotate_y の正。車輪の形は、外を向く面が +Z なので、左の車輪は、半回転させて置く。
    前へ回る向きは、上の縁が、前（+X）へ動く向き：右の車輪では rotate_z の負、裏返した左の車輪では、正。
    """
    placed = cube.Mat4.from_translation(cube.Vec3(*center))
    if front:
        placed = placed.rotate_y(degrees(look.steer))
    if center[2] < 0.0:
        return placed.rotate_y(180.0).rotate_z(degrees(look.spin))
    return placed.rotate_z(-degrees(look.spin))


# --- パレット。当てるのは、ここだけ ---
def apply_palette(pyxel, colors: palette.Palette):
    """パレットを当てる。パレットの差し替え、陰影の表の作り直し、灯火の手直し。返すのは、陰影の表（Shading）。

    pyxel.init の後に呼ぶ。陰影で暗くしない色（colors.unshaded。灯火）は、陰影の表の、その番号の行を、全部の段で元の色にする。
    """
    cube = pyxel.cube
    pyxel.colors[:] = list(colors.colors)
    shading = cube.Shading(pyxel.colors)
    for col in colors.unshaded:
        for level in range(cube.Shading.LEVEL_COUNT):
            shading[col, level] = (col, col)
    return shading


# --- 色見本の絵と、UV ---
def swatch_uv(col: int) -> tuple:
    """色見本の絵の、色の番号 col の矩形の、中心の UV。"""
    cell_u, cell_v = col % SWATCH_COLUMNS, col // SWATCH_COLUMNS
    return (cell_u * SWATCH_PX + SWATCH_PX // 2) / SWATCH_IMAGE_PX, (cell_v * SWATCH_PX + SWATCH_PX // 2) / SWATCH_IMAGE_PX


def make_swatches(pyxel):
    """色見本の絵。256×256の1枚。上半分に、32色の矩形。下半分の空きに、景観物の絵（PICTURES）。"""
    image = pyxel.Image(SWATCH_IMAGE_PX, SWATCH_IMAGE_PX)
    image.cls(palette.BLACK)
    for col in range(palette.COLOR_COUNT):
        image.rect(col % SWATCH_COLUMNS * SWATCH_PX, col // SWATCH_COLUMNS * SWATCH_PX, SWATCH_PX, SWATCH_PX, col)
    paint_pictures(image)
    return image


# --- 色見本の絵の空き（下半分）に描く、景観物の絵 ---
def picture_uv(name: str, spots) -> tuple:
    """絵 name（PICTURES の鍵）の中の位置の並び（横と縦。0〜1。左上が (0, 0)）の、UV。((u, v), …)。

    絵の端では、いちばん外の画素の中心を指す（隣の絵の色を、拾わない）。
    """
    return _spots_uv(PICTURES[name], spots, SWATCH_IMAGE_PX)


def _spots_uv(place: tuple, spots, image_px: int) -> tuple:
    """image_px 角の絵の中の、矩形 place（左, 上, 幅, 高さ）の中の位置の並びの、UV。"""
    x, y, w, h = place
    return tuple(((x + 0.5 + across * (w - 1)) / image_px, (y + 0.5 + down * (h - 1)) / image_px) for across, down in spots)


def paint_pictures(image) -> None:
    """看板の数字と、木を、色見本の絵の空きに描く。木のまわりは、番号0（黒）のまま（描くときに、抜く色）。"""
    back, ink = palette.number(scenery.SIGN_BACK_ROLE), palette.number(scenery.SIGN_INK_ROLE)
    for kind, rows in scenery.SIGN_DOTS.items():
        left, top, width, height = PICTURES[kind]
        image.rect(left, top, width, height, back)
        for down, row in enumerate(rows, start=1):  # まわりの1マスは、余白
            for across, dot in enumerate(row, start=1):
                if dot == "#":
                    image.rect(left + across * SIGN_DOT_PX, top + down * SIGN_DOT_PX, SIGN_DOT_PX, SIGN_DOT_PX, ink)
    left, top, _, _ = PICTURES[scenery.TREE]
    for x, y, w, h, col in TREE_RECTS:
        image.rect(left + x, top + y, w, h, col)


# --- 車の色見本の絵（車ごとに1枚）と、UV ---
def _skin_cell(face: str) -> tuple:
    """車の色見本の絵の、面の名 face の矩形の、左上（画素）。知らない名は ValueError。"""
    index = car_shape.FACES.index(face)
    return index % SKIN_COLUMNS * SKIN_FACE_PX, index // SKIN_COLUMNS * SKIN_FACE_PX


def paint_face(skin, face: str, role: str) -> None:
    """車の色見本の絵の、面の名 face の矩形を、色の役割 role の色で塗る。"""
    skin.rect(*_skin_cell(face), SKIN_FACE_PX, SKIN_FACE_PX, palette.number(role))


def make_skin(pyxel, paint: str):
    """車の色見本の絵。面の名ごとの矩形（車体の色は paint）と、車輪の外を向く面の絵。尾灯は、消えた色。"""
    skin = pyxel.Image(SKIN_IMAGE_PX, SKIN_IMAGE_PX)
    skin.cls(palette.BLACK)
    for face in car_shape.FACES:
        paint_face(skin, face, paint if face == car_shape.PAINT else car_shape.FACE_ROLES[face])
    left, top, _, _ = SKIN_PICTURES[car_shape.WHEEL_FACE]
    for down, row in enumerate(car_shape.WHEEL_DOTS):
        for across, dot in enumerate(row):
            skin.rect(left + across, top + down, 1, 1, palette.number(car_shape.WHEEL_DOT_ROLES[dot]))
    return skin


def _skin_uvs(part: mesh.MeshPart) -> tuple:
    """車の部品の、頂点ごとの UV（車の色見本の絵の中）。絵を貼る部品（車輪の外を向く面）は、絵の中の位置。ほかは、面の名の矩形の中心。

    共用の色見本の絵の UV（_part_uvs）とは、別の並び。取り違えると、どの面も、車の絵の、違う矩形を指す（車が、真っ黒になる）。
    """
    if part.picture:
        return _spots_uv(SKIN_PICTURES[part.picture], part.spots, SKIN_IMAGE_PX)
    x, y = _skin_cell(part.name)
    return (((x + SKIN_FACE_PX // 2) / SKIN_IMAGE_PX, (y + SKIN_FACE_PX // 2) / SKIN_IMAGE_PX),) * len(part.vertices)


# --- 背景 ---
# 割り切り：背景は、空の4色の帯（等しい高さ）と、式で作った山並み2本だけの、仮の絵（雲も、景色の形も無い）。絵の高さと、山並みの値は、パレットの
# 項目が持つ（時間帯と一緒に変わる）。波の重ね方の係数だけは、この絵の作り方の一部として、ここに置く。見直す時：時間帯を足すとき（昼と薄曇り）。
def ridge_heights(period_px: int, ridge: palette.Ridge) -> list:
    """山並み1本の、列ごとの高さ（画素）。幅 period_px で、ちょうど1周する（波の数が整数なので、継ぎ目が、つながる）。"""
    low, span, waves, (first, second, third) = ridge
    heights = []
    for x in range(period_px):
        angle = TWO_PI * x / period_px
        wave = 0.5 + 0.30 * sin(waves * angle + first) + 0.15 * sin(2 * waves * angle + second) + 0.05 * sin(5 * waves * angle + third)
        heights.append(low + int(span * wave))
    return heights


def make_backdrop(pyxel, period_px: int, colors: palette.Palette):
    """背景の絵（空の4色の帯と、山並み2本）。幅は、向きの1周ぶん（period_px）。高さと山並みは、パレットの項目の値で、下の端が、地平線。

    視点ごとに、起動時に1度作る（画角が違うと、幅が違う）。写すときに、カメラの向きで、横にずらす（Scene.draw）。
    """
    rows = colors.backdrop_rows
    image = pyxel.Image(period_px, rows)
    bands = len(palette.SKY)
    for index, col in enumerate(palette.SKY):  # 上（天頂の側）から、下（地平線の側）へ
        top, bottom = rows * index // bands, rows * (index + 1) // bands
        image.rect(0, top, period_px, bottom - top, col)
    for col, ridge in zip(palette.MOUNTAINS, colors.ridges):  # 遠い尾根、近い尾根の順
        for x, height in enumerate(ridge_heights(period_px, ridge)):
            image.rect(x, rows - height, 1, height, col)
    return image


# --- 形（数値）を、Pyxelの3Dの物にする ---
def _part_uvs(part: mesh.MeshPart) -> tuple:
    """部品の、頂点ごとの UV。絵を貼る部品（picture がある）は、絵の中の位置。ほかは、どの頂点も、色の矩形の中心（部品の中は、1色）。"""
    return picture_uv(part.picture, part.spots) if part.picture else (swatch_uv(palette.number(part.role)),) * len(part.vertices)


def _primitive(cube, shapes):
    """形の並び [(頂点, 三角形, 頂点ごとの UV), …]（Pyxelの3Dの座標）を、1つの Primitive にする。裏の面は、捨てる。

    頂点は、形ごとに共有する。法線は、面ごと。
    """
    positions, indices, uvs = [], [], []
    for vertices, triangles, spots in shapes:
        base = len(positions) // 3
        for vertex, spot in zip(vertices, spots, strict=True):
            positions += vertex
            uvs += spot
        for a, b, c in triangles:
            indices += (base + a, base + b, base + c)
    primitive = cube.Primitive(cube.Primitive.MODE_TRIANGLES, positions, indices, uvs=uvs, cull=cube.Primitive.CULL_BACK)
    primitive.compute_normals()
    return primitive


def logic_primitive(cube, parts):
    """ロジックの座標の部品（cp_core.mesh の MeshPart。コース、地面、景観物、柱）を、Primitive にする。to_cube() を通す。"""
    return _primitive(cube, [(*to_cube(part.vertices, part.triangles), _part_uvs(part)) for part in parts])


def model_primitive(cube, parts, uvs_of=_part_uvs):
    """模型の座標の部品（車の模型と、模型に付ける印）を、Primitive にする。そのまま渡す（反転も、頂点の順の入れ替えも、しない）。

    uvs_of は、部品の UV を作る関数。省けば、共用の色見本の絵（印）。車の部品は、車の色見本の絵の _skin_uvs。
    """
    return _primitive(cube, [(part.vertices, part.triangles, uvs_of(part)) for part in parts])


def ground_part(chunks, margin_m: float, height_m: float, tile_m: float) -> mesh.MeshPart:
    """地面の板。塊の外接の箱に、margin_m（カメラの奥）を足した範囲を、tile_m までの四角に割る。高さは height_m。ロジックの座標。上を向く。"""
    low_x = min(chunk.center[0] - chunk.radius for chunk in chunks) - margin_m
    high_x = max(chunk.center[0] + chunk.radius for chunk in chunks) + margin_m
    low_z = min(chunk.center[1] - chunk.radius for chunk in chunks) - margin_m
    high_z = max(chunk.center[1] + chunk.radius for chunk in chunks) + margin_m
    columns = max(1, int((high_x - low_x) / tile_m + 0.999))
    rows = max(1, int((high_z - low_z) / tile_m + 0.999))
    step_x, step_z = (high_x - low_x) / columns, (high_z - low_z) / rows
    vertices = [(low_x + step_x * i, height_m, low_z + step_z * k) for k in range(rows + 1) for i in range(columns + 1)]
    triangles = []
    across = columns + 1
    for k in range(rows):
        for i in range(columns):
            a, b = k * across + i, (k + 1) * across + i
            triangles += mesh.quad(a, b, b + 1, a + 1)  # (b−a)×(c−a) が、上（+y）を向く順
    return mesh.MeshPart(GROUND_NAME, palette.ROLES[palette.FAR_GROUND], tuple(vertices), tuple(triangles))


def _plain_node_type(cube):
    """陰影を切って描くノードの型（柱と印、看板、木）。Pyxelの型（Node）に頼るので、関数の中で作る。"""

    class PlainNode(cube.Node):
        """持っている形と、カメラを向く板を、陰影を切って、そのつど描く。変換は、親のノードの変換の下（自分の変換は、動かさない）。"""

        def __init__(self, swatches) -> None:
            super().__init__()
            self.swatches = swatches
            self.primitives = []  # 描く形（Primitive）。柱は、描くたびに作り直す
            self.sprites = []  # カメラを向く板 (真ん中の位置, 4隅の UV（左上、右上、左下、右下）, 幅, 高さ)。位置は、Pyxelの3Dの座標

        def on_draw(self) -> None:
            self.shaded(False)
            for primitive in self.primitives:
                self.prim(cube.Mat4.IDENTITY, primitive, self.swatches)
            for position, uvs, width, height in self.sprites:
                self.sprite(position, self.swatches, uvs, width, height, colkey=palette.BLACK)

    return PlainNode


def _shadow_node(cube):
    """車の影のノード。もう描いてある面（路面、縁石、グラベル、芝）の色を、楕円の形に、市松で黒く塗り替える（貼る絵）。深度は、変えない。

    車の根の下に置くので、路面の傾きに、車と一緒に傾く。車体の揺れは、掛からない。楕円は、三角形の数に数えない（Pyxelが、描くときに作る）。
    """

    class ShadowNode(cube.Node):
        def on_draw(self) -> None:
            self.shaded(False)
            self.decal(car_shape.SHADOW_REACH_M)
            self.dither(car_shape.SHADOW_DITHER)
            flat = cube.Mat4.from_translation(cube.Vec3(0.0, car_shape.SHADOW_LIFT_M, 0.0)).rotate_x(-90.0)  # 楕円は、縦の面。上を向くように寝かせる
            self.elli(flat, car_shape.SHADOW_LENGTH_M, car_shape.SHADOW_WIDTH_M, palette.BLACK)
            self.dither(1.0)
            self.decal()

    node = ShadowNode()
    node.name = SHADOW_NAME
    return node


# --- 画素を数える計算。Pyxelに触れない ---
def read_pixels(image) -> bytes:
    """画像の全部の画素を、まとめて読む。1画素1バイト（色の番号）、左上から行ごと。"""
    pixels = bytes(image.data_ptr())
    if len(pixels) != image.width * image.height:
        raise RuntimeError(f"data_ptr() gave {len(pixels)} bytes for a {image.width}x{image.height} image")
    return pixels


def _difference(first: bytes, second: bytes) -> bytes:
    """2枚の絵の、画素ごとの差（同じ色なら0）。"""
    if len(first) != len(second):
        raise ValueError(f"pictures differ in size ({len(first)} and {len(second)} pixels)")
    return (int.from_bytes(first, "little") ^ int.from_bytes(second, "little")).to_bytes(len(first), "little")


def count_diff(first: bytes, second: bytes) -> int:
    """2枚の絵の、色が違う画素の数。"""
    mixed = _difference(first, second)
    return len(mixed) - mixed.count(0)


def changed_pixels(first: bytes, second: bytes) -> bytes:
    """2枚の絵の、色が違う画素の、2枚目の色だけを、順に並べたもの。"""
    return bytes(compress(second, _difference(first, second)))


def split_diff(first: bytes, second: bytes, width: int, rects) -> tuple:
    """2枚の絵の、色が違う画素を、矩形の内と外に分けて数える。返すのは (内の数, 外の数)。

    rects は (x, y, w, h) の並び（2Dの描画命令の矩形）。重なっていても、画素は1度だけ数える。絵の外へ出た分は、切り詰める。
    """
    changed = _difference(first, second).translate(NONZERO_TO_ONE)
    if width < 1 or len(changed) % width:
        raise ValueError(f"pictures of {len(changed)} pixels are not {width} wide")
    height = len(changed) // width
    covered = bytearray(len(changed))
    for x, y, w, h in rects:
        left, right = max(x, 0), min(x + w, width)
        if left >= right:
            continue
        for row in range(max(y, 0), min(y + h, height)):
            covered[row * width + left:row * width + right] = b"\x01" * (right - left)
    inside = (int.from_bytes(changed, "little") & int.from_bytes(covered, "little")).bit_count()
    return inside, len(changed) - changed.count(0) - inside


def color_centroid(pixels: bytes, width: int, col: int) -> tuple:
    """色 col の画素の (数, 重心の x（0.1画素の単位の整数。四捨五入）)。1つも無ければ (0, 0)。整数だけで計算する。"""
    count = total_x = 0
    for start in range(0, len(pixels), width):
        row = pixels[start:start + width]
        hits = row.count(col)
        if not hits:
            continue
        count += hits
        at = row.find(col)
        while at >= 0:
            total_x += at
            at = row.find(col, at + 1)
    return count, (20 * total_x + count) // (2 * count) if count else 0


@dataclass(frozen=True)
class View:
    """場面が持つ、視点1つぶんの物。作るのは Scene.build()。"""

    spec: camera.CameraSpec  # カメラの値
    layers: tuple  # ふだんの実描画で描くもの（VIEW_LAYERS）
    backdrop: object  # 背景の絵（pyxel.Image）。幅は、この視点の画角での、向きの1周ぶん


@dataclass(frozen=True)
class SceneCar:
    """場面が持つ、車1台ぶんの物。作るのは Scene._build_car()。車ごとに1度だけ作る。"""

    car_id: str  # 車の id
    shape: car_shape.CarShape  # 車の形
    half_width: float  # 車の半幅（m）。車を隠す景観物を決めるため
    root: object  # 車の根のノード（車の姿勢）。見せない車は、ここを隠す（子も、描かれない）
    skin: object  # 車の色見本の絵（pyxel.Image）。描くたびに、尾灯を塗る
    shadow: object  # 影のノード
    body: object  # 車体のノード
    wheels: tuple  # 車輪の (ノード, 中心の位置, 前輪か)
    marks: object  # 判定用の印のノード。検証の口が無ければ None

    @property
    def nodes(self) -> tuple:
        """ふだん描くノード（影、車体、車輪）。"""
        return (self.shadow, self.body, *(node for node, _, _ in self.wheels))


class Scene:
    """3Dの場面。作るのは main()。Pyxelの物は、build() で作る（pyxel.init の後に呼ぶ）。"""

    def __init__(self, pyxel, data, car_id: str, track_id: str) -> None:
        """car_id は、始めに見せる車。後から替えるのは set_car()。"""
        self.pyxel = pyxel  # Pyxel（のモジュール）。3Dの口は pyxel.cube
        self.data = data  # 読み込んだ定義（cp_core.datadefs の GameData）。引くのは、build() の中と、車を初めて見せるときだけ
        self.first_car_id, self.track_id = car_id, track_id
        self.cars = {}  # 車の id → 作った車（SceneCar）
        self.car = None  # いま見せている車（SceneCar）
        self.built = False
        self.probes = False  # 判定用の柱と印を、作るか
        self.stats = {}  # 場面を組んだときの数（三角形の数、塊の数）と、直近に描いた数、描いた三角形の最大。見た目と検証のためのもの。世界へは渡さない

    # --- 組む ---
    def build(self, probes: bool = False, clock=None) -> None:
        """場面を組む。pyxel.init の後に、1度だけ呼ぶ。パレットを当て、色見本の絵、背景の絵、ノードを作る。

        probes が True のとき（検証の口があるとき）だけ、判定用の柱と印と、判定用の絵を作る。
        clock は、実時間（秒）を返す関数（呼ぶ側が渡す。ここでは、時計を読まない）。あれば、メッシュ用の数値を作る時間と、
        場面を組む時間と、直近に作った車1台ぶんの時間（ms）を、stats に入れる（報告のための値）。
        """
        if self.built:
            raise RuntimeError("the scene is already built")
        pyxel, cube, data = self.pyxel, self.pyxel.cube, self.data
        self.probes, self.clock = probes, clock
        started_s = clock() if clock is not None else 0.0
        self.palette = palette.palette_from_entry(data.entry("palettes", palette.EVENING))
        course = data.entry("tracks", self.track_id)
        self.track = build_track(course)  # 世界と同じ表（同じ中身の項目からは、同じ表が返る）
        self.paints = tuple(dict.fromkeys(data.entry("cars", ident)["shape"]["paint"] for ident in data.ids("cars")))  # 判定で数える、車体の色の役割
        self.shading = apply_palette(pyxel, self.palette)
        self.swatches = make_swatches(pyxel)
        self.views = {name: self._build_view(name) for name in VIEW_LAYERS}  # 視点の名 → 視点1つぶんの物
        # 根。陰影の表と、カメラを持つ。カメラは、描き先を消さない（先に写した背景が、残る）。
        self.root = cube.Node()
        self.root.shading = self.shading
        self.camera = cube.Camera()
        self.camera.clear_color = None
        self.root.camera = self.camera
        self.plain_node = _plain_node_type(cube)  # 陰影を切って描くノードの型
        # 地面と、塊ごとのノードと、景観物（ロジックの座標の形）。
        mesh_started_s = clock() if clock is not None else 0.0
        chunks, ground_y = self.track.mesh_chunks(), self.track.mesh_ground_y()
        ground = ground_part(chunks, max(view.spec.far for view in self.views.values()), ground_y, self.track.mesh_ground_tile)
        items = scenery.place(course["scenery"], self.track, ground_y)
        mesh_s = clock() - mesh_started_s if clock is not None else 0.0
        # 塊ごとに、近い版と遠い版の、2つのノード。描くたびに、多くて、どちらか1つを見せる（show）。
        self.chunks = [
            (chunk, self._add(self.root, logic_primitive(cube, chunk.parts), NEAR_NAME), self._add(self.root, logic_primitive(cube, chunk.far_parts), FAR_NAME))
            for chunk in chunks
        ]
        self.scenery = [(item, self._add_scenery(item)) for item in items]
        # 地面は、コースと景観物の後。地面の板は、画面の下半分いっぱいに広がり、その大部分は、コースに隠れる。先に描くと、塗ってから塗りつぶされる。後に描けば、
        # 隠れる画素は、深度の判定で飛ばされる（段1の仕上げの実測。実描画の3Dの時間が、約11%減った。絵の違いは、1周5,160の見え方のうち55で、多くて2画素）。
        self.ground = self._add(self.root, logic_primitive(cube, [ground]), GROUND_NAME)
        self.stats = {
            "chunks": len(chunks), "track_triangles": sum(chunk.triangle_count for chunk in chunks),
            "far_triangles": sum(chunk.far_triangle_count for chunk in chunks),
            "scenery": len(items), "scenery_triangles": sum(item.triangle_count for item in items),
            "ground_triangles": ground.triangle_count,
        }
        if probes:
            self._build_probes()
        self.set_car(self.first_car_id)  # 車の根は、コースと景観物の後（影が、もう描いてある面を塗り替えるため）
        if clock is not None:
            self.stats["mesh_ms"], self.stats["build_ms"] = round(mesh_s * 1000.0, 3), round((clock() - started_s) * 1000.0, 3)
        self.built = True

    def _build_view(self, name: str) -> View:
        """視点1つぶんの物を作る。カメラの値は、表 cameras の、視点の名と同じ id の項目。背景の絵の幅は、その画角で決まる。"""
        spec = camera.spec_from_entry(self.data.entry("cameras", name))
        return View(spec, VIEW_LAYERS[name], make_backdrop(self.pyxel, camera.backdrop_period_px(spec.fov_deg, SCREEN_H), self.palette))

    def _add(self, parent, primitive, name: str, image=None):
        """形1つのノードを作って、parent の下に置く。image は、UV が指す絵（省けば、共用の色見本の絵）。

        動かすときは、返したノードの transform に書く。from_mesh() が返すのは、形のノードを1つ持つ包みで、Mesh へ渡す変換は、中のノードに
        入る（実物で確かめた）。Mesh の側は、いつも動かない変換にする（両方に書くと、二重に掛かる）。
        """
        cube = self.pyxel.cube
        node = cube.Node.from_mesh(cube.Mesh([primitive], [cube.Mat4.IDENTITY], [-1], [name], self.swatches if image is None else image))
        parent.add_child(node)
        return node

    def set_car(self, car_id: str) -> None:
        """見せる車を、car_id の車に替える。build() の後に呼ぶ。初めての車だけ、作る。いま見せている車なら、何も変わらない。無い id は KeyError。

        作った車は、覚えておく。見せない車は、根を隠すだけにする（ノードを外さない。作り直さない）。
        """
        if car_id not in self.cars:
            started_s = self.clock() if self.clock is not None else 0.0
            self.cars[car_id] = self._build_car(car_id)
            if self.clock is not None:
                self.stats["car_ms"] = round((self.clock() - started_s) * 1000.0, 3)
        self.car = self.cars[car_id]
        for car in self.cars.values():
            car.root.visible = car is self.car
        self.stats["car_triangles"] = self.car.shape.triangle_count

    def _build_car(self, car_id: str) -> SceneCar:
        """車1台ぶんの物を作って、場面に足す（模型の座標の形）。車の根（車の姿勢）の下に、影、車体、車輪4つ。車輪は、車体の子にしない（揺れで、浮かない）。

        影は、最初の子にする（コースの後、車体と車輪の前に描かれる）。後ろに置くと、車輪と裾の下の方にも、影の網目が付く。
        印（検証の口があるときだけ）は、最後の子。
        """
        cube, entry = self.pyxel.cube, self.data.entry("cars", car_id)
        shape = car_shape.build_car_shape(entry)
        skin = make_skin(self.pyxel, shape.paint)
        root, shadow, marks = cube.Node(), _shadow_node(cube), None
        root.add_child(shadow)
        body = self._add(root, model_primitive(cube, shape.body, _skin_uvs), BODY_NAME, skin)
        wheel = model_primitive(cube, shape.wheel, _skin_uvs)  # 1つの形を、4輪で共有する
        wheels = tuple(
            (self._add(root, wheel, WHEEL_NAME, skin), center, name.startswith("front")) for name, center in zip(WHEELS, shape.wheel_centers, strict=True)
        )
        if self.probes:
            marks = self.plain_node(self.swatches)
            marks.primitives = [model_primitive(cube, car_shape.mark_parts())]
            marks.visible = False
            root.add_child(marks)
        self.root.add_child(root)
        return SceneCar(car_id, shape, float(entry["body"]["half_width_m"]), root, skin, shadow, body, wheels, marks)

    def _add_scenery(self, item: scenery.Item):
        """景観物1つのノードを作って、根の下に置く。ゲートは、ふつうの形（陰影あり）。看板は、数字が読めるように、木は、向きで色が変わらないように、
        陰影を切って描く。木は、いつもカメラを向く板。位置は、ロジックの座標なので、どれも to_cube() を通す。"""
        cube = self.pyxel.cube
        if item.kind == scenery.GATE:
            return self._add(self.root, logic_primitive(cube, item.parts), item.kind)
        node = self.plain_node(self.swatches)
        node.name = item.kind
        if item.parts:
            node.primitives = [logic_primitive(cube, item.parts)]
        if item.sprite is not None:
            (place,), _ = to_cube((item.sprite.position,))
            node.sprites = [(cube.Vec3(*place), picture_uv(item.sprite.picture, SPRITE_SPOTS), item.sprite.width, item.sprite.height)]
        self.root.add_child(node)
        return node

    def _build_probes(self) -> None:
        """判定用の柱と、判定用の絵を作る。検証の口があるときにだけ呼ぶ（ふつうの起動では、作らない）。

        柱は、ロジックの座標。根の下に置き、形は、描くたびに、車の姿勢から作り直す。印は、模型の座標で、車ごとに、車の根の変換の下に置く（_build_car()）。
        """
        self.pillars = self.plain_node(self.swatches)
        self.root.add_child(self.pillars)
        self.pillars.visible = False
        self.scratch = self.pyxel.Image(SCREEN_W, SCREEN_H)  # 判定用の絵。裏画面とは別の、同じ大きさの絵

    # --- 描く ---
    def pose(self, view: str, car: camera.CarPose) -> camera.CameraPose:
        """視点 view（名）の、カメラの位置と向き。車の姿勢（ロジックの座標）から。無い名は KeyError。画面の状態を持たない所（巡回、テスト）が、draw() へ渡す値を作る口。"""
        return camera.view_pose(self.views[view].spec, car)

    def _hides_car(self, item: scenery.Item, view: str, pose: camera.CameraPose, car: camera.CarPose) -> bool:
        """景観物 item が、後方追従のカメラと車の間に来て、車を隠すか。道の上をまたぐ物（ゲートの梁）は、いつも偽。バンパーでは、車を描かないので、いつも偽。"""
        return view == camera.CHASE and not item.over_road and camera.blocks_car(pose, car, *item.center, item.radius, self.car.half_width)

    def show(self, layers, view: str, pose: camera.CameraPose, car: camera.CarPose) -> None:
        """描くもの（layers）だけを、見える状態にする。塊は、カメラから見えないものも隠し、見えるものは、距離で、近い版か遠い版の1つだけを見せる。
        景観物は、コースの層に入る（判定の2枚目にも描かれ、車の画素に混ざらない）。塊と同じ決まりで、見えないものを隠し、車を隠すものも、隠す。
        どれも、毎回、カメラと車の位置だけで決める（前の呼び出しを、覚えない）。"""
        self.ground.visible = GROUND in layers
        drawn = self.stats["ground_triangles"] if GROUND in layers else 0
        shown = near_shown = scenery_shown = 0
        for item, node in self.scenery:
            seen = TRACK in layers and camera.chunk_visible(pose, *item.center, item.radius, ASPECT)
            node.visible = seen and not self._hides_car(item, view, pose, car)
            if node.visible:
                scenery_shown += 1
                drawn += item.triangle_count
        for chunk, near_node, far_node in self.chunks:
            place = (pose, chunk.center[0], chunk.center[1], chunk.radius)
            visible = TRACK in layers and camera.chunk_visible(*place, ASPECT)
            near = camera.chunk_near(*place, self.track.mesh_near)
            near_node.visible, far_node.visible = visible and near, visible and not near
            if visible:
                shown += 1
                near_shown += near
                drawn += chunk.triangle_count if near else chunk.far_triangle_count
        for node in self.car.nodes:
            node.visible = CAR in layers
        if CAR in layers:
            drawn += self.car.shape.triangle_count
        if self.probes:
            self.car.marks.visible = self.pillars.visible = PROBES in layers
        self.stats["chunks_drawn"], self.stats["chunks_near"], self.stats["scenery_drawn"] = shown, near_shown, scenery_shown
        self.stats["triangles_drawn"] = drawn
        self.stats["triangles_max"] = max(drawn, self.stats.get("triangles_max", 0))  # 組んでから、いちばん多く描いた数（道具 run が、線と照らす）

    def _dress_car(self, look: car_shape.CarLook) -> None:
        """車の見た目（尾灯、車体の揺れ、車輪の舵と回転）を、いま見せている車の、ノードと、色見本の絵へ写す。毎回、look だけで決める（前の値を持たない）。"""
        cube, shown = self.pyxel.cube, self.car
        paint_face(shown.skin, car_shape.TAIL, car_shape.TAIL_ON_ROLE if look.brake else car_shape.TAIL_OFF_ROLE)
        shown.body.transform = body_transform(cube, look, shown.shape.wheel_radius)
        for node, center, front in shown.wheels:
            node.transform = wheel_transform(cube, look, center, front)

    def draw(self, target, view: str, eye_pose: camera.CameraPose, car: camera.CarPose, look: car_shape.CarLook, layers=None) -> None:
        """描く口。target（pyxel.Image）へ、カメラの位置と向き eye_pose から描く。car は車の姿勢、look は車の見た目。位置は、どれも、ロジックの座標。

        view は、視点の名。視点ごとの決まり（描くものの並び、背景の絵、車を隠す景観物を消すか）を引くためだけに使う（無い名は KeyError）。
        layers は、描くもの。省けば、その視点で、ふだん描くもの（VIEW_LAYERS）。
        背景を写し（無ければ、黒で消す）、カメラと車を置き、見えない塊と、描かないものを隠して、根の draw を1回呼ぶ。
        ふだんの実描画も、判定用の実描画も、巡回の3Dの絵も、ここで描く。
        """
        cube = self.pyxel.cube
        layers = self.views[view].layers if layers is None else layers
        unknown = [layer for layer in layers if layer not in LAYERS]
        if unknown:
            raise ValueError(f"unknown layers: {unknown}")
        if PROBES in layers:
            if not self.probes:
                raise RuntimeError("the probes were not built (they exist only when a verification switch is on)")
            self.pillars.primitives = [logic_primitive(cube, camera.pillar_parts(car))]
        if BACKDROP in layers:
            self._blit_backdrop(target, self.views[view].backdrop, eye_pose)
        else:
            target.cls(CLEAR_COL)
        (eye, aim), _ = to_cube((eye_pose.eye, eye_pose.target))
        self.camera.transform = cube.Mat4.look_at(cube.Vec3(*eye), cube.Vec3(*aim))
        self.camera.fov, self.camera.near, self.camera.far = eye_pose.fov_deg, eye_pose.near, eye_pose.far
        self.car.root.transform = car_transform(cube, car)
        self._dress_car(look)
        self.show(layers, view, eye_pose, car)
        self.root.draw(0, 0, SCREEN_W, SCREEN_H, target)

    def clear(self, target) -> None:
        """3Dの絵が無い画面（世界の無い、メニュー）の、描き先を黒で消す。"""
        target.cls(CLEAR_COL)

    def _blit_backdrop(self, target, backdrop, pose: camera.CameraPose) -> None:
        """背景の絵 backdrop（その視点の画角で作ったもの）を写す。地平線より下は、遠い地面の色。背景の絵より上は、空のいちばん上の色。
        横は、カメラの向きでずらす。"""
        horizon = camera.horizon_row(pose, SCREEN_H)
        rows = self.palette.backdrop_rows
        top = horizon - rows
        target.cls(palette.FAR_GROUND)
        if top > 0:
            target.rect(0, 0, SCREEN_W, top, palette.SKY[0])
        period = backdrop.width
        shift = camera.backdrop_shift_px(pose.heading, period)
        for left in (shift - period, shift):  # 絵は、幅 period で、横に繰り返す
            target.blt(left, top, backdrop, 0, 0, period, rows)

    # --- 判定用の実描画 ---
    def judge(self, shown: bytes, rects, view: str, eye_pose: camera.CameraPose, car: camera.CarPose, look: car_shape.CarLook) -> dict:
        """判定用の実描画。返すのは、結果の scene（形は tools/scene_reference.py の頭の注。値は、視点の名のほかは、整数と、整数の並び）。

        shown は、ふだんの実描画と同じ道で、同じ視点、カメラの位置と向き、車の姿勢と見た目で描いた絵の画素（read_pixels の形。アプリは、3Dと2Dを描いた裏画面）。
        rects は、その絵に重ねた、2Dの描画命令の矩形の並び（重ねていなければ、空）。view は、視点の名（結果の view に、そのまま入れる）。
        車は、いま見せている1台（set_car()）。判定の後は、柱と印を隠し、コースと車を、見える状態に戻す（途中で例外が出ても戻す）。
        """
        if not self.probes:
            raise RuntimeError("the probes were not built (they exist only when a verification switch is on)")
        normal, scratch = self.views[view].layers, self.scratch
        try:
            pictures = []
            for layers in ((BACKDROP, GROUND), (BACKDROP, GROUND, TRACK), normal, (PROBES,)):
                self.draw(scratch, view, eye_pose, car, look, layers)
                pictures.append(read_pixels(scratch))
        finally:
            self.show(normal, view, eye_pose, car)
        first, second, third, fourth = pictures
        inside, outside = split_diff(shown, third, SCREEN_W, rects)
        roles = {**camera.PILLAR_ROLES, **car_shape.MARK_ROLES}
        probes = {}
        for name, role in roles.items():
            pixels, x10 = color_centroid(fourth, SCREEN_W, palette.number(role))
            probes[name] = {"pixels": pixels, "x10": x10}
        car_pixels = changed_pixels(second, third)
        return {
            "view": view,
            "sky": sum(first.count(col) for col in palette.SKY),
            "track": count_diff(first, second),
            "car": len(car_pixels),
            "paints": {paint: car_pixels.count(palette.number(paint)) for paint in self.paints},
            "ink_inside": inside,
            "ink_outside": outside,
            "probes": probes,
            "palette": [int(color) for color in self.pyxel.colors],
            "digest": zlib.crc32(third),
        }
