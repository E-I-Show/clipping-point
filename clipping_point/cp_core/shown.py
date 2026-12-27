"""映すもの（純Python）。3Dの絵が読む値の全部を、世界か、リプレイのその時点の値から、1つにまとめる。決まりは docs/design/stage2.md の6.3。

Shown は、描く口（cp_app/render.py の Scene.draw()）と判定（Scene.judge()）へ渡す値の全部：車の id、車の姿勢、車の見た目、カメラの名、カメラの位置と向き。
作る所は Showing.shown() の1つ。走行の絵も、再生の絵も、ここを通す（別に作ると、片方だけ、渡し忘れが起きる。渡し忘れは、道具では見えない）。
どの値を渡すか（走行なら世界と、いまの視点、回す角、積み上げ。リプレイなら、その時点の値と、リプレイのカメラ）を選ぶのは、画面の状態（cp_core/flow.py の Flow.shown()）。
カメラの名は、カメラの値と、描く側の、視点ごとの決まり（描くものの並び、背景、車を隠す景観物を消すか）を引くための名。カメラの位置と向きは、ここで計算し終えて渡す
（描く側では、計算しない）。
"""
from typing import NamedTuple

from cp_core.camera import REPLAY_CAMERAS, VIEWS, CameraPose, CarPose, car_pose_of, spec_from_entry, view_pose
from cp_core.car_shape import CarLook, CarShape, build_car_shape, car_look_of


class Shown(NamedTuple):
    """3Dの絵1枚が読む値の、全部。書き換えられない。同じ値からは、いつも同じ絵になる。"""

    car_id: str  # 見せる車
    pose: CarPose  # 車の姿勢
    look: CarLook  # 車の見た目
    view: str  # カメラの名。描く側の、視点ごとの決まりを引くためだけに使う
    camera: CameraPose  # カメラの位置と向き


class Showing:
    """映すものを作る所。カメラの値と、車の形を、定義データから1度だけ作って持つ（車の形は、初めて映すときに）。ほかの状態は、持たない。"""

    def __init__(self, data) -> None:
        """data は、読み込んだ定義（GameData）。"""
        self._data = data
        self._specs = {name: spec_from_entry(data.entry("cameras", name)) for name in dict.fromkeys((*VIEWS, *REPLAY_CAMERAS))}  # カメラの名 → カメラの値
        self._shapes = {}  # 車の id → 車の形

    def shown(self, world, view: str, turn: float, rolled: float) -> Shown:
        """映すもの。world は、世界（cp_core.sim の Sim）か、リプレイのその時点の値（cp_core.playback の Moment）。どちらも、読むだけ。

        view は、カメラの名（無い名は KeyError）。turn は、滑りに合わせてカメラを回す角（rad。DRIFT CAM の入り切りを、見た後の値）。rolled は、車の前へ動いた距離の
        積み上げ（m。車輪の回転の元）。どれも、省けない（渡し忘れが、絵にしか出ないため）。
        """
        pose = car_pose_of(world, turn)
        return Shown(world.car_id, pose, car_look_of(world, self._shape_of(world.car_id), rolled), view, view_pose(self._specs[view], pose))

    def _shape_of(self, car_id: str) -> CarShape:
        if car_id not in self._shapes:
            self._shapes[car_id] = build_car_shape(self._data.entry("cars", car_id))
        return self._shapes[car_id]
