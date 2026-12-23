---
paths:
  - "clipping_point/cp_core/flow.py"
  - "clipping_point/cp_core/views.py"
  - "clipping_point/cp_app/tour.py"
  - "tools/tour.py"
  - "tests/test_flow.py"
  - "tests/test_views.py"
  - "tests/test_tour.py"
  - "tests/test_screen_tools.py"
---

# 画面の状態と、巡回

画面の組み立て、描画命令、はみ出しの検査、見本データは `.claude/rules/ui.md`。画面を足すときに直す所も、そこ。

## 約束

- 画面の状態 `Flow(読み込んだ定義, 設定, 知らせ, 開始の指定=None)` に、更新のたびに `step(入力フレーム)` を1回。世界（`session`）を作り、進めるのは、ここだけ。アプリは世界を持たず、`session` と `view()` を、読むだけ。
- 1 tickに行う画面の操作は1つ。順は、決定 → 戻る → ポーズ → 上下 → 左右。Enter はポーズと決定、Esc はポーズと戻るの両方に入る。見るのは、押した瞬間だけ。
- 画面が替わったtickは、世界を進めない。視点を替えたtickは、進める。カーソルは端で止まり、画面を開くたびに、始めの項目へ戻る。どの画面でも、始めの項目のまま決定で、走行へ進める。
- 離すまで0は、画面の操作で走行へ入った直後の、デジタル値だけ（ペダルごと）。待つのは、デジタル値と、重なっているメニューのボタン（`flow.py` の `PEDAL_BUTTONS`。アクセルは `confirm`、ブレーキは `back`）の、両方が立っている間だけ。どちらかが下りたtickから、効く（トリガーが1のまま届く機器でも、決定を離せば走れる）。アナログ値と、開始の指定で始めた回の始まりには、掛けない。受け取った入力フレームは、書き換えない。
- `debug`（開発用の重ねる表示。`ui.md`）は、`Flow` の画面ではない。アプリが、世界があるときだけ、`view()` の並びの上に足す。値も、アプリが作る。
- 出来事（`events`）は、世界を進めたtickだけ。進めなければ、空。
- 表示用の値（`cp_core/views.py`）は、整数、文字列、真偽と、その組だけ。省ける項目を作らない。時刻はミリ秒の整数（無ければ None）。頭打ちは、作る所（`race_view()`、`result_view()`）で。型は、上限では例外にしない。
- 巡回の口は、デスクトップ版で、環境変数 `CP_TOUR` があるときだけ動く。結果ファイルは、全部の画面を回した後にだけ書く。合否は `tools/tour.py` が決める。

## 値を読む口

- 画面の名：`cp_core/flow.py` の `FLOW_SCREENS`（`Flow` の画面）と、`SCREEN_NAMES`（それに `debug` を足した、描く画面の全部）
- 結果に出す値（`screen`、`held_ticks`、`sim`、`start`、`recoveries`）：`cp_app/app.py` の `world_report()`。世界が無い画面で終わると、あとの3つは null
- いまの画面、下から順の表示用の値、視点、入力アダプタへ渡す割り当て、進めなかった更新の数：`Flow` の `screen`、`view()`、`viewpoint`、`pedals`、`held_ticks`
- 画面ごとの項目の名と並び：`cp_core/views.py` の `TITLE_ITEMS`、`SELECT_ROWS`、`PAUSE_ITEMS`、`RESULT_ITEMS`
- 既定の開始の指定、世界の種、既定の車とコース：`flow.py` の `default_start()`、`WORLD_SEED`、`CAR_ID`、`TRACK_ID`
- 巡回の環境変数、余白、結果の形：`cp_app/tour.py` の頭の注。画像は `out/tour/<画面の名>_<変種>.png`。3Dの絵の見本（コースの id ごと。名、視点、位置、向き。名は、コースどうしで重ねない。枚数と視点は、使う側が、この表から引く。バンパーの見本を、1枚以上置く）：同じファイルの `SCENE_SHOTS`

## Xを足したらYも

- パレットは、場面の `build()` が当てる（`render.md`）。巡回の口も、そこを通す。

## テストと道具

- 壊す件は `test_flow_`、`test_views_`、`run_default_`。
- 道具 `python3 tools/run.py --app-default`（手順 `run-default`）：決定を2度押す台本（`tools/input_script_menu.json`）で、タイトルから走行まで進める。ブラウザ版で、ポーズが世界を止めることは、web-smoke の筋書き `script`（`web-smoke.md`）。
- テスト：`test_flow.py`（画面の移り変わりの全部、離すまで0、世界を進めるtick）、`test_views.py`、`test_tour.py`（画素を照らす関数。巡回の流れは偽の Pyxel で通す）、`test_screen_tools.py`（2本の道具の判定）。
- 道具 `python3 tools/tour.py [--only 名|scene]`：実物のPyxelで、命令を1つずつ描き、矩形の外の画素と、内に画素が無い命令を数える。余白の画素、画像の大きさ、照らした命令の数も見る。3Dの絵（`scene`）は `scene-judge.md`。見本の車の姿勢は、コースの表から引く（`render.md` の `car_pose_at()`）。

## 落とし穴

- 機械の検査は、描く順の誤り（文字が、後から描いた下地に隠れる）を拾わない。巡回の画像を見て、見た枚数と見ていない枚数を報告に書く。
- 画素は `data_ptr()` でまとめて読む。`pget` は約260倍遅い（実測）。
