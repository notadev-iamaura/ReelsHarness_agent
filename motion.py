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
from PIL import Image, ImageDraw, ImageFont

_FIELDS = {
    "arrow": {"x", "y", "x2", "y2"},
    "circle": {"x", "y", "r"},
    "card": {"x", "y", "text"},
    "bars": {"x", "y", "labels", "values"},
    "route": {"points"},
}
_COMMON = {"kind", "start", "end", "color"}
_NAVY = "#122235"
_WHITE = "#FFFEF9"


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
        elif k == "route":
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
    if k in ("card", "bars", "circle"):
        x, y = g["x"] * width, g["y"] * height
        if k == "circle":
            a = b = side * (g["r"] + 0.012)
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
        }[g["kind"]]
        phase = min(1, (elapsed + 1 / 60) / min(draw_time, duration * 0.65))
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
