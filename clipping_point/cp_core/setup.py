"""セッティングの対応（純Python）。決まりは docs/design/stage1.md の「セッティングの対応」と、docs/design/overview.md の「車両モデル」。

セッティングの段階（走らせ方の setup。6項目の番号の組）を、車の項目の値と、操作補正の切る速さの倍率に直す。
  apply_setup(車の項目, 段階の組) -> 新しい車の項目    ステアリングのほかの5項目
  steer_scale(車の項目, 段階の組) -> 切る速さの倍率     ステアリング
世界（cp_core.sim）が、作るときに、両方を1度だけ呼ぶ。車の値は spec_from_entry(apply_setup(…)) から作り、倍率は、毎tick controls.step() へ渡す。
場面の部品（tests/control_rig.py）も、同じ2つを呼ぶ。
段階の番号は、左から1〜5（ステアリングは1〜3）。並びは ITEMS、標準の組は STANDARD。既定は置かない（道具とアプリが、STANDARD を渡す）。
段階の値は、車の項目の鍵 setup（data/cars.json の、車ごと）。6項目が書き換える鍵は、重ならない。当て方は、鍵ごとに RULES の表：
  TIMES     元の値に掛ける
  PLUS      元の値に足す
  REPLACE   元の値を、段階の値に置き換える
  TRANSFER  元の値に、段階の値 × 標準のロック率 ÷ その段階のロック率 を掛ける（デフの式は、渡す力にロック率を掛けるので、その分を打ち消す。
            ロック率と、左右へ渡す強さを、別々に決めるため）
標準の段階の項目には、掛け算も足し算もせず、元の値を、そのまま返す（段階の値の表も、読まない）。標準の車の走り（指紋の写し）を、1つも動かさないため。
読み込み検査（setup_problems）は、cp_core/datadefs.py が呼ぶ。ここからは datadefs を読み込まない。
"""
GEAR_RATIO, WING, SUSPENSION, BRAKE_BALANCE, TRACTION, STEERING = ITEMS = ("gear_ratio", "wing", "suspension", "brake_balance", "traction", "steering")
LEVEL_COUNTS = (5, 5, 5, 5, 5, 3)  # 項目ごとの、段階の数。並びは ITEMS
STANDARD = (3, 3, 3, 3, 3, 2)  # 標準の組。どの項目も、真ん中の段階
TIMES, PLUS, REPLACE, TRANSFER = "times", "plus", "replace", "transfer"  # 当て方
# 項目 → (段階の値の鍵, 車の項目の組, 書き換える鍵, 当て方) の並び。ステアリングは、車の項目を書き換えない（読むのは steer_scale()）。
# 割り切り：ギア比の段階で、駆動の効率（efficiency_k）も、わずかに変える（実物のギアの組み替えでは、ほとんど変わらない。減速比だけだと、加速の差が
# 1%以内で、変速の位置しだいで、段階の順に並ばないため）。見直す時は、段4の値合わせ。
RULES = {
    GEAR_RATIO: (("final_gear_k", "drivetrain", ("final_gear",), TIMES), ("efficiency_k", "drivetrain", ("efficiency",), TIMES)),
    WING: (
        ("lift_area_k", "aero", ("lift_area_m2",), TIMES), ("drag_area_add_m2", "aero", ("drag_area_m2",), PLUS), ("front_share_add", "aero", ("front_share",), PLUS),
    ),
    SUSPENSION: (
        ("load_transfer_s", "suspension", ("load_transfer_s",), REPLACE), ("peak_slip_k", "tires", ("peak_slip_rad",), TIMES),
        ("mu_k", "tires", ("mu",), TIMES), ("bump_loss", "suspension", ("bump_loss",), REPLACE),
    ),
    BRAKE_BALANCE: (("front_share_add", "brakes", ("front_share",), PLUS),),
    TRACTION: (
        ("lock", "lsd", ("lock",), REPLACE), ("transfer_k", "lsd", ("coupling_n_s_per_m", "preload_n", "ramp"), TRANSFER),
        ("drive_use_k", "lsd", ("drive_use_k",), REPLACE),
    ),
    STEERING: (("rate_k", "", (), TIMES),),
}


def check_levels(levels) -> None:
    """段階の組の検査。6つの整数の組（bool は受けない）で、どれも段階の範囲の内。外れたら ValueError。"""
    if type(levels) is not tuple or len(levels) != len(ITEMS):
        raise ValueError(f"setup must be a tuple of {len(ITEMS)} levels, got {levels!r}")
    for item, count, level in zip(ITEMS, LEVEL_COUNTS, levels):
        if type(level) is not int or not 1 <= level <= count:
            raise ValueError(f"setup has {level!r} for {item}: a level is an integer in 1..{count}")


def changed_values(entry: dict, item: str, level: int) -> list:
    """項目 item を段階 level にしたときに、変わる値。返すのは [(段階の値の鍵, 車の項目の組, 書き換える鍵, 当てた後の値)]。標準の段階なら、空。"""
    if level == STANDARD[ITEMS.index(item)]:
        return []
    table, found = entry["setup"][item], []
    for key, group, targets, way in RULES[item]:
        amount = table[key][level - 1]
        if way == TRANSFER:
            amount = amount * entry["lsd"]["lock"] / table["lock"][level - 1]
        for target in targets:
            base = entry[group][target]
            found.append((key, group, target, amount if way == REPLACE else base + amount if way == PLUS else base * amount))
    return found


def apply_setup(entry: dict, setup: tuple) -> dict:
    """段階を当てた、新しい車の項目。entry は、定義データの車の項目（読み込み検査を通ったもの）で、書き換えない。

    作り直すのは、項目と、入れ子の組（drivetrain など）まで。並び（変速比、トルクの曲線、断面）は、元の項目と同じ物を指す（読むだけ）。
    返した項目に、もう1度当てない（段階の値の表も、そのまま持っているので、2度掛かる）。
    """
    check_levels(setup)
    made = {key: dict(value) if type(value) is dict else value for key, value in entry.items()}
    for item, level in zip(ITEMS, setup):
        for _, group, target, value in changed_values(entry, item, level):
            made[group][target] = value
    return made


def steer_scale(entry: dict, setup: tuple) -> float:
    """操作補正の、切る速さに掛ける倍率（ステアリングの段階）。標準の段階なら、ちょうど1.0。"""
    check_levels(setup)
    at = ITEMS.index(STEERING)
    return 1.0 if setup[at] == STANDARD[at] else entry["setup"][STEERING]["rate_k"][setup[at] - 1]


def setup_problems(entry: dict, check) -> list:
    """段階の値の検査。読み込み検査が、車の項目に、ほかの問題が1件も無いときだけ呼ぶ。返すのは [(鍵の道, 問題の文)]。

    check(車の項目の組, 鍵, 値) は、その鍵の規則（表の定義の範囲）に照らした、問題の文（無ければ None）。段階の数は、表の定義（並びの長さ）が見る。
    - 標準の段階の値が、元の値を変えない（掛ける値は1、足す値は0、置き換える値は、車の項目の元の値と同じ）。標準の段階では、表を読まないので、
      違っていても走りは変わらないが、隣の段階との差が、書いてある表と食い違う
    - 当てた後の値が、車の項目の範囲の内。6項目が書き換える鍵は重ならないので、1項目だけを、1段階ずつ振って見る（掛け合わせは、見ない）
    最高段の速さの検査（vehicle.spec_problems）は、標準の値にだけ掛ける（ギア比の段階は、そこから外すためのもの）。
    段階の順に並ぶかは、ここでは見ない（渡す強さの倍率 transfer_k は、後輪駆動の2台で、標準が山になる）。見るのは、tests/test_setup.py。
    """
    problems = []
    for item, count, standard in zip(ITEMS, LEVEL_COUNTS, STANDARD):
        for key, group, targets, way in RULES[item]:
            want = 0 if way == PLUS else entry[group][targets[0]] if way == REPLACE else 1
            value = entry["setup"][item][key][standard - 1]
            if value != want:
                problems.append((("setup", item, key, standard - 1), f"{value} at the standard level changes the car (must be {want})"))
        for level in range(1, count + 1):
            for key, group, target, value in changed_values(entry, item, level):
                message = check(group, target, value)
                if message is not None:
                    problems.append((("setup", item, key, level - 1), f"level {level} makes {group}.{target} wrong: {message}"))
    return problems
