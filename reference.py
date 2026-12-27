"""Local shot statistics and manually observed cues, with no transcript or media export."""

import argparse
import hashlib
import json
import math
import subprocess as sp
from pathlib import Path

import cv2 as cv
import numpy as np

TYPES = {
    "hook": ("question", "action", "number", "result", "visual", "dialogue"),
    "caption": ("title", "line", "note", "emphasis", "pop", "fade", "reveal"),
    "twist": ("dialogue", "action", "reveal", "cut", "silence"),
    "reaction": ("expression", "gesture", "dialogue", "pause", "action"),
}
LOCAL = [
    "-protocol_whitelist",
    "file,pipe",
    "-format_whitelist",
    "mov,matroska,avi,mpegts,mpeg,flv,ogg",
]
SIDE = 128


def _valid(v):
    return type(v) in (int, float) and math.isfinite(v)


def observations(events, duration):
    """Accept structured observations only. Never persist free text or paths."""
    if not isinstance(events, list):
        raise TypeError("events must be a list")
    for e in events:
        if not isinstance(e, dict) or set(e) - {"kind", "type", "start", "end"}:
            raise ValueError("invalid event fields")
        kind, start, end = e.get("kind"), e.get("start"), e.get("end", duration)
        if not isinstance(kind, str) or kind not in TYPES:
            raise ValueError("invalid event kind")
        if "type" in e and e["type"] not in TYPES[kind]:
            raise ValueError("invalid event type")
        if not (_valid(start) and _valid(end) and 0 <= start < end <= duration):
            raise ValueError("event outside video")
    return sorted(events, key=lambda e: e["start"])


def _probe(path):
    data = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                *LOCAL,
                "-of",
                "json",
                "-show_entries",
                "stream=codec_type,start_time,duration,index:stream_disposition=attached_pic:format=duration",
                str(path),
            ],
            stderr=sp.DEVNULL,
        )
    )
    tracks = data.get("streams", [])
    video = next(
        (
            s
            for s in tracks
            if s["codec_type"] == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not video:
        raise ValueError("no video stream")
    audio = next((s for s in tracks if s["codec_type"] == "audio"), None)
    duration = float(
        video.get("duration") or data.get("format", {}).get("duration") or 0
    )
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("unknown duration")
    return video, audio, duration


def _blocks(path, stream, args, size):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        *LOCAL,
        "-i",
        str(path),
        "-map",
        f"0:{stream['index']}",
        "-threads",
        "1",
        *args,
        "pipe:1",
    ]
    with sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.DEVNULL) as proc:
        try:
            while block := proc.stdout.read(size):
                yield block
            if proc.wait() != 0:
                raise ValueError("local decode failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def _silences(path, video, audio, duration):
    # 20 ms stereo windows. The louder channel must also be quiet.
    if not audio:
        return None
    offset = float(audio.get("start_time", 0)) - float(video.get("start_time", 0))
    rate = 8000
    args = ["-ac", "2", "-ar", str(rate), "-f", "s16le"]
    quiet, start, time = [], None, offset
    for raw in _blocks(path, audio, args, rate // 50 * 4):
        if time >= duration:
            break
        samples = np.frombuffer(raw, dtype="<i2").astype("f").reshape(-1, 2) / 32768
        silent = np.mean(samples**2, axis=0).max() <= 1e-4  # -40 dBFS RMS
        if silent and start is None:
            start = max(0, time)
        elif not silent and start is not None:
            if time - start >= 0.20 - 1e-8:
                quiet.append({"start": round(start, 4), "end": round(time, 4)})
            start = None
        time = min(duration, time + len(samples) / rate)
    if start is not None and time - start >= 0.20 - 1e-8:
        quiet.append({"start": round(start, 4), "end": round(time, 4)})
    return quiet


def _scale(a, b):
    """Estimate global scale only when enough tracked points agree."""
    points = cv.goodFeaturesToTrack(a, 70, 0.02, 6)
    if points is None or len(points) < 8:
        return None
    moved, found, err = cv.calcOpticalFlowPyrLK(
        a, b, points, None, winSize=(15, 15), maxLevel=2
    )
    keep = ((found == 1) & (err < 18)).ravel()
    if keep.sum() < 8:
        return None
    transform, inliers = cv.estimateAffinePartial2D(
        points[keep], moved[keep], ransacReprojThreshold=1.4
    )
    if transform is None or inliers.sum() < max(8, 0.65 * keep.sum()):
        return None
    spread = np.ptp(points[keep][inliers.ravel() > 0], axis=0)
    factor = math.hypot(*transform[0, :2])
    if spread.min() < SIDE * 0.35 or not 0.8 <= factor <= 1.25:
        return None
    return factor


class _Shot:
    def __init__(self, start):
        self.start = start
        self.hist = np.zeros(512)
        self.rgb = np.zeros((3, 512))
        self.frames = self.transitions = self.travel = self.scale = 0

    def add(self, frame, bins, hist, motion, scale):
        self.frames += 1
        self.hist += hist
        for i, channel in enumerate(frame.reshape(-1, 3).T):
            self.rgb[i] += np.bincount(bins, weights=channel, minlength=512)
        self.travel += motion
        if scale is not None:
            self.transitions += 1
            self.scale += math.log(scale)

    def finish(self, end):
        best = int(self.hist.argmax())
        rgb = np.rint(self.rgb[:, best] / self.hist[best]).astype(int)
        pairs = self.frames - 1
        coverage = self.transitions / max(1, pairs)
        zoom = (
            math.exp(self.scale) if coverage >= 0.65 and abs(self.scale) < 5 else None
        )
        return {
            "start": round(self.start, 4),
            "end": round(end, 4),
            "duration": round(end - self.start, 4),
            "color": "#" + "".join(f"{v:02X}" for v in rgb),
            "motion": round(self.travel / pairs, 5) if pairs else None,
            "zoom": round(zoom, 4) if zoom is not None else None,
            "zoom_coverage": round(coverage, 3),
        }


def _shots(path, video, duration, fps):
    # Constant-time grid works with variable frame rates. No frames are saved.
    args = [
        "-vf",
        f"setpts=PTS-STARTPTS,fps={fps}:round=up,scale={SIDE}:{SIDE}:flags=area",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
    ]
    shots, shot = [], _Shot(0)
    prev = old_hist = gray = None
    baseline = 0.04
    n_samples = 0
    for i, raw in enumerate(_blocks(path, video, args, SIDE * SIDE * 3)):
        at = i / fps
        if at >= duration:
            break
        n_samples += 1
        frame = np.frombuffer(raw, np.uint8).reshape(SIDE, SIDE, 3)
        new_gray = cv.cvtColor(frame, cv.COLOR_RGB2GRAY)
        bins = (frame.reshape(-1, 3) >> 5) @ np.array([64, 8, 1], np.int16)
        hist = np.bincount(bins, minlength=512)
        change, zoom = 0, None
        if prev is not None:
            delta = cv.absdiff(frame, prev)
            change = float(delta.mean()) / 255
            shift = np.abs(hist - old_hist).sum() / (2 * SIDE * SIDE)
            cut = (
                change > 0.22
                or (change > 0.09 and shift > 0.43)
                # A colour-board change may mostly affect one channel. Require
                # a quiet baseline, a large histogram shift and spatial support
                # to avoid counting a small animated label as a whole new shot.
                or (
                    change > 0.045
                    and change > 4 * baseline
                    and shift > 0.75
                    and np.mean(delta.max(axis=2) > 20) > 0.6
                )
                or (change > 0.12 and change > 2.75 * baseline)
            )
            if cut:
                shots.append(shot.finish(at))
                shot, change, baseline = _Shot(at), 0, 0.04
            else:
                baseline = 0.75 * baseline + 0.25 * change
                zoom = _scale(gray, new_gray)
        shot.add(frame, bins, hist, change, zoom)
        prev, old_hist, gray = frame, hist, new_gray
    if not shot.frames or abs(n_samples / fps - duration) > max(0.5, 2 / fps):
        raise ValueError("incomplete video samples")
    return [*shots, shot.finish(duration)]


def analyze(path, events=None, fps=12):
    """Return versioned, path-free measurements. Input must be a local video."""
    path = Path(path).resolve()
    if not path.is_file() or type(fps) is not int or not 1 <= fps <= 30:
        raise ValueError("expected an existing local file and 1–30 samples per second")
    before = path.stat()
    video, audio, length = _probe(path)
    duration = round(length, 4)
    manual = observations([] if events is None else events, duration)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    shots = _shots(path, video, duration, fps)
    quiet = _silences(path, video, audio, duration)
    after = path.stat()
    if (
        before.st_ino != after.st_ino
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_size != after.st_size
    ):
        raise ValueError("video changed while scanning")
    return {
        "schema": 1,
        "source_sha256": digest,
        "duration": duration,
        "sample_fps": fps,
        "mean_shot_seconds": round(duration / len(shots), 4),
        "shots": shots,
        "silences": quiet,
        "events": manual,
    }


def markdown(data):
    def fmt(v):
        return "—" if v is None else str(v)

    lines = [
        "# 영상 편집 분석",
        "",
        "## 자동 측정과 추정",
        "",
        f"길이 {data['duration']}초 · 초당 {data['sample_fps']}회 표본 · 추정 샷 {len(data['shots'])}개 · 평균 {data['mean_shot_seconds']}초",
        "",
        "| 시작(초) | 끝(초) | 길이(초) | 대표색 | 화면 변화 | 확대 배율 | 추적률 |",
        "|---:|---:|---:|---|---:|---:|---:|",
    ]
    for s in data["shots"]:
        lines.append(
            "| "
            + " | ".join(
                fmt(s[k])
                for k in (
                    "start",
                    "end",
                    "duration",
                    "color",
                    "motion",
                    "zoom",
                    "zoom_coverage",
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "컷은 색 분포와 화면 차이로 추정해 빠른 움직임이나 섬광을 컷으로 오인하거나 짧은 컷을 놓칠 수 있습니다.",
            "대표색은 가장 흔한 색 구간의 평균입니다. 화면 변화는 연속 표본의 평균 RGB 차이를 0~1로 표시합니다.",
            "배율은 추적한 특징점의 크기 변화로 추정합니다. 피사체의 이동도 반영되며 추적률이 65% 미만이면 생략합니다.",
            "",
            "### 원음의 조용한 구간",
            "",
            "양쪽 채널의 20ms 평균제곱근이 −40 dBFS 이하로 0.2초 이상 지속한 구간입니다. 대화의 공백과는 다를 수 있습니다.",
            "",
        ]
    )
    if data["silences"] is None:
        lines.append("오디오 트랙 없음")
    else:
        lines.extend(
            [f"- {s['start']}~{s['end']}초" for s in data["silences"]]
            or ["검출 구간 없음"]
        )
    lines.extend(["", "## 사람이 표시한 관찰", ""])
    for e in data["events"]:
        span = str(e["start"]) + (f"~{e['end']}" if "end" in e else "")
        lines.append(f"- {span}초 · {e['kind']} · {e.get('type', '미지정')}")
    if not data["events"]:
        lines.append("수동 기록 없음")
    return "\n".join(lines) + "\n"


def main():
    cv.setNumThreads(2)
    parser = argparse.ArgumentParser(
        description=__doc__, epilog=f"Allowed event types: {TYPES}"
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument(
        "--events",
        type=Path,
        help="JSON list of kind, start seconds and optional end, type",
    )
    parser.add_argument("--fps", type=int, default=12, help="Samples per second (1–30)")
    args = parser.parse_args()
    try:
        events = (
            json.loads(args.events.read_text(encoding="utf8")) if args.events else []
        )
        if events is None:
            raise ValueError("events must be a list")
        data = analyze(args.source, events, args.fps)
        args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
        targets = (args.out / "reference.json", args.out / "VIDEO.md")
        if any(t.exists() or t.is_symlink() for t in targets):
            parser.error("choose a directory without existing reports")
        for target, content in zip(
            targets, (json.dumps(data, indent=2) + "\n", markdown(data))
        ):
            with target.open("x", encoding="utf8") as output:
                output.write(content)
    except (TypeError, ValueError, sp.CalledProcessError, OSError) as exc:
        parser.error(
            str(exc)
            if type(exc) in (TypeError, ValueError)
            else "check source, events and output directory"
        )


if __name__ == "__main__":
    main()
