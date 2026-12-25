---
paths:
  - "clipping_point/data/tracks/**"
  - "clipping_point/cp_core/track.py"
  - "clipping_point/cp_core/scenery.py"
  - "tools/claude/make_akane.py"
  - "tools/claude/make_test_loop.py"
  - "tools/claude/ideal_bake.py"
  - "tools/claude/track_file.py"
  - "tools/claude/track_map.py"
  - "tests/test_track.py"
  - "tests/test_scenery.py"
---

# コースの定義データ（項目の形、形の検査、理想ライン、作る補助）

コースの表、照会、壁は `.claude/rules/track.md`、メッシュは `track-mesh.md`。定義データの共通の決まりは `data.md`。

## 約束

- コースは2本。アカネ・ショート（`akane_short`）と、仮の周回路（`test_loop`。テストと指紋の土台として残す。平らで、幅と路肩は一定）。アプリの既定は `akane_short`、道具の既定は `test_loop`。
- コースのファイルは、手で書き換えない。`make_akane.py` と `make_test_loop.py` の寸法を変えて、`--write` で書く（試験用データの `wide_test_loop.json` も、一緒に書く）。2本で同じ値（表の刻み、路面の種類、壁、メッシュ）は `track_file.py` に持つ。`-0.0` を書かない。
- 項目の鍵は、どれも必須（`Opt` を使わない）。鍵の順も、表の定義と同じ。空でよい並びは、路肩の区間 `sides` と、景観物 `scenery` だけ。
- 制御点は、頭の点を、末尾に繰り返さない。幅とバンクと高さは、制御点が持つ。
- 路肩の区間 `sides` は、並びの順に塗り、同じ側で重なったら後の指定が勝つ。3つの帯の幅を、いつも全部書く（前の指定の縁石を残したければ、区間を割る）。`from_s_m` が `to_s_m` より大きい区間は、表の頭（s = 0）をまたぐ。
- グラベルの、止まりかけの抵抗（`roll_extra`）は、0.10 より大きくしない。車を止める強さは、速いときの抵抗（`roll_fast`。時速90 km以上での値）で合わせる。芝の `roll_fast` を0.2にすると、2輪が落ちただけで加速が鈍り、運転役が事故を起こした（いまは0.12）。グラベルを、バンクの低い側（壁の側が3%を超えて低い所）に置かない（形の検査が見る）。どちらも、壁へ向いて止まった後輪駆動の車が、キーの踏みっぱなしでは、抜け出せなくなる（詰み）。
- 理想ライン `ideal` は、`ideal_bake.py` が計算して焼いた横のずれ。出荷するコードは、読むだけ。平面の形（制御点の x、z、幅、路肩、表の刻み）を変えたら、焼き直す。形の要約値（`shape_digest`）が違えば、読み込み検査で止まる。高さとバンクは、要約値に入らない。
- 景観物 `scenery`（`{kind, s_m, lateral_m, size_m}`）は、壁の外に置く。`size_m` は、看板が板の高さ、ゲートが路面から梁の下まで、木が高さ。看板の横のずれは、板の内側の端（幅は高さの1.6倍）が壁の外に出る値。木を、看板のすぐ手前に置かない（板を隠す）。仮の周回路には置かない（指紋とテストの土台）。
- 置き場所の検査（`scenery_problems`。`cp_core/scenery.py`）は、形の検査が0件のときだけ、`datadefs.py` の `track_problems()` が続けて呼ぶ。置く点（看板は板の両端も、ゲートは柱2本）が、どの区間の壁の内にも無いこと（向かいの道も。`Track.road_at()`）、s が全長の内、ゲートの横のずれが0。
- 形の検査（`shape_problems`）は、`track.py` に置き、`datadefs.py` が読み込む。`track.py` からは `datadefs` を読み込まない。
- 形の検査の順：(1) 退化した形（点が足りない、間隔が0.5 m未満、閉じていない、短すぎる、長すぎる、1周で閉じない）。あれば、そこで止まる。(2) 最小半径、内側の折り返し、自己交差（中心線と壁）、勾配、壁の寄り方（上限の内で、縁石より内へ来ない）。(3) スタートライン、スタートの枠、通過点、路肩の区間、グラベルの低い側、コーナー、メッシュの寸法（遠い版の断面の間隔が、近い版の整数倍。路面の印が、間隔より短く、いちばん狭い舗装でも、白線の内側）。(4) 理想ライン（要約値、点の間隔、舗装の内）。ほかの問題が1件も無いときだけ。

## 値を読む口

- コースの項目の鍵と範囲：`cp_core/datadefs.py` の `TRACK_FIELDS`
- 形の検査の線：`track.py` の頭の `MIN_RADIUS_M`、`FOLD_MARGIN`、`MAX_GRADE`、`GRID_…`、`GATE_…`、`IDEAL_…` など
- 部品の並び（コーナーの半径、角度、幅、バンク、グラベル）：`make_akane.py` の `PARTS`。景観物の表：同じファイルの `SIGNS`、`TREES`。理想ラインの余裕：`ideal_bake.py` の `MARGIN_M`

## Xを足したらYも

- 項目に鍵を足したら、`TRACK_FIELDS`、`Track`、`track_file.py` の `track_entry()`（と `_notes` の「仮の値：」）に足し、2つの補助を `--write` で回す。壊した場合は、`tests/test_datadefs.py` が鍵の道から作る（`akane_short` の項目を使う）。
- 理想ラインに効く鍵なら、`shape_digest()` にも足す（壁の寄り方の上限は、効かないので入れていない）。
- 形の検査を足したら、`tests/test_track.py`、`tests/test_datadefs.py` の `BROKEN`、`tools/selftest_break.py` の `check_data_track_` で始まる件に足す。
- 仮の周回路の寸法を変えたら、`tests/test_track.py` の頭の寸法も直し、指紋の写しを取り直す（単独のコミット）。
- 補助の寸法を変えたら、`_notes` の寸法も直す。

## テストと道具

- テスト `tests/test_track.py`：形の検査の1つずつ。コースのファイルの全部が、補助が作る文と同じ。アカネ・ショートの制御点、路肩（壁は、寄り方の上限を掛ける前）、理想ラインが、設計時の試作（`spikes/track/`）と同じ。
- テスト `tests/test_scenery.py`：置き場所の検査の1つずつ、実物の置き場所（コーナーの手前の距離、曲がる側と逆）、足元、看板の見え方。
- 作業の補助 `python3 tools/claude/make_akane.py`、`make_test_loop.py`（`--write` で書く、`--check` で照らす。どちらも約1秒）。selftest-break が `--check` を回す。
- 俯瞰図 `python3 tools/claude/track_map.py <コースの id> [--around S]`（`out/track/` のPNG）：コースの形、路肩、通過点、コーナーを変えたら、描いて、目で見る。帯の重なり、壁の欠け、理想ラインの飛びは、形の検査では分からない。

## 落とし穴

- 鍵ごとの規則を通っても、形によっては、表を作る計算が止まる（0で割る）。読み込み検査が、その項目の問題の行に直す。
- 制御点か路肩を動かす壊し方は、ほかに問題が無くても、「焼き直す」の1件になる。形の要約値に入らない値（`line` の `s_m`、高さ）を動かせば、出ない。
