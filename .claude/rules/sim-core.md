---
paths:
  - "clipping_point/cp_core/fixed_loop.py"
  - "clipping_point/cp_core/sim.py"
  - "clipping_point/cp_core/rng.py"
  - "tests/test_fixed_loop.py"
  - "tests/test_sim.py"
  - "tests/test_rng.py"
---

# 固定刻み、世界、乱数（cp_core の芯）

指紋の写し、台本、走行の下限は `.claude/rules/fingerprint.md`。

## 約束

- `Sim.step(frame)` の1回が1 tick（1/60秒）。引数は、そのtickの入力フレーム（必須。`InputFrame` でなければ `TypeError`）。世界は tick だけを数え、fps、フレーム番号、実時間を読まない。
- 世界は `Sim(種, 読み込んだ定義, 車の id, コースの id, 走らせ方)` で作る。既定の値は置かない（決めるのは、アプリと道具。走らせ方は `controls.md`）。定義は、作るときに1度だけ引く。無い id は、分かる文の `ValueError`。
- 1 tickの順：入力の要約値 → 操作補正 → 車両モデル → 照会 → 壁の押し戻し → 走った距離と走行の数え → 次のtickの路面と傾き → tick を進める → 周回判定（`race.md`）。前回の区間は、世界が持つ。壁に押し戻したtickは、押し戻した後の位置で照会し直す。
- 車両モデルへ渡す路面（輪ごとの摩擦係数と荒れ、4輪の平均の抵抗）と傾きは、前のtickの照会から出した値。操作補正には、摩擦係数の4輪の平均。出すのは `_take_ground()` の1か所で、`step()` の終わりと、車を置く `_settle()` の両方が呼ぶ（戻した直後のtickに、前の場所の値を渡さない）。
- 輪の所の路面は、車の中心の、コースに沿った距離で引く（割り切り。輪ごとの照会と違う割合は、約0.5%まで。2%を超えたら見直す）。
- 世界は、入力フレームの「押した瞬間」だけを見て動く。「押している」の立ち上がりを、自分では見ない（決まりは `.claude/rules/input.md`）。
- `cp_core` は pyxel、js、`cp_app`、`cp_ui`、`random`、`time` をimportしない。使ってよい標準ライブラリは、許可した一覧にあるものだけ。
- 実描画の判定（`RenderGate`）は「前回の実描画から2 tick以上、または1 tick以上かつ30 ms以上」。自分では時計を読まない（実時間は `cp_app` が引数で渡す）。見た目だけに使い、結果を世界の進行へ戻さない。
- `Sim.summary()`（世界の要約＝指紋）は、整数と文字列だけの、入れ子の無い新しい辞書（JSONにそのまま書ける形）。車の状態は `round(値 × 倍率)` の整数で入れる。小数を、そのまま入れない。
- 要約の項目の名、倍率、デスクトップ版とブラウザ版の比べ方（完全一致、許容差つき、折り返した差）は、`sim.py` の `SUMMARY_FIELDS` の1か所。道具とテストは、そこから引く。
- 走行の数え（走った距離、最高速、変速、壁、後退、照会の取り直し）は、要約に入れる。走った距離は減らさない（後退で減る進行距離 `Sim.laps.progress` とは別）。壁は、当たり始めだけ数える。
- コース中央へ戻す `Sim.return_to_center()`：いまの所の中心線の上へ、コースの向きで、止めて置く。tick は進めない。いまの周は無効になる。呼ぶのは、画面の状態（`flow.md`）のポーズ。
- 操作設定の差し替え `Sim.set_options()`：段階の2組と、割り当てだけ。決まりは `options.md`。
- 乱数は `cp_core/rng.py` だけ。用途ごとの乱数の流れ（`RngSet`）と、ハッシュの抽選（`hash_u64`、`hash_unit`）。組み込みの `hash()` は使わない。
- 新しい仕組みの抽選は、ハッシュの抽選を使い、いまある流れを引かない（後ろの値がずれて、指紋が動く）。1回1〜3マイクロ秒（ブラウザ版は3〜9）かかるので、毎tick、毎輪の内側では呼ばない。
- 集合を回した順に頼らない。文字列の集合は、起動のたびに順が変わる。

## 値を読む口

- 刻みと間引きの定数：`cp_core/fixed_loop.py` の `TICK_HZ`、`RENDER_HZ`、`RENDER_DIVISOR`、`RENDER_MIN_INTERVAL_MS`
- 世界の要約：`Sim.summary()`。比べ方は `summary_compare()`、折り返す項目の1周の長さは `Sim.summary_periods()`
- 入力の要約値：`Sim.input_digest`。受け取った入力フレームを、毎tick量子化して畳み込んだ整数
- 車、車の値、コースの表、直近の照会の値：`Sim.car`、`spec`、`track`、`s`、`lateral`、`surface`（車の中心の所）、`mu`（4輪の平均）、`on_wall`
- 壁に当たり始めた速さ（m/s。当たった回数を数えるtickだけ。ほかは0。要約の外）：`Sim.impact`。読むのは音（`audio.md`）と録る係
- 輪ごとの路面の種類（運転役と音が読む）：`Sim.wheel_surfaces`（並びは `vehicle.WHEELS`）。路面の高さと、傾きの角度（描画が読む。前が高い、左が高い、が正）：`Sim.height`、`pitch`、`roll`
- 車を置き直す口（テストと道具用）：`Sim.place_car(x, z, 向き, 速さ)`。コース中央へ戻した回数：`Sim.recoveries`
- 周回、門、ラップ：`Sim.laps`。直近のtickの出来事：`Sim.lap_events`
- 走らせ方：`Sim.options`（要約には入れない。結果の `start` が、ここから取る）。操作補正の値：`Sim.control_params`。切る速さの倍率：`Sim.steer_scale`（車の値と一緒に、セッティングの段階から作る。`setup.md`）。直近のtickの指令（車へ渡した量と、作動の印。要約には入れない）：`Sim.command`
- 乱数の用途の名：`rng.py` の `PURPOSES`。世界の種と、既定の車とコースの id：`cp_core/flow.py` の `WORLD_SEED`、`CAR_ID`、`TRACK_ID`

## Xを足したらYも

- 世界の状態に項目を足したら、`SUMMARY_FIELDS` の末尾、`Sim.summary()`、`tests/test_sim.py` に足す。
- `Sim` の作り方や `step()` の引数を変えたら、`cp_app/app.py` と `cp_core/flow.py` の呼び出し、`tools/input_reference.py`、`python3 tools/run.py` を確かめる。
- 要約の項目、乱数の用途（`PURPOSES` の末尾）、筋書き（`SCENARIOS` の末尾）を足すか、世界の式を変えたら、指紋の写しを取り直す。

## テストと道具

- テスト `tests/test_fixed_loop.py`：ふつうの進み方で毎秒30回。処理落ちから追い付く間も0回にならない。実時間の決まりは、既定の引数の `RenderGate()` で確かめる。
- テスト `tests/test_sim.py`：1回の `step()` で1 tick。入力の要約値。要約の項目の表。輪ごとの路面と傾きが、1 tick遅れで車へ渡る。壁。走った距離。周回の組み込み。コース中央へ戻す。無い id。
- テスト `tests/test_rng.py`：参照値、流れどうしが動かし合わない、登録の無い用途の名、状態の保存と戻し。
- アプリが実時間を `RenderGate` へ渡していることは、守りのテスト（`tests/test_fixed_loop.py` が `app.py` のソースを読む）と、selftest-break の `web_gate_gets_no_real_time` で見る。実描画が重い場面ができた段で、見直す（走行の場面で、実描画のある周期が、1 tickの長さを超えるのは、600〜840 tickに0〜1回。結果の `perf` の `cycles_over_tick`）。

## 落とし穴

- フレーム番号の偶奇で間引くと、処理落ちから追い付く間に偶奇が固定され、実描画が0回になる（実測）。
- 1回の更新で2 tick進める形にしない。入力の読み取りが毎秒30回に落ちる。
- 浮動小数の結果はデスクトップ版とブラウザ版で一致しない前提で作る。要約と保存は整数で持つ。
