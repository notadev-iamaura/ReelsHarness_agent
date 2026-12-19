"""Restore an explicitly reviewed engine and its matching editing skill."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import skill_runtime as runtime

FILES = runtime.BASE + runtime.V2 + [runtime.MANIFEST]


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], env=dict(os.environ, GIT_TERMINAL_PROMPT="0")
    )


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def intact(folder, files):
    actual = set()
    for p in folder.rglob("*"):
        if p.is_symlink():
            return False
        if p.is_file() and "__pycache__" not in p.parts:
            actual.add(p.relative_to(folder).as_posix())
    return (
        actual == set(files)
        and set(files) <= set(FILES + ["release.json"])
        and {"reel.py", "test_render.py", "release.json"} <= set(files)
        and all(sha(folder / name) == files[name] for name in actual)
    )


def sync(repo, job, pin):
    job = job.resolve()
    job.mkdir(parents=True, exist_ok=True)
    lock = job / "engine.lock.json"
    old = json.loads(lock.read_text()) if lock.exists() else {}
    rev = pin or old.get("commit", "")
    if not re.fullmatch("[0-9a-f]{40}", rev):
        sys.exit("First use requires a reviewed full commit SHA via --pin.")
    if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", repo):
        src = Path(repo).resolve(strict=True)
        if job == src or job.is_relative_to(src):
            sys.exit("Keep private jobs outside the source tree.")
        repo = str(src)
    if old and old["origin"] != repo:
        sys.exit("Origin changed. Use a new job directory.")
    engines = job / ".engines"
    engines.mkdir(exist_ok=True)
    dest = engines / rev
    if old.get("commit") == rev and re.fullmatch(
        rev + "(-[0-9a-f]{12})?", old.get("directory", "")
    ):
        dest = engines / old["directory"]
    if dest.exists():
        if (
            old.get("commit") == rev
            and not dest.is_symlink()
            and intact(dest, old["files"])
        ):
            print(dest)
            return
        if not pin:
            sys.exit("Local code changed. Restore using the trusted --pin.")
        dest = engines / (rev + "-" + os.urandom(6).hex())
    with tempfile.TemporaryDirectory(dir=engines) as tmp:
        base = Path(tmp)
        git(base, "init", "-q")
        git(base, "fetch", "--quiet", "--no-tags", "--depth=1", "--", repo, rev)
        if git(base, "rev-parse", "FETCH_HEAD^{commit}").decode().strip() != rev:
            sys.exit("Wrong commit.")
        stage = base / "release"
        stage.mkdir()
        available = set(
            git(base, "ls-tree", "-r", "--name-only", rev).decode().splitlines()
        )
        if runtime.MANIFEST in available:
            spec = json.loads(git(base, "show", rev + ":" + runtime.MANIFEST))
            names = set(spec["files"])
            if (
                spec.get("engine_api") != spec.get("skill_api")
                or spec.get("engine_api") != runtime.API
                or spec.get("format") != 1
                or not set(runtime.BASE) <= names
                or not names <= set(FILES)
            ):
                sys.exit("Review matching skill and engine before upgrade.")
            names.add(runtime.MANIFEST)
        else:
            # Pre-manifest projects, including the initial release without boards.
            names = set(runtime.BASE + runtime.V2) & available
            spec = None
        for name in sorted(names):
            dst = stage / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(git(base, "show", rev + ":" + name))
        if spec and any(sha(stage / k) != h for k, h in spec["files"].items()):
            sys.exit("Release integrity check failed.")
        (stage / "release.json").write_text(
            json.dumps({"commit": rev, "engine": sha(stage / "reel.py")})
        )
        subprocess.run(
            [sys.executable, "-B", "test_render.py"],
            cwd=stage,
            check=True,
            stdout=sys.stderr,
        )
        new = dict(
            directory=dest.name,
            origin=repo,
            commit=rev,
            files={f: sha(stage / f) for f in sorted(names | {"release.json"})},
            api=spec["skill_api"] if spec else 1,
        )
        temp = base / "lock"
        temp.write_text(json.dumps(new, indent=2))
        stage.rename(dest)
        temp.replace(lock)
        print(dest)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("repo")
    cli.add_argument("job", type=Path)
    cli.add_argument("--pin")
    a = cli.parse_args()
    sync(a.repo, a.job, a.pin)
