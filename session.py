"""Restore an explicitly trusted Git revision for one private job."""

import argparse, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path

FILES = [
    ".gitignore",
    "AGENTS.md",
    "README.md",
    "preset.json",
    "requirements.txt",
    "start.py",
    "reel.py",
    "verify.py",
    "test_render.py",
    "session.py",
    "agent.py",
    "pack.py",
    "storyboard.py",
    "continuity.py",
    "scope.py",
    "provenance.py",
    "workflow.py",
    "quality.py",
    "handoff.py",
    "preferences.py",
]


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], env=dict(os.environ, GIT_TERMINAL_PROMPT="0")
    )


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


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
            not old
            or old["commit"] != rev
            or not all(
                (dest / f).is_file() and sha(dest / f) == old["files"].get(f)
                for f in FILES + ["release.json"]
            )
            or any(
                x.name not in FILES + ["__pycache__", "release.json"]
                for x in dest.iterdir()
            )
        ):
            if not pin:
                sys.exit("Local code changed. Restore using the trusted --pin.")
            dest = engines / (rev + "-" + os.urandom(6).hex())
        else:
            print(dest)
            return
    with tempfile.TemporaryDirectory(dir=engines) as tmp:
        base = Path(tmp)
        git(base, "init", "-q")
        git(base, "fetch", "--quiet", "--no-tags", "--depth=1", "--", repo, rev)
        if git(base, "rev-parse", "FETCH_HEAD^{commit}").decode().strip() != rev:
            sys.exit("Wrong commit.")
        stage = base / "release"
        stage.mkdir()
        for name in FILES:
            (stage / name).write_bytes(git(base, "show", rev + ":" + name))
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
            files={f: sha(stage / f) for f in FILES + ["release.json"]},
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
