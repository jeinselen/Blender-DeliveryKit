import bpy
from bpy.app.handlers import persistent


###########################################################################
# Migration of project settings saved by earlier versions
# (property renamed from "delivery_kit_settings" to "deliverykit_settings",
# enum identifiers renamed from "FBX-1" style to "FBX_UNITY" style)
#
# Blender 5 stores registered properties separately from plain custom properties, so the old
# data is only readable while a matching property group is registered. This legacy group exists
# solely to read it once, copy it to the new settings, and clear it. Files saved by Blender 4.x
# have their custom properties copied into that storage on load, and keep a plain custom property
# copy as well, which is read as a fallback and removed. It can be removed once files saved by
# Delivery Kit versions prior to 0.4.0 are no longer supported.

LEGACY_FILE_TYPES = {
	'FBX-1': 'FBX_UNITY',
	'FBX-2': 'FBX_UNREAL',
	'CSV-1': 'CSV_POINTS',
	'CSV-2': 'CSV_TRANSFORMS',
	'SVG-CURVE': 'SVG_CURVE',
	'SVG-MESH': 'SVG_MESH',
	'SVG-UV': 'SVG_UV',
}

# The separators (None) must stay where they were, as they count towards the stored integer values
LEGACY_ENUM_ITEMS = {
	"file_type": [
		'FBX-1', 'FBX-2', 'GLB', 'GLTF', 'OBJ', 'USDZ',
		None,
		'STL',
		None,
		'CSV-1', 'CSV-2', 'JSON', 'SVG-CURVE', 'SVG-MESH', 'SVG-UV'],
	"file_animation": ['STATIC', 'ANIM'],
	"file_grouping": ['COMBINED', 'INDIVIDUAL'],
	"csv_position": ['WORLD', 'LOCAL'],
}

def _legacy_items(key):
	return [(item, '', '') if item else None for item in LEGACY_ENUM_ITEMS[key]]

class DELIVERYKIT_PG_legacy_settings(bpy.types.PropertyGroup):
	file_type: bpy.props.EnumProperty(items = _legacy_items("file_type"))
	file_location: bpy.props.StringProperty(subtype = "DIR_PATH")
	file_animation: bpy.props.EnumProperty(items = _legacy_items("file_animation"))
	file_grouping: bpy.props.EnumProperty(items = _legacy_items("file_grouping"))
	csv_position: bpy.props.EnumProperty(items = _legacy_items("csv_position"))

LEGACY_KEY = "delivery_kit_settings"
LEGACY_KEYS = ("file_type", "file_location", "file_animation", "file_grouping", "csv_position")

def legacy_values(scene):
	values = {}
	# Registered (system) storage; Blender 5 copies the custom properties of older files here on load
	if scene.is_property_set(LEGACY_KEY):
		legacy = scene.delivery_kit_settings
		for key in LEGACY_KEYS:
			if legacy.is_property_set(key):
				values[key] = getattr(legacy, key)
	# Plain custom properties (Blender 4.x files keep a copy here), used for anything the system storage lacks
	raw = scene.get(LEGACY_KEY)
	if hasattr(raw, "keys"):
		for key in LEGACY_KEYS:
			if key in values or key not in raw.keys():
				continue
			value = raw[key]
			if key in LEGACY_ENUM_ITEMS:
				items = LEGACY_ENUM_ITEMS[key]
				if not isinstance(value, int) or not 0 <= value < len(items) or items[value] is None:
					continue
				value = items[value]
			values[key] = value
	return values

def migrate_legacy_settings(*_args):
	try:
		scenes = list(bpy.data.scenes)
	except Exception:
		# bpy.data is restricted while an add-on is registering at startup
		return False
	for scene in scenes:
		# Linked scenes can't be written to
		if scene.library is not None:
			continue
		has_custom = LEGACY_KEY in scene.keys()
		if not scene.is_property_set(LEGACY_KEY) and not has_custom:
			continue
		settings = scene.deliverykit_settings
		for key, value in legacy_values(scene).items():
			if key == "file_type":
				value = LEGACY_FILE_TYPES.get(value, value)
			try:
				setattr(settings, key, value)
			except (TypeError, ValueError):
				pass
		scene.property_unset(LEGACY_KEY)
		if has_custom:
			del scene[LEGACY_KEY]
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
