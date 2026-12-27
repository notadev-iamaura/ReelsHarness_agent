"""Resolve a reviewed skill and its engine from one release, with lazy references."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = ".agents/skills/edit-reels"
API = 2
ROUTES = {
    "copy": ["growth"],
    "analysis": ["growth"],
    "planning": ["planning", "story"],
    "new": ["planning", "story", "editing", "design", "review"],
    "direct": ["editing", "design", "review"],
    "revision": ["revision", "review"],
    "discovery": ["discovery", "story"],
    "recovery": ["review"],
    "feedback": ["feedback"],
}

BASE = [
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
]
V2 = [
    "motion.py",
    "reference.py",
    "refdb.py",
    "hf_bridge.py",
    "design.py",
    "typography.py",
    "story.py",
    "continuity.py",
    "scope.py",
    "provenance.py",
    "workflow.py",
    "quality.py",
    "handoff.py",
    "preferences.py",
    "skill_runtime.py",
    "agent_models.py",
    "feedback.py",
    "analytics.py",
    "archive.py",
    "ANALYTICS.md",
    "IMPLEMENTATION.md",
    "direction.py",
    "dispatch.py",
    "recovery.py",
    "intake.py",
    "discovery.py",
    "discovery.json",
    "discovery-requirements.txt",
    "QUALITY.md",
    "WORKFLOW.md",
    "DISCOVERY.md",
    "DIRECTION.md",
    "RECOVERY.md",
    "MEMORY.md",
    ".codex/config.toml",
    *[
        f".codex/agents/{r}.toml"
        for r in ("analyst", "editor", "file_manager", "growth", "reviewer", "scout")
    ],
    f"{SKILL}/SKILL.md",
    f"{SKILL}/agents/openai.yaml",
    *[
        f"{SKILL}/references/{ref}.md"
        for ref in sorted({x for refs in ROUTES.values() for x in refs})
    ],
]
MANIFEST = "compatibility.json"


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(root):
    return {
        "engine_api": API,
        "skill_api": API,
        "format": 1,
        "files": {p: hash_file(root / p) for p in sorted(BASE + V2)},
    }


def verify(root=ROOT):
    data = json.loads((root / MANIFEST).read_text(encoding="utf8"))
    if data != build(root):
        raise ValueError("skill/engine release mismatch, use the matching version")
    return data


def route(task, root=ROOT):
    # Loading a text-only skill should not require media tools or a job.
    base = root / SKILL / "references"
    return {
        key: (base / (key + ".md")).read_text(encoding="utf8") for key in ROUTES[task]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["build", "check", *ROUTES])
    args = parser.parse_args()
    if args.mode == "build":
        (ROOT / MANIFEST).write_text(
            json.dumps(build(ROOT), indent=2) + "\n", encoding="utf8"
        )
    elif args.mode == "check":
        print(
            json.dumps({"verified": True, "files": len(verify()["files"]), "api": API})
        )
    else:
        print(json.dumps(route(args.mode), ensure_ascii=False))
