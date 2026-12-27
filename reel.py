"""Portable, shot-cached vertical video renderer. See README.md for the project format."""

import argparse
import json
import shutil
import hashlib
import math
import os
import re
import subprocess as sp
import tempfile
import time
from pathlib import Path
import provenance
import design
import typography
import motion
import cv2 as cv
import numpy as np
from PIL import Image, ImageFont, ImageDraw, ImageFilter

cv.setNumThreads(2)
FPS = 30
HZ = 24000
FONT = Path(os.environ.get("REELS_FONT_DIR") or "/usr/share/fonts/opentype/noto")


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def sha(path):
    with open(path, "rb") as f:
        h = hashlib.sha256()
        for buf in iter(lambda: f.read(1048576), b""):
            h.update(buf)
    return h.hexdigest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def ff(*args, **kw):
    return sp.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            *map(str, args),
        ],
        check=True,
        **kw,
    )


def probe(path):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ]
        )
    )


def srcinfo(path):
    data = probe(path)
    v = next(x for x in data["streams"] if x["codec_type"] == "video")
    w, h = v["width"], v["height"]
    if any(int(d.get("rotation", 0)) % 180 for d in v.get("side_data_list", [])):
        w, h = h, w
    return dict(
        width=w,
        height=h,
        duration=float(v.get("duration") or data["format"]["duration"]),
        audio=any(x["codec_type"] == "audio" for x in data["streams"]),
        sha256=sha(path),
    )


def frames(c):
    return round((c["end"] - c["start"]) * FPS)


def caption_check(q):
    text = q["text"]
    check(
        not re.search(r"[\ufffd\x00-\x08\x0b-\x1f]", text), "broken caption " + q["id"]
    )
    # Keep deliberate laughter, tears and approved colloquialisms.
    import unicodedata

    chars = unicodedata.normalize("NFC", text)
    parts = re.findall(r"[ㄱ-ㅣᄀ-ᇿ]+", chars)
    check(
        all(set(t) <= set("ㅋㅎㅠㅜ") for t in parts)
        or q.get("intentional_text") == text,
        "review isolated Hangul jamo in " + q["id"],
    )


def check_motion(p):
    family = p["style"].get("profile") == "family"
    moves = 0
    for c in p["clips"]:
        a, b = c["camera"]
        if "camera_path" in c:
            keys = c["camera_path"]
            check(
                not family and not {"reaction", "settle"}.intersection(c),
                "camera path requires a dedicated travel or general shot",
            )
            check(
                isinstance(keys, list) and 2 <= len(keys) <= 24,
                "camera path needs 2–24 keyframes",
            )
            previous = -1
            for step in keys:
                check(
                    isinstance(step, list)
                    and len(step) == 4
                    and all(type(t) in (float, int) and math.isfinite(t) for t in step),
                    "expected [seconds,center_x,center_y,crop_width]",
                )
                check(
                    0 <= step[0] <= frames(c) / FPS
                    and step[0] - previous >= 1 / FPS - 1e-7,
                    "camera path time outside clip or unordered",
                )
                previous = step[0]
            check(
                keys[0][1:] == a and keys[-1][1:] == b, "camera path endpoints disagree"
            )
        z = c.get("reaction")
        if family:
            check(
                a == b,
                "family profile uses a static base shot, use reaction for one return zoom",
            )
        if "heart" in c:
            check(
                diary(p["style"]) and c is p["clips"][-1],
                "heart belongs on the last diary shot",
            )
            check_heart(c)
        if "settle" in c:
            move = c["settle"]
            check(
                diary(p["style"]) and c is p["clips"][-1] and z is None,
                "settle is for a final diary shot only",
            )
            check(
                isinstance(move, dict) and set(move) == {"target", "times"},
                "settle needs a target and times",
            )
            target, times = move["target"], move["times"]
            check(
                isinstance(target, list)
                and len(target) == 3
                and isinstance(times, list)
                and len(times) == 2
                and all(
                    type(x) in (float, int) and math.isfinite(x) for x in target + times
                ),
                "bad settle coordinates",
            )
            start, arrive = times
            check(
                0 <= start
                and arrive - start >= 1.2 - 1e-6
                and arrive + 0.5 <= frames(c) / FPS + 1e-6
                and 16 <= target[2] < a[2],
                "settle needs a slow approach and at least half a second to hold",
            )
            moves += 1
        if z is None:
            continue
        moves += 1
        check(
            isinstance(z, dict) and set(z) == {"target", "times"} and a == b,
            "reaction needs a static base, target and times",
        )
        target = z["target"]
        check(
            isinstance(target, list)
            and len(target) == 3
            and all(type(x) in (int, float) and math.isfinite(x) for x in target),
            "invalid reaction target",
        )
        check(16 <= target[2] < a[2], "reaction must move closer")
        t = z["times"]
        check(
            len(t) == 4
            and all(type(x) in (int, float) and math.isfinite(x) for x in t),
            "invalid reaction times",
        )
        start, arrive, leave, end = t
        check(
            0 <= start < arrive <= leave < end <= frames(c) / FPS + 1e-6,
            "reaction outside shot",
        )
        check(
            min(arrive - start, end - leave) >= 1.2 - 1e-6,
            "allow at least 1.2 s per direction",
        )
    if family:
        check(moves <= 1, "only one reaction zoom per family edit")


def camera_at(c, i):
    a, b = c["camera"]
    if "camera_path" in c:
        t = i / FPS
        keys = c["camera_path"]
        if t <= keys[0][0]:
            return tuple(a)
        for left, right in zip(keys, keys[1:]):
            if t <= right[0]:
                f = ease((t - left[0]) / (right[0] - left[0]))
                x, y = (left[j] + (right[j] - left[j]) * f for j in (1, 2))
                return x, y, left[3] * (right[3] / left[3]) ** f
        return tuple(b)
    z = c.get("reaction")
    if "settle" in c:
        start, arrive = c["settle"]["times"]
        f = ease((i / FPS - start) / (arrive - start))
        b = c["settle"]["target"]
    elif z is None:
        f = ease(i / max(1, frames(c) - 1))
    else:
        start, arrive, leave, end = z["times"]
        t = i / FPS
        if i == frames(c) - 1 or t <= start or t >= end:
            return tuple(a)
        f = (
            ease((t - start) / (arrive - start))
            if t < leave
            else ease((end - t) / (end - leave))
        )
        b = z["target"]
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def validate(p, root):
    check(p["schema"] == 1 and len(p["clips"]) > 0, "empty project or invalid version")
    files = {}
    seen = set()
    sty = p["style"]
    check_motion(p)
    if "design" in sty:
        check(
            isinstance(sty["design"], str) and sty["design"] in design.PRESETS,
            "unknown design preset",
        )
    if diary(sty):
        check(
            type(sty.get("diary_size", sty["size"])) is int
            and 34 <= sty.get("diary_size", sty["size"]) <= 115,
            "bad diary size",
        )
        check(
            sty.get("tone", "original") in ("original", "night"),
            "diary tone must be original or night",
        )
        if p.get("room_fade") is not None:
            fade = p["room_fade"]
            check(
                type(fade) in (int, float)
                and 0 <= fade < sum(frames(c) for c in p["clips"]) / FPS,
                "room fade must start inside the output",
            )
    check(
        34 <= sty["size"] <= 115 and 0.5 <= sty["baseline"] <= 0.79,
        "unsafe subtitle placement",
    )
    for name, s in p["sources"].items():
        path = (root / s["file"]).resolve()
        check(
            path.is_relative_to(root) and path.is_file(), "missing source " + s["file"]
        )
        info = srcinfo(path)
        check(info["sha256"] == s["sha256"], "different source " + s["file"])
        files[name] = dict(info, path=path)
    for c in p["clips"]:
        key = c["id"]
        d = c["end"] - c["start"]
        file = files[c["source"]]
        check(
            key not in seen and re.fullmatch("[a-zA-Z0-9_-]+", key),
            "invalid or duplicate id",
        )
        seen.add(key)
        check(
            0 <= c["start"] < c["end"] <= file["duration"] + 0.001
            and frames(c) > 0
            and -60 <= c["gain"] <= 30,
            "invalid time or gain " + key,
        )
        check(
            0 <= c.get("anchor", 0.46) <= 1 and len(c["camera"]) == 2,
            "camera needs start and end positions",
        )
        for x, y, w in (
            c["camera"]
            + [k[1:] for k in c.get("camera_path", [])]
            + ([c[k]["target"] for k in ("reaction", "settle") if c.get(k)])
        ):
            check(
                0 <= x <= file["width"]
                and 0 <= y <= file["height"]
                and 16 <= w <= file["width"] * 3,
                "bad camera " + key,
            )
        for x, y, w, h in c.get("blur", []):
            check(
                0 <= x < x + w <= file["width"] and 0 <= y < y + h <= file["height"],
                "bad blur region",
            )
        if "graphics" in c:
            motion.validate(c["graphics"], d)
            for graphic in c["graphics"]:
                motion.bounds(graphic, 1080, 1920)
                i = math.ceil(graphic["start"] * FPS)
                check(
                    i < frames(c) and i / FPS < graphic["end"], "graphic has no frame"
                )
        tracks = {}
        for q in sorted(c["cues"], key=lambda q: q["start"]):
            caption_check(q)
            if diary(sty):
                check(
                    all(
                        type(q.get(k, False)) is bool
                        for k in ("immediate", "fade_out", "show_label")
                    ),
                    "invalid label switch",
                )
                check(34 <= q.get("size", sty["size"]) <= 115, "bad caption size")
            style = q["style"]
            if p.get("dialogue_policy", {}).get("labels") == "all":
                if style == "line" or (
                    style in ("lyric", "focus") and q.get("speaker")
                ):
                    check(
                        q.get("speaker") and q.get("show_label", True),
                        "speaker label required " + q["id"],
                    )
            track = "top" if style in ("title", "aside") else "bottom"
            check(
                q["id"] not in seen
                and style
                in ["line", "focus", "title", "note", "end", "lyric", "aside"],
                "bad cue id/style",
            )
            check(
                tracks.get(track, 0) <= q["start"] < q["end"] <= d + 0.001,
                "cue overlap or overrun " + q["id"],
            )
            check(
                q["text"].strip() and len(q["text"].splitlines()) <= 2,
                "empty or too many lines",
            )
            check(
                not q.get("speaker") or q["speaker"] in sty["labels"], "unknown speaker"
            )
            if styled(q, sty):
                typography.validate(*design.resolve(q, sty))
                # Time is sampled at frame starts. A span cannot fall between
                # the last visible frame and a fractional out point.
                last = min(frames(c), math.ceil(q["end"] * FPS)) - 1
                check(
                    last / FPS + 1e-9
                    >= q["start"]
                    + max([0] + [s.get("at", 0) for s in q.get("spans", [])]),
                    "no visible frame for span or cue " + q["id"],
                )
            tracks[track] = q["end"]
            seen.add(q["id"])
    from continuity import validate_project

    validate_project(p, files)
    return files


def stamp(t):
    ms = round(t * 1000)
    s, ms = divmod(ms, 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(p, dest):
    t = 0
    out = []
    for c in p["clips"]:
        for q in sorted(c["cues"], key=lambda q: q["start"]):
            if q["style"] not in ["line", "focus", "lyric"]:
                continue
            a = t / FPS + q["start"]
            b = t / FPS + min(q["end"], frames(c) / FPS)
            out.append(f"{len(out) + 1}\n{stamp(a)} --> {stamp(b)}\n{q['text']}\n\n")
        t += frames(c)
    dest.write_text("".join(out), encoding="utf-8")


def ease(v):
    t = min(1, max(0, v))
    return t * t * (3 - 2 * t)


def diary(sty):
    return sty.get("profile") == "family" and sty.get("variant") == "diary"


def diary_overlay(q, sty, width):
    """Typeset one breath group per cue in new family projects.

    Use two title lines (context, then headline), immediate on the first
    frame and fade_out for a soft exit. Use the active profile for recurring
    speaker labels. A time-of-night mark and a
    monochrome night tone are opt-in. Keep the last reaction uncaptioned.
    Use settle for a slow final push with a hold instead of a return zoom.
    """
    im = Image.new("RGBA", (1080, 1920))
    title = q["style"] == "title"
    note = q["style"] in ("aside", "note")
    lines = q["text"].splitlines()
    check(
        1 <= len(lines) <= 2 and all(line.strip() for line in lines),
        "supply one or two nonempty lines",
    )
    center = 511
    base = 0.176 if title or q["style"] == "aside" else sty["baseline"]
    y = round(q.get("position", base) * 1920)
    step = 99 if title else 85
    if not title and len(lines) == 2 and q["style"] != "aside":
        y -= step
    ivory = sty.get("text", "#FFFCF4")

    def typeset(text, size, cy, color, sans=False, slant=False):
        filename = (
            "NotoSansCJK-Bold.ttc"
            if sans
            else (
                "NotoSerifCJK-Regular.ttc"
                if q["style"] == "lyric"
                else "NotoSerifCJK-Bold.ttc"
            )
        )

        def font(n):
            return ImageFont.truetype(str(FONT / filename), n, index=1)

        face = font(size)
        while face.getlength(text) > 805 and size > 44:
            size -= 1
            face = font(size)
        check(face.getlength(text) <= 805, "split long caption " + q["id"])
        row = Image.new("RGBA", (1080, 176))
        left, a, r, b = face.getbbox(text)
        ImageDraw.Draw(row).text(
            (center - (left + r) / 2, 88 - (a + b) / 2), text, font=face, fill=color
        )
        if slant:
            row = row.transform(
                row.size,
                Image.Transform.AFFINE,
                (1, 0.095, -8.36, 0, 1, 0),
                Image.Resampling.BICUBIC,
            )
        check(
            176 <= cy - (b - a) / 2 and cy + (b - a) / 2 <= 1500,
            "caption outside diary safe area " + q["id"],
        )
        im.alpha_composite(row, (0, cy - 88))

    speaker = q.get("speaker")
    if speaker and q.get("show_label", True):
        typeset(speaker, 39, y - 78, sty["labels"][speaker], True)
    for i, line in enumerate(lines):
        small = title and len(lines) == 2 and i == 0
        body = sty.get("diary_size", sty["size"])
        pt = (57 if small else 86) if title else (46 if note else body)
        color = q.get("color", ivory)
        if small and "color" not in q:
            color = sty["accent"]
        typeset(line, q.get("size", pt), y + i * step, color, title or note, title)
    if title and sty.get("night_mark"):
        # Small crescent above the headline. It never covers a line of text.
        check(y >= 304, "leave room for the night mark")
        mark = Image.new("RGBA", (184, 112))
        brush = ImageDraw.Draw(mark)
        brush.ellipse((42, 12, 126, 96), fill=sty["accent"])
        brush.ellipse((67, -10, 140, 68), fill=(0, 0, 0, 0))
        brush.polygon(
            [
                (147, 45),
                (151, 58),
                (162, 62),
                (151, 66),
                (147, 79),
                (143, 66),
                (132, 62),
                (143, 58),
            ],
            fill=ivory,
        )
        im.alpha_composite(
            mark.resize((92, 56), Image.Resampling.LANCZOS), (center - 46, y - 120)
        )
    left, a, r, b = im.getbbox()
    check(
        left >= 70 and r <= 930 and a >= 155 and b <= 1500, "unsafe overlay " + q["id"]
    )
    foreground = im.crop((left - 28, a - 25, r + 28, b + 32))
    mask = foreground.getchannel("A")
    sh = Image.new("RGBA", foreground.size, (16, 12, 10, 0))
    sh.putalpha(
        mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(4))
    )
    out = Image.new("RGBA", foreground.size)
    out.alpha_composite(sh, (0, 3))
    out.alpha_composite(foreground)
    if width != 1080:
        out = out.resize(
            tuple(round(v * width / 1080) for v in out.size), Image.Resampling.LANCZOS
        )
    rgba = np.asarray(out)
    return (
        round((left - 28) * width / 1080),
        round((a - 25) * width / 1080),
        rgba[:, :, 2::-1].astype("f"),
        rgba[:, :, 3:].astype("f") / 255,
    )


def check_heart(c):
    spec = c["heart"]
    check(
        isinstance(spec, dict) and set(spec) == {"at", "center"},
        "heart needs shot time and normalized center",
    )
    xy = spec["center"]
    check(
        isinstance(xy, list)
        and len(xy) == 2
        and all(
            type(v) in (float, int) and math.isfinite(v) for v in [*xy, spec["at"]]
        ),
        "bad heart placement",
    )
    x, y = xy
    check(
        0.12 <= x <= 0.79
        and 0.16 <= y <= 0.71
        and 0 <= spec["at"] <= frames(c) / FPS - 0.5,
        "unsafe heart",
    )
    check(
        all(q["end"] <= spec["at"] for q in c["cues"]),
        "leave the last gesture free of text",
    )


def draw_heart(frame, spec, t):
    """An optional hand-drawn accent beside, never on, the final gesture."""
    age = t - spec["at"]
    if age <= 0:
        return
    h, w = frame.shape[:2]
    x, y = spec["center"]
    side = round(0.0926 * w)
    left, top = round(x * w) - side // 2, round(y * h) - side // 2
    patch = frame[top : top + side, left : left + side]
    points = np.array(
        [
            (50, 83),
            (36, 70),
            (19, 52),
            (14, 41),
            (15, 31),
            (20, 24),
            (27, 21),
            (34, 22),
            (40, 26),
            (45, 35),
            (49, 25),
            (56, 17),
            (64, 14),
            (73, 15),
            (79, 21),
            (82, 30),
            (80, 40),
            (73, 52),
            (62, 68),
            (53, 81),
            (49, 85),
        ],
        dtype="f",
    )
    trace = points[: min(len(points), 2 + int(age * 65))]
    mask = np.zeros((200, 200), np.uint8)
    cv.polylines(mask, [(trace * 2).astype(np.int32)], False, 255, 9, cv.LINE_AA)
    alpha = cv.resize(mask, (side, side), interpolation=cv.INTER_AREA)
    shade = cv.GaussianBlur(alpha, (0, 0), max(1, side * 0.037))
    patch[:] = patch * (1 - shade[..., None] / 480.0)
    patch[:] = patch + (np.array([170, 232, 255]) - patch) * (alpha[..., None] / 255.0)


def night_palette():
    """Optional gentle toning for monochrome footage. LUT is BGR."""
    x = np.arange(256)
    knots = [0, 38, 76, 110, 143, 190, 255]
    return np.stack(
        [
            np.interp(x, knots, values)
            for values in (
                [21, 36, 70, 125, 175, 208, 244],
                [16, 32, 69, 126, 178, 214, 251],
                [15, 30, 69, 130, 183, 221, 255],
            )
        ],
        axis=1,
    ).astype("uint8")[None, :, :]


def styled(q, sty):
    return "design" in sty or any(k in q for k in ("spans", "font", "emotion"))


def overlay(q, sty, width, t=None):
    if styled(q, sty):
        cue, palette = design.resolve(q, sty)
        return typography.render(
            cue,
            palette,
            width,
            math.nextafter(cue["end"], -math.inf) if t is None else t,
        )
    if diary(sty):
        return diary_overlay(q, sty, width)
    height = width * 16 // 9
    im = Image.new("RGBA", (1080, 1920))
    txt = q["text"]
    soft = sty.get("profile") == "family" or q["style"] == "lyric"
    mode = q["style"]
    person = q.get("speaker")
    title = mode == "title"
    focus = mode == "focus"
    note = mode in ("note", "aside")
    y = (
        int(q["position"] * 1920)
        if "position" in q
        else (218 if title or mode == "aside" else int(sty["baseline"] * 1920))
    )
    fill_before = q.get("color")
    lines = txt.split("\n")
    if not title and len(lines) > 1:
        y -= 84
    ink = "#100f19"
    fill = fill_before or (sty["accent"] if mode == "end" else sty["text"])

    if soft and title and not fill_before:
        fill = "#FFFFFF"

    def font(size, sans=True):
        return ImageFont.truetype(
            str(
                FONT
                / (
                    "NotoSansCJK-Bold.ttc"
                    if sans
                    else (
                        "NotoSerifCJK-Regular.ttc"
                        if mode == "lyric"
                        else "NotoSerifCJK-Bold.ttc"
                    )
                )
            ),
            size,
            index=1,
        )

    if person:
        f = font(46)
        w = f.getlength(person) + 54
        d = ImageDraw.Draw(im)
        check(w < 840, "speaker label too long")
        d.rounded_rectangle(
            [540 - w / 2, y - 158, 540 + w / 2, y - 80],
            radius=40,
            fill=sty["labels"][person],
            outline=ink,
            width=2 if soft else 5,
        )
        d.text((540, y - 122), person, font=f, fill=ink, anchor="mm")
    for i, line in enumerate(lines):
        sz = 78 + i * 8 if title else 107 if focus else 57 if note else sty["size"]
        sz = q.get("size", sz)
        sans = title or note or mode == "end"
        f = font(sz, sans)
        while f.getlength(line) > 884 and sz > 40:
            sz -= 1
            f = font(sz, sans)
        check(f.getlength(line) <= 884, "split long caption " + q["id"])
        layer = Image.new("RGBA", (1080, 184))
        left, a, r, b = f.getbbox(line)
        ImageDraw.Draw(layer).text(
            (540 - (left + r) / 2, 90 - (a + b) / 2),
            line,
            font=f,
            fill=fill,
            stroke_width=0 if soft else 5,
            stroke_fill=ink,
        )
        if sans:
            layer = layer.transform(
                layer.size,
                Image.Transform.AFFINE,
                (1, 0.155, -14, 0, 1, 0),
                Image.Resampling.BICUBIC,
            )
        sh = Image.new("RGBA", layer.size)
        alpha = layer.getchannel("A")
        if soft:
            alpha = alpha.filter(ImageFilter.MaxFilter(11))
            sh.putalpha(alpha.filter(ImageFilter.GaussianBlur(6)))
            im.alpha_composite(sh, (0, y - 90 + i * 113 + 3))
        sh.putalpha(alpha.filter(ImageFilter.GaussianBlur(7)))
        top = y - 90 + i * 113
        im.alpha_composite(sh, (1, top + 7))
        im.alpha_composite(layer, (0, top))
    if focus:
        draw = ImageDraw.Draw(im)
        for x, yy, r in [
            (126, y - 36, 22),
            (940, y + 9, 24),
            (897, y - 71, 12),
            (188, y + 54, 12),
        ]:
            draw.polygon(
                [
                    (
                        x
                        + r * math.cos(t * math.pi / 4) * (0.74 if not t % 2 else 0.25),
                        yy + r * math.sin(t * math.pi / 4) * (1 if not t % 2 else 0.25),
                    )
                    for t in range(8)
                ],
                sty["accent"],
            )
    if width != 1080:
        im = im.resize((width, height), Image.Resampling.LANCZOS)
    x, y, r, b = im.getbbox()
    rgba = np.array(im.crop((x, y, r, b)))
    return x, y, rgba[:, :, 2::-1].astype("f"), rgba[:, :, 3:].astype("f") / 255


def paint(frame, cue, graphic, t):
    x, y, col, alpha = graphic
    h, w = alpha.shape[:2]
    op = ease((t - cue["start"] + 0.055) / 0.115)
    if cue["style"] == "title" and cue.get("immediate"):
        op = 1
    if cue.get("fade_out"):
        op *= ease((cue["end"] - t) / 0.16)
    local = frame[y : y + h, x : x + w]
    local[:] = (local + (col - local) * alpha * op).astype(np.uint8)


def shot(c, src, width, sty, file, clean):
    height = width * 16 // 9
    tone = diary(sty) and sty.get("tone") == "night"
    lut = night_palette() if tone else None
    masks = (
        []
        if clean
        else [
            (*design.resolve(q, sty), None)
            if styled(q, sty)
            else (q, None, overlay(q, sty, width))
            for q in c["cues"]
        ]
    )
    stats = {}
    video = cv.VideoCapture(str(src["path"]))
    video.set(cv.CAP_PROP_POS_MSEC, c["start"] * 1000)
    ok, g = video.read()
    check(ok, "failed to read " + c["id"])
    check(
        (g.shape[1], g.shape[0]) == (src["width"], src["height"]),
        "unexpected orientation",
    )
    # Sequential decoding, selecting the nearest presentation time, also for VFR.
    first = video.get(cv.CAP_PROP_POS_MSEC) / 1000
    fps = video.get(cv.CAP_PROP_FPS) or FPS

    def read_next(prev):
        ok, v = video.read()
        if not ok:
            return math.inf, None
        pt = video.get(cv.CAP_PROP_POS_MSEC) / 1000
        return (pt if pt > prev else prev + 1 / fps), v

    nxt, v = read_next(first)
    proc = sp.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-an",
            "-vf",
            "scale=out_color_matrix=bt709,format=yuv420p",
            "-colorspace",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_primaries",
            "bt709",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "veryfast",
            "-bf",
            "0",
            "-crf",
            "17",
            "-video_track_timescale",
            "90000",
            str(file),
        ],
        stdin=sp.PIPE,
    )
    rows = np.arange(height, dtype="f")
    try:
        for i in range(frames(c)):
            t = i / FPS
            target = c["start"] + t
            while (first + nxt) / 2 <= target:
                first, g = nxt, v
                nxt, v = read_next(first)
            raw = g
            if c.get("blur"):
                raw = g.copy()
                for x, y, w, h in c["blur"]:
                    patch = g[y : y + h, x : x + w]
                    raw[y : y + h, x : x + w] = cv.resize(
                        cv.resize(patch, (7, 7), interpolation=cv.INTER_AREA),
                        (w, h),
                        interpolation=cv.INTER_NEAREST,
                    )
            cx, cy, w = camera_at(c, i)
            scale = w / width
            mx = cx - w / 2
            my = cy - height * c.get("anchor", 0.46) * scale
            frame = cv.warpAffine(
                raw,
                np.array([[scale, 0, mx], [0, scale, my]]),
                (width, height),
                flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP,
                borderMode=cv.BORDER_REPLICATE,
            )
            # Fill exposed canvas with a defocused view of this frame.
            if (
                mx <= 0
                or my <= 0
                or mx + w >= raw.shape[1] - 1
                or my + height * scale >= raw.shape[0] - 1
            ):
                sample = cv.resize(raw, (46, 80), interpolation=cv.INTER_LINEAR)
                bg = cv.GaussianBlur(sample, (0, 0), 5)
                bg = cv.convertScaleAbs(bg, alpha=0.56)
            if mx < 0 or mx + w > raw.shape[1]:
                for left, r in [
                    (0, max(0, min(width, int(-mx / scale)))),
                    (max(0, min(width, int((raw.shape[1] - mx) / scale))), width),
                ]:
                    if r > left:
                        frame[:, left:r] = cv.resize(bg, (r - left, height))
            for border, sign in [(-my / scale, 1), ((raw.shape[0] - my) / scale, -1)]:
                if (sign == 1 and border <= 0) or (sign == -1 and border >= height):
                    continue
                lo, hi = (
                    (0, min(height, int(border + height * 0.036)))
                    if sign == 1
                    else (max(0, int(border - height * 0.036)), height)
                )
                if hi <= lo:
                    continue
                fade = np.clip((rows[lo:hi] - border) * sign / (height * 0.036), 0, 1)[
                    :, None, None
                ]
                strip = frame[lo:hi]
                soft = cv.resize(bg[:35] if sign == 1 else bg[-35:], (width, hi - lo))
                strip[:] = strip * fade + soft * (1 - fade)
            if tone:
                frame = cv.LUT(frame, lut)
            if not clean and c.get("graphics"):
                motion.paint(frame, c["graphics"], t)
            for q, palette, graph in masks:
                if not q["start"] <= t < q["end"]:
                    continue
                if palette is not None:
                    graph = typography.render(q, palette, width, t)
                    if graph is None:
                        continue
                    measure = design.protect(frame, graph)
                    entry = stats.setdefault(
                        q["id"],
                        dict(
                            frames=0,
                            adjusted=0,
                            low_contrast=0,
                            sampled=0,
                            min_before=None,
                            min_after=None,
                            font=q.get("font"),
                            fallback=q.get("font") == "hand"
                            and not (FONT / "FamilyHand.ttf").is_file(),
                        ),
                    )
                    entry["frames"] += 1
                    if measure["samples"]:
                        entry["sampled"] += 1
                        for side in ("before", "after"):
                            k = "min_" + side
                            ratio = float(measure["contrast_" + side])
                            if entry[k] is None or ratio < entry[k]:
                                entry[k] = round(ratio, 3)
                                if side == "after":
                                    entry["worst_at"] = round(t, 4)
                        entry["adjusted"] += int(measure["adjusted"])
                        entry["low_contrast"] += int(measure["review"])
                paint(frame, q, graph, t)
            if not clean and "heart" in c:
                draw_heart(frame, c["heart"], t)
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        video.release()
        check(proc.wait() == 0, "encode error")
    return stats


def cached_audio(path):
    """A missing or damaged payload, including a partial write, is a miss."""
    try:
        stamp = path.with_suffix(path.suffix + ".sha256")
        if stamp.stat().st_size == 64 and path.is_file():
            expected = stamp.read_text("ascii")
            if expected == sha(path):
                return expected
    except (OSError, UnicodeError):
        pass
    return None


def publish_audio(tmp, path):
    checksum = sha(tmp)
    stamp = tmp.with_suffix(tmp.suffix + ".sha256")
    stamp.write_text(checksum, encoding="ascii")
    tmp.replace(path)
    stamp.replace(path.with_suffix(path.suffix + ".sha256"))
    return checksum


def pcm(src, tool, cache, work):
    decode = [
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-af",
        f"aresample={HZ}:async=1:first_pts=0,asetpts=N/SR/TB",
        "-f",
        "f32le",
    ]
    key = digest([src["sha256"], tool, decode])
    path = cache / (key + ".f32")
    if not cached_audio(path):
        tmp = work / "temp.f32"
        ff("-i", src["path"], *decode, tmp)
        publish_audio(tmp, path)
    return path


def audio_filters(p):
    fx = p.get("voice_filter", True)
    af = (
        "highpass=f=115,afftdn=nr=8:nf=-45:tn=1:gs=5,acompressor=threshold=0.11:ratio=2.5:attack=7:release=140:makeup=1.6,loudnorm=I=-17:TP=-1.6:LRA=9,"
        if fx
        else ""
    ) + "aresample=48000"
    # Opt in only for noisy dialogue. Keep the original audio mode unchanged.
    if diary(p["style"]) and fx and p.get("quiet_room"):
        af = (
            "highpass=f=130,afftdn=nr=12:nf=-43:tn=1:gs=6,"
            "agate=threshold=0.009:ratio=1.5:range=0.5:attack=8:release=210,"
            "acompressor=threshold=0.065:ratio=2.4:attack=5:release=145:makeup=1.4,"
            "loudnorm=I=-17:TP=-1.8:LRA=10,aresample=48000"
        )
    if diary(p["style"]) and p.get("room_fade") is not None:
        start = p["room_fade"]
        end = sum(frames(c) for c in p["clips"]) / FPS
        af += f",afade=t=out:st={start}:d={end - start}:curve=qsin"
    return af


def audio(p, files, cache, work, report):
    started = time.perf_counter()
    env = report["environment"]
    tool = env["tools"]["ffmpeg"]
    af = audio_filters(p)
    per = HZ // FPS
    # Express the edit in samples. Caption, crop and output width changes
    # do not alter PCM or AAC. Clip order and every audible setting do.
    timeline = [
        [
            files[c["source"]]["sha256"],
            round(c["start"] * HZ),
            frames(c) * per,
            c["gain"],
            bool(c.get("mute")),
            files[c["source"]]["audio"],
        ]
        for c in p["clips"]
    ]
    key = digest(
        [
            report["engine"],
            tool,
            env["packages"]["numpy"],
            env["arch"],
            HZ,
            FPS,
            af,
            timeline,
        ]
    )
    mixed = cache / (key + ".m4a")
    checksum = cached_audio(mixed)
    stats = dict(hash=key, reused=bool(checksum))
    if not checksum:
        checksum = mix_audio(p, files, cache, work, tool, per, af, mixed)
    stats.update(sha256=checksum, seconds=round(time.perf_counter() - started, 6))
    report["audio"] = stats
    return mixed


def mix_audio(p, files, cache, work, tool, per, af, mixed):
    parts = []
    decoded = {}
    for c in p["clips"]:
        src = files[c["source"]]
        n = frames(c) * per
        if not src["audio"] or c.get("mute"):
            x = np.zeros(n, "f")
        else:
            if src["sha256"] not in decoded:
                decoded[src["sha256"]] = pcm(src, tool, cache, work)
            path = decoded[src["sha256"]]
            with open(path, "rb") as f:
                f.seek(round(c["start"] * HZ) * 4)
                x = np.fromfile(f, dtype="<f4", count=n)
            if len(x) < n:
                x = np.pad(x, (0, n - len(x)))
            x *= 10 ** (c["gain"] / 20)
            m = min(n // 2, 360)
            x[:m] *= np.linspace(0, 1, m)
            x[-m:] *= np.linspace(1, 0, m)
        parts.append(x)
    # Preserve the historical signed-16-bit mix before AAC encoding. The
    # cached file includes priming information and is copied at final mux.
    tmp = work / "voice.m4a"
    ff(
        "-f",
        "f32le",
        "-ar",
        HZ,
        "-ac",
        1,
        "-i",
        "pipe:0",
        "-af",
        af + ",aformat=sample_fmts=s16",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        tmp,
        input=np.concatenate(parts).tobytes(),
    )
    return publish_audio(tmp, mixed)


def render(p, root, out, width, clean):
    start = time.perf_counter()
    files = validate(p, root)
    cache = root / ".cache"
    cache.mkdir(exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    check(out.suffix.lower() == ".mp4" and not out.exists(), "choose a new .mp4 output")
    report = {
        "engine": sha(Path(__file__)),
        "environment": provenance.environment(FONT),
        "visual_modules": {
            m.__name__: sha(Path(m.__file__)) for m in (design, typography, motion)
        },
        "sourceSizes": {
            name: src["path"].stat().st_size for name, src in files.items()
        },
        "project": digest(p),
        "width": width,
        "clean": clean,
        "shots": [],
    }
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        work = Path(temp)
        ls = []
        clock = 0
        for c in p["clips"]:
            src = files[c["source"]]
            layers = {
                k: c[k]
                for k in (
                    "start",
                    "end",
                    "camera",
                    "camera_path",
                    "anchor",
                    "blur",
                    "reaction",
                    "settle",
                )
                if k in c
            }
            if diary(p["style"]):
                layers["tone"] = p["style"].get("tone", "original")
            if not clean and "heart" in c:
                layers["heart"] = c["heart"]
            if not clean and c.get("graphics"):
                layers["graphics"] = c["graphics"]
            if not clean and c["cues"]:
                layers.update(cues=c["cues"], style=p["style"])
            key = digest(
                [
                    report["engine"],
                    report["visual_modules"],
                    report["environment"]["fingerprint"],
                    src["sha256"],
                    width,
                    clean,
                    layers,
                ]
            )
            file = cache / (key + ".mp4")
            meta = file.with_suffix(".design.json")
            needs_stats = not clean and any(styled(q, p["style"]) for q in c["cues"])
            reuse = file.exists()
            stats = {}
            if reuse and needs_stats:
                try:
                    saved = json.loads(meta.read_text())
                    reuse = saved["sha256"] == sha(file) and saved["key"] == key
                    stats = saved["design"]
                except (OSError, ValueError, TypeError, KeyError):
                    reuse = False
            if not reuse:
                tmp = work / "shot.mp4"
                stats = shot(c, src, width, p["style"], tmp, clean)
                check(
                    int(probe(tmp)["streams"][0]["nb_frames"]) == frames(c), "bad clip"
                )
                tmp.replace(file)
                if needs_stats:
                    draft = work / "meta.json"
                    draft.write_text(
                        json.dumps(dict(key=key, sha256=sha(file), design=stats))
                    )
                    draft.replace(meta)
            print("reuse" if reuse else "built", c["id"], clock / FPS, flush=True)
            report["shots"].append(
                dict(id=c["id"], at=clock / FPS, hash=key, reused=reuse)
            )
            if needs_stats:
                report["shots"][-1]["design"] = stats
            clock += frames(c)
            ls.append("file '../" + file.name + "'")
        (work / "files.txt").write_text("\n".join(ls) + "\n")
        speech = audio(p, files, cache, work, report)
        tempvideo = work / "out.mp4"
        ff(
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            work / "files.txt",
            "-i",
            speech,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            tempvideo,
        )
        info = probe(tempvideo)
        v, a = info["streams"]
        dt = abs(float(v["duration"]) - float(a["duration"]))
        check(
            int(v["nb_frames"]) == clock
            and v["width"] == width
            and v["height"] == width * 16 // 9
            and dt < 0.07,
            "final QC failed",
        )
        ff("-v", "error", "-xerror", "-i", tempvideo, "-f", "null", "-")
        report.update(
            frames=clock,
            duration=clock / FPS,
            av_delta=dt,
            sha256=sha(tempvideo),
            seconds=round(time.perf_counter() - start, 2),
        )
        shutil.move(tempvideo, out)
        if not clean:
            write_srt(p, out.with_suffix(".srt"))
        out.with_suffix(".report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False)
        )
        print(report["seconds"], "seconds")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("project", type=Path)
    cli.add_argument("--edit", nargs=2, metavar=("CUE_ID", "TEXT"))
    cli.add_argument("--confirmed", action="store_true")
    cli.add_argument("-o", "--out", type=Path)
    cli.add_argument("--width", type=int, default=1080, choices=[360, 540, 720, 1080])
    cli.add_argument("--clean", action="store_true")
    args = cli.parse_args()
    root = args.project.resolve().parent
    p = json.loads(args.project.read_text(encoding="utf-8"))
    if args.edit:
        key, value = args.edit
        check(
            args.out
            and args.out.suffix == ".json"
            and args.out.resolve().parent == root
            and not args.out.exists(),
            "use a new JSON beside the project",
        )
        found = [q for c in p["clips"] for q in c["cues"] if q["id"] == key]
        check(len(found) == 1, "cue not found")
        q = found[0]
        check(not q.get("locked") or args.confirmed, "confirmed dialogue is locked")
        if args.confirmed:
            from continuity import confirm_edits

            confirm_edits(
                p, [dict(cue=key, field="text", before=q["text"], after=value)]
            )
        q["text"] = value
        validate(p, root)
        args.out.write_text(
            json.dumps(p, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    elif args.out:
        render(p, root, args.out, args.width, args.clean)
    else:
        validate(p, root)
        print(
            "OK",
            len(p["clips"]),
            "shots",
            sum(map(frames, p["clips"])) / FPS,
            "seconds",
        )


if __name__ == "__main__":
    main()
