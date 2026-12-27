"""Agent interface. Read a checkpoint, plan a bounded edit, fork, render, verify."""

import argparse
import contextlib
import copy
import json
import math
import re
import sys
from pathlib import Path
import reel
from reel import check, digest, sha, frames, validate, FPS
from verify import media
from scope import verify_cues
from continuity import confirm_edits

ENGINE = sha(Path(reel.__file__))
VIS = {
    "camera_path",
    "camera",
    "blur",
    "anchor",
    "reaction",
    "settle",
    "heart",
    "graphics",
}
SOUND = {"gain", "mute"}
CUE = {
    "start",
    "end",
    "text",
    "style",
    "speaker",
    "size",
    "position",
    "color",
    "show_label",
    "immediate",
    "fade_out",
    "font",
    "emotion",
    "spans",
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def projectid(p):
    return digest({k: v for k, v in p.items() if k != "_checkpoint"})


def load(path, raw=False):
    p = read(path)
    m = p.get("_checkpoint")
    if m is None:
        check(raw, "snapshot required")
    else:
        check(m["id"] == projectid(p), "checkpoint content changed")
        check(m["engine"] == ENGINE, "restore matching renderer version")
    return p


def timeline(p):
    cursor = 0
    out = []
    for c in p["clips"]:
        n = frames(c)
        a = cursor / FPS
        out.append(
            dict(
                clip=c["id"],
                at=[a, (cursor + n) / FPS],
                source=c["source"],
                source_time=[c["start"], c["end"]],
                camera=c["camera"],
                reaction=c.get("reaction"),
                settle=c.get("settle"),
                heart=c.get("heart"),
                gain=c["gain"],
                mute=c.get("mute", False),
                blur=c.get("blur", []),
                anchor=c.get("anchor", 0.46),
                cues=[
                    dict(q, at=[round(a + q["start"], 4), round(a + q["end"], 4)])
                    for q in c["cues"]
                ],
            )
        )
        cursor += n
    return out


def save(path, out, p, base, ops):
    check(
        out.suffix == ".json" and path.parent == out.parent,
        "keep checkpoint JSON beside the source project",
    )
    meta = dict(id=projectid(p), parent=base, engine=ENGINE, edits=ops)
    p["_checkpoint"] = meta
    with out.open("x", encoding="utf8") as f:
        json.dump(p, f, ensure_ascii=False, indent=2, allow_nan=False)
    return meta


def lookup(items, key):
    found = [i for i in items if i["id"] == key]
    check(len(found) == 1, "unknown or ambiguous id " + str(key))
    return found[0]


def sane(field, v):
    def num(x):
        return type(x) in [int, float] and math.isfinite(x)

    if field in ["start", "end", "anchor", "gain"]:
        check(num(v), "number required")
    if field in ["text", "style", "speaker"]:
        check(isinstance(v, str), "string required")
    if field in ("mute", "show_label", "immediate", "fade_out"):
        check(type(v) is bool, "boolean required")
    if field == "size":
        check(type(v) is int and 34 <= v <= 115, "size 34..115")
    if field == "position":
        check(num(v) and 0.12 <= v <= 0.79, "position .12..79%")
    if field == "color":
        check(re.fullmatch("#[0-9a-fA-F]{6}", v), "bad color")
    if field == "camera":
        check(
            isinstance(v, list)
            and len(v) == 2
            and all(len(pt) == 3 and all(num(x) for x in pt) for pt in v),
            "camera requires two triples",
        )
    if field == "blur":
        check(
            isinstance(v, list)
            and all(len(box) == 4 and all(type(x) is int for x in box) for box in v),
            "blur needs integer rectangles",
        )


def plan(p, patch, root, confirmed=False):
    check(
        set(patch) == {"base", "changes"} and patch["base"] == projectid(p),
        "stale or unknown base",
    )
    q = copy.deepcopy(p)
    del q["_checkpoint"]
    seen = set()
    diff = []
    for op in patch["changes"]:
        check(set(op) in ({"clip", "set"}, {"clip", "cue", "set"}), "invalid operation")
        c = lookup(q["clips"], op["clip"])
        cue = "cue" in op
        obj = lookup(c["cues"], op["cue"]) if cue else c
        for k, v in op["set"].items():
            check(k in (CUE if cue else VIS | SOUND), "unsupported field " + k)
            target = (c["id"], op.get("cue"), k)
            check(target not in seen, "duplicate target")
            seen.add(target)
            sane(k, v)
            if obj.get(k) == v:
                continue
            if cue and obj.get("locked") and k in ("text", "speaker"):
                check(confirmed, "confirmed dialogue is locked")
            diff.append(
                dict(
                    clip=c["id"], cue=op.get("cue"), field=k, before=obj.get(k), after=v
                )
            )
            obj[k] = v
    check(diff, "empty change")
    if confirmed:
        confirm_edits(q, diff)
    validate(q, root)
    for c in q["clips"]:
        if any(o["clip"] == c["id"] for o in diff):
            for item in c["cues"]:
                reel.overlay(item, q["style"], 360)
    return q, diff


def summary(diff):
    return dict(
        video=sorted({x["clip"] for x in diff if x["field"] not in SOUND}),
        remix=any(x["field"] in SOUND for x in diff),
        changes=diff,
    )


def audit(a, b, left, right):
    check(b["_checkpoint"]["parent"] == projectid(a), "not a child of this checkpoint")
    q = copy.deepcopy(a)
    d = b["_checkpoint"]["edits"]
    for op in d:
        obj = lookup(q["clips"], op["clip"])
        if op["cue"] is not None:
            obj = lookup(obj["cues"], op["cue"])
        check(obj.get(op["field"]) == op["before"], "incorrect before value")
        obj[op["field"]] = op["after"]
    confirm_edits(q, d)
    check(projectid(q) == projectid(b), "unreported project edits")
    reports = []
    for proj, f in [(a, left), (b, right)]:
        r = read(f.with_suffix(".report.json"))
        check(
            r["engine"] == ENGINE
            and r["project"] == digest(proj)
            and r["sha256"] == sha(f)
            and not r["clean"],
            "render and checkpoint mismatch",
        )
        reports.append(r)
    check(reports[0]["width"] == reports[1]["width"], "different resolution")
    scope = summary(d)
    allowed = set(scope["video"])
    x, y = media(left, "v"), media(right, "v")
    check(len(x) == len(y) == sum(frames(c) for c in a["clips"]), "different duration")
    first = 0
    changed = {}
    protected = 0
    for c in a["clips"]:
        stop = first + frames(c)
        n = sum(a1 != b1 for a1, b1 in zip(x[first:stop], y[first:stop]))
        if c["id"] not in allowed:
            check(n == 0, "unrequested visual change " + c["id"])
            protected += stop - first
        if n:
            changed[c["id"]] = n
        first = stop
    check(not allowed.difference(changed), "no visible change for requested clip")
    cue_checks = verify_cues(a, b, d, left, right, reports[0]["width"], x, y)
    protected += sum(item["protectedFrames"] for item in cue_checks.values())
    same_audio = media(left, "a") == media(right, "a")
    check(same_audio or scope["remix"], "unexpected audio change")
    return dict(
        frames=len(x),
        protectedFrames=protected,
        changedFramesByClip=changed,
        cueScope=cue_checks,
        decodedAudioIdentical=same_audio,
        remix=scope["remix"],
        videoScope=scope["video"],
        visibleChange=bool(changed),
    )


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument(
        "mode", choices=["snapshot", "inspect", "plan", "apply", "render", "verify"]
    )
    cli.add_argument("project", type=Path)
    cli.add_argument("--at", type=float)
    cli.add_argument("--patch", type=Path)
    cli.add_argument("--confirmed", action="store_true")
    cli.add_argument("--width", choices=[360, 540, 720, 1080], type=int, default=1080)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--child", type=Path)
    cli.add_argument("--before", type=Path)
    cli.add_argument("--after", type=Path)
    args = cli.parse_args()
    path = args.project.resolve()
    root = path.parent
    mode = args.mode
    p = load(path, mode == "snapshot")
    if mode in ["snapshot", "apply", "render"]:
        check(args.out, "missing --out")
    if mode == "snapshot":
        validate(p, root)
        return save(path, args.out.resolve(), p, None, [])
    if mode == "inspect":
        seq = timeline(p)
        if args.at is not None:
            seq = [s for s in seq if s["at"][0] <= args.at < s["at"][1]]
        return dict(
            base=projectid(p),
            parent=p["_checkpoint"]["parent"],
            style=p["style"],
            timeline=seq,
        )
    if mode in ["plan", "apply"]:
        check(args.patch, "missing --patch")
        q, diff = plan(p, read(args.patch), root, args.confirmed)
        result = summary(diff)
        if mode == "apply":
            result["checkpoint"] = save(
                path, args.out.resolve(), q, projectid(p), diff
            )["id"]
        return result
    if mode == "render":
        dest = args.out.resolve()
        check(
            not any(
                dest.with_suffix(ext).exists()
                for ext in [".mp4", ".srt", ".report.json"]
            ),
            "choose a fresh output name",
        )
        with contextlib.redirect_stdout(sys.stderr):
            reel.render(p, root, dest, args.width, False)
        return read(dest.with_suffix(".report.json"))
    check(
        args.child and args.before and args.after,
        "missing --child, --before or --after",
    )
    return audit(p, load(args.child), args.before, args.after)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        print(json.dumps(dict(error=str(e)), ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
