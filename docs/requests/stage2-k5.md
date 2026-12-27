# 実装役への頼み：段2 区切り5「ファイル形式」

> 要約：区切り1で録ったリプレイ（`Replay`）を、`.cpr` というファイルのバイト列にして、読み戻す部品を作る。壊れたファイルと、細工したファイルを、1つの例外にまとめて弾く。
> 画面、棚、書き出し、読み込みの操作は作らない（区切り6〜8）。この部品は、バイト列を受けて、値を返すだけ。
> 状態：下書き（2026-12-27）。区切り4の後のコードと照らし、点検してから渡す。

あなたは実装役です。リポジトリは `/home/user/clipping-point`、ブランチは `dev`。日本語で作業し、日本語で報告してください。自分で実装し、サブエージェントは呼びません。

【範囲】段2 区切り5「ファイル形式（`.cpr`）」
【設計】`docs/design/stage2.md` の8章（全部）。2章、4章、9.2、9.4 は、前提として読む
【先に読む規則ファイル】`.claude/rules/replay.md`、`fingerprint.md`、`data.md`、`save.md`、`verify.md`、`tools.md`
【元にする試作】`spikes/replay/replay.py`（列の並べ替えと差分。写さず、参考にする。試作の穴は `docs/reviews/stage2-maps.txt` の format-m2〜m7）
【コミット】しない。gitは `status` と `diff` だけ

## 先に読むコード

`cp_core/replay.py` の全文、`cp_core/datadefs.py` の規則の部品と `_walk()`、`_walk_fields()`、`_parse_json()`、`cp_core/setup.py`、`cp_core/options.py`、`cp_core/car_shape.py` の `PAINTS`、`cp_core/playback.py`、`cp_core/storage.py` の封筒、`tools/replay_snapshot.py`、`tools/fingerprint.py` の `--update`、`tests/test_replay.py`、`tools/driver.py`、`tools/claude/make_test_loop.py`（作る補助の形）。

## やること

### 1. 読み書きの部品（新しい `cp_core/replay_file.py`。純Python）

```
class ReplayError(ValueError)      # kind（下の KINDS_OF_ERROR のどれか）と、英語の1行 detail を持つ
class Header(NamedTuple)           # ヘッダの値（下の表）。棚の一覧は、これだけで作る
class Saved(NamedTuple)            # header: Header、replay: Replay

def dump(replay, name: str, saved_at: str, source_crc: int = 0) -> bytes
def peek(blob: bytes) -> Header              # 一覧のための読み。圧縮は、開かない
def load(blob: bytes, data) -> Saved         # 全部の検査を通したもの。data は、読み込んだ定義（GameData）
def check_known(header: Header, data) -> None  # 手元のコース、レイアウト、車、版で、再生できるか。できなければ ReplayError("unknown")
def track_is_older(header: Header, data) -> bool  # 手元より古い、コースのデータの版か（画面が、1行を出すため）
def rename(blob: bytes, name: str) -> bytes  # ヘッダの name だけを替える。本体のバイト列は、そのまま
def first_name(replay, data) -> str          # 始めの名前
```

- 例外は `ReplayError` だけ。ほかの例外を、外へ出さない（`dump()` と `rename()` に、使えない名前や日時を渡した誤りも、これ。kind は `bad_header`）。
- ゲームの版は、新しい `cp_core/version.py` の `GAME_VERSION = "0.2"`（文字列。ヘッダへ書くだけで、読めるかの判定には使わない。上げるのは、人へHTMLを渡すとき）。
- 値を書き換えない。大域の状態を持たない。

### 2. バイトの並び（設計8.1）

- 先頭20バイトは `<8sHHII`。数は、全部、下位のバイトが先。塊は `名前4バイト ＋ 長さ u32 ＋ 中身`。並びは `SMPL`、`EVNT` の順に、1つずつ。
- 形の全部を、整数と文字列だけの1つの表 `FILE_LAYOUT` に持ち、書く側も読む側も、そこから引く：先頭の形、塊の名と順、圧縮の番号と段（6）、列の作り方（欄ごとの、差分の階数とジグザグの有無。`replay.LAYOUT` の全部の欄が、1つずつある）、ヘッダの鍵ごとの規則。欄の大きさは、`replay.LAYOUT` から引く（ここに書かない）。
- 列は、欄の順の外側、車の順の内側。差分は、欄の大きさ（1バイトか2バイト）で折り返す。始まりは、0からの差。2バイトの欄は、下位のバイトの列の後に、上位のバイトの列。
- 圧縮したバイト列が、デスクトップ版とブラウザ版で一致することには、頼らない。

### 3. ヘッダ

ASCIIのJSON、空白なし、鍵は表の順。値は、整数、文字列、真偽と、その並びと入れ子だけ（小数と null は、書かないし、読まない）。**無い値は、鍵を書かない**（`null` や 0 で代わりにしない）。

| 鍵 | 中身 | 規則 |
| --- | --- | --- |
| `name` | リプレイの名前 | A〜Z、0〜9、空白、`-`、`.` の1〜16文字。空白だけは不可 |
| `saved_at` | その土地の日時 `YYYY-MM-DDTHH:MM:SS` | 19文字の形と、月、日、時、分、秒の範囲（月ごとの日数は見ない）。渡すのは、呼ぶ側 |
| `game` | ゲームの版 | 印字できるASCIIの1〜16文字 |
| `mode` | `time_attack` | いまはこの1つ。形が合って知らない名なら `unknown` |
| `track`、`layout`、`track_version` | コースのid、レイアウト、データの版 | id、id、整数（1以上。省ける） |
| `rate`、`count` | 録った間隔、回分の数 | 3だけ、`COUNT_MIN`〜`COUNT_MAX` |
| `origin_mm`、`step_um` | 位置の原点と刻み | 整数2つずつ。原点は ±10,000,000、刻みは 1〜100,000（実物は、アカネ・ショートで 10,238 と 4,912） |
| `cars` | 車ごとの、`id`、`version`（省ける）、`paint`、`setup`（6つ）、`transmission`、`assist` | 1〜6台。セッティングは、項目ごとの段階の数の内 |
| `laps` | このファイルの中で終えた周の、`[番号, ミリ秒, 有効か]` | 出来事から作れる値と同じ（違えば `bad_header`） |
| `best_ms` | `laps` の、有効な周のいちばん速いもの（無ければ、鍵を書かない） | 同じく |
| `head` | 頭の状態：`laps`、`best_ms`（省ける）、`history`、`lap_start`（省ける。`[tick, sub]`）、`lap_valid` | `history` は `HISTORY_MAX` まで。`lap_start` の tick は0以下 |
| `content_crc` | 中身の要約値（`Replay.content_crc`） | u32 |
| `source_crc` | 切り出した元の要約値。ゴーストだけ。ほかは0 | u32 |

- `Header` は、この表の値を、使いやすい形（`None`、名の付いた組、`replay.CarInfo` など、いまある型）で持つ。
- 規則は、`datadefs.py` の部品で書く。照らす口を、そこに2つ公開する：`check_value(rule, value) -> list[(鍵の道, 文)]` と、`parse_json(text) -> (値, 問題の文の一覧)`（いまの `_parse_json()`。重なった鍵、NaN を問題にする）。定義データの検査の答えと文は、変えない。
- `_` で始まる鍵は、定義データでは注として見逃すが、ヘッダでは「知らない鍵」にする。
- 知らない鍵は、`bad_header`（同じ 0.x だけを読むので、見逃す必要が無い。1.0からの扱いは、公開の時に決める）。

### 4. 検査（設計8.3）

- 上限（この部品の定数。細工から守る線）：ファイル2 MB、ヘッダ16 KB、圧縮を開いた大きさ4 MB、車6台、出来事4,096件、塊16個、JSONの深さ8。
- 順：大きさ（`too_big`）→ 識別子（`not_replay`）→ 長さ（足りなければ `truncated`、余れば `damaged`）→ 版 → 末尾のCRC（`damaged`）→ 塊の名と長さと数（`damaged`）→ ヘッダ（`bad_header`）→ 手元のコースと車（`unknown`。`peek()` は、ここの手前まで）→ 圧縮を開く（`damaged`）→ `content_crc`（`damaged`）→ 出来事と `laps`（`bad_header`）。
- 識別子より短いファイル：頭が識別子の途中までと同じなら `truncated`、違えば `not_replay`。空なら `not_replay`。
- 版：メジャーかマイナーが、いまより新しければ `newer`。古ければ `trial`。版が違えば、その先（ヘッダの中など）は、見ない。
- ヘッダの長さと、開いた深さは、JSONとして読む前に見る（深さは、`[` と `{` を、文字列の中かを見ずに数えてよい。名前に使えない字なので、正しいヘッダは落ちない）。
- 圧縮：`zlib.decompressobj()` で、`SMPL` は、`count` と車の数から決まる長さ＋1バイトで打ち切る。`EVNT` は、上限の件数の長さ＋1バイト。終わりの印が無い、後ろに余りがある、長さが違う、どれも `damaged`。展開の前に、期待する長さが、上限の内かを見る。
- 出来事：種類が表にある、車の番号が台数の内、`sub` が範囲の内、時刻の順に並ぶ、最後の回分の時刻まで、a と b が、使わない種類では0、周の番号が続いている（`start` は、数えた周＋1。`lap` と `void_lap` も、数えた周＋1。頭の状態に `advance()` を順に当てて見る）。ライン待ちの間に、周が終わらない。
- 回分の中身は、範囲の外が無い（14バイトのどの値も、読める）。`pedal` の上の3ビットは、0でなければ `damaged`。
- コースの版：手元より新しければ `unknown`。古ければ、読めて、`track_is_older()` が真。手元かファイルに版が無ければ、比べない。車の版は、見ない（状態を録っているので、走りの値を使わない）。

### 5. 始めの名前

- `<車名の頭6字> <ラップ>`。ラップは、`best_ms`（このファイルの中の、いちばん速い有効な周）を、`1.07.370` の形（分、秒2桁、ミリ秒3桁）で。無ければ `<車名の頭6字> NO LAP`。
- 車名に、名前に使えない字があれば、その字を抜く。抜いて空なら `CAR`。どの車、どのラップでも、16文字に収まる（10分台まで）。

### 6. 写しと、版の上げ忘れの見張り（`tools/replay_snapshot.py`、`cp_core/replay.py`）

- 写しに `file`（`FILE_LAYOUT` そのまま）を足す。形の比べと、上げ忘れの見張り（`forgotten()`）を、`layout` と `file` の両方に掛ける。
- `FORMAT` を `(0, 2)` にする（写しの項目が増えるため。0.1 のファイルは、まだ1つも無い）。
- 写し `tests/snapshots/replay.json` は、書き換えない。取り直すのは、主が、別のコミットで行う。だから、終わったときに `fingerprint` と、それを見る守りのテストが、「写しと違う」で落ちるのは、正しい。落ちた件の名を、報告に書く。

### 7. 見本ファイル（`tests/samples/replay/`、`tools/claude/make_replay_sample.py`、`.gitattributes`）

- 補助は、運転役に、アカネ・ショートを、決まった車、種、走らせ方で走らせ、2周と少しを録って、`<名>.cpr` と `<名>.json` を書く。同じ名があれば、書かずに2。名前と日時は、決まった値（人やセッションに関わる値を、入れない）。
- 期待のJSON：形式バージョン、回分の数、周（番号、ミリ秒、有効か）、出来事の数、`content_crc`、欄ごとの列の要約値、5か所の、物理の単位へ戻した値（位置、向き、舵、回転数、速さ、HUDの時刻。再生の部品で引いた値）。
- 値を作る式を、書く側と読む側で共有してよいのは、補助だけ。テストは、JSONの数字と比べる。
- `.gitattributes` を作り、`*.cpr binary` の1行。
- 1本置く。`.cpr` は、出荷物の検査（`tools/export.py`）では知らない種類のまま（出荷物に入れない）。

### 8. テスト（新しい `tests/test_replay_file.py`）

設計8.5の全部。とくに：

- 往復：筋書き3本、6台の作り物（車ごとに違う値）、回分の数の下限と上限、出来事0件と上限、頭が削られたもの、版の無いコースと車。読み戻した `Replay` が、元と `==`。名前と日時を替えても、`content_crc` は同じ。
- 列の作り方は、式を別に書いて比べる（`replay_file.py` を呼ばない。端で折り返す値、0をまたぐ値を入れる）。
- 1バイト壊し（全部のバイト）と、途中切れ（全部の長さ）は、小さいファイル（1秒ぶん）で、全部弾く。
- CRCを付け直した細工の表：(名, 細工, 期待する kind)。kind の8つの全部に、1つ以上。設計8.5に並べた細工を全部含む。どれも1秒以内（時間は、上限を大きく外したときだけ落ちる線で見る）。
- 総当たり：小さいファイルの全部の位置を、1バイトずつ、値を3通り（反転、0、255）に変えて、CRCを付け直す。`ReplayError` のほかの例外が出ない。**受け入れたものは、`Playback` を作り、頭、真ん中、終わりの時点の値と音の値を引いても、例外が出ない。**
- 展開した列だけを細工したもの（圧縮し直して、`content_crc` も合わせる）で、位置がコースの外、無い組み合わせの旗でも、再生の部品が例外を出さない。出すなら、直さずに報告する（どちらで受けるかは、主が決める）。
- 名前変更：本体のバイト列が同じ、ほかの項目が同じ、`peek()` で新しい名前。使えない名前は `bad_header`。壊れたファイルは、名前を替えられない。
- 見本ファイル：置き場の全部の `.cpr` を読む。いまの形式バージョンなら、JSONと全部一致。古い 0.x なら `trial`。いまの形式バージョンのものが1本も無ければ、落ちる。
- 時間：足すテスト全部で、1つのプロセスで15秒以内。

### 9. 壊す件（`tools/selftest_break.py`）

少なくとも：CRCを見ない、`content_crc` を見ない、版の新旧が逆、深さを見ない、打ち切らずに開く、余りを見逃す、出来事の順を見ない、車の番号を見ない、差分の階数が1つの欄で違う（書く側と読む側の両方を同じに壊す。見本ファイルで落ちる）、上位と下位の列が逆（同じく）、`null` を書く、`_` の鍵を通す、名前変更が本体を作り直す、写しの見張りが `file` を見ない。

### 10. 規則、分野

- 新しい `.claude/rules/replay-file.md`（8,000バイトまで。当て先：`cp_core/replay_file.py`、`cp_core/version.py`、`tests/test_replay_file.py`、`tests/samples/replay/**`、`tools/claude/make_replay_sample.py`）。根の `CLAUDE.md` の「規則ファイルの目次」に、その1行を足す（ほかの行は触らない）。
- `replay.md` の「`.cpr`、見本ファイルは、後の区切りで足す」を直す。`fingerprint.md`、`data.md`、`tools.md` のうち、触れた所。
- `tools/verify.py` の分野の表に、足したファイルを入れる。

## 回す検証

- 途中：`python3 tools/check.py`、`python3 tools/test.py -k "…"`、触れた件だけ `python3 tools/selftest_break.py --only <名の頭>`、`--plant-only`。
- 最後：`python3 tools/verify.py --all` を1回（写しの違いで落ちる手順のほかが、全部通ること）。壊す検査の全件は回さない（主が回す）。
- 長いコマンドは、`run_in_background` を使わず、時間切れの上限を延ばして待つ。

## 範囲の外（直さずに報告する）

- 棚、保存先、画面、画面に出す文、書き出しと読み込みの操作、ブラウザの受け口。
- リプレイの回分の形（`LAYOUT`）、録る係、再生の部品のふるまい。
- `docs/`、`spikes/`、根の `CLAUDE.md`（目次の1行のほか）、`tests/snapshots/`。

## 報告に足して書くこと（6番目）

- ファイルの大きさと、`dump()`、`peek()`、`load()` の時間（デスクトップ版。1台の2周、5周と6周目、上限の12,000回分、6台の作り物）。
- 総当たりの件数と、受け入れた件数。受け入れたもののうち、中身が変わっていた件数。
- 写しの違いで落ちた手順とテストの名。
- 細目のうち、変えたものと理由。
