---
paths:
  - "clipping_point/cp_core/flow.py"
  - "clipping_point/cp_app/tour.py"
  - "tools/tour.py"
  - "tests/test_flow.py"
  - "tests/test_tour.py"
  - "tests/test_screen_tools.py"
---

# 画面の状態と、巡回

画面の組み立て、描画命令、はみ出しの検査、見本データは `.claude/rules/ui.md`。画面を足すときに直す所も、そこ。

## 約束

- 巡回の口は、デスクトップ版で、環境変数 `CP_TOUR` があるときだけ動く。結果ファイルは、全部の画面を回した後にだけ書く。合否は `tools/tour.py` が決める。

## 値を読む口

- 画面の名：`cp_core/flow.py` の `SCREEN_NAMES`
- 巡回の環境変数、余白、結果の形：`cp_app/tour.py` の頭の注。画像は `out/tour/<画面の名>_<変種>.png`。3Dの絵の見本（コースの id ごと。名、視点、位置、向き。名は、コースどうしで重ねない。枚数と視点は、使う側が、この表から引く。バンパーの見本を、1枚以上置く）：同じファイルの `SCENE_SHOTS`

## Xを足したらYも

- パレットは、場面の `build()` が当てる（`render.md`）。巡回の口も、そこを通す。

## テストと道具

- テスト：`test_flow.py`、`test_tour.py`（画素を照らす関数。巡回の流れは偽の Pyxel で通す）、`test_screen_tools.py`（2本の道具の判定）。
- 道具 `python3 tools/tour.py [--only 名|scene]`：実物のPyxelで、命令を1つずつ描き、矩形の外の画素と、内に画素が無い命令を数える。余白の画素、画像の大きさ、照らした命令の数も見る。3Dの絵（`scene`）は `scene-judge.md`。見本の車の姿勢は、コースの表から引く（`render.md` の `car_pose_at()`）。

## 落とし穴

- 機械の検査は、描く順の誤り（文字が、後から描いた下地に隠れる）を拾わない。巡回の画像を見て、見た枚数と見ていない枚数を報告に書く。
- 画素は `data_ptr()` でまとめて読む。`pget` は約260倍遅い（実測）。
