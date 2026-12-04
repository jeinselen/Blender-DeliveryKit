# Launch Delivery Kit — Quick Blender Exports

![3D render of an abstract D-shaped logo made up of blocks with some rounded corners in soft yellow-oranges and purple, text in the image reads Delivery Kit from the Mograph team at Launch by NTT DATA](images/DeliveryKit.jpg)

Collection of I/O plugins and one-click export presets for Blender 5.2+

## Features:

- File I/O for custom data formats:
  
  - CSV — all points within a mesh or translation over time
    - Position imports can create new empties, animate same-named objects in the view layer, or animate the active object
  
  - SVG Curves — conversion between Blender curves and SVG vectors at 1000 SVG pixels per Blender unit (meter) by default
    - Imports paths, rectangles, circles, ellipses, lines, polylines, and polygons, including their `transform` attributes
    - Exports in world or object space, with or without deform modifiers
    - Includes standalone Bézier <> NURBS conversion operators (`Curve > Derive Bezier from NURBS`, `Curve > Derive NURBS from Bezier`)

  - SVG Mesh — import filled SVG artwork as layered mesh islands, export evaluated mesh projections or active UV maps as polygon paths or merged island silhouettes (1000 SVG pixels per Blender unit by default, matching SVG Curves)
  
  - SplineMaker JSON — project import/export for VR curve editing of NURBS splines
    - [Experience for Meta Quest 3](https://github.com/jeinselen/Godot-SplineMaker)
  
- One-click export of the current selection (or the active collection) to a chosen folder, with presets for:

  - FBX — Unity 3D and Unreal Engine
  - GLB — ThreeJS (Draco compressed)
  - GLTF — Godot Engine
  - OBJ — VideoCopilot Element 3D
  - USDZ — Apple / Xcode
  - STL — 3D printing (per-object)
  - CSV — vertex points or object transforms over time
  - JSON — SplineMaker curve data
  - SVG Curve — Bézier, NURBS, and poly line curves as 2D vectors
  - SVG Mesh — evaluated meshes projected through the current 3D View, the active camera, or the XY, XZ, or YZ plane
  - SVG UV — active UV layout
  - Combined or individual files, static or animated output, and a keyboard shortcut (Shift+Alt+Cmd/Ctrl+E)
  - Only objects the chosen format supports are exported; FBX, GLB, GLTF, and USDZ include armatures when Animation is on, and cameras and lights when Cameras & Lights is enabled
  - The delivery location and file names (object or collection names) accept [Render Kit](https://github.com/jeinselen/Blender-RenderKit) variables when Render Kit is installed; its Variables and Values buttons appear above the location field
  
  ![Screenshot-Export](images/Screenshot-Export.png)

- Configurable panel location; set the 3D View tab category in the add-on preferences, or leave empty to hide the panel (useful if you want to keep the I/O plugins without using the export presets)

  ![Screenshot-Preferences](images/Screenshot-Preferences.png)



## Installation via Extensions Platform:

- Go to Blender `Preferences` > `Get Extensions` > `Repositories` > **`＋`** > `Add Remote Repository`
- Set the URL to `https://jeinselen.github.io/Launch-Blender-Extensions/index.json`
- Enable `Check for Updates on Start`
- Filter the available extensions with the string "Launch" and install as needed



## Installation via Drag-and-Drop:

- Click and drag one of the file links from the [repository list page](https://jeinselen.github.io/Launch-Blender-Extensions/) into Blender



## Installation via Download:

- Download the .zip file
- Drag-and-drop the file into Blender

These latter two methods will not connect to the centralised repository here on GitHub and updates will not be automatically available. If you don't need easy updates, don't want GitHub servers to be pinged when you start up Blender, or would just like to try some extensions without adding yet another repository to your Blender settings, this is the option for you.



## Changelog:

### 0.4.2

Operators were renamed to the `<kit>.<feature>_<action>` convention. Keymaps, Quick Favorites, and scripts that use the old names have to be updated by hand:

| Old name | New name |
| --- | --- |
| `deliverykit.output` | `deliverykit.delivery_export` |
| `deliverykit.derive_bezier_from_nurbs` | `deliverykit.curve_derive_bezier` |
| `deliverykit.derive_nurbs_from_bezier` | `deliverykit.curve_derive_nurbs` |

Other changes that affect existing workflows:

- SVG Curves and SVG Mesh now use 1000 SVG pixels per Blender unit for both export and import (SVG Curve export was 100 and import 1:1, SVG Mesh was 100 both ways), so shapes keep their size through a round trip
- SVG Mesh imports on the XZ plane stack later layers towards -Y (the Front view)
- Derive NURBS from Bezier creates one exact NURBS spline per Bezier spline (cyclic splines stay closed) instead of one NURBS spline per segment
- Individual-file exports from File > Export (CSV, SVG, JSON) keep spaces in object names, matching Delivery panel file names
- CSV position imports create new empties by default; use the Match by Name target to animate existing objects
- CSV point exports no longer repeat the vertex position as `position_x`/`position_y`/`position_z` columns, and now include boolean (`_bool`), 8-bit integer (`_i8`), byte color (`_r8`/`_g8`/`_b8`/`_a8`, 0–255 sRGB), and quaternion (`_qw`/`_qx`/`_qy`/`_qz`) attributes, which CSV point imports read back
- SplineMaker JSON exports write each spline's `resolution_u`
- SVG path arc flags written without separators (`a5 5 0 0010 0`) are read per the SVG spec, and path data with an error keeps the shapes before the error
- SVG imports are parsed with the bundled [svgelements](https://github.com/meerk40t/svgelements) wheel (MIT), which adds `<style>` classes, units such as `mm`, and every CSS color name. Imports still use the file's user units (the viewBox scale is not applied)



## Notes:

Software is provided as-is with no warranty or provision of suitability. These are internal tools and are shared because we want to support an open community. Bug reports are welcomed, but we cannot commit to fixing or adding features. Not all features may be actively maintained, as they're updated on an as-needed basis.
