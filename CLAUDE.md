# CLIPPING POINT

<!-- 根のCLAUDE.md。200行まで。分野にだけ効く決まりは .claude/rules/<分野>.md へ足し、ここには足さない。 -->

Pyxel 3.0の3D機能（Pyxel Cube）で作る、初代PS時代風ローポリゴンのレースゲーム。配布物はブラウザで動く単一のHTMLファイル。設計、実装、検証、作業記録はClaude Codeが行い、game-dev-pilotの手順で1段ずつ進める。

## 最初に確かめること（Claudeのモデルと週の使用率）

人の指示を元にした決まり。経緯と全文は `docs/standing-policy.md` の「後からいただいた指示」。確かめるのは、セッションの開始時、区切りごと、サブエージェントやワークフローを始める前。

- Claudeのモデル：人が最後に選んだモデルでだけ進める。セッションの情報の `session_context.model` と `last_served_model` が同じことを見る。人の切り替えではなく、枠切れなどで自動で替わっていたら、何も進めずに待機する（未コミットの変更にも触れない。コミットもpushもしない）。見分け方は `docs/worklog.md` の「週の使用率の推移」。
- 線を見る枠：セッションの情報に `seven_day_overage_included` が出ていればそれ、出ていなければ `seven_day`。90%を超えたら、新しいサブエージェントとワークフローを始めない。95%を超えたら、控えと作業記録を書いてコミットとpushをし、待機する。
- 始めてよい条件：区切りか重い作業（実装役、レビュー、ワークフロー）を始めてよいのは、使用率＋見込みが、週の経過の割合以下で、かつ90%以下のとき。満たさなければ始めず、始められる見込みの時刻を添えて人に知らせる。重い作業は1度に1つ、レビューの観点は1〜2つ。使用率が読めなければ、人に伺うか、重い作業1つごとに止める。（2026-12-27 の人の指示「途中で使い切らないくらいのペースで」。週の枠が戻った後は、余裕を10ポイントまで）
- 見込み（いまのモデルで、`seven_day` で見た実績。2026-12-22 に測り直した）：100万トークンで約0.3ポイント。実装役1体、レビュー8体、直しは、どれも1ポイント以下。1区切りは、レビュー、直し、主の確かめ、次の準備まで入れて約3〜5ポイント（段1の区切り5と6の実績。3回に分けた区切り7は、区切り8〜11の準備も入れて約10ポイント）。値が整数の%でしか出ないので、区切りごとに確かめる。
- 枠を使い切ったら待機し、人の再開の指示を待つ。自動で再開する予約は置かない。
- 読んだ値は `python3 tools/claude/usage_row.py` に渡し、出た1行を `docs/worklog.md` の表に足す。

## 再開のときに読む順

0. いまのブランチが `dev` で、Pyxel と `.cache/pyxel_web/` があることを見る。クラウドのコンテナは `main` で始まることがあり、そのときは環境のセットアップが何もせずに終わる。無ければ `git fetch origin dev && git checkout dev` の後に `bash tools/setup_env.sh` を回す。続けて、`git ls-remote --heads origin` でブランチの一覧を見る。`dev` のほかにブランチがあれば、`git fetch origin <名>` をして `git log -1 --format=%cI FETCH_HEAD` を控えの「書いた刻」と比べる。控えより新しければ、進める前に人に知らせる。
1. `docs/handoff.md`（作業の控え。25行まで）
2. `docs/worklog.md` の頭の「状態の表」と「次の手」
3. `docs/plan.md` の、いまの段の節
4. `docs/worklog.md` の、直近の区切りの節

長い文書を頭から読まない。正本と設計は、要る節をGrepか行の範囲で読む。

## いちばん大事な約束

- `clipping_point/cp_core/` と `clipping_point/cp_ui/` は、Pyxelもブラウザも実時間も参照しない。参照した瞬間に単体テストが動かなくなる。
- 正本（`docs/canon/planning.md`）は書き換えない。ずれは `docs/proposals/` に改訂案を起こす。書き換えてよいのは、人が採った改訂案を当てる単独のコミットだけ。
- 区切りの終わりは「コミットして `dev` へpushするまで」。pushしていない作業は無いものとして扱う。
- 1区切り = 1コミット = 1回のレビュー。区切りの途中では止めない。検証、作業記録、作業の控え、コミット、pushまで終えてから止める。
- 作業の控えは、途中のコミットでも直す（HEAD、いまの手、残っている検証）。古い控えは、新しいセッションを誤らせる。
- ふるまいの写しは、`cp_core` や `cp_ui` の変更と同じコミットで書き換えない。取り直しは、理由を添えた単独のコミットで行う。
- 直すファイルはReadしてから直す。新しいファイルを作る前に、その分野の既存のファイルを1つReadする。規則ファイルを読み込ませるため。
- コードと文書はWriteとEditで書く。shellのリダイレクトやsedで書かない。
- 検証の報告は「回したもの（件数つき）」と「回せなかったもの・確かめられなかったこと」に分ける。0件、回り切れない検査、未評価は失敗として扱う。
- テストを通すためだけの特別扱いをしない。落ちるテストを弱めない。
- 画面に出す文字は英数字のみ。
- 生成物（`out/`、`dist/`、`.cache/`）はgitの外。手で触らない。同じ生成物を触る検証は並列に走らせない。

## 常設の方針の要点（全文は `docs/standing-policy.md`）

- 細目と釣り合いは推奨で決めて進め、作業記録の「事後報告」に書く。方向（遊び方、表示の方式、正本の変更）だけ伺う。
- 詰み（走れない、進めない、戻れない）は見つけた時点で直し、事後報告にする。
- 数値は仮の値で作り、段4で一度に合わせる。式の形、単位、段階の数、仕組みの穴はその場で決める。
- 区切りごとに週の使用率を確かめ、作業記録に付ける。止めるかどうかは、常設の方針の4番と「後からいただいた指示」に従う。
- およそ1時間ごとに、進捗レポートを `docs/reports/` に置く。
- 伺いは少なく、一度に、推奨と理由を添えた番号つきの表で行う。各段の終わりには、HTMLをファイルで送り、実機での確認をお願いする。

## コマンド

道具は `tools/` にある。1本ずつ回す（`out/` と `dist/` を取り合うため）。pytest は必ず `tools/test.py` を通す。

| すること | コマンド |
| --- | --- |
| 全体の検証（約4分。check → test → selftest-break --plant-only → fingerprint → screen-check → run → run --app-default → run --realtime → run --pack extreme → run --scenario（drive_900 → akane_2400 → wall_780 → flow_drive → flow_replay → flow_menu）→ drive → audio → tour → export → web-smoke。`--selftest` を付けると約2時間） | `python3 tools/verify.py --all [--selftest]` |
| 絞った検証。`--touched` は、変更したファイルから触れた分野を引いて回す（基点の既定は、直近の区切りのコミット）。`--steps` は、名を挙げた手順だけを回す（途中の確かめ用。区切りの検証には使わない）。`--list` は、分野ごとの組の表を出す | `python3 tools/verify.py --touched [--base REV]`、`--steps 名,名`、`--list` |
| 静的な検査（構文、層の分離、規則ファイルの見張り、正本の見張り、分野の見張り、定義データの読み込み検査、データの版の見張り） | `python3 tools/check.py [--only syntax\|arch\|rules\|canon\|areas\|data\|versions]` |
| テスト（ファイルを組に分けて、同時に回す） | `python3 tools/test.py [-k "語 or 語"] [--jobs N]` |
| ふるまいの写し（指紋、保存する項目の一覧、録ったリプレイ）と照らす。`--update` は取り直し（理由を添えた単独のコミットでだけ）。データの版の写しも、この口で書く（こちらは、定義データの変更と同じコミットに入れてよい） | `python3 tools/fingerprint.py [--update]` |
| 2Dの全画面を、見本データで組み立てて、はみ出しを数える | `python3 tools/screen_check.py [--only 画面の名]` |
| 各画面と、3Dの絵の画像を保存し、描画命令と画素を照らし、3Dの絵を判定する（画像は `out/tour/`。目で見る。`scene` は、3Dの絵だけ） | `python3 tools/tour.py [--only 画面の名\|scene]` |
| 画面なしで回す（速い経路。道具の台本と、道具の走らせ方を渡す。`--pack` は、試験用データを重ねる。`--app-default` は、開始の指定を渡さず、タイトルから、決定を2度押す台本で走行まで進めて、アプリの既定で回す。台本、車、コースの引数とは、一緒に使えない）。`--realtime` は、本番と同じ経路で、入力アダプタから読む | `python3 tools/run.py [--ticks N] [--script FILE\|--no-script] [--car ID] [--track ID] [--app-default] [--pack 名]`、`--realtime [--ticks N]` |
| 車が走る筋書きと、画面を進める筋書きを、アプリに通す（全体の検証の run-drive、run-akane、run-wall、run-flow-drive、run-flow-replay、run-flow-menu。台本、tick数、車、コースは筋書きから引く。前の3つは、指紋の写しと走行の下限、後の3つは、タイトルから始めて、終わりの画面と回数を照らす。`flow_replay` は、走った分を観返したまま終わる） | `python3 tools/run.py --scenario drive_900\|akane_2400\|wall_780\|flow_drive\|flow_replay\|flow_menu [--pack 名]` |
| 運転役に周回させて、事故とラップを数える（短い回は約6秒。`--long` は段1の通過条件で、約35秒。引数で絞った回は、測れても2） | `python3 tools/drive.py [--long] [--car ID] [--input analog\|digital] [--seed N] [--laps N] [--grip X] [--set 鍵=値]` |
| 配布物のHTMLを作って検査する | `python3 tools/export.py` |
| 音の回帰（約15秒。決めた音の要求を、実時間で鳴らして録り、高さ、大きさ、ポーズ中の無音、頭打ちを見る。録れていなければ2。音の良し悪しは見ない） | `python3 tools/audio_check.py` |
| ブラウザ版の煙テスト（約135秒。`drive` は、走行の場面。`replay` は、走った分を観返す場面。`play` は、キーで、タイトルから走行とリプレイまで。`tab` は、走行中にタブが隠れて戻る形。`swipe` は、スマホの形で、指で舵を切る。`options` は、操作設定を替えて読み直す。`r_stick` は、右スティックで踏む。画面の絵は `out/web_smoke/` の `drive.png`、`replay.png`、`play_….png`） | `python3 tools/web_smoke.py [--only shipped\|probe\|script\|gamepad\|storage_blocked\|drive\|replay\|play\|tab\|swipe\|options\|r_stick]` |
| 道具をわざと壊して確かめる（全件で約2時間。`--part 1/2` は、2つに分けた1番目だけを回す。時間に頼らない件は、同時に4件ずつ回す）。`--plant-only` は、壊す所が当たるかだけを見る（数秒。全体の検証の selftest-plants） | `python3 tools/selftest_break.py [--only 名前の頭] [--part I/N] [--jobs N] [--plant-only]` |
| 環境のセットアップ（新しいコンテナで1度。環境に登録してある）と、ランタイムの写しの取得と照合 | `bash tools/setup_env.sh`、`python3 tools/web/fetch_runtime.py [--check]` |
| テストの件数の下限を下げる。正本の要約値の写しを取り直す（採られた改訂案を当てるコミットでだけ） | `python3 tools/test.py --update-floor`、`python3 tools/claude/canon_digest.py --update` |

- 終了コードは、0＝合格、1＝問題あり、2＝回り切れない・何も調べていない。報告には、各道具の最後の1行をそのまま写す。
- どの区切りでも、`python3 tools/verify.py --all` を回す（絞った検証へは切り替えていない。段の仕上げごとに見直す）。道具か検査の決まりに触れた区切りと、段の仕上げでは、selftest-break も回す。全件は、主が区切りの最後に1回、`--part 1/2` と `--part 2/2` に分けて、作業ツリーの複製の上で回す（1度に回すと、背景で回せる上限の2時間を超えることがある。両方が合格して、全件の合格とする）。実装役は、触れた件だけを `python3 tools/selftest_break.py --only` で回す。
- 分野ごとの組の表は、`tools/verify.py` の1か所にだけ持つ。出荷するコードかテストのファイルを足したら、その表に足す（足さないと check が落ちる）。

## ディレクトリ

出荷するアプリ、テスト、道具の置き場は、`docs/design/overview.md` の「ディレクトリとモジュール」のとおりに作る。

| パス | 中身 |
| --- | --- |
| `clipping_point/` | 出荷するアプリ。`main.py`、`cp_core/`（ロジック）、`cp_ui/`（2Dの画面の組み立て）、`cp_app/`（Pyxelとブラウザに触れる部分） |
| `tests/` | テスト、守りのテスト、ふるまいの写し（`tests/snapshots/`）、件数の下限（`tests/count_floor.txt`） |
| `tools/` | 検証の道具。`tools/web/` はブラウザ版の検証道具と照合用の一覧。`tools/claude/` は作業の補助。`tools/budgets.json` は道具の仮の上限 |
| `.claude/rules/` | 分野ごとの規則ファイル |
| `docs/` | 正本、設計、計画、改訂案、作業記録、控え、言葉の表、進捗レポート |
| `spikes/` | 設計時の試作と実測の記録。出荷物の外。土台を組み直すときの参考にし、中は直さない |

## 土台の方針

全文は `docs/design/overview.md` の「設計の前提」。ここは仮の値にしない。

- ツールチェーン：Python 3.13（開発環境）。ブラウザ版はPyodideのPython 3.14で動く。Pyxel 3.0.1（版を固定）。Node.js 22とPlaywright（ブラウザ版の検証道具）。Chromiumは環境に入っているものを使う。OSはLinux（クラウドのコンテナ）。コンテナは一時的で、残るのはpushしたgitだけ。
- 画面は320×240、整数倍で拡大。文字は英数字のみ（内蔵フォント、1文字4×6ピクセル）。パレットは32色。
- 1 tick = 1/60秒の固定刻み。入力、操作補正、物理、AI、レースの時計はtickで進む。描画は毎秒30回で、補間しない。リプレイの記録は3 tickごと。
- 単位は、長さm、時間s、角度rad、質量kg、力N。表示だけkm/hと度。
- 座標は、平面が (x, z)、高さがy（上が正）。向きは+xが0、+zが+π/2で、値が増える方向が左旋回。
- 物理は浮動小数。保存する時刻は整数のtick、ラップタイムは整数のミリ秒、リプレイは量子化した整数。
- 浮動小数の結果はデスクトップ版とブラウザ版で一致しない前提で作る。保存と比較は整数で行う。
- 乱数は用途別に分ける。新しく足す仕組みの抽選は、既存の乱数の流れを引かない。

## 書き方の約束

- 文書は日本語で書き、頭に `> 要約：` を2〜3行で置く。後から足すと行の参照がずれる。
- コードの名前は英語、注は日本語。
- 言葉は `docs/glossary.md` の意味で使う。新しい語を使うときは、先に表へ足す。
- 限りを承知で残すコードには `# 割り切り：<限り>。<見直す時>` の注を付ける。決まりを外す書き方には使わない。
- 根拠の薄い値は定義データ（JSON）に出し、同じファイルの `_notes` に `仮の値：<根拠>。<合わせる時>` と書く。道具の値は `tools/budgets.json` に出す。
- 出荷するコードに仮の値を置いてよいのは、定義データをまだ読めない所だけ（読み込み検査を置く段0の区切り8より前に書くコード）。`# 仮の値：<根拠>。<合わせる時>` の注を付け、合わせる時に、定義データへ移す区切りを書く。
- 「割り切り：」と「仮の値：」は、この2つの印のためだけに使う。grepで一覧を引けるようにするため。
- 文書に「見えなかったこと」（読むだけで書いた所、確かめていない所）を書く。

## gitの決まり

- 作業ブランチは `dev`。`main` へは段の終わりに入れる。新しいセッションは、このリポジトリを1つだけ選び、`dev` から始める（後からリポジトリを足したセッションでは、`.claude/` の設定、フック、型が読まれない）。
- 作業ツリーを捨てる命令（`git checkout -- .`、`git restore .`、`git stash drop`）は使わない。戻すときは、バックアップから写す。
- セッションの開始時に、控えより新しいコミットを持つ別のブランチが無いかを確かめる（「再開のときに読む順」の0）。
- pushは `git push -u origin dev`。
- コミットの題は、次の形で始める。

| コミット | 題の形 |
| --- | --- |
| 区切り | `段N 区切りM：<名>` |
| 区切りの途中（やむを得ないとき） | `段N 区切りM（途中）：<中身>` |
| ふるまいの写しの取り直し | `段N 区切りM（写しの取り直し）：<理由>` |
| 段の設計 | `段N 設計：下書き`、`段N 設計：批評の反映`、`段N 設計：確かめの反映` |
| 準備（手を入れる前のふるまいを固める）、段の仕上げ、区切りの外の人の依頼 | `段N 準備：<中身>`、`段N 仕上げ：<中身>`、`段N 依頼：<中身>` |
| 採られた改訂案を正本に当てる | `改訂案NNNN：<題>` |
| 進捗レポートだけ | `進捗レポート：<日時>` |

- 強制push、`reset --hard`、`clean` は使わない。
- PRは、人が求めたときだけ作る。

## サブエージェントとレビュー

- 型は3つ（`.claude/agents/`）：実装役 `implementer`、レビュー役 `reviewer`、読み手 `reader`。頼みの文は `docs/requests/` のひな形で書く。
- 報告は鵜呑みにしない。主が道具を回し直し、採る前に1〜2件を自分で確かめる。
- 区切りのレビューは `tools/claude/step_review.js`（観点ごとのレビュー役と反証役）で回し、結果を `python3 tools/claude/review_summary.py` で読む。結果を返さなかった役は未評価で、指摘0件に数えない。使い方は `tools/claude/README.md`。
- コミットとpushは、主のエージェントだけが行う。

## 文書

| 文書 | 場所 |
| --- | --- |
| 作業の控え | `docs/handoff.md` |
| 作業記録 | `docs/worklog.md`（頭の状態の表から読む） |
| 開発計画 | `docs/plan.md` |
| 実装設計 | `docs/design/overview.md`。段ごとの設計は `docs/design/` に足す |
| 正本（企画書）と、改訂案 | `docs/canon/planning.md`、`docs/proposals/` |
| 常設の方針 | `docs/standing-policy.md` |
| 言葉の表と、docsの目次 | `docs/glossary.md`、`docs/index.md` |
| 進捗レポート | `docs/reports/` |

## 規則ファイルの目次

規則ファイルは `.claude/rules/<分野>.md` に置く。分野の最初のファイルを作る区切りで足し、ここに1行足す。分野の一覧は `docs/plan.md` の「文書とClaude Codeの構成」にある。

| ファイル | 当たる所 |
| --- | --- |
| `.claude/rules/tools.md` | `tools/` の検証の道具の、共通の決まり |
| `.claude/rules/verify.md` | 全体の検証（`tools/verify.py`）、道具をわざと壊す道具（`tools/selftest_break.py`）、そのテスト |
| `.claude/rules/drive.md` | 運転役（`tools/driver.py`）、周回の道具 drive（`tools/drive.py`）、筋書きの台本（`tools/scripted.py`）、そのテスト |
| `.claude/rules/sim-core.md` | 固定刻みの間引き（`cp_core/fixed_loop.py`）、世界（`cp_core/sim.py`）、乱数（`cp_core/rng.py`）、そのテスト |
| `.claude/rules/fingerprint.md` | 指紋の照合と、筋書き、走行の下限（`tools/fingerprint.py`）、録ったリプレイの写し（`tools/replay_snapshot.py`）、そのテスト |
| `.claude/rules/ui.md` | `cp_ui/`（描画命令、画面、大きい字、はみ出しの検査、見本データ）、描画命令の実行（`cp_app/canvas_pyxel.py`）、道具 screen-check、そのテスト |
| `.claude/rules/flow.md` | 画面の状態（`cp_core/flow.py`）、画面ごとの表示用の値（`cp_core/views.py`）、そのテスト |
| `.claude/rules/tour.md` | 画面を進める筋書き（`tools/flow_scenarios.py`）、巡回の口（`cp_app/tour.py`）、道具 tour、そのテスト |
| `.claude/rules/web.md` | ブラウザ連携（`cp_app/web_bridge.py`）、ブラウザの実行役とランタイムの写し（`tools/web/`）、そのテスト |
| `.claude/rules/web-smoke.md` | ブラウザ版の煙テストの筋書きと線（`tools/web_smoke.py`）、毎秒の回数の判定（`tools/frame_rate.py`）、そのテスト |
| `.claude/rules/input.md` | 入力フレームと台本（`cp_core/input_frame.py`、`input_script.py`）、入力アダプタ、直読み、入力の跡（`cp_app/input_pyxel.py`、`input_web.py`、`input_trace.py`）、台本からの参照（`tools/input_reference.py`）、偽のコントローラー、そのテスト |
| `.claude/rules/touch.md` | スワイプの舵（`cp_app/input_touch.py`。スマホで、走行中に、画面の左半分をなぞって舵を切る）、舵のガイド、そのテスト |
| `.claude/rules/controls.md` | 操作補正とアシスト（`cp_core/controls.py`、`assist.py`、`data/assists.json`）、走らせ方と開始の指定（`cp_core/options.py`）、挙動の場面を回す部品（`tests/control_rig.py`）、そのテスト |
| `.claude/rules/save.md` | 保存の口（`cp_core/storage.py`）、保存先と、保存先を選ぶ所（`cp_app/storage_file.py`、`storage_web.py`、`storage_select.py`）、保存先に触れると例外にするスクリプト（`tools/web/block_storage.js`）、そのテスト |
| `.claude/rules/options.md` | 保存する項目（設定と操作設定）と、読み込み、保存の係（`cp_core/profile.py`）、いつ保存するか、操作設定の画面と差し替え（`Flow` の `options`、`Sim.set_options()`）、そのテスト |
| `.claude/rules/data.md` | 定義データの読み込み検査（`cp_core/datadefs.py`）、ファイルを読む所（`cp_app/data_files.py`）、実物の定義データ（`clipping_point/data/`）、そのテスト |
| `.claude/rules/packs.md` | 試験用データ（`testpacks/`）と、重ね方（`cp_core/datadefs.py`、`cp_app/data_files.py`） |
| `.claude/rules/vehicle.md` | 車両モデル（`cp_core/vehicle.py`）、車の定義データ（`data/cars.json`）、そのテスト |
| `.claude/rules/setup.md` | セッティングの対応：段階から、車の値と、切る速さの倍率へ（`cp_core/setup.py`、`data/cars.json` の `setup`）、段階の順と両端を測る表（`tests/control_rig.py --setup`）、そのテスト |
| `.claude/rules/track.md` | コースの表、照会、壁の押し戻し（`cp_core/track.py`）、そのテスト |
| `.claude/rules/track-mesh.md` | コースのメッシュ用の数値：断面、帯、法面、近い版と遠い版、遠い地面の高さ（`cp_core/track.py`）、景観物の形（`cp_core/scenery.py`）、そのテスト |
| `.claude/rules/track-data.md` | コースの定義データ（`data/tracks/`）と形の検査（`cp_core/track.py`）、景観物の置き場所の検査（`cp_core/scenery.py`）、理想ライン、コースのファイルを作る補助（`tools/claude/make_akane.py`、`make_test_loop.py` など）、そのテスト |
| `.claude/rules/race.md` | 周回判定とラップ（`cp_core/race.py`）、理想ラインの読みと目標速度（`cp_core/ideal_line.py`）、そのテストと、車の項目の固定の写し（`tests/reference_cars.py`） |
| `.claude/rules/render.md` | 3Dの場面、座標の変換、描く口（`cp_app/render.py`）、車の姿勢、視点とカメラ（`cp_core/camera.py`、`data/cameras.json`）、色の役割とパレット（`cp_core/palette.py`、`data/palettes.json`）、メッシュ用の数値の型と面の向き（`cp_core/mesh.py`）、パレットを作る補助（`tools/claude/make_palette.py`）、そのテスト |
| `.claude/rules/replay.md` | リプレイを録ること：録る係、回分の形と量子化、出来事、頭の状態（`cp_core/replay.py`）、そのテスト |
| `.claude/rules/playback.md` | リプレイの再生：再生位置、その時点の値、頭出し、音の値（`cp_core/playback.py`）、そのテスト |
| `.claude/rules/replay-view.md` | リプレイの画面の中身と操作の選び方（`cp_core/replay_screen.py`）、映すもの：3Dの絵が読む値の全部（`cp_core/shown.py`）、そのテスト |
| `.claude/rules/car-look.md` | 車の見た目：断面の表から作る形、色、灯火、舵と車輪の回転、車体の揺れ、影（`cp_core/car_shape.py`、`data/cars.json` の `shape`）、そのテスト |
| `.claude/rules/scene-judge.md` | 3Dの絵の判定：柱と印、判定用の実描画（`cp_app/render.py`）、道具の確かめと下限（`tools/scene_reference.py`）、そのテスト |
| `.claude/rules/audio.md` | 走行音：音の要求（`cp_core/audio_model.py`、`data/audio.json`）、鳴らす側（`cp_app/audio.py`）、道具 audio と参照（`tools/audio_check.py`、`audio_reference.py`）、タブが隠れた形（`tools/web/hide_tab.js`、`capture_audio.js`）、そのテスト |
