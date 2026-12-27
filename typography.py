"""Timed, opt-in Korean typography. All layout coordinates are for 1080x1920.

Spans annotate literal text, never replace it. Their offsets are seconds from
cue start. Reserve the peak footprint once so no other text moves on reveal.
"""

import itertools
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = {
    "sans": "NotoSansCJK-Bold.ttc",
    "serif": "NotoSerifCJK-Bold.ttc",
    "light": "NotoSerifCJK-Regular.ttc",
    "hand": "FamilyHand.ttf",
}
MOTIONS = ("reveal", "fade", "pop")


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _ink(c):
    _check(isinstance(c, str) and re.fullmatch("#[0-9a-fA-F]{6}", c), "bad text color")
    return c


@lru_cache(maxsize=48)
def _face(folder, kind, pt):
    path = Path(folder) / FONTS[kind]
    if kind == "hand" and not path.is_file():
        return _face(folder, "sans", pt)
    return ImageFont.truetype(str(path), pt, index=0 if kind == "hand" else 1)


def _ranges(q):
    text = q["text"]
    spans = q.get("spans", [])
    _check(isinstance(spans, list) and len(spans) <= 32, "invalid spans")
    matches = []
    for s in spans:
        _check(
            isinstance(s, dict)
            and set(s) <= {"text", "occurrence", "at", "motion", "color", "scale"},
            "unknown span property",
        )
        word = s.get("text")
        _check(
            isinstance(word, str) and word.strip() and "\n" not in word,
            "span must be a nonempty part of one line",
        )
        hits = [i for i in range(len(text)) if text.startswith(word, i)]
        _check(len(hits) <= 1 or "occurrence" in s, "repeated span needs occurrence")
        k = s.get("occurrence", 1)
        _check(type(k) is int and 1 <= k <= len(hits), "span not found")
        at, scale = s.get("at", 0), s.get("scale", 1)
        _check(_number(at) and 0 <= at < q["end"] - q["start"], "span outside cue")
        _check(_number(scale) and 1 <= scale <= 1.3, "bad span scale")
        _check(s.get("motion", "reveal") in MOTIONS, "bad span motion")
        matches.append((hits[k - 1], hits[k - 1] + len(word), s))
    matches.sort(key=lambda r: r[0])
    _check(
        all(a[1] <= b[0] for a, b in itertools.pairwise(matches)), "overlapping spans"
    )
    return matches


def _parts(line, offset, matches, fg, accent):
    cursor = 0
    for start, end, s in matches:
        if not offset <= start < offset + len(line):
            continue
        a, b = start - offset, end - offset
        if cursor < a:
            yield line[cursor:a], fg, {}
        yield line[a:b], _ink(s.get("color", accent)), s
        cursor = b
    if cursor < len(line):
        yield line[cursor:], fg, {}


def _row(folder, kind, size, pieces):
    """Place all fragments on a common baseline. Fit before making any bitmap."""
    while True:
        face = _face(folder, kind, size)
        metrics = []
        x = 0
        for text, color, span in pieces:
            motion = span.get("motion", "reveal")
            scale = span.get("scale", 1.15 if motion == "pop" else 1)
            a, b, r, d = face.getbbox(text, anchor="ls")
            advance = face.getlength(text)
            # Spaces advance the pen even if they have no visible ink.
            if b != d:
                w, h = round((r - a) * scale), round((d - b) * scale)
                metrics.append(
                    (x + a, (b + d - h) / 2, w, h, text, color, span, a, b, r, d)
                )
            x += advance * scale
        _check(metrics, "caption has no visible text")
        left = min(m[0] for m in metrics)
        right = max(m[0] + m[2] for m in metrics)
        if right - left <= 805:
            break
        _check(size > 44, "split long caption")
        size = max(44, min(size - 1, int(size * 805 / (right - left))))
    top = min(m[1] for m in metrics)
    bottom = max(m[1] + m[3] for m in metrics)
    layers = []
    for x, y, w, h, text, color, span, a, b, r, d in metrics:
        image = Image.new("RGBA", (r - a, d - b))
        ImageDraw.Draw(image).text((-a, -b), text, fill=color, font=face, anchor="ls")
        if image.size != (w, h):
            image = image.resize((w, h), Image.Resampling.LANCZOS)
        layers.append(
            (round(511 + x - (left + right) / 2), round(y - top), image, span)
        )
    return layers, round(bottom - top)


@lru_cache(maxsize=12)
def _layout(key):
    folder, raw = key
    q, sty = json.loads(raw)
    title = q["style"] == "title"
    note = q["style"] in ("aside", "note")
    upper = title or q["style"] == "aside"
    kind = q.get("font", "sans" if upper or note else "serif")
    _check(isinstance(kind, str) and kind in FONTS, "invalid font")
    lines = q["text"].split("\n")
    _check(
        len(lines) <= 2
        and len(q["text"]) <= 512
        and all(i.strip() for i in lines)
        and q["text"].splitlines() == lines,
        "one or two nonempty lines required",
    )
    size = q.get(
        "size",
        86 if title else 46 if note else sty.get("diary_size", sty.get("size", 67)),
    )
    _check(type(size) is int and 34 <= size <= 115, "bad typography size")
    position = q.get("position", 0.176 if upper else sty["baseline"])
    _check(_number(position) and 0 < position < 1, "bad caption position")
    center = round(1920 * position)
    speaker = q.get("speaker")
    _check(not speaker or speaker in sty["labels"], "unknown speaker")
    accent = _ink(sty["accent"])
    ink = _ink(q.get("color", sty["text"]))
    highlight = _ink(sty["labels"][speaker]) if speaker else accent
    matches = _ranges(q)
    offset = 0
    rows = []
    for i, line in enumerate(lines):
        small = title and len(lines) == 2 and i == 0
        fg = accent if small and "color" not in q else ink
        pieces = list(_parts(line, offset, matches, fg, highlight))
        rows.append(_row(folder, kind, round(size * 0.66) if small else size, pieces))
        offset += len(line) + 1
    step = max(99 if title else 85, sum(h for _, h in rows) // 2 + 14)
    if not upper and len(rows) == 2:
        center -= step
    layers = []
    for i, (row, height) in enumerate(rows):
        for x, y, img, span in row:
            layers.append((x, center + i * step - height // 2 + y, img, span))
    if speaker and q.get("show_label", True):
        label, h = _row(folder, "sans", 39, [(speaker, highlight, {})])
        cy = center - max(78, (rows[0][1] + h) // 2 + 12)
        layers.extend((x, cy - h // 2 + y, img, s) for x, y, img, s in label)
    if title and sty.get("night_mark"):
        mark = Image.new("RGBA", (92, 56))
        draw = ImageDraw.Draw(mark)
        draw.ellipse((21, 6, 63, 48), fill=accent)
        draw.ellipse((33, -5, 70, 34), fill=(0, 0, 0, 0))
        draw.polygon(
            [
                (74, 23),
                (76, 28),
                (81, 29),
                (76, 31),
                (74, 36),
                (72, 31),
                (67, 29),
                (72, 28),
            ],
            fill=ink,
        )
        layers.append(
            (465, min(center - 120, min(x[1] for x in layers) - 68), mark, {})
        )
    x0, y0 = min(p[0] for p in layers), min(p[1] for p in layers)
    x1 = max(x + im.width for x, _, im, _ in layers)
    y1 = max(y + im.height for _, y, im, _ in layers)
    _check(x0 >= 70 and y0 >= 176 and x1 <= 930 and y1 <= 1500, "unsafe typography")
    return (x0 - 18, y0 - 18, x1 - x0 + 36, y1 - y0 + 36), layers


def _key(q, sty):
    folder = os.environ.get("REELS_FONT_DIR") or "/usr/share/fonts/opentype/noto"
    return folder, json.dumps((q, sty), ensure_ascii=False, sort_keys=True)


def validate(q, sty):
    """Check all timing, ranges and peak geometry before encoding."""
    _layout(_key(q, sty))


def _phase(span, seconds):
    dt = seconds - span.get("at", 0)
    if dt < -1e-9:
        return 0, 0
    motion = span.get("motion", "reveal")
    if motion == "fade":
        u = min(1, (dt + 1 / 30) / 0.133333333)
        return 1, round(255 * u * u * (3 - 2 * u))
    if motion == "pop":
        peak = span.get("scale", 1.15)
        u = min(1, dt * 6)
        scale = 1 + (peak - 1) * math.sin(math.pi * u) ** 2
        return round(scale / peak, 4), 255
    return 1, 255


@lru_cache(maxsize=6)
def _frame(key, width, phases):
    (x, y, w, h), layers = _layout(key)
    out = Image.new("RGBA", (w, h))
    for (left, top, image, _), (scale, opacity) in zip(layers, phases):
        if not opacity:
            continue
        if scale != 1:
            target = tuple(max(1, round(a * scale)) for a in image.size)
            left += (image.width - target[0]) // 2
            top += (image.height - target[1]) // 2
            image = image.resize(target, Image.Resampling.LANCZOS)
        if opacity < 255:
            image = image.copy()
            image.putalpha(
                image.getchannel("A").point(
                    lambda a, opacity=opacity: round(a * opacity / 255)
                )
            )
        out.alpha_composite(image, (left - x, top - y))
    if not out.getbbox():
        return None
    alpha = (
        out.getchannel("A")
        .filter(ImageFilter.MaxFilter(5))
        .filter(ImageFilter.GaussianBlur(4))
    )
    shadow = Image.new("RGBA", (w, h), (16, 12, 10, 0))
    shadow.putalpha(alpha.point(lambda a: round(a * 0.78)))
    merged = Image.new("RGBA", (w, h))
    merged.alpha_composite(shadow, (0, 3))
    merged.alpha_composite(out)
    ratio = width / 1080
    if width != 1080:
        merged = merged.resize(
            (round(w * ratio), round(h * ratio)), Image.Resampling.LANCZOS
        )
    rgba = np.asarray(merged)
    bgr, mask = rgba[:, :, 2::-1].astype("f"), rgba[:, :, 3:].astype("f") / 255
    bgr.flags.writeable = mask.flags.writeable = False
    return round(x * ratio), round(y * ratio), bgr, mask


def render(q, sty, width, t):
    """Return a cached, read-only BGR and alpha overlay for clip-local time t."""
    if not q["start"] <= t < q["end"]:
        return None
    key = _key(q, sty)
    _, layers = _layout(key)
    phases = tuple(_phase(span, t - q["start"]) for _, _, _, span in layers)
    return _frame(key, width, phases)
