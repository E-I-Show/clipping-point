# 実装役への頼み：段1 区切り1「コースデータと照会」

> 要約：コースの項目に高さ、幅、バンク、路肩、路面の種類、スタートライン、通過点、理想ラインを足し、アカネ・ショートを定義データに置く。照会が高さと傾きと4種類の路面を返し、周回とラップを数え、コース中央へ戻す位置を出し、理想のラップを計算できるようにする。アプリが走るコースは、まだ仮の周回路のまま。
> 実装は2回に分けて頼む。どちらの回かは、主が、頼むときに伝える。
> 頼みの文のレビュー（2026-12-22。`docs/reviews/stage1-k1-request.txt`）で通った6件を反映してある（細目の7、8、11、12、16、17、やること6、11、12）。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段1 区切り1：コースデータと照会
【設計】`docs/design/stage1.md` の2.1〜2.5、4章（全部）、10章、11章の表の1の行
【コミット】しない。gitは `status` と `diff` だけ。

## 2回の分け方

| 回 | やること（下の節の番号） | 終わりの状態 |
| --- | --- | --- |
| 前半 | 1〜6（コースの項目の形、表と照会、検査、理想ラインの焼き込み、2つのコースの定義データ、試験用データ） | アプリも道具も、今までどおり `test_loop` で動く。指紋の写しは1つも動かない。`verify --all` が通る |
| 後半 | 7〜12（理想のラップ、周回判定、世界への組み込み、俯瞰図、読み込みの時間、規則ファイル） | 要約に項目が増える。写しの取り直しは、増えた項目のほかが1つも動いていないことを確かめてから行う（下の「写し」） |

## 先に読むもの

1. `docs/glossary.md` の2章と、コース、周回、走行の数えの行
2. 規則ファイル `.claude/rules/track.md`、`data.md`、`sim-core.md`、`tools.md`（準備で分けた後の名で読む。目次は根の `CLAUDE.md`）
3. 地図 `docs/reviews/stage1-maps.txt` の「コース」（4〜123行）。どのテストと壊す件が動くかが、行の番号つきで書いてある
4. いまのコード：`clipping_point/cp_core/track.py`（全部）、`cp_core/datadefs.py` のコースの表と検査、`cp_core/sim.py`（全部）、`tools/claude/make_test_loop.py`、`tests/test_track.py`、`tests/test_datadefs.py` の `generated_cases` のまわり、`tests/test_sim.py`
5. 元にする試作（写して組み直す。中は直さない）：`spikes/track/track.py`（路肩 409〜450行、検査 508〜664行、高さと傾き 755〜835行、周回判定 894〜977行、理想ライン 1111〜1188行、目標速度 1191〜1262行）、`design_akane.py`（全部）、`bake_ideal.py`、`verify_track.py` の周回の場面（338〜414行）と壊した場合（700〜768行）、`spikes/assist/sim.py` の37〜45行

## 主が決めた細目

| # | 決めたこと | 理由 |
| --- | --- | --- |
| 1 | コースの項目の鍵と順は、設計4.1の表の上から順のとおり。どの鍵も必須 | 省ける鍵は、壊した場合を鍵の道から作る仕組みと合わない |
| 2 | `sides` だけは、空の並びを許す（`ListOf(…, 0, 200)`）。`test_loop` は空。`tests/test_datadefs.py` の壊した場合は、`akane_short` の項目から作る形に直し、下限が0の並びには「空にする」場合を作らない | 平らで一定の路肩のコースに、意味の無い指定を書かせない |
| 3 | 路面の種類は `SURFACES = ("asphalt", "kerb", "grass", "gravel")`。`Surface` は NamedTuple（`name`, `mu`, `roll_extra`, `bump`）。世界は、今までどおり `mu` だけを使う（`roll_extra` と `bump` は区切り2でつなぐ） | 区切り1で走りを変えない |
| 4 | `Track.sample()` は、今の7つ組のまま。高さは `height_at()`、路肩の境は `side_at(s, side) -> (縁石の端, 芝の端, 壁)` で引く | 7つ組を受けるテストと道具を動かさない |
| 5 | `Track.start_pose()` は `slot_pose(0)` を返す | 世界と道具の呼び方を変えない |
| 6 | メッシュ（`mesh_chunks()`）は、部品も高さ0も今のまま。幅と壁が場所で変わっても、つぶれた三角形を出さないことだけ見る。縁石とグラベルの帯は区切り4 | 絵は区切り4と5で変える |
| 7 | `shape_digest` は、`track.py` の関数 `shape_digest(entry) -> int`。入れるもの：制御点の x、z（mm）、幅（mm）、`sides_default` と `sides`（mm。側は 0 と 1）、`table` の2つの刻み（mm）。畳み込みは、`cp_core/input_frame.py` の `fold()` と `DIGEST_START` をそのまま使う。高さとバンクは入れない | 理想ラインは、平面の形と幅だけで決まる。畳み込みの式は、1か所に置く決まり |
| 8 | 理想ラインの検査は、ほかの形の問題が1件も無いときだけ行う。`shape_digest` が違えば「焼き直す」と書いた問題を1件。点数は、全長 ÷ 点数 が 2〜6 m の内。どの点も、舗装の端から0.5 m以上内側 | 古い理想ラインと、舗装の外を拾う。形を壊した場合の問題の行に、焼き直しの行が混ざらない |
| 9 | 焼く点数は、表の点の数の半分（`akane_short` は450、`test_loop` は183）。小数3桁。`-0.0` を書かない | 試作と同じ |
| 10 | 定義データのコースのファイルは、`make_akane.py` と `make_test_loop.py` が `--write` で書く。手で写さない。書く形：上の鍵は1行に1つ、`control_points`、`sides`、`corners` は1行に1件、`offsets_m` は1行に20個。`_notes` は、道具の中に文で持つ。`--check` は、ファイルの全体と照らす | 135点と450個を手で写すと、誤りの元になる |
| 11 | 高さの式、バンク、幅、路肩、通過点、コーナーの範囲は、`design_akane.py` のとおり。長さを解く3元一次の式も写す。制御点が `spikes/track/akane_short.json` と mm の丸めの内で同じことを、`tests/test_track.py` が照らす。路肩は、試作の28件の欠けた鍵を埋める：縁石だけの件には、同じコーナーの外側の件の芝とグラベルを入れる。縁石の無い件には0を入れ、先に塗った縁石に重なる2か所（左 423.2〜432.2、右 640.7〜654.7）だけ、区間を割って縁石1.0にする（合わせて30件）。路肩は、表の点ごとの縁石の端、芝の端、壁の位置が、試作の表と 0.001 m の内で同じことを照らす | 試作で確かめた形を変えない。全部の鍵が必須なので、欠けた鍵は写せない |
| 12 | `LapCounter` の出来事は、NamedTuple `LapEvent(kind, number, time_s)`。`time_s` は、どの `kind` でも、世界の始まりからの、越えた時刻（秒）。ラップの長さは `history` と `last_ms` から読む。`kind` と `number`：`start`（ライン待ちから、ラインを越えた。0）、`gate`（通過点の番号。1から）、`lap`（有効な周を終えた。数えた周の番号）、`void_lap`（無効の周が、ラインを越えた時に出す。数えた周の番号）、`resync`（ライン待ちに戻した。0） | 音、HUD、運転役が、後で読む |
| 13 | ラップは、tickの中を補間した秒の差を、1,000倍して丸めた整数。`history` は（ミリ秒、有効か）の並びで、直近5周。`last_ms` と `best_ms` は、有効な周だけで更新する（無効の周の後は、前の値のまま） | 設計の土台の値 |
| 14 | `test_loop` の `corners` は2件（`C1`、`C2`。半円の範囲） | 並びは1件以上 |
| 16 | `gate`（要約にも出る）は、ライン待ちが0、次が通過点1なら1、最後のラインを待つ間は、通過点の数＋1 | 完全一致の項目なので、後から変えると、写しの取り直しがもう1度要る |
| 17 | 車の項目の `pace` は `tires` の前に置く。範囲は、`lateral_g` 0.1〜3、`brake_g` 0.1〜3、`traction_g` 0.05〜3。`CarSpec` に、`pace` の3つと最高出力（W）の欄を足す（車両モデルの式は変えない） | 目標速度の計算が、車の値から引けるように |
| 15 | 1周の半分を超える `s` の変化は、近いほうへ折り返して読む。その後の40 mの判定は、折り返した後の値で見る | 試作と同じ |

## やること

### 前半

1. **コースの項目の形**（設計4.1）：`datadefs.py` の `TRACK_FIELDS`、`track.py` の `Track.__init__`。`width_m`、`grass_m`、`surface_mu`、`start` を消す。
2. **表と照会**（設計4.2）：高さのスプライン、幅とバンクの補間、路肩、`TrackQuery` の4つの項目、`surface_at`、`surface`、`height_at`、`slopes`、`side_at`、`slot_pose`。`wall_contact` の割り切りの注を、設計4.2の文のとおりに書き直す。
3. **検査**（設計4.4）：勾配、自己交差、枠、通過点、路肩の区間、理想ライン。試作の検査の線を移す。
4. **理想ラインの焼き込み**（設計4.5の1つ目）：`tools/claude/ideal_bake.py`。
5. **2つのコース**（設計4.3、2.1）：`make_akane.py` と、`make_test_loop.py` の直し。`akane_short.json` を足し、`test_loop.json` を書き直す。「本物のコースを作る段1で消す」と書いてある所を直す。
6. **試験用データ**：`testpacks/extreme/tracks/wide_test_loop.json` を新しい形に。中身は `test_loop` の id と表示名と注だけを替えたものなので、`make_test_loop.py --write` が一緒に書く形にしてよい。コースのファイルが2本になることで動くテスト、`tools/verify.py` の `AREAS`、壊す件を直す。
   - 制御点か路肩を動かす壊し方は、どれも「焼き直す」の問題を生む（細目8）。次の3件は、前提が崩れるので、要約値に入らない値を動かす形に替える：`control_check_data_passes_with_a_track_point_moved_a_little`（`line.s_m` を0.5動かして、問題0件）、`fingerprint_track_point_moved`（`line.s_m` を1動かして、`failed=world`。車の置き場所が動く）、`check_data_track_radius_too_small`（件数を見直す）。3件とも `--only` で回す。
   - `tests/test_track.py` と `tests/test_datadefs.py` の、コースの形を変えて使う補助は、`shape_digest` を計算し直す形にする。

### 後半

7. **目標速度と理想のラップ**（設計4.5の残り）：`cp_core/ideal_line.py`。車の項目に `pace`（カザネと、試験用データの2台）。`tests/reference_cars.py` に、試作のカザネの値の固定の写し（いまの `cars.json` の `kazane` に `pace` を足したもの）を置き、67.37 ± 0.2秒を見る。
8. **周回判定とラップ**（設計4.6）：`cp_core/race.py`。
9. **世界への組み込み**（設計4.7）：`Sim.laps`、`Sim.return_to_center()`、要約の5つの項目。
10. **俯瞰図**（設計4.8）：`tools/claude/track_map.py`。`akane_short` と `test_loop` の2枚を作り、`out/track/` に置く（主が見る）。
11. **読み込みの時間**：`data_files.load()` にかかった時間を測り、結果の `scene_stats` に `data_ms` として足す。道具の `stats_words()` にも足し、web-smoke の筋書き `probe` で、200 ms以下を見る（値は `budgets.json`。確かめの名 `data_ms`。壊す件を1つ足す）。
12. 実装設計（`docs/design/overview.md`）の「ディレクトリとモジュール」の表に `ideal_line` を足し、`race` の行を「周回、ラップ（順位は段3）」に直す。規則ファイル：`track.md` を直し、`race.md`（`race.py`、`ideal_line.py` とそのテスト）を足す。根の `CLAUDE.md` の目次。`docs/glossary.md` に新しい語を足す：「スタートの枠」（グリッドの、車を置く位置。「枠」とだけは書かない）、「門」（周回判定で次に通る、通過点かライン）、「ライン待ち」、「理想のラップ」。規則ファイルと注でも、この形で書く。

## 合格の線

設計4.9の全部。前半は、そのうち `test_loop` の値が変わらないこと、アカネ・ショートの寸法、往復、読み込みの検査。

照会と車輪ごとの路面の速さを測って報告する（デスクトップ版。照会は、今の1.2倍以内）。

## 写し

後半で要約に項目が増えると、`fingerprint` が落ちる。先に、いまの写しと、新しい要約の、今ある項目が1つも変わっていないことを、道具の出力で確かめて報告に書く。その後で `python3 tools/fingerprint.py --update` を1度だけ回してよい（主が、写しだけを別のコミットにする）。今ある項目が1つでも動いたら、取り直さずに止めて報告する。

## 回す検証

途中は `check` と `test`、触れた件の `selftest_break.py --only`、`--plant-only`。それぞれの回の最後に `python3 tools/verify.py --all` を1回。selftest-break の全件は回さない。

## 範囲の外（直さずに報告する）

車両モデルの式、操作補正、描画と画面、アプリが走るコース、ブラウザ版の筋書き、`docs/design/stage1.md`、`docs/worklog.md`、`docs/handoff.md`、`docs/canon/`、`spikes/`。
