# 実装役への頼み：段2 区切り1「記録」（リプレイを録る）

> 要約：走行中の車の状態を、3 tickごとに14バイトの整数で録り、周回などの出来事と一緒に、書き換えられない「リプレイ」にまとめる。画面、再生、保存、ファイルは作らない。世界のふるまいと、いまの指紋の写しは、1つも動かさない。
> 細目は主のエージェントが決めたもので、実装の途中で合わなければ、報告に書いて直す。
> 2回に分ける。1回目は、録る係と、画面の状態へのつなぎ込み。2回目は、ふるまいの写し `replay.json`（別のコミットにするため）。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段2 区切り1「記録」。**この頼みでは、1回目だけを行う**（2回目は、主が1回目を確かめてコミットした後に、続けて頼む）
【設計】`docs/design/stage2.md` の2章（2.1〜2.5）と4章。先に全文を読む。5章と8.1は、録った値の使い道として読む
【先に読む規則ファイル】`.claude/rules/audio.md`、`flow.md`、`track.md`、`sim-core.md`、`race.md`、`fingerprint.md`、`verify.md`、`tools.md`、`data.md`
【元にする試作】`spikes/stage2/record.py`、`lines.py`（値の作り方と、測った値。写さず、参考にする）。`spikes/replay/replay.py` は古い（段1の前。使わない）
【コミット】しない。gitは `status` と `diff` だけ

## 先に読むコード

`cp_core/audio_model.py` の全文、`cp_core/flow.py`（`_make_world`、`_step_world`、`_step_pause`、`_forget_the_run`、`_step_menu`）、`cp_core/race.py` の全文、`cp_core/sim.py`、`cp_core/car_shape.py` の `car_look_of()`、`cp_core/camera.py` の `follow_slip()`、`cp_core/track.py` の `Track`（壁の点の作り方は `_crossing()`）、`cp_core/datadefs.py` の `GameData`、`cp_core/storage.py`（チェックサムの書き方）、`tests/test_audio_model.py`、`tests/test_flow.py`、`tools/scripted.py`、`tools/fingerprint.py`、`tools/verify.py` の `AREAS`。

## 1回目：やること

### 1. 音の判定を取り出す（`cp_core/audio_model.py`）

`AudioModel` から、値を受けて結論を出す所を、型 `SoundJudge` に取り出す。走行の音と、録る係が、1つずつ持つ。

```
class Judged(NamedTuple):
    tyre: str | None   # タイヤの音の種類（SKID、ROUGH、無ければ None）
    amount: float      # スキールの量（0〜1）。スキールでなければ0
    kerb: bool         # 縁石に乗っているか（速さと輪の数の線）。効果音の止めは、まだ掛けていない
    contact: bool      # このtickの当たり始めを、音にするか（下の速さの線と、前の接触からの間隔）

class SoundJudge:
    def __init__(self, values: AudioValues) -> None
    def start_over(self) -> None          # 始まりに戻す（鳴っていない。間隔の数えも0）
    def step(self, heard: Heard) -> Judged   # 1 tickに1回
```

- `AudioModel.step()` は、`SoundJudge.step()` の結論から、音の要求を作る。`None` を受けたら、いまと同じく、判定も始まりに戻す。
- **`AudioModel` の答えは、1ビットも変えない**（いまの `tests/test_audio_model.py` が、そのまま通ること。テストの期待を直さない）。効果音の残りと縁石の止め、接触と変速の優先は、`AudioModel` に残す。
- 走行音（`ROUGH`）の大きさは速さから決まるので、`Judged` には入れない（`AudioModel` が、いまの速さから作る）。
- 動いた文に合わせて、`tools/selftest_break.py` の、壊す所の文字（`SKID_STOPS`、`CONTACT_WAITS`、`SHIFT_AFTER_CONTACT`、`KERB_HOLDS` など）を直す。壊す中身は変えない。

### 2. コースの範囲と、データの版（`cp_core/track.py`、`cp_core/datadefs.py`）

- `Track.bounds() -> (x_min, x_max, z_min, z_max)`：左右の壁の点（表の点ごと）の外接箱に、余白2 mを足した値。呼ぶたびに計算してよい（走行ごとに1回）。余白は `track.py` の定数。
- `GameData.data_version(table, ident) -> int | None`：データの版。無い表と、無い id は None。版を持たない表の項目も None。

### 3. リプレイの型と、録る係（新しい `cp_core/replay.py`）

純Python。ほかの `cp_core` だけに頼る。欄の並び、刻み、範囲は、設計4.1の表のとおり。

```
RATE = 3                       # 録る間隔（tick）
FORMAT = (0, 1)                # 形式バージョン（メジャー、マイナー）。上げ方は設計8.2
SAMPLE = struct.Struct("<HHHbbbBBBBb")   # 14バイト。欄の順は x, z, heading, accel_long, accel_lat, steer, rpm, flags, pedal, tyre, turn
EVENT = struct.Struct("<IBBBxHI")        # 14バイト。tick, sub, kind, car, a, b
SUBS = 256                     # 1 tickの中の位置の数

class Grid(NamedTuple):   origin_x_mm, origin_z_mm, step_x_um, step_z_um      # 全部整数。原点は切り捨て、刻みは切り上げ
class Event(NamedTuple):  tick, sub, kind, car, a, b                          # 全部整数
class Head(NamedTuple):   laps, best_ms, history, lap_start, lap_valid        # 残っている頭の時点の、周回の状態
class CarInfo(NamedTuple): car_id, version, paint, setup, transmission, assist
@dataclass(frozen=True, slots=True)
class Replay: mode, track_id, track_version, layout, rate, count, grid, cars, samples, events, head
    # samples は、車ごとの bytes の組（1台14×count バイト）。content_crc は、録った順の回分（車の順につなげる）と、EVENT で詰めた出来事の crc32

def grid_of(bounds) -> Grid
def pack_sample(...) -> bytes / unpack_sample(...)    # 量子化と、物理の単位へ戻す関数。署名は任せる
def advance(head: Head, event: Event) -> Head         # 出来事1つを当てた後の、周回の状態。録る係が頭を削るときと、再生（区切り2）のHUDが、同じものを使う
```

細目：

1. **量子化**：丸めて、範囲の端で切る。向きは1周を65,536等分して折り返す。回転数は `round(log(rpm ÷ 600) ÷ log(8400 ÷ 600) × 255)`。舵0.005 rad、加速度0.0125 g（`GRAVITY` は `vehicle.py` のもの）、回す角0.25度。符号つき1バイトは ±127 で切る（−128は使わない）。
2. **flags**：ビット0〜2がギア（0＝後退、1〜7＝1〜7速）、3が尾灯、4が補間しない印、5がABS、6がTCS、7がカウンター。**pedal**：ビット0〜3がアクセル（`round(t × 15)`。変速中（`car.shift_left > 0`）は0）、4が縁石の音、5〜7は0。**tyre**：0が無し、1〜254がスキール（`1 + round(量 × 253)`）、255が走行音。ビットの番号と刻みは、名前つきの定数の表 `LAYOUT` から引き、量子化も `LAYOUT` の値を使う（2回目の写しと、「形が変わったのに版が同じ」の見張りの元になる）。`LAYOUT` は、JSONに書ける、整数と文字列だけの辞書で、3つの部分を持つ：回分の欄（並びの順に、名、型、刻み、範囲。刻みは整数と単位で持つ：舵は 5 と `mrad`、加速度は 125 と `1e-4 g`、回す角は 25 と `1e-2 deg`、回転数は 600 と 8400 と 255）、旗のビット（名 → 番号。flags と pedal）、出来事（EVENT の欄の並びと、種類の名 → 番号）。
3. **真偽の印**（尾灯、ABS、TCS、カウンター、縁石の音）は、前の回分より後の3 tickのどれかで立っていれば立てる。尾灯の線は `car_shape` の、いまの決まりを使う（同じ式を2か所に書かない）。ほかの欄は、録るtickの値。
4. **録るtick**：`sim.tick % 3 == 0`。作った直後に、tick 0 の1回分を録る（印は全部立てない）。
5. **補間しない印**：`after_recover()` の次に録る回分に、1度だけ立てる。録る前にもう1度戻しても、落とさない。`after_recover()` では、それまでに溜めた真偽の印を捨てる（戻す前の灯を、戻した後の回分に残さない）。
6. **音の判定**は、録る係の `SoundJudge` を、毎tick進める。ポーズ（tickが進まない）では、始まりに戻さない。
7. **出来事**：`LapEvent.time_s` から `divmod(round(time_s × 60 × 256), 256)`（頼んだ時のまま。後で、切り上げに替えた。設計4.4）。種類は1から：start、lap、void_lap、resync、contact、recover。通過点（gate）は録らない。car は0（自車）。a と b は次のとおり：
   - start：a は、これから始まる周の番号（数えた周＋1。`LapEvent.number` は、start ではいつも0なので、写さない）、b は0
   - lap、void_lap：a は数えた周の番号、b はラップ（ms。`laps.history[-1]`）
   - resync、recover：どちらも0。recover の時刻は、いまのtick、sub 0
   - contact：a は当たり始めの速さ（`Sim.impact` を cm/s に丸め、65,535で切る）、b は0。時刻は、いまのtick、sub 0。`SoundJudge` が音にすると決めたものだけ
   - 並びは、いつも時刻の順。1 tickの中は、周回の出来事 → contact の順に足す（周回の出来事は、前のtickとの間の時刻なので、contact より前になる）
8. **残す範囲**：終えた周（無効の周も1周）を、直近の5周（`race.HISTORY_MAX`）と、いまの周。6周目を終えたら、残す中でいちばん古い周の始まりを含む回分（始まりの時刻以下で、いちばん近い、録ったtick）より前を捨てる。始まりより前の助走や、周の間のライン待ちは、その範囲にあれば残る。
9. **長さの上限**：12,000回分。超えたら、上限の内に入るまで、頭から捨てる。1度に捨てる量は、次のどちらか：
   - 「次の周の始まり」まで。次の周の始まりは、周の始まり（start、lap、void_lap）のうち、それを含む回分（始まりの時刻以下で、いちばん近い、録ったtick）が、いまの頭の回分より**後**になる、いちばん早いもの。頭の回分の0〜2 tick後に残っている始まりは、数えない（数えると、捨てる量が0になり、抜けられない）。捨てた後に、6,000回分以上が残るときだけ
   - それが無いか、6,000回分を割るなら、200回分（10秒）。（走っている周が長いだけのときに、終えたばかりの周まで失わないため）
10. **頭を捨てるとき**：捨てた回分の時刻より前（頭の時刻より前）の出来事を、順に `advance()` で `Head` へ当てて、並びから外す。頭の時刻とちょうど同じか、後の出来事は残す。残した範囲の始まりの周の lap（前の周の終わり）は、頭の0〜2 tick後に残る。`Head.lap_start` は、`(tick, sub)`（頭の回分を0とした時刻。負もとる）か、ライン待ちなら None。
11. **`Head` の中身**は、`LapCounter` と同じ意味：`laps` は無効の周も数える。`best_ms` は有効な周の最速か None。`history` は (ms, 有効か) を5つまで。`resync` は、`lap_start` を None、有効を True に。`recover` は、ライン待ちでなければ、いまの周を無効にする。
12. **`finish() -> Replay | None`**：20回分に満たなければ None。時刻は、全部、残っている頭の回分を0にした値。最後の回分より後の出来事は、最後の回分の時刻（sub 0）へ寄せる。呼んだ後も、録る係は壊れない（2度呼んで同じ値）。
13. **バッファ**は、1本の `bytearray`。出来事は、時刻を世界のtickのまま持ち、`finish()` で頭を引く。

```
class Recorder:
    def __init__(self, sim, audio_values, versions, paint) -> None    # versions は (車の版, コースの版)。署名は、使いやすい形に変えてよい
    def after_tick(self, sim, turn: float) -> None    # 世界を1 tick進めた後に、毎回
    def after_recover(self, sim) -> None              # Sim.return_to_center() の直後
    def finish(self) -> Replay | None
    count -> int                                      # いま残っている回分の数
```

録る係は、世界を読むだけ。`Sim` に値を足さない。`mode` は `time_attack`、`layout` は、コースの項目の値。

### 4. 画面の状態へのつなぎ込み（`cp_core/flow.py`）

- `_make_world()` で、新しい `Recorder` を作る。`_step_world()` の終わり（`_turn` を進めた後）で `after_tick(session, self._turn)`。ポーズの RETURN TO TRACK は、`return_to_center()` と `_forget_the_run()` の後に `after_recover(session)`。
- FINISH で `finish()` し、値があれば「直前の走り」として持つ（`Flow.last_replay`。読むだけの口）。None なら、前の「直前の走り」を残す。TITLE、RESTART では、録っていたものを捨てる（`finish()` しない）。
- 「直前の走り」は、次の走行の録る係が20回分を超えた時に消す（続けて押した AGAIN で、すぐ消えないため）。
- `_turn` は、DRIFT CAM が OFF でも進んでいる（いまのまま）。録るのは、入り切りを見る前の値。
- 画面、項目、`view()` は変えない。

### 5. 規則、分野、目次

- 新しい `.claude/rules/replay.md`（8,000バイトまで。当て先は `cp_core/replay.py` と `tests/test_replay.py`）：約束（世界に触れない、欄の並びと刻みは `LAYOUT` の1か所、印は3 tickをまとめる、上限と捨て方、時刻の単位）、値を読む口、Xを足したらYも、テスト、落とし穴。根の `CLAUDE.md` の「規則ファイルの目次」に1行足す（`car-look.md` の行の前。ほかの行は触らない）。
- `audio.md`（`SoundJudge`）、`flow.md`（`Recorder` を持つ、直前の走り）、`track.md`（`bounds()`）、`data.md`（`data_version()`）に、1文ずつ足す。どれも8,000バイトまで（`audio.md` は残りが31バイトなので、同じ意味のまま、ほかの文を短くして入れる。決まりを落とさない）。
- `tools/verify.py` の `AREAS` に、分野「リプレイ」を足す（並びは、計画の表の順で「カメラと画面の状態」の次。`tests/test_verify.py` の、分野の並びの一覧も直し、この分野の確かめを、ほかの分野と同じ形で足す）：ファイルは上の2つ、テストの絞りは `replay or storage or fingerprint or audio_model or flow`、手順は run、run-drive、run-flow-drive、run-flow-menu、web-smoke。

### 6. テスト（新しい `tests/test_replay.py` と、既存のファイルへの追加）

設計4.5の線を、全部見る。

- **録った値**：筋書き `lap_2700`、`akane_2400`、`wall_780`（`fingerprint.scenario_named()` と `script_of()`）と、縁石とカウンターを通す周回1本（カザネ、アカネ・ショート、`DriverConfig(analog=False, grip=0.98, seed=3)`、9,000 tick）を、`Sim` と `Recorder` だけで回し、全部の回分の全部の欄を、テストの中に別に書いた式（`replay.py` の関数を呼ばない）で、毎tickの世界の控えから作った整数と、`==` で比べる。4本を合わせて、尾灯、ABS、TCS、カウンター、縁石、スキール、走行音、接触、変速、後退が、それぞれ1回分以上あることを条件にする（0なら落とす）。4本の世界は、テストのモジュールの中で1度だけ回して使い回す。
- **出来事**：同じ4本で、出来事の全部（種類、tick、sub、a、b）を、世界の控えから、テストの中の式で作った並びと `==` で比べる。並びが時刻の順であること。作り物の世界で、10 tick以内に続く当たり、毎秒0.5 m未満の当たり、655.35 m/sを超える当たりを渡し、録られた contact の並びを、数で照らす（録る係が、判定を見ずに `Sim.impact` を全部録る形で落ちること）。ラインを越えるtickと当たるtickが同じ場合を1つ入れる。
- **世界に触れない**：録るときと録らないときで、世界の要約が同じ（筋書き3本）。
- **残す範囲**：作り物の世界（車の値は一定。`LapCounter` は実物に、進む距離を渡す）で、無効の周1つ、resync 1つ、recover を含む7周以上を回し、残る周が5つ、時刻、出来事、頭の状態が、別に数えた値と合う。`Head` に残りの出来事を `advance()` で当てると、最後に、実物の `LapCounter` の `laps`、`best_ms`、`history`、`lap_start`（1/256 tick以内）、`lap_valid` と一致する。
- **長さの上限**：止まったまま、ライン待ちで前後に動く、1周が10分を超える、1周が約2分の走りで6周を終えて頭を切った後にもう1度上限へ届く、の4つで、12,000回分を超えない。10分の周を終えた直後に、その周の終わりの5分以上が残る。
- **補間しない印**：録るtickの直後、1 tick後、2 tick後に戻す、続けて2度戻す、戻してすぐ `finish()`、の全部で、次の回分に1度だけ付くか、付く回分が無いまま終わる。例外にならない。
- **`finish()`**：19回分で None、20回分で値。2度呼んで同じ。返した値は、その後の録りで変わらない。最後の回分より後の出来事が寄る。
- **範囲に入らないものを落とす**（出荷するデータと、試験用データの全部で見る）：刻みが20 mmを超えるコース、舵の最大が0.635 radを超える車、8速以上の車、アイドリングと上限の回転数が600〜8,400の外の車、`slip_max_deg` が31.75度を超える視点。
- **`Flow`**（`test_flow.py` に足す）：`Flow` を通した録りが、`Sim` と `Recorder` を直に回した録りと同じ（回す角も）。スキールが鳴っている途中（使用率が、鳴り止みと鳴り始めの線の間）でポーズを開き、数tick後に RESUME で閉じる回を含める（ポーズの後の回分のスキールが、直に回したものと同じ。止めずに続けていること）。FINISH で残り、TITLE と RESTART で捨て、AGAIN の後、20回分まで前の走りが残る。1秒たたずに FINISH しても、前の走りが残る。RETURN TO TRACK で印と出来事が付く。
- **`SoundJudge`**：`AudioModel` と `SoundJudge` を並べて回し、ポーズ（`None`）の後の違いが、設計4.1のとおり。
- **`bounds()`、`data_version()`**：壁の点が全部、余白つきで中にある。無い id は None。
- 時間：足すテスト全部で、1つのプロセスで6秒以内（道具 test は、ファイルを組に分けて回す）。`tools/test.py` の `HEAVY` に入れるかは、測って決める。

### 7. 壊す件（`tools/selftest_break.py`）

`-k` で絞る。少なくとも次の8件：印が録るtickの値だけになる、補間しない印が次の次の回分に付く、頭を捨てるとき出来事を `Head` へ当てない、上限が効かない、録る係が判定を見ずに接触を全部録る、`Flow` がポーズを開くときに録る係の判定を `start_over()` する、TITLE で「直前の走り」が替わる、`AudioModel` の縁石が、効果音の止めの後の値を判定へ返す（または、判定が止めの後の値になる）。期待の語に、件数を直に書かない決まり（`verify.md`）を守る。

### 8. 測って報告する（線にはしない）

- `akane_2400` で、`after_tick()` の平均の時間（デスクトップ版。プロセスを分けて5回の最小と中央値）。目安は0.03 ms以下。
- 筋書き3本の、回分の数、出来事の数、`content_crc`。

## 回す検証

- 途中：`python3 tools/check.py`、`python3 tools/test.py -k "…"`、触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`、`--plant-only`。
- 最後：`python3 tools/verify.py --all` を1回、`python3 tools/fingerprint.py`（指紋の写しが動いていないこと）。壊す検査の全件は回さない（主が回す）。
- 主が、別の複製（`/tmp` の下）で、壊す検査の全件を裏で回している。機械が混んで、`web-smoke` と `run --realtime` と `audio` だけが、時間の線で外れることがある。外れたら、その手順だけを `python3 tools/verify.py --steps <名>` で回し直し、両方の結果を報告に書く。
- 長いコマンドは、`run_in_background` を使わず、時間切れの上限を延ばして待つ。同じ `out/`、`dist/` を使う道具を、同時に回さない。

## 2回目：やること（1回目がコミットされた後に、続けて頼む）

- `tests/snapshots/replay.json`：筋書き `lap_2700`、`akane_2400`、`wall_780` を録ったものの、回分の数、出来事の並び、`content_crc`、頭の状態、範囲（`Grid`）と、形式バージョンと `LAYOUT`。書く口は `python3 tools/fingerprint.py --update`、照らすのは `python3 tools/fingerprint.py`（写しが1つ増える）。
- `LAYOUT` が変わったのに、形式バージョンが上がっていなければ、`--update` は、何も書かずに1（`reason=version_not_raised`。データの版と同じやり方）。
- テスト、壊す件、`fingerprint.md`、`replay.md`。

## 範囲の外（直さずに報告する）

- 再生、画面、項目、`.cpr`、保存、3Dの場面、車輪の回転の式（区切り2）。`AudioModel` を、判定と、音の要求を作る所の2つに分けること（区切り2）。
- 世界、車、操作補正、コースのふるまい。いまのふるまいの写し（`tests/snapshots/`）。動いたら、止めて報告する。
- `docs/`（この区切りの作業記録、言葉の表は、主が書く）、`spikes/`、根の `CLAUDE.md` の、目次の1行のほか。

## 報告に足して書くこと（6番目）

- 録った値の照らしで、比べた回分の数と、印ごとの回分の数。
- 細目1〜13のうち、変えたものと理由。
- `audio.md` を短くするために直した文（前と後）。
