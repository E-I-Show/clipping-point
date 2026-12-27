---
paths:
  - "tools/web_smoke.py"
  - "tools/frame_rate.py"
  - "tests/test_web_smoke.py"
  - "tests/test_frame_rate.py"
---

# ブラウザ版の煙テスト（筋書きと線）

ブラウザ連携、ブラウザの実行役、ランタイムの写しは `.claude/rules/web.md`。

## 約束

- 開くのは `tools/export.py` が作った `dist/clipping_point.html` そのもの（同じバイト列）。煙テスト用に作り直したHTMLを開かない。値は、ページを開く前に差し込むスクリプトで外から渡す。
- ランタイムの写しが無い、node が無い、ビルドできない、完了の合図が出ないときは2。ページが返らないとき（失敗の種類 `unresponsive`）は1。
- 線の判定は、慣らしを除いた値（入れた値は、結果の1行の `with_warmup`）。
- 毎秒の回数と処理時間の線は、環境の遅れで外れることがある。それだけが外れ、アプリの抜けが少なければ、道具が自分で測り直す（合わせて3回まで。ほかの筋書きの後。条件は `tools/frame_rate.py` の頭の注）。環境の揺れは、遅くなる向きにしか効かないので、全部が合う回が1回あれば合格。無ければ、処理時間の線のどれかが3回とも外れたら1、ほかは2（`reason=slow_environment`）。ほかの確かめが外れたら、その場で1。手で回し直して、合格にしない。
- 線を見る3本だけ、窓が小さい（640×480。`TIMED_WINDOW`）。検証環境はGPUが無く、拡大した絵をCPUで描く時間（窓の広さに比例）が、画面の更新を抜かす。ふつうの窓での回数は、実機で見る。
- 回す順は `run_scenarios()`：線を見る `probe`、`drive`、`replay`（`TIMED`）を、1本ずつ → 残りを、同時に2本ずつ（`web_side_by_side`） → 測り直し。同時に回して合否が揺れる筋書きは、1本ずつへ戻し、理由を注に書く。
- 間引きの判断は、アプリが `draw()` の呼び出しごとに残した値（結果の `perf` の `cycles`）から、`tools/frame_rate.py` が、自分で書いた式で回し直して見る。アプリの `RenderGate` を読み込まない（同じ誤りを写さないため）。
- 世界の要約の、デスクトップ版との突き合わせ（probe の `sim`、script と drive の `sim` と `sim_reference`）は、1つの関数（`summary_check()`）で、項目ごとに比べる（完全一致、許容差つき、折り返した差。比べ方の表は `cp_core/sim.py` の `SUMMARY_FIELDS`）。表に無い項目が要約にあれば、2。
- 開始の指定（車、コース、走らせ方）は、`shipped`、`play`、`storage_blocked`、`options` のほかが渡し、世界が使った値（結果の `start`）と同じことを見る（`sim_ids`。世界の無い `replay` は、`replay_end`）。`options` の期待は、画面で替えた値。デスクトップ版の参照と、1周の長さも、同じ開始の指定から引く。
- 筋書き `script` は、デスクトップ版を同じ台本で2度回し、要約が、完全に同じことも見る（`sim_repeat`）。参照は、画面の状態を通して作るので、終わりの画面、止まった更新の数、戻した回数、視点は、道具の側に書いた数（`SCRIPT_END`）でも見る。
- 筋書き `shipped` は、タイトルが出ていることを、背景と違う画素の数で見る（`title_ink`。デスクトップ版の巡回の口で描いたタイトルの9倍と、ちょうど同じ）。知らせ、`debug`、3Dの絵が余計に出れば、数が違う。
- 筋書き `play` は、何も渡さずに開き、実物のキーで走行まで進んで踏み、終えて、観返して、抜ける（手は `PLAY_STEPS`）。ふつうの起動の、走行とリプレイの絵を見る、ただ1つの筋書き。違う画素で見る：右のキーを1度押すたびに車の行の字、左の帯（進んだ。観返す2枚でも）、空の帯は変わらない（ポーズが無い）、F2 で、HUDのタイムの囲みの中（`debug` に替わった）。走行、リプレイ、抜けた後の、色の数も見る。
- 筋書き `drive`（走行の場面）は、指紋の筋書き `akane_2400` の台本を、頭の947 tickで切って回す（`drive_scenario()`）。終わりは、向きと z が0から離れた所にする。切った長さ用の下限（`DRIVE_FLOORS`）を持つ。線と、3Dの絵の確かめ（`scene-judge.md`。向きの符号の誤りを拾う）を見る。
- 筋書き `replay` は、同じ組の900 tick → FINISH → REPLAY → 等速で609 tick（`replay_script()`）。結果の `replay` を、デスクトップ版（`content_crc` は比べない）と、道具の側の数（`REPLAY_END`）の、両方と照らす。時間の線は、リプレイの間の値（`perf` の `by_screen`）で見る。確かめの名は替えない（`timed_on()`。新しい名では、測り直しに入れない）。

## 値を読む口

- `tools/budgets.json` の `web_` で始まる値：毎秒の回数と時間の4つは、計画の通過条件の線（仮の値ではない）。ほかは、仮の値。
- 定義データの読み込みの時間：結果の `scene_stats` の `data_ms`。結果を出すページの全部で控え（`note_load()`）、最後に、最小を、線（`web_data_ms_max`。仮の値）と照らす（確かめ `load.data_ms`。環境の揺れは、遅くなる向きにしか効かない）。どのページも越えたら、静かに4ページまで測り足す（`add_quiet_loads()`）。それでも越えたら、データか検査が重くなっている。線を上げて通さない
- 要約の、デスクトップ版との差の最大（許容差の余裕）：最後の1行の `probe_gap=`、`script_gap=`、`drive_gap=`。比べる関数は `tools/input_reference.py` の `summary_differences()`
- 測った回数と、抜けの数：最後の1行の `probe_attempts=`、`drive_attempts=`、`env_skips=`、`app_skips=`（drive と replay の値は、頭に、その名。回どうしは「/」）。数え方は `tools/frame_rate.py` の頭の注
- 結果の `data`（`tables`、`warnings`、`pack`、`namespace`）：筋書き `probe` が、道具が自分で数えた件数（`tools/data_reference.py`）と照らす。ブラウザ版は、試験用データを重ねない（`pack` は null、`namespace` は `main`）。決まりは `data.md`
- 結果：`out/web_smoke/`（筋書きごとのJSONとPNG。走行の絵は `drive.png` と `play_*.png`）

## Xを足したらYも

- 筋書きを足したら、`web_smoke.py` の `SCENARIOS` と判定の関数（結果を出すページなら、`note_load()` も）、`tests/test_web_smoke.py`、`tools/selftest_break.py` の壊す件に足す。
- 世界の要約に項目を足したら、`SUMMARY_FIELDS` に比べ方を書く（無いと、probe と script が2になる）。

## テストと道具

- テスト：`test_web_smoke.py`（判定の関数、取得と照合。ブラウザもネットワークも使わない）、`test_frame_rate.py`（毎秒の回数の判定）。
- 道具 web-smoke（`python3 tools/web_smoke.py [--only 筋書きの名] [--ticks N] [--timeout 秒]`）：筋書きは12本（`SCENARIOS`）で、約130秒。入力の3本は `input.md`、保存は `save.md`、`options` は `options.md`、`tab` は `audio.md`、`swipe` は `touch.md`。
- 壊す件は `web_`、`fetch_`、`test_web_smoke_`。

## 落とし穴

- ブラウザ版は実時間で回る（600 tickで10秒）。時計は0.1 ms刻み。
- 要約の、デスクトップ版との差は、実測では0。走行の絵の画素も同じ（`drive_picture=same`）。それでも、位置や速度に完全一致を求めない（丸めの境目で、1刻み違いうる）。回数の項目は、許容差なし。
