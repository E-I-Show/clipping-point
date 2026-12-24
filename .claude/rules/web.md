---
paths:
  - "clipping_point/cp_app/web_bridge.py"
  - "tools/web/**"
  - "tests/test_web_bridge.py"
---

# ブラウザ連携、ブラウザの実行役、ランタイムの写し

煙テストの筋書きと線は `.claude/rules/web-smoke.md`。

## 約束

- ランタイムへの要求は、ランタイムの写し（`.cache/pyxel_web/mirror/`）へ差し替える。そこに無いファイルへの要求と、その外への要求は、通さずに失敗にする。
- ランタイムの写しの取得元は、GitHubのPyxelリポジトリ（v3.0.1）とnpmのPyodide 314.0.7だけ。kitao.dev と cdn.jsdelivr.net には触れない。`tools/web/SHA256SUMS` と照合する。
- 合否を決めるのは `tools/web_smoke.py`。ブラウザの実行役（`tools/web/webrun.js`）は、起きたことを集めてJSONに書くだけ。ページが返らなくても、集めた分を書いてから終わる。
- 読み直して、2度目の起動を見るときは `webrun.js` の `--reload-init-script`。同じ文脈（localStorage が残る）で、差し込むのは2度目だけ。1度目の値は、結果の `first`。
- `web_bridge.py` は pyxel を読み込まない。ブラウザの機能（js のモジュール）は引数で受ける。js をimportするのは `browser_js()` の中、`pyodide.ffi` は `HiddenTab.watch()` の中だけ。
- タブが隠れた合図は、`web_bridge.py` の `HiddenTab` の1か所で受ける。ブラウザへ渡した関数の包み（プロキシ）は、持ち続ける（消えると、呼ばれない）。決まりは `audio.md`。
- 外から渡す値が無ければ、普通に起動する。形が違えば `ValueError`。
- ブラウザ版では `sys.exit` と `pyxel.quit` を呼ばない。結果を出した後も動き続ける。

## 値を読む口

- 外から渡す値の名前と形（`window.CP_PROBE = {ticks, warmup_ticks, script, trace_max, start}`。`start` は開始の指定で、形は `cp_core/options.py`。省けば、タイトルから始まる。世界は無く、走行へは、画面の操作で進む）、tick の印、結果の行の頭、完了の合図：`cp_app/web_bridge.py` の `PROBE_NAME`、`PROBE_KEYS`、`TICK_NAME`、`RESULT_MARK`、`DONE_MARK`。道具もここから読む。
- ランタイムの版、置き場、取得元：`tools/web/fetch_runtime.py` の頭の定数。置き場と取得の関数は、`main()` の引数で替えられる。
- 失敗の種類：`tools/web_smoke.py` の `FAILURE_KINDS`（`webrun.js` の頭の注と同じ）

## Xを足したらYも

- `webrun.js` に失敗の種類を足したら、`FAILURE_KINDS` に足す（足さないと `other_failure` で落ちる）。
- `webrun.js` でページに問い合わせる所を足したら、時間切れつきの口（`ask`、`within`）を通す。
- 外から渡す値に項目を足したら、`web_bridge.py` の `PROBE_KEYS` と `read_probe()`、`tests/test_web_bridge.py` に足す。
- ランタイムの版を上げたら、`fetch_runtime.py` の版の定数、`SHA256SUMS`、`requirements-dev.txt` をそろえる。
- ブラウザでしか動かないモジュール（入力の直読み、保存先、ファイルの受け渡し）も、js は引数で受け、偽の実装でテストする。

## テストと道具

- テスト `tests/test_web_bridge.py`：値がある、値が無い、形が違う、js が無い（デスクトップ版）、タブが隠れた合図（ポーズ、旗、カーソル）。偽の js を渡す。
- 道具 `python3 tools/web/fetch_runtime.py [--check]`：ランタイムの写しの取得と照合。`bash tools/setup_env.sh` が呼ぶ。

## 落とし穴

- ブラウザ版では、Pythonの例外は画面の表示になるだけで、ページは落ちない。完了の合図と、エラー表示が無いことの両方を見る。定義データの読み込み検査の例外（起動時）も、エラー表示で拾う。
- ブラウザ版でPythonが抜けないループに入ると、ページへの問い合わせ（`page.evaluate`）が返らなくなる。時間切れを付けずに待たない。
- ランタイムは、開始のクリックより前に読み込まれる。クリックするまで、アプリは動かない（音のため）。
- 画面（canvas）はWebGLで、ページの中からは画素を読めない。スクリーンショットの画素を数える。
- JavaScriptの undefined と null は、Pyodideでは別々の物になる。値は `JSON.stringify` で文字列にしてから受け取る。
- 取得の途中で切れた接続は `http.client.IncompleteRead` になる。`OSError` の子ではない。
