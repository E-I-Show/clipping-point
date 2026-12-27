# 実装役への頼み：段2 区切り3「リプレイ画面」

> 要約：走り終えたリザルトから REPLAY を選ぶと、いまの走りを観返せるようにする。再生、巻き戻し、頭出し、カメラ2つ（後方追従とバンパー）、HUDの入り切り、操作のメニュー、音。保存、ファイル、TVカメラ、シアターは作らない。
> 2回に分ける。1回目：遊べる形の全部（画面の状態、画面、3Dの絵、音）。2回目：道具と筋書き（画面を進める筋書き、道具 run、音の数え、ブラウザ版の煙テスト）。
> 状態：頼みの文のレビュー（`docs/reviews/stage2-k3-request.txt`。通った9件と、退けた2件のうち一言で済む分）を反映した（2026-12-27）。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段2 区切り3「リプレイ画面」。**この頼みは、1回目だけ**（2回目の章は、形を合わせるために読む）
【設計】`docs/design/stage2.md` の6章（全部）。2章、4.5、5章は、前提として読む
【先に読む規則ファイル】`.claude/rules/flow.md`、`ui.md`、`playback.md`、`audio.md`、`render.md`、`scene-judge.md`、`car-look.md`、`tour.md`、`verify.md`、`tools.md`
【コミット】しない。gitは `status` と `diff` だけ

## 先に読むコード

`cp_core/flow.py`、`cp_core/views.py`、`cp_core/playback.py`、`cp_ui/screens.py`、`cp_ui/fixtures.py`、`cp_app/app.py` の全文。`cp_app/render.py` の `Scene`、`cp_app/tour.py`、`cp_app/web_bridge.py` の `HiddenTab`、`cp_core/camera.py` の `view_pose()` と `car_pose_of()`、`cp_core/car_shape.py` の `car_look_of()`、`cp_core/audio_model.py` の `AudioModel`、`tests/test_flow.py`、`tests/test_screens.py` の終わりの守りのテスト、`tests/test_render.py` の「アプリの式を見る」件。

## 1回目：遊べる形

### 1. 画面の積み重ね（`cp_core/flow.py`）

- 積み重ねを、(画面の名, カーソルの番号) の並びにする。いちばん上を閉じる口を1つにし、下の画面のカーソルは、残す。
- **操作設定を閉じたときだけは、いまのふるまいのまま**：下の画面（タイトルかポーズ）は、始めの項目へ戻す。リプレイを抜けたリザルトは、REPLAY を選んだままになる。
- 画面ごとに「覆う」か「重ねる」かを、1つの表に持つ。重ねるのは `pause` と `replay_menu` だけ。`view()` は、いちばん上の「覆う」画面から、上を返す（`options` の名指しをやめる）。
- 決まり「どの画面でも、始めの項目のまま決定で走行へ」を、次の2つに替える（`flow.py` の頭の注、規則 `flow.md`、テスト）：
  1. どの画面からも、戻る（B、X、Esc）をくり返すだけで、タイトルか走行へ抜けられる。
  2. 走行へ向かう道の画面（タイトル、選択、操作設定、ポーズ、リザルト）では、始めの項目のまま決定をくり返せば、走行へ進む。

### 2. リザルトの項目（`views.py`、`screens.py`、`flow.py`）

- `result_items(replay: bool)`：真なら `(again, replay, title)`、偽なら `(again, title)`（`option_rows()` と同じ形）。`ResultView` に `replay: bool` を足す。
- 真にするのは、**いま終えた走りが録れたとき**だけ（`recorder.finish()` が値を返したとき）。1秒に満たない走りでは、前の走りが `last_replay` に残っていても、出さない。

### 3. リプレイの画面の中身（新しい `cp_core/replay_screen.py`）

`flow.py` を太らせないため、リプレイの画面が持つ物を、1つのクラスに分ける。`Flow` は、開くときに作り、抜けるときに手放す。

置き場の決め（`views.py` の型が、作るときに範囲を検査できるように。いまのままだと、読み込みが循環する）：
- `REPLAY_CAMERAS = (CHASE, BUMPER)` は `cp_core/camera.py`（`VIEWS` とは別の並び。始めが、開いたときのカメラ。TVとヘリは区切り4）。
- `FinishedLap` を `cp_core/race.py` へ移す（周を終えた値なので）。`views.py`、`flow.py`、`playback.py`、テスト、規則の読む先を替える。これで `views.py` が `playback.SPEEDS` を読める。値の写しは作らない。

```
def replay_action(pressed: frozenset) -> str | None   # このtickに行う操作1つ

class ReplayScreen:
    def __init__(self, made: Replay, data) -> None     # Playback を作る。等速の再生、始めのカメラ、HUDなし
    playback: Playback; camera: str; hud: bool         # 読むだけの口
    def step(self, action: str | None) -> None         # 操作1つを行ってから、再生を1 tick進める
    def hold(self) -> bool                             # 外から止める。動いていたか（動いていて、止めたら真）
    def release(self) -> None                          # hold() の前が動いていたなら、同じ速さで続ける
    def view(self, course: CourseMap) -> ReplayView
    def heard(self) -> Sounds | None
```

細目：

1. **操作の選び方** `replay_action()`：順は、戻る → ポーズ（メニュー）→ 決定 → 視点 → 上げる（HUD）→ 上下 → 左右。Enter は「ポーズ」と「決定」、Esc は「ポーズ」と「戻る」の両方に入るので、Enter でメニュー、Esc で抜ける。逆向きの2つが同時なら、その2つは無かったことにする。下げる（A、Y）は、段3に空けておき、何もしない。
2. **割り当て**：決定＝`toggle()`、左右＝`change_speed(∓1)`、上＝`lap_back()`、下＝`lap_ahead()`、視点＝次のカメラ（終わりの次は始めへ）、上げる＝HUDの入り切り。
3. 操作した更新でも、続けて `playback.step()` を1回呼ぶ（画面が替わった更新では、呼ばない）。
4. **メニューを開く**：`hold()`。メニューの操作は、ポーズと同じ `menu_action(…, with_pause=True)`（Enter と START は、選んでいる項目の決定が先に効く。EXIT の上なら、抜ける）。閉じる（RESUME、B）：`release()`。開く前に止まっていたら、止まったまま。4倍で動いていたら、4倍で続く。そのために、`Playback` に、いまの速さのまま動かす口 `resume()` を足す（端で、その先へ進めないなら、止まったまま）。
5. **タブが隠れた**：`Flow.request_pause()` に枝を足す。いちばん上が `replay` で、動いていれば止めて、真を返す（`HiddenTab` は、真なら、その更新の押した瞬間を空にする。いまのまま）。止まっていれば偽。メニューが開いていれば、何もしない（もう止まっている）。こちらの止め方は、`release()` の対象にしない（戻ってから、人が再生を押す）。
6. リプレイの画面の更新は、どれも `held_ticks` に数える（「世界を進めなかった更新」の意味のまま）。`events` は空。

### 4. 画面と表示用の値（`views.py`、`screens.py`、`fixtures.py`）

```
class ReplayView:
    camera: str            # REPLAY_CAMERAS のどれか
    speed: int             # 1 tickに進む量（playback.SPEEDS のどれか）
    paused: bool
    pos_ms: int; length_ms: int    # いまの時刻と、全体の長さ（ミリ秒の整数。0以上、pos_ms <= length_ms）
    lap: int               # いまの周の番号（1から）
    hud: RaceView | None   # HUDを出すときだけ
class ReplayMenuView: cursor     # REPLAY_MENU_ITEMS = (resume, exit)
```

- **再生の帯**：下の中央（x 76、幅154。左下の略図と、右下の速度の間）。下端を y 238 にそろえ、行の数で、上へ伸びる。
  - 1行目：左にカメラの名（`CHASE`、`BUMPER`）、右に速さ（`-2X`、`1/4X`、`1/2X`、`1X`、`2X`、`4X`）。止まっているときは、間に `PAUSE`（選んでいる色）。止まっていても、速さは出す（端で、速さだけが替わるため）。
  - 2行目：`0:12.345 / 1:23.456`（`time_text()`）と、右に `LAP 3`。
  - 進みの棒：高さ2画素、幅いっぱい。`pos_ms ÷ length_ms`。
  - 案内の行：`START/ENTER MENU  X/B EXIT`。止まっているときと、`pos_ms` が3,000より小さい間だけ出す（ふだんは、絵を大きく見せる）。新しい状態を持たず、この2つの値だけで決める。
- **HUD**：`hud` があれば、走行の画面の4つの囲み（周、タイム、略図、速度）を、同じ部品で、帯と一緒に描く。`race_view(moment, course, moment.finished, False)` で作る。WRONG WAY は出さない。
- **`replay_menu`**：ポーズと同じ見た目の囲み。題 `REPLAY`、項目 RESUME と EXIT、その下に、操作の一覧（字は、下のとおり。ほかの所には、覚え方が無いため）：

```
Z/A          PLAY / PAUSE
LEFT/RIGHT   SPEED
UP/DOWN      LAP
C/BACK       CAMERA
S/X          HUD
```

- `EXIT` は、リプレイの下の画面（いまはリザルト）へ戻る。囲みは、下の帯に重ならない高さに置く。
- 見本データに `replay` と `replay_menu`、重ねた組 `replay_with_menu` を足す。極端な値：いちばん長いカメラの名、`1/4X`、止まっている、時刻と長さが出しうる最大、周の数の最大、HUDあり。ふつうの値は、HUDなし、動いている。
- 略図の元（`CourseMap`）は、`Flow` がいま持っている物を使う。リプレイのコースの id と違えば、作り直す（区切り7で、棚から開くときのため。世界が無くても作れること）。

### 5. 映すもの（新しい `cp_core/shown.py`、`flow.py`、`cp_app/app.py`、`cp_app/render.py`）

```
class Shown(NamedTuple):   # 3Dの絵が読む値の、全部。書き換えられない
    car_id: str; pose: CarPose; look: CarLook; view: str（カメラの名）; camera: CameraPose

class Showing:             # カメラの値と、車の形を、定義データから1度だけ作って持つ
    def __init__(self, data) -> None
    def shown(self, world, view: str, turn: float, rolled: float) -> Shown    # world は Sim か Moment
```

- `Flow.shown() -> Shown | None`：いま描く「覆う」画面が、走行なら世界から、リプレイなら `moment()` から、ほかなら None。走行の値は `viewpoint`、`view_turn`、`rolled`、リプレイの値は `ReplayScreen.camera`、`Moment.turn`（DRIFT CAM が OFF なら0）、`Moment.rolled`。どちらも、同じ `Showing.shown()` を通す。
- **リプレイのカメラの名を、`viewpoint` に入れない**（次に選択を決定したときに、保存される）。
- `Scene.draw()` と `Scene.judge()` は、カメラの位置と向き（`CameraPose`）を、計算済みで受け取る：`draw(target, view, eye_pose, car, look, layers=None)`、`judge(shown, rects, view, eye_pose, car, look)`（引数名を `camera` にすると、同じ名のモジュールを隠す）。判定の後に見え方を戻す所（`judge()` の終わりの `show()`）も、渡された `eye_pose` を使う。名 `view` は、描くものの並び（`VIEW_LAYERS`）と、背景を引くためだけに使う。`Scene.pose()` は、画面の状態を持たない所（巡回、テスト）のために残す。
- アプリ：`picture()` と `scene_report()` は、`self.flow.shown()` だけから、3Dの絵の値を取る。`Shot` は `Shown` に替える。`car_pose()` と `car_look()` は無くなる。debug への差し替えは、走行の画面だけ（リプレイでは、出さない）。
- `scene_report()` は、リプレイの画面で終わっても、判定の値を返せること。
- **走行の絵は、1画素も変わらない**こと（道具 run の `digest` が、変える前と同じ。前後の値を報告に書く）。

### 6. 音（`cp_app/app.py`）

- 選び方：世界が進んだ更新 → `AudioModel.step(走行の値)`。進まなかった更新 → `AudioModel.request(self.flow.replay_heard())`。`Flow.replay_heard()` は、リプレイの画面がいちばん上なら `ReplayScreen.heard()`、ほかは None。
- 規則 `audio.md` と `app.py` の注の「世界が進まなかったtickは音なし」を、「世界も、等速の再生も進まなかったtickは」に直す。
- 開いた更新、抜けた更新、メニューを開いた更新、閉じた更新は、音なし。

### 7. テスト

- **画面の状態**：
  - 積み重ね：リザルト → REPLAY → 抜けると、REPLAY を選んだまま。操作設定を閉じると、いまのとおり、始めの項目。
  - 全部の画面（`replay`、`replay_menu` を含む）から、戻るだけで、12回以内に、タイトルか走行へ。
  - 録れていない走り、1秒に満たない走り（前の走りが残っている場合も）では、REPLAY が並ばない。
  - 10個のボタンの、リプレイとメニューでの行き先の表。Enter、Esc の1押しで、1つのことだけが起きる。
  - 6つの速さ × メニューの開け閉めで、位置と速さが変わらず、続きから動く。止まっていたら、止まったまま。
  - `request_pause()`：6つの速さで止まり、真。2度目は偽。メニューを開いた後も、詰まない。
  - 抜けて、もう1度入ると、頭から、等速で始まる。AGAIN で走って終えると、新しい走りが出る。
  - リプレイの間、世界は無い（`session` が None）。`last_replay` は、変わらない。設定も、視点も、保存されない。
- **音**：録った走りの等速の再生で、`replay_heard()` が、毎更新、`Playback` を直に回した値と同じ。開いた、抜けた、メニュー、速さを替えた更新は None（速さを等速へ戻した更新は、値があってよい）。
- **HUD**：再生の、録った全tickで、`ReplayView.hud` が、走行中の `RaceView` と同じ：周の番号、時刻の種類、ベスト、差、終えた周のラップは `==`、いまの周の時間は1 msまで、車の値の幅は設計5.5。`tests/test_playback.py` の走りと比べ方を、使い回してよい。
- **画面の組み立て**（はみ出しの検査は、文字どうししか見ないので、囲みどうしは、ここで見る）：帯、HUDの4つの囲み、メニューの囲みが、極端な値でも、1画素も重ならない。進みの棒の長さ（頭0、途中、終わりで幅いっぱい）。`PAUSE` と案内の行が出る条件の境目（2,999 と 3,000、停止中）。
- **3Dの絵**（新しい `tests/test_replay_picture.py`。描くのは子の Python（画面なしのPyxel）で、違う画素の数をJSONで返し、テストは数だけを見る。場面は、コースごとに1つ組む）：設計6.7の線。指紋の筋書き3本（`replay` の印のある `wall_780`、`lap_2700`、`akane_2400`）の、頭から終わりまで等間隔の30か所（録ったtick）を、後方追従とバンパーで描く。走行の絵は、世界から `Showing.shown()`、再生の絵は、`Moment` から同じ関数で。違う画素が、どれも1.0%以下、筋書きと視点ごとの中央値が0.3%以下。空振りを防ぐ：わざと1 tickずらした姿勢では、`lap_2700` と `akane_2400` の中央値が、0.6%を超える（主の測り：0.9〜1.8%。正しい絵は最大0.64%、中央値0.18%まで）。
- **1回目では、まだ通らない見張り**：`tests/test_flow_scenarios.py` の「`flow_menu` が全部の画面を通る」は、「通らないのは `replay` と `replay_menu` の2つだけ」と名指しで比べる形にし、2回目で元へ戻す（台本は、1回目では触らない）。`tests/test_flow.py` の「押し続けている間は、何も起きない」は、リプレイでは、一時停止にしてから見る。画面の名と重ねた組を字で固定した所（`test_flow.py`、`test_fixtures.py`、`test_screens.py`、`test_tour.py`）は、増えた分だけ足す。
- 守りのテスト（`test_screens.py` と `test_render.py` の、アプリの式を見る件）を、新しい形に直す。見ていることを、弱めない：3Dの絵の値が、1つの口からしか来ないこと、描き直しと判定が、同じ値を使うこと、debug が走行だけに出ること。
- 時間：足すテスト全部で、1つのプロセスで15秒以内。

### 8. 壊す件（`tools/selftest_break.py`）

`-k` で絞る。少なくとも：録れていないのに REPLAY を並べる、抜けた後のカーソルが始めへ戻る、メニューを開いても止まらない、閉じると等速に替わる、タブが隠れても止まらない、Enter が再生と決定の両方に効く、リプレイのカメラが `viewpoint` に入る、DRIFT CAM を見ない、`shown()` が再生でなく古い世界を読む、進みの棒が逆、案内の行が消えない、`request()` へ前の値を渡す（音が鳴り続ける）。`flow.py` と `app.py` を直に差し替える件が、形の変更で当たらなくなる。古い件を直すときは、壊す中身を弱めない。

### 9. 規則、分野

- 新しい規則 `replay-view.md`（当て先：`cp_core/replay_screen.py`、`cp_core/shown.py`、それぞれのテスト）。根の `CLAUDE.md` の「規則ファイルの目次」に、その1行を足す（ほかの行は触らない。足さないと check が落ちる）。
- `flow.md`、`ui.md`、`playback.md`（`resume()`。「まだつながっていない」の文も）、`audio.md`、`render.md`、`scene-judge.md`、`car-look.md` を、いまのコードに合わせる。`playback.py` の `pause()` の注と、`audio_model.py` の頭の、None の説明も。どれも8,000バイトまで（`ui.md`、`audio.md`、`render.md` は残り20バイト未満、`playback.md` は50バイト。古くなった行を直して、増やさない）。
- `tools/verify.py` の分野の表に、足したファイルを入れる。

## 2回目：道具と筋書き（1回目の後に、別に頼む）

- 画面を進める筋書き `flow_replay`（設計6.6）と、`flow_menu` へのリプレイの寄り道。
- 道具 run：終わりの画面を、筋書きの欄 `screen` から引く。結果の `replay`（録った回分の数、回分の要約値、再生位置、速さ、止まっているか、カメラ、HUD）を、アプリの外で直に回した参照と照らす。
- 音の数え（`tools/audio_reference.py`）に、再生の分。
- 処理時間（`PerfMeter`）を、いちばん上の画面の名ごとに分ける。煙テストに `replay` を足し、`play` の終わりにリプレイの出入りを足す。

1回目では、結果に `replay` を足さない。道具 run の「終わりの画面は走行」の確かめも、そのまま。

## 回す検証（1回目）

- 途中：`python3 tools/check.py`、`python3 tools/test.py -k "…"`、`python3 tools/screen_check.py`、`python3 tools/tour.py --only replay` など、触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`、`--plant-only`。
- 最後：`python3 tools/verify.py --all` を1回、`python3 tools/fingerprint.py`（写しが動いていないこと）。壊す検査の全件は回さない（主が回す）。
- 長いコマンドは、`run_in_background` を使わず、時間切れの上限を延ばして待つ。同じ `out/`、`dist/` を使う道具を、同時に回さない。
- `out/tour/` の `replay` と `replay_menu` の絵を、自分の目で見る（字の重なり、読みにくさ）。

## 範囲の外（直さずに報告する）

- 2回目の章のこと。TV、ヘリ、望遠（区切り4）。`.cpr`、保存、シアター、ゴースト、GIF。
- 世界、車、操作補正、コースのふるまい。ふるまいの写し（`tests/snapshots/`）。リプレイの形（`LAYOUT`）。
- `docs/`、`spikes/`、根の `CLAUDE.md`（規則ファイルの目次の1行のほか）。

## 報告に足して書くこと（6番目）

- 走行の絵の `digest` の、前と後。3Dの絵の違いの、筋書きと視点ごとの最大と中央値。
- リプレイの画面の、更新1回と実描画1回の時間（デスクトップ版。走行の画面と並べて）。
- 動いた壊す件の数と、壊す中身を変えたもの。
- 細目のうち、変えたものと理由。使いにくいと感じた操作。
