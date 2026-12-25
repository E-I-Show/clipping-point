"""カメラ（cp_core.camera）のテスト。後方追従とバンパー、塊が見えるかの判定、車を隠すかの判定、背景をずらす量、判定用の柱。pyxel は読み込まない。

位置は、全部、ロジックの座標（平面が (x, z)。+z は、+x の左。向きは +x が 0、+z が +π/2 で、増えると左旋回）。
カメラの値は、実物の定義データ（clipping_point/data/cameras.json の chase と bumper）を、アプリと同じ読み方で読んで作る。
Pyxelの3Dへ渡すときの、z の反転は、cp_app/render.py が行う（ここでは、見ない）。
"""
import dataclasses
import functools
import math

import pytest

import input_reference
from cp_app import data_files
from cp_core import camera, palette, profile, track
from cp_core.camera import CameraPose, CameraSpec, CarPose, blocks_car, camera_problems, car_pose_at, car_pose_of, chunk_near, chunk_visible, view_pose
from cp_core.mesh import MeshPart, face_normal

CAR_X, CAR_Z = 60.0, 5.0  # 車の位置の見本
BACK_M, HEIGHT_M, LOOK_AHEAD_M, LOOK_HEIGHT_M, FOV_DEG, NEAR_M, FAR_M = 6.2, 2.1, 6.0, 0.9, 58.0, 0.3, 300.0  # 設計の表の値
SCREEN_W, SCREEN_H = 320, 240
ASPECT = SCREEN_W / SCREEN_H  # 画面の縦横比
HALF_WIDE = 36.467  # 後方追従の、横の画角の半分（度）。tan 29度 × 4/3 ＝ 0.7391 の、逆正接


@functools.cache
def spec_of(view: str) -> CameraSpec:
    return camera.spec_from_entry(data_files.load({}, None).entry("cameras", view))


def chase() -> CameraSpec:
    return spec_of(camera.CHASE)


def bumper() -> CameraSpec:
    return spec_of(camera.BUMPER)


def level(x: float, z: float, heading: float, y: float = 0.0) -> CarPose:
    """傾いていない路面の上の、車の姿勢。"""
    return CarPose(x, y, z, heading, 0.0, 0.0)


def chased(x: float, z: float, heading: float, y: float = 0.0) -> CameraPose:
    """傾いていない路面の上の車を、後方から追う、カメラの位置と向き。"""
    return view_pose(chase(), level(x, z, heading, y))


def seen(pose: CameraPose, x: float, z: float, radius: float) -> bool:
    """画面の縦横比（320×240）で見た、塊が見えるかの判定。"""
    return chunk_visible(pose, x, z, radius, ASPECT)


@functools.cache
def course(track_id: str):
    return track.build_track(data_files.load({}, None).entry("tracks", track_id))


def forward(heading: float) -> tuple:
    return math.cos(heading), math.sin(heading)


def left(heading: float) -> tuple:
    """左の向きの単位ベクトル。向き0で、左は +z。"""
    return -math.sin(heading), math.cos(heading)


def along(point: tuple, heading: float) -> tuple:
    """車から見た、点（ロジックの座標の (x, y, z)）の、(前方への距離, 左への距離)。"""
    dx, dz = point[0] - CAR_X, point[2] - CAR_Z
    fx, fz = forward(heading)
    lx, lz = left(heading)
    return dx * fx + dz * fz, dx * lx + dz * lz


# --- カメラの値 ---
def test_camera_chase_values_come_from_the_shipped_entry():
    spec = chase()
    assert type(spec) is CameraSpec and camera.CHASE == "chase"
    # 後ろの4つは、滑りに合わせて回す値：上限30度、時速約11 kmから29 kmで効き始め、1 tickに3度まで（毎秒180度）。
    assert dataclasses.astuple(spec) == (
        "chase", BACK_M, HEIGHT_M, LOOK_AHEAD_M, LOOK_HEIGHT_M, 0.0, FOV_DEG, NEAR_M, FAR_M, math.radians(30.0), 3.0, 8.0, math.radians(180.0) / 60,
    )
    assert [field.name for field in dataclasses.fields(CameraSpec)] == [
        "camera_id", "back", "height", "look_ahead", "look_height", "pitch_share", "fov_deg", "near", "far", "slip_max", "slip_from", "slip_to", "slip_step",
    ]
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.back = 3.0


def test_camera_bumper_values_come_from_the_shipped_entry():
    # 段1の設計の値。目は、車の中心の前方1.6 m（back が負）、高さ0.62 m。路面の前後の傾きを、全部足す。手前の切り取り面だけ、設計の0.3から下げた（下のテスト）。
    # 滑りに合わせて回す角の上限は0（回さない）。
    assert dataclasses.astuple(bumper())[:10] == ("bumper", -1.6, 0.62, 30.0, 0.5, 1.0, 62.0, 0.15, 300.0, 0.0)


def test_camera_view_names_are_the_values_of_the_saved_setting_and_the_ids_of_the_entries():
    # 視点の名は、保存する設定 view の値と、表 cameras の id の、どちらとも同じ（区切り7で、設定から、そのまま渡す）。
    assert camera.VIEWS == (camera.CHASE, camera.BUMPER) == ("chase", "bumper") == profile.VIEWS == data_files.load({}, None).ids("cameras")


def test_camera_values_are_floats_even_when_the_entry_has_integers():
    spec = camera.spec_from_entry({
        "id": "wide", "back_m": 6, "height_m": 2, "look_ahead_m": 6, "look_height_m": 1, "pitch_share": 1, "fov_deg": 58, "near_m": 1, "far_m": 300,
        "slip_max_deg": 30, "slip_from_m_s": 3, "slip_to_m_s": 8, "slip_rate_deg_s": 180,
    })
    assert all(type(value) is float for value in dataclasses.astuple(spec)[1:]) and spec.camera_id == "wide"


@pytest.mark.parametrize("back, ahead, fine", [(6.2, 6.0, True), (-1.6, 30.0, True), (-1.6, 1.61, True), (-1.6, 1.6, False), (-5.0, 0.5, False), (0.0, 0.5, True)])
def test_camera_entry_whose_target_is_not_ahead_of_the_eye_is_a_problem(back, ahead, fine):
    # 目を車の前方に置けるので、鍵ごとの範囲を通っても、注視点が、目と同じ所か、後ろに来ることがある（カメラの向きが決まらないか、後ろ向きになる）。
    found = camera_problems({"back_m": back, "look_ahead_m": ahead, "slip_from_m_s": 3.0, "slip_to_m_s": 8.0})
    assert [path for path, _ in found] == ([] if fine else [("look_ahead_m",)])


@pytest.mark.parametrize("start, full, fine", [(3.0, 8.0, True), (0.0, 0.1, True), (3.0, 3.0, False), (8.0, 3.0, False)])
def test_camera_entry_whose_drift_camera_is_full_before_it_starts_is_a_problem(start, full, fine):
    # 同じ速さだと、0で割る。逆だと、速いほど回さない。
    found = camera_problems({"back_m": 6.2, "look_ahead_m": 6.0, "slip_from_m_s": start, "slip_to_m_s": full})
    assert [path for path, _ in found] == ([] if fine else [("slip_to_m_s",)])


# --- 後方追従 ---
@pytest.mark.parametrize("heading", [0.0, math.pi / 2.0, -math.pi / 2.0, math.pi - 1e-6, -math.pi + 1e-6, 0.7, 2.37, -2.0])
def test_camera_chase_puts_the_eye_behind_the_car_and_the_target_ahead(heading):
    pose = chased(CAR_X, CAR_Z, heading)
    assert type(pose) is CameraPose
    # 目は、車の真後ろ 6.2 m、高さ 2.1 m。注視点は、真ん前 6.0 m、高さ 0.9 m。横へは、ずれない。
    assert along(pose.eye, heading) == pytest.approx((-BACK_M, 0.0), abs=1e-9) and pose.eye[1] == HEIGHT_M
    assert along(pose.target, heading) == pytest.approx((LOOK_AHEAD_M, 0.0), abs=1e-9) and pose.target[1] == LOOK_HEIGHT_M
    assert (pose.fov_deg, pose.near, pose.far) == (FOV_DEG, NEAR_M, FAR_M)
    # カメラの向きは、車の向き。少し、見下ろす。
    assert math.cos(pose.heading - heading) == pytest.approx(1.0) and -math.pi <= pose.heading <= math.pi
    assert pose.pitch == pytest.approx(math.atan2(LOOK_HEIGHT_M - HEIGHT_M, BACK_M + LOOK_AHEAD_M)) and pose.pitch < 0.0


def test_camera_chase_at_the_four_headings_in_plain_numbers():
    # 向き0（+x）：目は −x の側。向き +π/2（+z）：目は −z の側。向きの決まりを、数で固定する。
    assert chased(CAR_X, CAR_Z, 0.0).eye == pytest.approx((CAR_X - BACK_M, HEIGHT_M, CAR_Z))
    assert chased(CAR_X, CAR_Z, 0.0).target == pytest.approx((CAR_X + LOOK_AHEAD_M, LOOK_HEIGHT_M, CAR_Z))
    assert chased(CAR_X, CAR_Z, math.pi / 2.0).eye == pytest.approx((CAR_X, HEIGHT_M, CAR_Z - BACK_M))
    assert chased(CAR_X, CAR_Z, math.pi / 2.0).target == pytest.approx((CAR_X, LOOK_HEIGHT_M, CAR_Z + LOOK_AHEAD_M))
    assert chased(CAR_X, CAR_Z, -math.pi / 2.0).eye == pytest.approx((CAR_X, HEIGHT_M, CAR_Z + BACK_M))
    assert chased(CAR_X, CAR_Z, math.pi).eye == pytest.approx((CAR_X + BACK_M, HEIGHT_M, CAR_Z))


@pytest.mark.parametrize("heading", [0.0, 1.0, math.pi / 2.0, 2.5, -1.2, -3.0])
def test_camera_eye_swings_to_the_right_rear_when_the_heading_grows(heading):
    # 向きが増える＝左旋回。車の鼻先は左へ回り、後ろの目は、元の向きから見て、右へ回る。
    before, after = chased(CAR_X, CAR_Z, heading), chased(CAR_X, CAR_Z, heading + 0.1)
    assert along(after.eye, heading)[1] < along(before.eye, heading)[1] - 0.5  # 右（左への距離が、負）へ
    assert along(after.target, heading)[1] > along(before.target, heading)[1] + 0.5  # 注視点は、左へ
    assert along(after.eye, heading)[0] < 0.0  # 後ろのまま


def test_camera_follows_the_car_without_any_lag():
    # 車の位置と向きに、そのまま付いていく（前の呼び出しの値を、持たない）。
    first = chased(0.0, 0.0, 0.0)
    chased(500.0, -300.0, 2.0)
    assert chased(0.0, 0.0, 0.0) == first
    moved = chased(10.0, 20.0, 0.0)
    assert moved.eye == pytest.approx((first.eye[0] + 10.0, first.eye[1], first.eye[2] + 20.0))


def test_camera_chase_rides_on_the_height_of_the_road_and_ignores_its_slope():
    base = chased(CAR_X, CAR_Z, 0.7)
    for y in (5.3, -0.2):
        up = chased(CAR_X, CAR_Z, 0.7, y)
        assert up.eye == pytest.approx((base.eye[0], y + HEIGHT_M, base.eye[2])) and up.target == pytest.approx((base.target[0], y + LOOK_HEIGHT_M, base.target[2]))
        assert (up.heading, up.pitch) == pytest.approx((base.heading, base.pitch))
        assert camera.horizon_row(up, SCREEN_H) == camera.horizon_row(base, SCREEN_H)  # 地平線の行は、高さによらない
        # 路面の傾き（前後、左右）は、カメラに足さない。
        assert view_pose(chase(), CarPose(CAR_X, y, CAR_Z, 0.7, 0.3, -0.2)) == up


# --- バンパー ---
@pytest.mark.parametrize("heading", [0.0, math.pi / 2.0, 0.7, 2.37, -2.0])
def test_camera_bumper_puts_the_eye_in_the_nose_and_looks_far_ahead(heading):
    # 目は、車の中心の前方 1.6 m、高さ 0.62 m。注視点は、30 m先、高さ 0.5 m。横へは、ずれない。ほぼ水平（わずかに、見下ろす）。
    pose = view_pose(bumper(), level(CAR_X, CAR_Z, heading, 5.0))
    assert along(pose.eye, heading) == pytest.approx((1.6, 0.0), abs=1e-9) and pose.eye[1] == pytest.approx(5.62)
    assert along(pose.target, heading) == pytest.approx((30.0, 0.0), abs=1e-9) and pose.target[1] == pytest.approx(5.5)
    assert (pose.fov_deg, pose.near, pose.far) == (62.0, 0.15, 300.0)
    assert math.cos(pose.heading - heading) == pytest.approx(1.0) and pose.pitch == pytest.approx(math.atan2(-0.12, 28.4))


@pytest.mark.parametrize("pitch", [0.05, -0.03])
def test_camera_bumper_follows_the_slope_of_the_road_ahead_but_not_the_bank(pitch):
    # 路面の前後の傾きだけ、目と注視点が、路面と一緒に上がる（前が高ければ、前方の点が上がる）。左右の傾きは、足さない。
    flat, tilted = (view_pose(bumper(), CarPose(CAR_X, 5.0, CAR_Z, 0.7, angle, 0.1)) for angle in (0.0, pitch))
    assert tilted.eye == pytest.approx((flat.eye[0], flat.eye[1] + 1.6 * math.tan(pitch), flat.eye[2]))
    assert tilted.target == pytest.approx((flat.target[0], flat.target[1] + 30.0 * math.tan(pitch), flat.target[2]))
    assert (tilted.pitch - flat.pitch) * pitch > 0.0 and tilted.pitch - flat.pitch == pytest.approx(pitch, abs=1e-4)
    # 割合が半分なら、半分だけ。
    half = view_pose(dataclasses.replace(bumper(), pitch_share=0.5), CarPose(CAR_X, 5.0, CAR_Z, 0.7, pitch, 0.1))
    assert half.target[1] - flat.target[1] == pytest.approx(15.0 * math.tan(pitch))


def test_camera_bumper_keeps_its_height_over_the_road_all_the_way_round():
    # 実物のコースで。目の真下の路面から、目までの高さが、どこでも、約0.62 m（傾きの符号が逆なら、上り下りで、路面へ寄るか、離れる）。
    akane = course("akane_short")
    heights = []
    for k in range(360):
        pose = view_pose(bumper(), car_pose_at(akane, *akane.pose_at(5.0 * k)))
        heights.append(pose.eye[1] - akane.query(pose.eye[0], pose.eye[2]).height)
    assert min(heights) > 0.60 and max(heights) < 0.64


def test_camera_bumper_sees_the_wall_it_hits_head_on():
    # 壁に正面から当たって止まった車（中心が、壁から車体の半長）。目の正面の、描いた壁が、手前の切り取り面より先にあること（近いと、壁が消えて、外が見える）。
    # 描いた壁は、断面の間を弦で結ぶので、曲がりの外側では、当たりの壁より内にある（いちばん近いのは、T4の外側で約0.22 m）。
    akane = course("akane_short")
    half_length = data_files.load({}, None).entry("cars", "kazane")["body"]["half_length_m"]
    # 描いた壁の、平面での線分（断面の間の弦）。三角形の辺のうち、縦でないもの。
    chords = set()
    for part in (part for chunk in akane.mesh_chunks() for part in chunk.parts if part.name in (track.MESH_WALL, track.MESH_WALL_DARK)):
        for triangle in part.triangles:
            one, two, three = ((part.vertices[index][0], part.vertices[index][2]) for index in triangle)
            chords |= {tuple(sorted(edge)) for edge in ((one, two), (two, three)) if edge[0] != edge[1]}
    gaps = []
    for side, sign in (("L", 1.0), ("R", -1.0)):
        for k in range(0, 1800, 2):
            x, z, heading = akane.pose_at(float(k), sign * (akane.side_at(float(k), side)[2] - half_length))
            pose = view_pose(bumper(), car_pose_at(akane, x, z, heading + sign * math.pi / 2.0))
            ex, _, ez = pose.eye
            fx, fz = forward(heading + sign * math.pi / 2.0)
            for (ax, az), (bx, bz) in chords:
                if abs(ax - ex) + abs(az - ez) > 12.0:
                    continue  # 近くの壁だけ
                across = fx * (az - bz) - fz * (ax - bx)
                if abs(across) < 1e-9:
                    continue
                share = (fx * (az - ez) - fz * (ax - ex)) / across  # 弦の上の、正面の線が当たる所（0〜1）
                ahead = (ax - ex) * fx + (az - ez) * fz + share * ((bx - ax) * fx + (bz - az) * fz)
                if 0.0 <= share <= 1.0 and ahead > 0.0:
                    gaps.append(ahead)
    assert len(gaps) >= 1800 and 0.2 < min(gaps) < 0.24 and min(gaps) > bumper().near + 0.05


# --- 車の姿勢 ---
def test_camera_car_pose_has_seven_values_and_cannot_be_changed():
    assert [field.name for field in dataclasses.fields(CarPose)] == ["x", "y", "z", "heading", "pitch", "roll", "view_turn"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        level(0.0, 0.0, 0.0).y = 1.0
    # 世界から作るときは、カメラを回す角を、省けない（渡し忘れると、DRIFT CAM が効かないのが、絵を見るまで分からない）。
    with pytest.raises(TypeError):
        car_pose_of(input_reference.make_sim())


@pytest.mark.parametrize("s, lateral, turn", [
    (584.0, 0.0, 0.0), (584.0, -8.0, 0.0), (584.0, 5.0, 2.2), (870.0, 0.0, 0.0), (870.0, 3.0, math.pi), (1550.0, -5.0, -0.4), (1200.0, 2.0, 1.0),
])
def test_camera_car_pose_from_the_course_is_the_pose_of_a_world_placed_there(s, lateral, turn):
    # 巡回とテストの口（コースの表から）と、アプリの口（世界から）が、同じ所で、同じ姿勢になる。
    akane = course("akane_short")
    x, z, heading = akane.pose_at(s, lateral)
    sim = input_reference.make_sim(start=input_reference.tool_start(track_id="akane_short"))
    sim.place_car(x, z, heading + turn)
    pose = car_pose_at(akane, x, z, heading + turn)
    assert pose == car_pose_of(sim, 0.0) and type(pose) is CarPose
    assert car_pose_of(sim, 0.25) == dataclasses.replace(pose, view_turn=0.25)  # カメラを回す角は、渡した値のまま。車の向きには、足さない
    assert (pose.x, pose.z, pose.heading) == (x, z, heading + turn)
    assert pose.y == pytest.approx(akane.height_at(s, lateral), abs=1e-6)


def test_camera_car_pose_has_the_slope_of_the_road_seen_from_the_car():
    akane = course("akane_short")

    def pose(s: float, turn: float) -> CarPose:
        x, z, heading = akane.pose_at(s)
        return car_pose_at(akane, x, z, heading + turn)

    # バンク3度の右のヘアピン（T4。左の縁が高い）。コースの向きなら、左が高い。横を向けば、前か後ろが高い。逆を向けば、右が高い。
    bank = math.radians(3.0)
    assert pose(620.0, 0.0).roll == pytest.approx(bank, abs=0.002) and abs(pose(620.0, 0.0).pitch) < 0.02
    assert pose(620.0, math.pi / 2.0).pitch == pytest.approx(bank, abs=0.002)  # 左を向くと、前が高い
    assert pose(620.0, -math.pi / 2.0).pitch == pytest.approx(-bank, abs=0.002)
    assert pose(620.0, math.pi).roll == pytest.approx(-bank, abs=0.002)
    # T7とT8の間の下り（いちばん急な所。勾配は約−1.4%）。コースの向きなら、前が低い。逆を向けば、前が高い。
    assert pose(1260.0, 0.0).pitch < -0.012 and pose(1260.0, math.pi).pitch > 0.012
    # 平らな仮の周回路では、高さも傾きも、ちょうど0。
    loop = course("test_loop")
    assert dataclasses.astuple(car_pose_at(loop, *loop.pose_at(262.0, 1.5)))[1::2] == (0.0, loop.pose_at(262.0)[2], 0.0)


# --- 滑りに合わせて、カメラを進む向きへ回す（DRIFT CAM） ---
def moving(slip_deg: float, speed: float) -> tuple:
    """滑り角 slip_deg（左が正）、速さ speed（m/s）の、車体の座標の速度 (前, 左)。"""
    return speed * math.cos(math.radians(slip_deg)), speed * math.sin(math.radians(slip_deg))


@pytest.mark.parametrize("slip, want", [
    (0.0, 0.0), (4.0, 4.0), (29.9, 29.9), (30.0, 30.0), (45.0, 30.0), (90.0, 30.0), (120.0, 20.0), (150.0, 10.0), (180.0, 0.0),
])
def test_camera_slip_turn_looks_along_the_way_the_car_goes_up_to_thirty_degrees(slip, want):
    # 30度までは、滑り角と同じだけ回す（カメラは、進む向きを見る）。超えたら30度で止め、90度を超えたら、後ろ向き（180度）で0になるまで減らす。左右は、鏡写し。
    for way in (1.0, -1.0):
        turn = camera.slip_turn(chase(), *moving(way * slip, 20.0))
        assert abs(math.degrees(turn)) == pytest.approx(want, abs=1e-6) and (want < 1e-6 or turn * way > 0.0)


def test_camera_slip_turn_never_jumps_whichever_way_the_car_slides():
    # 滑り角を、0度から一回り、0.1度ずつ（真後ろの180度を、通り抜ける）。隣との差は、0.1度を超えない（真後ろの前後で、反対側へ跳ばない）。
    turns = [math.degrees(camera.slip_turn(chase(), *moving(0.1 * step, 20.0))) for step in range(3601)]
    assert max(abs(after - before) for before, after in zip(turns, turns[1:])) < 0.1 + 1e-6 and max(turns) == pytest.approx(30.0) == -min(turns)


def test_camera_slip_turn_waits_for_speed():
    # 時速約11 km（毎秒3 m）までは、回さない。時速約29 km（毎秒8 m）で、いっぱい。止まっている車と、ゆっくりの後退で、カメラが振れない。
    turns = [math.degrees(camera.slip_turn(chase(), *moving(20.0, speed))) for speed in (0.0, 1.0, 3.0, 5.5, 8.0, 60.0)]
    assert turns == pytest.approx([0.0, 0.0, 0.0, 10.0, 20.0, 20.0])
    assert camera.slip_turn(bumper(), *moving(20.0, 20.0)) == 0.0  # バンパーは、上限が0


def test_camera_follow_slip_keeps_up_with_a_drift_and_spreads_a_hit_over_a_few_ticks():
    spec = chase()
    # 走りの中の滑り（毎秒100度で開く）には、遅れずに付いていく。
    turn = 0.0
    for tick in range(1, 19):
        turn = camera.follow_slip(spec, turn, *moving(tick * 100.0 / 60.0, 20.0))
        assert math.degrees(turn) == pytest.approx(min(30.0, tick * 100.0 / 60.0))
    # 壁に当たって、進む向きが1 tickで変わったら、1 tickに3度ずつ（30度で10 tick。約0.17秒）。行き過ぎない。
    seen = []
    for _ in range(12):
        turn = camera.follow_slip(spec, turn, *moving(0.0, 20.0))
        seen.append(math.degrees(turn))
    assert seen == pytest.approx([27.0, 24.0, 21.0, 18.0, 15.0, 12.0, 9.0, 6.0, 3.0, 0.0, 0.0, 0.0], abs=1e-9)


@pytest.mark.parametrize("heading", [0.0, 0.7, -2.0, math.pi - 0.1])
def test_camera_view_turn_swings_the_eye_around_the_car_so_that_the_car_shows_its_side(heading):
    for turn in (math.radians(20.0), math.radians(-30.0)):
        pose = view_pose(chase(), dataclasses.replace(level(CAR_X, CAR_Z, heading, 5.0), view_turn=turn))
        # 車の周りを、同じ距離、同じ高さで回る。カメラの向きは、車の向き＋回す角。車は、回さないときと同じく、画面の左右の真ん中に写る。
        assert pose == view_pose(chase(), level(CAR_X, CAR_Z, heading + turn, 5.0))
        assert math.remainder(pose.heading - heading, 2.0 * math.pi) == pytest.approx(turn)
        # 左へ滑る（進む向きが、車の左）と、目は、車の右後ろへ回る：車の右の側面が見える。
        assert along(pose.eye, heading)[1] * turn < 0.0
    # 上限は、視点ごと。後方追従は30度、バンパーは0。
    wide = dataclasses.replace(level(CAR_X, CAR_Z, heading), view_turn=1.0)
    assert view_pose(chase(), wide) == view_pose(chase(), dataclasses.replace(wide, view_turn=math.radians(30.0)))
    assert view_pose(bumper(), wide) == view_pose(bumper(), level(CAR_X, CAR_Z, heading))


# --- 塊が見えるかの判定 ---
def test_camera_chunk_behind_the_camera_is_not_visible():
    pose = chased(0.0, 0.0, 0.0)  # 目は (−6.2, 0)。+x を見ている
    assert seen(pose, -100.0, 0.0, 30.0) is False  # 真後ろ
    assert seen(pose, -60.0, 40.0, 30.0) is False  # 斜め後ろ
    assert seen(pose, 100.0, 0.0, 30.0) is True  # 真ん前
    assert seen(pose, -6.2, 80.0, 30.0) is False  # 真横（前方への射影が0）。画面の左の外


def test_camera_chunk_that_straddles_the_camera_is_visible():
    pose = chased(0.0, 0.0, 0.0)
    assert seen(pose, -20.0, 0.0, 30.0) is True  # 中心は後ろだが、半径が、目をまたぐ
    assert seen(pose, -6.2 - 29.9, 0.0, 30.0) is True
    assert seen(pose, -6.2 - 30.1, 0.0, 30.0) is False  # 前方への射影が、−半径より小さい
    assert seen(pose, -6.2, 25.0, 30.0) is True and seen(pose, -6.2, -25.0, 30.0) is True  # 真横でも、目をまたげば見える


def test_camera_chunk_beyond_the_far_plane_is_not_visible():
    pose = chased(0.0, 0.0, 0.0)
    assert seen(pose, 400.0, 0.0, 30.0) is False  # 奥（300 m）より遠い
    assert seen(pose, -6.2 + FAR_M + 29.9, 0.0, 30.0) is True  # 奥＋半径より近ければ、見える
    assert seen(pose, -6.2 + FAR_M + 30.1, 0.0, 30.0) is False
    assert seen(pose, 0.0, 340.0, 30.0) is False  # 横でも、遠ければ見えない


def test_camera_visibility_turns_with_the_camera():
    pose = chased(0.0, 0.0, math.pi / 2.0)  # +z を見ている
    assert seen(pose, 0.0, 100.0, 30.0) is True and seen(pose, 0.0, -100.0, 30.0) is False
    pose = chased(0.0, 0.0, math.pi)  # −x を見ている
    assert seen(pose, -100.0, 0.0, 30.0) is True and seen(pose, 100.0, 0.0, 30.0) is False


@pytest.mark.parametrize("side", [1.0, -1.0])
@pytest.mark.parametrize("heading", [0.0, 2.2, -1.0])
def test_camera_chunk_past_the_left_or_right_edge_of_the_screen_is_not_visible(heading, side):
    # 画面の端の向き（正面から HALF_WIDE 度）から、中心の向きが角 d だけ外なら、端の面までの距離は、中心までの距離 × sin d。
    # それが、半径（30 m）＋余裕（2 m）を超えたら、隠す。100 m先なら、d の境は 18.66度。
    pose = chased(0.0, 0.0, heading)
    for beyond, want in ((-10.0, True), (0.0, True), (18.4, True), (18.9, False), (40.0, False)):
        angle = heading + side * math.radians(HALF_WIDE + beyond)
        x, z = pose.eye[0] + 100.0 * math.cos(angle), pose.eye[2] + 100.0 * math.sin(angle)
        assert seen(pose, x, z, 30.0) is want, beyond
    # 正方形の画面なら、横の画角は、縦と同じ（58度）。同じ所が、外になる。
    angle = heading + side * math.radians(HALF_WIDE + 15.0)
    x, z = pose.eye[0] + 100.0 * math.cos(angle), pose.eye[2] + 100.0 * math.sin(angle)
    assert chunk_visible(pose, x, z, 30.0, ASPECT) is True and chunk_visible(pose, x, z, 30.0, 1.0) is False


def test_camera_looking_straight_down_decides_by_the_distance_only():
    pose = CameraPose(eye=(0.0, 50.0, 0.0), target=(0.0, 0.0, 0.0), fov_deg=58.0, near=0.3, far=300.0)
    assert pose.heading == 0.0 and pose.pitch == pytest.approx(-math.pi / 2.0)
    assert seen(pose, -100.0, 0.0, 30.0) is True and seen(pose, 100.0, 0.0, 30.0) is True
    assert seen(pose, 400.0, 0.0, 30.0) is False


def test_camera_looking_steeply_down_does_not_hide_the_sides():
    # 見下ろす角が20度を超えるカメラ（段2のヘリ）は、足元の写る幅が、平面の計算より広い。左右では隠さない。前後と距離だけ。
    def looking_down(degrees: float) -> CameraPose:
        return CameraPose(eye=(0.0, 50.0, 0.0), target=(10.0, 50.0 - 10.0 * math.tan(math.radians(degrees)), 0.0), fov_deg=58.0, near=0.3, far=300.0)

    assert seen(looking_down(19.5), 0.0, 100.0, 30.0) is False
    assert seen(looking_down(20.5), 0.0, 100.0, 30.0) is True
    assert seen(looking_down(20.5), -100.0, 0.0, 30.0) is False and seen(looking_down(20.5), 0.0, 340.0, 30.0) is False


def test_camera_sees_the_chunks_ahead_on_the_test_loop_and_hides_the_ones_behind():
    # 実物のコースの塊で。スタート位置（1本目の直線。向き0）からは、後ろの塊が見えない。
    chunks = course("test_loop").mesh_chunks()
    x, z, heading = course("test_loop").start_pose()
    pose = chased(x, z, heading)
    ahead = [seen(pose, *chunk.center, chunk.radius) for chunk in chunks]
    assert ahead[1] is True and ahead[2] is True  # 車のいる塊と、その先
    assert 0 < ahead.count(False) < len(chunks)  # 後ろの塊は、隠す
    # 反対を向けば、見える塊と見えない塊が、入れ替わる所がある。
    back = chased(x, z, heading + math.pi)
    behind = [seen(back, *chunk.center, chunk.radius) for chunk in chunks]
    assert behind != ahead and any(a and not b for a, b in zip(ahead, behind))


@pytest.mark.parametrize("view", camera.VIEWS)
def test_camera_no_hidden_chunk_has_a_point_on_the_screen(view):
    # 隠しすぎていないこと。式の写しではなく、隠した塊の外形の点を、画面へ投影して見る。アプリが走るコースの1周（10 mごと）× 向き8通り × 2つの視点。
    # 見るのは、目からの平面の距離が、奥（far_m）より近い点。画面の内に、1つも入らないこと。
    akane, spec = course("akane_short"), spec_of(view)
    chunks = akane.mesh_chunks()
    outlines = [
        tuple({point for part in (*chunk.parts, *chunk.far_parts) if part.name != "road" for point in part.vertices}) for chunk in chunks
    ]
    tall = math.tan(math.radians(0.5 * spec.fov_deg))  # 画面の上の端の傾き。右の端は、これ × 縦横比
    wide = tall * ASPECT
    hidden = beside = 0  # 調べた、隠した塊の数。うち、前に点がある（後ろにあるから隠れたのではない）塊の数
    for k in range(180):
        x, z, heading = akane.pose_at(10.0 * k)
        for turn in range(8):
            pose = view_pose(spec, car_pose_at(akane, x, z, heading + turn * math.pi / 4.0))
            (ex, ey, ez), (tx, ty, tz) = pose.eye, pose.target
            long = math.dist(pose.eye, pose.target)
            fx, fy, fz = (tx - ex) / long, (ty - ey) / long, (tz - ez) / long  # 視線
            flat = math.hypot(fx, fz)
            sx, sz = -fz / flat, fx / flat  # 画面の左の向き（水平）
            for chunk, points in zip(chunks, outlines):
                if seen(pose, *chunk.center, chunk.radius) or math.hypot(chunk.center[0] - ex, chunk.center[1] - ez) - chunk.radius >= spec.far:
                    continue  # 見せる塊と、どの点も奥より遠い塊は、見ない
                hidden += 1
                in_front = False
                for px, py, pz in points:
                    dx, dy, dz = px - ex, py - ey, pz - ez
                    depth = dx * fx + dy * fy + dz * fz
                    if depth <= spec.near:
                        continue
                    in_front = True
                    if abs(dx * sx + dz * sz) <= wide * depth and dx * dx + dz * dz < spec.far * spec.far:
                        # 横は、画面の内。縦は、視線にも左の向きにも垂直な向きで測る。
                        up = dy * flat - (dx * fx + dz * fz) / flat * fy
                        assert abs(up) > tall * depth, (10 * k, turn, chunk.s_start, (px, py, pz))
                beside += in_front
    assert hidden > 10_000 and beside > 3_000


def test_camera_draws_the_near_version_by_the_distance_to_the_edge_of_the_circle():
    pose = chased(0.0, 0.0, 0.0)  # 目は (−6.2, 0)
    assert chunk_near(pose, -6.2 + 69.9, 0.0, 30.0, 40.0) is True and chunk_near(pose, -6.2 + 70.1, 0.0, 30.0, 40.0) is False
    assert chunk_near(pose, -6.2, -69.9, 30.0, 40.0) is True and chunk_near(pose, -6.2, -70.1, 30.0, 40.0) is False  # 向きには、よらない
    assert chunk_near(pose, 0.0, 0.0, 30.0, 0.0) is True  # 円が、目をまたぐ塊は、いつも近い版
    # 前の呼び出しを覚えない（行ったり来たりしても、同じ所では、同じ答え）。
    assert [chunk_near(pose, x, 0.0, 30.0, 40.0) for x in (50.0, 90.0, 50.0, 90.0)] == [True, False, True, False]


# --- 車を隠すかの判定 ---
@pytest.mark.parametrize("heading", [0.0, 0.7, -2.0])
def test_camera_circle_between_the_eye_and_the_car_blocks_the_car(heading):
    # 半径0.4 m、車の半幅0.85 m なら、目から車の中心までの線分から、1.25 m より近い円が、車を隠す。
    car, pose = level(CAR_X, CAR_Z, heading), chased(CAR_X, CAR_Z, heading)
    (fx, fz), (lx, lz) = forward(heading), left(heading)

    def blocks(ahead: float, aside: float) -> bool:
        return blocks_car(pose, car, CAR_X + ahead * fx + aside * lx, CAR_Z + ahead * fz + aside * lz, 0.4, 0.85)

    for side in (1.0, -1.0):
        assert [blocks(-3.0, side * aside) for aside in (0.0, 1.24, 1.26)] == [True, True, False]  # 目と車の、真ん中
        assert [blocks(0.0, side * aside) for aside in (1.24, 1.26)] == [True, False]  # 車の真横
    # 線分の先（目の後ろ、車の前方）は、端からの距離で見る。
    assert [blocks(ahead, 0.0) for ahead in (-7.44, -7.46, 1.24, 1.26)] == [True, False, True, False]
    # 目と車の中心が、平面で同じ所でも、止まらない（真上から見るカメラ）。
    above = dataclasses.replace(pose, eye=(CAR_X, 9.0, CAR_Z))
    assert blocks_car(above, car, CAR_X + 1.2, CAR_Z, 0.4, 0.85) is True and blocks_car(above, car, CAR_X + 1.3, CAR_Z, 0.4, 0.85) is False


# --- 背景をずらす量 ---
def test_camera_focal_length_follows_the_vertical_field_of_view():
    assert camera.focal_px(90.0, SCREEN_H) == pytest.approx(120.0)  # 縦の画角90度なら、画面の高さの半分
    assert camera.focal_px(FOV_DEG, SCREEN_H) == pytest.approx(216.4857, abs=1e-3)
    assert camera.focal_px(FOV_DEG, 480) == pytest.approx(2.0 * camera.focal_px(FOV_DEG, SCREEN_H))
    assert camera.focal_px(30.0, SCREEN_H) > camera.focal_px(FOV_DEG, SCREEN_H)  # 望遠ほど、長い


def test_camera_backdrop_goes_round_once_when_the_heading_goes_round_once():
    period = camera.backdrop_period_px(FOV_DEG, SCREEN_H)
    assert period == 1360 and type(period) is int  # 2π×焦点距離（画素）
    assert camera.backdrop_shift_px(0.0, period) == 0
    assert camera.backdrop_shift_px(math.pi / 2.0, period) == period // 4
    assert camera.backdrop_shift_px(math.pi, period) == period // 2
    assert camera.backdrop_shift_px(-math.pi / 2.0, period) == 3 * period // 4  # 負の向きも、同じ輪の上
    for heading in (0.0, 0.3, 1.0, 2.5, -1.2, -3.1):
        assert camera.backdrop_shift_px(heading + 2.0 * math.pi, period) == pytest.approx(camera.backdrop_shift_px(heading, period), abs=1)
        assert camera.backdrop_shift_px(heading + 20.0 * math.pi, period) == pytest.approx(camera.backdrop_shift_px(heading, period), abs=1)


def test_camera_backdrop_flows_to_the_right_when_the_heading_grows():
    period = camera.backdrop_period_px(FOV_DEG, SCREEN_H)
    steps = [camera.backdrop_shift_px(2.0 * math.pi * index / 2000.0, period) for index in range(2000)]
    assert all(type(shift) is int and 0 <= shift < period for shift in steps)
    assert steps == sorted(steps) and steps[0] == 0 and steps[-1] == period - 1  # 1周の間、減らない。1周で、絵が1周ぶん
    # 画面の中央では、向きが 0.01 rad 増えると、絵は、焦点距離×0.01（約2.2画素）だけ右へ動く。
    assert camera.backdrop_shift_px(1.01, period) - camera.backdrop_shift_px(1.0, period) in (2, 3)
    assert camera.backdrop_shift_px(0.99, period) < camera.backdrop_shift_px(1.0, period)  # 右へ回れば、絵は左へ


def test_camera_horizon_rises_on_the_screen_when_the_camera_looks_down():
    pose = chased(CAR_X, CAR_Z, 0.3)
    row = camera.horizon_row(pose, SCREEN_H)
    assert row == 99 and type(row) is int  # 画面の中央（120）より、上
    level = CameraPose(eye=(0.0, 2.0, 0.0), target=(10.0, 2.0, 0.0), fov_deg=FOV_DEG, near=NEAR_M, far=FAR_M)
    assert camera.horizon_row(level, SCREEN_H) == 120
    up = CameraPose(eye=(0.0, 2.0, 0.0), target=(10.0, 4.0, 0.0), fov_deg=FOV_DEG, near=NEAR_M, far=FAR_M)
    assert camera.horizon_row(up, SCREEN_H) > 120  # 見上げれば、下へ
    assert camera.horizon_row(pose, SCREEN_H) == camera.horizon_row(chased(-300.0, 80.0, -2.0), SCREEN_H)  # 車の位置と向きには、よらない


# --- 判定用の柱 ---
def test_camera_left_pillar_is_on_the_left_in_logic_coordinates():
    # 向き0：前は +x、左は +z。左の柱の z は、車より大きい。
    (left_x, left_z), (right_x, right_z) = camera.pillar_positions(level(CAR_X, CAR_Z, 0.0))
    assert (left_x, left_z) == pytest.approx((CAR_X + 8.0, CAR_Z + 3.0)) and left_z > CAR_Z
    assert (right_x, right_z) == pytest.approx((CAR_X + 8.0, CAR_Z - 3.0)) and right_z < CAR_Z
    # 向き +π/2：前は +z、左は −x。左の柱の x は、車より小さい。
    (left_x, left_z), (right_x, right_z) = camera.pillar_positions(level(CAR_X, CAR_Z, math.pi / 2.0))
    assert (left_x, left_z) == pytest.approx((CAR_X - 3.0, CAR_Z + 8.0)) and left_x < CAR_X
    assert (right_x, right_z) == pytest.approx((CAR_X + 3.0, CAR_Z + 8.0)) and right_x > CAR_X
    assert (camera.PILLAR_AHEAD_M, camera.PILLAR_SIDE_M, camera.PILLAR_WIDTH_M, camera.PILLAR_HEIGHT_M) == (8.0, 3.0, 0.5, 2.0)


@pytest.mark.parametrize("heading", [0.0, 0.4, math.pi / 2.0, 2.37, math.pi, -1.0, -2.6])
def test_camera_pillars_are_mirror_images_about_the_line_ahead_of_the_car(heading):
    left_pillar, right_pillar = camera.pillar_positions(level(CAR_X, CAR_Z, heading))
    ahead_left, side_left = along((left_pillar[0], 0.0, left_pillar[1]), heading)
    ahead_right, side_right = along((right_pillar[0], 0.0, right_pillar[1]), heading)
    assert (ahead_left, side_left) == pytest.approx((8.0, 3.0)) and (ahead_right, side_right) == pytest.approx((8.0, -3.0))
    # 前方のベクトルと、柱へのベクトルの、外積（x×z の成分）。ロジックの座標では、左の点が、正。
    fx, fz = forward(heading)
    assert fx * (left_pillar[1] - CAR_Z) - fz * (left_pillar[0] - CAR_X) > 0.0
    assert fx * (right_pillar[1] - CAR_Z) - fz * (right_pillar[0] - CAR_X) < 0.0


@pytest.mark.parametrize("heading", [0.0, 0.4, math.pi / 2.0, 2.37, math.pi, -1.0, -2.6])
def test_camera_pillar_boards_stand_on_the_ground_and_face_the_camera(heading):
    parts = camera.pillar_parts(level(CAR_X, CAR_Z, heading))
    positions = camera.pillar_positions(level(CAR_X, CAR_Z, heading))
    eye = chased(CAR_X, CAR_Z, heading).eye
    assert [part.name for part in parts] == ["pillar_left", "pillar_right"] == [camera.PILLAR_LEFT, camera.PILLAR_RIGHT]
    for part, (px, pz) in zip(parts, positions):
        assert type(part) is MeshPart and len(part.vertices) == 4 and part.triangle_count == 2
        assert sorted(vertex[1] for vertex in part.vertices) == [0.0, 0.0, 2.0, 2.0]  # 地面から、高さ2 m
        middle = [sum(vertex[axis] for vertex in part.vertices) / 4.0 for axis in range(3)]
        assert middle == pytest.approx([px, 1.0, pz])
        for triangle in part.triangles:
            nx, ny, nz = face_normal(part.vertices, triangle)
            # (b−a)×(c−a) は、車の後ろの向き (−cos h, 0, −sin h)。目の側を向く（片面の板の、表）。
            assert (nx, ny, nz) == pytest.approx((-math.cos(heading), 0.0, -math.sin(heading)), abs=1e-9)
            assert nx * (eye[0] - px) + nz * (eye[2] - pz) > 0.0
        bottom = [vertex for vertex in part.vertices if vertex[1] == 0.0]
        assert math.hypot(bottom[1][0] - bottom[0][0], bottom[1][2] - bottom[0][2]) == pytest.approx(0.5)  # 幅0.5 m


def test_camera_pillars_stand_at_the_height_of_the_road_under_the_car():
    # 柱は、カメラと同じ高さに上がる（カメラが車の真後ろにいる間、画面の中の位置が、どこでも同じ）。路面の傾きでは、傾かない。
    low, high = camera.pillar_parts(level(CAR_X, CAR_Z, 0.7)), camera.pillar_parts(CarPose(CAR_X, 5.0, CAR_Z, 0.7, 0.1, 0.1))
    for before, after in zip(low, high):
        assert [vertex[1] for vertex in after.vertices] == [vertex[1] + 5.0 for vertex in before.vertices]
        assert [(x, z) for x, _, z in after.vertices] == [(x, z) for x, _, z in before.vertices]


def test_camera_pillars_have_two_different_colour_roles():
    left_part, right_part = camera.pillar_parts(level(0.0, 0.0, 0.0))
    assert (left_part.role, right_part.role) == ("red", "blue") and left_part.role != right_part.role
    assert {left_part.role, right_part.role} <= set(palette.ROLES)
    assert camera.PILLAR_ROLES == {"pillar_left": "red", "pillar_right": "blue"}
