---
paths:
  - "clipping_point/cp_app/tour.py"
  - "tools/tour.py"
  - "tools/flow_scenarios.py"
  - "tools/input_script_flow_drive.json"
  - "tools/input_script_flow_replay.json"
  - "tools/input_script_flow_menu.json"
  - "tests/test_flow_scenarios.py"
  - "tests/test_tour.py"
  - "tests/test_screen_tools.py"
---

# 画面を進める筋書きと、巡回

画面の状態は `.claude/rules/flow.md`。画面の組み立て、描画命令、はみ出しの検査、見本データは `ui.md`。3Dの絵の判定は `scene-judge.md`。

## 約束

- 巡回の口は、デスクトップ版で、環境変数 `CP_TOUR` があるときだけ動く。結果ファイルは、全部の画面を回した後にだけ書く。合否は `tools/tour.py` が決める。巡回は、見本データの画素を照らすだけ。入力で進める確かめは、下の筋書きで行う。
- 画面を進める筋書き（`tools/flow_scenarios.py` の `flow_drive`、`flow_replay`、`flow_menu`）は、タイトルから始め、開始の指定を渡さない。期待する値（終わりの画面、止まった更新の数、世界のtick、戻した回数、変速の回数、視点、車と走らせ方、残る保存、回分の数、再生位置、`replay_ticks`）は、数で持つ。参照は、世界を直に回して作る（`parts`。途中の印は `RETURN` と `CHANGE`。音の数のために、手放した世界も `earlier`）。どちらも `Flow` を通さない。指紋の筋書きに入れない。
- リプレイを見る所は `visits`（`Visit`：何番目の世界の後か、開いた更新、抜けた更新、`Playback` の口の並び）。参照は、その世界を録りながら回し、`Playback` を直に進める（`ReplayScreen` も通さない）。メニューを開け閉めした更新は、進めない。
- 視点の欄は2つ：`view` は走行の視点、`camera` は、リプレイで終わる筋書きの、終わりのカメラ（ほかは None）。3Dの判定の期待は `scene_view`。`flow_replay` では、2つを違う値で終わらせる（同じだと、走行の視点で描く誤りと、視点のボタンが効かない誤りが、見えない）。
- リプレイで終わる筋書きは、世界の値が null（`sim_ticks`、`recoveries`、`shifts` も None）。走行の下限は、最後に走った世界の、参照の要約で見る（`reference()` の2つ目）。`content_crc` は、数で持たず、参照だけと照らす。
- 台本に、再生が端に着いて止まる所を作らない（後の操作が、何も起こさない）。1周しない走りでは、周の頭は1つだけ：「前の周」を続けて2度押して、録った頭へ戻ってから、「次の周」を押す。

## 値を読む口

- 巡回の環境変数、余白、結果の形：`cp_app/tour.py` の頭の注。画像は `out/tour/<画面の名>_<変種>.png`。
- 3Dの絵の見本（コースの id ごと。名、視点、位置、向き。名は、コースどうしで重ねない。枚数と視点は、使う側が、この表から引く。バンパーの見本を、1枚以上置く）：同じファイルの `SCENE_SHOTS`

## Xを足したらYも

- パレットは、場面の `build()` が当てる（`render.md`）。巡回の口も、そこを通す。
- 画面を進める筋書きの台本（`tools/input_script_flow_*.json`）を変えたら、`flow_scenarios.py` の数と `parts`、`earlier`、`visits` を数え直す（`test_flow_scenarios.py` が照らす）。筋書きを足したら、`tools/verify.py` の `STEPS` に足し、台本を、このファイルの当て先に足す。
- 車の値、操作補正、コースを変えたら、台本が同じでも、変速の回数と `replay_pos`（ラインを越えた時刻から数える）が動く。アプリと参照が同じで、数とだけ違うなら、数を直す。`flow_replay` の再生の間に、変速とスキールの鳴り始めが入ることも、見直す（テストが見る）。
- ポーズ、リザルト、操作のメニューの項目を足すか、並びを変えたら：台本3本、`tools/web_smoke.py` の `REPLAY_SEGMENTS` と `PLAY_STEPS`（どれも、下を何度押すかを、数で持つ）。

## テストと道具

- 壊す件は `test_flow_scenarios_`、`test_tour_`、`tour_`、`run_flow_`。
- 道具 `python3 tools/run.py --scenario flow_drive|flow_replay|flow_menu`（手順 `run-flow-…`）：1本目は、車、変速、アシストを選び、離すまで0、上げる、RETURN TO TRACK を通る。2本目は、走って、終えて、観返し、リプレイの操作の全部を通って、リプレイのまま終わる。3本目は、全部の画面（FINISH、REPLAY、EXIT、AGAIN、RESTART、ポーズの開け閉め、視点、操作設定）を通る。
- テスト：`test_flow_scenarios.py`（台本と数の照らし）、`test_tour.py`（画素を照らす関数。巡回の流れは偽の Pyxel で通す）、`test_screen_tools.py`（2本の道具の判定）。
- 道具 `python3 tools/tour.py [--only 名|scene]`：実物のPyxelで、命令を1つずつ描き、矩形の外の画素と、内に画素が無い命令を数える。余白の画素、画像の大きさ、照らした命令の数も見る。3Dの絵（`scene`）は `scene-judge.md`。見本の車の姿勢は、コースの表から引く（`render.md` の `car_pose_at()`）。

## 落とし穴

- 機械の検査は、描く順の誤り（文字が、後から描いた下地に隠れる）を拾わない。巡回の画像を見て、見た枚数と見ていない枚数を報告に書く。
- 画素は `data_ptr()` でまとめて読む。`pget` は約260倍遅い（実測）。
