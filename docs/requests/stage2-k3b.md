# 実装役への頼み：段2 区切り3「リプレイ画面」の2回目（道具と筋書き）

> 要約：1回目で作ったリプレイの画面を、道具から見えるようにする。画面を進める筋書き `flow_replay`、`flow_menu` への寄り道、道具 run の終わりの画面と結果の `replay`、音の数え、処理時間の画面ごとの分け、ブラウザ版の煙テスト（新しい `replay` と、`play` の延長）。
> 遊べる中身は変えない。使いにくさや誤りを見つけたら、直さずに報告する（詰みだけは、その場で直して報告する）。
> 状態：頼みの文のレビュー（`docs/reviews/stage2-k3b-request.txt`。通った8件）を反映した（2026-12-27）。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段2 区切り3「リプレイ画面」の2回目
【設計】`docs/design/stage2.md` の6.6と6.7。1回目の頼みは `docs/requests/stage2-k3.md`
【先に読む規則ファイル】`.claude/rules/replay-view.md`、`tour.md`、`flow.md`、`playback.md`、`audio.md`、`scene-judge.md`、`web-smoke.md`、`verify.md`、`tools.md`
【コミット】しない。gitは `status` と `diff` だけ

## 先に読むコード

`tools/flow_scenarios.py`、`tools/run.py`、`tools/audio_reference.py`、`tools/replay_snapshot.py`（`record()`）、`tools/scene_reference.py` の `check_scene_ids()`、`clipping_point/cp_app/app.py`（`world_report()`、`sound()`、`finish_run()`、`finish_probe()`）、`clipping_point/cp_app/perf.py`、`tools/web_smoke.py`（`drive` と `play` の筋書き、`timing_checks()`、`Measurement`）、`tests/test_flow_scenarios.py`。

## 1. アプリの結果に、リプレイの値を足す（`cp_app/app.py`、`flow.py`、`playback.py`）

- 結果の `replay`：リプレイの画面（と、その操作のメニュー）が開いているときだけの辞書。ほかは null。

| 鍵 | 中身 |
| --- | --- |
| `car`、`track` | 再生している物の、車とコースの id |
| `count`、`content_crc` | 録った回分の数と、回分と出来事の要約値 |
| `pos`、`end`、`speed`、`paused` | 再生位置と終わり（1/240秒）、1 tickに進む量、止まっているか |
| `camera`、`hud` | 選んでいるカメラの名、HUDを出すか |
| `x_mm`、`z_mm`、`rolled_mm` | いまの再生位置での、車の位置と、前へ動いた距離の積み上げ（`Moment` の値を、mm に丸めた整数） |

- 値は、開いている再生（`ReplayScreen` の `Playback`）から読む。`Flow.last_replay` から写さない（写すと、別の物を開いていても通る）。`Playback` は、いまは、受け取った `Replay` を残さないので、読むだけの口（受け取った `Replay` そのもの。名は `made`）を足し、回分の数、要約値、車、コースは、そこから読む。`Flow` にも、開いている `ReplayScreen` を読むだけの口を1つ足す。
- 結果の `replay_ticks`：再生の音の値を、鳴らす側へ渡した更新の数（等速で1 tick進んだ再生のtick）。`App.sound()` で数える。どの画面で終わっても出す（リプレイを開かなければ0）。
- 検証の口が無い、ふつうの起動では、重さも、ふるまいも、変わらない。

## 2. 画面を進める筋書き（`tools/flow_scenarios.py` と、台本）

### 新しい `flow_replay`（`tools/input_script_flow_replay.json`）

タイトル → 選択（車を1つ右）→ 走行（約8秒。まっすぐ踏んで変速し、途中で舵を切って滑らせる。視点は替えない）→ ポーズ → FINISH → REPLAY → 等速で1.5秒以上 → 一時停止 → 再生 → 2倍、4倍、等速へ戻す → 前の周を2度 → 次の周 → 等速で3秒以上 → 巻き戻し → 等速 → カメラを1度替える（バンパー）→ HUDを出す → 等速で1秒以上 → 操作のメニューを開く → 閉じる → 等速で0.5秒以上 → 一時停止 → 終わり。

- 終わりの画面は `replay`、止まっている、バンパー、HUDあり、等速。走行の視点（後方追従）と、リプレイのカメラ（バンパー）が違うので、走行の視点で描く誤りも、リプレイで視点のボタンが効かない誤りも、3Dの判定（`view`、`scene3d`）と、結果の `replay` で落ちる。車の色が写る、後方追従の再生は、煙テスト `replay` が見る（5章）。
- 台本に、端に着いて止まる所を作らない（止まった後の操作が、何も起こさなくなる）。この長さの走りでは、周の頭は、最初にラインを越えた所の1つしか無い。「前の周」は、1度目でそこへ戻り、続けて押した2度目（頭から0.5秒以内）で、録った頭へ戻る。その後の「次の周」で、ラインを越えた所へ飛ぶ。ラインより後で「次の周」を押すと、終わりへ飛んで止まる。
- 等速の再生の区間に、変速が1回以上、スキールの鳴り始めが1回以上入るように、走りと操作を作る（入っていることを、参照の、再生の分だけの数で、テストが見る）。アシストONでスキールが鳴らなければ、選択の画面でアシストをOFFにしてよい（そのときは、保存の期待 `saved` も変わる）。

### 筋書きの表の形

世界の後に、リプレイを見る所を、`FlowScenario` の欄（たとえば `visits`）で持つ。1回ぶんは：何番目の世界の後か、開いた更新、抜けた更新（そのまま終わるなら、台本の長さ）、操作の並び（更新の番号と、`Playback` の口の名）。開いた更新、抜けた更新、メニューを開けた更新と閉じた更新では、`step()` を呼ばず、音は None（`replay-view.md`）。

視点の欄は、2つに分ける：`view` は、走行の視点（いまの意味のまま。`Flow.viewpoint` と照らす）。新しい欄 `camera` は、リプレイで終わる筋書きの、終わりのカメラ（ほかの筋書きは None）。3Dの判定の期待は、`camera` があれば、それ。

- 参照（`reference()`）は、`Flow` と `ReplayScreen` を通さずに作る：世界を直に回しながら、録る係（`cp_core/replay.py` の `Recorder`）へ、画面の状態と同じ所で渡し（世界を進めたtickの終わりと、コース中央へ戻した直後。カメラを回す角は、`replay_snapshot.record()` と同じ式）、録り終えたものを `Playback` で直に進める。録る係を回すのは、`visits` のある世界だけでよい。
- 返すものは3つ：結果の `sim` の期待（リプレイで終わる筋書きでは None）、最後に走った世界の要約（いつも辞書。走行の下限は、これで見る）、結果の `replay` の期待（`camera` と `hud` は、筋書きの表の字と真偽から。リプレイで終わらなければ None）。
- 数で持つ値を足す：回分の数、終わりの再生位置、`replay_ticks`。`content_crc` は、参照だけと照らす（車の値を合わせるたびに変わるので、数では持たない）。
- リプレイで終わる筋書きでは、`sim_ticks`、`recoveries`、`shifts` に当たる結果が null になる。期待も「null であること」にする。走った距離の下限は、最後に走った世界の要約（参照）で見る。いまの run は、下限を結果の `sim` から読むので、そのままだと、正しい実装でも落ちる（車が動いていない走りを、合格にしない。アプリの走りが参照と同じことは、`content_crc` が見る）。

### `flow_menu` への寄り道

1つ目の走行を、録れる長さ（1秒と少し）に延ばし、FINISH の後に、REPLAY → 等速で0.5秒 → 操作のメニュー → EXIT → リザルト（REPLAY を選んだまま）→ 上へ → AGAIN、を入れる。残りは、いまのまま。数と `parts`、`earlier` を数え直す。`tests/test_flow_scenarios.py` の「全部の画面を通る」を、もとの形（全部）へ戻し、1回目に付けた「割り切り」の印を消す。

## 3. 道具 run（`tools/run.py`、`tools/scene_reference.py`、`tools/audio_reference.py`）

- 終わりの画面の期待を、筋書きの欄 `screen` から引く。筋書きの無い回は、いままでどおり `race`。
- リプレイで終わる回：`sim`、`start`、`recoveries` が null であること、`replay` が参照と同じこと（確かめの名は `replay`）。3Dの絵の判定は、いまの関数のまま、期待する視点と車を渡す。場面の車とコース（`scene_ids`）は、結果の `replay` の id と照らす。
- どの回でも：`replay_ticks` が期待と同じ（確かめの名は `replay_ticks`。リプレイを開かない回は0）。リプレイで終わらない回は、`replay` が null。
- 音の数え：`Listener` に、再生の更新の口を足し、同じ `AudioModel` の `request()` に、`Playback.heard()` を流す。走行と再生を、1つの `AudioModel` で通す（アプリと同じ順）。
- 最後の1行に、`replay=回分の数/再生位置/replay_ticks`（開いていなければ `replay=none`）を出す。

## 4. 処理時間を、画面の名ごとに分ける（`cp_app/perf.py`、`app.py`）

- `PerfMeter.on_update()` と `on_render()` に、いちばん上の画面の名を渡す。要約に `by_screen`（画面の名 → `updates`、`renders`、更新と実描画の、95%点、平均、最大）を足す。慣らしを除いた分だけ。いまの項目の値は、変えない。
- ふつうの起動の処理時間の輪（`PerfRing`）と `debug` は、変えない。

## 5. ブラウザ版の煙テスト（`tools/web_smoke.py`、`tools/budgets.json`）

### 新しい筋書き `replay`

検証の口つき。`drive` と同じ台本の頭の900 tick（走行から始める）→ ポーズ → FINISH → REPLAY → 等速で300 tick → HUDを出す → 等速で300 tick以上、で終わる。

- 時間を測る筋書き（`TIMED`）。測り直しの決まりも、`probe`、`drive` と同じ（`Measurement`）。
- 確かめ：終わりの画面が `replay`、`replay`（回分の数、再生位置、速さ、止まっていない、カメラ、HUD、車、コース）が、デスクトップ版の同じ回と同じ（`content_crc` だけは、比べない。浮動小数の結果が、版で一致しない前提）、`replay_ticks` が600以上で、期待と同じ、3Dの絵の判定（カメラは、始めの後方追従のまま。車の色も見る）、毎秒の回数の線。
- 録った走りが実際に走っていること：`rolled_mm` が下限以上（デスクトップ版の値の、およそ9割）で、`x_mm`、`z_mm`、`rolled_mm` が、デスクトップ版と、`web_summary_tolerance` の内で同じ。
- 処理時間の線は、`by_screen` の `replay` の、更新と実描画の95%点（いまの線の4 ms、12 ms）。**確かめの名は、`update_ms_p95` と `render_ms_p95` のまま**にし、値だけを、そこから取る（`tools/frame_rate.py` は、決まった名の確かめだけが外れたときに、測り直す。新しい名で足すと、環境の遅れだけで落ちる）。この線だけが外れたら測り直しに入ることを、テストで見る。走行とメニューの混ざった全体の95%点は、線にしない（値は出す）。
- `desktop_result()` は、結果の `sim` が辞書でなければ、参照なしとする。リプレイで終わる回では、`sim` が null で、`replay` が辞書であることを条件にする（条件を外すだけにしない）。
- `by_screen` の `race` と `replay` の値を、最後の1行に並べて出す（リプレイを開いた更新の時間は、`replay` の更新の最大に出る）。

### `play` の延長（検証の口なし、実物のキー）

いまの手の後に：F2（HUDへ戻す）→ Enter → 下を4回 → Enter（FINISH）→ 下 → Enter（REPLAY）→ 再生中の絵を2枚 → X（抜ける）→ リザルトの絵。

- 見るもの：再生中の2枚が、色の数の下限以上、2枚の間に動いた画素が下限以上（HUDと帯に掛からない範囲で）。抜けた後の絵が、3Dの絵でないこと（色の数が上限以下）。
- 2枚は、録った走りの、車が動いている所で撮る（走行の始まりは、止まっている）。
- 主が、2026-12-27 に、同じ道を手で1度通して、通ることは確かめた（キーを90 ms押して、330 ms空ける形で、取りこぼし0）。
- 線（`budgets.json`）は、3回測ってから、`仮の値：` の訳を付けて置く。

## 6. つなぐ所と、文書

- `tools/verify.py`：手順 `run-flow-replay` を、`run-flow-drive` と `run-flow-menu` の間に足す。分野の組（リプレイ、カメラと画面の状態、描画）にも足す。
- 規則：`replay-view.md`（「まだ無い」の行を消す）、`tour.md`（筋書き3本、台本の当て先）、`flow.md`（結果に出す値）、`scene-judge.md`（期待する視点を引く所、`scene_ids` を照らす相手）、`verify.md`（手順の名）、`web-smoke.md`、`audio.md`、`playback.md`（`made`）、`input.md`（筋書きの台本の名が出ている所）のうち、古くなる所。どれも8,000バイトまで（`input.md` は残り0、`audio.md` は10、`playback.md` は24、`web-smoke.md` は33バイト。古くなった行を直して、増やさない）。
- `tools/run.py`、`flow_scenarios.py`、`web_smoke.py`、`verify.py`、`app.py`、`perf.py` の頭の注。
- `tools/selftest_break.py` の、節の見出し「リプレイの再生（段2 区切り2）」と「リプレイの画面（段2 区切り3）」が、続けて並んでいる所を直す（見出しの下に、その節の定数が来るように）。
- 根の `CLAUDE.md` は触らない（手順の名の並びは、主が直す）。

## 7. テストと、壊す件

- テスト：`flow_replay` の数と参照が、`Flow` に同じ台本を流した値と同じ（いまの `flow_drive`、`flow_menu` と同じ形）。台本のボタンが1つ効かなければ、数か参照のどれかが違う（決定、左右、上下、視点、上げる、ポーズ）。`visits` の境目が、台本の押した瞬間と合う。音の数えが、`Flow` を通した数と同じ。`PerfMeter` の分け方。道具 run の、リプレイで終わる結果の判定（値を1つずつ替えて、落ちること）。煙テストの判定の関数（いまの `test_web_smoke.py` と同じ形）。
- 壊す件（`run_flow_replay_…`、`web_replay_…` など）。少なくとも：
  - リプレイの絵を、走行の視点で描く。前の世界の車を見せる。3Dを描かない（世界が無いので）。
  - 再生が進まない。等速の再生で、音を渡さない。止まっている間も、音を渡し続ける（1回目の `test_screens_app_repeats_the_last_sound_of_the_replay` と同じ壊し方を、道具 run の音の数えが拾うこと）。
  - 結果の `replay` を、`last_replay` から写す（値が同じになる回では、落ちないことの対照でよい）。
  - 画面ごとの分けが、いつも走行へ入る。
  - ブラウザ版で、リプレイが開かない（`play` と `replay` の、どちらが拾うか）。
- いまある件の、期待の語も動く：道具 run の確かめの数（`CHECKS_PACK` など）、`play` の延長で増える問題の数（`web_play_…` の4件）、筋書きが3本になって変わるテストの数（`-k flow_scenarios_…`）、古い結果ファイルの見本（`STALE_…` に `replay` と `replay_ticks`）。`--plant-only` と `verify --all` では見えないので、下の「回す検証」に挙げた頭の名を、必ず回す。
- 足すテストは、1つのプロセスで10秒以内。

## 回す検証

- 途中：`python3 tools/check.py`、`python3 tools/test.py -k "…"`、`python3 tools/run.py --scenario flow_replay`、`flow_menu`、`python3 tools/web_smoke.py --only replay`、`play`、触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`、`--plant-only`。足した件のほかに、いまある次の頭の名を、直した後に1度ずつ回す：`run_flow_`、`run_default_`、`run_audio_`、`control_run_`、`test_flow_scenarios_`、`test_perf_`、`test_web_smoke_`、`web_play_`、`control_web_play`、`web_drive_`（名が無ければ、`selftest_break.py` の件の並びから、同じ所を見る件を引く）。
- 最後：`python3 tools/verify.py --all` を1回、`python3 tools/fingerprint.py`（写しが動いていないこと）。壊す検査の全件は回さない（主が回す）。
- 長いコマンドは、`run_in_background` を使わず、時間切れの上限を延ばして待つ。同じ `out/`、`dist/` を使う道具を、同時に回さない。
- 煙テストの絵（`out/web_smoke/` の、再生中の2枚と、抜けた後の1枚）を、自分の目で見る。

## 範囲の外（直さずに報告する）

- TV、ヘリ、望遠（区切り4）。`.cpr`、保存、シアター、ゴースト、GIF。
- 遊べる中身：操作の割り当て、帯とメニューの見た目、再生の速さ。
- 世界、車、操作補正、コースのふるまい。ふるまいの写し（`tests/snapshots/`）。リプレイの形（`LAYOUT`）。
- `docs/`、`spikes/`、根の `CLAUDE.md`。

## 報告に足して書くこと（6番目）

- `flow_replay` の台本の、区間ごとの更新の番号と、そこで起きること（主が、数え直しに使う）。
- ブラウザ版の、`race` と `replay` の処理時間（95%点と最大）と、リプレイを開いた更新の時間。
- 全体の検証の時間（前は204秒）。煙テストだけの時間も。
- 新しい線の、測った値と、置いた値。
