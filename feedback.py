"""Record applied edit requests in a private local ledger, without raw footage."""

import argparse
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

import agent
from continuity import confirm_edits
from reel import check, digest

SCOPES = ("once", "preference")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def database(path, create=False):
    path = Path(path).absolute()
    check(
        not path.is_symlink() and path.suffix == ".sqlite", "use a private .sqlite file"
    )
    path = path.resolve()
    check(
        not path.is_relative_to(Path(__file__).resolve().parent),
        "keep feedback outside the engine",
    )
    if create:
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
    check(
        path.is_file() and not path.stat().st_mode & 0o077,
        "private database required (0600)",
    )
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    try:
        with db:
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS feedback (
                    id TEXT PRIMARY KEY, project TEXT, parent TEXT, revision TEXT,
                    profile TEXT, scope TEXT, reason TEXT, edits TEXT,
                    created_at TEXT, cancelled_at TEXT)""")
                db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS live_revision
                    ON feedback(project,parent,revision) WHERE cancelled_at IS NULL""")
            yield db
    finally:
        db.close()


def changes(base, child):
    before, after = agent.load(base), agent.load(child)
    parent, revision = agent.projectid(before), agent.projectid(after)
    check(
        after["_checkpoint"]["parent"] == parent and parent != revision,
        "mismatched revision",
    )
    edits = after["_checkpoint"]["edits"]
    check(isinstance(edits, list) and edits, "missing edit history")
    replay, seen = copy.deepcopy(before), set()
    for edit in edits:
        check(
            set(edit) == {"clip", "cue", "field", "before", "after"},
            "unexpected edit keys",
        )
        target = edit["clip"], edit["cue"], edit["field"]
        check(target not in seen, "duplicate field")
        seen.add(target)
        clip, cue, field = target
        item = agent.lookup(replay["clips"], clip)
        if cue is not None:
            item = agent.lookup(item["cues"], cue)
        check(
            field in (agent.CUE if cue is not None else agent.VIS | agent.SOUND),
            "unknown field",
        )
        check(
            item.get(field) == edit["before"] != edit["after"],
            "inconsistent edit history",
        )
        agent.sane(field, edit["after"])
        item[field] = edit["after"]
    confirm_edits(replay, edits)
    check(agent.projectid(replay) == revision, "unreported edit")
    return before, parent, revision, edits


def add(path, base, child, reason, scope="once", project=None):
    check(scope in SCOPES and reason.strip(), "supply a reason and valid scope")
    before, parent, revision, edits = changes(base, child)
    if project is None:
        project = digest(sorted(s["sha256"] for s in before["sources"].values()))
    check(isinstance(project, str) and project.strip(), "missing project")
    profile = before["style"].get("profile", "default")
    key = (project, parent, revision)
    encoded = json.dumps(edits, ensure_ascii=False, allow_nan=False)
    with database(path, create=True) as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            """SELECT id,scope,reason FROM feedback
            WHERE project=? AND parent=? AND revision=? AND cancelled_at IS NULL""",
            key,
        ).fetchone()
        if existing:
            check(
                (scope, reason.strip()) == (existing["scope"], existing["reason"]),
                "cancel the previous entry before changing feedback",
            )
            return dict(id=existing["id"], created=False)
        created = now()
        identity = digest([*key, created])
        db.execute(
            "INSERT INTO feedback VALUES (?,?,?,?,?,?,?,?,?,NULL)",
            (identity, *key, profile, scope, reason.strip(), encoded, created),
        )
        return dict(id=identity, created=True)


def records(path, project=None, scope=None, include_cancelled=False):
    check(scope is None or scope in SCOPES, "unknown scope")
    with database(path) as db:
        return [
            dict(row, edits=json.loads(row["edits"]))
            for row in db.execute(
                """
            SELECT * FROM feedback WHERE (? IS NULL OR project=?)
            AND (? IS NULL OR scope=?) AND (? OR cancelled_at IS NULL)
            ORDER BY created_at,id""",
                (project, project, scope, scope, include_cancelled),
            )
        ]


def cancel(path, identity):
    with database(path) as db:
        row = db.execute(
            "UPDATE feedback SET cancelled_at=? WHERE id=? AND cancelled_at IS NULL",
            (now(), identity),
        )
        check(row.rowcount == 1, "record missing or already cancelled")
    return dict(id=identity, cancelled=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for task in ["add", "list", "cancel"]:
        cmd = sub.add_parser(task)
        cmd.add_argument("database", type=Path)
        if task == "cancel":
            cmd.add_argument("id")
            continue
        cmd.add_argument("--project")
        cmd.add_argument("--scope", choices=SCOPES)
        if task == "add":
            cmd.add_argument("base", type=Path)
            cmd.add_argument("child", type=Path)
            cmd.add_argument("--reason", required=True)
        else:
            cmd.add_argument("--all", action="store_true")
    a = parser.parse_args()
    try:
        if a.action == "add":
            result = add(
                a.database, a.base, a.child, a.reason, a.scope or "once", a.project
            )
        elif a.action == "list":
            result = records(a.database, a.project, a.scope, a.all)
        else:
            result = cancel(a.database, a.id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
