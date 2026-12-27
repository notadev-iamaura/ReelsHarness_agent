"""Generate a private, self-contained HyperFrames title, then verify an alpha composite.

No footage, arbitrary scripts, URLs or prompts are passed to the HTML renderer.
An optional post-process always writes a distinct file and provenance receipt.
"""

import argparse
from fractions import Fraction
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate(ok, msg):
    if not ok:
        raise ValueError(msg)


def composition(text, width, height, seconds):
    validate(
        isinstance(text, str) and 1 <= len(text.strip()) <= 16 and text.isprintable(),
        "short label required",
    )
    validate(0.6 <= seconds <= 12, "layer duration 0.6–12 seconds")
    unit = min(width, height) / 360
    size = round(unit * min(25, 222 / len(text)))
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<style>html,body{{margin:0;background:transparent}}
#layer{{position:relative;width:{width}px;height:{height}px}}
.badge{{position:absolute;top:34%;left:10%;padding:{10 * unit}px {14 * unit}px;
background:#142c4a;color:white;font:700 {size}px 'Noto Sans CJK KR',sans-serif;
border-left:{4 * unit}px solid #ffce71;white-space:nowrap;animation:rise .36s ease-out both}}
@keyframes rise{{from{{opacity:.1;transform:translateY({20 * unit}px)}}to{{opacity:1;transform:translateY(0)}}}}
</style></head><body><main id="layer" data-composition-id="layer" data-no-timeline
data-width="{width}" data-height="{height}" data-start="0" data-duration="{seconds}">
<div class="badge">{html.escape(text.strip())}</div></main></body></html>"""


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-of",
                "json",
                str(path.resolve()),
            ]
        )
    )["streams"]


def audio_hash(path):
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path.resolve()),
            "-map",
            "0:a:0?",
            "-c",
            "copy",
            "-f",
            "hash",
            "-hash",
            "sha256",
            "-",
        ]
    )
    return data.decode().strip()


def alpha_test(movie):
    a = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(movie.resolve()),
            "-fps_mode",
            "passthrough",
            "-frames:v",
            "2",
            "-vf",
            "select='eq(n,0)+gte(t,0.45)',alphaextract,scale=160:160",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    planes = np.frombuffer(a, "u1").reshape(-1, 160, 160)
    validate(
        len(planes) == 2
        and planes[1].min() < 10
        and planes[1].max() > 235
        and np.mean(planes[1]) > np.mean(planes[0]) + 0.3,
        "missing alpha or entrance animation",
    )
    return True


def compose(source, folder, text, at, seconds, cli):
    source, folder = source.resolve(strict=True), folder.resolve()
    streams = probe(source)
    video = next(s for s in streams if s["codec_type"] == "video")
    w, h = video["width"], video["height"]
    fps = Fraction(video["avg_frame_rate"])
    validate(
        fps == Fraction(video["r_frame_rate"]) and 23 <= fps <= 60,
        "use a constant frame rate master",
    )
    validate(
        0 <= at and at + seconds <= float(video["duration"]) + 0.001,
        "layer outside source",
    )
    page = composition(text, w, h, seconds)
    exe = shutil.which(cli)
    validate(
        exe and not folder.exists(), "use a local HyperFrames CLI and a new folder"
    )
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1")
    version = subprocess.check_output(
        [exe, "--version"], env=env, text=True, timeout=20
    ).strip()
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        d = Path(tmp)
        stage = d / "project"
        stage.mkdir()
        template = stage / "index.html"
        template.write_text(page, encoding="utf8")
        layer = d / "layer.mov"
        out = d / "composite.mp4"
        subprocess.run(
            [
                exe,
                "render",
                str(stage),
                "--strict",
                "--format",
                "mov",
                "--fps",
                str(fps),
                "-w",
                "1",
                "-o",
                str(layer),
            ],
            check=True,
            timeout=360,
            env=env,
            cwd=d,
        )
        alpha_test(layer)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(source),
                "-i",
                str(layer),
                "-filter_complex",
                f"[1:v]setpts=PTS-STARTPTS+{at}/TB[fg];[0:v][fg]overlay=eof_action=pass:repeatlast=0:enable='gte(t,{at})*lt(t,{at + seconds})'[v]",
                "-map",
                "[v]",
                "-map",
                "0:a:0?",
                "-c:a",
                "copy",
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(out),
            ],
            check=True,
            timeout=900,
        )
        final = probe(out)[0]
        validate(
            final["nb_frames"] == video["nb_frames"]
            and Fraction(final["avg_frame_rate"]) == fps,
            "frame drift",
        )
        audio = any(s["codec_type"] == "audio" for s in streams)
        if audio:
            validate(audio_hash(out) == audio_hash(source), "audio drift")
        receipt = dict(
            version=version,
            source_sha256=sha(source),
            layer_sha256=sha(layer),
            html_sha256=sha(template),
            sha256=sha(out),
            frames=int(final["nb_frames"]),
            at=at,
            seconds=seconds,
            alpha_motion=True,
            audio_copied=audio,
        )
        (d / "receipt.json").write_text(json.dumps(receipt, indent=2))
        d.rename(folder)
        return receipt


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--label", required=True)
    p.add_argument("--at", type=float, default=0)
    p.add_argument("--seconds", type=float, default=1)
    p.add_argument("--cli", default="hyperframes")
    a = p.parse_args()
    print(json.dumps(compose(a.source, a.out, a.label, a.at, a.seconds, a.cli)))
