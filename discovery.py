"""Plan private review batches. No network access, credentials, downloads or publishing."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import story

DEFAULT = Path(__file__).with_name("discovery.json")
TYPES = {"screenshot", "screen_recording", "live_motion"}
FACTORS = {"surprise", "interaction", "relatability", "hook", "share", "editability"}
LIMITS = {
    "schema": (1, 1),
    "first_days": (1, 365),
    "overlap_hours": (1, 8760),
    "recheck_days": (1, 365),
    "recheck_weekday": (1, 7),
    "group_gap_minutes": (0, 1440),
    "frames_per_video": (1, 12),
    "thumbnail_width": (64, 1280),
    "vad_level": (0, 3),
    "review_limit": (1, 100),
    "minimum_score": (0, 100),
    "priority_score": (0, 100),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(fields):
    d = dict(fields)
    require(len(d) == len(fields), "duplicate field")
    return d


def read(path):
    return json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique)


def encode(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, sort_keys=True)


def digest(x):
    return hashlib.sha256(encode(x).encode()).hexdigest()


def save(path, obj):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def validate(c):
    require(
        set(c)
        == set(LIMITS)
        | {"timezone", "batch_times", "include_photos", "exclude", "weights"},
        "settings keys",
    )
    for key, (lo, hi) in LIMITS.items():
        require(type(c[key]) is int and lo <= c[key] <= hi, key)
    require(type(c["include_photos"]) is bool, "include_photos")
    require(c["minimum_score"] <= c["priority_score"], "score order")
    require(
        c["recheck_days"] * 24 >= c["overlap_hours"], "recheck shorter than overlap"
    )
    times = c["batch_times"]
    require(
        isinstance(times, list)
        and 1 <= len(times) <= 24
        and all(
            isinstance(t, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
            for t in times
        )
        and times == sorted(set(times)),
        "batch_times",
    )
    ZoneInfo(c["timezone"])
    tags = c["exclude"]
    require(
        isinstance(tags, list) and set(tags) <= TYPES and len(tags) == len(set(tags)),
        "exclude",
    )
    w = c["weights"]
    require(
        isinstance(w, dict)
        and set(w) == FACTORS
        and all(type(x) is int and x >= 0 for x in w.values())
        and sum(w.values()) == 100,
        "weights",
    )
    return c


def config(work, patch=None):
    override = work / "policy.json"
    c = validate(read(DEFAULT))
    for x in [
        read(override) if override.exists() else {},
        patch if patch is not None else {},
    ]:
        require(isinstance(x, dict), "policy object")
        if "weights" in x:
            require(isinstance(x["weights"], dict), "weights object")
            x = {**x, "weights": {**c["weights"], **x["weights"]}}
        c.update(x)
    return validate(c)


def instant(s):
    dt = datetime.fromisoformat(s)
    require(dt.utcoffset() is not None, "timestamp requires UTC offset")
    return dt.astimezone(UTC)


def window(c, now, last):
    local = now.astimezone(ZoneInfo(c["timezone"]))
    if last is None:
        return now - timedelta(days=c["first_days"])
    require(last <= now, "clock moved backwards")
    overlap = timedelta(hours=c["overlap_hours"])
    since = now - overlap
    if local.isoweekday() == c["recheck_weekday"]:
        since = now - timedelta(days=c["recheck_days"])
    # A missed run must not leave a hole. Never silently scan beyond the bound.
    return max(now - timedelta(days=c["recheck_days"]), min(since, last))


def identity(row):
    uid = row["id"]
    require(isinstance(uid, str) and uid.strip(), "asset id")
    revision = row.get("revision", "")
    require(isinstance(revision, str), "revision")
    keys = ["id:" + digest([uid, revision])]
    if row.get("sha256") is not None:
        require(re.fullmatch("[a-fA-F0-9]{64}", row["sha256"]), "sha256")
        keys.append("sha:" + row["sha256"].lower())
    return keys


def plan(c, state, manifest, now):
    last = instant(state["through"]) if state.get("through") else None
    since = window(c, now, last)
    complete = manifest.get("complete", False)
    require(type(complete) is bool, "complete")
    # If an adapter cannot prove coverage it cannot advance the watermark.
    covered = (
        complete
        and bool(manifest.get("from"))
        and instant(manifest["from"]) <= since
        and bool(manifest.get("until"))
        and instant(manifest["until"]) >= now
        and (not last or last >= since)
    )
    counts = Counter()
    known = set(state["seen"])
    rows = []
    revisions = {}
    for item in manifest["assets"]:
        taken = instant(item["captured_at"])
        when = instant(item.get("added_at", item["captured_at"]))
        require(item["kind"] in ("photo", "video"), "kind")
        tags = item.get("tags", [])
        require(
            isinstance(tags, list) and all(isinstance(t, str) for t in tags), "tags"
        )
        if taken > now or when > now or max(taken, when) < since:
            counts["outside"] += 1
        elif item["kind"] == "photo" and not c["include_photos"]:
            counts["photos_off"] += 1
        elif set(tags).intersection(c["exclude"]):
            counts["excluded"] += 1
        else:
            keys = identity(item)
            require(
                revisions.setdefault(item["id"], keys) == keys,
                "conflicting asset revisions",
            )
            rows.append((taken, item, keys))
    groups = []
    batch_seen = set()
    prior = None
    for taken, item, keys in sorted(rows, key=lambda t: (t[0], t[1]["id"])):
        if batch_seen.intersection(keys):
            counts["duplicate"] += 1
            continue
        batch_seen.update(keys)
        if prior is None or taken - prior > timedelta(minutes=c["group_gap_minutes"]):
            groups.append({"new": [], "context": []})
        prior = taken
        if known.intersection(keys):
            counts["seen"] += 1
            groups[-1]["context"].append(item["id"])
        else:
            groups[-1]["new"].append(
                {
                    "id": item["id"],
                    "keys": keys,
                    "preview_key": digest(keys),
                    "kind": item["kind"],
                    "captured_at": item["captured_at"],
                    "favorite": item.get("favorite") is True,
                    "audio_review": item["kind"] == "video"
                    and item.get("audio") is not False,
                }
            )
            counts["new"] += 1
    groups = [g for g in groups if g["new"]]
    for g in groups:
        g["event"] = digest(g)[:20]
    return {
        "settings": c,
        "policy_hash": digest(c),
        "from": since.isoformat(),
        "until": now.isoformat(),
        "covered": covered,
        "gap_before_window": last is not None and last < since,
        "counts": dict(counts),
        "events": groups,
    }


def finish(state, report, ids):
    by_id = {row["id"]: row for g in report["events"] for row in g["new"]}
    require(
        len(by_id) == sum(len(g["new"]) for g in report["events"]),
        "ambiguous asset revision",
    )
    require(isinstance(ids, list) and set(ids) <= by_id.keys(), "unknown completion")
    seen = set(state["seen"])
    for uid in ids:
        seen.update(by_id[uid]["keys"])
    through = state.get("through")
    if (
        report["covered"]
        and all(seen.intersection(r["keys"]) for r in by_id.values())
        and (not through or instant(through) < instant(report["until"]))
    ):
        through = report["until"]
    return {"through": through, "seen": sorted(seen)}


def rank(report, reviews):
    c = validate(report["settings"])
    result = []
    for group in report["events"]:
        key = group["event"]
        review = reviews.get(key, {})
        if group.get("blocked") or review.get("privacy_safe") is not True:
            continue
        if (
            any(r["audio_review"] for r in group["new"])
            and review.get("audio_checked") is not True
        ):
            continue
        if "story_weights" in report:
            require(report["story_weights"] == story.WEIGHTS, "story rubric changed")
            values = story.validate(
                review.get("story"), sources={r["id"]: r["media"] for r in group["new"]}
            )
            score = values["score"]
            if score >= c["minimum_score"]:
                result.append(
                    dict(event=key, **values, priority=score >= c["priority_score"])
                )
            continue
        values = review["ratings"]
        require(
            set(values) == FACTORS
            and all(type(x) is int and 0 <= x <= 10 for x in values.values()),
            "ratings",
        )
        score = sum(c["weights"][k] * v for k, v in values.items()) / 10
        if score >= c["minimum_score"]:
            result.append(
                {"event": key, "score": score, "priority": score >= c["priority_score"]}
            )
    return sorted(result, key=lambda x: -x["score"])[: c["review_limit"]]


def voice_intervals(path, level):
    """WebRTC VAD hints, never a gate for source review."""
    import webrtcvad

    detector = webrtcvad.Vad(level)
    spans = []
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-ar",
        "16000",
        "-ac",
        "1",
        "-f",
        "s16le",
        "pipe:1",
    ]
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        try:
            t = 0
            while buf := proc.stdout.read(960):
                if detector.is_speech(buf.ljust(960, b"\0"), 16000):
                    if spans and t - spans[-1][1] <= 300:
                        spans[-1][1] = t + 30
                    else:
                        spans.append([t, t + 30])
                t += 30
            require(proc.wait() == 0, "audio decode")
        finally:
            if proc.poll() is None:
                proc.kill()
    return spans


def preview(c, path, folder):
    from reel import sha

    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    obj = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ],
            timeout=30,
            stderr=subprocess.DEVNULL,
        )
    )
    streams = obj["streams"]
    v = next(
        x
        for x in streams
        if x["codec_type"] == "video"
        and not x.get("disposition", {}).get("attached_pic")
    )
    w, h = v["width"], v["height"]
    if any(int(x.get("rotation", 0)) % 180 for x in v.get("side_data_list", [])):
        w, h = h, w
    photo = path.suffix.lower() in {".png", ".jpg", ".jpeg", ".heic", ".webp", ".avif"}
    duration = None if photo else float(v.get("duration") or obj["format"]["duration"])
    meta = {
        "sha256": sha(path),
        "kind": "image" if photo else "video",
        "width": w,
        "height": h,
        "audio": any(s["codec_type"] == "audio" for s in streams),
        "duration": duration,
    }
    count = c["frames_per_video"] if meta["kind"] == "video" else 1
    times = [(meta["duration"] or 0) * (i + 0.5) / count for i in range(count)]
    frames = []
    for i, t in enumerate(times):
        frame = folder / f"{i:02d}.jpg"
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe"]
        if t:
            cmd += ["-ss", str(max(0, t - 0.03))]
        cmd += [
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            f"scale='min({c['thumbnail_width']},iw)':-2",
            str(frame),
        ]
        subprocess.run(cmd, check=True, timeout=90, stderr=subprocess.DEVNULL)
        if not frame.exists() and t:
            del cmd[cmd.index("-ss") : cmd.index("-ss") + 2]
            subprocess.run(cmd, check=True, timeout=90, stderr=subprocess.DEVNULL)
            t = 0
        require(frame.is_file() and frame.stat().st_size, "frame extraction")
        frames.append({"requested_sec": round(max(0, t - 0.03), 3), "file": frame.name})

    meta.update(
        policy_hash=digest(c), frames=frames, audio_review=meta["audio"], voice_ms=[]
    )
    if meta["audio"]:
        try:
            meta["voice_ms"] = voice_intervals(path, c["vad_level"])
        except (ImportError, ValueError, RuntimeError, subprocess.SubprocessError):
            meta["vad_unavailable"] = True
    save(folder / "review.json", meta)
    return meta


def run(work, args):
    op = args.command
    if op == "update":
        new = config(work, read(args.patch))
        current = config(work)
        history = work / "policies"
        history.mkdir(exist_ok=True)
        save(history / (digest(current) + ".json"), current)
        save(work / "policy.json", new)
        return {"policy": digest(new), "previous": digest(current)}
    if op == "restore":
        require(re.fullmatch("[0-9a-f]{64}", args.version), "version")
        old = validate(read(work / "policies" / (args.version + ".json")))
        require(digest(old) == args.version, "bad version")
        try:
            current = config(work)
        except (ValueError, KeyError, TypeError):
            current = None
        if current is not None:
            save(work / "policies" / (digest(current) + ".json"), current)
        save(work / "policy.json", old)
        return {"policy": args.version}
    if op in ("show", "plan", "rerank", "window"):
        c = config(work)
        if op == "show":
            return c
    statepath = work / "seen.json"
    state = read(statepath) if statepath.exists() else {"seen": [], "through": None}
    now = instant(args.at) if getattr(args, "at", None) else datetime.now(UTC)
    if op == "window":
        last = instant(state["through"]) if state.get("through") else None
        return {
            "from": window(c, now, last).isoformat(),
            "until": now.isoformat(),
            "policy": digest(c),
            "batch_times": c["batch_times"],
            "timezone": c["timezone"],
        }
    batches = work / "batches"
    batches.mkdir(exist_ok=True)
    if op == "plan":
        manifest = read(args.manifest)
        if not args.at and manifest.get("until"):
            end = instant(manifest["until"])
            require(end <= now, "future window")
            now = end
        report = plan(c, state, manifest, now)
        key = digest(report)
        save(batches / (key + ".json"), report)
        return {
            "batch": key,
            "counts": report["counts"],
            "events": len(report["events"]),
            "covered": report["covered"],
            "gap": report["gap_before_window"],
        }
    require(re.fullmatch("[0-9a-f]{64}", args.batch), "batch")
    report = read(batches / (args.batch + ".json"))
    require(digest(report) == args.batch, "modified batch")
    if op == "reviewed":
        ids = read(args.ids)
        for group in report["events"]:
            for row in group["new"]:
                directory = batches / args.batch / digest(row["keys"])
                if row["id"] in ids:
                    require(
                        not directory.with_suffix(".retry.json").exists(),
                        "failed preview",
                    )
                    if (directory / "review.json").is_file():
                        content = "sha:" + read(directory / "review.json")["sha256"]
                        if content not in row["keys"]:
                            row["keys"].append(content)
        new = finish(state, report, ids)
        save(statepath, new)
        return {"through": new["through"]}
    if op in ("rank", "rerank"):
        if op == "rerank":
            for field in ("weights", "review_limit", "priority_score", "minimum_score"):
                report["settings"][field] = c[field]
        for group in report["events"]:
            for row in group["new"]:
                directory = batches / args.batch / digest(row["keys"])
                if directory.with_suffix(".retry.json").exists():
                    group["blocked"] = True
                if (directory / "review.json").is_file() and read(
                    directory / "review.json"
                )["audio_review"]:
                    row["audio_review"] = True
        result = rank(report, read(args.reviews))
        record = {
            "settings": report["settings"],
            "selected": result,
            "batch": args.batch,
        }
        target = batches / (args.batch + ".rank." + digest(record)[:16] + ".json")
        save(target, record)
        return {"selected": len(result), "file": target.name}
    inputs = read(args.paths)
    require(
        isinstance(inputs, dict) and all(isinstance(v, str) for v in inputs.values()),
        "paths",
    )
    folder = batches / args.batch
    folder.mkdir(exist_ok=True)
    done = failed = 0
    for event in report["events"]:
        for row in event["new"]:
            if row["id"] not in inputs:
                continue
            target = folder / digest(row["keys"])
            try:
                path = (args.paths.resolve().parent / inputs[row["id"]]).resolve(
                    strict=True
                )
                require(
                    path.is_relative_to(args.paths.resolve().parent) and path.is_file(),
                    "source outside job",
                )
                require(
                    path.suffix.lower()
                    in {
                        ".mp4",
                        ".mov",
                        ".m4v",
                        ".webm",
                        ".avi",
                        ".mkv",
                        ".png",
                        ".jpg",
                        ".jpeg",
                        ".heic",
                        ".webp",
                        ".avif",
                    },
                    "unsupported file",
                )
                if (target / "review.json").is_file():
                    from reel import sha

                    require(
                        sha(path) == read(target / "review.json")["sha256"],
                        "source changed",
                    )
                else:
                    with tempfile.TemporaryDirectory(dir=folder) as tmp:
                        stage = Path(tmp) / "preview"
                        meta = preview(report["settings"], path, stage)
                        require(
                            meta["kind"]
                            == ("image" if row["kind"] == "photo" else "video"),
                            "media type",
                        )
                        require(
                            len(row["keys"]) == 1
                            or row["keys"][1] == "sha:" + meta["sha256"],
                            "hash mismatch",
                        )
                        stage.rename(target)
                (folder / (target.name + ".retry.json")).unlink(missing_ok=True)
                done += 1
            except (
                ValueError,
                RuntimeError,
                OSError,
                subprocess.SubprocessError,
                StopIteration,
                KeyError,
            ):
                failed += 1
                save(folder / (target.name + ".retry.json"), {"review_required": True})
    return {
        "ready": done,
        "failed": failed,
        "skipped": report["counts"].get("new", 0) - done - failed,
    }


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("show")
    commands.add_parser("update").add_argument("patch", type=Path)
    commands.add_parser("restore").add_argument("version")
    commands.add_parser("window").add_argument("--at")
    plan_cmd = commands.add_parser("plan")
    plan_cmd.add_argument("manifest", type=Path)
    plan_cmd.add_argument("--at")
    for name, arg in [
        ("reviewed", "ids"),
        ("rank", "reviews"),
        ("rerank", "reviews"),
        ("preview", "paths"),
    ]:
        parser = commands.add_parser(name)
        parser.add_argument("batch")
        parser.add_argument(arg, type=Path)
    args = cli.parse_args()
    work = args.work.resolve()
    require(
        not work.is_relative_to(DEFAULT.resolve().parent), "use private work directory"
    )
    work.mkdir(mode=0o700, exist_ok=True, parents=True)
    with (work / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = run(work, args)
        print(encode(result))
        return 2 if result.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
