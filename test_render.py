"""Integration smoke test. All footage is generated locally in a temporary directory."""

from pathlib import Path
import json
import sys
import tempfile
import subprocess
from start import create
from verify import compare


def run():
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        for stem, size in [("p", "360x640"), ("w", "640x360")]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=" + size + ":rate=30:duration=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono:d=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(d / (stem + ".mp4")),
                ],
                check=True,
            )
        src = d / "source.json"
        create(src, [d / "p.mp4", d / "w.mp4"])
        p = json.loads(src.read_text())
        p["clips"][0]["cues"] = [
            dict(
                id="test",
                style="line",
                speaker="A",
                text="처음",
                start=0,
                end=0.8,
                locked=True,
            )
        ]
        p["clips"][1]["blur"] = [[50, 50, 60, 70]]
        src.write_text(json.dumps(p))

        def cli(*args, deny=False):
            r = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("reel.py")), *args],
                cwd=d,
                capture_output=True,
                text=True,
            )
            if deny:
                if r.returncode == 0 or "dialogue is locked" not in r.stderr:
                    raise ValueError("lock check failed")
            elif r.returncode:
                raise RuntimeError(r.stderr)

        cli(src, "--width", "360", "-o", "before.mp4")
        cli(src, "--edit", "test", "수정", "-o", "new.json", deny=True)
        cli(src, "--edit", "test", "수정", "--confirmed", "-o", "new.json")
        cli("new.json", "--width", "360", "-o", "after.mp4")
        compare(d / "before.mp4", d / "after.mp4", "cut01")
        if "수정" not in (d / "after.srt").read_text():
            raise ValueError("SRT mismatch")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Use normal Python without -O")
    run()


def regression():
    import agent
    import pack
    import contextlib
    import io

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        video = d / "input.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=360x640:rate=30:duration=1",
                "-an",
                "-c:v",
                "libx264",
                str(video),
            ],
            check=True,
        )
        src = d / "raw.json"
        create(src, [video])
        p = json.loads(src.read_text())
        p["clips"][0]["cues"] = [
            dict(
                id="line",
                style="line",
                speaker="A",
                text="기본",
                start=0,
                end=0.9,
                locked=True,
            )
        ]
        base = d / "base.json"
        agent.save(src, base, p, None, [])
        parent = agent.load(base)
        patch = dict(
            base=agent.projectid(parent),
            changes=[dict(clip="cut01", cue="line", set={"color": "#ffeebb"})],
        )
        child, diff = agent.plan(parent, patch, d)
        agent.save(base, d / "child.json", child, patch["base"], diff)
        for wrong in [
            dict(patch, base="expired"),
            dict(patch, changes=[dict(clip="cut01", cue="line", set={"text": "변경"})]),
        ]:
            try:
                agent.plan(parent, wrong, d)
            except ValueError:
                pass
            else:
                raise ValueError("expected edit rejection")
        with contextlib.redirect_stdout(io.StringIO()):
            for x, n in [(parent, "a"), (child, "b")]:
                agent.reel.render(x, d, d / (n + ".mp4"), 360, False)
        assert agent.audit(parent, child, d / "a.mp4", d / "b.mp4")["visibleChange"]
        pack.pack(base, d / "a.mp4", d / "private.zip")
        pack.restore(d / "private.zip", d / "restored")
        assert agent.load(d / "restored/project.json") == parent


if __name__ == "__main__":
    regression()


def planning():
    from PIL import Image
    import storyboard as sb

    assert sb.clock(0.96) == "00:00.96" and sb.clock(59.967) == "00:59.967"
    import copy

    def reject(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError("expected preflight rejection")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=360x640:rate=30:duration=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono:d=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(root / "a.mp4"),
            ],
            check=True,
        )
        Image.new("RGB", (321, 243), "#42809A").save(root / "b.jpg")
        p = sb.index(root / "inventory.json", [root / "a.mp4", root / "b.jpg"])
        p["subject"] = "테스트 촬영"
        p["sources"]["S01"]["scene"] = "영상"
        p["sources"]["S02"]["scene"] = "사진"
        reject(lambda: sb.confirm(p, root))
        p["sources"]["S01"]["speech"] = "use"
        reject(lambda: sb.confirm(p, root))
        p["dialogue"]["q"] = dict(source="S01", start=0.1, end=0.5, status="uncertain")
        assert sb.confirm(p, root) == ["q"]
        reject(lambda: sb.checkboards(p, root))
        p["sources"]["S01"].update(speech="skip", reason="체험단 현장음")
        p["dialogue"] = {}
        p["recommend"] = "B"
        beats = [
            dict(
                source=s,
                at=t,
                seconds=1,
                action="장면 확인",
                label="화면",
                copy="정보 자막",
            )
            for s, t in [("S01", 0.1), ("S02", 0), ("S01", 0.7)]
        ]
        for i, k in enumerate("ABC"):
            p["options"].append(
                dict(
                    id=k,
                    title="기획 " + k,
                    angle="시점 " + k,
                    ending="끝",
                    beats=copy.deepcopy(beats[i:] + beats[:i]),
                )
            )
        bad = copy.deepcopy(p)
        bad["options"].pop()
        reject(lambda: sb.checkboards(bad, root))
        bad = copy.deepcopy(p)
        bad["options"][0]["beats"][0]["at"] = 3
        reject(lambda: sb.checkboards(bad, root))
        sb.put(root / "ready.json", p)
        sb.export(root / "ready.json", root / "boards")
        assert (root / "boards/storyboards.pdf").stat().st_size > 1024
        sb.choose(root / "boards/review.json", "B", root / "selected.json")
        r = sb.seed(root / "selected.json", root / "raw.json")
        assert r["choice"] == "B" and len(r["sources"]) == 2
        assert sb.get(root / "raw.json")["clips"][0]["end"] >= 0.96
        print(
            "PASS mixed media, dialogue check, three boards, selection and photo seed"
        )


if __name__ == "__main__":
    planning()


def family_test():
    import reel
    import copy

    def rejects(func, *args):
        try:
            func(*args)
        except ValueError:
            return
        raise AssertionError("expected failure")

    c = dict(
        start=0,
        end=5,
        camera=[[180, 320, 360]] * 2,
        reaction=dict(target=[142, 265, 260], times=[0, 2, 3, 5]),
    )
    p = dict(style={"profile": "family"}, clips=[c])
    reel.check_motion(p)
    positions = [reel.camera_at(c, i) for i in range(150)]
    assert positions[0] == positions[-1] == (180, 320, 360)
    assert positions[60] == positions[90] == (142, 265, 260)
    assert all(positions[i][2] >= positions[i + 1][2] for i in range(60))
    assert all(positions[i][2] <= positions[i + 1][2] for i in range(90, 149))
    rejects(reel.check_motion, dict(style=p["style"], clips=[c, c]))
    fast = copy.deepcopy(p)
    fast["clips"][0]["reaction"]["times"][1] = 0.35
    rejects(reel.check_motion, fast)
    for bad in ["아ㅁ", "켜�"]:
        rejects(reel.caption_check, dict(id="sample", text=bad))
    for good in ["와ㅋㅋㅋ", "어... (다시) 시작", "이런ㅠㅠ"]:
        reel.caption_check(dict(id="q", text=good))
    sty = json.loads(Path(__file__).with_name("preset.json").read_text())["style"]
    sty["profile"] = "family"
    for role in ["title", "lyric", "line", "note"]:
        reel.overlay(dict(id="caption", text="다시 시작해 볼까?", style=role), sty, 360)
    print("PASS soft title and serif, Hangul checks, single slow return zoom")


if __name__ == "__main__":
    family_test()


def diary_test():
    import copy
    import numpy as np
    import reel
    from agent import sane

    def rejected(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return
        raise AssertionError("bad input accepted")

    sty = json.loads(Path(__file__).with_name("preset.json").read_text())["style"]
    assert not reel.diary(sty)
    sty.update(profile="family", size=66, night_mark=True)
    assert reel.diary(sty)
    c = dict(
        start=0,
        end=4,
        camera=[[180, 320, 360]] * 2,
        settle=dict(times=[0.1, 2.5], target=[190, 330, 300]),
        heart=dict(at=3.0, center=[0.3, 0.5]),
        cues=[],
    )
    p = dict(style=sty, clips=[c])
    reel.check_motion(p)
    poses = [reel.camera_at(c, i) for i in range(120)]
    assert poses[0] == (180, 320, 360) and poses[75:] == [(190, 330, 300)] * 45
    assert all(a[2] >= b[2] for a, b in zip(poses, poses[1:]))
    for key, value in (
        ("settle", dict(times=[0.5, 1.2], target=[120, 200, 280])),
        ("heart", dict(at=3.9, center=[0.3, 0.5])),
        ("heart", dict(at=3, center=[0.97, 0.5])),
        ("cues", [dict(end=3.5)]),
    ):
        q = copy.deepcopy(p)
        q["clips"][0][key] = value
        rejected(reel.check_motion, q)
    rejected(reel.check_motion, dict(style=sty, clips=[c, c]))
    rejected(sane, "show_label", 2)
    for width in (360, 540, 1080):
        for label in (True, False):
            cue = dict(
                id="q", style="line", text="다시 한 번", speaker="A", show_label=label
            )
            x, y, rgb, alpha = reel.overlay(cue, sty, width)
            assert (
                x > 0
                and y > 0
                and x + rgb.shape[1] < width
                and y + rgb.shape[0] < width * 16 / 9
            )
            assert alpha.max() > 0.9
        title = dict(
            id="t",
            style="title",
            text="깊은 밤\n우리의 이야기",
            start=0,
            end=2,
            immediate=True,
        )
        graphic = reel.overlay(title, sty, width)
        frame = np.zeros((width * 16 // 9, width, 3), dtype=np.uint8)
        reel.paint(frame, title, graphic, 0)
        assert frame.max() > 230
        before = frame.copy()
        reel.draw_heart(frame, c["heart"], 2.9)
        assert np.array_equal(frame, before)
        reel.draw_heart(frame, c["heart"], 3.4)
        assert not np.array_equal(frame, before)
    rejected(reel.overlay, dict(cue, position=0.85), sty, 540)
    rejected(reel.overlay, dict(cue, text="긴 문장 " * 20), sty, 540)
    assert np.all(np.diff(reel.night_palette().astype(int), axis=1) >= 0)
    print("PASS diary text, margins, night tone, final hold and heart")


if __name__ == "__main__":
    diary_test()


def diary_render_test():
    import reel
    import numpy as np

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        media = root / "sample.mp4"
        raw = root / "baseline.json"
        reel.ff(
            "-f",
            "lavfi",
            "-i",
            "color=gray:size=360x640:rate=30:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=d=2:r=24000:amplitude=0.02:seed=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            media,
        )
        create(raw, [media])
        job = json.loads(raw.read_text())
        job["style"].update(profile="family", tone="night", night_mark=True)
        job.update(voice_filter=True, quiet_room=True, room_fade=1.5)
        job["clips"][0].update(
            cues=[
                dict(
                    id="title",
                    text="어느 날",
                    style="title",
                    immediate=True,
                    fade_out=True,
                    start=0,
                    end=0.75,
                    locked=False,
                )
            ],
            settle=dict(times=[0, 1.25], target=[180, 300, 240]),
            heart=dict(at=1.4, center=[0.3, 0.5]),
        )
        result = root / "diary.mp4"
        reel.render(job, root, result, 360, False)
        report = json.loads(result.with_suffix(".report.json").read_text())
        assert report["frames"] == 60 and report["av_delta"] < 0.07
        audio = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(result), "-vn", "-f", "f32le", "-"]
        )
        arr = np.frombuffer(audio, dtype="<f4")
        assert np.std(arr[91000:95500]) < np.std(arr[64000:72000]) * 0.42
    print("PASS diary render, final hold and room fade")


if __name__ == "__main__":
    diary_render_test()
