import csv
import os

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper, poll_file_object_drop
from mathutils import Euler, Vector

try:
	from .utility_io import EXPORT_BATCH_MODES, POINTS_OBJECT_TYPES, POSITIONS_OBJECT_TYPES, export_objects, invoke_import, object_export_path, remove_imported
except ImportError:
	from utility_io import EXPORT_BATCH_MODES, POINTS_OBJECT_TYPES, POSITIONS_OBJECT_TYPES, export_objects, invoke_import, object_export_path, remove_imported


CSV_MODES = (
	('POINTS', 'Points', 'Import/export mesh vertex points'),
	('POSITIONS', 'Positions', 'Import/export object transform keyframes'),
)

CSV_IMPORT_MODES = (
	('SEPARATE', 'Separate', 'Read each CSV file as its own object or animation set'),
	('COMBINED', 'Combined', 'Read all selected CSV files as one imported data set'),
)

CSV_TARGETS = (
	('NEW', 'New Empties', 'Always create new empties'),
	('NAME', 'Match by Name', 'Animate same-named objects in the view layer, creating empties for the rest'),
	('ACTIVE', 'Active Object', 'Animate the active object (the data must hold a single object)'),
)

CHANNELS = (
	('x', 'X', 'Positive X'),
	('-x', '-X', 'Inverted X'),
	('y', 'Y', 'Positive Y'),
	('-y', '-Y', 'Inverted Y'),
	('z', 'Z', 'Positive Z'),
	('-z', '-Z', 'Inverted Z'),
)


def clean_name(filepath):
	name = os.path.splitext(os.path.basename(filepath))[0]
	return name or "CSV Data"


def swizzle_value(vector, channel):
	sign = -1.0 if channel.startswith('-') else 1.0
	axis = channel[-1]
	return sign * getattr(vector, axis)


def swizzle_vector(vector, channel_x, channel_y, channel_z):
	return (
		swizzle_value(vector, channel_x),
		swizzle_value(vector, channel_y),
		swizzle_value(vector, channel_z),
	)


def float_or_none(value):
	if value is None or value == "":
		return None
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def first_existing(row, names):
	for name in names:
		if name in row:
			return row.get(name)
	return None


def read_csv_rows(filepath):
	with open(filepath, 'r', newline='', encoding='utf-8-sig') as handle:
		reader = csv.DictReader(handle)
		if not reader.fieldnames:
			return [], []
		rows = list(reader)
		return reader.fieldnames, rows


def write_csv_rows(filepath, headers, rows):
	os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
	with open(filepath, 'w', newline='', encoding='utf-8') as handle:
		writer = csv.DictWriter(handle, fieldnames=headers, extrasaction='ignore')
		writer.writeheader()
		writer.writerows(rows)


def coordinate_from_row(row):
	x = float_or_none(first_existing(row, ('x', 'X', 'position_x', 'Position X')))
	y = float_or_none(first_existing(row, ('y', 'Y', 'position_y', 'Position Y')))
	z = float_or_none(first_existing(row, ('z', 'Z', 'position_z', 'Position Z')))
	if x is None or y is None or z is None:
		return None
	return (x, y, z)


def ordered_headers(rows, preferred):
	headers = list(preferred)
	for row in rows:
		for key in row.keys():
			if key not in headers:
				headers.append(key)
	return headers


# Column suffixes per attribute type, with the attribute value property, value count, and CSV conversion
# Byte colors are written as 0-255 sRGB values, the way Blender stores them
ATTRIBUTE_COLUMNS = {
	'FLOAT': (('_f',), 'value', float),
	'INT': (('_i',), 'value', int),
	'INT8': (('_i8',), 'value', int),
	'BOOLEAN': (('_bool',), 'value', bool),
	'FLOAT2': (('_u', '_v'), 'vector', float),
	'FLOAT_VECTOR': (('_x', '_y', '_z'), 'vector', float),
	'FLOAT_COLOR': (('_r', '_g', '_b', '_a'), 'color', float),
	'BYTE_COLOR': (('_r8', '_g8', '_b8', '_a8'), 'color_srgb', float),
	'QUATERNION': (('_qw', '_qx', '_qy', '_qz'), 'value', float),
}
BUILTIN_POINT_ATTRIBUTES = {'position'}


def attribute_specs(mesh):
	specs = []
	for attr in mesh.attributes:
		if attr.domain != 'POINT' or attr.name.startswith('.') or attr.name in BUILTIN_POINT_ATTRIBUTES or len(attr.data) == 0:
			continue
		if attr.data_type in ATTRIBUTE_COLUMNS:
			suffixes = ATTRIBUTE_COLUMNS[attr.data_type][0]
			specs.append((attr, [f"{attr.name}{suffix}" for suffix in suffixes]))
	return specs


def attribute_columns(attr, headers):
	# Column values of one attribute, read in a single foreach_get
	_suffixes, prop, convert = ATTRIBUTE_COLUMNS[attr.data_type]
	width = len(headers)
	values = [convert()] * (len(attr.data) * width)
	attr.data.foreach_get(prop, values)
	if attr.data_type == 'BYTE_COLOR':
		values = [round(value * 255.0) for value in values]
	elif attr.data_type == 'BOOLEAN':
		values = [int(value) for value in values]
	return [values[offset::width] for offset in range(width)]


def points_rows_from_object(context, obj, channel_x, channel_y, channel_z, include_object=False, include_attributes=True, space='LOCAL'):
	depsgraph = context.evaluated_depsgraph_get()
	obj_eval = obj.evaluated_get(depsgraph)
	mesh = obj_eval.to_mesh()
	matrix = obj_eval.matrix_world if space == 'WORLD' else None
	try:
		count = len(mesh.vertices)
		positions = [0.0] * (count * 3)
		mesh.vertices.foreach_get('co', positions)
		columns = []
		for attr, headers in (attribute_specs(mesh) if include_attributes else []):
			columns.extend(zip(headers, attribute_columns(attr, headers)))
		rows = []
		for index in range(count):
			co = Vector(positions[index * 3:index * 3 + 3])
			if matrix is not None:
				co = matrix @ co
			x, y, z = swizzle_vector(co, channel_x, channel_y, channel_z)
			row = {'x': x, 'y': y, 'z': z}
			if include_object:
				row = {'object': obj.name, **row}
			for header, values in columns:
				row[header] = values[index]
			rows.append(row)
		return rows
	finally:
		obj_eval.to_mesh_clear()


def import_bool(value):
	text = str(value).strip().lower()
	if text in {'1', 'true'}:
		return True
	if text in {'0', 'false'}:
		return False
	raise ValueError(value)


def import_int8(value):
	number = int(value)
	if not -128 <= number <= 127:
		raise ValueError(value)
	return number


IMPORT_CONVERTERS = {
	'INT': int,
	'INT8': import_int8,
	'BOOLEAN': import_bool,
	'BYTE_COLOR': lambda value: float(value) / 255.0,
}


def classify_attribute_columns(headers):
	# {(data_type, attribute name): {suffix: header}}, longer suffixes first so "_r8" isn't read as "_r"
	ignored = {
		'object', 'Object',
		'x', 'y', 'z', 'X', 'Y', 'Z',
		'position_x', 'position_y', 'position_z',
		'Position X', 'Position Y', 'Position Z',
	}
	suffixes = sorted(
		((suffix, data_type) for data_type, (type_suffixes, _prop, _convert) in ATTRIBUTE_COLUMNS.items() for suffix in type_suffixes),
		key=lambda item: -len(item[0]),
	)
	columns = {}
	for header in headers:
		if header in ignored:
			continue
		for suffix, data_type in suffixes:
			if header.endswith(suffix) and len(header) > len(suffix):
				columns.setdefault((data_type, header[:-len(suffix)]), {})[suffix] = header
				break
	return columns


def valid_values(rows, headers, converter=float):
	# Flat values in row order, or None when any value is missing or invalid
	values = []
	for row in rows:
		for header in headers:
			value = row.get(header)
			if value is None or value == "":
				return None
			try:
				values.append(converter(value))
			except (TypeError, ValueError):
				return None
	return values


def add_imported_attributes(mesh, headers, rows):
	for (data_type, name), group in classify_attribute_columns(headers).items():
		suffixes, prop, _convert = ATTRIBUTE_COLUMNS[data_type]
		if set(group) != set(suffixes) or name in BUILTIN_POINT_ATTRIBUTES:
			continue
		values = valid_values(rows, [group[suffix] for suffix in suffixes], IMPORT_CONVERTERS.get(data_type, float))
		if values is None:
			continue
		attr = mesh.attributes.new(name=name, type=data_type, domain='POINT')
		attr.data.foreach_set(prop, values)


def create_points_object(context, name, rows, headers):
	vertices = []
	valid_rows = []
	for row in rows:
		coord = coordinate_from_row(row)
		if coord is None:
			continue
		vertices.append(coord)
		valid_rows.append(row)
	mesh = bpy.data.meshes.new(name=name)
	try:
		mesh.from_pydata(vertices, [], [])
		mesh.update()
		add_imported_attributes(mesh, headers, valid_rows)
	except Exception:
		bpy.data.meshes.remove(mesh)
		raise
	obj = bpy.data.objects.new(name, mesh)
	context.collection.objects.link(obj)
	return obj


# Files are read into (name, rows, headers) point sets before anything is created,
# so a file that can't be read cancels the import without leaving partial results
def read_points_file(filepath):
	headers, rows = read_csv_rows(filepath)
	if 'object' not in headers and 'Object' not in headers:
		return [(clean_name(filepath), rows, headers)]
	grouped = {}
	for row in rows:
		name = row.get('object') or row.get('Object') or clean_name(filepath)
		grouped.setdefault(name, []).append(row)
	return [(name, object_rows, headers) for name, object_rows in grouped.items()]


def read_points_combined(filepaths, name):
	rows_all = []
	headers_all = []
	for filepath in filepaths:
		headers, rows = read_csv_rows(filepath)
		headers_all = ordered_headers([dict.fromkeys(headers), dict.fromkeys(headers_all)], headers_all)
		rows_all.extend(rows)
	return [(name, rows_all, headers_all)]


def transform_channels(row):
	location = tuple(float_or_none(first_existing(row, names)) for names in (
		('x', 'X', 'position_x', 'Position X'),
		('y', 'Y', 'position_y', 'Position Y'),
		('z', 'Z', 'position_z', 'Position Z'),
	))
	rotation = tuple(float_or_none(first_existing(row, names)) for names in (
		('rotation_x', 'rot_x', 'Rotation X'),
		('rotation_y', 'rot_y', 'Rotation Y'),
		('rotation_z', 'rot_z', 'Rotation Z'),
	))
	scale = tuple(float_or_none(first_existing(row, names)) for names in (
		('scale_x', 'Scale X'),
		('scale_y', 'Scale Y'),
		('scale_z', 'Scale Z'),
	))
	return location, rotation, scale


def has_complete_channel(values):
	return all(value is not None for value in values)


def row_frame(row, fallback):
	value = float_or_none(first_existing(row, ('frame', 'Frame')))
	return int(value) if value is not None else fallback


def position_object_name(row, default_name):
	return row.get('object') or row.get('Object') or row.get('name') or row.get('Name') or default_name


def position_target(context, name, target, created):
	# Created empties are tracked by object, as Blender renames them when the name is taken
	if target == 'ACTIVE':
		return context.view_layer.objects.active
	if target == 'NAME':
		obj = context.view_layer.objects.get(name)
		if obj is not None and obj.library is None:
			return obj
	obj = bpy.data.objects.new(name, None)
	context.collection.objects.link(obj)
	created.append(obj)
	return obj


def apply_rotation(obj, rotation, frame):
	# CSV rotations are XYZ Euler angles, converted to the rotation mode of the target object
	mode = obj.rotation_mode
	if mode == 'QUATERNION':
		quaternion = Euler(rotation, 'XYZ').to_quaternion()
		quaternion.make_compatible(obj.rotation_quaternion)
		obj.rotation_quaternion = quaternion
		data_path = 'rotation_quaternion'
	elif mode == 'AXIS_ANGLE':
		axis, angle = Euler(rotation, 'XYZ').to_quaternion().to_axis_angle()
		obj.rotation_axis_angle = (angle, *axis)
		data_path = 'rotation_axis_angle'
	else:
		obj.rotation_euler = rotation if mode == 'XYZ' else Euler(rotation, 'XYZ').to_matrix().to_euler(mode, obj.rotation_euler)
		data_path = 'rotation_euler'
	obj.keyframe_insert(data_path=data_path, frame=frame)


def apply_position_row(context, obj, row, frame):
	location, rotation, scale = transform_channels(row)
	inserted = False
	if has_complete_channel(location):
		obj.location = location
		obj.keyframe_insert(data_path='location', frame=frame)
		inserted = True
	if has_complete_channel(rotation):
		apply_rotation(obj, rotation, frame)
		inserted = True
	if has_complete_channel(scale):
		obj.scale = scale
		obj.keyframe_insert(data_path='scale', frame=frame)
		inserted = True
	return inserted


def import_position_rows(context, rows, default_name, target, created):
	targets = {}
	next_frames = {}
	for row in rows:
		obj_name = position_object_name(row, default_name)
		obj = targets.get(obj_name)
		if obj is None:
			obj = targets[obj_name] = position_target(context, obj_name, target, created)
		fallback = next_frames.setdefault(obj_name, context.scene.frame_start)
		frame = row_frame(row, fallback)
		if apply_position_row(context, obj, row, frame):
			next_frames[obj_name] = frame + 1
	return list(dict.fromkeys(targets.values()))


# Position files are read into (rows, default name) sets before anything is animated
def read_positions_file(filepath):
	_headers, rows = read_csv_rows(filepath)
	return [(rows, clean_name(filepath))]


def read_positions_combined(filepaths):
	rows_all = []
	default_name = clean_name(filepaths[0])
	for filepath in filepaths:
		_headers, rows = read_csv_rows(filepath)
		if len(filepaths) > 1:
			source_name = clean_name(filepath)
			for row in rows:
				if not position_object_name(row, None):
					row['object'] = source_name
		rows_all.extend(rows)
	return [(rows_all, default_name)]


def position_rows_from_objects(context, objects, include_object=False, space='WORLD'):
	# Rows per object, sampling every object at each frame so the scene is evaluated once per frame
	rows = {obj: [] for obj in objects}
	current = context.scene.frame_current
	try:
		for frame in range(context.scene.frame_start, context.scene.frame_end + 1):
			context.scene.frame_set(frame)
			for obj in objects:
				matrix = obj.matrix_world if space == 'WORLD' else obj.matrix_local
				loc, rot, scale = matrix.decompose()
				rot = rot.to_euler()
				row = {
					'frame': frame,
					'x': loc.x,
					'y': loc.y,
					'z': loc.z,
					'rotation_x': rot.x,
					'rotation_y': rot.y,
					'rotation_z': rot.z,
					'scale_x': scale.x,
					'scale_y': scale.y,
					'scale_z': scale.z,
				}
				if include_object:
					row = {'object': obj.name, **row}
				rows[obj].append(row)
	finally:
		context.scene.frame_set(current)
	return rows


def position_rows_from_object(context, obj, include_object=False, space='WORLD'):
	return position_rows_from_objects(context, [obj], include_object, space)[obj]


class DELIVERYKIT_OT_import_csv_data(bpy.types.Operator, ImportHelper):
	bl_idname = "deliverykit.import_csv_data"
	bl_label = "Import CSV Data"
	bl_options = {'REGISTER', 'PRESET', 'UNDO'}

	filename_ext = ".csv"
	filter_glob: bpy.props.StringProperty(default="*.csv", options={'HIDDEN'}, maxlen=255)
	files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
	directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
	mode: bpy.props.EnumProperty(name="Mode", items=CSV_MODES, default='POINTS')
	import_mode: bpy.props.EnumProperty(name="Import Mode", items=CSV_IMPORT_MODES, default='SEPARATE')
	target: bpy.props.EnumProperty(name="Target", description="Objects that receive imported positions", items=CSV_TARGETS, default='NEW')

	def invoke(self, context, event):
		return invoke_import(self, context, event)

	def draw(self, context):
		layout = self.layout
		layout.prop(self, "mode", expand=True)
		layout.prop(self, "import_mode", expand=True)
		if self.mode == 'POSITIONS':
			layout.prop(self, "target")

	def execute(self, context):
		base_dir = self.directory or os.path.dirname(self.filepath)
		filepaths = [os.path.join(base_dir, item.name) for item in self.files] if self.files else [self.filepath]
		filepaths = [path for path in filepaths if path.lower().endswith('.csv')]
		if not filepaths:
			self.report({'ERROR'}, "No CSV files selected.")
			return {'CANCELLED'}
		
		try:
			if self.mode == 'POINTS':
				if self.import_mode == 'COMBINED':
					point_sets = read_points_combined(filepaths, clean_name(filepaths[0]))
				else:
					point_sets = [point_set for filepath in filepaths for point_set in read_points_file(filepath)]
			else:
				if self.import_mode == 'COMBINED':
					position_sets = read_positions_combined(filepaths)
				else:
					position_sets = [position_set for filepath in filepaths for position_set in read_positions_file(filepath)]
		except Exception as exc:
			self.report({'ERROR'}, f"Failed to read CSV: {exc}")
			return {'CANCELLED'}
		
		if self.mode == 'POSITIONS' and self.target == 'ACTIVE':
			if context.view_layer.objects.active is None:
				self.report({'ERROR'}, "Active Object target requires an active object")
				return {'CANCELLED'}
			names = {position_object_name(row, default_name) for rows, default_name in position_sets for row in rows}
			if len(names) > 1:
				self.report({'ERROR'}, f"Active Object target accepts a single object, but the data holds {len(names)}")
				return {'CANCELLED'}
		
		created = []
		try:
			if self.mode == 'POINTS':
				for name, rows, headers in point_sets:
					created.append(create_points_object(context, name, rows, headers))
				imported = created
			else:
				imported = []
				for rows, default_name in position_sets:
					imported.extend(import_position_rows(context, rows, default_name, self.target, created))
				imported = list(dict.fromkeys(imported))
		except Exception as exc:
			remove_imported(created, [obj.data for obj in created if obj.data is not None])
			self.report({'ERROR'}, f"Failed to import CSV: {exc}")
			return {'CANCELLED'}
		
		for obj in context.selected_objects:
			obj.select_set(False)
		view_layer_objects = set(context.view_layer.objects)
		imported = [obj for obj in imported if obj in view_layer_objects]
		for obj in imported:
			obj.select_set(True)
		if imported:
			context.view_layer.objects.active = imported[-1]
		return {'FINISHED'}


class DELIVERYKIT_OT_export_csv_data(bpy.types.Operator, ExportHelper):
	bl_idname = "deliverykit.export_csv_data"
	bl_label = "Export CSV Data"
	bl_options = {'PRESET'}

	filename_ext = ".csv"
	filter_glob: bpy.props.StringProperty(default="*.csv", options={'HIDDEN'}, maxlen=255)
	mode: bpy.props.EnumProperty(name="Mode", items=CSV_MODES, default='POINTS')
	batch_mode: bpy.props.EnumProperty(
		name="Batch Mode",
		description="How multiple resolved objects are written",
		items=EXPORT_BATCH_MODES,
		default='OFF',
	)
	use_selection: bpy.props.BoolProperty(
		name="Selected Objects",
		description="Export selected objects only",
		default=False,
	)
	use_active_collection: bpy.props.BoolProperty(
		name="Active Collection",
		description="Export objects from the active collection",
		default=False,
	)
	collection: bpy.props.StringProperty(
		name="Collection",
		description="Export objects from this collection when set",
		default="",
	)
	space: bpy.props.EnumProperty(
		name="Space",
		items=(('WORLD', 'World', 'World space'), ('LOCAL', 'Local', 'Local object space')),
		default='WORLD',
	)
	channel_x: bpy.props.EnumProperty(name="X", items=CHANNELS, default='x')
	channel_y: bpy.props.EnumProperty(name="Y", items=CHANNELS, default='y')
	channel_z: bpy.props.EnumProperty(name="Z", items=CHANNELS, default='z')
	include_attributes: bpy.props.BoolProperty(
		name="Include Attributes",
		description="Export point-domain custom mesh attributes",
		default=True,
	)
	object_column: bpy.props.BoolProperty(
		name="Object Column",
		description="Write the object name of each row when all objects share one file",
		default=True,
	)

	def draw(self, context):
		layout = self.layout
		is_file_browser = bool(context.space_data and context.space_data.type == 'FILE_BROWSER')
		layout.prop(self, "mode", expand=True)
		layout.prop(self, "batch_mode")
		if self.batch_mode == 'OFF':
			layout.prop(self, "object_column")
		if is_file_browser:
			layout.prop(self, "use_selection")
			layout.prop(self, "use_active_collection")
			layout.prop_search(self, "collection", bpy.data, "collections")
		layout.prop(self, "space", expand=True)
		if self.mode == 'POINTS':
			layout.prop(self, "include_attributes")
			channels = layout.grid_flow(row_major=True, columns=3, even_columns=True, even_rows=False, align=False)
			channels.prop(self, "channel_x", expand=True)
			channels.prop(self, "channel_y", expand=True)
			channels.prop(self, "channel_z", expand=True)

	def invoke(self, context, event):
		obj = context.active_object
		if obj and not self.filepath:
			self.filepath = bpy.path.ensure_ext(bpy.path.abspath(f"//{obj.name}"), self.filename_ext)
		return super().invoke(context, event)

	def execute(self, context):
		objects = export_objects(
			context,
			POINTS_OBJECT_TYPES if self.mode == 'POINTS' else POSITIONS_OBJECT_TYPES,
			use_selection=self.use_selection,
			use_active_collection=self.use_active_collection,
			collection=self.collection,
		)
		if not objects:
			self.report({'ERROR'}, "No exportable objects found.")
			return {'CANCELLED'}
		object_column = self.batch_mode == 'OFF' and self.object_column
		try:
			if self.mode == 'POINTS':
				preferred = ['object', 'x', 'y', 'z'] if object_column else ['x', 'y', 'z']
				if self.batch_mode == 'OFF':
					rows = []
					for obj in objects:
						rows.extend(points_rows_from_object(context, obj, self.channel_x, self.channel_y, self.channel_z, object_column, self.include_attributes, self.space))
					headers = ordered_headers(rows, preferred)
					write_csv_rows(self.filepath, headers, rows)
				else:
					for obj in objects:
						filepath = object_export_path(self.filepath, obj, self.filename_ext)
						rows = points_rows_from_object(context, obj, self.channel_x, self.channel_y, self.channel_z, False, self.include_attributes, self.space)
						headers = ordered_headers(rows, preferred)
						write_csv_rows(filepath, headers, rows)
			else:
				headers = ['frame', 'x', 'y', 'z', 'rotation_x', 'rotation_y', 'rotation_z', 'scale_x', 'scale_y', 'scale_z']
				if self.batch_mode == 'OFF':
					if object_column:
						headers = ['object'] + headers
					rows = position_rows_from_objects(context, objects, object_column, self.space)
					write_csv_rows(self.filepath, headers, [row for obj in objects for row in rows[obj]])
				else:
					rows = position_rows_from_objects(context, objects, False, self.space)
					for obj in objects:
						write_csv_rows(object_export_path(self.filepath, obj, self.filename_ext), headers, rows[obj])
		except Exception as exc:
			self.report({'ERROR'}, f"Failed to export CSV: {exc}")
			return {'CANCELLED'}
		return {'FINISHED'}


class DELIVERYKIT_FH_csv_data(bpy.types.FileHandler):
	bl_idname = "DELIVERYKIT_FH_csv_data"
	bl_label = "CSV Data"
	bl_import_operator = DELIVERYKIT_OT_import_csv_data.bl_idname
	bl_export_operator = DELIVERYKIT_OT_export_csv_data.bl_idname
	bl_file_extensions = ".csv"

	@classmethod
	def poll_drop(cls, context):
		return poll_file_object_drop(context)


def menu_func_import(self, context):
	self.layout.operator(DELIVERYKIT_OT_import_csv_data.bl_idname, text="CSV Data (.csv)")


def menu_func_export(self, context):
	self.layout.operator(DELIVERYKIT_OT_export_csv_data.bl_idname, text="CSV Data (.csv)")


classes = (
	DELIVERYKIT_OT_import_csv_data,
	DELIVERYKIT_OT_export_csv_data,
	DELIVERYKIT_FH_csv_data,
)


def register():
	for cls in classes:
		bpy.utils.register_class(cls)
	bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
	bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
	bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
	bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
