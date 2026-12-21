"""Source inventory, dialogue review, three source-backed boards and selection."""

import argparse
import story
import json
import math
import sys
import tempfile
import subprocess
import re
import io
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
import cv2 as cv
from reel import check, sha, srcinfo, digest, FONT, validate
from continuity import make_draft, pixels, shot_window
from story import beat_ids


def get(f):
    return json.loads(f.read_text(encoding="utf8"))


def put(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)


def req(s):
    check(isinstance(s, str) and s.strip(), "missing text")


def index(path, files, story_mode=False):
    root = path.parent.resolve()
    p = dict(schema=1, subject="", sources={}, dialogue={}, options=[], recommend="")
    if story_mode:
        p["story_mode"] = True
    for i, item in enumerate(files, 1):
        f = item.resolve()
        rel = str(f.relative_to(root))
        try:
            with Image.open(f) as im:
                im = ImageOps.exif_transpose(im)
                meta = dict(
                    width=im.width,
                    height=im.height,
                    duration=None,
                    sha256=sha(f),
                    audio=False,
                    kind="image",
                )
        except UnidentifiedImageError:
            meta = dict(srcinfo(f), kind="video")
        p["sources"][f"S{i:02}"] = dict(
            meta,
            file=rel,
            scene="",
            speech="review" if meta["audio"] else "none",
            reason="",
        )
    check(p["sources"], "missing media")
    put(path, p)
    return p


def confirm(p, root):
    check(p["schema"] == 1 and p["sources"], "missing inventory")
    for key, s in p["sources"].items():
        path = (root / s["file"]).resolve()
        check(
            path.is_relative_to(root) and sha(path) == s["sha256"],
            "source changed " + key,
        )
        req(s["scene"])
        if s["audio"]:
            check(
                s["speech"] in ["use", "skip"],
                "decide whether speech matters for " + key,
            )
            if s["speech"] == "skip":
                req(s["reason"])
            else:
                check(
                    any(d["source"] == key for d in p["dialogue"].values()),
                    "missing speech review " + key,
                )
        else:
            check(s["speech"] == "none", "no audio on " + key)
    unresolved = []
    for k, d in p["dialogue"].items():
        s = p["sources"][d["source"]]
        check(
            s["speech"] == "use" and 0 <= d["start"] < d["end"] <= s["duration"],
            "invalid speech time " + k,
        )
        check(
            d["status"] in ["uncertain", "checked", "confirmed", "omit"],
            "invalid review state",
        )
        if d["status"] == "uncertain":
            unresolved.append(k)
        if d["status"] in ["checked", "confirmed"]:
            req(d["text"])
            req(d["speaker"])
    return unresolved


def checkboards(p, root, comparing=False):
    req(p["subject"])
    openlines = confirm(p, root)
    check(not openlines, "resolve or omit uncertain dialogue: " + ",".join(openlines))
    opts = p["options"]
    check(
        [o["id"] for o in opts] == list("ABC")
        and (comparing or p["recommend"] in list("ABC")),
        "need A, B, C and one recommendation",
    )
    for key in ["title", "angle"]:
        check(len({o[key].strip() for o in opts}) == 3, "duplicate " + key)
    structures = set()
    for o in opts:
        req(o["title"])
        req(o["angle"])
        req(o["ending"])
        check(3 <= len(o["beats"]) <= 5, "use 3 to 5 moments")
        beat_ids(o)
        refs = []
        total = 0
        for b in o["beats"]:
            s = p["sources"][b["source"]]
            for box in b.get("blur", []):
                pixels(box, s["width"], s["height"])
            t = b["at"]
            check(type(t) in (int, float) and math.isfinite(t), "invalid source time")
            duration = b["seconds"]
            check(
                type(duration) in (int, float) and 0 < duration <= 180,
                "bad duration",
            )
            total += duration
            check(
                (s["kind"] == "video" and 0 <= t < s["duration"])
                or (s["kind"] == "image" and t == 0),
                "outside source",
            )
            refs.append((b["source"], t))
            req(b["action"])
            req(b["label"])
            story.validate_beat(b, s)
            if b.get("quote"):
                d = p["dialogue"][b["quote"]]
                check(
                    d["status"] in ["checked", "confirmed"]
                    and d["source"] == b["source"]
                    and d["start"] <= t < d["end"],
                    "quote not from this moment",
                )
                check(not b.get("copy"), "no transcript overrides")
            elif not b.get("visual_only"):
                req(b["copy"])
            if b.get("crop"):
                x, y, w, h = b["crop"]
                check(
                    0 <= x < x + w <= 1.000001 and 0 <= y < y + h <= 1.000001,
                    "crop outside frame",
                )
        check(
            len(set(refs)) >= min(3, len(p["sources"]))
            or any(s["kind"] == "video" for s in p["sources"].values()),
            "use more sources",
        )
        if any(p["sources"][k]["kind"] == "video" for k, t in refs):
            check(len(set(refs)) >= 3, "use distinct frames")
        structures.add(tuple((b["source"], b["at"], b["action"]) for b in o["beats"]))
    check(len(structures) == 3, "vary the storytelling")
    if comparing or p.get("story_mode") or any("story" in o for o in opts):
        return story.compare(opts)


def frame(path, s, b):
    if s["kind"] == "image":
        with Image.open(path) as im:
            pic = ImageOps.exif_transpose(im).convert("RGB")
    else:
        cap = cv.VideoCapture(str(path))
        try:
            cap.set(cv.CAP_PROP_POS_MSEC, b["at"] * 1000)
            ok, v = cap.read()
            check(ok, "unreadable frame at " + str(b["at"]))
            pic = Image.fromarray(cv.cvtColor(v, cv.COLOR_BGR2RGB))
        finally:
            cap.release()
    for x, y, w, h in b.get("blur", []):
        check(
            0 <= x < x + w <= 1.000001 and 0 <= y < y + h <= 1.000001, "bad masking box"
        )
        box = (
            int(x * pic.width),
            int(y * pic.height),
            math.ceil((x + w) * pic.width),
            math.ceil((y + h) * pic.height),
        )
        mask = pic.crop(box)
        pic.paste(mask.resize((5, 5)).resize(mask.size, Image.Resampling.NEAREST), box)
    x, y, w, h = b.get("crop", [0, 0, 1, 1])
    return pic.crop(
        (
            round(x * pic.width),
            round(y * pic.height),
            round((x + w) * pic.width),
            round((y + h) * pic.height),
        )
    )


def font(n, b=True):
    return ImageFont.truetype(
        str(FONT / ("NotoSansCJK-Bold.ttc" if b else "NotoSansCJK-Regular.ttc")),
        n,
        index=1,
    )


def clock(sec):
    milliseconds = math.floor(sec * 1000 + 1e-8)
    m, v = divmod(milliseconds, 60000)
    fraction = f"{v % 1000:03}".rstrip("0")
    return f"{m:02}:{v // 1000:02}" + ("." + fraction if fraction else "")


def board_seconds(p, beat):
    media = p["sources"][beat["source"]]
    if media["kind"] == "image":
        return beat["seconds"]
    dialogue = p["dialogue"][beat["quote"]] if beat.get("quote") else None
    lo, hi = shot_window(beat, dialogue, media["duration"])
    return hi - lo


def page(p, root, o):
    ink = "#17263B"
    gray = "#516278"
    paper = "#FCFBF7"
    accent = dict(A="#116957", B="#A23C33", C="#444B9F")[o["id"]]
    blocks = o["beats"]
    card = o.get("story")
    extra = 130 if card else 0
    im = Image.new("RGB", (1200, 476 + extra + len(blocks) * 346), paper)
    d = ImageDraw.Draw(im)

    def line(x, y, t, size, color=ink, b=True, limit=1040):
        while size > 24 and font(size, b).getlength(t) > limit:
            size -= 1
        check(
            font(size, b).getlength(t) <= limit and "\n" not in t,
            "shorten board text: " + t,
        )
        d.text((x, y), t, font=font(size, b), fill=color, anchor="lt")

    def wrap(x, y, t, size, color, b, limit, rows):
        lines = [""]
        face = font(size, b)
        for token in re.findall(r"[^ \n]+ *|\n", t):
            if token == "\n":
                lines.append("")
            elif face.getlength((lines[-1] + token).rstrip()) <= limit:
                lines[-1] += token
            else:
                lines.append(token)
        lines = [part.rstrip() for part in lines]
        check(len(lines) <= rows, "shorten description: " + t)
        for i, part in enumerate(lines):
            line(x, y + i * (size + 11), part, size, color, b, limit)

    lengths = [board_seconds(p, b) for b in blocks]
    total = sum(lengths)
    d.rectangle((0, 0, 1199, 12), fill=accent)
    line(52, 54, p["subject"], 31, accent, True, 655)
    tag = "추천  ·  " if p["recommend"] == o["id"] else ""
    d.text(
        (1147, 52),
        f"{tag}{o['id']}안    /    {total:g}초",
        font=font(32),
        fill=accent,
        anchor="rt",
    )
    line(48, 124, o["title"], 63, ink, True, 1098)
    line(52, 228, o["angle"], 35, gray, False, 1094)
    roles = {}
    if card:
        wrap(52, 292, card["question"], 32, accent, True, 1090, 2)
        for k, role in zip(story.MOMENTS, ("선택", "반응", "그다음")):
            if card[k]:
                roles[card[k]["beat"]] = role
    ids = beat_ids(o)
    at = 0
    for n, b in enumerate(blocks):
        y = 303 + extra + n * 346
        d.line((52, y, 1148, y), fill="#CED3DA", width=2)
        s = p["sources"][b["source"]]
        img = frame(root / s["file"], s, b)
        rect = (52, y + 26, 503, y + 302)
        d.rounded_rectangle(rect, 12, fill="#18222C")
        w, h = 451, 276
        img = ImageOps.contain(img, (w, h), Image.Resampling.LANCZOS)
        im.paste(img, (52 + (w - img.width) // 2, y + 26 + (h - img.height) // 2))
        label = b["source"] + (
            "   " + clock(b["at"]) if s["kind"] == "video" else "   사진"
        )
        if ids[n] in roles:
            label += "   ·   " + roles[ids[n]]
        line(54, y + 309, label, 23, gray)
        line(
            548,
            y + 39,
            f"{at:g}–{at + lengths[n]:g}초     {b['label']}",
            30,
            accent,
            True,
            592,
        )
        at += lengths[n]
        if b.get("quote"):
            q = p["dialogue"][b["quote"]]
            t = q["speaker"] + "   “" + q["text"] + "”"
        else:
            t = "동작만 · 자막 없음" if b.get("visual_only") else b["copy"]
        wrap(548, y + 103, t, 40, ink, True, 591, 2)
        wrap(548, y + 219, b["action"], 30, gray, False, 591, 2)
    y = 308 + extra + len(blocks) * 346
    d.rounded_rectangle((48, y, 1152, y + 110), 23, fill=accent)
    line(80, y + 34, o["ending"], 34, "white", True, 1040)
    return im


def export(path, folder):
    root = path.resolve().parent
    p = get(path)
    comparison = checkboards(p, root)
    check(not folder.exists(), "use a fresh output directory")
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        tmp = Path(temp) / "boards"
        tmp.mkdir()
        if comparison:
            put(tmp / "comparison.json", comparison)
        pages = [page(p, root, o) for o in p["options"]]
        for i, pg in enumerate(pages):
            pg.save(tmp / ("ABC"[i] + ".jpg"), quality=93)
        pages[0].save(
            tmp / "storyboards.pdf",
            save_all=True,
            append_images=pages[1:],
            resolution=150,
            quality=93,
        )
        put(
            tmp / "review.json",
            {
                "id": digest(p),
                "recommend": p["recommend"],
                "state": "choose",
                "brief": p,
            },
        )
        tmp.rename(folder)
    return dict(id=digest(p), recommend=p["recommend"], state="choose")


def choose(path, name, out):
    ticket = get(path)
    p = ticket["brief"]
    check(ticket["state"] == "choose" and ticket["id"] == digest(p), "review changed")
    option = next(o for o in p["options"] if o["id"] == name)
    sel = dict(
        state="selected",
        id=ticket["id"],
        choice=name,
        option=option,
        dialogue=p["dialogue"],
        sources=p["sources"],
    )
    sel["selection_sha256"] = digest(sel)
    put(out, sel)
    return dict(state="selected", choice=name)


def seed(choice, out):
    """Compile an editable, source-anchored timeline from the chosen moments."""
    import start

    sel = get(choice)
    if "selection_sha256" in sel:
        check(sel.pop("selection_sha256") == digest(sel), "selection changed")
    check(
        sel.get("state") == "selected" and sel["choice"] == sel["option"]["id"],
        "choose an option first",
    )
    root = out.resolve().parent
    check(
        root == choice.resolve().parent and not out.exists(),
        "keep selection beside project",
    )
    sources = sel["sources"]
    paths = []
    mapping = {}
    for b in sel["option"]["beats"]:
        k = b["source"]
        if k in mapping:
            continue
        src = sources[k]
        f = (root / src["file"]).resolve()
        check(f.is_relative_to(root) and sha(f) == src["sha256"], "source changed " + k)
        if src["kind"] == "image":
            seconds = max(
                x["seconds"] for x in sel["option"]["beats"] if x["source"] == k
            )
            dst = root / (
                "still-"
                + src["sha256"][:16]
                + "-"
                + str(len(paths))
                + "-"
                + out.stem
                + ".mp4"
            )
            with Image.open(f) as im:
                picture = ImageOps.exif_transpose(im).convert("RGB")
                picture.thumbnail((2160, 3840))
                data = io.BytesIO()
                picture.save(data, format="PNG")
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-n",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-i",
                    "pipe:0",
                    "-vf",
                    "pad=ceil(iw/2)*2:ceil(ih/2)*2,tpad=stop_mode=clone:stop_duration="
                    + str(seconds),
                    "-t",
                    str(seconds),
                    "-r",
                    "30",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(dst),
                ],
                input=data.getvalue(),
                check=True,
            )
            f = dst
        paths.append(f)
        mapping[k] = f"src{len(paths):02}"
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        # Keep relative source paths rooted beside the project.
        tmpfile = root / (Path(tmp).name + ".json")
        start.create(tmpfile, paths)
        try:
            p = get(tmpfile)
        finally:
            tmpfile.unlink()
    make_draft(p, sel, mapping)
    validate(p, root)
    put(out, p)
    return p["planning"]


def main():
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="action", required=True)
    a = sub.add_parser("scan")
    a.add_argument("brief", type=Path)
    a.add_argument("sources", type=Path, nargs="+")
    a.add_argument("--story", action="store_true")
    sub.add_parser("compare").add_argument("brief", type=Path)
    for name in ["check", "boards", "choose", "seed"]:
        a = sub.add_parser(name)
        a.add_argument("brief", type=Path)
        if name == "choose":
            a.add_argument("choice", choices=list("ABC"))
        if name != "check":
            a.add_argument("out", type=Path)
    a = cli.parse_args()
    f = a.brief
    if a.action == "scan":
        return index(f, a.sources, a.story)
    if a.action == "compare":
        return checkboards(get(f), f.resolve().parent, comparing=True)
    if a.action == "check":
        p = get(f)
        pending = confirm(p, f.resolve().parent)
        return dict(
            state="review" if pending else "plan",
            uncertain={k: p["dialogue"][k] for k in pending},
        )
    if a.action == "boards":
        return export(f, a.out)
    if a.action == "seed":
        return seed(f, a.out)
    return choose(f, a.choice, a.out)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as e:
        sys.exit(str(e))
