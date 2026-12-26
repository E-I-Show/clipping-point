---
paths:
  - "clipping_point/cp_app/tour.py"
  - "tools/tour.py"
  - "tools/flow_scenarios.py"
  - "tools/input_script_flow_drive.json"
  - "tools/input_script_flow_menu.json"
  - "tests/test_flow_scenarios.py"
  - "tests/test_tour.py"
  - "tests/test_screen_tools.py"
---

# 画面を進める筋書きと、巡回

画面の状態は `.claude/rules/flow.md`。画面の組み立て、描画命令、はみ出しの検査、見本データは `ui.md`。3Dの絵の判定は `scene-judge.md`。

## 約束

- 巡回の口は、デスクトップ版で、環境変数 `CP_TOUR` があるときだけ動く。結果ファイルは、全部の画面を回した後にだけ書く。合否は `tools/tour.py` が決める。巡回は、見本データの画素を照らすだけ。入力で進める確かめは、下の筋書きで行う。
- 画面を進める筋書き（`tools/flow_scenarios.py` の `flow_drive`、`flow_menu`）は、タイトルから始め、開始の指定を渡さない。期待する値（終わりの画面、止まった更新の数、世界のtick、戻した回数、変速の回数、視点、車と走らせ方、残る保存）は、数で持つ。参照は、世界を直に回して作る（`parts`。途中の印は `RETURN` と `CHANGE`。音の数のために、手放した世界も `earlier`）。どちらも `Flow` を通さない。指紋の筋書きに入れない。

## 値を読む口

- 巡回の環境変数、余白、結果の形：`cp_app/tour.py` の頭の注。画像は `out/tour/<画面の名>_<変種>.png`。
- 3Dの絵の見本（コースの id ごと。名、視点、位置、向き。名は、コースどうしで重ねない。枚数と視点は、使う側が、この表から引く。バンパーの見本を、1枚以上置く）：同じファイルの `SCENE_SHOTS`

## Xを足したらYも

- パレットは、場面の `build()` が当てる（`render.md`）。巡回の口も、そこを通す。
- 画面を進める筋書きの台本（`tools/input_script_flow_*.json`）を変えたら、`flow_scenarios.py` の数と `parts` を数え直す（`test_flow_scenarios.py` が照らす）。筋書きを足したら、`tools/verify.py` の `STEPS` に足し、台本を、このファイルの当て先に足す。

## テストと道具

- 壊す件は `test_flow_scenarios_`、`test_tour_`、`tour_`、`run_flow_`。
- 道具 `python3 tools/run.py --scenario flow_drive|flow_menu`（手順 `run-flow-drive`、`run-flow-menu`）：1本目は、車、変速、アシストを選び、離すまで0、上げる、RETURN TO TRACK を通る。2本目は、FINISH、AGAIN、RESTART、ポーズの開け閉め、視点、操作設定を通る。
- テスト：`test_flow_scenarios.py`（台本と数の照らし）、`test_tour.py`（画素を照らす関数。巡回の流れは偽の Pyxel で通す）、`test_screen_tools.py`（2本の道具の判定）。
- 道具 `python3 tools/tour.py [--only 名|scene]`：実物のPyxelで、命令を1つずつ描き、矩形の外の画素と、内に画素が無い命令を数える。余白の画素、画像の大きさ、照らした命令の数も見る。3Dの絵（`scene`）は `scene-judge.md`。見本の車の姿勢は、コースの表から引く（`render.md` の `car_pose_at()`）。

## 落とし穴

- 機械の検査は、描く順の誤り（文字が、後から描いた下地に隠れる）を拾わない。巡回の画像を見て、見た枚数と見ていない枚数を報告に書く。
- 画素は `data_ptr()` でまとめて読む。`pget` は約260倍遅い（実測）。
