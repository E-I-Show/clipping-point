"""データの版の見張り。車とコースの、走りに効く値の要約値と、データの版（data_version）を、写しと照らす。

写しは tests/snapshots/data_versions.json。照らすのは tools/check.py の versions の節、書くのは tools/fingerprint.py の --update だけ。
何のためか：値を変えて、版を上げ忘れると、前の版で残したタイムの記録とリプレイが、違う走りのものだと分からなくなる（段2と段3で、データの版を見る）。
この写しは、ふるまいの写しではない（世界のふるまいの変化は、指紋の写しが見る）。だから、定義データの変更と、同じコミットに入れてよい。
車とコースのデータの版は、録ったリプレイの写し（tests/snapshots/replay.json。ふるまいの写し）にも入る。筋書きが使う車かコースの版を上げたら、そちらも変わる。
要約から除く鍵を並べる形にする（EXCLUDED）。入れる鍵を並べると、後から足した鍵が、黙って外れる。
  車      id、表示名、データの版と、pace（理想のラップの目安だけに効く）、shape（見た目）
  コース  id、表示名、データの版と、corners（コーナーの名と区間）、mesh、scenery（見た目）
  注の鍵（_ で始まる）は、読み込みで落ちる。スタートライン（line）と、表の刻み（table）は、走りに効くので、要約に入る
操作補正の値（assists.json）は、見張らない。データの版を持たず、人が操作設定で変える値でもあるため（走りの記録に、版を添える形にできない）。
照らすのは、出荷するデータだけ（試験用データは、重ねない）。
違いの分け方（写しと、値か版が、1つでも違えば、問題）：
  値が違い、版が上がっていない   版を上げ忘れている。--update も、何も書かない
  版が違う（値は問わない）       版は、もう上げてある。写しを取り直す（取り直し忘れると、次に値を変えたとき、版が古い写しと違うので、通ってしまう）
  片方にしか無い id              車かコースを、足したか、消した。写しを取り直す
cp_core と cp_app は、関数の中でimportする（頭でimportすると、cp_core が無いときに、道具 check の、ほかの節まで回らなくなる）。
"""
import hashlib
import json
import sys
from pathlib import Path

from _common import APP

SNAPSHOT = "tests/snapshots/data_versions.json"
VERSION_KEY = "data_version"  # 定義データの、データの版の鍵
# 表ごとの、要約から除く鍵。
EXCLUDED = {
    "cars": ("id", "name", VERSION_KEY, "pace", "shape"),
    "tracks": ("id", "name", VERSION_KEY, "corners", "mesh", "scenery"),
}
DIGEST_CHARS = 16  # 要約値の長さ（sha256 の16進の頭）
UPDATE_COMMAND = "python3 tools/fingerprint.py --update"
NOTE = (
    "データの版の写し。車とコースの、走りに効く値の要約値と、データの版（data_version）。tools/check.py の versions の節が照らす。"
    "要約から除く鍵は tools/data_versions.py の EXCLUDED。値を変えたら、その車かコースの data_version を1つ上げてから、"
    f"{UPDATE_COMMAND} で取り直す（ふるまいの写しではないので、定義データの変更と、同じコミットに入れてよい）。"
)


def digest_of(table: str, entry: dict) -> str:
    """項目1つの、走りに効く値の要約値。鍵の並びの順には、頼らない（値の並びの順は、見る）。"""
    kept = {key: value for key, value in entry.items() if key not in EXCLUDED[table]}
    text = json.dumps(kept, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:DIGEST_CHARS]


def versions_of(data) -> dict:
    """読み込んだ定義から、{表: {id: {"data_version": 版, "digest": 要約値}}}。"""
    versions = {}
    for table in EXCLUDED:
        entries = {ident: data.entry(table, ident) for ident in data.ids(table)}
        versions[table] = {ident: {VERSION_KEY: entry[VERSION_KEY], "digest": digest_of(table, entry)} for ident, entry in entries.items()}
    return versions


def current() -> dict:
    """いまの、出荷するデータの値。読めなければ ValueError（DataError も、この仲間）。"""
    if str(APP) not in sys.path:
        sys.path.append(str(APP))  # 後ろに足す（標準ライブラリの名前を隠さないように）
    from cp_app import data_files

    return versions_of(data_files.load({}, None))


def read_snapshot(root: Path):
    """写しを読む。返すのは versions_of() と同じ形。無いか、形が違えば None。"""
    try:
        data = json.loads((Path(root) / SNAPSHOT).read_text(encoding="utf-8"))
        tables = {table: data[table] for table in EXCLUDED}
        rows = [row for entries in tables.values() for row in entries.values()]
        sound = all(type(row[VERSION_KEY]) is int and type(row["digest"]) is str for row in rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return tables if sound else None


def compare(recorded: dict, now: dict) -> tuple:
    """写しと、いまの値の違い。返すのは (版を上げ忘れている文の一覧, 写しを取り直せばよい文の一覧)。どちらも空なら、同じ。"""
    forgotten, stale = [], []
    for table in EXCLUDED:
        for ident in sorted(set(recorded[table]) | set(now[table])):
            old, new, where = recorded[table].get(ident), now[table].get(ident), f"{table}.{ident}"
            if old is None or new is None:
                stale.append(f"{where}: {'写しに無い' if old is None else '写しにあるが、いまは無い'}。写しを取り直す（{UPDATE_COMMAND}）")
            elif old["digest"] != new["digest"] and new[VERSION_KEY] <= old[VERSION_KEY]:
                forgotten.append(
                    f"{where}: 走りに効く値が変わったのに、版を上げ忘れている（データの版が、いま {new[VERSION_KEY]}、写しは {old[VERSION_KEY]}）。"
                    f"{VERSION_KEY} を {old[VERSION_KEY] + 1} にしてから、写しを取り直す（{UPDATE_COMMAND}）"
                )
            elif old != new:
                stale.append(f"{where}: データの版が、写し（{old[VERSION_KEY]}）と違う（いま {new[VERSION_KEY]}）。写しを取り直す（{UPDATE_COMMAND}）")
    return forgotten, stale


def check_versions(root: Path, now=None) -> tuple:
    """道具 check の versions の節の中身。返すのは (照らした車とコースの数, 問題の一覧)。写しが無いか、定義データが読めなければ、0件（合格にしない）。"""
    recorded = read_snapshot(root)
    if recorded is None:
        return 0, [f"データの版の写し（{SNAPSHOT}）が無いか、読めない。黙って作らない。書く口は {UPDATE_COMMAND}"]
    try:
        now = current() if now is None else now
    except ValueError as exc:
        return 0, [f"定義データが読めないので、照らせない（問題は、data の節が並べる）：{type(exc).__name__}"]
    forgotten, stale = compare(recorded, now)
    return sum(len(set(recorded[table]) | set(now[table])) for table in EXCLUDED), forgotten + stale
