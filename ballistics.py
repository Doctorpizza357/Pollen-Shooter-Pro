import math
import random
from mathutils import Matrix, Vector


def solve_horizontal_intercept(delta_xy, rel_vel_xy, horizontal_speed):
    """Solve 2D horizontal lead direction and flight time for a moving muzzle/target."""
    if horizontal_speed <= 1e-6:
        return None
    a = rel_vel_xy.length_squared - horizontal_speed * horizontal_speed
    b = -2.0 * delta_xy.dot(rel_vel_xy)
    c = delta_xy.length_squared
    times = []
    if abs(a) < 1e-8:
        if abs(b) > 1e-8:
            times.append(-c / b)
    else:
        disc = b * b - 4.0 * a * c
        if disc >= 0.0:
            root = math.sqrt(disc)
            times.extend(((-b - root) / (2.0 * a), (-b + root) / (2.0 * a)))
    times = [t for t in times if t > 1e-6 and math.isfinite(t)]
    if not times:
        return None
    flight_time = min(times)
    lead = delta_xy - rel_vel_xy * flight_time
    if lead.length < 1e-6:
        return None
    return lead.normalized(), flight_time


def solve_speed_ballistic_intercept(delta, rel_vel, gravity, launch_speed):
    """Solve 3D moving-target intercept holding muzzle launch speed fixed."""
    if launch_speed <= 1e-6:
        return None

    def error(t):
        req_vel = (delta - rel_vel * t - gravity * (0.5 * t * t)) / t
        return req_vel.length_squared - launch_speed * launch_speed

    search_end = max(2.5, delta.length / launch_speed * 8.0 + 2.0)
    prev_t = 1e-4
    prev_err = error(prev_t)
    steps = 400
    for idx in range(1, steps + 1):
        cur_t = search_end * idx / float(steps)
        cur_err = error(cur_t)
        if prev_err > 0.0 and cur_err <= 0.0:
            low, high = prev_t, cur_t
            for _ in range(30):
                mid = 0.5 * (low + high)
                if error(mid) > 0.0:
                    low = mid
                else:
                    high = mid
            flight_time = 0.5 * (low + high)
            muzzle_vel = (
                delta - rel_vel * flight_time - gravity * (0.5 * flight_time * flight_time)
            ) / flight_time
            return muzzle_vel, flight_time
        prev_t, prev_err = cur_t, cur_err
    return None


def solve_angle_ballistic_intercept(delta, rel_vel, gravity, angle_radians):
    """Solve exact 3D moving-target intercept holding muzzle elevation angle fixed."""
    gz = gravity.z
    if gz >= -1e-6:
        return None
    tan_a = math.tan(angle_radians)

    def error(t):
        dx = delta.x - rel_vel.x * t
        dy = delta.y - rel_vel.y * t
        dz = delta.z - rel_vel.z * t - 0.5 * gz * t * t
        return dz - tan_a * math.hypot(dx, dy)

    t_min = 1e-4
    horiz_0 = math.hypot(delta.x, delta.y)
    rel_h = math.hypot(rel_vel.x, rel_vel.y)
    a_coef = -0.5 * gz
    b_coef = abs(tan_a) * rel_h + abs(rel_vel.z)
    c_coef = abs(tan_a) * horiz_0 + abs(delta.z) + 1.0
    t_max = max(3.0, (b_coef + math.sqrt(b_coef * b_coef + 4.0 * a_coef * c_coef)) / a_coef * 1.5)

    steps = 400
    prev_t = t_min
    prev_err = error(prev_t)
    for idx in range(1, steps + 1):
        cur_t = t_min + (t_max - t_min) * (idx / float(steps))
        cur_err = error(cur_t)
        if (prev_err <= 0.0 <= cur_err) or (prev_err >= 0.0 >= cur_err):
            low, high = prev_t, cur_t
            low_err = prev_err
            for _ in range(32):
                mid = 0.5 * (low + high)
                mid_err = error(mid)
                if (low_err <= 0.0 and mid_err <= 0.0) or (low_err >= 0.0 and mid_err >= 0.0):
                    low = mid
                    low_err = mid_err
                else:
                    high = mid
            flight_time = 0.5 * (low + high)
            muzzle_vel = (
                delta - rel_vel * flight_time - gravity * (0.5 * flight_time * flight_time)
            ) / flight_time
            return muzzle_vel, flight_time
        prev_t, prev_err = cur_t, cur_err
    return None


def solve_target_entry_intercept(delta, target_vel, gravity, entry_angle_degrees):
    """Solve launch velocity to reach a moving target at a desired entry angle."""
    if abs(gravity.z) <= 1e-6:
        return None

    entry_angle = math.radians(entry_angle_degrees)
    delta_xy = Vector((delta.x, delta.y))
    target_vel_xy = Vector((target_vel.x, target_vel.y))
    tan_entry = math.tan(entry_angle)

    def angle_error(flight_time):
        predicted_xy = delta_xy + target_vel_xy * flight_time
        # Compare vertical travel with the requested angle at the predicted target position.
        return (
            delta.z
            + target_vel.z * flight_time
            + 0.5 * gravity.z * flight_time * flight_time
            - tan_entry * predicted_xy.length
        )

    distance = delta.length
    gravity_scale = abs(gravity.z)
    search_end = max(
        10.0,
        math.sqrt((abs(delta.z) + abs(tan_entry) * delta_xy.length + 1.0) / gravity_scale) * 6.0,
        (abs(target_vel.z) + abs(tan_entry) * target_vel_xy.length + 1.0) / gravity_scale * 6.0,
        math.sqrt(distance / gravity_scale) * 6.0,
    )
    steps = 600
    min_time = 1e-4
    log_min = math.log(min_time)
    log_span = math.log(search_end) - log_min
    prev_time = min_time
    prev_error = angle_error(prev_time)
    flight_time = prev_time if prev_error == 0.0 else None

    for idx in range(1, steps + 1):
        if flight_time is not None:
            break
        cur_time = math.exp(log_min + log_span * idx / float(steps))
        cur_error = angle_error(cur_time)
        if cur_error == 0.0:
            flight_time = cur_time
            break
        if prev_error * cur_error < 0.0:
            # Refine the earliest valid time inside this bracket.
            low, high = prev_time, cur_time
            low_error = prev_error
            for _ in range(40):
                mid = 0.5 * (low + high)
                mid_error = angle_error(mid)
                same_sign = (
                    (low_error <= 0.0 and mid_error <= 0.0)
                    or (low_error >= 0.0 and mid_error >= 0.0)
                )
                if same_sign:
                    low = mid
                    low_error = mid_error
                else:
                    high = mid
            flight_time = 0.5 * (low + high)
            break
        prev_time, prev_error = cur_time, cur_error

    if flight_time is None:
        return None

    target_delta_xy = delta_xy + target_vel_xy * flight_time
    if target_delta_xy.length <= 1e-6:
        return None
    launch_xy = target_delta_xy / flight_time
    launch_z = delta.z / flight_time + target_vel.z - 0.5 * gravity.z * flight_time
    return Vector((launch_xy.x, launch_xy.y, launch_z)), flight_time


def apply_shot_realism(
    muzzle_vel,
    shot_index,
    speed_jitter_pct=0.0,
    angle_spread_deg=0.0,
    flywheel_droop_pct=0.0,
    seed=42,
):
    """Apply speed variation and angular spread to muzzle velocity."""
    if muzzle_vel.length < 1e-6:
        return muzzle_vel.copy()
    if speed_jitter_pct <= 0.0 and angle_spread_deg <= 0.0 and flywheel_droop_pct <= 0.0:
        return muzzle_vel.copy()

    rng = random.Random(int(seed) * 1009 + int(shot_index) * 97)
    speed = muzzle_vel.length
    direction = muzzle_vel.normalized()

    if flywheel_droop_pct > 0.0 and shot_index > 0:
        droop_factor = max(0.2, 1.0 - (flywheel_droop_pct / 100.0) * shot_index)
        speed *= droop_factor

    if speed_jitter_pct > 0.0:
        jitter = rng.uniform(-speed_jitter_pct, speed_jitter_pct) / 100.0
        speed = max(0.0, speed * (1.0 + jitter))

    if angle_spread_deg > 0.0:
        yaw = math.radians(rng.uniform(-angle_spread_deg, angle_spread_deg))
        pitch = math.radians(rng.uniform(-angle_spread_deg, angle_spread_deg))
        up = Vector((0.0, 0.0, 1.0))
        right = direction.cross(up)
        if right.length < 1e-5:
            right = Vector((1.0, 0.0, 0.0))
        else:
            right.normalize()
        rot_yaw = Matrix.Rotation(yaw, 3, up)
        rot_pitch = Matrix.Rotation(pitch, 3, right)
        direction = (rot_yaw @ rot_pitch @ direction).normalized()

    return direction * speed


def compute_telemetry(p0, v0, gravity, flight_time):
    """Compute launch speed, elevation angle, apex height, and entry angle at impact."""
    speed = v0.length
    horiz = math.hypot(v0.x, v0.y)
    launch_angle = math.degrees(math.atan2(v0.z, horiz)) if speed > 1e-6 else 0.0

    gz = gravity.z
    if gz < -1e-6 and v0.z > 0.0:
        t_apex = min(flight_time, -v0.z / gz)
    else:
        t_apex = 0.0
    apex_z = p0.z + v0.z * t_apex + 0.5 * gz * t_apex * t_apex

    v_end = v0 + gravity * flight_time
    end_horiz = math.hypot(v_end.x, v_end.y)
    entry_angle = math.degrees(math.atan2(v_end.z, end_horiz)) if v_end.length > 1e-6 else 0.0

    return {
        "speed": speed,
        "angle": launch_angle,
        "flight_time": flight_time,
        "apex": apex_z,
        "entry_angle": entry_angle,
    }


def solve_shot(
    p0,
    delta,
    robot_vel,
    target_vel,
    gravity,
    speed,
    angle_degrees,
    fps,
    aim_mode="AUTO_SPEED",
    limits=None,
    target_entry_angle_degrees=45.0,
):
    """Solve world launch velocity, status ('OK'|'WARN'|'ERROR'), telemetry, and warnings."""
    rel_vel = robot_vel - target_vel
    angle_rad = math.radians(angle_degrees)
    warnings = []
    status = "OK"
    muzzle_vel = None
    flight_time = None

    if aim_mode == "AUTO_SPEED":
        sol = solve_angle_ballistic_intercept(delta, rel_vel, gravity, angle_rad)
        if sol is not None:
            muzzle_vel, flight_time = sol
        else:
            status = "ERROR"
            warnings.append(
                "Target unreachable at %.1f deg; using manual fallback." % angle_degrees
            )
    elif aim_mode == "AUTO_ANGLE":
        sol = solve_speed_ballistic_intercept(delta, rel_vel, gravity, speed)
        if sol is not None:
            muzzle_vel, flight_time = sol
        else:
            status = "ERROR"
            warnings.append("Target unreachable at speed %.1f; using manual fallback." % speed)
    elif aim_mode == "TARGET_ENTRY":
        sol = solve_target_entry_intercept(
            delta,
            target_vel,
            gravity,
            target_entry_angle_degrees,
        )
        if sol is not None:
            world_launch_vel, flight_time = sol
            muzzle_vel = world_launch_vel - robot_vel
        else:
            status = "ERROR"
            warnings.append(
                "Target is unreachable at an entry angle of %.1f deg; using manual fallback."
                % target_entry_angle_degrees
            )

    if muzzle_vel is None:
        delta_xy = Vector((delta.x, delta.y))
        h_speed = max(0.0, speed * math.cos(angle_rad))
        v_speed = speed * math.sin(angle_rad)
        h_sol = solve_horizontal_intercept(delta_xy, Vector((rel_vel.x, rel_vel.y)), h_speed)
        if h_sol is None:
            est_speed = max(h_speed, 1.0)
            flight_time = min(max(delta_xy.length / est_speed, 1.0 / fps), 2.0)
            lead = delta_xy - Vector((rel_vel.x, rel_vel.y)) * flight_time
            if lead.length < 1e-6:
                lead = delta_xy if delta_xy.length >= 1e-6 else Vector((0.0, 1.0))
            dir_xy = lead.normalized()
            status = "ERROR"
            warnings.append("Horizontal target lead unreachable; using estimated heading.")
        else:
            dir_xy, flight_time = h_sol
        muzzle_vel = Vector((dir_xy.x * h_speed, dir_xy.y * h_speed, v_speed))

    v_world = muzzle_vel + robot_vel
    telemetry = compute_telemetry(p0, v_world, gravity, flight_time)
    muzzle_speed = muzzle_vel.length
    muzzle_angle = (
        math.degrees(math.atan2(muzzle_vel.z, math.hypot(muzzle_vel.x, muzzle_vel.y)))
        if muzzle_speed > 1e-6
        else 0.0
    )
    telemetry["muzzle_speed"] = muzzle_speed
    telemetry["muzzle_angle"] = muzzle_angle

    if limits and limits.get("enabled") and status != "ERROR":
        if muzzle_speed < limits["min_speed"] or muzzle_speed > limits["max_speed"]:
            status = "WARN"
            warnings.append(
                "Solved speed %.1f outside limits [%.1f, %.1f]."
                % (muzzle_speed, limits["min_speed"], limits["max_speed"])
            )
        if muzzle_angle < limits["min_angle"] or muzzle_angle > limits["max_angle"]:
            status = "WARN"
            warnings.append(
                "Solved angle %.1f deg outside limits [%.1f, %.1f]."
                % (muzzle_angle, limits["min_angle"], limits["max_angle"])
            )

    return v_world, muzzle_vel, flight_time, status, telemetry, warnings


def simulate_bullet_arc(p0, v0, gravity, total_time, fps, substeps=10, linear_drag=0.0):
    """Integrate ballistic arc using Bullet's symplectic Euler step and linear damping."""
    substeps = max(1, int(substeps))
    h = 1.0 / (float(fps) * substeps)
    total_substeps = max(1, int(math.ceil(total_time / h)))
    stride = max(1, total_substeps // 52)
    damping_factor = pow(max(0.0, 1.0 - float(linear_drag)), h) if linear_drag > 0.0 else 1.0

    p = p0.copy()
    v = v0.copy()
    points = [p.copy()]
    for step in range(1, total_substeps + 1):
        v += gravity * h
        if damping_factor != 1.0:
            v *= damping_factor
        p += v * h
        if step % stride == 0 or step == total_substeps:
            points.append(p.copy())
    return points