"""Save private checkpoint plus reusable, rendered video segments. Excludes raw sources."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import provenance
from agent import ENGINE, load, read
from reel import FONT, check, digest, sha, validate


def pack(project, video, out):
    root = project.resolve().parent
    p = load(project)
    validate(p, root)
    r = read(video.with_suffix(".report.json"))
    check(
        r["engine"] == ENGINE
        and r["project"] == digest(p)
        and r["sha256"] == sha(video)
        and not r["clean"],
        "report mismatch",
    )
    check(
        [s["id"] for s in r["shots"]] == [c["id"] for c in p["clips"]],
        "invalid shot list",
    )
    files = {
        "project.json": project,
        "render.report.json": video.with_suffix(".report.json"),
    }
    for item in r["shots"]:
        check(re.fullmatch("[0-9a-f]{64}", item["hash"]), "invalid segment name")
        name = ".cache/" + item["hash"] + ".mp4"
        files[name] = root / name
    pin = Path(__file__).with_name("release.json")
    if pin.is_file():
        meta = read(pin)
        check(
            set(meta) == {"commit", "engine"}
            and re.fullmatch("[0-9a-f]{40}", meta["commit"])
            and meta["engine"] == ENGINE,
            "invalid release",
        )
        files["release.json"] = pin
    m = {name: sha(path) for name, path in files.items()}
    with zipfile.ZipFile(out, "x") as z:
        for name, path in files.items():
            z.write(path, name)
        z.writestr("manifest.json", json.dumps(m, indent=2))
    return dict(
        files=len(files),
        revision=p["_checkpoint"]["id"],
        sourcesRequired=list(p["sources"]),
    )


def candidates(root, sources):
    # Try the exact path(s) first, even when the directory contains many files.
    for item in sources.values():
        path = root / item["file"]
        if path.is_file() and path.resolve() == path:
            yield path
    # Only search a bounded, explicitly selected source folder. Ignore
    # hidden/linked folders, including the temporary restore directory.
    pending = [(root, 0)]
    budget = 2048
    while pending and budget:
        folder, depth = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                if not budget:
                    return
                budget -= 1
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                if entry.is_file():
                    yield Path(entry.path)
                elif depth < 3 and entry.is_dir():
                    pending.append((Path(entry.path), depth + 1))


def reconnect(folder, sources, approved, sizes):
    root = approved.resolve(strict=True)
    check(root.is_dir(), "choose a source directory")
    needed = {src["sha256"] for src in sources.values()}
    known = {sizes.get(key) for key in sources}
    found, inspected = {}, set()
    for path in candidates(root, sources):
        if path in inspected:
            continue
        if None not in known and path.stat().st_size not in known:
            continue
        if len(inspected) >= len(sources) + 128:
            break
        inspected.add(path)
        value = sha(path)
        if value in needed:
            found[value] = path
            if found.keys() == needed:
                break
    missing = [key for key, src in sources.items() if src["sha256"] not in found]
    check(
        not missing,
        "matching source(s) missing in bounded search: " + ", ".join(missing),
    )
    copied = {}
    for src in sources.values():
        target, expected = folder / src["file"], src["sha256"]
        if target in copied:
            check(copied[target] == expected, "inconsistent source paths")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # Do not trust an original to remain unchanged after discovery.
        digest = hashlib.sha256()
        with found[expected].open("rb") as file, target.open("xb") as out:
            while block := file.read(1 << 20):
                digest.update(block)
                out.write(block)
        check(digest.hexdigest() == expected, "source changed during restore")
        copied[target] = expected


def restore(archive, folder, sources=None, strict_env=False):
    check(
        not folder.is_symlink()
        and (not folder.exists() or (folder.is_dir() and not any(folder.iterdir()))),
        "restore to a new or empty directory",
    )
    with zipfile.ZipFile(archive) as z:
        check(sum(x.file_size for x in z.infolist()) < 2**31, "archive too large")
        m = json.loads(z.read("manifest.json"))
        check(
            {"project.json", "render.report.json"} <= set(m),
            "missing project or report",
        )
        check(
            len(z.namelist()) == len(m) + 1
            and set(z.namelist()) == set(m) | {"manifest.json"},
            "unexpected entries",
        )
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".restore-") as d:
            base = Path(d) / "job"
            base.mkdir(mode=0o700)
            (base / ".cache").mkdir(mode=0o700)
            for name, h in m.items():
                check(
                    name in ("project.json", "render.report.json", "release.json")
                    or re.fullmatch(r"\.cache/[0-9a-f]{64}\.mp4", name),
                    "invalid archive path",
                )
                path = base / name
                with z.open(name) as f, path.open("xb") as out:
                    while buf := f.read(1048576):
                        out.write(buf)
                check(h == sha(path), "archive checksum mismatch")
            p = load(base / "project.json")
            report = read(base / "render.report.json")
            check(
                digest(p) == report["project"] and report["engine"] == ENGINE,
                "wrong project or renderer",
            )
            check(
                not report.get("clean")
                and [s["id"] for s in report["shots"]] == [c["id"] for c in p["clips"]]
                and {f".cache/{s['hash']}.mp4" for s in report["shots"]}
                == {name for name in m if name.startswith(".cache/")},
                "rendered segments do not match project",
            )
            # Recover the private contrast summary with its matching shot.
            for item in report["shots"]:
                if "design" in item:
                    segment = base / ".cache" / (item["hash"] + ".mp4")
                    segment.with_suffix(".design.json").write_text(
                        json.dumps(
                            dict(
                                key=item["hash"],
                                sha256=sha(segment),
                                design=item["design"],
                            )
                        )
                    )
            mismatch = provenance.compare(report.get("environment"), FONT)
            if mismatch:
                message = "render environment differs: " + ", ".join(mismatch)
                check(not strict_env, message)
                print(message, file=sys.stderr)
            if "release.json" in m:
                release = read(base / "release.json")
                check(
                    release.get("engine") == ENGINE
                    and re.fullmatch(r"[0-9a-f]{40}", release.get("commit", "")),
                    "wrong release",
                )
            for s in p["sources"].values():
                rel = Path(s["file"])
                check(
                    not rel.is_absolute()
                    and ".." not in rel.parts
                    and rel.parts
                    and not rel.parts[0].startswith(".")
                    and not (base / rel).exists(),
                    "invalid source location",
                )
            if sources is not None:
                reconnect(base, p["sources"], sources, report.get("sourceSizes", {}))
            base.rename(folder)
    return p["sources"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="task", required=True)
    make = sub.add_parser("pack")
    for name in ["project", "video", "out"]:
        make.add_argument(name, type=Path)
    get = sub.add_parser("restore")
    for name in ["archive", "folder"]:
        get.add_argument(name, type=Path)
    get.add_argument(
        "--sources", type=Path, help="approved originals folder for hash matching"
    )
    get.add_argument(
        "--strict-env",
        action="store_true",
        help="require the original rendering environment",
    )
    a = ap.parse_args()
    data = (
        pack(a.project, a.video, a.out)
        if a.task == "pack"
        else restore(a.archive, a.folder, a.sources, a.strict_env)
    )
    print(json.dumps(data, indent=2, ensure_ascii=False))
