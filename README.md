# Projectile Shooter Pro

Blender extension for planning and previewing projectile shots, timed bursts, and moving-target launches. It includes ballistic aiming, shoot-on-the-move compensation, viewport trajectory previews, rigid-body projectiles, and optional renderable trails.

**Author / maintainer:** Tomas Bentolila  
**Blender version:** 4.2 or newer  
**License:** GPL-3.0-or-later

## Install

Install the extension ZIP from Blender's **Preferences → Get Extensions → Install from Disk**. The ZIP must have `blender_manifest.toml` at its root. Enable **Projectile Shooter Pro**, then open a 3D Viewport.

## Quick start

1. Open the 3D Viewport sidebar with **N**, then select the **Projectile** tab.
2. Click **Initialize / Auto-Setup Scene**. Assign or confirm the muzzle, target, and projectile mesh in **Scene Setup & Limits**.
3. Choose an **Aim Mode**:
   - **Fixed Speed (Auto Angle):** use the launch speed and solve the elevation angle. This is the default.
   - **Fixed Angle (Auto Speed):** use the launch angle and solve the required speed.
   - **Manual (Fixed Speed & Angle):** use both values as entered.
   - **Target Entry Angle (Auto Power & Pitch):** solve launch speed and angle to pass through the target at the requested entry angle.
4. Move the timeline playhead to the firing frame and click **Key Burst Here**. Edit the burst's shot count, spacing, and physics settings as needed.
5. Use **Rebuild** or **Rebuild All** after changes when automatic rebuilding is disabled. **Bake to Keyframes** converts the rigid-body motion to animation keyframes.

The optional **Velocity Ref** object supplies chassis motion for shoot-on-the-move calculations. If it is not assigned, the extension uses the muzzle or detects a suitable turret reference.

## Previews and trails

- **Previews** shows the trajectory curves for keyed bursts.
- **Live Arc** shows the current aim solution in the viewport as the playhead moves. It is a viewport preview and is not included in renders.
- **Generate Trails** creates animated, render-visible trails for a burst. Use **Remove Trails** to remove them.
- **Ballistic Telemetry** reports the solved trajectory. **Hardware Limits** can flag solutions outside configured speed and angle ranges.


## Shot timing

Shots are scheduled at the burst's start frame and then at each spacing interval. The requested count is limited to the firing frames that fit before the scene end frame. If the count is reduced, the burst status reports the timeline limit. Extend the timeline and rebuild to fit more shots. The scene may be extended after the final shot to allow its projectile flight to finish.

## Presets

Use **Save Preset** and **Load Preset** in **Scene Setup & Limits → Global Defaults & Presets** to save or load reusable settings as JSON files.
