"""Compare decoded frames and decoded audio across a single-caption change."""

from pathlib import Path
import subprocess as sp
import sys
import json


def media(path, stream):
    b = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "3",
            "-i",
            str(path),
            "-map",
            "0:" + stream + ":0",
            "-f",
            "framemd5",
            "-",
        ]
    )
    return [
        line.split(",")[-1].strip()
        for line in b.decode().splitlines()
        if not line.startswith("#")
    ]


def compare(before, after, key):
    a, b = [
        json.loads(x.with_suffix(".report.json").read_text()) for x in [before, after]
    ]
    assert a["engine"] == b["engine"] and a["width"] == b["width"]
    assert len(a["shots"]) == len(b["shots"])
    assert [s["id"] for s in b["shots"] if not s["reused"]] == [key]
    v1 = media(before, "v")
    v2 = media(after, "v")
    assert len(v1) == len(v2) == a["frames"] == b["frames"]
    i = next(i for i, x in enumerate(a["shots"]) if x["id"] == key)
    start = round(a["shots"][i]["at"] * 30)
    end = (
        round(a["shots"][i + 1]["at"] * 30) if i + 1 < len(a["shots"]) else a["frames"]
    )
    diff = [k for k, (x, y) in enumerate(zip(v1, v2)) if x != y]
    assert diff and min(diff) >= start and max(diff) < end
    assert media(before, "a") == media(after, "a")
    info = dict(
        size=[a["width"], a["width"] * 16 // 9],
        fps=30,
        duration=a["duration"],
        frames=len(v1),
        baseSeconds=a["seconds"],
        revisionSeconds=b["seconds"],
        reused=sum(x["reused"] for x in b["shots"]),
        shots=len(a["shots"]),
        changedClip=key,
        changedFrames=len(diff),
        outsideFramesIdentical=len(v1) - (end - start),
        decodedAudioIdentical=True,
        sourceProject=a["project"],
        editProject=b["project"],
        artifact=a["sha256"],
    )
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
