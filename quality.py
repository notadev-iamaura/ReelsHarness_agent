"""Check an actual render and attach a separate, attributable playback review."""

import argparse
import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

import agent
import motion
import reel
import story
from reel import check, digest, sha

LIMITS = dict(hook=20, story=20, dialogue=20, framing=15, sound=10, ending=15)
CHECKS = ("playback", "privacy", "dialogue", "masks", "sync", "legibility", "brief")
FAILURES = (
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    ZeroDivisionError,
    StopIteration,
    subprocess.SubprocessError,
)


def identity(base, video):
    return dict(schema=1, project=digest(agent.load(base)), sha256=sha(video))


DESIGN_CHECKS = (
    "graphic_clearance",
    "word_timing",
    "color_contrast",
    "visual_hierarchy",
)


def has_art(project):
    return "design" in project["style"] or any(
        c.get("graphics") or any(reel.styled(q, project["style"]) for q in c["cues"])
        for c in project["clips"]
    )


def inspect_design(project, report):
    """Suggest review positions. Bounding boxes are conservative, not detections."""
    warnings = []
    width = report["width"]
    height = width * 16 // 9
    for clip, shot in zip(project["clips"], report["shots"], strict=True):
        offset = shot["at"]

        def warn(kind, item, t):
            warnings.append(
                dict(kind=kind, clip=clip["id"], item=item, at=round(offset + t, 4))
            )

        graphics = clip.get("graphics", [])
        boxes = [motion.bounds(g, width, height) for g in graphics]

        def overlap(a, b, sa, ea, sb, eb):
            return (
                max(sa, sb) < min(ea, eb)
                and max(a[0], b[0]) < min(a[2], b[2])
                and max(a[1], b[1]) < min(a[3], b[3])
            )

        for i, g in enumerate(graphics):
            for j, h in enumerate(graphics[:i]):
                if overlap(
                    boxes[i], boxes[j], g["start"], g["end"], h["start"], h["end"]
                ):
                    warn("graphics_overlap", str(i), max(g["start"], h["start"]))
        captions = []
        for q in clip["cues"]:
            if reel.styled(q, project["style"]):
                row = shot.get("design", {}).get(q["id"])
                check(
                    row and row["frames"] > 0, "missing timed typography measurements"
                )
                if row["low_contrast"] or not row["sampled"]:
                    warn("check_contrast", q["id"], row.get("worst_at", q["start"]))
                if row["fallback"]:
                    warn("hand_font_fallback", q["id"], q["start"])
            graphic = reel.overlay(q, project["style"], width)
            if graphic is None:
                warn("empty_caption", q["id"], q["start"])
                continue
            x, y, _, alpha = graphic
            box = (x, y, x + alpha.shape[1], y + alpha.shape[0])
            for g, b in list(zip(graphics, boxes)) + captions:
                if overlap(box, b, q["start"], q["end"], g["start"], g["end"]):
                    warn("caption_overlap", q["id"], max(q["start"], g["start"]))
            captions.append((q, box))
    return warnings


def template(base, video):
    project = agent.load(base)
    plan = project.get("planning", {})
    card = plan.get("story")
    detail = {}
    extra = ()
    if has_art(project):
        extra = DESIGN_CHECKS
        detail["visual_review"] = inspect_design(
            project, agent.read(video.with_suffix(".report.json"))
        )
    if card:
        shots = {r["clip"]: r["at"] for r in agent.timeline(project)}
        windows = {b["id"]: shots[b["clip"]] for b in plan["beats"]}
        detail["watch"] = {
            k: dict(
                output_seconds=windows[card[k]["beat"]], observed=card[k]["observed"]
            )
            for k in story.MOMENTS
            if card[k]
        }
        detail["question"] = card["question"]
    return dict(
        **detail,
        **identity(base, video),
        editor="",
        reviewer="",
        decision=None,
        checks=dict.fromkeys(CHECKS + story.checks(card) + extra),
        scores=dict.fromkeys(LIMITS),
        evidence="",
    )


def technical(base, video, ids):
    p = agent.load(base)
    reel.validate(
        p, base.resolve().parent
    )  # Includes board constraints and source checksums.
    report = agent.read(video.with_suffix(".report.json"))
    check(
        report["engine"] == agent.ENGINE
        and report["clean"] is False
        and all(report[k] == ids[k] for k in ("project", "sha256")),
        "render report does not match this final video and checkpoint",
    )
    shots = [(s["id"], s["at"]) for s in report["shots"]]
    check(
        shots == [(c["clip"], c["at"][0]) for c in agent.timeline(p)],
        "shot order or timing changed",
    )
    n = sum(reel.frames(c) for c in p["clips"])
    v, a = reel.probe(video)["streams"]
    check(
        v["codec_type"] == "video"
        and a["codec_type"] == "audio"
        and v["width"] == report["width"]
        and v["height"] * 9 == v["width"] * 16
        and int(v["nb_frames"]) == report["frames"] == n
        and Fraction(v["avg_frame_rate"]) == reel.FPS
        and abs(float(v["duration"]) - n / reel.FPS) < 0.001
        and report["duration"] == n / reel.FPS,
        "video format or duration mismatch",
    )
    delta = abs(float(v["duration"]) - float(a["duration"]))
    check(
        delta < 0.07 and abs(delta - report["av_delta"]) < 0.001,
        "audio duration mismatch",
    )
    reel.ff("-v", "error", "-xerror", "-i", video, "-f", "null", "-")
    with tempfile.TemporaryDirectory() as tmp:
        expected = Path(tmp) / "expected.srt"
        reel.write_srt(p, expected)
        check(
            video.with_suffix(".srt").read_bytes() == expected.read_bytes(),
            "subtitle export mismatch",
        )
    return dict(
        passed=True,
        frames=n,
        width=v["width"],
        av_delta=delta,
        board=p.get("planning", {}).get("board"),
        report_sha256=digest(report),
        visual_review=inspect_design(p, report) if has_art(p) else [],
    )


def content(review, ids, independent=False, card=None, art=False):
    check(all(review[k] == v for k, v in ids.items()), "stale review")
    for field in ("editor", "reviewer", "evidence"):
        check(
            isinstance(review[field], str) and review[field].strip(), "missing " + field
        )
    distinct = review["reviewer"].strip() != review["editor"].strip()
    check(not independent or distinct, "independent reviewer required")
    check(review["decision"] in ("approve", "revise"), "missing decision")
    scores, checks = review["scores"], review["checks"]
    check(
        set(scores) == set(LIMITS)
        and all(
            type(scores[k]) is int and 0 <= scores[k] <= n for k, n in LIMITS.items()
        ),
        "invalid or missing scores",
    )
    required = CHECKS + story.checks(card) + (DESIGN_CHECKS if art else ())
    check(set(checks) == set(required), "missing or unknown checks")
    blockers = [name for name in required if checks[name] is not True]
    return dict(
        **{k: review[k] for k in ("editor", "reviewer", "evidence", "decision")},
        checks=checks,
        blockers=blockers,
        scores=scores,
        total=sum(scores.values()),
        passed=not blockers and review["decision"] == "approve",
        independent=distinct,
        review_sha256=digest(review),
    )


def evaluate(base, video, review, independent=False):
    result = dict(
        schema=1,
        project=None,
        sha256=None,
        passed=False,
        content=dict(passed=False, error="review not checked"),
    )
    try:
        ids = identity(base, video)
        result.update(ids)
        result["technical"] = technical(base, video, ids)
    except FAILURES as exc:
        result["technical"] = dict(passed=False, error=str(exc))
        return result
    try:
        project = agent.load(base)
        card = project.get("planning", {}).get("story")
        result["content"] = content(
            agent.read(review), ids, independent, card, has_art(project)
        )
        result["passed"] = result["content"]["passed"]
    except FAILURES as exc:
        result["content"] = dict(passed=False, error=str(exc))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="operation", required=True)
    for name in ("template", "check"):
        cmd = cmds.add_parser(name)
        cmd.add_argument("base", type=Path)
        cmd.add_argument("video", type=Path)
        cmd.add_argument("--out", type=Path, required=True)
        if name == "check":
            cmd.add_argument("--review", type=Path, required=True)
            cmd.add_argument("--independent", action="store_true")
    args = parser.parse_args()
    row = (
        template(args.base, args.video)
        if args.operation == "template"
        else evaluate(args.base, args.video, args.review, args.independent)
    )
    body = json.dumps(row, ensure_ascii=False, indent=2, allow_nan=False)
    with args.out.open("x", encoding="utf8") as f:
        f.write(body)
    print(body)
    return 1 if row.get("passed") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
