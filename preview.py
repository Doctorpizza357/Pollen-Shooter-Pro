import math
import bpy
from mathutils import Vector
from . import ballistics, properties, rigging

PREVIEW_COLLECTION = "Projectile Trajectory Previews"
LEGACY_PREVIEW_COLLECTIONS = ("Pollen Trajectory Previews",)
TRAIL_COLLECTION = "Projectile Renderable Trails"
LEGACY_TRAIL_COLLECTIONS = ("Pollen Renderable Trails",)
TRAJECTORY_PREFIX = "Projectile_Trajectory_Burst_"
LIVE_TRAJECTORY_NAME = "Projectile_Trajectory_Live"
LEGACY_LIVE_TRAJECTORY_NAMES = ("Pollen_Trajectory_Live",)
TRAIL_PREFIX = "Projectile_Trail_"
LEGACY_TRAIL_PREFIXES = ("Pollen_Trail_",)

_LAST_LIVE_KEY = None


def reset_live_cache():
    global _LAST_LIVE_KEY
    _LAST_LIVE_KEY = None


def get_preview_collection(scene):
    collection_names = (PREVIEW_COLLECTION,) + LEGACY_PREVIEW_COLLECTIONS
    col = next(
        (c for c in scene.collection.children if c.name.startswith(collection_names)),
        None,
    )
    if col is None:
        col = bpy.data.collections.new(PREVIEW_COLLECTION)
        scene.collection.children.link(col)
    return col


def get_trail_collection(scene):
    collection_names = (TRAIL_COLLECTION,) + LEGACY_TRAIL_COLLECTIONS
    col = next(
        (c for c in scene.collection.children if c.name.startswith(collection_names)),
        None,
    )
    if col is None:
        col = bpy.data.collections.new(TRAIL_COLLECTION)
        scene.collection.children.link(col)
    return col


def find_live_trajectory():
    for name in (LIVE_TRAJECTORY_NAME,) + LEGACY_LIVE_TRAJECTORY_NAMES:
        obj = bpy.data.objects.get(name)
        if obj is not None:
            return obj
    return None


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


def _status_color(context, status):
    prefs = properties.get_prefs(context)
    if status == "ERROR":
        return tuple(prefs.color_unreachable) if prefs else (1.0, 0.15, 0.15, 1.0)
    if status == "WARN":
        return tuple(prefs.color_warning) if prefs else (1.0, 0.55, 0.0, 1.0)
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


def delete_burst_preview(frame, scene=None):
    scene = scene or bpy.context.scene
    for obj in list(scene.objects):
        if (
            obj.get("pollen_trajectory_preview")
            and not obj.get("pollen_live_trajectory")
            and int(obj.get("pollen_burst_frame", -1)) == int(frame)
        ):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and data.bl_rna.identifier == "Curve":
                bpy.data.curves.remove(data)


def apply_preview_visibility(scene):
    settings = scene.pollen_shooter_pro
    for obj in scene.objects:
        if obj.get("pollen_live_trajectory"):
            obj.hide_viewport = not settings.show_live_preview
        elif obj.get("pollen_trajectory_preview"):
            obj.hide_viewport = not settings.show_previews


def update_burst_preview(context, burst, poses=None):
    """Build or update the color-coded 3D trajectory preview curve for a burst."""
    scene = context.scene
    settings = scene.pollen_shooter_pro
    frame = int(burst.frame)
    delete_burst_preview(frame, scene)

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

    obj = bpy.data.objects.new("%s%d" % (TRAJECTORY_PREFIX, frame), curve_data)
    col.objects.link(obj)
    obj["pollen_trajectory_preview"] = True
    obj["pollen_burst_frame"] = frame
    obj.hide_viewport = not settings.show_previews
    obj.hide_render = True
    obj.show_in_front = True
    obj.display_type = "SOLID"

    color = _status_color(context, worst_status)
    obj.color = color
    mat = _get_or_create_material("Projectile Preview %s" % worst_status, color)
    curve_data.materials.append(mat)
    return obj


def update_live_aim_preview(
    context,
    force=False,
    allow_frame_sample=False,
    depsgraph=None,
    is_rendering=False,
):
    """Update the live-aim trajectory curve and live telemetry for the current playhead frame."""
    global _LAST_LIVE_KEY
    if rigging.is_sampling():
        return
    scene = context.scene
    settings = scene.pollen_shooter_pro
    muzzle = settings.muzzle_object
    target = settings.target_object
    if muzzle is None or target is None:
        return

    cur_frame = int(scene.frame_current)
    # Pick parameters from the most recent burst at/before playhead, or global defaults
    prior = [b for b in settings.bursts if int(b.frame) <= cur_frame]
    ref_burst = max(prior, key=lambda b: int(b.frame)) if prior else None

    # Use scene settings until a burst explicitly overrides the aim mode.
    if ref_burst is not None:
        speed = float(ref_burst.speed)
        angle = float(ref_burst.angle)
        target_entry_angle = (
            float(settings.target_entry_angle)
            if ref_burst.aim_mode == "INHERIT"
            else float(ref_burst.target_entry_angle)
        )
        height = float(ref_burst.height_offset)
        drag = float(ref_burst.linear_drag)
        aim_mode = settings.aim_mode if ref_burst.aim_mode == "INHERIT" else ref_burst.aim_mode
        if ref_burst.target_override is not None:
            target = ref_burst.target_override
    else:
        speed = float(settings.default_speed)
        angle = float(settings.default_angle)
        target_entry_angle = float(settings.target_entry_angle)
        height = float(settings.default_height_offset)
        drag = float(settings.default_linear_drag)
        aim_mode = settings.aim_mode

    # Render callbacks may not safely request a new dependency graph.
    if depsgraph is None and not is_rendering:
        depsgraph = context.evaluated_depsgraph_get()
    vel_ref = rigging.find_velocity_reference(settings, muzzle)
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
    )
    fps = float(scene.render.fps) / float(scene.render.fps_base)

    prev_cached = rigging.get_cached_eval_position(scene.name, cur_frame - 1)
    next_cached = rigging.get_cached_eval_position(scene.name, cur_frame + 1)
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
        rigging.record_eval_position(scene.name, cur_frame - 1, p_vel, p_tgt)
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
        cur_frame,
        aim_mode,
        settings.use_hardware_limits,
        round(speed, 2),
        round(angle, 2),
        round(target_entry_angle, 2),
        round(height, 2),
        round(drag, 3),
        tuple(round(v, 3) for v in muzzle_world.translation),
        tuple(round(v, 3) for v in target_world.translation),
        tuple(round(v, 3) for v in robot_vel),
        tuple(round(v, 3) for v in scene.gravity),
    )
    if (
        not force
        and cache_key == _LAST_LIVE_KEY
        and find_live_trajectory() is not None
    ):
        return
    _LAST_LIVE_KEY = cache_key

    p0 = muzzle_world.translation + Vector((0.0, 0.0, height))
    delta = target_world.translation - p0
    gravity = Vector(scene.gravity)
    limits = {
        "enabled": settings.use_hardware_limits,
        "min_speed": settings.min_speed,
        "max_speed": settings.max_speed,
        "min_angle": settings.min_angle,
        "max_angle": settings.max_angle,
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
            settings.live_status = status
            settings.live_speed = telemetry["muzzle_speed"]
            settings.live_angle = telemetry["muzzle_angle"]
            settings.live_flight_time = telemetry["flight_time"]
            settings.live_apex = telemetry["apex"]
            settings.live_entry_angle = telemetry["entry_angle"]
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

    obj = find_live_trajectory()
    prefs = properties.get_prefs(context)
    live_color = tuple(prefs.color_live) if prefs else (1.0, 0.9, 0.0, 1.0)
    if status == "ERROR":
        live_color = _status_color(context, "ERROR")
    elif status == "WARN":
        live_color = _status_color(context, "WARN")

    if obj is None or obj.type != "CURVE":
        col = get_preview_collection(scene)
        curve_data = bpy.data.curves.new(LIVE_TRAJECTORY_NAME, type="CURVE")
        curve_data.dimensions = "3D"
        curve_data.resolution_u = 1
        curve_data.bevel_resolution = 2
        curve_data.use_fill_caps = True
        spline = curve_data.splines.new("POLY")
        spline.points.add(len(points) - 1)
        obj = bpy.data.objects.new(LIVE_TRAJECTORY_NAME, curve_data)
        col.objects.link(obj)
        obj["pollen_trajectory_preview"] = True
        obj["pollen_live_trajectory"] = True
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
    mat = _get_or_create_material("Projectile Live Aim Preview", live_color)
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
    poses, worst_status, _, _ = rigging.compute_burst_poses(context, scene, burst)
    if not poses:
        return 0

    delete_renderable_trails(frame, scene)

    col = get_trail_collection(scene)
    gravity = Vector(scene.gravity)
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    world = scene.rigidbody_world
    substeps = world.substeps_per_frame if world else 10
    color = _status_color(context, worst_status)
    mat = _get_or_create_material("Projectile Renderable Trail", color, strength=8.0)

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
        curve_data = bpy.data.curves.new("%s%d_%02d" % (TRAIL_PREFIX, frame, idx), type="CURVE")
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

        obj = bpy.data.objects.new("%s%d_%02d" % (TRAIL_PREFIX, frame, idx), curve_data)
        col.objects.link(obj)
        obj.hide_render = False
        obj["pollen_renderable_trail"] = True
        obj["pollen_burst_frame"] = frame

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


def delete_renderable_trails(frame=None, scene=None):
    """Remove trail curves for one burst, or all bursts when frame is None."""
    scene = scene or bpy.context.scene
    if frame is None:
        prefixes = (TRAIL_PREFIX,) + LEGACY_TRAIL_PREFIXES
    else:
        prefixes = tuple(
            "%s%d_" % (prefix, int(frame))
            for prefix in (TRAIL_PREFIX,) + LEGACY_TRAIL_PREFIXES
        )
    removed = 0
    for obj in list(bpy.data.objects):
        if obj.name.startswith(prefixes) or (
            obj.get("pollen_renderable_trail")
            and (frame is None or int(obj.get("pollen_burst_frame", -1)) == int(frame))
        ):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and data.bl_rna.identifier == "Curve":
                bpy.data.curves.remove(data)
            removed += 1
    return removed