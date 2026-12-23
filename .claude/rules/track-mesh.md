---
paths:
  - "clipping_point/cp_core/track.py"
  - "clipping_point/cp_core/scenery.py"
  - "tests/test_track.py"
  - "tests/test_scenery.py"
  - "tools/claude/track_file.py"
---

# コースのメッシュ（cp_core/track.py の、メッシュ用の数値。断面、帯、法面、近い版と遠い版、遠い地面の高さ）と、景観物の形（cp_core/scenery.py）

コースの表、照会、壁の押し戻しは `.claude/rules/track.md`。描く側（見え隠れ、版の選び方、座標の変換）は `render.md`、三角形の線は `scene-judge.md`。

## 約束

- メッシュ用の数値（`Track.mesh_chunks()`）は、表から作る。Pyxelに触れない。約 `step_m` ごとの断面（`MeshRow`）で分け、断面の間を、約 `chunk_m` ごとの塊（`MeshChunk`。中心と半径は、平面）にまとめる。最後の断面は、頭の断面へつなぐ。
- 頂点は、ロジックの座標。面の向きは、(b−a)×(c−a) が外向き（地面の帯と法面は上、壁はコースの側）。z の反転は、ここでは、しない。
- 高さは、断面の点が、照会の高さ（`height_at`）と同じ値。車が走る面と、見える面を、食い違わせない。壁の上の端は、下の端＋`wall_height_m`。
- 幅の向きの並びは、重ねない：路面（`road_strips` に割る）を真ん中に、左右とも、内から、白線（舗装の、外側 `line_m`）、縁石、芝、グラベル、壁、法面。帯の境は、照会の路面の種類の境と同じ（`_band_ends()`）。つぶれた三角形を出さない。
- 縁石は `kerb_stripe_m`、壁は `wall_stripe_m` ごとに、2色を交互に。色は、断面の番号でなく、断面の間の真ん中の距離で決める。部品は1色なので、色ごとに分ける。
- 路面を横切る帯は、スタート線と、継ぎ目（`seam_gap_m` ごと。ラインから半分ずらす。白線は隠さない）。高さは、照会の高さでなく、下の路面のメッシュの面から浮かせる（`_bars_part()`。照会の高さからだと、バンクが急に変わるT4の入口で、片側が沈む）。
- 縞と継ぎ目は、直線での速度の手がかり。組の長さは、時速200 kmで実描画1回に進む距離の4倍以上（短いと、逆に流れて見える）。
- 遠い地面の板の高さは、塊より先に、断面だけから決める（`mesh_ground_y()`。どの断面の、舗装と路肩と壁の下端よりも `ground_drop_m` 低い）。バンクの低い側を忘れると、T9の右が沈む。板を作るのは `render.py`。
- 法面は、壁の下端から、外側へ、高さ1に横 `slope_ratio` で、板の少し下（`MESH_SLOPE_SINK_M`）まで。色は遠い地面と同じで、陰影は付けたまま（切ると、盛り土の形が見えず、地面が地平線の上へ盛り上がって見える。絵で比べた）。
- 塊は、版を2つ持つ（`parts` と `far_parts`）。遠い版の断面は、近い版の断面の一部：コースの頭から数えて `far_step_m` ごとと、塊の両端。向きが `far_turn_deg` を超えて変わる間だけ、全部。塊の頭から数えない（塊の半分で、版が替わる瞬間に、壁の縞がずれる）。
- 遠い版は、路面を横に割らず、白線の幅が `far_line_m`、縁石は赤1色、継ぎ目は無し。スタート線は、2つの版で、同じ部品。
- 塊の両端の外形（舗装の端、縁石の端、芝の端、壁の下と上、法面の下）は、2つの版と、隣の塊で、同じ点。路肩の点は、断面ごとに1度だけ作り（`_outline()`）、どの版も、それを使う。

景観物（看板、スタートのゲート、木。`scenery.place()`）：

- 形は、ロジックの座標。描くだけで、車は当たらない。足元は、その場所の法面か地面の高さ（`Track.outside_height()`）。置き場所と検査は `track-data.md`。
- 看板は、走ってくる車の側だけに表がある。板の下端は、壁の上端より0.4 m上（低いと、後方追従の目からは、壁に隠れる）。支柱は2本。
- 数字は、点の表（`SIGN_DOTS`）を絵にして、板に貼る。絵を貼る部品は `MeshPart.picture` と `spots`（頂点ごとの、絵の中の位置）。`mesh.board()` の頂点0は、ロジックの座標では、見る人の右下（模型の座標では左下）。取り違えると、数字が鏡写しになる。
- 三角形は、全部で130以下（いまは96）。

## 値を読む口

- 部品の名と色の役割の名：`MESH_PARTS`、`MESH_ROLES`。寸法は、コースの項目の `mesh`（`Track.mesh_step` など）。近い版へ替える距離は `Track.mesh_near`（使うのは描く側）
- 三角形の数：`MeshChunk.triangle_count`（近い版）、`far_triangle_count`
- 壁の外の高さ（法面か、遠い地面。景観物の足元）：`Track.outside_height()`。自分の道の法面だけを見る（ヘアピンの前後の、2本の道の間では、向かいの法面に埋まる）

## Xを足したらYも

- 部品を足したら、`MESH_PARTS`、`MESH_ROLES`、2つの版（`_ribbon_parts()`）、`tests/test_track.py`、三角形の線（`scene-judge.md`）。
- 路肩の帯を足したら、`_outline()` と `_ribbon_parts()`。塊の円は、いちばん外の点（いまは、法面の下端）から決める。
- `mesh` に鍵を足したら、`track_file.py` の `MESH` と注、`TRACK_FIELDS`、`Track` に足し、補助を `--write` で回す（`track-data.md`）。`selftest_break.py` の `LOOP_MESH` も直す。

## テストと道具

- テスト `tests/test_track.py` の `test_track_mesh_` で始まるもの。
- テスト `tests/test_scenery.py`：景観物の形、足元、看板が後方追従の目から壁の上に見えること、数字の左右と、点の大きさ。貼る絵と、見え隠れは `tests/test_render.py`。
- 道具 selftest-break の `test_track_mesh_`、`check_data_track_mesh_`、`test_scenery_`、`check_data_track_scenery_` で始まる件。

## 落とし穴

- 法面は、曲がりの内側で、中心へ届くと裏返る。1:1.5では届かない（T4で、残り約0.4 m）。傾きをゆるくするか、内側の壁を遠ざけたら、`test_track_mesh_slopes_run_from_the_walls_outwards_down_to_the_ground` を見る。
- 仮の周回路は平らなので、高さと傾きの誤りは、アカネ・ショートのテストでしか出ない。
- 看板の数字の点は、50 m手前の車の目（約55〜60 m先）から、約1.3〜1.7画素。`size_m` を下げるか、点の表を細かくすると、読めなくなる。大きさか置き場所を変えたら、近づく続き絵を描いて、目で見る。
- 断面の間は、弦で結ぶ。ヘアピンの外側では、照会の壁と、描いた壁が、約0.25 m 違う。
