---
paths:
  - "tools/**"
  - "tests/test_arch_guard.py"
  - "tests/test_rules_guard.py"
  - "tests/test_canon_guard.py"
  - "tests/test_export_inspect.py"
  - "tests/test_claude_tools.py"
  - "tests/test_run_tool.py"
  - "tests/test_check_tool.py"
  - "tests/test_data_reference.py"
  - "tests/test_test_tool.py"
---

# 検証の道具（tools/）の、共通の決まり

全体の検証（verify）と、道具をわざと壊す道具（selftest-break）は `.claude/rules/verify.md`。運転役と、周回の道具 drive は `drive.md`。

## 約束

- 終了コードは全道具でそろえる。0＝合格、1＝問題あり、2＝回り切れない・何も調べていない。2を合格として扱わない。
- 最後に件数つきの1行を `_common.finish()` で出す（`<道具>: OK|FAILED|INCOMPLETE 名=値 …`）。調べた件数が0なら2にする。
- 出力先は `out/`、ビルドは `dist/`。パスは `_common` の絶対パスを使い、作業ディレクトリに頼らない。
- Pyxelを通す確かめは別プロセスで回す。道具自身と pytest のプロセスに pyxel を読み込ませない。
- 道具は1本ずつ回す。`out/` と `dist/` を取り合うため。
- 道具 test は、テストのファイルを組に分け、組ごとの pytest を同時に回す（`--jobs N`）。テストは、`tmp_path` の外へ書かない（組どうしが取り合う）。1組でも、報告が無い、時間切れ、0件、数が合わないなら、合格にしない。
- 層の分離は、ソースをASTで解析して許可した一覧と照らす。実行時のimportの見張りには頼らない。
- 正本の要約値の写しを取り直す口は `tools/claude/canon_digest.py --update` だけ。check と見張りには付けない。

## 値を読む口

- パス、終了コード、子プロセスの回し方：`tools/_common.py`
- 仮の上限（HTMLの大きさ、規則ファイルの大きさ、実描画の回数の幅、全体の検証を絞り始める目安）：`tools/budgets.json`。`web_` で始まる値（ブラウザ版の煙テストの線）の読み方は `.claude/rules/web-smoke.md`、`scene_` で始まる値（3Dの絵の判定）は `scene-judge.md`、`drive_` で始まる値（運転役の周回）は `drive.md`、`audio_` と `web_tab_` で始まる値（録った音と、タブが隠れた形）は `audio.md`
- 純Pythonの層で使ってよいimportの一覧：`tools/arch_check.py` の `STDLIB_ALLOWED` と `LAYER_ALLOWED`。使えない名（`open`、`hash`、`eval` など）：`BANNED_NAMES`
- テストの件数の下限：`tests/count_floor.txt`（増えたら自動で上がる。下げるのは `tools/test.py --update-floor`）
- アプリの口の環境変数（`CP_SMOKE`、`CP_SMOKE_TICKS`、`CP_SMOKE_DRIVER`、`CP_SMOKE_SCRIPT`、`CP_SMOKE_START`、`CP_SAVE_DIR`、`CP_DATA_PACK`）：`clipping_point/cp_app/app.py` の頭の注。外から入ったものは、子プロセスへ渡さない（`_common.py` の `APP_ENV_PREFIXES`）
- 道具が世界を回すときの、車、コース、走らせ方：`tools/input_reference.py` の `tool_start()` の1か所。アプリへは、開始の指定として渡す（決まりは `controls.md`）
- 道具が、定義データを自分で数える所と、結果の `data` の確かめ：`tools/data_reference.py`（決まりは `.claude/rules/data.md`）

## Xを足したらYも

- 検査や失敗の条件を足したら、`tools/selftest_break.py` に壊す件を足す。
- 道具を足したら、根の `CLAUDE.md` の「コマンド」の表と、`tools/verify.py` の `STEPS`（全体の検証に入れる道具）に足す。
- 純Pythonの層で新しい標準ライブラリを使うときは、許可した一覧に理由つきで足す。ファイル、環境、時刻、乱数に届くもの（os、pathlib、io）は、使う所を1つに絞り、os は使う属性も縛る。
- 出荷物に新しい種類のファイルを入れるときは、`tools/export.py` の `SHIP_SUFFIXES` に足す。

## テストと道具

- 守りのテスト `tests/test_arch_guard.py`、`tests/test_rules_guard.py`、`tests/test_canon_guard.py`：見張りが崩れを拾うことと、いまのリポジトリが見張りを通ること。
- テスト `tests/test_export_inspect.py`：配布物の検査の関数（入ってはいけないもの、HTML内のデータの一致）。
- テスト `tests/test_run_tool.py`：道具 run が、保存のファイルを自分で読む関数（往復の見本と同じ、違う値、違う形式バージョン、壊れた封筒、無い。ふつうの保存の名前空間に、あるはずのものだけがあること）。
- テスト `tests/test_check_tool.py`（check の data の節（件数は、調べた組の数）と、versions の節（`tools/data_versions.py`。写しが無いか、定義データが読めなければ、件数0で2））、`tests/test_data_reference.py`（道具が数える所、結果の `data` の確かめ）、`tests/test_test_tool.py`（道具 test の、組の分け方と、結果のまとめ方。重いファイルの並び `HEAVY` の名が、実在すること）。
- テスト `tests/test_claude_tools.py`：作業の補助（`tools/claude/`）。控えの差し込み、レビューの集計の未評価、週の使用率の線、設定と型（`.claude/`）の見張り。使い方は `tools/claude/README.md`。

## 落とし穴

- `pyxel.quit()` は常に終了コード0で終わる。終了コードだけで合格にせず、全tickの後に書く結果ファイルを見る。
- pytest は、全件スキップ、`-k` の片方の語の打ち間違い、スレッドの中だけの例外を合格で通す。必ず `tools/test.py` を通す。
- 画面なしでもPyxelは実時間で待つ。速い確かめは自前のループ（`run.py` の既定）、本番と同じ経路は `run.py --realtime`。
- `pyxel package` は対象ディレクトリの中身をほぼ全部入れる。`clipping_point/` にテスト、文書、道具を置かない。
