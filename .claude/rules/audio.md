---
paths:
  - "clipping_point/cp_core/audio_model.py"
  - "clipping_point/cp_app/audio.py"
  - "clipping_point/data/audio.json"
  - "tools/audio_check.py"
  - "tools/audio_reference.py"
  - "tools/web/capture_audio.js"
  - "tools/web/hide_tab.js"
  - "tests/test_audio_model.py"
  - "tests/test_audio.py"
  - "tests/test_audio_tool.py"
---

# 走行音（音の要求、鳴らす側、道具 audio、タブが隠れたとき）

式の訳は、`audio_model.py` と `audio.py` の頭の注。値の意味は `data/audio.json` の `_notes`。

## 約束

- 3つに分ける：音の要求を作る `cp_core/audio_model.py`、鳴らす `cp_app/audio.py`、つなぐ `App.update()`（`Flow.step()` の後、更新1回の時間を測る内側）。Pyxelの音に触れるのは `cp_app/audio.py` だけ。世界へは、何も戻さない。
- 要求は、更新のたびに1回（`App.sound()`）。世界が進めば `step(世界の値)`、進まなければ `request(Flow.replay_heard())`。世界も、等速の再生も進まなかった更新は `None` で、音なし（状態も始まりに戻す）。決めるのは `Flow.held_ticks` が増えたかで、画面の名では見ない（ポーズを閉じた更新は、画面は走行で、前の接触の速さが残る）。
- 何を鳴らすかの判定は `SoundJudge`（録る係も1つ持ち、ポーズでも戻さない）。`step()` は、結論を `Sounds` にして `request()` へ。再生は、録った結論を、直に。効果音の残り、縁石の止め、接触と変速の優先は `request()` だけが持つ。間に `None` を挟めば、混ぜてよい。
- 音へ渡す出来事は、変速（`GEAR_EVENTS`）だけ（並びに、周回の出来事も混ざる）。
- 使用率は、大きさで見る（滑る向きと制動で、符号が変わる）。スキールの鳴り始めと鳴り止みは、別の線（1本だと、アシストが行き来させて、鳴り始めを繰り返す）。
- 音の要求の大きさは、`Channel.gain` の単位で、音量の設定を掛ける前の値。鳴らす側で掛けるのは「設定 ÷ 10」だけ。
- 続く音（エンジン、スキール、走行音）は、1/60秒の音符の繰り返し。毎tick、高さ（整数のセント）と大きさを書き、鳴らし始めは、種類が替わったときだけ。Pyxelが読むのは、音符の鳴り始めだけ。
- 縁石と効果音は同じチャンネル。効果音が残っている間は、縁石の真偽を替えず、大きさも書かない（止めると効果音が切れ、書くと2つ目の音符の大きさが変わる）。効果音は `resume=True`。残りは tick で数える（作る側と鳴らす側が、同じ `ticks` を使う）。
- 試し鳴らし `AudioPlayer.sample(効果音)`：操作設定で音量を替えた更新だけ。音なしの間に鳴らすので、「鳴っている」の控え、効果音の残り、縁石に触れない（触れると、次のtickで切れる）。大きさは、走行中の変速の音と同じ式（`effect_sound()`）× 音量。数は `samples` で、`effects` に足さない。
- 接触の音は、当たり始め（`Sim.impact`）だけ。残っている間は、変速の音を出さない。
- 再生の位置（`play_pos`）に頼らない（音の出口が無いと、進まない）。鳴らす側の例外を、捕まえない。
- MML は、読み込み検査が、字、長さ、`@番号` が音色の表にあることを見る。構文、音符があること（無いと、Pyxelは黙って無音にする）、効果音の `ticks` は、起動時に、Pyxelに解析させて見る（合わなければ例外）。
- 音色の0〜3は、Pyxelの既定と同じ音（段3のBGMが使う）。足すのは4から。
- タブが隠れた合図（`web_bridge.py` の `HiddenTab`）：合図の中で、その場で `stop_all()`。旗は、次の更新の頭で、どの画面でも下ろし、走行はポーズを開き、再生は止める（その更新の、押した瞬間は空）。AudioContext には触らない。
- チャンネル：0 エンジン、1 タイヤ、2 効果音と縁石、3 ほかの車（段3）、4〜7 BGM（段3）。

## 値を読む口

- 鳴らした数（結果の `audio`）：`AudioPlayer.report()`。種類ごとの tick 数、スキールの鳴り始め、効果音の数、外から止めた回数（合図1つで1回）
- その参照：`tools/audio_reference.py` の `Listener`（走行は `hear()`、再生は `play()`）。`input_reference.sim_summary()` と `flow_scenarios.reference()` へ渡す
- 音の要求1つ分の式（道具も使う）：`engine_sound()`、`skid_sound()`、`effect_sound()`
- 音量の設定：`cp_core/profile.py` の `sfx_volume`（0〜10。既定8）。アプリが、更新のたびに `Flow.sfx_volume` を鳴らす側へ渡す（`set_volume()`）。使っている値：`AudioPlayer.volume`（結果の `sfx_volume`）
- 道具の線：`tools/budgets.json` の `audio_` と `web_tab_`

## Xを足したらYも

- 効果音を足したら：`EFFECTS`、`AudioValues`、`MML_PATHS`、表の定義 `AUDIO_FIELDS`、`audio.json`、`AudioModel._effect_of()`（優先）、`tests/test_audio.py` の `MML` と `SECONDS`。
- MML を変えたら、`ticks` を直す（秒 × 60 の切り上げ）。
- 音の値か、走りの式を変えたら、合格の線（`test_audio_model_line_…`）を見る。線を緩めず、値を直す。スキールの長さは、運転役の種7つで、ブレーキの時間に対して見る。合格する走りを選ばない。
- 画面を進める筋書きの台本を変えたら、`flow_scenarios.py` の `earlier`、`visits` も数え直す。
- 重ねて鳴る音を足したら、大きさの合計が1を超えないことを、道具 audio の `clipped` で見る。

## テストと道具

- テスト `test_audio_model.py`：式、境目のtick、効果音の優先、壁へ当てた世界、筋書きで世界から渡る値（`heard_from()` は参照も使うので、渡し間違いは、道具 run では見えない）、合格の線（筋書き2本の割合、制動と発進の鳴り始め、スピン）。`test_audio.py`：偽の Pyxel で、呼び方。`test_audio_tool.py`：録れた音の調べ方と、参照。`test_web_bridge.py`：隠れた合図。
- 道具 `python3 tools/audio_check.py`（手順 `audio`。約15秒）：別のプロセスで鳴らし、録れた音の、高さ（1オクターブの違いも）、エンジンの山、スキールの大きさ、音なしの無音、頭打ちを見る。録れていなければ2。
- 道具 run の確かめ：`audio`（鳴らした数が、参照と同じ）、`replay_ticks`。
- web-smoke の筋書き `tab`：走行中に隠れた形を作る。隠れる前の音が録れていなければ2。
- 壊す件：`test_audio_`、`audio_`、`run_audio_`、`run_flow_menu_audio_`、`run_akane_audio_`、`check_data_audio_`、`test_data_audio_`、`test_sim_impact_`、`test_flow_scenarios_earlier_`、`web_tab_`、`test_web_bridge_`。道具 audio の件は、1件ずつ回す。

## 落とし穴

- 音色の番号が範囲の外でも、Pyxelは例外にせず、別の音で鳴らす。
- 止めた直後の録音は、約0.25秒かけて0へ戻る（聞こえない）。無音は、その後で見る。
- 録れたファイルは、約0.09秒ずつ書かれる。区切りの頭は、0.2秒外す。
- 隠れた形は、画面の更新（予約済みの1回も）も止めて作る。止めないと、Pyxelが自分で音を止め、アプリの止め忘れが通る。
- 速い経路（道具 run の既定）の音は、実時間で進む。録っても、時刻が合わない。
- キーだけの後退では、使用率が1.08前後のまま続き、スキールが鳴り続ける。
- 音の良し悪しは、道具では分からない。人が聴いて決める。本物のタブも、人が見る。
