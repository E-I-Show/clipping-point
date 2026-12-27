"""画面ごとの組み立て（純Python）。Canvas に描画命令をためる。どこに何を描くかは、ここで決める。

画面は、(canvas, 表示用の値) を受ける関数。SCREENS = {画面の名: 関数} に登録する。
画面の名は cp_core.flow の SCREEN_NAMES、表示用の値の型は cp_core.views に置く。見本データは cp_ui.fixtures。
パネル、一覧の行、HUDのまとまりは、囲み（canvas.box）にする。囲みにしないと、囲みの外へ出たことを数えられない。
囲みは `with canvas.box(...):` の形で書く。`with` を付けないと開かれず、はみ出しの検査が、開かれなかった囲みとして数える。
色の番号は、役割の名（cp_core.palette）で引く。番号を、直に書かない。

画面は9つ。どれも、背景は塗らない（消すのは、描く側。3Dの絵があれば、その上に重なる）。
  title、select、options、result  メニュー。黒1色の背景の上。上に題の帯、項目は縦に並べる。下の帯に、使うボタンの案内と、その上に、保存の知らせの1行。
          options（操作設定）は、値を、目盛りと数（段階、音量）か、選べる値の並び（扱い、割り当て。選んでいる値は、色と下線で示す）で出す
  race    走行（HUD）。3Dの絵の上に、画面の四隅の囲み4つ：lap（周）、times（タイム、ベスト、前周との差）、map（コース略図）、speed（速度、ギア、
          タコメーター、作動の印）。逆向きに走っている間だけ、中央の上に、囲み wrong_way
  pause   ポーズ。走行の絵の中央に、暗い囲みで重ねる
  replay  リプレイ。3Dの絵の上に、再生の帯 band（下の中央。略図と速度の囲みの間）。HUDを出すときは、走行と同じ四隅の囲み4つも、同じ部品で描く
  replay_menu  リプレイの、操作のメニュー。ポーズと同じ見た目の囲み。項目の下に、リプレイの操作の一覧
  debug   開発用の表示。アプリが、走行の画面を、HUDの代わりに、これへ差し替える（F2 キー。既定はHUD）
選んでいる行は、背景の帯と「>」の印で示す（色だけに頼らない）。項目の字は、ここが、項目の名から引く（ITEM_TEXTS、ROW_TEXTS）。
時刻の字を作る関数は time_text() の1つ（走行も、リザルトも使う）。

重なり方：HUDの囲みは、四隅に置き、道路の真ん中を隠さない。囲みどうし、大きい字と内蔵フォントの字、HUDの囲みとポーズの囲み（リプレイでは、再生の帯、HUDの囲み、
メニューの囲み）は、1画素も重ならない（どちらも tests/test_screens.py が見る。はみ出しの検査は、文字どうしの重なりしか数えない）。
知らせ wrong_way だけは、ポーズの囲みと同じ所に出るので、ポーズを重ねている間は、出さない（決めるのは cp_core.flow）。
"""
from cp_core import palette
from cp_core.camera import BUMPER, CHASE
from cp_core.flow import ASSIST_VALUES
from cp_core.input_frame import BUTTONS, quantize
from cp_core.options import LEVEL_MAX, PEDALS, PEDALS_BUTTON, PEDALS_R_STICK, PEDALS_TRIGGER, TRANSMISSIONS
from cp_core.profile import VOLUME_MAX
from cp_core.race import HISTORY_MAX
from cp_core.vehicle import REVERSE
from cp_core.views import (
    ITEM_AGAIN, ITEM_EXIT, ITEM_FINISH, ITEM_OPTIONS, ITEM_REPLAY, ITEM_RESTART, ITEM_RESUME, ITEM_RETURN, ITEM_TIME_ATTACK, ITEM_TITLE, MAP_W, PAUSE_ITEMS,
    REPLAY_MENU_ITEMS, REV_FULL, ROW_ASSIST, ROW_BACK, ROW_BGM, ROW_CAR, ROW_CONTROL, ROW_DRIFT, ROW_PEDALS, ROW_PRESET, ROW_SFX, ROW_TRANSMISSION, SELECT_ROWS,
    TIME_DONE, TIME_RUN, TIME_VOID, TIME_WAIT, TITLE_ITEMS, VOLUME_ROWS, CarView, DebugView, OptionsView, PauseView, PerfView, RaceView, ReplayMenuView, ReplayView,
    ResultView, SelectView, TitleView, option_rows, result_items,
)
from cp_ui.canvas import FONT_H, FONT_W, SCREEN_W, Canvas, text_size
from cp_ui.digits import GLYPH_H, big_text, big_text_width

TITLE = "CLIPPING POINT"
# 画面の色（色の役割の名で引く）。COL_BACK は、2Dだけを描くとき（メニューと、巡回の画面の絵）の背景の色。走行では、3Dの絵が背景になる。
# COL_PANEL は、3Dの絵の上に重ねる文字の後ろに敷く、暗い色の矩形。COL_PICK は、選んでいる行の帯。COL_VOID は、無効の周のタイムと、VOID の字。
COL_BACK, COL_BAR, COL_PANEL, COL_TEXT, COL_EDGE = palette.BLACK, palette.NAVY, palette.BLACK, palette.WHITE, palette.BLUE
COL_PICK, COL_VOID = palette.BLUE_DARK, palette.PINK
# HUDの色。COL_LABEL は、値の隣の、小さい字（BEST、DIFF、KM/H。操作設定の、両端の言葉）と、略図の線。COL_LIT は、目に留めてほしいもの（終えた周のタイム、
# 上げ時のギア、点いた作動の印、自車の点。操作設定の、選んでいる値と、選んでいる行の目盛り）。COL_DIM は、消えた作動の印と、操作設定の、選んでいない値。
# COL_FASTER と COL_SLOWER は、前周との差。COL_REV_… は、タコメーターの、地、上げ時の印、合図の回転数を超えた分。COL_WARN は、逆向きの知らせの地。
# COL_CELL は、操作設定の、塗っていない目盛り。
COL_LABEL, COL_LIT, COL_DIM, COL_FASTER, COL_SLOWER = palette.SILVER, palette.YELLOW, palette.ASPHALT_LIGHT, palette.GRASS_LIGHT, palette.ORANGE
COL_REV_BACK, COL_REV_CUE, COL_REV_OVER, COL_WARN = palette.ASPHALT_DARK, palette.ORANGE, palette.RED, palette.RED_DARK
COL_CELL = palette.ASPHALT_DARK

# --- メニューの字と、置き場所 ---
ITEM_TEXTS = {  # 項目の名（cp_core.views）→ 画面の字
    ITEM_TIME_ATTACK: "TIME ATTACK", ITEM_RESUME: "RESUME", ITEM_RETURN: "RETURN TO TRACK", ITEM_RESTART: "RESTART", ITEM_OPTIONS: "OPTIONS",
    ITEM_FINISH: "FINISH", ITEM_TITLE: "TITLE", ITEM_AGAIN: "AGAIN", ITEM_REPLAY: "REPLAY", ITEM_EXIT: "EXIT",
}
ROW_TEXTS = {ROW_CAR: "CAR", ROW_TRANSMISSION: "TRANSMISSION", ROW_ASSIST: "ASSIST"}  # 仮の選択の、行の名 → 画面の字
# 操作設定の、調整項目でない行の名 → 画面の字（調整項目の名は、定義データの字。PRESET の行は、どちらを戻すかを、後ろに付ける）。
OPTION_TEXTS = {
    ROW_BACK: "BACK", ROW_CONTROL: "CONTROL", ROW_PEDALS: "PEDALS", ROW_SFX: "SFX VOLUME", ROW_BGM: "BGM VOLUME", ROW_DRIFT: "DRIFT CAM", ROW_PRESET: "PRESET",
}
CONTROL_TEXTS = {False: "ANALOG", True: "DIGITAL"}  # 扱い（OptionsView の digital）→ 画面の字。並びは、左から
PEDAL_TEXTS = {PEDALS_TRIGGER: "TRIGGER", PEDALS_BUTTON: "BUTTON", PEDALS_R_STICK: "R-STICK"}
ASSIST_TEXTS = {True: "ON", False: "OFF"}
PICK_MARK, LEFT_MARK, RIGHT_MARK = ">", "<", ">"  # 選んでいる行の印と、値を左右へ替えられる印（端では、出さない）
ROW_H, ROW_STEP = 11, 13  # メニューの1行の、帯の高さと、行の間隔
MENU_LEFT, MENU_W = 90, 140  # タイトルとリザルトの、項目の並びの左端と幅
SELECT_LEFT, SELECT_W = 40, 240  # 仮の選択の、行の並びの左端と幅
VALUE_AT, VALUE_CHARS = 84, 14  # 仮の選択の、値の字の位置（行の左端から）と、いちばん長い字数（車名の上限。cp_core.datadefs の NAME_MAX）
NOTICE_TOP, GUIDE_TOP = 211, 224  # 下の、知らせの1行と、案内の帯の、上端
PAUSE_BOX = (96, 52, 128, 117)  # ポーズの囲み（x, y, 幅, 高さ）
# 操作設定。行の並びの左端、上端、幅と、まとまりの間を空ける画素（行がいちばん多いアナログ操作で、下の知らせに掛からない幅）。どちらの扱いでも、行は同じ所から始める。
OPTIONS_LEFT, OPTIONS_TOP, OPTIONS_W, OPTIONS_GAP = 20, 18, 280, 2
CELL_W, CELL_H, CELL_STEP = 8, 7, 10  # 目盛り1つの幅と高さ、目盛りの間隔
LEVEL_LOW_RIGHT, LEVEL_CELLS_AT, LEVEL_HIGH_AT = 158, 164, 218  # 段階の行の、左の言葉の右端（その画素を含まない）、目盛りの左端、右の言葉の左端
VOLUME_CELLS_AT, AMOUNT_RIGHT = 136, 286  # 音量の行の、目盛りの左端。段階と音量の数の、右端（その画素を含まない）
CHOICES_AT, CHOICE_GAP = 128, 16  # 並べて出す値の、左端と、値の間
NO_TIME = "-:--.---"  # まだ無い時刻の字
NO_LAP, VOID = "NO LAP", "VOID"  # 1周も終えていないリザルトと、無効の周の字
REVERSE_TEXT = "R"  # 後退のギアの字

# --- HUD（走行の画面）の字と、置き場所。囲みは (x, y, 幅, 高さ)。…_RIGHT は、右にそろえる字の右端（その画素を含まない） ---
# 大きさと位置は、実物の3Dの絵の上に描いて、道路の真ん中を隠さない所に決めた。見直すのは、2回目の試走と、段4。
HUD_SCALE, HUD_WIDE = 2, 3  # 大きい字の倍率。周とタイムと、速度とギアと知らせ
LAP_BOX, LAP_AT = (2, 2, 46, 14), 20  # 周の囲みと、周の番号（大きい字。3桁まで）の左端
TIMES_BOX, TIMES_RIGHT = (240, 2, 78, 31), 316  # タイムの囲みと、3行の右端
TIME_COLORS = {TIME_WAIT: COL_TEXT, TIME_RUN: COL_TEXT, TIME_VOID: COL_VOID, TIME_DONE: COL_LIT}  # 時刻の種類 → 1行目の色
NO_DIFF = "-"  # 前周との差が、まだ無いときの字
MAP_LEFT, MAP_BOTTOM, MAP_PAD = 2, 238, 3  # 略図の囲みの、左端、下端（その画素を含まない）、図のまわりの余白。高さは、図の高さで決まる
CAR_DOT = 3  # 略図の、自車の点の1辺
HUD_SPEED_BOX = (232, 204, 86, 34)  # 速度、ギア、タコメーター、作動の印の囲み
HUD_SPEED_RIGHT, HUD_UNIT_AT, HUD_GEAR_RIGHT = 268, (271, 216), 313  # 速度（3桁まで）の右端、KM/H の左上、ギアの右端
REV_BAR = (234, 223, 82, 5)  # タコメーターの棒 (x, y, 幅, 高さ)
MARK_ITEMS = (("abs_active", "ABS", 234), ("tcs_active", "TCS", 252), ("counter", "CNTR", 270))  # 作動の印。(表示用の値の項目, 字, x)。消えていても、暗い字で出す
MARKS_TOP = 231  # 作動の印の、字の上端
WRONG_WAY, WRONG_WAY_TOP, WRONG_WAY_PAD = "WRONG WAY", 56, 4  # 逆向きの知らせの、字、囲みの上端、字のまわりの余白。幅は、字に合わせる

# --- リプレイの字と、置き場所 ---
BAND_LEFT, BAND_BOTTOM, BAND_W = 76, 238, 154  # 再生の帯の、左端、下端（その画素を含まない）、幅。略図と、速度の囲みの間。高さは、行の数で決まる（上へ伸びる）
BAND_INSET, BAND_ROW = (4, 2), 8  # 帯の中の字の、左右の余白と、上の余白（進みの棒の、下の余白も）、行の間隔
PROGRESS_H = 2  # 進みの棒の高さ。帯の幅いっぱいに置く。下に、帯の暗い地を残す（下の端に置くと、塗っていない所が、路面と同じ色で、見えない）
CAMERA_TEXTS = {CHASE: "CHASE", BUMPER: "BUMPER"}  # リプレイのカメラの名（cp_core.camera の REPLAY_CAMERAS）→ 画面の字
PACE_TEXTS = {-8: "-2X", 1: "1/4X", 2: "1/2X", 4: "1X", 8: "2X", 16: "4X"}  # 1 tickに進む量（cp_core.playback の SPEEDS）→ 画面の字
PAUSED = "PAUSE"  # ポーズの題と、止まっている再生の字
REPLAY_GUIDE, GUIDE_MS = "START/ENTER MENU  X/B EXIT", 3000  # 再生の帯の、案内の行。出すのは、止まっている間と、いまの時刻が、これ（ミリ秒）より小さい間だけ
REPLAY_MENU_BOX = (96, 60, 128, 94)  # 操作のメニューの囲み。下の端は、案内の行のある帯より、上
# 操作のメニューに出す、リプレイの操作の一覧（キーボード/ゲームパッドのボタン, すること）。割り当ては cp_core.replay_screen の replay_action() と、cp_app の入力アダプタ。
REPLAY_KEYS = (("Z/A", "PLAY / PAUSE"), ("LEFT/RIGHT", "SPEED"), ("UP/DOWN", "LAP"), ("C/BACK", "CAMERA"), ("S/X", "HUD"))
KEYS_CHARS = 13  # 一覧の、ボタンの名の幅（字数）

# --- debug の字と、置き場所 ---
NO_BUTTON = "-"  # 押しているボタンが無いときに出す字
NOT_MEASURED = "-"  # 測れていない値（処理時間の、最初の数tick。デスクトップ版の PAGE）に出す字
POSITION_WIDTH = 8  # 位置の字の幅（-20000.0 が収まる。コースの座標の上限は、cp_core.track の MAX_LENGTH_M）
SPEED_DIGITS = 3  # 速度（km/h）の桁の数。見本データの極端な値（cp_ui.fixtures）は、ここから導く
RPM_DIGITS = 5  # 回転数の桁の数
# 処理時間の行の、整数部の桁の数。測った値は、cp_app/perf.py が、この桁いっぱいで頭打ちにして渡す。見本データの極端な値も、ここから導く。
MS_DIGITS = 2  # 更新1回と実描画1回の時間（ms）。99.9 まで
RATE_DIGITS = 3  # 毎秒の回数。999.9 まで
SECONDS_DIGITS = 3  # 起動にかかった時間（秒）。999.9 まで
# 大きい速度とギア。囲み speed（下の帯のすぐ上の、右の肩）の中に、右にそろえて置く。
SPEED_BOX = (252, 170, 66, 19)  # (x, y, 幅, 高さ)
BIG_SCALE = 3  # 点の表（3×5）の倍率。1字が9×15画素
SPEED_RIGHT, GEAR_RIGHT, BIG_TOP = 296, 316, 172  # 速度の右端、ギアの右端（どちらも、その画素を含まない）、字の上端
# アシストとカウンターの、作動の印。囲み marks（下の帯のすぐ上の、左の肩）の中の、決まった所に置く（点いたり消えたりしても、ほかの印は動かない）。
MARKS_BOX = (2, 180, 66, 9)  # (x, y, 幅, 高さ)
MARKS = (("abs_active", "ABS", 6), ("tcs_active", "TCS", 24), ("counter", "CNTR", 42))  # (CarView の項目, 字, x)


# --- 値から、字を作る ---
def time_text(value) -> str:
    """時刻の字。value は、ミリ秒の整数か、None（まだ無い）。34567 は 0:34.567。整数だけで作る。頭打ちは、値を作る側（cp_core.views の TIME_MAX_MS）。"""
    return NO_TIME if value is None else f"{value // 60000}:{value // 1000 % 60:02d}.{value % 1000:03d}"


def _tenths(value: int) -> str:
    """0.1 刻みの整数を、符号つきの、小数第1位までの字にする（1234 は +123.4）。整数だけで作る（小数の丸めを、描く側で持たない）。"""
    size = -value if value < 0 else value
    return f"{'-' if value < 0 else '+'}{size // 10}.{size % 10}"


def _measured(value, whole_digits: int) -> str:
    """測った値（0.1 刻みの、0以上の整数。測れていなければ None）を、小数第1位までの字にする。幅は、整数部の桁＋2字で、そろえる。"""
    text = NOT_MEASURED if value is None else f"{value // 10}.{value % 10}"
    return f"{text:>{whole_digits + 2}}"


def gear_text(gear: int) -> str:
    """ギアの字（後退は R）。"""
    return REVERSE_TEXT if gear == REVERSE else str(gear)


def diff_text(value) -> str:
    """前周との差の字。value は、ミリ秒の整数（負は、速くなった）か、None（まだ無い）。-312 は -0.312、1204 は +1.204、0 は 0.000。"""
    if value is None:
        return NO_DIFF
    size = -value if value < 0 else value
    return f"{'-' if value < 0 else '+' if value > 0 else ''}{size // 1000}.{size % 1000:03d}"


def car_lines(car: CarView) -> tuple:
    """車の値の2行。1行目は、速度（km/h）、ギア（後退は R）、回転数。2行目は、位置（m。小数第1位まで）と、路面の種類。"""
    return (
        f"SPEED {car.speed_kmh:{SPEED_DIGITS}d} KM/H  GEAR {gear_text(car.gear)}  RPM {car.rpm:{RPM_DIGITS}d}",
        f"POS X {_tenths(car.x_dm):>{POSITION_WIDTH}} Z {_tenths(car.z_dm):>{POSITION_WIDTH}}  ON {car.surface.upper()}",
    )


def perf_lines(perf: PerfView) -> tuple:
    """処理時間の2行。1行目は、更新1回と実描画1回の時間（ms。直近の平均と最大）。2行目は、毎秒の更新と実描画の回数と、
    起動にかかった時間（秒。BOOT はアプリの起動、PAGE は、ブラウザ版でページを開いてからアプリが始まるまで）。測れていない値は「-」。"""
    return (
        f"UPDATE MS AVG {_measured(perf.update_mean_ms_x10, MS_DIGITS)} MAX {_measured(perf.update_max_ms_x10, MS_DIGITS)}"
        f"  RENDER MS AVG {_measured(perf.render_mean_ms_x10, MS_DIGITS)} MAX {_measured(perf.render_max_ms_x10, MS_DIGITS)}",
        f"PER SEC UPDATE {_measured(perf.updates_per_s_x10, RATE_DIGITS)} RENDER {_measured(perf.renders_per_s_x10, RATE_DIGITS)}"
        f"  BOOT S {_measured(perf.boot_s_x10, SECONDS_DIGITS)}  PAGE S {_measured(perf.page_s_x10, SECONDS_DIGITS)}",
    )


# --- 画面の部品 ---
def _heading(canvas: Canvas, text: str) -> None:
    """上の、題の帯。"""
    with canvas.box("title", 0, 0, SCREEN_W, 12):
        canvas.rect(0, 0, SCREEN_W, 12, COL_BAR)
        canvas.text(4, 3, text, COL_TEXT)
    canvas.line(0, 12, SCREEN_W - 1, 12, COL_EDGE)  # 帯の下の線


def _rows(canvas: Canvas, left: int, top: int, width: int, names: tuple, picked: str, texts: dict, heads: tuple = ()):
    """縦に並べたメニューの行。names は、項目の名の並び（上から）、picked は、選んでいる項目。texts は、項目の名 → 画面の字。

    行ごとに、囲み（row_<項目の名>）を開いて、(項目の名, 行の左端, 文字の y) を渡す（行の中へ、値を足せるように）。選んでいる行は、帯を敷いて、
    頭に「>」の印を付ける。heads は、まとまりの頭の項目（その行の上を、少し空ける）。
    """
    y = top - ROW_STEP
    for name in names:
        y += ROW_STEP + (OPTIONS_GAP if name in heads else 0)
        with canvas.box(f"row_{name}", left, y, width, ROW_H):
            if name == picked:
                canvas.rect(left, y, width, ROW_H, COL_PICK)
                canvas.text(left + 4, y + 3, PICK_MARK, COL_TEXT)
            canvas.text(left + 12, y + 3, texts[name], COL_TEXT)
            yield name, left, y + 3


def _menu(canvas: Canvas, left: int, top: int, width: int, names: tuple, picked: str) -> None:
    """値の無い、縦に並べたメニュー。"""
    for _ in _rows(canvas, left, top, width, names, picked, ITEM_TEXTS):
        pass


def _bottom(canvas: Canvas, guide: str, notice: str) -> None:
    """下の帯の、使うボタンの案内と、その上の、保存の知らせの1行（文は cp_core/storage.py の NOTICES。無いときは、囲みも、下に敷く矩形も作らない）。"""
    if notice:
        with canvas.box("notice", 2, NOTICE_TOP, SCREEN_W - 4, 9):
            canvas.rect(2, NOTICE_TOP, SCREEN_W - 4, 9, COL_BAR)
            canvas.text(6, NOTICE_TOP + 2, notice, COL_TEXT)
    with canvas.box("guide", 0, GUIDE_TOP, SCREEN_W, 16):
        canvas.rect(0, GUIDE_TOP, SCREEN_W, 16, COL_BAR)
        canvas.text(6, GUIDE_TOP + 5, guide, COL_TEXT)


# --- 画面 ---
def build_title(canvas: Canvas, view: TitleView) -> None:
    """タイトル。"""
    _heading(canvas, TITLE)
    _menu(canvas, MENU_LEFT, 108, MENU_W, TITLE_ITEMS, view.cursor)
    _bottom(canvas, "UP/DOWN ROW  Z/A OK", view.notice)


def build_select(canvas: Canvas, view: SelectView) -> None:
    """仮の選択。行ごとに、字、値、左右へ替えられる印（端では、出さない）。車の行は、何台目かも出す。"""
    values = {  # 行の名 → (値の字, 並びの中の番号（0から）, 並びの長さ)
        ROW_CAR: (view.car_name, view.car_number - 1, view.car_count),
        ROW_TRANSMISSION: (view.transmission, TRANSMISSIONS.index(view.transmission), len(TRANSMISSIONS)),
        ROW_ASSIST: (ASSIST_TEXTS[view.assist], ASSIST_VALUES.index(view.assist), len(ASSIST_VALUES)),
    }
    _heading(canvas, "SELECT")
    for name, left, y in _rows(canvas, SELECT_LEFT, 82, SELECT_W, SELECT_ROWS, view.cursor, ROW_TEXTS):
        text, index, count = values[name]
        x = left + VALUE_AT
        if index > 0:
            canvas.text(x - 2 * FONT_W, y, LEFT_MARK, COL_TEXT)
        canvas.text(x, y, text, COL_TEXT)
        if index < count - 1:
            canvas.text(x + (VALUE_CHARS + 1) * FONT_W, y, RIGHT_MARK, COL_TEXT)
        if name == ROW_CAR:
            canvas.text(x + (VALUE_CHARS + 5) * FONT_W, y, f"{view.car_number}/{view.car_count}", COL_TEXT)
    _bottom(canvas, "UP/DOWN ROW  LEFT/RIGHT CHANGE  Z/A START  X/B BACK", view.notice)


def build_options(canvas: Canvas, view: OptionsView) -> None:
    """操作設定。行ごとに、字と値。段階は、両端の言葉の間に5つの目盛り（いまの段階まで塗る）と数。音量は、10の目盛りと数。扱い、割り当て、DRIFT CAM は、
    選べる値を並べる。"""
    control = CONTROL_TEXTS[view.digital]
    levels = {row.name: row for row in view.levels}
    texts = OPTION_TEXTS | {name: row.label for name, row in levels.items()} | {ROW_PRESET: f"{OPTION_TEXTS[ROW_PRESET]} ({control})"}
    heads = (ROW_CONTROL, next(iter(levels)), ROW_PEDALS, ROW_SFX, ROW_PRESET)
    _heading(canvas, "OPTIONS")
    for name, _, y in _rows(canvas, OPTIONS_LEFT, OPTIONS_TOP, OPTIONS_W, option_rows(view.digital), view.cursor, texts, heads):
        col = COL_LIT if name == view.cursor else COL_TEXT  # 塗った目盛りの色
        if name in levels:
            row = levels[name]
            canvas.text(LEVEL_LOW_RIGHT - FONT_W * len(row.low), y, row.low, COL_LABEL)
            _amount(canvas, LEVEL_CELLS_AT, y, row.level, LEVEL_MAX, col)
            canvas.text(LEVEL_HIGH_AT, y, row.high, COL_LABEL)
        elif name in VOLUME_ROWS:
            _amount(canvas, VOLUME_CELLS_AT, y, getattr(view, name), VOLUME_MAX, col)
        elif name == ROW_CONTROL:
            _choices(canvas, y, tuple(CONTROL_TEXTS.values()), control)
        elif name == ROW_PEDALS:
            _choices(canvas, y, tuple(PEDAL_TEXTS[pedals] for pedals in PEDALS), PEDAL_TEXTS[view.pedals])
        elif name == ROW_DRIFT:
            _choices(canvas, y, tuple(ASSIST_TEXTS[value] for value in ASSIST_VALUES), ASSIST_TEXTS[view.drift_camera])
    _bottom(canvas, "UP/DOWN ROW  LEFT/RIGHT CHANGE  Z/A OK  X/B BACK", view.notice)  # 決定は、BACK と PRESET の行だけ


def _amount(canvas: Canvas, left: int, y: int, value: int, count: int, col: int) -> None:
    """目盛り（count 個のうち、左から value 個を col で塗る）と、右端にそろえた数。y は、行の文字の y。"""
    for index in range(count):
        canvas.rect(left + CELL_STEP * index, y - 1, CELL_W, CELL_H, col if index < value else COL_CELL)
    canvas.text(AMOUNT_RIGHT - FONT_W * len(str(value)), y, str(value), COL_TEXT)


def _choices(canvas: Canvas, y: int, texts: tuple, picked: str) -> None:
    """選べる値を、横に並べて出す。選んでいる値は、黄色にして、下線も引く（色だけに頼らない）。"""
    x = CHOICES_AT
    for text in texts:
        width = text_size(text)[0]
        canvas.text(x, y, text, COL_LIT if text == picked else COL_DIM)
        if text == picked:
            canvas.line(x, y + FONT_H, x + width - 1, y + FONT_H, COL_LIT)
        x += FONT_W * len(text) + CHOICE_GAP


def build_race(canvas: Canvas, view: RaceView) -> None:
    """走行（HUD）。3Dの絵の上に、四隅の囲みで重ねる。どの囲みも、暗い矩形を敷く。逆向きに走っている間だけ、中央の上に、知らせを出す。"""
    _hud(canvas, view)
    if view.wrong_way:
        width = big_text_width(WRONG_WAY, HUD_WIDE)
        left, pad = (SCREEN_W - width) // 2, WRONG_WAY_PAD
        bounds = (left - pad, WRONG_WAY_TOP, width + 2 * pad, GLYPH_H * HUD_WIDE + 2 * pad)
        with canvas.box("wrong_way", *bounds):
            canvas.rect(*bounds, COL_WARN)
            big_text(canvas, left, WRONG_WAY_TOP + pad, WRONG_WAY, COL_TEXT, HUD_WIDE)


def _hud(canvas: Canvas, view: RaceView) -> None:
    """四隅の囲み4つ。走行の画面と、リプレイの画面が使う。"""
    _hud_lap(canvas, view)
    _hud_times(canvas, view)
    _hud_map(canvas, view)
    _hud_speed(canvas, view)


def _hud_lap(canvas: Canvas, view: RaceView) -> None:
    """左上：いまの周の番号。"""
    with canvas.box("lap", *LAP_BOX):
        canvas.rect(*LAP_BOX, COL_PANEL)
        canvas.text(LAP_BOX[0] + 2, LAP_BOX[1] + 5, "LAP", COL_TEXT)
        big_text(canvas, LAP_AT, LAP_BOX[1] + 2, str(view.lap), COL_TEXT, HUD_SCALE)


def _hud_times(canvas: Canvas, view: RaceView) -> None:
    """右上：いまの周のタイム（大きい字。色は、時刻の種類で変える）、ベスト、前周との差（速くなれば緑、遅くなれば橙）。右にそろえる。"""
    x, y, _, _ = TIMES_BOX
    with canvas.box("times", *TIMES_BOX):
        canvas.rect(*TIMES_BOX, COL_PANEL)
        time = time_text(view.time_ms)
        big_text(canvas, TIMES_RIGHT - big_text_width(time, HUD_SCALE), y + 2, time, TIME_COLORS[view.time_state], HUD_SCALE)
        diff_col = COL_TEXT if not view.diff_ms else COL_FASTER if view.diff_ms < 0 else COL_SLOWER
        for row, label, text, col in ((15, "BEST", time_text(view.best_ms), COL_TEXT), (23, "DIFF", diff_text(view.diff_ms), diff_col)):
            canvas.text(x + 2, y + row, label, COL_LABEL)
            canvas.text(TIMES_RIGHT - text_size(text)[0], y + row, text, col)


def _hud_map(canvas: Canvas, view: RaceView) -> None:
    """左下：コース略図。中心線、スタートラインの印、自車の点。囲みの下端は決まった所で、高さは、図の高さで決まる。"""
    height = view.course.height + 2 * MAP_PAD
    bounds = (MAP_LEFT, MAP_BOTTOM - height, MAP_W + 2 * MAP_PAD, height)
    left, top = MAP_LEFT + MAP_PAD, bounds[1] + MAP_PAD  # 図の左上
    with canvas.box("map", *bounds):
        canvas.rect(*bounds, COL_PANEL)
        points = view.course.points
        for (x1, y1), (x2, y2) in zip(points, (*points[1:], points[0])):
            canvas.line(left + x1, top + y1, left + x2, top + y2, COL_LABEL)
        x1, y1, x2, y2 = view.course.line
        canvas.line(left + x1, top + y1, left + x2, top + y2, COL_TEXT)
        x, y = view.car_at
        canvas.rect(left + x - CAR_DOT // 2, top + y - CAR_DOT // 2, CAR_DOT, CAR_DOT, COL_LIT)


def _hud_speed(canvas: Canvas, view: RaceView) -> None:
    """右下：速度とギア（大きい字。右にそろえる）、タコメーター、作動の印。

    タコメーターの右端は、回転数の上限。上げ時の合図の回転数の所に、細い印を置く。合図を出す間（view.shift_cue）は、そこから先の棒を赤、ギアの字を
    黄にする（印は、赤い棒に替わる）。作動の印は、消えているときも、暗い字で出す（囲みの形が変わって見えないように）。
    """
    with canvas.box("speed", *HUD_SPEED_BOX):
        canvas.rect(*HUD_SPEED_BOX, COL_PANEL)
        speed, gear, y = str(view.speed_kmh), gear_text(view.gear), HUD_SPEED_BOX[1] + 2
        big_text(canvas, HUD_SPEED_RIGHT - big_text_width(speed, HUD_WIDE), y, speed, COL_TEXT, HUD_WIDE)
        canvas.text(*HUD_UNIT_AT, "KM/H", COL_LABEL)
        big_text(canvas, HUD_GEAR_RIGHT - big_text_width(gear, HUD_WIDE), y, gear, COL_LIT if view.shift_cue else COL_TEXT, HUD_WIDE)
        left, top, width, height = REV_BAR
        filled, cue = (min(width, value * width // REV_FULL) for value in (view.rev, view.rev_cue))
        canvas.rect(*REV_BAR, COL_REV_BACK)
        if filled:
            canvas.rect(left, top, filled, height, COL_TEXT)
        if view.shift_cue and filled > cue:
            canvas.rect(left + cue, top, filled - cue, height, COL_REV_OVER)
        else:
            canvas.rect(left + min(cue, width - 1), top, 1, height, COL_REV_CUE)
        for name, text, x in MARK_ITEMS:
            canvas.text(x, MARKS_TOP, text, COL_LIT if getattr(view, name) else COL_DIM)


def build_pause(canvas: Canvas, view: PauseView) -> None:
    """ポーズ。走行の絵の中央に、暗い囲みで重ねる。"""
    x, y, w, h = PAUSE_BOX
    with canvas.box("pause", *PAUSE_BOX):
        canvas.rect(*PAUSE_BOX, COL_PANEL)
        canvas.rectb(*PAUSE_BOX, COL_EDGE)
        canvas.text(x + 8, y + 7, PAUSED, COL_TEXT)
        _menu(canvas, x + 4, y + 18, w - 8, PAUSE_ITEMS, view.cursor)
        canvas.text(x + 8, y + h - 12, "Z/A OK  X/B RESUME", COL_TEXT)


def build_replay(canvas: Canvas, view: ReplayView) -> None:
    """リプレイ。3Dの絵の下の中央に、再生の帯。HUDを出すときは、走行と同じ四隅の囲みも。

    帯は、上から：案内の行（止まっている間と、始めの3秒だけ。消えても、下の行は動かない）、カメラの名、止まっている印、速さ（止まっていても出す。端では、速さだけが
    替わるため）、いまの時刻と全体の長さ、周の番号、進みの棒（いまの時刻 ÷ 全体の長さ）。
    """
    if view.hud is not None:
        _hud(canvas, view.hud)
    guided = view.paused or view.pos_ms < GUIDE_MS
    bar_top = BAND_BOTTOM - BAND_INSET[1] - PROGRESS_H
    height = BAND_INSET[1] + BAND_ROW * (3 if guided else 2) + BAND_BOTTOM - bar_top
    top, left, right = BAND_BOTTOM - height, BAND_LEFT + BAND_INSET[0], BAND_LEFT + BAND_W - BAND_INSET[0]
    with canvas.box("band", BAND_LEFT, top, BAND_W, height):
        canvas.rect(BAND_LEFT, top, BAND_W, height, COL_PANEL)
        y = top + BAND_INSET[1]
        if guided:
            canvas.text(left, y, REPLAY_GUIDE, COL_LABEL)
            y += BAND_ROW
        canvas.text(left, y, CAMERA_TEXTS[view.camera], COL_TEXT)
        if view.paused:
            canvas.text(BAND_LEFT + (BAND_W - text_size(PAUSED)[0]) // 2, y, PAUSED, COL_LIT)
        canvas.text(right - text_size(PACE_TEXTS[view.speed])[0], y, PACE_TEXTS[view.speed], COL_TEXT)
        y += BAND_ROW
        lap = f"LAP {view.lap}"
        canvas.text(left, y, f"{time_text(view.pos_ms)} / {time_text(view.length_ms)}", COL_TEXT)
        canvas.text(right - text_size(lap)[0], y, lap, COL_TEXT)
        filled = BAND_W * view.pos_ms // max(1, view.length_ms)
        canvas.rect(BAND_LEFT, bar_top, BAND_W, PROGRESS_H, COL_CELL)
        if filled:
            canvas.rect(BAND_LEFT, bar_top, filled, PROGRESS_H, COL_TEXT)


def build_replay_menu(canvas: Canvas, view: ReplayMenuView) -> None:
    """リプレイの、操作のメニュー。ポーズと同じ見た目の囲み。項目の下に、リプレイの操作の一覧（ほかの画面には、出す所が無い）。"""
    x, y, w, _ = REPLAY_MENU_BOX
    with canvas.box("replay_menu", *REPLAY_MENU_BOX):
        canvas.rect(*REPLAY_MENU_BOX, COL_PANEL)
        canvas.rectb(*REPLAY_MENU_BOX, COL_EDGE)
        canvas.text(x + 8, y + 7, "REPLAY", COL_TEXT)
        _menu(canvas, x + 4, y + 18, w - 8, REPLAY_MENU_ITEMS, view.cursor)
        for index, (buttons, what) in enumerate(REPLAY_KEYS):
            canvas.text(x + 8, y + 49 + 8 * index, f"{buttons:<{KEYS_CHARS}}{what}", COL_LABEL)


def build_result(canvas: Canvas, view: ResultView) -> None:
    """リザルト。ベスト、直近の周（古い順。無効の周は VOID。1周も終えていなければ NO LAP）、コース中央へ戻した回数。"""
    _heading(canvas, "RESULT")
    with canvas.box("best", MENU_LEFT, 28, MENU_W, 9):
        canvas.text(MENU_LEFT + 12, 30, f"BEST  {time_text(view.best_ms)}", COL_TEXT)
    with canvas.box("laps", MENU_LEFT, 44, MENU_W, 10 * HISTORY_MAX - 1):
        if not view.laps:
            canvas.text(MENU_LEFT + 12, 46, NO_LAP, COL_TEXT)
        for index, row in enumerate(view.laps):
            y = 46 + 10 * index
            canvas.text(MENU_LEFT + 12, y, f"LAP {row.number}", COL_TEXT)
            canvas.text(MENU_LEFT + 12 + 9 * FONT_W, y, time_text(row.time_ms) if row.valid else VOID, COL_TEXT if row.valid else COL_VOID)
    with canvas.box("recoveries", MENU_LEFT, 102, MENU_W, 9):
        canvas.text(MENU_LEFT + 12, 104, f"RETURNED TO TRACK  {view.recoveries}", COL_TEXT)
    _menu(canvas, MENU_LEFT, 128, MENU_W, result_items(view.replay), view.cursor)
    _bottom(canvas, "UP/DOWN ROW  Z/A OK  X/B BACK", view.notice)


def build_debug(canvas: Canvas, view: DebugView) -> None:
    """開発用の表示。HUDの代わりに、3Dの絵の上に重ねる。画面に出す文字は英数字と記号のみ。文字の後ろには、囲みごとに、暗い色の矩形を敷く。

    上の帯：題、tick数と実描画の回数、処理時間の2行。下の帯：入力フレームの値の2行、車の値の2行。
    下の帯の右の肩：速度（km/h）とギアの、大きい数字（走りながら読むため。文字の1行目と、同じ値）。
    下の帯の左の肩：アシストがブレーキ（ABS）とアクセル（TCS）を絞っている印と、カウンターの緩和が効いている印（CNTR）。1つも無ければ、囲みも作らない。
    画面の中ほどには、何も置かない（ポーズの囲みと、重ならない）。
    処理時間の2行は、実機で、人が読んで知らせるための表示（更新1回と実描画1回の時間、毎秒の回数、起動にかかった時間）。
    入力フレームの2行は、実機で、実物のコントローラーの値を見るための表示。
    1行目は、舵、アクセル、ブレーキのアナログ値（A。千分率の整数）とデジタル値（D）。舵は左が正。
    2行目は、押しているボタンの名（BUTTONS の並び）。10個とも押した状態でも、囲みの内に収まる。
    車の値の2行は、実機で、車が動いていることを見るための表示（速度、ギア、回転数、位置、路面の種類）。
    """
    # --- 上の帯 ---
    _heading(canvas, TITLE)
    with canvas.box("status", 2, 15, 62, 17):
        canvas.rect(2, 15, 62, 17, COL_PANEL)
        canvas.text(4, 17, f"TICK {view.tick}", COL_TEXT)
        canvas.text(4, 25, f"RENDER {view.renders}", COL_TEXT)
    with canvas.box("perf", 70, 15, 248, 17):
        canvas.rect(70, 15, 248, 17, COL_PANEL)
        times, rates = perf_lines(view.perf)
        canvas.text(72, 17, times, COL_TEXT)
        canvas.text(72, 25, rates, COL_TEXT)
    # --- 下の帯の、右の肩。桁が減っても、右端は動かない（頭の空きは、空けたまま） ---
    with canvas.box("speed", *SPEED_BOX):
        canvas.rect(*SPEED_BOX, COL_PANEL)
        for text, right in ((str(view.car.speed_kmh), SPEED_RIGHT), (gear_text(view.car.gear), GEAR_RIGHT)):
            big_text(canvas, right - big_text_width(text, BIG_SCALE), BIG_TOP, text, COL_TEXT, BIG_SCALE)
    # --- 下の帯の、左の肩 ---
    lit = [(x, text) for name, text, x in MARKS if getattr(view.car, name)]
    if lit:
        with canvas.box("marks", *MARKS_BOX):
            canvas.rect(*MARKS_BOX, COL_PANEL)
            for x, text in lit:
                canvas.text(x, MARKS_BOX[1] + 2, text, COL_TEXT)
    # --- 下の帯 ---
    with canvas.box("input", 2, 190, SCREEN_W - 4, 19):
        canvas.rect(2, 190, SCREEN_W - 4, 19, COL_PANEL)
        canvas.rectb(2, 190, SCREEN_W - 4, 19, COL_EDGE)
        # 文字は、縁から2ピクセル内側の囲みに入れる（縁に重ならないように）。
        with canvas.box("input_values", 4, 192, SCREEN_W - 8, 15):
            steer_a, steer_d, throttle_a, throttle_d, brake_a, brake_d, _, _ = quantize(view.frame)
            canvas.text(
                6, 193, f"STEER A {steer_a:+5d} D {steer_d:+d}  THROTTLE A {throttle_a:4d} D {throttle_d}  BRAKE A {brake_a:4d} D {brake_d}", COL_TEXT
            )
            held = " ".join(name.upper() for name in BUTTONS if name in view.frame.held)
            canvas.text(6, 201, f"HELD {held or NO_BUTTON}", COL_TEXT)
    with canvas.box("car", 2, 211, SCREEN_W - 4, 17):
        canvas.rect(2, 211, SCREEN_W - 4, 17, COL_PANEL)
        first, second = car_lines(view.car)
        canvas.text(6, 213, first, COL_TEXT)
        canvas.text(6, 221, second, COL_TEXT)


# 画面の登録。鍵は cp_core.flow の SCREEN_NAMES と同じ集まり（tests/test_fixtures.py の突き合わせのテストが見る）。
SCREENS = {
    "title": build_title, "select": build_select, "options": build_options, "race": build_race, "pause": build_pause, "result": build_result,
    "replay": build_replay, "replay_menu": build_replay_menu, "debug": build_debug,
}
