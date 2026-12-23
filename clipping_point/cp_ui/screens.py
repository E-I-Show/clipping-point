"""画面ごとの組み立て（純Python）。Canvas に描画命令をためる。どこに何を描くかは、ここで決める。

画面は、(canvas, 表示用の値) を受ける関数。SCREENS = {画面の名: 関数} に登録する。
画面の名は cp_core.flow の SCREEN_NAMES、表示用の値の型は cp_core.views に置く。見本データは cp_ui.fixtures。
パネル、一覧の行、HUDのまとまりは、囲み（canvas.box）にする。囲みにしないと、囲みの外へ出たことを数えられない。
囲みは `with canvas.box(...):` の形で書く。`with` を付けないと開かれず、はみ出しの検査が、開かれなかった囲みとして数える。
色の番号は、役割の名（cp_core.palette）で引く。番号を、直に書かない。

画面は6つ。どれも、背景は塗らない（消すのは、描く側。3Dの絵があれば、その上に重なる）。
  title、select、result  メニュー。黒1色の背景の上。上に題の帯、項目は縦に並べる。下の帯に、使うボタンの案内と、その上に、保存の知らせの1行
  race    走行。3Dの絵の上に、周とタイムの1行だけ（HUDは、段1の「HUD」の区切りで作り替える）
  pause   ポーズ。走行の絵の中央に、暗い囲みで重ねる
  debug   開発用の重ねる表示。世界があるときに、アプリが、いちばん上に重ねる
選んでいる行は、背景の帯と「>」の印で示す（色だけに頼らない）。項目の字は、ここが、項目の名から引く（ITEM_TEXTS、ROW_TEXTS）。
時刻の字を作る関数は time_text() の1つ（走行も、リザルトも使う）。

重なり方：debug は、上の帯と、下の帯に分け、画面の中ほどは、3Dの絵を隠さない。空けておくのは、y が44〜170の全幅と、170〜190の真ん中（x が
68〜252）。下の帯の両肩だけが、170まで上がってよい（右の肩が、大きい速度とギアの囲み speed。左の肩が、作動の印の囲み marks）。走行の1行は、
debug の上の帯と、空けておく範囲の間（y が34〜43）。ポーズの囲みは、空けておく範囲の内（どちらも tests/test_screens.py が見る）。
"""
from cp_core import palette
from cp_core.flow import ASSIST_VALUES
from cp_core.input_frame import BUTTONS, quantize
from cp_core.options import TRANSMISSIONS
from cp_core.race import HISTORY_MAX
from cp_core.vehicle import REVERSE
from cp_core.views import (
    ITEM_AGAIN, ITEM_FINISH, ITEM_RESTART, ITEM_RESUME, ITEM_RETURN, ITEM_TIME_ATTACK, ITEM_TITLE, PAUSE_ITEMS, RESULT_ITEMS, ROW_ASSIST, ROW_CAR,
    ROW_TRANSMISSION, SELECT_ROWS, TITLE_ITEMS, CarView, DebugView, PauseView, PerfView, RaceView, ResultView, SelectView, TitleView,
)
from cp_ui.canvas import FONT_W, SCREEN_W, Canvas
from cp_ui.digits import big_text, big_text_width

TITLE = "CLIPPING POINT"
# 画面の色（色の役割の名で引く）。COL_BACK は、2Dだけを描くとき（メニューと、巡回の画面の絵）の背景の色。走行では、3Dの絵が背景になる。
# COL_PANEL は、3Dの絵の上に重ねる文字の後ろに敷く、暗い色の矩形。COL_PICK は、選んでいる行の帯。COL_VOID は、無効の周のタイムと、VOID の字。
COL_BACK, COL_BAR, COL_PANEL, COL_TEXT, COL_EDGE = palette.BLACK, palette.NAVY, palette.BLACK, palette.WHITE, palette.BLUE
COL_PICK, COL_VOID = palette.BLUE_DARK, palette.ORANGE

# --- メニューの字と、置き場所 ---
ITEM_TEXTS = {  # 項目の名（cp_core.views）→ 画面の字
    ITEM_TIME_ATTACK: "TIME ATTACK", ITEM_RESUME: "RESUME", ITEM_RETURN: "RETURN TO TRACK", ITEM_RESTART: "RESTART", ITEM_FINISH: "FINISH",
    ITEM_TITLE: "TITLE", ITEM_AGAIN: "AGAIN",
}
ROW_TEXTS = {ROW_CAR: "CAR", ROW_TRANSMISSION: "TRANSMISSION", ROW_ASSIST: "ASSIST"}  # 仮の選択の、行の名 → 画面の字
ASSIST_TEXTS = {True: "ON", False: "OFF"}
PICK_MARK, LEFT_MARK, RIGHT_MARK = ">", "<", ">"  # 選んでいる行の印と、値を左右へ替えられる印（端では、出さない）
ROW_H, ROW_STEP = 11, 13  # メニューの1行の、帯の高さと、行の間隔
MENU_LEFT, MENU_W = 90, 140  # タイトルとリザルトの、項目の並びの左端と幅
SELECT_LEFT, SELECT_W = 40, 240  # 仮の選択の、行の並びの左端と幅
VALUE_AT, VALUE_CHARS = 84, 14  # 仮の選択の、値の字の位置（行の左端から）と、いちばん長い字数（車名の上限。cp_core.datadefs の NAME_MAX）
NOTICE_TOP, GUIDE_TOP = 211, 224  # 下の、知らせの1行と、案内の帯の、上端
PAUSE_BOX = (96, 52, 128, 104)  # ポーズの囲み（x, y, 幅, 高さ）
NO_TIME = "-:--.---"  # まだ無い時刻の字
NO_LAP, VOID = "NO LAP", "VOID"  # 1周も終えていないリザルトと、無効の周の字
RACE_BOX = (2, 34, 168, 9)  # 走行の1行の囲み

# --- debug の字と、置き場所 ---
NO_BUTTON = "-"  # 押しているボタンが無いときに出す字
NOT_MEASURED = "-"  # 測れていない値（処理時間の、最初の数tick。デスクトップ版の PAGE）に出す字
REVERSE_TEXT = "R"  # 後退のギアの字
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


def gear_text(car: CarView) -> str:
    """ギアの字（後退は R）。"""
    return REVERSE_TEXT if car.gear == REVERSE else str(car.gear)


def car_lines(car: CarView) -> tuple:
    """車の値の2行。1行目は、速度（km/h）、ギア（後退は R）、回転数。2行目は、位置（m。小数第1位まで）と、路面の種類。"""
    return (
        f"SPEED {car.speed_kmh:{SPEED_DIGITS}d} KM/H  GEAR {gear_text(car)}  RPM {car.rpm:{RPM_DIGITS}d}",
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


def _rows(canvas: Canvas, left: int, top: int, width: int, names: tuple, picked: str, texts: dict):
    """縦に並べたメニューの行。names は、項目の名の並び（上から）、picked は、選んでいる項目。texts は、項目の名 → 画面の字。

    行ごとに、囲み（row_<項目の名>）を開いて、(項目の名, 行の左端, 文字の y) を渡す（行の中へ、値を足せるように）。選んでいる行は、帯を敷いて、
    頭に「>」の印を付ける。
    """
    for index, name in enumerate(names):
        y = top + ROW_STEP * index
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
    _bottom(canvas, "Z/A OK", view.notice)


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


def build_race(canvas: Canvas, view: RaceView) -> None:
    """走行の、周とタイムの1行。3Dの絵の上に重ねる。無効の周（コース中央へ戻した周）は、いまの周のタイムの、色だけを変える。"""
    with canvas.box("lap", *RACE_BOX):
        canvas.rect(*RACE_BOX, COL_PANEL)
        x = RACE_BOX[0] + 4
        for text, col in (
            (f"LAP {view.lap}", COL_TEXT), (f"TIME {time_text(view.time_ms)}", COL_TEXT if view.lap_valid else COL_VOID), (f"BEST {time_text(view.best_ms)}", COL_TEXT),
        ):
            canvas.text(x, RACE_BOX[1] + 2, text, col)
            x += (len(text) + 2) * FONT_W


def build_pause(canvas: Canvas, view: PauseView) -> None:
    """ポーズ。走行の絵の中央に、暗い囲みで重ねる。"""
    x, y, w, h = PAUSE_BOX
    with canvas.box("pause", *PAUSE_BOX):
        canvas.rect(*PAUSE_BOX, COL_PANEL)
        canvas.rectb(*PAUSE_BOX, COL_EDGE)
        canvas.text(x + 8, y + 7, "PAUSE", COL_TEXT)
        _menu(canvas, x + 4, y + 18, w - 8, PAUSE_ITEMS, view.cursor)
        canvas.text(x + 8, y + h - 12, "Z/A OK  X/B RESUME", COL_TEXT)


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
    _menu(canvas, MENU_LEFT, 128, MENU_W, RESULT_ITEMS, view.cursor)
    _bottom(canvas, "UP/DOWN ROW  Z/A OK  X/B BACK", view.notice)


def build_debug(canvas: Canvas, view: DebugView) -> None:
    """開発用の重ねる表示。3Dの絵の上に重ねる。画面に出す文字は英数字と記号のみ。文字の後ろには、囲みごとに、暗い色の矩形を敷く。

    上の帯：題、tick数と実描画の回数、処理時間の2行。下の帯：入力フレームの値の2行、車の値の2行。
    下の帯の右の肩：速度（km/h）とギアの、大きい数字（走りながら読むため。文字の1行目と、同じ値）。
    下の帯の左の肩：アシストがブレーキ（ABS）とアクセル（TCS）を絞っている印と、カウンターの緩和が効いている印（CNTR）。1つも無ければ、囲みも作らない。
    画面の中ほど（空けておく範囲は、このファイルの頭の注）には、何も置かない（3Dの絵を隠さない）。
    処理時間の2行は、実機で、人が読んで知らせるための表示（更新1回と実描画1回の時間、毎秒の回数、起動にかかった時間）。
    入力フレームの2行は、実機で、実物のコントローラーの値を見るための表示。
    1行目は、舵、アクセル、ブレーキのアナログ値（A。千分率の整数）とデジタル値（D）。舵は左が正。
    2行目は、押しているボタンの名（BUTTONS の並び）。10個とも押した状態でも、囲みの内に収まる。
    車の値の2行は、実機で、車が動いていることを見るための表示（速度、ギア、回転数、位置、路面の種類。HUDは、段1の「HUD」の区切り）。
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
        for text, right in ((str(view.car.speed_kmh), SPEED_RIGHT), (gear_text(view.car), GEAR_RIGHT)):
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
SCREENS = {"title": build_title, "select": build_select, "race": build_race, "pause": build_pause, "result": build_result, "debug": build_debug}
