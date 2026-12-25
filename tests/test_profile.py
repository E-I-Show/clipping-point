"""保存する項目（cp_core.profile）のテスト。設定と操作設定の往復、保存しない項目の一覧、保存する項目の一覧の写し、読み込みの場合分け、移行の仕組み、保存の係。

保存して読み直すと、全部の項目が一致すること。見本は、全部の項目が既定値と違う（0 と 0 を比べない）。
項目を足す、消す、型、範囲、選べる値を変えると、保存する項目の一覧の写し（tests/snapshots/profile_schema.json）のテストが落ちる。
読み込みの場合分けは、1行ずつ、設定の鍵で見る。操作設定の鍵は、同じ関数を通るので、鍵ごとの違い（既定の渡し方、値の形）と、2つの鍵の独立を見る。
実在する古い形式バージョンは、まだ無い。移行の仕組みは、作り物の、古い形式バージョンの見本で確かめる。
"""
import base64
import dataclasses
import json

import pytest

import fingerprint
import input_reference
from conftest import ROOT
from cp_app.storage_file import FileBackend
from cp_app.storage_web import WebStorageBackend
from cp_core import controls, options, profile, storage
from cp_core.profile import (
    CONTROLS,
    NOT_SAVED,
    SAVED_KEYS,
    SELFCHECK_CONTROLS,
    SELFCHECK_SETTINGS,
    SETTINGS,
    ControlSettings,
    Keeper,
    Loaded,
    ProfileError,
    Saved,
    SavedKey,
    Settings,
    decode,
    encode,
    load,
    load_all,
    save,
    schema,
    selfcheck,
)
from cp_core.storage import MemoryBackend, NewerVersionError, SaveStore, StorageError, StorageFull, wrap
from test_storage_web import FakeJs, FakeStorage

SETTINGS_KEY, SETTINGS_VERSION = "settings", 2  # 設定の、保存の鍵と、いまの形式バージョン（変えたら、ここも直す）
MAIN_KEY = "main.settings"  # 保存先での、設定の鍵
BAD_KEY = "main.settings.bad"  # 退避の鍵
MAIN_CONTROLS, BAD_CONTROLS = "main.controls", "main.controls.bad"  # 同じく、操作設定
DEFAULTS = Settings()
DEFAULT_CONTROLS = input_reference.nothing_saved().controls  # 操作設定の既定（定義データの既定の段階と、TRIGGER）
BOTH = frozenset({"settings", "controls"})


def load_settings(store: SaveStore, key: SavedKey = SETTINGS) -> Loaded:
    return load(store, key, DEFAULTS)


def save_settings(store: SaveStore, settings: Settings) -> None:
    save(store, SETTINGS, settings)


def backends(tmp_path) -> list:
    """3つの保存先（メモリ、ファイル、localStorage の偽物）。"""
    return [MemoryBackend(), FileBackend(tmp_path / "saves"), WebStorageBackend(FakeJs(FakeStorage()))]


def raw(payload: dict | list | bytes | None, version: int | None = None) -> bytes:
    """封筒つきの値。payload が辞書なら、JSONにする。version を渡さなければ、いまの形式バージョン（操作設定の形なら1、ほかは設定のもの）。"""
    body = payload if isinstance(payload, bytes) else json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if version is None:
        version = 1 if isinstance(payload, dict) and "pedals" in payload else SETTINGS_VERSION
    return wrap(body, version)


def plain(**changes) -> dict:
    """往復の見本の、保存の本体の辞書。changes で、項目を書き換える。"""
    return {**profile.to_plain(SELFCHECK_SETTINGS), **changes}


class RefusingBackend(MemoryBackend):
    """決めた鍵への書き込みを断る保存先。"""

    def __init__(self, refuse: str, error=StorageFull) -> None:
        super().__init__()
        self.refuse, self.error, self.refused = refuse, error, 0

    def write(self, key, data) -> None:
        if key == self.refuse:
            self.refused += 1
            raise self.error(key)
        super().write(key, data)


class UnreadableBackend(MemoryBackend):
    """読むと StorageError になる保存先。書き込みと削除を数える。"""

    def __init__(self) -> None:
        super().__init__()
        self.changes = 0

    def read(self, key):
        raise StorageError(f"{key}: cannot be read")

    def write(self, key, data) -> None:
        self.changes += 1

    def delete(self, key) -> None:
        self.changes += 1


class DeleteFailingBackend(MemoryBackend):
    """削除が StorageError（容量超過ではない）になる保存先。読みと書き込みは通る。退避の書き込みの後の、元の鍵の削除で失敗する。"""

    def __init__(self) -> None:
        super().__init__()
        self.deletes = 0

    def delete(self, key) -> None:
        self.deletes += 1
        raise StorageError(f"{key}: cannot be deleted")


class RereadFailingBackend(MemoryBackend):
    """1度目の読みは通り、2度目からの読みが StorageError（容量超過ではない）になる保存先。退避のための読み直しで失敗する。"""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def read(self, key):
        self.reads += 1
        if self.reads > 1:
            raise StorageError(f"{key}: cannot be read again")
        return super().read(key)


# --- 往復 ---
def test_profile_selfcheck_sample_differs_from_the_default_in_every_item():
    # 見本が既定値と同じ項目は、往復で落ちても拾えない。
    for sample, default in ((SELFCHECK_SETTINGS, DEFAULTS), (SELFCHECK_CONTROLS, DEFAULT_CONTROLS)):
        for field in dataclasses.fields(sample):
            assert getattr(sample, field.name) != getattr(default, field.name), f"{field.name}: 見本が既定値と同じ"
            assert type(getattr(sample, field.name)) is type(getattr(default, field.name))
    # 段階は、8つとも、既定と違い、アナログの組とデジタルの組どうしも違う（取り違えても、分かる）。
    analog, digital = SELFCHECK_CONTROLS.analog_levels, SELFCHECK_CONTROLS.digital_levels
    for pair in ((analog, DEFAULT_CONTROLS.analog_levels), (digital, DEFAULT_CONTROLS.digital_levels), (analog, digital)):
        assert len(pair[0]) == 8 and all(a != b for a, b in zip(*pair, strict=True)), pair
    assert profile.SELFCHECK_SAMPLES == ((SETTINGS, SELFCHECK_SETTINGS), (CONTROLS, SELFCHECK_CONTROLS)) and SAVED_KEYS == (SETTINGS, CONTROLS)


def test_profile_round_trip_keeps_the_control_settings_on_every_backend(tmp_path):
    for backend in backends(tmp_path):
        store = SaveStore(backend)
        assert load(store, CONTROLS, DEFAULT_CONTROLS) == Loaded(DEFAULT_CONTROLS, "", True)  # まだ無い。既定は、引数で渡した値
        save(store, CONTROLS, SELFCHECK_CONTROLS)
        loaded = load(store, CONTROLS, DEFAULT_CONTROLS)
        assert loaded == Loaded(SELFCHECK_CONTROLS, "", True), type(backend).__name__
        assert type(loaded.value.analog_levels) is type(loaded.value.digital_levels) is tuple
        assert store.get("controls") == (1, encode(SELFCHECK_CONTROLS)) and store.keys() == ["controls"]


def test_profile_round_trip_keeps_every_item_on_every_backend(tmp_path):
    for backend in backends(tmp_path):
        store = SaveStore(backend)
        assert load_settings(store) == Loaded(DEFAULTS, "", True)  # まだ無い
        save_settings(store, SELFCHECK_SETTINGS)
        loaded = load_settings(store)
        assert loaded == Loaded(SELFCHECK_SETTINGS, "", True), type(backend).__name__
        for field in dataclasses.fields(Settings):
            name = f"Settings.{field.name}"
            value, want = getattr(loaded.value, field.name), getattr(SELFCHECK_SETTINGS if name not in NOT_SAVED else DEFAULTS, field.name)
            assert value == want and type(value) is type(want), name
        assert encode(loaded.value) == encode(SELFCHECK_SETTINGS)
        assert store.get(SETTINGS_KEY) == (SETTINGS_VERSION, encode(SELFCHECK_SETTINGS))
        assert store.keys() == [SETTINGS_KEY]


def test_profile_default_settings_round_trip_too():
    store = SaveStore(MemoryBackend())
    save_settings(store, DEFAULTS)
    assert load_settings(store) == Loaded(DEFAULTS, "", True)


def test_profile_payload_is_compact_json_with_sorted_keys():
    payload = encode(SELFCHECK_SETTINGS)
    assert payload == b'{"assist":false,"bgm_volume":6,"drift_camera":false,"race_serial":12,"sfx_volume":3,"transmission":"MT","view":"bumper"}'
    assert json.loads(payload.decode("utf-8")) == profile.to_plain(SELFCHECK_SETTINGS)
    assert decode(SETTINGS, payload, 2, DEFAULTS) == SELFCHECK_SETTINGS
    payload = encode(SELFCHECK_CONTROLS)
    assert payload == b'{"analog_levels":[1,2,4,5,3,1,2,5],"digital_levels":[2,1,3,1,4,2,1,4],"pedals":"r_stick"}'
    assert decode(CONTROLS, payload, 1, DEFAULT_CONTROLS) == SELFCHECK_CONTROLS


# --- 保存しない項目の一覧 ---
def test_profile_not_saved_list_names_real_items_with_a_reason():
    real = {f"{key.cls.__name__}.{field.name}" for key in SAVED_KEYS for field in dataclasses.fields(key.cls)}
    assert set(NOT_SAVED) <= real, f"もう無い項目が、保存しない項目の一覧に残っている：{sorted(set(NOT_SAVED) - real)}"
    assert all(type(reason) is str and len(reason) > 10 for reason in NOT_SAVED.values()), "保存しない項目には、理由を書く"


def test_profile_every_item_is_either_saved_or_listed_as_not_saved():
    for key, value in ((SETTINGS, DEFAULTS), (CONTROLS, DEFAULT_CONTROLS)):
        saved = set(schema()[key.name]["items"])
        for field in dataclasses.fields(key.cls):
            assert (field.name in saved) != (f"{key.cls.__name__}.{field.name}" in NOT_SAVED), field.name
        assert set(profile.to_plain(value)) == saved


def test_profile_an_item_listed_as_not_saved_stays_out_of_the_payload(monkeypatch):
    monkeypatch.setitem(profile.NOT_SAVED, "Settings.view", "planted: shown in this test only")
    assert "view" not in profile.to_plain(SELFCHECK_SETTINGS)
    assert "view" not in schema()["settings"]["items"]
    store = SaveStore(MemoryBackend())
    save_settings(store, SELFCHECK_SETTINGS)
    loaded = load_settings(store)
    assert loaded.notice == "" and loaded.value.view == DEFAULTS.view  # 保存しない項目は、既定値で戻る
    assert loaded.value == dataclasses.replace(SELFCHECK_SETTINGS, view=DEFAULTS.view)
    # 既定を持たない型（操作設定）でも、渡した既定で戻る。
    monkeypatch.setitem(profile.NOT_SAVED, "ControlSettings.pedals", "planted: shown in this test only")
    save(store, CONTROLS, SELFCHECK_CONTROLS)
    assert load(store, CONTROLS, DEFAULT_CONTROLS).value == dataclasses.replace(SELFCHECK_CONTROLS, pedals="trigger")


# --- 保存する項目の一覧の写し ---
def test_profile_schema_lists_the_saved_items_with_their_types_ranges_and_choices():
    volume = {"type": "int", "min": 0, "max": 10}
    levels = {
        "type": "levels", "min": 1, "max": 5,
        "order": ["steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "pedal_speed", "dead_zone"],
    }
    assert schema() == {
        "settings": {
            "version": 2,
            "items": {
                "sfx_volume": volume, "bgm_volume": volume, "transmission": {"type": "str", "choices": ["AT", "MT"]}, "assist": {"type": "bool"},
                "view": {"type": "str", "choices": ["chase", "bumper"]}, "race_serial": {"type": "int", "min": 0, "max": None}, "drift_camera": {"type": "bool"},
            },
        },
        "controls": {
            "version": 1,
            "items": {"analog_levels": levels, "digital_levels": levels, "pedals": {"type": "str", "choices": ["trigger", "button", "r_stick"]}},
        },
    }
    assert json.loads(json.dumps(schema())) == schema()


@pytest.mark.parametrize("cls, name, rule", [
    (Settings, "sfx_volume", profile.Whole(0, 12)), (Settings, "view", profile.OneOf(("chase", "bumper", "heli"))), (ControlSettings, "pedals", profile.OneOf(("trigger",))),
])
def test_profile_a_changed_range_or_choice_is_a_difference_in_the_list(monkeypatch, cls, name, rule):
    # 形式バージョンを上げ忘れたまま、範囲か選べる値だけを変えても、一覧の写しと違う。一覧と検査は、同じ規則を読む。
    before = schema()
    item = next(field for field in dataclasses.fields(cls) if field.name == name)
    monkeypatch.setattr(item, "metadata", {"rule": rule})
    lines = fingerprint.compare_schema(before, schema())
    assert len(lines) == 1 and name in lines[0]


def test_profile_saved_item_list_matches_the_snapshot():
    # 項目を足す、消す、名、型、範囲、選べる値を変えると、ここが落ちる。形式バージョンを上げるか（移行を書くのは、公開の後から）、
    # NOT_SAVED に入れるかを決めてから、単独のコミットで、理由を添えて、保存する項目の一覧の写しを取り直す
    # （python3 tools/fingerprint.py --update）。
    recorded = fingerprint.read_schema_snapshot(ROOT)
    assert recorded is not None, f"保存する項目の一覧の写し（{fingerprint.SCHEMA_SNAPSHOT}）が無いか、読めない。黙って作らない"
    assert fingerprint.compare_schema(recorded, schema()) == []
    assert recorded == schema()


def test_profile_schema_comparison_names_what_changed():
    current = schema()

    def changed(key: str, version: int | None = None, drop=(), **items) -> dict:
        kept = {name: shape for name, shape in current[key]["items"].items() if name not in drop}
        return {**current, key: {"version": current[key]["version"] if version is None else version, "items": {**kept, **items}}}

    assert fingerprint.compare_schema(current, current) == []
    for other, words in (
        (changed("settings", hud_visible={"type": "bool"}), ("settings.hud_visible",)), (changed("settings", assist={"type": "int"}), ("settings.assist",)),
        (changed("settings", drop=("view",)), ("settings.view",)), (changed("settings", version=3), ("settings", "version")),
        (changed("controls", drop=("pedals",)), ("controls.pedals",)), (changed("controls", version=2), ("controls", "version")),
        ({"settings": current["settings"]}, ("controls", "いまは無い")), ({**current, "times": {"version": 1, "items": {}}}, ("times", "ふるまいの写しに無い")),
    ):
        lines = fingerprint.compare_schema(current, other)
        assert len(lines) == 1 and all(word in lines[0] for word in words), lines


# --- 設定の型と範囲 ---
@pytest.mark.parametrize("changes", [
    {"sfx_volume": 0}, {"sfx_volume": 10}, {"bgm_volume": 0}, {"bgm_volume": 10}, {"transmission": "MT"}, {"assist": False},
    {"view": "bumper"}, {"race_serial": 0}, {"race_serial": 10**12}, {"drift_camera": False},
])
def test_profile_settings_accept_the_whole_range(changes):
    assert dataclasses.replace(DEFAULTS, **changes) == Settings(**changes)


@pytest.mark.parametrize("changes, error", [
    ({"sfx_volume": -1}, ValueError), ({"sfx_volume": 11}, ValueError), ({"bgm_volume": 11}, ValueError),
    ({"sfx_volume": 5.0}, TypeError), ({"sfx_volume": True}, TypeError), ({"bgm_volume": "5"}, TypeError), ({"sfx_volume": None}, TypeError),
    ({"transmission": "CVT"}, ValueError), ({"transmission": "at"}, ValueError), ({"transmission": 1}, TypeError),
    ({"assist": 1}, TypeError), ({"assist": 0}, TypeError), ({"assist": "ON"}, TypeError), ({"assist": None}, TypeError),
    ({"view": "heli"}, ValueError), ({"view": None}, TypeError),
    ({"race_serial": -1}, ValueError), ({"race_serial": 1.0}, TypeError), ({"race_serial": False}, TypeError),
    ({"drift_camera": 1}, TypeError), ({"drift_camera": "ON"}, TypeError), ({"drift_camera": None}, TypeError),
])
def test_profile_settings_reject_values_of_the_wrong_type_or_range(changes, error):
    with pytest.raises(error):
        Settings(**changes)


def test_profile_settings_cannot_be_changed_and_have_the_documented_defaults():
    assert dataclasses.asdict(DEFAULTS) == {
        "sfx_volume": 8, "bgm_volume": 8, "transmission": "AT", "assist": True, "view": "chase", "race_serial": 0, "drift_camera": True,
    }
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULTS.sfx_volume = 1
    with pytest.raises(TypeError):
        save_settings(SaveStore(MemoryBackend()), {"sfx_volume": 5})


@pytest.mark.parametrize("changes, error", [
    ({"analog_levels": (1,) * 7}, ValueError), ({"digital_levels": (1,) * 9}, ValueError), ({"analog_levels": ()}, ValueError),
    ({"analog_levels": [3] * 8}, TypeError), ({"digital_levels": "33333333"}, TypeError), ({"analog_levels": None}, TypeError),
    ({"analog_levels": (0, *(3,) * 7)}, ValueError), ({"digital_levels": (*(3,) * 7, 6)}, ValueError),
    ({"analog_levels": (True, *(3,) * 7)}, TypeError), ({"digital_levels": (3.0, *(3,) * 7)}, TypeError), ({"digital_levels": ("3", *(3,) * 7)}, TypeError),
    ({"pedals": "TRIGGER"}, ValueError), ({"pedals": ""}, ValueError), ({"pedals": None}, TypeError), ({"pedals": 0}, TypeError),
])
def test_profile_control_settings_reject_values_of_the_wrong_type_or_range(changes, error):
    with pytest.raises(error, match=next(iter(changes))):
        dataclasses.replace(SELFCHECK_CONTROLS, **changes)


def test_profile_control_settings_have_no_defaults_and_take_what_the_run_options_take():
    # 既定は、型の中に持たない（定義データの既定が、段の途中で変わる）。渡し忘れたら、作る時に落ちる。
    assert all(field.default is field.default_factory is dataclasses.MISSING for field in dataclasses.fields(ControlSettings))
    with pytest.raises(TypeError):
        ControlSettings()
    with pytest.raises(TypeError):
        ControlSettings((3,) * 8, (3,) * 8, "trigger")  # 名を付けて渡す（2つの段階の組を、取り違えない）
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CONTROLS.pedals = "button"
    with pytest.raises(TypeError):
        save(SaveStore(MemoryBackend()), CONTROLS, DEFAULTS)
    # 範囲と選べる値は、走らせ方と同じ（保存した値で、走らせ方が作れないことが無い）。
    assert (options.LEVEL_COUNT, options.LEVEL_MIN, options.LEVEL_MAX) == (len(controls.ITEMS), 1, 5)
    for pedals in options.PEDALS:
        for level in range(1, 6):
            made = ControlSettings(analog_levels=(level,) * 8, digital_levels=(6 - level,) * 8, pedals=pedals)
            options.RunOptions(assist=True, transmission="AT", setup=(3, 3, 3, 3, 3, 2), **dataclasses.asdict(made))


# --- 読み込みの表（1行ずつ） ---
def test_profile_load_row_1_missing_key_gives_defaults_and_touches_nothing():
    backend = MemoryBackend()
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, "", True)
    assert backend.items == {}


def test_profile_load_row_2_current_version_is_read_and_left_alone():
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = raw(plain())
    before = dict(backend.items)
    assert load_settings(SaveStore(backend)) == Loaded(SELFCHECK_SETTINGS, "", True)
    assert backend.items == before


def old_sample_migrations() -> dict:
    """作り物の移行の表。形式バージョン1は音量が1つ（volume）、2は視点が無い、3がいまの形、という見本。"""

    def from_1(data: dict) -> dict:
        data = dict(data)
        volume = data.pop("volume")
        return {**data, "sfx_volume": volume, "bgm_volume": volume}

    def from_2(data: dict) -> dict:
        return {**data, "view": "chase"}

    return {1: from_1, 2: from_2}


OLD_V1 = {"volume": 7, "transmission": "MT", "assist": False, "race_serial": 4, "drift_camera": False}
OLD_V2 = {"sfx_volume": 2, "bgm_volume": 9, "transmission": "MT", "assist": False, "race_serial": 4, "drift_camera": False}


def third(migrations: dict) -> SavedKey:
    """形式バージョンが3まで進んだ、設定の鍵。"""
    return dataclasses.replace(SETTINGS, version=3, migrations=migrations)


def test_profile_the_settings_of_the_html_handed_over_before_are_read_with_the_drift_camera_on():
    # 実物の移行（形式バージョン1 → 2）。段1の2回目の試走までに渡したHTMLの保存には、drift_camera が無い。ほかの値は、1つも失わない。
    old = {"sfx_volume": 3, "bgm_volume": 6, "transmission": "MT", "assist": False, "view": "bumper", "race_serial": 12}
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = raw(old, 1)
    before = dict(backend.items)
    assert load_settings(SaveStore(backend)) == Loaded(dataclasses.replace(SELFCHECK_SETTINGS, drift_camera=True), "", True)
    assert backend.items == before  # 書き直しも、退避も、しない（次の保存で、いまの形になる）
    # 1の形なのに、足した項目がある値（配ったHTMLは書かない）：1には無かった項目なので、値を信じず、既定（ON）を入れる。ほかの値は残る。
    backend.items[MAIN_KEY] = raw({**old, "drift_camera": False}, 1)
    assert load_settings(SaveStore(backend)) == Loaded(dataclasses.replace(SELFCHECK_SETTINGS, drift_camera=True), "", True)
    # 範囲の外の値も、辞書でない値も、起動を止めない。
    for broken in ({**old, "sfx_volume": 11}, [old], None):
        backend.items[MAIN_KEY] = raw(broken, 1)
        assert load_settings(SaveStore(backend)).value == DEFAULTS


def test_profile_load_row_3_old_versions_are_migrated_step_by_step_and_not_rewritten():
    key = third(old_sample_migrations())
    for old, version, want in (
        (OLD_V1, 1, Settings(sfx_volume=7, bgm_volume=7, transmission="MT", assist=False, view="chase", race_serial=4, drift_camera=False)),
        (OLD_V2, 2, Settings(sfx_volume=2, bgm_volume=9, transmission="MT", assist=False, view="chase", race_serial=4, drift_camera=False)),
    ):
        backend = MemoryBackend()
        backend.items[MAIN_KEY] = raw(old, version)
        before = dict(backend.items)
        assert load_settings(SaveStore(backend), key) == Loaded(want, "", True)
        assert backend.items == before  # 書き直しは、次の保存で
        # 次の保存で、いまの形式バージョンになる。
        save(SaveStore(backend), key, want)
        assert SaveStore(backend).get(SETTINGS_KEY) == (3, encode(want))
        assert load_settings(SaveStore(backend), key) == Loaded(want, "", True)


def test_profile_load_row_4_newer_version_gives_defaults_and_is_not_touched():
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = raw({**plain(), "from_the_future": 1}, SETTINGS_VERSION + 1)
    before = dict(backend.items)
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, storage.NOTICE_NEWER_VERSION, False)
    assert backend.items == before  # 退避も、上書きもしない


def test_profile_newer_version_cannot_be_overwritten_by_settings_made_again():
    # 読み込みの結果の「書いてよいか」を見ずに、設定を作り直して保存しても、保存の口の守りが止める。
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = raw(plain(), SETTINGS_VERSION + 1)
    before = dict(backend.items)
    store = SaveStore(backend)
    loaded = load_settings(store)
    assert loaded.writable is False
    for settings in (loaded.value, Settings(sfx_volume=1), SELFCHECK_SETTINGS):
        with pytest.raises(NewerVersionError):
            save_settings(store, settings)
    assert backend.items == before


CORRUPT_VALUES = {
    "envelope_cut_short": raw(plain())[:-1],
    "envelope_one_bit_flipped": bytes([raw(plain())[0] ^ 1]) + raw(plain())[1:],
    "not_an_envelope": b"sfx_volume=5",
    "empty": b"",
    "payload_not_json": raw(b"{not json"),
    "payload_not_utf8": raw(b"\xff\xfe"),
    "payload_not_an_object": raw(b"[1,2,3]"),
    "payload_null": raw(b"null"),
    "unknown_item": raw(plain(hud_visible=True)),
    "missing_item": raw({name: value for name, value in plain().items() if name != "view"}),
    "integer_item_holds_true": raw(plain(sfx_volume=True)),
    "bool_item_holds_1": raw(plain(assist=1)),
    "integer_item_holds_a_float": raw(plain(bgm_volume=5.0)),
    "out_of_range": raw(plain(sfx_volume=11)),
    "unknown_choice": raw(plain(transmission="CVT")),
    "negative_serial": raw(plain(race_serial=-1)),
    "text_item_holds_null": raw(plain(view=None)),
}


@pytest.mark.parametrize("name", sorted(CORRUPT_VALUES))
def test_profile_load_row_5_corrupt_value_is_set_aside_and_rewritten_with_defaults(name):
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = CORRUPT_VALUES[name]
    store = SaveStore(backend)
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
    assert backend.items[BAD_KEY] == CORRUPT_VALUES[name]  # 読めなかったバイト列を、そのまま退避してある
    assert store.get(SETTINGS_KEY) == (SETTINGS_VERSION, encode(DEFAULTS))  # 既定値で書き直してある
    assert sorted(backend.items) == [MAIN_KEY, BAD_KEY]
    assert load_settings(store) == Loaded(DEFAULTS, "", True)  # 次の起動では、知らせが出ない


def test_profile_load_row_5_old_version_without_a_migration_is_corrupt():
    backend = MemoryBackend()
    backend.items[MAIN_KEY] = raw(OLD_V1, 1)
    old = backend.items[MAIN_KEY]
    # 移行の表に、形式バージョン1から2への関数が無い。
    assert load_settings(SaveStore(backend), third({2: old_sample_migrations()[2]})) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
    assert backend.items[BAD_KEY] == old
    assert SaveStore(backend).get(SETTINGS_KEY) == (3, encode(DEFAULTS))


def test_profile_load_row_5_migration_that_fails_is_corrupt():
    key = third(old_sample_migrations())
    for payload, version in (({"transmission": "MT", "assist": False, "race_serial": 4}, 1), (b"[]", 2), ({**OLD_V2, "sfx_volume": 99}, 2)):
        # 1つ目は、移行の関数が KeyError（volume が無い）。2つ目は TypeError（辞書でない）。3つ目は、移行の後の値が範囲の外。
        backend = MemoryBackend()
        backend.items[MAIN_KEY] = raw(payload, version)
        old = backend.items[MAIN_KEY]
        assert load_settings(SaveStore(backend), key) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
        assert backend.items[BAD_KEY] == old


def test_profile_load_row_5_rewrite_that_fails_does_not_change_the_result():
    # 退避はできたが、既定値での書き直しが失敗した。鍵が無い状態と同じ。
    backend = RefusingBackend(MAIN_KEY)
    backend.items[MAIN_KEY] = b"broken"
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
    assert backend.items == {BAD_KEY: b"broken"} and backend.refused == 1


@pytest.mark.parametrize("error", [StorageFull, StorageError])
def test_profile_load_row_6_corrupt_value_that_cannot_be_set_aside_is_left_alone(error):
    backend = RefusingBackend(BAD_KEY, error)
    backend.items[MAIN_KEY] = b"broken"
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, False)
    assert backend.items == {MAIN_KEY: b"broken"}  # 元の鍵に触れていない


# 退避の途中で、容量超過（StorageFull）でない StorageError が出る道。保存の口の quarantine が StorageFull に直すのは、退避の書き込みの
# 失敗だけ。元の鍵の削除と、退避のための読み直しの StorageError は、そのまま出てくる。読み込みは、これも外へ出さない
# （捕まえる型を StorageFull に狭めると、起動のたびに例外で止まる）。値は、封筒が読めないものと、本体が読めないもの。
MIDWAY_VALUES = {"envelope_unreadable": b"broken", "payload_unreadable": raw(b"{not json")}


@pytest.mark.parametrize("name", sorted(MIDWAY_VALUES))
def test_profile_load_row_6_set_aside_fails_midway_when_the_old_key_cannot_be_deleted(name):
    value = MIDWAY_VALUES[name]
    # 先に、このテストが狙った道を通ることを確かめる：退避は、容量超過でない StorageError で終わる。
    probe = DeleteFailingBackend()
    probe.items[MAIN_KEY] = value
    with pytest.raises(StorageError) as caught:
        SaveStore(probe).quarantine(SETTINGS_KEY)
    assert not isinstance(caught.value, StorageFull)
    # 読み込みは、例外を出さない。既定値、読めないの文、書いてよくない。
    backend = DeleteFailingBackend()
    backend.items[MAIN_KEY] = value
    store = SaveStore(backend)
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, False)
    assert backend.deletes == 1
    assert backend.items == {MAIN_KEY: value, BAD_KEY: value}  # 元の鍵は、そのまま。退避の鍵は、書かれている。既定値で書き直していない
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, False)  # 次の起動でも、同じ（例外で止まらない）
    assert backend.items == {MAIN_KEY: value, BAD_KEY: value}


@pytest.mark.parametrize("name", sorted(MIDWAY_VALUES))
def test_profile_load_row_6_set_aside_fails_midway_when_the_value_cannot_be_read_again(name):
    value = MIDWAY_VALUES[name]
    # 先に、このテストが狙った道を通ることを確かめる：1度読んだ後の退避は、容量超過でない StorageError で終わる。
    probe = RereadFailingBackend()
    probe.items[MAIN_KEY] = value
    assert probe.read(MAIN_KEY) == value
    with pytest.raises(StorageError) as caught:
        SaveStore(probe).quarantine(SETTINGS_KEY)
    assert not isinstance(caught.value, StorageFull)
    # 読み込みは、例外を出さない。既定値、読めないの文、書いてよくない。
    backend = RereadFailingBackend()
    backend.items[MAIN_KEY] = value
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, False)
    assert backend.reads == 2  # 読み込みの読みと、退避のための読み直し
    assert backend.items == {MAIN_KEY: value}  # 元の鍵に触れていない。退避の鍵も、できていない


def test_profile_load_row_7_backend_that_cannot_be_read_gives_defaults_and_does_nothing():
    backend = UnreadableBackend()
    assert load_settings(SaveStore(backend)) == Loaded(DEFAULTS, storage.NOTICE_BACKEND_UNREADABLE, False)
    assert backend.changes == 0 and backend.items == {}


def test_profile_load_never_raises_a_storage_error_and_every_notice_is_a_known_one():
    cases = [MemoryBackend(), UnreadableBackend(), RefusingBackend(BAD_KEY), RefusingBackend(MAIN_KEY)]
    for value in (b"broken", raw(plain(), SETTINGS_VERSION + 1), raw(plain())):
        for backend in (RefusingBackend(BAD_KEY), RefusingBackend(MAIN_KEY), MemoryBackend()):
            backend.items[MAIN_KEY] = value
            cases.append(backend)
    for backend in cases:
        loaded = load_settings(SaveStore(backend))
        assert isinstance(loaded.value, Settings) and type(loaded.writable) is bool
        assert loaded.notice == "" or loaded.notice in storage.NOTICES


def test_profile_the_notices_come_from_different_cases():
    # 保存先の切り替えの文は、保存先を選ぶ所（cp_app/storage_select.py）、書けなかった文は、保存の係が出す。読み込みが出すのは、残りの3つ。
    newer, corrupt, unreadable = MemoryBackend(), MemoryBackend(), UnreadableBackend()
    newer.items[MAIN_KEY] = raw(plain(), SETTINGS_VERSION + 1)
    corrupt.items[MAIN_KEY] = b"broken"
    notices = [load_settings(SaveStore(backend)).notice for backend in (newer, corrupt, unreadable)]
    assert notices == [storage.NOTICE_NEWER_VERSION, storage.NOTICE_UNREADABLE, storage.NOTICE_BACKEND_UNREADABLE]
    assert {*notices, storage.NOTICE_MEMORY_FALLBACK, storage.NOTICE_NOT_SAVED} == set(storage.NOTICES)


# --- 操作設定の、読み込み ---
def controls_plain(**changes) -> dict:
    return {**profile.to_plain(SELFCHECK_CONTROLS), **changes}


CORRUPT_CONTROLS = {
    "not_an_envelope": b"broken",
    "unknown_item": raw(controls_plain(sfx_volume=5)),
    "missing_item": raw({"pedals": "trigger", "analog_levels": [3] * 8}),
    "seven_levels": raw(controls_plain(analog_levels=[3] * 7)),
    "level_out_of_range": raw(controls_plain(digital_levels=[3] * 7 + [6])),
    "level_is_true": raw(controls_plain(digital_levels=[True] + [3] * 7)),
    "level_is_a_float": raw(controls_plain(analog_levels=[3.0] * 8)),
    "levels_are_text": raw(controls_plain(analog_levels="33333333")),
    "unknown_pedals": raw(controls_plain(pedals="stick")),
}


@pytest.mark.parametrize("name", sorted(CORRUPT_CONTROLS))
def test_profile_corrupt_control_settings_become_the_defaults_that_were_given(name):
    # 既定は、読み込みへ渡した値。型の中や、このモジュールの中の値で埋めない（書き直す値も、渡した値）。
    given = ControlSettings(analog_levels=(5, 4, 3, 2, 1, 5, 4, 3), digital_levels=(2, 2, 2, 2, 5, 5, 5, 5), pedals="button")
    backend = MemoryBackend()
    backend.items[MAIN_CONTROLS] = CORRUPT_CONTROLS[name]
    store = SaveStore(backend)
    assert load(store, CONTROLS, given) == Loaded(given, storage.NOTICE_UNREADABLE, True)
    assert backend.items == {BAD_CONTROLS: CORRUPT_CONTROLS[name], MAIN_CONTROLS: wrap(encode(given), 1)}
    assert load(store, CONTROLS, DEFAULT_CONTROLS) == Loaded(given, "", True)  # 次の起動では、書き直した値


@pytest.mark.parametrize("key, default", [(SETTINGS, DEFAULT_CONTROLS), (CONTROLS, DEFAULTS), (CONTROLS, None)])
def test_profile_load_needs_a_default_of_the_type_of_the_key(key, default):
    with pytest.raises(TypeError):
        load(SaveStore(MemoryBackend()), key, default)


# --- 全部の鍵を、まとめて読む ---
def load_both(backend, given: ControlSettings = DEFAULT_CONTROLS) -> Saved:
    return load_all(SaveStore(backend), given)


def test_profile_load_all_reads_both_keys_and_writes_nothing():
    backend = MemoryBackend()
    assert load_both(backend) == Saved(DEFAULTS, DEFAULT_CONTROLS, "", BOTH) and backend.items == {}
    backend.items = {MAIN_KEY: raw(plain()), MAIN_CONTROLS: raw(controls_plain())}
    before = dict(backend.items)
    assert load_both(backend) == Saved(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS, "", BOTH) and backend.items == before


@pytest.mark.parametrize("broken, bad, kept", [(MAIN_KEY, BAD_KEY, MAIN_CONTROLS), (MAIN_CONTROLS, BAD_CONTROLS, MAIN_KEY)])
def test_profile_load_all_a_broken_key_leaves_the_other_one_alone(broken, bad, kept):
    # 片方が壊れていても、もう片方は、ふつうに読む（退避しない、既定に戻さない）。
    backend = MemoryBackend()
    backend.items = {MAIN_KEY: raw(plain()), MAIN_CONTROLS: raw(controls_plain()), broken: b"broken"}
    good = backend.items[kept]
    saved = load_both(backend)
    want = (DEFAULTS, SELFCHECK_CONTROLS) if broken == MAIN_KEY else (SELFCHECK_SETTINGS, DEFAULT_CONTROLS)
    assert saved == Saved(*want, storage.NOTICE_UNREADABLE, BOTH)
    assert sorted(backend.items) == sorted((MAIN_KEY, MAIN_CONTROLS, bad)) and backend.items[kept] == good and backend.items[bad] == b"broken"


@pytest.mark.parametrize("settings, control, notice, writable", [
    (raw(plain(), 3), b"broken", storage.NOTICE_NEWER_VERSION, {"controls"}),  # 知らせは1つ。設定のほうが先
    (b"broken", raw(controls_plain(), 2), storage.NOTICE_UNREADABLE, {"settings"}),
    (raw(plain()), raw(controls_plain(), 2), storage.NOTICE_NEWER_VERSION, {"settings"}),  # 設定に知らせが無ければ、操作設定のもの
    (raw(plain(), 3), raw(controls_plain(), 2), storage.NOTICE_NEWER_VERSION, set()),
])
def test_profile_load_all_gives_one_notice_and_the_keys_that_may_be_written(settings, control, notice, writable):
    backend = MemoryBackend()
    backend.items = {MAIN_KEY: settings, MAIN_CONTROLS: control}
    saved = load_both(backend)
    assert (saved.notice, saved.writable) == (notice, frozenset(writable))


def test_profile_load_all_with_a_backend_that_cannot_be_read_allows_no_writing():
    backend = UnreadableBackend()
    assert load_both(backend) == Saved(DEFAULTS, DEFAULT_CONTROLS, storage.NOTICE_BACKEND_UNREADABLE, frozenset()) and backend.changes == 0


def test_profile_saved_checks_the_types_of_its_parts():
    for changes in ({"settings": DEFAULT_CONTROLS}, {"controls": None}, {"notice": None}, {"notice": 0}, {"writable": True}, {"writable": {"settings"}}):
        with pytest.raises(TypeError, match=next(iter(changes))):
            dataclasses.replace(Saved(DEFAULTS, DEFAULT_CONTROLS, "", BOTH), **changes)


# --- 保存の係 ---
class CountingBackend(MemoryBackend):
    """書き込みの鍵を、順に控える保存先。refuse に入れた鍵への書き込みは、error で断る。"""

    def __init__(self, error=StorageFull) -> None:
        super().__init__()
        self.writes, self.refuse, self.error = [], set(), error

    def write(self, key, data) -> None:
        self.writes.append(key)
        if key in self.refuse:
            raise self.error(key)
        super().write(key, data)


def keeper_on(backend) -> Keeper:
    """backend を読んで作った、保存の係。読み込みの書き込み（退避）は、控えから外す。"""
    store = SaveStore(backend)
    keeper = Keeper(store, load_all(store, DEFAULT_CONTROLS))
    backend.writes.clear()
    return keeper


def test_profile_keeper_writes_only_the_key_whose_value_changed_and_only_once():
    backend = CountingBackend()
    keeper = keeper_on(backend)
    assert backend.writes == [] and backend.items == {}  # 作るだけでは、書かない
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == "" and backend.writes == []  # 読んだ値（無ければ既定）と同じ
    quiet = Settings(sfx_volume=2)
    assert keeper.keep(quiet, DEFAULT_CONTROLS) == "" and backend.writes == [MAIN_KEY]
    assert keeper.keep(quiet, DEFAULT_CONTROLS) == "" and backend.writes == [MAIN_KEY]  # 書けた値と同じ
    assert keeper.keep(quiet, SELFCHECK_CONTROLS) == "" and backend.writes == [MAIN_KEY, MAIN_CONTROLS]
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == "" and backend.writes == [MAIN_KEY, MAIN_CONTROLS] * 2  # 既定へ戻すのも、変更
    assert load_both(backend) == Saved(DEFAULTS, DEFAULT_CONTROLS, "", BOTH)


@pytest.mark.parametrize("error", [StorageFull, StorageError])
def test_profile_keeper_writes_again_what_could_not_be_written(error):
    backend = CountingBackend(error)
    keeper = keeper_on(backend)
    backend.refuse = {MAIN_KEY}
    # 設定が書けなくても、操作設定は書く。知らせは1行。
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NOT_SAVED
    assert backend.writes == [MAIN_KEY, MAIN_CONTROLS] and list(backend.items) == [MAIN_CONTROLS]
    # 値が同じでも、書けなかった鍵だけを、次の時に、また書く。
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NOT_SAVED and backend.writes[2:] == [MAIN_KEY]
    backend.refuse = set()
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == "" and backend.writes[3:] == [MAIN_KEY]
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == "" and len(backend.writes) == 4
    assert load_both(backend) == Saved(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS, "", BOTH)
    # 操作設定だけが書けないときも、同じ文。
    backend.refuse = {MAIN_CONTROLS}
    assert keeper.keep(SELFCHECK_SETTINGS, DEFAULT_CONTROLS) == storage.NOTICE_NOT_SAVED


@pytest.mark.parametrize("newer, other, name", [(MAIN_KEY, MAIN_CONTROLS, "controls"), (MAIN_CONTROLS, MAIN_KEY, "settings")])
def test_profile_keeper_does_not_touch_a_key_that_may_not_be_written(newer, other, name):
    backend = CountingBackend()
    backend.items[newer] = raw({"from_the_future": 1}, 3)
    kept, keeper = backend.items[newer], keeper_on(backend)
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == "" and backend.writes == []  # 替えていなければ、知らせない
    # 書こうともしない。替えた値が残らないことは、知らせる。2度目も（また替えたのと同じ）。
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NEWER_VERSION
    assert backend.writes == [other] and backend.items[newer] == kept and SaveStore(backend).get(name)[0] == {"settings": SETTINGS_VERSION, "controls": 1}[name]
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NEWER_VERSION and backend.writes == [other]


def test_profile_keeper_tells_what_the_notice_of_the_start_did_not():
    # 起動時の文だけでは、保存されないことが分からない形が、2つある。どちらも、値を替えたときに知らせる。
    # (1) 壊れた操作設定を、退避できない（容量が足りない）。起動時の文は、退避できて書ける場合と同じ。元の鍵には、触れない。
    backend = CountingBackend()
    backend.items[MAIN_CONTROLS], backend.refuse = b"broken", {BAD_CONTROLS}
    store = SaveStore(backend)
    saved = load_all(store, DEFAULT_CONTROLS)
    assert (saved.notice, saved.writable) == (storage.NOTICE_UNREADABLE, frozenset({"settings"}))
    keeper = Keeper(store, saved)
    backend.writes.clear()
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NOT_SAVED
    assert backend.writes == [MAIN_KEY] and backend.items[MAIN_CONTROLS] == b"broken"
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == ""  # 設定だけを戻す。書けたので、知らせは無い
    # (2) 壊れた設定（退避できた）の文に、操作設定の「新しい形式バージョン」の文が隠れている。
    backend = CountingBackend()
    backend.items = {MAIN_KEY: b"broken", MAIN_CONTROLS: raw(controls_plain(), 2)}
    store = SaveStore(backend)
    saved = load_all(store, DEFAULT_CONTROLS)
    assert (saved.notice, saved.writable) == (storage.NOTICE_UNREADABLE, frozenset({"settings"}))
    assert Keeper(store, saved).keep(DEFAULTS, SELFCHECK_CONTROLS) == storage.NOTICE_NEWER_VERSION


def test_profile_keeper_on_a_backend_that_cannot_be_read_says_so_without_writing():
    backend = UnreadableBackend()
    store = SaveStore(backend)
    keeper = Keeper(store, load_all(store, DEFAULT_CONTROLS))
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == ""
    assert keeper.keep(SELFCHECK_SETTINGS, DEFAULT_CONTROLS) == storage.NOTICE_NOT_SAVED and backend.changes == 0


def test_profile_keeper_says_so_when_a_newer_version_appeared_after_the_start():
    # 別のタブの、新しいHTMLが、後から書いた。保存の口の守りが断る。
    backend = CountingBackend()
    keeper = keeper_on(backend)
    backend.items[MAIN_CONTROLS] = kept = raw(controls_plain(), 2)
    assert keeper.keep(DEFAULTS, SELFCHECK_CONTROLS) == storage.NOTICE_NEWER_VERSION and backend.items == {MAIN_CONTROLS: kept}
    # 2つとも書けなければ、設定のほうの文。
    backend.refuse = {MAIN_KEY}
    assert keeper.keep(SELFCHECK_SETTINGS, SELFCHECK_CONTROLS) == storage.NOTICE_NOT_SAVED


def test_profile_keeper_after_a_broken_value_compares_with_the_defaults():
    backend = CountingBackend()
    backend.items[MAIN_KEY] = b"broken"
    keeper = keeper_on(backend)
    assert keeper.keep(DEFAULTS, DEFAULT_CONTROLS) == "" and backend.writes == []
    assert keeper.keep(SELFCHECK_SETTINGS, DEFAULT_CONTROLS) == "" and backend.writes == [MAIN_KEY]


# --- 読み込みの表の4行目と5行目を、3つの保存先（メモリ、ファイル、偽の js の localStorage）で ---
BACKEND_IDS = ("memory", "file", "localstorage")
EVERY_BACKEND = pytest.mark.parametrize("index", range(len(BACKEND_IDS)), ids=BACKEND_IDS)


def test_profile_backends_are_the_three_kinds_in_the_order_of_their_ids(tmp_path):
    assert [type(backend).__name__ for backend in backends(tmp_path)] == ["MemoryBackend", "FileBackend", "WebStorageBackend"]
    assert len(backends(tmp_path)) == len(BACKEND_IDS)


@EVERY_BACKEND
def test_profile_load_row_4_newer_version_is_not_touched_on_every_backend(tmp_path, index):
    backend = backends(tmp_path)[index]
    newer = raw({**plain(), "from_the_future": 1}, SETTINGS_VERSION + 1)
    backend.write(MAIN_KEY, newer)  # 保存先へ、封筒つきのバイト列のまま置く
    store = SaveStore(backend)
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_NEWER_VERSION, False)
    with pytest.raises(NewerVersionError):
        save_settings(store, SELFCHECK_SETTINGS)  # 保存の口の守り
    assert backend.keys() == [MAIN_KEY] and backend.read(MAIN_KEY) == newer  # 退避も、上書きもしない


@EVERY_BACKEND
@pytest.mark.parametrize("name", ["envelope_cut_short", "payload_not_json", "empty"])
def test_profile_load_row_5_corrupt_value_is_set_aside_on_every_backend(tmp_path, index, name):
    # 封筒が読めない、本体が読めない、空の値。
    backend = backends(tmp_path)[index]
    value = CORRUPT_VALUES[name]
    backend.write(MAIN_KEY, value)
    store = SaveStore(backend)
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
    assert backend.keys() == [MAIN_KEY, BAD_KEY]
    assert backend.read(BAD_KEY) == value  # 読めなかったバイト列を、そのまま退避してある
    assert store.get(SETTINGS_KEY) == (SETTINGS_VERSION, encode(DEFAULTS))  # 既定値で書き直してある
    assert load_settings(store) == Loaded(DEFAULTS, "", True)  # 次の起動では、知らせが出ない


# --- 形式バージョンと、移行の表 ---
def test_profile_format_versions_and_the_migrations_are_the_ones_we_decided():
    # 形式バージョンを1のままにしてよいのは、人にHTMLを渡す前（段0の間）だけ。渡した後は、保存する項目、型、範囲、選べる値を
    # 変えるたびに上げる（ここの数も直す）。移行の表は、公開までは空でよい。古い形式バージョンの値は、退避する
    # （test_profile_load_row_5_old_version_without_a_migration_is_corrupt）。公開の後は、上げるたびに移行を書く。
    # 設定は、段1の2回目の試走の後に、滑りに合わせるカメラ（drift_camera）を足して、2。試走の途中の人の設定を失わせないため、公開の前だが、移行を書いた。
    # 操作設定は、段1で始めた、1つ目の形。
    assert [(key.name, key.version, key.cls, sorted(key.migrations)) for key in SAVED_KEYS] == [("settings", 2, Settings, [1]), ("controls", 1, ControlSettings, [])]


def test_profile_decode_rejects_versions_it_cannot_read():
    payload = encode(SELFCHECK_SETTINGS)
    for version in (0, SETTINGS_VERSION + 1, -1, True, "1", None):
        with pytest.raises(ProfileError):
            decode(SETTINGS, payload, version, DEFAULTS)
    assert decode(SETTINGS, payload, SETTINGS_VERSION, DEFAULTS) == SELFCHECK_SETTINGS


# --- 組み合わせ：localStorage の保存先（偽の js） ---
def test_profile_value_that_is_not_base64_in_local_storage_is_set_aside_without_an_exception():
    fake = FakeStorage()
    fake.items["clippingpoint/main.settings"] = "not base64 at all!"
    store = SaveStore(WebStorageBackend(FakeJs(fake)))
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, True)
    assert sorted(fake.items) == ["clippingpoint/main.settings", "clippingpoint/main.settings.bad"]
    assert base64.b64decode(fake.items["clippingpoint/main.settings.bad"]) == b"not base64 at all!"  # 退避してある
    assert store.get(SETTINGS_KEY) == (SETTINGS_VERSION, encode(DEFAULTS))  # 既定値で書き直してある
    assert load_settings(store) == Loaded(DEFAULTS, "", True)


def test_profile_full_local_storage_keeps_the_corrupt_value_where_it_is():
    fake = FakeStorage(quota=30)
    fake.items["clippingpoint/main.settings"] = "not base64 at all!"
    store = SaveStore(WebStorageBackend(FakeJs(fake)))
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_UNREADABLE, False)  # 退避できない
    assert fake.items == {"clippingpoint/main.settings": "not base64 at all!"}


def test_profile_newer_version_in_local_storage_is_kept():
    fake = FakeStorage()
    fake.items["clippingpoint/main.settings"] = base64.b64encode(raw(plain(), SETTINGS_VERSION + 1)).decode("ascii")
    before = dict(fake.items)
    store = SaveStore(WebStorageBackend(FakeJs(fake)))
    assert load_settings(store) == Loaded(DEFAULTS, storage.NOTICE_NEWER_VERSION, False)
    with pytest.raises(NewerVersionError):
        save_settings(store, SELFCHECK_SETTINGS)
    assert fake.items == before


# --- 保存の往復（検証の口のときに、アプリが回す） ---
def test_profile_selfcheck_passes_on_every_backend_and_leaves_its_key(tmp_path):
    for backend in backends(tmp_path):
        assert selfcheck(backend) == (True, ""), type(backend).__name__
        # 書いた鍵は、残す（道具が、自分で読んで照らす）。名前空間は selfcheck。ふつうの鍵（main）には触れない。
        assert backend.keys() == ["selfcheck.controls", "selfcheck.settings"]
        store = SaveStore(backend, profile.SELFCHECK_NAMESPACE)
        assert (store.get("settings"), store.get("controls")) == ((SETTINGS_VERSION, encode(SELFCHECK_SETTINGS)), (1, encode(SELFCHECK_CONTROLS)))
        assert selfcheck(backend) == (True, "")  # 2度目も通る（残っている鍵を、消してから回す）


def test_profile_selfcheck_does_not_touch_the_settings_of_the_player():
    backend = MemoryBackend()
    mine = Settings(sfx_volume=1, view="bumper")
    save_settings(SaveStore(backend), mine)
    before = backend.items[MAIN_KEY]
    assert selfcheck(backend) == (True, "")
    assert backend.items[MAIN_KEY] == before and load_settings(SaveStore(backend)).value == mine and MAIN_CONTROLS not in backend.items
    assert profile.SELFCHECK_NAMESPACE == "selfcheck" != storage.DEFAULT_NAMESPACE


@pytest.mark.parametrize("backend", [
    MemoryBackend(capacity=5), UnreadableBackend(), RefusingBackend("selfcheck.settings", StorageError), RefusingBackend("selfcheck.controls"),
])
def test_profile_selfcheck_reports_a_failure_with_its_reason_instead_of_raising(backend):
    ok, detail = selfcheck(backend)
    assert ok is False and detail


def test_profile_selfcheck_fails_when_the_value_does_not_come_back():
    class ForgetfulBackend(MemoryBackend):
        def write(self, key, data) -> None:
            pass  # 書いたふりをして、何も持たない

    class DamagingBackend(MemoryBackend):
        def write(self, key, data) -> None:
            super().write(key, data[:-1])  # 最後の1バイトを落として書く

    for backend in (ForgetfulBackend(), DamagingBackend()):
        ok, detail = selfcheck(backend)
        assert ok is False and detail
