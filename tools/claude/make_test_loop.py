"""仮の周回路（clipping_point/data/tracks/test_loop.json）を、寸法の式から作る。作業用のスクリプト。

  python3 tools/claude/make_test_loop.py           寸法の行だけを出す（ファイルは書かない）
  python3 tools/claude/make_test_loop.py --write   定義データのファイルを書く
  python3 tools/claude/make_test_loop.py --check   定義データのファイルの全体と照らす。0＝同じ、1＝違う、2＝読めない

試験用データのコース（testpacks/extreme/tracks/wide_test_loop.json）も、一緒に書き、一緒に照らす。中身は、id と表示名と注のほかは、同じ。
形は、直線2本と、緩和区間つきの半円2つ（左回り）。寸法は、下の定数（定義データの _notes にも、同じ値を書く）。平らで、幅と路肩は一定。
  直線 → 半円（入口の緩和区間、円弧、出口の緩和区間）→ 直線 → 半円。緩和区間は、曲率を、0から 1/半径 まで、距離に比例して変える。
  半円1つの長さは、半径×π＋緩和区間（緩和区間の中で向きが変わる分だけ、円弧が短くなる）。
制御点は、約10 m刻み。直線は等間隔、緩和区間は2つに割り、円弧は等間隔に割る。座標は、mm に丸める。
頭の点は、1本目の直線の始まり（原点。向きは +x）。末尾の点は、頭の点を繰り返さない。
仮の周回路は、テストと指紋の土台。寸法を変えると、指紋の写しと、台本と、3Dの絵の見本が動く。
出荷するコードと、検証の道具は、このスクリプトを読まない。テスト（tests/test_track.py）が、定義データの制御点と照らす。
元は、設計時の試作（spikes/track/design_akane.py の、緩和区間つきの円弧）。
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/claude/ を読めるようにする

import ideal_bake  # noqa: E402
import track_file  # noqa: E402

LOOP_JSON = f"{track_file.TRACKS_DIR}/test_loop.json"
PACK_LOOP_JSON = "testpacks/extreme/tracks/wide_test_loop.json"
STRAIGHT_M = 200.0  # 直線の長さ
RADIUS_M = 45.0  # 半円の半径
TRANSITION_M = 25.0  # 緩和区間の長さ（入口と出口のそれぞれ）
SPACING_M = 10.0  # 制御点の刻みの目安
INTEGRATE_STEP_M = 0.02  # 円弧の位置を積み上げる刻み
TURN_RAD = math.pi  # 半円1つで変わる向き（左回り）
WIDTH_M, GRASS_M = 12.0, 8.0  # 舗装の幅と、その外の芝の幅（どこでも同じ）
LINE_S_M, FIRST_GAP_M = 66.0, 6.0  # スタートラインと、そこからスタートの枠0までの距離（車は、s = 60 に置く）
CHECKPOINTS_S_M = [250.0, 430.0, 610.0]
NOTES = {
    "test_loop": "仮の値：仮の周回路。テストと指紋の土台として残す（アプリが走るコースは、アカネ・ショート）。直線2本（200 m）と、緩和区間つきの半円2つ（半径45 m、緩和区間25 m）の、左回り。全長は約733 m。平らで、舗装の幅12 m、その外に芝8 m（どこでも同じ）、その外が壁。このファイルは、手で書き換えない（python3 tools/claude/make_test_loop.py --write で作る。--check で照らす）。合わせる予定は無い（変えると、指紋の写しが動く）。ただし、table、surfaces、wall、mesh は、アカネ・ショートと同じ値を使う。そちらを合わせる時は、ここも一緒に変わり、指紋の写しを取り直す。",
    "control_points": "仮の値：制御点は、寸法の式から作った（約10 m刻みの72点。座標は mm に丸める）。頭の点は、1本目の直線の始まり。頭の点を、末尾に繰り返さない。寸法を変えるときは、スクリプトの定数を変える。合わせる予定は無い（テストと指紋の土台）。",
    "line": "仮の値：スタートライン（s_m。コースに沿った距離。頭の制御点から）と、スタートの枠（grid。1つだけ。ラインの first_gap_m 手前の、中心線の上）。車を置く所は、1本目の直線の途中（s = 60）。グリッドからのスタートは試さない（枠が並ぶのは、アカネ・ショート）。合わせる予定は無い（テストと指紋の土台）。",
    "checkpoints_s_m": "仮の値：通過点。1周を、ラインと合わせて、ほぼ4つに分けた所。周回判定のテストで使う。合わせる予定は無い（テストと指紋の土台）。",
    "corners": "仮の値：コーナーの名と範囲（2つの半円。緩和区間を含む）。テストで使う。走りには効かない。合わせる予定は無い（テストと指紋の土台）。",
}
PACK_NOTES = {
    "pack": "試験用データ（extreme）。14字の表示名のコースを、1本足す。出荷物に入らない（clipping_point/ の外に置く）。コースの形と、ほかの値は、出荷するデータのコース（test_loop）と同じ値（python3 tools/claude/make_test_loop.py --write が、一緒に書く）。",
}


def arc_length() -> float:
    """半円1つ（緩和区間つき）の長さ。"""
    return RADIUS_M * TURN_RAD + TRANSITION_M


def arc_heading(u: float) -> float:
    """半円の始まりから u（m）進んだ所の、向きの変化（rad）。"""
    length = arc_length()
    if u < TRANSITION_M:
        return u * u / (2.0 * TRANSITION_M * RADIUS_M)
    if u > length - TRANSITION_M:
        return TURN_RAD - (length - u) ** 2 / (2.0 * TRANSITION_M * RADIUS_M)
    return TRANSITION_M / (2.0 * RADIUS_M) + (u - TRANSITION_M) / RADIUS_M


def arc_offset(heading: float, u_end: float) -> tuple:
    """向き heading で始まる半円を、u_end（m）進んだ所までの、位置の変化 (dx, dz)。中点で積み上げる。"""
    count = max(1, int(math.ceil(u_end / INTEGRATE_STEP_M)))
    du = u_end / count
    x = z = 0.0
    for index in range(count):
        h = heading + arc_heading((index + 0.5) * du)
        x += du * math.cos(h)
        z += du * math.sin(h)
    return x, z


def straight_offsets() -> list:
    """直線の中の、制御点の位置（始まりからの距離）。終わりの点は、次の半円の頭なので、入れない。"""
    count = int(round(STRAIGHT_M / SPACING_M))
    return [STRAIGHT_M * index / count for index in range(count)]


def arc_offsets() -> list:
    """半円の中の、制御点の位置。緩和区間は2つに割り、円弧は等間隔に割る。終わりの点は、次の直線の頭なので、入れない。"""
    length = arc_length()
    circle = length - 2.0 * TRANSITION_M
    count = max(1, int(round(circle / SPACING_M)))
    return [0.0, 0.5 * TRANSITION_M, *(TRANSITION_M + circle * index / count for index in range(count + 1)), length - 0.5 * TRANSITION_M]


def control_points() -> tuple:
    """制御点 [{"x_m", "z_m", "y_m", "width_m", "bank_deg"}] と、1周して戻った所のずれ（m と rad）、全長（m）。"""
    points = []
    x = z = heading = 0.0
    for _ in range(2):
        for offset in straight_offsets():
            points.append((x + offset * math.cos(heading), z + offset * math.sin(heading)))
        x += STRAIGHT_M * math.cos(heading)
        z += STRAIGHT_M * math.sin(heading)
        for offset in arc_offsets():
            dx, dz = arc_offset(heading, offset) if offset > 0.0 else (0.0, 0.0)
            points.append((x + dx, z + dz))
        dx, dz = arc_offset(heading, arc_length())
        x += dx
        z += dz
        heading += TURN_RAD
    rounded = [
        {"x_m": round(px, 3) + 0.0, "z_m": round(pz, 3) + 0.0, "y_m": 0.0, "width_m": WIDTH_M, "bank_deg": 0.0} for px, pz in points  # + 0.0 は、−0.0 を 0.0 にする
    ]
    return rounded, (math.hypot(x, z), heading - 2.0 * TURN_RAD), 2.0 * (STRAIGHT_M + arc_length())


def loop_entry() -> dict:
    """仮の周回路の、コースの項目（頭に注）。"""
    arc = arc_length()
    return track_file.track_entry(
        notes=NOTES, ident="test_loop", name="TEST LOOP", line_s=LINE_S_M,
        grid={"slots": 1, "first_gap_m": FIRST_GAP_M, "slot_gap_m": 7.0, "lateral_m": 0.0, "pole_side": "L"},
        checkpoints=CHECKPOINTS_S_M, sides_default={"kerb_m": 0.0, "grass_m": GRASS_M, "gravel_m": 0.0}, sides=[],
        corners=[
            {"name": name, "from_s_m": round(start, 1), "to_s_m": round(start + arc, 1)}
            for name, start in (("C1", STRAIGHT_M), ("C2", 2.0 * STRAIGHT_M + arc))
        ],
        scenery=[],  # テストと指紋の土台なので、置かない（3Dの絵の判定も、コースだけで見る）
        points=control_points()[0],
    )


def main() -> int:
    points, (gap_m, gap_rad), length = control_points()
    entry = loop_entry()
    pack_entry = {**entry, track_file.NOTES_KEY: PACK_NOTES, "id": "wide_test_loop", "name": "M" * 14}
    detail = (
        f"points={len(points)} length_m={length:.2f} closing_gap_m={gap_m:.4f} closing_turn_rad={gap_rad:.6f} "
        f"ideal={len(entry['ideal']['offsets_m'])} ideal_line_m={ideal_bake.line_length(entry):.1f}"
    )
    return track_file.main(
        "make_test_loop", "仮の周回路の定義データを、寸法の式から作る", detail,
        {LOOP_JSON: track_file.text_of(entry), PACK_LOOP_JSON: track_file.text_of(pack_entry)},
    )


if __name__ == "__main__":
    sys.exit(main())
