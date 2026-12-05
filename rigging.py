import hashlib
import math
import bpy
from mathutils import Matrix, Vector
from . import ballistics, properties

LEAD_TARGET_NAME = "Projectile_Lead_Target"
DEFAULT_MUZZLE_NAME = "Projectile_Muzzle"
DEFAULT_TARGET_NAME = "Projectile_Target"
DEFAULT_PROJECTILE_NAME = "Projectile_Template"

_IS_SAMPLING = False
_EVAL_POS_CACHE = {}


def _first_object_by_prefixes(prefixes, mesh_only=False, exclude=()):
    for prefix in prefixes:
        exact = bpy.data.objects.get(prefix)
        if exact is not None and exact.name not in exclude and (not mesh_only or exact.type == "MESH"):
            return exact
    for obj in bpy.data.objects:
        if obj.name not in exclude and (not mesh_only or obj.type == "MESH") and obj.name.startswith(prefixes):
            return obj
    return None


def is_lead_target(obj):
    return obj is not None and (
        obj.get("projectile_robot_lead_target") is not None
        or obj.name == LEAD_TARGET_NAME
    )


def find_lead_target(robot_id=properties.DEFAULT_ROBOT_ID):
    if robot_id != properties.DEFAULT_ROBOT_ID:
        return next(
            (
                obj for obj in bpy.data.objects
                if obj.get("projectile_robot_lead_target") == robot_id
            ),
            None,
        )
    return bpy.data.objects.get(LEAD_TARGET_NAME)


def ensure_default_muzzle(scene, settings):
    """Auto-assign or create a visible projectile muzzle empty if none is set."""
    if settings.muzzle_object is not None:
        if settings.muzzle_object.name not in scene.objects:
            scene.collection.objects.link(settings.muzzle_object)
        return settings.muzzle_object

    muzzle = _first_object_by_prefixes(
        ("Muzzle_emitter", "Muzzle_e", "Muzzle", DEFAULT_MUZZLE_NAME),
        exclude=(
            LEAD_TARGET_NAME,
            DEFAULT_TARGET_NAME,
            DEFAULT_PROJECTILE_NAME,
        ),
    )
    if muzzle is None:
        muzzle = bpy.data.objects.get(DEFAULT_MUZZLE_NAME)
        if muzzle is None:
            muzzle = bpy.data.objects.new(DEFAULT_MUZZLE_NAME, None)
            muzzle.empty_display_type = "SINGLE_ARROW"
            muzzle.empty_display_size = 0.65
            muzzle.show_in_front = True
            muzzle.location = Vector((0.0, 0.0, 0.5))
    if muzzle.name not in scene.objects:
        scene.collection.objects.link(muzzle)

    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        settings.muzzle_object = muzzle
    finally:
        properties.SUPPRESS_UPDATES = prev_sup
    return muzzle


def ensure_default_hood(scene, settings):
    """Assign the named Shooter Hood when no hood object is selected."""
    hood = settings.hood_object or bpy.data.objects.get("Shooter Hood")
    if hood is None:
        return None
    if hood.name not in scene.objects:
        scene.collection.objects.link(hood)
    if settings.hood_object is None:
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            settings.hood_object = hood
        finally:
            properties.SUPPRESS_UPDATES = prev_sup
    return hood


def ensure_default_target(scene, settings):
    """Auto-assign or create a real movable target empty."""
    if settings.target_object is not None and not is_lead_target(settings.target_object):
        if settings.target_object.name not in scene.objects:
            scene.collection.objects.link(settings.target_object)
        return settings.target_object

    target = _first_object_by_prefixes(
        ("Target", "Hive", "Goal", DEFAULT_TARGET_NAME),
        exclude=(LEAD_TARGET_NAME,),
    )
    if target is None:
        target = bpy.data.objects.get(DEFAULT_TARGET_NAME)
        if target is None:
            target = bpy.data.objects.new(DEFAULT_TARGET_NAME, None)
            target.empty_display_type = "PLAIN_AXES"
            target.empty_display_size = 0.75
            target.show_in_front = True
            muzzle = settings.muzzle_object or _first_object_by_prefixes(
                ("Muzzle_emitter", "Muzzle_e", "Muzzle", DEFAULT_MUZZLE_NAME)
            )
            if muzzle is not None:
                target.location = muzzle.matrix_world.translation + Vector((0.0, 4.0, 1.5))
            else:
                target.location = Vector((0.0, 4.0, 1.5))
    if target.name not in scene.objects:
        scene.collection.objects.link(target)

    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        settings.target_object = target
    finally:
        properties.SUPPRESS_UPDATES = prev_sup
    return target


def ensure_default_projectile(scene, settings):
    """Auto-create a default UV sphere mesh if no projectile mesh exists in a blank scene."""
    if settings.projectile_object is not None and settings.projectile_object.type == "MESH":
        return settings.projectile_object

    proj = _first_object_by_prefixes(
        (
            "Projectile",
            "Fuel_Projectile",
            "Artifact_Projectile",
            "Projectile.001",
            "Projectile_ball",
            DEFAULT_PROJECTILE_NAME,
            "Sphere",
        ),
        mesh_only=True,
        exclude=(
            LEAD_TARGET_NAME,
            DEFAULT_TARGET_NAME,
            DEFAULT_MUZZLE_NAME,
        ),
    )
    if proj is None:
        import bmesh
        mesh = bpy.data.meshes.new(DEFAULT_PROJECTILE_NAME)
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=0.12)
        bm.to_mesh(mesh)
        bm.free()
        proj = bpy.data.objects.new(DEFAULT_PROJECTILE_NAME, mesh)
        proj.hide_viewport = True
        proj.hide_render = True
        scene.collection.objects.link(proj)

    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        settings.projectile_object = proj
    finally:
        properties.SUPPRESS_UPDATES = prev_sup
    return proj


def initialize_shooter_scene(context):
    """One-click setup creating Muzzle, Target, Projectile, Lead Target, and Rigid Body World."""
    from . import physics
    scene = context.scene
    settings = scene.projectile_shooter_pro
    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        if settings.gn_object is None:
            settings.gn_object = bpy.data.objects.get("Ball_sim")
    finally:
        properties.SUPPRESS_UPDATES = prev_sup

    muzzle = ensure_default_muzzle(scene, settings)
    target = ensure_default_target(scene, settings)
    proj = ensure_default_projectile(scene, settings)
    get_or_create_lead_target(scene)
    physics.ensure_rigidbody_world(context)
    return muzzle, target, proj


def resolve_scene_objects(scene):
    """Auto-populate missing Muzzle, Target, and Projectile references without nagging."""
    settings = scene.projectile_shooter_pro
    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        if settings.gn_object is None:
            settings.gn_object = bpy.data.objects.get("Ball_sim")
    finally:
        properties.SUPPRESS_UPDATES = prev_sup
    ensure_default_hood(scene, settings)
    ensure_default_muzzle(scene, settings)
    ensure_default_target(scene, settings)
    ensure_default_projectile(scene, settings)


def is_sampling():
    return _IS_SAMPLING


def clear_eval_cache():
    _EVAL_POS_CACHE.clear()


def action_curves(id_data):
    """Yield all F-Curves for an ID datablock across Blender 4.x and 5.x slotted actions."""
    animation = getattr(id_data, "animation_data", None)
    action = animation.action if animation else None
    if action is None:
        return
    if hasattr(action, "layers") and animation.action_slot:
        for layer in action.layers:
            for strip in layer.strips:
                try:
                    bag = strip.channelbag(animation.action_slot)
                except (TypeError, RuntimeError):
                    bag = None
                if bag:
                    for curve in bag.fcurves:
                        yield curve
    else:
        for curve in action.fcurves:
            yield curve


def find_velocity_reference(settings, muzzle):
    """Return user-chosen chassis/velocity ref, or auto-detect the highest Track-constrained turret pivot."""
    if settings.velocity_ref_object is not None:
        return settings.velocity_ref_object
    track_types = {"TRACK_TO", "DAMPED_TRACK", "LOCKED_TRACK"}
    best = None
    cur = muzzle
    while cur is not None:
        if any(c.type in track_types for c in cur.constraints):
            best = cur
        cur = cur.parent
    return best if best is not None else muzzle


def _find_animated_velocity_reference(muzzle):
    track_types = {"TRACK_TO", "DAMPED_TRACK", "LOCKED_TRACK"}
    cur = muzzle.parent
    while cur is not None:
        if not any(constraint.type in track_types for constraint in cur.constraints):
            has_location_animation = any(
                curve.data_path == "location"
                for curve in action_curves(cur)
            )
            if has_location_animation or has_non_fcurve_motion(cur):
                return cur
        cur = cur.parent
    return None


def has_non_fcurve_motion(obj):
    """Return True if an object or ancestor uses constraints, drivers, NLA, or armature parenting."""
    cur = obj
    while cur is not None:
        if cur.constraints:
            return True
        if cur.parent_type in ("BONE", "VERTEX", "VERTEX_3"):
            return True
        anim = cur.animation_data
        if anim and (anim.drivers or anim.nla_tracks):
            return True
        cur = cur.parent
    return False


def eval_world_matrix_fcurve(obj, frame):
    """Fast world-matrix evaluation walking parent F-Curves without changing scene frame."""
    chain = []
    cur = obj
    while cur is not None:
        chain.append(cur)
        cur = cur.parent
    chain.reverse()

    world = Matrix.Identity(4)
    for item in chain:
        loc = item.location.copy()
        rot_eul = item.rotation_euler.copy()
        rot_quat = item.rotation_quaternion.copy()
        scale = item.scale.copy()
        for fc in action_curves(item):
            val = fc.evaluate(frame)
            dp = fc.data_path
            idx = fc.array_index
            if dp == "location" and 0 <= idx < 3:
                loc[idx] = val
            elif dp == "rotation_euler" and 0 <= idx < 3:
                rot_eul[idx] = val
            elif dp == "rotation_quaternion" and 0 <= idx < 4:
                rot_quat[idx] = val
            elif dp == "scale" and 0 <= idx < 3:
                scale[idx] = val
        if item.rotation_mode == "QUATERNION":
            rot_m = rot_quat.to_matrix().to_4x4()
        else:
            rot_m = rot_eul.to_matrix().to_4x4()
        local_m = Matrix.Translation(loc) @ rot_m @ Matrix.Diagonal((scale.x, scale.y, scale.z, 1.0))
        if item.parent is not None:
            local_m = item.matrix_parent_inverse @ local_m
        world = world @ local_m
    return world


def sample_world_matrices(context, objects, frames):
    """Sample exact evaluated world matrices at given frames with rigid body stepping paused."""
    global _IS_SAMPLING
    scene = context.scene
    unique_objs = []
    seen = set()
    for obj in objects:
        if obj is not None and obj.name not in seen:
            unique_objs.append(obj)
            seen.add(obj.name)

    unique_frames = sorted(set(int(f) for f in frames))
    results = {f: {} for f in unique_frames}
    if not unique_frames or not unique_objs:
        return results

    if not any(has_non_fcurve_motion(obj) for obj in unique_objs):
        for f in unique_frames:
            for obj in unique_objs:
                results[f][obj.name] = eval_world_matrix_fcurve(obj, f)
        return results

    orig_frame = scene.frame_current
    orig_subframe = scene.frame_subframe
    world = scene.rigidbody_world
    orig_rb_enabled = world.enabled if world else False
    prev_sampling = _IS_SAMPLING
    _IS_SAMPLING = True
    try:
        if world:
            world.enabled = False
        for f in unique_frames:
            scene.frame_set(f)
            depsgraph = context.evaluated_depsgraph_get()
            for obj in unique_objs:
                results[f][obj.name] = obj.evaluated_get(depsgraph).matrix_world.copy()
    finally:
        scene.frame_set(orig_frame, subframe=orig_subframe)
        if world:
            world.enabled = orig_rb_enabled
        _IS_SAMPLING = prev_sampling
    return results


def compute_burst_poses(context, scene, burst):
    """Compute per-shot launch poses, telemetry, status, warnings, and pose signature for a burst."""
    settings = scene.projectile_shooter_pro
    robot_id = burst.robot_id
    config = properties.get_robot_config(settings, robot_id)
    if robot_id == properties.DEFAULT_ROBOT_ID:
        resolve_scene_objects(scene)
    muzzle = config.muzzle_object
    target = burst.target_override or config.target_object
    if muzzle is None or target is None:
        if robot_id == properties.DEFAULT_ROBOT_ID:
            raise RuntimeError("Click Initialize Shooter Scene first.")
        raise RuntimeError("Assign a muzzle and target to robot '%s'." % config.name)

    vel_ref = find_velocity_reference(config, muzzle)
    animated_vel_ref = _find_animated_velocity_reference(muzzle)
    if animated_vel_ref is vel_ref:
        animated_vel_ref = None
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    gravity = Vector(scene.gravity)
    aim_mode = burst.aim_mode
    target_entry_angle = float(burst.target_entry_angle)
    limits = {
        "enabled": config.use_hardware_limits,
        "min_speed": config.min_speed,
        "max_speed": config.max_speed,
        "min_angle": config.min_angle,
        "max_angle": config.max_angle,
    }

    first_fire = int(burst.frame)
    spacing = max(1, int(burst.spacing))
    requested_count = max(1, int(burst.shot_count))
    max_count_in_scene = max(0, (int(scene.frame_end) - first_fire) // spacing + 1)
    shot_count = min(requested_count, max_count_in_scene)
    fire_frames = [first_fire + i * spacing for i in range(shot_count)]
    sample_frames = []
    for f in fire_frames:
        sample_frames.append(f - 1)
        sample_frames.append(f)

    sampled = sample_world_matrices(
        context,
        (muzzle, vel_ref, animated_vel_ref, target),
        sample_frames,
    )
    poses = []
    warnings = []
    worst_status = "OK"
    if shot_count < requested_count:
        warnings.append(
            "Shot count limited to %d by scene end frame %d and spacing %d."
            % (shot_count, int(scene.frame_end), spacing)
        )
        worst_status = "WARN"
    status_rank = {"OK": 0, "WARN": 1, "ERROR": 2}
    sig_parts = []

    for shot_idx, fire in enumerate(fire_frames):
        muzzle_mat = sampled[fire][muzzle.name]
        vel_now = sampled[fire][vel_ref.name].translation
        vel_prev = sampled[fire - 1][vel_ref.name].translation
        target_now = sampled[fire][target.name].translation
        target_prev = sampled[fire - 1][target.name].translation

        robot_vel = (vel_now - vel_prev) * fps
        if animated_vel_ref is not None:
            fallback_vel_now = sampled[fire][animated_vel_ref.name].translation
            fallback_vel_prev = sampled[fire - 1][animated_vel_ref.name].translation
            fallback_robot_vel = (fallback_vel_now - fallback_vel_prev) * fps
            if robot_vel.length < 1e-4 and fallback_robot_vel.length >= 1e-4:
                robot_vel = fallback_robot_vel
                warnings.append(
                    "Velocity reference '%s' did not move for this shot; using moving parent '%s' "
                    "for shot compensation."
                    % (vel_ref.name, animated_vel_ref.name)
                )
        target_vel = (target_now - target_prev) * fps
        p0 = muzzle_mat.translation + Vector((0.0, 0.0, float(burst.height_offset)))
        delta = target_now - p0

        v_world, muzzle_vel, flight_time, status, telemetry, shot_warnings = ballistics.solve_shot(
            p0=p0,
            delta=delta,
            robot_vel=robot_vel,
            target_vel=target_vel,
            gravity=gravity,
            speed=float(burst.speed),
            angle_degrees=float(burst.angle),
            fps=fps,
            aim_mode=aim_mode,
            limits=limits,
            target_entry_angle_degrees=target_entry_angle,
        )

        # Apply optional realism (droop, jitter, spread) to muzzle velocity
        varied_muzzle = ballistics.apply_shot_realism(
            muzzle_vel,
            shot_index=shot_idx,
            speed_jitter_pct=float(burst.speed_jitter_pct),
            angle_spread_deg=float(burst.angle_spread_deg),
            flywheel_droop_pct=float(burst.flywheel_droop_pct),
            seed=int(burst.random_seed),
        )
        v_world_final = varied_muzzle + robot_vel

        if status_rank[status] > status_rank[worst_status]:
            worst_status = status
        warnings.extend(shot_warnings)
        poses.append({
            "fire": fire,
            "p0": p0.copy(),
            "v_world": v_world_final.copy(),
            "muzzle_vel": varied_muzzle.copy(),
            "robot_vel": robot_vel.copy(),
            "target_pos": target_now.copy(),
            "flight_time": flight_time,
            "status": status,
            "telemetry": telemetry,
        })
        sig_parts.append(
            "%.3f,%.3f,%.3f|%.3f,%.3f,%.3f|%.3f,%.3f,%.3f"
            % (p0.x, p0.y, p0.z, robot_vel.x, robot_vel.y, robot_vel.z, target_now.x, target_now.y, target_now.z)
        )

    signature = hashlib.md5(";".join(sig_parts).encode("utf-8")).hexdigest()[:12]
    return poses, worst_status, list(dict.fromkeys(warnings)), signature


def get_or_create_lead_target(scene, robot_id=properties.DEFAULT_ROBOT_ID):
    """Return an existing lead target or create a new generic one."""
    from . import preview
    empty = find_lead_target(robot_id)
    if empty is None:
        name = (
            LEAD_TARGET_NAME
            if robot_id == properties.DEFAULT_ROBOT_ID
            else "%s_%s" % (LEAD_TARGET_NAME, robot_id)
        )
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "SPHERE"
        empty.empty_display_size = 0.25
        empty.show_in_front = True
        empty.hide_render = True
        if robot_id != properties.DEFAULT_ROBOT_ID:
            empty["projectile_robot_lead_target"] = robot_id
        col = preview.get_preview_collection(scene)
        col.objects.link(empty)
    return empty


def sync_lead_target(context, scene, robot_id=None):
    """Keyframe the lead target smoothly across bursts with anti-flip clamping."""
    settings = scene.projectile_shooter_pro
    if robot_id is None:
        robot_ids = {burst.robot_id for burst in settings.bursts}
        for item_robot_id in robot_ids:
            if (
                item_robot_id != properties.DEFAULT_ROBOT_ID
                and properties.get_robot_profile(settings, item_robot_id) is None
            ):
                continue
            sync_lead_target(context, scene, item_robot_id)
        return
    if not settings.sync_lead_target:
        return
    config = properties.get_robot_config(settings, robot_id)
    if robot_id == properties.DEFAULT_ROBOT_ID:
        resolve_scene_objects(scene)
    muzzle = config.muzzle_object
    default_target = config.target_object
    if muzzle is None or default_target is None or is_lead_target(default_target):
        return

    prefs = properties.get_prefs(context)
    blend_frames = prefs.lead_blend_frames if prefs else 6
    max_lead_rad = math.radians(prefs.lead_max_angle if prefs else 75.0)

    empty = config.lead_target_object if robot_id != properties.DEFAULT_ROBOT_ID else None
    if empty is None:
        empty = get_or_create_lead_target(scene, robot_id)
        if robot_id != properties.DEFAULT_ROBOT_ID:
            prev_sup = properties.SUPPRESS_UPDATES
            properties.SUPPRESS_UPDATES = True
            try:
                config.lead_target_object = empty
            finally:
                properties.SUPPRESS_UPDATES = prev_sup
    if empty.animation_data:
        old_action = empty.animation_data.action
        empty.animation_data_clear()
        if old_action and old_action.users == 0:
            bpy.data.actions.remove(old_action)

    # Park empty on default target before sampling to avoid rotational feedback
    empty.location = default_target.matrix_world.translation.copy()

    bursts_sorted = sorted(
        (b for b in settings.bursts if b.robot_id == robot_id),
        key=lambda b: int(b.frame),
    )
    burst_entries = []
    anchor_frames = set()
    anchor_targets = {}

    for burst in bursts_sorted:
        try:
            poses, _, _, _ = compute_burst_poses(context, scene, burst)
        except RuntimeError:
            continue
        if not poses:
            continue
        first_fire = poses[0]["fire"]
        last_fire = poses[-1]["fire"]
        pre_f = max(scene.frame_start, first_fire - blend_frames)
        post_f = min(scene.frame_end, last_fire + blend_frames)
        tgt = burst.target_override or default_target
        burst_entries.append((poses, first_fire, last_fire, pre_f, post_f, tgt))
        anchor_frames.add(pre_f)
        anchor_frames.add(post_f)
        anchor_targets[pre_f] = default_target
        anchor_targets[post_f] = default_target

    if not burst_entries:
        anchor_frames.add(scene.frame_start)
        anchor_targets[scene.frame_start] = default_target

    sampled_anchors = sample_world_matrices(context, [default_target], anchor_frames)
    keyframes = {}
    windows = [(first_f, last_f) for _, first_f, last_f, _, _, _ in burst_entries]

    for poses, _, _, _, _, _ in burst_entries:
        for shot in poses:
            fire = shot["fire"]
            p0 = shot["p0"]
            muzzle_vel = shot["muzzle_vel"]
            target_now = shot["target_pos"]

            to_target_xy = Vector((target_now.x - p0.x, target_now.y - p0.y))
            aim_xy = Vector((muzzle_vel.x, muzzle_vel.y))
            if aim_xy.length < 1e-4:
                aim_xy = to_target_xy.copy()
            if aim_xy.length < 1e-4:
                keyframes[fire] = target_now.copy()
                continue

            aim_dir = aim_xy.normalized()
            if to_target_xy.length > 1e-4:
                target_dir = to_target_xy.normalized()
                cross_z = target_dir.x * aim_dir.y - target_dir.y * aim_dir.x
                dot_val = max(-1.0, min(1.0, target_dir.dot(aim_dir)))
                signed_angle = math.atan2(cross_z, dot_val)
                if abs(signed_angle) > max_lead_rad:
                    clamped = math.copysign(max_lead_rad, signed_angle)
                    cos_a, sin_a = math.cos(clamped), math.sin(clamped)
                    aim_dir = Vector((
                        target_dir.x * cos_a - target_dir.y * sin_a,
                        target_dir.x * sin_a + target_dir.y * cos_a,
                    ))

            dist_xy = max(to_target_xy.length, 1.0)
            keyframes[fire] = Vector((
                p0.x + aim_dir.x * dist_xy,
                p0.y + aim_dir.y * dist_xy,
                target_now.z,
            ))

    def _in_window(f):
        return any(s <= f <= e for s, e in windows)

    for _, _, _, pre_f, post_f, _ in burst_entries:
        if pre_f not in keyframes and not _in_window(pre_f):
            keyframes[pre_f] = sampled_anchors[pre_f][default_target.name].translation.copy()
        if post_f not in keyframes and not _in_window(post_f):
            keyframes[post_f] = sampled_anchors[post_f][default_target.name].translation.copy()

    if not keyframes:
        keyframes[scene.frame_start] = sampled_anchors[scene.frame_start][default_target.name].translation.copy()

    for kf, loc in sorted(keyframes.items()):
        empty.location = loc
        empty.keyframe_insert(data_path="location", frame=kf)

    for fc in action_curves(empty):
        for pt in fc.keyframe_points:
            pt.interpolation = "BEZIER"
            pt.handle_left_type = "AUTO_CLAMPED"
            pt.handle_right_type = "AUTO_CLAMPED"
        fc.update()


def record_eval_position(scene_name, frame, vel_pos, target_pos, robot_id=properties.DEFAULT_ROBOT_ID):
    if len(_EVAL_POS_CACHE) > 512:
        _EVAL_POS_CACHE.clear()
    _EVAL_POS_CACHE[(scene_name, robot_id, int(frame))] = (vel_pos.copy(), target_pos.copy())


def get_cached_eval_position(scene_name, frame, robot_id=properties.DEFAULT_ROBOT_ID):
    return _EVAL_POS_CACHE.get((scene_name, robot_id, int(frame)))