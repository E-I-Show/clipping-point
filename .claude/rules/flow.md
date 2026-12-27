---
paths:
  - "clipping_point/cp_core/flow.py"
  - "clipping_point/cp_core/views.py"
  - "tests/test_flow.py"
  - "tests/test_views.py"
---

# 画面の状態と、画面ごとの表示用の値

画面の組み立て、描画命令、はみ出しの検査、見本データは `.claude/rules/ui.md`。画面を足すときに直す所も、そこ。画面を進める筋書きと、巡回は `tour.md`。

## 約束

- 画面の状態 `Flow(読み込んだ定義, 保存の読み込みの結果, 保存の係, 開始の指定=None)` に、更新のたびに `step(入力フレーム)` を1回。世界（`session`）を作り、進めるのは、ここだけ。アプリは、読むだけ。保存の係を呼ぶ時と、操作設定の画面（`options`）は `options.md`。
- 1 tickに行う画面の操作は1つ。順は、決定 → 戻る → ポーズ → 上下 → 左右（リプレイの画面だけは、別の順。`replay-view.md`）。Enter はポーズと決定、Esc はポーズと戻るの両方に入る。見るのは、押した瞬間だけ。
- 画面の積み重ねは、(画面の名, カーソルの番号) の並び。閉じる口は `_close()` の1つで、下の画面のカーソルは、残る（リプレイを抜けたリザルトは、REPLAY のまま）。操作設定を閉じたときだけは、下の画面を、始めの項目へ戻す。
- 画面ごとに、下を覆うか、重ねるかを、表 `COVERS` に持つ（重ねるのは `pause` と `replay_menu` だけ）。描くのは、いちばん上の、覆う画面から、上。画面の名を、`view()` に直に書かない。
- 画面が替わったtickは、世界も、再生も、進めない。視点を替えたtickは、進める。カーソルは端で止まり、画面を開くたびに、始めの項目から始まる。
- 詰まないための決まりは2つ：(1) どの画面からも、戻る（B、X、Esc）をくり返すだけで、タイトルか走行へ抜けられる。(2) 走行へ向かう道の画面（タイトル、選択、操作設定、ポーズ、リザルト）では、始めの項目のまま決定をくり返せば、走行へ進む。
- 離すまで0は、画面の操作で走行へ入った直後の、デジタル値だけ（ペダルごと）。待つのは、デジタル値と、重なっているメニューのボタン（`flow.py` の `PEDAL_BUTTONS`。アクセルは `confirm`、ブレーキは `back`）の、両方が立っている間だけ。どちらかが下りたtickから、効く（トリガーが1のまま届く機器でも、決定を離せば走れる）。アナログ値と、開始の指定で始めた回の始まりには、掛けない。受け取った入力フレームは、書き換えない。
- `debug`（開発用の表示。`ui.md`）は、`Flow` の画面ではない。アプリが、`view()` の並びの中の `race` を、同じ所で差し替える。値も、アプリが作る。
- 出来事（`events`）は、世界を進めたtickだけ。進めなければ、空。
- HUDのために `Flow` が持つ物は3つ：コース略図の元（`CourseMap`。同じコースなら作り直さない。リプレイも使う）、終えた周（`race.py` の `FinishedLap`。180 tickの間、タイムに出す）、逆向きに走っている長さ。世界と要約に入れない。後の2つは、世界を作ったときと、コース中央へ戻したときに消す（終えた周は、ライン待ちに戻ったときも）。
- 見た目のために `Flow` が持つ物は2つ（世界と要約に入れない。どちらも、世界を進めたtickだけ動く）：カメラを回す角（`view_turn`。`options.md`）と、車の前へ動いた距離の積み上げ（`rolled`。車体の前への速さ ÷ 60 を足す。車輪の回転の元）。積み上げを0に戻すのは、新しい世界を作ったときだけで、コース中央へ戻したときは、そのまま。
- 録る係（`Recorder`。`replay.md`）を、世界と一緒に作り、一緒に手放す。世界を進めたtickの終わりと、コース中央へ戻した直後にだけ渡す。直前の走り（`Flow.last_replay`）は、FINISH で替わり、次の走行が21回分録れた時に消える。短すぎる FINISH（20回分未満）では、前の走りのまま。いま終えた走りのものとは限らないので、リザルトに REPLAY を並べる条件には使わない：見るのは、いま終えた走りの `finish()` が、値を返したか（`ResultView.replay`）。TITLE と RESTART では、録っていたものを捨て、直前の走りには触れない。
- 終えた周は、出来事で知り、値は `LapCounter.history` の末尾から取る（`lap_start` と `history` だけから作ると、ライン待ちの後の周で、前の周のタイムが出る）。
- WRONG WAY は、車の向きとコースの向きの差の余弦が負で、かつ、進行距離が減ったtickが60続いたら。向きを引いて比べない（バックの直線は、コースの向きが ±π）。ポーズ中は、数えを保ち、出さない。
- 表示用の値（`cp_core/views.py`）は、整数、文字列、真偽と、その組だけ。省ける項目を作らない。時刻はミリ秒の整数（無ければ None）。略図は、画素の整数（小数の縮尺は、`CourseMap` の中だけ。+z が上。直線の途中の点は外す）。頭打ちは、作る所（`race_view()`、`result_view()`）で。型は、上限では例外にしない。

## 値を読む口

- 画面の名：`cp_core/flow.py` の `FLOW_SCREENS` と、`SCREEN_NAMES`（`debug` を足した、描く画面の全部）
- 結果に出す値（`screen`、`held_ticks`、`sim`、`start`、`recoveries`、`replay`、`replay_ticks`）：`cp_app/app.py` の `world_report()`。世界が無い画面で終わると、`sim`、`start`、`recoveries` は null。`replay` は、リプレイ（と、その操作のメニュー）で終わったときだけの辞書（`replay-view.md`）で、開いている物（`Flow.replay_screen`）から作る。`last_replay` から写さない
- いまの画面、下から順の表示用の値、視点、入力アダプタへ渡す割り当て、進めなかった更新の数（リプレイの更新も、全部入る）、前へ動いた距離：`Flow` の `screen`、`view()`、`viewpoint`、`pedals`、`held_ticks`、`rolled`
- 3Dの絵が読む値と、再生の音の値：`Flow` の `shown()`、`replay_heard()`（`replay-view.md`）
- 画面ごとの項目の名と並び：`cp_core/views.py` の `TITLE_ITEMS`、`SELECT_ROWS`、`option_rows()`、`PAUSE_ITEMS`、`result_items()`、`REPLAY_MENU_ITEMS`
- 既定の開始の指定、操作設定、世界の種、車とコース：`flow.py` の `default_start()`、`default_controls()`、`WORLD_SEED`、`CAR_ID`、`TRACK_ID`

## テストと道具

- 壊す件は `test_flow_`、`test_views_`、`run_default_`。
- 道具 `python3 tools/run.py --app-default`（手順 `run-default`）：決定を2度押す台本（`tools/input_script_menu.json`）で、タイトルから走行まで進める。
- ブラウザ版で、ポーズが世界を止めることは、web-smoke の筋書き `script`。実物のキーで走行とリプレイまで進むことは、`play`（`web-smoke.md`）。
- テスト：`test_flow.py`（画面の移り変わりの全部、離すまで0、世界を進めるtick）、`test_views.py`。
