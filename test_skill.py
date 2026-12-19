"""Exercise routing and refuse mismatched assets, with no network access."""

from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import json
import re
import skill_runtime as rt


def test_skill():
    rt.verify()
    assert set(rt.route("copy")) == {"growth"}
    assert set(rt.route("revision")) == {"revision", "review"}
    root = rt.ROOT
    entry = (root / rt.SKILL / "SKILL.md").read_text()
    for file in re.findall(r"\]\((references/[^)]+)\)", entry):
        assert (root / rt.SKILL / file).is_file()
    with TemporaryDirectory() as tmp:
        target = Path(tmp)
        for name in [*rt.BASE, *rt.V2, rt.MANIFEST]:
            (target / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(root / name, target / name)
        rt.verify(target)
        for name in [rt.MANIFEST, rt.SKILL + "/SKILL.md", "reel.py"]:
            path = target / name
            original = path.read_bytes()
            if name == rt.MANIFEST:
                path.write_text(json.dumps(dict(json.loads(original), skill_api=0)))
            else:
                path.write_bytes(original + b"\n")
            try:
                rt.verify(target)
            except ValueError:
                pass
            else:
                raise AssertionError(name)
            path.write_bytes(original)
    print("PASS lazy skill routes and mismatched skill, API and renderer detection")


if __name__ == "__main__":
    test_skill()
