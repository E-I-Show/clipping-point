---
paths:
  - "testpacks/**"
  - "clipping_point/cp_core/datadefs.py"
  - "clipping_point/cp_app/data_files.py"
  - "tests/test_datadefs.py"
  - "tests/test_data_files.py"
---

# 試験用データ（testpacks/）と、重ね方

読み込み検査と、表の定義は `.claude/rules/data.md`。

## 約束

- 試験用データは、リポジトリの根の `testpacks/<名>/` に、同じ相対の名で置く。`clipping_point/` の下に置かない（出荷物に入る）。頭の `_notes` に、試験用データであることと、出荷物に入らないことを書く。
- 重ね方：1ファイル1表は、`id` が同じ項目を差し替え、新しい `id` を末尾に足す。1ファイル1項目は、同じ名のファイルで差し替え、新しい名で足す。重ねた結果を、同じ読み込み検査に通す。頭の形が合わないファイルは、重ねない。
- 重ねる口は、デスクトップ版の環境変数 `CP_DATA_PACK=<名>`（1つだけ。`id` と同じ字で、43字まで）。ブラウザ版は読まない。置き場が無い、空、名の字が違う、は `ValueError`。
- 重ねている間、ふつうの保存の名前空間は `pack_<名>`（`GameData.save_namespace`）。アプリは、これを、設定を読む保存の口へ渡す。

## 値を読む口

- 置き場と環境変数の名：`data_files.py` の `DATA_DIR`、`PACKS_ROOT`、`PACK_ENV`

## Xを足したらYも

- 試験用データを足したら、`python3 tools/check.py --only data` で、重ねて読めることを見る。

## テストと道具

- 道具 `python3 tools/run.py [--pack 名]`：結果の `data` を、道具が自分で数えた件数と照らす。`--pack` は、重ねる口と、保存の名前空間の切り替えを通す（全体の検証の `run-pack`）。

## 落とし穴

- 起動時と、既定のまま決定した回では、設定を書かない。保存の口へ名前空間を渡し忘れても、保存のファイルでは分からない（結果の `namespace` と、守りのテストで見る。ファイルで分かるのは、値を替える、画面を進める筋書き（`flow_drive`、`flow_replay`、`flow_menu`）を、`run.py --scenario 名 --pack 名` で回したとき）。
