---
paths:
  - "clipping_point/cp_ui/**"
  - "clipping_point/cp_app/canvas_pyxel.py"
  - "clipping_point/cp_app/tour.py"
  - "tools/screen_check.py"
  - "tests/test_canvas.py"
  - "tests/test_screens.py"
  - "tests/test_ui_check.py"
  - "tests/test_fixtures.py"
  - "tests/test_digits.py"
  - "tests/test_screen_tools.py"
---

# 2Dの描画（cp_ui、描画命令の実行、はみ出しの検査、見本データ）

画面の状態と、巡回は `.claude/rules/flow.md`。

## 約束

- 2Dの描画は必ず `cp_ui.canvas.Canvas` の描画命令を通す。Pyxelの描画関数を直に呼ばない。
- 画面は `(canvas, 表示用の値)` を受ける関数。`cp_ui/screens.py` に置き、`SCREENS` に登録する。`cp_app` は、画面の状態（`cp_core/flow.py`）の名で引いて呼ぶだけ。
- 表示用の値は、画面ごとの、書き換えられない dataclass。型は、全部 `cp_core/views.py`。省ける項目を作らない（渡し忘れると、作る時に落ちる）。
- `Canvas` は描画命令を呼ばれた順にためるだけ。命令は色を含めて持つ。描くのは `cp_app.canvas_pyxel.execute()`。
- パネル、一覧の行、HUDのまとまりは、囲み（`with canvas.box(名, x, y, w, h):`）にする。囲みは何も描かず、入れ子にできる。
- `cp_ui` は pyxel、js、`cp_app`、`random`、`time` をimportしない。`cp_core` は呼んでよい。
- 座標、大きさ、色の番号は整数。小数と bool は `TypeError`。引数の並びは、Pyxelの同名の関数と同じ。
- 画面に出す文字は、印字できるASCII（文字の番号が32〜126）と改行だけ。
- メニューの画面（`title`、`select`、`result`）は、黒の上に、上の題の帯、縦に並ぶ項目、下の案内の帯。`pause` は、走行の絵の中央に重ねる暗い囲み。選んでいる行は、背景の帯と `>` の印の両方で示す（色だけに頼らない）。
- 知らせの1行は、メニューの3つの画面の表示用の値の `notice`（無ければ空の文字列）。空でないときだけ、囲み `notice` を、案内の帯の上に作る（収まるのは78字まで）。文は `cp_core/storage.py` の `NOTICES`（`save.md`）。
- `race` は、周、タイム、ベストの1行だけ（HUDは、段1の「HUD」の区切りで作る）。無効の周は、タイムの色だけを変える。時刻の字を作るのは `time_text()` の1つ。
- `debug` は、開発用の重ねる表示。世界があるときだけ、いちばん上に重ねる。切り替えは F2 キー（`input.md`）。
  - 車の値の2行（`CarView`）：整数、文字列、真偽だけ（速度は km/h、位置は 0.1 m 刻み、後退のギアは −1）。世界から作るのは `views.car_view()`。描く側で、小数を丸めない。
  - 処理時間の2行（`PerfView`）：0.1 刻みの整数か None（「-」と出す）。作るのは `cp_app/perf.py` の `view_of()`（桁いっぱいで頭打ち。桁は `MS_DIGITS` など）。
- 3Dの絵に重ねる `race` と `debug` は、画面の中ほどを隠さない。空けておくのは、y が44〜170の全幅と、170〜190の真ん中（x が68〜252）。下の帯の両肩だけが、170まで上がってよい（右の `speed` と、左の `marks`。`tests/test_screens.py` の `SHOULDERS`）。文字の後ろに、囲みごとに、暗い矩形を敷く。色の番号は、役割の名（`cp_core/palette.py`）で引く。
- 大きい数字（速度とギア。囲み `speed`）は、`cp_ui/digits.py` の `big_text()` で、矩形として描く。字は0〜9、R、N、-（無い字は `ValueError`）。右にそろえるときは `big_text_width()`。値は、車の値の1行目と同じ。
- 作動の印（ABS、TCS、CNTR。囲み `marks`）は、直近の指令（`Sim.command`）から。1つも無ければ、囲みも作らない。
- `cp_app/canvas_pyxel.py` と `cp_app/tour.py` は pyxel をimportしない。描く先とPyxelは引数で受ける。

## 値を読む口

- 画面と文字の大きさ：`cp_ui/canvas.py` の `SCREEN_W`、`SCREEN_H`、`FONT_W`、`FONT_H`、`text_size()`（インクの箱）
- 描画命令（`text`、`rect`、`rectb`、`line`）：`Canvas.commands`。種類は `kind`、矩形は `bounds`、囲みの番号は `box`（−1 は画面）。囲みは `Canvas.boxes`
- はみ出しの種類：`cp_ui/check.py` の `KINDS`。数えるのは `find_violations()`
- 見本データ：`cp_ui/fixtures.py` の `VARIANTS`、`build()`
- 文字と色：`cp_ui/screens.py` の `TITLE` と `COL_` で始まる定数。字は `time_text()`、`car_lines()`、`perf_lines()`。置き場は `RACE_BOX`、`PAUSE_BOX`、`SPEED_BOX`

## Xを足したらYも

- 描画命令の種類を足したら、`cp_ui/canvas.py`（クラス、`bounds`、`Canvas` の口）、`cp_app/canvas_pyxel.py`、`tests/test_canvas.py`、`tests/test_tour.py` の偽の画像に足し、どれかの画面で使う（使わない種類は、実物の画素と照らされない）。
- 画面を足したら、`cp_core/flow.py`（`FLOW_SCREENS`、`view()`）、`cp_core/views.py`（表示用の値の型）、`cp_ui/screens.py`（関数、`SCREENS`）、`cp_ui/fixtures.py`（`BUILDERS`。2つの変種）、テストに足す。`screen_check.py --only 名` と `tour.py --only 名` を回し、画像を見る。
- はみ出しの種類か、巡回の判定を足したら、`tools/selftest_break.py` に壊す件を足す。

## テストと道具

- テスト：`test_canvas.py`（命令、囲み、文字の大きさ、ずらし）、`test_digits.py`（点の表、幅、無い字）、`test_ui_check.py`（6種類、端に接する矩形、入れ子）、`test_screens.py` と `test_fixtures.py`（全画面×全変種が、はみ出し無し。突き合わせ）。
- 突き合わせ：ロジックの画面の名、`SCREENS` の鍵、見本データのある画面が、同じ集まり。
- 守りのテスト（`tests/test_screens.py` の `test_screens_app_…`。`app.py` のソースを読む。道具からは見えない配線）：`view()` の並びの全部を、下から順に描き、`debug` は、世界があるときだけ、その上。`debug` へ渡るのが、画面の状態へ渡したのと同じ入力フレーム（離すまで0を掛ける前のもの）、`flow.session` の車の値、処理時間の輪の値であること。結果の知らせは、表示用の値から取ること。
- 車が走る筋書きと壁の筋書きの全tickで、`race` と `debug` を組み立てられること（後退、芝、壁）は、`tests/test_screens.py` と `tests/test_flow.py`、手順 `run-drive`、`run-akane`、`run-wall`（`debug` は、既定で出る）。
- 道具 `python3 tools/screen_check.py [--only 名]`：全画面×全変種を、Pyxelなしで組み立て、はみ出しを数える。
- 道具 `python3 tools/run.py`：アプリが描く道（`app.py` の `render()`）の、2Dの描画命令の矩形の内の画素を見る（確かめ `back_ink`）。
- 道具 `python3 tools/test.py`：`cp_app` の2つのモジュールが pyxel を読み込むと、`reason=pyxel_loaded` で落ちる。

## 落とし穴

- 内蔵フォントは、印字できるASCIIのほかの文字を描かない。エラーにもならない。
- screen-check は、文字の大きさの計算を間違えても通る。実物の画素と照らすのは tour。
- 極端な値でだけ起きるはみ出しがある。両方の変種で回す。
- `with` を付けずに `canvas.box()` を呼ぶと、囲みは開かれない。はみ出しの検査が `box_not_entered` で数える。
- 画像（`blt`）、文字数の上限は、まだ無い。
- 上の帯の2つの囲みは、横に並ぶ。文字を長くすると、隣の文字と重なる（`selftest_break.py` の、文字を長くする件は、この幅に頼る）。
