---
paths:
  - "tools/fingerprint.py"
  - "tools/input_script_drive.json"
  - "tools/input_script_wall.json"
  - "tools/claude/make_drive_scripts.py"
  - "tests/test_fingerprint.py"
---

# 指紋、台本、走行の下限（世界のふるまいの見張り）

世界と、世界の要約（指紋）の形は `.claude/rules/sim-core.md`。

## 約束

- 指紋の写し（`tests/snapshots/fingerprint.json`）を取り直す口は `python3 tools/fingerprint.py --update` だけ。単独のコミットで、理由を添える。合否は要約だけで決め、環境の値の違いは `env=changed` と出すだけ。
- 筋書きの走行の下限（`Scenario.floors`）は、要約の値だけで判定する（`floor_problems()`）。満たさなければ、写しと同じでも1。`--update` は、何も書かずに1。
- 走る台本と壁の台本は、入力だけを持つ。作るのは `tools/claude/make_drive_scripts.py`（道具とテストは、読まない）。

## 値を読む口

- 台本から計算した参照と、道具の世界：`tools/input_reference.py` の `sim_summary()`、`make_sim()`。車、コース、走らせ方の既定（`tool_start()`）も、そこ。筋書きの値は `Scenario.start`。道具 run が写しと照らすのは、台本、tick数、開始の指定が、筋書きと同じ回だけ
- 指紋の筋書き：`tools/fingerprint.py` の `SCENARIOS`

## Xを足したらYも

- 台本が成り立たなくなったら（走行の下限を満たさない）、補助で作り直し、下限と、指紋の写しを置き直す。

## テストと道具

- 守りのテスト `tests/test_fingerprint.py`：指紋の写しと同じ。1 tick、入力1つ、種の違いを拾う。走行の下限。`PYTHONHASHSEED` を変えた別プロセスで、要約が同じ。
- 道具 `python3 tools/fingerprint.py`：指紋、走行の下限、保存する項目の一覧を照らす。写しが無ければ2。
- 道具 `python3 tools/run.py`：世界のtick、世界の要約（参照、指紋の写し、走行の下限）、世界が使った開始の指定（`sim_ids`）、実描画の回数を、画面なしで照らす。全体の検証の `run-drive` と `run-wall` が、走る台本と壁の台本を通す。

## 落とし穴

- 参照（`sim_summary()`）は、いまのコードとデータで計算し直すので、世界の式や車の値を変えても落ちない。変化を拾うのは、指紋の写し。
- 止まったままの筋書きでは、何を変えても、車の項目が動かない。式の変化を拾うのは、走る台本と壁の台本の筋書き。
