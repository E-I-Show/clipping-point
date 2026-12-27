"""リプレイの再生（cp_core.playback）のテスト。pyxel は読み込まない。

再生の値の見方は2つ（docs/design/stage2.md の5.5）：
  走りとの照らし    世界を回して、tickごとの値を控え、同じtickの時点の値（Moment）と比べる。「見た目が、どれだけ合うか」。線は、下の表
  作り方の照らし    つなぐ欄が、前後の録ったtickの、世界の値から、ここに別に書いた式（設計5.2）で作った値と、量子化の分まで同じか。「決めたとおりに作っているか」。
                    録る位相に頼らないので、壁に当たった前後でも、緩くならない
走りは、録る係のテスト（tests/test_replay.py）と同じ4本と、壁に当てる回、コース中央へ戻す回、仮の周回路の7周。世界と、録る係と、画面の状態（Flow）と同じ数え（カメラを回す角、
前へ動いた距離の積み上げ、終えた周）だけで回す（Drive）。Flow の側の数えは tests/test_flow.py、録った値は tests/test_replay.py が見る。
後半は、どこから来ても同じ値、操作（再生、速さ、頭出し）、音の値、短いリプレイ。
"""
import copy
import dataclasses
import functools
import math
import random
from typing import NamedTuple

import pytest

import fingerprint
import input_reference
from cp_core import audio_model, camera, car_shape, race, views
from cp_core.audio_model import AudioModel, Judged, SoundJudge, Sounds
from cp_core.flow import gear_events
from cp_core.input_frame import NEUTRAL
from cp_core.options import StartSpec
from cp_core.playback import NORMAL, POS_PER_TICK, SPEEDS, CarState, Moment, Playback
from cp_core.replay import NEW_HEAD, Event, Head, Recorder, Replay
from driver import Driver, DriverConfig

DATA = input_reference.load_data()
CHASE = camera.spec_from_entry(DATA.entry("cameras", camera.CHASE))
VALUES = audio_model.values_from_entry(DATA.entry("audio", audio_model.DEFAULT_SET))
SCENARIOS = ("lap_2700", "akane_2400", "wall_780")
KERBS = "kerbs"  # 縁石とカウンターを通す周回の名
RUNS = (*SCENARIOS, KERBS)
START, LAP, VOID_LAP, RESYNC, CONTACT, RECOVER = range(1, 7)  # 出来事の種類の番号
KMH = 1.0 / 3.6  # 時速1 km（m/s）

# --- 走りとの照らしの線（設計5.5の表）。括弧の数は、設計の時に測った、最大の値（spikes/stage2/out.txt。量子化を入れずに測ったものがある） ---
RECORDED_M, RECORDED_RAD = 0.001, math.radians(0.01)  # 録ったtickの位置（刻みの半分に足す分）と、向き
PLACE_M, HEADING_RAD = 0.012, math.radians(0.2)  # 間のtickの位置（3.65 mm。量子化で、さらに5.7 mmまで）と、向き（0.09度）
HIT_SHARE = 0.9  # 当たった前後の、間のtickの位置：当たった速さで1 tickに進む距離の、この割合（0.80）＋ PLACE_M
HEIGHT_M, SLOPE_RAD = 0.005, math.radians(0.1)  # 路面の高さ（0.3 mm）と、傾き（0.003度）
SWAY_RAD, STEER_RAD, TURN_RAD = math.radians(0.3), math.radians(1.6), math.radians(0.6)  # 車体の揺れ（0.18度）、舵（1.27度）、カメラを回す角（0.41度）
SPEED_M_S, SPEED_ONE_SIDE_M_S = 1.0 * KMH, 2.0 * KMH  # 速さ（時速0.55 km）と、片側の差しか使えない所、そこへつながる間のtickの、速さ
REVS, REVS_SHIFT = 55, 110  # 回転数（上限に対する千分率。43）と、変速の前後の、回転数（94）
GAIN = 0.02  # 音の要求の大きさ
# 壁に当たった前後では、揺れ、舵、回す角、速さ、回転数を、世界の値と比べない（1 tickで大きく動くので、録る位相しだいで離れる。回転数は、毎秒44 mの当たりで117まで）。
# 作り方の照らしだけで見る。そこから作る、音とHUDの回転数も、作り方の照らしの値から作ったものと比べる。
SHIFT_NEAR, HIT_BEFORE, HIT_AFTER = 4, 6, 12  # 分けて見る幅（tick）
# --- 作り方の照らしの線。欄の刻みの半分から ---
RULE_M = 0.001  # 位置：両端の刻みの半分に足す分
RULE_SPEED_M_S, RULE_SPEED_ONE_SIDE_M_S = 0.4 * KMH, 0.8 * KMH  # 位置の、刻み2つの半分ずつ ÷ 6 tick と、÷ 3 tick
RULE_STEER_RAD, RULE_TURN_RAD, RULE_ACCEL, RULE_HEADING_RAD = math.radians(0.15), math.radians(0.13), 0.0063 * 9.81, math.radians(0.01)
RULE_LOG_RPM = math.log(8400 / 600) / 255 / 2 + 1e-9  # 回転数は、対数の刻みなので、比で見る（隣の刻みとの比の、半分）


class Gaps:
    """線ごとの、比べた数と、いちばん大きいずれ（線に対する割合で選ぶ）。"""

    def __init__(self) -> None:
        self.worst, self.counts = {}, {}  # {名: (割合, ずれ, tick)}、{名: 比べた数}

    def note(self, name: str, tick: int, gap: float, limit: float) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1
        found = abs(gap) / limit
        if name not in self.worst or found > self.worst[name][0]:
            self.worst[name] = found, abs(gap), tick

    def same(self, name: str, tick: int, got, want) -> None:
        """完全に同じか。違えば、割合が2になる。"""
        self.note(name, tick, 0.0 if got == want else 2.0, 1.0)

    def over(self) -> dict:
        """線を超えたもの。"""
        return {name: found for name, found in self.worst.items() if not found[0] <= 1.0}


# --- 世界を回して、tickごとの値を控える ---
class Row(NamedTuple):
    """1 tick分の、世界の値の控え。"""

    car: CarState
    ground: tuple  # 路面の高さ、傾きの前後、左右
    marks: tuple  # 尾灯、ABS、TCS、カウンター、縁石
    throttle: float  # 変速中は0
    impact: float
    shifted: bool
    turn: float
    rolled: float
    judged: Judged
    frame: audio_model.AudioFrame  # 走行の、音の要求
    look: car_shape.CarLook
    pose: camera.CarPose
    view: views.RaceView
    done: bool  # HUDに、終えた周のラップを出しているか


class Drive:
    """世界と、録る係と、画面の状態と同じ数え。tickごとの値を控える（番号0が、録り始めた時）。録り始めは、世界の tick が3の倍数の時。"""

    def __init__(self, sim) -> None:
        assert sim.tick % 3 == 0
        self.sim, self.first = sim, sim.tick
        self.turn, self.rolled, self.finished = 0.0, 0.0, None
        self.recorder, self.judge, self.model = Recorder(sim, DATA), SoundJudge(VALUES), AudioModel(VALUES)
        self.course, self.shape = views.CourseMap(sim.track), car_shape.build_car_shape(DATA.entry("cars", sim.car_id))
        self.rows, self.returns = [], []  # 控えと、コース中央へ戻した時（控えの番号）
        self._keep(False, Judged(None, 0.0, False, False), audio_model.SILENT)

    def step(self, frame) -> None:
        sim, gear = self.sim, self.sim.car.gear
        sim.step(frame)
        car = sim.car
        self.turn = camera.follow_slip(CHASE, self.turn, car.vx, car.vy)
        self.rolled += car.vx / 60.0
        for event in sim.lap_events:
            if event.kind in ("lap", "void_lap"):
                self.finished = race.FinishedLap(sim.tick, *sim.laps.history[-1])
            elif event.kind == "resync":
                self.finished = None
        self.recorder.after_tick(sim, self.turn)
        heard = audio_model.heard_from(sim, gear_events(gear, car.gear))
        self._keep(car.gear != gear, self.judge.step(heard), self.model.step(heard))

    def return_to_center(self) -> None:
        self.sim.return_to_center()
        self.turn, self.finished = 0.0, None
        self.recorder.after_recover(self.sim)
        self.returns.append(self.sim.tick - self.first)

    def _keep(self, shifted: bool, judged: Judged, frame) -> None:
        sim, car, command = self.sim, self.sim.car, self.sim.command
        self.rows.append(Row(
            CarState(car.x, car.z, car.heading, car.steer, car.rpm, car.gear, car.speed, car.axf, car.ayf), (sim.height, sim.pitch, sim.roll),
            (command.brake > 0.05, command.abs_active, command.tcs_active, command.counter, judged.kerb), 0.0 if car.shift_left > 0 else command.throttle,
            sim.impact, shifted, self.turn, self.rolled, judged, frame,
            car_shape.car_look_of(sim, self.shape, self.rolled), camera.car_pose_of(sim, self.turn), views.race_view(sim, self.course, self.finished, False),
            self.finished is not None and sim.tick - self.finished.tick < 180,
        ))


class Run:
    """回し終えた走りと、そのリプレイ。番号は、リプレイの時刻（tick）。"""

    def __init__(self, drive: Drive) -> None:
        self.replay, self.sim, self.course, self.shape = drive.recorder.finish(), drive.sim, drive.course, drive.shape
        self.last = 3 * (self.replay.count - 1)  # 最後の回分の時刻
        dropped = (len(drive.rows) - 1) // 3 * 3 - self.last  # 捨てた頭の長さ（tick）
        self.rows, self.late = drive.rows[dropped:dropped + self.last + 1], drive.rows[dropped + self.last + 1:]  # 最後の回分までと、その後の0〜2 tick
        self.returns = [tick - dropped for tick in drive.returns if tick >= dropped]
        self.cuts = {0, self.replay.count, *(tick // 3 + 1 for tick in self.returns)}  # 手前が切れ目の、回分の番号（頭、終わりの次、戻した後の初めの回分）
        self.near_hit, self.near_shift = {}, set()  # 当たった前後の {tick: 当たった速さ} と、変速の前後の tick
        for tick, row in enumerate(self.rows):
            if row.impact > 0.0:
                for near in range(tick - HIT_BEFORE, tick + HIT_AFTER + 1):
                    self.near_hit[near] = max(row.impact, self.near_hit.get(near, 0.0))
            if row.shifted:
                self.near_shift.update(range(tick - SHIFT_NEAR, tick + SHIFT_NEAR + 1))

    @functools.cached_property
    def moments(self) -> list:
        """毎tickの、時点の値。"""
        playback = Playback(self.replay, DATA)
        return [playback.moment_at(256 * tick) for tick in range(self.last + 1)]

    @functools.cached_property
    def heard(self) -> list:
        """等速で流したときの、毎tickの (音の値, 音の要求)。番号0は、まだ進めていないので (None, 音なし)。"""
        playback, model, found = Playback(self.replay, DATA), AudioModel(VALUES), []
        for tick in range(self.last + 1):
            assert playback.pos == 4 * tick
            found.append((playback.heard(), model.request(playback.heard())))
            playback.step()
        return found

    def held(self, tick: int) -> bool:
        """次の回分の手前が切れ目なので、手前の回分の値のままの、間のtickか。"""
        return tick % 3 != 0 and tick // 3 + 1 in self.cuts

    def one_sided(self, tick: int) -> bool:
        """速さに、片側の差しか使えない回分か、そこへつながる間のtickか。"""
        return any(sample in self.cuts or sample + 1 in self.cuts for sample in {tick // 3, (tick + 2) // 3})


@functools.cache
def run_of(name: str) -> Run:
    if name == KERBS:  # 縁石とカウンターは、筋書き3本では、1度も通らない
        sim, driver = input_reference.make_sim(0, None, StartSpec("kazane", "akane_short", input_reference.tool_options())), Driver(DriverConfig(analog=False, grip=0.98, seed=3))
        frame_of, ticks = driver.decide, 9000
    else:
        chosen = fingerprint.scenario_named(name)
        script, ticks = fingerprint.script_of(chosen)[1], chosen.ticks
        sim, frame_of = input_reference.make_sim(chosen.seed, None, chosen.start), lambda sim: input_reference.frame_at(script, sim.tick)
    drive = Drive(sim)
    for _ in range(ticks):
        drive.step(frame_of(sim))
    return Run(drive)


# --- つなぐ欄を、決めのとおりに、世界の値から作る（設計5.2。playback.py とは別に書いた式） ---
class Ruled(NamedTuple):
    """前後の録ったtickの、世界の値から作った、1 tick分の値。"""

    car: CarState  # ギアは、手前の録ったtickの値
    turn: float
    speed_limit: float  # 速さに許す差（量子化の分）


def speed_by_the_rule(run: Run, sample: int) -> tuple:
    """録ったtickの (速さ, 許す差)。前後1回分の位置の差から。切れ目の側は、使わない。"""
    before, after = sample - (sample not in run.cuts), sample + (sample + 1 not in run.cuts)
    if before == after:
        return 0.0, RULE_SPEED_ONE_SIDE_M_S
    a, b = run.rows[3 * before].car, run.rows[3 * after].car
    return math.hypot(b.x - a.x, b.z - a.z) / (0.05 * (after - before)), RULE_SPEED_M_S if after - before == 2 else RULE_SPEED_ONE_SIDE_M_S


def made_by_the_rule(run: Run, tick: int) -> Ruled:
    """前後の録ったtickの値を、直線でつなぐ。次の回分の手前が切れ目なら、手前の値のまま。"""
    sample, back = divmod(tick, 3)
    share = 0.0 if sample + 1 in run.cuts else back / 3
    after = sample + 1 if share else sample
    a, b = run.rows[3 * sample], run.rows[3 * after]

    def between(p: float, q: float) -> float:
        return p + (q - p) * share

    (speed, limit), (next_speed, next_limit) = speed_by_the_rule(run, sample), speed_by_the_rule(run, after)
    car = CarState(
        between(a.car.x, b.car.x), between(a.car.z, b.car.z), a.car.heading + math.remainder(b.car.heading - a.car.heading, math.tau) * share,
        between(a.car.steer, b.car.steer), between(a.car.rpm, b.car.rpm), a.car.gear, between(speed, next_speed), between(a.car.axf, b.car.axf), between(a.car.ayf, b.car.ayf),
    )
    return Ruled(car, between(a.turn, b.turn), between(limit, next_limit))


# --- 走りとの照らし ---
def check_places(gaps: Gaps, run: Run, tick: int) -> None:
    """位置、向き、高さ、路面の傾き。車の値を直に、と、車の姿勢（car_pose_of）を通して、の両方。"""
    row, moment, grid = run.rows[tick], run.moments[tick], run.replay.grid
    pose = camera.car_pose_of(moment, moment.turn)
    where = "（当たった前後）" if tick in run.near_hit else ""
    for got, want in ((moment.car, row.car), (pose, row.pose)):
        dx, dz, turned = got.x - want.x, got.z - want.z, math.remainder(got.heading - want.heading, math.tau)
        if tick % 3 == 0:
            gaps.note("録ったtickの位置", tick, dx, grid.step_x_um / 2e6 + RECORDED_M)
            gaps.note("録ったtickの位置", tick, dz, grid.step_z_um / 2e6 + RECORDED_M)
            gaps.note("録ったtickの向き", tick, turned, RECORDED_RAD)
        else:
            gaps.note("間のtickの位置" + where, tick, math.hypot(dx, dz), HIT_SHARE * run.near_hit.get(tick, 0.0) / 60.0 + PLACE_M)
            gaps.note("間のtickの向き" + where, tick, turned, HEADING_RAD)
    for got, want in (((moment.height, moment.pitch, moment.roll), row.ground), ((pose.y, pose.pitch, pose.roll), (row.pose.y, row.pose.pitch, row.pose.roll))):
        gaps.note("路面の高さ", tick, got[0] - want[0], HEIGHT_M)
        gaps.note("路面の傾き", tick, max(abs(got[1] - want[1]), abs(got[2] - want[2])), SLOPE_RAD)


def check_motion(gaps: Gaps, run: Run, tick: int) -> None:
    """壁に当たると、1 tickで大きく動く値。当たった前後では、呼ばない（作り方の照らしだけで見る）。"""
    row, moment = run.rows[tick], run.moments[tick]
    revs = 1000.0 * (moment.car.rpm - row.car.rpm) / run.sim.spec.redline_rpm
    if tick in run.near_shift:
        gaps.note("回転数（変速の前後）", tick, revs, REVS_SHIFT)
    else:
        gaps.note("回転数", tick, revs, REVS)
    look = car_shape.car_look_of(moment, run.shape, moment.rolled)
    gaps.note("車体の揺れ", tick, max(abs(look.pitch - row.look.pitch), abs(look.roll - row.look.roll)), SWAY_RAD)
    gaps.note("舵", tick, max(abs(look.steer - row.look.steer), abs(moment.car.steer - row.car.steer)), STEER_RAD)
    gaps.note("カメラを回す角", tick, moment.turn - row.turn, TURN_RAD)
    if run.one_sided(tick):
        gaps.note("速さ（片側）", tick, moment.car.speed - row.car.speed, SPEED_ONE_SIDE_M_S)
    else:
        gaps.note("速さ", tick, moment.car.speed - row.car.speed, SPEED_M_S)
    if tick and (tick + 2) // 3 not in run.cuts:  # 前のtickとの間に、切れ目が無い
        gaps.note("車輪の回転の、1 tickの進み", tick, (moment.rolled - run.moments[tick - 1].rolled) - (row.rolled - run.rows[tick - 1].rolled), PLACE_M)


def check_marks(gaps: Gaps, run: Run, tick: int) -> None:
    """録ったtickで、同じか、刻みの分まで同じ欄。真偽の印は、前の回分より後の3 tickを、まとめた値（戻す前の分は、捨てる）。"""
    row, moment, command = run.rows[tick], run.moments[tick], run.moments[tick].command
    since = max(1, tick - 2, *(at + 1 for at in run.returns if at < tick))
    marks = tuple(any(run.rows[at].marks[index] for at in range(since, tick + 1)) for index in range(5))
    lamp = car_shape.car_look_of(moment, run.shape, moment.rolled).brake
    gaps.same("灯と印", tick, (lamp, command.brake, command.abs_active, command.tcs_active, command.counter), (marks[0], float(marks[0]), *marks[1:4]))
    gaps.same("ギア", tick, moment.car.gear, row.car.gear)
    gaps.note("アクセル", tick, command.throttle - row.throttle, 1 / 15)
    if tick:  # 頭では、音の値が無い
        sounds = run.heard[tick][0]
        gaps.same("縁石", tick, sounds.kerb, marks[4])
        gaps.same("タイヤの音の種類", tick, sounds.tyre, row.judged.tyre)
        gaps.note("スキールの量", tick, sounds.amount - row.judged.amount, 1 / 254)


def check_kept(gaps: Gaps, run: Run, tick: int) -> None:
    """間のtickの、ギア、指令（灯、印、アクセル）、縁石は、手前の回分の値と、完全に同じ（次の回分の値を、先に出さない）。"""
    at = tick - tick % 3
    moment, before = run.moments[tick], run.moments[at]
    gaps.same("間のtickのギアと指令", tick, (moment.car.gear, moment.command), (before.car.gear, before.command))
    if at:  # 頭では、音の値が無い
        gaps.same("間のtickの縁石", tick, run.heard[tick][0].kerb, run.heard[at][0].kerb)


def hud_of(run: Run, tick: int) -> views.RaceView:
    """時点の値から作った、HUDの値。"""
    moment = run.moments[tick]
    return views.race_view(moment, run.course, moment.finished, False)


def check_hud(gaps: Gaps, run: Run, tick: int, got: views.RaceView) -> None:
    """HUDの、周とタイム。got は、再生から作った値（リプレイの画面のテスト tests/test_replay_screen.py も使う）。いまの周の時間だけは、1 msまで（周の始まりを、
    256分の1 tick へ切り上げて録るため）。"""
    row = run.rows[tick]
    want = row.view
    gaps.same("HUDの周、時刻の種類、ベスト、差", tick, (got.lap, got.time_state, got.best_ms, got.diff_ms), (want.lap, want.time_state, want.best_ms, want.diff_ms))
    if row.done or want.time_ms is None:
        gaps.same("HUDの、終えた周のラップ", tick, got.time_ms, want.time_ms)
    else:
        gaps.note("HUDの、いまの周の時間", tick, math.inf if got.time_ms is None else got.time_ms - want.time_ms, 1)


def check_hud_of_the_car(gaps: Gaps, run: Run, tick: int, got: views.RaceView) -> None:
    """HUDの、車の値。線は、元の値の線に、整数へ丸める分の1を足したもの。当たった前後の回転数は、作り方の照らしの値から作ったものと、刻みの分まで。"""
    want = run.rows[tick].view
    if tick in run.near_hit:
        revs = min(1000.0, 1000.0 * made_by_the_rule(run, tick).car.rpm / run.sim.spec.redline_rpm)
        gaps.note("HUDの回転数（当たった前後）", tick, got.rev - revs, revs * math.expm1(RULE_LOG_RPM) + 1)
    else:
        gaps.note("HUDの回転数", tick, got.rev - want.rev, (REVS_SHIFT if tick in run.near_shift else REVS) + 1)
    gaps.note("HUDの略図の点", tick, max(abs(a - b) for a, b in zip(got.car_at, want.car_at)), 1)
    gaps.same("HUDの略図と合図", tick, (got.course, got.rev_cue, got.wrong_way), (want.course, want.rev_cue, False))
    if tick not in run.near_hit:
        gaps.note("HUDの速さ", tick, got.speed_kmh - want.speed_kmh, 3 if run.one_sided(tick) else 2)
    if tick % 3 == 0:
        command = run.moments[tick].command
        gaps.same("HUDのギアと印", tick, (got.gear, got.abs_active, got.tcs_active, got.counter), (want.gear, command.abs_active, command.tcs_active, command.counter))


def with_the_world(run: Run) -> Gaps:
    """毎tick、世界の値と、時点の値を比べる。"""
    gaps = Gaps()
    for tick, moment in enumerate(run.moments):
        assert (type(moment), moment.tick, moment.car_id) == (Moment, tick, run.sim.car_id)
        view = hud_of(run, tick) if tick not in run.returns else None  # コース中央へ戻したtickには、戻す前と後の、2つの状態がある
        if view is not None:
            check_hud(gaps, run, tick, view)
        if tick % 3 != 0:
            check_kept(gaps, run, tick)
        if run.held(tick):  # 次の回分までは、戻す前の、録ったtickの値と同じ
            changes = {"laps": None, "tick": None, "finished": None}
            gaps.same("戻す前のまま", tick, moment._replace(**changes), run.moments[tick - tick % 3]._replace(**changes))
            continue
        check_places(gaps, run, tick)
        if tick not in run.near_hit:
            check_motion(gaps, run, tick)
        if tick % 3 == 0:
            check_marks(gaps, run, tick)
        if view is not None:
            check_hud_of_the_car(gaps, run, tick, view)
    return gaps


def sounds_with_the_world(run: Run) -> Gaps:
    """等速で流した音の要求と、走行の音の要求を比べる。間のtickの大きさは、手前の録ったtickの、アクセルとタイヤの音の量と、その時の回転数で作った値と。

    壁に当たった前後は、回転数と速さに、作り方の照らしの値を使う。エンジンの高さは、そこから作った高さと、刻みの分まで。大きさの線は、同じ。
    """
    gaps, spec = Gaps(), run.sim.spec
    for tick in range(1, run.last + 1):
        (sounds, frame), row, before = run.heard[tick], run.rows[tick], run.rows[tick - tick % 3]
        assert sounds.spec == spec and frame.engine is not None
        if run.held(tick):
            continue
        where = "（当たった前後）" if tick in run.near_hit else ""
        car = made_by_the_rule(run, tick).car if where else row.car
        engine, judged = audio_model.engine_sound(VALUES, spec, car.rpm, before.throttle), before.judged
        rough = audio_model.Tyre("rough", 0, VALUES.rough_gain * min(car.speed / VALUES.rough_full_speed, 1.0))
        tyre = rough if judged.tyre == "rough" else None if judged.tyre is None else audio_model.skid_sound(VALUES, judged.amount)
        if where:
            off = 1200.0 * RULE_LOG_RPM / math.log(2.0)
        else:
            off = 1200.0 * math.log2(car.rpm / (car.rpm - (REVS_SHIFT if tick in run.near_shift else REVS) / 1000.0 * spec.redline_rpm))
            if tick % 3 == 0:
                assert (engine, tyre) == (row.frame.engine, row.frame.tyre)  # 録ったtickで、上の作り方の値は、走行の音の要求そのもの
        gaps.note("エンジンの高さ" + where, tick, frame.engine.cents - engine.cents, off + 1.0)
        gaps.same("エンジンの音色", tick, frame.engine.tone, row.frame.engine.tone)
        gaps.note("エンジンの大きさ" + where, tick, frame.engine.gain - engine.gain, GAIN)
        gaps.same("タイヤの音の種類", tick, frame.tyre and frame.tyre.kind, tyre and tyre.kind)
        if tyre is not None and frame.tyre is not None:
            gaps.note(("走行音の大きさ" if tyre.kind == "rough" else "スキールの大きさ") + where, tick, frame.tyre.gain - tyre.gain, GAIN)
    return gaps


def effects_of(frames) -> list:
    """効果音を鳴らし始めた (tick, 効果音) の並び。"""
    return [(tick, frame.effect) for tick, frame in enumerate(frames) if frame.effect is not None]


def effects_by_hand(run: Run) -> list:
    """再生で、効果音を鳴らし始めるはずの (tick, 種類, 大きさ) の並び。世界の控えから作る（AudioModel は、呼ばない）。

    変速は、次の回分のtick（続く2つの録ったtickで、ギアが違う所）へ寄せる。切れ目の手前の分は、落とす。接触は、そのtick（最後の回分より後の分は、最後のtick）。
    そこへ、優先を当てる：同じtickなら、接触。接触の音の長さの間は、変速を出さない。
    走行の並びとは、数が違ってよい（変速が遅れる分で、接触の音に隠れるか、隠れずに出る。最後の回分の後と、戻す直前の変速は、鳴らない）。だから、走行の並びとは比べない。
    """
    entry, wanted = DATA.entry("audio", "default"), {}  # wanted は {tick: (種類, 強さ)}
    effects = entry["effects"]
    for sample in range(1, run.replay.count):
        if sample not in run.cuts and run.rows[3 * sample].car.gear != run.rows[3 * sample - 3].car.gear:
            wanted[3 * sample] = "shift", 1.0
    for tick, row in (*enumerate(run.rows), *((run.last, row) for row in run.late)):
        if row.judged.contact:
            wanted[tick] = "contact", min(row.impact / entry["contact"]["full_speed_m_s"], 1.0)
    found, contact_until = [], 0
    for tick, (name, strength) in sorted(wanted.items()):
        if name == "contact":
            contact_until = tick + effects["contact"]["ticks"]
        elif tick < contact_until:
            continue
        found.append((tick, name, effects["gain"] * (effects["gain_floor"] + (1.0 - effects["gain_floor"]) * strength)))
    return found


def check_effects(run: Run) -> None:
    """再生が鳴らし始めた効果音が、手で作った並びと、同じtickで、同じ種類か。大きさは、当たった速さを cm/s で録る分まで。"""
    got, want = effects_of(frame for _, frame in run.heard), effects_by_hand(run)
    assert [(tick, effect.name) for tick, effect in got] == [(tick, name) for tick, name, _ in want]
    assert [effect.gain for _, effect in got] == pytest.approx([gain for _, _, gain in want], abs=1e-4)


@pytest.mark.parametrize("name", RUNS)
def test_playback_looks_like_the_run_on_every_tick(name):
    assert with_the_world(run_of(name)).over() == {}


@pytest.mark.parametrize("name", RUNS)
def test_playback_sounds_like_the_run_on_every_tick(name):
    run = run_of(name)
    assert sounds_with_the_world(run).over() == {}
    check_effects(run)


def test_playback_the_compared_runs_pass_through_everything():
    # 比べた4本を合わせて、どれも1つ以上（0なら、比べたことにならない）。
    names = ("tick", "shift", "hit", "lamp", "abs", "tcs", "counter", "kerb", "skid", "rough", "lap", "shift sound", "contact sound", "reverse", "turned")
    kept = {  # 手前の回分の値を、次の回分まで保つ欄。続く2回分で違う組が無いと、保っていることを、見たことにならない
        "brake": lambda moment, sounds: moment.command.brake, "abs_active": lambda moment, sounds: moment.command.abs_active,
        "tcs_active": lambda moment, sounds: moment.command.tcs_active, "counter": lambda moment, sounds: moment.command.counter,
        "throttle": lambda moment, sounds: moment.command.throttle, "gear": lambda moment, sounds: moment.car.gear, "kerb": lambda moment, sounds: sounds.kerb,
    }
    counts = dict.fromkeys((*names, *(f"{name} changes" for name in kept)), 0)
    for name in RUNS:
        run = run_of(name)
        counts["tick"] += len(run.moments)
        counts["shift"] += sum(row.shifted for row in run.rows)
        counts["hit"] += sum(row.impact > 0.0 for row in run.rows)
        samples = [(run.moments[tick], run.heard[tick][0]) for tick in range(3, run.last + 1, 3)]
        for field, value in kept.items():
            counts[f"{field} changes"] += sum(value(*a) != value(*b) for a, b in zip(samples, samples[1:]))
        for index, mark in enumerate(("lamp", "abs", "tcs", "counter", "kerb")):
            counts[mark] += sum(row.marks[index] for row in run.rows)
        for tyre in ("skid", "rough"):
            counts[tyre] += sum(sounds.tyre == tyre for sounds, _ in run.heard[1:])
        counts["lap"] += sum(event.kind == LAP for event in run.replay.events)
        for _, effect in effects_of(frame for _, frame in run.heard):
            counts[f"{effect.name} sound"] += 1
        counts["reverse"] += sum(b.rolled < a.rolled for a, b in zip(run.moments, run.moments[1:]))
        counts["turned"] += sum(abs(a.car.heading - b.car.heading) > 6.0 for a, b in zip(run.moments, run.moments[1:]))  # 向きの、±π の折り返し
    assert min(counts.values()) >= 1, counts


# --- 作り方の照らし ---
def by_the_rule(run: Run) -> Gaps:
    """つなぐ欄を、前後の録ったtickの、世界の値から作って、時点の値と比べる。"""
    gaps, step_x, step_z = Gaps(), run.replay.grid.step_x_um / 1e6, run.replay.grid.step_z_um / 1e6
    for tick, moment in enumerate(run.moments):
        got, (want, turn, speed_limit) = moment.car, made_by_the_rule(run, tick)
        gaps.note("位置", tick, got.x - want.x, step_x / 2 + RULE_M)
        gaps.note("位置", tick, got.z - want.z, step_z / 2 + RULE_M)
        gaps.note("向き", tick, math.remainder(got.heading - want.heading, math.tau), RULE_HEADING_RAD)
        assert -math.pi <= got.heading <= math.pi
        gaps.note("舵", tick, got.steer - want.steer, RULE_STEER_RAD)
        gaps.note("カメラを回す角", tick, moment.turn - turn, RULE_TURN_RAD)
        gaps.note("加速度", tick, got.axf - want.axf, RULE_ACCEL)
        gaps.note("加速度", tick, got.ayf - want.ayf, RULE_ACCEL)
        gaps.note("回転数", tick, math.log(got.rpm / want.rpm), RULE_LOG_RPM)
        gaps.note("速さ" if speed_limit == RULE_SPEED_M_S else "速さ（片側）", tick, got.speed - want.speed, speed_limit)
        if tick:  # 前のtickからの、積み上げの進み
            sample, moved, allowed = (tick - 1) // 3, 0.0, RULE_M
            if sample + 1 not in run.cuts:
                a, b = run.rows[3 * sample].car, run.rows[3 * sample + 3].car
                middle = a.heading + 0.5 * math.remainder(b.heading - a.heading, math.tau)
                moved = ((b.x - a.x) * math.cos(middle) + (b.z - a.z) * math.sin(middle)) / 3
                allowed = (abs(math.cos(middle)) * step_x + abs(math.sin(middle)) * step_z) / 3 + RULE_M
            gaps.note("積み上げの、1 tickの進み", tick, moment.rolled - run.moments[tick - 1].rolled - moved, allowed)
    return gaps


@pytest.mark.parametrize("name", RUNS)
def test_playback_is_made_of_the_recorded_ticks_by_the_rule(name):
    gaps = by_the_rule(run_of(name))
    assert gaps.over() == {} and min(gaps.counts.values()) >= 4
    assert set(gaps.counts) == {"位置", "向き", "舵", "カメラを回す角", "加速度", "回転数", "速さ", "速さ（片側）", "積み上げの、1 tickの進み"}


# --- 壁に当たった前後 ---
class Crash(NamedTuple):
    run: Run
    hit: int  # 当たったtick
    kind: tuple  # 車、速さ、角度、距離


@functools.cache
def crashes() -> tuple:
    """アカネ・ショートの直線で、壁の近くに置いて、当てた回。速さ、角度、距離を変えて、どれも、録る位相（当たったtickと、録るtickのずれ）を3通りずつ。

    元の測り（spikes/stage2/hits.py）は、壁までの距離が約2〜3 mなので、速く、深い角度の回は、当たる前の6 tickが足りずに外れていた（当たった速さは、毎秒10 mほどまで）。
    ここは、壁へ届くまでの時間で距離を決めて、毎秒約44 mまで当てる。
    """
    found = []
    for car_id, speeds in (("shirogane", (6.0, 14.0, 30.0)), ("kazane", (9.0, 20.0, 45.0))):
        sim = input_reference.make_sim(0, None, StartSpec(car_id, "akane_short", input_reference.tool_options()))
        for speed in speeds:
            for angle in (8.0, 20.0, 45.0, 80.0):
                for ticks in (9.0, 9.4):  # 0.4 tickの違いで、当たるtickの中の位置を、ばらけさせる
                    gap = 2.2 + speed * math.sin(math.radians(angle)) * ticks / 60.0
                    for phase in range(3):
                        found += _crash(sim, speed, angle, gap, phase)
    return tuple(found)


def _crash(sim, speed: float, angle: float, gap: float, phase: int) -> list:
    """壁から gap（m）の所に、壁への角度 angle（度）で置いて、1回当て、当たった前後まで録る。当たらないか、録り始めに近すぎれば、空。"""
    while sim.tick % 3 != -phase % 3:
        sim.step(NEUTRAL)
    s = 100.0 + 0.31 * gap
    x, z, heading = sim.track.pose_at(s, sim.track.side_at(s, "L")[2] - gap)
    sim.place_car(x, z, heading + math.radians(angle), speed)
    for _ in range(phase):  # 録り始めを、置いた時から、ずらす
        sim.step(NEUTRAL)
    drive, hit = Drive(sim), None
    while len(drive.rows) < 150 and (hit is None or len(drive.rows) < max(hit + HIT_AFTER + 6, 61)):
        drive.step(NEUTRAL)
        if hit is None and drive.rows[-1].impact >= 1.0:
            hit = len(drive.rows) - 1
    return [] if hit is None or hit < HIT_BEFORE else [Crash(Run(drive), hit, (sim.car_id, speed, angle, gap))]


def around_the_hits() -> Gaps:
    """当たった前後の、位置と向きを、世界の値と比べる。HUDの車の値（回転数は、作り方の照らしの値から）も。"""
    gaps = Gaps()
    for run, hit, _ in crashes():
        for tick in range(hit - HIT_BEFORE, min(run.last, hit + HIT_AFTER) + 1):
            check_places(gaps, run, tick)
            check_hud_of_the_car(gaps, run, tick, views.race_view(run.moments[tick], run.course, None, False))
    return gaps


def test_playback_stays_close_to_the_car_around_a_hit():
    kinds, speeds = [crash.kind for crash in crashes()], [crash.run.rows[crash.hit].impact for crash in crashes()]
    whole = {kind for kind in kinds if kinds.count(kind) == 3}  # 録る位相が、3通りとも、そろっているもの
    assert len(whole) >= 30 and {crash.hit % 3 for crash in crashes()} == {0, 1, 2}
    assert min(speeds) < 3.0 and max(speeds) > 40.0
    assert around_the_hits().over() == {}


def test_playback_is_made_by_the_rule_around_a_hit_too():
    over = {(*crash.kind, crash.hit % 3): gaps for crash in crashes() if (gaps := by_the_rule(crash.run).over())}
    assert over == {}


def test_playback_sounds_like_the_run_around_a_hit_too():
    over, near, hidden = {}, 0, 0
    for crash in crashes():
        gaps = sounds_with_the_world(crash.run)
        near += gaps.counts["エンジンの高さ（当たった前後）"]
        hidden += sum(row.shifted for row in crash.run.rows[crash.hit:crash.hit + 20])  # 接触の音（23 tick）に、隠れる変速
        if gaps.over():
            over[(*crash.kind, crash.hit % 3)] = gaps.over()
        check_effects(crash.run)
        assert (crash.hit, "contact") in [(tick, effect.name) for tick, effect in effects_of(frame for _, frame in crash.run.heard)]
    assert over == {} and near >= 15 * len(crashes()) and hidden >= 10


@pytest.mark.parametrize("after, race, again", [(1, ["shift", "contact"], ["contact"]), (-22, ["contact"], ["contact", "shift"])], ids=["hidden", "comes_out"])
def test_playback_a_late_shift_and_a_contact_may_differ_from_the_race_as_the_rule_says(after, race, again):
    # 効果音の数が、走行と違ってよい場合：次の回分まで2 tick 遅れる変速の、1 tick後に接触した（変速が隠れる）、22 tick前に接触した（走行では隠れ、再生では、接触の音の後に鳴る）。
    # 上の走りでは、起きていない。本物の変速のそばに、作り物の接触を置いて、起こす。
    run = copy.copy(run_of(KERBS))
    at = next(tick for tick, row in enumerate(run.rows) if row.shifted and tick % 3 == 1)
    hit = at + after
    row = run.rows[hit]
    run.rows = [*run.rows[:hit], row._replace(impact=3.0, judged=row.judged._replace(contact=True)), *run.rows[hit + 1:]]
    run.replay = dataclasses.replace(run.replay, events=(an_event(hit, 0, CONTACT, 300),))
    run.__dict__.pop("heard", None)  # 控えは、元の走りのもの
    check_effects(run)
    model, spec = AudioModel(VALUES), run.sim.spec
    real = [model.request(Sounds(spec, 4000.0, 0.0, 20.0, None, 0.0, False, 3.0 if row.judged.contact else 0.0, row.shifted)) for row in run.rows]
    near = range(at - 30, at + 10)
    assert [[effect.name for tick, effect in effects_of(frames) if tick in near] for frames in (real, [frame for _, frame in run.heard])] == [race, again]


# --- コース中央へ戻した所 ---
@functools.cache
def returned(phase: int) -> Run:
    """アカネ・ショートを走って、録ったtickから phase tick 後に、コース中央へ戻し、また走る。"""
    sim, driver = input_reference.make_sim(0, None, StartSpec("shirogane", "akane_short", input_reference.tool_options())), Driver(DriverConfig(analog=False, grip=0.72, seed=1))
    drive = Drive(sim)
    for tick in range(520):
        if tick == 360 + phase:
            drive.return_to_center()
        drive.step(driver.decide(sim))
    return Run(drive)


@pytest.mark.parametrize("phase", range(3))
def test_playback_does_not_blend_across_a_return_to_the_track(phase):
    run = returned(phase)
    (back,), cut = run.returns, (360 + phase) // 3 + 1
    before, after = run.moments[3 * cut - 1], run.moments[3 * cut]
    assert back == 360 + phase and run.sim.recoveries == 1 and before.car.gear > 1 == after.car.gear and before.car.speed > 10.0 > 2.0 > after.car.speed
    looks, rule, sounds = with_the_world(run), by_the_rule(run), sounds_with_the_world(run)
    assert (looks.over(), rule.over(), sounds.over()) == ({}, {}, {}) and looks.counts["戻す前のまま"] >= 2 and looks.counts["速さ（片側）"] > 4
    # 切れ目をまたぐ、ギアの差は、変速の音にしない。積み上げは、切れ目で、変わらない。
    assert run.heard[3 * cut][0].shifted is False and before.rolled == after.rolled
    check_effects(run)
    assert effects_by_hand(run) != []


# --- HUDと、頭の状態 ---
@functools.cache
def seven_laps() -> Run:
    """仮の周回路を、運転役で7周。3周目の始めに、コース中央へ戻し（無効の周）、6周目の始めに、60 m先へ置き直す（ライン待ちに戻る）。頭の周は、捨てられている。

    どちらも、前の周を終えてから1秒後。終えた周のラップを、HUDに出している間なので、それを消すことも見える。
    """
    sim, driver = input_reference.make_sim(), Driver(DriverConfig(analog=False, grip=0.9, seed=3))
    drive, rest = Drive(sim), 250
    while rest:
        a_second_later = drive.finished is not None and sim.tick == drive.finished.tick + 60
        if a_second_later and sim.laps.laps == 2:
            drive.return_to_center()
        elif a_second_later and sim.laps.laps == 5:
            x, z, heading = sim.track.pose_at(sim.s + 60.0)
            sim.place_car(x, z, heading, sim.car.speed)
        drive.step(driver.decide(sim))
        rest -= sim.laps.laps == 7
        assert sim.tick < 25_000
    return Run(drive)


def laps_with_the_world(run: Run) -> Gaps:
    """HUDの、周とタイムだけ。除くのは、コース中央へ戻したtickと、最後の回分のtick（後の1〜2 tickの出来事が、そこへ寄せてある）。"""
    gaps = Gaps()
    for tick in range(run.last):
        if tick not in run.returns:
            check_hud(gaps, run, tick, hud_of(run, tick))
    return gaps


def test_playback_shows_the_laps_and_the_times_of_the_run_after_the_head_was_dropped():
    run = seven_laps()
    head, kinds, rows = run.replay.head, [event.kind for event in run.replay.events], run.rows
    assert head.laps >= 1 and head.best_ms is not None and head.lap_start[0] < 0 and len(run.returns) == 1
    assert {START, LAP, VOID_LAP, RESYNC, RECOVER} <= set(kinds)
    seen = {(row.view.time_state, row.done) for row in rows}  # 無効の周は、走っている間と、終えた後の、両方
    assert seen == {(views.TIME_WAIT, False), (views.TIME_RUN, False), (views.TIME_VOID, False), (views.TIME_VOID, True), (views.TIME_DONE, True)}
    assert any(row.view.diff_ms is not None for row in rows)
    gaps = laps_with_the_world(run)
    assert gaps.over() == {} and min(gaps.counts.values()) >= 100


# --- どこから来ても同じ ---
def test_playback_the_same_time_gives_the_same_value_from_anywhere():
    # 順（続きなので、照会に、前回の区間を渡す）、逆、飛び（渡さない）。値は、完全に同じ。間隔の広い所と、狭い所と、切れ目の前後を混ぜる。
    run, rng = returned(1), random.Random(7)
    whole = 256 * run.last
    ats = {rng.randrange(whole + 1) for _ in range(1000)} | {256 * 363 + step for step in range(-1024, 1024, 8)}
    ats |= {start + 64 * step for start in rng.sample(range(whole - 3200), 30) for step in range(50)}
    ats = sorted(ats)[:2000]
    assert len(ats) == 2000
    forward, backward, jumping = Playback(run.replay, DATA), Playback(run.replay, DATA), Playback(run.replay, DATA)
    want = {at: forward.moment_at(at) for at in ats}
    assert {at: backward.moment_at(at) for at in reversed(ats)} == want
    rng.shuffle(ats)
    assert {at: jumping.moment_at(at) for at in ats} == want


class AskedCourse:
    """コースの表の代わり。照会に渡された、前回の区間を控える。"""

    def __init__(self, course) -> None:
        self.course, self.hints, self.slopes = course, [], course.slopes

    def query(self, x: float, z: float, hint):
        self.hints.append(hint)
        return self.course.query(x, z, hint)


def test_playback_asks_the_course_once_for_a_time_and_gives_the_last_place_only_nearby():
    # 続きの時刻なら、前回の区間を渡す（渡さないと、全部の点を探す。約6倍かかる）。1回分（256分の768 tick）より離れたら、渡さない。
    playback = Playback(run_of("akane_2400").replay, DATA)
    playback._track = asked = AskedCourse(playback._track)
    for at in (90_000, 90_000, 90_768, 90_000, 91_024, 89_000):
        playback.moment_at(at)
    assert [hint is None for hint in asked.hints] == [True, False, False, True, True]  # 続けて同じ時刻なら、照会しない
    playback.step()
    playback.moment()
    playback.heard()
    assert len(asked.hints) == 6  # 音と絵が、同じ時点を引いても、1回


def test_playback_reads_between_the_ticks_and_beyond_the_ends():
    run = run_of("akane_2400")
    playback, whole = Playback(run.replay, DATA), 256 * run.last
    assert playback.moment() == playback.moment_at(0) == run.moments[0]
    for at in (768 * 200 + 1, 768 * 200 + 300, 768 * 201 - 1):
        share, here, there, got = (at - 768 * 200) / 768, run.moments[600], run.moments[603], playback.moment_at(at)
        assert got.tick == at / 256
        for name in ("x", "z", "steer", "rpm", "speed", "axf", "ayf"):
            a, b = getattr(here.car, name), getattr(there.car, name)
            assert getattr(got.car, name) == pytest.approx(a + (b - a) * share, abs=1e-9), name
        assert (got.car.gear, got.command) == (here.car.gear, here.command)  # 真偽の印とギアは、次の回分のすぐ手前でも、手前の回分の値
        assert (got.turn, got.rolled) == (pytest.approx(here.turn + (there.turn - here.turn) * share), pytest.approx(here.rolled + (there.rolled - here.rolled) * share))
    # 最後の回分より先は、最後の回分の値。頭より前は、頭の回分の値。
    for at, end in ((whole + 1, -1), (whole + 5000, -1), (-900, 0)):
        assert playback.moment_at(at)._replace(tick=0.0) == run.moments[end]._replace(tick=0.0)
    playback.seek(1001)
    assert playback.moment() == Playback(run.replay, DATA).moment_at(1001 * 64)
    with pytest.raises(AttributeError):
        playback.moment().car.x = 0.0


def test_playback_uses_the_car_the_setup_and_the_course_of_the_replay():
    options = input_reference.tool_options(assist=False, transmission="MT", setup=(1, 5, 2, 4, 3, 1))
    drive = Drive(input_reference.make_sim(0, None, StartSpec("arashi", "akane_short", options)))
    for _ in range(60):
        drive.step(NEUTRAL)
    moment, sim = Playback(drive.recorder.finish(), DATA).moment(), drive.sim
    assert moment.spec == sim.spec != input_reference.make_sim(0, None, StartSpec("arashi", "akane_short", input_reference.tool_options())).spec
    assert (moment.car_id, moment.track) == ("arashi", sim.track) and moment.s == pytest.approx(sim.s, abs=0.02)


# --- 操作 ---
def made_of(events: tuple = (), count: int = 300, head: Head = NEW_HEAD) -> Replay:
    """筋書きの走りの、頭の count 回分に、作り物の出来事を付けたリプレイ。"""
    whole = run_of("akane_2400").replay
    return dataclasses.replace(whole, count=count, samples=(whole.samples[0][:14 * count],), events=events, head=head)


def an_event(tick: int, sub: int, kind: int, a: int = 0, b: int = 0) -> Event:
    return Event(tick, sub, kind, 0, a, b)


def playing(speed: int = NORMAL, pos: int = 0, paused: bool = False, replay: Replay | None = None) -> Playback:
    """決めた速さ、位置、止まっているか、の再生。"""
    playback = Playback(replay or made_of(), DATA)
    playback.seek(600)
    while playback.speed != speed:
        playback.change_speed(1 if speed > playback.speed else -1)
    if paused:
        playback.pause()
    playback.seek(pos)
    assert (playback.speed, playback.pos, playback.paused) == (speed, pos, paused)
    return playback


def state_of(playback: Playback) -> tuple:
    return playback.speed, playback.pos, playback.paused


END = 12 * 299  # made_of() の、最後の回分の再生位置


def test_playback_opens_at_the_head_at_the_normal_speed():
    made = made_of()
    playback = Playback(made, DATA)
    assert state_of(playback) == (NORMAL, 0, False) and playback.end == END and playback.heard() is None
    assert (POS_PER_TICK, SPEEDS, NORMAL) == (4, (-8, 1, 2, 4, 8, 16), 3) and playback.made is made  # 受け取ったリプレイ、そのもの
    for name in ("pos", "end", "speed", "paused", "made"):
        with pytest.raises(AttributeError):
            setattr(playback, name, 1)


@pytest.mark.parametrize("speed", range(len(SPEEDS)))
def test_playback_moves_by_its_speed_and_stops_at_the_end(speed):
    amount = SPEEDS[speed]
    playback = playing(speed, 1000)
    playback.step()
    assert state_of(playback) == (speed, 1000 + amount, False)
    # 端の手前から：端で切って、止まる。端を超えない。止まった後は、動かない。
    edge = 0 if amount < 0 else END
    playback = playing(speed, edge - amount - (1 if amount > 0 else -1))
    playback.step()
    assert abs(edge - playback.pos) == 1 and playback.paused is False
    for _ in range(3):
        playback.step()
        assert state_of(playback) == (speed, edge, True)
    # ちょうど端へ着いても、止まる。
    playback = playing(speed, edge - amount)
    playback.step()
    assert state_of(playback) == (speed, edge, True)


def test_playback_toggle_stops_only_what_runs_at_the_normal_speed():
    playback = playing(pos=500)
    playback.toggle()
    assert state_of(playback) == (NORMAL, 500, True)
    playback.step()
    assert playback.pos == 500
    playback.toggle()
    assert state_of(playback) == (NORMAL, 500, False)
    for speed in (0, 1, 2, 4, 5):  # 等速でなければ、動いていても、止まっていても、等速で動かす
        for paused in (False, True):
            playback = playing(speed, 500, paused)
            playback.toggle()
            assert state_of(playback) == (NORMAL, 500, False)
    for paused in (False, True):  # 終わりにいるときは、頭から
        playback = playing(4, END, paused)
        playback.toggle()
        assert state_of(playback) == (NORMAL, 0, False)


@pytest.mark.parametrize("speed", range(len(SPEEDS)))
def test_playback_pause_stops_it_at_any_speed_and_keeps_the_speed_and_the_place(speed):
    # 外から止める口（操作のメニューを開いた、タブが隠れた）。再生のボタン（toggle）は、等速でなければ、止めずに、等速で動かすので、代わりにならない。
    for pos in (0, 500, END):
        playback = playing(speed, pos)
        for _ in range(2):  # 2度呼んでも、同じ（動き出さない）
            playback.pause()
            assert state_of(playback) == (speed, pos, True) and playback.heard() is None
        for _ in range(3):
            playback.step()
            assert state_of(playback) == (speed, pos, True) and playback.heard() is None
        # 止めた後の操作は、ほかの止まり方と同じ：再生は、等速で（終わりからは、頭から）。速さを替えれば、隣の速さで（その先へ進める所にいれば）動く。
        playback.toggle()
        assert state_of(playback) == (NORMAL, 0 if pos == END else pos, False)
        for step in (-1, 1):
            playback, wanted = playing(speed, pos, True), max(0, min(len(SPEEDS) - 1, speed + step))
            playback.change_speed(step)
            assert state_of(playback) == (wanted, pos, pos == (0 if SPEEDS[wanted] < 0 else END))


@pytest.mark.parametrize("speed", range(len(SPEEDS)))
def test_playback_resume_goes_on_at_the_speed_it_was_stopped_at(speed):
    # 操作のメニューを閉じたときの口。再生のボタン（toggle）と違い、速さを等速へ替えず、終わりから頭へも飛ばない。
    playback = playing(speed, 1000, True)
    playback.resume()
    assert state_of(playback) == (speed, 1000, False) and playback.heard() is None
    playback.step()
    assert state_of(playback) == (speed, 1000 + SPEEDS[speed], False)
    playback.resume()  # 動いているときに呼んでも、同じ
    assert state_of(playback) == (speed, 1000 + SPEEDS[speed], False) and playback.heard() is None
    for pos in (0, END):  # 端で、その先へは進めない速さなら、止まったまま
        playback = playing(speed, pos, True)
        playback.resume()
        assert state_of(playback) == (speed, pos, pos == (0 if SPEEDS[speed] < 0 else END))


def test_playback_pause_silences_the_tick_that_was_sounding():
    # 進めた直後に止めると、音の値も無くなる（残っていると、次に進めるまで、同じ効果音を鳴らし直す）。
    playback = playing(NORMAL, 4 * 49, replay=made_of((an_event(50, 0, CONTACT, 300),)))
    playback.step()
    assert playback.heard().contact == 3.0
    playback.pause()
    assert playback.heard() is None and playback.pos == 200
    playback.toggle()
    playback.step()
    assert playback.heard().contact == 0.0  # 続きから。鳴った接触は、もう鳴らない


def test_playback_changing_the_speed_starts_it_where_it_can_go_on():
    playback = playing(pos=500)
    seen = []
    for step in (1, 1, 1, -1, -1, -1, -1, -1, -1, -1):
        playback.change_speed(step)
        seen.append(playback.speed)
    assert seen == [4, 5, 5, 4, 3, 2, 1, 0, 0, 0] and playback.paused is False  # 端で止まる（折り返さない）
    for speed in range(len(SPEEDS)):  # 途中で止まっていれば、どちらへ替えても、動く。端の速さで、さらに押して、速さが替わらなくても、動く
        for step in (-1, 1):
            playback = playing(speed, 500, True)
            playback.change_speed(step)
            assert state_of(playback) == (max(0, min(5, speed + step)), 500, False)
    # 終わりで止まった後：前へ進む速さを選んでも、止まったまま、速さだけが替わる。巻き戻しまで替えれば、それだけで動く。
    playback = playing(4, END, True)
    for speed in (3, 2, 1):
        playback.change_speed(-1)
        assert state_of(playback) == (speed, END, True)
        playback.step()
        assert playback.pos == END
    playback.change_speed(-1)
    assert state_of(playback) == (0, END, False)
    playback.step()
    assert playback.pos == END - 8
    # 頭で止まった後：巻き戻しのままなら（さらに押しても）、止まったまま。1/4 へ替えれば、動く。
    playback = playing(0, 0, True)
    playback.change_speed(-1)
    assert state_of(playback) == (0, 0, True)
    playback.change_speed(1)
    assert state_of(playback) == (1, 0, False)


def test_playback_seek_stays_inside_and_keeps_the_pause():
    for paused in (False, True):
        for speed in (NORMAL, 5):
            playback = playing(speed, 40, paused)
            for pos, want in ((700, 700), (-5, 0), (END + 1, END), (END, END), (0, 0)):
                playback.seek(pos)
                assert state_of(playback) == (speed, want, paused)


# 周の始まり（tick 30、sub 100）、ラップ（tick 200、sub 64。再生位置の、ちょうど1つ分）、無効の周（tick 400、sub 1）、ライン待ち、次の周の始まり（tick 560、sub 255）。
LAPS = (
    an_event(30, 100, START, 1), an_event(90, 0, CONTACT, 300), an_event(200, 64, LAP, 1, 2831), an_event(250, 0, RECOVER), an_event(400, 1, VOID_LAP, 2, 3329),
    an_event(500, 0, RESYNC), an_event(560, 255, START, 3),
)
HEADS = (122, 801, 1601, 2244)  # 周の頭の再生位置。切り上げ（30 × 4 ＋ 100 ÷ 64 ＝ 121.6 → 122）


@pytest.mark.parametrize("paused", [False, True])
def test_playback_jumps_to_the_heads_of_the_laps(paused):
    ahead = {0: 122, 121: 122, 122: 801, 800: 801, 801: 1601, 1601: 2244, 2243: 2244, 2244: END, END: END}
    # 前の周：いまの周の頭から0.5秒（120）以内なら、もう1つ前の頭。無ければ0。
    back = {0: 0, 100: 0, 122: 0, 242: 0, 243: 122, 801: 122, 921: 122, 922: 801, 1601: 801, 1722: 1601, 2243: 1601, 2244: 1601, 2365: 2244, END: 2244}
    for jump, table in ((Playback.lap_ahead, ahead), (Playback.lap_back, back)):
        for pos, want in table.items():
            playback = playing(NORMAL, pos, paused, made_of(LAPS))
            jump(playback)
            assert state_of(playback) == (NORMAL, want, paused), (jump.__name__, pos)


def test_playback_a_jump_while_it_stands_still_shows_the_lap_that_was_asked_for():
    # 飛んだ先で、周の出来事が、もう当たっている（切り捨てると、1つ前の周が、止めている間、出続ける）。
    playback, seen = playing(NORMAL, 0, True, made_of(LAPS)), []
    course = views.CourseMap(playback.moment().track)
    for _ in range(4):
        playback.lap_ahead()
        moment = playback.moment()
        view = views.race_view(moment, course, moment.finished, False)
        seen.append((playback.pos, view.lap, view.time_state, view.time_ms, moment.laps.history))
    assert seen == [
        (122, 1, "run", 2, ()), (801, 2, "done", 2831, ((2831, True),)), (1601, 3, "void", 3329, ((2831, True), (3329, False))),
        (2244, 3, "run", 0, ((2831, True), (3329, False))),
    ]
    playback.lap_back()
    assert playback.pos == 1601 and playback.moment().laps.laps == 2


def test_playback_applies_the_events_up_to_the_time_and_not_after_it():
    head = Head(3, 2500, ((2500, True), (2600, True)), (-40, 128), True)
    playback = Playback(made_of(LAPS, head=head), DATA)

    def seen(tick: int, sub: int) -> tuple:
        laps, finished = playback.moment_at(256 * tick + sub).laps, playback.moment_at(256 * tick + sub).finished
        return laps.laps, laps.best_ms, laps.lap_valid, None if laps.lap_start is None else round(laps.lap_start * 60 * 256), finished

    assert seen(0, 0) == (3, 2500, True, -40 * 256 + 128, None)  # 頭の状態。頭より前に終えた周は、出さない
    assert seen(30, 99) == seen(0, 0) and seen(30, 100) == (3, 2500, True, 7780, None)
    assert seen(200, 63) == seen(30, 100) and seen(200, 64) == (4, 2500, True, 51264, (201, 2831, True))  # 終えたtickは、越えた時刻を含むtickの終わり
    assert seen(249, 255) == seen(200, 64) and seen(250, 0) == (4, 2500, False, 51264, None)  # コース中央へ戻したら、消す
    assert seen(400, 1) == (5, 2500, True, 102401, (401, 3329, False)) and seen(500, 0) == (5, 2500, True, None, None)  # ライン待ちに戻っても、消す
    assert seen(560, 255) == (5, 2500, True, 143615, None)


@pytest.mark.parametrize("count", [1, 2, 20])
def test_playback_a_short_replay_can_be_operated_without_an_error(count):
    end = 12 * (count - 1)
    playback = Playback(made_of((an_event(0, 0, START, 1), an_event(3 * (count - 1), 0, CONTACT, 100)), count), DATA)
    assert playback.end == end and (count > 1 or playback.moment().car.speed == 0.0)
    operations = [
        Playback.toggle, Playback.pause, Playback.lap_back, Playback.lap_ahead, lambda made: made.change_speed(1), lambda made: made.change_speed(-1), lambda made: made.seek(5),
    ]
    rng = random.Random(count)
    for _ in range(600):
        rng.choice(operations)(playback)
        for _ in range(rng.randrange(4)):
            playback.step()
            assert 0 <= playback.pos <= end and playback.moment().tick == playback.pos / 4
            assert playback.heard() is None or type(playback.heard()) is Sounds
    playback.seek(0)
    if playback.paused or playback.speed != NORMAL:
        playback.toggle()
    assert state_of(playback) == (NORMAL, 0, False)
    for _ in range(4 * count + 4):
        playback.step()
    assert playback.pos == end and playback.paused is True


# --- 音の値 ---
def test_playback_is_heard_only_while_it_moves_on_at_the_normal_speed():
    for speed in range(len(SPEEDS)):
        playback = playing(speed, 600)
        for _ in range(12):
            playback.step()
            assert (type(playback.heard()) is Sounds) is (speed == NORMAL)
    # 飛んだ後と、操作した後は、次に進めるまで、無い。止まっている間も、無い。
    operations = (
        lambda made: made.seek(800), Playback.lap_back, Playback.lap_ahead, Playback.toggle, Playback.pause, lambda made: made.change_speed(1), lambda made: made.change_speed(-1),
    )
    for operation in operations:
        playback = playing(NORMAL, 600, replay=made_of(LAPS))
        playback.step()
        assert playback.heard() is not None
        operation(playback)
        assert playback.heard() is None
    playback = playing(NORMAL, 600)
    playback.step()
    playback.toggle()
    playback.step()
    assert playback.heard() is None
    # 端で、1 tick分は進めなかったとき。ちょうど着いたtickは、進めているので、鳴る。
    for left, sounds in ((3, False), (4, True)):
        playback = playing(NORMAL, END - left)
        playback.step()
        assert playback.paused is True and (playback.heard() is not None) is sounds
        playback.step()
        assert playback.heard() is None


def test_playback_hears_each_contact_once_and_the_fastest_of_a_tick():
    events = tuple(an_event(tick, sub, CONTACT, speed) for tick, sub, speed in ((0, 0, 900), (50, 0, 300), (100, 10, 250), (100, 200, 700), (101, 0, 400), (120, 0, 100)))
    playback, seen = Playback(made_of(events), DATA), {}
    for tick in range(1, 200):
        playback.step()
        if playback.heard().contact:
            seen[tick] = playback.heard().contact
    # 前の位置より後、いまの位置まで。頭ちょうどのものは、前の位置に当たっているので、鳴らない。
    assert seen == {50: 3.0, 101: 7.0, 120: 1.0}
    # 1 tickの途中の位置から進めても、2度は鳴らず、抜けない。
    playback = playing(NORMAL, 4 * 50 - 7, replay=made_of(events))
    assert [playback.step() or playback.heard().contact for _ in range(4)] == [0.0, 3.0, 0.0, 0.0]
