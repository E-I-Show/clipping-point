"""3Dの絵の参照（tools/scene_reference.py）のテスト。判定用の実描画の結果（結果の scene）の確かめと、パレットを自分で読む所。

Pyxelは使わない。道具 run、tour、web-smoke が、この関数を使う（アプリを別プロセスで回して、絵を壊したら落ちることは、道具 selftest-break が見る）。
ここでは、確かめが、合っている場合に通り、合わない場合に、その名で落ちることを見る。期待は、道具の側が持つ視点（後方追従か、バンパー）で引く。
  view（描いた視点の名）、backdrop（空の画素）、scene3d（コースの画素と車の画素）、mirror（柱と印の重心）、palette（読み戻した32色）、
  scene_same（2Dの描画命令の矩形の外の、違う画素）、back_ink（矩形の内の、違う画素）、
  back_live（残っていた裏画面と、もう1度描いた絵の、違う画素。何回前の更新のものか）、car_paint（車の画素の中の、車体の色ごとの数）
"""
import json

import pytest

import scene_reference
from conftest import ROOT
from cp_app import data_files
from cp_core import camera, car_shape, palette
from cp_core.camera import BUMPER, CHASE
from cp_ui.canvas import SCREEN_W

# 判定の値の見本。
BUDGETS = {
    "scene_sky_min_px": 5000, "scene_track_min_px": 8000, "scene_car_min_px": 300, "scene_paint_min_px": 200, "scene_mirror_margin_px": 15,
    "scene_stale_max_ticks": 6, "scene_triangles_max": 9000,
}
CAR = ("kazane", {"kazane": "red", "tsubame": "yellow", "shirogane": "silver"})  # 期待する車と、道具が自分で読んだ、車ごとの車体の色
STALE_MAX = 3  # 残っていた裏画面が、何回前の更新のものまでよいか（呼ぶ側が決める値の見本）
PALETTE = list(data_files.load({}, None).entry("palettes", palette.EVENING)["colors"])  # アプリと同じ読み方で読んだ32色
# 正しく写った絵の、柱と印。左の柱は、中央（159.5）の左、右の柱と、模型の右の印は、右、鼻先の印は、中央。
PROBES = {
    "pillar_left": {"pixels": 180, "x10": 1138}, "pillar_right": {"pixels": 180, "x10": 2052},
    "mark_right": {"pixels": 300, "x10": 2119}, "mark_nose": {"pixels": 130, "x10": 1595},
}
SCENE = {
    "view": "chase", "sky": 21000, "track": 30000, "car": 2400, "paints": {"red": 900, "yellow": 0, "silver": 40}, "ink_inside": 3500, "ink_outside": 0,
    "stale": 0, "stale_ticks": 1, "probes": PROBES, "palette": PALETTE, "digest": 123456789,
}
# バンパーの、正しく写った絵。車は描かない。模型の右の印は、目の後ろ。
BUMPER_PROBES = {
    "pillar_left": {"pixels": 945, "x10": 660}, "pillar_right": {"pixels": 945, "x10": 2530},
    "mark_right": {"pixels": 0, "x10": 0}, "mark_nose": {"pixels": 5109, "x10": 1632},
}
BUMPER_SCENE = {**SCENE, "view": "bumper", "car": 0, "paints": {"red": 0, "yellow": 0, "silver": 0}, "probes": BUMPER_PROBES}


def checks_of(result, view=CHASE, budgets=None, want_palette=PALETTE, why="", names=scene_reference.SCENE_CHECKS, car=CAR, stale_max=STALE_MAX) -> list:
    """確かめの一覧。車と、裏画面の古さの上限は、見本の値を渡す。"""
    return scene_reference.scene_checks(result, view, BUDGETS if budgets is None else budgets, want_palette, why, names, car=car, stale_max=stale_max)


def scene(**values) -> dict:
    """結果（scene だけを持つ）。values で、scene の値を置き換える。"""
    return {"scene": {**SCENE, **values}}


def probes(**values) -> dict:
    """柱と印を、values（名 = (画素の数, 重心の x)）で置き換えた結果。"""
    return scene(probes={**PROBES, **{name: {"pixels": pixels, "x10": x10} for name, (pixels, x10) in values.items()}})


def failed(result, names=scene_reference.SCENE_CHECKS, want_palette=PALETTE, view=CHASE, **given) -> list:
    return [name for name, ok, _ in checks_of(result, view, want_palette=want_palette, names=names, **given) if not ok]


# --- 合っている場合 ---
@pytest.mark.parametrize("view, good", [(CHASE, SCENE), (BUMPER, BUMPER_SCENE)])
def test_scene_reference_good_scene_passes_every_check(view, good):
    checks = checks_of({"scene": good, "ticks": 120}, view)
    assert [name for name, _, _ in checks] == list(scene_reference.SCENE_CHECKS)
    assert list(scene_reference.SCENE_CHECKS) == ["view", "backdrop", "scene3d", "mirror", "palette", "scene_same", "back_ink", "back_live", "car_paint"]
    assert [name for name, ok, _ in checks if not ok] == []
    assert all(type(message) is str and message for _, _, message in checks)


# --- 視点 ---
def test_scene_reference_wants_are_kept_for_both_views_and_name_every_probe():
    # 期待の表は、道具の側に、1か所。どの視点も、4つの柱と印の全部について、側を決めておく。
    wants = scene_reference.VIEW_WANTS
    assert tuple(wants) == camera.VIEWS and all(tuple(want.sides) == scene_reference.PROBES for want in wants.values())
    assert [want.car for want in wants.values()] == [True, False]
    assert wants[CHASE].sides == {"pillar_left": "left", "pillar_right": "right", "mark_right": "right", "mark_nose": "center"}
    assert wants[BUMPER].sides == {"pillar_left": "left", "pillar_right": "right", "mark_right": "none", "mark_nose": "center"}


@pytest.mark.parametrize(
    "view, seen, names",
    [
        # 判定だけ、または、描くのも判定も、違う視点：結果の view が、道具の側の視点と違う。
        (BUMPER, SCENE, ["view", "scene3d", "mirror", "car_paint"]),  # バンパーの見本を、後方追従で描いて、後方追従と申告した
        (CHASE, BUMPER_SCENE, ["view", "scene3d", "mirror", "car_paint"]),
        # 申告だけは正しくて、絵が後方追従（描くものは、バンパー。車は無いが、模型の右の印が、目の前に写る）。
        (BUMPER, {**BUMPER_SCENE, "probes": PROBES}, ["mirror"]),
        # バンパーで、車を描いた。1画素でも、問題。
        (BUMPER, {**BUMPER_SCENE, "car": 1}, ["scene3d"]),
        (BUMPER, {**BUMPER_SCENE, "car": 5000}, ["scene3d"]),
        (BUMPER, {**BUMPER_SCENE, "car": None}, ["scene3d"]),  # 数えていない（0 とみなさない）
        (BUMPER, {**BUMPER_SCENE, "car": False}, ["scene3d"]),
        (BUMPER, {**BUMPER_SCENE, "track": 7999}, ["scene3d"]),
        # 右の印が、1画素でも写れば、問題。
        (BUMPER, {**BUMPER_SCENE, "probes": {**BUMPER_PROBES, "mark_right": {"pixels": 1, "x10": 2100}}}, ["mirror"]),
        (BUMPER, {**BUMPER_SCENE, "probes": {**BUMPER_PROBES, "mark_right": {"pixels": None, "x10": 0}}}, ["mirror"]),
        (BUMPER, {**BUMPER_SCENE, "probes": {name: value for name, value in BUMPER_PROBES.items() if name != "mark_right"}}, ["mirror"]),
        (BUMPER, {**BUMPER_SCENE, "probes": {**BUMPER_PROBES, "pillar_left": {"pixels": 945, "x10": 2530}}}, ["mirror"]),  # 鏡写し
        # 結果に、視点が無い（古い形）か、知らない名。
        (CHASE, {key: value for key, value in SCENE.items() if key != "view"}, ["view"]),
        (CHASE, {**SCENE, "view": "helicopter"}, ["view"]),
        (CHASE, {**SCENE, "view": None}, ["view"]),
        # 道具の側の視点が、知らない名。結果と同じ名でも、合格にしない（期待が無い）。
        ("helicopter", {**SCENE, "view": "helicopter"}, ["view", "scene3d", "mirror", "car_paint"]),
        (None, {**SCENE, "view": None}, ["view", "scene3d", "mirror", "car_paint"]),
    ],
)
def test_scene_reference_the_wants_come_from_the_view_the_tool_holds(view, seen, names):
    assert failed({"scene": seen}, view=view) == names


def test_scene_reference_the_view_has_no_default():
    with pytest.raises(TypeError):
        scene_reference.scene_checks({"scene": SCENE}, budgets=BUDGETS, want_palette=PALETTE)


def test_scene_reference_names_of_the_probes_come_from_the_shipped_code():
    # 柱と印の名は、出荷するコードの、部品の名。アプリが、結果の鍵に使う名と、道具が見る名が、同じ。
    assert scene_reference.PROBES == ("pillar_left", "pillar_right", "mark_right", "mark_nose")
    assert [part.name for part in camera.pillar_parts(camera.CarPose(0.0, 0.0, 0.0, 0.0, 0.0, 0.0))] + [part.name for part in car_shape.mark_parts()] == list(scene_reference.PROBES)
    assert scene_reference.CENTER_X10 == (SCREEN_W - 1) * 5 == 1595 and scene_reference.MAX_X10 == 3190


def test_scene_reference_a_subset_of_the_checks_can_be_asked_for():
    # 巡回の3Dの絵（2Dの描画命令を重ねず、周期の中の実描画も無い）では、back_ink と back_live だけを外す（NOT_FOR_SHOTS）。
    # scene_same は、渡した絵と、判定用の3枚目が同じことを見るので、巡回でも回す。
    assert scene_reference.NOT_FOR_SHOTS == ("back_ink", "back_live")
    names = tuple(name for name in scene_reference.SCENE_CHECKS if name not in scene_reference.NOT_FOR_SHOTS)
    assert names == ("view", "backdrop", "scene3d", "mirror", "palette", "scene_same", "car_paint")
    shot = {"scene": {**{key: value for key, value in SCENE.items() if key not in ("stale", "stale_ticks")}, "ink_inside": 0}}  # 巡回の結果には、stale が無い
    assert [name for name, _, _ in checks_of(shot, names=names)] == list(names)
    assert failed(shot, names) == [] and failed(shot) == ["back_ink", "back_live"]
    assert failed(scene(ink_outside=999), names) == ["scene_same"]
    with pytest.raises(ValueError):
        scene_reference.scene_checks(shot, CHASE, BUDGETS, PALETTE, "", ("backdrop", "mirorr"))


# --- 合わない場合。確かめごとに、その名で落ちる ---
@pytest.mark.parametrize(
    "result, names",
    [
        # 背景を写していない（空の色の画素が、無いか、少ない）。
        (scene(sky=0), ["backdrop"]),
        (scene(sky=4999), ["backdrop"]),
        (scene(sky=None), ["backdrop"]),
        (scene(sky=True), ["backdrop"]),  # 真偽の値は、数えた値でない
        (scene(sky=21000.0), ["backdrop"]),
        (scene(sky="21000"), ["backdrop"]),
        # コースを描いていない（車だけが描かれた絵）、車を描いていない、どちらも描いていない。
        (scene(track=0), ["scene3d"]),
        (scene(track=7999), ["scene3d"]),
        (scene(car=0), ["scene3d"]),
        (scene(car=299), ["scene3d"]),
        (scene(track=0, car=0), ["scene3d"]),
        (scene(track=None), ["scene3d"]),
        (scene(car=-5), ["scene3d"]),
        # パレットを当てていない（Pyxelの既定の色のまま）、1色だけ違う、数が違う。
        (scene(palette=[0x000000, 0x2B335F, 0x7E2072, 0x19959C] + PALETTE[4:]), ["palette"]),
        (scene(palette=PALETTE[:5] + [PALETTE[5] ^ 1] + PALETTE[6:]), ["palette"]),
        (scene(palette=PALETTE[:31]), ["palette"]),
        (scene(palette=PALETTE + [0]), ["palette"]),
        (scene(palette=list(reversed(PALETTE))), ["palette"]),
        (scene(palette=None), ["palette"]),
        (scene(palette=tuple(PALETTE)), ["palette"]),  # JSONから読んだ並びは、list
        (scene(palette=[float(color) for color in PALETTE]), ["palette"]),
        # ふだんの実描画が、判定と同じ3Dを描いていない（矩形の外に、違う画素がある）。
        (scene(ink_outside=1), ["scene_same"]),
        (scene(ink_outside=40000), ["scene_same"]),
        (scene(ink_outside=None), ["scene_same"]),
        (scene(ink_outside=False), ["scene_same"]),  # 真偽の値は、0 でない
        # 2Dの描画命令が、裏画面に描かれていない。
        (scene(ink_inside=0), ["back_ink"]),
        (scene(ink_inside=None), ["back_ink"]),
        (scene(ink_inside=True), ["back_ink"]),
        # 周期の中の実描画が、覚えた値と違う絵を描いている（1画素でも）、古すぎる（描かなくなった）、1度も描いていない。値が無い、形が違う。
        (scene(stale=1), ["back_live"]),
        (scene(stale=70000), ["back_live"]),
        (scene(stale=None, stale_ticks=None), ["back_live"]),
        (scene(stale=None), ["back_live"]),
        (scene(stale=False), ["back_live"]),
        (scene(stale=0.0), ["back_live"]),
        (scene(stale_ticks=4), ["back_live"]),
        (scene(stale_ticks=119), ["back_live"]),
        (scene(stale_ticks=None), ["back_live"]),
        (scene(stale_ticks=True), ["back_live"]),
        (scene(stale_ticks=1.0), ["back_live"]),
        (scene(stale_ticks=-1), ["back_live"]),
        # 上限ちょうどは、通る。
        (scene(stale_ticks=3), []),
        (scene(stale_ticks=0), []),
        # 選んだ車が、描かれていない：前の車の色がいちばん多い、同じ数、少なすぎる、どの色も無い。値が無い、色の並びが違う、形が違う。
        (scene(paints={"red": 0, "yellow": 1328, "silver": 0}), ["car_paint"]),
        (scene(paints={"red": 900, "yellow": 1328, "silver": 0}), ["car_paint"]),  # 2台が、重なって見えている
        (scene(paints={"red": 900, "yellow": 900, "silver": 0}), ["car_paint"]),
        (scene(paints={"red": 199, "yellow": 0, "silver": 0}), ["car_paint"]),
        (scene(paints={"red": 200, "yellow": 0, "silver": 199}), []),
        (scene(paints={"red": 0, "yellow": 0, "silver": 0}), ["car_paint"]),
        (scene(paints=None), ["car_paint"]),
        (scene(paints={}), ["car_paint"]),
        (scene(paints={"red": 900}), ["car_paint"]),  # 1色だけを数えれば、いつも、いちばん多い
        (scene(paints={"red": 900, "yellow": 0, "silver": 0, "blue": 0}), ["car_paint"]),
        (scene(paints={"red": 900, "yellow": None, "silver": 0}), ["car_paint"]),
        (scene(paints={"red": 900.0, "yellow": 0, "silver": 0}), ["car_paint"]),
        (scene(paints={"red": True, "yellow": 0, "silver": 0}), ["car_paint"]),
        # 合否に使わない値は、何でもよい。
        (scene(digest=0), []),
        (scene(digest=None), []),
    ],
)
def test_scene_reference_each_deviation_fails_under_its_own_name(result, names):
    assert failed(result) == names


@pytest.mark.parametrize(
    "result",
    [
        # 鏡写しの絵（z の反転を外した）。左の柱が右に、右の柱が左に写る。模型の右の印も、左に写る。
        probes(pillar_left=(180, 2052), pillar_right=(180, 1138), mark_right=(300, 1071)),
        # 車だけが鏡写し（模型にも、反転を掛けた）。柱は正しいが、模型の右の印が、左に写る。
        probes(mark_right=(300, 1071)),
        # 柱だけが鏡写し（柱の位置の計算に、右旋回が正の決まりが混ざった）。
        probes(pillar_left=(180, 2052), pillar_right=(180, 1138)),
        # 車の向きの符号が逆。模型の右の印が、中央へ寄り、鼻先の印が、横へ出る。
        probes(mark_right=(300, 1650), mark_nose=(130, 2300)),
        probes(mark_nose=(130, 1800)),  # 鼻先の印だけが、横へ出る
        probes(mark_nose=(130, 1390)),
        # 余裕（15画素）の内は、左右を決めたことにしない。
        probes(pillar_left=(180, 1500)),
        probes(pillar_left=(180, 1445)),  # 中央から、ちょうど15画素
        probes(pillar_right=(180, 1745)),
        probes(mark_right=(300, 1700)),
        # どれかの色が、写っていない（模型にも、頂点の順の入れ替えを掛けて、片面の板が裏を向いた。柱を作っていない）。
        probes(mark_right=(0, 0), mark_nose=(0, 0)),
        probes(pillar_left=(0, 0)),
        probes(pillar_right=(0, 2052)),
        probes(mark_nose=(0, 1595)),
        # 値の形が違う。
        probes(pillar_left=(True, 1138)),
        probes(pillar_left=(180, None)),
        probes(pillar_left=(180, 113.8)),
        probes(pillar_left=(180, -1)),
        probes(pillar_right=(180, 3191)),  # 画面の外
        scene(probes=None),
        scene(probes={}),
        scene(probes=[PROBES]),
        scene(probes={name: value for name, value in PROBES.items() if name != "mark_nose"}),
        scene(probes={**PROBES, "pillar_left": [180, 1138]}),
        scene(probes={**PROBES, "mark_left": {"pixels": 5, "x10": 100}}),  # 知らない名
    ],
)
def test_scene_reference_mirrored_or_missing_probes_fail_the_mirror_check(result):
    assert failed(result) == ["mirror"]


def test_scene_reference_probes_just_beyond_the_margin_pass():
    # 余裕は15画素。中央（159.5）から、15画素を超えて左（右）なら、左（右）に写っている。鼻先の印は、15画素の内。
    assert failed(probes(pillar_left=(1, 1444), pillar_right=(1, 1746), mark_right=(1, 1746), mark_nose=(1, 1445))) == []
    assert failed(probes(mark_nose=(1, 1745))) == [] and failed(probes(mark_nose=(1, 1746))) == ["mirror"]
    assert failed(probes(pillar_left=(1, 0), pillar_right=(1, 3190))) == []  # 画面の端
    # 余裕を変えると、線が動く。
    wide = {**BUDGETS, "scene_mirror_margin_px": 60}
    assert failed({"scene": SCENE}, budgets=wide) == ["mirror"]
    none = {**BUDGETS, "scene_mirror_margin_px": 0}
    assert failed(probes(pillar_left=(1, 1594), mark_nose=(1, 1595)), budgets=none) == []


def test_scene_reference_paint_follows_the_car_the_tool_asked_for_and_the_view():
    yellow = scene(paints={"red": 0, "yellow": 700, "silver": 0})
    assert failed(yellow, car=("tsubame", CAR[1])) == [] and failed(scene(), car=("tsubame", CAR[1])) == ["car_paint"]
    # 期待する車と色が無ければ、結果が何でも、合格にしない（渡していない、読めなかった、その id の車が無い）。
    for car in (None, ("kazane", None), ("no_such_car", CAR[1]), ("kazane", {})):
        assert failed(scene(), car=car) == ["car_paint"] and failed({"scene": BUMPER_SCENE}, view=BUMPER, car=car) == ["car_paint"]
    # 車を描かない視点では、どの色も、ちょうど0。
    assert failed({"scene": {**BUMPER_SCENE, "paints": {"red": 1, "yellow": 0, "silver": 0}}}, view=BUMPER) == ["car_paint"]
    message = dict((name, text) for name, _, text in checks_of(yellow))["car_paint"]
    assert "'kazane'" in message and "'red'" in message and "700" in message and "200" in message


def test_scene_reference_back_buffer_without_a_limit_does_not_pass():
    assert failed(scene(), stale_max=None) == ["back_live"] and failed(scene(stale_ticks=8), stale_max=8) == []
    assert scene_reference.FAST_STALE_TICKS == 2


@pytest.mark.parametrize("stats, start, ok", [
    ({"car": "kazane", "track": "test_loop"}, {"car": "kazane", "track": "test_loop", "options": {}}, True),
    ({"car": "tsubame", "track": "test_loop"}, {"car": "kazane", "track": "test_loop"}, False), ({"car": "kazane", "track": "akane_short"}, {"car": "kazane", "track": "test_loop"}, False),
    ({}, {"car": "kazane", "track": "test_loop"}, False), (None, None, False), ({"car": "kazane", "track": "test_loop"}, None, False), ({}, {}, False),
])
def test_scene_reference_scene_ids_are_those_the_world_used(stats, start, ok):
    seen, message = scene_reference.check_scene_ids({"scene_stats": stats, "start": start})
    assert seen is ok and message and scene_reference.check_scene_ids(None)[0] is False
    # リプレイで終わるはずの回は、開いているリプレイの要約（結果の replay）の id と照らす。どちらで見るかは、呼ぶ側が渡す（世界の値が無いからといって、黙って替えない）。
    ended = {"scene_stats": stats, "start": None, "replay": start}
    assert scene_reference.check_scene_ids(ended, "replay")[0] is ok and scene_reference.check_scene_ids(ended)[0] is False
    assert scene_reference.check_scene_ids({"scene_stats": stats, "start": start, "replay": None}, "replay")[0] is False


def test_scene_reference_messages_say_what_was_seen():
    seen = scene(sky=12, track=34, car=56, ink_outside=78, ink_inside=0, stale=65432, stale_ticks=987)
    by_name = {name: message for name, _, message in checks_of(seen)}
    assert "'chase'" in by_name["view"] and "'chase'" in dict((name, text) for name, _, text in checks_of(seen, BUMPER))["view"]
    assert "12" in by_name["backdrop"] and "5000" in by_name["backdrop"]
    assert "34" in by_name["scene3d"] and "56" in by_name["scene3d"] and "8000" in by_name["scene3d"] and "300" in by_name["scene3d"]
    assert "78" in by_name["scene_same"] and "0" in by_name["back_ink"]
    assert "65432" in by_name["back_live"] and "987" in by_name["back_live"] and "3 回以内" in by_name["back_live"]
    problems = scene_reference.probe_problems(probes(pillar_left=(180, 2052), mark_nose=(0, 0))["scene"], CHASE, 15)
    assert len(problems) == 2 and "pillar_left" in problems[0] and "+45.7" in problems[0] and "中央より左" in problems[0]
    assert "mark_nose" in problems[1] and "写っていない" in problems[1]
    assert scene_reference.probe_problems(SCENE, CHASE, 15) == [] == scene_reference.probe_problems(BUMPER_SCENE, BUMPER, 15)
    (problem,) = scene_reference.probe_problems({"probes": {**BUMPER_PROBES, "mark_right": {"pixels": 7, "x10": 2100}}}, BUMPER, 15)
    assert "mark_right" in problem and "写っている" in problem and "7" in problem
    wrong = PALETTE[:7] + [0] + PALETTE[8:]
    message = dict((name, text) for name, _, text in checks_of(scene(palette=wrong)))["palette"]
    assert "[7]" in message  # 違う番号


@pytest.mark.parametrize("result", [{}, {"ticks": 120}, {"scene": None}, {"scene": []}, {"scene": "scene"}, {"scene": {}}, None, [], "result"])
def test_scene_reference_result_without_the_scene_fails_every_check(result):
    # 古い形の結果（scene が無い）。何も見ずに通さない。
    assert failed(result) == list(scene_reference.SCENE_CHECKS)


def test_scene_reference_palette_that_could_not_be_read_never_passes():
    # 道具が、定義データのパレットを読めなかったら、アプリの申告が、どんな値でも、合格にしない。
    checks = checks_of({"scene": SCENE}, want_palette=None, why="（読めなかった：no such file）")
    assert [name for name, ok, _ in checks if not ok] == ["palette"]
    assert "読めなかった" in dict((name, message) for name, _, message in checks)["palette"]
    assert failed(scene(palette=None), want_palette=None) == ["palette"]


# --- 道具の値（下限と余裕） ---
def test_scene_reference_budgets_it_needs_are_named_and_checked():
    assert scene_reference.BUDGET_KEYS == (
        "scene_sky_min_px", "scene_track_min_px", "scene_car_min_px", "scene_paint_min_px", "scene_mirror_margin_px", "scene_stale_max_ticks", "scene_triangles_max",
    )
    assert scene_reference.missing_budgets(BUDGETS) == []
    assert scene_reference.missing_budgets({}) == list(scene_reference.BUDGET_KEYS)
    assert scene_reference.missing_budgets({**BUDGETS, "scene_car_min_px": 2.5}) == ["scene_car_min_px"]
    assert scene_reference.missing_budgets({**BUDGETS, "scene_sky_min_px": True, "scene_mirror_margin_px": -1}) == ["scene_sky_min_px", "scene_mirror_margin_px"]
    with pytest.raises(KeyError):  # 値が無いまま、判定しない（黙って、0 を下限にしない）
        scene_reference.scene_checks({"scene": SCENE}, CHASE, {}, PALETTE)


@pytest.mark.parametrize("most, ok", [(1, True), (9000, True), (9001, False), (0, False), (None, False), (True, False), (5000.0, False)])
def test_scene_reference_triangles_are_the_most_drawn_in_the_whole_run(most, ok):
    # 直近に描いた数（triangles_drawn）ではなく、その回の最大を見る。描いていない（0）、数えていない（無い）、も通さない。
    seen, message = scene_reference.check_triangles({"scene_stats": {"triangles_drawn": 100, "triangles_max": most}}, BUDGETS)
    assert seen is ok and repr(most) in message and "9000" in message


def test_scene_reference_triangles_of_a_result_without_the_scene_numbers_do_not_pass():
    assert [scene_reference.check_triangles(result, BUDGETS)[0] for result in ({}, {"scene_stats": None}, {"scene_stats": {"triangles_drawn": 100}}, None)] == [False] * 4


# --- 道具が、パレットを、定義データから自分で読む ---
def write(path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if type(value) is str else json.dumps(value), encoding="utf-8")


def test_scene_reference_reads_the_real_palette_by_itself_and_agrees_with_the_loader_of_the_app():
    colors, why = scene_reference.expected_palette()
    assert why == "" and colors == PALETTE and type(colors) is list and len(colors) == 32
    assert scene_reference.expected_palette(pack="extreme") == (PALETTE, "")  # 試験用データ（extreme）は、パレットを持たない
    assert scene_reference.PALETTES_TABLE == "palettes" and (ROOT / "clipping_point" / "data" / "palettes.json").is_file()


def test_scene_reference_reads_the_paints_of_the_cars_by_itself_and_agrees_with_the_loader_of_the_app(tmp_path):
    shipped, packed = data_files.load({}, None), data_files.load({data_files.PACK_ENV: "extreme"}, None)
    paints, why = scene_reference.expected_paints()
    assert why == "" and paints == {"kazane": "red", "tsubame": "yellow", "shirogane": "silver", "arashi": "blue"}
    assert paints == {ident: shipped.entry("cars", ident)["shape"]["paint"] for ident in shipped.ids("cars")}
    # 重ねた試験用データの車も入る（同じ id は、差し替え）。
    assert scene_reference.expected_paints("extreme")[0] == {ident: packed.entry("cars", ident)["shape"]["paint"] for ident in packed.ids("cars")}
    missing, why = scene_reference.expected_paints(None, tmp_path, tmp_path)
    assert missing is None and "cars.json" in why
    write(tmp_path / "cars.json", {"cars": [{"id": "plain"}]})  # 形（shape）の無い車
    assert scene_reference.expected_paints(None, tmp_path, tmp_path)[0] is None


def test_scene_reference_palette_of_a_pack_replaces_the_same_id(tmp_path):
    data, packs = tmp_path / "data", tmp_path / "testpacks"
    write(data / "palettes.json", {"_notes": {}, "palettes": [{"id": "evening", "colors": [1, 2, 3]}, {"id": "noon", "colors": [4, 5, 6]}]})
    write(packs / "night" / "palettes.json", {"palettes": [{"id": "evening", "colors": [7, 8, 9]}, {"id": "dawn", "colors": [10]}]})
    write(packs / "plain" / "cars.json", {"cars": []})
    assert scene_reference.expected_palette("evening", None, data, packs) == ([1, 2, 3], "")
    assert scene_reference.expected_palette("noon", None, data, packs) == ([4, 5, 6], "")
    assert scene_reference.expected_palette("evening", "night", data, packs) == ([7, 8, 9], "")  # 同じ id は、差し替え
    assert scene_reference.expected_palette("noon", "night", data, packs) == ([4, 5, 6], "")  # 重ねなかった項目は、そのまま
    assert scene_reference.expected_palette("dawn", "night", data, packs) == ([10], "")  # 新しい id は、足す
    assert scene_reference.expected_palette("evening", "plain", data, packs) == ([1, 2, 3], "")  # パレットを持たない試験用データ


@pytest.mark.parametrize("content", [b"{", b"[1]", b'{"palettes": 5}', b'{"palettes": [5]}', b'{"palettes": [{"id": "evening"}]}', b'{"palette": []}', b"\xff\xfe"])
def test_scene_reference_palette_file_it_cannot_read_gives_no_colours_and_a_reason(tmp_path, content):
    data = tmp_path / "data"
    data.mkdir()
    (data / "palettes.json").write_bytes(content)
    colors, why = scene_reference.expected_palette("evening", None, data, tmp_path / "testpacks")
    assert colors is None and "palettes.json" in why


def test_scene_reference_missing_palette_file_or_id_gives_no_colours_and_a_reason(tmp_path):
    colors, why = scene_reference.expected_palette("evening", None, tmp_path / "no_such_data", tmp_path / "testpacks")
    assert colors is None and "palettes.json" in why
    write(tmp_path / "data" / "palettes.json", {"palettes": [{"id": "noon", "colors": [1]}]})
    colors, why = scene_reference.expected_palette("evening", None, tmp_path / "data", tmp_path / "testpacks")
    assert colors is None and "evening" in why


# --- 最後の1行に出す値 ---
def test_scene_reference_words_for_the_last_line():
    assert scene_reference.scene_words({"scene": SCENE}) == (
        "view=chase sky=21000 track=30000 car=2400 paints=red:900,yellow:0,silver:40 ink=3500/0 stale=0 stale_ticks=1 digest=123456789"
    )
    assert scene_reference.scene_words({}) == "view=None sky=None track=None car=None paints=None ink=None/None stale=None stale_ticks=None digest=None"


def test_scene_reference_words_for_the_probes():
    # 柱と印は、「名:画素の数@重心の x（画素）」を、決まった順に並べる。字の間に、空白を入れない（最後の1行の語になる）。
    words = scene_reference.probe_words({"scene": SCENE})
    assert words == "pillar_left:180@113.8,pillar_right:180@205.2,mark_right:300@211.9,mark_nose:130@159.5"
    assert " " not in words
    assert scene_reference.probe_words({}) == "pillar_left:None@None,pillar_right:None@None,mark_right:None@None,mark_nose:None@None"
    assert scene_reference.probe_words(probes(mark_nose=(0, 0))).endswith("mark_nose:0@0.0")


def test_scene_reference_words_for_the_measured_times_and_the_scene_numbers():
    # 処理時間の要約は「平均/95%点/最大」。判定には、使わない（出すだけ）。
    perf = {
        "update_ms_mean": 0.07, "update_ms_p95": 0.11, "update_ms_max": 0.9, "render_ms_mean": 2.5, "render_ms_p95": 3.4, "render_ms_max": 5.9,
        "cycles_over_tick": 0,
    }
    assert scene_reference.perf_words({"perf": perf}) == "update_ms=0.07/0.11/0.9 render_ms=2.5/3.4/5.9 cycles_over_tick=0"
    assert scene_reference.perf_words({}) == "update_ms=None/None/None render_ms=None/None/None cycles_over_tick=None"
    assert scene_reference.perf_words({"perf": None}) == scene_reference.perf_words(None)
    stats = {"triangles_drawn": 2972, "triangles_max": 3890, "build_ms": 9.4, "mesh_ms": 2.5, "car_ms": 1.1, "boot_ms": 131.2, "page_ms": None, "data_ms": 21.4, "chunks": 12}
    assert scene_reference.stats_words({"scene_stats": stats}) == "triangles=2972 triangles_max=3890 build_ms=9.4 mesh_ms=2.5 car_ms=1.1 boot_ms=131.2 page_ms=None data_ms=21.4"
    assert scene_reference.stats_words({}) == "triangles=None triangles_max=None build_ms=None mesh_ms=None car_ms=None boot_ms=None page_ms=None data_ms=None"
    for words in (scene_reference.perf_words({"perf": perf}), scene_reference.stats_words({"scene_stats": stats})):
        assert all("=" in word for word in words.split())  # どの語も「名=値」（道具が、頭に筋書きの名を付けて並べる）
