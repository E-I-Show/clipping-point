"""大きい数字（純Python）。3×5の点の表を、塗りつぶした矩形で、何倍かに描く。決まりは docs/design/stage1.md の「仮の表示の速度とギア」。

内蔵フォント（4×6）は、1つの大きさしか無い。走りながら読む値（速度とギア）は、ここで、大きく描く。
使える字は GLYPHS の13個（0〜9、R、N、-）。無い字は ValueError（黙って、空けない）。
字の間は、倍率によらず GAP 画素。横に続く点は、1つの矩形にまとめる（描画命令を減らす）。
"""
from cp_ui.canvas import Canvas

GLYPH_W, GLYPH_H = 3, 5  # 1字の点の数（横、縦）
GAP = 2  # 字の間（画素）
# 字ごとの、点の表。上の行から。# が、点のある所。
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


def big_text_width(text: str, scale: int) -> int:
    """big_text() が描く幅（画素。左の字の左端から、右の字の右端まで）。空の文字列は0。右にそろえるときに使う。"""
    return max(0, len(text) * (GLYPH_W * scale + GAP) - GAP)


def big_text(canvas: Canvas, x: int, y: int, text: str, col: int, scale: int) -> int:
    """text を、(x, y) を左上にして、scale 倍で描く。返すのは、描いた幅（big_text_width() と同じ）。無い字は ValueError。"""
    strange = sorted(set(text) - set(GLYPHS))
    if strange:
        raise ValueError(f"big_text: no glyph for {strange} (known: {''.join(GLYPHS)})")
    for index, char in enumerate(text):
        left = x + index * (GLYPH_W * scale + GAP)
        for row, start, length in RUNS[char]:
            canvas.rect(left + start * scale, y + row * scale, length * scale, scale, col)
    return big_text_width(text, scale)
