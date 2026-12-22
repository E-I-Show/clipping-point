# 実装役への頼み：段1 区切り3「操作補正とアシスト」

> 要約：すぐスピンする原因を、操作補正の側で直す。前半で、走らせ方、開始の指定、操作設定の8項目の定義データ、ペダルの割り当て、大きい速度の表示を足す（走りは1つも変えない）。後半で、遊び、応答カーブ、カウンターの緩和、押し始めの遅さ、踏む速さ、アシスト3つを入れ、設計6.6の12場面を合格の線にする。
> 実装は2回に分けて頼む。どちらの回かは、主が、頼むときに伝える。
> 区切り2（車両モデル）のコミットの後に行う。
> 頼みの文のレビュー（2026-12-22。`docs/reviews/stage1-k3-request.txt`）で通った9件と、区切り2のレビューの詰み（グラベルで壁へ向いて止まる）で分かったことを反映してある（細目10、11、13、26、29、やること1、3、5、7、8、11、壊す件）。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段1 区切り3：操作補正とアシスト
【設計】`docs/design/stage1.md` の2.2、2.3、2.4、6章（全部）、7.4の1つ目の段落、10章、11章の表の3の行。実装設計（`docs/design/overview.md`）の「入力と操作補正」（全部）
【コミット】しない。gitは `status` と `diff` だけ。

## 2回の分け方

| 回 | やること（下の節の番号） | 終わりの状態 |
| --- | --- | --- |
| 前半 | 1〜5（走らせ方、定義データの形、開始の指定、ペダルの割り当て、大きい速度の表示） | 走りは、1つも変わらない。指紋の写しは4本とも動かない。アプリと道具が、別々の走らせ方を渡せる。`verify --all` が通る |
| 後半 | 6〜11（操作補正、アシスト、場面のテスト、台本、写し、文書） | 6.6の線を満たす。写しは、理由が説明できる動き方をしたことを見てから、最後に1度だけ取り直す |

分ける理由は、口を変えたせいで走りが変わったのか、式を変えたせいなのかを、写しで切り分けるためです。

## 先に読むもの

1. 規則ファイル `.claude/rules/controls.md`、`input.md`、`data.md`、`sim-core.md`、`tools.md`。前半は `web.md`、`web-smoke.md`、`ui.md` も。後半は `vehicle.md`、`fingerprint.md` も
2. 地図 `docs/reviews/stage1-maps.txt` の「操作補正」（237〜378行）。落ちる見込みのテストと、壊す件の置き換えの文が、行の番号つきで書いてある（番号は、段1の前のもの。いまのコードでは、ずれている）
3. いまのコード：`cp_core/controls.py`、`sim.py`、`vehicle.py` の `Car.step` と出す量、`cp_app/input_pyxel.py`、`app.py`、`web_bridge.py`、`cp_ui/screens.py`、`tools/input_reference.py`、`run.py`、`web_smoke.py`、`tests/test_controls.py`、`tests/test_vehicle_handling.py`
4. 元にする試作（写して組み直す。中は直さない）：`spikes/assist/input_assist.py`（370〜585行）、`spikes/assist/t_counter.py`、`t_assist.py`、`t_steer.py`、`spikes/stage1/scenes.py` の `counter()` と `LEVELS`、`spikes/stage1/out.txt`

## 主が決めた細目

### 前半

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 1 | 項目の名と順は `controls.ITEMS = ("steer_curve", "steer_speed", "speed_lock", "counter", "throttle_curve", "brake_curve", "pedal_speed", "dead_zone")`。実装設計の「調整項目」の表の順 | 段階の組と、後の設定画面の並びを、1つにする |
| 2 | `cp_core/options.py`：`RunOptions`（設計2.3。いまは `assist`、`analog_levels`、`digital_levels`、`pedals` の4つ）、`PEDALS = ("trigger", "button", "r_stick")`、`StartSpec(car, track, options)`、`start_from_value(値) -> StartSpec`、`StartSpec.as_value()`（JSONに書ける辞書）。型、段階の数（8）、段階の範囲（1〜5の整数。bool は不可）、知らない鍵、足りない鍵は、作るときに ValueError（文に、鍵の名を入れる）。既定の値は置かない | 黙って既定で走ると、道具とアプリの食い違いに気づけない |
| 3 | 開始の指定の形：`{"car": "kazane", "track": "test_loop", "options": {"assist": true, "analog": [8つ], "digital": [8つ], "pedals": "trigger"}}` | 台本と同じく、JSONで渡せる |
| 4 | 世界は `Sim(seed, data, car_id, track_id, options)`。`options` は省けない。世界は `sim.options` を持つ。要約の項目は、増やさない | 世界に既定を置かない決まり。写しを動かさない |
| 5 | `assists.json` は1項目 `default` のまま、中を `items`、`presets`、`fixed`、`reverse` にする（下の表）。どの鍵も必須 | 省ける鍵は、壊した場合を鍵の道から作る仕組みと合わない |
| 6 | `presets` は `analog` と `digital` の2つで、それぞれ、8項目の名を鍵にした段階（1〜5の整数）。その扱いで意味の無い項目は3（設計2.3） | 並びの番号で書くと、読み違える |
| 7 | `controls.resolve(entry, options) -> ControlParams`。段階を値に引き直した、平らな値の組。アシストの有無と、ペダルの遊び（`r_stick` のときは、アナログの組の DEAD ZONE の値。ほかは `fixed` の値）も、ここで決めて `ControlParams` に入れる。`params_from_entry()` は消す。`controls.preset_levels(entry) -> (アナログの組, デジタルの組)` を足す | 毎tickの計算で、段階と割り当てを見ない。設計6.1の `controls.step` の引数から `options` を外せる |
| 8 | 前半の `controls.step` は、式も引数も今のまま。読む値だけが、`resolve()` の結果に替わる（アナログの SPEED LOCK 3 と STEER SPEED 3、デジタルの SPEED LOCK 4 と STEER SPEED 3 は、今の値と同じ） | 走りを変えない |
| 9 | 道具の走らせ方は、`tools/input_reference.py` の `tool_options(assist=True) -> RunOptions` の1か所。アナログの組は、既定の段階のうち、STEER CURVE、THROTTLE CURVE、BRAKE CURVE、DEAD ZONE を1にしたもの。デジタルの組は、既定のまま。`trigger` | 設計2.3 |
| 10 | 開始の指定を読むのは、デスクトップ版が環境変数 `CP_SMOKE_START`（JSONの文。`CP_SMOKE` があるときだけ）、ブラウザ版が `window.CP_PROBE` の `start`。省いたら、アプリの既定：車とコースは今の定数、アシストは保存した設定（`Settings.assist`）、段階は `preset_levels()`、割り当ては `trigger`。既定を作るのは、`app.py` の1つの関数 `default_start(data, settings) -> StartSpec`。世界も3Dの場面（`render.Scene`）も、同じ1つの `StartSpec` から作る。いまは、場面を作った後に設定を読むので、設定を読む所を、場面より前へ移す | 出荷するふるまいを、検証の口から切り離す |
| 11 | 検証の口があるときの結果に、`start`（世界が、実際に使った車、コース、走らせ方。`sim` の `car_id`、`track_id`、`options` から取る）を足す。道具の確かめ `sim_ids` は「道具が期待する値と、`start` が同じ」に替える（名は `sim_ids` のまま）。期待する値は、渡した回は渡した値、渡さない回は、道具の側に置くアプリの既定（`input_reference.app_start()`）。`shipped` は、今までどおり見ない | 渡した値を、そのまま結果へ写すと、使っていなくても通る |
| 11の2 | 道具 run に、`--car ID`、`--track ID`（既定は、道具の既定）と、`--app-default`（開始の指定を渡さない）を足す。参照（世界の要約、1周の長さ）も、同じ車、コース、走らせ方で作る。指紋と照らすのは、筋書きの車、コース、走らせ方と同じ回だけ。全体の検証に、手順 `run-default`（`--app-default`、台本なし、120 tick）を足す（設計7.4では区切り4の仕事。既定の道を照らす道具が無い間を作らないため、前倒しする）。手順 `run-pack` は、`--car wide_test_car --track wide_test_loop` を付ける | 道具の既定と、アプリの定数は同じ値なので、違う id を渡す回が無いと、渡した id を捨てても見えない |
| 12 | ペダルの割り当ては、`PyxelInput.read(is_web, direct, pedals)`。`trigger` は今のまま。`button` は、トリガーの軸を読まず、アナログ値0。`r_stick` は、`GAMEPAD1_AXIS_RIGHTY` の上（負）をアクセル、下（正）をブレーキのアナログ値へ（−1〜1を超えた分は切る）。トリガーは読まない。キーと A、B は、どの割り当てでもデジタル値。直読みは `trigger` のときだけ呼ぶ（呼ぶかは、アプリが決める）。`trigger` でないのに `direct` を渡したら ValueError | 設計6.4。遊びは、入力アダプタに入れない決まりのまま |
| 13 | 大きい数字（`cp_ui/digits.py`）は、設計6.8のとおり。字の間は2画素、`big_text` は描いた幅を返す。無い字は ValueError。仮の表示に、囲み `speed` を、下の帯のすぐ上の右（x 252、y 170、幅66、高さ19）に足す。下に暗い矩形を敷き、速度3桁（頭の空きは、空けたまま）とギア1字を右にそろえる。値は、今の `CarView` の `speed_kmh` と `gear`。今の1行目の文字は、残す。「画面の中ほどを隠さない」決まりは、次の形に変える：空けておくのは、y が44〜170の全幅と、170〜190の真ん中（x が68〜252）。下の帯の両肩（左が `marks`、右が `speed`）だけが、170まで上がってよい | 実機でのご意見「速度がわからない」への、いちばん早い手当て。決まりを、許した所だけ、名を挙げて変える |

`assists.json` の中（値は、実装設計の「調整項目」の表。COUNTER だけは、段1の設計6.2の表）：

| 鍵 | 中身 |
| --- | --- |
| `items.<項目>` | `label`（画面に出す項目の名。英大文字。14字まで）、`low`、`high`（両端の言葉）と、段階1〜5の値の並び（どれも5つ） |
| `items.steer_curve` | `analog_k`、`digital_start`（押し始めの速さ。平均に対する倍） |
| `items.steer_speed` | `analog_full_s`、`digital_full_s`、`digital_return_s` |
| `items.speed_lock` | `ka`、`km` |
| `items.counter` | `gain`（0、1、1、1、1）、`margin`（0、0.05、0.15、0.30、0.50）、`rate`（1.0、1.7、2.0、2.5、3.0） |
| `items.throttle_curve`、`items.brake_curve` | `k` |
| `items.pedal_speed` | `throttle_press_s`、`throttle_release_s`、`brake_press_s`、`brake_release_s` |
| `items.dead_zone` | `dead` |
| `presets.analog`、`presets.digital` | 実装設計の既定の段階。アナログ 3、3、3、3、2、2、3、3。デジタル 4、3、4、3、3、3、3、3（項目の順） |
| `fixed` | 後ろの表 |
| `reverse` | 今のまま |

`fixed`（値は、地図の「試作から移せる物」15と、設計6章。前半で全部置く。まだ読まないものは `_notes` に「後半で使う」と書かず、同じ区切りの中なので、意味だけを書く）：

| 鍵 | 値 | 意味 |
| --- | --- | --- |
| `limit_mu_min`、`limit_min_speed_m_s` | 0.5、1.0 | 今のまま |
| `steer_full` | 0.97 | スティックの、ここから上は全倒し |
| `digital_ramp` | 0.60 | 押し始めから全速までの長さ（`digital_full_s` に対する割合） |
| `steer_rate_max_rad_s` | 1.0 | 舵の速さの上限（標準） |
| `counter_slide_from`、`counter_slide_to` | 0.95、1.35 | 滑りの強さが0から1になる、後軸の滑り（最大グリップの滑りに対する倍） |
| `counter_slip_min_rad` | 0.05235987755982988 | 車体の滑り角の下限（3度） |
| `counter_min_speed_m_s`、`counter_hold_s`、`counter_off` | 5.0、0.30、0.02 | 判定の速さの下限、戻しの時定数、0にする線 |
| `pedal_dead`、`pedal_full`、`pedal_analog_s` | 0.04、0.97、0.06 | ペダルの遊び、全踏み、アナログの踏む速さ（全域の秒） |
| `slip_from`、`slip_to` | 0.55、1.05 | 許容を下げ始める横の使用率と、下げ切る横の使用率 |
| `brake_target`、`brake_target_turning` | 0.97、0.80 | 前輪の制動の許容（直進、横の使用率1） |
| `rear_brake_target_low` | 0.15 | 後輪の制動の許容の下端 |
| `brake_recover_per_s`、`brake_cap_min` | 4.0、0.05 | ブレーキと後輪の倍率の、戻しと下限 |
| `drive_target`、`drive_target_low_rear`、`drive_target_low_front` | 0.97、0.30、0.55 | 駆動の許容（直進、後軸の下端、前軸の下端） |
| `drive_recover_per_s`、`drive_cap_min` | 1.6、0.06 | 駆動の絞りの、戻しと下限 |
| `drive_side_from_m_s`、`drive_side_to_m_s` | 1.0、4.0 | 駆動の許容を、横の使用率で下げ始める速さと、下げ切る速さ（細目26） |
| `coast_throttle`、`coast_from`、`coast_to`、`coast_min_speed_m_s` | 0.12、0.60、0.95、8.0 | エンジンブレーキの抑え。`coast_throttle` が0なら切れる |

検査（`controls.assist_problems(entry)`。`TableDef.check` から呼ぶ。`controls.py` から `datadefs` を読まない）：段階の並びは、広い意味で単調（等しい隣どうしは可、5つとも同じは不可）。`k` は0〜1。時間は0.02秒以上。対の順（`counter_slide_from` < `counter_slide_to`、`slip_from` < `slip_to`、`coast_from` < `coast_to`、`drive_side_from_m_s` < `drive_side_to_m_s`、許容の下端 ≦ 許容）。`digital_start` は0より大きく1以下。段階が1（OFF）の `gain` は0。範囲で書けるものは、表の定義の側に書く。

### 後半

前半の後のコード（主が確かめた）：`fixed` の値は `params.<鍵の名>` で入っている。段階の値は `digital_full_time`、`digital_return_time`、`digital_start`、`stick_dead`、`analog_counter_gain` などの名。ペダルの遊びは `params.pedal_dead`（`r_stick` のときの DEAD ZONE の値も、もう入っている）。`test_vehicle_handling.py` の世界には、`OPTIONS = tool_options()`（アシストON）が渡してある。

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 14 | `controls.step(params, state, frame, car, spec, surface_mu, steer_scale=1.0) -> Command`。`Command(steer, throttle, brake, rear_brake, shift, abs_active, tcs_active, counter)` | 細目7で、設計6.1の `options` は要らなくなった |
| 15 | 1 tickの順：入力の合成と扱いの決め → 舵（遊び → カーブ → 上限 → 緩和 → 切る速さ → 速さの上限）→ ペダル（遊び → カーブ → 踏む速さ）→ 後退の入れ替え → アシスト → 変速の指示 | 実装設計のとおり |
| 16 | 扱い（アナログかデジタルか）は、舵、アクセル、ブレーキごとに `ControlState` が持つ。始まりはアナログ。世界が車を置き直すとき（`_settle()`）に、状態ごと作り直す（今のまま） | 設計6.2 |
| 17 | デジタルの切る速さ：押している長さ（秒）を h、ramp ＝ `digital_ramp` × `digital_full_s` とすると、速さ ＝（上限か、いまの舵角の大きいほう）÷ `digital_full_s` ×（r0 ＋（r1 − r0）× min(1, h ÷ ramp)）。r0 ＝ `digital_start`、r1 ＝（1 − r0 × `digital_ramp` ÷ 2）÷（1 − `digital_ramp` ÷ 2）。平均が、ちょうど1÷`digital_full_s` になる。離したときと、逆側に残っている間は、`digital_return_s` で等速。h は、押す向きが変わったら0に戻し、中央を越えるまで数えない | 試作の式。r1 の式は、段階ごとの r0 に合わせた |
| 18 | 緩和の式は、設計6.2のとおり。滑りの強さは、上がりは即時、下がりは時定数。倍率（1 ＋（`rate` − 1）× 強さ）は、入力の向きに関わらず、切る速さと、速さの上限の両方に掛ける。上限の広げは、入力が後軸の流れる向きのときだけ。`Command.counter` は、上限を広げたtickで真 | 戻しが遅いと、逆側へ振り返す |
| 19 | 舵の速さの上限は、`limit_steer_rate(current, target, max_rate) -> float` を最後に掛ける（`max_rate` ＝ `steer_rate_max_rad_s` × `steer_scale` × 緩和の倍率）。`steer_scale` は、切る速さにも掛ける | 段3のAI車が、同じ関数を使う |
| 20 | `ControlState.limit` に、いまの舵の上限（緩和で広がった分も含む）を置く | 区切り4の運転役が読む |
| 21 | 後退の「押している」は、合成した値（遊び、カーブ、踏む速さの前）が `pedal_press_min` 以上で、かつ、遊びの後の値が0より大きいこと | 設計6.3。`r_stick` の遊びの中の値を、押していると数えない |
| 22 | アシストは `cp_core/assist.py` の1つの関数。状態は `ControlState` の中（上限3つと、前のtickに出した量3つ）。順は、ロック防止 → 巻き込み防止 → 駆動の絞り → エンジンブレーキの抑え。上限は、超えていれば「前のtickに出した量 ÷ 超えた割合」（下限つき）、超えていなければ、毎秒決まった速さで1へ戻す。前のtickに出した量が0なら、戻す側 | 試作の式 |
| 23 | 符号：制動の使用率 ＝ −（輪の使用率）×（車の前後の速度の符号）。駆動の使用率 ＝（輪の使用率）×（後退のギアなら −1、前進なら ＋1）。どちらも、0未満は0 | 後退中と、後ろへ滑っている間に、逆に働かせない |
| 24 | ロック防止は、前の2輪の、制動の使用率の大きいほうを、`brake_target` − (`brake_target` − `brake_target_turning`) × min(1, 前輪の横の使用率の大きいほう) と比べて、ペダルの上限を決める。巻き込み防止は、後ろの2輪の大きいほうを、`brake_target` −（`brake_target` − `rear_brake_target_low`）× f と比べて、`rear_brake` の倍率を決める。f ＝ clamp((後輪の横の使用率の大きいほう − `slip_from`) ÷ (`slip_to` − `slip_from`), 0, 1) | 設計6.5 |
| 25 | 駆動の絞りの内輪の見方は、2案（2輪の大きいほう、荷重の大きい輪）を両方作って測り、設計6.5の決めのとおり、LSDのロック率0.10、0.40、0.80の順に、出口の3秒の速度の伸びが並ぶほうを採る。どちらも並ばなければ、並びの崩れが小さいほう。採らないほうの式は残さない。測った表を報告に書く | 設計6.5 |
| 26 | 駆動の許容を、横の使用率で下げる分（f）に、clamp((ギアの向きの速さ − `drive_side_from_m_s`) ÷ (`drive_side_to_m_s` − `drive_side_from_m_s`), 0, 1) を掛ける。ギアの向きの速さは、前進のギアなら車の前後の速度、後退なら、その逆の符号（前進のギアで後ろへ動いていれば負なので、0）。つまり、止まりかけと、向きが逆の間は、直進の許容0.97だけで絞る（絞りそのものは切らない）。上限を戻す側へ回すのは、変速中だけ | 設計6.5の「毎秒1 m未満では働かせない」から変える。グラベルと坂では、空転させると駆動が0.85倍に落ちるので、0.97で保つほうが、よく登る（区切り2のレビュー）。線で切ると、毎秒1 mの前後を行き来する |
| 27 | エンジンブレーキの抑えは、アシストON、前進のギア、ブレーキが0.02未満、速さが線を超えるときに、アクセルの下限 `coast_throttle` × clamp(…)。始めは入れておく（区切り4の周回で決める） | 設計6.5 |
| 28 | アシストOFFなら、`rear_brake` は1、`abs_active` と `tcs_active` は偽、状態の上限は1 | 途中で切り替える口は、まだ無い |
| 29 | 世界は、直近の `Command` を `sim.command` に持ち（始まりは、何もしない値）、`car.step` へ `rear_brake_scale` を渡す。仮の表示に、`ABS`、`TCS`、`CNTR` の印を、囲み `marks`（x 2、y 180、幅66、高さ9。印が1つも無いときは作らない）で出す。値は `CarView` に3つの bool を足す。見本データは、極端な値が3つとも真、ふつうの値が3つとも偽。守りのテストの直し方は、細目13と同じ（左の肩） | 設計6.8。試走で、効いていることが分かる |

## やること

### 前半

1. **走らせ方**（細目1、2、4、9）：`cp_core/options.py`、`Sim` の引数、`tools/input_reference.py`、世界を作っている全部の所（地図の「入口」の7。テスト、`selftest_break.py` の置き換えの文を含む）。足したファイルとテストを、`tools/verify.py` の `AREAS` と、規則ファイルの当て先に足す（前半も後半も。`options.py`、`digits.py`、`assist.py`、`tests/control_rig.py`、新しいテスト）。
2. **定義データ**（細目5〜8）：`assists.json`、`datadefs.py` の `ASSIST_FIELDS`、`controls.resolve()`、`preset_levels()`、`assist_problems()`。壊した場合（`BROKEN`）と、壊す件（段階が単調でない、対の順が逆、時間が短すぎる、プリセットの項目が欠けている）。
3. **開始の指定**（細目3、10、11）：`app.py`、`web_bridge.py`、`run.py`、`web_smoke.py`、`fingerprint.py`（筋書きに `options` を足す。値は `tool_options()`）。既定（`default_start()`）は、テストで、車、コース、`Settings.assist` の真と偽、アナログとデジタルの組の取り違えまで見る。
   - 道具で落とす壊す件：アプリが、渡された走らせ方を捨てて既定で走る（既定と違う段階の組を渡すので、`run` の `sim_ids` で落ちる）、渡された車かコースの id を捨てて定数で走る（`run-pack` で落ちる）、既定のアナログとデジタルの組を入れ替える（`run-default` で落ちる）。
   - ソースを読む守りのテストで落とす壊す件：結果の `start` を、`self.sim` からでなく、渡された値から写す、3Dの場面だけを、定数の車とコースで作る（どちらも、正しく走っている間は、道具では見えない）。
   - 今ある2件（`run_pack_app_track_id_differs_from_the_tools`、`run_app_track_id_is_not_in_the_data`。アプリのコースの定数を書き換える）は、開始の指定を渡す回では、落ちなくなる。`--app-default` の回へ移して作り直す。
4. **ペダルの割り当て**（細目12）：`tests/test_input_pyxel.py` に、3つの割り当て × デスクトップ版とブラウザ版の読む軸の集まりと、値の向き。偽のコントローラーの筋書きは、`trigger` のまま（`r_stick` をブラウザ版で通すのは、選ぶ画面を作る「操作設定と保存」の区切り）。
5. **大きい速度の表示**（細目13）：`cp_ui/digits.py`、`tests/test_digits.py`、はみ出しの検査の見本（速度999、ギアR）。`tests/test_screens.py` の守りのテストは、次のとおり直す（弱めない）：中ほどを空けるテストは、許した囲みの名（`speed`）と、その x と y の範囲を挙げ、ほかの全部には、今までの線（44と190）を掛ける。文字と下地のテストは、`speed` だけ「下地の矩形が1つと、数字の矩形」と読む。`.claude/rules/ui.md` の31行と、`screens.py` の頭の注も直す。数字が変わるtickで、描き直しの前後の違う画素（`scene_stale_max_px`、上限2,000）に収まるかを、測って報告に書く。巡回の画像を1枚見て、読めることを報告に書く。

前半の終わりに、`fingerprint: OK scenarios=4 … problems=0`（取り直しなし）と、`verify --all` の合格。

### 後半

6. **操作補正**（細目14〜21）：`controls.py` を作り替える。台本を作る補助 `tools/claude/make_drive_scripts.py` の逆算（角度 ÷ 上限）を、遊び（道具の段階では0.03）と `steer_full` を通す形に直す。
7. **アシスト**（細目22〜28）と、世界へのつなぎ（細目29）。印の文字の命令が増えるので、`selftest_break.py` の、道具 tour の件の `problems=19`（2件）も直す。
8. **場面のテスト**：設計6.6の12場面。場面を回す部品は `tests/control_rig.py`（pytest が集めない名。`tests/reference_cars.py` と同じ扱い）に置き、テストは `tests/test_control_scenes.py`。
   - 場面は、平地、`controls.step` と `Car.step` を直につないで回す（世界は通さない）。入力は、必ず入力フレームで渡す（舵角を直に渡さない）。走らせ方は、ことわりが無ければ、`tool_options()`（アナログの組は曲線が段階1、デジタルの組は既定）。
   - 円から始まる場面（4、7）は、`test_vehicle_handling.py` の `on_the_circle()` と同じ運転で円に乗せ、操作補正の状態（舵角の指令、ペダルの量）を、車の今の値から始める。「その円の舵角のまま」は、上限と遊びから逆算したスティックの値で保つ（上限を超えるなら全倒し）。円に乗せる運転は、`control_rig.py` へ移し、両方のテストが読む。
   - 逆へ切る操作は `scenes.py` の `counter()` の式。キーの場合は、合わせる段階（滑り角に比例した舵）を、大きさ0.5以上なら押す、未満なら離す、に置き換える。ペダルは、キーの場合もアナログ値で渡す（場面4と5の両方）。`counter()` の0.2、0.35、0.4は、車へ渡る値なので、ペダルの遊び（0.04〜0.97）から逆算した入力にする。
   - 3の場面で「逆へ切る操作が始まった」を求めるのは、カザネの時速50〜100 kmの5つ。120 kmは、滑り角が8度に届かないまま走り切る見込み（場面の計算では5度）なので、滑り角の線だけを見る。シロガネは、始まった組の数を報告に書く。
   - 5の場面は、テストでは、段階1（OFF）と3（既定）を24組、段階2、4、5を6組（反応0.25秒、戻しの遅れ0.15秒）で、4車種 × スティックとキー。「始まった組が10組以上」の線は、24組を回す段階1と3にだけ掛ける。6組の側は、始まった組の下限を別に置く（スティックで、カザネとシロガネは5、ツバメとアラシは3の見込み。測って、実測から1つ引いた数にする。0にはしない）。全部の組（5段階 × 24組 × 4車種 × 2操作）は、`python3 tests/control_rig.py` で1度回し、設計6.2の表と同じ形で報告に書く。
   - 1、2、10は、カザネのほかの車でも回し、値を報告に書く（線は、10だけが4車種）。
   - 10に、世界（アカネ・ショート）で、グラベルの壁ぎわに、壁へ向けて止めた所からの脱出を足す。`tests/test_vehicle_handling.py` の、壁へ向けた脱出のテストを、アシストONとOFFの両方で回す（同じファイルのほかの脱出のテストも、世界の走らせ方を、はっきり渡す）。
   - 11は、時速80 kmのほかに、時速100 kmからも回す（区切り2の後、アシストなしでは、4車種とも29〜65度まで回った）。線は同じ。
   - 線の無い場面を1つ測って、報告に書く：半径50 m・0.7 Gの円から、外側の2輪だけが芝に落ちて、全開のまま2秒。アシストONとOFF、4車種の、最大の滑り角。
   - どの場面も、場面が成り立っていること（舵が切れた、滑りが起きた、逆へ切る操作が始まった、減速した）を、線と一緒に見る。何も起きずに通る形にしない。
   - テストの時間は、合わせて15秒まで。超えたら、間引いた所を報告に書く。
9. **台本と写し**：走る台本と壁の台本は、下限かテストが落ちたら作り直す（区切り2の頼みの文の「台本」と同じ決まり）。写しは、最後に1度だけ `--update`（主が、写しだけを別のコミットにする）。動いた項目と、その理由を報告に書く。
10. **壊す件**：緩和の向きを逆にする、緩和を外す、緩和の倍率を戻しに掛けない、舵の速さの上限を外す、ロック防止を外す、後輪の倍率を世界が渡さない、駆動の絞りを外す、駆動の絞りの符号を後退で逆にする、止まりかけでも横の使用率で許容を下げる、押し始めの遅さを外す、遊びを外す、直前の扱いを保たない。どれも、狙ったテストが落ちることを `--only` で見る。今ある `test_controls_` の件の、置き換えの文も直す。
11. **文書**：規則ファイル `controls.md`（8,000バイトまで。`assist.py`、`options.py`、`control_rig.py` を当て先に足す）、`input.md`、`web.md`（`PROBE_KEYS`）、`sim-core.md`（世界の引数、`sim.command`）、`ui.md`（大きい数字）。実装設計の「操作補正」の COUNTER の表の値、緩和を車速で絞らない決め（「周回での確認と残る課題」と「批評の中で」の段落）、アシストの表（後輪だけを抜く形）、定義データの表 `assists` の説明（262行の辺り）、「ディレクトリとモジュール」の表。`.claude/rules/tools.md` の、アプリの口の環境変数の一覧（`CP_SMOKE_START`）。言葉の表の「アシスト」の行（置き場と、エンジンブレーキの抑え）。根の `CLAUDE.md` は直さない（規則ファイルの目次の「操作補正の最小版」は、主が直す。直す文を、報告に書く）。期限が「操作補正とアシスト」の区切りの印（`grep -rn '操作補正とアシスト」' clipping_point tests tools .claude` で引ける）を、消すか、次の時へ直す。

6.6の線を満たせない場面が残ったら、値（`fixed` と `items` の値だけ。式と、車の値は動かさない）を3巡まで直す。それでも残れば、いちばん近い値を採り、テストには「測った値＋1割」を置き、注に設計の線との差を書いて、報告の頭に挙げる。1、2、10だけは、必ず満たす（満たせないときは、止めて報告する）。

## 回す検証

途中は `check`、`test`、触れた件の `selftest_break.py --only`、`--plant-only`。それぞれの回の最後に `python3 tools/verify.py --all` を1回。selftest-break の全件は回さない。web-smoke が `reason=slow_environment` の2で終わったら、数分おいて `web_smoke.py` だけを回し直す。

`controls.step` の1回の時間（アシストON）と、世界の1 tickの時間を、デスクトップ版で測って報告する（目安は、`controls.step` が8 µs以下）。

## 範囲の外（直さずに報告する）

車両モデルの式と車の値、コース、運転役と drive（区切り4）、設定の画面と保存する項目（区切り11）、MT（区切り7）、セッティング（区切り10。`steer_scale` の口だけ置く）、`docs/design/stage1.md`、`docs/worklog.md`、`docs/handoff.md`、`docs/canon/`、`spikes/`。
