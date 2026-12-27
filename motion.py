"""Reusable, local motion graphics for BGR videos. No external assets or scripts.

Positions are fractions of the output width and height. Radius, line width and
type scale with the shorter side. Times are seconds from the start of the cut.
Call validate once, then bounds for the chosen aspect ratio, then paint on each
source frame after masking and before subtitles. Never replace actual dialogue.
"""

import itertools
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

_FIELDS = {
    "arrow": {"x", "y", "x2", "y2"},
    "circle": {"x", "y", "r"},
    "card": {"x", "y", "text"},
    "bars": {"x", "y", "labels", "values"},
    "route": {"points"},
    "route3d": {"x", "y", "size", "points"},
    "pin3d": {"x", "y", "size"},
    "object3d": {"x", "y", "size"},
}
_COMMON = {"kind", "start", "end", "color"}
_NAVY = "#122235"
_WHITE = "#FFFEF9"
# The entire scene fits a radius-1.25 sphere. With nearest camera at 3.8
# and fixed focal length 1.32, the projected radius stays below 0.46.
_CAMERA = {
    "yaw": (-360, 360, [-25, 35]),
    "pitch": (5, 80, [49, 34]),
    "distance": (3.8, 7, [4.8, 4.0]),
}


def _check(condition, why):
    if not condition:
        raise ValueError("graphic: " + why)


def _num(n):
    return type(n) in (int, float) and abs(n) < 1e12 and math.isfinite(n)


def _label(s, limit):
    return isinstance(s, str) and s.isprintable() and s.strip() and len(s) <= limit


def _coordinate(n):
    return _num(n) and 0 <= n <= 1


def validate(graphics, duration):
    """Reject unknown properties, out-of-cut timing and overcrowded overlays."""
    _check(
        isinstance(graphics, list) and len(graphics) <= 64, "supply at most 64 items"
    )
    _check(_num(duration) and duration > 0, "invalid duration")
    events = []
    for g in graphics:
        _check(isinstance(g, dict), "expected an object")
        k = g.get("kind")
        _check(isinstance(k, str) and k in _FIELDS, "unknown kind")
        optional = {"detail"} if k == "card" else set()
        if k.endswith("3d"):
            optional.add("camera")
            if k == "object3d":
                optional.add("shape")
                _check(
                    g.get("shape", "cube") in ("cube", "octahedron"), "unknown 3D shape"
                )
            _check(_num(g.get("size")) and 0.16 <= g["size"] <= 0.70, "invalid 3D size")
            camera = g.get("camera", {})
            _check(
                isinstance(camera, dict) and set(camera) <= set(_CAMERA),
                "unknown camera control",
            )
            for key, pair in camera.items():
                low, high, _ = _CAMERA[key]
                _check(
                    isinstance(pair, list)
                    and len(pair) == 2
                    and all(_num(v) and low <= v <= high for v in pair),
                    "invalid camera " + key,
                )

        _check(
            _FIELDS[k] <= set(g) <= _FIELDS[k] | _COMMON | optional,
            "check " + k + " fields",
        )
        a, b = g.get("start"), g.get("end")
        _check(
            _num(a) and _num(b) and 0 <= a < b <= duration + 1e-6, "time outside cut"
        )
        events.extend(((a, 1), (b, -1)))
        color = g.get("color", "#FFDC76")
        _check(
            isinstance(color, str) and re.fullmatch("#[0-9A-Fa-f]{6}", color),
            "invalid colour",
        )
        _check(
            all(_coordinate(g[key]) for key in _FIELDS[k] & {"x", "y", "x2", "y2"}),
            "bad position",
        )
        if k == "arrow":
            _check(
                math.hypot(g["x2"] - g["x"], g["y2"] - g["y"]) >= 0.045,
                "arrow too short",
            )
        elif k == "circle":
            _check(_num(g["r"]) and 0.02 <= g["r"] <= 0.35, "invalid radius")
        elif k == "card":
            _check(
                _label(g["text"], 18)
                and ("detail" not in g or _label(g["detail"], 20)),
                "bad card text",
            )
        elif k == "bars":
            labels, values = g["labels"], g["values"]
            _check(
                isinstance(labels, list)
                and len(labels) == 2
                and all(_label(s, 10) for s in labels),
                "two bar labels required",
            )
            _check(
                isinstance(values, list)
                and len(values) == 2
                and all(_num(v) and v >= 0 and len(str(v)) <= 8 for v in values)
                and max(values) > 0,
                "two nonnegative values required, one positive",
            )
        elif k in ("route", "route3d"):
            points = g["points"]
            _check(
                isinstance(points, list)
                and 2 <= len(points) <= 12
                and all(
                    isinstance(p, list) and len(p) == 2 and all(map(_coordinate, p))
                    for p in points
                ),
                "route needs 2 to 12 pairs",
            )
            _check(
                all(p != q for p, q in itertools.pairwise(points)),
                "duplicate route stop",
            )
    active = 0
    for _, delta in sorted(events):
        active += delta
        _check(active <= 3, "at most three graphics can overlap")


def bounds(graphic, width, height):
    """Return conservative half-open bounds for the whole motion in pixels."""
    g = graphic
    side = min(width, height)
    k = g["kind"]
    if k in ("card", "bars", "circle") or k.endswith("3d"):
        x, y = g["x"] * width, g["y"] * height
        if k == "circle":
            a = b = side * (g["r"] + 0.012)
        elif k.endswith("3d"):
            a = b = side * g["size"] / 2
        else:
            a = side * 0.33
            b = side * (0.08 if k == "card" else 0.11)
        x0, y0, x1, y1 = x - a, y - b, x + a, y + b
    else:
        points = [(g["x"], g["y"]), (g["x2"], g["y2"])] if k == "arrow" else g["points"]
        xx, yy = zip(*points)
        margin = side * (0.028 if k == "arrow" else 0.022)
        x0, x1 = min(xx) * width - margin, max(xx) * width + margin
        y0, y1 = min(yy) * height - margin, max(yy) * height + margin
    left, top, right, bottom = (
        (0.065, 0.095, 0.86, 0.78) if height > width else (0.05, 0.06, 0.95, 0.92)
    )
    _check(
        x0 >= left * width
        and x1 <= right * width
        and y0 >= top * height
        and y1 <= bottom * height,
        "outside safe area",
    )
    return math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)


@lru_cache(maxsize=36)
def _font(folder, size):
    return ImageFont.truetype(str(Path(folder) / "NotoSansCJK-Bold.ttc"), size, index=1)


def _text(draw, folder, xy, text, limit, size, color, anchor="lm"):
    # Fit the original string. Never silently truncate names or values.
    font = _font(folder, size)
    if font.getlength(text) > limit:
        size = max(1, math.floor(size * limit / font.getlength(text)))
        font = _font(folder, size)
        while size > 1 and font.getlength(text) > limit:
            size -= 1
            font = _font(folder, size)
    draw.text(xy, text, font=font, fill=color, anchor=anchor)


def _dot(draw, xy, radius, ink):
    x, y = xy
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ink)


def _panel(draw, g, w, h, u, ink, progress, folder):
    # Card and comparison remain centred as they settle into place.
    inset = round((1 - progress) * u * 0.022)
    draw.rounded_rectangle(
        (inset, inset, w - inset - 1, h - inset - 1), u * 0.035, fill=(13, 28, 47, 235)
    )
    if g["kind"] == "card":
        cx, cy = 0.115 * w, 0.44 * h
        r = 0.21 * h
        draw.polygon(
            [
                (cx - r * 0.85, cy + r * 0.48),
                (cx + r * 0.85, cy + r * 0.48),
                (cx, cy + r * 1.72),
            ],
            fill=ink,
        )
        _dot(draw, (cx, cy), r, ink)
        _dot(draw, (cx, cy), r * 0.38, _NAVY)
        detail = g.get("detail")
        _text(
            draw,
            folder,
            (w * 0.21, h * (0.355 if detail else 0.48)),
            g["text"],
            w * 0.72,
            round(u * 0.047),
            _WHITE,
        )
        if detail:
            _text(
                draw,
                folder,
                (w * 0.21, h * 0.70),
                detail,
                w * 0.72,
                round(u * 0.033),
                "#C1D4E6",
            )
    else:
        for i, (name, value) in enumerate(zip(g["labels"], g["values"])):
            y = (0.21 + i * 0.43) * h
            _text(draw, folder, (0.07 * w, y), name, 0.48 * w, round(u * 0.035), _WHITE)
            _text(
                draw,
                folder,
                (0.93 * w, y),
                str(value),
                0.31 * w,
                round(u * 0.035),
                _WHITE,
                "rm",
            )
            top, bottom = y + 0.126 * h, y + 0.194 * h
            draw.rounded_rectangle(
                (0.07 * w, top, 0.93 * w, bottom), h * 0.034, fill="#41556C"
            )
            length = 0.86 * w * progress * value / max(g["values"])
            if length >= 1:
                draw.rounded_rectangle(
                    (0.07 * w, top, 0.07 * w + length, bottom),
                    min(length / 2, h * 0.034),
                    fill=ink if i == 0 else "#BBE4FF",
                )


def _path(draw, g, point, u, ink, progress):
    pen = max(1, round(u * 0.008))
    if g["kind"] == "arrow":
        x, y = point(g["x"], g["y"])
        endx, endy = point(g["x2"], g["y2"])
        dx, dy = endx - x, endy - y
        tx, ty = x + dx * progress, y + dy * progress
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        size = min(u * 0.038, length * progress * 0.6)
        cx, cy = tx - ux * size, ty - uy * size
        wing = [
            (cx - uy * size * 0.52, cy + ux * size * 0.52),
            (tx, ty),
            (cx + uy * size * 0.52, cy - ux * size * 0.52),
        ]
        for color, thickness in ((_NAVY, pen * 2), (ink, pen)):
            draw.line([(x, y), (tx, ty)], color, width=thickness)
            draw.line(wing, color, width=thickness, joint="curve")
            for p in (wing[0], wing[1], wing[2], (x, y)):
                _dot(draw, p, thickness / 2, color)
    elif g["kind"] == "circle":
        x, y = point(g["x"], g["y"])
        r = g["r"] * u
        for color, thickness in ((_NAVY, pen * 2), (ink, pen)):
            rad = r + thickness / 2
            draw.arc(
                (x - rad, y - rad, x + rad, y + rad),
                -100,
                -100 + 360 * progress,
                color,
                width=thickness,
            )
    else:
        # Uniform distance along the polyline, not equal time per segment.
        points = [point(*p) for p in g["points"]]
        lengths = [math.dist(a, b) for a, b in itertools.pairwise(points)]
        left = sum(lengths) * progress
        path = [points[0]]
        for start, end, length in zip(points, points[1:], lengths):
            if left >= length:
                path.append(end)
                left -= length
            else:
                path.append(
                    tuple(a + (b - a) * left / length for a, b in zip(start, end))
                )
                break
        draw.line(path, _NAVY, width=2 * pen, joint="curve")
        draw.line(path, ink, width=pen, joint="curve")
        for p in path[:-1]:
            _dot(draw, p, u * 0.012, _NAVY)
            _dot(draw, p, u * 0.007, _WHITE)
        _dot(draw, path[-1], u * 0.018, _NAVY)
        _dot(draw, path[-1], u * 0.013, ink)


@lru_cache(maxsize=6)
def _layer(raw, width, height, progress, folder):
    g = json.loads(raw)
    x, y, x2, y2 = bounds(g, width, height)
    if g["kind"].endswith("3d"):
        return x, y, _scene(g, x2 - x, y2 - y, progress)
    scale = 2 if min(width, height) <= 1080 else 1
    w, h = (x2 - x) * scale, (y2 - y) * scale
    u = min(width, height) * scale
    image = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(image)
    ink = g.get("color", "#FFDC76")

    def point(a, b):
        return ((a * width - x) * scale, (b * height - y) * scale)

    if g["kind"] in ("card", "bars"):
        _panel(draw, g, w, h, u, ink, progress, folder)
    else:
        _path(draw, g, point, u, ink, progress)
    if scale > 1:
        image = image.resize((x2 - x, y2 - y), Image.Resampling.LANCZOS)
    return x, y, np.asarray(image)


def paint(frame, graphics, t):
    """Draw validated graphics onto uint8 BGR in place. Do nothing outside cues."""
    height, width = frame.shape[:2]
    for g in graphics:
        if not g["start"] <= t < g["end"]:
            continue
        duration = g["end"] - g["start"]
        elapsed = t - g["start"]
        draw_time = {
            "route": 1.2,
            "circle": 0.46,
            "bars": 0.62,
            "card": 0.24,
            "arrow": 0.32,
        }.get(g["kind"])
        phase = (
            elapsed / duration
            if draw_time is None
            else min(1, (elapsed + 1 / 60) / min(draw_time, duration * 0.65))
        )
        progress = phase * phase * (3 - 2 * phase)
        fade = min(0.12, duration * 0.22)
        opacity = min(1, (elapsed + 1 / 30) / fade, (duration - elapsed) / fade)
        folder = os.environ.get("REELS_FONT_DIR") or "/usr/share/fonts/opentype/noto"
        x, y, rgba = _layer(
            json.dumps(g, sort_keys=True), width, height, progress, folder
        )
        h, w = rgba.shape[:2]
        local = frame[y : y + h, x : x + w]
        alpha = rgba[..., 3:].astype("f") * (opacity / 255)
        local[:] = (
            np.rint(local + (rgba[..., 2::-1].astype("f") - local) * alpha)
            .clip(0, 255)
            .astype(np.uint8)
        )


def _solid(x, y, z, a, b, c, ink):
    """Six world-space faces of an axis-aligned cuboid."""
    points = [
        (x + i * a, y + j * b, z + k * c)
        for i, j, k in itertools.product((-1, 1), repeat=3)
    ]
    for face in (
        (0, 1, 3, 2),
        (4, 6, 7, 5),
        (0, 4, 5, 1),
        (2, 3, 7, 6),
        (0, 2, 6, 4),
        (1, 5, 7, 3),
    ):
        yield [points[i] for i in face], ink


def _ring(x, y, z, r, sides=12):
    return [
        (
            x + r * math.cos(i * math.tau / sides),
            y,
            z + r * math.sin(i * math.tau / sides),
        )
        for i in range(sides)
    ]


def _pin(x, y, z, radius, ink):
    """Tapered stake and faceted beacon built from coaxial rings."""
    previous = [(x, y, z)] * 12
    for level, scale, paint in [
        (1.9, 0.94, ink),
        (2.22, 1, ink),
        (2.5, 0.95, ink),
        (2.8, 0.73, ink),
        (2.95, 0.46, _WHITE),
    ]:
        ring = _ring(x, y + radius * level, z, radius * scale)
        for i in range(12):
            face = [previous[i - 1], ring[i - 1], ring[i]]
            if previous[i] != previous[i - 1]:
                face.append(previous[i])
            yield face, paint
        previous = ring
    yield previous, _NAVY


def _track(points, progress, ink):
    # A schematic raised route on a gridded plinth. No geographic inference.
    yield from _solid(0, -0.225, 0, 0.85, 0.08, 0.85, "#255B76")
    for n in range(-2, 3):
        k = n * 0.31
        yield (
            [
                (k - 0.006, -0.142, -0.8),
                (k + 0.006, -0.142, -0.8),
                (k + 0.006, -0.142, 0.8),
                (k - 0.006, -0.142, 0.8),
            ],
            "#467F93",
        )
        yield (
            [
                (-0.8, -0.141, k - 0.006),
                (-0.8, -0.141, k + 0.006),
                (0.8, -0.141, k + 0.006),
                (0.8, -0.141, k - 0.006),
            ],
            "#467F93",
        )
    route = [((x - 0.5) * 1.44, (z - 0.5) * 1.44) for x, z in points]
    lengths = [math.dist(a, b) for a, b in itertools.pairwise(route)]
    left = min(1, progress / 0.86) * sum(lengths)
    x, z = route[0]
    for (px, pz), (qx, qz), distance in zip(route, route[1:], lengths):
        if distance <= 1e-8:
            continue
        delta = min(1, left / distance)
        x, z = px + (qx - px) * delta, pz + (qz - pz) * delta
        a, b = 0.034 * (qz - pz) / distance, -0.034 * (qx - px) / distance
        yield (
            [
                (px + a, -0.11, pz + b),
                (x + a, -0.11, z + b),
                (x - a, -0.11, z - b),
                (px - a, -0.11, pz - b),
            ],
            ink,
        )
        yield _ring(px, -0.10, pz, 0.058), _WHITE
        left -= distance
        if left <= 0:
            break
    yield _ring(x, -0.09, z, 0.09), _NAVY
    yield _ring(x, -0.08, z, 0.056), _WHITE
    yield from _pin(x, -0.07, z, 0.17, ink)


def _mesh(g, progress):
    ink = g.get("color", "#FFDC76")
    if g["kind"] == "route3d":
        yield from _track(g["points"], progress, ink)
    elif g["kind"] == "pin3d":
        yield _ring(0, -0.88, 0, 0.69, 24), _NAVY
        yield _ring(0, -0.87, 0, 0.51, 24), "#4B738E"
        yield _ring(0, -0.86, 0, 0.32, 24), _WHITE
        yield from _pin(0, -0.85, 0, 0.575, ink)
    elif g.get("shape", "cube") == "cube":
        yield from _solid(0, 0, 0, 0.71, 0.71, 0.71, ink)
    else:
        ring = _ring(0, 0, 0, 1.2, 4)
        for i in range(4):
            for y in (-1.22, 1.22):
                yield [ring[i - 1], ring[i], (0, y, 0)], ink


def _raster(image, zbuf, triangle, rgb):
    """Z-test perspective triangles, interpolating inverse depth in screen space."""
    (x0, y0, u0), (x1, y1, u1), (x2, y2, u2) = triangle
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(det) < 1e-8:
        return
    left, top = max(0, math.floor(min(x0, x1, x2))), max(0, math.floor(min(y0, y1, y2)))
    right, bottom = (
        min(image.shape[1], math.ceil(max(x0, x1, x2))),
        min(image.shape[0], math.ceil(max(y0, y1, y2))),
    )
    xs = (np.arange(left, right, dtype="f") + 0.5) - x2
    ys = (np.arange(top, bottom, dtype="f")[:, None] + 0.5) - y2
    a = ((y1 - y2) * xs + (x2 - x1) * ys) / det
    b = ((y2 - y0) * xs + (x0 - x2) * ys) / det
    c = 1 - a - b
    depth = a * u0 + b * u1 + c * u2
    patch = zbuf[top:bottom, left:right]
    visible = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6) & (depth > patch)
    patch[visible] = depth[visible]
    image[top:bottom, left:right][visible] = (*rgb, 255)


def _scene(g, width, height, progress):
    """Perspective camera orbits and dollies about the world origin."""

    def control(key):
        a, b = g.get("camera", {}).get(key, _CAMERA[key][2])
        return a + (b - a) * progress

    yaw, pitch = math.radians(control("yaw")), math.radians(control("pitch"))
    distance = control("distance")
    sy, cy, sp, cp = math.sin(yaw), math.cos(yaw), math.sin(pitch), math.cos(pitch)
    # Rows are camera-right, down and forward in world coordinates.
    view = np.array([[cy, 0, -sy], [sy * sp, -cp, cy * sp], [-sy * cp, -sp, -cy * cp]])
    scale = 2 if max(width, height) <= 640 else 1
    w, h = width * scale, height * scale
    image = np.zeros((h, w, 4), np.uint8)
    zbuf = np.zeros((h, w), np.float32)
    for face, ink in _mesh(g, progress):
        vertices = np.asarray(face)
        normal = np.cross(vertices[1] - vertices[0], vertices[2] - vertices[0])
        magnitude = np.linalg.norm(normal)
        if magnitude < 1e-9:
            continue
        normal /= magnitude
        # Two-sided facets lit from upper left, no dependence on face order.
        camera = -distance * view[2] - vertices[0]
        if np.dot(camera, normal) < 0:
            normal *= -1
        diffuse = max(0, normal @ [-0.50, 0.82, 0.28])
        shade = 0.58 + 0.49 * diffuse
        rgb = np.clip(np.array(ImageColor.getrgb(ink)) * shade, 0, 255).astype(np.uint8)
        pos = vertices @ view.T
        pos[:, 2] = 1 / (distance + pos[:, 2])
        pos[:, :2] = pos[:, :2] * (1.32 * min(w, h)) * pos[:, 2:] + [w / 2, h / 2]
        for j in range(2, len(pos)):
            _raster(image, zbuf, pos[[0, j - 1, j]], rgb)
    if scale == 1:
        return image
    return np.asarray(
        Image.fromarray(image).resize((width, height), Image.Resampling.LANCZOS)
    )
