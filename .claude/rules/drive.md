---
paths:
  - "tools/driver.py"
  - "tools/drive.py"
  - "tools/scripted.py"
  - "tests/test_driver.py"
  - "tests/test_drive_tool.py"
  - "tests/test_scripted.py"
---

# 運転役、周回の道具 drive、筋書きの台本

道具の共通の決まりは `.claude/rules/tools.md`、周回判定と目標速度は `race.md`、操作補正は `controls.md`、指紋の筋書きは `fingerprint.md`。式の順と意味は、それぞれのファイルの頭の注。

## 約束（運転役。`tools/driver.py`）

- 世界1つに `Driver` を1つ。毎tick、`sim.step()` の前に `decide(sim)` を1回呼び、返った入力フレームを `step()` へ渡す。
- 世界は、読むだけ。書き換えない。世界の乱数の流れも引かない（指紋を動かさない）。乱数は、運転役が、自分の種で持つ。
- 反応の遅れ（6 tick）、手のぶれ（0.03）、判断の刻み（7 tick）、グリップ0.72、種は、計画の条件。走りを合わせるために動かさない。直してよいのは、式と、その定数。
- デジタルの種は、判断の刻みのずれ（種 ÷ 7 の余り。7通り）だけに効く。種0と7は、同じ走り。
- 要る舵角の式は、アナログもデジタルも同じ。車の違いは、車の値から引く（車の id で分けない）。
- 舵の上限は `sim.control.limit`。0なら（世界の始まりと、置き直した直後）、車の最大舵角。
- アナログの出力は、操作補正の遊びと全倒しの線を逆算する。応答カーブは直線の前提（道具の走らせ方）。
- アクセルを離す決め（2輪以上が道の外、舵が上限の近くで膨らんだ）と、止まりかけでブレーキを離す決めは、反応の遅れの前。デジタルでは、この離す決めも、判断の刻みのtickでだけ決め、間は押したまま（毎tick効かせると、計画の条件より甘くなる）。後退から前進へ戻る決めだけは、遅れの後（すぐ効く）。

## 約束（道具 drive。`tools/drive.py`）

- 事故を数える線（スピン、4輪の脱輪、動けない、逆向き）と、比の線1.27は、以後は変えない。届かなければ、運転役の式 → 操作補正の値 → 車の値の順に直す。コースは動かさない。
- 数えるのは道具の側（`Incidents`）。世界の要約には入れない。2輪以上が道の外（`edge`）は、数えて出すだけ。縁石は、道の内。
- 周は、`lap` と `void_lap` の両方で数え、1つ目が発進の周。平均に入れるのは、2つ目から後の `lap` だけ（`void_lap` の tick の `laps.last_ms` は、前の周の値）。
- 決めた周を数え終わらない組があれば2（`failed=laps`）。事故か比が外れたら1。
- 条件の組を、全部、そのままの値で回したときだけ、0か1。絞るか、値を替えた回は、測れても2（`reason=partial`）。
- 長い回（`--long`）の事故の上限は、いつも0。短い回だけ、`tools/budgets.json` の `drive_short_incidents_max`（上げるときは、理由をそこに書く）。

## 約束（筋書きの台本。`tools/scripted.py`）

- 台本は、コミットしない。組（recipe）から、毎回、世界を回して作る。読むのは `script_of(組) -> (値, InputScript)` の1つの口だけ。同じ組なら、覚えておいて同じ物を返す（ファイルの組だけは、毎回読む）。
- 組が、台本、開始の指定、tick数を持つ。同じ値を、ほかの所に書かない。世界の種は0（`WORLD_SEED`）。
- 指紋の運転役は、デジタル操作だけ（入力が0と±1だけなので、数学関数の差で台本が変わりにくい）。
- 壁の手順とMTの手順は、状態で切り替える（`WALL_PHASES`、`MANUAL_PHASES`）。tick数を固定した並びにしない。ボタンの「押した瞬間」は、`phase_frames()` が、台本と同じ導き方で足す。1,500 tickで終わらなければ `StepsNotFinished`（`ValueError` の1つ。道具の理由の語は `reason_of()`）。
- 作った台本を読み直して回すと、作ったときと同じ要約になる（`tests/test_scripted.py`）。
- アプリへ渡すファイルは、道具が、置き場を作り直した後に書く（`out/run/script.json`、`out/web_smoke/drive_script.json`）。

## 値を読む口

- 運転役の設定：`DriverConfig`（操作、grip、種。ほかの3つは既定）。理想ライン：`driver.ideal_of(sim)`。目標速度と1周の時間：`driver.profile_of(sim, line, grip)`（理想のラップは、grip 1.0）
- 道の内とみなす路面：`driver.ON_ROAD`。条件の組：`drive.standard_cases(長いか)`。1回ぶんを走らせる：`drive.run_case(Case(…))`
- 操作補正の固定の値を、その回だけ替える：`--set 鍵=値`（読み込み検査を通す）

## Xを足したらYも

- 運転役の式か定数を変えたら、`python3 tools/drive.py --long` と、デジタルの4車種を、ずれ7通り（`--input digital --seed 0`〜`6 --laps 6`）で回す。種3つだけでは、差が偶然に埋もれる。指紋の台本も変わるので、下限と写しも見る。
- 事故の種類を足したら、`INCIDENTS`、`Incidents`、`tests/test_drive_tool.py`、壊す件（`test_drive_tool_`、`drive_`）に足す。

## テストと道具

- テスト `tests/test_driver.py`：同じ設定なら同じ入力、世界を書き換えない、遅れ、出す値、離す場面、後退。`tests/test_drive_tool.py`：数え方と周の数え（作り物の世界で）、合否、引数。
- 道具 `python3 tools/drive.py`：短い回（全体の検証の手順 `drive`。約6秒）。`--long`：段1の通過条件の1つ目と2つ目（約35秒。機械が混んでいると約1分）。長い回は、走りか周回か、コースのファイル（`data/tracks/`）に触れた区切りの最後と、段の仕上げで回す。
- テスト `tests/test_scripted.py`：区間のまとめ方、読み直して同じ要約、壁とMTの手順の順と、終わらない場合。
- 壊す件は `drive_`、`control_drive`、`test_drive_tool_`、`test_driver_`、`test_scripted_`。

## 落とし穴

- 手順 `run-drive`（筋書き `drive_900` を、アプリに通す回）と、web-smoke の筋書き `drive` は、名が似た別のもの。
- キー操作で前輪駆動の車を走らせると、出口で、舵が上限に張り付いたまま、外へ膨らむ（`FRONT_DRIVE_GAIN` は、そのための分）。人が同じように走れば、2輪が路肩に出る。
- `--jobs` は、fork で子プロセスを作る前提（Python 3.13 の、Linux の既定）。
