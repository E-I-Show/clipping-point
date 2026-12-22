---
paths:
  - "clipping_point/cp_core/controls.py"
  - "clipping_point/cp_core/options.py"
  - "clipping_point/data/assists.json"
  - "tests/test_controls.py"
  - "tests/test_options.py"
---

# 操作補正の最小版（本体は、段1 区切り3の後半で作り替える）、走らせ方、開始の指定

入力フレーム、台本、入力アダプタは `.claude/rules/input.md`。

## 約束

- `controls.step()` を、毎tick、車両モデルの直前に1回呼ぶ。返すのは `Command`（舵角の指令 rad、アクセル、ブレーキ、変速の指示）。
- 入力の合成：舵、アクセル、ブレーキごとに、デジタル値が0でなければデジタル値、そうでなければアナログ値。
- 舵の上限は、設計の式（`steer_limit()`）。切る速さは、舵の上限に対する割合。舵の速さを決めるのは、ここだけ。
- 後退：毎秒0.5 m未満で、ブレーキだけを0.5秒押すと、後退へ入る指示。後退中は、ブレーキの入力が駆動、アクセルの入力が制動（舵の向きは、変えない）。後退中に、アクセルを押していて、ほぼ止まっていれば、前進へ戻る指示。
- 「押している」は、合成した後の値が、線（`pedal_press_min`）以上のこと。0との比較にしない（遊びの除去が無い）。
- 状態（`ControlState`）は、舵角の指令と、ブレーキを押し続けているtick数だけ。世界が持つ。後退中かは、車のギアを受ける。
- 値（`ControlParams`）は、表 `assists` の項目（`DEFAULT_SET` の1つだけ）と走らせ方から、`resolve()` が、世界を作るときに1度だけ作る。毎tickの計算は、段階も、ペダルの割り当ても見ない。
- 項目の中は、`items`（調整項目8つの段階1〜5の値）、`presets`（既定の段階）、`fixed`（固定の値）、`reverse`（後退の条件）。どの鍵も必須。
- アナログ操作の値はアナログの組、デジタル操作の値はデジタルの組の段階から引く。その扱いで意味の無い項目は3で、読まない。
- ペダルの遊び（`pedal_dead`）は `fixed` の値。割り当てが `r_stick` のときだけ、アナログの組の DEAD ZONE の値。
- `controls.py` から `datadefs` を読み込まない（読み込み検査が、`assist_problems()` を呼ぶ）。

## 走らせ方と、開始の指定（`cp_core/options.py`）

- 走らせ方 `RunOptions`：アシスト、段階の組2つ、ペダルの割り当て。既定の値は置かない（道具とアプリの食い違いに気づけない）。形の誤りは、作るときに `ValueError`。
- 開始の指定 `StartSpec`：車、コース、走らせ方。検証の口からJSONで渡す（`CP_SMOKE_START`、`window.CP_PROBE` の `start`）。省いたら、アプリの既定（`app.py` の `default_start()`：定数の車とコース、保存したアシスト、`presets`、`trigger`）。
- `main()` が1度だけ決めて、世界と3Dの場面を、同じ値から作る。結果の `start` は、世界（`sim`）から取る。渡された値を写さない。
- 道具の走らせ方は、`tools/input_reference.py` の `tool_options()` の1か所。アプリの既定の、道具の側の期待する値は `app_start()`。

## 値を読む口

- 調整項目の名と順：`controls.ITEMS`。既定の段階：`preset_levels(項目)` → (アナログの組, デジタルの組)
- 割り当ての名、段階の範囲：`options.py` の `PEDALS`、`LEVEL_MIN`、`LEVEL_MAX`
- 世界の走らせ方：`Sim.options`。操作補正の値：`Sim.control_params`

## Xを足したらYも

- `fixed` に鍵を足したら、`ASSIST_FIELDS`、`ControlParams`（同じ名）、`assists.json`、`tests/test_datadefs.py` の鍵の道の一覧。対になる値は、`RISING_PAIRS` か `TARGET_PAIRS` にも。
- 調整項目に鍵を足したら、上に加えて `resolve()` と、`tests/test_controls.py` の `DESIGN_ITEMS`、`LEVEL_FIELDS`。
- `presets` を変えたら、`tools/input_reference.py` の `PRESET_ANALOG`、`PRESET_DIGITAL` も。
- 走らせ方に項目を足したら、`OPTION_KEYS`、`as_value()`、`start_from_value()`、`default_start()`、`tools/input_reference.py`。
- 式か、走りに効く値を変えたら、指紋の写しを取り直す。

## テストと道具

- `tests/test_controls.py`：段階の引き直し、検査、入力の合成、舵の上限（設計の表の値）、切る速さ、後退。`tests/test_options.py`：形の検査、道具の側の値、アプリの既定と配線。
- 道具 run の確かめ `sim_ids`：世界が使った値（結果の `start`）が、渡した値と同じ。アプリの既定で回るのは、手順 `run-default` と、web-smoke の `storage_blocked` だけ。
- 壊す件は `test_controls_`、`test_options_`、`run_given_`、`run_pack_given_`、`run_default_`、`check_data_assist`。

## 落とし穴

- 高いギアのまま止められた車は、ATが1速へ下げ終わるまで、後退へ入れない（指示は、毎tick出る）。
- 道具の車とコースの既定は、アプリの定数と同じ値。渡した id を捨てても、既定の run では見えない（手順 `run-pack` が、違う id を渡す）。
