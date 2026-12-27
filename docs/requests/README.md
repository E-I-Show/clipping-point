# 頼みの文

> 要約：サブエージェントに頼むときの文のひな形と、区切りごとの頼みの文の置き場。区切りの実装を頼んだ文は、`stageN-kM.md` の名で残す。型は `.claude/agents/` の実装役、レビュー役、読み手の3つ。

## 決まり

- 頼みの文には、範囲、設計の節、先に読む規則ファイル、やること、回す検証、範囲の外は直さずに報告すること、を書く。
- 規則ファイルは、差分を見るだけでは読み込まれない。先に読むものとして、名を挙げる。
- 細目は、主のエージェントが決めて書く。実装の途中で合わなければ、実装役が報告に書く。
- 報告は鵜呑みにしない。主が道具を回し直し、採る前に1〜2件を自分で確かめる。
- コミットとpushは、主のエージェントだけが行う。

## 実装役へ（型：implementer）

```
【範囲】段N 区切りM：<名>
【設計】docs/design/<文書> の <節>。docs/plan.md の <段> の区切りMの行
【先に読む規則ファイル】.claude/rules/<分野>.md
【元にする試作】spikes/<領域>/（あれば）
【やること】
- <項目。主が決めた細目を含む>
【回す検証】python3 tools/verify.py --all。触れた壊す件だけ python3 tools/selftest_break.py --only <名の頭>（全件は、主が --part で回す）
【範囲の外】直さずに報告する：<後の区切りで作るもの、docs/ の文書、spikes/ の中>
【コミット】しない。gitは status と diff だけ。
```

報告の形は、型に書いてある（変えたファイル、設計からのずれ、回した検証、確かめられなかったこと、決めた細目）。足して聞きたいことがあれば、6番目として書く。

## レビュー役へ（型：reviewer）

区切りのレビューは、1体ずつ頼まずに、ワークフロー（`tools/claude/step_review.js`）で回す。渡すものと読み方は `tools/claude/README.md` にある。

## 読み手へ（型：reader）

```
【領域】<名>
【読む所】<パスの範囲>
【返すもの】入口／値を読む口／テストと道具／関わる定義データと読み込み検査／関わる画面／関わる規則ファイル。読めなかった所があれば書く。
```

## 実装の前に、頼みの文をレビューする

入力フレームや描画命令のように、後の区切りの土台になる形を決める区切りでは、実装役に渡す前に、頼みの文そのものを、型を付けたレビュー（`tools/claude/step_review.js`、1観点、2体）で確かめる。見るのは、設計、計画、正本、いまのコードとの食い違いと、仕組みの穴。結果は `docs/reviews/stageN-kM-request.txt` に置き、通った指摘を頼みの文に反映してから渡す。

## 置いてある頼みの文

| 文書 | 区切り | 状態 |
| --- | --- | --- |
| [stage2-k3.md](stage2-k3.md) | 段2 区切り3：リプレイ画面 | 書いた（2回に分ける。1回目は、遊べる形の全部。2回目は、道具と筋書き）。頼みの文のレビュー（結果は [stage2-k3-request.txt](../reviews/stage2-k3-request.txt)。通った9件）を反映した |
| [stage2-k2.md](stage2-k2.md) | 段2 区切り2：再生の部品 | 実装済み（1回）。頼みの文のレビュー（結果は [stage2-k2-request.txt](../reviews/stage2-k2-request.txt)。通った3件）を反映してから渡した。区切りのレビュー（結果は [stage2-k2.txt](../reviews/stage2-k2.txt)）の直しも済み。壁に当たった前後の線は、後で設計5.5を直した（この文は、頼んだ時のまま） |
| [stage2-k1.md](stage2-k1.md) | 段2 区切り1：記録 | 実装済み（2回に分けた。2回目は、ふるまいの写しだけ）。頼みの文のレビュー（結果は [stage2-k1-request.txt](../reviews/stage2-k1-request.txt)。通った5件）を反映した。1回目は済み、区切りのレビュー（結果は [stage2-k1.txt](../reviews/stage2-k1.txt)）の直しも済み |
| [stage2-k0.md](stage2-k0.md) | 段2 準備 | 実装済み。主が、読み込みの時間の内訳を測り、`road_at` の飛び方を試してから頼んだ。区切りのレビューの結果は [stage2-k0.txt](../reviews/stage2-k0.txt) |
| [stage1-k0.md](stage1-k0.md) | 段1 準備 | 実装済み。区切りのレビューの結果は [stage1-k0.txt](../reviews/stage1-k0.txt) |
| [stage1-k6.md](stage1-k6.md) | 段1 区切り6：走行画面 | 書いた（2回に分ける）。頼みの文のレビュー（結果は [stage1-k6-request.txt](../reviews/stage1-k6-request.txt)）を反映した。2回とも済み、区切りのレビュー（結果は [stage1-k6.txt](../reviews/stage1-k6.txt)）の直しも済み。区切り6を閉じた |
| [stage1-k7.md](stage1-k7.md) | 段1 区切り7：仮の画面とタイムアタック、MT | 書いた（3回に分ける）。頼みの文のレビュー（結果は [stage1-k7-request.txt](../reviews/stage1-k7-request.txt)）を反映した。3回とも済み、区切りのレビュー（結果は [stage1-k7.txt](../reviews/stage1-k7.txt)）の直しも済み。区切り7を閉じた |
| [stage1-k11.md](stage1-k11.md) | 段1 区切り11：操作設定 | 書いた（2回に分ける）。主が、画面の見本（[stage1-k11-options.png](stage1-k11-options.png)）を描いた。頼みの文のレビュー（結果は [stage1-k11-request.txt](../reviews/stage1-k11-request.txt)）を反映した。区切り10とスワイプの舵の後のコードと、もう1度照らして直した（2026-12-24 06:28）。2回とも済み、区切りのレビュー（結果は [stage1-k11.txt](../reviews/stage1-k11.txt)）の直しも済み。区切り11を閉じた |
| [stage1-k10.md](stage1-k10.md) | 段1 区切り10：セッティングの対応 | 書いた（1回で頼む）。主が、段階の値と合格の線を、いまの車で測って決めた。頼みの文のレビュー（結果は [stage1-k10-request.txt](../reviews/stage1-k10-request.txt)）を反映し、区切り9の後のコードと照らした（細目12〜16を足した）。実装済み。区切りのレビュー（結果は [stage1-k10.txt](../reviews/stage1-k10.txt)）の直しも済み。区切り10を閉じた。この文の中のシロガネの f の段階1（0.75）は、頼んだ時のまま。実装で0.76にした（正しいのは、設計8.6と `cars.json`） |
| [stage1-k9.md](stage1-k9.md) | 段1 区切り9：走行音 | 書いた（1回で頼む）。主が、スキールの鳴り始めの線を、いまの走りで測り、タブが隠れたときの止め方を、出音を録って決めた。頼みの文のレビュー（結果は [stage1-k9-request.txt](../reviews/stage1-k9-request.txt)）を反映し、区切り8の後のコードと照らした（細目25〜30を足した）。実装済み。区切りのレビュー（結果は [stage1-k9.txt](../reviews/stage1-k9.txt)）の直しも済み。区切り9を閉じた |
| [stage1-k8.md](stage1-k8.md) | 段1 区切り8：HUD | 書いた（1回で頼む）。主が、路面の印を9案、続き絵で比べて決め、HUDの見本（[stage1-k8-hud.png](stage1-k8-hud.png)）を描いた。頼みの文のレビュー（結果は [stage1-k8-request.txt](../reviews/stage1-k8-request.txt)）を反映した。実装済み。区切りのレビュー（結果は [stage1-k8.txt](../reviews/stage1-k8.txt)）の直しも済み。区切り8を閉じた |
| [stage1-k5.md](stage1-k5.md) | 段1 区切り5：コースの描画 | 書いた（2回に分ける）。頼みの文のレビュー（結果は [stage1-k5-request.txt](../reviews/stage1-k5-request.txt)）を反映した。2回とも済み、区切りのレビュー（結果は [stage1-k5.txt](../reviews/stage1-k5.txt)）の直しも済み。区切り5を閉じた |
| [stage1-k4.md](stage1-k4.md) | 段1 区切り4：運転役と drive | 書いた（3回に分ける）。主が、運転役を小さく試作した結果を入れてある。頼みの文のレビュー（結果は [stage1-k4-request.txt](../reviews/stage1-k4-request.txt)）を反映した。実装済み（4回。4回目は、高速の制動の直しと、レビューの直し）。区切りのレビューの結果は [stage1-k4.txt](../reviews/stage1-k4.txt) |
| [stage1-k3.md](stage1-k3.md) | 段1 区切り3：操作補正とアシスト | 書いた（前半と後半の2回に分ける）。頼みの文のレビュー（結果は [stage1-k3-request.txt](../reviews/stage1-k3-request.txt)）を反映した。実装済み（前半と後半の2回）。区切りのレビューの結果は [stage1-k3.txt](../reviews/stage1-k3.txt) |
| [stage1-k2.md](stage1-k2.md) | 段1 区切り2：車両モデル | 書いた。区切り1の後のコードと照らして見直し、頼みの文のレビュー（結果は [stage1-k2-request.txt](../reviews/stage1-k2-request.txt)）を反映した。実装済み。区切りのレビューの結果は [stage1-k2.txt](../reviews/stage1-k2.txt) |
| [stage1-k1.md](stage1-k1.md) | 段1 区切り1：コースデータと照会 | 実装済み（前半と後半の2回）。区切りのレビューの結果は [stage1-k1.txt](../reviews/stage1-k1.txt)。頼みの文のレビューの結果は [stage1-k1-request.txt](../reviews/stage1-k1-request.txt) |
| [stage0-k3.md](stage0-k3.md) | 段0 区切り3：環境とブラウザ版の煙テスト | 実装済み |
| [stage0-k7.md](stage0-k7.md) | 段0 区切り7：保存と決定性の土台 | 実装済み（末尾に、区切りのレビューの直しの10項目） |
| [stage0-k8.md](stage0-k8.md) | 段0 区切り8：データの検査 | 実装済み（末尾に、区切りのレビューの直しの8項目） |
| [stage0-k9.md](stage0-k9.md) | 段0 区切り9：縦切りのロジック | 実装済み（前半と後半の2回に分けて頼んだ。末尾に、前半の回の結果） |
| [stage0-k10.md](stage0-k10.md) | 段0 区切り10：縦切りの描画と計測 | 実装済み（前半と後半の2回に分けて頼んだ。末尾に、前半の回の結果。区切りのレビューの直しは、主が行った。中身は、作業記録の区切り10の節） |
| [stage0-k6.md](stage0-k6.md) | 段0 区切り6：画面の検査と巡回 | 実装済み。頼みの文のレビューの結果は [stage0-k6-request.txt](../reviews/stage0-k6-request.txt)、区切りのレビューの結果は [stage0-k6.txt](../reviews/stage0-k6.txt)。はみ出しの種類は、レビューの後で6つになった（この文の中は、頼んだ時の5つのまま） |
| [stage0-k5.md](stage0-k5.md) | 段0 区切り5：入力の土台 | 実装済み。頼みの文のレビューの結果は [stage0-k5-request.txt](../reviews/stage0-k5-request.txt)、区切りのレビューの結果は [stage0-k5.txt](../reviews/stage0-k5.txt)。偽のコントローラーの予定の「段」は、実装の後で「予定の区間」に呼び替えた（この文の中は、頼んだ時のまま） |
