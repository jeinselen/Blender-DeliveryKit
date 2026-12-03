import os
import xml.etree.ElementTree as ET

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper, poll_file_object_drop
from mathutils import Vector

try:
    from .utility_io import CURVE_SPACES, EXPORT_BATCH_MODES, export_curve_data, export_objects, invoke_import, object_export_path, remove_imported
    from .utility_svg import SVG_PIXELS_PER_UNIT, element_subpaths, is_same_point, mat_point, svg_number, svg_shape_elements, vlen, vsub
except ImportError:
    from utility_io import CURVE_SPACES, EXPORT_BATCH_MODES, export_curve_data, export_objects, invoke_import, object_export_path, remove_imported
    from utility_svg import SVG_PIXELS_PER_UNIT, element_subpaths, is_same_point, mat_point, svg_number, svg_shape_elements, vlen, vsub


EPS = 1.0e-9


def vadd(a, b):
    return tuple(x + y for x, y in zip(a, b))


def vmul(a, s):
    return tuple(x * s for x in a)


def vdot(a, b):
    return sum(x * y for x, y in zip(a, b))


def vnorm(a):
    length = vlen(a)
    if length < EPS:
        return tuple(0.0 for _ in a)
    return vmul(a, 1.0 / length)


def bezier_point(p0, p1, p2, p3, t):
    u = 1.0 - t
    return vadd(
        vadd(vmul(p0, u * u * u), vmul(p1, 3.0 * u * u * t)),
        vadd(vmul(p2, 3.0 * u * t * t), vmul(p3, t * t * t)),
    )


def chord_parameters(points):
    distances = [0.0]
    total = 0.0
    for i in range(1, len(points)):
        total += vlen(vsub(points[i], points[i - 1]))
        distances.append(total)
    if total < EPS:
        return [i / max(1, len(points) - 1) for i in range(len(points))]
    return [d / total for d in distances]


def generate_bezier(points, params, left_tangent, right_tangent):
    p0 = points[0]
    p3 = points[-1]
    c00 = c01 = c11 = x0 = x1 = 0.0

    for point, u in zip(points, params):
        b0 = (1.0 - u) ** 3
        b1 = 3.0 * u * (1.0 - u) ** 2
        b2 = 3.0 * u * u * (1.0 - u)
        b3 = u ** 3
        a1 = vmul(left_tangent, b1)
        a2 = vmul(right_tangent, b2)
        tmp = vsub(point, vadd(vmul(p0, b0 + b1), vmul(p3, b2 + b3)))
        c00 += vdot(a1, a1)
        c01 += vdot(a1, a2)
        c11 += vdot(a2, a2)
        x0 += vdot(a1, tmp)
        x1 += vdot(a2, tmp)

    det = c00 * c11 - c01 * c01
    alpha_l = alpha_r = 0.0
    if abs(det) > EPS:
        alpha_l = (x0 * c11 - x1 * c01) / det
        alpha_r = (c00 * x1 - c01 * x0) / det

    seg_len = vlen(vsub(p3, p0))
    if alpha_l < EPS or alpha_r < EPS:
        alpha_l = alpha_r = seg_len / 3.0

    return (p0, vadd(p0, vmul(left_tangent, alpha_l)), vadd(p3, vmul(right_tangent, alpha_r)), p3)


def max_bezier_error(points, curve, params):
    max_error = -1.0
    split = len(points) // 2
    for i in range(1, len(points) - 1):
        error = vlen(vsub(bezier_point(*curve, params[i]), points[i]))
        if error > max_error:
            max_error = error
            split = i
    return max_error, split


def fit_cubic_recursive(points, left_tangent, right_tangent, tolerance, out_segments, depth=0):
    if len(points) == 2:
        dist = vlen(vsub(points[1], points[0])) / 3.0
        out_segments.append((points[0], vadd(points[0], vmul(left_tangent, dist)), vadd(points[1], vmul(right_tangent, dist)), points[1]))
        return

    params = chord_parameters(points)
    curve = generate_bezier(points, params, left_tangent, right_tangent)
    error, split = max_bezier_error(points, curve, params)
    if error <= tolerance or depth >= 24:
        out_segments.append(curve)
        return

    center = vnorm(vsub(points[split + 1], points[split - 1]))
    if vlen(center) < EPS:
        center = left_tangent
    fit_cubic_recursive(points[: split + 1], left_tangent, vmul(center, -1.0), tolerance, out_segments, depth + 1)
    fit_cubic_recursive(points[split:], center, right_tangent, tolerance, out_segments, depth + 1)


def fit_cubic(points, tolerance=0.01, cyclic=False):
    clean = []
    for p in points:
        if not clean or not is_same_point(clean[-1], p):
            clean.append(tuple(float(v) for v in p))
    if len(clean) < 2:
        return []
    if cyclic and not is_same_point(clean[0], clean[-1]):
        clean.append(clean[0])

    left = vnorm(vsub(clean[1], clean[0]))
    right = vnorm(vsub(clean[-2], clean[-1]))
    segments = []
    fit_cubic_recursive(clean, left, right, max(tolerance, 1.0e-5), segments)
    return segments


def nurbs_point_weight(point):
    return float(getattr(point, "weight", point.co[3] if len(point.co) > 3 else 1.0))


def spline_points(spline, matrix=None, dims=3, attributes=False):
    # With attributes, radius and tilt are appended to each coordinate so they're interpolated like Blender does
    result = []
    for p in spline.points:
        co = Vector((p.co[0], p.co[1], p.co[2]))
        if matrix is not None:
            co = matrix @ co
        values = tuple(co[:dims])
        if attributes:
            values += (float(p.radius), float(p.tilt))
        result.append((values, nurbs_point_weight(p)))
    return result


def make_knot_vector(count, order, cyclic=False, endpoint=False, bezier=False):
    # Same knots as Blender's calcknots (curve.cc), returned with the evaluated parameter range
    repeat_inner = order - 1 if bezier else 1
    if endpoint:
        head = order - (1 if cyclic else 0)
    else:
        head = min(2, repeat_inner) if bezier else 1
    tail = 2 * order - 1 if cyclic else (order if endpoint else 0)
    knot_count = count + order + (order - 1 if cyclic else 0)
    knots = [0.0] * knot_count
    remaining = head
    current = 0.0
    offset = 1 if endpoint and cyclic else 0
    if offset:
        current += 1.0
    for i in range(offset, knot_count - tail):
        knots[i] = current
        remaining -= 1
        if remaining == 0:
            current += 1.0
            remaining = repeat_inner
    tail_index = knot_count - tail
    for i in range(tail):
        knots[tail_index + i] = current + (knots[i] - knots[0])
    end = knots[count + order - 1] if cyclic else knots[count]
    return knots, knots[order - 1], end


def deboor_rational(control, degree, knots, u):
    n = len(control) - 1
    if u >= knots[n + 1]:
        span = n
    else:
        span = degree
        for i in range(degree, n + 1):
            if knots[i] <= u < knots[i + 1]:
                span = i
                break

    d = []
    for j in range(degree + 1):
        point, weight = control[span - degree + j]
        d.append([point[k] * weight for k in range(len(point))] + [weight])

    for r in range(1, degree + 1):
        for j in range(degree, r - 1, -1):
            i = span - degree + j
            denom = knots[i + degree + 1 - r] - knots[i]
            alpha = 0.0 if abs(denom) < EPS else (u - knots[i]) / denom
            d[j] = [(1.0 - alpha) * d[j - 1][k] + alpha * d[j][k] for k in range(len(d[j]))]

    w = d[degree][-1]
    if abs(w) < EPS:
        return tuple(d[degree][:-1])
    return tuple(v / w for v in d[degree][:-1])


def evaluate_nurbs_spline(spline, matrix=None, dims=3, samples=None, attributes=False):
    control = spline_points(spline, matrix, dims, attributes)
    count = len(control)
    if count < 2:
        return []
    degree = max(1, min(int(spline.order_u) - 1, count - 1))
    if spline.use_cyclic_u:
        control = control + control[:degree]
    knots, start, end = make_knot_vector(count, degree + 1, bool(spline.use_cyclic_u), bool(spline.use_endpoint_u), bool(spline.use_bezier_u))
    sample_count = samples or max(24, count * max(8, int(spline.order_u) * 6))
    pts = []
    for i in range(sample_count + 1):
        u = start + (end - start) * (i / sample_count)
        pts.append(deboor_rational(control, degree, knots, u))
    return pts


def all_weights_equal(spline):
    if not spline.points:
        return True
    first = nurbs_point_weight(spline.points[0])
    return all(abs(nurbs_point_weight(p) - first) < 1.0e-6 for p in spline.points)


def nurbs_to_bezier_segments(spline, matrix=None, dims=3, tolerance=0.01, samples=None):
    direct_possible = int(spline.order_u) < 4 and all_weights_equal(spline)
    if samples is None:
        samples = evaluate_nurbs_spline(spline, matrix, dims)
    tol = tolerance * (0.25 if direct_possible else 1.0)
    return fit_cubic(samples, tol, bool(spline.use_cyclic_u)), bool(spline.use_cyclic_u)


def bezier_segments_from_spline(spline, matrix=None, dims=3):
    points = spline.bezier_points
    if not points:
        return [], False
    total = len(points) if spline.use_cyclic_u else len(points) - 1
    segments = []
    for i in range(total):
        a = points[i]
        b = points[(i + 1) % len(points)]
        coords = [a.co, a.handle_right, b.handle_left, b.co]
        converted = []
        for co in coords:
            v = Vector((co.x, co.y, co.z))
            if matrix is not None:
                v = matrix @ v
            converted.append(tuple(v[:dims]))
        segments.append(tuple(converted))
    return segments, bool(spline.use_cyclic_u)


def poly_points_from_spline(spline, matrix=None, dims=3):
    points = []
    for p in spline.points:
        v = Vector((p.co[0], p.co[1], p.co[2]))
        if matrix is not None:
            v = matrix @ v
        points.append(tuple(v[:dims]))
    return points, bool(spline.use_cyclic_u)


def add_bezier_spline(curve, segments, cyclic=False):
    if not segments:
        return None
    point_count = len(segments) if cyclic else len(segments) + 1
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(point_count - 1)
    spline.use_cyclic_u = cyclic
    for i, bp in enumerate(spline.bezier_points):
        bp.handle_left_type = "FREE"
        bp.handle_right_type = "FREE"
        bp.co = Vector(segments[i][0] if i < len(segments) else segments[-1][3])
    for i, seg in enumerate(segments):
        spline.bezier_points[i].handle_right = Vector(seg[1])
        spline.bezier_points[(i + 1) % point_count].handle_left = Vector(seg[2])
    return spline


def add_poly_spline(curve, points, cyclic=False):
    if len(points) < 2:
        return None
    spline = curve.splines.new("POLY")
    spline.points.add(len(points) - 1)
    spline.use_cyclic_u = cyclic
    for p, co in zip(spline.points, points):
        p.co = (co[0], co[1], co[2] if len(co) > 2 else 0.0, 1.0)
    return spline


def add_nurbs_from_bezier(curve, source):
    # Same layout as Blender's own Bezier to NURBS conversion: each Bezier point becomes its left handle,
    # control point, and right handle, evaluated with Bezier knots so the shape is unchanged
    points = source.bezier_points
    if len(points) < 2:
        return None
    spline = curve.splines.new("NURBS")
    spline.points.add(len(points) * 3 - 1)
    for index, bezier_point in enumerate(points):
        for offset, co in enumerate((bezier_point.handle_left, bezier_point.co, bezier_point.handle_right)):
            point = spline.points[index * 3 + offset]
            point.co = (co.x, co.y, co.z, 1.0)
            point.radius = bezier_point.radius
            point.tilt = bezier_point.tilt
            point.weight_softbody = bezier_point.weight_softbody
    spline.order_u = 4
    spline.use_cyclic_u = source.use_cyclic_u
    spline.use_endpoint_u = False
    spline.use_bezier_u = True
    return spline


SPLINE_SETTINGS = ("material_index", "use_smooth", "resolution_u", "radius_interpolation", "tilt_interpolation", "hide")


def spline_settings(spline):
    return {key: getattr(spline, key) for key in SPLINE_SETTINGS if hasattr(spline, key)}


def apply_spline_settings(spline, settings):
    for key, value in settings.items():
        try:
            setattr(spline, key, value)
        except (AttributeError, TypeError, ValueError):
            pass


def nearest_sample_attributes(co, samples):
    # Radius and tilt of the evaluated sample closest to a fitted point
    nearest = min(samples, key=lambda sample: (sample[0] - co[0]) ** 2 + (sample[1] - co[1]) ** 2 + (sample[2] - co[2]) ** 2)
    return nearest[3], nearest[4]


def active_curve_objects(context):
    curves = [ob for ob in context.selected_objects if ob.type == "CURVE"]
    if context.object and context.object.type == "CURVE" and context.object not in curves:
        curves.append(context.object)
    return curves


class DELIVERYKIT_OT_curve_derive_bezier(bpy.types.Operator):
    bl_idname = "deliverykit.curve_derive_bezier"
    bl_label = "Derive Bezier from NURBS"
    bl_description = "Replace NURBS splines with sparse Bezier splines while preserving the evaluated curve shape"
    bl_options = {"REGISTER", "UNDO"}

    tolerance: bpy.props.FloatProperty(
        name="Fit Tolerance",
        description="Maximum fitting error in Blender units",
        default=0.01,
        min=0.0001,
        soft_max=1.0,
        precision=4,
    )

    @classmethod
    def poll(cls, context):
        return bool(context.object and context.object.type == "CURVE")

    def execute(self, context):
        original_mode = context.object.mode
        if original_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        converted = 0
        for obj in active_curve_objects(context):
            curve = obj.data
            existing = list(curve.splines)
            for spline in existing:
                if spline.type != "NURBS":
                    continue
                samples = evaluate_nurbs_spline(spline, None, 3, attributes=True)
                positions = [sample[:3] for sample in samples]
                segments, cyclic = nurbs_to_bezier_segments(spline, None, 3, self.tolerance, positions)
                if not segments:
                    continue
                settings = spline_settings(spline)
                curve.splines.remove(spline)
                derived = add_bezier_spline(curve, segments, cyclic)
                apply_spline_settings(derived, settings)
                for bezier_point in derived.bezier_points:
                    bezier_point.radius, bezier_point.tilt = nearest_sample_attributes(bezier_point.co, samples)
                converted += 1
        if original_mode != "OBJECT":
            bpy.ops.object.mode_set(mode=original_mode)
        self.report({"INFO"}, f"Derived {converted} Bezier spline(s) from NURBS")
        return {"FINISHED"}


class DELIVERYKIT_OT_curve_derive_nurbs(bpy.types.Operator):
    bl_idname = "deliverykit.curve_derive_nurbs"
    bl_label = "Derive NURBS from Bezier"
    bl_description = "Replace Bezier splines with exact cubic NURBS splines"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.object and context.object.type == "CURVE")

    def execute(self, context):
        original_mode = context.object.mode
        if original_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        converted = 0
        for obj in active_curve_objects(context):
            curve = obj.data
            existing = list(curve.splines)
            for spline in existing:
                if spline.type != "BEZIER" or len(spline.bezier_points) < 2:
                    continue
                settings = spline_settings(spline)
                derived = add_nurbs_from_bezier(curve, spline)
                curve.splines.remove(spline)
                apply_spline_settings(derived, settings)
                converted += 1
        if original_mode != "OBJECT":
            bpy.ops.object.mode_set(mode=original_mode)
        self.report({"INFO"}, f"Derived {converted} NURBS spline(s) from Bezier")
        return {"FINISHED"}


def svg_xy(point, scale=1.0):
    return point[0] * scale, -point[1] * scale


def path_from_poly(points, cyclic=False, scale=1.0):
    if not points:
        return ""
    x, y = svg_xy(points[0], scale)
    parts = [f"M {svg_number(x)} {svg_number(y)}"]
    for point in points[1:]:
        x, y = svg_xy(point, scale)
        parts.append(f"L {svg_number(x)} {svg_number(y)}")
    if cyclic:
        parts.append("Z")
    return " ".join(parts)


def path_from_beziers(segments, cyclic=False, scale=1.0):
    if not segments:
        return ""
    x, y = svg_xy(segments[0][0], scale)
    parts = [f"M {svg_number(x)} {svg_number(y)}"]
    for p0, p1, p2, p3 in segments:
        x1, y1 = svg_xy(p1, scale)
        x2, y2 = svg_xy(p2, scale)
        x3, y3 = svg_xy(p3, scale)
        parts.append(f"C {svg_number(x1)} {svg_number(y1)} {svg_number(x2)} {svg_number(y2)} {svg_number(x3)} {svg_number(y3)}")
    if cyclic:
        parts.append("Z")
    return " ".join(parts)


def export_svg(filepath, objects, tolerance=0.01, coordinate_scale=SVG_PIXELS_PER_UNIT, view_box_mode="SCENE_ORIGIN", space="WORLD", use_modifiers=True, depsgraph=None):
    paths = []
    bounds = []
    coordinate_scale = max(float(coordinate_scale), EPS)
    for obj in objects:
        if obj.type != "CURVE":
            continue
        matrix = obj.matrix_world if space == "WORLD" else None
        with export_curve_data(obj, depsgraph, use_modifiers) as curve_data:
            for spline in curve_data.splines:
                if spline.type == "BEZIER":
                    segments, cyclic = bezier_segments_from_spline(spline, matrix, 3)
                    d = path_from_beziers(segments, cyclic, coordinate_scale)
                    pts = [p for seg in segments for p in (seg[0], seg[1], seg[2], seg[3])]
                elif spline.type == "POLY":
                    pts, cyclic = poly_points_from_spline(spline, matrix, 3)
                    d = path_from_poly(pts, cyclic, coordinate_scale)
                elif spline.type == "NURBS":
                    segments, cyclic = nurbs_to_bezier_segments(spline, matrix, 3, tolerance)
                    d = path_from_beziers(segments, cyclic, coordinate_scale)
                    pts = [p for seg in segments for p in (seg[0], seg[1], seg[2], seg[3])]
                else:
                    continue
                if d:
                    paths.append(d)
                    bounds.extend(svg_xy(p, coordinate_scale) for p in pts)

    if not paths:
        raise ValueError("No curve splines were found to export")

    min_x = min(p[0] for p in bounds)
    min_y = min(p[1] for p in bounds)
    max_x = max(p[0] for p in bounds)
    max_y = max(p[1] for p in bounds)
    if view_box_mode == "SCENE_ORIGIN":
        min_x = min(min_x, 0.0)
        min_y = min(min_y, 0.0)
        max_x = max(max_x, 0.0)
        max_y = max(max_y, 0.0)
    width = max(max_x - min_x, 1.0)
    height = max(max_y - min_y, 1.0)
    root = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg",
        "version": "1.1",
        "viewBox": f"{svg_number(min_x)} {svg_number(min_y)} {svg_number(width)} {svg_number(height)}",
        "width": svg_number(width),
        "height": svg_number(height),
    })
    for d in paths:
        ET.SubElement(root, "path", {"d": d, "fill": "none", "stroke": "black", "stroke-width": "1"})
    ET.ElementTree(root).write(filepath, encoding="utf-8", xml_declaration=True)


class DELIVERYKIT_OT_export_svg_curve(bpy.types.Operator, ExportHelper):
    bl_idname = "deliverykit.export_svg_curve"
    bl_label = "Export SVG Curves"
    bl_options = {"PRESET"}

    filename_ext = ".svg"
    filter_glob: bpy.props.StringProperty(default="*.svg", options={"HIDDEN"})
    batch_mode: bpy.props.EnumProperty(
        name="Batch Mode",
        description="How multiple resolved curve objects are written",
        items=EXPORT_BATCH_MODES,
        default="OFF",
    )
    use_selection: bpy.props.BoolProperty(
        name="Selected Objects",
        description="Export selected curve objects only",
        default=True,
    )
    use_active_collection: bpy.props.BoolProperty(
        name="Active Collection",
        description="Export curve objects from the active collection",
        default=False,
    )
    collection: bpy.props.StringProperty(
        name="Collection",
        description="Export curve objects from this collection when set",
        default="",
    )
    tolerance: bpy.props.FloatProperty(
        name="NURBS Fit Tolerance",
        default=0.1,
        min=0.0001,
        max=1.0,
        precision=4
    )
    coordinate_scale: bpy.props.FloatProperty(
        name="Coordinate Scale",
        description="SVG units (pixels) per Blender unit",
        default=SVG_PIXELS_PER_UNIT,
        min=0.0001,
        soft_max=10000.0,
        precision=3,
    )
    space: bpy.props.EnumProperty(
        name="Space",
        description="Coordinate space of the exported curves",
        items=CURVE_SPACES,
        default="WORLD",
    )
    use_modifiers: bpy.props.BoolProperty(
        name="Apply Modifiers",
        description="Apply deform modifiers to the curve control points before export",
        default=True,
    )
    view_box_mode: bpy.props.EnumProperty(
        name="ViewBox Mode",
        description="How SVG document bounds are calculated",
        items=(
            ("SCENE_ORIGIN", "Scene Origin", "Keep Blender scene origin inside the SVG viewBox"),
            ("BOUNDS", "Curve Bounds", "Use tight bounds around exported curves"),
        ),
        default="SCENE_ORIGIN",
    )

    def draw(self, context):
        layout = self.layout
        is_file_browser = bool(context.space_data and context.space_data.type == "FILE_BROWSER")
        layout.prop(self, "batch_mode")
        if is_file_browser:
            layout.prop(self, "use_selection")
            layout.prop(self, "use_active_collection")
            layout.prop_search(self, "collection", bpy.data, "collections")
        layout.prop(self, "space", expand=True)
        layout.prop(self, "use_modifiers")
        layout.prop(self, "tolerance")
        layout.prop(self, "coordinate_scale")
        layout.prop(self, "view_box_mode")

    def execute(self, context):
        objects = export_objects(
            context,
            {"CURVE"},
            use_selection=self.use_selection,
            use_active_collection=self.use_active_collection,
            collection=self.collection,
        )
        if not objects:
            self.report({"ERROR"}, "No curve objects were found for export")
            return {"CANCELLED"}
        options = dict(
            tolerance=self.tolerance,
            coordinate_scale=self.coordinate_scale,
            view_box_mode=self.view_box_mode,
            space=self.space,
            use_modifiers=self.use_modifiers,
            depsgraph=context.evaluated_depsgraph_get(),
        )
        try:
            if self.batch_mode == "OFF":
                export_svg(self.filepath, objects, **options)
                export_count = 1
            else:
                export_count = 0
                for obj in objects:
                    output_path = object_export_path(self.filepath, obj, self.filename_ext)
                    export_svg(output_path, [obj], **options)
                    export_count += 1
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Exported {export_count} SVG file(s)")
        return {"FINISHED"}


def import_svg(context, filepath, pixels_per_unit=SVG_PIXELS_PER_UNIT):
    root = ET.parse(filepath).getroot()
    scale = 1.0 / max(float(pixels_per_unit), EPS)
    curve = bpy.data.curves.new(os.path.splitext(os.path.basename(filepath))[0] or "SVG Curves", "CURVE")
    obj = None
    try:
        curve.dimensions = "2D"
        curve.resolution_u = 24

        imported = 0
        for element, transform, _style in svg_shape_elements(root):

            def convert(point):
                x, y = mat_point(transform, point)
                return (x * scale, -y * scale, 0.0)

            for sub in element_subpaths(element):
                if sub.kind == "POLY":
                    spline = add_poly_spline(curve, [convert(point) for point in sub.points], sub.cyclic)
                else:
                    spline = add_bezier_spline(curve, [tuple(convert(point) for point in segment) for segment in sub.segments], sub.cyclic)
                if spline is not None:
                    imported += 1

        if imported == 0:
            raise ValueError("No supported SVG path, rect, circle, ellipse, line, polyline, or polygon elements found")

        obj = bpy.data.objects.new(curve.name, curve)
        context.collection.objects.link(obj)
        context.view_layer.objects.active = obj
        obj.select_set(True)
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.curves.remove(curve)
        raise


class DELIVERYKIT_OT_import_svg_curve(bpy.types.Operator, ImportHelper):
    bl_idname = "deliverykit.import_svg_curve"
    bl_label = "Import SVG Curves"
    bl_options = {"REGISTER", "PRESET", "UNDO"}

    filename_ext = ".svg"
    filter_glob: bpy.props.StringProperty(default="*.svg", options={"HIDDEN"})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: bpy.props.StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})
    pixels_per_unit: bpy.props.FloatProperty(
        name="Pixels per Blender Unit",
        description="SVG units (pixels) per Blender unit",
        default=SVG_PIXELS_PER_UNIT,
        min=0.0001,
        soft_max=10000.0,
        precision=3,
    )

    def invoke(self, context, event):
        return invoke_import(self, context, event)

    def draw(self, context):
        self.layout.prop(self, "pixels_per_unit")

    def execute(self, context):
        base_dir = self.directory or os.path.dirname(self.filepath)
        filepaths = [os.path.join(base_dir, item.name) for item in self.files] if self.files else [self.filepath]
        filepaths = [path for path in filepaths if path and path.lower().endswith(".svg")]
        if not filepaths:
            self.report({"ERROR"}, "No SVG files selected")
            return {"CANCELLED"}
        imported = []
        try:
            for filepath in filepaths:
                imported.append(import_svg(context, filepath, self.pixels_per_unit))
        except Exception as exc:
            remove_imported(imported, [obj.data for obj in imported])
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        for selected in context.selected_objects:
            selected.select_set(False)
        for obj in imported:
            obj.select_set(True)
        context.view_layer.objects.active = imported[-1]
        self.report({"INFO"}, f"Imported {len(imported)} SVG curve object(s)")
        return {"FINISHED"}


class DELIVERYKIT_FH_svg_curve(bpy.types.FileHandler):
    bl_idname = "DELIVERYKIT_FH_svg_curve"
    bl_label = "SVG Curves"
    bl_import_operator = DELIVERYKIT_OT_import_svg_curve.bl_idname
    bl_export_operator = DELIVERYKIT_OT_export_svg_curve.bl_idname
    bl_file_extensions = ".svg"

    @classmethod
    def poll_drop(cls, context):
        return poll_file_object_drop(context)


classes = (
    DELIVERYKIT_OT_curve_derive_bezier,
    DELIVERYKIT_OT_curve_derive_nurbs,
    DELIVERYKIT_OT_export_svg_curve,
    DELIVERYKIT_OT_import_svg_curve,
    DELIVERYKIT_FH_svg_curve,
)


def curve_edit_menu(self, context):
    self.layout.separator()
    self.layout.operator(DELIVERYKIT_OT_curve_derive_bezier.bl_idname)
    self.layout.operator(DELIVERYKIT_OT_curve_derive_nurbs.bl_idname)


def export_menu(self, context):
    self.layout.operator(DELIVERYKIT_OT_export_svg_curve.bl_idname, text="SVG Curves (.svg)")


def import_menu(self, context):
    self.layout.operator(DELIVERYKIT_OT_import_svg_curve.bl_idname, text="SVG Curves (.svg)")


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_edit_curve.append(curve_edit_menu)
    bpy.types.TOPBAR_MT_file_export.append(export_menu)
    bpy.types.TOPBAR_MT_file_import.append(import_menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(import_menu)
    bpy.types.TOPBAR_MT_file_export.remove(export_menu)
    bpy.types.VIEW3D_MT_edit_curve.remove(curve_edit_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
