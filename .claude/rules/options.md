---
paths:
  - "clipping_point/cp_core/profile.py"
  - "tests/test_profile.py"
---

# 保存する項目（設定と操作設定）、保存の係、操作設定の画面と差し替え

封筒、保存先、知らせの文は `.claude/rules/save.md`。段階の値と、値への引き直しは `controls.md`。画面の状態の共通の決まりは `flow.md`、画面の組み立ては `ui.md`。

## 約束

- 保存の鍵は2つ：`settings`（`Settings`）と `controls`（`ControlSettings`。段階の組2つと、割り当て）。形式バージョンは鍵ごと（`settings` は2）。
- 鍵ごとの違いは、組 `SavedKey`（鍵の名、形式バージョン、値の型、移行の表）で持ち、読み書きは、どの鍵も同じ関数（`load()`、`save()`）。
- 項目の規則（型、範囲、選べる値）は、型の宣言の `_item(規則)` に1つだけ書く。検査、本体への直し方、一覧（`schema()`）は、そこから作る。
- 設定の既定値は、型の中。操作設定の既定は、型の中に持たず、読み込みが引数で受ける（元は `presets` と TRIGGER。`cp_core/flow.py` の `default_controls()`）。壊れた値を書き直す値も、それ。`presets` を変えても、保存した人の値は変わらない。
- 読み込みは `load_all(保存の口, 既定の操作設定)` → `Saved(settings, controls, notice, writable)`。`StorageError` を外へ出さない。場合ごとの扱いは、`profile.py` の頭の表。片方の鍵が壊れていても、もう片方は、ふつうに読む。知らせは1行で、設定が先。
- 壊れた値（知らない項目、足りない項目、型や範囲の外も）は、バイト列のまま `<鍵>.bad` へ退避してから、既定で書き直す。半分だけ読まない。bool と整数は `type(...) is` で見分ける。
- 書くのは、保存の係 `Keeper` の `keep(設定, 操作設定)` だけ。最後に読めたか書けた値と違う鍵だけを、1回ずつ書く。書けなかった鍵は、次に呼ばれた時に、また書く。`writable` に無い鍵には書かず、値が替わっていれば、残らないことだけを知らせる（起動時の文だけでは、分からない形がある）。
- いつ書くかは、`Flow` が決める：選択の画面で決定したとき（変速、アシスト）と、操作設定を閉じたとき（音量2つ、DRIFT CAM、操作設定）。いまの視点は、どちらにも入れる。起動時と走行中には書かない。決定していない変速とアシストを混ぜない。書けなかった文は、いまの知らせに替わる。書けても、前の文は消さない。
- 保存の往復（`selfcheck`）は、検証の口のときだけ、名前空間 `selfcheck` で、2つの鍵とも回す。`main` に触れない。
- 走っている世界の操作設定は `Sim.set_options(走らせ方)` で差し替える。替えてよいのは `SWAPPABLE_OPTIONS` だけで、ほかが違えば `ValueError`。値を引き直し、アシストの5つの欄（`ControlState.restart_assist()`）だけを始まりに戻す。舵角も、踏んでいる量も、保つ。

## 操作設定の画面（`Flow` の `options`）

- 開くのは、タイトルとポーズ。閉じると、開いた画面へ戻る。積み重ねに下の画面を残し、`view()` は `options` だけを返す。3Dの絵は、並びに `race` があるときだけ描く（ポーズから開いても、黒い背景）。
- 行は `views.option_rows(扱い)`。調整項目は、その扱いで値が変わるものだけ（`controls.ANALOG_ITEMS`、`DIGITAL_ITEMS`）。決定は BACK と PRESET だけ。左右は端で止まり、押しっぱなしで繰り返さない。
- 始めに見せる扱いは、直近の走行の、舵の扱い。世界を進めた更新のたびに控える（ペダルは見ない）。開いた時に `Sim.control` を読まない（やり直した直後は、アナログ）。
- 段階と割り当ては、閉じたときに効く。比べる相手は、開いた時の操作設定（世界の値と比べると、開始の指定で渡した値を、開いて閉じただけで上書きする）。違えば、世界を1回差し替え、いまの走行の開始の指定（AGAIN と RESTART）にも入れる。
- PRESET が戻すのは、見せている扱いの8項目だけ。
- DRIFT CAM は、替えた更新から。`Flow` が、tickごとに角を動かし（`camera.follow_slip()`。OFF でも）、アプリが `Flow.view_turn` を渡す。
- 音量は、替えた更新から。アプリが、更新のたびに `AudioPlayer.set_volume(Flow.sfx_volume)` を呼び、替わった更新だけ、変速の音を1つ試しに鳴らす（`sample()`。音の要求は通さない。`audio.md`）。

## 値を読む口

- 鍵、保存しない項目、往復の見本：`profile.py` の `SETTINGS`、`CONTROLS`（全部は `SAVED_KEYS`）、`NOT_SAVED`、`SELFCHECK_SAMPLES`
- 一覧の写し：`tests/snapshots/profile_schema.json`（照らすのは、道具 fingerprint と守りのテスト）
- 筋書きの終わりに、ふつうの保存、世界、音量にあるはずの値：`tools/flow_scenarios.py` の `saved`、`end_options`、`samples`、`sfx_volume`
- 鳴らす側が使っている音量：結果の `sfx_volume`

## Xを足したらYも

- 項目を足す、消す、型、範囲、選べる値（`controls.ITEMS` の並びも）を変えたら、その鍵の形式バージョンを上げ、往復の見本も直す。据え置くと、前のHTMLが新しいHTMLの値を退避する。`NOT_SAVED` に理由つきで入れるだけで済むのは、まだ1度も保存していない、新しい項目だけ（保存していた項目を移すときも、上げる）。一覧の写しの取り直しは `python3 tools/fingerprint.py --update`（単独のコミットで、理由を添える。上げ忘れた鍵は `same_format_version=` に出る。断らないのは、HTMLを渡す前の鍵なら、上げなくてよいため）。
- 既定値だけの変更は、形式バージョンを上げない。往復の見本が、既定値と違うことを見る。
- 公開（段4の終わり）までは、移行を書かずに、古い値を退避でよい。公開の後は、上げるたびに `SavedKey` の `migrations` に関数を足し、残し続ける。
- 鍵を足したら、`SAVED_KEYS`、`Saved`、`load_all()`、`Keeper`、`SELFCHECK_SAMPLES`。
- `ControlState` に欄を足したら、差し替えで保つか戻すかを、`tests/test_sim.py` の `SWAP_KEEPS` か `SWAP_RESTARTS` に入れる。

## テストと道具

- テスト：`test_profile.py`、`test_flow.py`（保存の係を呼ぶ時、`test_flow_options_`）、`test_sim.py` の `set_options`、`test_screens.py`、`test_audio.py`、`test_data_files.py`（アプリの配線）。
- 道具 run：往復の値（確かめ `save_file`）と、ふつうの保存（`save_main`。残るのは、画面を進める筋書きだけ。`--pack` の回は、`main` が0件であることも）を、自分で読んで照らす。`flow_menu` が、替えた値を、世界、保存、音量へ通す。
- web-smoke の `options`：キーで替えて閉じ、同じ文脈で読み直し、2度目の世界と音量が、替えた値であること（保存の中身だけでは、合格にしない）。2度目に、開始の指定を渡さない（保存した値を使わなくなる）。`r_stick` は `input.md`。
- 壊す件：`test_load_`、`test_keeper_`、`test_flow_keeps_`、`test_flow_options_`、`test_settings_`、`test_sim_set_options_`、`run_settings_`、`run_flow_drive_decision_`、`run_flow_menu_options_`、`web_options_`、`web_stick_`。

## 落とし穴

- `options` だけを替えて、値を引き直さない誤りは、結果の `start` では見えない。`Sim.control_params` を見る。
