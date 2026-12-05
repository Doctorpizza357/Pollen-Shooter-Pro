import re
import uuid
import bpy
from bpy.props import IntProperty
from . import physics, preview, properties, rigging

_RB_NAME_RE = re.compile(r"^Projectile_RB_Burst_(\d+)(?:_R([0-9a-f]+))?_(\d+)$")


def _copy_burst_fields(src, dst):
    """Copy all configurable parameters from one burst item to another."""
    fields = (
        "robot_id",
        "shot_count",
        "spacing",
        "aim_mode",
        "speed",
        "angle",
        "target_entry_angle",
        "height_offset",
        "target_override",
        "mass",
        "friction",
        "restitution",
        "linear_drag",
        "backspin_rpm",
        "speed_jitter_pct",
        "angle_spread_deg",
        "flywheel_droop_pct",
        "random_seed",
        "gn_gravity",
        "gn_pitch_trim",
    )
    for field in fields:
        setattr(dst, field, getattr(src, field))


def _sort_bursts(settings, focus_frame=None, focus_robot_id=None):
    """Sort burst items chronologically by start frame while preserving selection."""
    if not settings.bursts:
        settings.active_burst_index = 0
        return
    if focus_frame is None and 0 <= settings.active_burst_index < len(settings.bursts):
        active = settings.bursts[settings.active_burst_index]
        focus_frame = int(active.frame)
        focus_robot_id = active.robot_id

    snapshots = []
    for b in settings.bursts:
        snap = {"frame": int(b.frame)}
        for field in (
            "robot_id",
            "built_robot_id",
            "shot_count",
            "spacing",
            "aim_mode",
            "speed",
            "angle",
            "target_entry_angle",
            "height_offset",
            "target_override",
            "mass",
            "friction",
            "restitution",
            "linear_drag",
            "backspin_rpm",
            "speed_jitter_pct",
            "angle_spread_deg",
            "flywheel_droop_pct",
            "random_seed",
            "gn_gravity",
            "gn_pitch_trim",
            "status",
            "status_message",
            "is_baked",
            "pose_signature",
            "solved_speed",
            "solved_angle",
            "flight_time",
            "apex_height",
            "entry_angle",
        ):
            snap[field] = getattr(b, field)
        snapshots.append(snap)

    snapshots.sort(
        key=lambda item: (
            item["frame"],
            item["robot_id"] != properties.DEFAULT_ROBOT_ID,
            item["robot_id"],
        )
    )
    settings.bursts.clear()
    new_active = 0
    for idx, snap in enumerate(snapshots):
        item = settings.bursts.add()
        for k, v in snap.items():
            setattr(item, k, v)
        if (
            focus_frame is not None
            and snap["frame"] == int(focus_frame)
            and (focus_robot_id is None or snap["robot_id"] == focus_robot_id)
        ):
            new_active = idx
    settings.active_burst_index = new_active


def rehydrate_bursts_from_scene(scene, rebuild_missing_previews=True):
    """Recover burst entries and markers from projectile objects or legacy Ball_sim data."""
    if not hasattr(scene, "projectile_shooter_pro"):
        return 0
    settings = scene.projectile_shooter_pro
    ball = settings.gn_object or bpy.data.objects.get("Ball_sim")

    # Group projectiles by firing frame and robot so simultaneous robots stay distinct.
    burst_objs_by_key = {}
    for obj in bpy.data.objects:
        match = _RB_NAME_RE.match(obj.name)
        if match:
            f = int(match.group(1))
            robot_id = obj.get("projectile_robot_id", match.group(2) or properties.DEFAULT_ROBOT_ID)
            burst_objs_by_key.setdefault((f, robot_id), []).append(obj)

    # Also check legacy Ball_sim keyframes if present
    legacy_frames = set()
    if ball is not None:
        modifier = ball.modifiers.get("GeometryNodes")
        if modifier and modifier.type == "NODES":
            path = 'modifiers["%s"]["Socket_2"]' % modifier.name
            curve = next((fc for fc in rigging.action_curves(ball) if fc.data_path == path), None)
            if curve:
                for pt in curve.keyframe_points:
                    kf = int(round(pt.co.x))
                    if scene.frame_start < kf <= scene.frame_end:
                        legacy_frames.add(kf)

    all_keys = set(burst_objs_by_key)
    all_keys.update((frame, properties.DEFAULT_ROBOT_ID) for frame in legacy_frames)
    all_keys = sorted(all_keys, key=lambda key: (key[0], key[1]))
    existing_keys = {(int(b.frame), b.robot_id) for b in settings.bursts}
    recovered = 0

    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        for burst in settings.bursts:
            burst_key = (int(burst.frame), burst.robot_id)
            if not burst.built_robot_id and burst_key in burst_objs_by_key:
                burst.built_robot_id = burst.robot_id
        for f, robot_id in all_keys:
            if (f, robot_id) in existing_keys:
                continue
            objs = sorted(burst_objs_by_key.get((f, robot_id), []), key=lambda o: o.name)
            b = settings.bursts.add()
            b.frame = f
            b.robot_id = robot_id
            b.built_robot_id = robot_id if objs else ""
            config = properties.get_robot_profile(settings, robot_id) or settings
            use_legacy_ball = ball is not None and robot_id == properties.DEFAULT_ROBOT_ID
            stored_shot_count = (
                int(round(float(ball.get("Burst_%d_Shots" % f, b.shot_count))))
                if use_legacy_ball
                else b.shot_count
            )
            b.shot_count = max(
                1,
                len(objs) or stored_shot_count,
            )

            # Infer spacing from consecutive location keyframes on shot 1 & shot 2 if available
            inferred_spacing = None
            if len(objs) >= 2:
                fire_frames = []
                for o in objs[:2]:
                    vis_fc = next((fc for fc in rigging.action_curves(o) if fc.data_path == "hide_viewport"), None)
                    if vis_fc:
                        vis_pts = [int(round(p.co.x)) for p in vis_fc.keyframe_points if p.co.y < 0.5]
                        if vis_pts:
                            fire_frames.append(min(vis_pts))
                if len(fire_frames) == 2 and fire_frames[1] > fire_frames[0]:
                    inferred_spacing = max(1, min(60, fire_frames[1] - fire_frames[0]))

            if use_legacy_ball:
                b.speed = float(ball.get("Burst_%d_Speed" % f, b.speed))
                b.angle = float(ball.get("Burst_%d_Angle" % f, b.angle))
                b.spacing = inferred_spacing or max(1, min(60, int(round(float(ball.get("Burst_%d_Spacing" % f, b.spacing))))))
                b.height_offset = float(ball.get("Burst_%d_Height" % f, b.height_offset))
                b.mass = float(ball.get("Burst_%d_Mass" % f, b.mass))
                b.friction = float(ball.get("Burst_%d_Friction" % f, b.friction))
                b.restitution = float(ball.get("Burst_%d_Restitution" % f, b.restitution))
                b.gn_gravity = float(ball.get("Burst_%d_Gravity" % f, 981.0))
                b.gn_pitch_trim = float(ball.get("Burst_%d_Pitch" % f, 0.0))
            else:
                b.spacing = inferred_spacing or b.spacing
                rigid = next((o.rigid_body for o in objs if o.rigid_body), None)
                b.mass = rigid.mass if rigid else b.mass
                b.friction = rigid.friction if rigid else b.friction
                b.restitution = rigid.restitution if rigid else b.restitution

            b.is_baked = bool(objs) and all(bool(o.get("projectile_baked")) for o in objs)
            recovered += 1

        _sort_bursts(settings)
        settings.active_burst_index = min(max(0, settings.active_burst_index), max(0, len(settings.bursts) - 1))
    finally:
        properties.SUPPRESS_UPDATES = prev_sup

    physics.sync_timeline_markers(scene)
    if rebuild_missing_previews:
        for b in settings.bursts:
            config = properties.get_robot_profile(settings, b.robot_id) or settings
            if config.muzzle_object is None or (
                b.target_override is None and config.target_object is None
            ):
                continue
            has_preview = any(
                obj.get("projectile_trajectory_preview")
                and not obj.get("projectile_live_trajectory")
                and int(obj.get("projectile_burst_frame", -1)) == int(b.frame)
                and obj.get("projectile_robot_id", properties.DEFAULT_ROBOT_ID) == b.robot_id
                for obj in scene.objects
            )
            if not has_preview:
                try:
                    preview.update_burst_preview(bpy.context, b)
                except Exception:
                    pass
    return recovered


class PROJECTILEPRO_OT_initialize_scene(bpy.types.Operator):
    bl_idname = "projectile_pro.initialize_scene"
    bl_label = "Initialize Shooter Scene"
    bl_description = "Auto-create Muzzle, Target, Projectile mesh, Lead Target, and Rigid Body World"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        muzzle, target, proj = rigging.initialize_shooter_scene(context)
        for obj in list(context.selected_objects):
            obj.select_set(False)
        if target.name in context.view_layer.objects:
            target.select_set(True)
            context.view_layer.objects.active = target
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        self.report(
            {"INFO"},
            "Initialized Muzzle '%s', Target '%s', and Projectile '%s'." % (muzzle.name, target.name, proj.name),
        )
        return {"FINISHED"}


class PROJECTILEPRO_OT_add_robot(bpy.types.Operator):
    bl_idname = "projectile_pro.add_robot"
    bl_label = "Add Robot Profile"
    bl_description = "Add an independent robot setup for bursts and trajectory previews"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.projectile_shooter_pro
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            robot = settings.robots.add()
            robot.name = "Robot %d" % (len(settings.robots))
            robot.uid = uuid.uuid4().hex
            robot.target_object = settings.target_object
            robot.projectile_object = settings.projectile_object
            robot.use_hardware_limits = settings.use_hardware_limits
            robot.min_speed = settings.min_speed
            robot.max_speed = settings.max_speed
            robot.min_angle = settings.min_angle
            robot.max_angle = settings.max_angle
            colors = (
                (0.2, 0.8, 1.0, 1.0),
                (1.0, 0.45, 0.15, 1.0),
                (0.5, 1.0, 0.35, 1.0),
                (0.9, 0.35, 1.0, 1.0),
                (1.0, 0.85, 0.2, 1.0),
            )
            robot.preview_color = colors[(len(settings.robots) - 1) % len(colors)]
            settings.active_robot_index = len(settings.robots) - 1
        finally:
            properties.SUPPRESS_UPDATES = prev_sup
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        self.report({"INFO"}, "Added '%s'. Assign its muzzle, target, and projectile in Scene Setup." % robot.name)
        return {"FINISHED"}


class PROJECTILEPRO_OT_remove_robot(bpy.types.Operator):
    bl_idname = "projectile_pro.remove_robot"
    bl_label = "Remove Robot Profile"
    bl_description = "Remove the selected robot profile when no bursts use it"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.projectile_shooter_pro
        index = int(settings.active_robot_index)
        if not (0 <= index < len(settings.robots)):
            self.report({"ERROR"}, "Select a robot profile first.")
            return {"CANCELLED"}
        robot = settings.robots[index]
        if any(
            burst.robot_id == robot.uid or burst.built_robot_id == robot.uid
            for burst in settings.bursts
        ):
            self.report({"ERROR"}, "Rebuild, reassign, or remove this robot's bursts before removing its profile.")
            return {"CANCELLED"}
        uid = robot.uid
        settings.robots.remove(index)
        settings.active_robot_index = min(index, max(0, len(settings.robots) - 1))
        preview.delete_robot_live_preview(context.scene, uid)
        return {"FINISHED"}


class PROJECTILEPRO_OT_key_burst(bpy.types.Operator):
    bl_idname = "projectile_pro.key_burst"
    bl_label = "Key Burst Here"
    bl_description = "Add a new projectile burst at the current timeline playhead"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        robot_id = properties.get_active_robot_id(settings)
        if robot_id == properties.DEFAULT_ROBOT_ID:
            rigging.resolve_scene_objects(scene)
        frame = int(scene.frame_current)

        if frame <= scene.frame_start:
            self.report({"ERROR"}, "Choose a frame after the scene start frame.")
            return {"CANCELLED"}
        if any(int(b.frame) == frame and b.robot_id == robot_id for b in settings.bursts):
            self.report({"ERROR"}, "This robot already has a burst at frame %d." % frame)
            return {"CANCELLED"}
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            burst = settings.bursts.add()
            burst.frame = frame
            burst.robot_id = robot_id
            _sort_bursts(settings, focus_frame=frame, focus_robot_id=robot_id)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        burst = settings.bursts[settings.active_burst_index]
        try:
            rigging.clear_eval_cache()
            rigging.sync_lead_target(context, scene)
            physics.rebuild_burst(context, burst)
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
            physics.sync_timeline_markers(scene)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        if burst.status_message:
            self.report({"WARNING"}, burst.status_message)
        else:
            self.report({"INFO"}, "Created %d-shot burst at frame %d." % (burst.shot_count, frame))
        return {"FINISHED"}


class PROJECTILEPRO_OT_clone_burst(bpy.types.Operator):
    bl_idname = "projectile_pro.clone_burst"
    bl_label = "Clone to Playhead"
    bl_description = "Duplicate the selected burst's settings to a new burst at the current playhead"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst to clone.")
            return {"CANCELLED"}
        frame = int(scene.frame_current)
        src_idx = settings.active_burst_index
        robot_id = settings.bursts[src_idx].robot_id
        if frame <= scene.frame_start:
            self.report({"ERROR"}, "Move the playhead past the scene start frame.")
            return {"CANCELLED"}
        if any(int(b.frame) == frame and b.robot_id == robot_id for b in settings.bursts):
            self.report({"ERROR"}, "This robot already has a burst at frame %d." % frame)
            return {"CANCELLED"}

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            dst = settings.bursts.add()
            src = settings.bursts[src_idx]
            dst.frame = frame
            _copy_burst_fields(src, dst)
            _sort_bursts(settings, focus_frame=frame, focus_robot_id=robot_id)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        burst = settings.bursts[settings.active_burst_index]
        try:
            rigging.clear_eval_cache()
            rigging.sync_lead_target(context, scene)
            physics.rebuild_burst(context, burst)
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
            physics.sync_timeline_markers(scene)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Cloned burst to frame %d." % frame)
        return {"FINISHED"}


class PROJECTILEPRO_OT_move_burst(bpy.types.Operator):
    bl_idname = "projectile_pro.move_burst"
    bl_label = "Move to Playhead"
    bl_description = "Move the selected burst to the current playhead and rebuild from robot motion"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst to move.")
            return {"CANCELLED"}

        burst = settings.bursts[settings.active_burst_index]
        old_frame = int(burst.frame)
        new_frame = int(scene.frame_current)
        robot_id = burst.robot_id
        built_robot_id = burst.built_robot_id or robot_id
        if new_frame <= scene.frame_start:
            self.report({"ERROR"}, "Move the playhead past the scene start frame.")
            return {"CANCELLED"}
        if new_frame == old_frame:
            self.report({"INFO"}, "Burst is already at frame %d." % new_frame)
            return {"CANCELLED"}
        if any(int(b.frame) == new_frame and b.robot_id == robot_id for b in settings.bursts):
            self.report({"ERROR"}, "This robot already has a burst at frame %d." % new_frame)
            return {"CANCELLED"}

        had_trails = preview.delete_renderable_trails(
            old_frame, scene, built_robot_id
        ) > 0
        physics.delete_burst_pool(old_frame, scene, built_robot_id)
        if built_robot_id != robot_id:
            preview.delete_renderable_trails(old_frame, scene, robot_id)
            physics.delete_burst_pool(old_frame, scene, robot_id)
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            burst.frame = new_frame
            _sort_bursts(settings, focus_frame=new_frame, focus_robot_id=robot_id)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        burst = settings.bursts[settings.active_burst_index]
        try:
            rigging.clear_eval_cache()
            rigging.sync_lead_target(context, scene)
            physics.rebuild_burst(context, burst)
            if had_trails:
                preview.generate_renderable_trails(context, burst)
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
            physics.sync_timeline_markers(scene)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Moved burst from frame %d to %d." % (old_frame, new_frame))
        return {"FINISHED"}


class PROJECTILEPRO_OT_remove_burst(bpy.types.Operator):
    bl_idname = "projectile_pro.remove_burst"
    bl_label = "Remove Burst"
    bl_description = "Delete the selected burst, its projectiles, and its preview curve"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        idx = int(settings.active_burst_index)
        if not (0 <= idx < len(settings.bursts)):
            self.report({"ERROR"}, "No burst selected.")
            return {"CANCELLED"}

        frame = int(settings.bursts[idx].frame)
        robot_id = settings.bursts[idx].robot_id
        built_robot_id = settings.bursts[idx].built_robot_id or robot_id
        removed = physics.delete_burst_pool(frame, scene, built_robot_id)
        preview.delete_renderable_trails(frame, scene, built_robot_id)
        if built_robot_id != robot_id:
            removed += physics.delete_burst_pool(frame, scene, robot_id)
            preview.delete_renderable_trails(frame, scene, robot_id)

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            settings.bursts.remove(idx)
            settings.active_burst_index = min(idx, max(0, len(settings.bursts) - 1))
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        rigging.sync_lead_target(context, scene)
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        physics.sync_timeline_markers(scene)
        physics.refresh_physics(context)
        self.report({"INFO"}, "Removed burst at frame %d (%d projectile(s))." % (frame, removed))
        return {"FINISHED"}


class PROJECTILEPRO_OT_restore_bursts(bpy.types.Operator):
    bl_idname = "projectile_pro.restore_bursts"
    bl_label = "Restore Bursts from Scene"
    bl_description = "Scan existing projectile objects and restore burst entries and timeline markers"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        count = rehydrate_bursts_from_scene(context.scene, rebuild_missing_previews=True)
        self.report({"INFO"}, "Restored %d burst(s) from scene." % count)
        return {"FINISHED"}


class PROJECTILEPRO_OT_jump_to_burst(bpy.types.Operator):
    bl_idname = "projectile_pro.jump_to_burst"
    bl_label = "Jump to Burst"
    bl_description = "Jump the timeline playhead to this burst's start frame"
    bl_options = {"INTERNAL"}

    burst_frame: IntProperty(default=1)

    def execute(self, context):
        context.scene.frame_set(int(self.burst_frame))
        return {"FINISHED"}


class PROJECTILEPRO_OT_rebuild_selected(bpy.types.Operator):
    bl_idname = "projectile_pro.rebuild_selected"
    bl_label = "Rebuild Selected Burst"
    bl_description = "Rebuild the selected burst's rigid bodies and preview from current robot motion"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "No burst selected.")
            return {"CANCELLED"}
        burst = settings.bursts[settings.active_burst_index]
        try:
            rigging.clear_eval_cache()
            rigging.sync_lead_target(context, scene)
            physics.rebuild_burst(context, burst)
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
            physics.sync_timeline_markers(scene)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Rebuilt burst at frame %d." % int(burst.frame))
        return {"FINISHED"}


class PROJECTILEPRO_OT_rebuild_all(bpy.types.Operator):
    bl_idname = "projectile_pro.rebuild_all"
    bl_label = "Rebuild All / Unbake"
    bl_description = "Rebuild every burst from current robot motion (restores live physics if baked)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        try:
            rigging.clear_eval_cache()
            # Clean up any legacy wind effectors left over from v1.x
            for obj in list(bpy.data.objects):
                if obj.name.startswith("Projectile_RB_Wind_"):
                    bpy.data.objects.remove(obj, do_unlink=True)
            rigging.sync_lead_target(context, scene)
            for burst in settings.bursts:
                physics.rebuild_burst(context, burst)
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
            physics.sync_timeline_markers(scene)
            physics.refresh_physics(context)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Rebuilt %d burst(s) with live physics." % len(settings.bursts))
        return {"FINISHED"}


class PROJECTILEPRO_OT_bake_to_keyframes(bpy.types.Operator):
    bl_idname = "projectile_pro.bake_to_keyframes"
    bl_label = "Bake to Keyframes"
    bl_description = "Bake all simulated projectiles to location/rotation keyframes for reliable scrubbing and rendering"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            count, start, end = physics.bake_all_to_keyframes(context)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Baked %d projectile(s) to keyframes (%d-%d)." % (count, start, end))
        return {"FINISHED"}


class PROJECTILEPRO_OT_generate_trails(bpy.types.Operator):
    bl_idname = "projectile_pro.generate_trails"
    bl_label = "Generate Renderable Trails"
    bl_description = "Create Cycles/EEVEE render-visible animated trails for the selected burst"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.projectile_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst first.")
            return {"CANCELLED"}
        burst = settings.bursts[settings.active_burst_index]
        try:
            count = preview.generate_renderable_trails(context, burst)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Generated %d renderable animated trail(s) for burst %d." % (count, int(burst.frame)))
        return {"FINISHED"}


class PROJECTILEPRO_OT_remove_trails(bpy.types.Operator):
    bl_idname = "projectile_pro.remove_trails"
    bl_label = "Remove Renderable Trails"
    bl_description = "Remove renderable trail curves for the selected burst"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.projectile_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst first.")
            return {"CANCELLED"}
        burst = settings.bursts[settings.active_burst_index]
        removed = preview.delete_renderable_trails(
            int(burst.frame), context.scene, burst.robot_id
        )
        self.report({"INFO"}, "Removed %d renderable trail(s) for burst %d." % (removed, int(burst.frame)))
        return {"FINISHED"}


class PROJECTILEPRO_OT_check_sync(bpy.types.Operator):
    bl_idname = "projectile_pro.check_sync"
    bl_label = "Check Sync"
    bl_description = "Verify whether any burst's robot or target animation has changed since it was last built"

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        stale = 0
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            for burst in settings.bursts:
                try:
                    _, _, _, sig = rigging.compute_burst_poses(context, scene, burst)
                except RuntimeError:
                    continue
                if burst.pose_signature and sig != burst.pose_signature:
                    burst.status = "STALE"
                    burst.status_message = "Animation changed — click Rebuild to update."
                    stale += 1
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        if stale:
            self.report({"WARNING"}, "%d burst(s) are out of sync with current animation. Click Rebuild All." % stale)
        else:
            self.report({"INFO"}, "All %d burst(s) are in sync." % len(settings.bursts))
        return {"FINISHED"}


class PROJECTILEPRO_OT_create_or_select_target(bpy.types.Operator):
    bl_idname = "projectile_pro.create_or_select_target"
    bl_label = "Create / Select Target"
    bl_description = "Create a movable Target empty (or select the active target in the 3D Viewport)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        target = rigging.ensure_default_target(scene, settings)
        for obj in list(context.selected_objects):
            obj.select_set(False)
        if target.name in context.view_layer.objects:
            target.hide_viewport = False
            target.select_set(True)
            context.view_layer.objects.active = target
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        self.report({"INFO"}, "Selected target '%s' — press G in the viewport to move it." % target.name)
        return {"FINISHED"}


class PROJECTILEPRO_OT_import_legacy(bpy.types.Operator):
    bl_idname = "projectile_pro.import_legacy"
    bl_label = "Import Legacy Ball_sim Setup"
    bl_description = "Auto-detect Ball_sim, Muzzle_emitter, Target, Projectile.001 and import all legacy keyed bursts"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.projectile_shooter_pro
        ball = bpy.data.objects.get("Ball_sim")
        muzzle = bpy.data.objects.get("Muzzle_emitter") or next(
            (o for o in bpy.data.objects if o.name.startswith("Muzzle_e")), None
        )
        target = bpy.data.objects.get("Target")
        projectile = bpy.data.objects.get("Projectile.001") or bpy.data.objects.get("Projectile_ball")

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        imported = 0
        try:
            import_values = {
                "shot_count": max(1, int(round(float(ball.get("Shot Count", 4))))) if ball else 4,
                "speed": float(ball.get("Projectile Speed", 600.0)) if ball else 600.0,
                "angle": float(ball.get("Output Angle", 57.0)) if ball else 57.0,
                "spacing": max(1, min(60, int(round(float(ball.get("Shot Spacing", 7)))))) if ball else 7,
                "height_offset": float(ball.get("Aim Height Offset", 0.0)) if ball else 0.0,
            }
            if muzzle:
                settings.muzzle_object = muzzle
            if target:
                settings.target_object = target
            if projectile:
                settings.projectile_object = projectile
            if ball:
                settings.gn_object = ball
                # Discover legacy burst frames from GeometryNodes Socket_2 curve
                modifier = ball.modifiers.get("GeometryNodes")
                if modifier and modifier.type == "NODES":
                    path = 'modifiers["%s"]["Socket_2"]' % modifier.name
                    curve = next((fc for fc in rigging.action_curves(ball) if fc.data_path == path), None)
                    if curve:
                        frames = sorted(
                            set(
                                int(round(pt.co.x))
                                for pt in curve.keyframe_points
                                if scene.frame_start < round(pt.co.x) <= scene.frame_end
                            )
                        )
                        existing_frames = {int(b.frame) for b in settings.bursts}
                        for f in frames:
                            if f in existing_frames:
                                continue
                            b = settings.bursts.add()
                            b.frame = f
                            b.shot_count = max(
                                1,
                                int(round(float(ball.get("Burst_%d_Shots" % f, import_values["shot_count"])))),
                            )
                            b.speed = float(ball.get("Burst_%d_Speed" % f, import_values["speed"]))
                            b.angle = float(ball.get("Burst_%d_Angle" % f, import_values["angle"]))
                            b.spacing = max(1, min(60, int(round(float(ball.get("Burst_%d_Spacing" % f, import_values["spacing"]))))))
                            b.height_offset = float(ball.get("Burst_%d_Height" % f, import_values["height_offset"]))
                            b.mass = float(ball.get("Burst_%d_Mass" % f, b.mass))
                            b.friction = float(ball.get("Burst_%d_Friction" % f, b.friction))
                            b.restitution = float(ball.get("Burst_%d_Restitution" % f, b.restitution))
                            b.gn_gravity = float(ball.get("Burst_%d_Gravity" % f, 981.0))
                            b.gn_pitch_trim = float(ball.get("Burst_%d_Pitch" % f, 0.0))
                            imported += 1
                        _sort_bursts(settings)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        if settings.muzzle_object and settings.target_object and settings.projectile_object and settings.bursts:
            bpy.ops.projectile_pro.rebuild_all()
        else:
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)

        self.report({"INFO"}, "Imported legacy setup (%d burst(s) migrated)." % imported)
        return {"FINISHED"}


CLASSES = (
    PROJECTILEPRO_OT_initialize_scene,
    PROJECTILEPRO_OT_add_robot,
    PROJECTILEPRO_OT_remove_robot,
    PROJECTILEPRO_OT_key_burst,
    PROJECTILEPRO_OT_clone_burst,
    PROJECTILEPRO_OT_move_burst,
    PROJECTILEPRO_OT_remove_burst,
    PROJECTILEPRO_OT_restore_bursts,
    PROJECTILEPRO_OT_jump_to_burst,
    PROJECTILEPRO_OT_rebuild_selected,
    PROJECTILEPRO_OT_rebuild_all,
    PROJECTILEPRO_OT_bake_to_keyframes,
    PROJECTILEPRO_OT_generate_trails,
    PROJECTILEPRO_OT_remove_trails,
    PROJECTILEPRO_OT_check_sync,
    PROJECTILEPRO_OT_create_or_select_target,
    PROJECTILEPRO_OT_import_legacy,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        if hasattr(cls, "bl_rna"):
            bpy.utils.unregister_class(cls)