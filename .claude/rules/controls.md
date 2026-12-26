---
paths:
  - "clipping_point/cp_core/controls.py"
  - "clipping_point/cp_core/assist.py"
  - "clipping_point/cp_core/options.py"
  - "clipping_point/data/assists.json"
  - "tests/test_controls.py"
  - "tests/test_control_scenes.py"
  - "tests/control_rig.py"
  - "tests/test_options.py"
---

# 操作補正とアシスト、走らせ方、開始の指定

入力フレーム、台本、入力アダプタは `.claude/rules/input.md`。式の順と意味は `controls.py` と `assist.py` の頭の注。

## 約束

- `controls.step()` を、毎tick、車両モデルの直前に1回呼ぶ。車は、前のtickを終えたものを読むだけ。返すのは `Command`（舵角の指令 rad、アクセル、ブレーキ、倍率2つ、変速の指示、作動の印3つ）。
- 舵の速さを決めるのは、ここだけ（車両モデルは制限しない）。最後に `limit_steer_rate()` を掛ける（AI車も使う）。セッティングの倍率 `steer_scale` も、ここで掛ける。
- 扱い（アナログかデジタルか）は、舵、アクセル、ブレーキごと。どちらの入力も無ければ、直前の扱いを保つ。
- カウンターの緩和：上限を広げるのは、後軸の流れる向きへ切っている間だけ。切る速さの倍率は、向きに関わらず掛ける（戻しが遅いと、逆側へ振り返す）。段階の強さ（`gain`）は1か0（中途半端だと、何もしないより悪い）。車速で絞らない。
- 後退：毎秒0.5 m未満で、ブレーキだけを0.5秒押すと、後退へ入る指示。後退中は、ブレーキの入力が駆動、アクセルの入力が制動（舵の向きは、変えない）。後退中に、アクセルを押していて、ほぼ止まっていれば、前進へ戻る指示。
- 「押している」は、合成した値（遊び、カーブ、踏む速さの前）が線（`pedal_press_min`）以上で、遊びの中でないこと。
- 上げ下げの指示は、MT だけ（断る条件は `_manual_shift()`）。車へ渡すのは `apply_shift()` だけ。MT で2速以上で止まったら、1段ずつ下げて、後退へ入れる（詰み）。
- アシスト（`assist.limit_pedals()`）は、ペダルの量だけを直す。舵に触れない。使用率の符号は、制動は進む向き、駆動はギアの向きで、正にそろえる。
- 惰行の上乗せの割合（`Command.coast`）は、人のペダルから決め、アシストONでは、曲がり込みで消す（`coast_extra_…`）。
- 後輪が流れている間は、前輪の制動を抜かない（`brake_hold`。抜くと、前輪の横の力だけが戻って、かえって回る）。車体が滑ったら、横滑り防止（`slide_…`）がブレーキを足し、アクセルを抜く。滑り角は、左右の両方を見る。印は `tcs_active`。どちらも0で切れる。
- 止まりかけでは、横の使用率で、駆動の許容を下げない（走り出せなくなる＝詰み）。直進の許容での絞りは、切らない。走り出した後だけ、車の値 `drive_use_k` を掛ける（`setup.md`）。
- 状態（`ControlState`）は、世界が持つ。車を置き直すと、作り直す。後退中かは持たない（車のギア）。
- 値（`ControlParams`）は、表 `assists` の項目（`DEFAULT_SET` だけ）と走らせ方から、`resolve()` が作る（世界を作るときと、差し替えるとき。`options.md`）。毎tickの計算は、段階も割り当ても見ない。
- 項目の中は、`items`（調整項目8つの段階1〜5の値）、`presets`（既定の段階）、`fixed`、`reverse`（後退の条件）、`touch`（`touch.md`）。どの鍵も必須。
- アナログ操作の値はアナログの組、デジタル操作の値はデジタルの組の段階から引く。COUNTER の余裕と倍率は、1つの並びを、両方の扱いが使う。
- ペダルの遊び（`pedal_dead`）は `fixed` の値。割り当てが `r_stick` のときだけ、アナログの組の DEAD ZONE の値。
- `controls.py` から `datadefs` を読み込まない（読み込み検査が、`assist_problems()` を呼ぶ）。

## 走らせ方と、開始の指定（`cp_core/options.py`）

- 走らせ方 `RunOptions`：アシスト、段階の組2つ、ペダルの割り当て、変速の方式、セッティングの段階。既定の値は置かない。
- 開始の指定 `StartSpec`：車、コース、走らせ方。検証の口からJSONで渡す（`CP_SMOKE_START`、`window.CP_PROBE` の `start`）。
- 省いたら、タイトルから始まる。世界は `Flow` が作る。結果の `start` は、世界から取る（渡された値を写さない）。
- 道具の走らせ方は、`tools/input_reference.py` の `tool_options()` の1か所（応答カーブは直線）。アプリの既定の、道具の側の期待する値は `app_start()`。

## 値を読む口

- 調整項目の名と順：`controls.ITEMS`（画面は `options.md`）。既定の段階：`preset_levels(項目)` → (アナログの組, デジタルの組)
- 割り当ての名、段階の範囲：`options.py` の `PEDALS`、`LEVEL_MIN`、`LEVEL_MAX`
- 直近の指令：`Sim.command`。いまの舵の上限（緩和で広がった分も）：`Sim.control.limit`。走らせ方：`Sim.options`。値：`Sim.control_params`

## Xを足したらYも

- `fixed` に鍵を足したら、`ASSIST_FIELDS`、`ControlParams`（同じ名）、`assists.json`、`tests/test_datadefs.py` の鍵の道の一覧。対になる値は、`RISING_PAIRS` か `TARGET_PAIRS` にも。
- 調整項目に鍵を足したら、上に加えて `resolve()`、`ANALOG_ITEMS`、`DIGITAL_ITEMS` と、`tests/test_controls.py` の `DESIGN_ITEMS`、`LEVEL_FIELDS`。
- `presets` を変えたら、`tools/input_reference.py` の `PRESET_ANALOG`、`PRESET_DIGITAL` も。
- 走らせ方に項目を足したら、`OPTION_KEYS`、`as_value()`、`start_from_value()`、`default_start()`、`tools/input_reference.py`。
- 式か、走りに効く値を変えたら、`python3 tests/control_rig.py` で表を見て、無作為の操作も数を増やして回し（`--random 1500 --first 番号`。スピン0）、指紋の写しを取り直す。走る筋書きは、デジタル操作だけなので、アナログ操作の値と式（切る速さ、カーブ、スティックの緩和）を変えても、写しは動かない。見るのは `test_controls`、`test_control_scenes`、道具 drive。

## テストと道具

- `tests/test_controls.py`：式が決めた量を出すこと。`tests/test_control_scenes.py`：合格の線（段1の設計の6.6の17場面。1、2、10は必ず満たす。17は、番号で決まる無作為の操作300組。1〜3、13、14、16は、MT でも）。`tests/test_options.py`：走らせ方と配線。
- 道具 run の確かめ `sim_ids`：世界が使った値が、渡した値と同じ。アプリの既定で走る手順は `run-default` と `run-flow-menu`。
- 壊す件は `test_control`、`test_options_`、`run_given_`、`run_pack_given_`、`run_default_`、`check_data_`。

## 落とし穴

- 場面1〜12は、ロック防止を丸ごと外しても通る。見るのは、線の無い場面「制動しながら曲がれること」。
- 横滑り防止は、ほかの働きの崩れを隠す。駆動の絞りを外しても、場面1、2は15度の線に収まり、道具 drive の短い回も事故0（場面1、2では、7度に届かないことも見る。drive は、長い回で落ちる）。
- 場面17の乱数を引く順を変えない（組を、番号で名指ししている）。
- 緩和の値は、スティックだけで決めない。キーは、いっぱいに切るしかないので、広げすぎると逆側へ振り返す。
- 渡した車の id を捨てても、既定の run では見えない（手順 `run-pack` が、違う id を渡す）。
