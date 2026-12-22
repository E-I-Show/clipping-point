"""車の項目の、固定の写し（テストの参照。pytest が集めるテストは、ここに無い）。

試作（spikes/vehicle/vehicle.py と spikes/assist/sim.py）のカザネと、同じ値の車の項目。段1 区切り1の時の、実物の cars.json の kazane と同じ
（その後に増えた鍵は、式の結果を変えない値）。実物の車の値は、段1 区切り2で、ここから離れた（後輪のグリップの倍率、摩擦楕円など）。段4でも動く。
式が変わっていないかを見るテスト（tests/test_vehicle.py の参照値、tests/test_ideal_line.py の理想のラップ）は、実物でなく、ここから車を作る。
値は変えない。車の項目に鍵が増えたら、ここには、式の結果を変えない値で足す。
"""
KAZANE = {
    "id": "kazane", "name": "KAZANE", "data_version": 1,
    "body": {
        "mass_kg": 960.0, "wheelbase_m": 2.27, "track_m": 1.42, "front_weight": 0.51,
        "cg_height_m": 0.46, "yaw_inertia_k": 0.95, "half_length_m": 2.1, "half_width_m": 0.85,
    },
    "steering": {"max_steer_rad": 0.55},
    "engine": {
        "power_ps": 145.0, "idle_rpm": 850.0, "redline_rpm": 7200.0, "launch_rpm": 4500.0,
        "torque_step_rpm": 25.0, "engine_brake_k": 0.18, "rpm_smooth_s": 0.06,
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
    },
    "lsd": {"lock": 0.4, "coupling_n_s_per_m": 4000.0, "preload_n": 300.0, "ramp": 0.25},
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
    "shape": {
        "height_m": 1.24, "body_top_m": 0.78, "roof_front_m": 0.42, "roof_rear_m": -1.0,
        "roof_inset_m": 0.29, "ground_clearance_m": 0.17, "tire_width_m": 0.22,
    },
}
