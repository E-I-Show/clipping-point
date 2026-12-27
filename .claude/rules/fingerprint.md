---
paths:
  - "tools/fingerprint.py"
  - "tools/replay_snapshot.py"
  - "tests/test_fingerprint.py"
---

# 指紋、筋書き、走行の下限（世界のふるまいの見張り）と、録ったリプレイの写し

録る係と、回分の形は `.claude/rules/replay.md`。世界と、世界の要約（指紋）の形は `.claude/rules/sim-core.md`。筋書きの台本を作る所（組、`script_of()`、壁とMTの手順）は `drive.md`。

## 約束

- 指紋の写し（`tests/snapshots/fingerprint.json`）を取り直す口は `python3 tools/fingerprint.py --update` だけ。単独のコミットで、理由を添える。合否は要約だけで決め、環境の値の違いは `env=changed` と出すだけ。
- `--update` は、写しを4つ書く：指紋の写し、保存する項目の一覧の写し（`options.md`）、録ったリプレイの写し（`tests/snapshots/replay.json`）、データの版の写し（`tests/snapshots/data_versions.json`。`data.md`）。最後の1つは、ふるまいの写しではない：定義データの変更と、同じコミットに入れてよく、照らすのは道具 check。
- 走りに効く値が変わったのに、データの版が上がっていないか、リプレイの形の表（`replay.LAYOUT`）が変わったのに、形式バージョン（`replay.FORMAT`）が上がっていなければ、`--update` は、4つとも書かずに1（`reason=version_not_raised`。`versions=` は、上げ忘れている版の数）。
- 録ったリプレイの写しは、筋書き3本（`Scenario.replay` が真のもの）を、世界と録る係だけで録ったものと、形の表と、形式バージョン。回分のバイト列は、要約値だけ（どの欄が違うかは `test_replay.py`）。録る係を変えても、世界は動かないので、指紋の写しでは見えない。車とコースのデータの版も入るので、版を上げると変わる。
- 筋書き（`Scenario`）は、組（`recipe`）を持つ。台本、tick数、車、コース、走らせ方は、組から引く。写しの `script` の欄は、組の名。
- 筋書きの名の数字は、設計で付けた名。いまのtick数ではない（`lap_2700` は2,050、`akane_2400` は1,900、`wall_780` は450 tick）。
- 筋書きの走行の下限（`Scenario.floors`）は、要約の値だけで判定する（`floor_problems()`）。満たさなければ、写しと同じでも1。`--update` は、何も書かずに1。
- 値に関わらず残す下限：`lap_2700` は1周以上、`akane_2400` は進行距離がT4の終わりより先、`wall_780` は壁と後退が1回以上で最後が前進のギア、`manual_650`（MT の、ただ1本）は変速6回と後退1回で最後が前進のギア、走る3本と `manual_650` は壁0回と取り直し0回、`drive_900` は最後に舗装の上。ほかは、値の約9割。
- `akane_2400` の「T4の終わりより先」は、`progress_mm` で見る。スタート位置の `s_mm` は1,794 mなので、`s_mm` で見ると、動かない車でも満たす。

## 値を読む口

- 台本から計算した参照と、道具の世界：`tools/input_reference.py` の `sim_summary()`、`make_sim()`。車、コース、走らせ方の既定（`tool_start()`）も、そこ
- 指紋の筋書き：`tools/fingerprint.py` の `SCENARIOS`。名で引く：`scenario_named(名)`（無ければ None）。台本：`script_of(筋書き)`。道具 run の回に当たる筋書き：`scenario_for(値, tick数, 開始の指定)`
- 録ったリプレイ：筋書きの1本は `fingerprint.replay_of(筋書き)`、録る関数は `replay_snapshot.record(世界, 入力の関数, tick数)`、写しの読みと比べ方は `tools/replay_snapshot.py` の `read_snapshot()`、`compare()`、`forgotten()`

## Xを足したらYも

- 世界の式、車、コース、操作補正、運転役を変えると、台本ごと変わる（台本は、毎回、世界を回して作る）。下限を満たさなくなったら、走りを目で見てから、下限と、指紋の写しを置き直す。
- 道具の台本（`script_120`）が同時に押すボタンの組を替えたら、テストの `HASH_SEEDS` を選び直す。2個の組を回した順は、種によっては同じになり、集合の順への頼りを拾えなくなる（段1 区切り7で、1度そうなった。いまは、テストが、組の順が変わることも見る）。
- アプリに通す筋書きを足したら、`tools/verify.py` の `STEPS`（`run-…`）に足す。

## テストと道具

- 守りのテスト `tests/test_fingerprint.py`：指紋の写しと同じ。1 tick、入力1つ、種の違いを拾う。走行の下限（止まったままの車が、どの筋書きの下限も満たさない）。`PYTHONHASHSEED` を変えた別プロセスで、要約が同じ。録ったリプレイが写しと同じ、違いの名、形式バージョンの上げ忘れ。
- 道具 `python3 tools/fingerprint.py`：指紋、保存する項目の一覧、録ったリプレイ、走行の下限を照らす（最後の1行の `failed=` は、`world`、`schema`、`replay`、`floor`。`replays=` は、照らした本数）。写しが1つでも無ければ2。台本を作れない筋書きがあれば2で、残りの筋書きと項目は照らす（`unmade=` に名、`reason=` は、手順（壁、MT）が終わらない `steps_not_finished` か、読めない `script_unreadable`）。`--update` は、1本でも作れなければ、何も書かない。
- 道具 `python3 tools/run.py`：世界のtick、世界の要約（参照、指紋の写し、走行の下限）、世界が使った開始の指定（`sim_ids`）、実描画の回数を、画面なしで照らす。写しと照らすのは、台本、tick数、開始の指定が、筋書きと同じ回だけ。
- 道具 run の `--scenario 名`：筋書きを、アプリに通す（`flow_` で始まる名は、指紋でなく、画面を進める筋書き。`tour.md`）。手で渡す値（`--ticks`、`--script`、`--car` など）とは、一緒に使えない。無い名と、写しに無い筋書きは2。`--pack` と一緒なら、写しは照らさず、走行の下限は見る。全体の検証の `run-drive`、`run-akane`、`run-wall` が、これ。`lap_2700` と `manual_650` は、`fingerprint` だけで回す。

## 落とし穴

- 参照（`sim_summary()`）は、いまのコードとデータで計算し直すので、世界の式や車の値を変えても落ちない。変化を拾うのは、指紋の写し。
- 走る筋書きは、どれも、標準のセッティング（ほかの段階の変化は、出ない。`setup.md`）で、デジタル操作だけ。アナログ操作の値と式（切る速さ、カーブ、スティックの緩和）の変化は、指紋に出ない（「写しが動いていないので、走りは同じ」と読まない）。見るのは、テスト `test_controls`、`test_control_scenes` と、道具 drive（アナログも回す）。
- 止まったままの筋書きでは、何を変えても、車の項目が動かない。式の変化を拾うのは、車が走る筋書き。過給がトルクに効く所と、ターボの車の値の変化を拾うのは、`akane_2400` だけ（過給の値 `boost_e3` は、ターボの無い車でも動く）。
