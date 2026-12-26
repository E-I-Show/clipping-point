"""車の項目の、固定の写し（テストの参照。pytest が集めるテストは、ここに無い）。

試作（spikes/vehicle/vehicle.py と spikes/assist/sim.py）のカザネ、シロガネ、アラシと、同じ値の車の項目。カザネは、段1 区切り1の時の、実物の
cars.json の kazane と同じ（その後に増えた鍵は、式の結果を変えない値）。実物の車の値は、段1 区切り2で、ここから離れた（後輪のグリップの倍率、
摩擦楕円など）。段4でも動く。
式が変わっていないかを見るテスト（tests/test_vehicle.py の参照値、tests/test_ideal_line.py の理想のラップ）は、実物でなく、ここから車を作る。
3台で、式の枝が全部通る：カザネは後輪駆動、シロガネはターボ、アラシは前輪も駆動する（4WD）。
値は変えない。車の項目に鍵が増えたら、ここには、式の結果を変えない値で足す（シロガネとアラシは、カザネから作るので、付いて増える）。
"""
import copy

KAZANE = {
    "id": "kazane", "name": "KAZANE", "data_version": 1,
    "body": {
        "mass_kg": 960.0, "wheelbase_m": 2.27, "track_m": 1.42, "front_weight": 0.51,
        "cg_height_m": 0.46, "yaw_inertia_k": 0.95, "half_length_m": 2.1, "half_width_m": 0.85,
    },
    "steering": {"max_steer_rad": 0.55},
    "engine": {
        "power_ps": 145.0, "idle_rpm": 850.0, "redline_rpm": 7200.0, "launch_rpm": 4500.0,
        "torque_step_rpm": 25.0, "engine_brake_k": 0.18, "coast_brake_k": 0.0, "coast_brake_max_g": 0.05, "coast_pedal": 0.3,
        "rpm_smooth_s": 0.06,  # 惰行の上乗せ（coast_）は、係数が0なら、足さない
        "torque_curve": [
            {"rpm": 1000.0, "ratio": 0.72}, {"rpm": 2500.0, "ratio": 0.88}, {"rpm": 4500.0, "ratio": 1.0},
            {"rpm": 5500.0, "ratio": 0.98}, {"rpm": 6500.0, "ratio": 0.9}, {"rpm": 7200.0, "ratio": 0.78},
        ],
        "turbo": {"base": 1.0, "lag_up_s": 0.5, "lag_down_s": 0.3, "spool_low_rpm": 2000.0, "spool_high_rpm": 4000.0},  # base が1なら、効かない
    },
    "drivetrain": {
        "front_drive": 0.0, "gears": [3.136, 1.888, 1.33, 1.0, 0.86], "reverse_gear": 3.0, "final_gear": 4.3,
        "efficiency": 0.9, "wheel_radius_m": 0.29, "shift_up_rpm": 7000.0,
        "shift_down_k": 0.75, "shift_down_first_k": 0.55, "shift_ticks": 13,  # 試作の0.2秒は、残りを小数で減らすので、13 tickかかる
        "shift_cue_k": 0.93,  # 表示だけの値（走りの式は読まない）
    },
    "lsd": {"lock": 0.4, "coupling_n_s_per_m": 4000.0, "preload_n": 300.0, "ramp": 0.25, "drive_use_k": 1.0},  # 倍率が1なら、アシストの許容は変わらない
    "pace": {"lateral_g": 0.91, "brake_g": 0.92, "traction_g": 0.5},
    "tires": {
        "mu": 1.0, "grip_front": 1.0, "grip_rear": 1.0, "peak_slip_rad": 0.1308996938995747,
        "curve_c": 1.4, "ellipse_k": 0.94, "spin_k": 4.0, "slide_force": 0.85,
        "slide_full_inv": 2.0, "load_k": 0.15, "rolling_resistance": 0.014, "low_speed_reg_m_s": 0.5,
    },
    "suspension": {"load_transfer_s": 0.14, "roll_front": 0.53, "bump_loss": 0.2},
    "brakes": {"force_g": 1.25, "front_share": 0.7326431718061674},
    "aero": {"drag_area_m2": 0.62, "lift_area_m2": 0.3, "front_share": 0.42},
    "rest": {"speed_m_s": 0.01, "yaw_rate_rad_s": 0.01},
    "outputs": {"slip_min_speed_m_s": 0.3, "slip_speed_floor_m_s": 1.0, "limit_min_speed_m_s": 1.0, "yaw_ref_min_speed_m_s": 3.0},
    # セッティングの段階の値。実物のカザネと同じ値（標準の組では、読まれない。写しの車は、いつも標準で走る）。
    "setup": {
        "gear_ratio": {"final_gear_k": [1.12, 1.06, 1.0, 0.95, 0.91], "efficiency_k": [1.06, 1.03, 1.0, 0.99, 0.98]},
        "wing": {"lift_area_k": [0.4, 0.7, 1.0, 1.6, 2.4], "drag_area_add_m2": [-0.12, -0.06, 0.0, 0.06, 0.12], "front_share_add": [0.06, 0.03, 0.0, -0.03, -0.06]},
        "suspension": {
            "load_transfer_s": [0.2, 0.17, 0.14, 0.11, 0.08], "peak_slip_k": [1.12, 1.06, 1.0, 0.94, 0.88],
            "mu_k": [0.98, 0.99, 1.0, 1.01, 1.02], "bump_loss": [0.1, 0.15, 0.2, 0.22, 0.24],
        },
        "brake_balance": {"front_share_add": [0.06, 0.03, 0.0, -0.03, -0.06]},
        "traction": {"lock": [0.1, 0.25, 0.4, 0.6, 0.8], "transfer_k": [0.75, 0.88, 1.0, 0.95, 0.9], "drive_use_k": [0.86, 0.93, 1.0, 1.0, 1.05]},
        "steering": {"rate_k": [0.7, 1.0, 1.4]},
    },
    # 形と、見た目の揺れの値（描画用）。実物のカザネと同じ値。シロガネとアラシの写しも、これを持つ（どれも、走りの式は読まない）。
    "shape": {
        "height_m": 1.24, "ground_clearance_m": 0.17, "sill_y_m": 0.4, "tire_width_m": 0.22, "paint": "red", "wing": False,
        "pitch_deg_per_g": 1.5, "roll_deg_per_g": 2.0, "pitch_max_deg": 2.0, "roll_max_deg": 3.0,
        "sections": [
            {"x_m": -2.1, "sill_half_m": 0.655, "belt_y_m": 0.6, "belt_half_m": 0.655, "top_y_m": 0.7, "top_half_m": 0.543},
            {"x_m": -1.95, "sill_half_m": 0.786, "belt_y_m": 0.7, "belt_half_m": 0.786, "top_y_m": 0.82, "top_half_m": 0.618},
            {"x_m": -1.3, "sill_half_m": 0.805, "belt_y_m": 0.76, "belt_half_m": 0.805, "top_y_m": 0.86, "top_half_m": 0.637},
            {"x_m": -0.7, "sill_half_m": 0.805, "belt_y_m": 0.78, "belt_half_m": 0.805, "top_y_m": 1.22, "top_half_m": 0.524},
            {"x_m": 0.05, "sill_half_m": 0.805, "belt_y_m": 0.78, "belt_half_m": 0.805, "top_y_m": 1.24, "top_half_m": 0.534},
            {"x_m": 0.8, "sill_half_m": 0.805, "belt_y_m": 0.76, "belt_half_m": 0.805, "top_y_m": 0.8, "top_half_m": 0.655},
            {"x_m": 1.65, "sill_half_m": 0.786, "belt_y_m": 0.68, "belt_half_m": 0.786, "top_y_m": 0.7, "top_half_m": 0.637},
            {"x_m": 2.0, "sill_half_m": 0.749, "belt_y_m": 0.58, "belt_half_m": 0.749, "top_y_m": 0.62, "top_half_m": 0.58},
            {"x_m": 2.1, "sill_half_m": 0.655, "belt_y_m": 0.5, "belt_half_m": 0.655, "top_y_m": 0.52, "top_half_m": 0.524},
        ],
    },
}


def _like_kazane(ident: str, **groups) -> dict:
    """カザネの写しを元に、id と、組ごとの値を差し替えた項目。書いていない値は、カザネと同じ（試作の車どうしで、同じ値）。"""
    entry = copy.deepcopy(KAZANE)
    entry["id"], entry["name"] = ident, ident.upper()
    for group, values in groups.items():
        assert set(values) <= set(entry[group]), (ident, group)  # 鍵の名の打ち間違いを、黙って通さない
        entry[group].update(values)
    return entry


def _curve(*points) -> list:
    return [{"rpm": rpm, "ratio": ratio} for rpm, ratio in points]


SHIROGANE = _like_kazane(
    "shirogane",
    body={"mass_kg": 1340.0, "wheelbase_m": 2.67, "track_m": 1.49, "front_weight": 0.54, "cg_height_m": 0.5, "yaw_inertia_k": 1.0},
    engine={
        "power_ps": 280.0, "idle_rpm": 850.0, "redline_rpm": 7200.0, "launch_rpm": 4500.0,
        "torque_curve": _curve((1000.0, 0.45), (2000.0, 0.7), (3200.0, 1.0), (4800.0, 1.0), (6400.0, 0.86), (7200.0, 0.72)),
        "turbo": {"base": 0.55, "lag_up_s": 0.55, "lag_down_s": 0.3, "spool_low_rpm": 2200.0, "spool_high_rpm": 3800.0},
    },
    drivetrain={"gears": [3.214, 1.925, 1.302, 1.0, 0.817], "final_gear": 4.111, "efficiency": 0.89, "wheel_radius_m": 0.317, "shift_up_rpm": 6900.0},
    tires={"mu": 1.05, "grip_rear": 1.02},
    suspension={"roll_front": 0.57},
    brakes={"force_g": 1.3, "front_share": 0.54 + 0.5 / 2.67 + 0.02},
    aero={"drag_area_m2": 0.68, "lift_area_m2": 0.45},
)
ARASHI = _like_kazane(
    "arashi",
    body={"mass_kg": 1390.0, "wheelbase_m": 2.51, "track_m": 1.51, "front_weight": 0.59, "cg_height_m": 0.52, "yaw_inertia_k": 1.0},
    engine={
        "power_ps": 280.0, "idle_rpm": 900.0, "redline_rpm": 7200.0, "launch_rpm": 5500.0,
        "torque_curve": _curve((1000.0, 0.4), (2000.0, 0.62), (3000.0, 1.0), (5000.0, 0.97), (6500.0, 0.82), (7200.0, 0.68)),
        "turbo": {"base": 0.5, "lag_up_s": 0.65, "lag_down_s": 0.3, "spool_low_rpm": 2500.0, "spool_high_rpm": 4000.0},
    },
    drivetrain={
        "front_drive": 0.4, "gears": [2.785, 1.95, 1.407, 1.031, 0.761], "final_gear": 4.529, "efficiency": 0.86, "wheel_radius_m": 0.315, "shift_up_rpm": 6900.0,
    },
    tires={"mu": 1.05},
    suspension={"roll_front": 0.62},
    brakes={"force_g": 1.3, "front_share": 0.59 + 0.52 / 2.51 + 0.02},
    aero={"drag_area_m2": 0.74, "lift_area_m2": 0.45},
)
