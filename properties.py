import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

# Guard flag to suppress automatic rebuild callbacks during batch updates / migration
SUPPRESS_UPDATES = False
DEFAULT_ROBOT_ID = "DEFAULT"
_ROBOT_ENUM_ITEMS = []


def get_prefs(context=None):
    """Return the Projectile Shooter Pro preferences safely."""
    ctx = context or bpy.context
    addon = ctx.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def _on_preview_toggle(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import preview
    preview.apply_preview_visibility(context.scene)
    preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)


def _on_markers_toggle(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import physics
    physics.sync_timeline_markers(context.scene)


def _on_lead_toggle(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import rigging
    lead_targets = [
        obj for obj in bpy.data.objects
        if rigging.is_lead_target(obj)
    ]
    for empty in lead_targets:
        empty.hide_viewport = not self.sync_lead_target
    if self.sync_lead_target:
        rigging.sync_lead_target(context, context.scene)


def _on_burst_param_changed(self, context):
    if SUPPRESS_UPDATES:
        return
    settings = context.scene.projectile_shooter_pro
    if not settings.auto_rebuild_on_edit:
        self.status = "STALE"
        self.status_message = "Parameters changed — click Rebuild to update physics."
        return
    from . import physics, preview, rigging
    try:
        rigging.clear_eval_cache()
        rigging.sync_lead_target(context, context.scene)
        physics.rebuild_burst(context, self)
        preview.update_burst_preview(context, self)
        preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)
        physics.sync_timeline_markers(context.scene)
    except Exception as exc:
        self.status = "ERROR"
        self.status_message = str(exc)


def _robot_enum_items(self, context):
    global _ROBOT_ENUM_ITEMS
    scene = getattr(context, "scene", None) if context is not None else None
    if scene is None:
        scene = getattr(bpy.context, "scene", None)
    settings = getattr(scene, "projectile_shooter_pro", None) if scene is not None else None
    items = [
        (DEFAULT_ROBOT_ID, "Scene Setup", "Use the scene-wide object setup"),
    ]
    items.extend(
        (robot.uid, robot.name, "Use this robot's setup")
        for robot in getattr(settings, "robots", ())
        if robot.uid
    )
    _ROBOT_ENUM_ITEMS = items
    return _ROBOT_ENUM_ITEMS


def get_robot_profile(settings, robot_id):
    if not robot_id or robot_id == DEFAULT_ROBOT_ID:
        return None
    return next((robot for robot in settings.robots if robot.uid == robot_id), None)


def get_robot_config(settings, robot_id):
    if not robot_id or robot_id == DEFAULT_ROBOT_ID:
        return settings
    robot = get_robot_profile(settings, robot_id)
    if robot is None:
        raise RuntimeError("The burst refers to missing robot profile '%s'." % robot_id)
    return robot


def get_active_robot_id(settings):
    index = int(settings.active_robot_index)
    if 0 <= index < len(settings.robots):
        return settings.robots[index].uid
    return DEFAULT_ROBOT_ID


def get_robot_name(settings, robot_id):
    if not robot_id or robot_id == DEFAULT_ROBOT_ID:
        return "Scene Setup"
    robot = get_robot_profile(settings, robot_id)
    return robot.name if robot is not None else "Missing Robot"


def _on_robot_profile_changed(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import physics, preview, rigging
    scene = context.scene
    settings = scene.projectile_shooter_pro
    related_bursts = [burst for burst in settings.bursts if burst.robot_id == self.uid]
    if related_bursts and not settings.auto_rebuild_on_edit:
        for burst in related_bursts:
            burst.status = "STALE"
            burst.status_message = "Robot settings changed — click Rebuild to update physics."
    else:
        try:
            rigging.clear_eval_cache()
            if related_bursts:
                rigging.sync_lead_target(context, scene, self.uid)
            for burst in related_bursts:
                try:
                    physics.rebuild_burst(context, burst)
                except Exception as exc:
                    burst.status = "ERROR"
                    burst.status_message = str(exc)
            if related_bursts:
                physics.sync_timeline_markers(scene)
        except Exception as exc:
            for burst in related_bursts:
                burst.status = "ERROR"
                burst.status_message = str(exc)
    preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)


def _on_active_robot_changed(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import preview
    preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)


def _on_scene_setup_changed(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import physics, preview, rigging
    scene = context.scene
    settings = scene.projectile_shooter_pro
    scene_bursts = [burst for burst in settings.bursts if burst.robot_id == DEFAULT_ROBOT_ID]
    if scene_bursts:
        if not settings.auto_rebuild_on_edit:
            for burst in scene_bursts:
                burst.status = "STALE"
                burst.status_message = "Scene setup changed — click Rebuild All to update physics."
        else:
            try:
                rigging.clear_eval_cache()
                rigging.sync_lead_target(context, scene)
            except Exception as exc:
                for burst in scene_bursts:
                    burst.status = "ERROR"
                    burst.status_message = str(exc)
            else:
                for burst in scene_bursts:
                    try:
                        physics.rebuild_burst(context, burst)
                    except Exception as exc:
                        burst.status = "ERROR"
                        burst.status_message = str(exc)
                physics.sync_timeline_markers(scene)
    preview.update_live_aim_preview(context, force=True, allow_frame_sample=True)


def _on_hood_object_changed(self, context):
    if SUPPRESS_UPDATES:
        return
    from . import physics
    settings = context.scene.projectile_shooter_pro
    if not settings.auto_rebuild_on_edit:
        for burst in settings.bursts:
            burst.status = "STALE"
            burst.status_message = "Shooter hood changed — click Rebuild All to update hood animation."
        return
    for burst in settings.bursts:
        try:
            physics.rebuild_burst(context, burst)
        except Exception as exc:
            burst.status = "ERROR"
            burst.status_message = str(exc)
    if settings.bursts:
        physics.sync_timeline_markers(context.scene)


class ProjectileShooterPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    color_valid: FloatVectorProperty(
        name="Valid Trajectory Color",
        subtype="COLOR",
        size=4,
        min=0.0,
        max=1.0,
        default=(0.0, 1.0, 1.0, 1.0),
    )
    color_warning: FloatVectorProperty(
        name="Limit Warning Color",
        subtype="COLOR",
        size=4,
        min=0.0,
        max=1.0,
        default=(1.0, 0.55, 0.0, 1.0),
    )
    color_unreachable: FloatVectorProperty(
        name="Unreachable Color",
        subtype="COLOR",
        size=4,
        min=0.0,
        max=1.0,
        default=(1.0, 0.15, 0.15, 1.0),
    )
    color_live: FloatVectorProperty(
        name="Live Aim Curve Color",
        subtype="COLOR",
        size=4,
        min=0.0,
        max=1.0,
        default=(1.0, 0.9, 0.0, 1.0),
    )
    preview_radius_scale: FloatProperty(
        name="Preview Line Thickness",
        description="Multiplier for trajectory curve bevel thickness",
        default=1.0,
        min=0.1,
        max=5.0,
    )
    lead_blend_frames: IntProperty(
        name="Lead Target Blend Frames",
        description="Frames before and after a burst to blend the lead target to/from the target",
        default=6,
        min=1,
        max=60,
    )
    lead_max_angle: FloatProperty(
        name="Lead Target Max Clamp (deg)",
        description="Maximum horizontal lead angle from Target to prevent turret 180-degree flips",
        default=75.0,
        min=10.0,
        max=120.0,
    )
    marker_prefix: StringProperty(
        name="Timeline Marker Prefix",
        default="Projectile Burst ",
    )

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Trajectory Preview Appearance", icon="CURVE_BEZCURVE")
        row = box.row(align=True)
        row.prop(self, "color_valid", text="Valid")
        row.prop(self, "color_warning", text="Limit Exceeded")
        row.prop(self, "color_unreachable", text="Unreachable")
        row.prop(self, "color_live", text="Live Aim")
        box.prop(self, "preview_radius_scale")

        box2 = layout.box()
        box2.label(text="Lead Target & Timeline", icon="TRACKER")
        row2 = box2.row(align=True)
        row2.prop(self, "lead_blend_frames")
        row2.prop(self, "lead_max_angle")
        box2.prop(self, "marker_prefix")


class ProjectileRobotProfile(bpy.types.PropertyGroup):
    name: StringProperty(name="Robot Name", default="Robot")
    uid: StringProperty(name="Robot ID", options={"HIDDEN"})
    hood_object: PointerProperty(
        name="Shooter Hood",
        description="Optional robot-specific hood; uses the Scene Setup hood when empty",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    muzzle_object: PointerProperty(
        name="Muzzle",
        description="Object defining this robot's projectile spawn location",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    velocity_ref_object: PointerProperty(
        name="Chassis / Velocity Ref",
        description="Optional object used to calculate this robot's motion",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    target_object: PointerProperty(
        name="Target",
        description="Target used unless a burst overrides it",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    projectile_object: PointerProperty(
        name="Projectile Mesh",
        description="Template mesh used for this robot's shots",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    lead_target_object: PointerProperty(
        name="Lead Target",
        description="Optional auto-keyed target for this robot's turret tracking constraint",
        type=bpy.types.Object,
        update=_on_robot_profile_changed,
    )
    preview_color: FloatVectorProperty(
        name="Preview Color",
        subtype="COLOR",
        size=4,
        min=0.0,
        max=1.0,
        default=(0.2, 0.8, 1.0, 1.0),
        update=_on_robot_profile_changed,
    )
    use_hardware_limits: BoolProperty(name="Enable Hardware Limits", default=False, update=_on_robot_profile_changed)
    min_speed: FloatProperty(name="Min Speed", default=100.0, min=0.0, max=5000.0, update=_on_robot_profile_changed)
    max_speed: FloatProperty(name="Max Speed", default=1200.0, min=0.0, max=5000.0, update=_on_robot_profile_changed)
    min_angle: FloatProperty(name="Min Angle", default=20.0, min=-89.0, max=89.0, update=_on_robot_profile_changed)
    max_angle: FloatProperty(name="Max Angle", default=75.0, min=-89.0, max=89.0, update=_on_robot_profile_changed)
    live_status: StringProperty(default="OK")
    live_speed: FloatProperty(default=0.0)
    live_angle: FloatProperty(default=0.0)
    live_flight_time: FloatProperty(default=0.0)
    live_apex: FloatProperty(default=0.0)
    live_entry_angle: FloatProperty(default=0.0)


class ProjectileBurstItem(bpy.types.PropertyGroup):
    frame: IntProperty(
        name="Start Frame",
        description="Timeline frame where the first shot in this burst fires",
        default=10,
        min=1,
    )
    robot_id: EnumProperty(
        name="Robot",
        description="Robot profile used to calculate and create this burst",
        items=_robot_enum_items,
        default=0,
        update=_on_burst_param_changed,
    )
    built_robot_id: StringProperty(
        name="Last Built Robot ID",
        options={"HIDDEN"},
    )
    shot_count: IntProperty(
        name="Shot Count",
        description="Number of shots; count is limited by the scene end frame and shot spacing",
        default=4,
        min=1,
        update=_on_burst_param_changed,
    )
    spacing: IntProperty(
        name="Shot Spacing (frames)",
        description="Frame interval between consecutive shots",
        default=7,
        min=1,
        max=60,
        update=_on_burst_param_changed,
    )
    aim_mode: EnumProperty(
        name="Aim Mode",
        description="Solver mode for this burst",
        items=(
            ("AUTO_SPEED", "Fixed Angle (Auto Speed)", "Hold output angle fixed and solve launch speed"),
            ("AUTO_ANGLE", "Fixed Speed (Auto Angle)", "Hold launch speed fixed and solve elevation angle"),
            ("MANUAL", "Manual (Fixed Speed & Angle)", "Use both speed and angle verbatim with 2D lead"),
            ("TARGET_ENTRY", "Target Entry Angle (Auto Power & Pitch)", "Solve launch power and pitch to pass through the target at the chosen entry angle"),
        ),
        default="AUTO_ANGLE",
        update=_on_burst_param_changed,
    )
    speed: FloatProperty(
        name="Launch Speed",
        description="Launch speed in scene units per second (used in Auto Angle & Manual modes)",
        default=600.0,
        min=0.0,
        max=5000.0,
        update=_on_burst_param_changed,
    )
    angle: FloatProperty(
        name="Output Angle (deg)",
        description="Launch elevation angle above horizontal (used in Auto Speed & Manual modes)",
        default=57.0,
        min=-89.0,
        max=89.0,
        update=_on_burst_param_changed,
    )
    target_entry_angle: FloatProperty(
        name="Target Entry Angle (deg)",
        description="Desired entry angle relative to horizontal (positive above, negative below)",
        default=45.0,
        min=-89.0,
        max=89.0,
        update=_on_burst_param_changed,
    )
    height_offset: FloatProperty(
        name="Launch Height Offset",
        description="Vertical offset applied at the muzzle",
        default=0.0,
        min=-100.0,
        max=500.0,
        update=_on_burst_param_changed,
    )
    target_override: PointerProperty(
        name="Target Override",
        description="Optional per-burst target object (overrides the global Target)",
        type=bpy.types.Object,
        update=_on_burst_param_changed,
    )

    # Rigid-body properties
    mass: FloatProperty(
        name="Mass",
        default=0.2,
        min=0.01,
        max=100.0,
        update=_on_burst_param_changed,
    )
    friction: FloatProperty(
        name="Friction",
        default=0.6,
        min=0.0,
        max=1.0,
        update=_on_burst_param_changed,
    )
    restitution: FloatProperty(
        name="Restitution",
        default=0.25,
        min=0.0,
        max=1.0,
        update=_on_burst_param_changed,
    )
    linear_drag: FloatProperty(
        name="Air Drag (Damping)",
        description="Linear damping applied to rigid-body projectiles and matched in preview curves",
        default=0.0,
        min=0.0,
        max=0.95,
        update=_on_burst_param_changed,
    )
    backspin_rpm: FloatProperty(
        name="Backspin (RPM)",
        description="Initial projectile backspin angular velocity around its horizontal cross-axis",
        default=0.0,
        min=-5000.0,
        max=5000.0,
        update=_on_burst_param_changed,
    )

    # Realism controls
    speed_jitter_pct: FloatProperty(
        name="Speed Jitter (%)",
        description="Random launch speed variation per shot (+/- percentage)",
        default=0.0,
        min=0.0,
        max=25.0,
        update=_on_burst_param_changed,
    )
    angle_spread_deg: FloatProperty(
        name="Angular Spread (deg)",
        description="Random cone spread in yaw and pitch per shot",
        default=0.0,
        min=0.0,
        max=15.0,
        update=_on_burst_param_changed,
    )
    flywheel_droop_pct: FloatProperty(
        name="Flywheel Droop (%/shot)",
        description="Progressive speed drop on consecutive rapid shots from flywheel spin-down",
        default=0.0,
        min=0.0,
        max=20.0,
        update=_on_burst_param_changed,
    )
    random_seed: IntProperty(
        name="Random Seed",
        description="Deterministic seed for shot jitter and spread",
        default=42,
        min=0,
        max=99999,
        update=_on_burst_param_changed,
    )

    # Optional legacy Geometry Nodes sync properties
    gn_gravity: FloatProperty(
        name="GN Gravity",
        default=981.0,
        min=0.0,
        max=3000.0,
        update=_on_burst_param_changed,
    )
    gn_pitch_trim: FloatProperty(
        name="GN Pitch Trim (deg)",
        default=0.0,
        min=-45.0,
        max=45.0,
        update=_on_burst_param_changed,
    )

    # Cached diagnostics & telemetry
    status: EnumProperty(
        name="Status",
        items=(
            ("OK", "Valid", "All shots hit target within limits"),
            ("WARN", "Warning", "Shot hits target but exceeds hardware limits or has warnings"),
            ("ERROR", "Unreachable", "Target unreachable or setup error"),
            ("STALE", "Needs Rebuild", "Robot/target animation or settings changed since last build"),
        ),
        default="OK",
    )
    status_message: StringProperty(name="Status Message", default="")
    is_baked: BoolProperty(name="Baked", default=False)
    pose_signature: StringProperty(name="Pose Signature", default="")
    solved_speed: FloatProperty(name="Solved Speed", default=0.0)
    solved_angle: FloatProperty(name="Solved Angle", default=0.0)
    flight_time: FloatProperty(name="Flight Time (s)", default=0.0)
    apex_height: FloatProperty(name="Apex Height", default=0.0)
    entry_angle: FloatProperty(name="Entry Angle (deg)", default=0.0)


class ProjectileShooterSettings(bpy.types.PropertyGroup):
    robots: CollectionProperty(type=ProjectileRobotProfile)
    active_robot_index: IntProperty(name="Active Robot", default=0, update=_on_active_robot_changed)

    # Scene setup object references
    muzzle_object: PointerProperty(
        name="Muzzle",
        description="Object defining projectile spawn location",
        type=bpy.types.Object,
        update=_on_scene_setup_changed,
    )
    hood_object: PointerProperty(
        name="Shooter Hood",
        description="Object to pitch around its local Y axis to match each solved launch angle",
        type=bpy.types.Object,
        update=_on_hood_object_changed,
    )
    hood_pitch_scale: FloatProperty(
        name="Hood Pitch Scale",
        description="Scale the solved launch angle to match the hood's geometry",
        default=0.5,
        min=0.0,
        max=2.0,
        update=_on_hood_object_changed,
    )
    velocity_ref_object: PointerProperty(
        name="Chassis / Velocity Ref",
        description="Optional non-rotating reference for robot velocity (auto-detects turret pivot if empty)",
        type=bpy.types.Object,
        update=_on_scene_setup_changed,
    )
    target_object: PointerProperty(
        name="Target",
        description="Scene target used unless a burst overrides it",
        type=bpy.types.Object,
        update=_on_scene_setup_changed,
    )
    projectile_object: PointerProperty(
        name="Projectile Mesh",
        description="Template object whose mesh and scale are instanced for each shot",
        type=bpy.types.Object,
    )
    gn_object: PointerProperty(
        name="Geometry Nodes Sync (Optional)",
        description="Optional legacy Ball_sim object with GeometryNodes modifier to keep in sync",
        type=bpy.types.Object,
    )

    # Hardware limits
    use_hardware_limits: BoolProperty(
        name="Enable Hardware Limits",
        description="Color-code trajectory previews orange when a shot exceeds robot speed or hood angle limits",
        default=False,
        update=_on_scene_setup_changed,
    )
    min_speed: FloatProperty(name="Min Speed", default=100.0, min=0.0, max=5000.0, update=_on_scene_setup_changed)
    max_speed: FloatProperty(name="Max Speed", default=1200.0, min=0.0, max=5000.0, update=_on_scene_setup_changed)
    min_angle: FloatProperty(name="Min Angle (deg)", default=20.0, min=-89.0, max=89.0, update=_on_scene_setup_changed)
    max_angle: FloatProperty(name="Max Angle (deg)", default=75.0, min=-89.0, max=89.0, update=_on_scene_setup_changed)

    # Viewport & automation toggles
    show_previews: BoolProperty(
        name="Show Previews",
        description="Show or hide burst trajectory curves in the viewport",
        default=True,
        update=_on_preview_toggle,
    )
    show_live_preview: BoolProperty(
        name="Live Aim Curve",
        description="Show the yellow live-aim trajectory from the current playhead pose",
        default=True,
        update=_on_preview_toggle,
    )
    show_timeline_markers: BoolProperty(
        name="Timeline Markers",
        description="Display labeled markers on the Timeline for every burst",
        default=True,
        update=_on_markers_toggle,
    )
    sync_lead_target: BoolProperty(
        name="Lead Target",
        description="Automatically keyframe the lead target for turret Track To constraints",
        default=True,
        update=_on_lead_toggle,
    )
    auto_rebuild_on_edit: BoolProperty(
        name="Auto-Rebuild on Slider Edit",
        description="Automatically rebuild physics and previews when editing scene setup or burst settings",
        default=True,
    )

    # Live telemetry (updated on frame change)
    live_status: StringProperty(default="OK")
    live_speed: FloatProperty(default=0.0)
    live_angle: FloatProperty(default=0.0)
    live_flight_time: FloatProperty(default=0.0)
    live_apex: FloatProperty(default=0.0)
    live_entry_angle: FloatProperty(default=0.0)

    # Burst collection
    bursts: CollectionProperty(type=ProjectileBurstItem)
    active_burst_index: IntProperty(name="Active Burst", default=0)


CLASSES = (
    ProjectileShooterPreferences,
    ProjectileRobotProfile,
    ProjectileBurstItem,
    ProjectileShooterSettings,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.projectile_shooter_pro = PointerProperty(type=ProjectileShooterSettings)


def unregister():
    if hasattr(bpy.types.Scene, "projectile_shooter_pro"):
        del bpy.types.Scene.projectile_shooter_pro
    for cls in reversed(CLASSES):
        if hasattr(cls, "bl_rna"):
            bpy.utils.unregister_class(cls)