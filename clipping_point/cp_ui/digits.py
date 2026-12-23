"""大きい字（純Python）。縦5点の点の表を、塗りつぶした矩形で、何倍かに描く。決まりは docs/design/stage1.md の「HUD」。

内蔵フォント（4×6）は、1つの大きさしか無い。走りながら読む字（速度、ギア、周、タイム、WRONG WAY）は、ここで、大きく描く。
使える字は GLYPHS の21個（0〜9、R、N、-、時刻の : と .、WRONG WAY の W、O、G、A、Y と空白）。無い字は ValueError（黙って、空けない）。
字の幅は、点の表から引く（ほとんどが3点。: と . は1点で、時刻を詰めて出す）。空白は、点の無い3点の幅。
字の間は、倍率によらず GAP 画素。横に続く点は、1つの矩形にまとめる（描画命令を減らす）。
"""
from cp_ui.canvas import Canvas

GLYPH_H = 5  # 1字の、縦の点の数
GAP = 2  # 字の間（画素）
# 字ごとの、点の表。上の行から。# が、点のある所。1字の中では、どの行も同じ長さ（それが、字の幅）。
GLYPHS = {
    "0": ("###", "#.#", "#.#", "#.#", "###"),
    "1": (".#.", "##.", ".#.", ".#.", "###"),
    "2": ("###", "..#", "###", "#..", "###"),
    "3": ("###", "..#", "###", "..#", "###"),
    "4": ("#.#", "#.#", "###", "..#", "..#"),
    "5": ("###", "#..", "###", "..#", "###"),
    "6": ("###", "#..", "###", "#.#", "###"),
    "7": ("###", "..#", "..#", "..#", "..#"),
    "8": ("###", "#.#", "###", "#.#", "###"),
    "9": ("###", "#.#", "###", "..#", "###"),
    "R": ("##.", "#.#", "##.", "#.#", "#.#"),
    "N": ("##.", "#.#", "#.#", "#.#", "#.#"),
    "-": ("...", "...", "###", "...", "..."),
    ":": (".", "#", ".", "#", "."),
    ".": (".", ".", ".", ".", "#"),
    "W": ("#.#", "#.#", "###", "###", "#.#"),
    "O": (".#.", "#.#", "#.#", "#.#", ".#."),  # 角を落として、0 と違う形にする
    "G": ("###", "#..", "#.#", "#.#", "###"),
    "A": ("###", "#.#", "###", "#.#", "#.#"),
    "Y": ("#.#", "#.#", "###", ".#.", ".#."),
    " ": ("...", "...", "...", "...", "..."),
}


def _runs(row: str) -> list:
    """点の表の1行の、横に続く点のまとまり。[(始まり, 長さ)]。"""
    runs, start = [], None
    for index, dot in enumerate(row + "."):
        if dot == "#" and start is None:
            start = index
        elif dot != "#" and start is not None:
            runs.append((start, index - start))
            start = None
    return runs


RUNS = {char: tuple((y, x, length) for y, row in enumerate(rows) for x, length in _runs(row)) for char, rows in GLYPHS.items()}  # 字ごとの、(行, 始まり, 長さ)
WIDTHS = {char: len(rows[0]) for char, rows in GLYPHS.items()}  # 字ごとの、横の点の数


def _check(text: str) -> None:
    """点の表に無い字があれば ValueError。"""
    strange = sorted(set(text) - set(GLYPHS))
    if strange:
        raise ValueError(f"big_text: no glyph for {strange} (known: {''.join(GLYPHS)})")


def big_text_width(text: str, scale: int) -> int:
    """big_text() が描く幅（画素。左の字の左端から、右の字の右端まで）。空の文字列は0。右にそろえるときに使う。無い字は ValueError。"""
    _check(text)
    return max(0, sum(WIDTHS[char] * scale + GAP for char in text) - GAP)


def big_text(canvas: Canvas, x: int, y: int, text: str, col: int, scale: int) -> int:
    """text を、(x, y) を左上にして、scale 倍で描く。返すのは、描いた幅（big_text_width() と同じ）。無い字は ValueError。"""
    _check(text)
    left = x
    for char in text:
        for row, start, length in RUNS[char]:
            canvas.rect(left + start * scale, y + row * scale, length * scale, scale, col)
        left += WIDTHS[char] * scale + GAP
    return max(0, left - GAP - x)
