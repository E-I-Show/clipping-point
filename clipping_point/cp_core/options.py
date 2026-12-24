"""走らせ方（RunOptions）と、開始の指定（StartSpec）。純Python。決まりは docs/design/stage1.md の「走らせ方」と「開始の指定」。

走らせ方は、世界（cp_core.sim の Sim）を作るときに、車とコースの id の次に渡す、書き換えられない1つの値。
  アシストのONとOFF、調整項目の段階（アナログ操作の組と、デジタル操作の組）、ペダルの割り当て、変速の方式（ATかMT）、セッティングの段階
既定の値は、置かない。アプリは保存した設定と操作設定から（cp_core/flow.py の default_start()）、道具は tools/input_reference.py の1か所から作る。
省いて黙って既定で走ると、道具とアプリの食い違いに気づけない。
開始の指定は、車、コース、走らせ方の組。検証の口から、アプリへJSONで渡す（デスクトップ版は環境変数 CP_SMOKE_START、ブラウザ版は
window.CP_PROBE の start）。JSONに書いた形は、次のとおり（as_value() が作り、start_from_value() が読む）。
  {"car": "kazane", "track": "test_loop",
   "options": {"assist": true, "analog": [8つ], "digital": [8つ], "pedals": "trigger", "transmission": "AT", "setup": [6つ]}}
    analog、digital   調整項目の段階（1〜5の整数）。並びは cp_core.controls の ITEMS
    pedals            ペダルの割り当て（PEDALS のどれか）
    transmission      変速の方式（TRANSMISSIONS のどれか。設定（cp_core.profile）の変速と、同じ名）
    setup             セッティングの段階（1〜5の整数。ステアリングは1〜3）。並びは cp_core.setup の ITEMS、標準は STANDARD
画面の名と視点は、入れない（渡した回は、いつも走行で始まり、視点は、画面の状態が持つ）。
形の違い（型、段階の数、段階の範囲、知らない鍵、足りない鍵）は、作るときに ValueError。文に、鍵の名を入れる。
車とコースの id が、読み込んだ定義にあるかは、ここでは見ない（世界を作るときに、分かる文で止まる）。
"""
from dataclasses import dataclass

from cp_core import setup as car_setup

PEDALS_TRIGGER, PEDALS_BUTTON, PEDALS_R_STICK = PEDALS = ("trigger", "button", "r_stick")  # ペダルの割り当て（操作設定の TRIGGER、BUTTON、R-STICK）
TRANSMISSION_AT, TRANSMISSION_MT = TRANSMISSIONS = ("AT", "MT")  # 変速の方式。設定（cp_core.profile）の、選べる値も、ここから引く
LEVEL_COUNT = 8  # 段階の組の長さ。調整項目の数（cp_core.controls の ITEMS）と同じ
LEVEL_MIN, LEVEL_MAX = 1, 5  # 調整項目の段階の範囲
START_KEYS = ("car", "track", "options")  # 開始の指定の鍵
OPTION_KEYS = ("assist", "analog", "digital", "pedals", "transmission", "setup")  # 開始の指定の、options の中の鍵


def _check_levels(name: str, levels) -> None:
    """段階の組。8つの、1〜5の整数（bool は受けない）。"""
    if type(levels) is not tuple or len(levels) != LEVEL_COUNT:
        raise ValueError(f"{name} must be a tuple of {LEVEL_COUNT} levels, got {levels!r}")
    for level in levels:
        if type(level) is not int or not LEVEL_MIN <= level <= LEVEL_MAX:
            raise ValueError(f"{name} has {level!r}: a level is an integer in {LEVEL_MIN}..{LEVEL_MAX}")


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOptions:
    """走らせ方。作るときに、型と範囲を検査する。既定の値は、無い。"""

    assist: bool  # アシスト。ON が真
    analog_levels: tuple  # 調整項目の段階。アナログ操作の組。並びは cp_core.controls の ITEMS
    digital_levels: tuple  # 同じく、デジタル操作の組
    pedals: str  # ペダルの割り当て。PEDALS のどれか
    transmission: str  # 変速の方式。TRANSMISSIONS のどれか
    setup: tuple  # セッティングの段階。並びは cp_core.setup の ITEMS（6つ）、標準は STANDARD

    def __post_init__(self) -> None:
        if type(self.assist) is not bool:
            raise ValueError(f"assist must be true or false, got {self.assist!r}")
        _check_levels("analog_levels", self.analog_levels)
        _check_levels("digital_levels", self.digital_levels)
        if type(self.pedals) is not str or self.pedals not in PEDALS:
            raise ValueError(f"pedals must be one of {PEDALS}, got {self.pedals!r}")
        if type(self.transmission) is not str or self.transmission not in TRANSMISSIONS:
            raise ValueError(f"transmission must be one of {TRANSMISSIONS}, got {self.transmission!r}")
        car_setup.check_levels(self.setup)


@dataclass(frozen=True, slots=True)
class StartSpec:
    """開始の指定。世界と3Dの場面を、同じ1つの値から作る。"""

    car: str  # 車の id
    track: str  # コースの id
    options: RunOptions  # 走らせ方

    def __post_init__(self) -> None:
        for name, value in (("car", self.car), ("track", self.track)):
            if type(value) is not str or not value:
                raise ValueError(f"{name} must be an id (a non-empty text), got {value!r}")
        if type(self.options) is not RunOptions:
            raise ValueError(f"options must be a RunOptions, got {type(self.options).__name__}")

    def as_value(self) -> dict:
        """JSONに書ける辞書。start_from_value() の逆。"""
        options = self.options
        return {
            "car": self.car, "track": self.track,
            "options": {
                "assist": options.assist, "analog": list(options.analog_levels), "digital": list(options.digital_levels),
                "pedals": options.pedals, "transmission": options.transmission, "setup": list(options.setup),
            },
        }


def _fields_of(where: str, value, keys: tuple) -> list:
    """辞書 value から、keys の値を、順に取り出す。辞書でない、知らない鍵がある、足りない鍵がある、は ValueError。"""
    if type(value) is not dict:
        raise ValueError(f"{where} must be an object, got {value!r}")
    unknown, missing = sorted(set(value) - set(keys)), [key for key in keys if key not in value]
    if unknown or missing:
        raise ValueError(f"{where}: unknown keys {unknown}, missing keys {missing}")
    return [value[key] for key in keys]


def start_from_value(value) -> StartSpec:
    """JSONを読んだ値から、開始の指定を作る。形が違えば ValueError。"""
    car, track, options = _fields_of("start", value, START_KEYS)
    assist, analog, digital, pedals, transmission, setup = _fields_of("start.options", options, OPTION_KEYS)
    for name, levels in (("analog", analog), ("digital", digital), ("setup", setup)):
        if type(levels) is not list:
            raise ValueError(f"start.options.{name} must be a list of levels, got {levels!r}")
    made = RunOptions(assist=assist, analog_levels=tuple(analog), digital_levels=tuple(digital), pedals=pedals, transmission=transmission, setup=tuple(setup))
    return StartSpec(car, track, made)
