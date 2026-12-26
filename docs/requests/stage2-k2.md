# 実装役への頼み：段2 区切り2「再生の部品」

> 要約：区切り1で録ったリプレイを、好きな時刻、好きな速さで読み出す部品を作る。任意の時刻の、車の姿勢、見た目、HUDの値、音のもとを、走ったときと同じ形で返す。画面、操作、カメラ、ファイルは作らない。
> 車輪の回転の式を、コースに沿った距離から、車の前へ動いた距離へ替える（見た目だけ。世界のふるまいと、指紋の写しは動かさない）。
> 状態：区切り1の後のコードと照らして直した（2026-12-26）。渡す前に、頼みの文のレビューを通す。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段2 区切り2「再生の部品」
【設計】`docs/design/stage2.md` の5章（全部）。2章と4章は、前提として読む
【先に読む規則ファイル】`.claude/rules/replay.md`、`audio.md`、`car-look.md`、`flow.md`、`ui.md`（HUDの値）、`track.md`、`verify.md`、`tools.md`
【元にする試作】`spikes/stage2/lines.py`、`hits.py`（ずれの測り方と、線の元の値。写さず、参考にする）
【コミット】しない。gitは `status` と `diff` だけ

## 先に読むコード

`cp_core/replay.py` の全文、`cp_core/audio_model.py`、`cp_core/car_shape.py` の `car_look_of()`、`cp_core/camera.py` の `car_pose_of()` と `follow_slip()`、`cp_core/views.py` の `race_view()`、`_shown_lap()`、`FinishedLap`、`cp_core/flow.py`、`cp_core/track.py` の `query()` と `slopes()`、`cp_core/setup.py` の `apply_setup()`、`cp_app/app.py` の `car_look()`、`heard()`、`tests/test_replay.py`、`tests/test_car_shape.py`、`tests/test_audio_model.py`、`tools/audio_reference.py`。

## やること

### 1. 車輪の回転（`cp_core/car_shape.py`、`cp_core/flow.py`、`cp_app/app.py`）

- `car_look_of(sim, shape, rolled: float) -> CarLook`。`rolled` は、車の前へ動いた距離の積み上げ（m。後退で減る）。省けない引数。回転は `(rolled ÷ タイヤの半径) を1回転で折り返した値`。いまの「割り切り」の注（コースと逆を向いて前進すると、逆に回る）を消す。
- 走行では、`Flow` が積み上げを持つ（読むだけの口 `Flow.rolled`）。世界を進めたtickだけ、`car.vx ÷ 60` を足す。新しい世界を作ったときに0へ戻す。コース中央へ戻したときは、そのまま。
- アプリの `car_look()` は、`self.flow.rolled` を渡す。
- 直すテスト：`tests/test_car_shape.py` の、回転の件（コースに沿った距離と比べる所を、車の前へ動いた距離に。コースと逆を向いて前進すると、前へ回ることを足す）、`tests/test_render.py` の、アプリの式を見る件。壊す件（`CAR_SPIN`、`APP_LOOK` など）も合わせる。
- 規則 `car-look.md` の約束「いまの世界だけから作り」と、終わりの落とし穴1行を、この形に直す。

### 2. 音の要求を、2つに分ける（`cp_core/audio_model.py`）

```
class Sounds(NamedTuple):      # 判定の結論と、音の要求を作る値。走行では世界から、再生ではリプレイから作る
    spec; rpm; throttle        # throttle は、変速中を0にした後の値
    speed                      # m/s
    tyre; amount               # Judged と同じ
    kerb                       # 効果音の止めを掛ける前
    contact                    # 音にする当たり始めの速さ（m/s）。音にしないtickは0
    shifted: bool              # このtickに、変速があったか

class AudioModel:
    def step(self, heard: Heard | None) -> AudioFrame      # いまの口。判定して、request() へ
    def request(self, sounds: Sounds | None) -> AudioFrame # 後ろの半分。効果音の残り、縁石の止め、接触と変速の優先、音の要求
```

- `step()` の答えは、1ビットも変えない（いまのテストの期待を直さない）。`None` は、どちらの口でも、音なしにして、状態を始まりに戻す。
- 1つの `AudioModel` に、`step()` と `request()` を混ぜて呼んでよい（走行からリプレイへ移る間に、必ず `None` が入る）。

### 3. 再生（新しい `cp_core/playback.py`）

```
POS_PER_TICK = 4                       # 再生位置の単位は 1/240 秒
SPEEDS = (-8, 1, 2, 4, 8, 16)          # 1 tickで進む量。巻き戻し2倍、1/4、1/2、等速、2倍、4倍
NORMAL = SPEEDS.index(4)

class Moment:   # 世界（Sim）と同じ名の属性を持つ、読むだけの物。設計5.2の表
    car; command; laps; spec; track; tick; height; pitch; roll; s; car_id
    turn       # カメラを回す角（rad。DRIFT CAM の入り切りを見る前）
    rolled     # 車の前へ動いた距離の積み上げ（m）
    finished   # HUDの「終えた周」（views.FinishedLap か None）

class Playback:
    def __init__(self, replay, data) -> None
    pos: int; end: int; speed: int（SPEEDS の番号）; paused: bool       # 読むだけの口
    def step(self) -> None                 # 1 tickに1回
    def toggle(self) -> None               # 再生と一時停止
    def change_speed(self, step: int) -> None   # −1か+1
    def seek(self, pos: int) -> None
    def lap_back(self) / lap_ahead(self) -> None
    def moment(self) -> Moment
    def moment_at(self, at: int) -> Moment     # at は 256分の1 tickの整数。moment() は moment_at(pos × 64)
    def heard(self) -> Sounds | None
```

細目：

1. **開いた直後**：`pos` は0、等速、止まっていない。
2. **`toggle()`**：等速で動いていれば止める。ほか（止まっている、等速でない）は、等速で動かす。終わりにいるときは、頭から。
3. **`change_speed()`**：いまの速さの隣へ（端で止まる）。その速さで進める所にいれば、一時停止を解いて動く。端で、その先へは進めない速さなら、止まったまま、速さだけが替わる。速さが替わらなかった（端の速さで、さらに押した）ときも、同じ決まりで、止まっていれば動く。
4. **`step()`**：止まっていれば何もしない。進めて、端で切る。端に着いたら、一時停止。
5. **`seek()`**：0〜`end` に切る。止まっているかは変えない。
6. **頭出し**：周の頭は、出来事 start、lap、void_lap の時刻（`pos` へは切り捨て）。前の周は、いまの周の頭から0.5秒（120）以内なら、もう1つ前の頭。無ければ0。次の周は、次の頭。無ければ `end`。止まっているかは変えない。
7. **補間**（設計4.1の表と5.2）：前後の回分の間を、`at` で直線につなぐのは、位置、舵、回転数、加速度2つ、回す角、速さ、積み上げ。向きは、整数のまま近い側へ折り返してからつなぎ、−π〜πに直す。ギア、灯と印、アクセル、縁石、タイヤの音は、手前の回分の値。次の回分に補間しない印があれば、全部、手前の値のまま。最後の回分より先は、最後の回分の値。
8. **速さ**：録ったtickでは、前後1回分の位置の差 ÷ 6 tick。自分に補間しない印があるか、頭なら、前を使わず、後ろとの差 ÷ 3 tick。次の回分に印があるか、終わりなら、後ろを使わず、前との差 ÷ 3 tick。どちらも使えなければ0。
9. **積み上げ `rolled`**：開いた時に、回分ごとに1度だけ作る。続く2回分の位置の差を、2つの向きの真ん中の向きへ写した長さ（後退は負）を足す。補間しない印の所は、0を足す。
10. **路面**：照会は、1つの時点で1回。前に引いた時点から、`at` が1回分以内のときだけ、前回の区間を渡す。同じ `at` なら、どこから来ても同じ値になること。前回の区間を渡すと答えが変わる所があれば、報告する。
11. **`command`**：`brake` は、尾灯が点いていれば1、でなければ0。`throttle` は録った値。`abs_active`、`tcs_active`、`counter` は印。
12. **`laps`**：`replay.advance()` を、頭の状態から順に当てた表を、開いた時に1度だけ作り、`at` で引く（出来事の時刻が `at` と同じなら、当てた後）。ラインを越えた時刻は切り上げて録ってあるので、整数のtickでは、走行中の周回判定と完全に同じになる。`lap_start` は、秒（`Moment.tick ÷ 60` と同じ起点）で返す（`_shown_lap()` が、そのまま使えるように）。`tick` は `at ÷ 256`（小数のまま）。
13. **`finished`**：lap と void_lap で作り、resync と recover で消す。`tick` は、越えた時刻の切り上げのtick（走行と同じ）。
14. **`spec`**：車の id とセッティングから、世界と同じ道（`apply_setup()` → `spec_from_entry()`）で作り直す。`track` は `build_track()`。
15. **`heard()`**：直近の `step()` が、等速で、4進んだときだけ値を返す。ほか（止まっている、等速でない、`seek()` や頭出しの後の、まだ `step()` していない間、端で4進めなかった）は None。`shifted` は、このtickで新しい回分に入り、その回分のギアが、前の回分と違うとき（補間しない印の回分は除く）。`contact` は、出来事を「前の位置より後、いまの位置まで」で引いた、いちばん速いもの。
16. 逆向きの表示（WRONG WAY）は、作らない。`race_view()` へは、呼ぶ側が False を渡す。

`Playback` は、画面の状態にも、アプリにも、まだつながない（区切り3）。

### 4. テスト（新しい `tests/test_playback.py` と、既存のファイルへの追加）

設計5.5の表の線を、全部見る。線は、テストの頭の定数に、根拠（設計5.5、`spikes/stage2/out.txt`）と一緒に書く。

- **走りとの照らし**：区切り1と同じ4本の走りを、`Sim` と、`Flow` と同じ数え（回す角、積み上げ、終えた周）と、`AudioModel.step()` で回して、毎tickの値を控える。`Playback.moment_at(tick × 256)` と、`heard()` → `request()` の値を、表の線で比べる。変速の前後、当たった前後は、表の幅で分ける。**比べた数**（tick、変速、当たり、灯と印が立ったtick、スキール、走行音、縁石、カウンター）が、それぞれ0でないことを条件にする。
- 見た目と姿勢は、`car_look_of()`、`car_pose_of()`、`race_view()` に、世界と `Moment` を渡して、出た値どうしを比べる（車の値を直に比べる件も置く：両側が同じ関数を通ると、その関数の誤りが出ないため）。
- **壁に当たった前後**：`spikes/stage2/hits.py` と同じやり方で、速さ、角度、距離、録る位相を変えて当て、表の式の内に収まる（30通り以上、録る位相3通りずつ）。
- **コース中央へ戻した所**：戻す短い回を作り、次の回分までは戻す前の値と同じ、次の回分からは、ふだんの線。
- **HUDと頭の状態**：仮の周回路を、運転役で7周（途中に、中央へ戻して無効にした周1つと、`place_car()` でライン待ちへ戻す所1つ）。頭が削られていること、差が None でないtick、無効の周、終えた周の表示（`TIME_DONE`、`TIME_VOID`）、ライン待ち（`TIME_WAIT`）が、それぞれ1つ以上あることを条件に、残っている範囲の全tickで、世界のHUDと `==` で比べる。除くのは2か所だけ：コース中央へ戻したtick（戻す前と後の、2つの状態がある）と、最後の回分のtick（後の1〜2 tickに起きた出来事が、そこへ寄せてある）。
- **どこから来ても同じ**：同じ `at` を、順、逆、飛びの3通りで2,000か所。値が完全に同じ（`==`）。
- **操作**：細目1〜6の全部の場合。全部の速さで、端を超えない。終わりで止まった後、速さを替えるだけで巻き戻せる。1回分だけのリプレイ、20回分のリプレイでも落ちない。
- **音のもと**：等速の1周で、変速と接触の音の数が、走行と同じ。等速でない、巻き戻し、止まっている、飛んだ直後は None。
- `test_car_shape.py`、`test_audio_model.py`、`test_flow.py` への追加（`rolled`、`request()` と `step()` が同じ答えになること）。
- 時間：足すテスト全部で、1つのプロセスで10秒以内。

### 5. 壊す件（`tools/selftest_break.py`）

`-k` で絞る。少なくとも：向きを折り返さずにつなぐ、補間しない印を見ない、速さを片側だけで出さない（印の所で）、端で一時停止にならない、終わりから速さを替えても動かない、出来事を1つ前の時刻で当てる、変速の音を印の所で鳴らす、等速でないときも音を返す、積み上げが後退で増える、`Flow` の積み上げがポーズ中も進む、`AudioModel.request()` が縁石の止めを掛けない。

### 6. 規則、分野

- `replay.md` に、再生の節を足す（当て先に `cp_core/playback.py`、`tests/test_playback.py`）。`audio.md`（`request()` と `Sounds`）、`car-look.md`、`flow.md`（積み上げ）を直す。どれも8,000バイトまで。
- `tools/verify.py` の分野「リプレイ」に、2つのファイルと、テストの語 `playback`、`car_shape`、`views` を足す。

### 7. 測って報告する（線にはしない）

- `moment()` と `heard()` を1回ずつ作る時間（デスクトップ版。等速の1周の平均と99%点）。目安は、更新1回1.5 ms以下（ブラウザ版）なので、デスクトップ版で0.3 ms以下。
- 表の線ごとに、測った最大の値と、線に対する割合。

## 回す検証

- 途中：`python3 tools/check.py`、`python3 tools/test.py -k "…"`、触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`、`--plant-only`。
- 最後：`python3 tools/verify.py --all` を1回、`python3 tools/fingerprint.py`（写しが動いていないこと）。壊す検査の全件は回さない（主が回す）。
- 長いコマンドは、`run_in_background` を使わず、時間切れの上限を延ばして待つ。同じ `out/`、`dist/` を使う道具を、同時に回さない。

## 範囲の外（直さずに報告する）

- 画面、項目、操作のボタン、`shown()`、カメラ（TV、ヘリ）、`.cpr`、保存、ゴースト。
- 世界、車、操作補正、コースのふるまい。ふるまいの写し（`tests/snapshots/`）。`replay.py` の回分の形と、`LAYOUT`。変えたくなったら、止めて報告する。
- `docs/`、`spikes/`、根の `CLAUDE.md`。

## 報告に足して書くこと（6番目）

- 設計5.5の表の線ごとの、測った最大の値と、比べた数。
- 細目1〜16のうち、変えたものと理由。
