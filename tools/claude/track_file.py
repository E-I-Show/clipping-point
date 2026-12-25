"""コースの定義データのファイル（tracks/<id>.json）を組み立てて、書く、照らす。作業用のスクリプト（単独では回さない）。

使うのは make_akane.py と make_test_loop.py。2つのコースで同じ値（表の刻み、路面の種類、壁、メッシュの寸法）と、その注は、ここの1か所に持つ。
ファイルの形：上の鍵は1行に1つ。_notes、control_points、sides、corners、scenery は1行に1件、ideal の offsets_m は1行に OFFSETS_PER_LINE 個。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # tools/ を読めるようにする

import ideal_bake  # noqa: E402
from _common import FAIL, INCOMPLETE, OK, ROOT, finish  # noqa: E402

TRACKS_DIR = "clipping_point/data/tracks"  # 出荷するコースのファイルの置き場（リポジトリの根から）
NOTES_KEY = "_notes"
ROWS_KEYS = ("control_points", "sides", "corners", "scenery")  # 1行に1件で書く並び
OFFSETS_PER_LINE = 20
TABLE = {"sample_step_m": 2.0, "dense_step_m": 0.25, "wall_slope_max": 0.2}
SURFACES = {
    "asphalt": {"mu": 1.0, "roll_extra": 0.0, "roll_fast": 0.0, "bump": 0.0},
    "kerb": {"mu": 0.92, "roll_extra": 0.0, "roll_fast": 0.0, "bump": 0.5},
    "grass": {"mu": 0.55, "roll_extra": 0.03, "roll_fast": 0.12, "bump": 0.3},
    "gravel": {"mu": 0.45, "roll_extra": 0.1, "roll_fast": 0.7, "bump": 0.5},
}
WALL = {"restitution": 0.15, "friction": 0.35}
MESH = {
    "step_m": 4.0, "road_strips": 4, "line_m": 0.2, "kerb_stripe_m": 4.0, "start_line_m": 2.0, "seam_gap_m": 25.0, "seam_m": 0.6,
    "mark_gap_m": 8.0, "mark_m": 2.4, "mark_width_m": 0.16, "mark_sides": [0.17, 0.55], "wall_height_m": 0.9, "wall_stripe_m": 8.0, "chunk_m": 60.0,
    "far_step_m": 8.0, "far_turn_deg": 12.0, "far_line_m": 0.4, "near_m": 40.0, "slope_ratio": 1.5, "ground_drop_m": 0.05,
    "ground_tile_m": 100.0,
}
COMMON_NOTES = {
    "table": "仮の値：sample_step_m は、コースの表の刻みの目安。dense_step_m は、表にする前に、スプラインを細かく引く刻み。この2つは、試作の値。wall_slope_max は、壁の寄り方の上限（コースに沿って1 m進む間に、壁の位置が変わる m）。路肩の幅の指定から出した壁を、これを超えない所まで狭める。上限が無いと、アカネ・ショートのT1の外側の終わりで、壁が10 mの間に7 m寄り、時速90 kmで壁に触れた車が、押し戻しだけで、減速しないまま横へ運ばれた（1 tickで最大0.35 m。0.2にすると0.08 m。段1の「運転役と drive」で、4車種を、9か所から惰性で通して測った）。段4で合わせる。",
    "surfaces": "仮の値：路面の種類ごとの、摩擦係数（mu）、抵抗（roll_extra と roll_fast。輪の荷重に掛ける係数で、動いている向きの逆へ、前後にも、横にも、回転にも効く）、荒れ（bump。0〜1）。mu と bump は、試作の値。抵抗は、芝と、正本の「大きく減速」のグラベルにある。roll_extra は、止まりかけの値、roll_fast は、時速90 km以上での値で、間は、速さに比例してつなぐ（人の試走のご意見：コースアウトで、横の慣性だけが残る。段1の依頼で、roll_fast を足した）。グラベルの roll_extra は、0.10 より大きくしない（壁へ向いて止まった後輪駆動の車が、キーの踏みっぱなしでは、抜け出せなくなる。段1 区切り2の総当たり）。世界が、輪ごとに引いて、次のtickに車へ渡す（抵抗は、4輪の平均）。荒れは、車の値の bump_loss の割合だけ、グリップを下げる。段4で合わせる。",
    "wall": "仮の値：壁の反発（restitution）と、摩擦（friction）。試作の値。手触りは、確かめていない。段1の1回目の試走と、段4で合わせる。",
    "mesh": "仮の値：メッシュ用の数値の寸法。描画用で、走りには効かない。step_m は、コースに沿った断面（コースを横切る線）の間隔の目安。road_strips は、路面を、幅の向きに割る数（約3 m×4 mの四角。設計の「カメラ近くで3 m角以下」に近い大きさ）。line_m は、舗装の端の白線の幅（舗装の、外側）。kerb_stripe_m は、縁石の、赤と白の1つずつの長さ（コースに沿って。step_m で割り切れる長さにする。断面の間1つを1色にするので、割り切れないと、縞の長さが不ぞろいになり、step_m より短いと、色が抜ける）。start_line_m は、スタート線の帯の長さ（コースに沿って。ラインが真ん中。後方追従の視点で、2 mなら約30 m手前から見え、0.6 mと1.2 mでは20 m手前でも見えない）。seam_gap_m は、路面の継ぎ目（暗い色の帯）の間隔の目安、seam_m は、その帯の長さ（コースに沿って。0.4 mでは、近づく途中の絵で消えたり出たりし、0.8 mでは、足元で暗い面が大きい）。mark_ で始まる4つは、路面の印（走っている向きに長い、短い暗い帯。近い版だけ。バンパーの視点の、速さの手がかり）：mark_gap_m は、間隔の目安（mark_m より長くする）、mark_m は、長さ、mark_width_m は、幅、mark_sides は、横の位置（舗装の半分に対する割合。1つ目は、間隔の頭の、左右1本ずつ、2つ目は、間隔の半分ずらした所の、左右1本ずつ。白線の内側に収める）。段1 区切り8の前に、9案を、時速110 kmと200 kmの続き絵で比べて選んだ。wall_height_m は、壁の高さ。wall_stripe_m は、壁の、明るい色と暗い色の1つずつの長さ（これも、step_m で割り切れる長さにする）。壁の色分けと継ぎ目は、縁石の無い直線での、速度の手がかり（段1 区切り4で、時速100 kmと180 kmの続く6枚を見て選んだ）。色の組の長さ（kerb_stripe_m と wall_stripe_m の2倍、seam_gap_m、mark_gap_m）は、時速200 kmで実描画1回に進む約1.9 mの、4倍以上にする（短いと、逆に流れて見える）。chunk_m は、塊の長さの目安（設計の、約60 m）。far_ で始まる3つは、遠い版：far_step_m は、断面の間隔（step_m の整数倍にする。壁の縞が崩れないように、wall_stripe_m も割り切る長さにする）、far_turn_deg は、隣の断面と、向きの差がこれを超える間（ヘアピン）だけ、近い版と同じ間隔にする線、far_line_m は、白線の幅（細いと、遠くで途切れる）。near_m は、カメラから塊の円の端までがこれより近い塊を、近い版で描く距離。slope_ratio は、壁の外の法面の傾き（高さ1に対する、横の長さ。2にすると、T4の内側で、曲がりの中心を約1.6 m越えて、面が裏返る）。ground_drop_m は、遠い地面の板を、コースのいちばん低い所（どの断面の、舗装と路肩よりも）から下げる量。ground_tile_m は、その板を割る、四角の大きさの上限（小さくすると、三角形が増える）。2回目の試走と、段4で合わせる。",
    "scenery": "仮の値：景観物（描くだけの物。車は当たらない）。空の並びでもよい。kind は種類、s_m はコースに沿った距離、lateral_m は横のずれ（左が正。壁の外に置く）、size_m は大きさ（看板は板の高さ、ゲートは路面から梁の下まで、木は高さ）。形の決まりは cp_core/scenery.py。2回目の試走と、段4で合わせる。",
    "ideal": "仮の値：理想ライン。1周を等しく割った点の、横のずれ（offsets_m。左が正）。計算して焼いた値で、手で書き換えない（計算は tools/claude/ideal_bake.py）。margin_m は、舗装の端からの余裕（試作の値）。shape_digest は、焼いた時の、平面の形の要約値。形を変えたら、このファイルを作るスクリプトを --write で回して、焼き直す。段4で合わせる。",
}


def track_entry(*, notes: dict, ident: str, name: str, line_s: float, grid: dict, checkpoints: list, sides_default: dict, sides: list, corners: list, scenery: list, points: list) -> dict:
    """コースの項目（頭に注を付けたもの）。鍵の順は、表の定義（cp_core/datadefs.py の TRACK_FIELDS）と同じ。理想ラインは、ここで焼く。"""
    entry = {
        "id": ident, "name": name, "data_version": 2, "layout": "forward", "table": TABLE, "surfaces": SURFACES, "wall": WALL,
        "line": {"s_m": line_s}, "grid": grid, "checkpoints_s_m": checkpoints, "sides_default": sides_default, "sides": sides, "corners": corners,
        "mesh": MESH, "scenery": scenery, "ideal": None, "control_points": points,
    }
    entry["ideal"] = ideal_bake.bake(entry)
    return {NOTES_KEY: {**notes, **COMMON_NOTES}, **entry}


def _rows(rows: list, indent: str) -> str:
    """並びの中の行（コンマつき）。"""
    return "".join(f"{indent}{row}{',' if index < len(rows) - 1 else ''}\n" for index, row in enumerate(rows))


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def text_of(entry: dict) -> str:
    """ファイルの文。"""
    blocks = []
    for key, value in entry.items():
        if key == NOTES_KEY:
            body = "{\n" + _rows([f"{_dumps(name)}: {_dumps(note)}" for name, note in value.items()], "    ") + "  }"
        elif key in ROWS_KEYS and value:
            body = "[\n" + _rows([_dumps(row) for row in value], "    ") + "  ]"
        elif key == "ideal":
            offsets = value["offsets_m"]
            lines = [_dumps(offsets[start:start + OFFSETS_PER_LINE])[1:-1] for start in range(0, len(offsets), OFFSETS_PER_LINE)]
            head = _dumps({name: item for name, item in value.items() if name != "offsets_m"})[:-1]
            body = f'{head}, "offsets_m": [\n' + _rows(lines, "    ") + "  ]}"
        else:
            body = _dumps(value)
        blocks.append(f"  {_dumps(key)}: {body}")
    return "{\n" + ",\n".join(blocks) + "\n}\n"


def main(tool: str, description: str, detail: str, files: dict) -> int:
    """作ったファイルを、書くか、照らす。files は {根からの相対パス: 文}。引数が無ければ、何も書かずに、寸法の行（detail）だけを出す。"""
    ap = argparse.ArgumentParser(description=description)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="定義データのファイルを書く")
    mode.add_argument("--check", action="store_true", help="定義データのファイルの全体と照らす")
    args = ap.parse_args()
    if args.write:
        for name, text in files.items():
            (ROOT / name).write_text(text, encoding="utf-8")
        return finish(tool, OK, f"{detail} written={len(files)}")
    if not args.check:
        return finish(tool, OK, detail)
    different = []
    for name, text in files.items():
        try:
            recorded = (ROOT / name).read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            return finish(tool, INCOMPLETE, f"{detail} reason=cannot_read ({name}: {type(exc).__name__})")
        if recorded != text:
            different.append(name)
            seen, want = recorded.splitlines(), text.splitlines()
            where = next((index for index, (a, b) in enumerate(zip(seen, want)) if a != b), min(len(seen), len(want)))
            print(f"  {tool}: {name} が、作ったものと違う（{where + 1} 行目から。{len(seen)} 行と {len(want)} 行）")
    return finish(tool, FAIL if different else OK, f"{detail} files={len(files)} same={'no' if different else 'yes'}")
