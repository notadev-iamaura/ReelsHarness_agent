"""Private local reference index. Stores aggregate measurements and controlled labels only."""

import argparse
import heapq
import json
import math
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path

import reference

STYLES = (
    "natural",
    "comedy",
    "emotional",
    "homecam",
    "experience",
    "travel",
    "information",
)
TAGS = set(reference.TYPES).union(*reference.TYPES.values())
APP_ID = 0x52454631
SCHEMA = """CREATE TABLE refs(
 source_sha256 TEXT PRIMARY KEY, type TEXT NOT NULL, tags TEXT NOT NULL,
 duration REAL NOT NULL, sample_fps INTEGER NOT NULL, shot_count INTEGER NOT NULL,
 mean_shot_seconds REAL NOT NULL, motion REAL, silence_fraction REAL, first_hook REAL
) WITHOUT ROWID"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, low=0, high=math.inf):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def _identity(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
        "use a regular, unlinked database file",
    )
    if hasattr(os, "geteuid"):
        require(
            info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "database must be private to its owner",
        )
    return info.st_dev, info.st_ino


def _verify(conn):
    require(
        conn.execute("PRAGMA application_id").fetchone()[0] == APP_ID
        and conn.execute("PRAGMA user_version").fetchone()[0] == 1
        and conn.execute("SELECT sql FROM sqlite_schema").fetchall() == [(SCHEMA,)],
        "not a compatible reference database",
    )


@contextmanager
def _open(path, action):
    path = Path(path).absolute()
    if action == "init":
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    identity = _identity(path)
    mode = "ro" if action == "query" else "rw"
    uri = path.as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        require(_identity(path) == identity, "database changed while opening")
        if action == "init":
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(SCHEMA)
            conn.execute(f"PRAGMA application_id={APP_ID}")
            conn.execute("PRAGMA user_version=1")
        else:
            conn.execute("BEGIN IMMEDIATE" if action == "add" else "BEGIN")
        _verify(conn)
        conn.row_factory = sqlite3.Row
        yield conn


def init(db):
    with _open(db, "init"):
        return {"created": True, "schema": 1}


def labels(tags):
    items = set(tags.split(",")) if tags else set()
    require(items <= TAGS, "unknown tag, see --help")
    return items


def summary(data):
    """Strictly project reference v1 reports to non-text attributes."""
    fields = {
        "schema",
        "source_sha256",
        "duration",
        "sample_fps",
        "mean_shot_seconds",
        "shots",
        "silences",
        "events",
    }
    require(
        isinstance(data, dict)
        and set(data) == fields
        and type(data["schema"]) is int
        and data["schema"] == 1,
        "expected reference.json v1",
    )
    key, seconds, fps = data["source_sha256"], data["duration"], data["sample_fps"]
    require(
        isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key),
        "invalid source identifier",
    )
    require(
        number(seconds) and seconds > 0 and type(fps) is int and 1 <= fps <= 30,
        "invalid video duration or sampling rate",
    )
    shots = data["shots"]
    require(isinstance(shots, list) and shots, "missing shots")
    require(
        number(data["mean_shot_seconds"])
        and abs(data["mean_shot_seconds"] - seconds / len(shots)) <= 0.0001,
        "wrong mean shot length",
    )
    end = weight = motion = 0
    for shot in shots:
        require(
            isinstance(shot, dict)
            and set(shot)
            == {"start", "end", "duration", "color", "motion", "zoom", "zoom_coverage"},
            "invalid shot fields",
        )
        require(
            number(shot["start"])
            and shot["start"] == end
            and number(shot["end"], 0, seconds)
            and shot["end"] > end
            and number(shot["duration"])
            and abs(shot["end"] - end - shot["duration"]) <= 0.00011,
            "non-contiguous shot times",
        )
        require(
            isinstance(shot["color"], str)
            and re.fullmatch("#[A-Fa-f0-9]{6}", shot["color"])
            and number(shot["zoom_coverage"], 0, 1)
            and (shot["zoom"] is None or number(shot["zoom"], 0.0001, 150)),
            "invalid shot measurements",
        )
        if shot["motion"] is not None:
            require(number(shot["motion"], 0, 1), "invalid motion")
            weight += shot["end"] - end
            motion += (shot["end"] - end) * shot["motion"]
        end = shot["end"]
    require(end == seconds, "shot list does not cover full video")
    quiet = data["silences"]
    end = total = 0
    if quiet is not None:
        require(isinstance(quiet, list), "expected silence array or null")
        for s in quiet:
            require(
                isinstance(s, dict)
                and set(s) == {"start", "end"}
                and number(s["start"], end)
                and number(s["end"], 0, seconds)
                and s["start"] < s["end"],
                "invalid silence interval",
            )
            total += s["end"] - s["start"]
            end = s["end"]
    events = reference.observations(data["events"], seconds)
    tags = {e[k] for e in events for k in e if k in ("kind", "type")}
    return {
        "source_sha256": key,
        "duration": seconds,
        "sample_fps": fps,
        "shot_count": len(shots),
        "mean_shot_seconds": data["mean_shot_seconds"],
        "motion": round(motion / weight, 6) if weight else None,
        "silence_fraction": round(total / seconds, 6) if quiet is not None else None,
        "first_hook": next((e["start"] for e in events if e["kind"] == "hook"), None),
        "tags": sorted(tags),
    }


def add(db, data, style, tags=""):
    require(style in STYLES, "unknown reference type")
    row = summary(data)
    row["type"] = style
    row["tags"] = ",".join(sorted(labels(tags).union(row["tags"])))
    with _open(db, "add") as conn:
        inserted = conn.execute(
            """INSERT INTO refs VALUES (:source_sha256,:type,:tags,:duration,:sample_fps,
            :shot_count,:mean_shot_seconds,:motion,:silence_fraction,:first_hook)
            ON CONFLICT(source_sha256) DO NOTHING""",
            row,
        ).rowcount
    return {"source_sha256": row["source_sha256"], "created": bool(inserted)}


def _compare(candidate, target):
    """Distance is a weighted mean of bounded differences over comparable measurements."""
    total = norm = 0
    delta = {}
    for key, weight in (
        ("duration", 2),
        ("mean_shot_seconds", 3),
        ("motion", 1),
        ("silence_fraction", 1),
        ("first_hook", 1),
    ):
        a, b = candidate[key], target[key]
        if (
            a is None
            or b is None
            or (key == "motion" and candidate["sample_fps"] != target["sample_fps"])
        ):
            continue
        delta[key] = round(a - b, 6)
        denom = 1 if key == "silence_fraction" else max(a, b, 1e-6)
        total += weight * abs(a - b) / denom
        norm += weight
    return {"distance": round(total / norm, 6), "delta": delta}


def search(
    db, *, style=None, tags="", min_seconds=0, max_seconds=None, limit=5, target=None
):
    require(style is None or style in STYLES, "unknown reference type")
    require(
        number(min_seconds)
        and (max_seconds is None or number(max_seconds, min_seconds)),
        "invalid duration range",
    )
    require(type(limit) is int and 1 <= limit <= 100, "limit must be 1–100")
    query = summary(target) if target is not None else None
    params = [min_seconds, max_seconds if max_seconds is not None else math.inf]
    sql = "SELECT * FROM refs WHERE duration BETWEEN ? AND ?"
    if style:
        sql += " AND type=?"
        params.append(style)
    for tag in sorted(labels(tags)):
        sql += " AND instr(',' || tags || ',', ?) > 0"
        params.append("," + tag + ",")
    if query:
        sql += " AND source_sha256!=?"
        params.append(query["source_sha256"])

    def results(conn):
        for record in conn.execute(sql, params):
            row = dict(record)
            row["tags"] = sorted(labels(row["tags"]))
            if query:
                row.update(_compare(row, query))
            yield row

    with _open(db, "query") as conn:
        return heapq.nsmallest(
            limit,
            results(conn),
            key=lambda x: (x.get("distance", 0), x["source_sha256"]),
        )


def main():
    cli = argparse.ArgumentParser(
        description=__doc__, epilog="Tags: " + ", ".join(sorted(TAGS))
    )
    sub = cli.add_subparsers(dest="command", required=True)
    for name in ("init", "add", "search", "recommend"):
        p = sub.add_parser(name)
        p.add_argument("db", type=Path)
        if name in ("add", "recommend"):
            p.add_argument(
                "report", type=Path, help="A local reference.json from reference.py"
            )
        if name != "init":
            p.add_argument(
                "--type", dest="style", choices=STYLES, required=name == "add"
            )
            p.add_argument(
                "--tags", default="", help="Comma-separated labels, all must match"
            )
        if name in ("search", "recommend"):
            p.add_argument("--min-seconds", type=float, default=0)
            p.add_argument("--max-seconds", type=float)
            p.add_argument("--limit", type=int, default=5)
    opts = vars(cli.parse_args())
    command = opts.pop("command")
    path = opts.pop("report", None)
    try:
        if path:
            report = json.loads(path.read_text(encoding="utf8"))
            require(isinstance(report, dict), "expected reference.json v1")
        if command == "init":
            result = init(**opts)
        elif command == "add":
            result = add(data=report, **opts)
        else:
            result = search(target=report if path else None, **opts)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except FileExistsError:
        cli.error("database already exists, choose another path")
    except (OSError, sqlite3.Error):
        cli.error("check database access, format and report location")
    except (TypeError, ValueError, OverflowError) as exc:
        cli.error(
            str(exc)
            if type(exc) in (TypeError, ValueError)
            else "invalid reference document"
        )


if __name__ == "__main__":
    main()
