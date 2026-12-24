# 実装役への頼み：段1 区切り11「操作設定」

> 要約：操作設定の画面（OPTIONS）を作り、調整8項目の段階、ペダルの割り当て、音量を替えられるようにして、保存する。タイトルとポーズから開く。ポーズから替えた値は、走行へ戻った最初のtickから効く。
> 頼みの文のレビュー（結果は `docs/reviews/stage1-k11-request.txt`。通った25件）を反映した（2026-12-24）。区切り9、10と、スワイプの舵の後のコードと、もう1度照らして直した（同じ日。直した所は、細目3、7、10、13、17、20、21と、下の「やること」）。実装は2回に分ける。画面の見本は `docs/requests/stage1-k11-options.png`。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段1 区切り11：操作設定（1回目か2回目かは、頼むときに伝える）
【設計】`docs/design/stage1.md` の8.7、2.5、8.3、11章の表の11の行。実装設計（`docs/design/overview.md`）の「調整項目」「画面とシーン管理」「保存するもの」。正本 `docs/canon/planning.md` の「操作・HUD・サウンド」の、操作の補正の所
【コミット】しない。gitは `status` と `diff` だけ。

## 先に読むもの

1. 規則ファイル `.claude/rules/flow.md`、`ui.md`、`save.md`、`controls.md`、`input.md`、`sim-core.md`、`data.md`、`fingerprint.md`、`web.md`、`web-smoke.md`、`audio.md`（区切り9で足した）、`setup.md`（区切り10で足した）、`touch.md`（スワイプの舵）、`verify.md`、`tools.md`
2. 地図 `docs/reviews/stage1-maps2.txt` の「sound_setup」の節の、[8.7] の食い違いと「決めないと作れない所」、「危ない所」の保存と操作設定の行
3. いまのコード：`cp_core/flow.py`、`views.py`、`profile.py`、`storage.py`、`controls.py`（`ITEMS`、`resolve()`、`preset_levels()`、`ControlState`）、`options.py`、`sim.py`、`cp_ui/screens.py`、`fixtures.py`、`check.py`、`cp_app/app.py`、`audio.py`、`input_pyxel.py`、`input_touch.py`、`web_bridge.py`、`data/assists.json`（項目の `label`、`low`、`high`、`presets`）、`tools/run.py`、`flow_scenarios.py`、`audio_reference.py`、`fingerprint.py`、`check.py`、`web_smoke.py`、`tools/web/webrun.js`、`fake_gamepad.js`

## 回の分け方と、終わりの状態

どちらの回も、終わりに `python3 tools/verify.py --all` が合格すること（写しの取り直しは、下の行のとおりに行った状態で）。

| 回 | 細目 | 終わりの状態 |
| --- | --- | --- |
| 1回目 | 1〜9、19 | アプリは、操作設定を読んで走行に使い、選択の画面で決定した変速とアシスト、いまの視点を保存する。`Sim.set_options()` があり、テストで見ている（呼ぶ所は、まだ無い）。データの版の見張りがある。画面の名、項目の並び（`TITLE_ITEMS`、`PAUSE_ITEMS`、`FLOW_SCREENS`）、台本 `flow_menu` は、まだ変えない（字と組み立てが無いと、タイトルが描けず、台本が別の項目を選ぶ） |
| 2回目 | 10〜18 | 画面 `options` があり、替えた値が、走行、保存、音量へ届く。煙テストの2本と、文書まで済む |

保存する項目の一覧の写し（`tests/snapshots/profile_schema.json`）は、1回目に形が変わる。実装役が、作業ツリーで `python3 tools/fingerprint.py --update` を回す（変わるのが、この写しと、細目19で新しくできる `data_versions.json` だけであること。指紋の写しは動かない）。主が、`profile_schema.json` を別のコミットに分ける。`data_versions.json` は、実装のコミットに入れる。

### 1回目の結果から、2回目へ（2026-12-24）

1回目は済み（主が、別のやり方でも確かめた）。2回目は、いまのコードの次の口を使う。

- 名：鍵ごとの組は `SavedKey`（`SETTINGS`、`CONTROLS`）。読み込みは `load_all()`、書くのは `Keeper.keep()`。既定の操作設定は `default_controls(読み込んだ定義)`、既定の開始の指定は `default_start(設定, 操作設定)`。注と規則では、`keep` を「保存の係」と呼ぶ（「保存の口」は `SaveStore`）。
- `options` を閉じるとき：先に `Flow._controls` を替えてから、`Flow._save(replace(self._settings, 音量2つ, view=self.viewpoint))`。`_settings` は決定済みの値だけなので、決定していない変速とアシストは混ざらない。
- 「変わっていれば差し替える」の比べる相手は、`options` を開いた時の操作設定。世界の走らせ方とは比べない（開始の指定で始めた回は、世界の値と、保存の値が違う。比べると、開いて閉じただけで、渡した値が上書きされる）。
- 世界へ渡す走らせ方は `replace(self.session.options, 段階の2組, pedals)`。`self._start` の走らせ方も、同じ3つを替える。次に始める走行は、`default_start(self._settings, self._controls)` が拾う。
- 道具とテストが `Flow` を作る所は、`tools/input_reference.py` の `make_flow()` と `nothing_saved()`。
- `flow_scenarios.py` の `saved`（ふつうの保存にあるはずの値）は、できている。`flow_menu` に、`(形式バージョン, 値)` の形で2つの鍵を足す。
- ポーズの項目が増えると、下を押す数がずれるテスト：`test_flow.py` の `ENTRIES`、`at("result")` と、保存のテスト。
- 大きさの上限の際にある規則ファイル（バイト）：`controls` 7,999、`flow` 7,997、`ui` 7,995、`web-smoke` 7,973、`input` 7,961、`sim-core` 7,956。`options.md` の空きは約2,700。根の `CLAUDE.md` は200行ちょうどで、行は足せない（行の中は直してよい）。
- まだ残っている古い文：`input_pyxel.py` の `read()` の注、`input.md` の `r_stick` の落とし穴、`save.md` の最後の行（再読み込み）、`options.md` の頭と「いつ書くか」、言葉の表の、画面の表記（OPTIONS、両端の言葉、PRESET、割り当て、音量）。

## 主が決めた細目

### 保存（`cp_core/profile.py`、`storage.py`）

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 1 | 操作設定は、設定とは別の型 `ControlSettings`（`analog_levels` と `digital_levels`：8つの整数の組。並びは `controls.ITEMS`。`pedals`：割り当ての名）、別の鍵 `controls`、形式バージョン1。`settings` の項目と既定値は、替えない（既定値は、型の中のまま。定義データへは移さない） | 前にお渡ししたHTMLと行き来しても、`settings` の退避が起きない |
| 2 | 操作設定の既定は、型の中に持たない。読み込みの関数が、既定の値を引数で受ける（定義データの `presets` と、`trigger`。壊れた値を、既定で書き直す所も） | 段の途中で既定を変えても、保存した人の値は変わらない |
| 3 | 読み込みの扱い（壊れた値の退避、新しい形式バージョン、保存先が読めない）は、`settings` と同じ表。2つの鍵を、同じ関数で読み、鍵ごとの違い（鍵、形式バージョン、読み書きの関数、移行の表）は、組で渡す。片方が壊れていても、もう片方は、ふつうに読む。まとめて読む口は `load_all(store, 既定の操作設定) -> Saved(settings, controls, notice, writable)`。`writable` は、書いてよい鍵の集まり。知らせは1行で、`settings` のほうを優先 | 同じ決まりを、2か所に書かない |
| 4 | 一覧 `schema()` は、鍵ごとの、形式バージョン、項目、型、範囲、選べる値にする（いまの「割り切り：」の印を片づける）。`tools/fingerprint.py` の `read_schema_snapshot()`、`compare_schema()`、最後の1行の `fields=`、`tests/test_fingerprint.py`、`tests/test_profile.py` も、新しい形に合わせる | 範囲と選べる値の変更で、形式バージョンの上げ忘れを拾う |
| 5 | 保存の往復（`selfcheck`）に、`controls` も入れる（見本は、全部の段階と割り当てが、既定と違う値）。道具 run と煙テストが、保存先の中身を自分で読んで照らす所も、2つの鍵にする | |
| 6 | 書く係は `profile.Keeper(store, saved)`。口は1つ：`keep(settings, controls) -> 知らせの文か空`。**比べる元は、最後に読めたか、書けた値**。違う鍵だけを、鍵ごとに1回書く。書けなかった鍵の「比べる元」は、進めない（次に書く時に、また書く）。`writable` に無い鍵には、書かない（知らせも返さない。起動時の文が、もう出ている。**区切りのレビューの後に変えた：値が替わっていれば、残らないことだけを知らせる**）。`Flow` は、この口を引数で受ける（下の7）。`cp_core` のテストは、偽の口を渡す | 誰が、何と比べて、いつ書くかを、1か所にする |
| 7 | `Flow` の作り方を `Flow(data, saved, keep, start=None)` に変える（設計8.3の `Flow(data, settings, notice, start)` から変える。主が、設計を直す）。`saved` は上の3の `Saved`。`keep` を呼ぶのは、次の2つの時だけ：(a) 選択の画面で決定したとき。設定に、選んだ変速とアシスト、いまの視点を入れる。(b) 画面 `options` を閉じたとき（2回目）。設定に、音量2つと、いまの視点を入れる。**選択の画面で替えただけで、決定していない変速とアシストは、(b) では入れない**。返った文が空でなければ、知らせを、それに替える（起動時の文より新しい。書けても、前の文は消さない）。ポーズは知らせを持たない（次のタイトル、選択、リザルト、`options` で見える）。起動時と、走行中の視点の切り替えでは、呼ばない。保存先を切り替えた時の文（`selected.notice`）があれば、アプリが、`Saved` の `notice` をそれに替えてから `Flow` へ渡す（いまと同じく、切り替えの文が先） | 走行中に書くと、引っ掛かる。起動時に書くと、道具の「ふつうの保存が無い」が落ちる |
| 8 | 書けなかったときの文：`NewerVersionError` は、いまの `NOTICE_NEWER_VERSION`。それ以外の `StorageError`（`StorageFull` も）は、新しい文 `NOTICE_NOT_SAVED` = `SAVE FAILED. CHANGES WILL NOT BE KEPT`。`NOTICES` に足す（`tests/test_storage.py` の、文の数も） | いまの4つに、「書けない」に当たる文が無い |

道具の確かめの直し（1回目）：`tools/run.py` の `save_main` は、いま、どの回でも「名前空間 `main` のファイルが0件」を見る。`flow_drive` は、選択で MT とアシストOFF を決定するので、`main` の `settings` ができる。画面を進める筋書きの表に、**終わりに、ふつうの保存の名前空間にあるはずの鍵と値を、数と字で手で持たせる**（`flow_drive` は `settings` だけ。変速 MT、アシストOFF、ほかは既定）。道具が、封筒を開けて照らす。名前空間は `main`。`--pack` を重ねた回は `pack_<名>` で、そのときは `main` のファイルが0件であることも見る。ほかの回は、いままでどおり0件。確かめごと外さない。

### 世界（`cp_core/sim.py`）

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 9 | `Sim.set_options(options)`：段階の2組とペダルの割り当てだけを替える。変速、アシスト、セッティングが、いまと違えば `ValueError`。世界は、作るときに引いた `assists` の項目を持ち続け、値を引き直す。`ControlState` の欄は、`brake_cap`、`rear_brake_cap`、`throttle_cap` を1.0に、`brake_sent`、`throttle_sent` を0.0に戻し、**ほかの11欄は、そのまま**。セッティングの分（車の値と、`steer_scale`）は、触らない。合格の線：(1) 替えた後の `control_params` が、同じ項目と新しい走らせ方から作った `resolve()` と同じ。(2) 欄ごとに、保つか戻すかを照らす（欄の名の並びと、突き合わせる。後から欄を足したら、決めるまで落ちる）。(3) 同じ値で呼んでも、要約が変わらない。(4) MT、アシストOFFの世界でも替えられる | 走っている車が、替えた瞬間に跳ねない。`options` だけを替えて、値を引き直さない誤りは、画面の筋書きでは見えない |

### 画面（`cp_core/flow.py`、`views.py`、`cp_ui/screens.py`、`cp_app/app.py`）

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 10 | 画面 `options`。開く所は2つ：タイトルの2つ目の項目 OPTIONS、ポーズの項目 OPTIONS（RESTART と FINISH の間）。閉じると、開いた画面へ戻る（カーソルは、いまの決まりのとおり、始めの項目。どちらの画面でも、そのまま決定で走行へ進める）。積み重ねには、下の画面を残し、**`view()` は、`options` を開いている間、`options` だけを返す**。**3Dの絵を描くのは、`view()` の並びに走行があるとき**（いまの「世界があるとき」から変える。主が、設計8.3を直す）。だから、ポーズから開いても、背景は黒（見本のとおり）。検証の口の `scene_report()` も、同じ条件にする（直近に描いた `Picture` の `shot` が無ければ、`scene` は null。世界の有無で見ると、黒い絵を、3Dの判定へ渡す） | 重ねると、HUDとポーズの字の上に、13行の字が載って読めない。カーソルは1つなので、下のポーズの値を、`options` の番号で引くと、範囲の外になる |
| 11 | 替えた値を世界へ渡すのは、`options` を閉じたとき（世界があり、段階か割り当てが変わっていれば、`Sim.set_options()` を1回）。ポーズの間は世界が進まないので、走行へ戻った最初のtickから効く。同じ3つの値は、いまの走行の開始の指定（AGAIN と RESTART が使う）と、次に始める走行の既定にも入れる | やり直しで、古い値に戻らない |
| 12 | 行の並び（上から）：BACK（始めの項目）、CONTROL（扱いの切り替え。ANALOG／DIGITAL）、その扱いで意味のある調整項目（アナログ7つ、デジタル5つ。並びは `controls.ITEMS`）、PEDALS（TRIGGER／BUTTON／R-STICK）、SFX VOLUME（0〜10）、BGM VOLUME（0〜10）、PRESET。上下で行、左右で値、決定は BACK と PRESET だけ、戻るは「閉じる」。左右は、端で止まる。扱いを切り替えても、カーソルは CONTROL の行のまま | |
| 13 | 開いたときの扱い：直近の走行の、舵の扱い。`Flow` が、世界を進めた更新のたびに控える：`Sim.control.steer_is_digital` が真なら DIGITAL、偽で舵角の指令（`control.steer`）が0でなければ ANALOG、どちらでもなければ、前の控えのまま。始まりは ANALOG。画面で切り替えたときも、同じ控えを書き換える。開いた時に `Sim.control` を読まない（RESTART、AGAIN、RETURN TO TRACK で、始まりのアナログに戻っている）。テスト：キーで走った後、RESTART と RETURN TO TRACK の直後（舵を切る前）に開いても、DIGITAL。スワイプの舵で走った後は ANALOG（舵だけで決める。スマホは、ペダルがデジタル操作なので、PEDAL SPEED は DIGITAL の側にある。スマホだけの行は足さない） | いつも ANALOG で開くと、キーだけの人が、走りに効かない組を替えて、気づかない |
| 14 | 置き場は、見本のとおり（主が、`cp_ui` の部品で描いた。左がアナログ、右がデジタルで、保存の知らせが出た時。命令は約100個、はみ出し0）。項目の名と両端の言葉は、定義データの `label`、`low`、`high` を、そのまま出す。段階は、5つの目盛り（いまの段階まで塗る）と数字、音量は10の目盛りと数字。選ぶ値（CONTROL と PEDALS）は、並べて出し、選んでいる値を黄色にして、下線も引く（見本には、まだ下線が無い。色だけに頼らない）。まとまりの間を、3画素ずつ空ける。PRESET の行は `PRESET (ANALOG)` のように、どちらを戻すかを出す。見本データの変種：ふつうの値は、DIGITAL、知らせなし。極端な値は、**ANALOG**（行がいちばん多い）、段階5、音量10、いちばん長い知らせ。逆の組（ANALOG で知らせなし、DIGITAL で知らせあり）は、テストで組み立てて、はみ出しを見る | 変種は2つだけなので、いちばん詰まった形を、検査に掛ける |
| 15 | ほかの画面の直し：ポーズの囲みを (96, 52, 128, 117) に広げる（6行になると、いまの囲みでは、いちばん下の行の帯が、案内の字に2画素かかる。はみ出しの検査は、字どうしの重なりしか見ない）。`web_smoke.py` の、ポーズの囲みの範囲も直す。タイトルの案内は `UP/DOWN ROW  Z/A OK` にする | |
| 16 | PRESET は、いま表示している扱いの8項目だけを、定義データの既定へ戻す（ペダルと音量は、戻さない）。戻す前に聞かない | 設計8.7 |
| 17 | 音量：鳴らす側に、音量を替える口（`AudioPlayer.set_volume()`）を足し、アプリが、更新のたびに `Flow` の値を渡す。SFX VOLUME を替えた更新では、変速の音を1つ、試しに鳴らす（`AudioPlayer.sample(effect)`。`effect` は、アプリが、走行中の変速の音と同じ式と強さで `effect_sound()` から作る。音量の割合だけを書くと、走行中の5倍の大きさで鳴る）。`sample()` は、替えた後の音量を掛けて、`resume` を付けずに鳴らし、数を1増やすだけ。「鳴っている」の控え、効果音の残り、縁石には触れない（だから、`SILENT` では、鳴り終わりまで切れない）。テストは、書いた大きさを、数で照らす。結果の `audio` には、別の名 `samples` で数える（`effects` には足さない）。参照の `tools/audio_reference.py` の `Listener.report()` にも `samples` を足す（既定は0。道具 run は、辞書を丸ごと比べる。画面を進める筋書きの回だけ、表の数を入れて照らす）。結果には、`audio` とは別の鍵 `sfx_volume` も足す（鳴らす側が、いま使っている音量。設定や `Flow` の値を写さない。画面なしで回す口と、ブラウザ版の両方）。端で値が変わらなかったときは、鳴らさない。BGM VOLUME では、鳴らさない（BGMは段3まで無い） | 区切り9の道は、メニューの間、いつも「音なし」を渡すので、そこには載せられない |
| 18 | ペダルの割り当てを替えても、メニューの間の操作は、いままでどおり（メニューは、ペダルを使わない）。テスト：3つの割り当てのどれでも、キーと、コントローラーのボタンで、`options` を開いて、TRIGGER へ戻して、閉じて、走れる（詰みが無い）。押しっぱなしの繰り返しは、入れない（段階は5つ、音量は11段。1押しで1つ） | |

### 見張り（`tools/check.py`、`tools/fingerprint.py`。1回目）

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 19 | データの版の見張り（設計2.5）：車とコースの、走りに効く値の要約と `data_version` を、写し `tests/snapshots/data_versions.json` に置き、check の新しい節 `versions` が照らす。**要約から除く鍵を並べる形**にする（後から足した鍵が、黙って外れないように）：車は `id`、`name`、`data_version`、`pace`、`shape`。コースは `id`、`name`、`data_version`、`corners`、`mesh`、`scenery`（`_notes` は、どちらも読み込みで落ちる）。スタートライン（`line`）と表の刻み（`table`）は、要約に入る。`assists.json` は入れない（版を持たず、人の設定でも変わるため。理由を注に書く）。写しと、値か版が1つでも違えば1で、文を分ける：値が違い、版が同じ＝「版を上げ忘れている」。版が違う＝「写しを取り直す」。写しを書く口は、`python3 tools/fingerprint.py --update` に足す（値が違うのに、版が同じなら、何も書かずに1）。この写しは、ふるまいの写しではないので、定義データの変更と同じコミットに入れてよい（`fingerprint.md` と `data.md` に書く）。版は、いまの値を1として始める（`data.md` の「段1の間は1のまま」の文を直す） | 「版が同じなら落ちる」だけだと、版を上げて写しを取り直し忘れた後の変化が、通る。段2で、リプレイと記録が、データの版を見る |

### 道具（2回目）

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 20 | 画面を進める筋書き `flow_menu` に、ポーズ → OPTIONS → THROTTLE CURVE を1つ右へ、SFX VOLUME を1つ左へ → 閉じる → RESUME → 走行を足す。**入れる所は、最後の RESTART の後の、いまの「ポーズのボタンで開けて閉じる」と、視点の切り替えの、さらに後**（前に入れると、新しい世界になって、差し替えを1度も通らない。いまの2つは、残す。視点は、閉じた時の値が保存されるので、この順ならバンパー）。1つ目のポーズは、FINISH が5つ目になるので、下を1回足す（足さないと、OPTIONS が開く）。その後の番号（`parts`、`earlier`、`held_ticks`、`sim_ticks`）は、全部数え直す。参照は、`parts` に `RETURN` と同じ形の印（`CHANGE`）を足し、そこで `Sim.set_options(替えた後の走らせ方)` を呼ぶ（アシストの上限と、前のtickの量を戻すので、同じ所で呼ばないと、要約が違いうる）。`start` は、世界を作る値のまま。表に足す欄：終わりの走らせ方 `end_options`（結果の `start` の期待は、これで見る）、ふつうの保存にあるはずの鍵と値（`settings` の SFX 7 と、バンパーの視点。`controls` の THROTTLE CURVE）、試し鳴らしの数（1）。値は、数と字で手で書く | 替えた値が、アプリと画面の操作を通って、世界、保存、音へ届くこと |
| 21 | 煙テストに2本（どちらも、時間の線は見ず、ほかの筋書きと同時に回す組）。(a) `options`：何も渡さずに開き、キーで OPTIONS を開いて、CONTROL を切り替え、STEER SPEED と SFX VOLUME を替えて閉じる。**同じ文脈で読み直し**（`webrun.js` に引数を足す。`file://` でも、読み直した後に `localStorage` が残り、2度目の開始のクリックも通ることは、主が確かめた）、2度目だけに検証の口を渡して、走行まで進める。1度目の手は、`play` と同じ `{at, key, hold}` の形で書く（`wait` は、検証の口が置く印を待つので、何も渡さない回では、時間切れになる）。2度目は、手を行わず、`ticks` と、決定を2度押す台本（`tools/input_script_menu.json`）だけを渡し、**`start` は渡さない**（渡すと、保存した操作設定を使わない。渡していないことを、テストで見る）。検証の口を差し込むのは、読み直しの後だけ。見ること：結果の `start`（世界が使った段階。`app_start()` の、デジタルの組の STEER SPEED だけを替えた値）と `sfx_volume` が、替えた値（道具の側に書いた数）と同じ。`localStorage` の中身だけでは、合格にしない。(b) `r_stick`：開始の指定で割り当てを R-STICK にして、偽のコントローラーの右スティックを、上へ1、下へ1倒す。見ること：直読みの回数が **0**（いまの共通の確かめは、回したtickと同じことを求めるので、割り当てごとの期待にする）、入力の跡で、上の区間は `throttle_analog` が1000、下は `brake_analog` が1000、車の速さが、上で増え、下で減る。速さは、終わりの要約から見る：最高速 `top_speed_mm_s` が下限以上、「最高速 − 終わりの速さ（`vx_mm_s` と `vz_mm_s` から）」が下限以上、`reverse_count` が0（下限は、実測の9割を `tools/budgets.json` に置く）。予定は `PAD_STAGES` と別に持ち、区間の長さも、別の値を `budgets.json` に置く（いまの30 tickでは、速さが付かない。下の区間は、止まる前に終わる長さにする。止まって0.5秒で後退に入る）。偽のスティックは、先に、右スティックの上下の軸をわずかに動かしておく（`input.md` の落とし穴） | 保存の持続と、右スティックを、実物のブラウザで通す。保存した値で始まる道を、アプリに通す回が、ほかに無い |

## やること

壊す件（どれも、狙ったテストだけを `-k` で回し、足したら `--only` で1度は回す）：

- 1回目：保存しない、起動時に書く、値が変わっていないのに書く、書けなかった後に書き直さない、書いてよくない鍵に書く、`controls` が壊れているときに `settings` まで退避する、既定を型の中の値で埋める、決定していない変速を保存する、`set_options` が値を引き直さない、アシストの違いを受ける、舵角を0へ戻す、アシストの上限を戻さない、版の見張りが値の変化を見ない（車とコースで1つずつ）、版を上げただけで通る、写しの取り直しが、版の上げ忘れを通す。
- 2回目：PRESET が両方の扱いを戻す、替えた値が世界へ届かない、AGAIN で戻る、`view()` が下の画面も返す、ポーズから開いて3Dを描く、割り当てが入力アダプタへ届かない、音量が効かない、試し鳴らしが次のtickで切れる、読み直すと戻る（読むが、使わない）、いつも ANALOG で開く。
- いまの件 `test_logic_screen_without_registration` は、登録の無い画面の名に `options` を使っている。2回目で本物の名になるので、別の名（`theater`）に替える。
- いまの件の期待の語（1回目）：`fields=6` を直に書いた所が8か所ある。一覧に `controls` の項目が入ると外れるので、道具の側の数から組み立てる定数にまとめる。`updated=2` を照らす件 `control_fingerprint_update` と、節 `versions` が増えて外れる `check_all_sections_data_unknown_key` も直す。道具 run の確かめを足したら、`CHECKS_PACK` などの数も直す。`--plant-only` は、期待の語のずれを見ない（全件まで気づけない）ので、直した件は `--only` で回す（`fingerprint_`、`control_fingerprint`、`check_all`）。

直すテスト（項目の並び、画面の名、一覧の形を、字で固定している）：`test_flow`、`test_views`、`test_fixtures`、`test_screens`、`test_options`、`test_storage`、`test_profile`、`test_fingerprint`、`test_sim`、`test_run_tool`、`test_web_smoke`、`test_tour`、`test_flow_scenarios`、`test_check_tool`、`test_audio`、`test_audio_tool`（2回目。`samples`）。`Flow(…)` の引数の字を照らすテスト2つ（`test_options`、`test_screens`）、`Flow` を4つの引数で直に作るテスト3つ（`test_audio_model`、`test_web_bridge`、`test_input_script`）、壊す件の定数、`tools/input_reference.py` も、1回目に直す。`test_data_files` は、アプリが `load_settings` を1度だけ呼ぶことを見ているので、「読み込みは `load_all` の1回だけで、アプリに1つだけの保存の口から読む」の形に直す（確かめを外さない）。

文書（それぞれの回で、変えた所だけ）：

- 期限が「操作設定」の印と文を、`grep -rn 操作設定 clipping_point tools tests .claude` で引いて、全部片づける（`flow.py`、`profile.py`、`input_pyxel.py`、`data.md`、`input.md`）。
- その語では引けないが、古くなる文も直す：`app.py` の頭の注の「保存」（保存はしない）と「開始の指定」、「音」、3Dを描く条件、`flow.py` の頭の注（保存はしない、3Dの絵の条件）、`audio.py` の頭の注（音なしの所に、試し鳴らしの例外）、`controls.py` と `controls.md` の「世界を作るときに1度だけ」、`save.md`（起動は保存しない、`schema()` の割り切り、再読み込みは確かめていない）、`packs.md`、`run.py`、`test_data_files.py` の「段0の起動は、設定を書かない」。
- 規則ファイル：新しく `.claude/rules/options.md` を1つ足し、`save.md` の「保存する項目」（`profile.py`）の決まりを、そこへ移して、操作設定の画面、`Keeper`、`set_options`、試し鳴らし、煙テスト2本の決まりも、そこへ書く（設計3.4は、`save.md` を分けると決めている。`ui.md`、`controls.md`、`web-smoke.md`、`flow.md`、`input.md` は、上限8,000バイトまで、ほとんど空きが無い。そこへは、いまの文を縮めて、`options.md` を指す1行だけを足す）。`sim-core.md`、`fingerprint.md`、`data.md`、`tools.md`（check の節）、`web.md`（`webrun.js` の引数）、`audio.md`（音量は、更新のたびに渡す。`samples`）も直す。スワイプの舵は、変えない（`options` でもポーズでも、十字の絵が出て、舵にはならない。走行の画面でだけ読む条件を、そのまま使う）。
- 実装設計：「保存するもの」「画面とシーン管理」（OPTIONS の行）、「描画」（視点の書き戻しの期限）、「入力アダプタと入力フレーム」（割り当ての期限）、「調整項目」、デスクトップ版の置き場（「段1で決める」を「今のまま。見直す時は段4」へ）、「検証の仕組み」の表（check、web-smoke）。
- 言葉の表：ポーズの項目（OPTIONS）、画面名、両端の言葉、扱いの切り替え、PRESET、割り当て、音量2つ、`Keeper`（保存の係）、新しい知らせの文。
- 根の `CLAUDE.md`：許すのは、規則ファイルの目次に `options.md` の1行と `save.md` の行の書き直し、コマンドの表の `check.py --only` と `web_smoke.py --only` の名だけ。200行まで（主が、先に1行減らして、199行にしてある）。

## 目で見ること

置き場は作業用の所（頼むときに伝える）。画面 `options` の、ANALOG と DIGITAL、ふつうの値と極端な値、ポーズから開いた絵、6項目のポーズ（いちばん下の行を選んだ形）、2項目のタイトル。

## 回す検証

途中は `check`、`test`、`screen_check`、`tour`、触れた件の `selftest_break.py --only`、`--plant-only`。それぞれの回の最後に `python3 tools/verify.py --all` を1回（秒数を、報告に書く）。selftest-break の全件は回さない（主が、区切りの最後に回す）。指紋の写しは、1つも動かない。

## 範囲の外（直さずに報告する）

走りの式と、車の値、調整項目の段階の値。セッティングの画面と保存（段3）。BGM（段3）。HUDの表示の切り替え。左スティックでのメニューの操作。デスクトップ版の、保存の置き場。スワイプの舵の幅と戻り（`touch`）を、設定に出すこと。`docs/design/stage1.md`、`docs/worklog.md`、`docs/handoff.md`、`docs/requests/`、`docs/reports/`、`docs/reviews/`、`docs/canon/`、`spikes/`。
