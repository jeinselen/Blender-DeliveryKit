import bpy

# Local imports
from . import delivery_panel
from . import io_csv
from . import io_svg_curve
from . import io_svg_mesh
from . import io_splinemaker
from . import utility_migration
from . import utility_panel



###########################################################################
# Global user preferences and UI rendering class

class DELIVERYKIT_AP_preferences(bpy.types.AddonPreferences):
	bl_idname = __package__
	
	########## Delivery Panel Location ##########
	
	def update_delivery_category(self, context):
		utility_panel.register_panels(delivery_panel.panels, context)
	
	delivery_category: bpy.props.StringProperty(
		name="3D View",
		description="Choose a 3D view tab category for the panel to be placed in, or leave empty to hide the panel",
		default="Launch",
		update=update_delivery_category)
		# Consider adding search_options=(list of currently available tabs) for easier operation
	
	
	
	############################## Preferences UI ##############################
	
	# User Interface
	def draw(self, context):
		layout = self.layout
		
		########## Delivery Panel ##########
		titlegrid = layout.grid_flow(row_major=True, columns=2, even_columns=True, even_rows=True, align=False)
		titlegrid.label(text="Delivery Interface", icon="FILE") # FILE CURRENT_FILE FILE_BLEND DUPLICATE
		titlegrid.prop(self, "delivery_category", text="", icon="VIEW3D")



###########################################################################
# Local project settings

class DELIVERYKIT_PG_settings(bpy.types.PropertyGroup):
	file_type: bpy.props.EnumProperty(
		name = 'Pipeline',
		description = 'Sets the format for delivery output',
		items = [
			('FBX_UNITY', 'FBX — Unity 3D', 'Export FBX binary file for Unity 3D'),
			('FBX_UNREAL', 'FBX — Unreal Engine', 'Export FBX binary file for Unreal Engine'),
			('GLB', 'GLB — ThreeJS', 'Export GLTF compressed binary file for ThreeJS'),
			('GLTF', 'GLTF — Godot Engine', 'Export GLTF file for Godot Engine'),
			('OBJ', 'OBJ — Element3D', 'Export OBJ file for VideoCopilot Element 3D'),
#			('USDA', 'USDA — Omniverse', 'Export USDZ file for the Nvidia Omniverse platform'),
			('USDZ', 'USDZ — Xcode', 'Export USDZ file for Apple platforms'),
			(None),
			('STL', 'STL — 3D Printing', 'Export individual STL file of each selected object for 3D printing'),
			(None),
			('CSV_POINTS', 'CSV — Points', 'Export vertex positions as CSV data'),
			('CSV_TRANSFORMS', 'CSV — Transforms', 'Export object transforms over time as CSV data'),
			('JSON', 'JSON — SplineMaker', 'Export SplineMaker curve data as JSON'),
			('SVG_CURVE', 'SVG — Curve', 'Export Bézier, NURBS, and poly line curve objects as 2D vectors'),
			('SVG_MESH', 'SVG — Mesh', 'Export evaluated meshes as projected 2D vectors'),
			('SVG_UV', 'SVG — UV', 'Export active UV maps from evaluated meshes')
			],
		default = 'FBX_UNITY')
	file_location: bpy.props.StringProperty(
		name = "Delivery Location",
		description = "Delivery location for all exported files (supports Render Kit variables when installed)",
		subtype = "DIR_PATH",
		options={'OUTPUT_PATH','PATH_SUPPORTS_BLEND_RELATIVE','SUPPORTS_TEMPLATES'},
		default = "//",
		maxlen = 4096)
	file_animation: bpy.props.EnumProperty(
		name = 'Animation',
		description = 'Sets static or animated output',
		items = [
			('STATIC', 'Static', 'Export current frame without animation'),
			('ANIM', 'Animated', 'Export animation within timeline range')
			],
		default = 'STATIC')
	file_cameras_lights: bpy.props.BoolProperty(
		name = 'Cameras & Lights',
		description = 'Include cameras and lights in scene formats (FBX, GLB, GLTF, USDZ)',
		default = False)
	file_grouping: bpy.props.EnumProperty(
		name = 'Grouping',
		description = 'Sets combined or individual file outputs',
		items = [
			('COMBINED', 'Combined', 'Export selection in one file'),
			('INDIVIDUAL', 'Individual', 'Export selection as individual files')
			],
		default = 'COMBINED')
	csv_position: bpy.props.EnumProperty(
		name = 'Position',
		description = 'Sets local or world space coordinates',
		items = [
			('WORLD', 'World', 'World space'),
			('LOCAL', 'Local', 'Local object space')
			],
		default = 'WORLD')
	svg_projection: bpy.props.EnumProperty(
		name = 'Projection',
		description = 'Sets the projection used for SVG mesh exports',
		items = [
			('VIEW', 'Current View', 'Project through the current 3D Viewport'),
			('CAMERA', 'Active Camera', 'Project through the active scene camera'),
			('XY', 'XY (Top)', 'Project onto the XY plane'),
			('XZ', 'XZ (Front)', 'Project onto the XZ plane'),
			('YZ', 'YZ (Right)', 'Project onto the YZ plane')
			],
		default = 'VIEW')
	svg_merge_islands: bpy.props.BoolProperty(
		name = 'Merge Islands',
		description = 'Export the union silhouette of each mesh or UV island',
		default = False)



###########################################################################
# Addon registration functions
# •Define classes being registered
# •Define keymap array
# •Registration function
# •Unregistration function




classes = (DELIVERYKIT_AP_preferences, DELIVERYKIT_PG_settings,)



def register():
	# Register classes
	for cls in classes:
		bpy.utils.register_class(cls)

	# Add extension settings reference
	bpy.types.Scene.deliverykit_settings = bpy.props.PointerProperty(type=DELIVERYKIT_PG_settings)

	# Migrate settings saved by earlier versions
	utility_migration.register()

	# Register Sub Modules
	delivery_panel.register()
	io_csv.register()
	io_svg_curve.register()
	io_svg_mesh.register()
	io_splinemaker.register()



def unregister():
	# Remove migration support
	utility_migration.unregister()

	# Remove Sub Modules
	io_splinemaker.unregister()
	io_svg_mesh.unregister()
	io_svg_curve.unregister()
	io_csv.unregister()
	delivery_panel.unregister()

	# Remove extension settings reference
	del bpy.types.Scene.deliverykit_settings

	# Deregister classes
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
