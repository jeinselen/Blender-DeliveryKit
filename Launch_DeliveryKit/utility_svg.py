import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass


###########################################################################
# SVG elements shared by the SVG Curve and SVG Mesh features

EPS = 1.0e-9
SVG_PIXELS_PER_UNIT = 1000.0


def vsub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def vlen(a):
    return math.sqrt(max(0.0, sum(x * x for x in a)))


def vlerp(a, b, t):
    return tuple((1.0 - t) * x + t * y for x, y in zip(a, b))


def is_same_point(a, b, eps=1.0e-7):
    return vlen(vsub(a, b)) <= eps


def svg_number(v):
    if abs(v) < 1.0e-9:
        v = 0.0
    return f"{v:.6g}"


TOKEN_RE = re.compile(r"[AaCcHhLlMmQqSsTtVvZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


@dataclass
class SvgSubpath:
    kind: str
    points: list
    segments: list
    cyclic: bool = False


def parse_float(tokens, index):
    return float(tokens[index]), index + 1


def parse_flag(tokens, index):
    # Arc flags are a single "0" or "1" that may run into the next number ("0010" is 0, 0, 10)
    token = tokens[index]
    if token[0] not in "01":
        raise ValueError(f"Invalid arc flag: {token}")
    if len(token) == 1:
        return token == "1", index + 1
    tokens[index] = token[1:]
    return token[0] == "1", index


def svg_to_blender(p):
    return (float(p[0]), -float(p[1]), 0.0)


def reflect(point, around):
    return (2.0 * around[0] - point[0], 2.0 * around[1] - point[1])


def arc_to_cubic_segments(start, end, rx, ry, rotation, large_arc, sweep):
    """Convert one SVG endpoint-parameterized elliptical arc to cubic segments."""
    rx, ry = abs(float(rx)), abs(float(ry))
    if rx < EPS or ry < EPS or is_same_point(start, end):
        p0, p3 = svg_to_blender(start), svg_to_blender(end)
        return [(p0, vlerp(p0, p3, 1 / 3), vlerp(p0, p3, 2 / 3), p3)]
    phi = math.radians(float(rotation) % 360.0)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx, dy = (start[0] - end[0]) * 0.5, (start[1] - end[1]) * 0.5
    x1 = cos_phi * dx + sin_phi * dy
    y1 = -sin_phi * dx + cos_phi * dy
    radii = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if radii > 1.0:
        scale = math.sqrt(radii)
        rx, ry = rx * scale, ry * scale
    numerator = max(0.0, rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1)
    denominator = max(EPS, rx * rx * y1 * y1 + ry * ry * x1 * x1)
    factor = (-1.0 if bool(large_arc) == bool(sweep) else 1.0) * math.sqrt(numerator / denominator)
    cx1 = factor * (rx * y1 / ry)
    cy1 = factor * (-ry * x1 / rx)
    center = (
        cos_phi * cx1 - sin_phi * cy1 + (start[0] + end[0]) * 0.5,
        sin_phi * cx1 + cos_phi * cy1 + (start[1] + end[1]) * 0.5,
    )

    def angle(u, v):
        return math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])

    initial = ((x1 - cx1) / rx, (y1 - cy1) / ry)
    final = ((-x1 - cx1) / rx, (-y1 - cy1) / ry)
    theta = math.atan2(initial[1], initial[0])
    delta = angle(initial, final)
    if not sweep and delta > 0.0:
        delta -= math.tau
    elif sweep and delta < 0.0:
        delta += math.tau
    count = max(1, int(math.ceil(abs(delta) / (math.pi * 0.5))))
    step = delta / count

    def point_and_derivative(value):
        cos_t, sin_t = math.cos(value), math.sin(value)
        point = (
            center[0] + cos_phi * rx * cos_t - sin_phi * ry * sin_t,
            center[1] + sin_phi * rx * cos_t + cos_phi * ry * sin_t,
        )
        derivative = (
            -cos_phi * rx * sin_t - sin_phi * ry * cos_t,
            -sin_phi * rx * sin_t + cos_phi * ry * cos_t,
        )
        return point, derivative

    segments = []
    for index in range(count):
        a, b = theta + index * step, theta + (index + 1) * step
        p0, d0 = point_and_derivative(a)
        p3, d3 = point_and_derivative(b)
        handle = 4.0 / 3.0 * math.tan(step * 0.25)
        p1 = (p0[0] + handle * d0[0], p0[1] + handle * d0[1])
        p2 = (p3[0] - handle * d3[0], p3[1] - handle * d3[1])
        segments.append(tuple(svg_to_blender(point) for point in (p0, p1, p2, p3)))
    return segments


def parse_path_data(d):
    tokens = TOKEN_RE.findall(d.replace(",", " "))
    paths = []
    i = 0
    cmd = None
    current = (0.0, 0.0)
    start = (0.0, 0.0)
    last_cubic = None
    last_quad = None
    sub = None

    def close_subpath():
        nonlocal sub, current
        if sub and (sub.points or sub.segments):
            if sub.cyclic and sub.kind == "BEZIER" and sub.segments and not is_same_point(svg_to_blender(current), svg_to_blender(start)):
                p0 = svg_to_blender(current)
                p3 = svg_to_blender(start)
                sub.segments.append((p0, vlerp(p0, p3, 1 / 3), vlerp(p0, p3, 2 / 3), p3))
            if sub.cyclic and sub.kind == "POLY" and len(sub.points) > 2 and is_same_point(sub.points[0], sub.points[-1]):
                sub.points.pop()
            paths.append(sub)
        sub = None

    def promote_to_bezier():
        if not sub or sub.kind == "BEZIER":
            return
        pts = sub.points
        sub.kind = "BEZIER"
        sub.segments = []
        for a, b in zip(pts, pts[1:]):
            sub.segments.append((a, vlerp(a, b, 1 / 3), vlerp(a, b, 2 / 3), b))

    # Path data with an error renders up to the last complete segment, as the SVG spec requires
    try:
        while i < len(tokens):
            if re.match(r"^[A-Za-z]$", tokens[i]):
                cmd = tokens[i]
                i += 1
            if cmd is None:
                break
            absolute = cmd.isupper()
            c = cmd.upper()
            if c == "Z":
                if sub:
                    sub.cyclic = True
                close_subpath()
                current = start
                cmd = None
                last_cubic = last_quad = None
                continue

            def next_point():
                nonlocal i
                x, i2 = parse_float(tokens, i)
                y, i3 = parse_float(tokens, i2)
                i = i3
                if not absolute:
                    return (current[0] + x, current[1] + y)
                return (x, y)

            if c == "M":
                close_subpath()
                current = next_point()
                start = current
                sub = SvgSubpath("POLY", [svg_to_blender(current)], [])
                cmd = "L" if absolute else "l"
                last_cubic = last_quad = None
                continue
            if sub is None:
                sub = SvgSubpath("POLY", [svg_to_blender(current)], [])
            if c in {"L", "H", "V"}:
                while i < len(tokens) and not re.match(r"^[A-Za-z]$", tokens[i]):
                    if c == "L":
                        target = next_point()
                    elif c == "H":
                        x, i = parse_float(tokens, i)
                        target = (x, current[1]) if absolute else (current[0] + x, current[1])
                    else:
                        y, i = parse_float(tokens, i)
                        target = (current[0], y) if absolute else (current[0], current[1] + y)
                    if sub.kind == "POLY":
                        sub.points.append(svg_to_blender(target))
                    else:
                        p0 = svg_to_blender(current)
                        p3 = svg_to_blender(target)
                        sub.segments.append((p0, vlerp(p0, p3, 1 / 3), vlerp(p0, p3, 2 / 3), p3))
                    current = target
                last_cubic = last_quad = None
                continue
            if c in {"C", "S", "Q", "T"}:
                if sub.kind == "POLY":
                    promote_to_bezier()
                while i < len(tokens) and not re.match(r"^[A-Za-z]$", tokens[i]):
                    if c == "C":
                        c1 = next_point()
                        c2 = next_point()
                        target = next_point()
                        last_cubic = c2
                        last_quad = None
                    elif c == "S":
                        c1 = reflect(last_cubic, current) if last_cubic else current
                        c2 = next_point()
                        target = next_point()
                        last_cubic = c2
                        last_quad = None
                    else:
                        if c == "T":
                            q1 = reflect(last_quad, current) if last_quad else current
                        else:
                            q1 = next_point()
                        target = next_point()
                        c1 = (current[0] + (2.0 / 3.0) * (q1[0] - current[0]), current[1] + (2.0 / 3.0) * (q1[1] - current[1]))
                        c2 = (target[0] + (2.0 / 3.0) * (q1[0] - target[0]), target[1] + (2.0 / 3.0) * (q1[1] - target[1]))
                        last_quad = q1
                        last_cubic = None
                    sub.segments.append(tuple(svg_to_blender(p) for p in (current, c1, c2, target)))
                    current = target
                continue
            if c == "A":
                if sub.kind == "POLY":
                    promote_to_bezier()
                while i < len(tokens) and not re.match(r"^[A-Za-z]$", tokens[i]):
                    rx, i = parse_float(tokens, i)
                    ry, i = parse_float(tokens, i)
                    rotation, i = parse_float(tokens, i)
                    large_arc, i = parse_flag(tokens, i)
                    sweep, i = parse_flag(tokens, i)
                    target = next_point()
                    sub.segments.extend(arc_to_cubic_segments(current, target, rx, ry, rotation, large_arc, sweep))
                    current = target
                last_cubic = last_quad = None
                continue
    except (IndexError, ValueError):
        pass
    close_subpath()
    return paths



NUMBER_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
IDENTITY_2D = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
SVG_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
DEFAULT_SVG_STYLE = {"fill": "black", "fill-opacity": "1", "stroke": "none", "stroke-opacity": "1", "stroke-width": "1", "opacity": "1", "fill-rule": "nonzero"}


def svg_tag(element):
    return element.tag.rsplit("}", 1)[-1]


def svg_numbers(text):
    return [float(value) for value in NUMBER_RE.findall(text or "")]


def mat_mul(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][col] for k in range(3)) for col in range(3)) for row in range(3))


def mat_point(matrix, point):
    x, y = point[0], point[1]
    return (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2], matrix[1][0] * x + matrix[1][1] * y + matrix[1][2])


def svg_transform(text):
    result = IDENTITY_2D
    for name, body in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", text or ""):
        values = svg_numbers(body)
        name = name.lower()
        if name == "matrix" and len(values) >= 6:
            a, b, c, d, e, f = values[:6]
            current = ((a, c, e), (b, d, f), (0.0, 0.0, 1.0))
        elif name == "translate" and values:
            current = ((1.0, 0.0, values[0]), (0.0, 1.0, values[1] if len(values) > 1 else 0.0), (0.0, 0.0, 1.0))
        elif name == "scale" and values:
            sy = values[1] if len(values) > 1 else values[0]
            current = ((values[0], 0.0, 0.0), (0.0, sy, 0.0), (0.0, 0.0, 1.0))
        elif name == "rotate" and values:
            angle = math.radians(values[0])
            c, s = math.cos(angle), math.sin(angle)
            rotation = ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))
            if len(values) >= 3:
                cx, cy = values[1:3]
                current = mat_mul(((1.0, 0.0, cx), (0.0, 1.0, cy), (0.0, 0.0, 1.0)), mat_mul(rotation, ((1.0, 0.0, -cx), (0.0, 1.0, -cy), (0.0, 0.0, 1.0))))
            else:
                current = rotation
        elif name == "skewx" and values:
            current = ((1.0, math.tan(math.radians(values[0])), 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        elif name == "skewy" and values:
            current = ((1.0, 0.0, 0.0), (math.tan(math.radians(values[0])), 1.0, 0.0), (0.0, 0.0, 1.0))
        else:
            continue
        result = mat_mul(result, current)
    return result


def svg_style(element, inherited):
    result = dict(inherited)
    inline = {}
    for declaration in (element.get("style") or "").split(";"):
        if ":" in declaration:
            key, value = declaration.split(":", 1)
            inline[key.strip()] = value.strip()
    for key in ("fill", "fill-opacity", "stroke", "stroke-opacity", "stroke-width", "opacity", "fill-rule", "display", "visibility"):
        if element.get(key) is not None:
            result[key] = element.get(key)
        if key in inline:
            result[key] = inline[key]
    return result


def svg_shape_elements(root):
    # Visible shape elements in document order, with their accumulated transform and inherited style
    ids = {element.get("id"): element for element in root.iter() if element.get("id")}
    elements = []

    def walk(element, parent_transform, inherited_style, use_stack=()):
        name = svg_tag(element)
        style = svg_style(element, inherited_style)
        if style.get("display") == "none" or style.get("visibility") == "hidden":
            return
        transform = mat_mul(parent_transform, svg_transform(element.get("transform")))
        if name == "use":
            reference = (element.get("href") or element.get("{http://www.w3.org/1999/xlink}href") or "").lstrip("#")
            if reference and reference in ids and reference not in use_stack:
                translate = ((1.0, 0.0, float(element.get("x", 0))), (0.0, 1.0, float(element.get("y", 0))), (0.0, 0.0, 1.0))
                walk(ids[reference], mat_mul(transform, translate), style, use_stack + (reference,))
            return
        if name in SVG_TAGS:
            elements.append((element, transform, style))
        if name not in {"defs", "symbol"}:
            for child in element:
                walk(child, transform, style, use_stack)

    walk(root, IDENTITY_2D, DEFAULT_SVG_STYLE)
    return elements


def circle_subpath(cx, cy, rx, ry):
    k = 0.5522847498307936
    points = [(cx + rx, cy), (cx, cy + ry), (cx - rx, cy), (cx, cy - ry)]
    segments = []
    handles = [
        ((cx + rx, cy + k * ry), (cx + k * rx, cy + ry)),
        ((cx - k * rx, cy + ry), (cx - rx, cy + k * ry)),
        ((cx - rx, cy - k * ry), (cx - k * rx, cy - ry)),
        ((cx + k * rx, cy - ry), (cx + rx, cy - k * ry)),
    ]
    for index, (p1, p2) in enumerate(handles):
        segments.append((points[index], p1, p2, points[(index + 1) % 4]))
    return SvgSubpath("BEZIER", [], segments, True)


def element_subpaths(element):
    # Subpaths of one shape element in SVG coordinates (Y down, untransformed)
    name = svg_tag(element)
    if name == "path":
        paths = parse_path_data(element.get("d", ""))
        for subpath in paths:
            subpath.points = [(point[0], -point[1]) for point in subpath.points]
            subpath.segments = [tuple((point[0], -point[1]) for point in segment) for segment in subpath.segments]
        return paths
    if name in {"polygon", "polyline"}:
        values = svg_numbers(element.get("points", ""))
        return [SvgSubpath("POLY", [(values[index], values[index + 1]) for index in range(0, len(values) - 1, 2)], [], name == "polygon")]
    if name == "line":
        return [SvgSubpath("POLY", [(float(element.get("x1", 0)), float(element.get("y1", 0))), (float(element.get("x2", 0)), float(element.get("y2", 0)))], [], False)]
    if name == "circle":
        radius = float(element.get("r", 0))
        return [circle_subpath(float(element.get("cx", 0)), float(element.get("cy", 0)), radius, radius)]
    if name == "ellipse":
        return [circle_subpath(float(element.get("cx", 0)), float(element.get("cy", 0)), float(element.get("rx", 0)), float(element.get("ry", 0)))]
    if name == "rect":
        x, y = float(element.get("x", 0)), float(element.get("y", 0))
        width, height = float(element.get("width", 0)), float(element.get("height", 0))
        rx = min(abs(float(element.get("rx", element.get("ry", 0)) or 0)), width * 0.5)
        ry = min(abs(float(element.get("ry", element.get("rx", 0)) or 0)), height * 0.5)
        if rx <= EPS or ry <= EPS:
            return [SvgSubpath("POLY", [(x, y), (x + width, y), (x + width, y + height), (x, y + height)], [], True)]
        # Rounded rectangles are expressed as a path so Blender handles their fill and holes.
        d = f"M {x + rx},{y} H {x + width - rx} Q {x + width},{y} {x + width},{y + ry} V {y + height - ry} Q {x + width},{y + height} {x + width - rx},{y + height} H {x + rx} Q {x},{y + height} {x},{y + height - ry} V {y + ry} Q {x},{y} {x + rx},{y} Z"
        return element_subpaths(ET.Element("path", {"d": d}))
    return []
