"""Build a deterministic, dependency-free bootstrap from the audited source tree."""

import base64
import json
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ("icloud_batch.py", "discovery.py", "discovery.json")


def command():
    data = {name: (ROOT / name).read_text(encoding="utf-8") for name in FILES}
    payload = base64.b64encode(zlib.compress(json.dumps(data).encode(), 9)).decode()
    return (
        'python -u -c "import os,base64,json,zlib,tempfile,pathlib;os.umask(63);'
        "os.chdir(tempfile.mkdtemp());"
        f"d=json.loads(zlib.decompress(base64.b64decode('{payload}')));"
        "[pathlib.Path(k).write_text(v) for k,v in d.items()];"
        "os.execlp('python','python','-u','-B','icloud_batch.py')" + '"'
    )


if __name__ == "__main__":
    print(command())
