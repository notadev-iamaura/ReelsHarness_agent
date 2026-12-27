"""Local export import and matched, descriptive comparisons. No account access."""

import argparse
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
from statistics import median

import agent
from reel import check, digest, sha, FPS, frames


PLATFORMS = ("instagram", "youtube")
ALIASES = {
    "post_id": (
        "게시물 ID",
        "미디어 ID",
        "릴스 ID",
        "동영상 ID",
        "콘텐츠",
        "Post ID",
        "Media ID",
        "Video ID",
        "Video",
        "Content",
        "ID",
    ),
    "observed_at": ("관측시각", "집계시각", "Observation time", "As of"),
    "platform": ("플랫폼",),
    "views": ("조회수", "동영상 조회수", "재생수", "재생 횟수", "Plays", "Video views"),
    "likes": ("좋아요", "좋아요 수"),
    "comments": ("댓글", "댓글 수"),
    "shares": ("공유", "공유 수"),
    "saves": ("저장", "저장 수"),
    "follows": ("팔로우", "팔로우 수"),
    "subscribers": ("구독자", "구독자 수"),
    "reach": ("도달", "도달한 계정", "Accounts reached"),
    "unique_viewers": ("순 시청자수", "순 시청자 수", "Unique viewers", "조회한 사람"),
    "avg_watch_seconds": (
        "평균 시청 시간",
        "평균 시청 시간(초)",
        "평균 시청 지속 시간",
        "Average watch time",
        "Average watch time (seconds)",
        "Average view duration",
    ),
}
METRICS = tuple(k for k in ALIASES if k not in ("post_id", "platform", "observed_at"))


def stamp(text):
    d = datetime.fromisoformat(text.strip())
    check(d.tzinfo is not None, "timestamp needs UTC offset")
    return d.astimezone(timezone.utc)


def elapsed(row):
    return (
        stamp(row["observed_at"]) - stamp(row["published_at"])
    ).total_seconds() / 3600


def key(row):
    return row["platform"], row["post_id"]


def build(rows):
    """Preserve independent observations and reject ambiguous joins or revisions."""
    unique, posts = {}, {}
    for r in rows:
        identity = key(r)
        check(
            r["platform"] in PLATFORMS
            and isinstance(r["post_id"], str)
            and r["post_id"].strip(),
            "invalid post",
        )
        check(
            all(re.fullmatch("[0-9a-f]{64}", r[k]) for k in ("project", "sha256")),
            "bad render ID",
        )
        age = elapsed(r)
        check(age >= 0 and abs(age - r["age_hours"]) < 1e-6, "invalid observation age")
        check(type(r["views"]) is int and r["views"] >= 0, "missing or invalid views")
        for name in METRICS:
            value = r.get(name)
            if value is not None:
                allowed = (float, int) if name == "avg_watch_seconds" else (int,)
                check(
                    type(value) in allowed and math.isfinite(value) and value >= 0,
                    "bad " + name,
                )
        link_fields = (
            r["project"],
            r["sha256"],
            stamp(r["published_at"]),
            r.get("features"),
        )
        check(
            posts.setdefault(identity, link_fields) == link_fields,
            "inconsistent post mapping",
        )
        index = (*identity, stamp(r["observed_at"]))
        check(unique.setdefault(index, r) == r, "conflicting observation")
    data = dict(schema=1, rows=[unique[k] for k in sorted(unique)])
    return dict(data, checksum=digest(data))


def load(path):
    data = agent.read(path)
    check(data == build(data["rows"]), "changed analytics history")
    return data["rows"]


def latest(rows):
    result = {}
    for r in rows:
        if key(r) not in result or r["age_hours"] > result[key(r)]["age_hours"]:
            result[key(r)] = r
    return list(result.values())


def peers(row, rows):
    """One nearest observation per other post within 20%, capped at 24 hours."""
    nearest = {}
    age = row["age_hours"]
    for r in rows:
        if r["platform"] != row["platform"] or key(r) == key(row):
            continue
        gap = abs(r["age_hours"] - age)
        if gap <= min(24, age * 0.2) and (
            key(r) not in nearest or gap < nearest[key(r)][0]
        ):
            nearest[key(r)] = (gap, r)
    return [r for _, r in nearest.values()]


def percentile(row, rows):
    group = peers(row, rows)
    if len(group) < 3:
        return None
    return round(
        100
        * sum(
            (r["views"] < row["views"]) + 0.5 * (r["views"] == row["views"])
            for r in group
        )
        / len(group),
        2,
    )


def edit_features(p):
    """No caption, label, source path or free-form note is copied to the log."""
    marks = []
    kinds = set()
    names = set()
    frame = 0
    for c in p["clips"]:

        def record(event, t):
            marks.append(dict(event=event, at=round(frame / FPS + t, 5)))

        for q in c["cues"]:
            if q["style"] == "title":
                record("title_out", q["end"])
            for span in q.get("spans", []):
                effect = span.get("motion", "reveal")
                kinds.add(effect)
                record(effect, q["start"] + span.get("at", 0))
        for g in c.get("graphics", []):
            names.add(g["kind"])
            record(g["kind"], g["start"])
        for key in ("reaction", "settle"):
            if key in c:
                record(key, c[key]["times"][0])
        for k in c.get("camera_path", []):
            record("keyframe", k[0])
        frame += frames(c)
    return dict(
        design=p["style"].get("design", "legacy"),
        timed_words=bool(kinds),
        graphic_overlay=bool(names),
        spatial_graphics=any(n.endswith("3d") for n in names),
        word_motion=sorted(kinds),
        graphic_kinds=sorted(names),
        events=sorted(marks, key=lambda m: m["at"]),
    )


def retention_events(item, curve):
    """Use surrounding observations, never synthesize intermediate retention."""
    check(
        curve.get("platform") == item["platform"]
        and curve.get("post_id") == item["post_id"]
        and curve.get("sha256") == item["sha256"]
        and stamp(curve["observed_at"]) == stamp(item["observed_at"]),
        "retention must match this upload, version and observation time",
    )
    values = curve["points"]
    check(
        isinstance(values, list) and len(values) >= 2,
        "need at least two retention samples",
    )
    last = -1
    for row in values:
        check(
            isinstance(row, list)
            and len(row) == 2
            and all(
                type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in row
            )
            and last < row[0] <= item["features"]["duration_seconds"],
            "invalid retention points",
        )
        last = row[0]
    from bisect import bisect_left, bisect_right

    times = [r[0] for r in values]
    out = []
    for m in item["features"].get("events", []):
        i = bisect_left(times, m["at"]) - 1
        j = bisect_right(times, m["at"])
        measured = (
            i >= 0
            and j < len(times)
            and m["at"] - times[i] <= 2
            and times[j] - m["at"] <= 2
        )
        out.append(
            dict(
                **m,
                before=values[i] if measured else None,
                after=values[j] if measured else None,
                delta_pp=round(values[j][1] - values[i][1], 4) if measured else None,
            )
        )
    return out


def link(snapshot, video, platform, post_id, published_at, features=None):
    """Bind one published version. Older renders need no execution of old code."""
    p = agent.read(snapshot)
    report = agent.read(video.with_suffix(".report.json"))
    meta = p["_checkpoint"]
    check(
        meta["id"] == agent.projectid(p)
        and report["engine"] == meta["engine"]
        and report["project"] == digest(p)
        and report["sha256"] == sha(video)
        and report["clean"] is False,
        "checkpoint, video and report must agree",
    )
    check(platform in PLATFORMS and post_id.strip(), "missing platform or post ID")
    clips = p["clips"]
    n = sum(frames(c) for c in clips)
    check(
        n > 0 and n == report["frames"] and n / FPS == report["duration"],
        "duration mismatch",
    )
    features = features if features is not None else {}
    check(
        isinstance(features, dict)
        and set(features) <= {"opening", "ending", "theme"}
        and all(
            isinstance(v, str) and 0 < len(v.strip()) <= 120 for v in features.values()
        ),
        "feature tags must be short, nonempty strings",
    )
    features = dict(
        features,
        **edit_features(p),
        cuts=len(clips),
        duration_seconds=n / FPS,
        profile=p["style"].get("profile", "default"),
        title_at_start=any(
            q["style"] == "title" and q["start"] == 0 for q in clips[0]["cues"]
        ),
        motion=any(
            c.get("camera_path")
            or c.get("reaction")
            or c.get("settle")
            or c["camera"][0] != c["camera"][1]
            for c in clips
        ),
    )
    item = dict(
        schema=1,
        platform=platform,
        post_id=post_id.strip(),
        published_at=stamp(published_at).isoformat(),
        project=report["project"],
        revision=meta["id"],
        sha256=report["sha256"],
        features=features,
        project_group=digest(sorted(s["sha256"] for s in p["sources"].values())),
    )
    return dict(item, checksum=digest(item))


def exported(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        if path.suffix.lower() == ".json":
            data = json.load(f)
            if isinstance(data, dict):
                data = data.get("rows", data.get("data", [data]))
            check(
                isinstance(data, list) and all(isinstance(r, dict) for r in data),
                "expected rows of insights",
            )
            return data
        check(path.suffix.lower() == ".csv", "expected an exported CSV or JSON")
        header = f.readline()
        f.seek(0)
        delim = max(",;\t", key=header.count)
        rdr = csv.DictReader(f, delimiter=delim)
        check(
            rdr.fieldnames and len(set(rdr.fieldnames)) == len(rdr.fieldnames),
            "duplicate or missing columns",
        )
        return list(rdr)


def columns(row, mapping):
    check(None not in row, "malformed export row")
    names = {}
    for name, aliases in ALIASES.items():
        if name in mapping:
            found = [mapping[name]] if mapping[name] in row else []
        else:
            keys = {a.replace(" ", "").lower() for a in (name, *aliases)}
            found = [k for k in row if k.strip().replace(" ", "").lower() in keys]
        check(len(found) < 2, "supply explicit mapping for " + name)
        if found:
            names[name] = found[0]
    check(len(names) == len(set(names.values())), "ambiguous column mapping")
    return {name: row[k] for name, k in names.items()}


def metric(k, value):
    s = "" if value is None else str(value).strip()
    if s.lower() in {"", "-", "—", "n/a", "null"}:
        return None
    if k == "avg_watch_seconds":
        if ":" in s:
            parts = s.split(":")
            check(
                len(parts) in (2, 3)
                and parts[0].isdigit()
                and all(0 <= float(x) < 60 for x in parts[1:]),
                "invalid watch duration",
            )
            return sum(float(x) * 60**n for n, x in enumerate(reversed(parts)))
        return float(s.removesuffix("초"))
    check(
        re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", s),
        "expected unrounded integer " + k,
    )
    return int(s.replace(",", ""))


def ingest(export, links, observed_at=None, mapping=None, history=None):
    mapping = mapping or {}
    check(
        isinstance(mapping, dict) and set(mapping) <= set(ALIASES),
        "unknown mapping key",
    )
    records = {}
    for path in links:
        item = agent.read(path)
        check(
            item.pop("checksum") == digest(item) and item.pop("schema") == 1,
            "changed post link",
        )
        check(key(item) not in records, "duplicate post link")
        records[key(item)] = item
    default = next(iter(records))[0] if len({p for p, _ in records}) == 1 else None
    rows = exported(export)
    check(
        all(any(k in r for r in rows) for k in mapping.values()), "mapped column absent"
    )
    added = []
    for raw in rows:
        r = columns(raw, mapping)
        platform = str(r.get("platform") or default or "").strip().lower()
        platform = {"인스타그램": "instagram", "유튜브": "youtube"}.get(
            platform, platform
        )
        check(platform, "specify platform in multi-platform export")
        check(
            "post_id" in r and type(r["post_id"]) in (str, int),
            "post ID column required",
        )
        post = records.get((platform, str(r["post_id"]).strip()))
        if not post:  # Unmapped posts and summary rows never enter comparisons.
            continue
        obs = r.get("observed_at") or observed_at
        check(obs, "supply the time these metrics were observed")
        row = dict(post, observed_at=stamp(obs).isoformat())
        row["age_hours"] = elapsed(row)
        row.update({k: metric(k, r.get(k)) for k in METRICS})
        added.append(row)
    check(added, "no linked posts in export")
    return build((load(history) if history else []) + added), len(rows) - len(added)


def analyze(rows, platform, post_id):
    item = next((r for r in latest(rows) if key(r) == (platform, post_id)), None)
    check(item is not None, "unknown post")
    group = peers(item, rows)
    # Per-view rates are not completion rates. Missing counts stay unavailable.
    ratios = {
        k + "_per_view": item[k] / item["views"]
        if item.get(k) is not None and item["views"]
        else None
        for k in ("shares", "saves", "likes", "comments", "follows", "subscribers")
    }
    features = item.get("features", {})
    observations = {
        "post": item,
        "ratios": ratios,
        "peer_count": len(group),
        "peer_ids": [r["post_id"] for r in group],
        "peer_median_views": median(r["views"] for r in group) if group else None,
        "views_percentile": percentile(item, rows),
        "comparisons": {},
    }
    # Predefined order, no selection of the largest effect across many features.
    hypothesis = None
    factor = "title_at_start"
    for feature, label in (
        ("title_at_start", "첫 프레임 제목 표시"),
        ("motion", "카메라 움직임"),
        ("design", "디자인 유형"),
        ("timed_words", "단어별 등장 또는 강조"),
        ("graphic_overlay", "모션그래픽"),
        ("spatial_graphics", "3D 그래픽"),
        ("opening", "도입 유형"),
        ("ending", "결말 유형"),
    ):
        if feature not in features:
            continue
        others = [r for r in group if feature in r.get("features", {})]
        split = {}
        for r in others:
            split.setdefault(r["features"][feature], []).append(r)

        def summary(k, v):
            def rate(metric):
                vals = [
                    1000 * z[metric] / z["views"]
                    for z in v
                    if z.get(metric) is not None and z["views"]
                ]
                return dict(
                    n=len(vals), median=round(median(vals), 4) if vals else None
                )

            return dict(
                value=k,
                n=len(v),
                median_views=median(z["views"] for z in v),
                shares_per_1000=rate("shares"),
                saves_per_1000=rate("saves"),
            )

        observations["comparisons"][feature] = [summary(k, v) for k, v in split.items()]
        current = features[feature]
        available = [k for k in split if k != current and len(split[k]) >= 3]
        if hypothesis is None and len(split.get(current, [])) >= 3 and available:
            alternate = max(available, key=lambda k: len(split[k]))
            factor = feature
            current_median, other_median = (
                median(z["views"] for z in split[current]),
                median(z["views"] for z in split[alternate]),
            )
            if current_median == other_median:
                hypothesis = (
                    f"{label}에 따른 조회수 중앙값 차이가 다른 소재에서도 작을 수 있다."
                )
            else:
                trend = "높을" if current_median > other_median else "낮을"

                def tag(v):
                    return ("있음" if v else "없음") if isinstance(v, bool) else v

                hypothesis = f"{label}이 ‘{tag(current)}’일 때 ‘{tag(alternate)}’보다 조회수 중앙값이 {trend} 수 있다."
            contrast = [current, alternate]
    if hypothesis is None:
        hypothesis = (
            "비교 표본이 부족해 결론을 보류한다. 첫 프레임 제목 표시 여부를 실험한다."
        )
        contrast = [False, True]
    return dict(
        schema=1,
        observation=observations,
        hypothesis=hypothesis,
        experiment=dict(
            factor=factor,
            variants=contrast,
            metric="views",
            platform=platform,
            after_hours=item["age_hours"] or 24,
            hold="소재 유형, 길이, 게시 시간대를 맞추고 여러 쌍을 비교한다.",
        ),
        limitation="관찰 자료만으로 편집 효과를 단정할 수 없다. 게시 후 경과 시간이 비슷한 자료를 썼다.",
    )


def save(path, data):
    check(
        not path.resolve().is_relative_to(Path(__file__).resolve().parent),
        "keep private results outside the engine",
    )
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    with open(
        path, "x", encoding="utf8", opener=lambda p, f: os.open(p, f, 0o600)
    ) as f:
        f.write(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="action", required=True)
    for action in ("link", "import", "analyze"):
        cmd = cmds.add_parser(action)
        cmd.add_argument("--out", type=Path, required=action != "analyze")
        if action in ("link", "analyze"):
            cmd.add_argument("--platform", choices=PLATFORMS, required=True)
            cmd.add_argument("--post-id", required=True)
        if action == "link":
            cmd.add_argument("snapshot", type=Path)
            cmd.add_argument("video", type=Path)
            cmd.add_argument("--published-at", required=True)
            cmd.add_argument("--features", type=Path)
        elif action == "import":
            cmd.add_argument("export", type=Path)
            cmd.add_argument("--links", type=Path, nargs="+", required=True)
            cmd.add_argument("--observed-at")
            cmd.add_argument("--mapping", type=Path)
            cmd.add_argument("--history", type=Path)
        else:
            cmd.add_argument("history", type=Path)
            cmd.add_argument("--retention", type=Path)
    a = parser.parse_args()
    summary = None
    if a.action == "link":
        obj = link(
            a.snapshot,
            a.video,
            a.platform,
            a.post_id,
            a.published_at,
            agent.read(a.features) if a.features else {},
        )
    elif a.action == "import":
        obj, skipped = ingest(
            a.export,
            a.links,
            a.observed_at,
            agent.read(a.mapping) if a.mapping else {},
            a.history,
        )
        summary = dict(records=len(obj["rows"]), unmatched=skipped)
    else:
        obj = analyze(load(a.history), a.platform, a.post_id)
        if a.retention:
            obs = obj["observation"]
            obs["retention_events"] = retention_events(
                obs["post"], agent.read(a.retention)
            )
    if a.out:
        save(a.out, obj)
        if summary:
            print(json.dumps(summary))
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, AttributeError, OSError, csv.Error) as exc:
        raise SystemExit(str(exc))
