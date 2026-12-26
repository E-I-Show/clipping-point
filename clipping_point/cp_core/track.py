"""コース（純Python）。コースの表、照会、位置を引く口、壁の押し戻し、形の検査。決まりは docs/design/overview.md の「コース」。
元は、設計時の試作（spikes/track/track.py）。

コースの表（Track）は、定義データのコースの項目（tracks/<id>.json）から作る（build_track）。作った後は、書き換えない。
  制御点（x、z、高さ）→ 周期的な3次スプライン（弦の長さで媒介。曲率が連続）→ 細かい点列 → 約 sample_step_m 刻みの、等間隔の表
  幅とバンク（傾きにした値）は、制御点の間を、直線で補間する。
  表の点ごとの値：位置、接線、向き（巻き戻さない）、曲率、高さ、勾配、バンク、幅の半分（＝舗装の端）、左右の縁石の端、芝の端、壁の位置
  座標は、平面 (x, z)、高さ y。向きは +x が 0、+z が +π/2。左の法線は (−sin h, cos h)。横のずれは、左が正。曲率は、左へ曲がるとき正。
  バンクは、左の縁が高いとき正（右コーナーの、内へ傾いた路面で正）。全長と、コースに沿った距離は、平面で測る（高さの分は入れない）
路肩は、舗装の外の帯。内から、縁石、芝、グラベルの順で、その外が壁。幅は、コースの項目の sides_default と、区間の指定 sides から、
  表の点ごとに引く（同じ側で重なったら、後の指定が勝つ。from が to より大きい区間は、表の頭をまたぐ）。帯ごとに、前後 SIDE_TAPER 点の
  移動平均で、ならす（幅が、1点で飛ばないように）。
  ならした後、壁の位置だけを、コースに沿って 1 m 進む間に wall_slope_max（m）を超えて寄らない（離れない）所まで、狭める（_limit_slope。広げる
  ことは無い）。急に寄る壁があると、壁に沿って走る車が、押し戻しだけで、減速しないまま、横へ運ばれる。縁石の端と芝の端は、変えない
  （壁が、芝の端より内に来る所がある。そこの壁の内は、芝まで）。
照会（Track.query）は、位置から、コースに沿った距離、横のずれ、向き、曲率、高さと傾き、路面の種類、舗装の端と壁の位置、壁までの距離を返す。
  前回の区間の番号（hint）があれば、その近くだけを探す（QUERY_MAX_WALK 点まで）。届かなければ、全部を探して取り直し、
  返す値の requeried を True にする（答えは同じで、遅い。毎tick取り直す退行を、数で見えるようにする）。
  hint が無い呼び出し（スタートと、置き直した後）は、全部を探す。取り直しには数えない。前回の区間の番号は、呼ぶ側（世界）が持つ。
  hint の近くに、位置を挟む区間があれば、それを答えにする（隣の道へ飛ばないため）。向かい側の直線のような、別の道の区間を
  hint に渡すと、その道の上の答えが返る（取り直さない）。車を、離れた所へ置き直した後は、hint を渡さない（None にする）。
位置を引く口（Track.pose_at）は、照会の逆（コースに沿った距離と横のずれ → 位置と向き）。同じ引き方で、高さ（height_at）、路面の種類
  （surface_at。車輪ごとに引くための、安い口）、路肩の境（side_at）、スタートの枠（slot_pose）を引く。車の向きから見た傾きは slopes。
壁の押し戻し（Track.push_out）は、車を向きつきの長方形として、壁へのめり込みを求め、押し戻して、減速させる。
形の検査（shape_problems）は、読み込み検査（cp_core/datadefs.py）が呼ぶ。ここからは datadefs を読み込まない。
理想ライン（コースの項目の ideal）は、道具（tools/claude/ideal_bake.py）が計算して、横のずれを焼いた値。ここでは、古くないこと
（焼いた時の平面の形の要約値が、いまの形の shape_digest() と同じ）と、舗装の内にあることだけを検査する。
同じ中身の項目から作った表は、覚えておいて、同じものを渡す（build_track。直近の BUILT_MAX 個まで）。表は、読み込み検査の中の
形の検査と、世界を作るときに要る。2度作らない（1度に、デスクトップ版で数ミリ秒、ブラウザ版では、その数倍）。
表は書き換えられないので、同じものを、いくつの世界が持ってもよい。
メッシュ用の数値（Track.mesh_chunks）は、コースの表から作る、描画用の形（段0 区切り10）。Pyxelに触れない。Pyxelの3Dの物にするのは cp_app/render.py。
  コースを、約 step_m ごとの断面で分け、断面の間を、約 chunk_m ごとの塊（MeshChunk）にまとめる。塊は、中心と半径（平面）を持つ（見えない塊を、描かないため）。
  幅の向きの並びは、重ねない：路面（road_strips に割る）を真ん中に、左右とも、内から、白線（舗装の、外側 line_m）、縁石、芝、グラベル、壁。
  帯の境は、照会の路面の種類の境と同じ（グラベルの幅が GRAVEL_MIN_M 以下の所は、壁まで芝。芝の端が壁より外の所は、壁まで）。
  縁石は、コースに沿って kerb_stripe_m ごとに、赤と白を交互にする。壁は、wall_stripe_m ごとに、明るい色と暗い色を交互にする。
  スタート線は、ラインを中心に、長さ start_line_m の帯（舗装の幅いっぱい）。路面の継ぎ目は、約 seam_gap_m ごとの、長さ seam_m の帯（白線の内側）。
  継ぎ目は、ラインから半分ずらして並べるので、スタート線とは重ならない。路面の印は、走っている向きに長い、短い暗い帯（長さ mark_m、幅 mark_width_m）を、
  約 mark_gap_m ごとに左右1本ずつと、間隔の半分ずらした所に左右1本ずつ（横の位置は、舗装の半分に対する割合 mark_sides の2つ。_marks()）。
  高さは、断面の点が、照会の高さ（height_at）と同じ値。断面の間は、直線で補われる。壁は、壁の位置に立つ板（下の端から wall_height_m。コースの側を
  向く面だけ）。スタート線と、継ぎ目と印は、下の路面のメッシュの面から、少し浮かせる（MESH_START_LINE_LIFT_M、MESH_SEAM_LIFT_M）。
  遠い地面の板（作るのは cp_app/render.py）の高さは、コースのいちばん低い所より ground_drop_m 低い（mesh_ground_y）。壁の外には、壁の下端から、
  地面の板の少し下まで、外側へ下る帯（法面。高さ1に、横 slope_ratio）を付ける。
  塊は、版を2つ持つ。近い版は、上のとおり。遠い版は、断面を約 far_step_m ごと（向きが far_turn_deg を超えて変わる間だけ、近い版と同じ）に間引き、
  路面を横に割らず、白線の幅を far_line_m、縁石を赤1色にし、継ぎ目と印を外す。両端の断面と、路肩の点は、2つの版で同じ（境に、すき間を作らない）。
  どちらを描くかは、描く側が、カメラからの距離（near_m）で決める。
  頂点は、ロジックの座標 (x, y, z)。面の向きは、(b−a)×(c−a) が外向き（地面の帯は上、壁はコースの側。決まりは cp_core/mesh.py）。
  寸法は、コースの項目の mesh。部品ごとの色の役割の名は MESH_ROLES（模様は入れない。単色）。
ほかの置き場：周回判定とラップは cp_core/race.py、理想ラインの読みと目標速度は cp_core/ideal_line.py（どちらも、ここの表を使う）。
景観物（コースの項目の scenery）の、形と置き場所の検査は cp_core/scenery.py。ここは、足元の高さ（outside_height）と、道の上かを見る口（road_at）だけ。
入れていないもの：
  段4の数値合わせ                      壁に当たって回り込む動き（push_out の注）
  段2と段3                            カメラ（段2の「TVカメラとヘリ」）、グリッドからのスタート（段3の「レース進行」）、車同士の当たり（段3の「車同士の接触」）
"""
import json
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, groupby, repeat
from math import atan2, ceil, cos, floor, hypot, pi, radians, sin, sqrt, tan
from typing import NamedTuple

from cp_core.input_frame import DIGEST_START, fold
from cp_core.mesh import MeshPart, quad

SURFACE_ASPHALT, SURFACE_KERB, SURFACE_GRASS, SURFACE_GRAVEL = "asphalt", "kerb", "grass", "gravel"
SURFACES = (SURFACE_ASPHALT, SURFACE_KERB, SURFACE_GRASS, SURFACE_GRAVEL)  # 路面の種類。並びは、舗装から壁へ
SURFACE_INDEX = {name: index for index, name in enumerate(SURFACES)}  # 路面の種類の名 → SURFACES の中の番号
GRAVEL_MIN_M = 0.05  # グラベルの幅が、これ以下の所は、芝にする（グラベルの無い所の、丸めの残りを、グラベルと読まない）
SIDE_LEFT, SIDE_RIGHT = "L", "R"
SIDES = (SIDE_LEFT, SIDE_RIGHT)  # コースの側の名（路肩の区間、スタートの枠0の側）。並びの番号は、形の要約値で、側を表す整数
SIDE_BANDS = ("kerb_m", "grass_m", "gravel_m")  # 路肩の帯の幅の鍵。並びは、内から外へ
SIDE_TAPER = 2  # 路肩の帯の幅をならす、移動平均の、前後の点の数（2 m刻みの表で、前後4 m）
SLOPE_ROUNDING_M = 1e-9  # 壁の寄り方の検査で見逃す、丸めの差（m）
TWO_PI = 2.0 * pi
# 照会が、前回の区間から歩く点の数の上限。1 tickに車が動くのは、2 m刻みの表で1〜2点。試作で、ヘアピンでも隣の道へ飛ばないことを
# 確かめた値（届かなければ、全部を探して取り直すので、答えは変わらない。変わるのは、取り直しの回数だけ）。
QUERY_MAX_WALK = 16
# 位置が道の上かを見る所（road_at）が、表の点1つの前後に見る幅（表の刻みの倍数）。曲がりの外側では、隣の点の法線との間が、壁の所で、刻みの
# 約2.1倍に広がる（いちばんきついT7で、半径15 mに、外側の壁まで約16 m）。その半分より広くして、すき間を作らない。
ROAD_AT_REACH = 1.5
BOUNDS_MARGIN_M = 2.0  # コースの範囲（bounds）の、壁の外の余白（m）
MIN_SAMPLES = 8  # 表の点の数の下限
BUILT_MAX = 4  # 覚えておく表の数（直近に使ったものから）。同じコースを、検査と世界で2度作らないための数で、多くは要らない
# --- 形の検査の決まり（読み込み検査の、範囲の規則と同じ役目。データの外に置く） ---
MIN_POINTS = 4  # 制御点の数の下限
MIN_GAP_M = 0.5  # 隣り合う制御点の間隔の下限（m）。頭の点を、末尾に繰り返さない
CLOSE_GAP_FACTOR = 4.0  # 末尾から頭へ戻る間隔が、ほかの間隔のいちばん長いものの、この倍を超えたら「閉じていない」
MAX_LENGTH_M = 20000.0  # 制御点を結んだ長さの上限（m）。これを超える表は作らない（読み込みで固まらないため）
TURNING_TOLERANCE_RAD = 0.01  # 1周の向きの変化が、±2π からこれを超えて外れたら「1周で閉じていない」（8の字、2重の輪）
MIN_RADIUS_M = 8.0  # 最小半径（m）
FOLD_MARGIN = 0.15  # 内側の折り返し。1 − |曲率| × 内側の壁の位置 が、これ未満なら、壁の内で照会が1つに決まらない
MAX_GRADE = 0.12  # 中心線の勾配の上限（高さの変化 ÷ 平面の距離）
CROSS_CELL_M = 8.0  # 自己交差の検査で、近くの線分の組だけを見るための、格子の1辺（m）
GRID_EDGE_MARGIN_M = 1.0  # スタートの枠の中心が、舗装の端から、これ以上内にあること（m）
GRID_MIN_RADIUS_M = 150.0  # スタートの枠を置く所の、中心線の半径の下限（m）。コーナーの途中に、枠を並べない
GATE_MIN_GAP_M = 20.0  # スタートラインと通過点の、隣どうしの間隔。これより広いこと（m）。上限は、1周の半分
# グラベルを置いてよい、バンクの低い側の傾きの上限（約1.7度）。道へ戻る向きが登りになる。抵抗と合わせて、後輪駆動の車の駆動（重さの約0.17倍。空転しているとき）を
# 超えると、抜け出せない（詰み）。
GRAVEL_LOW_SIDE_MAX = 0.03
IDEAL_STEP_MIN_M, IDEAL_STEP_MAX_M = 2.0, 6.0  # 理想ラインの点の間隔（全長 ÷ 点の数）の範囲（m）
IDEAL_EDGE_MARGIN_M = 0.5  # 理想ラインの点が、舗装の端から、これ以上内にあること（m）
# --- メッシュ用の数値の決まり ---
MESH_ROAD, MESH_LINE, MESH_KERB_RED, MESH_KERB_WHITE = "road", "line", "kerb_red", "kerb_white"
MESH_GRASS, MESH_GRAVEL, MESH_WALL, MESH_WALL_DARK = "grass", "gravel", "wall", "wall_dark"
MESH_SLOPE, MESH_SEAM, MESH_MARK, MESH_START_LINE = "slope", "seam", "mark", "start_line"
# 部品の名。塊の中の並びも、この順。遠い版には、白い縁石と、継ぎ目と、路面の印が無い。
MESH_PARTS = (
    MESH_ROAD, MESH_LINE, MESH_KERB_RED, MESH_KERB_WHITE, MESH_GRASS, MESH_GRAVEL, MESH_WALL, MESH_WALL_DARK, MESH_SLOPE, MESH_SEAM, MESH_MARK, MESH_START_LINE,
)
# 部品ごとの、色の役割の名（cp_core/palette.py の ROLES）。部品の中は、1色なので、縁石と壁は、色ごとに部品を分ける。
# 壁の2色と、路面の継ぎ目は、縁石の無い直線で、速度の手がかりになる。候補を絵で比べて選んだ：壁の白は、内側の縁石の白と紛れ、青と赤は、日陰の側が
# 網目になる。芝の縞は、縁石とグラベルのまわりが、うるさくなる。
MESH_ROLES = {
    MESH_ROAD: "asphalt_mid", MESH_LINE: "white", MESH_KERB_RED: "red", MESH_KERB_WHITE: "white",
    MESH_GRASS: "grass_mid", MESH_GRAVEL: "sand_light", MESH_WALL: "silver", MESH_WALL_DARK: "asphalt_light",
    MESH_SLOPE: "grass_dark", MESH_SEAM: "asphalt_dark", MESH_MARK: "asphalt_dark", MESH_START_LINE: "white",  # 法面は、遠い地面（palette.FAR_GROUND）と同じ色
}
MESH_STEP_ROUNDING_M = 1e-6  # 遠い版の断面の間隔が、近い版の整数倍かを見るときに見逃す、丸めの差（m）
MESH_MIN_SEGMENTS = 3  # 1周の断面の数の下限（これより少ないと、輪にならない）
MESH_MIN_BAND_M = 0.01  # 縁石、芝、グラベルの帯の幅が、これ以下の断面では、帯を1点とみなす（つぶれた三角形を出さない）
MESH_START_LINE_LIFT_M = 0.02  # スタート線を、路面と白線の上に浮かせる高さ（m）。重なる面どうしが、ちらつかない差（地面の板での、試作の実測）
MESH_SEAM_LIFT_M = 0.01  # 同じく、路面の継ぎ目と印（スタート線より低い。後方追従の視点で、見える所は、ちらつかない。段1 区切り4の実測）
MESH_SLOPE_SINK_M = 0.02  # 法面の下端を、遠い地面の板より下へ伸ばす深さ（m）。板との境に、すき間を作らない


ROLL_FAST_M_S = 25.0  # 路面の抵抗の、速いときの値（Surface の roll_fast）の、基準の速さ（m/s。時速90 km）。合わせる値ではなく、roll_fast の意味の決め


class Surface(NamedTuple):
    """路面の種類1つの値。コースの項目の surfaces から作る。引くのは Track.surface()。"""

    name: str  # 路面の種類（SURFACES のどれか）
    mu: float  # 摩擦係数
    roll_extra: float  # 抵抗。止まりかけの値（輪の荷重に掛ける係数。動いている向きの逆へ働く）
    roll_fast: float  # 抵抗。ROLL_FAST_M_S 以上の速さでの値（間は、速さに比例してつなぐ）
    bump: float  # 荒れ（0〜1）


class TrackQuery:
    """照会の結果。"""

    __slots__ = (
        "index", "s", "lateral", "heading", "curvature", "surface", "half_left", "half_right",
        "wall_left", "wall_right", "to_wall_left", "to_wall_right", "height", "grade", "bank_slope", "bank_rate", "requeried",
    )

    def __init__(self) -> None:
        self.index = 0  # 区間の番号（表の点 index から index+1 まで）。次の照会の hint に渡す
        self.s = 0.0  # コースに沿った距離（m）。0以上、全長未満
        self.lateral = 0.0  # 横のずれ（m）。左が正
        self.heading = 0.0  # コースの向き（rad。−π〜π）
        self.curvature = 0.0  # 曲率（1/m）。左へ曲がるとき正
        self.surface = SURFACE_ASPHALT  # 路面の種類（SURFACES のどれか）
        self.half_left = 0.0  # 中心線から、左の舗装の端まで（m）
        self.half_right = 0.0  # 中心線から、右の舗装の端まで（m）
        self.wall_left = 0.0  # 中心線から、左の壁まで（m）
        self.wall_right = 0.0  # 中心線から、右の壁まで（m）
        self.to_wall_left = 0.0  # この点から、左の壁まで（m）。負は、壁の外
        self.to_wall_right = 0.0  # この点から、右の壁まで（m）
        self.height = 0.0  # この点の、路面の高さ（m）。中心線の高さ ＋ 横のずれ × バンクの傾き
        self.grade = 0.0  # 中心線の勾配（高さの変化 ÷ 平面の距離。コースの向きに登るとき正）
        self.bank_slope = 0.0  # バンクの傾き（横のずれ1 mあたりの高さ。tan(バンク)。左の縁が高いとき正）
        self.bank_rate = 0.0  # バンクの傾きの、コースに沿った変化（1/m）
        self.requeried = False  # 前回の区間の近くで探し当てられず、全部を探して取り直したか


class MeshRow(NamedTuple):
    """メッシュの断面（コースを横切る線）1つ。作るのは Track._across()。断面の中は、高さが横のずれに比例する、1本の直線。"""

    x: float  # 中心線の位置（m。ロジックの座標の平面）
    z: float
    nx: float  # 左の法線（長さ1）
    nz: float
    y: float  # 中心線の高さ（m）
    bank: float  # バンクの傾き（横のずれ1 mあたりの高さ。左の縁が高いとき正）
    half: float  # 幅の半分（中心線から、舗装の端まで。m）
    left: tuple  # 左の路肩の境 (縁石の端, 芝の端, 壁)。中心線からの距離（m）。Track._band_ends() の値
    right: tuple  # 同じく、右

    def height(self, lateral: float) -> float:
        """横のずれ lateral（m。左が正）の所の、路面の高さ（m）。Track.height_at() と、同じ値。"""
        return self.y + lateral * self.bank

    def point(self, lateral: float, lift_m: float = 0.0) -> tuple:
        """横のずれ lateral（m）の所の、路面の点 (x, y, z)。lift_m は、路面から浮かせる高さ。"""
        return self.x + self.nx * lateral, self.y + lateral * self.bank + lift_m, self.z + self.nz * lateral

    def turn_to(self, other: "MeshRow") -> float:
        """断面 other との、向きの差の大きさ（rad）。"""
        return abs(atan2(self.nx * other.nz - self.nz * other.nx, self.nx * other.nx + self.nz * other.nz))


@dataclass(frozen=True, slots=True)
class MeshChunk:
    """塊。コースのメッシュを、約 chunk_m ごとに分けた、描画の単位。近い版と遠い版の、2つの形を持つ。書き換えられない。作るのは Track.mesh_chunks()。"""

    s_start: float  # コースに沿った範囲の始まり（m）
    s_end: float  # 同じく、終わり（m）。最後の塊は、全長
    center: tuple  # 中心 (x, z)。ロジックの座標の平面（m）
    radius: float  # 半径（m）。平面で、中心から、この塊の（どちらの版の）どの頂点までも届く
    parts: tuple  # 近い版の部品（cp_core.mesh の MeshPart）。並びは MESH_PARTS の順。三角形の無い部品は、入れない
    far_parts: tuple  # 遠い版の部品。並びと決まりは、近い版と同じ

    @property
    def triangle_count(self) -> int:
        """近い版の三角形の数。"""
        return sum(part.triangle_count for part in self.parts)

    @property
    def far_triangle_count(self) -> int:
        """遠い版の三角形の数。"""
        return sum(part.triangle_count for part in self.far_parts)


def _wrap_pi(angle: float) -> float:
    """角度を、−π より大きく π 以下に折り返す。"""
    while angle > pi:
        angle -= TWO_PI
    while angle <= -pi:
        angle += TWO_PI
    return angle


def _changes(column) -> tuple:
    """1周の点ごとの値の、次の点との差（区間 i は、点 i から点 i+1 まで。最後の点の次は、頭の点）。"""
    return tuple([after - here for here, after in zip(column, (*column[1:], column[0]))])


def _solve_cyclic(lower: list, diag: list, upper: list, rhs: list) -> list:
    """巡回する三重対角の連立方程式を解く（三重対角の解法に、Sherman-Morrison の補正を足す）。"""
    n = len(diag)
    gamma = -diag[0]
    dd = list(diag)
    dd[0] = diag[0] - gamma
    dd[n - 1] = diag[n - 1] - lower[0] * upper[n - 1] / gamma
    u = [0.0] * n
    u[0] = gamma
    u[n - 1] = upper[n - 1]

    def thomas(d: list) -> list:
        c2 = [0.0] * n
        d2 = [0.0] * n
        c2[0] = upper[0] / dd[0]
        d2[0] = d[0] / dd[0]
        for i in range(1, n):
            m = dd[i] - lower[i] * c2[i - 1]
            c2[i] = upper[i] / m
            d2[i] = (d[i] - lower[i] * d2[i - 1]) / m
        x = [0.0] * n
        x[n - 1] = d2[n - 1]
        for i in range(n - 2, -1, -1):
            x[i] = d2[i] - c2[i] * x[i + 1]
        return x

    y = thomas(rhs)
    q = thomas(u)
    f = (y[0] + lower[0] * y[n - 1] / gamma) / (1.0 + q[0] + lower[0] * q[n - 1] / gamma)
    return [y[i] - f * q[i] for i in range(n)]


def _dense_points(px: list, pz: list, py: list, widths: list, banks: list, gaps: list, dense_step: float) -> tuple:
    """制御点を通る、周期的な3次スプライン（曲率が連続）を、約 dense_step 刻みの点列にする。返すのは、列ごとの並び (x, z, 高さ, 幅, バンクの傾き)。

    gaps は、隣の制御点までの間隔（平面）。高さは、x と z と同じスプライン。幅と、バンクの傾きは、制御点の間を、直線で補う。
    点は数千になるので、点ごとの組を作らず、列ごとに並べる（組が多いと、ごみ集めが何度も走る）。
    """
    n = len(px)
    lower = [gaps[i - 1] for i in range(n)]
    diag = [2.0 * (gaps[i - 1] + gaps[i]) for i in range(n)]
    second = []
    for p in (px, pz, py):
        rhs = [6.0 * ((p[(i + 1) % n] - p[i]) / gaps[i] - (p[i] - p[i - 1]) / gaps[i - 1]) for i in range(n)]
        second.append(_solve_cyclic(lower, diag, gaps, rhs))
    dense_x, dense_z, dense_y, dense_width, dense_bank = [], [], [], [], []
    for k in range(n):
        j = (k + 1) % n
        hk = gaps[k]
        six = 6.0 * hk
        # 区間の中で変わらない値：両端の2階微分と、1次の項の係数。
        (mx0, mx1, cx0, cx1), (mz0, mz1, cz0, cz1), (my0, my1, cy0, cy1) = (
            (mm[k], mm[j], p[k] / hk - mm[k] * hk / 6.0, p[j] / hk - mm[j] * hk / 6.0) for p, mm in zip((px, pz, py), second)
        )
        width, width_change, bank, bank_change = widths[k], widths[j] - widths[k], banks[k], banks[j] - banks[k]
        count = max(2, int(ceil(hk / dense_step)))
        whole = float(count)
        for q in range(count):
            u = q / whole
            a = (1.0 - u) * hk
            b = u * hk
            dense_x.append(mx0 * a * a * a / six + mx1 * b * b * b / six + cx0 * a + cx1 * b)
            dense_z.append(mz0 * a * a * a / six + mz1 * b * b * b / six + cz0 * a + cz1 * b)
            dense_y.append(my0 * a * a * a / six + my1 * b * b * b / six + cy0 * a + cy1 * b)
            dense_width.append(width + u * width_change)
            dense_bank.append(bank + u * bank_change)
    return dense_x, dense_z, dense_y, dense_width, dense_bank


def _points_between(start: float, end: float, ds: float, n: int) -> list:
    """コースに沿った範囲 start〜end（m。両端を含む）に入る、表の点の番号。start が end より大きければ、表の頭（s = 0）をまたぐ範囲。"""
    first = int(ceil(start / ds - 1e-9))
    last = min(n - 1, int(floor(end / ds + 1e-9)))
    if start > end:
        return [*range(first, n), *range(last + 1)]
    return list(range(first, last + 1))


def _limit_slope(wall: tuple, rise: float) -> tuple:
    """表の点ごとの壁の位置を、隣の点との差が rise（m）以下になるまで、狭める。広げることは無い。1周で折り返す。"""
    limited = list(wall)
    onwards = range(len(limited))
    for _ in range(2):  # 前向きと後ろ向きに1周ずつ。1周の継ぎ目をまたいで狭まる分は、2度目で届く
        for order, start in ((onwards, -1), (onwards[::-1], 0)):  # (見る順, 1つ手前の点)
            edge = limited[start]
            for i in order:
                edge += rise
                if edge < limited[i]:
                    limited[i] = edge
                else:
                    edge = limited[i]
    return tuple(limited)


def _tapered(widths: list) -> list:
    """路肩の帯1つの、点ごとの幅を、前後 SIDE_TAPER 点の移動平均で、ならす。1周で折り返す。

    幅は、区間ごとに一定。同じ幅が続く所は、平均も同じ値なので、1度だけ計算して並べ、幅が変わる所の前後だけを、点ごとに計算する。
    平均は、どちらも sum() で足す（sum() は、浮動小数の誤差を補って足す。1つずつ足す式に直すと、最後のビットが変わる）。
    """
    n = len(widths)
    count = 2 * SIDE_TAPER + 1
    around = widths[-SIDE_TAPER:] + widths + widths[:SIDE_TAPER]
    means = []
    for width, run in groupby(widths):
        means += [sum([width] * count) / count] * len(list(run))
    for change in [index for index in range(n) if widths[index] != widths[index - 1]]:
        for place in range(change - SIDE_TAPER, change + SIDE_TAPER):  # 変わり目をまたぐ窓の、真ん中の点
            index = place % n
            means[index] = sum(around[index:index + count]) / count
    return means


def _side_edges(entry: dict, half: list, ds: float) -> dict:
    """路肩の境。{側: (縁石の端, 芝の端, 壁)}。どれも、表の点ごとの、中心線からの距離（m）の組。half は、点ごとの幅の半分。

    壁は、帯の幅を足した所から、寄り方の上限（wall_slope_max）まで狭めた位置。
    """
    n = len(half)
    rise = float(entry["table"]["wall_slope_max"]) * ds  # 隣の点との、壁の位置の差の上限（m）
    edges = {}
    for side in SIDES:
        widths = {band: [float(entry["sides_default"][band])] * n for band in SIDE_BANDS}
        for run in entry["sides"]:
            if run["side"] == side:
                places = _points_between(run["from_s_m"], run["to_s_m"], ds, n)
                for band, column in widths.items():
                    width = float(run[band])
                    for index in places:
                        column[index] = width
        edge, found = half, []
        for band in SIDE_BANDS:
            edge = [inner + width for inner, width in zip(edge, _tapered(widths[band]))]
            found.append(tuple(edge))
        kerb_edge, grass_edge, wall = found
        edges[side] = (kerb_edge, grass_edge, _limit_slope(wall, rise))
    return edges


def _band(a: int, b: int, here_m: float, there_m: float) -> tuple:
    """隣り合う断面の間の、帯1つの三角形（上向き）。a と a+1 は、手前の断面の、帯の右の端と左の端。b と b+1 は、先の断面。

    here_m と there_m は、手前と先の断面での、帯の幅（m）。幅が無い断面では、端の2点が重なるので、その2点を使う三角形を、作らない。
    """
    near, far = quad(a, a + 1, b + 1, b)
    return (*((near,) if here_m > MESH_MIN_BAND_M else ()), *((far,) if there_m > MESH_MIN_BAND_M else ()))


class Track:
    """コースの表。作った後は、書き換えない（値は、タプルで持つ）。作るのは build_track()。"""

    __slots__ = (
        "track_id", "length", "n", "ds", "turning", "wall_slope_max", "wall_restitution", "wall_friction",
        "line_s", "checkpoints", "grid_slots", "grid_first_gap", "grid_slot_gap", "grid_lateral",
        "mesh_step", "mesh_strips", "mesh_line", "mesh_kerb_stripe", "mesh_start_line", "mesh_seam_gap", "mesh_seam",
        "mesh_mark_gap", "mesh_mark", "mesh_mark_width", "mesh_mark_sides",
        "mesh_wall_height", "mesh_wall_stripe", "mesh_chunk",
        "mesh_far_step", "mesh_far_turn", "mesh_far_line", "mesh_near", "mesh_slope_ratio", "mesh_ground_drop", "mesh_ground_tile", "road_reach",
        "_surfaces", "_x", "_z", "_y", "_tx", "_tz", "_h", "_k", "_grade", "_bank", "_half",
        "_kerb_l", "_grass_l", "_wall_l", "_kerb_r", "_grass_r", "_wall_r",
        "_dh", "_dk", "_dy", "_dgrade", "_dbank", "_bank_rate", "_dxs", "_dzs", "_qa", "_built",
    )

    def __setattr__(self, name: str, value) -> None:
        if getattr(self, "_built", False):
            raise AttributeError(f"Track is read-only (cannot set {name})")
        object.__setattr__(self, name, value)

    def __init__(self, entry: dict) -> None:
        points = entry["control_points"]
        px = [float(point["x_m"]) for point in points]
        pz = [float(point["z_m"]) for point in points]
        count = len(px)
        py = [float(point["y_m"]) for point in points]
        widths = [float(point["width_m"]) for point in points]
        slopes = [tan(radians(point["bank_deg"])) for point in points]
        gaps = [hypot(px[(i + 1) % count] - px[i], pz[(i + 1) % count] - pz[i]) for i in range(count)]
        dense = _dense_points(px, pz, py, widths, slopes, gaps, entry["table"]["dense_step_m"])
        for column in dense:
            column.append(column[0])  # 末尾に、頭の点を足して閉じる（次の点を、番号＋1で引く）
        # 細かい点列の、頭からの長さ。これを、等間隔に取り直す。
        cum = []
        total = 0.0
        ax, az = dense[0][0], dense[1][0]  # 1つ前の点。頭の点は、自分との間なので、長さ0から始まる
        for bx, bz in zip(dense[0], dense[1]):
            total += hypot(bx - ax, bz - az)
            cum.append(total)
            ax, az = bx, bz
        n = max(MIN_SAMPLES, int(round(total / entry["table"]["sample_step_m"])))
        ds = total / n
        places = []  # 表の点ごとの、(細かい点列の区間, 区間の中の位置 0〜1)
        j = 0
        for i in range(n):
            s = i * ds
            j = bisect_left(cum, s, j + 1) - 1  # 前の区間から先で、終わりが s に届く、初めの区間
            seg = cum[j + 1] - cum[j]
            places.append((j, (s - cum[j]) / seg if seg > 0.0 else 0.0))
        xs, zs, ys, width, bank = ([column[j] + u * (column[j + 1] - column[j]) for j, u in places] for column in dense)
        half = [0.5 * value for value in width]
        # 点ごとの値：接線、向き（巻き戻さない）、曲率、勾配。
        dxs, dzs = _changes(xs), _changes(zs)
        chords = [atan2(dz, dx) for dx, dz in zip(dxs, dzs)]  # 区間ごとの、点 i から点 i+1 への向き
        tx, tz, hd, kap, grade = [], [], [], [], []
        heading = None
        for i in range(n):
            b = i + 1 if i + 1 < n else 0
            dx = xs[b] - xs[i - 1]
            dz = zs[b] - zs[i - 1]
            ln = hypot(dx, dz)
            tx.append(dx / ln)
            tz.append(dz / ln)
            angle = atan2(tz[i], tx[i])
            heading = angle if heading is None else heading + _wrap_pi(angle - heading)
            hd.append(heading)
            kap.append(_wrap_pi(chords[i] - chords[i - 1]) / ds)
            grade.append((ys[b] - ys[i - 1]) / (2.0 * ds))
        edges = _side_edges(entry, half, ds)
        self.track_id = entry["id"]  # コースの id
        self.length = total  # 全長（m）
        self.n = n  # 表の点の数（＝区間の数）
        self.ds = ds  # 表の刻み（m）
        self.turning = hd[n - 1] + _wrap_pi(hd[0] - hd[n - 1]) - hd[0]  # 1周の向きの変化（rad）。ふつうの輪なら ±2π
        self._surfaces = tuple(Surface(name, *(float(entry["surfaces"][name][key]) for key in Surface._fields[1:])) for name in SURFACES)  # 引くのは surface()
        self.wall_slope_max = float(entry["table"]["wall_slope_max"])  # 壁の寄り方の上限（コースに沿って1 m進む間に、壁の位置が変わる m）
        self.wall_restitution = float(entry["wall"]["restitution"])  # 壁の反発（0〜1）
        self.wall_friction = float(entry["wall"]["friction"])  # 壁の摩擦
        self.line_s = float(entry["line"]["s_m"])  # スタートラインの、コースに沿った距離（m）
        self.checkpoints = tuple(float(s) for s in entry["checkpoints_s_m"])  # 通過点の、コースに沿った距離（m）。ラインの後に通る順
        grid = entry["grid"]
        self.grid_slots = int(grid["slots"])  # スタートの枠の数
        self.grid_first_gap = float(grid["first_gap_m"])  # スタートラインから、枠0まで（m。ラインの手前）
        self.grid_slot_gap = float(grid["slot_gap_m"])  # 隣の番号の枠までの、コースに沿った間隔（m）
        self.grid_lateral = float(grid["lateral_m"]) if grid["pole_side"] == SIDE_LEFT else -float(grid["lateral_m"])  # 枠0の、横のずれ（m）。番号ごとに、左右を入れ替える
        # メッシュ用の数値の寸法（コースの項目の mesh）。使うのは mesh_chunks()。
        self.mesh_step = float(entry["mesh"]["step_m"])  # 断面の間隔の目安（m）
        self.mesh_strips = int(entry["mesh"]["road_strips"])  # 路面を、幅の向きに割る数
        self.mesh_line = float(entry["mesh"]["line_m"])  # 舗装の端の白線の幅（m）
        self.mesh_kerb_stripe = float(entry["mesh"]["kerb_stripe_m"])  # 縁石の、赤と白の1つずつの長さ（m。コースに沿って）
        self.mesh_start_line = float(entry["mesh"]["start_line_m"])  # スタート線の帯の長さ（m。コースに沿って）
        self.mesh_seam_gap = float(entry["mesh"]["seam_gap_m"])  # 路面の継ぎ目の間隔の目安（m）
        self.mesh_seam = float(entry["mesh"]["seam_m"])  # 路面の継ぎ目の帯の長さ（m。コースに沿って）
        self.mesh_mark_gap = float(entry["mesh"]["mark_gap_m"])  # 路面の印の間隔の目安（m）
        self.mesh_mark = float(entry["mesh"]["mark_m"])  # 路面の印の長さ（m。コースに沿って）
        self.mesh_mark_width = float(entry["mesh"]["mark_width_m"])  # 路面の印の幅（m）
        self.mesh_mark_sides = tuple(float(share) for share in entry["mesh"]["mark_sides"])  # 路面の印の、横の位置（舗装の半分に対する割合）。(間隔の頭の列, 半分ずらした列)
        self.mesh_wall_stripe = float(entry["mesh"]["wall_stripe_m"])  # 壁の、2色の1つずつの長さ（m。コースに沿って）
        self.mesh_wall_height = float(entry["mesh"]["wall_height_m"])  # 壁の高さ（m）
        self.mesh_chunk = float(entry["mesh"]["chunk_m"])  # 塊の長さの目安（m）
        self.mesh_far_step = float(entry["mesh"]["far_step_m"])  # 遠い版の、断面の間隔の目安（m）。mesh_step の整数倍
        self.mesh_far_turn = radians(float(entry["mesh"]["far_turn_deg"]))  # 遠い版の隣の断面と、向きの差がこれ（rad）を超えたら、間の断面も入れる
        self.mesh_far_line = float(entry["mesh"]["far_line_m"])  # 遠い版の、白線の幅（m）
        self.mesh_near = float(entry["mesh"]["near_m"])  # カメラから、塊の円の端までが、これ（m）より近い塊を、近い版で描く。使うのは、描く側
        self.mesh_slope_ratio = float(entry["mesh"]["slope_ratio"])  # 法面の傾き。高さ1に対する、横の長さ
        self.mesh_ground_drop = float(entry["mesh"]["ground_drop_m"])  # 遠い地面の板を、コースのいちばん低い所より、下げる量（m）
        self.mesh_ground_tile = float(entry["mesh"]["ground_tile_m"])  # 遠い地面の板を割る、四角の大きさの上限（m）。使うのは、描く側
        self._x = tuple(xs)
        self._z = tuple(zs)
        self._y = tuple(ys)
        self._tx = tuple(tx)
        self._tz = tuple(tz)
        self._h = tuple(hd)
        self._k = tuple(kap)
        self._grade = tuple(grade)
        self._bank = tuple(bank)
        self._half = tuple(half)  # 幅の半分＝中心線から舗装の端まで（左右同じ）
        self._kerb_l, self._grass_l, self._wall_l = edges[SIDE_LEFT]  # 中心線から、左の縁石の端、芝の端、壁まで
        self._kerb_r, self._grass_r, self._wall_r = edges[SIDE_RIGHT]  # 中心線から、右の縁石の端、芝の端、壁まで
        # 区間ごとの差（区間 i は、点 i から点 i+1 まで）。
        self._dh = tuple([_wrap_pi(change) for change in _changes(hd)])
        self._dk = _changes(kap)
        self._dy = _changes(ys)
        self._dgrade = _changes(grade)
        self._dbank = _changes(bank)
        self._bank_rate = tuple([change / ds for change in self._dbank])
        self._dxs = dxs
        self._dzs = dzs
        # 照会の、区間の中の位置を求める式の、2次の項。
        self._qa = tuple([-(dx * dtx + dz * dtz) for dx, dtx, dz, dtz in zip(dxs, _changes(tx), dzs, _changes(tz))])
        self.road_reach = hypot(ROAD_AT_REACH * ds, max(max(self._wall_l), max(self._wall_r)))  # 表の点1つが「道の上」と答えうる範囲の、点からの距離の上限（m）。使うのは road_at()
        self._built = True  # ここから後は、書き換えられない

    def surface(self, name: str) -> Surface:
        """路面の種類（SURFACES のどれか）の値。知らない名は KeyError。"""
        return self._surfaces[SURFACE_INDEX[name]]

    def sample(self, index: int) -> tuple:
        """表の点1つ。返すのは (x, z, 向き, 曲率, 幅の半分, 左の壁, 右の壁)。向きは、巻き戻さない値。"""
        return (
            self._x[index], self._z[index], self._h[index], self._k[index],
            self._half[index], self._wall_l[index], self._wall_r[index],
        )

    def wall_lines(self) -> tuple:
        """左右の壁の、表の点ごとの位置。返すのは ((左の x の並び, 左の z の並び), (右の x の並び, 右の z の並び))。"""
        xs, zs, tx, tz = self._x, self._z, self._tx, self._tz
        return (
            ([x - wall * along for x, wall, along in zip(xs, self._wall_l, tz)], [z + wall * along for z, wall, along in zip(zs, self._wall_l, tx)]),
            ([x + wall * along for x, wall, along in zip(xs, self._wall_r, tz)], [z - wall * along for z, wall, along in zip(zs, self._wall_r, tx)]),
        )

    def bounds(self) -> tuple:
        """コースの範囲。返すのは (x_min, x_max, z_min, z_max)（m）。左右の壁の点の外接箱に、余白 BOUNDS_MARGIN_M を足した値。

        車の位置は、いつも、この内（リプレイの、位置の量子化の範囲。cp_core/replay.py）。呼ぶたびに計算する（使うのは、走行ごとに1回）。
        """
        (left_x, left_z), (right_x, right_z) = self.wall_lines()
        return (
            min(*left_x, *right_x) - BOUNDS_MARGIN_M, max(*left_x, *right_x) + BOUNDS_MARGIN_M,
            min(*left_z, *right_z) - BOUNDS_MARGIN_M, max(*left_z, *right_z) + BOUNDS_MARGIN_M,
        )

    def nearest_index(self, x: float, z: float) -> int:
        """全部の点を見て、いちばん近い点の番号を返す。"""
        xs = self._x
        zs = self._z
        best = 0
        best_d2 = -1.0
        for i in range(self.n):
            dx = xs[i] - x
            dz = zs[i] - z
            d2 = dx * dx + dz * dz
            if best_d2 < 0.0 or d2 < best_d2:
                best_d2 = d2
                best = i
        return best

    def _locate(self, x: float, z: float, i: int, steps: int) -> tuple:
        """区間 i から、前後へ steps 点まで歩いて、(x, z) が入る区間を探す。返すのは (探し当てたか, 区間, 区間の中の位置 0〜1)。"""
        n = self.n
        xs = self._x
        zs = self._z
        tx = self._tx
        tz = self._tz
        a0 = (x - xs[i]) * tx[i] + (z - zs[i]) * tz[i]
        a1 = 0.0
        found = False
        while steps > 0:
            if a0 < 0.0:
                i = i - 1 if i > 0 else n - 1
                a1 = a0
                a0 = (x - xs[i]) * tx[i] + (z - zs[i]) * tz[i]
                if a0 >= 0.0:
                    found = True
                    break
                steps -= 1
                continue
            j = i + 1 if i + 1 < n else 0
            a1 = (x - xs[j]) * tx[j] + (z - zs[j]) * tz[j]
            if a1 < 0.0:
                found = True
                break
            i = j
            a0 = a1
            steps -= 1
        if not found:
            # 探し当てられなかった（曲率の中心を越えた所など）。区間の端に寄せる。
            return False, i, 0.0 if a0 < 0.0 else 1.0
        den = a0 - a1
        t = a0 / den if den > 1e-12 else 0.0
        qa = self._qa[i]
        if qa > 1e-9 or qa < -1e-9:
            # f(t) = a0 + t × (a1 − a0 − qa) + qa × t² の根へ、ニュートン法を1回
            b = a1 - a0 - qa
            f = a0 + t * b + qa * t * t
            fp = b + 2.0 * qa * t
            if fp < -1e-12:
                t -= f / fp
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
        return True, i, t

    def query(self, x: float, z: float, hint=None) -> TrackQuery:
        """照会。位置 (x, z) を、コースの表から引く。hint は、前回の区間の番号（TrackQuery.index）。無ければ None。"""
        n = self.n
        requeried = False
        found = False
        i = 0
        t = 0.0
        if hint is not None:
            found, i, t = self._locate(x, z, hint % n, QUERY_MAX_WALK)
            if not found:
                requeried = True  # 前回の区間の近くに無い。全部を探して、取り直す
        if not found:
            start = self.nearest_index(x, z)
            found, i, t = self._locate(x, z, start - 1 if start > 0 else n - 1, n)
        if t >= 1.0:
            # 区間の終わりちょうどは、次の区間の頭として返す（コースに沿った距離が、全長に届かない）。
            i = i + 1 if i + 1 < n else 0
            t = 0.0
        j = i + 1 if i + 1 < n else 0
        tx = self._tx
        tz = self._tz
        px = self._x[i] + t * self._dxs[i]
        pz = self._z[i] + t * self._dzs[i]
        nx = -(tz[i] + t * (tz[j] - tz[i]))
        nz = tx[i] + t * (tx[j] - tx[i])
        lateral = ((x - px) * nx + (z - pz) * nz) / sqrt(nx * nx + nz * nz)
        heading = self._h[i] + t * self._dh[i]
        if heading > pi:
            heading -= TWO_PI
        elif heading <= -pi:
            heading += TWO_PI
        half = self._half[i] + t * (self._half[j] - self._half[i])
        wall_left = self._wall_l[i] + t * (self._wall_l[j] - self._wall_l[i])
        wall_right = self._wall_r[i] + t * (self._wall_r[j] - self._wall_r[i])
        bank_slope = self._bank[i] + t * self._dbank[i]
        result = object.__new__(TrackQuery)  # 頭の値を入れずに作る（全部の項目を、すぐ下で入れる。毎tick呼ばれるので、2度入れない）
        result.index = i
        result.s = (i + t) * self.ds
        result.lateral = lateral
        result.heading = heading
        result.curvature = self._k[i] + t * self._dk[i]
        result.surface = SURFACE_ASPHALT if -half <= lateral <= half else self._run_off_surface(lateral, i, j, t)
        result.half_left = half
        result.half_right = half
        result.wall_left = wall_left
        result.wall_right = wall_right
        result.to_wall_left = wall_left - lateral
        result.to_wall_right = wall_right + lateral
        result.height = self._y[i] + t * self._dy[i] + lateral * bank_slope
        result.grade = self._grade[i] + t * self._dgrade[i]
        result.bank_slope = bank_slope
        result.bank_rate = self._bank_rate[i]
        result.requeried = requeried
        return result

    def _run_off_surface(self, lateral: float, i: int, j: int, t: float) -> str:
        """舗装の外の、路面の種類。i と j は、区間の両端の点、t は、区間の中の位置（0〜1）。壁の外も、いちばん外の帯の種類を返す。"""
        if lateral > 0.0:
            reach, kerb, grass, wall = lateral, self._kerb_l, self._grass_l, self._wall_l
        else:
            reach, kerb, grass, wall = -lateral, self._kerb_r, self._grass_r, self._wall_r
        if reach <= kerb[i] + t * (kerb[j] - kerb[i]):
            return SURFACE_KERB
        grass_edge = grass[i] + t * (grass[j] - grass[i])
        if reach <= grass_edge or wall[i] + t * (wall[j] - wall[i]) - grass_edge <= GRAVEL_MIN_M:
            return SURFACE_GRASS
        return SURFACE_GRAVEL

    def _locate_s(self, s: float) -> tuple:
        """コースに沿った距離 s（m。1周で折り返す）の、区間。返すのは (区間の頭の点, 次の点, 区間の中の位置 0〜1)。"""
        n = self.n
        f = (s % self.length) / self.ds
        i = int(f)
        if i >= n:
            i = n - 1
        return i, i + 1 if i + 1 < n else 0, f - i

    def surface_at(self, s: float, lateral: float) -> str:
        """コースに沿った距離 s（m）と、横のずれ lateral（m。左が正）の所の、路面の種類。照会を通さない、安い口（車輪ごとに引く）。"""
        i, j, t = self._locate_s(s)
        half = self._half[i] + t * (self._half[j] - self._half[i])
        return SURFACE_ASPHALT if -half <= lateral <= half else self._run_off_surface(lateral, i, j, t)

    def height_at(self, s: float, lateral: float = 0.0) -> float:
        """コースに沿った距離 s（m）と、横のずれ lateral（m。左が正）の所の、路面の高さ（m）。照会の height と、同じ式。"""
        i, _, t = self._locate_s(s)
        return self._y[i] + t * self._dy[i] + lateral * (self._bank[i] + t * self._dbank[i])

    def side_at(self, s: float, side: str) -> tuple:
        """コースに沿った距離 s（m）の、側 side（SIDES のどちらか）の、路肩の境。返すのは (縁石の端, 芝の端, 壁)。どれも、中心線からの距離（m）。"""
        if side not in SIDES:
            raise ValueError(f"side={side!r} must be one of {SIDES}")
        i, j, t = self._locate_s(s)
        columns = (self._kerb_l, self._grass_l, self._wall_l) if side == SIDE_LEFT else (self._kerb_r, self._grass_r, self._wall_r)
        return tuple(column[i] + t * (column[j] - column[i]) for column in columns)

    def slopes(self, query: TrackQuery, heading: float) -> tuple:
        """車の向き heading（rad）から見た、路面の傾き。返すのは (前後, 左右)。前が高い、左が高い、が正。query は、車の位置の照会の結果。

        コースに沿った傾きは (勾配 ＋ 横のずれ × バンクの傾きの変化) ÷ (1 − 曲率 × 横のずれ)。バンクの傾きの変化を入れないと、
        バンクが変わる所の路肩で、大きく外れる（試作の実測。壁までの全部で、最大0.13）。
        """
        # 横のずれが、曲率の中心へ近づくと、割る数が0へ向かう。壁の内では FOLD_MARGIN より小さくならない（内側の折り返しの検査）。
        along = (query.grade + query.lateral * query.bank_rate) / max(FOLD_MARGIN, 1.0 - query.curvature * query.lateral)
        angle = heading - query.heading
        ca, sa = cos(angle), sin(angle)
        return ca * along + sa * query.bank_slope, ca * query.bank_slope - sa * along

    def pose_at(self, s: float, lateral: float = 0.0) -> tuple:
        """コースに沿った距離 s（m。1周で折り返す）と、横のずれ lateral（m。左が正）から、位置と向きを引く。返すのは (x, z, 向き)。"""
        n = self.n
        f = (s % self.length) / self.ds
        i = int(f)
        if i >= n:
            i = n - 1
        t = f - i
        j = i + 1 if i + 1 < n else 0
        nx = -(self._tz[i] + t * (self._tz[j] - self._tz[i]))
        nz = self._tx[i] + t * (self._tx[j] - self._tx[i])
        ln = sqrt(nx * nx + nz * nz)
        heading = self._h[i] + t * self._dh[i]
        if heading > pi:
            heading -= TWO_PI
        elif heading <= -pi:
            heading += TWO_PI
        return self._x[i] + t * self._dxs[i] + lateral * nx / ln, self._z[i] + t * self._dzs[i] + lateral * nz / ln, heading

    def slot_pose(self, k: int) -> tuple:
        """スタートの枠 k（0〜枠の数−1）の、車を置く位置。返すのは (x, z, 向き)。無い番号は IndexError。

        ラインの手前に、番号の順に並ぶ。横のずれは、番号ごとに、左右を入れ替える（枠0の側は、コースの項目の pole_side）。
        """
        if not 0 <= k < self.grid_slots:
            raise IndexError(f"grid slot {k} does not exist ({self.track_id} has {self.grid_slots})")
        s = self.line_s - self.grid_first_gap - k * self.grid_slot_gap
        return self.pose_at(s, self.grid_lateral if k % 2 == 0 else -self.grid_lateral)

    def start_pose(self) -> tuple:
        """スタート位置（スタートの枠0）。返すのは (x, z, 向き)。"""
        return self.slot_pose(0)

    def wall_contact(self, query: TrackQuery, heading: float, half_length: float, half_width: float) -> tuple:
        """車（向きつきの長方形。中心が照会の点）の、壁へのめり込み。返すのは (めり込み m, 側)。側は、+1＝左の壁、−1＝右の壁、0＝無し。

        heading は、車の向き（rad）。half_length、half_width は、車体の半長と半幅（m）。
        """
        # 割り切り：長方形を、車の中心の区間の法線へ投影する（壁の曲がりを見ない）。外側の壁の半径は、いちばんきついT7でも約30 mで、
        # 車の前後の端の誤差は約0.07 m（見積もり）。内側は、多めに押し戻すだけ。見直す時：車同士の接触（段3）。
        angle = heading - query.heading
        extent = abs(sin(angle)) * half_length + abs(cos(angle)) * half_width
        pen_left = query.lateral + extent - query.wall_left
        pen_right = extent - query.lateral - query.wall_right
        if pen_left > 0.0 and pen_left >= pen_right:
            return pen_left, 1
        if pen_right > 0.0:
            return pen_right, -1
        return 0.0, 0

    def push_out(self, query: TrackQuery, x: float, z: float, wvx: float, wvz: float, heading: float, half_length: float, half_width: float) -> tuple:
        """壁の押し戻し。返すのは (x, z, wvx, wvz, 当たっているか, 壁へ向かっていた速さ m/s)。

        query は、位置 (x, z) の照会の結果。wvx、wvz は、世界座標での速度（m/s）。heading は、車の向き（rad）。
        めり込んだ分を、壁の法線の向きに押し戻す。壁へ向かう速度は、反発の割合で跳ね返し、壁に沿う速度は、摩擦で減らす。
        割り切り：向きとヨーレートは、変えない（壁に当たって回り込む動きを、作っていない）。段1の「運転役と drive」で、3つの形（ヨーレートを
        0.7倍、角に受けた力、進む向きへ合わせる）を比べたが、どれも、いまの形より大きく回る場合が多かった。
        見直す時：段4の数値合わせ。1回目の試走の感想で、前倒しする（受ける口は、車両モデルの Car.relocate() に、もうある）。
        """
        pen, side = self.wall_contact(query, heading, half_length, half_width)
        if side == 0:
            return x, z, wvx, wvz, False, 0.0
        ch = cos(query.heading)
        sh = sin(query.heading)
        nx = -sh * side  # 壁へ向かう法線
        nz = ch * side
        x -= nx * pen
        z -= nz * pen
        vn = wvx * nx + wvz * nz
        impact = 0.0
        if vn > 0.0:
            impact = vn
            vt = wvx * ch + wvz * sh
            loss = self.wall_friction * (1.0 + self.wall_restitution) * vn
            if vt > loss:
                vt -= loss
            elif vt < -loss:
                vt += loss
            else:
                vt = 0.0
            vn_after = -self.wall_restitution * vn
            wvx = vt * ch + vn_after * nx
            wvz = vt * sh + vn_after * nz
        return x, z, wvx, wvz, True, impact

    # --- メッシュ用の数値 ---
    def _across(self, s: float) -> MeshRow:
        """コースに沿った距離 s（m。0以上、全長未満）の所の断面。表の点の間は、線形に補う（位置は pose_at、高さは height_at と同じ式）。"""
        i, j, t = self._locate_s(s)
        nx = -(self._tz[i] + t * (self._tz[j] - self._tz[i]))
        nz = self._tx[i] + t * (self._tx[j] - self._tx[i])
        ln = sqrt(nx * nx + nz * nz)
        return MeshRow(
            self._x[i] + t * self._dxs[i], self._z[i] + t * self._dzs[i], nx / ln, nz / ln,
            self._y[i] + t * self._dy[i], self._bank[i] + t * self._dbank[i],
            self._half[i] + t * (self._half[j] - self._half[i]), self._band_ends(s, SIDE_LEFT), self._band_ends(s, SIDE_RIGHT),
        )

    def _mesh_rows(self) -> tuple:
        """1周の断面。返すのは (断面の並び, 断面の間隔 m)。1周を、等しい間隔（約 mesh_step m）で分ける。1周で閉じるので、断面の間の数も、同じ。"""
        count = max(MESH_MIN_SEGMENTS, int(round(self.length / self.mesh_step)))
        spacing = self.length / count
        return [self._across(index * spacing) for index in range(count)], spacing

    def mesh_ground_y(self, rows=None) -> float:
        """遠い地面の板の高さ（m）。どの断面の、舗装、縁石、芝、壁の下端よりも、mesh_ground_drop m 低い。塊を作らずに、断面だけから決める
        （法面の下端が、この高さに頼るため）。rows は、もう作ってある断面の並び（_mesh_rows()）。無ければ、ここで作る。
        """
        # 断面1つの中は、高さが横のずれに比例する直線なので、いちばん低いのは、両端（左右の壁の下端）のどちらか。
        rows = self._mesh_rows()[0] if rows is None else rows
        return min(min(row.height(row.left[2]), row.height(-row.right[2])) for row in rows) - self.mesh_ground_drop

    def outside_height(self, s: float, lateral: float, ground_y: float) -> float:
        """壁の外の、法面か、遠い地面の高さ（m）。コースに沿った距離 s（m）と、横のずれ lateral（m。左が正。壁の外）の所。景観物の足元に使う。

        ground_y は、遠い地面の板の高さ（mesh_ground_y()）。壁の内なら、壁の下端の高さ。
        """
        # 割り切り：見るのは、この区間の道の法面だけ。向かいの道の法面が重なる所（ヘアピンの前後の、2本の道の間）では、足元が、その法面に埋まる。見直す時：道と道の間に、景観物を置くとき。
        wall = self.side_at(s, SIDE_LEFT if lateral > 0.0 else SIDE_RIGHT)[2]
        foot = self.height_at(s, wall if lateral > 0.0 else -wall)
        return max(ground_y, foot - max(0.0, abs(lateral) - wall) / self.mesh_slope_ratio)

    def road_at(self, x: float, z: float):
        """位置 (x, z) が、どこかの区間の、壁の内（舗装か路肩）にあれば、そのコースに沿った距離（m）。どこでも壁の外なら None。

        照会（query）は、いちばん近い中心線の道だけを答える。ここは、全部の区間を見る（近い道の壁の外でも、向かいの道の広い路肩の内のことがある）。
        当たりえない点は、飛ばす。答えは、頭から1点ずつ見るのと同じ：
          点 i に当たるのは、点 i からの距離が、届く上限 road_reach 以下のときだけ（接線に沿って ROAD_AT_REACH × ds まで、横は壁まで）。
          表の点は、細かい点列の折れ線の上に、折れ線に沿って ds おきに並ぶ（ds は、間引いた後の弦の長さではない）。点 i から点 i＋k までの直線の距離は、
          折れ線に沿った長さ k × ds 以下。だから、点 i から上限を beyond だけ超えて離れていれば、点 i＋k からも、少なくとも beyond − k × ds は超えている。
          k が beyond ÷ ds より小さい間は、当たらない。切り捨てた数だけ進むと、飛ばす点は、どれも上限より ds 以上遠く、丸めの差では、答えが変わらない。
        """
        ds, reach = self.ds, self.road_reach
        xs, zs = self._x, self._z
        i = 0
        while i < self.n:
            dx, dz = x - xs[i], z - zs[i]
            beyond = hypot(dx, dz) - reach
            if beyond > ds:
                i += int(beyond / ds)
                continue
            tx, tz = self._tx[i], self._tz[i]
            if abs(dx * tx + dz * tz) <= ROAD_AT_REACH * ds and -self._wall_r[i] < dz * tx - dx * tz < self._wall_l[i]:
                return i * ds
            i += 1
        return None

    def _band_ends(self, s: float, side: str) -> tuple:
        """側 side の、描く帯の境 (縁石の端, 芝の端, 壁)。中心線からの距離（m）。路面の種類の境（_run_off_surface）と同じ所にする。

        グラベルの幅が GRAVEL_MIN_M 以下の所は、壁まで芝（芝の端が、壁より外にある所も、ここに入る）。
        """
        kerb, grass, wall = self.side_at(s, side)
        return kerb, wall if wall - grass <= GRAVEL_MIN_M else grass, wall

    def _outline(self, row: MeshRow, ground_y: float) -> tuple:
        """断面1つの、路肩の点。近い版も遠い版も、隣の塊も、この同じ点を使う（値が等しいので、境に、すき間ができない）。

        返すのは (縁石, 芝, グラベル, 法面, 壁)。帯の4つは (点4つ（右の外, 右の内, 左の内, 左の外）, 右の幅, 左の幅)、壁は、点4つ（右の下, 右の上,
        左の下, 左の上）。ground_y は、遠い地面の板の高さ（m）。
        """
        right, left = (row.half, *row.right), (row.half, *row.left)  # 右と左の、帯の境（舗装の端、縁石の端、芝の端、壁）
        right_points, left_points = [row.point(-lat) for lat in right], [row.point(lat) for lat in left]
        bands = [
            ((right_points[k + 1], right_points[k], left_points[k], left_points[k + 1]), right[k + 1] - right[k], left[k + 1] - left[k])
            for k in range(len(SIDE_BANDS))
        ]
        # 法面。壁の下端から、外側へ、地面の板の少し下まで。
        # 割り切り：地面が平らな1枚の板なので、法面の長さは、コースの高さに比例する。高低差の大きいコースでは、曲がりの内側で中心へ届いて面が裏返り、
        # 隣の道にも、かぶさる（裏返りは、tests/test_track.py が、定義データの全部のコースで見る）。見直す時：カスミ・ヒルズを足すとき。
        bottom = ground_y - MESH_SLOPE_SINK_M
        right_m, left_m = ((points[-1][1] - bottom) * self.mesh_slope_ratio for points in (right_points, left_points))
        ends = [(row.x + row.nx * lat, bottom, row.z + row.nz * lat) for lat in (-right[-1] - right_m, left[-1] + left_m)]
        slope = (ends[0], right_points[-1], left_points[-1], ends[1]), right_m, left_m
        top = self.mesh_wall_height
        return *bands, slope, (right_points[-1], row.point(-right[-1], top), left_points[-1], row.point(left[-1], top))

    def _ribbon_parts(self, rows: list, outlines: list, stripes: list, strips: int, line_m: float) -> tuple:
        """塊1つの、断面をつないだ部品。rows は、断面（MeshRow）を、コースに沿った順に並べたもの（断面の間の数＋1 本）。outlines は、その _outline()。
        stripes は、断面の間ごとの、(縁石の色（0＝赤、1＝白）, 壁の色（0＝明るい、1＝暗い）)。strips は、路面を、幅の向きに割る数。line_m は、白線の幅。

        頂点は、断面ごとに、右（横のずれが負）から左へ並べる。隣り合う四角形は、頂点を共有する。
        上を向く四角形は、(右の手前, 左の手前, 左の先)、(右の手前, 左の先, 右の先)。壁は、コースの側を向く。
        """
        road, lines, bands, wall = [], [], ([], [], [], []), []  # bands は、縁石、芝、グラベル、法面
        for row, outline in zip(rows, outlines):
            inner = row.half - line_m  # 路面の端（白線の内側）
            road += [row.point(-inner + 2.0 * inner * index / strips) for index in range(strips + 1)]
            asphalt = outline[0][0]  # 縁石の帯の4点。内の2点が、舗装の端
            lines += (asphalt[1], row.point(-inner), row.point(inner), asphalt[2])
            for vertices, band in zip(bands, outline):
                vertices += band[0]
            wall += outline[-1]
        road_triangles, line_triangles, kerb_triangles, wall_triangles = [], [], ([], []), ([], [])
        grass_triangles, gravel_triangles, slope_triangles = [], [], []
        across = strips + 1
        for k, (kerb_colour, wall_colour) in enumerate(stripes):
            for index in range(strips):
                a, b = k * across + index, (k + 1) * across + index
                road_triangles += quad(a, a + 1, b + 1, b)
            a, b = k * 4, (k + 1) * 4
            line_triangles += quad(a, a + 1, b + 1, b) + quad(a + 2, a + 3, b + 3, b + 2)
            band_triangles = (kerb_triangles[kerb_colour], grass_triangles, gravel_triangles, slope_triangles)
            for triangles, (_, right, left), (_, right_next, left_next) in zip(band_triangles, outlines[k], outlines[k + 1]):
                triangles += _band(a, b, right, right_next) + _band(a + 2, b + 2, left, left_next)
            # 壁。頂点は、断面ごとに（右の下, 右の上, 左の下, 左の上）。右の壁は左（コースの側）を、左の壁は右を向く。
            wall_triangles[wall_colour].extend(quad(a, b, b + 1, a + 1) + quad(a + 2, a + 3, b + 3, b + 2))
        kerb, grass, gravel, slope = bands
        parts = (
            (MESH_ROAD, road, road_triangles), (MESH_LINE, lines, line_triangles),
            (MESH_KERB_RED, kerb, kerb_triangles[0]), (MESH_KERB_WHITE, kerb, kerb_triangles[1]),
            (MESH_GRASS, grass, grass_triangles), (MESH_GRAVEL, gravel, gravel_triangles),
            (MESH_WALL, wall, wall_triangles[0]), (MESH_WALL_DARK, wall, wall_triangles[1]), (MESH_SLOPE, slope, slope_triangles),
        )
        return tuple(MeshPart(name, MESH_ROLES[name], tuple(vertices), tuple(triangles)) for name, vertices, triangles in parts if triangles)

    def _bars_part(self, name: str, bars, length_m: float, lift_m: float, rows: list, spacing: float) -> MeshPart:
        """路面の上に重ねる帯の部品（スタート線、継ぎ目、路面の印）。bars の1つごとに、上を向く四角形1つ。空なら、三角形の無い部品。

        bars は、(コースに沿った距離 m, 横の範囲) の並び。距離は、帯の真ん中（長さは length_m）。横の範囲は、右の端と左の端の2つで、どちらも
        (割合, ずれ m)：横のずれ（左が正）＝ 割合 × 舗装の幅の半分 ＋ ずれ。舗装の端から 0.2 m 内側までなら ((-1, 0.2), (1, -0.2))。
        高さは、照会の高さでなく、下の路面のメッシュの面から lift_m 浮かせる：前と後ろの断面（rows。間隔 spacing m）の間を、直線で補う（バンクが急に変わる
        所では、照会の高さと数 cm 違い、帯が沈む）。断面の間がねじれている所では、路面の四角形（三角形2つ）が、直線で補った面から、
        四角形の幅 × バンクの傾きの差 ÷ 4 まで外れるので、その分も浮かせる。
        """
        vertices, triangles = [], []
        for place, span in bars:
            first = len(vertices)
            for s in ((place - 0.5 * length_m) % self.length, (place + 0.5 * length_m) % self.length):
                row = self._across(s)
                index = min(int(s / spacing), len(rows) - 1)
                share = s / spacing - index
                here, there = rows[index], rows[(index + 1) % len(rows)]
                twist = abs(there.bank - here.bank) * 2.0 * row.half / self.mesh_strips * 0.25
                bed = row._replace(y=here.y + share * (there.y - here.y), bank=here.bank + share * (there.bank - here.bank))
                vertices += [bed.point(share_of_half * row.half + offset_m, lift_m + twist) for share_of_half, offset_m in span]
            triangles += quad(first, first + 1, first + 3, first + 2)
        return MeshPart(name, MESH_ROLES[name], tuple(vertices), tuple(triangles))

    def mesh_chunks(self) -> tuple:
        """メッシュ用の数値。返すのは、塊（MeshChunk）の並び（コースに沿った順）。同じ表からは、同じ数値。呼ぶたびに作る（起動時に1度呼ぶ）。

        1周を、等しい間隔（約 mesh_step m）の断面で分け、断面の間を、塊（約 mesh_chunk m）にまとめる。どの断面の間も、塊のどれか1つに入る。
        最後の断面は、頭の断面へつなぐ（1周の継ぎ目）。頂点は、ロジックの座標。面の向きは、(b−a)×(c−a) が外向き。
        塊は、近い版と遠い版の、2つの形を持つ。両端の断面と、路肩の点（_outline()）は、2つの版で同じ。
        """
        rows, spacing = self._mesh_rows()
        count = len(rows)
        ground_y = self.mesh_ground_y(rows)
        outlines = [self._outline(row, ground_y) for row in rows]
        # 縁石と壁の色。断面の間の、真ん中の距離 ÷ 1つの色の長さ の、切り捨ての偶奇（端の距離で決めると、丸めの差で、隣と同じ色になる）。
        # 割り切り：断面の間の中は、1色。断面の間隔が、1つの色の長さを割り切るときだけ、模様が保たれる（いまは、近い版の断面も縁石も 4 m、
        # 遠い版の断面も壁も 8 m。遠い版の縁石は、1色）。割り切れないと、色の長さが不ぞろいになり、1つの色より広いと、色が抜ける。
        # 1周の継ぎ目では、同じ色が続くことがある。見直す時：縞の長さか、断面の間隔を変えるとき。
        stripes = [tuple(int((k + 0.5) * spacing / stripe) % 2 for stripe in (self.mesh_kerb_stripe, self.mesh_wall_stripe)) for k in range(count)]
        # 路面の継ぎ目。1周を、約 mesh_seam_gap m の等しい間隔に割り、ラインから半分ずらした所に置く。
        seam_count = max(1, int(round(self.length / self.mesh_seam_gap)))
        across = ((-1.0, self.mesh_line), (1.0, -self.mesh_line))  # 継ぎ目の横の範囲。白線の内側いっぱい
        seams = sorted(((self.line_s + (k + 0.5) * self.length / seam_count) % self.length, across) for k in range(seam_count))
        marks = self._marks()
        chunk_count = max(1, min(count, int(round(self.length / self.mesh_chunk))))
        chunks = []
        for index in range(chunk_count):
            first, last = index * count // chunk_count, (index + 1) * count // chunk_count  # この塊の断面の間は first〜last−1
            inside = range(first, last + 1)
            near = self._ribbon_parts([rows[k % count] for k in inside], [outlines[k % count] for k in inside], stripes[first:last], self.mesh_strips, self.mesh_line)
            picked = self._far_rows(rows, first, last)
            # 遠い版の色。縁石は、いつも赤。壁は、近い版と同じ決まり（断面の間の、真ん中の距離）なので、同じ距離の所が、同じ色になる。
            far_stripes = [(0, int(0.5 * (a + b) * spacing / self.mesh_wall_stripe) % 2) for a, b in zip(picked, picked[1:])]
            far = self._ribbon_parts([rows[k % count] for k in picked], [outlines[k % count] for k in picked], far_stripes, 1, self.mesh_far_line)
            # 路面に重ねる帯は、その真ん中のある塊に入れる。スタート線は、2つの版で、同じ部品。継ぎ目と印は、近い版だけ（遠くでは、ちらつく）。
            # 印は、継ぎ目と同じ高さ（重なる所は、同じ色なので、競り合っても見えない）。
            low, high = first * spacing, self.length if last == count else last * spacing
            seam, mark = (
                self._bars_part(name, [bar for bar in bars if low <= bar[0] < high], length_m, MESH_SEAM_LIFT_M, rows, spacing)
                for name, bars, length_m in ((MESH_SEAM, seams, self.mesh_seam), (MESH_MARK, marks, self.mesh_mark))
            )
            line_bars = [(self.line_s, ((-1.0, 0.0), (1.0, 0.0)))] if low <= self.line_s < high else []  # 舗装の幅いっぱい
            line = self._bars_part(MESH_START_LINE, line_bars, self.mesh_start_line, MESH_START_LINE_LIFT_M, rows, spacing)
            near += tuple(part for part in (seam, mark, line) if part.triangles)
            far += (line,) if line.triangles else ()
            # 塊の円。断面1つの中では、いちばん外は、左右の法面の下端（_outline の4つ目の帯の、両端の点）。遠い版の断面は、近い版の断面の一部。
            # 重ねる帯は、塊の端から、はみ出すことがあるので、別に足す。
            outer = [outlines[k % count][3][0][end] for k in inside for end in (0, 3)] + [*seam.vertices, *mark.vertices, *line.vertices]
            xs, zs = [vertex[0] for vertex in outer], [vertex[2] for vertex in outer]
            cx, cz = 0.5 * (min(xs) + max(xs)), 0.5 * (min(zs) + max(zs))
            radius = max(hypot(x - cx, z - cz) for x, z in zip(xs, zs))
            chunks.append(MeshChunk(low, high, (cx, cz), radius, near, far))
        return tuple(chunks)

    def _marks(self) -> list:
        """路面の印（走っている向きに長い、短い暗い帯。バンパーの視点の、速さの手がかり）。返すのは、_bars_part() の bars。距離の順。

        1周を、約 mesh_mark_gap m の等しい間隔に割る。間隔の頭に、左右1本ずつ（横は、舗装の半分の mesh_mark_sides の1つ目の割合）、間隔の半分だけ
        ずらした所に、左右1本ずつ（2つ目の割合）。起点は、ラインから、間隔の4分の1だけ先（ラインの真上を避ける）。
        """
        count = max(1, int(round(self.length / self.mesh_mark_gap)))
        gap, edge = self.length / count, 0.5 * self.mesh_mark_width
        return sorted(
            ((self.line_s + (k + shift) * gap) % self.length, ((side * share, -edge), (side * share, edge)))
            for k in range(count) for shift, share in zip((0.25, 0.75), self.mesh_mark_sides) for side in (-1.0, 1.0)
        )

    def _far_rows(self, rows: list, first: int, last: int) -> list:
        """塊1つの、遠い版の断面の番号（コースの頭から数えた、近い版の断面の番号）。塊の断面は first〜last。

        入れるのは、コースの頭から数えて、約 mesh_far_step m ごとの断面と、塊の両端。塊の頭から数えると、塊の半分で、壁の縞が、近い版とずれる。
        隣の断面との向きの差が mesh_far_turn を超える間だけ、その間の、近い版の断面も、全部入れる（ヘアピンの、内側の壁が、路面へ食い込まないように）。
        """
        stride = max(1, int(round(self.mesh_far_step / self.mesh_step)))
        coarse = [k for k in range(first, last + 1) if k % stride == 0 or k in (first, last)]
        picked = [first]
        for a, b in zip(coarse, coarse[1:]):
            turning = rows[a % len(rows)].turn_to(rows[b % len(rows)]) > self.mesh_far_turn
            picked += range(a + 1, b + 1) if turning else (b,)
        return picked


_built = {}  # 項目の中身（鍵を整列したJSONの文）→ コースの表。古い順に並ぶ。直近の BUILT_MAX 個まで


def build_track(entry: dict) -> Track:
    """定義データのコースの項目（読み込み検査を通ったもの。GameData.entry("tracks", id)）から、コースの表を作る。

    同じ中身の項目からは、前に作った表を、そのまま渡す（表は、書き換えられない）。作れなかった項目（計算の例外）は、覚えない。
    """
    key = json.dumps(entry, sort_keys=True)
    built = _built.pop(key, None)
    if built is None:
        built = Track(entry)
        while len(_built) >= BUILT_MAX:
            del _built[next(iter(_built))]  # いちばん古いものを忘れる
    _built[key] = built  # 使ったものを、いちばん新しい所へ
    return built


def shape_digest(entry: dict) -> int:
    """平面の形の要約値（32ビットの整数）。理想ラインが、いまの形で焼いたものかを見るための値。

    入れるのは、理想ラインに効くものだけ：制御点の x、z、幅、路肩（既定と、区間の指定）、表の2つの刻み。長さは mm に丸めた整数、
    側は SIDES の中の番号。高さとバンクは、平面の形を変えないので、入れない。壁の寄り方の上限（wall_slope_max）も、動かすのは舗装の外の
    壁だけで、理想ラインに効かないので、入れない。
    """
    values = [value for point in entry["control_points"] for value in (point["x_m"], point["z_m"], point["width_m"])]
    digest = fold(DIGEST_START, [round(value * 1000) for value in values])
    digest = fold(digest, [round(entry["sides_default"][band] * 1000) for band in SIDE_BANDS])
    for run in entry["sides"]:
        lengths = (run["from_s_m"], run["to_s_m"], *(run[band] for band in SIDE_BANDS))
        digest = fold(digest, [SIDES.index(run["side"]), *(round(value * 1000) for value in lengths)])
    return fold(digest, [round(entry["table"][key] * 1000) for key in ("sample_step_m", "dense_step_m")])


def shape_problems(entry: dict) -> list:
    """コースの形の検査。読み込み検査が、鍵ごとの規則を全部通った項目にだけ呼ぶ。返すのは [(鍵の道, 問題の文)]。

    先に、退化した形（点が足りない、制御点の間隔が短すぎる、閉じていない、全長が短すぎる・長すぎる、1周で閉じない）を見る。
    1つでもあれば、そこで止まる（表を作る計算か、その先の検査が、成り立たない）。
    次に、中心線と壁の形（_line_problems）、コースの上に置くもの（_placement_problems）、メッシュの寸法（_mesh_problems）を、続けて見る。
    理想ライン（_ideal_problems）は、ほかの問題が1件も無いときだけ見る。形を壊すと、理想ラインも必ず古くなるので、原因と違う行が混ざらないように。
    """
    points = entry["control_points"]
    count = len(points)
    where = ("control_points",)
    if count < MIN_POINTS:
        return [(where, f"{count} control points (at least {MIN_POINTS})")]
    gaps = [hypot(points[(i + 1) % count]["x_m"] - points[i]["x_m"], points[(i + 1) % count]["z_m"] - points[i]["z_m"]) for i in range(count)]
    problems = [
        ((*where, i), f"this point and the next are {gap:.3f} m apart (at least {MIN_GAP_M}; do not repeat the first point at the end)")
        for i, gap in enumerate(gaps) if gap < MIN_GAP_M
    ]
    if problems:
        return problems
    longest = max(gaps[:-1])
    if gaps[-1] > CLOSE_GAP_FACTOR * longest:
        return [(where, f"not closed: the gap from the last point back to the first is {gaps[-1]:.1f} m (the longest other gap is {longest:.1f} m)")]
    total = sum(gaps)
    shortest = MIN_SAMPLES * entry["table"]["sample_step_m"]
    if not shortest <= total <= MAX_LENGTH_M:
        return [(where, f"the loop is {total:.1f} m long (must be {shortest:.1f}..{MAX_LENGTH_M:.1f})")]
    track = build_track(entry)
    if abs(abs(track.turning) - TWO_PI) > TURNING_TOLERANCE_RAD:
        return [(where, f"not one closed loop: the heading turns {track.turning:.3f} rad over the lap (must be 2*pi either way)")]
    problems = _line_problems(track) + _placement_problems(entry, track) + _mesh_problems(entry, track)
    return problems if problems else _ideal_problems(entry, track)


def _mesh_problems(entry: dict, track: Track) -> list:
    """メッシュの寸法の検査。遠い版の断面の間隔が、近い版の断面の間隔の、整数倍であること（遠い版の断面は、近い版の断面から選ぶ）。
    路面の印が、間隔より短く（同じ列の隣の印と、つながらない）、舗装のいちばん狭い所でも、白線の内側に収まること。
    """
    mesh, problems = entry["mesh"], []
    step, far_step = mesh["step_m"], mesh["far_step_m"]
    times = round(far_step / step)
    if times < 1 or abs(far_step - times * step) > MESH_STEP_ROUNDING_M:
        problems.append((("mesh", "far_step_m"), f"{far_step} is not a whole multiple of step_m ({step}): the far version picks its cross-sections from the near one"))
    if not mesh["mark_m"] < mesh["mark_gap_m"]:
        problems.append((("mesh", "mark_m"), f"{mesh['mark_m']} is not shorter than mark_gap_m ({mesh['mark_gap_m']}): the marks would join into one line"))
    half = min(track._half)
    for index, share in enumerate(mesh["mark_sides"]):
        reach, edge = share * half + 0.5 * mesh["mark_width_m"], half - mesh["line_m"]
        if reach > edge:
            problems.append((("mesh", "mark_sides", index), f"a mark at {share} of the half width reaches {reach:.2f} m from the centre line, over the white line ({edge:.2f} m)"))
    return problems


def _line_problems(track: Track) -> list:
    """中心線と壁の形の検査。最小半径、内側の折り返し、自己交差、勾配、壁の寄り方。どれも、いちばん悪い所（交差は、見つかった所）の1件。

    自己交差は、最小半径と内側の折り返しの問題が無いときだけ見る（折り返した壁は、必ず自分と交わる）。
    """
    where = ("control_points",)
    problems = []
    worst = max(range(track.n), key=lambda i: abs(track._k[i]))
    if abs(track._k[worst]) > 1.0 / MIN_RADIUS_M:
        problems.append((where, f"radius {1.0 / abs(track._k[worst]):.1f} m at s={worst * track.ds:.0f} m (at least {MIN_RADIUS_M})"))
    folds = []
    for i in range(track.n):
        curvature = track._k[i]
        inner = track._wall_l[i] if curvature > 0.0 else track._wall_r[i]
        if 1.0 - abs(curvature) * inner < FOLD_MARGIN:
            folds.append((abs(curvature) * inner, i, inner))
    if folds:
        _, i, inner = max(folds)
        problems.append((
            where,
            f"the inner wall ({inner:.1f} m from the centre line) folds over at s={i * track.ds:.0f} m (radius {1.0 / abs(track._k[i]):.1f} m)",
        ))
    crossing = "" if problems else _crossing(track)
    if crossing:
        problems.append((where, crossing))
    steepest = max(range(track.n), key=lambda i: abs(track._grade[i]))
    if abs(track._grade[steepest]) > MAX_GRADE:
        problems.append((where, f"grade {track._grade[steepest]:.3f} at s={steepest * track.ds:.0f} m (at most {MAX_GRADE} either way)"))
    return problems + _wall_problems(track)


def _wall_problems(track: Track) -> list:
    """左右の壁の、寄り方の検査。側ごとに、いちばん悪い所の1件。

    コースに沿った変わり方が、上限（wall_slope_max）を超えていないこと（表を作る所の _limit_slope の見張り）と、狭めた壁が、縁石の端より内へ
    来ていないこと（舗装の幅か縁石が、上限より急に広がる形。壁が、道の上に立つ）。
    """
    problems = []
    for name, wall, kerb in (("left", track._wall_l, track._kerb_l), ("right", track._wall_r, track._kerb_r)):
        steps = [abs(wall[i] - wall[i - 1]) for i in range(track.n)]
        worst = max(range(track.n), key=lambda i: steps[i])
        if steps[worst] > track.wall_slope_max * track.ds + SLOPE_ROUNDING_M:
            problems.append((("sides",), f"the {name} wall moves {steps[worst] / track.ds:.2f} m sideways per metre at s={worst * track.ds:.0f} m (at most {track.wall_slope_max})"))
        inside = max(range(track.n), key=lambda i: kerb[i] - wall[i])
        if kerb[inside] - wall[inside] > SLOPE_ROUNDING_M:
            problems.append((("sides",), f"the {name} wall stands {kerb[inside] - wall[inside]:.2f} m inside the edge of the kerb at s={inside * track.ds:.0f} m: the road or the kerb widens faster than the wall may move ({track.wall_slope_max} m per metre)"))
    return problems


def _crossing(track: Track) -> str:
    """自己交差の検査。中心線と、左右の壁の折れ線が、自分とも、互いにも、交わらないこと。返すのは、問題の文（無ければ、空の文字列）。

    線分の全部の組は見ない。1辺 CROSS_CELL_M の格子に入れて、同じ升に入る組だけを見る。中心線どうしの交差があれば、それを返す。
    無ければ、初めに見つけた1件。どれが初めかは、升を作った順と、升の中の並び（線ごとに、コースに沿った順）で決まる。
    """
    n = track.n
    left, right = track.wall_lines()
    lines = (("centre line", track._x, track._z), ("left wall", *left), ("right wall", *right))  # (名, 点の x の並び, 点の z の並び)
    cells = defaultdict(list)  # 升 → 入る線分 (線の番号, 区間, 両端の x, z) の並び
    for which, (_, px, pz) in enumerate(lines):
        places = [(int(x // CROSS_CELL_M), int(z // CROSS_CELL_M)) for x, z in zip(px, pz)]  # 点ごとの、升
        segments = zip(repeat(which), range(n), px, pz, (*px[1:], px[0]), (*pz[1:], pz[0]))
        for segment, here, there in zip(segments, places, (*places[1:], places[0])):
            if here == there:  # ほとんどの線分は、升1つに収まる
                cells[here].append(segment)
                continue
            for cx in range(min(here[0], there[0]), max(here[0], there[0]) + 1):
                for cz in range(min(here[1], there[1]), max(here[1], there[1]) + 1):
                    cells[cx, cz].append(segment)
    overlap = ""
    neighbours = (1, n - 1)  # 同じ線の、隣の線分（端を共有する）の、番号の差。升の中では、同じ線の番号は、後ろほど大きい
    for members in cells.values():
        for (wa, ia, ax, az, bx, bz), (wb, ib, cx, cz, dx, dz) in combinations(members, 2):
            if ib - ia in neighbours and wa == wb:
                continue  # 見る組の約4割。交差の式より先に捨てる
            ux, uz = bx - ax, bz - az
            if (ux * (cz - az) - uz * (cx - ax) > 0.0) == (ux * (dz - az) - uz * (dx - ax) > 0.0):
                continue  # 相手の両端が、こちらの線分の、同じ側
            if ((dx - cx) * (az - cz) - (dz - cz) * (ax - cx) > 0.0) == ((dx - cx) * (bz - cz) - (dz - cz) * (bx - cx) > 0.0):
                continue
            found = f"the {lines[wa][0]} at s={ia * track.ds:.0f} m crosses the {lines[wb][0]} at s={ib * track.ds:.0f} m"
            if wa == wb == 0:
                return found
            overlap = overlap or f"{found} (the run-off areas overlap)"
    return overlap


def _placement_problems(entry: dict, track: Track) -> list:
    """コースの上に置くものの検査。スタートライン、スタートの枠、通過点、路肩の区間、コーナーの範囲。"""
    length = track.length
    problems = []
    beyond = f"is beyond the lap length {length:.1f} m"
    line_ok = track.line_s < length
    if not line_ok:
        problems.append((("line", "s_m"), f"{track.line_s} {beyond}"))
    off_road = on_curve = ""  # スタートの枠。舗装の外と、コーナーの途中を、それぞれ、頭の1つだけ挙げる
    for k in range(track.grid_slots if line_ok else 0):
        s = (track.line_s - track.grid_first_gap - k * track.grid_slot_gap) % length
        index = int(s / track.ds) % track.n
        half, curvature = track._half[index], abs(track._k[index])
        if not off_road and abs(track.grid_lateral) + GRID_EDGE_MARGIN_M > half:
            off_road = f"slot {k}, {abs(track.grid_lateral)} m from the centre line, is not on the asphalt (half width {half:.1f} m, keep {GRID_EDGE_MARGIN_M} m from the edge)"
        if not on_curve and curvature > 1.0 / GRID_MIN_RADIUS_M:
            on_curve = f"slot {k} at s={s:.0f} m is on a curve (radius {1.0 / curvature:.0f} m, at least {GRID_MIN_RADIUS_M})"
    problems += [(("grid", "lateral_m"), off_road)] if off_road else []
    problems += [(("grid",), on_curve)] if on_curve else []
    outside = [(("checkpoints_s_m", i), f"{s} {beyond}") for i, s in enumerate(track.checkpoints) if s >= length]
    problems += outside
    if line_ok and not outside:
        # ラインから、通過点を順に通って、ラインへ戻るまでの、隣どうしの間隔。順が違うと、負になる。
        count = len(track.checkpoints)
        gates = [0.0, *((s - track.line_s) % length for s in track.checkpoints), length]
        names = ["the line", *(f"checkpoint {i}" for i in range(count)), "the line"]
        for i in range(1, count + 2):
            gap = gates[i] - gates[i - 1]
            if not GATE_MIN_GAP_M < gap < 0.5 * length:
                where = ("checkpoints_s_m", min(i, count) - 1)
                problems.append((where, f"{names[i]} comes {gap:.1f} m after {names[i - 1]} (must be more than {GATE_MIN_GAP_M} m and less than half a lap)"))
    for key in ("sides", "corners"):
        for i, row in enumerate(entry[key]):
            start, end = row["from_s_m"], row["to_s_m"]
            outside = [((key, i, name), f"{row[name]} {beyond}") for name in ("from_s_m", "to_s_m") if row[name] > length]
            problems += outside
            if not outside and (start == end or not _points_between(start, end, track.ds, track.n)):
                problems.append(((key, i), f"{start}..{end} covers no point of the table"))
    for side, sign in ((SIDE_LEFT, -1.0), (SIDE_RIGHT, 1.0)):  # グラベルのある側が、低い側か。左は、左が低い（傾きが負の）とき。側ごとに、いちばん悪い所の1件
        worst, at = GRAVEL_LOW_SIDE_MAX, None
        for index, slope in enumerate(track._bank):
            if sign * slope > worst:  # 傾きを先に見る（路肩の境を引く計算は、ほとんどの点で要らない）
                _, grass_edge, wall = track.side_at(index * track.ds, side)
                if wall - grass_edge > GRAVEL_MIN_M:
                    worst, at = sign * slope, index
        if at is not None:
            problems.append((("sides",), f"gravel on the low side of the bank at s={at * track.ds:.0f} m ({side}, {100.0 * worst:.1f}% down to the wall, at most {100.0 * GRAVEL_LOW_SIDE_MAX:.0f}%): a car that stops there cannot climb back"))
    seen = set()
    for i, row in enumerate(entry["corners"]):
        if row["name"] in seen:
            problems.append((("corners", i, "name"), f"{row['name']!r} is already used"))
        seen.add(row["name"])
    return problems


def _ideal_problems(entry: dict, track: Track) -> list:
    """理想ラインの検査。いまの平面の形で焼いたものであること、点の間隔、どの点も舗装の内にあること。"""
    ideal, offsets = entry["ideal"], entry["ideal"]["offsets_m"]
    digest = shape_digest(entry)
    if ideal["shape_digest"] != digest:
        return [(("ideal", "shape_digest"), f"baked for another shape ({ideal['shape_digest']}, this shape gives {digest}): write this file again with the script that makes it (tools/claude/make_akane.py or make_test_loop.py, --write), which bakes the ideal line; sizes are changed in the script, not here")]
    problems = []
    step = track.length / len(offsets)
    if not IDEAL_STEP_MIN_M <= step <= IDEAL_STEP_MAX_M:
        problems.append((("ideal", "offsets_m"), f"{len(offsets)} points are {step:.2f} m apart (must be {IDEAL_STEP_MIN_M}..{IDEAL_STEP_MAX_M})"))
    for index, offset in enumerate(offsets):
        i, j, t = track._locate_s(index * step)
        half = track._half[i] + t * (track._half[j] - track._half[i])
        if abs(offset) + IDEAL_EDGE_MARGIN_M > half:
            problems.append((("ideal", "offsets_m", index), f"{offset} is not on the asphalt (half width {half:.1f} m, keep {IDEAL_EDGE_MARGIN_M} m from the edge)"))
    return problems
