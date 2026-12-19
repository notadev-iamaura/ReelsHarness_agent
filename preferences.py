"""Apply a private, versioned style overlay to a new project, never to a revision."""

import argparse
import copy
import json
import re
from pathlib import Path
from reel import check, validate

PROFILES = {"family", "commercial"}


def settings(path, profile):
    data = json.loads(path.read_text(encoding="utf8")) if path else {"schema": 1}
    check(
        data.get("schema") == 1 and set(data) <= PROFILES | {"schema"},
        "unknown settings",
    )
    cfg = data.get(profile, {})
    check(
        isinstance(cfg, dict)
        and set(cfg)
        <= {
            "labels",
            "diary_size",
            "baseline",
            "text",
            "accent",
            "size",
            "tags",
            "instructions",
        },
        "unknown preference",
    )
    labels = cfg.get("labels", {})
    check(isinstance(labels, dict) and all(k.strip() for k in labels), "invalid label")
    for color in [*labels.values(), *(cfg[k] for k in ["text", "accent"] if k in cfg)]:
        check(
            isinstance(color, str) and re.fullmatch("#[A-Fa-f0-9]{6}", color),
            "invalid color",
        )
    for k in ("tags", "instructions"):
        check(
            isinstance(cfg.get(k, []), list)
            and all(isinstance(s, str) and s.strip() for s in cfg.get(k, [])),
            "invalid metadata",
        )
    return cfg


def apply(p, profile, cfg):
    check(profile in PROFILES and "_checkpoint" not in p, "use an unsaved project")
    job = copy.deepcopy(p)
    style = job["style"]
    style.update(
        {k: v for k, v in cfg.items() if k not in ("labels", "tags", "instructions")}
    )
    style["labels"].update(cfg.get("labels", {}))
    style["profile"] = profile
    if profile == "family":
        style["variant"] = "diary"
        job["dialogue_policy"] = {"labels": "all"}
        for clip in job["clips"]:
            for cue in clip["cues"]:
                if cue["style"] in ("line", "lyric", "focus") and cue.get("speaker"):
                    cue["show_label"] = True
    else:
        style.pop("variant", None)
        job.pop("dialogue_policy", None)
    return job


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("profile", choices=sorted(PROFILES))
    cmd.add_argument("--settings", type=Path)
    cmd.add_argument("--project", type=Path)
    cmd.add_argument("--out", type=Path)
    a = cmd.parse_args()
    cfg = settings(a.settings, a.profile)
    if a.project or a.out:
        check(
            a.project
            and a.out
            and a.project.resolve().parent == a.out.resolve().parent
            and a.out.suffix == ".json",
            "use a fresh JSON in the same folder",
        )
        job = apply(json.loads(a.project.read_text(encoding="utf8")), a.profile, cfg)
        validate(job, a.out.resolve().parent)
        with a.out.open("x", encoding="utf8") as out:
            json.dump(job, out, ensure_ascii=False, indent=2)
    print(json.dumps(cfg, ensure_ascii=False))


if __name__ == "__main__":
    main()
