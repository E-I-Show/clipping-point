---
paths:
  - "clipping_point/cp_app/render.py"
  - "tools/scene_reference.py"
  - "tests/test_render.py"
  - "tests/test_scene_reference.py"
---

# 3Dの絵の判定（判定用の柱と印、判定用の実描画、道具の下限）

3Dの場面、カメラ、車の姿勢、座標の変換は `.claude/rules/render.md`。

## 約束

- 判定用の柱と印（片面の板。陰影を切る。表は、車の後ろ向き）と、判定用の実描画（`Scene.judge()`）は、検証の口があるときだけ。ふつうの起動では、作らない。
- 柱は、ロジックの座標で、車の下の路面の高さから、まっすぐ立てる（カメラと同じ高さに上がるので、画面の中の位置は、カメラが車の真後ろにいる間、どこでも同じ）。印は、模型の座標で、車の根の下に置く（路面の傾きに、車と一緒に傾く）。
- 判定は、結果を書く直前に、いまの画面の状態で裏画面を描き直してから。値は、描いた値の写しでなく、`Flow.shown()` から、あらためて引く（走行でも、リプレイで終わっても、同じ）。後で、柱と印を隠し、コースと車を戻す（例外でも）。合否と文は `tools/scene_reference.py` の1か所。
- その前に、アプリ（`app.py` の `scene_report()`）が、残っていた裏画面を確かめる。周期の中の実描画が覚えた値（`Picture`。更新の数、映すもの、2Dの描画命令）で、もう1度描き、1画素も違わず（`stale` が0）、その値が、上限より古くない（`stale_ticks`）こと。これが `back_live`。上限は、道具 run の速い経路が2（`FAST_STALE_TICKS`）、実時間で回る経路が `scene_stale_max_ticks`。
- 見せている車は、`car_paint`（車の画素の中で、その車の `paint` の色が、いちばん多く、下限以上。バンパーは、4色とも0）と、`scene_ids`（場面が見せる車とコースの id が、世界のもの（結果の `start`）と同じ。リプレイで終わるはずの回は、結果の `replay` のものと。どちらで見るかは、道具が渡す）で見る。期待する色は、道具が、定義データを自分で読む。
- 判定の4枚も、ふだんの実描画と同じ描く口、同じ視点とカメラの位置と向き、同じ車の姿勢と見た目（`car-look.md`）、同じ版（近い版と遠い版の決め方は、状態を持たない）で描く。車の画素には、影も入る。3枚目は、その視点でふだん描くもの（バンパーは、2枚目と同じ）。
- 期待は、視点ごとに違う（`scene_reference.py` の `VIEW_WANTS` の1か所）。バンパーは、車の画素がちょうど0、模型の右の印の画素も0。引くのは、道具の側が持つ視点（tour は、見本の視点の欄。run の画面を進める筋書きは、筋書きの `scene_view`：リプレイで終わるなら `camera`、ほかは `view`。ほかの run と、web-smoke の `probe`、`drive`、`replay` は、いつも後方追従）。結果の `view` では引かない（申告だけで引くと、バンパーの見本を、描くのも判定も後方追従で行った絵が通る）。違えば、確かめ `view` が落ちる。知らない名は、合格にしない。
- 測った値は、世界へ戻さない。

## 値を読む口

- 柱と印：`camera.pillar_parts()`、`car_shape.mark_parts()`。部品の名が、結果の `scene` の `probes` の鍵
- 画素：`read_pixels()`、`count_diff()`、`changed_pixels()`、`split_diff()`、`color_centroid()`
- 結果の `scene` の形、確かめの名、道具の値の鍵：`scene_reference.py` の頭の注、`SCENE_CHECKS`、`BUDGET_KEYS`
- 三角形の線：`tools/budgets.json` の `scene_triangles_max`（場面の `stats` の `triangles_max` と照らす。1周 × 向き8通り × 4車種 × 2つの視点ぶんは `test_render.py`）

## Xを足したらYも

- 柱か印、判定の値を足したら、`judge()`、`scene_reference.py`（`PROBES`、`SCENE_CHECKS`）、テスト、`selftest_break.py`。
- 描く形を足したら（コースの帯と印、景観物、車のモデル）、三角形を `Scene.show()` の数えに入れ、線を測り直す（最大＋約5%。5,500を超えない）。コースと車の画素の下限も、測り直す。

## テストと道具

- テスト：`test_render.py`（判定の4枚の順、数え方、後の戻し、アプリの配線の守り）、`test_scene_reference.py`（確かめの関数）。
- 道具 run：確かめ `view`、`backdrop`、`scene3d`、`mirror`、`palette`、`scene_same`、`back_ink`、`back_live`、`car_paint`、`scene_ids`、`triangles`。巡回 `tour.py --only scene`（`out/tour/scene_<名>.png`。`NOT_FOR_SHOTS` の2つは回さない）。web-smoke の筋書き `drive`、`replay`。
- selftest-break の `run_scene_`、`run_drive_`、`run_akane_`、`run_flow_`、`tour_scene_`、`tour_heading_`、`test_scene_`、`web_drive_`、`web_replay_` で始まる件。

## 落とし穴

- 向き0、z=0 のスタート位置では、向きの符号の誤りと、反転の付け忘れが、絵に出ない。拾うのは、車が走る筋書きの回と、巡回。背景をずらす量の誤りは、道具に頼らない（テストで、写す x を固定）。
- 路面の傾きは小さい（アカネ・ショートのバンクは3度まで。ただし、T4とT7の出入口では、舗装の端で約8%、グラベルで約15%まで傾く）ので、傾きの符号の誤りも、高さの足し忘れも、判定の下限を割らないことがある。拾うのは、`test_render_the_car_stands_flat_on_the_sloping_road` と、目で見る絵。
- バンパーで車も描く誤りは、道具では落ちない（目が車体の中にあり、面の裏は描かれないので、いまの形では0画素）。拾うのは `test_render.py`。
- バンパーでは、鼻先の印が、目の1.4 m先に、大きく写る。印は車の左右の傾きで動き、カメラは動かないので、バンクで重心がずれる（1.5度で約4画素）。余裕は20画素（`scene_mirror_margin_px`）で、いちばんずれる所（T7の出口のグラベルで、壁へ真横を向いて約18画素）の余りは、約2画素。
- DRIFT CAM（既定ON）で、滑り角が約11度を超えたまま終わる回は、正しい絵でも `mirror` が落ちる（カメラが回り、柱と印が、画面の中で寄る）。走る筋書きは、滑っていない所で終わらせる（いまの筋書きは、終わりが約1度まで）。
- 描き直した絵を見る確かめ（`scene_same`、`back_ink`）は、周期の中で描かない回を通す。拾うのは `back_live` と、守りのテスト。
- 車の切り替えの誤り（前の車も見えている、尾灯を前の車の絵へ塗る）は、始めの車のまま走る回では落ちない。拾うのは `test_render_set_car_…` と、選択で車を替える手順 `run-flow-drive`（世界の車が写っていないとき）、`run-flow-replay`（バンパーなので、`scene_ids` だけ）。
- ふつうの起動（検証の口が無い）の、走行とリプレイの絵を実物で通すのは、web-smoke の `play` だけ（色の数と、変わった画素。HUDの囲みの無い所で見る）。描く文を、条件の下に置かない（守りのテスト）。
- `data_ptr()` は、ブラウザ版でも使える。
