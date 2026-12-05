import math
import bpy
from mathutils import Vector
from . import ballistics, properties, rigging

PREVIEW_COLLECTION = "Projectile Trajectory Previews"
TRAIL_COLLECTION = "Projectile Renderable Trails"
TRAJECTORY_PREFIX = "Projectile_Trajectory_Burst_"
LIVE_TRAJECTORY_NAME = "Projectile_Trajectory_Live"
TRAIL_PREFIX = "Projectile_Trail_"

_LAST_LIVE_KEYS = {}


def reset_live_cache():
    _LAST_LIVE_KEYS.clear()


def get_preview_collection(scene):
    col = next(
        (c for c in scene.collection.children if c.name.startswith(PREVIEW_COLLECTION)),
        None,
    )
    if col is None:
        col = bpy.data.collections.new(PREVIEW_COLLECTION)
        scene.collection.children.link(col)
    return col


def get_trail_collection(scene):
    col = next(
        (c for c in scene.collection.children if c.name.startswith(TRAIL_COLLECTION)),
        None,
    )
    if col is None:
        col = bpy.data.collections.new(TRAIL_COLLECTION)
        scene.collection.children.link(col)
    return col


def find_live_trajectory(robot_id=properties.DEFAULT_ROBOT_ID):
    if robot_id != properties.DEFAULT_ROBOT_ID:
        return next(
            (
                obj for obj in bpy.data.objects
                if obj.get("projectile_live_trajectory")
                and obj.get("projectile_robot_id") == robot_id
            ),
            None,
        )
    return bpy.data.objects.get(LIVE_TRAJECTORY_NAME)


def delete_robot_live_preview(scene, robot_id):
    for obj in list(scene.objects):
        if obj.get("projectile_live_trajectory") and obj.get("projectile_robot_id") == robot_id:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and data.bl_rna.identifier == "Curve":
                bpy.data.curves.remove(data)


def _get_or_create_material(mat_name, color, strength=6.0):
    mat = bpy.data.materials.get(mat_name)
    if mat is None:
        mat = bpy.data.materials.new(mat_name)
        mat.use_nodes = True
    mat.diffuse_color = color
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    emission = next((n for n in nodes if n.type == "EMISSION"), None)
    if emission is None:
        nodes.clear()
        output = nodes.new("ShaderNodeOutputMaterial")
        emission = nodes.new("ShaderNodeEmission")
        links.new(emission.outputs["Emission"], output.inputs["Surface"])
    emission.inputs["Color"].default_value = color
    emission.inputs["Strength"].default_value = strength
    return mat


def _status_color(context, status, robot_id=properties.DEFAULT_ROBOT_ID):
    prefs = properties.get_prefs(context)
    if status == "ERROR":
        return tuple(prefs.color_unreachable) if prefs else (1.0, 0.15, 0.15, 1.0)
    if status == "WARN":
        return tuple(prefs.color_warning) if prefs else (1.0, 0.55, 0.0, 1.0)
    if robot_id != properties.DEFAULT_ROBOT_ID:
        robot = properties.get_robot_profile(context.scene.projectile_shooter_pro, robot_id)
        if robot is not None:
            return tuple(robot.preview_color)
    return tuple(prefs.color_valid) if prefs else (0.0, 1.0, 1.0, 1.0)


def _estimate_radius(context, scene, paths):
    prefs = properties.get_prefs(context)
    mult = prefs.preview_radius_scale if prefs else 1.0
    max_span = 0.0
    for pts in paths:
        if len(pts) >= 2:
            span = (pts[-1] - pts[0]).length
            if span > max_span:
                max_span = span
    if max_span > 1e-4:
        base = max(0.005, min(0.6, max_span * 0.0014))
    else:
        scale = float(scene.unit_settings.scale_length) or 1.0
        base = max(0.005, 0.004 / scale)
    return base * mult


def delete_burst_preview(frame, scene=None, robot_id=None):
    scene = scene or bpy.context.scene
    for obj in list(scene.objects):
        if (
            obj.get("projectile_trajectory_preview")
            and not obj.get("projectile_live_trajectory")
            and int(obj.get("projectile_burst_frame", -1)) == int(frame)
            and (
                robot_id is None
                or obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID) == robot_id
            )
        ):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and data.bl_rna.identifier == "Curve":
                bpy.data.curves.remove(data)


def apply_preview_visibility(scene):
    settings = scene.projectile_shooter_pro
    for obj in scene.objects:
        if obj.get("projectile_live_trajectory"):
            obj.hide_viewport = not settings.show_live_preview
        elif obj.get("projectile_trajectory_preview"):
            obj.hide_viewport = not settings.show_previews


def update_burst_preview(context, burst, poses=None):
    """Build or update the color-coded 3D trajectory preview curve for a burst."""
    scene = context.scene
    settings = scene.projectile_shooter_pro
    frame = int(burst.frame)
    robot_id = burst.robot_id
    delete_burst_preview(frame, scene, robot_id)

    if poses is None:
        try:
            poses, worst_status, _, _ = rigging.compute_burst_poses(context, scene, burst)
        except RuntimeError:
            return None
    else:
        status_rank = {"OK": 0, "WARN": 1, "ERROR": 2}
        worst_status = max(
            (p["status"] for p in poses),
            key=lambda status: status_rank.get(status, 0),
            default="OK",
        )

    gravity = Vector(scene.gravity)
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    world = scene.rigidbody_world
    substeps = world.substeps_per_frame if world else 10

    paths = []
    for shot in poses:
        total_time = min(max(shot["flight_time"] * 1.15, 0.35), 3.0)
        pts = ballistics.simulate_bullet_arc(
            shot["p0"],
            shot["v_world"],
            gravity,
            total_time,
            fps,
            substeps=substeps,
            linear_drag=float(burst.linear_drag),
        )
        paths.append(pts)

    if not paths:
        return None

    col = get_preview_collection(scene)
    curve_data = bpy.data.curves.new("Projectile Trajectory %d" % frame, type="CURVE")
    curve_data.dimensions = "3D"
    curve_data.resolution_u = 1
    curve_data.bevel_depth = _estimate_radius(context, scene, paths)
    curve_data.bevel_resolution = 2
    curve_data.use_fill_caps = True

    for pts in paths:
        if len(pts) < 2:
            continue
        spline = curve_data.splines.new("POLY")
        spline.points.add(len(pts) - 1)
        for idx, pt in enumerate(pts):
            spline.points[idx].co = (pt.x, pt.y, pt.z, 1.0)

    suffix = "" if robot_id == properties.DEFAULT_ROBOT_ID else "_R%s" % robot_id[:12]
    obj = bpy.data.objects.new("%s%d%s" % (TRAJECTORY_PREFIX, frame, suffix), curve_data)
    col.objects.link(obj)
    obj["projectile_trajectory_preview"] = True
    obj["projectile_burst_frame"] = frame
    obj["projectile_robot_id"] = robot_id
    obj.hide_viewport = not settings.show_previews
    obj.hide_render = True
    obj.show_in_front = True
    obj.display_type = "SOLID"

    color = _status_color(context, worst_status, robot_id)
    obj.color = color
    mat = _get_or_create_material(
        "Projectile Preview %s %s" % (robot_id, worst_status), color
    )
    curve_data.materials.append(mat)
    return obj


def update_live_aim_preview(
    context,
    force=False,
    allow_frame_sample=False,
    depsgraph=None,
    is_rendering=False,
):
    """Update every configured robot's live trajectory and telemetry."""
    if rigging.is_sampling():
        return
    scene = context.scene
    settings = scene.projectile_shooter_pro
    robot_ids = [properties.DEFAULT_ROBOT_ID]
    robot_ids.extend(
        robot.uid
        for robot in settings.robots
        if robot.uid and robot.uid != properties.DEFAULT_ROBOT_ID
    )
    configured_robot_ids = set(robot_ids)
    for cache_scene, cache_robot_id in tuple(_LAST_LIVE_KEYS):
        if cache_scene == scene.name and cache_robot_id not in configured_robot_ids:
            del _LAST_LIVE_KEYS[(cache_scene, cache_robot_id)]

    for robot_id in robot_ids:
        _update_live_aim_preview_for_robot(
            context,
            robot_id,
            force=force,
            allow_frame_sample=allow_frame_sample,
            depsgraph=depsgraph,
            is_rendering=is_rendering,
        )


def _update_live_aim_preview_for_robot(
    context,
    robot_id,
    force=False,
    allow_frame_sample=False,
    depsgraph=None,
    is_rendering=False,
):
    """Update one robot's live-aim trajectory and telemetry."""
    scene = context.scene
    settings = scene.projectile_shooter_pro
    config = properties.get_robot_config(settings, robot_id)
    muzzle = config.muzzle_object
    target = config.target_object
    if muzzle is None or target is None:
        delete_robot_live_preview(scene, robot_id)
        _LAST_LIVE_KEYS.pop((scene.name, robot_id), None)
        return

    cur_frame = int(scene.frame_current)
    # Live aiming uses the most recent burst's explicit parameters.
    matching_bursts = [
        b for b in settings.bursts
        if b.robot_id == robot_id
    ]
    prior = [b for b in matching_bursts if int(b.frame) <= cur_frame]
    ref_burst = (
        max(prior, key=lambda b: int(b.frame))
        if prior
        else min(matching_bursts, key=lambda b: int(b.frame), default=None)
    )
    if ref_burst is None:
        delete_robot_live_preview(scene, robot_id)
        _LAST_LIVE_KEYS.pop((scene.name, robot_id), None)
        return

    speed = float(ref_burst.speed)
    angle = float(ref_burst.angle)
    target_entry_angle = float(ref_burst.target_entry_angle)
    height = float(ref_burst.height_offset)
    drag = float(ref_burst.linear_drag)
    aim_mode = ref_burst.aim_mode
    if ref_burst.target_override is not None:
        target = ref_burst.target_override

    # Render callbacks may not safely request a new dependency graph.
    if depsgraph is None and not is_rendering:
        depsgraph = context.evaluated_depsgraph_get()
    vel_ref = rigging.find_velocity_reference(config, muzzle)
    if depsgraph is None:
        muzzle_world = muzzle.matrix_world
        vel_ref_world = vel_ref.matrix_world
        target_world = target.matrix_world
    else:
        muzzle_world = muzzle.evaluated_get(depsgraph).matrix_world
        vel_ref_world = vel_ref.evaluated_get(depsgraph).matrix_world
        target_world = target.evaluated_get(depsgraph).matrix_world

    rigging.record_eval_position(
        scene.name,
        cur_frame,
        vel_ref_world.translation,
        target_world.translation,
        robot_id,
    )
    fps = float(scene.render.fps) / float(scene.render.fps_base)

    prev_cached = rigging.get_cached_eval_position(scene.name, cur_frame - 1, robot_id)
    next_cached = rigging.get_cached_eval_position(scene.name, cur_frame + 1, robot_id)
    complex_motion = (
        rigging.has_non_fcurve_motion(vel_ref)
        or rigging.has_non_fcurve_motion(target)
    )

    if prev_cached is not None:
        robot_vel = (vel_ref_world.translation - prev_cached[0]) * fps
        target_vel = (target_world.translation - prev_cached[1]) * fps
    elif complex_motion and allow_frame_sample:
        sampled = rigging.sample_world_matrices(context, (vel_ref, target), (cur_frame - 1,))
        p_vel = sampled[cur_frame - 1][vel_ref.name].translation
        p_tgt = sampled[cur_frame - 1][target.name].translation
        rigging.record_eval_position(scene.name, cur_frame - 1, p_vel, p_tgt, robot_id)
        robot_vel = (vel_ref_world.translation - p_vel) * fps
        target_vel = (target_world.translation - p_tgt) * fps
    elif complex_motion and next_cached is not None:
        robot_vel = (next_cached[0] - vel_ref_world.translation) * fps
        target_vel = (next_cached[1] - target_world.translation) * fps
    else:
        v_cur = rigging.eval_world_matrix_fcurve(vel_ref, cur_frame).translation
        v_prev = rigging.eval_world_matrix_fcurve(vel_ref, cur_frame - 1).translation
        t_cur = rigging.eval_world_matrix_fcurve(target, cur_frame).translation
        t_prev = rigging.eval_world_matrix_fcurve(target, cur_frame - 1).translation
        robot_vel = (v_cur - v_prev) * fps
        target_vel = (t_cur - t_prev) * fps

    cache_key = (
        robot_id,
        cur_frame,
        aim_mode,
        config.use_hardware_limits,
        round(config.min_speed, 2),
        round(config.max_speed, 2),
        round(config.min_angle, 2),
        round(config.max_angle, 2),
        round(speed, 2),
        round(angle, 2),
        round(target_entry_angle, 2),
        round(height, 2),
        round(drag, 3),
        tuple(round(v, 3) for v in muzzle_world.translation),
        tuple(round(v, 3) for v in target_world.translation),
        tuple(round(v, 3) for v in robot_vel),
        tuple(round(v, 3) for v in target_vel),
        tuple(round(v, 3) for v in scene.gravity),
    )
    if (
        not force
        and cache_key == _LAST_LIVE_KEYS.get((scene.name, robot_id))
        and find_live_trajectory(robot_id) is not None
    ):
        return
    _LAST_LIVE_KEYS[(scene.name, robot_id)] = cache_key

    p0 = muzzle_world.translation + Vector((0.0, 0.0, height))
    delta = target_world.translation - p0
    gravity = Vector(scene.gravity)
    limits = {
        "enabled": config.use_hardware_limits,
        "min_speed": config.min_speed,
        "max_speed": config.max_speed,
        "min_angle": config.min_angle,
        "max_angle": config.max_angle,
    }
    v_world, _muzzle_vel, flight_time, status, telemetry, _ = ballistics.solve_shot(
        p0=p0,
        delta=delta,
        robot_vel=robot_vel,
        target_vel=target_vel,
        gravity=gravity,
        speed=speed,
        angle_degrees=angle,
        fps=fps,
        aim_mode=aim_mode,
        limits=limits,
        target_entry_angle_degrees=target_entry_angle,
    )

    # Update live telemetry properties safely (skip Scene writes during background render)
    if not is_rendering:
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            config.live_status = status
            config.live_speed = telemetry["muzzle_speed"]
            config.live_angle = telemetry["muzzle_angle"]
            config.live_flight_time = telemetry["flight_time"]
            config.live_apex = telemetry["apex"]
            config.live_entry_angle = telemetry["entry_angle"]
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

    total_time = min(max(flight_time * 1.15, 0.35), 3.0)
    world = scene.rigidbody_world
    substeps = world.substeps_per_frame if world else 10
    points = ballistics.simulate_bullet_arc(
        p0,
        v_world,
        gravity,
        total_time,
        fps,
        substeps=substeps,
        linear_drag=drag,
    )

    obj = find_live_trajectory(robot_id)
    prefs = properties.get_prefs(context)
    if robot_id != properties.DEFAULT_ROBOT_ID:
        live_color = tuple(config.preview_color)
    else:
        live_color = tuple(prefs.color_live) if prefs else (1.0, 0.9, 0.0, 1.0)
    if status == "ERROR":
        live_color = _status_color(context, "ERROR")
    elif status == "WARN":
        live_color = _status_color(context, "WARN")

    if obj is None or obj.type != "CURVE":
        col = get_preview_collection(scene)
        live_name = (
            LIVE_TRAJECTORY_NAME
            if robot_id == properties.DEFAULT_ROBOT_ID
            else "%s_%s" % (LIVE_TRAJECTORY_NAME, robot_id[:12])
        )
        curve_data = bpy.data.curves.new(live_name, type="CURVE")
        curve_data.dimensions = "3D"
        curve_data.resolution_u = 1
        curve_data.bevel_resolution = 2
        curve_data.use_fill_caps = True
        spline = curve_data.splines.new("POLY")
        spline.points.add(len(points) - 1)
        obj = bpy.data.objects.new(live_name, curve_data)
        col.objects.link(obj)
        obj["projectile_trajectory_preview"] = True
        obj["projectile_live_trajectory"] = True
        obj["projectile_robot_id"] = robot_id
        obj.hide_render = True
        obj.show_in_front = True
        obj.display_type = "SOLID"
    else:
        curve_data = obj.data
        if not curve_data.splines or len(curve_data.splines[0].points) != len(points):
            curve_data.splines.clear()
            spline = curve_data.splines.new("POLY")
            spline.points.add(len(points) - 1)
        else:
            spline = curve_data.splines[0]

    obj.hide_viewport = not settings.show_live_preview
    obj.color = live_color
    mat = _get_or_create_material(
        "Projectile Live Aim Preview %s" % robot_id, live_color
    )
    if not curve_data.materials:
        curve_data.materials.append(mat)
    else:
        curve_data.materials[0] = mat

    curve_data.bevel_depth = _estimate_radius(context, scene, [points])
    world_to_object = obj.matrix_world.inverted_safe()
    for idx, pt in enumerate(points):
        local_pt = world_to_object @ pt
        spline.points[idx].co = (local_pt.x, local_pt.y, local_pt.z, 1.0)
    curve_data.update_tag()
    obj.update_tag(refresh={"DATA"})


def generate_renderable_trails(context, burst):
    """Create render-visible animated glowing trajectory curves synced to each shot's flight."""
    scene = context.scene
    frame = int(burst.frame)
    robot_id = burst.robot_id
    poses, worst_status, _, _ = rigging.compute_burst_poses(context, scene, burst)
    if not poses:
        return 0

    delete_renderable_trails(frame, scene, robot_id)

    col = get_trail_collection(scene)
    gravity = Vector(scene.gravity)
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    world = scene.rigidbody_world
    substeps = world.substeps_per_frame if world else 10
    color = _status_color(context, worst_status, robot_id)
    mat = _get_or_create_material(
        "Projectile Renderable Trail %s" % robot_id, color, strength=8.0
    )

    created = 0
    for idx, shot in enumerate(poses, 1):
        fire = shot["fire"]
        flight_time = max(0.1, shot["flight_time"])
        end_frame = fire + max(1, int(round(flight_time * fps)))
        pts = ballistics.simulate_bullet_arc(
            shot["p0"],
            shot["v_world"],
            gravity,
            flight_time,
            fps,
            substeps=substeps,
            linear_drag=float(burst.linear_drag),
        )
        suffix = "" if robot_id == properties.DEFAULT_ROBOT_ID else "_R%s" % robot_id[:12]
        trail_name = "%s%d%s_%02d" % (TRAIL_PREFIX, frame, suffix, idx)
        curve_data = bpy.data.curves.new(trail_name, type="CURVE")
        curve_data.dimensions = "3D"
        curve_data.resolution_u = 2
        curve_data.bevel_depth = _estimate_radius(context, scene, [pts]) * 1.4
        curve_data.bevel_resolution = 4
        curve_data.use_fill_caps = True
        curve_data.materials.append(mat)

        spline = curve_data.splines.new("POLY")
        spline.points.add(len(pts) - 1)
        for p_idx, pt in enumerate(pts):
            spline.points[p_idx].co = (pt.x, pt.y, pt.z, 1.0)

        obj = bpy.data.objects.new(trail_name, curve_data)
        col.objects.link(obj)
        obj.hide_render = False
        obj["projectile_renderable_trail"] = True
        obj["projectile_burst_frame"] = frame
        obj["projectile_robot_id"] = robot_id

        # Animate bevel_factor_end drawing from 0 -> 1 during flight, then fade tail out
        curve_data.bevel_factor_start = 0.0
        curve_data.bevel_factor_end = 0.0
        curve_data.keyframe_insert(data_path="bevel_factor_end", frame=fire)
        curve_data.keyframe_insert(data_path="bevel_factor_start", frame=fire)

        curve_data.bevel_factor_end = 1.0
        curve_data.keyframe_insert(data_path="bevel_factor_end", frame=end_frame)

        fade_start = fire + max(2, int((end_frame - fire) * 0.35))
        curve_data.bevel_factor_start = 0.0
        curve_data.keyframe_insert(data_path="bevel_factor_start", frame=fade_start)
        curve_data.bevel_factor_start = 1.0
        curve_data.keyframe_insert(data_path="bevel_factor_start", frame=end_frame + 6)
        created += 1

    return created


def delete_renderable_trails(frame=None, scene=None, robot_id=None):
    """Remove trail curves for one burst, or all bursts when frame is None."""
    scene = scene or bpy.context.scene
    removed = 0
    frame_prefix = "%s%d_" % (TRAIL_PREFIX, int(frame)) if frame is not None else ""
    for obj in list(bpy.data.objects):
        is_trail = obj.name.startswith(TRAIL_PREFIX) or obj.get("projectile_renderable_trail")
        frame_matches = (
            frame is None
            or int(obj.get("projectile_burst_frame", -1)) == int(frame)
            or obj.name.startswith(frame_prefix)
        )
        if (
            is_trail
            and frame_matches
            and (
                robot_id is None
                or obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID) == robot_id
            )
        ):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and data.bl_rna.identifier == "Curve":
                bpy.data.curves.remove(data)
            removed += 1
    return removed