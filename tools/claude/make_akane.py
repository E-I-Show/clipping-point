"""アカネ・ショート（clipping_point/data/tracks/akane_short.json）を、部品の並びから作る。作業用のスクリプト。

  python3 tools/claude/make_akane.py           寸法の行だけを出す（ファイルは書かない）
  python3 tools/claude/make_akane.py --write   定義データのファイルを書く
  python3 tools/claude/make_akane.py --check   定義データのファイルの全体と照らす。0＝同じ、1＝違う、2＝読めない

形は、直線と、緩和区間つきの円弧を並べたもの（PARTS。右回り）。直線3本（A1、S89、B）の長さは、1周で閉じること（x と z）と、
全長（TARGET_M）の3つの式から解く（close_lengths）。コーナーの角度の合計は、±360度にする（違えば、書かずに1で止まる）。緩和区間は、曲率を、0から 1/半径 まで、距離に比例して変える。
制御点は、円弧では、緩和区間の頭、真ん中、終わりと、円の部分を15°か20 mごと。直線では、隣の円弧の間隔から2倍ずつ広げ、45 mまで。
高さは、1周で2つの波の式（height）。バンクと幅は、部品ごと。座標と高さは、mm に丸める。
路肩、通過点、コーナーの範囲、スタートの枠の数字は、部品の始まりと長さから作る。理想ラインは tools/claude/ideal_bake.py が焼く。
出荷するコードと、検証の道具は、このスクリプトを読まない。テスト（tests/test_track.py）が、制御点と路肩を、設計時の試作
（spikes/track/akane_short.json。作ったのは design_akane.py）と照らす。式は、そこから写した。どの寸法も仮の値で、段4で合わせる。
"""
import math
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/claude/ を読めるようにする

import ideal_bake  # noqa: E402
import track_file  # noqa: E402

AKANE_JSON = f"{track_file.TRACKS_DIR}/akane_short.json"
TARGET_M = 1800.0  # 全長（部品の長さの合計）
INTEGRATE_STEP_M = 0.02  # 円弧の位置を積み上げる刻み
CLOSING_TURN_MAX_RAD = 1e-9  # 1周した向きの、ちょうど1回転からのずれの上限（丸めの分だけ）
STRAIGHT_GAP_MAX_M = 45.0  # 直線の中の、制御点の間隔の上限
OUTSIDE_GRASS_M, INSIDE_GRASS_M, KERB_M = 1.5, 3.0, 1.0  # コーナーの外側の芝、内側の芝、縁石の幅
LOW_SIDE_BANK_DEG = 2.0  # これ以上のバンクの、低い側へは、隣のコーナーの外側のグラベルを伸ばさない（度）
SIDE_BLEND_M = 4.0  # 路肩の幅の変わり目の長さ（m。cp_core/track.py の SIDE_TAPER。2 m刻みで前後2点）


class Part(NamedTuple):
    """部品1つ。直線は radius が0（length が0なら、長さを解く）。円弧は、角度が正なら左へ曲がる。"""

    name: str
    width: float  # 舗装の幅（m）
    length: float = 0.0  # 直線の長さ（m）
    radius: float = 0.0  # 円弧の半径（m）
    angle: float = 0.0  # 円弧で変わる向き（度）
    bank: float = 0.0  # バンクの大きさ（度）。向きは、曲がる側の縁を低くする
    gravel: float = 0.0  # 外側のグラベルの幅（m）


PARTS = (
    Part("A1", 12.0),  # スタートラインから、T1まで（長さを解く）
    Part("T1", 11.5, radius=68.0, angle=-95.0, bank=2.0, gravel=10.0),
    Part("S12", 10.5, length=40.0),
    Part("T2", 10.5, radius=50.0, angle=95.0, bank=2.0, gravel=5.0),
    Part("S23", 10.5, length=25.0),
    Part("T3", 10.5, radius=80.0, angle=-40.0, bank=1.5, gravel=6.0),
    Part("S34", 10.5, length=60.0),
    Part("T4", 11.0, radius=16.0, angle=-180.0, bank=3.0, gravel=8.0),  # ヘアピン1（右）
    Part("S45", 10.5, length=20.0),
    Part("T5", 11.0, radius=110.0, angle=40.0, bank=1.5, gravel=8.0),
    Part("B", 11.0),  # バックストレート（長さを解く）
    Part("T6", 10.5, radius=50.0, angle=-100.0, bank=2.0, gravel=6.0),
    Part("S67", 10.5, length=70.0),
    Part("T7", 11.0, radius=15.0, angle=180.0, bank=3.0, gravel=8.0),  # ヘアピン2（左）
    Part("S78", 10.5, length=45.0),
    Part("T8", 10.5, radius=58.0, angle=-120.0, bank=2.0, gravel=5.0),
    Part("S89", 10.5),  # 長さを解く
    Part("T9", 11.5, radius=72.0, angle=-140.0, bank=2.0, gravel=8.0),
    Part("A2", 12.0, length=120.0),  # T9の出口から、スタートラインまで
)
# 看板（ブレーキの目印）：(コーナー, その何 m 手前か, 横のずれ m（左が正）)。速さをいちばん落とす4つのコーナー。曲がる側と逆の、見えやすい側に置く
# （T1、T4、T6は右コーナーなので左、T7は左コーナーなので右）。横のずれは、板（幅4 m）の内側の端が、壁の約0.3 m外に出る所。
SIGNS = (("T1", 100, 12.3), ("T1", 50, 12.3), ("T4", 50, 16.1), ("T6", 100, 11.8), ("T6", 50, 11.8), ("T7", 50, -11.5))
SIGN_SIZE_M = 2.5  # 看板の板の高さ。数字が、50 m手前（後方追従の視点）から読める大きさ
GATE_SIZE_M = 5.0  # スタートのゲートの、路面から梁の下まで
# 木：(コースに沿った距離 m, 横のずれ m, 高さ m)。近くに何も無い直線の、左の壁の外。隣どうしで、壁からの距離と高さを変える。看板の、すぐ手前には
# 置かない（板を隠す）。
TREES = (
    (1735.0, 16.0, 12.0), (1775.0, 18.0, 14.0), (25.0, 17.0, 11.0), (80.0, 19.0, 13.0), (345.0, 15.2, 10.0), (430.0, 17.2, 13.0),
    (800.0, 16.5, 12.0), (850.0, 18.5, 14.0), (930.0, 15.5, 11.0), (985.0, 20.9, 13.0), (1500.0, 22.2, 10.0), (1600.0, 24.2, 11.0),
)
NOTES = {
    "akane_short": "仮の値：アカネ・ショート。右回り、全長約1,800 m、9つのコーナー。このファイルは、手で書き換えない（python3 tools/claude/make_akane.py --write で作る。--check で照らす）。寸法は、設計時の試作（spikes/track/design_akane.py）の値。段4で合わせる。",
    "control_points": "仮の値：制御点。部品（直線と、緩和区間つきの円弧）の並びから作った135点。x_m と z_m は平面、y_m は高さ（1周で2つの波の式）、width_m は舗装の幅、bank_deg はバンク（左の縁が高いとき正。右コーナーで正）。頭の点は、スタートラインの上。頭の点を、末尾に繰り返さない。段4で合わせる。",
    "line": "仮の値：スタートライン。s_m は、コースに沿った距離（頭の制御点から）。段4で合わせる。",
    "grid": "仮の値：スタートの枠。枠0は、ラインの first_gap_m 手前で、番号ごとに slot_gap_m ずつ後ろ。横のずれは lateral_m で、番号ごとに左右を入れ替える（枠0の側が pole_side。L が左）。試作の値。段3の「レース進行」の区切りで合わせる。",
    "checkpoints_s_m": "仮の値：通過点。T4の出口の30 m先、バックストレートの真ん中、T7の出口の30 m先。段4で合わせる。",
    "sides": "仮の値：路肩。舗装の外の、縁石、芝、グラベルの幅（内から外へ。その外が壁）。sides_default が既定の幅で、sides の区間が上書きする（同じ側で重なったら、後の指定が勝つ。from_s_m が to_s_m より大きい区間は、ラインの側をまたぐ）。コーナーごとに、外側のグラベル、出口側の外の縁石、内側の縁石。最後の1件は、メインストレートの右（ピットの壁の側）。試作の値。段4で合わせる。",
    "corners": "仮の値：コーナーの名と範囲（緩和区間を含む）。俯瞰図とテストで使う。走りには効かない。段4で合わせる。",
}


def transition(part: Part) -> float:
    """緩和区間の長さ（入口と出口のそれぞれ）。"""
    return min(20.0, 0.8 * part.radius, part.radius * math.radians(abs(part.angle)) / 3.0)


def length_of(part: Part, solved: dict) -> float:
    """部品の長さ（m）。solved は、解いた直線の長さ {名: m}。"""
    if part.radius:
        return part.radius * math.radians(abs(part.angle)) + transition(part)
    return part.length or solved[part.name]


def turned(part: Part, u: float) -> float:
    """円弧の始まりから u（m）進んだ所の、向きの変化（rad）。"""
    total, ramp = math.radians(abs(part.angle)), transition(part)
    length = part.radius * total + ramp
    if u < ramp:
        angle = u * u / (2.0 * ramp * part.radius)
    elif u > length - ramp:
        angle = total - (length - u) ** 2 / (2.0 * ramp * part.radius)
    else:
        angle = ramp / (2.0 * part.radius) + (u - ramp) / part.radius
    return angle if part.angle > 0 else -angle


def advance(part: Part, heading: float, u: float) -> tuple:
    """向き heading で始まる部品を、u（m）進んだ所までの、位置の変化 (dx, dz)。円弧は、中点で積み上げる。"""
    if not part.radius:
        return u * math.cos(heading), u * math.sin(heading)
    count = max(1, math.ceil(u / INTEGRATE_STEP_M))
    du = u / count
    dx = dz = 0.0
    for index in range(count):
        h = heading + turned(part, (index + 0.5) * du)
        dx += du * math.cos(h)
        dz += du * math.sin(h)
    return dx, dz


def walk(solved: dict) -> tuple:
    """部品を並べる。返すのは ([(部品, 始まりの距離, 長さ, 始まりの x, z, 向き)], 終わりの x, z, 向き, 全長)。"""
    x = z = heading = s = 0.0
    placed = []
    for part in PARTS:
        length = length_of(part, solved)
        placed.append((part, s, length, x, z, heading))
        dx, dz = advance(part, heading, length)
        x, z, heading, s = x + dx, z + dz, heading + math.radians(part.angle), s + length
    return placed, x, z, heading, s


def solve3(rows: list) -> list:
    """3元一次の連立方程式。rows は [係数3つ, 右辺] の3行。"""
    m = [list(row) for row in rows]
    for c in range(3):
        pivot = max(range(c, 3), key=lambda r: abs(m[r][c]))
        m[c], m[pivot] = m[pivot], m[c]
        for r in range(3):
            if r != c:
                factor = m[r][c] / m[c][c]
                m[r] = [a - factor * b for a, b in zip(m[r], m[c])]
    return [m[i][3] / m[i][i] for i in range(3)]


def closing_turn() -> float:
    """1周した向きの、ちょうど1回転からのずれ（rad）。0でなければ、直線の長さを解いて頭の点へ戻しても、スタートラインの上で折れる。"""
    return abs(math.radians(sum(part.angle for part in PARTS))) - 2.0 * math.pi


def close_lengths() -> dict:
    """長さを解く直線3本の長さ {名: m}。1周して、頭の点へ戻り（x と z）、全長が TARGET_M になる長さ。

    コーナーの角度の合計が、1回転でないか、解いた長さが0以下なら、ValueError（どちらも、折れた形でも読み込み検査を通りうるので、ここで止める）。
    """
    if abs(closing_turn()) > CLOSING_TURN_MAX_RAD:
        raise ValueError(f"コーナーの角度の合計が {sum(part.angle for part in PARTS):g} 度（±360度のはず）")
    names = [part.name for part in PARTS if not part.radius and not part.length]
    base = dict.fromkeys(names, 100.0)
    _, x0, z0, _, total0 = walk(base)
    # どの式も、長さの一次式なので、1 mずつ延ばした差が、そのまま係数になる。
    changes = [walk({**base, name: base[name] + 1.0}) for name in names]
    rows = [
        [*(x - x0 for _, x, _, _, _ in changes), -x0],
        [*(z - z0 for _, _, z, _, _ in changes), -z0],
        [*(total - total0 for _, _, _, _, total in changes), TARGET_M - total0],
    ]
    solved = {name: base[name] + change for name, change in zip(names, solve3(rows))}
    if min(solved.values()) <= 0.0:
        raise ValueError(f"解いた直線の長さが、0以下になる：{ {name: round(length, 1) for name, length in solved.items()} }")
    return solved


def height(s: float, total: float) -> float:
    """高さ（m）。1周で2つの波。高低差は、約5 m。"""
    u = 2.0 * math.pi * s / total
    return 3.0 + 2.2 * math.sin(u - 1.0) + 0.9 * math.sin(2.0 * u + 0.5)


def straight_offsets(length: float, first_gap: float, last_gap: float) -> list:
    """直線の中の、制御点の位置（両端は入れない）。両端の円弧の間隔から2倍ずつ広げて、間を等しく割る。"""

    def widening(gap: float) -> list:
        found, offset = [], 0.0
        while gap < STRAIGHT_GAP_MAX_M and offset + gap < 0.5 * length:
            offset += gap
            found.append(offset)
            gap *= 2.0
        return found

    left, right = widening(first_gap), [length - offset for offset in widening(last_gap)]
    low, high = left[-1] if left else 0.0, right[-1] if right else length
    middle = []
    if high - low > STRAIGHT_GAP_MAX_M:
        count = math.ceil((high - low) / STRAIGHT_GAP_MAX_M)
        middle = [low + (high - low) * index / count for index in range(1, count)]
    elif high - low < 0.6 * min(first_gap, last_gap) and left and right:
        left.pop()  # 真ん中で、ほとんど重なる2点を避ける
    return left + middle + sorted(right)


def arc_offsets(part: Part) -> list:
    """円弧の中の、制御点の位置（両端を含む）。"""
    ramp = transition(part)
    circle = part.radius * math.radians(abs(part.angle)) - ramp
    length = circle + 2.0 * ramp
    count = max(1, math.ceil(math.degrees(circle / part.radius) / 15.0), math.ceil(circle / 20.0))
    return [0.0, 0.5 * ramp, *(ramp + circle * index / count for index in range(count + 1)), length - 0.5 * ramp, length]


def control_points(placed: list, total: float) -> list:
    """制御点。"""
    points = []
    for index, (part, start, length, x, z, heading) in enumerate(placed):
        if part.radius:
            offsets = arc_offsets(part)
        elif index == 0:  # スタートラインから始まる直線。頭の点は、ラインの上
            offsets = [0.0, *(o for o in straight_offsets(length, STRAIGHT_GAP_MAX_M, 0.5 * transition(placed[1][0])) if o > 20.0)]
        elif index == len(placed) - 1:  # スタートラインで終わる直線。ラインの上の点は、頭の点なので、繰り返さない
            offsets = [o for o in straight_offsets(length, 0.5 * transition(placed[index - 1][0]), STRAIGHT_GAP_MAX_M) if o < length - 20.0]
        else:
            offsets = straight_offsets(length, 0.5 * transition(placed[index - 1][0]), 0.5 * transition(placed[index + 1][0]))
        for offset in offsets:
            dx, dz = advance(part, heading, offset)
            points.append({
                "x_m": round(x + dx, 3) + 0.0, "z_m": round(z + dz, 3) + 0.0, "y_m": round(height(start + offset, total), 3) + 0.0,  # + 0.0 は、−0.0 を 0.0 にする
                "width_m": part.width, "bank_deg": -part.bank if part.angle > 0 else part.bank,
            })
    return points


def bank_margin(part: Part) -> float:
    """コーナーの端から、バンクが0へ戻り切り、路肩の幅の変わり目も収まるまでの長さ（m）。バンクは、直線の中の、いちばん近い制御点で0になる。"""
    return 0.5 * transition(part) + SIDE_BLEND_M


def side_runs(placed: list, total: float) -> list:
    """路肩の区間。コーナーごとに、外側のグラベル、出口側の外の縁石、内側の縁石。最後に、メインストレートの右。

    外側のグラベルは、コーナーの手前30 mから、出口の25 m先まで。ただし、隣のコーナーが逆向きで、バンクが LOW_SIDE_BANK_DEG 以上なら、その内側
    （バンクの低い側）へは伸ばさない（バンクが戻り切る所で切る）。低い側のグラベルに止まると、道へ戻る向きが登りになり、後輪駆動の車が抜け出せない
    （試作から変えた所。段1 区切り2のレビューで見つかった詰み。形の検査 cp_core/track.py の GRAVEL_LOW_SIDE_MAX も見る）。
    """
    runs = []

    def add(side: str, start: float, end: float, kerb: float, grass: float, gravel: float) -> None:
        runs.append({
            "side": side, "from_s_m": round(start % total, 1), "to_s_m": round(end % total, 1), "kerb_m": kerb, "grass_m": grass, "gravel_m": gravel,
        })

    turns = [(part, start, start + length) for part, start, length, *_ in placed if part.radius]
    for index, (part, start, end) in enumerate(turns):
        inside, outside = ("L", "R") if part.angle > 0 else ("R", "L")
        first, last, last_kerb = start - 30.0, end + 25.0, end + 22.0
        before, after = (turns[index + step] if 0 <= index + step < len(turns) else None for step in (-1, 1))
        if before and before[0].angle * part.angle < 0 and before[0].bank >= LOW_SIDE_BANK_DEG:
            first = max(first, before[2] + bank_margin(before[0]))
        if after and after[0].angle * part.angle < 0 and after[0].bank >= LOW_SIDE_BANK_DEG:
            last = min(last, after[1] - bank_margin(after[0]))
            last_kerb = min(last_kerb, last)
        add(outside, first, last, 0.0, OUTSIDE_GRASS_M, part.gravel)
        add(outside, 0.5 * (start + end), last_kerb, KERB_M, OUTSIDE_GRASS_M, part.gravel)
        add(inside, start - 4.0, end + 4.0, KERB_M, INSIDE_GRASS_M, 0.0)
    add("R", placed[-1][1] + 40.0, placed[0][2] - 60.0, 0.0, OUTSIDE_GRASS_M, 0.0)
    return runs


def scenery_rows(span: dict) -> list:
    """景観物の並び。看板（コーナーの手前）、ゲート（スタートラインの上）、木。span は、部品の {名: (始まり, 終わり)}（m）。"""
    signs = [{"kind": f"sign_{before}", "s_m": round(span[corner][0] - before, 1), "lateral_m": lateral, "size_m": SIGN_SIZE_M} for corner, before, lateral in SIGNS]
    gate = {"kind": "gate", "s_m": 0.0, "lateral_m": 0.0, "size_m": GATE_SIZE_M}
    return [*signs, gate, *({"kind": "tree", "s_m": s, "lateral_m": lateral, "size_m": size} for s, lateral, size in TREES)]


def akane_entry() -> dict:
    """アカネ・ショートの、コースの項目（頭に注）。"""
    placed, _, _, _, total = walk(close_lengths())
    span = {part.name: (start, start + length) for part, start, length, *_ in placed}
    return track_file.track_entry(
        notes=NOTES, ident="akane_short", name="AKANE SHORT", line_s=0.0,
        grid={"slots": 6, "first_gap_m": 6.0, "slot_gap_m": 7.0, "lateral_m": 2.6, "pole_side": "L"},
        checkpoints=[round(span["T4"][1] + 30.0, 1), round(0.5 * sum(span["B"]), 1), round(span["T7"][1] + 30.0, 1)],
        sides_default={"kerb_m": 0.0, "grass_m": 4.0, "gravel_m": 0.0}, sides=side_runs(placed, total),
        corners=[{"name": part.name, "from_s_m": round(start, 1), "to_s_m": round(start + length, 1)} for part, start, length, *_ in placed if part.radius],
        scenery=scenery_rows(span), points=control_points(placed, total),
    )


def main() -> int:
    try:
        entry = akane_entry()
    except ValueError as exc:
        print(f"  make_akane: 部品の並びが、1周で閉じない：{exc}")
        return track_file.finish("make_akane", track_file.FAIL, f"parts={len(PARTS)} reason=not_closed")
    detail = (
        f"points={len(entry['control_points'])} sides={len(entry['sides'])} corners={len(entry['corners'])} "
        f"ideal={len(entry['ideal']['offsets_m'])} ideal_line_m={ideal_bake.line_length(entry):.1f} "
        f"closing_turn_rad={abs(closing_turn()):.6f}"
    )
    return track_file.main("make_akane", "アカネ・ショートの定義データを、部品の並びから作る", detail, {AKANE_JSON: track_file.text_of(entry)})


if __name__ == "__main__":
    sys.exit(main())
