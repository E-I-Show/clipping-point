---
paths:
  - "clipping_point/cp_core/vehicle.py"
  - "clipping_point/data/cars.json"
  - "tests/test_vehicle.py"
  - "tests/test_vehicle_handling.py"
---

# 車両モデル（cp_core/vehicle.py と、車の定義データ）

## 約束

- 車輪の回転を状態に持たない4輪モデル。`Car.step(舵角の指令, アクセル, ブレーキ, 路面の摩擦係数)` の1回が1 tick。刻みの長さは受けない。
- 名を付けて渡す引数（路面、傾き、倍率）は、省くと、結果が1ビットも変わらない。引数を足すときも、同じにする。
- 傾きは、前が高い、左が高い、が正。重力の分は、荷重移動（`axf`、`ayf`）と、出す量（`ax`、`ay`）に入れない。止まっている間は、位置と向きも戻す（戻さないと、坂で滑り続ける）。
- 1 tickの中を `SUBSTEPS`（2）回に分け、世界座標の速度を積分する。各輪の横力と制動力は、その輪を分割1回で止める力まで（止める力の頭打ち）。外すと、極低速で静止しない。
- 路面の抵抗（`roll_extra`）は、動いている向きの逆へ、前後、横、向きの変わりに掛け、0より先へ減らさない。深くロックした輪の力は、滑っている向きの逆へ。空転は、ロックとみない（ブレーキに触れると、進めなくなる）。
- 舵の速さは制限しない。舵角の指令を、車の最大舵角で切るだけ（切る速さは、操作補正が決める）。
- エンジンブレーキは、駆動輪の制動の要求に足す（車輪の進む向きに逆らう）。負の駆動力にしない（後ろ向きに動くと、加速する）。強さは、両方のペダルを離した間だけ足す惰行の上乗せ（`coast_…`。割合は `coast` で渡す）で合わせる。
- デフの左右の移し（速い輪から遅い輪へ）は、エンジンブレーキの間も働かせる。外すと、離したときに後ろが出る。
- 過給は、トルクにだけ掛かる。ターボの無い車は `engine.turbo.base` を1にする（省ける鍵にしない）。
- アクセルとブレーキは0〜1。範囲の外、NaN、負の摩擦係数は `ValueError`（黙って丸めない）。
- 角度は rad、左が正（舵角、ヨーレート、車体座標の横の速度）。
- 車は4台。頭は `kazane` のまま。鍵の順は、4台で同じ。
- 車の値と式の値（タイヤの式、LSD、ATの変速点、変速の長さ、エンジンブレーキ、過給）は、全部、定義データの車の項目に置く。`vehicle.py` に置く数は、物理の定数、単位の換算、`SUBSTEPS`、0で割らないための守り、傾きの上限、最高段の検査の幅だけ。
- 車の項目は、入れ子（`body`、`steering`、`engine`、`drivetrain`、`lsd`、`pace`、`tires`、`suspension`、`brakes`、`aero`、`rest`、`outputs`、`setup`）。鍵の名の終わりに単位を付ける（`_kg`、`_m`、`_rad`、`_s`、`_ticks`、`_rpm`、`_ps`、`_n`、`_m_s`、`_m2`）。
- `pace`（横、制動、駆動の限界）は、目標速度の計算だけが使う（`race.md`）。車の挙動の式では読まない。
- 0で割ることになる値（質量、重量配分、ホイールベース、タイヤの半径など）は、表の定義の範囲で0を外す。
- 車の値（`CarSpec`）は書き換えられない。項目から作るのは `spec_from_entry()`。車（`Car`）は、車の値を受けて作る。
- 位置と速度を外から置くときは `Car.relocate()`（車体座標の速度も置き直す）か `Car.reset()`。属性を直に書かない（次のtickの駆動系が、1 tick古い速度を読む）。
- 車の値の矛盾の検査（`spec_problems`）は、`vehicle.py` に置き、`datadefs.py` が読み込む。`vehicle.py` からは `datadefs` を読み込まない。
- セッティングの段階は、見ない。段階を当てた項目から、車の値を作る（`setup.md`）。

## 値を読む口

- 車の値の型と、鍵の意味：`CarSpec` の注。表の定義は `cp_core/datadefs.py` の `CAR_FIELDS`
- 状態（位置、向き、世界座標の速度、ヨーレート、実舵角、ならした車体加速度、ギア、回転数、変速の残りのtick数 `shift_left`、過給 `boost`）：`Car` の属性。まとめて比べるのは `Car.state()`
- 変速の口：`shift_up()`、`shift_down()`、`shift_to_reverse()`（1速で、変速中でなければ受ける）、`shift_to_forward()`。受けたら True
- 出す量（カウンターの緩和とアシストが使う）：`wheel_util`（前後の使用率）、`wheel_sy`（横の使用率）、`body_slip`、`yaw_err`。輪の並びは `WHEELS`
- 後退のギアの番号：`REVERSE`（−1）。重力加速度：`GRAVITY`
- 最高段の検査の比（上限の回転数に達する速さ ÷ 釣り合いの速さ）：`top_gear_share(車の項目)`
- 設計の表の値からの幅（テストが使う）：`tools/budgets.json` の `vehicle_` で始まる値

## Xを足したらYも

- 車の項目に鍵を足したら、`CAR_FIELDS`、`CarSpec`、`spec_from_entry()`、実物の `cars.json`（`_notes` に「仮の値：」）、`testpacks/extreme/cars.json` の2台、固定の写し（`tests/reference_cars.py`）に足す。壊した場合は、`tests/test_datadefs.py` が鍵の道から作る。
- 車の項目の `shape`（車の形と揺れ。描画用で、走りに効かない）は、`CarSpec` に入れない。読むのは `cp_core/car_shape.py`（`car-look.md`）。車の項目をまたぐ検査は、`datadefs.car_problems()` が、車の値、車の形、段階の値（前の2つに問題が無いとき）の順に呼ぶ。
- 式を変えたら、`tests/test_vehicle.py` の参照値（`MIXED`）を置き直し、指紋の写しを取り直す（単独のコミット）。`STRAIGHT`（カザネ）、`TURBO_STRAIGHT`（シロガネ）、`TURN_4WD`（アラシ。踏んでいる3区間）は、試作の値。どれも固定の写し（`tests/reference_cars.py`）で回すので、変わるのは、式を変えたときだけ。
- 車の値を変えたら、設計の表の値（0-100 km/h、最高速、制動距離、最大横加速度）と、挙動の場面のテストを見る。`pace` の横の値を、測り直して置く。`testpacks/extreme/cars.json` の2台も、カザネと同じ値にする。
- 矛盾の検査を足したら、`tests/test_vehicle.py`、`tests/test_datadefs.py` の `BROKEN`、`tools/selftest_break.py` に足す。

## テストと道具

- テスト `tests/test_vehicle.py`：性質（設計の表との近さ、止まること、運動エネルギーが増えない、AT、後退）は4台で、参照値は固定の写しで見る。過給、路面と傾きの口、範囲の外、矛盾の検査。
- テスト `tests/test_vehicle_handling.py`：挙動の場面（段1の設計の「挙動の課題」）と、グラベルからの脱出（詰み）。線を緩めない。
- 道具 selftest-break の `test_vehicle_` で始まる件。
- 道具 `python3 tools/check.py --only data`：車の値の矛盾（`check_data_car_` で始まる壊す件）。

## 落とし穴

- 変速は13 tick。ATの変速は、変速したtick自身も駆動が0なので、駆動が0なのは14 tick。
- 後退中は、駆動の使用率が負になる（`drive_util` は0のまま）。`wheel_util` の大きさで見る。
- 舵0・全開でも、発進の空転とLSDで、わずかに横へ動く（zと向きが、0ちょうどにならない）。
- 後退中に左へ切ると、車体の向きは右へ回る（前輪は左を向く）。舵の符号を、後退で反転しない。
- 前進のギアで、回転数がアイドリングより低い速さ（1速で毎秒約1.9 m未満）では、クラッチが滑っている扱いで、エンジンブレーキが掛からない。