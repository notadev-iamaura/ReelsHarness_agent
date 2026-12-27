"""Resolve a caption's visual roles and protect its ink against the actual frame.

The footage remains dominant. Body text carries the message, and the accent
belongs to the heading or a chosen beat. The 60/30/10 rule guides hierarchy,
never a quota of recoloured pixels. No text, timing or attribution is inferred.
"""

from copy import deepcopy
import re

import cv2 as cv
import numpy as np

# body face, body size at 1080 wide, main colour, accent, annotation face
PRESETS = {
    "natural": ("serif", 67, "#FFFDF8", "#FFE889", "sans"),
    "comedy": ("sans", 74, "#FFFFFF", "#FFD460", "hand"),
    "emotional": ("light", 68, "#FFF7EA", "#FFC5A4", "hand"),
    "homecam": ("serif", 68, "#FFFDF9", "#FFE69A", "sans"),
    "experience": ("sans", 70, "#FFF9EF", "#FFDA87", "hand"),
    "travel": ("sans", 70, "#FAFCFF", "#A8EBFF", "sans"),
    "information": ("sans", 72, "#FFFFFF", "#FFE14E", "sans"),
}
# An explicitly chosen emotion changes the accent and face. Avoid handwriting
# on long or fast utterances, titles and instructions.
EMOTIONS = {
    "neutral": (None, None),
    "playful": ("hand", "#FFDB78"),
    "surprise": ("sans", "#FFB16B"),
    "warm": ("serif", "#FFD3B5"),
    "calm": ("light", "#CFE5FF"),
    "curious": ("sans", "#ABF1E6"),
    "urgent": ("sans", "#FF997D"),
}


def _hex(value):
    if not isinstance(value, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", value):
        raise ValueError("colour must be #RRGGBB")
    return value


def resolve(q, sty):
    """Return independent rendering copies. Explicit cue and span choices win."""
    cue, style = deepcopy(q), deepcopy(sty)
    name = style.get("design", "natural")
    mood = cue.get("emotion", "neutral")
    if not isinstance(name, str) or name not in PRESETS:
        raise ValueError("unknown design preset")
    if not isinstance(mood, str) or mood not in EMOTIONS:
        raise ValueError("unknown caption emotion")
    body, size, main, accent, annotation = PRESETS[name]
    face, tint = EMOTIONS[mood]
    if name == "natural":
        # Honour existing channel defaults for the neutral treatment.
        main = _hex(style.get("text", main))
        accent = _hex(style.get("accent", accent))
        size = style.get("diary_size", size)
    style.update(text=main, accent=tint or accent)
    labels = style.setdefault("labels", {})
    style.setdefault("baseline", 0.733)
    style.setdefault("size", size)
    if not isinstance(labels, dict):
        raise ValueError("speaker labels must be a dictionary")
    speaker = cue.get("speaker")
    if speaker and (not isinstance(speaker, str) or speaker not in labels):
        raise ValueError("unknown speaker")
    speaker_color = _hex(labels[speaker]) if speaker else None
    role = cue["style"]
    if role == "title":
        # Let the compositor style the context line and headline separately.
        cue.setdefault("font", "sans")
    else:
        note = role in ("note", "aside")
        font = face or (annotation if note else body)
        if role == "lyric" and not face:
            font = "light"
        if font == "hand":
            length = len("".join(cue["text"].split()))
            time = cue.get("end", 3) - cue.get("start", 0)
            if name == "information" or length > min(10, 8 * time):
                font = "sans"
        cue.setdefault("font", font)
        cue.setdefault("size", 46 if note else size + (8 if role == "focus" else 0))
        cue.setdefault(
            "color", style["accent"] if note or role in ("end", "focus") else main
        )
    if "color" in cue:
        _hex(cue["color"])
    if cue["font"] not in ("sans", "serif", "light", "hand"):
        raise ValueError("unknown caption font")
    if "size" in cue and (type(cue["size"]) is not int or not 34 <= cue["size"] <= 115):
        raise ValueError("invalid caption size")
    spans = cue.get("spans", [])
    if not isinstance(spans, list):
        raise ValueError("spans must be a list")
    for span in spans:
        if not isinstance(span, dict):
            raise ValueError("invalid span")
        _hex(span.setdefault("color", speaker_color or style["accent"]))
    return cue, style


# RGB conversion tables keep per-frame work local to the glyphs.
_srgb = np.arange(256, dtype="f") / 255
_LINEAR = np.where(_srgb <= 0.04045, _srgb / 12.92, ((_srgb + 0.055) / 1.055) ** 2.4)
_lin = np.arange(4097, dtype="f") / 4096
_ENCODE = np.rint(
    255 * np.where(_lin <= 0.0031308, 12.92 * _lin, 1.055 * _lin ** (1 / 2.4) - 0.055)
).astype(np.uint8)
TARGET = 4.5


def _luma(bgr):
    linear = _LINEAR[bgr]
    return linear[:, 0] * 0.0722 + linear[:, 1] * 0.7152 + linear[:, 2] * 0.2126


def _ratio(a, b):
    return (np.maximum(a, b) + 0.05) / (np.minimum(a, b) + 0.05)


def _p10(values):
    i = len(values) // 10
    return float(np.partition(values, i)[i])


def protect(frame, graphic):
    """Apply a feathered local matte in place before paint. Report JSON metrics.

    Measure the lower decile of full-strength ink/background contrast at opaque
    glyph cores, not a whole-frame average or a claim about encoded readability.
    Shadows, antialiased edges and intentional entry/exit fades aren't glyphs.
    """
    result = dict(
        target=TARGET,
        samples=0,
        adjusted=False,
        review=False,
        contrast_before=None,
        contrast_after=None,
        background_luma=None,
    )
    if graphic is None:
        return result
    x, y, col, alpha = graphic
    h, w = alpha.shape[:2]
    if (
        min(x, y) < 0
        or x + w > frame.shape[1]
        or y + h > frame.shape[0]
        or col.shape != (h, w, 3)
        or alpha.shape not in ((h, w), (h, w, 1))
    ):
        raise ValueError("invalid caption bounds")
    mask = alpha.reshape(h, w) >= 0.96
    if not mask.any():
        return result
    local = frame[y : y + h, x : x + w]
    ink = _luma(np.rint(np.clip(col[mask], 0, 255)).astype(np.uint8))
    background = _luma(local[mask])
    before = _ratio(ink, background)
    low = before < TARGET
    result.update(
        samples=len(ink),
        contrast_before=_p10(before),
        background_luma=float(background.mean()),
    )
    after = before
    if low.any():
        # Solve for the least black/white matte that reaches the target in
        # linear light. A slight margin absorbs 8-bit quantization. Choose
        # polarity per glyph pixel, including mixed light and dark captions.
        threshold = TARGET + 0.1
        light_ink = (ink + 0.05) ** 2 >= 0.0525
        darken = 1 - ((ink + 0.05) / threshold - 0.05) / np.maximum(background, 1e-6)
        lighten = ((ink + 0.05) * threshold - 0.05 - background) / np.maximum(
            1 - background, 1e-6
        )
        amount = np.where(low, np.where(light_ink, -darken, lighten), 0).clip(-1, 1)
        core = np.zeros((h, w), np.float32)
        core[mask] = amount
        radius = max(1, round(frame.shape[1] / 320))
        kernel = cv.getStructuringElement(
            cv.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1)
        )
        # Extend correction outside letter edges without creating a solid box.
        halo = cv.dilate(np.maximum(core, 0), kernel) + cv.erode(
            np.minimum(core, 0), kernel
        )
        matte = cv.GaussianBlur(halo, (2 * radius + 1, 2 * radius + 1), radius * 0.65)
        matte[mask] = amount
        affected = matte != 0
        a = matte[affected, None]
        rgb = _LINEAR[local[affected]] * (1 - np.abs(a)) + np.maximum(a, 0)
        local[affected] = _ENCODE[np.rint(4096 * rgb).astype(np.int32)]
        after = _ratio(ink, _luma(local[mask]))
        result["adjusted"] = True
    result["contrast_after"] = _p10(after)
    result["review"] = result["contrast_after"] < TARGET
    return result
