"""コース（cp_core.track）のテスト。コースの表、照会、位置を引く口、壁の押し戻し、形の検査、メッシュ用の数値。pyxel は読み込まない。

コースは、実物の定義データ（clipping_point/data/tracks/）を、アプリと同じ読み方で読んで作る。2本ある。
仮の周回路（test_loop）は、直線2本（200 m）と、緩和区間つきの半円2つ（半径45 m、緩和区間25 m）の左回り。平らで、幅と路肩は一定。
  s = 0〜200 が1本目の直線（頭の制御点から）、200〜366.4 が1つ目の半円（円弧は 225〜341.4）、366.4〜566.4 が2本目の直線、その先が2つ目の半円。
アカネ・ショート（akane_short）は、約1,800 mの右回り。高さ、幅、バンク、縁石、グラベルが、場所で変わる。末尾の節で、設計時の試作
（spikes/track/）の表と、値を照らす。
"""
import functools
import importlib
import importlib.util
import json
import math
import random
import re
import subprocess
import sys

import pytest

import input_reference
from conftest import ROOT
from cp_app import data_files
from cp_core import track
from cp_core.input_frame import NEUTRAL
from cp_core.track import SURFACE_ASPHALT, SURFACE_GRASS, SURFACE_GRAVEL, SURFACE_KERB, Track, TrackQuery

STRAIGHT_M, RADIUS_M, TRANSITION_M = 200.0, 45.0, 25.0  # 仮の周回路の寸法（定義データの _notes と同じ）
ARC_M = RADIUS_M * math.pi + TRANSITION_M  # 半円1つの長さ
LAP_M = 2.0 * (STRAIGHT_M + ARC_M)  # 全長（約732.7 m）
HALF_M, WALL_M = 6.0, 14.0  # 幅の半分と、中心線から壁まで
HALF_LENGTH_M, HALF_WIDTH_M = 2.1, 0.85  # 壁の当たりに使う、車体の半長と半幅（車の値と同じ）
FIELDS = TrackQuery.__slots__  # 照会の結果の、全部の項目


@functools.cache
def game_data():
    return data_files.load({}, None)


def loop_entry() -> dict:
    """実物のコースの項目。引くたびに、新しい複製（テストの中で、書き換えてよい）。"""
    return game_data().entry("tracks", "test_loop")


@functools.cache
def loop() -> Track:
    return track.build_track(loop_entry())


def akane_entry() -> dict:
    """アカネ・ショートの項目。引くたびに、新しい複製。"""
    return game_data().entry("tracks", "akane_short")


@functools.cache
def akane() -> Track:
    return track.build_track(akane_entry())


def P(x: float, z: float, width_m: float = 12.0) -> dict:  # noqa: N802 - 制御点1つ（平ら）。短く書くための名
    return {"x_m": x, "z_m": z, "y_m": 0.0, "width_m": width_m, "bank_deg": 0.0}


def with_digest(entry: dict) -> dict:
    """形を変えた項目の、理想ラインの要約値を、いまの形のものにする（「焼き直す」の問題を出さない。横のずれは、元のまま）。"""
    entry["ideal"]["shape_digest"] = track.shape_digest(entry)
    return entry


def changed(width_m=None, grass_m=None, **values) -> dict:
    """仮の周回路の項目の、値を替えたもの。width_m は、全部の制御点の幅。grass_m は、路肩の既定の芝の幅。ほかは、頭の階の鍵。"""
    entry = loop_entry()
    entry.update(values)
    if width_m is not None:
        for point in entry["control_points"]:
            point["width_m"] = width_m
    if grass_m is not None:
        entry["sides_default"]["grass_m"] = grass_m
    return with_digest(entry)


def circle(radius: float) -> list:
    """半径 radius の円を、左回りに回る制御点（40点）。"""
    return [P(radius * math.cos(2.0 * math.pi * index / 40), radius * math.sin(2.0 * math.pi * index / 40)) for index in range(40)]


def values(query: TrackQuery) -> tuple:
    return tuple(getattr(query, name) for name in FIELDS)


def same_answer(a: TrackQuery, b: TrackQuery) -> bool:
    """取り直したか（requeried）のほかが、全部同じか。"""
    return all(getattr(a, name) == getattr(b, name) for name in FIELDS if name != "requeried")


def lap_gap(course: Track, a: float, b: float) -> float:
    """コースに沿った距離の差の大きさ（1周で折り返す）。"""
    return abs((a - b + 0.5 * course.length) % course.length - 0.5 * course.length)


# --- コースの表 ---
def test_track_table_of_the_test_loop_has_the_designed_length_and_closes_after_one_lap():
    course = loop()
    assert type(course) is Track and course.track_id == "test_loop"
    assert course.length == pytest.approx(LAP_M, abs=0.05)
    assert course.n == 366 and course.ds == pytest.approx(course.length / course.n) and course.ds == pytest.approx(2.0, abs=0.01)
    assert course.turning == pytest.approx(2.0 * math.pi, abs=1e-9)  # 左回りに、ちょうど1周
    # 頭の点は、1本目の直線の始まり。末尾の点の次は、頭の点（すき間が、ほかの刻みと同じ）。
    first, last = course.sample(0), course.sample(course.n - 1)
    assert (first[0], first[1]) == pytest.approx((0.0, 0.0), abs=1e-3)
    assert math.hypot(first[0] - last[0], first[1] - last[1]) == pytest.approx(course.ds, abs=1e-3)
    assert course.line_s == 66.0 and course.grid_slots == 1 and course.checkpoints == (250.0, 430.0, 610.0)
    x, z, heading = course.start_pose()
    assert (x, z, heading) == pytest.approx((60.0, 0.0, 0.0), abs=1e-6)  # スタートは、1本目の直線の途中（ラインの6 m手前）
    assert course.start_pose() == course.slot_pose(0) == course.pose_at(60.0)


def test_track_table_keeps_the_straights_straight_and_the_arcs_at_the_designed_radius():
    course = loop()
    for index in range(course.n):
        x, z, heading, curvature, half, wall_left, wall_right = course.sample(index)
        s = index * course.ds
        assert (half, wall_left, wall_right) == (HALF_M, WALL_M, WALL_M)
        assert curvature > -1e-3  # 左回り。右へは曲がらない
        on_first_straight = 15.0 <= s <= STRAIGHT_M - 15.0
        on_second_straight = STRAIGHT_M + ARC_M + 15.0 <= s <= 2.0 * STRAIGHT_M + ARC_M - 15.0
        if on_first_straight or on_second_straight:
            assert abs(curvature) < 1e-4, s  # 直線の曲率は、0に近い
            assert z == pytest.approx(0.0 if on_first_straight else 91.154, abs=0.01), s
        for arc_start in (STRAIGHT_M, 2.0 * STRAIGHT_M + ARC_M):
            if arc_start + TRANSITION_M + 10.0 <= s <= arc_start + ARC_M - TRANSITION_M - 10.0:
                assert 1.0 / curvature == pytest.approx(RADIUS_M, rel=0.01), s  # 半円の半径は、45 mに近い
    assert max(course.sample(index)[3] for index in range(course.n)) < 1.0 / (RADIUS_M * 0.99)


def test_track_table_cannot_be_changed_after_it_is_built():
    course = loop()
    for name, value in (("length", 1.0), ("n", 5), ("_x", ()), ("_half", (1.0,)), ("line_s", 0.0), ("extra", 1)):
        with pytest.raises(AttributeError):
            setattr(course, name, value)
    # 点ごとの値は、どれもタプル（並びだと、中身を書き換えられる）。
    columns = [name for name in Track.__slots__ if name.startswith("_") and name not in ("_built", "_surfaces")]
    assert len(columns) == 25 and all(type(getattr(course, name)) is tuple and len(getattr(course, name)) == course.n for name in columns)
    # 路面の種類の値も、タプル（辞書だと、中身を書き換えられる。表は、覚えて、世界どうしで同じものを持つ）。
    assert type(course._surfaces) is tuple and len(course._surfaces) == len(track.SURFACES)
    with pytest.raises(TypeError):
        course._surfaces[1] = 1.0
    with pytest.raises(AttributeError):
        course.surface(SURFACE_GRASS).mu = 1.0


def test_track_table_of_the_same_entry_is_built_once_and_handed_out_again():
    # 同じ中身の項目からは、前に作った表を、そのまま渡す（読み込み検査の形の検査と、世界で、2度作らない）。
    first = track.build_track(loop_entry())
    assert track.build_track(loop_entry()) is first  # 別の辞書でも、中身が同じなら、同じ表
    assert track.build_track(dict(reversed(loop_entry().items()))) is first  # 鍵の順は、関係ない
    # 中身が1か所でも違えば、別の表（id だけで覚えない）。
    wider = track.build_track(changed(width_m=14.0))
    assert wider is not first and wider.sample(0)[4] == 7.0 and first.sample(0)[4] == HALF_M
    moved = loop_entry()
    moved["control_points"][10]["z_m"] = 0.5
    assert track.build_track(moved) is not first and track.build_track(moved).sample(50)[1] != first.sample(50)[1]
    assert track.build_track(changed(line={"s_m": 16.0})).start_pose()[0] == pytest.approx(10.0, abs=1e-6)
    assert track.build_track(loop_entry()) is first


def test_track_remembered_tables_are_bounded_and_a_failed_build_is_not_remembered(monkeypatch):
    built = []

    class Counting(Track):
        def __init__(self, entry: dict) -> None:
            built.append(entry["control_points"][0]["width_m"])
            super().__init__(entry)

    monkeypatch.setattr(track, "Track", Counting)
    monkeypatch.setattr(track, "_built", {})
    widths = [10.0 + index for index in range(track.BUILT_MAX + 1)]
    for width in widths:
        track.build_track(changed(width_m=width))
    assert built == widths and len(track._built) == track.BUILT_MAX == 4
    track.build_track(changed(width_m=widths[-1]))  # 直近のものは、覚えている
    assert built == widths
    track.build_track(changed(width_m=widths[0]))  # いちばん古いものは、忘れている（作り直す）
    assert built == [*widths, widths[0]] and len(track._built) == track.BUILT_MAX
    # 使うと、新しい扱いになる（次に忘れるのは、使っていないもの）。
    track.build_track(changed(width_m=widths[2]))
    track.build_track(changed(width_m=99.0))
    track.build_track(changed(width_m=widths[2]))
    assert built == [*widths, widths[0], 99.0]
    # 作れなかった項目（計算の例外）は、覚えない。次も、同じ例外になる。
    broken = changed(control_points=[P(0.0, 0.0)] * 4)
    for _ in range(2):
        with pytest.raises(ZeroDivisionError):
            track.build_track(broken)
    assert len(track._built) == track.BUILT_MAX


def test_track_shape_check_and_the_later_build_share_one_table(monkeypatch):
    # 読み込み検査（形の検査）を通した項目から、表を作る。表を作る計算は、1度だけ。
    from cp_core import datadefs

    built = []

    class Counting(Track):
        def __init__(self, entry: dict) -> None:
            built.append(entry["id"])
            super().__init__(entry)

    monkeypatch.setattr(track, "Track", Counting)
    monkeypatch.setattr(track, "_built", {})
    data = datadefs.load_game_data(data_files.read_sources(data_files.DATA_DIR))
    assert built == ["akane_short", "test_loop"]  # コースごとに、1度
    for ident in ("test_loop", "akane_short"):
        assert track.build_track(data.entry("tracks", ident)).track_id == ident
    datadefs.load_game_data(data_files.read_sources(data_files.DATA_DIR))  # もう1度読んでも、作り直さない
    assert built == ["akane_short", "test_loop"]


def test_track_surface_values_come_from_the_entry():
    course = loop()
    assert track.SURFACES == (SURFACE_ASPHALT, SURFACE_KERB, SURFACE_GRASS, SURFACE_GRAVEL) == ("asphalt", "kerb", "grass", "gravel")
    # 種類、摩擦係数、抵抗（止まりかけと、時速90 kmから上）、荒れ。グラベルの、止まりかけの抵抗は、0.10 より大きくしない（グラベルで止まった車が、
    # 抜け出せなくなる）。舗装と縁石には、抵抗が無い。
    values_of = {"asphalt": (1.0, 0.0, 0.0, 0.0), "kerb": (0.92, 0.0, 0.0, 0.5), "grass": (0.55, 0.03, 0.12, 0.3), "gravel": (0.45, 0.1, 0.7, 0.5)}
    assert track.ROLL_FAST_M_S == 25.0
    for made in (course, akane()):
        for name, want in values_of.items():
            surface = made.surface(name)
            assert type(surface) is track.Surface and surface == (name, *want) and (surface.mu, surface.roll_extra, surface.roll_fast, surface.bump) == want
    assert course.surface("grass") is course.surface("grass")  # 毎tick引いても、作り直さない
    for name in ("sand", "", None, 0):
        with pytest.raises(KeyError):
            course.surface(name)
    slippery = changed(surfaces={**loop_entry()["surfaces"], "kerb": {"mu": 0.3, "roll_extra": 0.2, "roll_fast": 0.4, "bump": 0.1}})
    assert track.build_track(slippery).surface("kerb") == ("kerb", 0.3, 0.2, 0.4, 0.1)
    assert (course.wall_restitution, course.wall_friction) == (0.15, 0.35)


# --- 位置を引く口 ---
def test_track_pose_at_walks_down_the_first_straight_and_wraps_after_one_lap():
    course = loop()
    for s in (0.0, 10.0, 99.5, 180.0):
        assert course.pose_at(s) == pytest.approx((s, 0.0, 0.0), abs=2e-3)
        assert course.pose_at(s, 3.0) == pytest.approx((s, 3.0, 0.0), abs=2e-3)  # 横のずれは、左（+z）が正
        assert course.pose_at(s, -3.0) == pytest.approx((s, -3.0, 0.0), abs=2e-3)
    # 2本目の直線は、逆向き（向きは π）。左は −z。
    x, z, heading = course.pose_at(STRAIGHT_M + ARC_M + 50.0, 2.0)
    assert (x, z) == pytest.approx((150.0, 91.154 - 2.0), abs=0.01) and abs(heading) == pytest.approx(math.pi, abs=1e-3)
    # 1周で折り返す。
    for s in (3.0, 250.0, 700.0):
        assert course.pose_at(s + course.length) == pytest.approx(course.pose_at(s), abs=1e-6)
        assert course.pose_at(s - course.length) == pytest.approx(course.pose_at(s), abs=1e-6)
    assert all(-math.pi < course.pose_at(index * 1.5)[2] <= math.pi for index in range(490))  # 向きは、−π〜π


# --- 照会 ---
@pytest.mark.parametrize("s", [0.0, 0.7, 60.0, 199.0, 212.0, 283.2, 360.0, 420.0, 566.0, 650.0, 732.0])
@pytest.mark.parametrize("lateral", [0.0, 3.0, -3.0, 5.99, -5.99, 6.01, -6.01, 13.9, -13.9])
def test_track_query_is_the_inverse_of_pose_at_inside_the_walls(s, lateral):
    course = loop()
    x, z, heading = course.pose_at(s, lateral)
    found = course.query(x, z)
    assert lap_gap(course, found.s, s) < 1e-6 and found.lateral == pytest.approx(lateral, abs=1e-6)
    assert 0.0 <= found.s < course.length  # コースに沿った距離は、0以上、全長未満
    assert math.cos(found.heading - heading) == pytest.approx(1.0, abs=1e-9)
    assert found.surface == (SURFACE_ASPHALT if abs(lateral) <= HALF_M else SURFACE_GRASS)  # 舗装の端の内は舗装、外は芝
    assert (found.half_left, found.half_right, found.wall_left, found.wall_right) == (HALF_M, HALF_M, WALL_M, WALL_M)
    assert found.to_wall_left == pytest.approx(WALL_M - lateral, abs=1e-6) and found.to_wall_right == pytest.approx(WALL_M + lateral, abs=1e-6)
    assert found.to_wall_left > 0.0 and found.to_wall_right > 0.0
    assert (found.height, found.grade, found.bank_slope, found.bank_rate) == (0.0, 0.0, 0.0, 0.0) and found.requeried is False  # 平らなコース
    assert 0 <= found.index < course.n and found.index * course.ds <= found.s + 1e-9 < (found.index + 1) * course.ds + 1e-9
    # 位置を引く口へ戻すと、元の位置。
    assert course.pose_at(found.s, found.lateral)[:2] == pytest.approx((x, z), abs=1e-6)


def test_track_query_gives_the_curvature_of_the_place():
    course = loop()
    assert abs(course.query(*course.pose_at(100.0)[:2]).curvature) < 1e-4
    assert 1.0 / course.query(*course.pose_at(STRAIGHT_M + ARC_M / 2.0, 2.0)[:2]).curvature == pytest.approx(RADIUS_M, rel=0.01)


@pytest.mark.parametrize("s", [100.0, 283.0, 500.0])
def test_track_query_beyond_a_wall_reports_a_negative_distance_to_that_wall(s):
    course = loop()
    for lateral, side in ((15.5, "left"), (-15.5, "right")):
        if lateral > 0.0 and 200.0 < s < 366.0:
            continue  # 半円の内側は、壁の外へ遠く出ると、曲率の中心に近づく。外側だけを見る
        found = course.query(*course.pose_at(s, lateral)[:2])
        assert found.lateral == pytest.approx(lateral, abs=1e-6) and found.surface == SURFACE_GRASS
        beyond, inside = (found.to_wall_left, found.to_wall_right) if side == "left" else (found.to_wall_right, found.to_wall_left)
        assert beyond == pytest.approx(-1.5, abs=1e-6) and inside == pytest.approx(2.0 * WALL_M + 1.5, abs=1e-6)


def drive_around(course: Track, step_m: float, laps: float = 1.2):
    """コースに沿って、step_m ずつ進む位置の列（横のずれは、左右に振る）。1周をまたぐ。"""
    count = int(course.length * laps / step_m)
    for index in range(count):
        s = index * step_m
        yield course.pose_at(s, 5.0 * math.sin(s * 0.05))[:2]


def test_track_query_with_the_previous_segment_gives_the_same_answer_and_never_requeries():
    course = loop()
    hint, indices = None, []
    for x, z in drive_around(course, 1.0):
        local = course.query(x, z, hint)
        assert local.requeried is False  # 正しい前回の区間なら、取り直さない（頭の1回は、前回の区間が無い）
        assert values(local) == values(course.query(x, z))  # 前回の区間つきと、無しで、同じ答え
        hint = local.index
        indices.append(hint)
    assert indices[0] == 0 and max(indices) == course.n - 1 and indices[-1] < course.n // 2  # 1周をまたいで、頭へ戻っている
    assert len(set(indices)) == course.n  # 全部の区間を通った


def test_track_query_walks_backwards_from_the_previous_segment_too():
    course = loop()
    hint = course.query(*course.pose_at(30.0)[:2]).index
    for s in (25.0, 12.0, 1.0, -8.0, -20.0):  # 後ろへ動いて、1周の境目を逆にまたぐ
        x, z, _ = course.pose_at(s)
        found = course.query(x, z, hint)
        assert found.requeried is False and found.s == pytest.approx(s % course.length, abs=1e-6)
        hint = found.index


@pytest.mark.parametrize("wrong", [100, 183, 300, -40, 366 + 120, 10 ** 6 + 7])
def test_track_query_with_a_far_segment_requeries_and_gives_the_same_answer(wrong):
    course = loop()
    x, z, _ = course.pose_at(60.0, 2.5)
    plain = course.query(x, z)
    far = course.query(x, z, wrong)
    assert far.requeried is True and plain.requeried is False
    assert same_answer(far, plain) and far.s == pytest.approx(60.0, abs=1e-6) and far.lateral == pytest.approx(2.5, abs=1e-6)


def test_track_query_stays_on_the_leg_of_the_previous_segment_when_that_leg_runs_alongside():
    # 向かい側の直線の、同じ x の区間を、前回の区間として渡す。位置を挟む区間が、その近くにあるので、そちらの道の上の答えになる
    # （隣の道へ飛ばないための決め。取り直さない）。車を置き直した後は、前回の区間を渡さない。
    course = loop()
    x, z, _ = course.pose_at(60.0, 2.5)
    opposite = course.query(*course.pose_at(STRAIGHT_M + ARC_M + 140.0)[:2])  # 2本目の直線の、x = 60 の所
    stuck = course.query(x, z, opposite.index)
    assert stuck.requeried is False and stuck.index == opposite.index
    assert stuck.lateral == pytest.approx(91.154 - 2.5, abs=0.01) and stuck.to_wall_left < 0.0  # 向かい側から見ると、壁のはるか外
    assert course.query(x, z, None).s == pytest.approx(60.0, abs=1e-6)


def test_track_query_reaches_as_far_as_the_walk_limit_from_the_previous_segment():
    course = loop()
    start = course.query(*course.pose_at(100.0)[:2])

    def at_segment(offset: int) -> TrackQuery:
        """前回の区間から、offset 区間だけ離れた区間の、真ん中の点を、前回の区間つきで引く。"""
        found = course.query(*course.pose_at((start.index + offset + 0.5) * course.ds)[:2], start.index)
        assert found.index == start.index + offset
        return found

    assert track.QUERY_MAX_WALK == 16
    assert [at_segment(offset).requeried for offset in (1, 8, 15, -1, -8, -16)] == [False] * 6  # 前へ15区間、後ろへ16区間までは、歩いて届く
    assert [at_segment(offset).requeried for offset in (16, 17, 40, -17, -18, -40)] == [True] * 6  # その先は、全部を探して取り直す


def test_track_query_without_a_previous_segment_finds_the_nearer_leg_from_anywhere():
    course = loop()
    for x, z, s_want, lateral_want in ((100.0, 30.0, 100.0, 30.0), (100.0, 60.0, STRAIGHT_M + ARC_M + 100.0, 31.154), (-80.0, 45.577, 649.57, -22.5)):
        found = course.query(x, z)
        assert found.requeried is False and found.surface == SURFACE_GRASS
        assert found.s == pytest.approx(s_want, abs=0.05) and found.lateral == pytest.approx(lateral_want, abs=0.05)
    assert course.nearest_index(0.0, 0.0) == 0 and course.nearest_index(60.2, -3.0) == 30


# --- 壁の押し戻し ---
def push(course: Track, s: float, lateral: float, heading: float, speed: float, travel=None) -> tuple:
    """コースの上の点に置いた車を、押し戻す。travel は、進む向き（無ければ、車の向き）。返すのは (押し戻しの結果, 照会)。"""
    x, z, _ = course.pose_at(s, lateral)
    travel = heading if travel is None else travel
    found = course.query(x, z)
    return course.push_out(found, x, z, speed * math.cos(travel), speed * math.sin(travel), heading, HALF_LENGTH_M, HALF_WIDTH_M), found


def test_track_wall_contact_uses_the_car_as_an_oriented_rectangle():
    course = loop()
    for lateral, heading, want in (
        (WALL_M - HALF_WIDTH_M - 0.01, 0.0, (0.0, 0)),  # 壁と平行。半幅ぶん、寄れる
        (WALL_M - HALF_WIDTH_M + 0.25, 0.0, (0.25, 1)),
        (WALL_M - HALF_LENGTH_M - 0.01, math.pi / 2.0, (0.0, 0)),  # 壁へ正面。半長ぶん
        (WALL_M - HALF_LENGTH_M + 0.5, math.pi / 2.0, (0.5, 1)),
        (-(WALL_M - HALF_WIDTH_M + 0.25), 0.0, (0.25, -1)),  # 右の壁
        (-(WALL_M - HALF_LENGTH_M + 0.5), -math.pi / 2.0, (0.5, -1)),
        (0.0, 0.7, (0.0, 0)),
    ):
        x, z, _ = course.pose_at(100.0, lateral)
        pen, side = course.wall_contact(course.query(x, z), heading, HALF_LENGTH_M, HALF_WIDTH_M)
        assert (pen, side) == pytest.approx(want, abs=1e-6), (lateral, heading)
    # 斜め。法線へ投影した長さは、|sin|×半長 ＋ |cos|×半幅。
    x, z, _ = course.pose_at(100.0, 12.5)
    pen, side = course.wall_contact(course.query(x, z), math.radians(30.0), HALF_LENGTH_M, HALF_WIDTH_M)
    assert side == 1 and pen == pytest.approx(12.5 + 0.5 * HALF_LENGTH_M + math.cos(math.radians(30.0)) * HALF_WIDTH_M - WALL_M, abs=1e-6)
    assert pen == pytest.approx(0.286, abs=1e-3)


@pytest.mark.parametrize("angle_deg, speed_after", [(5.0, 28.84), (15.0, 25.88), (30.0, 20.07), (60.0, 5.99), (90.0, 4.50)])
def test_track_wall_takes_speed_away_by_the_angle_of_the_hit(angle_deg, speed_after):
    # 毎秒30 mで、左の壁へ当たる。当たった後の速さは、設計の「コース」の表と、試作の実測の値。
    course = loop()
    angle = math.radians(angle_deg)
    (x, z, wvx, wvz, hit, impact), _ = push(course, 100.0, 13.5, angle, 30.0)
    assert hit is True and impact == pytest.approx(30.0 * math.sin(angle))
    assert math.hypot(wvx, wvz) == pytest.approx(speed_after, abs=0.01)
    assert wvz == pytest.approx(-0.15 * 30.0 * math.sin(angle))  # 壁へ向かう速度は、反発の割合で跳ね返る
    assert -1e-9 <= wvx < 30.0 * math.cos(angle) + 1e-9  # 壁に沿う速度は、摩擦で減る（向きは変わらない）
    # 押し戻した後は、めり込んでいない。壁に沿っては、動かさない。
    after = course.query(x, z)
    assert course.wall_contact(after, angle, HALF_LENGTH_M, HALF_WIDTH_M)[0] == pytest.approx(0.0, abs=1e-9)
    assert after.s == pytest.approx(100.0, abs=1e-6) and after.lateral < 13.5


def test_track_wall_pushes_a_car_at_rest_out_without_giving_it_speed():
    course = loop()
    (x, z, wvx, wvz, hit, impact), _ = push(course, 100.0, 13.6, 0.3, 0.0)
    assert hit is True and impact == 0.0 and (wvx, wvz) == (0.0, 0.0)
    assert course.wall_contact(course.query(x, z), 0.3, HALF_LENGTH_M, HALF_WIDTH_M)[0] == pytest.approx(0.0, abs=1e-9)


def test_track_wall_leaves_the_velocity_alone_when_the_car_is_already_moving_away():
    course = loop()
    # 車体は壁へ向いたまま、後ろ（壁から離れる向き）へ動いている。押し戻すが、速度は変えない。
    (x, z, wvx, wvz, hit, impact), _ = push(course, 100.0, 13.0, math.pi / 2.0, 3.0, travel=-math.pi / 2.0)
    assert hit is True and impact == 0.0 and (wvx, wvz) == pytest.approx((0.0, -3.0))
    assert course.query(x, z).lateral == pytest.approx(WALL_M - HALF_LENGTH_M, abs=1e-6)


def test_track_wall_does_nothing_when_the_car_does_not_touch_it():
    course = loop()
    x, z, _ = course.pose_at(100.0, 5.0)
    found = course.query(x, z)
    assert course.push_out(found, x, z, 20.0, 9.0, 0.4, HALF_LENGTH_M, HALF_WIDTH_M) == (x, z, 20.0, 9.0, False, 0.0)


def test_track_wall_on_the_right_and_in_the_arc_pushes_back_towards_the_centre_line():
    course = loop()
    # 右の壁（1本目の直線では −z の側）。
    (x, z, wvx, wvz, hit, impact), _ = push(course, 100.0, -13.5, -math.radians(30.0), 30.0)
    assert hit is True and impact == pytest.approx(15.0) and wvz == pytest.approx(0.15 * 15.0) and z > -13.5
    # 半円の外側（右の壁）へ、正面から。押し戻しは、コースの法線の向き（中心線へ寄る）。
    s = STRAIGHT_M + ARC_M / 2.0
    heading = course.pose_at(s)[2] - math.pi / 2.0
    (x, z, wvx, wvz, hit, impact), found = push(course, s, -12.5, heading, 20.0)
    after = course.query(x, z)
    assert hit is True and impact == pytest.approx(20.0, abs=1e-6) and math.hypot(wvx, wvz) == pytest.approx(3.0, abs=1e-6)
    assert after.lateral == pytest.approx(-(WALL_M - HALF_LENGTH_M), abs=1e-3) and after.s == pytest.approx(found.s, abs=1e-3)


# --- コースの範囲（リプレイの、位置の量子化） ---
@pytest.mark.parametrize("make", [loop, akane])
def test_track_bounds_hold_both_walls_with_two_metres_to_spare(make):
    course = make()
    x_min, x_max, z_min, z_max = course.bounds()
    # 表の点と、点の間の真ん中の、左右の壁。左の壁だけが外に出る所と、右の壁だけが外に出る所がある（向きは、照会の逆の口から引く）。
    walls = []
    for step in range(2 * course.n):
        _, _, _, _, _, left, right = course.sample(step // 2)
        s = 0.5 * step * course.ds
        walls += [course.pose_at(s, left)[:2], course.pose_at(s, -right)[:2]]
    xs, zs = [x for x, _ in walls], [z for _, z in walls]
    # いちばん外の壁まで、ちょうど余白の分（点の間の真ん中は、弦と弧の差だけ、ずれてよい）。
    assert (min(xs) - x_min, x_max - max(xs), min(zs) - z_min, z_max - max(zs)) == pytest.approx((2.0, 2.0, 2.0, 2.0), abs=0.05)


def test_track_bounds_of_the_test_loop_are_its_designed_size():
    # 1本目の直線は、z = 0 を +x へ。右の壁は、その 14 m 手前の側（−z）。コースは左回りなので、外側の壁は、どこでも右。
    x_min, x_max, z_min, z_max = loop().bounds()
    assert z_min == pytest.approx(-(WALL_M + 2.0), abs=0.01)
    top = max(z for _, z, _, _, _, _, _ in map(loop().sample, range(loop().n)))
    assert z_max == pytest.approx(top + WALL_M + 2.0, abs=0.01) and x_min < 0.0 < STRAIGHT_M < x_max


# --- 形の検査 ---
def square(side_m: float, per_side: int) -> list:
    """1辺 side_m の正方形を、左回りに回る制御点（1辺を per_side 等分）。"""
    corners = ((0.0, 0.0), (side_m, 0.0), (side_m, side_m), (0.0, side_m))
    points = []
    for index, (x0, z0) in enumerate(corners):
        x1, z1 = corners[(index + 1) % 4]
        points += [P(x0 + (x1 - x0) * step / per_side, z0 + (z1 - z0) * step / per_side) for step in range(per_side)]
    return points


def test_track_shape_problems_are_none_for_the_shipped_entries():
    assert track.shape_problems(loop_entry()) == [] and track.shape_problems(akane_entry()) == []
    # 半径160 mの円（左回りと、右回り）も通る。
    assert track.shape_problems(changed(control_points=circle(160.0))) == []
    assert track.shape_problems(changed(control_points=circle(160.0)[::-1])) == []
    assert track.build_track(changed(control_points=circle(160.0)[::-1])).turning == pytest.approx(-2.0 * math.pi, abs=1e-9)


def test_track_shape_check_stops_at_a_degenerate_loop_before_it_builds_the_table():
    points = loop_entry()["control_points"]
    # 点が足りない。
    assert track.shape_problems(changed(control_points=points[:3])) == [(("control_points",), "3 control points (at least 4)")]
    assert track.shape_problems(changed(control_points=[])) == [(("control_points",), "0 control points (at least 4)")]
    # 制御点の間隔が0（同じ点が続く。頭の点を、末尾に繰り返した）。
    repeated = [*points, dict(points[0])]
    assert track.shape_problems(changed(control_points=repeated)) == [
        (("control_points", 72), "this point and the next are 0.000 m apart (at least 0.5; do not repeat the first point at the end)")
    ]
    # 全部が同じ点。どの間隔も、問題。表を作る計算（0で割る）には、進まない。
    same = [P(5.0, 5.0) for _ in range(6)]
    assert [path for path, _ in track.shape_problems(changed(control_points=same))] == [("control_points", index) for index in range(6)]
    # 短すぎる輪と、長すぎる輪。
    assert track.shape_problems(changed(control_points=square(1.0, 1))) == [(("control_points",), "the loop is 4.0 m long (must be 16.0..20000.0)")]
    assert track.shape_problems(changed(control_points=square(6000.0, 20))) == [(("control_points",), "the loop is 24000.0 m long (must be 16.0..20000.0)")]


def test_track_shape_check_finds_a_loop_that_is_not_closed():
    points = loop_entry()["control_points"]
    assert track.shape_problems(changed(control_points=points[:40])) == [
        (("control_points",), "not closed: the gap from the last point back to the first is 192.9 m (the longest other gap is 12.5 m)")
    ]


def test_track_shape_check_finds_a_figure_of_eight():
    # 8の字。1周の向きの変化が、0になる。
    points = [P(60.0 * math.sin(2.0 * math.pi * index / 48), 30.0 * math.sin(4.0 * math.pi * index / 48)) for index in range(48)]
    problems = track.shape_problems(changed(control_points=points, grass_m=0.0, width_m=4.0))
    assert len(problems) == 1 and problems[0][0] == ("control_points",) and problems[0][1].startswith("not one closed loop: the heading turns ")


def test_track_shape_check_finds_a_radius_that_is_too_small_and_an_inner_wall_that_folds():
    # 小さな四角。角の半径が、最小半径（8 m）より小さい。内側の壁（14 m）も、曲率の中心を越える。
    # ラインや通過点は、この小さい輪の外なので、その問題も並ぶ。ここでは、形の問題だけを見る。
    problems = [problem for problem in track.shape_problems(changed(control_points=square(30.0, 3))) if problem[0][0] == "control_points"]
    assert [path for path, _ in problems] == [("control_points",), ("control_points",)]  # 折り返した壁は、必ず交わるので、自己交差の行は出さない
    assert problems[0][1].startswith("radius ") and problems[0][1].endswith("(at least 8.0)")
    assert problems[1][1].startswith("the inner wall (14.0 m from the centre line) folds over at s=")
    # 実物の形のまま、芝を広げる。半径は足りているが、内側の壁（幅の半分6 m＋芝34 m）が、半径45 mに近すぎる。
    problems = track.shape_problems(changed(grass_m=34.0))
    assert len(problems) == 1 and problems[0][1].startswith("the inner wall (40.0 m from the centre line) folds over at s=")
    assert track.shape_problems(changed(grass_m=30.0)) == []  # 1 − 36/45 は、線（0.15）より大きい


def test_track_shape_check_finds_a_grade_that_is_too_steep():
    # 平らなコースの、制御点1つだけを、持ち上げる。上りと下りの、どちらかが線（0.12）を超える。
    def bumped(height: float) -> list:
        entry = loop_entry()
        entry["control_points"][10]["y_m"] = height
        return track.shape_problems(entry)  # 高さは、理想ラインの要約値に入らないので、焼き直しの行は出ない

    assert bumped(0.5) == [] and bumped(-0.5) == []
    for height in (2.0, -2.0):
        problems = bumped(height)
        assert len(problems) == 1 and problems[0][0] == ("control_points",)
        assert problems[0][1].startswith("grade ") and problems[0][1].endswith("(at most 0.12 either way)")


def hairpin_moved(metres: float) -> dict:
    """アカネ・ショートの、2つ目のヘアピン（T7）の制御点を、入る道の向きへ metres 動かしたもの（脚が延びる）。"""
    entry, course = akane_entry(), akane()
    corner = next(row for row in entry["corners"] if row["name"] == "T7")
    heading = course.pose_at(corner["from_s_m"] - 5.0)[2]
    for point in entry["control_points"]:
        found = course.query(point["x_m"], point["z_m"])
        if corner["from_s_m"] - 1.0 <= found.s <= corner["to_s_m"] + 1.0 and abs(found.lateral) < 0.5:
            point["x_m"] += metres * math.cos(heading)
            point["z_m"] += metres * math.sin(heading)
    return with_digest(entry)


def test_track_shape_check_finds_a_centre_line_that_crosses_itself():
    # ヘアピンの脚を延ばして、メインストレートを横切らせる。1周の向きの変化は変わらないので、8の字の検査では拾えない。
    entry = hairpin_moved(90.0)
    assert Track(entry).turning == pytest.approx(-2.0 * math.pi, abs=1e-6)
    problems = [message for path, message in track.shape_problems(entry) if path == ("control_points",)]
    assert len(problems) == 1 and problems[0].startswith("the centre line at s=") and " crosses the centre line at s=" in problems[0]


def test_track_shape_check_finds_run_off_areas_that_overlap():
    # ヘアピン（T4）へ入る直線の、右の路肩を広げる。戻る道が、右へ約32 mの所を走っているので、壁が、向こうの道にかかる。
    # 壁の寄り方の上限は、広げておく（広げた区間が約50 mと短く、いつもの上限では、壁が、向こうの道まで届く前に、戻り始める）。
    def widened(gravel_m: float) -> list:
        entry = akane_entry()
        entry["table"]["wall_slope_max"] = 1.0
        entry["sides"].append({"side": "R", "from_s_m": 532.7, "to_s_m": 581.7, "kerb_m": 0.0, "grass_m": 4.0, "gravel_m": gravel_m})
        return track.shape_problems(with_digest(entry))

    assert widened(2.0) == []
    problems = widened(30.0)
    assert len(problems) == 1 and problems[0][0] == ("control_points",)
    assert " crosses the " in problems[0][1] and "wall at s=" in problems[0][1] and problems[0][1].endswith(" (the run-off areas overlap)")


def test_track_shape_check_finds_gravel_on_the_low_side_of_a_bank():
    # バンク3度のヘアピン（T4、右コーナー）の内側（右）へ、次のコーナーの外側のグラベルを伸ばす（試作の形）。道へ戻る向きが、5%の登りになる。
    def reaching(start: float) -> list:
        entry = akane_entry()
        (run,) = (row for row in entry["sides"] if row["side"] == "R" and row["from_s_m"] == 661.1)
        run["from_s_m"] = start
        return track.shape_problems(with_digest(entry))

    assert reaching(661.1) == [] and reaching(660.0) == []
    problems = reaching(640.7)
    assert [path for path, _ in problems] == [("sides",)]
    assert problems[0][1].startswith("gravel on the low side of the bank at s=6") and "(R, 5." in problems[0][1] and problems[0][1].endswith("(R, 5.2% down to the wall, at most 3%): a car that stops there cannot climb back")
    # 高い側（T4の外側）のグラベルと、浅いバンク（1.5度のT3とT5）の低い側にかかる所は、問題にしない（道へ戻る向きが、下りか、浅い登り）。
    course = akane()
    assert course.side_at(620.0, "L")[2] - course.side_at(620.0, "L")[1] == pytest.approx(8.0) and course.query(*course.pose_at(620.0)[:2]).bank_slope == pytest.approx(math.tan(math.radians(3.0)), rel=0.01)


def test_track_shape_check_finds_a_wall_that_moves_too_fast_or_stands_on_the_road(monkeypatch):
    # 表を作る所が、壁の寄り方を抑え損ねた（抑える計算を外す）。側ごとに、いちばん急な所の1件。
    with monkeypatch.context() as patch:
        patch.setattr(track, "_limit_slope", lambda wall, rise: wall)
        patch.setattr(track, "_built", {})
        problems = track.shape_problems(akane_entry())
    assert [path for path, _ in problems] == [("sides",), ("sides",)]
    assert re.fullmatch(r"the left wall moves 0\.85 m sideways per metre at s=3\d\d m \(at most 0\.2\)", problems[0][1]), problems
    assert re.fullmatch(r"the right wall moves 0\.65 m sideways per metre at s=\d+ m \(at most 0\.2\)", problems[1][1]), problems
    # 路肩の無いコースの、制御点1つだけ、舗装の幅を広げる。片側へ4 m広がるのに、壁は、隣の制御点（約10 m先）から2 mしか広がれない。
    entry = changed(grass_m=0.0)
    entry["control_points"][5]["width_m"] = 20.0
    problems = track.shape_problems(with_digest(entry))
    assert [path for path, _ in problems] == [("sides",), ("sides",)]
    for (_, message), side in zip(problems, ("left", "right")):
        assert message.startswith(f"the {side} wall stands ") and " m inside the edge of the kerb at s=50 m: " in message
    entry["control_points"][5]["width_m"] = 14.0  # 緩やかなら、通る
    assert track.shape_problems(with_digest(entry)) == []


def test_track_shape_check_finds_a_line_and_grid_slots_in_bad_places():
    def places(line_s=66.0, **grid) -> list:
        entry = loop_entry()
        entry["line"]["s_m"] = line_s
        entry["grid"].update(grid)
        return [problem for problem in track.shape_problems(entry) if problem[0][0] != "checkpoints_s_m"]

    assert places(lateral_m=5.0) == [] and places(lateral_m=5.0, pole_side="R", slots=6) == []
    want = [(("grid", "lateral_m"), "slot 0, 5.5 m from the centre line, is not on the asphalt (half width 6.0 m, keep 1.0 m from the edge)")]
    assert places(lateral_m=5.5) == places(lateral_m=5.5, pole_side="R") == places(lateral_m=5.5, slots=6) == want  # 6つとも外でも、1件
    assert places(line_s=800.0) == [(("line", "s_m"), "800.0 is beyond the lap length 732.7 m")]
    # コーナーの途中には、枠を置かない。枠0は直線の上でも、後ろの枠が、コーナーに入れば、挙げる（1つ目の半円の終わりは、s = 366.4）。
    assert places(line_s=290.0) == [(("grid",), "slot 0 at s=284 m is on a curve (radius 45 m, at least 150.0)")]
    assert places(line_s=390.0) == []
    behind = places(line_s=390.0, slots=6)
    assert len(behind) == 1 and behind[0][0] == ("grid",) and behind[0][1].startswith("slot 4 at s=356 m is on a curve (radius ")
    # ラインより手前が、表の頭（s = 0）をまたいでも、折り返して見る。
    assert places(line_s=3.0) == []  # 枠0は s = 729.7。2つ目の半円の緩和区間の終わりで、半径は約400 m
    assert places(line_s=3.0, slots=2)[0][1].startswith("slot 1 at s=723 m is on a curve (radius ")


def test_track_shape_check_finds_checkpoints_in_bad_places():
    def checkpoints(*places: float, line_s: float = 66.0) -> list:
        return track.shape_problems(changed(checkpoints_s_m=list(places), line={"s_m": line_s}))

    good = " (must be more than 20.0 m and less than half a lap)"
    assert checkpoints(250.0, 430.0, 610.0) == [] and checkpoints(300.0, 600.0) == [] and checkpoints(300.0, 600.0, 10.0) == []  # 表の頭を越えても、ラインの後の順
    # 順が違う。隣との間が狭い。半周以上あく。最後の通過点から、ラインまで。
    assert checkpoints(430.0, 250.0, 610.0) == [(("checkpoints_s_m", 1), f"checkpoint 1 comes -180.0 m after checkpoint 0{good}")]
    assert checkpoints(80.0, 400.0) == [(("checkpoints_s_m", 0), f"checkpoint 0 comes 14.0 m after the line{good}"), (("checkpoints_s_m", 1), f"the line comes 398.7 m after checkpoint 1{good}")]
    assert checkpoints(250.0, 260.0, 600.0) == [(("checkpoints_s_m", 1), f"checkpoint 1 comes 10.0 m after checkpoint 0{good}")]
    assert checkpoints(100.0, 500.0) == [(("checkpoints_s_m", 1), f"checkpoint 1 comes 400.0 m after checkpoint 0{good}")]
    assert checkpoints(300.0, 600.0, 60.0) == [(("checkpoints_s_m", 2), f"the line comes 6.0 m after checkpoint 2{good}")]
    assert checkpoints(250.0, 430.0, 733.0) == [(("checkpoints_s_m", 2), "733.0 is beyond the lap length 732.7 m")]


def test_track_shape_check_finds_side_runs_and_corners_in_bad_places():
    def run(start: float, end: float) -> dict:
        return {"side": "L", "from_s_m": start, "to_s_m": end, "kerb_m": 1.0, "grass_m": 3.0, "gravel_m": 0.0}

    def corner(name: str, start: float, end: float) -> dict:
        return {"name": name, "from_s_m": start, "to_s_m": end}

    assert track.shape_problems(changed(sides=[run(700.0, 30.0), run(0.0, 732.7)])) == []  # 表の頭をまたぐ区間と、1周の全部
    assert track.shape_problems(changed(sides=[run(10.0, 20.0), run(740.0, 750.0), run(700.0, 733.5)])) == [
        (("sides", 1, "from_s_m"), "740.0 is beyond the lap length 732.7 m"), (("sides", 1, "to_s_m"), "750.0 is beyond the lap length 732.7 m"),
        (("sides", 2, "to_s_m"), "733.5 is beyond the lap length 732.7 m"),
    ]
    # 表の点を1つも含まない区間は、黙って効かないので、問題にする。
    assert track.shape_problems(changed(sides=[run(50.0, 50.0), run(50.5, 51.5)])) == [
        (("sides", 0), "50.0..50.0 covers no point of the table"), (("sides", 1), "50.5..51.5 covers no point of the table"),
    ]
    assert track.shape_problems(changed(corners=[corner("C1", 200.0, 366.4), corner("C2", 900.0, 100.0), corner("C1", 5.0, 5.0)])) == [
        (("corners", 1, "from_s_m"), "900.0 is beyond the lap length 732.7 m"), (("corners", 2), "5.0..5.0 covers no point of the table"),
        (("corners", 2, "name"), "'C1' is already used"),
    ]


def test_track_shape_check_finds_an_ideal_line_that_is_stale_or_off_the_asphalt():
    def ideal(entry: dict, **values) -> list:
        entry["ideal"].update(values)
        return track.shape_problems(entry)

    digest = loop_entry()["ideal"]["shape_digest"]
    # 形を少し変えただけの、古い理想ライン。全長は、ほとんど変わらない。
    entry = loop_entry()
    entry["control_points"][30]["width_m"] = 11.5
    now = track.shape_digest(entry)
    assert now != digest and Track(entry).length == loop().length
    assert ideal(entry) == [
        (("ideal", "shape_digest"), f"baked for another shape ({digest}, this shape gives {now}): write this file again with the script that makes it (tools/claude/make_akane.py or make_test_loop.py, --write), which bakes the ideal line; sizes are changed in the script, not here")
    ]
    # 点の間隔（全長 ÷ 点の数）が、2〜6 mの外。
    assert ideal(loop_entry(), offsets_m=[0.0] * 123) == [] and ideal(loop_entry(), offsets_m=[0.0] * 366) == []
    assert ideal(loop_entry(), offsets_m=[0.0] * 122) == [(("ideal", "offsets_m"), "122 points are 6.01 m apart (must be 2.0..6.0)")]
    assert ideal(loop_entry(), offsets_m=[0.0] * 367) == [(("ideal", "offsets_m"), "367 points are 2.00 m apart (must be 2.0..6.0)")]
    # 舗装の端から0.5 m以上、内側。外の点は、全部挙げる。
    offsets = [0.0] * 183
    offsets[0], offsets[7], offsets[9], offsets[182] = 5.5, 5.6, -5.6, -9.0
    off = "is not on the asphalt (half width 6.0 m, keep 0.5 m from the edge)"
    assert ideal(loop_entry(), offsets_m=offsets) == [(("ideal", "offsets_m", 7), f"5.6 {off}"), (("ideal", "offsets_m", 9), f"-5.6 {off}"), (("ideal", "offsets_m", 182), f"-9.0 {off}")]
    # ほかの形の問題があれば、理想ラインの行は、混ざらない（形を壊すと、要約値も必ず変わる）。
    entry = loop_entry()
    entry["control_points"][10]["z_m"] = 8.0
    assert track.shape_digest(entry) != digest
    assert [path for path, _ in track.shape_problems(entry)] == [("control_points",), ("control_points",)]


def test_track_shape_digest_covers_what_the_ideal_line_depends_on_and_nothing_else():
    base = track.shape_digest(akane_entry())
    assert base == akane_entry()["ideal"]["shape_digest"] and 0 <= base < 2 ** 32
    assert track.shape_digest(loop_entry()) == loop_entry()["ideal"]["shape_digest"] != base

    def after(change) -> int:
        entry = akane_entry()
        change(entry)
        return track.shape_digest(entry)

    changing = {
        "x": lambda e: e["control_points"][40].update(x_m=e["control_points"][40]["x_m"] + 0.001),
        "z": lambda e: e["control_points"][134].update(z_m=e["control_points"][134]["z_m"] - 0.001),
        "width": lambda e: e["control_points"][0].update(width_m=12.001),
        "the order of the points": lambda e: e["control_points"].reverse(),
        "the default kerb": lambda e: e["sides_default"].update(kerb_m=0.001),
        "the default grass": lambda e: e["sides_default"].update(grass_m=4.001),
        "the default gravel": lambda e: e["sides_default"].update(gravel_m=0.001),
        "the side of a run": lambda e: e["sides"][0].update(side="R"),
        "the start of a run": lambda e: e["sides"][0].update(from_s_m=122.6),
        "the end of a run": lambda e: e["sides"][27].update(to_s_m=92.6),
        "the kerb of a run": lambda e: e["sides"][27].update(kerb_m=0.5),
        "the grass of a run": lambda e: e["sides"][27].update(grass_m=1.6),
        "the gravel of a run": lambda e: e["sides"][27].update(gravel_m=0.1),
        "a run less": lambda e: e["sides"].pop(),
        "the sample step": lambda e: e["table"].update(sample_step_m=2.001),
        "the dense step": lambda e: e["table"].update(dense_step_m=0.251),
    }
    found = {name: after(change) for name, change in changing.items()}
    assert base not in found.values() and len(set(found.values())) == len(found)
    for change in (
        lambda e: e["control_points"][40].update(y_m=9.0), lambda e: e["control_points"][40].update(bank_deg=-1.0), lambda e: e.update(name="X", id="x"),
        lambda e: e["ideal"].update(margin_m=0.5, shape_digest=1, offsets_m=[]), lambda e: e["line"].update(s_m=9.0), lambda e: e["mesh"].update(step_m=5.0),
        lambda e: e["corners"].pop(), lambda e: e["wall"].update(friction=0.1), lambda e: e["control_points"][0].update(x_m=0, z_m=0, width_m=12),  # 整数で書いても、同じ値
        lambda e: e["table"].update(wall_slope_max=0.5),  # 動くのは、舗装の外の壁だけ
    ):
        assert after(change) == base


# --- コースのファイルを、寸法の式から作る補助（tools/claude/ の make_test_loop.py、make_akane.py、ideal_bake.py、track_file.py） ---
def helper(name: str):
    """作業の補助のモジュール（tools/claude/<name>.py）を読み込む。"""
    if str(ROOT / "tools" / "claude") not in sys.path:
        sys.path.append(str(ROOT / "tools" / "claude"))
    return importlib.import_module(name)


def test_track_files_are_the_ones_the_helpers_write():
    # コースのファイルは、手で書かない。寸法から作った文（理想ラインの計算も含む）と、全部同じ。
    make_akane, make_test_loop, track_file = helper("make_akane"), helper("make_test_loop"), helper("track_file")
    loop_made = make_test_loop.loop_entry()
    pack_made = {**loop_made, "_notes": make_test_loop.PACK_NOTES, "id": "wide_test_loop", "name": "M" * 14}
    for path, made in ((make_akane.AKANE_JSON, make_akane.akane_entry()), (make_test_loop.LOOP_JSON, loop_made), (make_test_loop.PACK_LOOP_JSON, pack_made)):
        text = track_file.text_of(made)
        assert (ROOT / path).read_text(encoding="utf-8") == text, path
        assert json.loads(text) == made
        assert not re.search(r"-0\.0(?!\d)", text)  # −0.0 を書かない
        # 書く形：上の鍵は1行に1つ。制御点、路肩の区間、コーナー、景観物は、1行に1件。横のずれは、1行に20個。
        lines = text.splitlines()
        assert sum(line.startswith("    {") for line in lines) == sum(len(made[key]) for key in ("control_points", "sides", "corners", "scenery"))
        assert [line.split('"')[1] for line in lines if line.startswith('  "')] == list(made)
        rows = lines[next(index for index, line in enumerate(lines) if '"offsets_m": [' in line) + 1:lines.index("  ]},")]
        counts = [len(row.strip().rstrip(",").split(", ")) for row in rows]
        assert counts[:-1] == [20] * (len(rows) - 1) and sum(counts) == len(made["ideal"]["offsets_m"])


def test_track_akane_helper_stops_when_the_parts_do_not_close(monkeypatch, capsys):
    # コーナーの角度の合計が1回転でないと、長さは解けても、スタートラインの上で折れる。形の検査を通りうるので、作る所で止める。
    make_akane = helper("make_akane")
    assert make_akane.closing_turn() == pytest.approx(0.0, abs=1e-12)
    assert make_akane.close_lengths() == pytest.approx({"A1": 152.539, "B": 235.871, "S89": 57.817}, abs=1e-3)
    parts = make_akane.PARTS
    bent = tuple(part._replace(angle=-135.0) if part.name == "T9" else part for part in parts)
    longer = tuple(part._replace(length=900.0) if part.name == "S12" else part for part in parts)  # 残りの直線の長さが、足りない
    for changed, word in ((bent, "-355"), (longer, "0以下")):
        monkeypatch.setattr(make_akane, "PARTS", changed)
        monkeypatch.setattr(sys, "argv", ["make_akane.py", "--write"])
        before = (ROOT / make_akane.AKANE_JSON).read_bytes()
        assert make_akane.main() == 1
        said = capsys.readouterr().out
        assert word in said and said.splitlines()[-1].endswith("reason=not_closed")
        assert (ROOT / make_akane.AKANE_JSON).read_bytes() == before  # 何も書かない


def test_track_ideal_bake_says_which_script_to_run():
    # 単独で回されたら、何もせずに0で終わらない（読み込み検査の行を見て、焼き直そうとした人が迷わないように）。
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "claude" / "ideal_bake.py")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "make_akane.py" in done.stdout and "--write" in done.stdout


def test_track_map_paints_the_bands_where_they_are_and_is_not_mirrored():
    # 俯瞰図（tools/claude/track_map.py）。目で見る絵が、コースの表のとおりであること。右が +x、上が +z。
    track_map = helper("track_map")
    picture = track_map.draw(akane(), akane_entry())
    for s, lateral, want in ((280.0, 2.0, "asphalt"), (280.0, 6.3, "kerb"), (280.0, 7.6, "grass"), (280.0, 13.0, "gravel"), (280.0, -8.5, "grass"), (280.0, 25.0, "ground"), (820.0, -7.0, "grass")):
        assert picture.color_at(*akane().pose_at(s, lateral)[:2]) == want, (s, lateral)
    assert picture.color_at(*akane().slot_pose(3)[:2]) == "slot" and picture.color_at(0.0, 2.0) == "line"
    left, up = picture.place(0.0, 0.0), picture.place(10.0, 20.0)
    assert (up[0] - left[0], up[1] - left[1]) == pytest.approx((10.0 * picture.scale, -20.0 * picture.scale))
    data = picture.png()
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB`\x82") and int.from_bytes(data[16:20], "big") == picture.width
    # 名に使う字が、全部ある。
    used = {letter for entry in (akane_entry(), loop_entry()) for row in entry["corners"] for letter in row["name"] + entry["name"]}
    assert used <= set(track_map.FONT)


def test_track_control_points_of_the_test_loop_are_the_ones_the_formula_gives():
    # 定義データの制御点は、手で書かない。寸法（直線、半径、緩和区間）から作った点と、同じ。試験用データのコースも、同じ点。
    make_test_loop = helper("make_test_loop")

    points, (gap_m, gap_rad), length = make_test_loop.control_points()
    assert points == loop_entry()["control_points"]
    assert points == data_files.load({data_files.PACK_ENV: "extreme"}, None).entry("tracks", "wide_test_loop")["control_points"]
    assert len(points) == 72 and gap_m < 1e-6 and abs(gap_rad) < 1e-9  # 1周して、頭の点へ戻る
    assert (make_test_loop.STRAIGHT_M, make_test_loop.RADIUS_M, make_test_loop.TRANSITION_M) == (STRAIGHT_M, RADIUS_M, TRANSITION_M)
    assert length == pytest.approx(LAP_M) and loop().length == pytest.approx(length, abs=0.05)
    assert all(type(point["x_m"]) is float and type(point["z_m"]) is float for point in points)
    assert points[0] == P(0.0, 0.0) and points[-1] == P(-12.494, 0.289)  # 平ら、幅12 m
    # 緩和区間は、向きの変化が、円弧へなめらかにつながる（区切りの所で、同じ値）。
    for edge in (make_test_loop.TRANSITION_M, make_test_loop.arc_length() - make_test_loop.TRANSITION_M):
        assert make_test_loop.arc_heading(edge - 1e-9) == pytest.approx(make_test_loop.arc_heading(edge + 1e-9), abs=1e-9)
    assert make_test_loop.arc_heading(make_test_loop.arc_length()) == pytest.approx(math.pi)


def test_track_shape_problems_come_as_key_paths_and_texts():
    for entry in (changed(control_points=square(30.0, 3)), changed(line={"s_m": 800.0}), changed(control_points=[]), {**loop_entry(), "sides": akane_entry()["sides"]}):
        problems = track.shape_problems(entry)
        assert problems and all(type(path) is tuple and type(message) is str and message for path, message in problems)


# --- メッシュ用の数値（Track.mesh_chunks）。頂点は、ロジックの座標。面の向きは、(b−a)×(c−a) が外向き ---
MESH_STEP_M, MESH_STRIPS, MESH_LINE_M, MESH_WALL_HEIGHT_M, MESH_CHUNK_M = 4.0, 4, 0.2, 0.9, 60.0  # 実物のコースの、メッシュの寸法
MESH_KERB_STRIPE_M, MESH_START_LINE_M = 4.0, 2.0  # 同じく、縁石の1つの色の長さと、スタート線の長さ
MESH_SEGMENTS, MESH_CHUNKS = 183, 12  # 1周の断面の数（全長÷4 m。断面の間の数も同じ）と、塊の数（全長÷60 m）
MESH_TRIANGLES_PER_SEGMENT = 2 * (MESH_STRIPS + 2 + 2 + 2 + 2)  # 近い版の、路面4、白線2、芝2、壁2、法面2 の四角形（縁石とグラベルの無い所）
MESH_FAR_STEP_M, MESH_FAR_TURN_DEG, MESH_FAR_LINE_M, MESH_SLOPE_RATIO, MESH_GROUND_DROP_M = 8.0, 12.0, 0.4, 1.5, 0.05  # 遠い版と、法面と、遠い地面の寸法
MESH_SINK_M = 0.02  # 法面の下端の、遠い地面の板より下へ伸ばす深さ
MESH_SEAM_GAP_M, MESH_SEAM_M, MESH_WALL_STRIPE_M = 25.0, 0.6, 8.0  # 同じく、路面の継ぎ目の間隔と長さ、壁の1つの色の長さ
MESH_SEAMS = 29  # 仮の周回路の、路面の継ぎ目の数（全長÷25 m）
MESH_MARK_GAP_M, MESH_MARK_M, MESH_MARK_WIDTH_M, MESH_MARK_SIDES = 8.0, 2.4, 0.16, (0.17, 0.55)  # 同じく、路面の印の間隔、長さ、幅、横の位置（舗装の半分に対する割合）
MESH_MARK_GAPS = 92  # 仮の周回路の、路面の印の間隔の数（全長÷8 m）。間隔1つに、印が4本
MESH_BAR_TRIANGLES = 2 * (1 + MESH_SEAMS + 4 * MESH_MARK_GAPS)  # 路面に重ねる帯（スタート線1本と、継ぎ目と、印）の四角形
WALLS = ("wall", "wall_dark")  # 壁の部品（明るい色と、暗い色）


@functools.cache
def loop_mesh() -> tuple:
    return loop().mesh_chunks()


@functools.cache
def akane_mesh() -> tuple:
    return akane().mesh_chunks()


def versions(chunk) -> tuple:
    """塊の、近い版と遠い版の、部品の並び。"""
    return chunk.parts, chunk.far_parts


def mesh_triangles(chunks, name: str, far: bool = False):
    """部品 name の、(頂点の並び, 三角形) を、全部の塊から順に出す。近い版か、遠い版（far）の。"""
    for chunk in chunks:
        for part in versions(chunk)[far]:
            if part.name == name:
                for triangle in part.triangles:
                    yield part.vertices, triangle


def test_track_mesh_sizes_come_from_the_entry():
    course = loop()
    assert (course.mesh_step, course.mesh_strips, course.mesh_line, course.mesh_wall_height, course.mesh_chunk) == (
        MESH_STEP_M, MESH_STRIPS, MESH_LINE_M, MESH_WALL_HEIGHT_M, MESH_CHUNK_M,
    )
    assert (course.mesh_kerb_stripe, course.mesh_start_line) == (MESH_KERB_STRIPE_M, MESH_START_LINE_M)
    assert (course.mesh_seam_gap, course.mesh_seam, course.mesh_wall_stripe) == (MESH_SEAM_GAP_M, MESH_SEAM_M, MESH_WALL_STRIPE_M)
    assert (course.mesh_mark_gap, course.mesh_mark, course.mesh_mark_width, course.mesh_mark_sides) == (MESH_MARK_GAP_M, MESH_MARK_M, MESH_MARK_WIDTH_M, MESH_MARK_SIDES)
    assert (course.mesh_far_step, course.mesh_far_turn, course.mesh_far_line, course.mesh_near) == (
        MESH_FAR_STEP_M, math.radians(MESH_FAR_TURN_DEG), MESH_FAR_LINE_M, 40.0,
    )
    assert (course.mesh_slope_ratio, course.mesh_ground_drop, course.mesh_ground_tile) == (MESH_SLOPE_RATIO, MESH_GROUND_DROP_M, 100.0)
    assert loop_entry()["mesh"] == akane_entry()["mesh"] == {
        "step_m": 4.0, "road_strips": 4, "line_m": 0.2, "kerb_stripe_m": 4.0, "start_line_m": 2.0, "seam_gap_m": 25.0, "seam_m": 0.6,
        "mark_gap_m": 8.0, "mark_m": 2.4, "mark_width_m": 0.16, "mark_sides": [0.17, 0.55], "wall_height_m": 0.9, "wall_stripe_m": 8.0, "chunk_m": 60.0,
        "far_step_m": 8.0, "far_turn_deg": 12.0, "far_line_m": 0.4, "near_m": 40.0, "slope_ratio": 1.5, "ground_drop_m": 0.05, "ground_tile_m": 100.0,
    }
    with pytest.raises(AttributeError):
        course.mesh_step = 8.0  # 表は、書き換えられない


def test_track_mesh_of_the_test_loop_has_twelve_chunks_and_about_5200_triangles():
    chunks = loop_mesh()
    assert type(chunks) is tuple and len(chunks) == MESH_CHUNKS and all(type(chunk) is track.MeshChunk for chunk in chunks)
    total = sum(chunk.triangle_count for chunk in chunks)
    assert total == MESH_SEGMENTS * MESH_TRIANGLES_PER_SEGMENT + MESH_BAR_TRIANGLES == 5188
    # 部品は、内から外の順（路面に重ねる帯は、最後）。色の役割の名は、パレットの役割の名。
    from cp_core import palette

    assert track.MESH_PARTS == ("road", "line", "kerb_red", "kerb_white", "grass", "gravel", "wall", "wall_dark", "slope", "seam", "mark", "start_line")
    assert [track.MESH_ROLES[name] for name in track.MESH_PARTS] == [
        "asphalt_mid", "white", "red", "white", "grass_mid", "sand_light", "silver", "asphalt_light", "grass_dark", "asphalt_dark", "asphalt_dark", "white",
    ]
    assert track.MESH_ROLES["slope"] == palette.ROLES[palette.FAR_GROUND]  # 法面は、遠い地面と同じ色
    for chunk in chunks:
        # 縁石もグラベルも無いコース。スタート線は、ラインのある塊にだけ入る。
        with_line = chunk.s_start <= loop().line_s < chunk.s_end
        assert [part.name for part in chunk.parts] == ["road", "line", "grass", *WALLS, "slope", "seam", "mark"] + ["start_line"] * with_line
        assert [part.name for part in chunk.far_parts] == ["road", "line", "grass", *WALLS, "slope"] + ["start_line"] * with_line  # 遠い版は、継ぎ目と印が無い
        assert all(type(part) is track.MeshPart and part.role == track.MESH_ROLES[part.name] for parts in versions(chunk) for part in parts)
        # 隣り合う断面の間1つに、路面の四角形が4つ（遠い版は1つ）、白線と芝と壁（2色の合計）と法面が、左右に1つずつ。
        segments = chunk.parts[0].triangle_count // (2 * MESH_STRIPS)
        far_segments = chunk.far_parts[0].triangle_count // 2
        for parts, count, strips in ((chunk.parts, segments, MESH_STRIPS), (chunk.far_parts, far_segments, 1)):
            counts = [part.triangle_count for part in parts]
            assert [*counts[:3], counts[3] + counts[4], counts[5]] == [count * 2 * strips, count * 4, count * 4, count * 4, count * 4]
        assert segments in (15, 16) and far_segments in (8, 9)  # 約60 m。遠い版の断面は、約8 mごとと、塊の両端
        for part in (*chunk.parts, *chunk.far_parts):
            assert type(part.vertices) is tuple and type(part.triangles) is tuple
            assert all(type(vertex) is tuple and len(vertex) == 3 for vertex in part.vertices)
            assert all(len(triangle) == 3 and all(type(index) is int and 0 <= index < len(part.vertices) for index in triangle) for triangle in part.triangles)
    assert set(track.MESH_ROLES) == set(track.MESH_PARTS) and set(track.MESH_ROLES.values()) <= set(palette.ROLES)


def test_track_mesh_chunks_cover_the_lap_once_and_their_circles_hold_every_vertex():
    course, chunks = loop(), loop_mesh()
    # コースに沿った範囲は、0 から全長まで、すき間も重なりも無い（どの断面の間も、塊のどれか1つに入る）。
    assert chunks[0].s_start == 0.0 and chunks[-1].s_end == course.length
    for before, after in zip(chunks, chunks[1:]):
        assert before.s_end == after.s_start
    spacing = course.length / MESH_SEGMENTS
    assert spacing == pytest.approx(MESH_STEP_M, abs=0.01)
    assert sum(round((chunk.s_end - chunk.s_start) / spacing) for chunk in chunks) == MESH_SEGMENTS
    for chunk in chunks:
        assert 55.0 <= chunk.s_end - chunk.s_start <= 65.0
        cx, cz = chunk.center
        reach = [math.hypot(vertex[0] - cx, vertex[2] - cz) for part in chunk.parts for vertex in part.vertices]
        assert max(reach) == pytest.approx(chunk.radius) and all(distance <= chunk.radius + 1e-9 for distance in reach)
        assert all(math.hypot(vertex[0] - cx, vertex[2] - cz) <= chunk.radius + 1e-9 for part in chunk.far_parts for vertex in part.vertices)  # 遠い版も
        assert 30.0 <= chunk.radius <= 45.0  # 長さ約60 m、幅28 m（壁から壁）の塊
        # 中心は、塊の範囲の真ん中あたりの、コースの上（壁の内）。
        found = course.query(cx, cz)
        assert abs(found.lateral) < WALL_M and lap_gap(course, found.s, 0.5 * (chunk.s_start + chunk.s_end)) < 10.0


def test_track_mesh_joins_the_chunks_and_closes_the_seam_of_the_lap():
    for chunks in (loop_mesh(), akane_mesh()):
        for name, across in (("road", MESH_STRIPS + 1), ("line", 4), ("grass", 4), ("wall", 4), ("slope", 4)):
            rows = [next(part.vertices for part in chunk.parts if part.name == name) for chunk in chunks]
            for index, vertices in enumerate(rows):
                # 塊の終わりの断面は、次の塊の頭の断面と、同じ頂点（最後の塊は、頭の塊へ戻る。1周の継ぎ目）。
                assert vertices[-across:] == rows[(index + 1) % len(rows)][:across], (name, index)
    chunks = loop_mesh()
    # 継ぎ目の、断面の間も、ほかと同じ長さ（約4 m）。
    last = next(part.vertices for part in chunks[-1].parts if part.name == "road")
    step = math.hypot(last[-1][0] - last[-1 - (MESH_STRIPS + 1)][0], last[-1][2] - last[-1 - (MESH_STRIPS + 1)][2])
    assert step == pytest.approx(MESH_STEP_M, abs=0.05)


def test_track_mesh_ground_faces_point_up_and_no_triangle_is_degenerate():
    from cp_core.mesh import face_normal

    for name in ("road", "line", "grass"):
        count = 0
        for vertices, triangle in mesh_triangles(loop_mesh(), name):
            nx, ny, nz = face_normal(vertices, triangle)
            assert ny > 0.01 and nx == 0.0 and nz == 0.0, (name, triangle)  # 上向き（高さは、どれも0）
            assert all(vertices[index][1] == 0.0 for index in triangle)
            count += 1
        assert count == MESH_SEGMENTS * (2 * MESH_STRIPS if name == "road" else 4)


def test_track_mesh_walls_stand_on_the_wall_line_and_face_the_track():
    from cp_core.mesh import face_normal

    course, count = loop(), 0
    for vertices, triangle in (found for name in WALLS for found in mesh_triangles(loop_mesh(), name)):
        nx, ny, nz = face_normal(vertices, triangle)
        assert ny == pytest.approx(0.0, abs=1e-9) and math.hypot(nx, nz) > 0.5  # 立った面
        assert sorted({vertices[index][1] for index in triangle}) == [0.0, MESH_WALL_HEIGHT_M]  # 高さは 0〜0.9 m
        middle_x = sum(vertices[index][0] for index in triangle) / 3.0
        middle_z = sum(vertices[index][2] for index in triangle) / 3.0
        found = course.query(middle_x, middle_z)
        assert abs(found.lateral) == pytest.approx(WALL_M, abs=0.05)  # 壁の位置
        # 左の法線（−sin h, cos h）との内積。左の壁（横のずれが正）は右を、右の壁は左を向く＝コースの側。
        towards_left = -math.sin(found.heading) * nx + math.cos(found.heading) * nz
        assert towards_left * found.lateral < 0.0, (found.s, found.lateral)
        count += 1
    assert count == MESH_SEGMENTS * 4


def test_track_mesh_bands_lie_side_by_side_across_the_track():
    # 照会で引き直す。路面は、白線の内。白線は、舗装の端の、外側0.2 m。芝は、舗装の端と、壁の間。重ならない。
    course, chunks = loop(), loop_mesh()
    inner = HALF_M - MESH_LINE_M
    bands = {"road": (0.0, inner), "line": (inner, HALF_M), "grass": (HALF_M, WALL_M), "wall": (WALL_M, WALL_M)}
    for name, (low, high) in bands.items():
        sides = set()
        for chunk in chunks:
            for vertex in next(part.vertices for part in chunk.parts if part.name == name):
                found = course.query(vertex[0], vertex[2])
                assert low - 0.02 <= abs(found.lateral) <= high + 0.02, (name, found.s, found.lateral)
                if abs(found.lateral) > 0.02:
                    sides.add(found.lateral > 0.0)
                if name == "road":
                    assert found.surface == SURFACE_ASPHALT  # 路面の頂点は、舗装の上
                elif name == "grass" and abs(found.lateral) > HALF_M + 0.02:
                    assert found.surface == SURFACE_GRASS  # 芝の、外の端の頂点は、芝の上
        assert sides == {True, False}, name  # 左にも、右にもある
    # 路面の頂点は、幅の向きに、等間隔に5つ（4つに割る。1つは約2.9 m）。
    row = next(part.vertices for part in chunks[0].parts if part.name == "road")[:MESH_STRIPS + 1]
    laterals = [course.query(vertex[0], vertex[2]).lateral for vertex in row]
    assert laterals == pytest.approx([-inner + 2.0 * inner * index / MESH_STRIPS for index in range(MESH_STRIPS + 1)], abs=1e-6)  # 右から左へ


def test_track_mesh_is_the_same_for_the_same_entry_and_follows_the_sizes():
    assert loop().mesh_chunks() == loop_mesh()  # 呼ぶたびに作るが、同じ数値
    assert Track(loop_entry()).mesh_chunks() == loop_mesh()  # 別に作った表からも、同じ

    def mesh_with(**sizes) -> tuple:
        entry = loop_entry()
        entry["mesh"].update(sizes)
        return Track(entry).mesh_chunks()

    def triangles(chunks) -> int:
        return sum(chunk.triangle_count for chunk in chunks)

    line = MESH_BAR_TRIANGLES
    assert triangles(mesh_with(step_m=8.0)) == 92 * MESH_TRIANGLES_PER_SEGMENT + line  # 断面が、約半分
    assert triangles(mesh_with(road_strips=2)) == MESH_SEGMENTS * 2 * (2 + 8) + line
    assert len(mesh_with(chunk_m=120.0)) == 6 and triangles(mesh_with(chunk_m=120.0)) == 5188
    assert triangles(mesh_with(seam_gap_m=50.0)) == 5188 - 2 * (MESH_SEAMS - 15)  # 継ぎ目の間隔が、2倍
    assert triangles(mesh_with(mark_gap_m=16.0)) == 5188 - 8 * (MESH_MARK_GAPS - 46)  # 路面の印の間隔が、2倍
    assert len(mesh_with(chunk_m=500.0)) == 1  # 塊は、1つ以上
    tall = mesh_with(wall_height_m=2.5)
    assert max(vertex[1] for chunk in tall for part in chunk.parts for vertex in part.vertices) == 2.5
    wide = mesh_with(line_m=1.0)
    row = next(part.vertices for part in wide[0].parts if part.name == "road")[:MESH_STRIPS + 1]
    assert abs(loop().query(row[0][0], row[0][2]).lateral) == pytest.approx(HALF_M - 1.0, abs=1e-6)
    # 塊の数は、断面の数を超えない（塊の長さの目安が、断面の間隔より短くても、空の塊を作らない）。
    coarse = mesh_with(step_m=20.0, chunk_m=10.0)
    assert len(coarse) == 37 and triangles(coarse) == 37 * MESH_TRIANGLES_PER_SEGMENT + line
    assert all(chunk.triangle_count >= MESH_TRIANGLES_PER_SEGMENT for chunk in coarse)


def test_track_mesh_leaves_the_grass_out_when_the_walls_stand_on_the_edge_of_the_asphalt():
    chunks = Track(changed(grass_m=0.0)).mesh_chunks()
    assert all([part.name for part in chunk.parts][:4] == ["road", "line", *WALLS] for chunk in chunks)  # つぶれた三角形を出さない
    assert not list(mesh_triangles(chunks, "grass"))
    assert sum(chunk.triangle_count for chunk in chunks) == MESH_SEGMENTS * (MESH_TRIANGLES_PER_SEGMENT - 4) + MESH_BAR_TRIANGLES


def assert_no_flat_triangle(chunks) -> None:
    """どの三角形も、つぶれていない（面積が、0より大きい）。地面の部品は、上を向く。"""
    from cp_core.mesh import face_normal

    for far in (False, True):
        for name in track.MESH_PARTS:
            for vertices, triangle in mesh_triangles(chunks, name, far):
                nx, ny, nz = face_normal(vertices, triangle)
                assert math.sqrt(nx * nx + ny * ny + nz * nz) > 0.01 and (name in WALLS or ny > 0.01), (name, far, triangle)


def test_track_mesh_where_the_grass_ends_has_no_flat_triangle():
    # 芝が、右の側の、直線の途中（s = 60〜140）だけにあるコース。帯の始まりと終わりの断面では、帯の幅が0になる。
    run = {"side": "R", "from_s_m": 60.0, "to_s_m": 140.0, "kerb_m": 0.0, "grass_m": 8.0, "gravel_m": 0.0}
    chunks = Track(changed(grass_m=0.0, sides=[run])).mesh_chunks()
    assert_no_flat_triangle(chunks)
    grass = [triangle for _, triangle in mesh_triangles(chunks, "grass")]
    assert len(grass) % 2 == 0 and 2 * 80 // 4 <= len(grass) <= 2 * (80 // 4 + 3)  # 約80 mぶん。両端は、三角形1つずつ
    assert sum(1 for vertices, triangle in mesh_triangles(chunks, "grass") if len({round(vertices[index][2], 6) for index in triangle}) == 1) == 0


def test_track_mesh_of_the_real_course_follows_the_width_the_walls_and_the_height():
    # 幅と壁と路肩と高さが、場所で変わるコース。2つの版の、どの頂点も、車が走る面（照会の高さ）の上にある。壁の上の端は、下の端＋壁の高さ。
    # 法面と、浮かせた帯（スタート線、継ぎ目）は、下の別のテストで見る。
    course, chunks = akane(), akane_mesh()
    assert_no_flat_triangle(chunks)
    counts = {name: len(list(mesh_triangles(chunks, name))) for name in track.MESH_PARTS}
    assert len(chunks) == 30 and [counts[name] for name in ("road", "line", "grass", "slope")] == [450 * 8, 450 * 4, 450 * 4, 450 * 4]
    assert counts["wall"] + counts["wall_dark"] == 450 * 4 and counts["seam"] == 2 * 72 and counts["mark"] == 2 * 4 * 225
    assert counts["start_line"] == 2 and 700 < counts["kerb_red"] + counts["kerb_white"] < 1100 and 600 < counts["gravel"] < 900
    heights = []
    for chunk in chunks:
        hint = None
        for part in (part for parts in versions(chunk) for part in parts):
            for index, (x, height, z) in enumerate(part.vertices):
                if part.name == "slope":
                    continue
                found = course.query(x, z, hint)
                hint = found.index
                side = found.wall_left if found.lateral > 0.0 else found.wall_right
                if part.name in WALLS:  # 断面ごとに（右の下, 右の上, 左の下, 左の上）
                    assert abs(found.lateral) == pytest.approx(side, abs=0.05)
                    assert height - (index % 2) * MESH_WALL_HEIGHT_M == pytest.approx(found.height, abs=1e-6), (chunk.s_start, part.name)
                    heights.append(height)
                    continue
                inside = {"road": found.half_left, "line": found.half_left, "start_line": found.half_left, "seam": found.half_left - MESH_LINE_M, "mark": found.half_left - MESH_LINE_M}.get(part.name, side)
                assert abs(found.lateral) <= inside + 0.05
                if part.name not in ("seam", "mark", "start_line"):
                    assert height == pytest.approx(found.height, abs=1e-6), (chunk.s_start, part.name)
    assert max(heights) > 6.0 and min(heights) < -0.25  # 平らでない（バックの直線の壁の上の端と、T9の右の壁の下の端）


def test_track_mesh_ground_plate_lies_below_every_road_and_the_slopes_reach_just_under_it():
    # 遠い地面の板。どの版の、どの頂点（法面の下端を除く）よりも、下。いちばん低い所からの差が、ground_drop_m。平らなコースでは −0.05 m。
    for course, chunks, ground_y in ((loop(), loop_mesh(), -0.05), (akane(), akane_mesh(), -0.3445)):
        assert course.mesh_ground_y() == pytest.approx(ground_y, abs=1e-4)
        parts = [part for chunk in chunks for parts in versions(chunk) for part in parts]
        lowest = min(height for part in parts if part.name != "slope" for _, height, _ in part.vertices)
        assert lowest - course.mesh_ground_y() == pytest.approx(MESH_GROUND_DROP_M, abs=1e-9)
        for part in parts:
            if part.name == "slope":  # 断面ごとに（右の下端, 右の壁の下, 左の壁の下, 左の下端）
                assert {round(part.vertices[index][1], 9) for index in range(len(part.vertices)) if index % 4 in (0, 3)} == {round(course.mesh_ground_y() - MESH_SINK_M, 9)}
    assert loop().mesh_ground_y() == -MESH_GROUND_DROP_M


@pytest.mark.parametrize("track_id", sorted(game_data().ids("tracks")))
def test_track_mesh_slopes_run_from_the_walls_outwards_down_to_the_ground(track_id):
    # 法面。壁の下の端から、外側へ、高さ1に横1.5で下る。長さは、壁の下の端の高さで変わる（平らなコースでは、約0.1 m）。上と、外を向く。
    from cp_core.mesh import face_normal

    course = track.build_track(game_data().entry("tracks", track_id))
    chunks, lengths = course.mesh_chunks(), []
    for chunk in chunks:
        for parts in versions(chunk):
            slope = next(part for part in parts if part.name == "slope")
            walls = {vertex for part in parts if part.name in WALLS for vertex in part.vertices}
            for start in range(0, len(slope.vertices), 4):
                right_foot, right_top, left_top, left_foot = slope.vertices[start:start + 4]
                assert right_top in walls and left_top in walls  # 壁の下の端と、同じ点
                road = (left_top[0] - right_top[0], left_top[2] - right_top[2])  # 右の壁から、左の壁への向き
                for foot, top, sign in ((right_foot, right_top, -1.0), (left_foot, left_top, 1.0)):
                    out = (foot[0] - top[0], foot[2] - top[2])
                    lengths.append(math.hypot(*out))
                    assert lengths[-1] == pytest.approx((top[1] - foot[1]) * MESH_SLOPE_RATIO, abs=1e-9)
                    assert sign * (out[0] * road[0] + out[1] * road[1]) > 0.0  # 道の外の側へ
            for triangle in slope.triangles:
                nx, ny, nz = face_normal(slope.vertices, triangle)
                assert ny > 0.1, (chunk.s_start, triangle)  # 上を向く。曲がりの内側でも、裏返らない
    if track_id == "test_loop":
        assert lengths == pytest.approx([(MESH_GROUND_DROP_M + MESH_SINK_M) * MESH_SLOPE_RATIO] * len(lengths), abs=1e-9)
    if track_id == "akane_short":
        assert max(lengths) > 8.0 and min(lengths) < 0.2


def test_track_mesh_slopes_never_cover_another_road():
    # 道の壁どうしが近い所（T6の出口とT8の入口、ヘアピンの内側）で、法面が、別の道の壁の内（舗装と路肩）へ入る所では、相手の路面より、下にあること。
    inside, closest = 0, 1e9
    for chunk in akane_mesh():
        span = chunk.s_end - chunk.s_start
        for parts in versions(chunk):
            slope = next(part for part in parts if part.name == "slope")
            for triangle in slope.triangles:
                corners = [slope.vertices[index] for index in triangle]
                middles = [tuple(0.5 * (p + q) for p, q in zip(corners[k], corners[k - 1])) for k in range(3)]
                for x, y, z in (*corners, *middles, tuple(sum(values) / 3.0 for values in zip(*corners))):
                    found = akane().query(x, z)  # 前回の区間なし。いちばん近い道の上の答え
                    wall = found.wall_left if found.lateral > 0.0 else found.wall_right
                    own = lap_from(akane(), found.s, chunk.s_start - 10.0) < span + 20.0  # 自分の道（曲がりの外側では、壁の弦の分だけ、内に入る）
                    if abs(found.lateral) < wall and not own:
                        inside += 1
                        closest = min(closest, found.height - y)
    assert inside > 0 and closest > 1.0  # 入る所はある。どこでも、1 m より深く、相手の路面の下


def test_track_mesh_far_version_uses_every_other_cross_section_except_in_the_hairpins():
    # 遠い版の断面は、近い版の断面の一部：コースの頭から数えて、2つごと（約8 m）と、塊の両端。8 mで12度を超えて曲がるヘアピンだけ、全部。
    course, chunks = akane(), akane_mesh()
    spacing = course.length / 450
    number = {}  # 左の壁の下の端の点 → 断面の番号
    for chunk in chunks:
        first = round(chunk.s_start / spacing)
        wall = next(part for part in chunk.parts if part.name == "wall")
        for k in range(len(wall.vertices) // 4):
            number.setdefault(wall.vertices[4 * k + 2], (first + k) % 450)
    dense = set()  # 間の断面（奇数番で、塊の端でない）を入れた所
    for chunk in chunks:
        first, last = round(chunk.s_start / spacing), round(chunk.s_end / spacing)
        wall = next(part for part in chunk.far_parts if part.name == "wall")
        picked = [number[wall.vertices[4 * k + 2]] for k in range(len(wall.vertices) // 4)]
        want = {k % 450 for k in range(first, last + 1) if k % 2 == 0 or k in (first, last)}
        assert want <= set(picked) and picked[0] == first and picked[-1] == last % 450
        dense |= set(picked) - want
        for a, b in zip(picked, picked[1:]):
            turned = abs((course.pose_at(b * spacing)[2] - course.pose_at(a * spacing)[2] + math.pi) % (2.0 * math.pi) - math.pi)
            assert (b - a) % 450 == 1 or math.degrees(turned) <= MESH_FAR_TURN_DEG + 1e-6, (a, b)
    hairpins = [corner_span("T4"), corner_span("T7")]
    assert len(dense) > 8 and all(any(start - 8.0 <= k * spacing <= end + 8.0 for start, end in hairpins) for k in dense)
    # 三角形は、近い版の半分より少ない。
    assert sum(chunk.far_triangle_count for chunk in chunks) < 0.5 * sum(chunk.triangle_count for chunk in chunks)


def test_track_mesh_both_versions_share_the_outline_at_the_ends_of_every_chunk():
    # 塊の両端の外形（舗装の端、縁石の端、芝の端、壁の下と上、法面の下）は、近い版、遠い版、隣の塊で、同じ点（値が等しい）。境に、すき間が開かない。
    for chunks in (akane_mesh(), loop_mesh()):
        def outline(parts, end: bool) -> list:
            """断面1つの、外形の点。end は、終わりの断面か（頭の断面でなければ）。"""
            found = []
            for name, picks in (("line", (0, 3)), ("grass", (0, 1, 2, 3)), ("wall", (0, 1, 2, 3)), ("slope", (0, 1, 2, 3)), ("kerb_red", (0, 1, 2, 3))):
                row = next((part.vertices[-4:] if end else part.vertices[:4] for part in parts if part.name == name), None)
                found.append((name, None if row is None else [row[index] for index in picks]))
            return found

        for index, chunk in enumerate(chunks):
            after = chunks[(index + 1) % len(chunks)]
            for end in (False, True):
                near, far = outline(chunk.parts, end), outline(chunk.far_parts, end)
                assert [pair for pair in near if pair[0] != "kerb_red"] == [pair for pair in far if pair[0] != "kerb_red"]
                assert dict(near)["kerb_red"] == dict(far)["kerb_red"] or None in (dict(near)["kerb_red"], dict(far)["kerb_red"])
            for parts, other in ((chunk.parts, after.far_parts), (chunk.far_parts, after.parts), (chunk.far_parts, after.far_parts)):
                last, first = dict(outline(parts, True)), dict(outline(other, False))
                assert all(last[name] == first[name] for name in ("line", "grass", "wall", "slope"))


def test_track_mesh_far_version_has_wide_lines_red_kerbs_and_no_seams_or_marks():
    course, chunks = akane(), akane_mesh()
    names = {part.name for chunk in chunks for part in chunk.far_parts}
    assert names == set(track.MESH_PARTS) - {"kerb_white", "seam", "mark"}
    for chunk in chunks:
        by_name = {part.name: part for part in chunk.far_parts}
        lines, road = by_name["line"].vertices, by_name["road"].vertices
        assert len(road) == len(lines) // 2  # 路面は、横に割らない（断面ごとに、両端の2点だけ）
        for start in range(0, len(lines), 4):
            row = lines[start:start + 4]
            assert math.dist(row[0], row[1]) == pytest.approx(MESH_FAR_LINE_M, abs=1e-3) and math.dist(row[2], row[3]) == pytest.approx(MESH_FAR_LINE_M, abs=1e-3)
            assert (row[1], row[2]) == road[start // 2:start // 2 + 2]  # 路面は、白線の内側
        # スタート線は、2つの版で、同じ部品。縁石は、近い版で縁石のある塊にだけある。
        assert by_name.get("start_line") == next((part for part in chunk.parts if part.name == "start_line"), None)
        assert ("kerb_red" in by_name) == any(part.name.startswith("kerb") for part in chunk.parts)
    assert sum(1 for chunk in chunks for part in chunk.far_parts if part.name == "start_line") == 1 and course.line_s == 0.0


def test_track_mesh_walls_have_the_same_colour_in_both_versions_at_the_same_distance():
    # 版が替わる瞬間に、壁の縞が動かないこと。遠い版の壁の三角形の、どの近い版の断面の間でも、色（部品の名）が、近い版と同じ。1周。
    for course, chunks, count in ((akane(), akane_mesh(), 450), (loop(), loop_mesh(), MESH_SEGMENTS)):
        spacing, checked = course.length / count, 0

        def colours(chunk, far: bool) -> dict:
            """塊の、断面の間（番号）→ 壁の部品の名。"""
            found = {}
            for name in WALLS:
                for vertices, triangle in mesh_triangles([chunk], name, far):
                    first = round(chunk.s_start / spacing)
                    ends = [round(lap_from(course, course.query(vertices[index][0], vertices[index][2]).s, chunk.s_start - 1.0) / spacing - 1.0 / spacing) for index in triangle]
                    for k in range(min(ends), max(ends)):
                        assert found.setdefault(first + k, name) == name
            return found

        for chunk in chunks:
            near, far = colours(chunk, False), colours(chunk, True)
            assert near == far and len(near) == round((chunk.s_end - chunk.s_start) / spacing), chunk.s_start
            checked += len(near)
        assert checked == count


def lap_from(course: Track, s: float, start: float) -> float:
    """コースに沿った距離 start から、s まで、コースの向きに進む距離（m。1周で折り返す）。"""
    return (s - start) % course.length


def surface_height(triangles: list, x: float, z: float):
    """三角形（頂点3つの組）の並びの、(x, z) の真上から見た面の高さ。重なる面は、いちばん高いもの。どれにも入らなければ None。"""
    found = None
    for (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) in triangles:
        area = (z1 - z2) * (x0 - x2) + (x2 - x1) * (z0 - z2)
        a = ((z1 - z2) * (x - x2) + (x2 - x1) * (z - z2)) / area
        b = ((z2 - z0) * (x - x2) + (x0 - x2) * (z - z2)) / area
        if min(a, b, 1.0 - a - b) >= -1e-9:
            height = a * y0 + b * y1 + (1.0 - a - b) * y2
            found = height if found is None else max(found, height)
    return found


def test_track_mesh_bars_float_over_the_drawn_road_everywhere():
    # 継ぎ目とスタート線は、照会の高さでなく、描いている路面の三角形の面から、浮いていること。バンクが約6 mで3度変わるT4の入口（s = 587.5 の継ぎ目）で、
    # 照会の高さから浮かせると、片側が沈む。帯の四角形の、縦横の途中の点を、下の三角形（前後の塊も）の面と比べる。スタート線は、遠い版の面とも比べる。
    # 路面の印は、T4とT7の、入口と出口（バンクが急に変わる所）も、1本ずつ見る。アカネ・ショートの印は、どれも、断面と断面の間（約4 m）に収まる
    # （ラインが s = 0 で、印の間隔が、断面の間隔のちょうど2倍。長さ2.4 m の真ん中が、断面の間の真ん中に来る）。断面をまたぐ印があるのは、平らな
    # 仮の周回路だけなので、バンクや勾配が折れる所をまたぐ印は、まだ見ていない。断面か印の間隔、ラインの位置を変えたら、ここで初めて見ることになる。
    lifts = {"start_line": track.MESH_START_LINE_LIFT_M, "seam": track.MESH_SEAM_LIFT_M, "mark": track.MESH_SEAM_LIFT_M}
    assert lifts == {"start_line": 0.02, "seam": 0.01, "mark": 0.01}
    for course, chunks, highest in ((akane(), akane_mesh(), 0.05), (loop(), loop_mesh(), 0.0201)):
        gaps, marks = [], {}  # 面からの高さ。marks は、印だけ（印の真ん中の、コースに沿った距離（m の整数）→ 高さの並び）
        for index, chunk in enumerate(chunks):
            around = (chunks[index - 1], chunk, chunks[(index + 1) % len(chunks)])
            for parts, far in zip(versions(chunk), (False, True)):
                bed = [tuple(vertices[k] for k in triangle) for name in ("road", "line") for vertices, triangle in mesh_triangles(around, name, far)]
                for part in parts:
                    for start in range(0, len(part.vertices) if part.name in lifts else 0, 4):  # 四角形ごとに（手前の右, 手前の左, 先の右, 先の左）
                        near_right, near_left, far_right, far_left = part.vertices[start:start + 4]
                        for u in (0.02, 0.15, 0.3, 0.5, 0.65, 0.8, 0.98):
                            for v in (0.0, 0.5, 1.0):
                                point = [
                                    (1.0 - v) * (nr + u * (nl - nr)) + v * (fr + u * (fl - fr)) for nr, nl, fr, fl in zip(near_right, near_left, far_right, far_left)
                                ]
                                under = surface_height(bed, point[0], point[2])
                                if under is not None:  # ヘアピンの外側では、帯の端が、弦で結んだ舗装の端から、少し出る
                                    if part.name == "mark":
                                        middle = [0.25 * sum(corner[axis] for corner in (near_right, near_left, far_right, far_left)) for axis in (0, 2)]
                                        marks.setdefault(round(course.query(*middle).s), []).append(point[1] - under)
                                    else:
                                        gaps.append(point[1] - under)
        assert len(gaps) > 500 and 0.002 < min(gaps) and max(gaps) < highest, (min(gaps), max(gaps))
        # 印は、継ぎ目より少し高く浮く所がある（いちばん高いのは、T7の入口の、約5 cm）。浮かせる高さには、断面の間のねじれの分を足す。印は、
        # どの断面の間にも1列ずつあるので（内側と外側が、交互）、ねじれのいちばん大きい所にも載る（継ぎ目は、約25 mごと）。
        heights = [height for found in marks.values() for height in found]
        assert len(marks) == 2 * round(course.length / MESH_MARK_GAP_M) and 0.002 < min(heights) and max(heights) < 1.2 * highest, (min(heights), max(heights))
        for name in ("T4", "T7") if course is akane() else ():
            for edge in corner_span(name):
                near_edge = [min(found) for s, found in marks.items() if abs(s - edge) < 16.0]
                assert len(near_edge) == 8 and min(near_edge) > 0.002, (name, edge, near_edge)


def test_track_mesh_colours_the_ground_like_the_surface_the_car_feels():
    # 描いた色と、車が踏む路面の種類が、同じ所で変わる。どの三角形も、真ん中を照会して、その部品の名の路面であること。
    # 帯の幅が変わる所は、断面（4 mごと）の間を直線で結ぶので、境から0.1 mの内は、見ない（幅0.2 mの白線は、ここでは見ない）。
    course = akane()
    surfaces = {"road": SURFACE_ASPHALT, "kerb_red": SURFACE_KERB, "kerb_white": SURFACE_KERB, "grass": SURFACE_GRASS, "gravel": SURFACE_GRAVEL}
    chunks, seen = course.mesh_chunks(), {name: 0 for name in surfaces}
    for name, surface in surfaces.items():
        hint = None
        for vertices, triangle in mesh_triangles(chunks, name):
            x = sum(vertices[index][0] for index in triangle) / 3.0
            z = sum(vertices[index][2] for index in triangle) / 3.0
            found = course.query(x, z, hint)
            hint = found.index
            edges = (found.half_left, *course.side_at(found.s, "L" if found.lateral > 0.0 else "R"))
            if min(abs(abs(found.lateral) - edge) for edge in edges) < 0.1:
                continue
            assert found.surface == surface, (name, round(found.s, 1), round(found.lateral, 2))
            seen[name] += 1
    assert all(count > 100 for count in seen.values()), seen


@pytest.mark.parametrize("names, length_m, least", [(("kerb_red", "kerb_white"), MESH_KERB_STRIPE_M, 150), (WALLS, MESH_WALL_STRIPE_M, 225)])
def test_track_mesh_stripes_change_colour_by_the_distance_along_the_course(names, length_m, least):
    # 縁石と壁の色は、断面の番号でなく、コースに沿った距離で決まる：0 から1つの長さまでが1色目、次が2色目、…。左右で、そろう。
    def colours(chunks, course) -> dict:
        found = {}
        for name in names:
            for vertices, triangle in mesh_triangles(chunks, name):
                x = sum(vertices[index][0] for index in triangle) / 3.0
                z = sum(vertices[index][2] for index in triangle) / 3.0
                found.setdefault(int(course.query(x, z).s / length_m), set()).add(name)
        return found

    course = akane()
    found = colours(course.mesh_chunks(), course)
    assert len(found) >= least
    assert all(seen == {names[stripe % 2]} for stripe, seen in found.items())
    # 断面の間隔を半分にしても、同じ所が、同じ色。
    entry = akane_entry()
    entry["mesh"]["step_m"] = 2.0
    fine = Track(entry)
    assert {stripe: seen for stripe, seen in colours(fine.mesh_chunks(), fine).items() if stripe in found} == found


def test_track_mesh_patterns_are_long_enough_not_to_run_backwards():
    # 時速200 kmで、実描画1回（毎秒30回）に進む距離の4倍より、色の組が長いこと。短いと、流れが、逆向きや、止まって見える。
    step_m = 200.0 / 3.6 / 30.0
    for course in (akane(), loop()):
        assert min(2.0 * course.mesh_kerb_stripe, 2.0 * course.mesh_wall_stripe, course.mesh_seam_gap, course.mesh_mark_gap) >= 4.0 * step_m


def test_track_mesh_seams_cross_the_asphalt_evenly_and_keep_off_the_start_line():
    for course, count in ((akane(), 72), (loop(), MESH_SEAMS)):
        bars = list(mesh_triangles(course.mesh_chunks(), "seam"))
        assert len(bars) == 2 * count
        corners = sorted({vertices[index] for vertices, triangle in bars for index in triangle})
        found = [course.query(x, z) for x, _, z in corners]
        assert len(corners) == 4 * count  # 高さは、test_track_mesh_bars_float_over_the_drawn_road_everywhere が見る
        # 白線の内側いっぱい（白線は、隠さない）。
        assert all(abs(query.lateral) == pytest.approx(query.half_left - MESH_LINE_M, abs=1e-3) for query in found)
        # ラインから半分ずらして、等しい間隔に並ぶ（スタート線と、重ならない）。
        gap = course.length / count
        assert gap == pytest.approx(MESH_SEAM_GAP_M, abs=0.5)
        for query in found:
            along = (query.s - course.line_s) % course.length
            assert min(abs(along % gap - 0.5 * gap - side * 0.5 * MESH_SEAM_M) for side in (-1.0, 1.0)) < 1e-3
            assert min(along, course.length - along) > 0.5 * MESH_START_LINE_M + 5.0


def test_track_mesh_marks_lie_along_the_road_in_two_rows_on_each_side():
    # 路面の印（近い版だけの、走っている向きに長い、短い帯）。1周を等しく割った間隔の頭（ラインから、間隔の4分の1だけ先）では、真ん中の横のずれが、
    # 舗装の半分の ±0.17、間隔の半分（約4 m）先では ±0.55。左右1本ずつ。長さ2.4 m、幅0.16 m。白線の内側。
    from cp_core.mesh import face_normal

    for course, chunks, count in ((akane(), akane_mesh(), 225), (loop(), loop_mesh(), MESH_MARK_GAPS)):
        gap = course.length / count
        assert gap == pytest.approx(MESH_MARK_GAP_M, abs=0.05)
        places = {}  # (間隔の番号, 頭の列か（0）、ずらした列か（1）) → 帯の真ん中の、横のずれ ÷ 舗装の半分 の並び
        for chunk in chunks:
            assert not any(part.name == "mark" for part in chunk.far_parts)
            for part in (part for part in chunk.parts if part.name == "mark"):
                assert len(part.vertices) % 4 == 0 and all(face_normal(part.vertices, triangle)[1] > 0.01 for triangle in part.triangles)
                for start in range(0, len(part.vertices), 4):  # 四角形ごとに（手前の右, 手前の左, 先の右, 先の左）
                    found = [course.query(x, z) for x, _, z in part.vertices[start:start + 4]]
                    along = [(query.s - course.line_s) % course.length for query in found]
                    middle = 0.25 * sum(along)
                    row = round((middle / gap - 0.25) * 2.0)
                    assert middle == pytest.approx((0.25 + 0.5 * row) * gap, abs=0.02)
                    assert [value - middle for value in along] == pytest.approx([-0.5 * MESH_MARK_M] * 2 + [0.5 * MESH_MARK_M] * 2, abs=0.05)
                    assert found[1].lateral - found[0].lateral == pytest.approx(MESH_MARK_WIDTH_M, abs=0.005) == found[3].lateral - found[2].lateral
                    assert all(abs(query.lateral) < query.half_left - MESH_LINE_M and query.surface == SURFACE_ASPHALT for query in found)
                    places.setdefault((row // 2, row % 2), []).append(0.25 * sum(query.lateral / query.half_left for query in found))
        assert len(places) == 2 * count
        for (_, shifted), sides in places.items():
            share = MESH_MARK_SIDES[shifted]
            assert sorted(sides) == pytest.approx([-share, share], abs=0.002)


def test_track_mesh_start_line_lies_on_the_line_across_the_asphalt():
    from cp_core.mesh import face_normal

    for course in (akane(), loop()):
        lines = list(mesh_triangles(course.mesh_chunks(), "start_line"))
        assert len(lines) == 2
        vertices = lines[0][0]
        assert len(vertices) == 4 and track.MESH_START_LINE_LIFT_M == 0.02
        found = [course.query(x, z) for x, _, z in vertices]
        assert [height for _, height, _ in vertices] == pytest.approx([query.height + 0.02 for query in found], abs=1e-3)  # 路面から 0.02 m 浮く
        assert [round(abs(query.lateral), 3) for query in found] == [round(query.half_left, 3) for query in found]  # 舗装の幅いっぱい
        # ラインの前後に、半分ずつ（アカネ・ショートのラインは、表の頭の上。1周の継ぎ目をまたぐ）。
        gaps = sorted((query.s - course.line_s + 0.5 * course.length) % course.length - 0.5 * course.length for query in found)
        assert gaps == pytest.approx([-0.5 * MESH_START_LINE_M] * 2 + [0.5 * MESH_START_LINE_M] * 2, abs=1e-6)
        assert all(face_normal(*line)[1] > 0.01 for line in lines)
        # 線のある塊は、ラインを含む塊。塊の円は、はみ出した分も包む。
        holder = next(chunk for chunk in course.mesh_chunks() if chunk.parts[-1].name == "start_line")
        assert holder.s_start <= course.line_s < holder.s_end
        assert all(math.hypot(x - holder.center[0], z - holder.center[1]) <= holder.radius + 1e-9 for x, _, z in vertices)


def test_track_height_outside_the_walls_is_the_drawn_slope_or_the_ground_plate():
    # 景観物の足元の高さは、描いた法面の面と同じ。法面の下端より先は、遠い地面の板の高さ。向かいの道が近い側は、見ない（その道の法面が、重なる。
    # 足元の高さは、自分の道だけから決める）。
    course = akane()
    ground_y = course.mesh_ground_y()
    slopes = [tuple(vertices[index] for index in triangle) for vertices, triangle in mesh_triangles(akane_mesh(), "slope")]
    on_slope = on_ground = 0
    for s in range(0, 1800, 40):
        for side in (1.0, -1.0):
            wall = course.side_at(float(s), "L" if side > 0.0 else "R")[2]
            if any(course.road_at(*course.pose_at(float(s), side * (wall + 3.0 * step))[:2]) is not None for step in range(1, 14)):
                continue
            for beyond in (0.3, 1.5, 4.0, 12.0):
                lateral = side * (wall + beyond)
                got = course.outside_height(float(s), lateral, ground_y)
                x, z, _ = course.pose_at(float(s), lateral)
                near = [triangle for triangle in slopes if math.hypot(triangle[0][0] - x, triangle[0][2] - z) < 25.0]
                drawn = surface_height(near, x, z)
                if drawn is not None and drawn > ground_y + 0.1:
                    # 断面の間は弦で結ぶので、曲がりの外では、壁の位置が約0.25 m 違う（高さでは、その1.5分の1まで）。
                    assert got == pytest.approx(drawn, abs=0.2), (s, lateral)
                    on_slope += 1
                elif drawn is None:
                    assert got == pytest.approx(ground_y, abs=0.2), (s, lateral)
                    on_ground += 1
    assert on_slope > 100 and on_ground > 50
    # 壁の内を渡しても、壁の下端の高さ（路面より下へは、行かない）。
    assert course.outside_height(400.0, 3.0, ground_y) == pytest.approx(course.height_at(400.0, course.side_at(400.0, "L")[2]))


def test_track_road_at_finds_every_road_whose_walls_hold_the_point():
    course = akane()
    for s in range(0, 1800, 30):
        left, right = course.side_at(float(s), "L")[2], course.side_at(float(s), "R")[2]
        for lateral in (0.0, left - 0.5, 0.5 - right):
            found = course.road_at(*course.pose_at(float(s), lateral)[:2])
            assert found is not None and min(abs(found - s), course.length - abs(found - s)) < 8.0, (s, lateral)
        for lateral in (left + 0.6, -right - 0.6):
            assert course.road_at(*course.pose_at(float(s), lateral)[:2]) is None, (s, lateral)
    # T4の手前の右は、向かいの道（T5の先）の路肩。自分の道の壁の外でも、道の上。
    x, z, _ = course.pose_at(560.0, -19.25)
    assert course.side_at(560.0, "R")[2] < 19.0 and course.road_at(x, z) == pytest.approx(678.0, abs=4.0)
    # いちばん近い道の壁の外でも、向かいの道の、広い路肩の内なら、道の上（照会は、近い方の道だけを答える）。
    entry = akane_entry()
    entry["sides"].append({"side": "R", "from_s_m": 600.0, "to_s_m": 760.0, "kerb_m": 0.0, "grass_m": 20.0, "gravel_m": 0.0})
    wide = Track(entry)
    x, z, _ = wide.pose_at(560.0, -12.0)
    near = wide.query(x, z)
    assert near.s == pytest.approx(560.0, abs=0.1) and near.to_wall_right < -2.0
    assert course.road_at(x, z) is None and wide.road_at(x, z) == pytest.approx(678.0, abs=6.0)


def road_at_one_by_one(course: Track, x: float, z: float):
    """road_at() の素朴な書き方。表の点を飛ばさずに、頭から1点ずつ、全部見る。"""
    for index in range(course.n):
        dx, dz = x - course._x[index], z - course._z[index]
        tx, tz = course._tx[index], course._tz[index]
        if abs(dx * tx + dz * tz) <= track.ROAD_AT_REACH * course.ds and -course._wall_r[index] < dz * tx - dx * tz < course._wall_l[index]:
            return index * course.ds
    return None


@pytest.mark.parametrize("course", [loop, akane])
def test_track_road_at_skips_far_points_without_changing_the_answer(course):
    course = course()
    places = []
    # 1周ぶん。頭と終わりのまたぎ（s が、全長のすぐ手前と、すぐ先）も入れる。横は、中心、左右の壁のすぐ内とすぐ外、壁から数 m 外。
    around = [course.length * step / 48.0 for step in range(48)] + [course.length - 1.5, course.length - 0.01, 0.01, 1.5]
    for s in around:
        left, right = course.side_at(s, "L")[2], course.side_at(s, "R")[2]
        places += [course.pose_at(s, lateral)[:2] for lateral in (0.0, left - 0.01, left + 0.01, 0.01 - right, -right - 0.01, left + 5.0, -right - 5.0)]
    # コースの囲いの中と、その外の、離れた点（いちばん遠いのは、約300 m外）。
    low_x, high_x, low_z, high_z = min(course._x) - 300.0, max(course._x) + 300.0, min(course._z) - 300.0, max(course._z) + 300.0
    places += [(low_x + (high_x - low_x) * i / 11.0, low_z + (high_z - low_z) * k / 11.0) for i in range(12) for k in range(12)]
    want = [road_at_one_by_one(course, x, z) for x, z in places]
    assert [course.road_at(x, z) for x, z in places] == want
    # 道の上の点も、壁の外の点も、十分にある（どちらかだけの照らしになっていない）。
    inside = sum(found is not None for found in want)
    assert len(places) == 508 and inside >= 156 and len(places) - inside >= 156


def test_track_mesh_of_a_clockwise_loop_faces_the_same_way():
    # 右回りのコースでも、路面は上、壁はコースの側を向く（回る向きで、面が裏返らない）。
    from cp_core.mesh import face_normal

    course = Track(changed(control_points=circle(100.0)[::-1]))
    assert course.turning < 0.0
    chunks = course.mesh_chunks()
    assert all(face_normal(vertices, triangle)[1] > 0.01 for vertices, triangle in mesh_triangles(chunks, "road"))
    for vertices, triangle in (found for name in WALLS for found in mesh_triangles(chunks, name)):
        nx, _, nz = face_normal(vertices, triangle)
        middle_x = sum(vertices[index][0] for index in triangle) / 3.0
        middle_z = sum(vertices[index][2] for index in triangle) / 3.0
        # 円の中心（原点）から見て、外の壁は内を、内の壁は外を向く＝半径100 mの中心線の側。
        outwards = middle_x * nx + middle_z * nz
        assert (outwards < 0.0) == (math.hypot(middle_x, middle_z) > 100.0)


# --- アカネ・ショート（高さ、幅、バンク、路肩が、場所で変わるコース） ---
@functools.cache
def prototype():
    """設計時の試作（spikes/track/）の、アカネ・ショートの (JSONの中身, 表)。試作は、出荷物の外。読むだけで、直さない。"""
    spec = importlib.util.spec_from_file_location("spike_track", ROOT / "spikes" / "track" / "track.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = ROOT / "spikes" / "track" / "akane_short.json"
    return json.loads(path.read_text(encoding="utf-8")), module.load_track(str(path))


def corner_span(name: str) -> tuple:
    row = next(row for row in akane_entry()["corners"] if row["name"] == name)
    return row["from_s_m"], row["to_s_m"]


def test_track_akane_short_has_the_designed_size():
    course = akane()
    assert course.track_id == "akane_short" and course.length == pytest.approx(1800.0, abs=0.5) and course.n == 900
    assert course.turning == pytest.approx(-2.0 * math.pi, abs=1e-9)  # 右回り
    curvatures = [course.sample(index)[3] for index in range(course.n)]
    tightest = max(range(course.n), key=lambda index: abs(curvatures[index]))
    assert 1.0 / abs(curvatures[tightest]) == pytest.approx(14.97, abs=0.1)
    start, end = corner_span("T7")
    assert start < tightest * course.ds < end and curvatures[tightest] > 0.0  # いちばんきついのは、左のヘアピン
    heights = [course.height_at(index * course.ds) for index in range(course.n)]
    assert (min(heights), max(heights)) == pytest.approx((0.05, 5.30), abs=0.01)
    grades = [course.query(*course.pose_at(index * course.ds)[:2], index).grade for index in range(course.n)]
    assert 0.013 < max(abs(grade) for grade in grades) <= 0.014
    assert {round(2.0 * course.sample(index)[4], 3) for index in range(course.n)} >= {10.5, 12.0}
    assert all(10.5 - 1e-9 <= 2.0 * course.sample(index)[4] <= 12.0 + 1e-9 for index in range(course.n))
    # コーナーは9つ。範囲の真ん中の向きと、半径（部品の並びの寸法）。
    radius = {"T1": -68.0, "T2": 50.0, "T3": -80.0, "T4": -16.0, "T5": 110.0, "T6": -50.0, "T7": 15.0, "T8": -58.0, "T9": -72.0}
    assert [row["name"] for row in akane_entry()["corners"]] == list(radius)
    for name, want in radius.items():
        start, end = corner_span(name)
        assert 1.0 / curvatures[round(0.5 * (start + end) / course.ds)] == pytest.approx(want, rel=0.02), name
        assert 1.0 - max(abs(value) for value in curvatures[int(start / course.ds):int(end / course.ds)]) * abs(want) == pytest.approx(0.0, abs=0.01), name


def test_track_akane_short_control_points_and_run_off_edges_are_the_ones_of_the_prototype():
    raw, old = prototype()
    entry, course = akane_entry(), akane()
    names = {"x_m": "x", "z_m": "z", "y_m": "y", "width_m": "width", "bank_deg": "bank_deg"}
    assert len(entry["control_points"]) == len(raw["control_points"]) == 135
    for point, before in zip(entry["control_points"], raw["control_points"]):
        assert [point[key] for key in names] == pytest.approx([before[key] for key in names.values()], abs=0.0011)
    assert [(row["name"], row["from_s_m"], row["to_s_m"]) for row in entry["corners"]] == [(row["name"], row["s0"], row["s1"]) for row in raw["corners"]]
    assert entry["checkpoints_s_m"] == raw["checkpoints"] and len(entry["sides"]) == len(raw["sides"]) == 28
    # 路肩は、試作の28件の、欠けた鍵を埋めたもの。表の点ごとの、縁石の端、芝の端、壁の位置が、同じ。違うのは、外側のグラベルを、隣のコーナーの
    # 低い側へ伸ばさないように切った3か所だけ（段1 区切り2。そこに止まった後輪駆動の車が、抜け出せなかった）。
    # 壁は、寄り方の上限（wall_slope_max）を掛ける前の位置で比べる（試作には、上限が無い。掛けた後は、下の寄り方のテスト）。
    cut = {"R": ((291.0, 303.0), (637.0, 665.0)), "L": ((419.0, 447.0),)}
    assert old.n == course.n and old.length == pytest.approx(course.length, abs=1e-3)
    free = free_walls()
    for index in range(course.n):
        s = index * course.ds
        for side in track.SIDES:
            assert course.side_at(s, side)[:2] == free.side_at(s, side)[:2]  # 上限は、縁石の端と芝の端を、変えない
            if not any(start <= s <= end for start, end in cut[side]):
                assert free.side_at(s, side) == pytest.approx([column[index] for column in old._band[side]], abs=1e-3), (s, side)
        assert course.sample(index)[:5] == pytest.approx((old._x[index], old._z[index], old._h[index], old._k[index], old._half[index]), abs=1e-3)
        assert course.height_at(s, 4.0) == pytest.approx(old._y[index] + 4.0 * old._bank[index], abs=1e-3)
    # 理想ラインも、試作と同じ計算で、同じ値になる。
    assert entry["ideal"]["offsets_m"] == pytest.approx(raw["ideal"]["d"], abs=2e-3) and entry["ideal"]["margin_m"] == raw["ideal"]["margin"]


@functools.cache
def free_walls() -> Track:
    """アカネ・ショートの表の、壁の寄り方の上限を、効かない大きさにしたもの（壁が、路肩の幅の指定のまま）。"""
    entry = akane_entry()
    entry["table"]["wall_slope_max"] = 1000.0
    return Track(entry)


def test_track_walls_move_no_faster_than_the_limit_and_only_ever_come_closer():
    course, free = akane(), free_walls()
    assert akane_entry()["table"]["wall_slope_max"] == loop_entry()["table"]["wall_slope_max"] == course.wall_slope_max == 0.2
    rise = 0.2 * course.ds
    narrowed = {}
    for side in track.SIDES:
        before = [free.side_at(index * free.ds, side)[2] for index in range(free.n)]
        after = [course.side_at(index * course.ds, side)[2] for index in range(course.n)]
        kerb = [course.side_at(index * course.ds, side)[0] for index in range(course.n)]
        assert max(abs(a - b) for a, b in zip(before, before[1:])) / course.ds > 0.6  # 上限を掛ける前は、急に寄る所がある
        assert max(abs(a - after[index - 1]) for index, a in enumerate(after)) <= rise + 1e-9  # 1周の継ぎ目も
        assert min(a - b for a, b in zip(after, kerb)) > 1.0  # 縁石の上まで、来ない
        # 狭めた後の壁は、「どの点からも、上限の寄り方で届く所」の、いちばん狭いもの（隣の点との差から、1点ずつ、数え直す。1周で折り返す）。
        # それより狭くも、広くもしない。
        reach = 60  # 狭まる量（約6 m）が、0になるまでの点の数より、十分に長い
        for index in range(course.n):
            want = min(before[(index + step) % course.n] + rise * abs(step) for step in range(-reach, reach + 1))
            assert after[index] == pytest.approx(want, abs=1e-6), (side, index)
        narrowed[side] = max((b - a, index * course.ds) for index, (a, b) in enumerate(zip(after, before)))
    # いちばん狭まるのは、左はT1の外側の終わり、右はT5とT7の外側の終わり（同じ幅のグラベルが、同じように切れる）。
    assert narrowed["L"] == pytest.approx((6.1, 306.0), abs=0.1) and narrowed["R"][0] == pytest.approx(4.1, abs=0.1)
    # 仮の周回路の壁は、どこでも同じ位置なので、1つも動かない。
    assert {loop().side_at(index * loop().ds, side)[2] for index in range(loop().n) for side in track.SIDES} == {WALL_M}


def test_track_wall_limit_carries_over_the_seam_of_the_lap():
    # 狭い所が、表の頭のすぐ先にある。頭の手前（表の末尾）の壁も、そこから、上限の寄り方で狭まる。広い所が1点だけでも、尖らない。
    assert track._limit_slope((2.0, 9.0, 9.0, 9.0, 9.0, 9.0), 1.0) == (2.0, 3.0, 4.0, 5.0, 4.0, 3.0)
    assert track._limit_slope((9.0, 9.0, 9.0, 9.0, 9.0, 2.0), 1.0) == (3.0, 4.0, 5.0, 4.0, 3.0, 2.0)
    assert track._limit_slope((3.0, 3.0, 8.0, 3.0), 0.5) == (3.0, 3.0, 3.5, 3.0)
    assert track._limit_slope((3.0, 3.1, 3.0), 0.5) == (3.0, 3.1, 3.0)  # 上限の内なら、変えない


def sideways_on_the_wall(car_id: str, course: Track, start_s: float) -> float:
    """T1の外側（左）の壁ぎわの s = start_s から、時速90 kmで、惰性で通した車が、壁に触れている間に、1 tickで横へ動く量の最大（m）。T1の終わりまで。"""
    sim = input_reference.make_sim(start=input_reference.tool_start(car_id, "akane_short"))
    sim.track = course
    sim.place_car(*course.pose_at(start_s, course.side_at(start_s, "L")[2] - 1.2), 90.0 / 3.6)
    most, touched = 0.0, False
    for _ in range(300):
        before = sim.lateral
        sim.step(NEUTRAL)
        if sim.s > 340.0:
            break
        if sim.on_wall:
            most, touched = max(most, abs(sim.lateral - before)), True
    assert touched, (car_id, start_s)  # 壁に触れない走りでは、何も見ていない
    return most


@pytest.mark.parametrize("car_id", ["kazane", "tsubame", "shirogane", "arashi"])
def test_track_wall_at_the_end_of_t1_does_not_carry_a_coasting_car_sideways(car_id):
    # 押し戻しは、横へ動かすだけなので、壁が急に寄ると、車が、減速しないまま横へ運ばれる（T1の外側の終わりは、10 mの間に7 m寄っていた）。
    starts = [250.0 + 6.0 * index for index in range(9)]
    assert max(sideways_on_the_wall(car_id, akane(), s) for s in starts) <= 0.1
    assert max(sideways_on_the_wall(car_id, free_walls(), s) for s in starts) > 0.3  # 上限を掛けない壁なら、線を超える（場面が、狙った所を通っている）


def test_track_akane_short_query_and_pose_are_the_inverse_of_each_other_everywhere():
    # コースの全部で、位置 → 照会 → 位置。壁から壁まで。前回の区間は、数区間ずれた番号（走っている間の、ふつうの形）。
    course, rand = akane(), random.Random(20261222)
    for _ in range(20000):
        s = rand.uniform(0.0, course.length)
        lateral = rand.uniform(-course.side_at(s, "R")[2], course.side_at(s, "L")[2])
        x, z, heading = course.pose_at(s, lateral)
        found = course.query(x, z, int(s / course.ds) + rand.randint(-6, 6))
        back_x, back_z, _ = course.pose_at(found.s, found.lateral)
        assert math.hypot(back_x - x, back_z - z) <= 0.01 and lap_gap(course, found.s, s) <= 0.01 and abs(found.lateral - lateral) <= 0.01, (s, lateral)
        assert found.requeried is False and math.cos(found.heading - heading) > 1.0 - 1e-6
        assert found.height == pytest.approx(course.height_at(s, lateral), abs=0.01)
        assert found.surface == course.surface_at(found.s, found.lateral)
    # 舗装の上なら、前回の区間が無くても、同じ道の上の答え。
    for _ in range(1000):
        s = rand.uniform(0.0, course.length)
        lateral = rand.uniform(-5.2, 5.2)
        assert lap_gap(course, course.query(*course.pose_at(s, lateral)[:2]).s, s) <= 0.01, (s, lateral)


def test_track_akane_short_query_stays_on_its_own_leg_at_the_hairpins():
    # ヘアピンの、入る道と出る道は、すぐ隣を走る。内側の壁の所の点を、それぞれの道の区間を前回の区間として引く。隣の道へ飛ばない。
    course = akane()
    for name, inside in (("T4", "R"), ("T7", "L")):
        start, end = corner_span(name)
        sign = 1.0 if inside == "L" else -1.0
        for back in (5.0, 15.0, 30.0, 45.0):
            before, after = start - back, end + back
            for s, other in ((before, after), (after, before)):
                x, z, _ = course.pose_at(s, sign * course.side_at(s, inside)[2])
                here = course.query(x, z, int(s / course.ds))
                assert here.requeried is False and here.s == pytest.approx(s, abs=0.05), (name, s)
                there = course.query(x, z, int(other / course.ds))
                assert there.requeried or lap_gap(course, there.s, other) <= track.QUERY_MAX_WALK * course.ds + 2.0, (name, s)


@pytest.mark.parametrize("where", ["left wall", "right wall", "zigzag"])
def test_track_akane_short_query_follows_the_walls_without_requerying(where):
    # 毎秒60 mで、壁に沿って1周する。前回の区間から歩いて届き、取り直さない。コースに沿った距離は、飛ばない。
    course, hint, previous = akane(), None, 0.0
    for index in range(int(course.length) + 5):
        s = index * 1.0
        left, right = course.side_at(s, "L")[2], -course.side_at(s, "R")[2]
        lateral = left if where == "left wall" else right if where == "right wall" else left if index // 4 % 2 else right
        found = course.query(*course.pose_at(s, lateral)[:2], hint)
        assert found.requeried is False and lap_gap(course, found.s, s) < 0.01 and found.lateral == pytest.approx(lateral, abs=0.01)
        assert index == 0 or lap_gap(course, found.s, previous) < 1.1
        hint, previous = found.index, found.s


def test_track_surfaces_run_from_the_asphalt_out_to_the_wall():
    # T1の外側（左）の、真ん中より先（壁を狭めていない所）。舗装 → 縁石1 m → 芝1.5 m → グラベル10 m → 壁。内側（右）は、縁石1 m → 芝3 m → 壁。
    course, at = akane(), 250.0
    half = course.query(*course.pose_at(at)[:2]).half_left
    assert half == pytest.approx(5.75, abs=0.1)
    assert course.side_at(at, "L") == pytest.approx((half + 1.0, half + 2.5, half + 12.5)) and course.side_at(at, "R") == pytest.approx((half + 1.0, half + 4.0, half + 4.0))

    def bands(sign: float) -> list:
        """中心線から外へ、5 cmずつ（境のちょうど上は、避ける）。(種類, 始まる所) の並び。照会の答えも、同じ。"""
        found = []
        for step in range(400):
            reach = step * 0.05 + 0.013
            name = course.surface_at(at, sign * reach)
            assert course.query(*course.pose_at(at, sign * reach)[:2], int(at / course.ds)).surface == name, sign * reach
            if not found or found[-1][0] != name:
                found.append((name, reach))
        return found

    left, right = bands(1.0), bands(-1.0)
    assert [name for name, _ in left] == ["asphalt", "kerb", "grass", "gravel"]  # 壁の外も、いちばん外の帯の種類
    assert [edge for _, edge in left] == pytest.approx([0.0, half, half + 1.0, half + 2.5], abs=0.051)
    assert [name for name, _ in right] == ["asphalt", "kerb", "grass"] and [edge for _, edge in right] == pytest.approx([0.0, half, half + 1.0], abs=0.051)
    # 1周で折り返す。グラベルの幅が0.05 m以下なら、芝。
    assert course.surface_at(at + course.length, 9.0) == course.surface_at(at - course.length, 9.0) == course.surface_at(at, 9.0) == "gravel"
    # 壁を狭めて、芝の端より内に来た所は、壁まで芝（グラベルと読まない）。
    kerb, grass, wall = course.side_at(98.0, "R")
    assert wall < grass - 0.4 and course.surface_at(98.0, -(wall - 0.01)) == course.surface_at(98.0, -(kerb + 0.01)) == "grass"
    for gravel, want in ((0.04, "grass"), (0.06, "gravel")):
        narrow = track.build_track(changed(sides_default={"kerb_m": 0.0, "grass_m": 2.0, "gravel_m": gravel}))
        assert narrow.surface_at(100.0, 8.5) == narrow.query(100.0, 8.5).surface == want
    with pytest.raises(ValueError):
        course.side_at(0.0, "left")


def test_track_side_runs_are_painted_in_order_and_tapered():
    def run(side: str, start: float, end: float, *widths: float) -> dict:
        return {"side": side, "from_s_m": start, "to_s_m": end, **dict(zip(track.SIDE_BANDS, widths))}

    course = track.build_track(changed(sides=[run("L", 60.0, 140.0, 1.0, 3.0, 6.0), run("L", 100.0, 160.0, 0.0, 5.0, 0.0), run("R", 700.0, 30.0, 0.5, 2.0, 0.0)]))
    assert course.side_at(70.0, "L") == pytest.approx((7.0, 10.0, 16.0)) and course.side_at(120.0, "L") == pytest.approx((6.0, 11.0, 11.0))  # 後の指定が勝つ
    assert course.side_at(80.0, "R") == course.side_at(200.0, "L") == (6.0, 14.0, 14.0)  # 指定の無い所は、既定の幅。反対の側は、変わらない
    for s in (706.0, 732.0, 0.0, 5.0, 24.0):
        assert course.side_at(s, "R") == pytest.approx((6.5, 8.5, 8.5))  # 表の頭をまたぐ区間（両端の近くは、なだらかに変わる）
    # 境目は、前後2点の移動平均で、なだらかにつなぐ。区間の頭（s = 60 の点）では、5点のうち3点が、新しい幅。
    walls = [course.side_at(index * course.ds, "L")[2] for index in range(27, 34)]
    assert walls == pytest.approx([14.0, 14.4, 14.8, 15.2, 15.6, 16.0, 16.0])
    assert max(abs(a - b) for a, b in zip(walls, walls[1:])) < 0.5


def test_track_grid_slots_stand_behind_the_line_on_alternate_sides():
    course = akane()
    assert course.line_s == 0.0 and course.grid_slots == 6
    for k in range(6):
        x, z, heading = course.slot_pose(k)
        assert (x, z, heading) == pytest.approx((-6.0 - 7.0 * k, 2.6 if k % 2 == 0 else -2.6, 0.0), abs=1e-3)  # ラインの手前。枠0は、左
        found = course.query(x, z)
        assert lap_gap(course, found.s, -6.0 - 7.0 * k) < 1e-3 and found.surface == SURFACE_ASPHALT
    assert course.start_pose() == course.slot_pose(0)
    for k in (-1, 6):
        with pytest.raises(IndexError):
            course.slot_pose(k)
    right = akane_entry()
    right["grid"]["pole_side"] = "R"
    assert Track(right).slot_pose(0)[1] == pytest.approx(-2.6, abs=1e-3)


def test_track_height_follows_the_bank_and_the_left_edge_is_higher_in_a_right_turn():
    course = akane()
    middle = {name: 0.5 * sum(corner_span(name)) for name in ("T1", "T7")}
    for name, bank_deg in (("T1", 2.0), ("T7", -3.0)):  # 右コーナーで、左の縁が高い（内へ傾く）。左コーナーは、逆
        s = middle[name]
        slope = math.tan(math.radians(bank_deg))
        assert course.height_at(s, 5.0) - course.height_at(s) == pytest.approx(5.0 * slope, abs=1e-6)
        found = course.query(*course.pose_at(s, 5.0)[:2])
        assert found.bank_slope == pytest.approx(slope, abs=1e-6) and found.height == pytest.approx(course.height_at(s, 5.0), abs=1e-6)
    assert course.height_at(middle["T1"] + course.length, 1.0) == pytest.approx(course.height_at(middle["T1"], 1.0), abs=1e-9)


def test_track_slopes_seen_from_the_car_match_the_heights_around_it():
    # 傾きを、まわりの高さの差（照会の高さの、数値の微分）と照らす。壁から壁まで、車の向きは、いろいろ。
    course, rand, step = akane(), random.Random(7), 0.2
    worst = {"asphalt": 0.0, "run-off": 0.0}
    for _ in range(4000):
        s = rand.uniform(0.0, course.length)
        half = course.sample(int(s / course.ds))[4]
        lateral = rand.uniform(0.5 - course.side_at(s, "R")[2], course.side_at(s, "L")[2] - 0.5)
        x, z, _ = course.pose_at(s, lateral)
        heading = rand.uniform(-math.pi, math.pi)
        found = course.query(x, z, int(s / course.ds))
        forward, sideways = course.slopes(found, heading)

        def rise(angle: float) -> float:
            """angle の向きへ進んだときの、高さの変化 ÷ 距離。"""
            ahead, behind = (course.query(x + sign * step * math.cos(angle), z + sign * step * math.sin(angle), found.index).height for sign in (1.0, -1.0))
            return (ahead - behind) / (2.0 * step)

        gap = max(abs(forward - rise(heading)), abs(sideways - rise(heading + 0.5 * math.pi)))  # 前が高い、左が高い、が正
        key = "asphalt" if abs(lateral) < half - step else "run-off"
        worst[key] = max(worst[key], gap)
    # 試作の実測は、舗装の上で0.0105、壁までの全部で0.031。バンクの変化の項を抜くと、0.046 と 0.128。
    assert worst["asphalt"] < 0.02 and worst["run-off"] < 0.045, worst


def test_track_slopes_of_a_plain_slope_and_a_flat_track():
    # 向きごとの、符号。前が高い、左が高い、が正。
    course, query = loop(), TrackQuery()
    query.grade, query.bank_slope = 0.05, 0.02  # コースの向きに登り、左の縁が高い
    for turn, want in ((0.0, (0.05, 0.02)), (90.0, (0.02, -0.05)), (180.0, (-0.05, -0.02)), (-90.0, (-0.02, 0.05))):
        assert course.slopes(query, math.radians(turn)) == pytest.approx(want, abs=1e-12), turn
    # 曲がりの内側では、同じ高さの差を、短い距離で登る。バンクの変化は、横のずれの分だけ、効く。
    query.bank_slope, query.curvature, query.lateral = 0.0, 0.05, 10.0
    assert course.slopes(query, 0.0)[0] == pytest.approx(0.05 / 0.5)
    query.bank_rate = 0.001
    assert course.slopes(query, 0.0)[0] == pytest.approx((0.05 + 0.01) / 0.5)
    query.lateral = 20.0  # 曲率の中心の上（壁の内では、起きない）でも、0で割らない
    assert math.isfinite(course.slopes(query, 0.0)[0])
    assert course.slopes(course.query(100.0, 3.0), 1.0) == (0.0, 0.0)
