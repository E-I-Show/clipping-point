"""定義データの読み込み検査と、試験用データの重ね方（純Python）。決まりは docs/design/overview.md の「データと読み込み検査」。

ファイルには触れない。受けるのは「相対の名（/ 区切り）→ JSONの文」の辞書。ファイルを読むのは cp_app/data_files.py。
ファイルの形は2通りで、表の定義（TABLES）が、表ごとに持つ。
  1ファイル1表    <表>.json        中身は {"<表>": [項目, …]}。ほかの鍵は、注（_ で始まる鍵）だけ
  1ファイル1項目  <表>/<id>.json   中身は、項目そのもの。ファイルの名と id が同じ
表の定義は、表ごとに、ファイルの形と、項目の鍵ごとの規則の部品を持つ。規則の部品は、値を受けて、問題の文（無ければ None）を返す。
  Int、Num、Bool、Enum、Ident（id）、Label（表示名）、Mml（音の並びの文字列）、Ref（参照）、ListOf（並び）、Obj（入れ子の項目）、Opt（省ける項目）
  型は type(...) is で見る。bool を整数や数として受けない。文字列の数字を受けない。NaN と無限大は、数として受けない。
  並びと入れ子の項目の中は、読み込み検査が、鍵の道を付けて、最初の1件で止めずに並べる。
  Opt は、項目の鍵の規則にだけ使う（並びの中には置かない）。
読み込み検査が問題にするもの（最初の1件で止めず、全部を DataError に並べる。並びは、いつも同じ順）：
  読めないファイル、JSONでない文、重複した鍵、NaN と Infinity、ファイルの頭の形の誤り、知らないファイル（2つの形に当たらない名）、
  表のファイルが無い、表が空、知らない鍵、足りない鍵、型、範囲、id の重複、無い id への参照、ファイルの名と id の食い違い。
  参照は、全部の表を読んでから照らす（表を読む順に頼らない）。
  例外：JSONでない文、重複した鍵、NaN と Infinity のあるファイルは、項目を検査へ渡さない（並ぶのは、そのファイルの問題の行だけ）。
  項目をまたぐ検査（車の値の矛盾、コースの形の誤り）。表の定義が、関数（項目 → [(鍵の道, 問題の文)]）として持つ（TableDef.check）。
  呼ぶのは、鍵ごとの規則を全部通った項目だけ。関数が、計算の例外（0で割る、など）を出したら、その項目の問題の行に直す。
  車の検査は cp_core/vehicle.py と cp_core/car_shape.py（車の形の寸法）と cp_core/setup.py（セッティングの段階の値）、コースの検査は cp_core/track.py、操作補正の検査は
  cp_core/controls.py、カメラの検査は cp_core/camera.py、音の検査は cp_core/audio_model.py に置く（そちらからは、ここを読み込まない）。
問題の行の形：「cars.json:cars[0].name: …」「tracks/test_loop.json:name: …」。試験用データの中の問題は、頭に testpacks/<名>/ が付く。
警告：参照される側の表で、どこからも参照されていない定義。出荷するデータは0件（テストと道具 check が見張る）。
注：_ で始まる鍵は、どの階でも注。検査の外で、使う側へも渡さない。根拠の薄い値は、同じファイルの頭の _notes に
「仮の値：<根拠>。<合わせる時>」と書く。
試験用データ（testpacks/<名>/）は、同じ相対の名のファイルを重ねる。重ねた結果を、同じ読み込み検査に通す。元のデータは変えない。
  1ファイル1表    id が同じ項目を差し替え、新しい id を末尾に足す
  1ファイル1項目  同じ名のファイルで差し替え、新しい名で足す
  ファイルの頭の形が合わないファイルは、重ねない（問題にして並べる）。表のファイルが1つも無い試験用データも、問題にする。
重ねている間、ふつうの保存の名前空間は pack_<名>（main の代わり。GameData.save_namespace）。
読み込んだ定義（GameData）は、引くたびに、入れ子と並びの奥まで、新しい複製を渡す。使う側は、起動時やレースの開始時に
1度引いて持つ（毎tick引かない）。
"""
import json
import math
from dataclasses import dataclass

from cp_core import audio_model, camera, car_shape, controls, options, palette, scenery, storage, track, vehicle
from cp_core import setup as car_setup
from cp_core.input_frame import MASK_32

NAME_MAX = 14  # 表示名（車名、コース名）の字数の上限。変えるときは、画面と一緒に変える
CORNER_NAME_MAX = 8  # コーナーの名の字数の上限
ITEM_WORD_MAX = 14  # 調整項目の名と、両端の言葉の、字数の上限（いちばん長いのは THROTTLE CURVE の14字）
ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")  # id に使える字（小文字のASCII、数字、_）
NOTE_PREFIX = "_"  # この字で始まる鍵は、どの階でも注
SUFFIX = ".json"  # 定義データのファイルの名の終わり
ONE_TABLE, ONE_ENTRY = "one_table", "one_entry"  # ファイルの形。1ファイル1表と、1ファイル1項目
ID_KEY = "id"  # どの表の項目も持つ鍵
PACKS_DIR = "testpacks"  # 試験用データの置き場の名（リポジトリの根の直下）。問題の行の頭に付ける
PACK_NAMESPACE_PREFIX = "pack_"  # 試験用データを重ねている間の、保存の名前空間の頭
# 試験用データの名の長さの上限（字）。保存の名前空間（48字まで）から、頭の pack_ の5字を引いた。
PACK_NAME_MAX = storage.KEY_MAX - len(PACK_NAMESPACE_PREFIX)


class DataError(ValueError):
    """読み込み検査の問題の一覧を持つ例外。文には、件数と、全部の行。"""

    def __init__(self, problems) -> None:
        self.problems = tuple(problems)
        super().__init__(f"{len(self.problems)} data problem(s):\n  " + "\n  ".join(self.problems))


def _kind(value) -> str:
    return type(value).__name__


# --- 規則の部品。check(値) は、問題の文を返す。無ければ None ---
class Int:
    """整数。low 以上（high があれば、high 以下）。bool、小数、文字列の数字を受けない。"""

    def __init__(self, low: int, high=None) -> None:
        self.low, self.high = low, high

    def check(self, value):
        if type(value) is not int:
            return f"expected an integer, got {_kind(value)}"
        if value < self.low or (self.high is not None and value > self.high):
            return f"{value} is outside {self.low}..{'' if self.high is None else self.high}"
        return None


class Num:
    """数（整数か小数）。low 以上、high 以下。bool、文字列の数字、NaN、無限大を受けない。"""

    def __init__(self, low, high) -> None:
        self.low, self.high = low, high

    def check(self, value):
        if type(value) not in (int, float):
            return f"expected a number, got {_kind(value)}"
        if type(value) is float and not math.isfinite(value):
            return f"{value} is not a finite number"
        if not self.low <= value <= self.high:
            return f"{value} is outside {self.low}..{self.high}"
        return None


class Bool:
    """真偽。整数の0と1を受けない。"""

    def check(self, value):
        return None if type(value) is bool else f"expected true or false, got {_kind(value)}"


class Enum:
    """列挙。決めた文字列のどれか。"""

    def __init__(self, *choices: str) -> None:
        self.choices = choices

    def check(self, value):
        if type(value) is not str or value not in self.choices:
            return f"{value!r} is not one of {list(self.choices)}"
        return None


class Ident:
    """id。小文字のASCII、数字、_ だけの、空でない文字列。"""

    def check(self, value):
        if type(value) is not str or not value or not all(char in ID_CHARS for char in value):
            return f"{value!r} is not an id (lowercase ASCII, digits, _)"
        return None


class Label:
    """表示名。内蔵フォントで出せる字（印字できるASCII）だけの、空でない文字列。字数は max_len まで。"""

    def __init__(self, max_len: int) -> None:
        self.max_len = max_len

    def check(self, value):
        if type(value) is not str or not value:
            return f"expected a non-empty text, got {value!r}"
        if not all(32 <= ord(char) <= 126 for char in value):
            return f"{value!r} has characters outside printable ASCII"
        if len(value) > self.max_len:
            return f"{value!r} is {len(value)} characters (at most {self.max_len})"
        return None


class Mml:
    """MML（音の並びの文字列）。使ってよい字（cp_core/audio_model.py の MML_CHARS）だけの、空でない文字列。字数は MML_MAX まで。

    構文は見ない（Pyxel に解析させる。cp_app/audio.py）。
    """

    def check(self, value):
        if type(value) is not str or not value:
            return f"expected a non-empty text, got {value!r}"
        strange = sorted(set(value) - audio_model.MML_CHARS)
        if strange:
            return f"characters that no MML command uses: {strange}"
        if len(value) > audio_model.MML_MAX:
            return f"the MML is {len(value)} characters (at most {audio_model.MML_MAX})"
        return None


class Ref:
    """参照。表 table の、どれかの項目の id。あるかどうかは、全部の表を読んでから照らす。"""

    def __init__(self, table: str) -> None:
        self.table = table

    def check(self, value):
        return None if type(value) is str else f"expected an id of {self.table}, got {_kind(value)}"


class ListOf:
    """並び。長さは min_len 以上、max_len 以下。中の値は、item の規則で、1つずつ照らす。"""

    def __init__(self, item, min_len: int, max_len: int) -> None:
        self.item, self.min_len, self.max_len = item, min_len, max_len

    def check(self, value):
        if type(value) is not list:
            return f"expected a list, got {_kind(value)}"
        if not self.min_len <= len(value) <= self.max_len:
            return f"expected a list of {self.min_len}..{self.max_len} items, got {len(value)}"
        return None


class Obj:
    """入れ子の項目。鍵ごとの規則を持つ辞書。知らない鍵と足りない鍵は、問題。_ で始まる鍵は、注。"""

    def __init__(self, fields: dict) -> None:
        self.fields = dict(fields)

    def check(self, value):
        return None if type(value) is dict else f"expected an object, got {_kind(value)}"


class Opt:
    """省ける項目。鍵があれば、inner の規則で照らす。項目の鍵の規則にだけ使う。"""

    def __init__(self, inner) -> None:
        self.inner = inner


@dataclass(frozen=True)
class TableDef:
    """表の定義。"""

    layout: str  # ファイルの形。ONE_TABLE（<表>.json）か、ONE_ENTRY（<表>/<id>.json）
    fields: dict  # 項目の鍵 → 規則の部品。id（Ident）は、どの表も持つ
    # 項目をまたぐ検査。関数（項目 → [(項目の中の鍵の道, 問題の文)]）。無ければ None。鍵ごとの規則を全部通った項目にだけ呼ぶ。
    check: object = None


# 車の項目の鍵。鍵の名の終わりは単位。意味は cp_core/vehicle.py の CarSpec。0で割ることになる値は、範囲で0を外す。
SETUP_K = Num(0.1, 10.0)  # セッティングの段階の、元の値に掛ける値
CAR_FIELDS = {
    ID_KEY: Ident(), "name": Label(NAME_MAX), "data_version": Int(1),
    "body": Obj({
        "mass_kg": Num(100.0, 5000.0), "wheelbase_m": Num(1.0, 5.0), "track_m": Num(0.8, 3.0), "front_weight": Num(0.2, 0.8),
        "cg_height_m": Num(0.05, 1.5), "yaw_inertia_k": Num(0.3, 3.0), "half_length_m": Num(0.5, 5.0), "half_width_m": Num(0.3, 2.0),
    }),
    "steering": Obj({"max_steer_rad": Num(0.1, 1.2)}),
    "engine": Obj({
        "power_ps": Num(10.0, 2000.0), "idle_rpm": Num(300.0, 3000.0), "redline_rpm": Num(2000.0, 20000.0), "launch_rpm": Num(300.0, 20000.0),
        "torque_step_rpm": Num(5.0, 200.0), "engine_brake_k": Num(0.0, 1.0), "coast_brake_k": Num(0.0, 1.0),
        "coast_brake_max_g": Num(0.0, 1.0), "coast_pedal": Num(0.05, 1.0), "rpm_smooth_s": Num(0.001, 1.0),
        "torque_curve": ListOf(Obj({"rpm": Num(0.0, 20000.0), "ratio": Num(0.01, 2.0)}), 2, 32),
        # ターボ。必須（ターボの無い車は base を1にする）。遅れの下限は、1 tick（約0.017秒）より長い値（短いと、過給が行き過ぎる）。
        "turbo": Obj({
            "base": Num(0.1, 1.0), "lag_up_s": Num(0.05, 3.0), "lag_down_s": Num(0.05, 3.0),
            "spool_low_rpm": Num(500.0, 20000.0), "spool_high_rpm": Num(500.0, 20000.0),
        }),
    }),
    "drivetrain": Obj({
        "front_drive": Num(0.0, 1.0), "gears": ListOf(Num(0.2, 10.0), 1, 8), "reverse_gear": Num(0.2, 10.0), "final_gear": Num(0.5, 10.0),
        "efficiency": Num(0.1, 1.0), "wheel_radius_m": Num(0.1, 1.0), "shift_up_rpm": Num(500.0, 20000.0),
        "shift_down_k": Num(0.1, 0.95), "shift_down_first_k": Num(0.1, 0.95), "shift_ticks": Int(1, 60),
        "shift_cue_k": Num(0.01, 1.0),  # HUDの、上げ時の合図の回転数（shift_up_rpm に掛ける）。表示用で、走りには効かない
    }),
    # drive_use_k は、駆動の絞り（アシスト）の、許容の倍率。許容で割るので、0を外す。
    "lsd": Obj({
        "lock": Num(0.0, 1.0), "coupling_n_s_per_m": Num(0.0, 100000.0), "preload_n": Num(0.0, 10000.0), "ramp": Num(0.0, 2.0), "drive_use_k": Num(0.1, 3.0),
    }),
    # 目標速度と理想のラップの計算（cp_core/ideal_line.py）に使う、車の限界（重力加速度の倍数）。車の動きには効かない。
    "pace": Obj({"lateral_g": Num(0.1, 3.0), "brake_g": Num(0.1, 3.0), "traction_g": Num(0.05, 3.0)}),
    "tires": Obj({
        "mu": Num(0.1, 3.0), "grip_front": Num(0.1, 2.0), "grip_rear": Num(0.1, 2.0), "peak_slip_rad": Num(0.02, 0.6),
        "curve_c": Num(1.05, 1.95), "ellipse_k": Num(0.0, 1.0), "spin_k": Num(0.0, 50.0), "slide_force": Num(0.1, 1.0),
        "slide_full_inv": Num(0.1, 100.0), "load_k": Num(0.0, 0.9), "rolling_resistance": Num(0.0, 0.2), "low_speed_reg_m_s": Num(0.05, 10.0),
    }),
    # bump_loss の上限を1にしない（荒れが1の路面で、グリップが0になり、車が動けなくなる）。
    "suspension": Obj({"load_transfer_s": Num(0.005, 2.0), "roll_front": Num(0.0, 1.0), "bump_loss": Num(0.0, 0.9)}),
    "brakes": Obj({"force_g": Num(0.1, 5.0), "front_share": Num(0.3, 0.95)}),
    "aero": Obj({"drag_area_m2": Num(0.0, 5.0), "lift_area_m2": Num(0.0, 10.0), "front_share": Num(0.0, 1.0)}),
    "rest": Obj({"speed_m_s": Num(0.0, 1.0), "yaw_rate_rad_s": Num(0.0, 1.0)}),
    "outputs": Obj({
        "slip_min_speed_m_s": Num(0.0, 10.0), "slip_speed_floor_m_s": Num(0.01, 10.0),
        "limit_min_speed_m_s": Num(0.0, 10.0), "yaw_ref_min_speed_m_s": Num(0.0, 50.0),
    }),
    # セッティングの段階の値。意味と当て方は cp_core/setup.py。並びは、左の段階から（ステアリングは3段階、ほかは5段階）。標準の段階が、元の値を変えないことと、
    # 当てた後の値が、上の範囲の内であることは、項目をまたぐ検査（setup.setup_problems）。lock は、渡す強さの計算で割るので、0を外す。
    "setup": Obj({
        "gear_ratio": Obj({"final_gear_k": ListOf(SETUP_K, 5, 5), "efficiency_k": ListOf(SETUP_K, 5, 5)}),
        "wing": Obj({"lift_area_k": ListOf(SETUP_K, 5, 5), "drag_area_add_m2": ListOf(Num(-5.0, 5.0), 5, 5), "front_share_add": ListOf(Num(-1.0, 1.0), 5, 5)}),
        "suspension": Obj({
            "load_transfer_s": ListOf(Num(0.005, 2.0), 5, 5), "peak_slip_k": ListOf(SETUP_K, 5, 5), "mu_k": ListOf(SETUP_K, 5, 5), "bump_loss": ListOf(Num(0.0, 0.9), 5, 5),
        }),
        "brake_balance": Obj({"front_share_add": ListOf(Num(-1.0, 1.0), 5, 5)}),
        "traction": Obj({"lock": ListOf(Num(0.01, 1.0), 5, 5), "transfer_k": ListOf(SETUP_K, 5, 5), "drive_use_k": ListOf(Num(0.1, 3.0), 5, 5)}),
        "steering": Obj({"rate_k": ListOf(SETUP_K, 3, 3)}),
    }),
    # 車の形と、車体の揺れ（描画用。走りには効かない）。意味は cp_core/car_shape.py。寸法どうしの矛盾は、項目をまたぐ検査（car_shape.shape_problems）。
    # 断面の数は固定（面の名の表が、断面の間の数で決まる）。揺れの上限の範囲は、広めに取ってある
    # （前後は、約4.6度を超えると、車体の端が路面に届く。出荷する4台が届かないことは、tests/test_car_shape.py が見る）。
    "shape": Obj({
        "height_m": Num(0.3, 3.0), "ground_clearance_m": Num(0.0, 1.0), "sill_y_m": Num(0.05, 2.0), "tire_width_m": Num(0.05, 1.0),
        "paint": Enum(*car_shape.PAINTS), "wing": Bool(),
        "pitch_deg_per_g": Num(0.0, 10.0), "roll_deg_per_g": Num(0.0, 10.0), "pitch_max_deg": Num(0.0, 10.0), "roll_max_deg": Num(0.0, 10.0),
        "sections": ListOf(Obj({
            "x_m": Num(-5.0, 5.0), "sill_half_m": Num(0.05, 2.0), "belt_y_m": Num(0.05, 3.0), "belt_half_m": Num(0.05, 2.0),
            "top_y_m": Num(0.05, 3.0), "top_half_m": Num(0.05, 2.0),
        }), car_shape.SECTION_COUNT, car_shape.SECTION_COUNT),
    }),
}
# コースの項目の鍵。意味は cp_core/track.py。鍵は、どれも必須（省ける鍵は、置かない）。鍵の名の終わりは単位。
# コースに沿った距離（m）は、表の頭（頭の制御点）から。全長の内であることは、形の検査が見る。
ALONG = Num(0.0, track.MAX_LENGTH_M)
SIDE_WIDTHS = {band: Num(0.0, 60.0) for band in track.SIDE_BANDS}  # 路肩の帯の幅（縁石、芝、グラベル）
TRACK_FIELDS = {
    ID_KEY: Ident(), "name": Label(NAME_MAX), "data_version": Int(1),
    "layout": Enum("forward"),  # レイアウト（走る向きの別）。初期版は、順走だけ
    # 表を作る値。wall_slope_max は、壁の寄り方の上限（コースに沿って1 m進む間に、壁の位置が変わる m）。0にすると、壁が、1周ずっと、いちばん狭い所の幅になる。
    "table": Obj({"sample_step_m": Num(0.5, 8.0), "dense_step_m": Num(0.05, 1.0), "wall_slope_max": Num(0.01, 1.0)}),
    "surfaces": Obj({name: Obj({"mu": Num(0.05, 2.0), "roll_extra": Num(0.0, 1.0), "roll_fast": Num(0.0, 1.0), "bump": Num(0.0, 1.0)}) for name in track.SURFACES}),
    "wall": Obj({"restitution": Num(0.0, 1.0), "friction": Num(0.0, 2.0)}),
    "line": Obj({"s_m": ALONG}),  # スタートライン
    # スタートの枠。枠 k は、ラインの手前 first_gap_m ＋ k × slot_gap_m。横のずれは ±lateral_m を交互。枠0の側が pole_side。
    # first_gap_m に0は許さない（枠0がラインの真上になると、周回判定が1周先のラインを待ち、枠0の車だけ、最初の1周を数えない）。
    "grid": Obj({
        "slots": Int(1, 32), "first_gap_m": Num(1.0, 100.0), "slot_gap_m": Num(3.0, 50.0), "lateral_m": Num(0.0, 20.0), "pole_side": Enum(*track.SIDES),
    }),
    "checkpoints_s_m": ListOf(ALONG, 2, 8),  # 通過点。ラインの後に、通る順
    "sides_default": Obj(SIDE_WIDTHS),  # 路肩の、既定の幅
    # 路肩の区間。同じ側で重なったら、後の指定が勝つ。from が to より大きい区間は、表の頭をまたぐ。空の並びは、全部が既定の幅。
    "sides": ListOf(Obj({"side": Enum(*track.SIDES), "from_s_m": ALONG, "to_s_m": ALONG, **SIDE_WIDTHS}), 0, 200),
    "corners": ListOf(Obj({"name": Label(CORNER_NAME_MAX), "from_s_m": ALONG, "to_s_m": ALONG}), 1, 40),
    # メッシュ用の数値の寸法（描画用。走りには効かない）。意味は cp_core/track.py の mesh_chunks()。白線2本は、舗装の幅の下限（4 m）に収まる。
    "mesh": Obj({
        "step_m": Num(1.0, 20.0), "road_strips": Int(1, 16), "line_m": Num(0.05, 1.0), "kerb_stripe_m": Num(0.5, 20.0), "start_line_m": Num(0.1, 5.0),
        "seam_gap_m": Num(5.0, 200.0), "seam_m": Num(0.1, 3.0),
        # 路面の印。mark_sides は、横の位置（舗装の半分に対する割合）で、ちょうど2つ。間隔より短いことと、白線の内側に収まることは、形の検査が見る。
        "mark_gap_m": Num(2.0, 100.0), "mark_m": Num(0.1, 20.0), "mark_width_m": Num(0.02, 1.0), "mark_sides": ListOf(Num(0.0, 1.0), 2, 2),
        "wall_height_m": Num(0.1, 5.0), "wall_stripe_m": Num(0.5, 50.0), "chunk_m": Num(10.0, 500.0),
        # 遠い版、近い版へ替える距離、法面、遠い地面の板。far_step_m が step_m の整数倍であることは、形の検査が見る。
        "far_step_m": Num(1.0, 50.0), "far_turn_deg": Num(1.0, 90.0), "far_line_m": Num(0.05, 1.0), "near_m": Num(0.0, 500.0),
        "slope_ratio": Num(0.1, 5.0), "ground_drop_m": Num(0.01, 1.0), "ground_tile_m": Num(10.0, 1000.0),
    }),
    # 景観物（描くだけの物）。空でよい。意味は cp_core/scenery.py。壁の外にあることは、項目をまたぐ検査が見る。大きさの範囲は、どの種類も同じ。
    "scenery": ListOf(Obj({"kind": Enum(*scenery.KINDS), "s_m": ALONG, "lateral_m": Num(-100.0, 100.0), "size_m": Num(0.5, 20.0)}), 0, 100),
    # 理想ライン。計算して焼いた、横のずれ（左が正）。1周を等しく割った点の並び。焼くのは tools/claude/ideal_bake.py。手で書き換えない。
    # margin_m は、焼いた時の、舗装の端からの余裕。shape_digest は、焼いた時の、平面の形の要約値（cp_core/track.py の shape_digest()）。
    "ideal": Obj({"margin_m": Num(0.0, 5.0), "shape_digest": Int(0, MASK_32), "offsets_m": ListOf(Num(-30.0, 30.0), 8, 4000)}),
    # 制御点。頭の点を、末尾に繰り返さない。高さ y_m、舗装の幅 width_m、バンク bank_deg（左の縁が高いとき正）。
    "control_points": ListOf(Obj({
        "x_m": Num(-track.MAX_LENGTH_M, track.MAX_LENGTH_M), "z_m": Num(-track.MAX_LENGTH_M, track.MAX_LENGTH_M),
        "y_m": Num(-500.0, 500.0), "width_m": Num(4.0, 30.0), "bank_deg": Num(-15.0, 15.0),
    }), track.MIN_POINTS, 2000),
}
# 操作補正とアシストの項目の鍵。意味は cp_core/controls.py の ControlParams。鍵は、どれも必須。項目は、1つだけ（default）。
# 0にすると、割れなくなる値（時間、滑りの幅）、いつまでも戻らない値（毎秒の戻しの速さ）、いつも効いている値（線）は、範囲で0を外す。
# 段階の値の並びの順（上がり続けるか、下がり続ける）と、対の順は、項目をまたぐ検査（controls.assist_problems）。


def _levels(low: float, high: float) -> ListOf:
    """調整項目の、段階1〜5の値の並び。"""
    return ListOf(Num(low, high), options.LEVEL_MAX, options.LEVEL_MAX)


def _item(**levels) -> Obj:
    """調整項目1つ。画面に出す名と、両端の言葉と、段階の値の並び。"""
    return Obj({**{word: Label(ITEM_WORD_MAX) for word in controls.ITEM_WORDS}, **levels})


SHORTEST_S = 0.02  # 時間の下限（秒）。1 tick（約0.017秒）より長い値（短いと、1 tickで行き過ぎる）
CURVE_K = _levels(0.0, 1.0)  # 応答カーブの k。1を超えると、中央で、入力と逆へ動く
SECONDS = _levels(SHORTEST_S, 5.0)
STICK_DEAD_MAX, FULL_MIN = 0.4, 0.5  # 遊びの上限と、「ここから上は、全倒し（全踏み）」の下限。重ならない（遊びと全倒しの間が、必ず開く）
PRESET_LEVELS = Obj({name: Int(options.LEVEL_MIN, options.LEVEL_MAX) for name in controls.ITEMS})
ASSIST_FIELDS = {
    ID_KEY: Ident(),
    "items": Obj({
        "steer_curve": _item(analog_k=CURVE_K, digital_start=_levels(0.01, 1.0)),
        "steer_speed": _item(analog_full_s=SECONDS, digital_full_s=SECONDS, digital_return_s=SECONDS),
        "speed_lock": _item(ka=_levels(0.0, 5.0), km=_levels(0.0, 2.0)),
        "counter": _item(gain=_levels(0.0, 1.0), margin=_levels(0.0, 2.0), rate=_levels(1.0, 10.0)),
        "throttle_curve": _item(k=CURVE_K),
        "brake_curve": _item(k=CURVE_K),
        "pedal_speed": _item(throttle_press_s=SECONDS, throttle_release_s=SECONDS, brake_press_s=SECONDS, brake_release_s=SECONDS),
        "dead_zone": _item(dead=_levels(0.0, STICK_DEAD_MAX)),
    }),
    "presets": Obj({"analog": PRESET_LEVELS, "digital": PRESET_LEVELS}),
    "fixed": Obj({
        "limit_mu_min": Num(0.05, 2.0), "limit_min_speed_m_s": Num(0.1, 50.0), "steer_full": Num(FULL_MIN, 1.0),
        "digital_ramp": Num(0.05, 1.0), "steer_rate_max_rad_s": Num(0.1, 20.0),
        "counter_slide_from": Num(0.0, 5.0), "counter_slide_to": Num(0.0, 5.0), "counter_slip_min_rad": Num(0.0, 1.0),
        "counter_min_speed_m_s": Num(0.0, 50.0), "counter_hold_s": Num(SHORTEST_S, 5.0), "counter_off": Num(0.001, 0.5),
        "pedal_dead": Num(0.0, STICK_DEAD_MAX), "pedal_full": Num(FULL_MIN, 1.0), "pedal_analog_s": Num(SHORTEST_S, 5.0),
        "slip_from": Num(0.0, 5.0), "slip_to": Num(0.0, 5.0),
        "brake_target": Num(0.01, 2.0), "brake_target_turning": Num(0.01, 2.0), "rear_brake_target_low": Num(0.01, 2.0),
        "brake_recover_per_s": Num(0.1, 60.0), "brake_cap_min": Num(0.01, 1.0),
        "brake_hold": Num(0.0, 2.0), "brake_hold_from": Num(0.0, 5.0), "brake_hold_to": Num(0.0, 5.0),
        "drive_target": Num(0.01, 2.0), "drive_target_low_rear": Num(0.01, 2.0), "drive_target_low_front": Num(0.01, 2.0),
        "drive_recover_per_s": Num(0.1, 60.0), "drive_cap_min": Num(0.01, 1.0),
        "drive_side_from_m_s": Num(0.0, 50.0), "drive_side_to_m_s": Num(0.0, 50.0),
        "coast_throttle": Num(0.0, 0.5), "coast_from": Num(0.0, 5.0), "coast_to": Num(0.0, 5.0), "coast_min_speed_m_s": Num(0.0, 50.0),
        "coast_extra_from": Num(0.0, 5.0), "coast_extra_to": Num(0.0, 5.0),
        "slide_brake": Num(0.0, 1.0), "slide_from_rad": Num(0.0, 1.5), "slide_to_rad": Num(0.0, 1.5), "slide_min_speed_m_s": Num(0.0, 50.0),
    }),
    "reverse": Obj({"stop_speed_m_s": Num(0.01, 10.0), "brake_hold_s": Num(0.0, 10.0), "pedal_press_min": Num(0.001, 1.0)}),
    "touch": Obj({"full_px": Num(10.0, 400.0), "release_ticks": Int(1, 30)}),  # スワイプの舵。読むのは、入力の層（cp_app/input_touch.py）
}
# カメラの項目の鍵。意味は cp_core/camera.py の CameraSpec。目は、車の前方にも置く（back_m が負。バンパー）。手前は、1.0 を超えない
# （超えると、足元が欠ける。試作の実測）。奥は、手前より、いつも大きい（範囲が、重ならない）。滑りに合わせて回す角の上限は、90度を超えない（超えると、
# 後ろ向きに進むときの減らし方が、つながらない）。
CAMERA_FIELDS = {
    ID_KEY: Ident(),
    "back_m": Num(-5.0, 50.0), "height_m": Num(0.1, 50.0), "look_ahead_m": Num(0.5, 200.0), "look_height_m": Num(0.0, 50.0),
    "pitch_share": Num(0.0, 1.0), "fov_deg": Num(10.0, 120.0), "near_m": Num(0.01, 1.0), "far_m": Num(10.0, 5000.0),
    "slip_max_deg": Num(0.0, 90.0), "slip_from_m_s": Num(0.0, 50.0), "slip_to_m_s": Num(0.1, 50.0), "slip_rate_deg_s": Num(1.0, 3600.0),
}
# パレットの項目の鍵。意味は cp_core/palette.py。色は、ちょうど32個（番号の役割は、palette.ROLES）。
PALETTE_FIELDS = {
    ID_KEY: Ident(),
    "colors": ListOf(Int(0, palette.COLOR_MAX), palette.COLOR_COUNT, palette.COLOR_COUNT),
    "unshaded": ListOf(Int(0, palette.COLOR_COUNT - 1), 1, palette.COLOR_COUNT),
    # 背景の絵の寸法（画素）。山並みは、遠い尾根、近い尾根の順。波の数は整数（1周で、継ぎ目がつながる）。
    "backdrop": Obj({
        "rows_px": Int(8, 240),
        "ridges": ListOf(
            Obj({"low_px": Int(0, 120), "span_px": Int(0, 120), "waves": Int(1, 50), "phases_rad": ListOf(Num(-10.0, 10.0), 3, 3)}),
            len(palette.MOUNTAINS), len(palette.MOUNTAINS),
        ),
    }),
}
# 音の項目の鍵。意味は data/audio.json の _notes と、cp_core/audio_model.py。項目は、1つだけ（default）。音色は、ちょうど8つ（番号の重なりと、MML の中の番号は、
# 項目をまたぐ検査が見る）。大きさ（gain）の上限は1（Pyxel の Channel.gain。1で、いちばん大きい）。0で割ることになる値は、範囲で0を外す。
GAIN = Num(0.0, 1.0)
MML = Mml()
EFFECT = Obj({"mml": MML, "ticks": Int(1, 240)})
AUDIO_FIELDS = {
    ID_KEY: Ident(),
    "tones": ListOf(Obj({
        "number": Int(0, audio_model.TONE_COUNT - 1), "source": Enum(*audio_model.SOURCES), "sample_bits": Int(1, 16), "gain": GAIN,
        "wavetable": ListOf(Int(0, 65535), 0, 256),
    }), audio_model.TONE_COUNT, audio_model.TONE_COUNT),
    "engine": Obj({
        "mml": Obj(dict.fromkeys(audio_model.ENGINE_TONES, MML)), "ref_rpm": Num(100.0, 20000.0), "gain_off": GAIN, "gain_throttle": GAIN, "rev_floor": GAIN,
    }),
    "skid": Obj({
        "mml": MML, "use_on": Num(0.1, 5.0), "use_off": Num(0.0, 5.0), "off_ticks": Int(1, 120), "amount_span": Num(0.01, 5.0),
        "min_speed_m_s": Num(0.0, 50.0), "gain": GAIN, "gain_floor": GAIN, "from_cents": Int(-4800, 4800), "span_cents": Int(-4800, 4800),
    }),
    "rough": Obj({"mml": MML, "wheels": Int(1, 4), "min_speed_m_s": Num(0.0, 50.0), "full_speed_m_s": Num(0.1, 100.0), "gain": GAIN}),
    "kerb": Obj({"mml": MML, "wheels": Int(1, 4), "min_speed_m_s": Num(0.0, 50.0), "gain": GAIN}),
    "effects": Obj({"gain": GAIN, "gain_floor": GAIN, **dict.fromkeys(audio_model.EFFECTS, EFFECT)}),
    "contact": Obj({"min_speed_m_s": Num(0.0, 50.0), "full_speed_m_s": Num(0.1, 100.0), "gap_ticks": Int(0, 240)}),
}


def car_problems(entry: dict) -> list:
    """車の項目をまたぐ検査。車の値の矛盾（cp_core/vehicle.py）と、車の形の寸法の矛盾（cp_core/car_shape.py）を、続けて並べる。

    セッティングの段階の値（cp_core/setup.py）は、その2つの問題が1件も無いときだけ見る（コースの景観物と同じ形。矛盾のある車に当てて、計算の例外で、
    出ていた行が消えるのを避ける）。当てた後の値の範囲は、上の CAR_FIELDS の、その鍵の規則で見る。
    """
    return vehicle.spec_problems(entry) + car_shape.shape_problems(entry) or car_setup.setup_problems(
        entry, lambda group, key, value: CAR_FIELDS[group].fields[key].check(value),
    )


def track_problems(entry: dict) -> list:
    """コースの項目をまたぐ検査。形の検査（cp_core/track.py）と、景観物の置き場所の検査（cp_core/scenery.py）。

    景観物は、形の問題が1件も無いときだけ見る（コースの表が無いと、見られない。形を直すと、置き場所も動くので、原因と違う行を混ぜない）。
    """
    return track.shape_problems(entry) or scenery.scenery_problems(entry, track.build_track(entry))


# 実物の表の定義。表を足す、項目を足すときは、実物のファイルと、壊した場合のテスト（tests/test_datadefs.py）も足す。
TABLES = {
    "cars": TableDef(ONE_TABLE, CAR_FIELDS, car_problems),
    "tracks": TableDef(ONE_ENTRY, TRACK_FIELDS, track_problems),
    "assists": TableDef(ONE_TABLE, ASSIST_FIELDS, controls.assist_problems),
    "cameras": TableDef(ONE_TABLE, CAMERA_FIELDS, camera.camera_problems),
    "palettes": TableDef(ONE_TABLE, PALETTE_FIELDS),
    "audio": TableDef(ONE_TABLE, AUDIO_FIELDS, audio_model.audio_problems),
}


def check_pack_name(name) -> str:
    """試験用データの名の検査。id と同じ字で、1〜43字（保存の名前空間 pack_<名> が、48字に収まる）。外れたら ValueError。"""
    if type(name) is not str or not name or len(name) > PACK_NAME_MAX or not all(char in ID_CHARS for char in name):
        raise ValueError(f"bad test pack name {name!r} (lowercase ASCII, digits, _ ; 1 to {PACK_NAME_MAX} characters)")
    return name


class GameData:
    """読み込んだ定義。読み込み検査を通ったものだけが、これになる。"""

    def __init__(self, entries: dict, warnings, pack) -> None:
        self._entries = entries  # {表: {id: 項目}}。並びは、ファイルの順。注の鍵は、落としてある
        self.warnings = tuple(warnings)  # 警告の一覧（どこからも参照されていない定義）
        self.pack = pack  # 重ねた試験用データの名。無ければ None

    @property
    def save_namespace(self) -> str:
        """ふつうの保存の名前空間。試験用データを重ねている間は pack_<名>（ふだんの保存に触れない）。"""
        return storage.DEFAULT_NAMESPACE if self.pack is None else PACK_NAMESPACE_PREFIX + self.pack

    def counts(self) -> dict:
        """表ごとの件数。{表: 項目の数}。"""
        return {table: len(rows) for table, rows in self._entries.items()}

    def ids(self, table: str) -> tuple:
        """表の id の並び（ファイルの順）。無い表は KeyError。"""
        return tuple(self._entries[table])

    def entry(self, table: str, ident: str) -> dict:
        """項目1つ。入れ子と並びの奥まで、新しい複製。無い表と、無い id は KeyError。毎tick引かない（1度引いて持つ）。"""
        return _copy(self._entries[table][ident])

    def data_version(self, table: str, ident: str) -> int | None:
        """データの版だけを引く。無い表、無い id、版を持たない表の項目は None（リプレイの、いまは無いコースも、例外にせずに照らすため）。"""
        return self._entries.get(table, {}).get(ident, {}).get("data_version")


def _copy(value, drop_notes: bool = False):
    """辞書と並びを、奥まで作り直す。ほかの値は、そのまま。drop_notes なら、注の鍵を落とす。"""
    if type(value) is dict:
        return {key: _copy(item, drop_notes) for key, item in value.items() if not (drop_notes and key.startswith(NOTE_PREFIX))}
    if type(value) is list:
        return [_copy(item, drop_notes) for item in value]
    return value


def _line(label: str, path: tuple, message: str) -> str:
    """問題の行。label はファイル、path は鍵の道（鍵の名と、並びの中の番号）。"""
    where = ""
    for part in path:
        where += f"[{part}]" if type(part) is int else f".{part}" if where else part
    return f"{label}:{where}: {message}" if where else f"{label}: {message}"


def _ref_targets(rule, found: list) -> None:
    """規則の部品の中の、参照の先の表の名を、found に足す。"""
    if isinstance(rule, Opt):
        _ref_targets(rule.inner, found)
    elif isinstance(rule, ListOf):
        _ref_targets(rule.item, found)
    elif isinstance(rule, Obj):
        for inner in rule.fields.values():
            _ref_targets(inner, found)
    elif isinstance(rule, Ref):
        found.append(rule.table)


def _check_tables(tables: dict) -> list:
    """表の定義そのものの検査。返すのは、参照される側の表の名（表の定義の順）。誤りは ValueError（データの問題ではない）。"""
    found = []
    for name, table in tables.items():
        if table.layout not in (ONE_TABLE, ONE_ENTRY):
            raise ValueError(f"table {name!r}: unknown layout {table.layout!r}")
        if not isinstance(table.fields.get(ID_KEY), Ident):
            raise ValueError(f"table {name!r}: every table needs the key {ID_KEY!r} with the rule Ident()")
        for rule in table.fields.values():
            _ref_targets(rule, found)
    strange = [target for target in found if target not in tables]
    if strange:
        raise ValueError(f"a reference points to a table that is not defined: {strange}")
    return [name for name in tables if name in found]


def _parse_json(text: str) -> tuple:
    """JSONの文を読む。返すのは (値, 問題の文の一覧)。重複した鍵と、NaN、Infinity も、問題にする。"""
    # 割り切り：重複した鍵か、NaN・無限大のあるファイルは、JSONとして読めないファイルと同じ扱いにする。そのファイルの項目は、
    # 検査へ渡さない。並ぶのは、そのファイルの、JSONの文を読む所の問題の行だけで、同じファイルのほかの問題は、直して回し直すまで
    # 出ない（その表を参照する側には「無い id への参照」が並ぶ）。後勝ちの値で検査を続けると、誤った値を検査して、原因と違う行が
    # 並ぶので、続けない。問題の行は、ファイルと鍵の名までで、何番目の項目かは出ない（標準のJSONの読みは、場所を渡さない）。
    # 段1 区切り2で、車が4台になった時に見直した：どの車の鍵かは出ないが、同じ鍵が2つ並ぶのは、直したばかりの1か所なので、ファイルと鍵の名で
    # 足りている（コースは1ファイルに1本）。次に見直すのは、車を足すとき（初期版の後）。
    found = []

    def pairs(items):
        seen = {}
        for key, value in items:
            if key in seen:
                found.append(f"duplicate key {key!r}")
            seen[key] = value
        return seen

    def constant(name):
        found.append(f"{name} is not accepted (not a JSON number)")
        return None

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except RecursionError:
        return None, ["cannot read: nested too deep"]
    except ValueError as exc:
        return None, [f"cannot read: not JSON ({exc})"]
    return value, found


def _classify(name: str, tables: dict):
    """相対の名が、どの表のファイルか。返すのは (表の名, 1ファイル1項目のファイルの名の頭)。2つの形に当たらなければ None。"""
    if not name.endswith(SUFFIX):
        return None
    parts = name[:-len(SUFFIX)].split("/")
    table = tables.get(parts[0])
    if table is None or not parts[-1]:
        return None
    if len(parts) == 1 and table.layout == ONE_TABLE:
        return parts[0], None
    if len(parts) == 2 and table.layout == ONE_ENTRY:
        return parts[0], parts[1]
    return None


class _Item:
    """読んだ項目1つ。"""

    __slots__ = ("table", "label", "path", "entry", "key", "has_id")

    def __init__(self, table: str, label: str, path: tuple, entry: dict, key, has_id: bool) -> None:
        self.table = table  # 表の名
        self.label = label  # 問題の行の頭に付ける、ファイルの名
        self.path = path  # ファイルの中での、項目までの鍵の道
        self.entry = entry  # 項目（辞書）
        self.key = key  # 重ねるときに突き合わせる名。1ファイル1表は id、1ファイル1項目はファイルの名の頭。id が無ければ None
        self.has_id = has_id  # id が文字列か


def _id_shape(entry: dict) -> str:
    return "missing" if ID_KEY not in entry else f"expected a string id, got {_kind(entry[ID_KEY])}"


def _parse_file(name: str, table: TableDef, stem, label: str, text, problems: list) -> tuple:
    """表のファイル1つを読んで、頭の形を見る。返すのは (頭の形が合っているか, 項目の一覧)。問題は problems に足す。"""
    if type(text) is not str:
        problems.append(f"{label}: cannot read the file")
        return False, []
    value, found = _parse_json(text)
    if found:
        # JSONでない文、重複した鍵、NaN・無限大。どれも、このファイルの項目を検査へ渡さない（_parse_json の割り切りの注）。
        problems.extend(f"{label}: {message}" for message in found)
        return False, []
    if table.layout == ONE_ENTRY:
        if type(value) is not dict:
            problems.append(f"{label}: the file must be one entry (an object), got {_kind(value)}")
            return False, []
        has_id = type(value.get(ID_KEY)) is str
        if not has_id:
            problems.append(_line(label, (ID_KEY,), _id_shape(value)))
        elif value[ID_KEY] != stem:
            problems.append(_line(label, (ID_KEY,), f"{value[ID_KEY]!r} does not match the file name {stem!r}"))
        return has_id, [_Item(name, label, (), value, stem, has_id)]
    if type(value) is not dict:
        problems.append(f'{label}: the file must be {{"{name}": [...]}}, got {_kind(value)}')
        return False, []
    ok = True
    for key in sorted(key for key in value if key != name and not key.startswith(NOTE_PREFIX)):
        problems.append(_line(label, (key,), f"unknown key at the top level (only {name!r} and notes)"))
        ok = False
    if name not in value:
        problems.append(_line(label, (name,), f'missing (the file must be {{"{name}": [...]}})'))
        return False, []
    rows = value[name]
    if type(rows) is not list:
        problems.append(_line(label, (name,), f"expected a list of entries, got {_kind(rows)}"))
        return False, []
    if not rows:
        problems.append(_line(label, (name,), "no entries"))
        return False, []
    items = []
    for index, entry in enumerate(rows):
        path = (name, index)
        if type(entry) is not dict:
            problems.append(_line(label, path, f"expected an entry (an object), got {_kind(entry)}"))
            ok = False
            continue
        has_id = type(entry.get(ID_KEY)) is str
        if not has_id:
            problems.append(_line(label, (*path, ID_KEY), _id_shape(entry)))
            ok = False
        items.append(_Item(name, label, path, entry, entry[ID_KEY] if has_id else None, has_id))
    return ok, items


def _read_files(sources: dict, prefix: str, tables: dict, problems: list) -> list:
    """置き場1つの、全部のファイルを読む。返すのは [(表の名, 頭の形が合っているか, 項目の一覧)]（名を整列した順）。"""
    files = []
    for name in sorted(sources):
        label = prefix + name
        hit = _classify(name, tables)
        if hit is None:
            problems.append(f"{label}: unknown file (no table reads this name)")
            continue
        table, stem = hit
        ok, items = _parse_file(table, tables[table], stem, label, sources[name], problems)
        files.append((table, ok, items))
    return files


def _place(items: list, target: list, loose: list, problems: list) -> None:
    """項目を、表の並び（target）へ置く。同じ名の項目は差し替え、新しい名は末尾に足す。

    id が無い項目と、同じファイルの中で id が重なった項目は、置かずに loose へ回す（鍵ごとの規則だけ照らす）。
    """
    index_of = {item.key: index for index, item in enumerate(target)}
    placed = set()
    for item in items:
        if item.key is None:
            loose.append(item)
            continue
        if item.key in placed:
            problems.append(_line(item.label, (*item.path, ID_KEY), f"duplicate id {item.key!r}"))
            loose.append(item)
            continue
        placed.add(item.key)
        if item.key in index_of:
            target[index_of[item.key]] = item
        else:
            index_of[item.key] = len(target)
            target.append(item)


def _walk(rule, value, path: tuple, found: list, refs: list) -> None:
    """値1つを、規則の部品と照らす。問題は found に (鍵の道, 文)、参照は refs に (鍵の道, 表, id) で足す。"""
    message = rule.check(value)
    if message is not None:
        found.append((path, message))
    if isinstance(rule, ListOf) and type(value) is list:
        for index, item in enumerate(value):
            _walk(rule.item, item, (*path, index), found, refs)
    elif isinstance(rule, Obj) and type(value) is dict:
        _walk_fields(rule.fields, value, path, found, refs)
    elif isinstance(rule, Ref) and message is None:
        refs.append((path, rule.table, value))


def _walk_fields(fields: dict, entry: dict, path: tuple, found: list, refs: list, skip: tuple = ()) -> None:
    """辞書1つを、鍵ごとの規則と照らす。知らない鍵、足りない鍵、鍵ごとの値。skip の鍵は見ない（先に問題にしてある）。"""
    for key in sorted(key for key in entry if key not in fields and not key.startswith(NOTE_PREFIX)):
        found.append(((*path, key), "unknown key"))
    for key, rule in fields.items():
        if key in skip:
            continue
        optional = isinstance(rule, Opt)
        if key not in entry:
            if not optional:
                found.append(((*path, key), "missing"))
            continue
        _walk(rule.inner if optional else rule, entry[key], (*path, key), found, refs)


def _check_item(item: _Item, tables: dict, problems: list, refs) -> None:
    """項目1つを、表の定義と照らす。refs が None なら、参照は集めない（重ねた結果に入らない項目）。"""
    found, item_refs = [], []
    definition = tables[item.table]
    _walk_fields(definition.fields, item.entry, item.path, found, item_refs, () if item.has_id else (ID_KEY,))
    if not found and item.has_id and definition.check is not None:
        # 項目をまたぐ検査。鍵ごとの規則を全部通った項目にだけ呼ぶ（規則を通らない値で、計算を始めない）。注の鍵は、落として渡す。
        # 検査の関数が、計算の例外（0で割る、表の外を引く、など）を出したら、その項目の問題の行に直す（DataError のほかの例外を、外へ出さない。
        # 規則を通った値でも、形によっては、表を作る計算が止まる。例外の型の名は、行に出す）。
        try:
            found += [((*item.path, *path), message) for path, message in definition.check(_copy(item.entry, drop_notes=True))]
        except Exception as exc:  # noqa: BLE001 - どの例外も、その項目の問題の行にする
            found.append((item.path, f"cannot check the entry ({type(exc).__name__}: {exc})"))
    problems.extend(_line(item.label, path, message) for path, message in found)
    if refs is not None:
        refs.extend((item.label, path, table, ident) for path, table, ident in item_refs)


def load_game_data(sources: dict, pack=None, tables: dict = TABLES) -> GameData:
    """定義データを読んで、読み込み検査を通す。問題が1件でもあれば DataError（全部の行を並べる）。

    sources は、出荷するデータの「相対の名 → 文」の辞書。値が文字列でなければ（読めなかったファイル）、そのファイルの問題。
    pack は、重ねる試験用データ（(名, 「相対の名 → 文」の辞書)）。無ければ None。名の誤りは ValueError。
    tables は、表の定義。既定は、実物の表の定義。
    """
    targets = _check_tables(tables)
    problems = []
    merged = {name: [] for name in tables}  # 表ごとの、重ねた結果の項目（ファイルの順）
    loose = []  # 重ねた結果に入らない項目（id が無い、id の重複、重ねなかったファイルの項目）
    has_file = dict.fromkeys(tables, False)
    for table, _, items in _read_files(sources, "", tables, problems):
        has_file[table] = True
        _place(items, merged[table], loose, problems)
    for name, table in tables.items():
        if not has_file[name]:
            problems.append(f"{name}{SUFFIX}: missing file" if table.layout == ONE_TABLE else f"{name}/: no entry files")
    pack_name = None
    if pack is not None:
        pack_name, pack_sources = pack
        check_pack_name(pack_name)
        prefix = f"{PACKS_DIR}/{pack_name}/"
        files = _read_files(pack_sources, prefix, tables, problems)
        if not files:
            problems.append(f"{prefix}: no table files (nothing would be overlaid)")
        for table, ok, items in files:
            if ok:
                _place(items, merged[table], loose, problems)
            else:
                loose.extend(items)  # 頭の形が合わないファイルは、重ねない
    refs = []
    for name in tables:
        for item in merged[name]:
            _check_item(item, tables, problems, refs)
    for item in loose:
        _check_item(item, tables, problems, None)
    # 参照は、全部の表を読んでから照らす。
    ids = {name: [item.entry[ID_KEY] for item in merged[name] if item.has_id] for name in tables}
    used = {name: set() for name in targets}
    for label, path, target, ident in refs:
        if ident in ids[target]:
            used[target].add(ident)
        else:
            problems.append(_line(label, path, f"no {target} with id {ident!r}"))
    if problems:
        raise DataError(problems)
    warnings = [f"{name}.{ident}: defined but never referenced" for name in targets for ident in ids[name] if ident not in used[name]]
    entries = {name: {item.entry[ID_KEY]: _copy(item.entry, drop_notes=True) for item in merged[name]} for name in tables}
    return GameData(entries, warnings, pack_name)
