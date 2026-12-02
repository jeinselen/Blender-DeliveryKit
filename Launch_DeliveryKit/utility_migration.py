import bpy
from bpy.app.handlers import persistent


###########################################################################
# Migration of project settings saved by earlier versions
# (property renamed from "delivery_kit_settings" to "deliverykit_settings",
# enum identifiers renamed from "FBX-1" style to "FBX_UNITY" style)
#
# Blender 5 stores registered properties separately from plain custom properties, so the old
# data is only readable while a matching property group is registered. This legacy group exists
# solely to read it once, copy it to the new settings, and clear it. It can be removed once
# files saved by versions before 0.5.0 no longer matter.

LEGACY_FILE_TYPES = {
	'FBX-1': 'FBX_UNITY',
	'FBX-2': 'FBX_UNREAL',
	'CSV-1': 'CSV_POINTS',
	'CSV-2': 'CSV_TRANSFORMS',
	'SVG-CURVE': 'SVG_CURVE',
	'SVG-MESH': 'SVG_MESH',
	'SVG-UV': 'SVG_UV',
}

class DELIVERYKIT_PG_legacy_settings(bpy.types.PropertyGroup):
	# The separators (None) must stay where they were, as they count towards the stored integer values
	file_type: bpy.props.EnumProperty(
		items = [
			('FBX-1', '', ''), ('FBX-2', '', ''), ('GLB', '', ''), ('GLTF', '', ''), ('OBJ', '', ''), ('USDZ', '', ''),
			None,
			('STL', '', ''),
			None,
			('CSV-1', '', ''), ('CSV-2', '', ''), ('JSON', '', ''), ('SVG-CURVE', '', ''), ('SVG-MESH', '', ''), ('SVG-UV', '', '')])
	file_location: bpy.props.StringProperty(subtype = "DIR_PATH")
	file_animation: bpy.props.EnumProperty(items = [('STATIC', '', ''), ('ANIM', '', '')])
	file_grouping: bpy.props.EnumProperty(items = [('COMBINED', '', ''), ('INDIVIDUAL', '', '')])
	csv_position: bpy.props.EnumProperty(items = [('WORLD', '', ''), ('LOCAL', '', '')])

def migrate_legacy_settings(*_args):
	try:
		scenes = list(bpy.data.scenes)
	except Exception:
		# bpy.data is restricted while an add-on is registering at startup
		return False
	for scene in scenes:
		if not scene.is_property_set("delivery_kit_settings"):
			continue
		legacy = scene.delivery_kit_settings
		settings = scene.deliverykit_settings
		for key in ("file_type", "file_location", "file_animation", "file_grouping", "csv_position"):
			if not legacy.is_property_set(key):
				continue
			value = getattr(legacy, key)
			if key == "file_type":
				value = LEGACY_FILE_TYPES.get(value, value)
			try:
				setattr(settings, key, value)
			except (TypeError, ValueError):
				pass
		scene.property_unset("delivery_kit_settings")
	return True

def migrate_legacy_settings_timer():
	migrate_legacy_settings()
	return None # Run once

@persistent
def load_post_migrate(*_args):
	migrate_legacy_settings()



###########################################################################
# Registration functions
# Must be registered after the current settings, as those receive the migrated values

def register():
	bpy.utils.register_class(DELIVERYKIT_PG_legacy_settings)
	bpy.types.Scene.delivery_kit_settings = bpy.props.PointerProperty(type=DELIVERYKIT_PG_legacy_settings)

	# Migrate now, and for every file loaded later
	if not migrate_legacy_settings():
		bpy.app.timers.register(migrate_legacy_settings_timer, first_interval = 0.1)
	bpy.app.handlers.load_post.append(load_post_migrate)



def unregister():
	if bpy.app.timers.is_registered(migrate_legacy_settings_timer):
		bpy.app.timers.unregister(migrate_legacy_settings_timer)
	if load_post_migrate in bpy.app.handlers.load_post:
		bpy.app.handlers.load_post.remove(load_post_migrate)

	del bpy.types.Scene.delivery_kit_settings
	bpy.utils.unregister_class(DELIVERYKIT_PG_legacy_settings)
