"""録ったリプレイの写し。指紋の筋書きのうち3本を録ったものと、回分の形の表（LAYOUT）と、形式バージョンを、写しと照らす所。道具 fingerprint が使う。

写しは tests/snapshots/replay.json。ふるまいの写しの1つ：照らすのも、書くのも tools/fingerprint.py（書くのは --update だけ。単独のコミットで、理由を添える）。
何のためか：録る係と量子化を変えても、世界は動かないので、指紋の写しでは見えない。形の表が変わったのに、形式バージョンを上げ忘れると、前の形で残したファイルを、
違う意味で読む（docs/design/stage2.md の8.2）。
録り方：世界と、録る係（cp_core/replay.py の Recorder）だけで回す（record()）。台本、開始の指定、種、tick数は、指紋の筋書きと同じ。画面の状態は通さない（つないだ録りが、
これと同じことは tests/test_flow.py が見る）。
写しの中身：
  format     形式バージョン（[メジャー, マイナー]）
  layout     回分の形の表（cp_core/replay.py の LAYOUT そのまま）
  scenarios  筋書きの名 → 回分の数、範囲、頭の状態、出来事の並び（1件が、6つの整数）、回分と出来事の要約値（content_crc）、車、コースの id と版とレイアウト
     回分のバイト列は、要約値だけを持つ（どの欄が違うかは、tests/test_replay.py の、欄ごとの照らしで見る）
車とコースの、データの版も入る。だから、版を上げたら、世界の要約が同じでも、この写しは変わる。
"""
import json
from pathlib import Path

import input_reference

from cp_core import camera, replay  # noqa: E402 - cp_core への道は、input_reference が足す

SNAPSHOT = "tests/snapshots/replay.json"
UPDATE_COMMAND = "python3 tools/fingerprint.py --update"
NOTE = (
    "録ったリプレイの写し。指紋の筋書きの3本を、世界と録る係だけで録ったもの（scenarios）と、回分の形の表（layout。cp_core/replay.py の LAYOUT）と、"
    "形式バージョン（format）。tools/fingerprint.py と守りのテストが照らす。形の表を変えたら、FORMAT のマイナーを1つ上げてから、"
    f"{UPDATE_COMMAND} で取り直す（単独のコミットで、理由を添える）。"
)
# 筋書き1本の値の、鍵と型。写しが、この形でなければ、読めない扱いにする。
ENTRY_KEYS = {"count": int, "grid": dict, "head": dict, "events": list, "content_crc": int, "cars": list, "track": dict}


# --- 録る ---
def record(sim, frame_of, ticks: int, seen=None):
    """世界と録る係だけを ticks 回して、録り終えた Replay を返す（1秒に満たなければ None）。sim は、作った直後の世界。

    frame_of(世界) は、次のtickの入力フレーム。カメラを回す角は、画面の状態（cp_core/flow.py）と同じ式で、毎tick進める。
    seen(世界) を渡せば、作った直後と、1 tick録るたびに呼ぶ（テストが、tickごとの値を控える）。
    """
    data = input_reference.load_data()
    chase = camera.spec_from_entry(data.entry("cameras", camera.CHASE))
    recorder, turn = replay.Recorder(sim, data), 0.0
    if seen is not None:
        seen(sim)
    for _ in range(ticks):
        sim.step(frame_of(sim))
        turn = camera.follow_slip(chase, turn, sim.car.vx, sim.car.vy)
        recorder.after_tick(sim, turn)
        if seen is not None:
            seen(sim)
    return recorder.finish()


# --- 写しに書く形 ---
def entry_of(made) -> dict:
    """録り終えたもの（Replay）から、写しの、筋書き1本の値。"""
    return {
        "count": made.count, "grid": made.grid._asdict(), "head": made.head._asdict(), "events": [list(event) for event in made.events],
        "content_crc": made.content_crc, "cars": [car._asdict() for car in made.cars],
        "track": {"id": made.track_id, "version": made.track_version, "layout": made.layout},
    }


def current(replays: dict) -> dict:
    """いまの値。replays は {筋書きの名: Replay}。写しと比べられる形（JSONを読んだものと同じ、辞書と並びだけ）にする。"""
    value = {"format": replay.FORMAT, "layout": replay.LAYOUT, "scenarios": {name: entry_of(made) for name, made in replays.items()}}
    return json.loads(json.dumps(value))


def _read(root: Path):
    """写しのファイルの中身。無いか、JSONとして読めなければ None。"""
    try:
        return json.loads((Path(root) / SNAPSHOT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_shape(root: Path):
    """写しの、形式バージョンと、形の表だけを読む。{"format", "layout"}。無いか、形が違えば None。

    筋書きの値とは別に読む：筋書きの値だけが壊れているときにも、版の上げ忘れを見つけるため（壊れた写しは、取り直すことになるので、そこで見逃しやすい）。
    """
    data = _read(root)
    form, layout = (data.get(key) for key in ("format", "layout")) if type(data) is dict else (None, None)
    sound = type(form) is list and len(form) == 2 and all(type(part) is int for part in form) and type(layout) is dict and bool(layout)
    return {"format": form, "layout": layout} if sound else None


def read_snapshot(root: Path):
    """写しを読む。返すのは current() と同じ形。無いか、形が違えば None。"""
    shape = read_shape(root)
    if shape is None:
        return None
    try:
        scenarios = _read(root)["scenarios"]
        sound = all(type(entry[key]) is kind for entry in scenarios.values() for key, kind in ENTRY_KEYS.items())
    except (KeyError, TypeError, AttributeError):
        return None
    return {**shape, "scenarios": scenarios} if sound else None


# --- 比べる ---
def differences(old, new, where: str) -> list:
    """2つの値（JSONの形）の違いの、文の一覧（同じなら空）。奥まで見る：辞書は鍵ごと、辞書か並びの並びは番号ごと（0から。名のある行は、名も）。

    数と文字の並び（出来事1件など）は、1つの値として、何から何へ、を出す。1 と true、無い鍵と None を、同じに見ない。
    """
    if type(old) is type(new) is dict:
        both = [(f"{where}.{key}", key in old, key in new, old.get(key), new.get(key)) for key in sorted(set(old) | set(new))]
    elif type(old) is type(new) is list and any(type(item) in (dict, list) for item in (*old, *new)):
        both = []
        for index in range(max(len(old), len(new))):
            row = new[index] if index < len(new) else old[index]
            name = f" {row['name']}" if type(row) is dict and "name" in row else ""
            both.append((f"{where}[{index}{name}]", index < len(old), index < len(new), *(rows[index] if index < len(rows) else None for rows in (old, new))))
    else:
        return [] if json.dumps(old) == json.dumps(new) else [f"{where}: {old!r} から {new!r} へ変わった"]
    lines = []
    for place, in_old, in_new, before, after in both:
        if in_old and in_new:
            lines += differences(before, after, place)
        else:
            lines.append(f"{place}: リプレイの写しにあるが、いまは無い（写しは {before!r}）" if in_old else f"{place}: リプレイの写しに無い（いま {after!r}）")
    return lines


def compare(recorded: dict, now: dict, skipped=()) -> list:
    """写しと、いまの値の違いの、文の一覧（同じなら空）。skipped は、回せなかったので、照らさない筋書きの名。"""
    lines = differences(recorded["format"], now["format"], "リプレイの形式バージョン") + differences(recorded["layout"], now["layout"], "リプレイの形")
    for name in sorted((set(recorded["scenarios"]) | set(now["scenarios"])) - set(skipped)):
        old, new = recorded["scenarios"].get(name), now["scenarios"].get(name)
        if old is None or new is None:
            lines.append(f"筋書き {name} のリプレイ: {'リプレイの写しに無い' if old is None else 'リプレイの写しにあるが、いまは無い'}")
        else:
            lines += differences(old, new, f"筋書き {name} のリプレイ")
    return lines


def forgotten(recorded, now: dict) -> list:
    """形の表が変わったのに、形式バージョンが、写しより上がっていなければ、文の一覧（1つ目が、上げ忘れの文。後ろが、変わった欄）。ほかは空。

    recorded は、写しの形（read_shape()。無ければ None。照らす相手が無いので、空）。
    """
    if recorded is None or now["format"] > recorded["format"]:
        return []
    changed = differences(recorded["layout"], now["layout"], "リプレイの形")
    if not changed:
        return []
    old, new = (".".join(map(str, value["format"])) for value in (recorded, now))
    return [
        f"リプレイの形（cp_core/replay.py の LAYOUT）が変わったのに、形式バージョンを上げ忘れている（いま {new}、写しは {old}）。FORMAT を上げてから、写しを取り直す（{UPDATE_COMMAND}）",
        *changed,
    ]
