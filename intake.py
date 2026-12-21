"""Connect a private inventory to reviewed local media without network access."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import discovery as d
import storyboard
import story
from discovery import require
from reel import sha


def fresh(path):
    path = path.resolve()
    require(not path.is_relative_to(d.DEFAULT.parent.resolve()), "use a private folder")
    require(not path.exists(), "destination already exists")
    return path


def local(paths, name):
    root = paths.resolve().parent
    file = (root / name).resolve(strict=True)
    require(file.is_relative_to(root) and file.is_file(), "source outside mapping")
    require(
        file.suffix.lower()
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
        "unsupported media",
    )
    return file


def prepare(inventory, paths, batch, story_mode=False):
    dest = fresh(batch)
    data, mapping = d.read(inventory), d.read(paths)
    pending, work = data["pending"], inventory.resolve().parent
    require(data["schema"] == 1 and isinstance(mapping, dict), "invalid inventory")
    require(all(k == v["id"] for k, v in pending.items()), "inventory id mismatch")
    seen = work / "seen.json"
    state = d.read(seen) if seen.exists() else {"seen": [], "through": None}
    now, cfg = d.instant(data["last_run"]), d.config(work)
    # A queue snapshot is never proof of full coverage. No review cursor is advanced.
    report = d.plan(cfg, state, {"assets": list(pending.values())}, now)
    if story_mode:
        report["story_weights"] = story.WEIGHTS.copy()
    reviews, missing = {}, []
    with tempfile.TemporaryDirectory(dir=dest.parent) as name:
        tmp = Path(name)
        submitted, known = set(), set(state["seen"])
        for group in report["events"]:
            notes = {}
            for row in group["new"]:
                uid = row["id"]
                key = row["preview_key"]
                try:
                    file = local(paths, mapping[uid])
                    meta = d.preview(cfg, file, tmp / key)
                    expected = "image" if row["kind"] == "photo" else "video"
                    require(meta["kind"] == expected, "wrong media kind")
                    token = "sha:" + meta["sha256"]
                    require(len(row["keys"]) == 1 or token in row["keys"], "wrong hash")
                    if token in known or token in submitted:
                        counts = report["counts"]
                        counts["duplicate"] = counts.get("duplicate", 0) + 1
                        counts["new"] -= 1
                        group["context"].append(uid)
                        continue
                    submitted.add(token)
                except (
                    KeyError,
                    ValueError,
                    TypeError,
                    OSError,
                    StopIteration,
                    RuntimeError,
                    subprocess.SubprocessError,
                ):
                    group["blocked"] = True
                    missing.append(uid)
                    continue
                row["media"] = meta
                row["audio_review"] = meta["audio"]
                row["metadata_hash"] = d.digest(pending[uid])
                notes[uid] = {
                    "sha256": meta["sha256"],
                    "preview": key,
                    "frames_checked": None,
                    "expression": "",
                    "action": "",
                    "dialogue": [],
                    "skip_reason": "",
                }
            group["new"] = [r for r in group["new"] if r["id"] not in group["context"]]
            if not group["new"]:
                continue
            reviews[group["event"]] = {
                "privacy_safe": None,
                "audio_checked": None,
                "assets": notes,
                **(
                    {"story": story.template()}
                    if story_mode
                    else {"ratings": dict.fromkeys(sorted(d.FACTORS))}
                ),
            }
        report["events"] = [g for g in report["events"] if g["new"]]
        ticket = d.digest(report)
        d.save(tmp / "plan.json", report)
        d.save(tmp / "reviews.json", {"batch": ticket, "events": reviews})
        tmp.rename(dest)
    return {
        "batch": ticket,
        "events": len(reviews),
        "held_assets": missing,
        "counts": report["counts"],
    }


def complete(group, review, story_mode=False):
    """Keep an incomplete group out of the queue without blocking other events."""
    if group.get("blocked") or review.get("privacy_safe") is not True:
        return False
    for row in group["new"]:
        asset = review.get("assets", {}).get(row["id"], {})
        if asset.get("frames_checked") is not True:
            return False
        require(
            asset.get("sha256") == row["media"]["sha256"]
            and asset.get("preview") == row["preview_key"],
            "stale review",
        )
        if not all(
            isinstance(asset.get(k), str) and asset[k].strip()
            for k in ("expression", "action")
        ):
            return False
        lines = asset.get("dialogue")
        require(isinstance(lines, list), "expected dialogue list")
        if row["audio_review"]:
            if review.get("audio_checked") is not True:
                return False
            if not lines and not str(asset.get("skip_reason") or "").strip():
                return False
        else:
            require(not lines, "dialogue on silent media")
        for q in lines:
            if q.get("status") not in ("checked", "confirmed"):
                return False
            require(
                0 <= q["start"] < q["end"] <= row["media"]["duration"], "speech time"
            )
            storyboard.req(q["speaker"])
            storyboard.req(q["text"])
    if story_mode:
        card = review.get("story")
        if (
            not isinstance(card, dict)
            or not card.get("choice")
            or not all(card.get(k) for k in ("context", "question"))
        ):
            return False
        return all(card.get("ratings", {}).get(k) is not None for k in story.WEIGHTS)
    return all(review.get("ratings", {}).get(k) is not None for k in d.FACTORS)


def rank(batch, reviews):
    plan, notes = d.read(batch / "plan.json"), d.read(reviews)
    require(notes["batch"] == d.digest(plan), "review belongs to another batch")
    approved = {}
    for group in plan["events"]:
        event = group["event"]
        review = notes["events"].get(event, {})
        if complete(group, review, "story_weights" in plan):
            approved[event] = review
    result = d.rank(plan, approved)
    return (
        {"selected": result, "held": len(plan["events"]) - len(approved)},
        plan,
        approved,
    )


def scan(batch, reviews, paths, event, job):
    dest = fresh(job)
    result, plan, approved = rank(batch, reviews)
    require(event in {r["event"] for r in result["selected"]}, "not shortlisted")
    group = next(g for g in plan["events"] if g["event"] == event)
    mapping = d.read(paths)
    review = approved[event]
    with tempfile.TemporaryDirectory(dir=dest.parent) as name:
        tmp = Path(name)
        folder = tmp / "media"
        folder.mkdir(mode=0o700)
        files = []
        for i, row in enumerate(group["new"], 1):
            src = local(paths, mapping[row["id"]])
            file = folder / f"{i:03}{src.suffix.lower()}"
            shutil.copyfile(src, file)
            require(sha(file) == row["media"]["sha256"], "source changed after review")
            files.append(file)
        p = storyboard.index(tmp / "scan.json", files)
        p["intake"] = {
            "batch": d.digest(plan),
            "event": event,
            "review": d.digest(review),
            "assets": {},
        }
        for (sid, source), row in zip(p["sources"].items(), group["new"], strict=True):
            item = review["assets"][row["id"]]
            require(
                source["sha256"] == item["sha256"]
                and source["audio"] == row["audio_review"],
                "source mismatch",
            )
            p["intake"]["assets"][sid] = {
                k: row[k] for k in ("id", "metadata_hash", "captured_at")
            }
            source["scene"] = (
                item["action"].strip() + " / " + item["expression"].strip()
            )
            if source["audio"]:
                if item["dialogue"]:
                    source["speech"] = "use"
                    for i, line in enumerate(item["dialogue"], 1):
                        p["dialogue"][f"{sid}_q{i}"] = dict(line, source=sid)
                else:
                    source.update(speech="skip", reason=item["skip_reason"])
        if "story_weights" in plan:
            p["story_mode"] = True
            card = review["story"]
            by_uid = {a["id"]: sid for sid, a in p["intake"]["assets"].items()}
            p["intake"]["story"] = {
                **card,
                **{
                    k: dict(card[k], source=by_uid[card[k]["source"]])
                    for k in story.MOMENTS
                    if card[k]
                },
            }
            story.validate(p["intake"]["story"], sources=p["sources"])
        require(not storyboard.confirm(p, tmp), "unresolved speech")
        d.save(tmp / "scan.json", p)
        tmp.rename(dest)
    return {"event": event, "sources": len(files), "scan": "scan.json"}


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="operation", required=True)
    for fn, fields in [
        (prepare, "inventory paths batch"),
        (rank, "batch reviews"),
        (scan, "batch reviews paths event job"),
    ]:
        parser = sub.add_parser(fn.__name__)
        for field in fields.split():
            parser.add_argument(field, type=str if field == "event" else Path)
        if fn is prepare:
            parser.add_argument("--story", dest="story_mode", action="store_true")
        parser.set_defaults(fn=fn)
    args = vars(cli.parse_args())
    args.pop("operation")
    fn = args.pop("fn")
    result = fn(**args)
    print(d.encode(result[0] if fn is rank else result))


if __name__ == "__main__":
    main()
