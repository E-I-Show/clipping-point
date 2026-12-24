"""入力アダプタ。Pyxelの入力を読んで、入力フレームを作る（cp_app の中だけで使う）。

このモジュールは pyxel をimportしない。Pyxel（のモジュール）は引数で受ける。テストから偽の実装で確かめるため。
値の範囲をそろえるだけにする。遊びの除去と応答カーブは入れない（操作補正に置く）。
読み方は、ボタンとキーが btn（押している）と btnp（押した瞬間。引数は付けない）、軸が btnv。
取り違えると、Pyxelの中で落ちる（軸のキーを btn で読む、ボタンのキーを btnv で読む）。
舵は左が正。Pyxelの左スティックの軸は右が正なので、ここで符号を反転する。
「押した瞬間」は btnp で読む。前のtickとの差からは作らない（1回の更新の中で押して離す、短い押しを落とさないため）。
割り当ては、Pyxelの定数の名前（文字列）の表で持つ。作るとき（起動時）に、全部の名前を引く。無い名前は、そこで落ちる。
割り当ての元は、正本の「操作・HUD・サウンド」の操作の表。Esc（ポーズと戻る）とメニュー操作は、設計と細目で足した分。
ペダルの割り当て（cp_core.options の PEDALS）で変わるのは、アクセルとブレーキのアナログ値を読む所だけ。キーと、A、B のボタンは、
どの割り当てでも、デジタル値に入る（正本の操作の表）。割り当てから外れた軸は、読まない（触れていないトリガーが、値を足さないように）。
  trigger   両トリガー（ブラウザ版の読み方は、read() の注）
  button    軸を読まない。アナログ値は0
  r_stick   右スティックの上がアクセル、下がブレーキ
入力フレームに入らないキーは、1つだけ：走行の画面に、HUDか、開発用の表示 debug の、どちらを出すかの切り替え（DEBUG_KEY。debug_pressed()）。世界の入力の要約値と、
台本に混ざらない。コントローラーには割り当てない。
"""
from cp_core.input_frame import InputFrame
from cp_core.options import PEDALS, PEDALS_R_STICK, PEDALS_TRIGGER

AXIS_MAX = 32767  # Pyxelが渡す軸の値の最大（スティックは −32768〜32767、トリガーは 0〜32767）

# 軸のキー。btnv で読む。
STEER_AXIS = "GAMEPAD1_AXIS_LEFTX"  # 右が正で届く
THROTTLE_AXIS = "GAMEPAD1_AXIS_TRIGGERRIGHT"
BRAKE_AXIS = "GAMEPAD1_AXIS_TRIGGERLEFT"
PEDAL_STICK_AXIS = "GAMEPAD1_AXIS_RIGHTY"  # 右スティックの上下。下が正で届く
# ボタンとキー。btn と btnp で読む。同じキーが2つの値に入る所がある（矢印の左右は舵とメニュー、Z はアクセルと決定）。
STEER_LEFT_KEYS = ("KEY_LEFT", "GAMEPAD1_BUTTON_DPAD_LEFT")
STEER_RIGHT_KEYS = ("KEY_RIGHT", "GAMEPAD1_BUTTON_DPAD_RIGHT")
THROTTLE_KEYS = ("KEY_Z", "GAMEPAD1_BUTTON_A")
BRAKE_KEYS = ("KEY_X", "GAMEPAD1_BUTTON_B")
# 入力フレームのボタンの名 → キー。どれか1つでも押していれば、押している。
BUTTON_KEYS = {
    "shift_up": ("KEY_S", "GAMEPAD1_BUTTON_X"),
    "shift_down": ("KEY_A", "GAMEPAD1_BUTTON_Y"),
    "view": ("KEY_C", "GAMEPAD1_BUTTON_BACK"),
    "pause": ("KEY_RETURN", "KEY_ESCAPE", "GAMEPAD1_BUTTON_START"),
    "up": ("KEY_UP", "GAMEPAD1_BUTTON_DPAD_UP"),
    "down": ("KEY_DOWN", "GAMEPAD1_BUTTON_DPAD_DOWN"),
    "left": ("KEY_LEFT", "GAMEPAD1_BUTTON_DPAD_LEFT"),
    "right": ("KEY_RIGHT", "GAMEPAD1_BUTTON_DPAD_RIGHT"),
    "confirm": ("KEY_Z", "KEY_RETURN", "GAMEPAD1_BUTTON_A", "GAMEPAD1_BUTTON_START"),
    "back": ("KEY_X", "KEY_ESCAPE", "GAMEPAD1_BUTTON_B"),
}
CROSS_BUTTONS = ("up", "down", "left", "right")  # 十字キーが入る、ボタンの名。舵のデジタル値のキーも、この中にある
DEBUG_KEY = "KEY_F2"  # debug の切り替え。入力フレームには入れない（F1 は、ブラウザがヘルプを開くことがある）
NO_BUTTONS = frozenset()


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


class PyxelInput:
    """Pyxelから入力フレームを作る。pyxel は、Pyxelのモジュール（テストでは偽の実装）。"""

    def __init__(self, pyxel) -> None:
        self._btn, self._btnp, self._btnv = pyxel.btn, pyxel.btnp, pyxel.btnv
        # 無い名前は、ここ（起動時）で AttributeError になる。
        self._steer_axis, self._throttle_axis, self._brake_axis, self._pedal_stick_axis = (
            getattr(pyxel, name) for name in (STEER_AXIS, THROTTLE_AXIS, BRAKE_AXIS, PEDAL_STICK_AXIS)
        )
        self._debug_key = getattr(pyxel, DEBUG_KEY)
        # 1 tickに、同じキーを2度読まない。読むキーを、重なりを除いて並べ、1つずつにビットを割り当てる。
        # 読んだ結果は、ビットを重ねた整数1つにまとめる（ブラウザ版では、辞書やジェネレータで組み立てるより軽い。実測）。
        groups = (STEER_LEFT_KEYS, STEER_RIGHT_KEYS, THROTTLE_KEYS, BRAKE_KEYS, *BUTTON_KEYS.values())
        bit_of = {name: 1 << index for index, name in enumerate(dict.fromkeys(name for group in groups for name in group))}
        self._keys = tuple((bit, getattr(pyxel, name)) for name, bit in bit_of.items())  # (ビット, Pyxelのキーの値)

        def mask(names: tuple) -> int:
            return sum(bit_of[name] for name in names)

        self._steer_left, self._steer_right = mask(STEER_LEFT_KEYS), mask(STEER_RIGHT_KEYS)
        self._throttle, self._brake = mask(THROTTLE_KEYS), mask(BRAKE_KEYS)
        self._cross = mask(tuple(name for button in CROSS_BUTTONS for name in BUTTON_KEYS[button]))  # 十字キーと矢印。スワイプで舵を切っている間は、捨てる
        self._buttons = tuple((name, mask(keys)) for name, keys in BUTTON_KEYS.items())  # (ボタンの名, そのキーのビット)
        self.reads = 0  # read() を呼んだ回数。検証が、1 tickに1度だけ呼ばれていることを見るのに使う

    def debug_pressed(self) -> bool:
        """debug の切り替えのキーを、このtickに押した瞬間か。入力フレームには入れない。read() の回数にも数えない。"""
        return bool(self._btnp(self._debug_key))

    def read(self, is_web: bool, direct, pedals: str, swipe=None) -> InputFrame:
        """入力フレームを1つ作る。1 tickに1度だけ呼ぶ。

        is_web は、ブラウザ版かどうか。direct は、直読みの結果（左トリガー, 右トリガー）。直読みができなければ None。
        pedals は、ペダルの割り当て（PEDALS のどれか）。直読みは trigger のときだけなので、ほかの割り当てで direct を渡すのは誤り。
        swipe は、スワイプの舵の値（cp_app/input_touch.py。−1〜1、左が正）。舵の指が触れていなければ None。値があるtickは、それが舵のアナログ値になり、
        左スティックは読まない。舵のデジタル値と、上下左右のボタンも捨てる（隠した十字の絵の上の指が、十字キーの押しとしても届くので。捨てないと、
        デジタル操作と見なされて、少し動かしただけで、いっぱいに切れる）。
        trigger の、トリガーの読み方は3通り。
          デスクトップ版：Pyxelの軸の値を 0〜1 に直して、アナログ値に入れる。
          ブラウザ版で、直読みができた：直読みの値（左がブレーキ、右がアクセル）を 0〜1 に丸めて、アナログ値に入れる。
            Pyxel経由のトリガーは読まない（2値で届く。デジタル値へ入れると、アナログで踏んでいるのに、デジタル操作と見なされる）。
          ブラウザ版で、直読みができない：Pyxel経由のトリガーが0より大きければ、デジタル値を1にする。アナログ値は0のまま。
        r_stick と button は、デスクトップ版もブラウザ版も同じ。右スティックは、左スティックと同じく、Pyxelの軸で読む（ブラウザ版の実物で通すのは、
        選ぶ画面を作る段1の「操作設定」の区切り）。
        """
        if pedals not in PEDALS:
            raise ValueError(f"pedals must be one of {PEDALS}, got {pedals!r}")
        if direct is not None and not is_web:
            raise ValueError("direct trigger values are read only in the browser")
        if direct is not None and pedals != PEDALS_TRIGGER:
            raise ValueError(f"direct trigger values are used only with the pedals {PEDALS_TRIGGER!r}, got {pedals!r}")
        if swipe is not None and not is_web:
            raise ValueError("the swipe steering is read only in the browser")
        self.reads += 1
        btn, btnp, btnv = self._btn, self._btnp, self._btnv
        down = hit = 0  # 押しているキーのビットと、押した瞬間のキーのビット
        for bit, key in self._keys:
            if btn(key):
                down |= bit
            if btnp(key):
                hit |= bit
        if swipe is None:
            steer_analog = _clamp(-btnv(self._steer_axis) / AXIS_MAX, -1.0, 1.0)  # 左が正に直す
        else:
            steer_analog = _clamp(swipe, -1.0, 1.0)
            down, hit = down & ~self._cross, hit & ~self._cross
        throttle_digital, brake_digital = int(bool(down & self._throttle)), int(bool(down & self._brake))
        throttle_analog = brake_analog = 0.0  # button は、軸を読まないので、このまま
        if pedals == PEDALS_R_STICK:
            stick = btnv(self._pedal_stick_axis)  # 上が負
            throttle_analog, brake_analog = _clamp(-stick / AXIS_MAX, 0.0, 1.0), _clamp(stick / AXIS_MAX, 0.0, 1.0)
        elif pedals == PEDALS_TRIGGER and direct is not None:
            left, right = direct
            throttle_analog, brake_analog = _clamp(float(right), 0.0, 1.0), _clamp(float(left), 0.0, 1.0)
        elif pedals == PEDALS_TRIGGER and is_web:
            throttle_digital = 1 if throttle_digital or btnv(self._throttle_axis) > 0 else 0
            brake_digital = 1 if brake_digital or btnv(self._brake_axis) > 0 else 0
        elif pedals == PEDALS_TRIGGER:
            throttle_analog = _clamp(btnv(self._throttle_axis) / AXIS_MAX, 0.0, 1.0)
            brake_analog = _clamp(btnv(self._brake_axis) / AXIS_MAX, 0.0, 1.0)
        return InputFrame(
            steer_analog=steer_analog,
            steer_digital=int(bool(down & self._steer_left)) - int(bool(down & self._steer_right)),  # 両方なら0
            throttle_analog=throttle_analog,
            throttle_digital=throttle_digital,
            brake_analog=brake_analog,
            brake_digital=brake_digital,
            held=frozenset(name for name, mask in self._buttons if down & mask) if down else NO_BUTTONS,
            pressed=frozenset(name for name, mask in self._buttons if hit & mask) if hit else NO_BUTTONS,
        )
