"""3Dの絵の参照。判定用の実描画の結果（結果の scene）の確かめと、道具が、パレットを定義データから自分で読む所。

tools/run.py、tools/tour.py、tools/web_smoke.py が使う。同じ判定を、道具ごとに書かない。pyxel は読み込まない。
アプリは、検証の口があるときだけ、結果を書く直前に、裏画面とは別の絵へ4枚描いて、画素を数え、結果の scene に入れる。
  scene = {
    "view"         描いた視点の名（cp_core/camera.py の VIEWS。chase か bumper）
    "sky"          1枚目（背景と地面）の、空の役割の色の画素の数
    "track"        1枚目と、2枚目（1枚目＋コース）の、違う画素の数（コースの画素。地面は、1枚目に入れるので、含まない）
    "car"          2枚目と、3枚目（その視点で、ふだん描くもの。後方追従なら、2枚目＋車）の、違う画素の数（車の画素）
    "paints"       車の画素の中の、車体の色ごとの画素の数 {色の役割の名: 数}。色は、定義データの車の全部の、車体の色（shape の paint）
    "ink_inside"   裏画面（3Dと2D）と、3枚目の、違う画素のうち、2Dの描画命令の矩形の内の数
    "ink_outside"  同じく、矩形の外の数
    "stale"        残っていた裏画面（周期の中の実描画が、直近に描いた絵）と、その実描画が覚えていた値（視点、車の姿勢と見た目、見せた車、2Dの描画命令）で
                   もう1度描いた絵の、違う画素の数。1度も描いていなければ null
    "stale_ticks"  その実描画が、結果を書く時から、何回前の更新の後のものか。1度も描いていなければ null
                   この2つは、アプリの結果にだけ入る（巡回の3Dの絵には、周期の中の実描画が無いので、入らない）
    "probes"      4枚目（柱と印だけ）の、柱と印ごとの {"pixels": 画素の数, "x10": 重心の x（0.1画素の単位）}。名は PROBES
    "palette"      当てたパレットを読み戻した32色（0xRRGGBB の整数）
    "digest"       3枚目の画素の要約値（デスクトップ版とブラウザ版の絵の違いを、報告に書くための値。合否には、使わない）
  }
  値は、視点の名のほかは、どれも整数（bool と小数は、受けない）。3Dの絵の無い画面（メニューなど）で終わった回では、scene は null（どの確かめも、合格にしない）。
期待は、視点ごとに違う（VIEW_WANTS）。どの視点の期待で見るかは、呼ぶ側（道具）が、名で渡す（既定は無い）：run と web-smoke は、後方追従
（run の、画面を進める筋書きだけは、筋書きの scene_view：走行の視点か、リプレイのカメラ）、tour は、見本の視点の欄。結果の view では、引かない（結果の申告だけで引くと、バンパーの見本を、描くのも判定も後方追従で行った絵を、通す）。
確かめ（SCENE_CHECKS）：
  view        結果の view が、道具の側の視点と同じ（知らない視点の名は、通さない）
  backdrop    sky が、下限以上（背景を写していない絵を、通さない）
  scene3d     track が、下限以上。car は、後方追従なら、下限以上、バンパーなら、ちょうど0（車だけが描かれた絵、コースだけの絵、
              バンパーなのに車が描かれた絵を、通さない）
  mirror      柱と印が、視点ごとに決めた側に写っている。左の柱の重心が、画面の中央より左、右の柱の重心が、右、鼻先の印の重心が、中央の近く
              （どれも、画素が1つ以上。余裕つき）。模型の右の印は、後方追従なら、右、バンパーなら、写っていない（目より後ろにあるので、
              画素が0）。鏡写しの絵と、車だけが鏡写しの絵、車の後ろから描いたバンパーの絵を、通さない
  palette     palette が、道具が定義データから自分で読んだ32色と同じ（パレットを当てていない絵を、通さない）
  scene_same  ink_outside が 0（ふだんの実描画が、判定と同じ3Dを描いている）
  back_ink    ink_inside が 1 以上（2Dの描画命令が、裏画面に描かれている）
  back_live   stale が 0 で、stale_ticks が、呼ぶ側の渡す上限以下（周期の中の実描画が、裏画面へ、覚えた値のとおりに描いている。scene_same と back_ink は、
              結果を書く直前に描き直した絵を見るので、周期の中で1度も描かない、途中から描かない、別の姿勢か視点で描く、を通す）。上限は、道具 run の
              速い経路が FAST_STALE_TICKS（間引きの決まりから、多くて2）、本番と同じ経路とブラウザ版は、環境の抜けがあるので、道具の値（BUDGET_STALE）
  car_paint   車の写る視点なら、期待する車の色（道具が、定義データの車の paint を自分で読む）が、paints の中で、いちばん多く、下限以上。
              車の写らない視点なら、どの色も、ちょうど0。前の車のままの絵を、通さない。2台とも見えている絵は、前の車が、比べる2枚の両方に写って、
              差に出ないので、ここでは見えない（tests/test_render.py が見る）
巡回の3Dの絵（2Dの描画命令を重ねず、周期の中の実描画も無い）では、back_ink と back_live を外す（NOT_FOR_SHOTS）。scene_same は、回す。
場面の車とコースの id（check_scene_ids）は、結果の scene_stats の car と track を、世界が使った id（結果の start。リプレイで終わるはずの回は、結果の replay）と照らす。
三角形の数（check_triangles）は、結果の scene ではなく、scene_stats の triangles_max（その回の実描画の中で、いちばん多かった数）を、上限と照らす。
見るのは道具 run だけ（数は、時計にも環境にも頼らないので、ブラウザ版では見ない）。見えない塊を隠していない絵を、通さない。
下限、上限、余裕は tools/budgets.json（BUDGET_KEYS）。値は、実測してから置く。
柱と印の名は、出荷するコード（cp_core/camera.py と cp_core/car_shape.py）から引く。画面の幅は cp_ui/canvas.py。
"""
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from _common import APP

if str(APP) not in sys.path:
    sys.path.append(str(APP))  # cp_core と cp_ui を読む。後ろに足す（標準ライブラリの名前を隠さないように）

import data_reference  # noqa: E402
from cp_core import camera, car_shape, datadefs, palette  # noqa: E402 - pyxel を読み込まないモジュール
from cp_ui.canvas import SCREEN_W  # noqa: E402

SCENE_CHECKS = ("view", "backdrop", "scene3d", "mirror", "palette", "scene_same", "back_ink", "back_live", "car_paint")  # 結果の scene の確かめの名
NOT_FOR_SHOTS = ("back_ink", "back_live")  # 巡回の3Dの絵では、回さない確かめ（2Dの描画命令の画素と、周期の中の実描画）
# 柱と印の名（結果の scene の probes の鍵）。左の柱、右の柱、模型の右の印、鼻先の印。
PROBES = (camera.PILLAR_LEFT, camera.PILLAR_RIGHT, car_shape.MARK_RIGHT, car_shape.MARK_NOSE)
LEFT_OF_CENTER, RIGHT_OF_CENTER, NEAR_CENTER, NOT_SEEN = "left", "right", "center", "none"
SIDE_WORDS = {LEFT_OF_CENTER: "中央より左", RIGHT_OF_CENTER: "中央より右", NEAR_CENTER: "中央の近く"}


@dataclass(frozen=True)
class ViewWant:
    """視点1つの、絵の期待。"""

    car: bool  # 車が写るか。写るなら、車の画素は、下限以上。写らないなら、ちょうど0
    sides: dict  # 柱と印の名 → 写るはずの側（NOT_SEEN なら、画素が0）


# 視点ごとの期待（道具の側の、ここの1か所）。場面の側の表（cp_app/render.py の VIEW_LAYERS）からは、引かない（同じ誤りを、通すため）。
VIEW_WANTS = {
    camera.CHASE: ViewWant(True, {
        camera.PILLAR_LEFT: LEFT_OF_CENTER, camera.PILLAR_RIGHT: RIGHT_OF_CENTER,
        car_shape.MARK_RIGHT: RIGHT_OF_CENTER, car_shape.MARK_NOSE: NEAR_CENTER,
    }),
    # バンパーの目は、車の中心から前方1.6 m。模型の右の印（車の中心の真横）は、目の後ろ。
    camera.BUMPER: ViewWant(False, {
        camera.PILLAR_LEFT: LEFT_OF_CENTER, camera.PILLAR_RIGHT: RIGHT_OF_CENTER,
        car_shape.MARK_RIGHT: NOT_SEEN, car_shape.MARK_NOSE: NEAR_CENTER,
    }),
}
CENTER_X10 = (SCREEN_W - 1) * 5  # 画面の中央の x（0.1画素の単位。画素の番号は 0〜幅−1）
MAX_X10 = (SCREEN_W - 1) * 10  # 重心の x の上限（0.1画素の単位）
BUDGET_SKY, BUDGET_TRACK, BUDGET_CAR = "scene_sky_min_px", "scene_track_min_px", "scene_car_min_px"  # 空、コース、車の画素の下限
BUDGET_PAINT = "scene_paint_min_px"  # 車の画素の中の、その車の色の画素の下限
BUDGET_MIRROR = "scene_mirror_margin_px"  # 柱と印の重心の、中央からの余裕（画素）
BUDGET_STALE = "scene_stale_max_ticks"  # 本番と同じ経路とブラウザ版で、残っていた裏画面が、何回前の更新のものまでよいか
BUDGET_TRIANGLES = "scene_triangles_max"  # 1回の実描画で描く、三角形の数の上限
BUDGET_KEYS = (BUDGET_SKY, BUDGET_TRACK, BUDGET_CAR, BUDGET_PAINT, BUDGET_MIRROR, BUDGET_STALE, BUDGET_TRIANGLES)  # tools/budgets.json の鍵
FAST_STALE_TICKS = 2  # 道具 run の速い経路で、残っていた裏画面が、何回前の更新のものまでよいか（毎秒30回の間引きは、2 tickに1度は描く。描く呼び出しは、更新のたびに来る）
PALETTES_TABLE, CARS_TABLE = "palettes", "cars"  # パレットと車の、定義データの表の名（ファイルの名は、これに .json）


def missing_budgets(budgets: dict) -> list:
    """tools/budgets.json に無いか、0以上の整数でない、下限と余裕の鍵。空なら、判定できる。"""
    return [key for key in BUDGET_KEYS if type(budgets.get(key)) is not int or budgets[key] < 0]


def _read_table(table: str, take, pack, data_dir, packs_root) -> tuple:
    """道具が、定義データの表1つのファイルを自分で読む。返すのは ({項目の id: take(項目)}, 読めなかった理由)。読めなければ、辞書は None。

    アプリの読み込み（読み込み検査）は通さない（標準のJSONの読みだけ）。pack は、重ねた試験用データの名（無ければ None）。
    試験用データに同じ表のファイルがあれば、同じ id の項目を差し替え、新しい id を足す（アプリの重ね方と同じ）。
    """
    found = {}
    directories = [Path(data_dir)] + ([] if pack is None else [Path(packs_root) / pack])
    for index, directory in enumerate(directories):
        path = directory / f"{table}{datadefs.SUFFIX}"
        if index and not path.is_file():
            continue  # 試験用データは、その表を持たなくてよい
        try:
            for entry in json.loads(path.read_text(encoding="utf-8"))[table]:
                found[str(entry[datadefs.ID_KEY])] = take(entry)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return None, f"{path}: {type(exc).__name__}: {exc}"
    return found, ""


def expected_palette(palette_id: str = palette.EVENING, pack=None, data_dir=data_reference.DATA_DIR, packs_root=data_reference.PACKS_ROOT) -> tuple:
    """道具が、パレットの定義データのファイルを自分で読んで取った32色。返すのは (色の並び, 読めなかった理由)。読めなければ、並びは None。"""
    found, why = _read_table(PALETTES_TABLE, lambda entry: list(entry["colors"]), pack, data_dir, packs_root)
    if found is None:
        return None, why
    if palette_id not in found:
        return None, f"{PALETTES_TABLE}{datadefs.SUFFIX} に、id が {palette_id!r} のパレットが無い"
    return found[palette_id], ""


def expected_paints(pack=None, data_dir=data_reference.DATA_DIR, packs_root=data_reference.PACKS_ROOT) -> tuple:
    """道具が、車の定義データのファイルを自分で読んで取った、車体の色。返すのは ({車の id: 色の役割の名}, 読めなかった理由)。読めなければ、辞書は None。"""
    return _read_table(CARS_TABLE, lambda entry: str(entry["shape"]["paint"]), pack, data_dir, packs_root)


def _scene(result) -> dict:
    """結果の scene。辞書でなければ、空の辞書（どの確かめも、合格にしない）。"""
    scene = result.get("scene") if isinstance(result, dict) else None
    return scene if isinstance(scene, dict) else {}


def _count(value) -> bool:
    """0以上の整数か。bool と小数は、数えた値でない。"""
    return type(value) is int and value >= 0


def check_view(scene: dict, view: str) -> tuple:
    """結果の視点の名が、道具の側の視点 view と同じか。view が、期待の表に無い名なら、合格にしない。返すのは (合っているか, 合わないときの文)。"""
    seen = scene.get("view")
    return view in VIEW_WANTS and seen == view, f"視点が違う（結果は {seen!r}、道具の側は {view!r}。知っている視点は {list(VIEW_WANTS)}）"


def check_backdrop(scene: dict, budgets: dict) -> tuple:
    """空の画素が、下限以上か。"""
    sky, low = scene.get("sky"), budgets[BUDGET_SKY]
    return _count(sky) and sky >= low, f"背景が写っていない（空の役割の色の画素が {sky!r}。{low} 以上のはず）"


def check_scene3d(scene: dict, view: str, budgets: dict) -> tuple:
    """コースの画素が、下限以上か。車の画素が、車の写る視点なら、下限以上、写らない視点なら、ちょうど0か。知らない視点は、合格にしない。"""
    track, car, want = scene.get("track"), scene.get("car"), VIEW_WANTS.get(view)
    if want is None:
        return False, f"知らない視点 {view!r} の、3Dの期待は、無い"
    track_low, car_low = budgets[BUDGET_TRACK], budgets[BUDGET_CAR]
    ok = _count(track) and track >= track_low and _count(car) and (car >= car_low if want.car else car == 0)
    car_words = f"{car_low} 以上のはず" if want.car else "0 のはず。この視点では、車を描かない"
    return ok, f"3Dの絵が違う（コースの画素が {track!r}（{track_low} 以上のはず）、車の画素が {car!r}（{car_words}））"


def probe_problems(scene: dict, view: str, margin_px: int) -> list:
    """柱と印の、合わない所の文の一覧。空なら、左右と前後が、正しく写っている。

    写るはずの側は、視点 view の期待（VIEW_WANTS の sides）。どの色も、画素が1つ以上。左なら、重心が、中央より margin_px を超えて左。右なら、
    margin_px を超えて右。中央の近くなら、中央から margin_px の内。写らないはずの物は、画素が、ちょうど0。知らない視点は、それを問題にする。
    """
    if view not in VIEW_WANTS:
        return [f"知らない視点 {view!r} の、柱と印の期待は、無い"]
    probes = scene.get("probes") if isinstance(scene.get("probes"), dict) else {}
    margin10 = margin_px * 10
    problems = []
    for name in PROBES:
        side = VIEW_WANTS[view].sides[name]
        seen = probes.get(name) if isinstance(probes.get(name), dict) else {}
        pixels, x10 = seen.get("pixels"), seen.get("x10")
        if side == NOT_SEEN:
            if type(pixels) is not int or pixels != 0:
                problems.append(f"{name} が写っている（画素が {pixels!r}。この視点では、0 のはず）")
            continue
        if not _count(pixels) or pixels < 1:
            problems.append(f"{name} が写っていない（画素が {pixels!r}）")
            continue
        if not _count(x10) or x10 > MAX_X10:
            problems.append(f"{name} の重心の x が {x10!r}（0.1画素の単位で 0〜{MAX_X10} のはず）")
            continue
        offset10 = x10 - CENTER_X10
        placed = offset10 < -margin10 if side == LEFT_OF_CENTER else offset10 > margin10 if side == RIGHT_OF_CENTER else -margin10 <= offset10 <= margin10
        if not placed:
            problems.append(f"{name} の重心が、中央から {offset10 / 10:+.1f} 画素（{SIDE_WORDS[side]}のはず。余裕 {margin_px} 画素）")
    strange = sorted(str(name) for name in probes if name not in PROBES)
    if strange:
        problems.append(f"知らない名の柱か印がある：{strange}")
    return problems


def check_mirror(scene: dict, view: str, budgets: dict) -> tuple:
    """左右と前後が、正しく写っているか（柱と印の重心）。"""
    problems = probe_problems(scene, view, budgets[BUDGET_MIRROR])
    return not problems, "左右か前後が、正しく写っていない：" + "。".join(problems)


def check_palette(scene: dict, want_palette, why: str = "") -> tuple:
    """読み戻した32色が、道具が定義データから自分で読んだ32色と同じか。want_palette が None（読めなかった）なら、合格にしない。"""
    seen = scene.get("palette")
    listed = type(seen) is list and all(type(color) is int for color in seen)
    ok = want_palette is not None and listed and seen == list(want_palette)
    where = [index for index in range(palette.COLOR_COUNT) if listed and want_palette is not None and seen[index:index + 1] != list(want_palette)[index:index + 1]]
    return ok, f"当てたパレットが、定義データと違う（読み戻した色は {seen!r}。違う番号は {where}）{why}"


def check_scene_same(scene: dict) -> tuple:
    """ふだんの実描画が、判定と同じ3Dを描いているか（2Dの描画命令の矩形の外の、違う画素が0）。"""
    outside = scene.get("ink_outside")
    return _count(outside) and outside == 0, f"ふだんの実描画の3Dが、判定用の実描画と違う（2Dの描画命令の矩形の外の、違う画素が {outside!r}。0 のはず）"


def check_back_ink(scene: dict) -> tuple:
    """2Dの描画命令が、裏画面に描かれているか（矩形の内の、違う画素が1以上）。"""
    inside = scene.get("ink_inside")
    return _count(inside) and inside >= 1, f"2Dの描画命令が、裏画面に描かれていない（矩形の内の、違う画素が {inside!r}。1 以上のはず）"


def check_back_live(scene: dict, stale_max) -> tuple:
    """周期の中の実描画が、裏画面へ、覚えた値のとおりに描いているか（もう1度描いた絵と、1画素も違わない）。それが、stale_max 回前までの更新のものか。

    stale_max が None（呼ぶ側が、渡していない）なら、合格にしない。
    """
    stale, ticks = scene.get("stale"), scene.get("stale_ticks")
    ok = _count(stale) and stale == 0 and _count(ticks) and stale_max is not None and ticks <= stale_max
    return ok, (
        f"周期の中の実描画が、裏画面へ描いていないか、覚えた値と違う絵を描いている（もう1度描いた絵との、違う画素が {stale!r}（0 のはず）、"
        f"その実描画が {ticks!r} 回前の更新のもの（{stale_max!r} 回以内のはず））"
    )


def check_car_paint(scene: dict, view: str, car, budgets: dict) -> tuple:
    """選んだ車が、描かれているか（車の画素の中で、その車の色が、いちばん多く、下限以上）。車の写らない視点なら、どの色も0。

    car は (期待する車の id, 道具が自分で読んだ {車の id: 車体の色})。None か、色を読めなかったか、その id の車が無ければ、合格にしない。
    数えた色の並びが、道具の読んだ車の色の全部と違うときも、合格にしない（1色だけを数えて、いちばん多い、を通さない）。
    """
    car_id, paints = car if car is not None else (None, None)
    seen, want, low = scene.get("paints"), VIEW_WANTS.get(view), budgets[BUDGET_PAINT]
    paint = (paints or {}).get(car_id)
    counted = isinstance(seen, dict) and paint is not None and set(seen) == set(paints.values()) and all(_count(count) for count in seen.values())
    if want is None or not counted:
        ok = False
    elif want.car:
        ok = seen[paint] >= low and all(count < seen[paint] for name, count in seen.items() if name != paint)
    else:
        ok = not any(seen.values())
    wanted = f"{paint!r} がいちばん多く、{low} 以上のはず" if want is None or want.car else "どれも 0 のはず。この視点では、車を描かない"
    return ok, f"選んだ車（{car_id!r}）が、描かれていない（車の画素の中の、車体の色ごとの数が {seen!r}。{wanted}）"


def check_scene_ids(result, source: str = "start") -> tuple:
    """場面が見せている車とコースの id（結果の scene_stats の car と track）が、映している物のもの（結果の source）と同じか。その値が無ければ、合格にしない。

    source は、世界なら start（世界が使ったもの）、リプレイで終わるはずの回なら replay（再生している物）。どちらで終わるはずかは、道具の側が知っている（結果からは、選ばない）。
    """
    stats, shown = ((result.get(key) if isinstance(result, dict) and isinstance(result.get(key), dict) else {}) for key in ("scene_stats", source))
    seen, want = (stats.get("car"), stats.get("track")), (shown.get("car"), shown.get("track"))
    return None not in want and seen == want, f"3Dの場面の車とコースが {seen!r}（結果の {source} では {want!r}）"


def check_triangles(result: dict, budgets: dict) -> tuple:
    """1回の実描画で描いた三角形の数の最大（結果の scene_stats の triangles_max）が、1以上、上限以下か。"""
    stats = result.get("scene_stats") if isinstance(result, dict) and isinstance(result.get("scene_stats"), dict) else {}
    most, high = stats.get("triangles_max"), budgets[BUDGET_TRIANGLES]
    return _count(most) and 1 <= most <= high, f"描いた三角形の数の最大が {most!r}（1〜{high} のはず。見えない塊を隠していないか、メッシュが細かくなった）"


def scene_checks(result: dict, view: str, budgets: dict, want_palette, why: str = "", names=SCENE_CHECKS, *, car=None, stale_max=None) -> list:
    """結果の scene の確かめ。返すのは [(名前, 合っているか, 合わないときの文)]。並びは names の順。

    view は、道具の側の視点の名（期待を引く。既定は無い。知らない名は、合格にしない）。
    budgets は、道具の値（tools/budgets.json。BUDGET_KEYS が要る。無ければ KeyError。先に missing_budgets で見る）。
    want_palette は、道具が自分で読んだ32色（expected_palette。読めなかったら None。合格にしない）。why は、読めなかった理由。
    car は、確かめ car_paint に使う (期待する車の id, expected_paints() の辞書)。stale_max は、確かめ back_live に使う、何回前の更新のものまでよいか。
    どちらも、渡さずにその確かめを回すと、合格にしない。
    names は、回す確かめ（既定は、全部。巡回の3Dの絵では、NOT_FOR_SHOTS の2つだけを外す。scene_same は、渡した絵と3枚目が
    同じことを見るので、残す）。知らない名は ValueError。
    """
    strange = [name for name in names if name not in SCENE_CHECKS]
    if strange:
        raise ValueError(f"unknown scene checks: {strange}")
    scene = _scene(result)
    checks = {
        "view": lambda: check_view(scene, view),
        "backdrop": lambda: check_backdrop(scene, budgets),
        "scene3d": lambda: check_scene3d(scene, view, budgets),
        "mirror": lambda: check_mirror(scene, view, budgets),
        "palette": lambda: check_palette(scene, want_palette, why),
        "scene_same": lambda: check_scene_same(scene),
        "back_ink": lambda: check_back_ink(scene),
        "back_live": lambda: check_back_live(scene, stale_max),
        "car_paint": lambda: check_car_paint(scene, view, car, budgets),
    }
    return [(name, *checks[name]()) for name in names]


def probe_words(result: dict) -> str:
    """件ごとの行に出す、柱と印の値。「名:画素の数@重心の x（画素）」を、PROBES の順に、コンマで並べる。"""
    scene = _scene(result)
    probes = scene.get("probes") if isinstance(scene.get("probes"), dict) else {}
    words = []
    for name in PROBES:
        seen = probes.get(name) if isinstance(probes.get(name), dict) else {}
        x10 = seen.get("x10")
        words.append(f"{name}:{seen.get('pixels')}@{x10 / 10 if type(x10) is int else x10}")
    return ",".join(words)


def perf_words(result: dict) -> str:
    """最後の1行に出す、処理時間の要約（結果の perf。更新1回と実描画1回の、平均/95%点/最大。ms）と、
    実描画のある周期が、1 tickの長さを超えた回数。判定には、使わない（線の判定は、ブラウザ版の煙テスト）。"""
    perf = result.get("perf") if isinstance(result, dict) and isinstance(result.get("perf"), dict) else {}
    update = "/".join(str(perf.get(f"update_ms_{part}")) for part in ("mean", "p95", "max"))
    render = "/".join(str(perf.get(f"render_ms_{part}")) for part in ("mean", "p95", "max"))
    return f"update_ms={update} render_ms={render} cycles_over_tick={perf.get('cycles_over_tick')}"


def stats_words(result: dict) -> str:
    """最後の1行に出す、場面の数（結果の scene_stats。直近に描いた三角形の数と、その回の最大、場面を組む時間、メッシュを作る時間、直近に作った車1台の
    時間、起動にかかった時間、定義データを読む時間。ms）。ここでは、判定しない（三角形の線は check_triangles、data_ms の線は、ブラウザ版の煙テストが、
    開いたページの最小で見る）。"""
    stats = result.get("scene_stats") if isinstance(result, dict) and isinstance(result.get("scene_stats"), dict) else {}
    return (
        f"triangles={stats.get('triangles_drawn')} triangles_max={stats.get('triangles_max')} build_ms={stats.get('build_ms')} mesh_ms={stats.get('mesh_ms')} "
        f"car_ms={stats.get('car_ms')} boot_ms={stats.get('boot_ms')} page_ms={stats.get('page_ms')} data_ms={stats.get('data_ms')}"
    )


def scene_words(result: dict) -> str:
    """最後の1行に出す、結果の scene の値（視点、空、コース、車の画素。車体の色ごとの画素。矩形の内と外の違う画素。残っていた裏画面の、もう1度描いた絵との
    違う画素と、何回前の更新のものか。3枚目の画素の要約値）。"""
    scene = _scene(result)
    paints = scene.get("paints") if isinstance(scene.get("paints"), dict) else {}
    return (
        f"view={scene.get('view')} sky={scene.get('sky')} track={scene.get('track')} car={scene.get('car')} "
        f"paints={','.join(f'{name}:{count}' for name, count in paints.items()) or None} "
        f"ink={scene.get('ink_inside')}/{scene.get('ink_outside')} stale={scene.get('stale')} stale_ticks={scene.get('stale_ticks')} digest={scene.get('digest')}"
    )
