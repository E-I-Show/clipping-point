---
paths:
  - "tools/verify.py"
  - "tools/selftest_break.py"
  - "tests/test_verify.py"
  - "tests/test_selftest_tool.py"
---

# 全体の検証（verify）と、道具をわざと壊す道具（selftest-break）

道具の共通の決まり（終了コード、最後の1行、出力先）は `.claude/rules/tools.md`。

## 値を読む口

- 分野ごとの組の表（分野、当たるファイル、テストの絞り、足す手順）：`tools/verify.py` の `AREAS`。出すのは `python3 tools/verify.py --list`
- 全体の検証で回す手順と順：`tools/verify.py` の `STEPS`。まだ無い手順は `NOT_YET`
- 期待の語の中の件数（手順、筋書き、描画命令、道具 run の確かめ）：`tools/selftest_break.py` の「件数」。件の行に、数字を直に書かない

## Xを足したらYも

- 壊す件を足すときは、`-k` で、狙ったテストに絞る（テストのファイルの名か、名の一部）。全部のテストを回す `TEST` を使うのは、道具 test 自身の数え方を見る件だけ。絞らない件は、1件で約80秒かかり（いつも1件ずつ回す）、別のテストが落ちても合格になる。足した件は、`--only` で1度は回す（`--plant-only` は、壊す所が当たるかしか見ない。語の打ち間違いだけは、`tests/test_selftest_tool.py` が、テストの文に無い語として拾う）。場合の名（`[…]` の中）の空白は、下線に直さない。
- 出荷するコードかテストのファイルを足したら、`tools/verify.py` の `AREAS` に足す（足さないと check の areas が落ちる）。ファイルは1つずつ並べ、`**` でまとめない。
- 根の直下に、道具やアプリが読む置き場を足したら（`testpacks/` など）、`tools/selftest_break.py` の `COPY_ITEMS` に足す（足さないと、複製の中で、規則ファイルの当て先が空振りする）。
- 道具 run の確かめを足したら、`tools/selftest_break.py` の `CHECKS_PACK` などを直す（ほかの件数は、道具の側から数える）。

## テストと道具

- 手順 `run-default`（`run.py --app-default`）：開始の指定を渡さずに、タイトルから始め、決定を2度押す台本で走行まで進めて、アプリの既定の車、コース、走らせ方と、終わりの画面、世界を進めなかった更新の数を照らす。指紋は照らさない。タイトルから始めるのは、これと、下の `run-flow-…` だけ（ほかの run の手順は、開始の指定を渡し、走行から始まる）。
- 手順 `run-flow-drive`、`run-flow-replay`、`run-flow-menu`（`run.py --scenario flow_drive|flow_replay|flow_menu`）：画面を進める筋書き（`tour.md`）。
- 手順 `run-pack`（`run.py --pack extreme --car wide_test_car --track wide_test_loop`）：試験用データを重ねて、足した車とコースで回す（渡した id が使われていることも、ここで見る）。指紋は照らさない。無い名は2。
- 手順 `run-drive`、`run-akane`、`run-wall`（`run.py --scenario 名`）：車が走る筋書きを、アプリに通す。台本、tick数、車、コースは、筋書きから引く（`fingerprint.md`）。3Dの絵の、向きの符号の誤りは、`run-drive` が拾う。
- 手順 `drive`（`drive.py`。引数なし）：運転役に、アカネ・ショートを周回させる短い回（約6秒）。事故、周の数え、ラップの比を見る。決まりは `drive.md`。長い回（`--long`）は、ここに入れない。名の似た `run-drive` とは、別の手順。
- 手順 `audio`（`audio_check.py`）：音の回帰（`audio.md`）。録る約13秒は、縮められない。
- 手順 `selftest-plants`（`python3 tools/selftest_break.py --plant-only`）：全部の件の、壊す所が当たるかだけを、道具を回さずに見る（数秒）。当たらない件は、全部並べて2。
- 守りのテスト `tests/test_verify.py`：ファイルから分野を引く所、表の手順とテストの語が実在すること、回す手順の決め方、落ちた手順の数え方、基点の選び方、変更したファイルをgitから読む所（一時のリポジトリで回す）。
- 道具 verify（`python3 tools/verify.py --all [--selftest]`、`--touched [--base REV]`）：`--touched` の基点の既定は、直近の区切りのコミット（題が「段N 区切りM：」で始まり「（途中）」を含まない）。
- 道具 verify の `--steps 名,名`：名を挙げた手順だけを回す。途中の確かめと、壊す件で使う。区切りの検証には使わない。
- 道具 selftest-break の `--part I/N`：`--only` で選んだ後の件を N 個に分けた、I 番目だけを回す（全件は、背景で回せる上限の2時間を超えることがある。N は9まで）。1番目から N 番目までを、同じコード（同じ複製）の上で全部回して、全件とする。間に件を足すか消すと、並びがずれて、どの番号でも回らない件が出る（直しは、全部の番号を回し終えてから入れるか、1番目から回し直す）。
- 道具 selftest-break（`python3 tools/selftest_break.py [--only 名前の頭] [--jobs N] [--part I/N]`）：時間に頼る件（web-smoke、`--realtime`、audio、verify、`-k` で絞らない test。`is_timed()`）は1件ずつ、ほかは同時に `selftest_jobs` 件。分け方と順は `tests/test_selftest_tool.py`。道具か検査の決まりに触れた区切りで回す。壊す件が1つでも落ちなければ不合格。外れた件の名は、最後の1行のすぐ前に、1行で全部出る。古い結果ファイルを読んで合格にしないことも、ここで見る。

## 落とし穴

- selftest-break は、件ごとにリポジトリを `out/selftest/` へ複製する。ランタイムの写し（`.cache/`）は複製せず、本物へのリンクを置く。複製の中で回す件に、`.cache/` へ書き込む道具（`--check` なしの `fetch_runtime.py`）を足さない。
- selftest-break の複製は、gitの作業ツリーの根ではない。`verify --touched` は、そこでは2（`reason=git_failed`）で止まる。
- テストのファイルの頭（読み込む時）で、画面を進める台本を回さない。画面の進み方を壊す件が `reason=collection_error` になり、そのファイルの全部のテストが読めなくなる。判定の関数へ渡す値は作り物の見本にし、回すのはテストの中で（見本の項目と型が実物と同じことも、そこで見る）。
- `-k` の語に当たるテストを足すと、期待の語に件数（`failed=3` など）を書いた件が外れる。足したら、当たる件を `--only` で回す。
- テストのファイルを足して確かめる壊す件がある。いまのリポジトリの状態を見る守りのテストを足すときは、その件が別の理由で落ちないかを selftest-break で確かめる。道具のファイルを消す件（`verify_step_cannot_run`）は、その道具をimportするテストも落とす。
