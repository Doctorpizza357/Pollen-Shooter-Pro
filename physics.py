import math
import bpy
from mathutils import Vector
from . import properties, rigging, preview

BURST_PREFIX = "Projectile_RB_Burst_"
LEGACY_BURST_PREFIXES = ("Pollen_RB_Burst_",)
ALL_BURST_PREFIXES = (BURST_PREFIX,) + LEGACY_BURST_PREFIXES
PROJECTILE_COLLECTION = "Projectile Objects"
LEGACY_PROJECTILE_COLLECTIONS = ("Pollen Rigid Body Projectiles",)


def get_projectile_collection(scene):
    col = next(
        (
            bpy.data.collections.get(name)
            for name in (PROJECTILE_COLLECTION,) + LEGACY_PROJECTILE_COLLECTIONS
            if bpy.data.collections.get(name) is not None
        ),
        None,
    )
    if col is None:
        col = bpy.data.collections.new(PROJECTILE_COLLECTION)
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def get_burst_objects(frame):
    prefixes = tuple(
        "%s%d_" % (prefix, int(frame))
        for prefix in ALL_BURST_PREFIXES
    )
    return sorted(
        (obj for obj in bpy.data.objects if obj.name.startswith(prefixes)),
        key=lambda obj: obj.name,
    )


def delete_burst_pool(frame, scene=None):
    """Remove rigid-body projectiles and preview curve for a burst frame."""
    scene = scene or bpy.context.scene
    world = scene.rigidbody_world if scene else None
    objs = get_burst_objects(frame)
    actions = [o.animation_data.action for o in objs if o.animation_data and o.animation_data.action]
    for obj in objs:
        if world and world.collection and obj.name in world.collection.objects:
            world.collection.objects.unlink(obj)
        bpy.data.objects.remove(obj, do_unlink=True)
    for act in set(actions):
        if act.users == 0:
            bpy.data.actions.remove(act)
    preview.delete_burst_preview(frame, scene)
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


def _key_shot_kinematic_launch(shot, scene, fire, position, velocity, backspin_rpm=0.0):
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
    rigid.collision_collections[0] = True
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
    settings = scene.pollen_shooter_pro
    projectile = settings.projectile_object
    if projectile is None:
        raise RuntimeError("Assign a Projectile Mesh object in Setup.")
    if int(burst.frame) <= scene.frame_start:
        raise RuntimeError("Burst frame must be after the scene start frame.")

    world = ensure_rigidbody_world(context)
    collection = get_projectile_collection(scene)
    frame = int(burst.frame)
    fps = float(scene.render.fps) / float(scene.render.fps_base)

    poses, worst_status, warnings, signature = rigging.compute_burst_poses(context, scene, burst)
    if not poses:
        raise RuntimeError(
            "Burst starts after the scene end; move it earlier or extend the scene."
        )

    required_end = max(p["fire"] + math.ceil(p["flight_time"] * fps) + 2 for p in poses)
    if required_end > scene.frame_end:
        scene.frame_end = required_end
    world.point_cache.frame_end = max(world.point_cache.frame_end, scene.frame_end)

    delete_burst_pool(frame, scene)

    selected = list(context.selected_objects)
    active = context.view_layer.objects.active
    try:
        for obj in list(context.selected_objects):
            obj.select_set(False)
        for idx, shot_data in enumerate(poses, 1):
            shot_name = "%s%d_%02d" % (BURST_PREFIX, frame, idx)
            shot = bpy.data.objects.new(shot_name, projectile.data)
            collection.objects.link(shot)
            if world.collection and world.collection.objects.get(shot.name) is None:
                world.collection.objects.link(shot)
            shot.location = shot_data["p0"]
            shot.rotation_euler = (0.0, 0.0, 0.0)
            shot.scale = projectile.scale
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
                backspin_rpm=float(burst.backspin_rpm),
            )
            shot["pollen_baked"] = False
    except Exception:
        delete_burst_pool(frame, scene)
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
    has_trails = any(
        obj.get("pollen_renderable_trail") and int(obj.get("pollen_burst_frame", -1)) == frame
        for obj in scene.objects
    )
    if has_trails:
        preview.generate_renderable_trails(context, burst)

    refresh_physics(context)
    return poses


def bake_all_to_keyframes(context):
    """Bake all active rigid-body projectiles to location/rotation keyframes."""
    scene = context.scene
    settings = scene.pollen_shooter_pro
    shots = [
        obj for obj in bpy.data.objects
        if obj.name.startswith(ALL_BURST_PREFIXES) and obj.rigid_body is not None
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
            shot["pollen_baked"] = True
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
    settings = scene.pollen_shooter_pro
    prefs = properties.get_prefs()
    prefix = prefs.marker_prefix if prefs else "Projectile Burst "
    marker_prefixes = (prefix, "Pollen Burst ")

    for marker in list(scene.timeline_markers):
        if marker.name.startswith(marker_prefixes):
            scene.timeline_markers.remove(marker)

    if not settings.show_timeline_markers:
        return

    for burst in sorted(settings.bursts, key=lambda b: int(b.frame)):
        name = "%s%d (%d)" % (prefix, int(burst.frame), int(burst.shot_count))
        scene.timeline_markers.new(name, frame=int(burst.frame))