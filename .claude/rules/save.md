---
paths:
  - "clipping_point/cp_core/storage.py"
  - "clipping_point/cp_app/storage_file.py"
  - "clipping_point/cp_app/storage_web.py"
  - "clipping_point/cp_app/storage_select.py"
  - "tools/web/block_storage.js"
  - "tests/test_storage.py"
  - "tests/test_storage_file.py"
  - "tests/test_storage_web.py"
  - "tests/test_storage_select.py"
---

# 保存（保存の口、保存先、知らせの文）

保存する項目（設定と操作設定）、読み込み、保存の係、いつ書くかは `.claude/rules/options.md`。

## 約束

- 出荷するコードは、保存の口（`cp_core/storage.py` の `SaveStore`）だけを使う。ファイルと `js.localStorage` を、直に触らない。
- 保存の口が封筒（印、形式バージョン、長さ、本体、crc32）を付け、保存先（読む、書く、消す、鍵の一覧）へ渡す。
- 保存先は、メモリ（`cp_core`）、ファイル（`cp_app/storage_file.py`）、localStorage（`cp_app/storage_web.py`）。`cp_core` に、ファイルと os を持ち込まない。
- 失敗は `StorageError` かその子で返す。壊れた値は `CorruptError`、書けないは `StorageFull`、新しい形式バージョンの値がある鍵への書き込みは `NewerVersionError`。
- 新しい形式バージョンの値を上書きしない守りは、`SaveStore.put` に置く。読み込みの結果の「書いてよいか」は、保存の係のための値で、守りではない。
- ブラウザ版は、起動時に試し書きをする。容量超過のほかの例外か、localStorage が無ければ、メモリへ切り替えて知らせを出す。容量超過なら、localStorage のまま使う。
- デスクトップ版は、どの起動でも `CP_SAVE_DIR`（絶対パス）を読む。無ければメモリ。相対パスは `ValueError`。
- `storage_file`、`storage_web`、`storage_select` は、pyxel と js をimportしない。js と環境の辞書は、引数で受ける。
- 知らせの文は、全部 `cp_core/storage.py` の定数に置く。一度に出すのは、多くて1つ（保存先の切り替えが先）。
- ふつうの保存の名前空間は `main`。試験用データを重ねている間は `pack_<名>`（`GameData.save_namespace`。決まりは `.claude/rules/packs.md`）。アプリは、保存の口（`App.store`）を1つだけ作り、読むのも書くのも、そこを通す。保存の往復の名前空間は、変えない。
- デスクトップ版の置き場は、いまのまま（`CP_SAVE_DIR` があるときだけ）。見直す時は、段4。

## 値を読む口

- 封筒の形、鍵に使える字と長さ、知らせの文（`NOTICES`）：`cp_core/storage.py` の頭の定数
- 保存先の名（`localstorage`、`file`、`memory`）と環境変数の名：`cp_app/storage_select.py`
- localStorage での鍵の頭（`clippingpoint/`）と、実測した見え方：`cp_app/storage_web.py` の頭の注
- 結果に出す値（`storage` の `backend`、`ok`、`notice`、`detail`）：`cp_app/app.py` の `storage_report()`。`notice` は、表示用の値から取る（知らせを持つのは、メニューの画面だけ。走行で終わると、空）
- 結果に出す名前空間（`data` の `namespace`）：`cp_app/app.py` の `data_report()`。設定を読んだ保存の口（`SaveStore.namespace`）から取る

## Xを足したらYも

- 知らせの文を足したら、`NOTICES` に足す（見本データとテストが、そこから引く）。
- 保存先を足したら、4つの口（`BACKEND_METHODS`）を持たせ、`tests/test_profile.py` の `backends()` に足す。

## テストと道具

- テスト：`test_storage.py`（封筒、鍵、容量超過、退避、`put` の守り、知らせの文）、`test_storage_file.py`、`test_storage_web.py` と `test_storage_select.py`（偽の js）。3つの保存先での往復は `test_profile.py`。
- 道具 run：置き場（`out/run/saves`）を渡し、書かれたファイルを自分で読んで、往復の見本と、ふつうの保存にあるはずの値を照らす（`options.md`）。読む関数のテストは `tests/test_run_tool.py`。
- 道具 web-smoke の筋書き `probe`（localStorage の、往復の2つの鍵の値を、道具が自分で読む）、`storage_blocked`（`block_storage.js` で、触れると例外にする。タイトルのまま終わり、知らせを見る）、`shipped`（ふつうの起動の後の localStorage に、`clippingpoint/` の鍵が1つも無い。試し書きの鍵も残さない）。

## 落とし穴

- localStorage の無い鍵は、`None` でなく `jsnull`。文字列でなければ「無い」と読む。
- 容量超過は `JsException` で、`name` が `QuotaExceededError`（`js_name` は無い）。
- 保存先に触れたときの例外は、型も名も決まらない（実測は `storage_web.py` の頭の注）。切り替えの判定は、容量超過かどうかだけを見る。
- 読みで例外にすると、退避のための読みも例外になる。base64 として読めない値は、バイト列で返し、封筒の検査に任せる。
- 再読み込みをまたいで保存が残り、次の起動がその値を使うことは、web-smoke の `options`（`options.md`）。ブラウザのプロセスを終えて、開き直しても残ることは、段1 区切り11で、主が1度、手で確かめた（道具では見ない）。人の手元のブラウザでは、試走で見る。
