"""保存する項目（純Python）。決まりは docs/design/overview.md の「決定性と保存」の「保存するもの」。

いまの保存の鍵は2つ。タイムの記録、セッティング、リプレイ、ゴーストは、作る段で足す。
  settings  設定（Settings）。音量、変速、アシスト、視点、レースの通し番号、滑りに合わせるカメラ。既定値は、型の中に持つ
  controls  操作設定（ControlSettings）。調整項目の段階（アナログ操作の組と、デジタル操作の組）と、ペダルの割り当て。既定は、型の中に持たない。読み込みの
            関数が、引数で受ける（元は、定義データの既定の段階と TRIGGER。cp_core/flow.py の default_controls()）。段の途中で既定を変えても、
            保存した人の値は、変わらない
保存は、保存の口（cp_core.storage の SaveStore）だけを通す。本体は JSON（鍵の順をそろえ、空白を入れない。UTF-8）。
鍵ごとの違い（鍵の名、形式バージョン、値の型、移行の表）は、組（SavedKey）で持ち、読み書きは、どの鍵も、同じ関数で行う。
項目ごとの規則（型、範囲、選べる値）は、型の宣言に1つだけ書く。値の検査も、本体への直し方も、保存する項目の一覧（schema）も、そこから作る。
読むときは、知らない項目、足りない項目、型や範囲の外を、どれも読めない値として扱う（半分だけ読まない）。
項目を足す、消す、型、範囲、選べる値を変えるときは、形式バージョンを上げる（下の表）。NOT_SAVED に理由つきで入れるだけで済むのは、まだ1度も保存していない、
新しい項目だけ。保存していた項目を NOT_SAVED へ移すと、本体の形が変わるので、同じく上げる。
保存する項目の一覧の写し（tests/snapshots/profile_schema.json）が、決めずに変えたことを拾う。取り直しの口（tools/fingerprint.py --update）は、項目が変わったのに
形式バージョンが同じ鍵を、名を挙げて知らせる。
形式バージョンの決まり（鍵ごと）：
  人にHTMLを渡す前                 形式バージョンを1のままにしてよい（古い保存が、まだ人の手元に無い）
  渡した後（段0の仕上げから後）    保存する項目、型、範囲、選べる値を変えるたびに、形式バージョンを上げる。人の手元のブラウザに、
                                   前のHTMLの保存が残っている。据え置くと、前のHTMLが、新しいHTMLの設定を、壊れた値として退避し、
                                   次に新しいHTMLを開いたときに、退避した値も上書きされる。上げてあれば、前のHTMLは触れずに残す
  公開（段4の終わり）まで          移行を書かずに、古い形式バージョンの値を退避でよい（人の試しのデータ）
  公開の後                         上げるたびに、移行を書く（SavedKey の migrations）。移行の関数は、残し続ける

読み込み（load_all）は、StorageError を外へ出さない（起動時に通るので、例外が出ると、起動のたびに止まる）。
鍵1つの読み込み（load）の結果は、値、知らせの1行、その鍵に書いてよいか、の3つ。片方の鍵が壊れていても、もう片方は、ふつうに読む。
  鍵が無い                                   既定値、知らせ無し、書いてよい。保存先には何もしない
  いまの形式バージョンで、読めた             読んだ値、知らせ無し、書いてよい
  古い形式バージョンで、移行が全部通った     移行した値、知らせ無し、書いてよい（書き直しは、次の保存で）
  新しい形式バージョン                       既定値、新しい形式バージョンの文、書いてよくない。保存先には何もしない
  壊れた値                                   既定値、読めないの文、書いてよい。「<鍵>.bad」へ退避して、既定値で書き直す
      （封筒が読めない、本体が読めない、移行の表に無い古い形式バージョン、移行が失敗。書き直しが失敗しても、結果は変えない）
  壊れた値で、退避が失敗した                 既定値、読めないの文、書いてよくない。元の鍵に触れない
  保存先の読みが失敗した                     既定値、保存先が読めないの文、書いてよくない。保存先には何もしない
「書いてよいか」は、保存の係が、書くかを決めるための値。新しい形式バージョンの値を上書きしない守りは、保存の口の put にある。

書くのは、保存の係（Keeper）だけ（ほかに書くのは、壊れた値の書き直しと、検証の往復）。いつ書くかは、画面の状態（cp_core/flow.py）が決める。
何を書くかは、ここが決める：最後に読めたか書けた値と違う鍵だけを、鍵ごとに1回。起動時には、書かない。
"""
import json
from dataclasses import dataclass, field, fields, replace

from cp_core.controls import ITEMS  # 調整項目の並び（段階の組の並び）
from cp_core.options import LEVEL_MAX, LEVEL_MIN, PEDALS, PEDALS_R_STICK, PEDALS_TRIGGER, TRANSMISSIONS  # 選べる値と範囲は、走らせ方と、同じ組
from cp_core.storage import (
    NOTICE_BACKEND_UNREADABLE,
    NOTICE_NEWER_VERSION,
    NOTICE_NOT_SAVED,
    NOTICE_UNREADABLE,
    CorruptError,
    NewerVersionError,
    SaveStore,
    StorageError,
)

# 保存しない項目。{"クラス.項目": "理由"}。ここに無い項目は、全部保存する。いまは、保存しない項目が無い。
NOT_SAVED = {}
SELFCHECK_NAMESPACE = "selfcheck"  # 検証の口で、保存の往復を回す名前空間。ふつうの保存（main）には触れない
# 設定の範囲と既定値は、型の中に持つ（定義データへは、移さない）。音量は0〜10の11段階で、10が、定義データの大きさのまま。
# 仮の値：設計の「保存するもの」の表から置いた。音量の既定は、段1の「走行音」の区切りで、真ん中の5から8に変えた（5だと小さい）。段4で合わせる。
VOLUME_MIN, VOLUME_MAX = 0, 10
VIEWS = ("chase", "bumper")  # 視点。後方追従と、バンパー


class ProfileError(ValueError):
    """保存の本体が、保存する項目として読めない。load の外へは出ない。"""


# --- 項目の規則。値の検査（check）、本体への直し方（dump、load）、一覧に書く形（shape） ---
class Rule:
    """規則の親。本体（JSON）へは、値を、そのまま書く。"""

    def dump(self, value):
        """値を、JSONに書ける形にする。"""
        return value

    def load(self, value):
        """dump の逆。形の違う値は、そのまま返す（検査が落とす）。"""
        return value


@dataclass(frozen=True)
class Whole(Rule):
    """bool でない整数で、low 以上（high があれば、high 以下）。"""

    low: int
    high: int | None = None

    def check(self, name: str, value) -> None:
        if type(value) is not int:
            raise TypeError(f"{name}={value!r} must be int (bool and float are not accepted)")
        if value < self.low or (self.high is not None and value > self.high):
            raise ValueError(f"{name}={value!r} must be in {self.low}..{'' if self.high is None else self.high}")

    def shape(self) -> dict:
        return {"type": "int", "min": self.low, "max": self.high}


@dataclass(frozen=True)
class OneOf(Rule):
    """決まった文字列の、どれか1つ。"""

    choices: tuple

    def check(self, name: str, value) -> None:
        if type(value) is not str:
            raise TypeError(f"{name}={value!r} must be str")
        if value not in self.choices:
            raise ValueError(f"{name}={value!r} must be one of {self.choices}")

    def shape(self) -> dict:
        return {"type": "str", "choices": list(self.choices)}


class YesNo(Rule):
    """真偽。整数を受けない（JSONの true と 1 を取り違えない）。"""

    def check(self, name: str, value) -> None:
        if type(value) is not bool:
            raise TypeError(f"{name}={value!r} must be bool (int is not accepted)")

    def shape(self) -> dict:
        return {"type": "bool"}


class Levels(Rule):
    """調整項目の段階の組。並びは controls.ITEMS（一覧に、並びも書く。並びを替えると、保存した値の意味が変わるため）。本体では、並び（list）。"""

    each = Whole(LEVEL_MIN, LEVEL_MAX)

    def check(self, name: str, value) -> None:
        if type(value) is not tuple:
            raise TypeError(f"{name}={value!r} must be a tuple of levels")
        if len(value) != len(ITEMS):
            raise ValueError(f"{name}={value!r} must have {len(ITEMS)} levels")
        for item, level in zip(ITEMS, value, strict=True):
            self.each.check(f"{name}.{item}", level)

    def dump(self, value):
        return list(value)

    def load(self, value):
        return tuple(value) if type(value) is list else value

    def shape(self) -> dict:
        return {"type": "levels", "order": list(ITEMS), "min": self.each.low, "max": self.each.high}


def _item(rule: Rule, **default):
    """保存する型の、項目1つ。既定値は default=… で渡す（渡さなければ、既定の無い項目）。"""
    return field(metadata={"rule": rule}, **default)


def _check_items(value) -> None:
    for item in fields(value):
        item.metadata["rule"].check(item.name, getattr(value, item.name))


# --- 保存する型 ---
@dataclass(frozen=True)
class Settings:
    """設定。作るときに、型と範囲を検査する。"""

    sfx_volume: int = _item(Whole(VOLUME_MIN, VOLUME_MAX), default=8)  # 効果音の音量（走行音も）。0は無音
    bgm_volume: int = _item(Whole(VOLUME_MIN, VOLUME_MAX), default=8)  # BGMの音量
    transmission: str = _item(OneOf(TRANSMISSIONS), default="AT")  # 変速。"AT" か "MT"
    assist: bool = _item(YesNo(), default=True)  # アシスト。ON が真
    view: str = _item(OneOf(VIEWS), default="chase")  # 視点。"chase"（後方追従）か "bumper"（バンパー）
    race_serial: int = _item(Whole(0), default=0)  # レースの通し番号
    drift_camera: bool = _item(YesNo(), default=True)  # 車が滑ったとき、後方追従のカメラを、進む向きへ合わせるか（DRIFT CAM）。ON が真

    def __post_init__(self) -> None:
        _check_items(self)


@dataclass(frozen=True, kw_only=True)
class ControlSettings:
    """操作設定。作るときに、型と範囲を検査する。既定の値は、置かない（頭の注）。名を付けて渡す（2つの段階の組を、取り違えない）。"""

    analog_levels: tuple = _item(Levels())  # 調整項目の段階。アナログ操作の組
    digital_levels: tuple = _item(Levels())  # 同じく、デジタル操作の組
    pedals: str = _item(OneOf(PEDALS))  # ペダルの割り当て

    def __post_init__(self) -> None:
        _check_items(self)


@dataclass(frozen=True)
class SavedKey:
    """保存の鍵1つの、決まりの組。"""

    name: str  # 保存の鍵
    version: int  # いまの形式バージョン
    cls: type  # 値の型。本体への直しと、その逆は、この型の項目の規則から作る
    # 移行の表。{古い形式バージョン: 関数}。関数は、その形式バージョンの本体（JSONを読んだ辞書）を受けて、次の形式バージョンの辞書を返す。
    # 古い形式バージョンの値は、いまの形式バージョンになるまで、順に通す。
    migrations: dict = field(default_factory=dict)


def _settings_from_1(data: dict) -> dict:
    """設定の、形式バージョン1から2へ。drift_camera を足した（段1の2回目の試走の後）。前の保存には無いので、既定の値。ほかの値は、そのまま。"""
    return {**data, "drift_camera": Settings().drift_camera}


SETTINGS = SavedKey("settings", 2, Settings, {1: _settings_from_1})  # 設定
CONTROLS = SavedKey("controls", 1, ControlSettings)  # 操作設定
SAVED_KEYS = (SETTINGS, CONTROLS)  # 保存の鍵の全部。保存する項目の一覧（schema）は、ここから作る
# 往復の見本。全部の項目が、既定値と違う（段階は、8つとも。アナログの組とデジタルの組どうしも、8つとも違う）。アプリの保存の往復（selfcheck）、
# テストの往復、道具が使う。
SELFCHECK_SETTINGS = Settings(sfx_volume=3, bgm_volume=6, transmission="MT", assist=False, view="bumper", race_serial=12, drift_camera=False)
SELFCHECK_CONTROLS = ControlSettings(analog_levels=(1, 2, 4, 5, 3, 1, 2, 5), digital_levels=(2, 1, 3, 1, 4, 2, 1, 4), pedals=PEDALS_R_STICK)
SELFCHECK_SAMPLES = ((SETTINGS, SELFCHECK_SETTINGS), (CONTROLS, SELFCHECK_CONTROLS))


@dataclass(frozen=True)
class Loaded:
    """鍵1つの、読み込みの結果。"""

    value: object  # 値（鍵の型）
    notice: str  # 知らせの1行。無ければ空
    writable: bool  # その鍵に書いてよいか。保存の係が見る。守りではない（守りは SaveStore.put）


@dataclass(frozen=True)
class Saved:
    """全部の鍵の、読み込みの結果のまとまり。"""

    settings: Settings
    controls: ControlSettings
    notice: str  # 知らせの1行（多くて1つ）。無ければ空
    writable: frozenset  # 書いてよい鍵の名の集まり

    def __post_init__(self) -> None:
        for name, kind in (("settings", Settings), ("controls", ControlSettings), ("notice", str), ("writable", frozenset)):
            if type(getattr(self, name)) is not kind:
                raise TypeError(f"{name} must be a {kind.__name__}, got {type(getattr(self, name)).__name__}")


def saved_items(cls) -> tuple:
    """cls の、保存する項目（NOT_SAVED に無いもの）。"""
    return tuple(item for item in fields(cls) if f"{cls.__name__}.{item.name}" not in NOT_SAVED)


def schema() -> dict:
    """保存する項目の一覧。{鍵: {"version": 形式バージョン, "items": {項目: 型、範囲、選べる値}}}。

    保存する項目の一覧の写し（tests/snapshots/profile_schema.json）は、これから作る。既定値は、入れない（既定値だけの変更では、形式バージョンを上げない）。
    """
    return {
        key.name: {"version": key.version, "items": {item.name: item.metadata["rule"].shape() for item in saved_items(key.cls)}} for key in SAVED_KEYS
    }


# --- 本体への直しと、その逆 ---
def to_plain(value) -> dict:
    """保存する値を、JSONにそのまま書ける辞書にする。保存しない項目は入れない。"""
    if type(value) not in [key.cls for key in SAVED_KEYS]:
        raise TypeError(f"{type(value).__name__} is not a saved type")
    return {item.name: item.metadata["rule"].dump(getattr(value, item.name)) for item in saved_items(type(value))}


def from_plain(key: SavedKey, data, default):
    """to_plain の逆。知らない項目、足りない項目、型や範囲の外は ProfileError（半分だけ読まない）。保存しない項目は、default から取る。"""
    if type(data) is not dict:
        raise ProfileError(f"{key.name} must be an object, got {type(data).__name__}")
    rules = {item.name: item.metadata["rule"] for item in saved_items(key.cls)}
    unknown, missing = sorted(set(data) - set(rules)), sorted(set(rules) - set(data))
    if unknown or missing:
        raise ProfileError(f"{key.name}: unknown items {unknown}, missing items {missing}")
    try:
        return replace(default, **{name: rules[name].load(value) for name, value in data.items()})
    except (TypeError, ValueError) as exc:
        raise ProfileError(f"{key.name}: {exc}") from exc


def encode(value) -> bytes:
    """保存する値を、保存の本体にする。JSON（鍵の順をそろえ、空白を入れない。UTF-8）。"""
    return json.dumps(to_plain(value), sort_keys=True, separators=(",", ":")).encode("utf-8")


def decode(key: SavedKey, payload: bytes, version: int, default):
    """保存の本体を、値にする。version が古ければ、移行の表を、いまの形式バージョンになるまで順に通す。読めなければ ProfileError。"""
    try:
        data = json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError) as exc:  # UTF-8でない、JSONでない、入れ子が深すぎる
        raise ProfileError(f"{key.name}: not JSON: {type(exc).__name__}: {exc}") from exc
    if type(version) is not int or not 1 <= version <= key.version:
        raise ProfileError(f"{key.name}: format version {version!r} cannot be read (this build reads up to {key.version})")
    while version < key.version:
        migrate = key.migrations.get(version)
        if migrate is None:
            raise ProfileError(f"{key.name}: no migration from format version {version}")
        try:
            data = migrate(data)
        except Exception as exc:  # noqa: BLE001 - 移行の関数の中の、どの失敗も、読めない値として扱う
            raise ProfileError(f"{key.name}: migration from format version {version} failed: {type(exc).__name__}: {exc}") from exc
        version += 1
    return from_plain(key, data, default)


# --- 読み書き ---
def _check_type(key: SavedKey, value) -> None:
    if type(value) is not key.cls:
        raise TypeError(f"{key.name} must be a {key.cls.__name__}, got {type(value).__name__}")


def save(store: SaveStore, key: SavedKey, value) -> None:
    """鍵1つを書く。StorageError（書けない、新しい形式バージョンの値がある、など）は、そのまま外へ出す。

    呼ぶのは、保存の係（Keeper）と、壊れた値の書き直しと、検証の往復（selfcheck）だけ。
    """
    _check_type(key, value)
    store.put(key.name, encode(value), key.version)


def load(store: SaveStore, key: SavedKey, default) -> Loaded:
    """鍵1つを読み込む。StorageError（子を含む）を外へ出さない。場合ごとの扱いは、頭の注の表のとおり。default は、読めないときの値。"""
    _check_type(key, default)
    try:
        got = store.get(key.name)
    except CorruptError:
        return _set_aside(store, key, default)
    except StorageError:
        return Loaded(default, NOTICE_BACKEND_UNREADABLE, False)
    if got is None:
        return Loaded(default, "", True)
    version, payload = got
    if version > key.version:
        return Loaded(default, NOTICE_NEWER_VERSION, False)
    try:
        value = decode(key, payload, version, default)
    except ProfileError:
        return _set_aside(store, key, default)
    return Loaded(value, "", True)


def _set_aside(store: SaveStore, key: SavedKey, default) -> Loaded:
    """壊れた値の扱い。「<鍵>.bad」へ退避して、既定値で書き直す。ほかの鍵には、触れない。"""
    try:
        store.quarantine(key.name)
    except StorageError:
        return Loaded(default, NOTICE_UNREADABLE, False)  # 退避できない。元の鍵に触れない
    try:
        save(store, key, default)
    except StorageError:
        pass  # 書き直しが失敗しても、結果は変えない（鍵が無い状態と同じ）
    return Loaded(default, NOTICE_UNREADABLE, True)


def load_all(store: SaveStore, default_controls: ControlSettings) -> Saved:
    """全部の鍵を、1つずつ読み込む。default_controls は、操作設定が無いか、読めないときの値。知らせは多くて1つ（設定のほうが先）。"""
    settings, controls = load(store, SETTINGS, Settings()), load(store, CONTROLS, default_controls)
    writable = frozenset(key.name for key, loaded in ((SETTINGS, settings), (CONTROLS, controls)) if loaded.writable)
    return Saved(settings.value, controls.value, settings.notice or controls.notice, writable)


class Keeper:
    """保存の係。比べる元は、鍵ごとの、最後に読めたか、書けた値。"""

    def __init__(self, store: SaveStore, saved: Saved) -> None:
        """store は、saved を読んだ保存の口。作るだけでは、何も書かない。"""
        self._store = store
        self._writable = saved.writable
        self._known = {SETTINGS.name: saved.settings, CONTROLS.name: saved.controls}

    def keep(self, settings: Settings, controls: ControlSettings) -> str:
        """比べる元と違う鍵だけを、1回ずつ書く。返すのは、替えた値が残らないときの知らせの1行（無ければ空。設定のほうが先）。StorageError を外へ出さない。

        書けなかった鍵の、比べる元は、進めない（次に呼ばれた時に、また書く）。書いてよくない鍵には、書かずに、残らないことだけを知らせる（起動時の知らせ
        だけでは、退避できて書ける場合と、同じ文なので、見分けられない。もう片方の鍵の知らせに隠れて、出ていないこともある）。
        """
        notices = []
        for key, value in ((SETTINGS, settings), (CONTROLS, controls)):
            if value == self._known[key.name]:
                continue
            if key.name not in self._writable:
                notices.append(self._refusal(key))
                continue
            try:
                save(self._store, key, value)
            except NewerVersionError:
                notices.append(NOTICE_NEWER_VERSION)
            except StorageError:
                notices.append(NOTICE_NOT_SAVED)
            else:
                self._known[key.name] = value
        return notices[0] if notices else ""

    def _refusal(self, key: SavedKey) -> str:
        """書いてよくない鍵の、替えた値が残らないことの文。新しい形式バージョンの値があれば、その文。保存先は、読むだけ。"""
        try:
            got = self._store.get(key.name)
        except StorageError:
            return NOTICE_NOT_SAVED
        return NOTICE_NEWER_VERSION if got is not None and got[0] > key.version else NOTICE_NOT_SAVED


# --- 検証の往復 ---
def selfcheck(backend) -> tuple:
    """保存の往復。検証の口（画面なしで回す口と、外から渡す値）のときだけ、アプリが回す。返すのは (通ったか, 失敗の理由)。

    名前空間 selfcheck で回し、ふつうの鍵（名前空間 main）には触れない。
    手順：全部の鍵を消す → 無いことを確かめる → 往復の見本を書く → 読み直して同じ。書いた鍵は、消さずに残す
    （道具が、保存先の中身を自分で読んで照らす）。StorageError を外へ出さない（失敗の理由に入れて返す）。
    """
    # 読み直すときに渡す既定の操作設定は、見本と、どの項目も違う値（アナログとデジタルの組を、入れ替えたもの）。既定で埋まったら、見本と違う。
    other = ControlSettings(analog_levels=SELFCHECK_CONTROLS.digital_levels, digital_levels=SELFCHECK_CONTROLS.analog_levels, pedals=PEDALS_TRIGGER)
    try:
        store = SaveStore(backend, SELFCHECK_NAMESPACE)
        for key, _ in SELFCHECK_SAMPLES:
            store.delete(key.name)
            if store.get(key.name) is not None:
                return False, f"{key.name}: the key is still there after delete"
        for key, sample in SELFCHECK_SAMPLES:
            save(store, key, sample)
            if store.get(key.name) != (key.version, encode(sample)):
                return False, f"{key.name}: the stored envelope is not the one that was written"
        back = load_all(store, other)
    except StorageError as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if back != Saved(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS, "", frozenset(key.name for key in SAVED_KEYS)):
        return False, f"read back {back!r}"
    return True, ""
