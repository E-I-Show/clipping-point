---
paths:
  - "clipping_point/cp_app/render.py"
  - "clipping_point/cp_core/camera.py"
  - "clipping_point/cp_core/palette.py"
  - "clipping_point/cp_core/mesh.py"
  - "clipping_point/cp_core/car_shape.py"
  - "clipping_point/data/cameras.json"
  - "clipping_point/data/palettes.json"
  - "tools/claude/make_palette.py"
  - "tests/test_render.py"
  - "tests/test_camera.py"
  - "tests/test_palette.py"
  - "tests/test_mesh.py"
  - "tests/test_car_shape.py"
---

# 3Dの描画（3Dの場面、車の姿勢、カメラ、色の役割、メッシュ用の数値の型、車の仮の形）

3Dの絵の判定（柱と印、判定用の実描画、三角形の線）は `.claude/rules/scene-judge.md`。コースのメッシュの中身（断面、法面、近い版と遠い版）は `track-mesh.md`。

## 約束

- 3Dの形は、純Pythonの層で、数値（`cp_core/mesh.py` の `MeshPart`）として作る。Pyxelの3D（`pyxel.cube`）に触れるのは `cp_app/render.py` だけ。
- `render.py` は pyxel をimportしない。Pyxelは `Scene` の引数で受け、偽の Pyxel でテストする。場面は `main()` が作り、`pyxel.init` の後に `build()` で組む。
- 座標は2つ。形を作る所の注に、どちらかを書く。取り違えると、絵が鏡写しになる。
  - ロジックの座標：コース、地面、カメラの目と注視点、車の位置、判定用の柱。+z は、+x の左。`to_cube()` を通す（z を反転し、メッシュは頂点の順も入れ替える）。
  - 模型の座標：車の模型と、模型に付ける印。鼻先が +X、右が +Z、上が +Y、原点は接地中心。そのまま渡し、車の根の変換の下に置く。
- z の反転と、頂点の順の入れ替えを書くのは `to_cube()` の1か所だけ。`cp_core` と、ほかの `cp_app` では、反転しない。
- 車の姿勢は、1つの値 `CarPose`（位置、路面の高さ、向き、前後と左右の傾き。前が高い、左が高い、が正）。描く口、カメラ、柱、判定、巡回は、これを受ける。ばらばらの引数に戻さない（高さの渡し忘れが、見えなくなる）。
- 車の根の変換は `car_transform()`：位置 → `rotate_y(向き)` → `rotate_z(前後)` → `rotate_x(左右)`。符号は、どれも、そのまま。
- カメラは、目と注視点を、ロジックの座標で返す。高さは、車の下の路面から。路面の傾きは、使わない。前の呼び出しの値を持たない。画角は、縦の画角（度）。
- 面の向きは、どちらの座標でも、(b−a)×(c−a) が外向き（`mesh.face_normal()`）。新しい形は、純Pythonのテストで見る。裏の面は、捨てる。
- 実描画の順：背景 → 3D（根の draw を1回。背景を消さない設定）→ 2Dの描画命令 → 画面へ写す。
- 描く口は `Scene.draw()` の1つ。ふだんの実描画、判定用の4枚、巡回の3Dの絵が、ここを通る。描くものは `layers`。
- 塊は、画面の外（前後、左右、奥）を隠し、見えるものは、近い版か遠い版の1つだけを見せる（`Scene.show()`）。どちらも、毎回、カメラの位置と向きだけで決める（状態を持たない）。
- パレットを当てるのは `apply_palette()` の1か所。色の番号は、役割の名（`cp_core/palette.py`）で引く。部品の中は、1色。
- 寸法と値は、定義データ：表 `cameras`、表 `palettes`（背景の絵の高さと山並みも、`backdrop`）、車の `shape`、コースの `mesh`（地面の四角の大きさも）。`render.py` に、寸法の定数を戻さない。
- 景観物（形は `track-mesh.md`）は、1つにつき1つのノードで、`to_cube()` を通す（木の板の位置も）。コースの層（`TRACK`）に入れ（車の画素に混ざらない）、塊と同じ `chunk_visible()` で隠し、三角形を数えに入れる。
- 看板と木は、陰影を切る。その絵は、色見本の絵の下半分の空き（`PICTURES`）に、起動時に描く。木は、番号0を抜く。
- 車輪は、車体の子にしない（車の根の下）。
- 描いた結果は、世界へ戻さない。

## 値を読む口

- 役割の名と番号：`palette.ROLES`、定数（`palette.WHITE` など）、`number()`、`SKY`、`MOUNTAINS`、`FAR_GROUND`。使うパレットの id：`EVENING`
- 車の姿勢を作る口：`camera.car_pose_of(世界)`（写すだけ）、`car_pose_at(コースの表, x, z, 向き)`（世界の無い、巡回とテスト）
- カメラ：`CameraSpec`、`spec_from_entry()`、`chase_pose()` → `CameraPose`（`eye`、`target`、`heading`、`pitch`）。使う項目の id：`CHASE`
- 塊が見えるか：`chunk_visible()`（画面の縦横比を渡す）。近い版で描くか：`chunk_near()`。背景：`focal_px()`、`backdrop_period_px()`、`backdrop_shift_px()`、`horizon_row()`
- 形：`mesh.box()`、`board()`、`quad()`、`car_shape.build_car_shape()` → `CarShape`（`body`、`wheel`、`wheel_centers`）
- 場面：`Scene.chase()`、`draw()`、`stats`（三角形の数と、その最大、塊と景観物の数、組む時間）。描くもの：`LAYERS`、`NORMAL`

## Xを足したらYも

- 色の役割を変えたら、`ROLES`、定数、`test_palette.py` の `DESIGN`、`make_palette.py` の昼の色を、一緒に変える。
- パレットの色は、`make_palette.py` の定数を変え、出た行を `palettes.json` へ写し、`--check` を回す。手で書き換えない。
- カメラを足したら、表 `cameras` の項目、id の定数、位置を作る関数、テストに足す。
- 車の `shape` に鍵を足したら、`CAR_FIELDS`、`car_shape.py`、実物と試験用データの車に足す。矛盾しうる値は `shape_problems()` に足す。
- 描くものを足したら、`LAYERS`、`show()`、`test_render.py` の偽のノード。

## テストと道具

- テスト：`test_render.py`（偽の Pyxel。変換、描く口、アプリの配線の守り）、`test_mesh.py`、`test_camera.py`、`test_palette.py`、`test_car_shape.py`。
- 補助 `python3 tools/claude/make_palette.py [--check]`。
- selftest-break の `test_render_`、`test_camera_`、`test_mesh_`、`test_car_shape_`、`check_data_palette`、`check_data_camera`、`check_data_car_shape_`、`make_palette_` で始まる件。

## 落とし穴

- 模型をロジックの座標と同じ扱いにすると、車だけが鏡写しになる。箱の輪郭は変わらない（片面の印が0画素になる）。
- 深度の記録は、draw の呼び出しごとに消える。画面外のノードは、自動では捨てられない。
- UVは0〜1に切り詰められ、繰り返せない。`pyxel.pal` は、3Dに効かない。描画の状態（陰影を切る）は `on_draw` の中で。
- 陰影は、パレットの近い暗色を選ぶ。主要な色には、1段暗い兄弟色が要る。灯火は `unshaded`。
- 手前の切り取り面は、1.0 を超えると足元が欠ける。背景をずらす量は、画面の高さから。
- パレットは `pyxel.init` の後に当てる。
- 壁ぎわで大きく横を向くと、カメラは壁の外へ出る。そこに景観物があると、車が隠れる（ゲートの柱の横で、車の画素が0）。
