import math
import bpy
from mathutils import Vector
from . import properties, rigging, preview

BURST_PREFIX = "Projectile_RB_Burst_"
PROJECTILE_COLLECTION = "Projectile Objects"
SHOOTER_HOOD_NAME = "Shooter Hood"
HOOD_ACTION_GROUP = "Projectile Shooter"


def get_projectile_collection(scene):
    col = bpy.data.collections.get(PROJECTILE_COLLECTION)
    if col is None:
        col = bpy.data.collections.new(PROJECTILE_COLLECTION)
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def get_burst_objects(frame, robot_id=None):
    prefix = "%s%d_" % (BURST_PREFIX, int(frame))
    return sorted(
        (
            obj for obj in bpy.data.objects
            if obj.name.startswith(prefix)
            and (
                robot_id is None
                or obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID) == robot_id
            )
        ),
        key=lambda obj: obj.name,
    )


def _remove_shooter_hood_pitch_keys(scene, hood_name, fire_frames):
    hood = scene.objects.get(hood_name)
    if hood is None or not fire_frames:
        return
    first_fire = min(fire_frames)
    last_fire = max(fire_frames)
    key_start = first_fire - 1
    key_end = last_fire + 1
    active_fire_frames = set()
    active_boundary_frames = set()
    active_bursts = {}
    for obj in scene.objects:
        if (
            not obj.name.startswith(BURST_PREFIX)
            or obj.get("projectile_hood_name", SHOOTER_HOOD_NAME) != hood_name
            or "projectile_fire_frame" not in obj
        ):
            continue
        fire_frame = int(obj["projectile_fire_frame"])
        burst_key = (
            int(obj.get("projectile_burst_frame", -1)),
            obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID),
        )
        active_bursts.setdefault(burst_key, set()).add(fire_frame)
    for burst_fire_frames in active_bursts.values():
        active_fire_frames.update(burst_fire_frames)
        active_boundary_frames.update(
            (min(burst_fire_frames) - 1, max(burst_fire_frames) + 1)
        )

    legacy_x_curve_seen = False
    for curve in rigging.action_curves(hood):
        if (
            curve.data_path != "rotation_euler"
            or curve.array_index not in (0, 1)
            or curve.group is None
            or curve.group.name != HOOD_ACTION_GROUP
        ):
            continue
        if curve.array_index == 0:
            legacy_x_curve_seen = True
        for point in reversed(list(curve.keyframe_points)):
            key_frame = round(point.co.x)
            if point.co.x < key_start - 1e-4 or point.co.x > key_end + 1e-4:
                continue
            if curve.array_index == 1 and key_frame in active_fire_frames:
                continue
            if curve.array_index == 1 and key_frame in active_boundary_frames:
                point.co.y = 0.0
                point.interpolation = "CONSTANT"
                continue
            curve.keyframe_points.remove(point, fast=True)
        curve.update()
    if legacy_x_curve_seen and not any(
        curve.data_path == "rotation_euler"
        and curve.array_index == 0
        and curve.group is not None
        and curve.group.name == HOOD_ACTION_GROUP
        and curve.keyframe_points
        for curve in rigging.action_curves(hood)
    ):
        hood.rotation_euler.x = 0.0


def _key_shooter_hood_pitch(hood, poses, pitch_scale=1.0):
    if hood is None:
        return
    hood.rotation_mode = "XYZ"
    fire_pitches = {}
    for shot_data in poses:
        fire_frame = int(shot_data["fire"])
        fire_pitches[fire_frame] = -math.radians(
            float(shot_data["telemetry"]["muzzle_angle"]) * float(pitch_scale)
        )
    if not fire_pitches:
        return
    first_fire = min(fire_pitches)
    last_fire = max(fire_pitches)
    key_values = {first_fire - 1: 0.0, **fire_pitches, last_fire + 1: 0.0}

    for key_frame, pitch in sorted(key_values.items()):
        hood.rotation_euler.y = pitch
        if not hood.keyframe_insert(
            data_path="rotation_euler",
            index=1,
            frame=key_frame,
            group=HOOD_ACTION_GROUP,
        ):
            raise RuntimeError("Could not keyframe the Shooter Hood's Y rotation.")

    for curve in rigging.action_curves(hood):
        if (
            curve.data_path != "rotation_euler"
            or curve.array_index != 1
            or curve.group is None
            or curve.group.name != HOOD_ACTION_GROUP
        ):
            continue
        for point in curve.keyframe_points:
            key_frame = round(point.co.x)
            if key_frame not in fire_pitches or key_frame == last_fire:
                point.interpolation = "CONSTANT"
            else:
                point.interpolation = "LINEAR"
        curve.update()


def delete_burst_pool(frame, scene=None, robot_id=None):
    """Remove rigid-body projectiles and preview curve for a burst frame."""
    scene = scene or bpy.context.scene
    world = scene.rigidbody_world if scene else None
    objs = get_burst_objects(frame, robot_id)
    hood_bursts = {}
    for obj in objs:
        hood_name = str(obj.get("projectile_hood_name", SHOOTER_HOOD_NAME))
        if "projectile_fire_frame" not in obj or not hood_name:
            continue
        burst_key = (
            hood_name,
            int(obj.get("projectile_burst_frame", frame)),
            obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID),
        )
        hood_bursts.setdefault(burst_key, set()).add(int(obj["projectile_fire_frame"]))
    actions = [o.animation_data.action for o in objs if o.animation_data and o.animation_data.action]
    for obj in objs:
        if world and world.collection and obj.name in world.collection.objects:
            world.collection.objects.unlink(obj)
        bpy.data.objects.remove(obj, do_unlink=True)
    for act in set(actions):
        if act.users == 0:
            bpy.data.actions.remove(act)
    for (hood_name, burst_frame, burst_robot_id), fire_frames in hood_bursts.items():
        if not any(
            obj.name.startswith(BURST_PREFIX)
            and obj.get("projectile_hood_name", SHOOTER_HOOD_NAME) == hood_name
            and int(obj.get("projectile_burst_frame", -1)) == burst_frame
            and obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID) == burst_robot_id
            and "projectile_fire_frame" in obj
            for obj in scene.objects
        ):
            _remove_shooter_hood_pitch_keys(scene, hood_name, fire_frames)
    preview.delete_burst_preview(frame, scene, robot_id)
    return len(objs)


def refresh_physics(context):
    """Free rigid-body point cache bake so changes re-simulate cleanly."""
    scene = context.scene
    world = scene.rigidbody_world
    if world:
        try:
            with context.temp_override(scene=scene, point_cache=world.point_cache):
                if bpy.ops.ptcache.free_bake.poll():
                    bpy.ops.ptcache.free_bake()
        except RuntimeError:
            pass


def ensure_rigidbody_world(context):
    """Ensure the scene has a valid Rigid Body World with an initialized collection."""
    scene = context.scene
    if scene.rigidbody_world is None:
        bpy.ops.rigidbody.world_add()
    world = scene.rigidbody_world
    if world is not None:
        if world.collection is None:
            rb_col = bpy.data.collections.get("RigidBodyWorld")
            if rb_col is None:
                rb_col = bpy.data.collections.new("RigidBodyWorld")
            world.collection = rb_col
        world.enabled = True
    return world


def _projectile_collision_group(scene, world):
    """Reserve a collision group shared by shots and passive scene geometry only."""
    if world is None or world.collection is None:
        raise RuntimeError("The scene needs a Rigid Body World before firing projectiles.")

    rigid_objects = [
        obj for obj in world.collection.objects
        if obj.rigid_body is not None
    ]
    group_count = min(
        (len(obj.rigid_body.collision_collections) for obj in rigid_objects),
        default=20,
    )
    occupied_groups = {
        index
        for obj in rigid_objects
        if obj.rigid_body.type == "ACTIVE"
        and not obj.name.startswith(BURST_PREFIX)
        for index, enabled in enumerate(obj.rigid_body.collision_collections)
        if enabled
    }
    group = next(
        (index for index in reversed(range(group_count)) if index not in occupied_groups),
        None,
    )
    if group is None:
        raise RuntimeError(
            "All rigid-body collision groups are used by active objects; "
            "free a group before firing projectiles."
        )

    for obj in scene.objects:
        rigid = obj.rigid_body
        if rigid is not None and rigid.type == "PASSIVE":
            rigid.collision_collections[group] = True
    return group


def _key_shot_kinematic_launch(
    shot, scene, fire, position, velocity, collision_group, backspin_rpm=0.0
):
    """Keyframe kinematic-to-dynamic handoff for exact launch velocity and optional backspin."""
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    dt = 1.0 / fps
    start = int(scene.frame_start)
    pre_frame = max(start, int(fire) - 1)
    pre_pos = position - velocity * dt

    if shot.animation_data:
        old_action = shot.animation_data.action
        shot.animation_data_clear()
        if old_action and old_action.users == 0:
            bpy.data.actions.remove(old_action)

    rigid = shot.rigid_body
    rigid.type = "ACTIVE"
    rigid.enabled = True

    if start < pre_frame:
        shot.location = pre_pos
        shot.keyframe_insert(data_path="location", frame=start)
    shot.location = pre_pos
    shot.keyframe_insert(data_path="location", frame=pre_frame)
    shot.location = position
    shot.keyframe_insert(data_path="location", frame=fire)
    # Give Bullet two forward samples so it retains launch velocity at release.
    shot.location = position + velocity * dt
    shot.keyframe_insert(data_path="location", frame=fire + 1)
    launch_time = 2.0 * dt
    shot.location = (
        position
        + velocity * launch_time
        + Vector(scene.gravity) * (0.5 * launch_time * launch_time)
    )
    shot.keyframe_insert(data_path="location", frame=fire + 2)

    # Optional backspin via kinematic rotation across pre_frame -> fire
    if abs(backspin_rpm) > 1e-3 and velocity.length > 1e-5:
        rad_per_frame = (float(backspin_rpm) * 2.0 * math.pi / 60.0) * dt
        horiz = Vector((velocity.x, velocity.y, 0.0))
        if horiz.length > 1e-5:
            spin_axis = horiz.normalized().cross(Vector((0.0, 0.0, 1.0))).normalized()
        else:
            spin_axis = Vector((1.0, 0.0, 0.0))
        shot.rotation_mode = "XYZ"
        shot.rotation_euler = (0.0, 0.0, 0.0)
        shot.keyframe_insert(data_path="rotation_euler", frame=pre_frame)
        from mathutils import Quaternion
        q = Quaternion(spin_axis, rad_per_frame)
        shot.rotation_euler = q.to_euler("XYZ")
        shot.keyframe_insert(data_path="rotation_euler", frame=fire)

    rigid.kinematic = True
    shot.keyframe_insert(data_path="rigid_body.kinematic", frame=start)
    shot.keyframe_insert(data_path="rigid_body.kinematic", frame=fire)
    shot.keyframe_insert(data_path="rigid_body.kinematic", frame=fire + 1)
    shot.keyframe_insert(data_path="rigid_body.kinematic", frame=fire + 2)
    rigid.kinematic = False
    shot.keyframe_insert(data_path="rigid_body.kinematic", frame=fire + 3)

    shot.hide_viewport = True
    shot.hide_render = True
    shot.keyframe_insert(data_path="hide_viewport", frame=start)
    shot.keyframe_insert(data_path="hide_render", frame=start)
    shot.hide_viewport = False
    shot.hide_render = False
    shot.keyframe_insert(data_path="hide_viewport", frame=fire)
    shot.keyframe_insert(data_path="hide_render", frame=fire)

    for col_idx in range(len(rigid.collision_collections)):
        rigid.collision_collections[col_idx] = False
        shot.keyframe_insert(data_path="rigid_body.collision_collections", index=col_idx, frame=start)
    rigid.collision_collections[collision_group] = True
    for col_idx in range(len(rigid.collision_collections)):
        shot.keyframe_insert(data_path="rigid_body.collision_collections", index=col_idx, frame=fire + 3)

    for fc in rigging.action_curves(shot):
        interp = "LINEAR" if fc.data_path in ("location", "rotation_euler") else "CONSTANT"
        for pt in fc.keyframe_points:
            pt.interpolation = interp
        fc.update()


def rebuild_burst(context, burst):
    """Rebuild rigid-body projectiles for a burst and update its cached telemetry."""
    scene = context.scene
    settings = scene.projectile_shooter_pro
    config = properties.get_robot_config(settings, burst.robot_id)
    projectile = config.projectile_object
    if projectile is None:
        if burst.robot_id == properties.DEFAULT_ROBOT_ID:
            raise RuntimeError("Assign a Projectile Mesh object in Setup.")
        raise RuntimeError("Assign a Projectile Mesh object to robot '%s'." % config.name)
    if int(burst.frame) <= scene.frame_start:
        raise RuntimeError("Burst frame must be after the scene start frame.")

    world = ensure_rigidbody_world(context)
    collision_group = _projectile_collision_group(scene, world)
    collection = get_projectile_collection(scene)
    frame = int(burst.frame)
    fps = float(scene.render.fps) / float(scene.render.fps_base)
    rigging.ensure_default_hood(scene, settings)
    hood = config.hood_object or settings.hood_object
    if hood is not None and hood.name not in scene.objects:
        scene.collection.objects.link(hood)

    poses, worst_status, warnings, signature = rigging.compute_burst_poses(context, scene, burst)
    if not poses:
        raise RuntimeError(
            "Burst starts after the scene end; move it earlier or extend the scene."
        )

    required_end = max(p["fire"] + math.ceil(p["flight_time"] * fps) + 2 for p in poses)
    if required_end > scene.frame_end:
        scene.frame_end = required_end
    world.point_cache.frame_end = max(world.point_cache.frame_end, scene.frame_end)

    previous_robot_id = burst.built_robot_id
    has_trails = any(
        obj.get("projectile_renderable_trail")
        and int(obj.get("projectile_burst_frame", -1)) == frame
        and obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID)
        in {burst.robot_id, previous_robot_id}
        for obj in scene.objects
    )
    delete_burst_pool(frame, scene, burst.robot_id)
    if previous_robot_id and previous_robot_id != burst.robot_id:
        delete_burst_pool(frame, scene, previous_robot_id)
        preview.delete_renderable_trails(frame, scene, previous_robot_id)

    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    try:
        for obj in list(context.selected_objects):
            obj.select_set(False)
        for idx, shot_data in enumerate(poses, 1):
            if burst.robot_id == properties.DEFAULT_ROBOT_ID:
                shot_name = "%s%d_%02d" % (BURST_PREFIX, frame, idx)
            else:
                shot_name = "%s%d_R%s_%02d" % (
                    BURST_PREFIX, frame, burst.robot_id[:12], idx
                )
            shot = bpy.data.objects.new(shot_name, projectile.data)
            collection.objects.link(shot)
            if world.collection and world.collection.objects.get(shot.name) is None:
                world.collection.objects.link(shot)
            shot.location = shot_data["p0"]
            shot.rotation_euler = (0.0, 0.0, 0.0)
            shot.scale = projectile.scale
            shot["projectile_burst_frame"] = frame
            shot["projectile_fire_frame"] = int(shot_data["fire"])
            shot["projectile_hood_name"] = hood.name if hood else ""
            shot["projectile_robot_id"] = burst.robot_id
            context.view_layer.objects.active = shot
            shot.select_set(True)
            bpy.ops.rigidbody.object_add()
            shot.select_set(False)

            rigid = shot.rigid_body
            if rigid is None:
                raise RuntimeError("Could not add rigid body to %s" % shot.name)
            rigid.type = "ACTIVE"
            rigid.enabled = True
            rigid.kinematic = True
            rigid.collision_shape = "SPHERE"
            rigid.mass = float(burst.mass)
            rigid.friction = float(burst.friction)
            rigid.restitution = float(burst.restitution)
            rigid.linear_damping = float(burst.linear_drag)
            rigid.angular_damping = 0.0
            rigid.use_margin = True
            rigid.collision_margin = 0.05
            rigid.use_deactivation = False

            _key_shot_kinematic_launch(
                shot,
                scene,
                shot_data["fire"],
                shot_data["p0"],
                shot_data["v_world"],
                collision_group,
                backspin_rpm=float(burst.backspin_rpm),
            )
            shot["projectile_baked"] = False
        _key_shooter_hood_pitch(
            hood,
            poses,
            pitch_scale=float(settings.hood_pitch_scale),
        )
    except Exception:
        delete_burst_pool(frame, scene, burst.robot_id)
        raise
    finally:
        for obj in list(context.selected_objects):
            obj.select_set(False)
        for obj in selected:
            if obj.name in context.view_layer.objects:
                obj.select_set(True)
        context.view_layer.objects.active = active if (active and active.name in context.view_layer.objects) else None

    # Store telemetry & status on the burst
    first_tel = poses[0]["telemetry"]
    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        burst.shot_count = len(poses)
        burst.status = worst_status
        burst.status_message = "; ".join(warnings)
        burst.is_baked = False
        burst.built_robot_id = burst.robot_id
        burst.pose_signature = signature
        burst.solved_speed = first_tel["muzzle_speed"]
        burst.solved_angle = first_tel["muzzle_angle"]
        burst.flight_time = first_tel["flight_time"]
        burst.apex_height = first_tel["apex"]
        burst.entry_angle = first_tel["entry_angle"]
    finally:
        properties.SUPPRESS_UPDATES = prev_sup

    preview.update_burst_preview(context, burst, poses=poses)

    # Automatically refresh renderable trails if this burst already had trails generated
    if has_trails:
        preview.generate_renderable_trails(context, burst)

    refresh_physics(context)
    return poses


def bake_all_to_keyframes(context):
    """Bake all active rigid-body projectiles to location/rotation keyframes."""
    scene = context.scene
    settings = scene.projectile_shooter_pro
    shots = [
        obj for obj in bpy.data.objects
        if obj.name.startswith(BURST_PREFIX) and obj.rigid_body is not None
    ]
    if not shots:
        raise RuntimeError("No active rigid-body projectiles found to bake.")

    world = scene.rigidbody_world
    if world is None:
        raise RuntimeError("Scene has no Rigid Body World.")

    orig_frame = scene.frame_current
    orig_subframe = scene.frame_subframe
    start = int(scene.frame_start)
    end = int(scene.frame_end)
    world.point_cache.frame_start = min(world.point_cache.frame_start, start)
    world.point_cache.frame_end = max(world.point_cache.frame_end, end)
    world.enabled = True

    recorded = {obj.name: [] for obj in shots}
    prev_sampling = rigging._IS_SAMPLING
    rigging._IS_SAMPLING = True
    try:
        refresh_physics(context)
        for f in range(start, end + 1):
            scene.frame_set(f)
            depsgraph = context.evaluated_depsgraph_get()
            for shot in shots:
                mat = shot.evaluated_get(depsgraph).matrix_world
                loc = mat.to_translation().copy()
                rot = (
                    mat.to_quaternion().copy()
                    if shot.rotation_mode == "QUATERNION"
                    else mat.to_euler(shot.rotation_mode).copy()
                )
                recorded[shot.name].append((f, loc, rot))

        # Remove rigid bodies cleanly while preserving visibility keyframes
        selected = list(context.selected_objects)
        active = context.view_layer.objects.active
        try:
            for obj in list(context.selected_objects):
                obj.select_set(False)
            for shot in shots:
                if shot.name in context.view_layer.objects:
                    shot.select_set(True)
            context.view_layer.objects.active = shots[0]
            if bpy.ops.rigidbody.object_remove.poll():
                bpy.ops.rigidbody.object_remove()
        finally:
            for obj in list(context.selected_objects):
                obj.select_set(False)
            for obj in selected:
                if obj.name in context.view_layer.objects:
                    obj.select_set(True)
            context.view_layer.objects.active = active if (active and active.name in context.view_layer.objects) else None

        for shot in shots:
            if shot.rigid_body is not None and world.collection and shot.name in world.collection.objects:
                world.collection.objects.unlink(shot)
            curves_to_remove = [
                fc for fc in rigging.action_curves(shot)
                if fc.data_path in ("location", "rotation_euler", "rotation_quaternion")
                or fc.data_path.startswith("rigid_body.")
            ]
            if shot.animation_data and shot.animation_data.action:
                action = shot.animation_data.action
                if hasattr(action, "layers") and shot.animation_data.action_slot:
                    for layer in action.layers:
                        for strip in layer.strips:
                            try:
                                bag = strip.channelbag(shot.animation_data.action_slot)
                            except (TypeError, RuntimeError):
                                bag = None
                            if bag:
                                for fc in curves_to_remove:
                                    if fc in list(bag.fcurves):
                                        bag.fcurves.remove(fc)
                else:
                    for fc in curves_to_remove:
                        if fc in list(action.fcurves):
                            action.fcurves.remove(fc)

            rot_path = "rotation_quaternion" if shot.rotation_mode == "QUATERNION" else "rotation_euler"
            for f, loc, rot in recorded[shot.name]:
                shot.location = loc
                shot.keyframe_insert(data_path="location", frame=f)
                if shot.rotation_mode == "QUATERNION":
                    shot.rotation_quaternion = rot
                else:
                    shot.rotation_euler = rot
                shot.keyframe_insert(data_path=rot_path, frame=f)
            shot["projectile_baked"] = True
            shot.update_tag(refresh={"OBJECT"})

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            for burst in settings.bursts:
                burst.is_baked = True
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        # Remove empty RigidBodyWorld so EEVEE/Cycles depsgraph relation building never hits stale RB data
        if world.collection is None or len(world.collection.objects) == 0:
            old_col = world.collection
            if bpy.ops.rigidbody.world_remove.poll():
                bpy.ops.rigidbody.world_remove()
            if old_col is not None and old_col.users == 0:
                bpy.data.collections.remove(old_col)
    finally:
        scene.frame_set(orig_frame, subframe=orig_subframe)
        rigging._IS_SAMPLING = prev_sampling

    return len(shots), start, end


def sync_timeline_markers(scene):
    """Sync Blender timeline markers to display all burst frames and shot counts."""
    settings = scene.projectile_shooter_pro
    prefs = properties.get_prefs()
    prefix = prefs.marker_prefix if prefs else "Projectile Burst "
    marker_prefixes = (prefix, "Projectile Burst ")

    for marker in list(scene.timeline_markers):
        if marker.name.startswith(marker_prefixes):
            scene.timeline_markers.remove(marker)

    if not settings.show_timeline_markers:
        return

    for burst in sorted(settings.bursts, key=lambda b: int(b.frame)):
        robot_name = properties.get_robot_name(settings, burst.robot_id)
        if burst.robot_id == properties.DEFAULT_ROBOT_ID:
            name = "%s%d (%d)" % (prefix, int(burst.frame), int(burst.shot_count))
        else:
            name = "%s%s F%d (%d)" % (
                prefix,
                robot_name,
                int(burst.frame),
                int(burst.shot_count),
            )
        scene.timeline_markers.new(name, frame=int(burst.frame))