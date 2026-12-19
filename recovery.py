"""Resume a verified journal or retry one render. No shell, no automatic sign-off."""

import argparse
import contextlib
import errno
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import agent
import quality
import reel
import workflow as wf


EXTENSIONS = (".srt", ".report.json", ".mp4")
WIDTHS = (360, 540, 720, 1080)


def classify(exc):
    if isinstance(
        exc,
        (TimeoutError, subprocess.TimeoutExpired, InterruptedError, BlockingIOError),
    ) or (isinstance(exc, OSError) and exc.errno in {errno.EBUSY, errno.ETIMEDOUT}):
        return "temporary", "retry_same_settings"
    if isinstance(exc, FileExistsError):
        return "collision", "choose_fresh_name"
    if isinstance(exc, PermissionError):
        return "permissions", "check_private_folder_access"
    if isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT}:
        return "storage", "provide_space_before_retry"
    if isinstance(exc, subprocess.CalledProcessError):
        return "media", "check_source_decoder_and_cache"
    if isinstance(exc, FileNotFoundError):
        return "missing", "restore_required_file_or_tool"
    if isinstance(exc, ValueError):
        text = str(exc).lower()
        if "engine" in text or "renderer" in text:
            return "engine", "restore_matching_release"
        if any(x in text for x in ("changed", "missing", "checksum", "source differs")):
            return "integrity", "restore_matching_artifacts_or_branch"
        return "validation", "correct_and_revalidate"
    return "unexpected", "inspect_before_retry"


def status(path):
    result = wf.resume(path)
    if "problem" in result:
        result.update(
            category="integrity", action="restore_matching_artifacts_or_branch"
        )
    elif result["next"] is None:
        result["action"] = "complete"
    elif result["awaiting_choice"]:
        result["action"] = "await_choice"
    else:
        result["action"] = "resume_" + result["next"]
    result["safe_through"] = (result["completed"] or ["init"])[-1]
    return result


def branch(path, new_path, through=None):
    valid = status(path)
    through = through or valid["safe_through"]
    reel.check(
        through == "init" or through in valid["completed"],
        "cannot retain damaged stage",
    )
    wf.fork(path, new_path, through)
    return status(new_path)


def destination(root, name):
    candidate = Path(name)
    reel.check(
        candidate.name == str(name)
        and candidate.suffix == ".mp4"
        and not candidate.name.startswith((".", "-")),
        "choose a local MP4 filename",
    )
    for version in range(1, 101):
        p = root / (name if version == 1 else f"{candidate.stem}-r{version}.mp4")
        if not any(os.path.lexists(p.with_suffix(s)) for s in EXTENSIONS):
            return p
    raise FileExistsError("choose another output stem")


def render(path, out, width=1080, attempts=2):
    """Only retry transient render I/O. Never downgrade output or retry a QC failure."""
    path = wf.journal(path)
    root = path.parent
    reel.check(width in WIDTHS and attempts in (1, 2), "bad width or retry limit")
    dest = destination(root, out)
    for attempt in range(1, attempts + 1):
        state = status(path)
        reel.check("problem" not in state, state.get("problem"))
        reel.check(state["next"] == "render", "expected stage " + str(state["next"]))
        base = wf.local(root, state["artifacts"]["snapshot"])
        project = agent.load(base)
        reel.check(
            reel.digest(project) == state["links"]["project"], "snapshot changed"
        )
        with tempfile.TemporaryDirectory(dir=root, prefix=".attempt-") as folder:
            movie = Path(folder) / "render.mp4"
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    reel.render(project, root, movie, width, False)
            except (OSError, subprocess.SubprocessError) as exc:
                if attempt == attempts or classify(exc)[0] != "temporary":
                    raise
                time.sleep(0.25)
                continue
            # Validation and promotion are deliberately outside the retry block.
            ids = quality.identity(base, movie)
            result = quality.technical(base, movie, ids)
            reel.check(
                result["passed"] is True and result["width"] == width,
                "technical QC failed",
            )
            # Exclusive links on the same volume. The movie is published last.
            for suffix in EXTENSIONS:
                os.link(movie.with_suffix(suffix), dest.with_suffix(suffix))
        registered = wf.record(path, "render", dest.name)
        return dict(
            registered,
            attempts=attempt,
            output=dest.name,
            renamed=dest.name != str(out),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for op in ("status", "branch", "render"):
        sub = commands.add_parser(op)
        sub.add_argument("path", type=Path)
        if op == "branch":
            sub.add_argument("new_path", type=Path)
            sub.add_argument("--through")
        if op == "render":
            sub.add_argument("--out", required=True)
            sub.add_argument("--width", type=int, choices=WIDTHS, default=1080)
            sub.add_argument("--attempts", type=int, choices=(1, 2), default=2)
    args = vars(parser.parse_args())
    fn = {"branch": branch, "render": render, "status": status}[args.pop("operation")]
    try:
        result = fn(**args)
    except quality.FAILURES as exc:
        category, action = classify(exc)
        result = dict(problem=str(exc), category=category, action=action)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int("problem" in result)


if __name__ == "__main__":
    raise SystemExit(main())
