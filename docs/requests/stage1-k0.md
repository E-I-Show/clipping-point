# 実装役への頼み：段1「準備」

> 要約：段1の実装に入る前に、検証を軽くし、ブラウザ版の毎秒の回数の判定がコンテナの速さで揺れないようにし、上限に近い規則ファイルを分け、印の期限をそろえる。出荷するコードで変えるのは、検証の口があるときだけ働く、測るための数えだけ。世界のふるまいと、ふるまいの写しは動かさない。
> 細目は主のエージェントが決めたもので、実装の途中で合わなければ、報告に書いて直す。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段1 準備
【設計】`docs/design/stage1.md` の3章（全部）、2.5、11章の表の「準備」の行
【先に読む規則ファイル】`.claude/rules/tools.md`、`web.md`、`sim-core.md`、`data.md`、`controls.md`、`ui.md`
【コミット】しない。gitは `status` と `diff` だけ。

## 先に読むコード

`clipping_point/cp_app/perf.py`、`cp_app/app.py` の `update()` と `draw()`、`clipping_point/cp_core/fixed_loop.py`、`tools/web_smoke.py`（`timing_checks`、`judge_probe`、`judge_drive`、`scenario_probe`、`scenario_drive`、`main`）、`tools/verify.py`、`tools/selftest_break.py`（`plant`、`copy_repo`、`run_case`、`run_cases`、`main` と、件数の入った期待の語）、`tools/rules_guard.py`、`tests/test_web_smoke.py`、`tests/test_perf.py`、`tests/test_fixed_loop.py`、`tests/test_verify.py`、`tests/test_selftest_tool.py`、`tests/test_rules_guard.py`。
地図：`docs/reviews/stage1-maps.txt` の「世界と道具」（379行から）。どのテストと壊す件が動くかが、行の番号つきで書いてある。

## やること

この順で行い、1つ終わるごとに `check` と `test` を通してください。

1. **毎秒の回数の判定**（設計3.1）
   - `PerfMeter` に `on_cycle(gate_ms, clock_ms, cycle_start_s, end_s)` を足す。`App.draw()` が、`draw()` の呼び出しごとに1度、検証の口があるときだけ呼ぶ。`gate_ms` は `should_render()` へ渡したその値、`clock_ms` は、別に読んだ時計（`time.perf_counter() * 1000.0`）。`cycle_start_s` は、前の `draw()` の後の、最初の更新の始まり（更新が無かった呼び出しは None）。tick数は、`PerfMeter` が、前の呼び出しからの更新の数で数える。
   - 結果の `perf` に `cycles` を足す：慣らしの後から、最後のtickの前の周期までの `[渡した時刻, 別に読んだ時刻, 周期の長さ, tick数, 実描画したか]` の並び（時刻は、最初の値からの差、ms、小数2桁）。最後のtickの周期と、その後は入れない。
   - 判定は、`tools/` の新しいモジュール `tools/frame_rate.py`（純Python。Pyxelもブラウザも要らない）に置く：間引きの決まりを自分で書いた式での回し直し、環境の抜けとアプリの抜けの数え、測り直してよいかの判断。アプリの `RenderGate` を読み込まない（同じ誤りを写さないため）。
   - `web_smoke.py` の `probe` と `drive` が使う。測り直しは、合わせて3回まで。最後の1行に、`probe_attempts`、`drive_attempts`、`gate_mismatch`、`env_skips`、`app_skips` を出す。3回とも外れたら2（`reason=slow_environment`）。
   - `web_renders_tolerance` を `budgets.json` から消す。新しい値（測り直しの回数3、アプリの抜けの上限3、時計の差の上限1 ms）は `budgets.json` に置き、`_notes` に根拠を書く。
   - 確かめの名は `gate_mismatch`（判断の食い違い）と `gate_clock`（時計の差）。壊す件の期待の語は、落ちた確かめの名（`probe.gate_mismatch`、`probe.gate_clock`）にする。`gate_mismatch` だけだと、いつも出る `gate_mismatch=N` に当たり、確かめが壊れていても気づけない。
   - 壊す件：設計3.1の「壊す検査の直し」のとおり。外す `control_web_heavy_frame_keeps_30_renders` の代わりの単体テストは、`tests/test_fixed_loop.py` に、周期20 msが続く列と、抜けが混じる列で書く。`tools/frame_rate.py` のテストは `tests/test_frame_rate.py`（環境の抜けだけの列、アプリの抜けの列、秒で渡した列、渡し忘れの列、判断の食い違いの列）。
2. **壊す検査を軽くする**（設計3.2）
   - `--plant-only`。複製は1つ。件ごとに壊し方を当て、触ったファイルを元へ戻す。複製に無い `out/` へ書く件や、リンクを消す件も、そのまま扱えること。最後の1行は `selftest_break: OK mode=plant_only cases=N planted=N plant_errors=0`。当たらない件は全部並べ、2。
   - `verify.py` の `STEPS` に、`test` の次の手順 `selftest-plants` を足す。
   - 件数の入った期待の語（`steps=`、`scenarios=`、`checks=`、`commands=`）を、道具の側の数から組み立てる。道具の側が数を定数で持っていなければ、数えられる口を足す（例：`len(verify.STEPS)`、`len(fingerprint.SCENARIOS)`）。`checks=` と `commands=` は、選び方ごとの数を1か所の表に置く形でよい（数が変わったら、その表だけを直す）。
   - `verify.py --steps 名,名`。知らない名は2。最後の1行は `mode=steps`。全体の検証を丸ごと回している件のうち、`verify_one_step_fails`、`verify_step_cannot_run`、`verify_screen_check_and_tour_fail`、`verify_fingerprint_step_fails` を、落とす手順と、その前後の軽い手順だけの組に替える。
3. **分野の見直し**（設計3.3）。`docs/plan.md` の「検証の組」の表と、`tests/test_verify.py` を、同じ文にそろえる。
4. **規則ファイルを分ける**（設計3.4）。6つを12に。決まりの文は移すだけ。変えるのは、設計で変えると書いた2か所（`data.md` のデータの版、`web.md` の回し直し）だけ。1ファイル8,000バイトまで、当て先の空振りなし、根のCLAUDE.mdの目次（200行まで。1行で書く）。分けた後の大きさを、報告に表で書く。
5. **印の期限をそろえる**（設計3.5）。区切りの名は、`docs/plan.md` の「段1」の表の名（7は「仮の画面とタイムアタック、MT」、10は「セッティングの対応」）。番号は書かない。直した所の一覧を、報告に書く。
6. 新しい語は、先に `docs/glossary.md` へ足す：「環境の抜け」「アプリの抜け」「走らせ方」「開始の指定」（後の2つは、設計2.3と7.4。区切り3で使う）。

## 回す検証

- 途中：触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`。`--plant-only` は何度でも。
- 最後：`python3 tools/verify.py --all` を1回。selftest-break の全件は回さない（主が最後に回す）。
- web-smoke の `drive` は、このコンテナでは、直す前は、描画の回数だけで落ちることがある（環境の抜け。設計3.1）。直した後に、`python3 tools/web_smoke.py --only drive` を3回回し、`drive_attempts`、`env_skips`、毎秒の回数を報告に書く。

## 範囲の外（直さずに報告する）

- 世界、車、操作補正、コースのふるまい。ふるまいの写し（`tests/snapshots/`）。動いたら、止めて報告する。
- `docs/design/`、`docs/worklog.md`、`docs/handoff.md`、`docs/canon/`、`spikes/`。
