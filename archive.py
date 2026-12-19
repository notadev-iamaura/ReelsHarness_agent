"""Build a separate review queue for old footage and underperforming edits."""

import argparse
import os
import tempfile
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import discovery as d
from discovery import require
from intake import fresh


def performance(path, projects):
    import analytics

    rows = analytics.load(path)
    results = defaultdict(list)
    for row in analytics.latest(rows):
        if row["project"] not in projects:
            continue
        results[row["project"]].append(
            {
                "platform": row["platform"],
                "post_id": row["post_id"],
                "age_hours": row["age_hours"],
                "views": row["views"],
                "percentile": analytics.percentile(row, rows),
                "peers": len(analytics.peers(row, rows)),
            }
        )
    return results


def project_rules(links, scores):
    """A successful post or remake vetoes reuse across all associated projects."""
    require(
        links.get("schema") == 1 and isinstance(links["projects"], dict), "links schema"
    )
    excluded = links.get("excluded", [])
    require(isinstance(excluded, list), "excluded asset list")
    blocked, low = set(excluded), defaultdict(list)
    for project, value in links["projects"].items():
        ids = value["assets"]
        require(
            isinstance(ids, list)
            and ids
            and all(isinstance(x, str) and x for x in ids),
            "project asset ids",
        )
        samples = scores.get(project, [])
        if (
            value.get("remade")
            or value.get("successful")
            or not samples
            or any(
                x["peers"] < 3 or x["percentile"] is None or x["percentile"] > 25
                for x in samples
            )
        ):
            blocked.update(ids)
        else:
            for uid in ids:
                low[uid].append(project)
    return blocked, low


def build(inventory, out, *, links=None, metrics=None, revisit=(), min_days=30):
    dest = fresh(out)
    require(type(min_days) is int and 1 <= min_days <= 36500, "invalid age")
    require(not metrics or links, "map projects to assets before comparing posts")
    source = d.read(inventory)
    assets = source["pending"]
    require(
        source["schema"] == 1 and all(k == r["id"] for k, r in assets.items()),
        "inventory schema",
    )
    cfg = d.config(inventory.parent)
    seen_path = inventory.parent / "seen.json"
    seen = set(d.read(seen_path)["seen"]) if seen_path.is_file() else set()
    now = d.instant(source["last_run"])
    requested = set(revisit)
    require(requested <= set(assets), "unknown revisit id")
    index = d.read(links) if links else {"schema": 1, "projects": {}}
    scores = performance(metrics, index["projects"]) if metrics else {}
    block, low = project_rules(index, scores)
    veto = set()
    for uid in block.intersection(assets):
        veto.update(d.identity(assets[uid]))
    taken, counts, reasons, pending = set(), Counter(), {}, {}
    order = sorted(assets, key=lambda k: (k not in requested, k not in low, k))
    for uid in order:
        row = assets[uid]
        keys = set(d.identity(row))
        if d.instant(row["captured_at"]) > now - timedelta(days=min_days):
            counts["recent"] += 1
        elif keys & veto:
            counts["protected_or_unscored"] += 1
        elif keys & taken:
            counts["duplicate"] += 1
        elif (row["kind"] == "photo" and not cfg["include_photos"]) or set(
            row.get("tags", [])
        ) & set(cfg["exclude"]):
            counts["excluded"] += 1
        elif keys & seen and uid not in requested and uid not in low:
            counts["seen"] += 1
        else:
            reason = (
                "requested"
                if uid in requested
                else "low_views"
                if uid in low
                else "unreviewed"
            )
            taken.update(keys)
            counts[reason] += 1
            reasons[uid] = dict(
                reason=reason,
                original_metadata=d.digest(row),
                original_added_at=row.get("added_at"),
                evidence={key: scores[key] for key in low.get(uid, [])},
            )
            # Admission to this derived queue can be recent even for old footage.
            pending[uid] = dict(row, added_at=now.isoformat())
    record = dict(
        schema=1,
        last_run=now.isoformat(),
        pending=pending,
        archive={"min_days": min_days, "reasons": reasons},
    )
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp)
        d.save(folder / "policy.json", cfg)
        d.save(folder / "inventory.json", record)
        folder.rename(dest)
    return {
        "inventory": "inventory.json",
        "candidates": len(pending),
        "counts": dict(counts),
    }


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inventory", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--links", type=Path)
    cli.add_argument("--metrics", type=Path)
    cli.add_argument("--revisit", action="append", default=[])
    cli.add_argument("--min-days", type=int, default=30)
    print(d.encode(build(**vars(cli.parse_args()))))


if __name__ == "__main__":
    main()
