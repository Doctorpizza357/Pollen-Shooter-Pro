import json
import re
import bpy
from bpy.props import IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from . import physics, preview, properties, rigging

_RB_NAME_RE = re.compile(r"^(?:Projectile|Pollen)_RB_Burst_(\d+)_(\d+)$")


def _copy_burst_fields(src, dst):
    """Copy all configurable parameters from one burst item to another."""
    fields = (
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


def _sort_bursts(settings, focus_frame=None):
    """Sort burst items chronologically by start frame while preserving selection."""
    if not settings.bursts:
        settings.active_burst_index = 0
        return
    if focus_frame is None and 0 <= settings.active_burst_index < len(settings.bursts):
        focus_frame = int(settings.bursts[settings.active_burst_index].frame)

    snapshots = []
    for b in settings.bursts:
        snap = {"frame": int(b.frame)}
        for field in (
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

    snapshots.sort(key=lambda item: item["frame"])
    settings.bursts.clear()
    new_active = 0
    for idx, snap in enumerate(snapshots):
        item = settings.bursts.add()
        for k, v in snap.items():
            setattr(item, k, v)
        if focus_frame is not None and snap["frame"] == int(focus_frame):
            new_active = idx
    settings.active_burst_index = new_active


def rehydrate_bursts_from_scene(scene, rebuild_missing_previews=True):
    """Recover burst entries and markers from projectile objects or legacy Ball_sim data."""
    if not hasattr(scene, "pollen_shooter_pro"):
        return 0
    settings = scene.pollen_shooter_pro
    ball = settings.gn_object or bpy.data.objects.get("Ball_sim")

    # Group existing rigid-body projectile objects by burst frame
    burst_objs_by_frame = {}
    for obj in bpy.data.objects:
        match = _RB_NAME_RE.match(obj.name)
        if match:
            f = int(match.group(1))
            burst_objs_by_frame.setdefault(f, []).append(obj)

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

    all_frames = sorted(set(burst_objs_by_frame.keys()) | legacy_frames)
    existing_frames = {int(b.frame) for b in settings.bursts}
    recovered = 0

    prev_sup = properties.SUPPRESS_UPDATES
    properties.SUPPRESS_UPDATES = True
    try:
        for f in all_frames:
            if f in existing_frames:
                continue
            objs = sorted(burst_objs_by_frame.get(f, []), key=lambda o: o.name)
            b = settings.bursts.add()
            b.frame = f
            stored_shot_count = (
                int(round(float(ball.get("Burst_%d_Shots" % f, settings.default_shot_count))))
                if ball
                else settings.default_shot_count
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

            if ball is not None:
                b.speed = float(ball.get("Burst_%d_Speed" % f, settings.default_speed))
                b.angle = float(ball.get("Burst_%d_Angle" % f, settings.default_angle))
                b.spacing = inferred_spacing or max(1, min(60, int(round(float(ball.get("Burst_%d_Spacing" % f, settings.default_spacing))))))
                b.height_offset = float(ball.get("Burst_%d_Height" % f, settings.default_height_offset))
                b.mass = float(ball.get("Burst_%d_Mass" % f, settings.default_mass))
                b.friction = float(ball.get("Burst_%d_Friction" % f, settings.default_friction))
                b.restitution = float(ball.get("Burst_%d_Restitution" % f, settings.default_restitution))
                b.gn_gravity = float(ball.get("Burst_%d_Gravity" % f, 981.0))
                b.gn_pitch_trim = float(ball.get("Burst_%d_Pitch" % f, 0.0))
            else:
                b.spacing = inferred_spacing or settings.default_spacing
                b.speed = settings.default_speed
                b.angle = settings.default_angle
                b.height_offset = settings.default_height_offset
                rigid = next((o.rigid_body for o in objs if o.rigid_body), None)
                b.mass = rigid.mass if rigid else settings.default_mass
                b.friction = rigid.friction if rigid else settings.default_friction
                b.restitution = rigid.restitution if rigid else settings.default_restitution

            b.is_baked = bool(objs) and all(bool(o.get("pollen_baked")) for o in objs)
            recovered += 1

        _sort_bursts(settings)
        settings.active_burst_index = min(max(0, settings.active_burst_index), max(0, len(settings.bursts) - 1))
    finally:
        properties.SUPPRESS_UPDATES = prev_sup

    physics.sync_timeline_markers(scene)
    if rebuild_missing_previews and settings.muzzle_object and settings.target_object:
        for b in settings.bursts:
            has_preview = any(
                obj.get("pollen_trajectory_preview")
                and not obj.get("pollen_live_trajectory")
                and int(obj.get("pollen_burst_frame", -1)) == int(b.frame)
                for obj in scene.objects
            )
            if not has_preview:
                try:
                    preview.update_burst_preview(bpy.context, b)
                except Exception:
                    pass
    return recovered


class POLLENPRO_OT_initialize_scene(bpy.types.Operator):
    bl_idname = "pollen_pro.initialize_scene"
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


class POLLENPRO_OT_key_burst(bpy.types.Operator):
    bl_idname = "pollen_pro.key_burst"
    bl_label = "Key Burst Here"
    bl_description = "Add a new projectile burst at the current timeline playhead"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        rigging.resolve_scene_objects(scene)
        frame = int(scene.frame_current)

        if frame <= scene.frame_start:
            self.report({"ERROR"}, "Choose a frame after the scene start frame.")
            return {"CANCELLED"}
        if any(int(b.frame) == frame for b in settings.bursts):
            self.report({"ERROR"}, "A burst already exists at frame %d." % frame)
            return {"CANCELLED"}

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            burst = settings.bursts.add()
            burst.frame = frame
            burst.shot_count = settings.default_shot_count
            burst.spacing = settings.default_spacing
            burst.speed = settings.default_speed
            burst.angle = settings.default_angle
            burst.target_entry_angle = settings.target_entry_angle
            burst.height_offset = settings.default_height_offset
            burst.mass = settings.default_mass
            burst.friction = settings.default_friction
            burst.restitution = settings.default_restitution
            burst.linear_drag = settings.default_linear_drag
            burst.backspin_rpm = settings.default_backspin_rpm
            _sort_bursts(settings, focus_frame=frame)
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


class POLLENPRO_OT_clone_burst(bpy.types.Operator):
    bl_idname = "pollen_pro.clone_burst"
    bl_label = "Clone to Playhead"
    bl_description = "Duplicate the selected burst's settings to a new burst at the current playhead"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst to clone.")
            return {"CANCELLED"}
        frame = int(scene.frame_current)
        if frame <= scene.frame_start:
            self.report({"ERROR"}, "Move the playhead past the scene start frame.")
            return {"CANCELLED"}
        if any(int(b.frame) == frame for b in settings.bursts):
            self.report({"ERROR"}, "A burst already exists at frame %d." % frame)
            return {"CANCELLED"}

        src_idx = settings.active_burst_index
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            dst = settings.bursts.add()
            src = settings.bursts[src_idx]
            dst.frame = frame
            _copy_burst_fields(src, dst)
            _sort_bursts(settings, focus_frame=frame)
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


class POLLENPRO_OT_move_burst(bpy.types.Operator):
    bl_idname = "pollen_pro.move_burst"
    bl_label = "Move to Playhead"
    bl_description = "Move the selected burst to the current playhead and rebuild from robot motion"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst to move.")
            return {"CANCELLED"}

        burst = settings.bursts[settings.active_burst_index]
        old_frame = int(burst.frame)
        new_frame = int(scene.frame_current)
        if new_frame <= scene.frame_start:
            self.report({"ERROR"}, "Move the playhead past the scene start frame.")
            return {"CANCELLED"}
        if new_frame == old_frame:
            self.report({"INFO"}, "Burst is already at frame %d." % new_frame)
            return {"CANCELLED"}
        if any(int(b.frame) == new_frame for b in settings.bursts):
            self.report({"ERROR"}, "Another burst already exists at frame %d." % new_frame)
            return {"CANCELLED"}

        had_trails = preview.delete_renderable_trails(old_frame, scene) > 0
        physics.delete_burst_pool(old_frame, scene)
        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            burst.frame = new_frame
            _sort_bursts(settings, focus_frame=new_frame)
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


class POLLENPRO_OT_remove_burst(bpy.types.Operator):
    bl_idname = "pollen_pro.remove_burst"
    bl_label = "Remove Burst"
    bl_description = "Delete the selected burst, its projectiles, and its preview curve"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        idx = int(settings.active_burst_index)
        if not (0 <= idx < len(settings.bursts)):
            self.report({"ERROR"}, "No burst selected.")
            return {"CANCELLED"}

        frame = int(settings.bursts[idx].frame)
        removed = physics.delete_burst_pool(frame, scene)
        preview.delete_renderable_trails(frame, scene)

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


class POLLENPRO_OT_restore_bursts(bpy.types.Operator):
    bl_idname = "pollen_pro.restore_bursts"
    bl_label = "Restore Bursts from Scene"
    bl_description = "Scan existing projectile objects and restore burst entries and timeline markers"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        count = rehydrate_bursts_from_scene(context.scene, rebuild_missing_previews=True)
        self.report({"INFO"}, "Restored %d burst(s) from scene." % count)
        return {"FINISHED"}


class POLLENPRO_OT_jump_to_burst(bpy.types.Operator):
    bl_idname = "pollen_pro.jump_to_burst"
    bl_label = "Jump to Burst"
    bl_description = "Jump the timeline playhead to this burst's start frame"
    bl_options = {"INTERNAL"}

    burst_frame: IntProperty(default=1)

    def execute(self, context):
        context.scene.frame_set(int(self.burst_frame))
        return {"FINISHED"}


class POLLENPRO_OT_rebuild_selected(bpy.types.Operator):
    bl_idname = "pollen_pro.rebuild_selected"
    bl_label = "Rebuild Selected Burst"
    bl_description = "Rebuild the selected burst's rigid bodies and preview from current robot motion"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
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


class POLLENPRO_OT_rebuild_all(bpy.types.Operator):
    bl_idname = "pollen_pro.rebuild_all"
    bl_label = "Rebuild All / Unbake"
    bl_description = "Rebuild every burst from current robot motion (restores live physics if baked)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        try:
            rigging.clear_eval_cache()
            # Clean up any legacy wind effectors left over from v1.x
            for obj in list(bpy.data.objects):
                if obj.name.startswith("Pollen_RB_Wind_"):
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


class POLLENPRO_OT_bake_to_keyframes(bpy.types.Operator):
    bl_idname = "pollen_pro.bake_to_keyframes"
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


class POLLENPRO_OT_generate_trails(bpy.types.Operator):
    bl_idname = "pollen_pro.generate_trails"
    bl_label = "Generate Renderable Trails"
    bl_description = "Create Cycles/EEVEE render-visible animated trails for the selected burst"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.pollen_shooter_pro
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


class POLLENPRO_OT_remove_trails(bpy.types.Operator):
    bl_idname = "pollen_pro.remove_trails"
    bl_label = "Remove Renderable Trails"
    bl_description = "Remove renderable trail curves for the selected burst"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.pollen_shooter_pro
        if not (0 <= settings.active_burst_index < len(settings.bursts)):
            self.report({"ERROR"}, "Select a burst first.")
            return {"CANCELLED"}
        burst = settings.bursts[settings.active_burst_index]
        removed = preview.delete_renderable_trails(int(burst.frame), context.scene)
        self.report({"INFO"}, "Removed %d renderable trail(s) for burst %d." % (removed, int(burst.frame)))
        return {"FINISHED"}


class POLLENPRO_OT_check_sync(bpy.types.Operator):
    bl_idname = "pollen_pro.check_sync"
    bl_label = "Check Sync"
    bl_description = "Verify whether any burst's robot or target animation has changed since it was last built"

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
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


class POLLENPRO_OT_create_or_select_target(bpy.types.Operator):
    bl_idname = "pollen_pro.create_or_select_target"
    bl_label = "Create / Select Target"
    bl_description = "Create a movable Target empty (or select the active target in the 3D Viewport)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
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


class POLLENPRO_OT_import_legacy(bpy.types.Operator):
    bl_idname = "pollen_pro.import_legacy"
    bl_label = "Import Legacy Ball_sim Setup"
    bl_description = "Auto-detect Ball_sim, Muzzle_emitter, Target, Pollen.001 and import all legacy keyed bursts"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        settings = scene.pollen_shooter_pro
        ball = bpy.data.objects.get("Ball_sim")
        muzzle = bpy.data.objects.get("Muzzle_emitter") or next(
            (o for o in bpy.data.objects if o.name.startswith("Muzzle_e")), None
        )
        target = bpy.data.objects.get("Target")
        pollen = bpy.data.objects.get("Pollen.001") or bpy.data.objects.get("Pollen_ball")

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        imported = 0
        try:
            if muzzle:
                settings.muzzle_object = muzzle
            if target:
                settings.target_object = target
            if pollen:
                settings.projectile_object = pollen
            if ball:
                settings.gn_object = ball
                if "Shot Count" in ball:
                    settings.default_shot_count = max(
                        1,
                        int(round(float(ball["Shot Count"]))),
                    )
                if "Projectile Speed" in ball:
                    settings.default_speed = float(ball["Projectile Speed"])
                if "Output Angle" in ball:
                    settings.default_angle = float(ball["Output Angle"])
                if "Shot Spacing" in ball:
                    settings.default_spacing = max(1, min(60, int(round(float(ball["Shot Spacing"])))))
                if "Aim Height Offset" in ball:
                    settings.default_height_offset = float(ball["Aim Height Offset"])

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
                                int(round(float(ball.get("Burst_%d_Shots" % f, settings.default_shot_count)))),
                            )
                            b.speed = float(ball.get("Burst_%d_Speed" % f, settings.default_speed))
                            b.angle = float(ball.get("Burst_%d_Angle" % f, settings.default_angle))
                            b.spacing = max(1, min(60, int(round(float(ball.get("Burst_%d_Spacing" % f, settings.default_spacing))))))
                            b.height_offset = float(ball.get("Burst_%d_Height" % f, settings.default_height_offset))
                            b.mass = float(ball.get("Burst_%d_Mass" % f, settings.default_mass))
                            b.friction = float(ball.get("Burst_%d_Friction" % f, settings.default_friction))
                            b.restitution = float(ball.get("Burst_%d_Restitution" % f, settings.default_restitution))
                            b.gn_gravity = float(ball.get("Burst_%d_Gravity" % f, 981.0))
                            b.gn_pitch_trim = float(ball.get("Burst_%d_Pitch" % f, 0.0))
                            imported += 1
                        _sort_bursts(settings)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        if settings.muzzle_object and settings.target_object and settings.projectile_object and settings.bursts:
            bpy.ops.pollen_pro.rebuild_all()
        else:
            preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)

        self.report({"INFO"}, "Imported legacy setup (%d burst(s) migrated)." % imported)
        return {"FINISHED"}


class POLLENPRO_OT_export_preset(bpy.types.Operator, ExportHelper):
    bl_idname = "pollen_pro.export_preset"
    bl_label = "Save Shooter Preset"
    bl_description = "Save current global shooter defaults and hardware limits to a JSON preset file"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.pollen_shooter_pro
        data = {
            "aim_mode": s.aim_mode,
            "default_shot_count": s.default_shot_count,
            "default_spacing": s.default_spacing,
            "default_speed": s.default_speed,
            "default_angle": s.default_angle,
            "target_entry_angle": s.target_entry_angle,
            "default_height_offset": s.default_height_offset,
            "default_mass": s.default_mass,
            "default_friction": s.default_friction,
            "default_restitution": s.default_restitution,
            "default_linear_drag": s.default_linear_drag,
            "default_backspin_rpm": s.default_backspin_rpm,
            "use_hardware_limits": s.use_hardware_limits,
            "min_speed": s.min_speed,
            "max_speed": s.max_speed,
            "min_angle": s.min_angle,
            "max_angle": s.max_angle,
        }
        with open(self.filepath, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        self.report({"INFO"}, "Saved shooter preset to %s" % self.filepath)
        return {"FINISHED"}


class POLLENPRO_OT_import_preset(bpy.types.Operator, ImportHelper):
    bl_idname = "pollen_pro.import_preset"
    bl_label = "Load Shooter Preset"
    bl_description = "Load global shooter defaults and hardware limits from a JSON preset file"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.pollen_shooter_pro
        try:
            with open(self.filepath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.report({"ERROR"}, "Could not read preset: %s" % str(exc))
            return {"CANCELLED"}

        prev_sup = properties.SUPPRESS_UPDATES
        properties.SUPPRESS_UPDATES = True
        try:
            for key, val in data.items():
                if hasattr(s, key):
                    setattr(s, key, val)
        finally:
            properties.SUPPRESS_UPDATES = prev_sup

        if s.bursts:
            if s.auto_rebuild_on_edit:
                bpy.ops.pollen_pro.rebuild_all()
            else:
                for burst in s.bursts:
                    burst.status = "STALE"
                    burst.status_message = "Preset settings changed — click Rebuild All to update physics."
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        self.report({"INFO"}, "Loaded shooter preset from %s" % self.filepath)
        return {"FINISHED"}


CLASSES = (
    POLLENPRO_OT_initialize_scene,
    POLLENPRO_OT_key_burst,
    POLLENPRO_OT_clone_burst,
    POLLENPRO_OT_move_burst,
    POLLENPRO_OT_remove_burst,
    POLLENPRO_OT_restore_bursts,
    POLLENPRO_OT_jump_to_burst,
    POLLENPRO_OT_rebuild_selected,
    POLLENPRO_OT_rebuild_all,
    POLLENPRO_OT_bake_to_keyframes,
    POLLENPRO_OT_generate_trails,
    POLLENPRO_OT_remove_trails,
    POLLENPRO_OT_check_sync,
    POLLENPRO_OT_create_or_select_target,
    POLLENPRO_OT_import_legacy,
    POLLENPRO_OT_export_preset,
    POLLENPRO_OT_import_preset,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        if hasattr(cls, "bl_rna"):
            bpy.utils.unregister_class(cls)