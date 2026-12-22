"""大きい数字（cp_ui.digits）のテスト。Pyxelは使わない。

描いた矩形を、点の表に戻して、手で書いた絵と照らす。実物の画素との照らしは、巡回（tools/tour.py）がする。
"""
import pytest

from cp_ui.canvas import Canvas
from cp_ui.digits import GAP, GLYPH_H, GLYPH_W, GLYPHS, big_text, big_text_width

PICTURE_OF_250 = (  # 倍率1の「250」。字の間は2
    "###..###..###",
    "..#..#....#.#",
    "###..###..#.#",
    "#......#..#.#",
    "###..###..###",
)


def drawn(text: str, scale: int = 1, x: int = 0, y: int = 0) -> list:
    canvas = Canvas()
    big_text(canvas, x, y, text, 7, scale)
    return canvas.commands


def picture(commands, width: int, height: int) -> tuple:
    """矩形の列を塗った絵。同じ画素を2度塗ったら、AssertionError。"""
    dots = [["."] * width for _ in range(height)]
    for command in commands:
        x, y, w, h = command.bounds
        for row in range(y, y + h):
            for column in range(x, x + w):
                assert dots[row][column] == "."
                dots[row][column] = "#"
    return tuple("".join(row) for row in dots)


def test_digits_glyphs_are_three_by_five_and_all_different():
    assert "".join(GLYPHS) == "0123456789RN-" and (GLYPH_W, GLYPH_H) == (3, 5)
    for char, rows in GLYPHS.items():
        assert len(rows) == GLYPH_H and all(len(row) == GLYPH_W and set(row) <= {"#", "."} for row in rows), char
        assert any("#" in row for row in rows), char
    assert len(set(GLYPHS.values())) == len(GLYPHS)  # 読み違えない


def test_digits_draws_the_picture_and_scales_it():
    assert picture(drawn("250"), 13, 5) == PICTURE_OF_250
    # 3倍。点は3×3になり、字の間は2画素のまま。
    wide = picture(drawn("25", 3), 20, 15)
    assert all(wide[row] == wide[row - row % 3] for row in range(15))
    assert [row[:9] for row in wide[::3]] == ["".join(dot * 3 for dot in row) for row in GLYPHS["2"]]
    assert [row[9:11] for row in wide[::3]] == [".."] * 5 and [row[11:] for row in wide[::3]] == ["".join(dot * 3 for dot in row) for row in GLYPHS["5"]]


@pytest.mark.parametrize("char", list(GLYPHS))
def test_digits_every_glyph_is_drawn_as_its_table_with_joined_runs(char):
    commands = drawn(char, 3, 40, 100)
    moved = [(x - 40, y - 100, w, h) for x, y, w, h in (command.bounds for command in commands)]
    assert picture(drawn(char), 3, 5) == GLYPHS[char]
    # 横に続く点は、1つの矩形にまとめる。命令は、塗りつぶした矩形だけで、色は、渡した色。
    assert len(commands) == sum(len(row.replace(".", " ").split()) for row in GLYPHS[char])
    assert all(command.kind == "rect" and command.col == 7 for command in commands)
    assert all(0 <= x and x + w <= 9 and 0 <= y and y + h <= 15 and h == 3 and w % 3 == 0 for x, y, w, h in moved)


@pytest.mark.parametrize("text, scale, width", [("", 3, 0), ("8", 3, 9), ("88", 3, 20), ("888", 3, 31), ("8-R", 3, 31), ("888", 1, 13), ("8888", 2, 30)])
def test_digits_width_is_the_width_that_was_drawn(text, scale, width):
    canvas = Canvas()
    assert big_text(canvas, 5, 5, text, 7, scale) == big_text_width(text, scale) == width
    assert GAP == 2
    if text:
        # 両端の字（8 と R）は、左右の端まで点がある。
        assert min(command.x for command in canvas.commands) == 5 and max(command.x + command.w for command in canvas.commands) == 5 + width
    else:
        assert canvas.commands == []


@pytest.mark.parametrize("text", ["12A", " 87", "r", "8.7", "+3"])
def test_digits_unknown_characters_are_an_error_and_nothing_is_drawn(text):
    # 無い字を、黙って空けない（空白も。頭の空きは、呼ぶ側が、右にそろえて空ける）。
    canvas = Canvas()
    with pytest.raises(ValueError):
        big_text(canvas, 0, 0, text, 7, 3)
    assert canvas.commands == []
