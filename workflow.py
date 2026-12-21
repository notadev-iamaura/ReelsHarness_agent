"""One private, portable journal per editing branch. Only verified outputs advance it."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

import agent
import pack
import reel
import storyboard
import story
from reel import check, sha, digest

TAIL = ("snapshot", "render", "qa", "pack")
NEW = ("scan", "boards", "choose", "seed") + TAIL
ROUTES = {
    "new": NEW,
    "delegated": NEW,
    "direct": TAIL,
    "revision": ("base", "snapshot", "render", "verify", "qa", "pack"),
}


def journal(path):
    path = Path(path).absolute()
    check(not path.is_symlink() and path.suffix == ".json", "use a local JSON journal")
    path = path.resolve()
    check(
        not path.is_relative_to(Path(__file__).resolve().parent),
        "keep private jobs outside engine",
    )
    check(path.parent.is_dir(), "missing private job folder")
    return path


def local(root, name):
    p = Path(name)
    check(not p.is_absolute() and ".." not in p.parts, "relative paths only")
    file = root / p
    check(
        file.resolve() == file and file.is_file(),
        "missing or linked artifact " + str(name),
    )
    return file


def write(path, state, *, create):
    envelope = dict(state, checksum=digest(state))
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf8", delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            json.dump(envelope, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
            if create:
                os.link(tmp, path)
            else:
                tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def read(path):
    state = agent.read(path)
    check(state.pop("checksum", None) == digest(state), "journal checksum mismatch")
    check(state["schema"] == 1 and state["mode"] in ROUTES, "unsupported workflow")
    check(state["engine"] == agent.ENGINE, "restore matching engine")
    rows = state["history"]
    check(
        tuple(r["stage"] for r in rows) == ROUTES[state["mode"]][: len(rows)],
        "unexpected stage order",
    )
    return state


def init(path, mode="new"):
    path = journal(path)
    check(mode in ROUTES, "unexpected workflow mode")
    state = dict(
        schema=1, id=uuid.uuid4().hex, mode=mode, engine=agent.ENGINE, history=[]
    )
    write(path, state, create=True)
    return status(path.parent, state)


def status(root, state):
    stages = ROUTES[state["mode"]]
    result = dict(
        id=state["id"], mode=state["mode"], completed=[], artifacts={}, links={}
    )
    seen = {}
    for row in state["history"]:
        try:
            for name, h in row["files"].items():
                if name not in seen:
                    seen[name] = sha(local(root, name))
                check(h == seen[name], "changed artifact " + name)
        except (OSError, ValueError) as exc:
            result["problem"] = str(exc)
            break
        result["completed"].append(row["stage"])
        result["artifacts"][row["stage"]] = row["path"]
        result["links"].update(row["links"])
    n = len(result["completed"])
    result["next"] = stages[n] if n < len(stages) else None
    result["awaiting_choice"] = result["next"] == "choose" and state["mode"] == "new"
    return result


def resume(path):
    path = journal(path)
    return status(path.parent, read(path))


def fork(path, new_path, through):
    path, new_path = journal(path), journal(new_path)
    check(path.parent == new_path.parent, "fork beside existing journal")
    state = read(path)
    stages = [row["stage"] for row in state["history"]]
    check(through == "init" or through in stages, "unknown fork point")
    keep = 0 if through == "init" else stages.index(through) + 1
    state.update(
        parent=state["id"], id=uuid.uuid4().hex, history=state["history"][:keep]
    )
    result = status(path.parent, state)
    check("problem" not in result, result.get("problem"))
    write(new_path, state, create=True)
    return result


def evidence(root, step, file, current):
    prev = {k: root / v for k, v in current["artifacts"].items()}
    links = current["links"]
    files = {file: sha(file)}
    refs = {}
    if step in ("scan", "choose", "seed", "snapshot", "base"):
        check(file.parent == root, "keep project files beside journal")
    if step in ("scan", "seed", "snapshot", "base"):
        project = agent.read(file)
        check(project["schema"] == 1 and project["sources"], "empty inventory")
        for source in project["sources"].values():
            source_file = local(root, source["file"])
            check(
                sha(source_file) == source["sha256"], "source differs " + source["file"]
            )
            files[source_file] = source["sha256"]
        refs["sources"] = digest(project["sources"])
    if step == "boards":
        board = agent.read(file)
        brief = board["brief"]
        check(
            board["state"] == "choose" and board["id"] == digest(brief),
            "review changed",
        )
        storyboard.checkboards(brief, root)
        scan = agent.read(prev["scan"])

        def identity(p):
            return {k: (v["file"], v["sha256"]) for k, v in p["sources"].items()}

        check(identity(scan) == identity(brief), "board uses other sources")
        if scan.get("story_mode"):
            check(
                brief.get("story_mode") is True
                and scan.get("intake") == brief.get("intake"),
                "missing story review",
            )
        if "story" in brief["options"][0]:
            comparison = local(
                root, file.with_name("comparison.json").relative_to(root)
            )
            check(
                agent.read(comparison) == story.compare(brief["options"]),
                "wrong story comparison",
            )
            files[comparison] = sha(comparison)
        refs["board"] = board["id"]
        for name in ("A.jpg", "B.jpg", "C.jpg", "storyboards.pdf"):
            artifact = local(root, file.with_name(name).relative_to(root))
            check(artifact.stat().st_size > 0, "empty board")
            files[artifact] = sha(artifact)
    elif step == "choose":
        selected = agent.read(file)
        board = agent.read(prev["boards"])["brief"]
        stamp = selected.pop("selection_sha256")
        check(
            stamp == digest(selected)
            and selected["id"] == links["board"]
            and selected["state"] == "selected"
            and selected["option"] in board["options"]
            and selected["option"]["id"] == selected["choice"]
            and selected["dialogue"] == board["dialogue"]
            and selected["sources"] == board["sources"],
            "selection differs from review",
        )
        refs["choice"] = selected["choice"]
    elif step == "seed":
        reel.validate(project, root)
        plan = project["planning"]
        check(
            plan["choice"] == links["choice"]
            and plan["board"] == links["board"]
            and plan.get("story") == agent.read(prev["choose"])["option"].get("story"),
            "draft does not match selection",
        )
        refs["plan"] = plan["sha256"]
    elif step in ("snapshot", "base"):
        p = agent.load(file)
        reel.validate(p, root)
        meta = p["_checkpoint"]
        if "seed" in prev:
            check(
                refs["sources"] == links["sources"]
                and p.get("planning", {}).get("sha256") == links["plan"],
                "snapshot differs from selected plan",
            )
        if "base" in prev:
            check(
                meta["parent"] == links["base"] and meta["edits"],
                "wrong parent revision",
            )
        if step == "base":
            refs["base"] = meta["id"]
        else:
            refs.update(checkpoint=meta["id"], project=digest(p))
    elif step in ("render", "verify"):
        check(file.suffix.lower() == ".mp4", "expected MP4")
        report = local(root, file.with_suffix(".report.json").relative_to(root))
        files[report] = sha(report)
        if step == "verify":
            agent.audit(
                agent.load(prev["base"]),
                agent.load(prev["snapshot"]),
                file,
                prev["render"],
            )
            refs["verified"] = True
        else:
            r = agent.read(report)
            check(
                r["project"] == links["project"]
                and r["engine"] == agent.ENGINE
                and r["sha256"] == files[file]
                and not r["clean"],
                "wrong render",
            )
            srt = local(root, file.with_suffix(".srt").relative_to(root))
            files[srt] = sha(srt)
            refs["sha256"] = files[file]
    elif step == "qa":
        qa = agent.read(file)
        check(
            qa["passed"] is True
            and qa["project"] == links["project"]
            and qa["sha256"] == links["sha256"]
            and all(
                qa.get(k, {}).get("passed") is True for k in ("technical", "content")
            )
            and qa["technical"]["report_sha256"]
            == digest(agent.read(prev["render"].with_suffix(".report.json"))),
            "missing or failed QA for this render",
        )
        refs["qa"] = files[file]
    elif step == "pack":
        with tempfile.TemporaryDirectory(dir=root) as d:
            target = Path(d) / "restore"
            pack.restore(file, target)
            check(
                sha(target / "project.json") == sha(prev["snapshot"])
                and sha(target / "render.report.json")
                == sha(prev["render"].with_suffix(".report.json")),
                "archive does not match project and render",
            )
        refs["archive"] = files[file]
    return dict(
        stage=step,
        path=str(file.relative_to(root)),
        links=refs,
        files={str(k.relative_to(root)): v for k, v in files.items()},
    )


def record(path, stage, relative_name):
    import fcntl

    path = journal(path)
    # Keep the lock on the directory while atomically replacing the journal.
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = read(path)
        current = status(path.parent, state)
        check("problem" not in current, current.get("problem"))
        check(stage == current["next"], f"expected stage {current['next']}")
        file = local(path.parent, relative_name)
        check(file != path, "cannot register the journal itself")
        entry = evidence(path.parent, stage, file, current)
        state["history"].append(entry)
        result = status(path.parent, state)
        check("problem" not in result, result.get("problem"))
        write(path, state, create=False)
        return result
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "record", "resume", "fork"):
        ap = actions.add_parser(name)
        ap.add_argument("path", type=Path)
        if name == "init":
            ap.add_argument("--mode", choices=ROUTES, default="new")
        if name == "record":
            ap.add_argument("stage")
            ap.add_argument("relative_name")
        if name == "fork":
            ap.add_argument("new_path", type=Path)
            ap.add_argument("--through", required=True)
    args = vars(parser.parse_args())
    fn = {"init": init, "record": record, "resume": resume, "fork": fork}[
        args.pop("action")
    ]
    result = fn(**args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if "problem" in result else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        zipfile.BadZipFile,
        subprocess.CalledProcessError,
    ) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
