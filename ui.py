import bpy
from . import properties


def _has_non_uniform_scale(obj):
    if obj is None:
        return False
    sx, sy, sz = obj.scale
    return abs(sx - sy) > 1e-3 or abs(sy - sz) > 1e-3 or abs(sx - 1.0) > 1e-2


class PROJECTILEPRO_UL_bursts(bpy.types.UIList):
    bl_idname = "PROJECTILEPRO_UL_bursts"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        status_icons = {
            "OK": "CHECKMARK",
            "WARN": "ERROR",
            "ERROR": "CANCEL",
            "STALE": "FILE_REFRESH",
        }
        row = layout.row(align=True)
        jump = row.operator(
            "projectile_pro.jump_to_burst",
            text="F%d" % int(item.frame),
            icon="TIME",
            emboss=False,
        )
        jump.burst_frame = int(item.frame)
        row.label(text="%d shot%s" % (item.shot_count, "" if item.shot_count == 1 else "s"))
        if item.target_override:
            row.label(text=item.target_override.name, icon="TRACKER")
        row.label(
            text=properties.get_robot_name(data, item.robot_id),
            icon="OUTLINER_OB_ARMATURE",
        )
        if item.is_baked:
            row.label(text="Baked", icon="KEYFRAME_HLT")
        row.label(text="", icon=status_icons.get(item.status, "DOT"))


class PROJECTILEPRO_UL_robots(bpy.types.UIList):
    bl_idname = "PROJECTILEPRO_UL_robots"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="OUTLINER_OB_ARMATURE")


class VIEW3D_PT_projectile_pro_main(bpy.types.Panel):
    bl_label = "Projectile Shooter Pro"
    bl_idname = "VIEW3D_PT_projectile_pro_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Projectile"

    def draw(self, context):
        layout = self.layout
        s = context.scene.projectile_shooter_pro
        active_robot_id = properties.get_active_robot_id(s)
        try:
            active_config = properties.get_robot_config(s, active_robot_id)
        except RuntimeError:
            active_config = s
        layout.label(
            text="Active Robot: %s" % properties.get_robot_name(
                s, active_robot_id
            ),
            icon="OUTLINER_OB_ARMATURE",
        )

        # Prominent one-click initializer when scene objects aren't wired yet
        if (
            active_config.muzzle_object is None
            or active_config.target_object is None
            or active_config.projectile_object is None
        ):
            init_box = layout.box()
            if active_robot_id == properties.DEFAULT_ROBOT_ID:
                init_box.label(text="Scene not initialized yet", icon="INFO")
                init_row = init_box.row()
                init_row.scale_y = 1.35
                init_row.operator(
                    "projectile_pro.initialize_scene",
                    text="Initialize Projectile Scene",
                    icon="ADD",
                )
            else:
                init_box.label(text="Configure this robot in Scene Setup.", icon="INFO")

        # Viewport controls
        box = layout.box()
        toggles = box.row(align=True)
        toggles.prop(s, "show_previews", text="Previews", icon="HIDE_OFF" if s.show_previews else "HIDE_ON", toggle=True)
        toggles.prop(s, "show_live_preview", text="Live Arc", icon="CURVE_BEZCURVE", toggle=True)
        toggles2 = box.row(align=True)
        toggles2.prop(s, "show_timeline_markers", text="Markers", icon="MARKER_HLT", toggle=True)
        toggles2.prop(s, "sync_lead_target", text="Lead Target", icon="TRACKER", toggle=True)

        # Primary actions
        act = layout.row(align=True)
        act.scale_y = 1.25
        act.operator("projectile_pro.key_burst", text="Key Burst Here", icon="KEY_HLT")
        act.operator("projectile_pro.rebuild_all", text="Rebuild All", icon="FILE_REFRESH")

        act2 = layout.row(align=True)
        act2.operator("projectile_pro.bake_to_keyframes", text="Bake to Keyframes", icon="KEYFRAME_HLT")
        act2.operator("projectile_pro.check_sync", text="Check Sync", icon="CHECKMARK")

        # Burst list
        layout.label(text="Bursts (%d)" % len(s.bursts))
        list_row = layout.row()
        list_row.template_list("PROJECTILEPRO_UL_bursts", "", s, "bursts", s, "active_burst_index", rows=4)

        col = list_row.column(align=True)
        col.operator("projectile_pro.key_burst", text="", icon="ADD")
        col.operator("projectile_pro.remove_burst", text="", icon="REMOVE")
        col.separator()
        col.operator("projectile_pro.clone_burst", text="", icon="DUPLICATE")
        col.operator("projectile_pro.move_burst", text="", icon="PLAY")
        col.operator("projectile_pro.restore_bursts", text="", icon="RECOVER_LAST")

        # Selected burst inspector
        if 0 <= s.active_burst_index < len(s.bursts):
            burst = s.bursts[s.active_burst_index]
            ibox = layout.box()
            head = ibox.row(align=True)
            head.label(text="Burst @ Frame %d" % int(burst.frame), icon="MODIFIER")
            head.operator("projectile_pro.move_burst", text="Move Here", icon="PLAY")
            head.operator("projectile_pro.rebuild_selected", text="Rebuild", icon="FILE_REFRESH")

            if burst.status_message:
                warn_icon = "CANCEL" if burst.status == "ERROR" else "INFO"
                ibox.label(text=burst.status_message, icon=warn_icon)

            ibox.prop(burst, "robot_id", text="Robot")
            ibox.prop(burst, "aim_mode")
            effective_aim_mode = burst.aim_mode
            grid = ibox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            grid.prop(burst, "shot_count")
            grid.prop(burst, "spacing")
            if effective_aim_mode != "TARGET_ENTRY":
                grid.prop(burst, "speed")
                grid.prop(burst, "angle")
            if effective_aim_mode == "TARGET_ENTRY":
                ibox.prop(burst, "target_entry_angle")
            ibox.prop(burst, "height_offset")
            ibox.prop(burst, "target_override")

            # Physics sub-panel
            p_head, p_body = ibox.panel("projectile_pro_burst_physics", default_closed=True)
            p_head.label(text="Rigid Body & Spin")
            if p_body is not None:
                pgrid = p_body.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                pgrid.prop(burst, "mass")
                pgrid.prop(burst, "friction")
                pgrid.prop(burst, "restitution")
                pgrid.prop(burst, "linear_drag")
                p_body.prop(burst, "backspin_rpm")

            # Realism sub-panel
            r_head, r_body = ibox.panel("projectile_pro_burst_realism", default_closed=True)
            r_head.label(text="Realism (Spread & Droop)")
            if r_body is not None:
                r_body.prop(burst, "speed_jitter_pct")
                r_body.prop(burst, "angle_spread_deg")
                r_body.prop(burst, "flywheel_droop_pct")
                r_body.prop(burst, "random_seed")

            trail_row = ibox.row(align=True)
            trail_row.operator("projectile_pro.generate_trails", text="Generate Trails", icon="OUTLINER_OB_CURVE")
            trail_row.operator("projectile_pro.remove_trails", text="Remove Trails", icon="TRASH")


class VIEW3D_PT_projectile_pro_setup(bpy.types.Panel):
    bl_label = "Scene Setup & Limits"
    bl_idname = "VIEW3D_PT_projectile_pro_setup"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Projectile"
    bl_parent_id = "VIEW3D_PT_projectile_pro_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.projectile_shooter_pro

        layout.operator(
            "projectile_pro.initialize_scene",
            text="Initialize / Auto-Setup Scene",
            icon="ADD",
        )
        layout.separator()

        robots_box = layout.box()
        robots_box.label(text="Robot Profiles", icon="OUTLINER_OB_ARMATURE")
        robot_list = robots_box.row()
        robot_list.template_list(
            "PROJECTILEPRO_UL_robots",
            "",
            s,
            "robots",
            s,
            "active_robot_index",
            rows=2,
        )
        robot_buttons = robot_list.column(align=True)
        robot_buttons.operator("projectile_pro.add_robot", text="", icon="ADD")
        robot_buttons.operator("projectile_pro.remove_robot", text="", icon="REMOVE")
        if 0 <= s.active_robot_index < len(s.robots):
            robot = s.robots[s.active_robot_index]
            rbox = robots_box.box()
            rbox.prop(robot, "name")
            rbox.prop(robot, "preview_color")
            rbox.prop(robot, "hood_object")
            rbox.prop(robot, "muzzle_object")
            rbox.prop(robot, "velocity_ref_object")
            rbox.prop(robot, "target_object")
            rbox.prop(robot, "projectile_object")
            rbox.prop(robot, "lead_target_object")
            rbox.label(text="Assign this lead target to the robot's turret tracking constraint.", icon="INFO")
            rbox.prop(robot, "use_hardware_limits")
            if robot.use_hardware_limits:
                limits = rbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                limits.prop(robot, "min_speed")
                limits.prop(robot, "max_speed")
                limits.prop(robot, "min_angle")
                limits.prop(robot, "max_angle")
        robots_box.separator()

        global_box = layout.box()
        global_box.label(text="Scene Setup", icon="SETTINGS")
        global_box.prop(s, "muzzle_object")
        global_box.prop(s, "hood_object")
        global_box.prop(s, "hood_pitch_scale")
        global_box.prop(s, "velocity_ref_object")
        tgt_row = global_box.row(align=True)
        tgt_row.prop(s, "target_object")
        tgt_row.operator("projectile_pro.create_or_select_target", text="", icon="RESTRICT_SELECT_OFF")
        global_box.prop(s, "projectile_object")
        global_box.prop(s, "gn_object")

        # Scene health checks
        if context.scene.rigidbody_world is None:
            global_box.label(text="Rigid Body World will be auto-created.", icon="INFO")
        if s.muzzle_object is None:
            global_box.label(text="Assign a Muzzle object above.", icon="ERROR")
        if s.projectile_object is None:
            global_box.label(text="Assign a Projectile Mesh object above.", icon="ERROR")
        if _has_non_uniform_scale(s.muzzle_object):
            global_box.label(text="Warning: Muzzle has unapplied scale.", icon="ERROR")
        if _has_non_uniform_scale(s.projectile_object):
            global_box.label(text="Tip: Apply scale on Projectile for clean collisions.", icon="INFO")

        global_box.separator()
        global_box.operator("projectile_pro.import_legacy", text="Import Legacy Ball_sim Setup", icon="IMPORT")
        global_box.prop(s, "auto_rebuild_on_edit")

        # Hardware limits
        lbox = global_box.box()
        lbox.prop(s, "use_hardware_limits")
        if s.use_hardware_limits:
            row1 = lbox.row(align=True)
            row1.prop(s, "min_speed")
            row1.prop(s, "max_speed")
            row2 = lbox.row(align=True)
            row2.prop(s, "min_angle")
            row2.prop(s, "max_angle")

class VIEW3D_PT_projectile_pro_telemetry(bpy.types.Panel):
    bl_label = "Ballistic Telemetry"
    bl_idname = "VIEW3D_PT_projectile_pro_telemetry"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Projectile"
    bl_parent_id = "VIEW3D_PT_projectile_pro_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.projectile_shooter_pro
        fps = float(context.scene.render.fps) / float(context.scene.render.fps_base)

        live_box = layout.box()
        try:
            config = properties.get_robot_config(s, properties.get_active_robot_id(s))
        except RuntimeError:
            config = s
        live_box.label(text="Live Playhead Pose (%s)" % config.live_status, icon="PLAY")
        col = live_box.column(align=True)
        col.label(text="Solved Launch Speed: %.1f u/s" % config.live_speed)
        col.label(text="Solved Launch Angle: %.1f deg" % config.live_angle)
        col.label(text="Flight Time: %.2fs (%.1f f)" % (config.live_flight_time, config.live_flight_time * fps))
        col.label(text="Apex Height: %.2f" % config.live_apex)
        col.label(text="Entry Angle: %.1f deg" % config.live_entry_angle)

        if 0 <= s.active_burst_index < len(s.bursts):
            b = s.bursts[s.active_burst_index]
            bbox = layout.box()
            bbox.label(text="Selected Burst @ F%d" % int(b.frame), icon="TRACKER")
            bcol = bbox.column(align=True)
            bcol.label(text="Solved Launch Speed / Auto Power: %.1f u/s" % b.solved_speed)
            bcol.label(text="Solved Launch Angle / Auto Hood: %.1f deg" % b.solved_angle)
            bcol.label(text="Flight Time: %.2fs (%.1f f)" % (b.flight_time, b.flight_time * fps))
            bcol.label(text="Apex Height: %.2f" % b.apex_height)
            bcol.label(text="Entry Angle: %.1f deg" % b.entry_angle)


CLASSES = (
    PROJECTILEPRO_UL_bursts,
    PROJECTILEPRO_UL_robots,
    VIEW3D_PT_projectile_pro_main,
    VIEW3D_PT_projectile_pro_setup,
    VIEW3D_PT_projectile_pro_telemetry,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        if hasattr(cls, "bl_rna"):
            bpy.utils.unregister_class(cls)