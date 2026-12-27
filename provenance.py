"""Path-free rendering environment fingerprint for cache isolation and restore."""

import hashlib
import json
import platform
import shutil
import struct
import subprocess
from functools import lru_cache
from importlib import metadata
from pathlib import Path

FONTS = (
    "NotoSansCJK-Bold.ttc",
    "NotoSansCJK-Regular.ttc",
    "NotoSerifCJK-Bold.ttc",
    "NotoSerifCJK-Regular.ttc",
    "FamilyHand.ttf",
)
PACKAGES = ("numpy", "opencv-python-headless", "pillow")


def fingerprint(data):
    content = {k: v for k, v in data.items() if k != "fingerprint"}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _font_revision(handle):
    # Read only the SFNT directory and head.fontRevision (16.16 fixed).
    handle.seek(0)
    if handle.read(4) == b"ttcf":
        handle.seek(8)
        (count,) = struct.unpack(">I", handle.read(4))
        if count > 1:
            handle.seek(4, 1)  # Korean face used by the renderer
        (offset,) = struct.unpack(">I", handle.read(4))
        handle.seek(offset + 4)
    (tables,) = struct.unpack(">H", handle.read(2))
    handle.seek(6, 1)
    for _ in range(min(tables, 256)):
        tag, _, offset, _ = struct.unpack(">4sIII", handle.read(16))
        if tag == b"head":
            handle.seek(offset + 4)
            (revision,) = struct.unpack(">i", handle.read(4))
            return f"{revision / 65536:.5f}"
    return None


@lru_cache(maxsize=32)
def _info(path, tool, identity):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
        if not tool:
            try:
                version = _font_revision(f)
            except (OSError, struct.error):
                version = None
    if tool:
        lines = subprocess.check_output(
            [str(path), "-version"], timeout=10
        ).splitlines()
        version = lines[0].decode(errors="replace").split()[2]
        # Executables may dynamically link different libav* builds.
        libs = [line for line in lines if line.startswith(b"lib")]
        return dict(
            version=version,
            sha256=digest,
            librariesSha256=hashlib.sha256(b"\n".join(libs)).hexdigest(),
        )
    return {"version": version, "sha256": digest}


def _file(path, tool=False):
    if not path or not Path(path).is_file():
        return None
    path = Path(path).resolve()
    s = path.stat()
    return _info(
        path, tool, (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    ).copy()


@lru_cache(maxsize=8)
def _package(name):
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return None
    # The wheel RECORD indexes individual file hashes. No environment paths
    # or full package inventories need to be copied into a private ZIP.
    record = dist.read_text("RECORD")
    return dict(
        version=dist.version,
        recordSha256=hashlib.sha256(record.encode()).hexdigest() if record else None,
    )


def environment(font_dir):
    data = {
        "schema": 1,
        "python": platform.python_version(),
        "system": platform.system(),
        "arch": platform.machine(),
        "tools": {
            name: _file(shutil.which(name), True) for name in ("ffmpeg", "ffprobe")
        },
        "fonts": {name: _file(Path(font_dir) / name) for name in FONTS},
        "packages": {name: dict(_package(name) or {}) for name in PACKAGES},
        "requirements": _requirements(),
    }
    return dict(data, fingerprint=fingerprint(data))


@lru_cache(maxsize=1)
def _requirements():
    spec = Path(__file__).with_name("requirements.txt")
    return hashlib.sha256(spec.read_bytes()).hexdigest() if spec.is_file() else None


def compare(expected, font_dir):
    if expected is None:
        return ["unrecorded"]
    if expected.get("fingerprint") != fingerprint(expected):
        raise ValueError("invalid environment fingerprint")
    current = environment(font_dir)
    return sorted(
        k
        for k in current.keys() | expected.keys()
        if k != "fingerprint" and current.get(k) != expected.get(k)
    )
