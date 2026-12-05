# Projectile Shooter Pro

Blender extension for planning and previewing projectile shots, timed bursts, and moving-target launches. It includes ballistic aiming, shoot-on-the-move compensation, viewport trajectory previews, rigid-body projectiles, and optional renderable trails.

**Author / maintainer:** Tomas Bentolila  
**Blender version:** 4.2 or newer  
**License:** GPL-3.0-or-later

## Install

Install the extension ZIP from Blender's **Preferences → Get Extensions → Install from Disk**. The ZIP must have `blender_manifest.toml` at its root. Enable **Projectile Shooter Pro**, then open a 3D Viewport.

## Quick start

1. Open the 3D Viewport sidebar with **N**, then select the **Projectile** tab.
2. Click **Initialize / Auto-Setup Scene**. Assign or confirm the muzzle, shooter hood, target, and projectile mesh in **Scene Setup & Limits**.
3. Move the timeline playhead to the firing frame and click **Key Burst Here**.
4. Configure that burst's aim mode, launch values, shot timing, and physics in its burst inspector. Each burst keeps its own settings.
5. Use **Rebuild** or **Rebuild All** after changes when automatic rebuilding is disabled. **Bake to Keyframes** converts the rigid-body motion to animation keyframes.

The optional **Velocity Ref** object supplies chassis motion for shoot-on-the-move calculations. If it is not assigned, the extension uses the muzzle or detects a suitable turret reference. If the configured reference does not move during a shot, the extension falls back to the nearest animated parent and reports the fallback in the burst status.

Choose the hood object in **Scene Setup & Limits → Shooter Hood**. If left unassigned, scene setup auto-selects an object named **Shooter Hood** when available; robot profiles can override it with their own hood. **Hood Pitch Scale** starts at 0.5 to reduce the solved angle for the model; adjust it to fit the hood. Rebuilding a burst keyframes the selected hood's local Y rotation using its existing origin as the pivot. The hood rotates away from the robot as the solved launch angle increases, stays pitched throughout the burst, and snaps back to neutral when the burst ends.

## Multiple robots

Open **Scene Setup & Limits → Robot Profiles** and click **Add Robot Profile**. For each robot, assign its hood, muzzle, target, projectile mesh, and optional chassis / velocity reference; configure hardware limits and preview color. Select the active robot in the profile list before clicking **Key Burst Here**. Bursts can also be reassigned to another robot in the burst inspector.

Each robot has independent trajectories, telemetry, projectiles, and lead-target animation. Two different robots may fire bursts on the same frame; a single robot can have only one burst per frame. When lead-target sync is enabled, assign that robot's generated **Lead Target** to its turret tracking constraint. The scene setup supplies object references and hardware limits; each burst stores its own launch and physics settings.

## Previews and trails

- **Previews** shows the trajectory curves for keyed bursts.
- **Live Arc** shows the current aim solution in the viewport as the playhead moves. It is a viewport preview and is not included in renders.
- **Generate Trails** creates animated, render-visible trails for a burst. Use **Remove Trails** to remove them.
- **Ballistic Telemetry** reports the solved trajectory. **Hardware Limits** can flag solutions outside configured speed and angle ranges.
- Generated projectiles collide with passive scene geometry, but are isolated from active rigid-body objects such as other balls.

## Shot timing

Shots are scheduled at the burst's start frame and then at each spacing interval. The requested count is limited to the firing frames that fit before the scene end frame. If the count is reduced, the burst status reports the timeline limit. Extend the timeline and rebuild to fit more shots. The scene may be extended after the final shot to allow its projectile flight to finish.
