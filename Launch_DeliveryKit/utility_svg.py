import math
from dataclasses import dataclass


###########################################################################
# SVG elements shared by the SVG Curve and SVG Mesh features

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


@dataclass
class SvgSubpath:
    """One subpath in SVG pixels (Y down) with transforms applied: POLY points or cubic BEZIER segments."""
    kind: str
    points: list
    segments: list
    cyclic: bool = False


@dataclass
class SvgShape:
    """One visible shape in document order. Fill and stroke are sRGB (r, g, b, a) floats, or None for "none"."""
    subpaths: list
    fill: tuple = None
    stroke: tuple = None


def _svgelements():
    # Imported on first use so the I/O modules register without the bundled wheel on the path
    try:
        import svgelements
    except ImportError as exc:
        raise ImportError("The bundled svgelements wheel is missing; reinstall the Delivery Kit extension") from exc
    return svgelements


def _xy(point):
    return (float(point.x), float(point.y))


def _line_segment(a, b):
    return (a, vlerp(a, b, 1 / 3), vlerp(a, b, 2 / 3), b)


def _path_subpaths(path, svgelements):
    subpaths = []
    sub = None
    current = start = (0.0, 0.0)

    def finish():
        nonlocal sub
        if sub is not None:
            if sub.cyclic and sub.kind == "BEZIER" and sub.segments and not is_same_point(current, start):
                sub.segments.append(_line_segment(current, start))
            if sub.cyclic and sub.kind == "POLY" and len(sub.points) > 2 and is_same_point(sub.points[0], sub.points[-1]):
                sub.points.pop()
            if sub.segments or len(sub.points) >= 2:
                subpaths.append(sub)
        sub = None

    def promote():
        # Curves turn the line points collected so far into straight cubic segments
        if sub.kind == "POLY":
            sub.kind = "BEZIER"
            sub.segments = [_line_segment(a, b) for a, b in zip(sub.points, sub.points[1:])]
            sub.points = []

    for segment in path.segments(transformed=True):
        if isinstance(segment, svgelements.Move):
            finish()
            current = start = _xy(segment.end)
            continue
        if isinstance(segment, svgelements.Close):
            if sub is not None:
                sub.cyclic = True
            finish()
            current = start
            continue
        if sub is None:
            sub = SvgSubpath("POLY", [current], [])
        target = _xy(segment.end)
        if isinstance(segment, svgelements.Line):
            if sub.kind == "POLY":
                sub.points.append(target)
            else:
                sub.segments.append(_line_segment(current, target))
        elif isinstance(segment, svgelements.QuadraticBezier):
            promote()
            control = _xy(segment.control)
            sub.segments.append((current, vlerp(current, control, 2 / 3), vlerp(target, control, 2 / 3), target))
        elif isinstance(segment, svgelements.CubicBezier):
            promote()
            sub.segments.append((current, _xy(segment.control1), _xy(segment.control2), target))
        elif isinstance(segment, svgelements.Arc):
            promote()
            # One cubic per quarter turn (svgelements defaults to twelve per full turn)
            count = max(1, math.ceil(abs(segment.sweep) / (math.pi / 2) - 1.0e-9))
            sub.segments.extend(tuple(_xy(point) for point in (cubic.start, cubic.control1, cubic.control2, cubic.end)) for cubic in segment.as_cubic_curves(arc_required=count))
        else:
            continue
        current = target
    finish()
    return subpaths


def _rgba(color, opacity):
    if color is None or color.value is None:
        return None
    return (color.red / 255.0, color.green / 255.0, color.blue / 255.0, max(0.0, min(1.0, color.opacity * opacity)))


def read_svg_shapes(filepath):
    """Visible shapes of an SVG file in document order, parsed with svgelements.

    Transforms, `use`, `defs`, `display`/`visibility`, CSS styles, units, and style inheritance come from
    svgelements. Coordinates stay in the file's user units; the viewBox scale is not applied."""
    svgelements = _svgelements()
    svg = svgelements.SVG.parse(filepath, reify=False)
    # svgelements bakes the viewBox into every shape transform; imports keep user units instead
    undo = ~svgelements.Matrix(svg.viewbox_transform)
    shapes = []
    for element in svg.elements():
        if not isinstance(element, svgelements.Shape) or element.values.get("visibility") == "hidden":
            continue
        try:
            opacity = float(element.values.get("opacity", 1.0))
        except (TypeError, ValueError):
            opacity = 1.0
        shapes.append(SvgShape(_path_subpaths(svgelements.Path(element) * undo, svgelements), _rgba(element.fill, opacity), _rgba(element.stroke, opacity)))
    return shapes
