"""Compile reviewed source-time speech and visual annotations into an editable draft."""

import argparse
import copy
import json
import math
from pathlib import Path

from reel import FPS, check, diary, digest, frames, validate

MODES = {"auto", "static", "reaction", "settle"}
EMOTIONS = {"neutral", "surprise", "laughter", "tender"}
SUBJECTS = {"conversation", "gesture", "demonstration"}


def template(project):
    """Bind the annotations to this draft, even if its source appears in several cuts."""
    quotes = {
        b["cue"]: b
        for b in project.get("planning", {}).get("beats", [])
        if "quote" in b
    }
    notes = {}
    for c in project["clips"]:
        speech = {}
        for q in c["cues"]:
            if q["style"] in ("line", "lyric", "focus") and q["id"] in quotes:
                b = quotes[q["id"]]
                speech[q["id"]] = [b["start"], b["end"]]
        notes[c["id"]] = dict(
            source=c["source"],
            speech=speech,
            samples=[],
            emotion="neutral",
            subject="conversation",
            mode="auto",
        )
    return {"schema": 1, "project": digest(project), "clips": notes}


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def align(c, speech, info):
    cues = {q["id"]: q for q in c["cues"]}
    if speech:
        check(info["audio"] and not c.get("mute"), "speech needs audible source")
    for key, times in speech.items():
        q = cues.get(key)
        check(q and q["style"] in ("line", "lyric", "focus"), "not dialogue " + key)
        check(
            isinstance(times, list)
            and len(times) == 2
            and all(map(number, times))
            and c["start"] <= times[0] < times[1] <= c["end"],
            "review trims for speech " + key,
        )
        start, end = (round(t - c["start"], 8) for t in times)
        first = math.ceil(start * FPS - 1e-7)
        check(
            first < frames(c) and first / FPS < end,
            "speech shorter than a frame " + key,
        )
        q.update(start=start, end=end)


def compose(c, samples, info):
    """Contain all annotated positions at both endpoints and throughout interpolation."""
    w, h = info["width"], info["height"]
    left, top, right, bottom = w, h, 0, 0
    for sample in samples:
        check(
            set(sample) == {"at", "boxes"}
            and number(sample["at"])
            and c["start"] <= sample["at"] < c["end"]
            and sample["boxes"],
            "sample outside shot or missing boxes",
        )
        for kind, x, y, width, height in sample["boxes"]:
            check(
                kind in ("face", "hand", "gaze", "object")
                and all(map(number, (x, y, width, height)))
                and 0 <= x < x + width <= 1
                and 0 <= y < y + height <= 1,
                "expected normalized subject box",
            )
            left, top = min(left, w * x), min(top, h * y)
            right, bottom = max(right, w * (x + width)), max(bottom, h * (y + height))
    # Allow space for movement and leave headroom without losing original edges.
    tight = max(16, (right - left) * 1.2, (bottom - top) * 1.35 * 9 / 16)
    check(tight <= w * 3, "subject exceeds supported canvas")
    wide = min(w * 3, max(tight, tight * 1.28, min(w, h * 9 / 16) * 0.85))

    def camera(span):
        def center(a, b, size, extent):
            if extent >= size:
                return size / 2
            return min(size - extent / 2, max(extent / 2, (a + b) / 2))

        return [
            center(left, right, w, span),
            center(top, bottom, h, span * 16 / 9),
            span,
        ]

    c["anchor"] = 0.5
    c["camera"] = [camera(wide), camera(wide)]
    return camera(max(tight, wide * 0.80))


def motion(p, c, note, target):
    duration = frames(c) / FPS
    emotion, subject, mode = note["emotion"], note["subject"], note["mode"]
    auto = mode == "auto"
    final = c is p["clips"][-1] and diary(p["style"])
    if auto:
        if final and (emotion == "tender" or subject == "gesture"):
            mode = "settle"
        elif emotion in ("surprise", "laughter") and subject != "demonstration":
            mode = "reaction"
        else:
            return None
    if mode == "static":
        return None
    if target[2] >= c["camera"][0][2] * 0.97:
        check(auto, "insufficient room for zoom")
        return None
    pivot = (
        note.get("at", note["samples"][len(note["samples"]) // 2]["at"]) - c["start"]
    )
    travel = 1.2
    if mode == "settle":
        if not final or duration < travel + 0.5 or pivot < travel:
            check(auto, "settle needs diary ending and space for hold")
            return None
        arrival = min(pivot, duration - 0.5)
        return mode, dict(target=target, times=[max(0, arrival - 1.65), arrival])
    if not travel <= pivot <= duration - travel or duration < 2.8:
        check(auto, "reaction needs time for approach and return")
        return None
    arrival = max(travel, min(pivot - 0.2, duration - travel - 0.4))
    end = min(duration, arrival + 0.4 + travel)
    return mode, dict(
        target=target, times=[arrival - travel, arrival, arrival + 0.4, end]
    )


def direct(project, notes, root):
    check("_checkpoint" not in project, "edit a draft before snapshot")
    files = validate(project, root)
    check(
        notes["schema"] == 1 and notes["project"] == digest(project),
        "stale annotations",
    )
    p = copy.deepcopy(project)
    ids = {c["id"] for c in p["clips"]}
    check(set(notes["clips"]) <= ids, "unknown clip")
    choices = []
    existing = any("reaction" in c or "settle" in c for c in p["clips"])
    for c in p["clips"]:
        n = notes["clips"].get(c["id"])
        if n is None:
            continue
        check(
            n["source"] == c["source"]
            and n["emotion"] in EMOTIONS
            and n["subject"] in SUBJECTS
            and n["mode"] in MODES
            and set(n)
            <= {"source", "emotion", "subject", "mode", "speech", "samples", "at"},
            "invalid direction note " + c["id"],
        )
        info = files[c["source"]]
        align(c, n["speech"], info)
        if "at" in n:
            check(
                number(n["at"]) and c["start"] <= n["at"] < c["end"],
                "invalid event time",
            )
        if not n["samples"]:
            check(n["mode"] in ("auto", "static"), "need subject boxes for motion")
            continue
        check(
            not any(k in c for k in ("reaction", "settle", "heart"))
            and c["camera"][0] == c["camera"][1],
            "review existing motion or screen-relative effect before reframing",
        )
        target = compose(c, n["samples"], info)
        choice = motion(p, c, n, target)
        if choice:
            choices.append((n["mode"] != "auto", choice[0] == "settle", c, choice))
    check(sum(item[0] for item in choices) + int(existing) <= 1, "conflicting motions")
    if choices and not existing:
        _, _, c, (mode, move) = max(choices, key=lambda item: item[:2])
        c[mode] = move
    validate(p, root)
    return p


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("notes", type=Path, nargs="?")
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", type=Path)
    group.add_argument("--out", type=Path)
    a = cli.parse_args()
    root = a.project.resolve().parent
    project = json.loads(a.project.read_text(encoding="utf8"))
    check("_checkpoint" not in project, "use a draft")
    dest = a.out or a.template
    check(
        dest.resolve().parent == root and dest.suffix == ".json",
        "write new adjacent JSON",
    )
    if a.template:
        check(not a.notes, "omit notes when generating a template")
        validate(project, root)
        result = template(project)
    else:
        check(a.notes, "need reviewed annotations")
        result = direct(project, json.loads(a.notes.read_text(encoding="utf8")), root)
    with dest.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
