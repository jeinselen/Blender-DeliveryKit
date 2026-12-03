import bpy
import os
from contextlib import contextmanager

from bpy_extras.io_utils import ImportHelper


EXPORT_BATCH_MODES = (
    ("OFF", "Off", "Export all resolved objects to one file"),
    ("OBJECT", "Object", "Export each resolved object to a separate file"),
)

# Object types accepted by the CSV exporters (shared with the Delivery panel)
POINTS_OBJECT_TYPES = {'MESH'}
POSITIONS_OBJECT_TYPES = {'CURVE', 'EMPTY', 'FONT', 'MESH', 'META', 'SURFACE'}

CURVE_SPACES = (
    ("WORLD", "World", "Export world space coordinates (object transforms applied)"),
    ("OBJECT", "Object", "Export object space coordinates (object transforms ignored)"),
)


def invoke_import(operator, context, event):
    # Drag-and-drop and scripts provide the files; File menu entries need the file browser
    if operator.filepath or operator.files:
        return operator.execute(context)
    return ImportHelper.invoke(operator, context, event)


def remove_imported(objects=(), data=()):
    # Removes objects and data-blocks created by a failed import
    for obj in objects:
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except ReferenceError:
            pass
    collections = {"CURVE": bpy.data.curves, "MESH": bpy.data.meshes}
    for block in data:
        try:
            if block.users == 0 and block.id_type in collections:
                collections[block.id_type].remove(block)
        except ReferenceError:
            pass


def export_objects(
    context,
    object_types,
    *,
    use_selection=False,
    use_active_collection=False,
    collection="",
):
    if collection:
        source_collection = bpy.data.collections.get(collection)
        objects = list(source_collection.all_objects) if source_collection else []
    elif use_selection:
        objects = list(context.selected_objects)
    elif use_active_collection:
        objects = list(context.collection.all_objects) if context.collection else []
    else:
        objects = list(context.scene.objects)
    
    allowed_types = set(object_types)
    return [obj for obj in dict.fromkeys(objects) if obj.type in allowed_types]


@contextmanager
def export_curve_data(obj, depsgraph=None, use_modifiers=False):
    # Yields the curve data to export; with modifiers, a temporary curve with deform modifiers applied
    if not use_modifiers or depsgraph is None:
        yield obj.data
        return
    evaluated = obj.evaluated_get(depsgraph)
    try:
        yield evaluated.to_curve(depsgraph, apply_modifiers=True)
    finally:
        evaluated.to_curve_clear()


def safe_file_name(name):
    # Replace characters that are invalid in file names on common platforms
    cleaned = "".join("_" if char in '\\/:*?"<>|' or ord(char) < 32 else char for char in name).strip()
    return cleaned or "Untitled"


def object_export_path(filepath, obj, extension):
    base_dir = bpy.path.abspath("//")
    if filepath:
        base_dir = bpy.path.abspath(filepath)
        if base_dir.lower().endswith(extension.lower()):
            base_dir = os.path.dirname(base_dir)
    return os.path.join(base_dir, safe_file_name(obj.name) + extension)
