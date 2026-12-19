"""Create a new project from local videos and an existing visual preset."""

import json
import sys
from pathlib import Path
from reel import check, srcinfo, validate


def create(out, media):
    root = out.resolve().parent
    check(
        not out.exists() and out.suffix == ".json" and media,
        "use a new .json and at least one input",
    )
    preset = json.loads(
        Path(__file__).with_name("preset.json").read_text(encoding="utf8")
    )
    p = {
        "schema": 1,
        "title": out.stem,
        "style": preset["style"],
        "sources": {},
        "clips": [],
        "voice_filter": False,
    }
    for i, m in enumerate(media, 1):
        path = Path(m).resolve()
        name = f"src{i:02}"
        rel = path.relative_to(root)
        inf = srcinfo(path)
        w, h = inf["width"], inf["height"]
        p["sources"][name] = dict(file=str(rel), sha256=inf["sha256"])
        camera = [w / 2, h / 2, w]
        p["clips"].append(
            dict(
                id=f"cut{i:02}",
                source=name,
                start=0,
                end=inf["duration"],
                gain=0,
                anchor=0.5,
                camera=[camera, camera],
                cues=[],
            )
        )
    validate(p, root)
    out.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    create(Path(sys.argv[1]), sys.argv[2:])
