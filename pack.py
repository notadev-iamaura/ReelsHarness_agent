"""Save private checkpoint plus reusable, rendered video segments. Excludes raw sources."""

import argparse, json, tempfile, zipfile, hashlib, re
from pathlib import Path
from agent import load, read, ENGINE
from reel import sha, digest, check, validate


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


def restore(archive, folder):
    check(not folder.exists(), "restore to a new directory")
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
        with tempfile.TemporaryDirectory(dir=folder.parent) as d:
            base = Path(d) / "job"
            (base / ".cache").mkdir(parents=True)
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
            check(
                digest(p) == read(base / "render.report.json")["project"],
                "wrong project",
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
    a = ap.parse_args()
    data = (
        pack(a.project, a.video, a.out)
        if a.task == "pack"
        else restore(a.archive, a.folder)
    )
    print(json.dumps(data, indent=2, ensure_ascii=False))
