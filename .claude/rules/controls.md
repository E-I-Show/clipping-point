---
paths:
  - "clipping_point/cp_core/controls.py"
  - "clipping_point/data/assists.json"
  - "tests/test_controls.py"
---

# 操作補正の最小版（段0 区切り9。本体は、段1で作り替える）

入力フレーム、台本、入力アダプタは `.claude/rules/input.md`。

## 約束

- `controls.step()` を、毎tick、車両モデルの直前に1回呼ぶ。返すのは `Command`（舵角の指令 rad、アクセル、ブレーキ、変速の指示）。
- 入力の合成：舵、アクセル、ブレーキごとに、デジタル値が0でなければデジタル値、そうでなければアナログ値。
- 舵の上限は、設計の式（`steer_limit()`）。切る速さは、舵の上限に対する割合。舵の速さを決めるのは、ここだけ。
- 後退：毎秒0.5 m未満で、ブレーキだけを0.5秒押すと、後退へ入る指示。後退中は、ブレーキの入力が駆動、アクセルの入力が制動（舵の向きは、変えない）。後退中に、アクセルを押していて、ほぼ止まっていれば、前進へ戻る指示。
- 「押している」は、合成した後の値が、線（`pedal_press_min`）以上のこと。0との比較にしない（遊びの除去が無い）。
- 状態（`ControlState`）は、舵角の指令と、ブレーキを押し続けているtick数だけ。世界が持つ。後退中かは、車のギアを受ける。
- 値は、定義データの表 `assists` の項目（id は `DEFAULT_SET`。仮の1組）。型は `ControlParams`、表の定義は `datadefs.py` の `ASSIST_FIELDS`。

## Xを足したらYも

- 操作補正の項目に鍵を足したら、`ASSIST_FIELDS`、`ControlParams`、`params_from_entry()`、`assists.json` に足す。式か値を変えたら、指紋の写しを取り直す。

## テストと道具

- テスト `tests/test_controls.py`：入力の合成、舵の上限（設計の表の値）、切る速さ、後退（車両モデルとつないで、後ろへ進み、前進へ戻る。両方のペダルで行き来しない）。壊す件は selftest-break の `test_controls_`。

## 落とし穴

- 高いギアのまま止められた車は、ATが1速へ下げ終わるまで、後退へ入れない（指示は、毎tick出る）。
