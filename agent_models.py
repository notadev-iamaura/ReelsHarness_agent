"""Read model preferences from a reviewed checkout. Never starts agents."""
import argparse
import json
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parent / ".codex"
ROLES = ("orchestrator", "scout", "editor", "growth", "reviewer", "analyst", "file_manager")


def profile(role):
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    main = role == "orchestrator"
    path = ROOT / "config.toml" if main else ROOT / "agents" / f"{role}.toml"
    with path.open("rb") as f:
        data = tomllib.load(f)
    if not main and (data["name"] != role or not data["description"].strip()
                     or not data["developer_instructions"].strip()):
        raise ValueError(f"Invalid role: {role}")
    model = data["model"]
    effort = data["model_reasoning_effort"]
    if not model.strip() or not effort.strip():
        raise ValueError(f"Incomplete model configuration: {role}")
    return {"model": model, "reasoning_effort": effort}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", nargs="?", choices=ROLES)
    role = parser.parse_args().role
    print(json.dumps(profile(role) if role else {r: profile(r) for r in ROLES}, indent=2))
