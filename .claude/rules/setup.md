---
paths:
  - "clipping_point/cp_core/setup.py"
  - "clipping_point/data/cars.json"
  - "tests/test_setup.py"
  - "tests/control_rig.py"
---

# セッティングの対応（段階から、車の値と、切る速さの倍率へ）

車両モデルと車の項目は `.claude/rules/vehicle.md`、操作補正、アシスト、走らせ方は `controls.md`、読み込み検査は `data.md`。選ぶ画面と保存は、まだ無い（段3）。

## 約束

- 口は2つ：`apply_setup(車の項目, 段階の組)` → 新しい車の項目（渡された項目は、書き換えない）、`steer_scale(車の項目, 段階の組)` → 切る速さの倍率。世界が、作るときに、両方を1度だけ呼ぶ。返した項目に、もう1度当てない（2度掛かる）。
- 段階の組は、6つの整数。並びは `ITEMS`（ギア比、ウイング、サスペンション、ブレーキバランス、トラクション、ステアリング）、番号は左から1〜5（ステアリングは1〜3）。標準は `STANDARD = (3, 3, 3, 3, 3, 2)`。既定は置かない：走らせ方（`RunOptions.setup`）が持ち、アプリも道具も `STANDARD` を渡す。
- 標準の段階の項目には、掛け算も足し算もせず、元の値を、そのまま返す（表も読まない）。標準の車の走り（指紋の写し）を、1つも動かさない。動いたら、写しを取り直さずに、原因を直す。
- 段階の値は、`cars.json` の車ごとの鍵 `setup`。当て方は、鍵ごとに `setup.py` の `RULES`：掛ける（`…_k`）、足す（`…_add…`）、置き換える（単位だけの名、`lock`、`bump_loss`、`drive_use_k`）、渡す強さ（`transfer_k`。ロック率の違いを打ち消した上で掛ける）。6項目が書き換える鍵は、重ならない。
- 走りの式は、段階を知らない。段階は、車の値と倍率に直してから渡す。舵の上限は、車の値（最大グリップの滑り角、グリップ）から引くので、付いて変わる。
- トラクションは、車ごとに3つの値。ロック率だけ、許容の倍率だけでは、立ち上がりが順に並ばない（段1 区切り10の下調べ）。`drive_use_k` は、アシストの、直進の駆動の許容にだけ、走り出した後だけ掛かる（止まりかけに掛けると、グラベルから出るのが遅くなる）。下端の値は変えない。
- ギア比は、駆動の効率も、わずかに変える（割り切り。減速比だけだと、加速が順に並ばない）。
- 音、HUDの回転数の合図、`pace`（目標速度の限界）は、セッティングで変わらない。最高段の速さの検査は、標準の値にだけ掛ける。
- 線を外れたら、線を緩めない。先に、測った条件が同じかを確かめ、次に、段階の値を、いちばん小さい幅で動かす。標準の値と、車両の式は、動かさない。

## 値を読む口

- 項目、段階の数、標準、当て方：`cp_core/setup.py` の `ITEMS`、`LEVEL_COUNTS`、`STANDARD`、`RULES`
- 世界が使った値：`Sim.spec`（段階を当てた車の値）、`Sim.steer_scale`、`Sim.options.setup`
- 段階の順を測る関数と、その条件：`tests/control_rig.py` の `reach_in_six_seconds()`、`flat_out()`、`most_side_g()`、`turn_in_under_braking()`、`corner_exit_gain()`、`turned_on_lift()`、`ticks_to_the_lock()`。両端の組：`edge_setups()`、`UNSTABLE`。乱数の組：`random_setup()`

## Xを足したらYも

- 段階の値に鍵を足したら、`RULES`、`CAR_FIELDS`、実物の4台、`testpacks/extreme/cars.json` の2台、`tests/reference_cars.py`、`tests/test_setup.py` の手で書いた数、`tests/test_datadefs.py` の鍵の道、`tools/selftest_break.py` の `SETUP_KEYS`。
- 段階の値を変えたら、`python3 tests/control_rig.py --setup order`（段階の順）、`edges`（両端の場面）、`quick`（ステアリング3）、`escape`（グラベル。約2分半）、`wild`（場面17、400組）を回し、`tests/test_setup.py` の手で書いた数を直す。
- 車の標準の値（`lock`、`load_transfer_s`、`bump_loss`、`drive_use_k`）を変えたら、段階の値の、標準の所も同じ値にする（読み込み検査が落とす）。
- 車の値、アシスト、操作補正の式を変えたら、上の表も回す。標準の車で通っても、両端で外れることがある。
- 場面の部品に、円から始まる場面を足したら、円に乗せる車も `spec(車, options.setup)` で作る（違えば、`Rig` が止める）。

## テストと道具

- テスト `tests/test_setup.py`：手で書いた数との照らし（1項目を1段階ずつ、4車種）、世界と部品の配線、段階の順、両端の車の必ず守る線、2つの働きを切ると滑ること。全部の組は、上の表で回す。
- テスト `tests/test_controls.py` の `…once_it_is_moving`、`…to_the_last_digit`：`drive_use_k` の式。`tests/test_options.py`：段階の組の型と範囲。
- 壊す件は `test_setup_`、`check_data_setup_`、`test_controls_drive_use_`、`test_options_…setup…`。

## 落とし穴

- 空力の前の配分、荷重移動の時間、最大グリップの滑り角は、左右を逆にしても、走りの量のどの線にも掛からない。拾うのは、手で書いた数との照らしだけ。
- 渡す強さの倍率は、後輪駆動の2台で、標準が山になる（単調でない）。読み込み検査は、並びの順を見ない。
- 指紋と道具 drive は、標準の組だけで回る。ほかの段階の崩れは、出ない。
- アシストOFFの立ち上がりは、左の2段で、わずかに逆に並ぶ（1段で時速0.5 kmまで）。左端を弱めると曲がり始めも立ち上がりも良くなるので、両方は並べられない。
- 場面17のセッティングは、場面の乱数と別の乱数で引く。同じ乱数の列に足すと、番号と操作の組の対応が変わる。
