"""Metadata-only Apple Photos adapter for discovery. No media downloads or publishing."""

import fcntl
import hashlib
import hmac
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import discovery as d

VOLUME = Path("/data")
TIME_FORMAT = "%Y%m%dT%H%M%S%f%z"
KINDS = {"v": "video", "p": "photo", "s": "photo"}
CAPS = (300, 1200)
PIN = "1.36.2"
WHEEL = "42a68a01b0b02b9d8091435f041375b551654c207d3e489a4cf54b15522bca84"


def emit(data):
    print("RH_BATCH " + data, flush=True)


def private(path, kind):
    st = path.lstat()
    d.require(
        kind(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
        "private path required",
    )


def install(tmp):
    req = tmp / "pinned.txt"
    req.write_text(f"icloudpd=={PIN} --hash=sha256:{WHEEL}\n")
    subprocess.run(
        [
            "python",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "install",
            "--no-cache-dir",
            "--no-deps",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            str(req),
        ],
        timeout=180,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    v = subprocess.check_output(
        ["icloudpd", "--version"], stderr=subprocess.DEVNULL, timeout=20
    )
    d.require(v.startswith(("version:" + PIN + ",").encode()), "unexpected version")


def session(tmp):
    source = VOLUME / "icloud"
    private(source, stat.S_ISDIR)
    ident = source / ".account"
    private(ident, stat.S_ISREG)
    user = ident.read_text().strip()
    d.require(
        re.fullmatch(r"[a-zA-Z0-9._+%-]+@[A-Za-z0-9.-]+", user), "invalid account"
    )
    cache = tmp / "session"
    cache.mkdir(mode=0o700)
    copied = 0
    for path in source.iterdir():
        if path.name.startswith("."):
            continue
        private(path, stat.S_ISREG)
        d.require(path.stat().st_size <= 2**22, "bad session")
        if path.stat().st_size:
            copied += 1
        shutil.copyfile(path, cache / path.name)
    d.require(copied, "no session")
    return user


def arguments(user, tmp, cap):
    return [
        "icloudpd",
        "--only-print-filenames",
        "--no-progress-bar",
        "--password-provider",
        "console",
        "--mfa-provider",
        "console",
        "--mfa-no-auto-push",
        "--username",
        user,
        "--cookie-directory",
        str(tmp / "session"),
        "--directory",
        str(tmp / "p"),
        "--video-directory",
        str(tmp / "v"),
        "--screenshot-directory",
        str(tmp / "s"),
        "--recent",
        str(cap),
        "--folder-structure",
        "{:" + TIME_FORMAT + "}",
        "--file-match-policy",
        "name-id7",
        "--skip-live-photos",
        "--ignore-indexing-state",
        "--size",
        "original",
    ]


def parse(out, err, tmp, key, since, now):
    # Only the derived pseudonym is kept. Warnings never become filenames.
    items = {}
    warnings = 0
    rows = 0
    indexing = False
    crossed = False
    prefix = os.fsencode(tmp) + b"/"
    for raw in out.splitlines():
        if not raw.startswith(prefix):
            warnings += 1
            indexing |= b"indexing" in raw.lower()
            continue
        rows += 1
        kind, stamp, name = raw[len(prefix) :].split(b"/", 2)
        kind = kind.decode("ascii")
        d.require(kind in KINDS and name and b"/" not in name, "unexpected format")
        at = datetime.strptime(stamp.decode("ascii"), TIME_FORMAT).astimezone(UTC)
        if at < since:
            crossed = True
        if not since <= at <= now:
            continue
        # name-id7 is truncated. Combine with time and full generated basename.
        uid = hmac.new(
            key, at.isoformat().encode() + b"\0" + name, hashlib.sha256
        ).hexdigest()
        tags = []
        if kind == "s":
            tags.append("screenshot")
        if kind == "v" and re.match(
            rb"(?i)^(?:rpreplay_final|screenrecording[_ -]|screen recording )", name
        ):
            tags.append("screen_recording")
        record = {
            "id": uid,
            "captured_at": at.isoformat(),
            "kind": KINDS[kind],
            "tags": tags,
        }
        if uid in items:
            warnings += 1
        items[uid] = record
    if err.strip():
        warnings += 1
        indexing |= b"indexing" in err.lower()
    return list(items.values()), rows, warnings, indexing, crossed


def query(tmp, user, key, since, now):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp),
        "TMPDIR": str(tmp),
        "LANG": "C.UTF-8",
        "TZ": "UTC",
    }
    for folder in KINDS:
        (tmp / folder).mkdir(mode=0o700)
    for cap in CAPS:
        emit(f"query cap={cap}")
        cmd = arguments(user, tmp, cap)
        with subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            cwd=tmp,
            env=env,
        ) as proc:
            try:
                out, err = proc.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise
            if proc.returncode:
                text = (out + err).lower()
                if b"password" in text or b"two-factor" in text:
                    emit("auth_required")
                elif b"usage:" in text:
                    emit("flag_error")
                raise RuntimeError("query failed")
        d.require(not any(any((tmp / k).iterdir()) for k in KINDS), "unexpected write")
        assets, n, warning, indexing, crossed = parse(out, err, tmp, key, since, now)
        if crossed or n < cap:
            break
    d.require(n or not warning or indexing, "no usable results")
    return assets, warning, indexing, n >= cap and not crossed


def bounds(c, state, now):
    last = d.instant(state["through"]) if state["through"] else None
    return d.window(c, now, last)


def ingest(c, state, now, assets, warning, indexing, capped):
    since = bounds(c, state, now)
    manifest = {
        "from": since.isoformat(),
        "until": now.isoformat(),
        "assets": assets,
        "complete": not (warning or indexing or capped),
    }
    known = [d.identity(r)[0] for r in state["pending"].values()]
    report = d.plan(c, {"through": state["through"], "seen": known}, manifest, now)
    queued = {r["id"] for event in report["events"] for r in event["new"]}
    pending = dict(state["pending"])
    for row in assets:
        if row["id"] in queued:
            pending[row["id"]] = row
    # Collected is distinct from reviewed. No discovery.reviewed side effect.
    new = {
        "schema": 1,
        "last_events": [[a["id"] for a in group["new"]] for group in report["events"]],
        "pending": pending,
        "through": report["until"] if report["covered"] else state["through"],
        "last_run": report["until"],
        "policy_hash": report["policy_hash"],
        "covered": report["covered"],
        "gap": report["gap_before_window"],
    }
    totals = {
        "found": len(assets),
        "new": len(queued),
        "videos": sum(x["kind"] == "video" and x["id"] in queued for x in assets),
        "groups": len(report["events"]),
        "seen": report["counts"].get("seen", 0),
        "excluded": report["counts"].get("excluded", 0),
        "pending": len(pending),
        "partial": int(not report["covered"]),
        "indexing": int(indexing),
        "cap": int(capped),
    }
    return new, totals


def collect(work, tmp, now):
    c = d.config(work)
    target = work / "inventory.json"
    state = (
        d.read(target)
        if target.is_file()
        else {"schema": 1, "pending": {}, "through": None}
    )
    d.require(state["schema"] == 1, "bad schema")
    salt = work / ".id-key"
    if not salt.exists():
        d.require(not target.exists(), "missing key")
        with salt.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(secrets.token_bytes(32))
    private(salt, stat.S_ISREG)
    key = salt.read_bytes()
    d.require(len(key) == 32, "key error")
    user = session(tmp)
    scoped = hmac.new(key, user.lower().encode(), hashlib.sha256).digest()
    assets, warn, index, cap = query(tmp, user, scoped, bounds(c, state, now), now)
    updated, counts = ingest(c, state, now, assets, warn, index, cap)
    d.save(target, updated)
    saved = d.read(target)
    d.require(saved == updated, "readback failed")
    _, replay = ingest(c, saved, now, assets, warn, index, cap)
    d.require(replay["new"] == 0, "replay failed")
    emit(
        "ok "
        + " ".join(f"{k}={v}" for k, v in counts.items())
        + " replay_new=0 downloads=0"
    )


def main():
    os.umask(0o077)
    stage = "volume"
    try:
        d.require(
            os.path.ismount(VOLUME) and not VOLUME.is_symlink(), "volume required"
        )
        work = VOLUME / "discovery"
        work.mkdir(mode=0o700, exist_ok=True)
        private(work, stat.S_ISDIR)
        with (work / ".lock").open("a") as lock, tempfile.TemporaryDirectory() as t:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            tmp = Path(t)
            stage = "package"
            emit("install")
            install(tmp)
            stage = "scan"
            collect(work, tmp, datetime.now(UTC))
        return 0
    except Exception as error:  # noqa: BLE001 - never send exception details to service logs
        emit("blocked stage=" + stage + " type=" + type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
