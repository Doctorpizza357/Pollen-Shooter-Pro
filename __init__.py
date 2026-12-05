"""Projectile Shooter Pro Blender extension."""

# Author: Tomas Bentolila

import bpy
from bpy.app.handlers import persistent
from . import operators, preview, properties, rigging, ui

LIVE_IDLE_INTERVAL = 0.5
_NEEDS_INITIAL_REHYDRATE = True
_IS_RENDERING = False


def _idle_live_refresh():
    """Low-overhead idle timer that refreshes live aim preview and recovers bursts on first load."""
    global _NEEDS_INITIAL_REHYDRATE
    if _IS_RENDERING:
        return LIVE_IDLE_INTERVAL
    context = bpy.context
    if context.screen and getattr(context.screen, "is_animation_playing", False):
        return LIVE_IDLE_INTERVAL
    scene = getattr(context, "scene", None)
    if scene is not None and hasattr(scene, "projectile_shooter_pro"):
        if _NEEDS_INITIAL_REHYDRATE:
            _NEEDS_INITIAL_REHYDRATE = False
            try:
                operators.rehydrate_bursts_from_scene(scene, rebuild_missing_previews=True)
            except Exception:
                pass
        try:
            preview.update_live_aim_preview(context, force=False, allow_frame_sample=True)
        except Exception:
            pass
    return LIVE_IDLE_INTERVAL


@persistent
def _on_frame_change(scene, depsgraph=None):
    if rigging.is_sampling():
        return
    if _IS_RENDERING:
        if not hasattr(scene, "projectile_shooter_pro"):
            return
        robot_id = properties.get_active_robot_id(scene.projectile_shooter_pro)
        live_obj = preview.find_live_trajectory(robot_id)
        if live_obj is None or not scene.projectile_shooter_pro.show_live_preview:
            return
    if hasattr(scene, "projectile_shooter_pro"):
        try:
            preview.update_live_aim_preview(
                bpy.context,
                force=_IS_RENDERING,
                allow_frame_sample=False,
                depsgraph=depsgraph,
                is_rendering=_IS_RENDERING,
            )
        except Exception:
            pass


@persistent
def _on_render_init(_scene, _depsgraph=None):
    global _IS_RENDERING
    _IS_RENDERING = True


@persistent
def _on_render_complete(_scene, _depsgraph=None):
    global _IS_RENDERING
    _IS_RENDERING = False


@persistent
def _on_file_load(_unused):
    global _NEEDS_INITIAL_REHYDRATE, _IS_RENDERING
    _NEEDS_INITIAL_REHYDRATE = True
    _IS_RENDERING = False
    rigging.clear_eval_cache()
    preview.reset_live_cache()
    for scene in bpy.data.scenes:
        if hasattr(scene, "projectile_shooter_pro"):
            try:
                operators.rehydrate_bursts_from_scene(scene, rebuild_missing_previews=True)
            except Exception:
                pass
    if not bpy.app.timers.is_registered(_idle_live_refresh):
        bpy.app.timers.register(_idle_live_refresh, first_interval=0.25)


def register():
    global _NEEDS_INITIAL_REHYDRATE, _IS_RENDERING
    _NEEDS_INITIAL_REHYDRATE = True
    _IS_RENDERING = False
    properties.register()
    operators.register()
    ui.register()

    if _on_frame_change not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(_on_frame_change)
    if _on_render_init not in bpy.app.handlers.render_init:
        bpy.app.handlers.render_init.append(_on_render_init)
    if _on_render_complete not in bpy.app.handlers.render_complete:
        bpy.app.handlers.render_complete.append(_on_render_complete)
    if _on_render_complete not in bpy.app.handlers.render_cancel:
        bpy.app.handlers.render_cancel.append(_on_render_complete)
    if _on_file_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_file_load)
    if not bpy.app.timers.is_registered(_idle_live_refresh):
        bpy.app.timers.register(_idle_live_refresh, first_interval=0.25)


def unregister():
    if bpy.app.timers.is_registered(_idle_live_refresh):
        bpy.app.timers.unregister(_idle_live_refresh)
    if _on_frame_change in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(_on_frame_change)
    if _on_render_init in bpy.app.handlers.render_init:
        bpy.app.handlers.render_init.remove(_on_render_init)
    if _on_render_complete in bpy.app.handlers.render_complete:
        bpy.app.handlers.render_complete.remove(_on_render_complete)
    if _on_render_complete in bpy.app.handlers.render_cancel:
        bpy.app.handlers.render_cancel.remove(_on_render_complete)
    if _on_file_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_file_load)

    ui.unregister()
    operators.unregister()
    properties.unregister()
    rigging.clear_eval_cache()
    preview.reset_live_cache()