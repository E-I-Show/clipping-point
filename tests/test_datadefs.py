"""定義データの読み込み検査と、試験用データの重ね方（cp_core.datadefs）のテスト。pyxel は読み込まない。

読み込み検査は、ファイルに触れない（受けるのは「相対の名 → 文」の辞書）。ファイルを読むのは、実物の定義データを
辞書にする所（real_sources）だけ。実物の表の定義は、並びと、入れ子の項目を持つ（車の値、コースの形、操作補正の値）。参照と、
省ける項目は、まだ持たない。それらは、作り物の表の定義（FAKE_TABLES）で確かめる。
項目の見本（ENTRY、PACK_CARS など）は、実物の項目を読んで作る（鍵が増えても、見本が、足りない鍵の問題を出さない）。
壊した場合は、どれも DataError になること（ほかの例外にならない）と、問題の行が、狙ったファイルと場所を指すことを見る。
表を足す、項目を足すときは、ここの BROKEN に、その表とその鍵の、壊した場合を足す（足さないと、末尾の節の見張りのテストが落ちる）。
見張りは、入れ子の項目、並びの中の項目、省ける項目の中まで開いて、鍵の道（engine.idle_rpm など）の全部に、壊した場合を求める。
壊した場合の札（どの鍵を壊したか）は、並ぶはずの行の場所と照らす（書いた人の申告のままにしない）。
数、入れ子の項目、並びの鍵の、壊した場合は、鍵の道から作る（GENERATED）。並ぶはずの行は、鍵の道と、決まった文から組み立てる
（読み込み検査の出力からは、作らない）。
項目をまたぐ検査（車の値の矛盾、コースの形の誤り、操作補正の段階の並びと対の順）は、読み込み検査を通して、問題の行の形と、呼ばれる条件を見る。
検査の中身は tests/test_vehicle.py、tests/test_track.py、tests/test_scenery.py、tests/test_controls.py。
ファイルを読む所は tests/test_data_files.py、道具 check の data の節は tests/test_check_tool.py。
"""
import dataclasses
import functools
import json
import math
import re
from collections import Counter

import pytest

import input_reference
from conftest import ROOT
from cp_core import audio_model, camera, car_shape, controls, datadefs, palette, profile, scenery, storage, track, vehicle
from cp_core import setup as car_setup
from cp_core.datadefs import (
    ONE_ENTRY,
    ONE_TABLE,
    TABLES,
    Bool,
    DataError,
    Enum,
    GameData,
    Ident,
    Int,
    Label,
    ListOf,
    Mml,
    Num,
    Obj,
    Opt,
    Ref,
    TableDef,
    load_game_data,
)

DATA = ROOT / "clipping_point" / "data"
CARS, LOOP, ASSISTS = "cars.json", "tracks/test_loop.json", "assists.json"  # 実物の定義データのファイル
CAR_IDS = ("kazane", "tsubame", "shirogane", "arashi")  # 実物の車の id。頭は、kazane のまま（壊す件とテストが、頭の1台を kazane として読む）
AKANE = "tracks/akane_short.json"  # 同じく、アカネ・ショート（どの並びも空でない、コースの項目の見本）
CAMERAS, PALETTES = "cameras.json", "palettes.json"  # 同じく、カメラとパレット（段0 区切り10）
AUDIO = "audio.json"  # 同じく、音（段1 区切り9）


def real_sources() -> dict:
    """実物の定義データ。「相対の名 → 文」の辞書。"""
    return {path.relative_to(DATA).as_posix(): path.read_text(encoding="utf-8") for path in sorted(DATA.rglob("*")) if path.is_file()}


def real_car() -> dict:
    """実物の車の項目（kazane）。引くたびに、新しい辞書。"""
    return json.loads(real_sources()[CARS])["cars"][0]


def real_loop() -> dict:
    """実物のコースの項目（test_loop）。ファイルの頭の注は、落とす。引くたびに、新しい辞書。"""
    return without(json.loads(real_sources()[LOOP]), "_notes")


def real_akane() -> dict:
    """実物のコースの項目（akane_short）。ファイルの頭の注は、落とす。引くたびに、新しい辞書。"""
    return without(json.loads(real_sources()[AKANE]), "_notes")


def real_assist() -> dict:
    """実物の操作補正の項目（default）。引くたびに、新しい辞書。"""
    return json.loads(real_sources()[ASSISTS])["assists"][0]


def real_camera() -> dict:
    """実物のカメラの項目（chase）。引くたびに、新しい辞書。"""
    return json.loads(real_sources()[CAMERAS])["cameras"][0]


def real_palette() -> dict:
    """実物のパレットの項目（evening）。引くたびに、新しい辞書。"""
    return json.loads(real_sources()[PALETTES])["palettes"][0]


def real_audio() -> dict:
    """実物の音の項目（default）。引くたびに、新しい辞書。"""
    return json.loads(real_sources()[AUDIO])["audio"][0]


def without(entry: dict, *keys) -> dict:
    """項目から、鍵を落としたもの。元の辞書は変えない。"""
    return {key: value for key, value in entry.items() if key not in keys}


def sources_around(name: str) -> dict:
    """ファイル name を壊す件の、まわりの定義データ。壊すのがアカネ・ショートでなければ、アカネ・ショートを外す（形の検査が重い。読む回数が、1,000回を超えるため）。"""
    return real_sources() if name == AKANE else without(real_sources(), AKANE)


def edited(name: str, change, sources=None) -> dict:
    """定義データのファイル1つを、JSONとして読んで、change で書き換えたもの。元の辞書は変えない。"""
    sources = dict(sources_around(name) if sources is None else sources)
    doc = json.loads(sources[name])
    change(doc)
    sources[name] = json.dumps(doc)
    return sources


def with_text(name: str, text, sources=None) -> dict:
    """定義データのファイル1つを、文のまま置き換えたもの（足すこともできる）。"""
    return {**(sources_around(name) if sources is None else sources), name: text}


@functools.lru_cache(maxsize=64)
def answer_of_check(table: str, text: str) -> tuple:
    """実物の表の定義の、項目をまたぐ検査の答え。text は、項目のJSONの文。同じ文なら、1度だけ計算する（検査は、項目だけから決まる関数）。"""
    return tuple(TABLES[table].check(json.loads(text)))


# 実物の表の定義と、同じもの。違いは、項目をまたぐ検査が、前と同じ項目の答えを、覚えておくことだけ。1つのファイルだけを壊す件を、1,000回を超えて回すテストで
# 使う（壊していない車とコースを、毎回、始めから検査し直すと、それだけで十数秒かかる）。検査が実物につながっていることは、TABLES を直に見るテストと、
# 壊した件そのものが見る（つながっていなければ、並ぶはずの行が出ない）。
REMEMBERING_TABLES = {
    name: table if table.check is None else dataclasses.replace(table, check=lambda entry, name=name: list(answer_of_check(name, json.dumps(entry))))
    for name, table in TABLES.items()
}


def problems_of(sources: dict, pack=None, tables=TABLES) -> list:
    """読み込み検査が並べた問題の行。DataError のほかの例外は、そのまま外へ出る（テストが落ちる）。"""
    with pytest.raises(DataError) as info:
        load_game_data(sources, pack, tables)
    return list(info.value.problems)


# --- 実物の定義データ ---
def test_datadefs_shipped_data_loads_with_no_warnings():
    data = load_game_data(real_sources())
    assert type(data) is GameData
    assert data.warnings == ()  # 出荷するデータは、警告0件
    assert data.counts() == {"cars": 4, "tracks": 2, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1} and data.ids("audio") == ("default",)
    assert data.ids("cars") == CAR_IDS and data.ids("tracks") == ("akane_short", "test_loop") and data.ids("assists") == ("default",)
    assert data.ids("cameras") == ("chase", "bumper") and data.ids("palettes") == ("evening",)
    car, loop, assist = data.entry("cars", "kazane"), data.entry("tracks", "test_loop"), data.entry("assists", "default")
    chase, evening = data.entry("cameras", "chase"), data.entry("palettes", "evening")
    assert (car["id"], car["name"], car["data_version"]) == ("kazane", "KAZANE", 4)
    assert (loop["id"], loop["name"], loop["data_version"]) == ("test_loop", "TEST LOOP", 2)
    akane = data.entry("tracks", "akane_short")
    assert (akane["id"], akane["name"], akane["data_version"]) == ("akane_short", "AKANE SHORT", 2)
    # 読み込んだ項目は、ファイルの項目と同じ（注の鍵のほかは、何も落とさず、何も足さない）。
    assert car == real_car() and loop == real_loop() and assist == real_assist() and chase == real_camera() and evening == real_palette()
    assert akane == real_akane() and list(akane) == list(TABLES["tracks"].fields)
    assert list(car) == list(TABLES["cars"].fields) and list(loop) == list(TABLES["tracks"].fields) and list(assist) == list(TABLES["assists"].fields)
    assert list(chase) == list(TABLES["cameras"].fields) and list(evening) == list(TABLES["palettes"].fields)
    # 走りの値、コースの形、操作補正の値の、頭の所を、数字でも固定する。
    assert car["body"]["mass_kg"] == 960.0 and car["drivetrain"]["gears"] == [3.136, 1.888, 1.33, 1.0, 0.86] and len(car["engine"]["torque_curve"]) == 6
    assert len(loop["control_points"]) == 72 and loop["control_points"][0] == {"x_m": 0.0, "z_m": 0.0, "y_m": 0.0, "width_m": 12.0, "bank_deg": 0.0}
    assert loop["sides"] == [] and loop["sides_default"] == {"kerb_m": 0.0, "grass_m": 8.0, "gravel_m": 0.0} and loop["line"] == {"s_m": 66.0}
    assert [len(akane[key]) for key in ("control_points", "sides", "corners", "checkpoints_s_m")] == [135, 28, 9, 3] and len(akane["ideal"]["offsets_m"]) == 450
    # 2つのコースで、路面の種類の値、壁、表の刻み、メッシュの寸法は、同じ。
    assert all(loop[key] == akane[key] for key in ("layout", "table", "surfaces", "wall", "mesh"))
    assert loop["surfaces"]["gravel"] == {"mu": 0.45, "roll_extra": 0.1, "roll_fast": 0.7, "bump": 0.5} and loop["layout"] == "forward"
    assert assist["reverse"] == {"stop_speed_m_s": 0.5, "brake_hold_s": 0.5, "pedal_press_min": 0.1}
    assert assist["touch"] == {"full_px": 70.0, "release_ticks": 3}
    # 描画の値（車の形、メッシュの寸法、カメラ、パレット）も、数字で固定する。
    sections = car["shape"].pop("sections")
    assert car["shape"] == {
        "height_m": 1.24, "ground_clearance_m": 0.17, "sill_y_m": 0.4, "tire_width_m": 0.22, "paint": "red", "wing": False,
        "pitch_deg_per_g": 1.5, "roll_deg_per_g": 5.0, "pitch_max_deg": 2.0, "roll_max_deg": 6.5,
    }
    assert [section["x_m"] for section in sections] == [-2.1, -1.95, -1.3, -0.7, 0.05, 0.8, 1.65, 2.0, 2.1]
    assert sections[4] == {"x_m": 0.05, "sill_half_m": 0.805, "belt_y_m": 0.78, "belt_half_m": 0.805, "top_y_m": 1.24, "top_half_m": 0.534}
    assert loop["mesh"] == {
        "step_m": 4.0, "road_strips": 4, "line_m": 0.2, "kerb_stripe_m": 4.0, "start_line_m": 2.0, "seam_gap_m": 25.0, "seam_m": 0.6,
        "mark_gap_m": 8.0, "mark_m": 2.4, "mark_width_m": 0.16, "mark_sides": [0.17, 0.55], "wall_height_m": 0.9, "wall_stripe_m": 8.0, "chunk_m": 60.0,
        "far_step_m": 8.0, "far_turn_deg": 12.0, "far_line_m": 0.4, "near_m": 40.0, "slope_ratio": 1.5, "ground_drop_m": 0.05, "ground_tile_m": 100.0,
    }
    # 景観物。仮の周回路には、置かない（指紋とテストの土台）。
    assert loop["scenery"] == [] and Counter(row["kind"] for row in akane["scenery"]) == {"sign_100": 2, "sign_50": 4, "gate": 1, "tree": 12}
    assert evening["backdrop"] == {
        "rows_px": 96,
        "ridges": [
            {"low_px": 14, "span_px": 16, "waves": 3, "phases_rad": [0.4, 2.1, 4.4]}, {"low_px": 5, "span_px": 8, "waves": 7, "phases_rad": [1.3, 5.2, 3.0]},
        ],
    }
    assert chase == {
        "id": "chase", "back_m": 6.2, "height_m": 2.1, "look_ahead_m": 6.0, "look_height_m": 0.9, "pitch_share": 0.0, "fov_deg": 58.0, "near_m": 0.3, "far_m": 300.0,
        "slip_max_deg": 30.0, "slip_from_m_s": 3.0, "slip_to_m_s": 8.0, "slip_rate_deg_s": 180.0,
    }
    assert data.entry("cameras", "bumper") == {
        "id": "bumper", "back_m": -1.6, "height_m": 0.62, "look_ahead_m": 30.0, "look_height_m": 0.5, "pitch_share": 1.0, "fov_deg": 62.0, "near_m": 0.15, "far_m": 300.0,
        "slip_max_deg": 0.0, "slip_from_m_s": 3.0, "slip_to_m_s": 8.0, "slip_rate_deg_s": 180.0,
    }
    # 音の値。どの鍵も必須。項目をまたぐ検査と、値の意味は tests/test_audio_model.py。
    sound = data.entry("audio", "default")
    assert sound == real_audio() and list(sound) == list(TABLES["audio"].fields)
    assert (sound["engine"]["ref_rpm"], sound["skid"]["use_on"], sound["skid"]["use_off"], sound["skid"]["off_ticks"]) == (1962.19, 1.06, 0.97, 6)
    assert [len(tone["wavetable"]) for tone in sound["tones"]] == [32, 2, 4, 0, 64, 64, 0, 0]
    assert len(evening["colors"]) == 32 and evening["colors"][0] == 0x16111D and evening["colors"][31] == 0xE26487 and evening["unshaded"] == [15, 30]
    assert data.pack is None and data.save_namespace == "main" == storage.DEFAULT_NAMESPACE


def key_tree(value):
    """入れ子の項目の、鍵の並び（値は見ない）。並び（トルクの曲線など）は、中を見ない。"""
    return [(key, key_tree(item)) for key, item in value.items()] if type(value) is dict else None


def test_datadefs_the_four_cars_have_the_same_keys_in_the_same_order_and_the_values_of_their_own():
    data = load_game_data(real_sources())
    cars = {ident: data.entry("cars", ident) for ident in CAR_IDS}
    assert all(key_tree(entry) == key_tree(cars["kazane"]) for entry in cars.values())
    assert [entry["name"] for entry in cars.values()] == ["KAZANE", "TSUBAME", "SHIROGANE", "ARASHI"]
    # 性格を分ける値（駆動方式、質量、出力、過給）を、数字でも固定する。
    assert [entry["drivetrain"]["front_drive"] for entry in cars.values()] == [0.0, 1.0, 0.0, 0.4]
    assert [(entry["body"]["mass_kg"], entry["engine"]["power_ps"]) for entry in cars.values()] == [(960.0, 145.0), (1040.0, 165.0), (1340.0, 280.0), (1390.0, 280.0)]
    assert [entry["engine"]["turbo"]["base"] for entry in cars.values()] == [1.0, 1.0, 0.55, 0.5]
    # グリップ：摩擦係数、重心の高さ、ブレーキの強さは、試作の値の 1.25倍、1.25分の1、1.25倍（2回目の試走の後）。制動の限界も、同じ。
    assert [entry["tires"]["mu"] for entry in cars.values()] == pytest.approx([1.25 * mu for mu in (1.0, 1.0, 1.05, 1.05)], abs=1e-12)
    assert [entry["body"]["cg_height_m"] for entry in cars.values()] == pytest.approx([height / 1.25 for height in (0.46, 0.5, 0.5, 0.52)], abs=1e-12)
    assert [entry["brakes"]["force_g"] for entry in cars.values()] == pytest.approx([1.25 * force for force in (1.25, 1.25, 1.3, 1.3)], abs=1e-12)
    assert {entry["pace"]["brake_g"] for entry in cars.values()} == {1.15}
    # 挙動の「始めの値」（段1の設計の「挙動の課題」）：後輪のグリップの倍率（2回目の試走の後に、カザネへ0.015、4回目の後に、アラシへ
    # 0.02足した。曲がり込みで、後ろが先に負けるのを抑える）、ダウンフォースの前軸の取り分、カザネだけの摩擦楕円。
    assert [entry["tires"]["grip_rear"] for entry in cars.values()] == pytest.approx([1.065, 1.03, 1.02 * 1.03, 1.05], abs=1e-12)
    assert {entry["aero"]["front_share"] for entry in cars.values()} == {0.3} and [entry["tires"]["ellipse_k"] for entry in cars.values()] == [0.85, 0.94, 0.94, 0.94]
    # 4台で同じにする値。前の制動配分は、どの車も、前軸の重量配分 ＋ 1.25 × 重心の高さ ÷ ホイールベース ＋ 0.02。
    assert all(entry[group] == cars["kazane"][group] for entry in cars.values() for group in ("steering", "lsd", "rest", "outputs"))
    assert {(entry["drivetrain"]["shift_ticks"], entry["drivetrain"]["shift_cue_k"], entry["suspension"]["bump_loss"], entry["data_version"]) for entry in cars.values()} == {(13, 0.93, 0.2, 4)}
    # エンジンブレーキと、惰行の上乗せ（両方のペダルを離しているときだけ足す分）。4台で同じ。
    assert {tuple(entry["engine"][key] for key in ("engine_brake_k", "coast_brake_k", "coast_brake_max_g", "coast_pedal")) for entry in cars.values()} == {(0.18, 0.18, 0.05, 0.3)}
    # 車の形：断面の表は、試作の箱形クーペ（COUPE）から作る。半幅は、（車輪の外の面 − 0.015）÷ 0.86 倍（小数3桁）。屋根の2つの断面の上面は、全高から。
    coupe = (
        (-2.10, 0.70, 0.60, 0.70, 0.58), (-1.95, 0.84, 0.70, 0.82, 0.66), (-1.30, 0.86, 0.76, 0.86, 0.68), (-0.70, 0.86, 0.78, None, 0.56), (0.05, 0.86, 0.78, None, 0.57),
        (0.80, 0.86, 0.76, 0.80, 0.70), (1.65, 0.84, 0.68, 0.70, 0.68), (2.00, 0.80, 0.58, 0.62, 0.62), (2.10, 0.70, 0.50, 0.52, 0.56),
    )  # x、腰板と窓の下の半幅、窓の下の高さ、上面の高さ、上面の半幅
    for entry in cars.values():
        shape = entry["shape"]
        scale, height = (0.5 * entry["body"]["track_m"] + 0.5 * shape["tire_width_m"] - 0.015) / 0.86, shape["height_m"]
        roof = {3: height - 0.02, 4: height}
        for index, (section, (x, half, belt_y, top_y, top_half)) in enumerate(zip(shape["sections"], coupe, strict=True)):
            assert (section["x_m"], section["belt_y_m"], section["top_y_m"]) == pytest.approx((x, belt_y, roof.get(index, top_y))), (entry["id"], index)
            assert (section["sill_half_m"], section["belt_half_m"], section["top_half_m"]) == pytest.approx((half * scale, half * scale, top_half * scale), abs=0.00051), (entry["id"], index)
    for entry in cars.values():
        body = entry["body"]
        assert entry["brakes"]["front_share"] == pytest.approx(body["front_weight"] + 1.25 * body["cg_height_m"] / body["wheelbase_m"] + 0.02, abs=1e-12)


def test_datadefs_shipped_entries_build_the_car_the_track_and_the_controls():
    # 読み込んだ項目から、車の値、コースの表、操作補正の値が作れる（使う側が読む鍵が、表の定義と食い違っていない）。
    data = load_game_data(real_sources())
    assert [vehicle.spec_from_entry(data.entry("cars", ident)).car_id for ident in data.ids("cars")] == list(CAR_IDS)
    assert controls.resolve(data.entry("assists", controls.DEFAULT_SET), input_reference.tool_options()).brake_hold_ticks == 30
    for ident in data.ids("tracks"):
        assert track.build_track(data.entry("tracks", ident)).track_id == ident
        assert list(data.entry("tracks", ident)["surfaces"]) == list(track.SURFACES)  # 路面の種類ごとに、値がある
    # 描画の側（車の形、メッシュ用の数値、カメラの値、パレット）も、読み込んだ項目から作れる。使う項目の id は、使う側の定数。
    assert [car_shape.build_car_shape(data.entry("cars", ident)).triangle_count for ident in data.ids("cars")] == [248, 248, 270, 270]
    assert len(track.build_track(data.entry("tracks", "test_loop")).mesh_chunks()) == 12
    assert [camera.spec_from_entry(data.entry("cameras", view)).camera_id for view in camera.VIEWS] == ["chase", "bumper"]
    assert len(palette.palette_from_entry(data.entry("palettes", palette.EVENING)).colors) == palette.COLOR_COUNT == 32


def test_datadefs_shipped_files_carry_their_notes_and_the_notes_are_not_handed_out():
    # 根拠の薄い値は、同じファイルの頭の _notes に「仮の値：<根拠>。<合わせる時>」と書く。注は、使う側へ渡らない。
    for name, text in real_sources().items():
        notes = json.loads(text)["_notes"]
        assert notes and all(note.startswith("仮の値：") for note in notes.values()), name
    data = load_game_data(real_sources())
    for table in TABLES:
        for ident in data.ids(table):
            assert not [key for key in data.entry(table, ident) if key.startswith("_")]


def test_datadefs_real_table_definitions_are_cars_tracks_assists_cameras_palettes_and_audio():
    assert list(TABLES) == ["cars", "tracks", "assists", "cameras", "palettes", "audio"]
    assert TABLES["cars"].layout == ONE_TABLE and TABLES["tracks"].layout == ONE_ENTRY and TABLES["assists"].layout == ONE_TABLE
    assert TABLES["cameras"].layout == ONE_TABLE and TABLES["palettes"].layout == ONE_TABLE and TABLES["audio"].layout == ONE_TABLE
    # 音。音色は、ちょうど8つ。MML は、空でない、400字までの、決めた字だけの文字列。
    sound = TABLES["audio"].fields
    assert list(sound) == ["id", "tones", "engine", "skid", "rough", "kerb", "effects", "contact"] and (sound["tones"].min_len, sound["tones"].max_len) == (8, 8)
    assert [path for path in key_paths(sound) if type(rules_along(sound, path)[-1][1]) is Mml] == list(audio_model.MML_PATHS)
    for name in ("cars", "tracks"):
        table = TABLES[name]
        assert list(table.fields)[:3] == ["id", "name", "data_version"]
        assert type(table.fields["id"]) is Ident and type(table.fields["name"]) is Label
        assert table.fields["name"].max_len == datadefs.NAME_MAX == 14  # 車名もコース名も、14字まで
        assert type(table.fields["data_version"]) is Int
        assert (table.fields["data_version"].low, table.fields["data_version"].high) == (1, None)  # データの版は、1以上の整数
    assert list(TABLES["cars"].fields)[3:] == [
        "body", "steering", "engine", "drivetrain", "lsd", "pace", "tires", "suspension", "brakes", "aero", "rest", "outputs", "setup", "shape",
    ]
    # セッティングの段階の値。項目の並びは cp_core/setup.py と同じ。どの並びも、段階の数ちょうど（ステアリングは3、ほかは5）で、中は数。省ける鍵は、無い。
    levels = TABLES["cars"].fields["setup"].fields
    assert tuple(levels) == car_setup.ITEMS and [tuple(item.fields) for item in levels.values()] == [tuple(key for key, *_ in car_setup.RULES[name]) for name in car_setup.ITEMS]
    for name, count in zip(car_setup.ITEMS, (5, 5, 5, 5, 5, 3), strict=True):
        assert all(type(rule) is ListOf and (rule.min_len, rule.max_len) == (count, count) and type(rule.item) is Num for rule in levels[name].fields.values()), name
    assert list(TABLES["tracks"].fields)[3:] == [
        "layout", "table", "surfaces", "wall", "line", "grid", "checkpoints_s_m", "sides_default", "sides", "corners", "mesh", "scenery", "ideal", "control_points",
    ]
    # コースの項目の、範囲と、並びの長さ（設計の「コースの項目の形」）。どの鍵も必須。空でよい並びは、路肩の区間と、景観物だけ。
    fields = TABLES["tracks"].fields
    assert fields["layout"].choices == ("forward",) and fields["grid"].fields["pole_side"].choices == ("L", "R") == fields["sides"].item.fields["side"].choices
    ranges = {
        "surfaces.gravel.mu": (0.05, 2.0), "surfaces.kerb.roll_extra": (0.0, 1.0), "surfaces.grass.bump": (0.0, 1.0), "line.s_m": (0.0, 20000.0),
        "grid.slots": (1, 32), "grid.first_gap_m": (1.0, 100.0), "grid.slot_gap_m": (3.0, 50.0), "grid.lateral_m": (0.0, 20.0),
        "sides_default.kerb_m": (0.0, 60.0), "sides.gravel_m": (0.0, 60.0), "sides.from_s_m": (0.0, 20000.0), "corners.to_s_m": (0.0, 20000.0),
        "ideal.shape_digest": (0, 2 ** 32 - 1), "control_points.y_m": (-500.0, 500.0), "control_points.width_m": (4.0, 30.0), "control_points.bank_deg": (-15.0, 15.0),
    }
    for path, want in ranges.items():
        rule = rules_along(fields, path)[-1][1]
        assert (rule.low, rule.high) == want, path
    lists = {path: rules_along(fields, path)[-1][1] for path in key_paths(fields) if type(rules_along(fields, path)[-1][1]) is ListOf}
    assert {path: (rule.min_len, rule.max_len) for path, rule in lists.items()} == {
        "checkpoints_s_m": (2, 8), "sides": (0, 200), "corners": (1, 40), "mesh.mark_sides": (2, 2), "scenery": (0, 100), "ideal.offsets_m": (8, 4000), "control_points": (4, 2000),
    }
    assert (lists["ideal.offsets_m"].item.low, lists["ideal.offsets_m"].item.high) == (-30.0, 30.0)
    groups = [fields, *(rule.fields for rule in fields.values() if type(rule) is Obj), *(rule.item.fields for rule in lists.values() if type(rule.item) is Obj)]
    assert all(type(rule) is not Opt for group in groups for rule in group.values())  # 省ける鍵は、無い
    # 操作補正。調整項目の並びは、どれも段階1〜5の5つ。既定の段階は、2つの組とも、8項目の名を鍵にした、1〜5の整数。
    assist = TABLES["assists"].fields
    assert list(assist) == ["id", "items", "presets", "fixed", "reverse", "touch"] and type(assist["id"]) is Ident
    assert tuple(assist["items"].fields) == controls.ITEMS and list(assist["presets"].fields) == ["analog", "digital"]
    for item in assist["items"].fields.values():
        words, levels = dict(list(item.fields.items())[:3]), dict(list(item.fields.items())[3:])
        assert tuple(words) == controls.ITEM_WORDS and all(type(rule) is Label and rule.max_len == 14 for rule in words.values())
        assert levels and all(type(rule) is ListOf and (rule.min_len, rule.max_len) == (5, 5) and type(rule.item) is Num for rule in levels.values())
    for preset in assist["presets"].fields.values():
        assert tuple(preset.fields) == controls.ITEMS and all(type(rule) is Int and (rule.low, rule.high) == (1, 5) for rule in preset.fields.values())
    groups = [assist, *(rule.fields for rule in assist.values() if type(rule) is Obj), *(item.fields for item in assist["items"].fields.values())]
    assert all(type(rule) is not Opt for group in groups for rule in group.values())  # 省ける鍵は、無い
    lens = TABLES["cameras"].fields
    assert list(lens) == [
        "id", "back_m", "height_m", "look_ahead_m", "look_height_m", "pitch_share", "fov_deg", "near_m", "far_m",
        "slip_max_deg", "slip_from_m_s", "slip_to_m_s", "slip_rate_deg_s",
    ]
    assert (lens["slip_max_deg"].low, lens["slip_max_deg"].high) == (0.0, 90.0)  # 滑りに合わせて回す角の上限は、90度まで（超えると、後ろ向きに進むときの減らし方が、つながらない）
    # 目は、車の後方50 mから、前方5 mまで（バンパー）。路面の前後の傾きを足す割合は、0〜1。
    assert (lens["back_m"].low, lens["back_m"].high) == (-5.0, 50.0) and (lens["pitch_share"].low, lens["pitch_share"].high) == (0.0, 1.0)
    assert list(TABLES["palettes"].fields) == ["id", "colors", "unshaded", "backdrop"]
    assert type(TABLES["cameras"].fields["id"]) is Ident and type(TABLES["palettes"].fields["id"]) is Ident
    look = TABLES["cars"].fields["shape"].fields
    assert list(look) == [
        "height_m", "ground_clearance_m", "sill_y_m", "tire_width_m", "paint", "wing", "pitch_deg_per_g", "roll_deg_per_g", "pitch_max_deg", "roll_max_deg", "sections",
    ]
    # 断面は、ちょうど9つ（面の名の表が、断面の間の数で決まる）。車体の色は、決めた役割のどれか。
    assert type(look["sections"]) is ListOf and (look["sections"].min_len, look["sections"].max_len) == (9, 9) == (len(car_shape.SEGMENT_FACES) + 1,) * 2
    assert list(look["sections"].item.fields) == ["x_m", "sill_half_m", "belt_y_m", "belt_half_m", "top_y_m", "top_half_m"]
    assert look["paint"].choices == car_shape.PAINTS and set(car_shape.PAINTS) <= set(palette.ROLES)
    assert list(TABLES["tracks"].fields["mesh"].fields) == [
        "step_m", "road_strips", "line_m", "kerb_stripe_m", "start_line_m", "seam_gap_m", "seam_m",
        "mark_gap_m", "mark_m", "mark_width_m", "mark_sides", "wall_height_m", "wall_stripe_m", "chunk_m",
        "far_step_m", "far_turn_deg", "far_line_m", "near_m", "slope_ratio", "ground_drop_m", "ground_tile_m",
    ]
    # 景観物。種類は、決めた4つ。空でよい。
    rows = TABLES["tracks"].fields["scenery"]
    assert type(rows) is ListOf and rows.min_len == 0 and list(rows.item.fields) == ["kind", "s_m", "lateral_m", "size_m"]
    assert rows.item.fields["kind"].choices == ("sign_100", "sign_50", "gate", "tree") == scenery.KINDS
    # 背景の山並みは、遠い尾根と近い尾根の、ちょうど2本。波の数は、1以上の整数（1周で、継ぎ目がつながる）。重ねる波は、3つ。
    backdrop = TABLES["palettes"].fields["backdrop"].fields
    ridges = backdrop["ridges"]
    assert list(backdrop) == ["rows_px", "ridges"] and (ridges.min_len, ridges.max_len) == (2, 2) and backdrop["rows_px"].low >= 1
    assert list(ridges.item.fields) == ["low_px", "span_px", "waves", "phases_rad"]
    assert type(ridges.item.fields["waves"]) is Int and ridges.item.fields["waves"].low == 1
    assert (ridges.item.fields["phases_rad"].min_len, ridges.item.fields["phases_rad"].max_len) == (3, 3)
    # パレットの色は、ちょうど32個（0〜16,777,215 の整数）。陰影で暗くしない色の番号は、0〜31 が、1個以上。
    colors, unshaded = TABLES["palettes"].fields["colors"], TABLES["palettes"].fields["unshaded"]
    assert type(colors) is ListOf and (colors.min_len, colors.max_len) == (32, 32) and type(colors.item) is Int and (colors.item.low, colors.item.high) == (0, 16777215)
    assert type(unshaded) is ListOf and (unshaded.min_len, unshaded.max_len) == (1, 32) and type(unshaded.item) is Int and (unshaded.item.low, unshaded.item.high) == (0, 31)
    # 項目をまたぐ検査は、車、コース、操作補正、カメラが持つ。検査の関数は、使う側のモジュールに置く（datadefs が読み込む向き）。
    # 車は、車の値の矛盾（vehicle）と、車の形の寸法の矛盾（car_shape）を、続けて並べる。
    # コースは、形（track）を見て、問題が1件も無いときだけ、景観物の置き場所（scenery）を見る。
    assert TABLES["cars"].check is datadefs.car_problems and TABLES["tracks"].check is datadefs.track_problems
    assert TABLES["assists"].check is controls.assist_problems and TABLES["cameras"].check is camera.camera_problems and TABLES["palettes"].check is None
    entry = real_car()
    entry["drivetrain"]["gears"] = [1.0, 2.0]
    entry["shape"]["height_m"] = 1.0
    assert datadefs.car_problems(entry) == vehicle.spec_problems(entry) + car_shape.shape_problems(entry)
    assert [path for path, _ in datadefs.car_problems(entry)] == [("drivetrain", "gears", 1), ("shape", "height_m")]
    assert datadefs.car_problems(real_car()) == []
    # セッティングの段階の値（setup）は、その2つの問題が1件も無いときだけ見る。
    entry["setup"]["steering"]["rate_k"][1] = 1.1
    assert [path for path, _ in datadefs.car_problems(entry)] == [("drivetrain", "gears", 1), ("shape", "height_m")]
    entry = real_car()
    entry["setup"]["steering"]["rate_k"][1] = 1.1
    assert [path for path, _ in datadefs.car_problems(entry)] == [("setup", "steering", "rate_k", 1)]
    course = real_akane()
    course["scenery"][0]["lateral_m"] = 0.0
    assert datadefs.track_problems(course) == scenery.scenery_problems(course, track.build_track(course)) and len(datadefs.track_problems(course)) == 1
    course["line"]["s_m"] = 1801.0
    assert datadefs.track_problems(course) == track.shape_problems(course) and [path for path, _ in datadefs.track_problems(course)] == [("line", "s_m")]
    assert datadefs.track_problems(real_akane()) == [] == datadefs.track_problems(real_loop())
    assert TableDef(ONE_TABLE, {"id": Ident()}).check is None  # 省けば、無い


def zero_is_outside(rule) -> bool:
    return type(rule) is Num and rule.check(0) is not None and rule.check(0.0) is not None


def test_datadefs_values_that_would_divide_by_zero_cannot_be_zero():
    # 0で割ることになる値は、鍵の規則の範囲で、0を外す（車の値を作る計算と、1 tickの計算が、止まらない）。
    car = TABLES["cars"].fields
    for group, keys in (
        ("body", ("mass_kg", "wheelbase_m", "track_m", "front_weight", "yaw_inertia_k")),
        ("engine", ("power_ps", "redline_rpm", "torque_step_rpm", "rpm_smooth_s", "coast_pedal")),
        ("drivetrain", ("reverse_gear", "final_gear", "wheel_radius_m")),
        ("pace", ("lateral_g", "brake_g", "traction_g")),
        ("tires", ("mu", "peak_slip_rad", "curve_c", "low_speed_reg_m_s")),
        ("suspension", ("load_transfer_s",)),
        ("outputs", ("slip_speed_floor_m_s",)),
        ("lsd", ("drive_use_k",)),
    ):
        for key in keys:
            assert zero_is_outside(car[group].fields[key]), (group, key)
    # セッティングの段階の値：掛ける値と、渡す強さの計算で割るロック率。
    levels = car["setup"].fields
    assert all(zero_is_outside(rule.item) for item in levels.values() for key, rule in item.fields.items() if key.endswith("_k") or key in ("lock", "load_transfer_s"))
    turbo = car["engine"].fields["turbo"].fields
    assert zero_is_outside(turbo["base"]) and turbo["base"].high == 1.0
    assert all(turbo[key].low > 1.0 / 60.0 for key in ("lag_up_s", "lag_down_s"))  # 1 tickより短い遅れだと、過給が行き過ぎる
    assert (car["drivetrain"].fields["shift_ticks"].low, car["drivetrain"].fields["shift_ticks"].high) == (1, 60)
    assert zero_is_outside(car["drivetrain"].fields["shift_cue_k"]) and car["drivetrain"].fields["shift_cue_k"].high == 1.0  # 上げる回転数より後に、合図しない
    assert car["suspension"].fields["bump_loss"].high < 1.0  # 1だと、荒れた路面で、グリップが0になる
    assert car["body"].fields["front_weight"].high < 1.0  # 1でも、後軸の荷重が0になる
    assert zero_is_outside(car["drivetrain"].fields["gears"].item) and zero_is_outside(car["engine"].fields["torque_curve"].item.fields["ratio"])
    loop = TABLES["tracks"].fields
    width = loop["control_points"].item.fields["width_m"]
    assert all(zero_is_outside(loop["table"].fields[key]) for key in ("sample_step_m", "dense_step_m")) and zero_is_outside(width)
    assert all(zero_is_outside(rule.fields["mu"]) for rule in loop["surfaces"].fields.values())  # 摩擦係数が0の路面では、進めない
    assert loop["control_points"].item.fields["bank_deg"].high < 90.0  # バンクの傾きは tan(バンク)
    # 操作補正。時間は、段階の値も、固定の値も、1 tick（約0.017秒）より長い0.02秒から。
    assist = TABLES["assists"].fields
    items, fixed = assist["items"].fields, assist["fixed"].fields
    times = [rule.item for item in items.values() for key, rule in item.fields.items() if key.endswith("_s")] + [fixed["counter_hold_s"], fixed["pedal_analog_s"]]
    assert len(times) == 9 and all(rule.low == 0.02 for rule in times)
    assert zero_is_outside(fixed["limit_min_speed_m_s"]) and zero_is_outside(fixed["digital_ramp"]) and zero_is_outside(assist["reverse"].fields["pedal_press_min"])
    assert zero_is_outside(assist["touch"].fields["full_px"])  # 指の動きを、これで割る
    assert zero_is_outside(items["steer_curve"].fields["digital_start"].item) and items["steer_curve"].fields["digital_start"].item.high == 1.0  # 0だと、押しても動き出さない
    assert all(zero_is_outside(fixed[key]) for key in ("brake_recover_per_s", "drive_recover_per_s", "brake_cap_min", "drive_cap_min"))  # 0だと、絞った上限が、戻らない
    assert all((items[name].fields[key].item.low, items[name].fields[key].item.high) == (0.0, 1.0) for name, key in (("steer_curve", "analog_k"), ("throttle_curve", "k"), ("brake_curve", "k")))
    # 遊びの上限は、全倒し（全踏み）の線の下限より小さい（遊びと全倒しの間で、0で割らない）。
    assert max(items["dead_zone"].fields["dead"].item.high, fixed["pedal_dead"].high) < min(fixed["steer_full"].low, fixed["pedal_full"].low)
    # 描画の値。メッシュの断面の間隔と塊の長さ、路面を割る数、タイヤの幅、画角（焦点距離は、tan(画角÷2) で割る）。
    mesh = loop["mesh"].fields
    assert zero_is_outside(mesh["step_m"]) and zero_is_outside(mesh["chunk_m"]) and zero_is_outside(mesh["line_m"]) and mesh["road_strips"].low == 1
    # 縁石と壁の色、継ぎ目の数は、距離を、これで割って決める。帯の長さが0だと、つぶれた三角形になる。
    assert all(zero_is_outside(mesh[key]) for key in ("kerb_stripe_m", "wall_stripe_m", "seam_gap_m", "start_line_m", "seam_m", "mark_gap_m", "mark_m", "mark_width_m"))
    assert mesh["seam_m"].high < mesh["seam_gap_m"].low  # 隣の継ぎ目と、重ならない
    assert 2.0 * mesh["line_m"].high < width.low and 2.0 * mesh["far_line_m"].high < width.low  # 白線2本は、舗装の幅の下限に収まる（路面の幅が、0にならない）
    # 遠い版の断面の間隔、法面の傾き、地面の板を下げる量。0だと、断面が選べない、法面がつぶれる、板と舗装が同じ高さで競り合う。
    assert all(zero_is_outside(mesh[key]) for key in ("far_step_m", "far_turn_deg", "far_line_m", "slope_ratio", "ground_drop_m"))
    # 地面の板を割る四角の大きさ（割り算に使う）と、景観物の大きさ（0だと、つぶれた三角形になる）。
    assert zero_is_outside(mesh["ground_tile_m"]) and zero_is_outside(loop["scenery"].item.fields["size_m"])
    assert zero_is_outside(car["shape"].fields["tire_width_m"]) and zero_is_outside(car["shape"].fields["height_m"])
    lens = TABLES["cameras"].fields
    assert zero_is_outside(lens["fov_deg"]) and lens["fov_deg"].high < 180.0 and zero_is_outside(lens["near_m"])  # 目と注視点が、同じ所に来ないことは、項目をまたぐ検査が見る
    assert lens["near_m"].high <= 1.0 < lens["far_m"].low  # 手前は 1.0 を超えない（足元が欠ける）。奥は、いつも、手前より遠い


# --- 実物の定義データを、1か所ずつ壊す。{名前: (表, 札, 壊したファイルの辞書, 並ぶはずの問題の行)} ---
# 札は、壊した鍵の道（頭の階の鍵は name、入れ子の中の鍵は engine.idle_rpm、並びの中の項目の鍵は engine.curve.rpm）。
# どの鍵でもない所を壊した件（知らない鍵、空の表）は None。札は、並ぶはずの行の場所と照らされる（下の見張り）。
def car(**values):
    return edited(CARS, lambda doc: doc["cars"][0].update(values))


def loop(**values):
    return edited(LOOP, lambda doc: doc.update(values))


def assist(**values):
    return edited(ASSISTS, lambda doc: doc["assists"][0].update(values))


def assist_at(*path, **values):
    """実物の操作補正の項目の、入れ子（items、counter など）の中の値を、書き換えたもの（足すこともできる）。"""
    return edited(ASSISTS, lambda doc: functools.reduce(lambda holder, key: holder[key], path, doc["assists"][0]).update(values))


def car_group(group: str, **values):
    """実物の車の、入れ子の項目（body、engine など）の中の値を、書き換えたもの。"""
    return edited(CARS, lambda doc: doc["cars"][0][group].update(values))


def car_setup_levels(item: str, **values):
    """実物の車の、セッティングの項目 item の、段階の値の並びを、書き換えたもの。"""
    return edited(CARS, lambda doc: doc["cars"][0]["setup"][item].update(values))


def car_section(index: int, **values):
    """実物の車の形の、断面 index の値を、書き換えたもの。"""
    return edited(CARS, lambda doc: doc["cars"][0]["shape"]["sections"][index].update(values))


def loop_group(group: str, **values):
    """実物の仮の周回路の、入れ子の項目（line、grid、mesh など）の中の値を、書き換えたもの。"""
    return edited(LOOP, lambda doc: doc[group].update(values))


def akane(change):
    """実物のアカネ・ショートの項目を、change で書き換えたもの。"""
    return edited(AKANE, change)


def chase_camera(**values):
    return edited(CAMERAS, lambda doc: doc["cameras"][0].update(values))


def sound_entry(change):
    """実物の音の項目を、change で書き換えたもの。"""
    return edited(AUDIO, lambda doc: change(doc["audio"][0]))


def evening_palette(**values):
    return edited(PALETTES, lambda doc: doc["palettes"][0].update(values))


def evening_colors(change):
    """実物のパレットの、色の並びを、change で書き換えたもの。"""
    return edited(PALETTES, lambda doc: change(doc["palettes"][0]["colors"]))


def backdrop(change):
    """実物のパレットの、背景の寸法を、change で書き換えたもの。"""
    return edited(PALETTES, lambda doc: change(doc["palettes"][0]["backdrop"]))


def key_paths(fields: dict, prefix: str = "") -> list:
    """鍵ごとの規則の、鍵の道の全部（定義の順）。入れ子の項目、並びの中の項目、省ける項目の中も開く。

    {"engine": Obj({"idle_rpm": …, "curve": ListOf(Obj({"rpm": …}), …)})} なら、engine、engine.idle_rpm、engine.curve、engine.curve.rpm。
    """
    found = []
    for key, rule in fields.items():
        path = f"{prefix}{key}"
        found.append(path)
        while isinstance(rule, (Opt, ListOf)):  # 省ける項目と並びは、中の規則まで開く
            rule = rule.inner if isinstance(rule, Opt) else rule.item
        if isinstance(rule, Obj):
            found += key_paths(rule.fields, f"{path}.")
    return found


BROKEN = {
    "cars unknown key": ("cars", None, car(nmae="KAZANE"), ["cars.json:cars[0].nmae: unknown key"]),
    "cars missing key": ("cars", "name", edited(CARS, lambda doc: doc["cars"][0].pop("name")), ["cars.json:cars[0].name: missing"]),
    "cars bool where int": ("cars", "data_version", car(data_version=True), ["cars.json:cars[0].data_version: expected an integer, got bool"]),
    "cars string where int": ("cars", "data_version", car(data_version="1"), ["cars.json:cars[0].data_version: expected an integer, got str"]),
    "cars float where int": ("cars", "data_version", car(data_version=1.0), ["cars.json:cars[0].data_version: expected an integer, got float"]),
    "cars out of range": ("cars", "data_version", car(data_version=0), ["cars.json:cars[0].data_version: 0 is outside 1.."]),
    "cars non-ascii label": ("cars", "name", car(name="カザネ"), ["cars.json:cars[0].name: 'カザネ' has characters outside printable ASCII"]),
    "cars label too long": ("cars", "name", car(name="K" * 15), [f"cars.json:cars[0].name: '{'K' * 15}' is 15 characters (at most 14)"]),
    "cars empty label": ("cars", "name", car(name=""), ["cars.json:cars[0].name: expected a non-empty text, got ''"]),
    "cars bad id": ("cars", "id", car(id="Kazane RS"), ["cars.json:cars[0].id: 'Kazane RS' is not an id (lowercase ASCII, digits, _)"]),
    "cars duplicate id": (
        "cars", "id", edited(CARS, lambda doc: doc["cars"].append(dict(doc["cars"][0]))), ["cars.json:cars[4].id: duplicate id 'kazane'"],
    ),
    "cars empty table": ("cars", None, edited(CARS, lambda doc: doc["cars"].clear()), ["cars.json:cars: no entries"]),
    "tracks unknown key": ("tracks", None, loop(lenght_m=1800), ["tracks/test_loop.json:lenght_m: unknown key"]),
    "tracks missing key": (
        "tracks", "data_version", edited(LOOP, lambda doc: doc.pop("data_version")), ["tracks/test_loop.json:data_version: missing"],
    ),
    "tracks bool where int": ("tracks", "data_version", loop(data_version=False), ["tracks/test_loop.json:data_version: expected an integer, got bool"]),
    "tracks out of range": ("tracks", "data_version", loop(data_version=-3), ["tracks/test_loop.json:data_version: -3 is outside 1.."]),
    "tracks non-ascii label": ("tracks", "name", loop(name="テスト"), ["tracks/test_loop.json:name: 'テスト' has characters outside printable ASCII"]),
    "tracks label too long": ("tracks", "name", loop(name="TEST LOOP LONG!"), ["tracks/test_loop.json:name: 'TEST LOOP LONG!' is 15 characters (at most 14)"]),
    "tracks file name differs from id": (
        "tracks", "id", loop(id="other_loop"), ["tracks/test_loop.json:id: 'other_loop' does not match the file name 'test_loop'"],
    ),
    "tracks bad id": (
        "tracks", "id", {**without(real_sources(), LOOP), "tracks/Test Loop.json": json.dumps({**real_loop(), "id": "Test Loop"})},
        ["tracks/Test Loop.json:id: 'Test Loop' is not an id (lowercase ASCII, digits, _)"],
    ),
    "assists unknown key": ("assists", None, assist(steeer={}), ["assists.json:assists[0].steeer: unknown key"]),
    "assists unknown key in an item": (
        "assists", None, assist_at("items", "counter", strength=1.0), ["assists.json:assists[0].items.counter.strength: unknown key"],
    ),
    "assists unknown item": ("assists", None, assist_at("presets", "digital", steer_curv=4), ["assists.json:assists[0].presets.digital.steer_curv: unknown key"]),
    "assists four levels": (
        "assists", "items.speed_lock.ka", assist_at("items", "speed_lock", ka=[1.25, 1.1, 1.0, 0.92]),
        ["assists.json:assists[0].items.speed_lock.ka: expected a list of 5..5 items, got 4"],
    ),
    "assists six levels": (
        "assists", "items.dead_zone.dead", assist_at("items", "dead_zone", dead=[0.03, 0.06, 0.1, 0.15, 0.2, 0.25]),
        ["assists.json:assists[0].items.dead_zone.dead: expected a list of 5..5 items, got 6"],
    ),
    "assists level that is not a number": (
        "assists", "items.counter.rate", assist_at("items", "counter", rate=[1.0, 1.7, None, 2.5, 3.0]),
        ["assists.json:assists[0].items.counter.rate[2]: expected a number, got NoneType"],
    ),
    "assists curve beyond one": (
        "assists", "items.steer_curve.analog_k", assist_at("items", "steer_curve", analog_k=[0.0, 0.2, 0.4, 0.6, 1.1]),
        ["assists.json:assists[0].items.steer_curve.analog_k[4]: 1.1 is outside 0.0..1.0"],
    ),
    "assists time shorter than a tick": (
        "assists", "items.steer_speed.analog_full_s", assist_at("items", "steer_speed", analog_full_s=[0.16, 0.12, 0.09, 0.07, 0.01]),
        ["assists.json:assists[0].items.steer_speed.analog_full_s[4]: 0.01 is outside 0.02..5.0"],
    ),
    "assists key that never starts to turn": (
        "assists", "items.steer_curve.digital_start", assist_at("items", "steer_curve", digital_start=[1.0, 0.7, 0.5, 0.35, 0.0]),
        ["assists.json:assists[0].items.steer_curve.digital_start[4]: 0.0 is outside 0.01..1.0"],
    ),
    "assists preset level zero": ("assists", "presets.analog.counter", assist_at("presets", "analog", counter=0), ["assists.json:assists[0].presets.analog.counter: 0 is outside 1..5"]),
    "assists preset level six": ("assists", "presets.digital.counter", assist_at("presets", "digital", counter=6), ["assists.json:assists[0].presets.digital.counter: 6 is outside 1..5"]),
    "assists preset level that is a bool": (
        "assists", "presets.analog.dead_zone", assist_at("presets", "analog", dead_zone=True), ["assists.json:assists[0].presets.analog.dead_zone: expected an integer, got bool"],
    ),
    "assists label that is too long": (
        "assists", "items.throttle_curve.label", assist_at("items", "throttle_curve", label="THROTTLE CURVES"),
        ["assists.json:assists[0].items.throttle_curve.label: 'THROTTLE CURVES' is 15 characters (at most 14)"],
    ),
    "assists touch that keeps nothing after a release": (
        "assists", "touch.release_ticks", assist_at("touch", release_ticks=0), ["assists.json:assists[0].touch.release_ticks: 0 is outside 1..30"],
    ),
    # 項目をまたぐ検査（段階の並び、対の順。cp_core/controls.py）。
    "assists levels out of order": (
        "assists", "items.steer_speed.digital_full_s", assist_at("items", "steer_speed", digital_full_s=[0.5, 0.4, 0.32, 0.35, 0.19]),
        ["assists.json:assists[0].items.steer_speed.digital_full_s[3]: 0.35 breaks the order of the levels ([0.5, 0.4, 0.32, 0.35, 0.19]): they must keep rising or keep falling"],
    ),
    "assists levels that are all the same": (
        "assists", "items.brake_curve.k", assist_at("items", "brake_curve", k=[0.4] * 5), ["assists.json:assists[0].items.brake_curve.k: every level has the same value (0.4)"],
    ),
    "assists counter that is never off": (
        "assists", "items.counter.gain", assist_at("items", "counter", gain=[0.5, 1.0, 1.0, 1.0, 1.0]),
        ["assists.json:assists[0].items.counter.gain[0]: level 1 is OFF: the gain must be 0, got 0.5"],
    ),
    "assists slip range upside down": ("assists", "fixed.slip_to", assist_at("fixed", slip_to=0.5), ["assists.json:assists[0].fixed.slip_to: 0.5 is not above slip_from (0.55)"]),
    "assists lowered target above the full one": (
        "assists", "fixed.rear_brake_target_low", assist_at("fixed", rear_brake_target_low=1.2), ["assists.json:assists[0].fixed.rear_brake_target_low: 1.2 is above brake_target (1.05)"],
    ),
    "assists bad id": ("assists", "id", assist(id="Default Set"), ["assists.json:assists[0].id: 'Default Set' is not an id (lowercase ASCII, digits, _)"]),
    "assists empty table": ("assists", None, edited(ASSISTS, lambda doc: doc["assists"].clear()), ["assists.json:assists: no entries"]),
    # 入れ子の項目の中の、知らない鍵（鍵の名の打ち間違い）。
    "cars unknown key in a group": ("cars", None, car_group("body", mass=960.0), ["cars.json:cars[0].body.mass: unknown key"]),
    "tracks unknown key in a point": (
        "tracks", None, edited(LOOP, lambda doc: doc["control_points"][3].update(radius_m=5.0)), ["tracks/test_loop.json:control_points[3].radius_m: unknown key"],
    ),
    "tracks unknown key in a side run": ("tracks", None, akane(lambda doc: doc["sides"][4].update(sand_m=2.0)), ["tracks/akane_short.json:sides[4].sand_m: unknown key"]),
    # 決めた文字列のほか。整数の鍵の、型と範囲。
    "tracks unknown layout": ("tracks", "layout", loop(layout="reverse"), ["tracks/test_loop.json:layout: 'reverse' is not one of ['forward']"]),
    "tracks unknown pole side": ("tracks", "grid.pole_side", loop_group("grid", pole_side="left"), ["tracks/test_loop.json:grid.pole_side: 'left' is not one of ['L', 'R']"]),
    "tracks unknown side of a run": ("tracks", "sides.side", akane(lambda doc: doc["sides"][27].update(side=1)), ["tracks/akane_short.json:sides[27].side: 1 is not one of ['L', 'R']"]),
    "tracks no grid slots": ("tracks", "grid.slots", loop_group("grid", slots=0), ["tracks/test_loop.json:grid.slots: 0 is outside 1..32"]),
    "tracks grid slots that are not an integer": ("tracks", "grid.slots", loop_group("grid", slots=1.0), ["tracks/test_loop.json:grid.slots: expected an integer, got float"]),
    "tracks shape digest beyond 32 bits": (
        "tracks", "ideal.shape_digest", loop_group("ideal", shape_digest=2 ** 32), ["tracks/test_loop.json:ideal.shape_digest: 4294967296 is outside 0..4294967295"],
    ),
    "tracks ideal offset that is not a number": (
        "tracks", "ideal.offsets_m", akane(lambda doc: doc["ideal"]["offsets_m"].__setitem__(449, None)), ["tracks/akane_short.json:ideal.offsets_m[449]: expected a number, got NoneType"],
    ),
    "tracks corner name too long": (
        "tracks", "corners.name", akane(lambda doc: doc["corners"][2].update(name="HAIRPIN 1")), ["tracks/akane_short.json:corners[2].name: 'HAIRPIN 1' is 9 characters (at most 8)"],
    ),
    "tracks a single checkpoint": (
        "tracks", "checkpoints_s_m", loop(checkpoints_s_m=[400.0]), ["tracks/test_loop.json:checkpoints_s_m: expected a list of 2..8 items, got 1"],
    ),
    # 並びの中の値。3番目の変速比が、数でない。
    "cars gear that is not a number": (
        "cars", "drivetrain.gears", car_group("drivetrain", gears=[3.136, 1.888, "1.33", 1.0, 0.86]),
        ["cars.json:cars[0].drivetrain.gears[2]: expected a number, got str"],
    ),
    # 整数の鍵（変速の長さ。tick）の、範囲と型。
    "cars shift of no length": ("cars", "drivetrain.shift_ticks", car_group("drivetrain", shift_ticks=0), ["cars.json:cars[0].drivetrain.shift_ticks: 0 is outside 1..60"]),
    "cars shift length that is not an integer": (
        "cars", "drivetrain.shift_ticks", car_group("drivetrain", shift_ticks=0.2), ["cars.json:cars[0].drivetrain.shift_ticks: expected an integer, got float"],
    ),
    # 項目をまたぐ検査（車の値の矛盾、コースの形の誤り）。問題の行は、ほかの問題と同じ形（ファイルと、鍵の道）。
    "cars top gear that is too long for the car": (
        "cars", "drivetrain.gears", car_group("drivetrain", gears=[3.136, 1.888, 1.33, 1.0, 0.7]),
        ["cars.json:cars[0].drivetrain.gears[4]: gear ratio 0.7 reaches the rpm limit at 1.175 of the drag-limited speed (must be 0.93..1.0)"],
    ),
    "cars shift up above the rpm limit": (
        "cars", "drivetrain.shift_up_rpm", car_group("drivetrain", shift_up_rpm=7300.0), ["cars.json:cars[0].drivetrain.shift_up_rpm: 7300.0 is not below the rpm limit (7200.0)"],
    ),
    "cars launch above the rpm limit": (
        "cars", "engine.launch_rpm", car_group("engine", launch_rpm=7300.0), ["cars.json:cars[0].engine.launch_rpm: 7300.0 is not below the rpm limit (7200.0)"],
    ),
    "cars turbo that spools up nowhere": (
        "cars", "engine.turbo.spool_high_rpm", edited(CARS, lambda doc: doc["cars"][2]["engine"]["turbo"].update(spool_high_rpm=2200.0)),
        ["cars.json:cars[2].engine.turbo.spool_high_rpm: 2200.0 is not above spool_low_rpm (2200.0)"],
    ),
    "cars gear ratios that do not fall": (
        "cars", "drivetrain.gears", car_group("drivetrain", gears=[3.136, 1.888, 1.888, 1.0, 0.86]),
        ["cars.json:cars[0].drivetrain.gears[2]: gear ratio 1.888 is not below the gear before it (1.888)"],
    ),
    "cars torque points that do not rise": (
        "cars", "engine.torque_curve.rpm", edited(CARS, lambda doc: doc["cars"][0]["engine"]["torque_curve"][3].update(rpm=4500.0)),
        ["cars.json:cars[0].engine.torque_curve[3].rpm: rpm 4500.0 is not above the point before it (4500.0)"],
    ),
    # セッティングの段階の値。段階の数、数でない値、標準の段階が元の値を変える（掛ける値、足す値、置き換える値）、当てた後の値が範囲の外。
    "cars setup with four levels": (
        "cars", "setup.wing.lift_area_k", car_setup_levels("wing", lift_area_k=[0.4, 0.7, 1.0, 1.6]), ["cars.json:cars[0].setup.wing.lift_area_k: expected a list of 5..5 items, got 4"],
    ),
    "cars setup with five steering levels": (
        "cars", "setup.steering.rate_k", car_setup_levels("steering", rate_k=[0.6, 0.8, 1.0, 1.2, 1.4]), ["cars.json:cars[0].setup.steering.rate_k: expected a list of 3..3 items, got 5"],
    ),
    "cars setup level that is not a number": (
        "cars", "setup.traction.lock", car_setup_levels("traction", lock=[0.1, 0.25, 0.4, None, 0.8]), ["cars.json:cars[0].setup.traction.lock[3]: expected a number, got NoneType"],
    ),
    "cars setup standard level that multiplies": (
        "cars", "setup.gear_ratio.final_gear_k", car_setup_levels("gear_ratio", final_gear_k=[1.12, 1.06, 1.01, 0.95, 0.91]),
        ["cars.json:cars[0].setup.gear_ratio.final_gear_k[2]: 1.01 at the standard level changes the car (must be 1)"],
    ),
    "cars setup standard level that adds": (
        "cars", "setup.brake_balance.front_share_add", car_setup_levels("brake_balance", front_share_add=[0.06, 0.03, 0.01, -0.03, -0.06]),
        ["cars.json:cars[0].setup.brake_balance.front_share_add[2]: 0.01 at the standard level changes the car (must be 0)"],
    ),
    "cars setup standard level that replaces": (
        "cars", "setup.suspension.load_transfer_s", car_setup_levels("suspension", load_transfer_s=[0.2, 0.17, 0.15, 0.11, 0.08]),
        ["cars.json:cars[0].setup.suspension.load_transfer_s[2]: 0.15 at the standard level changes the car (must be 0.14)"],
    ),
    "cars setup standard level of the steering": (
        "cars", "setup.steering.rate_k", car_setup_levels("steering", rate_k=[0.7, 1.1, 1.4]), ["cars.json:cars[0].setup.steering.rate_k[1]: 1.1 at the standard level changes the car (must be 1)"],
    ),
    "cars setup level that takes a value out of its range": (
        "cars", "setup.gear_ratio.efficiency_k", car_setup_levels("gear_ratio", efficiency_k=[1.2, 1.03, 1.0, 0.99, 0.98]),
        ["cars.json:cars[0].setup.gear_ratio.efficiency_k[0]: level 1 makes drivetrain.efficiency wrong: 1.08 is outside 0.1..1.0"],
    ),
    "cars setup level that adds a value out of its range": (
        "cars", "setup.wing.drag_area_add_m2", car_setup_levels("wing", drag_area_add_m2=[-0.7, -0.06, 0.0, 0.06, 0.12]),
        ["cars.json:cars[0].setup.wing.drag_area_add_m2[0]: level 1 makes aero.drag_area_m2 wrong: -0.07999999999999996 is outside 0.0..5.0"],
    ),
    "cars setup level that hands over more than the range": (
        "cars", "setup.traction.transfer_k", car_setup_levels("traction", transfer_k=[2.1, 0.88, 1.0, 0.95, 0.9]),
        ["cars.json:cars[0].setup.traction.transfer_k[0]: level 1 makes lsd.ramp wrong: 2.1 is outside 0.0..2.0"],
    ),
    "tracks loop that is not closed": (
        "tracks", "control_points", edited(LOOP, lambda doc: doc.update(control_points=doc["control_points"][:40])),
        ["tracks/test_loop.json:control_points: not closed: the gap from the last point back to the first is 192.9 m (the longest other gap is 12.5 m)"],
    ),
    "tracks first point repeated at the end": (
        "tracks", "control_points", edited(LOOP, lambda doc: doc["control_points"].append(dict(doc["control_points"][0]))),
        ["tracks/test_loop.json:control_points[72]: this point and the next are 0.000 m apart (at least 0.5; do not repeat the first point at the end)"],
    ),
    "tracks inner wall that folds over": (
        "tracks", "control_points", loop_group("sides_default", grass_m=34.0),
        ["tracks/test_loop.json:control_points: the inner wall (40.0 m from the centre line) folds over at s=679 m (radius 44.8 m)"],
    ),
    "tracks grid slot off the asphalt": (
        "tracks", "grid.lateral_m", loop_group("grid", lateral_m=5.5),
        ["tracks/test_loop.json:grid.lateral_m: slot 0, 5.5 m from the centre line, is not on the asphalt (half width 6.0 m, keep 1.0 m from the edge)"],
    ),
    "tracks line beyond the lap": ("tracks", "line.s_m", loop_group("line", s_m=800.0), ["tracks/test_loop.json:line.s_m: 800.0 is beyond the lap length 732.7 m"]),
    "tracks checkpoint too close to the line": (
        "tracks", "checkpoints_s_m", akane(lambda doc: doc.update(checkpoints_s_m=[10.0, 700.0, 1269.8])),
        ["tracks/akane_short.json:checkpoints_s_m[0]: checkpoint 0 comes 10.0 m after the line (must be more than 20.0 m and less than half a lap)"],
    ),
    "tracks side run beyond the lap": (
        "tracks", "sides.to_s_m", akane(lambda doc: doc["sides"][27].update(to_s_m=1801.0)), ["tracks/akane_short.json:sides[27].to_s_m: 1801.0 is beyond the lap length 1800.0 m"],
    ),
    "tracks corner used twice": ("tracks", "corners.name", akane(lambda doc: doc["corners"][8].update(name="T1")), ["tracks/akane_short.json:corners[8].name: 'T1' is already used"]),
    "tracks ideal line baked for another shape": (
        "tracks", "ideal.shape_digest", akane(lambda doc: doc["ideal"].update(shape_digest=1)),
        [f"tracks/akane_short.json:ideal.shape_digest: baked for another shape (1, this shape gives {real_akane()['ideal']['shape_digest']}): write this file again with the script that makes it (tools/claude/make_akane.py or make_test_loop.py, --write), which bakes the ideal line; sizes are changed in the script, not here"],
    ),
    "tracks ideal line off the asphalt": (
        "tracks", "ideal.offsets_m", akane(lambda doc: doc["ideal"]["offsets_m"].__setitem__(10, 9.0)),
        ["tracks/akane_short.json:ideal.offsets_m[10]: 9.0 is not on the asphalt (half width 6.0 m, keep 0.5 m from the edge)"],
    ),
    # 描画の値（段0 区切り10）。メッシュの寸法の、整数の鍵（数の鍵の、型と範囲は、下で、鍵の道から作る）。
    "tracks unknown key in the mesh": ("tracks", None, loop_group("mesh", lod_m=30.0), ["tracks/test_loop.json:mesh.lod_m: unknown key"]),
    "tracks mesh strips that are not an integer": (
        "tracks", "mesh.road_strips", loop_group("mesh", road_strips=4.0), ["tracks/test_loop.json:mesh.road_strips: expected an integer, got float"],
    ),
    # 遠い版の断面は、近い版の断面から選ぶ。間隔が、整数倍でない（1.5倍、0.5倍）。
    "tracks mesh far step that is not a multiple of the step": (
        "tracks", "mesh.far_step_m", loop_group("mesh", far_step_m=6.0),
        ["tracks/test_loop.json:mesh.far_step_m: 6.0 is not a whole multiple of step_m (4.0): the far version picks its cross-sections from the near one"],
    ),
    "tracks mesh far step shorter than the step": (
        "tracks", "mesh.far_step_m", loop_group("mesh", far_step_m=2.0),
        ["tracks/test_loop.json:mesh.far_step_m: 2.0 is not a whole multiple of step_m (4.0): the far version picks its cross-sections from the near one"],
    ),
    # 路面の印。横の位置は、ちょうど2つで、舗装の半分に対する割合（0〜1）。長さは、間隔より短い。白線の内側に収まる（舗装の、いちばん狭い所で見る）。
    "tracks mesh marks in one row": (
        "tracks", "mesh.mark_sides", loop_group("mesh", mark_sides=[0.17]), ["tracks/test_loop.json:mesh.mark_sides: expected a list of 2..2 items, got 1"],
    ),
    "tracks mesh marks beyond the asphalt": (
        "tracks", "mesh.mark_sides", loop_group("mesh", mark_sides=[0.17, 1.5]), ["tracks/test_loop.json:mesh.mark_sides[1]: 1.5 is outside 0.0..1.0"],
    ),
    "tracks mesh marks as long as the gap": (
        "tracks", "mesh.mark_m", loop_group("mesh", mark_m=8.0),
        ["tracks/test_loop.json:mesh.mark_m: 8.0 is not shorter than mark_gap_m (8.0): the marks would join into one line"],
    ),
    "tracks mesh marks over the white line": (
        "tracks", "mesh.mark_sides", akane(lambda doc: doc["mesh"].update(mark_sides=[0.17, 0.96])),
        ["tracks/akane_short.json:mesh.mark_sides[1]: a mark at 0.96 of the half width reaches 5.12 m from the centre line, over the white line (5.05 m)"],
    ),
    # 景観物の置き場所（項目をまたぐ検査。cp_core/scenery.py。決まりの1つずつは tests/test_scenery.py）。
    "tracks scenery inside the walls": (
        "tracks", "scenery", akane(lambda doc: doc["scenery"][7].update(lateral_m=9.0)),
        ["tracks/akane_short.json:scenery[7]: tree at s=1735.0 reaches 9.0 m from the centre line, which is inside the walls of the road at s=1734 m"],
    ),
    "tracks scenery beyond the lap": (
        "tracks", "scenery.s_m", akane(lambda doc: doc["scenery"][0].update(s_m=1801.0)), ["tracks/akane_short.json:scenery[0].s_m: 1801.0 is beyond the lap length 1800.0 m"],
    ),
    "tracks scenery gate off the centre": (
        "tracks", "scenery.lateral_m", akane(lambda doc: doc["scenery"][6].update(lateral_m=2.0)),
        ["tracks/akane_short.json:scenery[6].lateral_m: 2.0 must be 0: a gate spans the road (its pillars go outside both walls)"],
    ),
    "tracks scenery unknown key": (
        "tracks", None, akane(lambda doc: doc["scenery"][0].update(colour="red")), ["tracks/akane_short.json:scenery[0].colour: unknown key"],
    ),
    "tracks mesh with no strips": ("tracks", "mesh.road_strips", loop_group("mesh", road_strips=0), ["tracks/test_loop.json:mesh.road_strips: 0 is outside 1..16"]),
    # 車の形の、寸法の矛盾（項目をまたぐ検査。cp_core/car_shape.py。決まりの1つずつは tests/test_car_shape.py）。並びの中の値の件は、手で書く。
    "cars shape sill below the ground clearance": (
        "cars", "shape.sill_y_m", car_group("shape", ground_clearance_m=0.45), ["cars.json:cars[0].shape.sill_y_m: 0.4 is not above the ground clearance (0.45)"],
    ),
    "cars shape height is not the roof": (
        "cars", "shape.height_m", car_group("shape", height_m=1.3), ["cars.json:cars[0].shape.height_m: 1.3 is not the height of the highest section (1.24)"],
    ),
    "cars shape section ahead of the next one": (
        "cars", "shape.sections.x_m", car_section(3, x_m=-1.4),
        ["cars.json:cars[0].shape.sections[3].x_m: -1.4 is not ahead of the section behind it (-1.3)"],
    ),
    "cars shape nose off the length of the car": (
        "cars", "shape.sections.x_m", car_section(8, x_m=2.3), ["cars.json:cars[0].shape.sections[8].x_m: 2.3 is not at the nose (2.1)"],
    ),
    "cars shape belt below the sill": (
        "cars", "shape.sections.belt_y_m", car_section(8, belt_y_m=0.3), ["cars.json:cars[0].shape.sections[8].belt_y_m: 0.3 is not above the sill (0.4)"],
    ),
    "cars shape top below the belt": (
        "cars", "shape.sections.top_y_m", car_section(2, top_y_m=0.7), ["cars.json:cars[0].shape.sections[2].top_y_m: 0.7 is not above the belt line (0.76)"],
    ),
    "cars shape sill buries the wheels": (
        "cars", "shape.sections.sill_half_m", car_section(4, sill_half_m=0.86),
        ["cars.json:cars[0].shape.sections[4].sill_half_m: 0.86 buries the wheels (their outer faces are 0.820 m from the centre line)"],
    ),
    "cars shape belt buries the wheels": (
        "cars", "shape.sections.belt_half_m", car_section(2, belt_half_m=0.86),
        ["cars.json:cars[0].shape.sections[2].belt_half_m: 0.86 buries the wheels (their outer faces are 0.820 m from the centre line)"],
    ),
    "cars shape roof wider than the wheels": (
        "cars", "shape.sections.top_half_m", car_section(5, top_half_m=0.9),
        ["cars.json:cars[0].shape.sections[5].top_half_m: 0.9 buries the wheels (their outer faces are 0.820 m from the centre line)"],
    ),
    "cars shape with eight sections": (
        "cars", "shape.sections", edited(CARS, lambda doc: doc["cars"][0]["shape"]["sections"].pop()), ["cars.json:cars[0].shape.sections: expected a list of 9..9 items, got 8"],
    ),
    "cars shape paint is not a colour for a body": (
        "cars", "shape.paint", car_group("shape", paint="brake_lamp"),
        [f"cars.json:cars[0].shape.paint: 'brake_lamp' is not one of {list(car_shape.PAINTS)}"],
    ),
    "cars shape with a wing and too many triangles": (
        "cars", "shape", edited(CARS, lambda doc: doc["cars"][2]["shape"]["sections"][3].update(sill_half_m=0.83)),
        ["cars.json:cars[2].shape: 274 triangles (at most 270 for one car)"],
    ),
    # カメラ。
    "cameras unknown key": ("cameras", None, chase_camera(distance_m=6.2), ["cameras.json:cameras[0].distance_m: unknown key"]),
    "cameras bad id": ("cameras", "id", chase_camera(id="Chase Cam"), ["cameras.json:cameras[0].id: 'Chase Cam' is not an id (lowercase ASCII, digits, _)"]),
    "cameras empty table": ("cameras", None, edited(CAMERAS, lambda doc: doc["cameras"].clear()), ["cameras.json:cameras: no entries"]),
    "cameras near plane beyond one metre": ("cameras", "near_m", chase_camera(near_m=3.0), ["cameras.json:cameras[0].near_m: 3.0 is outside 0.01..1.0"]),
    "cameras field of view of a half turn": ("cameras", "fov_deg", chase_camera(fov_deg=180.0), ["cameras.json:cameras[0].fov_deg: 180.0 is outside 10.0..120.0"]),
    # バンパーの目は、車の前方1.6 m。注視点が、それより手前だと、後ろを向く。
    "cameras drift camera is full before it starts": (
        "cameras", "slip_to_m_s", chase_camera(slip_to_m_s=3.0), ["cameras.json:cameras[0].slip_to_m_s: 3.0 is not above slip_from_m_s (3.0)"],
    ),
    "cameras target behind the eye": (
        "cameras", "look_ahead_m", edited(CAMERAS, lambda doc: doc["cameras"][1].update(look_ahead_m=1.0)),
        ["cameras.json:cameras[1].look_ahead_m: 1.0 is not ahead of the eye, which is 1.6 m ahead of the car (back_m)"],
    ),
    # パレット。色は、ちょうど32個の、0〜16,777,215 の整数。
    "palettes unknown key": ("palettes", None, evening_palette(colours=[]), ["palettes.json:palettes[0].colours: unknown key"]),
    "palettes bad id": ("palettes", "id", evening_palette(id="Evening"), ["palettes.json:palettes[0].id: 'Evening' is not an id (lowercase ASCII, digits, _)"]),
    "palettes empty table": ("palettes", None, edited(PALETTES, lambda doc: doc["palettes"].clear()), ["palettes.json:palettes: no entries"]),
    "palettes 31 colours": (
        "palettes", "colors", evening_colors(lambda colors: colors.pop()), ["palettes.json:palettes[0].colors: expected a list of 32..32 items, got 31"],
    ),
    "palettes 33 colours": (
        "palettes", "colors", evening_colors(lambda colors: colors.append(0)), ["palettes.json:palettes[0].colors: expected a list of 32..32 items, got 33"],
    ),
    "palettes colour beyond 24 bits": (
        "palettes", "colors", evening_colors(lambda colors: colors.__setitem__(3, 0x1000000)),
        ["palettes.json:palettes[0].colors[3]: 16777216 is outside 0..16777215"],
    ),
    "palettes negative colour": (
        "palettes", "colors", evening_colors(lambda colors: colors.__setitem__(31, -1)), ["palettes.json:palettes[0].colors[31]: -1 is outside 0..16777215"],
    ),
    "palettes colour written as a hex text": (
        "palettes", "colors", evening_colors(lambda colors: colors.__setitem__(0, "16111D")), ["palettes.json:palettes[0].colors[0]: expected an integer, got str"],
    ),
    "palettes colour that is a float": (
        "palettes", "colors", evening_colors(lambda colors: colors.__setitem__(5, 15848639.0)), ["palettes.json:palettes[0].colors[5]: expected an integer, got float"],
    ),
    "palettes unshaded number beyond 31": (
        "palettes", "unshaded", evening_palette(unshaded=[15, 32]), ["palettes.json:palettes[0].unshaded[1]: 32 is outside 0..31"],
    ),
    # 背景の寸法の、整数の鍵。山並みは、ちょうど2本。
    "palettes backdrop with half a row": (
        "palettes", "backdrop.rows_px", backdrop(lambda doc: doc.update(rows_px=96.5)), ["palettes.json:palettes[0].backdrop.rows_px: expected an integer, got float"],
    ),
    "palettes ridge with half a wave": (
        "palettes", "backdrop.ridges.waves", backdrop(lambda doc: doc["ridges"][1].update(waves=7.5)),
        ["palettes.json:palettes[0].backdrop.ridges[1].waves: expected an integer, got float"],
    ),
    "palettes ridge below the horizon": (
        "palettes", "backdrop.ridges.low_px", backdrop(lambda doc: doc["ridges"][0].update(low_px=-1)),
        ["palettes.json:palettes[0].backdrop.ridges[0].low_px: -1 is outside 0..120"],
    ),
    "palettes ridge that is too tall": (
        "palettes", "backdrop.ridges.span_px", backdrop(lambda doc: doc["ridges"][0].update(span_px=121)),
        ["palettes.json:palettes[0].backdrop.ridges[0].span_px: 121 is outside 0..120"],
    ),
    "palettes three ridges": (
        "palettes", "backdrop.ridges", backdrop(lambda doc: doc["ridges"].append(doc["ridges"][0])),
        ["palettes.json:palettes[0].backdrop.ridges: expected a list of 2..2 items, got 3"],
    ),
    # 音。MML は、字と、指している音色の番号を見る（構文は、起動時に Pyxel が見る）。音色は、ちょうど8つ。
    "audio unknown key": ("audio", None, sound_entry(lambda entry: entry.update(bgm={})), ["audio.json:audio[0].bgm: unknown key"]),
    "audio bad id": ("audio", "id", sound_entry(lambda entry: entry.update(id="Default")), ["audio.json:audio[0].id: 'Default' is not an id (lowercase ASCII, digits, _)"]),
    "audio seven tones": (
        "audio", "tones", sound_entry(lambda entry: entry["tones"].pop()), ["audio.json:audio[0].tones: expected a list of 8..8 items, got 7"],
    ),
    "audio tone number beyond seven": (
        "audio", "tones.number", sound_entry(lambda entry: entry["tones"][7].update(number=8)), ["audio.json:audio[0].tones[7].number: 8 is outside 0..7"],
    ),
    "audio tone with no bits": (
        "audio", "tones.sample_bits", sound_entry(lambda entry: entry["tones"][3].update(sample_bits=0)), ["audio.json:audio[0].tones[3].sample_bits: 0 is outside 1..16"],
    ),
    "audio sample below zero": (
        "audio", "tones.wavetable", sound_entry(lambda entry: entry["tones"][4]["wavetable"].__setitem__(2, -1)),
        ["audio.json:audio[0].tones[4].wavetable[2]: -1 is outside 0..65535"],
    ),
    "audio mml in small letters": (
        "audio", "skid.mml", sound_entry(lambda entry: entry["skid"].update(mml="T600 @6 c")), ["audio.json:audio[0].skid.mml: characters that no MML command uses: ['c']"],
    ),
    "audio mml that is empty": ("audio", "kerb.mml", sound_entry(lambda entry: entry["kerb"].update(mml="")), ["audio.json:audio[0].kerb.mml: expected a non-empty text, got ''"]),
    "audio mml that is a number": (
        "audio", "rough.mml", sound_entry(lambda entry: entry["rough"].update(mml=600)), ["audio.json:audio[0].rough.mml: expected a non-empty text, got 600"],
    ),
    "audio mml that is too long": (
        "audio", "effects.shift.mml", sound_entry(lambda entry: entry["effects"]["shift"].update(mml="@1" + "C" * 399)),
        ["audio.json:audio[0].effects.shift.mml: the MML is 401 characters (at most 400)"],
    ),
    "audio mml with a tone that does not exist": (
        "audio", "engine.mml.na", sound_entry(lambda entry: entry["engine"]["mml"].update(na="T600 @8 C")),
        ["audio.json:audio[0].engine.mml.na: tone @8 is not in the table of tones"],
    ),
    "audio effect with no length": (
        "audio", "effects.contact.ticks", sound_entry(lambda entry: entry["effects"]["contact"].update(ticks=0)),
        ["audio.json:audio[0].effects.contact.ticks: 0 is outside 1..240"],
    ),
    "audio skid that stops above where it starts": (
        "audio", "skid.use_off", sound_entry(lambda entry: entry["skid"].update(use_off=1.2)), ["audio.json:audio[0].skid.use_off: 1.2 is not below use_on (1.06)"],
    ),
    "audio pitch that is not whole cents": (
        "audio", "skid.from_cents", sound_entry(lambda entry: entry["skid"].update(from_cents=-300.5)), ["audio.json:audio[0].skid.from_cents: expected an integer, got float"],
    ),
}

# --- 数、入れ子の項目、並びの鍵の、壊した場合を、鍵の道から作る ---
# 表ごとの、(実物のファイル, 問題の行の、項目までの頭, ファイルの中身から項目を取る関数)。どの並びにも、項目が1つ以上あるファイルを使う
# （コースは、アカネ・ショート。仮の周回路は、路肩の区間が空なので、並びの中の鍵を壊せない）。
HEADS = {
    "cars": (CARS, "cars.json:cars[0].", lambda doc: doc["cars"][0]),
    "tracks": (AKANE, "tracks/akane_short.json:", lambda doc: doc),
    "assists": (ASSISTS, "assists.json:assists[0].", lambda doc: doc["assists"][0]),
    "cameras": (CAMERAS, "cameras.json:cameras[0].", lambda doc: doc["cameras"][0]),
    "palettes": (PALETTES, "palettes.json:palettes[0].", lambda doc: doc["palettes"][0]),
    "audio": (AUDIO, "audio.json:audio[0].", lambda doc: doc["audio"][0]),
}
MISSING = object()  # 鍵を消す、の印


def rules_along(fields: dict, path: str) -> list:
    """鍵の道（engine.torque_curve.rpm）を、[(鍵, その鍵の規則)] にする。省ける項目は、中の規則にする。"""
    steps = []
    for key in path.split("."):
        rule = fields[key]
        if isinstance(rule, Opt):
            rule = rule.inner
        steps.append((key, rule))
        inner = rule.item if isinstance(rule, ListOf) else rule
        fields = inner.fields if isinstance(inner, Obj) else {}
    return steps


def set_at(entry: dict, steps: list, value) -> str:
    """項目の、鍵の道の所へ、値を置く（MISSING なら、鍵を消す）。並びの中は、頭の項目。返すのは、問題の行に出る場所（engine.torque_curve[0].rpm）。"""
    holder, where = entry, []
    for key, rule in steps[:-1]:
        holder = holder[key]
        where.append(key)
        if isinstance(rule, ListOf):
            holder = holder[0]
            where[-1] += "[0]"
    key = steps[-1][0]
    if value is MISSING:
        del holder[key]
    else:
        holder[key] = value
    return ".".join([*where, key])


def generated_cases() -> dict:
    """実物の表の定義の、鍵の道の全部について、壊した場合を作る。{名前: (表, 札, 壊したファイルの辞書, 並ぶはずの問題の行)}。

    どの鍵も、鍵を消す（missing）。数は、型の違い（文字列）と、範囲の外（上限＋1）。入れ子の項目は、型の違い（整数）。
    決めた文字列（列挙）は、知らない文字列。並びは、型の違い（文字列）と、長さ（空。長さの下限が0の並びには、作らない。空でよいので）。
    並ぶはずの行は、鍵の道と、決まった文から組み立てる（読み込み検査の出力からは、作らない）。
    """
    cases = {}
    for table, (name, head, entry_of) in HEADS.items():
        for path in key_paths(TABLES[table].fields):
            steps = rules_along(TABLES[table].fields, path)
            rule = steps[-1][1]
            changes = [("missing", MISSING, "missing")]
            if type(rule) is Num:
                too_big = rule.high + 1
                changes += [("wrong type", "x", "expected a number, got str"), ("out of range", too_big, f"{too_big} is outside {rule.low}..{rule.high}")]
            elif type(rule) is Obj:
                changes += [("wrong type", 5, "expected an object, got int")]
            elif type(rule) is Enum:
                changes += [("unknown choice", "x", f"'x' is not one of {list(rule.choices)}")]
            elif type(rule) is ListOf:
                changes += [("wrong type", "x", "expected a list, got str")]
                changes += [("empty", [], f"expected a list of {rule.min_len}..{rule.max_len} items, got 0")] if rule.min_len > 0 else []
            for label, value, message in changes:
                places = []
                sources = edited(name, lambda doc: places.append(set_at(entry_of(doc), steps, value)))  # noqa: B023 - その場で呼ばれる
                cases[f"{table} {path} {label}"] = (table, path, sources, [f"{head}{places[0]}: {message}"])
    return cases


GENERATED = generated_cases()
assert not set(GENERATED) & set(BROKEN)
BROKEN.update(GENERATED)


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_datadefs_broken_shipped_data_is_rejected_with_the_file_and_the_place(case):
    _, _, sources, want = BROKEN[case]
    assert problems_of(sources, tables=REMEMBERING_TABLES) == want


def test_datadefs_the_longest_name_and_the_first_data_version_pass():
    data = load_game_data(car(name="K" * 14, data_version=1))
    assert data.entry("cars", "kazane")["name"] == "K" * 14
    assert load_game_data(car(name="A b-1!", data_version=10 ** 12)).entry("cars", "kazane")["data_version"] == 10 ** 12


def test_datadefs_three_planted_problems_are_all_listed():
    # 最初の1件で止めず、全部を並べる。ファイルをまたいでも、同じ。
    sources = edited(CARS, lambda doc: doc["cars"][0].update(nmae="X", name="K" * 15))
    sources = edited(LOOP, lambda doc: doc.update(data_version=0), sources)
    assert problems_of(sources) == [
        "cars.json:cars[0].nmae: unknown key",
        f"cars.json:cars[0].name: '{'K' * 15}' is 15 characters (at most 14)",
        "tracks/test_loop.json:data_version: 0 is outside 1..",
    ]


def test_datadefs_error_text_has_the_count_and_every_line():
    with pytest.raises(DataError) as info:
        load_game_data(edited(CARS, lambda doc: doc["cars"][0].update(nmae="X", data_version=0)))
    assert isinstance(info.value, ValueError) and type(info.value.problems) is tuple
    assert str(info.value) == "2 data problem(s):\n  cars.json:cars[0].nmae: unknown key\n  cars.json:cars[0].data_version: 0 is outside 1.."


# --- JSONの読み。重複した鍵、NaN、Infinity、読めない文、読めなかったファイル ---
@pytest.mark.parametrize(
    "name, text, want",
    [
        (CARS, '{"cars": [{"id": "kazane", "name": "A", "name": "KAZANE", "data_version": 1}]}', "cars.json: duplicate key 'name'"),
        (CARS, '{"cars": [], "cars": [{"id": "kazane", "name": "KAZANE", "data_version": 1}]}', "cars.json: duplicate key 'cars'"),
        (LOOP, '{"id": "test_loop", "name": "TEST LOOP", "data_version": NaN}', "tracks/test_loop.json: NaN is not accepted (not a JSON number)"),
        (LOOP, '{"id": "test_loop", "name": "TEST LOOP", "data_version": Infinity}', "tracks/test_loop.json: Infinity is not accepted (not a JSON number)"),
        (LOOP, '{"id": "test_loop", "name": "TEST LOOP", "_note": -Infinity, "data_version": 1}', "tracks/test_loop.json: -Infinity is not accepted (not a JSON number)"),
    ],
)
def test_datadefs_duplicate_keys_and_nan_are_problems_of_the_file(name, text, want):
    # 標準の読み方は、重複した鍵を後勝ちで黙って通し、NaN も通す。注の中の NaN も、JSONの文としては受けない。
    assert problems_of(with_text(name, text)) == [want]


ENTRY = real_car()  # 実物の車の項目。読み込み検査を通る、項目の見本
# 2つ目の車。実物の項目から作る。知らない鍵、足りない鍵（表示名）、範囲の外（データの版）。
SECOND_CAR_BROKEN = json.dumps({**without(ENTRY, "name"), "id": "second", "nmae": "X", "data_version": 0})
SECOND_CAR_LINES = ["cars.json:cars[1].nmae: unknown key", "cars.json:cars[1].name: missing", "cars.json:cars[1].data_version: 0 is outside 1.."]


@pytest.mark.parametrize(
    "first, want",
    [
        pytest.param('{"id": "kazane", "name": "A", "name": "KAZANE", "data_version": 1}', "cars.json: duplicate key 'name'", id="duplicate_key"),
        pytest.param(
            '{"id": "kazane", "name": "KAZANE", "_trial": NaN, "data_version": 1}', "cars.json: NaN is not accepted (not a JSON number)",
            id="nan_in_a_note",
        ),
        pytest.param(
            '{"id": "kazane", "name": "KAZANE", "data_version": Infinity}', "cars.json: Infinity is not accepted (not a JSON number)",
            id="infinity",
        ),
    ],
)
def test_datadefs_file_with_a_duplicate_key_or_nan_is_handled_like_a_file_that_is_not_json(first, want):
    # 決め：重複した鍵か、NaN・無限大のあるファイルは、JSONが読めないファイルと同じ扱い。そのファイルの項目は、検査へ渡さない。
    # 1つ目の項目に重複した鍵（か NaN）、2つ目の項目に、ほかの問題。並ぶのは、JSONの文を読む所の行だけ。
    # 後勝ちの値で検査を続ける形にはしない（誤った値を検査して、原因と違う行が並ぶ）。
    text = f'{{"cars": [{first}, {SECOND_CAR_BROKEN}]}}'
    assert problems_of(with_text(CARS, text)) == [want]
    # 対：1つ目の項目が読める文なら、2つ目の項目の問題は、全部並ぶ（2つ目の項目の問題が、見本に実際にあること）。
    plain = f'{{"cars": [{json.dumps(ENTRY)}, {SECOND_CAR_BROKEN}]}}'
    assert problems_of(with_text(CARS, plain)) == SECOND_CAR_LINES
    # JSONでないファイルも、同じ形（そのファイルの行が1つだけ）。
    cut = problems_of(with_text(CARS, plain[:-1]))
    assert len(cut) == 1 and cut[0].startswith("cars.json: cannot read: not JSON")
    # ほかのファイルの問題は、一緒に並ぶ。
    both = edited(LOOP, lambda doc: doc.update(data_version=0), with_text(CARS, text))
    assert problems_of(both) == [want, "tracks/test_loop.json:data_version: 0 is outside 1.."]
    # 試験用データの側でも、同じ。
    assert problems_of(real_sources(), ("p", {CARS: text})) == [f"testpacks/p/{want}"]


def test_datadefs_references_to_a_file_that_handed_no_entry_are_listed_as_missing():
    # 参照される側の表のファイルが、項目を検査へ渡さなかった（重複した鍵、JSONでない）。その表への参照は、どれも
    # 「無い id への参照」として並ぶ。どちらの場合も、同じ形（重複した鍵のファイルを、読めないファイルと同じに扱う）。
    refs = ["cars.json:cars[0].sound: no sounds with id 'eng_na'"]
    sources = fake_sources()
    sources["sounds.json"] = '{"sounds": [{"id": "eng_na", "kind": "engine", "kind": "engine"}]}'
    assert problems_of(sources, tables=FAKE_TABLES) == ["sounds.json: duplicate key 'kind'", *refs]
    sources["sounds.json"] = '{"sounds": [{"id": "eng_na", "kind": "engine"}'
    got = problems_of(sources, tables=FAKE_TABLES)
    assert len(got) == 2 and got[0].startswith("sounds.json: cannot read: not JSON") and got[1:] == refs


@pytest.mark.parametrize(
    "text",
    [
        "", "{", '{"cars": [}', "{'cars': []}", '{"cars": [1,]}',
        # BOMつきの文。見えない字（U+FEFF）は、ソースに直に置かず、名前のエスケープで書く（書き直しや整形で消えると、"{}" になって、
        # 狙いと違う理由で落ちる）。
        pytest.param("\N{BYTE ORDER MARK}{}", id="bom"),
        pytest.param("[" * 100000 + "]" * 100000, id="nested_too_deep"),
    ],
)
def test_datadefs_text_that_is_not_json_is_a_problem_of_the_file(text):
    # JSONでない文と、入れ子が深すぎる文。どちらも、そのファイルの問題（ほかの例外にしない）。
    got = problems_of(with_text(CARS, text))
    assert len(got) == 1 and got[0].startswith("cars.json: cannot read: ")


@pytest.mark.parametrize("value", [None, b'{"cars": []}', 5, ["x"]])
def test_datadefs_file_that_could_not_be_read_is_a_problem_of_the_file(value):
    # 読めなかったファイルは、読む所（cp_app/data_files.py）が、値を None にして渡す。文字列でなければ、どれも問題。
    assert problems_of(with_text(CARS, value)) == ["cars.json: cannot read the file"]
    assert problems_of(with_text(LOOP, value)) == ["tracks/test_loop.json: cannot read the file"]


def test_datadefs_number_too_big_for_a_float_is_not_a_number():
    # 1e999 は、標準の読み方で無限大になる（NaN と違い、JSONの文を読む所では止まらない）。数の規則が受けない。
    tables = {"cars": TableDef(ONE_TABLE, {"id": Ident(), "mass": Num(500, 2500)})}
    assert problems_of({"cars.json": '{"cars": [{"id": "a", "mass": 1e999}]}'}, tables=tables) == ["cars.json:cars[0].mass: inf is not a finite number"]


# --- 知らないファイル、2つの形に当たらない名、無いファイル ---
@pytest.mark.parametrize(
    "name",
    [
        "notes.txt",  # .json でない
        "sounds.json",  # 表の定義に無い名
        "tracks.json",  # 1ファイル1項目の表を、1ファイル1表の形で置いた
        "cars/kazane.json",  # 1ファイル1表の表を、1ファイル1項目の形で置いた
        "tracks/deep/test_loop.json",  # 深い階
        "tracks/readme.md",
        "tracks/.json",
        "sounds/engine.json",  # 知らないディレクトリ
        "CARS.JSON",
    ],
)
def test_datadefs_file_that_no_table_reads_is_a_problem(name):
    # 拾わない名を、黙って無視しない。中身は読まない（JSONでなくても、読めなくても、問題は1つ）。
    for text in ("{}", "not json", None):
        assert problems_of(with_text(name, text)) == [f"{name}: unknown file (no table reads this name)"]


def test_datadefs_missing_table_files_are_problems():
    sources = real_sources()
    assert problems_of(without(sources, CARS)) == ["cars.json: missing file"]
    assert problems_of(without(sources, LOOP, AKANE)) == ["tracks/: no entry files"]
    assert load_game_data(without(sources, AKANE)).ids("tracks") == ("test_loop",)  # 1ファイル1項目の表は、1つでも残っていれば、読める
    assert problems_of(without(sources, ASSISTS)) == ["assists.json: missing file"]
    assert problems_of(without(sources, CAMERAS)) == ["cameras.json: missing file"]
    assert problems_of(without(sources, PALETTES)) == ["palettes.json: missing file"]
    assert problems_of(without(sources, AUDIO)) == ["audio.json: missing file"]
    rest = ["tracks/: no entry files", "assists.json: missing file", "cameras.json: missing file", "palettes.json: missing file", "audio.json: missing file"]
    assert problems_of({CARS: sources[CARS]}) == rest and problems_of({}) == ["cars.json: missing file", *rest]


# --- ファイルの頭の形の誤り。2つの形のそれぞれで ---
LOOP_ENTRY = real_loop()  # 実物のコースの項目。読み込み検査を通る、項目の見本
# コースの項目の、id のほかの鍵が、全部足りないときに並ぶ行（表の定義の順）。
LOOP_KEYS_MISSING = [
    f"tracks/test_loop.json:{key}: missing"
    for key in (
        "name", "data_version", "layout", "table", "surfaces", "wall", "line", "grid", "checkpoints_s_m", "sides_default", "sides", "corners",
        "mesh", "scenery", "ideal", "control_points",
    )
]


@pytest.mark.parametrize(
    "doc, want",
    [
        ([ENTRY], ['cars.json: the file must be {"cars": [...]}, got list']),
        ("cars", ['cars.json: the file must be {"cars": [...]}, got str']),
        (None, ['cars.json: the file must be {"cars": [...]}, got NoneType']),
        ({}, ['cars.json:cars: missing (the file must be {"cars": [...]})']),
        ({"car": [ENTRY]}, ["cars.json:car: unknown key at the top level (only 'cars' and notes)", 'cars.json:cars: missing (the file must be {"cars": [...]})']),
        ({"cars": [ENTRY], "extra": 1, "more": 2}, ["cars.json:extra: unknown key at the top level (only 'cars' and notes)", "cars.json:more: unknown key at the top level (only 'cars' and notes)"]),
        ({"cars": {"kazane": ENTRY}}, ["cars.json:cars: expected a list of entries, got dict"]),
        ({"cars": None}, ["cars.json:cars: expected a list of entries, got NoneType"]),
        ({"cars": [ENTRY, 5, "x", [ENTRY]]}, [
            "cars.json:cars[1]: expected an entry (an object), got int",
            "cars.json:cars[2]: expected an entry (an object), got str",
            "cars.json:cars[3]: expected an entry (an object), got list",
        ]),
        ({"cars": [without(ENTRY, "id")]}, ["cars.json:cars[0].id: missing"]),
        ({"cars": [{**ENTRY, "id": 7}]}, ["cars.json:cars[0].id: expected a string id, got int"]),
        ({"cars": [{**ENTRY, "id": None}]}, ["cars.json:cars[0].id: expected a string id, got NoneType"]),
        # id が無い項目も、ほかの鍵は照らす（全部を並べる）。
        ({"cars": [{**without(ENTRY, "id", "data_version"), "name": "", "nmae": 1}]}, ["cars.json:cars[0].id: missing", "cars.json:cars[0].nmae: unknown key", "cars.json:cars[0].name: expected a non-empty text, got ''", "cars.json:cars[0].data_version: missing"]),
        # 3つの鍵だけの項目（走りの値が無い）。足りない鍵が、全部並ぶ。
        ({"cars": [{"id": "kazane", "name": "KAZANE", "data_version": 1}]}, [f"cars.json:cars[0].{key}: missing" for key in list(TABLES["cars"].fields)[3:]]),
    ],
)
def test_datadefs_one_table_file_with_a_wrong_head_is_a_problem_of_the_file(doc, want):
    assert problems_of(with_text(CARS, json.dumps(doc))) == want


@pytest.mark.parametrize(
    "doc, want",
    [
        ([LOOP_ENTRY], ["tracks/test_loop.json: the file must be one entry (an object), got list"]),
        ("test_loop", ["tracks/test_loop.json: the file must be one entry (an object), got str"]),
        (3, ["tracks/test_loop.json: the file must be one entry (an object), got int"]),
        (without(LOOP_ENTRY, "id"), ["tracks/test_loop.json:id: missing"]),
        ({**LOOP_ENTRY, "id": ["test_loop"]}, ["tracks/test_loop.json:id: expected a string id, got list"]),
        ({}, ["tracks/test_loop.json:id: missing", *LOOP_KEYS_MISSING]),
        # 1ファイル1表の形（{"tracks": […]}）で置いた。
        ({"tracks": [LOOP_ENTRY]}, ["tracks/test_loop.json:id: missing", "tracks/test_loop.json:tracks: unknown key", *LOOP_KEYS_MISSING]),
    ],
)
def test_datadefs_one_entry_file_with_a_wrong_head_is_a_problem_of_the_file(doc, want):
    assert problems_of(with_text(LOOP, json.dumps(doc))) == want


def P(x: float, z: float) -> dict:  # noqa: N802 - 制御点1つ（平ら。幅12 m）。下の表を、短く書くための名
    return {"x_m": float(x), "z_m": float(z), "y_m": 0.0, "width_m": 12.0, "bank_deg": 0.0}


WEIRD = [None, True, False, 0, 1, -1, 1.5, "", "x", [], [None], [[]], {}, {"id": None}, {"id": []}, {"id": {}}, {"cars": 1}, {"_": 1}]


def test_datadefs_strange_values_anywhere_never_raise_anything_but_data_error():
    # 変な値を、ファイルの頭、表の値、項目、id、ほかの鍵に置く。DataError のほかの例外（KeyError、TypeError）にならない。
    around = sources_around(CARS)
    for value in WEIRD:
        for sources in (
            with_text(CARS, json.dumps(value)),
            with_text(CARS, json.dumps({"cars": value})),
            with_text(CARS, json.dumps({"cars": [value]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "id": value}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "name": value}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "extra": value}]})),
            with_text(LOOP, json.dumps(value)),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "id": value})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "data_version": value})),
            # 入れ子の項目、並び、並びの中の項目に置く。項目をまたぐ検査が読む鍵でも、同じ。
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "body": value}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "drivetrain": {**ENTRY["drivetrain"], "gears": value}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "drivetrain": {**ENTRY["drivetrain"], "gears": [value, value]}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "engine": {**ENTRY["engine"], "torque_curve": value}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "engine": {**ENTRY["engine"], "torque_curve": [value, value]}}]})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "control_points": value})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "control_points": [value] * 4})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "control_points": [{**P(0.0, 0.0), "x_m": value}] * 4})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "table": value})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "line": {"s_m": value}})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "grid": {**LOOP_ENTRY["grid"], "slots": value}})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "checkpoints_s_m": [value, value]})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "sides": value})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "sides": [value]})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "corners": [{**LOOP_ENTRY["corners"][0], "from_s_m": value}]})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "ideal": {**LOOP_ENTRY["ideal"], "shape_digest": value}})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "ideal": {**LOOP_ENTRY["ideal"], "offsets_m": [value] * 8}})),
            with_text(ASSISTS, json.dumps({"assists": [{**real_assist(), "items": value}]})),
            assist_at("items", steer_curve=value), assist_at("items", "counter", gain=value), assist_at("items", "counter", gain=[value] * 5),
            assist_at("presets", analog=value), assist_at("presets", "digital", counter=value), assist_at("fixed", slip_from=value),
            with_text(ASSISTS, json.dumps({"assists": [{**real_assist(), "reverse": {"stop_speed_m_s": value}}]})),
            # 描画の値。車の形と、メッシュの寸法（項目をまたぐ検査と、表を作る計算が読む鍵）、カメラ、パレット。
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "setup": value}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "setup": {**ENTRY["setup"], "traction": value}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "setup": {**ENTRY["setup"], "traction": {**ENTRY["setup"]["traction"], "lock": [value] * 5}}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "shape": value}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "shape": {**ENTRY["shape"], "sections": value}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "shape": {**ENTRY["shape"], "sections": [value] * 9}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "shape": {**ENTRY["shape"], "sections": [{**ENTRY["shape"]["sections"][0], "x_m": value}] * 9}}]})),
            with_text(CARS, json.dumps({"cars": [{**ENTRY, "shape": {**ENTRY["shape"], "paint": value}}]})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "mesh": value})),
            with_text(LOOP, json.dumps({**LOOP_ENTRY, "mesh": {**LOOP_ENTRY["mesh"], "road_strips": value}})),
            with_text(CAMERAS, json.dumps(value)),
            with_text(CAMERAS, json.dumps({"cameras": [value]})),
            with_text(CAMERAS, json.dumps({"cameras": [{**real_camera(), "fov_deg": value}]})),
            with_text(PALETTES, json.dumps({"palettes": value})),
            with_text(PALETTES, json.dumps({"palettes": [{**real_palette(), "colors": value}]})),
            with_text(PALETTES, json.dumps({"palettes": [{**real_palette(), "colors": [value] * 32}]})),
            with_text(PALETTES, json.dumps({"palettes": [{**real_palette(), "unshaded": [value]}]})),
        ):
            try:
                load_game_data(sources, tables=REMEMBERING_TABLES)
            except DataError as exc:
                assert exc.problems
            # 試験用データの側に置いても、同じ。
            try:
                load_game_data(around, ("p", sources), REMEMBERING_TABLES)
            except DataError as exc:
                heads = ("testpacks/p/", "cars.json", "tracks/", "assists.json", "cameras.json", "palettes.json")
                assert exc.problems and all(line.startswith(heads) for line in exc.problems)


# 鍵ごとの規則は通るが、形が退化したコース。項目をまたぐ検査が、表を作る計算で止まらずに、問題の行にする。
DEGENERATE_LOOPS = {
    "every point is the same point": [P(5, 5)] * 6,
    "two points": [P(0, 0), P(5, 5)],
    "three points": [P(0, 0), P(50, 0), P(0, 50)],
    "the same two points twice": [P(0, 0), P(50, 0), P(0, 0), P(50, 0)],
    "a line there and back": [P(0, 0), P(20, 0), P(40, 0), P(60, 0), P(40, 0), P(20, 0)],
    "four points on a line": [P(0, 0), P(10, 0), P(20, 0), P(30, 0)],
    "two tight pairs far apart": [P(0, 0), P(0.6, 0), P(100, 0), P(100.6, 0)],
    "a sliver": [P(0, 0), P(100, 0), P(100, 0.5), P(0, 0.5)],
    "a zigzag that does not close": [P(index * 5, index % 2 * 5) for index in range(20)],
    "points at the far corners": [P(-20000, -20000), P(20000, -20000), P(20000, 20000), P(-20000, 20000)],
    "a figure of eight": [P(60.0 * math.sin(2.0 * math.pi * index / 48), 30.0 * math.sin(4.0 * math.pi * index / 48)) for index in range(48)],
}


@pytest.mark.parametrize("case", sorted(DEGENERATE_LOOPS))
def test_datadefs_degenerate_loops_are_data_errors_and_never_anything_else(case):
    points = DEGENERATE_LOOPS[case]
    for sample, dense in ((2.0, 0.25), (8.0, 1.0), (0.5, 0.05)):
        got = problems_of(loop(control_points=points, table={"sample_step_m": sample, "dense_step_m": dense, "wall_slope_max": 0.2}))  # DataError のほかの例外は、ここで外へ出る
        assert_shape_problems(got, "tracks/test_loop.json:")
    # 試験用データの側に置いても、同じ。
    got = problems_of(real_sources(), ("p", {LOOP: json.dumps({**LOOP_ENTRY, "control_points": points})}))
    assert_shape_problems(got, "testpacks/p/tracks/test_loop.json:")


def assert_shape_problems(lines: list, head: str) -> None:
    """頭の行は、制御点の問題。表を作れた形（短い輪）では、輪の外になった、ラインや通過点やコーナーの行も続く。計算の例外と、理想ラインの行は、無い。"""
    assert lines[0].startswith(f"{head}control_points") and " cannot check the entry" not in "\n".join(lines), lines
    places = tuple(f"{head}{key}" for key in ("control_points", "line", "grid", "checkpoints_s_m", "corners"))
    assert all(line.startswith(places) for line in lines), lines


def test_datadefs_degenerate_car_values_are_data_errors_and_never_anything_else():
    # 鍵ごとの規則は通るが、車の値を作る計算が、0で割ることになる値（同じ回転数の点、同じ変速比）。
    flat = [{"rpm": 3000.0, "ratio": 1.0}] * 4
    for sources in (
        car_group("engine", torque_curve=flat),
        car_group("drivetrain", gears=[1.0] * 5),
        car_group("drivetrain", gears=[0.2, 10.0]),
        edited(CARS, lambda doc: (doc["cars"][0]["engine"].update(torque_curve=flat), doc["cars"][0]["drivetrain"].update(gears=[1.0, 1.0]))),
    ):
        got = problems_of(sources)
        assert got and all(line.startswith(("cars.json:cars[0].engine.torque_curve[", "cars.json:cars[0].drivetrain.gears[")) for line in got), got


# --- 規則の部品。1つずつ ---
@pytest.mark.parametrize(
    "rule, good, bad",
    [
        (Int(1, 5), [1, 3, 5], [0, 6, True, False, 1.0, "1", None, [1]]),
        (Int(0), [0, 10 ** 30], [-1, True, 0.0, "0"]),
        (Num(0.5, 2.5), [1, 2, 0.5, 2.5, 1.25], [0, 3, 0.49, True, "1.5", None, float("nan"), float("inf"), float("-inf"), 10 ** 400]),
        (Bool(), [True, False], [0, 1, "true", None]),
        (Enum("FF", "FR"), ["FF", "FR"], ["RR", "ff", "", 1, None, ["FF"]]),
        (Ident(), ["kazane", "a", "test_loop", "x_1", "9lives"], ["", "Kazane", "a b", "a-b", "a.b", "é", 5, None, ["a"]]),
        (Label(14), ["KAZANE", "A", "K" * 14, "A b-1!~"], ["", "K" * 15, "カザネ", "A\tB", "A\nB", "é", "\x7f", 5, None, ["A"]]),
        (Mml(), ["@4 C", "T600 Q100 @4 V127 @GLI1{*,*} O0 L24 C", "C" * 400, "[C#4&R.]8 >D- <E+"], ["", "C" * 401, "c", "H", "@4\nC", "ド", 5, None, ["@4 C"]]),
        (Ref("cars"), ["kazane", ""], [5, None, ["kazane"], True]),
        (ListOf(Int(0), 1, 3), [[1], [1, 2, 3], ["not checked here"]], [[], [1, 2, 3, 4], "abc", (1,), None, {"0": 1}]),
        (Obj({"a": Int(0)}), [{}, {"a": "not checked here"}], [[], "x", None, 5]),
    ],
)
def test_datadefs_rule_part_accepts_and_rejects(rule, good, bad):
    # 規則の部品は、値を受けて、問題の文（無ければ None）を返す。並びと入れ子の項目は、自分の階だけを見る（中は、読み込み検査が照らす）。
    for value in good:
        assert rule.check(value) is None, value
    for value in bad:
        message = rule.check(value)
        assert type(message) is str and message, value


# --- 作り物の表の定義。参照、並び、入れ子の項目、省ける項目、列挙、数、真偽 ---
FAKE_TABLES = {
    "sounds": TableDef(ONE_TABLE, {"id": Ident(), "kind": Enum("engine", "sfx"), "base_hz": Opt(Num(20, 2000))}),
    "cars": TableDef(ONE_TABLE, {
        "id": Ident(),
        "name": Label(14),
        "turbo": Bool(),
        "sound": Ref("sounds"),
        "gears": ListOf(Num(0.5, 5.0), 2, 4),
        "engine": Obj({"idle_rpm": Int(500, 2000), "curve": ListOf(Obj({"rpm": Int(0, 9000), "torque": Num(0, 500)}), 1, 4)}),
        "extras": Opt(ListOf(Ref("sounds"), 0, 3)),
    }),
    "tracks": TableDef(ONE_ENTRY, {"id": Ident(), "name": Label(14), "cars": ListOf(Ref("cars"), 1, 3)}),
}
FAKE_CAR = {
    "id": "kazane", "name": "KAZANE", "turbo": False, "sound": "eng_na", "gears": [3.2, 1.9, 1.0],
    "engine": {"idle_rpm": 900, "curve": [{"rpm": 1000, "torque": 120.5}, {"rpm": 6000, "torque": 160}]},
}
FAKE_SOUNDS = [{"id": "eng_na", "kind": "engine", "base_hz": 110}]
FAKE_TRACK = {"id": "test_loop", "name": "TEST LOOP", "cars": ["kazane"]}


def fake_sources(car=None, sounds=None, track=None, cars=None) -> dict:
    """作り物の表の定義に合う、定義データ。car は、車の項目に重ねる値。"""
    rows = [{**FAKE_CAR, **(car or {})}] if cars is None else cars
    return {
        "sounds.json": json.dumps({"sounds": FAKE_SOUNDS if sounds is None else sounds}),
        "cars.json": json.dumps({"cars": rows}),
        "tracks/test_loop.json": json.dumps({**FAKE_TRACK, **(track or {})}),
    }


def test_datadefs_fake_tables_load_and_keep_the_nested_values():
    data = load_game_data(fake_sources(), tables=FAKE_TABLES)
    assert data.warnings == () and data.counts() == {"sounds": 1, "cars": 1, "tracks": 1}
    assert data.entry("cars", "kazane") == FAKE_CAR
    assert data.entry("tracks", "test_loop") == FAKE_TRACK


@pytest.mark.parametrize(
    "car, want",
    [
        ({"turbo": 1}, ["cars.json:cars[0].turbo: expected true or false, got int"]),
        ({"sound": "eng_v8"}, ["cars.json:cars[0].sound: no sounds with id 'eng_v8'"]),  # 無い参照
        ({"sound": 5}, ["cars.json:cars[0].sound: expected an id of sounds, got int"]),
        ({"extras": ["eng_na", "nobody", "also_nobody"]}, [  # 並びの中の、無い参照。2つとも並ぶ
            "cars.json:cars[0].extras[1]: no sounds with id 'nobody'", "cars.json:cars[0].extras[2]: no sounds with id 'also_nobody'",
        ]),
        ({"extras": None}, ["cars.json:cars[0].extras: expected a list, got NoneType"]),  # 省ける項目でも、null は受けない
        ({"gears": [3.2]}, ["cars.json:cars[0].gears: expected a list of 2..4 items, got 1"]),  # 並びの長さ
        ({"gears": [3.2, 1.9, 1.4, 1.0, 0.8]}, ["cars.json:cars[0].gears: expected a list of 2..4 items, got 5"]),
        ({"gears": [3.2, "1.9", 9.0, True]}, [  # 並びの中は、最初の1件で止めない
            "cars.json:cars[0].gears[1]: expected a number, got str",
            "cars.json:cars[0].gears[2]: 9.0 is outside 0.5..5.0",
            "cars.json:cars[0].gears[3]: expected a number, got bool",
        ]),
        ({"gears": "3.2 1.9"}, ["cars.json:cars[0].gears: expected a list, got str"]),
        # 入れ子の中の誤り。鍵の道が付く。
        ({"engine": {"idle_rpm": 100, "curve": [{"rpm": 1000, "torque": 120.5}]}}, ["cars.json:cars[0].engine.idle_rpm: 100 is outside 500..2000"]),
        ({"engine": {"idle_rpm": 900, "curve": [{"rpm": 1000, "torque": 120.5}, {"rpm": -1, "torque": "x", "trq": 1}]}}, [
            "cars.json:cars[0].engine.curve[1].trq: unknown key",
            "cars.json:cars[0].engine.curve[1].rpm: -1 is outside 0..9000",
            "cars.json:cars[0].engine.curve[1].torque: expected a number, got str",
        ]),
        ({"engine": {"idle_rpm": 900}}, ["cars.json:cars[0].engine.curve: missing"]),
        ({"engine": {"idle_rpm": 900, "curve": [5]}}, ["cars.json:cars[0].engine.curve[0]: expected an object, got int"]),
        ({"engine": [900]}, ["cars.json:cars[0].engine: expected an object, got list"]),
    ],
)
def test_datadefs_fake_broken_values_are_rejected_with_the_key_path(car, want):
    assert problems_of(fake_sources(car), tables=FAKE_TABLES) == want


def test_datadefs_value_outside_the_enumeration_and_optional_keys():
    assert problems_of(fake_sources(sounds=[{"id": "eng_na", "kind": "bgm"}]), tables=FAKE_TABLES) == [
        "sounds.json:sounds[0].kind: 'bgm' is not one of ['engine', 'sfx']"
    ]
    # 省ける項目は、無くてもよい。あれば、規則で照らす。
    assert load_game_data(fake_sources(sounds=[{"id": "eng_na", "kind": "engine"}]), tables=FAKE_TABLES).entry("sounds", "eng_na") == {"id": "eng_na", "kind": "engine"}
    assert problems_of(fake_sources(sounds=[{"id": "eng_na", "kind": "engine", "base_hz": 5}]), tables=FAKE_TABLES) == [
        "sounds.json:sounds[0].base_hz: 5 is outside 20..2000"
    ]


def test_datadefs_references_are_checked_after_every_table_is_read():
    # 参照の先の表（sounds）が、参照する側の表（cars）より後ろに定義されていても、同じに読める（表を読む順に頼らない）。
    backwards = {name: FAKE_TABLES[name] for name in ("tracks", "cars", "sounds")}
    data = load_game_data(fake_sources(), tables=backwards)
    assert data.counts() == {"tracks": 1, "cars": 1, "sounds": 1} and data.warnings == ()
    # 1ファイル1項目の表からの、並びの中の参照。
    assert problems_of(fake_sources(track={"cars": ["kazane", "nobody"]}), tables=backwards) == ["tracks/test_loop.json:cars[1]: no cars with id 'nobody'"]


def test_datadefs_unreferenced_definition_is_a_warning_not_a_problem():
    # 参照される側の表（sounds と cars）で、どこからも参照されていない定義は、警告。読み込みは通る。
    sounds = [*FAKE_SOUNDS, {"id": "sfx_unused", "kind": "sfx"}, {"id": "sfx_other", "kind": "sfx"}]
    cars = [FAKE_CAR, {**FAKE_CAR, "id": "spare", "extras": ["sfx_other"]}]
    data = load_game_data(fake_sources(sounds=sounds, cars=cars), tables=FAKE_TABLES)
    assert data.warnings == ("sounds.sfx_unused: defined but never referenced", "cars.spare: defined but never referenced")
    assert data.counts() == {"sounds": 3, "cars": 2, "tracks": 1}
    # 参照されない側の表（tracks）の定義は、警告にならない。実物の表の定義には、参照が無いので、警告は出ない。
    assert load_game_data(fake_sources(), tables=FAKE_TABLES).warnings == ()


def test_datadefs_note_keys_pass_at_every_level_and_are_not_handed_out():
    car = {
        **FAKE_CAR, "_note": "placeholder", "_checked": {"by": "nobody", "_deep": [1, 2]},
        "engine": {
            "idle_rpm": 900, "_note": "idle",
            "curve": [{"rpm": 1000, "torque": 120.5, "_source": ["bench", {"_x": 1}]}, {"rpm": 6000, "torque": 160}],
        },
    }
    sources = {
        "sounds.json": json.dumps({"_notes": {"sounds": "仮の値：…"}, "_more": [1], "sounds": FAKE_SOUNDS}),
        "cars.json": json.dumps({"_notes": "text", "cars": [car]}),
        "tracks/test_loop.json": json.dumps({**FAKE_TRACK, "_notes": {"test_loop": "仮の値：…"}}),
    }
    data = load_game_data(sources, tables=FAKE_TABLES)

    def keys_of(value) -> list:
        if type(value) is dict:
            return [*value, *(key for item in value.values() for key in keys_of(item))]
        return [key for item in value for key in keys_of(item)] if type(value) is list else []

    for table in FAKE_TABLES:
        for ident in data.ids(table):
            assert not [key for key in keys_of(data.entry(table, ident)) if key.startswith("_")], (table, ident)
    assert data.entry("cars", "kazane") == FAKE_CAR and data.entry("tracks", "test_loop") == FAKE_TRACK


def test_datadefs_wrong_table_definitions_are_value_errors_not_data_errors():
    # 表の定義そのものの誤りは、データの問題ではない。
    for tables in (
        {"cars": TableDef("one_per_line", {"id": Ident()})},
        {"cars": TableDef(ONE_TABLE, {"name": Label(14)})},
        {"cars": TableDef(ONE_TABLE, {"id": Label(14)})},
        {"cars": TableDef(ONE_TABLE, {"id": Ident(), "sound": Ref("sounds")})},
        {"cars": TableDef(ONE_TABLE, {"id": Ident(), "engine": Obj({"sounds": ListOf(Ref("sounds"), 0, 2)})})},
    ):
        with pytest.raises(ValueError) as info:
            load_game_data({}, tables=tables)
        assert not isinstance(info.value, DataError)


# --- 読み込んだ定義 ---
def test_datadefs_ids_come_in_file_order_and_missing_names_are_key_errors():
    cars = [{**FAKE_CAR, "id": "zeta"}, {**FAKE_CAR, "id": "alpha"}, {**FAKE_CAR, "id": "kazane"}]
    data = load_game_data(fake_sources(cars=cars), tables=FAKE_TABLES)
    assert data.ids("cars") == ("zeta", "alpha", "kazane") and type(data.ids("cars")) is tuple  # 整列しない。ファイルの順
    for table, ident in (("cars", "nobody"), ("nothing", "kazane"), ("cars", None)):
        with pytest.raises(KeyError):
            data.entry(table, ident)
    with pytest.raises(KeyError):
        data.ids("nothing")


def test_datadefs_entry_is_a_fresh_copy_down_to_the_nested_lists():
    # 引いた値の、奥の並びと辞書を書き換えても、次に引いた値が変わらない（浅い複製では、奥が同じ物になる）。
    data = load_game_data(fake_sources(), tables=FAKE_TABLES)
    first = data.entry("cars", "kazane")
    first["name"] = "CHANGED"
    first["gears"].append(0.1)
    first["engine"]["idle_rpm"] = 0
    first["engine"]["curve"][0]["rpm"] = -5
    first["engine"]["curve"].clear()
    second = data.entry("cars", "kazane")
    assert second == FAKE_CAR
    third = data.entry("cars", "kazane")
    assert second is not third and second["gears"] is not third["gears"]
    assert second["engine"] is not third["engine"] and second["engine"]["curve"][0] is not third["engine"]["curve"][0]
    counts = data.counts()
    counts["cars"] = 99
    assert data.counts()["cars"] == 1


def test_datadefs_data_version_is_read_on_its_own_and_missing_names_are_none():
    # リプレイが、録ったときの版と照らす。もう無いコースも、例外にしないで None。版を持たない表の項目も None。
    cars = [{**ENTRY, "id": "alpha", "data_version": 7}, ENTRY]
    data = load_game_data({**real_sources(), CARS: json.dumps({"cars": cars})})
    assert (data.data_version("cars", "alpha"), data.data_version("cars", "kazane")) == (7, ENTRY["data_version"])
    assert all(data.data_version("tracks", name) == data.entry("tracks", name)["data_version"] >= 1 for name in data.ids("tracks"))
    for table, ident in (("cars", "nobody"), ("nothing", "kazane"), ("cars", None), ("assists", "default"), ("cameras", "chase")):
        assert data.data_version(table, ident) is None, (table, ident)


def test_datadefs_loading_does_not_change_the_sources():
    sources, pack_files = real_sources(), {CARS: json.dumps({"cars": [{**ENTRY, "name": "OTHER", "data_version": 2}]})}
    before, pack_before = dict(sources), dict(pack_files)
    assert load_game_data(sources, ("p", pack_files)).entry("cars", "kazane")["name"] == "OTHER"
    assert sources == before and pack_files == pack_before


# --- 問題の行の順 ---
def test_datadefs_problem_lines_come_in_the_same_order_every_time():
    # 辞書へ入れた順と、JSONの中の鍵の順を変えても、問題の行は、同じ順で並ぶ（集合を回した順に頼らない）。
    # ほかの鍵（走りの値、コースの形）は、実物の値のまま（問題にならない）。操作補正、カメラ、パレット、音のファイルも、実物のまま。
    car = {"zz": 1, "id": "kazane", "aa": 2, "data_version": 0, "name": "", "mm": 3, **without(ENTRY, "id", "name", "data_version")}
    loop_entry = {"data_version": "1", "zz": 1, "name": "カ", "aa": 2, "id": "test_loop", **without(LOOP_ENTRY, "id", "name", "data_version")}
    names = ["notes.txt", CARS, "zz.json", LOOP, "aa.json", ASSISTS, PALETTES, AUDIO, CAMERAS]
    texts = {
        CARS: {"cars": [car, dict(reversed(car.items()))]}, LOOP: loop_entry, "notes.txt": {}, "zz.json": {}, "aa.json": {},
        **{name: json.loads(real_sources()[name]) for name in (ASSISTS, CAMERAS, PALETTES, AUDIO)},
    }
    want = [
        "aa.json: unknown file (no table reads this name)",
        "notes.txt: unknown file (no table reads this name)",
        "zz.json: unknown file (no table reads this name)",
        "cars.json:cars[1].id: duplicate id 'kazane'",
        "cars.json:cars[0].aa: unknown key",
        "cars.json:cars[0].mm: unknown key",
        "cars.json:cars[0].zz: unknown key",
        "cars.json:cars[0].name: expected a non-empty text, got ''",
        "cars.json:cars[0].data_version: 0 is outside 1..",
        "tracks/test_loop.json:aa: unknown key",
        "tracks/test_loop.json:zz: unknown key",
        "tracks/test_loop.json:name: 'カ' has characters outside printable ASCII",
        "tracks/test_loop.json:data_version: expected an integer, got str",
        "cars.json:cars[1].aa: unknown key",
        "cars.json:cars[1].mm: unknown key",
        "cars.json:cars[1].zz: unknown key",
        "cars.json:cars[1].name: expected a non-empty text, got ''",
        "cars.json:cars[1].data_version: 0 is outside 1..",
    ]
    for order in (names, list(reversed(names)), sorted(names), names[2:] + names[:2]):
        sources = {name: json.dumps(texts[name]) for name in order}
        assert problems_of(sources) == want
    assert problems_of({name: json.dumps(texts[name], sort_keys=True) for name in names}) == want


# --- 試験用データの重ね方 ---
# 試験用データの車の表。実物の項目から作る（項目ごと差し替える重ね方なので、全部の鍵を持つ）。1台目は、同じ id で、表示名と
# データの版と質量を変える。2台目は、新しい id。
PACK_CARS = {"cars": [
    {**ENTRY, "name": "KAZANE RS TEST", "data_version": 3, "body": {**ENTRY["body"], "mass_kg": 1234.5}},
    {**ENTRY, "id": "wide_test_car", "name": "W" * 14},
]}


def test_datadefs_pack_replaces_the_same_id_and_appends_a_new_id():
    sources = real_sources()
    data = load_game_data(sources, ("extreme", {CARS: json.dumps(PACK_CARS)}))
    assert data.pack == "extreme" and data.warnings == ()
    assert data.ids("cars") == (*CAR_IDS, "wide_test_car")  # 同じ id は、元の位置で差し替え。新しい id は、末尾
    replaced = data.entry("cars", "kazane")
    assert replaced == PACK_CARS["cars"][0] and (replaced["name"], replaced["data_version"]) == ("KAZANE RS TEST", 3)
    assert replaced["body"]["mass_kg"] == 1234.5  # 項目ごと差し替える（入れ子の中の値も、試験用データの値）
    assert data.entry("cars", "wide_test_car")["name"] == "W" * 14
    assert data.counts() == {"cars": 5, "tracks": 2, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1}  # 重ねなかった表は、そのまま
    # 元のデータは変わらない。
    plain = load_game_data(sources)
    assert plain.pack is None and plain.ids("cars") == CAR_IDS and plain.entry("cars", "kazane")["name"] == "KAZANE"
    assert plain.entry("cars", "kazane")["body"]["mass_kg"] == 960.0


def test_datadefs_pack_entry_that_leaves_keys_out_is_not_merged_with_the_shipped_entry():
    # 重ね方は、項目ごとの差し替え。試験用データの項目が、鍵を持たなければ、足りない鍵の問題になる（出荷するデータの値で、埋めない）。
    partial = {"cars": [{"id": "kazane", "name": "KAZANE RS TEST", "data_version": 1}]}
    assert problems_of(real_sources(), ("p", {CARS: json.dumps(partial)})) == [
        f"testpacks/p/cars.json:cars[0].{key}: missing" for key in list(TABLES["cars"].fields)[3:]
    ]


def test_datadefs_pack_keeps_the_position_of_a_replaced_entry():
    cars = [{**FAKE_CAR, "id": "first"}, {**FAKE_CAR, "id": "kazane"}, {**FAKE_CAR, "id": "last"}]
    pack = {"cars.json": json.dumps({"cars": [{**FAKE_CAR, "id": "new_one"}, {**FAKE_CAR, "id": "kazane", "name": "REPLACED"}]})}
    data = load_game_data(fake_sources(cars=cars), ("p", pack), FAKE_TABLES)
    assert data.ids("cars") == ("first", "kazane", "last", "new_one")
    assert data.entry("cars", "kazane")["name"] == "REPLACED" and data.entry("cars", "first")["name"] == "KAZANE"


def test_datadefs_pack_of_one_entry_files_replaces_the_same_name_and_adds_a_new_name():
    replaced = {**LOOP_ENTRY, "name": "REPLACED LOOP", "data_version": 9, "wall": {"restitution": 0.5, "friction": 0.0}}
    pack = {
        LOOP: json.dumps(replaced),
        "tracks/wide_test_loop.json": json.dumps({**LOOP_ENTRY, "id": "wide_test_loop", "name": "M" * 14}),
        "tracks/another_loop.json": json.dumps({**LOOP_ENTRY, "id": "another_loop", "name": "ANOTHER"}),
    }
    data = load_game_data(real_sources(), ("extreme", pack))
    assert data.ids("tracks") == ("akane_short", "test_loop", "another_loop", "wide_test_loop")  # 元の順のあとに、新しい名（名を整列した順）
    assert data.entry("tracks", "test_loop") == replaced and data.entry("tracks", "test_loop")["wall"]["restitution"] == 0.5
    assert data.counts() == {"cars": 4, "tracks": 4, "assists": 1, "cameras": 2, "palettes": 1, "audio": 1}
    assert load_game_data(real_sources()).entry("tracks", "test_loop")["name"] == "TEST LOOP"


def test_datadefs_the_overlaid_result_goes_through_the_same_checks():
    # 重ねた結果を、同じ読み込み検査に通す。試験用データの中の問題は、頭に testpacks/<名>/ が付く。
    bad = {"cars": [{**ENTRY, "name": "K" * 15}, {**without(ENTRY, "name"), "id": "new_car", "nmae": "X", "data_version": True}]}
    assert problems_of(real_sources(), ("extreme", {CARS: json.dumps(bad)})) == [
        f"testpacks/extreme/cars.json:cars[0].name: '{'K' * 15}' is 15 characters (at most 14)",
        "testpacks/extreme/cars.json:cars[1].nmae: unknown key",
        "testpacks/extreme/cars.json:cars[1].name: missing",
        "testpacks/extreme/cars.json:cars[1].data_version: expected an integer, got bool",
    ]
    assert problems_of(real_sources(), ("extreme", {LOOP: json.dumps({**LOOP_ENTRY, "id": "other", "name": "X"})})) == [
        "testpacks/extreme/tracks/test_loop.json:id: 'other' does not match the file name 'test_loop'"
    ]
    # 項目をまたぐ検査も、重ねた結果に掛かる。足した項目（新しい id）と、差し替えた項目の、どちらにも。
    slow = {**ENTRY, "id": "new_car", "drivetrain": {**ENTRY["drivetrain"], "gears": [1.0, 2.0]}}
    open_loop = {**LOOP_ENTRY, "control_points": LOOP_ENTRY["control_points"][:40]}
    assert problems_of(real_sources(), ("extreme", {CARS: json.dumps({"cars": [slow]}), LOOP: json.dumps(open_loop)})) == [
        "testpacks/extreme/cars.json:cars[0].drivetrain.gears[1]: gear ratio 2.0 is not below the gear before it (1.0)",
        "testpacks/extreme/tracks/test_loop.json:control_points: not closed: the gap from the last point back to the first is 192.9 m (the longest other gap is 12.5 m)",
    ]
    # 参照も、重ねた結果で照らす。試験用データが足した定義への参照は通り、無い定義への参照は落ちる。
    more_sounds = {"sounds.json": json.dumps({"sounds": [{"id": "eng_turbo", "kind": "engine"}]})}
    turbo = {"cars.json": json.dumps({"cars": [{**FAKE_CAR, "sound": "eng_turbo", "extras": ["eng_na"]}]})}
    assert load_game_data(fake_sources(), ("p", {**more_sounds, **turbo}), FAKE_TABLES).entry("cars", "kazane")["sound"] == "eng_turbo"
    assert problems_of(fake_sources(), ("p", turbo), FAKE_TABLES) == ["testpacks/p/cars.json:cars[0].sound: no sounds with id 'eng_turbo'"]
    # 出荷するデータの、差し替えられた項目の問題は、重ねた結果には無い。差し替えられなかった項目の問題は、残る。
    broken = edited(CARS, lambda doc: doc["cars"][0].update(nmae="X"))
    assert load_game_data(broken, ("extreme", {CARS: json.dumps(PACK_CARS)})).ids("cars") == (*CAR_IDS, "wide_test_car")
    only_new = {CARS: json.dumps({"cars": [PACK_CARS["cars"][1]]})}
    assert problems_of(broken, ("extreme", only_new)) == ["cars.json:cars[0].nmae: unknown key"]


@pytest.mark.parametrize(
    "files, want",
    [
        # ファイルの頭の形が合わないファイルは、重ねない。問題は、そのファイルの1行だけ（突き合わせの途中で、別の例外にならない）。
        ({CARS: json.dumps([PACK_CARS["cars"][0]])}, ['testpacks/p/cars.json: the file must be {"cars": [...]}, got list']),
        ({CARS: json.dumps({"cars": {"kazane": {}}})}, ["testpacks/p/cars.json:cars: expected a list of entries, got dict"]),
        ({CARS: json.dumps({"cars": []})}, ["testpacks/p/cars.json:cars: no entries"]),
        ({CARS: json.dumps({"cars": [PACK_CARS["cars"][0], 5]})}, ["testpacks/p/cars.json:cars[1]: expected an entry (an object), got int"]),
        ({CARS: json.dumps({"cars": [{**without(ENTRY, "id"), "name": "X"}]})}, ["testpacks/p/cars.json:cars[0].id: missing"]),
        ({CARS: json.dumps({"cars": [{**ENTRY, "id": 5, "name": ""}]})}, [
            "testpacks/p/cars.json:cars[0].id: expected a string id, got int", "testpacks/p/cars.json:cars[0].name: expected a non-empty text, got ''",
        ]),
        ({LOOP: json.dumps(["test_loop"])}, ["testpacks/p/tracks/test_loop.json: the file must be one entry (an object), got list"]),
        ({LOOP: json.dumps({**without(LOOP_ENTRY, "id"), "name": "X"})}, ["testpacks/p/tracks/test_loop.json:id: missing"]),
        ({CARS: "{"}, None),
        ({CARS: None}, ["testpacks/p/cars.json: cannot read the file"]),
        ({CARS: '{"cars": [], "cars": []}'}, ["testpacks/p/cars.json: duplicate key 'cars'"]),
        # 同じファイルの中の、id の重複。
        ({CARS: json.dumps({"cars": [PACK_CARS["cars"][1], PACK_CARS["cars"][1]]})}, ["testpacks/p/cars.json:cars[1].id: duplicate id 'wide_test_car'"]),
        # 2つの形に当たらない名。「重ねたつもりで、重なっていない」まま通さない。
        ({"notes.txt": "x"}, ["testpacks/p/notes.txt: unknown file (no table reads this name)", "testpacks/p/: no table files (nothing would be overlaid)"]),
        ({"tracks.json": "{}", CARS: json.dumps(PACK_CARS)}, ["testpacks/p/tracks.json: unknown file (no table reads this name)"]),
        ({"cars/kazane.json": "{}", "tracks/deep/x.json": "{}", CARS: json.dumps(PACK_CARS)}, [
            "testpacks/p/cars/kazane.json: unknown file (no table reads this name)", "testpacks/p/tracks/deep/x.json: unknown file (no table reads this name)",
        ]),
        # 表のファイルが1つも無い。
        ({}, ["testpacks/p/: no table files (nothing would be overlaid)"]),
    ],
)
def test_datadefs_pack_file_with_a_wrong_shape_is_not_overlaid_and_is_a_problem(files, want):
    got = problems_of(real_sources(), ("p", files))
    if want is None:
        assert len(got) == 1 and got[0].startswith("testpacks/p/cars.json: cannot read: ")
    else:
        assert got == want


@pytest.mark.parametrize("name", ["", "Extreme", "extreme pack", "a-b", "a.b", "a/b", "..", "é", "a" * 44, None, 5, ["extreme"]])
def test_datadefs_bad_pack_name_is_a_value_error(name):
    with pytest.raises(ValueError) as info:
        load_game_data(real_sources(), (name, {CARS: json.dumps(PACK_CARS)}))
    assert not isinstance(info.value, DataError)
    with pytest.raises(ValueError):
        datadefs.check_pack_name(name)


# --- 保存の名前空間 ---
def test_datadefs_save_namespace_is_main_or_pack_and_the_name():
    assert load_game_data(real_sources()).save_namespace == "main"
    for name in ("extreme", "x_1", "9", "a" * 43):
        data = load_game_data(real_sources(), (name, {CARS: json.dumps(PACK_CARS)}))
        assert data.pack == name == datadefs.check_pack_name(name)
        assert data.save_namespace == f"pack_{name}"
        # 保存の口が、名前空間として受ける（48字まで。「.」を含まない）。
        assert storage.SaveStore(storage.MemoryBackend(), data.save_namespace).namespace == f"pack_{name}"
    assert datadefs.PACK_NAME_MAX == 43 and len(datadefs.PACK_NAMESPACE_PREFIX) + datadefs.PACK_NAME_MAX == storage.KEY_MAX
    assert datadefs.PACK_NAMESPACE_PREFIX == "pack_" and datadefs.PACKS_DIR == "testpacks"


def test_datadefs_pack_named_like_a_namespace_in_use_does_not_share_that_namespace():
    # 名が、ふつうの保存の名前空間（main）や、保存の往復の名前空間（selfcheck）と同じ試験用データを、実際に重ねる。
    # 保存の名前空間は、どちらとも重ならない（頭の pack_ が無いと、名 main の試験用データが、ふだんの保存に触れる）。
    in_use = {storage.DEFAULT_NAMESPACE, profile.SELFCHECK_NAMESPACE}
    assert in_use == {"main", "selfcheck"}
    for name in sorted(in_use):
        data = load_game_data(real_sources(), (name, {CARS: json.dumps(PACK_CARS)}))
        assert data.pack == name
        assert data.save_namespace not in in_use, name
        # 保存の口が受ける名前空間でも、重ならない。
        assert storage.SaveStore(storage.MemoryBackend(), data.save_namespace).namespace not in in_use, name


# --- 表を足す、項目を足すときの手順の見張り（鍵の道を集める key_paths は、BROKEN の前に置いてある） ---
def key_path_of(line: str, table: str, tables: dict) -> str:
    """問題の行の場所を、項目の中の鍵の道にする。並びの中の番号と、1ファイル1表の頭（表の名と、項目の番号）は落とす。

    「cars.json:cars[0].engine.curve[1].rpm: …」は engine.curve.rpm、「tracks/test_loop.json:name: …」は name。
    項目の中を指さない行（ファイルの問題、表の問題）は、空の文字列。
    """
    where = line.split(": ", 1)[0].partition(":")[2]
    if tables[table].layout == ONE_TABLE:
        head = re.match(rf"{re.escape(table)}\[\d+\](\.|$)", where)
        if head is None:
            return ""
        where = where[head.end():]
    return re.sub(r"\[\d+\]", "", where)


def broken_case_problems(tables: dict, broken: dict) -> list:
    """壊した場合の表（{名前: (表, 札, 壊したファイルの辞書, 並ぶはずの問題の行)}）を、表の定義と照らす。返すのは、足りない所と、札の食い違い。

    - 表ごとに、どの鍵でもない所を壊した件（札が None。知らない鍵か、空の表）が、1つ以上ある。
    - 表の、鍵の道の全部（key_paths。入れ子の奥まで）に、その鍵の道を札にした件が、1つ以上ある。
    - 札は、書いた人の申告のままにしない。並ぶはずの行は1つ以上あり、その場所（key_path_of）は、どれも、札と同じ鍵の道。
      札が None の件の行は、表のどの鍵の道も指さない。
    """
    problems = []
    for name, table in tables.items():
        paths = key_paths(table.fields)
        cases = {case: (tag, want) for case, (case_table, tag, _, want) in broken.items() if case_table == name}
        tags = {tag for tag, _ in cases.values()}
        if None not in tags:
            problems.append(f"{name}: 知らない鍵か、空の表の、壊した場合が無い")
        problems += [f"{name}: 壊した場合の無い鍵：{path}" for path in paths if path not in tags]
        for case in sorted(cases):
            tag, want = cases[case]
            places = [key_path_of(line, name, tables) for line in want]
            if not places:
                problems.append(f"{case}: 並ぶはずの行が無い")
            if tag is None:
                problems += [f"{case}: 札は None、行の場所は、鍵 {place}" for place in places if place in paths]
                continue
            if tag not in paths:
                problems.append(f"{case}: 札 {tag} は、表 {name} の鍵の道に無い")
            problems += [f"{case}: 札は {tag}、行の場所は {place or '項目の外'}" for place in places if place != tag]
    problems += [f"{case}: 表の定義に無い表：{value[0]}" for case, value in sorted(broken.items()) if value[0] not in tables]
    return problems


def test_datadefs_every_real_table_has_its_files_and_every_key_has_a_broken_case():
    sources = real_sources()
    for name, table in TABLES.items():
        if table.layout == ONE_TABLE:
            assert f"{name}.json" in sources, name
        else:
            assert [source for source in sources if source.startswith(f"{name}/")], name
    # 鍵は、入れ子の奥まで見る（鍵の道ごとに、壊した場合が要る）。札は、並ぶはずの行の場所と照らす。
    assert broken_case_problems(TABLES, BROKEN) == []
    assert {case_table for case_table, _, _, _ in BROKEN.values()} == set(TABLES)
    assert all(datadefs._classify(name, TABLES) is not None for name in sources)  # 実物の置き場に、知らないファイルが無い


def test_datadefs_generated_broken_cases_are_built_from_the_key_paths_and_fixed_texts():
    # 鍵の道から作った、壊した場合。並ぶはずの行を、いくつか、手で書いた行と照らす（作り方が、狙った場所と文になっていること）。
    assert GENERATED["cars body.mass_kg missing"][1:] == ("body.mass_kg", GENERATED["cars body.mass_kg missing"][2], ["cars.json:cars[0].body.mass_kg: missing"])
    assert GENERATED["cars body.mass_kg wrong type"][3] == ["cars.json:cars[0].body.mass_kg: expected a number, got str"]
    assert GENERATED["cars body.mass_kg out of range"][3] == ["cars.json:cars[0].body.mass_kg: 5001.0 is outside 100.0..5000.0"]
    assert GENERATED["cars engine.torque_curve.rpm out of range"][3] == ["cars.json:cars[0].engine.torque_curve[0].rpm: 20001.0 is outside 0.0..20000.0"]
    assert GENERATED["cars engine.torque_curve empty"][3] == ["cars.json:cars[0].engine.torque_curve: expected a list of 2..32 items, got 0"]
    assert GENERATED["cars drivetrain wrong type"][3] == ["cars.json:cars[0].drivetrain: expected an object, got int"]
    assert GENERATED["tracks control_points.x_m wrong type"][3] == ["tracks/akane_short.json:control_points[0].x_m: expected a number, got str"]
    assert GENERATED["tracks control_points wrong type"][3] == ["tracks/akane_short.json:control_points: expected a list, got str"]
    assert GENERATED["tracks line.s_m out of range"][3] == ["tracks/akane_short.json:line.s_m: 20001.0 is outside 0.0..20000.0"]
    assert GENERATED["tracks surfaces.gravel.roll_extra out of range"][3] == ["tracks/akane_short.json:surfaces.gravel.roll_extra: 2.0 is outside 0.0..1.0"]
    assert GENERATED["tracks sides.side unknown choice"][3] == ["tracks/akane_short.json:sides[0].side: 'x' is not one of ['L', 'R']"]
    assert GENERATED["tracks sides.kerb_m missing"][3] == ["tracks/akane_short.json:sides[0].kerb_m: missing"]
    assert GENERATED["tracks checkpoints_s_m empty"][3] == ["tracks/akane_short.json:checkpoints_s_m: expected a list of 2..8 items, got 0"]
    # 空でよい並びには、「空にする」場合を作らない（空でも、読み込み検査を通る。仮の周回路は、空のまま）。
    assert "tracks sides empty" not in GENERATED and "tracks sides wrong type" in GENERATED and real_loop()["sides"] == []
    assert GENERATED["assists items.steer_speed.digital_full_s missing"][3] == ["assists.json:assists[0].items.steer_speed.digital_full_s: missing"]
    assert GENERATED["assists items.counter.margin empty"][3] == ["assists.json:assists[0].items.counter.margin: expected a list of 5..5 items, got 0"]
    assert GENERATED["assists presets.digital.speed_lock missing"][3] == ["assists.json:assists[0].presets.digital.speed_lock: missing"]
    assert GENERATED["assists fixed.pedal_analog_s out of range"][3] == ["assists.json:assists[0].fixed.pedal_analog_s: 6.0 is outside 0.02..5.0"]
    assert GENERATED["assists reverse.pedal_press_min out of range"][3] == ["assists.json:assists[0].reverse.pedal_press_min: 2.0 is outside 0.001..1.0"]
    # 描画の値（車の形、メッシュの寸法、カメラ、パレット）。
    assert GENERATED["cars shape.sill_y_m out of range"][3] == ["cars.json:cars[0].shape.sill_y_m: 3.0 is outside 0.05..2.0"]
    assert GENERATED["cars shape.sections.x_m out of range"][3] == ["cars.json:cars[0].shape.sections[0].x_m: 6.0 is outside -5.0..5.0"]
    assert GENERATED["cars shape wrong type"][3] == ["cars.json:cars[0].shape: expected an object, got int"]
    assert GENERATED["tracks mesh.step_m out of range"][3] == ["tracks/akane_short.json:mesh.step_m: 21.0 is outside 1.0..20.0"]
    assert GENERATED["tracks mesh.road_strips missing"][3] == ["tracks/akane_short.json:mesh.road_strips: missing"]
    assert GENERATED["tracks mesh missing"][3] == ["tracks/akane_short.json:mesh: missing"]
    assert GENERATED["cameras fov_deg out of range"][3] == ["cameras.json:cameras[0].fov_deg: 121.0 is outside 10.0..120.0"]
    assert GENERATED["cameras far_m wrong type"][3] == ["cameras.json:cameras[0].far_m: expected a number, got str"]
    assert GENERATED["palettes colors empty"][3] == ["palettes.json:palettes[0].colors: expected a list of 32..32 items, got 0"]
    assert GENERATED["palettes unshaded empty"][3] == ["palettes.json:palettes[0].unshaded: expected a list of 1..32 items, got 0"]
    assert GENERATED["palettes colors wrong type"][3] == ["palettes.json:palettes[0].colors: expected a list, got str"]
    # 壊したファイルは、狙った1か所だけが、実物と違う。
    doc = json.loads(GENERATED["cars body.mass_kg wrong type"][2][CARS])["cars"][0]
    assert doc["body"]["mass_kg"] == "x" and {**doc, "body": {**doc["body"], "mass_kg": 960.0}} == real_car()
    assert "mass_kg" not in json.loads(GENERATED["cars body.mass_kg missing"][2][CARS])["cars"][0]["body"]
    # どの鍵にも、鍵を消した場合。数の鍵には、型の違いと、範囲の外の、2通り。入れ子の項目と並びには、型の違い。並びには、空（空でよい並びは、除く）。
    for table, definition in TABLES.items():
        for path in key_paths(definition.fields):
            rule = rules_along(definition.fields, path)[-1][1]
            want = {"missing"} | ({"wrong type", "out of range"} if type(rule) is Num else {"unknown choice"} if type(rule) is Enum else set())
            want |= {"wrong type"} if type(rule) in (Obj, ListOf) else set()
            want |= {"empty"} if type(rule) is ListOf and path not in ("sides", "scenery", "tones.wavetable") else set()
            assert {name.rsplit(f" {path} ", 1)[1] for name in GENERATED if name.startswith(f"{table} {path} ")} == want, (table, path)
    # 実物の表の定義の、数の鍵の数（足したら、ここも変える。鍵が、規則ごと消えていないこと）。
    numbers = [path for table in TABLES.values() for path in key_paths(table.fields) if type(rules_along(table.fields, path)[-1][1]) is Num]
    # 車の78（うち形の8と、断面の中の6、目標速度の限界の3、ターボの5。変速の長さは、整数）、操作補正の42（固定の値の39と、後退の条件の3）、カメラの8。パレットには無い（背景の寸法は整数で、波の始まりの角度は並び）。コースの56は、表の刻み2と壁の寄り方1、路面の種類12、壁2、ライン1、スタートの枠3、路肩の既定3と区間5、
    # コーナー2、メッシュ16（路面を割る数は、整数。遠い版と法面と地面の7を含む）、景観物3、理想ライン1、制御点5。
    # 区切り8で、車に1（上げ時の合図 shift_cue_k）、メッシュに3（路面の印の、間隔、長さ、幅。横の位置は、並び）を足した。
    # 区切り9で、音の20（音色の大きさ1、エンジン4、スキール6、走行音3、縁石2、効果音2、接触2。番号、長さ、輪の数、高さは、整数）を足した。
    # 区切り10で、車に1（駆動の許容の倍率 lsd.drive_use_k）、スワイプの舵で、操作補正の項目に1（指の動き。離した後の長さは、整数）を足した。
    # 段1の2回目の試走の後に、カメラに4（滑りに合わせて回す値 slip_…）を足した。
    # 続けて、コースに4（路面の種類ごとの、速いときの抵抗 roll_fast）と、車に3（惰行の上乗せ engine.coast_…）、操作補正に2（それを曲がり込みで消す線 fixed.coast_extra_…）を足した。
    assert len(numbers) == 80 + 59 + 42 + 8 + 20 + 1 + 4 + 4 + 3 + 2
    # 段階の値の並び（調整項目の17と、セッティングの14）は、並びとして壊す（中の値の件は、上の BROKEN に、手で書いてある）。
    lists = {table: [path for path in key_paths(TABLES[table].fields) if type(rules_along(TABLES[table].fields, path)[-1][1]) is ListOf] for table in ("assists", "cars")}
    assert len(lists["assists"]) == 17 and len([path for path in lists["cars"] if path.startswith("setup.")]) == 14
    assert GENERATED["cars setup.wing.lift_area_k empty"][3] == ["cars.json:cars[0].setup.wing.lift_area_k: expected a list of 5..5 items, got 0"]
    assert GENERATED["cars setup.traction missing"][3] == ["cars.json:cars[0].setup.traction: missing"]


# --- 項目をまたぐ検査の口（TableDef.check）。作り物の表の定義で、呼ばれる条件と、問題の行の形を見る ---
def checked_tables(check) -> dict:
    return {
        "cars": TableDef(ONE_TABLE, {"id": Ident(), "low": Num(0, 10), "high": Num(0, 10), "points": Opt(ListOf(Obj({"x": Num(0, 9)}), 0, 4))}, check),
        "tracks": TableDef(ONE_ENTRY, {"id": Ident(), "length": Num(0, 100)}, check),
    }


def checked_sources(cars, track=None) -> dict:
    return {"cars.json": json.dumps({"cars": cars}), "tracks/test_loop.json": json.dumps({"id": "test_loop", "length": 5} if track is None else track)}


def low_above_high(entry: dict) -> list:
    """作り物の検査。low が high より大きければ、問題（鍵の道は low）。並びの点は、x が昇順でなければ、その点の問題。"""
    problems = [(("low",), f"{entry['low']} is above high ({entry['high']})")] if "low" in entry and entry["low"] > entry["high"] else []
    points = entry.get("points", [])
    problems += [(("points", index, "x"), "x does not rise") for index in range(1, len(points)) if points[index]["x"] <= points[index - 1]["x"]]
    if entry.get("length") == 13:
        problems += [((), "an unlucky length"), (("length",), "13 is not accepted")]
    return problems


def test_datadefs_cross_check_lines_have_the_file_and_the_key_path_like_any_other_problem():
    tables = checked_tables(low_above_high)
    cars = [{"id": "a", "low": 1, "high": 2}, {"id": "b", "low": 5, "high": 2, "points": [{"x": 1}, {"x": 1}, {"x": 0}]}, {"id": "c", "low": 9, "high": 0}]
    assert load_game_data(checked_sources(cars[:1]), tables=tables).ids("cars") == ("a",)
    assert problems_of(checked_sources(cars, {"id": "test_loop", "length": 13}), tables=tables) == [
        "cars.json:cars[1].low: 5 is above high (2)",
        "cars.json:cars[1].points[1].x: x does not rise",
        "cars.json:cars[1].points[2].x: x does not rise",
        "cars.json:cars[2].low: 9 is above high (0)",
        "tracks/test_loop.json: an unlucky length",  # 鍵の道が空なら、項目そのものの問題
        "tracks/test_loop.json:length: 13 is not accepted",
    ]
    # 試験用データの中の項目も、同じ。頭に testpacks/<名>/ が付く。
    pack = {"cars.json": json.dumps({"cars": [{"id": "a", "low": 3, "high": 2}]})}
    assert problems_of(checked_sources(cars[:1]), ("p", pack), tables) == ["testpacks/p/cars.json:cars[0].low: 3 is above high (2)"]


def test_datadefs_cross_check_is_called_only_for_entries_that_pass_every_key_rule():
    seen = []

    def remember(entry: dict) -> list:
        seen.append(entry)
        return [(("low",), "checked")]

    tables = checked_tables(remember)
    cars = [
        {"id": "ok", "low": 1, "high": 2, "_note": "x", "points": [{"x": 1, "_why": "y"}]},
        {"id": "range", "low": 11, "high": 2},  # 範囲の外
        {"id": "unknown", "low": 1, "high": 2, "hgih": 3},  # 知らない鍵
        {"id": "missing", "low": 1},  # 足りない鍵
        {"id": "Bad Id", "low": 1, "high": 2},  # id の規則
        {"low": 1, "high": 2},  # id が無い
        {"id": "nested", "low": 1, "high": 2, "points": [{"x": 99}]},  # 並びの中の値
    ]
    got = problems_of(checked_sources(cars), tables=tables)
    assert [line for line in got if line.endswith(": checked")] == ["cars.json:cars[0].low: checked", "tracks/test_loop.json:low: checked"]
    assert len(got) == 2 + 6  # ほかの6つの項目は、鍵ごとの規則の問題が1件ずつ。検査の関数は、呼ばれない
    # 検査の関数へは、注の鍵を落とした、複製が渡る（書き換えても、読み込んだ定義に響かない）。
    assert seen == [{"id": "ok", "low": 1, "high": 2, "points": [{"x": 1}]}, {"id": "test_loop", "length": 5}]

    def scribble(entry: dict) -> list:
        entry["low"] = 99
        entry.setdefault("points", []).append({"x": 5})
        return []

    data = load_game_data(checked_sources(cars[:1]), tables=checked_tables(scribble))
    assert data.entry("cars", "ok") == {"id": "ok", "low": 1, "high": 2, "points": [{"x": 1}]}


@pytest.mark.parametrize(
    "error, text",
    [
        (ZeroDivisionError("float division by zero"), "ZeroDivisionError: float division by zero"),
        (ValueError("math domain error"), "ValueError: math domain error"),
        (IndexError("tuple index out of range"), "IndexError: tuple index out of range"),
        (OverflowError("cannot convert float infinity to integer"), "OverflowError: cannot convert float infinity to integer"),
        (KeyError("gears"), "KeyError: 'gears'"),
        (TypeError("unsupported operand"), "TypeError: unsupported operand"),
    ],
)
def test_datadefs_cross_check_that_raises_becomes_a_problem_line_of_the_entry(error, text):
    # 検査の関数が、計算の例外を出しても、DataError のほかの例外は、外へ出ない。その項目の問題の行になり、ほかの問題も並ぶ。
    def explode(entry: dict) -> list:
        if entry["id"] in ("b", "test_loop"):
            raise error
        return []

    tables = checked_tables(explode)
    cars = [{"id": "a", "low": 1, "high": 2}, {"id": "b", "low": 1, "high": 2}, {"id": "c", "low": 1, "high": 99}]
    assert problems_of(checked_sources(cars), tables=tables) == [
        f"cars.json:cars[1]: cannot check the entry ({text})",
        "cars.json:cars[2].high: 99 is outside 0..10",
        f"tracks/test_loop.json: cannot check the entry ({text})",
    ]


def test_datadefs_real_cross_checks_run_only_when_the_key_rules_pass_and_list_everything():
    # 実物の表の定義で。変速比の順と、足りない鍵を、同じ車に仕込む。並ぶのは、足りない鍵だけ（規則を通らない値で、検査を始めない）。
    both = edited(CARS, lambda doc: (doc["cars"][0]["drivetrain"].update(gears=[1.0, 2.0]), doc["cars"][0]["body"].pop("mass_kg")))
    assert problems_of(both) == ["cars.json:cars[0].body.mass_kg: missing"]
    # 車の矛盾2つ、車の形の矛盾2つ、コースの形の誤り2つ。6つとも並ぶ（車は、車の値の矛盾が先、形の寸法が後）。
    sources = edited(CARS, lambda doc: (
        doc["cars"][0]["drivetrain"].update(gears=[3.0, 3.5, 1.0]), doc["cars"][0]["engine"]["torque_curve"][1].update(rpm=900.0),
        doc["cars"][0]["shape"].update(height_m=0.5), doc["cars"][0]["shape"]["sections"][0].update(x_m=-3.0),
    ))
    sources = edited(LOOP, lambda doc: (doc["sides_default"].update(grass_m=34.0), doc["line"].update(s_m=900.0)), sources)
    assert problems_of(sources) == [
        "cars.json:cars[0].drivetrain.gears[1]: gear ratio 3.5 is not below the gear before it (3.0)",
        "cars.json:cars[0].engine.torque_curve[1].rpm: rpm 900.0 is not above the point before it (1000.0)",
        "cars.json:cars[0].shape.sections[0].x_m: -3.0 is not at the tail (-2.1)",
        "cars.json:cars[0].shape.height_m: 0.5 is not the height of the highest section (1.24)",
        "tracks/test_loop.json:control_points: the inner wall (40.0 m from the centre line) folds over at s=679 m (radius 44.8 m)",
        "tracks/test_loop.json:line.s_m: 900.0 is beyond the lap length 732.7 m",
    ]
    # 車の形の寸法の矛盾と、足りない鍵を、同じ車に仕込む。並ぶのは、足りない鍵だけ。
    both = edited(CARS, lambda doc: (doc["cars"][0]["shape"].update(height_m=0.5), doc["cars"][0]["shape"].pop("tire_width_m")))
    assert problems_of(both) == ["cars.json:cars[0].shape.tire_width_m: missing"]


# 見張りそのものの確かめ。実物の表の定義は、省ける項目を持たないので、作り物の表の定義（入れ子の項目、並びの中の項目、
# 省ける項目の中の項目。2つのファイルの形）で、見張りが、奥の鍵と、札の食い違いを拾うことを見る。
GUARD_TABLES = {
    "cars": TableDef(ONE_TABLE, {
        "id": Ident(),
        "engine": Obj({"idle_rpm": Int(500, 2000), "curve": ListOf(Obj({"rpm": Int(0, 9000)}), 1, 4)}),
        "tune": Opt(Obj({"boost": Num(0, 2)})),
    }),
    "tracks": TableDef(ONE_ENTRY, {"id": Ident(), "gates": Opt(ListOf(Obj({"x": Num(-100, 100)}), 1, 3))}),
}
GUARD_CAR = {"id": "kazane", "engine": {"idle_rpm": 900, "curve": [{"rpm": 1000}]}, "tune": {"boost": 1}}
GUARD_TRACK = {"id": "test_loop", "gates": [{"x": 0}, {"x": 5}]}


def guard_case(table: str, tag, car=None, track=None) -> tuple:
    """作り物の表の定義の、壊した場合1つ。並ぶはずの行は、実際に読み込み検査を通して作る（行の形を、手で書かない）。"""
    sources = {
        "cars.json": json.dumps({"cars": [{**GUARD_CAR, **(car or {})}]}),
        "tracks/test_loop.json": json.dumps({**GUARD_TRACK, **(track or {})}),
    }
    return table, tag, sources, problems_of(sources, tables=GUARD_TABLES)


def guard_cases() -> dict:
    """作り物の表の定義の、鍵の道の全部に1件ずつと、表ごとに、知らない鍵の件。"""
    engine = GUARD_CAR["engine"]
    return {
        "cars unknown key": guard_case("cars", None, car={"nmae": 1}),
        "cars id": guard_case("cars", "id", car={"id": "Bad Id"}),
        "cars engine": guard_case("cars", "engine", car={"engine": [900]}),
        "cars idle": guard_case("cars", "engine.idle_rpm", car={"engine": {**engine, "idle_rpm": 100}}),
        "cars curve": guard_case("cars", "engine.curve", car={"engine": {**engine, "curve": []}}),
        "cars rpm": guard_case("cars", "engine.curve.rpm", car={"engine": {**engine, "curve": [{"rpm": 1000}, {"rpm": -1}]}}),
        "cars tune": guard_case("cars", "tune", car={"tune": 5}),
        "cars boost": guard_case("cars", "tune.boost", car={"tune": {"boost": 9}}),
        "tracks unknown key": guard_case("tracks", None, track={"lenght_m": 1}),
        "tracks id": guard_case("tracks", "id", track={"id": "other"}),
        "tracks gates": guard_case("tracks", "gates", track={"gates": "x"}),
        "tracks gate x": guard_case("tracks", "gates.x", track={"gates": [{"x": 0}, {"x": 999}]}),
    }


def test_datadefs_broken_case_guard_collects_the_key_paths_down_to_the_nested_keys():
    assert key_paths(GUARD_TABLES["cars"].fields) == ["id", "engine", "engine.idle_rpm", "engine.curve", "engine.curve.rpm", "tune", "tune.boost"]
    assert key_paths(GUARD_TABLES["tracks"].fields) == ["id", "gates", "gates.x"]
    assert key_paths(FAKE_TABLES["cars"].fields) == [
        "id", "name", "turbo", "sound", "gears", "engine", "engine.idle_rpm", "engine.curve", "engine.curve.rpm", "engine.curve.torque", "extras",
    ]
    # 実物。入れ子の項目と、並びの中の項目の鍵まで、開く。
    assert key_paths(TABLES["tracks"].fields) == [
        "id", "name", "data_version", "layout", "table", "table.sample_step_m", "table.dense_step_m", "table.wall_slope_max",
        "surfaces", *(f"surfaces.{name}{key}" for name in ("asphalt", "kerb", "grass", "gravel") for key in ("", ".mu", ".roll_extra", ".roll_fast", ".bump")),
        "wall", "wall.restitution", "wall.friction", "line", "line.s_m",
        "grid", "grid.slots", "grid.first_gap_m", "grid.slot_gap_m", "grid.lateral_m", "grid.pole_side", "checkpoints_s_m",
        "sides_default", "sides_default.kerb_m", "sides_default.grass_m", "sides_default.gravel_m",
        "sides", "sides.side", "sides.from_s_m", "sides.to_s_m", "sides.kerb_m", "sides.grass_m", "sides.gravel_m",
        "corners", "corners.name", "corners.from_s_m", "corners.to_s_m",
        "mesh", "mesh.step_m", "mesh.road_strips", "mesh.line_m", "mesh.kerb_stripe_m", "mesh.start_line_m", "mesh.seam_gap_m", "mesh.seam_m",
        "mesh.mark_gap_m", "mesh.mark_m", "mesh.mark_width_m", "mesh.mark_sides", "mesh.wall_height_m", "mesh.wall_stripe_m", "mesh.chunk_m",
        "mesh.far_step_m", "mesh.far_turn_deg", "mesh.far_line_m", "mesh.near_m", "mesh.slope_ratio", "mesh.ground_drop_m", "mesh.ground_tile_m",
        "scenery", "scenery.kind", "scenery.s_m", "scenery.lateral_m", "scenery.size_m",
        "ideal", "ideal.margin_m", "ideal.shape_digest", "ideal.offsets_m",
        "control_points", "control_points.x_m", "control_points.z_m", "control_points.y_m", "control_points.width_m", "control_points.bank_deg",
    ]
    assert key_paths(TABLES["cameras"].fields) == [
        "id", "back_m", "height_m", "look_ahead_m", "look_height_m", "pitch_share", "fov_deg", "near_m", "far_m",
        "slip_max_deg", "slip_from_m_s", "slip_to_m_s", "slip_rate_deg_s",
    ]
    assert key_paths(TABLES["palettes"].fields) == [  # 並びの中が、数だけなら、鍵の道は、並びまで
        "id", "colors", "unshaded", "backdrop", "backdrop.rows_px",
        "backdrop.ridges", "backdrop.ridges.low_px", "backdrop.ridges.span_px", "backdrop.ridges.waves", "backdrop.ridges.phases_rad",
    ]
    assert key_paths(TABLES["assists"].fields) == [
        "id", "items",
        *(
            f"items.{item}{key}"
            for item, keys in (
                ("steer_curve", ("analog_k", "digital_start")), ("steer_speed", ("analog_full_s", "digital_full_s", "digital_return_s")),
                ("speed_lock", ("ka", "km")), ("counter", ("gain", "margin", "rate")), ("throttle_curve", ("k",)), ("brake_curve", ("k",)),
                ("pedal_speed", ("throttle_press_s", "throttle_release_s", "brake_press_s", "brake_release_s")), ("dead_zone", ("dead",)),
            )
            for key in ("", ".label", ".low", ".high", *(f".{name}" for name in keys))
        ),
        "presets", *(f"presets.{kind}{key}" for kind in ("analog", "digital") for key in ("", *(f".{item}" for item in controls.ITEMS))),
        "fixed",
        *(
            f"fixed.{key}"
            for key in (
                "limit_mu_min", "limit_min_speed_m_s", "steer_full", "digital_ramp", "steer_rate_max_rad_s",
                "counter_slide_from", "counter_slide_to", "counter_slip_min_rad", "counter_min_speed_m_s", "counter_hold_s", "counter_off",
                "pedal_dead", "pedal_full", "pedal_analog_s", "slip_from", "slip_to",
                "brake_target", "brake_target_turning", "rear_brake_target_low", "brake_recover_per_s", "brake_cap_min", "brake_hold", "brake_hold_from", "brake_hold_to",
                "drive_target", "drive_target_low_rear", "drive_target_low_front", "drive_recover_per_s", "drive_cap_min", "drive_side_from_m_s", "drive_side_to_m_s",
                "coast_throttle", "coast_from", "coast_to", "coast_min_speed_m_s", "coast_extra_from", "coast_extra_to", "slide_brake", "slide_from_rad", "slide_to_rad", "slide_min_speed_m_s",
            )
        ),
        "reverse", "reverse.stop_speed_m_s", "reverse.brake_hold_s", "reverse.pedal_press_min",
        "touch", "touch.full_px", "touch.release_ticks",
    ]
    car_paths = key_paths(TABLES["cars"].fields)
    # 車の形（shape）と、その11の鍵と、断面の中の6つ。目標速度の限界（pace）と、その3つ。ターボと、その5つ。荒れで下がる割合。上げ時の合図。駆動の許容の倍率。
    # セッティング（setup）と、6項目と、14の並び。惰行の上乗せの3つ。
    assert car_paths[:5] == ["id", "name", "data_version", "body", "body.mass_kg"] and len(car_paths) == 72 + 18 + 4 + 6 + 1 + 1 + 1 + 21 + 3
    assert [path for path in car_paths if path.startswith("setup")] == [
        "setup", "setup.gear_ratio", "setup.gear_ratio.final_gear_k", "setup.gear_ratio.efficiency_k",
        "setup.wing", "setup.wing.lift_area_k", "setup.wing.drag_area_add_m2", "setup.wing.front_share_add",
        "setup.suspension", "setup.suspension.load_transfer_s", "setup.suspension.peak_slip_k", "setup.suspension.mu_k", "setup.suspension.bump_loss",
        "setup.brake_balance", "setup.brake_balance.front_share_add", "setup.traction", "setup.traction.lock", "setup.traction.transfer_k", "setup.traction.drive_use_k",
        "setup.steering", "setup.steering.rate_k",
    ]
    assert [path for path in car_paths if path.startswith("engine.turbo")] == ["engine.turbo", *(f"engine.turbo.{key}" for key in ("base", "lag_up_s", "lag_down_s", "spool_low_rpm", "spool_high_rpm"))]
    assert "suspension.bump_loss" in car_paths and "drivetrain.shift_ticks" in car_paths
    assert [path for path in car_paths if path.startswith("pace")] == ["pace", "pace.lateral_g", "pace.brake_g", "pace.traction_g"]
    assert {"engine.torque_curve", "engine.torque_curve.rpm", "engine.torque_curve.ratio", "drivetrain.gears", "outputs.yaw_ref_min_speed_m_s"} <= set(car_paths)
    assert car_paths[-18:] == [
        "shape", "shape.height_m", "shape.ground_clearance_m", "shape.sill_y_m", "shape.tire_width_m", "shape.paint", "shape.wing",
        "shape.pitch_deg_per_g", "shape.roll_deg_per_g", "shape.pitch_max_deg", "shape.roll_max_deg",
        "shape.sections", *(f"shape.sections.{key}" for key in ("x_m", "sill_half_m", "belt_y_m", "belt_half_m", "top_y_m", "top_half_m")),
    ]
    # 問題の行の場所を、鍵の道にする。
    assert key_path_of("cars.json:cars[0].engine.curve[1].rpm: -1 is outside 0..9000", "cars", GUARD_TABLES) == "engine.curve.rpm"
    assert key_path_of("testpacks/p/cars.json:cars[12].id: duplicate id 'kazane'", "cars", GUARD_TABLES) == "id"
    assert key_path_of("tracks/test_loop.json:gates[1].x: 999 is outside -100..100", "tracks", GUARD_TABLES) == "gates.x"
    assert key_path_of("tracks/Test Loop.json:id: 'Test Loop' is not an id (lowercase ASCII, digits, _)", "tracks", GUARD_TABLES) == "id"
    for line in ("cars.json: duplicate key 'name'", "cars.json:cars: no entries", "cars.json:car: unknown key at the top level (only 'cars' and notes)"):
        assert key_path_of(line, "cars", GUARD_TABLES) == "", line


def test_datadefs_broken_case_guard_wants_a_case_for_every_key_path():
    full = guard_cases()
    # 並ぶはずの行は、1件ずつ、狙った鍵の道を指している（見本が、空振りでないこと）。
    assert full["cars rpm"][3] == ["cars.json:cars[0].engine.curve[1].rpm: -1 is outside 0..9000"]
    assert full["tracks gate x"][3] == ["tracks/test_loop.json:gates[1].x: 999 is outside -100..100"]
    assert all(len(want) == 1 for _, _, _, want in full.values())
    assert broken_case_problems(GUARD_TABLES, full) == []
    # 件を1つ抜くと、その鍵の道が挙がる。入れ子の中の鍵も、並びの中の項目の鍵も、省ける項目の中の鍵も、同じ
    # （頭の階の鍵 engine の件が残っていても、engine.idle_rpm の件が無ければ、通さない）。
    for case, (table, tag, _, _) in full.items():
        rest = {name: value for name, value in full.items() if name != case}
        missing = f"{table}: 知らない鍵か、空の表の、壊した場合が無い" if tag is None else f"{table}: 壊した場合の無い鍵：{tag}"
        assert broken_case_problems(GUARD_TABLES, rest) == [missing], case
    # 壊した場合の表が、表の定義に無い表を指す。
    stray = {**full, "sounds unknown key": ("sounds", None, {}, ["sounds.json:sounds[0].nmae: unknown key"])}
    assert broken_case_problems(GUARD_TABLES, stray) == ["sounds unknown key: 表の定義に無い表：sounds"]


def test_datadefs_broken_case_guard_checks_the_tag_against_the_place_of_the_lines():
    full = guard_cases()
    unknown_key, idle = full["cars unknown key"][3], full["cars idle"][3]

    def with_case(tag, want, name="cars idle") -> list:
        return broken_case_problems(GUARD_TABLES, {**full, name: ("cars", tag, {}, want)})

    # 札の申告が、行の場所と違う。知らない鍵を壊した件に、鍵の札を付けても、通らない。
    assert with_case("engine.idle_rpm", unknown_key) == ["cars idle: 札は engine.idle_rpm、行の場所は nmae"]
    # 頭の階の鍵の札で、入れ子の中の鍵の件を兼ねられない（逆も）。
    assert with_case("engine", idle, "cars engine") == ["cars engine: 札は engine、行の場所は engine.idle_rpm"]
    assert with_case("engine.idle_rpm", full["cars engine"][3]) == ["cars idle: 札は engine.idle_rpm、行の場所は engine"]
    # 行が2つあれば、どちらも、札の鍵の道を指す。
    assert with_case("engine.idle_rpm", [*idle, *unknown_key]) == ["cars idle: 札は engine.idle_rpm、行の場所は nmae"]
    # 項目の中を指さない行（ファイルの問題）。
    assert with_case("engine.idle_rpm", ["cars.json: duplicate key 'idle_rpm'"]) == ["cars idle: 札は engine.idle_rpm、行の場所は 項目の外"]
    # 並ぶはずの行が無い件は、札を確かめられない。
    assert with_case("engine.idle_rpm", []) == ["cars idle: 並ぶはずの行が無い"]
    # 札が None の件の行が、表の鍵を指している（鍵を壊した件を、知らない鍵の件として数えない）。
    assert with_case(None, idle, "cars unknown key") == ["cars unknown key: 札は None、行の場所は、鍵 engine.idle_rpm"]
    # 表に無い鍵の札。
    assert with_case("mass", ["cars.json:cars[0].mass: unknown key"], "cars mass") == ["cars mass: 札 mass は、表 cars の鍵の道に無い"]
    # レビューの見本：mass を壊していないのに、札だけ mass。
    assert with_case("mass", unknown_key, "cars mass") == ["cars mass: 札 mass は、表 cars の鍵の道に無い", "cars mass: 札は mass、行の場所は nmae"]
