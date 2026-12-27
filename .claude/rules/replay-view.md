---
paths:
  - "clipping_point/cp_core/replay_screen.py"
  - "clipping_point/cp_core/shown.py"
  - "tests/test_replay_screen.py"
  - "tests/test_replay_picture.py"
  - "tests/test_shown.py"
---

# リプレイの画面の中身と、映すもの（3Dの絵が読む値）

画面の積み重ねと、画面の移り変わりは `.claude/rules/flow.md`、再生（位置、速さ、その時点の値、音の値）は `playback.md`、画面の組み立て（再生の帯、操作のメニュー）は `ui.md`、描く口は `render.md`。

## 約束

- リプレイの画面が持つ物は `ReplayScreen` の1つ：再生（`Playback`）、選んでいるカメラ、HUDを出すか。`Flow` が、開くときに作り、抜けるときに手放す（開き直すと、頭から、等速、始めのカメラ、HUDなし）。世界、設定、直前の走りには、触れない。
- 操作は `replay_action(押した瞬間)` で1つだけ選ぶ。順は、戻る → ポーズ（メニュー）→ 決定 → 視点 → 上げる（HUD）→ 上下 → 左右。メニューの画面（`menu_action()`。決定が先）と、順が違う：Enter と START は「ポーズ」と「決定」、Esc は「ポーズ」と「戻る」の両方に入るので、Enter でメニュー、Esc で抜ける。下げる（A、Y）は、段3の「注目する車」に空けてあり、何もしない。
- 割り当て：決定＝再生と一時停止、左右＝速さを1つ隣へ、上＝前の周、下＝次の周、視点＝次のカメラ（終わりの次は、始め）、上げる＝HUDの入り切り。戻るとポーズは、`Flow` が行う。
- 操作した更新でも、続けて再生を1 tick進める。画面が替わった更新（開いた、抜けた、メニューの開け閉め）では、進めない（音も無い）。
- 操作のメニューは、開くときに `hold()`、閉じるときに `release()`。開く前に動いていたなら、同じ速さで続き、止まっていたなら、止まったまま。
- タブが隠れたとき（`Flow.request_pause()`）も `hold()` で止めるが、`release()` しない（人が再生を押すまで、止まったまま）。返すのは、動いていて、止めたか（真なら、その更新の、押した瞬間を空にする）。
- カメラの並びは `camera.REPLAY_CAMERAS`（始めが、開いたときのカメラ）。走行の視点（`VIEWS`、`Flow.viewpoint`）とは別で、保存しない。`viewpoint` に入れると、次の決定で、保存される。
- HUDの値は、走行と同じ `race_view()` に、`Moment` と、その `finished` と、逆向きは False を渡して作る。別の式を作らない。
- 3Dの絵が読む値は、`Shown`（車の id、姿勢、見た目、カメラの名、カメラの位置と向き）の1つで、作る所は `Showing.shown()` の1つ。世界も、`Moment` も、ここを通す。どの引数も、省けない。
- どこから作るかを選ぶのは `Flow.shown()`：描く画面のうち、いちばん下が、走行なら世界と、`viewpoint`、`view_turn`、`rolled`。リプレイなら `Moment` と、リプレイのカメラ、`Moment.turn`（DRIFT CAM が OFF なら0）、`Moment.rolled`。ほかなら None（3Dの絵を描かない）。世界の有無では決めない。
- アプリは、`Flow.shown()` だけから、3Dの絵の値を取る（描くときと、判定の前の、2か所）。受けた値を、作り替えない。

## 値を読む口

- 画面の中身：`ReplayScreen` の `playback`、`camera`、`hud`、`view(略図の元)` → `ReplayView`、`heard()`
- 検証の結果 `replay`（車、コース、回分の数、要約値、再生位置と終わり、1 tickに進む量、止まっているか、カメラ、HUD、その時点の位置と `rolled`）：`ReplayScreen.summary()`。引くのは、開いている再生と、それが受け取った物（`Playback.made`）から
- 進める口：`step(操作)`、`hold()`、`release()`
- 映すもの：`Flow.shown()` → `Shown`。音の値：`Flow.replay_heard()`（リプレイの画面のほかでは、None）

## Xを足したらYも

- リプレイのカメラを足したら：`REPLAY_CAMERAS`、カメラの位置を作る所（`Showing`）、描くものの並び（`render.py` の `VIEW_LAYERS`）、車を隠す景観物を消すか（`Scene._hides_car()`。いまは後方追従だけ。離れたカメラで消すと、線の上の物が全部消える）、画面の字（`screens.py` の `CAMERA_TEXTS`）、道具の期待（`scene-judge.md`）。並びか、始めのカメラが変わるなら、`flow_replay` の台本と `camera`（`tour.md`）、煙テストの `REPLAY_END` と、`scene_checks()` の視点（いまは、いつも後方追従）も。
- 操作を足したら：`replay_action()`、`ReplayScreen.step()`、操作のメニューの一覧（`screens.py` の `REPLAY_KEYS`）、テストの表。
- 3Dの絵が読む値を足したら：`Shown`、`Showing.shown()`、`Scene.draw()` と `judge()`、`Moment`（`playback.md`）、`test_shown.py` の `by_hand()`。

## テストと道具

- `test_replay_screen.py`：入口、10個のボタン、1押しで1つ、6つの速さ × メニューの開け閉め、タブ、動かないもの、音、HUD（筋書き3本の、録った全tickで、走行中の値と。比べ方は `test_playback.py` のもの）。`test_shown.py`：世界からも、`Moment` からも、手で作った値と同じか。
- `test_replay_picture.py`：同じtickの、走行の絵と再生の絵を、画素で比べる（線は、設計6.7。広げない）。実物のPyxelで描くのは、子のプロセス（このファイルを、直に回したもの）で、テストは、数だけを見る。わざと1 tickずらした絵が、線より違うことも見る。
- 道具：手順 `run-flow-replay`（`tour.md`。操作の全部を通り、リプレイの画面のまま終わる。結果の `replay` と `replay_ticks` を、`ReplayScreen` を通さない参照と照らす）、`run-flow-menu`（EXIT で抜けて、AGAIN で走る）、web-smoke の `replay`（処理時間）と `play`（`web-smoke.md`）。
- 壊す件：`test_replay_screen_`、`test_replay_menu_`、`test_replay_picture_`、`test_shown_`、`test_screens_replay_`、`run_flow_replay_`、`web_replay_`。

## 落とし穴

- 値の渡し忘れ（回す角が0、回らない車輪、別のカメラ）は、道具（run、tour、web-smoke）では落ちない：描き直しも、判定も、同じ値で描く。拾うのは `test_shown.py`（カメラの名の取り違えだけは、道具の側が期待する名を持つので、手順 `run-flow-replay` でも落ちる）。
- 走行と再生が、同じ関数を通るので、その関数の誤りは、絵の比べでは見えない（走行の側のテストが見る）。
- 頭出しは、飛ぶ先が決まっているので、その前の操作（一時停止、速さ）の誤りは、終わりの再生位置に残らない。道具 run で拾うのは、`replay_ticks` と、音の数。
