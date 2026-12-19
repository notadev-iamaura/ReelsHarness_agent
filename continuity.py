"""Compile a selected board into editable cuts and check its source constraints."""

import copy
import hashlib
import json
import math
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def beat_ids(option):
    ids = [
        b.get("id", f"{option['id']}{i:02}") for i, b in enumerate(option["beats"], 1)
    ]
    require(
        all(isinstance(k, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", k) for k in ids)
        and len(ids) == len(set(ids)),
        "invalid or duplicate beat id",
    )
    return ids


def pixels(box, width, height):
    """Round outwards, including the right/bottom edges of the original mask."""
    x, y, w, h = box
    require(0 <= x < x + w <= 1.000001 and 0 <= y < y + h <= 1.000001, "bad box")
    left, top = math.floor(x * width), math.floor(y * height)
    right = min(width, math.ceil((x + w) * width))
    bottom = min(height, math.ceil((y + h) * height))
    require(left < right and top < bottom, "box outside image")
    return [left, top, right - left, bottom - top]


def signature(plan):
    payload = {k: plan[k] for k in ["schema", "board", "choice", "sources", "beats"]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def masks_for(c, beats):
    # A repeated shot of an already masked moment needs the same protection.
    for b in beats:
        if b["source"] == c["source"] and c["start"] <= b["at"] < c["end"]:
            yield from b["blur"]


def make_draft(p, sel, mapping):
    """A beat is a reviewed moment, not an exact trim decision."""
    option = sel["option"]
    templates = {c["source"]: c for c in p["clips"]}
    p["title"] = option["title"]
    p["planning"] = plan = dict(
        schema=2, board=sel["id"], choice=sel["choice"], sources=mapping, beats=[]
    )
    p["clips"] = []
    for i, (key, b) in enumerate(zip(beat_ids(option), option["beats"]), 1):
        source = mapping[b["source"]]
        c = copy.deepcopy(templates[source])
        width = int(c["camera"][0][2])
        height = int(2 * c["camera"][0][1])
        duration = c["end"]
        at = b["at"]
        d = sel["dialogue"][b["quote"]] if b.get("quote") else None
        if d:
            require(
                d["status"] in ("confirmed", "checked")
                and d["source"] == b["source"]
                and 0 <= d["start"] <= at < d["end"] <= duration,
                "invalid quote " + key,
            )
        # Avoid cutting off the quote even when the storyboard underestimated it.
        lo, hi = (d["start"], d["end"]) if d else (at, at)
        length = min(duration, max(b["seconds"], hi - lo, 1 / 30))
        start = min(max(0, (lo + hi - length) / 2), duration - length)
        end = min(duration, max(hi, start + length))
        masks = [pixels(box, width, height) for box in b.get("blur", [])]
        c.update(id=f"cut{i:02}", beat_id=key, start=start, end=end, blur=masks)
        if b.get("crop"):
            x, y, w, h = pixels(b["crop"], width, height)
            camera = [x + w / 2, y + h / 2, max(16, w, h * 9 / 16)]
            c["camera"] = [camera, camera.copy()]
        q = dict(
            id=f"cue{i:02}",
            beat_id=key,
            style="note",
            start=0,
            end=end - start,
            locked=False,
        )
        entry = dict(
            id=key,
            clip=c["id"],
            cue=q["id"],
            source=source,
            sha256=p["sources"][source]["sha256"],
            at=at,
            seconds=b["seconds"],
            action=b["action"],
            label=b["label"],
            blur=copy.deepcopy(masks),
        )
        if d:
            entry.update(
                quote=b["quote"],
                text=d["text"],
                speaker=d["speaker"],
                start=lo,
                end=hi,
                status=d["status"],
            )
            q.update(
                start=max(0, lo - start),
                end=hi - start,
                text=d["text"],
                speaker=d["speaker"],
                style="line",
                locked=True,
                show_label=True,
            )
            p["style"]["labels"].setdefault(d["speaker"], p["style"]["accent"])
        else:
            q["text"] = entry["copy"] = b["copy"]
        c["cues"] = [q]
        plan["beats"].append(entry)
        p["clips"].append(c)
    for c in p["clips"]:
        for box in masks_for(c, plan["beats"]):
            if box not in c["blur"]:
                c["blur"].append(box.copy())
    plan["sha256"] = signature(plan)


def covers(box, target):
    x, y, w, h = box
    a, b, c, d = target
    return x <= a and y <= b and a + c <= x + w and b + d <= y + h


def confirm_edits(project, diff):
    """Update only the approved transcript fields, replayable during audit."""
    plan = project.get("planning", {})
    beats = plan.get("beats", [])
    if beats:
        require(plan.get("sha256") == signature(plan), "storyboard constraints changed")
    by_cue = {b["cue"]: b for b in beats if "quote" in b}
    for edit in diff:
        b = by_cue.get(edit.get("cue"))
        field = edit["field"]
        if b and field in ("speaker", "text"):
            require(b[field] == edit["before"], "stale approved dialogue")
            b[field] = edit["after"]
            b["status"] = "confirmed"
    if beats:
        plan["sha256"] = signature(plan)


def validate_project(p, files):
    """Legacy and direct edits have no board contract. New drafts keep it in JSON."""
    plan = p.get("planning", {})
    linked = [c for c in p["clips"] if "beat_id" in c]
    if "schema" not in plan:
        require(
            not linked
            and "beats" not in plan
            and not any("beat_id" in q for c in p["clips"] for q in c["cues"]),
            "missing selected board",
        )
        return
    beats = plan.get("beats", [])
    require(
        plan["schema"] == 2 and beats and len(linked) == len(beats),
        "missing or unexpected storyboard beat",
    )
    require(plan.get("sha256") == signature(plan), "storyboard constraints changed")
    for c in p["clips"]:
        for mask in masks_for(c, beats):
            require(
                any(covers(box, mask) for box in c.get("blur", [])),
                "missing privacy mask " + c["id"],
            )
    ids = [b["id"] for b in beats]
    require(len(ids) == len(set(ids)), "duplicate storyboard beat")
    for c, b in zip(linked, beats):
        key = b["id"]
        require(
            c["beat_id"] == key and c["id"] == b["clip"], "beat order changed " + key
        )
        require(
            c["source"] == b["source"]
            and files[c["source"]]["sha256"] == b["sha256"]
            and c["start"] <= b["at"] < c["end"],
            "missing source moment " + key,
        )
        cues = [q for q in c["cues"] if q.get("beat_id") == key]
        require(
            len(cues) == 1 and cues[0]["id"] == b["cue"], "missing linked cue " + key
        )
        if "quote" not in b:
            continue
        q = cues[0]
        require(
            q.get("locked") is True
            and q["text"] == b["text"]
            and q.get("speaker") == b["speaker"]
            and q.get("show_label", True)
            and q["style"] in ("line", "lyric", "focus"),
            "approved dialogue or speaker changed " + key,
        )
        require(
            not c.get("mute")
            and files[c["source"]]["audio"]
            and c["start"] <= b["start"] + 1e-6
            and c["end"] >= b["end"] - 1e-6
            and c["start"] + q["start"] < b["end"]
            and c["start"] + q["end"] > b["start"],
            "quote missing or out of sync " + key,
        )
