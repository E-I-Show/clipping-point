"""理想ラインを計算して、コースの項目に焼く値（ideal）を作る。作業用のスクリプト（単独では回さない）。

使うのは make_akane.py と make_test_loop.py（コースのファイルを書くとき）。計算は、デスクトップ版で約0.5秒かかるので、出荷するコードは、
焼いた値（横のずれの並び）を読むだけにする。目標速度は、車ごとに変わるので、焼かない（起動の後に計算する）。
計算のしかた（relax）：設計時の試作（spikes/track/track.py の relax_racing_line）と同じ。点を、コースの法線に沿って動かし、そこの曲率を、
前後の曲率の、長さで重みを付けた平均に合わせる。粗い間引きから細かい刻みへ、順に繰り返す（K1999 と呼ばれる方式）。横のずれは、
舗装の端から余裕（MARGIN_M）を引いた所で切る。曲率の2階差分を最小にする方式は、ヘアピンで内側に張り付くので使わない（試作の実測）。
焼く点数は、コースの表の点の数の半分（1周を等しく割る）。小数3桁。平面の形の要約値（cp_core/track.py の shape_digest()）を添える。
コースの形を変えたら、焼き直す（読み込み検査が、要約値の違いで落とす）。
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # tools/ を読めるようにする

from _common import APP, INCOMPLETE  # noqa: E402

if str(APP) not in sys.path:
    sys.path.append(str(APP))  # cp_core を読む。後ろに足す（標準ライブラリの名前を隠さないように）

from cp_core import track  # noqa: E402 - pyxel を読み込まないモジュール

MARGIN_M = 1.3  # 舗装の端からの余裕（m）。車の半幅0.85 mと、少しの余り。試作の値
THINNING = (64, 32, 16, 8, 4, 2, 1)  # 間引きの段階。表の点を、この数おきに動かす。粗いほうから
ITERATIONS = 100  # 間引き1段階あたりの、繰り返しの数（間引きの数の平方根の整数部分を掛ける）
MIN_STATIONS = 5  # 間引いた点が、これより少なければ、その段階は飛ばす（前後2点ずつを見るため）


def relax(course: track.Track, margin: float = MARGIN_M) -> list:
    """理想ライン。返すのは、表の点ごとの、横のずれ（m。左が正）。"""
    n = course.n
    samples = [course.sample(index) for index in range(n)]
    cx, cz = [sample[0] for sample in samples], [sample[1] for sample in samples]
    nx, nz = [-math.sin(sample[2]) for sample in samples], [math.cos(sample[2]) for sample in samples]  # 左の法線
    reach = [max(0.0, sample[4] - margin) for sample in samples]
    offsets = [0.0] * n
    px, pz = list(cx), list(cz)

    def curvature(a: int, b: int, c: int) -> float:
        """3点を通る円の曲率（左へ曲がるとき正）。"""
        x1, z1 = px[b] - px[a], pz[b] - pz[a]
        x2, z2 = px[c] - px[b], pz[c] - pz[b]
        x3, z3 = px[c] - px[a], pz[c] - pz[a]
        den = math.sqrt((x1 * x1 + z1 * z1) * (x2 * x2 + z2 * z2) * (x3 * x3 + z3 * z3))
        return 2.0 * (x1 * z2 - z1 * x2) / den if den > 1e-12 else 0.0

    def move(i: int, offset: float) -> None:
        px[i], pz[i] = cx[i] + offset * nx[i], cz[i] + offset * nz[i]

    def adjust(p: int, i: int, q: int, target: float) -> None:
        """点 i を、法線に沿って動かし、p、i、q の3点の曲率を target に合わせる。"""
        vx, vz = px[q] - px[p], pz[q] - pz[p]
        den = vx * nz[i] - vz * nx[i]
        if -1e-9 < den < 1e-9:
            return
        offset = -(vx * (cz[i] - pz[p]) - vz * (cx[i] - px[p])) / den  # p と q を結ぶ線の上（曲率0）
        probe = 0.1
        move(i, offset + probe)
        change = curvature(p, i, q)
        if change > 1e-12 or change < -1e-12:
            offset += probe * target / change
        offsets[i] = max(-reach[i], min(reach[i], offset))
        move(i, offsets[i])

    for step in THINNING:
        stations = list(range(0, n - n % step, step))
        count = len(stations)
        if count < MIN_STATIONS:
            continue
        for _ in range(ITERATIONS * int(math.sqrt(step))):
            for k in range(count):
                i, p, q = stations[k], stations[k - 1], stations[(k + 1) % count]
                before, after = curvature(stations[k - 2], p, i), curvature(i, q, stations[(k + 2) % count])
                to_p = math.hypot(px[i] - px[p], pz[i] - pz[p])
                to_q = math.hypot(px[q] - px[i], pz[q] - pz[i])
                adjust(p, i, q, (to_q * before + to_p * after) / (to_p + to_q))
        for k in range(count if step > 1 else 0):  # 間引いた点の間を、前後の曲率を補間して埋める
            i, q = stations[k], stations[(k + 1) % count]
            before, after = curvature(stations[k - 1], i, q), curvature(i, q, stations[(k + 2) % count])
            span = (q - i) % n
            for inner in range(1, span):
                u = inner / span
                adjust(i, (i + inner) % n, q, (1.0 - u) * before + u * after)
    return offsets


def bake(entry: dict) -> dict:
    """コースの項目（ideal のほかの鍵がそろったもの）から、ideal の値を作る。"""
    course = track.build_track(entry)
    offsets = relax(course)
    count = course.n // 2
    baked = [round(offsets[round(index * course.n / count) % course.n], 3) + 0.0 for index in range(count)]  # + 0.0 は、−0.0 を 0.0 にする
    return {"margin_m": MARGIN_M, "shape_digest": track.shape_digest(entry), "offsets_m": baked}


def line_length(entry: dict) -> float:
    """焼いた理想ラインの長さ（m）。点を、直線で結んで測る。"""
    course, offsets = track.build_track(entry), entry["ideal"]["offsets_m"]
    step = course.length / len(offsets)
    points = [course.pose_at(index * step, offset)[:2] for index, offset in enumerate(offsets)]
    return sum(math.dist(a, b) for a, b in zip(points, points[1:] + points[:1]))


if __name__ == "__main__":
    print("  ideal_bake: 単独では回さない。コースのファイルを作る make_akane.py か make_test_loop.py を、--write で回す（理想ラインも焼き直す）。")
    sys.exit(INCOMPLETE)
