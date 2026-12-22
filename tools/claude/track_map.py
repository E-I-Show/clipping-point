"""コースの俯瞰図を、PNG に描く。目で見て確かめるための、作業用のスクリプト（検証には入れない）。

  python3 tools/claude/track_map.py akane_short              コースの全体を out/track/akane_short.png に描く
  python3 tools/claude/track_map.py akane_short --around 620  s = 620 m の所のまわりだけを、大きく描く（out/track/akane_short_s620.png）

出荷する定義データを、アプリと同じ読み方で読み、コースの表（cp_core/track.py の Track）と、焼いてある理想ライン（cp_core/ideal_line.py）から描く。
描くもの：舗装、縁石、芝、グラベル、左右の壁、中心線（100 mごとに、走る向きの矢印）、理想ライン、スタートライン（S）、スタートの枠（車の大きさの四角）、
通過点（P1、P2、…）、コーナーの名。向きは、右が +x、上が +z（+z は、+x の左）。上から見たままで、鏡写しではない。
標準ライブラリだけで描く（PNG は struct と zlib。文字は、下の3×5画素の字）。終了コード：0＝描いた、2＝コースが無い、定義データが読めない。
"""
import argparse
import math
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # tools/ を読めるようにする

from _common import APP, INCOMPLETE, OK, OUT, finish  # noqa: E402

if str(APP) not in sys.path:
    sys.path.append(str(APP))  # cp_core と cp_app を読む。後ろに足す（標準ライブラリの名前を隠さないように）

from cp_app import data_files  # noqa: E402 - pyxel を読み込まないモジュール
from cp_core import ideal_line, track  # noqa: E402

OUT_DIR = OUT / "track"
SCALE = 3.0  # 全体の絵の、1 mあたりの画素の数
MARGIN_M = 30.0  # 全体の絵の、コースの外の余白
AROUND_SCALE, AROUND_M = 8.0, 65.0  # まわりだけの絵の、1 mあたりの画素の数と、中心から端まで（m）
STEP_M = 1.0  # 帯と線を割る、コースに沿った刻み
ARROW_EVERY_M, ARROW_M = 100.0, 3.0  # 向きの矢印の間隔と、大きさ
CAR_HALF_M = (2.1, 0.85)  # スタートの枠に描く四角の、半長と半幅（車の大きさ）
LABEL_GAP_M = 9.0  # 名を書く所の、壁からの距離
# 色（番号は、下の並びの順）。
COLORS = {
    "ground": (38, 44, 40), "asphalt": (92, 94, 100), "kerb": (208, 64, 56), "grass": (76, 124, 58), "gravel": (196, 168, 112),
    "wall": (236, 236, 236), "centre": (150, 152, 160), "ideal": (250, 200, 40), "line": (255, 255, 255), "slot": (90, 190, 250),
    "checkpoint": (230, 110, 230), "text": (255, 255, 255),
}
COLOR = {name: index for index, name in enumerate(COLORS)}
# 3×5画素の字。1文字は、上から5行。1行は、左から3画素を、8進の1桁で書く（4＝左、2＝中、1＝右）。
FONT = {
    "0": "75557", "1": "26227", "2": "71747", "3": "71717", "4": "55711", "5": "74717", "6": "74757", "7": "71122", "8": "75757", "9": "75717",
    "A": "25755", "B": "65656", "C": "34443", "D": "65556", "E": "74647", "F": "74644", "G": "34553", "H": "55755", "I": "72227", "J": "11152",
    "K": "55655", "L": "44447", "M": "57755", "N": "65555", "O": "25552", "P": "65644", "Q": "25563", "R": "65655", "S": "34216", "T": "72222",
    "U": "55557", "V": "55552", "W": "55775", "X": "55255", "Y": "55222", "Z": "71247", " ": "00000", "=": "07070", ".": "00002", "-": "00700",
}


class Picture:
    """色の番号の画素の絵。座標は、コースの平面（m）で受ける。"""

    def __init__(self, x0: float, z0: float, x1: float, z1: float, scale: float) -> None:
        self.x0, self.z1, self.scale = x0, z1, scale
        self.width, self.height = math.ceil((x1 - x0) * scale), math.ceil((z1 - z0) * scale)
        self.pixels = bytearray(self.width * self.height)  # 0は、地の色（ground）

    def place(self, x: float, z: float) -> tuple:
        """平面の位置（m）の、画素の座標。右が +x、上が +z。"""
        return (x - self.x0) * self.scale, (self.z1 - z) * self.scale

    def color_at(self, x: float, z: float) -> str:
        """平面の位置（m）の画素の、色の名。"""
        px, py = self.place(x, z)
        return list(COLORS)[self.pixels[int(py) * self.width + int(px)]]

    def fill(self, corners: list, color: str) -> None:
        """凸の多角形（平面の位置の並び）を塗る。画素の中心が、中に入る所だけ。"""
        points = [self.place(x, z) for x, z in corners]
        for row in range(max(0, math.floor(min(y for _, y in points))), min(self.height, math.ceil(max(y for _, y in points)))):
            y, cuts = row + 0.5, []
            for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
                if (ay <= y) != (by <= y):
                    cuts.append(ax + (y - ay) / (by - ay) * (bx - ax))
            if cuts:
                left, right = max(0, math.ceil(min(cuts) - 0.5)), min(self.width, math.floor(max(cuts) - 0.5) + 1)
                if left < right:
                    self.pixels[row * self.width + left:row * self.width + right] = bytes([COLOR[color]]) * (right - left)

    def stroke(self, a: tuple, b: tuple, color: str, width_px: float) -> None:
        """a から b までの線。太さは画素の数。"""
        dx, dz = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dz)
        if length == 0.0:
            return
        half = 0.5 * width_px / self.scale
        ux, uz = dx / length * half, dz / length * half  # 端を、太さの半分だけ延ばす（折れ線のつなぎ目が、欠けない）
        self.fill([
            (a[0] - ux - uz, a[1] - uz + ux), (a[0] - ux + uz, a[1] - uz - ux), (b[0] + ux + uz, b[1] + uz - ux), (b[0] + ux - uz, b[1] + uz + ux),
        ], color)

    def text(self, x: float, z: float, words: str, size: int, color: str = "text", centred: bool = True) -> None:
        """文字。size は、字の1画素を、絵の何画素にするか。"""
        px, py = self.place(x, z)
        if centred:
            px, py = px - 0.5 * (4 * len(words) - 1) * size, py - 2.5 * size
        for index, letter in enumerate(words):
            for row, bits in enumerate(FONT[letter]):
                for column in range(3):
                    if int(bits) >> (2 - column) & 1:
                        for y in range(int(py) + row * size, int(py) + (row + 1) * size):
                            left = int(px) + (4 * index + column) * size
                            if 0 <= y < self.height and 0 <= left and left + size <= self.width:
                                self.pixels[y * self.width + left:y * self.width + left + size] = bytes([COLOR[color]]) * size

    def png(self) -> bytes:
        """PNG のバイト列（8ビットの、色の番号）。"""
        def chunk(name: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

        rows = b"".join(b"\x00" + bytes(self.pixels[row * self.width:(row + 1) * self.width]) for row in range(self.height))
        head = struct.pack(">IIBBBBB", self.width, self.height, 8, 3, 0, 0, 0)
        colors = b"".join(bytes(color) for color in COLORS.values())
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"PLTE", colors) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def draw(course: track.Track, entry: dict, around=None) -> Picture:
    """俯瞰図。around は、まわりだけを描くときの、コースに沿った距離（m）。無ければ、全体。"""
    count = math.ceil(course.length / STEP_M)
    places = [index * course.length / count for index in range(count + 1)]  # 終わりは、頭と同じ所
    # 路肩の境。壁を狭めた所では、芝の端が、壁より外にある（壁の寄り方の上限）。壁の外へ塗らない。
    edges = {side: [(kerb, min(grass, wall), wall) for kerb, grass, wall in (course.side_at(s, side) for s in places)] for side in track.SIDES}
    halves = [course.query(*course.pose_at(s)[:2], int(s / course.ds)).half_left for s in places]
    signs = {track.SIDE_LEFT: 1.0, track.SIDE_RIGHT: -1.0}

    def point(s: float, lateral: float) -> tuple:
        return course.pose_at(s, lateral)[:2]

    walls = {side: [point(s, signs[side] * edge[2]) for s, edge in zip(places, edges[side])] for side in track.SIDES}
    if around is None:
        xs, zs = [x for wall in walls.values() for x, _ in wall], [z for wall in walls.values() for _, z in wall]
        picture = Picture(min(xs) - MARGIN_M, min(zs) - MARGIN_M, max(xs) + MARGIN_M, max(zs) + MARGIN_M, SCALE)
    else:
        x, z = point(around, 0.0)
        picture = Picture(x - AROUND_M, z - AROUND_M, x + AROUND_M, z + AROUND_M, AROUND_SCALE)
    thin = max(1.0, 0.3 * picture.scale)  # 線の太さ（画素）
    # 帯。外から内へ塗る。
    for index in range(count):
        for side, sign in signs.items():
            here, there = (halves[index], *edges[side][index]), (halves[index + 1], *edges[side][index + 1])
            for band, color in ((2, "gravel"), (1, "grass"), (0, "kerb")):
                picture.fill([
                    point(places[index], sign * here[band]), point(places[index], sign * here[band + 1]),
                    point(places[index + 1], sign * there[band + 1]), point(places[index + 1], sign * there[band]),
                ], color)
        picture.fill([point(places[index], halves[index]), point(places[index], -halves[index]), point(places[index + 1], -halves[index + 1]), point(places[index + 1], halves[index + 1])], "asphalt")
    # 線。壁、中心線、理想ライン。
    line = ideal_line.IdealLine(course, entry)
    ideal = [point(s, line.offset_at(s)) for s in places]
    centre = [point(s, 0.0) for s in places]
    for row, color, width_px in ((walls[track.SIDE_LEFT], "wall", thin), (walls[track.SIDE_RIGHT], "wall", thin), (centre, "centre", 1.0), (ideal, "ideal", thin)):
        for a, b in zip(row, row[1:]):
            picture.stroke(a, b, color, width_px)
    for index in range(round(course.length / ARROW_EVERY_M)):  # 走る向きの矢印（中心線の上）
        s = index * ARROW_EVERY_M + 0.5 * ARROW_EVERY_M
        picture.fill([point(s + ARROW_M, 0.0), point(s - ARROW_M, 0.6 * ARROW_M), point(s - ARROW_M, -0.6 * ARROW_M)], "text")
    # スタートの枠、ライン、通過点。
    for k in range(course.grid_slots):
        x, z, heading = course.slot_pose(k)
        cos_h, sin_h = math.cos(heading), math.sin(heading)
        half_length, half_width = CAR_HALF_M
        picture.fill([
            (x + along * half_length * cos_h - across * half_width * sin_h, z + along * half_length * sin_h + across * half_width * cos_h)
            for along, across in ((1, 1), (1, -1), (-1, -1), (-1, 1))
        ], "slot")
    size = max(2, round(0.8 * picture.scale))

    def label(s: float, name: str, color: str) -> None:
        """名を、壁の外に書く。左右のうち、いちばん近い道（隣の道も含む）から、遠いほうの側。"""
        def room(at: tuple) -> float:
            return math.dist(at, course.sample(course.nearest_index(*at))[:2])

        picture.text(*max((point(s, sign * (course.side_at(s, side)[2] + LABEL_GAP_M)) for side, sign in signs.items()), key=room), name, size, color)

    gates = [("S", course.line_s, "line"), *((f"P{number}", s, "checkpoint") for number, s in enumerate(course.checkpoints, start=1))]
    for name, s, color in gates:
        picture.stroke(point(s, course.side_at(s, track.SIDE_LEFT)[2]), point(s, -course.side_at(s, track.SIDE_RIGHT)[2]), color, max(3.0, 1.5 * thin))
        label(s, name, color)
    for corner in entry["corners"]:  # コーナーの名は、範囲の真ん中
        label(corner["from_s_m"] + 0.5 * ((corner["to_s_m"] - corner["from_s_m"]) % course.length), corner["name"], "text")
    if around is None:
        legend(picture, course, entry, size)
    return picture


def legend(picture: Picture, course: track.Track, entry: dict, size: int) -> None:
    """左下に、コースの名、長さ、色の見本。"""
    step = 7.0 * size / picture.scale  # 1行の高さ（m）
    x, z = picture.x0 + step, picture.z1 - picture.height / picture.scale + step
    for row, (name, color) in enumerate((("CHECKPOINT", "checkpoint"), ("GRID", "slot"), ("IDEAL LINE", "ideal"), ("GRAVEL", "gravel"), ("GRASS", "grass"), ("KERB", "kerb"), ("ASPHALT", "asphalt"))):
        base = z + row * step
        picture.fill([(x, base), (x + 1.4 * step, base), (x + 1.4 * step, base + 0.7 * step), (x, base + 0.7 * step)], color)
        picture.text(x + 2.0 * step, base + 0.7 * step, name, size, centred=False)
    picture.text(x, z + 8.0 * step, f"{entry['name']}  {course.length:.0f}M", size, centred=False)


def main() -> int:
    ap = argparse.ArgumentParser(description="コースの俯瞰図を PNG に描く")
    ap.add_argument("track", help="コースの id")
    ap.add_argument("--around", type=float, metavar="S", help="この所（コースに沿った距離 m）のまわりだけを、大きく描く")
    args = ap.parse_args()
    try:
        entry = data_files.load({}, None).entry("tracks", args.track)
    except (ValueError, KeyError) as exc:
        print(f"  track_map: コース {args.track!r} を読めない：{type(exc).__name__}: {exc}")
        return finish("track_map", INCOMPLETE, f"track={args.track} reason=no_such_track")
    course = track.build_track(entry)
    picture = draw(course, entry, args.around)
    path = OUT_DIR / (f"{args.track}.png" if args.around is None else f"{args.track}_s{args.around:.0f}.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(picture.png())
    turn = "left" if course.turning > 0.0 else "right"
    return finish("track_map", OK, f"track={args.track} length_m={course.length:.1f} turn={turn} size={picture.width}x{picture.height} file={path}")


if __name__ == "__main__":
    sys.exit(main())
