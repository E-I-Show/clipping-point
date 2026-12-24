---
paths:
  - "clipping_point/cp_core/flow.py"
  - "clipping_point/cp_core/views.py"
  - "clipping_point/cp_app/tour.py"
  - "tools/tour.py"
  - "tools/flow_scenarios.py"
  - "tools/input_script_flow_drive.json"
  - "tools/input_script_flow_menu.json"
  - "tests/test_flow.py"
  - "tests/test_flow_scenarios.py"
  - "tests/test_views.py"
  - "tests/test_tour.py"
  - "tests/test_screen_tools.py"
---

# 画面の状態と、画面を進める筋書き、巡回

画面の組み立て、描画命令、はみ出しの検査、見本データは `.claude/rules/ui.md`。画面を足すときに直す所も、そこ。

## 約束

- 画面の状態 `Flow(読み込んだ定義, 保存の読み込みの結果, 保存の係, 開始の指定=None)` に、更新のたびに `step(入力フレーム)` を1回。世界（`session`）を作り、進めるのは、ここだけ。アプリは、読むだけ。保存の係を呼ぶ時と、操作設定の画面（`options`）は `options.md`。
- 1 tickに行う画面の操作は1つ。順は、決定 → 戻る → ポーズ → 上下 → 左右。Enter はポーズと決定、Esc はポーズと戻るの両方に入る。見るのは、押した瞬間だけ。
- 画面が替わったtickは、世界を進めない。視点を替えたtickは、進める。カーソルは端で止まり、画面を開くたびに、始めの項目へ戻る。どの画面でも、始めの項目のまま決定で、走行へ進める。
- 離すまで0は、画面の操作で走行へ入った直後の、デジタル値だけ（ペダルごと）。待つのは、デジタル値と、重なっているメニューのボタン（`flow.py` の `PEDAL_BUTTONS`。アクセルは `confirm`、ブレーキは `back`）の、両方が立っている間だけ。どちらかが下りたtickから、効く（トリガーが1のまま届く機器でも、決定を離せば走れる）。アナログ値と、開始の指定で始めた回の始まりには、掛けない。受け取った入力フレームは、書き換えない。
- `debug`（開発用の表示。`ui.md`）は、`Flow` の画面ではない。アプリが、`view()` の並びの中の `race` を、同じ所で差し替える。値も、アプリが作る。
- 出来事（`events`）は、世界を進めたtickだけ。進めなければ、空。
- HUDのために `Flow` が持つ物は3つ：コース略図の元（`CourseMap`。同じコースなら作り直さない）、終えた周（`FinishedLap`。180 tickの間、タイムに出す）、逆向きに走っている長さ。世界と要約に入れない。後の2つは、世界を作ったときと、コース中央へ戻したときに消す（終えた周は、ライン待ちに戻ったときも）。
- 終えた周は、出来事で知り、値は `LapCounter.history` の末尾から取る（`lap_start` と `history` だけから作ると、ライン待ちの後の周で、前の周のタイムが出る）。
- WRONG WAY は、車の向きとコースの向きの差の余弦が負で、かつ、進行距離が減ったtickが60続いたら。向きを引いて比べない（バックの直線は、コースの向きが ±π）。ポーズ中は、数えを保ち、出さない。
- 表示用の値（`cp_core/views.py`）は、整数、文字列、真偽と、その組だけ。省ける項目を作らない。時刻はミリ秒の整数（無ければ None）。略図は、画素の整数（小数の縮尺は、`CourseMap` の中だけ。+z が上。直線の途中の点は外す）。頭打ちは、作る所（`race_view()`、`result_view()`）で。型は、上限では例外にしない。
- 巡回の口は、デスクトップ版で、環境変数 `CP_TOUR` があるときだけ動く。結果ファイルは、全部の画面を回した後にだけ書く。合否は `tools/tour.py` が決める。巡回は、見本データの画素を照らすだけ。入力で進める確かめは、下の筋書きで行う。
- 画面を進める筋書き（`tools/flow_scenarios.py` の `flow_drive`、`flow_menu`）は、タイトルから始め、開始の指定を渡さない。期待する値（終わりの画面、止まった更新の数、世界のtick、戻した回数、変速の回数、視点、車と走らせ方、残る保存）は、数で持つ。参照は、世界を直に回して作る（`parts`。途中の印は `RETURN` と `CHANGE`。音の数のために、手放した世界も `earlier`）。どちらも `Flow` を通さない。指紋の筋書きに入れない。

## 値を読む口

- 画面の名：`cp_core/flow.py` の `FLOW_SCREENS` と、`SCREEN_NAMES`（`debug` を足した、描く画面の全部）
- 結果に出す値（`screen`、`held_ticks`、`sim`、`start`、`recoveries`）：`cp_app/app.py` の `world_report()`。世界が無い画面で終わると、あとの3つは null
- いまの画面、下から順の表示用の値、視点、入力アダプタへ渡す割り当て、進めなかった更新の数：`Flow` の `screen`、`view()`、`viewpoint`、`pedals`、`held_ticks`
- 画面ごとの項目の名と並び：`cp_core/views.py` の `TITLE_ITEMS`、`SELECT_ROWS`、`option_rows()`、`PAUSE_ITEMS`、`RESULT_ITEMS`
- 既定の開始の指定、操作設定、世界の種、車とコース：`flow.py` の `default_start()`、`default_controls()`、`WORLD_SEED`、`CAR_ID`、`TRACK_ID`
- 巡回の環境変数、余白、結果の形：`cp_app/tour.py` の頭の注。画像は `out/tour/<画面の名>_<変種>.png`。3Dの絵の見本（コースの id ごと。名、視点、位置、向き。名は、コースどうしで重ねない。枚数と視点は、使う側が、この表から引く。バンパーの見本を、1枚以上置く）：同じファイルの `SCENE_SHOTS`

## Xを足したらYも

- パレットは、場面の `build()` が当てる（`render.md`）。巡回の口も、そこを通す。
- 画面を進める筋書きの台本（`tools/input_script_flow_*.json`）を変えたら、`flow_scenarios.py` の数と `parts` を数え直す（`test_flow_scenarios.py` が照らす）。筋書きを足したら、`tools/verify.py` の `STEPS` に足す。

## テストと道具

- 壊す件は `test_flow_`、`test_views_`、`run_default_`、`run_flow_`。
- 道具 `python3 tools/run.py --app-default`（手順 `run-default`）：決定を2度押す台本（`tools/input_script_menu.json`）で、タイトルから走行まで進める。
- 道具 `python3 tools/run.py --scenario flow_drive|flow_menu`（手順 `run-flow-drive`、`run-flow-menu`）：1本目は、車、変速、アシストを選び、離すまで0、上げる、RETURN TO TRACK を通る。2本目は、FINISH、AGAIN、RESTART、ポーズの開け閉め、視点、操作設定を通る。
- ブラウザ版で、ポーズが世界を止めることは、web-smoke の筋書き `script`。実物のキーで走行まで進むことは、`play`（`web-smoke.md`）。
- テスト：`test_flow.py`（画面の移り変わりの全部、離すまで0、世界を進めるtick）、`test_views.py`、`test_tour.py`（画素を照らす関数。巡回の流れは偽の Pyxel で通す）、`test_screen_tools.py`（2本の道具の判定）。
- 道具 `python3 tools/tour.py [--only 名|scene]`：実物のPyxelで、命令を1つずつ描き、矩形の外の画素と、内に画素が無い命令を数える。余白の画素、画像の大きさ、照らした命令の数も見る。3Dの絵（`scene`）は `scene-judge.md`。見本の車の姿勢は、コースの表から引く（`render.md` の `car_pose_at()`）。

## 落とし穴

- 機械の検査は、描く順の誤り（文字が、後から描いた下地に隠れる）を拾わない。巡回の画像を見て、見た枚数と見ていない枚数を報告に書く。
- 画素は `data_ptr()` でまとめて読む。`pget` は約260倍遅い（実測）。
