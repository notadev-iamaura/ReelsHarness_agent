"""Decoded pixel checks for cue-only edits, including single-shot projects."""

import cv2 as cv
import numpy as np
from reel import FPS, check, frames, overlay, styled

# x264 CRF 17 may change predictions outside the caption, even in later
# frames. Measure coherent local errors and whole-frame drift separately.
PAD = 5
MAX_BLOCK = 25
MAX_MEAN = 5.0


def _masks(project, clip, targets, width):
    for cue in clip["cues"]:
        if cue["id"] in targets:
            style = project["style"]
            changing = styled(cue, style)

            def area(when, q=cue, st=style):
                graphic = overlay(q, st, width, when)
                if graphic is not None:
                    x, y, _, alpha = graphic
                    h, w = alpha.shape[:2]
                    return np.s_[y : y + h, x : x + w], alpha[:, :, 0] > 0

            yield cue, area, None if changing else area(None)


def _compare(pair, masks, visible, width, when, index):
    images = []
    for video in pair:
        ok, frame = video.retrieve()
        check(ok and frame.shape[:2] == (width * 16 // 9, width), "invalid frame size")
        images.append(frame)
    delta = cv.absdiff(*images)
    allowed = np.zeros(delta.shape[:2], dtype=np.uint8)
    for cue, area, fixed in masks:
        if cue["start"] <= when < cue["end"]:
            mask = fixed or area(when)
            if mask is None:
                continue
            box, alpha = mask
            allowed[box][alpha] = 1
            if np.count_nonzero(delta[box][alpha] > 4) >= 6:
                visible.add(cue["id"])
    # Dilation includes chroma bleed and sub-block ringing around glyphs.
    if allowed.any():
        delta[cv.dilate(allowed, None, iterations=PAD) != 0] = 0
    peak = int(cv.blur(delta, (8, 8)).max())
    mean = max(cv.mean(delta)[:3])
    check(
        peak <= MAX_BLOCK and mean <= MAX_MEAN,
        f"change outside cue scope at frame {index} (block={peak}, mean={mean:.2f})",
    )
    return peak, mean


def verify_cues(a, b, edits, left, right, width, before, after):
    """Unchanged clips use exact frame hashes. Shot effects retain shot scope."""
    targets = {}
    for op in edits:
        if op["cue"] is not None:
            targets.setdefault(op["clip"], set()).add(op["cue"])
    for op in edits:
        if op["cue"] is None and op["field"] not in ("gain", "mute"):
            targets.pop(op["clip"], None)
    if not targets:
        return {}
    pair = [cv.VideoCapture(str(file)) for file in (left, right)]
    results = {}
    offset = 0
    try:
        for old, new in zip(a["clips"], b["clips"], strict=True):
            key = old["id"]
            ids = targets.get(key)
            if ids:
                masks = list(_masks(a, old, ids, width)) + list(
                    _masks(b, new, ids, width)
                )
                visible = set()
                protected = peak = mean = 0
            for i in range(frames(old)):
                check(all(v.grab() for v in pair), "missing video frame")
                if not ids:
                    continue
                t = i / FPS
                if not any(q["start"] <= t < q["end"] for q, _, _ in masks):
                    protected += 1
                frame = offset + i
                if before[frame] != after[frame]:
                    local, drift = _compare(pair, masks, visible, width, t, frame)
                    peak, mean = max(peak, local), max(mean, drift)
            offset += frames(old)
            if ids:
                check(visible == ids, f"no visible cue change: {sorted(ids - visible)}")
                results[key] = dict(
                    cues=sorted(ids),
                    protectedFrames=protected,
                    maskedFrames=frames(old) - protected,
                    maxBlockDelta=peak,
                    maxMeanDelta=round(mean, 3),
                )
    finally:
        for video in pair:
            video.release()
    return results
