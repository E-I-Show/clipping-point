---
paths:
  - "clipping_point/cp_core/input_frame.py"
  - "clipping_point/cp_core/input_script.py"
  - "clipping_point/cp_app/input_pyxel.py"
  - "clipping_point/cp_app/input_web.py"
  - "clipping_point/cp_app/input_trace.py"
  - "tools/input_reference.py"
  - "tools/input_script_menu.json"
  - "tools/input_script_smoke.json"
  - "tools/input_script_world.json"
  - "tools/web/fake_gamepad.js"
  - "tests/test_input_frame.py"
  - "tests/test_input_script.py"
  - "tests/test_input_pyxel.py"
  - "tests/test_input_web.py"
  - "tests/test_input_trace.py"
---

# 入力の取り込み（入力フレーム、台本、入力アダプタ、直読み）

遊びの除去、応答カーブ、扱いの決めを含む操作補正は `.claude/rules/controls.md`。

## 約束

- 入力フレームは、1 tickに1度だけ作る。台本があれば台本から、無ければ入力アダプタから。台本のときは、入力アダプタも直読みも呼ばない。
- 舵は左が正。Pyxelの左スティックの軸（右が正）は、入力アダプタで符号を反転する。
- 入力フレームは、アナログ値（小数）とデジタル値（整数）を並べて持つ。どちらを使うかは、操作補正（`cp_core/controls.py`）が決める。
- 入力アダプタは、値の範囲をそろえるだけ。遊びの除去と応答カーブは入れない。例外：スワイプの値があるtickは、十字キーと、舵のデジタル値を捨てる（`touch.md`）。
- 「押した瞬間」は、入力アダプタが `btnp`（引数なし）で読み、台本は区間の頭で導く。受ける側（世界、画面の状態）は、押した瞬間だけを見て動く。「押している」の立ち上がりを、自分では見ない。
- アナログ値は、bool でない整数も受けて小数に直す。デジタル値は、bool と小数を受けない。
- 比較は、量子化した整数で行う（アナログ値は千分率。丸めの前の計算は、掛け算と割り算だけ）。
- `input_pyxel`、`input_web`、`input_trace` は、pyxel と js をimportしない。引数で受け、偽の実装でテストする。
- ペダルの割り当て（`cp_core/options.py` の `PEDALS`）は、`PyxelInput.read()` の `pedals` で受ける。変わるのは、アナログ値を読む軸だけ：`trigger` は両トリガー、`button` は読まない（0）、`r_stick` は右スティックの上がアクセル、下がブレーキ。割り当てから外れた軸は読まない。キーと A、B は、どの割り当てでもデジタル値。遊びは、ここに入れない。
- 直読みは `trigger` のときだけ。呼ぶかは、アプリ（`app.py` の `read_frame()`）が決める。ほかの割り当てで `direct` を渡したら `ValueError`。
- ブラウザ版で直読みができたtickは、Pyxel経由のトリガーを読まない。直読みは、最初の空でないコントローラーの枠だけを見る。
- 直読みは、例外を捕まえたら、印の付いた警告を出す。煙テストは、どの筋書きでも、この警告が0件であることを見る。
- 台本は、入力フレームをそのまま差し込む。Pyxelの `set_btn` での注入は作らない。

## 値を読む口

- ボタンの名とビットの順、量子化の並び、畳み込み：`cp_core/input_frame.py` の `BUTTONS`、`QUANTIZED_FIELDS`、`quantize()`、`fold()`
- 台本の形：`cp_core/input_script.py` の頭の注。道具の台本（画面を進める筋書きの2本は `flow.md`）：`tools/input_script_world.json`（世界用。ボタンは、変速の2つだけ。道具 run の既定と、指紋）、`tools/input_script_menu.json`（決定を2度押すだけ。`run --app-default`）、`tools/input_script_smoke.json`（10個のボタンの全部。web-smoke の `script`）。アプリは、台本を、更新の数で引く（世界のtickではない。止まっている間も、進む）
- 開発用のキー（`debug` の表示の切り替え。F2）：`PyxelInput.debug_pressed()`。入力フレームに入れず、読んだ回数にも数えない。台本のときは、読まない
- キーの割り当て（Pyxelの定数の名前）：`cp_app/input_pyxel.py` の表。元は、正本の操作の表
- 直読みの警告の印：`cp_app/input_web.py` の `WARN_MARK`
- 入力の跡の形と戻し方：`cp_app/input_trace.py` の頭の注と `expand()`
- 台本からの参照（世界の要約、tickごとの値）と、道具が使う開始の指定（`tool_options()`、`tool_start()`、`app_start()`、`start_problem()`。決まりは `controls.md`）：`tools/input_reference.py`
- 偽のコントローラーの予定と、判定に使う値：`tools/web_smoke.py` の `PAD_STAGES`、`STICK_STAGES`。予定の区間の長さと、判定しないtick数は `tools/budgets.json`
- 結果に出す入力の値（`input_source`、`adapter_reads`、`direct_reads`、`swipe_ticks`）：`cp_app/app.py` の `input_report()`。読んだ回数は、台本なら0、入力アダプタなら回したtickと同じ（直読みは、`trigger` のとき）

## Xを足したらYも

- ボタンを足したら、`BUTTONS` の末尾、`input_pyxel.py` の `BUTTON_KEYS`、道具の台本（`input_script_smoke.json`）、`tests/test_input_pyxel.py` の `ONE_KEY` に足す。
- 入力フレームに値を足したら、`QUANTIZED_FIELDS`、`quantize()`、台本の `VALUE_KEYS`、`debug` の画面、道具の台本に足す。
- キーの割り当てを変えたら、`ONE_KEY` を直す。正本の操作の表と違えるなら、改訂案を起こす。
- ペダルの割り当てを足したら、`PEDALS`、`read()`、`tests/test_input_pyxel.py` の `AXES_READ`（読む軸の集まり）に足す。
- 偽のコントローラーの予定を変えたら、`PAD_STAGES` の `expect` を、実測して置き直す。

## テストと道具

- テスト `tests/test_input_frame.py`、`test_input_script.py`、`test_input_pyxel.py`、`test_input_web.py`、`test_input_trace.py`：型と範囲、押した瞬間の導き方、キーとペダルの割り当て、トリガーの3通り、空のコントローラーの枠、打ち切り。
- 道具 `python3 tools/run.py`：台本を渡して回し、世界の要約を参照と照らす。`--realtime` は、入力アダプタを実物のPyxelで毎tick呼ぶ。
- 道具 web-smoke の筋書き `script`、`gamepad`、`r_stick`（右スティックで踏んで、止める）：ブラウザ版で、台本と偽のコントローラーの値が、世界へ届くこと。

## 落とし穴

- 軸のキーを `btn` で、ボタンのキーを `btnv` で読むと、Pyxelの中で落ちる。
- 空のコントローラーの枠は、ブラウザ版のPythonでは `None` でなく `jsnull`（型の名が `JsNull`）。属性を読むと `AttributeError`。`undefined` は `None`。
- JavaScriptを通った `1.0` は、Pythonでは整数の `1` で届く。
- ブラウザ版のトリガーは、Pyxel経由では0か最大かの2値。標準でない並びのコントローラーでも同じ。
- 直読みをしない割り当てでは、つながるまで、だれも `getGamepads` を呼ばない。偽のコントローラーは、接続の区間から始める。
- ブラウザ版のランタイムは、接続の後の最初の軸の変化を、Pyxelへ届けない。偽のコントローラーは、先に軸をわずかに動かす。
- 偽のコントローラーには、Gamepad APIの形を全部持たせる。欠けると、ランタイムが落ちる。
- 切断すると、Pyxel経由の値は、次のtickで0へ戻る。
- コントローラーを1台だけつないだときは、どのコントローラーの枠に入っても、直読みとPyxel経由が同じ機器を見る（偽のコントローラーを2番目の枠に置いた実測）。2台以上つないだときは、確かめていない。
