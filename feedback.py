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
import preferences
import quality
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
                db.execute("""CREATE TABLE IF NOT EXISTS examples (
                    id TEXT PRIMARY KEY, created_at TEXT, body TEXT)""")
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
    for e in edits:
        if e["cue"] is not None:
            c = agent.lookup(before["clips"], e["clip"])
            e["cue_style"] = agent.lookup(c["cues"], e["cue"])["style"]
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


def candidates(path):
    """Recompute support from active edits, never from a prior recommendation."""
    groups = {}
    for row in records(path, scope="preference", include_cancelled=True):
        profile = row["profile"]
        if profile not in preferences.PROFILES:
            continue
        for e in row["edits"]:
            if e.get("cue_style") != "line":
                continue
            key = {
                "position": "baseline",
                "size": "diary_size" if profile == "family" else "size",
                "color": "text",
            }.get(e["field"])
            value = e["after"]
            if not key or (key == "baseline" and not 0.5 <= value <= 0.79):
                continue
            if key == "text":
                value = value.upper()
            choices = groups.setdefault((profile, key), {})
            votes = choices.setdefault(value, {})
            votes[row["id"]] = {
                k: row[k] for k in ("id", "project", "parent", "reason", "cancelled_at")
            }
    result = []
    for (profile, key), choices in groups.items():
        active = {
            v
            for v, votes in choices.items()
            if any(not r["cancelled_at"] for r in votes.values())
        }
        for value, votes in choices.items():
            current = [r for r in votes.values() if not r["cancelled_at"]]
            count = min(len({r[k] for r in current}) for k in ("project", "parent"))
            state = (
                "cancelled"
                if not count
                else "conflict"
                if len(active) > 1
                else "ready"
                if count >= 2
                else "insufficient"
            )
            result.append(
                dict(
                    id=digest([profile, key, value, sorted(r["id"] for r in current)]),
                    profile=profile,
                    key=key,
                    value=value,
                    projects=count,
                    status=state,
                    evidence=list(votes.values()),
                )
            )
    return result


def approve(path, identity, settings, out):
    """An explicit decision creates a separate profile. Do not edit source settings."""
    choice = next((c for c in candidates(path) if c["id"] == identity), None)
    check(
        choice and choice["status"] == "ready",
        "candidate stale, conflicting, or insufficient",
    )
    for profile in preferences.PROFILES:
        preferences.settings(settings, profile)
    p = agent.read(settings)
    p.setdefault(choice["profile"], {})[choice["key"]] = choice["value"]
    check(
        out.suffix == ".json"
        and not out.resolve().is_relative_to(Path(__file__).resolve().parent),
        "use private JSON",
    )
    content = json.dumps(p, allow_nan=False, ensure_ascii=False, indent=2)
    with os.fdopen(
        os.open(out, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "w", encoding="utf8"
    ) as f:
        f.write(content)
    return dict(
        approved=identity,
        profile=choice["profile"],
        key=choice["key"],
        value=choice["value"],
        settings=digest(p),
    )


def remember(path, base, video, qa, reason, tags, metrics=None):
    check(
        reason.strip() and tags and all(t.strip() for t in tags),
        "missing rationale or tags",
    )
    p = agent.load(base)
    result = agent.read(qa)
    ids = quality.identity(base, video)
    check(
        result["passed"] is True
        and result["technical"]["passed"] is True
        and result["content"]["passed"] is True
        and all(result[k] == v for k, v in ids.items()),
        "QA not approved for this render",
    )
    report = agent.read(video.with_suffix(".report.json"))
    check(
        digest(report) == result["technical"]["report_sha256"]
        and report["sha256"] == ids["sha256"]
        and report["project"] == ids["project"]
        and report["clean"] is False,
        "render report mismatch",
    )
    review = dict(
        ids,
        **{
            k: result["content"][k]
            for k in ("editor", "reviewer", "evidence", "checks", "scores", "decision")
        },
    )
    checked = quality.content(review, ids)
    check(
        checked["passed"]
        and checked["review_sha256"] == result["content"]["review_sha256"],
        "review mismatch",
    )
    observations = []
    if metrics:
        import analytics

        observations = [
            {
                k: r[k]
                for k in ("platform", "post_id", "observed_at", "age_hours", "views")
            }
            for r in analytics.latest(analytics.load(metrics))
            if r["project"] == ids["project"] and r["sha256"] == ids["sha256"]
        ]
        check(observations, "no matching published result")
    beats = {b["id"]: b for b in p.get("planning", {}).get("beats", [])}
    sequence = []
    for c, t in zip(p["clips"], agent.timeline(p), strict=True):
        beat = beats.get(c.get("beat_id"), {})
        movement = (
            "reaction"
            if c.get("reaction")
            else "settle"
            if c.get("settle")
            else "static"
            if c["camera"][0] == c["camera"][1]
            else "pan"
        )
        sequence.append(
            dict(
                clip=c["id"],
                at=t["at"],
                scene=beat.get("label"),
                action=beat.get("action"),
                camera=c["camera"],
                movement=movement,
                subtitles=[
                    dict(style=q["style"], start=q["start"], end=q["end"])
                    for q in c["cues"]
                ],
            )
        )
    data = dict(
        **ids,
        profile=p["style"].get("profile", "default"),
        tags=tags,
        reason=reason,
        scores=checked["scores"],
        sequence=sequence,
        observations=observations,
    )
    identity = digest(data)
    with database(path, create=True) as db:
        cursor = db.execute(
            "INSERT OR IGNORE INTO examples VALUES(?,?,?)",
            (identity, now(), json.dumps(data, ensure_ascii=False, allow_nan=False)),
        )
    return dict(id=identity, created=cursor.rowcount == 1)


def search(path, term, profile=None):
    terms = term.casefold().split()
    check(terms, "supply search terms")
    found = []
    with database(path) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='examples'"
        ).fetchone():
            return found
        for r in db.execute("SELECT * FROM examples ORDER BY created_at DESC"):
            data = json.loads(r["body"])
            check(digest(data) == r["id"], "reference changed")
            if (not profile or profile == data["profile"]) and all(
                w in r["body"].casefold() for w in terms
            ):
                found.append(dict(id=r["id"], **data))
            if len(found) >= 20:
                break
    return found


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
    for task in ("candidates", "approve", "remember", "search"):
        cmd = sub.add_parser(task)
        cmd.add_argument("database", type=Path)
        if task == "approve":
            cmd.add_argument("id")
            cmd.add_argument("--settings", type=Path, required=True)
            cmd.add_argument("--out", type=Path, required=True)
        if task == "remember":
            for field in ("base", "video", "qa"):
                cmd.add_argument(field, type=Path)
            cmd.add_argument("--reason", required=True)
            cmd.add_argument("--tags", nargs="+", required=True)
            cmd.add_argument("--analytics", type=Path)
        if task == "search":
            cmd.add_argument("term")
            cmd.add_argument("--profile")
    a = parser.parse_args()
    try:
        if a.action == "add":
            result = add(
                a.database, a.base, a.child, a.reason, a.scope or "once", a.project
            )
        elif a.action == "list":
            result = records(a.database, a.project, a.scope, a.all)
        elif a.action == "cancel":
            result = cancel(a.database, a.id)
        elif a.action == "candidates":
            result = candidates(a.database)
        elif a.action == "approve":
            result = approve(a.database, a.id, a.settings, a.out)
        elif a.action == "remember":
            result = remember(
                a.database, a.base, a.video, a.qa, a.reason, a.tags, a.analytics
            )
        else:
            result = search(a.database, a.term, a.profile)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
